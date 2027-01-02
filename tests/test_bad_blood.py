# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Pests, showmen and hot heads (Chris, 2027-01-02)."""
import random
from types import SimpleNamespace as NS

import pytest

import bad_blood as bb
from fight_night import FightNight

CALM = dict(composure=92, discipline=90, focus=90, aggressiveness=35,
            base_controversy=5, teamwork=60, leadership=60)
HOT = dict(composure=28, discipline=32, focus=52, aggressiveness=88,
           base_controversy=75, teamwork=40, leadership=50)
STAR_PEST = dict(confidence=95, flair=92, base_controversy=85,
                 discipline=35, aggressiveness=85, composure=60,
                 archetype="Grinder", selfishness=70)


def man(name, team, **kw):
    traits = dict(confidence=70, flair=65, selfishness=45, teamwork=70,
                  leadership=70, discipline=70, composure=65, focus=70,
                  aggressiveness=50, base_controversy=25, archetype="",
                  controversy=25, strength=70, determination=70,
                  primary_position="LW", condition=100, morale=70,
                  hitting_tendency=50, checking=60)
    traits.update(kw)
    return NS(id=name, full_name=name, team_name=team, relationships={},
              overall_rating=lambda: 80, is_injured=False, **traits)


def game(foes=CALM, scorer=STAR_PEST, rivalries=None, seed=1, **kw):
    """Away man in the home building; the home men are ``foes``."""
    home = NS(team_name="H", roster=[man(f"h{n}", "H", **foes)
                                     for n in range(5)], head_coach=None)
    away = NS(team_name="A", roster=[man("villain", "A", **scorer)] + [
        man(f"a{n}", "A") for n in range(4)], head_coach=None)
    sim = FightNight(home, away, [] if rivalries is None else rivalries,
                     rng=random.Random(seed), **kw)
    return sim, home, away


def feud(by="villain"):
    return [{"kind": "team_team", "a": ("team", "A"), "b": ("team", "H"),
             "a_name": "A", "b_name": "H", "intensity": 50, "grudge": 50,
             "career_cost": 0, "origin": "heavy_hits", "story": "",
             "date": "2026-10-01", "incidents": [], "paybacks": [{
                 "by": "A", "against": "H", "hitter_id": by,
                 "victim_id": "h9", "hitter": by, "victim": "Their Star",
                 "intent": .8}]}]


def comeback(sim, home, away):
    """Down 0-2, he makes it 3-2 late. Returns what the last one did."""
    sim.period, sim.clock = 2, 600.0
    sim.home_score, sim.away_score = 2, 1
    bb._moment(sim, away)
    sim.home_score, sim.away_score, sim.period = 2, 3, 3
    sim.clock = 90.0
    return sim.scored(away.roster[0], away, home.roster)


def many(n=60, **kw):
    out = []
    for seed in range(n):
        sim, home, away = game(seed=seed, **{
            k: (v() if callable(v) else v) for k, v in kw.items()})
        out.append((comeback(sim, home, away), sim, home, away))
    return out


def test_confidence_makes_the_pest():
    sure, shy = (man("x", "A", **{**STAR_PEST, "confidence": c})
                 for c in (95, 45))
    assert bb.pest(sure) > bb.pest(shy) + .1
    assert bb.pest(man("x", "A", **CALM)) < .1 < .5 < bb.pest(sure)
    assert bb.showman(sure) > bb.showman(man("x", "A", confidence=50,
                                             flair=45)) + .4


def test_hot_heads_and_calm_men_are_told_apart():
    assert bb.hot_head(man("x", "H", **HOT)) > .9
    assert bb.hot_head(man("x", "H", **CALM)) < .1


def test_joy_is_not_an_insult():
    """Strangers, no history: he can enjoy a comeback winner."""
    runs = many(foes=HOT)
    assert any(r["big"] for r, *_ in runs)
    for r, sim, *_ in runs:
        if not r.get("talks"):
            assert r["heat"] == 0


def test_the_man_who_hurt_their_star_gets_a_hot_club_going():
    hot = many(foes=HOT, rivalries=feud)
    calm = many(foes=CALM, rivalries=feud)
    other = many(foes=HOT, rivalries=lambda: feud("a1"))

    def heat(runs):
        return sum(r["heat"] for r, *_ in runs) / len(runs)
    assert heat(hot) > 1.8 * heat(calm) > 0     # who has to watch it
    assert heat(hot) > 1.5 * heat(other)        # and who it was


def test_a_quiet_man_just_scores():
    quiet = dict(confidence=55, flair=40, base_controversy=5, discipline=90,
                 aggressiveness=30)
    loud = sum(r["big"] for r, *_ in many(rivalries=feud, foes=HOT))
    assert sum(r["big"] for r, *_ in many(
        rivalries=feud, foes=HOT, scorer=quiet)) < loud / 4


def _after(win, foes=HOT):
    left = []
    for r, sim, home, away in many(foes=foes, rivalries=feud):
        sim.home_score, sim.away_score = (2, 3) if win else (4, 3)
        bb.settle(sim)
        kinds = [i["kind"] for i in sim.rivalries[0]["incidents"]]
        left.append((kinds, sim))
    return left


def test_it_is_remembered_next_game_unless_they_won_it_back():
    from reputation_system import INCIDENT_WEIGHTS
    won = _after(True)
    assert sum("taunt" in k for k, _ in won) > 15
    assert not any(k for k, _ in _after(False))
    assert INCIDENT_WEIGHTS["taunt"] > INCIDENT_WEIGHTS["celebration"]
    assert sum(bool(k) for k, _ in _after(True, CALM)) < sum(
        bool(k) for k, _ in won)
    kinds, sim = next(x for x in won if x[0])
    assert any(r["kind"] == "player_player" for r in sim.rivalries)
    home, away = sim.home_team, sim.away_team
    told = bb.untold(sim.rivalries, home, away)
    assert told and "villain" in told[0] and "Their Star" in told[0]
    assert bb.untold(sim.rivalries, home, away) == []
    bb.settle(sim)                              # once
    assert len(sim.rivalries[0]["incidents"]) == len(kinds)


def test_an_exhibition_or_an_unfinished_game_leaves_no_trace():
    for r, sim, *_ in many(foes=HOT, rivalries=feud):
        assert sim.rivalries[0]["incidents"] == []
    for r, *_ in many(foes=HOT, rivalries=feud, live=False):
        assert not r["big"]


def test_a_chirp_lands_on_the_hot_head_not_the_calm_man():
    def bites(foes):
        n = 0
        for seed in range(80):
            sim, home, away = game(foes=foes, seed=seed)
            for _ in range(60):
                bb.chirp(sim, 20.0, home.roster, [away.roster[0]])
            n += bool(getattr(sim, "_under_skin", None))
        return n
    assert bites(HOT) > 3 * max(1, bites(CALM))


def test_under_his_skin_costs_him_and_wears_off():
    import attribute_composites as ac
    sim, home, away = game(foes=HOT)
    victim, villain = home.roster[0], away.roster[0]
    before = ac.circumstance_shift(victim, "discipline", sim=sim, energy=100)
    bb.rattle(sim, victim, villain, .8)
    assert ac.circumstance_shift(
        victim, "discipline", sim=sim, energy=100) < before - 1
    assert bb.rattled(sim, victim, by=villain) == pytest.approx(.8)
    assert bb.rattled(sim, victim, by=away.roster[1]) == 0
    sim.period, sim.clock = 2, 600.0
    assert bb.rattled(sim, victim) == 0
