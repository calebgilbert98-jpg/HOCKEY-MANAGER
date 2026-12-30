"""Structural pass8 laneB permanent guards: joint PP mechanism.

Repeat classes: bulk PP double-priced extra man + manpower-blind
post-shot retrieval (PP second chances priced as 5v5), spatial
PP conversion premium over-de-doubled, pooled-only PP claims.
Mechanism: possession_model retain_shift (extra-man retrieval,
symmetric shorthanded), GameSim.PP_RETAIN_SHIFT wired at all
after_shot sites. Verdict qa_struct8_laneB/REPORT.md (PREREG
pre-registered, per-set confirm+held-out n=96 multivariate,
ship nothing if missed).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import possession_model as pm
from simulation import GameSim, SpecialSituation


class _Rng:
    def __init__(self, v):
        self._v = v

    def random(self):
        return self._v


class _T:
    def __init__(self, name):
        self.team_name = name


def test_defaults_pin_verdict():
    # Updated only with the pass8 per-set verdict. Legacy unless
    # primaries+guardrails passed BOTH sets vs BOTH spatial
    # comparators (qa_struct8_laneB/PREREG ship rule).
    assert pm.OVER_GLASS_ENABLED == GameSim.OVER_GLASS_ENABLED
    assert GameSim.OVER_GLASS_ENABLED is True
    assert GameSim.TAGUP_P_RUSH == 0.35
    assert GameSim.TAGUP_P_REGROUP == 0.65
    # PASS8_VERDICT_PIN
    assert GameSim.BACKGROUND_PENALTY_MULT == 1.12
    assert GameSim.PP_VOLUME_MODIFIER == 1.75
    assert GameSim.PP_RETAIN_SHIFT == 0.0


def test_retain_shift_mass_and_direction():
    for result in ("save", "miss", "block"):
        base = pm.retain_probability(result, retain_shift=0.0)
        up = pm.retain_probability(result, retain_shift=0.20)
        down = pm.retain_probability(result, retain_shift=-0.20)
        assert up > base > down or (result == "block" and down == 0.0)
        # Whistle mass untouched, total conserved.
        p0 = dict(pm._BASE_OVER_GLASS[result])
        for s in (-0.2, 0.2, 0.9, -0.9):
            p = pm._apply_retain_shift(dict(p0), s)
            assert abs(sum(p.values()) - sum(p0.values())) < 1e-9
            assert p[pm.FREEZE] == p0[pm.FREEZE]
            assert p[pm.OUT_OF_PLAY] == p0[pm.OUT_OF_PLAY]
            assert all(v >= -1e-12 for v in p.values())
        # Legacy exact at 0: same outcome for every roll.
        for i in range(50):
            assert pm.after_shot(result, rng=_Rng(i / 50.0),
                                 retain_shift=0.0) == \
                pm.after_shot(result, rng=_Rng(i / 50.0))


def test_retain_shift_sampling_direction():
    # Deterministic roll sweep: retain share rises with shift.
    for result in ("save", "miss", "block"):
        shares = []
        for s in (-0.2, 0.0, 0.2):
            n = sum(1 for i in range(200)
                    if pm.after_shot(result, rng=_Rng(i / 200.0),
                                     retain_shift=s) == pm.RETAIN)
            shares.append(n)
        assert shares[0] < shares[1] < shares[2]


def _stub(situation):
    gs = GameSim.__new__(GameSim)
    gs.home_team, gs.away_team = _T("Home"), _T("Away")
    gs.PP_RETAIN_SHIFT = 0.20
    gs._get_current_situation = lambda: situation
    return gs


def test_pp_retain_shift_sign_by_manpower():
    # Home on PP: home attack +, away (shorthanded) attack -.
    gs = _stub(SpecialSituation.POWER_PLAY)
    assert gs._pp_retain_shift(gs.home_team) == 0.20
    assert gs._pp_retain_shift(gs.away_team) == -0.20
    # Home killing: flipped.
    gs = _stub(SpecialSituation.PENALTY_KILL)
    assert gs._pp_retain_shift(gs.home_team) == -0.20
    assert gs._pp_retain_shift(gs.away_team) == 0.20
    # Even strength / lever off / no team: legacy 0.
    gs = _stub(SpecialSituation.EVEN_STRENGTH
               if hasattr(SpecialSituation, "EVEN_STRENGTH") else None)
    assert gs._pp_retain_shift(gs.home_team) == 0.0
    gs.PP_RETAIN_SHIFT = 0.0
    gs._get_current_situation = lambda: SpecialSituation.POWER_PLAY
    assert gs._pp_retain_shift(gs.home_team) == 0.0
    gs.PP_RETAIN_SHIFT = 0.20
    assert gs._pp_retain_shift(None) == 0.0


def test_all_after_shot_sites_wired():
    # Consumer guard: every after_shot call in simulation.py
    # passes retain_shift (a new unwired site fails here).
    src = open(os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "simulation.py")).read()
    calls = [ln for ln in src.splitlines() if "after_shot(" in ln
             and "def " not in ln]
    assert len(calls) == 5, calls
    # Each call block (call line + next 4 lines) names the shift.
    lines = src.splitlines()
    for i, ln in enumerate(lines):
        if "after_shot(" in ln and "def " not in ln:
            assert "retain_shift" in "\n".join(lines[i:i + 5]), ln
