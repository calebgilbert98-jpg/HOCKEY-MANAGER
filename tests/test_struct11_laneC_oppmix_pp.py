"""Structural pass11 laneC guards: bulk PP opp-mix form
(PP_OPPMIX_V2 strength-graded conversion, volume scalar,
edge>=2 premium, double/major tail).

Repeat class: bulk PP volume-heavy/conversion-light vs
spatial, double/major share below spatial mix, 5v3 volume
premium dead code (5v3 maps to POWER_PLAY). Default
legacy-exact; verdict qa_struct11_laneC/REPORT.md (PREREG
fresh seeds, per-set n=192 confirm+held-out multivariate,
bulk ship conditional on joint integration rerun).
"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from simulation import GameSim, SpecialSituation, _draw_infraction


def test_defaults_pin_verdict():
    # PASS11_LANEC_VERDICT_PIN: updated only with laneC verdict.
    assert GameSim.PP_OPPMIX_V2 == 0
    assert GameSim.BACKGROUND_PENALTY_MULT == 0.85
    assert GameSim.PP_VOLUME_MODIFIER == 1.75
    assert GameSim.ICING_PRESSURE_COEF == 0.0
    assert GameSim.PASS_DEFLECT_OG_P == 0.0
    assert GameSim.NZ_TRANSIT_CHAIN == 0


def test_mode0_legacy_exact_params():
    assert GameSim._PP_OPPMIX_PARAMS[0] == \
        (2.2, 3.0, 1.0, 1.0, 0.30, 0.35)
    stub = object.__new__(GameSim)
    stub.PP_OPPMIX_V2 = 0
    assert stub._pp_oppmix_params() == (2.2, 3.0, 1.0, 1.0, 0.30, 0.35)
    stub.PP_OPPMIX_V2 = 99  # unknown mode falls back to legacy
    assert stub._pp_oppmix_params() == GameSim._PP_OPPMIX_PARAMS[0]


def test_mode_grading_direction():
    p0, p1, p2 = (GameSim._PP_OPPMIX_PARAMS[m] for m in (0, 1, 2))
    for p in (p1, p2):
        assert p[1] > p[0] > p0[0]          # xG graded, edge2 > edge1
        assert p[2] < 1.0                    # volume trimmed
        assert p[3] > 1.0                    # edge>=2 premium revived
        assert p[4] > p0[4] and p[5] > p0[5]  # double/major tail up
    assert p2[0] > p1[0] and p2[2] < p1[2]  # mode2 stronger dose


class _Stub:
    _pp_oppmix_params = GameSim._pp_oppmix_params
    _apply_situation_modifiers = GameSim._apply_situation_modifiers
    _manpower_penalties = GameSim._manpower_penalties
    PP_VOLUME_MODIFIER = 1.22
    _PP_OPPMIX_PARAMS = GameSim._PP_OPPMIX_PARAMS

    def __init__(self, mode, home_pens=0, away_pens=1):
        self.PP_OPPMIX_V2 = mode
        self.home_team, self.away_team = object(), object()
        self.home_penalties = [{"manpower_loss": True}] * home_pens
        self.away_penalties = [{"manpower_loss": True}] * away_pens


def test_volume_scalar_and_edge2_premium_gating():
    base = 0.5
    legacy = _Stub(0, away_pens=2)._apply_situation_modifiers(
        base, SpecialSituation.POWER_PLAY)
    assert abs(legacy - base * 1.22) < 1e-12  # mode0 exact, no premium
    m1_edge1 = _Stub(1, away_pens=1)._apply_situation_modifiers(
        base, SpecialSituation.POWER_PLAY)
    assert abs(m1_edge1 - base * 1.22 * 0.94) < 1e-12
    m1_edge2 = _Stub(1, away_pens=2)._apply_situation_modifiers(
        base, SpecialSituation.POWER_PLAY)
    assert abs(m1_edge2 - base * 1.22 * 0.94 * 1.20) < 1e-12
    assert m1_edge2 > m1_edge1
    # Non-PP situations untouched by the form.
    ev = _Stub(2, away_pens=2)._apply_situation_modifiers(
        base, SpecialSituation.EVEN_STRENGTH)
    assert ev == base


def test_draw_infraction_upgrade_wiring():
    # double_p=1 forces every high-sticking draw to 4 minutes;
    # sample until high-sticking appears (seeded, bounded).
    random.seed(11)
    seen = 0
    for _ in range(400):
        name, minutes, detail = _draw_infraction(double_p=1.0,
                                                 major_p=1.0)
        if name == "High-sticking":
            seen += 1
            assert minutes == 4 and detail == "double minor"
        if name in ("Boarding", "Charging"):
            assert minutes == 5 and detail == "major"
    assert seen > 0
    random.seed(11)
    for _ in range(400):
        name, minutes, _ = _draw_infraction(double_p=0.0, major_p=0.0)
        if name == "High-sticking":
            assert minutes == 2
