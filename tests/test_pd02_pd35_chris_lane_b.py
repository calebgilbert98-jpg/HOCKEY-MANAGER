"""PD-02 + PD-35 Chris live fails (lane B).

PD-02: fantasy checkbox "untoggled switching setup tabs". Pure tab
switching already held in head (persisted option state); the silent
clobber was the Advanced-tab Realistic preset unchecking Fantasy on
another tab with no visible feedback, plus _collect_config trusting
the widget over the persisted state. Guarded: tab walk, refresh,
screen recreation, preset summary visibility, silent-clobber config.

PD-35: fantasy draft laggy/buggy. Measured before (1,280 pool,
offscreen): refresh ~1.6s, pick ~2.2s, typing a name ~9.5s -- every
refresh rebuilt all 8 tabs / 120 heavy people-rows, every keystroke
rebuilt Available, every new player re-read a portrait from disk.
Fix: Available row pool + diff-sync, lazy tab rendering, search
debounce, board-card cache, portrait face cache. Guarded below with
correctness checks and loose perf ceilings (catch a return to
seconds, never flake on a loaded box).
"""
import os
import sys
import time
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6")


def _app():
    from PySide6.QtWidgets import QApplication
    from native_ui.theme import theme_qss
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyleSheet(theme_qss())
    return app


def _game():
    league = NS(teams=[], season_year=2026)
    return NS(game_manager=NS(user_team=None, league=league),
              user_team=None, league=league)


def _mw():
    return NS(show_screen=lambda *a: None, show_player=lambda p: None)


# ---------------------------------------------------------------- PD-02
def test_pd02_fantasy_survives_tab_walk_refresh_recreate():
    app = _app()
    from native_ui.screens.setup import SetupScreen
    mw = _mw()
    s = SetupScreen(_game(), mw)
    s.show(); app.processEvents()
    s._opt_fantasy.setChecked(True)
    for i in range(s._tabs.count()):
        s._tabs.setCurrentIndex(i); app.processEvents()
        assert s._opt_fantasy.isChecked(), s._tabs.tabText(i)
    s.refresh(); app.processEvents()
    assert s._opt_fantasy.isChecked()
    s2 = SetupScreen(_game(), mw)  # navigation rebuild, same window
    s2.show(); app.processEvents()
    assert s2._opt_fantasy.isChecked()
    assert s2._collect_config()["fantasy_draft"] is True


def test_pd02_preset_clobber_is_visible_and_config_uses_state():
    app = _app()
    from native_ui.screens.setup import SetupScreen
    s = SetupScreen(_game(), _mw())
    s.show(); app.processEvents()
    s._opt_fantasy.setChecked(True)
    assert "Fantasy draft: ON" in s._options_summary.text()
    s._tabs.setCurrentIndex(3)  # Advanced
    app.processEvents()
    assert "Fantasy draft: ON" in s._options_summary.text()
    s._preset_pills._buttons["realistic"].setChecked(True)
    app.processEvents()
    # Preset may change it, but never silently: summary flips where
    # the preset was clicked.
    assert "Fantasy draft: OFF" in s._options_summary.text()
    # Silent widget clobber (blockSignals) must not beat persisted
    # state at Start.
    s._opt_fantasy.setChecked(True)
    s._opt_fantasy.blockSignals(True)
    s._opt_fantasy.setChecked(False)
    s._opt_fantasy.blockSignals(False)
    assert s._collect_config()["fantasy_draft"] is True


# ---------------------------------------------------------------- PD-35
_TEAMS = ["Toronto Maple Leafs", "Detroit Red Wings", "Boston Bruins",
          "New York Rangers"] * 8
_POS = ["C", "LW", "RW", "LD", "RD", "G"]


def _player(i):
    ovr = max(62, 97 - i // 18)
    return dict(id=str(i), name=f"Player {i}", position=_POS[i % 6],
                age=19 + i % 18, overall=ovr, ovr_text=str(ovr),
                potential_grade="B", salary=1_000_000 + i * 1000,
                former_team=_TEAMS[i % 32], archetype="Sniper",
                personality="Leader", ambition="Win the Cup",
                ambition_key="cup", nationality="CAN",
                contract="$5.0M x 4 yrs", contract_short="$5.0M",
                height="6'1\"", weight="195 lb", shoots="L",
                junior_league="")


_POOL = [_player(i) for i in range(1280)]


def _state(pick=200, mine=True):
    cells = [dict(round=i // 32 + 1, overall=i + 1, team=_TEAMS[i % 32],
                  player=(_POOL[i]["name"] if i < pick else ""),
                  position=_POS[i % 6], ovr=90, ovr_text="90",
                  is_current=(i == pick), is_user=(i % 32 == 0))
             for i in range(1280)]
    return dict(
        active=True, started=True, complete=False, pending=False,
        total_picks=1280, picks_made=pick, available_count=1280 - pick,
        current=dict(overall=pick + 1, round=pick // 32 + 1,
                     team=_TEAMS[0], is_user_pick=mine),
        needs=dict(counts=dict(F=4, D=2, G=1),
                   quotas=dict(F=14, D=7, G=2),
                   committed=40_000_000, cap=104_000_000),
        available=_POOL[pick:], my_picks=[], recent_picks=[],
        upcoming=[], draft_order=_TEAMS, assistant=_POOL[pick:pick + 5],
        queue=[], board_cells=cells, projected=None,
        roster_teams=_TEAMS,
        settings=dict(live_rounds=23, timer_seconds=0))


def _draft_screen(monkeypatch):
    app = _app()
    import native_ui.screens.fantasy_draft as fdmod
    cur = {"pick": 200, "mine": True}
    monkeypatch.setattr(fdmod, "get_fantasy_status",
                        lambda game: _state(cur["pick"], cur["mine"]))
    fd = fdmod.FantasyDraftScreen(_game(), _mw())
    fd.resize(1440, 900); fd.show(); app.processEvents()
    fd.refresh(); app.processEvents()  # warm pool/caches
    return app, fd, cur


def _avail_ids(fd):
    return [fd._avail_list.itemAt(i).widget()
            for i in range(fd._avail_list.count())]


def test_pd35_refresh_and_pick_are_not_seconds(monkeypatch):
    app, fd, cur = _draft_screen(monkeypatch)
    t0 = time.perf_counter(); fd.refresh(); app.processEvents()
    assert time.perf_counter() - t0 < 0.4
    cur["pick"] += 1
    t0 = time.perf_counter(); fd.refresh(); app.processEvents()
    assert time.perf_counter() - t0 < 0.4
    # Pool reuse: staying rows are the same widget objects.
    before = _avail_ids(fd)
    cur["pick"] += 1; fd.refresh(); app.processEvents()
    after = _avail_ids(fd)
    assert len(after) == 120
    assert before[1] is after[0]  # shifted up, not rebuilt


def test_pd35_filter_diff_sync_order_and_draft_btn(monkeypatch):
    app, fd, cur = _draft_screen(monkeypatch)
    fd._search.setText("Player 12")
    fd._on_filter_changed(); app.processEvents()
    rows = _avail_ids(fd)
    assert 0 < len(rows) < 120
    assert "match" in fd._avail_count.text()
    fd._search.setText("")
    fd._on_filter_changed(); app.processEvents()
    assert len(_avail_ids(fd)) == 120
    # Draft button visibility follows mine without row rebuild.
    row = _avail_ids(fd)[0]
    assert row._draft_btn.isVisible()
    cur["mine"] = False; fd.refresh(); app.processEvents()
    assert _avail_ids(fd)[0] is row
    assert not row._draft_btn.isVisible()


def test_pd35_lazy_tabs_render_current_state_on_switch(monkeypatch):
    app, fd, cur = _draft_screen(monkeypatch)
    cur["pick"] += 5; fd.refresh(); app.processEvents()
    assert "Assistant GM" in fd._dirty_tabs
    for i in range(fd._tabs.count()):
        if fd._tabs.tabText(i).startswith("Assistant"):
            fd._tabs.setCurrentIndex(i)
    app.processEvents()
    assert "Assistant GM" not in fd._dirty_tabs
    assert fd._assistant_list.count() > 0
    # Search is debounced, not per-keystroke.
    assert fd._search_timer.interval() >= 50
