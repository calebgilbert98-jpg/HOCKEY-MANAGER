"""Lane D (Claude C, 2027-01-01): two multiplayer handshake holes.

1. The pairing gate was replayable. The client picks the HELLO nonce and
   the host never remembered used ones, so a captured HELLO frame sent
   again verbatim was welcomed a second time.
2. The host renames duplicate display names ("Player" -> "Player (2)"),
   but the client matched TEAM_CLAIMED against the name it asked for,
   so two clients both called "Player" both adopted the same club."""
import os
import socket
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from multiplayer import PROTOCOL_VERSION  # noqa: E402
from multiplayer import protocol as P  # noqa: E402
from multiplayer.net_client import MultiplayerClient  # noqa: E402
from multiplayer.net_host import MultiplayerHost, _Peer  # noqa: E402

SECRET = "test-code"


def _host():
    host = MultiplayerHost(
        state_provider=lambda: (b"x", "2026-11-01", "t"),
        get_teams=lambda: [{"id": "Alpha"}, {"id": "Beta"}],
        join_secret=SECRET)
    return host


def _peer(host, closers):
    s1, s2 = socket.socketpair()
    s1.settimeout(0.2); s2.settimeout(0.2)
    closers += [s1, s2]
    p = _Peer(s1, ("127.0.0.1", 1))
    host._peers[p.session_id] = p
    return p


def _hello(name, nonce):
    return P.hello(name, PROTOCOL_VERSION, "", auth_nonce=nonce,
                   client_proof=P.client_proof(SECRET, nonce, name),
                   build_identity=P.local_build_identity())


def _capture(host):
    sent = []
    real = host._send

    def spy(peer, mtype, body):
        sent.append((peer, mtype, body))
        return real(peer, mtype, body)
    host._send = spy
    return sent


def test_replayed_hello_is_refused():
    host, closers = _host(), []
    try:
        sent = _capture(host)
        frame = _hello("Alice", "nonce-abc")
        first = _peer(host, closers)
        host._on_hello(first, dict(frame))
        assert first.handshake_done
        replay = _peer(host, closers)
        host._on_hello(replay, dict(frame))
        assert not replay.handshake_done
        assert not replay.alive
        errs = [b for p, t, b in sent if p is replay and t == P.ERROR]
        assert errs and "already used" in str(errs[-1])
        # A fresh request (new nonce) from the same player still works.
        again = _peer(host, closers)
        host._on_hello(again, _hello("Alice", "nonce-def"))
        assert again.handshake_done
    finally:
        for s in closers:
            s.close()


def test_welcome_tells_the_client_its_assigned_name():
    host, closers = _host(), []
    try:
        sent = _capture(host)
        a, b = _peer(host, closers), _peer(host, closers)
        host._on_hello(a, _hello("Player", "n1"))
        host._on_hello(b, _hello("Player", "n2"))
        welcomes = {p: body for p, t, body in sent if t == P.WELCOME}
        assert welcomes[a]["assigned_name"] == "Player"
        assert welcomes[b]["assigned_name"] == "Player (2)"
    finally:
        for s in closers:
            s.close()


def _client_with(assigned):
    c = MultiplayerClient("Player", join_secret=SECRET)
    c._dispatch({"type": P.WELCOME, "session_id": "s",
                       "assigned_name": assigned})
    return c


def test_second_player_does_not_adopt_the_first_ones_club():
    first, second = _client_with("Player"), _client_with("Player (2)")
    claim = {"type": P.TEAM_CLAIMED, "team_id": "TOR",
             "manager_name": "Player"}
    first._dispatch(dict(claim))
    second._dispatch(dict(claim))
    assert first.team_id == "TOR"
    assert second.team_id is None
    second._dispatch({"type": P.TEAM_CLAIMED, "team_id": "MTL",
                            "manager_name": "Player (2)"})
    assert second.team_id == "MTL"


def test_old_host_without_the_field_still_matches_by_name():
    c = _client_with("")
    c._dispatch({"type": P.TEAM_CLAIMED, "team_id": "TOR",
                       "manager_name": "Player"})
    assert c.team_id == "TOR"
