# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""A man in trouble is worth something else to every GM (PD-57)."""
from types import SimpleNamespace as NS

import pytest

import fallouts
import reputation_system as rs
import trade_engine as te
import trade_market as tm


@pytest.fixture
def world(monkeypatch):
    """One GM whose every trait the test sets."""
    w = NS(bold=.5, calm=.5, regard=50, heat=0, tier=4, needs=[],
           stance="neutral", hot=False, worth=True)
    monkeypatch.setattr(tm, "_gm_identity", lambda a, t: NS(
        aggression=w.bold, patience=w.calm, reputation=50))
    monkeypatch.setattr(rs, "gm_gm_respect", lambda *a: w.regard)
    monkeypatch.setattr(rs, "gm_gm_heat", lambda *a: w.heat)
    monkeypatch.setattr(tm, "_belief_tier_index", lambda *a: w.tier)
    monkeypatch.setattr(te, "team_needs", lambda t: w.needs)
    monkeypatch.setattr(tm, "_pos_code", lambda p: "C")
    monkeypatch.setattr(tm, "_call_stance", lambda a, t: w.stance)
    monkeypatch.setattr(tm, "worth_overpaying", lambda b, p: w.worth)

    def call(rounds=0, n=1, **traits):
        for name, value in traits.items():
            setattr(w, name, value)
        app = NS(ai_manager=NS(gm_security={"B": NS(hot_seat=w.hot)}))
        return tm.who_is_calling(app, None, NS(team_name="B"),
                                 NS(team_name="S"), NS(), rounds, n)
    return call


@pytest.mark.parametrize("traits, kind, low, high", [
    (dict(heat=60), "grudge", .5, .7),
    (dict(bold=.8), "shark", .7, .8),
    (dict(stance="buyer", needs=["C"]), "contender", 1.0, 1.1),
    (dict(hot=True, tier=1), "hot seat", 1.1, 1.2),
    (dict(regard=75), "respect", .95, 1.0),
    (dict(calm=.8, bold=.2), "cautious", 0, 0),
    (dict(stance="buyer", needs=["C"], worth=False), "plain", .8, .9),
    (dict(hot=True, tier=1, worth=False), "plain", .8, .9),
    (dict(), "plain", .8, .9)])
def test_each_gm_has_his_own_price(world, traits, kind, low, high):
    share, said, _words = world(**traits)
    assert said == kind and low <= share <= high


def test_a_shark_gets_bolder_and_a_bidding_war_stops_him(world):
    assert world(bold=.8, rounds=3)[0] < world(bold=.8, rounds=0)[0]
    assert world(bold=.8, rounds=3, n=4)[0] >= .95


def test_only_trouble_the_league_knows_about_counts():
    club = NS(team_name="S")
    p = NS(transfer_requested=False, fallout={
        "club": "S", "stage": fallouts.MEETING})
    assert not tm.in_trouble(p, club)
    p.fallout["stage"] = fallouts.LEAK
    assert tm.in_trouble(p, club)
    assert not tm.in_trouble(p, NS(team_name="Elsewhere"))


def test_a_grudge_leaks_that_you_are_shopping_him_once(world, monkeypatch):
    news = []
    monkeypatch.setattr(tm, "_news", lambda a, s, **k: news.append(s))
    monkeypatch.setattr(tm, "_player_label", lambda p: "Al Ames")
    monkeypatch.setattr(tm.random, "random", lambda: 0.0)
    p = NS(transfer_requested=False, fallout=None, happiness=70)
    listing = {}
    world(heat=60)
    app = NS(ai_manager=NS(gm_security={}))
    args = (app, None, listing, NS(team_name="B"), NS(team_name="S"), p,
            "2027-01-02")
    assert tm._maybe_leak(*args)
    assert p.fallout["heat"] > 0 and p.happiness < 70
    assert not tm._maybe_leak(*args) and len(news) == 1


def _club(monkeypatch, forwards):
    monkeypatch.setattr(tm, "_pos_code", lambda p: p.pos)
    monkeypatch.setattr(tm, "_seen", lambda t, p: p.ovr)
    return NS(team_name="B", roster=[NS(pos="C", ovr=o, age=27)
                                     for o in forwards])


def test_he_overpays_only_for_a_difference_maker(monkeypatch):
    club = _club(monkeypatch, [90, 86, 84, 82, 81, 80, 74, 70])

    def man(ovr, age=27):
        return NS(pos="LW", ovr=ovr, age=age)
    assert tm.worth_overpaying(club, man(85))
    assert not tm.worth_overpaying(club, man(81))       # barely an upgrade
    assert not tm.worth_overpaying(club, man(88, 34))   # not for long


def test_a_contender_does_not_pay_with_his_own_team(monkeypatch):
    club = _club(monkeypatch, [90, 86, 84, 82, 81, 80, 74, 70])
    star, winger, spare = club.roster[1], club.roster[5], club.roster[7]
    target = NS(pos="LW", ovr=85, age=27)
    defender = NS(pos="LD", ovr=85, age=27)
    assert tm.would_break_up(club, target, star)        # better than him
    assert not tm.would_break_up(club, target, winger)  # a clear upgrade
    assert tm.would_break_up(club, defender, winger)    # opens a new hole
    assert not tm.would_break_up(club, target, spare)


def test_the_whole_lineup_is_what_counts(monkeypatch):
    club = _club(monkeypatch, [90, 86, 84, 83, 83, 80, 74, 70, 70, 70, 70,
                               70, 60])
    target = NS(pos="LW", ovr=85, age=27)
    a, b, spare = club.roster[3], club.roster[4], club.roster[12]
    assert tm.lineup_change(club, [a], [target]) > 0
    assert tm.lineup_change(club, [a, b], [target]) < 0     # two for one
    assert tm.lineup_change(club, [spare], [target]) > 0
