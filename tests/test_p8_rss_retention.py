"""P8 lane B RSS retention (REPORT4): append-only log caps + detail
strip + allocator release. Almanac state must survive pruning."""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _gm():
    from game_manager import GameManager
    gm = GameManager.__new__(GameManager)
    gm.game_results = []
    gm.news_log = []
    gm.current_date = date(2036, 8, 1)
    gm.league = None
    gm._rebuild_result_index = lambda: None
    return gm


def test_detail_strip_without_game_stats():
    """Regression: strip was gated on "game_stats" in result, so
    lines/events/event_log survived on 1,840/1,951 results at S10."""
    gm = _gm()
    gm.game_results = [{"lines": {"x": 1}, "events": [1],
                        "event_log": [1], "home_score": 3}
                       for _ in range(1000)]
    gm._trim_history_logs()
    with_lines = [r for r in gm.game_results if "lines" in r]
    assert len(with_lines) <= gm.RESULTS_DETAIL_KEEP
    # Score rows themselves are retained (almanac-adjacent history).
    assert all(r["home_score"] == 3 for r in gm.game_results)


def test_monthly_prune_caps_append_only_logs():
    from game_classes import Team
    gm = _gm()

    class _League:
        season_year = 2036
        free_agents = []
        draft_prospects = []
        undrafted_pool = []
        teams = []
        trade_market = {}

    lg = _League()
    t = Team("Testers", "Test City", "Atlantic", "Eastern")
    t.roster = []
    t.ahl_roster = []
    t.prospects = []
    t.dressing_room = {
        "practice_history": [{"i": i} for i in range(400)],
        "arrivals": {999001: {"gp_at_arrival": 0}},
    }
    lg.teams = [t]
    lg.trade_market = {
        "listings": ([{"status": "closed", "id": i} for i in range(500)]
                     + [{"status": "open", "id": "keep-me"}]),
        "trade_ledger": ([{"season": 2035, "player_id": "1"}] * 300
                         + [{"season": 2036, "player_id": "2"}]),
    }
    gm.league = lg
    gm._monthly_retention_prune()
    assert len(t.dressing_room["practice_history"]) == \
        gm.PRACTICE_HISTORY_KEEP
    # Newest practice entries kept.
    assert t.dressing_room["practice_history"][-1]["i"] == 399
    assert t.dressing_room["arrivals"] == {}
    listings = lg.trade_market["listings"]
    assert any(li.get("id") == "keep-me" for li in listings)
    assert len(listings) == gm.CLOSED_LISTINGS_KEEP + 1
    # Anti-flip ledger: current season only (only season ever read).
    assert lg.trade_market["trade_ledger"] == [
        {"season": 2036, "player_id": "2"}]


def test_release_allocator_memory_never_raises():
    from game_manager import release_allocator_memory
    release_allocator_memory()


def test_practice_history_capped_at_append():
    from dressing_room import _practice_receipt

    class _Team:
        pass

    t = _Team()
    t.team_name = "Testers"
    t.dressing_room = {"practice_receipts": [],
                       "practice_history": [{"i": i} for i in range(200)]}
    for i in range(30):
        _practice_receipt(t, kind="practice", note=str(i))
    assert len(t.dressing_room["practice_history"]) <= 60
    assert len(t.dressing_room["practice_receipts"]) <= 20
