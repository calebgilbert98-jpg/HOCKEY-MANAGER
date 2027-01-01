"""Lane D (Claude C, 2027-01-01): the async-league screen.

1. The host controls (Enable, Approve, Resolve, Apply + publish) showed
   and worked on multiplayer clients, changing the client's own copy of
   the league so it drifted from the host's.
2. `_pump` wrapped the whole `poll_events()` loop in one try. The poll
   drains the queue, so one failing handler dropped every event behind
   it."""
import os
import sys
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    import PySide6  # noqa: F401
except ImportError:  # local runs without Qt: the repo's stub is enough
    sys.path.insert(0, os.path.join(ROOT, "qtstub"))

import native_ui.screens.async_mp as am  # noqa: E402

Screen = am.AsyncMpScreen


def _screen(host=None, client=None):
    log = []
    game = NS(game_manager=NS(mp_host=host, mp_client=client))
    scr = NS(game=game, _log=log.append)
    scr._is_client = lambda: Screen._is_client(scr)
    scr._client_refused = lambda: Screen._client_refused(scr)
    return scr, log


def test_host_actions_refuse_on_a_client(monkeypatch):
    touched = []
    monkeypatch.setattr(am, "get_or_create_session",
                        lambda game: touched.append(1) or None)
    scr, log = _screen(client=object())
    for fn in (Screen._toggle_enable, Screen._resolve,
               Screen._apply_publish):
        fn(scr)
    Screen._decide(scr, True)
    assert touched == []
    assert len(log) == 4 and all("Only the host" in m for m in log)


def test_host_and_local_career_are_not_clients():
    assert not Screen._is_client(_screen(host=object(),
                                         client=object())[0])
    assert not Screen._is_client(_screen()[0])
    assert Screen._is_client(_screen(client=object())[0])


def test_one_bad_event_does_not_drop_the_rest():
    seen = []

    def handle(kind, payload):
        if kind == "bad":
            raise RuntimeError("boom")
        seen.append(kind)
    host = NS(poll_events=lambda: [("a", {}), ("bad", {}), ("c", {})])
    scr, log = _screen(host=host)
    scr.game._handle_host_event = handle
    Screen._pump(scr)
    assert seen == ["a", "c"]
    assert any("bad" in m for m in log)
