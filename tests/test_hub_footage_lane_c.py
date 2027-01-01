"""Hub-footage lane C: data-generation distributions.

Footage issues pinned here (multiple seeds, distributions not anecdotes):
- two head coaches per team -> exactly one HEAD_COACH (farm boss is an
  associate coach, assignment="ahl"); old saves normalized by backfill.
- hub cycle 1: GENERAL MANAGER (2) on the staff screen -> exactly one
  GENERAL_MANAGER per club (farm GM is an assistant GM, assignment=
  "ahl"); old saves normalized by backfill / ensure_ahl_front_office.
- staff ratings all 54-67 -> latent-quality spread, mean ~65-70,
  elite 80s present, weak hires visibly weak.
- scout POT bands uselessly wide (A+ 85-94) -> narrow/coherent belief
  band, fog preserved (quality/viewings still scale width).
- draft pool top scout estimate only 65-69, A+ kids at 28-32 OVR ->
  grade-coherent current ability, elite prospects exist now.
- cap inverted (83 OVR $9.43M vs 89 OVR $8.4M) -> smooth monotonic-ish
  salary by OVR/age/term, no egregious inversions, fog preserved
  (pricing still misses truth by a few OVR).
"""
import contextlib
import io
import math
import os
import random
import statistics as st
import sys
from collections import Counter
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _corr(xs, ys):
    mx, my = st.mean(xs), st.mean(ys)
    den = math.sqrt(sum((x - mx) ** 2 for x in xs)
                    * sum((y - my) ** 2 for y in ys))
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


def test_exactly_one_head_coach_and_staff_spread():
    from game_classes import StaffRole, Team
    from database_generator import (
        DATABASE_CONFIGURATIONS, DatabaseGenerator,
        verify_all_teams_staffed)
    for seed in (1, 2, 3):
        random.seed(seed)
        teams = [Team(f"T{i}", "City", "Div", "Conf") for i in range(32)]
        gen = DatabaseGenerator(DATABASE_CONFIGURATIONS["Default"])
        gen._generate_team_staff(teams)
        for t in teams:
            roles = Counter(s.role for s in t.staff)
            assert roles[StaffRole.HEAD_COACH] == 1, (seed, t.team_name)
            farm = [s for s in t.staff
                    if getattr(s, "assignment", "") == "ahl"]
            assert sum(1 for s in farm
                       if s.role == StaffRole.ASSOCIATE_COACH) == 1
            assert not any(s.role == StaffRole.HEAD_COACH for s in farm)
            assert roles[StaffRole.GENERAL_MANAGER] == 1, (
                seed, t.team_name)
            assert sum(1 for s in farm
                       if s.role
                       == StaffRole.ASSISTANT_GENERAL_MANAGER) == 1
            assert not any(s.role == StaffRole.GENERAL_MANAGER
                           for s in farm)
            assert t.has_unique_roles()
        assert verify_all_teams_staffed(SimpleNamespace(teams=teams)) == {}
        ov = [s.overall_rating for t in teams for s in t.staff]
        assert 64.0 <= st.mean(ov) <= 69.0, (seed, st.mean(ov))
        assert st.pstdev(ov) >= 7.0, (seed, st.pstdev(ov))
        assert 0.03 <= sum(o >= 80 for o in ov) / len(ov) <= 0.12
        assert max(ov) >= 85 and min(ov) <= 50, (seed, min(ov), max(ov))
        # Free-agent staff pool: tiers actually dealt, elites available.
        fa = gen._generate_free_agent_staff(600)
        fov = [s.overall_rating for s in fa]
        assert 63.0 <= st.mean(fov) <= 72.0, (seed, st.mean(fov))
        assert sum(o >= 80 for o in fov) >= 30
        assert max(fov) <= 97


def test_staff_explicit_attrs_preserved_and_reputation_tracks():
    from game_classes import Staff, StaffRole
    s = Staff("A", "B", StaffRole.HEAD_COACH, tactical_knowledge=91,
              reputation=88)
    assert s.tactical_knowledge == 91 and s.reputation == 88
    random.seed(7)
    staff = [Staff("A", "B", StaffRole.ASSISTANT_COACH)
             for _ in range(400)]
    assert _corr([s.overall_rating for s in staff],
                 [s.reputation for s in staff]) > 0.5


def test_backfill_demotes_surplus_head_coach():
    from game_classes import Staff, StaffRole, Team
    from database_generator import backfill_team_staff
    team = Team("Old Save HC", "City", "Div", "Conf")
    team.staff = [
        Staff("NHL", "Boss", StaffRole.HEAD_COACH, assignment="nhl"),
        Staff("Farm", "Boss", StaffRole.HEAD_COACH, assignment="ahl"),
    ]
    backfill_team_staff(SimpleNamespace(teams=[team], free_agent_staff=[]))
    hcs = [s for s in team.staff if s.role == StaffRole.HEAD_COACH]
    assert len(hcs) == 1 and hcs[0].first_name == "NHL"
    farm = [s for s in team.staff if getattr(s, "assignment", "") == "ahl"]
    assert any(s.role == StaffRole.ASSOCIATE_COACH for s in farm)


def test_scout_pot_band_narrow_but_foggy():
    from potential_bands import scout_belief
    kid = SimpleNamespace(age=18, potential_grade="A+",
                          primary_position=SimpleNamespace(value="C"),
                          potential_band=None)
    mid = scout_belief(kid, scout_quality=65)
    assert mid["width"] <= 8.5, mid          # was ~9.8 (85-94)
    assert mid["width"] >= 5.0, mid          # fog preserved
    assert mid["low"] <= mid["lean"] <= mid["high"]
    elite = scout_belief(kid, scout_quality=90)
    poor = scout_belief(kid, scout_quality=35)
    assert elite["width"] < mid["width"] < poor["width"]
    assert elite["width"] >= 4.0             # never exact
    low = SimpleNamespace(age=18, potential_grade="F",
                          primary_position=SimpleNamespace(value="C"),
                          potential_band=None)
    band = scout_belief(low, scout_quality=65)
    assert band["high"] < mid["low"]         # grades separate


def test_draft_elite_prospects_exist_and_cohere():
    from draft_generator import generate_draft_class
    from scouting_profiles import belief_overall
    scout = SimpleNamespace(full_name="HS", role="HEAD_SCOUT",
                            judging_player_ability=70, id="hs1")
    by_grade = {}
    top_belief = []
    for seed in (1, 2, 3, 4, 5):
        random.seed(seed)
        with contextlib.redirect_stdout(io.StringIO()):
            cls = generate_draft_class(336, quality="Normal",
                                       draft_year=2027)
        true = [p.overall_rating() for p in cls]
        assert max(true) >= 66, (seed, max(true))   # elite exists now
        # Stars are uncapped (Caleb, 2026-12-31); most of a class is not.
        assert sorted(true)[-7] <= 70, (seed, sorted(true)[-7:])
        assert 46.0 <= st.mean(true) <= 54.0, (seed, st.mean(true))
        bel = [belief_overall(p, scout=scout) for p in cls]
        top_belief.append(max(bel))
        for p in cls:
            by_grade.setdefault(p.potential_grade, []).append(
                p.overall_rating())
    assert st.mean(top_belief) >= 70.0, top_belief   # top scout est
    means = {g: st.mean(v) for g, v in by_grade.items() if len(v) >= 5}
    assert means["A"] > means["B"] > means["C"] > means["F"], means
    assert by_grade.get("A+"), "no A+ prospect in any pool"
    assert min(by_grade["A+"]) >= 60, by_grade["A+"]  # not 28-32
    assert means["A"] >= 62.0, means


def test_future_draft_pool_coherent():
    from database_generator import (
        DATABASE_CONFIGURATIONS, DatabaseGenerator)
    for seed in (1, 2):
        random.seed(seed)
        gen = DatabaseGenerator(DATABASE_CONFIGURATIONS["Default"])
        pool = gen._generate_prospects_pool(1008)
        true = [p.overall_rating() for p in pool]
        assert max(true) >= 66 and 46.0 <= st.mean(true) <= 53.0
        aplus = [p.overall_rating() for p in pool
                 if p.potential_grade == "A+"]
        assert aplus and min(aplus) >= 58, aplus


def test_enhanced_player_grade_coheres_with_ability():
    import potential_bands as pb
    from database_generator import (
        DATABASE_CONFIGURATIONS, DatabaseGenerator)
    from game_classes import PlayerPosition
    gen = DatabaseGenerator(DATABASE_CONFIGURATIONS["Default"])
    for seed in (1, 2, 3):
        random.seed(seed)
        for _ in range(120):
            p = gen._create_enhanced_player(
                18, PlayerPosition.CENTER, 0.55)
            cap = pb.grade_cap(p.potential_grade)
            # No elite ceiling on a raw kid (was: A+ at 28-32 OVR).
            assert not (cap >= 85 and p.overall_rating() < 48), (
                p.potential_grade, p.overall_rating())


def test_salary_curve_monotonic_age_term():
    from game_classes import Player, PlayerPosition
    from player_generator import PlayerGenerator
    gen = PlayerGenerator()

    def sal(age, ovr, seed=1):
        p = Player(first_name="T", last_name="P", age=age,
                   primary_position=PlayerPosition.CENTER)
        return gen.determine_contract_info(
            p, "NHL_ELITE", pricing_overall=float(ovr),
            rng=random.Random(seed))[0]

    vals = [sal(28, ovr) for ovr in range(65, 96)]
    assert vals == sorted(vals), vals        # monotonic in OVR
    assert sal(28, 85) > sal(36, 85)         # age decline, smooth
    assert sal(28, 78) > sal(33, 78) > sal(38, 78)
    # No birthday cliff at the old veteran gate (33) or bridge gate (26).
    assert sal(32, 78) - sal(33, 78) < 600_000
    assert abs(sal(25, 74) - sal(26, 74)) < 900_000
    # Term: longer prime-age term buys UFA years at a higher AAV.
    by_term = {}
    for seed in range(240):
        p = Player(first_name="T", last_name="P", age=28,
                   primary_position=PlayerPosition.CENTER)
        s, yrs, _tw, _ahl = gen.determine_contract_info(
            p, "NHL_ELITE", pricing_overall=88.0,
            rng=random.Random(seed))
        by_term.setdefault(yrs, []).append(s)
    long = [s for y, v in by_term.items() if y >= 7 for s in v]
    short = [s for y, v in by_term.items() if y <= 5 for s in v]
    assert long and short and st.mean(long) > st.mean(short)


def test_generated_salary_no_egregious_inversion():
    from game_classes import Team
    from database_generator import (
        DATABASE_CONFIGURATIONS, DatabaseGenerator,
        seed_prior_season_stats)
    import salary_cap_system as scs
    names = ["Toronto Maple Leafs", "Boston Bruins", "Edmonton Oilers",
             "Buffalo Sabres", "Vegas Golden Knights", "Detroit Red Wings",
             "Montreal Canadiens", "San Jose Sharks"]
    # One league's share runs from 0.2% to 1.5%, so the 1% limit is read
    # over a dozen leagues, not one.
    bad = pairs = 0
    for seed in range(1, 13):
        random.seed(seed)
        gen = DatabaseGenerator(DATABASE_CONFIGURATIONS["Default"])
        teams = []
        for n in names:
            t = Team(n, "City", "Div", "Conf")
            t.roster = gen._generate_cap_targeted_roster(t) or []
            for p in t.roster:
                p.team_name = n
                seed_prior_season_stats(p, n)
            teams.append(t)
        scs.apply_generation_perceived_salaries(teams)
        rows = [(p.overall_rating(), p.contract.salary,
                 scs.generation_pricing_overall(p))
                for t in teams for p in t.roster if p.age > 24]
        # Payroll lands on the public target.
        for t in teams if seed <= 3 else ():
            target = scs._public_payroll_target(t)
            payroll = sum(p.contract.salary for p in t.roster)
            # $2M of slack (Caleb, 2026-12-31): about 2% of the cap.
            assert abs(payroll - target) <= 2_000_000, (n, payroll, target)
        # Band means rise with talent.
        def band(lo, hi):
            s = [sal / 1e6 for ovr, sal, _pr in rows if lo <= ovr <= hi]
            return st.mean(s) if s else None
        assert band(80, 84) > band(70, 79) + 1.0, seed
        assert band(85, 99) > band(80, 84) + 2.0, seed
        assert band(70, 79) > band(60, 69), seed
        # Egregious inversions (5+ OVR better, $1M+ cheaper) are rare.
        inv = tot = 0
        for a in rows:
            for b in rows:
                if a[0] >= b[0] + 5:
                    tot += 1
                    if a[1] < b[1] - 1_000_000:
                        inv += 1
        bad += inv
        pairs += tot
        if seed > 3:
            continue
        assert _corr([r[0] for r in rows],
                     [r[1] for r in rows]) > 0.65, seed
        # Fog preserved: pricing misses truth by a few OVR, not zero.
        err = st.pstdev([pr - ovr for ovr, _sal, pr in rows])
        assert 1.5 <= err <= 5.0, (seed, err)
    assert bad / pairs < 0.01, (bad, pairs)


def test_backfill_demotes_surplus_general_manager():
    from game_classes import Staff, StaffRole, Team
    from database_generator import backfill_team_staff
    team = Team("Old Save GM", "City", "Div", "Conf")
    farm_gm = Staff("Farm", "GM", StaffRole.GENERAL_MANAGER,
                    assignment="ahl")
    team.staff = [
        Staff("NHL", "GM", StaffRole.GENERAL_MANAGER,
              assignment="nhl"),
        farm_gm,
        Staff("NHL", "Boss", StaffRole.HEAD_COACH, assignment="nhl"),
    ]
    backfill_team_staff(SimpleNamespace(teams=[team],
                                        free_agent_staff=[]))
    gms = [s for s in team.staff
           if s.role == StaffRole.GENERAL_MANAGER]
    assert len(gms) == 1 and gms[0].first_name == "NHL"
    # Demoted, not deleted: same person, assistant GM, still on farm.
    assert farm_gm in team.staff
    assert farm_gm.role == StaffRole.ASSISTANT_GENERAL_MANAGER
    assert farm_gm.assignment == "ahl"
    # Idempotent: a second backfill adds no second GM either.
    backfill_team_staff(SimpleNamespace(teams=[team],
                                        free_agent_staff=[]))
    assert sum(1 for s in team.staff
               if s.role == StaffRole.GENERAL_MANAGER) == 1


def test_ensure_ahl_front_office_one_gm():
    from game_classes import Staff, StaffRole, Team
    import reputation_system as rs
    # Legacy save: farm GM still holds the GENERAL_MANAGER role.
    team = Team("Legacy GM", "City", "Div", "Conf")
    farm_gm = Staff("Farm", "GM", StaffRole.GENERAL_MANAGER,
                    assignment="ahl")
    team.staff = [
        Staff("NHL", "GM", StaffRole.GENERAL_MANAGER,
              assignment="nhl"),
        farm_gm,
        Staff("Farm", "Boss", StaffRole.ASSOCIATE_COACH,
              assignment="ahl"),
    ]
    assert rs._ahl_gm_of(team) is farm_gm  # legacy fallback honoured
    assert rs.ensure_ahl_front_office(team) is True
    assert farm_gm.role == StaffRole.ASSISTANT_GENERAL_MANAGER
    assert sum(1 for s in team.staff
               if s.role == StaffRole.GENERAL_MANAGER) == 1
    assert rs._ahl_gm_of(team) is farm_gm
    assert rs.ensure_ahl_front_office(team) is False  # settled
    # Save with no farm front office at all: created as AGM+ahl,
    # never a second GENERAL_MANAGER.
    bare = Team("Bare GM", "City", "Div", "Conf")
    bare.staff = [Staff("NHL", "GM", StaffRole.GENERAL_MANAGER,
                        assignment="nhl")]
    assert rs.ensure_ahl_front_office(bare) is True
    assert sum(1 for s in bare.staff
               if s.role == StaffRole.GENERAL_MANAGER) == 1
    ahl_gm = rs._ahl_gm_of(bare)
    assert ahl_gm is not None
    assert ahl_gm.role == StaffRole.ASSISTANT_GENERAL_MANAGER


if __name__ == "__main__":
    for _n, _f in sorted(list(globals().items())):
        if _n.startswith("test_"):
            _f()
            print(_n, "OK")
