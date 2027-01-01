"""MP/truth residuals batch: preseason/OT-SO flags, schedule stamps,
flat stat mirrors, Toronto host rulings, NTC waivers, summer cap,
goalie coach-upgrade threshold surface."""
import os, sys
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import date
from types import SimpleNamespace as NS


def test_flat_stat_mirrors():
    from game_classes import PlayerStats, sync_player_stat_mirrors
    st = PlayerStats(goals=10, assists=15, shots=80, games_played=30,
                     plus_minus=7, penalties_in_minutes=22)
    p = NS(stats=st)
    sync_player_stat_mirrors(p)
    assert (p.games_played, p.goals, p.assists, p.points, p.shots) == \
        (30, 10, 15, 25, 80)
    assert p.plus_minus == 7 and p.penalty_minutes == 22


def test_batch_so_flag_per_game():
    """Two games in one batch, the first decided in a shootout."""
    import contextlib
    import io
    from game_manager import GameManager
    with contextlib.redirect_stdout(io.StringIO()):
        gm = GameManager()
        gm._headless_sim = True
        gm.apply_startup_settings({
            "database_size": "Small", "fantasy_draft": False,
            "fog_of_war": True, "user_league": "NHL", "gm_name": "A"})
        gm.set_user_team("Detroit Red Wings")
        gm.setup_new_game()
        gm.current_date = date(2026, 10, 20)
        clubs = [t for t in gm.league.teams if t is not gm.user_team][:4]
        calls = []

        def sim(home, away, game, day, preseason):
            calls.append(home)
            first = len(calls) == 1
            gm._last_lightweight_shootout = first
            return home, away, (4, 3) if first else (4, 1), first, None
        gm._sim_game_guaranteed = sim
        before = len(gm.game_results)
        gm._simulate_games_batch([
            (gm.current_date, clubs[0], clubs[1]),
            (gm.current_date, clubs[2], clubs[3])])
    made = gm.game_results[before:]
    assert [(g["overtime"], g["shootout"]) for g in made] \
        == [(True, True), (False, False)], made


def test_schedule_stamp_and_preseason_flag():
    from native_ui.screens.schedule import _entry_preseason, _load_games
    # September dict entry without stamp is still an exhibition.
    assert _entry_preseason({"date": date(2026, 9, 25)}) is True
    assert _entry_preseason({"date": date(2026, 10, 10)}) is False
    home = NS(team_name="Toronto Maple Leafs")
    away = NS(team_name="Boston Bruins")
    entry = {"date": date(2026, 9, 25), "home_team": home,
             "away_team": away, "league": "NHL", "played": True,
             "home_score": 3, "away_score": 2, "overtime": True,
             "shootout": True}
    game = NS(game_manager=NS(league=NS(schedule=[entry]),
                              user_team=home,
                              current_date=date(2026, 9, 26)),
              game_results=[], user_team=home)
    games = _load_games(game)["games"]
    assert games[0]["preseason"] is True
    assert games[0]["played"] and games[0]["shootout"] is True


def test_record_result_stamps_schedule():
    from game_manager import GameManager
    home, away = NS(team_name="A"), NS(team_name="B")
    entry = {"date": date(2026, 9, 25), "home_team": home,
             "away_team": away, "preseason": True}
    gm = NS(league=NS(schedule=[entry]), game_results=[],
            user_team=home, _results_index_src=None,
            _results_by_date={}, _results_by_matchup={})
    gm._result_date_key = GameManager._result_date_key
    GameManager._record_game_result(gm, {
        "date": date(2026, 9, 25), "home_team": home, "away_team": away,
        "home_score": 4, "away_score": 3, "winner": home,
        "overtime": True, "shootout": False, "preseason": True})
    assert entry["played"] and entry["home_score"] == 4
    assert entry["overtime"] is True and entry["shootout"] is False


def _contract(salary=1_000_000, nmc=False, ntc=False):
    return NS(salary=salary, signing_bonus=0, years_remaining=2,
              no_movement_clause=nmc, no_trade_clause=ntc,
              modified_ntc_teams=[], two_way=False)


def test_ntc_does_not_block_waivers_nmc_does():
    from native_ui.screens.waivers import _place_on_waivers, _demote_exempt
    for nmc, ntc, ok_expected in ((False, True, True),
                                  (True, False, False)):
        p = NS(full_name="P", is_injured=False, contract=_contract(
            nmc=nmc, ntc=ntc), on_waivers=False)
        team = NS(team_name="T", roster=[p], ahl_roster=[])
        game = NS(game_manager=NS(user_team=team),
                  user_team=team, waiver_list=[],
                  current_date=date(2026, 11, 1), add_news=lambda s: None)
        ok, _msg = _place_on_waivers(game, p)
        assert ok is ok_expected, (nmc, ntc, _msg)
        p.on_waivers = False
        ok2, _msg2 = _demote_exempt(game, p)
        assert ok2 is ok_expected, (nmc, ntc, _msg2)


def test_summer_cap_window():
    import salary_cap_system as scs
    team = NS(salary_cap=100_000_000, roster=[], ahl_roster=[])
    assert scs.is_summer_cap_window(date(2026, 7, 1))
    assert scs.is_summer_cap_window(date(2026, 9, 30))
    assert not scs.is_summer_cap_window(date(2026, 10, 1))
    assert scs.summer_ceiling(team, date(2026, 8, 1)) == 110_000_000
    assert scs.summer_ceiling(team, date(2026, 11, 1)) == 100_000_000
    assert scs.effective_ceiling(team, date(2026, 8, 1)) == 110_000_000
    assert scs.effective_ceiling(team) == 100_000_000  # hard default
    bd = scs.cap_breakdown(team, current_date=date(2026, 8, 1))
    assert bd["summer_window"] and bd["summer_ceiling"] == 110_000_000


def test_host_rulings_toronto_case():
    import host_rulings as hr
    # 24-man roster, charge $1.946M over a $104M cap in-season.
    players = [NS(contract=_contract(salary=4_414_417),
                  emergency_filler=False, ir_status="None",
                  on_waivers=False) for _ in range(24)]
    tor = NS(team_name="Toronto Maple Leafs",
             league_name="National Hockey League",
             salary_cap=104_000_000, roster=players, ahl_roster=[])
    league = NS(teams=[tor], host_rulings=[])
    rows = hr.audit_league_compliance(league, date(2026, 10, 10))
    kinds = {r["kind"] for r in rows}
    assert kinds == {"roster", "cap"}, rows
    cap_row = [r for r in rows if r["kind"] == "cap"][0]
    assert cap_row["cap_space"] < 0 and cap_row["ruling"] is None
    # No ruling = no exemption; host ruling stands it down; clear undoes.
    assert hr.ruling_active(league, tor.team_name, "cap",
                            date(2026, 10, 10)) is None
    hr.record_ruling(league, tor.team_name, "cap", "exempt_until",
                     until=date(2026, 10, 24),
                     current_date=date(2026, 10, 10))
    assert hr.ruling_active(league, tor.team_name, "cap",
                            date(2026, 10, 20))
    assert hr.ruling_active(league, tor.team_name, "cap",
                            date(2026, 10, 25)) is None  # expired
    hr.record_ruling(league, tor.team_name, "cap", "clear",
                     current_date=date(2026, 10, 11))
    assert hr.ruling_active(league, tor.team_name, "cap",
                            date(2026, 10, 12)) is None
    # Summer: same charge is legal under cap+10% (cap row disappears,
    # roster row remains for the host to rule on).
    rows_s = hr.audit_league_compliance(league, date(2026, 9, 15))
    assert {r["kind"] for r in rows_s} == {"roster"}


def test_goalie_coach_upgrade_threshold():
    import roster_limits as rl
    assert rl.COACH_UPGRADE_OVR_GAP == 2
    from test_jul1_fa_preemption import P, PP, skaters, team
    for better, plays in ((81, False), (82, True)):
        club = team("Club", skaters() + [P(PP.GOALIE, 84),
                                         P(PP.GOALIE, 80)])
        club.lineup = {"Goalies": list(club.roster[-2:])}
        scratch = P(PP.GOALIE, better)
        club.roster.append(scratch)
        rl.scrub_team_lineup(club)
        assert (scratch in club.lineup["Goalies"]) is plays, better


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn(); print(name, "OK")
