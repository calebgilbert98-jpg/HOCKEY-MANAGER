"""Claude C (2027-01-01): the Dressing Room screen's talk, groups and feed.

1. _give_talk called dressing_room.give_talk(game, team, tone); the real
   signature is give_talk(team, tone, context, ...). The error was
   swallowed and the screen showed "Talk given... The room is listening."
   while nothing happened.
2. Social Groups called get_social_groups/compute_groups, and Room Feed
   read team.room_feed / get_feed: none exist, so both were always
   empty. The real data is form_cliques/floaters and
   team.dressing_room["mood_log"].
3. On a multiplayer client the talk now goes to the host (team_talk)."""
import os
import sys
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    import PySide6  # noqa: F401
except ImportError:  # local runs without Qt: the repo's stub is enough
    sys.path.insert(0, os.path.join(ROOT, "qtstub"))

import dressing_room as dr  # noqa: E402
import native_ui.screens.dressing_room as scr  # noqa: E402


class _Label:
    def __init__(self):
        self.text = ""

    def setText(self, t):
        self.text = t


def _screen(team, routed=False):
    calls = []
    s = NS(game=NS(user_team=team, current_date=None),
           _tone_combo=NS(currentText=lambda: "fired-up"),
           _talk_result=_Label(), refresh=lambda: None)
    s._mp_route = lambda a, p, t=None: (calls.append((a, p)) or routed)
    return s, calls


def test_talk_calls_give_talk_with_real_signature(monkeypatch):
    seen = {}

    def fake(team, tone, context, speaker="coach", rng=None, day_key=None):
        seen.update(team=team, tone=tone, context=context)
        return {"speaker_name": "the coach", "outcome": "landed",
                "note": "The room lifted."}
    monkeypatch.setattr(dr, "give_talk", fake)
    team = NS(team_name="Boston")
    s, _ = _screen(team)
    scr.DressingRoomScreen._give_talk(s)
    assert seen["team"] is team and seen["tone"] == "fired-up"
    assert seen["context"]["situation"] == "pregame"
    assert "landed" in s._talk_result.text
    assert "The room is listening" not in s._talk_result.text


def test_talk_failure_is_reported_not_faked(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no roster")
    monkeypatch.setattr(dr, "give_talk", boom)
    s, _ = _screen(NS(team_name="Boston"))
    scr.DressingRoomScreen._give_talk(s)
    assert "Could not deliver" in s._talk_result.text


def test_client_talk_goes_to_host(monkeypatch):
    monkeypatch.setattr(dr, "give_talk",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError))
    s, calls = _screen(NS(team_name="Boston"), routed=True)
    scr.DressingRoomScreen._give_talk(s)
    assert calls and calls[0][0] == "team_talk"
    assert calls[0][1]["tone"] == "fired-up"


def test_clique_and_outcome_text():
    line = scr._clique_text({"name": "Veterans", "leader": "A. B",
                             "members": ["A. B", "C. D", "E. F"]})
    assert line == "Veterans (led by A. B): A. B, C. D, E. F"
