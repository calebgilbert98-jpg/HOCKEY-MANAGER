"""Good staffs grow better players, and computer clubs keep a full staff
(PD-120, Che).

Before this, a club of 95-rated coaches grew its kids no faster than a club
of 40-rated ones, and clubs fell from 32 staff to about six in six summers.
Run: python -m pytest tests/test_staff_quality_growth.py -q
"""
import contextlib
import copy
import datetime
import io
import os
import random
import statistics
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import coach_practice as cp  # noqa: E402
import staff_market as sm  # noqa: E402
from game_classes import StaffRole, is_human_managed  # noqa: E402

TEACHING = ("coaching_forwards", "coaching_defensemen", "coaching_goalies",
            "player_development", "working_with_youngsters",
            "technical_coaching", "tactical_knowledge", "discipline",
            "mental_coaching", "attacking_coaching", "defensive_coaching")
JULY = datetime.date(2027, 7, 1)


@pytest.fixture(scope="module")
def built():
    random.seed(11)
    with contextlib.redirect_stdout(io.StringIO()):
        from game_manager import GameManager
        game = GameManager()
        game._headless_sim = True
        game.apply_startup_settings({
            "database_size": "Small", "fantasy_draft": False,
            "user_league": "NHL", "gm_name": "T",
            "playoff_format": "divisional"})
        game.set_user_team("Detroit Red Wings")
        game.setup_new_game()
    return game


@pytest.fixture
def league(built):
    """A fresh copy, so no test sees another's hires."""
    return copy.deepcopy(built.league)


def nhl(league):
    return [t for t in league.teams
            if t.league_name == "National Hockey League"]


def teach(team, rating, level=None, role=None):
    for s in team.staff:
        if level and s.assignment != level or role and s.role != role:
            continue
        for attr in TEACHING:
            setattr(s, attr, rating)


def grown(player, factor, years=3):
    """Average growth over the same dice, whatever the factor."""
    out = []
    for seed in range(12):
        p = copy.deepcopy(player)
        start = p.overall_rating()
        for year in range(years):
            random.seed(seed * 100 + year)
            p.age_one_year(coach_factor=factor)
        out.append(p.overall_rating() - start)
    return statistics.mean(out)


def test_a_good_bench_outgrows_a_bad_one(league):
    good, bad = nhl(league)[:2]
    teach(good, 90)
    teach(bad, 45)
    table = cp.season_teaching(league.teams)
    kids = sorted((p for p in good.ahl_roster if p.age <= 20),
                  key=lambda p: p.overall_rating() - p._potential_cap())[:6]
    assert kids
    fast = slow = 0.0
    for kid in kids:
        fast += grown(kid, cp.season_teaching_for(table, good, "ahl", kid))
        slow += grown(kid, cp.season_teaching_for(table, bad, "ahl", kid))
    assert fast > slow * 1.2


def test_no_coach_lifts_a_ceiling(league):
    kid = min((p for t in nhl(league) for p in t.ahl_roster if p.age <= 20),
              key=lambda p: p.overall_rating())
    cap = kid._potential_cap()
    for year in range(10):
        random.seed(year)
        kid.age_one_year(coach_factor=cp.SEASON_TEACHING_MAX)
        cap = max(cap, kid._potential_cap())
        assert kid.overall_rating() <= cap + 1


def test_the_league_as_a_whole_grows_no_faster(league):
    teams = nhl(league)
    table = cp.season_teaching(teams)
    assert statistics.mean(table.values()) == pytest.approx(1.0, abs=0.01)
    for team in teams:               # everybody hires stars: nobody gains
        teach(team, 95)
    assert set(cp.season_teaching(teams).values()) == {1.0}


def test_each_player_learns_from_his_own_bench(league):
    team = nhl(league)[0]
    before = cp.season_teaching(league.teams)
    teach(team, 99, level="ahl")
    farm = cp.season_teaching(league.teams)
    key = (id(team), "nhl", "offense", True)
    assert farm[key] == before[key]
    assert farm[(id(team), "ahl", "offense", True)] > 1.0

    for rating in (30, 99):
        teach(team, rating, level="nhl", role=StaffRole.GOALIE_COACH)
        now = cp.season_teaching(league.teams)
        assert now[key] == before[key]
        goalies = now[(id(team), "nhl", "goalie", True)]
        assert goalies > 1.0 if rating == 99 else goalies < 1.0


def test_a_player_with_no_bench_is_unaffected(league):
    player = nhl(league)[0].roster[0]
    assert cp.season_teaching_for({}, None, "", player) == 1.0


def test_the_offseason_uses_the_bench(league, monkeypatch):
    from game_classes import Player
    good, bad = nhl(league)[:2]
    teach(good, 95)
    teach(bad, 35)
    here = {p.id: t for t in (good, bad) for p in t.roster + t.ahl_roster}
    seen = {id(good): [], id(bad): []}
    real = Player.age_one_year

    def spy(self, env_factor=1.0, coach_factor=1.0):
        if self.id in here:
            seen[id(here[self.id])].append(coach_factor)
        return real(self, env_factor=env_factor, coach_factor=coach_factor)

    monkeypatch.setattr(Player, "age_one_year", spy)
    with contextlib.redirect_stdout(io.StringIO()):
        league.end_of_season()
    assert min(seen[id(good)]) > 1.0 > max(seen[id(bad)])


def test_computer_clubs_stay_staffed_within_budget(league):
    random.seed(3)
    teams = nhl(league)
    full = {t.team_name: len(t.staff) for t in teams}
    for _ in range(4):
        with contextlib.redirect_stdout(io.StringIO()):
            league.end_of_season()
    for team in (t for t in teams if not is_human_managed(t)):
        assert len(team.staff) >= full[team.team_name] * 0.8, team.team_name
        assert team.staff_payroll() <= team.staff_budget, team.team_name
        roles = {s.role for s in team.staff if s.assignment == "nhl"}
        assert {StaffRole.GENERAL_MANAGER, StaffRole.HEAD_COACH,
                StaffRole.ASSISTANT_COACH, StaffRole.HEAD_SCOUT} <= roles


def test_nobody_hires_for_the_person_playing(league):
    user, other = nhl(league)[:2]
    user.staff, other.staff = [], []
    assert sm.fill_support_chairs(league, user_team=user, current_date=JULY,
                                  rng=random.Random(1)) > 0
    assert user.staff == []
    assert len(other.staff) > 20


def test_a_broke_club_hires_nobody(league):
    user, other = nhl(league)[:2]
    other.staff, other.staff_budget = [], 0
    sm.fill_support_chairs(league, user_team=user, current_date=JULY,
                           rng=random.Random(1))
    assert other.staff == []
