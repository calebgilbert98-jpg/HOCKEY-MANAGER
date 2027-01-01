"""Lane D (Claude C, 2027-01-01): practice on a multiplayer client, and
the right player after sorting.

1. Run Session and Start Schedule ran the practice engine on the client's
   own copy and reported a "Skill gain" the host never applied. They now
   go to the host as practice_session / start_practice_plan.
2. Coach Runs Practice and Stop have no host action; on a client they
   now say so instead of changing the local copy.
3. _select_player read table._players[row], but the table sorts, so
   after a sort the controls acted on a different player."""
import os
import sys
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    import PySide6  # noqa: F401
except ImportError:  # local runs without Qt: the repo's stub is enough
    sys.path.insert(0, os.path.join(ROOT, "qtstub"))

import native_ui.screens.practice_center as pc  # noqa: E402
from enhanced_practice_system import PracticeType, PracticeIntensity  # noqa: E402

PCS = pc.PracticeCenterScreen


class _Eng:
    def __init__(self):
        self.calls = []

    def can_practice(self, *a):
        self.calls.append("can")
        return True, ""

    def execute_practice(self, *a, **k):
        self.calls.append("exec")
        return NS(skill_gain=1.0, fatigue_cost=5, duration_minutes=60)

    def schedule_practice(self, *a):
        self.calls.append("sched")
        return NS(success=True)

    def stop_practice_schedule(self, *a):
        self.calls.append("stop")


def _screen(monkeypatch, client=True):
    msgs, routes = [], []
    monkeypatch.setattr(pc.modal, "information",
                        lambda *a, **k: msgs.append(a[-1]), raising=False)
    monkeypatch.setattr(pc.modal, "warning",
                        lambda *a, **k: msgs.append(a[-1]), raising=False)
    eng = _Eng()
    gm = NS(mp_client=object() if client else None, mp_host=None)
    player = NS(id=7, full_name="Test Player")
    s = NS(game=NS(game_manager=gm), _selected_player=player,
           _engine=lambda: eng,
           _drill_and_intensity=lambda: (PracticeType.SKATING,
                                         PracticeIntensity.MODERATE),
           _sessions_spin=NS(value=lambda: 3), _weeks_spin=NS(value=lambda: 2),
           _drill_combo=NS(currentText=lambda: "Skating"),
           _intensity_combo=NS(currentText=lambda: "Moderate"),
           _user_team=lambda: NS(team_name="Boston"), refresh=lambda: None)
    s._mp_route = lambda a, p, t=None: (routes.append((a, p)) or client)
    s._client_refuses = lambda title: PCS._client_refuses(s, title)
    return s, eng, routes, msgs


def test_client_session_goes_to_host(monkeypatch):
    s, eng, routes, _ = _screen(monkeypatch)
    PCS._run_single_session(s)
    assert routes[0][0] == "practice_session"
    assert routes[0][1]["player_id"] == "7"
    assert routes[0][1]["practice_type"] == "skating"
    assert "exec" not in eng.calls


def test_client_schedule_goes_to_host(monkeypatch):
    s, eng, routes, _ = _screen(monkeypatch)
    PCS._start_schedule(s)
    assert routes[0] == ("start_practice_plan", {
        "player_id": "7", "practice_type": "skating",
        "intensity": "moderate", "total_sessions": 6, "per_week": 3})
    assert "sched" not in eng.calls


def test_client_stop_is_refused_not_local(monkeypatch):
    s, eng, _, msgs = _screen(monkeypatch)
    PCS._stop_practice(s)
    assert "stop" not in eng.calls and msgs


def test_single_player_still_runs_locally(monkeypatch):
    s, eng, _, _ = _screen(monkeypatch, client=False)
    PCS._run_single_session(s)
    assert "exec" in eng.calls


def test_select_player_uses_row_item_not_list_index():
    a, b = NS(id=1), NS(id=2)

    class _Item:
        def __init__(self, p):
            self.p = p

        def data(self, role):
            return self.p
    table = NS(_players=[a, b], item=lambda r, c: _Item([b, a][r]))
    s = NS(_table=table, _selected_player=None, _rebuild_controls=lambda: None)
    s._row_player = lambda r: PCS._row_player(s, r)
    PCS._select_player(s, 0)
    assert s._selected_player is b
