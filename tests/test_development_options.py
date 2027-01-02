"""Every option on the development screens changes how a player develops
(PD-124, Che).

Before this, goalies got almost nothing from any program, "Position-Specific
Skills" was a checking drill for everyone, schedules vanished on a reload,
and the skills, skating, conditioning and video coaches taught nobody.
Run: python -m pytest tests/test_development_options.py -q
"""
import json
import os
import random
import statistics
import sys
from datetime import date, timedelta
from types import SimpleNamespace as NS

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "mp_adversarial")]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import auto_resolve  # noqa: E402
import coach_practice as cp  # noqa: E402
import development_authority as da  # noqa: E402
import enhanced_practice_system as eps  # noqa: E402
import position_training as pt  # noqa: E402
import reputation_system as rs  # noqa: E402
from fakeapp import make_player, make_team  # noqa: E402
from game_classes import PlayerPosition as Pos, Staff, StaffRole  # noqa: E402

PT, PI = eps.PracticeType, eps.PracticeIntensity
GROUPS = (Pos.CENTER, Pos.LEFT_WING, Pos.RIGHT_DEFENSE, Pos.GOALIE)


@pytest.fixture
def today():
    eps._SHARED_PLAYER_HISTORIES.clear()
    eps.ACTIVE_TRAINING_PROGRAMS.clear()
    day = [date(2026, 10, 1)]
    rs.register_date_provider(lambda: day[0])
    yield day
    rs.register_date_provider(None)
    eps._SHARED_PLAYER_HISTORIES.clear()
    eps.ACTIVE_TRAINING_PROGRAMS.clear()


def young(pid, pos=Pos.CENTER, age=20):
    random.seed(pid)
    p = make_player(pid, age=age, pos=pos)
    for attr, value in list(vars(p).items()):
        if type(value) is int and attr in RATED:
            setattr(p, attr, 55)
    p.potential_grade = p.true_potential_grade = "A"
    return p


RATED = ({a for d in eps.SKATER_DRILLS.values() for a in d}
         | {a for d in eps.GOALIE_DRILLS.values() for a in d}
         | {a for d in eps.POSITION_DRILLS.values() for a in d}
         | {a for pos in GROUPS
            for a in make_player(0, pos=pos)._ovr_attributes()})


def staffer(role, rating):
    s = Staff("Pat", role.name, role)
    for attr in vars(s).copy():
        if attr in TEACHING:
            setattr(s, attr, rating)
    return s


TEACHING = {a for d in cp.DRILL_SPECIALTY.values() for a in d} | {
    "player_development", "coaching_forwards", "coaching_defensemen",
    "coaching_goalies", "working_with_youngsters", "adaptability"}


@pytest.mark.parametrize("pos", GROUPS)
@pytest.mark.parametrize("focus", list(eps.FOCUS_TO_PRACTICE_TYPE))
def test_every_focus_builds_something_he_is_rated_on(today, pos, focus):
    player = young(1, pos)
    before = {a: getattr(player, a) for a in player._ovr_attributes()}
    eps.PracticeEngine().execute_practice(
        player, eps.FOCUS_TO_PRACTICE_TYPE[focus], PI.MODERATE)
    assert any(getattr(player, a) > v for a, v in before.items())


def test_no_two_focuses_are_the_same_work():
    for pos in GROUPS:
        player = young(1, pos)
        drills = [tuple(sorted(eps.drill_skills(player, d).items()))
                  for d in eps.FOCUS_TO_PRACTICE_TYPE.values()]
        assert len(set(drills)) == len(drills), pos


def test_position_work_depends_on_the_position():
    got = {pos: set(eps.drill_skills(young(1, pos), PT.POSITION))
           for pos in GROUPS}
    assert "faceoffs" in got[Pos.CENTER]
    assert "shot_blocking" in got[Pos.RIGHT_DEFENSE]
    assert "goaltending" in got[Pos.GOALIE]
    assert len({frozenset(v) for v in got.values()}) == 4


def test_harder_work_gains_more_and_costs_more(today):
    last = (0, 0)
    for n, intensity in enumerate(PI):
        player = young(5)
        player.id = n
        random.seed(2)
        s = eps.PracticeEngine().execute_practice(
            player, PT.SHOOTING, intensity)
        assert (s.skill_gain, s.fatigue_cost) > last
        assert s.skill_gain > last[0] and s.fatigue_cost > last[1]
        last = (s.skill_gain, s.fatigue_cost)


def grown(work, age, attrs, n=60):
    """Average yearly change of ``attrs`` and of his overall."""
    skill, overall = [], []
    for seed in range(n):
        p = young(7, age=age)
        if age < 30:
            p.development_arc = "standard"
        if work:
            da.log_work(p, dict.fromkeys(attrs, 1.0), work)
        start = {a: getattr(p, a) for a in attrs}
        was = p.overall_rating()
        random.seed(seed)
        p.age_one_year()
        skill.append(statistics.mean(getattr(p, a) - start[a]
                                     for a in attrs))
        overall.append(p.overall_rating() - was)
    return statistics.mean(skill), statistics.mean(overall)


def test_training_steers_the_years_growth_without_adding_to_it():
    skills = ["shooting", "shooting_accuracy", "shooting_power"]
    idle, idle_overall = grown(0, 20, skills)
    some, _ = grown(da.FULL_SEASON_WORK / 3, 20, skills)
    full, full_overall = grown(da.FULL_SEASON_WORK, 20, skills)
    assert idle * 1.1 < some < full
    assert full > idle * 1.5
    assert full_overall == pytest.approx(idle_overall, abs=0.6)


def test_a_veteran_holds_the_skills_he_trains():
    skills = ["skating", "shooting", "passing", "vision"]
    idle, _ = grown(0, 36, skills)
    worked, _ = grown(da.FULL_SEASON_WORK, 36, skills)
    assert idle < worked * 1.5 < 0


def test_work_is_settled_once(today):
    p = young(3)
    eps.PracticeEngine().execute_practice(p, PT.SKATING, PI.MODERATE)
    assert p.dev_ledger["work"]["skating"] > 0
    assert da.eos_settlement(p)["work"]["skating"] > 0
    assert not da.eos_settlement(p)["work"]


def test_the_screen_says_when_training_cannot_add(today):
    p = young(3)
    assert da.room_to_grow(p)[0]
    da.grant_many(p, {"shooting": 9, "passing": 9}, "practice")
    assert not da.room_to_grow(p)[0]
    done = young(4)
    done._potential_cap = lambda: 40
    assert "ceiling" in da.room_to_grow(done)[1]


@pytest.mark.parametrize("role,drill", [
    (StaffRole.SKILLS_COACH, "position_skills"),
    (StaffRole.SKILLS_COACH, "shooting"),
    (StaffRole.SKATING_COACH, "skating"),
    (StaffRole.CONDITIONING_COACH, "conditioning"),
    (StaffRole.STRENGTH_COACH, "conditioning"),
    (StaffRole.VIDEO_COACH, "hockey_iq"),
    (StaffRole.POWER_PLAY_COACH, "passing"),
    (StaffRole.PENALTY_KILL_COACH, "defense")])
def test_a_specialist_runs_his_drill_and_it_shows(role, drill):
    team, player = make_team("A", n_players=0), young(1)
    bench = staffer(StaffRole.ASSISTANT_COACH, 60)
    team.staff = [bench]
    without = cp.practice_breakdown(team, player, drill)["total_mult"]
    ace = staffer(role, 85)
    team.staff = [bench, ace]
    assert cp.session_coach(team, player, drill)[0] is ace
    assert cp.practice_breakdown(team, player, drill)["total_mult"] > without
    other = "teamwork"
    assert cp.session_coach(team, player, other)[0] is bench


@pytest.mark.parametrize("role", [StaffRole[n] for n in (
    "SKILLS_COACH", "SKATING_COACH", "CONDITIONING_COACH", "STRENGTH_COACH",
    "VIDEO_COACH")])
def test_each_development_chair_counts_in_yearly_growth(role):
    teams = []
    for i in range(6):
        t = make_team(f"T{i}", n_players=0)
        t.league_name = "NHL"
        t.staff = [staffer(StaffRole.HEAD_COACH, 65)] + [
            staffer(StaffRole(r), 65) for r in cp.DEVELOPMENT_CHAIRS]
        teams.append(t)
    key = (id(teams[0]), "nhl", "offense", True)

    def with_chair(rating):
        keep = [s for s in teams[0].staff if s.role != role]
        teams[0].staff = keep + ([staffer(role, rating)] if rating else [])
        table = cp.season_teaching(teams)
        assert statistics.mean(table.values()) == pytest.approx(1.0, abs=.001)
        return table[key]

    assert with_chair(90) > with_chair(65) > with_chair(None)
    # The card shows the number the game uses.
    assert staffer(role, 88).overall_rating == pytest.approx(88, abs=1)


def test_a_schedule_survives_a_save(today):
    team = make_team("A", n_players=0)
    team.roster = [young(1)]
    eng = eps.PracticeEngine()
    eng.schedule_practice(team.roster[0], PT.POSITION, PI.LIGHT, 6, per_week=3)
    eng.process_scheduled_practices(NS(teams=[team]), today[0])
    eps.load_histories(json.loads(json.dumps(eps.dump_histories())))
    for _ in range(6):
        today[0] += timedelta(days=1)
        eng.process_scheduled_practices(NS(teams=[team]), today[0])
    left = eng.get_player_history(team.roster[0].id).current_schedule
    assert left["per_week"] == 3 and left["sessions_remaining"] == 3


def test_a_schedule_leaves_sunday_to_the_weekly_program(today):
    team = make_team("A", n_players=0)
    team.roster = [young(1)]
    pid = team.roster[0].id
    eng = eps.PracticeEngine()
    eng.schedule_practice(team.roster[0], PT.SKATING, PI.LIGHT, 7)
    sunday = today[0] = date(2026, 10, 4)
    eps.ACTIVE_TRAINING_PROGRAMS[pid] = {"focus": "Skating & Speed"}
    assert eng.process_scheduled_practices(NS(teams=[team]), sunday) == 0
    today[0] += timedelta(days=1)
    assert eng.process_scheduled_practices(NS(teams=[team]), today[0]) == 1


def test_position_training_goes_on_every_week(today):
    team = make_team("A", n_players=0)
    p = young(1, Pos.LEFT_WING)
    team.roster = [p]
    pt.start_position_training(p, "C")
    assert eps._SHARED_PLAYER_HISTORIES     # or the daily tick never runs
    known, sessions = pt.get_familiarity(p, "C"), 0
    for _ in range(28):
        eps.PracticeEngine().process_scheduled_practices(
            NS(teams=[team]), today[0])
        now = pt.get_familiarity(p, "C")
        sessions += now > known
        known = now
        today[0] += timedelta(days=1)
    assert sessions == 4
    pt.stop_position_training(p)
    assert pt.run_weekly_position_training([(p, team)], today[0]) == 0


def test_a_good_skills_coach_teaches_positions_faster():
    team = make_team("A", n_players=0)
    team.staff = [staffer(StaffRole.HEAD_COACH, 50)]
    plain = cp.position_teaching(team)
    team.staff.append(staffer(StaffRole.SKILLS_COACH, 90))
    assert cp.position_teaching(team) > plain


def test_the_coach_reads_real_fatigue_and_goalie_skills(today):
    team = make_team("A", n_players=0)
    tired, goalie = young(1), young(2, Pos.GOALIE)
    goalie.glove_hand = 30
    team.roster = [tired, goalie]
    eng = eps.PracticeEngine()
    eng.get_player_history(tired.id).current_fatigue = 75
    assert auto_resolve.auto_run_practice(team)[0] == 2
    last = lambda p: eng.get_player_history(p.id).recent_sessions[-1]  # noqa
    assert last(tired).intensity is PI.LIGHT
    assert last(goalie).practice_type is PT.SHOOTING
    assert goalie.glove_hand > 30
