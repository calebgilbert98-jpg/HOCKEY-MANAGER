"""Quick-fix queue, batch 19: fights, fan mood, decision audits, ballots."""
import os
import sys
from datetime import date
from types import SimpleNamespace as NS

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_the_full_sim_uses_the_physicality_layer():
    """The hooks were lost once in a merge and nobody noticed."""
    import ast
    tree = ast.parse(open("simulation.py", encoding="utf-8").read())
    used = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
            and isinstance(n.value, ast.Name) and n.value.id == "_physicality"}
    assert {"apply_fight_consequences", "choose_hit_type"} <= used
    assert len(used) >= 8, sorted(used)


def test_camp_rosters_are_over_the_limit_until_october():
    import roster_limits as rl
    assert rl.camp_rosters_open(date(2026, 9, 20))
    assert not rl.camp_rosters_open(date(2026, 10, 1))
    assert not rl.camp_rosters_open(None)


def test_camp_invites_come_from_the_farm():
    import game_classes as gc
    import save_realism
    club = gc.Team("Boston Bruins", city="Boston", division="Atlantic",
                   conference="Eastern")
    club.league_name = "National Hockey League"

    def men(n, tag):
        out = [gc.Player(f"{tag}{i}", "Man", 22 + i % 8, "Canada",
                         gc.PlayerPosition.CENTER) for i in range(n)]
        for p in out:
            p.contract = gc.Contract(salary=800_000, years_remaining=2)
        return out

    club.roster, club.ahl_roster = men(23, "N"), men(15, "F")
    save_realism._invite_camp_bodies(NS(teams=[club]), 2026)
    assert len(club.roster) > 23
    assert len(club.roster) + len(club.ahl_roster) == 38
    assert not {p.id for p in club.roster} & {p.id for p in club.ahl_roster}


def test_replay_knows_overtime_from_the_shootout():
    from native_ui.screens import replay
    label = replay._period_label
    assert [label(4), label(5), label(5, True), label(6, True)] \
        == ["OT", "SO", "2OT", "3OT"]
    assert replay._is_playoff({"date": date(2027, 5, 2)})
    assert not replay._is_playoff({"date": date(2027, 4, 10)})
    assert not replay._is_playoff({"date": date(2026, 10, 10)})


def test_replay_sides_come_from_the_lines_of_that_game():
    from native_ui.screens import replay
    man = NS(id=7)
    home = NS(team_name="H", roster=[])
    away = NS(team_name="A", roster=[man])      # traded there since
    result = {"home_team": home, "away_team": away,
              "lines": {"H": {"forwards": [[7, 8, 9]]}, "A": {}}}
    assert replay._side_lookup(result)["7"] == 0


def test_wrapped_remembers_the_club_and_mood_of_that_year():
    from native_ui.screens import season_wrapped as sw
    old = NS(team_name="Boston Bruins", roster=[])
    now = NS(team_name="Dallas Stars", roster=[])
    record = {"year": 2026, "gm_season": {
        "club": "Boston Bruins", "board": 61, "expectation": "playoffs",
        "fans": 70.5}, "standings": [
            {"team": "Boston Bruins", "w": 40, "l": 30, "otl": 12}]}
    gm = NS(user_team=now, league=NS(teams=[old, now]),
            league_history=NS(seasons=[record]))
    game = NS(user_team=now, game_manager=gm, league_history=gm.league_history)
    assert sw._gm_club(game, 2026) is old
    assert sw._gm_club(game, 2025) is now
    assert sw._board_fan(game, 2026) == (61, "playoffs", 70.5)
    assert sw.completed_wrapped_years(game) == [2026]


def test_revenue_sharing_is_paid_out_once():
    import club_finances as cf
    import game_classes as gc
    clubs = [gc.Team(name, city="X", division="Atlantic",
                     conference="Eastern")
             for name in ("Boston Bruins", "Buffalo Sabres")]
    for club in clubs:
        club.league_name = "National Hockey League"
    league = NS(teams=clubs, season_year=2026)
    books = [cf.ensure_finances(c, league) for c in clubs]
    books[0]["pool_contrib_mtd"] = 1_000_000
    books[0]["months_accrued"] = ["2026-11"]        # a partial tick
    for _ in range(2):
        cf.monthly_tick(league, date(2026, 11, 30))
    assert [b["ledger"]["revenue"]["revenue_sharing"] for b in books] \
        == [500_000, 500_000]
    assert [b["pool_contrib_mtd"] for b in books] == [0, 0]


def test_the_two_new_york_clubs_are_told_apart():
    import save_repair
    from immortality import seed_retired_numbers
    from league_history import clubs_of
    from playoff_system import team_abbr
    from tactics import DEFAULT_TACTICS, ensure_team_tactics
    assert (team_abbr("NY Rangers"), team_abbr("NY Islanders"),
            team_abbr("New York Rangers")) == ("NYR", "NYI", "NYR")
    assert team_abbr("Hamilton Steel") == "HAM"
    man = NS(team_name="NY Rangers", season_history=[
        {"team": "NY ", "gp": 70, "season": 2026}], stint_anchor=None)
    save_repair._repair_new_york(save_repair._Repairer(NS()), man)
    assert man.season_history[0]["team"] == "NYR"
    assert clubs_of(man) == ["NY Rangers"]
    team = NS(team_name="NY Rangers", staff=[], retired_numbers=[])
    assert ensure_team_tactics(team) != DEFAULT_TACTICS
    assert seed_retired_numbers(team) > 5
