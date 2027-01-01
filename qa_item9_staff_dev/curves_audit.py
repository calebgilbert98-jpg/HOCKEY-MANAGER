"""Item 9 audit: 10-year development curves + staff-market soak.

Cohorts by grade/position/arc through the REAL paths: 7 monthly-engine
ticks + EOS age_one_year (env legs), 10 seasons from age 18. Reports
peak/age-at-peak/ceiling-hit distributions. Then the stacking bound:
same cohort with star+practice spam every month vs normal -- the
authority must keep the peak gap small. Finally a 10-offseason staff
market soak on synthetic clubs (budget bind, chairs filled, poaches,
veteran conversions, pool depth)."""
import os
import random
import statistics as st
import sys
from datetime import date
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import development_authority as da
import staff_market as sm
from game_classes import Player, PlayerPosition, Staff, StaffRole, Team
from player_development_system import PlayerDevelopmentEngine

ENG = PlayerDevelopmentEngine()
START_OVR = {"A+": 68, "A": 65, "B": 58, "C": 52, "D": 47}


def make(grade, pos, arc, rng):
    p = Player(first_name="Cohort", last_name=grade,
               primary_position=pos, age=18)
    p.potential_grade = grade
    p.true_potential_grade = grade
    p.development_arc = arc
    base = START_OVR[grade]
    for a in p._ovr_attributes():
        setattr(p, a, max(30, min(95, int(rng.gauss(base, 4)))))
    p.work_ethic = int(rng.gauss(65, 12))
    p.determination = int(rng.gauss(65, 12))
    return p


def run_years(p, years, env, stack=False, key=0):
    """``key`` fixes each month's dice, so two runs of one player meet
    the same luck and differ only in what is being compared."""
    curve = [p.overall_rating()]
    for year in range(years):
        for month in range(7):
            random.seed(f"{key}/{year}/{month}")
            ENG.process_monthly_development(p)
            if stack:
                # star form + practice spam attempt, every month
                p.game_stars = {"first": month * 3 + 3, "second": 0,
                                "third": 0}
                from star_development import apply_star_monthly_nudge
                apply_star_monthly_nudge(p, {})
                for _ in range(30):
                    da.grant(p, "shooting", 0.15, "practice")
        random.seed(f"{key}/{year}/end")
        p.age_one_year(env_factor=env)
        curve.append(p.overall_rating())
    return curve


def cohort(grade, pos, arc, env, n=120, stack=False, seed=11):
    rng = random.Random(seed)
    random.seed(seed)
    peaks, peak_ages, finals, caps = [], [], [], []
    for i in range(n):
        p = make(grade, pos, arc, rng)
        caps.append(p._potential_cap())
        curve = run_years(p, 10, env, stack=stack, key=f"{seed}/{i}")
        peak = max(curve)
        peaks.append(peak)
        peak_ages.append(18 + curve.index(peak))
        finals.append(curve[-1])
    return {
        "peak_mean": round(st.mean(peaks), 1),
        "peak_p10": sorted(peaks)[n // 10],
        "peak_p90": sorted(peaks)[9 * n // 10],
        "peak_age_mean": round(st.mean(peak_ages), 1),
        "final_mean": round(st.mean(finals), 1),
        "cap": caps[0],
        "over_cap_share": round(
            sum(1 for x, c in zip(peaks, caps) if x > c + 1) / n, 3),
    }


print("=== 10y curves (age 18->28, monthly+EOS, env=1.0) ===")
results = {}
for grade in ("A+", "A", "B", "C", "D"):
    r = cohort(grade, PlayerPosition.CENTER, "standard", 1.0)
    results[grade] = r
    print(grade, r)
print("B goalie   ", cohort("B", PlayerPosition.GOALIE, "standard", 1.0))
print("B late     ", cohort("B", PlayerPosition.CENTER, "late_bloomer", 1.0))
print("B early    ", cohort("B", PlayerPosition.CENTER, "early_peak", 1.0))
print("B good-env ", cohort("B", PlayerPosition.CENTER, "standard", 1.2))
print("B bad-env  ", cohort("B", PlayerPosition.CENTER, "standard", 0.8))

print("\n=== stacking bound (star+practice spam vs normal) ===")
for grade in ("A", "B", "C"):
    normal = cohort(grade, PlayerPosition.CENTER, "standard", 1.0,
                    seed=23)
    stacked = cohort(grade, PlayerPosition.CENTER, "standard", 1.0,
                     stack=True, seed=23)
    print(grade, "normal peak", normal["peak_mean"],
          "stacked peak", stacked["peak_mean"],
          "gap", round(stacked["peak_mean"] - normal["peak_mean"], 2))
    # The authority must keep the peak gap small.
    gap = stacked["peak_mean"] - normal["peak_mean"]
    assert abs(gap) <= 1.5, f"{grade}: stacking moves the peak by {gap:.2f}"

print("\n=== veteran decline (28->38) ===")
rng = random.Random(5)
random.seed(5)
for grade, start in (("A", 85), ("B", 80)):
    finals, at35 = [], []
    for _ in range(120):
        p = Player(first_name="Vet", last_name=grade,
                   primary_position=PlayerPosition.CENTER, age=28)
        p.potential_grade = grade
        p.true_potential_grade = grade
        for a in p._ovr_attributes():
            setattr(p, a, start)
        for yr in range(10):
            for _ in range(7):
                ENG.process_monthly_development(p)
            p.age_one_year(env_factor=1.0)
            if p.age == 35:
                at35.append(p.overall_rating())
        finals.append(p.overall_rating())
    print(grade, "28:", start, "35:", round(st.mean(at35), 1),
          "38:", round(st.mean(finals), 1))

print("\n=== staff market 10-offseason soak (32 synthetic clubs) ===")
rng = random.Random(9)
random.seed(9)
teams = []
for i in range(32):
    t = Team(team_name=f"Club {i}", city="City", division="Atlantic",
             conference="Eastern")
    t.staff_budget = rng.choice([8_500_000, 10_000_000, 13_000_000])
    t.staff = []
    for role, n in ((StaffRole.HEAD_COACH, 1),
                    (StaffRole.ASSISTANT_COACH, 2),
                    (StaffRole.GOALIE_COACH, 1),
                    (StaffRole.HEAD_SCOUT, 1),
                    (StaffRole.AMATEUR_SCOUT, 3)):
        for _ in range(n):
            s = Staff(first_name="S", last_name=f"{i}",
                      role=role, age=rng.randint(35, 62))
            s.reputation = int(rng.gauss(60, 15))
            s.salary = sm.ask_of(s)
            s.contract_years = rng.randint(1, 4)
            t.staff.append(s)
    teams.append(t)
league = NS(teams=teams, free_agent_staff=[], overseas_staff=[],
            user_team=teams[0])
sm.replenish_pool(league, rng=rng)
from game_classes import tick_staff_contracts
for year in range(10):
    tick_staff_contracts(league)
    news = sm.ai_staff_market_pass(
        league, user_team=teams[0],
        current_date=date(2027 + year, 7, 1), rng=rng)
    made = sm.replenish_pool(league, rng=rng)
    # veterans retire into the market
    converted = 0
    for _ in range(20):
        v = Player(first_name="Old", last_name="Vet",
                   primary_position=PlayerPosition.CENTER, age=37)
        v.career_games = 800
        v.career_reputation = 75
        v.leadership = 80
        if sm.veteran_to_staff(v, league, rng=rng):
            converted += 1
    over = [t.team_name for t in teams
            if sm.payroll(t) > sm.budget(t)]
    chairs = {r: sum(1 for t in teams[1:]
                     if any(s.role.value == r for s in t.staff))
              for r in ("Head Coach", "Assistant Coach",
                        "Goalie Coach", "Head Scout")}
    print(f"y{year} news={len(news)} replenished={made} "
          f"vets_in={converted} pool={len(league.free_agent_staff)} "
          f"over_budget={over} chairs_filled={chairs}")
    assert not over, "budget bind violated"
print("AUDIT DONE")
