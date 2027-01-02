"""Positional hockey-sense rules for Puck Dynasty (beta17 lane D).

Clean-room design: standard coaching concepts (forecheck shapes, coverage
systems, breakout structure) expressed as original code. No EHM code, assets
or text. EHM is used only as a framework reference: tactics are per-phase
biases on a spatial engine, and player tendencies/attributes decide how well
a skater executes the shape.

Why this module exists
----------------------
beta16 ``spatial_hockey_engine.py`` moves agents toward fixed role/lane
anchors chosen by a coarse phase, and never reads ``tactics.py`` -- so every
team skates the same shape whatever system the coach picked, F1/F2/F3 are
"nearest / second-nearest", there is no pinch read, no gap control, no
weak-side job, no net-front assignment, and no PP/PK shape. Worse, its
defensive phases are inverted (see qa_beta17_laneD/POSITIONAL_HOCKEY_REPORT.md
section 2): with the opponent's puck deep in your end the defencemen anchor
at your blue line, and on the forecheck they anchor at the opponent's goal
line. That inversion is most of what reads as "no hockey sense".

This module is the fix, kept separate so lane A can integrate it into the
engine without a merge fight. It is pure and deterministic: no engine import,
no globals mutated, randomness only through a caller-supplied ``rng``.

Coordinate frames
-----------------
World frame matches the engine: centre-origin feet, ``x`` in [-100, 100],
``y`` in [-42.5, 42.5], nets at x = +/-89, blue lines at x = +/-25.

All hockey logic runs in an *attack-relative* frame ``(u, v)`` for the team
being planned: ``u = dir * x`` (own net -89, own blue -25, centre 0,
attacking blue +25, attacking net +89) and ``v = dir * y`` (positive v is
the team's left when facing the attack). ``dir`` is +1 for a team attacking
+x, -1 otherwise. Anchors are returned in both frames so the engine can use
world ``(x, y)`` directly and tests can assert in ``(u, v)``.

Integration sketch for lane A (engine side, ~30 lines)
------------------------------------------------------
    from positional_rules import plan_team, normalize_systems
    systems = {side: normalize_systems(team_tactics(team)) ...}  # once/game
    # each decision tick (or every step; it is O(5v5) arithmetic):
    plan = plan_team(direction=self._dir(side), skaters=self.on_ice(side),
                     opponents=self.on_ice(other), puck=puck_view,
                     systems=systems[side], situation=situation,
                     prev=self._prev_plan.get(side))
    for a in self.on_ice(side):
        asg = plan.assignments[a.pid]
        a.job, a.tx, a.ty = asg.job, asg.x, asg.y   # carrier keeps own tx
    # goalie: plan.goalie.x / .y / .depth / .post
    # D pinch: plan.pinch[pid].action in {"pinch", "hold", "retreat"}

``skaters`` items may be engine ``Agent`` objects (``pid/role/x/y/vx/vy``
plus ``player`` for attributes), plain dicts, or ``SkaterView``. Attribute
lookup tries the skater, then ``skater.player``, then ``skater.attrs``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

__all__ = [
    "NET_U", "BLUE_U", "BOARDS_V", "HOUSE", "SLOT",
    "SkaterView", "PuckView", "Situation", "TeamSystems", "Assignment",
    "GoaliePlan", "PinchDecision", "Option", "TeamPlan",
    "normalize_systems", "classify_phase", "plan_team", "faceoff_plan",
    "pinch_decision", "gap_target", "breakout_options", "carrier_options",
    "goalie_target", "sense_profile", "apply_sense_error",
    "spacing_metrics", "validate_shape", "strong_side",
]

# ---------------------------------------------------------------------------
# Rink constants (attack-relative feet). Goal lines sit 11 ft off the end
# boards; blue lines are 64 ft from the goal lines, i.e. 25 ft from centre.
# ---------------------------------------------------------------------------
NET_U = 89.0            # attacking net; own net is -NET_U
BLUE_U = 25.0           # attacking blue line; own blue is -BLUE_U
BOARDS_V = 42.5
HASH_V = 22.0           # faceoff hash-mark lane (approx)
BOARDS_LANE_V = 33.0    # winger-on-the-boards lane: stick on the wall
POINT_V = 19.0          # defenceman point lane in the OZ
# "The house": the home-plate area every coverage protects first.
HOUSE = (-89.0, -64.0, 13.0)   # (u_min, u_max, half_width) in own-end frame
SLOT = (74.0, 10.0)             # (u, half_width) of the attacking slot

FORWARD_ROLES = ("LW", "C", "RW")
DEFENCE_ROLES = ("LD", "RD")


def _clamp(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else hi if x > hi else x


def _dist(ax: float, ay: float, bx: float, by: float) -> float:
    return math.hypot(ax - bx, ay - by)


def _seg_dist(px: float, py: float, x1: float, y1: float,
              x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    if l2 <= 1e-9:
        return _dist(px, py, x1, y1)
    t = _clamp(((px - x1) * dx + (py - y1) * dy) / l2, 0.0, 1.0)
    return _dist(px, py, x1 + t * dx, y1 + t * dy)


# ---------------------------------------------------------------------------
# Views / inputs
# ---------------------------------------------------------------------------

@dataclass
class SkaterView:
    pid: Any
    role: str                       # LW C RW LD RD G (XF = extra forward 6v5)
    x: float = 0.0
    y: float = 0.0
    vx: float = 0.0
    vy: float = 0.0
    attrs: Dict[str, float] = field(default_factory=dict)
    player: Any = None              # optional back-reference for attr lookup


@dataclass
class PuckView:
    x: float = 0.0
    y: float = 0.0
    vx: float = 0.0
    vy: float = 0.0
    possession: str = "loose"       # "us" | "them" | "loose" | "faceoff"
    carrier_pid: Any = None
    possession_age: float = 99.0    # seconds since possession last changed


@dataclass
class Situation:
    score_diff: int = 0             # from the planned team's perspective
    clock: float = 1200.0           # seconds left in period
    period: int = 1
    manpower: int = 0               # +1 power play, -1 penalty kill, 0 even
    goalie_pulled_us: bool = False
    goalie_pulled_them: bool = False
    aggression: float = 1.0         # coach forecheck slider, ~0.5..1.6


@dataclass
class TeamSystems:
    """One choice per phase, using the tactics.py catalog keys.

    Unknown / missing values fall back to the modern defaults, so a partial
    dict from an old save still produces a sane shape.
    """
    forecheck: str = "forecheck_122"        # forecheck_122 | forecheck_212_swarm
    neutral_zone: str = "nz_regroup"        # nz_trap_131 | nz_regroup | nz_counterpress
    dzone: str = "dz_hybrid"                # dz_hybrid | dz_box | dz_slide_match | dz_zone
    ozone: str = "oz_cycle"                 # oz_cycle | oz_flow | oz_rush | oz_netfront | oz_micro
    breakout: str = "bo_controlled"         # bo_controlled | bo_stretch | bo_direct
    pp: str = "one_three_one"               # one_three_one | umbrella | overload | net_crash
    pk: str = "diamond"                     # diamond | passive_box | wedge_plus_one | aggressive_swarm


_ALIASES = {
    "1-2-2": "forecheck_122", "122": "forecheck_122",
    "2-1-2": "forecheck_212_swarm", "212": "forecheck_212_swarm",
    "swarm": "forecheck_212_swarm",
    "1-3-1": "nz_trap_131", "131": "nz_trap_131", "trap": "nz_trap_131",
    "regroup": "nz_regroup", "counterpress": "nz_counterpress",
    "box+1": "dz_box", "box_plus_one": "dz_box", "box": "dz_box",
    "man": "dz_slide_match", "man_to_man": "dz_slide_match",
    "hybrid": "dz_hybrid", "zone": "dz_zone",
    "cycle": "oz_cycle", "flow": "oz_flow", "rush": "oz_rush",
    "netfront": "oz_netfront", "net_front": "oz_netfront",
    "micro": "oz_micro",
    "controlled": "bo_controlled", "stretch": "bo_stretch",
    "direct": "bo_direct", "chip": "bo_direct",
}


def normalize_systems(raw: Any) -> TeamSystems:
    """Accept a tactics.py ``team_tactics()`` dict, a TeamSystems, a loose
    dict with alias values ("1-2-2", "box+1", ...), or None."""
    if isinstance(raw, TeamSystems):
        return raw
    out = TeamSystems()
    if not isinstance(raw, dict):
        return out
    for key in ("forecheck", "neutral_zone", "dzone", "ozone",
                "breakout", "pp", "pk"):
        v = raw.get(key)
        if isinstance(v, str) and v:
            setattr(out, key, _ALIASES.get(v.strip().lower(), v))
    return out


# ---------------------------------------------------------------------------
# Attribute access + hockey-sense profile
# ---------------------------------------------------------------------------

def _attr(sk: Any, *names: str, default: float = 70.0) -> float:
    sources = [sk, getattr(sk, "player", None), getattr(sk, "attrs", None)]
    for src in sources:
        if src is None:
            continue
        for n in names:
            v = src.get(n) if isinstance(src, dict) else getattr(src, n, None)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                return float(v)
    return default


def sense_profile(sk: Any) -> Dict[str, float]:
    """How well this skater executes a shape, from real attribute names.

    Returns multipliers/errors the engine can apply so hockey sense is a
    player property, not a team constant: a low-IQ winger drifts puck-side
    and arrives late; an elite reader holds the weak side and pinches on
    time. All values are bounded and centred near a 70-rated skater.
    """
    iq = _attr(sk, "hockey_iq", "anticipation", "decision_making")
    antic = _attr(sk, "anticipation", "hockey_iq")
    dpos = _attr(sk, "defensive_positioning", "positioning",
                 "defensive_awareness")
    opos = _attr(sk, "offensive_positioning", "positioning",
                 "offensive_awareness", "off_the_puck")
    work = _attr(sk, "work_rate", "forechecking")
    aggr = _attr(sk, "aggressiveness", "hitting_tendency", default=50.0)
    sense = 0.45 * iq + 0.30 * antic + 0.25 * (0.5 * dpos + 0.5 * opos)
    return {
        "sense": sense,
        # ft of anchor error (1 sigma) before the skater corrects
        "anchor_sigma_ft": _clamp(7.5 - (sense - 50.0) * 0.11, 1.2, 8.0),
        # seconds late recognising a phase change / rotation trigger
        "reaction_lag_s": _clamp(1.15 - (sense - 50.0) * 0.016, 0.15, 1.2),
        # 0..1 pull toward the puck when the job is weak-side discipline
        "puck_side_drift": _clamp(0.55 - (sense - 50.0) * 0.011, 0.0, 0.6),
        # pinch threshold shift: aggressive + smart pinches earlier
        "pinch_bias": _clamp((aggr - 50.0) * 0.004 + (sense - 70.0) * 0.003,
                             -0.25, 0.25),
        # backcheck / forecheck arrival effort
        "effort": _clamp(0.82 + (work - 50.0) * 0.005, 0.8, 1.12),
        "gap_quality": _clamp(0.75 + (dpos - 50.0) * 0.008, 0.7, 1.2),
    }


def apply_sense_error(u: float, v: float, profile: Dict[str, float],
                      puck_u: float, puck_v: float, rng: Any,
                      weak_side_job: bool = False) -> Tuple[float, float]:
    """Perturb an anchor by the skater's sense profile (deterministic given
    the caller's rng). Weak-side jobs additionally drift puck-side for
    low-sense skaters -- the 'bees to honey' failure, as an attribute."""
    sigma = profile.get("anchor_sigma_ft", 3.0)
    if rng is not None and sigma > 0:
        u += rng.gauss(0.0, sigma)
        v += rng.gauss(0.0, sigma)
    if weak_side_job:
        drift = profile.get("puck_side_drift", 0.0)
        v += (puck_v - v) * drift * 0.55
        u += (puck_u - u) * drift * 0.25
    return u, _clamp(v, -BOARDS_V + 2.0, BOARDS_V - 2.0)


# ---------------------------------------------------------------------------
# Phase classification
# ---------------------------------------------------------------------------

def strong_side(puck_v: float) -> float:
    """+1.0 when the puck is on the team's left, else -1.0."""
    return 1.0 if puck_v >= 0 else -1.0


def classify_phase(puck_u: float, possession: str, puck_vu: float = 0.0,
                   possession_age: float = 99.0, manpower: int = 0) -> str:
    """Name the game state from the planned team's perspective.

    ``puck_vu`` is puck velocity in the attack frame (positive = moving
    toward the attacking net). The distinctions that matter positionally:
    entry vs established OZ, rush vs set NZ defence, the first seconds
    after a turnover (backcheck), and special-teams shapes.
    """
    if possession == "faceoff":
        return "faceoff"
    if possession == "loose":
        return "loose"
    if possession == "us":
        if manpower > 0 and puck_u > BLUE_U:
            return "pp_oz"
        if puck_u < -BLUE_U:
            return "breakout"
        if puck_u <= BLUE_U:
            if puck_vu < -9.0:
                return "regroup"          # carrier skating it back to reload
            if puck_vu > 13.0:
                return "rush_attack"
            return "neutral_attack"
        if possession_age < 1.5 or (possession_age < 3.5 and puck_vu > 8.0):
            return "oz_entry"
        return "oz_established"
    # possession == "them"
    if manpower < 0 and puck_u < -BLUE_U:
        return "pk_dz"
    if puck_u > BLUE_U:
        return "forecheck"
    if puck_u >= -BLUE_U:
        if possession_age < 2.5:
            return "backcheck"            # just turned it over: sprint home
        if puck_vu < -13.0:
            return "rush_defend"
        return "neutral_defend"
    return "dz_coverage"


# ---------------------------------------------------------------------------
# Plan outputs
# ---------------------------------------------------------------------------

@dataclass
class Assignment:
    pid: Any
    role: str
    job: str                # F1/F2/F3, net_front, point_strong, cover, ...
    u: float                # anchor, attack frame
    v: float
    x: float                # anchor, world frame (engine-ready)
    y: float
    priority: float = 1.0   # steering urgency 0..1.3 (speed factor hint)
    face_puck: bool = True  # body/stick orientation hint for the renderer
    cover_pid: Any = None   # opponent this skater is responsible for (man/box)
    note: str = ""


@dataclass
class GoaliePlan:
    u: float
    v: float
    x: float
    y: float
    depth: float            # ft out from the goal line toward the puck
    post: str = ""          # "", "left", "right" when sealed to a post
    play_puck: str = "hold"  # hold | set_for_d | play_up_boards | freeze
    note: str = ""


@dataclass
class PinchDecision:
    action: str             # "pinch" | "hold" | "retreat"
    score: float            # 0..1, higher = pinch is more right
    reasons: List[str] = field(default_factory=list)


@dataclass
class Option:
    name: str
    score: float            # higher is better; comparable within one call
    target_u: float = 0.0
    target_v: float = 0.0
    receiver_pid: Any = None
    note: str = ""


@dataclass
class TeamPlan:
    phase: str
    strong: float                       # +1 puck on left, -1 on right
    assignments: Dict[Any, Assignment] = field(default_factory=dict)
    goalie: Optional[GoaliePlan] = None
    pinch: Dict[Any, PinchDecision] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)

    def job_of(self, pid: Any) -> str:
        a = self.assignments.get(pid)
        return a.job if a else ""


# ---------------------------------------------------------------------------
# Internal helpers: normalise skater input into attack-frame records
# ---------------------------------------------------------------------------

@dataclass
class _Rec:
    pid: Any
    role: str
    u: float
    v: float
    vu: float
    vv: float
    raw: Any
    sense: Dict[str, float] = field(default_factory=dict)

    @property
    def is_forward(self) -> bool:
        return self.role in FORWARD_ROLES or self.role == "XF"

    @property
    def is_defence(self) -> bool:
        return self.role in DEFENCE_ROLES

    def arrival(self, tu: float, tv: float) -> float:
        """Seconds to reach a spot: distance over skating speed, with a
        small penalty for having to turn back against current velocity.
        This -- not raw distance -- is how F1/F2/F3 are really decided."""
        speed = 15.0 + _attr(self.raw, "skating", "speed") * 0.16
        speed *= self.sense.get("effort", 1.0)
        d = _dist(self.u, self.v, tu, tv)
        if d > 1.0:
            along = ((tu - self.u) * self.vu + (tv - self.v) * self.vv) / d
            d -= _clamp(along, -8.0, 10.0) * 0.45   # momentum helps/hurts
        return max(0.05, d) / max(8.0, speed)


def _records(skaters: Iterable[Any], direction: float) -> List[_Rec]:
    out = []
    for sk in skaters or []:
        if isinstance(sk, dict):
            pid = sk.get("pid", sk.get("id"))
            role = str(sk.get("role") or sk.get("primary_position")
                       or sk.get("position") or "C").upper()
            x, y = float(sk.get("x", 0.0)), float(sk.get("y", 0.0))
            vx, vy = float(sk.get("vx", 0.0)), float(sk.get("vy", 0.0))
        else:
            pid = getattr(sk, "pid", getattr(sk, "id", None))
            role = str(getattr(sk, "role", None)
                       or getattr(getattr(sk, "primary_position", None),
                                  "value", None)
                       or getattr(sk, "primary_position", None) or "C").upper()
            x, y = float(getattr(sk, "x", 0.0)), float(getattr(sk, "y", 0.0))
            vx, vy = float(getattr(sk, "vx", 0.0)), float(getattr(sk, "vy", 0.0))
        if role == "D":
            role = "LD"
        if role == "F":
            role = "C"
        rec = _Rec(pid, role, direction * x, direction * y,
                   direction * vx, direction * vy, sk)
        rec.sense = sense_profile(sk)
        out.append(rec)
    return out


# A spot is (job, u, v, eligible_roles_or_None, cover_pid_or_None).
Spot = Tuple[str, float, float, Optional[Tuple[str, ...]], Any]


#: Seconds of skating a man will give up to stay on his own side. Without
#: it the wings (and the pairs) crossed over about half the time.
SIDE_PREF = 0.7


def _own_side(role: str, v: float) -> float:
    """+1 on the role's side of the ice, -1 across it, less near the middle
    (left is +v when attacking)."""
    left = {"LW": 1.0, "LD": 1.0, "RW": -1.0, "RD": -1.0}.get(role, 0.0)
    return left * _clamp(v / 15.0, -1.0, 1.0)


def _assign_spots(recs: List[_Rec], spots: List[Spot],
                  role_bonus: Optional[Dict[Tuple[str, str], float]] = None,
                  prev_jobs: Optional[Dict[Any, str]] = None
                  ) -> Dict[Any, Tuple[str, float, float, Any]]:
    """Greedy minimum-cost matching of skaters to job spots.

    Cost is arrival time, minus a role-fit bonus, minus a hysteresis bonus
    for keeping last tick's job (stops F2/F3 flip-flopping every frame --
    a real rotation trigger, not noise, should change jobs)."""
    role_bonus = role_bonus or {}
    prev_jobs = prev_jobs or {}
    pairs = []
    for r in recs:
        for job, su, sv, roles, _cover in spots:
            if roles is not None and r.role not in roles:
                continue
            cost = r.arrival(su, sv)
            cost -= role_bonus.get((r.role, job), 0.0)
            cost -= SIDE_PREF * _own_side(r.role, sv)
            if prev_jobs.get(r.pid) == job:
                cost -= 0.55
            pairs.append((cost, r.pid, job, su, sv, _cover))
    pairs.sort(key=lambda p: p[0])
    used_r, used_j, out = set(), set(), {}
    for _cost, pid, job, su, sv, cover in pairs:
        if pid in used_r or job in used_j:
            continue
        used_r.add(pid)
        used_j.add(job)
        out[pid] = (job, su, sv, cover)
    # Anyone left over (more skaters than spots, e.g. 6v5) takes the last
    # spot's neighbourhood as a second net-front / high support.
    if spots:
        job, su, sv = spots[-1][0], spots[-1][1], spots[-1][2]
        k = 0
        for r in recs:
            if r.pid not in out:
                k += 1
                out[r.pid] = (job + f"_{k+1}", su - 6.0 * k,
                              -sv * 0.4 + (9.0 if k % 2 else -9.0), None)
    return out


# ---------------------------------------------------------------------------
# Shape tables. Every spot is (job, u, v, eligible_roles, cover_pid).
# F = forwards, D = defencemen. Strong side s = sign of puck v.
# ---------------------------------------------------------------------------
_F = FORWARD_ROLES + ("XF",)
_D = DEFENCE_ROLES
_ALL = _F + _D

_PRIORITY = {
    "F1": 1.25, "chase": 1.3, "backcheck_middle": 1.3, "backcheck_weak": 1.2,
    "pressure_plus1": 1.2, "carrier": 1.1, "F2": 1.1, "gap_strong": 1.1,
    "net_front": 0.9, "point_strong": 0.85, "point_weak": 0.8,
    "weak_side": 0.9, "F3_high": 0.95, "goalie": 1.0,
    "stretch_cover": 1.2,
}


def _sp(job, u, v, roles=_ALL, cover=None):
    return (job, float(u), _clamp(float(v), -BOARDS_V + 2.5, BOARDS_V - 2.5),
            roles, cover)


def _dz_spots(systems: TeamSystems, pu: float, pv: float, s: float,
              opps: List[_Rec], manpower: int) -> List[Spot]:
    """Defensive-zone coverage. The house is protected first in every
    system; systems differ in how much they chase outside it."""
    low = pu < -74.0            # puck below the goal line / deep corner
    if systems.dzone == "dz_box" or manpower < 0:
        # Box-plus-one: four protect the house, the +1 (strong winger by
        # arrival) pressures the puck. Weak winger collapses to the slot.
        return [
            _sp("pressure_plus1", pu + 7, pv - s * 5, _F),
            _sp("box_strong_d", -82, s * 9, _D),
            _sp("box_weak_d", -83, -s * 7, _D),
            _sp("box_centre", -70, s * 5, _F),
            _sp("box_weak_wing", -63, -s * 13, _F),
        ]
    if systems.dzone in ("dz_slide_match", "dz_hybrid") and opps:
        # Man / hybrid: track checks goal-side. Defencemen take the two
        # lowest opposing forwards, centre the middle forward, wingers
        # the points. Hybrid keeps the weak side in zone instead.
        opp_f = sorted([o for o in opps if o.is_forward and o.u < -34],
                       key=lambda o: o.u)
        opp_d = sorted([o for o in opps if o.is_defence and o.u < -20],
                       key=lambda o: o.u)
        spots: List[Spot] = []
        jobs_d = ["man_low_1", "man_low_2"]
        for i, o in enumerate(opp_f[:2]):
            gu, gv = _goal_side(o.u, o.v, 4.5)
            # A defenceman never follows his check above the hash marks
            # in hybrid; slide-and-match will, but not past the top of
            # the circles -- the house outranks the man.
            cap = -58.0 if systems.dzone == "dz_hybrid" else -50.0
            spots.append(_sp(jobs_d[i], min(gu, cap), gv, _D, cover=o.pid))
        if len(opp_f) > 2:
            o = opp_f[2]
            gu, gv = _goal_side(o.u, o.v, 5.0)
            if systems.dzone == "dz_hybrid" and o.v * s < 0:
                spots.append(_sp("house_centre", -71, s * 3, _F))
            else:
                spots.append(_sp("man_centre", min(gu, -48.0), gv, _F,
                                 cover=o.pid))
        for i, o in enumerate(opp_d[:2]):
            if systems.dzone == "dz_hybrid" and o.v * s < 0:
                spots.append(_sp("weak_side_slot" if not i else
                                 "weak_side_slot_2", -60 + 8 * i,
                                 -s * 12, _F))
            else:
                gu, gv = _goal_side(o.u, o.v, 7.0)
                spots.append(_sp(f"man_point_{i+1}", max(gu, -46), gv, _F,
                                 cover=o.pid))
        if len(opp_f) < 2:
            pass                # checks not in zone yet: hybrid shape below
        else:
            if len(spots) < 5:  # opponent short / missing data: fill house
                spots.append(_sp("net_front_d", -84, -s * 4, _D))
            return spots[:5]
    if systems.dzone == "dz_zone":
        # Pure zone: five areas, shift as a unit with the puck, never chase
        # a check out of your area. Wings own the points, C owns the house.
        shift = pv * 0.35
        return [
            _sp("zone_strong_d", -79, s * 15 + shift * 0.4, _D),
            _sp("zone_weak_d", -83, -s * 6 + shift * 0.3, _D),
            _sp("zone_centre", -70, shift, _F),
            _sp("zone_strong_wing", -40, s * 24, _F),
            _sp("zone_weak_wing", -47, -s * 18, _F),
        ]
    # Hybrid default (also the fallback when opponent positions are unknown):
    # strong D engages low, weak D net-front box-out, C low support in the
    # house, strong winger half-wall/point, weak winger slot shade.
    return [
        _sp("strong_d_low", -80 if low else -76, s * (19 if low else 15), _D),
        _sp("net_front_d", -84, -s * 4, _D),
        _sp("house_centre", -71, s * 5, _F),
        _sp("strong_wing_point", -41, s * 25, _F),
        _sp("weak_side_slot", -59, -s * 13, _F),
    ]


def _goal_side(u: float, v: float, gap: float) -> Tuple[float, float]:
    """Point `gap` ft from an opponent toward our net (-89, 0): the
    defensive side of the check, stick in the lane to the slot."""
    du, dv = -NET_U - u, 0.0 - v
    d = math.hypot(du, dv) or 1.0
    return u + du / d * gap, v + dv / d * gap


def _forecheck_spots(systems: TeamSystems, pu: float, pv: float, s: float,
                     sit: Situation) -> List[Spot]:
    """Opponent has it deep in their end. F1 angles inside-out (target is
    the middle-side shoulder, forcing the carrier to the wall -- steering
    straight at the puck is how F1 gets walked)."""
    aggr = sit.aggression
    if systems.neutral_zone == "nz_trap_131" \
            and systems.forecheck != "forecheck_212_swarm" \
            and sit.manpower >= 0 and not sit.goalie_pulled_us:
        # A trap club doesn't chase a controlled breakout: one man steers it
        # to a side and the other four are already sitting in the middle.
        return [_sp("F1", max(44.0, pu - 16), pv * 0.45, _F),
                _sp("wall_strong_wing", 12, s * 28, _F),
                _sp("wall_weak_wing", 10, -s * 28, _F),
                _sp("wall_strong_d", 6, s * 5, _D),
                _sp("safety_weak_d", -22, -s * 5, _D)]
    f1 = _sp("F1", pu - 3, pv - s * 6, _F)
    if systems.forecheck == "forecheck_212_swarm":
        # 2-1-2: second hunter deep (net-front / weak post seals the
        # reverse), F3 in the slot, D pinch down the walls.
        return [f1,
                _sp("F2", pu - 11, -s * 13, _F),
                _sp("F3_high", max(47.0, pu - 31), s * 3, _F),
                _sp("pinch_strong_d", max(BLUE_U + 2, pu - 42), s * 29, _D),
                _sp("pinch_weak_d", max(BLUE_U - 7, pu - 58), -s * 18, _D)]
    # 1-2-2 (default): F2 locks the strong wall / second layer, F3 high
    # middle takes away the middle breakout, D hold the line staggered --
    # strong D pinch-ready, weak D shaded middle as the safety.
    depth = 4.0 * (aggr - 1.0)
    # Lane A 4th pass: second layer 24/32 ft back (was 27/36;
    # 20/28 screened too hot, GPG overshoot n=48) --
    # diag4 def possession in the att OZ episode 3.70 s vs att
    # 0.97 s and 548 DZ passes/game: the breakout ping-pongs
    # unpressured until the exit. F2 locks the strong wall in
    # stick range of the outlet, F3 stays high-middle.
    return [f1,
            _sp("F2", pu - 24 + depth, s * 23, _F),
            _sp("F3_high", pu - 32 + depth, -s * 7, _F),
            _sp("point_strong", max(BLUE_U + 5, pu - 48), s * POINT_V, _D),
            _sp("point_weak", max(BLUE_U - 4, pu - 58), -s * 14, _D)]


def _safety_first(systems: TeamSystems, sit: Situation) -> bool:
    """A trap club attacks with two and keeps three back, until it is
    chasing the game in the third."""
    return (systems.neutral_zone == "nz_trap_131"
            and systems.forecheck != "forecheck_212_swarm"
            and sit.manpower == 0 and not sit.goalie_pulled_us
            and not (sit.score_diff < 0 and sit.period >= 3))


def _mark_stretch_man(spots: List[Spot], opps: List[_Rec]) -> List[Spot]:
    """The last defenceman backs up to stay goal-side of a forward who has
    slipped in behind him. Without this a stretch pass was a breakaway."""
    d_spots = [sp for sp in spots if sp[3] == _D]
    deep = min((o for o in opps if o.is_forward), key=lambda o: o.u, default=None)
    if not d_spots or deep is None:
        return spots
    last = min(d_spots, key=lambda sp: sp[1])
    if deep.u > last[1] - 3.0:
        return spots
    return [("stretch_cover", max(-60.0, deep.u - 7.0), deep.v * 0.75, *sp[3:])
            if sp is last else sp for sp in spots]


def _nz_defend_spots(systems: TeamSystems, pu: float, pv: float, s: float,
                     sit: Situation) -> List[Spot]:
    if sit.manpower < 0:
        # PK neutral zone: wedge -- F1 angles, F2 middle, D at our blue.
        return [_sp("F1", pu - 4, pv - s * 6, _F),
                _sp("F2", -8, -s * 6, _F),
                _sp("gap_strong", -27, s * 13, _D),
                _sp("gap_weak", -30, -s * 11, _D)]
    if systems.neutral_zone == "nz_trap_131":
        # 1-3-1: centre angles at the red line, wall of three across the
        # neutral zone (both wingers + strong D stepping up), weak D back
        # middle. The carry dies at the wall; the dump-in is conceded.
        return [_sp("F1", 6, s * 9, _F),
                _sp("wall_strong_wing", -14, s * 27, _F),
                _sp("wall_weak_wing", -16, -s * 24, _F),
                _sp("wall_strong_d", -18, s * 6, _D),
                _sp("safety_weak_d", -42, -s * 6, _D)]
    if systems.neutral_zone == "nz_counterpress":
        # Counter-press: pinch the walls at the breakout's inception.
        return [_sp("F1", pu - 3, pv - s * 6, _F),
                _sp("F2", pu - 14, -s * 24, _F),
                _sp("F3_high", pu - 22, s * 4, _F),
                _sp("step_up_d", pu - 34, s * 15, _D),
                _sp("safety_weak_d", pu - 48, -s * 9, _D)]
    # Default NZ defence mirrors the 1-2-2: F1 angle, F2/F3 second layer,
    # D gap up at our blue line, staggered.
    # Lane A 4th pass: backpressure lanes closer + middle -- F2/F3
    # 20-26 ft behind the puck never threaten the carrier, so the
    # counter-entry is uncontested until the gap D. F3 takes the
    # middle lane goal-side, F2 the strong wall.
    return [_sp("F1", pu - 4, pv - s * 6, _F),
            _sp("F2", pu - 14, s * 18, _F),
            _sp("F3_high", pu - 18, -s * 6, _F),
            _sp("gap_strong", -27, s * 15, _D),
            _sp("gap_weak", -33, -s * 14, _D)]


def _breakout_spots(systems: TeamSystems, pu: float, pv: float, s: float,
                    carrier_role: str) -> List[Spot]:
    """We have it in our end. Wingers on the boards at the hash marks
    (timing, not standing at the blue line), centre low swing support,
    partner D is the reverse / net-front outlet."""
    if systems.breakout == "bo_stretch":
        return [_sp("boards_wing", -50, s * BOARDS_LANE_V, _F),
                _sp("stretch_wing", -20, -s * 26, _F),
                _sp("centre_support", -66, s * 6, _F),
                _sp("partner_d", -80, -s * 16, _D),
                _sp("weak_d_outlet", -66, -s * 28, _D)]
    if systems.breakout == "bo_direct":
        return [_sp("boards_wing", -44, s * BOARDS_LANE_V, _F),
                _sp("boards_wing_weak", -33, -s * 24, _F),
                _sp("centre_support", -56, s * 4, _F),
                _sp("partner_d", -81, -s * 14, _D),
                _sp("weak_d_outlet", -70, -s * 26, _D)]
    # Controlled (default): short support triangle, weak winger cuts to the
    # middle lane so the exit has numbers, not three men on one wall.
    return [_sp("boards_wing", -44, s * BOARDS_LANE_V, _F),
            _sp("middle_wing", -32, -s * 15, _F),
            _sp("centre_support", -60, s * 7, _F),
            _sp("partner_d", -82, -s * 13, _D),
            _sp("weak_d_outlet", -72, -s * 27, _D)]


def _oz_spots(systems: TeamSystems, pu: float, pv: float, s: float,
              entry: bool, sit: Situation) -> List[Spot]:
    """Established OZ / entry. One forward is always high (F3) unless the
    coach has explicitly traded safety for net-front bodies late."""
    if entry:
        # Drive the middle, weak winger to the back post, centre trailer
        # in the slot, D trail to the points (never both below the dots).
        return [_sp("net_drive", 80, -s * 8, _F),
                _sp("slot_trailer", 62, s * 5, _F),
                _sp("weak_side", 74, -s * 28, _F),
                _sp("point_strong", 34, s * POINT_V, _D),
                _sp("point_weak", 30, -s * 16, _D)]
    if systems.ozone == "oz_netfront" or sit.goalie_pulled_us:
        return [_sp("net_front", 83, s * 4, _F),
                _sp("net_front_2", 80, -s * 7, _F),
                _sp("F3_high", 56, 0, _F),
                _sp("point_strong", 32, s * POINT_V, _D),
                _sp("point_weak", 29, -s * 15, _D)]
    if systems.ozone == "oz_flow":
        # Positionless rotation: strong D activates low, a forward (centre
        # by role bonus) covers the vacated point. Rotation emerges from
        # arrival matching, so whoever is closest low goes low.
        return [_sp("low_strong", 77, s * 22, _F),
                _sp("net_front", 82, -s * 5, _F),
                _sp("point_cover", 33, s * POINT_V, _F),
                _sp("activate_d", 70, s * 26, _D),
                _sp("point_weak", 30, -s * 13, _D)]
    if systems.ozone == "oz_micro":
        # Weak-side D activation + slot pop: stretch coverage horizontally.
        return [_sp("low_strong", 76, s * 23, _F),
                _sp("slot_pop", 68, -s * 6, _F),
                _sp("F3_high", 57, s * 8, _F),
                _sp("point_strong", 32, s * POINT_V, _D),
                _sp("activate_weak_d", 64, -s * 27, _D)]
    # Cycle (default) and rush-settled: strong winger low on the cycle,
    # weak winger net-front/backdoor timing, centre slot support who is
    # also the high forward, D points staggered for the low-to-high.
    # Ledger (laneB REPORT2): carrier low-wide had no close outlet
    # (slot_support 15+ ft away, low_strong job 3.6% of samples), so the
    # cycle never started. When the puck is low-wide the high forward
    # becomes the F2 cycle support on the half-wall instead; the strong
    # point shades to the wall to seal the chip exit (crosses |y|~33,
    # point anchor at 19 sealed nothing).
    if pu > 60 and abs(pv) > 16:
        # Lane A 4th pass diag4: OZ att possession 0.97 s/entry,
        # 0.49 passes/entry -- support 16+ ft away never becomes the
        # cycle outlet before the poke/chip. F2 closes to ~12 ft on
        # the half-wall (still the high forward for the counter),
        # strong point seals the wall itself (chip crosses |y|~35;
        # a point at 27 watches it go), weak point shades middle.
        support = _sp("slot_support", max(58.0, min(65.0, pu - 11)),
                      pv * 0.78, _F)  # F2 cycle outlet, still high F
        point_s = _sp("point_strong", 34, s * 32, _D)
    else:
        support = _sp("slot_support", 63, s * 6, _F)
        point_s = _sp("point_strong", 35, s * POINT_V, _D)
    return [_sp("low_strong", 78, s * 26, _F),
            _sp("net_front", 82, -s * 5, _F),
            support,
            point_s,
            _sp("point_weak", 32, -s * 14, _D)]


def _pp_spots(systems: TeamSystems, s: float, pu: float = 60.0,
              pv: float = 0.0) -> List[Spot]:
    if systems.pp == "umbrella":
        return [_sp("pp_point_strong", 34, s * 14, _ALL),
                _sp("pp_point_weak", 34, -s * 14, _ALL),
                _sp("pp_half_wall", 62, s * 27, _ALL),
                _sp("pp_net_front", 83, 0, _ALL),
                _sp("pp_slot", 66, -s * 8, _ALL)]
    if systems.pp == "overload":
        return [_sp("pp_low_strong", 76, s * 24, _ALL),
                _sp("pp_half_wall", 60, s * 28, _ALL),
                _sp("pp_net_front", 83, s * 3, _ALL),
                _sp("pp_slot", 67, -s * 7, _ALL),
                _sp("pp_point", 33, -s * 6, _ALL)]
    if systems.pp == "spread":
        # Two points and two wide men: the kill has to stretch.
        return [_sp("pp_point_strong", 35, s * 18, _ALL),
                _sp("pp_point_weak", 35, -s * 18, _ALL),
                _sp("pp_flank_strong", 64, s * 29, _ALL),
                _sp("pp_slot", 66, -s * 14, _ALL),
                _sp("pp_net_front", 83, 0, _ALL)]
    if systems.pp == "net_crash":
        # Three men at the crease and somebody to get it there.
        return [_sp("pp_qb", 35, s * 9, _ALL),
                _sp("pp_half_wall", 62, s * 26, _ALL),
                _sp("pp_low_strong", 79, s * 13, _ALL),
                _sp("pp_net_front", 84, 0, _ALL),
                _sp("pp_slot", 74, -s * 9, _ALL)]
    if systems.pp == "shoot_first":
        # Everyone in shooting range, one man in the goalie's eyes.
        return [_sp("pp_point_strong", 38, s * 11, _ALL),
                _sp("pp_point_weak", 38, -s * 11, _ALL),
                _sp("pp_flank_strong", 62, s * 21, _ALL),
                _sp("pp_flank_weak", 62, -s * 21, _ALL),
                _sp("pp_net_front", 83, 0, _ALL)]
    if systems.pp == "motion":
        # Nobody stands still: the men turn with the puck. Low, the weak
        # flank cuts to the far post; high, the bumper slides up to help.
        low = max(0.0, min(1.0, (pu - 50.0) / 25.0))
        return [_sp("pp_qb", 34 + 4 * low, s * 12 * low, _ALL),
                _sp("pp_flank_strong", 60 + 6 * low, s * 25, _ALL),
                _sp("pp_flank_weak", 58 + 16 * low, -s * (26 - 15 * low),
                    _ALL),
                _sp("pp_bumper", 62 + 8 * low, s * (6 - 8 * low), _ALL),
                _sp("pp_net_front", 83, s * 4, _ALL)]
    # 1-3-1 power play (default): QB point, two flanks, bumper, net-front.
    # Puck low on a flank: QB shades to that wall -- the PK clear goes up
    # the boards and a centred QB at (35,0) keeps nothing in (ledger:
    # 5.12 PK clears/PP segment, PP OZ time 21%).
    qb_v = s * 12 if pu > 52 else 0.0
    return [_sp("pp_qb", 34, qb_v, _ALL),
            _sp("pp_flank_strong", 63, s * 26, _ALL),
            _sp("pp_flank_weak", 63, -s * 26, _ALL),
            _sp("pp_bumper", 70, 0, _ALL),
            _sp("pp_net_front", 83, s * 3, _ALL)]


def _pk_spots(systems: TeamSystems, pu: float, pv: float, s: float) -> List[Spot]:
    if systems.pk == "passive_box":
        return [_sp("pk_box_strong_f", -58, s * 13, _F),
                _sp("pk_box_weak_f", -58, -s * 13, _F),
                _sp("pk_box_strong_d", -80, s * 9, _D),
                _sp("pk_box_weak_d", -80, -s * 9, _D)]
    if systems.pk == "wedge_plus_one":
        return [_sp("pressure_plus1", pu + 7, pv - s * 5, _F),
                _sp("pk_wedge_f", -64, -s * 10, _F),
                _sp("pk_box_strong_d", -81, s * 8, _D),
                _sp("pk_box_weak_d", -81, -s * 8, _D)]
    if systems.pk == "aggressive_swarm":
        return [_sp("pressure_plus1", pu + 5, pv - s * 4, _F),
                _sp("pk_pressure_2", pu + 16, -s * 16, _F),
                _sp("pk_net_d", -83, s * 5, _D),
                _sp("pk_net_d_2", -83, -s * 6, _D)]
    # Diamond (default): top forward pressures the point, wings take the
    # flanks/bumper lanes, lone D net-front.
    return [_sp("pk_top", -44, pv * 0.5, _F),
            _sp("pk_flank_strong", -64, s * 17, _F),
            _sp("pk_flank_weak", -64, -s * 17, _F),
            _sp("pk_net_d", -83, 0, _D)]


def _shape_spots(phase: str, systems: TeamSystems, pu: float, pv: float,
                 s: float, sit: Situation, opps: List[_Rec],
                 carrier_role: str) -> List[Spot]:
    if phase == "forecheck":
        return _forecheck_spots(systems, pu, pv, s, sit)
    if phase == "dz_coverage":
        return _dz_spots(systems, pu, pv, s, opps, sit.manpower)
    if phase == "pk_dz":
        return _pk_spots(systems, pu, pv, s)
    if phase == "pp_oz":
        return _pp_spots(systems, s, pu, pv)
    if phase == "breakout":
        return _breakout_spots(systems, pu, pv, s, carrier_role)
    if phase in ("oz_established", "oz_entry"):
        return _oz_spots(systems, pu, pv, s, phase == "oz_entry", sit)
    if phase == "neutral_defend":
        return _nz_defend_spots(systems, pu, pv, s, sit)
    if phase == "rush_defend":
        # D gap up (strong D meets the carrier, weak D protects the middle
        # drive), forwards backcheck through the middle to the house --
        # never chase the puck carrier from behind on the wall.
        return [_sp("gap_strong", max(-34.0, pu - 16), pv * 0.72, _D),
                _sp("gap_weak", -62, -s * 7, _D),
                _sp("backcheck_middle", -68, 0, _F),
                _sp("backcheck_weak", -60, -s * 17, _F),
                _sp("backcheck_strong", -52, s * 22, _F)]
    if phase == "backcheck":
        return [_sp("backcheck_middle", -70, 0, _F),
                _sp("backcheck_weak", -62, -s * 16, _F),
                _sp("backcheck_strong", -56, s * 23, _F),
                _sp("gap_strong", -40, s * 12, _D),
                _sp("gap_weak", -52, -s * 9, _D)]
    if phase in ("neutral_attack", "rush_attack", "regroup"):
        # Lanes with width, centre trailing support (the late man is the
        # dangerous man), D trailing 35-45 ft behind the puck. Wingers
        # time the blue line: anchors stay onside until the puck crosses.
        stretch = 8.0 if systems.breakout == "bo_stretch" else 0.0
        base = pu if phase != "regroup" else pu + 26
        # PP entry: support trailers close enough to be the drop pass /
        # second wave (ledger: PP spent 61% of segment time in own DZ;
        # trailers 35-46 ft back left the carrier alone vs the stand).
        pp = sit.manpower > 0
        if _safety_first(systems, sit):
            # Two go, three stay above the puck.
            return [_sp("lane_strong", min(23.0, base + 14), s * 32, _F),
                    _sp("lane_weak", min(14.0, base - 4), -s * 28, _F),
                    _sp("centre_trailer", min(8.0, base - 20), s * 4, _F),
                    _sp("trail_d_strong", base - 38, s * 16, _D),
                    _sp("trail_d_weak", base - 48, -s * 12, _D)]
        return [_sp("lane_strong", min(23.0, base + 16 + stretch), s * 32, _F),
                _sp("lane_weak", min(23.0, base + 12 + stretch), -s * 32, _F),
                # Trailer 9 ft back (was 14): drop-pass second wave
                # and the F3 backpressure man on a turnover; diag4
                # controlled-entry mate max u=-3.4, support never
                # arrives, entries are solo (assists + counter cost).
                _sp("centre_trailer", base - (8 if pp else 11), s * 4, _F),
                _sp("trail_d_strong", base - (27 if pp else 32), s * 17, _D),
                _sp("trail_d_weak", base - (35 if pp else 40), -s * 16, _D)]
    # Loose puck: one chaser (assigned in plan_team) + ONE support lane;
    # everyone else holds ANCHORED structure (house / points / lanes),
    # never puck-relative spots. The old code reused forecheck/DZ/NZ
    # shapes whose anchors track the puck (F2 pu-24, pressure pu+7...),
    # so a loose puck dragged all five skaters toward it -- measured
    # 71% of skaters heading straight at a loose puck (peewee swarm,
    # Caleb footage Dec 29). Anchors below are fixed to net/blue line.
    if pu > BLUE_U:
        # OZ loose: support lane weak-side of the battle, F3 high,
        # D at the points. Nobody else below the dots.
        if systems.neutral_zone == "nz_trap_131" \
                and systems.forecheck != "forecheck_212_swarm" \
                and sit.manpower <= 0 and not sit.goalie_pulled_us:
            # One man on the puck; the rest are on their way to the wall.
            # It costs a trap club second chances and saves it odd-man rushes.
            return [_sp("loose_support", max(32.0, pu - 34), -s * 12, _F),
                    _sp("F3_high", 32, s * 6, _F),
                    _sp("point_strong", 24, s * 22, _D),
                    _sp("point_weak", 14, -s * 12, _D)]
        return [_sp("loose_support", max(38.0, pu - 16), -s * 14, _F),
                _sp("F3_high", 52, s * 4, _F),
                _sp("point_strong", 33, s * POINT_V, _D),
                _sp("point_weak", 30, -s * 14, _D)]
    if pu < -BLUE_U:
        # DZ loose: protect the house, weak slot, net-front D,
        # strong winger ready at the hash marks for the exit.
        return [_sp("house_centre", -71, s * 3, _F),
                _sp("weak_side_slot", -60, -s * 13, _F),
                _sp("net_front_d", -84, -s * 4, _D),
                _sp("strong_d_low", -76, s * 13, _D),
                _sp("strong_wing_point", -42, s * 25, _F)]
    # NZ loose: lanes with width, D gapped at our blue. Support stays
    # onside; the race is chaser vs chaser, not five vs five.
    return [_sp("lane_strong", min(20.0, pu + 8), s * 28, _F),
            _sp("lane_weak", min(16.0, pu + 4), -s * 28, _F),
            _sp("gap_strong", -28, s * 14, _D),
            _sp("gap_weak", -34, -s * 13, _D)]


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def plan_team(direction: float, skaters: Iterable[Any], puck: Any,
              systems: Any = None, situation: Optional[Situation] = None,
              opponents: Optional[Iterable[Any]] = None,
              prev: Optional[TeamPlan] = None, rng: Any = None,
              apply_sense: bool = False) -> TeamPlan:
    """Plan one team's shape for this tick.

    ``direction`` +1 attacks +x (engine "home"), -1 attacks -x.
    ``puck`` is a PuckView or dict with x/y/vx/vy/possession/carrier_pid/
    possession_age; possession is from this team's perspective.
    ``prev`` supplies job hysteresis. With ``apply_sense`` anchors are
    perturbed by each skater's sense profile (needs ``rng``); leave it off
    for coaching diagrams / tests, on for lived-game imperfection.
    """
    sit = situation or Situation()
    sys_ = normalize_systems(systems)
    d = 1.0 if direction >= 0 else -1.0
    if isinstance(puck, dict):
        puck = PuckView(**{k: puck[k] for k in puck
                           if k in PuckView.__dataclass_fields__})
    pu, pv = d * puck.x, d * puck.y
    s = strong_side(pv)
    phase = classify_phase(pu, puck.possession, d * puck.vx,
                           puck.possession_age, sit.manpower)
    recs = _records(skaters, d)
    # A club that sets up in the neutral zone is set as soon as four men are
    # back behind the puck; it doesn't keep sprinting to its own net.
    if phase in ("backcheck", "rush_defend") and abs(pu) <= BLUE_U \
            and sit.manpower >= 0 \
            and sys_.neutral_zone in ("nz_trap_131", "nz_counterpress") \
            and sum(1 for r in recs if r.role != "G" and r.u < pu - 2.0) >= 4:
        phase = "neutral_defend"
    goalie_rec = next((r for r in recs if r.role == "G"), None)
    recs = [r for r in recs if r.role != "G"]
    opps = _records(opponents, d) if opponents else []
    opps = [o for o in opps if o.role != "G"]

    plan = TeamPlan(phase=phase, strong=s)
    carrier = next((r for r in recs if r.pid == puck.carrier_pid), None) \
        if puck.possession == "us" else None
    spots = _shape_spots(phase, sys_, pu, pv, s, sit, opps,
                         carrier.role if carrier else "")
    if pu > BLUE_U and phase in ("forecheck", "loose"):
        spots = _mark_stretch_man(spots, opps)

    # Loose puck: exactly one chaser per team, chosen by arrival time.
    # Everyone else keeps the zone structure -- the anti-bees rule with a
    # hockey reason, not just a separation force.
    chaser = None
    if phase == "loose" and recs:
        chaser = min(recs, key=lambda r: r.arrival(pu, pv))
        taken = {"F1", "pressure_plus1"}
        if chaser.is_defence:
            # He is the low defender; his partner stays at the net.
            taken.add("strong_d_low")
        spots = [sp for sp in spots if sp[0] not in taken]

    if carrier is not None and spots:
        _carrier_jobs = {"low_strong", "net_front", "pp_flank_strong",
                         "pp_flank_weak", "pp_half_wall", "pp_low_strong",
                         "lane_strong", "boards_wing", "net_drive",
                         "slot_pop", "stretch_wing", "pp_qb"}
        cand = [sp for sp in spots if sp[0] in _carrier_jobs]
        if cand:
            nearest = min(cand, key=lambda sp: _dist(sp[1], sp[2], pu, pv))
            if _dist(nearest[1], nearest[2], pu, pv) < 34.0:
                spots = [sp for sp in spots if sp is not nearest]
    workers = [r for r in recs if r is not carrier and r is not chaser]
    prev_jobs = {pid: a.job for pid, a in prev.assignments.items()} if prev else {}
    role_bonus = {("C", "slot_support"): 0.9, ("C", "point_cover"): 1.0,
                  ("C", "centre_support"): 1.3, ("C", "house_centre"): 1.3,
                  ("C", "box_centre"): 1.3, ("C", "F3_high"): 0.5,
                  ("C", "man_centre"): 0.9, ("C", "zone_centre"): 1.3,
                  ("LW", "boards_wing"): 0.25, ("RW", "boards_wing"): 0.25}
    matched = _assign_spots(workers, spots, role_bonus, prev_jobs)

    def emit(rec: _Rec, job: str, u: float, v: float, cover=None,
             note: str = "") -> None:
        # Offside guard: support forwards time the attacking blue line
        # instead of standing in the zone waiting (a turnover and a
        # whistle in real hockey, a visual tell in the sim).
        if (puck.possession == "us" and pu <= BLUE_U and rec.is_forward
                and job != "carrier"):
            u = min(u, BLUE_U + 0.4)  # time the line, don't park behind it
        u = _clamp(u, -97.0, 97.0)
        v = _clamp(v, -BOARDS_V + 2.0, BOARDS_V - 2.0)
        if apply_sense and rng is not None and job != "carrier":
            weak = (v * s < 0) and phase in ("oz_established", "dz_coverage",
                                             "forecheck", "neutral_defend")
            u, v = apply_sense_error(u, v, rec.sense, pu, pv, rng, weak)
        plan.assignments[rec.pid] = Assignment(
            pid=rec.pid, role=rec.role, job=job, u=u, v=v,
            x=d * u, y=d * v, priority=_PRIORITY.get(job, 1.0),
            cover_pid=cover, note=note)

    if carrier is not None:
        emit(carrier, "carrier", carrier.u, carrier.v,
             note="carrier decides via carrier_options()")
    if chaser is not None:
        emit(chaser, "chase", pu + d * puck.vx * 0.22, pv + d * puck.vy * 0.22,
             note="sole chaser; teammates hold structure")
    for rec in workers:
        job, u, v, cover = matched.get(rec.pid, ("support", rec.u, rec.v, None))
        emit(rec, job, u, v, cover=cover)

    # Pinch reads for both defencemen whenever the puck is in the OZ and
    # the opponent might exit up the wall (forecheck / established OZ).
    if phase in ("forecheck", "oz_established", "loose") and pu > BLUE_U - 6:
        f3_cover = any(a.job in ("F3_high", "slot_support", "point_cover",
                                 "cycle_support")
                       and a.u > BLUE_U for a in plan.assignments.values())
        for rec in recs:
            if rec.is_defence:
                plan.pinch[rec.pid] = pinch_decision(
                    rec, pu, pv, sys_, sit, f3_cover=f3_cover,
                    weak_d_middle=any(
                        o.is_defence and o.pid != rec.pid and abs(o.v) < 14
                        for o in recs),
                    puck_controlled=puck.possession != "loose")
    if goalie_rec is not None or not sit.goalie_pulled_us:
        plan.goalie = goalie_target(d, puck, sit)
    return plan


# ---------------------------------------------------------------------------
# Defenceman reads: pinch and gap
# ---------------------------------------------------------------------------

def pinch_decision(d_rec: Any, puck_u: float, puck_v: float,
                   systems: Any = None, situation: Optional[Situation] = None,
                   f3_cover: bool = False, weak_d_middle: bool = False,
                   puck_controlled: bool = True,
                   opp_winger_speed: float = 70.0) -> PinchDecision:
    """Should the strong-side D pinch down the wall, hold the line, or
    retreat? Transparent scoring so coaches/tests can see the reasons.

    The non-negotiables real D are taught: pinch only with F3 cover above
    you, pinch a loose/rimmed puck not a controlled one, never pinch
    late with a lead, always pinch trailing late. ``d_rec`` may be a
    skater view/agent or an internal record; position is read in the
    attack frame if it has u/v, else assumed at the point.
    """
    sit = situation or Situation()
    sys_ = normalize_systems(systems)
    reasons: List[str] = []
    score = 0.42
    du = getattr(d_rec, "u", 32.0)
    dv = getattr(d_rec, "v", strong_side(puck_v) * POINT_V)
    same_side = (dv * puck_v) >= 0
    if not same_side:
        score -= 0.30
        reasons.append("weak-side D: safety first, shade middle")
    if f3_cover:
        score += 0.22
        reasons.append("F3 cover above the pinch")
    else:
        score -= 0.32
        reasons.append("no F3 cover: a beaten pinch is an odd-man rush")
    if weak_d_middle:
        score += 0.08
        reasons.append("partner shaded middle")
    wall = abs(puck_v) > 26.0
    if wall:
        score += 0.13
        reasons.append("puck on the wall: pinch seals the exit lane")
    if not puck_controlled:
        score += 0.16
        reasons.append("loose/rimmed puck: race is winnable")
    else:
        score -= 0.06
        reasons.append("opponent controls it: he can chip past you")
    if puck_u < BLUE_U + 14:
        score -= 0.18
        reasons.append("puck near the blue line: too far to close")
    if sys_.forecheck == "forecheck_212_swarm":
        score += 0.10
        reasons.append("2-1-2 system: D pinch down the walls")
    if sys_.neutral_zone == "nz_trap_131":
        score -= 0.08
        reasons.append("trap team: protect the middle, don't gamble")
    score += 0.10 * (sit.aggression - 1.0)
    late = sit.period >= 3 and sit.clock < 360
    if late and sit.score_diff < 0:
        score += 0.18
        reasons.append("trailing late: pinch to keep the zone")
    if late and sit.score_diff > 0:
        score -= 0.34
        reasons.append("leading late: no odd-man rushes against")
    if sit.manpower > 0:
        score += 0.10
        reasons.append("power play: keep it in")
    if sit.manpower < 0:
        score -= 0.30
        reasons.append("penalty kill: never pinch")
    raw = getattr(d_rec, "raw", d_rec)
    score += sense_profile(raw)["pinch_bias"]
    skate = _attr(raw, "skating", "speed")
    score += _clamp((skate - opp_winger_speed) * 0.004, -0.12, 0.12)
    score = _clamp(score, 0.0, 1.0)
    if sit.manpower < 0:
        score = min(score, 0.35)       # PK: retreat is structural, not a read
    action = "pinch" if score >= 0.62 else "hold" if score >= 0.38 else "retreat"
    return PinchDecision(action=action, score=round(score, 3), reasons=reasons)


def gap_target(carrier_speed_fps: float, puck_u: float,
               d_skating: float = 70.0, carrier_skating: float = 70.0,
               support_behind: bool = True, manpower: int = 0) -> float:
    """Desired gap (ft) between defending D and puck carrier.

    Gap is managed, not fixed: loose through the neutral zone so the D
    can pivot, closing to a stick-length at the defensive blue line so
    the entry is contested, wider when beaten for speed or short-handed.
    Returns the target distance; the anchor is carrier + gap toward net.
    """
    # Base by zone: NZ 15 ft closing to 7 ft at the blue line (u=-25).
    if puck_u > 10:
        gap = 16.0
    elif puck_u > -BLUE_U:
        gap = 16.0 - (10.0 - puck_u) / 35.0 * 9.0
    else:
        gap = 6.5                      # in-zone: stick on puck
    gap += _clamp((carrier_skating - d_skating) * 0.14, -3.0, 4.0)
    gap += _clamp((carrier_speed_fps - 22.0) * 0.22, -2.0, 3.5)
    if not support_behind:
        gap += 3.0                     # no help: don't get walked
    if manpower < 0:
        gap += 2.5
    return round(_clamp(gap, 4.5, 22.0), 2)


# ---------------------------------------------------------------------------
# Puck-carrier reads: breakout + general carrier options
# ---------------------------------------------------------------------------

def _lane_open(u1: float, v1: float, u2: float, v2: float,
               opps: List[_Rec]) -> float:
    """Clearance (ft) of the passing lane to the nearest opponent stick."""
    if not opps:
        return 14.0
    return min(_seg_dist(o.u, o.v, u1, v1, u2, v2) for o in opps)


def breakout_options(direction: float, carrier: Any, teammates: Iterable[Any],
                     opponents: Iterable[Any], systems: Any = None,
                     situation: Optional[Situation] = None) -> List[Option]:
    """Ranked breakout reads for a defenceman (or low centre) with the puck
    in his own end: wheel, reverse, D-to-D, up the boards, centre swing,
    stretch, chip out. Scored by lane openness, receiver openness,
    progression and system preference -- the reads a real D scans in order.
    """
    sit = situation or Situation()
    sys_ = normalize_systems(systems)
    d = 1.0 if direction >= 0 else -1.0
    c = _records([carrier], d)[0]
    mates = [r for r in _records(teammates, d) if r.pid != c.pid]
    opps = _records(opponents, d)
    s = strong_side(c.v)
    pressure = min((_dist(o.u, o.v, c.u, c.v) for o in opps), default=99.0)
    opts: List[Option] = []

    def pass_option(name: str, rec: _Rec, bonus: float, note: str) -> None:
        lane = _lane_open(c.u, c.v, rec.u, rec.v, opps)
        open_ = min((_dist(o.u, o.v, rec.u, rec.v) for o in opps), default=30.0)
        # Progression must dominate: lane+openness saturated the old
        # score (~26 before progression), so reverse/D-to-D reloads
        # beat skating/passing forward and DZ possession became a
        # pass ping-pong (ledger: 721 DZ passes, 1109s DZ carrier
        # possession, PP 61% of segment time in own DZ).
        score = (min(lane, 12.0) * 0.7 + min(open_, 22.0) * 0.3
                 + (rec.u - c.u) * 0.65 + bonus)
        if lane < 3.0:
            score -= 14.0              # into a stick: turnover in the slot
        opts.append(Option(name, round(score, 2), rec.u, rec.v, rec.pid, note))

    partner = next((r for r in mates if r.is_defence), None)
    boards_w = max((r for r in mates if r.is_forward),
                   key=lambda r: r.v * s, default=None)
    centre = next((r for r in mates if r.role == "C"), None)
    weak_w = min((r for r in mates if r.is_forward and r is not boards_w),
                 key=lambda r: r.v * s, default=None)
    if partner is not None:
        behind = partner.u < -76
        pass_option("reverse" if behind else "d_to_d", partner,
                    2.5 if sys_.breakout == "bo_controlled" else 1.0,
                    "partner is the pressure release; scan before the rim")
    if boards_w is not None:
        pass_option("up_boards", boards_w,
                    8.0 if sys_.breakout == "bo_direct" else 7.0,
                    "winger on the hash marks, chip past a pinching D")
    if centre is not None and centre is not boards_w:
        pass_option("centre_swing", centre, 8.5,
                    "low centre swing: exit through the middle with speed")
    if weak_w is not None:
        bonus = 8.0 if sys_.breakout == "bo_stretch" else 5.0
        pass_option("stretch" if weak_w.u > -25 else "weak_side_outlet",
                    weak_w, bonus, "weak side is where the forecheck isn't")
    # Skate it: wheel behind the net / up the weak side when pressure is
    # one-sided; never skate into F1's angle.
    # Skate it out: the breakout carrier previously had no up-ice carry
    # read at all (only wheel behind the net / pass / chip), so DZ
    # possession ping-ponged between outlets until a chip/icing
    # (ledger: 1109-1231s DZ carrier possession, PP 61-66% DZ time).
    ahead = sum(1 for o in opps if o.u > c.u - 4)
    if pressure > 13:
        # Only with time/space: an ungated carry read turned every
        # breakout into a rush (iter3: entries 74/team, NZ 28%).
        carry_score = (6.0 + min(pressure, 18.0) * 0.45 - ahead * 1.8
                       + (3.0 if sit.manpower > 0 else 0.0))
        opts.append(Option("carry_out", round(carry_score, 2),
                           min(0.0, c.u + 45), s * 30.0, None,
                           "skate it out up the wall with support"))
    wheel_score = 5.0 + min(pressure, 20.0) * 0.8
    if sys_.breakout == "bo_controlled":
        wheel_score += 3.0
    opts.append(Option("wheel", round(wheel_score, 2), -84.0, -s * 18.0, None,
                       "skate behind the net, change the side of attack"))
    chip_score = 4.0 + (16.0 if pressure < 8 else 0.0)
    if sys_.breakout == "bo_direct":
        chip_score += 4.0
    opts.append(Option("chip_out", round(chip_score, 2), -6.0, s * 34.0, None,
                       "off the glass and out; concede possession, not a goal"))
    if sit.manpower < 0:
        for o in opts:
            if o.name == "chip_out":
                o.score += 18.0        # PK: clear it, change, reset
    if sit.manpower > 0:
        # PP breakout vs one forechecker: go forward with numbers.
        # Reverse/D-to-D reloads and chips are how a PP dies in its own
        # end (ledger: 61% of PP segment time in DZ).
        for o in opts:
            if o.name in ("up_boards", "centre_swing", "stretch",
                          "weak_side_outlet"):
                o.score += 7.0
            elif o.name in ("reverse", "d_to_d"):
                o.score -= 9.0
            elif o.name == "chip_out":
                o.score -= 12.0
    opts.sort(key=lambda o: -o.score)
    return opts


def carrier_options(direction: float, carrier: Any, teammates: Iterable[Any],
                    opponents: Iterable[Any], systems: Any = None,
                    situation: Optional[Situation] = None) -> List[Option]:
    """Ranked reads for any carrier: shoot / pass (best lane) / carry wide /
    drive middle / dump-in / regroup / delay. This is where dump-ins vs a
    set trap and regroups vs a stacked blue line come from -- decisions
    the beta16 carrier (shoot/pass/carry only) cannot make.
    """
    sit = situation or Situation()
    sys_ = normalize_systems(systems)
    d = 1.0 if direction >= 0 else -1.0
    c = _records([carrier], d)[0]
    mates = [r for r in _records(teammates, d) if r.pid != c.pid]
    opps = _records(opponents, d)
    s = strong_side(c.v)
    pressure = min((_dist(o.u, o.v, c.u, c.v) for o in opps), default=99.0)
    ahead = sum(1 for o in opps if o.u > c.u - 4)     # defenders to beat
    support = sum(1 for m in mates if m.u > c.u - 30)
    opts: List[Option] = []

    dist_net = _dist(c.u, c.v, NET_U, 0.0)
    angle = abs(math.atan2(c.v, max(1.0, NET_U - c.u)))
    if c.u > 30:
        shoot = 34.0 - dist_net * 0.55 - angle * 16.0
        if c.is_defence:
            shoot -= 4.0               # point shot needs traffic
            traffic = sum(1 for m in mates if m.u > 70 and abs(m.v) < 14)
            shoot += min(traffic, 2) * 3.5
        opts.append(Option("shoot", round(shoot, 2), NET_U, 0.0, None,
                           "slot/point quality with traffic accounted"))
    best_pass = None
    for m in mates:
        lane = _lane_open(c.u, c.v, m.u, m.v, opps)
        if lane < 2.5:
            continue
        royal = 9.0 if (c.u > 40 and m.u > 40 and m.v * c.v < 0 and abs(m.v) > 8) else 0.0
        # OZ pass value is retention, not progression: pricing (m.u-c.u)
        # at 0.4/ft made low-to-high -18 and killed the cycle entirely
        # (ledger: 9.5 OZ passes/game vs 721 in DZ, 0.003-0.009
        # low-to-high per entry). Cap the progression term in-zone and
        # price the actual reads: point reset, close cycle outlet,
        # pressure escape; a pass back out of the zone is the OZ-faceoff
        # set-play killer (79% of OZ FO wins exited that way).
        if c.u > BLUE_U:
            prog_term = max(-2.0, (m.u - c.u) * 0.12)
            retain = 0.0
            if m.is_defence and BLUE_U < m.u < 46:
                retain += 5.0          # low-to-high reset / point shot
            if m.u > 54 and _dist(c.u, c.v, m.u, m.v) < 34:
                retain += 5.0          # cycle outlet, keep the shift alive
            if pressure < 9:
                retain += 4.0          # escape the pin before the turnover
            if m.u <= BLUE_U:
                retain -= 16.0 if pressure >= 5 else 6.0
            if sit.manpower > 0:
                retain += 4.0          # PP setup moves puck, not carrier
        else:
            prog_term = (m.u - c.u) * 0.4
            retain = 0.0
        score = (min(lane, 12.0) * 1.1 + prog_term + royal + retain
                 + (6.0 if m.is_defence and c.u > BLUE_U and m.u > BLUE_U
                    else 0.0))
        if best_pass is None or score > best_pass.score:
            best_pass = Option("pass", round(score, 2), m.u, m.v, m.pid,
                               "best lane; royal-road bonus across the slot")
    if best_pass is not None:
        opts.append(best_pass)
    carry = 12.0 + min(pressure, 18.0) * 0.7 - ahead * 2.2 + support * 1.2
    if c.u > 55 and abs(c.v) > 18:
        carry -= 6.0   # already deep-wide: carrying is into the wall pin,
                       # the cycle pass / low-to-high is the read
    if c.u > BLUE_U and pressure < 8:
        carry -= 5.0   # skating into the check vs passing out of it
    if sys_.ozone == "oz_rush":
        carry += 4.0
    opts.append(Option("carry_wide", round(carry, 2),
                       min(84.0, c.u + 42), s * 27.0, None,
                       "wide entry, protect the puck on the wall side"))
    if c.u > 25 and abs(c.v) > 14:
        opts.append(Option("cut_middle", round(carry - 3.0, 2), 76.0, 0.0,
                           None, "cut to the slot once the D backs off"))
    # Dump-in: right answer vs a set trap / stacked line with F support
    # arriving, wrong answer from behind centre (icing) or with no chase.
    if -BLUE_U < c.u < BLUE_U + 18:
        dump = 6.0 + ahead * 3.4 + support * 1.6
        if sys_.breakout == "bo_direct":
            dump += 2.5
        if c.u < 0:
            dump -= 16.0               # icing: free faceoff against
        opts.append(Option("dump_in", round(dump, 2), 88.0, s * 30.0, None,
                           "chip past the pinch, F1/F2 arrive with speed"))
    # Regroup: outnumbered at the line with D support behind = reload,
    # don't force a 1-on-3 entry.
    # Regroup is a read vs a closing stand, not a default: diag4
    # 53 regroups/game from mean u=-6, 42.6/game recycle back into
    # the DZ without an entry. With time/space (pressure > 15) the
    # carry/pass forward is on; reloading then is the loop itself.
    if -BLUE_U < c.u <= BLUE_U + 6 and ahead >= 3 and pressure < 15:
        opts.append(Option("regroup", round(10.0 + ahead * 3.0, 2),
                           c.u - 30, -s * 12.0, None,
                           "drop to trailing D, re-attack with numbers"))
    if c.u > BLUE_U and pressure > 11:
        delay = 9.0 + pressure * 0.4
        if c.u > 55 and abs(c.v) > 18 and pressure <= 14:
            delay -= 4.0  # button-hook stall vs cycle pass when support set
        opts.append(Option("delay", round(delay, 2),
                           c.u, s * 33.0, None,
                           "button-hook on the wall, let support arrive"))
    if -BLUE_U < c.u <= BLUE_U and ahead >= 3 and pressure > 9:
        # NZ button-hook vs a set stand: buy time wide instead of forcing
        # the entry or dumping from centre (NZ dwell, width retained).
        opts.append(Option("delay", round(8.0 + ahead * 2.6, 2),
                           c.u - 6, s * 34.0, None,
                           "NZ delay wide vs set defence, support reloads"))
    opts.sort(key=lambda o: -o.score)
    return opts


# ---------------------------------------------------------------------------
# Goalie: angle, depth, post, puck play
# ---------------------------------------------------------------------------

def goalie_target(direction: float, puck: Any,
                  situation: Optional[Situation] = None) -> GoaliePlan:
    """Goalie anchor on the puck-to-net angle line, depth by puck distance.

    beta16 fixed depth at 4.5 ft and capped lateral tracking at +/-5 ft,
    so the goalie neither challenged point shots nor sealed the post on
    low plays. Real reads: challenge when the puck is high/far, retreat
    as it gets low, seal the post below the goal line, play dump-ins
    only with time and a called outlet.
    """
    sit = situation or Situation()
    d = 1.0 if direction >= 0 else -1.0
    if isinstance(puck, dict):
        puck = PuckView(**{k: puck[k] for k in puck
                           if k in PuckView.__dataclass_fields__})
    pu, pv = d * puck.x, d * puck.y      # own net at u=-89
    dist = _dist(pu, pv, -NET_U, 0.0)
    if pu < -NET_U + 1.0 and abs(pv) < 16.0:
        # Puck behind the net: seal the strong post, track through.
        post_v = 3.2 if pv >= 0 else -3.2
        return GoaliePlan(u=-NET_U + 1.2, v=post_v, x=d * (-NET_U + 1.2),
                          y=d * post_v, depth=1.2,
                          post="left" if pv >= 0 else "right",
                          play_puck="hold",
                          note="post seal, puck behind the net")
    # Depth: challenge far/high pucks, back in as the play gets low.
    if dist > 75:
        depth = 5.5
    elif dist > 45:
        depth = 4.5
    elif dist > 28:
        depth = 3.2
    elif dist > 16:
        depth = 2.2
    else:
        depth = 1.4
    if sit.manpower < 0:
        depth = min(depth, 3.4)          # PK: respect the backdoor pass
    # Lateral: on the angle line from puck to net centre, at chosen depth.
    frac = depth / max(dist, 1.0)
    v = pv * frac
    v = _clamp(v, -4.6, 4.6)
    u = -NET_U + depth
    play = "hold"
    note = "angle + depth by puck distance"
    if puck.possession == "loose" and pu < -NET_U + 14 and abs(pv) < 20:
        play = "set_for_d"
        note = "dump-in: stop it behind the net for the D, call the outlet"
    elif puck.possession == "them" and dist < 12 and abs(pv) > 6:
        play = "freeze"
        note = "puck beside the net with pressure: freeze if reachable"
    return GoaliePlan(u=u, v=v, x=d * u, y=d * v, depth=depth,
                      play_puck=play, note=note)


# ---------------------------------------------------------------------------
# Faceoffs
# ---------------------------------------------------------------------------

def faceoff_plan(direction: float, spot_u: float, spot_v: float,
                 won: Optional[bool] = None) -> List[Spot]:
    """Set positions + first read by zone. ``won`` None = pre-draw shape;
    True/False = the set play / coverage after the draw. Spots are in
    ``(u, v)``, so ``direction`` is not needed; callers still pass it."""
    s = strong_side(spot_v)
    zone = "oz" if spot_u > BLUE_U else "dz" if spot_u < -BLUE_U else "nz"
    if won is None:
        # Wingers on the hash marks (inside man ties up, outside man is
        # the shot/escape lane), D staggered, centre on the dot.
        return [_sp("faceoff_centre", spot_u - 2, spot_v, ("C",)),
                _sp("faceoff_wing_in", spot_u - 7, spot_v + s * 9, _F),
                _sp("faceoff_wing_out", spot_u - 9, spot_v - s * 11, _F),
                _sp("faceoff_d_strong", spot_u - 24, spot_v + s * 13, _D),
                _sp("faceoff_d_weak", spot_u - 27, spot_v - s * 12, _D)]
    if zone == "oz" and won:
        return [_sp("net_front", 83, s * 3, _F),
                _sp("slot_pop", 69, -s * 6, _F),
                _sp("low_strong", 78, s * 23, _F),
                _sp("point_strong", 33, s * POINT_V, _D),
                _sp("point_weak", 30, -s * 13, _D)]
    if zone == "dz" and not won:
        return _dz_spots(TeamSystems(), spot_u, spot_v, s, [], 0)
    if zone == "dz" and won:
        return _breakout_spots(TeamSystems(), spot_u, spot_v, s, "LD")
    # NZ / lost OZ draw: immediate F1 pressure + structure behind it.
    return [_sp("F1", spot_u + 4, spot_v - s * 5, _F),
            _sp("F2", spot_u - 14, s * 18, _F),
            _sp("F3_high", spot_u - 20, -s * 8, _F),
            _sp("gap_strong", spot_u - 36, s * 13, _D),
            _sp("gap_weak", spot_u - 42, -s * 11, _D)]


# ---------------------------------------------------------------------------
# Metrics + shape invariants (for trials / regression gates)
# ---------------------------------------------------------------------------

def spacing_metrics(plan: TeamPlan) -> Dict[str, float]:
    """Spacing/role metrics for one planned shape (anchors, not bodies)."""
    pts = [(a.u, a.v) for a in plan.assignments.values()]
    if len(pts) < 2:
        return {"n": float(len(pts))}
    nn = [min(_dist(u, v, u2, v2) for j, (u2, v2) in enumerate(pts) if j != i)
          for i, (u, v) in enumerate(pts)]
    lanes = {"left": 0, "middle": 0, "right": 0}
    for _u, v in pts:
        lanes["left" if v > 12 else "right" if v < -12 else "middle"] += 1
    weak = sum(1 for a in plan.assignments.values() if a.v * plan.strong < -6)
    return {
        "n": float(len(pts)),
        "mean_nn_ft": round(sum(nn) / len(nn), 2),
        "min_pair_ft": round(min(nn), 2),
        "cluster_frac_lt9ft": round(sum(1 for x in nn if x < 9) / len(nn), 3),
        "lane_left": float(lanes["left"]), "lane_middle": float(lanes["middle"]),
        "lane_right": float(lanes["right"]),
        "weak_side_skaters": float(weak),
        "depth_span_ft": round(max(u for u, _ in pts) - min(u for u, _ in pts), 1),
        "width_span_ft": round(max(v for _, v in pts) - min(v for _, v in pts), 1),
    }


def validate_shape(plan: TeamPlan, puck_u: float) -> List[str]:
    """Hockey invariants a shape must never break. Empty list = sound.
    These are the checks that would have caught the beta16 inversion."""
    bad: List[str] = []
    asg = list(plan.assignments.values())
    jobs = {a.job for a in asg}
    fwd = [a for a in asg if a.role in FORWARD_ROLES + ("XF",)]
    dfc = [a for a in asg if a.role in DEFENCE_ROLES]
    if plan.phase == "dz_coverage":
        if dfc and min(a.u for a in dfc) > -62:
            bad.append("DZ: no defenceman protecting the net front")
        if fwd and min(a.u for a in fwd) > -52:
            bad.append("DZ: centre not low in the house")
        if not any(abs(a.v) < 14 and a.u < -64 for a in asg):
            bad.append("DZ: house (slot) unprotected")
    if plan.phase == "forecheck":
        if dfc and max(a.u for a in dfc) > 62:
            bad.append("forecheck: defenceman below the hash marks by design")
        if not any(a.job == "F3_high" and a.u < puck_u - 12 for a in asg):
            bad.append("forecheck: no F3 high / middle safety")
    if plan.phase == "oz_established":
        if not any(a.u < 66 for a in fwd):
            bad.append("OZ: no high forward (F3) -- turnover is a breakaway")
        if dfc and min(a.u for a in dfc) < BLUE_U - 8:
            bad.append("OZ: both D backed out of the zone")
    if plan.phase == "breakout":
        if not any(abs(a.v) > 28 and a.u < -38 for a in fwd):
            bad.append("breakout: no winger on the boards at the hash marks")
        if not any(a.u < -56 and abs(a.v) < 16 for a in fwd):
            bad.append("breakout: no low centre swing support")
    if plan.phase in ("neutral_defend", "rush_defend", "backcheck"):
        if dfc and max(a.u for a in dfc) > 6:
            bad.append("NZ defence: defenceman caught up ice")
    if plan.phase == "pk_dz" and len(asg) > 4:
        bad.append("PK: more than four skaters in the shape")
    if plan.phase == "pp_oz" and not any(a.u > 78 for a in asg):
        bad.append("PP: nobody at the net front")
    # Universal: four skaters in one lane is a traffic jam, not a system.
    for lane, test in (("left", lambda v: v > 16), ("right", lambda v: v < -16)):
        if sum(1 for a in asg if test(a.v)) >= 4:
            bad.append(f"four skaters stacked in the {lane} lane")
    return bad
