# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Club finances: the money engine behind the Finances screen (Item 4).

Eastside-style club economics for every top-flight club, user and AI:

  Revenue   gate receipts (attendance x ticket price, 12% to the league
            revenue-sharing pool), concessions/merch net margin per fan,
            a multi-year sponsorship contract, local media (market
            scaled), central media (equal shares, cap-linked), merch.
  Expenses  player cash payroll (NHL + farm + signing bonuses), staff
            payroll, arena operations, travel, admin/marketing, league
            dues/insurance, interest on an overdrawn cash balance.
  Board     each season the board sets a player-cash budget and a staff
            budget from the club's forecast (market, arena, pricing,
            cash, confidence). Those budgets BIND: they are written to
            team.player_budget / team.staff_budget, the AI's spendable
            room is capped by the board room, staff hiring already
            checks staff_budget, and user signings that would breach
            the player budget are refused (league-minimum / cap-floor
            compliance exempt, same as the board-confidence gate).
  Pricing   ticket price + concessions index are decisions. Demand is
            elastic: price above the market's fair price empties seats,
            price below it fills them; sustained gouging drags fan
            sentiment (fan_sentiment), fair pricing lifts it. Expected
            fill also feeds arena_atmosphere, so a priced-out building
            is a quieter building. AI clubs re-price monthly by grid
            search on expected gate+concessions minus a morale penalty.

State is one plain dict on team.club_finances (pickle/save safe, old
saves backfill lazily via ensure_finances). Money is integer dollars.
All randomness is deterministic hashing -- no RNG stream is touched, so
bulk-sim parity/fingerprints elsewhere are unaffected.

Calibration (cap $104M): a median market at a fair price and .500
hockey roughly breaks even to a modest profit at a cap payroll; big
markets print money and their board budget is cap-clamped; small
markets are board-bound well under the cap and must choose between
payroll and profit. That spread is the point.
"""
from __future__ import annotations

import hashlib
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

VERSION = 1
_POOL_SHARE = 0.12          # gate share into revenue sharing
_ACCRUAL_MONTHS = (9, 10, 11, 12, 1, 2, 3, 4, 5, 6)  # Sep..Jun
_TICKET_ELASTICITY = 0.65
_CENTRAL_SHARE = 0.42  # central media per club, as a share of the cap
_CONC_BASE_SPEND = 30.0     # gross per fan at index 1.0
_CONC_MARGIN = 0.55         # net margin booked as revenue

# Market index (1.0 ~ median NHL market) + arena capacity, by club.
# Aliases cover the name variants the generators use. Fictional/pack
# clubs get a stable hash-derived market so every universe has rich
# and poor clubs.
_MARKETS = {
    "Toronto Maple Leafs": (1.55, 18800), "NY Rangers": (1.50, 18006),
    "New York Rangers": (1.50, 18006),
    "Montreal Canadiens": (1.45, 21105), "Montréal Canadiens": (1.45, 21105),
    "Chicago Blackhawks": (1.32, 19717), "Boston Bruins": (1.28, 17850),
    "Los Angeles Kings": (1.22, 18230), "Philadelphia Flyers": (1.20, 19543),
    "Detroit Red Wings": (1.18, 19515), "Vancouver Canucks": (1.15, 18910),
    "Washington Capitals": (1.12, 18573), "Dallas Stars": (1.10, 18532),
    "Edmonton Oilers": (1.08, 18347), "Seattle Kraken": (1.05, 17151),
    "Vegas Golden Knights": (1.05, 17500), "Colorado Avalanche": (1.02, 18007),
    "Pittsburgh Penguins": (1.00, 18287), "Calgary Flames": (0.98, 19289),
    "Minnesota Wild": (0.98, 17954), "St. Louis Blues": (0.95, 18096),
    "New Jersey Devils": (0.95, 16514), "NY Islanders": (0.92, 17255),
    "New York Islanders": (0.92, 17255), "Tampa Bay Lightning": (0.92, 19092),
    "San Jose Sharks": (0.88, 17435), "Nashville Predators": (0.86, 17113),
    "Anaheim Ducks": (0.84, 17174), "Florida Panthers": (0.82, 19250),
    "Carolina Hurricanes": (0.80, 18680), "Columbus Blue Jackets": (0.76, 18500),
    "Ottawa Senators": (0.72, 18652), "Buffalo Sabres": (0.68, 19070),
    "Winnipeg Jets": (0.62, 15321), "Utah Hockey Club": (0.64, 16400),
}

_SPONSORS = (
    "NorthPeak Financial", "Harbourline Energy", "TrueNorth Telecom",
    "Atlas Freight", "Copperfield Insurance", "Summit Air",
    "BlueRail Transit", "Granite Bank", "Polaris Motors",
    "Lakeshore Brewing", "Ironbridge Steel", "Aurora Health",
    "Meridian Software", "Cascade Outdoors", "Dominion Foods",
    "Sterling Legal",
)

_REV_KEYS = ("gate", "concessions", "sponsorship", "local_media",
             "central_media", "merch", "revenue_sharing")
_EXP_KEYS = ("player_payroll", "staff_payroll", "arena_ops", "travel",
             "admin_marketing", "league_dues", "interest")


def _hash01(*parts: Any) -> float:
    h = hashlib.sha256("|".join(str(p) for p in parts).encode()).digest()
    return int.from_bytes(h[:4], "big") / 4294967295.0


def _is_top_flight(team: Any) -> bool:
    return str(getattr(team, "league_name", "") or "") == \
        "National Hockey League"


def market_profile(team: Any) -> Dict[str, Any]:
    """Market index + arena capacity for a club (stable per club)."""
    name = str(getattr(team, "team_name", "") or "")
    if name in _MARKETS:
        m, cap = _MARKETS[name]
        return {"market": m, "capacity": cap, "known": True}
    # Fictional club: hash the identity so the same club keeps its
    # market across saves; spread 0.60..1.45, capacity 14.5k..20k.
    u = _hash01("market", name, getattr(team, "city", ""))
    v = _hash01("arena", name, getattr(team, "city", ""))
    return {"market": round(0.60 + 0.85 * u, 3),
            "capacity": int(14500 + 5500 * v), "known": False}


def market_tier(market: float) -> str:
    if market >= 1.25:
        return "Major market"
    if market >= 1.02:
        return "Large market"
    if market >= 0.86:
        return "Mid market"
    if market >= 0.72:
        return "Small market"
    return "Micro market"


def _cap(team: Any) -> int:
    try:
        return int(getattr(team, "salary_cap", 0) or 104_000_000)
    except Exception:
        return 104_000_000


def fair_ticket_price(team: Any, fin: Optional[dict] = None) -> float:
    """The price this market bears without demand/morale penalty."""
    fin = fin or getattr(team, "club_finances", None) or {}
    m = float(fin.get("market") or market_profile(team)["market"])
    return (40.0 + 50.0 * m) * (_cap(team) / 104_000_000.0)


def _price_factor(ratio: float) -> float:
    """Demand response to price vs fair. Elasticity rises as the
    price climbs past fair -- the first 10% is absorbed by diehards,
    a 60% gouge empties the building -- so revenue has an interior
    optimum instead of 'charge infinity'."""
    ratio = max(0.2, float(ratio or 1.0))
    elasticity = _TICKET_ELASTICITY + 0.85 * max(0.0, ratio - 1.0)
    return (1.0 / ratio) ** elasticity


def _win_pct(team: Any) -> float:
    try:
        gp = float(getattr(team, "games_played", 0) or 0)
        if gp >= 5:
            pts = 2.0 * float(getattr(team, "wins", 0) or 0) + \
                float(getattr(team, "ot_losses", 0) or 0) + \
                float(getattr(team, "ties", 0) or 0)
            return max(0.0, min(1.0, pts / (2.0 * gp)))
    except Exception:
        pass
    return 0.5


def _sentiment(team: Any, when: Any = None) -> float:
    try:
        from fan_sentiment import get_fan_sentiment
        return float(get_fan_sentiment(team, when))
    except Exception:
        try:
            return float(getattr(team, "fan_sentiment", 60.0) or 60.0)
        except Exception:
            return 60.0


def _star_draw(team: Any) -> float:
    """Marquee names sell seats: +1% fill per 90+ OVR skater/goalie."""
    try:
        n = 0
        for p in (getattr(team, "roster", None) or []):
            ovr = getattr(p, "overall", None)
            if ovr is None:
                fn = getattr(p, "overall_rating", None)
                ovr = fn() if callable(fn) else 0
            if float(ovr or 0) >= 90:
                n += 1
        return min(0.03, 0.01 * n)
    except Exception:
        return 0.0


HOME_GAMES = 41


def preview_home_game(team: Any, fin: Dict[str, Any], price: float,
                      conc_idx: float) -> Tuple[float, int, int, int]:
    """What a regular home game would bring at these prices: (fill, fans,
    gate after the players' pool, concessions)."""
    fill = expected_fill(team, price=price)
    fans = int(int(fin.get("capacity") or 0) * fill)
    return (fill, fans, int(fans * price * (1.0 - _POOL_SHARE)),
            int(fans * _CONC_BASE_SPEND * (conc_idx ** 0.65) * _CONC_MARGIN))


def expected_fill(team: Any, opp: Any = None, *, when: Any = None,
                  playoff: bool = False, preseason: bool = False,
                  price: Optional[float] = None) -> float:
    """Expected fraction of capacity filled for a home game."""
    fin = ensure_finances(team) or {}
    m = float(fin.get("market") or 0.95)
    fill = 0.84 + 0.11 * m
    fill += (_sentiment(team, when) - 60.0) * 0.0035
    # A hockey town comes in any weather; elsewhere they come for winners.
    from where_to_live import hockey_town
    town = hockey_town(team)
    fill += (town - 0.65) * 0.10
    fill += (_win_pct(team) - 0.5) * 0.22 * (1.85 - 1.3 * town)
    fill += _star_draw(team)
    if opp is not None:
        om = market_profile(opp)["market"]
        fill += (om - 0.95) * 0.03
        fill += _star_draw(opp) * 0.5
    if isinstance(when, date) and when.weekday() >= 5:
        fill += 0.02
    if playoff:
        fill += 0.06
    if preseason:
        fill -= 0.18
    p = float(price if price is not None
              else fin.get("ticket_price") or fair_ticket_price(team, fin))
    fair = fair_ticket_price(team, fin)
    if p > 0 and fair > 0:
        fill *= _price_factor(p / fair)
    # Concessions gouging shaves a little demand too.
    idx = float(fin.get("concessions_index") or 1.0)
    if idx > 1.15:
        fill -= (idx - 1.15) * 0.04
    return max(0.22, min(1.0, fill))


def _sponsorship_offer(team: Any, fin: dict, season: int) -> dict:
    m = float(fin.get("market") or 0.95)
    cap = _cap(team)
    perf = 0.85 + 0.30 * _win_pct(team) + (_sentiment(team) - 60.0) / 400.0
    annual = int(cap * (0.05 + 0.13 * (m ** 1.4)) * max(0.7, min(1.25, perf)))
    term = 2 + int(_hash01("sponsor-term", getattr(team, "team_name", ""),
                           season) * 3)  # 2..4 years
    sponsor = _SPONSORS[int(_hash01("sponsor", getattr(team, "team_name", ""),
                                    season) * len(_SPONSORS)) % len(_SPONSORS)]
    return {"sponsor": sponsor, "annual": annual, "years_left": term,
            "signed_season": int(season)}


def _local_media_annual(team: Any, fin: dict) -> int:
    m = float(fin.get("market") or 0.95)
    perf = 0.9 + 0.2 * _win_pct(team)
    return int(_cap(team) * (0.02 + 0.20 * (m ** 2.2)) * perf)


def _blank_ledger() -> dict:
    return {"revenue": {k: 0 for k in _REV_KEYS},
            "expenses": {k: 0 for k in _EXP_KEYS},
            "home_games": 0, "attendance": 0, "sellouts": 0,
            "playoff_home_games": 0}


def forecast(team: Any, fin: Optional[dict] = None,
             home_games: int = 41) -> Dict[str, int]:
    """Full-season forecast at current pricing and .500 hockey.

    This is what the board budgets from, and what the Finances screen
    shows as the projection. Pure read (no ledger mutation).
    """
    fin = fin or ensure_finances(team) or {}
    m = float(fin.get("market") or 0.95)
    capacity = int(fin.get("capacity") or 17500)
    price = float(fin.get("ticket_price") or fair_ticket_price(team, fin))
    # Forecast fill at neutral form/sentiment: strip the live terms by
    # evaluating the demand curve directly.
    fill = max(0.22, min(1.0, (0.84 + 0.11 * m)
                         * _price_factor(price
                                         / fair_ticket_price(team, fin))))
    att = capacity * fill * home_games
    gate = int(att * price * (1.0 - _POOL_SHARE))
    conc_idx = float(fin.get("concessions_index") or 1.0)
    conc = int(att * _CONC_BASE_SPEND * (conc_idx ** 0.65) * _CONC_MARGIN)
    sponsor = int((fin.get("sponsorship") or {}).get("annual") or 0)
    local = int(fin.get("local_media_annual") or _local_media_annual(team, fin))
    central = int(_CENTRAL_SHARE * _cap(team))
    merch = int(_cap(team) * 0.075 * m)
    # Revenue sharing: net position vs a league-average gate.
    avg_gate = 41 * 17500 * 0.90 * 88.0
    sharing = int(_POOL_SHARE * (avg_gate - att * price))
    revenue = {"gate": gate, "concessions": conc, "sponsorship": sponsor,
               "local_media": local, "central_media": central,
               "merch": merch, "revenue_sharing": sharing}
    nonplayer = _nonplayer_expenses(team, fin)
    return {"revenue": revenue, "revenue_total": sum(revenue.values()),
            "nonplayer_expenses": nonplayer,
            "nonplayer_total": sum(nonplayer.values()),
            "fill": fill, "attendance": int(att)}


def _nonplayer_expenses(team: Any, fin: dict) -> Dict[str, int]:
    m = float(fin.get("market") or 0.95)
    capacity = int(fin.get("capacity") or 17500)
    cap = _cap(team)
    return {
        "staff_payroll": int(getattr(team, "staff_budget", 10_000_000)
                             or 10_000_000),
        "arena_ops": int(cap * (0.05 + 0.03 * m) + capacity * 300),
        "travel": int(cap * (0.055 + 0.02 * (1.0 - min(m, 1.0)))),
        "admin_marketing": int(cap * (0.06 + 0.045 * m)),
        "league_dues": int(cap * 0.048),
        "interest": 0,
    }


def board_budgets(team: Any, fin: dict) -> Dict[str, Any]:
    """Board player/staff budgets from the forecast. Pure computation;
    apply_board_budgets writes them onto the team."""
    fc = forecast(team, fin)
    cap = _cap(team)
    floor = int(cap * 0.75)
    cash = int(fin.get("cash") or 0)
    conf = float(getattr(team, "board_confidence", 70.0) or 70.0)
    reserve = max(4_000_000, int(0.04 * fc["revenue_total"]))
    player = fc["revenue_total"] - fc["nonplayer_total"] - reserve
    # Cash and confidence move the envelope: a rich club may spend
    # through a soft year, an overdrawn one gets reined in.
    if cash < 0:
        player = int(player * 0.92)
    elif cash > 60_000_000:
        player = int(player * 1.03)
    if conf < 40:
        player = int(player * 0.94)
    elif conf >= 80:
        player = int(player * 1.02)
    # Transition allowance: never order an instant fire sale of a
    # committed roster -- at most 10% under forecast affordability,
    # the bind still bites on every addition.
    try:
        committed = int(team.organizational_cash())
    except Exception:
        committed = 0
    if committed > player and not fin.get("board_transition_done"):
        player = max(player, min(committed, int(player * 1.10)))
    player = max(floor + 2_500_000, min(int(cap * 1.12), int(player)))
    m = float(fin.get("market") or 0.95)
    staff = int(5_000_000 + 5_500_000 * m)
    if cash < 0:
        staff = int(staff * 0.9)
    try:
        staff_committed = int(team.staff_payroll())
    except Exception:
        staff_committed = 0
    staff = max(int(staff_committed * 0.9), min(15_000_000,
                                                max(6_000_000, staff)))
    return {"player_budget": int(player), "staff_budget": int(staff),
            "reserve_target": reserve, "forecast_revenue": fc["revenue_total"],
            "forecast_nonplayer": fc["nonplayer_total"]}


def apply_board_budgets(team: Any, fin: dict, season: int) -> dict:
    b = board_budgets(team, fin)
    team.player_budget = b["player_budget"]
    team.staff_budget = b["staff_budget"]
    fin["board"] = dict(b, season=int(season))
    fin["board_transition_done"] = True
    return fin["board"]


def ensure_finances(team: Any, league: Any = None,
                    season: Optional[int] = None) -> Optional[dict]:
    """Create/backfill team.club_finances. None for farm clubs."""
    if team is None or not _is_top_flight(team):
        return None
    fin = getattr(team, "club_finances", None)
    if isinstance(fin, dict) and fin.get("version") == VERSION:
        return fin
    prof = market_profile(team)
    if season is None:
        season = int(getattr(league, "season_year", 0) or 0) or \
            int(getattr(team, "_cap_season_year", 0) or 0) or \
            date.today().year
    fin = {
        "version": VERSION,
        "season": int(season),
        "market": prof["market"],
        "capacity": prof["capacity"],
        "ticket_price": 0.0,          # set below from fair price
        "concessions_index": 1.0,
        "cash": int(10_000_000 + 35_000_000 * (prof["market"] ** 1.5)),
        "sponsorship": {},
        "local_media_annual": 0,
        "ledger": _blank_ledger(),
        "months_accrued": [],
        "pool_contrib_mtd": 0,
        "gate_keys": [],
        "last_gate": {},
        "history": [],
        "board": {},
        "price_log": [],
    }
    fin["ticket_price"] = round(fair_ticket_price(team, fin), 2)
    fin["sponsorship"] = _sponsorship_offer(team, fin, int(season))
    fin["local_media_annual"] = _local_media_annual(team, fin)
    team.club_finances = fin
    apply_board_budgets(team, fin, int(season))
    # AI clubs price optimally from day one; the user's club starts at
    # the fair price and the decision is theirs.
    if not getattr(team, "is_user_team", False) and \
            not getattr(team, "is_human_managed", False):
        ai_price_club(team, fin)
    return fin


def ensure_league_finances(league: Any) -> int:
    n = 0
    for team in (getattr(league, "teams", None) or []):
        if ensure_finances(team, league) is not None:
            n += 1
    return n


def board_room(team: Any) -> Optional[int]:
    """Dollars of player cash the board still allows this club to add
    (player budget minus committed organizational cash). None when
    finances don't apply (farm club)."""
    fin = ensure_finances(team)
    if fin is None:
        return None
    try:
        committed = int(team.organizational_cash())
    except Exception:
        committed = 0
    return int(getattr(team, "player_budget", 0) or 0) - committed


def set_pricing(team: Any, ticket_price: float,
                concessions_index: float, when: Any = None,
                source: str = "user") -> dict:
    """Apply a pricing decision: clamp, log, move fan sentiment."""
    fin = ensure_finances(team)
    if fin is None:
        return {}
    fair = fair_ticket_price(team, fin)
    old_price = float(fin.get("ticket_price") or fair)
    old_idx = float(fin.get("concessions_index") or 1.0)
    price = max(15.0, min(400.0, float(ticket_price)))
    idx = max(0.6, min(1.6, float(concessions_index)))
    fin["ticket_price"] = round(price, 2)
    fin["concessions_index"] = round(idx, 3)
    ratio = price / fair if fair else 1.0
    delta = 0.0
    if ratio > 1.15:
        delta -= min(6.0, (ratio - 1.15) * 18.0)
    elif ratio < 0.90:
        delta += 2.0
    if old_price and abs(price / old_price - 1.0) > 0.20 and price > old_price:
        delta -= 2.0
    if idx > 1.25:
        delta -= min(3.0, (idx - 1.25) * 8.0)
    elif idx < 0.85:
        delta += 1.0
    # Fans react to a change, not to the button. Re-applying the same
    # prices moves nothing, and the fan-friendly lift lands at most once
    # a month: pressing Apply again (or bouncing between two cheap
    # prices) used to add it every time, up to 100 sentiment.
    unchanged = (round(price, 2) == round(old_price, 2)
                 and round(idx, 3) == round(old_idx, 3))
    period = str(when)[:7] if when else ""
    if unchanged and fin.get("price_log"):
        delta = 0.0
    elif delta > 0:
        if fin.get("friendly_pricing_period") == period:
            delta = 0.0
        else:
            fin["friendly_pricing_period"] = period
    if delta:
        try:
            from fan_sentiment import nudge_fan_sentiment
            reason = ("Ticket prices raised" if delta < 0
                      else "Fan-friendly pricing")
            nudge_fan_sentiment(team, delta, reason=reason,
                                current_date=when)
        except Exception:
            pass
    fin["price_log"] = (fin.get("price_log") or [])[-19:] + [{
        "date": str(when)[:10] if when else "",
        "ticket_price": fin["ticket_price"],
        "concessions_index": fin["concessions_index"],
        "old_ticket_price": round(old_price, 2),
        "old_concessions_index": round(old_idx, 3),
        "sentiment_delta": round(delta, 2), "source": source}]
    return {"ticket_price": fin["ticket_price"],
            "concessions_index": fin["concessions_index"],
            "fair_price": round(fair, 2), "sentiment_delta": round(delta, 2)}


def ai_price_club(team: Any, fin: Optional[dict] = None) -> dict:
    """AI pricing: grid-search the ticket price that maximizes expected
    gate+concessions, minus a morale penalty for pricing over fair
    (heavier when the fanbase is already sour or the club is
    rebuilding). Deterministic."""
    fin = fin or ensure_finances(team)
    if fin is None:
        return {}
    fair = fair_ticket_price(team, fin)
    capacity = int(fin.get("capacity") or 17500)
    sent = _sentiment(team)
    expectation = str(getattr(team, "board_expectation", "") or "")
    morale_weight = 0.10
    if sent < 45:
        morale_weight = 0.22
    if expectation in ("rebuilding", "lottery_team"):
        morale_weight += 0.08
    if float(getattr(team, "board_confidence", 70) or 70) < 40:
        morale_weight *= 0.6   # desperate board wants cash now
    best = None
    for step in range(14):                     # 0.70x .. 1.65x fair
        mult = 0.70 + 0.073 * step
        price = fair * mult
        fill = expected_fill(team, price=price)
        att = capacity * fill
        conc_idx = min(1.30, 0.88 + 0.22 * float(fin.get("market") or 0.95))
        per_fan = price * (1.0 - _POOL_SHARE) + \
            _CONC_BASE_SPEND * (conc_idx ** 0.65) * _CONC_MARGIN
        value = att * per_fan
        if mult > 1.0:
            value *= 1.0 - morale_weight * (mult - 1.0)
        if best is None or value > best[0]:
            best = (value, price, conc_idx, fill)
    _, price, conc_idx, fill = best
    fin["ticket_price"] = round(price, 2)
    fin["concessions_index"] = round(conc_idx, 3)
    return {"ticket_price": fin["ticket_price"],
            "concessions_index": fin["concessions_index"],
            "expected_fill": round(fill, 3)}


def record_home_gate(home: Any, away: Any, when: Any = None, *,
                     playoff: bool = False,
                     preseason: bool = False) -> Optional[dict]:
    """Book one home game's gate + concessions. Idempotent per
    date/matchup so the watched, batch and playoff paths can all call
    it without double-booking."""
    fin = ensure_finances(home)
    if fin is None:
        return None
    key = "{}|{}|{}".format(str(when)[:10],
                            getattr(home, "team_name", "?"),
                            getattr(away, "team_name", "?"))
    keys = fin.get("gate_keys") or []
    if key in keys:
        return None
    fin["gate_keys"] = (keys + [key])[-120:]
    capacity = int(fin.get("capacity") or 17500)
    price = float(fin.get("ticket_price") or fair_ticket_price(home, fin))
    eff_price = price * (1.35 if playoff else 0.55 if preseason else 1.0)
    fill = expected_fill(home, away, when=when, playoff=playoff,
                         preseason=preseason)
    # Deterministic night-to-night variance (+/-3% of capacity).
    fill = max(0.15, min(1.0, fill + (_hash01("gate", key) - 0.5) * 0.06))
    attendance = int(round(capacity * fill))
    gross = int(attendance * eff_price)
    pool = int(gross * _POOL_SHARE)
    conc_idx = float(fin.get("concessions_index") or 1.0)
    conc = int(attendance * _CONC_BASE_SPEND * (conc_idx ** 0.65)
               * _CONC_MARGIN)
    led = fin["ledger"]
    led["revenue"]["gate"] += gross - pool
    led["revenue"]["concessions"] += conc
    led["home_games"] += 1
    led["attendance"] += attendance
    if attendance >= capacity * 0.995:
        led["sellouts"] += 1
    if playoff:
        led["playoff_home_games"] += 1
    fin["pool_contrib_mtd"] = int(fin.get("pool_contrib_mtd") or 0) + pool
    fin["cash"] = int(fin.get("cash") or 0) + (gross - pool) + conc
    # Per-game arena operations.
    ops = int(120_000 + capacity * 6)
    led["expenses"]["arena_ops"] += ops
    fin["cash"] -= ops
    gate = {"date": str(when)[:10], "opponent":
            str(getattr(away, "team_name", "?")),
            "attendance": attendance, "capacity": capacity,
            "fill": round(attendance / capacity, 3) if capacity else 0,
            "ticket_price": round(eff_price, 2), "gate": gross - pool,
            "concessions": conc, "pool": pool,
            "kind": "playoff" if playoff else
                    "preseason" if preseason else "regular"}
    fin["last_gate"] = gate
    return gate


def _payroll_cash(team: Any) -> int:
    return int(team.organizational_cash()) \
        if hasattr(team, "organizational_cash") else 0


def monthly_tick(league: Any, when: Any) -> int:
    """Accrue one month (Sep..Jun) for every top-flight club:
    sponsorship/media/merch in, payroll/staff/ops/travel/admin/dues
    out, revenue-sharing pool distributed, AI clubs re-price, pricing
    morale drift. Idempotent per club-month. Returns clubs accrued."""
    if not isinstance(when, date) or when.month not in _ACCRUAL_MONTHS:
        return 0
    teams = [t for t in (getattr(league, "teams", None) or [])
             if _is_top_flight(t)]
    if not teams:
        return 0
    stamp = "{:04d}-{:02d}".format(when.year, when.month)
    fins = [(t, ensure_finances(t, league)) for t in teams]
    due = [(t, f) for t, f in fins
           if f is not None and stamp not in (f.get("months_accrued") or [])]
    if not due:
        return 0
    # Revenue sharing: distribute everything contributed since the
    # last tick, equal shares, before accruing the new month.
    pool_total = sum(int(f.get("pool_contrib_mtd") or 0) for _, f in fins
                     if f is not None)
    share = pool_total // max(1, len(fins)) if pool_total else 0
    # Paid out once: a club already accrued this month would otherwise
    # have its share counted again when the others catch up.
    for _, f in fins:
        if f is not None:
            f["pool_contrib_mtd"] = 0
            if all(f is not d for _t, d in due):
                f["ledger"]["revenue"]["revenue_sharing"] += share
                f["cash"] = int(f.get("cash") or 0) + share
    for team, fin in due:
        led = fin["ledger"]
        m = float(fin.get("market") or 0.95)
        rev = {
            "sponsorship": int((fin.get("sponsorship") or {})
                               .get("annual") or 0) // 10,
            "local_media": int(fin.get("local_media_annual") or 0) // 10,
            "central_media": int(_CENTRAL_SHARE * _cap(team)) // 10,
            "merch": int(_cap(team) * 0.075 * m
                         * (_sentiment(team, when) / 60.0)) // 10,
            "revenue_sharing": share,
        }
        nonplayer = _nonplayer_expenses(team, fin)
        exp = {
            "player_payroll": _payroll_cash(team) // 10,
            "staff_payroll": int(team.staff_payroll()) // 10
                             if hasattr(team, "staff_payroll")
                             else nonplayer["staff_payroll"] // 10,
            # Arena ops: fixed share monthly; the per-game share is
            # booked at the gate. Fixed is sized so fixed + 41 home
            # gates lands on the forecast line.
            "arena_ops": max(0, nonplayer["arena_ops"]
                             - 41 * int(120_000 + int(fin.get("capacity")
                                                      or 17500) * 6)) // 10,
            "travel": nonplayer["travel"] // 10,
            "admin_marketing": nonplayer["admin_marketing"] // 10,
            "league_dues": nonplayer["league_dues"] // 10,
            "interest": int(abs(min(0, int(fin.get("cash") or 0))) * 0.005),
        }
        for k, v in rev.items():
            led["revenue"][k] += int(v)
        for k, v in exp.items():
            led["expenses"][k] += int(v)
        fin["cash"] = int(fin.get("cash") or 0) + sum(rev.values()) \
            - sum(exp.values())
        fin["months_accrued"] = (fin.get("months_accrued") or []) + [stamp]
        # Board watches the cash: overdrawn months cost confidence.
        try:
            conf = float(getattr(team, "board_confidence", 70.0) or 70.0)
            if fin["cash"] < 0:
                team.board_confidence = max(0.0, conf - 2.0)
            elif sum(rev.values()) > sum(exp.values()):
                team.board_confidence = min(100.0, conf + 0.3)
        except Exception:
            pass
        # Sustained pricing morale.
        fair = fair_ticket_price(team, fin)
        ratio = float(fin.get("ticket_price") or fair) / fair if fair else 1.0
        try:
            from fan_sentiment import nudge_fan_sentiment
            if ratio > 1.25:
                nudge_fan_sentiment(team, -1.5,
                                    reason="Prices still feel like a gouge",
                                    current_date=when)
            elif ratio < 0.85:
                nudge_fan_sentiment(team, 1.0,
                                    reason="Affordable nights at the rink",
                                    current_date=when)
        except Exception:
            pass
        # AI clubs re-price monthly (never a human club).
        if not getattr(team, "is_user_team", False) and \
                not getattr(team, "is_human_managed", False):
            ai_price_club(team, fin)
    return len(due)


def season_summary(team: Any, fin: Optional[dict] = None) -> dict:
    fin = fin or ensure_finances(team) or {}
    led = fin.get("ledger") or _blank_ledger()
    rev_total = sum(int(v or 0) for v in led["revenue"].values())
    exp_total = sum(int(v or 0) for v in led["expenses"].values())
    home = int(led.get("home_games") or 0)
    return {"season": int(fin.get("season") or 0),
            "revenue": dict(led["revenue"]), "expenses": dict(led["expenses"]),
            "revenue_total": rev_total, "expenses_total": exp_total,
            "profit": rev_total - exp_total,
            "cash": int(fin.get("cash") or 0),
            "home_games": home,
            "attendance": int(led.get("attendance") or 0),
            "avg_attendance": int(led["attendance"] / home) if home else 0,
            "sellouts": int(led.get("sellouts") or 0),
            "playoff_home_games": int(led.get("playoff_home_games") or 0)}


def rollover_club(team: Any, new_season: int) -> Optional[dict]:
    """Archive the finished season, renew sponsorship/media, reset the
    ledger, board sets fresh budgets, AI re-prices. Cash carries."""
    fin = ensure_finances(team, season=new_season)
    if fin is None:
        return None
    if int(fin.get("season") or 0) >= int(new_season) and \
            fin.get("history") is not None and \
            not (fin.get("ledger") or {}).get("home_games") and \
            not fin.get("months_accrued"):
        # Freshly ensured for the new season already; just re-budget.
        apply_board_budgets(team, fin, int(new_season))
        return fin
    summary = season_summary(team, fin)
    # Owner covers deep losses rather than letting the club spiral:
    # cash is topped back to -$5M, at a board-confidence cost. The
    # injection is on the record, not silent.
    if int(fin.get("cash") or 0) < -20_000_000:
        injection = -5_000_000 - int(fin["cash"])
        fin["cash"] = -5_000_000
        summary["owner_injection"] = injection
        try:
            team.board_confidence = max(
                0.0, float(getattr(team, "board_confidence", 70.0) or 70.0)
                - 10.0)
        except Exception:
            pass
    # A cash mountain is the owner's, not a war chest: above $150M
    # the excess is dividended out (on the record).
    if int(fin.get("cash") or 0) > 150_000_000:
        summary["owner_dividend"] = int(fin["cash"]) - 120_000_000
        fin["cash"] = 120_000_000
    fin["history"] = (fin.get("history") or [])[-11:] + [summary]
    sponsor = fin.get("sponsorship") or {}
    years_left = int(sponsor.get("years_left") or 0) - 1
    if years_left <= 0:
        fin["sponsorship"] = _sponsorship_offer(team, fin, int(new_season))
    else:
        sponsor["years_left"] = years_left
        fin["sponsorship"] = sponsor
    fin["local_media_annual"] = _local_media_annual(team, fin)
    fin["season"] = int(new_season)
    fin["ledger"] = _blank_ledger()
    fin["months_accrued"] = []
    fin["pool_contrib_mtd"] = 0
    fin["gate_keys"] = []
    fin["last_gate"] = {}
    apply_board_budgets(team, fin, int(new_season))
    if not getattr(team, "is_user_team", False) and \
            not getattr(team, "is_human_managed", False):
        ai_price_club(team, fin)
    return fin


def rollover_league(league: Any, new_season: int) -> int:
    n = 0
    for team in (getattr(league, "teams", None) or []):
        if rollover_club(team, int(new_season)) is not None:
            n += 1
    return n


def league_table(league: Any) -> List[dict]:
    """Every club's finances at a glance (Finances screen league tab)."""
    rows = []
    for team in (getattr(league, "teams", None) or []):
        fin = ensure_finances(team, league)
        if fin is None:
            continue
        s = season_summary(team, fin)
        rows.append({
            "team": str(getattr(team, "team_name", "?")),
            "market": float(fin.get("market") or 0),
            "tier": market_tier(float(fin.get("market") or 0)),
            "capacity": int(fin.get("capacity") or 0),
            "ticket_price": float(fin.get("ticket_price") or 0),
            "fair_price": round(fair_ticket_price(team, fin), 2),
            "avg_attendance": s["avg_attendance"],
            "fill": round(s["avg_attendance"] / fin["capacity"], 3)
                    if s["avg_attendance"] and fin.get("capacity") else 0.0,
            "revenue_total": s["revenue_total"],
            "expenses_total": s["expenses_total"],
            "profit": s["profit"], "cash": s["cash"],
            "player_budget": int(getattr(team, "player_budget", 0) or 0),
            "board_room": board_room(team),
            "sponsor": str((fin.get("sponsorship") or {}).get("sponsor", "")),
            "sponsorship_annual": int((fin.get("sponsorship") or {})
                                      .get("annual") or 0),
        })
    rows.sort(key=lambda r: -r["revenue_total"])
    return rows
