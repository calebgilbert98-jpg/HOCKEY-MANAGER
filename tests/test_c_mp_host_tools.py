"""Lane D (Claude C, 2027-01-01, board PD-74): offers to offline GMs, and
host-only compliance rulings.

1. `_mp_route_trade_offer` sent a proposal to a human club only when
   that GM had a live session. A claimed club whose GM had dropped
   fell through to the AI branch, and the AI accepted or rejected the
   deal in that human's name.
2. The multiplayer screen's "Host Tools: Compliance Rulings" box showed
   on clients and in single player, and `_on_ruling` had no role check.
   "Exempt 14 days" turns off the cap day gate."""
import os
import sys
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "mp_adversarial"))

from fakeapp import ChaosApp  # noqa: E402


def _proposal(app):
    a, b = app.team_a, app.team_b
    return {"proposer_team_id": a.team_name, "partner_team_id": b.team_name,
            "manager": "ChaosGM",
            "players_out": [a.roster[5].id], "players_in": [b.roster[5].id],
            "picks_out": [], "picks_in": [],
            "retention": {}, "pick_protection": {}}


def test_offline_human_partner_is_never_judged_by_the_ai(monkeypatch):
    import trade_engine as te
    app = ChaosApp()
    app.team_b.is_human_managed = True          # a client's club
    app._mp_peer_session_for_team = lambda name: None   # GM dropped

    def never(*a, **k):
        raise AssertionError("the AI judged a human club's trade")
    monkeypatch.setattr(te, "ai_consider_trade", never)
    a_before = list(app.team_a.roster)
    b_before = list(app.team_b.roster)
    ok, detail, _ = app._mp_route_trade_offer(_proposal(app))
    assert not ok
    assert "isn't connected" in detail
    assert app.team_a.roster == a_before and app.team_b.roster == b_before


def test_ai_partner_still_gets_an_ai_answer(monkeypatch):
    import trade_engine as te
    app = ChaosApp()
    app._mp_peer_session_for_team = lambda name: None
    calls = []
    monkeypatch.setattr(te, "ai_consider_trade",
                        lambda *a, **k: calls.append(a) or NS(
                            decision="reject", message="no"))
    monkeypatch.setattr(te, "trade_vetoes", lambda *a, **k: [])
    app.mp_host = NS(broadcast_chat=lambda *a: None)
    ok, _detail, _ = app._mp_route_trade_offer(_proposal(app))
    assert not ok and len(calls) == 1


# ----------------------------------------------------------- rulings
try:
    import PySide6  # noqa: F401
except ImportError:
    sys.path.insert(0, os.path.join(ROOT, "qtstub"))

import native_ui.screens.multiplayer as mps  # noqa: E402


def _screen_cls():
    for obj in vars(mps).values():
        if isinstance(obj, type) and "_on_ruling" in vars(obj):
            return obj
    raise AssertionError("no screen with _on_ruling")


class _Box:
    def __init__(self):
        self.visible = None

    def setVisible(self, v):
        self.visible = bool(v)


def test_rulings_box_shows_on_the_host_only():
    cls = _screen_cls()
    for role, want in (("host", True), ("client", False), (None, False)):
        scr = NS(_role=role, _rulings_box=_Box())
        cls._sync_rulings_box(scr)
        assert scr._rulings_box.visible is want, role


def test_ruling_refused_off_the_host(monkeypatch):
    import host_rulings
    cls = _screen_cls()
    recorded, log = [], []
    monkeypatch.setattr(host_rulings, "record_ruling",
                        lambda *a, **k: recorded.append(a) or {})
    for role in ("client", None):
        scr = NS(_role=role, _log_msg=log.append,
                 _rulings_list=NS(currentItem=lambda: None))
        cls._on_ruling(scr, "exempt_until")
    assert recorded == []
    assert log and all("Only the host" in m for m in log)


def test_every_role_change_resyncs_the_box():
    src = open(os.path.join(ROOT, "native_ui", "screens", "multiplayer.py"),
               encoding="utf-8").read().split("\n")
    for i, line in enumerate(src):
        s = line.strip()
        if s.startswith("self._role = ") and i > 300:
            assert src[i + 1].strip() == "self._sync_rulings_box()", i + 1
