"""Regression guards, fresh-fix pass2 lane D (2026-12-27).

Caleb: no fix claimed without a guard blocking recurrence.
Guards: planner 1/3/5y horizon plans (RESEARCH_FIX S8), fog-only
label-swap incl. horizon fields, hoarding-cost components, and the
soak harness census contract (talent + tracemalloc-from-S6 + lean
census) that the DEV/SOAK + RSS-slope measurements depend on.
"""
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from types import SimpleNamespace

import ai_squad_planner as asp
from game_classes import PlayerPosition

POS = {"C": PlayerPosition.CENTER, "LW": PlayerPosition.LEFT_WING,
       "RW": PlayerPosition.RIGHT_WING, "D": PlayerPosition.DEFENSE,
       "G": PlayerPosition.GOALIE}
ROOT = os.path.join(os.path.dirname(__file__), '..')


def mk(name, pos="C", age=27, ovr=78, grade="B", salary=3_000_000,
       years=3, rights_team="", expiry=0):
    p = SimpleNamespace(
        full_name=name, id=abs(hash(name)) % 100000, age=age,
        primary_position=POS[pos], potential_grade=grade,
        team_name="Test", rights_team=rights_team,
        rights_expiry_year=expiry, retired=False,
        contract=SimpleNamespace(salary=salary, years_remaining=years,
                                 entry_level=False, signing_bonus=0),
        true_potential_grade="F", true_overall=40, potential_cap=40,
        peak_rating=40, skating=10)
    p.overall_rating = lambda ovr=ovr: ovr
    return p


def roster(age=27, years=3, ovr=78):
    r = []
    for i in range(4):
        for pos in ("C", "LW", "RW"):
            r.append(mk(f"{pos}{i}", pos, age, ovr, years=years))
    for i in range(6):
        r.append(mk(f"D{i}", "D", age, ovr, years=years))
    for i in range(2):
        r.append(mk(f"G{i}", "G", age, ovr, years=years))
    return r


def team(r, prospects=()):
    return SimpleNamespace(team_name="Test", roster=r, ahl_roster=[],
                           prospects=list(prospects),
                           salary_cap=100_000_000, staff=[])


def test_horizon_1_3_5_summary_and_cliff():
    plan = asp.build_plan(team(roster(years=4)), season_year=2027,
                          cap_ceiling=100_000_000)
    assert asp.PLAN_HORIZONS == (1, 3, 5)
    assert set(plan.horizon_summary) == {1, 3, 5}
    assert len(plan.committed_cap_pct) == 6  # now..+5 full money
    assert len(plan.committed_breakdown) == 6
    # contracts end after +3: +5 need and open spots must show it
    assert plan.horizon_summary[5]["mean_need"] > \
        plan.horizon_summary[1]["mean_need"] + 0.2
    assert plan.need("C", 5) > plan.need("C", 1)
    assert plan.horizon_summary[5]["committed_cap_pct"] < \
        plan.horizon_summary[1]["committed_cap_pct"]
    assert plan.top6_proj_plus5 < plan.top6_proj_plus3
    assert plan.open_spots_plus5["F"] >= plan.open_spots_plus1["F"]


def test_horizon_plan_never_reads_sealed_ceilings():
    """A club knows its own players' ratings exactly, never their true
    ceilings: only the first may move its plan."""
    t = team(roster())
    before = asp.build_plan(t, season_year=2027,
                            cap_ceiling=100_000_000)
    for p in t.roster:  # flip every sealed field
        p.true_potential_grade = "A+"
        p.potential_cap = 99
        p.peak_rating = 99
    after = asp.build_plan(t, season_year=2027,
                           cap_ceiling=100_000_000)
    assert before.horizon_summary == after.horizon_summary
    assert before.need_plus3 == after.need_plus3
    assert before.need_plus5 == after.need_plus5
    assert before.committed_cap_pct == after.committed_cap_pct
    assert before.hoarding_components == after.hoarding_components
    for p in t.roster:
        p.overall_rating = lambda: 60
    worse = asp.build_plan(t, season_year=2027, cap_ceiling=100_000_000)
    assert worse.horizon_summary != before.horizon_summary


def test_hoarding_components_audit():
    pros = [mk(f"s{i}", "LW", 22, 58, grade="D", years=0,
               rights_team="Test", expiry=2028) for i in range(16)]
    plan = asp.build_plan(team(roster(), pros), season_year=2027,
                          cap_ceiling=100_000_000)
    assert plan.hoarding_cost >= 0.5
    assert set(plan.hoarding_components) == {
        "pipeline_excess", "goalie_excess", "tail_decay",
        "slot_pressure"}
    assert plan.hoarding_components["pipeline_excess"] > 0


def test_soak_harness_census_contract():
    src = open(os.path.join(
        ROOT, "qa_fresh_fix2_laneD", "soak.py")).read()
    # talent census fields the top-6/inflow/young-star claim reads
    for field in ("top6_ovr_mean", "draft_cap85", "young23_ovr80",
                  "nhl_ovr85", "prospects_cap85"):
        assert field in src, field
    # memory classification: tracemalloc from S6, snapshot diff
    assert "tracemalloc.start(5)" in src
    assert "2031, 9, 1" in src
    assert "compare_to" in src
    # lean census: deep-size walk must not return (RSS contamination)
    assert "_deep(" not in src
    assert "gc.get_objects" not in src


def test_no_silent_fallback_belief_failure_counted():
    import logging
    import scouting_profiles
    orig = scouting_profiles.belief_overall
    before = asp.FALLBACK_COUNTS.get('perceived_ovr_belief_failed', 0)
    try:
        scouting_profiles.belief_overall = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('boom'))
        val = asp.perceived_ovr(mk("x"), team(roster()))
    finally:
        scouting_profiles.belief_overall = orig
    assert val == 70.0
    assert asp.FALLBACK_COUNTS.get('perceived_ovr_belief_failed', 0) == before + 1


def test_horizon_summary_has_decision_consumers():
    # No metric without consumer: fa_priority_adjustment and term_cap
    # must read horizon_summary (source guard + behaviour).
    src = open(os.path.join(ROOT, "ai_squad_planner.py")).read()
    assert src.count("horizon_summary.get") >= 2
    plan = asp.build_plan(team(roster(years=4)), season_year=2027,
                          cap_ceiling=100_000_000)
    fa = mk("fa", age=26, ovr=76, years=0)
    adj_long = asp.fa_priority_adjustment(plan, fa, team(roster()), term=5)
    adj_short = asp.fa_priority_adjustment(plan, fa, team(roster()), term=1)
    assert adj_long != adj_short  # 3/5y plan fit moves the decision
