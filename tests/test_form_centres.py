"""Form means something: an ordinary scorer's is ordinary, not ice cold."""
import math
import os
import random
import statistics
import sys
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import mesh_system  # noqa: E402


def _man(overall, spot="C"):
    return NS(overall_rating=lambda: overall, age=29, games_played=400,
              primary_position=NS(name=spot, value=spot), morale=70,
              full_name="A Man", mesh_form=0.0)


def _season(player, pace, rng):
    forms = []
    for _ in range(82):
        u, k, p = rng.random(), 0, math.exp(-pace)
        total = p
        while u > total:
            k += 1
            p *= pace / k
            total += p
        mesh_system.record_performance(player, k, 0)
        forms.append(player.mesh_form)
    return statistics.mean(forms[10:])


# points a game seen in careers at three goals a team
@pytest.mark.parametrize("overall,spot,pace", [
    (66, "C", 0.30), (77, "LW", 0.50), (84, "RW", 0.70), (92, "C", 1.0),
    (68, "LD", 0.25), (84, "RD", 0.52)])
def test_scoring_at_the_usual_pace_is_average_form(overall, spot, pace):
    rng = random.Random(3)
    mean = statistics.mean(
        _season(_man(overall, spot), pace, rng) for _ in range(40))
    assert -0.3 < mean < 0.15


def test_form_still_tells_hot_from_cold():
    rng = random.Random(4)
    hot = statistics.mean(_season(_man(80), 1.1, rng) for _ in range(20))
    cold = statistics.mean(_season(_man(80), 0.15, rng) for _ in range(20))
    assert hot > 0.3 and cold < -0.5
