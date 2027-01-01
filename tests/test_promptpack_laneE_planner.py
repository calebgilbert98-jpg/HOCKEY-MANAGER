"""Prompt-pack lane E second pass (2026-12-27): rolling AI squad
planner (ai_squad_planner) + hooks in ai_team_management.

Fog contract: planner reads card fields + scout belief only. The
label-swap test flips every sealed field on the fakes and asserts
the plan is bit-identical; a source grep asserts no sealed-field
reads exist in the planner module at all.
"""
import datetime
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from types import SimpleNamespace

import ai_squad_planner as asp
import zlib
from game_classes import PlayerPosition

POS = {"C": PlayerPosition.CENTER, "LW": PlayerPosition.LEFT_WING,
       "RW": PlayerPosition.RIGHT_WING, "D": PlayerPosition.DEFENSE,
       "G": PlayerPosition.GOALIE}


def mk(name, pos="C", age=27, ovr=75, grade="B", salary=3_000_000,
       years=2, team_name="Test", rights_team="", rights_expiry=0):
    p = SimpleNamespace(
        full_name=name, id=zlib.crc32(name.encode()) % 100000, age=age,
        primary_position=POS[pos], potential_grade=grade,
        team_name=team_name, rights_team=rights_team,
        rights_expiry_year=rights_expiry, retired=False,
        contract=SimpleNamespace(salary=salary, years_remaining=years,
                                 entry_level=False),
        # sealed fields -- planner must never read these
        true_potential_grade="F", true_overall=40, potential_cap=40,
        peak_rating=40, skating=10, shooting=10)
    p.overall_rating = lambda ovr=ovr: ovr
    return p


def team(roster=(), ahl=(), prospects=(), name="Test"):
    return SimpleNamespace(team_name=name, roster=list(roster),
                           ahl_roster=list(ahl),
                           prospects=list(prospects),
                           salary_cap=100_000_000, staff=[])


def own(*ps):
    return team(roster=list(ps))


def full_roster(age=27, years=3, ovr=78, salary=3_000_000):
    r = []
    for i in range(4):
        r.append(mk(f"C{i}", "C", age, ovr, years=years, salary=salary))
        r.append(mk(f"LW{i}", "LW", age, ovr, years=years, salary=salary))
        r.append(mk(f"RW{i}", "RW", age, ovr, years=years, salary=salary))
    for i in range(6):
        r.append(mk(f"D{i}", "D", age, ovr, years=years, salary=salary))
    for i in range(2):
        r.append(mk(f"G{i}", "G", age, ovr, years=years, salary=salary))
    return r


def test_age_curve_growth_plateau_decline():
    kid = mk("kid", age=19, ovr=65, grade="A")
    assert asp.project_ovr(kid, 3, own(kid)) > 70          # grows toward peak
    assert asp.project_ovr(kid, 3, own(kid)) <= asp.GRADE_PEAK["A"]
    prime = mk("prime", age=27, ovr=80)
    assert abs(asp.project_ovr(prime, 2, own(prime)) - 80) < 1.5
    old_f = mk("oldf", age=34, ovr=80)
    old_g = mk("oldg", "G", age=34, ovr=80)
    assert asp.project_ovr(old_f, 2, own(old_f)) < 78        # decline bites
    assert asp.project_ovr(old_g, 2, own(old_g)) > asp.project_ovr(old_f, 2, own(old_f))


def test_cliff_map_sees_expiring_group():
    roster = full_roster(years=3)
    for p in roster:  # all centres expire after this year
        if p.primary_position == PlayerPosition.CENTER:
            p.contract.years_remaining = 1
    plan = asp.build_plan(team(roster), season_year=2027,
                          cap_ceiling=100_000_000)
    assert plan.need("C", 1) > plan.need("C", 0) + 0.3
    assert plan.need("LW", 1) < plan.need("C", 1)


def test_cap_horizon_committed_pct_falls():
    roster = full_roster(years=1, salary=4_000_000)
    plan = asp.build_plan(team(roster), season_year=2027,
                          cap_ceiling=100_000_000)
    assert plan.committed_cap_pct[0] > 0.7
    assert plan.committed_cap_pct[1] == 0.0
    assert plan.expiring_share[0] > 0.9


def test_hoarding_cost_and_release_tail():
    prospects = []
    for i in range(6):   # young A/B core -- never released
        prospects.append(mk(f"core{i}", "C", 19, 62, grade="B",
                            years=0, rights_team="Test",
                            rights_expiry=2030))
    for i in range(10):  # stale tail: 22yo C/D unsigned
        prospects.append(mk(f"stale{i}", "LW" if i % 2 else "G",
                            22, 58, grade="D", years=0,
                            rights_team="Test", rights_expiry=2028))
    plan = asp.build_plan(team(full_roster(), prospects=prospects),
                          season_year=2027, cap_ceiling=100_000_000)
    assert plan.unsigned_n == 16
    assert plan.pipeline_excess == 6
    assert plan.goalie_excess >= 1
    assert plan.hoarding_cost >= 0.5
    assert plan.release_ids, "stale tail must be releasable"
    core_ids = {id(p) for p in prospects[:6]}
    assert not (set(plan.release_ids) & core_ids)


def test_unsigned_decay_priced():
    young = mk("y", age=19, ovr=62, grade="B", years=0)
    stale = mk("s", age=23, ovr=62, grade="B", years=0)
    assert asp.unsigned_decay(young) == 0.0
    assert asp.unsigned_decay(stale) > 0.15
    assert asp.prospect_value(stale, own(stale)) < asp.prospect_value(young, own(young))


def test_contract_slot_pressure():
    roster = full_roster()
    ahl = [mk(f"ahl{i}", "D", 24, 68) for i in range(20)]
    plan = asp.build_plan(team(roster, ahl=ahl), season_year=2027,
                          cap_ceiling=100_000_000)
    assert plan.contract_slots_used == 40
    assert plan.contract_slot_pressure == 0.8


def test_fog_label_swap_plan_unchanged():
    roster = full_roster()
    prospects = [mk(f"p{i}", "C", 20, 64, grade="B", years=0,
                    rights_team="Test", rights_expiry=2029)
                 for i in range(12)]
    t = team(roster, prospects=prospects)
    before = asp.build_plan(t, season_year=2027,
                            cap_ceiling=100_000_000)
    for p in roster + prospects:  # flip every sealed field
        p.true_potential_grade = "A+"
        p.true_overall = 99
        p.potential_cap = 99
        p.peak_rating = 99
        p.skating = 99
        p.shooting = 99
    after = asp.build_plan(t, season_year=2027,
                           cap_ceiling=100_000_000)
    assert before.need_plus1 == after.need_plus1
    assert before.committed_cap_pct == after.committed_cap_pct
    assert before.hoarding_cost == after.hoarding_cost
    assert before.release_ids == after.release_ids
    assert before.sign_rank == after.sign_rank


def test_planner_source_reads_no_sealed_fields():
    src = open(os.path.join(os.path.dirname(__file__), "..",
                            "ai_squad_planner.py")).read()
    for sealed in ("true_potential", "true_overall", "potential_cap",
                   "peak_rating", "overall_rating"):
        assert sealed not in src.split('"""', 2)[-1], sealed


def test_blocking_and_fa_adjustment():
    roster = full_roster(age=27, years=4)  # no open chairs
    ready = [mk(f"r{i}", "C", 21, 74, grade="A", years=0,
                rights_team="Test", rights_expiry=2029)
             for i in range(3)]
    plan = asp.build_plan(team(roster, prospects=ready),
                          season_year=2027, cap_ceiling=100_000_000)
    fa = mk("fa", "C", 29, 76, team_name="Free Agent")
    assert plan.blocking(fa) > 0
    assert asp.fa_priority_adjustment(plan, fa, team(roster)) < 0.05
    star = mk("star", "C", 27, 88, team_name="Free Agent")
    assert asp.fa_priority_adjustment(plan, star, team(roster)) > \
        asp.fa_priority_adjustment(plan, fa, team(roster))


def test_term_cap_cliff():
    old = mk("old", age=33, ovr=76)
    assert asp.term_cap(None, old, own(old)) <= 2
    young_star = mk("ys", age=23, ovr=88)
    assert asp.term_cap(None, young_star, own(young_star)) >= 6


def test_signing_hook_releases_stale_tail_offseason():
    from ai_gm_identity import GMIdentity, GMJobSecurity
    from ai_team_management import AITeamManager
    prospects = [mk(f"core{i}", "C", 19, 62, grade="B", years=0,
                    rights_team="Test", rights_expiry=2030)
                 for i in range(6)]
    prospects += [mk(f"stale{i}", "G", 22, 58, grade="D", years=0,
                     rights_team="Test", rights_expiry=2028)
                  for i in range(10)]
    t = team(full_roster(), prospects=prospects)
    mgr = AITeamManager()
    mgr._league_ref = SimpleNamespace(season_year=2027,
                                      free_agents=[])
    strat = SimpleNamespace(position_needs=[])
    out = mgr._evaluate_prospect_signings(
        t, strat, GMIdentity(team_name="Test", gm_name="GM"),
        GMJobSecurity(team_name="Test"), datetime.date(2027, 7, 1))
    kinds = [d.decision_type for d in out]
    assert "release_prospect_rights" in kinds, kinds
    # execution lands him in the FA pool with rights cleared
    rel = [d for d in out
           if d.decision_type == "release_prospect_rights"][0]
    mgr._execute_decisions(t, [rel])
    assert rel.target_player not in t.prospects
    assert rel.target_player.rights_team == ""
    assert rel.target_player in mgr._league_ref.free_agents


def test_kill_switch_disables_adjustments(monkeypatch=None):
    os.environ["PUCK_AI_PLANNER"] = "0"
    try:
        assert not asp.planner_enabled()
        plan = asp.build_plan(team(full_roster()), season_year=2027,
                              cap_ceiling=100_000_000)
        fa = mk("fa2", "C", 29, 76, team_name="Free Agent")
        assert asp.fa_priority_adjustment(plan, fa) == 0.0
    finally:
        del os.environ["PUCK_AI_PLANNER"]


if __name__ == "__main__":
    for _name, _fn in sorted(list(globals().items())):
        if _name.startswith("test_"):
            _fn()
            print("PASS", _name)
