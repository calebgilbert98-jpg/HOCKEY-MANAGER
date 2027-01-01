"""Quick-fix queue, batch 12: new deals, the AI front office, the viewer."""
import random
from types import SimpleNamespace as NS

import pytest

import rfa_system as rfa
import salary_cap_system as caps
from game_classes import Team
from player_generator import PlayerGenerator


def _player(**contract):
    random.seed(3)
    player = PlayerGenerator().create_player(
        skill_tier="NHL_DEPTH", age_category="PRIME", team_name="Here")
    for name, value in contract.items():
        setattr(player.contract, name, value)
    return player


# -- new deals --

def test_a_new_deal_keeps_nothing_of_the_old_one():
    player = _player(no_trade_clause=True, no_trade_list=["Somewhere"],
                     two_way=True, ahl_salary=90_000, entry_level=True,
                     performance_bonus=500_000, modified_ntc_teams=8,
                     pending_extension_salary=5_000_000)
    team = Team("Here", "City", "Atlantic", "Eastern")
    assert rfa._sign_player(team, player, 1_000_000, 2, journal=False)
    c = player.contract
    assert (c.salary, c.years_remaining) == (1_000_000, 2)
    assert not (c.no_trade_clause or c.no_trade_list or c.two_way
                or c.ahl_salary or c.entry_level or c.performance_bonus
                or c.modified_ntc_teams or c.pending_extension_salary)


def test_a_qualifying_offer_is_never_under_the_minimum():
    low = caps.league_minimum_salary()
    assert rfa.qualifying_offer_for(_player(salary=775_000)) == low
    assert rfa.qualifying_offer_for(_player(salary=3_000_000)) == 3_000_000


def test_a_failed_sign_and_trade_leaves_him_as_he_was(monkeypatch):
    import trade_engine
    player = _player(salary=2_000_000, years_remaining=0, signing_bonus=70)
    player.qo_extended = True
    monkeypatch.setattr(trade_engine, "execute_trade",
                        lambda *a, **k: NS(summary="BLOCKED: no"))
    here = Team("Here", "City", "Atlantic", "Eastern")
    there = Team("There", "City", "Atlantic", "Eastern")
    assert rfa.execute_offer_sheet_trade(
        NS(rivalries=[]), there, here, player, 6_000_000, 5,
        {"package": [object()]}) is None
    c = player.contract
    assert (c.salary, c.years_remaining, c.signing_bonus) == (2_000_000, 0, 70)
    assert player.qo_extended


# -- the AI front office --

def test_an_ai_club_without_a_plan_gets_one():
    import ai_team_management as ai
    manager = ai.AITeamManager.__new__(ai.AITeamManager)
    manager.team_strategies, manager.gm_identities = {}, {}
    manager.gm_security, manager._sec_flags = {}, {}
    team = Team("Given Up", "City", "Atlantic", "Eastern")
    team.roster = [_player() for _ in range(3)]
    manager._league_ref = NS(teams=[team])
    strategy = manager._strategy_for(team)
    assert manager.team_strategies["Given Up"] is strategy
    assert manager._strategy_for(team) is strategy


def test_wanting_a_free_agent_grows_with_his_ability():
    import ai_team_management as ai
    manager = ai.AITeamManager.__new__(ai.AITeamManager)
    strategy = NS(position_needs=[], prefer_youth=False,
                  prefer_experience=False, priority=None)
    want = [manager._calculate_fa_priority(_player(), strategy, None, ovr)
            for ovr in (66, 74, 84)]
    assert want[0] < want[1] < want[2]


# -- the viewer --

def _viewer():
    from visualizer_engine import VisualizerEngine
    return VisualizerEngine("Home", "Away")


def test_the_picture_does_not_change_ends():
    viewer = _viewer()
    first = viewer.feed({"type": "skate", "t": 10.0, "period": 1,
                         "puck": (150, 30), "positions": {1: (180, 40)},
                         "attack_dir_home": 1.0})
    second = viewer.feed({"type": "skate", "t": 1210.0, "period": 2,
                          "puck": (50, 55), "positions": {1: (20, 45)},
                          "attack_dir_home": -1.0})
    for key in ("puck", "positions"):
        assert first.data[key] == second.data[key]


@pytest.mark.parametrize("strength, left", [("pp", 0), ("ev", 1), ("sh", 1)])
def test_only_a_power_play_goal_frees_him(strength, left):
    viewer = _viewer()
    viewer.feed({"type": "penalty", "t": 10.0, "period": 1, "player": 7,
                 "team": "Away", "minutes": 2})
    viewer.feed({"type": "goal", "t": 40.0, "period": 1, "shooter": 9,
                 "scoring_team": "Home", "strength": strength})
    state, _ = viewer._state_at(60.0)
    assert len(state.penalty_box) == left


def test_a_second_penalty_is_served_after_the_first():
    viewer = _viewer()
    for t in (10.0, 30.0, 30.0):   # the last one is the same event again
        viewer.feed({"type": "penalty", "t": t, "period": 1, "player": 7,
                     "team": "Away", "minutes": 2})
    state, _ = viewer._state_at(40.0)
    assert state.penalty_box[7] == pytest.approx(250.0)
