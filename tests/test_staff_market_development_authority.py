# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Item 9: staff market + single development authority.

Plain functions, no fixtures (direct-import harness)."""
import os
import random
import sys
from datetime import date
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

import development_authority as da
import staff_market as sm
from game_classes import Player, PlayerPosition, Staff, StaffRole, Team


def _player(age=19, grade="B", ovr=60, pos=PlayerPosition.CENTER):
    p = Player(first_name="Kid", last_name="Test",
               primary_position=pos, age=age)
    p.potential_grade = grade
    p.true_potential_grade = grade
    for a in p._ovr_attributes():
        setattr(p, a, ovr)
    return p


def _team(name, budget=10_000_000):
    t = Team(team_name=name, city=name.split()[0],
             division="Atlantic", conference="Eastern")
    t.staff_budget = budget
    return t


def _staff(role, rep=70, salary=300_000, years=2, age=45):
    s = Staff(first_name="Sam", last_name="Staff", role=role, age=age)
    s.reputation = rep
    s.salary = salary
    s.contract_years = years
    return s


def _league(teams, pool=None, overseas=None):
    return NS(teams=teams, free_agent_staff=pool or [],
              overseas_staff=overseas or [], user_team=teams[0])


# --- development authority -------------------------------------------------

def test_texture_budget_shared_across_sources():
    p = _player(age=19)
    granted = 0.0
    for src in ("monthly", "pipeline", "star", "practice",
                "weekly_skills", "season_goal", "training"):
        for _ in range(10):
            granted += da.grant(p, "shooting", 1, src)
    assert granted == da.texture_budget(19) == 14.0
    assert da.ledger_summary(p)["pos"] == 14.0


def test_practice_spam_cannot_stack():
    p = _player(age=22)
    total = sum(da.grant(p, "skating", 0.15, "practice")
                for _ in range(500))
    assert total <= da.texture_budget(22) + 1e-9


def test_ceiling_blocks_positive_at_cap():
    p = _player(age=24, grade="B", ovr=90)  # cap 82, overall above
    assert da.grant(p, "passing", 1, "star") == 0.0
    p2 = _player(age=19, grade="C", ovr=60)  # cap 76
    p2.shooting = 79  # cap + tolerance
    assert da.grant(p2, "shooting", 1, "practice") == 0.0
    assert da.grant(p2, "passing", 1, "practice") == 1.0


def test_emergency_filler_never_develops():
    p = _player()
    p.emergency_filler = True
    assert da.grant(p, "shooting", 1, "monthly") == 0.0


def test_eos_settlement_offsets_excess_texture():
    p = _player(age=19)
    for _ in range(14):
        da.grant(p, "shooting", 1, "practice")
    settle = da.eos_settlement(p)
    assert settle["pos_offset"] == 14.0 - da.EXPECTED_TEXTURE
    # ledger archived + cleared
    assert da.ledger_summary(p)["pos"] == 0.0
    assert da.ledger_summary(p)["history"][-1]["pos"] == 14.0


def test_star_nudge_obeys_ceiling_and_budget():
    from star_development import apply_star_monthly_nudge
    p = _player(age=20, grade="B", ovr=60)
    p.game_stars = {"first": 5, "second": 0, "third": 0}
    changes = apply_star_monthly_nudge(p, {}, rng=random.Random(1))
    assert sum(changes.values()) <= 3
    assert da.ledger_summary(p)["by_source"].get("star", 0) > 0
    # exhausted budget -> no more star growth
    for _ in range(20):
        da.grant(p, "skating", 1, "practice")
    p.game_stars = {"first": 9, "second": 0, "third": 0}
    assert apply_star_monthly_nudge(p, {}, rng=random.Random(1)) == {}


def test_monthly_engine_uses_authority():
    from player_development_system import PlayerDevelopmentEngine
    p = _player(age=19, grade="A", ovr=55)
    eng = PlayerDevelopmentEngine()
    for _ in range(12):
        eng.process_monthly_development(p)
    led = da.ledger_summary(p)
    assert led["pos"] <= da.texture_budget(19)
    assert led["pos"] > 0, "a 19-year-old A grade grew nothing in a year"
    assert "monthly" in led["by_source"]


# --- staff market ----------------------------------------------------------

def test_candidates_unified_sources_and_approach_rules():
    user, rival = _team("Toronto Maple Leafs"), _team("Buffalo Sabres")
    expiring = _staff(StaffRole.HEAD_COACH, years=1)
    locked = _staff(StaffRole.ASSISTANT_COACH, years=4)
    rival.staff = [expiring, locked]
    pool_s = _staff(StaffRole.GOALIE_COACH)
    over_s = _staff(StaffRole.HEAD_SCOUT)
    league = _league([user, rival], pool=[pool_s], overseas=[over_s])
    july = sm.candidates(league, user, current_date=date(2027, 7, 1))
    sources = {c["staff"].id: c["source"] for c in july}
    assert sources[pool_s.id] == "pool"
    assert sources[over_s.id] == "overseas"
    assert sources[expiring.id] == "rival"
    assert locked.id not in sources  # contracted NHL staff unavailable
    jan = sm.candidates(league, user, current_date=date(2027, 1, 15))
    assert expiring.id not in {c["staff"].id for c in jan}


def test_hire_gate_budget_unique_and_terms():
    user = _team("Toronto Maple Leafs", budget=1_000_000)
    league = _league([user])
    cand = _staff(StaffRole.ASSISTANT_COACH)
    ok, msg = sm.hire_staff(league, user, cand, 2_000_000, 2,
                            force_accept=True)
    assert not ok and "budget" in msg
    ok, _ = sm.hire_staff(league, user, cand, -5, 2, force_accept=True)
    assert not ok
    ok, _ = sm.hire_staff(league, user, cand, 300_000, 9,
                          force_accept=True)
    assert not ok
    hc1 = _staff(StaffRole.HEAD_COACH, salary=500_000)
    hc2 = _staff(StaffRole.HEAD_COACH, salary=400_000)
    assert sm.hire_staff(league, user, hc1, 500_000, 3,
                         force_accept=True)[0]
    ok, msg = sm.hire_staff(league, user, hc2, 400_000, 3,
                            force_accept=True)
    assert not ok and "already has" in msg


def test_budget_bind_includes_severance():
    user = _team("Toronto Maple Leafs", budget=1_000_000)
    user.staff_severance = [{"staff_name": "Fired", "amount": 800_000,
                             "seasons_remaining": 1}]
    league = _league([user])
    cand = _staff(StaffRole.ASSISTANT_COACH)
    ok, _ = sm.hire_staff(league, user, cand, 300_000, 2,
                          force_accept=True)
    assert not ok
    from game_classes import team_can_afford_staff
    assert not team_can_afford_staff(user, 300_000)
    assert team_can_afford_staff(user, 200_000)


def test_poach_removes_and_promotes_successor():
    user, rival = _team("Toronto Maple Leafs"), _team("Buffalo Sabres")
    hc = _staff(StaffRole.HEAD_COACH, years=1, salary=2_000_000)
    asst = _staff(StaffRole.ASSISTANT_COACH, rep=75)
    rival.staff = [hc, asst]
    league = _league([user, rival])
    ok, msg = sm.hire_staff(league, user, hc, 3_000_000, 3,
                            current_date=date(2027, 7, 1),
                            force_accept=True)
    assert ok and "poached" in msg
    assert hc in user.staff and hc.contract_years == 3
    assert asst.role == StaffRole.HEAD_COACH  # successor promoted


def test_contracted_rival_not_hireable():
    user, rival = _team("Toronto Maple Leafs"), _team("Buffalo Sabres")
    locked = _staff(StaffRole.ASSISTANT_COACH, years=4)
    rival.staff = [locked]
    league = _league([user, rival])
    ok, msg = sm.hire_staff(league, user, locked, 900_000, 3,
                            current_date=date(2027, 7, 1),
                            force_accept=True)
    assert not ok and locked in rival.staff


def test_ai_market_pass_fills_chairs_within_budget():
    user = _team("Toronto Maple Leafs")
    ai = _team("Buffalo Sabres", budget=10_000_000)
    ai.staff = []
    pool = [_staff(StaffRole.HEAD_COACH, rep=80),
            _staff(StaffRole.ASSISTANT_COACH, rep=70),
            _staff(StaffRole.ASSISTANT_COACH, rep=65),
            _staff(StaffRole.GOALIE_COACH, rep=60),
            _staff(StaffRole.HEAD_SCOUT, rep=60)]
    league = _league([user, ai], pool=list(pool))
    news = sm.ai_staff_market_pass(league, user_team=user,
                                   current_date=date(2027, 7, 1),
                                   rng=random.Random(3))
    roles = sorted(s.role.value for s in ai.staff)
    assert roles == ["Assistant Coach", "Assistant Coach",
                     "Goalie Coach", "Head Coach", "Head Scout"]
    assert sm.payroll(ai) <= sm.budget(ai)
    assert all(s.contract_years >= 1 for s in ai.staff)
    assert news


def test_ai_market_pass_respects_tiny_budget():
    user = _team("Toronto Maple Leafs")
    ai = _team("Buffalo Sabres", budget=100_000)
    pool = [_staff(StaffRole.HEAD_COACH, rep=90)]
    league = _league([user, ai], pool=list(pool))
    sm.ai_staff_market_pass(league, user_team=user,
                            current_date=date(2027, 7, 1),
                            rng=random.Random(3))
    assert ai.staff == []


def test_veteran_retires_into_staff():
    league = _league([_team("Toronto Maple Leafs")])
    vet = _player(age=38, grade="A", ovr=80,
                  pos=PlayerPosition.LEFT_DEFENSE)
    vet.career_games = 1000
    vet.career_reputation = 85
    vet.leadership = 90
    vet.hockey_iq = 85
    made = [sm.veteran_to_staff(vet, league, rng=random.Random(i))
            for i in range(10)]
    made = [m for m in made if m is not None]
    assert made, "eligible veteran never converts"
    assert all(m.ex_player for m in made)
    assert all(m in league.free_agent_staff for m in made)
    # a short-career player does not
    kid = _player(age=36)
    kid.career_games = 80
    kid.career_reputation = 20
    assert sm.veteran_to_staff(kid, league,
                               rng=random.Random(1)) is None


def test_replenish_pool_stocks_roles():
    league = _league([_team("Toronto Maple Leafs")], pool=[])
    made = sm.replenish_pool(league, rng=random.Random(2))
    assert made > 0
    roles = {s.role.value for s in league.free_agent_staff}
    assert "Head Coach" in roles and "Goalie Coach" in roles


def test_poach_pass_budget_bound():
    from staff_poaching import offseason_staff_poach
    user = _team("Toronto Maple Leafs")
    poor = _team("Buffalo Sabres", budget=200_000)
    rich_rival = _team("Boston Bruins")
    climber = _staff(StaffRole.ASSISTANT_COACH, rep=85, years=1,
                     salary=600_000)
    climber.ambition = "climb"
    rich_rival.staff = [climber]
    league = _league([user, poor, rich_rival])
    for seed in range(10):
        offseason_staff_poach(league, user_team=user,
                              rng=random.Random(seed))
        assert climber not in poor.staff  # cannot afford the raise
