"""Lane D (Claude C, 2027-01-01, board PD-71): client trades and waiver
claims reach the host.

MultiplayerHost.running and MultiplayerClient.connected are properties. The trades and
waivers screens called them (`host.running()`, `client.connected()`),
which raised TypeError on the bool; safe_call turned that into False,
so on a client machine a trade offer or waiver claim was applied to
the client's own copy of the league and never sent to the host."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    import PySide6  # noqa: F401
except ImportError:  # local runs without Qt: the repo's stub is enough
    sys.path.insert(0, os.path.join(ROOT, "qtstub"))

from types import SimpleNamespace as NS  # noqa: E402

import native_ui.screens.trades as trades  # noqa: E402
import native_ui.screens.waivers as waivers  # noqa: E402


class _Client:
    """Same shape as multiplayer.net_client.MultiplayerClient."""
    def __init__(self, up=True):
        self._up = up
        self.sent = []

    @property
    def connected(self):
        return self._up

    def send_action(self, action, params):
        self.sent.append((action, params))


class _Host:
    """Same shape as multiplayer.net_host.MultiplayerHost."""
    def __init__(self, up=True):
        self._up = up

    @property
    def running(self):
        return self._up


def test_the_real_classes_still_use_properties():
    from multiplayer.net_client import MultiplayerClient
    from multiplayer.net_host import MultiplayerHost
    assert isinstance(MultiplayerClient.__dict__["connected"], property)
    assert isinstance(MultiplayerHost.__dict__["running"], property)


def _trades_cls():
    for obj in vars(trades).values():
        if isinstance(obj, type) and "_mp_active" in vars(obj):
            return obj
    raise AssertionError("no screen class with _mp_active")


def test_trades_sees_a_connected_client_and_a_running_host():
    cls = _trades_cls()
    for host, client, want in ((None, _Client(True), True),
                               (None, _Client(False), False),
                               (_Host(True), None, True),
                               (_Host(False), None, False),
                               (None, None, False)):
        scr = NS(_mp_state=lambda h=host, c=client: (h, c),
                 _mp_flag=cls._mp_flag)
        assert cls._mp_active(scr) is want, (host, client)


def test_flag_reader_takes_a_method_too():
    cls = _trades_cls()
    assert cls._mp_flag(NS(connected=lambda: True), "connected") is True
    assert cls._mp_flag(NS(), "connected") is False
    assert waivers._mp_flag(NS(connected=lambda: False), "connected") is False


def test_waiver_claim_on_a_client_goes_to_the_host(monkeypatch):
    client = _Client(True)
    team = NS(team_name="Client Club")
    player = NS(id="p9", full_name="Wire Guy")
    game = NS(mp_host=None, mp_client=client, user_team=team,
              waiver_list=[])
    monkeypatch.setattr(waivers, "_mp_state", lambda g: (None, client))
    monkeypatch.setattr(waivers, "_user_team", lambda g: team)
    monkeypatch.setattr(waivers, "_resolve_gm", lambda g: None)
    assert waivers._is_mp_client(game)
    ok, msg = waivers._claim_waiver(game, player)
    assert ok, msg
    assert client.sent == [("claim_waivers",
                            {"player_id": "p9", "team_id": "Client Club"})]


def test_host_and_single_player_are_not_clients(monkeypatch):
    game = NS()
    monkeypatch.setattr(waivers, "_mp_state",
                        lambda g: (_Host(True), _Client(True)))
    assert not waivers._is_mp_client(game)
    monkeypatch.setattr(waivers, "_mp_state", lambda g: (None, None))
    assert not waivers._is_mp_client(game)
