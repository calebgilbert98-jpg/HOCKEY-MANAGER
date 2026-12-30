"""game_results must serialize team/player refs, not full objects.

Regression: home/away/winner embedded live Team objects and each
game_stats row a full Player (~1.1MB/result uncompressed); restore
already expected __team_ref__ but serializer never emitted it.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from types import SimpleNamespace as NS
from save_load_system import GameSaveManager

def _mgr(results):
    m = GameSaveManager.__new__(GameSaveManager)
    m.game_manager = NS(game_results=results)
    return m

def test_refs_emitted_live_untouched():
    team = NS(team_name="Toronto Maple Leafs", roster=[1,2])
    away = NS(team_name="Boston Bruins", roster=[])
    player = NS(id=42, full_name="Test Player", team_name=team.team_name,
                primary_position=NS(value="C"))
    r = {"home_team": team, "away_team": away, "winner": team,
         "home_score": 3, "away_score": 2,
         "game_stats": {"42": {"player": player, "g": 1}},
         "event_log": []}
    out = _mgr([r])._serialize_game_results()
    assert out[0]["home_team"] == {"__team_ref__": "Toronto Maple Leafs"}
    assert out[0]["winner"] == {"__team_ref__": "Toronto Maple Leafs"}
    pref = out[0]["game_stats"]["42"]["player"]
    assert pref["__player_ref__"] == 42 and pref["full_name"] == "Test Player"
    assert pref["primary_position"] == "C"
    # live result not mutated
    assert r["home_team"] is team
    assert r["game_stats"]["42"]["player"] is player

def test_string_teams_pass_through():
    r = {"home_team": "A", "away_team": "B", "winner": "A", "game_stats": {}}
    out = _mgr([r])._serialize_game_results()
    assert out[0]["home_team"] == "A"

if __name__ == "__main__":
    test_refs_emitted_live_untouched(); test_string_teams_pass_through()
    print("game results refs: 2/2 pass")
