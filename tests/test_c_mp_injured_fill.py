"""Lane D (Claude C, 2027-01-01): the AI's injured lineup fill spares
every human club.

ensure_all_teams_lines spared only `user_team`, and daily_roster_tick
filled every club with the default injured_fill=True. A multiplayer
client's club (and the host's, in the daily tick) got injured players
auto-dressed, which then tripped that GM's own ineligible-dressed
blocker on Continue."""
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import roster_limits as rl  # noqa: E402


def _clubs():
    host = NS(team_name="Host", is_user_team=True, is_human_managed=True)
    client = NS(team_name="Client", is_user_team=False, is_human_managed=True)
    ai = NS(team_name="Ai", is_user_team=False, is_human_managed=False)
    return host, client, ai


def _record(monkeypatch):
    calls = {}
    monkeypatch.setattr(
        rl, "ensure_team_lines_populated",
        lambda team, injured_fill=True: calls.__setitem__(
            team.team_name, injured_fill))
    return calls


def test_all_teams_lines_spares_clients(monkeypatch):
    calls = _record(monkeypatch)
    host, client, ai = _clubs()
    rl.ensure_all_teams_lines([host, client, ai], user_team=host)
    assert calls == {"Host": False, "Client": False, "Ai": True}


def test_daily_tick_spares_every_human_club(monkeypatch):
    calls = _record(monkeypatch)
    monkeypatch.setattr(rl, "apply_dec1_ineligibility", lambda *a: None)
    monkeypatch.setattr(rl, "release_unneeded_fillers",
                        lambda team, league=None: None)
    host, client, ai = _clubs()
    rl.daily_roster_tick(NS(league=NS(teams=[host, client, ai])))
    assert calls == {"Host": False, "Client": False, "Ai": True}
