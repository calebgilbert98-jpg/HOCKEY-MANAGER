"""The leagues besides the NHL and AHL that a GM can run a club in."""
from collections import Counter
from datetime import date
from types import SimpleNamespace as NS
import random

import managed_leagues as ml
from game_classes import League, Team


def _clubs(code):
    out = []
    for name, city in ml.clubs(code):
        team = Team(team_name=name, city=city, division="", conference="")
        team.league_name = code
        out.append(team)
    return out


def test_each_league_has_real_clubs_and_its_own_season():
    assert "Frolunda HC" in dict(ml.clubs("SHL"))
    for code in ml.RULES:
        names = [n for n, _city in ml.clubs(code)]
        games = ml.fixtures(code, names, 2026)
        played = Counter(x for _d, h, a in games for x in (h, a))
        want = ml.plg.LEAGUES[code]["games"]
        assert set(played.values()) <= {want, want + 1}, code
        assert games[0][0] >= date(2026, 9, 15), code
        for day in {d for d, _h, _a in games}:
            busy = [x for d, h, a in games if d == day for x in (h, a)]
            assert len(busy) == len(set(busy)), (code, day)


def test_the_league_schedule_uses_those_fixtures():
    league = League.__new__(League)
    league.schedule, league.season_year = [], 2026
    league._generate_other_league_schedule(_clubs("SHL"), "SHL")
    assert len(league.schedule) == 14 * 52 / 2
    assert {g["league"] for g in league.schedule} == {"SHL"}


def test_three_points_for_a_regulation_win_where_they_play_for_three():
    from game_manager import GameManager
    league = NS(standings={}, teams=[])
    gm = NS(league=league, game_results=[])
    gm._standings_row = lambda name: GameManager._standings_row(gm, name)
    for code, points in (("SHL", 3), ("KHL", 2)):
        home, away = _clubs(code)[:2]
        league.teams += [home, away]
        GameManager._book_standings(gm, home, away)
        home.update_record("WIN")
        away.update_record("LOSS")
        assert home.points == points
        assert league.standings[home.team_name]["Points"] == points
        GameManager._book_standings(gm, away, home, overtime=True)
        away.update_record("WIN")
        home.update_record("LOSS", overtime=True)
        assert (away.points, home.points) == (2, points + 1)


def test_a_load_keeps_the_third_point():
    import save_repair
    team = _clubs("SHL")[0]
    team.wins = 4
    row = {"W": 4, "L": 0, "OTL": 0, "RW": 3, "ROW": 4, "Points": 11}
    league = NS(teams=[team], standings={team.team_name: row})
    fixer = save_repair._Repairer(league)
    save_repair._repair_standings(fixer, league)
    assert row["Points"] == 11
    assert team.points == 11


def test_players_come_mostly_from_home_and_squads_have_no_cap():
    from roster_limits import active_max
    rng = random.Random(3)
    nations = Counter(ml.nationality("SHL", rng) for _ in range(2000))
    assert .66 < nations["Sweden"] / 2000 < .78
    assert active_max(_clubs("SHL")[0]) == 28
    assert active_max(NS(league_name="National Hockey League")) == 23


def test_the_day_loop_plays_their_games_but_not_the_ahls():
    assert ml.is_played_daily("NHL") and ml.is_played_daily("KHL")
    assert not ml.is_played_daily("AHL")


def test_a_new_career_does_not_hold_them_to_the_nhls_roster_rules():
    from league_structure_validator import validate_live_league
    clubs = _clubs("SHL")
    for club in clubs:
        club.roster = [NS(id=f"{club.team_name}{i}") for i in range(25)]
    report = validate_live_league(NS(teams=clubs, schedule=[],
                                     season_year=2026))
    assert not [i for i in report.issues if i.code == "roster_size"]
