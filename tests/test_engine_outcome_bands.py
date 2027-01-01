"""What the engines produce, not only which constants they hold.

test_gamesim_pp_sog_guard and test_pd18_balance pin the dials; this plays
seeded games and measures goals, shots, the power play and the defence's
share of the scoring. The bands are the targets those files state, widened
by about three standard errors for the number of games played here.
"""
import contextlib
import io
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import qa_balance_proof as Q  # noqa: E402
import qa_sim_truth as ST  # noqa: E402


@pytest.fixture(scope="module")
def league():
    with contextlib.redirect_stdout(io.StringIO()):
        ST.init_all()


def _measure(engine, games):
    goals = shots = pp_goals = pp_chances = by_defence = by_all = 0
    with contextlib.redirect_stdout(io.StringIO()):
        for i, (home, away) in enumerate(Q.pairs_for(games)):
            res = ST.play_one((engine, i, home, away, None))
            assert not res.get("error"), res["error"]
            goals += sum(res["score"])
            for ts in res["ts"].values():
                shots += ts["shots_on_goal"]
                pp_goals += ts["power_play_goals"]
                pp_chances += ts["power_play_opportunities"]
            for rows in res["players"].values():
                for row in rows:
                    by_all += row["g"]
                    if "DEFENSE" in row["pos"]:
                        by_defence += row["g"]
    return {"goals": goals / 2 / games, "shots": shots / 2 / games,
            "pp": pp_goals / pp_chances, "defence": by_defence / by_all}


def _check(got, bands):
    for key, (low, high) in bands.items():
        assert low <= got[key] <= high, (key, got)


def test_bulk_games(league):
    _check(_measure("bulk", 250), {
        "goals": (2.65, 3.25), "shots": (27.0, 31.0),
        "pp": (0.155, 0.245), "defence": (0.145, 0.235)})


def test_quick_games(league):
    _check(_measure("quick", 60), {
        "goals": (2.45, 3.55), "shots": (24.5, 31.5),
        "pp": (0.13, 0.30), "defence": (0.12, 0.26)})
