"""Sim-to-date: Caleb's two modes.

  1. prompt    -- sim pauses on a decision, prompts, resumes.
  2. assistant -- Assistant GM takes over, no prompts/pauses, every
                  call recorded for the summary; a blocker with no
                  safe automatic resolution still stops honestly.

Run: QT_QPA_PLATFORM=offscreen python3 tests/test_sim_to_date.py
Also pytest-collectable.
"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["PUCK_DYNASTY_NO_MODAL"] = "1"  # synchronous controller flow

import sys
import threading
from datetime import date, timedelta
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import PySide6 as _pyside6  # noqa: E402

if "qtstub" in (_pyside6.__file__ or ""):
    import pytest

    pytest.skip("real PySide6 required; run directly",
                allow_module_level=True)

from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

app = QApplication.instance() or QApplication([])

from native_ui.sim_to_date import (  # noqa: E402
    MODE_ASSISTANT, MODE_PROMPT, SimToDateDialog, run_sim_to_date,
    run_sim_to_date_flow, resume_sim_to_date, summary_lines,
)

START = date(2026, 10, 11)


class FakeGame:
    """Blockers appear on scheduled dates until cleared."""

    def __init__(self, blockers_by_date=None):
        self.current_date = START
        self.league = object()
        self._ui_notify = lambda kind, *a, **k: None
        self.sim_days = 0
        self._pending = dict(blockers_by_date or {})
        self.user_team = SimpleNamespace(
            inbox=SimpleNamespace(messages=[]))
        self.applied = []

    def get_continue_state(self):
        out = []
        for d, blockers in list(self._pending.items()):
            if self.current_date >= d:
                out.extend(blockers)
        return ("Continue", out)

    def clear(self, blocker_id):
        for d in list(self._pending):
            self._pending[d] = [b for b in self._pending[d]
                                if b.get("id") != blocker_id]
            if not self._pending[d]:
                del self._pending[d]

    def simulate_day(self):
        self.sim_days += 1
        self.current_date += timedelta(days=1)

    # real apply_* routes the Assistant GM must use
    def apply_rfa_qualifying_decision(self, msg, player_id, qualify):
        self.applied.append(("rfa", player_id, qualify))
        data = msg.action_data
        decided = data.setdefault("decided", {})
        decided[str(player_id)] = qualify
        if len(decided) >= len(data.get("cards") or []):
            msg.action_done = True
        return True

    def apply_staff_renewal_decision(self, msg, staff_id, years):
        self.applied.append(("staff", staff_id, years))
        data = msg.action_data
        decided = data.setdefault("decided", {})
        decided[str(staff_id)] = years
        if len(decided) >= len(data.get("offers") or []):
            msg.action_done = True
        return True


def captains_blocker(game):
    def _auto():
        game.clear("captaincy_choice")
    return {"id": "captaincy_choice", "title": "Name your captains",
            "detail": "Pick a captain.",
            "auto_action": ("Auto-pick Captains", _auto)}


# ---------------------------------------------------------------- core
def test_prompt_mode_pauses_on_decision_and_does_not_sim_past():
    game = FakeGame({START + timedelta(days=3): []})
    game._pending[START + timedelta(days=3)] = [captains_blocker(game)]
    decisions = []
    r = run_sim_to_date(game, START + timedelta(days=10),
                        mode=MODE_PROMPT, decisions=decisions)
    assert not r.reached
    assert r.paused_blockers and \
        r.paused_blockers[0]["id"] == "captaincy_choice"
    assert game.current_date == START + timedelta(days=3)
    assert r.days_done == 3
    assert decisions == []  # nobody decided anything for him


def test_assistant_mode_auto_action_no_pause_decision_recorded():
    game = FakeGame()
    game._pending[START + timedelta(days=3)] = [captains_blocker(game)]
    decisions = []
    r = run_sim_to_date(game, START + timedelta(days=10),
                        mode=MODE_ASSISTANT, decisions=decisions)
    assert r.reached and game.current_date == START + timedelta(days=10)
    assert len(decisions) == 1
    assert "Auto-pick Captains" in decisions[0]["action"] or \
        "Letters" in decisions[0]["action"]
    assert decisions[0]["by"] == "Assistant GM"
    assert decisions[0]["date"] == START + timedelta(days=3)
    head, lines = summary_lines(r, decisions)
    assert "Reached" in head and "Auto-pick Captains" in lines[0]


def test_assistant_inbox_defaults_use_real_routes():
    game = FakeGame()
    trade = SimpleNamespace(
        id="m1", subject="Trade offer from Boston",
        action_type="trade_offer", action_data={}, action_done=False)
    rfa = SimpleNamespace(
        id="m2", subject="Qualifying offers", action_type="rfa_qualifying",
        action_data={"cards": [{"player_id": 7, "name": "Kid Winger",
                                "qo_amount": 900000}]},
        action_done=False)
    staff = SimpleNamespace(
        id="m3", subject="Staff renewals", action_type="staff_renewal",
        action_data={"offers": [{"staff_id": 3, "name": "Coach A",
                                 "role": "head coach"}]},
        action_done=False)
    game.user_team.inbox.messages = [trade, rfa, staff]

    def inbox_blocker(msg):
        return {"id": f"inbox_decision_{msg.id}",
                "title": f"Inbox decision due: {msg.subject}",
                "action_id": "inbox", "message_id": msg.id}

    def blockers():
        return [inbox_blocker(m) for m in (trade, rfa, staff)
                if not m.action_done]

    orig = game.get_continue_state
    game.get_continue_state = lambda: (
        "Continue", blockers() if game.current_date >=
        START + timedelta(days=2) else [])
    decisions = []
    r = run_sim_to_date(game, START + timedelta(days=6),
                        mode=MODE_ASSISTANT, decisions=decisions)
    assert r.reached, summary_lines(r, decisions)
    assert trade.action_done and rfa.action_done and staff.action_done
    assert ("rfa", 7, True) in game.applied       # kept his rights
    assert ("staff", 3, 2) in game.applied        # delegate: 2-yr renewal
    actions = " | ".join(d["action"] for d in decisions)
    assert "Declined" in actions
    assert "Qualified" in actions
    assert "Re-signed Coach A" in actions


def test_assistant_unresolvable_blocker_stops_honestly():
    game = FakeGame()
    game._pending[START + timedelta(days=2)] = [{
        "id": "season_integrity", "title": "Season slate incomplete",
        "detail": "Report it."}]
    decisions = []
    r = run_sim_to_date(game, START + timedelta(days=9),
                        mode=MODE_ASSISTANT, decisions=decisions)
    assert not r.reached and r.unresolvable
    assert game.current_date == START + timedelta(days=2)
    head, _ = summary_lines(r, decisions)
    assert "could not safely clear" in head
    assert "Season slate incomplete" in head


def test_assistant_auto_action_false_is_not_progress():
    game = FakeGame()
    game._pending[START + timedelta(days=1)] = [{
        "id": "salary_cap", "title": "Over the cap",
        "auto_action": ("Auto-shed salary", lambda: False)}]
    decisions = []
    r = run_sim_to_date(game, START + timedelta(days=5),
                        mode=MODE_ASSISTANT, decisions=decisions)
    assert not r.reached and r.unresolvable
    assert decisions == []  # a failed fix is not a decision made


def test_cancel_stops_at_current_date():
    game = FakeGame()
    cancel = threading.Event()
    seen = []

    def progress(frac, text):
        seen.append((frac, text))
        if len(seen) >= 3:
            cancel.set()

    r = run_sim_to_date(game, START + timedelta(days=30),
                        mode=MODE_ASSISTANT, cancel_event=cancel,
                        progress=progress)
    assert r.cancelled and not r.reached
    assert r.days_done == 3
    assert seen and 0 < seen[-1][0] < 1


def test_target_not_in_future_is_noop():
    game = FakeGame()
    r = run_sim_to_date(game, START, mode=MODE_PROMPT)
    assert r.reached and game.sim_days == 0


# ------------------------------------------------------------ controller
class FakeMainWindow:
    def __init__(self, game, decide=True):
        self.game = game
        self.hub = None
        self._screens = {}
        self._decide = decide
        self.prompts = []

    def show_blockers(self, blockers):
        self.prompts.append([b["id"] for b in blockers])
        if self._decide:
            for b in blockers:
                self.game.clear(b["id"])


def test_controller_prompt_pauses_prompts_and_auto_resumes():
    game = FakeGame()
    game._pending[START + timedelta(days=3)] = [captains_blocker(game)]
    game._pending[START + timedelta(days=7)] = [{
        "id": "roster_limit_23", "title": "Roster over 23",
        "auto_action": ("Auto-demote", lambda: game.clear(
            "roster_limit_23"))}]
    mw = FakeMainWindow(game, decide=True)
    parent = QWidget()
    finished = []
    ok = run_sim_to_date_flow(
        parent, game, mw, START + timedelta(days=10), MODE_PROMPT,
        on_finished=finished.append)
    assert ok
    assert game.current_date == START + timedelta(days=10)
    assert mw.prompts == [["captaincy_choice"], ["roster_limit_23"]]
    assert not mw._sim_to_date_running
    assert mw._sim_to_date_pending is None
    assert finished and finished[0].reached
    bys = [d["by"] for d in finished[0].decisions]
    assert bys == ["You", "You"]


def test_controller_undecided_prompt_parks_pending_then_resume():
    game = FakeGame()
    game._pending[START + timedelta(days=2)] = [captains_blocker(game)]
    mw = FakeMainWindow(game, decide=False)
    parent = QWidget()
    finished = []
    run_sim_to_date_flow(parent, game, mw, START + timedelta(days=8),
                         MODE_PROMPT, on_finished=finished.append)
    assert game.current_date == START + timedelta(days=2)
    assert mw._sim_to_date_pending is not None
    assert finished and finished[0].paused_blockers
    # He goes and decides it himself, then hits Resume.
    game.clear("captaincy_choice")
    finished2 = []
    assert resume_sim_to_date(parent, game, mw,
                              on_finished=finished2.append)
    assert game.current_date == START + timedelta(days=8)
    assert mw._sim_to_date_pending is None
    assert finished2 and finished2[0].reached


def test_controller_assistant_never_prompts():
    game = FakeGame()
    game._pending[START + timedelta(days=2)] = [captains_blocker(game)]
    mw = FakeMainWindow(game, decide=True)
    parent = QWidget()
    finished = []
    run_sim_to_date_flow(parent, game, mw, START + timedelta(days=6),
                         MODE_ASSISTANT, on_finished=finished.append)
    assert mw.prompts == []
    assert game.current_date == START + timedelta(days=6)
    assert finished[0].decisions[0]["by"] == "Assistant GM"


def test_picker_defaults_and_mode_choice():
    game = FakeGame()
    dlg = SimToDateDialog(None, game,
                          initial_date=START + timedelta(days=14))
    assert dlg.selected_date() == START + timedelta(days=14)
    assert dlg.selected_mode() == MODE_PROMPT
    dlg._assistant_radio.setChecked(True)
    assert dlg.selected_mode() == MODE_ASSISTANT
    # Past dates cannot be picked.
    assert dlg._calendar.minimumDate().toPython() == \
        START + timedelta(days=1)
    dlg.close()


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except Exception as e:
            failed += 1
            import traceback
            traceback.print_exc()
            print(f"FAIL {name}: {e}")
    print(f"{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
