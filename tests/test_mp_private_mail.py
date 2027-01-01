"""What the multiplayer host keeps between itself and one client."""
import time

import pytest

from multiplayer import protocol as P
from multiplayer import snapshot as SNAP
from multiplayer.net_client import MultiplayerClient
from multiplayer.net_host import MultiplayerHost

SECRET = "pairing-code-1"
CLUBS = ("Alpha", "Beta", "Gamma", "Host")


def _save():
    return {
        "scouting_reports": {"1": {"player_id": 1}},
        "club_scouting_reports": {"Alpha": {"2": {"player_id": 2}},
                                  "Beta": {"3": {"player_id": 3}}},
        "league": {
        "teams": [{"team_name": name, "inbox": [{"subject": f"to {name}"}]}
                  for name in CLUBS],
        "revolutionary_state": {"async_mp": {"league": {"inbox": ["bid"]}}}}}


def _until(check, seconds=8.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        found = check()
        if found:
            return found
        time.sleep(0.02)
    raise AssertionError("timed out")


@pytest.fixture
def league(tmp_path):
    host = MultiplayerHost(
        save_data_provider=lambda: (_save(), "2026-11-01", "x"),
        port=0, join_secret=SECRET, discovery=False, fog_redact=False)
    host.host_team_id = "Host"
    host.start()
    clients = []

    def join(name, club=None):
        client = MultiplayerClient(
            name, join_secret=SECRET,
            fallback_path=str(tmp_path / f"{name}.sav"),
            handoff_path=str(tmp_path / f"{name}.handoff"))
        clients.append(client)
        client.connect("127.0.0.1", host.endpoint_port)
        if club:
            client.claim_team(club)
            _until(lambda: club in host.claimed_teams())
        return client
    yield host, join
    for client in clients:
        client.disconnect()
    host.stop()


def _mail(client):
    for kind, payload in iter(client.events.get, None):
        if kind == "state_sync":
            data = SNAP.decode_snapshot_local(payload["save_bytes"])
            return {row["team_name"] for row in data["league"]["teams"]
                    if row["inbox"]}, data
    return None


def test_mail_goes_only_to_whoever_runs_the_club(league):
    host, join = league
    first, second = join("A", "Alpha"), join("B", "Beta")
    watcher = join("W")
    host.broadcast_state("go")
    got, data = _mail(second)
    assert got == {"Beta"}
    assert set(data["club_scouting_reports"]) == {"Beta"}
    assert not data["scouting_reports"]
    assert _mail(watcher)[0] == set()
    got, data = _mail(first)          # next in line to host
    assert got == set(CLUBS)
    assert not data["league"]["revolutionary_state"]["async_mp"]["league"][
        "inbox"]


def test_an_action_sent_twice_is_done_once(league):
    host, join = league
    client = join("A", "Alpha")
    frame = P.action("set_practice", {}, action_id="same")
    while not host.events.empty():
        host.events.get()
    for seq in (901, 902):
        client._send(P.ACTION, dict(frame, seq=seq))
    def asked():
        return [e for e in host.poll_events() if e[0] == "action"]
    waiting = _until(asked)
    time.sleep(0.2)
    assert len(waiting) + len(asked()) == 1
    event = waiting[0][1]
    host.resolve_action(event["client_id"], event["seq"], True, "done",
                        broadcast=False)
    client._send(P.ACTION, dict(frame, seq=903))
    acks = []

    def answered():
        while not client.events.empty():
            kind, body = client.events.get()
            if "ack" in kind:
                acks.append(body)
        return len(acks) >= 3
    _until(answered)
    assert not asked()


def test_silent_connections_are_limited(league, monkeypatch):
    import socket
    from multiplayer import net_host
    host, _ = league
    monkeypatch.setattr(net_host, "MAX_UNGREETED", 3)
    socks = [socket.create_connection(("127.0.0.1", host.endpoint_port))
             for _ in range(6)]
    try:
        _until(lambda: host.peer_count() == 3)
        time.sleep(0.2)
        assert host.peer_count() == 3
    finally:
        for s in socks:
            s.close()


def test_one_bad_view_does_not_cost_the_others(league, monkeypatch):
    host, join = league
    first, second = join("A", "Alpha"), join("B", "Beta")
    host.fog_redact = True

    def view(data, club):
        if club == "Alpha":
            raise ValueError("no such club")
        return SNAP.encode_snapshot(data, secret=host._join_secret)
    monkeypatch.setattr(host, "_encode_view", view)
    host.broadcast_state("go")
    assert _mail(second)
    assert any(kind == "error" and "A could not" in body["message"]
               for kind, body in host.poll_events())
