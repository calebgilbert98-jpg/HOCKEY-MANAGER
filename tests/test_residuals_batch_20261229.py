"""Residuals batch 2026-12-29: replay/compare/morale/analytics voids,
fantasy pending tabs, entry-draft parity, AHL Poisson truth,
except-pass sample, legacy snapshot route guards."""
import os
import random
import sys
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="module")
def career():
    """A new Small career and the real screens over it."""
    import contextlib
    import io
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    with contextlib.redirect_stdout(io.StringIO()):
        from game_manager import GameManager
        gm = GameManager()
        gm._headless_sim = True
        gm.apply_startup_settings({
            "database_size": "Small", "user_team": "Boston Bruins",
            "rng_seed": 5})
        gm.set_user_team("Boston Bruins")
        gm.setup_new_game()
    main = NS(game=gm, _navigating=False, show_screen=lambda *a: None,
              show_player=lambda p: None)
    return gm, main


def _shown(screen):
    from PySide6.QtWidgets import QLabel, QTextEdit
    return " | ".join(
        [w.text() for w in screen.findChildren(QLabel)]
        + [w.toPlainText() for w in screen.findChildren(QTextEdit)])


def _tabs(screen):
    from PySide6.QtWidgets import QTabWidget
    return [w.tabText(i) for w in screen.findChildren(QTabWidget)
            for i in range(w.count())]


def _src(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


# -- AHL Poisson truth ---------------------------------------------------

class _Pos:
    def __init__(self, v):
        self.value = v


class _Player:
    _next = 0

    def __init__(self, pos, ovr):
        _Player._next += 1
        self.id = _Player._next
        self.full_name = f"P{_Player._next}"
        self.primary_position = _Pos(pos)
        self._ovr = ovr
        self.ahl_stats = None

    def overall_rating(self):
        return self._ovr


def _farm():
    farm = ([_Player("C", 78 - i) for i in range(6)]
            + [_Player("LW", 76 - i) for i in range(6)]
            + [_Player("RW", 75 - i) for i in range(6)]
            + [_Player("LD", 74 - i) for i in range(5)]
            + [_Player("RD", 73 - i) for i in range(5)]
            + [_Player("G", 76), _Player("G", 70)])
    parent = NS(ahl_roster=farm)
    return NS(parent_team=parent), farm


def test_ahl_final_allocated_to_players():
    import ahl_system
    random.seed(7)
    for team_goals, opp_goals, ot in ((4, 2, False), (0, 3, False),
                                      (3, 2, True), (2, 3, True)):
        ahl_team, farm = _farm()
        n = ahl_system.log_scheduled_game_for_club(
            ahl_team, team_goals, opp_goals, ot)
        skaters = [p for p in farm
                   if p.primary_position.value != "G"
                   and p.ahl_stats and p.ahl_stats.games_played]
        goalies = [p for p in farm
                   if p.primary_position.value == "G"
                   and p.ahl_stats and p.ahl_stats.games_played]
        assert len(skaters) == 18, len(skaters)  # dressed, not all 28
        assert len(goalies) == 1
        assert n == 19
        # One truth: skater goals sum to the club's GF.
        assert sum(p.ahl_stats.goals for p in skaters) == team_goals
        # Assists bounded by 2 per goal, distinct helpers.
        assists = sum(p.ahl_stats.assists for p in skaters)
        assert 0 <= assists <= 2 * team_goals
        for p in skaters:
            assert p.ahl_stats.shots >= p.ahl_stats.goals
        g = goalies[0].ahl_stats
        assert g.goals_against == opp_goals
        assert g.saves == g.shots_against - opp_goals
        if team_goals > opp_goals:
            assert (g.wins, g.losses, g.ot_losses) == (1, 0, 0)
        elif ot:
            assert (g.wins, g.losses, g.ot_losses) == (0, 0, 1)
        else:
            assert (g.wins, g.losses, g.ot_losses) == (0, 1, 0)
        assert g.shutouts == (1 if opp_goals == 0 else 0)


def test_ahl_scheduled_day_passes_final():
    src = _src("ahl_league.py")
    assert "log_scheduled_game_for_club(\n                            teams[hi], hs, aws, ot)" in src
    assert "teams[ai], aws, hs, ot" in src


# -- morale scale + fill ---------------------------------------------------

def test_morale_not_times_ten(career):
    from PySide6.QtWidgets import QHeaderView, QTableWidget
    from native_ui.screens.morale import MoraleScreen
    gm, main = career
    for p in gm.user_team.roster:
        p.morale = 63
    screen = MoraleScreen(gm, main)
    screen.refresh()
    table = screen._response_table      # the Room tab's list
    assert isinstance(table, QTableWidget)
    heads = [table.horizontalHeaderItem(c).text()
             for c in range(table.columnCount())]
    col = heads.index("Morale")
    assert table.rowCount() >= 20
    assert {table.item(r, col).text()
            for r in range(table.rowCount())} == {"63/100"}
    # The reason column takes the spare width.
    assert table.horizontalHeader().sectionResizeMode(
        heads.index("What's on his mind")) == QHeaderView.Stretch


# -- analytics / compare / replay density ---------------------------------

def test_analytics_preseason_fills(career):
    from native_ui.screens.analytics import AnalyticsScreen
    screen = AnalyticsScreen(*career)
    screen.refresh()
    shown = _shown(screen)
    for panel in ("What lights up after game one", "First fixtures",
                  "Roster depth by position", "LAST SEASON'S PRODUCTION"):
        assert panel.lower() in shown.lower()


def test_compare_scorecard(career):
    from native_ui.screens.compare import CompareScreen
    gm, main = career
    pair = [p for p in gm.user_team.roster
            if p.primary_position.name == "CENTER"][:2]
    screen = CompareScreen(gm, main)
    screen.refresh()
    assert "scorecard" not in _shown(screen).lower()
    screen.set_players(pair)
    shown = _shown(screen).lower()
    assert all(p.full_name.lower() in shown for p in pair)
    assert "category scorecard" in shown
    assert "biggest attribute gaps" in shown


def test_bulk_final_replay_log_not_empty():
    # Bulk/lightweight finals recorded event_log=[] -> empty Replay
    # for most of the schedule. Adapter converts real bulk events.
    from bulk_event_model import replay_event_log, replay_game_stats
    scorer, helper, goalie = _Player("C", 85), _Player("LW", 82), \
        _Player("G", 84)
    events = [
        {"t": 100.0, "type": "faceoff", "team": "H", "player": scorer},
        {"t": 1300.0, "type": "goal", "team": "H", "player": scorer,
         "shooter": scorer, "assists": [helper], "grade": "A",
         "period": "2", "home_score": 1, "away_score": 0},
        {"t": 1400.0, "type": "save", "team": "A", "shooter": helper,
         "goalie": goalie, "grade": "B"},
        {"t": 1500.0, "type": "penalty", "team": "A",
         "player": helper, "minutes": 2},
    ]
    log = replay_event_log(events)
    assert [e["type"] for e in log] == ["FACEOFF", "GOAL", "SAVE",
                                        "PENALTY"]
    goal = log[1]
    assert goal["period"] == 2 and goal["timestamp"] == 100.0
    assert goal["details"]["scorer_id"] == scorer.id
    assert goal["details"]["assist_ids"] == [helper.id]
    assert goal["details"]["shot_quality"] == "high"
    assert log[2]["details"]["goaltender_id"] == goalie.id
    side = NS(stats={scorer.id: {"player": scorer, "goals": 1,
                                 "assists": 0, "shots": 3, "hits": 1,
                                 "blocks": 0, "fo_wins": 5,
                                 "fo_losses": 4, "pim": 0,
                                 "toi_s": 900}},
              goalie_line={"player": goalie, "saves": 20,
                           "shots_against": 21, "goals_against": 1})
    gs = replay_game_stats({"sides": {"H": side}})
    assert gs[str(scorer.id)]["g"] == 1
    assert gs[str(goalie.id)]["saves"] == 20
    gm_src = _src("game_manager.py")
    assert "_bulk_event_log_by_game" in gm_src
    assert "'event_log': [],  # No event log" not in gm_src


def test_replay_empty_and_strip(career):
    from native_ui.screens.replay import ReplayScreen
    screen = ReplayScreen(*career)
    screen.refresh()
    shown = _shown(screen)
    assert "No final on file yet." in shown
    assert "Your next fixtures" in shown


# -- fantasy pending surface ------------------------------------------------

def _fantasy_game():
    def mk(name, pos, ovr, age=25):
        p = _Player(pos, ovr)
        p.full_name = name
        p.age = age
        p.potential_grade = "B"
        p.salary = 1_000_000
        return p
    roster = ([mk(f"F{i}", "C" if i < 4 else "LW", 85 - i)
               for i in range(13)]
              + [mk(f"D{i}", "LD", 82 - i) for i in range(7)]
              + [mk("G0", "G", 84), mk("G1", "G", 78)])
    team = NS(team_name="User Club", league_name="National Hockey League",
              roster=roster, ahl_roster=[], prospects=[],
              salary_cap=104_000_000)
    other = NS(team_name="Other Club",
               league_name="National Hockey League",
               roster=[mk("Star", "C", 95)], ahl_roster=[],
               prospects=[], salary_cap=104_000_000)
    gm = NS(league=NS(teams=[team, other]), user_team=team,
            pending_fantasy_draft=True)
    return gm, team


def test_fantasy_pending_status_and_prequeue():
    from native_ui.screens import fantasy_draft as fd
    gm, team = _fantasy_game()
    st = fd.pending_status(gm)
    assert st["pending"] and st["available"]
    assert st["available"][0]["name"] == "Star"  # pool preview ranked
    assert st["assistant"] and st["projected"]["lines"]["F1"]
    assert st["queue"] == []
    star_id = st["available"][0]["id"]
    assert fd.queue_action(gm, "add", star_id) is None
    st2 = fd.pending_status(gm)
    assert [q["name"] for q in st2["queue"]] == ["Star"]
    assert fd.queue_action(gm, "remove", star_id) is None
    assert fd.pending_status(gm)["queue"] == []
    # Card/compare data works before Begin (no manager).
    card = fd.player_card_data(gm, star_id)
    assert card and card["name"] == "Star"


def test_fantasy_pending_ui_surfaces_tabs():
    """The queue made before the draft is there when it begins."""
    import contextlib
    import io
    from native_ui.screens import fantasy_draft as fd
    from game_manager import GameManager
    with contextlib.redirect_stdout(io.StringIO()):
        gm = GameManager()
        gm._headless_sim = True
        gm.apply_startup_settings({
            "database_size": "Small", "user_team": "Boston Bruins",
            "rng_seed": 6})
        gm.set_user_team("Boston Bruins")
        gm.setup_new_game()
        gm.pending_fantasy_draft = True
        wanted = str(fd.pending_status(gm)["available"][3]["id"])
        assert fd.queue_action(gm, "add", wanted) is None
        assert fd.begin_fantasy_draft(gm) == ""
        manager, _err = fd._get_manager(gm)
    assert [str(x) for x in manager.user_queue] == [wanted]


def test_fantasy_tabs_work_before_the_draft(career):
    from native_ui.screens.fantasy_draft import FantasyDraftScreen
    gm, main = career
    gm.pending_fantasy_draft = True
    try:
        screen = FantasyDraftScreen(gm, main)
        screen.refresh()
        assert {"Available", "Assistant GM", "Queue", "Projected Lines",
                "Compare"} <= set(_tabs(screen))
        assert "Draft pending" in _shown(screen)
    finally:
        gm.pending_fantasy_draft = False


def test_entry_draft_tabs(career):
    from native_ui.screens.draft import DraftScreen
    screen = DraftScreen(*career)
    screen.refresh()
    assert {"Assistant GM", "Queue", "Projected"} <= set(_tabs(screen))


# -- entry draft parity ------------------------------------------------------

def test_entry_draft_parity_helpers():
    from native_ui.screens import draft as dr
    gm, team = _fantasy_game()
    prospects = []
    for i, (pos, ovr) in enumerate((("C", 70), ("LD", 72), ("G", 68),
                                    ("RW", 71))):
        p = _Player(pos, ovr)
        p.full_name = f"Prospect{i}"
        p.age = 18
        p.potential_grade = "A" if i == 1 else "B"
        prospects.append(p)
    gm.league.draft_prospects = prospects
    gm.league.entry_draft_session = None
    recs = dr.assistant_recommendations(gm, 4)
    assert len(recs) == 4 and all(r["why"] for r in recs)
    assert dr.queue_action(gm, "add", str(prospects[0].id)) == ""
    assert [q["name"] for q in dr.queue_get(gm)] == ["Prospect0"]
    ok, msg = dr.queue_auto_pick(gm)
    assert not ok and "not active" in msg.lower()
    depth = dr.projected_depth(gm)
    assert depth["groups"]["NHL roster"]


# -- except-pass sample + legacy route ---------------------------------------

def test_except_pass_sample_converted():
    import ast
    files = ["ahl_league.py", "ahl_system.py",
             "native_ui/screens/replay.py", "native_ui/screens/compare.py",
             "native_ui/screens/morale.py",
             "native_ui/screens/analytics.py",
             "native_ui/screens/fantasy_draft.py",
             "native_ui/screens/draft.py", "native_ui/screens/base.py"]
    for rel in files:
        tree = ast.parse(_src(rel))
        n = sum(1 for node in ast.walk(tree)
                if isinstance(node, ast.ExceptHandler)
                and len(node.body) == 1
                and isinstance(node.body[0], ast.Pass))
        assert n == 0, (rel, n)


def test_legacy_snapshot_route_documented():
    debt = _src("DELETE_DEBT.md")
    assert "git push origin HEAD:native-ui" in debt
    assert "fast-forward" in debt
    wf = _src(".github/workflows/build-native.yml")
    assert "Legacy quarantine guard" in wf


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_") and callable(fn):
            fn()
            print("PASS", name)
    print("ALL PASS")
