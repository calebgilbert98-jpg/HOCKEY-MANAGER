# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Coaching-aware individual practice: who teaches, who learns, and how the
system shapes it.

The individual practice engine used to take a flat ``trainer_quality``
number. This module replaces that number with the actual coaching staff:

- **Who runs the drill** -- the goalie coach takes the goalies; the
  assistant whose specialty matches the drill takes the skaters; the head
  coach oversees everything (his voice blends in).
- **Whether the coach knows how to teach it** -- ``attacking_coaching``
  teaches shooting, ``defensive_coaching`` teaches checking, and so on.
  A defensive specialist running a shooting drill for a Sniper is the
  wrong teacher; the model says so out loud.
- **Whether the player takes to the drill** -- archetype affinity (a
  Sniper lives for shooting practice, an Enforcer doesn't) crossed with
  attitude (coachability, work ethic, morale, determination).
- **Whether the personalities mesh** -- the existing coach-style /
  engagement-style fit model (reputation_system) gates friction or
  synergy, with a small morale cost when a bad fit meets a hard skate.
- **Whether the drill fits the system** -- an offensive club drilling
  shooting is training its identity; a trap club drilling shooting is
  just exercise. Aligned practice also nudges tactical familiarity.

Pure logic, no GUI. Every read is getattr-defensive so old saves and
partial stubs never raise. Multipliers are deliberately modest: coaching
is the difference between good and great development, never the whole
story (talent and age still dominate).

Scales: staff attributes are native 1-100; player coachability /
work_ethic / adaptability are 50-90; morale is 1-100.
"""

from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Attribute -> drill. Lets background development (the weekly all-team
# tick) run through the same coaching model as practice sessions: each
# attribute is "taught" by the drill that trains it. One map, one
# mechanic, user and AI alike.
# ---------------------------------------------------------------------------
ATTRIBUTE_DRILL: Dict[str, str] = {
    "skating": "skating", "speed": "skating",
    "shooting": "shooting", "shooting_accuracy": "shooting",
    "passing": "passing", "vision": "passing", "puck_protection": "passing",
    "checking": "checking", "stick_checking": "checking",
    "blocking": "checking",
    "positioning": "defense", "defense": "defense",
    "faceoffs": "faceoffs",
    "strength": "conditioning",
    "hockey_iq": "hockey_iq",
    "leadership": "leadership", "composure": "leadership",
    "goaltending": "defense", "reflexes": "defense",
    "rebound_control": "defense",
}


def attribute_drill(attribute: str) -> Optional[str]:
    """Which practice drill trains this attribute (None if unmapped)."""
    try:
        return ATTRIBUTE_DRILL.get(str(attribute).lower())
    except Exception:
        return None

# ---------------------------------------------------------------------------
# Drill -> coaching specialty. Each drill lists the staff attributes that
# teach it, most important first. Used to pick the right assistant and to
# rate how well a given coach teaches a given drill.
# ---------------------------------------------------------------------------
DRILL_SPECIALTY: Dict[str, Tuple[str, ...]] = {
    "skating": ("technical_coaching", "coaching_forwards",
                "coaching_defensemen"),
    "shooting": ("attacking_coaching", "technical_coaching",
                 "coaching_forwards"),
    "passing": ("attacking_coaching", "tactical_knowledge",
                "coaching_forwards"),
    "checking": ("defensive_coaching", "coaching_defensemen",
                 "coaching_forwards"),
    "defense": ("defensive_coaching", "tactical_knowledge",
                "coaching_defensemen"),
    "faceoffs": ("technical_coaching", "tactical_knowledge",
                 "coaching_forwards"),
    "conditioning": ("technical_coaching", "discipline",
                     "working_with_youngsters"),
    "hockey_iq": ("tactical_knowledge", "mental_coaching",
                  "attacking_coaching", "defensive_coaching"),
    "teamwork": ("man_management", "leadership", "motivating"),
    "leadership": ("leadership", "motivating", "man_management"),
    "mental_toughness": ("mental_coaching", "motivating", "leadership"),
    "position_skills": ("technical_coaching", "player_development",
                        "tactical_knowledge"),
}

# The specialists: what each one runs, his own craft first. They only take
# these drills, but at them they beat an equally rated bench coach.
SPECIALIST_DRILLS: Dict[str, Tuple[str, ...]] = {
    "Skills Coach": ("position_skills", "shooting", "passing", "faceoffs"),
    "Skating Coach": ("skating",),
    "Conditioning Coach": ("conditioning",),
    "Strength & Conditioning Coach": ("conditioning", "checking"),
    "Video Coach": ("hockey_iq", "defense"),
    "Power Play Coach": ("shooting", "passing"),
    "Penalty Kill Coach": ("defense", "checking"),
}
SPECIALIST_EDGE = 6.0
# The chairs whose teaching also counts in a season's growth, and how much
# of it: a point better than the league's average department is worth this
# share of a point on the bench.
DEVELOPMENT_CHAIRS = ("Skills Coach", "Skating Coach", "Conditioning Coach",
                      "Strength & Conditioning Coach", "Video Coach")
DEPARTMENT_SHARE = 0.35
EMPTY_CHAIR = 40.0

# Practice types that are skater-only in spirit (goalies get little from
# them) and the goalie-friendly set. Used for the position sanity check.
_GOALIE_UNFRIENDLY = {"shooting", "checking", "faceoffs"}
_GOALIE_MULT = {"shooting": 0.55, "checking": 0.55, "faceoffs": 0.6,
                "passing": 0.75}


def _num(obj: Any, name: str, default: float = 50.0) -> float:
    try:
        v = getattr(obj, name, default)
        if v is None:
            return float(default)
        return float(v)
    except Exception:
        return float(default)


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _position_group(player: Any) -> str:
    """'goalie' | 'defense' | 'offense' from the player's position."""
    try:
        pos = str(getattr(player, "primary_position", "") or "").upper()
        if "GOALIE" in pos or pos == "G":
            return "goalie"
        if "DEFENSE" in pos or pos in ("D", "LD", "RD"):
            return "defense"
        return "offense"
    except Exception:
        return "offense"


def _staff_list(team: Any) -> List[Any]:
    try:
        return list(getattr(team, "staff", []) or [])
    except Exception:
        return []


def _role_of(staff: Any) -> str:
    try:
        return str(getattr(getattr(staff, "role", None), "value", "") or "")
    except Exception:
        return ""


def head_coach_of(team: Any) -> Optional[Any]:
    """The team's head coach, or None.

    The one lookup everybody uses; the club's AHL coaches are never picked
    as the NHL bench boss.
    """
    from reputation_system import _head_coach_of
    return _head_coach_of(team)


def assistants_of(team: Any) -> List[Any]:
    out = []
    for stf in _staff_list(team):
        r = _role_of(stf)
        if ("Assistant Coach" in r or "Associate Coach" in r) and (
                getattr(stf, "assignment", "nhl") or "nhl") == "nhl":
            out.append(stf)
    return out


def goalie_coach_of(team: Any) -> Optional[Any]:
    cands = [stf for stf in _staff_list(team)
             if "Goalie Coach" in _role_of(stf)]
    for stf in cands:
        if (getattr(stf, "assignment", "nhl") or "nhl") == "nhl":
            return stf
    return cands[0] if cands else None


def _staff_name(staff: Any) -> str:
    try:
        n = (f"{getattr(staff, 'first_name', '')} "
             f"{getattr(staff, 'last_name', '')}").strip()
        return n or "Coach"
    except Exception:
        return "Coach"


# ---------------------------------------------------------------------------
# Who runs the drill
# ---------------------------------------------------------------------------

# D8: assignment splits behind the bench. "nhl" = full NHL bench quality;
# "ahl" = AHL-assignment coaches run the session (~80% teaching quality);
# "overseas" = the player's junior/college/Euro program (~70%). This is
# the same split the staff system already uses for assignment.
_ASSIGNMENT_QUALITY = {"nhl": 1.0, "ahl": 0.80, "overseas": 0.70}


def _assignment_of(staff: Any) -> str:
    try:
        return str(getattr(staff, "assignment", "nhl") or "nhl").lower()
    except Exception:
        return "nhl"


def assignment_quality(assignment: str) -> float:
    """Teaching-quality factor for a session assignment (D8)."""
    try:
        return _ASSIGNMENT_QUALITY.get(str(assignment or "nhl").lower(), 1.0)
    except Exception:
        return 1.0


def _match_assignment(cands: List[Any], assignment: str) -> List[Any]:
    """Prefer staff whose assignment matches the session's.

    For "nhl" sessions the existing rule holds: AHL coaches are never
    picked as the NHL bench boss (strict, no fallback). For non-NHL
    sessions, fall back to anyone when nobody matches (defensive: never
    leave a session coachless).
    """
    try:
        asg = str(assignment or "nhl").lower()
        matched = [c for c in cands if _assignment_of(c) == asg]
        if matched or asg == "nhl":
            return matched
        return list(cands)
    except Exception:
        return list(cands)


def _is_specialist(staff: Any, practice_type: str) -> bool:
    return practice_type in SPECIALIST_DRILLS.get(_role_of(staff), ())


def specialist_rating(staff: Any) -> float:
    """0-100: how well a specialist coach teaches his own craft."""
    craft = SPECIALIST_DRILLS[_role_of(staff)][0]
    return (specialty_rating(staff, craft) * 0.7
            + _num(staff, "player_development") * 0.3)


def department_teaching(team: Any, group: str) -> float:
    """0-100: the specialist chairs as a whole. They work with the farm too,
    so both levels share them. Goalies don't use the skills coach."""
    chairs = [c for c in DEVELOPMENT_CHAIRS
              if not (group == "goalie" and c == "Skills Coach")]
    total = 0.0
    for chair in chairs:
        total += max((specialist_rating(s) for s in _staff_list(team)
                      if _role_of(s) == chair), default=EMPTY_CHAIR)
    return total / len(chairs)


def position_teaching(team: Any) -> float:
    """0-100: who teaches a man a new position: the head coach, or the
    skills coach if he is better at it."""
    attrs = ("technical_coaching", "tactical_knowledge", "player_development")
    skills = [s for s in _staff_list(team) if _role_of(s) == "Skills Coach"]
    rated = [sum(_num(s, a) for a in attrs) / len(attrs)
             for s in [head_coach_of(team)] + skills if s is not None]
    return _clamp(max(rated, default=50.0), 1.0, 100.0)


def session_coach(team: Any, player: Any,
                  practice_type: str,
                  assignment: str = "nhl") -> Tuple[Optional[Any], str]:
    """Pick the coach running this drill.

    Goalies go to the goalie coach; skaters go to the assistant whose
    specialty best matches the drill; the head coach covers when nobody
    better is on staff. Returns (coach, role_label).

    D8: `assignment` reweights who's behind the bench -- an AHL session
    is run by AHL-assignment coaches, an overseas one by whoever the
    junior/college/Euro program provides (club staff only as fallback).
    Defaults to "nhl" so every existing caller prices unchanged.
    """
    ptype = str(practice_type or "").lower()
    group = _position_group(player)
    asg = str(assignment or "nhl").lower()
    if group == "goalie":
        cands = [stf for stf in _staff_list(team)
                 if "Goalie Coach" in _role_of(stf)]
        if asg == "nhl":
            # Old goalie_coach_of() semantics: prefer the NHL goalie
            # coach, fall back to any goalie coach.
            gc = next((c for c in cands if _assignment_of(c) == "nhl"),
                      cands[0] if cands else None)
        else:
            cands = _match_assignment(cands, asg)
            gc = cands[0] if cands else None
        if gc is not None:
            return gc, "Goalie coach"
    specs = DRILL_SPECIALTY.get(ptype, ("technical_coaching",))
    best, best_score, best_role = None, -1.0, "Assistant"
    for ac in _match_assignment(
            [stf for stf in _staff_list(team)
             if ("Assistant Coach" in _role_of(stf)
                 or "Associate Coach" in _role_of(stf)
                 or _is_specialist(stf, ptype))], asg):
        score = sum(_num(ac, a) for a in specs[:2]) / 2.0
        special = _is_specialist(ac, ptype)
        if special:
            score += SPECIALIST_EDGE
        if score > best_score:
            best, best_score = ac, score
            best_role = _role_of(ac) if special else "Assistant"
    if best is not None and best_score >= 55:
        return best, best_role
    hc_cands = [stf for stf in _staff_list(team)
                if "Head Coach" in _role_of(stf)]
    if asg == "nhl":
        # Old head_coach_of() semantics: prefer the NHL bench boss, fall
        # back to any head coach rather than leave the session uncovered.
        hc = next((c for c in hc_cands if _assignment_of(c) == "nhl"),
                  hc_cands[0] if hc_cands else None)
    else:
        hc_cands = _match_assignment(hc_cands, asg)
        hc = hc_cands[0] if hc_cands else None
    if hc is not None:
        return hc, "Head coach"
    # Nobody behind the bench at all: fall back to whoever exists.
    for stf in _staff_list(team):
        return stf, "Staff"
    return None, ""


# ---------------------------------------------------------------------------
# A season's teaching: how much the bench behind a player adds to, or takes
# from, his yearly growth (Player.age_one_year). Measured against the other
# benches at the same level, so good staffs gain on bad ones and the league
# as a whole grows no faster than before.
# ---------------------------------------------------------------------------
SEASON_TEACHING_PER_POINT = 0.015
SEASON_TEACHING_MIN, SEASON_TEACHING_MAX = 0.75, 1.25
_GROUP_ATTR = {"offense": "coaching_forwards",
               "defense": "coaching_defensemen",
               "goalie": "coaching_goalies"}


def _teaches(coach: Any, group: str, young: bool) -> float:
    """0-100: how well one coach develops this position and age."""
    return (_num(coach, _GROUP_ATTR[group]) * 0.40
            + _num(coach, "player_development") * 0.30
            + _num(coach, "working_with_youngsters" if young
                   else "technical_coaching") * 0.30)


def bench_teaching(team: Any, level: str, group: str, young: bool) -> float:
    """0-100: half the bench boss, half the best specialist for the
    position (goalie coach for goalies, assistants for skaters). An empty
    chair is covered by the bench boss; no bench at all is worth 50."""
    staff = [s for s in _staff_list(team)
             if (_assignment_of(s) == "ahl") == (level == "ahl")]
    if level != "ahl" and not any("Coach" in _role_of(s) for s in staff):
        staff = _staff_list(team)      # an AHL club's own, marked "ahl"
    boss_role = "Head Coach"
    boss = next((s for s in staff if _role_of(s) == boss_role), None)
    if boss is None:                   # the farm's boss is an associate
        boss_role = "Associate Coach"
        boss = next((s for s in staff if _role_of(s) == boss_role), None)
    roles = (("Goalie Coach",) if group == "goalie"
             else ("Assistant Coach", "Associate Coach"))
    helpers = [_teaches(s, group, young) for s in staff
               if s is not boss and _role_of(s) in roles]
    lead = _teaches(boss, group, young) if boss is not None else 50.0
    return (lead + max(helpers, default=lead)) / 2.0


def season_teaching(teams: Any) -> Dict[Tuple, float]:
    """{(id(team), level, group, young): growth multiplier} for every bench,
    around 1.0 for the average bench of that league and level."""
    peers: Dict[Tuple, List[Tuple[int, float]]] = {}
    for team in teams or []:
        league = str(getattr(team, "league_name", "") or "")
        levels = ["nhl"] + (["ahl"] if getattr(team, "ahl_roster", None)
                            else [])
        for level in levels:
            for group in _GROUP_ATTR:
                for young in (True, False):
                    peers.setdefault((league, level, group, young), []).append(
                        (id(team), bench_teaching(team, level, group, young)
                         + department_teaching(team, group)
                         * DEPARTMENT_SHARE))
    out: Dict[Tuple, float] = {}
    for (_league, level, group, young), rows in peers.items():
        mean = sum(r for _, r in rows) / len(rows)
        for tid, rating in rows:
            out[(tid, level, group, young)] = _clamp(
                1.0 + (rating - mean) * SEASON_TEACHING_PER_POINT,
                SEASON_TEACHING_MIN, SEASON_TEACHING_MAX)
    return out


def season_teaching_for(table: Dict[Tuple, float], team: Any, level: str,
                        player: Any) -> float:
    """This player's multiplier; 1.0 for anyone without a bench here."""
    if team is None:
        return 1.0
    return table.get((id(team), level, _position_group(player),
                      _num(player, "age", 26) <= 23), 1.0)


def specialty_rating(coach: Any, practice_type: str) -> float:
    """0-100: how well this coach teaches this drill, from the attributes
    that actually teach it (first specialty listed weighs most)."""
    specs = DRILL_SPECIALTY.get(str(practice_type or "").lower(),
                                ("technical_coaching",))
    weights = (0.55, 0.30, 0.15)
    total, wsum = 0.0, 0.0
    for i, attr in enumerate(specs):
        w = weights[i] if i < len(weights) else 0.1
        total += _num(coach, attr) * w
        wsum += w
    return _clamp(total / wsum if wsum else 50.0, 1.0, 100.0)


def coach_drill_rating(coach: Any, player: Any,
                       practice_type: str) -> Tuple[float, List[str]]:
    """0-100: how good this coach is at developing THIS player in THIS
    drill -- and why, as human-readable drivers.

    Specialty for the drill is the core; position-group coaching and raw
    teaching ability (player_development) blend in; working_with_youngsters
    lifts kids; low adaptability punishes off-specialty drills (a coach
    who only knows one way teaches it badly when it's the wrong way).
    """
    drivers: List[str] = []
    if coach is None:
        return 50.0, ["No coach on staff"]
    ptype = str(practice_type or "").lower()
    group = _position_group(player)
    spec = (_num(coach, "coaching_goalies") if group == "goalie"
            else specialty_rating(coach, ptype))
    group_attr = {"offense": "coaching_forwards",
                  "defense": "coaching_defensemen",
                  "goalie": "coaching_goalies"}[group]
    group_rate = _num(coach, group_attr)
    teaching = _num(coach, "player_development")
    rating = spec * 0.55 + group_rate * 0.25 + teaching * 0.20
    drill = ptype.replace("_", " ")
    drivers.append(f"{_staff_name(coach)}'s knowledge of {drill}: "
                   f"{spec:.0f}")
    if group != "goalie" and _is_specialist(coach, ptype):
        rating += SPECIALIST_EDGE
        drivers.append(f"{drill} is his specialty")
    # The youth touch.
    age = _num(player, "age", 26)
    if age <= 23:
        wwy = _num(coach, "working_with_youngsters")
        lift = (wwy - 50) / 50 * 8.0  # -8..+8
        rating += lift
        if abs(lift) >= 2:
            drivers.append(
                f"{'good' if lift > 0 else 'poor'} with youngsters "
                f"({wwy:.0f}) {'helps' if lift > 0 else 'costs'} "
                f"a {int(age)}-year-old")
    # Adaptability: a one-trick coach is exposed outside his specialty.
    adapt = _num(coach, "adaptability")
    if spec < 60 and adapt < 50:
        penalty = (50 - adapt) / 50 * 10.0  # up to -10
        rating -= penalty
        drivers.append(f"rigid system coach ({adapt:.0f} adaptability) "
                       f"outside his specialty")
    elif spec >= 70 and adapt >= 65:
        rating += 3.0
        drivers.append("adapts the drill to the player")
    # Staff morale audit (2026-09-30): an inspired teacher teaches better,
    # a checked-out one phones it in. Bounded +/-8%, additive.
    try:
        import staff_morale as _sm
        _mf = _sm.morale_factor(getattr(coach, "morale", 60))
        if abs(_mf - 1.0) >= 0.03:
            drivers.append(
                f"{'coaching on a high' if _mf > 1.0 else 'going through the motions'} "
                f"(morale {float(getattr(coach, 'morale', 60) or 60):.0f})")
        rating *= max(0.92, min(1.08, _mf))
    except Exception:
        pass
    return _clamp(rating, 1.0, 100.0), drivers


# ---------------------------------------------------------------------------
# Archetype affinity: which drills stick for which player types
# ---------------------------------------------------------------------------
# Archetype -> practice_type -> multiplier. 1.0 is neutral; >1 the drill
# is in the player's wheelhouse, <1 it barely sticks. Deliberately
# asymmetric: a Sniper CAN learn defense, just slower than shooting.
ARCHETYPE_PRACTICE_AFFINITY: Dict[str, Dict[str, float]] = {
    "Sniper": {"shooting": 1.4, "skating": 1.2, "hockey_iq": 1.15,
               "passing": 1.0, "conditioning": 1.0, "teamwork": 1.0,
               "leadership": 1.0, "faceoffs": 0.95, "defense": 0.8,
               "checking": 0.7},
    "Playmaker": {"passing": 1.4, "hockey_iq": 1.3, "skating": 1.15,
                  "shooting": 1.0, "faceoffs": 1.0, "conditioning": 1.0,
                  "teamwork": 1.1, "leadership": 1.0, "defense": 0.85,
                  "checking": 0.7},
    "Power Forward": {"checking": 1.3, "shooting": 1.2,
                      "conditioning": 1.2, "skating": 1.1, "passing": 1.0,
                      "defense": 1.0, "hockey_iq": 0.9, "teamwork": 1.0,
                      "leadership": 1.05, "faceoffs": 1.0},
    "Two-Way Forward": {"defense": 1.35, "hockey_iq": 1.2,
                        "checking": 1.15, "faceoffs": 1.1,
                        "skating": 1.05, "passing": 1.0, "shooting": 1.0,
                        "conditioning": 1.05, "teamwork": 1.1,
                        "leadership": 1.05},
    "Grinder": {"checking": 1.4, "conditioning": 1.3, "defense": 1.15,
                "skating": 1.05, "faceoffs": 1.0, "teamwork": 1.1,
                "hockey_iq": 0.9, "passing": 0.8, "shooting": 0.75,
                "leadership": 1.0},
    "Skilled Finesse": {"skating": 1.35, "passing": 1.25, "shooting": 1.2,
                        "hockey_iq": 1.1, "conditioning": 1.0,
                        "teamwork": 1.0, "leadership": 1.0,
                        "faceoffs": 0.95, "defense": 0.8, "checking": 0.65},
    "Depth Forward": {"conditioning": 1.2, "checking": 1.15,
                      "defense": 1.15, "teamwork": 1.1, "faceoffs": 1.05,
                      "skating": 1.05, "hockey_iq": 1.0, "passing": 0.9,
                      "shooting": 0.9, "leadership": 1.0},
    "Depth Defenseman": {"defense": 1.25, "checking": 1.15,
                         "conditioning": 1.15, "teamwork": 1.1,
                         "skating": 1.05, "hockey_iq": 1.05,
                         "passing": 0.95, "leadership": 1.0,
                         "shooting": 0.85, "faceoffs": 0.9},
    "Enforcer": {"checking": 1.4, "conditioning": 1.25, "defense": 1.0,
                 "skating": 1.0, "teamwork": 1.0, "leadership": 1.0,
                 "hockey_iq": 0.8, "passing": 0.65, "shooting": 0.65,
                 "faceoffs": 0.8},
    "Offensive Defenseman": {"passing": 1.35, "shooting": 1.25,
                             "skating": 1.2, "hockey_iq": 1.15,
                             "conditioning": 1.0, "defense": 1.0,
                             "teamwork": 1.0, "leadership": 1.0,
                             "faceoffs": 0.9, "checking": 0.85},
    "Defensive Defenseman": {"defense": 1.4, "checking": 1.3,
                             "hockey_iq": 1.15, "skating": 1.05,
                             "conditioning": 1.05, "passing": 0.95,
                             "teamwork": 1.05, "leadership": 1.05,
                             "shooting": 0.8, "faceoffs": 0.9},
    "Two-Way Defenseman": {"defense": 1.25, "hockey_iq": 1.2,
                           "passing": 1.15, "checking": 1.1,
                           "skating": 1.1, "shooting": 1.0,
                           "conditioning": 1.05, "teamwork": 1.05,
                           "leadership": 1.0, "faceoffs": 0.9},
    "Physical Defenseman": {"checking": 1.4, "defense": 1.2,
                            "conditioning": 1.2, "skating": 1.0,
                            "hockey_iq": 0.95, "teamwork": 1.0,
                            "leadership": 1.0, "passing": 0.8,
                            "shooting": 0.85, "faceoffs": 0.85},
    "Puck-Moving Defenseman": {"passing": 1.35, "skating": 1.3,
                               "hockey_iq": 1.2, "defense": 1.0,
                               "shooting": 1.0, "conditioning": 1.0,
                               "teamwork": 1.05, "leadership": 1.0,
                               "checking": 0.85, "faceoffs": 0.9},
    # Goalies train positioning, reads and athleticism; shooting drills
    # are someone else's job.
    "Butterfly Goalie": {"hockey_iq": 1.25, "conditioning": 1.2,
                         "skating": 1.15, "defense": 1.1, "teamwork": 1.0,
                         "leadership": 1.0, "passing": 0.7,
                         "faceoffs": 0.6, "checking": 0.55,
                         "shooting": 0.55},
    "Hybrid Goalie": {"hockey_iq": 1.25, "conditioning": 1.2,
                      "skating": 1.15, "defense": 1.1, "teamwork": 1.0,
                      "leadership": 1.0, "passing": 0.7, "faceoffs": 0.6,
                      "checking": 0.55, "shooting": 0.55},
    "Athletic Goalie": {"conditioning": 1.35, "skating": 1.25,
                        "hockey_iq": 1.1, "defense": 1.1, "teamwork": 1.0,
                        "leadership": 1.0, "passing": 0.7, "faceoffs": 0.6,
                        "checking": 0.55, "shooting": 0.55},
    "Puck-Handling Goalie": {"passing": 1.2, "hockey_iq": 1.25,
                             "conditioning": 1.1, "skating": 1.15,
                             "defense": 1.1, "teamwork": 1.05,
                             "leadership": 1.0, "faceoffs": 0.6,
                             "checking": 0.55, "shooting": 0.55},
    "Backup Goalie": {"hockey_iq": 1.2, "conditioning": 1.2,
                      "skating": 1.15, "defense": 1.1, "teamwork": 1.1,
                      "leadership": 1.0, "passing": 0.7, "faceoffs": 0.6,
                      "checking": 0.55, "shooting": 0.55},
    "Standup Goalie": {"hockey_iq": 1.25, "conditioning": 1.2,
                       "skating": 1.15, "defense": 1.1, "teamwork": 1.0,
                       "leadership": 1.0, "passing": 0.7, "faceoffs": 0.6,
                       "checking": 0.55, "shooting": 0.55},
}


def archetype_affinity(player: Any,
                       practice_type: str) -> Tuple[float, str]:
    """(multiplier 0.5..1.4, one-line why). Unknown archetypes are
    neutral; goalies get the goalie-unfriendly discount on top."""
    ptype = str(practice_type or "").lower()
    try:
        from player_archetypes import get_archetype as _get_arch
        arch = str(_get_arch(player) or "")
    except Exception:
        arch = str(getattr(player, "archetype", "") or "")
    mult = ARCHETYPE_PRACTICE_AFFINITY.get(arch, {}).get(ptype, 1.0)
    if _position_group(player) == "goalie":
        mult *= _GOALIE_MULT.get(ptype, 1.0)
    mult = _clamp(mult, 0.5, 1.4)
    if not arch:
        return mult, ""
    if mult >= 1.2:
        why = f"{arch}: {ptype} is his wheelhouse"
    elif mult >= 1.05:
        why = f"{arch}: takes to {ptype}"
    elif mult <= 0.75:
        why = f"{arch}: {ptype} barely sticks"
    elif mult <= 0.9:
        why = f"{arch}: {ptype} is a slow burn"
    else:
        why = ""
    return round(mult, 3), why


def archetype_loves(player: Any) -> str:
    """The drill this archetype responds to best (for UI hints)."""
    try:
        from player_archetypes import get_archetype as _get_arch
        arch = str(_get_arch(player) or "")
    except Exception:
        arch = ""
    table = ARCHETYPE_PRACTICE_AFFINITY.get(arch)
    if not table:
        return ""
    return max(table, key=table.get)


# ---------------------------------------------------------------------------
# Attitude: coachability, work ethic, morale, determination
# ---------------------------------------------------------------------------
def practice_attitude(player: Any) -> Tuple[float, str, List[str]]:
    """(multiplier 0.6..1.3, label, drivers). A checked-out player goes
    through the motions; an all-in kid squeezes every rep."""
    coachability = _num(player, "coachability", 70)   # 50-90
    work_ethic = _num(player, "work_ethic", 70)       # 50-90
    morale = _num(player, "morale", 70)               # 1-100
    determination = _num(player, "determination", 70)  # 50-90
    # T1 truth-in-display (2026-09-29): adaptability was card-only
    # decoration. A player who absorbs new systems/drills quickly squeezes
    # more out of practice -- a small additive nudge (+/-0.025 on the
    # multiplier), inside the existing 0.6..1.3 clamp. The base formula is
    # untouched.
    adaptability = _num(player, "adaptability", 70)   # 50-90
    # Normalize each to 0..1 around its mid.
    cn = _clamp((coachability - 50) / 40, 0, 1)
    wn = _clamp((work_ethic - 50) / 40, 0, 1)
    mn = _clamp((morale - 1) / 99, 0, 1)
    dn = _clamp((determination - 50) / 40, 0, 1)
    an = _clamp((adaptability - 50) / 40, 0, 1)
    score = 0.35 * cn + 0.30 * wn + 0.20 * mn + 0.15 * dn
    mult = _clamp(0.6 + score * 0.7 + 0.05 * (an - 0.5), 0.6, 1.3)
    drivers = []
    if coachability < 58:
        drivers.append("low coachability: tunes the coach out")
    elif coachability > 80:
        drivers.append("sponge: soaks up coaching")
    if adaptability > 82 and mult > 1.0:
        drivers.append("quick study: picks up new drills fast")
    if work_ethic < 58:
        drivers.append("coasts through reps")
    elif work_ethic > 80:
        drivers.append("first on, last off")
    if morale < 40:
        drivers.append("low morale: going through the motions")
    elif morale > 80:
        drivers.append("flying: brings energy to practice")
    if determination > 82 and mult > 1.0:
        drivers.append("determination carries him through hard skates")
    if score >= 0.75:
        label = "All-in"
    elif score >= 0.55:
        label = "Engaged"
    elif score >= 0.35:
        label = "Going through the motions"
    else:
        label = "Checked out"
    return round(mult, 3), label, drivers


# ---------------------------------------------------------------------------
# Coach x player fit: synergy or friction (reuses the relationship model)
# ---------------------------------------------------------------------------
def practice_fit_factor(coach: Any,
                        player: Any) -> Tuple[float, str, float]:
    """(multiplier 0.8..1.15, label, morale_cost). Wraps
    reputation_system.coach_player_fit: a drill sergeant and a
    needs-freedom skill player grate; a player's coach lifts a fragile
    kid. Bad fits on hard skates cost a little morale."""
    if coach is None:
        return 1.0, "", 0.0
    try:
        import reputation_system as _rs
        fit = float(_rs.coach_player_fit(coach, player))
        try:
            label = str(_rs.player_coach_response(
                player, coach).get("label", ""))
        except Exception:
            label = ""
    except Exception:
        return 1.0, "", 0.0
    mult = _clamp(1.0 + fit * 0.18, 0.8, 1.15)
    morale_cost = 0.0
    if fit <= -0.3:
        tag = "Friction"
        morale_cost = 2.0  # applied by the engine on intense+ sessions
    elif fit >= 0.3:
        tag = "Synergy"
    else:
        tag = "Neutral"
    if label and label not in ("Neutral",):
        tag = f"{tag} ({label.lower()})"
    return round(mult, 3), tag, morale_cost


# ---------------------------------------------------------------------------
# System fit: the club's identity shapes what practice is FOR
# ---------------------------------------------------------------------------
_SYSTEM_DRILLS = {
    "Offensive": {"shooting", "passing", "skating"},
    "Defensive": {"defense", "checking", "hockey_iq"},
    "Balanced": set(),
    "Very Offensive": {"shooting", "passing"},
    "Very Defensive": {"defense", "checking"},
    "Aggressive": {"checking", "conditioning"},
}


def system_practice_fit(team: Any,
                        practice_type: str) -> Tuple[float, str, bool]:
    """(multiplier, label, trains_system). An offensive club drilling
    shooting is training its identity (bonus + tactical familiarity);
    a trap club drilling shooting is just exercise."""
    ptype = str(practice_type or "").lower()
    if team is None:
        return 1.0, "", False
    even = str(getattr(team, "tactic_even_strength", "Balanced") or
               "Balanced")
    pp = str(getattr(team, "tactic_power_play", "") or "")
    pk = str(getattr(team, "tactic_penalty_kill", "") or "")
    drills = set(_SYSTEM_DRILLS.get(even, set()))
    drills |= _SYSTEM_DRILLS.get(pp, set())
    drills |= _SYSTEM_DRILLS.get(pk, set())
    if ptype in drills:
        return 1.12, f"Fits the {even.lower()} system", True
    if even == "Balanced":
        return 1.03, "Balanced system: steady all-round work", False
    return 0.97, f"Outside the {even.lower()} identity", False


# ---------------------------------------------------------------------------
# The full breakdown: one entry point for the practice engine
# ---------------------------------------------------------------------------
def practice_breakdown(team: Any, player: Any,
                       practice_type: str,
                       assignment: str = "nhl") -> Dict[str, Any]:
    """Everything the engine needs, with human-readable reasons.

    Keys: coach, coach_role, coach_rating, coach_drivers, affinity,
    affinity_why, attitude, attitude_label, attitude_drivers, fit,
    fit_label, morale_cost, system, system_label, trains_system,
    fatigue_mult, total_mult, loves, assignment, assignment_mult.

    D8: `assignment` ("nhl" | "ahl" | "overseas") reweights who's
    behind the bench (see session_coach) and applies the documented
    teaching-quality penalty for non-NHL assignments. Defaults to
    "nhl" so every existing caller prices unchanged.
    """
    ptype = str(practice_type or "").lower()
    asg = str(assignment or "nhl").lower()
    asg_mult = assignment_quality(asg)
    coach, role = session_coach(team, player, ptype, assignment=asg) \
        if team is not None else (None, "")
    rating, coach_drivers = coach_drill_rating(coach, player, ptype)
    # D8: non-NHL assignments teach at reduced quality -- the same split
    # the staff system uses for assignment. Applied to the rating before
    # the multiplier conversion so the penalty is visible at every band.
    rating = rating * asg_mult
    # 0-100 rating -> multiplier. 65 (a solid average coach) is 1.0, so a
    # league-average setup reproduces the old flat-trainer tuning; the
    # spread (0.76..1.18) is where staff quality actually matters now.
    coach_mult = _clamp(0.55 + (rating / 100.0) * 0.7, 0.55, 1.25)
    affinity, affinity_why = archetype_affinity(player, ptype)
    if affinity < 1.0 and _position_group(player) == "goalie":
        affinity, affinity_why = 1.0, ""   # he runs the goalies' version
    attitude, attitude_label, attitude_drivers = practice_attitude(player)
    fit, fit_label, morale_cost = practice_fit_factor(coach, player)
    system, system_label, trains_system = system_practice_fit(team, ptype)
    # A motivating coach manages load: slightly cheaper hard skates.
    motivating = _num(coach, "motivating", 50) if coach else 50.0
    fatigue_mult = _clamp(1.10 - motivating / 500.0, 0.90, 1.10)
    # Coach style vs the roster/identity he is training (people_systems):
    # a developer behind a young bench teaches more; the same style in a
    # veteran win-now room teaches less. Bounded x0.92-1.08, neutral
    # without a coach/roster.
    style_fit, style_label, style_reasons = 1.0, "", []
    try:
        from people_systems import coach_training_fit
        _sf = coach_training_fit(coach, team=team, practice_type=ptype)
        style_fit = float(_sf["mult"])
        style_label = str(_sf["label"])
        style_reasons = list(_sf["reasons"])
    except Exception:
        pass
    total = coach_mult * affinity * attitude * fit * system * style_fit
    # Keep the combined swing inside a sane band: coaching is the
    # difference between good and great development, never the whole
    # story (talent and age still dominate). The ceiling matches the old
    # flat-trainer ceiling (1.3 trainer x 1.3 work ethic).
    total = _clamp(total, 0.45, 1.75)
    return {
        "coach": coach,
        "coach_name": _staff_name(coach) if coach else "",
        "coach_role": role,
        "coach_rating": round(rating, 1),
        "coach_mult": round(coach_mult, 3),
        "coach_drivers": coach_drivers,
        "affinity": affinity,
        "affinity_why": affinity_why,
        "attitude": attitude,
        "attitude_label": attitude_label,
        "attitude_drivers": attitude_drivers,
        "fit": fit,
        "fit_label": fit_label,
        "style_fit": round(style_fit, 3),
        "style_fit_label": style_label,
        "style_fit_reasons": style_reasons,
        "morale_cost": morale_cost,
        "system": system,
        "system_label": system_label,
        "trains_system": trains_system,
        "fatigue_mult": round(fatigue_mult, 3),
        "total_mult": round(total, 3),
        "loves": archetype_loves(player),
        "assignment": asg,
        "assignment_mult": round(asg_mult, 3),
    }


def describe_session(breakdown: Dict[str, Any]) -> List[str]:
    """UI-ready 'why this works' lines, most important first."""
    lines: List[str] = []
    try:
        cn = breakdown.get("coach_name", "")
        if cn:
            lines.append(
                f"Run by {cn} ({breakdown.get('coach_role', 'coach')}) "
                f"-- teaches this drill at {breakdown.get('coach_rating', 50):.0f}")
        for d in (breakdown.get("coach_drivers") or [])[:2]:
            lines.append(d[:1].upper() + d[1:])
        aw = breakdown.get("affinity_why", "")
        if aw:
            lines.append(aw[:1].upper() + aw[1:])
        al = breakdown.get("attitude_label", "")
        if al:
            lines.append(f"Attitude: {al}")
        for d in (breakdown.get("attitude_drivers") or [])[:2]:
            lines.append(d[:1].upper() + d[1:])
        fl = breakdown.get("fit_label", "")
        if fl and not fl.startswith("Neutral"):
            lines.append(f"Coach fit: {fl}")
        sfl = breakdown.get("style_fit_label", "")
        if sfl and sfl != "Workable fit":
            lines.append(f"Style/training fit: {sfl}")
            for _r in (breakdown.get("style_fit_reasons") or [])[:1]:
                lines.append(_r)
        sl = breakdown.get("system_label", "")
        if sl:
            lines.append(sl)
        # D8: say the quiet part -- non-NHL assignments develop slower.
        try:
            _am = float(breakdown.get("assignment_mult", 1.0) or 1.0)
            _aa = str(breakdown.get("assignment", "nhl") or "nhl")
            if _am < 1.0:
                _an = "AHL program" if _aa == "ahl" else "junior/college/Euro program"
                lines.append(
                    f"{_an} teaching quality x{_am:.2f} -- "
                    f"development runs slower away from the NHL bench.")
        except Exception:
            pass
    except Exception:
        pass
    return lines
