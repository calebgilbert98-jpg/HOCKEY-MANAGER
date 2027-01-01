"""Fantasy empty-tab voids + manager sparse lower panels (lane C).

Empty tabs must be useful states (live quotas/scarcity/top-of-pool/
next slots + tab-jump buttons), never a lone centred label over a
void. Manager lower panels (opposition/training/squad) and the
preseason analytics/press/goals tiles must carry real content.
Real status data only -- no fake order, no fake picks.
"""
import os
import sys
from datetime import date
from enum import Enum
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication(sys.argv)


class Pos(Enum):
    CENTER = "C"; LEFT_WING = "LW"; RIGHT_WING = "RW"
    LEFT_DEFENSE = "LD"; RIGHT_DEFENSE = "RD"; GOALIE = "G"


POS = [Pos.LEFT_WING, Pos.CENTER, Pos.RIGHT_WING,
       Pos.LEFT_DEFENSE, Pos.RIGHT_DEFENSE]


def _player(i, ovr=None, pos=None):
    ovr = ovr or max(62, 93 - i)
    return NS(
        id=f"p{i}", full_name=f"Player {i}",
        first_name="Player", last_name=str(i),
        primary_position=pos or POS[i % 5], age=22 + i % 14,
        overall_rating=lambda o=ovr: o, overall=ovr / 100,
        potential_grade="B", leadership=70, morale=72, happiness=71,
        jersey_number=(i % 40) + 1, captaincy="C" if i == 0 else "",
        is_injured=False, ir_status="None", recent_game_grades=[],
        playing_time_concern=55 if i == 3 else 0,
        squad_status="Rotation",
        shooting=14, defense=13, physicality=12, skating=15,
        goaltending=16,
        stats=NS(games_played=0, goals=0, assists=0, wins=0,
                 save_percentage=0.0, goals_against_avg=0.0,
                 shutouts=0, shots_against=0, plus_minus=0,
                 penalties_in_minutes=0, hits=0, blocked_shots=0,
                 shots=0),
        last_season={"gp": 70, "g": 20, "a": 30},
        prior_season_stats=None, season_history=[], season_goal=None,
        contract=NS(salary=3_000_000, cap_hit=3_000_000,
                    years_remaining=3, no_movement_clause=False,
                    no_trade_clause=False, two_way=False),
        team_name="Toronto Maple Leafs", salary=3_000_000)


def _game():
    roster = [_player(i) for i in range(21)]
    roster.append(_player(30, 88, pos=Pos.GOALIE))
    roster.append(_player(31, 82, pos=Pos.GOALIE))
    team = NS(team_name="Toronto Maple Leafs", roster=roster,
              ahl_roster=[], prospects=[], division="Atlantic",
              conference="Eastern", wins=0, losses=0, ot_losses=0,
              lineup={}, draft_picks={}, is_user_team=True,
              salary_cap=104_000_000, league_name="")
    teams = [team]
    for t, nm in enumerate(("Boston Bruins", "Montreal Canadiens")):
        teams.append(NS(
            team_name=nm, league_name="",
            roster=[_player(300 + t * 30 + i, 90 - i)
                    for i in range(20)],
            ahl_roster=[], prospects=[], division="Atlantic",
            conference="Eastern", wins=0, losses=0, ot_losses=0,
            lineup={}, draft_picks={}, salary_cap=104_000_000))
    league = NS(teams=teams, free_agents=[], draft_prospects=[],
                entry_draft_session=None, draft_recap_history={},
                schedule=[], season_year=2026, standings={})
    gm = NS(user_team=team, league=league,
            current_date=date(2026, 9, 15), free_agents=[],
            game_results=[], pending_fantasy_draft=True,
            fantasy_prequeue_ids=[])
    gm.game_manager = gm
    return gm


def _mw(game):
    main = NS(game=game, _navigating=False)
    main.show_screen = lambda s: None
    main.show_player = lambda p: None
    return main


def _texts(widget):
    from PySide6.QtWidgets import QLabel, QPushButton
    out = [w.text() for w in widget.findChildren(QLabel)]
    out += [w.text() for w in widget.findChildren(QPushButton)]
    return " | ".join(out)


def test_fantasy_pending_empty_tabs_are_useful_states(app):
    from native_ui.screens.fantasy_draft import FantasyDraftScreen
    game = _game()
    scr = FantasyDraftScreen(game, _mw(game))
    scr.resize(1600, 950); scr.show(); scr.refresh()
    text = _texts(scr).upper()
    # Every tab says something before the draft starts.
    from PySide6.QtWidgets import QLabel, QListWidget, QTableWidget
    for i in range(scr._tabs.count()):
        scr._tabs.setCurrentIndex(i)  # tabs draw when opened
        app.processEvents()
        page = scr._tabs.widget(i)
        words = " ".join(w.text() for w in page.findChildren(QLabel))
        rows = sum(w.count() for w in page.findChildren(QListWidget)) + \
            sum(w.rowCount() for w in page.findChildren(QTableWidget))
        assert len(words.strip()) > 20 or rows, scr._tabs.tabText(i)
    assert "TORONTO MAPLE LEAFS" in text  # clubs in the draw
    scr._goto_tab("Queue")
    assert scr._tabs.tabText(scr._tabs.currentIndex()) == "Queue"


def test_fantasy_sparse_and_no_match_states(app):
    from native_ui.screens.fantasy_draft import (
        FantasyDraftScreen, pending_status)
    game = _game()
    scr = FantasyDraftScreen(game, _mw(game))
    scr.resize(1600, 950); scr.show(); scr.refresh()
    st = pending_status(game)
    # Quotas from the manager formula (23/13/4, sum = 40 rounds);
    # the pending preview used to hardcode 26/14/4 = 44.
    from fantasy_draft import quotas_for_rounds
    assert st["clubs"] and st["needs"]["quotas"] == quotas_for_rounds(40)
    assert st["total_picks"] == 40 * len(st["clubs"])
    scr._search.setText("zzzz-no-such-player")
    scr._render_available(st, False)
    text = _texts(scr).upper()
    assert "NO PLAYERS MATCH THOSE FILTERS" in text
    assert "CLEAR FILTERS" in text
    scr._clear_filters()
    top = st["available"][0]
    scr._known[str(top["id"])] = top
    scr._compare_ids = [str(top["id"])]
    scr._render_compare(st)
    assert "IS STAGED — ADD ONE MORE" in _texts(scr).upper()


def test_manager_sparse_panels_carry_content(app):
    from native_ui.screens.manager import ManagerScreen
    game = _game()
    scr = ManagerScreen(game, _mw(game))
    scr.resize(1600, 950); scr.show(); scr.refresh()
    text = _texts(scr).upper()
    for needle in ("EXPECTATION LADDER",
                   "NO GAMES ON THE ANALYST'S DESK YET",
                   "ROSTER FACETS",
                   "WHAT A PRESSER MOVES",
                   "NO UPCOMING GAME",
                   "TALK TO THESE FIRST",
                   "ICE-TIME CONCERNS"):
        assert needle in text, needle
