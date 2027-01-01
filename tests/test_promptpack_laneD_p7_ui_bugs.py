"""Lane D second pass (P7): Team Leaders 0s, roster POS "?", streak
"—", hub inbox lying. Root causes were wrong-attribute reads:
legacy p.goals vs p.stats, p.position vs p.primary_position,
t.streak (does not exist) vs gm.game_results, game/gm.inbox+msg.read
vs team.inbox.messages+msg.is_read."""
import os, sys
from types import SimpleNamespace as NS
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class Pos:
    def __init__(self, name, value):
        self.name, self.value = name, value
    def __str__(self):
        return f"PlayerPosition.{self.name}"


def _player(name, pos, gp, g, a):
    # Legacy direct attrs stay 0 in the real sim; stats carry truth.
    return NS(full_name=name, primary_position=pos,
              games_played=0, goals=0, assists=0, points=0,
              stats=NS(games_played=gp, goals=g, assists=a))


def test_team_leaders_read_p_stats_and_exclude_goalies():
    from native_ui.screens.team import leaders_for_team
    team = NS(roster=[
        _player("Goalie", Pos("GOALIE", "G"), 8, 0, 9),  # most "points"
        _player("Winger", Pos("LEFT_WING", "LW"), 8, 6, 2),
        _player("Center", Pos("CENTER", "C"), 8, 1, 7),
        _player("Depth", Pos("RIGHT_DEFENSE", "RD"), 8, 0, 1),
    ])
    leaders = leaders_for_team(team)
    assert [row[0] for row in leaders] == ["Winger", "Center", "Depth"]
    assert leaders[0] == ("Winger", "LW", "8", "6", "2")
    assert leaders[1] == ("Center", "C", "8", "1", "7")


def test_player_table_pos_from_primary_position():
    from native_ui.widgets.player_table import PlayerTable
    p = _player("Winger", Pos("LEFT_WING", "LW"), 8, 6, 2)
    assert not hasattr(p, "position")
    assert PlayerTable._pos_str(p) == "LW"
    assert PlayerTable._pos_str(
        _player("G", Pos("GOALIE", "G"), 8, 0, 0)) == "G"


def _result(home, away, winner, preseason=False, overtime=False):
    return {"home_team": NS(team_name=home), "away_team": NS(team_name=away),
            "winner": NS(team_name=winner), "home_score": 3,
            "away_score": 2, "preseason": preseason,
            "overtime": overtime, "shootout": False}


def _gm(results):
    return NS(game_results=results, league=None, user_team=None)


def test_standings_streak_derived_regular_only():
    from native_ui.screens.standings import _streaks_by_team
    results = [
        _result("Boston Bruins", "Buffalo Sabres", "Buffalo Sabres",
                preseason=True),
        _result("Boston Bruins", "Buffalo Sabres", "Boston Bruins"),
        _result("Buffalo Sabres", "Boston Bruins", "Boston Bruins"),
        _result("Buffalo Sabres", "Toronto Maple Leafs",
                "Toronto Maple Leafs", overtime=True),
    ]
    streaks = _streaks_by_team(_gm(results))
    assert streaks["Boston Bruins"] == "W2"   # preseason loss excluded
    assert streaks["Buffalo Sabres"] == "L3"  # OTL counts as loss
    assert _streaks_by_team(_gm([])) == {}


def test_team_screen_streak_and_form_from_game_results():
    from native_ui.screens.team import results_for_team, streak_str
    results = [
        _result("Boston Bruins", "Buffalo Sabres", "Buffalo Sabres",
                preseason=True),
        _result("Boston Bruins", "Buffalo Sabres", "Boston Bruins"),
        _result("Buffalo Sabres", "Boston Bruins", "Buffalo Sabres",
                overtime=True),
    ]
    form = results_for_team(_gm(results), "Boston Bruins",
                            regular_only=False)
    assert [r[0] for r in form] == ["W", "OTL"]  # real OTL flag
    assert streak_str(form) == "L1"
    assert streak_str([]) == "—"
    # Preseason-only: form shows it, regular streak does not.
    pre = [_result("Boston Bruins", "Buffalo Sabres", "Boston Bruins",
                   preseason=True)]
    assert len(results_for_team(_gm(pre), "Boston Bruins",
                                regular_only=False)) == 1
    assert results_for_team(_gm(pre), "Boston Bruins") == []


def test_hub_inbox_unread_from_team_inbox_is_read():
    from native_ui.main_window import _inbox_unread_count
    msgs = [NS(subject="a", is_read=False), NS(subject="b", is_read=False),
            NS(subject="c", is_read=True),
            {"subject": "d", "is_read": False}]
    team = NS(inbox=NS(messages=msgs))
    gm = NS(user_team=team, inbox=None)   # gm.inbox is None in real saves
    assert _inbox_unread_count(gm, gm) == 3
    assert _inbox_unread_count(gm, gm, team) == 3
    empty = NS(user_team=NS(inbox=NS(messages=[])), inbox=None)
    assert _inbox_unread_count(empty, empty) == 0


def test_hub_streak_str_counts_run():
    from native_ui.main_window import HubPage
    assert HubPage._streak_str(["L", "W", "W", "W"]) == "W3"
    # An overtime loss is its own streak in NHL standings, not part of L.
    assert HubPage._streak_str(["W", "OTL", "L"]) == "L1"
    assert HubPage._streak_str([]) == "—"
