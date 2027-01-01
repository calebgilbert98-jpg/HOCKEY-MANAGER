"""Quick-fix queue, batch 18: records, camp, buyouts, schedule, memory."""
import os
import random
import sys
from datetime import date
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import game_classes as gc  # noqa: E402


def _skater(first="A", last="One", age=25, **stats):
    p = gc.Player(first, last, age, "Canada",
                  gc.PlayerPosition.CENTER)
    for key, value in stats.items():
        setattr(p.stats, key, value)
    return p


def _league(*players):
    team = gc.Team("Boston Bruins", city="Boston", division="Atlantic",
                   conference="Eastern")
    team.roster = list(players)
    return NS(teams=[team], season_year=2026, current_date=date(2027, 3, 1),
              revolutionary_state=None), team


def test_a_record_is_announced_once_and_then_grows():
    from nhl_records import RecordManager
    man = _skater(games_played=70, goals=93, assists=10)
    league, _team = _league(man)
    book = RecordManager(league)
    fell = book.check_day()
    assert [r["record_type"] for r in fell if not r["is_rookie_record"]] \
        == ["single_season_goals"]
    assert "Wayne Gretzky" in fell[0]["previous"]
    man.stats.games_played, man.stats.goals = 71, 95
    assert book.check_day() == []
    held = book.nhl_records.get_record("single_season_goals").single_season
    assert (held.player_name, held.value, held.season) \
        == ("A One", 95, "2026-27")
    # The league carries it: a manager made after a load knows it.
    again = RecordManager(league)
    assert again.nhl_records.get_record(
        "single_season_goals").single_season.value == 95
    assert again.check_day() == []


def test_streaks_and_hat_tricks_follow_the_season_line():
    from nhl_records import RecordManager
    man = _skater()
    book = RecordManager(_league(man)[0])
    for goals, assists in ((1, 0), (3, 0), (0, 1)):
        man.stats.games_played += 1
        man.stats.goals += goals
        man.stats.assists += assists
        book.check_day()
        book.check_day()                    # a day off moves nothing
    assert (man.current_point_streak, man.current_goal_streak) == (3, 0)
    assert (man.longest_goal_streak, man.hat_tricks_season) == (2, 1)
    man.stats.games_played += 1
    book.check_day()
    assert man.current_point_streak == 0


def test_the_record_file_round_trips(tmp_path):
    from nhl_records import NHL_Records
    book = NHL_Records()
    path = str(tmp_path / "records.json")
    book.save_records_to_file(path)
    other = NHL_Records()
    other.records = {}
    other.load_records_from_file(path)
    assert other.records["single_season_goals"].single_season.value == 92
    assert other.records["single_season_goals"].rookie_record.value == 76


def test_a_june_buyout_prices_the_seasons_still_to_come():
    from buyout_math import buyout_schedule, first_season
    man = _skater(age=30)
    man.contract = gc.Contract(salary=6_000_000, years_remaining=3)
    june, july = date(2027, 6, 20), date(2027, 7, 2)
    assert buyout_schedule(man, june)[2] == 4
    assert buyout_schedule(man, july)[2] == 6
    man.contract.years_remaining = 1
    assert buyout_schedule(man, june)[3] == []      # it ends this month
    assert first_season(2026, june) == 2027
    assert first_season(2026, date(2027, 1, 5)) == 2026


def test_every_name_of_a_club_finds_its_row():
    import manager_career
    import media_engine
    import trade_engine
    from nhl_teams import NHL_TEAMS, for_club, same_club
    from team_identity_system import _DEFAULT_ACCENT, accent_for_team
    from database_generator import NHL_TEAMS as generated
    assert sorted(NHL_TEAMS) == sorted(generated)
    for name in generated:
        assert accent_for_team(name) != _DEFAULT_ACCENT, name
        assert trade_engine._team_locale(NS(team_name=name))[1], name
        assert for_club(manager_career._TEAM_CITIES, name), name
        assert for_club(media_engine.MARKET_PROFILES, name), name
        assert media_engine.reporters_for(name, NS()), name
    assert same_club("New York Rangers", "NY Rangers")
    assert for_club({"Boston Bruins": 1}, "Nobody") is None


def test_rule_sheet_edits_are_read_as_what_they_are():
    from league_rule_sheets import RuleSheet, RuleSheetBook
    book = RuleSheetBook([RuleSheet("NHL", effective_from_season=2026)])
    assert book.edit_field("NHL", 2026, "games_per_team", "80") == (True, [])
    assert book.resolve("NHL", 2026).games_per_team == 80
    ok, why = book.edit_field("NHL", 2026, "games_per_team", "many")
    assert not ok and "many" in why[0]
    assert book.edit_field("NHL", 2026, "shootout", "no")[0]
    assert book.resolve("NHL", 2026).shootout is False
    assert not book.add_era(RuleSheet("NHL", effective_from_season=2020))[0]
    assert book.add_era(RuleSheet("NHL", effective_from_season=2030))[0]
    assert book.resolve("NHL", 2029).effective_to_season == 2029


def test_league_memory_keeps_the_playoffs_and_counts_only_what_was_shown():
    import league_memory as lm
    memory = lm.LeagueMemory(2026)
    memory.record_playoff_series("A", "B", season=2026, series_score="4-3")
    for _ in range(lm.MAX_EVENTS + 5):
        memory.record_blowout("C", "D", season=2026, goals_for=8,
                              goals_against=1)
    assert memory.event_count() == lm.MAX_EVENTS
    assert memory.events_between("A", "B")
    memory.story_hooks_for_matchup("A", "B")
    assert memory.surfacing_report()["hooks_surfaced"] == 0
    memory.callback_lines("A", "B")
    assert memory.surfacing_report()["hooks_surfaced"] > 0
    blob = memory.to_dict()
    blob.pop("current_season")
    assert lm.LeagueMemory.from_dict(blob).current_season == 2026
    short = lm.LeagueMemory(2026).record_playoff_series(
        "A", "B", season=2026, games=3)
    assert "--" not in short["summary"]


def test_schedule_repairs_keep_to_the_calendar():
    import nhl_schedule_rules as rules
    clubs = [NS(team_name=n) for n in "ABCDEFGH"]

    def game(day, home, away):
        return {"date": day, "home_team": clubs[home], "away_team": clubs[away]}

    games = [game(date(2026, 12, 21), 0, 1), game(date(2026, 12, 22), 0, 2),
             game(date(2026, 12, 23), 0, 3), game(None, 4, 5),
             game(None, 4, 6)]
    fixed, _bad = rules.enforce_schedule(games, 2026, games_per_team=3)
    days = sorted(g["date"] for g in fixed if g["date"])
    assert rules._max_streak(rules._team_dates(fixed)["A"]) <= 2
    assert not any(rules._is_dark_date(d) for d in days)
    assert rules.SEASON_END == (4, 25)


def test_poaching_rolls_on_the_callers_dice():
    from staff_poaching import _accepts
    coach = NS(ambition="climb", reputation=70)
    assert _accepts(coach, "climb", 50, NS(random=lambda: 0.0))
    assert not _accepts(coach, "climb", 50, NS(random=lambda: 0.99))


def test_payroll_counts_the_farm_at_its_own_wage():
    team = gc.Team("Boston Bruins", city="Boston", division="Atlantic",
                   conference="Eastern")
    two_way, one_way = _skater(), _skater()
    two_way.contract = gc.Contract(salary=900_000, years_remaining=1,
                                   two_way=True, ahl_salary=100_000)
    one_way.contract = gc.Contract(salary=1_500_000, years_remaining=1)
    team.ahl_roster = [two_way, one_way]
    import club_finances
    assert team.organizational_cash() == 1_600_000
    assert club_finances._payroll_cash(team) == 1_600_000
