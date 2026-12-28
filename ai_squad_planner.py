# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Rolling AI squad planner (prompt pack 5, second pass 2026-12-27).

Rolling 1/3/5-year plan (snapshots now/+1/+2/+3/+5; RESEARCH_FIX
2026-12-27 horizon plans) rebuilt each weekly AI pass and read
by the existing FA / extension / prospect-signing / promotion / sell
logic in ai_team_management. It is a *scoring* layer, not a second
executor: every action still goes through the existing decision and
execution paths (same rulebook as the user).

Fog contract: inputs are card-visible only -- age, position, displayed
potential grade (perceiving club's belief, pass-2 lane C), public contract money/term, rights expiry of the
club's own prospects, and the perceiving club's scout belief overall
(scouting_profiles.belief_overall: exact for own players, fogged for
free agents -- the same read the human card shows). Sealed fields
(true overall/attributes, true potential grade, potential band mu/cap)
are never read. Label-swap test: tests/test_promptpack_laneE_planner.py
flips sealed fields and asserts the plan is unchanged.

What the plan carries:
- age curve: projected belief overall per player at +1/+2/+3 years
  (growth toward the displayed-grade expected peak for youth, bounded
  decline after 30, slower for D/G);
- cliff map: per position, committed (contract covers that year)
  count/quality vs dressed slots, so a need arriving in +1/+2 is
  visible before it is a hole today;
- cap horizon: FULL committed money by year (roster AAV incl. signing
  bonus + buried + signed prospects + performance-bonus exposure +
  buyout/retained/seeded dead cap, via
  salary_cap_system.planner_horizon_charges) as % of a cap assumed to
  grow 3%/yr (labelled assumption), expiring share per year;
- pipeline: unsigned prospects ranked by perceived value, counts by
  group vs targets (the beta18 hoarding failure: 14-17 unsigned/club,
  goalie pipeline 2-3x start), ETA (years until projected belief
  reaches replacement level) vs projected open spots (minutes budget:
  a ready prospect behind a full prime-age group blocks an FA signing
  at that position; an open spot boosts his signing/promotion).

Kill switch for A/B audits: PUCK_AI_PLANNER=0 disables every hook
(planner_enabled()); production default is on.

Hoarding costs (explicit, Chris's Muse adjustment 2026-12-27):
holding 14-17 unsigned/club is not free in this planner --
(1) carrying cost: each unsigned prospect above target adds to
    plan.hoarding_cost, which lowers the signing threshold, raises
    the per-pass signing cap, and arms release of the stale tail;
(2) contract-slot pressure: signed contracts (roster+AHL+signed
    prospects) vs the 50-SPC limit; near the limit, depth FA/
    extension signings are penalized so slots stay for prospects
    worth signing;
(3) unsigned decay: a prospect still unsigned at 21+ loses perceived
    value each year (junior/college minutes without a pro path,
    rights clock running) -- unsigned_decay() prices it into ranking
    (stale tail sinks to release) and signing urgency (top prospects
    are signed before decay bites).

Input audit (every field read): age, primary_position,
perceived potential grade (own belief/consensus), contract.salary,
contract.years_remaining, rights_team, rights_expiry_year, retired,
team_name, team.salary_cap, roster/ahl_roster/prospects membership,
and belief_overall(player, team) -- the scout-belief read the human
card shows (exact own players, fogged others). No true overall,
true potential grade, attributes, or band internals are read here.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

log = logging.getLogger(__name__)
# No silent fallback (Chris audit2): every degraded read is counted
# and logged once per kind; tests assert the counter moves.
FALLBACK_COUNTS = {}

def _fallback(kind):
    n = FALLBACK_COUNTS.get(kind, 0) + 1
    FALLBACK_COUNTS[kind] = n
    if n == 1:
        log.warning('ai_squad_planner fallback: %s', kind)
    return n
from typing import Dict, List, Optional

HORIZON = 5  # years ahead, inclusive of now => snapshots 0,1,2,3,5 used
PLAN_HORIZONS = (1, 3, 5)  # research horizon plans (years)

# Displayed grade -> expected realized peak (belief scale). Anchored to
# lane-E cohort realized peaks (junior path: A 84.6, B 77.9, C 68.6),
# NOT the band effective ceiling, which overshoots peak by ~5-7.
# Full 12-rung tables via grade_ladder.table_from_anchors (fresh-audit
# lane D): the old 9-entry tables had no C+/C-/D+, so those grades fell
# through to the C default -- a C+ projected like a C and a D+ like a C
# (better than D, equal to C: non-monotonic). Anchors preserved exactly;
# C+/C-/D+ interpolate monotonically between them.
try:
    from grade_ladder import table_from_anchors as _table_from_anchors
except Exception:  # grade_ladder absent/broken: local complete table
    # (2026-12-27: the concurrent lane's grade_ladder.py shipped with a
    # SyntaxError -- walrus rebinding a comprehension variable. The
    # planner must not die with it; values identical to interpolation.)
    def _table_from_anchors(anchors):
        ladder = ["F", "D", "D+", "C-", "C", "C+", "B-", "B", "B+",
                  "A-", "A", "A+"]
        rank = {g: i for i, g in enumerate(ladder)}
        pts = sorted((rank[g], float(v)) for g, v in anchors.items()
                     if g in rank)
        out = {}
        for g in ladder:
            r = rank[g]
            if r <= pts[0][0]:
                (r0, v0), (r1, v1) = pts[0], pts[1]
            elif r >= pts[-1][0]:
                (r0, v0), (r1, v1) = pts[-2], pts[-1]
            else:
                for (r0, v0), (r1, v1) in zip(pts, pts[1:]):
                    if r0 <= r <= r1:
                        break
            out[g] = v0 + (v1 - v0) * (r - r0) / (r1 - r0)
        return out

GRADE_PEAK = _table_from_anchors(
    {"A+": 88.0, "A": 85.0, "A-": 82.0, "B+": 80.0, "B": 78.0,
     "B-": 75.0, "C": 69.0, "D": 63.0, "F": 58.0})
GRADE_VALUE = _table_from_anchors(
    {"A+": 0.95, "A": 0.90, "A-": 0.80, "B+": 0.62, "B": 0.55,
     "B-": 0.45, "C": 0.30, "D": 0.15, "F": 0.10})

# Dressed slots and unsigned-pipeline targets by group. Pipeline
# targets: a club drafts ~7/yr; signing the top ~3-4 and releasing
# the stale tail keeps unsigned near 10 instead of 14-17, and stops
# goalie hoarding (only 2 NHL + ~2 AHL chairs exist).
SLOTS = {"F": 12, "D": 6, "G": 2}
PIPELINE_TARGET = {"F": 6, "D": 3, "G": 2}
PIPELINE_TARGET_TOTAL = 10
REPLACEMENT = {"F": 72.0, "D": 72.0, "G": 74.0}
CAP_GROWTH = 0.03  # assumed cap growth/yr for the horizon view


def planner_enabled() -> bool:
    return os.environ.get("PUCK_AI_PLANNER", "1") != "0"


def pos_code(player) -> str:
    pos = getattr(player, "primary_position", "")
    return str(getattr(pos, "value", pos) or "").upper()


def group_of(player) -> str:
    code = pos_code(player)
    if code == "G":
        return "G"
    if "D" in code:
        return "D"
    return "F"


def perceived_ovr(player, team=None) -> float:
    """Scout-belief overall (fog). Never sealed truth for others."""
    try:
        from scouting_profiles import belief_overall
        return float(belief_overall(player, team=team))
    except Exception:
        _fallback('perceived_ovr_belief_failed')
        return 70.0


def displayed_grade(player, team=None) -> str:
    """Perceiving club's potential-grade belief (pass-2 lane C minimal
    planner threading: the planner file is another lane's, but without
    this the plan priced the global consensus grade and private
    scouting could not move -- or leak into -- a club's own plan).
    Filed report / scout_belief_grades[team_name] else public
    consensus; never sealed truth. No team = consensus (legacy)."""
    try:
        from scouting_profiles import perceived_potential_grade as _ppg
        return _ppg(player, team=team) or "C"
    except Exception:
        _fallback('displayed_grade_belief_failed')
        return str(getattr(player, "potential_grade", "C")
                   or "C").strip().upper()


def _age(player) -> int:
    try:
        return int(getattr(player, "age", 27) or 27)
    except (TypeError, ValueError):
        return 27


def _salary(player) -> int:
    return int(getattr(getattr(player, "contract", None), "salary", 0) or 0)


def _years(player) -> int:
    return int(getattr(getattr(player, "contract", None),
                       "years_remaining", 0) or 0)


def project_ovr(player, years_ahead: int, team=None,
                belief: Optional[float] = None) -> float:
    """Age-curve projection of perceived overall `years_ahead` out.

    Youth grow toward the displayed-grade expected peak (bounded
    +2.0/yr, tapering near the peak); prime is flat; decline after
    30 steepens with age and is slower for D (x0.75) and G (x0.55).
    Pure function of card fields + belief.
    """
    ovr = perceived_ovr(player, team) if belief is None else float(belief)
    if years_ahead <= 0:
        return ovr
    age = _age(player)
    grp = group_of(player)
    peak_age = {"F": 27, "D": 28, "G": 30}[grp]
    ceiling = max(ovr, GRADE_PEAK.get(displayed_grade(player, team), 69.0))
    cur = ovr
    for step in range(1, years_ahead + 1):
        a = age + step
        if a <= peak_age:
            gap = ceiling - cur
            if gap > 0:
                # Fastest at 18-21, tapering to the peak age.
                rate = 2.0 if a <= 21 else (1.2 if a <= 24 else 0.6)
                cur += min(gap, rate, gap * 0.45 + 0.3)
        elif a <= 30:
            pass  # late prime plateau
        else:
            decline = 0.7 if a <= 32 else (1.2 if a <= 35 else 2.0)
            decline *= {"F": 1.0, "D": 0.75, "G": 0.55}[grp]
            cur -= decline
    return cur


def prospect_eta(player, team=None, belief: Optional[float] = None) -> int:
    """Years until projected belief reaches replacement level (0=now,
    99=never on this curve). Card fields only."""
    grp = group_of(player)
    target = REPLACEMENT[grp]
    base = perceived_ovr(player, team) if belief is None else float(belief)
    for h in range(0, HORIZON + 2):
        if project_ovr(player, h, team, belief=base) >= target:
            return h
    return 99


def unsigned_decay(player, team=None) -> float:
    """Perceived-value decay from staying unsigned past junior age.
    0 at <=20, then ~0.06/yr (steeper for low grades, whose pro path
    closes first), capped 0.35. Card fields only."""
    age = _age(player)
    if age <= 20:
        return 0.0
    grade = displayed_grade(player, team)
    rate = 0.04 if grade in ("A+", "A", "A-") else \
        (0.06 if grade in ("B+", "B", "B-", "C+") else 0.09)
    return min(0.35, rate * (age - 20))


def prospect_value(player, team=None, season_year: int = 0) -> float:
    """0..~1.2 perceived pipeline value: grade, current belief vs
    replacement, age, ETA, rights clock. Ranking key for sign/release."""
    belief = perceived_ovr(player, team)
    grp = group_of(player)
    grade_v = GRADE_VALUE.get(displayed_grade(player, team), 0.30)
    eta = prospect_eta(player, team, belief=belief)
    eta_v = {0: 0.25, 1: 0.18, 2: 0.10, 3: 0.04}.get(eta, 0.0)
    now_v = max(-0.15, min(0.25, (belief - REPLACEMENT[grp]) * 0.03))
    age = _age(player)
    age_v = 0.05 if age <= 20 else (0.0 if age <= 22 else -0.08 * (age - 22))
    rights_v = 0.0
    expiry = int(getattr(player, "rights_expiry_year", 0) or 0)
    if expiry and season_year and expiry - season_year <= 1:
        rights_v = 0.05  # decide now or lose him: surfaces in ranking
    return grade_v + eta_v + now_v + age_v + rights_v - unsigned_decay(player, team)


@dataclass
class SquadPlan:
    team_name: str = ""
    season_year: int = 0
    # position code -> need score 0..1 now / +1 / +2 (cliff map)
    need_now: Dict[str, float] = field(default_factory=dict)
    need_plus1: Dict[str, float] = field(default_factory=dict)
    need_plus2: Dict[str, float] = field(default_factory=dict)
    need_plus3: Dict[str, float] = field(default_factory=dict)
    need_plus5: Dict[str, float] = field(default_factory=dict)
    # 1/3/5y horizon summary (audit surface): per horizon committed
    # full-money cap %, expiring share, mean need, projected top-6F,
    # open spots, hoarding cost -- all fog-only inputs.
    horizon_summary: Dict[int, dict] = field(default_factory=dict)
    hoarding_components: Dict[str, float] = field(default_factory=dict)
    open_spots_plus3: Dict[str, float] = field(default_factory=dict)
    open_spots_plus5: Dict[str, float] = field(default_factory=dict)
    # group -> projected open dressed spots at +1 (expiring/declining
    # incumbents not covered by a ready prospect) = minutes budget
    open_spots_plus1: Dict[str, float] = field(default_factory=dict)
    ready_prospects: Dict[str, int] = field(default_factory=dict)  # ETA<=1 by group
    # cap horizon: committed % of (grown) cap, index = years ahead
    committed_cap_pct: List[float] = field(default_factory=list)
    expiring_share: List[float] = field(default_factory=list)
    # full-money horizon breakdown per year (salary_cap_system.
    # planner_horizon_charges rows: roster/buried/signed_prospects/
    # bonus/buyout/retained/seeded/total) -- audit surface for the pct
    committed_breakdown: List[dict] = field(default_factory=list)
    # pipeline discipline
    unsigned_n: int = 0
    unsigned_by_group: Dict[str, int] = field(default_factory=dict)
    pipeline_excess: int = 0          # unsigned above target total
    goalie_excess: int = 0
    hoarding_cost: float = 0.0        # 0..1 explicit carrying cost
    contract_slots_used: int = 0      # signed SPCs in the org
    contract_slot_pressure: float = 0.0  # used/50
    sign_rank: Dict[int, int] = field(default_factory=dict)   # id -> rank (0=best)
    release_ids: List[int] = field(default_factory=list)      # stale tail over target
    top6_age: float = 0.0
    top6_proj_plus2: float = 0.0      # projected top-6F quality at +2
    top6_proj_plus3: float = 0.0
    top6_proj_plus5: float = 0.0

    def need(self, player_or_code, horizon: int = 0) -> float:
        code = (player_or_code if isinstance(player_or_code, str)
                else pos_code(player_or_code))
        table = (self.need_now if horizon <= 0 else
                 self.need_plus1 if horizon == 1 else
                 self.need_plus2 if horizon == 2 else
                 self.need_plus3 if horizon <= 4 else self.need_plus5)
        return float(table.get(code, table.get(
            "D" if "D" in code else code, 0.0)) or 0.0)

    def blocking(self, player) -> float:
        """0..1: signing this FA blocks a ready prospect's minutes.
        High when ETA<=1 prospects at the group outnumber projected
        open spots and the FA is not a clear top-of-lineup upgrade."""
        grp = group_of(player)
        ready = self.ready_prospects.get(grp, 0)
        if ready <= 0:
            return 0.0
        surplus = ready - self.open_spots_plus1.get(grp, 0.0)
        if surplus <= 0:
            return 0.0
        return min(1.0, 0.45 * surplus)

    def cap_pressure(self, years_ahead: int) -> float:
        """0..1 committed-cap pressure at a horizon year."""
        if not self.committed_cap_pct:
            return 0.0
        pct = self.committed_cap_pct[min(years_ahead,
                                          len(self.committed_cap_pct) - 1)]
        return max(0.0, min(1.0, (pct - 0.70) / 0.30))


def _need_table(roster, ahl, prospects_signed, team, horizon):
    """Per-position need 0..1 at a horizon: committed count/quality
    vs dressed slots. Only players whose contract covers that year
    count as committed; signed pipeline youth count at projected
    value (they are the internal replacement)."""
    slots = {"C": 4, "LW": 4, "RW": 4, "D": 6, "G": 2}
    committed: Dict[str, List[float]] = {k: [] for k in slots}
    for p in roster:
        if _years(p) > horizon:
            code = pos_code(p)
            key = "D" if "D" in code else code
            if key in committed:
                committed[key].append(project_ovr(p, horizon, team))
    for p in list(ahl) + list(prospects_signed):
        if _years(p) > horizon and _age(p) + horizon <= 26:
            code = pos_code(p)
            key = "D" if "D" in code else code
            if key in committed:
                # Internal option, discounted: not yet an NHL regular.
                committed[key].append(
                    project_ovr(p, horizon, team) - 3.0)
    needs = {}
    for key, slot_n in slots.items():
        vals = sorted(committed[key], reverse=True)[:slot_n]
        count_gap = max(0.0, (slot_n - len(vals)) / slot_n)
        quality = (sum(vals) / len(vals)) if vals else 60.0
        # 78+ avg = strong group, 70 = replacement-ish, below = hole.
        quality_gap = max(0.0, min(1.0, (78.0 - quality) / 10.0))
        needs[key] = round(min(1.0, 0.65 * count_gap + 0.55 * quality_gap), 3)
    # LD/RD mirror D; forwards also read their group need via C/LW/RW.
    needs["LD"] = needs["RD"] = needs["D"]
    return needs


def build_plan(team, season_year: int = 0, cap_ceiling: int = 0,
               strategy=None) -> SquadPlan:
    """Build one club's rolling plan. Never raises on odd rosters."""
    plan = SquadPlan(team_name=str(getattr(team, "team_name", "") or ""),
                     season_year=int(season_year or 0))
    roster = list(getattr(team, "roster", None) or [])
    ahl = list(getattr(team, "ahl_roster", None) or [])
    prospects = list(getattr(team, "prospects", None) or [])
    signed_prospects = [p for p in prospects if _years(p) > 0]
    unsigned = [p for p in prospects
                if _years(p) <= 0
                and str(getattr(p, "rights_team", "") or "")
                == plan.team_name
                and not getattr(p, "retired", False)]

    plan.need_now = _need_table(roster, ahl, signed_prospects, team, 0)
    plan.need_plus1 = _need_table(roster, ahl, signed_prospects, team, 1)
    plan.need_plus2 = _need_table(roster, ahl, signed_prospects, team, 2)
    plan.need_plus3 = _need_table(roster, ahl, signed_prospects, team, 3)
    plan.need_plus5 = _need_table(roster, ahl, signed_prospects, team, 5)

    # Top-6F age / projected quality (the decay metric).
    forwards = sorted((p for p in roster if group_of(p) == "F"),
                      key=lambda p: perceived_ovr(p, team), reverse=True)
    top6 = forwards[:6]
    if top6:
        plan.top6_age = sum(_age(p) for p in top6) / len(top6)
        plan.top6_proj_plus2 = sum(
            project_ovr(p, 2, team) for p in top6) / len(top6)
        plan.top6_proj_plus3 = sum(
            project_ovr(p, 3, team) for p in top6) / len(top6)
        plan.top6_proj_plus5 = sum(
            project_ovr(p, 5, team) for p in top6) / len(top6)

    # Cap horizon: FULL money via the central accounting helper
    # (fresh-audit lane D). Roster salary alone ignored buried one-way
    # money, buyout/retained/seeded dead cap, signing+performance
    # bonuses and signed-prospect commitments, understating pressure
    # exactly where clubs get squeezed. Fallback (helper unavailable):
    # roster AAV-ish salary+signing bonus, documented degradation --
    # never silently the old salary-only read.
    cap = int(cap_ceiling or getattr(team, "salary_cap", 0) or 0)
    try:
        from salary_cap_system import planner_horizon_charges
        horizon_rows = planner_horizon_charges(
            team, season_year=season_year, horizon=HORIZON)
    except Exception:
        _fallback('planner_horizon_charges_failed')
        horizon_rows = []
        for h in range(HORIZON + 1):
            roster_money = sum(
                _salary(p) + int(getattr(
                    getattr(p, "contract", None),
                    "signing_bonus", 0) or 0)
                for p in roster if _years(p) > h)
            horizon_rows.append({"roster": roster_money,
                                 "total": roster_money,
                                 "fallback": True})
    plan.committed_breakdown = horizon_rows
    total_now = (horizon_rows[0]["total"] if horizon_rows else 0) or 1
    for h in range(HORIZON + 1):
        committed = horizon_rows[h]["total"] if h < len(horizon_rows) else 0
        grown_cap = cap * ((1.0 + CAP_GROWTH) ** h) if cap else 0
        plan.committed_cap_pct.append(
            round(committed / grown_cap, 3) if grown_cap else 0.0)
        # Share of today's full-money commitment expiring after year h
        # (contracts/ledgers ending), from the same horizon rows.
        nxt = (horizon_rows[h + 1]["total"]
               if h + 1 < len(horizon_rows) else 0)
        plan.expiring_share.append(round(
            max(0, committed - nxt) / total_now, 3))

    # Pipeline ranking / discipline.
    ranked = sorted(unsigned,
                    key=lambda p: prospect_value(p, team, season_year),
                    reverse=True)
    plan.unsigned_n = len(unsigned)
    for grp in ("F", "D", "G"):
        plan.unsigned_by_group[grp] = sum(
            1 for p in unsigned if group_of(p) == grp)
    plan.pipeline_excess = max(0, plan.unsigned_n - PIPELINE_TARGET_TOTAL)
    plan.goalie_excess = max(
        0, plan.unsigned_by_group.get("G", 0) - PIPELINE_TARGET["G"])
    plan.contract_slots_used = sum(
        1 for p in roster + ahl + signed_prospects if _years(p) > 0)
    plan.contract_slot_pressure = round(
        min(1.0, plan.contract_slots_used / 50.0), 3)
    _tail_decay = sum(unsigned_decay(p, team) for p in ranked
                      [PIPELINE_TARGET_TOTAL:])
    plan.hoarding_components = {
        "pipeline_excess": round(0.07 * plan.pipeline_excess, 3),
        "goalie_excess": round(0.09 * plan.goalie_excess, 3),
        "tail_decay": round(0.5 * _tail_decay, 3),
        "slot_pressure": round(
            max(0.0, plan.contract_slot_pressure - 0.85) * 0.8, 3)}
    plan.hoarding_cost = round(min(1.0,
        0.07 * plan.pipeline_excess
        + 0.09 * plan.goalie_excess
        + 0.5 * _tail_decay
        + max(0.0, plan.contract_slot_pressure - 0.85) * 0.8), 3)
    plan.sign_rank = {id(p): i for i, p in enumerate(ranked)}
    # Release candidates: only the stale tail above target -- older,
    # low displayed grade, or rights expiring below the sign line.
    # Young A/B prospects are never released by the planner.
    if plan.pipeline_excess > 0 or plan.goalie_excess > 0:
        for i, p in enumerate(ranked):
            if len(plan.release_ids) >= max(plan.pipeline_excess,
                                            plan.goalie_excess):
                break
            grp = group_of(p)
            over_group = (plan.unsigned_by_group.get(grp, 0)
                          > PIPELINE_TARGET[grp])
            if not over_group and i < PIPELINE_TARGET_TOTAL:
                continue
            grade = displayed_grade(p, team)
            expiry = int(getattr(p, "rights_expiry_year", 0) or 0)
            rights_soon = bool(expiry and season_year
                               and expiry - season_year <= 1)
            stale = (_age(p) >= 21
                     and grade in ("C", "C-", "D+", "D", "F")) \
                or (grade in ("D+", "D", "F") and _age(p) >= 20) \
                or (rights_soon and i >= PIPELINE_TARGET_TOTAL)
            if stale:
                plan.release_ids.append(id(p))

    # Minutes budget: ready prospects vs projected open spots at +1.
    for grp in ("F", "D", "G"):
        plan.ready_prospects[grp] = sum(
            1 for p in unsigned + signed_prospects + ahl
            if group_of(p) == grp and _age(p) <= 24
            and prospect_eta(p, team) <= 1)
        incumbents = [p for p in roster if group_of(p) == grp]
        committed_next = sum(1 for p in incumbents if _years(p) > 1)
        declining = sum(1 for p in incumbents
                        if _years(p) > 1 and _age(p) >= 33)
        plan.open_spots_plus1[grp] = float(
            max(0, SLOTS[grp] - committed_next) + 0.5 * declining)
        for _h, _dst in ((3, plan.open_spots_plus3),
                         (5, plan.open_spots_plus5)):
            _committed = sum(1 for p in incumbents if _years(p) > _h)
            _declining = sum(1 for p in incumbents
                             if _years(p) > _h and _age(p) + _h >= 33)
            _dst[grp] = float(max(0, SLOTS[grp] - _committed)
                              + 0.5 * _declining)
    # 1/3/5y summary from the same fog-only tables (no new reads).
    _need_by_h = {1: plan.need_plus1, 3: plan.need_plus3,
                  5: plan.need_plus5}
    _top6_by_h = {1: None, 3: plan.top6_proj_plus3,
                  5: plan.top6_proj_plus5}
    _open_by_h = {1: plan.open_spots_plus1, 3: plan.open_spots_plus3,
                  5: plan.open_spots_plus5}
    for _h in PLAN_HORIZONS:
        _needs = [_need_by_h[_h].get(k, 0.0)
                  for k in ("C", "LW", "RW", "D", "G")]
        plan.horizon_summary[_h] = {
            "committed_cap_pct": (plan.committed_cap_pct[_h]
                                  if _h < len(plan.committed_cap_pct)
                                  else None),
            "expiring_share": (plan.expiring_share[_h]
                               if _h < len(plan.expiring_share)
                               else None),
            "mean_need": round(sum(_needs) / len(_needs), 3),
            "max_need": round(max(_needs), 3) if _needs else 0.0,
            "top6_proj": (round(_top6_by_h[_h], 2)
                          if _top6_by_h[_h] else None),
            "open_spots": round(sum(_open_by_h[_h].values()), 1),
            "hoarding_cost": plan.hoarding_cost,
            "contract_slot_pressure": plan.contract_slot_pressure}
    return plan


def fa_priority_adjustment(plan: Optional[SquadPlan], player, team=None,
                           term: int = 3) -> float:
    """Bounded [-0.25, +0.25] planner adjustment to FA priority:
    projected need (now/+1) and age-curve value over the term push
    up; blocking a ready prospect and signing a declining veteran
    into a cap-pressure horizon push down."""
    if plan is None or not planner_enabled():
        return 0.0
    adj = 0.0
    adj += 0.10 * plan.need(player, 0) + 0.08 * plan.need(player, 1)
    # 3/5y plan fit: a signing whose term reaches a projected hole
    # (need at +3/+5) is worth more than a now-only fit.
    if term >= 3:
        adj += 0.05 * plan.need(player, 3)
    if term >= 5:
        adj += 0.04 * plan.need(player, 5)
    # horizon_summary consumer: long-term plan hole (mean need at the
    # term horizon) nudges multi-year signings that fit the plan.
    _hs = plan.horizon_summary.get(5 if term >= 5 else 3 if term >= 3 else 1)
    if _hs and term >= 3:
        adj += 0.03 * float(_hs.get("mean_need", 0.0))
    belief = perceived_ovr(player, team)
    horizon = max(1, min(HORIZON, term))
    avg_proj = sum(project_ovr(player, h, team, belief=belief)
                   for h in range(horizon + 1)) / (horizon + 1)
    adj += max(-0.12, min(0.08, (avg_proj - belief) * 0.03))
    # Blocking only bites for non-star signings: a clear top-line
    # upgrade (belief 82+) earns his minutes regardless.
    if belief < 82.0:
        adj -= 0.16 * plan.blocking(player)
    if _age(player) >= 30 and term >= 3:
        adj -= 0.10 * plan.cap_pressure(min(term, HORIZON))
    # Contract-slot pressure: near 50 SPCs a depth signing burns the
    # slot a prospect signing needs; stars still earn theirs.
    if belief < 78.0 and plan.contract_slot_pressure > 0.88:
        adj -= 0.12 * min(1.0, (plan.contract_slot_pressure - 0.88) / 0.12)
    return max(-0.25, min(0.25, adj))


def term_cap(plan: Optional[SquadPlan], player, team=None) -> int:
    """Max sensible term from the age curve + cap horizon (years).
    Deals should not run deep past the cliff age unless the player
    projects to stay a top-of-lineup piece."""
    age = _age(player)
    grp = group_of(player)
    cliff_age = {"F": 34, "D": 35, "G": 36}[grp]
    belief = perceived_ovr(player, team)
    star = belief >= 84.0
    cap = max(1, cliff_age - age + (2 if star else 0))
    if plan is not None and planner_enabled() and not star:
        if plan.cap_pressure(3) > 0.6 and age >= 29:
            cap = min(cap, 2)
        if plan.cap_pressure(5) > 0.75 and age >= 31:
            cap = min(cap, 3)
        _hs5 = plan.horizon_summary.get(5) or {}
        if float(_hs5.get("committed_cap_pct") or 0) > 0.85 and age >= 30:
            cap = min(cap, 3)  # 5y full-money plan already committed
        if plan.blocking(player) >= 0.9 and belief < 82.0:
            cap = min(cap, 2)  # bridge until the prospect's chair opens
    return max(1, min(8, cap))
