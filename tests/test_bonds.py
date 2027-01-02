# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Teammates and national teammates grow closer or fall out (PD-55)."""
import itertools
import random
from types import SimpleNamespace as NS

import pytest

import international
import reputation_system as rs
from game_manager import GameManager


@pytest.fixture(scope="module")
def game():
    random.seed(4)
    gm = GameManager()
    gm._headless_sim = True
    gm.apply_startup_settings({
        "database_size": "Small", "fantasy_draft": False,
        "user_league": "NHL", "gm_name": "A"})
    gm.set_user_team("Detroit Red Wings")
    gm.setup_new_game()
    return gm


@pytest.fixture(scope="module")
def clubs(game):
    return [t for t in game.league.teams
            if t.league_name == "National Hockey League"]


def _pairs(clubs):
    return [a.relationships.get(b.id, 0) for t in clubs
            for a, b in itertools.combinations(t.roster, 2)]


def test_a_season_makes_a_few_friends_and_the_odd_rift(game, clubs):
    assert any(_pairs(clubs))           # old teammates know each other
    for month in range(8):
        rs.bonds_monthly(clubs, game.league, f"2026-{month:02d}")
    pairs = _pairs(clubs)
    players = sum(len(t.roster) for t in clubs)
    friends = 2 * sum(v >= 40 for v in pairs) / players
    rifts = sum(v <= -40 for v in pairs) / len(clubs)
    assert 0.8 < friends < 3            # it used to be everyone
    assert 0.3 < rifts < 3              # and never a rift
    assert sum(abs(v) < 30 for v in pairs) > 0.7 * len(pairs)


def test_bonds_fade_apart_but_brothers_stay_close():
    man = NS(id=1, relationships={2: 60, 3: 80, 4: 3}, coach_bonds={},
             family_ids=[3], full_name="A B", leadership=60, age=25,
             controversy=10, nationality="Canada", primary_position="C")
    club = NS(team_name="X", roster=[man], lineup={})
    rs.bonds_monthly([club], None, "2026-10")
    assert man.relationships == {2: 58, 3: 80}


def test_linemates_grow_closer(clubs):
    a, b = clubs[0].roster[:2]
    bond = {"friendship": 40, "rivalry": 8}
    apart = rs._where_they_settle(a, b, bond, {})
    together = rs._where_they_settle(
        a, b, bond, rs._units({"F1_LW": a, "F1_C": b}))
    assert together > apart
    assert rs._units({"D1": a, "D2": b}) == {id(a): "D1", id(b): "D1"}


def test_a_tournament_bonds_the_men_who_played_it(game):
    def bond(p, q):
        return p.relationships.get(q.id, 0)

    seen = {}
    real = international._bond_the_teams

    def watch(league, rosters, bracket):
        sides = {n: [p for p, _t in s["roster"]] for n, s in rosters.items()}
        before = {n: [bond(p, q) for p, q in itertools.combinations(men, 2)]
                  for n, men in sides.items()}
        real(league, rosters, bracket)
        for n, men in sides.items():
            after = [bond(p, q) for p, q in itertools.combinations(men, 2)]
            seen[n] = [y - x for x, y in zip(before[n], after)]
        seen["gold"], seen["rest"] = bracket["gold"], set(sides) - {
            bracket[m] for m in ("gold", "silver", "bronze")}

    international._bond_the_teams = watch
    try:
        international.hold_worlds(
            NS(league=game.league, user_team=game.user_team), 2027,
            random.Random(1))
    finally:
        international._bond_the_teams = real

    def mean(values):
        return sum(values) / len(values)

    assert mean(seen[seen["gold"]]) >= 12
    assert all(0 < mean(seen[n]) < 12 for n in seen["rest"])


def _man(i, **bonds):
    return NS(id=i, full_name=f"Man {i}", relationships={
        int(k[1:]): v for k, v in bonds.items()})


def test_a_friend_draws_him_and_an_enemy_puts_him_off():
    club = NS(roster=[_man(1), _man(2)])
    pull, words = rs.who_he_knows(_man(9, _1=90), club)
    assert pull > 0.5 and "close to Man 1" in words
    pull, words = rs.who_he_knows(_man(9, _2=-80), club)
    assert pull < -0.5 and "Man 2" in words
    assert rs.who_he_knows(_man(9, _1=20), club) == (0.0, "")
    assert rs.who_he_knows(_man(9), club) == (0.0, "")


def test_friends_count_in_free_agency_and_trades(clubs, monkeypatch):
    import player_decision
    import trade_engine
    import ufa_consideration as ufa
    him, club = clubs[0].roster[0], clubs[1]
    friend = club.roster[0]
    monkeypatch.setattr(player_decision, "contract_appeal",
                        lambda *a, **k: (0.5, []))
    monkeypatch.setattr(trade_engine, "clause_of",
                        lambda p: ("NTC", "no-trade clause"))
    offer = {"team": club, "aav": 5_000_000, "years": 3}
    monkeypatch.setitem(him.relationships, friend.id, 0)
    plain = ufa._score_offer(him, offer, None, None)[0]
    monkeypatch.setitem(him.relationships, friend.id, 90)
    drawn, reasons = ufa._score_offer(him, offer, None, None)
    assert 0 < drawn - plain <= 0.05
    assert any(friend.full_name in r for r in reasons)

    def waives(bond):
        monkeypatch.setitem(him.relationships, friend.id, bond)
        return sum(trade_engine.will_waive_ntc(
            him, clubs[0], club, rng=random.Random(i))[0]
            for i in range(300))

    assert waives(95) > waives(0) > waives(-95)


def test_a_friend_helps_a_newcomer_settle(clubs, monkeypatch):
    import dressing_room as dr
    club = clubs[2]
    him, friend = club.roster[0], club.roster[1]
    monkeypatch.setitem(
        dr.ensure_dressing_room_fields(club)["arrivals"], dr._pid(him),
        {"gp_at_arrival": 0, "archetype": "", "how": "trade"})
    monkeypatch.setattr(dr, "clique_of", lambda *a, **k: None)
    monkeypatch.setattr(him, "relationships", {})
    alone = dr.integration_of(club, him)
    monkeypatch.setattr(him, "relationships", {friend.id: 90})
    assert dr.integration_of(club, him) > alone


def test_a_world_junior_squad_comes_home_closer():
    import prospect_accolades as pa
    juniors = [NS(
        id=i, full_name=f"Kid {i}", age=18, primary_position="CENTER",
        nationality=("Canada", "Sweden", "Finland", "Germany")[i % 4],
        prior_nhl_gp=[], reputation=10, leadership=50, controversy=10,
        potential_grade="B", overall_rating=lambda: 55,
        farm_season={"league": "OHL", "gp": 60, "games": 60, "g": 20 + i,
                     "goals": 20 + i, "a": 30, "assists": 30,
                     "points": 50 + i}) for i in range(20)]
    pa.roll_prospect_awards(
        NS(teams=[], get_all_players=lambda: juniors), "2026-27", "2027",
        rng=random.Random(3))
    gold = [p for p in juniors if "wjc_gold" in str(vars(p))]
    assert len(gold) == 3
    one, two = gold[:2]
    assert one.relationships[two.id] == 12
    strangers = [p for p in juniors if p.nationality != one.nationality]
    assert not any(p.id in one.relationships for p in strangers)
