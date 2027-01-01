"""Playoffs in the leagues besides the NHL and AHL that a GM can run."""
from datetime import date, timedelta
from types import SimpleNamespace as NS
import random

import pytest

import league_playoffs as lp
import managed_leagues as ml
from game_classes import Team

LAST = date(2027, 3, 10)


def _gm(code):
    teams = []
    for i, (name, city) in enumerate(ml.clubs(code)):
        team = Team(team_name=name, city=city, division="", conference="")
        team.league_name = code
        # The list order is the table: the first club finished first.
        team.wins, team.losses, team.games_played = 40 - i, 12 + i, 52
        teams.append(team)
    league = NS(teams=teams, season_year=2026, standings={
        t.team_name: {"Points": 2 * t.wins, "W": t.wins, "RW": t.wins,
                      "GP": 52} for t in teams},
        schedule=[{"date": LAST, "league": code,
                   "home_team": teams[0], "away_team": teams[1]}])
    return NS(league=league, user_team=teams[0], news=[], mail=[],
              current_date=LAST, game_results=[])


@pytest.fixture
def played(monkeypatch):
    """A game is won by the better seed, or by a coin flip."""
    rng = random.Random(4)
    settings = NS(upsets=False)

    def play(self, series):
        first = not settings.upsets or rng.random() < .5
        series.add_game_result(first, {"date": series.next_game_date()})
        return (3, 2) if first else (2, 3)
    monkeypatch.setattr(lp.LeagueBracket, "simulate_playoff_game", play)
    return settings


def _bracket(code):
    gm = _gm(code)
    gm.current_date = LAST + timedelta(days=1)
    return gm, lp._start(gm, code)


@pytest.mark.parametrize("code", sorted(ml.RULES))
def test_the_field_the_byes_and_the_series_lengths(code):
    field, byes, first = ml.RULES[code]["playoffs"]
    gm, bracket = _bracket(code)
    opening = bracket.playoff_series[lp.ROUNDS[0]]
    playing = [t for s in opening for t in (s.team1, s.team2)]
    assert len(playing) == field - byes
    assert {s.series_format for s in opening} == {first}
    resting = gm.league.teams[:byes]
    assert not set(map(id, playing)) & set(map(id, resting))
    assert [s.team1.standings_position for s in opening] \
        == sorted(s.team1.standings_position for s in opening)


@pytest.mark.parametrize("code", sorted(ml.RULES))
@pytest.mark.parametrize("upsets", [False, True])
def test_every_league_finds_one_champion(code, upsets, played):
    played.upsets = upsets
    _gm_, bracket = _bracket(code)
    bracket.play_out()
    sizes = [len(bracket.playoff_series[r]) for r in lp.ROUNDS]
    assert sizes[1:] == [4, 2, 1]
    assert all(s.is_complete and s.series_format == 7
               for r in lp.ROUNDS[1:] for s in bracket.playoff_series[r])
    final = bracket.playoff_series[lp.ROUNDS[-1]][0]
    assert bracket.stanley_cup_champion is final.winner
    if not upsets:
        assert bracket.stanley_cup_champion.standings_position == 1


def test_the_best_club_left_always_meets_the_worst(played):
    played.upsets = True
    _gm_, bracket = _bracket("SHL")
    bracket.play_out()
    for key in lp.ROUNDS[1:]:
        seeds = [(s.team1.standings_position, s.team2.standings_position)
                 for s in bracket.playoff_series[key]]
        left = sorted(x for pair in seeds for x in pair)
        assert seeds == [(left[i], left[-1 - i]) for i in range(len(seeds))]


def test_the_users_year_waits_for_his_own_playoffs(played):
    gm = _gm("SHL")
    assert lp.holds_season(gm)                  # last day of the season
    assert lp._start(gm, "SHL") is None         # not drawn up before it ends
    gm.current_date = LAST + timedelta(days=1)
    bracket = lp._start(gm, "SHL")
    assert lp.holds_season(gm)
    bracket.play_out()
    assert not lp.holds_season(gm)
    gm.user_team = NS(league_name="National Hockey League")
    gm.league.managed_brackets = {}
    assert not lp.holds_season(gm)              # an NHL GM never waits


def test_a_new_year_gets_a_new_bracket(played):
    gm, old = _bracket("SHL")
    old.play_out()
    gm.league.season_year = 2027
    assert lp._start(gm, "SHL") is not old


def test_a_half_played_bracket_survives_a_save(played):
    from save_load_system import GameSaveManager
    gm, bracket = _bracket("Liiga")
    for series in bracket.playoff_series[lp.ROUNDS[0]]:
        bracket.simulate_playoff_game(series)
    saver = GameSaveManager.__new__(GameSaveManager)
    saver.game_manager = gm
    data = lp.dump(saver, gm.league)
    gm.league.managed_brackets = None
    lp.restore(saver, gm.league, data)
    again = gm.league.managed_brackets["Liiga"]

    def look(b):
        return [(s.series_id, s.team1.team_name, s.team2.team_name,
                 s.team1_wins, s.team2_wins, s.series_format)
                for r in lp.ROUNDS for s in b.playoff_series[r]]
    assert look(again) == look(bracket)
    again.app = gm
    again.play_out()
    assert again.stanley_cup_champion is not None
