"""Lane I guards: ChatGPT code-report findings, verified then fixed.

1. Truncated tied spatial game must never shootout/finalize.
2. Every watch entry point routes to SpatialHockeySim (authoritative
   when watched); the legacy viewer path no longer uses GameSim.
4. README version matches VERSION.
"""
import os
import re

import pytest
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

from spatial_hockey_engine import SpatialHockeySim  # noqa: E402
from test_watched_injuries import T  # noqa: E402


def _sim(seed=1, **kw):
    kw.setdefault("record_stats", False)
    return SpatialHockeySim(T("Home", 0), T("Away", 100), seed=seed, **kw)


def test_truncated_tied_game_is_not_final_and_no_shootout():
    sim = _sim()
    result = sim.run_game(max_t=10.0)  # 10 game-seconds in, tied
    assert result["final"] is False
    assert result["truncated"] is True
    assert sim.done is False
    assert sim.period < 5
    assert sim._so_winner is None
    assert sim.home_score == sim.away_score
    assert not any(e.get("type") == "shootout_attempt"
                   for e in sim.event_log)


def test_truncated_game_resumes_and_completes_properly():
    sim = _sim(seed=3)
    assert sim.run_game(max_t=10.0)["final"] is False
    result = sim.run_game()  # resume: full regulation/OT(/SO)
    assert result["final"] is True
    assert sim.done is True
    assert sim.home_score != sim.away_score


def test_truncated_non_tied_game_is_not_final():
    sim = _sim()
    sim.period, sim.clock = 3, 600.0
    sim.home_score, sim.away_score = 3, 2
    sim.done = True  # hand-set, as probes do: must not force final
    result = sim.run_game(max_t=0)
    assert result["final"] is False
    assert sim.is_complete() is False


def test_ot_expired_tied_game_shootouts_and_is_final():
    sim = _sim()
    sim.period, sim.clock = 4, 0.0
    sim.home_score = sim.away_score = 2
    result = sim.run_game(max_t=0)
    assert result["final"] is True
    assert sim.period == 5
    assert sim._so_winner in ("home", "away")
    assert sim.home_score != sim.away_score


def test_playoff_tied_ot_is_not_complete_no_shootout():
    sim = _sim(is_playoff=True)
    sim.period, sim.clock = 4, 0.0
    sim.home_score = sim.away_score = 2
    assert sim.is_complete() is False
    assert sim.run_game(max_t=0)["final"] is False
    assert sim._so_winner is None


def test_run_refuses_incomplete_game():
    sim = _sim()
    sim.period, sim.clock = 2, 900.0
    assert sim._finalize_if_complete() is False
    assert sim.done is False
    whole = sim.run_game
    sim.run_game = lambda: whole(max_t=0)  # cut off before the end
    with pytest.raises(RuntimeError):
        sim.run()


def _read(rel):
    with open(os.path.join(ROOT, rel), errors="ignore") as fh:
        return fh.read()


def test_watch_entry_points_route_to_spatial():
    watch = _read("native_ui/screens/watch.py")
    assert "from spatial_hockey_engine import SpatialHockeySim" in watch
    assert "SpatialHockeySim as GameSim" not in watch
    assert "from simulation import" not in watch
    # Schedule + inbox watch buttons navigate to the watch screen,
    # they do not instantiate an engine themselves.
    for rel in ("native_ui/screens/schedule.py",
                "native_ui/screens/inbox.py"):
        src = _read(rel)
        assert 'navigate_to("watch")' in src, rel
        assert "SpatialHockeySim(" not in src, rel
    # schedule.py's one GameSim( is the headless missed-game
    # "Simulate Game" path (_run_missed_sim), not a watched game.
    sched = _read("native_ui/screens/schedule.py")
    assert sched.count("GameSim(") == 1
    assert sched.index("def _run_missed_sim") < sched.index("GameSim(")
    assert "GameSim(" not in _read("native_ui/screens/inbox.py")
    # Legacy viewer entry point: spatial, no GameSim fallback.
    gm = _read("game_manager.py")
    fn = gm[gm.index("def launch_game_viewer_with_sim"):]
    fn = fn[:fn.index("\ndef clamp(")]
    assert "SpatialHockeySim" in fn
    assert "from simulation import" not in fn
    assert "GameSim(" not in fn
    # No other native UI module instantiates the bulk engine.
    for dirpath, _dirs, files in os.walk(os.path.join(ROOT, "native_ui")):
        for name in files:
            if name.endswith(".py") and name != "schedule.py":
                src = _read(os.path.relpath(
                    os.path.join(dirpath, name), ROOT))
                assert not re.search(r"\bGameSim\(", src), name


def test_readme_version_matches_version_file():
    version = _read("VERSION").strip()
    readme = _read("README.md")
    assert f"**Version:** {version}" in readme
