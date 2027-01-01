#!/usr/bin/env python3
"""Beta11 LaneB sim-parity + Art Ross regression guards.

Mechanisms measured in qa_beta11_laneB/REPORT.md:
- Score-state volume pairs ~mean-preserving; tied-late not 0.35.
- GameSim score-state exponent 0.35 (2026-12-29 retarget:
  ^1.25 double-channel over-manufactured ties at 3.0 GPG).
- Battle damp 0.22/0.26/0.38 (possession monopoly slope).
- Fatigue: condition-seeded energy is a ceiling, not just a start.
- Rebound conversion is the shared netfront_finish_chance (it did
  not exist; both engines ran flat 0.22 bypassing goalie/fatigue/
  anchor/slider).
- Bulk distribution co-presence: PP-unit goals, on-ice assist pool,
  diffuse secondary assist. No scorer-weight flattening.
- Bulk SH composition ~NHL rate.

Run directly: python3 tests/test_beta11_sim_parity.py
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


def main():
    fails = []

    def chk(name, cond):
        print(("PASS " if cond else "FAIL ") + name)
        if not cond:
            fails.append(name)

    # Score-state mean preservation + tied tightening bounded
    import scoring_balance as sb
    for per in (1, 2, 3):
        lead1, trail1, lead2, trail2 = sb.SCORE_STATE_VOLUME[per]
        chk(f"P{per} score-state pair means ~1",
            abs((lead1 + trail1) / 2 - 1.0) <= 0.03
            and abs((lead2 + trail2) / 2 - 1.0) <= 0.03)
        chk(f"P{per} trailing still pushes / leading shells",
            trail1 > 1.0 > lead1 and trail2 > trail1
            and lead2 < lead1)
    chk("tied-late bounded", 0.45 <= sb.TIED_LATE_VOLUME_MULT <= 0.70)
    chk("tied-third bounded", 0.80 <= sb.TIED_THIRD_VOLUME_MULT <= 0.95)
    chk("score-state fn tied late",
        sb.score_state_volume_mult(3, 300, 0) == sb.TIED_LATE_VOLUME_MULT)
    chk("score-state fn OT untouched",
        sb.score_state_volume_mult(4, 300, -1) == 1.0)

    import simulation
    from simulation import GameSim
    chk("GameSim SS exponent 0.35", simulation.GAMESIM_SS_EXP == 0.35)
    src = inspect.getsource(simulation)
    chk("battle margin sites (pairwise, intercept-pivoted)",
        src.count("_battle_margin(") >= 14
        and "intercept=-5.4" in src)
    # Mean margin at the measured typical entry gap (-54) is
    # preserved vs beta10 damp; slope for +24 talent is compressed.
    random.seed(20261226)
    typical = [GameSim._battle_margin(204.0, 258.0, 10, 0.22,
                                      intercept=-5.4)
               for _ in range(8000)]
    random.seed(20261226)
    talented = [GameSim._battle_margin(228.0, 258.0, 10, 0.22,
                                       intercept=-5.4)
                for _ in range(8000)]
    chk(f"entry margin mean preserved ({st.mean(typical):.2f} ~ -17.3)",
        -18.5 < st.mean(typical) < -16.0)
    gap = st.mean(talented) - st.mean(typical)
    chk(f"battle margin +24 slope compressed (mean gap {gap:.2f})",
        4.5 < gap < 6.0)

    # Fatigue ceiling
    from condition_system import (reset_game_fatigue, energy_ceiling,
                                  apply_intermission_recovery,
                                  get_game_energy, sync_game_energy)
    p = SimpleNamespace(condition=35.0, game_energy=100.0)
    reset_game_fatigue(p)
    chk("cond35 ceiling = seeded start",
        abs(energy_ceiling(p) - p.game_energy) < 0.01
        and 68 <= p.game_energy <= 76)
    sync_game_energy(p, 50.0)
    apply_intermission_recovery(p)
    chk("intermission cannot exceed ceiling",
        get_game_energy(p) <= energy_ceiling(p) + 0.01)
    p2 = SimpleNamespace(condition=100.0, game_energy=50.0)
    reset_game_fatigue(p2)
    chk("fresh ceiling 100", energy_ceiling(p2) == 100.0)
    chk("GameSim bench recovery respects ceiling",
        "_energy_ceiling" in src)
    import quick_sim
    chk("AdvGS bench recovery respects ceiling",
        "_energy_ceiling" in inspect.getsource(quick_sim))

    # Rebound shared decision exists and differentiates
    from mesh_system import netfront_finish_chance

    def goalie(v):
        return SimpleNamespace(goaltending=v, reflexes=v, positioning=v,
                               rebound_control=v, composure=v,
                               anticipation=v)
    fin = SimpleNamespace(game_energy=100.0)
    avg = netfront_finish_chance(fin, goalie(81.6))
    chk(f"netfront avg bounded ({avg:.3f})", 0.10 < avg < 0.22)
    chk("netfront elite goalie lower",
        netfront_finish_chance(fin, goalie(95)) < avg)
    chk("netfront weak goalie higher",
        netfront_finish_chance(fin, goalie(30)) > avg * 1.2)
    tired = SimpleNamespace(game_energy=30.0)
    chk("netfront tired finisher lower",
        netfront_finish_chance(tired, goalie(81.6)) < avg)
    chk("GameSim rebound uses shared decision + anchor",
        "netfront_finish_chance" in src
        and "random.random() < 0.22" not in src)
    chk("AdvGS rebound anchor applied",
        "_sbal_reb_q.ADVGS_LEVEL_ANCHOR"
        in inspect.getsource(quick_sim))

    # Bulk co-presence distribution
    import game_manager
    gm = inspect.getsource(game_manager)
    chk("bulk PP units exist", "_pp_units" in gm and "0.68" in gm)
    chk("bulk on-ice assist pool", "_on_ice_unit" in gm)
    chk("bulk secondary assist diffuse",
        "** 0.45" in gm and "1.35 if q in defensemen" in gm)
    chk("bulk scorer weight not flattened",
        "weights=_goal_weights" in gm)
    chk("bulk SH rate NHL-shaped", "random.random() < 0.032" in gm)

    print(f"\n{len(fails)} failures")
    return 1 if fails else 0


def test_everything():
    assert not main()


if __name__ == "__main__":
    raise SystemExit(main())
