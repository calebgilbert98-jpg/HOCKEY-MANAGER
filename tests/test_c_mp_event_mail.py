"""Lane D (Claude C, 2027-01-01): event-day mail and the April
expiring-contract reminder reach every human club, not only the host.

Before: GameManager._notify_event_day sent everything with
send_email_to_user, so multiplayer clients never heard that their
players could walk on July 1, or that draft day, deadline day and
free agency had arrived."""
from datetime import date
from types import SimpleNamespace as NS


def _player(name, age=31, years=1, ext=0):
    return NS(full_name=name, age=age, birth_date="",
              overall_rating=lambda: 80,
              contract=NS(years_remaining=years, salary=2_000_000,
                          pending_extension_years=ext),
              pro_seasons_accrued=8 if age >= 27 else 2,
              nhl_games_played=400)


def _club(name, roster=(), human=False, user=False):
    return NS(team_name=name, roster=list(roster), is_user_team=user,
              is_human_managed=human)


def _setup(host_roster=(), client_roster=(), deadline=None, ai_roster=()):
    from game_manager import GameManager
    host = _club("Host", host_roster, human=True, user=True)
    client = _club("Client", client_roster, human=True)
    ai = _club("Ai", ai_roster)
    mail = {"Host": [], "Client": [], "Ai": []}
    gm = NS(user_team=host,
            send_email_to_user=mail["Host"].append,
            send_email_to_team=lambda t, m: mail[t.team_name].append(m),
            is_trade_deadline_day=lambda: gm.today == deadline)
    league = NS(event_day_prompted=[], teams=[host, client, ai])

    def run(day):
        gm.today = day
        GameManager._notify_event_day(gm, day, day.year, league)
        return {k: [m.action_data["screen"] for m in v]
                for k, v in mail.items()}
    return run, mail, league


def test_client_club_gets_its_own_april_reminder():
    run, mail, _ = _setup(host_roster=[_player("Host Vet")],
                          client_roster=[_player("Client Vet")],
                          ai_roster=[_player("Ai Vet")])
    got = run(date(2027, 4, 1))
    assert got["Host"] == ["contracts"]
    assert got["Client"] == ["contracts"]
    assert got["Ai"] == []
    assert "Client Vet" in mail["Client"][0].content
    assert "Host Vet" not in mail["Client"][0].content
    assert "Client Vet" not in mail["Host"][0].content


def test_reminder_goes_once_a_year_per_club():
    run, mail, league = _setup(host_roster=[_player("Host Vet")],
                               client_roster=[_player("Client Vet")])
    run(date(2027, 4, 1))
    run(date(2027, 4, 2))
    run(date(2027, 5, 9))
    assert len(mail["Host"]) == 1 and len(mail["Client"]) == 1
    # The host keeps the old key, so saves made before this change
    # don't mail the host a second time.
    assert ["ufa_reminder", 2027] in league.event_day_prompted
    assert ["ufa_reminder:Client", 2027] in league.event_day_prompted
    run(date(2028, 4, 1))
    assert len(mail["Host"]) == 2 and len(mail["Client"]) == 2


def test_late_arrival_reaches_the_client():
    run, mail, league = _setup(host_roster=[_player("Host Vet")])
    run(date(2027, 4, 1))
    assert mail["Client"] == []
    client = [t for t in league.teams if t.team_name == "Client"][0]
    client.roster.append(_player("Late Vet"))
    run(date(2027, 4, 20))
    assert [m.action_data["screen"] for m in mail["Client"]] == [
        "contracts"]
    assert "Late Vet" in mail["Client"][0].content
    assert len(mail["Host"]) == 1


def test_event_days_reach_every_human_club_once():
    run, mail, _ = _setup(deadline=date(2027, 3, 5))
    assert run(date(2027, 3, 5)) == {
        "Host": ["deadline"], "Client": ["deadline"], "Ai": []}
    run(date(2027, 3, 5))
    got = run(date(2027, 7, 2))
    assert got["Host"] == ["deadline", "fa_frenzy"]
    assert got["Client"] == ["deadline", "fa_frenzy"]
    assert got["Ai"] == []


def test_each_club_gets_its_own_message_object():
    run, mail, _ = _setup(deadline=date(2027, 3, 5))
    run(date(2027, 3, 5))
    assert mail["Host"][0] is not mail["Client"][0]


def test_single_player_is_unchanged():
    from game_manager_mp import other_human_clubs
    host = _club("Host", human=True, user=True)
    league = NS(teams=[host, _club("Ai")])
    assert other_human_clubs(league, host) == []
    assert other_human_clubs(NS(), host) == []
