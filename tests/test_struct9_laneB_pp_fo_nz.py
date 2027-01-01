"""Structural pass9 laneB permanent guards: spatial PP volume
spec + bulk PP/FO-stoppage/NZ-recycle mechanisms.

Repeat classes: spatial PP volume-short (freeze kills second
chances), FO gap from missing stoppage classes (pressured
icing, pass-deflection over glass), NZ recycle double-credit
(regroup phase + entry = two NZ dwell credits per recycle).
Mechanisms default legacy-exact; verdict qa_struct9_laneB/
REPORT.md (PREREG pre-registered, per-set confirm+held-out
n=128 multivariate, ship nothing if missed).
"""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from simulation import GameSim, Zone


def test_defaults_pin_verdict():
    # PASS9_VERDICT_PIN: updated only with pass9 per-set verdict.
    assert GameSim.BACKGROUND_PENALTY_MULT == 1.12
    assert GameSim.PP_VOLUME_MODIFIER == 1.75
    assert GameSim.PP_RETAIN_SHIFT == 0.0
    assert GameSim.ICING_PRESSURE_COEF == 0.0
    assert GameSim.PASS_DEFLECT_OG_P == 0.0
    assert GameSim.NZ_TRANSIT_CHAIN == 0


class _Stub:
    """Minimal GameSim-method host (no full game construction)."""
    _icing_probability = GameSim._icing_probability
    _maybe_nz_transit_chain = GameSim._maybe_nz_transit_chain

    def __init__(self, coef=0.0, chain=0):
        self.ICING_PRESSURE_COEF = coef
        self.NZ_TRANSIT_CHAIN = chain
        self.player_fatigue = {}
        self.home_team = SimpleNamespace(team_name="H")
        self.away_team = SimpleNamespace(team_name="A")
        self.possession_team = self.home_team
        self.current_zone = Zone.NEUTRAL_ZONE
        self._regroup_episode = None
        self._nz_chain_count = 0
        self.chained = []

    def _energy_mult(self, p):
        return 1.0

    def _get_on_ice(self, team):
        # Opposing forecheckers stronger than the clearer.
        return [SimpleNamespace(
            primary_position="LW", forechecking=90, checking=90)
            for _ in range(5)]

    def _resolve_neutral_zone_play(self, att, dfn):
        self.chained.append(att.team_name)
        return "NZ_PLAY"


def _clearer(passing=70, awareness=70):
    return SimpleNamespace(id=1, passing=passing,
                           defensive_awareness=awareness)


def test_icing_pressure_direction_and_bounds():
    legacy = _Stub(coef=0.0)
    p0 = legacy._icing_probability(legacy.home_team, _clearer())
    assert abs(p0 - 0.05) < 1e-9  # fresh, fatigue term only
    pressured = _Stub(coef=0.9)
    p1 = pressured._icing_probability(
        pressured.home_team, _clearer())
    # pressure 90*1.05=94.5 vs skill 70 -> +.9*24.5/100
    assert p1 > p0 + 0.15
    # Skilled clearer under same pressure ices less.
    p2 = pressured._icing_probability(
        pressured.home_team, _clearer(95, 95))
    assert p2 < p1
    # Fatigue still priced; prob bounded.
    pressured.player_fatigue = {1: 0}
    p3 = pressured._icing_probability(
        pressured.home_team, _clearer())
    assert p0 < p3 <= 0.95


def test_nz_chain_mode_gating():
    # Mode 0/1: breakout/clear path legacy (mode1 = regroup only).
    for mode in (0, 1):
        s = _Stub(chain=mode)
        assert s._maybe_nz_transit_chain(
            "BREAKOUT", s.home_team, s.away_team) == "BREAKOUT"
        assert s._nz_chain_count == 0 and not s.chained
    # Mode 2 chains breakout + clear, counts, possession team.
    s = _Stub(chain=2)
    assert s._maybe_nz_transit_chain(
        "ZONE_CLEAR", s.away_team, s.home_team) == "NZ_PLAY"
    assert s._nz_chain_count == 1 and s.chained == ["H"]
    # Live regroup episode or non-NZ state blocks the chain.
    s._regroup_episode = {"phase": "entry"}
    assert s._maybe_nz_transit_chain(
        "BREAKOUT", s.home_team, s.away_team) == "BREAKOUT"
    s._regroup_episode = None
    s.current_zone = Zone.OFFENSIVE_ZONE
    assert s._maybe_nz_transit_chain(
        "BREAKOUT", s.home_team, s.away_team) == "BREAKOUT"
    # Other outcomes never chain.
    s.current_zone = Zone.NEUTRAL_ZONE
    assert s._maybe_nz_transit_chain(
        "TURNOVER", s.home_team, s.away_team) == "TURNOVER"


def _play(**dials):
    """Seeded GameSim games with these dials set."""
    import contextlib
    import io
    import random
    import qa_balance_proof as Q
    if "teams" not in Q.W:
        with contextlib.redirect_stdout(io.StringIO()):
            Q.init_worker()
    sims = []
    for seed in (5, 6):
        random.seed(seed)
        sim = GameSim(Q.copy_fast(Q.W["teams"][0]),
                      Q.copy_fast(Q.W["teams"][1]), league=Q.W["lg"])
        for name, value in dials.items():
            setattr(sim, name, value)
        with contextlib.redirect_stdout(io.StringIO()):
            sim.run()
        sims.append(sim)
    return sims


def test_pass_deflections_happen_only_when_dialled_in():
    def count(sims):
        return sum(getattr(s, "_pass_deflect_og_count", 0) for s in sims)
    assert count(_play(PASS_DEFLECT_OG_P=0.0)) == 0
    assert count(_play(PASS_DEFLECT_OG_P=1.0)) > 0


def test_regroups_chain_only_when_dialled_in():
    def count(sims):
        return sum(getattr(s, "_nz_chain_count", 0) for s in sims)
    assert count(_play(NZ_TRANSIT_CHAIN=0)) == 0
    assert count(_play(NZ_TRANSIT_CHAIN=2)) > 0


def test_pass_deflect_gate_present_and_default_off():
    # Consumer guard: mechanism site exists, default off draws
    # no RNG (guarded by _og_p truthiness before random call).
    import inspect
    src = inspect.getsource(GameSim._attempt_pass)
    assert "PASS_DEFLECT_OG_P" in src
    assert "_pass_deflect_og_count" in src
    assert 'cause="pass_deflection"' in src
    # Wall + lane-pressure gating in the form.
    assert "abs(py - 42.5) > 18.0" in src
    assert "lane_pressure / 10.0" in src


def test_regroup_chain_consumer_present():
    import inspect
    src = inspect.getsource(GameSim._resolve_zone_based_event)
    assert "NZ_TRANSIT_CHAIN" in src
    assert "_nz_chain_count" in src
    assert '"entry"' in src
