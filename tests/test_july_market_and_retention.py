"""July 1-14 belongs to the bidding market; stored games stay light."""
import os
import sys
from datetime import date
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import exploit_rulings_pd21 as rules
import roster_limits as rl
from fa_market_fixtures import fa_pool, league, short_team, P, PP, team

JUL1, JUL20 = date(2027, 7, 1), date(2027, 7, 20)


def test_window_reserves_good_and_expensive_free_agents():
    assert rules.market_first_blocks(82, JUL1)
    assert rules.market_first_blocks(60, JUL1, ask=5_000_000)
    assert not rules.market_first_blocks(66, JUL1, ask=900_000)
    assert not rules.market_first_blocks(82, JUL20)
    assert not rules.market_first_blocks(82, date(2027, 1, 5))


def test_good_free_agents_decide_across_the_rest_of_the_summer():
    kids = [P(PP.CENTER, 80, 5_000_000) for _ in range(200)]
    days = [rules.decision_day(k, JUL1) for k in kids]
    assert min(days) >= date(2027, 7, 15) and max(days) <= date(2027, 8, 31)
    assert max(days.count(d) for d in set(days)) < 20  # no single rush
    k, d = kids[0], days[0]
    assert rules.market_first_blocks(80, d, player=k) is False
    assert rules.market_first_blocks(80, JUL1, player=k)
    assert not rules.market_first_blocks(80, date(2027, 9, 1), player=k)
    assert not rules.market_first_blocks(60, JUL1, player=k)


def test_emergency_signing_waits_for_the_bidding_in_the_window():
    for day, signs in ((JUL1, False), (JUL20, True)):
        ai, fas = short_team(), fa_pool()
        lg = league([ai], fas)
        lg.current_date = day
        rep = rl.ensure_legal_lineup(ai, league=lg)
        assert bool(rep["signings"]) is signs, (day, rep)
        assert rl.can_dress_lineup(ai)


def _bids(pool, room):
    from ai_team_management import AITeamManager
    mgr = AITeamManager.__new__(AITeamManager)
    mgr._ext_plans, mgr.gm_security, mgr.gm_identities = {}, {}, {}
    mgr._spendable = lambda t, s=None: room
    mgr._fa_valuation_ovr = lambda p, t: p.overall_rating()
    mgr._player_ask = lambda p, o=None, league=None: p.asking_salary
    mgr._offer_boldness = lambda *a: 1.0
    mgr._analytics_offer_multiplier = lambda p, t: 1.0
    mgr._calculate_fa_priority = lambda *a: 1.0
    mgr._determine_contract_length = lambda *a, **k: 3
    ai = team("AI Club", [])
    ai.player_budget_remaining = lambda: room
    strat = NS(position_needs=[PP.CENTER], prefer_youth=False,
               prefer_experience=False, max_roster_age=40, min_roster_age=18)
    return [d.target_player.full_name
            for d in mgr._evaluate_free_agency(ai, strat, pool, JUL1)]


def test_clubs_bid_on_the_best_player_they_can_afford():
    pool = [P(PP.CENTER, 59, 1_100_000, name="Bargain"),
            P(PP.CENTER, 82, 9_000_000, name="Star"),
            P(PP.CENTER, 74, 3_000_000, name="Middle")]
    assert _bids(pool, 27_000_000)[0] == "Star"
    assert _bids(pool, 4_000_000)[0] == "Middle"


def _games(n):
    human = NS(team_name="Mine", is_user_team=True, is_human=True)
    a, b = NS(team_name="A"), NS(team_name="B")
    return human, [{
        "home_team": human if i % 2 else a, "away_team": b,
        "home_score": 3, "away_score": 1, "team_stats": {"A": 1},
        "game_stats": {}, "tactical_report": {"headline": "x"},
        "matchup_rows": [1], "commentary": {"t": 1}} for i in range(n)]


def test_old_ai_games_drop_the_report_and_human_games_keep_it(monkeypatch):
    import game_classes
    import game_manager
    from save_load_system import GameSaveManager
    human, games = _games(300)
    monkeypatch.setattr(game_classes, "is_human_managed", lambda t: t is human)
    gm = game_manager.GameManager.__new__(game_manager.GameManager)
    gm.game_results, gm.news_log = games, []
    gm._monthly_retention_prune = lambda: None

    saver = GameSaveManager.__new__(GameSaveManager)
    saver.game_manager = gm
    saved = saver._serialize_game_results()
    gm._trim_history_logs()
    for rows in (saved, gm.game_results):
        assert "tactical_report" not in rows[0]
        assert "commentary" not in rows[0] and "matchup_rows" not in rows[0]
        assert rows[0]["home_score"] == 3 and rows[0]["team_stats"]
        assert "tactical_report" in rows[1]
        assert "tactical_report" in rows[-2]


def test_prospect_world_never_uses_salted_hash():
    """Same seed must play the same season on every launch.

    weekly_batch picked depth prospects with hash(str(id)), which is
    salted per process: identical careers split on the first sim day.
    """
    import ast
    import prospect_world
    tree = ast.parse(open(prospect_world.__file__, encoding="utf-8").read())
    calls = [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Call)
             and getattr(n.func, "id", "") == "hash"]
    assert not calls, calls


def test_signed_20_year_old_turns_pro_at_ahl_level(monkeypatch):
    """The AHL door used the NHL call-up bar, so 62-67 rated 20-year-olds
    stayed in junior or Europe."""
    import pipeline_live as pl
    moved = []
    states = {}
    monkeypatch.setattr(pl, "player_state", lambda p, s: states[p.id])
    monkeypatch.setattr(pl, "_signed", lambda p: True)
    monkeypatch.setattr(pl, "validate_assignment", lambda p, r: (True, ""))
    monkeypatch.setattr(pl, "_readiness", lambda p, st: 0.0)
    monkeypatch.setattr(
        pl, "assign_player",
        lambda lg, t, p, route, *a, **k: (moved.append(p.full_name) or False, ""))
    kids = [P(PP.CENTER, 63, age=20, name="Ready"),
            P(PP.CENTER, 52, age=20, name="Raw"),
            P(PP.CENTER, 63, age=19, name="Teen")]
    for k in kids:
        states[k.id] = {"route": "juniors"}
    club = team("AI Club", [P(PP.GOALIE, 80)], prospects=kids)
    pl._ai_weekly_team(None, club, date(2027, 10, 9),
                       {"metrics": {}}, None, {"moves": []})
    assert moved == ["Ready"]
