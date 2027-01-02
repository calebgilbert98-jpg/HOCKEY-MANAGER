# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""A club adds up next year before it extends anyone: the deals that start on
July 1 all start together, and they have to fit next to each other."""
import random
from datetime import date

import pytest

import salary_cap_system as sc
from game_manager import GameManager


@pytest.fixture(scope="module")
def game():
    random.seed(5)
    gm = GameManager()
    gm._headless_sim = True
    gm.apply_startup_settings({
        "database_size": "Small", "fantasy_draft": False,
        "user_league": "NHL", "gm_name": "A"})
    gm.set_user_team("Detroit Red Wings")
    gm.setup_new_game()
    gm.current_date = date(2027, 1, 12)
    return gm


def _club(game, n, long_money, stars=6, star_pay=2_000_000):
    """The best few men are in their last year. The rest are signed on."""
    team = [t for t in game.league.teams
            if t.league_name == "National Hockey League"
            and not t.is_user_team][n]
    men = sorted(team.roster, key=lambda p: -p.overall_rating())
    rest = men[stars:]
    for p in team.roster:
        c = p.contract
        c.signing_bonus = c.performance_bonus = 0
        c.entry_level = False
        c.pending_extension_years = c.pending_extension_salary = 0
        p.retained_amount = 0
        last = p in men[:stars]
        c.years_remaining = 1 if last else 4
        c.salary = star_pay if last else long_money // len(rest)
    team.buyout_cap_hits, team.retained_salary = {}, []
    team.real_buyout_cap = team.real_retained_salary = 0
    return team, men[:stars]


def _offers(game, team):
    ai = game.ai_manager if hasattr(game, "ai_manager") else None
    ai = ai or game.league.ai_manager
    ai._league_ref, ai._cap_system = game.league, game.league.salary_cap_system
    name = team.team_name
    ident = ai.gm_identities.get(name)
    strat = ai.team_strategies[name]
    ai._ext_plans[name] = ai._build_extension_plan(
        team, ident, strat, game.current_date)
    got = ai._evaluate_contract_extensions(team, strat, game.current_date)
    return ai, got


def _a_winter(game, team):
    """Everybody who gets an offer signs it, the best man first, one a day.
    What the club owes next season."""
    for _day in range(8):
        _ai, got = _offers(game, team)
        if not got:
            break
        best = max(got, key=lambda d: d.target_player.overall_rating())
        sc.apply_extension_terms(best.target_player.contract,
                                 best.offer_details["salary"], 4)
    signed = [p for p in team.roster if sc.has_pending_extension(p)]
    return len(signed), sum(
        p.contract.salary for p in team.roster
        if p.contract.years_remaining > 1) + sum(
        p.contract.pending_extension_salary for p in signed)


@pytest.mark.parametrize("club", [0, 2, 5])
def test_the_stars_fit_next_to_each_other(game, club):
    cap = game.league.salary_cap_system.current_cap
    team, _stars = _club(game, club, int(cap * 0.70))
    few, owed = _a_winter(game, team)
    assert 1 <= few and owed <= cap
    # With next year empty the same club keeps more of them.
    team, _stars = _club(game, club, int(cap * 0.25))
    more, owed = _a_winter(game, team)
    assert more > few and owed <= cap


def test_a_deal_already_signed_counts(game):
    cap = game.league.salary_cap_system.current_cap
    team, stars = _club(game, 1, int(cap * 0.60))
    ai, got = _offers(game, team)
    before = ai._ext_plans[team.team_name].room_next
    c = stars[0].contract
    c.pending_extension_years, c.pending_extension_salary = 5, 12_000_000
    c.pending_extension_base_salary = c.salary
    ai, _ = _offers(game, team)
    after = ai._ext_plans[team.team_name].room_next
    assert before - after == pytest.approx(12_000_000, abs=1_500_000)


def test_the_long_plan_sees_it_too(game):
    team, stars = _club(game, 2, 60_000_000)
    plain = sc.planner_horizon_charges(team)
    c = stars[0].contract
    c.pending_extension_years, c.pending_extension_salary = 2, 9_000_000
    signed = sc.planner_horizon_charges(team)
    extra = [b["total"] - a["total"] for a, b in zip(plain, signed)]
    assert extra == [0, 9_000_000, 9_000_000, 0]
