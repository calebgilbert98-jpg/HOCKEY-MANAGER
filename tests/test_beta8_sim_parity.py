#!/usr/bin/env python3
"""Beta8 Lane 1 sim-parity regression guards.

Mechanism-level checks for the root causes measured in
qa_beta8_sim/REPORT.md.  Distribution proof lives in the paired harness;
this file is intentionally fast and deterministic enough for routine runs:

- GameSim must actually generate one-timers (it previously could not,
  making the shared grade-A quick-release gate unreachable), and only
  the shooting team may receive the power-play one-timer rate.
- Possession battle rolls must compress attribute gaps.  The old
  multi-attribute sums against small uniform noise compounded at every
  entry/breakout/clear/cycle/pass/faceoff gate and produced possession
  monopoly for a uniform +8 roster.
- Chip-in recovery must compare per-attribute averages, not a
  three-attribute attacker sum against a two-attribute defender sum.
- Home ice must be carried partly by volume/puck share, because the
  crowd-finishing multiplier is mostly absorbed by the grade clamp.

Run directly: python3 tests/test_beta8_sim_parity.py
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
import quick_sim
from simulation import GameSim, PlayerPosition, ShotLocation, ShotType


def main():
    fails = []

    def chk(name, cond):
        print(("PASS " if cond else "FAIL ") + name)
        if not cond:
            fails.append(name)

    # --- Battle-gap compression -------------------------------------
    # A +24 three-attribute sum gap (uniform +8) used to be a 24-point
    # roll gap against +/-10 noise.  With damp=0.25 it is a 6-point gap:
    # talent still wins more often, but one gate is not a coronation.
    random.seed(20261226)
    strong = [GameSim._battle_roll(249.0, 225.0, 10, 0.25)
              for _ in range(4000)]
    random.seed(20261226)
    average = [GameSim._battle_roll(225.0, 225.0, 10, 0.25)
               for _ in range(4000)]
    gap = st.mean(strong) - st.mean(average)
    chk(f"battle roll compresses +24 skill gap (mean gap {gap:.2f})",
        4.5 < gap < 7.5)
    chk("battle roll is centred at league-mean skill",
        abs(st.mean(average) - 225.0) < 0.5)

    # --- GameSim one-timer generation -------------------------------
    sim = object.__new__(GameSim)
    sim.period = 1
    sim.is_playoff = False
    shooter = SimpleNamespace(
        primary_position=PlayerPosition.RIGHT_WING, one_timer=90)
    team = SimpleNamespace(team_name="Home")

    sim._is_team_on_power_play = lambda _team: True
    sim._is_team_on_penalty_kill = lambda _team: False
    random.seed(20261226)
    pp_types = [sim._determine_shot_type(
        shooter, ShotLocation.RIGHT_CIRCLE, 25.0, attacking_team=team)
        for _ in range(600)]
    pp_share = pp_types.count(ShotType.ONE_TIMER) / len(pp_types)
    chk(f"GameSim PP slot/circle one-timers generated ({pp_share:.2f})",
        0.22 < pp_share < 0.38)

    # A shorthanded shooter must not inherit the PP rate merely because
    # a power play exists somewhere in the game.
    sim._is_team_on_power_play = lambda _team: False
    sim._is_team_on_penalty_kill = lambda _team: True
    random.seed(20261226)
    pk_types = [sim._determine_shot_type(
        shooter, ShotLocation.RIGHT_CIRCLE, 25.0, attacking_team=team)
        for _ in range(300)]
    chk("GameSim PK shooter gets no PP one-timer rate",
        ShotType.ONE_TIMER not in pk_types)

    # Regular-season 3v3 open ice creates quick-release looks; playoff
    # 5v5 OT must not receive that specific rate.  Use a low one-timer
    # tool so the EV talent gate cannot explain the result.
    weak_shooter = SimpleNamespace(
        primary_position=PlayerPosition.RIGHT_WING, one_timer=50)
    sim._is_team_on_penalty_kill = lambda _team: False
    sim.period = 4
    sim.is_playoff = False
    random.seed(20261226)
    ot_types = [sim._determine_shot_type(
        weak_shooter, ShotLocation.LOW_SLOT, 15.0, attacking_team=team)
        for _ in range(600)]
    ot_share = ot_types.count(ShotType.ONE_TIMER) / len(ot_types)
    chk(f"GameSim 3v3 OT one-timers generated ({ot_share:.2f})",
        0.10 < ot_share < 0.27)

    # --- AdvGS shooting-team check ----------------------------------
    quick_src = inspect.getsource(quick_sim.AdvancedGameSim._resolve_shot_event)
    chk("AdvGS PP one-timer rate checks shooting team",
        "self.pp_team == puck_team_name" in quick_src)

    # --- Chip-in scale bug ------------------------------------------
    chip_src = inspect.getsource(GameSim._attempt_chip_in)
    chk("chip-in compares per-attribute averages",
        "/ 3.0" in chip_src and "/ 2.0" in chip_src
        and "_battle_margin" in chip_src)

    # --- Home-edge volume channels ----------------------------------
    chk("AdvGS home puck edge is material",
        quick_sim.ADVGS_HOME_PUCK_EDGE >= 0.04)
    oz_src = inspect.getsource(GameSim._resolve_offensive_zone_play)
    chk("GameSim home edge carried on OZ shot-volume gate",
        "attacking_team is self.home_team" in oz_src
        and "shot_chance *= 1.025" in oz_src)

    # --- OT grade tilt wiring ---------------------------------------
    grade_src = inspect.getsource(GameSim._roll_chance_grade)
    chk("GameSim passes ot_3v3_tilt to shared grade roll",
        '"ot_3v3_tilt": _ot_3v3_tilt' in grade_src
        and "ot_open_ice_tilt" in grade_src)

    print(f"\n{len(fails)} failures")
    return 1 if fails else 0


def test_everything():
    assert not main()


if __name__ == "__main__":
    raise SystemExit(main())
