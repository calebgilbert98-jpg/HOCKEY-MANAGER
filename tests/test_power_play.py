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


def test_every_setup_has_its_own_shape_on_the_ice():
    from types import SimpleNamespace as NS

    from positional_rules import _pp_spots
    shapes = {}
    for setup in pp.PLACES:
        for s in (1, -1):
            spots = _pp_spots(NS(pp=setup), s, 65.0, s * 20.0)
            assert len(spots) == 5 and len({x[0] for x in spots}) == 5
            places = [(x[1], x[2]) for x in spots]
            assert all(28 < u < 89 and abs(v) < 40 for u, v in places), setup
            assert min(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** .5
                       for i, a in enumerate(places)
                       for b in places[:i]) > 8, setup   # no two in one spot
        shapes[setup] = tuple(sorted(places))
    assert len(set(shapes.values())) == len(pp.PLACES)


def test_the_tactics_page_shows_results_and_never_the_answer(clubs):
    """Chris, 2027-01-02: it is up to the coach, the user and the other
    GMs to figure out what works."""
    from native_ui.screens.tactics import power_play_lines
    team = clubs[5]
    ensure_dressing_room_fields(team)
    for k in ("pp_log", "pp_tried", "pp_change"):
        team.dressing_room.pop(k, None)
    assert "No games" in power_play_lines(team)[1]
    for _ in range(4):
        pp.remember(team, 1, 4)
    text = " ".join(power_play_lines(team))
    assert "4 for 16" in text and "25%" in text
    for word in ("suit", "get along", "average club", "+", "Calm"):
        assert word not in text


@pytest.fixture()
def club(clubs):
    team = clubs[7]
    room = ensure_dressing_room_fields(team)
    for k in list(room):
        if k.startswith("pp_"):
            room.pop(k)
    team.tactics_control = "coach"
    tactics.ensure_team_tactics(team)
    return team


def _played(team, goals, chances, coach):
    setup = tactics.team_tactics(team)["pp"]
    team.dressing_room["pp_tried"] = {setup: [goals, chances]}
    team.dressing_room["pp_coach"] = coach
    return setup


def test_a_coach_changes_what_fails_and_keeps_what_works(club):
    me = str(tactics._coach_for(club).id)
    now = _played(club, 12, 45, me)
    rng = random.Random(3)
    assert not any(pp.coach_decides(club, rng) for _ in range(60))
    _played(club, 1, 12, me)        # too early to tell
    assert not any(pp.coach_decides(club, rng) for _ in range(60))
    _played(club, 3, 45, me)
    new = next(filter(None, (pp.coach_decides(club, rng)
                             for _ in range(60))))
    assert new != now and tactics.team_tactics(club)["pp"] == new
    assert club.dressing_room["pp_change"]["new_coach"] is False


def test_a_new_coach_changes_a_failing_setup_even_if_it_suits_them(club):
    suits = pp.fits(club)
    best = max(suits, key=suits.get)
    switched = 0
    for seed in range(40):
        club.tactics["pp"] = best
        _played(club, 3, 30, "the man they fired")
        new = pp.coach_decides(club, random.Random(seed))
        switched += bool(new)
        assert new != best
    assert switched >= 28


def test_coaches_guess_so_they_do_not_all_find_the_answer(club):
    coach = tactics._coach_for(club)
    picks = {pp._next_setup(club, coach, "umbrella", random.Random(n))
             for n in range(40)}
    assert len(picks) >= 3


def test_your_whiteboard_stays_yours(club):
    club.tactics_control = "gm"
    _played(club, 0, 60, "somebody else")
    assert not any(pp.coach_decides(club, random.Random(n))
                   for n in range(50))
    club.tactics_control = "coach"
