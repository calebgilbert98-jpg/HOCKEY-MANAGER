"""Scoring retarget (2026-12-29): modern NHL level + parity.

Year playtest at the old 2.60 anchor: 2.58 GPG/team, Art Ross 91,
Rocket 41, standings 136-47, OT 21.1%. 2024-25 NHL: 3.01 GPG,
28.1 SOG, SV .900, PP 21.6%, OT 20.7%, standings 116-52, Ross 121,
Rocket 52. Guards: one 3.02 anchor on every path, bulk possession
share no longer double-counts expectation (the parity amplifier),
shared score-state volume + parity engine wired into bulk/spatial.
"""
import inspect
import os
import random
import statistics as st
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import scoring_balance as sb


def test_one_modern_anchor():
    assert sb.SCORING_TARGET_GPG == 3.02
    assert "3.02" in sb.scoring_rate_label(1.0)
    # Every path's level lever moved up from the 2.60 era.
    assert sb.GAMESIM_LEVEL_ANCHOR > 0.76
    assert sb.ADVGS_LEVEL_ANCHOR > 0.89
    assert sb.LIGHTWEIGHT_BASE_GOALS > 2.3
    import spatial_hockey_engine as sp
    assert sp.SpatialHockeySim.XG_BASE > 0.23


def test_score_state_manufactures_ties():
    # Tied late = protect the point; trailing pushes, leading shells.
    assert sb.score_state_volume_mult(3, 300, 0) < 0.7
    assert sb.score_state_volume_mult(3, 300, -1) > 1.15
    assert sb.score_state_volume_mult(3, 300, 1) < 0.9
    assert sb.score_state_volume_mult(4, 300, 0) == 1.0  # OT untouched


def test_parity_and_score_state_wired_every_path():
    import bulk_event_model as bem
    import game_manager
    import spatial_hockey_engine as sp
    bulk_src = inspect.getsource(bem.simulate_bulk_game)
    assert "score_state_volume_mult" in bulk_src
    lw_src = inspect.getsource(
        game_manager.GameManager._simulate_game_lightweight)
    assert "pregame_multiplier" in lw_src
    assert "record_result" in lw_src
    assert "_parity_mult" in inspect.getsource(sp.SpatialHockeySim.__init__)
    assert "record_result" in inspect.getsource(
        sp.SpatialHockeySim._flush_season_stats)


class _P:
    def __init__(self, pid, pos, ovr):
        self.id = pid
        self.primary_position = SimpleNamespace(name=pos)
        self._ovr = ovr
        self.shooting = self.passing = ovr - 12
        self.offensive_awareness = self.defensive_awareness = ovr - 10
        self.discipline = 73
        self.checking = 60
        self.faceoffs = 60
        self.injury_proneness = 50
        self.morale = 70
        self.is_injured = False
        self.suspension_games_remaining = 0
        self.ir_status = "None"

    def overall_rating(self):
        return self._ovr


def _team(name, base=0):
    roster, pid = [], base
    for pos, n in (("LEFT_WING", 5), ("CENTER", 5), ("RIGHT_WING", 5),
                   ("LEFT_DEFENSE", 4), ("RIGHT_DEFENSE", 4),
                   ("GOALIE", 2)):
        for i in range(n):
            pid += 1
            roster.append(_P(pid, pos, 82 - i))
    return SimpleNamespace(team_name=name, roster=roster)


def test_bulk_mismatch_not_double_counted():
    # exp 3.4 vs 2.2 (ratio 1.55): old full-ratio possession share
    # realized 4.52/1.93 (ratio 2.34, 87% wins). Damped share must
    # keep realized ratio near the expectation ratio.
    import bulk_event_model as bem
    rows = [bem.simulate_bulk_game(_team("Home"), _team("Away", 100),
                                   3.4, 2.2, rng=random.Random(4000 + i))
            for i in range(160)]
    hg = st.mean(r["score"][0] for r in rows)
    ag = st.mean(r["score"][1] for r in rows)
    hw = st.mean(r["score"][0] > r["score"][1] for r in rows)
    assert hg / max(ag, 0.1) < 2.05, (hg, ag)
    assert hw < 0.84, hw
    assert ag > 1.9, ag  # weak side still scores (NHL worst ~2.5)


def test_balance_bands_modern():
    import balance_validate as bv
    lo, hi = bv.BANDS["team_goals_per_game"][0]
    assert lo < 3.02 < hi and lo > 2.6
    lo, hi = bv.BANDS["ot_rate"][0]
    assert lo < 0.207 < hi
