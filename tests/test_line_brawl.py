# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""A line brawl happens on the ice, in every engine (Chris, 2027-01-02)."""
import collections
import random

import pytest

import line_brawl as lb
import reputation_system as rs
from fight_night import FightNight
from game_manager import GameManager

WILD = dict(composure=22, discipline=25, focus=45, aggressiveness=95,
            base_controversy=90)
CALM = dict(composure=95, discipline=95, focus=95, aggressiveness=20,
            base_controversy=2)


@pytest.fixture(scope="module")
def game():
    random.seed(15)
    gm = GameManager()
    gm._headless_sim = True
    gm.apply_startup_settings({
        "database_size": "Small", "fantasy_draft": False,
        "user_league": "NHL", "gm_name": "A"})
    gm.set_user_team("Calgary Flames")
    gm.setup_new_game()
    return gm


@pytest.fixture(scope="module")
def alberta(game):
    by = {t.team_name: t for t in game.league.teams}
    return by["Calgary Flames"], by["Edmonton Oilers"]


def split(team):
    nets = [p for p in team.roster
            if "GOAL" in str(p.primary_position).upper()]
    return [p for p in team.roster if p not in nets], nets[0]


def night(alberta, seed=1, goalies=None, feud=90):
    rivals = []
    rs.add_rivalry(rivals, *alberta, "team_team", feud, "heavy_hits", "x")
    sim = FightNight(*alberta, rivals, rng=random.Random(seed))
    home, away = (split(t)[0][:5] for t in alberta)
    sim._units = {alberta[0].team_name: home, alberta[1].team_name: away}
    for team, (_men, net) in zip(alberta, map(split, alberta)):
        for k, v in (goalies or CALM).items():
            setattr(net, k, v)
        sim.goalies[team.team_name] = net
    return sim, home, away


def test_men_go_for_the_man_they_want(alberta):
    hits = 0
    for seed in range(60):
        sim, home, away = night(alberta, seed)
        rs.add_rivalry(sim.rivalries, home[2], away[4], "player_player",
                       70, "heavy_hits", "x")
        pairs = lb.pair_up(sim, home, away)
        assert 2 <= len(pairs) <= 5
        assert len({p.id for pair in pairs for p in pair}) == 2 * len(pairs)
        hits += (home[2], away[4]) in pairs
    assert hits > 45


def test_the_battle_of_alberta(alberta):
    """Two wild goalies in a feud, some nights. Two calm ones, never."""
    def share(traits, feud=90):
        got = 0
        for seed in range(200):
            sim, *_ = night(alberta, seed, traits, feud)
            got += lb.goalies_go(sim, *sim.goalies.values())
        return got / 200
    assert .25 < share(WILD) < .60
    assert share(WILD, feud=0) < share(WILD)
    assert share(CALM) == 0


def test_it_costs_them_and_everybody_remembers(alberta):
    for seed in range(200):
        sim, home, away = night(alberta, seed, WILD)
        sim._run_brawl("a fight")
        if sim.brawl["goalies"]:
            break
    nets = list(sim.goalies.values())
    was = {p.id: (p.stats.penalties_in_minutes, int(p.stats.fights or 0))
           for p in home + away + nets}
    sim.home_score = 1
    sim.settle()
    for p in home + away:
        assert p.stats.penalties_in_minutes >= was[p.id][0] + 10
    for g in nets:
        assert g.stats.penalties_in_minutes == was[g.id][0] + 5
        assert g.stats.fights == was[g.id][1] + 1
    club = sim.rivalries[0]["incidents"]
    assert club[-1]["kind"] == "brawl" or any(
        i["kind"] == "brawl" for i in club)
    personal = [r for r in sim.rivalries if r["kind"] == "player_player"]
    assert len(personal) >= len(sim.brawl["pairs"]) + 1
    from bad_blood import untold
    told = " ".join(untold(sim.rivalries, *alberta))
    assert "Line brawl" in told and "met at centre ice" in told


def test_it_stays_as_rare_as_it_was(alberta, monkeypatch):
    """The meter decides, with the numbers that were agreed."""
    asked = []

    def chance(tension, **kw):
        asked.append((tension, kw))
        return 0.0
    monkeypatch.setattr(rs, "brawl_probability", chance)
    sim, home, away = night(alberta)
    sim.home_score, sim.period = 5, 3
    sim._book_fight_pair(home[0], alberta[0], away[0], alberta[1])
    assert sim.brawl is None and len(asked) == 1
    assert asked[0][0] == sim._live_tension() or asked[0][0] > 50
    assert asked[0][1]["blowout"] and asked[0][1]["period"] == 3


@pytest.mark.parametrize("engine", ["quick", "watch", "full"])
def test_every_engine_can_have_one(game, alberta, monkeypatch, engine):
    monkeypatch.setattr(rs, "brawl_probability", lambda *a, **k: 1.0)
    monkeypatch.setattr(rs, "fight_probability", lambda *a, **k: 12.0)
    monkeypatch.setattr(lb, "goalies_go", lambda *a: True)
    rivals = []
    if engine == "quick":
        import bulk_event_model as bm
        got = bm.simulate_bulk_game(*alberta, 3.0, 3.0, rivalries=rivals,
                                    rng=random.Random(2))
        brawl = got["night"].brawl
        rows = collections.Counter(e["type"] for e in got["events"])
        assert rows["fight"] > len(brawl["pairs"])
    elif engine == "watch":
        from spatial_hockey_engine import SpatialHockeySim
        sim = SpatialHockeySim(*alberta, seed=4, rivalries=rivals)
        sim.run()
        brawl = sim.fight_night.brawl
        assert any("LINE BRAWL" in str(x) for x in sim.game_log)
        assert sim.home_score != sim.away_score
    else:
        from simulation import GameSim
        sim = GameSim(*alberta, rivalries=rivals)
        for _ in range(40):
            if sim._brawl_happened:
                break
            sim._run_brawl("a test")
        brawl = sim.brawl
        assert any(r["kind"] == "player_player" for r in rivals)
    assert 2 <= len(brawl["pairs"]) <= 5 and brawl["goalies"]
