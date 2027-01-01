"""Relocation, expansion, contract terms, bulk games and jersey numbers."""
import random
from types import SimpleNamespace as NS

import pytest

import expansion_live as ex
from game_classes import PlayerStats, Team, winning_goal


def test_a_new_name_reaches_everything_filed_under_the_old():
    club = NS(team_name="Old Club", text="The Old Club won")
    club.me = club
    rows = {("Old Club", "B"): {"team": "Old Club"}, "B|Old Club": 1, "x": 2}
    ex.rename_everywhere([club, rows], "Old Club", "New Club")
    assert club.team_name == "New Club" and club.text == "The Old Club won"
    assert list(rows) == [("New Club", "B"), "B|New Club", "x"]
    assert rows["New Club", "B"] == {"team": "New Club"}


def test_no_club_moves_during_a_multiplayer_game():
    league = NS(teams=[])
    with pytest.raises(ValueError, match="multiplayer"):
        ex.relocate_live(league, "A", "B", game=NS(mp_host=object()))


def test_the_winner_is_the_goal_after_the_losers_last():
    goals = [(True, 1), (False, 2), (True, 3), (True, 4)]
    assert winning_goal(goals, 3, 1) == 3
    assert winning_goal(goals, 1, 1) is None        # won in a shootout
    stats = PlayerStats()
    stats.book_game_extras(seconds=900, won=3, lost=2, winner=True)
    stats.book_game_extras(seconds=600, shorthanded=1)
    assert (stats.time_on_ice, stats.faceoff_wins, stats.game_winning_goals,
            stats.shorthanded_goals) == (1500, 3, 1, 1)


def test_six_years_for_a_stranger_seven_for_your_own():
    from salary_cap_system import signing_fits
    team = Team("A", "City", "Atlantic", "Eastern")
    player = NS(contract=None, rights_team="")
    assert signing_fits(team, player, 2_000_000, 6) == (True, "")
    assert signing_fits(team, player, 2_000_000, 7)[1] == "illegal_terms"
    player.rights_team = "A"
    assert signing_fits(team, player, 2_000_000, 7)[0]


def _league(human=()):
    from player_generator import PlayerGenerator
    make, teams = PlayerGenerator(), []
    random.seed(4)
    for name in ("A", "B"):
        team = Team(name, "City", "Atlantic", "Eastern")
        team.is_human_managed = name in human
        for spot in ("LEFT_WING", "CENTER", "RIGHT_WING", "LEFT_DEFENSE",
                     "RIGHT_DEFENSE") * 5 + ("GOALIE",) * 2:
            from game_classes import PlayerPosition
            p = make.create_player(skill_tier="NHL_DEPTH", position=getattr(
                PlayerPosition, spot), age_category="PRIME", team_name=name)
            team.roster.append(p)
        teams.append(team)
    return teams


def test_two_managers_must_both_agree_to_a_trade():
    from trade_engine import execute_trade, shop_player
    a, b = _league(human=("A", "B"))
    mine, theirs = a.roster[0], b.roster[0]
    deal = execute_trade(a, b, [mine], [theirs])
    assert "hasn't agreed" in deal.summary and mine in a.roster
    assert shop_player(mine, a, teams=[a, b]) == []
    deal = execute_trade(a, b, [mine], [theirs], consented=True)
    assert mine in b.roster, deal.summary


def test_quick_detail_games_book_the_whole_line():
    from bulk_event_model import simulate_bulk_game
    from game_manager import GameManager
    home, away = _league()
    gm = GameManager.__new__(GameManager)
    gm.league, gm.current_date = None, None
    gm._check_player_records = lambda player: None
    gm.user_team, gm.news_log = home, []
    wins = 0
    for seed in range(6):
        result = simulate_bulk_game(home, away, 3.1, 3.1,
                                    rng=random.Random(seed))
        gm._apply_bulk_event_result(result, home, away)
        wins += not result["shootout"]
    skaters = [p.stats for t in (home, away) for p in t.roster]
    assert sum(s.game_winning_goals for s in skaters) == wins
    assert sum(s.faceoff_wins for s in skaters) \
        == sum(s.faceoff_losses for s in skaters) > 200
    ice = max(s.time_on_ice / max(1, s.games_played) for s in skaters)
    assert 15 * 60 < ice < 32 * 60


def test_jersey_numbers_go_through_the_host():
    from game_manager import GameManager
    from multiplayer.protocol import SUPPORTED_ACTIONS
    team, _ = _league()
    one, two = team.roster[:2]
    one.jersey_number, two.jersey_number = 21, 22
    gm = GameManager.__new__(GameManager)
    assert "set_jersey" in SUPPORTED_ACTIONS
    assert not gm._mp_set_jersey({"player_id": one.id, "number": 22},
                                 team, None)[0]
    ok, text = gm._mp_set_jersey({"player_id": one.id, "number": 23},
                                 team, None)
    assert ok and one.jersey_number == 23, text
