"""The safety copy before Continue took 3.5 seconds and a quiet day 0.6, and
the window stood still while it was written."""
import inspect
import os
import sys
from datetime import date, timedelta
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from native_ui.dialogs import sim_progress as sp  # noqa: E402


@pytest.fixture
def career(monkeypatch):
    written = []
    monkeypatch.setattr(sp, "create_fallback_save",
                        lambda g, why: (written.append(why), "x.hm")[1])
    man = NS(id=1, contract=NS(salary=1), captaincy="")
    gm = NS(league=NS(), current_date=date(2026, 11, 1), user_team=NS(
        roster=[man], ahl_roster=[], prospects=[], staff=[],
        tactics={"pk": "split"}))
    return gm, written


def play(gm, days):
    for _ in range(days):
        sp.create_daily_fallback_save(gm)
        gm.current_date += timedelta(days=1)


def test_one_copy_serves_three_quiet_days(career):
    gm, written = career
    play(gm, 6)
    assert len(written) == 2
    assert gm.state_busy is False


@pytest.mark.parametrize("change", [
    lambda c: c.roster.clear(),
    lambda c: setattr(c.roster[0], "captaincy", "C"),
    lambda c: setattr(c.roster[0].contract, "salary", 2),
    lambda c: c.tactics.update(pk="diamond"),
])
def test_your_own_move_is_always_copied_first(career, change):
    gm, written = career
    play(gm, 1)
    change(gm.user_team)
    play(gm, 1)
    assert len(written) == 2


def test_another_career_or_an_earlier_day_gets_its_own(career):
    gm, written = career
    play(gm, 1)
    gm.league = NS()
    play(gm, 1)
    gm.current_date -= timedelta(days=30)
    play(gm, 1)
    assert len(written) == 3


def test_a_failed_copy_is_tried_again(career, monkeypatch):
    gm, written = career
    monkeypatch.setattr(sp, "create_fallback_save",
                        lambda g, why: written.append(why))
    play(gm, 2)
    assert len(written) == 2


def test_continue_writes_it_off_the_ui_thread():
    from native_ui.main_window import MainWindow
    body = inspect.getsource(MainWindow.on_continue)
    worker = body[body.index("def _do_sim"):body.index("def _on_done")]
    assert "create_daily_fallback_save(self.game)" in worker
