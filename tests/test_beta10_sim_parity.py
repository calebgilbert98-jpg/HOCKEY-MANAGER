#!/usr/bin/env python3
"""Beta10 LaneB sim-parity regression guards.

Mechanisms measured in qa_beta10_laneB/REPORT.md:
- HF (watched) decision logic tuned per coarse tick must run on event
  ticks, not per 1s tick (line changes/situational/controversy).
- line_change_timer is game seconds and resets on change.
- On-ice cache key includes the shift unit.
- Battle-roll damp compressed one more step (possession monopoly).
- Personal grade clamp bounds scale with goalie quality (elite
  goalies were clamp-absorbed to ~0 effect).
- Worn condition seeds game energy materially short.
- Lightweight assists are per-goal (no self-assist).

Run directly: python3 tests/test_beta10_sim_parity.py
"""
import inspect
import os
import random
import statistics as st
import sys
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import simulation
from simulation import GameSim


def main():
    fails = []

    def chk(name, cond):
        print(("PASS " if cond else "FAIL ") + name)
        if not cond:
            fails.append(name)

    # HF event-tick gating
    src = inspect.getsource(GameSim._simulate_period)
    chk("HF line changes gated to event ticks",
        "_should_change_lines() if _resolve_event" in src)
    chk("HF situational gated to event ticks",
        "if _resolve_event:\n                self._analyze_situational_context()" in src)
    chk("event cadence computed before decisions",
        src.index("_resolve_event = True") < src.index("_analyze_situational_context"))

    # line timer seconds + reset
    should_src = inspect.getsource(GameSim._should_change_lines)
    chk("line timer accumulates tick seconds",
        "_last_tick_seconds" in should_src)
    chk("line timer resets on change",
        should_src.count("self.line_change_timer = 0") >= 2)

    # on-ice cache key includes shift unit
    shift = SimpleNamespace(f_line=1, d_pair=1, pp_unit=1, pk_unit=1)
    club = SimpleNamespace(team_name="Home", lineup={})
    sim = object.__new__(GameSim)
    sim.__dict__.update(
        home_team=club, _shift_states={"Home": shift}, _misconduct_bench=[],
        home_penalties=[], away_penalties=[], period=1, clock=600.0,
        home_score=0, away_score=0, _on_ice_cache={})
    key, cache, hit, _ = sim._on_ice_cache_lookup(club, True)
    cache[key] = ["line 1"]
    chk("same shift unit hits the on-ice cache",
        sim._on_ice_cache_lookup(club, True)[2] == ["line 1"])
    misses = []
    for field in ("f_line", "d_pair", "pp_unit", "pk_unit"):
        setattr(shift, field, 2)
        misses.append(sim._on_ice_cache_lookup(club, True)[2] is None)
        setattr(shift, field, 1)
    chk("another shift unit misses the on-ice cache", all(misses))

    # battle damp step
    random.seed(20261226)
    strong = [GameSim._battle_roll(249.0, 225.0, 10, 0.32)
              for _ in range(4000)]
    random.seed(20261226)
    average = [GameSim._battle_roll(225.0, 225.0, 10, 0.32)
               for _ in range(4000)]
    gap = st.mean(strong) - st.mean(average)
    chk(f"battle roll +24 gap compressed (mean gap {gap:.2f})",
        6.0 < gap < 9.5)
    # Beta11 laneB superseded the damp values (0.32/0.45 ->
    # 0.22/0.38, monopoly slope); guard lives in
    # tests/test_beta11_sim_parity.py now.
    chk("battle damp call sites at beta11 values",
        "_battle_margin" in inspect.getsource(simulation)
        and "intercept=-5.4" in inspect.getsource(simulation))

    # goalie clamp factor
    from mesh_system import goalie_clamp_factor
    def goalie(v):
        return SimpleNamespace(goaltending=v, reflexes=v, positioning=v,
                               rebound_control=v, composure=v,
                               anticipation=v)
    chk("average goalie clamp factor ~1",
        abs(goalie_clamp_factor(goalie(81.6)) - 1.0) < 0.01)
    chk("elite goalie lowers bounds",
        goalie_clamp_factor(goalie(95)) < 0.92)
    chk("weak goalie raises bounds",
        goalie_clamp_factor(goalie(30)) > 1.30)
    chk("missing goalie factor 1", goalie_clamp_factor(None) == 1.0)
    chk("GameSim applies goalie clamp factor",
        "goalie_clamp_factor" in inspect.getsource(simulation))
    import quick_sim
    chk("AdvGS applies goalie clamp factor",
        "goalie_clamp_factor" in inspect.getsource(quick_sim))

    # fatigue seeding
    from condition_system import reset_game_fatigue
    for cond, lo, hi in ((35, 68, 76), (60, 83, 90), (82, 97, 100),
                         (100, 100, 100)):
        p = SimpleNamespace(condition=float(cond), game_energy=100.0)
        reset_game_fatigue(p)
        chk(f"condition {cond} seeds energy {p.game_energy:.1f}",
            lo <= p.game_energy <= hi)

    # lightweight per-goal assists
    import game_manager
    gm_src = inspect.getsource(game_manager)
    chk("lightweight assists exclude scorer",
        "if pl is not _scorer" in gm_src)
    chk("lightweight PP assists from PP-goal assisters",
        "_goal_assisters[_gi]" in gm_src)

    print(f"\n{len(fails)} failures")
    return 1 if fails else 0


def test_everything():
    assert not main()


if __name__ == "__main__":
    raise SystemExit(main())
