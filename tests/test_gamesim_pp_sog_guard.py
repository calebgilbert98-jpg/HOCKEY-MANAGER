"""GameSim PP/SOG structural guard (2026-12-30).

Residual from the scoring retarget: GameSim season-form PP ~29% /
SOG 31-33 vs bulk PP 21.7% / SV .902 / GPG 2.977 and NHL PP
~20-22%, SOG ~29-31, SV ~.900-.905.

Decomposition (season-form, generated Small league, sequential
games reusing team objects = production _simulate_game_full_batch
form; 768g, seeds 101/202 x 384):
  before: PP 26.5% = 2.54 PP SOG/opp x 10.4% conv/SOG
          (NHL ~1.75 x ~12.3%) -- PP VOLUME was multi-priced
          (1.75x PP_VOLUME_MODIFIER + PP setup-attrition cut +
          keep-in + possession share), conversion was low.
          PP_CONTEST_MULT sweeps plateaued (0.05->0.26 moved
          season PP only 33->29) because grading never bound.
  fix:    PP_SHOT_GATE_MULT 0.90->0.60 (PP-only volume lever),
          _GAMESIM_OZ_SHOT_GATE 0.270->0.285 (EV volume back),
          GAMESIM_LEVEL_ANCHOR 0.85->0.925 (conversion level).
          All three are GameSim-only consumers: bulk, spatial
          and AdvGS constants/paths are untouched.
  after:  GPG 2.943, SOG 30.54, PP 20.5% (PPO 2.57, PPG 0.525,
          1.76 PP SOG/opp, 11.6% conv/SOG), EVG 2.296,
          SHG 0.020, ENG 0.059, SV .907, OT 21.5%, ATT 47.6,
          hits 18.9. Before same protocol: GPG 2.868,
          SOG 31.43, PP 26.5%, SV .912, OT 21.9%.

Honest residuals: SV .907 sits just above the .900-.905 band;
PPO 2.57/tg is below NHL/bulk ~2.85 (BACKGROUND_PENALTY_MULT
0.85 structural pin, not this lane) so PPG/tg 0.525 is below
NHL ~0.60 despite NHL PP%; SOG sd 12.5 (shape, known event-
volume issue, mean parity only).
candE hot-conversion confirm+tune (2026-12-30, season-form,
generated Small, sequential team-object reuse, production
_simulate_game_full_batch, injury/suspension ticking):
BG 1.12 / PP gate 0.613 / OZ 0.279 / anchor 0.97 pooled
1536g (seeds 101/202 + fresh 303/404, 384 each):
GPG 3.128, SOG 30.23, PPO 2.880, PP 22.57%, PPG 0.650,
PP SOG/opp 1.82, PP conv/SOG 12.41% (~NHL 12.3), SHG
0.024, EV+EN 2.454, SV .8998, OT 22.60%, hits 18.8,
shutout 5.7%, GF sd 1.85, SOG sd ~11.9. Per seed-set:
101/202 GPG 3.072/PP 22.34/SV .9004; 303/404 GPG 3.184/
PP 22.80/SV .8992 -- fresh set reproduces the 3yr soak
heat (3.16-3.27/PP 23-24/SV .894), so the soak was this
path at candE, not a mystery path. Hot vs bulk 2.977/
21.7/.902 and NHL target GPG 3.02; heat is broad
conversion (PP conv/SOG already NHL), so anchor trims,
PP gate does not. Paired pooled 1536g: anchor 0.945 ->
GPG 3.053, PP 21.92, SV .9028, OT 23.83 (still hot);
0.93 -> GPG 2.993, SOG 30.12, PPO 2.910, PP 21.96%,
PPG 0.639, SV .9044, OT 23.96%, shutout 6.2%. Residuals:
OT ~24% runs above NHL ~20.7/bulk ~22.5 as scoring falls
(seed 404 OT 25.5% at every anchor = population effect);
PPG 0.639 still above NHL ~0.60 via PPO 2.91 x PP 22.0.

2027-01-01: gate 0.279 -> 0.309 and anchor 0.93 -> 1.04, then 1.00. Careers had
drifted to GPG 2.45 / SOG 25.5; the target stays 3.02 (numbers at
scoring_balance.GAMESIM_LEVEL_ANCHOR).
"""
import inspect
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import scoring_balance as sb
import simulation


def test_pp_volume_lever_calibrated():
    # The PP-only gate carries the fix; structural pins stay.
    assert simulation.GameSim.PP_SHOT_GATE_MULT == 0.613
    assert simulation.GameSim.PP_VOLUME_MODIFIER == 1.75
    assert simulation.GameSim.BACKGROUND_PENALTY_MULT == 1.12
    # Effective PP gate product stays well below the old
    # 0.270 x 0.90 = 0.243 that produced 2.54 PP SOG/opp.
    assert simulation._GAMESIM_OZ_SHOT_GATE == 0.309
    assert (simulation._GAMESIM_OZ_SHOT_GATE
            * simulation.GameSim.PP_SHOT_GATE_MULT) < 0.19


def test_anchor_compensates_ev_not_pp():
    assert sb.GAMESIM_LEVEL_ANCHOR == 1.00
    # Shared PP quality knobs unchanged: AdvGS (sqrt contest) and
    # bulk composition must not move with this lane.
    assert sb.PP_CONTEST_MULT == 0.26
    assert sb.PP_SCENARIO_LIFT == 1.50
    assert sb.LIGHTWEIGHT_PP_BASE_P == 0.235


def test_levers_are_gamesim_only_consumers():
    # No bulk/spatial/quick path may read the GameSim anchor or
    # PP gate: parity neighbours are unchanged by construction.
    for mod_name in ("bulk_event_model", "spatial_hockey_engine",
                     "quick_sim"):
        mod = __import__(mod_name)
        src = inspect.getsource(mod)
        assert "GAMESIM_LEVEL_ANCHOR" not in src, mod_name
        assert "PP_SHOT_GATE_MULT" not in src, mod_name
