# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Disputes inside a club move through stages and mostly cool off (PD-51)."""
import random
from datetime import date, timedelta
from types import SimpleNamespace as NS

import pytest

import fallouts
import headlines
from game_manager import GameManager

DAY = date(2026, 12, 7)


def man(**kw):
    base = dict(id=7, full_name="Al Ames", controversy=20, loyalty=50,
                leadership=50, happiness=70, morale=70, ambition="home",
                transfer_requested=False, fallout=None)
    base.update(kw)
    return NS(**base)


def club(player, **kw):
    base = dict(coach=None, games=30, pct=0.5, units={}, led=0.6, skates=0,
                places={id(player): ("F", 2)}, stance="neutral", context={})
    base.update(kw)
    return base


TEAM = NS(team_name="Testers", roster=[])


def weeks(player, n, what, monkeypatch, **kw):
    """The stages he reaches in n weeks with the same complaints."""
    monkeypatch.setattr(fallouts, "complaints", lambda *a: dict(what))
    day, reached = DAY, []
    for _ in range(n):
        got = fallouts._weigh(player, TEAM, club(player, **kw), day)
        if got is not None:
            reached.append((got, day))
            if got == fallouts.REQUEST:
                break
        day += timedelta(7)
    return reached


def test_it_builds_one_stage_at_a_time(monkeypatch):
    random.seed(1)
    monkeypatch.setattr(fallouts, "tendencies", lambda p: {
        "patience": .1, "press": .98, "forgives": .1})
    got = weeks(man(), 200, {"scratched": 1.5}, monkeypatch)
    assert [s for s, _ in got] == [0, 1, 2, 3, 4]
    days = [d for _, d in got]
    assert all((b - a).days >= fallouts.MIN_DAYS
               for a, b in zip(days, days[1:]))


def test_it_cools_off_once_the_cause_is_gone(monkeypatch):
    random.seed(2)
    p = man()
    fallouts.push(p, TEAM, 50, "scratched", DAY)
    p.fallout["stage"] = fallouts.MEETING
    assert weeks(p, 30, {}, monkeypatch)[-1][0] == "over"
    assert p.fallout is None


def test_a_quiet_professional_keeps_it_inside(monkeypatch):
    def public(**kw):
        n = 0
        for i in range(150):
            p = man(id=i, **kw)
            n += any(s == fallouts.PUBLIC for s, _ in weeks(
                p, 20, {"scratched": .7}, monkeypatch))
        return n
    random.seed(3)
    quiet = public(controversy=5, loyalty=85, leadership=85)
    loud = public(controversy=85, loyalty=20, leadership=30)
    assert loud > 5 * max(1, quiet)


def test_healthy_weeks_out_count_and_injured_ones_do_not():
    p = man(stats=NS(games_played=10), is_injured=False)
    for games in (20, 23, 26, 29):
        out = fallouts._sat_out(p, games)
    assert out == 3
    hurt = man(stats=NS(games_played=10), is_injured=True)
    for games in (20, 23, 26, 29):
        assert fallouts._sat_out(hurt, games) == 0
    p.stats.games_played = 0            # a new season starts clean
    assert fallouts._sat_out(p, 1) == 0


def test_a_good_talk_cools_it_and_a_bad_one_does_not():
    import manager_career as mc
    p = man(first_name="Al", last_name="Ames", playing_time_concern=0)
    fallouts.push(p, TEAM, 50, "unhappy", DAY)
    mc.chat_with_player(p, "praise", today=DAY)
    assert p.fallout["heat"] < 50
    low = p.fallout["heat"]
    mc.chat_with_player(p, "discipline", today=DAY + timedelta(8))
    assert p.fallout["heat"] > low


def test_a_dispute_stays_behind_when_he_is_traded(monkeypatch):
    p = man()
    fallouts.push(p, TEAM, 90, "unhappy", DAY)
    p.fallout["stage"] = fallouts.PUBLIC
    there = NS(team_name="Elsewhere", roster=[p])
    assert fallouts.words(p, there) == ""
    monkeypatch.setattr(fallouts, "complaints", lambda *a: {})
    fallouts._weigh(p, there, club(p), DAY)
    assert p.fallout is None


def test_signing_or_taking_it_back_ends_it(monkeypatch):
    monkeypatch.setattr(fallouts, "complaints", lambda *a: {})
    p = man(transfer_requested=True)
    fallouts._weigh(p, TEAM, club(p), DAY)
    assert fallouts.stage_of(p, TEAM) == fallouts.REQUEST
    p.transfer_requested = False
    assert fallouts._weigh(p, TEAM, club(p), DAY) == "over"
    assert p.fallout is None


def test_the_monthly_roll_only_adds_heat(monkeypatch):
    import reputation_system as rs
    monkeypatch.setattr(rs, "trade_request_risk", lambda *a, **k: 5.0)
    p = man()
    team = NS(team_name="Testers", league_name=fallouts.NHL, wins=1,
              losses=1, roster=[p])
    headlines.monthly_trade_request_check(
        NS(league=NS(teams=[team]), current_date=DAY))
    assert not p.transfer_requested
    assert p.fallout["heat"] > 0 and p.fallout["stage"] is None


@pytest.fixture(scope="module")
def game():
    random.seed(5)
    gm = GameManager()
    gm._headless_sim = True
    gm.apply_startup_settings({
        "database_size": "Small", "fantasy_draft": False,
        "user_league": "NHL", "gm_name": "A"})
    gm.set_user_team("Detroit Red Wings")
    gm.setup_new_game()
    return gm


def test_a_new_league_is_quiet_and_you_get_the_letter(game):
    assert not fallouts.weekly(game)
    team = game.user_team
    p = team.roster[0]
    fallouts.push(p, team, 60, "unhappy", game.current_date)
    c = fallouts._club(game, team, game.current_date)
    before = len(team.inbox.messages)
    for stage in (fallouts.TENSION, fallouts.MEETING, fallouts.LEAK,
                  fallouts.PUBLIC):
        p.fallout["stage"] = stage
        fallouts._reached(game, team, p, stage, c, game.current_date)
        assert fallouts.words(p, team)
    assert len(team.inbox.messages) == before + 3
    assert not p.transfer_requested
    p.fallout["stage"] = fallouts.REQUEST
    fallouts._reached(game, team, p, fallouts.REQUEST, c, game.current_date)
    assert p.transfer_requested


def test_it_is_saved_with_him(game):
    from save_load_system import GameSaveManager
    saver = GameSaveManager(game)
    p = game.user_team.roster[1]
    fallouts.push(p, game.user_team, 50, "promise", DAY)
    assert saver._serialize_player(p)["fallout"] == p.fallout
