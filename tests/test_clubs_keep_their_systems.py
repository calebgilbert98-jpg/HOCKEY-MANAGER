"""Clubs open the season playing their own hockey, and knowing it."""
import contextlib
import io
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tactics  # noqa: E402


def _world():
    with contextlib.redirect_stdout(io.StringIO()):
        from game_manager import GameManager
        gm = GameManager()
        gm._headless_sim = True
        gm.apply_startup_settings({
            "database_size": "Small", "user_team": "Boston Bruins",
            "rng_seed": 5})
        gm.set_user_team("Boston Bruins")
        gm.setup_new_game()
    return gm


def test_new_career_has_many_styles_and_rooms_that_know_them():
    import coach_season_meeting as meeting
    from nhl_teams import for_club
    gm = _world()
    clubs = [t for t in gm.league.teams if t is not gm.user_team
             and t.league_name == "National Hockey League"]
    for club in clubs:
        meeting.resolve_ai_season_meeting(club, gm.league, 2026)
        assert club.tactics == for_club(
            tactics.NHL_TEAM_TACTICS, club.team_name, None), club.team_name
        assert club.tactics_familiarity >= 80
    assert len({tuple(sorted(c.tactics.items())) for c in clubs}) >= 12


def _coach(**traits):
    base = dict.fromkeys(
        ("discipline", "motivating", "man_management", "tactical_knowledge",
         "game_preparation", "leadership", "working_with_youngsters",
         "player_development"), 65)
    return NS(**{**base, **traits}, id="c", full_name="C", age=50,
              role=NS(value="Head Coach"))


def _team(coach):
    return NS(team_name="Calgary Flames", staff=[coach], roster=[],
              is_user_team=False, is_human_managed=False)


def test_a_coach_without_a_style_coaches_what_the_club_runs():
    team = _team(_coach())
    before = dict(tactics.ensure_team_tactics(team))
    team.staff = [_coach()]
    team.staff[0].id = "new"
    assert tactics.maybe_install_coach_systems(team) == {}
    assert team.tactics == before and team.tactics_familiarity == 85
    assert team.tactics_installed_by == "new"


def test_a_coach_with_a_style_still_brings_his_own():
    team = _team(_coach())
    tactics.ensure_team_tactics(team)
    team.staff = [_coach(motivating=90, leadership=85)]
    team.staff[0].id = "new"
    assert tactics.maybe_install_coach_systems(team)
    assert team.tactics["ozone"] == "oz_rush"
    assert team.tactics_familiarity == 55
