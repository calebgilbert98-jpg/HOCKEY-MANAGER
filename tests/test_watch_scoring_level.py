"""Watched games score like the other two engines (gates G10, G12).

Watch once put 45 shots a team on net and about four goals: a shot
covers ten feet a step and was only compared with defenders where it
landed, so it jumped over the men in the lane and almost nothing was
blocked.

Run: python -m pytest tests/test_watch_scoring_level.py -q
"""
import contextlib
import io
import os
import random
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from spatial_hockey_engine import SpatialHockeySim  # noqa: E402


@pytest.fixture(scope="module")
def nhl():
    random.seed(11)
    with contextlib.redirect_stdout(io.StringIO()):
        from game_manager import GameManager
        gm = GameManager()
        gm._headless_sim = True
        gm.apply_startup_settings({
            "database_size": "Small", "fantasy_draft": False,
            "user_league": "NHL", "gm_name": "W"})
        gm.set_user_team("Detroit Red Wings")
        gm.setup_new_game()
    return [t for t in gm.league.teams
            if t.league_name == "National Hockey League"]


def test_a_night_looks_like_the_nhl(nhl):
    """Per team, 30 games. Wide bands: this catches an engine that has
    drifted, not a lucky week. The targets are 30 shots and 3.0 goals."""
    games = 30
    total = {}
    for seed in range(games):
        random.seed(seed)
        sim = SpatialHockeySim(*random.sample(nhl, 2), seed=seed,
                               record_stats=False)
        sim.run()
        for row in sim.game_stats.values():
            for key in ("goals", "shots_on_goal", "blocked_shots_by",
                        "missed_shots"):
                total[key] = total.get(key, 0) + row.get(key, 0)
    per = {k: v / games / 2 for k, v in total.items()}
    assert 26 < per["shots_on_goal"] < 35, per
    assert 11 < per["blocked_shots_by"] < 18, per
    assert 2.4 < per["goals"] < 3.6, per


def test_a_man_in_the_lane_can_block_it(nhl):
    """Wherever he stands on the shot's path, not only where a step ends."""
    blocked = {}
    for spot in range(40, 84, 4):
        hits = 0
        for seed in range(40):
            sim = SpatialHockeySim(nhl[0], nhl[1], seed=seed,
                                   record_stats=False)
            shooter = sim.on_ice("home")[0]
            guard = sim.on_ice("away")[0]
            for man in sim.on_ice("home") + sim.on_ice("away"):
                man.x, man.y = -60.0, 30.0
            way = sim._dir("home")
            shooter.x, shooter.y = way * 30.0, 0.0
            guard.x, guard.y = way * float(spot), 0.0
            sim.puck_x, sim.puck_y = shooter.x, shooter.y
            sim.carrier = None
            sim._stoppage_t = 0.0
            sim._shoot(shooter)
            while sim._flight is not None:
                sim._move_puck(sim.DT)
            hits += sim.game_stats[guard.pid]["blocked_shots_by"]
        blocked[spot] = hits / 40
    assert min(blocked.values()) > 0.4, blocked
