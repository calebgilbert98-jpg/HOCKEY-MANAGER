"""Development rules stay connected to the game (PD-63, Chris).

Each of these once existed in code that nothing ran, or ran and changed
nothing. Run: python -m pytest tests/test_development_wiring.py -q
"""
import contextlib
import datetime
import io
import os
import random
import sys
from types import SimpleNamespace as NS

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import ahl_system as ahl  # noqa: E402
import coach_records  # noqa: E402
import game_classes as gc  # noqa: E402
import manager_career  # noqa: E402
import roster_limits as rl  # noqa: E402
from game_classes import PlayerPosition, PlayerStats, StaffRole  # noqa: E402


@pytest.fixture(scope="module")
def gm():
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


def nhl(gm):
    return [t for t in gm.league.teams
            if t.league_name == "National Hockey League"]


def skaters(team, farm=True):
    return [p for p in (team.ahl_roster if farm else team.roster)
            if p.primary_position != PlayerPosition.GOALIE]


def farm_line(player, games, ratio):
    """Give him a farm season at ``ratio`` times what is expected."""
    points = round(games * ahl._expected_ahl_ppg(player) * ratio)
    player.ahl_stats = PlayerStats()
    player.ahl_stats.games_played = games
    player.ahl_stats.goals = points // 3
    player.ahl_stats.assists = points - points // 3


# --- coaches ---------------------------------------------------------------

def test_every_club_has_a_head_coach(gm):
    for team in nhl(gm):
        coach = team.head_coach
        assert coach is not None, team.team_name
        assert coach.role == StaffRole.HEAD_COACH
        farm = team.bench_boss("ahl")
        assert farm is not None and farm.assignment == "ahl"
        assert farm is not coach


def test_monthly_growth_uses_the_right_bench_and_pace(gm, monkeypatch):
    calls = []
    from player_development_system import PlayerDevelopmentEngine as Engine
    monkeypatch.setattr(
        Engine, "process_monthly_development",
        lambda self, player, coach=None, team=None, pace=1.0, today=None:
        calls.append((player.id, coach, team, pace)) or {})
    team = gm.user_team
    for unit in manager_career.TRAINING_UNITS:
        gm.career.training.set_unit(unit, "Intense", "Balanced")
    monkeypatch.setattr(gm, "rookie_development_rate", 1.5, raising=False)
    gm._process_monthly_development()
    seen = {pid: (coach, pace) for pid, coach, t, pace in calls
            if t is team}
    veteran = next(p for p in team.roster if p.age > 23)
    kid = next(p for p in team.ahl_roster if p.age <= 23)
    assert seen[veteran.id][0] is team.head_coach
    assert seen[kid.id][0] is team.bench_boss("ahl")
    assert seen[veteran.id][1] > 1.0        # intense training pays off
    assert seen[kid.id][1] == 1.5           # Rookie Development setting


def test_a_new_career_is_real_from_day_one(gm):
    """It was a stand-in until the first save was loaded."""
    career = gm.career
    assert isinstance(career, manager_career.CareerState)
    career.training.set_preset("Attacking Blitz")
    assert career.training.weekly_effects()["development_mult"] > 1.0
    career.training.set_preset("Balanced Week")
    lost = career.board.season_losses
    career.board.record_result(False, False, True)
    assert career.board.season_losses == lost + 1


def test_pace_speeds_growth_and_never_decline(monkeypatch, gm):
    from player_development_system import PlayerDevelopmentEngine as Engine
    engine = Engine()
    kid = next(p for p in skaters(gm.user_team) if p.age <= 21)
    monkeypatch.setattr(kid, "_potential_cap", lambda: 90, raising=False)
    monkeypatch.setattr(kid, "skating", 60)

    def ups(pace):
        random.seed(5)
        return sum(engine.calculate_attribute_development(
            kid, "skating", pace=pace) for _ in range(6000))

    assert ups(1.5) > ups(1.0) > ups(0.7) > 0


def test_only_the_champion_wins_the_cup():
    teams = [NS(team_name=n) for n in ("A", "B", "C", "D")]
    done = dict(is_complete=True)
    bracket = NS(playoff_series={
        "division_finals": [NS(team1=teams[0], team2=teams[2],
                               round_name="Division Finals", **done)],
        "stanley_cup_final": [NS(team1=teams[0], team2=teams[1],
                                 round_name="Stanley Cup Final", **done)]})
    got = [coach_records.playoff_result_for_team(t, bracket, teams[0])
           for t in teams]
    assert got == ["Won Stanley Cup", "Lost Stanley Cup Final",
                   "Lost Division Finals", "Missed playoffs"]


def test_coaches_are_graded_against_their_peers(gm):
    clubs = nhl(gm)[:8]
    league = NS(teams=clubs)

    def year(weight, goalie=0.0):
        return {"weight": weight, "goalie_weight": goalie,
                "headline": ("X", 3, 70, False)}

    stories = {t.team_name: {"nhl": year(4.0), "ahl": year(10.0)}
               for t in clubs}
    stories[clubs[0].team_name]["ahl"] = year(20.0, goalie=6.0)
    gc._grade_staff_stories(league, stories)

    def score(team, role):
        coach = next(s for s in team.staff if s.role == role
                     and s.assignment == "ahl")
        return gc._staff_season_score(coach, team.team_name, stories, {})

    best = score(clubs[0], StaffRole.ASSOCIATE_COACH)
    usual = score(clubs[1], StaffRole.ASSOCIATE_COACH)
    assert best > 3.0 and usual <= 0.0
    # A farm goalie coach whose goalies became NHL-ready.
    assert score(clubs[0], StaffRole.GOALIE_COACH) >= 6.0
    assert score(clubs[1], StaffRole.GOALIE_COACH) == 0.0


# --- farm confidence and call-ups -------------------------------------------

def test_farm_rules(gm):
    team = gm.user_team
    men = [p for p in skaters(team) if ahl._overall(p) >= 58]
    kid, vet, slumping = men[0], men[1], men[2]
    for p, age in ((kid, 21), (vet, 29), (slumping, 22)):
        p.age, p.happiness = age, 60
        p.morale = 60
    farm_line(kid, 40, 2.0)
    farm_line(vet, 40, 2.0)
    farm_line(slumping, 40, 0.2)
    kid.stats.games_played = 0
    league = NS(teams=[team])
    notes = ahl.weekly_farm_confidence(league, user_team=team)
    assert kid.morale > 60 and kid.ahl_callup_buzz
    assert any(kid.last_name in n.subject for n in notes)
    assert vet.morale < 60 and vet.happiness < 60
    assert not vet.ahl_callup_buzz
    assert slumping.morale < 60 and slumping.happiness < 60
    # One note a season.
    again = ahl.weekly_farm_confidence(league, user_team=team)
    assert not any(kid.last_name in n.subject for n in again)
    # The veteran ends up in front of the GM.
    vet.happiness = 40
    assert any(p is vet for p, _text in
               manager_career.check_squad_concerns(team))


def test_a_hot_week_is_not_forcing_the_issue(gm):
    kid = [p for p in skaters(gm.user_team) if ahl._overall(p) >= 58][0]
    kid.age = 21
    farm_line(kid, 10, 1.4)
    assert ahl._evaluate_farm_player(kid) == ""
    farm_line(kid, 10, 2.6)
    assert ahl._evaluate_farm_player(kid) == "cook"


def test_expected_scoring_follows_the_league(gm, monkeypatch):
    monkeypatch.setattr(ahl, "_scoring_pace", 0.5)
    for team in nhl(gm):
        for p in skaters(team):
            p.ahl_stats = PlayerStats()
            p.ahl_stats.games_played = 30
            p.ahl_stats.goals = 10
    ahl.refresh_scoring_pace(gm.league)
    men = [p for t in nhl(gm) for p in skaters(t)]
    got = sum(10 for _ in men)
    want = sum(30 * ahl._scoring_pace * ahl._scoring_weight(p) for p in men)
    assert abs(got / want - 1.0) < 0.01


def test_same_kid_different_week_different_number(gm):
    team = gm.user_team
    men = skaters(team)
    low, high = men[3], men[4]
    for p in (low, high):
        p.ahl_stats = PlayerStats()
        p.ahl_callup_buzz = False
    low.morale = 20
    before = rl.callup_case(low, team)
    low.ahl_callup_buzz = True
    low.morale = 95
    after = rl.callup_case(low, team)
    assert after - before >= 1.0
    assert abs(after - rl._overall(low)) <= rl.CALLUP_SWING
    assert "farm" in rl.callup_reason(low, team).lower()


def test_hot_farmhand_is_called_first(gm):
    team = gm.user_team
    for p in team.ahl_roster:
        p.ahl_callup_buzz, p.ahl_stats = False, PlayerStats()
        p.morale = p.confidence = 70
    # Ranked in an ordinary week, so being ahead has to come from the heat.
    # (Twice: the first look fills in how each man gets on with the coach.)
    rl.recall_candidates(team, 1, 0)
    cands = [p for p in rl.recall_candidates(team, 1, 0)
             if p.primary_position != PlayerPosition.GOALIE]
    top = rl._overall(cands[0])
    near = next(p for p in cands[1:] if top - 3 <= rl._overall(p) <= top)
    # Only his farm form changes: his mood also moves how he gets on with
    # the coach, which can pull the other way.
    near.ahl_callup_buzz = True
    hot = rl.recall_candidates(team, 1, 0).index(near)
    near.ahl_callup_buzz = False
    near.ahl_stats = PlayerStats()
    near.ahl_stats.games_played = 40
    cold = rl.recall_candidates(team, 1, 0).index(near)
    assert hot < cold


# --- momentum --------------------------------------------------------------

@pytest.mark.parametrize("engine", ("quick", "watch"))
def test_momentum_follows_every_kind_of_game(gm, engine):
    home, away = nhl(gm)[3], nhl(gm)[7]
    men = home.roster + away.roster
    for p in men:
        p.recent_game_grades = []
    with contextlib.redirect_stdout(io.StringIO()):
        if engine == "quick":
            gm._simulate_game_lightweight(home, away)
        else:
            from spatial_hockey_engine import SpatialHockeySim
            SpatialHockeySim(home, away, seed=3).run()
    graded = [p for p in men if p.recent_game_grades]
    assert len(graded) >= 36
    assert all(len(p.recent_game_grades) == 1 for p in graded)
    assert any(p.primary_position == PlayerPosition.GOALIE for p in graded)
