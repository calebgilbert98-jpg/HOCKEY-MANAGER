# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""What is said after a game is about that game (Chris, 2027-01-02)."""
import datetime
import random
import re

import pytest

import locker_room as lr
import media_engine as me
from game_manager import GameManager

DAY = datetime.date(2026, 11, 20)


@pytest.fixture(scope="module")
def game():
    random.seed(13)
    gm = GameManager()
    gm._headless_sim = True
    gm.apply_startup_settings({
        "database_size": "Small", "fantasy_draft": False,
        "user_league": "NHL", "gm_name": "A"})
    gm.set_user_team("Toronto Maple Leafs")
    gm.setup_new_game()
    return gm


@pytest.fixture(scope="module")
def two(game):
    by = {t.team_name: t for t in game.league.teams}
    return by["Toronto Maple Leafs"], by["Montreal Canadiens"]


def goals(*rows):
    """(home?, scorer, period, seconds into the game)"""
    h = a = 0
    out = []
    for home, who, period, at in rows:
        h, a = h + bool(home), a + (not home)
        out.append({"type": "goal", "period": period, "timestamp": at,
                    "details": {"scorer_id": who.id, "strength": "EV"},
                    "home_score": h, "away_score": a})
    return out, (h, a)


def skaters(team):
    return [p for p in team.roster
            if "GOAL" not in str(p.primary_position).upper()]


def facts(two, rows, ot=False, stats=None, away=False):
    log, scores = goals(*rows)
    night = lr.read(log, stats, two[0], two[1], scores, ot)
    return lr.side(night, two[1] if away else two[0])


def said(player, f, team):
    return " ".join(q for _w, q in lr.moments(player, f, team))


def test_the_big_moments_are_read_off_the_goals(two):
    us, them = skaters(two[0]), skaters(two[1])
    f = facts(two, [(0, them[0], 1, 100), (0, them[1], 1, 300),
                    (1, us[0], 2, 1500), (1, us[1], 3, 3400),
                    (1, us[2], 4, 3650)], ot=True)
    assert f["won"] and f["down"] == 2 and f["winner"] == str(us[2].id)
    assert "Overtime winners" in said(us[2], f, two[0])
    assert f"{us[2].last_name} in overtime" in said(us[5], f, two[0])
    assert "Down two" in said(us[5], f, two[0])
    assert lr.hero(two[0], f) is us[2]
    other = facts(two, [(0, them[0], 1, 100), (0, them[1], 1, 300),
                        (1, us[0], 2, 1500), (1, us[1], 3, 3400),
                        (1, us[2], 4, 3650)], ot=True, away=True)
    words = said(them[3], other, two[1])
    assert "We were up two" in words and "We got a point" in words


def test_hat_tricks_shutouts_and_an_empty_night(two):
    us = skaters(two[0])
    goalie = next(p for p in two[0].roster if p not in us)
    f = facts(two, [(1, us[0], 1, 60), (1, us[0], 2, 1300),
                    (1, us[0], 3, 3000)])
    assert "keep the puck" in said(us[0], f, two[0])
    assert "shutout" in said(goalie, f, two[0])
    assert f"{us[0].last_name} had three" in said(us[4], f, two[0])
    lost = facts(two, [(1, us[0], 1, 60), (1, us[0], 2, 1300),
                       (1, us[0], 3, 3000)], away=True)
    assert "don't score" in said(skaters(two[1])[0], lost, two[1])


def test_nobody_celebrates_a_loss_or_a_power_play_that_did_nothing(two):
    us, them = skaters(two[0]), skaters(two[1])
    rows = [(0, them[0], 1, 60), (1, us[0], 2, 1300), (0, them[1], 3, 3000)]
    stats = {two[0].team_name: {"power_play_goals": 0,
                                "power_play_opportunities": 4},
             two[1].team_name: {"power_play_goals": 1,
                                "power_play_opportunities": 5}}
    f = facts(two, rows, stats=stats)
    rng = random.Random(2)
    for outcome in ("great", "bland", "awkward"):
        for _ in range(60):
            q = lr.stock(me._QUOTES, outcome, f, rng)
            assert not re.search(r"two points|(?<!from a )win\b|We won|paid off|"
                                 r"rewarded|went in\.", q), q
    won = facts(two, rows, stats=stats, away=True)
    for _ in range(300):
        q = lr.stock(me._QUOTES, "great", won, rng)
        assert "fans were" not in q             # he is on the road
        assert "every line" not in q.lower()    # two men scored
    assert lr.holds("The power play has gone quiet.", f)
    assert not lr.holds("The power play is clicking.", f)
    assert not lr.holds("There were some empty seats tonight.", f)


def test_when_the_goals_are_not_known_he_says_nothing_about_them(two):
    night = lr.read(None, None, two[0], two[1], (4, 3), False)
    f = lr.side(night, two[0])
    assert not f["known"] and lr.moments(two[0].roster[0], f, two[0]) == []
    assert lr.hero(two[0], f) is None


def test_every_engine_hands_over_the_goals(game, two):
    from simulation import GameSim
    from spatial_hockey_engine import SpatialHockeySim
    random.seed(4)
    _w, _l, scores, ot, _s = (list(game._simulate_game_lightweight(
        *two, preseason=True)) + [None] * 5)[:5]
    files = [(game._night_on_file(None, *two), scores, bool(ot))]
    for _ in range(3):
        full = GameSim(*two)
        full.simulate_game()
        files.append((game._night_on_file(full, *two),
                      (full.home_score, full.away_score), full.period > 3))
    watch = SpatialHockeySim(*two, seed=5, record_stats=False)
    watch.run()
    files.append((game._night_on_file(watch, *two),
                  (watch.home_score, watch.away_score), watch.period > 3))
    for filed, score, extra in files:
        night = lr.read(filed["log"], filed["team_stats"], *two, score, extra)
        assert night["whole"], (score, len(night["goals"]))
        men = {str(p.id) for t in two for p in t.roster}
        assert all(g["who"] in men for g in night["goals"])
        assert lr.side(night, two[0])["pp"] is not None


def test_what_he_says_can_start_something(game, two):
    from reputation_system import (INCIDENT_WEIGHTS, record_game_incident,
                                   rivalry_between)
    me_, him = skaters(two[0])[0], skaters(two[1])[0]
    calm = dict(composure=95, discipline=95, focus=92, aggressiveness=25,
                base_controversy=3, confidence=55, flair=45)
    hot = dict(composure=25, discipline=30, focus=50, aggressiveness=92,
               base_controversy=85, confidence=95, flair=90)
    fired = {}
    for label, traits in (("calm", calm), ("hot", hot)):
        for k, v in traits.items():
            setattr(me_, k, v)
        fired[label] = 0
        for seed in range(40):
            rivals = []
            record_game_incident(rivals, two[1], two[0], "taunt",
                                 f"{him.full_name} scored and let the "
                                 "Toronto Maple Leafs hear about it")
            day = rivals[0]["incidents"][-1]["date"]
            out = lr.words_about(me_, two[0], two[1], rivals, day,
                                 random.Random(seed))
            assert out["about"] is him
            fired[label] += out["fired"]
            kinds = [i["kind"] for i in rivals[0]["incidents"]]
            assert ("player_comments" in kinds) == out["fired"]
            if out["fired"]:
                assert him.last_name in out["quote"]
                assert rivalry_between(rivals, me_, him, "player_player")
    assert fired["hot"] > 25 > 8 > fired["calm"]
    assert INCIDENT_WEIGHTS["player_comments"] > 0
    assert lr.words_about(me_, two[0], two[1], [], DAY,
                          random.Random(1)) is None     # nothing there


def test_covered_games_only_say_what_happened(game, two):
    us, them = skaters(two[0]), skaters(two[1])
    log, scores = goals((0, them[0], 1, 60), (0, them[1], 2, 1300),
                        (1, us[0], 3, 3000))
    quotes = []
    for seed in range(150):
        events = me.cover_game(
            game.league, two[0], two[1], two[1], two[0], scores, False, DAY,
            rng=random.Random(seed), log=log, team_stats={})
        quotes += [e for e in events if e["kind"] == "quote"]
    assert len(quotes) > 60
    for e in quotes:
        if e["result"] == "loss":
            assert "two points" not in e["quote"]
            assert "win" not in e["quote"].split() or "trade" in e["quote"] \
                or "don't win" in e["quote"] or "than from" in e["quote"]
