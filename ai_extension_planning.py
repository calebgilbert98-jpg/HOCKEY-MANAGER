# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""AI GM extension planning: think like a user with a franchise piece due.

A user who has his franchise center needing $15M next summer does not burn
$9M on a questionable second-pair guy today. He plans a year out: the core
gets its money reserved first, and everything else is spent from what's
left. This module gives every AI GM the same forward book.

A "franchise piece" is deliberately NOT just current star power. It
includes the young players the GM considers crucial to the franchise's
future -- the 20-year-old B-potential first-rounder at 74 overall whose
second contract is the coming crunch -- regardless of face value. Which
young players count as "crucial" moves with the GM: a loyal GM treasures
his homegrown kids, a patient GM bets on development, an aggressive GM
only sees the finished product.

One rulebook, both sides: eligibility for an actual extension offer goes
through transaction_windows.check_window("extension", ...), the exact
function gating the user's path. The AI never gets a wider or narrower
window than the user.

Public surface:
    plan(team, identity, strategy, ask_fn, cap_ceiling, current_charge,
         current_date, league_min) -> ExtensionPlan

ExtensionPlan fields:
    pieces        ordered list of (player, score) -- franchise core, best first
    queue         ordered candidate list of dicts for the current pass:
                  {player, priority (0..1), is_piece, max_offer, reason}
    reserved      dollars that must stay unspent (future core raises)
    discretionary dollars safe to spend on non-core deals right now
    crunch        True when even the core doesn't fit -- pieces only, no depth
"""

import hashlib

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

# Fresh-audit lane B: bare-letter-only tables made every +/- grade
# parse as unknown -> F, so an A+ franchise piece scored like an F
# (franchise_score 5 vs 30 for an identical A).  All twelve rungs are
# defined by rank interpolation from the bare anchors via the single
# grade_ladder source (A+ 43.3, A 40, A- 36.7, B+ 33.3, B 30,
# B- 25, C+ 20, C 15, C- 11.7, D+ 8.3, D 5, F 0); bare values
# unchanged.
try:
    from grade_ladder import LADDER as _LADDER_T
    from grade_ladder import table_from_anchors as _grade_table
    _POTENTIAL_PTS = _grade_table(
        {"A": 40.0, "B": 30.0, "C": 15.0, "D": 5.0, "F": 0.0})
    _GRADE_LADDER = list(_LADDER_T)
except Exception:  # pragma: no cover - grade_ladder is import-light
    _POTENTIAL_PTS = {"A+": 130 / 3, "A": 40.0, "A-": 110 / 3,
                      "B+": 100 / 3, "B": 30.0, "B-": 80 / 3,
                      "C+": 20.0, "C": 15.0, "C-": 35 / 3,
                      "D+": 25 / 3, "D": 5.0, "F": 0.0}
    _GRADE_LADDER = ["F", "D", "D+", "C-", "C", "C+", "B-", "B", "B+",
                     "A-", "A", "A+"]


def _clamp01(x) -> float:
    try:
        return max(0.0, min(1.0, float(x)))
    except Exception:
        return 0.5


def scout_trust(identity=None) -> float:
    """0..1: how much the GM leans on his scouts' perception of a player
    versus his own eyes.

    Adaptability-led (open vs stubborn), patience secondary. A stubborn
    old-school GM trusts his gut and barely reads the reports; an
    adaptable modern GM leans on them fully. This only weights the
    INFORMATION -- the GM's vision (loyalty, patience, aggression) still
    has the ultimate say in what that information is worth.
    """
    if identity is None:
        return 0.5
    try:
        a = _clamp01(getattr(identity, "adaptability", 0.5))
        p = _clamp01(getattr(identity, "patience", 0.5))
    except Exception:
        return 0.5
    return _clamp01(0.15 + 0.60 * a + 0.25 * p)


def _grade_index(grade: str) -> int:
    """Ladder rung 0..11 for a grade string; unknown -> 0 (F)."""
    g = (grade or "").strip().upper()
    if g in _GRADE_LADDER:
        return _GRADE_LADDER.index(g)
    if g and g[0] in "ABCDF":
        # Fall back to the letter's base rung (B -> "B").
        for i, rung in enumerate(_GRADE_LADDER):
            if rung == g[0]:
                return i
    return 0


#: The GM's gut grade ladder, by talent tier (Muck 2026-10-01). The old
#: ladder was calibrated on 1-100 overall (66->F, ~74->C, ~80->B-, ~85->A-,
#: 90+->A+); the tier version keeps the ladder's meaning at each tier's
#: center and compresses only within-tier variance -- the tier philosophy.
#: Decent->C (a 74 guts as C, exactly as before), Good->B, Very good->A-,
#: Elite->A, Generational->A+.
_GUT_GRADE_BY_TIER_INDEX = {
    0: 11, 1: 10, 2: 9, 3: 7, 4: 5, 5: 4, 6: 3, 7: 2, 8: 1, 9: 0}


def _gut_grade_index(player, team=None) -> int:
    """The GM's own eyes: talent tier mapped onto the grade ladder.

    Tier-based (Muck 2026-10-01): what an old-school GM trusts -- the
    player in front of him, read coarsely, not the 1-point overall.
    """
    try:
        from attribute_composites import talent_tier as _tt_g
        from attribute_composites import tier_index as _tix_g
        # Perceiver present: gut reads the club's scout belief (exact
        # for its own players via belief_overall), never sealed truth
        # for another club's player. No perceiver = legacy own-player
        # read (extension book prices its own roster).
        ovr_g = (_ovr100(player, team) if team is not None
                 else float(player.overall_rating()))
        return _GUT_GRADE_BY_TIER_INDEX[_tix_g(_tt_g(ovr_g))]
    except Exception:
        pass
    try:
        ovr = float(_ovr100(player, team)) if team is not None \
            else float(player.overall_rating())
    except Exception:
        return 0
    return max(0, min(11, int(round((ovr - 62.0) / 2.2))))  # RE-ANCHOR -4

_PIECE_SCORE_THRESHOLD = 50.0
#: Tier-based (Muck 2026-10-01): Elite/Generational (the old 86 line sat
#: inside Very-good; the clean tier read is Elite+) is a star by any
#: measure -- even a rebuilding GM won't shop a true superstar.
_STAR_TIER_MAX_INDEX = 1  # Generational/Elite


def _ovr100(player, team=None) -> int:
    """Overall on the 1-100 scale as the perceiving club may read it.

    team given: scout belief (exact own players, fogged others,
    fail-closed to the prior centre -- never truth on failure).
    team=None: legacy no-perceiver read for own-roster callers that
    have not threaded a club through yet.
    """
    if team is not None:
        try:
            from scouting_profiles import belief_overall_fail_closed
            return int(round(belief_overall_fail_closed(player, team=team)))
        except Exception:
            return 70
    try:
        from game_classes import to_100_scale as _t100
        return int(_t100(player.overall_rating()))
    except Exception:
        try:
            return int(player.overall_rating())
        except Exception:
            return 75


def _years_remaining(player) -> int:
    try:
        return int(getattr(getattr(player, "contract", None),
                           "years_remaining", 0) or 0)
    except Exception:
        return 0


def _current_salary(player) -> int:
    try:
        return int(getattr(getattr(player, "contract", None), "salary", 0) or 0)
    except Exception:
        return 0


def _age(player) -> int:
    try:
        return int(getattr(player, "age", 27) or 27)
    except Exception:
        return 27


def _potential_grade(player, team=None, identity=None) -> str:
    """The perceiving club's potential-grade belief only (pass-2 lane C).

    Resolution via scouting_profiles.perceived_potential_grade: the
    club's filed report / scout_belief_grades[team_name] entry, else
    public consensus. identity supplies the perceiver key when no team
    object is threaded. true_potential_grade is never read (prompt-pack
    lane C) and another club's private belief is unreachable here.
    Unknown grade = ""."""
    try:
        from scouting_profiles import perceived_potential_grade as _ppg
        key = str(getattr(identity, "team_name", "") or "").strip() or None
        g = _ppg(player, team=team, perceiver_key=key)
        return g if g in _POTENTIAL_PTS else ""
    except Exception:
        return ""


def gm_ability01(identity) -> float:
    """0..1 read on how good this GM is at the money side of the job.

    Tenure + experience + reputation. A 20-year Cup winner projects the
    market; a first-year interim gets surprised by it.
    """
    try:
        exp = float(getattr(identity, "experience_years", 10) or 0)
        ten = float(getattr(identity, "tenure_years", 2) or 0)
        rep = float(getattr(identity, "reputation", 50) or 50)
        ability = 0.45 * min(1.0, exp / 18.0) + 0.25 * min(1.0, ten / 8.0) \
            + 0.30 * max(0.0, min(1.0, rep / 100.0))
        return max(0.05, min(1.0, ability))
    except Exception:
        return 0.5


def franchise_score(player, identity=None, strategy=None, team=None) -> float:
    """0..100: how much of a franchise piece this player is to this GM.

    Star power counts, but so does the future the GM sees in a young
    player -- potential grade, draft pedigree, homegrown status -- even
    when the current overall doesn't show it yet. The "future" read blends
    the franchise scouts' perception with the GM's own eyes, weighted by
    scout_trust (adaptability-led); the GM's vision always has the final
    say through the personality weights.
    """
    ovr = _ovr100(player, team)
    age = _age(player)
    try:
        patience = float(getattr(identity, "patience", 0.5) or 0.5)
        loyalty = float(getattr(identity, "loyalty", 0.5) or 0.5)
        aggression = float(getattr(identity, "aggression", 0.5) or 0.5)
    except Exception:
        patience = loyalty = aggression = 0.5

    # Face value: what he is right now. Tier-based (Muck 2026-10-01):
    # the star read comes from the tier representative, not the 1-point
    # overall. Decent -> 0, Good -> ~19, Very good -> ~30, Elite -> ~41,
    # Generational -> 55. (RE-ANCHOR 2026-12-24: representatives -4 and
    # centre 75 -> 71, so star_part per tier is unchanged; without it
    # fresh leagues had ZERO untouchables and 5-7 CORE.)
    try:
        from attribute_composites import tier_proxy_overall as _tpo_fs
        _qovr = _tpo_fs(_ovr100(player, team))
    except Exception:
        _qovr = ovr
    star_part = max(0.0, min(1.0, (_qovr - 71) / 20.0)) * 55.0
    # An aggressive GM only respects the finished product.
    star_part *= 0.85 + 0.3 * aggression

    # Future value: what the GM believes he's becoming, regardless of
    # today's overall. Youth-gated: a 30-year-old "B prospect" isn't one.
    #
    # The belief itself is a blend. The franchise scouts' perception
    # (potential_grade -- the org belief their reports built) is one read;
    # the GM's own eyes (current overall, mapped to the ladder) is the
    # other. scout_trust -- adaptability-led -- decides how much of each.
    # A stubborn old-school GM overrules his scouts with his gut; a modern
    # one leans on the reports. Either way the GM's personality keeps the
    # ultimate say through the vision weights below.
    grade = _potential_grade(player, team=team, identity=identity)
    trust = scout_trust(identity)
    blended_idx = int(round(trust * _grade_index(grade)
                            + (1.0 - trust) * _gut_grade_index(player, team)))
    # Full rung, not the bare letter: collapsing A+/A- to "A" (and
    # B+/B- to "B") erased the +/- distinction the ladder exists for.
    blended_grade = _GRADE_LADDER[max(0, min(11, blended_idx))]
    if age <= 21:
        youth_mult = 1.0
    elif age <= 23:
        youth_mult = 0.8
    elif age <= 25:
        youth_mult = 0.5
    else:
        youth_mult = 0.12
    future_part = _POTENTIAL_PTS.get(blended_grade, 0.0) * youth_mult
    # A patient GM bets on development; an impatient one discounts it.
    future_part *= 0.7 + 0.6 * patience

    # Draft pedigree: the room remembers where you were picked.
    try:
        rnd = int(getattr(player, "draft_round", 0) or 0)
    except Exception:
        rnd = 0
    pedigree = 8.0 if rnd == 1 else (4.0 if rnd == 2 else 0.0)

    # Homegrown: drafted/signed by this club. A loyal GM treasures his own.
    homegrown = 0.0
    try:
        team_name = getattr(getattr(identity, "team_name", ""), "strip",
                            lambda: "")() if identity is not None else ""
    except Exception:
        team_name = ""
    try:
        drafted_by = str(getattr(player, "drafted_by", "") or "")
        rights_team = str(getattr(player, "rights_team", "") or "")
        if team_name and (drafted_by == team_name or rights_team == team_name):
            homegrown = 10.0 * (0.5 + loyalty)
    except Exception:
        pass

    # ELC kicker: the second contract is the classic cap crunch, and a
    # GM who lived it plans for it.
    elc_kicker = 0.0
    try:
        if bool(getattr(getattr(player, "contract", None),
                        "entry_level", False)):
            elc_kicker = 5.0
    except Exception:
        pass

    total = star_part + future_part + pedigree + homegrown + elc_kicker
    try:
        # Recurring-injury memory: a flagged body part discounts what a
        # GM will pay to keep/acquire him (people_systems, x0.72-1.0;
        # neutral for a clean medical file).
        from people_systems import injury_value_multiplier
        total *= injury_value_multiplier(player)
    except Exception:
        pass
    return min(100.0, total)


def is_franchise_piece(player, identity=None, strategy=None, team=None) -> bool:
    """True when this GM treats the player as core -- now or in the future."""
    try:
        from attribute_composites import talent_tier as _tt_fp
        from attribute_composites import tier_index as _tix_fp
        if _tix_fp(_tt_fp(_ovr100(player, team))) <= _STAR_TIER_MAX_INDEX:
            return True
    except Exception:
        if _ovr100(player, team) >= 82:  # RE-ANCHOR -4
            return True
    return franchise_score(player, identity, strategy, team=team) >= _PIECE_SCORE_THRESHOLD


def project_extension_cost(player, ask_fn: Callable, identity=None,
                           cap_ceiling: int = 104_000_000) -> int:
    """What the GM *thinks* the next deal costs: the shared ask machinery,
    bent by his ability.

    Good GMs project within a couple percent. Bad GMs misjudge both ways:
    they lowball what stars will demand (cap surprise coming) and overrate
    what depth is worth (the overpay pipeline). Deterministic -- no RNG, so
    plans are stable and testable.
    """
    try:
        ask = int(ask_fn(player) or 0)
    except Exception:
        ask = 0
    if ask <= 0:
        return 0
    ability = gm_ability01(identity)
    miss = max(0.0, 0.5 - ability)  # 0 for a good GM, up to ~0.45 for a bad one
    is_star_ask = ask >= 0.08 * cap_ceiling
    if is_star_ask:
        # Underestimates the star market -- the surprise is coming.
        factor = 1.0 - miss * 0.25
    else:
        # Overrates depth -- the overpay pipeline.
        factor = 1.0 + miss * 0.20
    try:
        from salary_cap_system import league_minimum_salary as _lms
        # The next deal starts when this one runs out.
        from salary_cap_system import _season_year_or_current as _sy
        left = int(getattr(getattr(player, "contract", None),
                           "years_remaining", 0) or 0)
        floor = int(_lms(_sy(None) + max(0, left)))
    except Exception:
        floor = 775_000
    try:
        # Recurrence risk is priced into the projected deal money too
        # (term cap/medical review live in contract_risk_terms).
        from people_systems import contract_risk_terms
        factor *= float(contract_risk_terms(player)["offer_mult"])
    except Exception:
        pass
    return max(floor, int(ask * factor))


# Trade-screen value tiers (EHM-style): how this GM values the player, at a
# glance on the trade screen. Colors are the ctk_theme palette
# (RED/GOLD/TEAL/TEXT_DIM) as hex so this module stays UI-import-free.
_TRADE_TIERS = (
    (80.0, "UNTOUCHABLE", "#e74c3c"),
    (50.0, "CORE", "#e8b93c"),
    (35.0, "VALUED", "#3B82F6"),
    (0.0, "GETTABLE", "#a1a1aa"),
)


def trade_value_tier(player, identity=None, strategy=None, team=None):
    """(label, color_hex, score): the EHM-style value tag for the trade screen.

    The same franchise_score the forward book uses -- so the tag on the
    trade screen and the money the GM reserves always agree about who is
    core. A rebuilding GM's 33-year-old 84 reads GETTABLE here for the
    same reason his plan won't reserve a raise for him.
    """
    s = franchise_score(player, identity, strategy, team=team)
    for floor, label, color in _TRADE_TIERS:
        if s >= floor:
            return label, color, round(s, 1)
    label, color = _TRADE_TIERS[-1][1], _TRADE_TIERS[-1][2]
    return label, color, round(s, 1)


def _stable_noise(player, perceiver_key: str) -> float:
    """Deterministic pseudo-noise in [-1, 1] for one player+perceiver pair.

    Stable across refreshes (no RNG in the hot path): the same scout
    looking at the same player always files the same report.
    """
    try:
        pid = str(getattr(player, "id", None)
                  or getattr(player, "full_name", ""))
    except Exception:
        pid = ""
    h = hashlib.md5(f"{pid}|{perceiver_key or 'league'}".encode()).digest()
    return (int.from_bytes(h[:4], "big") / 0xFFFFFFFF) * 2.0 - 1.0


def perceived_trade_value(player, holder_identity=None, holder_strategy=None,
                          ctx=None):
    """(label, color, perceived, true): the PERCEIVER's read of how the
    holder GM values the player.

    The tag on the trade screen is not the holder's true valuation -- it is
    what your people think his valuation is, and that read is colored by:

    - your scouts (ctx['scout_quality01']): good scouts read him cleanly;
      bad scouts file noisy reports (deterministic per player+perceiver).
    - his poker face (ctx['holder_skill01'], gm_ability01): a skilled
      veteran GM leaks less; a rookie's intentions show. Scales the noise.
    - your relationship (ctx['respect01'], ctx['heat01'] with his GM,
      ctx['team_heat01'] for the franchise rivalry): bad blood / rivalry
      and he won't deal with YOU -- he reads less available (tag shifts
      up). Good relations -- shifts down. A personal grudge and a
      franchise blood feud stack: he'd rather lose the trade than feed you.
    - the situation: same division + holder buying/bubble while you're both
      in the race = he won't strengthen a direct rival (shifts up); holder
      selling / in a slump writing off the playoffs = open for business
      (shifts down).

    So you can read a guy as UNTOUCHABLE while another GM -- no rivalry,
    good relations, player leaving the division -- reads him a tier lower.
    ctx keys are all optional with sane defaults.
    """
    ctx = ctx or {}
    true = franchise_score(player, holder_identity, holder_strategy,
                           team=(ctx or {}).get("holder_team"))

    def _f(key, default):
        try:
            return float(ctx.get(key, default))
        except Exception:
            return default

    scout_q = max(0.0, min(1.0, _f("scout_quality01", 0.5)))
    holder_skill = max(0.0, min(1.0, _f("holder_skill01", 0.5)))
    respect = max(0.0, min(1.0, _f("respect01", 0.5)))
    heat = max(0.0, min(1.0, _f("heat01", 0.0)))
    team_heat = max(0.0, min(1.0, _f("team_heat01", 0.0)))
    same_div = bool(ctx.get("same_division", False))
    stance = str(ctx.get("holder_stance", "neutral") or "neutral").lower()
    pkey = str(ctx.get("perceiver_key", "league") or "league")

    perceived = true
    # --- information: my scouts vs his poker face ---
    amp = 14.0 * (1.0 - scout_q) * (0.35 + 0.65 * holder_skill)
    perceived += _stable_noise(player, pkey) * amp
    # --- relationship: how he feels about ME moves the read ---
    perceived += (0.5 - respect) * 10.0 + heat * 12.0 + team_heat * 10.0
    # --- situation: the standings shape his willingness ---
    if stance == "seller":
        perceived -= 8.0  # writing off the playoffs: open for business
    elif stance == "bubble":
        perceived -= 3.0  # motivated, listening
    if same_div and stance in ("buyer", "bubble"):
        perceived += 10.0  # won't strengthen a direct rival in the race
    perceived = max(0.0, min(100.0, perceived))

    for floor, label, color in _TRADE_TIERS:
        if perceived >= floor:
            return label, color, round(perceived, 1), round(true, 1)
    label, color = _TRADE_TIERS[-1][1], _TRADE_TIERS[-1][2]
    return label, color, round(perceived, 1), round(true, 1)


@dataclass
class ExtensionPlan:
    team_name: str = ""
    pieces: List[Tuple[Any, float]] = field(default_factory=list)
    queue: List[Dict[str, Any]] = field(default_factory=list)
    reserved: int = 0
    discretionary: int = 0
    room_next: int = 0      # next season's cap less the money already promised
    crunch: bool = False
    reasoning: List[str] = field(default_factory=list)


def _signed_on(player) -> int:
    """The salary of an extension he has signed that hasn't started yet."""
    c = getattr(player, "contract", None)
    if not int(getattr(c, "pending_extension_years", 0) or 0):
        return 0
    return int(getattr(c, "pending_extension_salary", 0) or 0)


def _priority_of_strategy(strategy) -> str:
    try:
        p = getattr(strategy, "priority", None)
        return str(getattr(p, "value", p) or "").upper()
    except Exception:
        return ""


def plan(team, identity=None, strategy=None,
         ask_fn: Optional[Callable] = None,
         cap_ceiling: int = 104_000_000,
         current_charge: int = 0,
         current_date=None,
         league_min: int = 775_000) -> ExtensionPlan:
    """Build the forward book for one club.

    1. Identify franchise pieces (stars + the young future core).
    2. Project each piece's next deal; reserve the *raise* (new money).
    3. Everything else spends from what's left.
    """
    roster = list(getattr(team, "roster", None) or [])
    team_name = str(getattr(team, "team_name", "") or "")
    strat = _priority_of_strategy(strategy)
    try:
        aggression = float(getattr(identity, "aggression", 0.5) or 0.5)
        loyalty = float(getattr(identity, "loyalty", 0.5) or 0.5)
        patience = float(getattr(identity, "patience", 0.5) or 0.5)
    except Exception:
        aggression = loyalty = patience = 0.5

    ep = ExtensionPlan(team_name=team_name)

    # -- 1. who is core -------------------------------------------------
    scored = []
    try:
        from attribute_composites import talent_tier as _tt_ep
        from attribute_composites import tier_index as _tix_ep
    except Exception:
        _tt_ep, _tix_ep = None, None
    for p in roster:
        try:
            if getattr(p, "contract", None) is None:
                continue
            s = franchise_score(p, identity, strategy, team=team)
            try:
                _is_star = _tix_ep(_tt_ep(_ovr100(p, team))) <= _STAR_TIER_MAX_INDEX \
                    if _tt_ep else _ovr100(p, team) >= 86
            except Exception:
                _is_star = False
            piece = s >= _PIECE_SCORE_THRESHOLD or _is_star
            # A rebuilder's "core" is the kids; a 33-year-old 84 is an asset.
            if piece and strat == "REBUILD" and _age(p) > 28 \
                    and not _is_star:
                piece = False
            scored.append((p, s, piece))
        except Exception:
            continue
    scored.sort(key=lambda t: t[1], reverse=True)
    ep.pieces = [(p, s) for (p, s, piece) in scored if piece]

    # -- 2. reserve the raises ------------------------------------------
    # years_remaining==1: extendable now. ==0 in June: exclusive re-sign
    # window (post-decrement, pre-July-1). ==2: can't extend yet (window
    # closed) but the money must still be there next summer.
    reserved = 0
    resigned = 0
    for (p, s, piece) in scored:
        if not piece:
            continue
        yr = _years_remaining(p)
        if yr not in (0, 1, 2) or _signed_on(p):
            continue
        proj = project_extension_cost(p, ask_fn, identity, cap_ceiling) \
            if ask_fn else 0
        if proj <= 0:
            continue
        # A deal that ends now drops off the books below, so the whole new
        # salary is next year's cost; with a year left only the raise is.
        delta = (proj if yr <= 1
                 else max(0, proj - _current_salary(p)))
        reserved += delta
        resigned += yr <= 1
        if yr == 2:
            ep.reasoning.append(
                f"reserved ${delta:,} raise for "
                f"{getattr(p, 'full_name', 'piece')} (due next year)")
    ep.reserved = reserved

    # -- 3. what's left ---------------------------------------------------
    # Next year's committed money: this year's charge minus the deals that
    # end (they're either re-signed above or walk), plus roster-fill floor.
    expiring_now = sum(_current_salary(p) for (p, s, piece) in scored
                       if _years_remaining(p) <= 1)
    signed_beyond = sum(1 for (p, s, piece) in scored
                        if _years_remaining(p) >= 2 or _signed_on(p))
    fill_need = max(0, 20 - signed_beyond - resigned)
    # An extension already signed is next year's money too.
    promised = sum(_signed_on(p) for (p, s, piece) in scored)
    committed_next = max(0, current_charge - expiring_now) + promised
    # A deal that has already run out is off this year's charge.
    ending = sum(_current_salary(p) for (p, s, piece) in scored
                 if _years_remaining(p) == 1)
    ep.room_next = int(cap_ceiling - max(0, current_charge - ending) - promised
                       - max(0, 20 - signed_beyond) * league_min)
    need_next = committed_next + reserved + fill_need * league_min
    ep.discretionary = int(cap_ceiling - need_next)
    ep.crunch = ep.discretionary < league_min
    if ep.crunch:
        ep.reasoning.append(
            f"cap crunch: ${ep.discretionary:,} discretionary -- pieces only")

    # -- 4. the queue -----------------------------------------------------
    # Extension window check is the shared rulebook (same as the user).
    try:
        import transaction_windows as _tw
    except Exception:
        _tw = None
    for (p, s, piece) in scored:
        yr = _years_remaining(p)
        if yr not in (0, 1):
            continue
        eligible = True
        if _tw is not None:
            try:
                eligible, _why = _tw.check_window(
                    "extension", current_date, ctx={"player": p})
            except Exception:
                eligible = True
        if not eligible:
            continue
        try:
            from player_decision import wants_out as _wo
            if _wo(p):
                continue  # holdout path, not the extension table
        except Exception:
            pass
        proj = project_extension_cost(p, ask_fn, identity, cap_ceiling) \
            if ask_fn else 0
        # Priority: pieces first, then by value. Personality moves it:
        # aggression extends early and pays to lock; patience waits.
        priority = 0.55 + 0.45 * (s / 100.0) if piece else 0.20 + 0.35 * (s / 100.0)
        max_offer = proj
        if piece and aggression >= 0.65:
            # Lock him now: pay the ask plus a sweetener, beat next year's
            # market (the Carlsson lesson).
            max_offer = int(proj * 1.03)
            priority = min(1.0, priority + 0.08)
        if piece and patience >= 0.65:
            # Won't bid against himself.
            max_offer = min(max_offer, proj)
        try:
            drafted_by = str(getattr(p, "drafted_by", "") or "")
            if piece and loyalty >= 0.65 and drafted_by == team_name:
                max_offer = int(max_offer * 1.05)
        except Exception:
            pass
        ep.queue.append({
            "player": p,
            "priority": round(min(1.0, max(0.0, priority)), 3),
            "is_piece": piece,
            "score": round(s, 1),
            "years_remaining": yr,
            "projected": proj,
            "max_offer": max_offer,
            "reason": ("franchise piece" if piece else "depth")
                      + f" (score {s:.0f})",
        })
    ep.queue.sort(key=lambda q: q["priority"], reverse=True)
    return ep
