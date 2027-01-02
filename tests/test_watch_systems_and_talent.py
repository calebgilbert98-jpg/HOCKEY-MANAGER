"""A watched game has to show the club's system and its players' skill."""
import os
import random
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from spatial_fixtures import T  # noqa: E402

import positional_rules as pr  # noqa: E402
from spatial_hockey_engine import SpatialHockeySim  # noqa: E402

ROLES = ("LW", "C", "RW", "LD", "RD")


def men(spots, side="us", first=0):
    return [NS(pid=first + i, role=r, x=x, y=y, vx=0.0, vy=0.0, player=None,
               side=side) for i, (r, (x, y)) in enumerate(zip(ROLES, spots))]


def plan(systems, puck_x, skaters, opps=(), age=1.0, **sit):
    return pr.plan_team(1, skaters, pr.PuckView(
        x=puck_x, y=10.0, possession="them", possession_age=age),
        systems=systems, situation=pr.Situation(**sit), opponents=opps)


BACK = men([(-5, 25), (0, 5), (-5, -25), (-25, 12), (-30, -10)])
CAUGHT = men([(40, 25), (50, 5), (45, -25), (-25, 12), (-30, -10)])


def test_the_trap_sets_up_as_soon_as_four_men_are_back():
    trap = plan({"neutral_zone": "nz_trap_131"}, 15, BACK)
    assert sum(a.job.startswith("wall_")
               for a in trap.assignments.values()) == 3
    caught = plan({"neutral_zone": "nz_trap_131"}, 15, CAUGHT)
    assert caught.phase == "backcheck"
    assert plan({}, 15, BACK).phase == "backcheck"


def test_a_trap_club_sends_one_man_and_keeps_four_in_the_middle():
    def deep(systems):
        p = plan(systems, 80, BACK, age=5.0)
        return sum(a.u > 25 for a in p.assignments.values())
    assert deep({"neutral_zone": "nz_trap_131"}) == 1
    assert deep({}) >= 3
    # A club that swarms forechecks that way whatever it does at centre.
    assert deep({"neutral_zone": "nz_trap_131",
                 "forecheck": "forecheck_212_swarm"}) >= 4


def test_a_defenceman_covers_the_stretch_man():
    opps = men([(5, -24), (60, 5), (70, 25), (80, 12), (82, -10)], "them", 10)
    p = plan({}, 80, BACK, opps, age=5.0)
    cover = [a for a in p.assignments.values() if a.job == "stretch_cover"]
    assert len(cover) == 1 and cover[0].u < 5 and cover[0].role in ("LD", "RD")


def sim(**kw):
    return SpatialHockeySim(T("Home", 1, kw.get("tactics")), T("Away", 100),
                            seed=3, preseason=True)


def test_good_hands_put_the_pass_on_the_tape():
    s = sim()
    c = next(a for a in s.on_ice("home"))
    c.x, c.y, c.oop_factor = -60.0, 0.0, 1.0

    def miss(skill):
        for k in ("passing", "vision"):
            setattr(c.player, k, skill)
        s.rng_streams["puck"] = random.Random(1)
        pts = [s._pass_error(c, None, (-5.0, 20.0)) for _ in range(300)]
        return sum(abs(x + 5) + abs(y - 20) for x, y in pts) / 300
    assert miss(60) > 1.8 * miss(95)


def test_the_trap_needs_the_right_players():
    s = sim(tactics={"neutral_zone": "nz_trap_131"})
    s._plans["home"] = NS(phase="neutral_defend")
    c = s.on_ice("away")[0]
    d = s._dir("away")
    c.x = -8.0 * d
    wall = s.on_ice("home")
    for a in wall:
        a.x = 6.0 * d

    def grip(v):
        for a in wall:
            a.player.defensive_positioning = a.player.anticipation = v
        return s._trap_grip(c)
    assert grip(85) > 1.25 > 1.0 > grip(60) > 0
    # Chasing the game in the third, a trap club has to open up.
    s.period, s.away_score = 3, s.home_score + 1
    assert grip(85) == 0


def test_a_normal_club_gets_no_trap():
    s = sim()
    s._plans["home"] = NS(phase="neutral_defend")
    assert s._trap_grip(s.on_ice("away")[0]) == 0
