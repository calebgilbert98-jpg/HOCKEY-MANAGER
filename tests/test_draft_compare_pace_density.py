"""Draft board density + compare void fill + exact 5s AI pace.

Film findings guarded here:
- Fantasy board cards cramped/overlapping at the top (4x52px cards
  + header squeezed into a fixed 228px wrap), available rows dense.
- Compare lower half void with 2-3 players (scorecard sat under a
  91-row table; page min-height forced scroll into empty space).
- AI pace drifted: a fresh 5s QTimer started at the END of
  refresh(), so pick spacing was 5s + advance + render time.
  Deadline-grid scheduling must hold exactly 5.0s between picks
  including refresh, and Pause must freeze the exact remainder.
"""
import os
import sys
import time
from enum import Enum
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _app():
    from PySide6.QtWidgets import QApplication
    from native_ui.theme import theme_qss
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyleSheet(theme_qss())
    return app


def _mw():
    return NS(show_screen=lambda *a: None, show_player=lambda p: None)


def _empty_game():
    league = NS(teams=[], season_year=2026)
    return NS(game_manager=NS(user_team=None, league=league),
              user_team=None, league=league)


# ---------------------------------------------------------------- pace
def test_pace_scheduler_exact_grid_and_pause():
    from native_ui.screens.fantasy_draft import _PaceScheduler
    s = _PaceScheduler()
    # Arm at t=100 for 5.0s; refresh re-arms must not move it.
    assert s.arm(100.0, 5) == 5.0
    assert s.arm(102.0, 5) == 3.0
    assert s.deadline == 105.0
    # Pick fires at 105; grid rolls BEFORE 1.2s of pick+refresh
    # work, so the wait armed at 106.2 is 3.8, not a fresh 5.0.
    s.advance_grid()
    assert s.deadline == 110.0
    assert abs(s.arm(106.2, 5) - 3.8) < 1e-9
    # Work overrunning the deadline clamps to 0, grid stays put.
    s.advance_grid()
    assert s.deadline == 115.0
    assert s.arm(116.0, 5) == 0.0
    s.advance_grid()
    assert s.deadline == 120.0
    # Pause freezes the exact remainder; resume spends only that.
    assert abs(s.pause(118.25) - 1.75) < 1e-9
    assert s.deadline is None
    assert abs(s.arm(200.0, 5) - 1.75) < 1e-9
    assert s.deadline == 201.75
    # Pace change while paused discards the stale remainder.
    assert abs(s.pause(201.0) - 0.75) < 1e-9
    assert s.arm(300.0, 2) == 2.0
    assert s.deadline == 302.0
    # Pace change restarts at the new interval; manual clears.
    assert s.arm(301.0, 5) == 5.0
    assert s.deadline == 306.0
    assert s.arm(301.5, 0) is None
    assert s.deadline is None and s.remaining is None


def _fantasy_state(pick):
    teams = ["Toronto Maple Leafs", "Detroit Red Wings"] * 16
    cells = [dict(round=1, overall=i + 1, team=teams[i], player="",
                  position="C", ovr=90, is_current=(i == 5 + pick),
                  is_user=False) for i in range(32)]
    return dict(
        active=True, started=True, complete=False, pending=False,
        total_picks=1280, picks_made=5 + pick, available_count=100,
        current=dict(overall=6 + pick, round=1,
                     team="Detroit Red Wings",
                     is_user_pick=(pick >= 4)),
        needs=dict(counts=dict(F=1, D=0, G=0),
                   quotas=dict(F=14, D=7, G=2),
                   committed=0, cap=95_000_000),
        available=[], my_picks=[], recent_picks=[], upcoming=[],
        draft_order=[], assistant=[], queue=[], board_cells=cells,
        projected=None, roster_teams=[],
        settings=dict(live_rounds=23, timer_seconds=0))


def test_fantasy_pace_exact_despite_refresh_time():
    """Exact 5.0s grid including refresh render, on a fake clock.

    Each refresh renders for a simulated 1.2s (fake clock advances
    inside _render_available). Old code restarted a fresh 5s timer
    at the end of refresh, spacing picks 6.2s apart; the deadline
    grid must arm the timer for exactly 5.0-1.2=3.8s after every
    pick. Fake-clock equalities cannot flake under load -- the
    previous wall-clock version (0.30s pace vs real refresh that
    itself exceeds 0.30s on a loaded box) spaced picks by the
    render duration and failed intermittently.
    """
    app = _app()
    import native_ui.screens.fantasy_draft as fdmod
    from native_ui.screens.fantasy_draft import FantasyDraftScreen
    state = {"pick": 0}
    orig_status, orig_advance = (fdmod.get_fantasy_status,
                                 fdmod.advance_fantasy_draft)
    fdmod.get_fantasy_status = lambda g: _fantasy_state(state["pick"])
    fdmod.advance_fantasy_draft = (
        lambda game, step=True, **kw: state.__setitem__(
            "pick", state["pick"] + 1) or "")
    try:
        fd = FantasyDraftScreen(_empty_game(), _mw())
        fd.resize(1600, 1000)
        fd.show()
        fake = [1000.0]
        fd._pace_clock = lambda: fake[0]
        fd._render_available = (
            lambda st, mine: fake.__setitem__(0, fake[0] + 1.2))
        fd._pace.addItem("Pace: 5s/pick", 5.0)
        fd._pace.setCurrentIndex(fd._pace.count() - 1)
        # Armed at the end of the first refresh (t=1001.2 after
        # render): deadline exactly one interval out, timer 5.0s.
        assert fd._pace_sched.deadline == 1006.2
        assert fd._pace_timer.interval() == 5000
        fd._pace_timer.stop()  # manual ticks drive the logic
        # Pick 1 at the deadline; render runs to 1007.4, next
        # deadline stays on the grid at 1011.2, wait exactly 3.8s.
        fake[0] = 1006.2
        fd._pace_tick()
        assert state["pick"] == 1
        assert fd._pace_sched.deadline == 1011.2
        assert fd._pace_timer.interval() == 3800
        fd._pace_timer.stop()
        # Never fires early.
        fake[0] = 1011.19
        fd._pace_tick()
        assert state["pick"] == 1
        assert fd._pace_timer.interval() == 10
        fd._pace_timer.stop()
        # Pick 2 exactly 5.0s after pick 1, render included.
        fake[0] = 1011.2
        fd._pace_tick()
        assert state["pick"] == 2
        assert fd._pace_sched.deadline == 1016.2
        assert fd._pace_timer.interval() == 3800
        fd._pace_timer.stop()
        # Stops on the user's pick: grid cleared, timer inactive.
        state["pick"] = 4
        fd.refresh()
        assert not fd._pace_timer.isActive()
        assert fd._pace_sched.deadline is None
        fd.hide()
    finally:
        fdmod.get_fantasy_status = orig_status
        fdmod.advance_fantasy_draft = orig_advance


def test_fantasy_pause_freezes_exact_remainder():
    """Pause freezes deadline-now exactly; resume spends only that
    remainder, with the resume refresh render counted inside it.

    Driven on the screen's injectable _pace_clock with a fake
    clock, so every assertion is an exact equality (deadline,
    remainder, armed timer interval) that machine load cannot
    move -- the old wall-clock version flaked whenever refresh
    render or event-loop starvation ate its tolerances, and it
    masked the real bug: resume consumed the remainder only at
    the END of refresh, landing the pick remainder+render late.
    Real-timer integration is covered by
    test_fantasy_pace_exact_despite_refresh_time above.
    """
    app = _app()
    import native_ui.screens.fantasy_draft as fdmod
    from native_ui.screens.fantasy_draft import FantasyDraftScreen
    state = {"pick": 0}
    orig_status, orig_advance = (fdmod.get_fantasy_status,
                                 fdmod.advance_fantasy_draft)
    fdmod.get_fantasy_status = lambda g: _fantasy_state(state["pick"])
    fdmod.advance_fantasy_draft = (
        lambda game, step=True, **kw: state.__setitem__(
            "pick", state["pick"] + 1) or "")
    try:
        fd = FantasyDraftScreen(_empty_game(), _mw())
        fd.resize(1600, 1000)
        fd.show()
        fake = [1000.0]
        fd._pace_clock = lambda: fake[0]
        # PD-06 pace: exactly 5.0s. Arm at t=1000 -> deadline 1005.
        fd._pace.addItem("Pace: 5s/pick", 5.0)
        fd._pace.setCurrentIndex(fd._pace.count() - 1)
        assert fd._pace_sched.deadline == 1005.0
        assert fd._pace_timer.interval() == 5000
        # Pause at t=1001.75 freezes exactly 3.25s, timer stopped.
        fake[0] = 1001.75
        fd._btn_pause.setChecked(True)
        assert fd._pace_sched.remaining == 3.25
        assert fd._pace_sched.deadline is None
        assert not fd._pace_timer.isActive()
        # Held far past the original deadline: no pick lands.
        fake[0] = 2000.0
        app.processEvents()
        assert state["pick"] == 0
        # Resume at t=2000 with 1.2s of render inside refresh:
        # deadline anchors at the resume instant (2003.25) and the
        # timer is armed for 3.25-1.2=2.05s -- render counts
        # inside the remainder, never on top of it.
        fd._render_available = (
            lambda st, mine: fake.__setitem__(0, fake[0] + 1.2))
        fd._btn_pause.setChecked(False)
        assert fd._pace_sched.deadline == 2003.25
        assert fd._pace_sched.remaining is None
        assert fd._pace_timer.interval() == 2050
        fd._pace_timer.stop()  # manual ticks below drive the logic
        # Never fires early: at 2003.24 it re-arms for 10ms.
        fake[0] = 2003.24
        fd._pace_tick()
        assert state["pick"] == 0
        assert fd._pace_timer.interval() == 10
        fd._pace_timer.stop()
        # At the exact deadline the pick lands and the 5s grid
        # rolls to 2008.25 (refresh render inside it again).
        fake[0] = 2003.25
        fd._pace_tick()
        assert state["pick"] == 1
        assert fd._pace_sched.deadline == 2008.25
        fd._btn_pause.setChecked(True)
        fd.hide()
    finally:
        fdmod.get_fantasy_status = orig_status
        fdmod.advance_fantasy_draft = orig_advance


# ------------------------------------------------------- board density
def test_fantasy_board_cards_fit_and_elide_at_1600x1000():
    app = _app()
    from PySide6.QtWidgets import QLabel
    from native_ui.screens.fantasy_draft import (
        FantasyDraftScreen, BOARD_CARD_H, BOARD_WRAP_H, AVAIL_ROW_H)
    fd = FantasyDraftScreen(_empty_game(), _mw())
    fd.resize(1600, 1000)
    fd.show()
    fd._split.setVisible(True)
    fd._board_wrap.setVisible(True)
    app.processEvents()
    teams = ["Toronto Maple Leafs", "Columbus Blue Jackets",
             "Vegas Golden Knights", "Detroit Red Wings"] * 8
    cells = [dict(round=1, overall=i + 1, team=teams[i],
                  player=(f"Alexander Extremelylongsurname-{i}"
                          if i % 3 else ""),
                  position="LW", ovr=91, is_current=(i == 5),
                  is_user=(i == 2)) for i in range(32)]
    fd._render_board(dict(board_cells=cells, current=dict(round=1),
                          picks_made=20))
    app.processEvents()
    assert fd._board_wrap.height() == BOARD_WRAP_H >= 300
    cards = [fd._board_grid.itemAt(i).widget()
             for i in range(fd._board_grid.count())]
    assert len(cards) == 32
    assert all(c.height() == BOARD_CARD_H >= 58 for c in cards)
    # Every card inside the scroll viewport, none overlapping.
    viewport_h = fd._board_scroll.viewport().height()
    assert cards[-1].geometry().bottom() <= viewport_h
    for i in range(len(cards)):
        for j in range(i + 1, len(cards)):
            assert not cards[i].geometry().intersects(
                cards[j].geometry()), (i, j)
    # Long names elide (middle) instead of clipping/overlapping.
    texts = [lab.text() for c in cards
             for lab in c.findChildren(QLabel)]
    assert any("…" in t for t in texts), texts[:8]
    # Available rows: taller + spaced.
    row = fd._people_row(dict(
        id=1, name="Test Player", position="C", age=25, overall=90,
        potential_grade="A", former_team="Toronto Maple Leafs",
        archetype="Sniper", contract="$9M"))
    assert row.minimumHeight() >= AVAIL_ROW_H >= 66
    assert fd._avail_list.spacing() >= 5
    assert fd._player_row("A", "sub", 90).height() >= 40
    fd.hide()


def test_entry_draft_board_rows_roomy_and_eliding():
    app = _app()
    from native_ui.screens.draft import (
        DraftScreen, ProspectRow, BOARD_ROW_H, AVAIL_ROW_H)
    ds = DraftScreen(_empty_game(), _mw())
    ds.resize(1600, 1000)
    ds.show()
    app.processEvents()
    board = [dict(round=1, overall=i + 1,
                  owner="Extremely Long Team Name Hockey Club " + str(i),
                  is_user_pick=(i == 2), is_current=(i == 5),
                  made=(i < 5),
                  prospect=dict(name=f"Prospect Extremelylongname {i}",
                                position="C", age=18, overall=72,
                                id=i)) for i in range(32)]
    ds._refresh_board(dict(active=True, board=board))
    app.processEvents()
    lay = ds._tab_inner(ds._board_tab).layout()
    rows = [lay.itemAt(i).widget() for i in range(lay.count())]
    assert len(rows) == 33  # round header + 32 picks
    assert lay.spacing() >= 5
    assert all(r.minimumHeight() >= BOARD_ROW_H >= 46
               for r in rows[1:])
    assert all(r.height() >= 46 for r in rows[1:6])
    pr = ProspectRow(dict(id=1, name="Test Prospect", position="C",
                          age=18, overall=75, potential="A",
                          junior_league="OHL"))
    assert pr._frame.minimumHeight() >= AVAIL_ROW_H >= 66
    assert ds._avail_list.spacing() >= 3
    ds.hide()


# ------------------------------------------------------------- compare
class _Pos(Enum):
    CENTER = "C"
    LEFT_WING = "LW"
    GOALIE = "G"


def _compare_player(i, name, pos, ovr, sal):
    import native_ui.screens.compare as cm
    p = NS(id=i, full_name=name, first_name=name.split()[0],
           last_name=name.split()[1], primary_position=pos,
           secondary_positions=[], age=24 + i, overall=ovr / 100,
           overall_rating=lambda o=ovr: o,
           team_name="Toronto Maple Leafs", height="6'1\"",
           weight=195, handedness="Left",
           recent_game_grades=[70, 80], draft_year=2021,
           draft_position="Round 1", nationality="Canada",
           stats=NS(games_played=30, goals=10 + i, assists=12,
                    plus_minus=3, penalties_in_minutes=10, hits=20,
                    blocked_shots=5, shots=80, wins=0,
                    save_percentage=0, goals_against_avg=0,
                    shutouts=0, shots_against=0),
           contract=NS(salary=sal, cap_hit=sal, years_remaining=3,
                       no_trade_clause=True, no_movement_clause=False,
                       two_way=False, entry_level=False,
                       signing_bonus=0),
           last_season={"gp": 72, "g": 20, "a": 30})
    fields = set()
    for lst in (cm._SKATER_TECHNICAL, cm._SKATER_MENTAL,
                cm._SKATER_PHYSICAL, cm._GOALIE_TECHNICAL,
                cm._GOALIE_MENTAL, cm._GOALIE_PHYSICAL):
        fields.update(f for _label, f in lst)
    for j, f in enumerate(sorted(fields)):
        setattr(p, f, 55 + ((i * 13 + j * 7) % 40))
    return p


def test_compare_no_void_at_1600x1000_two_and_three_players():
    app = _app()
    from PySide6.QtWidgets import QFrame, QLabel, QScrollArea
    from native_ui.screens.compare import CompareScreen, _DiffBars
    roster = [_compare_player(1, "Alpha Centre", _Pos.CENTER, 92,
                              6_500_000),
              _compare_player(2, "Beta Wing", _Pos.LEFT_WING, 90,
                              8_000_000),
              _compare_player(3, "Gamma Wing", _Pos.LEFT_WING, 88,
                              4_000_000)]
    team = NS(team_name="Toronto Maple Leafs", roster=roster,
              ahl_roster=[], prospects=[])
    league = NS(teams=[team], season_year=2026)
    game = NS(game_manager=NS(user_team=team, league=league),
              user_team=team, league=league)
    for n in (2, 3):
        scr = CompareScreen(game, _mw())
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(scr)
        scroll.resize(1600, 1000)
        scroll.show()
        scr.set_players(roster[:n])
        app.processEvents()
        # Whole screen fits the viewport: no page scroll, no void.
        assert (scr.width(), scr.height()) == (1600, 1000), (
            n, scr.width(), scr.height())
        assert scroll.verticalScrollBar().maximum() == 0
        assert scroll.horizontalScrollBar().maximum() == 0
        # Verdict, then diff/contract/scorecard, then table to the
        # bottom edge.
        assert "VERDICT" in scr._verdict.text()
        assert scr._scorecard.geometry().top() > \
            scr._verdict.geometry().bottom()
        assert scr._table.geometry().top() > \
            scr._scorecard.geometry().bottom()
        assert scr._table.geometry().bottom() >= 980
        assert scr._scorecard.height() >= 230
        texts = " ".join(lab.text() for lab in
                         scr._scorecard.findChildren(QLabel))
        for needle in ("BIGGEST ATTRIBUTE GAPS",
                       "CONTRACT COMPARISON", "CATEGORY SCORECARD",
                       *(p.full_name for p in roster[:n])):
            assert needle in texts, (n, needle)
        assert scr._scorecard.findChildren(_DiffBars)
        scroll.hide()
