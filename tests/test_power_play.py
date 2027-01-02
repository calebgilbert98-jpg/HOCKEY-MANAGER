# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""A power play is the men, the setup and the night (Chris, 2027-01-02)."""
import random
import statistics

import pytest

import power_play as pp
import tactics
from dressing_room import ensure_dressing_room_fields
from game_manager import GameManager


@pytest.fixture(scope="module")
def game():
    random.seed(6)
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


def test_the_league_stays_level(clubs):
    both = [pp.edge(t, home) for t in clubs for home in (True, False)]
    assert 0.98 < statistics.mean(both) < 1.02
    assert min(both) >= 1 - pp.MOST and max(both) <= 1 + pp.MOST


def test_the_best_setup_is_not_the_same_for_every_club(clubs):
    best = {max(f, key=f.get) for f in map(pp.fits, clubs)}
    assert len(best) >= 4
    for setup in pp.PLACES:
        usual = statistics.mean(pp.fits(t)[setup] for t in clubs)
        assert abs(usual) < .025, setup     # no setup is simply the best


def test_choosing_for_your_men_matters(clubs):
    gaps = [max(f.values()) - min(f.values()) for f in map(pp.fits, clubs)]
    assert .05 < statistics.mean(gaps) < .16


def test_everything_about_the_night_counts(game):
    team = game.user_team
    men = pp.first_unit(team)
    assert len(men) == 5
    was = [(p.morale, p.composure, dict(p.relationships)) for p in men]
    room = ensure_dressing_room_fields(team)
    kept = {k: room.pop(k, None) for k in ("pp_log", "pp_unit")}
    usual = pp.edge(team, True)
    try:
        assert pp.edge(team, False) < usual                     # home ice
        for p in men:
            p.morale = 20
        assert pp.edge(team, True) < usual                      # morale
        for p, old in zip(men, was):
            p.morale = old[0]
        room["pp_log"] = [[2, 4]] * 8
        hot = pp.edge(team, True)
        room["pp_log"] = [[0, 4]] * 8
        assert pp.edge(team, True) < usual < hot                # form
        room.pop("pp_log")
        for p in men:
            p.relationships.update({q.id: -60 for q in men if q is not p})
        assert pp.edge(team, True) < usual                      # chemistry
        for p, old in zip(men, was):
            p.relationships = old[2]
        known = getattr(team, "tactics_familiarity", 85)
        team.tactics_familiarity = 30
        assert pp.edge(team, True) < usual                      # the system
        team.tactics_familiarity = known
        for p in men:
            p.composure = 20
        assert pp.edge(team, True) < usual                      # nerve
    finally:
        for p, old in zip(men, was):
            p.morale, p.composure, p.relationships = old
        room.update({k: v for k, v in kept.items() if v is not None})


def test_it_remembers_the_last_ten_games_and_who_played_them(clubs):
    team = clubs[3]
    room = ensure_dressing_room_fields(team)
    room.pop("pp_log", None)
    room.pop("pp_unit", None)
    for n in range(14):
        pp.remember(team, 1, 3)
    room = team.dressing_room
    assert len(room["pp_log"]) == 10 and room["pp_unit"]["games"] == 14
    men = pp.first_unit(team)
    for p in men[:3]:
        p.is_injured = True
    pp.remember(team, 0, 3)
    assert room["pp_unit"]["games"] == 1    # a new five
    for p in men[:3]:
        p.is_injured = False


def test_every_engine_asks(game, clubs, monkeypatch):
    import bulk_event_model
    from simulation import GameSim
    from spatial_hockey_engine import SpatialHockeySim
    asked = []

    def tonight(home, away):
        asked.append((home, away))
        return {"home": 1.1, "away": 0.9}
    monkeypatch.setattr(pp, "tonight", tonight)
    a, b = clubs[:2]
    bulk_event_model.simulate_bulk_game(a, b, 3.0, 3.0, rng=random.Random(1))
    assert asked.pop() == (a, b)
    full = GameSim(a, b)
    assert full._power_play_edge(a) == 1.1 and full._power_play_edge(b) == .9
    plan = tactics.matchup_modifiers(a, b)
    watch = SpatialHockeySim(a, b, seed=1, record_stats=False)
    assert watch._pp_edge("home") == pytest.approx(1.1 * plan["home_pp"])
