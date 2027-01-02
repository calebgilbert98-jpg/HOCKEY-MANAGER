# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""How the other clubs keep a squad in the leagues besides the NHL and AHL
that a GM can run a club in (see ``managed_leagues``).

The AI general managers look after NHL clubs only. Without this a club
abroad lost its expiring players every summer and replaced none of them.
Here each club shops among the free agents through the summer, and in the
season when injuries leave it short. It likes its own former players, men
from home and its league's level; imports are limited to the share the
league starts with. The user's club is left to the user.
"""
from __future__ import annotations

import random
from collections import Counter
from statistics import median
from typing import Any, List, Optional

import managed_leagues as ml

# A full squad, by position, and the fewest healthy men to play on with.
SQUAD = {"C": 6, "LW": 5, "RW": 4, "LD": 4, "RD": 4, "G": 2}
FEWEST = 21
OPENS, CLOSES = (7, 2), (9, 12)
# Anyone further above the league waits for an NHL offer; less far up once
# camps are near.
ABOVE, ABOVE_LATE, BELOW = 7, 9, 16


def _rating(player) -> float:
    return float(player.overall_rating())


def _position(player) -> str:
    return str(getattr(player.primary_position, "value",
                       player.primary_position))


def _shopping(team, today) -> Optional[str]:
    """The position the club is shortest of, or None when it is not
    buying today."""
    from roster_limits import is_available, is_emergency_filler
    men = [p for p in team.roster if not is_emergency_filler(p)]
    summer = OPENS <= (today.month, today.day) <= CLOSES
    if not summer:
        men = [p for p in men if is_available(p)]
        if len(men) >= FEWEST or len(team.roster) >= ml.SQUAD_MAX:
            return None
    elif len(men) >= sum(SQUAD.values()) or random.random() > .3:
        return None
    have = Counter(map(_position, men))
    short = {pos: (n - have[pos]) / n for pos, n in SQUAD.items()
             if have[pos] < n}
    return max(short, key=short.get) if short else None


def _fits(team, player, position, today, taken) -> bool:
    from draft_generator import player_locked_by_draft
    from roster_limits import is_emergency_filler
    rules = ml.RULES[team.league_name]
    above = ABOVE_LATE if today.month != 7 else ABOVE
    return (_position(player) == position and id(player) not in taken
            and rules["talent"] - BELOW <= _rating(player)
            <= rules["talent"] + above
            and not is_emergency_filler(player)
            and not player_locked_by_draft(player))


def _room(team) -> int:
    """How many more imports the club can take."""
    rules = ml.RULES[team.league_name]
    return round((1 - rules["share"]) * 25) + 1 - sum(
        p.nationality != rules["home"] for p in team.roster)


def _pick(team, pool: List[Any], position, today, taken) -> Optional[Any]:
    rules = ml.RULES[team.league_name]
    room = _room(team)
    best, best_score = None, None
    for player in pool:
        home = player.nationality == rules["home"]
        if not home and (room <= 0
                         or player.nationality not in rules["imports"]):
            continue
        if not _fits(team, player, position, today, taken):
            continue
        score = (_rating(player) + random.uniform(-3, 3) + 3 * home
                 + 4 * (getattr(player, "last_team_name", "")
                        == team.team_name))
        if best is None or score > best_score:
            best, best_score = player, score
    return best


def _pay(league, code, player) -> int:
    """What the league pays men of his ability."""
    rating = _rating(player)
    men = [p for t in league.teams if t.league_name == code
           for p in t.roster if p.contract is not None]
    for spread in (1, 3, 99):
        near = [p.contract.salary for p in men
                if abs(_rating(p) - rating) <= spread]
        if len(near) >= 5:
            return int(median(near))
    return 850_000


def refusal(team, player) -> str:
    """Why the club can't sign this free agent, or ""."""
    code = getattr(team, "league_name", "")
    if not ml.is_managed(code):
        return ""
    rules = ml.RULES[code]
    if _rating(player) > rules["talent"] + ABOVE_LATE:
        return (f"{player.full_name} is holding out for an NHL club and "
                f"won't come to the {code}.")
    if rules["level"] == 1 and player.nationality != rules["home"] \
            and _room(team) <= 0:
        return (f"{team.team_name} already have as many imports as clubs in "
                f"the {code} carry.")
    return ""


def _deal(league, team, player) -> int:
    """Puts him on a contract with the club; the years he signed for."""
    from game_classes import Contract
    from trade_engine import clear_retention_state
    salary = _pay(league, team.league_name, player)
    years = 1 if player.age >= 33 else random.choice((1, 1, 2, 2, 3))
    clear_retention_state(player)
    if player.contract is None:
        player.contract = Contract(salary=salary, years_remaining=years)
    deal = player.contract
    deal.salary, deal.years_remaining = salary, years
    deal.signing_bonus = 0
    player.salary = salary
    return years


def keep_own(league, teams) -> int:
    """Summer's first step: a club re-signs about half of the men whose
    deals have run out, the better and younger ones more often."""
    from rfa_system import contract_expired
    kept = 0
    for team in teams:
        if not ml.is_managed(team.league_name):
            continue
        level = median(map(_rating, team.roster)) if team.roster else 0
        for player in filter(contract_expired, team.roster):
            odds = (.5 + .03 * (_rating(player) - level)
                    - .03 * max(0, player.age - 31))
            if random.random() < max(.1, min(.8, odds)):
                _deal(league, team, player)
                kept += 1
    return kept


def _sign(gm, team, player) -> None:
    years = _deal(gm.league, team, player)
    pool = gm.league.free_agents
    pool[:] = [p for p in pool if p is not player]
    team.add_player(player, "roster")
    if getattr(gm.user_team, "league_name", "") == team.league_name:
        gm.add_news(f"{team.team_name} have signed {player.full_name} "
                    f"for {years} year{'s' if years > 1 else ''}.")


def shop(gm) -> int:
    """One day's signings by every computer-run club abroad."""
    from ai_team_management import _live_bid_ids, is_human_managed
    clubs = [t for t in gm.league.teams if ml.is_managed(t.league_name)
             and not is_human_managed(t) and t is not gm.user_team]
    wanted = [(t, pos) for t in clubs
              if (pos := _shopping(t, gm.current_date))]
    if not wanted:
        return 0
    random.shuffle(wanted)
    taken, made = set(_live_bid_ids(gm.league)), 0
    for team, position in wanted:
        player = _pick(team, gm.league.free_agents, position,
                       gm.current_date, taken)
        if player is not None:
            _sign(gm, team, player)
            made += 1
    return made
