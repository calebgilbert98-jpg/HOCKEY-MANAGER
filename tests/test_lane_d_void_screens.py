"""Lane D void screens: draft/recap/fantasy preseason, negotiation
picker, recall healthy/shortfall, shot chart auto-load+filters,
replay rink fill, multiplayer/settings density. Real data only --
empty states must say so and offer next steps, never fake content."""
import os
import sys
from datetime import date
from enum import Enum
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest


class Pos(Enum):
    CENTER = "C"; LEFT_WING = "LW"; RIGHT_WING = "RW"
    LEFT_DEFENSE = "LD"; RIGHT_DEFENSE = "RD"; GOALIE = "G"


POS = [Pos.LEFT_WING, Pos.CENTER, Pos.RIGHT_WING,
       Pos.LEFT_DEFENSE, Pos.RIGHT_DEFENSE]


def _player(i, ovr=None, age=26, yrs=3, pos=None):
    ovr = ovr or max(62, 93 - i)
    return NS(
        id=f"p{i}", full_name=f"Player {i}",
        first_name="Player", last_name=str(i),
        primary_position=pos or POS[i % 5], age=age,
        overall_rating=lambda o=ovr: o, overall=ovr / 100,
        potential_grade="B", leadership=70, morale=72,
        jersey_number=(i % 40) + 1,
        stats=NS(games_played=0, goals=0, assists=0, wins=0,
                 save_percentage=0.0, goals_against_avg=0.0, shutouts=0,
                 shots_against=0, plus_minus=0, penalties_in_minutes=0,
                 hits=0, blocked_shots=0, shots=0),
        last_season={"gp": 70, "g": 20, "a": 30},
        prior_season_stats=None, season_history=[], season_goal=None,
        contract=NS(salary=3_000_000, cap_hit=3_000_000,
                    years_remaining=yrs, no_movement_clause=False,
                    no_trade_clause=False, two_way=False),
        captaincy="C" if i == 0 else "", is_injured=False,
        ir_status="None", recent_game_grades=[], mesh_form=0.0,
        team_name="Toronto Maple Leafs", salary=3_000_000)


def _game():
    roster = [_player(i, age=22 + i % 14, yrs=1 if i % 5 == 0 else 3)
              for i in range(21)]
    roster.append(_player(30, 88, pos=Pos.GOALIE))
    roster.append(_player(31, 82, pos=Pos.GOALIE))
    ahl = [_player(100 + i, 78 - i // 2, age=21 + i % 8)
           for i in range(18)]
    ahl.append(_player(130, 76, pos=Pos.GOALIE))
    prosp = [_player(200 + i, 72 - i // 3, age=19) for i in range(10)]
    picks = {2027: [NS(round=r, year=2027, id=f"pk{r}",
                       original_team="Toronto Maple Leafs")
                    for r in range(1, 8)]}
    team = NS(team_name="Toronto Maple Leafs", roster=roster,
              ahl_roster=ahl, prospects=prosp, division="Atlantic",
              conference="Eastern", wins=0, losses=0, ot_losses=0,
              lineup={}, draft_picks=picks, is_user_team=True)
    teams = [team]
    for t, nm in enumerate(("Boston Bruins", "Montreal Canadiens")):
        teams.append(NS(team_name=nm,
                        roster=[_player(300 + t * 30 + i, 90 - i)
                                for i in range(20)],
                        ahl_roster=[], prospects=[], division="Atlantic",
                        conference="Eastern", wins=0, losses=0,
                        ot_losses=0, lineup={}, draft_picks={}))
    draft_class = [_player(500 + i, 84 - i // 4, age=18)
                   for i in range(64)]
    fas = [_player(700 + i, 85 - i, age=29, yrs=0) for i in range(8)]
    league = NS(teams=teams, free_agents=fas,
                draft_prospects=draft_class, entry_draft_session=None,
                draft_recap_history={}, schedule=[], season_year=2026)
    gm = NS(user_team=team, league=league,
            current_date=date(2026, 9, 15), free_agents=fas,
            game_results=[], sim_detail={"NHL": "full", "AHL": "quick"})
    gm.game_manager = gm
    gm.get_continue_state = lambda: ("Continue", [])
    return gm


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication(sys.argv)


def _mw(game):
    main = NS(game=game, _navigating=False)
    main.show_screen = lambda s: None
    main.show_player = lambda p: None
    return main


class _Any(str):
    """Headings may change their letters, not their words."""

    def __contains__(self, words):
        return str.__contains__(self.lower(), words.lower())


def _texts(widget):
    from PySide6.QtWidgets import QLabel, QPushButton
    out = [w.text() for w in widget.findChildren(QLabel)]
    out += [w.text() for w in widget.findChildren(QPushButton)]
    return _Any(" | ".join(out))


def test_draft_preseason_board_fills_with_real_class_and_capital(app):
    from native_ui.screens.draft import DraftScreen
    game = _game()
    scr = DraftScreen(game, _mw(game))
    scr.resize(1600, 950); scr.show(); scr.refresh()
    text = _texts(scr)
    assert "Draft war room — preseason" in text
    assert "64 prospects" in text
    # Pick-capital timeline grid: year rows x round columns.
    assert "YOUR PICK CAPITAL" in text
    assert "2027" in text and "R1" in text and "R7" in text
    assert "June 23" in text
    # Every tab's empty state is the filled preseason board.
    for idx in (2, 3, 4, 5, 6):
        scr._tabs.setCurrentIndex(idx)
        app.processEvents()
        assert "TOP OF THE CLASS" in _texts(scr) or \
            "YOUR PICK CAPITAL" in _texts(scr)


def test_draft_recap_empty_is_honest_and_filled(app):
    from native_ui.screens.draft_recap import DraftRecapScreen
    game = _game()
    scr = DraftRecapScreen(game, _mw(game))
    scr.resize(1600, 950); scr.show(); scr.refresh()
    text = _texts(scr)
    assert "No draft recaps yet" in text
    assert "WHAT THE RECAP WILL SHOW" in text.upper()
    assert "64 prospects" in text


def test_fantasy_idle_and_pending_fill(app):
    from native_ui.screens.fantasy_draft import FantasyDraftScreen
    game = _game()
    scr = FantasyDraftScreen(game, _mw(game))
    scr.resize(1600, 950); scr.show(); scr.refresh()
    text = _texts(scr)
    assert "No fantasy draft is pending" in text
    assert "Your core today" in text.upper() or \
        "YOUR CORE TODAY" in text
    assert scr._idle_host.isVisible()
    game.pending_fantasy_draft = True
    scr._idle_sig = None
    scr.refresh()
    assert "DRAFT PENDING" in _texts(scr).upper()
    assert scr._btn_begin.isVisible()


def test_draft_central_preview_rebuilds_with_career(app):
    from native_ui.screens.draft_central import DraftCentralScreen
    game = _game()
    scr = DraftCentralScreen(game, _mw(game))
    scr.resize(1600, 950); scr.show(); scr.refresh()
    text = _texts(scr)
    assert "Draft preview — not draft day" in text
    assert "64 prospects" in text
    assert scr._preview_host.isVisible()
    assert not scr._cols.isVisible()


def test_negotiation_picker_selects_player(app):
    from native_ui.screens.contract_negotiation import (
        ContractNegotiationScreen)
    game = _game()
    scr = ContractNegotiationScreen(game, _mw(game))
    scr.resize(1600, 950); scr.show(); scr.refresh()
    assert "pick one left" in scr._player_label.text()
    assert not scr._counter_btn.isEnabled()
    assert scr._picker_list.count() > 5
    # Expiring category lists expiring players first.
    pool, is_ext, is_elc = scr._picker_pool()
    assert is_ext and not is_elc
    assert pool[0].contract.years_remaining <= 1
    scr.set_negotiation(game.user_team.roster[0], is_extension=True)
    assert scr._player_label.text() == "Player 0"
    assert scr._counter_btn.isEnabled() or \
        "OVER CAP" in scr._preview_label.text()
    # Prospects = ELC, free agents = new contract.
    scr._set_picker_cat("prospects")
    _pool, is_ext, is_elc = scr._picker_pool()
    assert is_elc and not is_ext
    scr._set_picker_cat("free_agents")
    pool, is_ext, is_elc = scr._picker_pool()
    assert pool and not is_ext and not is_elc


def test_recall_healthy_depth_board_and_shortfall_candidates(app):
    from native_ui.screens.recall_picker import RecallPickerScreen
    game = _game()
    scr = RecallPickerScreen(game, _mw(game))
    scr.resize(1600, 950); scr.show(); scr.refresh()
    assert scr._healthy
    assert not scr._cand_group.isVisible()
    assert "depth board" in _texts(scr)
    for p in game.user_team.roster[:8]:
        p.is_injured = True
    scr.refresh()
    assert not scr._healthy
    assert scr._cand_group.isVisible()
    assert "SHORT-HANDED" in scr._banner.text()


def test_shot_chart_auto_loads_filters_and_empty(app):
    from native_ui.screens.shot_chart_viewer import ShotChartViewerScreen
    from shot_charts import ShotChartStore
    game = _game()
    scr = ShotChartViewerScreen(game, _mw(game))
    scr.resize(1600, 950); scr.show(); scr.refresh()
    assert scr._shots == []
    assert "no games captured" in scr._chart_title
    assert "Shot breakdown" in _texts(scr)
    store = ShotChartStore()
    shots = [{"x": 80, "y": 50, "side": "home", "result": "goal",
              "shooter_name": "Player 0"},
             {"x": 70, "y": 40, "side": "home", "result": "save"},
             {"x": 20, "y": 50, "side": "away", "result": "block"},
             {"x": 25, "y": 60, "side": "away", "result": "miss"}]
    store.add({"game_id": "G1", "home": "Toronto Maple Leafs",
               "away": "Boston Bruins", "date": "2026-10-10",
               "shots": shots})
    game.shot_chart_store = store
    scr.refresh()  # direct navigation auto-loads latest
    assert len(scr._shots) == 4
    assert scr._count_label.text() == "4 shots, 1 goals"
    scr._side.setCurrentIndex(1)  # Home only
    app.processEvents()
    assert len(scr._shots) == 2
    scr._result_cbs["save"].setChecked(False)
    app.processEvents()
    assert len(scr._shots) == 1
    # Explicit set_view contract preserved.
    scr.set_view(game_id="G1")
    assert len(scr._all_shots) == 4
    assert "Boston Bruins" in scr._chart_title


def test_replay_rink_fills_and_stacks_narrow(app):
    from PySide6.QtCore import Qt
    from native_ui.screens.replay import ReplayScreen
    game = _game()
    scr = ReplayScreen(game, _mw(game))
    scr.resize(1920, 1080); scr.show(); app.processEvents()
    scr.refresh(); app.processEvents()
    assert scr._split.orientation() == Qt.Horizontal
    assert scr._view.width() > 800
    assert "No completed games yet" in scr._scorebug.text()
    scr.resize(900, 800); app.processEvents()
    assert scr._split.orientation() == Qt.Vertical


def test_multiplayer_rail_and_lobby_preview(app):
    from native_ui.screens.multiplayer import MultiplayerScreen
    game = _game()
    scr = MultiplayerScreen(game, _mw(game))
    scr.resize(1600, 950); scr.show(); scr.refresh()
    text = _texts(scr)
    assert "Multiplayer league" in text
    assert "How a session runs" in text.upper() or \
        "HOW A SESSION RUNS" in text
    items = [scr._player_list.item(i).text()
             for i in range(scr._player_list.count())]
    assert any("Toronto Maple Leafs" in t for t in items)


def test_settings_tabs_have_fill(app):
    from native_ui.screens.settings import SettingsScreen
    game = _game()
    scr = SettingsScreen(game, _mw(game))
    scr.resize(1600, 950); scr.show(); scr.refresh()
    for idx in range(scr._tabs.count()):
        scr._tabs.setCurrentIndex(idx)
        app.processEvents()
        want = ("YOUR LAST GAMES", "HOW IT LOOKS",
                "HOW CLOSELY EACH LEAGUE IS PLAYED", "HEAR THEM",
                "YOUR JOB")[idx]
        assert want in _texts(scr._tabs.widget(idx)).upper()


def test_league_detail_card_is_on_the_simulation_tab(app):
    """It was hidden on every refresh and never shown again."""
    from native_ui.screens.settings import SettingsScreen
    game = _game()
    scr = SettingsScreen(game, _mw(game))
    scr.show()
    for _ in range(2):
        scr.refresh()
        scr._tabs.setCurrentIndex(2)
        app.processEvents()
        assert scr._detail_card.isVisible()
