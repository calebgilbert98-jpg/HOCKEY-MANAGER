# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Prospect pipeline world: routes, rights clocks, loans, signing windows.

A small, self-contained model of where a drafted prospect spends the years
before (or instead of) the NHL, and what that choice does to him:

- Routes: ``juniors`` (CHL-style), ``college`` (NCAA-style), ``europe``
  (men's pro leagues) and ``ahl``. Each route has a base development rate,
  an age curve (juniors is the best place on earth for an 18-year-old and
  a dead end for a 21-year-old; the AHL is the reverse), a typical
  ice-time reference, and a default role for a newly drafted prospect
  (top line in juniors, buried on the fourth line in Europe).
- Ice-time / role quality multiplies development. A prospect can be
  described by role name (``scratch`` .. ``star``) or by minutes per game,
  converted against the route's reference minutes.
- Rights expiry clocks by route at draft time: juniors 2 seasons,
  college 4, europe 4 (AHL 2 as a fallback -- see scope notes). The clock
  is fixed by the route the prospect was drafted out of; changing route
  or going on loan does NOT reset or extend it. An unsigned prospect whose
  clock runs out becomes a UFA and his rights holder loses him.
- Loans to ``europe`` or ``ahl`` for a fixed number of seasons, after
  which the prospect returns to his home route automatically. The classic
  use: a signed prospect buried as an AHL scratch develops faster playing
  top-line minutes on loan in Europe than he does watching from the press
  box, even though the AHL's base rate is higher.
- Signing decision windows: every unsigned rights-held prospect has a
  window that opens at the draft and closes when his clock expires, with
  an urgency state (``open`` / ``closing_soon`` / ``final_season`` /
  ``expired`` / ``signed``) so a UI or AI GM can surface "sign him this
  year or lose him" decisions.

Determinism: ``advance_season(seed=...)`` is fully deterministic for a
given world state and seed (prospects are processed in sorted-id order).
With ``seed=None`` the seed is derived from the world's base seed and
current season, so a saved-and-reloaded world advances identically.

Duck-typed prospects: ``add_prospect`` accepts a dict or any object with
some subset of ``id``/``player_id``, ``name``/``full_name``, ``age``,
``overall`` or ``overall_rating()``, ``potential_overall`` / ``ceiling`` /
``potential`` (numeric, or a letter grade like ``"B+"``), ``route`` /
``league``, ``role``, ``minutes``, ``signed``, ``rights_holder`` /
``team`` and ``work_ethic`` / ``determination``. Values are copied into
an internal record; the caller's object is never mutated.

Honest scope notes:
- This is a season-granularity development/rights model, not a league
  simulator. There are no games, standings, teammates, coaches, injuries,
  or contract dollars here. The live day/week farm loop is
  ``pipeline_live.py`` (assignments, role/minutes, daily stats,
  injuries, callups/loans, rights clocks, AI farm management), which
  reuses this module's route profiles and role quality; this module
  remains the standalone season model + QA cohort reference. Note the
  live game stamps its own rights durations (CHL 4/3/2y by draft age
  under the new CBA, NCAA/Europe 4y) -- pipeline_live reads those
  stamped fields, not this module's simplified 2/4/4 clocks.
- Rights clocks are simplified "2y CHL / 4y college / 4y Europe" style
  rules, not the real NHL CBA: no June-1/August-15 dates, no
  defected-player or college-loophole nuances, no compensation picks for
  unsigned first-rounders, and no re-entry into the draft. A prospect
  added directly on the ``ahl`` route unsigned gets a 2-season clock as
  a fallback, even though in reality an AHL assignment normally implies
  an entry-level contract already exists.
- Development is one overall number moving toward one ceiling number.
  There are no per-attribute growth curves, no goalie-specific handling
  (minutes are skater minutes), and role is an input, not something the
  model earns or loses based on performance.
- Signing is a yes/no state change. There is no negotiation, no
  entry-level slide, no 50-contract limit, and the ``recommendation``
  field in signing decisions is a transparent heuristic, not an AI GM.
- A UFA keeps developing on whatever route he is assigned (he is playing
  somewhere), but nobody holds his rights and he cannot be signed
  through this module; signing UFAs belongs to the free-agency system.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

__all__ = [
    "ROUTES",
    "RouteProfile",
    "ProspectRecord",
    "PipelineWorld",
    "normalize_route",
    "role_quality",
]

VERSION = 1

# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

_ROUTE_ALIASES = {
    "juniors": "juniors", "junior": "juniors", "chl": "juniors",
    "ohl": "juniors", "whl": "juniors", "qmjhl": "juniors",
    "ushl": "juniors",
    "college": "college", "ncaa": "college", "university": "college",
    "europe": "europe", "euro": "europe", "shl": "europe",
    "liiga": "europe", "khl": "europe", "nl": "europe", "del": "europe",
    "ahl": "ahl", "farm": "ahl", "minors": "ahl",
}

LOAN_ROUTES = ("europe", "ahl")


def normalize_route(route: Any) -> str:
    """Canonical route name, or raise ValueError for anything unknown."""
    key = str(route or "").strip().lower()
    if key not in _ROUTE_ALIASES:
        raise ValueError(
            f"unknown pipeline route {route!r}; expected one of "
            f"{sorted(set(_ROUTE_ALIASES.values()))} (aliases allowed)")
    return _ROUTE_ALIASES[key]


@dataclass(frozen=True)
class RouteProfile:
    """Static character of one development route.

    dev_rate: overall points per season at peak age, role quality 1.0,
        full headroom to the ceiling, before noise.
    age_factors: multiplier by age; ages outside the table use the
        nearest end value, except that 25+ always decays (see
        ``age_factor``).
    reference_minutes: skater minutes/game that count as role quality 1.0.
    default_role: role a newly added prospect gets if none is specified.
    rights_years: seasons of exclusive rights for a prospect drafted
        out of this route.
    competition: 0..1 strength of opposition, informational (already
        baked into dev_rate / age curve; exposed for UI display).
    """

    name: str
    dev_rate: float
    age_factors: Dict[int, float]
    reference_minutes: float
    default_role: str
    rights_years: int
    competition: float

    def age_factor(self, age: int) -> float:
        if age >= 25:
            # Past prospect age everywhere: growth stalls, then reverses.
            return max(-0.25, 0.45 - 0.12 * (age - 24))
        ages = sorted(self.age_factors)
        if age <= ages[0]:
            return self.age_factors[ages[0]]
        if age >= ages[-1]:
            return self.age_factors[ages[-1]]
        return self.age_factors[age]


ROUTES: Dict[str, RouteProfile] = {
    # Best place on earth at 17-18 (huge minutes vs peers), stale by 20,
    # a dead end at 21+. Drafted kids play top line right away.
    "juniors": RouteProfile(
        name="juniors", dev_rate=3.2,
        age_factors={16: 0.90, 17: 1.00, 18: 1.00, 19: 0.90, 20: 0.65,
                     21: 0.35, 22: 0.25, 23: 0.20, 24: 0.15},
        reference_minutes=20.0, default_role="top",
        rights_years=2, competition=0.35),
    # Fewer games, older competition, strength/conditioning years.
    # Peaks a little later than juniors and stays useful to 22.
    "college": RouteProfile(
        name="college", dev_rate=2.6,
        age_factors={17: 0.75, 18: 0.85, 19: 0.95, 20: 1.00, 21: 1.00,
                     22: 0.85, 23: 0.70, 24: 0.55},
        reference_minutes=20.0, default_role="middle",
        rights_years=4, competition=0.50),
    # Men's pro hockey: real competition, but drafted teenagers are
    # buried (default depth role) and only earn minutes as they mature.
    "europe": RouteProfile(
        name="europe", dev_rate=2.4,
        age_factors={16: 0.55, 17: 0.60, 18: 0.70, 19: 0.85, 20: 0.95,
                     21: 1.00, 22: 1.00, 23: 0.90, 24: 0.80},
        reference_minutes=18.0, default_role="depth",
        rights_years=4, competition=0.75),
    # The pro finishing school: highest base rate, but an 18-year-old
    # is overmatched; it becomes the best route from age 20-21 on.
    "ahl": RouteProfile(
        name="ahl", dev_rate=3.0,
        age_factors={17: 0.50, 18: 0.60, 19: 0.75, 20: 0.90, 21: 1.00,
                     22: 1.00, 23: 0.90, 24: 0.75},
        reference_minutes=19.0, default_role="middle",
        rights_years=2, competition=0.70),
}

# ---------------------------------------------------------------------------
# Role / ice-time quality
# ---------------------------------------------------------------------------

_ROLE_QUALITY = {
    "scratch": 0.30, "press_box": 0.30, "healthy_scratch": 0.30,
    "depth": 0.60, "fourth_line": 0.60, "bottom_pair": 0.60,
    "middle": 0.90, "third_line": 0.90, "second_pair": 0.90,
    "top": 1.10, "top_line": 1.10, "first_line": 1.10,
    "top_pair": 1.10, "starter": 1.10,
    "star": 1.15, "franchise": 1.15, "top_six": 1.05,
    "second_line": 1.00,
}


def role_quality(route: str, role: Optional[str] = None,
                 minutes: Optional[float] = None) -> float:
    """Ice-time/role quality multiplier, roughly 0.30..1.15.

    Explicit minutes win over a role name. Minutes are scaled against
    the route's reference: reference minutes -> 1.0, half of reference
    -> ~0.68, 30% over reference -> capped 1.15, near-zero -> 0.35.
    With neither given, the route's default role for a drafted prospect
    is used.
    """
    profile = ROUTES[normalize_route(route)]
    if minutes is not None:
        ratio = max(0.0, float(minutes)) / profile.reference_minutes
        return max(0.30, min(1.15, 0.35 + 0.65 * ratio))
    key = str(role or profile.default_role).strip().lower().replace(" ", "_")
    if key not in _ROLE_QUALITY:
        raise ValueError(
            f"unknown role {role!r}; expected one of {sorted(_ROLE_QUALITY)}")
    return _ROLE_QUALITY[key]


# ---------------------------------------------------------------------------
# Duck-typed prospect extraction
# ---------------------------------------------------------------------------

_GRADE_CEILING = {  # letter potential -> numeric ceiling, game scale
    "F": 62.0, "D": 68.0, "D+": 70.0, "C-": 72.0, "C": 75.0, "C+": 78.0,
    "B-": 80.0, "B": 83.0, "B+": 86.0, "A-": 89.0, "A": 92.0, "A+": 96.0,
}


def _get(obj: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if isinstance(obj, dict):
            if obj.get(name) is not None:
                return obj[name]
        else:
            val = getattr(obj, name, None)
            if val is not None:
                return val() if callable(val) else val
    return default


def _ceiling_of(obj: Any, overall: float) -> float:
    raw = _get(obj, "potential_overall", "ceiling", "true_potential_overall",
               "potential", "potential_grade", "true_potential_grade")
    if raw is None:
        return min(96.0, overall + 8.0)
    if isinstance(raw, (int, float)):
        # A 0..1 or 0..10 potential scale is not our overall scale;
        # treat small numbers as "no usable ceiling" rather than a cap
        # below the player's current overall.
        return float(raw) if raw > overall - 5 else overall + 8.0
    grade = str(raw).strip().upper()
    return _GRADE_CEILING.get(grade, _GRADE_CEILING.get(grade[:1], overall + 8.0))


# ---------------------------------------------------------------------------
# Prospect record
# ---------------------------------------------------------------------------

@dataclass
class ProspectRecord:
    id: str
    name: str
    age: int
    overall: float
    ceiling: float
    route: str                      # home route
    draft_route: str                # route that set the rights clock
    role: Optional[str] = None
    minutes: Optional[float] = None
    work_ethic: float = 50.0        # 0..100, 50 = neutral
    draft_season: int = 0
    rights_holder: Optional[str] = None
    rights_years_total: int = 2
    seasons_since_draft: int = 0
    signed: bool = False
    status: str = "rights_held"     # rights_held | signed | ufa
    loan_route: Optional[str] = None
    loan_seasons_remaining: int = 0
    loan_role: Optional[str] = None
    loan_minutes: Optional[float] = None
    history: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def effective_route(self) -> str:
        return self.loan_route or self.route

    @property
    def on_loan(self) -> bool:
        return self.loan_route is not None and self.loan_seasons_remaining > 0

    @property
    def rights_seasons_remaining(self) -> Optional[int]:
        """Seasons left before expiry; None once signed or already UFA."""
        if self.signed or self.status == "ufa":
            return None
        return max(0, self.rights_years_total - self.seasons_since_draft)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id, "name": self.name, "age": self.age,
            "overall": self.overall, "ceiling": self.ceiling,
            "route": self.route, "draft_route": self.draft_route,
            "role": self.role, "minutes": self.minutes,
            "work_ethic": self.work_ethic,
            "draft_season": self.draft_season,
            "rights_holder": self.rights_holder,
            "rights_years_total": self.rights_years_total,
            "seasons_since_draft": self.seasons_since_draft,
            "signed": self.signed, "status": self.status,
            "loan_route": self.loan_route,
            "loan_seasons_remaining": self.loan_seasons_remaining,
            "loan_role": self.loan_role, "loan_minutes": self.loan_minutes,
            "history": [dict(h) for h in self.history],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ProspectRecord":
        return cls(
            id=str(data["id"]), name=str(data.get("name", data["id"])),
            age=int(data["age"]), overall=float(data["overall"]),
            ceiling=float(data["ceiling"]),
            route=normalize_route(data["route"]),
            draft_route=normalize_route(data.get("draft_route", data["route"])),
            role=data.get("role"), minutes=data.get("minutes"),
            work_ethic=float(data.get("work_ethic", 50.0)),
            draft_season=int(data.get("draft_season", 0)),
            rights_holder=data.get("rights_holder"),
            rights_years_total=int(data.get("rights_years_total", 2)),
            seasons_since_draft=int(data.get("seasons_since_draft", 0)),
            signed=bool(data.get("signed", False)),
            status=str(data.get("status", "rights_held")),
            loan_route=(normalize_route(data["loan_route"])
                        if data.get("loan_route") else None),
            loan_seasons_remaining=int(data.get("loan_seasons_remaining", 0)),
            loan_role=data.get("loan_role"),
            loan_minutes=data.get("loan_minutes"),
            history=[dict(h) for h in data.get("history", [])],
        )


# ---------------------------------------------------------------------------
# The world
# ---------------------------------------------------------------------------

class PipelineWorld:
    """All pipeline prospects, advanced one season at a time."""

    def __init__(self, season: int = 2026, base_seed: int = 0):
        self.season = int(season)
        self.base_seed = int(base_seed)
        self.prospects: Dict[str, ProspectRecord] = {}
        self._auto_id = 0

    # -- intake -----------------------------------------------------------

    def add_prospect(self, prospect: Any, route: Optional[str] = None,
                     role: Optional[str] = None,
                     minutes: Optional[float] = None,
                     draft_season: Optional[int] = None,
                     rights_holder: Optional[str] = None,
                     signed: Optional[bool] = None) -> str:
        """Copy a duck-typed prospect into the world; returns his id.

        Explicit keyword arguments win over attributes on the prospect.
        The rights clock is set from the route he is added on (his draft
        route) and never changes afterwards.
        """
        overall = _get(prospect, "overall", "overall_rating", "rating",
                       default=60.0)
        overall = float(overall)
        home = normalize_route(
            route or _get(prospect, "route", "league", "current_league",
                          default="juniors"))
        pid = _get(prospect, "id", "player_id", "prospect_id")
        if pid is None:
            self._auto_id += 1
            pid = f"prospect-{self._auto_id}"
        pid = str(pid)
        if pid in self.prospects:
            raise ValueError(f"duplicate prospect id {pid!r}")
        is_signed = bool(signed if signed is not None
                         else _get(prospect, "signed", "is_signed",
                                   default=False))
        rec = ProspectRecord(
            id=pid,
            name=str(_get(prospect, "name", "full_name", default=pid)),
            age=int(_get(prospect, "age", default=18)),
            overall=overall,
            ceiling=_ceiling_of(prospect, overall),
            route=home, draft_route=home,
            role=role or _get(prospect, "role"),
            minutes=(minutes if minutes is not None
                     else _get(prospect, "minutes", "ice_time", "toi")),
            work_ethic=float(_get(prospect, "work_ethic", "determination",
                                  default=50.0)),
            draft_season=int(draft_season if draft_season is not None
                             else _get(prospect, "draft_season",
                                       "draft_year", default=self.season)),
            rights_holder=(rights_holder
                           or _get(prospect, "rights_holder", "team",
                                   "drafted_by")),
            rights_years_total=ROUTES[home].rights_years,
            signed=is_signed,
            status="signed" if is_signed else "rights_held",
        )
        # Validate role/minutes now so a typo fails at intake, not mid-sim.
        role_quality(rec.route, rec.role, rec.minutes)
        self.prospects[pid] = rec
        return pid

    def get(self, prospect_id: str) -> ProspectRecord:
        try:
            return self.prospects[str(prospect_id)]
        except KeyError:
            raise KeyError(f"unknown prospect id {prospect_id!r}") from None

    # -- route / loan management ------------------------------------------

    def assign_route(self, prospect_id: str, route: str,
                     role: Optional[str] = None,
                     minutes: Optional[float] = None) -> None:
        """Move a prospect's home route. Does not touch his rights clock."""
        rec = self.get(prospect_id)
        rec.route = normalize_route(route)
        if role is not None or minutes is not None:
            rec.role, rec.minutes = role, minutes
        role_quality(rec.route, rec.role, rec.minutes)

    def loan_prospect(self, prospect_id: str, to_route: str,
                      seasons: int = 1, role: Optional[str] = None,
                      minutes: Optional[float] = None) -> None:
        """Loan a prospect to Europe or the AHL for ``seasons`` seasons.

        He develops at the loan route/role, then returns home
        automatically. The rights clock keeps ticking during the loan;
        a loan never extends it. Raises ValueError for a loan route
        other than europe/ahl, a non-positive term, or a prospect who
        is already on loan.
        """
        rec = self.get(prospect_id)
        dest = normalize_route(to_route)
        if dest not in LOAN_ROUTES:
            raise ValueError(
                f"loans go to {LOAN_ROUTES}, not {dest!r}")
        if int(seasons) < 1:
            raise ValueError("loan term must be at least 1 season")
        if rec.on_loan:
            raise ValueError(f"{rec.id} is already on loan to {rec.loan_route}")
        role_quality(dest, role, minutes)  # validate before mutating
        rec.loan_route = dest
        rec.loan_seasons_remaining = int(seasons)
        rec.loan_role = role
        rec.loan_minutes = minutes

    # -- signing ------------------------------------------------------------

    def signing_window(self, prospect_id: str) -> Dict[str, Any]:
        """Decision-window state for one prospect.

        ``closes_season`` is the season at whose end unsigned rights
        expire (draft season + rights years). ``state`` is one of
        signed / expired / final_season (sign this season or lose him) /
        closing_soon (one season of slack) / open.
        """
        rec = self.get(prospect_id)
        closes = rec.draft_season + rec.rights_years_total
        remaining = rec.rights_seasons_remaining
        if rec.signed:
            state = "signed"
        elif rec.status == "ufa" or remaining == 0:
            state = "expired"
        elif remaining == 1:
            state = "final_season"
        elif remaining == 2:
            state = "closing_soon"
        else:
            state = "open"
        return {
            "id": rec.id, "name": rec.name, "state": state,
            "opens_season": rec.draft_season, "closes_season": closes,
            "seasons_remaining": remaining,
            "rights_holder": rec.rights_holder,
            "draft_route": rec.draft_route,
        }

    def signing_decisions(self, within_seasons: int = 1) -> List[Dict[str, Any]]:
        """Unsigned prospects whose window closes within N seasons.

        Sorted most-urgent first. ``recommendation`` is a transparent
        heuristic (sign if he already projects as a player), not an AI
        GM: overall >= 68 or ceiling >= 80 -> "sign", ceiling < 72 and
        age >= 21 -> "let_walk", otherwise "judgment_call".
        """
        out = []
        for pid in sorted(self.prospects):
            rec = self.prospects[pid]
            win = self.signing_window(pid)
            if win["state"] in ("signed", "expired"):
                continue
            if win["seasons_remaining"] > within_seasons:
                continue
            if rec.overall >= 68 or rec.ceiling >= 80:
                rec_label = "sign"
            elif rec.ceiling < 72 and rec.age >= 21:
                rec_label = "let_walk"
            else:
                rec_label = "judgment_call"
            out.append({**win, "age": rec.age, "overall": round(rec.overall, 2),
                        "ceiling": rec.ceiling, "route": rec.effective_route,
                        "recommendation": rec_label})
        out.sort(key=lambda d: (d["seasons_remaining"], -d["overall"]))
        return out

    def sign_prospect(self, prospect_id: str) -> bool:
        """Sign a rights-held prospect. False if already signed or UFA."""
        rec = self.get(prospect_id)
        if rec.signed or rec.status == "ufa":
            return False
        rec.signed = True
        rec.status = "signed"
        return True

    # -- season advance -----------------------------------------------------

    def _develop(self, rec: ProspectRecord, rng: random.Random) -> Dict[str, Any]:
        route = rec.effective_route
        profile = ROUTES[route]
        if rec.on_loan:
            rq = role_quality(route, rec.loan_role, rec.loan_minutes)
        else:
            rq = role_quality(route, rec.role, rec.minutes)
        headroom = rec.ceiling - rec.overall
        # Growth tapers as he approaches his ceiling; a prospect already
        # at/over it mostly holds, with noise deciding small moves.
        headroom_factor = max(0.10, min(1.0, headroom / 12.0))
        ethic_factor = max(0.80, min(1.20, 0.85 + 0.003 * rec.work_ethic))
        expected = (profile.dev_rate * profile.age_factor(rec.age)
                    * rq * headroom_factor * ethic_factor)
        noise = rng.gauss(0.0, 0.45)
        delta = expected + noise
        new_overall = max(40.0, min(99.0, rec.ceiling + 2.0,
                                    rec.overall + delta))
        actual = new_overall - rec.overall
        rec.overall = new_overall
        return {"id": rec.id, "route": route, "on_loan": rec.on_loan,
                "age": rec.age, "role_quality": round(rq, 3),
                "expected_delta": round(expected, 3),
                "delta": round(actual, 3),
                "overall": round(rec.overall, 3)}

    def advance_season(self, seed: Optional[int] = None) -> Dict[str, Any]:
        """Develop everyone one season, tick clocks, expire rights.

        Order per prospect: develop at his effective (loan) route, age
        one year, count down any loan (returning home when it ends),
        then tick the rights clock -- an unsigned prospect whose clock
        reaches its total becomes a UFA at season's end. Deterministic
        for a given state + seed.
        """
        if seed is None:
            seed = self.base_seed + self.season * 100003
        rng = random.Random(seed)
        report: Dict[str, Any] = {
            "season_from": self.season, "season_to": self.season + 1,
            "seed": seed, "developments": [], "expiries": [],
            "loan_returns": [], "signing_windows_closing": [],
        }
        for pid in sorted(self.prospects):
            rec = self.prospects[pid]
            dev = self._develop(rec, rng)
            rec.history.append({"season": self.season, **dev})
            report["developments"].append(dev)
            rec.age += 1
            if rec.on_loan:
                rec.loan_seasons_remaining -= 1
                if rec.loan_seasons_remaining <= 0:
                    report["loan_returns"].append(
                        {"id": pid, "from_route": rec.loan_route,
                         "to_route": rec.route})
                    rec.loan_route = None
                    rec.loan_role = None
                    rec.loan_minutes = None
            if not rec.signed and rec.status == "rights_held":
                rec.seasons_since_draft += 1
                if rec.seasons_since_draft >= rec.rights_years_total:
                    rec.status = "ufa"
                    report["expiries"].append(
                        {"id": pid, "name": rec.name,
                         "former_rights_holder": rec.rights_holder,
                         "draft_route": rec.draft_route,
                         "age": rec.age,
                         "overall": round(rec.overall, 3)})
                    rec.rights_holder = None
        self.season += 1
        report["signing_windows_closing"] = self.signing_decisions(
            within_seasons=1)
        return report

    # -- serialization ------------------------------------------------------

    def to_dict(self) -> Dict[str, Any]:
        return {
            "version": VERSION,
            "season": self.season,
            "base_seed": self.base_seed,
            "auto_id": self._auto_id,
            "prospects": [self.prospects[pid].to_dict()
                          for pid in sorted(self.prospects)],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PipelineWorld":
        world = cls(season=int(data.get("season", 2026)),
                    base_seed=int(data.get("base_seed", 0)))
        world._auto_id = int(data.get("auto_id", 0))
        for raw in data.get("prospects", []):
            rec = ProspectRecord.from_dict(raw)
            world.prospects[rec.id] = rec
        return world
