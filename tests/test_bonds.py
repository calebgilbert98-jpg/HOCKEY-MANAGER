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
