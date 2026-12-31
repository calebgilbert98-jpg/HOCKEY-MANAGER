# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Trade engine for Puck Dynasty: valuation, AI negotiation, and execution.

Pure logic, no GUI. Powers the Trade Center window and draft-day trades.
"""
from __future__ import annotations
import importlib  # R18 deferred Tk-module imports

import logging
import random
from dataclasses import dataclass, field

_logger = logging.getLogger(__name__)
from typing import (List, Tuple)

try:
    from game_classes import DraftPick
except Exception:  # pragma: no cover
    DraftPick = ()
try:
    import rfa_system as _rfa_system
except Exception:  # pragma: no cover
    _rfa_system = None


# ---------------------------------------------------------------------------
# Valuation
# ---------------------------------------------------------------------------

# Real OVR scale in-game (post-deflation RE-ANCHOR 2026-12-24):
# ~58 (fringe) to ~90 (superstar), median ~73, 85+ only 35-40 league-wide.
# Fresh-audit lane B: this table used to define only bare letters, so
# every +/- grade fell through to the 0 default -- an A+ prospect got
# the F premium (0) and was worth less than an identical A.  All
# twelve rungs are now defined by rank interpolation from the bare
# anchors (A+ 250, A 220, A- 190, B+ 160, B 130, B- 103.3, C+ 76.7,
# C 50, C- 36.7, D+ 23.3, D 10, F 0); bare-letter values unchanged.
try:
    from grade_ladder import table_from_anchors as _grade_table
    POTENTIAL_BONUS = _grade_table(
        {'A': 220, 'B': 130, 'C': 50, 'D': 10, 'F': 0})
except Exception:  # pragma: no cover - grade_ladder is import-light
    POTENTIAL_BONUS = {'A+': 250, 'A': 220, 'A-': 190, 'B+': 160,
                       'B': 130, 'B-': 310 / 3, 'C+': 230 / 3, 'C': 50,
                       'C-': 110 / 3, 'D+': 70 / 3, 'D': 10, 'F': 0}

# Real NHL retained-salary rules (additive; the engine never had them).
# PD-21 three-team laundering ruling (reversible defaults in
# exploit_rulings_pd21): allowed once per contract -- at most two
# retaining clubs, per-leg and total retention % capped, every leg
# in the trade audit. Cap/roster/SPC state stays NON-veto in trades
# (Chris design); only retention-term legality blocks, as before.
try:
    import exploit_rulings_pd21 as _pd21_te
    MAX_RETENTION_PCT = _pd21_te.MAX_RETENTION_PCT_PER_LEG
    MAX_RETENTION_CLUBS = _pd21_te.MAX_RETENTION_CLUBS_PER_CONTRACT
    MAX_TOTAL_RETAINED_PCT = _pd21_te.MAX_TOTAL_RETAINED_PCT
except Exception:  # pragma: no cover - pd21 module is import-light
    MAX_RETENTION_PCT = 50
    MAX_RETENTION_CLUBS = 2
    MAX_TOTAL_RETAINED_PCT = 75
MAX_RETENTION_SLOTS = 3   # max active retained-salary transactions per club


def _dedupe_assets(assets):
    """One copy of each asset, by (kind, id); first occurrence wins.

    Root fix (lane2 round 3): trade_negotiation deduped, but direct
    trade_engine calls still valued/cap-priced a duplicated asset
    twice while the move itself moved it once -- the AI paid for two
    copies and received one. Every engine entry point funnels here.
    Assets without a usable id dedupe by object identity only, so two
    distinct id-less assets are never collapsed."""
    out, seen = [], set()
    for a in assets or []:
        if a is None:
            continue
        try:
            kind = "pick" if _is_pick(a) else "player"
        except Exception:
            kind = "player"
        aid = getattr(a, "id", None)
        key = (kind, str(aid)) if aid not in (None, "") else (kind, id(a))
        if key in seen:
            continue
        seen.add(key)
        out.append(a)
    return out

# ---------------------------------------------------------------------------
# No-trade / no-movement clauses + waiver decisions
# ---------------------------------------------------------------------------
# Real NHL trade protection, seeded from real_ntc_data.py on new 2026-27
# games: full NMCs (block trades AND waivers/AHL assignment), full NTCs
# (block all trades), and modified NTCs (the player holds a no-trade or
# approved list of N teams). A player with a clause must be asked to waive
# it for a specific destination; his answer depends on his personality,
# his team's situation and performance, and his happiness -- never on a
# bare coin flip. Additive: players without clauses behave exactly as
# before.


def clause_of(player):
    """Return (kind, detail) for a player's trade protection.

    kind is "NMC", "NTC", "M-NTC", or None. detail is a short human label
    like "full no-movement clause" or "10-team no-trade list".
    """
    try:
        c = getattr(player, "contract", None)
        if c is None:
            return None, ""
        if bool(getattr(c, "no_movement_clause", False)):
            n = int(getattr(c, "modified_ntc_teams", 0) or 0)
            d = "full no-movement clause" + (f" ({n}-team list)" if n else "")
            return "NMC", d
        # A list size on the contract means modified NTC, even though the
        # underlying flag is the same no-trade bit -- check it first.
        n = int(getattr(c, "modified_ntc_teams", 0) or 0)
        if n > 0:
            if bool(getattr(c, "modified_ntc_approved", False)):
                return "M-NTC", f"{n}-team approved list"
            return "M-NTC", f"{n}-team no-trade list"
        if bool(getattr(c, "no_trade_clause", False)):
            return "NTC", "full no-trade clause"
    except Exception:
        pass
    return None, ""


def clause_tag(player):
    """Short badge for trade-screen asset rows: NMC / NTC / M-NTC / ''."""
    kind, _detail = clause_of(player)
    return kind or ""


def _team_points_pct(team, league=None):
    """Team's points percentage from league standings (0..1, 0.5 default)."""
    try:
        name = getattr(team, "team_name", team)
        st = (getattr(league, "standings", {}) or {}).get(name, {})
        w = float(st.get("W", 0) or 0)
        l = float(st.get("L", 0) or 0)
        otl = float(st.get("OTL", 0) or 0)
        gp = w + l + otl
        if gp > 0:
            return (w * 2 + otl) / (gp * 2)
    except Exception:
        pass
    try:  # fallback: raw points/games attributes
        pts = float(getattr(team, "points", 0) or 0)
        gp = float(getattr(team, "games_played", 0) or 0)
        if gp > 0:
            return pts / (gp * 2)
    except Exception:
        pass
    return 0.5


def _season_year(league) -> int:
    """Current league year for season-fixed mechanics (M-NTC lists)."""
    try:
        return int(getattr(league, "season_year", 0) or 0)
    except Exception:
        return 0


def refresh_mntc_lists(league) -> int:
    """No-trade lists live and die with the contract: the learned entries
    persist across seasons and only go stale when the player signs a new
    deal (years_remaining jumps back up -- re-signing mutates the
    existing Contract in rfa_system._sign_player). Returns the number of
    players whose learned list was cleared.

    A brand-new Contract object (fresh signings) starts with an empty
    list anyway, so only the mutated-contract path needs handling. The
    per-season membership variation still comes from the season-keyed
    deterministic engine (_mntc_blocks); this is about the GM's learned
    knowledge, which survives until the next negotiation.
    """
    refreshed = 0
    try:
        players = league.get_all_players()
    except Exception:
        return 0
    for p in players or []:
        try:
            c = getattr(p, "contract", None)
            if c is None:
                continue
            if int(getattr(c, "modified_ntc_teams", 0) or 0) <= 0:
                continue
            term = int(getattr(c, "years_remaining", 0) or 0)
            stamped = getattr(c, "ntc_list_term", None)
            if stamped is None:
                # First sighting: stamp the term, keep whatever is filed.
                c.ntc_list_term = term
                continue
            if term > int(stamped):
                # New deal signed: the old list died with the old contract.
                if getattr(c, "no_trade_list", None):
                    c.no_trade_list = []
                    refreshed += 1
            c.ntc_list_term = term
        except Exception:
            continue
    return refreshed


# ---------------------------------------------------------------------------
# Dynamic M-NTC list engine: what puts a team on a player's no-trade list.
#
# Real no-trade lists aren't random -- they're built from a player's
# circumstances. Four factors drive the model:
#   * Hometown: players want to be near home (same state/province is a
#     strong pull; some prefer to stay in their home country).
#   * Taxes: the smallest factor by far. No-income-tax markets
#     (FL/TX/NV/TN/WA) nudge slightly; high-tax markets (CA/NY/QC/ON/...)
#     nudge slightly the other way -- and only for players not making
#     major dollars. Stars barely notice; role players feel the bite.
#   * Team situation: veterans chasing Cups block rebuilders; prime-age
#     players lean toward contenders; youngsters care less about winning.
#   * Circumstantial opportunity: a young player blocks clubs that are
#     stacked at his position (no ice time); a star welcomes a club
#     where he'd be the guy.
# The factors feed a per-(player, destination, season) block probability.
# The list stays season-fixed and deterministic (hash, not re-rollable),
# but its *membership* now reflects the player's situation instead of a
# flat league-wide estimate.
# ---------------------------------------------------------------------------

# team_name -> (region code, country, tax tier). Tax tiers reflect real
# top-marginal income-tax reality: "none" = no state/provincial income tax.
_TEAM_LOCALE = {
    # Metropolitan
    "Carolina Hurricanes": ("NC", "USA", "low"),
    "Columbus Blue Jackets": ("OH", "USA", "low"),
    "New Jersey Devils": ("NJ", "USA", "high"),
    "New York Islanders": ("NY", "USA", "high"),
    "New York Rangers": ("NY", "USA", "high"),
    "Philadelphia Flyers": ("PA", "USA", "low"),
    "Pittsburgh Penguins": ("PA", "USA", "low"),
    "Washington Capitals": ("DC", "USA", "mid"),
    # Atlantic
    "Boston Bruins": ("MA", "USA", "mid"),
    "Buffalo Sabres": ("NY", "USA", "high"),
    "Detroit Red Wings": ("MI", "USA", "low"),
    "Florida Panthers": ("FL", "USA", "none"),
    "Montréal Canadiens": ("QC", "Canada", "high"),
    "Ottawa Senators": ("ON", "Canada", "high"),
    "Tampa Bay Lightning": ("FL", "USA", "none"),
    "Toronto Maple Leafs": ("ON", "Canada", "high"),
    # Central
    "Chicago Blackhawks": ("IL", "USA", "low"),
    "Colorado Avalanche": ("CO", "USA", "low"),
    "Dallas Stars": ("TX", "USA", "none"),
    "Minnesota Wild": ("MN", "USA", "mid"),
    "Nashville Predators": ("TN", "USA", "none"),
    "St. Louis Blues": ("MO", "USA", "low"),
    "Utah Hockey Club": ("UT", "USA", "low"),
    "Winnipeg Jets": ("MB", "Canada", "mid"),
    # Pacific
    "Anaheim Ducks": ("CA", "USA", "high"),
    "Calgary Flames": ("AB", "Canada", "low"),
    "Edmonton Oilers": ("AB", "Canada", "low"),
    "Los Angeles Kings": ("CA", "USA", "high"),
    "San Jose Sharks": ("CA", "USA", "high"),
    "Seattle Kraken": ("WA", "USA", "none"),
    "Vancouver Canucks": ("BC", "Canada", "high"),
    "Vegas Golden Knights": ("NV", "USA", "none"),
}

_CANADA_REGIONS = {"ON", "QC", "BC", "AB", "MB", "SK", "NS", "NB", "NL",
                   "PE", "NT", "YT", "NU"}
_USA_REGIONS = {"AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL",
                "GA", "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME",
                "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH",
                "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI",
                "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI",
                "WY"}
# Country name -> (region code, country) for birthplaces without a region
# ("Stockholm") -- falls back to the player's nationality first.
_BIRTH_COUNTRY_REGION = {
    "sweden": ("SE", "Sweden"), "finland": ("FI", "Finland"),
    "russia": ("RU", "Russia"), "czech": ("CZ", "Czechia"),
    "czechia": ("CZ", "Czechia"), "slovakia": ("SK", "Slovakia"),
    "germany": ("DE", "Germany"), "switzerland": ("CH", "Switzerland"),
    "austria": ("AT", "Austria"), "norway": ("NO", "Norway"),
    "denmark": ("DK", "Denmark"), "latvia": ("LV", "Latvia"),
    "belarus": ("BY", "Belarus"), "ukraine": ("UA", "Ukraine"),
    "kazakhstan": ("KZ", "Kazakhstan"),
}


def _team_locale(team):
    """(region, country, tax_tier) for a team; ("", "", "mid") unknown."""
    try:
        name = getattr(team, "team_name", "") or ""
        return _TEAM_LOCALE.get(name, ("", "", "mid"))
    except Exception:
        return ("", "", "mid")


def _birth_locale(player):
    """(region, country) parsed from birthplace + nationality.

    "Toronto, ON" -> ("ON", "Canada"); "Boston, MA" -> ("MA", "USA");
    "Stockholm" -> ("SE", "Sweden") via nationality/country lookup.
    Returns ("", "") when nothing is known.
    """
    try:
        bp = str(getattr(player, "birthplace", "") or "").strip()
        nat = str(getattr(player, "nationality", "") or "").strip()
    except Exception:
        return "", ""
    region, country = "", ""
    if "," in bp:
        _city, _, tail = bp.rpartition(",")
        code = tail.strip().upper()
        if code in _CANADA_REGIONS:
            region, country = code, "Canada"
        elif code in _USA_REGIONS:
            region, country = code, "USA"
    if not country:
        # No region code: identify the country from the birthplace text or
        # the player's nationality ("Sweden" -> SE).
        low = (bp + " " + nat).lower()
        for cname, (rcode, cfull) in _BIRTH_COUNTRY_REGION.items():
            if cname in low:
                region, country = rcode, cfull
                break
        else:
            if "canada" in low:
                country = "Canada"
            elif "usa" in low or "united states" in low or \
                    "america" in low:
                country = "USA"
    return region, country


def _hometown_factor(player, to_team):
    """Multiplier + note: players avoid blocking teams near home."""
    try:
        pregion, pcountry = _birth_locale(player)
        tregion, tcountry, _tax = _team_locale(to_team)
    except Exception:
        return 1.0, ""
    if not pcountry or not tcountry:
        return 1.0, ""
    if pregion and pregion == tregion:
        return 0.25, "close to home"
    if pcountry.lower() == tcountry.lower():
        return 0.85, ""
    return 1.10, ""


def _tax_salience(player):
    """How much taxes matter to this player: 1.0 for role players, fading
    to 0.25 for stars on major dollars. A $1.5M player feels the bite of
    a high-tax market; an $11M star barely notices."""
    try:
        salary = float(getattr(getattr(player, "contract", None),
                               "salary", 0) or 0)
    except Exception:
        return 1.0
    if salary <= 2_000_000:
        return 1.0
    if salary >= 10_000_000:
        return 0.25
    return 1.0 - 0.75 * (salary - 2_000_000) / 8_000_000


def _tax_factor(player, to_team):
    """Multiplier + note: taxes are the smallest list factor by far, and
    salary-scaled -- they nudge role players, not stars."""
    _region, _country, tier = _team_locale(to_team)
    w = _tax_salience(player)
    base = {"none": 0.90, "low": 0.95, "mid": 1.0, "high": 1.08}.get(tier, 1.0)
    mult = 1.0 + (base - 1.0) * w
    note = ""
    if w > 0.5:
        if tier == "none":
            note = "no state income tax"
        elif tier == "high":
            note = "a high-tax market"
    return mult, note


def _situation_factor(player, to_team, league):
    """Multiplier + note: contention matters most to veterans."""
    try:
        age = int(getattr(player, "age", 28) or 28)
        to_pct = _team_points_pct(to_team, league)
    except Exception:
        return 1.0, ""
    if age >= 33:
        if to_pct < 0.45:
            return 1.55, "rebuilding while he's chasing a Cup"
        if to_pct > 0.62:
            return 0.70, "a contender"
    elif age > 25:
        if to_pct < 0.45:
            return 1.25, ""
        if to_pct > 0.62:
            return 0.85, ""
    # 25 and under: winning matters less than playing time (see the
    # opportunity factor below).
    return 1.0, ""


def _position_group(player):
    """'F', 'D', or 'G' for a player."""
    try:
        from game_classes import PlayerPosition as _PP
        pos = getattr(player, "primary_position", None)
        if pos == _PP.GOALIE:
            return "G"
        if pos in (_PP.LEFT_DEFENSE, _PP.RIGHT_DEFENSE, _PP.DEFENSE):
            return "D"
        return "F"
    except Exception:
        return "F"


def _opportunity_factor(player, to_team):
    """Multiplier + note: is there actually ice time for him there?

    Counts destination roster players in his position group playing at
    (or above) his level. Young players block buried depth charts;
    established stars welcome a club where they'd be the guy.
    """
    try:
        group = _position_group(player)
        age = int(getattr(player, "age", 28) or 28)
        # Tier-based (Muck 2026-10-01): "at his level" means his tier.
        # The perceiver here is the PLAYER himself -- this feeds his private
        # no-trade list -- so it is his TRUE tier. He knows his own level;
        # the destination's fogged scouting grade of him is not his business.
        from attribute_composites import ai_perceived_tier as _apt
        from attribute_composites import talent_tier_for_player as _ttp
        from attribute_composites import tier_index as _ti
        mine = _ti(_ttp(player))
        mates = [p for p in (getattr(to_team, "roster", None) or [])
                 if _position_group(p) == group]
    except Exception:
        return 1.0, ""
    try:
        if group == "G":
            if age <= 28 and len(mates) >= 2:
                return 1.50, "they're deep in net"
            if len(mates) <= 1:
                return 0.75, "he'd own the crease there"
            return 1.0, ""
        ahead = sum(1 for m in mates
                    if _ti(_apt(m, to_team)) <= mine)
        if age <= 27 and ahead >= 6:
            return 1.45, "buried on their depth chart"
        if ahead <= 1:
            return 0.80, "he'd play big minutes there"
    except Exception:
        pass
    return 1.0, ""


def _mntc_block_probability(player, to_team, league=None):
    """Probability (0.05..0.92) this destination sits on the player's
    no-trade list, from hometown, taxes, team situation and opportunity.
    Returns (p, notes) -- notes name the factors that moved the needle.
    """
    c = getattr(player, "contract", None)
    n = int(getattr(c, "modified_ntc_teams", 0) or 0) if c is not None else 0
    base = max(0.01, min(0.99, n / 31.0))
    notes = []
    p = base
    for factor in (_hometown_factor(player, to_team),
                   _tax_factor(player, to_team),
                   _situation_factor(player, to_team, league),
                   _opportunity_factor(player, to_team)):
        try:
            mult, note = factor[0], factor[1]
        except Exception:
            continue
        p *= mult
        if note and mult != 1.0:
            notes.append(note)
    return max(0.05, min(0.92, p)), notes, base


def mntc_list_teams(player, league, n=None, exclude=None):
    """Materialize the player's dynamic no-trade list: the n teams with
    the highest block probability (deterministic; season-fixed).

    exclude: team name (or team) left off the list -- normally his own
    club. Returns a list of team names, longest-blocked first.
    """
    try:
        c = getattr(player, "contract", None)
        n = int(n if n is not None
                else getattr(c, "modified_ntc_teams", 0) or 0)
    except Exception:
        n = 0
    if n <= 0:
        return []
    try:
        excl = getattr(exclude, "team_name", exclude)
        teams = [t for t in (getattr(league, "teams", None) or [])
                 if getattr(t, "team_name", t) != excl]
    except Exception:
        return []
    scored = []
    for t in teams:
        try:
            p, _notes, _base = _mntc_block_probability(player, t, league)
        except Exception:
            continue
        scored.append((p, str(getattr(t, "team_name", t))))
    scored.sort(key=lambda s: (-s[0], s[1]))
    return [name for _p, name in scored[:n]]


def _mntc_blocks(player, to_team, league=None):
    """Does his modified no-trade clause actually block THIS destination?

    Real M-NTCs are season-fixed submitted lists -- the same answer all
    year, refreshed at the season's start. The list itself is private (as
    in real life): when it isn't explicitly known, membership is derived
    deterministically from (player, destination, season), so there is no
    re-roll exploit -- asking twice can't change the answer. The chance a
    destination sits on the list comes from the dynamic list engine
    (hometown, taxes, team situation, opportunity), not a flat estimate.
    When his agent names a team, the GM learns it and it is recorded on
    the contract's no_trade_list.

    Returns (blocked: bool, reason: str).
    """
    c = getattr(player, "contract", None)
    name = getattr(player, "full_name", "") or ""
    n = int(getattr(c, "modified_ntc_teams", 0) or 0) if c is not None else 0
    if n <= 0:
        return False, "no list on file"
    to_name = getattr(to_team, "team_name", "") or ""
    norm = str(to_name).strip().lower()
    try:
        known = [str(t).strip() for t in (getattr(c, "no_trade_list", []) or [])]
    except Exception:
        known = []
    for b in known:
        bl = b.lower()
        if norm and (norm == bl or norm in bl or bl in norm):
            return True, f"{to_name} is on {name}'s {n}-team no-trade list"
    approved = bool(getattr(c, "modified_ntc_approved", False)) if c is not None else False
    if n >= 31 and not approved:
        return True, f"his {n}-team list covers the whole league"
    # Private list: deterministic per (player, destination, season) --
    # the membership chance comes from the dynamic list engine (hometown,
    # taxes, team situation, opportunity), so the list reads like a real
    # player's submitted list instead of a flat league-wide estimate.
    import hashlib as _hl
    season = _season_year(league)
    pid = str(getattr(player, "id", "") or "")
    digest = _hl.sha256(f"{pid}|{to_name}|{season}".encode()).hexdigest()
    u = int(digest[:8], 16) / 0xFFFFFFFF
    try:
        p, notes, base = _mntc_block_probability(player, to_team, league)
    except Exception:
        p, notes, base = max(0.05, min(0.9, n / 31.0)), [], n / 31.0
    if approved:
        # Approved list: only n teams are acceptable. Desirable teams
        # (low block probability) land on it more often -- the inverse of
        # the block model: p_accept = base * (base / p).
        p_accept = max(0.03, min(0.97, base * (base / max(0.01, p))))
        if u < p_accept:
            return False, f"{to_name} made his {n}-team approved list"
        return True, f"{to_name} isn't on {name}'s {n}-team approved list"
    if u < p:
        try:
            c.no_trade_list.append(to_name)  # his agent named them: learned
        except Exception:
            pass
        why = f"{to_name} is on {name}'s {n}-team no-trade list"
        if notes:
            why += f" ({'; '.join(notes[:2])})"
        return True, why
    return False, f"{to_name} isn't on {name}'s {n}-team no-trade list"


def will_waive_ntc(player, from_team, to_team=None, league=None, rng=None,
                   context="trade"):
    """Would the player waive his clause for from_team -> to_team?

    Decided by personality (loyalty, controversy, age/cup-chase), team
    situation and performance (points pace of both clubs), and happiness --
    never a bare coin flip. Returns (bool, reason).

    context="trade" (default) or "waivers": an NMC also blocks waiver
    placement, so a GM can ask for consent to expose him -- the
    destination is then the league-average claimant.
    """
    name = getattr(player, "full_name", "") or ""
    # Offer-sheet match no-trade year: not waivable. A club that matches
    # an offer sheet can't trade the player for one year (real NHL rule);
    # there is no consent-ask flow for this protection, so every waiver
    # path refuses. Scoped to trades -- waiver-wire consent is untouched.
    if context == "trade":
        try:
            _os_until = int(getattr(player,
                                    "offer_sheet_match_no_trade_until",
                                    0) or 0)
        except Exception:
            _os_until = 0
        if _os_until > _season_year(league):
            return False, (f"{name} matched an offer sheet -- he can't be "
                           f"traded until {_os_until}.")
    kind, detail = clause_of(player)
    if kind is None:
        return True, f"{name} has no clause to waive."
    from_name = getattr(from_team, "team_name", "") or ""
    if context == "waivers":
        # NMC consent for a waiver placement: the claimant is unknown, so
        # the player judges it as exposure to a league-average club.
        to_team = None
        to_name = "the waiver wire"
    else:
        to_name = getattr(to_team, "team_name", "") or ""

    # Modified NTC: the clause only bites when THIS destination is on his
    # season-fixed list. Off the list, no waiver is needed at all.
    _explicit_list = False
    if kind == "M-NTC":
        _blocked, _why = _mntc_blocks(player, to_team, league)
        if not _blocked:
            return True, f"{name}'s {detail} doesn't block this move -- {_why}."
        notes_head = f"he'd have to make an exception: {_why}"
        # Naming the team outright is a much harder no than landing on the
        # private list by chance.
        try:
            _known = [str(t).strip().lower()
                      for t in (player.contract.no_trade_list or [])]
            _tnorm = str(to_name).strip().lower()
            _explicit_list = bool(_tnorm) and any(
                _tnorm == b or _tnorm in b or b in _tnorm for b in _known)
        except Exception:
            _explicit_list = False

    score = 45.0
    notes = []
    if kind == "M-NTC":
        # Set above: he's on the list, so this waiver asks for an exception.
        notes.append(notes_head)

    # -- Happiness: unhappy players want out, happy ones stay put.
    happiness = float(getattr(player, "happiness", 70) or 70)
    if happiness < 40:
        score += 22
        notes.append("he's unhappy here and wants a fresh start")
    elif happiness < 55:
        score += 8
    elif happiness > 78:
        score -= 16
        notes.append("he's happy here")
    morale = float(getattr(player, "morale", 70) or 70)
    if morale < 35:
        score += 6
    elif morale > 80:
        score -= 5

    # -- Team situation + performance: players chase winning.
    from_pct = _team_points_pct(from_team, league)
    to_pct = _team_points_pct(to_team, league)
    diff = to_pct - from_pct
    score += diff * 70
    if diff > 0.12:
        notes.append(f"the {to_name} are contending while the {from_name} struggle")
    elif diff < -0.12:
        notes.append("he'd be leaving a contender for a worse team")

    # -- Personality: loyalty anchors, controversy loosens, age chases cups.
    try:
        from reputation_system import contract_loyalty
        loyalty = float(contract_loyalty(player))  # 0..1
    except Exception:
        loyalty = 0.5
    score -= (loyalty - 0.5) * 40
    if loyalty > 0.75:
        notes.append("he's fiercely loyal to the club")
    controversy = float(getattr(player, "controversy", 0) or 0)
    if controversy > 70:
        score += 8
        notes.append("he's never been afraid of a change of scenery")
    age = int(getattr(player, "age", 28) or 28)
    if age >= 33 and diff > 0.06:
        score += 18
        notes.append(f"at {age}, he's chasing a Cup before time runs out")
    elif age <= 24 and diff < -0.05:
        score -= 8
        notes.append("he'd rather develop with a winner")

    # -- Destination pull: taxes and home shape a waiver the same way
    # they shape the list itself. Taxes are a small nudge, and only for
    # players not on major dollars.
    if to_team is not None:
        try:
            _tr, _tc, _tier = _team_locale(to_team)
            _w = _tax_salience(player)
            if _tier == "none":
                score += 3.0 * _w
                if _w > 0.5:
                    notes.append("there's no state income tax there")
            elif _tier == "high":
                score -= 2.5 * _w
                if _w > 0.5:
                    notes.append("the tax bite there is brutal")
            _pr, _pc = _birth_locale(player)
            if _pr and _pr == _tr:
                score += 10
                notes.append("it's close to home")
            elif _pc and _tc and _pc.lower() != _tc.lower():
                score -= 4
                notes.append("it's across the border from home")
        except Exception:
            pass

    # -- Clause strength: NMCs are the hardest to move.
    if kind == "NMC":
        score -= 18
        notes.append("a full no-movement clause is the hardest to waive")
    elif kind == "M-NTC":
        # List membership was settled above (season-fixed): a blocked
        # destination now just needs him willing to make an exception.
        score += 4
        if _explicit_list:
            score -= 45
            notes.append("he specifically put them on his no-trade list")

    # Anti-reroll (trade-exploit lane 2026-12-30): the consent roll is
    # deterministic per (player, from, to, season, context) -- the same
    # destination gets the same answer all season, exactly like the
    # M-NTC list membership above. The old fresh random() on every call
    # let the trade screen's read-only verdict (ai_consider_trade on
    # every evaluate) re-ask a clause player with junk offers until he
    # said yes, and the stamped waiver then cleared the real deal.
    # Circumstances still matter: happiness/standings move `score`
    # against the fixed roll, so a genuinely changed situation can
    # flip the answer. An explicitly passed rng (tests) is honored.
    if rng is not None:
        _roll = rng.random() * 100
    else:
        import hashlib as _hl2
        _seed = "|".join((
            str(getattr(player, "id", "") or name),
            str(getattr(from_team, "team_name", "") or ""),
            str(getattr(to_team, "team_name", "") or ""),
            str(_season_year(league)),
            str(context),
        ))
        _roll = int(_hl2.sha256(_seed.encode()).hexdigest()[:8],
                    16) / 0xFFFFFFFF * 100
    waives = _roll < max(5, min(95, score))
    _verb = "waives" if waives else "refuses to waive"
    if context == "waivers":
        why = f"{name} {_verb} his {detail} for a waiver placement"
    else:
        why = f"{name} {_verb} his {detail}"
    if notes:
        why += " -- " + "; ".join(notes[:2])
    why += "."
    return waives, why


def trade_vetoes(from_team, to_team, assets, league=None):
    """Clause vetoes blocking from_team -> to_team for these assets.

    Returns a list of {"player", "clause", "detail"} for players whose
    NTC/NMC/M-NTC blocks the move. Players who already waived for this
    destination (contract.ntc_waiver_for) are skipped. Picks never veto.

    A modified NTC only vetoes when THIS destination is actually on the
    player's season-fixed list -- off the list, the clause doesn't bite.
    """
    to_name = getattr(to_team, "team_name", "") or ""
    vetoes = []
    for a in _dedupe_assets(assets):
        if _is_pick(a):
            continue
        # Offer-sheet match no-trade year (real NHL rule): a club that
        # matches an offer sheet can't trade the player for one year.
        # Hard block -- no consent-ask flow applies. Compared against the
        # league's season_year; without a league we can't prove expiry,
        # so any set flag blocks (fail-closed).
        try:
            _os_until = int(getattr(a, "offer_sheet_match_no_trade_until",
                                    0) or 0)
        except Exception:
            _os_until = 0
        if _os_until > _season_year(league):
            vetoes.append({
                "player": a,
                "clause": "OFFER-SHEET-NO-TRADE",
                "detail": ("1-year offer-sheet no-trade protection "
                           f"(expires {_os_until})"),
            })
            continue
        # Waiver-claim no-trade (claim-and-flip guard): a player
        # claimed off waivers cannot be traded by the claiming club
        # for the rest of that season. Hard block, same shape as
        # the offer-sheet rule above; stamped in
        # GameManager._execute_waiver_claim.
        try:
            _wc_until = int(getattr(
                a, "waiver_claim_no_trade_until", 0) or 0)
        except Exception:
            _wc_until = 0
        if _wc_until > _season_year(league):
            vetoes.append({
                "player": a,
                "clause": "WAIVER-CLAIM-NO-TRADE",
                "detail": ("claimed off waivers this season -- cannot "
                           f"be traded until {_wc_until}"),
            })
            continue
        kind, detail = clause_of(a)
        if kind is None:
            continue
        try:
            if str(getattr(a.contract, "ntc_waiver_for", "") or "") == to_name:
                continue
        except Exception:
            pass
        if kind == "M-NTC":
            blocked, why = _mntc_blocks(a, to_team, league)
            if not blocked:
                continue
            detail = f"{detail} ({why})"
        vetoes.append({"player": a, "clause": kind, "detail": detail})
    return vetoes


def protection_label(prot: str) -> str:
    """Human label for a pick-protection code ('top-10' -> 'Top-10 protected')."""
    return {"top-3": "Top-3 protected",
            "top-10": "Top-10 protected",
            "lottery": "Lottery protected"}.get(prot or "", "")


def retention_slots_used(team) -> int:
    """Active retained-salary transactions on a club (NHL max is 3)."""
    try:
        from salary_cap_system import retention_slots_used as _rsu
        return _rsu(team)
    except Exception:
        return 0


def regular_season_windows(league=None, ref_year=None):
    """Regular-season calendar windows as [(start_date, end_date)].

    True CBA (2026): the 75-day double-retention clock counts calendar days
    inside the regular-season window -- opening night through the last
    regular-season game. Off-days, the All-Star break, and the Olympic break
    all count; playoffs, off-season, and training camp do not.

    Windows are derived from the league schedule (first to last game date)
    for the current season and year-shifted for adjacent seasons, so the
    clock spans league years. When no schedule exists (old saves, headless
    QA), falls back to Oct 1 -> Apr 15 per season.
    """
    from datetime import date as _d, timedelta as _td
    _base = None
    try:
        _ds = []
        for _e in (getattr(league, "schedule", None) or []):
            if isinstance(_e, dict):
                _v = _e.get("date")
                if isinstance(_v, _d):
                    _ds.append(_v)
                elif _v:
                    try:
                        _ds.append(_d.fromisoformat(str(_v)[:10]))
                    except Exception:
                        pass
        if _ds:
            _base = (min(_ds), max(_ds))
    except Exception:
        _base = None
    try:
        _cur = int(getattr(league, "season_year", 0) or 0)
    except Exception:
        _cur = 0
    _wins = []
    if _base and _cur:
        for _y in (_cur - 1, _cur, _cur + 1):
            _shift = _td(days=365 * (_y - _cur))
            _wins.append((_base[0] + _shift, _base[1] + _shift))
    else:
        _ry = ref_year or _cur or _d.today().year
        for _y in (_ry - 1, _ry, _ry + 1):
            _wins.append((_d(_y, 10, 1), _d(_y + 1, 4, 15)))
    return _wins


def _regular_season_days_between(start_iso, end_iso, windows=None) -> int:
    """Regular-season days between two ISO dates (exclusive of start).

    Counts calendar days d with start < d <= end that fall inside a
    regular-season window. Unparseable dates fail open (0). With no
    windows, approximates with Oct-Apr months (schedule unavailable).
    """
    try:
        from datetime import date as _d, timedelta as _td
        _s = _d.fromisoformat(str(start_iso)[:10])
        _e = _d.fromisoformat(str(end_iso)[:10])
    except Exception:
        return 0
    if _e <= _s:
        return 0
    _wins = list(windows) if windows else None
    _n, _cur = 0, _s
    if not _wins:
        while _cur < _e:
            _cur += _td(days=1)
            if _cur.month in (10, 11, 12, 1, 2, 3, 4):
                _n += 1
        return _n
    while _cur < _e:
        _cur += _td(days=1)
        for _ws, _we in _wins:
            if _ws <= _cur <= _we:
                _n += 1
                break
    return _n


def _retention_check(retaining_team, player, pct, extra=None, trade_date=None,
                    season_windows=None):
    """Shared retention validation. Returns (ok, amount, reason).

    extra: {player_id: pct} other PROPOSED retentions in the same deal --
    they consume slots too, so the UI can validate the whole package.
    trade_date: ISO date (or date) of the trade being validated.
    season_windows: regular-season [(start, end)] from
    regular_season_windows(); without it the 75-day clock falls back to
    Oct-Apr month counting. Without a trade_date the clock check is
    skipped (execution always supplies one).
    """
    try:
        pct = float(pct or 0)
    except Exception:
        return False, 0, "Retention must be a number."
    if pct <= 0 or pct > MAX_RETENTION_PCT:
        return False, 0, f"Retention must be 1-{MAX_RETENTION_PCT}%."
    contract = getattr(player, "contract", None)
    salary = int(getattr(contract, "salary", 0) or 0) if contract else 0
    if salary <= 0:
        return False, 0, "That player has no cap hit to retain."
    # Slot count: active ledger entries + other proposed terms (distinct
    # players), minus this player if he already holds a slot.
    try:
        ledger = getattr(retaining_team, "retained_salary", None) or []
        active_ids = {e.get("player_id") for e in ledger
                      if int(e.get("seasons_remaining", 0) or 0) > 0}
        pid = getattr(player, "id", None)
        others = {str(k) for k in (extra or {}).keys()} - {str(pid)}
        others -= {str(_i) for _i in active_ids}
        if len(active_ids) + len(others) + (0 if pid in active_ids else 1) \
                > MAX_RETENTION_SLOTS:
            return False, 0, (
                f"{getattr(retaining_team, 'team_name', 'That club')} would "
                f"exceed the {MAX_RETENTION_SLOTS} retention-slot limit.")
    except Exception:
        pass
    effective = salary - int(getattr(player, "retained_amount", 0) or 0)
    amount = int(round(effective * pct / 100.0))
    if amount <= 0 or int(getattr(player, "retained_amount", 0) or 0) + amount >= salary:
        return False, 0, "Retention would wipe out the whole cap hit."
    # PD-21: total retained across all legs capped (75% = 50% leg +
    # 50%-of-remainder broker leg; a third laundering hop cannot
    # stack past it even if club-count state is legacy/corrupt).
    if int(getattr(player, "retained_amount", 0) or 0) + amount > \
            int(salary * MAX_TOTAL_RETAINED_PCT / 100.0):
        return False, 0, (
            f"Total retained salary would exceed "
            f"{MAX_TOTAL_RETAINED_PCT}% of the cap hit "
            f"(PD-21: laundering allowed once per contract).")
    # True CBA: one contract can have salary retained by at most TWO clubs
    # (the classic double-retention: e.g. 50% then 50%-of-remainder), and
    # the second retention must come more than 75 regular-season days after
    # the first -- the same-day broker chains are dead.
    try:
        prior_teams = list(getattr(player, "retained_by", None) or [])
        _first = str(getattr(player, "retained_team_name", "") or "")
        if _first and _first not in prior_teams:
            prior_teams.append(_first)
        _me = str(getattr(retaining_team, "team_name", "") or "")
        if _me and _me not in prior_teams and \
                len(prior_teams) >= MAX_RETENTION_CLUBS:
            return False, 0, (
                f"A contract can have salary retained by at most "
                f"{MAX_RETENTION_CLUBS} clubs (PD-21: laundering "
                f"allowed once per contract).")
    except Exception:
        pass
    # True CBA (2026), quoted text: "If an SPC is subject to a Retained
    # Salary Transaction, a second Retained Salary Transaction for such SPC
    # may not occur within seventy-five (75) Regular Season days of the
    # first Retained Salary Transaction... For purposes of clarity, days
    # outside of the Regular Season schedule (i.e., Playoffs, off-season
    # and training camp) do not count towards the required seventy-five
    # (75) Regular Season days and therefore such restriction may span
    # multiple League Years."
    #
    # So: calendar days inside the regular-season window (opening night to
    # the last game -- breaks count, summer does not), and the second
    # retention is legal only MORE than 75 such days after the first
    # (day 76+). The same-day broker flip -- the Kane/Domi/Rantanen
    # three-team chains -- is precisely what this kills: no carve-out.
    try:
        _dates = [str(x)[:10] for x in
                  (getattr(player, "retention_trade_dates", None) or [])
                  if str(x or "").strip()]
        _prior_clubs = list(getattr(player, "retained_by", None) or [])
        _me2 = str(getattr(retaining_team, "team_name", "") or "")
        if _dates and _prior_clubs and _me2 not in _prior_clubs:
            _last = _dates[-1]
            _now = (str(trade_date)[:10] if trade_date else "")
            if _now:
                _elapsed = _regular_season_days_between(
                    _last, _now, season_windows)
                if _elapsed <= 75:
                    return False, 0, (
                        f"{getattr(player, 'full_name', 'This player')} had "
                        f"salary retained {_elapsed} regular-season days "
                        f"ago -- the CBA bars a second retention within 75 "
                        f"regular-season days of the first.")
    except Exception:
        pass
    # One retention transaction per club per SPC: a club already carrying
    # a LIVE retained entry on this player can't open a second one. (The
    # old code appended a duplicate ledger entry and added to
    # retained_amount a second time, double-counting the dead cap.)
    try:
        _ledger = getattr(retaining_team, "retained_salary", None) or []
        _pid = getattr(player, "id", None)
        for _e in _ledger:
            if not isinstance(_e, dict):
                continue
            if int(_e.get("seasons_remaining", 0) or 0) > 0 and \
                    _e.get("player_id") == _pid:
                return False, 0, (
                    f"{_me or 'That club'} is already retaining salary on "
                    f"{getattr(player, 'full_name', 'this player')}'s "
                    f"contract -- one retention per club per deal.")
    except Exception:
        pass
    # Real CBA: aggregate retained cap hits may not exceed 15% of the cap
    # upper limit in any league year (measured on full-season amounts).
    try:
        from salary_cap_system import retained_charge
        upper = int(getattr(retaining_team, "salary_cap", 0) or 0)
        if upper > 0:
            active_total = int(retained_charge(retaining_team))
            if active_total + amount > int(upper * 0.15):
                return False, 0, (
                    f"{getattr(retaining_team, 'team_name', 'That club')} would "
                    f"exceed the 15% retained-salary aggregate "
                    f"(${int(upper * 0.15):,} of a ${upper:,} cap).")
    except Exception:
        pass
    return True, amount, ""


def apply_retention_dry_run(retaining_team, player, pct, extra=None,
                            trade_date=None, season_windows=None):
    """Validate retention terms without recording anything (for UI)."""
    ok, _amount, reason = _retention_check(retaining_team, player, pct, extra,
                                           trade_date=trade_date,
                                           season_windows=season_windows)
    return ok, (reason or "OK")


def clear_retention_state(player):
    """Wipe the player-side retention fields when his SPC dies.

    A genuinely new contract -- signing, extension, buyout-to-free-agency --
    starts with no retained salary: the cap discount, the retaining club's
    name, the two-club history, AND the one-year reacquisition bans all
    belonged to the OLD deal (real CBA: the ban lifts when the SPC it was
    attached to expires and the player re-signs). The retaining club's
    ledger entry is untouched: that dead cap survives the player's move,
    per CBA. Idempotent; safe on players that never had retention.
    """
    for _attr, _zero in (("retained_amount", 0),
                         ("retained_team_name", ""),
                         ("retained_by", []),
                         ("retention_bans", []),
                         ("retention_legs", []),
                         ("retention_trade_dates", [])):
        try:
            setattr(player, _attr, _zero)
        except Exception:
            pass


def apply_retention(retaining_team, player, pct, trade_date=None,
                    season_windows=None) -> Tuple[bool, str]:
    """Record a retained-salary transaction when a player is traded.

    Real NHL rules: the trading club may keep up to 50% of the player's
    CURRENT effective cap hit; max 3 active retentions per club; the
    retained amount becomes dead cap on the retaining club for the
    remaining term of the contract, and the player's cap hit drops for
    his new club. True CBA (2026): a second club may not retain on the
    same contract within 75 regular-season days of the first retention
    trade -- the second retention is legal only on day 76+ of
    regular-season time, and the same-day broker flip is prohibited.
    Additive -- existing trades without retention are untouched. Returns
    (True, note) or (False, reason).
    """
    ok, amount, reason = _retention_check(retaining_team, player, pct,
                                          trade_date=trade_date,
                                          season_windows=season_windows)
    if not ok:
        return False, reason
    contract = getattr(player, "contract", None)
    years = int(getattr(contract, "years_remaining", 0) or 0) if contract else 0
    try:
        pct = float(pct or 0)
        ledger = getattr(retaining_team, "retained_salary", None)
        if ledger is None:
            ledger = []
            retaining_team.retained_salary = ledger
        ledger.append({
            "player_id": getattr(player, "id", None),
            "player_name": getattr(player, "full_name", "") or "",
            "amount": amount,
            "seasons_remaining": max(1, years),
        })
        player.retained_amount = int(getattr(player, "retained_amount", 0) or 0) + amount
        _rname = getattr(retaining_team, "team_name", "")
        if not getattr(player, "retained_team_name", ""):
            player.retained_team_name = _rname
        # Distinct retaining clubs on this contract (real CBA: max two).
        try:
            _by = list(getattr(player, "retained_by", None) or [])
            if _rname and _rname not in _by:
                _by.append(_rname)
            player.retained_by = _by
        except Exception:
            pass
        # PD-21 audit: record this leg on the contract so every leg
        # is visible in later trade summaries / the decision journal.
        try:
            import exploit_rulings_pd21 as _pd21_leg
            _pd21_leg.record_retention_leg(
                player, _rname, pct, amount, trade_date)
        except Exception:
            pass
        # Stamp the retention trade date (true-CBA 75-day double-retention
        # clock: regular-season days only, may span league years).
        try:
            _dl = list(getattr(player, "retention_trade_dates", None) or [])
            _td = str(trade_date)[:10] if trade_date else ""
            if _td and _td not in _dl:
                _dl.append(_td)
                player.retention_trade_dates = _dl
        except Exception:
            pass
    except Exception as e:
        return False, f"Could not record retention: {e}"
    return True, (f"{getattr(retaining_team, 'team_name', 'Club')} retains "
                  f"${amount:,} ({pct:g}%) of "
                  f"{getattr(player, 'full_name', 'the player')}'s cap hit.")


# Unsigned-RFA rights at a genuine signing impasse trade at a risk
# discount: the acquiring club still has to sign a player who already
# refused his own club, so the rights are worth less than the same
# player under contract. One additive adjustment on top of the base
# value -- no existing weight retuned. (TUNING: 0.75)
RFA_IMPASSE_RIGHTS_MULT = 0.75


# Day-scope valuation cache (#3 perf): process_market opens a scope for
# one market day; within it player values / team needs / cap totals are
# pure reads (stats don't move mid-day) so memoize by identity. Trades
# executed inside the scope invalidate cap/needs for the two clubs.
# Outside a scope every call computes fresh -- UI/negotiation unchanged.
_DAY_CACHE = None


def begin_day_cache():
    global _DAY_CACHE
    _DAY_CACHE = {'value': {}, 'needs': {}, 'cap': {}}
    return _DAY_CACHE


def end_day_cache():
    global _DAY_CACHE
    _DAY_CACHE = None


def invalidate_day_cache(*teams):
    if _DAY_CACHE is None:
        return
    for t in teams:
        _DAY_CACHE['needs'].pop(id(t), None)
        _DAY_CACHE['cap'].pop(id(t), None)


def player_trade_value(player, perceiver_team=None, trade_context=False) -> int:
    if _DAY_CACHE is not None:
        # Belief valuation is perceiver-specific: key by the belief
        # inputs (scout identity/JPA, own-player, report viewings), or
        # the first club to price a player poisons every other club.
        # id(perceiver) alone is unsafe -- a freed temporary team's id
        # gets reused by the next temporary perceiver.
        try:
            from scouting_profiles import (team_scout as _ts,
                                           is_own_player as _own,
                                           _report_viewings as _rv)
            _jpa, _sid = _ts(perceiver_team)
            # Grade/age in the key (fresh-audit lane B): scout reveal
            # mutates the displayed grade within a day, and the old key
            # served the pre-reveal value all day.
            _key = (id(player), _sid, _jpa, _own(player, perceiver_team),
                    _rv(player, perceiver_team), bool(trade_context),
                    _perceived_potential_grade(player, perceiver_team),
                    getattr(player, "age", None))
        except Exception:
            _key = (id(player), id(perceiver_team), bool(trade_context),
                    _perceived_potential_grade(player, perceiver_team),
                    getattr(player, "age", None))
        _hit = _DAY_CACHE['value'].get(_key)
        if _hit is not None:
            return _hit
        _v = _player_trade_value_uncached(player, perceiver_team,
                                          trade_context)
        _DAY_CACHE['value'][_key] = _v
        return _v
    return _player_trade_value_uncached(player, perceiver_team,
                                        trade_context)


def _perceived_ovr(player, perceiver_team=None) -> float:
    """Overall the perceiver may price on: its scout belief.

    Own players exact; other clubs' players through the perceiver's
    JPA-scaled belief (scouting_profiles.belief_overall); no perceiver
    = the shared league book. Never the sealed true overall for a
    player the perceiver doesn't employ -- that was the AI off-card
    leak (residual corr(value,true|displayed) was .59).
    """
    try:
        from scouting_profiles import belief_overall
        return float(belief_overall(player, team=perceiver_team))
    except Exception:
        # Fail CLOSED (fresh-audit lane B): the old fallback returned
        # the sealed true overall, so a belief failure priced the
        # player exactly -- the off-card leak this function exists to
        # prevent.  Card-visible age/status prior centre instead
        # (belief_prior_mu reads no sealed attributes), else the
        # neutral 70 prior.  Logged, never silent.
        _logger.exception(
            "_perceived_ovr: belief failed for %s; using prior centre",
            getattr(player, "full_name", "?"))
        try:
            from scouting_profiles import belief_prior_mu
            return float(belief_prior_mu(player))
        except Exception:
            return 70.0


def _valuation_ovr(player, perceiver_team=None) -> float:
    """Overall a perceiver may value at: scout belief blended toward
    the salary-implied overall by the bounded salary prior (beta11
    lane A: <=15%, decaying with report viewings and games played --
    salary_cap_system.salary_prior_weight). Asks now price off public
    perceived value, so salary is mostly a public market signal; the
    cap + decay keep any residual private information (e.g. legacy
    generation-priced deals) from moving valuation materially. Own
    players: exact belief, zero prior. Never raises."""
    belief = _perceived_ovr(player, perceiver_team)
    try:
        from salary_cap_system import salary_prior_weight
        w = salary_prior_weight(player, perceiver_team)
        salary = float(getattr(getattr(player, "contract", None),
                               "salary", 0) or 0)
        if w > 0 and salary > 0:
            implied = 56.0 + salary / 250_000.0
            implied = max(belief - 12.0, min(belief + 12.0, implied))
            return (1.0 - w) * belief + w * implied
    except Exception:
        pass
    return belief


def _perceived_potential_grade(player, perceiver_team=None) -> str:
    """Potential grade the perceiver may price on: its own filed report /
    scout_belief_grades entry, else public consensus -- never another
    club's private belief and never the sealed true grade (pass-2 lane C:
    private scouting used to move the global grade every rival priced)."""
    try:
        from scouting_profiles import perceived_potential_grade as _ppg
        return _ppg(player, team=perceiver_team) or "C"
    except Exception:
        _logger.exception(
            "_perceived_potential_grade failed for %s; using consensus",
            getattr(player, "full_name", "?"))
        g = str(getattr(player, "potential_grade", "") or "").strip().upper()
        return g or "C"


def _perceived_potential_bonus(player, perceiver_team=None) -> float:
    """Potential premium shrunk by belief confidence: a club that
    can't read the player can't price his ceiling at face either."""
    _grade = _perceived_potential_grade(player, perceiver_team)
    try:
        from grade_ladder import grade_value as _gv
        pot = _gv(_grade, POTENTIAL_BONUS, 0)
    except Exception:
        pot = POTENTIAL_BONUS.get(_grade, 0)
    try:
        from scouting_profiles import belief_confidence
        k = belief_confidence(player, perceiver_team)
    except Exception:
        # Unknown confidence is not full confidence: shrink halfway
        # toward the C premium instead of pricing the ceiling at face.
        _logger.exception(
            "_perceived_potential_bonus: confidence failed for %s",
            getattr(player, "full_name", "?"))
        k = 0.5
    return 50.0 + k * (pot - 50.0) if k < 1.0 else float(pot)


# ---------------------------------------------------------------------------
# Salary-leakage separation (improvement 6; beta11 lane A update)
#
# Contracts used to be priced off the player's TRUE overall, so exact
# salary was a side channel for sealed talent (partial r .47-.65).
# Beta11 lane A repriced asks off public perceived value, so salary is
# now mostly a public market signal. Valuation may therefore use it as
# a BOUNDED prior only: _valuation_ovr blends belief toward the
# salary-implied overall at <=15% weight, decaying with viewings/games.
# The old unbounded contract-efficiency step stays gone. Exact salary
# otherwise survives only where it is a real cost: cap legality
# (_cap_ok_after), the floor/dump tolls in ai_consider_trade, and the
# banded cap-cost readout here.
# ---------------------------------------------------------------------------

def perceived_salary(player, perceiver_team=None) -> int:
    """Salary the perceiver would EXPECT for this player, from its scout
    belief overall only. This -- not the exact cap hit -- is the only
    salary figure valuation-adjacent code may reason from."""
    ovr = _perceived_ovr(player, perceiver_team)
    try:
        from salary_cap_system import league_minimum_salary as _min_fn
        floor = _min_fn()
    except Exception:
        floor = 775_000
    # RE-ANCHOR 2026-12-24: centre 60->56 with deflated curve, so a
    # rank-equivalent player's expected salary (money follows rank;
    # generation kept payroll shape) is unchanged.
    return int(max(floor, (ovr - 56) * 250_000))


def salary_band(player, perceiver_team=None) -> str:
    """Coarse contract band vs perceived expectation, for display and
    cap-cost readout only: 'bargain' | 'fair' | 'pricey' | 'anchor'.
    Wide bands on purpose -- the exact ratio is the leak."""
    try:
        exact = int(getattr(getattr(player, "contract", None),
                            "salary", 0) or 0)
    except Exception:
        exact = 0
    if exact <= 0:
        return "fair"
    ratio = exact / max(1, perceived_salary(player, perceiver_team))
    if ratio < 0.6:
        return "bargain"
    if ratio > 1.8:
        return "anchor"
    if ratio > 1.35:
        return "pricey"
    return "fair"


def contract_cap_cost_points(player, perceiver_team=None) -> int:
    """Separated cap-cost readout in pick-points (NOT added to talent
    value): banded excess of the exact hit over the perceived-expected
    salary, quantized to $2M steps and capped, so it prices cap burden
    without encoding fine-grained true-talent information. Negative =
    cap bargain. Callers may show it beside value or use it for cap
    planning; ai_consider_trade's cap/floor gates remain the only place
    exact money can move a decision, as cost, not as talent."""
    try:
        exact = int(getattr(getattr(player, "contract", None),
                            "salary", 0) or 0)
    except Exception:
        exact = 0
    if exact <= 0:
        return 0
    excess = exact - perceived_salary(player, perceiver_team)
    steps = int(round(excess / 2_000_000))
    return max(-100, min(200, steps * 25))


def _player_trade_value_uncached(player, perceiver_team=None, trade_context=False) -> int:
    """Trade value of a player in 'pick points' (a 1st-round pick ~= 1000).

    Granular valuation (Muck 2026-10-01: "tiers are just general overviews"
    -- a GM scouts composites/attributes top to bottom, not the tier label).
    The base is the perceiver's BELIEF overall (its scouts' read: JPA-
    scaled shrinkage/bias/noise, narrowed by report viewings, exact for
    its own players). No perceiver = the generic league book. Pricing
    other clubs' players on sealed true overall was the AI off-card
    fail: AI systematically dodged ghosts its scouts should have bought.
    Age, recent grades and reputation stay as public/card inputs; the
    potential premium shrinks with belief confidence. Exact salary is
    only the bounded, decaying prior inside _valuation_ovr (beta11
    lane A); as a cap cost it is priced separately.

    Performance matters (Muck 2026-10-01: "if an elite guy performs like
    shit, will GM's take notice - nothing is guaranteed"): recent game
    grades vs expectation for the player's level adjust the value. A star
    in a deep slump trades at a discount; a depth guy on a heater gets a
    premium. Neutral when there's no performance data (fixtures/prospects).
    """
    ovr = _valuation_ovr(player, perceiver_team)
    # 100-point scale (RE-ANCHOR 2026-12-24, centre 62->58 post-
    # deflation so pick parity holds by rank): 64 OVR depth -> 300,
    # 70 OVR starter -> 600, 79 OVR elite -> 1050 (before multipliers)
    base = max(0, (ovr - 58) * 50)

    # Potential premium (matters most for young players), belief-shrunk
    age = getattr(player, 'age', 27)
    pot = _perceived_potential_bonus(player, perceiver_team)
    if age <= 23:
        base += pot
    elif age <= 26:
        base += pot / 2

    # Age curve
    if age <= 23:
        base *= 1.3
    elif 24 <= age <= 29:
        base *= 1.2
    elif age >= 35:
        base *= 0.5
    elif age >= 33:
        base *= 0.8

    # Contract efficiency intentionally absent as a multiplier: salary
    # enters only through the bounded prior in _valuation_ovr (above).
    # Cap burden is reported separately via contract_cap_cost_points()
    # and enforced as cost by the cap/floor gates.

    # Volatility tax: hotheads cost less, but a superstar is worth the headache.
    try:
        import reputation_system as _rs
        base *= _rs.volatility_trade_discount(player, perceived_ovr=ovr)
    except Exception:
        pass

    # Goalies: fewer roster spots, slight premium for starters (77+
    # overall; RE-ANCHOR -3, goalie generation deflated less).
    try:
        from game_classes import PlayerPosition
        if player.primary_position == PlayerPosition.GOALIE and ovr >= 77:
            base *= 1.15
    except Exception:
        pass

    # Performance adjustment (Muck 2026-10-01): "if an elite guy performs
    # like shit, will GM's take notice - nothing is guaranteed." Recent
    # game grades (0-100, most recent last) vs the expectation for the
    # player's level. A star grading like a depth guy takes a discount;
    # a depth guy grading like a star earns a premium. Bounded so a slump
    # dents value without nuking it, and neutral when there's no data
    # (fixtures, prospects, unscouted) so tests stay deterministic.
    try:
        # PD-14: AI judges form from the same visible last-5 game
        # ratings the user sees (form_rating), nothing hidden.
        from form_rating import game_ratings as _gr
        _ratings = _gr(player)
        _grades = [r * 10.0 for r in _ratings]
        if len(_grades) >= 3:
            _avg = sum(_grades) / len(_grades)
            # Expected grade is flat at 50 (meeting expectation): neutral
            # penalizes no one regardless of overall. Game grades are
            # already talent-normalized, so a rising bar double-counts
            # talent and taxes stars for average play (L5, Muck 2026-10-02).
            _expected = 50.0
            _gap = _avg - _expected
            if _gap < -10:
                base *= max(0.75, 1.0 + _gap / 100.0)
            elif _gap > 10:
                base *= min(1.25, 1.0 + _gap / 100.0)
    except Exception:
        pass

    # Unsigned-RFA rights at a signing impasse: risk-adjusted rights
    # value so a holdout is genuinely shoppable. The acquiring club must
    # still sign a player who already refused his own club, so his rights
    # trade below signed-player value. Additive -- every weight above is
    # untouched; only impasse RFAs (rfa_system.rfa_rights_at_impasse)
    # see this line.
    try:
        import rfa_system as _rfa_mod
        if _rfa_mod.rfa_rights_at_impasse(player):
            base *= RFA_IMPASSE_RIGHTS_MULT
    except Exception:
        pass

    base *= _contract_term_mult(player)
    base *= _trade_request_mult(player)
    base *= _availability_mult(player)
    return max(10, int(base))


def _availability_mult(player):
    """Injury/suspension discount (trade-exploit lane 2026-12-30).

    A season-ending LTIR star priced identically to his healthy self,
    so dumping your own injured player at full healthy value (or the
    AI selling one at full price) was free money. Real GMs discount
    games the buyer won't get. TUNING bands on games remaining out:
    injury >=40g x0.55, >=20 x0.75, >=10 x0.88, >=4 x0.95; suspension
    is shorter/known, so gentler: >=20 x0.80, >=10 x0.90, >=4 x0.96.
    """
    try:
        mult = 1.0
        games = int(getattr(player, "games_remaining_injured", 0) or 0)
        if getattr(player, "is_injured", False) or games > 0:
            if games >= 40:
                mult = min(mult, 0.55)
            elif games >= 20:
                mult = min(mult, 0.75)
            elif games >= 10:
                mult = min(mult, 0.88)
            elif games >= 4:
                mult = min(mult, 0.95)
        susp = int(getattr(player, "suspension_games_remaining", 0) or 0)
        if susp >= 20:
            mult = min(mult, 0.80)
        elif susp >= 10:
            mult = min(mult, 0.90)
        elif susp >= 4:
            mult = min(mult, 0.96)
        return mult
    except Exception:
        return 1.0


def _contract_term_mult(player):
    """Native R4 term premium: years of control are market currency."""
    try:
        c=getattr(player,"contract",None)
        if c is None: return 1.0
        try:
            if _rfa_system and _rfa_system.rfa_rights_at_impasse(player): return 1.0
        except Exception: pass
        raw=getattr(c,"years_remaining",None)
        if raw is None: return 1.0
        term=int(raw or 0)
        if term>=8: return 1.80
        if term==7: return 1.75
        if term==6: return 1.70
        if term==5: return 1.58
        if term==4: return 1.45
        if term==3: return 1.30
        if term==2: return 1.12
        if term==1: return 0.90 if _will_be_ufa_at_expiry(player,1) else 1.0
        return 0.60 if _will_be_ufa_at_expiry(player,0) else 1.0
    except Exception:
        return 1.0

def _trade_request_mult(player):
    try:
        wants=False
        try:
            from player_decision import wants_out as _wo
            wants=bool(_wo(player))
        except Exception: pass
        risk=float(getattr(player,"trade_request_risk",0) or 0)
        if wants: return 0.75
        if risk>=75: return 0.70
        if risk>=50: return 0.80
        if risk>=25: return 0.90
    except Exception: pass
    return 1.0

def player_trade_value_breakdown(player, perceiver_team=None, trade_context=False):
    """R3(b) (UI repairs): reasoning breakdown behind player_trade_value().

    Returns (total, components) where total == player_trade_value(player,
    perceiver_team) and components is a list of dicts in computation order:
        {'label': str, 'delta': int (pick-points vs running total),
         'detail': str (the specific input that drove it)}

    Granular like the engine function (Muck 2026-10-01): the base uses the
    perceiver's belief overall, never the tier label or sealed truth.

    Additive and read-only: the engine function above is untouched; this
    recomputes the identical math while recording each step so the
    "Analyze Trade Value" dialog can show WHY a player is worth what he
    is (attributes/OVR, age curve, potential, contract efficiency,
    volatility, goalie premium, RFA-impasse rights, recent performance).
    Never raises -- returns ([], total) best-effort on weird inputs.
    """
    comps = []
    # Granular base (mirrors player_trade_value): the dialog shows
    # the same number the engine uses.
    try:
        _ovr = _valuation_ovr(player, perceiver_team)
    except Exception:
        _ovr = 70.0
    try:
        base = max(0, (_ovr - 58) * 50)  # RE-ANCHOR centre, mirrors engine
    except Exception:
        base = 0
    running = base
    comps.append({
        'label': 'Base value',
        'delta': int(base),
        'detail': (f"{_ovr:.0f} scouted overall -> pick-points "
                   f"(a 1st-round pick ~= 1000)"),
    })

    try:
        age = getattr(player, 'age', 27)
    except Exception:
        age = 27
    try:
        grade = _perceived_potential_grade(player, perceiver_team)
        pot = _perceived_potential_bonus(player, perceiver_team)
    except Exception:
        grade, pot = 'F', 0
    _pot_add = 0
    if age <= 23:
        _pot_add = pot
    elif age <= 26:
        _pot_add = pot / 2
    if _pot_add:
        running += _pot_add
        comps.append({
            'label': 'Potential premium',
            'delta': int(_pot_add),
            'detail': (f"potential grade {grade} at age {age} "
                       f"({'full' if age <= 23 else 'half'} premium)"),
        })

    _age_mult, _age_why = 1.0, ""
    if age <= 23:
        _age_mult, _age_why = 1.3, "23-and-under"
    elif 24 <= age <= 29:
        _age_mult, _age_why = 1.2, "prime age 24-29"
    elif age >= 35:
        _age_mult, _age_why = 0.5, "35+ decline"
    elif age >= 33:
        _age_mult, _age_why = 0.8, "33-34 decline"
    if _age_mult != 1.0:
        _new = running * _age_mult
        comps.append({
            'label': 'Age curve',
            'delta': int(_new - running),
            'detail': f"{_age_why}: x{_age_mult:g}",
        })
        running = _new

    # Cap cost, separated (salary-leakage fix): shown for transparency,
    # zero delta -- exact salary must not move talent value, because it
    # was priced off true overall and leaks the sealed residual.
    try:
        _band = salary_band(player, perceiver_team)
        _cost = contract_cap_cost_points(player, perceiver_team)
        comps.append({
            'label': 'Contract cap cost (separated)',
            'delta': 0,
            'detail': (f"{_band} contract vs scouted expectation; "
                       f"cap-cost readout {_cost:+d} pick-points, "
                       f"not counted in talent value"),
        })
    except Exception:
        pass

    try:
        import reputation_system as _rs
        _vol_mult = float(_rs.volatility_trade_discount(
            player, perceived_ovr=_ovr))
    except Exception:
        _vol_mult = 1.0
    if _vol_mult != 1.0:
        _new = running * _vol_mult
        comps.append({
            'label': 'Volatility / character',
            'delta': int(_new - running),
            'detail': f"reputation volatility discount: x{_vol_mult:.2f}",
        })
        running = _new

    try:
        from game_classes import PlayerPosition
        _is_goalie = (player.primary_position == PlayerPosition.GOALIE
                      and _ovr >= 77)  # mirrors engine threshold
    except Exception:
        _is_goalie = False
    if _is_goalie:
        _new = running * 1.15
        comps.append({
            'label': 'Starting-goalie premium',
            'delta': int(_new - running),
            'detail': "80+ OVR goalie: x1.15 (few roster spots)",
        })
        running = _new

    # Performance adjustment (mirrors player_trade_value): recent form vs
    # expectation. "Nothing is guaranteed" -- a star in a slump discounts.
    try:
        from form_rating import game_ratings as _gr2
        _pgrades = [r * 10.0 for r in _gr2(player)]
        _perf_mult, _perf_why = 1.0, ""
        if len(_pgrades) >= 3:
            _pavg = sum(_pgrades) / len(_pgrades)
            # Flat 50: neutral penalizes no one (L5, Muck 2026-10-02).
            _pexp = 50.0
            _pgap = _pavg - _pexp
            if _pgap < -10:
                _perf_mult = max(0.75, 1.0 + _pgap / 100.0)
                _perf_why = (f"slump: form {_pavg / 10.0:.1f} \u2605 (last "
                             f"{len(_pgrades)}) vs 5.0 expected")
            elif _pgap > 10:
                _perf_mult = min(1.25, 1.0 + _pgap / 100.0)
                _perf_why = (f"heater: form {_pavg / 10.0:.1f} \u2605 (last "
                             f"{len(_pgrades)}) vs 5.0 expected")
    except Exception:
        _perf_mult, _perf_why = 1.0, ""
    if _perf_mult != 1.0:
        _new = running * _perf_mult
        comps.append({
            'label': 'Recent performance',
            'delta': int(_new - running),
            'detail': f"{_perf_why}: x{_perf_mult:.2f}",
        })
        running = _new

    try:
        import rfa_system as _rfa_mod
        _impasse = bool(_rfa_mod.rfa_rights_at_impasse(player))
    except Exception:
        _impasse = False
    if _impasse:
        _new = running * RFA_IMPASSE_RIGHTS_MULT
        comps.append({
            'label': 'RFA-impasse rights',
            'delta': int(_new - running),
            'detail': (f"unsigned RFA at a signing impasse: "
                       f"x{RFA_IMPASSE_RIGHTS_MULT:g} (buyer must still "
                       f"sign a player who refused his own club)"),
        })
        running = _new

    for _lbl,_mult in (('Contract term',_contract_term_mult(player)),
                       ('Trade-request discount',_trade_request_mult(player)),
                       ('Availability (injury/suspension)',
                        _availability_mult(player))):
        if _mult != 1.0:
            _new = running * _mult
            comps.append({'label':_lbl,'delta':int(_new-running),
                          'detail':f"x{_mult:g}"})
            running = _new
    total = max(10, int(running))
    return total, comps


# ---------------------------------------------------------------------------
# Trade-deadline freeze
# ---------------------------------------------------------------------------

def _trade_freeze_active(date_str, league=None):
    """(frozen, reason). Real NHL rule: the trade freeze runs from the
    deadline -- 40 days before the final day of the regular season
    (derived from the schedule; Mar 8 fallback) -- until the season ends.

    - On or before the deadline: trading is legal (deadline-day deals count).
    - After the deadline: frozen while the season that contained the deadline
      is still running. The season is over once league.season_year has
      rolled past the deadline's season (League.end_of_season increments
      it when the Cup is decided) -- so draft-floor and summer deals are
      legal, and a slow playoff sim stays frozen correctly.
    - July-September is unconditionally the offseason: no season runs
      then, so the freeze can't apply.
    - Unparseable/missing dates fail OPEN: QA harnesses and legacy
      callers without a game date aren't blocked by a gate that can't
      tell what day it is.
    """
    try:
        from datetime import date as _date
        _gd = _date.fromisoformat(str(date_str or "")[:10])
    except Exception:
        return False, ""
    # The deadline belongs to the season's second half: an Oct 2026 date
    # faces the 2027 deadline; a Feb 2027 date faces the 2027 deadline.
    _dy = _gd.year + (1 if _gd.month >= 10 else 0)
    try:
        from trade_deadline_manager import trade_deadline_date as _tdd
        _deadline = _tdd(league, deadline_year=_dy)
        if _deadline.year != _dy:
            # Stale schedule (previous season's): the derived date
            # belongs to the wrong season, so fall back to the Mar-8
            # constant for the season the game date actually faces.
            raise ValueError("stale schedule")
    except Exception:
        try:
            from datetime import date as _date2
            _deadline = _date2(_dy, 3, 8)
        except Exception:
            return False, ""
    if _gd <= _deadline:
        return False, ""
    if _gd.month in (7, 8, 9):
        return False, ""
    # The deadline's season started the previous fall: Mar 2027 belongs
    # to 2026-27 (season_year 2026). The freeze lifts when the league has
    # rolled into a later season.
    _deadline_season = _dy - 1
    try:
        _syr = int(getattr(league, "season_year", 0) or 0)
    except Exception:
        _syr = 0
    if _syr and _syr > _deadline_season:
        return False, ""
    # Belt and suspenders: a recorded Cup champion also lifts the freeze
    # (no code path sets league.playoff_bracket today, but a future one
    # might).
    try:
        _br = getattr(league, "playoff_bracket", None)
        if _br is not None and getattr(_br, "stanley_cup_champion", None):
            return False, ""
    except Exception:
        pass
    return True, (f"The trade deadline ({_deadline.isoformat()}) has "
                  f"passed -- the freeze lifts when the season ends.")


def trades_allowed(date_str, league=None) -> bool:
    """Public gate: is trading legal on this game date?"""
    frozen, _why = _trade_freeze_active(date_str, league)
    return not frozen


PROTECTION_HAIRCUT = {"top-3": 0.15, "top-10": 0.25, "lottery": 0.35}


def pick_trade_value(pick) -> int:
    """Trade value of a draft pick, refined from DraftPick.value.

    Pick protection is priced here (trade-exploit lane 2026-12-30):
    a lottery-protected 1st used to price as an unprotected 1st in
    every AI evaluation -- protection was stamped only at completion,
    after acceptance -- so protecting your pick was free insurance
    the AI paid full price for. Haircuts match the trade screen's
    display heuristic. DraftPick.value's flat conditional penalty is
    undone first so a stamped protected pick isn't discounted twice.
    """
    try:
        base = pick.value
    except Exception:
        base = 100
    try:
        _prot = str(getattr(pick, "protection", "") or "")
        _hair = PROTECTION_HAIRCUT.get(_prot)
        if _hair:
            if getattr(pick, "is_conditional", False):
                base += 200  # undo DraftPick.value conditional penalty
            base = int(round(base * (1.0 - _hair)))
    except Exception:
        pass
    # Known high picks are worth more than the round average. A
    # standings-projected slot (project_pick_slots) counts as knowledge;
    # the blind mid-round default does not pretend to be.
    overall = int(getattr(pick, 'projected_overall', 0) or 0) \
        or (getattr(pick, 'overall_pick', 0) or 0)
    if overall and 1 <= overall <= 10:
        base = int(base * (1.6 - overall * 0.06))  # 1st overall ~= 1.54x
    return max(25, int(base))


def project_pick_slots(league) -> int:
    """Standings-aware slot projection for 1st-round picks whose real
    draft order isn't set yet.

    An unknown 1st used to value as a blind #16 every time -- free
    lottery tickets for anyone trading with a basement club. Now the
    original club's league position implies a slot: lottery expected
    value for non-playoff clubs, reverse-points order for playoff clubs,
    regressed 40% toward #16 so nobody books a lottery ticket as a
    certainty. Stored on pick.projected_overall; cleared automatically
    once the real order is set (real slots always win in valuation).

    Returns the number of picks projected.
    """
    try:
        teams = list(getattr(league, "teams", None) or [])
        standings = getattr(league, "standings", None) or {}
        if not teams or not standings:
            return 0

        def _pts(t):
            try:
                s = standings.get(getattr(t, "team_name", ""), None) or {}
                return int(s.get("Points", 0) or 0)
            except Exception:
                return 0

        ordered = sorted(teams, key=_pts)  # worst -> best
        worst_rank = {}
        for _i, _t in enumerate(ordered):
            worst_rank[getattr(_t, "team_name", "")] = _i + 1  # 1 = worst

        try:
            _cur_draft_year = int(
                getattr(league, "draft_prospects_year", 0) or 0)
        except Exception:
            _cur_draft_year = 0
        if not _cur_draft_year:
            try:
                _cur_draft_year = int(
                    getattr(league, "season_year", 0) or 0)
            except Exception:
                pass

        def _slot_for(rank):
            # rank: 1 = worst team. Lottery clubs get lottery EV;
            # playoff clubs get reverse-points order. Both regressed
            # 40% toward #16 (uncertainty is honest).
            if rank <= 16:
                _ev = float(rank) + (2.0 if rank <= 11 else 0.7)
            else:
                _ev = float(rank)
            _proj = 0.6 * _ev + 0.4 * 16.0
            return max(1, min(32, int(round(_proj))))

        _order_cache = {}
        _n = 0
        for _t in teams:
            try:
                _picks_by_year = getattr(_t, "draft_picks", None) or {}
            except Exception:
                continue
            for _yr, _picks in list(_picks_by_year.items()):
                try:
                    _yr = int(_yr)
                except Exception:
                    continue
                if _yr in _order_cache:
                    _known = _order_cache[_yr]
                else:
                    try:
                        _known = bool(league.get_draft_order(_yr))
                    except Exception:
                        _known = False
                    _order_cache[_yr] = _known
                for _pk in list(_picks or []):
                    try:
                        if int(getattr(_pk, "round", 0) or 0) != 1:
                            continue
                        if _known:
                            # Real order exists -- it wins; drop any stale
                            # projection.
                            _pk.projected_overall = 0
                            continue
                        _orig = getattr(_pk, "original_team", "") or ""
                        _rank = worst_rank.get(_orig, 16)
                        _pk.projected_overall = _slot_for(_rank)
                        _n += 1
                    except Exception:
                        continue
        return _n
    except Exception:
        return 0


def asset_label(asset) -> str:
    """Human label for a player or pick asset."""
    from game_classes import DraftPick
    if isinstance(asset, DraftPick):
        desc = asset.description
        prot = protection_label(getattr(asset, "protection", ""))
        label = f"{desc} ({prot})" if prot else desc
        try:
            _proj = int(getattr(asset, "projected_overall", 0) or 0)
        except Exception:
            _proj = 0
        if _proj:
            try:
                from attribute_composites import talent_tier as _tier_fn2
                _ptier = _tier_fn2(_proj)
            except Exception:
                _ptier = "Decent"
            label += f" [proj. {_ptier}]"
        return label
    # Talent tier (Muck's directive 2026-10-01: the numeric overall is
    # never shown to the user -- this label appears in AI dialogue and
    # trade summaries).
    try:
        from attribute_composites import talent_tier_for_player as _ttfp4
        _atier = _ttfp4(asset)
    except Exception:
        _atier = "Decent"
    try:
        label = f"{asset.full_name} ({asset.primary_position.value}, {_atier})"
    except Exception:
        return str(asset)
    try:
        ret = int(getattr(asset, "retained_amount", 0) or 0)
        if ret > 0:
            label += f" [${ret / 1e6:.2f}M retained]"
    except Exception:
        pass
    return label


def asset_value(asset, perceiver_team=None, trade_context=False) -> int:
    from game_classes import DraftPick
    if isinstance(asset, DraftPick):
        return pick_trade_value(asset)
    # Granular belief valuation through the perceiver's scouts
    # (Muck 2026-10-01 tiers-are-overviews, priced on belief not truth).
    return player_trade_value(asset, perceiver_team=perceiver_team,
                              trade_context=trade_context)


# ---------------------------------------------------------------------------
# Team needs
# ---------------------------------------------------------------------------

def team_needs(team) -> List[str]:
    if _DAY_CACHE is not None:
        _hit = _DAY_CACHE['needs'].get(id(team))
        if _hit is not None:
            return list(_hit)
        _v = _team_needs_uncached(team)
        _DAY_CACHE['needs'][id(team)] = list(_v)
        return _v
    return _team_needs_uncached(team)


def _team_needs_uncached(team) -> List[str]:
    """Return position groups sorted weakest-first, e.g. ['C', 'RD', 'G'].

    Tier-based (Muck 2026-10-01): positional strength from tier
    representatives -- the AI reads its own roster the way the human does.
    """
    from game_classes import PlayerPosition
    groups = {'LW': [], 'C': [], 'RW': [], 'LD': [], 'RD': [], 'G': []}
    try:
        from attribute_composites import tier_proxy_overall as _tpo
    except Exception:
        _tpo = None
    for p in getattr(team, 'roster', []):
        try:
            pos = p.primary_position.value
        except Exception:
            continue
        key = 'G' if pos == 'G' else pos
        if key in groups:
            try:
                _ov = _tpo(p.overall_rating()) if _tpo else p.overall_rating()
            except Exception:
                _ov = 70
            groups[key].append(_ov)
    strength = {}
    for pos, ovrs in groups.items():
        ovrs = sorted(ovrs, reverse=True)
        top = ovrs[:2] if pos != 'G' else ovrs[:1]
        strength[pos] = sum(top) / len(top) if top else 0
    return sorted(strength, key=lambda k: strength[k])


# ---------------------------------------------------------------------------
# Evaluation + AI negotiation
# ---------------------------------------------------------------------------

@dataclass
class TradeEvaluation:
    user_value: int
    partner_value: int
    diff: int            # positive => user overpays
    ratio: float         # user_value / partner_value (value AI receives / value AI gives)
    label: str           # 'Fair', 'You overpay', 'They overpay', ...
    user_cap_ok: bool = True
    partner_cap_ok: bool = True


def scout_adjusted_value(player, team) -> int:
    """Trade value through a team's scouts' eyes (AI parity with the user).

    The user reads scout tips in the news feed and adjusts their own
    valuation by hand. AI GMs get the same ability mechanically:
    - A scout buy-tip on an incoming target: the AI sees the hidden
      value and prices him closer to it (won't sell low on a find they
      spotted, will pay up for one).
    - A scout sell-tip on one of their own: the AI sees regression
      coming and shops him while the league still sees surface stats.

    The edge scales with the scout's JPA -- an elite scout's read moves
    the needle more than a guess from a bad one. Bad scouts' ghost tips
    can mislead the AI exactly like they mislead a trusting human GM.

    Market ecology (wave 1): the edge is then scaled by the club's
    analytics_philosophy (0-100). An analytics-heavy front office
    prices process metrics aggressively; an old-school room mostly
    trusts the surface numbers. Each club keeps its own formula --
    the league never converges.
    """
    base = player_trade_value(player, perceiver_team=team)
    try:
        pid = getattr(player, "id", id(player))
        buy_tips = getattr(team, "scout_buy_tips", None) or {}
        sell_tips = getattr(team, "scout_sell_tips", None) or {}
        # Organizational philosophy: how much this front office trusts
        # process metrics. 0.05 (old-school) .. 0.95 (analytics-heavy).
        philo = max(0.05, min(0.95,
                              float(getattr(team, "analytics_philosophy",
                                            30.0) or 30.0) / 100.0))
        tip = buy_tips.get(pid)
        if tip is not None:
            jpa = tip.get("jpa", 10)
            # Elite eye: +25%; good: +15%; average: +8%; poor: +4%
            edge = 0.04 + 0.21 * (min(20, max(1, jpa)) - 1) / 19.0
            return int(base * (1.0 + edge * philo))
        tip = sell_tips.get(pid)
        if tip is not None:
            jpa = tip.get("jpa", 10)
            edge = 0.04 + 0.16 * (min(20, max(1, jpa)) - 1) / 19.0
            return int(base * (1.0 - edge * philo))
    except Exception:
        pass
    return base


def evaluate_trade(user_assets, partner_assets,
                   user_team=None, partner_team=None,
                   perceiver_team=None) -> TradeEvaluation:
    """Valuation for trade evaluation, through scout belief.

    perceiver_team (the deciding GM, e.g. ai_consider_trade) prices
    BOTH sides through its own scouts: its players exact, incoming
    pieces at belief. Without a perceiver, each side's outgoing assets
    are priced by the club receiving them (partner prices user_assets,
    user prices partner_assets) -- what each GM thinks he's getting.
    No path prices another club's player on sealed true overall.
    """
    user_assets = _dedupe_assets(user_assets)
    partner_assets = _dedupe_assets(partner_assets)
    if perceiver_team is not None:
        user_value = sum(asset_value(a, perceiver_team=perceiver_team)
                         for a in user_assets)
        partner_value = sum(asset_value(a, perceiver_team=perceiver_team)
                            for a in partner_assets)
    else:
        user_value = sum(asset_value(a, perceiver_team=partner_team)
                         for a in user_assets)
        partner_value = sum(asset_value(a, perceiver_team=user_team)
                            for a in partner_assets)
    diff = user_value - partner_value
    ratio = (user_value / partner_value) if partner_value else 0.0
    if not user_assets or not partner_assets:
        label = "Incomplete"
    elif abs(diff) <= max(60, user_value * 0.08):
        label = "Fair deal"
    elif diff > 0:
        label = "You overpay"
    else:
        label = "They overpay"
    return TradeEvaluation(user_value, partner_value, diff, ratio, label)


def _player_cap_hit(p) -> int:
    """Cap hit of a trade asset: the salary on its contract.

    Player carries no bare ``.salary`` attribute -- it lives on
    ``p.contract.salary``. The old code read ``getattr(p, 'salary', 0)``,
    which was always 0, so outgoing/incoming money never registered:
    an over-cap club failed the check on every deal, even pure
    salary dumps. This restores cap-shedding trades for both sides.

    Retained salary (p.retained_amount, kept as dead cap by a former
    club) lowers the hit for the player's current club.
    """
    try:
        contract = getattr(p, "contract", None)
        if contract is not None:
            # AAV, not bare salary: the signing bonus is cap money,
            # and an expired deal charges nothing.
            from salary_cap_system import player_aav
            return int(player_aav(p) or 0)
    except Exception:
        pass
    try:
        return int(getattr(p, "salary", 0) or 0)
    except Exception:
        return 0


def _effective_outgoing_hit(p) -> int:
    """Cap relief a club actually gets from moving this player.

    Wave B D45: always the player's full cap hit. A player on the waiver
    wire counts his full hit until his waiver clears (real NHL -- the old
    $0-while-on-wire shed was a loophole: waive the $8M problem Monday,
    trade Tuesday at phantom space, reclaim Thursday). The wire branch
    that returned $0 here is gone with the shed itself.
    """
    try:
        return _player_cap_hit(p)
    except Exception:
        return 0


def _retention_adjustment(assets, retention) -> int:
    """New dead-cap dollars a side keeps by retaining on outgoing assets.

    ``retention`` maps player id -> pct (1-50). Key format is normalized
    (int and str ids both match) -- callers disagree on key type and a
    missed lookup silently prices the deal WITHOUT the retention,
    flipping AI accept/reject on cap grounds. Pure helper so the cap
    check and the UI meter agree.
    """
    total = 0
    if not retention:
        return 0
    _norm = {}
    for _k, _v in (retention or {}).items():
        try:
            _norm[str(_k)] = _v
        except Exception:
            continue
    for p in _dedupe_assets(assets):
        if _is_pick(p):
            continue
        try:
            pct = float(_norm.get(str(getattr(p, "id", None)), 0) or 0)
        except Exception:
            pct = 0
        if pct > 0:
            total += int(round(_player_cap_hit(p) * min(pct, MAX_RETENTION_PCT) / 100.0))
    return total


def _cap_ok_after(team, outgoing, incoming, retention=None) -> bool:
    """Cap legality of a trade -- identical rule for AI and user.

    Dead-cap penalties count in the pre/post totals but never move as part
    of a player trade.

    - Club currently cap-compliant: the resulting total cap charge must
      stay at or under the cap.
    - Club currently OVER the cap: the trade is legal iff it STRICTLY
      reduces the total cap burden (a genuine salary shed), even if the
      club remains over afterward. Neutral or worsening deals are
      rejected -- you can't tread water or dig deeper while over.

    ``retention`` (optional, player id -> pct) models proposed
    retained-salary terms: the retaining side keeps that slice as dead
    cap, the receiving side's incoming hit drops by the same slice.
    """
    outgoing = _dedupe_assets(outgoing)
    incoming = _dedupe_assets(incoming)
    try:
        from salary_cap_system import gate_charge, effective_ceiling
        cap = int(effective_ceiling(team))
        if _DAY_CACHE is not None and id(team) in _DAY_CACHE['cap']:
            current = _DAY_CACHE['cap'][id(team)]
        else:
            current = int(gate_charge(team))
            if _DAY_CACHE is not None:
                _DAY_CACHE['cap'][id(team)] = current
    except Exception:
        return False  # fail closed: an unpriceable deal is not cap-legal
    # Outgoing relief is what the gate actually sheds: a buried AHL
    # contract only counts its buried charge, a prospect counts
    # nothing -- crediting either at full AAV was phantom relief that
    # let compliant clubs trade themselves over the cap.
    def _outgoing_relief(p):
        try:
            if p in (getattr(team, "prospects", None) or []):
                return 0
            if p in (getattr(team, "ahl_roster", None) or []):
                from salary_cap_system import minor_league_cap_charge
                return int(minor_league_cap_charge(p) or 0)
            if getattr(p, "emergency_filler", False):
                return 0  # cap-exempt at the gate
            if getattr(p, "on_waivers", False):
                from salary_cap_system import _expected_wire_charge
                return int(_expected_wire_charge(p) or 0)
        except Exception:
            pass
        return _effective_outgoing_hit(p)
    out_sal = sum(_outgoing_relief(p) for p in outgoing
                  if not _is_pick(p))
    in_sal = sum(_player_cap_hit(p) for p in incoming
                 if not _is_pick(p))
    # Retention: the retaining side's outgoing money partly stays home as
    # dead cap; the receiving side's incoming money drops by the same.
    kept_home = _retention_adjustment(outgoing, retention)
    relief_in = _retention_adjustment(incoming, retention)
    resulting = current - out_sal + kept_home + in_sal - relief_in
    # LTIR relief moves with the player: trading an LTIR man away drops
    # this club's ceiling by his relief contribution (hit - space at
    # placement), and acquiring one raises it by his. Pricing the deal
    # against the pre-trade ceiling let a compliant club swap a $10M
    # LTIR hit for a $9M player and land $9M over the real ceiling.
    def _ltir_contrib(p):
        try:
            if str(getattr(p, "ir_status", "None") or "None") != "LTIR":
                return 0
            space = int(getattr(p, "ltir_space_at_placement", 0) or 0)
            return max(0, _player_cap_hit(p) - space)
        except Exception:
            return 0
    cap_after = cap
    cap_after -= sum(_ltir_contrib(p) for p in outgoing
                     if not _is_pick(p)
                     and p in (getattr(team, "roster", None) or []))
    cap_after += sum(_ltir_contrib(p) for p in incoming
                     if not _is_pick(p))
    if current <= cap:
        return resulting <= cap_after
    # Over the cap: only a strict reduction of the OVERAGE is legal
    # (gate drop alone is not enough when the ceiling drops with it).
    return (resulting - cap_after) < (current - cap)


def _is_pick(asset) -> bool:
    from game_classes import DraftPick
    return isinstance(asset, DraftPick)


@dataclass
class AIResponse:
    decision: str  # 'accept', 'reject', 'counter'
    message: str
    # For counters: assets the AI wants ADDED to your offer, or will add itself
    want_added: list = field(default_factory=list)
    will_add: list = field(default_factory=list)
    # Rejection transparency (friction fix): machine-readable reason +
    # coarse closeness band + one actionable hint. Bands only -- never
    # the exact ratio/shortfall, so this can't be used to bisect the
    # AI's price to the dollar. Decisions/valuation unchanged.
    reason_code: str = ""   # ntc_veto|rivalry_closed|patience|value|empty
    closeness: str = ""     # close|short|far (value outcomes only)
    hint: str = ""


# ---------------------------------------------------------------------------
# GM trade mentality (Wave B: D31 untouchables + D40 rivalry gate + D42
# stinginess). One negotiation-psychology system, not three patches.
#
# Cross-stream coherence (talent-tiers branch, Muck's "AI sees tiers too"
# order): the value reads in this section use tier_label() -- which prefers
# attribute_composites.talent_tier_for_player() once that branch merges and
# mirrors its TALENT_TIERS table until then -- or the attribute-driven
# franchise_score(). Never raw overall_rating().
# ---------------------------------------------------------------------------

def tier_label(player) -> str:
    """Talent-tier label for a player ("Generational"/"Elite"/"Very good"/
    "Good"/"Decent").

    Cross-stream shim for the talent-tiers branch: prefers
    attribute_composites.talent_tier_for_player() when available; until that
    branch merges, mirrors its TALENT_TIERS thresholds exactly
    (Generational 88+, Elite 84-87, Very good 80-83, Good 76-79, Decent <76;
    RE-ANCHOR 2026-12-24 post-deflation, -4 with attribute_composites).
    Never raises.
    """
    try:
        from attribute_composites import talent_tier_for_player as _ttfp
        return _ttfp(player)
    except Exception:
        pass
    try:
        ovr = int(player.overall_rating())
    except Exception:
        return "Decent"
    if ovr >= 88:
        return "Generational"
    if ovr >= 84:
        return "Elite"
    if ovr >= 80:
        return "Very good"
    if ovr >= 76:
        return "Good"
    return "Decent"


def tier_index_of(player) -> int:
    """Ordinal of the player's talent tier (0 = Generational .. 4 = Decent).

    Prefers attribute_composites.tier_index() once the talent-tiers branch
    merges; mirrors its ordering until then. Never raises.
    """
    try:
        from attribute_composites import tier_index as _ti
        from attribute_composites import talent_tier_for_player as _ttfp
        return int(_ti(_ttfp(player)))
    except Exception:
        pass
    return {"Generational": 0, "Elite": 1, "Very good": 2,
            "Good": 3}.get(tier_label(player), 4)


#: franchise_score at/above this: the franchise tier -- untouchable
#: (ai_extension_planning._TRADE_TIERS: UNTOUCHABLE 80+).
UNTOUCHABLE_FRANCHISE_SCORE = 80.0


def _gm_staff_of(team):
    """The Staff entity holding the GM chair (role-name check). Never raises."""
    try:
        for s in getattr(team, "staff", None) or []:
            if getattr(getattr(s, "role", None), "name", "") == "GENERAL_MANAGER":
                return s
    except Exception:
        pass
    return None


def partner_gm_identity(partner_team):
    """GMIdentity for the evaluating club's GM (staff-derived; None if the
    chair is empty). Never raises."""
    try:
        from ai_gm_identity import gm_identity_from_staff
        staff = _gm_staff_of(partner_team)
        if staff is None:
            return None
        return gm_identity_from_staff(
            getattr(partner_team, "team_name", "") or "", staff)
    except Exception:
        return None


def asset_franchise_tiers(partner_team, partner_assets, ident=None):
    """Map asset id -> (tier label, franchise_score) for the evaluating
    club's pieces.

    franchise_score() is the attribute/personality-driven read (star power,
    potential, pedigree, homegrown status, the GM's own loyalty/patience) --
    the right currency for untouchability, which is a GM-relative judgement,
    not a league-wide number. Labels: UNTOUCHABLE / CORE / VALUED /
    GETTABLE. Never raises.
    """
    out = {}
    try:
        import ai_extension_planning as aep
        for a in partner_assets or []:
            try:
                if _is_pick(a):
                    continue
                label, _color, score = aep.trade_value_tier(a, ident, team=partner_team)
                out[getattr(a, "id", None)] = (label, float(score))
            except Exception:
                continue
    except Exception:
        pass
    return out


def _untouchable_names(partner_team, partner_assets, tiers):
    """Full names of UNTOUCHABLE-tier pieces among the requested assets."""
    names = []
    try:
        by_id = {getattr(a, "id", None): a for a in partner_assets or []}
        for aid, (label, _score) in (tiers or {}).items():
            if label == "UNTOUCHABLE" and aid in by_id:
                names.append(getattr(
                    by_id[aid], "full_name",
                    getattr(by_id[aid], "name", "that player")))
    except Exception:
        pass
    return names


def franchise_price_mult(asset, owning_team):
    """Price multiplier for franchise-caliber pieces (L6 best-of-both).

    The system identifies franchise players (franchise_score 80+), but the
    GM's loyalty determines the price: high loyalty = effectively
    untouchable (10x), medium = very expensive (4x), low = expensive but
    movable (2x). NOTE: there is no user-set manual-untouchables flag in
    the game today -- nothing reads or writes one; this loyalty-priced
    multiplier (plus the rivalry crown-jewel gate) is the whole
    untouchability mechanism. Never raises; returns 1.0 for non-franchise.
    Wired into ai_consider_trade's outgoing valuation and trade_market's
    ask/bid pricing (beta-blocker 3 fix).
    """
    try:
        from ai_extension_planning import franchise_score
        ident = partner_gm_identity(owning_team)
        score = franchise_score(asset, ident, team=owning_team)
        if score < 80.0:
            return 1.0
        try:
            _loy = getattr(ident, "loyalty", None)
            loyalty = 0.5 if _loy is None else float(_loy)
        except Exception:
            loyalty = 0.5
        if loyalty >= 0.8:
            return 10.0  # Effectively untouchable
        elif loyalty >= 0.5:
            return 4.0   # Very expensive
        else:
            return 2.0   # Expensive but movable
    except Exception:
        return 1.0


def franchise_priced_value(asset, owning_team) -> int:
    """Face trade value with the franchise premium applied: what the
    owning GM actually demands for this piece. Picks and non-franchise
    players price at face value. Finite and >= face value, always --
    the multiplier is one of {1, 2, 4, 10}. Never raises."""
    try:
        face = int(asset_value(asset, perceiver_team=owning_team))
    except Exception:
        return 0
    try:
        if _is_pick(asset):
            return face
        mult = float(franchise_price_mult(asset, owning_team))
        if not (1.0 <= mult <= 10.0):  # also rejects NaN/inf
            mult = 1.0
    except Exception:
        mult = 1.0
    return int(face * mult)


def rivalry_trade_gate(situational, partner_team, partner_assets,
                       ident=None, tiers=None):
    """Circumstantial rivalry gate: ("open" | "taxed" | "closed", tax_mult,
    reason). D40.

    Rivalry is circumstantial, never a blanket veto (never-blocked doctrine,
    Muck 2026-09-29): the same gate serves the direct-negotiation path here
    and the market path in trade_market.build_bid. Reads the intensity the
    caller already computed into situational['rivalry_intensity01'] (0 when
    the caller has no app context -- gate stays open, never blocks blind).

    - intensity < 0.60: open.
    - 0.60-0.84: taxed -- the tax scales with the GM's loyalty (a loyal GM
      guards his room; a mercenary barely notices the rivalry).
    - 0.85+ (bitter): the crown jewel is closed -- an UNTOUCHABLE-tier piece
      (the McDavid-to-Calgary rule) never moves between bitter rivals.
      Other pieces are heavily taxed. A rebuilding seller may still move
      veteran (VALUED/GETTABLE, age 30+) pieces: taxed, never closed. A
      contender never strengthens a rival: CORE-or-better pieces asked from
      a buyer/bubble club are closed at bitter intensity. Role players can
      always move between rivals.
    """
    try:
        inten = 0.0
        if isinstance(situational, dict):
            inten = float(situational.get("rivalry_intensity01", 0.0) or 0.0)
        inten = max(0.0, min(1.0, inten))
        if inten < 0.60:
            return "open", 1.0, ""
        try:
            loyalty = float(getattr(ident, "loyalty", 0.5) or 0.5)
        except Exception:
            loyalty = 0.5
        loyalty = max(0.0, min(1.0, loyalty))
        if inten < 0.85:
            tax = 1.0 + 0.05 * loyalty * ((inten - 0.60) / 0.25)
            return ("taxed", tax,
                    "Rivalry tax: bad blood between the clubs.")
        # Bitter rivals (0.85+).
        if tiers is None:
            tiers = asset_franchise_tiers(partner_team, partner_assets, ident)
        try:
            stance = ""
            if isinstance(situational, dict):
                stance = str(situational.get("stance", "") or "")
        except Exception:
            stance = ""
        # Highest franchise tier among the requested pieces.
        _rank = {"UNTOUCHABLE": 3, "CORE": 2, "VALUED": 1, "GETTABLE": 0}
        worst = "GETTABLE"
        try:
            for _aid, (_label, _score) in (tiers or {}).items():
                if _rank.get(_label, 0) > _rank.get(worst, 0):
                    worst = _label
        except Exception:
            pass
        # The crown jewel never moves between bitter rivals.
        if worst == "UNTOUCHABLE":
            return ("closed", 1.0,
                    "Not between our clubs -- he's the face of the "
                    "franchise.")
        # A contender never strengthens a bitter rival with a core piece.
        if worst == "CORE" and stance in ("buyer", "bubble"):
            return ("closed", 1.0,
                    "We're not sending a core piece to a rival chasing "
                    "the same Cup.")
        # A rebuilding seller may move veterans: taxed, never closed.
        tax = 1.0 + 0.08 * loyalty
        if stance == "seller":
            try:
                _vets = [a for a in partner_assets or []
                         if not _is_pick(a)
                         and int(getattr(a, "age", 0) or 0) >= 30]
                if _vets:
                    return ("taxed", tax,
                            "Rivalry tax: even a seller charges a rival "
                            "extra for a veteran.")
            except Exception:
                pass
        return ("taxed", tax, "Rivalry tax: bad blood between the clubs.")
    except Exception:
        return "open", 1.0, ""


def _coach_piece_fit01(coach, player) -> float:
    """How the head coach values this player for his system, 0..1.

    Uses reputation_system.coach_archetype_valuation when available;
    falls back to neutral 0.5. Never raises.
    """
    try:
        import reputation_system as rs
        v = rs.coach_archetype_valuation(coach, player)
        return max(0.0, min(1.0, float(v)))
    except Exception:
        return 0.5


def _stinginess_delta(partner_team, partner_assets, ident, tiers,
                      situational=None):
    """D42 stinginess adjustments to the greed threshold, as an additive
    delta (positive = drives a harder bargain). One read per piece:

    - CORE-tier pieces cost extra (+0.06): the GM guards his core.
    - The coach's system valuation: a piece the coach loves (+0.04 at
      fit >= 0.75) costs more; one he doesn't rate (-0.03 at fit <= 0.35)
      comes cheaper.
    - Player morale/situation: an unhappy player (morale < 40 or a trade
      request on file) is easier to pry (-0.05); a happy core piece (+0.02
      at morale > 75) costs more.
    - GM personality: loyal GMs (+0.03 at loyalty >= 0.7) guard their guys;
      aggressive deal-makers (-0.02 at aggression >= 0.7) move pieces.
    - Situation: a seller is motivated to move veterans 30+ (-0.04).

    Never raises.
    """
    delta = 0.0
    try:
        stance = ""
        if isinstance(situational, dict):
            stance = str(situational.get("stance", "") or "")
    except Exception:
        stance = ""
    try:
        from coach_practice import head_coach_of
        coach = head_coach_of(partner_team)
    except Exception:
        coach = None
    try:
        loyalty = float(getattr(ident, "loyalty", 0.5) or 0.5)
        aggression = float(getattr(ident, "aggression", 0.5) or 0.5)
    except Exception:
        loyalty, aggression = 0.5, 0.5
    if loyalty >= 0.7:
        delta += 0.03
    if aggression >= 0.7:
        delta -= 0.02
    try:
        for a in partner_assets or []:
            if _is_pick(a):
                continue
            try:
                label = (tiers or {}).get(getattr(a, "id", None),
                                         ("GETTABLE", 0.0))[0]
            except Exception:
                label = "GETTABLE"
            if label == "CORE":
                delta += 0.06
            # The coach's read on this specific player.
            try:
                fit = _coach_piece_fit01(coach, a)
            except Exception:
                fit = 0.5
            if fit >= 0.75:
                delta += 0.04
            elif fit <= 0.35:
                delta -= 0.03
            # The player's own situation.
            try:
                morale = int(getattr(a, "morale", 60) or 60)
            except Exception:
                morale = 60
            try:
                requested = bool(getattr(a, "transfer_requested", False))
            except Exception:
                requested = False
            if morale < 40 or requested:
                delta -= 0.05
            elif morale > 75:
                delta += 0.02
            # A seller is motivated to move veterans.
            try:
                age = int(getattr(a, "age", 0) or 0)
            except Exception:
                age = 0
            if stance == "seller" and age >= 30:
                delta -= 0.04
    except Exception:
        pass
    return max(-0.15, min(0.25, delta))


# D46b (exploit mitigation, retuned 2026-10-01 per Chris: realistic like
# real life): cap-service TOLL per $1M of payroll a sub-floor club absorbs
# BEYOND its floor shortfall, priced in draft-pick value. Real NHL
# behavior: clubs weaponize cap space -- they eat another team's dead
# money only for futures, never for free. Calibration: ~$1M of dead money
# costs roughly a mid-round pick (3rd ~= 250 pts, 4th ~= 125); ~$5M costs
# a 1st-rounder (1000 pts) -- the going rate for real cap dumps (e.g. a
# $6.25M x 1yr dump cost a 1st). The toll is demanded in picks via the
# counter builder below, not as flat greed. Tuning knob (flagged for Chris).
_DUMP_TOLL_PER_M46B = 200


def ai_consider_trade(partner_team, user_assets, partner_assets,
                      user_team=None, patience=1.0, situational=None,
                      retention=None, preview=False,
                      pick_protection=None) -> AIResponse:
    """Wrapper: pick-protection terms price into the evaluation.

    pick_protection ({pick id: code}) terms are stamped onto the
    incoming picks for the duration of the evaluation only, so
    pick_trade_value's haircut applies to the AI's decision (not
    just the UI display) and a declined deal leaves no flags on
    live picks. preview=True marks a read-only verdict (trade
    screen evaluate, shop validation): clause waivers are judged
    but never stamped onto contracts.
    """
    _stamped = []
    if pick_protection:
        try:
            _terms = {str(k): v for k, v in pick_protection.items()
                      if v in PROTECTION_HAIRCUT}
            for a in list(user_assets or []) + list(partner_assets or []):
                if _is_pick(a) and str(getattr(a, "id", "")) in _terms:
                    _stamped.append(
                        (a, getattr(a, "protection", "")))
                    a.protection = _terms[str(getattr(a, "id", ""))]
        except Exception:
            _stamped = []
    try:
        return _ai_consider_trade_inner(
            partner_team, user_assets, partner_assets,
            user_team=user_team, patience=patience,
            situational=situational, retention=retention,
            preview=preview)
    finally:
        for _pk, _old in _stamped:
            try:
                _pk.protection = _old
            except Exception:
                pass


def _ai_consider_trade_inner(partner_team, user_assets, partner_assets,
                             user_team=None, patience=1.0,
                             situational=None, retention=None,
                             preview=False) -> AIResponse:
    """AI GM evaluates your offer. Returns accept / reject / counter.

    patience: 1.0 = fresh talks. Drops each counter round; a tired GM
    drives a harder bargain (higher effective greed) and is likelier
    to walk away than counter.

    situational: optional dict from trade_storylines.situational_context()
    with a 'greed_mult' nudge (<1 = more eager, >1 = harder bargain).
    Purely additive -- None means classic behavior.

    retention: optional player id -> pct map of proposed retained-salary
    terms; the AI's cap check sees the reduced incoming hit, exactly
    like a real GM pricing retained money.
    """
    from game_classes import DraftPick
    user_assets = _dedupe_assets(user_assets)
    partner_assets = _dedupe_assets(partner_assets)
    # The AI evaluates through its own eyes: its players truly, the human's
    # fogged (same scouting fog the human gets). Tier-quantized throughout.
    ev = evaluate_trade(user_assets, partner_assets,
                        perceiver_team=partner_team)

    # Scout-adjusted valuation: the AI GM sees tipped players through
    # their scouts' eyes, exactly like a human reading the news feed.
    # A buy-tip on an incoming target raises what the AI thinks he's
    # worth (they won't give him up cheap / will pay for hidden value);
    # a sell-tip on their own outgoing piece lowers it (happy to move
    # a regression candidate at surface price).
    #
    # Franchise pricing (L6, beta-blocker 3): the partner's OWN outgoing
    # pieces carry franchise_price_mult() -- a franchise-caliber player
    # (franchise_score 80+) is demanded at 2x/4x/10x face value by GM
    # loyalty, in BOTH the face and scout-adjusted denominators, so the
    # premium can't be diluted by the blend. Incoming pieces price at
    # face/scout value: the offerer chose to put them on the table.
    # priced_partner_value is also the counter-shortfall basis below.
    priced_partner_value = ev.partner_value
    try:
        _fr_mult = {}
        for a in partner_assets:
            if _is_pick(a):
                _fr_mult[id(a)] = 1.0
            else:
                _m = float(franchise_price_mult(a, partner_team))
                _fr_mult[id(a)] = _m if 1.0 <= _m <= 10.0 else 1.0
        priced_partner_value = sum(
            asset_value(a, perceiver_team=partner_team) * _fr_mult[id(a)]
            for a in partner_assets)
        adj_incoming = sum(
            scout_adjusted_value(a, partner_team) if not _is_pick(a)
            else asset_value(a) for a in user_assets)
        adj_outgoing = sum(
            (scout_adjusted_value(a, partner_team) if not _is_pick(a)
             else asset_value(a, perceiver_team=partner_team))
            * _fr_mult[id(a)]
            for a in partner_assets)
        _face_ratio = (ev.user_value / priced_partner_value
                       if priced_partner_value else 0.0)
        _scout_ratio = (adj_incoming / adj_outgoing) if adj_outgoing else 0.0
        # Blend: scouts inform but don't override the base valuation.
        ratio = 0.5 * _face_ratio + 0.5 * _scout_ratio
    except Exception:
        ratio = ev.ratio
        priced_partner_value = ev.partner_value

    if not user_assets or not partner_assets:
        return AIResponse('reject', "There's nothing on the table yet.",
                          reason_code='empty',
                          hint='Put at least one asset on each side.')

    # Cap reality check (retention-aware: retained money costs the AI less)
    if not _cap_ok_after(partner_team, partner_assets, user_assets,
                         retention=retention):
        return AIResponse('reject',
                          f"We can't make the money work under the cap.",
                          reason_code='cap',
                          hint='Retain salary or send money back the '
                               'other way.')

    # D46 (Wave B): the salary floor is a hard league rule -- the AI never
    # trades ITSELF under it. (The user gets the day-advance floor gate
    # instead: he may dump salary intending to sign a replacement.) Only
    # the downward crossing counts: a club already under the floor isn't
    # made worse by a payroll-neutral move, and its compliance is owned
    # by the day gate (user) / _enforce_salary_floor (AI).
    try:
        from salary_cap_system import salary_floor_for_team as _floor46_fn
        _FLOOR46 = _floor46_fn(partner_team)
        _pre = _post = None
        try:
            from salary_cap_system import total_cap_charge as _tcc46
            _pre = int(_tcc46(partner_team) or 0)
            _post = _pre
            _post -= sum(_effective_outgoing_hit(a) for a in partner_assets
                         if not _is_pick(a))
            _post += sum(_player_cap_hit(a) for a in user_assets
                         if not _is_pick(a))
        except Exception:
            _pre = _post = None
        if (_pre is not None and _pre >= int(_FLOOR46)
                and _post < int(_FLOOR46)):
            return AIResponse(
                'reject',
                f"That drops us under the salary floor -- the league "
                f"office won't allow it.",
                reason_code='salary_floor',
                hint='Add salary going their way so they stay over '
                     'the floor.')
    except Exception:
        pass

    # D46b (exploit mitigation): a club already UNDER the floor is a
    # forced buyer of salary -- but its need is bounded by the
    # shortfall. Net payroll absorbed BEYOND the shortfall is a cap
    # service: in real life the taking club charges futures for it.
    # Salary that merely fills the shortfall stays free (genuine
    # mutual benefit -- it saves the club from the enforcer).
    # Computed up front: the toll stacks into greed (ratio units) so a
    # free dump can't auto-accept, and the counter builder below prices
    # it in draft picks. Never raises.
    _excess46b = 0
    _dump_toll46b = 0.0      # ratio units, stacks into greed
    _dump_toll_pts46b = 0    # value points, priced in picks by the counter
    try:
        from salary_cap_system import salary_floor_for_team as _floor46b_fn
        _FLOOR46b = _floor46b_fn(partner_team)
        from salary_cap_system import total_cap_charge as _tcc46b
        _pre46b = int(_tcc46b(partner_team) or 0)
        if _pre46b < int(_FLOOR46b):
            _short46b = int(_FLOOR46b) - _pre46b
            _in46b = sum(_player_cap_hit(a) for a in user_assets
                         if not _is_pick(a))
            _out46b = sum(_effective_outgoing_hit(a) for a in partner_assets
                          if not _is_pick(a))
            _excess46b = max(0, (_in46b - _out46b) - _short46b)
            if _excess46b > 0:
                _dump_toll_pts46b = int(_DUMP_TOLL_PER_M46B
                                       * (_excess46b / 1_000_000))
                _pv46b = int(getattr(ev, "partner_value", 0) or 0)
                if _pv46b > 0:
                    _dump_toll46b = _dump_toll_pts46b / _pv46b
    except Exception:
        _excess46b = 0
        _dump_toll46b = 0.0
        _dump_toll_pts46b = 0

    # R3(c): system-grounded rationale for every AI answer below. The
    # decisions are untouched -- only the message text gains specific,
    # real-input reasoning (needs, window, cap, age fit, rivalry).
    def _why_tail():
        try:
            pts = trade_talking_points(
                partner_team, user_assets, partner_assets,
                partner=user_team, situational=situational)
            return (" " + " ".join(pts)) if pts else ""
        except Exception:
            return ""

    # Trade protection: the AI GM knows his own room. A clause player the
    # user demands must agree to waive for the user's team -- if he won't,
    # the deal is dead, and the AI says so plainly.
    if user_team is not None:
        # Symmetric pre-accept surfacing: the user's own clause
        # players must waive for the partner -- check BEFORE the AI
        # accepts, not at execution (18 accepted-then-BLOCKED).
        for _v in trade_vetoes(user_team, partner_team, user_assets):
            _p = _v["player"]
            _ok, _why = will_waive_ntc(_p, user_team, partner_team)
            if not _ok:
                return AIResponse(
                    'reject', _why, reason_code='ntc_veto',
                    hint='A no-trade clause kills this as built -- '
                         'remove that player or pick a destination '
                         'he would accept.')
            if not preview:
                try:
                    _p.contract.ntc_waiver_for = getattr(
                        partner_team, 'team_name', '')
                except Exception:
                    pass
        for _v in trade_vetoes(partner_team, user_team, partner_assets):
            _p = _v["player"]
            _pname = getattr(_p, "full_name", str(_p))
            _ok, _why = will_waive_ntc(_p, partner_team, user_team)
            if not _ok:
                return AIResponse(
                    'reject', _why, reason_code='ntc_veto',
                    hint='A no-trade clause kills this as built -- '
                         'remove that player or pick a destination '
                         'he would accept.')
            if not preview:
                try:
                    _p.contract.ntc_waiver_for = getattr(
                        user_team, 'team_name', '')
                except Exception:
                    pass

    # --- GM trade mentality (Wave B: D31 + D40 + D42, one system) ---
    # Who this GM is, and how he values the pieces you're asking for.
    # franchise_score() is the attribute/personality read -- the right
    # currency for untouchability (a GM-relative judgement, never a raw
    # overall). All of this is additive: no situational dict, no identity
    # on file, and the negotiation below behaves exactly as before.
    _ident = partner_gm_identity(partner_team)
    _tiers = asset_franchise_tiers(partner_team, partner_assets, _ident)

    # D31 (revised L6, Muck 2026-10-02 "best of both worlds"): the system
    # identifies franchise-caliber pieces (franchise_score 80+), but the
    # GM makes the final call. Instead of a flat "not at any price"
    # rejection, franchise players carry a massive price multiplier
    # modulated by the GM's loyalty: a loyal GM prices them effectively
    # out of reach (true untouchable), a pragmatic GM prices them very
    # high but listenable for a franchise-altering offer. (There is no
    # user-set manual-untouchables flag in the game -- an earlier version
    # of this comment claimed one; nothing implements it.) The multiplier
    # was applied above in the valuation (priced_partner_value / ratio);
    # here we just flag names for the rejection message.
    _untouch = _untouchable_names(partner_team, partner_assets, _tiers)
    # (No flat rejection -- franchise pricing is handled in the valuation
    # layer via franchise_price_mult(), modulated by GM loyalty.)

    # D40 -- the circumstantial rivalry gate (open / taxed / closed).
    # Never a blanket veto: role players move between rivals; the crown
    # jewel and a contender's core piece don't (at bitter intensity).
    _gate, _gate_tax, _gate_why = rivalry_trade_gate(
        situational, partner_team, partner_assets, _ident, _tiers)
    if _gate == "closed":
        return AIResponse('reject', _gate_why + _why_tail(),
                          reason_code='rivalry_closed',
                          hint='This piece will not move to a rival; '
                               'ask about someone else.')

    # (ratio already scout-blended above)
    needs = team_needs(partner_team)
    # AI likes getting help at weak positions -- but the bonus
    # diminishes per additional need filled (P3 exploit mitigation):
    # stacking full +0.04 bonuses let sub-0.95 value deals clear when
    # the greed noise rolled low (1/6 accept at 0.906 vs 0/6 control).
    # First need fill +0.04, each further fill +0.02 -- fit still
    # counts, it just can't stack into a discount. Tuning change --
    # flagged for Chris.
    need_bonus = 0.0
    _need_fills = 0
    for a in user_assets:
        if _is_pick(a):
            continue
        try:
            if a.primary_position.value in needs[:2]:
                _need_fills += 1
                need_bonus += 0.04 if _need_fills == 1 else 0.02
        except Exception:
            pass
    # Cap (trade-exploit lane 2026-12-30): the bonus was unbounded, so
    # 20 junk need-position throw-ins (10 pts each, ratio 0.75) added
    # +0.42 and flipped a star deal from 0/30 to 23/30 accepts. Fit
    # counts for the first couple of fills, then it's just bodies.
    need_bonus = min(need_bonus, 0.08)
    # Gate D quantity-for-quality tax (2026-12-25): player value is
    # linear in perceived overall, so five 69-75 OVR fringe pieces
    # summed past an 88-91 OVR star and 9/36 such offers ACCEPTED
    # (qa_gate_d_economy_ai). Real GMs discount quantity: roster
    # slots are scarce and the best piece in a deal carries the
    # premium. Diminishing weights on incoming PLAYERS beyond the
    # best (picks stay full value -- futures don't take a roster
    # slot), plus a best-piece gap surcharge when the outgoing
    # headline is elite and nothing coming back is within 10 OVR
    # of him and no 1st-round pick headlines the return.
    _qty_factor = 1.0
    _gap_tax = 0.0
    try:
        _in_vals = sorted(
            (asset_value(a, perceiver_team=partner_team)
             for a in user_assets if not _is_pick(a)), reverse=True)
        if len(_in_vals) > 1 and sum(_in_vals) > 0:
            _w = (1.0, 0.70, 0.45, 0.25, 0.12, 0.06)
            # Tail must keep declining (was 0.15 -- the 7th body priced
            # ABOVE the 6th, so quantity spam re-accelerated).
            _weighted = sum(v * (_w[i] if i < len(_w) else 0.03)
                            for i, v in enumerate(_in_vals))
            _qty_factor = _weighted / sum(_in_vals)
        _out_best = max((_perceived_ovr(a, partner_team)
                         for a in partner_assets if not _is_pick(a)),
                        default=0.0)
        _in_best = max((_perceived_ovr(a, partner_team)
                        for a in user_assets if not _is_pick(a)),
                       default=0.0)
        _has_first = any(_is_pick(a)
                         and int(getattr(a, "round", 9) or 9) <= 1
                         for a in user_assets)
        if _out_best >= 84 and _in_best <= _out_best - 8 \
                and not _has_first:
            _gap_tax = 0.45
    except Exception:
        _qty_factor, _gap_tax = 1.0, 0.0
    effective = ratio * _qty_factor + need_bonus - _gap_tax

    # D42 -- the stinginess pass. The threshold is anchored at fair value
    # (1.0), not 0.95: the AI no longer sells at a 5% discount by default.
    # _stinginess_delta() then moves it piece by piece -- the coach's
    # system valuation, player morale/situation, GM personality
    # (loyalty/aggression), and team situation (sellers move veterans).
    # Low patience (late counter rounds) still pushes the demand higher
    # and can turn a would-be counter into a flat rejection.
    from gm_difficulty import for_obj as _gmd_for
    _gmd = _gmd_for(partner_team)
    greed = (1.0 + random.uniform(-0.02 - _gmd.noise, 0.06 + _gmd.noise)
             + _stinginess_delta(partner_team, partner_assets, _ident,
                                 _tiers, situational)) / max(patience, 0.35)
    # The rivalry gate's tax multiplies the threshold (D40): bad blood
    # costs extra, but never blocks -- an overwhelming offer still clears.
    greed *= _gate_tax
    # Situational nudge (standings stance, streaks, rivalries, deadline
    # urgency). Additive only; absent without a context dict.
    sit_mult = 1.0
    if isinstance(situational, dict):
        try:
            sit_mult = float(situational.get('greed_mult', 1.0))
        except Exception:
            sit_mult = 1.0
    greed *= sit_mult
    # D46b: the dump toll stacks onto the demand threshold (after the
    # multiplicative taxes) -- absorbing salary beyond the floor
    # shortfall costs the user real value, priced like the futures a
    # real club would charge for the cap service.
    greed += _dump_toll46b
    # Retained salary is not free (trade-exploit lane 2026-12-30):
    # retention terms used to move only the cap check, never the
    # price -- asking the partner to retain 50% cost nothing extra,
    # and retaining on your own outgoing player earned no credit.
    # Price both directions at the cap-service toll rate
    # (_DUMP_TOLL_PER_M46B pts per $1M-year, term capped at 4 years)
    # in ratio units against the priced demand.
    try:
        if retention and priced_partner_value:
            def _ret_pts(assets):
                _pts = 0.0
                _norm = {str(k): v for k, v in retention.items()}
                for _a in assets or []:
                    if _is_pick(_a):
                        continue
                    _pct = float(_norm.get(
                        str(getattr(_a, "id", None)), 0) or 0)
                    if _pct > 0:
                        _yrs = int(getattr(
                            getattr(_a, "contract", None),
                            "years_remaining", 1) or 1)
                        _dollars = _player_cap_hit(_a) * \
                            min(_pct, MAX_RETENTION_PCT) / 100.0
                        _pts += (_DUMP_TOLL_PER_M46B
                                 * (_dollars / 1_000_000)
                                 * max(1, min(_yrs, 4)))
                return _pts
            greed += (_ret_pts(partner_assets)
                      - _ret_pts(user_assets)) / priced_partner_value
    except Exception:
        pass
    greed *= _gmd.toughness  # GM difficulty: negotiation toughness

    if effective >= greed:
        return AIResponse('accept', "You've got a deal." + _why_tail(),
                          reason_code='value', closeness='close')

    # Build a counter: find the smallest user asset that balances it
    user_roster = [p for p in getattr(user_team, 'roster', [])
                   if p not in user_assets] if user_team else []
    user_picks = []
    if user_team:
        try:
            year = None
            for p in user_roster:
                pass
            picks_by_year = getattr(user_team, 'draft_picks', {})
            for yr, picks in picks_by_year.items():
                for pk in picks:
                    # BUG-017: never ask for dead paper -- expired picks
                    # can't be traded (can_be_traded False), so proposing
                    # one builds a counter the execute gate will kill.
                    if (getattr(pk, 'current_team', '') == getattr(user_team, 'team_name', '')
                            and pk.can_be_traded()):
                        user_picks.append(pk)
        except Exception:
            pass
    if patience < 0.55 and random.random() < (0.55 - patience):
        return AIResponse('reject',
                          "We've been around on this too long. I'm moving on.",
                          reason_code='patience',
                          hint='Let it cool off and come back with a '
                               'fresh, stronger offer later.')
    candidates = sorted(user_roster + user_picks,
                        key=lambda a: asset_value(a, perceiver_team=partner_team))
    # Shortfall against the franchise-priced demand, not face value --
    # otherwise a counter for a franchise piece would ask for the
    # face-value gap and the next round would re-price it anyway.
    shortfall = priced_partner_value * greed - ev.user_value
    # D42: counters demand the FULL shortfall. The old 0.7 factor let a
    # 74-cents-on-the-dollar offer through whenever the user owned one
    # mid-sized asset -- the AI negotiated against itself.
    # D46b (retune): the cap-service toll is priced in FUTURES. When the
    # demand includes a dump toll and the user holds tradable picks, the
    # counter asks for picks first -- the real-life price of eating dead
    # money -- smallest picks covering the toll, then the smallest asset
    # for any remaining hockey-value shortfall. With no picks to offer,
    # the standard single-asset counter below still applies (the toll
    # stays in the demand threshold, so the dump never clears for free).
    if _dump_toll_pts46b > 0 and user_picks:
        _toll_picks46b = []
        _toll_got46b = 0
        try:
            _by_val46b = sorted(user_picks, key=asset_value)
            # Prefer the single smallest pick that covers the toll (a
            # real GM pays one good pick, not a fistful of late-rounders);
            # combine top-down only when no single pick covers it.
            _single46b = next(
                (_p for _p in _by_val46b
                 if int(asset_value(_p) or 0) >= _dump_toll_pts46b),
                None)
            if _single46b is not None:
                _toll_picks46b = [_single46b]
                _toll_got46b = int(asset_value(_single46b) or 0)
            else:
                for _pk in sorted(user_picks, key=asset_value,
                                  reverse=True):
                    if _toll_got46b >= _dump_toll_pts46b:
                        break
                    _toll_picks46b.append(_pk)
                    _toll_got46b += int(asset_value(_pk) or 0)
        except Exception:
            _toll_picks46b, _toll_got46b = [], 0
        if _toll_picks46b and _toll_got46b >= _dump_toll_pts46b:
            _want46b = list(_toll_picks46b)
            _rest46b = shortfall - _toll_got46b
            _topup_ok46b = True
            if _rest46b > 0:
                _topup_ok46b = False
                for c in candidates:
                    if c in _toll_picks46b:
                        continue
                    try:
                        if asset_value(c, perceiver_team=partner_team) >= _rest46b:
                            _want46b.append(c)
                            _topup_ok46b = True
                            break
                    except Exception:
                        continue
            if _topup_ok46b:
                _plabels46b = ", ".join(asset_label(_p)
                                       for _p in _toll_picks46b)
                _exm46b = _excess46b / 1_000_000
                return AIResponse(
                    'counter',
                    f"We're doing you a favor eating ${_exm46b:.1f}M past "
                    f"what we need for the floor -- that kind of cap space "
                    f"costs futures. Add {_plabels46b} and we have a deal."
                    + _why_tail(),
                    want_added=_want46b, reason_code='value', closeness='close',
                    hint='Accept the counter or match its value.')
        # else: the user's picks can't cover the toll -- fall through to
        # the standard counter; the demand threshold still blocks a free
        # dump.
    for c in candidates:
        if asset_value(c, perceiver_team=partner_team) >= shortfall * 1.0:
            return AIResponse(
                'counter',
                f"Not quite. Throw in {asset_label(c)} and we have a deal."
                + _why_tail(),
                want_added=[c], reason_code='value', closeness='close',
                    hint='Accept the counter or match its value.')

    # Or the AI offers to sweeten from its side if you're close
    if effective >= greed - 0.15:
        partner_roster = [p for p in getattr(partner_team, 'roster', [])
                          if p not in partner_assets]
        sweeteners = sorted(partner_roster,
                            key=lambda a: asset_value(a, perceiver_team=partner_team))
        # D31: the AI never volunteers its untouchables as sweeteners.
        _sweet_tiers = asset_franchise_tiers(partner_team, sweeteners[:6],
                                             _ident)
        for s in sweeteners[:3]:
            try:
                _sl = _sweet_tiers.get(getattr(s, "id", None),
                                      ("GETTABLE", 0.0))[0]
            except Exception:
                _sl = "GETTABLE"
            if _sl == "UNTOUCHABLE":
                continue
            if asset_value(s, perceiver_team=partner_team) < (ev.user_value
                                 - priced_partner_value) * -0.5 + 200:
                # The AI GM knows his own room: a player whose clause vetoes
                # a move to your team is only offered if he'd waive -- and
                # the granted waiver is stamped so completion honors it.
                if trade_vetoes(partner_team, user_team, [s]):
                    ok, _why = will_waive_ntc(s, partner_team, user_team)
                    if not ok:
                        continue
                    if not preview:
                        try:
                            s.contract.ntc_waiver_for = getattr(
                                user_team, 'team_name', '')
                        except Exception:
                            pass
                return AIResponse(
                    'counter',
                    f"We're close. If you take {asset_label(s)} too, "
                    f"I'll do it." + _why_tail(),
                    will_add=[s], reason_code='value', closeness='close',
                    hint='Accept the counter or match its value.')

    # Value reject: say specifically what doesn't work for us (needs).
    _need_gap = ""
    try:
        _needs_now = team_needs(partner_team)[:2]
        _got = set()
        for _a in user_assets:
            try:
                if not _is_pick(_a):
                    _got.add(_a.primary_position.value)
            except Exception:
                pass
        _missing = [n for n in _needs_now if n not in _got]
        if _missing:
            _need_gap = (f" None of these pieces address our needs at "
                         f"{', '.join(_missing)}.")
    except Exception:
        pass
    _franchise_gap = ""
    if _untouch:
        _franchise_gap = (f" {', '.join(_untouch)} is the face of this "
                          f"franchise -- it would take a "
                          f"franchise-altering offer.")
    _band = ('close' if effective >= greed - 0.15 else
             'short' if effective >= greed - 0.35 else 'far')
    _hint = {'close': 'You are close -- one more meaningful piece '
                      'likely gets it done.',
             'short': 'A real sweetener is needed: a good pick or a '
                      'roster player, not a throw-in.',
             'far': 'This is well short. Rebuild the offer around a '
                    'premium asset or target a cheaper player.'}[_band]
    if _missing:
        _hint += f" They need help at {', '.join(_missing)}."
    return AIResponse('reject',
                      "We're too far apart on value. Come back with a real "
                      "offer." + _franchise_gap + _need_gap + _why_tail(),
                      reason_code='value', closeness=_band, hint=_hint)


# ---------------------------------------------------------------------------
# R3(c) (UI repairs): system-grounded trade rationale
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Bulk shop-player lever (improvement 4)
#
# One action shops a player to EVERY other club and returns ranked,
# buyer-validated offers; accept_best_shop_offer() executes the best.
# Replaces the old flow (Trade Block "Shop Player" showed an interest
# report with no accept path, so a deal meant opening a separate
# negotiation per club and guessing packages club by club).
#
# Each buyer builds its own package the way its GM prices things: target
# = scout-adjusted belief value of the shopped player, package filled
# greedily from expendable pieces (franchise-priced pieces are never
# offered) at a few price fractions, and only packages the buyer's own
# ai_consider_trade ACCEPTS survive -- so every ranked offer is a deal
# that club has already agreed to, and accepting is one click with no
# re-roll. Ranking is by value to the SELLER (seller-perceived talent
# value; cap hit shown separately, tie-break cheaper cap), consistent
# with the salary-leakage separation above.
# ---------------------------------------------------------------------------

@dataclass
class ShopOffer:
    team: object                 # buying club
    assets: list                 # assets the buyer sends the seller
    seller_value: int            # pick-points to seller (seller-perceived)
    cap_hit_in: int              # exact cap dollars coming to seller
    message: str = ""            # buyer's accept message
    agm_score: float = 0.0       # assistant-GM explanation score 0..100
    agm_why: str = ""            # assistant-GM top reason (why/risk)

    @property
    def team_name(self) -> str:
        return getattr(self.team, "team_name", "?")

    def summary(self) -> str:
        pieces = ", ".join(asset_label(a) for a in self.assets)
        return (f"{self.team_name}: {pieces} "
                f"({self.seller_value} pts, "
                f"${self.cap_hit_in / 1e6:.2f}M cap in)")


def _shop_candidates(buyer, target):
    """Expendable pieces a buyer may offer: its picks plus non-franchise
    players, each as (asset, buyer_cost, is_pick). Buyer cost is the
    franchise-priced value -- what giving the piece up costs that GM."""
    cands = []
    picks = []
    for _yr, _ps in (getattr(buyer, "draft_picks", None) or {}).items():
        picks.extend(_ps or [])
    for pk in picks:
        try:
            if getattr(pk, "is_expired", False):
                continue
            cands.append((pk, pick_trade_value(pk), True))
        except Exception:
            continue
    players = []
    for attr in ("roster", "ahl_roster", "prospects"):
        players.extend(getattr(buyer, attr, None) or [])
    priced = []
    for pl in players:
        try:
            if franchise_price_mult(pl, buyer) > 1.0:
                continue  # franchise piece: this GM won't offer him
            priced.append((pl, asset_value(pl, perceiver_team=buyer)))
        except Exception:
            continue
    # Bound the pool: biggest pieces (headline return) + smallest
    # (package filler), so a 50-man org stays cheap to shop against.
    priced.sort(key=lambda t: t[1], reverse=True)
    pool = priced[:10] + [t for t in priced[-10:] if t not in priced[:10]]
    cands.extend((pl, v, False) for pl, v in pool if v > 0)
    # Biggest first across picks and players (mixed return), picks win
    # ties -- they are the cleanest filler.
    cands.sort(key=lambda t: (-t[1], not t[2]))
    return cands


def _shop_package(cands, budget, max_assets):
    """Greedy fill toward budget in buyer-cost points, overshoot <=10%."""
    pkg, total = [], 0
    for asset, cost, _is_pk in cands:
        if len(pkg) >= max_assets or total >= budget:
            break
        if total + cost <= budget * 1.10:
            pkg.append(asset)
            total += cost
    return pkg


def shop_player(player, seller_team, teams=None, league=None,
                max_assets=4):
    """Shop `player` to all clubs in one action -> ranked [ShopOffer].

    teams defaults to league.teams; the seller is excluded. Only offers
    the buying club's ai_consider_trade accepts (and that leave the
    seller cap-legal) are returned, best-for-seller first. Pure: no
    assets move until accept_best_shop_offer(). Never raises on a
    malformed club -- that club simply makes no offer.
    """
    if teams is None:
        teams = getattr(league, "teams", None) or []
    owned = []
    for attr in ("roster", "ahl_roster", "prospects"):
        owned.extend(getattr(seller_team, attr, None) or [])
    if player not in owned:
        return []
    # Emergency fill-ins can't be traded (execute_trade hard-blocks);
    # shopping one only manufactures blocked offers.
    try:
        import roster_limits as _rl_shop0
        if _rl_shop0.is_emergency_filler(player):
            return []
    except Exception:
        pass
    offers = []
    _own_cache = _DAY_CACHE is None
    if _own_cache:
        begin_day_cache()
    try:
        for buyer in teams or []:
            if buyer is seller_team or getattr(buyer, "team_name", None) \
                    == getattr(seller_team, "team_name", None):
                continue
            try:
                # Executable-offer preflight (playtest 2026-12-24: 33
                # blocked vs 9 done): execute_trade hard-blocks clause
                # vetoes, emergency fillers and same-season flips, so
                # an offer containing any of those is not a real offer.
                # Filter at offer time, same rules as execute.
                if trade_vetoes(seller_team, buyer, [player], league):
                    continue
                target = scout_adjusted_value(player, buyer)
                if target <= 0:
                    continue
                cands = _shop_candidates(buyer, target)
                try:
                    import roster_limits as _rl_cand
                    _veto_ids = {id(v["player"]) for v in trade_vetoes(
                        buyer, seller_team,
                        [a for a, _c, _pk in cands if not _pk], league)}
                    cands = [(a, c, pk) for a, c, pk in cands
                             if pk or (id(a) not in _veto_ids
                                       and not _rl_cand.is_emergency_filler(a))]
                except Exception:
                    pass
                best = None
                # Descending price fractions; keep the accepted package
                # worth most TO THE SELLER (composition differs by
                # budget, so this is not just the first accept).
                for frac in (1.0, 0.92, 0.85, 0.78, 0.70):
                    pkg = _shop_package(cands, target * frac, max_assets)
                    if not pkg:
                        continue
                    if not _cap_ok_after(seller_team, [player], pkg):
                        continue
                    # Dress-minimum preflight (same guard execute_trade
                    # applies): a shopped offer the buyer/seller cannot
                    # legally dress after is not a real offer -- the
                    # top offer used to be unexecutable at Accept.
                    try:
                        import roster_limits as _rl_shop
                        _pkg_players = [a for a in pkg if not _is_pick(a)]
                        if _rl_shop.trade_breaks_dress_minimum(
                                buyer, _pkg_players,
                                _nhl_tier_incoming(seller_team,
                                                   [player]))[0]:
                            continue
                        if _rl_shop.trade_breaks_dress_minimum(
                                seller_team, [player],
                                _nhl_tier_incoming(buyer, pkg))[0]:
                            continue
                    except Exception:
                        pass
                    # Flip guard (execute_trade blocks same-season
                    # A->B->A reversals): preflight it here too.
                    try:
                        if _flip_blocked_reason(
                                league, seller_team, buyer,
                                [player], pkg, ""):
                            continue
                    except Exception:
                        pass
                    resp = ai_consider_trade(buyer, [player], pkg,
                                             user_team=seller_team,
                                             preview=True)
                    if getattr(resp, "decision", "") != "accept":
                        continue
                    seller_value = sum(
                        asset_value(a, perceiver_team=seller_team)
                        for a in pkg)
                    # Gate D winner's-curse cap (2026-12-25): shopping
                    # 31 buyers x 5 package fractions and keeping the
                    # max seller-perceived value compounds both clubs'
                    # scout-belief errors -- a 73 OVR / 1024-pt player
                    # drew a 2466-pt (2.4x) best offer, repeatable by
                    # shopping every roster player. Fog wins stay
                    # available up to 1.75x the seller's own valuation
                    # of his player; beyond that the buying GM's
                    # sanity check kills the package.
                    try:
                        _own_val = asset_value(
                            player, perceiver_team=seller_team)
                        if _own_val > 0 and seller_value > 1.75 * _own_val:
                            continue
                    except Exception:
                        pass
                    if best is None or seller_value > best.seller_value:
                        best = ShopOffer(
                            team=buyer, assets=list(pkg),
                            seller_value=int(seller_value),
                            cap_hit_in=sum(_player_cap_hit(a) for a in pkg
                                           if not _is_pick(a)),
                            message=getattr(resp, "message", ""))
                if best is not None:
                    offers.append(best)
            except Exception:
                continue
    finally:
        if _own_cache:
            end_day_cache()
    offers.sort(key=lambda o: (-o.seller_value, o.cap_hit_in,
                               o.team_name))
    # Assistant-GM explanation (assistant_gm_explain + category_overall
    # role fit): annotate, never re-rank -- seller_value stays the
    # ranking truth, the AGM layer explains fit/cap/risk per offer.
    try:
        import assistant_gm_explain as _agm
        import category_overall as _co
        _cands = []
        for _i, _o in enumerate(offers):
            _players = [a for a in _o.assets if not _is_pick(a)]
            _fit = 50.0
            _fit_note = ""
            if _players:
                _best = max(_players, key=lambda a: asset_value(
                    a, perceiver_team=seller_team))
                _prof = _co.explain(_best)
                _fit = float(_prof["best_role"][1])
                _fit_note = (f"{getattr(_best, 'full_name', '?')}: "
                             f"{_prof['archetype']}, best fit "
                             f"{_prof['best_role'][0]}")
            _cands.append(_agm.CandidateInput(
                candidate_id=f"shop-{_i}",
                title=f"{_o.team_name} offer",
                action="trade",
                player_name=getattr(player, "full_name", ""),
                fit_score=max(0.0, min(100.0, _fit)),
                fit_note=_fit_note,
                cap_delta=float(_o.cap_hit_in),
                age=(float(sum(int(getattr(a, 'age', 27) or 27)
                               for a in _players) / len(_players))
                     if _players else None),
                value_ratio=(_o.seller_value / max(
                    1.0, float(asset_value(player,
                                           perceiver_team=seller_team)))),
            ))
        if _cands:
            _cap_space = 0.0
            try:
                from salary_cap_system import cap_space as _cs
                _cap_space = float(_cs(seller_team) or 0)
            except Exception:
                pass
            _recs = _agm.explain_recommendations(
                _cands, _agm.TeamContext(
                    team_name=getattr(seller_team, "team_name", "Seller"),
                    cap_space=max(_cap_space, 0.0)))
            _by_id = {r.candidate_id: r for r in _recs}
            for _i, _o in enumerate(offers):
                _r = _by_id.get(f"shop-{_i}")
                if _r is not None:
                    _o.agm_score = float(_r.score)
                    _o.agm_why = (_r.why_bullets[0] if _r.why_bullets
                                  else _r.risk_summary)
    except Exception as _agme:
        print(f"shop AGM annotation failed: {_agme}")
    return offers


def accept_best_shop_offer(player, seller_team, offers, date_str="",
                           league=None, board=None):
    """One click: execute the best ranked offer. If execution preflight
    blocks it (clause veto, cap, freeze -- no assets move), fall through
    to the next offer. Returns (offer, CompletedTrade), or (None, last
    blocked result / None) when nothing could be executed."""
    last = None
    for offer in offers or []:
        try:
            result = execute_trade(seller_team, offer.team, [player],
                                   list(offer.assets), date_str=date_str,
                                   league=league, board=board)
        except Exception:
            continue  # malformed club/offer: fall through to next
        last = result
        if not str(getattr(result, "summary", "")).startswith("BLOCKED"):
            return offer, result
    return None, last


def shop_and_accept_best(player, seller_team, teams=None, league=None,
                         date_str="", board=None, max_assets=4):
    """The whole lever in one action: shop to all clubs, accept best.
    Returns (offers, accepted_offer_or_None, CompletedTrade_or_None)."""
    offers = shop_player(player, seller_team, teams=teams, league=league,
                         max_assets=max_assets)
    offer, result = accept_best_shop_offer(
        player, seller_team, offers, date_str=date_str, league=league,
        board=board)
    return offers, offer, result


def trade_talking_points(team, incoming, outgoing, partner=None,
                         situational=None, app=None):
    """Specific, system-grounded rationale sentences for a trade, from
    TEAM's perspective: INCOMING assets arrive, OUTGOING assets leave.

    Grounded in real inputs, never filler:
      - team_needs(): which positional needs the incoming pieces fill
      - contention window: situational notes (buyer/seller/bubble stance,
        streaks, deadline urgency) from trade_storylines
      - cap situation: cap-hit delta of the deal
      - roster construction: age/window fit of what's coming vs going
      - relationships/rivalry: rivalry-intensity + GM heat notes

    Returns a list of short sentences (possibly empty). Additive and
    read-only: it never changes any evaluation, only narrates it.
    Never raises.
    """
    points = []
    try:
        tname = getattr(team, 'team_name', '') or ''
        incoming = [a for a in (incoming or []) if a is not None]
        outgoing = [a for a in (outgoing or []) if a is not None]

        # Situational notes (stance, streaks, rivalry, deadline, GM heat).
        notes = []
        try:
            if isinstance(situational, dict):
                notes = list(situational.get('notes', []) or [])
            elif app is not None:
                import trade_storylines as _ts
                _ctx = _ts.situational_context(app, team, partner)
                notes = list((_ctx or {}).get('notes', []) or [])
        except Exception:
            notes = []

        # -- Team needs: who fills what -----------------------------------
        try:
            needs = team_needs(team)[:2]
        except Exception:
            needs = []
        _filled = []
        try:
            from game_classes import DraftPick
            for a in incoming:
                if isinstance(a, DraftPick):
                    continue
                try:
                    pos = a.primary_position.value
                except Exception:
                    continue
                if pos in needs and pos not in [f[0] for f in _filled]:
                    _filled.append((pos, getattr(a, 'full_name',
                                                str(a))))
        except Exception:
            pass
        for pos, nm in _filled:
            points.append(
                f"{nm} fills our biggest need at {pos}.")

        # -- Contention window ---------------------------------------------
        for n in notes:
            _nl = str(n).lower()
            if 'cup run' in _nl:
                points.append("We're buying for a Cup run.")
                break
            if _nl.startswith('selling'):
                points.append("We're selling and stockpiling futures.")
                break
            if 'playoff hunt' in _nl:
                points.append("We're in the playoff hunt.")
                break
        # Streak / deadline urgency notes, verbatim-flavored but short.
        for n in notes:
            _nl = str(n).lower()
            if 'skid' in _nl and 'shake-up' in _nl:
                points.append(f"We're {n.split('--')[0].strip()} -- "
                              f"something has to change.")
                break
            if 'deadline looming' in _nl:
                points.append("The deadline is looming -- we're motivated.")
                break

        # -- Cap situation --------------------------------------------------
        try:
            _in_hit = sum(_player_cap_hit(p) for p in incoming)
            _out_hit = sum(_player_cap_hit(p) for p in outgoing)
            _delta = _in_hit - _out_hit
            if _delta <= -1_000_000:
                points.append(f"It clears ${_delta * -1 / 1e6:.1f}M "
                              f"off our books.")
            elif _delta >= 2_000_000:
                points.append(f"It adds ${_delta / 1e6:.1f}M to our cap, "
                              f"which we can absorb.")
        except Exception:
            pass

        # -- Roster construction: age/window fit -----------------------------
        try:
            from game_classes import DraftPick as _DP
            _in_ages = [int(getattr(p, 'age', 27) or 27)
                        for p in incoming
                        if not isinstance(p, _DP)]
            _out_ages = [int(getattr(p, 'age', 27) or 27)
                         for p in outgoing
                         if not isinstance(p, _DP)]
            _in_picks = sum(1 for p in incoming
                            if isinstance(p, _DP))
            if _in_ages and _out_ages:
                _d = (sum(_out_ages) / len(_out_ages)
                      - sum(_in_ages) / len(_in_ages))
                if _d >= 3:
                    points.append("It gets us younger where it matters.")
                elif _d <= -3:
                    points.append("It adds win-now, prime-age talent.")
            if _in_picks and not _in_ages:
                points.append("It's about the futures coming back.")
        except Exception:
            pass

        # -- Relationships / rivalry ----------------------------------------
        for n in notes:
            _nl = str(n).lower()
            if 'rival' in _nl:
                _pn = getattr(partner, 'team_name', '') or 'you'
                points.append(f"Dealing with {_pn} isn't easy for us -- "
                              f"the hockey fit has to win out.")
                break
        for n in notes:
            _nl = str(n).lower()
            if 'respect' in _nl or 'heat' in _nl or 'grudge' in _nl:
                points.append("There's history between our front offices, "
                              "which cuts both ways.")
                break

        # -- Category fit / trade-brain class / GM posture ---------------
        # (revolutionary systems, narrative only: pricing already runs
        # through ai_gm_identity + evaluate_trade, so these explain the
        # hockey fit without double-counting personality in the price.)
        try:
            import category_overall as _co_tp
            from game_classes import DraftPick as _DP_tp
            for a in incoming:
                if isinstance(a, _DP_tp):
                    continue
                _prof = _co_tp.explain(a)
                points.insert(0, f"{getattr(a, 'full_name', 'He')} is a "
                                 f"{_prof['archetype'].lower()} -- best "
                                 f"fit {_prof['best_role'][0].lower()}.")
                break
        except Exception:
            pass
        try:
            import trade_brain as _tb_tp
            from game_classes import DraftPick as _DP_tb
            for a in incoming:
                if isinstance(a, _DP_tb):
                    continue
                _cls = _tb_tp.classify_asset(a, team=team)
                if _cls.get("classification") == "wanted" \
                        and _cls.get("reasons"):
                    points.append(f"Our board has him as a wanted piece: "
                                  f"{_cls['reasons'][0]}.")
                elif _cls.get("classification") == "dump":
                    points.append("Honestly, he's a cap dump to us -- "
                                  "the money is the hard part.")
                break
        except Exception:
            pass
        try:
            import adaptive_personalities as _ap_tp
            _w = int(getattr(team, 'wins', 0) or 0)
            _l = int(getattr(team, 'losses', 0) or 0)
            _otl = int(getattr(team, 'ot_losses', 0) or 0)
            _gp = _w + _l + _otl
            if _gp >= 10:
                _wp = (_w + 0.5 * _otl) / _gp
                _post = _ap_tp.gm_trade_posture(
                    "balanced", _wp, contention=min(1.0, _wp + 0.15))
                if _post["stance"] == "buyer":
                    points.append("We're buying -- help now is worth "
                                  "more to us than futures.")
                elif _post["stance"] == "seller":
                    points.append("We're selling -- futures matter more "
                                  "than help today.")
        except Exception:
            pass

        # League-memory callback: past fleecings / eliminations
        # between these clubs, when the league is reachable via app
        # (incoming-offer rationale). Read-only narration; the
        # surfacing counter persists in revolutionary_state.
        try:
            _league_tp = getattr(app, 'league', None)
            if _league_tp is None:
                _league_tp = getattr(
                    getattr(app, 'game_manager', None), 'league', None)
            if _league_tp is not None and partner is not None:
                import revolutionary_systems as _rev_tp
                _season_tp = getattr(_league_tp, 'season_year', None)
                for _line in _rev_tp.memory_callback_lines(
                        _league_tp, team, partner,
                        season=_season_tp, limit=1):
                    points.append(_line)
        except Exception:
            pass

        # De-dupe while preserving order; cap at 3 sentences.
        seen, uniq = set(), []
        for p in points:
            if p not in seen:
                seen.add(p)
                uniq.append(p)
        return uniq[:3]
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Execution + history
# ---------------------------------------------------------------------------

@dataclass
class CompletedTrade:
    date: str
    team_a: str
    team_b: str
    a_gave: List[str]
    b_gave: List[str]
    summary: str


# ============================================================================
# CONTRACT CLAUSE NEGOTIATION -- shared by user talks, AI signings, and both
# contract UIs. One valuation so nobody gets a private mechanic.
# ============================================================================

CLAUSE_KINDS = ("none", "nmc", "ntc", "mntc")

# Fraction of the player's market rate a clause is "worth" to him per year.
_CLAUSE_FRAC = {"nmc": 0.07, "ntc": 0.05, "mntc": 0.03, "none": 0.0}


def clause_eligible(player) -> bool:
    """Real NHL: only UFA-eligible players may hold trade protection.

    A player must be at least 27 years old at the start of the league year
    or have 7+ accrued pro seasons (the same bar as unrestricted free
    agency). Protection can kick in for the UFA years of a longer deal --
    the game models that as eligibility at signing time for simplicity.
    """
    try:
        age = int(getattr(player, "age", 0) or 0)
    except Exception:
        age = 0
    try:
        svc = int(getattr(player, "seasons_played", 0) or 0)
    except Exception:
        svc = 0
    return age >= 27 or svc >= 7


def clause_demand_score(player, team=None, league=None):
    """0..1 -- how hard this player pushes for trade protection in talks.

    Driven by leverage (established stars), age (veterans want stability),
    and loyalty (low-loyalty players want contractual control). Kids and
    journeymen don't get to ask -- and anyone below UFA eligibility
    (27+ / 7 seasons) can't hold a clause at all, so demand is zero.
    """
    try:
        if not clause_eligible(player):
            return 0.0
    except Exception:
        pass
    score = 0.0
    try:
        from attribute_composites import talent_tier as _tier_fn3
        from attribute_composites import tier_index as _ti_fn3
        _p_tier = _tier_fn3(player.overall_rating())
        _p_tidx = _ti_fn3(_p_tier)
    except Exception:
        _p_tidx = 4
    age = getattr(player, "age", 27)
    # Tier-based star bands (was 85/80/75 raw): a player knows his own
    # standing coarsely -- Generational/Elite/Very good, Good, Decent.
    if _p_tidx <= 2:
        score += 0.45
    elif _p_tidx == 3:
        score += 0.25
    else:
        score += 0.10
    if age >= 32:
        score += 0.25
    elif age >= 29:
        score += 0.15
    try:
        from reputation_system import contract_loyalty
        if contract_loyalty(player) < 0.35:
            score += 0.15
    except Exception:
        pass
    # Cup-chasing veterans on contenders would rather keep their options
    # open than lock in -- slight cooling.
    try:
        if team is not None and league is not None \
                and _team_points_pct(team, league) >= 0.60 and age >= 33:
            score -= 0.10
    except Exception:
        pass
    return max(0.0, min(1.0, score))


def clause_annual_value(player, kind):
    """Dollar value the player attaches to a clause, per year.

    A star's NMC is worth real money to him (~7% of his market rate);
    a depth player's clause barely moves the needle.
    """
    if kind in (None, "none"):
        return 0
    try:
        from salary_cap_system import league_minimum_salary as _min_fn2
        from attribute_composites import tier_proxy_overall as _tpo2
        _q = _tpo2(player.overall_rating())
        base = max(_min_fn2(), (_q - 60) * 250_000)
    except Exception:
        base = 1_000_000
    frac = _CLAUSE_FRAC.get(kind, 0.0)
    return int(base * frac)


def clause_acceptance_bonus(player, kind):
    """0..0.2 bump to a probabilistic acceptance roll, scaled by demand."""
    if kind in (None, "none"):
        return 0.0
    return 0.20 * clause_demand_score(player)


def clause_offer_label(kind, list_size=10):
    if kind == "nmc":
        return "no-movement clause"
    if kind == "ntc":
        return "full no-trade clause"
    if kind == "mntc":
        return f"modified no-trade ({list_size}-team list)"
    return "no trade protection"


def apply_clause_to_contract(contract, kind, list_size=10, player=None):
    """Stamp a negotiated clause onto a fresh contract. Returns True.

    player (optional): when given, the real UFA-eligibility bar applies --
    a 23-year-old can't walk away with a no-movement clause.
    """
    if contract is None or kind in (None, "none"):
        return False
    try:
        if player is not None and not clause_eligible(player):
            return False
    except Exception:
        pass
    try:
        if kind == "nmc":
            contract.no_movement_clause = True
        else:
            contract.no_trade_clause = True
            if kind == "mntc":
                contract.modified_ntc_teams = int(list_size or 10)
        return True
    except Exception:
        return False


def execute_trade(user_team, partner_team, user_assets, partner_assets,
                  date_str="", league=None, board=None, retention=None) -> CompletedTrade:
    """Move players and picks. Assumes the deal was accepted.

    league/board are optional: when provided (user-involved deals), the
    trade's fallout is scored -- GM stature moves, the fleeced GM holds a
    personal grudge, and the board logs it via record_big_event. The asset
    movement itself is untouched.

    retention (optional, player id -> pct): retained-salary terms.
    Preflighted BEFORE the move (an illegal term blocks the whole deal);
    applied after, with the retaining club being whichever side traded the
    player away. Real NHL limits (50% per deal, 3 slots, 15% aggregate,
    max two retaining clubs, one-year reacquire ban) are enforced.

    No-trade/no-movement preflight: a clause veto in either direction that
    was never waived (contract.ntc_waiver_for) kills the deal BEFORE any
    asset moves -- the returned CompletedTrade carries the veto in its
    summary and moves nothing.

    League-office validation: the completed deal must also leave both
    clubs cap-legal (with the over-cap shedding exception), and every
    asset must actually be owned by the side trading it. Anything illegal
    blocks the whole deal; no assets move.
    """
    from game_classes import DraftPick

    user_assets = _dedupe_assets(user_assets)
    partner_assets = _dedupe_assets(partner_assets)

    # True-CBA 75-day double-retention clock: regular-season windows from
    # the league schedule (opening night -> last game), so the clock
    # counts real regular-season days and pauses in summer.
    _season_windows = regular_season_windows(league)

    def _blocked(summary):
        return CompletedTrade(
            date=date_str, team_a=user_team.team_name,
            team_b=partner_team.team_name, a_gave=[], b_gave=[],
            summary=f"BLOCKED: {summary} No assets moved.")

    # Structural legality: no self-trades, no empty-side gifts, and the
    # same asset cannot be on both sides (direct-call round 3 -- the
    # negotiation/UI layers already refused these; the engine didn't).
    if user_team is partner_team or (
            getattr(user_team, "team_name", None)
            and getattr(user_team, "team_name", None)
            == getattr(partner_team, "team_name", None)):
        return _blocked("A club can't trade with itself.")
    if not user_assets or not partner_assets:
        return _blocked("Both sides must put at least one asset "
                        "on the table.")
    _u_keys = {(("pick" if _is_pick(a) else "player"),
                str(getattr(a, "id", "") or id(a))) for a in user_assets}
    _both = _u_keys & {(("pick" if _is_pick(a) else "player"),
                         str(getattr(a, "id", "") or id(a)))
                        for a in partner_assets}
    if _both:
        return _blocked("The same asset can't be on both sides "
                        "of the deal.")

    # Trade-deadline freeze (real NHL): no deals after March 8 while the
    # season that contained the deadline is still running. Deadline-day
    # deals are legal; once the season rolls (or it's plainly summer),
    # draft-floor and summer deals are legal. This is the canonical choke
    # point -- SP, AI, MP, and draft-day paths all execute here, so one
    # gate covers every one of them.
    _frozen, _freeze_why = _trade_freeze_active(date_str, league)
    if _frozen:
        return _blocked(_freeze_why)
    # Holiday roster freeze (real NHL: Dec 20-27). One rulebook in
    # transaction_windows.py; the deadline freeze above keeps its own
    # league/season-year context.
    try:
        import transaction_windows as _tw
        if _tw.holiday_freeze_active(date_str):
            return _blocked("The holiday roster freeze is in effect "
                            "(Dec 20-27) -- no trades.")
    except Exception:
        pass

    # -- Asset ownership: you can't trade what you don't own. Tradeable
    # players live on three lists (roster, ahl_roster, prospects) -- the
    # trade UIs resolve assets across all three, so the gate must too.
    _tradeable_lists = ("roster", "ahl_roster", "prospects")
    for _src_team, _assets in ((user_team, user_assets),
                               (partner_team, partner_assets)):
        _sname = getattr(_src_team, "team_name", "?")
        _all_owned = []
        for _attr in _tradeable_lists:
            _all_owned.extend(getattr(_src_team, _attr, None) or [])
        for a in _assets or []:
            if isinstance(a, DraftPick):
                if str(getattr(a, "current_team", "") or "") != str(_sname):
                    return _blocked(
                        f"{_sname} doesn't own the "
                        f"{getattr(a, 'year', '?')} {getattr(a, 'round', '?')}"
                        f" round pick it offered.")
                # BUG-016: expired picks are dead paper -- the draft they
                # belonged to already happened. Block them outright (the
                # value guard alone wouldn't stop a hand-typed deal).
                try:
                    _expired = bool(a.is_expired)
                except Exception:
                    _expired = False
                if _expired:
                    return _blocked(
                        f"The {getattr(a, 'year', '?')} "
                        f"{getattr(a, 'round', '?')} round pick is expired "
                        f"-- that draft already happened.")
            elif a not in _all_owned:
                _pname = getattr(a, "full_name", str(a))
                return _blocked(
                    f"{_pname} isn't on {_sname}'s roster, AHL roster, "
                    f"or prospect list.")

    # R1 (roster limits): emergency fill-ins are league-exception recalls,
    # not trade assets -- they can never be moved. Otherwise trades carry
    # NO roster vetoes (Eastside-style, Chris's call 2026-10-02): clubs
    # routinely chain moves -- deal A brings the assets that deal B flips --
    # so a trade is never blocked for roster size. The 50-contract limit,
    # the 23-man max, and the dressed minimum are enforced AFTER the deal
    # by the day gates (user) and auto-compliance (AI); short lineups are
    # auto-filled. Blocking the trade would kill legitimate multi-move
    # strategy for no reason.
    try:
        import roster_limits as _rl
        for _src_team, _assets in ((user_team, user_assets),
                                   (partner_team, partner_assets)):
            for a in _assets or []:
                if isinstance(a, DraftPick):
                    continue
                if _rl.is_emergency_filler(a):
                    _pname = getattr(a, "full_name", "The emergency fill-in")
                    return _blocked(
                        f"{_pname} is an emergency fill-in -- league-exception "
                        f"recalls can't be traded.")
    except Exception:
        pass
    except Exception:
        pass

    # Prospect rights (trade-exploit lane 2026-12-30): an unsigned
    # prospect's rights are the asset. Expired rights are dead paper
    # (async path already blocks them; SP execute didn't), and rights
    # held by a third club can't be sold by this one. Live rights
    # transfer to the acquiring club below -- previously rights_team
    # stayed with the seller, so the buyer could never sign him
    # (sign_drafted_prospect checks rights_team) and the seller no
    # longer held him: full value paid for an unsignable asset.
    for _src_team, _assets in ((user_team, user_assets),
                               (partner_team, partner_assets)):
        _sname = str(getattr(_src_team, "team_name", "") or "")
        for a in _assets or []:
            if isinstance(a, DraftPick):
                continue
            _rights = str(getattr(a, "rights_team", "") or "")
            if not _rights:
                continue
            _yrs = int(getattr(getattr(a, "contract", None),
                               "years_remaining", 0) or 0)
            if _yrs > 0:
                continue  # signed player: stale rights stamp, ignore
            if _rights != _sname:
                return _blocked(
                    f"{getattr(a, 'full_name', 'That prospect')}'s "
                    f"rights are held by {_rights}, not {_sname}.")
            _exp = int(getattr(a, "rights_expiry_year", 0) or 0)
            if _exp:
                _syr = _season_year(league)
                _expired = bool(_syr and _syr >= _exp)
                if not _expired and not _syr:
                    # No league season: rights die June 1 of the
                    # expiry year.
                    _expired = str(date_str or "")[:10] >= \
                        f"{_exp}-06-02"
                if _expired:
                    return _blocked(
                        f"{getattr(a, 'full_name', 'That prospect')}'s "
                        f"rights expired in {_exp} -- dead paper.")

    # Native-line dress-minimum + anti-flip guards (preserved in port):
    # goalies<2 hard block; skaters<18 only if farm cannot cover.
    try:
        import roster_limits as _rl2
        for _src_team, _dst_team, _out, _in in (
                (user_team, partner_team, user_assets, partner_assets),
                (partner_team, user_team, partner_assets, user_assets)):
            _out_players=[a for a in (_out or []) if not isinstance(a, DraftPick)]
            if _out_players:
                _dm_blocked,_dm_reason=_rl2.trade_breaks_dress_minimum(
                    _src_team,_out_players,_nhl_tier_incoming(_dst_team,_in))
                if _dm_blocked:
                    return _blocked(f"{getattr(_src_team,'team_name','?')} would be unable to dress a full lineup after this trade ({_dm_reason}) -- deal blocked.")
    except Exception:
        pass
    try:
        _flip_why=_flip_blocked_reason(league,user_team,partner_team,user_assets,partner_assets,date_str)
        if _flip_why:
            return _blocked(_flip_why)
    except Exception:
        pass

    # Retention preflight -- every term validated BEFORE anything moves.
    # An illegal term (over 50%, no slot left, 15% aggregate breached,
    # third retaining club, no cap hit to retain) kills the deal instead
    # of silently changing its economics mid-trade.
    #
    # Terms are split PER SIDE first: only the retaining club's own terms
    # consume its slots (the old code counted the other side's terms too).
    _team_terms = {}  # id(team) -> {player_id_str: pct} for ITS outgoing
    _all_terms = {}
    if retention:
        for _k, _v in retention.items():
            try:
                if float(_v or 0) > 0:
                    _all_terms[str(_k)] = float(_v)
            except Exception:
                pass
    for _src_team, _assets in ((user_team, user_assets),
                               (partner_team, partner_assets)):
        _mine = {}
        for a in _assets or []:
            if isinstance(a, DraftPick):
                continue
            _pct = _all_terms.get(str(getattr(a, "id", None)), 0)
            if _pct > 0:
                _mine[str(getattr(a, "id", None))] = _pct
        _team_terms[id(_src_team)] = _mine
    if retention:
        for _src_team, _assets in ((user_team, user_assets),
                                   (partner_team, partner_assets)):
            _mine = _team_terms.get(id(_src_team), {})
            _new_amounts = []
            for a in _assets:
                if isinstance(a, DraftPick):
                    continue
                _pct = _mine.get(str(getattr(a, "id", None)), 0)
                if _pct > 0:
                    _extra = {k: v for k, v in _mine.items()
                              if k != str(getattr(a, "id", None))}
                    ok, _amt, reason = _retention_check(
                        _src_team, a, _pct, extra=_extra,
                        trade_date=date_str,
                        season_windows=_season_windows)
                    if not ok:
                        _pname = getattr(a, "full_name", str(a))
                        return _blocked(
                            f"retained-salary term on {_pname} is illegal "
                            f"({reason}).")
                    _new_amounts.append(_amt)
            # Joint 15% aggregate: several new terms in one deal can breach
            # it together even when each passes alone.
            if _new_amounts:
                try:
                    from salary_cap_system import retained_charge
                    _upper = int(getattr(_src_team, "salary_cap", 0) or 0)
                    if _upper > 0:
                        _total = int(retained_charge(_src_team)) + sum(_new_amounts)
                        if _total > int(_upper * 0.15):
                            return _blocked(
                                f"{getattr(_src_team, 'team_name', 'That club')} "
                                f"would exceed the 15% retained-salary "
                                f"aggregate with this deal's terms.")
                except Exception:
                    pass
    # One-year reacquire ban: a club that retained salary on a player may
    # not reacquire him for a year (real CBA; the ban lifts if his deal
    # expired and he re-signed -- a new contract clears retention state).
    # Checked on EVERY deal, not just ones with new retention terms.
    for _acq_team, _assets in ((user_team, partner_assets),
                               (partner_team, user_assets)):
            _aname = str(getattr(_acq_team, "team_name", "") or "")
            for a in _assets or []:
                if isinstance(a, DraftPick):
                    continue
                for _ban in (getattr(a, "retention_bans", None) or []):
                    try:
                        if str(_ban.get("team", "")) != _aname:
                            continue
                        from datetime import date as _date
                        _ban_d = _date.fromisoformat(str(_ban.get("date", ""))[:10])
                        _now_d = _date.fromisoformat(str(date_str)[:10])
                        if 0 <= (_now_d - _ban_d).days < 365:
                            _pname = getattr(a, "full_name", str(a))
                            return _blocked(
                                f"{_aname} retained salary on {_pname} less "
                                f"than a year ago and can't reacquire him yet.")
                    except Exception:
                        continue
    # Clause preflight -- both directions, before anything moves.
    for _src, _dst, _assets in ((user_team, partner_team, user_assets),
                               (partner_team, user_team, partner_assets)):
        vetoes = trade_vetoes(_src, _dst, _assets, league)
        if vetoes:
            v = vetoes[0]
            pname = getattr(v["player"], "full_name", str(v["player"]))
            return _blocked(
                f"{pname} used his {v['detail']} to veto "
                f"the move to {_dst.team_name}.")
    # Cap is NOT a trade-time veto (Eastside-style, Chris's call 2026-10-02):
    # the only restriction is that cap + the 23-man active roster are
    # sufficient before a game is played. A club may go over the cap
    # mid-day and fix it with follow-up moves (deal A funds deal B);
    # the day gate (_cap_compliance_blocker) enforces compliance before
    # games, for user and AI alike. Retention terms below are still
    # modeled and applied -- they just don't veto the deal.
    def _source_roster_type(team, player):
        # A traded player should land on the receiving club's matching
        # list: prospects stay prospects, AHLers stay AHLers -- only NHL
        # roster players join the NHL roster. remove_player() strips him
        # from whichever list he was on; add_player(player, roster_type)
        # puts him on the matching one.
        for _attr, _rtype in (("prospects", "prospects"),
                              ("ahl_roster", "ahl"),
                              ("roster", "roster")):
            try:
                if player in (getattr(team, _attr, None) or []):
                    return _rtype
            except Exception:
                continue
        return "roster"

    def _move_pick(pick, src_team, dst_team):
        # Route picks through the Team methods so they leave the seller's
        # draft_picks dict and land in the buyer's (a bare current_team
        # flip orphaned the pick object -- invisible to the buyer, dead
        # paper in the seller's list).
        try:
            src_team.trade_pick(pick, dst_team.team_name, trade_details="trade")
        except Exception:
            pick.current_team = dst_team.team_name
            pick.traded_from = src_team.team_name
        # Pick-duplication guard (trade-exploit lane 2026-12-30): some
        # paths flip current_team without moving dict membership
        # (protection deferral, draft-day slot swap), so trade_pick
        # raises "does not own" and the fallback above left the pick
        # object in the OLD club's draft_picks dict while
        # receive_pick added it to the buyer's -- get_draft_order
        # then emitted the same pick as two draft slots. Scrub every
        # other club's dict copy (by pick id) before receiving.
        try:
            _pid = str(getattr(pick, "id", "") or "")
            _clubs = list(getattr(league, "teams", None) or [])
            if src_team not in _clubs:
                _clubs.append(src_team)
            for _club in _clubs:
                if _club is dst_team:
                    continue
                for _lst in (getattr(_club, "draft_picks", None)
                             or {}).values():
                    _lst[:] = [_p for _p in (_lst or [])
                               if _p is not pick and not (
                                   _pid and str(getattr(_p, "id", "")
                                                or "") == _pid)]
        except Exception:
            pass
        try:
            dst_team.receive_pick(pick)
        except Exception:
            if pick.year not in dst_team.draft_picks:
                dst_team.draft_picks[pick.year] = []
            if pick not in dst_team.draft_picks[pick.year]:
                dst_team.draft_picks[pick.year].append(pick)
            pick.current_team = dst_team.team_name
    for a in user_assets:
        if isinstance(a, DraftPick):
            _move_pick(a, user_team, partner_team)
        else:
            # A traded player leaves the wire: the acquiring club pays his
            # full hit from today, not the $0 waiver shed of his old club.
            try:
                a.on_waivers = False
                a.waiver_days = 0
                # Pending claims die with the wire stint: a stale
                # user/mp claim flag would auto-claim him on a
                # future waiver placement by his new club.
                a.user_claim_pending = False
                a.mp_claim_teams = []
            except Exception:
                pass
            _rtype = _source_roster_type(user_team, a)
            user_team.remove_player(a)
            partner_team.add_player(a, roster_type=_rtype)
            if str(getattr(a, "rights_team", "") or "") == \
                    str(getattr(user_team, "team_name", "") or ""):
                a.rights_team = partner_team.team_name
    for a in partner_assets:
        if isinstance(a, DraftPick):
            _move_pick(a, partner_team, user_team)
        else:
            try:
                a.on_waivers = False
                a.waiver_days = 0
                # Pending claims die with the wire stint: a stale
                # user/mp claim flag would auto-claim him on a
                # future waiver placement by his new club.
                a.user_claim_pending = False
                a.mp_claim_teams = []
            except Exception:
                pass
            _rtype = _source_roster_type(partner_team, a)
            partner_team.remove_player(a)
            user_team.add_player(a, roster_type=_rtype)
            if str(getattr(a, "rights_team", "") or "") == \
                    str(getattr(partner_team, "team_name", "") or ""):
                a.rights_team = user_team.team_name

    # Retained salary: record each term against the club that traded the
    # player away. Terms come from the PREFLIGHTED set (_all_terms, with
    # string-normalized ids): callers disagree on key format (the SP
    # negotiation passes int ids, MP passes str), and reading the raw dict
    # here silently dropped every MP retention term after the cap check
    # had already modeled it. Failures are unexpected -- still guarded,
    # never fatal to the completed move.
    retention_notes = []
    if _all_terms:
        for _src_team, _assets in ((user_team, user_assets),
                                   (partner_team, partner_assets)):
            for a in _assets:
                if isinstance(a, DraftPick):
                    continue
                try:
                    pct = float(_all_terms.get(str(getattr(a, "id", "")), 0)
                                or 0)
                except Exception:
                    pct = 0
                if pct > 0:
                    ok, note = apply_retention(_src_team, a, pct,
                                               trade_date=date_str,
                                               season_windows=_season_windows)
                    if ok:
                        retention_notes.append(note)
                        # Real CBA: the retaining club may not reacquire
                        # this player for one year.
                        try:
                            _bans = list(getattr(a, "retention_bans", None) or [])
                            _bans.append({
                                "team": getattr(_src_team, "team_name", ""),
                                "date": str(date_str or "")[:10],
                            })
                            a.retention_bans = _bans[-8:]
                        except Exception:
                            pass
                    else:
                        print(f"retention skipped: {note}")

    a_labels = [asset_label(a) for a in user_assets]
    b_labels = [asset_label(a) for a in partner_assets]
    # Waivers are spent: a granted waiver covered this one transaction.
    for a in list(user_assets) + list(partner_assets):
        try:
            if not _is_pick(a) and getattr(a, "contract", None) is not None:
                a.contract.ntc_waiver_for = ""
        except Exception:
            pass
    summary = (f"{user_team.team_name} acquires {', '.join(b_labels)} from "
               f"{partner_team.team_name} for {', '.join(a_labels)}.")
    if retention_notes:
        summary += " " + " ".join(retention_notes)
    # PD-21: ALL retention legs on any moved contract are visible in
    # the trade audit, including prior broker legs from earlier deals.
    try:
        import exploit_rulings_pd21 as _pd21_audit
        for _a in list(user_assets) + list(partner_assets):
            if _is_pick(_a):
                continue
            _note = _pd21_audit.retention_audit_note(_a)
            if _note and _note not in summary:
                summary += " " + _note
    except Exception:
        pass
    # GM stature fallout: the league saw this deal. A fleece builds the
    # winner's "shark" reputation but the loser holds a personal grudge;
    # getting worked costs stature; fair dealing builds trust both ways.
    # Additive -- asset movement above is untouched.
    partner_ratio = user_ratio = 1.0
    try:
        from reputation_system import record_trade_outcome
        ev = evaluate_trade(user_assets, partner_assets)
        partner_ratio = float(ev.ratio) if ev.ratio else 1.0
        user_ratio = (1.0 / partner_ratio) if partner_ratio > 0 else 1.0
        record_trade_outcome(league, user_team, partner_team, user_ratio,
                             board_a=board)
    except Exception:
        pass
    # Revolutionary hub: trade-brain grudges + league memory learn from
    # every completed deal (both sides; fleecing severity only when the
    # ratio is genuinely lopsided). Previously hub-only, never called.
    try:
        if league is not None:
            import revolutionary_systems as _rev_te
            _season_te = int(getattr(league, 'season_year', 2026) or 2026)
            _fleece = (min(1.0, abs(user_ratio - 1.0))
                       if user_ratio >= 1.4 or user_ratio <= 0.7 else None)
            _rev_te.record_trade_outcome(
                league, user_team, partner_team, user_ratio,
                season=_season_te, fleecing_severity=_fleece)
            _rev_te.record_trade_outcome(
                league, partner_team, user_team, partner_ratio,
                season=_season_te,
                fleecing_severity=(min(1.0, abs(partner_ratio - 1.0))
                                   if _fleece else None))
    except Exception as _rev_e:
        print(f"revolutionary trade record failed: {_rev_e}")
    # D48 (L2): media/fan speculation on lopsided trades. Framed as opinion,
    # never fact -- "pundits are saying...", "some fans think...".
    # Note: record_gm_dealing is already called via record_trade_outcome
    # above (which routes through the D48 ledger internally). We don't
    # call it again here to avoid double-counting.
    try:
        _maybe_fire_trade_speculation(league, user_team, partner_team,
                                      user_assets, partner_assets,
                                      user_ratio, date_str)
    except Exception:
        pass
    # D4: trading away a star is a board headline (star_leaves fuel).
    # One headline per trade, even in a multi-star blockbuster.
    try:
        from game_classes import DraftPick as _DP4
        from reputation_system import note_star_departure as _nsd4
        for _a4 in list(user_assets or []):
            if isinstance(_a4, _DP4):
                continue
            if _nsd4(board, _a4):
                break
    except Exception:
        pass
    # D4: acquiring a star is a board headline too (star_signing fuel).
    # Mirror of the give side: the headline belongs on the receiving side's
    # board -- `board` is the user_team-side board on user deals, None on
    # AI-AI trades (the note no-ops there, same as the give side).
    # One headline per trade, even in a multi-star blockbuster.
    try:
        from game_classes import DraftPick as _DP4
        from reputation_system import note_star_signing as _nss4
        for _a4 in list(partner_assets or []):
            if isinstance(_a4, _DP4):
                continue
            if _nss4(board, _a4):
                break
    except Exception:
        pass
    # Authoritative post-trade integration point: EVERY completed trade
    # path (user deals, AI deadline deals) flows through here.
    #  - Fresh start: rescued players get their morale payoff.
    #  - Steal watch: scout-tipped acquisitions are tracked until their
    #    post-trade production validates (or quietly expires) the call.
    # Both are idempotent per trade via the _trade_stamp key.
    try:
        _post_trade_effects(user_team, partner_team, user_assets,
                            partner_assets, date_str, league)
    except Exception:
        pass
    # Bucket-5 fan sentiment: the home crowd reacts to the deal -- but
    # ONLY for human-run clubs (local user or an MP client). AI-vs-AI
    # deals (deadline/market/draft paths through this same choke point)
    # nudge nobody, so sentiment never spams from simmed dealing. Grade
    # per side from face value received/given (fan_sentiment.
    # trade_grade_for_ratio documents the bands); a fair deal is
    # "neutral" and moves nothing. Blocked deals returned above, so a
    # vetoed/frozen trade never reaches the fans either.
    try:
        from fan_sentiment import nudge_for_trade, trade_grade_for_ratio
        try:
            from game_classes import is_human_managed as _is_human
        except Exception:
            def _is_human(t):
                return bool(getattr(t, "is_user_team", False))
        _ev = evaluate_trade(user_assets, partner_assets,
                             user_team=user_team, partner_team=partner_team)
        for _side, _incoming, _received, _given in (
                (user_team, partner_assets,
                 _ev.partner_value, _ev.user_value),
                (partner_team, user_assets,
                 _ev.user_value, _ev.partner_value)):
            if not _is_human(_side):
                continue
            _best_in = 0
            for _a in _incoming or []:
                if _is_pick(_a):
                    continue
                try:
                    _best_in = max(_best_in, float(_a.overall_rating()))
                except Exception:
                    pass
            _ratio = (_received / _given) if _given else 0.0
            _grade = trade_grade_for_ratio(_ratio, _best_in)
            if _grade != "neutral":
                nudge_for_trade(_side, _grade,
                                current_date=date_str or None)
    except Exception:
        pass
    try:
        _record_flip_ledger(league, user_team, partner_team, user_assets,
                            partner_assets, date_str)
    except Exception:
        pass
    try:
        _post_trade_ai_recall(user_team, partner_team, league)
    except Exception:
        pass
    # Decision journal: every completed deal (user + AI) with
    # decision-day snapshots, so it can be audited years later.
    # Blocked deals returned above and are never journaled.
    try:
        import decision_journal as _dj
        _legs_ctx = {}
        try:
            import exploit_rulings_pd21 as _pd21_j
            for _a in list(user_assets) + list(partner_assets):
                if _is_pick(_a):
                    continue
                _legs = _pd21_j.retention_legs(_a)
                if _legs:
                    _legs_ctx[str(getattr(_a, "id", ""))] = _legs
        except Exception:
            _legs_ctx = {}
        _dj.record_trade(league, user_team, partner_team, user_assets,
                         partner_assets, date_str=date_str,
                         summary=summary, retention=retention,
                         retention_legs=_legs_ctx or None)
    except Exception:
        pass
    return CompletedTrade(date_str, user_team.team_name, partner_team.team_name,
                          a_labels, b_labels, summary)


def _maybe_fire_trade_speculation(league, user_team, partner_team,
                                  user_assets, partner_assets,
                                  user_ratio, date_str) -> None:
    """D48 (L2): fire media/fan speculation on lopsided trades.

    Per Muck's directive, "fleece" is speculation, not fact. This fires a
    headline framed as opinion when the trade looks lopsided on paper.
    It NEVER blocks, modifies, or penalizes the trade -- pure narrative.

    Only fires on genuinely lopsided deals (ratio >= 1.5 or <= 0.67) to
    avoid spamming every minor trade.
    """
    try:
        if user_ratio >= 1.5:
            _winner, _loser = user_team, partner_team
        elif user_ratio <= 0.67:
            _winner, _loser = partner_team, user_team
        else:
            return  # not lopsided enough for speculation
        from headlines import make_headline
        from datetime import date as _date
        try:
            _gdate = _date.fromisoformat(str(date_str)[:10])
        except Exception:
            _gdate = _date.today()
        # Asset labels for the headline.
        def _labels(assets):
            _out = []
            for a in (assets or [])[:4]:
                _nm = getattr(a, "name", None) or getattr(
                    a, "full_name", None) or "pick"
                _out.append(str(_nm))
            return ", ".join(_out) or "assets"
        _msg = make_headline(
            "trade_speculation", _gdate,
            team_a=getattr(user_team, "team_name", "?"),
            team_b=getattr(partner_team, "team_name", "?"),
            pieces_a=_labels(user_assets),
            pieces_b=_labels(partner_assets),
            winner_name=getattr(_winner, "team_name", "?"),
            loser_name=getattr(_loser, "team_name", "?"),
        )
        if _msg is None:
            return
        # Deliver to the league inbox via the standard pipeline.
        try:
            # S1-2: was import_module("main") -- legacy Tk module absent
            # from the native bundle, and deliver_headline exists nowhere.
            _deliver = None
            if _deliver is not None:
                _deliver(league, _msg)
                return
        except Exception:
            pass
        # Fallback: append to league inbox directly.
        try:
            _inbox = getattr(league, "inbox", None)
            if _inbox is not None:
                _inbox.append(_msg)
        except Exception:
            pass
    except Exception:
        pass


def _post_trade_effects(user_team, partner_team, user_assets, partner_assets,
                        date_str, league) -> None:
    """One integration point for all post-trade effects. Idempotent."""
    from game_classes import DraftPick
    try:
        import reputation_system as _rs
    except ImportError:
        return
    teams = []
    try:
        teams = list(getattr(league, "teams", []) or [])
    except Exception:
        pass
    if not teams:
        teams = [user_team, partner_team]
    # (incoming players, old team, new team) for both directions
    moves = []
    for a in partner_assets:
        if not isinstance(a, DraftPick):
            moves.append((a, partner_team, user_team))
    for a in user_assets:
        if not isinstance(a, DraftPick):
            moves.append((a, user_team, partner_team))
    for player, old_team, new_team in moves:
        try:
            stamp = (date_str,
                     getattr(old_team, "team_name", ""),
                     getattr(new_team, "team_name", ""))
            if getattr(player, "_trade_stamp", None) == stamp:
                continue  # already processed for this trade
            player._trade_stamp = stamp
        except Exception:
            pass
        # Fresh start: the rescue payoff.
        try:
            _rs.apply_fresh_start(player, old_team, new_team, teams=teams)
        except Exception:
            pass
        # Rivalry lifecycle: a player changes sweaters. Personal bad
        # blood (injuries, personal escalation) follows the MAN -- it's
        # his, not the team's. Ambient stuff he merely encouraged is
        # left behind or cools. Additive: rivalries only.
        try:
            _rivs = getattr(league, "rivalries", None)
            if isinstance(_rivs, list):
                _rs.on_player_transfer(_rivs, player, old_team, new_team)
        except Exception:
            pass
        # Dressing-room cascade (module 03): the old room reacts to the
        # departure, the new room absorbs the arrival.
        try:
            _dr = importlib.import_module("dressing_room")
            _dr.cascade_on_trade(old_team, traded=player, date_str=date_str)
            _dr.cascade_on_trade(new_team, arriving=player, date_str=date_str)
        except Exception:
            pass
        # Steal watch: was this player scout-tipped to the acquiring team?
        try:
            pid = getattr(player, "id", id(player))
            tips = getattr(new_team, "scout_buy_tips", None) or {}
            tip = tips.get(pid)
            if tip is not None:
                enriched = dict(tip)
                enriched.setdefault("signals", [])
                enriched.setdefault("value_score", 0.0)
                enriched["selling_team"] = getattr(
                    old_team, "team_name", "")
                _rs.watch_steal_candidate(player, new_team, enriched,
                                          date_str)
                # The watch owns this call now: mark the ledger read
                # acted-on so the monthly grader never grades it twice.
                try:
                    import analytics_scouting as _as
                    _as.mark_tip_acted_on(new_team, "buy", pid,
                                          date_str)
                except Exception:
                    pass
        except Exception:
            pass
        # Sell watch: did the SELLING team's scout flag this player as a
        # regression candidate? If his production collapses in the new
        # uniform, the scout called the peak.
        try:
            pid = getattr(player, "id", id(player))
            stips = getattr(old_team, "scout_sell_tips", None) or {}
            stip = stips.get(pid)
            if stip is not None:
                senriched = dict(stip)
                senriched.setdefault("signals", [])
                _rs.watch_sell_candidate(player, old_team, new_team,
                                         senriched, date_str)
                try:
                    import analytics_scouting as _as
                    _as.mark_tip_acted_on(old_team, "sell", pid,
                                          date_str)
                except Exception:
                    pass
        except Exception:
            pass
    # AI press parity (module 03): the user's press answers ripple through
    # the user's room via media_system.handle_media_response. AI clubs get
    # the same cascade with an automatically chosen answer -- the user's own
    # team is excluded because the user answers for themselves. Fires once
    # per side per trade, after the per-player cascades above.
    try:
        _dr = importlib.import_module("dressing_room")
        moved_names = []
        for a in list(user_assets) + list(partner_assets):
            if isinstance(a, DraftPick):
                continue
            nm = getattr(a, "name", None) or getattr(a, "full_name", "")
            if nm:
                moved_names.append(str(nm))
        if moved_names:
            press_event = {"players_involved": moved_names, "trade": True}
            # Trade-stamp idempotency (analytics audit): the per-player
            # _trade_stamp guard above doesn't cover this per-side block, so
            # a repeat invocation re-fired the press cascade (morale moves).
            press_stamp = (date_str,
                           getattr(user_team, "team_name", ""),
                           getattr(partner_team, "team_name", ""),
                           tuple(sorted(moved_names)))
            for side in (user_team, partner_team):
                try:
                    if getattr(side, "_press_trade_stamp", None) == press_stamp:
                        continue  # press already answered for this trade
                    side._press_trade_stamp = press_stamp
                except Exception:
                    pass
                # Human-run clubs (local or MP) do their own press; AI clubs
                # get the automated response.
                _hum = False
                try:
                    import game_classes as _gc
                    _hum = bool(_gc.is_human_managed(side))
                except Exception:
                    _hum = bool(getattr(side, "is_user_team", False))
                if _hum:
                    continue
                _dr.auto_press_response(side, press_event)
    except Exception:
        pass


# --- Native-line hooks preserved in Dec23-24 port (Lane B) ---
def _will_be_ufa_at_expiry(player, years_remaining) -> bool:
    """True when the player's contract expiry makes him a UFA (rental).

    (Copilot R4 review): the rental/no-control term discounts apply to
    pending UFAs only. A final-year player who will still be RFA at
    expiry keeps team control via RFA rights -- he is not a rental.
    Projects eligibility to term end (27+ or 7+ accrued seasons);
    current eligibility via rfa_system.is_ufa_eligible covers the
    already-eligible and Group-6 cases. Never raises; unknown -> False
    (RFA treatment, the conservative direction for trade value).
    """
    try:
        _yr = max(0, int(years_remaining or 0))
    except Exception:
        _yr = 0
    try:
        from rfa_system import is_ufa_eligible as _is_ufa_now
        if bool(_is_ufa_now(player)):
            return True
    except Exception:
        pass
    try:
        # Default 0 (not 27) for ageless stubs: matches rfa_system._age,
        # so unknown age falls through to the service check and returns
        # False (RFA treatment) per this helper's contract.
        _age = int(getattr(player, "age", 0) or 0)
        if _age + _yr >= 27:
            return True
    except Exception:
        pass
    try:
        from rfa_system import _service_years as _svc_yrs
        if int(_svc_yrs(player) or 0) + _yr >= 7:
            return True
    except Exception:
        pass
    return False


def _effective_cap_space(team) -> int:
    """Effective cap room: (cap + LTIR relief pool) - total cap charge.

    This is the SAME compliance rule the day gate enforces
    (ir_system.is_compliant_with_ltir: charge must fit under cap + LTIR
    relief). A club sitting on legitimate LTIR relief is cap-compliant
    with less nominal space -- bid construction and AI offer evaluation
    must see the room the club can actually spend. Never raises.
    """
    try:
        from salary_cap_system import cap_headroom
        return int(cap_headroom(team))
    except Exception:
        return 0


def _flip_ledger(league):
    """The season-scoped anti-flip ledger (list of dicts), or None when the
    league has no market dict to hang it on. Never raises."""
    try:
        m = getattr(league, "trade_market", None)
        if not isinstance(m, dict):
            return None
        lg = m.get("trade_ledger")
        if not isinstance(lg, list):
            lg = []
            m["trade_ledger"] = lg
        return lg
    except Exception:
        return None


def _flip_season(league, date_str):
    """Season identity for a ledger entry. League season_year is canonical;
    the trade date's year is the fallback. None when neither is readable."""
    try:
        sy = getattr(league, "season_year", None)
        if sy is not None:
            return int(sy)
    except Exception:
        pass
    try:
        return int(str(date_str or "")[:4])
    except Exception:
        return None


def _flip_moves(user_team, partner_team, user_assets, partner_assets):
    """Proposed player moves as (player_id, full_name, from, to). Picks
    excluded. Never raises."""
    try:
        from game_classes import DraftPick as _DP
    except Exception:
        _DP = ()
    moves = []
    try:
        for _src, _dst, _assets in (
                (user_team, partner_team, user_assets),
                (partner_team, user_team, partner_assets)):
            try:
                _from = str(getattr(_src, "team_name", "") or "")
                _to = str(getattr(_dst, "team_name", "") or "")
            except Exception:
                continue
            for a in _assets or []:
                try:
                    if isinstance(a, _DP):
                        continue
                    pid = getattr(a, "id", None)
                    if pid is None or not _from or not _to:
                        continue
                    moves.append((str(pid), str(getattr(a, "full_name", "?")),
                                  _from, _to))
                except Exception:
                    continue
    except Exception:
        pass
    return moves


def _flip_blocked_reason(league, user_team, partner_team, user_assets,
                         partner_assets, date_str):
    """R7: block a same-player Seller<->Buyer reversal within the season.

    If player P moved A->B earlier this season, a deal moving P B->A now is
    rejected -- the back-and-forth flip the market used to produce. Returns
    a human reason string, or None when clear. Never raises; a missing
    ledger/season fails open (no guard) rather than blocking real trades.
    """
    try:
        if league is None:
            return None
        lg = _flip_ledger(league)
        if lg is None:
            return None
        season = _flip_season(league, date_str)
        if season is None:
            return None
        prior = set()
        for e in lg:
            try:
                if int(e.get("season", -1)) != int(season):
                    continue
                prior.add((str(e.get("player_id")), str(e.get("from", "")),
                           str(e.get("to", ""))))
            except Exception:
                continue
        for pid, pname, _from, _to in _flip_moves(
                user_team, partner_team, user_assets, partner_assets):
            if (pid, _to, _from) in prior:
                return (f"{pname} was already traded from {_to} to {_from} "
                        f"this season -- same-club flip trades are blocked.")
        return None
    except Exception:
        return None


def _record_flip_ledger(league, user_team, partner_team, user_assets,
                        partner_assets, date_str):
    """Append a completed trade's player moves to the anti-flip ledger.
    Call only for deals that actually completed (blocked deals return
    earlier and never arm the guard). Never raises."""
    try:
        if league is None:
            return
        lg = _flip_ledger(league)
        if lg is None:
            return
        season = _flip_season(league, date_str)
        if season is None:
            return
        for pid, pname, _from, _to in _flip_moves(
                user_team, partner_team, user_assets, partner_assets):
            try:
                lg.append({"player_id": pid, "from": _from, "to": _to,
                           "season": int(season)})
            except Exception:
                continue
    except Exception:
        pass


def _tier_key(p):
    """Identity key with exactly Player.__eq__ semantics (Player.id-based
    equality: two players are the same iff their .id values are equal,
    including the pathological None == None case)."""
    try:
        return ("id", getattr(p, "id", None))
    except Exception:
        return ("obj", id(p))


def _nhl_tier_incoming(dst_team, assets):
    """Incoming trade assets that will actually join the NHL roster.
    Prospects stay prospects, AHLers stay AHLers (_source_roster_type) --
    so a farm/prospect goalie must NOT satisfy the 2-goalie hard block
    (Copilot PR #12 finding 1). Membership uses _tier_key, which mirrors
    _source_roster_type's Player.id-based equality (a bare id() test
    would under-exclude equal-but-not-identical objects). A player found
    on no list counts as NHL-tier, same as _source_roster_type's
    default. Never raises."""
    try:
        ahl_ids = {_tier_key(p) for p in
                   (getattr(dst_team, "ahl_roster", None) or [])}
        pros_ids = {_tier_key(p) for p in
                    (getattr(dst_team, "prospects", None) or [])}
    except Exception:
        ahl_ids, pros_ids = set(), set()
    try:
        return [a for a in (assets or [])
                if not isinstance(a, DraftPick)
                and _tier_key(a) not in ahl_ids
                and _tier_key(a) not in pros_ids]
    except Exception:
        return []


def _post_trade_ai_recall(user_team, partner_team, league=None):
    """Recall dressed-lineup shortfalls for AI-controlled sides after a
    completed trade (Fix A follow-up, 2026-10-14). Never raises.

    The rescoped guard allows "roster player for futures" deals when AHL
    backfill covers the shortfall; this makes the promise real by moving
    the counted backfill immediately, so chained deals can't re-count
    the same farm depth. Human-managed clubs are skipped -- their recalls
    stay a human decision.
    """
    try:
        import roster_limits as _rl
        from game_classes import is_human_managed as _ihm
    except Exception:
        return
    for _side in (user_team, partner_team):
        try:
            if _side is None:
                continue
            try:
                _hum = bool(_ihm(_side))
            except Exception:
                _hum = bool(getattr(_side, "is_user_team", False))
            if _hum:
                continue
            _rl.restore_dressed_lineup(_side)
        except Exception:
            continue
