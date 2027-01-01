"""Multiplayer: what a joined player does reaches the host, or says it can't."""
import contextlib
import io
import os
import sys
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_the_host_answers_every_supported_action():
    """No action the protocol accepts may fall through to "unsupported"."""
    from game_manager import GameManager
    from multiplayer.protocol import SUPPORTED_ACTIONS
    club = NS(team_name="Club", roster=[], ahl_roster=[], prospects=[],
              staff=[], lineup={}, tactics={}, captains={}, inbox=[])
    lost = []
    for action in sorted(SUPPORTED_ACTIONS):
        gm = object.__new__(GameManager)
        gm.__dict__.update(
            league=NS(teams=[club], season_year=2026), user_team=club,
            current_date=None, mp_host=NS(), mp_client=None,
            _mp_find_team=lambda _name: club)
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                answer = gm._apply_multiplayer_action(
                    action, {"team_id": "Club"},
                    NS(team_id="Club", name="Guest"))
            except AttributeError as e:
                if "_apply_multiplayer_action" in str(e):
                    raise
                answer = (False, type(e).__name__)
            except Exception as e:          # reached a handler
                answer = (False, type(e).__name__)
        if "unsupported" in str(answer[1]).lower():
            lost.append(action)
    assert not lost, lost


def test_staff_talks_on_the_staff_page_are_the_hosts(monkeypatch):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from native_ui.screens import staff_detail
    opened = []
    monkeypatch.setattr(staff_detail, "NegotiateDialog",
                        lambda *a: opened.append(a) or NS())
    monkeypatch.setattr(staff_detail.modal, "exec_dialog", lambda _d: None)
    for host_only in (True, False):
        page = NS(_staff=NS(), game=NS(), refresh=lambda: None,
                  _mp_host_only=lambda _title, answer=host_only: answer)
        staff_detail.StaffDetailScreen._show_negotiate(page)
        assert bool(opened) is not host_only
