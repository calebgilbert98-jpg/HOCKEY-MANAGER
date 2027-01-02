# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Dressing-room dynamics (module 03): morale as a social system.

Turns morale from a number into a social system that creates stories,
built on the reputation (01) and coaching-engagement (02) foundations.

What it models:
- Hierarchy: the captain and alternates carry extra influence; veteran
  voices outrank fringe players. Influence is visible, never hidden.
- Social groups: FM24-style affinity clustering. Pairwise bonds compose
  nationality, hometown (city beats region), pre-existing relationships,
  age proximity (the kids find each other), and shared circumstances
  (draft class, both new, letters, tenure band). The room dynamic feeds
  back: high spirits loosen circles, a sour room closes ranks. Players
  with no group are floaters.
- Room dynamic: cohesion (how tight the room is) and atmosphere
  (spirits x cohesion). High spirits and cohesion are what let strong
  leaders keep morale in check.
- Leaders steadying: a group voice with real influence (70+) halves
  ambient hits for his guys while he's in good spirits himself; his
  gloom spreads if he's not. After a shock, strong leaders pull their
  lowest guys back from the brink -- never a spiral, never free.
- Cascades: trades and press answers ripple through individuals AND
  their groups. A captain with real influence steadies the room.
- Newcomers: best-fit by affinity, not passport. A strong leader in
  good spirits takes a newcomer under his wing.
- Cascades: trades and press answers ripple through individuals AND
  their groups. A captain with real influence steadies the room.
- Team talks: pre-game and intermission talks in calm / fired-up /
  cautious tones. Outcomes feed the existing first- and third-period
  momentum (via impact_system.nudge_momentum -- additive, capped).

Design law: additive, backfilled on old saves, no hidden truth. User
and AI share every mechanic -- AI clubs get automatic coach talks
through the same give_talk() path the user's talks use.
"""

from __future__ import annotations

import random
import re
from typing import Any, Dict, List, Optional

TONES = ("calm", "fired-up", "cautious")

# tone -> score_state -> fit (0-100). Fired-up chases a deficit,
# calm steadies nerves, cautious protects a lead.
TONE_FIT = {
    ("fired-up", "trailing"): 85, ("fired-up", "tied"): 65,
    ("fired-up", "leading"): 30,
    ("calm", "trailing"): 55, ("calm", "tied"): 70,
    ("calm", "leading"): 80,
    ("cautious", "trailing"): 30, ("cautious", "tied"): 60,
    ("cautious", "leading"): 85,
}

_TENURE_YEARS = {
    "This season": 0, "2 years": 2, "3 years": 3, "4+ years": 4,
}


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def _clamp(v: float, lo: float = 1, hi: float = 100) -> int:
    try:
        return max(int(lo), min(int(hi), int(round(v))))
    except Exception:
        return int(lo)


def _name(p: Any) -> str:
    for attr in ("full_name", "name"):
        v = getattr(p, attr, None)
        if v:
            return str(v)
    return "Unknown"


def _pid(p: Any) -> Any:
    return getattr(p, "id", id(p))


def _roster(team: Any) -> List[Any]:
    try:
        return list(getattr(team, "roster", []) or [])
    except Exception:
        return []


def ensure_dressing_room_fields(team: Any) -> Dict[str, Any]:
    """Backfill the dressing-room state dict on a team (old saves safe)."""
    dr = getattr(team, "dressing_room", None)
    if not isinstance(dr, dict):
        dr = {}
    dr.setdefault("mood_log", [])          # recent room story lines (newest last)
    dr.setdefault("pregame", None)         # pending pre-game talk dict
    dr.setdefault("intermission", None)    # pending intermission talk dict
    dr.setdefault("arrivals", {})          # pid -> {"gp_at_arrival": int}
    try:
        team.dressing_room = dr
    except Exception:
        pass
    # Every club needs its AHL front office (AHL head coach + AHL GM).
    # Old saves predate the AHL GM; backfill it here so any team flow
    # that touches the room also repairs the org chart.
    try:
        import reputation_system as _rs
        _rs.ensure_ahl_front_office(team)
    except Exception:
        pass
    return dr


def is_user_team(team: Any, game_manager: Any = None) -> bool:
    """Canonical check: is this the human GM's club?

    The ``is_user_team`` flag is the primary signal (set at team select
    and on save restore), with the game manager's ``user_team`` as the
    backstop for old saves where the flag was never stamped. Identity
    first, team-name match second -- a name match alone is only a
    fallback, never the first word.
    """
    try:
        if bool(getattr(team, "is_user_team", False)):
            return True
    except Exception:
        pass
    try:
        gm = game_manager
        if gm is None:
            return False
        ut = getattr(gm, "user_team", None)
        if ut is None:
            return False
        if ut is team:
            return True
        tname = getattr(team, "team_name", None)
        uname = getattr(ut, "team_name", None)
        return bool(tname) and tname == uname
    except Exception:
        return False


def _log(team: Any, line: str, cap: int = 40) -> None:
    dr = ensure_dressing_room_fields(team)
    try:
        dr["mood_log"].append(str(line))
        del dr["mood_log"][:-cap]
    except Exception:
        pass


# --------------------------------------------------------------------------
# Hierarchy
# --------------------------------------------------------------------------

def tenure_years(player: Any) -> int:
    """Seasons with his club. The dealt team_tenure string never moves, so
    it only speaks for a man with no seasons on record."""
    try:
        if any(isinstance(s, dict) and s.get("gp")
               for s in getattr(player, "season_history", None) or ()):
            from league_history import years_with_club
            return years_with_club(player)
    except Exception:
        pass
    return _TENURE_YEARS.get(str(getattr(player, "team_tenure", "This season")), 0)


def influence_of(player: Any) -> int:
    """A player's pull in the room (1-100). Letters carry weight.

    D32 (Wave D consolidation): delegates to reputation_system.hierarchy_score
    -- ONE canonical influence formula, so the room and the hierarchy can
    never disagree on who leads. The 5-99 clamp preserves the historical
    range callers expect.
    """
    try:
        from reputation_system import hierarchy_score as _hs
        return _clamp(int(round(_hs(player))), 5, 99)
    except Exception:
        return 50


def _tier(player: Any, influence: int) -> str:
    letter = str(getattr(player, "captaincy", "") or "").upper()
    if letter == "C":
        return "Captain"
    if letter == "A":
        return "Alternate"
    if influence >= 70:
        return "Veteran core"
    # A hyped kid is never "Fringe" or "Regular" in the room's eyes --
    # everyone knows why the top-10 pick is here.
    try:
        if influence < 70 and arrival_archetype(player) == "blue_chip":
            return "Top prospect"
    except Exception:
        pass
    if influence >= 45:
        return "Regular"
    return "Fringe"


# --------------------------------------------------------------------------
# Arrival archetypes: the room reacts to WHO walks in, not just that
# someone did. A top-10 pick and a bona fide vet move the room in
# different ways -- felt, never fatal. Every delta here is small and
# one-time; nothing compounds into a death spiral or a free Cup.
# --------------------------------------------------------------------------

def _draft_overall(player: Any) -> Optional[int]:
    """Overall draft number from the 'Round R, Pick P' string, else None."""
    try:
        s = str(getattr(player, "draft_position", "") or "")
        m = re.search(r"Round\s*(\d+)\s*,\s*Pick\s*(\d+)", s, re.IGNORECASE)
        if m:
            own = int(getattr(player, "draft_overall", 0) or 0)
            return own or (int(m.group(1)) - 1) * 32 + int(m.group(2))
    except Exception:
        pass
    return None


def arrival_archetype(player: Any) -> str:
    """Classify a newcomer: 'blue_chip' | 'veteran' | 'regular'.

    blue_chip: a top-10 draft pick (or an elite teenager) -- the room
      knows the hype before he says a word.
    veteran: a bona fide league vet -- 30+ with a real resume (rating,
      mileage, or a letter). A 34-year-old depth plug is 'regular'.
    regular: everyone else.
    """
    try:
        age = int(getattr(player, "age", 25) or 25)
    except Exception:
        age = 25
    try:
        ovr = int(player.overall_rating())
    except Exception:
        ovr = 70
    try:
        gp = int(getattr(getattr(player, "stats", None),
                         "games_played", 0) or 0)
    except Exception:
        gp = 0
    pick = _draft_overall(player)
    if age <= 21 and pick is not None and pick <= 10:
        return "blue_chip"
    if age <= 20 and ovr >= 80:
        return "blue_chip"
    letter = str(getattr(player, "captaincy", "") or "").upper() in ("C", "A")
    if age >= 30 and (ovr >= 82 or gp >= 500 or letter):
        return "veteran"
    # Stardom doesn't wait for 30: a bona fide star or a thousand-game
    # man is a vet in any room, at any age.
    if ovr >= 86 or gp >= 700:
        return "veteran"
    return "regular"


def league_stature_of(player: Any) -> int:
    """Bonus room influence from league stature (0-24, never raises)."""
    try:
        ovr = int(player.overall_rating())
    except Exception:
        ovr = 70
    try:
        gp = int(getattr(getattr(player, "stats", None),
                         "games_played", 0) or 0)
    except Exception:
        gp = 0
    s = 0
    if ovr >= 85:
        s += 14
    elif ovr >= 80:
        s += 7
    s += min(10, gp // 100)
    return min(24, s)


def _room_vet_core(team: Any, arriving: Any):
    """(veteran_count, top5_avg_influence), ignoring the arrival himself."""
    try:
        rows = [r for r in hierarchy(team) if r["id"] != _pid(arriving)]
    except Exception:
        return 0, 0
    n_vets = sum(1 for r in rows
                 if r["tier"] in ("Captain", "Alternate", "Veteran core"))
    top = rows[:5]
    avg = (sum(r["influence"] for r in top) / len(top)) if top else 0
    return n_vets, avg


def _vet_character(team: Any, arriving: Any):
    """Mean (leadership, drama, temper) of the vet core, ignoring the
    arrival himself. Drama is the public circus; temper is the hot head
    that tests rookies -- a room of saints can still be a hard room."""
    leads: List[float] = []
    dramas: List[float] = []
    tempers: List[float] = []
    try:
        me = _pid(arriving)
        rows = hierarchy(team)
    except Exception:
        return 50.0, 20.0, 45.0
    for r in rows:
        if r["id"] == me:
            continue
        if r["tier"] not in ("Captain", "Alternate", "Veteran core"):
            continue
        p = r["player"]
        try:
            leads.append(float(getattr(p, "leadership", 50) or 50))
        except Exception:
            pass
        try:
            # LOCKED baseline, not the incident ratchet -- who they are.
            _e = getattr(p, "base_controversy", 20)
            dramas.append(20.0 if _e is None else float(_e))
        except Exception:
            pass
        try:
            tempers.append(_temper_of(p))
        except Exception:
            pass
    lead = sum(leads) / len(leads) if leads else 50.0
    drama = sum(dramas) / len(dramas) if dramas else 20.0
    temper = sum(tempers) / len(tempers) if tempers else 45.0
    return lead, drama, temper


def _norm_pair(player: Any, name1: str, default1: float,
               name2: str, default2: float):
    """Read two traits on a shared 0-100 scale. Same convention as the
    reputation system's locked baseline: if both read <= 20 the player
    is on the EHM 1-20 scale and both are scaled up."""
    try:
        v1 = float(getattr(player, name1, default1))
    except Exception:
        v1 = float(default1)
    try:
        v2 = float(getattr(player, name2, default2))
    except Exception:
        v2 = float(default2)
    if max(v1, v2) <= 20:
        v1, v2 = v1 * 5, v2 * 5
    return max(0.0, min(100.0, v1)), max(0.0, min(100.0, v2))


def _temper_of(player: Any) -> float:
    """Hot-headedness: temper that snaps. Distinct from public drama --
    a saint can have a hot head."""
    aggr, comp = _norm_pair(player, "aggressiveness", 50, "composure", 60)
    return aggr * 0.6 + (100 - comp) * 0.4


def _difficult_of(player: Any) -> float:
    """Me-first difficulty: the tough sell. Low drama by definition --
    he doesn't do circuses -- but hard to work with when the
    circumstances displease him."""
    self_, team = _norm_pair(player, "selfishness", 50, "teamwork", 60)
    return self_ * 0.5 + (100 - team) * 0.5


def _personality_of(arriving: Any):
    """The arrival's personality blend: (cocky, hothead, tough_sell,
    quiet, spotlight). Drama, temper, and difficulty are separate axes --
    saints can have hot heads, and quiet men can be difficult."""
    _cont = getattr(arriving, "base_controversy", 20)
    try:
        drama = 20.0 if _cont is None else float(_cont)
    except Exception:
        drama = 20.0
    temper = _temper_of(arriving)
    difficult = _difficult_of(arriving)
    pick = _draft_overall(arriving)
    cocky = drama >= 40
    hothead = temper >= 65
    tough_sell = difficult >= 65 and drama < 40
    quiet = drama <= 15 and temper < 65
    return (cocky, hothead, tough_sell, quiet,
            pick is not None and pick <= 3)


def _room_situation(team: Any, arriving: Any):
    """The team's side: room mood (mean morale, results proxy) and roster
    strength (mean overall, contender proxy), ignoring the arrival.
    Returns (mood, strength)."""
    me = _pid(arriving)
    moods: List[float] = []
    ovrs: List[float] = []
    for p in _roster(team):
        try:
            if _pid(p) == me:
                continue
        except Exception:
            pass
        try:
            moods.append(float(getattr(p, "morale", 70) or 70))
        except Exception:
            pass
        try:
            ovrs.append(float(p.overall_rating()))
        except Exception:
            ovrs.append(70.0)
    mood = sum(moods) / len(moods) if moods else 70.0
    strength = sum(ovrs) / len(ovrs) if ovrs else 70.0
    return mood, strength


def _cohort_character(team: Any, arriving: Any):
    """The young-talent cluster (23 and under, ignoring the arrival):
    drama, temper, and results. Returns (members, drama, temper, mood).
    A driven cluster thrives together; a hot, showy, or losing one is a
    bad influence -- each for its own reason."""
    me = _pid(arriving)
    members: List[Any] = []
    for p in _roster(team):
        try:
            if _pid(p) == me:
                continue
            age = int(getattr(p, "age", 99) or 99)
        except Exception:
            continue
        if age <= 23:
            members.append(p)
    dramas: List[float] = []
    tempers: List[float] = []
    moods: List[float] = []
    for p in members:
        try:
            _e = getattr(p, "base_controversy", 20)
            dramas.append(20.0 if _e is None else float(_e))
        except Exception:
            pass
        try:
            tempers.append(_temper_of(p))
        except Exception:
            pass
        try:
            moods.append(float(getattr(p, "morale", 70) or 70))
        except Exception:
            pass
    drama = sum(dramas) / len(dramas) if dramas else 20.0
    temper = sum(tempers) / len(tempers) if tempers else 45.0
    mood = sum(moods) / len(moods) if moods else 70.0
    return members, drama, temper, mood


def _arrival_reaction(team: Any, arriving: Any, how: str = "signing",
                      date_str: str = "") -> List[str]:
    """Shared arrival core: record him, then let the room react to WHO
    he is. Used by trades (arriving branch) and every non-trade join
    (signings, offer sheets, waiver claims, callups). All callers are
    exception-guarded; this never raises."""
    lines: List[str] = []
    dr = ensure_dressing_room_fields(team)
    aname = _name(arriving)
    arch = arrival_archetype(arriving)

    # Record the arrival (idempotent): powers integration_of and the
    # first-appearance guard in cascade_on_arrival.
    try:
        pid = _pid(arriving)
        if pid not in dr["arrivals"]:
            try:
                gp = int(getattr(getattr(arriving, "stats", None),
                                 "games_played", 0) or 0)
            except Exception:
                gp = 0
            dr["arrivals"][pid] = {"gp_at_arrival": gp,
                                   "archetype": arch, "how": how}
    except Exception:
        pass

    # Best-fit group: who he actually relates to -- affinity across
    # nationality, hometown, age, history and circumstance, not just a
    # passport match. The bar is deliberately softer than the grouping
    # join bar: any shared nationality still finds familiar faces (the
    # old behavior), and hometown/age/history can qualify too.
    best, best_aff = None, 0.0
    _roster_now = _roster(team)
    for c in form_cliques(team):
        try:
            # Perf: set membership + one roster read per arrival
            # (was a roster scan with list membership per clique).
            _ids = set(c["member_ids"])
            members = [p for p in _roster_now if _pid(p) in _ids]
            v = _mean_affinity_to(arriving, members)
        except Exception:
            v = 0.0
        if v > best_aff:
            best, best_aff = c, v
    if best_aff < 30:
        best = None

    cap = captain_of(team)
    cap_is_arriving = cap is not None and cap is arriving
    n_vets, _top_avg = _room_vet_core(team, arriving)

    if arch == "blue_chip":
        pick = _draft_overall(arriving)
        pick_txt = f"the #{pick} overall pick" if pick else "the blue-chip kid"
        cocky, hothead, tough_sell, quiet, spotlight = \
            _personality_of(arriving)
        mood, strength = _room_situation(team, arriving)
        crisis = mood < 55
        content = mood >= 72
        win_now = strength >= 81
        if n_vets >= 3:
            # A veteran room's PERSONALITIES decide the welcome, not the
            # headcount: a great leadership group is the best possible
            # landing for a rookie; only a demanding room tests him. The
            # kid's own swagger and the team's situation shape it further.
            _lead, _drama, _temper = _vet_character(team, arriving)
            fiery = _temper >= 65
            circus = _drama >= 40
            demanding = fiery or circus
            sheltering = _lead >= 70 and not demanding
            if demanding:
                flavor = "fiery" if _temper >= _drama else "circus"
                if flavor == "fiery":
                    if cocky and hothead:
                        kid_delta = -4
                        story = (f"{aname}, {pick_txt}, walks in talking "
                                 f"and looking for a fight. This will be "
                                 f"fun for everyone but him.")
                    elif cocky:
                        kid_delta = -4
                        story = (f"{aname}, {pick_txt}, walks in talking. "
                                 f"This room eats rookies with mouths.")
                    elif hothead:
                        kid_delta = -3
                        story = (f"{aname}, {pick_txt}, doesn't say a word "
                                 f"and doesn't take a step back. They'll "
                                 f"respect that -- after the test.")
                    elif tough_sell:
                        kid_delta = -4
                        story = (f"{aname}, {pick_txt}, walks into a room "
                                 f"that eats rookies. The vets will find "
                                 f"out what he's made of -- and who it's for.")
                    elif quiet:
                        kid_delta = -3
                        story = (f"{aname}, {pick_txt}, keeps his head "
                                 f"down. The vets will test him anyway.")
                    else:
                        kid_delta = -4
                        story = (f"{aname}, {pick_txt}, walks into a room "
                                 f"that eats rookies. The vets will test "
                                 f"him; the kids are buzzing.")
                else:
                    if cocky and not hothead:
                        kid_delta = -1
                        story = (f"{aname}, {pick_txt}, walks into a "
                                 f"circus -- and he'll fit right into it.")
                    elif hothead:
                        kid_delta = -4
                        story = (f"{aname}, {pick_txt}, walks into a "
                                 f"circus. They'll try to get a rise out of him.")
                    elif quiet:
                        kid_delta = -3
                        story = (f"{aname}, {pick_txt}, walks into a "
                                 f"circus. Every word he says will be a "
                                 f"headline -- he doesn't say many.")
                    else:
                        kid_delta = -4
                        story = (f"{aname}, {pick_txt}, walks into a "
                                 f"circus. The cameras love a new act.")
                if kid_delta <= -3:
                    for p in _roster(team):
                        if p is arriving:
                            continue
                        try:
                            pa = int(getattr(p, "age", 99) or 99)
                        except Exception:
                            pa = 99
                        if pa <= 23:
                            _bump(p, +2)
            elif sheltering:
                if cocky:
                    kid_delta = +2
                    story = (f"{aname}, {pick_txt}, couldn't ask for a "
                             f"better room. The vets will keep the kid's "
                             f"feet on the ground.")
                elif hothead:
                    kid_delta = +3
                    story = (f"{aname}, {pick_txt}, couldn't ask for a "
                             f"better room. The vets will point that "
                             f"temper at the other team.")
                elif tough_sell:
                    kid_delta = +2
                    story = (f"{aname}, {pick_txt}, lands in a well-led "
                             f"room. The vets know how to handle his type.")
                else:
                    kid_delta = +3
                    story = (f"{aname}, {pick_txt}, couldn't ask for a "
                             f"better room. The vets will look after the kid.")
            else:
                kid_delta = -1
                story = (f"{aname}, {pick_txt}, joins a veteran room. "
                         f"All eyes on the kid.")
            # One situational beat: the room's situation gets a say, but
            # never more than one -- legible, never making or breaking.
            if crisis:
                kid_delta -= 1
                if tough_sell:
                    story += " He already doesn't like the circumstances."
                else:
                    story += (" The room is losing, and nobody's in the "
                              "mood to babysit.")
            elif win_now and not sheltering:
                kid_delta -= 1
                story += " They need him to produce right now."
            elif spotlight and not sheltering:
                kid_delta -= 1
                story += " The spotlight follows him everywhere he goes."
            elif content and not demanding and not sheltering:
                kid_delta += 1
                story += " A happy room makes for a soft landing."
            kid_delta = max(-4, min(3, kid_delta))
            _bump(arriving, _adapt_dampen(arriving, kid_delta))
            lines.append(story)
        else:
            # Young room: the kid cohort's character decides whether he
            # thrives or drifts -- drama, temper, results, situation, each
            # with its own flavor.
            cohort, c_drama, c_temper, c_mood = _cohort_character(
                team, arriving)
            wild = c_temper >= 65 or c_drama >= 40 or c_mood < 55
            driven = c_drama < 30 and c_temper < 55 and c_mood >= 60
            if driven and cohort:
                _bump(arriving, +3)
                for p in cohort:
                    _bump(p, +1)
                story = (f"{aname}, {pick_txt}, lands with a young core "
                         f"that pushes each other. Iron sharpens iron.")
            elif wild and cohort:
                _bump(arriving, +1)
                if c_temper >= 65 and c_temper >= c_drama:
                    story = (f"{aname}, {pick_txt}, joins a young room "
                             f"that runs hot. He'll have to keep his head "
                             f"straight.")
                elif c_drama >= 40 and c_drama > c_temper:
                    story = (f"{aname}, {pick_txt}, joins a young room "
                             f"that loves the spotlight. He'll have to "
                             f"keep his head straight.")
                else:
                    story = (f"{aname}, {pick_txt}, joins a young room "
                             f"that's losing and pointing fingers. He'll "
                             f"have to keep his head straight.")
                if cocky or hothead:
                    story += (" He looks like he'll fit right in -- "
                              "that's the worry.")
            else:
                _bump(arriving, +2)
                for p in _roster(team):
                    if p is not arriving:
                        _bump(p, +1)
                story = (f"{aname}, {pick_txt}, joins a young room. "
                         f"The future just walked in.")
            if spotlight:
                story += " Everyone already knows his name."
            lines.append(story)
    elif arch == "veteran":
        # Respect travels: a softer landing than a nobody gets.
        if best is not None:
            _gname = str(best['name'] or "")
            if _gname.lower().startswith("the "):
                _gname = _gname[4:]
            lines.append(f"{aname} lands with the {_gname.lower()} -- "
                         f"a vet knows how to find his people.")
        else:
            # T1 refinement: the outsider's landing shock is dampened by
            # his adaptability.
            _bump(arriving, _adapt_dampen(arriving, -2))
            lines.append(f"{aname} arrives. Even outsiders respect the resume.")
        _vcocky, _vhot, _vtough, _vquiet, _vspot = _personality_of(arriving)
        try:
            _vmood, _vstr = _room_situation(team, arriving)
        except Exception:
            _vmood = 70.0
        if _vtough and _vmood < 55:
            # Tough sell, bad circumstances: difficult until they change.
            # T1 refinement: adaptability dampens the landing shock.
            _bump(arriving, _adapt_dampen(arriving, -2))
            lines.append(f"{aname} doesn't like the circumstances. "
                         f"He'll be difficult until they change.")
        vet_inf = influence_of(arriving)
        cap_letter = (str(getattr(cap, "captaincy", "") or "").upper()
                      if cap is not None else "")
        cap_inf = influence_of(cap) if cap is not None else 0
        try:
            vet_age = int(getattr(arriving, "age", 35) or 35)
        except Exception:
            vet_age = 35
        if cap is not None and not cap_is_arriving and cap_letter == "C":
            if vet_inf > cap_inf and vet_age < 33:
                # Alpha meets alpha: bounded friction, they'll sort it out.
                # T1 refinement: both men's adaptability dampens the rub.
                _bump(cap, _adapt_dampen(cap, -2))
                _bump(arriving, _adapt_dampen(arriving, -2))
                lines.append(f"Two alphas, one room: {aname} and "
                             f"{_name(cap)} will sort out the pecking order.")
            elif cap_inf >= 70:
                # Strong captain: the vet slots in as a trusted lieutenant.
                _bump(cap, +2)
                lines.append(f"{_name(cap)} has a lieutenant he trusts. "
                             f"The hierarchy holds.")
            # Else: a middling captain and a vet who knows his place --
            # the room just nods. No drama needed.
        elif cap_is_arriving or cap_letter != "C" or cap_inf < 55:
            # No real voice in the room: the vet fills the vacuum.
            for p in _roster(team):
                if p is not arriving:
                    _bump(p, +1)
            lines.append(f"{aname} fills the leadership vacuum. "
                         f"The room stands a little taller.")
        # Else: solid non-letter voice the vet doesn't outrank -- quiet
        # respect, no lines needed.
    else:
        # Regular: the long-standing behavior, unchanged -- except a
        # strong leader in good spirits takes the edge off the landing.
        if best is not None:
            lid = best.get("leader_id")
            wing = (lid is not None
                    and int(best.get("leader_influence", 0) or 0) >= 70)
            if wing:
                try:
                    lp = next(p for p in _roster(team) if _pid(p) == lid)
                    wing = _clamp(getattr(lp, "morale", 70)) >= 65
                except Exception:
                    wing = False
            _bump(arriving, _adapt_dampen(arriving, -1 if wing else -2))
            _gname = str(best['name'] or "")
            if _gname.lower().startswith("the "):
                _gname = _gname[4:]
            lines.append(f"{aname} lands with the {_gname.lower()} -- "
                         f"familiar faces help.")
            if wing:
                lines.append(f"{best['leader']} has taken him under his wing.")
        else:
            _bump(arriving, _adapt_dampen(arriving, -6))
            lines.append(f"{aname} arrives an outsider. The room will "
                         f"decide about him.")

    prefix = f"[{date_str}] " if date_str else ""
    # NOTE: no logging here -- the caller logs (cascade_on_trade logs
    # every line once at the end; cascade_on_arrival logs below).
    return [(prefix + ln) for ln in lines]


def cascade_on_arrival(team: Any, arriving: Any, how: str = "signing",
                       date_str: str = "") -> List[str]:
    """A new man joins the NHL room outside a trade: UFA signing, offer
    sheet, waiver claim, ELC promotion / callup.

    First NHL-room appearance per team only -- a re-callup doesn't
    re-shake the room. (Departures pop the arrival record, so a
    re-acquired player counts as new again.)
    """
    try:
        dr = ensure_dressing_room_fields(team)
        if _pid(arriving) in dr["arrivals"]:
            return []
        lines = _arrival_reaction(team, arriving, how=how, date_str=date_str)
        for ln in lines:
            _log(team, ln)
        return lines
    except Exception:
        return []


def hierarchy(team: Any) -> List[Dict[str, Any]]:
    """The room's pecking order, most influential first."""
    rows = []
    for p in _roster(team):
        inf = influence_of(p)
        rows.append({
            "player": p, "id": _pid(p), "name": _name(p),
            "letter": str(getattr(p, "captaincy", "") or "").upper() or "-",
            "influence": inf, "tier": _tier(p, inf),
            "morale": _clamp(getattr(p, "morale", 70)),
        })
    rows.sort(key=lambda r: (-r["influence"], r["name"]))
    return rows


def captain_of(team: Any) -> Optional[Any]:
    for p in _roster(team):
        if str(getattr(p, "captaincy", "") or "").upper() == "C":
            return p
    # No letter? The most influential player is the de facto voice.
    rows = hierarchy(team)
    return rows[0]["player"] if rows else None


# --------------------------------------------------------------------------
# FM24-style social affinity: who relates to whom
#
# A pairwise bond (0-100) composed from everything the room can see:
# nationality, hometown (city beats region), pre-existing relationships,
# age proximity (young players cluster), and shared circumstances
# (same draft class, both new, both wearing letters, same tenure band).
# The room dynamic feeds back in: high spirits loosen circles, a sour
# room closes ranks -- via the join threshold in form_cliques.
# --------------------------------------------------------------------------

_NAT_NORM = {
    "canada": "canada", "canadian": "canada",
    "usa": "usa", "u.s.a.": "usa", "american": "usa",
    "united states": "usa",
    "russia": "russia", "russian": "russia",
    "sweden": "sweden", "swedish": "sweden",
    "finland": "finland", "finnish": "finland",
    "czech republic": "czechia", "czech": "czechia", "czechia": "czechia",
    "slovakia": "slovakia", "slovak": "slovakia",
    "germany": "germany", "german": "germany",
    "switzerland": "switzerland", "swiss": "switzerland",
    "norway": "norway", "norwegian": "norway",
    "denmark": "denmark", "danish": "denmark",
    "latvia": "latvia", "latvian": "latvia",
    "belarus": "belarus", "belarusian": "belarus",
    "kazakhstan": "kazakhstan", "kazakh": "kazakhstan",
    "austria": "austria", "austrian": "austria",
    "france": "france", "french": "france",
    "italy": "italy", "italian": "italy",
    "great britain": "britain", "british": "britain", "england": "britain",
    "japan": "japan", "japanese": "japan",
    "korea": "korea", "korean": "korea",
    "china": "china", "chinese": "china",
    "slovenia": "slovenia", "slovenian": "slovenia",
    "hungary": "hungary", "hungarian": "hungary",
    "poland": "poland", "polish": "poland",
    "ukraine": "ukraine", "ukrainian": "ukraine",
}

_NAT_DISPLAY = {
    "canada": "Canadians", "usa": "Americans", "russia": "Russians",
    "sweden": "Swedes", "finland": "Finns", "czechia": "Czechs",
    "slovakia": "Slovaks", "germany": "Germans",
    "switzerland": "Swiss", "britain": "Brits", "norway": "Norwegians",
    "denmark": "Danes", "latvia": "Latvians", "belarus": "Belarusians",
    "kazakhstan": "Kazakhs", "austria": "Austrians",
}


def _norm_nationality(player: Any) -> str:
    try:
        raw = str(getattr(player, "nationality", "") or "").strip().lower()
    except Exception:
        raw = ""
    return _NAT_NORM.get(raw, raw or "unknown")


def _display_nationality(norm: str) -> str:
    """Plural people-noun for a normalized nationality ('Swedes')."""
    if norm in _NAT_DISPLAY:
        return _NAT_DISPLAY[norm]
    base = norm[:1].upper() + norm[1:] if norm else "Unknown"
    return base if base == "Unknown" else base + "s"


def _hometown_parts(player: Any) -> tuple:
    """(city, region) from 'City, RG' birthplace; ('','') when unknown."""
    try:
        raw = str(getattr(player, "birthplace", "") or "").strip()
    except Exception:
        raw = ""
    if not raw or raw.lower() == "unknown" or "," not in raw:
        return "", ""
    city, _, region = raw.partition(",")
    return city.strip().lower(), region.strip().lower()


def _age_of(player: Any) -> Optional[int]:
    try:
        a = getattr(player, "age", None)
        return int(a) if a is not None else None
    except Exception:
        return None


def _relationship_score(a: Any, b: Any) -> float:
    """Pre-existing relationship, -1 (rivals) to +1 (close). Reads both
    directions; the warmest read wins -- if either guy calls the other a
    friend, there's warmth in the room."""
    warm, cold = 0.0, 0.0
    for src, dst in ((a, b), (b, a)):
        try:
            rels = getattr(src, "relationships", None) or {}
            v = rels.get(_pid(dst))
            if v is None:
                continue
            f = float(v) / 100.0
            warm = max(warm, f)
            cold = min(cold, f)
        except Exception:
            pass
    return warm if warm > 0 else cold


def _draft_year_of(player: Any) -> Optional[int]:
    for attr in ("drafted_year", "draft_year"):
        try:
            v = getattr(player, attr, None)
            if v:
                return int(v)
        except Exception:
            pass
    return None


def _social_appetite(player: Any) -> float:
    """How much a player leans into room bonds: 0.6 (loner) to 1.3
    (glue guy). Team-first players invest more in the room; tough sells
    and quiet men invest less. Scales every affinity component."""
    app = 1.0
    try:
        tw = float(getattr(player, "teamwork", 50) or 50)
        app += (tw - 50) / 250.0
    except Exception:
        pass
    try:
        _cocky, _hot, tough, quiet, _spot = _personality_of(player)
        if tough:
            app -= 0.20
        elif quiet:
            app -= 0.10
    except Exception:
        pass
    return max(0.6, min(1.3, app))


def _hometown_pull(player: Any) -> float:
    """Homesick players (ambition: hometown) cling to hometown ties."""
    try:
        if str(getattr(player, "ambition", "") or "").strip().lower() \
                == "hometown":
            return 1.6
    except Exception:
        pass
    return 1.0


def affinity(a: Any, b: Any) -> int:
    """How much two players relate (0-100). Every component is small and
    legible; no single trait decides a friendship on its own. Personalities
    scale the weights: glue guys bond faster, loners slower, and homesick
    players weight hometown ties much more heavily."""
    if a is b or _pid(a) == _pid(b):
        return 100
    nat_c = 0.0
    if _norm_nationality(a) != "unknown" and \
            _norm_nationality(a) == _norm_nationality(b):
        nat_c = 22.0
    town_c = 0.0
    ca, ra = _hometown_parts(a)
    cb, rb = _hometown_parts(b)
    if ca and ca == cb:
        town_c = 16.0
    elif ra and ra == rb:
        town_c = 8.0
    age_c = 0.0
    aa, ab = _age_of(a), _age_of(b)
    if aa is not None and ab is not None:
        gap = abs(aa - ab)
        if gap <= 2:
            age_c += 12
        elif gap <= 4:
            age_c += 6
        elif gap <= 6:
            age_c += 3
        if aa <= 23 and ab <= 23:
            age_c += 6   # the kids find each other
        elif aa >= 33 and ab >= 33:
            age_c += 4   # old guard
    rel_c = _relationship_score(a, b) * 18
    # Circumstances: shared situation is shared language.
    circ_c = 0.0
    ta, tb = _tenure_bucket(a), _tenure_bucket(b)
    if ta == tb:
        circ_c += 10 if ta == "new" else 4
    da, db = _draft_year_of(a), _draft_year_of(b)
    if da is not None and da == db:
        circ_c += 6
    la = str(getattr(a, "captaincy", "") or "").upper() in ("C", "A")
    lb = str(getattr(b, "captaincy", "") or "").upper() in ("C", "A")
    if la and lb:
        circ_c += 5
    # Personality scaling: the pair bonds at the mean of their appetites;
    # a homesick player on either side deepens the hometown pull.
    app = (_social_appetite(a) + _social_appetite(b)) / 2.0
    home_mult = max(_hometown_pull(a), _hometown_pull(b))
    score = 10.0 + app * (nat_c + home_mult * town_c + age_c + rel_c
                          + circ_c)
    return _clamp(int(round(score)), 5, 97)


def _mean_affinity_to(player: Any, members: List[Any]) -> float:
    others = [m for m in members if _pid(m) != _pid(player)]
    if not others:
        return 0.0
    # Perf: feature path (proven identical to affinity() pair-wise,
    # qa_perf_regression) with the arriving player's features built
    # once instead of per member.
    try:
        fa = _affinity_features(player)
        return sum(
            _affinity_from_features(
                fa, _affinity_features(m),
                _relationship_score(player, m) * 18)
            for m in others) / len(others)
    except Exception:
        return sum(affinity(player, m) for m in others) / len(others)


# --------------------------------------------------------------------------
# Social groups (cliques)
# --------------------------------------------------------------------------

def _tenure_bucket(player: Any) -> str:
    ty = tenure_years(player)
    if ty >= 4:
        return "core"
    if ty >= 2:
        return "established"
    return "new"


# Clever room names for national groups (non-core). Core groups keep
# the legacy "The {noun} core".
_NAT_SPECIAL_NAMES = {
    "sweden": "The Swedish Mafia",
    "finland": "The Flying Finns",
    "russia": "The Russian Mafia",
    "usa": "The Yanks",
    "czechia": "The Czech Connection",
    "canada": "The True North",
}

_EURO_NATS = {
    "sweden", "finland", "russia", "czechia", "slovakia", "germany",
    "switzerland", "norway", "denmark", "latvia", "belarus",
    "kazakhstan", "austria", "france", "italy", "britain", "slovenia",
    "hungary", "poland", "ukraine",
}

# Hidden Easter eggs for truly diverse groups (no dominant trait).
# Deliberately undocumented in-game -- the room names itself.
_DIVERSE_EGGS = [
    "The Breakfast Club",
    "The United Nations",
    "The Motley Crew",
    "The Fellowship",
    "The Wild Bunch",
    "The Rat Pack",
    "The A-Team",
    "The Lunch Pail Crew",
    "The Island of Misfit Toys",
    "The Committee",
]
_DIVERSE_SIZE_EGGS = {
    3: ["The Three Amigos", "The Three Musketeers"],
    4: ["The Four Horsemen"],
    5: ["The Fab Five"],
    7: ["The Magnificent Seven"],
}


def _diverse_egg_name(member_ids) -> str:
    """Deterministic Easter egg: same members, same name, every time."""
    import hashlib
    pool = list(_DIVERSE_SIZE_EGGS.get(len(member_ids), [])) \
        + _DIVERSE_EGGS
    key = "|".join(sorted(str(i) for i in member_ids))
    h = hashlib.md5(key.encode()).hexdigest()
    return pool[int(h, 16) % len(pool)]


def _is_goalie(p: Any) -> bool:
    from position_utils import is_goalie as _shared_is_goalie
    return _shared_is_goalie(p)


def _group_name(members: List[Any], idx: int) -> tuple:
    """FM24-style label from the group's dominant shared trait.

    Returns (name, kind, nationality). Names use real dressing-room
    language: the goalies' union, the young Swedes, the Swedish Mafia,
    the Flying Finns, the Yanks, the Euro Corner, the Toronto Mans,
    the kids, the old guard -- and hidden Easter eggs for groups with
    no dominant trait at all."""
    nats: Dict[str, int] = {}
    cities: Dict[str, int] = {}
    ages: List[int] = []
    buckets: Dict[str, int] = {}
    goalies = 0
    for m in members:
        nn = _norm_nationality(m)
        nats[nn] = nats.get(nn, 0) + 1
        city, _rg = _hometown_parts(m)
        if city:
            cities[city] = cities.get(city, 0) + 1
        ag = _age_of(m)
        if ag is not None:
            ages.append(ag)
        tb = _tenure_bucket(m)
        buckets[tb] = buckets.get(tb, 0) + 1
        if _is_goalie(m):
            goalies += 1
    n = len(members)
    top_nat, nat_n = max(nats.items(), key=lambda kv: kv[1])
    nat_share = nat_n / n
    top_city, city_n = max(cities.items(), key=lambda kv: kv[1]) \
        if cities else ("", 0)
    city_share = city_n / n if n else 0
    mean_age = sum(ages) / len(ages) if ages else 99
    top_bucket = max(buckets.items(), key=lambda kv: kv[1])[0]
    # Noun form for legacy-style names ("The Sweden core"); plural
    # people-noun for young groups ("The young Swedes").
    raw_nats: Dict[str, int] = {}
    for m in members:
        try:
            rn = str(getattr(m, "nationality", "") or "").strip()
        except Exception:
            rn = ""
        if rn:
            raw_nats[rn] = raw_nats.get(rn, 0) + 1
    noun = max(raw_nats.items(), key=lambda kv: kv[1])[0] \
        if raw_nats else _display_nationality(top_nat)
    plural = _display_nationality(top_nat)
    known_nat = top_nat != "unknown"

    if goalies == n:
        return "The goalies' union", "position", noun
    if mean_age <= 23 and nat_share >= 0.5 and known_nat:
        return f"The young {plural}", "young", noun
    if nat_share >= 0.6 and known_nat:
        if top_bucket == "core":
            return f"The {noun} core", "nationality", noun
        if top_nat in _NAT_SPECIAL_NAMES:
            return _NAT_SPECIAL_NAMES[top_nat], "nationality", noun
        return f"The {plural}", "nationality", noun
    if city_share >= 0.6:
        cname = top_city[:1].upper() + top_city[1:]
        return f"The {cname} Mans", "hometown", noun
    euro_share = sum(c for nn, c in nats.items() if nn in _EURO_NATS) / n
    if euro_share >= 0.6:
        return "The Euro Corner", "europe", noun
    if mean_age <= 23:
        return "The kids", "young", noun
    if mean_age >= 33:
        return "The old guard", "veterans", noun
    if top_bucket == "core":
        return "The core", "tenure", noun
    # No dominant trait: a hidden Easter egg, deterministic per members.
    return _diverse_egg_name([_pid(m) for m in members]), "mixed", noun


# Grouping cache (perf lane Dec24): form_cliques was ~20% of sim CPU --
# cascade_on_trade calls clique_of/_leader_dampen per roster player, and
# each call rebuilt all 253 pairwise affinities (each recomputing both
# players' nationality/hometown/personality features). Grouping+bond+
# name depend only on the fingerprint below (affinity inputs + join
# bar); mood/leader are recomputed live per call. Exact same groups.
_CLIQUE_CACHE: Dict[int, tuple] = {}


def _affinity_features(p: Any) -> tuple:
    city, region = _hometown_parts(p)
    return (_pid(p), _norm_nationality(p), city, region, _age_of(p),
            _tenure_bucket(p), _draft_year_of(p),
            str(getattr(p, "captaincy", "") or "").upper() in ("C", "A"),
            _social_appetite(p), _hometown_pull(p),
            str(getattr(p, "nationality", "") or "").strip(),
            _is_goalie(p), _name(p))


def _affinity_from_features(fa: tuple, fb: tuple, rel_c: float) -> int:
    """affinity() math on precomputed features; identical result."""
    nat_c = 22.0 if fa[1] != "unknown" and fa[1] == fb[1] else 0.0
    if fa[2] and fa[2] == fb[2]:
        town_c = 16.0
    elif fa[3] and fa[3] == fb[3]:
        town_c = 8.0
    else:
        town_c = 0.0
    age_c = 0.0
    aa, ab = fa[4], fb[4]
    if aa is not None and ab is not None:
        gap = abs(aa - ab)
        if gap <= 2:
            age_c += 12
        elif gap <= 4:
            age_c += 6
        elif gap <= 6:
            age_c += 3
        if aa <= 23 and ab <= 23:
            age_c += 6
        elif aa >= 33 and ab >= 33:
            age_c += 4
    circ_c = 0.0
    if fa[5] == fb[5]:
        circ_c += 10 if fa[5] == "new" else 4
    if fa[6] is not None and fa[6] == fb[6]:
        circ_c += 6
    if fa[7] and fb[7]:
        circ_c += 5
    app = (fa[8] + fb[8]) / 2.0
    home_mult = max(fa[9], fb[9])
    score = 10.0 + app * (nat_c + home_mult * town_c + age_c + rel_c
                          + circ_c)
    return _clamp(int(round(score)), 5, 97)


def form_cliques(team: Any, min_size: int = 3,
                 extra: Any = None) -> List[Dict[str, Any]]:
    """Group the room by who gets on with whom.

    Greedy clustering on pairwise affinity: seed the tightest pair, then
    admit a player only while he's at least as close to the group as its
    members are to each other (small margin). High spirits loosen the
    join bar; a sour room closes ranks. Returns clique dicts; players in
    no clique are floaters.

    ``extra``: a player no longer on the roster (e.g. just traded away)
    to include in the grouping anyway. Departure cascades run after the
    roster move, so without this the room can't tell which clique it lost.
    """
    roster = _roster(team)
    if extra is not None:
        try:
            eid = _pid(extra)
            if all(_pid(p) != eid for p in roster):
                roster = list(roster) + [extra]
        except Exception:
            pass
    if len(roster) < min_size:
        return []
    try:
        mood = room_mood(team)
    except Exception:
        mood = 70
    join_bar = 34
    if mood >= 80:
        join_bar = 30
    elif mood <= 45:
        join_bar = 38

    feats = [_affinity_features(p) for p in roster]
    ids = [f[0] for f in feats]
    idset = set(ids)
    rel_key = []
    for p in roster:
        try:
            rels = getattr(p, "relationships", None) or {}
            rel_key.append(tuple(sorted(
                (k, float(v)) for k, v in rels.items() if k in idset)))
        except Exception:
            rel_key.append(())
    # Leader (hierarchy_score inputs: leadership/reputation/captaincy/
    # tenure string) is cached with the grouping, so those join the
    # fingerprint; morale stays live (mood recomputed per call).
    infl_key = tuple(
        (str(getattr(p, "leadership", "")), str(getattr(p, "reputation", "")),
         str(getattr(p, "captaincy", "") or ""),
         str(getattr(p, "team_tenure", "") or "")) for p in roster)
    fingerprint = (min_size, join_bar, tuple(feats), tuple(rel_key),
                   infl_key)
    cache_key = id(team)
    hit = _CLIQUE_CACHE.get(cache_key)
    if hit is not None and hit[0] == fingerprint:
        grouped = hit[1]
    else:
        rel_maps = [dict(r) for r in rel_key]

        def rel_score(i: int, j: int) -> float:
            warm, cold = 0.0, 0.0
            for src_i, dst_id in ((i, ids[j]), (j, ids[i])):
                v = rel_maps[src_i].get(dst_id)
                if v is None:
                    continue
                f = v / 100.0
                warm = max(warm, f)
                cold = min(cold, f)
            return warm if warm > 0 else cold

        n = len(roster)
        aff = [[100.0] * n for _ in range(n)]
        for i in range(n):
            for j in range(i + 1, n):
                v = _affinity_from_features(
                    feats[i], feats[j], rel_score(i, j) * 18)
                aff[i][j] = aff[j][i] = v

        unassigned = list(range(n))
        groups: List[List[int]] = []
        while len(unassigned) > 1:
            bi, bj, bv = 0, 1, -1.0
            for ii in range(len(unassigned)):
                row = aff[unassigned[ii]]
                for jj in range(ii + 1, len(unassigned)):
                    v = row[unassigned[jj]]
                    if v > bv:
                        bi, bj, bv = ii, jj, v
            group = [unassigned[bi], unassigned[bj]]
            for k in sorted((bi, bj), reverse=True):
                del unassigned[k]
            while unassigned and len(group) < 9:
                internal = (sum(aff[x][y] for ii, x in enumerate(group)
                                for y in group[ii + 1:])
                            / (len(group) * (len(group) - 1) / 2))
                best_p, best_v = None, -1.0
                for cand in unassigned:
                    v = sum(aff[cand][m] for m in group) / len(group)
                    if v > best_v:
                        best_p, best_v = cand, v
                if best_p is not None and \
                        best_v >= max(join_bar, internal - 2):
                    group.append(best_p)
                    unassigned.remove(best_p)
                else:
                    break
            groups.append(group)

        grouped = []
        for gi, members_idx in enumerate(groups, 1):
            if len(members_idx) < min_size:
                continue
            members = [roster[i] for i in members_idx]
            pairs = [aff[x][y] for ii, x in enumerate(members_idx)
                     for y in members_idx[ii + 1:]]
            bond = min(0.95, round(sum(pairs) / len(pairs) / 100, 2)) \
                if pairs else 0.5
            name, kind, nat = _group_name(members, gi)
            leader, linf = _group_leader_of(members)
            grouped.append((tuple(members_idx), bond, name, kind, nat,
                            _pid(leader) if leader is not None else None,
                            _name(leader) if leader is not None else "-",
                            linf))
        if len(_CLIQUE_CACHE) > 128:
            _CLIQUE_CACHE.clear()
        _CLIQUE_CACHE[cache_key] = (fingerprint, grouped)

    cliques = []
    for (members_idx, bond, name, kind, nat,
         leader_id, leader_name, linf) in grouped:
        members = [roster[i] for i in members_idx]
        moods = [_clamp(getattr(m, "morale", 70)) for m in members]
        ages = [_age_of(m) for m in members]
        ages = [a for a in ages if a is not None]
        cliques.append({
            "name": name, "kind": kind, "nationality": nat,
            "member_ids": {_pid(m) for m in members},
            "members": [_name(m) for m in members],
            "bond": bond,
            "mood": int(round(sum(moods) / len(moods))) if moods else 70,
            "leader": leader_name,
            "leader_id": leader_id,
            "leader_influence": linf,
            "mean_age": round(sum(ages) / len(ages), 1) if ages else None,
            "size": len(members),
        })
    cliques.sort(key=lambda c: (-len(c["members"]), c["name"]))
    return cliques

def clique_of(team: Any, player: Any,
              extra: Any = None) -> Optional[Dict[str, Any]]:
    pid = _pid(player)
    for c in form_cliques(team, extra=extra):
        if pid in c["member_ids"]:
            return c
    return None


def floaters(team: Any) -> List[Dict[str, Any]]:
    """Players with no clique -- higher integration risk, lower cascade."""
    cliques = form_cliques(team)
    grouped = set()
    for c in cliques:
        grouped |= c["member_ids"]
    return [{"name": _name(p), "id": _pid(p)}
            for p in _roster(team) if _pid(p) not in grouped]


def room_mood(team: Any) -> int:
    """Mean morale of the room (1-100)."""
    roster = _roster(team)
    if not roster:
        return 70
    return _clamp(sum(_clamp(getattr(p, "morale", 70)) for p in roster)
                  / len(roster))


def _group_leader_of(members: List[Any]) -> tuple:
    """(most-influential member, influence) -- the group's voice."""
    best, binf = None, -1
    for m in members:
        try:
            inf = influence_of(m)
        except Exception:
            inf = 0
        if inf > binf:
            best, binf = m, inf
    return best, int(binf)


def cohesion(team: Any) -> int:
    """How tight the room is (0-100): share of the roster in groups,
    weighted by how bonded those groups are."""
    roster = _roster(team)
    if not roster:
        return 50
    groups = form_cliques(team)
    if not groups:
        return 15
    in_groups = sum(len(g["members"]) for g in groups) / len(roster)
    mean_bond = sum(g["bond"] for g in groups) / len(groups)
    return _clamp(100 * (0.55 * in_groups + 0.45 * mean_bond), 1, 99)


def room_atmosphere(team: Any) -> Dict[str, Any]:
    """The room's overall dynamic: spirits (mood) x cohesion.

    High spirits and everyone getting along is what lets strong leaders
    keep morale in check; a fractured room doesn't listen to anyone.
    """
    mood = room_mood(team)
    coh = cohesion(team)
    score = _clamp(0.55 * mood + 0.45 * coh)
    if score >= 85:
        label = "Electric"
    elif score >= 70:
        label = "Tight-knit"
    elif score >= 55:
        label = "Steady"
    elif score >= 40:
        label = "Strained"
    else:
        label = "Fractured"
    return {"label": label, "score": score, "mood": mood,
            "cohesion": coh}


def _leader_dampen(team: Any, player: Any, delta: float) -> float:
    """Strong leaders keep morale in check -- for their own guys.

    A negative ambient hit on a group member is halved when the group's
    voice (influence >= 70) is himself in good spirits (>= 65). But a
    leader's gloom spreads: if he's below 40 the hit lands 25% harder.
    Only ambient hits are dampened -- nobody talks you out of missing
    your linemate (the 'take it hardest' grief is exempt).
    """
    if delta >= 0:
        return delta
    try:
        c = clique_of(team, player)
        if c is None:
            return delta
        lid = c.get("leader_id")
        if lid is None or lid == _pid(player):
            return delta
        if int(c.get("leader_influence", 0) or 0) < 70:
            return delta
        leader = next((p for p in _roster(team) if _pid(p) == lid), None)
        if leader is None:
            return delta
        lm = _clamp(getattr(leader, "morale", 70))
        if lm >= 65:
            return delta * 0.5
        if lm <= 40:
            return delta * 1.25
    except Exception:
        pass
    return delta


def _leaders_settle(team: Any) -> List[str]:
    """After a shock, strong leaders in good spirits pull their lowest
    guys back from the brink (+1 for members under 50). One line per
    leader who actually steadied someone -- never a spiral, never free."""
    lines: List[str] = []
    try:
        roster = _roster(team)
        by_id = {_pid(p): p for p in roster}
        for c in form_cliques(team):
            lid = c.get("leader_id")
            if lid is None or int(c.get("leader_influence", 0) or 0) < 70:
                continue
            leader = by_id.get(lid)
            if leader is None:
                continue
            if _clamp(getattr(leader, "morale", 70)) < 65:
                continue
            steadied = 0
            for pid in c["member_ids"]:
                if pid == lid:
                    continue
                p = by_id.get(pid)
                if p is None:
                    continue
                if _clamp(getattr(p, "morale", 70)) < 50:
                    _bump(p, 1)
                    steadied += 1
            if steadied:
                lines.append(f"{_name(leader)} steadied his guys.")
    except Exception:
        pass
    return lines


# --------------------------------------------------------------------------
# Morale cascades
# --------------------------------------------------------------------------

def _bump(player: Any, delta: float) -> None:
    try:
        player.morale = _clamp(getattr(player, "morale", 70) + delta)
    except Exception:
        pass


def _adapt_dampen(player: Any, delta: float) -> float:
    """Adaptability morale-shock dampening (T1 refinement, 2026-09-30).

    Negative deltas only: a high-adaptability player absorbs trade shocks,
    benchings, demotions and losing-streak drag better (rails [0.75, 1.0]
    via reputation_system.adaptability_shock_mult). Positive deltas pass
    through untouched.
    """
    try:
        if delta < 0:
            import reputation_system as _rs
            return delta * _rs.adaptability_shock_mult(player)
    except Exception:
        pass
    return delta


def cascade_on_trade(team: Any, traded: Any = None, arriving: Any = None,
                     date_str: str = "") -> List[str]:
    """A trade shakes the room. Departures hurt; arrivals must integrate.

    Called for BOTH sides: the old team loses `traded`, the new team
    gains `arriving`.
    """
    lines: List[str] = []
    dr = ensure_dressing_room_fields(team)
    tname = str(getattr(team, "team_name", "the club"))

    if traded is not None:
        tname_p = _name(traded)
        letter = str(getattr(traded, "captaincy", "") or "").upper()
        base_hit = 8 if letter == "C" else (5 if letter == "A" else 3)
        # The captain steadies the room -- unless he was the one traded.
        cap = captain_of(team)
        steady = (cap is not None and cap is not traded
                  and influence_of(cap) >= 70)
        if steady:
            base_hit = max(1, int(round(base_hit * 0.5)))
        # The departed player is already off the roster by the time the
        # post-trade hook runs -- include him in the grouping so the room
        # knows which clique it lost.
        clique = clique_of(team, traded, extra=traded)
        for p in _roster(team):
            if p is traded:
                continue
            if clique is not None and _pid(p) in clique["member_ids"]:
                _bump(p, _adapt_dampen(p, -base_hit * (0.5 + clique["bond"])))
            else:
                # Ambient hit: a strong leader in good spirits keeps his
                # own guys' morale in check. T1 refinement: adaptability
                # dampens the shock per player on top of the leader's
                # steadying hand.
                _bump(p, _adapt_dampen(p, _leader_dampen(team, p, -1)))
        # After the shock, strong leaders pull their lowest guys back
        # from the brink -- the room doesn't spiral on one trade.
        try:
            lines.extend(_leaders_settle(team))
        except Exception:
            pass
        if letter == "C":
            lines.append(f"{tname_p} (C) is gone -- the room looks for a new voice.")
        elif steady:
            lines.append(f"{tname_p} was dealt. {_name(cap)} steadied the room.")
        else:
            lines.append(f"{tname_p} was dealt. The room feels it.")
        if clique is not None:
            cname = str(clique['name'] or "")
            if cname.lower().startswith("the "):
                cname = cname[4:]
            lines.append(f"The {cname} take it hardest.")
        # A departure clears his arrival record: if he's ever re-acquired,
        # the room treats him as a new face again.
        try:
            dr["arrivals"].pop(_pid(traded), None)
        except Exception:
            pass

    if arriving is not None:
        # Who he is shapes the welcome -- blue chips and bona fide vets
        # move the room differently than a depth plug. Shared core with
        # every non-trade arrival path.
        try:
            lines.extend(_arrival_reaction(team, arriving, how="trade",
                                           date_str=date_str))
        except Exception:
            pass

    for ln in lines:
        # _arrival_reaction already date-prefixes its lines; the trade's own
        # departure lines still need it. Never double-prefix.
        if date_str and not ln.startswith("["):
            ln = f"[{date_str}] " + ln
        _log(team, ln)
    return lines


def integration_of(team: Any, player: Any) -> int:
    """How settled an arrival is (0-100). Grows ~8 pts per game played."""
    dr = ensure_dressing_room_fields(team)
    rec = dr["arrivals"].get(_pid(player))
    if not rec:
        return 100
    try:
        gp_now = int(getattr(player, "stats", None)
                     and getattr(player.stats, "games_played", 0) or 0)
        played = max(0, gp_now - int(rec.get("gp_at_arrival", 0)))
    except Exception:
        played = 0
    base = 25 if clique_of(team, player) is None else 60
    from reputation_system import who_he_knows
    from second_career import room_voice
    base += 6 * room_voice(team)        # an assistant GM who was one of them
    return _clamp(base + 15 * who_he_knows(player, team)[0] + played * 8,
                  0, 100)


def _event_player_names(event: Any):
    """Yield candidate player-name strings from a media event payload.

    media_system.py is inconsistent: some events are plain dicts, others
    are MediaEvent dataclasses carrying a ``details`` dict. Trade events
    name players under list keys (``traded_players``/``received_players``),
    signings under ``player``. This normalizes every shape the backend
    actually produces.
    """
    data = event
    if not isinstance(data, dict):
        try:
            data = getattr(event, "details", None)
        except Exception:
            data = None
    if not isinstance(data, dict):
        return
    for key in ("player_name", "player", "target", "subject"):
        try:
            v = data.get(key)
        except Exception:
            v = None
        if isinstance(v, str) and v.strip():
            yield v.strip()
    for key in ("players_involved", "traded_players", "received_players",
                "players"):
        try:
            v = data.get(key)
        except Exception:
            v = None
        if isinstance(v, (list, tuple)):
            for item in v:
                if isinstance(item, str) and item.strip():
                    yield item.strip()


def cascade_on_press(team: Any, event: Any,
                     response_choice: str) -> List[str]:
    """Press answers ripple through the room -- individuals AND groups."""
    import fallouts
    lines: List[str] = []
    roster = _roster(team)
    if not roster:
        return lines
    by_name = {_name(p).lower(): p for p in roster}
    target = None
    for cand in _event_player_names(event):
        if cand.lower() in by_name:
            target = by_name[cand.lower()]
            break

    def _clique_bump(player: Any, delta: float) -> None:
        c = clique_of(team, player)
        if c is None:
            return
        for p in roster:
            if p is not player and _pid(p) in c["member_ids"]:
                _bump(p, delta)

    rc = str(response_choice or "").lower()
    if rc == "critical" and target is not None:
        _bump(target, -6)
        _clique_bump(target, -3)
        fallouts.said_in_public(team, target, rc)
        lines.append(f"You hung {_name(target)} out to dry. His group noticed.")
    elif rc == "supportive" and target is not None:
        _bump(target, 4)
        _clique_bump(target, 2)
        fallouts.said_in_public(team, target, rc)
        lines.append(f"Backing {_name(target)} publicly lifted his corner of the room.")
    elif rc == "confident":
        for p in roster:
            _bump(p, 2)
        cap = captain_of(team)
        if cap is not None and influence_of(cap) >= 70:
            for p in roster:
                _bump(p, 1)
            lines.append(f"Confident words, and {_name(cap)} echoed them. Room +.")
        else:
            lines.append("Confident words in front of the cameras. Room +.")
    elif rc in ("dismissive", "hostile"):
        for p in roster:
            _bump(p, _leader_dampen(team, p, -2))
        lines.append("The room saw the brush-off. Nobody loves a siege -- yet.")
    elif rc == "controversial":
        if target is not None:
            _bump(target, -4)
            _clique_bump(target, -2)
            fallouts.said_in_public(team, target, rc)
        for p in roster:
            _bump(p, _leader_dampen(team, p, -1))
        lines.append("A controversial answer always costs someone in the room.")
    elif rc in ("professional", "thoughtful", "diplomatic"):
        lines.append("A calm, professional answer. The room barely blinked.")

    for ln in lines:
        _log(team, ln)
    return lines


def auto_press_response(team: Any, event: Any) -> List[str]:
    """AI press handling -- the same cascade a user's answers trigger.

    The only difference is who picks the answer: a simple situational read
    (room mood + a little noise) instead of a human at the podium. This is
    the automation/sim difference the even-playing-field rule allows --
    same mechanic, same magnitudes, no human in the loop.

    A content room gets confident answers; a neutral room gets professional
    ones; an unhappy room gets diplomatic/supportive spin, with the odd
    dismissive brush-off or controversial slip, exactly as a human GM's
    choices would land through cascade_on_press.
    """
    import random
    mood = room_mood(team)
    r = random.random()
    if mood >= 60:
        choice = ("confident" if r < 0.60
                  else "supportive" if r < 0.85 else "professional")
    elif mood >= 40:
        choice = ("professional" if r < 0.50
                  else "confident" if r < 0.75 else "diplomatic")
    else:
        choice = ("diplomatic" if r < 0.40
                  else "supportive" if r < 0.70
                  else "dismissive" if r < 0.90 else "controversial")
    lines = cascade_on_press(team, event, choice)
    _log(team, f"(Automated press answer: {choice}.)")
    return lines


# --------------------------------------------------------------------------
# Team talks -> momentum
# --------------------------------------------------------------------------

def _coach_influence(team: Any) -> int:
    """Head-coach influence (1-100). Mirrors the engagement foundation."""
    try:
        staff = list(getattr(team, "staff", []) or [])
        for s in staff:
            role = str(getattr(s, "role", "")).upper()
            if "HEAD" in role and "COACH" in role:
                return _clamp(getattr(s, "influence", 65) or 65, 40, 99)
        if staff:
            return _clamp(getattr(staff[0], "influence", 65) or 65, 40, 99)
    except Exception:
        pass
    return 65


def talk_fit(tone: str, score_state: str, situation: str = "pregame",
             rival: Any = False, streak: Any = 0) -> float:
    """How well a tone suits the moment, 0-100. The talk itself and the
    screens' previews both read this."""
    fit = TONE_FIT.get((tone, score_state), 55)
    try:
        streak = int(streak or 0)
    except (TypeError, ValueError):
        streak = 0
    # Losing streaks crave calm; rivalry games crave fire.
    if streak <= -2 and tone == "calm":
        fit = min(100, fit + 12)
    if rival and tone == "fired-up" and situation == "pregame":
        fit = min(100, fit + 12)
    # A fired-up talk when comfortably ahead reads as panic.
    if score_state == "leading" and tone == "fired-up":
        fit = max(5, fit - 10)
    return fit


#: How a man takes a talk, by personality: what reaches him, what loses
#: him, and the words for it. Each tone gains as many as it loses, so no
#: tone is the right one for every room.
TALK_TASTE = {
    "Driven": ("fired-up", "cautious", "Wants to be challenged"),
    "Professional": ("calm", "fired-up", "Wants a clear plan, not noise"),
    "Laid-back": ("calm", "fired-up", "Switches off when voices rise"),
    "Volatile": ("fired-up", "cautious", "Feeds off emotion"),
    "Loyal": ("cautious", "fired-up", "Wants everyone to do his job"),
    "Ambitious": ("fired-up", "calm", "Wants to hear it matters"),
}


def talk_taste(team: Any, player: Any, speaker: str = "coach"):
    """({tone: pull}, words): how he takes each tone right now, from -2
    (loses him) to +2 (reaches him), and what there is to know of him."""
    from manager_career import get_player_personality
    likes, hates, words = TALK_TASTE.get(
        get_player_personality(player), ("calm", "fired-up", ""))
    pull = {t: (t == likes) - (t == hates) for t in TONES}
    morale = getattr(player, "morale", 70)
    if morale is not None and morale < 45:
        pull["fired-up"] -= 1
        pull["calm"] += 1
        words = "Low on confidence. Needs a quiet word"
    if speaker == "coach":
        try:
            import reputation_system as _rs
            heard = _rs.player_coach_response(
                player, _room_head_coach(team), {"team": team})["label"]
        except Exception:
            heard = ""
        if heard in ("Tuning out", "Quit on coach"):
            pull = {t: v - 1 - (heard == "Quit on coach")
                    for t, v in pull.items()}
            words = "Has stopped listening to the coach"
        import fallouts
        if any(p is player for p in fallouts.open_ones(
                team, "coach", fallouts.MEETING)):
            pull = {t: v - 1 for t, v in pull.items()}
            words = "At odds with the coach"
    return {t: max(-2, min(2, v)) for t, v in pull.items()}, words


def give_talk(team: Any, tone: str, context: Dict[str, Any],
              speaker: str = "coach", rng: Any = None,
              day_key: Any = None,
              lasting: bool = True) -> Dict[str, Any]:
    """Deliver a team talk. Returns the outcome dict and queues momentum.

    tone: calm | fired-up | cautious.
    context: {situation: pregame|intermission, score_state:
              leading|trailing|tied, rival: bool, streak: int}.
    speaker: coach | captain.
    Outcome tiers: landed (+2) / steady (+1) / flat (0) / backfired (-1).

    Cap / cooldown: the room tunes out repeats. A pending, unconsumed talk
    for the same situation means today's words were already heard -- the
    new talk still replaces the pending record (the latest tone is what
    the sim reads) but grants no further morale. The sim consumes (clears)
    the record at game start / second intermission, so the next game's
    talk is fresh again. A pending talk stamped with an older day_key is
    stale, not a repeat.
    """
    rng = rng or random
    tone = tone if tone in TONES else "calm"
    score_state = str(context.get("score_state", "tied"))
    situation = str(context.get("situation", "pregame"))

    if speaker == "captain":
        cap = captain_of(team)
        speaker_inf = influence_of(cap) if cap is not None else 50
        speaker_name = _name(cap) if cap is not None else "the captain"
    else:
        import fallouts
        speaker_inf = _coach_influence(team) - fallouts.talk_weight(team)
        speaker_name = "the coach"

    fit = talk_fit(tone, score_state, situation, context.get("rival"),
                   context.get("streak", 0))

    effectiveness = (0.55 * speaker_inf + 0.45 * fit
                     + rng.uniform(-10, 10))
    if effectiveness >= 78:
        outcome, boost, room = "landed", 2, 3
        note = "The room is buzzing."
    elif effectiveness >= 55:
        outcome, boost, room = "steady", 1, 1
        note = "Nods around the room."
    elif effectiveness >= 35:
        outcome, boost, room = "flat", 0, 0
        note = "It didn't quite land."
    else:
        outcome, boost, room = "backfired", -1, -2
        note = "A few eye-rolls. Wrong tone, wrong moment."

    dr = ensure_dressing_room_fields(team)
    # Repeat cooldown (see docstring): a pending, unconsumed talk for the
    # same situation means the room already heard today's words.
    pending = dr.get("intermission") if situation == "intermission" \
        else dr.get("pregame")
    repeat = isinstance(pending, dict)
    if repeat and day_key is not None:
        prev_day = pending.get("day_key")
        if prev_day is not None and prev_day != day_key:
            repeat = False  # stale pending talk from an earlier day
    if repeat:
        room = 0
        # First talk is final: repeats cannot reroll the boost.
        boost = int(pending.get("boost", 0) or 0)
        outcome = pending.get("outcome", outcome)
        note = (f"{note} The room has heard enough for now -- "
                f"no further lift.")

    # The room absorbs it. A good talk always helps tonight, but it only
    # lifts the mood for good about once a week: it was every day before.
    heard: Dict[str, Any] = {}
    if lasting and not repeat:
        import reputation_system as _rs
        lift = not _rs.action_wait(team, "talk_lift")
        raised = False
        for p in _roster(team):
            pull, _words = talk_taste(team, p, speaker)
            change = room + pull[tone]
            heard[str(_pid(p))] = change
            if change < 0 or lift:
                _bump(p, change)
                raised = raised or change > 0
        if raised:
            _rs.use_action(team, "talk_lift")
        if speaker == "captain" and outcome == "landed":
            import fallouts     # a captain who is heard settles people
            for p in fallouts.open_ones(team):
                fallouts.calm(p, 5)

    record = {"tone": tone, "speaker": speaker, "speaker_name": speaker_name,
              "outcome": outcome, "boost": boost, "note": note,
              "context": dict(context), "day_key": day_key,
              "repeat": bool(repeat)}
    if heard:
        record["heard"] = heard
        dr["last_talk"] = record
    try:
        if situation == "intermission":
            dr["intermission"] = record
        else:
            dr["pregame"] = record
    except Exception:
        pass
    if not repeat and lasting:
        # Only the talks you gave: the coach's own, two a game, filled the
        # whole log.
        who = speaker_name if speaker == "captain" else "The coach"
        _log(team, f"{who} gave a {tone} talk before the game. {note}"
             if situation != "intermission" else
             f"{who} gave a {tone} talk between periods. {note}")
    return record


#: Share of the gap to his usual mood a player closes in a day (half of a
#: lift or a knock is gone in about two weeks).
MORALE_SETTLE = 0.05


def usual_morale(player: Any, team: Any, senior: bool = True,
                 led: Any = None) -> float:
    """Where a player's morale sits when nothing special happened: higher
    on a winning club and for a man happy with his lot, lower otherwise.
    Good leaders take the edge off a bad run, and a room without any feels
    it more. `led` is the room's leader_strength, if already known."""
    level = 70.0
    recent = list(getattr(team, "recent_results", None) or [])[-10:]
    if senior and len(recent) >= 5:
        points = sum({"W": 2, "OTL": 1}.get(r, 0) for r in recent)
        run = (points / (2.0 * len(recent)) - 0.55) * 30.0
        if run < 0:
            if led is None:
                from reputation_system import leader_strength
                led = leader_strength(_roster(team))
            run *= 1.3 - 0.6 * led
        level += run
    happy = getattr(player, "happiness", 70)
    level += ((70 if happy is None else float(happy)) - 70.0) * 0.3
    return max(45.0, min(88.0, level))


def settle_morale(league: Any) -> None:
    """Once a day: every player's morale drifts towards his usual mood."""
    from reputation_system import leader_strength
    for team in getattr(league, "teams", None) or ():
        led = leader_strength(_roster(team))
        for bucket, senior in (("roster", True), ("ahl_roster", False)):
            for p in getattr(team, bucket, None) or ():
                try:
                    now = float(getattr(p, "morale", 70) or 70)
                    p.morale = round(now + MORALE_SETTLE * (
                        usual_morale(p, team, senior, led) - now), 2)
                except Exception:
                    continue


def auto_talk(team: Any, context: Dict[str, Any], rng: Any = None,
              day_key: Any = None) -> Dict[str, Any]:
    """The AI path: the coach addresses the room through give_talk().

    Same mechanics as a user talk -- tone chosen by a simple read of the
    situation, effectiveness from real coach influence. Same repeat
    cooldown as a user talk (see give_talk). It moves tonight's momentum
    only: two or three of these a game, every game, used to lift the whole
    league's morale into the 90s by November and keep it there.
    """
    rng = rng or random
    state = str(context.get("score_state", "tied"))
    situation = str(context.get("situation", "pregame"))
    if state == "trailing":
        tone = "fired-up"
    elif state == "leading":
        tone = "cautious" if situation == "intermission" else "calm"
    else:
        tone = "calm"
    return give_talk(team, tone, context, speaker="coach", rng=rng,
                     day_key=day_key, lasting=False)


def consume_pregame_boost(team: Any) -> int:
    """Read and clear the pending pre-game boost (sim calls this)."""
    dr = ensure_dressing_room_fields(team)
    talk = dr.get("pregame")
    if talk is None:
        talk = auto_talk(team, {"situation": "pregame", "score_state": "tied",
                               "rival": False, "streak": 0})
    try:
        dr["pregame"] = None
    except Exception:
        pass
    try:
        return int(talk.get("boost", 0))
    except Exception:
        return 0


def consume_intermission_boost(team: Any, score_diff: int = 0) -> int:
    """Read and clear the pending intermission boost (sim calls this)."""
    dr = ensure_dressing_room_fields(team)
    talk = dr.get("intermission")
    if talk is None:
        if score_diff > 0:
            state = "leading"
        elif score_diff < 0:
            state = "trailing"
        else:
            state = "tied"
        talk = auto_talk(team, {"situation": "intermission",
                               "score_state": state,
                               "rival": False, "streak": 0})
    try:
        dr["intermission"] = None
    except Exception:
        pass
    try:
        return int(talk.get("boost", 0))
    except Exception:
        return 0


def apply_pregame_talks(sim: Any) -> None:
    """Sim hook: read both rooms' pre-game words, nudge opening momentum.

    Called once at game start. Additive: nudge_momentum caps the swing.
    """
    try:
        home = getattr(sim, "home_team", None)
        away = getattr(sim, "away_team", None)
        if home is None or away is None:
            return
        import impact_system as _imp
    except Exception:
        return
    boosts = {}
    for team, is_home in ((home, True), (away, False)):
        try:
            boosts[is_home] = consume_pregame_boost(team)
        except Exception:
            boosts[is_home] = 0
    net = boosts.get(True, 0) - boosts.get(False, 0)
    try:
        if net > 0:
            for _ in range(min(2, net)):
                _imp.nudge_momentum(sim, home, strength=1.0)
        elif net < 0:
            for _ in range(min(2, -net)):
                _imp.nudge_momentum(sim, away, strength=1.0)
    except Exception:
        pass


def apply_intermission_talk(sim: Any) -> None:
    """Sim hook: second-intermission words nudge third-period momentum."""
    try:
        home = getattr(sim, "home_team", None)
        away = getattr(sim, "away_team", None)
        if home is None or away is None:
            return
        import impact_system as _imp
        diff = int(getattr(sim, "home_score", 0) or 0) - int(
            getattr(sim, "away_score", 0) or 0)
    except Exception:
        return
    boosts = {}
    for team, is_home in ((home, True), (away, False)):
        try:
            boosts[is_home] = consume_intermission_boost(
                team, score_diff=diff if is_home else -diff)
        except Exception:
            boosts[is_home] = 0
    net = boosts.get(True, 0) - boosts.get(False, 0)
    try:
        if net > 0:
            for _ in range(min(2, net)):
                _imp.nudge_momentum(sim, home, strength=1.0)
        elif net < 0:
            for _ in range(min(2, -net)):
                _imp.nudge_momentum(sim, away, strength=1.0)
    except Exception:
        pass
# --------------------------------------------------------------------------
# DressingRoomView -- the FM24-style dedicated screen
# --------------------------------------------------------------------------

try:
    _CTkFrame = __import__("customtkinter").CTkFrame
except Exception:  # native Qt / headless: sim logic must still import
    _CTkFrame = object


class DressingRoomView(_CTkFrame):
    """Dressing Room: hierarchy, social groups, team talks, room feed."""

    def __init__(self, parent, app=None):
        if _CTkFrame is object:
            raise RuntimeError(
                "legacy Tk dressing-room view unavailable: "
                "customtkinter is not installed")
        import customtkinter as ctk
        from ctk_theme import (
            init_ctk_theme, primary_button, secondary_button, heading, body,
            TEAL, TEAL_HOVER, BG, PANEL, CARD, BORDER,
            TEXT, TEXT_DIM, TEXT_FAINT, GOLD, GREEN, RED, BLUE,
            ROW_HOVER, ROW_SELECTED,
        )
        self._ctk = ctk
        self._ct = dict(TEAL=TEAL, TEAL_HOVER=TEAL_HOVER, BG=BG, PANEL=PANEL,
                        CARD=CARD, BORDER=BORDER, TEXT=TEXT, TEXT_DIM=TEXT_DIM,
                        TEXT_FAINT=TEXT_FAINT, GOLD=GOLD, GREEN=GREEN,
                        RED=RED, BLUE=BLUE, ROW_HOVER=ROW_HOVER,
                        ROW_SELECTED=ROW_SELECTED)
        self._primary_button = primary_button
        self._secondary_button = secondary_button
        self._heading = heading
        self._body = body
        init_ctk_theme()

        ctk.CTkFrame.__init__(self, parent)
        self.app = app if app is not None else parent
        self._close_screen = None
        self.configure(fg_color=BG)

        self._tone_var = ctk.StringVar(value="calm")
        self._speaker_var = ctk.StringVar(value="coach")
        self._itone_var = ctk.StringVar(value="calm")
        self._ispeaker_var = ctk.StringVar(value="coach")
        self._rival_var = ctk.BooleanVar(value=False)

        self._create_interface()
        self.refresh()
        try:
            self.app.open_windows["dressing_room"] = self
        except Exception:
            pass

    # -- lifecycle ------------------------------------------------------
    def close_view(self):
        fn = getattr(self, "_close_screen", None)
        if callable(fn):
            fn()
        else:
            self.destroy()

    def _on_closing(self):
        try:
            if "dressing_room" in self.app.open_windows:
                del self.app.open_windows["dressing_room"]
        except Exception:
            pass
        self.close_view()

    def _team(self):
        return getattr(self.app, "user_team", None)

    # -- layout ---------------------------------------------------------
    def _make_card(self, parent, title):
        ctk = self._ctk
        ct = self._ct
        card = ctk.CTkFrame(parent, fg_color=ct["CARD"], corner_radius=10,
                            border_width=1, border_color=ct["BORDER"])
        self._heading(card, text=title, size=14).pack(anchor="w", padx=12,
                                                     pady=(8, 4))
        return card

    def _create_interface(self):
        ctk = self._ctk
        ct = self._ct
        # Single scroll level for the whole view: one outer scroll, no
        # nested scrollable cards inside (they used to clip row 3 off the
        # bottom of the window at 1600x900).
        main = ctk.CTkScrollableFrame(self, fg_color=ct["BG"])
        main.pack(fill="both", expand=True, padx=12, pady=12)

        # Header
        header = ctk.CTkFrame(main, fg_color=ct["PANEL"], corner_radius=10)
        header.pack(fill="x", pady=(0, 10))
        self._heading(header, text="Dressing Room").pack(side="left", padx=16,
                                                        pady=10)
        self.header_mood = ctk.CTkLabel(header, text="",
                                       font=("Segoe UI", 15, "bold"))
        self.header_mood.pack(side="right", padx=16, pady=10)
        self.header_line = ctk.CTkLabel(header, text="", font=("Segoe UI", 12),
                                        text_color=ct["TEXT_DIM"])
        self.header_line.pack(side="left", padx=8, pady=10)

        # Captaincy-crisis banner (hidden unless the weekly tick flags one)
        self.crisis_banner = self._build_crisis_banner(main)
        self.crisis_banner.pack(fill="x", pady=(0, 10))
        self.crisis_banner.pack_forget()

        # Row 1: hierarchy | team talk
        row1 = ctk.CTkFrame(main, fg_color=ct["BG"])
        row1.pack(fill="x", pady=(0, 10))
        self._row1 = row1

        hier_card = self._make_card(row1, "Hierarchy")
        hier_card.pack(side="left", fill="both", expand=True, padx=(0, 6))
        self.hier_scroll = ctk.CTkFrame(hier_card, fg_color=ct["CARD"])
        self.hier_scroll.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        talk_card = self._make_card(row1, "Team Talk")
        talk_card.pack(side="left", fill="both", expand=True, padx=(6, 0))
        self.talk_body = ctk.CTkFrame(talk_card, fg_color=ct["CARD"])
        self.talk_body.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self._build_talk_ui(self.talk_body, pregame=True)

        # Row 2: social groups | intermission + feed
        row2 = ctk.CTkFrame(main, fg_color=ct["BG"])
        row2.pack(fill="x")

        sg_card = self._make_card(row2, "Social Groups")
        sg_card.pack(side="left", fill="both", expand=True, padx=(0, 6))
        self.sg_scroll = ctk.CTkFrame(sg_card, fg_color=ct["CARD"])
        self.sg_scroll.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        right = ctk.CTkFrame(row2, fg_color=ct["BG"])
        right.pack(side="left", fill="both", expand=True, padx=(6, 0))

        italk_card = self._make_card(right, "Intermission Talk (3rd period)")
        italk_card.pack(fill="x", pady=(0, 10))
        self.italk_body = ctk.CTkFrame(italk_card, fg_color=ct["CARD"])
        self.italk_body.pack(fill="x", padx=8, pady=(0, 8))
        self._build_talk_ui(self.italk_body, pregame=False)

        feed_card = self._make_card(right, "Room Feed")
        feed_card.pack(fill="both", expand=True)
        self.feed_label = ctk.CTkLabel(feed_card, text="", justify="left",
                                       anchor="nw", font=("Segoe UI", 11),
                                       wraplength=430)
        self.feed_label.pack(fill="both", expand=True, padx=12, pady=(0, 10))

        # Row 3: coaching (carousel) | decisions (causal receipts)
        row3 = ctk.CTkFrame(main, fg_color=ct["BG"])
        row3.pack(fill="x", pady=(10, 0))

        coach_card = self._make_card(row3, "Coaching")
        coach_card.pack(side="left", fill="both", expand=True, padx=(0, 6))
        self.coach_body = ctk.CTkFrame(coach_card, fg_color=ct["CARD"])
        self.coach_body.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self._build_coach_ui(self.coach_body)

        dec_card = self._make_card(row3, "Decisions")
        dec_card.pack(side="left", fill="both", expand=True, padx=(6, 0))
        self.decisions_label = ctk.CTkLabel(
            dec_card, text="", justify="left", anchor="nw",
            font=("Segoe UI", 10), wraplength=430,
            text_color=ct["TEXT_DIM"])
        self.decisions_label.pack(fill="both", expand=True, padx=12,
                                  pady=(0, 10))
        # Repair row: "clear the air" with a deposed captain holding a
        # grudge against management (captaincy_change.py). Hidden unless
        # such a player is on the roster.
        self._repair_row = ctk.CTkFrame(dec_card, fg_color="transparent")
        self._repair_label = ctk.CTkLabel(
            self._repair_row, text="", justify="left", anchor="w",
            font=("Segoe UI", 10, "bold"), text_color=ct["GOLD"],
            wraplength=300)
        self._repair_label.pack(side="left", padx=12)
        self._repair_btn = ctk.CTkButton(
            self._repair_row, text="Clear the air", width=130, height=28,
            fg_color=ct["TEAL"], hover_color=ct["TEAL_HOVER"],
            font=("Segoe UI", 10, "bold"),
            command=self._clear_the_air)
        self._repair_btn.pack(side="right", padx=12, pady=(0, 8))

    def _build_crisis_banner(self, parent):
        """Captaincy-crisis decision event banner (hidden unless a crisis is
        flagged by the weekly tick)."""
        ctk = self._ctk
        ct = self._ct
        banner = ctk.CTkFrame(parent, fg_color="#3a2a12", corner_radius=10)
        self._crisis_title = ctk.CTkLabel(
            banner, text="", font=("Segoe UI", 12, "bold"),
            text_color=ct["GOLD"], wraplength=900, justify="left")
        self._crisis_title.pack(side="left", padx=14, pady=8)
        btnrow = ctk.CTkFrame(banner, fg_color="transparent")
        btnrow.pack(side="right", padx=12, pady=8)
        self._reassign_var = ctk.StringVar(value="")
        self._reassign_menu = ctk.CTkOptionMenu(btnrow, variable=self._reassign_var,
                                               values=[""], width=140)
        self._reassign_menu.pack(side="left", padx=(0, 6))
        for key, label in (("keep", "Keep the C"),
                           ("challenge", "Challenge privately"),
                           ("strip", "Strip the C"),
                           ("reassign", "Reassign")):
            b = ctk.CTkButton(btnrow, text=label, width=130, height=28,
                              fg_color=ct["TEAL"], hover_color=ct["TEAL_HOVER"],
                              font=("Segoe UI", 10, "bold"),
                              command=lambda k=key: self._resolve_crisis(k))
            b.pack(side="left", padx=(0, 6))
        return banner

    def _clear_the_air(self):
        """One direct conversation to repair a fractured relationship
        (captaincy_change.clear_the_air). One attempt per month."""
        team = self._team()
        if team is None:
            return
        try:
            import captaincy_change as _cc
        except Exception:
            return
        grudged = [p for p in _roster(team)
                   if float(getattr(p, "_gm_grudge", 0.0) or 0.0) > 0]
        if not grudged:
            return
        old = grudged[0]
        try:
            # Non-modal FYI cards (gating T2-Phase 0): no OS-modal dialog.
            from popup_system import notify_card
            today = self.app.current_date.isoformat()[:7]
            if getattr(old, "_grudge_talk_stamp", "") == today:
                notify_card(self, "Not yet",
                            "You've already tried this month. Give it time.")
                return
            league = getattr(self.app, "league", None)
            res = _cc.clear_the_air(old, team, league)
            old._grudge_talk_stamp = today
            notify_card(self, "Clear the Air", "\n".join(res.get("lines", [])))
        except Exception as e:
            # Honest failure: the conversation never happened, so say so
            # instead of leaving the user guessing.
            try:
                from popup_system import notify_card
                notify_card(self, "Clear the Air",
                            "That conversation didn't happen -- something "
                            f"went wrong ({e}). No grudges were cleared; "
                            "you can try again.")
            except Exception:
                pass
        try:
            self.refresh()
        except Exception:
            pass

    def _resolve_crisis(self, choice):
        team = self._team()
        if team is None:
            return
        new_c = None
        if choice == "reassign":
            want = self._reassign_var.get()
            for p in _roster(team):
                if _name(p) == want:
                    new_c = p
                    break
            if new_c is None:
                # No challenger chosen: require an explicit successor via a
                # question card. Never silently auto-strip the C.
                self._ask_successor_choice(team)
                return
        self._apply_crisis_resolution(team, choice, new_c)

    def _successor_candidates(self, team):
        """Named challengers first, else the highest-influence skaters."""
        names = []
        try:
            detail = ensure_dressing_room_fields(team).get(
                "captaincy_crisis_detail", {}) or {}
            names = [n for n in (detail.get("challenger_names") or [])
                     if n]
        except Exception:
            names = []
        roster = [p for p in _roster(team)]
        matched = [n for n in names
                   if any(_name(p) == n for p in roster)]
        if matched:
            return matched[:4]
        try:
            cap = captain_of(team)
        except Exception:
            cap = None
        ranked = sorted((p for p in roster if p is not cap),
                        key=lambda p: influence_of(p), reverse=True)
        return [_name(p) for p in ranked[:3]]

    def _ask_successor_choice(self, team):
        """Reassign demands a named successor -- ask, don't assume.

        Non-modal question card (Eastside grammar): dismissing decides
        nothing and the crisis banner stays up."""
        try:
            from popup_system import ask_card
        except Exception:
            return
        cands = self._successor_candidates(team)
        buttons = [(n, n, "primary") for n in cands]
        buttons.append(("Not now", None, "secondary"))

        def _on_answer(value):
            if not value:
                return  # deferred -- the crisis stays open
            picked = None
            for p in _roster(team):
                if _name(p) == value:
                    picked = p
                    break
            if picked is None:
                return
            self._apply_crisis_resolution(team, "reassign", picked)

        try:
            ask_card(self, "Name the Successor",
                     "Reassigning the C needs a name -- who gets it?\n"
                     "Closing this card decides nothing; the crisis stays "
                     "open until you choose.",
                     buttons, on_answer=_on_answer)
        except Exception:
            pass

    def _crisis_receipt_text(self, team, lines):
        """Render the just-persisted crisis receipt for the in-the-moment
        card: outcome lines plus who gained/paid, from the stored receipt."""
        try:
            recs = ensure_dressing_room_fields(team).get(
                "practice_receipts", []) or []
            rec = recs[-1] if recs else {}
        except Exception:
            rec = {}
        parts = list(lines or [])
        gained = rec.get("gained") or []
        paid = rec.get("paid") or []
        if gained:
            parts.append("")
            parts.append("Steadier: " + ", ".join(
                f"{g[0]} ({g[1]:+g})" for g in gained[:4]))
        if paid:
            parts.append("Cost: " + ", ".join(
                f"{p[0]} ({p[1]:+g})" for p in paid[:4]))
        for rel in (rec.get("relationships") or [])[:2]:
            parts.append(rel)
        text = "\n".join(parts).strip()
        return text or "The room absorbs the decision."

    def _apply_crisis_resolution(self, team, choice, new_c):
        date_str = ""
        try:
            date_str = self.app.current_date.isoformat()
        except Exception:
            pass
        try:
            lines = resolve_captaincy_crisis(team, choice, new_captain=new_c,
                                            date_str=date_str)
        except Exception:
            # Honest failure: keep the crisis open, say so.
            try:
                from popup_system import notify_card
                notify_card(self, "Captaincy Crisis",
                            "That decision didn't go through -- the crisis "
                            "is still open. Try again.")
            except Exception:
                pass
            return
        try:
            ensure_dressing_room_fields(team)["captaincy_crisis"] = False
        except Exception:
            pass
        # Show the persisted receipt in the moment (non-modal).
        try:
            from popup_system import notify_card
            notify_card(self, "Captaincy Crisis Resolved",
                        self._crisis_receipt_text(team, lines))
        except Exception:
            pass
        self.refresh()

    def _build_coach_ui(self, parent):
        """Head-coach card: style, demanding axis, trust, shelf life, and
        the carousel (fire -> candidates -> hire)."""
        ctk = self._ctk
        ct = self._ct
        self._coach_info = ctk.CTkLabel(parent, text="", justify="left",
                                       anchor="nw", font=("Segoe UI", 11),
                                       wraplength=400)
        self._coach_info.pack(anchor="w", padx=10, pady=(6, 4))
        btnrow = ctk.CTkFrame(parent, fg_color="transparent")
        btnrow.pack(anchor="w", padx=10, pady=(0, 4))
        fire = ctk.CTkButton(btnrow, text="Fire coach", width=110, height=28,
                             fg_color="#7a2d2d", hover_color="#5f2222",
                             font=("Segoe UI", 10, "bold"),
                             command=self._fire_coach)
        fire.pack(side="left", padx=(0, 6))
        self._cand_var = ctk.StringVar(value="")
        self._cand_menu = ctk.CTkOptionMenu(btnrow, variable=self._cand_var,
                                            values=[""], width=200)
        self._cand_menu.pack(side="left", padx=(0, 6))
        hire = ctk.CTkButton(btnrow, text="Hire", width=80, height=28,
                             fg_color=ct["TEAL"], hover_color=ct["TEAL_HOVER"],
                             font=("Segoe UI", 10, "bold"),
                             command=self._hire_coach)
        hire.pack(side="left")
        self._coach_cands = []

    def _fire_coach(self):
        team = self._team()
        if team is None:
            return
        try:
            date_str = ""
            try:
                date_str = self.app.current_date.isoformat()
            except Exception:
                pass
            fire_coach(team, reason="fired", date_str=date_str,
                       league=getattr(getattr(self, "app", None),
                                      "league", None))
        except Exception:
            pass
        self.refresh()

    def _hire_coach(self):
        team = self._team()
        if team is None:
            return
        try:
            want = self._cand_var.get()
            cand = (getattr(self, "_cand_display", None) or {}).get(want)
            if cand is None:
                cand = next((c for c in self._coach_cands
                             if f"{c['name']} ({c['archetype']})" == want), None)
            if cand is None:
                return
            date_str = ""
            try:
                date_str = self.app.current_date.isoformat()
            except Exception:
                pass
            hire_coach(team, cand, date_str=date_str)
        except Exception:
            pass
        self.refresh()

    def _build_talk_ui(self, parent, pregame=True):
        ctk = self._ctk
        ct = self._ct
        tone_var = self._tone_var if pregame else self._itone_var
        speaker_var = self._speaker_var if pregame else self._ispeaker_var

        ctk.CTkLabel(parent, text="Tone:", font=("Segoe UI", 11),
                     text_color=ct["TEXT_DIM"]).pack(anchor="w", padx=4,
                                                    pady=(4, 0))
        ctk.CTkSegmentedButton(parent, values=list(TONES),
                               variable=tone_var).pack(anchor="w", padx=4,
                                                       pady=4)
        ctk.CTkLabel(parent, text="Speaker:", font=("Segoe UI", 11),
                     text_color=ct["TEXT_DIM"]).pack(anchor="w", padx=4)
        ctk.CTkSegmentedButton(parent, values=["coach", "captain"],
                               variable=speaker_var).pack(anchor="w", padx=4,
                                                          pady=4)
        if pregame:
            ctk.CTkCheckBox(parent, text="Rivalry game",
                            variable=self._rival_var).pack(anchor="w", padx=4,
                                                          pady=4)
        btn_row = ctk.CTkFrame(parent, fg_color=ct["CARD"])
        btn_row.pack(fill="x", pady=6)
        label = "Give pre-game talk" if pregame else "Queue intermission talk"
        cmd = self._give_pregame_talk if pregame else self._give_intermission_talk
        self._primary_button(btn_row, text=label, command=cmd).pack(
            side="left", padx=4)
        result = ctk.CTkLabel(btn_row, text="", font=("Segoe UI", 11),
                              wraplength=260, justify="left")
        result.pack(side="left", padx=8)
        if pregame:
            self.talk_result = result
        else:
            self.italk_result = result
        pending = ctk.CTkLabel(parent, text="", font=("Segoe UI", 11, "italic"),
                               text_color=ct["GOLD"], wraplength=380,
                               justify="left")
        pending.pack(anchor="w", padx=4, pady=(0, 4))
        if pregame:
            self.pregame_pending = pending
        else:
            self.intermission_pending = pending

    # -- actions ----------------------------------------------------------
    def _talk_context(self, situation):
        team = self._team()
        streak = 0
        try:
            streak = int(getattr(team, "streak", 0) or 0)
        except Exception:
            pass
        if streak <= -2:
            state = "trailing"
        elif streak >= 3:
            state = "leading"
        else:
            state = "tied"
        try:
            rival = bool(self._rival_var.get())
        except Exception:
            rival = False
        return {"situation": situation, "score_state": state,
                "rival": rival, "streak": streak}

    def _day_key(self):
        try:
            return self.app.current_date.isoformat()
        except Exception:
            return None

    def _give_pregame_talk(self):
        team = self._team()
        if team is None:
            return
        try:
            tone = self._tone_var.get()
            speaker = self._speaker_var.get()
        except Exception:
            tone, speaker = "calm", "coach"
        # MULTIPLAYER: route to the host; the canonical room state lives
        # there. Local give_talk would diverge the snapshot.
        try:
            from mp_routes import _mp_route as _route  # fix2 lane B: was windows (Tk) re-export
            _ctx = self._talk_context("pregame")
            if _route(self.app, "team_talk", {
                    "tone": tone, "situation": "pregame",
                    "speaker": speaker,
                    "score_state": _ctx.get("score_state", "tied"),
                    "rival": bool(_ctx.get("rival", False)),
                    "streak": int(_ctx.get("streak", 0) or 0)}):
                self._show_outcome(
                    self.talk_result,
                    {"outcome": "sent",
                     "note": "the host applies it; watch for the result."})
                self.refresh()
                return
        except Exception as _route_e:
            # Fail loud (fix2 lane B): silently applying locally in
            # MP-client mode would diverge from the host snapshot.
            print(f"MP team_talk routing failed, applying locally: {_route_e}")
        outcome = give_talk(team, tone, self._talk_context("pregame"),
                            speaker=speaker, day_key=self._day_key())
        self._show_outcome(self.talk_result, outcome)
        self.refresh()

    def _give_intermission_talk(self):
        team = self._team()
        if team is None:
            return
        try:
            tone = self._itone_var.get()
            speaker = self._ispeaker_var.get()
        except Exception:
            tone, speaker = "calm", "coach"
        # MULTIPLAYER: route to the host (see _give_pregame_talk).
        try:
            from mp_routes import _mp_route as _route  # fix2 lane B: was windows (Tk) re-export
            _ctx = self._talk_context("intermission")
            if _route(self.app, "team_talk", {
                    "tone": tone, "situation": "intermission",
                    "speaker": speaker,
                    "score_state": _ctx.get("score_state", "tied"),
                    "rival": bool(_ctx.get("rival", False)),
                    "streak": int(_ctx.get("streak", 0) or 0)}):
                self._show_outcome(
                    self.italk_result,
                    {"outcome": "sent",
                     "note": "the host applies it; watch for the result."})
                self.refresh()
                return
        except Exception as _route_e:
            # Fail loud (fix2 lane B): silently applying locally in
            # MP-client mode would diverge from the host snapshot.
            print(f"MP team_talk routing failed, applying locally: {_route_e}")
        outcome = give_talk(team, tone, self._talk_context("intermission"),
                            speaker=speaker, day_key=self._day_key())
        self._show_outcome(self.italk_result, outcome)
        self.refresh()

    def _show_outcome(self, label, outcome):
        ct = self._ct
        colors = {"landed": ct["GREEN"], "steady": ct["TEXT"],
                  "flat": ct["GOLD"], "backfired": ct["RED"],
                  "sent": ct["TEXT"]}
        try:
            if outcome.get("outcome") == "sent":
                # Multiplayer: routed to the host; the real outcome lands
                # via sync. Show the pending state honestly.
                label.configure(
                    text=f"Talk sent -- {outcome.get('note', '')}",
                    text_color=colors["sent"])
                return
            label.configure(
                text=f"{outcome['tone'].title()} talk {outcome['outcome']}: "
                     f"{outcome['note']}",
                text_color=colors.get(outcome["outcome"], ct["TEXT"]))
        except Exception:
            pass

    # -- refresh ----------------------------------------------------------
    def refresh(self):
        ctk = self._ctk
        ct = self._ct
        team = self._team()
        if team is None:
            return
        ensure_dressing_room_fields(team)

        mood = room_mood(team)
        cap = captain_of(team)
        try:
            self.header_mood.configure(
                text=f"Room mood {mood}/100",
                text_color=ct["GREEN"] if mood >= 70 else (
                    ct["GOLD"] if mood >= 50 else ct["RED"]))
            cap_line = f"Captain: {_name(cap)}" if cap is not None else "No captain"
            self.header_line.configure(text=f"{cap_line}  |  "
                                            f"{len(_roster(team))} players")
        except Exception:
            pass

        # Hierarchy rows with influence bars
        try:
            for w in self.hier_scroll.winfo_children():
                w.destroy()
            for row in hierarchy(team)[:24]:
                fr = ctk.CTkFrame(self.hier_scroll, fg_color="transparent")
                fr.pack(fill="x", pady=1)
                badge = row["letter"] if row["letter"] != "-" else " "
                ctk.CTkLabel(fr, text=badge, width=22,
                             font=("Segoe UI", 11, "bold"),
                             text_color=ct["GOLD"] if badge in "CA"
                             else ct["TEXT_FAINT"]).pack(side="left")
                _hier_lbl = ctk.CTkLabel(fr, text=row["name"], width=150,
                                         anchor="w",
                                         font=("Segoe UI", 11))
                _hier_lbl.pack(side="left")
                # EHM/FM24: right-click a name -> player menu.
                try:
                    from player_context_menu import bind_player_context
                    _hp = row.get("player")
                    if _hp is not None and hasattr(_hp, 'full_name'):
                        bind_player_context(_hier_lbl, _hp, self)
                except Exception:
                    pass
                bar = ctk.CTkProgressBar(fr, width=90, height=8)
                bar.pack(side="left", padx=6)
                try:
                    bar.set(row["influence"] / 100.0)
                except Exception:
                    pass
                ctk.CTkLabel(fr, text=f"{row['influence']}  {row['tier']}",
                             font=("Segoe UI", 10),
                             text_color=ct["TEXT_DIM"]).pack(side="left")
        except Exception:
            pass

        # Social groups
        try:
            for w in self.sg_scroll.winfo_children():
                w.destroy()
            cliques = form_cliques(team)
            if not cliques:
                ctk.CTkLabel(self.sg_scroll,
                             text="No settled groups yet -- a room of "
                                  "individuals.",
                             font=("Segoe UI", 11),
                             text_color=ct["TEXT_DIM"]).pack(anchor="w",
                                                             pady=4)
            for c in cliques:
                fr = ctk.CTkFrame(self.sg_scroll, fg_color=ct["PANEL"],
                                  corner_radius=8)
                fr.pack(fill="x", pady=4, padx=2)
                ctk.CTkLabel(fr, text=f"{c['name']}  (mood {c['mood']})",
                             font=("Segoe UI", 11, "bold")).pack(anchor="w",
                                                                 padx=8,
                                                                 pady=(6, 0))
                ctk.CTkLabel(fr, text=", ".join(c["members"]),
                             font=("Segoe UI", 10),
                             text_color=ct["TEXT_DIM"],
                             wraplength=400,
                             justify="left").pack(anchor="w", padx=8,
                                                  pady=(0, 6))
            fl = floaters(team)
            if fl:
                ctk.CTkLabel(
                    self.sg_scroll,
                    text="Floaters: " + ", ".join(f["name"] for f in fl[:8]),
                    font=("Segoe UI", 10, "italic"),
                    text_color=ct["TEXT_FAINT"], wraplength=400,
                    justify="left").pack(anchor="w", pady=4)
            # New arrivals still integrating
            for p in _roster(team):
                integ = integration_of(team, p)
                if integ < 100:
                    _arch = ""
                    try:
                        _rec = (ensure_dressing_room_fields(team)
                                ["arrivals"].get(_pid(p)) or {})
                        _arch = str(_rec.get("archetype", "") or "")
                    except Exception:
                        _arch = ""
                    _tag = {"blue_chip": " (top-10 pick)",
                            "veteran": " (veteran presence)"}.get(_arch, "")
                    ctk.CTkLabel(
                        self.sg_scroll,
                        text=f"{_name(p)}{_tag} settling in: "
                             f"{integ}% integrated",
                        font=("Segoe UI", 10, "italic"),
                        text_color=ct["BLUE"]).pack(anchor="w", pady=1)
        except Exception:
            pass

        # Pending boosts
        try:
            dr = ensure_dressing_room_fields(team)
            pg = dr.get("pregame")
            self.pregame_pending.configure(
                text=(f"Queued for period 1: {pg['tone']} talk "
                      f"({pg['outcome']}, {pg['boost']:+d} momentum)")
                if pg else "No pre-game talk queued.")
            im = dr.get("intermission")
            self.intermission_pending.configure(
                text=(f"Queued for period 3: {im['tone']} talk "
                      f"({im['outcome']}, {im['boost']:+d} momentum)")
                if im else "No intermission talk queued.")
        except Exception:
            pass

        # Room feed
        try:
            dr = ensure_dressing_room_fields(team)
            lines = dr.get("mood_log", [])[-10:]
            self.feed_label.configure(
                text="\n".join(f"- {ln}" for ln in reversed(lines))
                if lines else "Quiet in here. Give it time.")
        except Exception:
            pass

        # Captaincy-crisis banner
        try:
            dr = ensure_dressing_room_fields(team)
            if dr.get("captaincy_crisis"):
                detail = dr.get("captaincy_crisis_detail", {})
                cname = detail.get("captain_name", "The captain")
                chall = detail.get("challenger_names", [])
                self._crisis_title.configure(
                    text=f"Captaincy crisis: {cname} is losing the room. "
                         f"Challengers: {', '.join(chall) or 'none named'}. "
                         "No decision fixes this instantly -- choose the "
                         "politics you can live with.")
                vals = chall or [""]
                self._reassign_menu.configure(values=vals)
                self._reassign_var.set(vals[0])
                self.crisis_banner.pack(fill="x", pady=(0, 10),
                                        before=self._row1)
            else:
                self.crisis_banner.pack_forget()
        except Exception:
            pass

        # Coaching card
        try:
            coach = _room_head_coach(team)
            if coach is None:
                info = "No head coach. The carousel is your friend -- pick below."
            else:
                import reputation_system as _rs
                cname = getattr(coach, "name",
                                getattr(coach, "full_name", "Coach"))
                style = _rs.coach_style(coach).get("key", "balanced")
                axis = coach_demanding_axis(coach)
                ax_label = ("Demanding" if axis >= 0.7 else "Players' coach"
                            if axis <= 0.3 else "Balanced")
                trust = int(getattr(coach, "gm_trust", 70) or 70)
                weeks = int(getattr(coach, "shelf_weeks", 0) or 0)
                shelf = (f" -- message going stale ({weeks} wks)"
                         if axis > 0.65 and weeks > 30 else "")
                info = (f"{cname}\n{style.replace('_', ' ').title()} "
                        f"({ax_label})\nGM trust {trust}/100{shelf}")
            self._coach_info.configure(text=info)
            # EHM/FM24: right-click the coach name -> staff menu.
            try:
                from player_context_menu import bind_staff_context
                if coach is not None:
                    bind_staff_context(self._coach_info, coach, self)
            except Exception:
                pass
            self._coach_cands = coaching_candidates(team)
            # Interviews: rank the candidates and show the impression, not
            # the raw numbers (analytics is a puzzle). Stable per candidate
            # set so the notes don't flicker between refreshes.
            self._cand_display = {}
            try:
                import random as _rng_mod
                import zlib as _zlib
                _seed = _zlib.crc32("|".join(sorted(
                    str(c.get("name", "")) for c in self._coach_cands)
                    ).encode()) % (2 ** 31)
                ranked = interview_candidates(
                    team, self._coach_cands,
                    rng=_rng_mod.Random(_seed))
                self._coach_cands = [r["candidate"] for r in ranked]
                vals = []
                for r in ranked:
                    c = r["candidate"]
                    label = (f"{c['name']} ({c['archetype']}) -- "
                             f"{r['interview_note']}")
                    self._cand_display[label] = c
                    vals.append(label)
                vals = vals or ["No candidates"]
            except Exception:
                vals = [f"{c['name']} ({c['archetype']})"
                        for c in self._coach_cands] or ["No candidates"]
                self._cand_display = {
                    v: c for v, c in zip(vals, self._coach_cands)}
            self._cand_menu.configure(values=vals)
            self._cand_var.set(vals[0])
        except Exception:
            pass

        # Decisions: causal receipts, newest first
        try:
            dr = ensure_dressing_room_fields(team)
            receipts = dr.get("practice_receipts", [])[-6:]
            out = []
            for r in reversed(receipts):
                date = r.get("date", "")
                if r.get("kind") == "practice":
                    title = (f"{date} Practice: {r.get('focus', '')}/"
                             f"{r.get('intensity', '')}")
                    if r.get("bag_skate"):
                        title += " + bag skate"
                    title += f" -- {r.get('goal', '')}"
                else:
                    title = f"{date} {r.get('title', 'Decision')}"
                met = r.get("goal_met")
                tail = (" [goal met]" if met else
                        " [goal missed]" if met is False else "")
                gained = ", ".join(f"{n} ({d:+})"
                                   for n, d in (r.get("gained") or [])[:3])
                paid = ", ".join(f"{n} ({d:+})"
                                 for n, d in (r.get("paid") or [])[:3])
                detail = f"  approved by {r.get('approved_by', '?')}"
                if gained:
                    detail += f"; gained: {gained}"
                if paid:
                    detail += f"; paid: {paid}"
                rels = r.get("relationships") or []
                if rels:
                    detail += f"; {rels[0]}"
                out.append(title + tail + "\n" + detail)
            self.decisions_label.configure(
                text="\n\n".join(out) if out else "No decisions logged yet.")
        except Exception:
            pass

        # Repair row: surface a deposed captain holding a grudge.
        try:
            grudged = [p for p in _roster(team)
                       if float(getattr(p, "_gm_grudge", 0.0) or 0.0) > 0]
            if grudged:
                g = grudged[0]
                self._repair_label.configure(
                    text=f"{_name(g)} is barely speaking to management "
                         f"since losing the C.")
                if not self._repair_row.winfo_ismapped():
                    self._repair_row.pack(fill="x", pady=(0, 6))
            else:
                if self._repair_row.winfo_ismapped():
                    self._repair_row.pack_forget()
        except Exception:
            pass


# --------------------------------------------------------------------------
# Room politics (Wave 2 roadmap): weekly practice planner, captaincy
# crises, coaching carousel.
#
# Guiding law: short-term gains create long-term political cost. Every
# practice or authority decision writes a causal receipt -- who approved
# it, who gained, who paid, which relationship shifted, and whether the
# on-ice goal was achieved. The formula stays hidden; the hockey reason
# stays visible.
#
# Even playing field: AI clubs run the same functions through
# auto_weekly_practice / auto_resolve_crisis / ai_room_politics_tick.
# --------------------------------------------------------------------------

PRACTICE_FOCI = {
    "special_teams": {
        "label": "Special Teams",
        "hint": "PP/PK sharpness -- the units learn the system faster",
        "goal": "sharpen the special-teams units",
    },
    "conditioning": {
        "label": "Conditioning",
        "hint": "Skate the fatigue out -- fitness up, legs back",
        "goal": "bring team fatigue down",
    },
    "systems": {
        "label": "Systems",
        "hint": "Tactical familiarity -- the room learns the system",
        "goal": "raise tactics familiarity",
    },
    "skills": {
        "label": "Skills",
        "hint": "Individual development push for the young core",
        "goal": "push individual development",
    },
    "recovery": {
        "label": "Recovery",
        "hint": "Rest and reset -- legs and mood recover together",
        "goal": "rest legs and reset the mood",
    },
}

PRACTICE_INTENSITIES = {
    "light": {"label": "Light", "load": 0.5, "effect": 0.6},
    "moderate": {"label": "Moderate", "load": 1.0, "effect": 1.0},
    "hard": {"label": "Hard", "load": 1.6, "effect": 1.35},
    "brutal": {"label": "Brutal", "load": 2.3, "effect": 1.6},
}

# Practice focus -> assistant specialties that matter for THIS session.
_FOCUS_SPECIALTY = {
    "special_teams": ("offense", "defense"),
    "conditioning": ("general",),
    "systems": ("defense", "offense"),
    "skills": ("offense", "defense", "goalie"),
    "recovery": ("general",),
}

# coach_style() key -> demanding axis. 1.0 = drill sergeant, 0.0 = players' coach.
_DEMANDING_BY_STYLE = {
    "drill_sergeant": 1.0,
    "motivator": 0.7,
    "tactician": 0.5,
    "balanced": 0.5,
    "developer": 0.3,
    "players_coach": 0.0,
}


def coach_demanding_axis(coach: Any) -> float:
    """Where the coach sits on the demanding <-> players'-coach axis."""
    try:
        import reputation_system as _rs
        key = _rs.coach_style(coach).get("key", "balanced")
    except Exception:
        key = "balanced"
    return _DEMANDING_BY_STYLE.get(key, 0.5)


def _room_head_coach(team: Any) -> Any:
    try:
        import reputation_system as _rs
        coach = _rs._head_coach_of(team)
        if coach is not None:
            return coach
    except Exception:
        pass
    return getattr(team, "head_coach", None)


#: Points of team fatigue for each point of condition his men are missing.
#: A normal week in the season (condition near 96) reads about 10.
FATIGUE_PER_CONDITION = 2.5


def _tiring(team: Any) -> List[Any]:
    """The healthy skaters: the men practice tires and rests."""
    out = []
    for p in _roster(team):
        pos = getattr(getattr(p, "primary_position", None), "value", "")
        if pos != "G" and not getattr(p, "is_injured", False):
            out.append(p)
    return out


def team_fatigue(team: Any) -> float:
    """How tired the room is, 0 to 100, read off the men's own condition.

    Practice used to keep a number of its own: the room could be "83 tired"
    with every man fresh, and a brutal week cost nothing on the ice."""
    from condition_system import get_condition
    men = _tiring(team)
    if not men:
        return 0.0
    level = sum(get_condition(p) for p in men) / len(men)
    return max(0.0, min(100.0, (100.0 - level) * FATIGUE_PER_CONDITION))


def _set_team_fatigue(team: Any, value: float) -> None:
    """Tire or rest every healthy skater by the same step."""
    from condition_system import _set_condition, get_condition
    step = (team_fatigue(team) - float(value)) / FATIGUE_PER_CONDITION
    for p in _tiring(team):
        _set_condition(p, get_condition(p) + step)


def assistant_session_match(team: Any, focus: str) -> List[Dict[str, Any]]:
    """Assistants whose strengths matter for THIS session, not just by title.

    Returns [{name, specialty, prowess, matched}]. Matched specialties add
    effectiveness; a mismatched room still gets a whisper of general help.
    """
    out: List[Dict[str, Any]] = []
    try:
        import assistant_coaches as _ac
        wanted = _FOCUS_SPECIALTY.get(focus, ())
        for stf in _ac._assistants_of(team):
            spec = _ac.assistant_specialty(stf)
            try:
                prow = float(_ac.assistant_prowess(stf))
            except Exception:
                prow = 65.0
            out.append({
                "name": getattr(stf, "name",
                                getattr(stf, "full_name", "Assistant")),
                "specialty": spec,
                "prowess": round(prow, 1),
                "matched": spec in wanted,
            })
    except Exception:
        pass
    return out


def set_practice_plan(team, focus, intensity, bag_skate=False):
    """The club's standing weekly plan. ValueError for one that is not
    on the menu."""
    if focus not in PRACTICE_FOCI or intensity not in PRACTICE_INTENSITIES:
        raise ValueError("There is no such practice.")
    room = getattr(team, "dressing_room", None)
    if not isinstance(room, dict):
        room = team.dressing_room = {}
    room["practice_plan"] = {**(room.get("practice_plan") or {}),
                             "focus": focus, "intensity": intensity,
                             "bag_skate": bool(bag_skate)}


def practice_effectiveness(team: Any, coach: Any, focus: str,
                           intensity: str) -> Dict[str, Any]:
    """How well the week's practice lands -- and why.

    Coach style changes effectiveness AND emotional cost: demanding coaches
    drill conditioning/systems better and teach/restore worse; players'
    coaches are the mirror. Tired rooms learn less.
    """
    spec = PRACTICE_INTENSITIES.get(intensity, PRACTICE_INTENSITIES["moderate"])
    demanding = coach_demanding_axis(coach) if coach is not None else 0.5
    if focus in ("conditioning", "systems"):
        style_mult = 0.85 + 0.30 * demanding
    elif focus in ("recovery", "skills"):
        style_mult = 1.15 - 0.30 * demanding
    else:  # special_teams: preparation matters more than personality
        style_mult = 0.95 + 0.10 * demanding
    matched = assistant_session_match(team, focus)
    asst_bonus = sum(m["prowess"] / 100.0 * 0.15 for m in matched
                     if m["matched"])
    fatigue_drag = team_fatigue(team) / 100.0 * 0.30
    eff = spec["effect"] * style_mult * (1.0 + asst_bonus) * (1.0 - fatigue_drag)
    return {
        "effectiveness": round(max(0.2, eff), 3),
        "demanding": round(demanding, 2),
        "style_mult": round(style_mult, 3),
        "assistant_bonus": round(asst_bonus, 3),
        "fatigue_drag": round(fatigue_drag, 3),
        "load": spec["load"],
        "assistants": matched,
    }


def _practice_receipt(team: Any, **fields: Any) -> Dict[str, Any]:
    """A causal receipt: who approved it, who gained, who paid, which
    relationship shifted, and whether the on-ice goal was achieved."""
    dr = ensure_dressing_room_fields(team)
    receipts = dr.setdefault("practice_receipts", [])
    rec = {"goal_met": None}
    rec.update(fields)
    receipts.append(rec)
    # Continuity: old receipts are ARCHIVED, never deleted. The active
    # list keeps the recent 20 for the UI; everything older moves to
    # practice_history (append-only, survives seasons) so the practice
    # story is never reset.
    if len(receipts) > 20:
        history = dr.setdefault("practice_history", [])
        history.extend(receipts[:-20])
        del receipts[:-20]
        # Lane B RSS: practice_history has no reader; it grew
        # append-only forever (~40/team/season). Keep the recent
        # story, bound the archive.
        if len(history) > 60:
            del history[:-60]
    return rec


def resolve_practice_receipts(team: Any) -> None:
    """Score last week's stated goal against what actually happened."""
    dr = ensure_dressing_room_fields(team)
    for rec in dr.get("practice_receipts", []):
        if rec.get("goal_met") is not None:
            continue
        kind = rec.get("kind", "practice")
        target = rec.get("target")
        try:
            if kind == "practice" and isinstance(target, dict):
                tkind = target.get("type")
                if tkind == "familiarity":
                    import tactics as _tx
                    cur = float(getattr(team, "tactics_familiarity", 85.0))
                    rec["goal_met"] = cur >= float(target.get("value", 0)) - 0.5
                    rec["actual"] = round(cur, 1)
                elif tkind == "fatigue":
                    cur = team_fatigue(team)
                    rec["goal_met"] = cur <= float(target.get("value", 100)) + 2.0
                    rec["actual"] = round(cur, 1)
                elif tkind == "immediate":
                    rec["goal_met"] = True
                    rec["actual"] = target.get("note", "done")
        except Exception:
            continue


def _week_key(date_str: str) -> str:
    """ISO year-week for a date string ("2026-W40"), or "" when unparseable.

    Used to make the weekly practice scheduler idempotent: one execution
    per team per week, no matter how many paths (button, Sunday tick) try
    to run it.
    """
    try:
        from datetime import date as _date
        d = _date.fromisoformat(str(date_str)[:10])
        y, w, _ = d.isocalendar()
        return f"{y}-W{w:02d}"
    except Exception:
        return ""


def _practice_already_ran(team: Any, date_str: str) -> bool:
    wk = _week_key(date_str)
    if not wk:
        return False
    try:
        return ensure_dressing_room_fields(team).get(
            "practice_last_run_week") == wk
    except Exception:
        return False


def _stamp_practice_run(team: Any, date_str: str) -> None:
    wk = _week_key(date_str)
    if not wk:
        return
    try:
        ensure_dressing_room_fields(team)["practice_last_run_week"] = wk
    except Exception:
        pass


def _engagement_key(player: Any) -> str:
    try:
        import reputation_system as _rs
        return str(_rs.engagement_style(player).get("key", "steady_professional"))
    except Exception:
        return "steady_professional"


def run_weekly_practice(team: Any, focus: str = "systems",
                        intensity: str = "moderate", bag_skate: bool = False,
                        approved_by: str = "Head coach",
                        date_str: str = "") -> Dict[str, Any]:
    """Execute one week of practice: on-ice gains, room costs, causal receipt.

    Short-term gains create long-term political cost: bag skates can stop a
    slide now, but each one is logged and repeated punishment erodes trust
    (coach.gm_trust) and recovery (team fatigue climbs).
    """
    roster = _roster(team)
    if not roster:
        return {}
    if focus not in PRACTICE_FOCI:
        focus = "systems"
    if intensity not in PRACTICE_INTENSITIES:
        intensity = "moderate"

    # Idempotency stamp: one execution per team per week. Explicit runs
    # (the Practice tab button) always execute and move the stamp; the
    # automatic weekly ticks skip a week that already ran.
    _stamp_practice_run(team, date_str)

    # Score last week's goal before writing this week's receipt.
    resolve_practice_receipts(team)

    coach = _room_head_coach(team)
    calc = practice_effectiveness(team, coach, focus, intensity)
    eff = calc["effectiveness"]
    demanding = calc["demanding"]
    load = calc["load"]
    coach_name = getattr(coach, "name", getattr(coach, "full_name", "Coach")) \
        if coach is not None else "No head coach"
    style_key = None
    try:
        import reputation_system as _rs
        style_key = _rs.coach_style(coach).get("key", "balanced") \
            if coach is not None else "balanced"
    except Exception:
        style_key = "balanced"

    gained: List[List[Any]] = []  # [name, delta]
    paid: List[List[Any]] = []
    relationships: List[str] = []
    lines: List[str] = []

    def _delta(player: Any, d: float, why: str = "") -> None:
        before = _clamp(getattr(player, "morale", 70))
        _bump(player, d)
        after = _clamp(getattr(player, "morale", 70))
        real = round(after - before, 1)
        if real > 0:
            gained.append([_name(player), real])
        elif real < 0:
            paid.append([_name(player), real])

    # -- on-ice effects -------------------------------------------------
    fam0 = float(getattr(team, "tactics_familiarity", 85.0))
    target: Dict[str, Any] = {"type": "immediate", "note": "week completed"}
    if focus in ("systems", "special_teams"):
        try:
            import tactics as _tx
            _tx.tick_tactics_familiarity(team, amount=2.0 * eff)
        except Exception:
            team.tactics_familiarity = min(
                95.0, fam0 + 2.0 * eff)
        fam1 = float(getattr(team, "tactics_familiarity", 85.0))
        lines.append(f"Systems work: familiarity {fam0:.0f} -> {fam1:.0f}.")
        target = {"type": "familiarity",
                  "value": round(min(95.0, fam0 + 2.0 * eff), 1)}
    elif focus == "conditioning":
        fat0 = team_fatigue(team)
        _set_team_fatigue(team, fat0 - 12.0 * eff)
        lines.append(f"Conditioning: team fatigue {fat0:.0f} -> "
                     f"{team_fatigue(team):.0f}.")
        target = {"type": "fatigue",
                  "value": round(max(0.0, fat0 - 12.0 * eff), 1)}
    elif focus == "skills":
        young = sorted([p for p in roster
                        if getattr(p, "age", 30) <= 26],
                       key=lambda p: getattr(p, "age", 30))[:3]
        bumped = 0
        for p in young:
            attr = "shooting" if getattr(p, "position", "") != "G" else "reflexes"
            try:
                # Item 9: authority gate (ceiling + texture budget).
                import development_authority as _da
                if _da.grant(p, attr, 0.4 * eff, "weekly_skills"):
                    bumped += 1
                _delta(p, 1, "invested")
            except Exception:
                continue
        lines.append(f"Skills: {bumped} young players pushed.")
        target = {"type": "immediate",
                  "note": f"{bumped} development bumps applied"}
    elif focus == "recovery":
        fat0 = team_fatigue(team)
        _set_team_fatigue(team, fat0 - 20.0)
        for p in roster:
            _delta(p, 2 * eff, "rest")
        lines.append(f"Recovery week: fatigue {fat0:.0f} -> "
                     f"{team_fatigue(team):.0f}, room breathes.")
        target = {"type": "fatigue",
                  "value": round(max(0.0, fat0 - 20.0), 1)}

    # -- emotional cost: intensity x demanding, filtered by engagement ----
    harshness = load * (0.5 + demanding)
    for p in roster:
        ek = _engagement_key(p)
        d = 0.0
        if ek == "thrives_on_structure":
            d += 1.0 if harshness > 1.2 else 0.0
        elif ek in ("veteran_autonomy", "needs_freedom"):
            d -= round(harshness, 1)
        elif ek == "fragile_confidence":
            d -= 2.0 if (bag_skate or harshness > 1.5) else 0.5
        elif ek == "needs_guidance":
            d += 1.0 if demanding > 0.6 else -0.5
        # steady_professional: nothing. Pros bring it regardless.
        if d:
            _delta(p, d, "practice load")

    # -- bag skate: stop the slide now, pay later ------------------------
    dr = ensure_dressing_room_fields(team)
    if bag_skate:
        # Rolling count: punishment compounds when it becomes a pattern.
        recent = (dr.get("bag_skate_dates", []) or [])[-4:]
        n_recent = len(recent)
        dr["practice_edge"] = 0.02  # one-game compete response, sim-consumed
        trust_cost = 3 + 2 * n_recent
        if coach is not None:
            try:
                coach.gm_trust = max(
                    0, float(getattr(coach, "gm_trust", 70) or 70) - trust_cost)
            except Exception:
                pass
        _set_team_fatigue(team, team_fatigue(team) + 8 + 4 * n_recent)
        for p in roster:
            ek = _engagement_key(p)
            if ek in ("veteran_autonomy", "needs_freedom", "fragile_confidence"):
                _delta(p, -2, "bag skate")
            elif ek == "thrives_on_structure":
                _delta(p, 1, "accountability")
        if date_str:
            dr.setdefault("bag_skate_dates", []).append(date_str)
        relationships.append(
            f"Bag skate #{n_recent + 1} in recent memory -- trust -{trust_cost}.")
        lines.append(f"Bag skate: one-game compete edge banked "
                     f"(+2%). Trust cost {trust_cost}.")
    else:
        # Hard weeks without punishment still tire legs.
        _set_team_fatigue(team, team_fatigue(team) + load * 6 - 4)

    # -- demanding-coach shelf life --------------------------------------
    if coach is not None and demanding > 0.65:
        try:
            coach.shelf_weeks = int(getattr(coach, "shelf_weeks", 0) or 0) + 1
            if coach.shelf_weeks > 30:
                for p in roster:
                    _delta(p, -1, "stale message")
                coach.gm_trust = max(
                    0, float(getattr(coach, "gm_trust", 70) or 70) - 1)
                relationships.append("The message is getting stale "
                                     f"({coach.shelf_weeks} weeks).")
        except Exception:
            pass

    goal_label = PRACTICE_FOCI[focus]["goal"]
    rec = _practice_receipt(
        team,
        kind="practice", date=date_str, focus=focus, intensity=intensity,
        bag_skate=bool(bag_skate), approved_by=approved_by,
        coach=coach_name, coach_style=style_key,
        effectiveness=round(eff, 3),
        gained=sorted(gained, key=lambda x: -x[1])[:4],
        paid=sorted(paid, key=lambda x: x[1])[:4],
        relationships=relationships,
        goal=f"{PRACTICE_FOCI[focus]['label']}: {goal_label}",
        target=target, goal_met=None,
        assistants=[f"{m['name']} ({m['specialty']}, {m['prowess']})"
                    for m in calc["assistants"] if m["matched"]],
    )
    dr["practice_plan"] = {"focus": focus, "intensity": intensity,
                           "bag_skate": bool(bag_skate)}
    for ln in lines:
        _log(team, ln)
    _log(team, f"Practice: {PRACTICE_FOCI[focus]['label']} / "
               f"{PRACTICE_INTENSITIES[intensity]['label']} "
               f"({approved_by}).")
    rec["lines"] = lines
    return rec


def auto_weekly_practice(team: Any, date_str: str = "",
                         league: Any = None) -> Dict[str, Any]:
    """AI weekly planning: the same practice function, the choice automated.

    Heuristic, not optimal: losing rooms skate, tired rooms rest, lost rooms
    drill the system. The automation is the only difference.
    """
    roster = _roster(team)
    if not roster:
        return {}
    mood = room_mood(team)
    form = _team_form(team, league)
    fatigue = team_fatigue(team)
    dr = ensure_dressing_room_fields(team)
    recent_bags = len((dr.get("bag_skate_dates", []) or [])[-4:])
    fam = float(getattr(team, "tactics_familiarity", 85.0))

    focus, intensity, bag = "systems", "moderate", False
    if mood < 40 or fatigue >= 45:   # condition 82: legs cost goals below it
        focus, intensity = "recovery", "light"
    elif form.get("losing_streak", 0) >= 3 and recent_bags < 2 and fatigue < 45:
        focus, intensity, bag = "conditioning", "hard", True
    elif form.get("losing_streak", 0) >= 2:
        focus, intensity = "conditioning", "moderate"
    elif fam < 80:
        focus, intensity = "systems", "moderate"
    else:
        # Rotate the developmental focus so every area gets work.
        week = 0
        try:
            week = int(str(date_str).replace("-", "") or 0) % 3
        except Exception:
            pass
        focus = ["skills", "special_teams", "systems"][week]
    return run_weekly_practice(team, focus=focus, intensity=intensity,
                               bag_skate=bag, approved_by="AI head coach",
                               date_str=date_str)


def _team_form(team: Any, league: Any = None) -> Dict[str, Any]:
    """Win pct + losing streak from the standings, defensively."""
    form = {"win_pct": 0.5, "losing_streak": 0}
    try:
        st = (getattr(league, "standings", None) or {}).get(
            getattr(team, "team_name", ""), {})
        w = st.get("W", st.get("Wins", 0)) or 0
        l = st.get("L", st.get("Losses", 0)) or 0
        otl = st.get("OTL", 0) or 0
        form["win_pct"] = w / max(1, w + l + otl)
        # The standings rows hold no streak: read the club's results.
        for res in reversed(getattr(team, "recent_results", None) or []):
            if str(res).upper().startswith("W"):
                break
            form["losing_streak"] += 1
    except Exception:
        pass
    return form


# --------------------------------------------------------------------------
# Captaincy crises
# --------------------------------------------------------------------------

def detect_captaincy_crisis(team: Any,
                            league: Any = None) -> Optional[Dict[str, Any]]:
    """A crisis triggers only when leaders, room response and performance
    agree: the captain is losing the leaders, the room is sour, and the
    standings back the grumbling."""
    roster = _roster(team)
    cap = captain_of(team)
    if cap is None or not roster:
        return None
    # Cooldown: a captain whose crisis was resolved cannot re-arm
    # for 45 days (resolution is one-shot, not a morale farm).
    try:
        _stamp = ensure_dressing_room_fields(team).get(
            "captaincy_crisis_resolved") or {}
        if str(_stamp.get("captain_id")) == str(_pid(cap)):
            from datetime import date as _date
            _when = _date.fromisoformat(str(_stamp.get("date")))
            import reputation_system as _rs
            if (_rs._now() - _when).days < 45:
                return None
    except Exception:
        pass
    cap_inf = influence_of(cap)
    leaders = [p for p in roster
               if p is not cap and influence_of(p) >= 70]
    # The leaders agree when someone has overtaken the captain's pull --
    # the C still on his chest, the room already following someone else.
    overtaken = any(influence_of(p) >= cap_inf for p in leaders)
    leaders_agree = False
    try:
        import reputation_system as _rs
        coach = _room_head_coach(team)
        resp = _rs.player_coach_response(
            cap, coach).get("label", "") if coach else ""
        leaders_agree = overtaken or resp in ("Tuning out", "Quit on coach")
    except Exception:
        leaders_agree = overtaken
    room_agrees = room_mood(team) < 45
    form = _team_form(team, league)
    perf_agrees = (form.get("losing_streak", 0) >= 3
                   or form.get("win_pct", 0.5) < 0.40)
    if leaders_agree and room_agrees and perf_agrees:
        severity = 1
        if sum(1 for p in leaders if influence_of(p) >= cap_inf) >= 2:
            severity += 1
        if form.get("losing_streak", 0) >= 5:
            severity += 1
        return {
            "captain": cap,
            "captain_name": _name(cap),
            "challengers": leaders[:3],
            "challenger_names": [_name(p) for p in leaders[:3]],
            "severity": min(3, severity),
        }
    return None


def _crisis_receipt(team: Any, title: str, choice: str, gained: list,
                    paid: list, relationships: list, date_str: str) -> None:
    _practice_receipt(
        team, kind="authority", date=date_str, title=title, choice=choice,
        approved_by="GM", coach="", coach_style="", effectiveness=None,
        gained=gained, paid=paid, relationships=relationships,
        goal="settle the captaincy", target={"type": "immediate",
                                             "note": "decision logged"},
        goal_met=True)


def resolve_captaincy_crisis(team: Any, choice: str,
                            new_captain: Any = None,
                            date_str: str = "") -> List[str]:
    """Resolve a captaincy crisis. No path instantly fixes morale -- every
    option moves hierarchy, relationships, and legitimacy, not just a number.

    choice: keep | challenge | strip | reassign
    """
    import random
    roster = _roster(team)
    cap = captain_of(team)
    lines: List[str] = []
    if cap is None or not roster:
        return lines
    cname = _name(cap)
    gained: List[List[Any]] = []
    paid: List[List[Any]] = []
    relationships: List[str] = []

    def _d(player: Any, d: float) -> None:
        before = _clamp(getattr(player, "morale", 70))
        _bump(player, d)
        after = _clamp(getattr(player, "morale", 70))
        (gained if after > before else paid).append([_name(player),
                                                    round(after - before, 1)])

    if choice == "keep":
        for p in roster:
            _d(p, 1)
        _d(cap, -2)
        relationships.append(f"{cname} keeps the C -- on notice, not exonerated.")
        lines.append(f"The C stays with {cname}. The room steadies, barely.")
    elif choice == "challenge":
        # Private meeting: he responds, or he resents it.
        if random.random() < 0.55:
            try:
                cap.leadership = _clamp(
                    float(getattr(cap, "leadership", 60) or 60) + 3)
            except Exception:
                pass
            _d(cap, 2)
            for p in roster:
                if p is not cap:
                    _d(p, 1)
            relationships.append(f"{cname} took the challenge -- "
                                 "leadership +3, GM relationship steadier.")
            lines.append(f"Behind closed doors, {cname} took it like a pro.")
        else:
            _d(cap, -6)
            for p in roster:
                if p is not cap:
                    _d(p, -1)
            relationships.append(f"{cname} resented the meeting -- "
                                 "trade-request risk up.")
            try:
                cap.trade_request_risk = min(
                    100, float(getattr(cap, "trade_request_risk", 0) or 0) + 15)
            except Exception:
                pass
            lines.append(f"{cname} didn't take the challenge well. Watch him.")
    elif choice in ("strip", "reassign"):
        successor = None
        if choice == "reassign":
            cands = [p for p in roster if p is not cap]
            if new_captain is not None and any(
                    _pid(p) == _pid(new_captain) for p in cands):
                successor = next(p for p in cands
                                 if _pid(p) == _pid(new_captain))
            else:
                successor = max(cands, key=lambda p: influence_of(p),
                                default=None)
        try:
            # Same rules as any other letter change: he loses the tenure
            # and the room gets the 30-day cooldown.
            cap.captaincy = ""
            cap.captain_tenure_years = 0
            if successor is not None:
                successor.alternate_tenure_years = 0
            if date_str:
                team._captaincy_last_change = str(date_str)[:10]
        except Exception:
            pass
        _d(cap, -8)
        cap_clique = clique_of(team, cap)
        for p in roster:
            if p is cap:
                continue
            if cap_clique is not None and _pid(p) in cap_clique["member_ids"]:
                _d(p, -3)  # loyalists grieve
            else:
                _d(p, 1)   # everyone else exhales
        relationships.append(f"{cname} stripped of the C -- his corner of "
                             "the room grieves, the rest exhales.")
        lines.append(f"The C is off {cname}'s chest.")
        if successor is not None:
            sname = _name(successor)
            legitimacy = 0.30 + influence_of(successor) / 200.0
            if getattr(successor, "captaincy", "") == "A":
                legitimacy += 0.15
            try:
                from league_history import years_with_club
                if years_with_club(successor) >= 3:
                    legitimacy += 0.10
            except Exception:
                pass
            legitimacy = min(1.0, legitimacy)
            try:
                successor.captaincy = "C"
            except Exception:
                pass
            if legitimacy >= 0.70:
                for p in roster:
                    _d(p, 2)
                relationships.append(
                    f"{sname} takes the C -- legitimacy "
                    f"{legitimacy:.0%}, the room buys it.")
                lines.append(f"{sname} gets the C, and the room buys it.")
            else:
                for p in roster:
                    if p is not successor:
                        _d(p, -2)
                _d(successor, -3)
                relationships.append(
                    f"{sname} takes the C -- legitimacy only "
                    f"{legitimacy:.0%}. The room doesn't buy it... yet.")
                lines.append(f"{sname} gets the C. The room isn't sold.")
    else:
        return lines

    # One-shot: clear the flag/detail and stamp the resolution so
    # neither the UI nor the weekly tick can re-fire the same crisis
    # (repeatable keep/challenge was a morale/leadership farm).
    try:
        _dr = ensure_dressing_room_fields(team)
        _dr["captaincy_crisis"] = False
        _dr["captaincy_crisis_detail"] = {}
        _stamp_date = date_str
        if not _stamp_date:
            import reputation_system as _rs
            _stamp_date = _rs._now().isoformat()
        _dr["captaincy_crisis_resolved"] = {
            "captain_id": _pid(cap), "date": _stamp_date,
            "choice": choice}
    except Exception:
        pass
    _crisis_receipt(team, f"Captaincy crisis: {cname}", choice,
                    sorted(gained, key=lambda x: -x[1])[:4],
                    sorted(paid, key=lambda x: x[1])[:4],
                    relationships, date_str)
    for ln in lines:
        _log(team, ln)
    return lines


def auto_resolve_crisis(team: Any, crisis: Dict[str, Any],
                        date_str: str = "") -> List[str]:
    """AI crisis management: challenge a salvageable captain, otherwise hand
    the C to the strongest challenger. Same resolutions, automated choice."""
    cap = crisis.get("captain")
    challengers = crisis.get("challengers") or []
    cap_inf = influence_of(cap)
    overtaken = any(influence_of(p) >= cap_inf for p in challengers)
    if not overtaken:
        choice, new_c = "challenge", None
    elif challengers:
        choice, new_c = "reassign", challengers[0]
    else:
        choice, new_c = "keep", None
    return resolve_captaincy_crisis(team, choice, new_captain=new_c,
                                   date_str=date_str)


# --------------------------------------------------------------------------
# Coaching carousel
# --------------------------------------------------------------------------

# Fired/available coaches waiting for their next chair. Entries:
# {coach, name, style, hot_seat, bonds, grudges, past_clubs, reason, date}
COACH_CAROUSEL: List[Dict[str, Any]] = []


def remember_coach(coach: Any, team: Any = None, reason: str = "fired",
                   date_str: str = "") -> Dict[str, Any]:
    """A coach leaves a chair carrying hot-seat reputation, tactical
    identity, prior player bonds and grudges."""
    try:
        import reputation_system as _rs
        style = _rs.coach_style(coach).get("key", "balanced")
    except Exception:
        style = "balanced"
    bonds, grudges = [], []
    if team is not None:
        try:
            import reputation_system as _rs
            cid = getattr(coach, "id", None)
            for p in _roster(team):
                cbs = getattr(p, "coach_bonds", None) or {}
                if cid is not None and cid in cbs:
                    bonds.append(_name(p))
                    continue
                try:
                    if _rs.player_coach_response(
                            p, coach).get("label") == "Quit on coach":
                        grudges.append(_name(p))
                except Exception:
                    continue
        except Exception:
            pass
    hot_seat = 70 if reason == "fired" else 40
    past = list(getattr(coach, "past_clubs", None) or [])
    tname = getattr(team, "team_name", "") if team is not None else ""
    if tname and tname not in past:
        past.append(tname)
    entry = {
        "coach": coach,
        "name": getattr(coach, "name",
                        getattr(coach, "full_name", "Coach")),
        "style": style,
        "hot_seat": hot_seat,
        "bonds": bonds,
        "grudges": grudges,
        "past_clubs": past,
        "club": tname,
        "reason": reason,
        "date": date_str,
    }
    cid = getattr(coach, "id", id(coach))
    COACH_CAROUSEL[:] = [e for e in COACH_CAROUSEL
                         if getattr(e.get("coach"), "id", id(e.get("coach")))
                         != cid]
    COACH_CAROUSEL.append(entry)
    try:
        coach.past_clubs = past
    except Exception:
        pass
    return entry


def _staff_id(stf: Any) -> Any:
    return getattr(stf, "id", id(stf))


def _is_head_coach_role(stf: Any) -> bool:
    return "Head Coach" in str(
        getattr(getattr(stf, "role", None), "value", ""))


def _set_head_coach_role(stf: Any) -> None:
    """Give a staff member the Head Coach role, preserving the role
    object's shape (StaffRole enum in prod, SimpleNamespace in tests)."""
    role = getattr(stf, "role", None)
    try:
        stf.role = type(role).HEAD_COACH
    except Exception:
        try:
            from types import SimpleNamespace as _SN
            stf.role = _SN(value="Head Coach")
        except Exception:
            pass


def _remove_staff_member(team: Any, coach: Any) -> None:
    try:
        cid = _staff_id(coach)
        staff = getattr(team, "staff", None)
        if isinstance(staff, list):
            staff[:] = [s for s in staff if _staff_id(s) != cid]
    except Exception:
        pass


def fire_coach(team: Any, reason: str = "fired",
               date_str: str = "", league: Any = None) -> Optional[Dict[str, Any]]:
    """Fire the head coach: he joins the carousel, the room reacts.

    Addition by subtraction for the quit-on-coach crowd; grief for the
    bonded; uncertainty for everyone else.

    league (optional): when provided, the firing is recorded in the
    league's rivalries -- the coach blames the GM, and the grudge
    follows the coach to his next job. Additive: rivalries only.
    """
    coach = _room_head_coach(team)
    if coach is None:
        return None
    if league is not None:
        try:
            from reputation_system import record_firing as _rf
            _rivs = getattr(league, "rivalries", None)
            if isinstance(_rivs, list):
                _rf(_rivs, coach, team)
        except Exception:
            pass
    import fan_sentiment
    fan_sentiment.nudge_for_coaching_change(
        team, was_fired=True, current_date=date_str or None, coach=coach)
    entry = remember_coach(coach, team, reason=reason, date_str=date_str)
    cname = entry["name"]
    roster = _roster(team)
    gained, paid, rels, lines = [], [], [], []
    bonded = set(entry["bonds"])
    grudges = set(entry["grudges"])
    for p in roster:
        nm = _name(p)
        if nm in bonded:
            _bump(p, -4)
            paid.append([nm, -4])
        elif nm in grudges:
            _bump(p, 3)
            gained.append([nm, 3])
        else:
            _bump(p, -1)
    rels.append(f"{cname} fired ({reason}). {len(bonded)} bonded players "
                f"grieve, {len(grudges)} exhale.")
    lines.append(f"{cname} is out. The room absorbs the shock.")
    try:
        team.head_coach = None
    except Exception:
        pass
    # The chair is empty everywhere: staff list included, or
    # _room_head_coach() would keep finding him via team.staff.
    _remove_staff_member(team, coach)
    _practice_receipt(
        team, kind="authority", date=date_str,
        title=f"Head coach fired: {cname}", choice=reason,
        approved_by="GM", coach=cname,
        coach_style=entry["style"], effectiveness=None,
        gained=gained, paid=paid, relationships=rels,
        goal="change the voice behind the bench",
        target={"type": "immediate", "note": "coach dismissed"},
        goal_met=True)
    for ln in lines:
        _log(team, ln)
    # Staff pool (Muck 2026-10-02): the fired coach returns to the free
    # agent pool so he can be hired elsewhere. Never raises.
    try:
        if league is not None and coach is not None:
            _pool = getattr(league, "free_agent_staff", None)
            if isinstance(_pool, list):
                # Avoid duplicates; reset team-specific state.
                _cid = getattr(coach, "id", None)
                if not any(getattr(s, "id", None) == _cid for s in _pool):
                    try:
                        coach.current_club = ""
                        coach.years_with_team = 0
                    except Exception:
                        pass
                    _pool.append(coach)
    except Exception:
        pass
    return entry


def coaching_candidates(team: Any) -> List[Dict[str, Any]]:
    """The carousel plus coordinators who earned interviews.

    Archetypes: the decorated retread (multiple past clubs, hot seat),
    the system specialist (tactician identity), fresh blood (young,
    motivating coordinator).
    """
    cands: List[Dict[str, Any]] = []
    for e in COACH_CAROUSEL:
        past = e.get("past_clubs", [])
        if len(past) >= 2:
            arch = "retread"
        elif e.get("style") == "tactician":
            arch = "specialist"
        else:
            arch = "retread"
        cands.append({
            "coach": e["coach"], "name": e["name"], "source": "carousel",
            "archetype": arch, "style": e["style"],
            "hot_seat": e["hot_seat"],
            "note": (f"{len(past)} past clubs; hot seat {e['hot_seat']}. "
                     f"Bonds: {', '.join(e['bonds'][:3]) or 'none'}."),
        })
    # Coordinators earn interviews: high-prowess assistants.
    try:
        import assistant_coaches as _ac
        for stf in _ac._assistants_of(team):
            try:
                prow = float(_ac.assistant_prowess(stf))
            except Exception:
                prow = 60.0
            if prow < 70:
                continue
            age = int(getattr(stf, "age", 45) or 45)
            try:
                motiv = float(getattr(stf, "motivating", 60) or 60)
            except Exception:
                motiv = 60.0
            arch = "fresh blood" if (age < 40 and motiv >= 70) else "specialist"
            cands.append({
                "coach": stf,
                "name": getattr(stf, "name",
                                getattr(stf, "full_name", "Coordinator")),
                "source": "promotion", "archetype": arch,
                "style": "developer" if arch == "fresh blood" else "tactician",
                "hot_seat": 10,
                "note": f"In-house coordinator, prowess {prow:.0f}.",
            })
    except Exception:
        pass
    return cands


def hire_coach(team: Any, candidate: Dict[str, Any],
               date_str: str = "", league: Any = None) -> List[str]:
    """A hire changes practice, fit, staff roles and expectations together.

    Prior bonds/grudges with the current roster carry through the door with
    him -- the carousel has a memory.
    """
    coach = candidate.get("coach")
    lines: List[str] = []
    if coach is None:
        return lines
    cname = candidate.get("name", getattr(
        coach, "name", getattr(coach, "full_name", "Coach")))
    roster = _roster(team)
    gained, paid, rels = [], [], []
    try:
        import reputation_system as _rs
        cid = getattr(coach, "id", None)
        for p in roster:
            nm = _name(p)
            cbs = getattr(p, "coach_bonds", None) or {}
            if cid is not None and cid in cbs:
                _bump(p, 4)
                gained.append([nm, 4])
                continue
            try:
                if _rs.player_coach_response(
                        p, coach).get("label") == "Quit on coach":
                    _bump(p, -5)
                    paid.append([nm, -5])
            except Exception:
                continue
    except Exception:
        pass
    # Capture the outgoing NHL head coach's ID BEFORE overwriting —
    # the staff-list cleanup below needs it to avoid dropping the AHL
    # head coach (Muck 2026-10-02 bug fix).
    try:
        _outgoing_hc_id = _staff_id(getattr(team, "head_coach", None))
    except Exception:
        _outgoing_hc_id = None
    try:
        team.head_coach = coach
        coach.shelf_weeks = 0
        # A new voice gets a clean ledger, unless he knows the GM.
        from second_career import starting_trust
        coach.gm_trust = starting_trust(coach, team)
        coach.hire_date = str(date_str)[:10]  # the leash starts now
    except Exception:
        pass
    # The hire lands in team.staff with the Head Coach role: promotions
    # get their role updated (no duplicate entry), outside hires are
    # appended, and the outgoing NHL head coach's stale listing vacates.
    # BUG FIX (Muck 2026-10-02): only the outgoing NHL head coach (by ID,
    # captured above) is dropped — never the AHL head coach or other staff.
    try:
        cid = _staff_id(coach)
        _old_hc_id = _outgoing_hc_id  # captured before the head_coach overwrite
        staff = getattr(team, "staff", None)
        if not isinstance(staff, list):
            staff = []
            team.staff = staff
        kept = []
        for stf in staff:
            if _staff_id(stf) == cid:
                _set_head_coach_role(stf)
                kept.append(stf)
            elif _old_hc_id is not None and _staff_id(stf) == _old_hc_id:
                continue  # stale NHL head-coach listing vacates the chair
            else:
                kept.append(stf)
        if all(_staff_id(s) != cid for s in kept):
            _set_head_coach_role(coach)
            kept.append(coach)
        staff[:] = kept
    except Exception:
        pass
    cid = getattr(coach, "id", id(coach))
    COACH_CAROUSEL[:] = [e for e in COACH_CAROUSEL
                         if getattr(e.get("coach"), "id", id(e.get("coach")))
                         != cid]
    # He is listed in the league's free-agent staff too; take him off it
    # or a second club can hire the same man.
    try:
        pool = getattr(league, "free_agent_staff", None)
        if isinstance(pool, list):
            pool[:] = [s for s in pool if getattr(s, "id", id(s)) != cid]
    except Exception:
        import logging
        logging.getLogger(__name__).exception(
            "could not take the hired coach off the free-agent list")
    arch = candidate.get("archetype", "")
    rels.append(f"{cname} hired ({arch or 'coach'}). "
                f"{len(gained)} reunions lift the room, "
                f"{len(paid)} old grudges walk back in.")
    lines.append(f"{cname} takes over behind the bench ({arch}).")
    try:
        style = _rs.coach_style(coach).get("key", "balanced")
    except Exception:
        style = "balanced"
    _practice_receipt(
        team, kind="authority", date=date_str,
        title=f"Head coach hired: {cname}", choice=arch,
        approved_by="GM", coach=cname, coach_style=style,
        effectiveness=None, gained=gained, paid=paid,
        relationships=rels,
        goal="new voice, new expectations",
        target={"type": "immediate", "note": "coach hired"},
        goal_met=True)
    for ln in lines:
        _log(team, ln)
    # Pre-season coach expectations meeting: a new voice behind the bench
    # means a new meeting. User club arms (new_coach re-arms even
    # mid-season); AI clubs resolve immediately, no UI. Guarded: never
    # breaks the hire.
    try:
        from coach_season_meeting import on_coach_hired
        on_coach_hired(team)
    except Exception:
        pass
    return lines


# --------------------------------------------------------------------------
# Weekly ticks -- user and AI run the same functions
# --------------------------------------------------------------------------

def user_room_politics_tick(team: Any, date_str: str = "",
                            league: Any = None) -> Dict[str, Any]:
    """Execute the user's stored weekly plan (set in the Practice tab; the
    plan persists until changed). Flags a captaincy crisis for the GM's
    decision instead of auto-resolving it.

    The practice run is idempotent per week: if the GM already hit
    "Set & Run This Week" this week, the Sunday repeat is skipped.
    """
    dr = ensure_dressing_room_fields(team)
    plan = dr.get("practice_plan") or {"focus": "systems",
                                       "intensity": "moderate",
                                       "bag_skate": False}
    out = {}
    if not _practice_already_ran(team, date_str):
        out = run_weekly_practice(
            team, focus=plan.get("focus", "systems"),
            intensity=plan.get("intensity", "moderate"),
            bag_skate=bool(plan.get("bag_skate", False)),
            approved_by="Head coach", date_str=date_str)
    crisis = detect_captaincy_crisis(team, league)
    dr["captaincy_crisis"] = crisis is not None
    if crisis is not None:
        dr["captaincy_crisis_detail"] = {
            "captain_name": crisis["captain_name"],
            "challenger_names": crisis["challenger_names"],
            "severity": crisis["severity"],
        }
        _log(team, f"Captaincy crisis: {crisis['captain_name']} is losing "
                    "the room. A decision is due.")
    # Coach's leash (user's chair): same evaluation math as the AI GMs, but
    # the human makes the call -- a hot-seat flag, never an auto-firing.
    # The result rides along in the tick's output so the weekly caller can
    # surface it to the GM once per hot-seat episode.
    try:
        _hot_seat = coach_hot_seat_check(team, date_str=date_str,
                                         league=league)
    except Exception:
        _hot_seat = None
    return {"practice": out, "crisis": crisis, "coach_hot_seat": _hot_seat}


# ---------------------------------------------------------------------------
# The coach's leash: monthly GM evaluation, reprieve negotiations, interviews
#
# The coach-GM trust ledger (coach.gm_trust, 70 on hire) was written by
# events -- bag skates, stale messages, media -- but never read by any
# decision, and no production path ever fired an AI coach. This section
# closes the loop:
#   1. Every AI GM reviews his coach monthly: results vs the same board
#      expectation the GM himself is judged against drift trust up or down.
#   2. A coach below the trust floor while underperforming faces the axe --
#      but first he gets one chance to talk his way into staying. His odds
#      come from his own attributes (media_handling, leadership,
#      man_management, reputation) plus room support and allies.
#   3. Open chairs are filled through interviews, not an instant pick: each
#      candidate's attributes and track record produce an interview
#      impression, adjusted for team fit. AI GMs hire the best impression;
#      the user sees the interview notes and picks.
# User/AI parity: the user's coach is evaluated by the same math, but the
# human GM makes the call -- a hot-seat flag, never an auto-firing.
# ---------------------------------------------------------------------------

_COACH_EVAL_EVERY_DAYS = 30      # the GM reviews the coach monthly
_COACH_EVAL_MONTHS = (10, 11, 12, 1, 2, 3, 4)  # regular season + Black Monday
# The trust ledger is mean-reverting: each month it closes part of the gap
# toward "deserved" trust -- the exact formula the board uses for the GM's
# own job security (ai_gm_identity.update_job_security). The coach answers
# to the same bar as the GM: deserved = 50 + 90*(pace - expected).
_COACH_TRUST_PULL = 0.35          # fraction of the gap closed per month
_COACH_FIRE_TRUST = 35.0         # below this trust AND underperforming: axe hovers
_COACH_FIRE_PACE_GAP = 0.05      # ...must also trail expectation by this much
_COACH_GRACE_DAYS = 60           # a new voice gets ~20 games before judgment
_COACH_INTERIM_GRACE_DAYS = 120  # mid-season replacements get the season out
_COACH_REPRIEVE_BUMP = 15.0      # trust restored when the talk works
_COACH_REPRIEVE_COOLDOWN_DAYS = 45  # a successful plea buys ~one skipped eval


def _num(obj, name, default=60.0):
    try:
        v = getattr(obj, name, default)
        return float(v if v is not None else default)
    except (TypeError, ValueError):
        return float(default)


def _parse_coach_date(date_str):
    from datetime import date as _d
    try:
        return _d.fromisoformat(str(date_str)[:10])
    except Exception:
        return _d.today()


def _coach_eval_due(dr, date_str):
    last = dr.get("coach_eval_last")
    if not last:
        return True
    try:
        days = (_parse_coach_date(date_str) - _parse_coach_date(last)).days
    except Exception:
        return True
    return days >= _COACH_EVAL_EVERY_DAYS


def _reprieve_cooling_down(dr, date_str):
    last = dr.get("coach_reprieve_last")
    if not last:
        return False
    try:
        days = (_parse_coach_date(date_str) - _parse_coach_date(last)).days
    except Exception:
        return False
    return 0 <= days < _COACH_REPRIEVE_COOLDOWN_DAYS


def _team_points_pace(team, league):
    """(pace 0..1, games played) from league standings; falls back to team."""
    try:
        row = (getattr(league, "standings", None) or {}).get(
            getattr(team, "team_name", ""), None)
        if row:
            w = int(row.get("W", 0) or 0)
            l = int(row.get("L", 0) or 0)
            otl = int(row.get("OTL", 0) or 0)
            gp = w + l + otl
            if gp > 0:
                return (2.0 * w + otl) / (2.0 * gp), gp
    except Exception:
        pass
    try:
        w = int(getattr(team, "wins", 0) or 0)
        l = int(getattr(team, "losses", 0) or 0)
        otl = int(getattr(team, "ot_losses", 0) or 0)
        gp = w + l + otl
        if gp > 0:
            return (2.0 * w + otl) / (2.0 * gp), gp
    except Exception:
        pass
    return 0.5, 0


def _coach_board_expectation(team):
    """(expectation, expected pace): the bar the coach is judged against.

    When a season mandate exists, the coach is judged against what was
    AGREED in the pre-season meeting (coach_season_meeting's EXPECTED_PACE)
    -- the trust drift then measures him against his own mandate. The
    board's judgment of the GM (ai_gm_identity.update_job_security) is
    untouched: the gap between board demand and mandate is the intended
    tension. Falls back to the strength-based bar with no mandate.
    """
    try:
        from coach_season_meeting import mandate_expected_pace
        _pace = mandate_expected_pace(team)
        if _pace:
            from coach_season_meeting import get_active_mandate
            _m = get_active_mandate(team) or {}
            return _m.get("expectation", "playoffs"), float(_pace)
    except Exception:
        pass
    try:
        from ai_gm_identity import expectation_from_strength, EXPECTED_PACE
    except Exception:
        return "playoffs", 0.55
    ovrs = []
    try:
        for p in _roster(team):
            try:
                ovrs.append(float(p.overall_rating()))
            except Exception:
                continue
    except Exception:
        pass
    avg = sum(ovrs) / len(ovrs) if ovrs else 60.0
    exp = expectation_from_strength(avg)
    return exp, float(EXPECTED_PACE.get(exp, 0.55))


def _apply_coach_trust_drift(coach, team, league, pace, expected):
    """Monthly trust movement: mean-reverting toward "deserved" trust.

    deserved = 50 + 90*(pace - expected) is the exact formula the board uses
    for the GM's own job security (ai_gm_identity.update_job_security): the
    coach answers to the same bar as the GM. An average club settles mid-trust
    (safe); only sustained underperformance drags it under the floor.
    """
    trust = _num(coach, "gm_trust", 70.0)
    gap = pace - expected
    deserved = max(0.0, min(100.0, 50.0 + 90.0 * gap))
    trust += _COACH_TRUST_PULL * (deserved - trust)
    trust = max(0.0, min(100.0, trust))
    try:
        coach.gm_trust = trust
    except Exception:
        pass
    return trust, gap


def _coach_recent_cup(coach, date_str):
    """A Cup in the last two seasons buys a long leash (tenured winner)."""
    try:
        today = _parse_coach_date(date_str)
        for e in getattr(coach, "career_record", None) or []:
            if not isinstance(e, dict):
                continue
            if e.get("playoff") != "Won Stanley Cup":
                continue
            try:
                season = int(str(e.get("season", "0"))[:4])
            except (TypeError, ValueError):
                continue
            if today.year - season <= 2:
                return True
    except Exception:
        pass
    return False


def _coach_days_since_hire(coach, date_str):
    hired = getattr(coach, "hire_date", "") or ""
    if not hired:
        return None
    try:
        return (_parse_coach_date(date_str) - _parse_coach_date(hired)).days
    except Exception:
        return None


def _coach_is_protected(coach, team, league, date_str, expectation):
    """(protected, reason). The leash has limits -- some coaches can't go."""
    try:
        champ = getattr(league, "_last_cup_champ", None)
        if champ and getattr(team, "team_name", "") == champ:
            return True, "defending Cup champion"
    except Exception:
        pass
    if _coach_recent_cup(coach, date_str):
        return True, "tenured winner (recent Cup)"
    if expectation == "rebuild":
        return True, "rebuild -- the board is patient"
    days = _coach_days_since_hire(coach, date_str)
    if days is not None:
        grace = (_COACH_INTERIM_GRACE_DAYS
                 if getattr(coach, "interim", False) else _COACH_GRACE_DAYS)
        if 0 <= days < grace:
            return True, "grace period (new voice)"
    return False, ""


def _coach_room_support(coach, team):
    """(bonds, grudges): how many players still play for him vs quit on him."""
    bonds, grudges = 0, 0
    try:
        import reputation_system as _rs
        cid = getattr(coach, "id", None)
        for p in _roster(team):
            try:
                cbs = getattr(p, "coach_bonds", None) or {}
                if cid is not None and cid in cbs:
                    bonds += 1
                    continue
                if _rs.player_coach_response(
                        p, coach).get("label") == "Quit on coach":
                    grudges += 1
            except Exception:
                continue
    except Exception:
        pass
    return bonds, grudges


def coach_reprieve_roll(coach, team, rng=None):
    """The coach talks his way into staying. Returns (stayed, p, pitch).

    Odds come from the coach's own attributes: media_handling (controls the
    narrative), leadership and man_management (the room's backing),
    reputation (the track record). Player bonds and league allies nudge it.
    """
    persuasion = (0.35 * _num(coach, "media_handling")
                  + 0.25 * _num(coach, "leadership")
                  + 0.20 * _num(coach, "man_management")
                  + 0.20 * min(_num(coach, "reputation"), 100.0)) / 100.0
    p = 0.15 + 0.55 * persuasion
    bonds, grudges = _coach_room_support(coach, team)
    room_note = ""
    if bonds > grudges:
        p += 0.10
        room_note = f" {bonds} players go to bat for him."
    elif grudges > bonds:
        p -= 0.05
        room_note = " The room has quit on him, and it shows."
    try:
        allies = len(getattr(coach, "connections", None) or [])
        p += 0.03 * min(allies, 3)
    except Exception:
        pass
    p = max(0.05, min(0.85, p))
    r = rng.random() if rng is not None else __import__("random").random()
    stayed = r < p
    cname = getattr(coach, "name", getattr(coach, "full_name", "The coach"))
    if _num(coach, "media_handling") >= _num(coach, "leadership"):
        how = (f"{cname} goes on the radio, takes the heat off his players, "
               f"and sells a plan.")
    else:
        how = (f"{cname} leans on the room -- his leaders tell the GM "
               f"they're still with him.")
    pitch = (f"{how}{room_note} "
             f"{'The GM buys another month.' if stayed else 'The GM has heard enough.'}")
    return stayed, round(p, 3), pitch


def interview_candidates(team, candidates, rng=None, seed=None,
                         exclude_ids=None):
    """Interview every candidate; return ranked [{candidate, name, score,
    interview_note}]. Presence (tactical_knowledge, leadership,
    media_handling, reputation, experience) plus track record, adjusted for
    team fit: rebuilders want a developer, contenders want a tactician.
    exclude_ids: coach ids skipped (a club never re-hires the man it just
    fired in the same search)."""
    import random as _random
    if rng is None:
        if seed is not None:
            rng = _random.Random(seed)
        else:
            rng = _random
    expectation, _ = _coach_board_expectation(team)
    ranked = []
    excluded = {str(x) for x in (exclude_ids or set())}
    for c in candidates or []:
        coach = c.get("coach")
        if coach is None:
            continue
        try:
            if str(getattr(coach, "id", id(coach))) in excluded:
                continue
        except Exception:
            pass
        presence = (0.30 * _num(coach, "tactical_knowledge")
                    + 0.25 * _num(coach, "leadership")
                    + 0.20 * _num(coach, "media_handling")
                    + 0.15 * min(_num(coach, "reputation"), 100.0)
                    + 0.10 * min(_num(coach, "experience") * 4.0, 100.0))
        try:
            import coach_records as _cr
            totals = _cr.career_totals(
                getattr(coach, "career_record", None) or [])
            presence += 3.0 * min(int(totals.get("cups", 0) or 0), 2) \
                + 2.0 * min(int(totals.get("adams", 0) or 0), 2)
        except Exception:
            pass
        fit = 0.0
        arch = str(c.get("archetype", ""))
        style = str(c.get("style", ""))
        if expectation == "rebuild":
            if arch == "fresh blood" or _num(coach, "working_with_youngsters") >= 70:
                fit += 6.0
            if arch == "retread" and _num(coach, "hot_seat", 50) >= 60:
                fit -= 4.0  # a retread on a hot seat scares a rebuild
        if expectation in ("win_cup", "contend"):
            if arch == "specialist" or style == "tactician":
                fit += 6.0
        try:
            score = presence + fit + rng.uniform(-5.0, 5.0)
        except Exception:
            score = presence + fit
        if score >= 85:
            note = "Blew the room away -- commands it like he's been here for years."
        elif score >= 75:
            note = "Strong interview. Clear plan, sharp on systems."
        elif score >= 65:
            note = "Solid. Says the right things; nothing electric."
        elif score >= 55:
            note = "Underwhelming -- vague on details, leans on cliches."
        else:
            note = "Poor. The room would eat him alive."
        ranked.append({"candidate": c,
                       "name": c.get("name", getattr(
                           coach, "name",
                           getattr(coach, "full_name", "Coach"))),
                       "score": round(score, 1),
                       "interview_note": note})
    ranked.sort(key=lambda r: r["score"], reverse=True)
    return ranked


def _coach_headline(app, team, coach, change, date_str=""):
    """League news for a firing, a hire, or a vote of confidence."""
    if app is None:
        return
    try:
        import headlines as _hl
        cname = getattr(coach, "name",
                        getattr(coach, "full_name", "the coach"))
        _hl.deliver_spec(app, {
            "kind": "coaching_change",
            "team_name": getattr(team, "team_name", ""),
            "coach_name": cname,
            "change": change,
            "involved": (getattr(team, "team_name", ""),),
        })
    except Exception:
        pass


def _ai_hire_from_interviews(team, date_str, league, app=None, rng=None,
                             interim=False, exclude_coach=None):
    """Fill an open chair through interviews; AI hires the best impression."""
    cands = coaching_candidates(team)
    if not cands:
        return None
    exclude_ids = set()
    if exclude_coach is not None:
        try:
            exclude_ids.add(str(getattr(exclude_coach, "id",
                                        id(exclude_coach))))
        except Exception:
            pass
    ranked = interview_candidates(team, cands, rng=rng,
                                  exclude_ids=exclude_ids)
    if not ranked:
        return None
    # Muck 2026-10-02: the coach gets a say. A candidate who'd hard-refuse
    # the job (bitter-rival hire, same-team demotion insult) withdraws from
    # consideration -- the club moves to the next interview. If every
    # candidate refuses, the chair must still be filled, so fall back to the
    # unfiltered ranking rather than leaving it empty. Never raises.
    try:
        import reputation_system as _rs
        _rivs = getattr(league, "rivalries", None) if league is not None else None
        _kept = []
        for _r in ranked:
            try:
                _c = (_r.get("candidate") or {}).get("coach")
                _entry = _rs.carousel_entry_for(_c) if _c is not None else None
                _ap = _rs.coach_job_appeal(
                    _c, team, job_role="head_coach",
                    carousel_entry=_entry, rivalries=_rivs,
                    date_str=date_str or "", league=league)
                if not _ap.get("refused"):
                    _r["appeal"] = _ap
                    _kept.append(_r)
            except Exception:
                _kept.append(_r)
        if _kept:
            ranked = _kept
    except Exception:
        pass
    top = ranked[0]
    coach = top["candidate"].get("coach")
    if coach is not None:
        try:
            coach.interim = bool(interim)
        except Exception:
            pass
    lines = hire_coach(team, top["candidate"], date_str=date_str,
                       league=league)
    _coach_headline(app, team, coach, "hired", date_str=date_str)
    # New voice behind the bench: the incoming head coach sometimes wants
    # his own guy on the staff. With modest probability he moves on the
    # incumbent assistant whose philosophy fits him worst -- that chair is
    # then refilled through the normal assistant pipeline (carousel first),
    # so a fired head coach can land as someone else's assistant. Hockey-
    # real, and it keeps the carousel moving. Never raises.
    try:
        _maybe_house_clean_assistants(team, coach, league, date_str,
                                      app=app, rng=rng)
    except Exception:
        pass
    return {"name": top["name"], "interview_note": top["interview_note"],
            "interview_score": top["score"], "lines": lines}


_ASST_TARGET = 2  # NHL assistants per club, mirroring database_generator


def _nhl_assistants(team):
    """Current NHL-assignment assistant coaches on team.staff."""
    try:
        from game_classes import StaffRole as _SR
        out = []
        for s in (getattr(team, "staff", None) or []):
            try:
                if (getattr(s, "role", None) == _SR.ASSISTANT_COACH
                        and str(getattr(s, "assignment", "nhl") or "nhl"
                                ).lower() == "nhl"):
                    out.append(s)
            except Exception:
                continue
        return out
    except Exception:
        return []


def _assistant_fit_score(cand, head_coach):
    """Fit-first scoring for FA-pool assistant candidates.

    Philosophy alignment with the current head coach outweighs raw
    reputation -- the AI hires sensibly (a system fit), not just the
    highest rated name. Mirrors the GM-hire "best of the top few"
    variety pattern at the call site.
    """
    try:
        score = 0.0
        try:
            hc_phil = str(getattr(head_coach, "coaching_philosophy", "")
                          or "").lower()
            c_phil = str(getattr(cand, "coaching_philosophy", "")
                         or "").lower()
            if hc_phil and c_phil and hc_phil == c_phil:
                score += 25.0
        except Exception:
            pass
        try:
            score += float(getattr(cand, "reputation", 50) or 50) * 0.5
        except Exception:
            pass
        try:
            exp = max(0, int(getattr(cand, "age", 30) or 30) - 25)
            score += min(exp, 15)
        except Exception:
            pass
        return score
    except Exception:
        return 0.0


def ai_hire_assistant_coach(team, league=None, date_str="", app=None,
                            rng=None, exclude_coach=None):
    """AI fills vacant NHL assistant-coach chairs (Muck 2026-10-02).

    Mirrors the head-coach interview flow at background fidelity. The
    coaching carousel -- unemployed ex-head coaches willing to step
    down -- is checked first through the coach_job_appeal gates
    (same-team demotion insult and bitter-rival refusal already filter
    inside carousel_candidates_for_role). Failing that, the free-agent
    pool is searched with fit scoring: philosophy alignment with the
    current head coach beats raw reputation, so the AI hires sensibly
    rather than grabbing the biggest name.

    exclude_coach: a Staff to skip (e.g. the assistant just released in
    a house-cleaning -- hiring him straight back would be absurd).
    Never raises; returns the hired Staff, or None when there is no
    vacancy / no candidate.
    """
    try:
        from game_classes import StaffRole as _SR
        import reputation_system as _rs
    except Exception:
        return None
    try:
        if team is None:
            return None
        if len(_nhl_assistants(team)) >= _ASST_TARGET:
            return None
        try:
            _ex_id = getattr(exclude_coach, "id", None)
        except Exception:
            _ex_id = None

        def _excluded(c):
            try:
                if exclude_coach is not None and c is exclude_coach:
                    return True
                if _ex_id is not None and getattr(c, "id", None) == _ex_id:
                    return True
            except Exception:
                pass
            return False

        hired = None
        # 1. Carousel: an ex-head coach rebuilding as an assistant.
        try:
            _rivs = (getattr(league, "rivalries", None)
                     if league is not None else None)
            _hc = _room_head_coach(team)
            _ctx = {}
            try:
                _ctx = {"hc_philosophy": str(getattr(
                    _hc, "coaching_philosophy", "") or "")}
            except Exception:
                pass
            _cands = [d for d in _rs.carousel_candidates_for_role(
                team, "assistant", team_context=_ctx, rivalries=_rivs,
                date_str=str(date_str or "")[:10], league=league,
                min_score=40)
                if not _excluded(d.get("coach"))]
            if _cands:
                hired = _cands[0]["coach"]
                try:
                    _rs.drop_from_carousel(hired)
                except Exception:
                    pass
        except Exception:
            hired = None
        # 2. Free-agent pool: fit over fame.
        if hired is None and league is not None:
            try:
                pool = list(getattr(league, "free_agent_staff", None) or [])
                cands = [s for s in pool
                         if getattr(s, "role", None) == _SR.ASSISTANT_COACH
                         and not _excluded(s)]
                if cands:
                    _hc = _room_head_coach(team)
                    _r = rng if rng is not None else random
                    try:
                        cands.sort(
                            key=lambda s: _assistant_fit_score(s, _hc),
                            reverse=True)
                    except Exception:
                        pass
                    try:
                        hired = _r.choice(cands[:3])
                    except Exception:
                        hired = cands[0]
                    try:
                        pool_ref = getattr(league, "free_agent_staff", None)
                        if pool_ref is not None and hired in pool_ref:
                            pool_ref.remove(hired)
                    except Exception:
                        pass
            except Exception:
                hired = None
        if hired is None:
            return None
        # Item 9 budget bind + contract stamp: AI hires obey the staff
        # budget and sign a real deal (was: no check, no term).
        try:
            import staff_market as _sm_ai
            _sal = int(getattr(hired, "salary", 0) or 0) \
                or _sm_ai.ask_of(hired)
            if not _sm_ai.can_afford(team, _sal):
                return None
            hired.salary = _sal
            if int(getattr(hired, "contract_years", 0) or 0) <= 0:
                hired.contract_years = 2
        except Exception:
            pass
        # Stamp the chair: ex-HCs arrive with role HEAD_COACH.
        try:
            hired.role = _SR.ASSISTANT_COACH
        except Exception:
            pass
        try:
            hired.assignment = "nhl"
            hired.current_club = ""
            hired.years_with_team = 0
        except Exception:
            pass
        try:
            if int(getattr(hired, "salary", 0) or 0) <= 0:
                hired.salary = 275_000
        except Exception:
            pass
        try:
            if hired not in list(getattr(team, "staff", []) or []):
                team.staff.append(hired)
        except Exception:
            pass
        try:
            _cname = getattr(hired, "name",
                             getattr(hired, "full_name", "assistant coach"))
            _log(team, f"{_cname} hired as assistant coach.")
        except Exception:
            pass
        try:
            _coach_headline(app, team, hired, "hired_assistant",
                            date_str=date_str)
        except Exception:
            pass
        return hired
    except Exception:
        return None


def _maybe_house_clean_assistants(team, new_head_coach, league, date_str,
                                  app=None, rng=None, p=0.35):
    """A new head coach sometimes brings his own guy (Muck 2026-10-02).

    With modest probability, the incumbent NHL assistant whose
    philosophy fits the new head coach worst is released back to the
    free-agent pool; the chair is then refilled through
    ai_hire_assistant_coach (carousel first), so the ecosystem churns
    the way real benches do. Never raises.
    """
    try:
        if team is None or new_head_coach is None:
            return
        _r = rng if rng is not None else random
        try:
            if _r.random() >= float(p):
                return
        except Exception:
            return
        incumbents = _nhl_assistants(team)
        if not incumbents:
            return
        # Worst philosophy fit goes.
        try:
            incumbents.sort(
                key=lambda s: _assistant_fit_score(s, new_head_coach))
        except Exception:
            pass
        out = incumbents[0]
        try:
            _remove_staff_member(team, out)
        except Exception:
            pass
        try:
            if league is not None:
                _pool = getattr(league, "free_agent_staff", None)
                if isinstance(_pool, list) and out not in _pool:
                    try:
                        out.assignment = ""
                        out.current_club = ""
                        out.years_with_team = 0
                    except Exception:
                        pass
                    _pool.append(out)
        except Exception:
            pass
        try:
            _oname = getattr(out, "name",
                             getattr(out, "full_name", "assistant coach"))
            _log(team, f"{_oname} let go as the new head coach "
                       f"brings in his own staff.")
        except Exception:
            pass
        try:
            ai_hire_assistant_coach(team, league=league, date_str=date_str,
                                    app=app, rng=_r, exclude_coach=out)
        except Exception:
            pass
    except Exception:
        pass


def ai_coach_evaluation(team, date_str="", league=None, app=None, rng=None):
    """Monthly AI GM review of his coach. Returns a result dict.

    Trust drifts with results vs the board's expectation; a coach under the
    trust floor while underperforming faces the axe -- after one chance to
    talk his way into staying. Firings are followed by an interview hire.
    """
    out = {"evaluated": False, "fired": False, "stayed": False,
           "hired": None, "note": ""}
    try:
        month = _parse_coach_date(date_str).month
    except Exception:
        month = 10
    if month not in _COACH_EVAL_MONTHS:
        return out
    dr = ensure_dressing_room_fields(team)
    if not _coach_eval_due(dr, date_str):
        return out
    dr["coach_eval_last"] = str(date_str)[:10]
    coach = _room_head_coach(team)
    if coach is None:
        return out
    out["evaluated"] = True
    pace, gp = _team_points_pace(team, league)
    if gp < 10:
        out["note"] = "season too young to judge"
        return out
    expectation, expected = _coach_board_expectation(team)
    trust, gap = _apply_coach_trust_drift(coach, team, league, pace, expected)
    out.update({"trust": round(trust, 1), "pace": round(pace, 3),
                "expected": expected, "expectation": expectation,
                "gap": round(gap, 3)})
    protected, why = _coach_is_protected(coach, team, league, date_str,
                                         expectation)
    if protected:
        out["note"] = f"protected: {why}"
        return out
    if _reprieve_cooling_down(dr, date_str):
        out["note"] = "reprieve cooling down"
        return out
    from second_career import leash
    if trust < _COACH_FIRE_TRUST - leash(coach, team) \
            and gap < -_COACH_FIRE_PACE_GAP:
        stayed, p, pitch = coach_reprieve_roll(coach, team, rng=rng)
        out["reprieve_p"] = p
        out["pitch"] = pitch
        if stayed:
            try:
                coach.gm_trust = min(100.0, trust + _COACH_REPRIEVE_BUMP)
            except Exception:
                pass
            dr["coach_reprieve_last"] = str(date_str)[:10]
            out["stayed"] = True
            out["trust"] = round(min(100.0, trust + _COACH_REPRIEVE_BUMP), 1)
            out["note"] = pitch
            _coach_headline(app, team, coach, "reprieve", date_str=date_str)
        else:
            cname = getattr(coach, "name",
                            getattr(coach, "full_name", "the coach"))
            entry = fire_coach(team, reason="fired", date_str=str(date_str)[:10],
                               league=league)
            out["fired"] = True
            out["fired_name"] = cname
            out["note"] = pitch
            _coach_headline(app, team, coach, "fired", date_str=date_str)
            try:
                _log(team, f"{cname} fired after losing the room "
                           f"(trust {trust:.0f}).")
            except Exception:
                pass
            hired = _ai_hire_from_interviews(team, str(date_str)[:10], league,
                                             app=app, rng=rng, interim=True,
                                             exclude_coach=coach)
            if hired is None:
                # No interview candidate came through: if a senior staffer
                # is still attached to the NHL club (legacy data can leave
                # one), the associate steps up as interim rather than
                # leaving a phantom in the chair. The AHL head coach is a
                # separate job and never fills in here.
                succ = _room_head_coach(team)
                if succ is not None and succ is not coach:
                    try:
                        succ.interim = True
                        succ.hire_date = str(date_str)[:10]
                    except Exception:
                        pass
                    try:
                        succ.gm_trust = 70.0
                    except Exception:
                        pass
                    hired = {
                        "name": getattr(
                            succ, "name", getattr(succ, "full_name", "interim")),
                        "interview_note":
                            "No outside candidate available -- the associate "
                            "steps up as interim head coach.",
                    }
            out["hired"] = (hired or {}).get("name")
            out["hire_note"] = (hired or {}).get("interview_note")
    else:
        out["note"] = "safe"
    return out


def coach_hot_seat_check(team, date_str="", league=None):
    """The user's chair: same math as the AI evaluation, but the human GM
    makes the call. Returns None when safe, else a dict with the numbers
    and the coach's case for staying."""
    dr = ensure_dressing_room_fields(team)
    if not _coach_eval_due(dr, date_str):
        return dr.get("coach_hot_seat")
    try:
        month = _parse_coach_date(date_str).month
    except Exception:
        month = 10
    if month not in _COACH_EVAL_MONTHS:
        dr["coach_hot_seat"] = None
        dr.pop("coach_hot_seat_surfaced", None)
        return None
    dr["coach_eval_last"] = str(date_str)[:10]
    coach = _room_head_coach(team)
    if coach is None:
        dr["coach_hot_seat"] = None
        dr.pop("coach_hot_seat_surfaced", None)
        return None
    pace, gp = _team_points_pace(team, league)
    if gp < 10:
        dr["coach_hot_seat"] = None
        dr.pop("coach_hot_seat_surfaced", None)
        return None
    expectation, expected = _coach_board_expectation(team)
    trust, gap = _apply_coach_trust_drift(coach, team, league, pace, expected)
    protected, why = _coach_is_protected(coach, team, league, date_str,
                                         expectation)
    from second_career import leash
    hot = (not protected
           and not _reprieve_cooling_down(dr, date_str)
           and trust < _COACH_FIRE_TRUST - leash(coach, team)
           and gap < -_COACH_FIRE_PACE_GAP)
    if not hot:
        dr["coach_hot_seat"] = None
        dr.pop("coach_hot_seat_surfaced", None)
        return None
    _stayed, p, pitch = coach_reprieve_roll(coach, team)
    res = {"trust": round(trust, 1), "pace": round(pace, 3),
           "expected": expected, "expectation": expectation,
           "coach_name": getattr(coach, "name",
                                 getattr(coach, "full_name", "the coach")),
           "reprieve_p": p, "pitch": pitch}
    dr["coach_hot_seat"] = res
    return res


def ai_room_politics_tick(team: Any, date_str: str = "",
                          league: Any = None, app: Any = None) -> Dict[str, Any]:
    """AI weekly tick: same practice function, automated choices; crises
    auto-resolved; an empty chair gets filled from the carousel.

    The practice run is idempotent per week, same as the user's tick.
    """
    out = {}
    if not _practice_already_ran(team, date_str):
        out = auto_weekly_practice(team, date_str=date_str, league=league)
    crisis = detect_captaincy_crisis(team, league)
    res = None
    if crisis is not None:
        res = auto_resolve_crisis(team, crisis, date_str=date_str)
    hired = None
    if _room_head_coach(team) is None:
        # Open chair: fill it through interviews, not an instant pick.
        # A club with games on the board hires an interim for the season.
        try:
            _pace, _gp = _team_points_pace(team, league)
        except Exception:
            _gp = 0
        hired = _ai_hire_from_interviews(team, date_str, league, app=app,
                                         interim=_gp > 0)
    # Monthly: the GM reviews his coach (gates itself; D-8 -- this never ran).
    coach_eval = None
    try:
        coach_eval = ai_coach_evaluation(team, date_str=date_str,
                                         league=league, app=app)
    except Exception:
        coach_eval = None
    return {"practice": out, "crisis": crisis, "resolution": res,
            "hired": hired, "coach_eval": coach_eval}


def apply_practice_edge(sim: Any) -> None:
    """Sim hook: consume one-game practice edges (the bag-skate compete
    response). Called once at game start; the edge zeroes after use."""
    try:
        home = getattr(sim, "home_team", None)
        away = getattr(sim, "away_team", None)
        if home is None or away is None:
            return
        import impact_system as _imp
    except Exception:
        return

    def _take(team: Any) -> float:
        try:
            dr = ensure_dressing_room_fields(team)
            e = float(dr.get("practice_edge", 0) or 0)
            dr["practice_edge"] = 0.0
            return e
        except Exception:
            return 0.0

    eh, ea = _take(home), _take(away)
    try:
        if eh > ea:
            _imp.nudge_momentum(sim, home, strength=1.0)
        elif ea > eh:
            _imp.nudge_momentum(sim, away, strength=1.0)
    except Exception:
        pass
