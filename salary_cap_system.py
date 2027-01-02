# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""
salary_cap_system.py -- Dynamic NHL salary cap and contract market system.

The cap tracks the real NHL's announced path: $95.5M (2025-26) -> $104M
(2026-27) -> $113.5M (2027-28). Beyond the announced window it grows
~2-4% per year.
Player salary demands are expressed as a percentage of the cap, so when the
cap rises, new contract demands rise with it. Existing contracts are NOT
retroactively changed (like the real NHL).

Market-setting contracts: when a star (85+ OVR on the 1-100 display scale,
i.e. ~85+ on the native 100 scale) signs a top-5 AAV deal, it "sets the
market". For the next 2 seasons, comparable players (similar OVR, position
group, age band) demand a 10-15% premium -- the McDavid effect.

This module has NO dependencies on game_classes (avoids circular imports).
"""

import random
from dataclasses import dataclass
from typing import (Dict, List, Optional)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DEFAULT_CAP = 104_000_000          # 2026-27 NHL cap (modern day)
#: Salary floor (2026-27): $78.0M against the $104M cap -- the real NHL's
#: ~$26M cap-to-floor gap, rounded. Clubs must sit at or above it; the
#: day-advance gate (_floor_compliance_blocker) and AI auto-compliance
#: enforce it. D46 (Wave B).
SALARY_CAP_FLOOR = 78_000_000
#: Floor as a fraction of the ceiling (78/104; cap_ecosystem agrees).
#: The floor must track the ceiling: a fixed $78M floor is impossible
#: under a $70M custom cap (floor above ceiling = no legal payroll)
#: and stale once the cap rises to $113.5M. A cap above MAX_CAP is
#: the cap-disabled sentinel (main.py sets 999,999,999) -- no floor.
FLOOR_RATIO = 0.75


def salary_floor_for_cap(cap) -> int:
    """Salary floor for a given ceiling. 0 when the cap is disabled."""
    try:
        cap = int(cap or 0)
    except Exception:
        cap = 0
    if cap <= 0:
        cap = DEFAULT_CAP
    if cap > MAX_CAP:
        return 0
    return int(round(cap * FLOOR_RATIO))


def salary_floor_for_team(team) -> int:
    """This club's floor: an explicit pack floor when stamped, else
    derived from its own (league-synced) ceiling."""
    try:
        explicit = int(getattr(team, "salary_floor", 0) or 0)
        if explicit > 0:
            return explicit
        return salary_floor_for_cap(
            int(getattr(team, "salary_cap", DEFAULT_CAP) or DEFAULT_CAP))
    except Exception:
        return int(SALARY_CAP_FLOOR)
MIN_CAP = 70_000_000              # Floor sanity bound
MAX_CAP = 200_000_000             # Ceiling sanity bound
MIN_GROWTH = 0.02                 # 2% minimum annual growth
MAX_GROWTH = 0.04                 # 4% maximum annual growth

# Cap eras (lane F): annual ceiling growth by commissioner preset,
# matching cap_ecosystem.ERA_PRESETS. "growth" is the historical
# behaviour (2-4% random, 10% flat year); flat/inflation are
# deterministic so the preset effect is legible in the cap path.
CAP_ERAS = ("flat", "growth", "inflation")
CAP_ERA_GROWTH = {"flat": 0.0, "inflation": 0.06}

# Announced future caps (league + NHLPA, Jan 2025): season_year -> cap.
# advance_cap_year() honors these before falling back to 2-4% growth.
ANNOUNCED_CAPS = {
    2027: 113_500_000,            # 2027-28 season
}

# Market-setter thresholds (OVR on the 1-100 display scale)
MARKET_SETTER_MIN_OVR = 85        # Must be a star to set the market
MARKET_SETTER_TOP_N = 5           # Must be a top-5 AAV to set the market
MARKET_COMP_SEASONS = 2           # Comps influence demands for 2 seasons
MARKET_PREMIUM_MIN = 0.10         # +10% minimum premium
MARKET_PREMIUM_MAX = 0.15         # +15% maximum premium

# Comparability windows for market comps
OVR_COMP_WINDOW = 4               # Within 4 OVR points (display scale)
AGE_COMP_WINDOW = 3               # Within 3 years of age


def cap_pct_to_dollars(cap_pct: float, cap: int) -> int:
    """Convert a cap percentage (e.g. 0.12) to dollars against a cap."""
    return int(cap_pct * cap)


def dollars_to_cap_pct(dollars: int, cap: int) -> float:
    """Convert a dollar figure to a cap percentage."""
    if cap <= 0:
        return 0.0
    return dollars / cap


def position_group(position: str) -> str:
    """Bucket a position into Forward / Defense / Goalie for comp matching."""
    p = (position or "").upper().strip()
    if "GOAL" in p or p in ("G", "GK"):
        return "Goalie"
    if "DEFEN" in p or p in ("LD", "RD", "D", "DEF"):
        return "Defense"
    return "Forward"


# ---------------------------------------------------------------------------
# Market comp record
# ---------------------------------------------------------------------------

@dataclass
class MarketComp:
    """A market-setting contract signed by a star player."""
    player_name: str
    aav: int                    # Average annual value in dollars
    cap_pct: float              # AAV as fraction of cap at signing
    ovr: int                    # OVR on 1-100 display scale
    position_group: str         # Forward / Defense / Goalie
    age: int
    season_signed: int          # Season year the deal was signed

    def to_dict(self) -> Dict:
        return {
            "player_name": self.player_name,
            "aav": self.aav,
            "cap_pct": self.cap_pct,
            "ovr": self.ovr,
            "position_group": self.position_group,
            "age": self.age,
            "season_signed": self.season_signed,
        }

    @classmethod
    def from_dict(cls, d: Dict) -> "MarketComp":
        return cls(
            player_name=d.get("player_name", "Unknown"),
            aav=int(d.get("aav", 0)),
            cap_pct=float(d.get("cap_pct", 0.0)),
            ovr=int(d.get("ovr", 0)),
            position_group=d.get("position_group", "Forward"),
            age=int(d.get("age", 27)),
            season_signed=int(d.get("season_signed", 0)),
        )


# ---------------------------------------------------------------------------
# Salary cap system
# ---------------------------------------------------------------------------


def _serialize_cap_rng(rng):
    if rng is None:
        return None
    try:
        from rng_state import serialize_rng_state
        return serialize_rng_state(rng)
    except Exception:
        return None

class SalaryCapSystem:
    """
    League-wide salary cap tracker with growth and market dynamics.

    Usage:
        cap_sys = SalaryCapSystem()                    # $104M default
        cap_sys = SalaryCapSystem(initial_cap=90_000_000)  # user override
        new_cap = cap_sys.advance_cap_year(2027)       # $113.5M announced
        cap_sys.register_signing("A. Matthews", 13_250_000, ovr=94,
                                 position="C", age=27, season=2026)
        premium = cap_sys.market_premium(ovr=92, position="LW", age=26,
                                         season=2026)  # e.g. 1.12
    """

    def __init__(self, initial_cap: int = DEFAULT_CAP,
                 seed: Optional[int] = None, era: str = "growth",
                 custom_base: bool = False):
        # custom_base: a universe pack's own cap. It may sit below
        # the NHL sanity floor and must never jump to the real
        # league's announced cap path at rollover.
        self.custom_base = bool(custom_base)
        _low = min(MIN_CAP, int(initial_cap)) if self.custom_base \
            else MIN_CAP
        self.current_cap: int = max(_low, min(MAX_CAP, int(initial_cap)))
        self.initial_cap: int = self.current_cap
        self.era: str = era if era in CAP_ERAS else "growth"
        self.cap_history: List[Dict] = []   # [{season, cap, growth_pct}]
        self.market_comps: List[MarketComp] = []
        self._rng = random.Random(seed)

    # -- cap growth --------------------------------------------------------

    def advance_cap_year(self, season_year: int) -> int:
        """
        Grow the cap for a new season. Called on season rollover.
        Returns the new cap. Honors the league's announced cap path
        ($113.5M for 2027-28); beyond that, growth is 2-4% with
        randomness. Occasionally (10%) the league has a flat year
        (0-1% growth) like the COVID flat-cap era.
        """
        _low = min(MIN_CAP, int(getattr(self, 'initial_cap', MIN_CAP) or MIN_CAP)) \
            if getattr(self, 'custom_base', False) else MIN_CAP
        if season_year in ANNOUNCED_CAPS and not getattr(self, 'custom_base', False):
            new_cap = ANNOUNCED_CAPS[season_year]
            actual_growth = (new_cap - self.current_cap) / self.current_cap
            self.current_cap = new_cap
            self.cap_history.append({
                "season": season_year,
                "cap": new_cap,
                "growth_pct": round(actual_growth * 100, 2),
            })
        elif getattr(self, "era", "growth") in CAP_ERA_GROWTH:
            # Commissioner cap era overrides the growth draw (but not
            # an announced cap above: that is a signed league path).
            growth = CAP_ERA_GROWTH[self.era]
            new_cap = int(self.current_cap * (1 + growth))
            new_cap = max(_low, min(MAX_CAP, new_cap))
            new_cap = round(new_cap / 100_000) * 100_000
            actual_growth = (new_cap - self.current_cap) / self.current_cap
            self.current_cap = new_cap
            self.cap_history.append({
                "season": season_year,
                "cap": new_cap,
                "growth_pct": round(actual_growth * 100, 2),
                "era": self.era,
            })
        else:
            roll = self._rng.random()
            if roll < 0.10:
                # Flat-cap year (COVID era precedent)
                growth = self._rng.uniform(0.0, 0.01)
            else:
                growth = self._rng.uniform(MIN_GROWTH, MAX_GROWTH)

            new_cap = int(self.current_cap * (1 + growth))
            new_cap = max(_low, min(MAX_CAP, new_cap))
            # Round to nearest $100K for clean numbers
            new_cap = round(new_cap / 100_000) * 100_000

            actual_growth = (new_cap - self.current_cap) / self.current_cap
            self.current_cap = new_cap
            self.cap_history.append({
                "season": season_year,
                "cap": new_cap,
                "growth_pct": round(actual_growth * 100, 2),
            })

        # Expire old market comps (older than MARKET_COMP_SEASONS)
        self.market_comps = [
            c for c in self.market_comps
            if season_year - c.season_signed <= MARKET_COMP_SEASONS
        ]
        return new_cap

    # -- market-setting contracts ------------------------------------------

    def _top_aav_threshold(self) -> int:
        """AAV cutoff for top-5 deals: the 5th-highest comp, or a heuristic."""
        if len(self.market_comps) >= MARKET_SETTER_TOP_N:
            sorted_aavs = sorted((c.aav for c in self.market_comps),
                                 reverse=True)
            return sorted_aavs[MARKET_SETTER_TOP_N - 1]
        # Heuristic before we have enough comps: ~13% of cap
        # (roughly where top-5 NHL AAVs sit: Matthews $13.25M / $88M = 15%)
        return int(self.current_cap * 0.13)

    def register_signing(self, player_name: str, aav: int, ovr: int,
                         position: str, age: int, season: int) -> bool:
        """
        Record a signed contract. Returns True if it "set the market"
        (star player + top-5 AAV), False otherwise.

        Only market-setters are kept as comps; regular signings are ignored
        to keep the comp list meaningful.
        """
        is_star = ovr >= MARKET_SETTER_MIN_OVR
        is_top_aav = aav >= self._top_aav_threshold()

        if not (is_star and is_top_aav):
            return False

        comp = MarketComp(
            player_name=player_name,
            aav=int(aav),
            cap_pct=dollars_to_cap_pct(int(aav), self.current_cap),
            ovr=int(ovr),
            position_group=position_group(position),
            age=int(age),
            season_signed=int(season),
        )
        # Replace any existing comp for the same player (re-signing)
        self.market_comps = [c for c in self.market_comps
                             if c.player_name != player_name]
        self.market_comps.append(comp)
        # Keep the list bounded
        self.market_comps.sort(key=lambda c: c.aav, reverse=True)
        self.market_comps = self.market_comps[:20]
        return True

    def market_premium(self, ovr: int, position: str, age: int,
                       season: int) -> float:
        """
        Return the demand multiplier for a player based on active market comps.
        Returns 1.0 if no comparable market-setter exists.

        A comp applies if: same position group, within OVR_COMP_WINDOW,
        within AGE_COMP_WINDOW, and signed within MARKET_COMP_SEASONS.
        Premium scales with how far above the comp's cap% the player's
        talent suggests -- capped at MARKET_PREMIUM_MAX.
        """
        pg = position_group(position)
        best_premium = 0.0

        for comp in self.market_comps:
            if season - comp.season_signed > MARKET_COMP_SEASONS:
                continue
            if comp.position_group != pg:
                continue
            if abs(ovr - comp.ovr) > OVR_COMP_WINDOW:
                continue
            if abs(age - comp.age) > AGE_COMP_WINDOW:
                continue

            # The closer the player's OVR to the setter's, the fuller premium
            closeness = 1.0 - (abs(ovr - comp.ovr) / (OVR_COMP_WINDOW + 1))
            premium = MARKET_PREMIUM_MIN + (
                (MARKET_PREMIUM_MAX - MARKET_PREMIUM_MIN) * closeness
            )
            best_premium = max(best_premium, premium)

        return 1.0 + best_premium

    # -- cap-relative demands -----------------------------------------------

    def demand_for(self, base_cap_pct: float, ovr: int, position: str,
                   age: int, season: int, scarcity: float = 1.0) -> int:
        """Convert a base demand (as cap %) to dollars against the CURRENT cap,
        applying any market-setter premium. This is the single choke point
        for "what does this player ask for" -- all negotiation paths should
        flow through here so demands track the cap.

        scarcity: UFA/RFA market scarcity multiplier from
        fa_market_scarcity() (default 1.0 = no scarcity effect). Thin
        market + many suitors inflates the ask; a flooded pool softens it.
        Same multiplier for user and AI -- one market.
        """
        premium = self.market_premium(ovr, position, age, season)
        try:
            _s = float(scarcity or 1.0)
        except Exception:
            _s = 1.0
        _s = max(SCARCITY_MIN, min(SCARCITY_MAX, _s))
        return int(cap_pct_to_dollars(base_cap_pct, self.current_cap)
                   * premium * _s)

    # -- persistence ---------------------------------------------------------

    def to_dict(self) -> Dict:
        return {
            "current_cap": self.current_cap,
            "initial_cap": self.initial_cap,
            "cap_history": list(self.cap_history),
            "era": getattr(self, "era", "growth"),
            "custom_base": bool(getattr(self, "custom_base", False)),
            "market_comps": [c.to_dict() for c in self.market_comps],
            # Private cap-growth stream position: without it from_dict
            # entropy-reseeded and reload-before-rollover rerolled
            # the cap. Only advance_cap_year draws it, so persisting
            # the position is also stream-burn-proof.
            "rng_state": _serialize_cap_rng(getattr(self, "_rng", None)),
        }

    @classmethod
    def from_dict(cls, d: Optional[Dict]) -> "SalaryCapSystem":
        d = d or {}
        obj = cls(initial_cap=int(d.get("current_cap", DEFAULT_CAP)),
                  custom_base=bool(d.get("custom_base", False)))
        obj.initial_cap = int(d.get("initial_cap", obj.current_cap))
        obj.cap_history = list(d.get("cap_history", []))
        # Old saves have no era: growth = historical behaviour.
        obj.era = d.get("era") if d.get("era") in CAP_ERAS else "growth"
        obj.market_comps = [MarketComp.from_dict(c)
                            for c in d.get("market_comps", [])]
        # Restore the cap-growth stream; pre-rng_state saves derive a
        # deterministic seed from their own cap content so the same
        # old save reloads to the same rollover instead of entropy.
        try:
            from rng_state import restore_rng_state, stable_seed
            if not restore_rng_state(obj._rng, d.get("rng_state")):
                obj._rng.seed(stable_seed(
                    "salary-cap-legacy", obj.current_cap,
                    obj.initial_cap, obj.era,
                    len(obj.cap_history),
                    obj.cap_history[-1].get("season")
                    if obj.cap_history else None))
        except Exception:
            pass
        return obj


# ---------------------------------------------------------------------------
# Central cap accounting (single source of truth)
# ---------------------------------------------------------------------------
# Every cap decision -- trade validation, the Next Day over-cap blocker,
# roster/cap UI, AI cap logic -- must flow through these helpers so the AI
# and the user always see identical numbers. All team attributes are read
# via getattr with zero defaults, so old saves without the newer fields
# simply report 0 (additive, never a redesign of Team.payroll).
#
# Total cap charge = NHL roster salaries (net of retained salary)
#                  + in-game buyout hits (current season)
#                  + in-game retained-salary hits (team.retained_salary)
#                  + seeded real-life buyout hits (2026-27)
#                  + seeded real-life retained salary (2026-27)
#                  + seeded real-life bonus overages (2026-27)


# Burial exemption (NHL rule, CBA Art. 50.5): a one-way contract assigned
# to the minors still counts against the cap, minus the league minimum
# + $375k. Two-way deals are fully buried -- the minor-league salary
# never touches the NHL cap. Prospects never count.
LEAGUE_MINIMUM_SALARY = 775000
# Fallback only (used when burial_exemption() itself throws). Real CBA
# Art. 50.5: league minimum + $375k.
BURY_EXEMPTION = 375000 + LEAGUE_MINIMUM_SALARY  # $1,150,000


# ---------------------------------------------------------------------------
# 2026 CBA (ratified Sept 2026, effective for the 2026-27 season through
# 2029-30). Additive: the legacy constants above stay for old callers.
# ---------------------------------------------------------------------------

# New-CBA league-minimum salary schedule, keyed by season_year
# (2026 == the 2026-27 season). Source: NHL.com, "What you need to know
# about the new NHL CBA". Existing contracts are grandfathered -- this
# schedule gates NEW deals only.
MINIMUM_SALARY_SCHEDULE = {
    2026: 850_000,    # 2026-27
    2027: 900_000,    # 2027-28
    2028: 950_000,    # 2028-29
    2029: 1_000_000,  # 2029-30
}

# New-CBA entry-level maximum compensation (Article 29 of the MOU).
# Starting in 2026-27 it is NO LONGER based on draft year: in each League
# Year the max annual aggregate (Paragraph 1 salary + signing bonus +
# games-played bonuses) is that season's league minimum + $175,000 --
# $1.025M in 2026-27, $1.075M in 2027-28, $1.125M in 2028-29
# (PuckPedia, "Entry Level Contract Maximum Compensation").
# Schedule A bonuses (up to $1M/yr) are modeled separately below.
def elc_max_annual_comp(season_year=None) -> int:
    """Max ELC compensation in a given season (new-CBA 9.3(a))."""
    sy = _season_year_or_current(season_year)
    if sy >= 2026:
        return league_minimum_salary(sy) + 175_000
    if sy >= 2024:
        return 975_000
    if sy >= 2022:
        return 950_000
    return 925_000


def elc_max_total(contract_years=3, season_year=None) -> int:
    """Max total base compensation for an ELC of the given length.

    The game models one flat salary for every contract year, so the
    legal max total is the signing season's max annual compensation
    times the term (e.g. $1.025M x 3 = $3.075M for a 2026-27 ELC).
    """
    yrs = max(1, min(3, int(contract_years or 3)))
    return elc_max_salary(yrs, season_year) * yrs


# 2026-27 cap the market bands were calibrated against.
_ASK_BAND_CAP = 104_000_000


def base_ask_dollars(ovr100: int, age: int, on_elc: bool = False,
                     position: str = "") -> int:
    """Base annual salary a player asks for, BEFORE market-setter premium.

    One continuous curve shared by every negotiation path (user contract
    talks, AI free agency, AI extensions): the prime-age core curve runs
    the standard formula through 89 OVR ($1-9M) then climbs a straight
    $0.5M/point from 89 to 99 OVR, topping out at $14M before the small
    positional nudge (goalies $15.4M, centers $14.7M at 99) -- no real salary
    curve has multi-million-dollar discontinuities (Matthews $13.25M,
    MacKinnon $12.6M, McDavid $12.5M -- smooth). Youth (<=25) and veteran
    (33+) keep their old discounted bands through 74 OVR, then ride a
    straight 74->89 ramp that lands exactly on the $9M core -- the old
    hard <80/<82 band edges (a $4.8M youth cliff and $6.2M veteran cliff)
    are gone. A player can only sign one ELC, so a player currently on an
    ELC asks second-contract money, not the ELC band.

    R5 (2026-10-14): replaced the tiered bands (90+ $9-13.5M, 95+
    $14-19M) whose in-band steps were $0.75-0.83M/point with $2.08M,
    $4.8M and $6.2M cliffs at the 94/95, youth and veteran band edges.
    No step budget can span $9M -> $19M over 10 OVR points, so the top
    compresses to $14M at 99 -- closer to the real market the roadmap
    cites. Max |ask(ovr+1) - ask(ovr)| <= $0.6M for ovr 70-99 at every
    age and position (goalie nudge included). Generation bands in
    player_generator CONTRACT_VALUES are untouched: they price already-
    signed deals, this prices future asks.

    Bands are fractions of the 2026 $104M cap, so callers dividing by
    the live cap get demands that scale as the cap climbs. Callers feed
    the result through SalaryCapSystem.demand_for for the market premium.
    """
    try:
        ovr100 = int(ovr100)
    except Exception:
        ovr100 = 75
    try:
        age = int(age)
    except Exception:
        age = 27

    # ELC band is flat by design (league minimum to ELC max), so no
    # ovr-adjacent cliff is possible here. Formula unchanged; it is now
    # checked before the star tiers (a first NHL deal is ELC-capped even
    # for a 90+ OVR youngster -- the old code priced those at star money).
    if age <= 22 and not on_elc:
        try:
            lo, hi = int(league_minimum_salary()), int(
                elc_max_salary(3 if age <= 21 else 2))
        except Exception:
            lo, hi = 775_000, 975_000
        f = (ovr100 - 62) / 28
        f = max(0.0, min(1.0, f))
        return int(lo + (hi - lo) * f)

    # Prime-age core curve. The standard formula is unchanged through 88
    # OVR (it clamps at $9M from 82 up); 89 continues at $9M and the star
    # run climbs $0.5M per point to $14M at 99.
    if ovr100 >= 89:
        core = 9_000_000 + (ovr100 - 89) * 500_000
    else:
        f = (ovr100 - 58) / 24
        f = max(0.0, min(1.0, f))
        core = 1_000_000 + 8_000_000 * f

    # Youth / veteran: the old discounted bands apply through 74 OVR
    # unchanged; above that a straight 74->89 ramp lands exactly on the
    # $9M core. This replaces the old hard <80 (youth) / <82 (veteran)
    # band edges, which produced $4.8M and $6.2M cliffs. The ramp slope
    # (~$0.41-0.46M/point) keeps every ovr-adjacent step inside the
    # $0.6M budget at every age, goalie nudge included.
    base = core
    if ovr100 < 89:
        # Gate D (2026-12-25): age bands blended, not stepped. The hard
        # edges doubled a 75 OVR ask on his 26th birthday ($3.4M at 25
        # -> $7.0M at 27, C) and halved it at 33 -- extension timing
        # around a birthday was worth millions. Youth anchor holds
        # through 24, blends to prime by 28; prime holds through 31,
        # blends to veteran by 34. Band formulas unchanged.
        if ovr100 <= 74:
            f = max(0.0, min(1.0, (ovr100 - 62) / 28))
            _youth = 1_200_000 + 3_800_000 * f
            try:
                _vlo = int(league_minimum_salary())
            except Exception:
                _vlo = 775_000
            _vet = _vlo + (3_750_000 - _vlo) * f
        else:
            _y74 = 1_200_000 + 3_800_000 * (12 / 28)
            _youth = _y74 + (ovr100 - 74) * (9_000_000 - _y74) / 15
            try:
                _vlo = int(league_minimum_salary())
            except Exception:
                _vlo = 775_000
            _v74 = _vlo + (3_750_000 - _vlo) * (12 / 28)
            _vet = _v74 + (ovr100 - 74) * (9_000_000 - _v74) / 15
        if age <= 24:
            base = _youth
        elif age < 28:
            _t = (age - 24) / 4.0
            base = _youth * (1 - _t) + core * _t
        elif age <= 31:
            base = core
        elif age < 34:
            _t = (age - 31) / 3.0
            base = core * (1 - _t) + _vet * _t
        else:
            base = _vet

    # Generation is position-blind; the established estimate carries a
    # small positional nudge and the ask matches it.
    _pos = str(position or "").upper()
    if _pos.startswith("G"):
        base *= 1.1
    elif _pos.startswith("C"):
        base *= 1.05
    return int(base)


def base_ask_cap_pct(ovr100: int, age: int, on_elc: bool = False,
                     position: str = "", current_cap: int = None) -> float:
    """Base ask as a fraction of the cap, for demand_for().

    S2 clear miss: every caller divided base_ask_dollars by the LIVE
    cap and demand_for multiplied by the live cap again -- the two
    cancelled, so asks were frozen at 2026 dollars while the cap grew
    104->126.8M by 2031 (+22%) and the 75% floor outran payrolls.
    Bands are calibrated to the 2026 $104M cap, so divide by that;
    demand_for then scales the ask with the live cap. ELC-band asks
    are already season-scheduled dollars, so they divide by the live
    cap (no double inflation)."""
    dollars = base_ask_dollars(ovr100, age, on_elc, position)
    try:
        age_i = int(age)
    except Exception:
        age_i = 27
    if age_i <= 22 and not on_elc and current_cap:
        return dollars / int(current_cap)
    return dollars / _ASK_BAND_CAP


# ---------------------------------------------------------------------------
# Perceived-value pricing (beta11 lane A, 2026-12-26; Caleb delegated the
# salary/ironman taste calls to the lead dev -- reversible constants below).
#
# Before: every ask priced off the player's TRUE overall, so salary was a
# side channel for sealed talent (qa_beta10_laneC: partial r(salary,true |
# displayed,age) .473 pooled midband, salary-residual quartile spread
# 6.37 ovr). Now asks price off a PUBLIC perceived value:
#
#   perceived = 75 + MARKET_SHRINK * (public_belief - 75) + performance_adj
#   pricing   = perceived + agent_noise        (seeded per player+age)
#
# public_belief is the market consensus read: scouting_profiles belief at
# JPA 9 (the league-book eye -- worse than a typical club head scout,
# mean JPA ~13), never own-team exact, so an extension ask cannot leak
# truth to a rival scout either. performance_adj is public production
# (points/GP or SV%), bounded and sample-shrunk. agent_noise is the
# idiosyncratic part of a real market (agent, timing, comparables,
# bidding): seeded-stable within a player's age-year so the ask does not
# flicker or re-roll between calls, fresh next year.
#
# Calibration (qa_beta11_laneA/calib.py on 20,719 lane-C rows +
# paired_salary.py same-league trial, seed 9999, 736 NHL roster players,
# JPA13 display): perceived~true R2 .52 (target .50-.70), log-ask ~
# perceived+age R2 .69, partial r .713 (ask off truth) -> .394, quartile
# spread 8.81 -> 4.56 ovr; mean roster ask $5.43M -> $4.88M (top-end
# compression is the honest cost of fog pricing; FA-pool mean ask rises
# as depth is no longer priced at sealed replacement level).
# Generation-time slot salaries are NOT repriced here
# (roster generation is another lane); they roll off as new deals sign.
# ---------------------------------------------------------------------------
MARKET_BELIEF_JPA = 9          # public consensus eye (1-20 scale)
MARKET_SHRINK = 0.85           # shrink belief deviation toward 75
MARKET_AGENT_NOISE_SD = 3.5    # ovr points, seeded per player+age
MARKET_PERF_MAX = 2.5          # bound on performance adjustment (ovr)

_market_scout = None
_agent_noise_cache = {}


def _public_belief_overall(player) -> float:
    """Market consensus overall: the league's belief, never exact."""
    global _market_scout
    try:
        from scouting_profiles import belief_overall
        if _market_scout is None:
            from types import SimpleNamespace
            _market_scout = SimpleNamespace(
                full_name="Market Consensus", role="PROFESSIONAL_SCOUT",
                judging_player_ability=MARKET_BELIEF_JPA * 5)
        # Market eye keeps the prime-age centre: an agent's ask must
        # not collapse because his client is currently unsigned (the
        # GM scout prior in scouting_profiles is pool-conditional).
        return float(belief_overall(player, scout=_market_scout,
                                    prior_mu=75.0))
    except Exception:
        # Fail closed + loud (pass-2 lane C): market prior centre,
        # never sealed truth -- a belief failure used to price the
        # ask exactly off true overall.
        import logging
        logging.getLogger(__name__).exception(
            "_public_belief_overall failed for %s; using prior centre",
            getattr(player, "full_name", "?"))
        return 75.0


def _performance_adj(player) -> float:
    """Public production vs positional expectation, in ovr points.

    Bounded +/-MARKET_PERF_MAX and shrunk by sample size; 0 with no
    meaningful sample (prospects, season start). This is information
    every club and the user can see on the stats page -- pricing it in
    is not a fog leak."""
    try:
        pos = str(getattr(getattr(player, "primary_position", None),
                          "value", "") or "").upper()
        st = getattr(player, "stats", None)
        # Authoritative season totals live on the flat Player fields;
        # .stats is the secondary store (advanced_metrics mirror).
        gp = max(int(getattr(player, "games_played", 0) or 0),
                 int(getattr(st, "games_played", 0) or 0))
        if gp < 10:
            # Day-one / early-season: last season's public line is
            # what the market actually prices (Lane C 2026-12-29 --
            # generated pool now seeds prior_season_stats). Without
            # this, generation pricing had NO performance signal and
            # star salaries were pure belief-shrinkage noise.
            _prior = getattr(player, "prior_season_stats", None)
            if _prior is not None and int(
                    getattr(_prior, "games_played", 0) or 0) >= 10:
                st = _prior
                gp = int(_prior.games_played)
        if pos.startswith("G"):
            if gp < 10:
                return 0.0
            sv = float(getattr(st, "save_percentage", 0) or 0)
            if sv <= 0:
                sa = float(getattr(st, "shots_against", 0) or 0)
                sv = (float(getattr(st, "saves", 0) or 0) / sa
                      if sa > 0 else 0.0)
            if sv <= 0:
                return 0.0
            adj = (sv - 0.905) * 150.0
            return max(-MARKET_PERF_MAX, min(
                MARKET_PERF_MAX, adj * gp / (gp + 20.0)))
        if gp < 10:
            return 0.0
        pts = max(int(getattr(player, "points", 0) or 0),
                  int(getattr(st, "points", 0) or 0))
        ppg = float(pts) / gp
        if pos in ("D", "LD", "RD"):
            adj = (ppg - 0.32) * 7.0
        else:
            adj = (ppg - 0.55) * 5.5
        return max(-MARKET_PERF_MAX, min(
            MARKET_PERF_MAX, adj * gp / (gp + 25.0)))
    except Exception:
        return 0.0


def perceived_value_overall(player) -> float:
    """What the market believes this player is (public belief +
    performance), on the 1-100 scale. The pricing input for asks --
    NOT the sealed true overall."""
    belief = _public_belief_overall(player)
    return 75.0 + MARKET_SHRINK * (belief - 75.0) + _performance_adj(player)


def _agent_noise(player) -> float:
    """Seeded-stable market idiosyncrasy for this player this age-year."""
    try:
        pid = getattr(player, "id", None) or getattr(
            player, "full_name", "?")
        age = int(getattr(player, "age", 27) or 27)
        key = (str(pid), age)
        v = _agent_noise_cache.get(key)
        if v is None:
            v = random.Random(
                f"market-ask|{pid}|{age}").gauss(
                    0.0, MARKET_AGENT_NOISE_SD)
            # Seeded-pure memo; cap lowered 65536->16384 (pass-3
            # RSS slope) with oldest-half eviction.  Bit-identical.
            if len(_agent_noise_cache) >= 16384:
                for _old in list(_agent_noise_cache)[:8192]:
                    del _agent_noise_cache[_old]
            _agent_noise_cache[key] = v
        return v
    except Exception:
        return 0.0


def market_pricing_overall(player) -> int:
    """Overall fed to the ask curve: perceived value + agent noise,
    clamped to the curve's sane range. Same player, same age-year ->
    same ask on every path (user talks, AI FA, extensions, UI)."""
    try:
        v = perceived_value_overall(player) + _agent_noise(player)
    except Exception:
        v = 75.0
    return int(round(max(40.0, min(99.0, v))))


def salary_prior_weight(player, perceiver_team=None) -> float:
    """Bounded weight an AI valuation may put on the salary signal.

    Salary now mostly encodes public belief + performance, so it is a
    legitimate market prior -- but capped at 15% and decaying with how
    much the perceiver actually knows: filed-report viewings and games
    played this season both shrink it toward 0. Own players: exact
    knowledge, no prior. Never raises."""
    try:
        from scouting_profiles import is_own_player, _report_viewings
        if perceiver_team is not None and is_own_player(
                player, perceiver_team):
            return 0.0
        viewings = _report_viewings(player, perceiver_team)
    except Exception:
        viewings = 0
    try:
        gp = max(int(getattr(player, "games_played", 0) or 0),
                 int(getattr(getattr(player, "stats", None),
                             "games_played", 0) or 0))
    except Exception:
        gp = 0
    w = 0.15 / (1.0 + viewings / 3.0) / (1.0 + gp / 40.0)
    return max(0.0, min(0.15, w))


# ---------------------------------------------------------------------------
# Generation-stock perceived pricing (prompt-pack lane C second pass,
# 2026-12-27; supersedes the first-pass idiosyncrasy noise).
#
# Root cause of the remaining salary leak (partial r(salary,true|
# displayed,age) .527/.513 at JPA13 after sd=0.35 noise): day-one
# salary was truth-priced twice over -- determine_contract_info gated
# category/factor on player.overall_rating(), and slot generation
# best-of-12 selected/steered candidates by that truth-priced salary
# fit, erasing contract idiosyncrasy. Noise on a truth price only
# dilutes the side channel; it does not close it.
#
# Now generation salary derives from PERCEIVED/public inputs only:
#   pricing_ovr = mu + GEN_PRICING_EXPAND*(perceived - mu)
#                 + agent_noise + pedigree_adj
# where mu/perceived use the card-visible age/status prior
# (scouting_profiles.belief_prior_mu) through the market-consensus
# eye, perceived adds public performance, agent_noise is the seeded
# market idiosyncrasy asks already use, pedigree_adj reads the
# public draft_position label, and a position multiplier mirrors
# base_ask_dollars. The CONTRACT_VALUES gates then price that
# perceived overall (determine_contract_info pricing_overall=, which
# never reads sealed truth), term/two-way/AHL money/clauses follow
# the same perceived category, and each NHL club's non-ELC money is
# rescaled to its PUBLIC payroll posture (real_cap_data target x
# GEN_PAYROLL_TARGET_SCALE, calibrated to the pre-change payroll
# mean) -- not to the truth-priced slot sum. FA/org/draft pools price
# raw perceived. Slot generation no longer selects/steers/commits by
# salary fit (database_generator), so no truth-priced salary feeds
# back into who is generated.
#
# GEN_PRICING_EXPAND partially undoes belief shrinkage
# (k~0.78 x MARKET_SHRINK 0.85) so salary dispersion/star-money
# shape survives perceived pricing -- the first-pass probe's
# ask-curve reprice destroyed it (max $11.2M, zero >=$14M) because
# the ask curve, not perceived pricing itself, compresses the top.
# Probe: qa_promptpack_laneC/probe_secondpass.py (both census seeds).
# ---------------------------------------------------------------------------
GEN_PRICING_EXPAND = 1.08  # hub-footage lane C: undoes belief shrinkage now that the consensus eye is bias-free with viewings (the 2026-12-29 pricing-95 tail came from the old wide-noise eye, not the expansion)
GEN_PAYROLL_TARGET_SCALE = 0.96
# Fantasy-draft pool (2026-12-29 film census, seeds 42/7): priced to
# real cap posture, the pool's drafted best-23 averaged $90.4M
# against the $104M cap (max $99.1M, 0/32 over) -- the cap never
# bound and every club finished ~$14M under. A fantasy start is an
# even playing field with no dead cap, so its pool is shaped to a
# flat near-cap payroll per club instead of real-life posture:
# pool total ~= 32 x 95% of cap puts a drafted 23-man roster
# ~$95M, close enough that cap pressure actually prices stars
# against depth. Normal starts keep real posture untouched.
FANTASY_POOL_PAYROLL_TARGET_FRAC = 0.95


def _pedigree_adj(player) -> float:
    """Public draft pedigree in pricing-ovr points (draft_position
    label / draft_round only; generation deals it age-only)."""
    try:
        rnd = int(getattr(player, "draft_round", 0) or 0)
    except Exception:
        rnd = 0
    if not rnd:
        import re as _re
        label = str(getattr(player, "draft_position", "") or "")
        m = _re.search(r"Round\s*(\d+)", label)
        if m:
            rnd = int(m.group(1))
        elif "Undrafted" in label:
            return -1.0
        else:
            return 0.0
    return {1: 1.5, 2: 0.75, 3: 0.25}.get(rnd, -0.5)


# Hub-footage lane C: generation pricing used the JPA-9 market eye,
# 0.85 shrink and sd-3.5 agent noise -- a combined pricing sd of ~6
# OVR points around truth, wider than the salary curve's star slope,
# so day-one money inverted egregiously (83 OVR $9.43M over 89 OVR
# $8.4M; census worst was an 83 at $18.5M over an 89 at $5M). A signed
# contract is public information priced by a market that has watched
# the player for years: the generation eye is head-scout calibre
# (JPA 14), shrink is 0.95, and agent idiosyncrasy is sd 1.4. Fog is
# preserved (pricing still never reads sealed truth; a pricing miss
# of +/-3 OVR remains normal) but salary now rises with talent.
GEN_BELIEF_JPA = 14
GEN_MARKET_SHRINK = 0.95
GEN_AGENT_NOISE_SD = 1.4
_gen_market_scout = None


def _gen_agent_noise(player) -> float:
    """Seeded generation-market idiosyncrasy (separate stream from the
    ask noise so neither re-rolls the other)."""
    try:
        pid = getattr(player, "id", None) or getattr(
            player, "full_name", "?")
        age = int(getattr(player, "age", 27) or 27)
        return random.Random(
            f"gen-agent|{pid}|{age}").gauss(0.0, GEN_AGENT_NOISE_SD)
    except Exception:
        return 0.0


def generation_pricing_overall(player) -> float:
    """Perceived overall a day-one contract is priced from.

    Public inputs only: age/status prior centre, market-consensus
    belief, observed performance, draft pedigree, seeded agent
    noise. On belief-machinery failure it falls back to the prior
    centre -- never to sealed truth."""
    try:
        from scouting_profiles import belief_overall, belief_prior_mu
        mu = float(belief_prior_mu(player))
        global _gen_market_scout
        if _gen_market_scout is None:
            from types import SimpleNamespace
            _gen_market_scout = SimpleNamespace(
                full_name="Market Consensus", role="PROFESSIONAL_SCOUT",
                judging_player_ability=GEN_BELIEF_JPA * 5)
        belief = float(belief_overall(player, scout=_gen_market_scout,
                                      prior_mu=mu, viewings=6,
                                      bias_free=True))
    except Exception:
        mu, belief = 75.0, 75.0
    perceived = mu + GEN_MARKET_SHRINK * (belief - mu) \
        + _performance_adj(player)
    return (mu + GEN_PRICING_EXPAND * (perceived - mu)
            + _gen_agent_noise(player) + _pedigree_adj(player))


def _gen_position_mult(player) -> float:
    """Public position/archetype pay shape (PD-08 residual).

    Generation priced a goalie ABOVE an equal skater (+10%), so
    fresh top-5 salaries were goalie-heavy (89-OVR G at $17.3M over
    a 92-OVR skater at $15.5M) and archetype-blind pricing paid a
    90-OVR Depth Forward $13M / 83-OVR Grinder $12.3M. Real top
    goalie money sits well under top skater money, and depth/
    grinder identities never carry franchise AAVs. Archetype and
    position are public identity, so this stays fog-clean."""
    pos = str(getattr(getattr(player, "primary_position", None),
                      "value", "") or "").upper()
    if pos.startswith("G"):
        return 0.82
    arch = str(getattr(player, "archetype", "") or "")
    mult = {"Depth Forward": 0.55, "Enforcer": 0.50,
            "Grinder": 0.78, "Physical Defenseman": 0.90}.get(arch, 1.0)
    if pos.startswith("C"):
        mult *= 1.03
    return mult


def _gen_contract_terms(player, skill_tier="NHL_DEPTH"):
    """(pricing_ovr, raw_salary, years_remaining, two_way, ahl_salary)
    priced perceived-only, seeded-stable per player+age."""
    from player_generator import PlayerGenerator, aged_years_remaining
    age = int(getattr(player, "age", 27) or 27)
    pid = getattr(player, "id", None) or getattr(player, "full_name", "?")
    pricing = generation_pricing_overall(player)
    rng = random.Random(f"gen-perceived|{pid}|{age}")
    sal, yrs, two_way, ahl_sal = PlayerGenerator().determine_contract_info(
        player, skill_tier, pricing_overall=pricing, rng=rng)
    if age > 24 and "AHL" not in str(skill_tier):
        sal = int(sal * _gen_position_mult(player))
    years = aged_years_remaining(
        yrs, age, sal,
        rng=random.Random(f"gen-perceived-term|{pid}|{age}"))
    return pricing, int(sal), int(years), bool(two_way), int(ahl_sal)


def reset_contract_terms(player) -> None:
    """Clear what belonged to his last deal, before a new one is written.

    Salary, years and signing bonus are the signing's own to set; clauses,
    the farm salary and the entry-level marker were negotiated in the old
    contract and end with it."""
    contract = player.contract
    fresh = type(contract)()
    for name in ("performance_bonus", "no_trade_clause",
                 "no_movement_clause", "modified_ntc_teams", "no_trade_list",
                 "ntc_waiver_for", "two_way", "ahl_salary", "entry_level",
                 "pending_extension_salary", "pending_extension_years",
                 "pending_extension_base_salary", "modified_ntc_approved"):
        if hasattr(fresh, name):
            setattr(contract, name, getattr(fresh, name))
    player.elc_slides_used = 0
    player.elc_seasons_completed = 0


def _assign_gen_contract(player, terms, salary, with_clause=False,
                         signed=True) -> None:
    pricing, _raw, years, two_way, ahl_sal = terms
    c = getattr(player, "contract", None)
    if c is None:
        return
    age = int(getattr(player, "age", 27) or 27)
    try:
        floor_sal = int(league_minimum_salary())
    except Exception:
        floor_sal = 850_000
    # PD-08: generation top-salary cap (CBA max is 20% of cap,
    # but no day-one deal should open at the legal max).
    ceil_sal = 17_500_000
    if age <= 24:
        try:
            ceil_sal = min(ceil_sal, int(elc_max_salary(3 if age <= 21 else 2)))
        except Exception:
            pass
    sal = int(round(float(salary) / 25_000.0) * 25_000)
    c.salary = max(floor_sal, min(ceil_sal, sal))
    c.years_remaining = years
    c.entry_level = signed and age <= 24
    if c.entry_level:
        # Priced as an entry-level deal, so it is one: three years signed
        # at 18 to 21, two at 22 or 23, one at 24.
        c.years_remaining = min(years, 3 if age <= 21 else
                                2 if age <= 23 else 1)
    c.two_way = two_way
    c.ahl_salary = ahl_sal
    # Clauses follow perceived leverage + public UFA eligibility,
    # never the truth-gated clause_demand_score generation used to
    # stamp in _generate_contract.
    c.no_trade_clause = False
    c.no_movement_clause = False
    c.modified_ntc_teams = 0
    c.no_trade_list = []
    c.ntc_waiver_for = ""
    if with_clause:
        try:
            svc = int(getattr(player, "seasons_played", 0) or 0)
        except Exception:
            svc = 0
        if age >= 27 or svc >= 7:
            demand = 0.45 if pricing >= 85 else (
                0.25 if pricing >= 80 else 0.10)
            if age >= 32:
                demand += 0.25
            elif age >= 29:
                demand += 0.15
            pid = getattr(player, "id", None) or getattr(
                player, "full_name", "?")
            rng = random.Random(f"gen-perceived-clause|{pid}|{age}")
            if rng.random() < demand * 0.95:
                if pricing >= 86 and rng.random() < 0.35:
                    c.no_movement_clause = True
                elif rng.random() < 0.55:
                    c.no_trade_clause = True
                    c.modified_ntc_teams = rng.choice(
                        [8, 10, 12, 15, 16, 20])
                else:
                    c.no_trade_clause = True


def _public_payroll_target(team):
    """Day-one payroll target from public club posture, or None for
    a club real_cap_data does not know (synthetic callers only;
    generated NHL clubs are all known)."""
    try:
        import real_cap_data as _rcd
        key = _rcd._team_key(team)
        if key not in _rcd.DEAD_CAP_2026_27:
            return None
        return int(GEN_PAYROLL_TARGET_SCALE * (
            DEFAULT_CAP - _rcd.total_dead_cap(key)
            - _rcd.target_cap_room(key)))
    except Exception:
        return None


def generation_band_ceiling(pricing, player=None) -> int:
    """Max day-one salary a perceived/pricing overall may carry.

    Single table for roster repricing AND the salary-floor lift:
    the floor backstop used to lift any deal toward $20.5M, and
    repricing relaxed to the CBA max when a payroll target was
    unreachable -- both minted $16M depth (77 OVR) deals. Band
    shape is the invariant; payroll target is not."""
    try:
        pricing = float(pricing)
    except Exception:
        pricing = 75.0
    if pricing >= 97:
        ceil = int(DEFAULT_CAP * 0.20)
    elif pricing >= 93:
        ceil = 17_000_000
    elif pricing >= 90:
        ceil = 15_500_000
    elif pricing >= 87:
        ceil = 13_000_000
    elif pricing >= 85:
        ceil = 11_000_000
    elif pricing >= 82:
        ceil = 9_500_000
    elif pricing >= 80:
        ceil = 7_500_000
    elif pricing >= 77:
        ceil = 6_000_000
    elif pricing >= 74:
        ceil = 4_500_000
    else:
        ceil = 3_000_000
    if player is not None:
        # PD-08 top-salary shape: public identity caps the band --
        # no $13M Depth Forward, no $17M goalie over a 92 skater.
        pos = str(getattr(getattr(player, "primary_position", None),
                          "value", "") or "").upper()
        arch = str(getattr(player, "archetype", "") or "")
        if pos.startswith("G"):
            ceil = min(ceil, 12_500_000)
        elif arch in ("Depth Forward", "Enforcer"):
            ceil = min(ceil, 6_000_000)
        elif arch == "Grinder":
            ceil = min(ceil, 9_500_000)
    return ceil


def _reprice_roster(team, fantasy_draft=False) -> None:
    roster = list(getattr(team, "roster", None) or [])
    rows = [(p, _gen_contract_terms(p)) for p in roster]
    if not rows:
        return
    if fantasy_draft:
        # Even-field pool: flat near-cap target for every club (see
        # FANTASY_POOL_PAYROLL_TARGET_FRAC), no real-life posture.
        target = int(DEFAULT_CAP * FANTASY_POOL_PAYROLL_TARGET_FRAC)
    else:
        target = _public_payroll_target(team)
    if target is None:
        # Unknown/synthetic club: no public posture exists, preserve
        # its current payroll total (first-pass behaviour). Generated
        # NHL clubs never take this branch.
        target = sum(int(getattr(getattr(p, "contract", None),
                                 "salary", 0) or 0) for p in roster)
    elc = [(p, t) for p, t in rows if int(getattr(p, "age", 27) or 27) <= 24]
    non = [(p, t) for p, t in rows if int(getattr(p, "age", 27) or 27) > 24]
    for p, t in elc:
        _assign_gen_contract(p, t, t[1], with_clause=True)
    if not non:
        return
    elc_total = sum(int(p.contract.salary) for p, _t in elc)
    non_target = max(0, target - elc_total)
    try:
        floor_sal = int(league_minimum_salary())
    except Exception:
        floor_sal = 850_000
    ceil_sal = int(DEFAULT_CAP * 0.20)
    # Per-player ceiling by PRICING band (Lane C 2026-12-29): the
    # old uniform 20%-of-cap ceiling let payroll-target rescaling
    # stamp $20.8M on perceived-75 depth (footage-adjacent tail:
    # 75-79 OVR max $20.4M) while true stars sat at $4.9M. A
    # player's scaled deal now stays inside what his perceived
    # band could plausibly sign; residual redistributes to players
    # still under their band ceiling.
    _band_ceil = generation_band_ceiling
    ceilings = [_band_ceil(float(t[0]), _p) for _p, t in non]
    raw = [float(t[1]) for _p, t in non]

    def _waterfill(values, caps, goal):
        """Move values to sum to goal, distributing the residual
        PROPORTIONALLY to current salary within [floor, cap] bounds.
        Hub-footage lane C: the old loop clamped everyone to their
        band ceiling (depth pinned at exactly $4.0M) and then dumped
        the whole residual on the single largest deal, minting an
        $18.5M lottery contract while stars sat at the floor.
        Proportional distribution preserves the salary shape the
        pricing curve dealt."""
        vals = [max(floor_sal, min(c, v)) for v, c in zip(values, caps)]
        for _ in range(50):
            residual = goal - sum(vals)
            if abs(residual) < 1.0:
                break
            if residual > 0:
                idx = [i for i in range(len(vals)) if vals[i] < caps[i] - 1]
            else:
                idx = [i for i in range(len(vals)) if vals[i] > floor_sal + 1]
            if not idx:
                break
            weights = [max(vals[i], floor_sal) for i in idx]
            wsum = sum(weights) or 1.0
            moved = 0.0
            for i, w in zip(idx, weights):
                share = residual * w / wsum
                if residual > 0:
                    share = min(share, caps[i] - vals[i])
                else:
                    share = max(share, floor_sal - vals[i])
                vals[i] += share
                moved += share
            if abs(moved) < 1.0:
                break
        return vals

    scaled = _waterfill(raw, ceilings, non_target)
    # Band shape is the invariant (lane A): if the payroll target is
    # unreachable inside the bands, relax at most +25% and then stop
    # under target. The old +60%/CBA-max relaxation is what paid a
    # 77-OVR depth player $16.2M to hit a club payroll number.
    for _mult in (1.25,):
        if sum(scaled) >= non_target - 1:
            break
        # Identity caps (goalie/depth/grinder) do not relax.
        caps = [min(ceil_sal, 17_500_000, int(c * _mult),
                    _band_ceil(99, _p))
                for c, (_p, _t) in zip(ceilings, non)]
        scaled = _waterfill(scaled, caps, non_target)
        ceilings = caps
    rounded = [max(floor_sal, min(c,
                   int(round(v / 25_000.0) * 25_000)))
               for v, c in zip(scaled, ceilings)]
    # Exact-target residual in 25k units, proportional to salary.
    residual = non_target - sum(rounded)
    while abs(residual) >= 25_000:
        step_sign = 1 if residual > 0 else -1
        idx = [i for i in range(len(rounded))
               if (rounded[i] + step_sign * 25_000 <= ceilings[i]
                   if step_sign > 0
                   else rounded[i] - 25_000 >= floor_sal)]
        if not idx:
            break
        units = abs(residual) // 25_000
        weights = [max(rounded[i], floor_sal) for i in idx]
        wsum = sum(weights) or 1.0
        alloc = {i: int(units * w / wsum) for i, w in zip(idx, weights)}
        leftover = units - sum(alloc.values())
        for i in sorted(idx, key=lambda i: -rounded[i]):
            if leftover <= 0:
                break
            alloc[i] += 1
            leftover -= 1
        moved_units = 0
        for i in idx:
            room_units = ((ceilings[i] - rounded[i]) // 25_000
                          if step_sign > 0
                          else (rounded[i] - floor_sal) // 25_000)
            take = max(0, min(alloc[i], room_units))
            rounded[i] += step_sign * take * 25_000
            moved_units += take
        if not moved_units:
            break
        residual = non_target - sum(rounded)
    if residual:
        # Sub-25k remainder (synthetic targets): park it on the
        # largest deal; _assign_gen_contract rounds to 25k anyway.
        i = max(range(len(rounded)), key=lambda i: rounded[i])
        rounded[i] = max(floor_sal, min(ceilings[i], rounded[i] + residual))
    for (p, t), sal in zip(non, rounded):
        _assign_gen_contract(p, t, sal, with_clause=True)


def apply_generation_perceived_salaries(teams, free_agents=None,
                                        draft_prospects=None,
                                        fantasy_draft=False) -> None:
    """Price every day-one contract from perceived/public inputs.

    NHL roster (rescaled to public club posture, or to the flat
    near-cap fantasy-pool target when ``fantasy_draft``), org
    AHL/prospect pools, free agents and draft prospects (raw
    perceived). Talent quotas are untouched -- this runs after
    assembly/rarity and reads no sealed truth beyond the
    scout-belief channel itself. Raises on failure so the
    generation call site can log it rather than silently leaving
    truth-priced deals in place."""
    for team in teams or []:
        if getattr(team, "league_name", "") not in (
                "", "National Hockey League"):
            continue
        _reprice_roster(team, fantasy_draft=fantasy_draft)
        for p in list(getattr(team, "ahl_roster", None) or []):
            t = _gen_contract_terms(p, "AHL_VETERAN")
            _assign_gen_contract(p, t, t[1])
        for p in list(getattr(team, "prospects", None) or []):
            t = _gen_contract_terms(p)
            _assign_gen_contract(p, t, t[1])
    for p in list(free_agents or []):
        t = _gen_contract_terms(p)
        _assign_gen_contract(p, t, t[1], with_clause=True, signed=False)
    for p in list(draft_prospects or []):
        # Unsigned draft pool: reprice the ELC-band salary perceived,
        # keep the generated term structure (age-only ELC table).
        _yrs = getattr(getattr(p, "contract", None),
                       "years_remaining", None)
        t = _gen_contract_terms(p)
        _assign_gen_contract(p, t, t[1], signed=False)
        if _yrs is not None:
            p.contract.years_remaining = _yrs


# Back-compat name (first-pass idiosyncrasy pass; semantics are now
# perceived pricing above).
apply_generation_salary_idiosyncrasy = apply_generation_perceived_salaries


def elc_max_salary(contract_years=3, season_year=None) -> int:
    """Max flat salary for an ELC signed in the given season.

    The game models one salary for every year of a contract, so the
    faithful ceiling is the FIRST season's max -- the binding year,
    since the per-season max only rises after that.
    """
    return elc_max_annual_comp(season_year)


# 9.4 maximum minor-league compensation on an ELC, by draft year
# (MOU table: 2026/27 -> $87.5k; 2028/29 -> $90k; 2030 -> $92.5k).
def elc_minor_salary_max(draft_year=None) -> int:
    """Max AHL salary on an ELC for a prospect of the given draft year."""
    try:
        dy = int(draft_year if draft_year is not None
                 else _season_year_or_current())
    except (TypeError, ValueError):
        dy = _season_year_or_current()
    if dy >= 2030:
        return 92_500
    if dy >= 2028:
        return 90_000
    if dy >= 2026:
        return 87_500
    if dy >= 2024:
        return 85_000
    if dy >= 2022:
        return 82_500
    return 80_000

# New-CBA maximum contract term: 7 years re-signing with the same club,
# 6 years signing elsewhere as a free agent (was 8/7). Existing deals are
# grandfathered; these gate NEW contracts only.
MAX_TERM_RESIGN = 7
MAX_TERM_EXTERNAL = 6

# New-CBA AHL rule: a 19-year-old CHL player drafted in the FIRST ROUND
# may be loaned to the AHL. 18-year-olds and later-round picks still go
# back to junior. No per-team limit.
AHL_CHL_MIN_AGE = 19
AHL_CHL_FIRST_ROUND_ONLY = True


def _season_year_or_current(season_year=None) -> int:
    """Normalize a season_year; None means the career's current season
    (the PC clock only when no league exists)."""
    if type(season_year) is int:
        # Pass8 laneC perf: int(int) is identity; bool (type is not
        # int) and other numerics keep the conversion path below.
        return season_year
    if season_year is not None:
        try:
            return int(season_year)
        except (TypeError, ValueError):
            pass
    try:
        from game_classes import current_season_year
        _live = current_season_year()
        if _live:
            return int(_live)
    except Exception:
        pass
    from datetime import date as _date
    _today = _date.today()
    # The NHL season turns over in September.
    return _today.year if _today.month >= 9 else _today.year - 1


def league_minimum_salary(season_year=None) -> int:
    """New-CBA league minimum for a season_year (2026 == 2026-27).

    Seasons before 2026 use the old $775k; seasons past the CBA window
    hold at $1M. Existing contracts are grandfathered -- callers must
    only apply this to NEW deals.
    """
    sy = _season_year_or_current(season_year)
    if sy < 2026:
        return LEAGUE_MINIMUM_SALARY
    if sy > 2029:
        return 1_000_000
    return MINIMUM_SALARY_SCHEDULE.get(sy, 1_000_000)


def burial_exemption(season_year=None) -> int:
    """Burial exemption (league minimum + $375k) for a season.

    Real NHL CBA Article 50.5: a team burying a one-way contract in the
    minors gets cap relief equal to the league minimum salary + $375,000
    (the "Burying Threshold"). E.g. 2026-27: $850k + $375k = $1.225M.
    """
    return 375_000 + league_minimum_salary(season_year)


# ---------------------------------------------------------------------------
# Entry-level contract negotiation
# ---------------------------------------------------------------------------
# An ELC is the one deal a prospect's camp actually negotiates: base salary
# inside the ELC band, a signing bonus (capped at 10% of base -- the real
# CBA's signing-bonus limit), and attainable performance bonuses
# (Schedule-A style, capped at $1M/yr). Term is NOT negotiable: it follows
# the signing-age table. All tuning here is a judgment call -- flag before
# changing.

ELC_SIGNING_BONUS_PCT = 0.10   # of base salary, per year
ELC_PERF_BONUS_MAX = 1_000_000  # per year, Schedule-A style
ELC_BASE_RESPECT = 0.80       # base < 80% of the ask's base -> insult, rejected
ELC_BONUS_WEIGHT = 0.5         # bonuses aren't guaranteed money


def elc_years_for_age(age) -> int:
    """Number of ELC years for a signing age (CBA 9.1(b) chart).

    18-21 -> 3 years; 22-23 -> 2 years; 24 -> 1 year; 25+ -> 0, meaning
    NOT in the Entry Level System at all. (The new CBA removed the old
    European 25-27 one-year exception, so this is uniform for every
    prospect.) Callers MUST refuse an ELC offer when this returns 0 --
    never clamp or fall through.
    """
    try:
        a = int(age or 0)
    except Exception:
        return 3
    if a <= 21:
        return 3
    if a <= 23:
        return 2
    if a == 24:
        return 1
    return 0


def elc_band(age, season_year=None):
    """(floor, ceiling, years) for an ELC signed at this age.

    Floor is the league minimum; ceiling is the 9.3(a) max annual
    compensation for the signing season. years == 0 means the player is
    NOT ELC-eligible (25+) -- the caller must refuse the offer.
    """
    years = elc_years_for_age(age)
    floor = int(league_minimum_salary(season_year))
    ceil = int(elc_max_annual_comp(season_year))
    return max(0, floor), max(floor, ceil), years


def _turns_20_late_in_signing_year(birth_date, signing_year) -> bool:
    """The 9.1(d) slide exception: a nominal 19-year-old (Sept-15 age)
    who turns 20 between September 16 and December 31 of the signing
    year never gets the automatic extension."""
    try:
        parts = str(birth_date or "").strip().split("-")
        by, bm, bd = int(parts[0]), int(parts[1]), int(parts[2])
        sy = int(signing_year)
    except (ValueError, TypeError, AttributeError, IndexError):
        return False
    if by != sy - 20:
        return False
    return (bm, bd) >= (9, 16)


def elc_slide_applies(signing_sept15_age, slides_used, seasons_completed,
                      nhl_games_this_season, birth_date=None,
                      signing_year=None) -> bool:
    """Whether an ELC slides at this season rollover (CBA 9.1(d)).

    - Signed at 18 or 19 (Sept-15 age) and played fewer than 10 NHL
      games in the first season under the SPC -> extend one year.
    - Signed at 18, slid after year one, fewer than 10 NHL games in the
      second season -> extend one more year (the double slide). The
      second slide REQUIRES the first: seasons_completed must equal
      slides_used (a slide happens at most once per completed season,
      only in the first one/two seasons).
    - Exception: a nominal 19-year-old who turns 20 between Sept 16 and
      Dec 31 of the signing year is never slide-eligible.
    Sliding extends Paragraph 1 salary and bonuses but NOT the signing
    bonus (already paid); the game models that by extending years only.
    """
    try:
        age = int(signing_sept15_age)
        used = int(slides_used or 0)
        done = int(seasons_completed or 0)
        gp = int(nhl_games_this_season or 0)
    except (TypeError, ValueError):
        return False
    if gp >= 10:
        return False
    if done != used:
        return False
    if age == 18:
        return done < 2
    if age == 19:
        if _turns_20_late_in_signing_year(birth_date, signing_year):
            return False
        return done < 1
    return False


def elc_prospect_ask(player, season_year=None) -> Dict:
    """The prospect camp's opening ask: salary, signing_bonus,
    performance_bonus, plus a flavor line.

    Pedigree anchors it (overall_pick / draft_round): a top-5 pick's camp
    asks for the max, a 7th-rounder's takes the floor. Selfishness
    (1-100, dealt at generation) pushes the ask up; anything unselfish
    pulls it toward the floor. All clamped to the ELC band.

    The band uses the CBA 9.2 Sept-15 signing age (deferred import --
    salary_cap_system can't import draft_generator at module level).
    """
    try:
        age = int(getattr(player, "age", 20) or 20)
    except Exception:
        age = 20
    try:
        from draft_generator import age_on_sept15 as _s15
        _sv = _s15(getattr(player, "birth_date", ""), season_year)
        if _sv is not None:
            age = _sv
    except Exception:
        pass
    floor, ceil, years = elc_band(age, season_year)
    span = max(1, ceil - floor)

    try:
        pick = int(getattr(player, "overall_pick", 0) or 0)
    except Exception:
        pick = 0
    try:
        rnd = int(getattr(player, "draft_round", 0) or 0)
    except Exception:
        rnd = 0
    if pick >= 1:
        if pick <= 5:
            pedigree, plabel = 1.0, "top-5 pick"
        elif pick <= 32:
            pedigree, plabel = 0.85, "first-rounder"
        elif pick <= 64:
            pedigree, plabel = 0.65, "second-rounder"
        elif pick <= 96:
            pedigree, plabel = 0.45, "third-rounder"
        else:
            pedigree, plabel = 0.25, "late-round pick"
    elif rnd >= 1:
        pedigree = {1: 0.85, 2: 0.65, 3: 0.45}.get(rnd, 0.25)
        plabel = {1: "first-rounder", 2: "second-rounder",
                  3: "third-rounder"}.get(rnd, "late-round pick")
    else:
        pedigree, plabel = 0.15, "undrafted free agent"

    try:
        selfish = float(getattr(player, "selfishness", 50) or 50)
    except Exception:
        selfish = 50.0
    selfish = max(1.0, min(100.0, selfish))

    ask_salary = floor + span * pedigree
    # Selfishness swings the ask up to +/-15% of the band around neutral.
    ask_salary += span * 0.15 * ((selfish - 50.0) / 50.0)
    ask_salary = max(floor, min(ceil, int(round(ask_salary))))

    if pick >= 1 and pick <= 32:
        ask_signing = int(round(ask_salary * ELC_SIGNING_BONUS_PCT))
    elif rnd in (2, 3) or (64 < pick <= 96):
        ask_signing = int(round(ask_salary * ELC_SIGNING_BONUS_PCT * 0.5))
    else:
        ask_signing = 0

    if pick >= 1 and pick <= 10:
        ask_perf = ELC_PERF_BONUS_MAX
    elif (pick >= 1 and pick <= 32) or rnd == 1:
        ask_perf = ELC_PERF_BONUS_MAX // 2
    elif rnd in (2, 3):
        ask_perf = ELC_PERF_BONUS_MAX // 4
    else:
        ask_perf = 0

    if pedigree >= 0.85:
        flavor = (f"As a {plabel}, his camp expects the full ELC -- max "
                  f"base, max signing bonus, and performance bonuses.")
    elif pedigree >= 0.45:
        flavor = (f"A {plabel}: his camp wants a strong ELC but knows "
                  f"he has to earn the top of the band.")
    else:
        flavor = (f"A {plabel}, he's just happy for the opportunity -- "
                  f"his camp isn't driving a hard bargain.")
    if selfish >= 70:
        flavor += " He's known to look after himself at the table."
    elif selfish <= 30:
        flavor += " By all accounts he's an easy sign."
    return {
        "salary": ask_salary,
        "signing_bonus": ask_signing,
        "performance_bonus": ask_perf,
        "years": years,
        "floor": floor,
        "ceiling": ceil,
        "flavor": flavor,
    }


def elc_offer_value(salary, signing_bonus, performance_bonus) -> int:
    """Comparable value of an ELC offer: base + signing bonus + half the
    performance bonus (bonuses aren't guaranteed money)."""
    try:
        return (int(salary or 0) + int(signing_bonus or 0)
                + int(int(performance_bonus or 0) * ELC_BONUS_WEIGHT))
    except Exception:
        return 0


def elc_handshake(ask: Dict, salary, signing_bonus, performance_bonus) -> Dict:
    """Resolve one ELC offer against the camp's ask.

    The base salary is the respect signal: meeting the ask's value signs
    him; a base that's clearly lowballed (< 80% of the ask's base) gets a
    flat rejection; anything in the neighborhood draws a counter at the
    full ask. Returns {verdict, counter, note}.
    """
    ask_value = elc_offer_value(ask["salary"], ask["signing_bonus"],
                                ask["performance_bonus"])
    offer_value = elc_offer_value(salary, signing_bonus, performance_bonus)
    if offer_value >= ask_value:
        return {"verdict": "accepted", "counter": None,
                "note": "The agent shakes your hand. Deal."}
    ask_base = ask["salary"] or 1
    if salary < ELC_BASE_RESPECT * ask_base and offer_value < 0.9 * ask_value:
        short = ask_value - offer_value
        return {"verdict": "rejected", "counter": None,
                "note": (f"Rejected -- you're about ${short:,} short of where "
                         f"his camp is. They'll listen to a better offer.")}
    return {"verdict": "counter", "counter": {
                "salary": ask["salary"],
                "signing_bonus": ask["signing_bonus"],
                "performance_bonus": ask["performance_bonus"],
                "years": ask["years"]},
            "note": ("Not quite -- the agent counters at his ask. "
                     "Take it or adjust your offer.")}


def max_contract_term(is_extension: bool) -> int:
    """New-CBA maximum term: 7 years to re-sign, 6 years externally."""
    return MAX_TERM_RESIGN if is_extension else MAX_TERM_EXTERNAL


def apply_extension_terms(contract, salary, years):
    """Record an agreed extension WITHOUT rewriting the current deal.

    Real NHL: an extension signed in the final year starts when the
    current contract expires -- the current cap hit stands until then.
    The old immediate rewrite let a club extend an expiring $10M star
    at 7x$6M in October and spend the freed $4M that same season
    (exploit lane 2026-12-25). With >=1 year remaining the new terms
    park as pending_* on the contract (save/load dumps contract
    __dict__, so they persist) and age_one_year activates them at
    expiry. An already-expired deal (years_remaining<=0, e.g. unsigned
    RFA) takes the new terms immediately. Returns "pending"/"immediate".
    """
    salary, years = int(salary), int(years)
    # Root terms validation (lane2 round 3): callers validated, the
    # mutation didn't -- negative salary / 99-year terms parked fine.
    if salary <= 0 or not (1 <= years <= MAX_TERM_RESIGN):
        raise ValueError(
            f"illegal extension terms: ${salary:,} x {years}y")
    if int(getattr(contract, "pending_extension_years", 0) or 0) > 0:
        raise ValueError("an extension is already signed")
    if int(getattr(contract, "years_remaining", 0) or 0) >= 1:
        contract.pending_extension_salary = salary
        contract.pending_extension_years = years
        contract.pending_extension_base_salary = int(
            getattr(contract, "salary", 0) or 0)
        return "pending"
    contract.salary = salary
    contract.years_remaining = years
    contract.pending_extension_salary = 0
    contract.pending_extension_years = 0
    contract.pending_extension_base_salary = 0
    return "immediate"


def has_pending_extension(player) -> bool:
    c = getattr(player, "contract", None)
    return bool(c is not None
                and int(getattr(c, "pending_extension_years", 0) or 0) > 0)


def _on_waiver_wire(p) -> bool:
    """True while a player sits on the waiver wire awaiting clearing."""
    try:
        return bool(getattr(p, "on_waivers", False)) and int(getattr(p, "waiver_days", 0) or 0) > 0
    except Exception:
        return False


def charge_signing_bonus(team, amount) -> bool:
    """Charge a signing bonus against the owner's cash budget (Eastside).

    Returns True when the bonus fits and was charged; False when the
    team can't afford it (caller should refuse the deal). Zero/negative
    amounts are no-ops returning True.
    """
    try:
        amount = int(amount or 0)
        if amount <= 0:
            return True
        if team is None:
            return False
        spender = getattr(team, "spend_bonus", None)
        if callable(spender):
            return bool(spender(amount))
        return False
    except Exception:
        return False


def _contract_aav(p) -> int:
    """Real-NHL cap hit: salary + signing bonus (both annual figures).

    The CBA counts ALL compensation in the AAV -- a $5M salary with a
    $2M signing bonus is a $7M cap hit, not $5M. Performance bonuses are
    excluded here (bonus cushion rules, not modeled).
    """
    try:
        contract = getattr(p, "contract", None)
        if contract is None:
            return 0
        # An expired deal (years_remaining <= 0: unsigned RFA holdout,
        # non-tendered farm hand) is not a cap charge -- real NHL, and
        # the old read billed clubs for dead contracts (VAN 2033: its
        # entire $1.12M buried charge was one expired AHL deal). A
        # missing years field (synthetic/test players) reads active.
        _yrs = getattr(contract, "years_remaining", None)
        if _yrs is not None:
            # Pass9 laneC perf: int fast paths; bool/float/str keep
            # the int(x or 0) conversion exactly (microbench -32%).
            if type(_yrs) is int:
                if _yrs <= 0:
                    return 0
            elif int(_yrs or 0) <= 0:
                return 0
        _sal = getattr(contract, "salary", 0)
        hit = _sal if type(_sal) is int and _sal > 0 \
            else max(0, int(_sal or 0))
        _bon = getattr(contract, "signing_bonus", 0)
        hit += _bon if type(_bon) is int and _bon > 0 \
            else max(0, int(_bon or 0))
        _ret = getattr(p, "retained_amount", 0)
        hit -= _ret if type(_ret) is int and _ret > 0 \
            else max(0, int(_ret or 0))
        return max(0, hit)
    except Exception:
        return 0


def _active_roster_hit(p) -> int:
    """Cap hit of a player on the NHL active roster: salary + signing bonus.

    Real NHL: the AAV counts ALL compensation. A $5M salary with a $2M
    signing bonus is a $7M cap hit.

    Wave B D45: the waiver wire no longer sheds cap space. A player on the
    wire counts his FULL hit until his waiver clears (real NHL). The old
    $0-while-on-wire rule was a loophole -- waive the $8M problem Monday,
    trade Tuesday at phantom space, reclaim him off the wire Thursday.
    Relief now comes only from the real outcomes: a claim (off the books
    entirely) or clearance + AHL assignment (burial rule). Waivers remain
    a logical compliance tool -- the day-advance blocker counts an
    in-flight wire at its expected post-clearing charge (compliance_charge)
    so corrective action isn't a soft-lock.
    """
    return _contract_aav(p)


def _expected_wire_charge(p) -> int:
    """Cap charge a wire player will carry once his waiver clears (D45).

    Clearance auto-assigns to the AHL (main.py waiver processing), so the
    burial rule applies: hit minus the burial exemption, two-way or
    not (a typical two-way NHL salary sits under the exemption and
    still drops to $0; a bridge/extension salary parked on a stale
    two_way flag no longer buries for free). The day-advance compliance blocker counts
    this expected charge -- an in-flight corrective waive doesn't
    hard-block the day. Trade validation and cap_space always use the
    real current charge (full hit on the wire).
    """
    try:
        contract = getattr(p, "contract", None)
        if contract is None:
            return 0
        # AAV (salary + signing bonus - retained), same as the minor-
        # league charge: salary-only undercounted bonus-heavy deals
        # and let an over-cap club pass the day gate on the wire.
        hit = _contract_aav(p)
        try:
            _bury = burial_exemption()
        except Exception:
            _bury = BURY_EXEMPTION
        return max(0, hit - _bury)
    except Exception:
        return 0


def _unique_roster_players(team):
    """(roster, ahl) de-duped by identity, roster wins: one body
    listed twice is charged once, not twice."""
    # Pass8 laneC perf: dict-comp identity dedupe, identical to the
    # seen-set loop (first-occurrence order, roster wins over AHL).
    roster_d = {id(p): p for p in (getattr(team, "roster", None) or [])}
    ahl_d = {id(p): p for p in (getattr(team, "ahl_roster", None) or [])
             if id(p) not in roster_d}
    return list(roster_d.values()), list(ahl_d.values())


def compliance_charge(team) -> int:
    """Cap charge for the day-advance compliance check (D45).

    Identical to total_cap_charge except players on the waiver wire count
    at their expected post-clearing charge (burial rule) instead of their
    full current hit: a pending corrective waive is corrective action in
    flight, not a reason to hard-block the day. Everything else -- trade
    validation, cap_space, the cap UI -- uses the real charge.
    """
    try:
        total = 0
        _roster, _ahl = _unique_roster_players(team)
        for p in _roster:
            try:
                total += (_expected_wire_charge(p) if _on_waiver_wire(p)
                          else _active_roster_hit(p))
            except Exception:
                continue
        for p in _ahl:
            try:
                total += minor_league_cap_charge(p)
            except Exception:
                continue
        return max(0, total) + int(dead_cap_charge(team) or 0)
    except Exception:
        return 0


def player_aav(p) -> int:
    """Public AAV: salary + signing bonus - retained (the cap hit).

    Every AI signing/promotion/trade affordability check must price a
    player at this, never at bare contract.salary: the bonus is cap
    money too, and a salary-only read understates the charge the day
    gate will enforce."""
    return _contract_aav(p)


def gate_charge(team) -> int:
    """The exact charge the day gate enforces: compliance_charge minus
    the cap-exempt emergency-filler charge. AI affordability checks
    that compare against anything else (roster salaries only, raw
    total) systematically overshoot by the buried + dead-cap money
    they ignored -- by 2033 in the native soak that was $10-26M of
    buyout dead cap per club, and clubs signed to the cap on a
    roster-salary basis landed $10M+ over at the gate."""
    try:
        filler = 0
        for p in (getattr(team, "roster", None) or []):
            if getattr(p, "emergency_filler", False):
                filler += _contract_aav(p)
        return max(0, int(compliance_charge(team) or 0) - filler)
    except Exception:
        return int(compliance_charge(team) or 0)


#: Real NHL summer rule: from July 1 through training camp a club may
#: exceed the cap by 10%; it must be compliant by opening night. The
#: window here is Jul 1-Sep 30 (preseason/camp); Oct 1 the hard ceiling
#: binds. Previously no path implemented it: signings/AI/UI all used
#: the hard ceiling year-round, so summer deals the real league allows
#: were refused everywhere.
SUMMER_OVERAGE_FRAC = 0.10


def is_summer_cap_window(current_date) -> bool:
    """True Jul 1-Sep 30 (the 10% summer overage window)."""
    try:
        return int(getattr(current_date, "month", 0)) in (7, 8, 9)
    except Exception:
        return False


def summer_ceiling(team, current_date=None) -> int:
    """Applicable base ceiling before LTIR: cap+10% in the summer
    window, else the hard cap. Cap-disabled sentinel gets no overage."""
    try:
        cap = int(getattr(team, "salary_cap", DEFAULT_CAP) or DEFAULT_CAP)
    except Exception:
        cap = DEFAULT_CAP
    if cap > MAX_CAP or not is_summer_cap_window(current_date):
        return cap
    return int(round(cap * (1.0 + SUMMER_OVERAGE_FRAC)))


def effective_ceiling(team, current_date=None) -> int:
    """Applicable ceiling + LTIR relief pool: the ceiling gate_charge
    must fit under. current_date=None keeps the hard ceiling (callers
    with no date in scope); pass the game date for the summer rule."""
    cap = summer_ceiling(team, current_date)
    try:
        import ir_system as _irs
        return cap + int(_irs.ltir_relief(team) or 0)
    except Exception:
        return cap


def cap_headroom(team, current_date=None) -> int:
    """Dollars a club can still add at the day gate (negative = over).

    THE affordability number for AI signings, recalls, claims and
    trade bids: effective_ceiling - gate_charge, i.e. buried one-way
    money, buyout/retained dead cap and signing bonuses are already
    spent. Roster-payroll arithmetic is not a substitute."""
    return effective_ceiling(team, current_date) - gate_charge(team)


def signing_fits(team, player, aav, years, season_year=None,
                 current_date=None):
    """Shared roster/cap guard for every signing path (offer sheet,
    UFA, RFA re-sign, human finalize). Returns (ok, reason).

    Terms: league minimum .. 20% of cap, and up to seven years for a
    club's own player, six for anyone else's. Cap: the DELTA
    this deal adds to gate_charge (new hit minus the charge the
    player already carries on this club) must fit cap_headroom --
    re-signing your own man cheaper always fits, signing a $10M UFA
    with $1M of room never does. Contracts: a player not already on
    an active SPC may not become the 51st. Fail closed on bad terms,
    open only if cap accounting itself is unavailable."""
    try:
        aav, years = int(aav), int(years)
    except (TypeError, ValueError):
        return False, "illegal_terms"
    try:
        cap = int(getattr(team, "salary_cap", DEFAULT_CAP) or DEFAULT_CAP)
    except Exception:
        cap = DEFAULT_CAP
    roster = getattr(team, "roster", None) or []
    ahl = getattr(team, "ahl_roster", None) or []
    own = any(player is p for p in (
        *roster, *ahl, *(getattr(team, "prospects", None) or []))) or (
        bool(getattr(player, "rights_team", ""))
        and player.rights_team == getattr(team, "team_name", None))
    if not (1 <= years <= max_contract_term(own)):
        return False, "illegal_terms"
    if aav < league_minimum_salary(season_year) or aav > int(0.20 * cap):
        return False, "illegal_terms"
    if any(player is p for p in roster):
        delta = aav - _active_roster_hit(player)
    elif any(player is p for p in ahl):
        try:
            bury = burial_exemption()
        except Exception:
            bury = BURY_EXEMPTION
        new_charge = max(0, aav - bury)
        delta = new_charge - minor_league_cap_charge(player)
    else:
        delta = aav
    try:
        if delta > cap_headroom(team, current_date):
            return False, "over_cap"
    except Exception:
        pass
    # 50-SPC limit: only binds a genuinely new contract.
    try:
        c = getattr(player, "contract", None)
        already = (c is not None
                   and int(getattr(c, "years_remaining", 0) or 0) > 0
                   and any(player is p for p in
                           list(roster) + list(ahl)
                           + list(getattr(team, "prospects", None) or [])))
        if not already:
            import roster_limits as _rl
            if _rl.spc_count(team) >= _rl.SPC_LIMIT:
                return False, "contract_limit"
    except Exception:
        pass
    return True, ""


def floor_space(team) -> int:
    """Cap payroll above the salary floor (negative when under it). D46."""
    try:
        return int(total_cap_charge(team) or 0) - salary_floor_for_team(team)
    except Exception:
        return 0


def minor_league_cap_charge(p) -> int:
    """Cap hit of a player under NHL contract assigned to the minors.

    Burial rule (CBA 50.5): (salary + signing bonus) minus the
    burial exemption counts, two-way or not. A typical two-way NHL
    salary is under the exemption, so it still counts $0; the old
    blanket two-way $0 let a high NHL salary (bridge deal, or an
    extension that kept the two_way flag) bury entirely for free. D45: the waiver-wire shed is gone everywhere -- a
    player on the wire counts his full hit until his waiver clears (see
    _active_roster_hit).
    """
    try:
        contract = getattr(p, "contract", None)
        if contract is None:
            return 0
        hit = _contract_aav(p)
        # New CBA: the burial exemption floats with the league minimum
        # ($375k + minimum => $1.225M in 2026-27).
        try:
            _bury = burial_exemption()
        except Exception:
            _bury = BURY_EXEMPTION
        return max(0, hit - _bury)
    except Exception:
        return 0


def roster_cap_charge(team) -> int:
    """Active-roster cap charge under the true NHL rule (Eastside logic).

    Only the NHL active roster counts at full salary. Prospects never
    count. Players under NHL contract in the minors follow the burial
    rule: hit minus the burial exemption (league minimum + $375k,
    $1.225M in 2026-27), two-way or not.

    Retained salary lowers the charge: a player carrying retained_amount
    (kept by his former club) counts salary - retained here, while the
    retaining club carries it as dead cap via retained_charge().
    """
    try:
        total = 0
        _roster, _ahl = _unique_roster_players(team)
        for p in _roster:
            total += _active_roster_hit(p)
        for p in _ahl:
            total += minor_league_cap_charge(p)
        return max(0, total)
    except Exception:
        return 0


def in_game_buyout_charge(team, season_year=None) -> int:
    """Current-season buyout cap hits created by in-game buyouts."""
    try:
        hits = getattr(team, "buyout_cap_hits", None) or {}
        norm = {}
        for k, v in hits.items():
            try:
                norm[int(k)] = int(v or 0)
            except Exception:
                continue
        if not norm:
            return 0
        if season_year is None:
            season_year = int(getattr(team, "_cap_season_year", 0) or 0) \
                or min(norm)
        # Only THIS season's hit counts -- summing every future year
        # charged a 6-year buyout six times over in year one.
        return max(0, int(norm.get(int(season_year), 0) or 0))
    except Exception:
        return 0


def seeded_buyout_charge(team) -> int:
    """Seeded real-life 2026-27 buyout penalties (0 if cleared/expired)."""
    try:
        return max(0, int(getattr(team, "real_buyout_cap", 0) or 0))
    except Exception:
        return 0


def seeded_retained_charge(team) -> int:
    """Seeded real-life 2026-27 retained-salary penalties."""
    try:
        return max(0, int(getattr(team, "real_retained_salary", 0) or 0))
    except Exception:
        return 0


def seeded_overage_charge(team) -> int:
    """Seeded real-life 2026-27 bonus-overage penalties."""
    try:
        return max(0, int(getattr(team, "real_bonus_overage", 0) or 0))
    except Exception:
        return 0


def retained_charge(team) -> int:
    """In-game retained-salary dead cap (real NHL retained transactions).

    Each entry in team.retained_salary is dead money for its remaining
    term; expired entries are dropped by League.end_of_season().
    """
    try:
        ledger = getattr(team, "retained_salary", None) or []
        # Negative entries are corrupt/exploit data, never cap relief.
        return int(sum(max(0, int(e.get("amount", 0) or 0))
                       for e in ledger
                       if int(e.get("seasons_remaining", 0) or 0) > 0))
    except Exception:
        return 0


def retention_slots_used(team) -> int:
    """Active retained-salary transactions (NHL max is 3 per club)."""
    try:
        ledger = getattr(team, "retained_salary", None) or []
        return sum(1 for e in ledger
                   if int(e.get("seasons_remaining", 0) or 0) > 0
                   and int(e.get("amount", 0) or 0) > 0)
    except Exception:
        return 0


def dead_cap_charge(team, season_year=None) -> int:
    """All dead-cap penalties: in-game buyouts + seeded real-life penalties
    + in-game retained salary."""
    return (in_game_buyout_charge(team, season_year)
            + seeded_buyout_charge(team)
            + seeded_retained_charge(team)
            + seeded_overage_charge(team)
            + retained_charge(team))


def total_cap_charge(team, season_year=None) -> int:
    """Total cap burden: roster salaries + dead cap."""
    return roster_cap_charge(team) + dead_cap_charge(team, season_year)


def cap_space(team, season_year=None) -> int:
    """Cap room remaining (negative when over the cap)."""
    try:
        cap = int(getattr(team, "salary_cap", DEFAULT_CAP) or DEFAULT_CAP)
    except Exception:
        cap = DEFAULT_CAP
    return cap - total_cap_charge(team, season_year)


def is_over_cap(team, season_year=None) -> bool:
    """True when the club's total cap charge exceeds its cap."""
    return cap_space(team, season_year) < 0


def waiver_shed_charge(team) -> int:
    """Cap dollars temporarily shed by players on the waiver wire.

    RETIRED by Wave B D45: the wire no longer sheds cap space (real NHL --
    a player on the wire counts his full hit until his waiver clears).
    Kept as a zero-returning shim because the cap UI and windows.py
    reference it; the compliance blocker now uses compliance_charge().
    """
    return 0


def cap_breakdown(team, season_year=None, current_date=None) -> Dict:
    """Full component breakdown for cap UI screens."""
    roster = roster_cap_charge(team)
    # Buried one-way money in the minors, shown separately for transparency
    # (it is already included in the roster charge above).
    try:
        buried = sum(minor_league_cap_charge(p)
                     for p in _unique_roster_players(team)[1])
    except Exception:
        buried = 0
    # Cap dollars temporarily shed by players sitting on the waiver wire.
    # Informational only -- retired by D45 (always 0; the wire counts its
    # full hit now). Key kept so cap UI screens don't KeyError.
    waivers_shed = waiver_shed_charge(team)
    buyouts = in_game_buyout_charge(team, season_year)
    s_buyout = seeded_buyout_charge(team)
    s_retained = seeded_retained_charge(team)
    s_overage = seeded_overage_charge(team)
    retained = retained_charge(team)
    try:
        cap = int(getattr(team, "salary_cap", DEFAULT_CAP) or DEFAULT_CAP)
    except Exception:
        cap = DEFAULT_CAP
    total = roster + buyouts + s_buyout + s_retained + s_overage + retained
    return {
        "cap": cap,
        "roster": roster,
        "buried": buried,
        "waivers_shed": waivers_shed,
        "buyouts": buyouts,
        "seeded_buyout": s_buyout,
        "seeded_retained": s_retained,
        "seeded_overage": s_overage,
        "retained": retained,
        "retention_slots": f"{retention_slots_used(team)}/3",
        "dead_cap": buyouts + s_buyout + s_retained + s_overage + retained,
        "total": total,
        "space": cap - total,
        "over_cap": (cap - total) < 0,
        # Summer rule (Jul 1-Sep 30): applicable ceiling is cap+10%;
        # UI/gates read these so they agree with signing_fits/AI.
        "summer_window": is_summer_cap_window(current_date),
        "summer_ceiling": summer_ceiling(team, current_date),
        "summer_space": summer_ceiling(team, current_date) - total,
        "over_applicable_ceiling":
            (summer_ceiling(team, current_date) - total) < 0,
        # D46: salary-floor keys. under_floor mirrors over_cap so the
        # day-advance floor gate reads one dict. Team floor, not
        # cap-derived: a universe pack's explicit floor ($37.2M on a
        # $60M cap) is the law its clubs were built under; the derived
        # $45M disagreed with the gate/AI compliance (PD-11).
        "floor": salary_floor_for_team(team),
        "floor_space": total - salary_floor_for_team(team),
        "under_floor": total < salary_floor_for_team(team),
    }



def planner_horizon_charges(team, season_year=0, horizon=3):
    """Full-money committed charge per horizon year (fresh-audit lane D).

    The planner previously summed roster contract.salary only, ignoring
    buried one-way money, buyout/retained/seeded dead cap, signing and
    performance bonuses, and signed-prospect commitments -- so its cap
    horizon understated pressure exactly where clubs get squeezed.
    This is THE planner money helper; components reuse the central
    accounting above (player_aav / minor_league_cap_charge /
    retained ledger / buyout ledger), never a parallel formula.

    Returns a list (index = years ahead, 0..horizon) of dicts:
    roster (AAV incl. signing bonus, net of retained_amount),
    buried (AHL one-way charge), signed_prospects (full AAV of signed
    prospects not already on roster/AHL -- a commitment, even though
    central cap charge excludes prospects until they dress),
    bonus (performance_bonus exposure: cushion/overage risk money,
    excluded from central AAV), buyout (in-game ledger by season),
    retained (in-game ledger by seasons_remaining), seeded (seeded
    real-life buyout+retained+overage, current year only -- no term
    fields exist, rollover clears them), total.

    A contract counts in year h iff years_remaining > h. Defensive:
    odd/missing fields read as 0, never raises.
    """
    def _yrs(p):
        try:
            return int(getattr(getattr(p, "contract", None),
                               "years_remaining", 0) or 0)
        except Exception:
            return 0

    def _perf(p):
        try:
            return max(0, int(getattr(getattr(p, "contract", None),
                                      "performance_bonus", 0) or 0))
        except Exception:
            return 0

    roster, ahl = _unique_roster_players(team)
    seen = {id(p) for p in roster + ahl}
    signed_prospects = []
    for p in (getattr(team, "prospects", None) or []):
        if id(p) not in seen and _yrs(p) > 0:
            seen.add(id(p))
            signed_prospects.append(p)
    # Buyout ledger keyed by season-start year; resolve base year the
    # same way in_game_buyout_charge does when caller passes none.
    buyouts = {}
    try:
        for k, v in (getattr(team, "buyout_cap_hits", None) or {}).items():
            buyouts[int(k)] = max(0, int(v or 0))
    except Exception:
        buyouts = {}
    base_year = int(season_year or 0) or int(
        getattr(team, "_cap_season_year", 0) or 0) or (
        min(buyouts) if buyouts else 0)
    retained_ledger = []
    try:
        for e in (getattr(team, "retained_salary", None) or []):
            retained_ledger.append((
                max(0, int(e.get("amount", 0) or 0)),
                int(e.get("seasons_remaining", 0) or 0)))
    except Exception:
        retained_ledger = []
    seeded = (seeded_buyout_charge(team) + seeded_retained_charge(team)
              + seeded_overage_charge(team))
    out = []
    def _signed_on(p, h):
        """An extension that starts when this deal ends."""
        c = getattr(p, "contract", None)
        more = int(getattr(c, "pending_extension_years", 0) or 0)
        if not more or not _yrs(p) <= h < _yrs(p) + more:
            return 0
        return max(0, int(getattr(c, "pending_extension_salary", 0) or 0))
    for h in range(max(0, int(horizon)) + 1):
        row = {
            "roster": sum(player_aav(p) for p in roster if _yrs(p) > h)
            + sum(_signed_on(p, h) for p in roster),
            "buried": sum(minor_league_cap_charge(p)
                          for p in ahl if _yrs(p) > h),
            "signed_prospects": sum(
                player_aav(p) for p in signed_prospects if _yrs(p) > h),
            "bonus": sum(_perf(p) for p in roster + ahl + signed_prospects
                         if _yrs(p) > h),
            "buyout": buyouts.get(base_year + h, 0) if base_year else 0,
            "retained": sum(a for a, yrs in retained_ledger if yrs > h),
            "seeded": seeded if h == 0 else 0,
        }
        row["total"] = sum(row.values())
        out.append(row)
    return out

# ---------------------------------------------------------------------------
# UFA/RFA market scarcity pricing (2026-10-01, Chris's ask)
# ---------------------------------------------------------------------------
# Supply and demand on top of the fixed valuation bands: when the
# free-agent market is thin at a position and many clubs are chasing the
# same gap, asks rise; when the pool is flooded, asks soften. Additive --
# a multiplier into demand_for (default 1.0 = no behavior change), so the
# contract engine itself is untouched. User and AI share it: both ask
# paths (main.py negotiation, ai_team_management._player_ask) funnel
# through demand_for with the same scarcity input.
#
# Tuning (flagged for Chris):
SCARCITY_SLOPE = 0.10        # +10% ask per unit of demand/supply imbalance
SCARCITY_MAX = 1.35          # never more than a 35% scarcity premium
SCARCITY_MIN = 0.90          # never more than a 10% flooded-market discount
SCARCITY_QUALITY_OVR = 78.0  # native scale: only NHL-caliber FAs count as supply
SCARCITY_BID_MIN_SPACE = 2_000_000  # a club needs $2M+ space to be a bidder

# team_needs() codes -> position_group() buckets
_SCARCITY_NEED_TO_GROUP = {
    "C": "Forward", "LW": "Forward", "RW": "Forward",
    "LD": "Defense", "RD": "Defense",
    "G": "Goalie",
}

# Perf: fa_market_scarcity is a pure function of league state but gets called
# dozens of times per day (once per FA candidate per AI team). Cache by
# (league, position group, date) -- the market doesn't move within a day.
# (Muck 2026-10-03: playthrough perf fix)
# Retention (fresh-audit lane D): hard size cap with LRU eviction, prior
# dates for a league evicted on access (only today's market is read), and
# NO bare id(league) key -- a freed league's id can be reused by a new
# league after load, which returned the old league's market. Each live
# league gets a unique token held via weakref; freeing the league drops
# its token and every cache entry under it. Leagues that cannot be
# weak-referenced are not cached at all (correct over fast).
from collections import OrderedDict as _OrderedDict
import weakref as _weakref

_SCARCITY_CACHE = _OrderedDict()
_SCARCITY_CACHE_MAX = 64
_SCARCITY_LEAGUE_TOKENS = {}   # id(league) -> (weakref, token)
_SCARCITY_TOKEN_SEQ = [0]


def _scarcity_league_token(league):
    """Unique token per live league object, or None if uncacheable."""
    # Stable id if the object carries one (async MP leagues do).
    stable = getattr(league, "league_id", None)
    if stable:
        return ("id", str(stable))
    key = id(league)
    entry = _SCARCITY_LEAGUE_TOKENS.get(key)
    if entry is not None and entry[0]() is league:
        return entry[1]
    _SCARCITY_TOKEN_SEQ[0] += 1
    token = ("obj", _SCARCITY_TOKEN_SEQ[0])

    def _drop(_ref, _key=key, _token=token):
        _SCARCITY_LEAGUE_TOKENS.pop(_key, None)
        for ck in [k for k in _SCARCITY_CACHE if k[0] == _token]:
            del _SCARCITY_CACHE[ck]

    try:
        ref = _weakref.ref(league, _drop)
    except TypeError:
        return None
    _SCARCITY_LEAGUE_TOKENS[key] = (ref, token)
    return token


def _scarcity_cache_put(cache_key, value):
    token, _group, date_key = cache_key
    # Date eviction: prior-date entries for this league are dead weight.
    if date_key:
        for ck in [k for k in _SCARCITY_CACHE
                   if k[0] == token and k[2] and k[2] != date_key]:
            del _SCARCITY_CACHE[ck]
    _SCARCITY_CACHE[cache_key] = dict(value)
    _SCARCITY_CACHE.move_to_end(cache_key)
    while len(_SCARCITY_CACHE) > _SCARCITY_CACHE_MAX:
        _SCARCITY_CACHE.popitem(last=False)


def fa_market_scarcity(league, position):
    """Supply/demand read on the free-agent market for one position.

    Returns a dict: multiplier (ask scaling), supply (NHL-caliber FAs in
    the group), demand (clubs with a top-2 need there and $2M+ space),
    and a qualitative signal key for the UI ("thin_market" /
    "high_demand" / "balanced" / "buyers_market"). Pure function of the
    league state -- same answer for user and AI. Never raises.
    """
    out = {"multiplier": 1.0, "supply": 0, "demand": 0,
           "signal": "balanced", "group": ""}
    try:
        group = position_group(position)
    except Exception:
        return out
    out["group"] = group
    # Cache check: same league + group + date + pool size = same market.
    # League keeps its manager as `_game_manager`; reading only
    # `game_manager` made the date key always '', so the first answer
    # was cached forever. The pool size catches same-day signings.
    try:
        _gm = (getattr(league, "game_manager", None)
               or getattr(league, "_game_manager", None))
        _date_key = str(getattr(_gm, "current_date", "") or "")
    except Exception:
        _date_key = ""
    try:
        _date_key = (_date_key,
                     len(getattr(league, "free_agents", None) or []))
    except Exception:
        pass
    _token = _scarcity_league_token(league)
    _cache_key = (_token, group, _date_key) if _token is not None else None
    if _cache_key is not None:
        _cached = _SCARCITY_CACHE.get(_cache_key)
        if _cached is not None:
            _SCARCITY_CACHE.move_to_end(_cache_key)
            return dict(_cached)
    try:
        pool = list(getattr(league, "free_agents", None) or [])
    except Exception:
        return out
    # --- supply: signable, NHL-caliber FAs in this group -------------------
    supply = 0
    for p in pool:
        try:
            if position_group(getattr(
                    getattr(p, "primary_position", ""), "value",
                    str(getattr(p, "primary_position", "")))) != group:
                continue
            # Supply counts MARKET-BELIEF quality, not sealed truth:
            # ask multipliers must not encode hidden pool quality
            # (fresh audit lane C #8).
            if _public_belief_overall(p) < SCARCITY_QUALITY_OVR:
                continue
            try:
                from draft_generator import player_locked_by_draft as _locked
                if _locked(p):
                    continue  # draft-eligible: not a signable FA
            except Exception:
                pass
            supply += 1
        except Exception:
            continue
    # --- demand: clubs with a top-2 need here and room to bid --------------
    demand = 0
    try:
        from trade_engine import team_needs as _needs
    except Exception:
        _needs = None
    if _needs is not None:
        for team in (getattr(league, "teams", None) or []):
            try:
                needs = _needs(team) or []
                top2 = [_SCARCITY_NEED_TO_GROUP.get(str(n).upper(), "")
                        for n in needs[:2]]
                if group not in top2:
                    continue
                try:
                    space = int(cap_space(team))
                except Exception:
                    space = 0
                if space >= SCARCITY_BID_MIN_SPACE:
                    demand += 1
            except Exception:
                continue
    out["supply"] = supply
    out["demand"] = demand
    if supply == 0 and demand == 0:
        # No market at all (degenerate league / empty pool): no adjustment.
        out["multiplier"] = 1.0
        out["signal"] = "balanced"
        return out
    ratio = float(demand) / max(float(supply), 1.0)
    mult = 1.0 + SCARCITY_SLOPE * (ratio - 1.0)
    mult = max(SCARCITY_MIN, min(SCARCITY_MAX, mult))
    out["multiplier"] = round(mult, 3)
    # --- qualitative signal (UI copy lives in scarcity_signal_text) ---------
    if supply <= 2 and demand >= 3:
        out["signal"] = "thin_market"
    elif mult >= 1.15:
        out["signal"] = "high_demand"
    elif mult <= 0.95:
        out["signal"] = "buyers_market"
    else:
        out["signal"] = "balanced"
    # Store in day-cache before returning (bounded; see cache header).
    try:
        if _cache_key is not None:
            _scarcity_cache_put(_cache_key, out)
    except Exception:
        pass
    return out


def scarcity_signal_text(signal, position=None):
    """Qualitative market-demand copy. No numbers -- the analytics stay a
    puzzle; the number should feel earned, never bare."""
    _pos = ""
    try:
        _p = str(position or "").upper()
        _pos = {"C": " at center", "LW": " on the wing",
                "RW": " on the wing", "LD": " on defense",
                "RD": " on defense", "D": " on defense",
                "G": " in goal"}.get(_p, "")
    except Exception:
        pass
    return {
        "thin_market": f"Thin market{_pos} -- few quality options available.",
        "high_demand": f"High demand{_pos} -- several clubs are chasing "
                       f"the same gap.",
        "buyers_market": f"Buyer's market{_pos} -- plenty of options, "
                         f"less competition.",
        "balanced": f"Steady market{_pos}.",
    }.get(signal, f"Steady market{_pos}.")


def scarcity_signal_short(signal) -> str:
    """One-line market-demand label for dense table columns."""
    return {
        "thin_market": "Thin market",
        "high_demand": "High demand",
        "buyers_market": "Buyer's market",
        "balanced": "Steady",
    }.get(signal, "Steady")
