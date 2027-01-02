"""Lane B void/sparse fill: profile tabs, scout synthesis, compare,
tactics, morale, development render hero/panels/read strips with real
data, honest empty states, fog-safe non-own reads, and no bottom void
(panels/verdict reach the tab's bottom edge at 1080p)."""
import os
import sys
from enum import Enum
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest


class Pos(Enum):
    CENTER = "C"; LEFT_WING = "LW"; RIGHT_WING = "RW"
    LEFT_DEFENSE = "LD"; RIGHT_DEFENSE = "RD"; GOALIE = "G"


ATTRS = ("shooting passing vision hockey_iq leadership determination "
         "teamwork discipline composure work_ethic coachability "
         "adaptability skating stamina endurance strength balance "
         "agility speed checking consistency important_matches "
         "confidence focus injury_proneness goaltending positioning "
         "reflexes").split()


def _player(i, name, pos, ovr=85, team_name="Toronto Maple Leafs"):
    p = NS(id=i, first_name=name.split()[0], last_name=name.split()[1],
           full_name=name, primary_position=pos, secondary_positions=[],
           age=22 + i % 10, overall=ovr / 100,
           overall_rating=lambda o=ovr: o, potential_grade="B",
           potential=88, jersey_number=i + 9, team_name=team_name,
           nationality="Canada", height="6'1\"", weight=195,
           handedness="Left", morale=72, happiness=68, loyalty=74,
           ambition="cup", reputation=61, controversy=18,
           base_controversy=15, condition=88.0, game_energy=92.0,
           is_injured=False, injury_type="None", last_injury="Shoulder",
           games_remaining_injured=0, career_games_missed=24,
           days_missed=61, ir_status="None",
           suspension_games_remaining=0, squad_status="Key Player",
           playing_time_concern=22, transfer_requested=False,
           promise_made="", last_chat="2026-10-02", traits=["speedster"],
           clutch_tags=[], playoff_stars=2, game7_stars=0,
           career_moments=[{"text": "Hat trick vs Boston",
                            "date": "2026-03-14"}],
           career_accolades=[{"award": "Stanley Cup", "year": "2025-26"}],
           relationships={}, family_ids=[], reputation_history=[],
           controversy_history=[], coach_bonds={},
           season_history=[{"season": 2025, "team": "TOR", "gp": 72,
                            "g": 28, "a": 41, "pim": 34, "shots": 210}],
           playoff_history=[{"season": 2025, "gp": 12, "g": 5, "a": 7,
                             "pim": 6}],
           farm_history=[], position_familiarity={"C": 100, "LW": 72},
           offseason_program=None, season_goal=None,
           recent_game_grades=[72, 80, 65, 88, 77, 91, 70, 84],
           mesh_form=0.32, mesh_streak=3, current_point_streak=4,
           longest_point_streak=9, hat_tricks_career=3,
           draft_year=2021, draft_position="Round 1, Pick 12",
           captaincy="C" if i == 1 else "",
           stats=NS(games_played=34, goals=16, assists=24, wins=18,
                    losses=9, save_percentage=0.918,
                    goals_against_avg=2.61, goals_against_average=2.61,
                    shutouts=3, shots_against=900, saves=826,
                    plus_minus=12, penalties_in_minutes=20, hits=54,
                    blocked_shots=31, shots=118),
           playoff_stats=NS(games_played=0, goals=0, assists=0, wins=0,
                            losses=0, saves=0, shots_against=0,
                            shutouts=0, penalties_in_minutes=0),
           ahl_stats=NS(games_played=0, goals=0, assists=0),
           contract=NS(salary=6500000, cap_hit=6500000,
                       years_remaining=3, no_movement_clause=False,
                       no_trade_clause=True, two_way=False,
                       entry_level=False, signing_bonus=500000,
                       ahl_salary=0, modified_ntc_teams=0),
           last_season={"gp": 72, "g": 28, "a": 41},
           prior_season_stats=None)
    for j, a in enumerate(ATTRS):
        setattr(p, a, 55 + ((i * 7 + j * 3) % 40))
    p.injury_proneness = 32
    return p


def _game():
    positions = [Pos.CENTER, Pos.LEFT_WING, Pos.RIGHT_WING] * 4 + \
        [Pos.LEFT_DEFENSE, Pos.RIGHT_DEFENSE] * 3 + [Pos.GOALIE] * 2
    names = ["Alpha Centre", "Beta Wing", "Gamma Wing", "Delta Centre",
             "Echo Wing", "Foxtrot Wing", "Golf Centre", "Hotel Wing",
             "India Wing", "Juliet Centre", "Kilo Wing", "Lima Wing",
             "Mike Defence", "November Defence", "Oscar Defence",
             "Papa Defence", "Quebec Defence", "Romeo Defence",
             "Sierra Goalie", "Tango Goalie"]
    roster = [_player(i + 1, n, positions[i], 92 - i)
              for i, n in enumerate(names)]
    coach = NS(id="coach1", full_name="Head Coachman",
               role=NS(name="HEAD_COACH", value="Head Coach"),
               gm_trust=74, ambition="climb", control_need=55,
               leadership=14, years_with_team=3)
    team = NS(team_name="Toronto Maple Leafs", roster=roster,
              ahl_roster=[], prospects=[], staff=[coach],
              division="Atlantic", conference="Eastern", wins=20,
              losses=12, ot_losses=3, cap_space=4000000, lineup={},
              scouting_reports={}, analytics_games=[], dynamics_log=[],
              line_control="coach", tactics_familiarity=76)
    rival = _player(99, "Rival Star", Pos.CENTER, 90,
                    team_name="Boston Bruins")
    other = NS(team_name="Boston Bruins", roster=[rival], ahl_roster=[],
               prospects=[], staff=[])
    league = NS(teams=[team, other], free_agents=[],
                standings={"Toronto Maple Leafs": {"W": 20, "L": 12,
                                                   "OTL": 3}},
                season_year=2026, draft_prospects=roster[:8],
                draft_reentries=[], rivalries=[])
    gm = NS(user_team=team, league=league, current_date="2026-12-01")
    game = NS(game_manager=gm, user_team=team, league=league,
              current_date="2026-12-01")
    return game, team, roster, rival


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    from native_ui.theme import theme_qss
    qapp = QApplication.instance() or QApplication(sys.argv)
    qapp.setStyleSheet(theme_qss())
    return qapp


def _mw():
    return NS(show_screen=lambda *a: None, show_player=lambda p: None,
              _navigating=False, add_news=lambda *a: None)


def _all_text(widget):
    from PySide6.QtWidgets import QLabel, QPushButton
    return " ".join([lab.text() for lab in widget.findChildren(QLabel)]
                    + [b.text() for b in widget.findChildren(QPushButton)])


def test_profile_tabs_filled_no_bottom_void(app):
    from native_ui.screens.player_profile import PlayerProfileScreen
    game, _team, roster, _rival = _game()
    scr = PlayerProfileScreen(game, _mw())
    scr.set_player(roster[0])
    scr.resize(1920, 1080)
    scr.show()
    expect = {
        "Health": ("MEDICAL STATUS", "MEDICAL READ"),
        "Analytics": ("FORM & SEASON LINE", "ANALYTICS READ"),
        "Personality": ("STATE OF MIND", "PERSONALITY READ"),
        # Composites are hidden unless switched on in Settings.
        "Scout Report": ("SCOUT READ",),
        "Dynamics": ("DRESSING ROOM HIERARCHY", "ROOM READ"),
        "History": ("SEASON HISTORY", "CAREER READ"),
    }
    for idx, label in enumerate(scr._tab_labels):
        if label not in expect:
            continue
        scr._tabs.setCurrentIndex(idx)
        app.processEvents()
        inner = scr._scrolls[scr._tab_defs[idx]].widget()
        text = _all_text(inner)
        for needle in expect[label]:
            assert needle.lower() in text.lower(), (label, needle)
        # Bottom void: content's last row reaches near the inner
        # widget's bottom (read strip pinned), inner fills viewport.
        lay = inner.layout()
        last = lay.itemAt(lay.count() - 2).widget()  # before stretch
        assert inner.height() > 700, (label, inner.height())
        assert last.geometry().bottom() > inner.height() - 160, (
            label, last.geometry().bottom(), inner.height())
    scr.hide()


def test_profile_nonown_fog_safe(app):
    from native_ui.screens.player_profile import PlayerProfileScreen
    game, _team, _roster, rival = _game()
    scr = PlayerProfileScreen(game, _mw())
    scr.set_player(rival)
    scr.resize(1920, 1080)
    scr.show()
    texts = {}
    for idx, label in enumerate(scr._tab_labels):
        scr._tabs.setCurrentIndex(idx)
        app.processEvents()
        texts[label] = _all_text(
            scr._scrolls[scr._tab_defs[idx]].widget()).lower()
    # Exact internal state / readiness never shown for other clubs.
    assert "club-internal" in texts["Health"]
    assert "isn't scouted" in texts["Personality"]
    assert "own club only" in texts["Scout Report"]
    assert "internal" in texts["Dynamics"]
    scr.hide()


def test_compare_verdict_and_full_width(app):
    from native_ui.screens.compare import CompareScreen
    game, _team, roster, _rival = _game()
    scr = CompareScreen(game, _mw())
    scr.resize(1920, 1080)
    scr.show()
    scr.refresh()
    app.processEvents()
    assert "Suggested comparisons" in _all_text(scr)
    scr.set_players(roster[:2])
    app.processEvents()
    assert "VERDICT" in scr._verdict.text()
    assert "wins" in scr._verdict.text()
    widths = sum(scr._table.columnWidth(c)
                 for c in range(scr._table.columnCount()))
    assert widths > 1500, widths  # columns fill, no right void
    scr.hide()


def test_scout_synthesis_tiles_and_next_step(app):
    from native_ui.screens.scout_synthesis_tab import ScoutSynthesisTab
    game, _team, _roster, _rival = _game()
    tab = ScoutSynthesisTab(game, _mw())
    tab.resize(1920, 1080)
    tab.refresh()
    tab.show()
    app.processEvents()
    assert tab._tiles.count() == 5
    assert "Next:" in tab._how.text()
    assert "Showing" in tab._board_foot.text()
    tab.hide()


def test_tactics_sparse_tabs_filled(app):
    from native_ui.screens.tactics import TacticsScreen
    from PySide6.QtWidgets import QTableWidget
    from native_ui.widgets.system_board import SystemBoard
    game, _team, _roster, _rival = _game()
    scr = TacticsScreen(game, _mw())
    scr.resize(1920, 1080)
    scr.refresh()
    scr.show()
    seen = {}
    for idx, key in enumerate(scr._tab_keys):
        scr._tabs.setCurrentIndex(idx)
        app.processEvents()
        seen[key] = _all_text(scr._tab_widgets[key][1])
    assert "Install Identity" in seen["identity"]
    assert "Running now" in seen["identity"]
    assert "Roster Fit by Phase" in seen["analyst"]
    assert "staged changes" in seen["coach"].lower()
    assert "room context" in seen["practice"].lower()
    assert "Familiarity" in seen["why"]
    analyst = scr._tab_widgets["analyst"][1]
    assert analyst.findChildren(QTableWidget)
    assert scr._tab_widgets["identity"][1].findChildren(SystemBoard)
    scr.hide()


def test_morale_sparse_tabs_have_room_state(app):
    from native_ui.screens.morale import MoraleScreen
    game, _team, _roster, _rival = _game()
    scr = MoraleScreen(game, _mw())
    scr.resize(1920, 1080)
    scr.show()
    for idx in range(scr._tabs.count()):
        scr._tabs.setCurrentIndex(idx)
        app.processEvents()
    assert scr._groups_table.rowCount() == len(_roster)
    assert "heat" in _all_text(scr._rivalries_tab)
    assert "Who you could hire" in _all_text(scr._coach_tab)
    assert scr._talk_table.rowCount() == len(_roster)
    scr.hide()


def test_development_two_columns_summary(app):
    from native_ui.screens.development import DevelopmentScreen
    game, _team, _roster, _rival = _game()
    scr = DevelopmentScreen(game, _mw())
    scr.resize(1920, 1080)
    scr.refresh()
    scr.show()
    app.processEvents()
    assert "players" in scr._summary.text()
    assert scr._col_left.count() >= 4
    assert scr._col_right.count() >= 4
    scr.hide()
