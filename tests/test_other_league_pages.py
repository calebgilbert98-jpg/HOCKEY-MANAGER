"""The pages a GM outside the NHL opens show his league, not the NHL."""
import os
from datetime import date
from types import SimpleNamespace as NS

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import managed_leagues as ml
from game_classes import Team


def _club(name, league):
    team = Team(team_name=name, city="", division="", conference="")
    team.league_name = league
    return team


def _game(league="SHL"):
    ours = [_club("Lulea HF", league), _club("HV71", league)]
    nhl = [_club("Boston Bruins", "National Hockey League"),
           _club("Buffalo Sabres", "National Hockey League")]
    code = ml.fixture_code(ours[0])
    schedule = [
        {"date": date(2026, 9, 18), "home_team": ours[0],
         "away_team": ours[1], "league": code},
        {"date": date(2026, 9, 24), "home_team": nhl[0],
         "away_team": nhl[1], "league": "NHL", "preseason": True}]
    lg = NS(teams=ours + nhl, schedule=schedule, standings={},
            season_year=2026)
    gm = NS(league=lg, user_team=ours[0], current_date=date(2026, 9, 16),
            game_results=[])
    gm.game_manager = gm
    return gm


def test_the_schedule_lists_the_clubs_own_league():
    from native_ui.screens.schedule import _entry_preseason, _schedule_entries
    gm = _game()
    found = list(_schedule_entries(gm))
    assert [e["league"] for e in found] == ["SHL"]
    assert not _entry_preseason(found[0])       # September, and it counts
    gm.user_team = gm.league.teams[2]
    assert [e["league"] for e in _schedule_entries(gm)] == ["NHL"]


def test_one_table_without_conferences_or_divisions():
    from native_ui.screens import standings
    gm = _game()
    team = gm.user_team
    team.wins, team.bonus_points, team.games_played = 2, 2, 2
    gm.league.standings = {team.team_name: {"W": 2, "L": 0, "OTL": 0,
                                            "RW": 2, "Points": 6}}
    rows, _user = standings._rich_team_rows(gm)
    assert {r["name"] for r in rows} == {"Lulea HF", "HV71"}
    assert standings._standings_views(rows) == ["League Overview"]
    best = next(r for r in rows if r["name"] == "Lulea HF")
    assert best["pt_pct"] == 1.0                # three a game is all of them


def test_the_money_tile_knows_who_has_a_cap():
    label, value, note = ml.money_tile(_club("HV71", "SHL"))
    assert (label, note) == ("PAYROLL", "No salary cap")
    assert ml.money_tile(_club("Boston Bruins", "National Hockey League")
                         )[0] == "CAP SPACE"
    assert ml.playoff_places(_club("HV71", "SHL")) == 10
    assert ml.playoff_places(_club("X", "National Hockey League")) == 0
