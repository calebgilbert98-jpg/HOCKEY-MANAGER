"""Beta12 lane C carryovers: ironman dress behaviour pins + watched/coarse fidelity guard.

Findings behind these pins (qa_beta12_laneC/REPORT.md):
- Dress code in isolation already yields NHL-band full-84; the soak
  shortfall is not the load-management pass, so D24 behaviour is
  pinned as-is (a future change must be deliberate, not drift).
- Watched-vs-bulk residual did not replicate on the beta12 tree;
  watched and coarse must stay the same engine differing only in
  tick granularity (no fidelity-specific level anchor).
- OZ siege diminishing returns was tried and reverted on evidence
  (monopoly unchanged, baseline SOG cost); no streak code ships.
"""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _skater(pid, ovr=80, cond=100.0, pos="CENTER", gsr=999):
    return SimpleNamespace(
        id=pid, full_name=f"P{pid}", overall_rating=lambda: ovr,
        condition=cond, games_since_return=gsr, is_injured=False,
        suspension_games_remaining=0, season_ineligible=False,
        ir_status="None", playing_hurt=False, happiness=70,
        primary_position=SimpleNamespace(name=pos))


def _team(roster):
    return SimpleNamespace(team_name="Test", roster=roster,
                           line_control="coach")


def _lineup(fw, df):
    return {"Forwards": [fw[i:i + 3] for i in range(0, 12, 3)],
            "Defense": [df[i:i + 2] for i in range(0, 6, 2)],
            "Goalies": []}


def test_load_management_sits_gassed_core_regular_season():
    import quick_sim
    fw = [_skater(i, ovr=85 - i) for i in range(12)]
    fw[0].condition = 40.0  # gassed core
    scratch = _skater(99, ovr=72, cond=95.0)
    df = [_skater(20 + i, ovr=80 - i, pos="LEFT_DEFENSE")
          for i in range(6)]
    team = _team(fw + df + [scratch])
    out = quick_sim.apply_play_hurt_management(
        team, _lineup(fw, df), {})
    dressed = [p for ln in out["Forwards"] for p in ln]
    assert fw[0] not in dressed
    assert scratch in dressed


def test_load_management_playoffs_core_plays_hurt():
    import quick_sim
    fw = [_skater(i, ovr=85 - i) for i in range(12)]
    fw[0].condition = 40.0
    scratch = _skater(99, ovr=72, cond=95.0)
    df = [_skater(20 + i, ovr=80 - i, pos="LEFT_DEFENSE")
          for i in range(6)]
    team = _team(fw + df + [scratch])
    out = quick_sim.apply_play_hurt_management(
        team, _lineup(fw, df), {"playoffs": True})
    dressed = [p for ln in out["Forwards"] for p in ln]
    assert fw[0] in dressed
    assert fw[0].playing_hurt is True


def test_watched_and_simmed_games_score_alike():
    """One engine: a watched game's extra detail must not change how much
    is scored. 40 paired games each way; the band is three standard errors."""
    import contextlib
    import io
    import random
    import statistics
    import qa_sim_truth as ST
    from simulation import GameSim
    goals = {False: [], True: []}
    with contextlib.redirect_stdout(io.StringIO()):
        ST.init_all()
        import qa_balance_proof as Q
        for i, (home, away) in enumerate(Q.pairs_for(40)):
            for watched in goals:
                random.seed(5000 + i)
                sim = GameSim(*[Q.copy_fast(Q.W["teams"][n])
                                for n in (home, away)],
                              high_fidelity=watched)
                sim.run()
                goals[watched].append(sim.home_score + sim.away_score)
    gap = statistics.mean(goals[True]) - statistics.mean(goals[False])
    assert abs(gap) < 1.6, (gap, statistics.mean(goals[False]))


def test_watched_is_same_engine_no_fidelity_anchor():
    # Watched (high_fidelity) must not carry its own level anchor:
    # beta12 paired measurement found no residual to correct, and a
    # fidelity-specific anchor would mask tick-granularity bugs.
    src = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "simulation.py")).read()
    assert "WATCHED_LEVEL_ANCHOR" not in src
    assert "high_fidelity" in src
