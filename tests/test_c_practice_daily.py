"""Claude C (2027-01-01), Caleb's ruling: scheduled practices run each
day. process_scheduled_practices only counted sessions down and never
practiced, so "Start Practice Schedule" did nothing.

Includes the full-season wear check Caleb asked for: a season of daily
scheduled practice for a 20-man roster."""
import os
import random
import sys
from datetime import date, timedelta
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "mp_adversarial")]
try:
    import PySide6  # noqa: F401
except ImportError:  # local runs without Qt: the repo's stub is enough
    sys.path.insert(0, os.path.join(ROOT, "qtstub"))

import enhanced_practice_system as eps  # noqa: E402
import reputation_system as rs  # noqa: E402
from fakeapp import make_player, make_team  # noqa: E402

PT, PI = eps.PracticeType, eps.PracticeIntensity


def _setup(n=1, ages=(25,)):
    eps._SHARED_PLAYER_HISTORIES.clear()
    team = make_team("Practice", n_players=0)
    team.roster = [make_player(i, age=ages[i % len(ages)]) for i in range(n)]
    today = [date(2026, 10, 1)]
    rs.register_date_provider(lambda: today[0])
    return team, NS(teams=[team]), today, eps.PracticeEngine()


def _season(eng, league, today, days):
    ran, peak = 0, 0
    for _ in range(days):
        ran += eng.process_scheduled_practices(league, today[0])
        for pid, h in list(eps._SHARED_PLAYER_HISTORIES.items()):
            peak = max(peak, h.current_fatigue)
            if h.current_fatigue > 0:
                eng.recover_fatigue(pid, days=1)   # as the daily tick does
        today[0] += timedelta(days=1)
    return ran, peak


def teardown_function(_f):
    rs.register_date_provider(None)
    eps._SHARED_PLAYER_HISTORIES.clear()


def test_a_schedule_runs_one_session_a_day():
    team, league, today, eng = _setup()
    p = team.roster[0]
    eng.schedule_practice(p, PT.SKATING, PI.LIGHT, 3)
    assert eng.process_scheduled_practices(league, today[0]) == 1
    assert eng.process_scheduled_practices(league, today[0]) == 0  # same day
    assert eng.get_player_history(p.id).total_sessions == 1
    ran, _ = _season(eng, league, today, 5)
    assert ran == 2 and eng.get_player_history(p.id).current_schedule is None


def test_sessions_per_week_are_respected():
    team, league, today, eng = _setup()
    eng.schedule_practice(team.roster[0], PT.SKATING, PI.LIGHT, 6, per_week=2)
    ran, _ = _season(eng, league, today, 7)
    assert ran == 2
    ran, _ = _season(eng, league, today, 14)
    assert ran == 4


def test_injured_day_is_not_used_up_and_host_gate_applies():
    team, league, today, eng = _setup()
    p = team.roster[0]
    eng.schedule_practice(p, PT.SKATING, PI.LIGHT, 2)
    p.is_injured = True
    assert eng.process_scheduled_practices(league, today[0]) == 0
    assert eng.get_player_history(p.id).current_schedule[
        "sessions_remaining"] == 2
    p.is_injured = False
    today[0] += timedelta(days=1)
    stamped = []
    assert eng.process_scheduled_practices(
        league, today[0], gate=lambda pl: (False, "already"),
        stamp=stamped.append) == 0
    assert eng.process_scheduled_practices(
        NS(teams=[team]), today[0] + timedelta(days=1),
        gate=lambda pl: (True, ""), stamp=stamped.append) == 1
    assert stamped == [p]


def test_a_stalled_schedule_ends():
    team, league, today, eng = _setup()
    p = team.roster[0]
    eng.schedule_practice(p, PT.SKATING, PI.LIGHT, 2)
    p.is_injured = True
    _season(eng, league, today, 12)
    assert eng.get_player_history(p.id).current_schedule is None


def test_full_season_of_daily_practice_does_not_wear_the_team_down():
    """197 game days (Oct 1 to mid-April), 20 players aged 20 to 34.

    What it shows: practice fatigue only gates practice (the game sim
    doesn't read it), and the engine's 95 cap holds. A light schedule at
    3 a week never goes past ~40 fatigue and every session runs. A
    moderate one outpaces the 2-a-day recovery, so fatigue sits near the
    cap and only about half the sessions run. Gains stay small (the
    development budget caps them) and morale doesn't move."""
    random.seed(7)
    for intensity, per_week, all_run, max_peak in (
            (PI.LIGHT, 3, True, 60), (PI.MODERATE, 3, False, 95)):
        team, league, today, eng = _setup(20, ages=(20, 25, 30, 34))
        before = {p.id: (p.overall_rating(), getattr(p, "morale", 70))
                  for p in team.roster}
        total = per_week * 28
        for p in team.roster:
            eng.schedule_practice(p, PT.SKATING, intensity, total,
                                  per_week=per_week)
        ran, peak = _season(eng, league, today, 197)
        assert peak <= max_peak
        if all_run:
            assert ran == 20 * total
        else:
            assert 20 * total * 0.3 <= ran < 20 * total
        for p in team.roster:
            ovr0, mor0 = before[p.id]
            assert -1 <= p.overall_rating() - ovr0 <= 3
            assert getattr(p, "morale", 70) >= mor0 - 1
