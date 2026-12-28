# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Player agency: the player's side of the table.
STATUS (2026-12-24): SUPERSEDED as a live system --
trade_engine.will_waive_ntc, rfa_system holdouts and
salary_cap_system.base_ask_dollars own agency outcomes in
production. QA/reference model only; wiring demand/holdout on
top would double-count the ask.

A self-contained, duck-typed model of how players and their agents
behave -- the layer that sits opposite the GM:

  * ``waiver_decision(player, from_team, to_team)`` -- will he waive an
    NTC / NMC / modified NTC for THIS destination? Decided by projected
    role, contention (age-weighted Cup chase), city/tax proxy, family
    roots vs. hometown pull, coach fit, happiness, loyalty, captaincy,
    tenure, clause strength and his agent -- never a bare coin flip.
    Returns a probability plus signed, explainable reasons, so a refusal
    can say *why* ("role drop + leaving a contender + family settled").
  * Agent personalities -- ``hardball`` / ``cooperative`` / ``show_me``
    -- with different ask markups, concession speeds, clause demands,
    holdout appetites and leak propensities. ``assign_agent(player)``
    deals one deterministically; callers may pass their own.
  * ``contract_demand(player, team)`` -- opening ask AAV / term / clause
    as a function of role, contention (contender discount, rebuilder
    premium), city/tax proxy (partial net-of-tax gross-up), age and
    agent. ``evaluate_offer`` runs one negotiation round against it.
  * Holdouts -- ``holdout_assessment`` (probability + triggers),
    ``start_holdout`` / ``advance_holdout`` (day-by-day resolution:
    sign, cave, or escalate to a trade demand) with morale costs.
  * Trade requests -- ``trade_request_assessment`` (triggers: ice time,
    scratches, coach conflict, broken promises, vet-on-a-rebuild,
    contract dispute, stripped captaincy...), leak probability by agent
    and market, and generated media story lines for the private and
    leaked versions of the story.
  * Morale effects -- ``morale_delta_for(event)`` / ``apply_morale_event``
    bounded deltas for the player and locker-room spillover.

Design rules (same conventions as the rest of the codebase):

  * Duck-typed and getattr-defensive: players/teams/coaches/agents may
    be game objects or plain dicts; every field is optional and old
    saves without agency fields behave as neutral. Nothing here imports
    the game -- stdlib only -- so it can be wired in wherever the caller
    wants (e.g. as the richer alternative behind a clause-waiver ask, a
    contract-negotiation screen, or a monthly agency tick).
  * Deterministic seeded: every stochastic decision takes ``seed=`` (or
    ``rng=``); with no seed it derives a stable hash from the player and
    the situation, so asking twice cannot re-roll the answer.
  * Explainable: every result carries ``reasons`` -- a list of
    :class:`Reason` (code, human text, signed weight) sorted by impact.
  * Serializable: every state/result dataclass has ``to_dict`` /
    ``from_dict``; :class:`PlayerAgencyState` bundles agent + holdout +
    trade request + history for save/load.
  * The tax numbers are a *proxy* (approximate top-marginal combined
    rate by market, partially grossed up) -- enough to make Florida vs.
    Toronto feel different at the negotiating table, not tax advice and
    not a substitute for the player's accountant.
"""

import hashlib
import math
import random
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# Tuning constants
# ---------------------------------------------------------------------------
LEAGUE_MEDIAN_TAX = 0.45      # reference market for gross-up math
TAX_GROSSUP_DAMPING = 0.45    # players recover only part of the tax gap
DEFAULT_SALARY_CAP = 104_000_000
MAX_CAP_SHARE = 0.20          # CBA-style single-player ceiling
MIN_AAV = 775_000

PERSONALITIES = ("hardball", "cooperative", "show_me")

# city -> (tax proxy, city appeal 0..100, region, country)
_CITY = {
    "Anaheim": (0.503, 70, "CA", "USA"), "Boston": (0.450, 76, "MA", "USA"),
    "Buffalo": (0.500, 45, "NY", "USA"), "Calgary": (0.475, 52, "AB", "Canada"),
    "Chicago": (0.435, 80, "IL", "USA"), "Columbus": (0.420, 48, "OH", "USA"),
    "Dallas": (0.370, 72, "TX", "USA"), "Denver": (0.440, 72, "CO", "USA"),
    "Detroit": (0.425, 55, "MI", "USA"), "Edmonton": (0.475, 48, "AB", "Canada"),
    "Los Angeles": (0.503, 86, "CA", "USA"), "Minneapolis": (0.490, 58, "MN", "USA"),
    "Saint Paul": (0.490, 58, "MN", "USA"), "Montreal": (0.533, 78, "QC", "Canada"),
    "Montréal": (0.533, 78, "QC", "Canada"), "Nashville": (0.370, 76, "TN", "USA"),
    "Newark": (0.480, 62, "NJ", "USA"), "New York": (0.500, 88, "NY", "USA"),
    "Elmont": (0.500, 70, "NY", "USA"), "Ottawa": (0.535, 50, "ON", "Canada"),
    "Philadelphia": (0.430, 66, "PA", "USA"), "Pittsburgh": (0.430, 60, "PA", "USA"),
    "Raleigh": (0.415, 58, "NC", "USA"), "Salt Lake City": (0.445, 55, "UT", "USA"),
    "San Jose": (0.503, 68, "CA", "USA"), "Seattle": (0.370, 74, "WA", "USA"),
    "St. Louis": (0.440, 56, "MO", "USA"), "Sunrise": (0.370, 80, "FL", "USA"),
    "Miami": (0.370, 84, "FL", "USA"), "Tampa": (0.370, 74, "FL", "USA"),
    "Toronto": (0.535, 82, "ON", "Canada"), "Vancouver": (0.535, 76, "BC", "Canada"),
    "Las Vegas": (0.370, 84, "NV", "USA"), "Washington": (0.470, 72, "DC", "USA"),
    "Winnipeg": (0.504, 42, "MB", "Canada"),
}
_TEAM_CITY = {
    "Anaheim Ducks": "Anaheim", "Boston Bruins": "Boston",
    "Buffalo Sabres": "Buffalo", "Calgary Flames": "Calgary",
    "Carolina Hurricanes": "Raleigh", "Chicago Blackhawks": "Chicago",
    "Colorado Avalanche": "Denver", "Columbus Blue Jackets": "Columbus",
    "Dallas Stars": "Dallas", "Detroit Red Wings": "Detroit",
    "Edmonton Oilers": "Edmonton", "Florida Panthers": "Sunrise",
    "Los Angeles Kings": "Los Angeles", "Minnesota Wild": "Saint Paul",
    "Montréal Canadiens": "Montreal", "Montreal Canadiens": "Montreal",
    "Nashville Predators": "Nashville", "New Jersey Devils": "Newark",
    "New York Islanders": "Elmont", "New York Rangers": "New York",
    "Ottawa Senators": "Ottawa", "Philadelphia Flyers": "Philadelphia",
    "Pittsburgh Penguins": "Pittsburgh", "San Jose Sharks": "San Jose",
    "Seattle Kraken": "Seattle", "St. Louis Blues": "St. Louis",
    "Tampa Bay Lightning": "Tampa", "Toronto Maple Leafs": "Toronto",
    "Utah Hockey Club": "Salt Lake City", "Utah Mammoth": "Salt Lake City",
    "Vancouver Canucks": "Vancouver", "Vegas Golden Knights": "Las Vegas",
    "Washington Capitals": "Washington", "Winnipeg Jets": "Winnipeg",
}
_TAX_TIER = {"none": 0.370, "low": 0.425, "mid": 0.455, "high": 0.505}
_CANADA = {"ON", "QC", "BC", "AB", "MB", "SK", "NS", "NB", "NL", "PE",
           "NT", "YT", "NU"}


# ---------------------------------------------------------------------------
# Duck-typing helpers
# ---------------------------------------------------------------------------
def _get(obj, *names, default=None):
    for n in names:
        if obj is None:
            break
        v = obj.get(n) if isinstance(obj, dict) else getattr(obj, n, None)
        if v is not None:
            return v
    return default


def _num(obj, *names, default=None):
    v = _get(obj, *names, default=None)
    try:
        return float(v) if v is not None else default
    except (TypeError, ValueError):
        return default


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def _prob_from_score(score, scale=18.0, lo=0.02, hi=0.98):
    return _clamp(1.0 / (1.0 + math.exp(-score / scale)), lo, hi)


def _stable_seed(*parts):
    h = hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()
    return int(h[:12], 16)


def _draw(seed, rng, *parts):
    """One deterministic uniform in [0, 1)."""
    if rng is not None:
        return rng.random()
    return random.Random(seed if seed is not None
                         else _stable_seed(*parts)).random()


def player_name(player):
    n = _get(player, "full_name", "name")
    if n:
        return str(n)
    first, last = _get(player, "first_name", default=""), \
        _get(player, "last_name", default="")
    return (f"{first} {last}").strip() or "The player"


def _player_key(player):
    return _get(player, "id", "player_id", default=player_name(player))


def team_name(team):
    return str(_get(team, "team_name", "name", default="the club"))


def overall_of(player, default=75.0):
    fn = _get(player, "overall_rating", "overall", "ovr", "rating")
    try:
        return float(fn() if callable(fn) else fn)
    except (TypeError, ValueError):
        return default


def _age(player):
    return int(_num(player, "age", default=28) or 28)


def _salary(player):
    c = _get(player, "contract")
    return _num(c, "salary", "aav", "cap_hit",
                default=_num(player, "salary", "aav", default=0.0)) or 0.0


# ---------------------------------------------------------------------------
# Explainable reasons + serializable results
# ---------------------------------------------------------------------------
@dataclass
class Reason:
    code: str
    text: str
    weight: float = 0.0        # signed points (or pct for demands)

    def to_dict(self):
        return {"code": self.code, "text": self.text,
                "weight": round(float(self.weight), 3)}

    @classmethod
    def from_dict(cls, d):
        d = d or {}
        return cls(str(d.get("code", "")), str(d.get("text", "")),
                   float(d.get("weight", 0.0) or 0.0))


def _sorted_reasons(reasons):
    return sorted(reasons, key=lambda r: -abs(r.weight))


def _reasons_to(reasons):
    return [r.to_dict() for r in reasons]


def _reasons_from(items):
    return [Reason.from_dict(r) for r in (items or [])]


# ---------------------------------------------------------------------------
# City / tax proxy
# ---------------------------------------------------------------------------
def _city_row(team):
    city = _get(team, "city")
    if city and str(city) in _CITY:
        return _CITY[str(city)]
    return _CITY.get(_TEAM_CITY.get(team_name(team), ""))


def team_tax_proxy(team):
    """Approximate combined top-marginal rate for the market, 0.30..0.60.

    Explicit ``tax_rate``/``tax_proxy``/``tax_tier`` on the team wins;
    then the city table; unknown markets get the league median.
    """
    v = _num(team, "tax_rate", "tax_proxy")
    if v is not None:
        return _clamp(v, 0.30, 0.60)
    tier = _get(team, "tax_tier")
    if tier and str(tier).lower() in _TAX_TIER:
        return _TAX_TIER[str(tier).lower()]
    row = _city_row(team)
    return row[0] if row else LEAGUE_MEDIAN_TAX


def city_appeal(team):
    """0..100 lifestyle/market appeal proxy (explicit attr wins)."""
    v = _num(team, "city_appeal", "market_appeal")
    if v is not None:
        return _clamp(v, 0.0, 100.0)
    row = _city_row(team)
    return float(row[1]) if row else 55.0


def _team_locale(team):
    row = _city_row(team)
    if row:
        return row[2], row[3]
    region = str(_get(team, "region", "state", "province", default="") or "")
    country = str(_get(team, "country", default="") or "")
    if not country and region.upper() in _CANADA:
        country = "Canada"
    return region.upper(), country


def net_of_tax(aav, team):
    return float(aav) * (1.0 - team_tax_proxy(team))


def gross_up(aav, from_team, to_team, damping=TAX_GROSSUP_DAMPING):
    """AAV at ``to_team`` that (partially) preserves net pay from
    ``from_team``. Damped: players recover only part of the tax gap."""
    ratio = (1.0 - team_tax_proxy(from_team)) / (1.0 - team_tax_proxy(to_team))
    return float(aav) * (ratio ** damping)


# ---------------------------------------------------------------------------
# Agents
# ---------------------------------------------------------------------------
_AGENT_TRAITS = {
    # markup on the ask, concession per round toward the floor,
    # holdout/leak appetite, extra term demanded, clause insistence 0..1
    "hardball":    dict(ask_markup=0.07, concession=0.25, holdout=0.85,
                        leak=0.80, term_bias=1, clause=0.90, floor_ratio=0.93),
    "cooperative": dict(ask_markup=-0.02, concession=0.65, holdout=0.15,
                        leak=0.20, term_bias=0, clause=0.40, floor_ratio=0.87),
    "show_me":     dict(ask_markup=0.03, concession=0.45, holdout=0.45,
                        leak=0.50, term_bias=-3, clause=0.25, floor_ratio=0.90),
}
_AGENT_NAMES = ("Marcus Vale", "Dana Whitlock", "Ruth Calder", "Joe Pruitt",
                "Sasha Lindqvist", "Tom Berrigan", "Priya Anand",
                "Cole Mercer", "Ingrid Voss", "Hank Delaney")


@dataclass
class AgentProfile:
    name: str = "Unnamed agent"
    personality: str = "cooperative"     # hardball | cooperative | show_me

    def __post_init__(self):
        if self.personality not in _AGENT_TRAITS:
            self.personality = "cooperative"

    @property
    def traits(self):
        return _AGENT_TRAITS[self.personality]

    def trait(self, key):
        return self.traits[key]

    def describe(self):
        return {
            "hardball": "hardball agent -- opens high, concedes slowly, "
                        "will leak and will hold out",
            "cooperative": "cooperative agent -- fair opening ask, "
                           "concedes to get a deal done",
            "show_me": "show-me agent -- bets on his client: short term, "
                       "prove-it money, back to market soon",
        }[self.personality]

    def to_dict(self):
        return {"name": self.name, "personality": self.personality}

    @classmethod
    def from_dict(cls, d):
        d = d or {}
        return cls(str(d.get("name", "Unnamed agent")),
                   str(d.get("personality", "cooperative")))


def assign_agent(player, seed=None):
    """Deal a player an agent deterministically (same player, same agent).

    Stars skew hardball (they can afford one); fringe players skew
    cooperative. An explicit ``agent``/``agent_personality`` field on the
    player always wins.
    """
    existing = _get(player, "agent")
    if existing is not None:
        return coerce_agent(existing)
    pers = _get(player, "agent_personality")
    rng = random.Random(seed if seed is not None
                        else _stable_seed("agent", _player_key(player)))
    name = _AGENT_NAMES[rng.randrange(len(_AGENT_NAMES))]
    if pers in _AGENT_TRAITS:
        return AgentProfile(name, str(pers))
    ovr = overall_of(player)
    hard = 0.45 if ovr >= 86 else 0.30 if ovr >= 80 else 0.18
    show = 0.30 if _age(player) <= 26 else 0.15
    u = rng.random()
    personality = ("hardball" if u < hard else
                   "show_me" if u < hard + show else "cooperative")
    return AgentProfile(name, personality)


def coerce_agent(agent, player=None):
    """Accept None / personality string / dict / object -> AgentProfile."""
    if isinstance(agent, AgentProfile):
        return agent
    if agent is None:
        return assign_agent(player) if player is not None \
            else AgentProfile()
    if isinstance(agent, str):
        return AgentProfile("Unnamed agent", agent)
    if isinstance(agent, dict):
        return AgentProfile.from_dict(agent)
    return AgentProfile(str(_get(agent, "name", default="Unnamed agent")),
                        str(_get(agent, "personality",
                                 default="cooperative")))


# ---------------------------------------------------------------------------
# Role, contention, coach fit, family
# ---------------------------------------------------------------------------
_SQUAD_ROLE = {"Star Player": 92.0, "Key Player": 82.0,
               "Regular Starter": 68.0, "Rotation": 50.0,
               "Prospect": 42.0, "Surplus": 30.0}


def role_label(score):
    return ("star" if score >= 88 else "top-line" if score >= 78 else
            "top-six/top-four" if score >= 64 else "middle-six" if score >= 52
            else "bottom-six/third-pair" if score >= 38 else "extra")


def _position_group(player):
    pos = str(_get(player, "primary_position", "position", default="") or "")
    pos = pos.rsplit(".", 1)[-1].upper()
    if pos in ("G", "GOALIE", "GOALTENDER"):
        return "G"
    if pos in ("D", "LD", "RD", "DEFENSE", "DEFENCEMAN", "DEFENSEMAN"):
        return "D"
    return "F"


def projected_role(player, team=None, override=None):
    """Projected role score 0..100 at ``team`` + reasons.

    Talent sets the ceiling; depth ahead of him at his position group on
    that roster sets the reality. Explicit ``role_score``/override wins.
    """
    if override is not None:
        s = _clamp(float(override), 0.0, 100.0)
        return s, [Reason("role", f"projected as a {role_label(s)} "
                                   f"({s:.0f}/100 role)", 0.0)]
    ovr = overall_of(player)
    talent = _clamp((ovr - 68.0) * 3.4, 15.0, 97.0)
    reasons = []
    roster = _get(team, "roster", "players", default=None) if team else None
    if roster:
        group = _position_group(player)
        ahead = sum(1 for p in roster
                    if p is not player and _position_group(p) == group
                    and overall_of(p) > ovr + 0.5)
        depth = _clamp(92.0 - ahead * 11.0, 22.0, 92.0)
        score = 0.55 * talent + 0.45 * depth
        if ahead >= 4:
            reasons.append(Reason("role_depth",
                                  f"{ahead} players ahead of him at his "
                                  f"position there", -float(ahead)))
        elif ahead == 0:
            reasons.append(Reason("role_depth",
                                  "he would be the guy at his position "
                                  "there", 4.0))
    else:
        status = str(_get(player, "squad_status", default="") or "")
        if status in _SQUAD_ROLE:
            score = 0.6 * talent + 0.4 * _SQUAD_ROLE[status]
            reasons.append(Reason("role_status",
                                  f"squad status '{status}'", 0.0))
        else:
            score = talent
    score = _clamp(score, 5.0, 98.0)
    reasons.append(Reason("role", f"projected {role_label(score)} role "
                                  f"({score:.0f}/100)", 0.0))
    return score, reasons


_DIRECTION = {"contender": 86.0, "cup contender": 88.0, "playoff": 68.0,
              "bubble": 55.0, "retool": 45.0, "rebuild": 28.0,
              "tanking": 18.0, "seller": 35.0, "buyer": 78.0}


def contention_score(team, override=None):
    """0..100: 85+ contender, ~65 playoff team, <40 rebuild."""
    if override is not None:
        return _clamp(float(override), 0.0, 100.0)
    if team is None:
        return 50.0
    v = _num(team, "contention_score", "contention")
    if v is not None:
        return _clamp(v, 0.0, 100.0)
    pct = _num(team, "points_pct", "point_pct", "win_pct", "winning_pct")
    if pct is None:
        wins = _num(team, "wins", default=None)
        losses = _num(team, "losses", default=None)
        otl = _num(team, "otl", "overtime_losses", "ot_losses", default=0.0)
        if wins is not None and losses is not None and wins + losses + otl > 0:
            pct = (2 * wins + otl) / (2 * (wins + losses + otl))
    if pct is not None:
        base = _clamp((pct - 0.35) / 0.40 * 100.0, 2.0, 98.0)
    else:
        base = 50.0
    direction = str(_get(team, "direction", "team_direction",
                         default="") or "").lower()
    if direction in _DIRECTION:
        base = 0.55 * base + 0.45 * _DIRECTION[direction] \
            if pct is not None else _DIRECTION[direction]
    odds = _num(team, "playoff_odds", "cup_odds")
    if odds is not None:
        base = 0.8 * base + 0.2 * _clamp(odds * (100 if odds <= 1 else 1),
                                          0.0, 100.0)
    return _clamp(base, 0.0, 100.0)


def contention_label(score):
    return ("contender" if score >= 75 else "playoff team" if score >= 60
            else "bubble team" if score >= 45 else "rebuilder")


def coach_fit(player, team=None, coach=None, override=None):
    """0..100 fit with the (destination) head coach; 55 = neutral/unknown."""
    if override is not None:
        return _clamp(float(override), 0.0, 100.0)
    coach = coach if coach is not None else _get(team, "head_coach", "coach")
    rel = _num(player, "coach_trust", "coach_relationship", "coach_fit")
    if coach is None:
        return _clamp(rel, 5.0, 98.0) if rel is not None else 55.0
    quality = _num(coach, "man_management", "motivating", "overall",
                   "rating", default=65.0)
    fit = 55.0 + (quality - 65.0) * 0.7
    if rel is not None:
        fit = 0.5 * fit + 0.5 * rel
    c_sys = str(_get(coach, "system", "style", default="") or "").lower()
    p_sys = str(_get(player, "preferred_system", "style",
                     default="") or "").lower()
    if c_sys and p_sys:
        fit += 8.0 if c_sys == p_sys else -8.0
    scratches = _num(player, "healthy_scratches", "scratches", default=0) or 0
    fit -= min(15.0, scratches * 3.0)
    return _clamp(fit, 5.0, 98.0)


def _home_locale(player):
    city = str(_get(player, "home_city", default="") or "")
    bp = str(_get(player, "birthplace", default="") or "")
    region, country = "", ""
    if "," in bp:
        c, _, tail = bp.rpartition(",")
        city = city or c.strip()
        code = tail.strip().upper()
        if code in _CANADA:
            region, country = code, "Canada"
        elif len(code) == 2:
            region, country = code, "USA"
    if not country:
        nat = str(_get(player, "nationality", default="") or "").lower()
        country = ("Canada" if "canada" in nat else
                   "USA" if ("usa" in nat or "united states" in nat
                             or "america" in nat) else "")
    if city in _CITY and not region:
        region, country = _CITY[city][2], _CITY[city][3]
    return city, region, country


def family_pull(player, to_team, from_team=None):
    """Signed points: hometown pull minus settled-roots reluctance."""
    reasons, score = [], 0.0
    home_city, home_region, home_country = _home_locale(player)
    to_city = str(_get(to_team, "city",
                       default=_TEAM_CITY.get(team_name(to_team), "")) or "")
    to_region, to_country = _team_locale(to_team)
    hometown = bool(home_city and to_city
                    and home_city.lower() == to_city.lower())
    if hometown:
        score += 16.0
        reasons.append(Reason("family_home",
                              f"{to_city} is home -- family is there", 16.0))
    elif home_region and to_region and home_region == to_region:
        score += 11.0
        reasons.append(Reason("family_home",
                              "close to home and family", 11.0))
    elif home_country and to_country:
        if home_country == to_country:
            score += 3.0
            reasons.append(Reason("family_country",
                                  "stays in his home country", 3.0))
        else:
            score -= 4.0
            reasons.append(Reason("family_border",
                                  "moves across the border from home", -4.0))
    # Settled roots: family ties x tenure x kids make any move costly,
    # unless the move is *toward* home.
    ties = _num(player, "family_ties", "family_rootedness")
    if ties is None:
        ties = 70.0 if _get(player, "has_family", "family_settled") else 35.0
    tenure = _num(player, "years_with_team", "tenure_years", default=0) or 0
    kids = bool(_get(player, "has_kids", "children", "kids"))
    if not hometown and ties >= 55:
        roots = (ties - 40.0) / 60.0 * 10.0 + min(6.0, tenure * 1.2) \
            + (4.0 if kids else 0.0)
        score -= roots
        reasons.append(Reason(
            "family_roots",
            "family is settled where he is"
            + (" -- kids in school there" if kids else "")
            + (f", {tenure:.0f} years in the community" if tenure >= 3
               else ""), -roots))
    return score, reasons


# ---------------------------------------------------------------------------
# Clause detection + waiver decision
# ---------------------------------------------------------------------------
def clause_kind(player):
    """'NMC' | 'NTC' | 'M-NTC' | None, from contract fields (dict or obj)."""
    c = _get(player, "contract")
    src = c if c is not None else player
    if _get(src, "no_movement_clause", "nmc"):
        return "NMC"
    if _get(src, "no_trade_clause", "ntc"):
        return "NTC"
    if (_num(src, "modified_ntc_teams", "mntc_teams", default=0) or 0) > 0 \
            or _get(src, "no_trade_list"):
        return "M-NTC"
    kind = str(_get(src, "clause", "clause_type", default="") or "").upper()
    return kind if kind in ("NMC", "NTC", "M-NTC", "MNTC") else None


@dataclass
class WaiverDecision:
    waives: bool
    probability: float
    clause: Optional[str]
    headline: str
    reasons: List[Reason] = field(default_factory=list)
    morale_delta: float = 0.0        # if the ask itself lands badly/well

    def to_dict(self):
        return {"waives": self.waives, "probability": round(self.probability, 4),
                "clause": self.clause, "headline": self.headline,
                "reasons": _reasons_to(self.reasons),
                "morale_delta": self.morale_delta}

    @classmethod
    def from_dict(cls, d):
        d = d or {}
        return cls(bool(d.get("waives")), float(d.get("probability", 0.0)),
                   d.get("clause"), str(d.get("headline", "")),
                   _reasons_from(d.get("reasons")),
                   float(d.get("morale_delta", 0.0) or 0.0))


def waiver_decision(player, from_team, to_team, agent=None, seed=None,
                    rng=None, from_role=None, to_role=None,
                    from_contention=None, to_contention=None,
                    to_coach_fit=None, context="trade"):
    """Will he waive his clause to go from_team -> to_team?

    Role, contention, city/tax, family and coach are each scored and
    returned as signed reasons; the seeded draw is against the resulting
    probability, so the same ask always gets the same answer.
    """
    name = player_name(player)
    kind = clause_kind(player)
    if kind == "MNTC":
        kind = "M-NTC"
    to_nm = team_name(to_team)
    if kind is None:
        return WaiverDecision(True, 1.0, None,
                              f"{name} has no clause to waive.",
                              [Reason("no_clause", "no trade protection "
                                                   "on his contract", 0.0)])
    c = _get(player, "contract") or player
    if str(_get(c, "ntc_waiver_for", default="") or "") == to_nm:
        return WaiverDecision(True, 1.0, kind,
                              f"{name} already waived for {to_nm}.",
                              [Reason("already_waived",
                                      "waiver already granted for this "
                                      "destination", 0.0)])
    reasons, score = [], 0.0

    # Modified NTC: only bites for listed (or unapproved) destinations.
    if kind == "M-NTC":
        listed = [str(t).strip().lower()
                  for t in (_get(c, "no_trade_list", default=[]) or [])]
        approved_list = bool(_get(c, "modified_ntc_approved"))
        on_list = any(to_nm.lower() == t or to_nm.lower() in t
                      or t in to_nm.lower() for t in listed if t)
        if listed and approved_list and on_list:
            return WaiverDecision(
                True, 0.97, kind,
                f"{to_nm} is on {name}'s approved list.",
                [Reason("approved_list", "destination is on his approved "
                                         "list", 30.0)])
        if listed and not on_list and not approved_list:
            return WaiverDecision(
                True, 1.0, kind,
                f"{name}'s modified NTC doesn't block {to_nm}.",
                [Reason("not_listed", "destination is not on his "
                                      "no-trade list", 0.0)])
        if on_list:
            score -= 34.0
            reasons.append(Reason("explicit_list",
                                  f"he specifically put {to_nm} on his "
                                  f"no-trade list", -34.0))
        else:
            score -= 6.0
            reasons.append(Reason("clause", "modified no-trade clause -- "
                                            "he'd be making an exception",
                                  -6.0))
    elif kind == "NMC":
        score -= 20.0
        reasons.append(Reason("clause", "full no-movement clause -- the "
                                        "hardest protection to waive", -20.0))
    else:
        score -= 10.0
        reasons.append(Reason("clause", "full no-trade clause -- he "
                                        "bargained for this control", -10.0))

    age = _age(player)
    happiness = _num(player, "happiness", default=70.0)
    morale = _num(player, "morale", default=70.0)
    w = (55.0 - happiness) * 0.35 + (55.0 - morale) * 0.12
    score += w
    if happiness < 42:
        reasons.append(Reason("unhappy", "unhappy where he is -- wants a "
                                         "fresh start", w))
    elif happiness > 78:
        reasons.append(Reason("happy", "happy and settled with his "
                                       "current club", w))

    # Contention, age-weighted: vets chase Cups, kids chase development.
    fc = contention_score(from_team, from_contention)
    tc = contention_score(to_team, to_contention)
    cup_weight = 1.5 if age >= 33 else 1.0 if age >= 27 else 0.7
    w = (tc - fc) * 0.45 * cup_weight
    score += w
    if tc - fc > 12:
        reasons.append(Reason(
            "contention_up",
            f"joining a {contention_label(tc)}"
            + (f" -- at {age}, the Cup window matters" if age >= 33
               else f" from a {contention_label(fc)}"), w))
    elif fc - tc > 12:
        reasons.append(Reason(
            "contention_down",
            f"leaving a {contention_label(fc)} for a "
            f"{contention_label(tc)}", w))

    # Projected role change.
    fr, _ = projected_role(player, from_team, from_role)
    tr, _ = projected_role(player, to_team, to_role)
    w = (tr - fr) * 0.5
    score += w
    if tr - fr > 10:
        reasons.append(Reason("role_up",
                              f"bigger role there ({role_label(fr)} -> "
                              f"{role_label(tr)})", w))
    elif fr - tr > 10:
        reasons.append(Reason("role_down",
                              f"role drop there ({role_label(fr)} -> "
                              f"{role_label(tr)}) -- less ice, less "
                              f"leverage on his next deal", w))

    # City / tax proxy on his current salary (salience fades for stars).
    sal = _salary(player)
    salience = 1.0 if sal <= 2_000_000 else 0.35 if sal >= 10_000_000 \
        else 1.0 - 0.65 * (sal - 2_000_000) / 8_000_000
    net_pct = ((1 - team_tax_proxy(to_team))
               / (1 - team_tax_proxy(from_team)) - 1.0) * 100.0
    w = net_pct * 0.35 * salience
    score += w
    if abs(net_pct) > 4 and salience > 0.45:
        reasons.append(Reason(
            "tax_up" if net_pct > 0 else "tax_down",
            (f"keeps ~{net_pct:.0f}% more of his pay after tax there"
             if net_pct > 0 else
             f"the tax bite there costs him ~{abs(net_pct):.0f}% of "
             f"take-home pay"), w))
    w = (city_appeal(to_team) - city_appeal(from_team)) * 0.08
    score += w
    if abs(w) > 1.6:
        reasons.append(Reason("city",
                              "prefers the destination city/market"
                              if w > 0 else
                              "destination city/market is a downgrade "
                              "for him", w))

    fam, fam_reasons = family_pull(player, to_team, from_team)
    score += fam
    reasons.extend(fam_reasons)

    # Coach fit at the destination vs. where he is.
    fit_to = coach_fit(player, to_team, override=to_coach_fit)
    fit_from = coach_fit(player, from_team)
    w = (fit_to - fit_from) * 0.25
    score += w
    if w > 3:
        reasons.append(Reason("coach_up", "likes the fit with the "
                                          "destination coach", w))
    elif w < -3:
        reasons.append(Reason("coach_down", "poor fit with the "
                                            "destination coach", w))

    loyalty = _num(player, "loyalty")
    if loyalty is not None:
        loy = loyalty * 100 if loyalty <= 1 else loyalty
        w = -(loy - 50.0) * 0.15
        score += w
        if loy > 75:
            reasons.append(Reason("loyalty", "fiercely loyal to his "
                                             "current club", w))
    if str(_get(player, "captaincy", default="") or "") == "C":
        score -= 6.0
        reasons.append(Reason("captain", "he wears the C there -- walking "
                                         "away from that is hard", -6.0))
    tenure = _num(player, "years_with_team", "tenure_years", default=0) or 0
    if tenure >= 4:
        w = -min(8.0, tenure * 1.2)
        score += w
        reasons.append(Reason("tenure", f"{tenure:.0f} years with the "
                                        f"club -- deep roots", w))

    ag = coerce_agent(agent, player)
    w = {"hardball": -4.0, "cooperative": 4.0,
         "show_me": 3.0 if tr >= fr else -3.0}[ag.personality]
    score += w
    reasons.append(Reason("agent", f"{ag.describe()}", w))

    prob = _prob_from_score(score)
    waives = _draw(seed, rng, "waive", _player_key(player),
                   team_name(from_team), to_nm, context) < prob
    reasons = _sorted_reasons(reasons)
    top = "; ".join(r.text for r in reasons[:2])
    headline = (f"{name} waives his {kind} for {to_nm} -- {top}."
                if waives else
                f"{name} refuses to waive his {kind} for {to_nm} -- {top}.")
    # Being asked and refusing leaves a mark; waiving to a place he wants
    # is a lift. Caller applies it (see apply_morale_event).
    morale_delta = 3.0 if waives else -4.0
    return WaiverDecision(waives, prob, kind, headline, reasons,
                          morale_delta)


# ---------------------------------------------------------------------------
# Contract demands
# ---------------------------------------------------------------------------
# overall -> market AAV anchors (prime-age, median market, regular role)
_MARKET = [(65, 800_000), (70, 1_200_000), (74, 2_100_000), (78, 3_400_000),
           (82, 5_200_000), (85, 7_200_000), (88, 9_400_000),
           (91, 11_600_000), (94, 13_800_000), (97, 15_500_000)]


def market_aav(player):
    """Rough open-market AAV from overall/position before context."""
    ovr = overall_of(player)
    pts = _MARKET
    if ovr <= pts[0][0]:
        base = pts[0][1]
    elif ovr >= pts[-1][0]:
        base = pts[-1][1]
    else:
        for (o1, a1), (o2, a2) in zip(pts, pts[1:]):
            if o1 <= ovr <= o2:
                base = a1 + (a2 - a1) * (ovr - o1) / (o2 - o1)
                break
    if _position_group(player) == "G":
        base *= 0.82
    return float(base)


@dataclass
class ContractDemand:
    aav: float                    # opening ask
    term_years: int
    floor_aav: float              # walk-away: below this he holds/leaves
    clause_ask: str               # none | M-NTC | NTC | NMC
    clause_teams: int = 0         # list size when M-NTC
    signing_bonus_share: float = 0.2
    market_aav: float = 0.0
    multipliers: Dict[str, float] = field(default_factory=dict)
    reasons: List[Reason] = field(default_factory=list)
    agent_personality: str = "cooperative"

    @property
    def total_value(self):
        return self.aav * self.term_years

    def to_dict(self):
        return {"aav": round(self.aav), "term_years": self.term_years,
                "floor_aav": round(self.floor_aav),
                "clause_ask": self.clause_ask,
                "clause_teams": self.clause_teams,
                "signing_bonus_share": round(self.signing_bonus_share, 3),
                "market_aav": round(self.market_aav),
                "multipliers": {k: round(v, 4)
                                for k, v in self.multipliers.items()},
                "reasons": _reasons_to(self.reasons),
                "agent_personality": self.agent_personality}

    @classmethod
    def from_dict(cls, d):
        d = d or {}
        return cls(float(d.get("aav", 0)), int(d.get("term_years", 1)),
                   float(d.get("floor_aav", 0)),
                   str(d.get("clause_ask", "none")),
                   int(d.get("clause_teams", 0) or 0),
                   float(d.get("signing_bonus_share", 0.2) or 0.2),
                   float(d.get("market_aav", 0) or 0),
                   dict(d.get("multipliers") or {}),
                   _reasons_from(d.get("reasons")),
                   str(d.get("agent_personality", "cooperative")))


def _age_aav_factor(age, ovr):
    if age <= 23:
        return 0.94 if ovr >= 88 else 0.90     # RFA years are cheaper
    if age <= 29:
        return 1.0
    if age <= 32:
        return 0.97
    if age <= 35:
        return 0.92
    return 0.85


def _term_demand(age, ovr, ag):
    if age <= 23:
        base = 6 if ovr >= 86 else 3
    elif age <= 29:
        base = 8 if ovr >= 88 else 6 if ovr >= 83 else 4
    elif age <= 32:
        base = 5 if ovr >= 85 else 4
    elif age <= 35:
        base = 3
    else:
        base = 1 if ovr < 82 else 2
    if ag.personality == "show_me":
        base = min(base, 2)                    # bet on himself, re-enter
    else:
        base += int(ag.trait("term_bias"))
    return int(_clamp(base, 1, 8))


def contract_demand(player, team, agent=None, market=None, role=None,
                    contention=None, is_current_team=False,
                    salary_cap=DEFAULT_SALARY_CAP):
    """Opening contract ask to sign with ``team``.

    Multiplicative and fully itemized in ``multipliers``/``reasons``:
    role, contention (contender discount vs. rebuilder premium, bigger
    for veterans), tax proxy (partial gross-up vs. the median market),
    city appeal, age curve, incumbent happiness, performance trend and
    the agent's markup. Term and clause ask follow age/talent/agent.
    """
    ag = coerce_agent(agent, player)
    age, ovr = _age(player), overall_of(player)
    base = float(market) if market else market_aav(player)
    mult, reasons = {}, []

    def apply(key, factor, text):
        mult[key] = factor
        if abs(factor - 1.0) > 0.004:
            reasons.append(Reason(key, text, (factor - 1.0) * 100.0))

    role_score, _ = projected_role(player, team, role)
    apply("role", _clamp(1.0 + (role_score - 65.0) * 0.004, 0.88, 1.12),
          f"{role_label(role_score)} role there "
          f"({'premium' if role_score >= 65 else 'discount'})")

    cont = contention_score(team, contention)
    k = 0.18 if age >= 32 else 0.12 if age >= 27 else 0.07
    apply("contention", 1.0 + (55.0 - cont) / 100.0 * k,
          (f"contender discount -- he'll take less to chase a Cup "
           f"with a {contention_label(cont)}" if cont > 58 else
           f"losing premium -- a {contention_label(cont)} pays extra "
           f"for prime years" if cont < 52 else
           "contention-neutral market"))

    tax = team_tax_proxy(team)
    apply("tax", ((1.0 - LEAGUE_MEDIAN_TAX) / (1.0 - tax))
          ** TAX_GROSSUP_DAMPING,
          (f"no/low-tax market -- net pay does part of the recruiting"
           if tax < LEAGUE_MEDIAN_TAX - 0.02 else
           f"high-tax market -- ask grossed up so take-home matches a "
           f"median market" if tax > LEAGUE_MEDIAN_TAX + 0.02 else
           "median-tax market"))

    appeal = city_appeal(team)
    apply("city", 1.0 + (appeal - 55.0) * 0.0006,
          "destination-city appeal" if appeal >= 55
          else "city/market is a harder sell")

    apply("age", _age_aav_factor(age, ovr),
          f"age-{age} pricing on the age curve")

    if is_current_team:
        happiness = _num(player, "happiness", default=70.0)
        f = 0.97 if happiness >= 70 else 1.04 if happiness < 45 else 1.0
        apply("incumbent", f,
              "hometown discount to stay where he's happy"
              if f < 1 else "pay-me-to-stay premium -- he's unhappy there")

    trend = _num(player, "recent_trend", "trend", default=None)
    if trend is None and _get(player, "breakout"):
        trend = 1.0
    if trend:
        f = 1.0 + _clamp(trend, -1.0, 1.0) * (0.08 if ag.personality
                                                == "show_me" else 0.04)
        apply("trend", f, "coming off a breakout -- selling high"
              if trend > 0 else "down year -- price reflects it")

    apply("agent", 1.0 + ag.trait("ask_markup"),
          f"{ag.describe()}")

    aav = base
    for f in mult.values():
        aav *= f
    aav = _clamp(aav, MIN_AAV, salary_cap * MAX_CAP_SHARE)
    term = _term_demand(age, ovr, ag)

    clause, teams = "none", 0
    if ovr >= 88 or (age >= 30 and ovr >= 82):
        clause = "NMC" if ag.trait("clause") >= 0.8 else "NTC"
    elif ovr >= 82 or (age >= 30 and ovr >= 79):
        clause, teams = "M-NTC", 12 if ag.personality == "hardball" else 10
    if clause != "none":
        reasons.append(Reason("clause_ask",
                              f"asks for a {clause}"
                              + (f" ({teams}-team list)" if teams else "")
                              + " -- control over his destination", 0.0))
    bonus = {"hardball": 0.40, "cooperative": 0.20,
             "show_me": 0.10}[ag.personality]
    if tax > LEAGUE_MEDIAN_TAX + 0.03:
        bonus += 0.10        # bonus money is taxed where he lives
    return ContractDemand(aav=aav, term_years=term,
                          floor_aav=aav * ag.trait("floor_ratio"),
                          clause_ask=clause, clause_teams=teams,
                          signing_bonus_share=_clamp(bonus, 0.0, 0.6),
                          market_aav=base, multipliers=mult,
                          reasons=_sorted_reasons(reasons),
                          agent_personality=ag.personality)


def evaluate_offer(demand, offer_aav, offer_term=None, round_no=1,
                   agent=None, seed=None, rng=None):
    """One negotiation round against a demand.

    Returns dict: accepted, counter_aav (his next ask), gap_pct, reasons.
    Concession speed is the agent's personality; at/above the floor he
    signs, far below it a hardball agent walks away from the table.
    """
    ag = coerce_agent(agent) if agent is not None else \
        AgentProfile(personality=demand.agent_personality)
    reasons = []
    gap = (demand.aav - offer_aav) / demand.aav if demand.aav else 0.0
    term_ok = offer_term is None or offer_term >= max(1, demand.term_years - 1)
    if offer_aav >= demand.floor_aav and term_ok:
        return {"accepted": True, "counter_aav": float(offer_aav),
                "gap_pct": round(gap, 4), "walked_away": False,
                "reasons": [Reason("accept", "offer clears his floor -- "
                                             "deal", 0.0)]}
    if not term_ok:
        reasons.append(Reason("term", f"term is short -- he wants "
                                      f"{demand.term_years} years", -5.0))
    concession = ag.trait("concession") * (0.85 ** max(0, round_no - 1))
    counter = demand.aav - (demand.aav - max(offer_aav, demand.floor_aav)) \
        * concession
    counter = max(counter, demand.floor_aav)
    walked = ag.personality == "hardball" and offer_aav < demand.floor_aav * 0.88
    reasons.append(Reason(
        "counter",
        f"{ag.personality} agent counters at ${counter:,.0f} "
        f"({concession:.0%} of the way to the floor)", -gap * 100))
    if walked:
        reasons.append(Reason("walk_away", "offer is insulting -- agent "
                                           "leaves the table; expect a "
                                           "leak or a holdout", -20.0))
    return {"accepted": False, "counter_aav": float(counter),
            "gap_pct": round(gap, 4), "walked_away": walked,
            "reasons": _sorted_reasons(reasons)}


# ---------------------------------------------------------------------------
# Holdouts
# ---------------------------------------------------------------------------
@dataclass
class HoldoutAssessment:
    probability: float
    expected_days: int
    triggers: List[Reason] = field(default_factory=list)
    headline: str = ""

    def to_dict(self):
        return {"probability": round(self.probability, 4),
                "expected_days": self.expected_days,
                "triggers": _reasons_to(self.triggers),
                "headline": self.headline}

    @classmethod
    def from_dict(cls, d):
        d = d or {}
        return cls(float(d.get("probability", 0.0)),
                   int(d.get("expected_days", 0) or 0),
                   _reasons_from(d.get("triggers")),
                   str(d.get("headline", "")))


def holdout_assessment(player, team, demand=None, offer_aav=None,
                       agent=None, days_to_camp=None, contention=None):
    """Probability he withholds services over money, and why.

    Drivers: offer-vs-ask gap, agent appetite, leverage (star/prime),
    contract status (a signed player almost never holds out without a
    renegotiation grievance), age (vets can't burn a year), contention
    (don't waste a Cup window) and camp deadline pressure.
    """
    ag = coerce_agent(agent, player)
    age, ovr = _age(player), overall_of(player)
    demand = demand or contract_demand(player, team, ag,
                                       contention=contention)
    offer = float(offer_aav) if offer_aav else demand.floor_aav * 0.92
    gap = max(0.0, (demand.aav - offer) / demand.aav)
    reasons, score = [], -38.0
    # Gap saturates: past ~30% apart, more distance doesn't add leverage.
    w = min(50.0, gap * 170.0)
    score += w
    reasons.append(Reason("gap", f"offer is {gap:.0%} below the ask "
                                 f"(${offer:,.0f} vs ${demand.aav:,.0f})", w))
    if gap < 0.05:
        score -= 12.0
        reasons.append(Reason("close", "the money is basically there -- "
                                       "nobody burns camp over the last "
                                       "few percent", -12.0))
    w = (ag.trait("holdout") - 0.4) * 44.0
    score += w
    reasons.append(Reason("agent", ag.describe(), w))
    c = _get(player, "contract")
    years_left = _num(c, "years_remaining", "years_left",
                      default=_num(player, "years_remaining", default=0)) or 0
    if years_left > 0 and not _get(player, "renegotiation",
                                   "wants_renegotiation"):
        score -= 80.0
        reasons.append(Reason("under_contract",
                              "he's under contract -- holding out costs "
                              "him real money and goodwill", -80.0))
    elif _get(player, "rfa") or str(_get(player, "status",
                                         default="")).upper() == "RFA":
        score += 8.0
        reasons.append(Reason("rfa", "RFA with no arbitration leverage -- "
                                     "withholding camp is his one lever",
                              8.0))
    if ovr >= 88:
        score += 12.0
        reasons.append(Reason("leverage", "star leverage -- the team "
                                          "needs him more than he needs "
                                          "camp", 12.0))
    if 24 <= age <= 29:
        score += 8.0
        reasons.append(Reason("prime", "prime years -- this contract is "
                                       "the big one", 8.0))
    elif age >= 33:
        score -= 12.0
        reasons.append(Reason("age", f"at {age} he can't burn a season "
                                     f"sitting out", -12.0))
    cont = contention_score(team, contention)
    if cont >= 75:
        score -= 9.0
        reasons.append(Reason("contention", "won't waste a Cup window "
                                            "over the last dollars", -9.0))
    elif cont < 40:
        score += 5.0
        reasons.append(Reason("contention", "rebuilder -- no window to "
                                            "protect, money is the point",
                              5.0))
    happiness = _num(player, "happiness", default=70.0)
    if happiness < 45:
        score += 8.0
        reasons.append(Reason("unhappy", "already unhappy with the club",
                              8.0))
    if days_to_camp is not None and days_to_camp <= 14:
        score += 8.0
        reasons.append(Reason("deadline", "camp is days away -- leverage "
                                          "peaks now", 8.0))
    if _get(player, "prior_holdout", "held_out_before"):
        score += 10.0
        reasons.append(Reason("history", "he has held out before and "
                                         "would again", 10.0))
    prob = _prob_from_score(score, scale=16.0, lo=0.01, hi=0.95)
    days = int(_clamp({"hardball": 26, "cooperative": 7,
                       "show_me": 14}[ag.personality] * (0.5 + gap * 2.5),
                      2, 60))
    name = player_name(player)
    headline = (f"{name} is a real holdout risk ({prob:.0%}) -- "
                f"{_sorted_reasons(reasons)[0].text}."
                if prob >= 0.35 else
                f"{name} is unlikely to hold out ({prob:.0%}).")
    return HoldoutAssessment(prob, days, _sorted_reasons(reasons), headline)


@dataclass
class HoldoutState:
    player_id: Any = None
    player_name: str = ""
    team_name: str = ""
    demand_aav: float = 0.0
    floor_aav: float = 0.0
    agent_personality: str = "cooperative"
    days_out: int = 0
    status: str = "holding_out"     # holding_out|signed|caved|trade_demand
    morale_delta: float = 0.0       # accumulated player morale cost
    team_morale_delta: float = 0.0
    story_lines: List[str] = field(default_factory=list)

    def to_dict(self):
        return {"player_id": self.player_id, "player_name": self.player_name,
                "team_name": self.team_name,
                "demand_aav": round(self.demand_aav),
                "floor_aav": round(self.floor_aav),
                "agent_personality": self.agent_personality,
                "days_out": self.days_out, "status": self.status,
                "morale_delta": round(self.morale_delta, 2),
                "team_morale_delta": round(self.team_morale_delta, 2),
                "story_lines": list(self.story_lines)}

    @classmethod
    def from_dict(cls, d):
        d = d or {}
        return cls(d.get("player_id"), str(d.get("player_name", "")),
                   str(d.get("team_name", "")),
                   float(d.get("demand_aav", 0) or 0),
                   float(d.get("floor_aav", 0) or 0),
                   str(d.get("agent_personality", "cooperative")),
                   int(d.get("days_out", 0) or 0),
                   str(d.get("status", "holding_out")),
                   float(d.get("morale_delta", 0) or 0),
                   float(d.get("team_morale_delta", 0) or 0),
                   list(d.get("story_lines") or []))


def start_holdout(player, team, demand, agent=None):
    ag = coerce_agent(agent, player)
    st = HoldoutState(_player_key(player), player_name(player),
                      team_name(team), demand.aav, demand.floor_aav,
                      ag.personality)
    st.story_lines.append(
        f"{st.player_name} is not at camp -- his camp says the "
        f"{st.team_name}'s offer is \"not close\" to the "
        f"${demand.aav:,.0f} ask.")
    st.morale_delta, st.team_morale_delta = -3.0, -2.0
    return st


def advance_holdout(state, offer_aav, days=1, seed=None, rng=None):
    """Advance a holdout; returns (state, events list of story lines).

    Each day: an offer at/above the floor usually ends it; a lowball
    hardens it; morale bleeds slowly; past ~45 days a hardball camp
    escalates to a trade demand. Deterministic per (seed, day).
    """
    events = []
    if state.status != "holding_out":
        return state, events
    ag = AgentProfile(personality=state.agent_personality)
    for _ in range(max(1, int(days))):
        if state.status != "holding_out":
            break
        state.days_out += 1
        state.morale_delta -= 0.35
        state.team_morale_delta -= 0.15
        ratio = offer_aav / state.floor_aav if state.floor_aav else 1.0
        if ratio >= 1.05:
            p_sign = 0.92
        elif ratio >= 1.0:
            p_sign = 0.65
        elif ratio >= 0.95:
            p_sign = 0.22 + 0.3 * (1 - ag.trait("holdout"))
        elif ratio >= 0.90:
            p_sign = 0.06 + 0.12 * (1 - ag.trait("holdout"))
        else:
            p_sign = 0.015
        # Fatigue: sitting out gets harder to sustain over time.
        p_sign += min(0.25, state.days_out * 0.006) \
            * (1.2 - ag.trait("holdout"))
        u = _draw(seed, rng, "holdout", state.player_id, state.days_out,
                  round(float(offer_aav)))
        if u < p_sign:
            state.status = "signed" if ratio >= 0.98 else "caved"
            state.morale_delta += 6.0 if state.status == "signed" else -4.0
            state.team_morale_delta += 3.0
            line = (f"{state.player_name} signs after {state.days_out} "
                    f"days out -- ${offer_aav:,.0f} AAV gets it done."
                    if state.status == "signed" else
                    f"{state.player_name} reports after {state.days_out} "
                    f"days, signing below his ask -- this one will linger.")
            state.story_lines.append(line)
            events.append(line)
        elif state.days_out >= 45 and ag.personality == "hardball" \
                and ratio < 0.97:
            state.status = "trade_demand"
            state.morale_delta -= 8.0
            state.team_morale_delta -= 5.0
            line = (f"After {state.days_out} days, {state.player_name}'s "
                    f"camp goes public: trade me if you won't pay me.")
            state.story_lines.append(line)
            events.append(line)
        elif state.days_out in (7, 14, 30):
            line = (f"Day {state.days_out}: no movement in the "
                    f"{state.player_name} standoff; teammates are being "
                    f"asked about it daily.")
            state.story_lines.append(line)
            events.append(line)
    return state, events


# ---------------------------------------------------------------------------
# Trade requests + media leaks
# ---------------------------------------------------------------------------
@dataclass
class TradeRequestAssessment:
    probability: float
    severity: float                  # 0..100 grievance load
    triggers: List[Reason] = field(default_factory=list)
    leak_probability: float = 0.0
    headline: str = ""

    def to_dict(self):
        return {"probability": round(self.probability, 4),
                "severity": round(self.severity, 1),
                "triggers": _reasons_to(self.triggers),
                "leak_probability": round(self.leak_probability, 4),
                "headline": self.headline}

    @classmethod
    def from_dict(cls, d):
        d = d or {}
        return cls(float(d.get("probability", 0.0)),
                   float(d.get("severity", 0.0) or 0.0),
                   _reasons_from(d.get("triggers")),
                   float(d.get("leak_probability", 0.0) or 0.0),
                   str(d.get("headline", "")))


def trade_request_assessment(player, team, agent=None, contention=None,
                             role=None, coach=None, offer_gap_pct=None):
    """Grievance load -> probability he asks out, plus leak risk.

    Triggers are itemized so the GM (and the story generator) can see
    exactly what broke: ice time, scratches, coach, broken promise,
    vet-on-a-rebuild, unhappiness, contract dispute, stripped letter.
    """
    ag = coerce_agent(agent, player)
    age, ovr = _age(player), overall_of(player)
    triggers, severity = [], 0.0

    def add(code, text, w):
        nonlocal severity
        severity += w
        triggers.append(Reason(code, text, w))

    concern = _num(player, "playing_time_concern", default=0) or 0
    if concern >= 60:
        add("ice_time", "furious about his ice time", 26.0)
    elif concern >= 40:
        add("ice_time", "worried about his ice time", 13.0)
    scratches = _num(player, "healthy_scratches", "scratches",
                     default=0) or 0
    if scratches >= 3:
        add("scratches", f"healthy-scratched {scratches:.0f} times -- "
                         f"public humiliation for a player of his stature",
            min(24.0, 8.0 + scratches * 3.0))
    role_score, _ = projected_role(player, team, role)
    expected = _clamp((ovr - 68.0) * 3.4, 15.0, 97.0)
    if expected - role_score > 22:
        add("role_drop", f"buried below his talent level "
                         f"({role_label(role_score)} role)", 20.0)
    fit = coach_fit(player, team, coach)
    if fit < 40:
        add("coach_conflict", "relationship with the head coach is "
                              "broken", 22.0)
    elif fit < 48:
        add("coach_conflict", "friction with the head coach", 10.0)
    if _get(player, "promise_broken") or (
            _get(player, "promise_made") and concern >= 55):
        add("broken_promise", "the club broke a promise to him "
                              f"({_get(player, 'promise_made', default='role/ice time')})",
            26.0)
    cont = contention_score(team, contention)
    if cont < 40 and age >= 32:
        add("vet_rebuild", f"at {age}, wasting his last good years on a "
                           f"rebuild", 22.0)
    elif cont < 40 and ovr >= 86 and age >= 26:
        add("star_rebuild", "a star in his prime on a team going nowhere",
            13.0)
    happiness = _num(player, "happiness", default=70.0)
    morale = _num(player, "morale", default=70.0)
    if happiness < 40:
        add("unhappy", "deeply unhappy at the club", 20.0)
    elif happiness < 55:
        add("unhappy", "unhappy at the club", 10.0)
    if morale < 40:
        add("morale", "morale is in the basement", 9.0)
    if offer_gap_pct is not None and offer_gap_pct > 0.15:
        add("contract_dispute", f"contract talks are {offer_gap_pct:.0%} "
                                f"apart and going nowhere", 16.0)
    if _get(player, "captaincy_stripped", "letter_stripped"):
        add("stripped_letter", "stripped of his letter -- a public "
                               "demotion", 20.0)
    if _get(player, "transfer_requested", "trade_requested"):
        add("already_requested", "he has already asked out", 60.0)

    severity = _clamp(severity, 0.0, 100.0)
    prob = _clamp(1.0 / (1.0 + math.exp(-(severity - 45.0) / 13.0)),
                  0.01, 0.98)
    controversy = _num(player, "controversy", default=0) or 0
    leak = _clamp(0.22 + (ag.trait("leak") - 0.45) * 0.55
                  + controversy / 400.0
                  + (city_appeal(team) - 55.0) / 400.0
                  + severity / 500.0, 0.03, 0.92)
    name = player_name(player)
    triggers = _sorted_reasons(triggers)
    headline = (f"{name} is a trade-request risk ({prob:.0%}) -- "
                f"{triggers[0].text}." if triggers and prob >= 0.3 else
                f"{name} is settled -- no trade-request smoke.")
    return TradeRequestAssessment(prob, severity, triggers, leak, headline)


_STORY = {
    "ice_time": ("{name}'s camp has told the {team} he wants a bigger "
                 "role -- or a new address.",
                 "Sources: {name} believes his ice time no longer "
                 "matches his standing in the league."),
    "scratches": ("Healthy scratches have pushed {name} to ask the "
                  "{team} for a trade, per sources.",
                  "{name}'s agent: \"My client is an NHL player. He "
                  "should be playing.\""),
    "coach_conflict": ("The {name}--coach relationship in {city} is "
                       "described by sources as \"beyond repair.\"",
                       "{name} has requested a trade; the coaching fit "
                       "is at the heart of it."),
    "broken_promise": ("{name} feels the {team} went back on their word "
                       "-- and now wants out.",
                       "Trust is gone between {name} and the {team} "
                       "front office, sources say."),
    "vet_rebuild": ("At this stage of his career, {name} wants one more "
                    "run at a Cup -- and has asked the {team} to move him "
                    "to a contender.",
                    "{name}'s camp is quietly gauging contender "
                    "interest."),
    "contract_dispute": ("Contract talks between {name} and the {team} "
                         "have broken down; a trade request is on the "
                         "table.",
                         "{name}'s agent is using the trade market as "
                         "leverage in a stalled negotiation."),
    "default": ("{name} has requested a trade from the {team}, sources "
                "confirm.",
                "{name}'s camp is exploring exit routes; the {team} "
                "declined to comment."),
}


@dataclass
class TradeRequestState:
    player_id: Any = None
    player_name: str = ""
    team_name: str = ""
    status: str = "private"     # private|leaked|reconciled|denied|traded
    severity: float = 0.0
    triggers: List[Reason] = field(default_factory=list)
    story_lines: List[str] = field(default_factory=list)
    morale_delta: float = 0.0
    team_morale_delta: float = 0.0

    def to_dict(self):
        return {"player_id": self.player_id, "player_name": self.player_name,
                "team_name": self.team_name, "status": self.status,
                "severity": round(self.severity, 1),
                "triggers": _reasons_to(self.triggers),
                "story_lines": list(self.story_lines),
                "morale_delta": round(self.morale_delta, 2),
                "team_morale_delta": round(self.team_morale_delta, 2)}

    @classmethod
    def from_dict(cls, d):
        d = d or {}
        return cls(d.get("player_id"), str(d.get("player_name", "")),
                   str(d.get("team_name", "")),
                   str(d.get("status", "private")),
                   float(d.get("severity", 0) or 0),
                   _reasons_from(d.get("triggers")),
                   list(d.get("story_lines") or []),
                   float(d.get("morale_delta", 0) or 0),
                   float(d.get("team_morale_delta", 0) or 0))


def make_trade_request(player, team, assessment=None, agent=None,
                       seed=None, rng=None, force=False):
    """Roll the request + leak; returns TradeRequestState or None.

    Story lines differ by whether it stayed private (agent quietly
    shopping him) or leaked (insider report + club forced to respond).
    """
    ag = coerce_agent(agent, player)
    a = assessment or trade_request_assessment(player, team, ag)
    if not force and _draw(seed, rng, "request", _player_key(player),
                           team_name(team),
                           round(a.severity)) >= a.probability:
        return None
    leaked = _draw(seed, rng, "leak", _player_key(player),
                   team_name(team)) < a.leak_probability
    st = TradeRequestState(_player_key(player), player_name(player),
                           team_name(team),
                           "leaked" if leaked else "private",
                           a.severity, list(a.triggers))
    code = a.triggers[0].code if a.triggers else "default"
    city = str(_get(team, "city",
                    default=_TEAM_CITY.get(team_name(team), "")) or "")
    fmt = dict(name=st.player_name, team=st.team_name, city=city)
    lines = _STORY.get(code, _STORY["default"])
    pick = _stable_seed("story", _player_key(player), code) % len(lines)
    if leaked:
        st.story_lines.append("REPORT: " + lines[pick].format(**fmt))
        st.story_lines.append(
            f"The {st.team_name} say they \"won't comment on speculation\" "
            f"-- which everyone reads as confirmation.")
        st.morale_delta, st.team_morale_delta = -6.0, -4.0
    else:
        st.story_lines.append(
            f"Quietly, {ag.name} is gauging the market for "
            f"{st.player_name}; nothing public -- yet. "
            f"({a.triggers[0].text if a.triggers else 'wants a change'}.)")
        st.morale_delta, st.team_morale_delta = -3.0, -1.0
    return st


def resolve_trade_request(state, action):
    """action: traded | reconciled | denied | ignored. Returns story line
    and folds the morale consequences into the state."""
    name, team = state.player_name, state.team_name
    if action == "traded":
        state.status = "traded"
        state.morale_delta += 8.0
        state.team_morale_delta += 2.0
        line = f"{name} gets his wish -- moved out of {team}."
    elif action == "reconciled":
        state.status = "reconciled"
        state.morale_delta += 10.0
        state.team_morale_delta += 3.0
        line = (f"{name} and the {team} bury the hatchet; the request is "
                f"withdrawn.")
    elif action == "denied":
        state.status = "denied"
        state.morale_delta -= 10.0
        state.team_morale_delta -= 4.0
        line = (f"The {team} refuse to move {name}. He stays -- and "
                f"everyone knows he doesn't want to.")
    else:  # ignored: festers, and a private request leaks
        if state.status == "private":
            state.status = "leaked"
            state.morale_delta -= 5.0
            state.team_morale_delta -= 4.0
            line = (f"Ignored, {name}'s private request leaks -- now it's "
                    f"a daily storyline in {team}.")
        else:
            state.morale_delta -= 3.0
            state.team_morale_delta -= 2.0
            line = f"The {name} saga drags on with no resolution."
    state.story_lines.append(line)
    return line


# ---------------------------------------------------------------------------
# Morale effects
# ---------------------------------------------------------------------------
# event -> (player delta, locker-room delta, text). Bounded on purpose:
# agency drama moves morale, it doesn't replace hockey.
MORALE_EVENTS = {
    "waiver_granted": (3.0, 0.0, "gets the move he wanted"),
    "waiver_refused": (-4.0, -1.0, "asked to waive and said no -- awkward "
                                   "in the room"),
    "demand_met": (8.0, 1.0, "paid what he asked -- feels valued"),
    "demand_lowballed": (-7.0, -1.0, "lowballed by his own club"),
    "holdout_start": (-3.0, -2.0, "holding out; teammates field questions"),
    "holdout_day": (-0.35, -0.15, "another day of the standoff"),
    "holdout_signed": (6.0, 3.0, "signed and back -- relief all round"),
    "holdout_caved": (-4.0, 1.0, "caved and reported below his ask"),
    "trade_request_private": (-3.0, -1.0, "quietly wants out"),
    "trade_request_leaked": (-6.0, -4.0, "request is public -- daily "
                                         "distraction"),
    "trade_request_denied": (-10.0, -4.0, "told he isn't going anywhere"),
    "trade_request_reconciled": (10.0, 3.0, "hatchet buried, request "
                                            "withdrawn"),
    "role_promotion": (6.0, 0.0, "bigger role -- trusted"),
    "role_demotion": (-7.0, -1.0, "demoted down the lineup"),
    "promise_kept": (5.0, 0.0, "the club kept its word"),
    "promise_broken": (-9.0, -2.0, "the club broke its word"),
}


def morale_delta_for(event, severity=50.0):
    """(player_delta, team_delta, text); severity scales drama events."""
    p, t, text = MORALE_EVENTS.get(event, (0.0, 0.0, ""))
    scale = _clamp(0.6 + severity / 100.0, 0.6, 1.6) \
        if event.startswith(("trade_request", "holdout")) else 1.0
    return round(p * scale, 2), round(t * scale, 2), text


def _apply_delta(obj, attr, delta):
    cur = _num(obj, attr)
    if cur is None:
        return None
    new = _clamp(cur + delta, 1.0, 100.0)
    if isinstance(obj, dict):
        obj[attr] = new
    else:
        try:
            setattr(obj, attr, new)
        except Exception:
            return None
    return (cur, new)


def apply_morale_event(player, event, teammates=None, severity=50.0):
    """Mutate morale/happiness (duck-typed, clamped 1..100) for an agency
    event; locker-room spillover hits teammates at the team delta.
    Returns a report dict with before/after for explainability."""
    p_delta, t_delta, text = morale_delta_for(event, severity)
    report = {"event": event, "text": text, "player_delta": p_delta,
              "team_delta": t_delta, "player": {}, "teammates_touched": 0}
    for attr, d in (("morale", p_delta), ("happiness", p_delta * 0.7)):
        got = _apply_delta(player, attr, d)
        if got:
            report["player"][attr] = {"before": got[0], "after": got[1]}
    for mate in teammates or []:
        if mate is player:
            continue
        if _apply_delta(mate, "morale", t_delta):
            report["teammates_touched"] += 1
    return report


# ---------------------------------------------------------------------------
# Bundled per-player agency state (save/load)
# ---------------------------------------------------------------------------
@dataclass
class PlayerAgencyState:
    player_id: Any = None
    agent: AgentProfile = field(default_factory=AgentProfile)
    holdout: Optional[HoldoutState] = None
    trade_request: Optional[TradeRequestState] = None
    history: List[str] = field(default_factory=list)

    def log(self, line):
        self.history.append(str(line))
        del self.history[:-40]          # bounded, like career_moments

    def to_dict(self):
        return {"player_id": self.player_id, "agent": self.agent.to_dict(),
                "holdout": self.holdout.to_dict() if self.holdout else None,
                "trade_request": (self.trade_request.to_dict()
                                  if self.trade_request else None),
                "history": list(self.history)}

    @classmethod
    def from_dict(cls, d):
        d = d or {}
        return cls(d.get("player_id"),
                   AgentProfile.from_dict(d.get("agent")),
                   HoldoutState.from_dict(d["holdout"])
                   if d.get("holdout") else None,
                   TradeRequestState.from_dict(d["trade_request"])
                   if d.get("trade_request") else None,
                   list(d.get("history") or []))


def agency_state_for(player):
    """Fresh bundled state with the player's dealt agent."""
    return PlayerAgencyState(_player_key(player), assign_agent(player))
