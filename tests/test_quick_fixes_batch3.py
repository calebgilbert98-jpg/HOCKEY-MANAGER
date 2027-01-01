"""Regression tests for the third pass over the quick-fix queue.

The number in each name is the row in reviews/quick-fix-queue.md.
"""
import json
import os
import random
import sys
from datetime import date
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from game_classes import PlayerPosition  # noqa: E402


def _player(pid, ovr=70, pos=PlayerPosition.CENTER, **kw):
    return NS(id=pid, full_name=pid, primary_position=pos,
              overall_rating=lambda: ovr, **kw)


def test_355_captains_see_real_overalls():
    import auto_resolve as ar
    men = [_player(n, o, leadership=60, age=28, nhl_games_played=300)
           for n, o in (("weak", 55), ("mid", 70), ("star", 92))]
    picked, err = ar.auto_choose_captains(NS(roster=men))
    assert err is None and picked[0].id == "star"


def test_360_pp2_swap_leaves_even_strength_lines_alone(monkeypatch):
    import line_chemistry as lc
    men = [_player(f"P{i}") for i in range(12)]
    form = {"P3": 1.0, "P9": -0.9}
    monkeypatch.setattr(lc, "_form01", lambda p: form.get(p.id, 0.1))
    lines = [men[i:i + 3] for i in range(0, 12, 3)]
    before = [list(ln) for ln in lines]
    lineup = {"Forwards": lines, "PP1": {"Forwards": men[:3]},
              "PP2": {"Forwards": [men[9], men[10], men[11]]}}
    lc._pp2_hot_swap(lineup, [])
    assert lineup["Forwards"] == before
    assert lineup["PP2"]["Forwards"][0] is men[3]


def test_369_playoff_overtime_keeps_special_teams(monkeypatch):
    import engine_contract
    assert engine_contract.is_reg_ot(4, False)
    import deployment_policy as dp
    seen = []
    monkeypatch.setattr(engine_contract, "is_reg_ot",
                        lambda period, po: seen.append((period, po)) or True)
    dp._special_teams_state(NS(period=4, is_playoff=True), NS(team_name="A"))
    assert seen == [(4, True)]


def test_444_goalies_are_not_rated_as_skaters():
    import tactics
    assert tactics._is_goalie_pos(_player("g", pos=PlayerPosition.GOALIE))
    assert not tactics._is_goalie_pos(_player("c"))


def test_551_scratch_cover_is_never_a_goalie():
    import coach_role_requests as cr
    g = _player("G1", 95, PlayerPosition.GOALIE)
    fwds = [_player(f"F{i}", 70) for i in range(13)]
    fwds[0].coach_role_request = {"role": "scratch"}
    lineup = {"Forwards": [fwds[i:i + 3] for i in range(0, 12, 3)],
              "Defense": []}
    team = NS(roster=[g] + fwds)
    orig = cr.active_requests
    cr.active_requests = lambda t: [fwds[0]]
    try:
        cr.apply_role_requests(team, lineup)
    finally:
        cr.active_requests = orig
    assert lineup["Forwards"][0][0] is fwds[12]


def test_563_division_rank_reads_the_standings_table():
    from native_ui.screens.team import TeamScreen
    clubs = [NS(team_name=n, division=d, league_level=1)
             for n, d in (("A", "X"), ("B", "X"), ("C", "Y"))]
    league = NS(teams=clubs, standings={
        "A": {"Points": 10, "RW": 3}, "B": {"Points": 20, "RW": 9},
        "C": {"Points": 50, "RW": 9}})
    me = NS(game=NS(league=league))
    assert TeamScreen._division_rank(me, clubs[0], "A") == 2


def test_659_contention_reads_points_not_names():
    import player_decision as pd
    league = NS(standings={"Good": {"W": 40, "L": 5, "OTL": 5, "Points": 85},
                           "Bad": {"W": 5, "L": 40, "OTL": 5, "Points": 15}})
    good = pd._team_strength(NS(team_name="Good", roster=[]), league)
    bad = pd._team_strength(NS(team_name="Bad", roster=[]), league)
    assert good > 0.9 and bad < 0.3


def test_597_superseded_checkin_does_not_flip(monkeypatch):
    import coach_checkins as cc
    team = NS(season_mandate={"meeting_done": True, "season": 2026,
                              "checkins": []},
              checkin_pending=False, checkin_quarter=None)
    monkeypatch.setattr(cc, "_mandate_done", lambda t: True)
    monkeypatch.setattr(cc, "_mandate_season", lambda t: 2026)
    monkeypatch.setattr(cc, "team_games_played",
                        lambda t: cc.CHECKIN_QUARTERS[1])
    seen = []
    for _ in range(4):
        cc._maintain_team(team, True, None)
        seen.append(team.checkin_quarter)
    assert seen == [cc.CHECKIN_QUARTERS[1]] * 4


def test_497_opponent_adaptation_gives_familiarity_back():
    import adaptive_rivals as ar
    from tactics import ensure_team_tactics
    team = NS(team_name="AI", roster=[], staff=[])
    ensure_team_tactics(team)
    team.tactics_familiarity = 80
    cat = next(iter(team.tactics))
    plan = [(cat, team.tactics[cat], "other", "why")]
    ar.apply_adaptation(team, plan)
    assert team.tactics_familiarity == 75
    ar.revert_adaptation(team, plan)
    assert team.tactics_familiarity == 80


def test_605_small_international_brackets():
    import international as intl
    for n in (2, 3, 4, 8):
        rosters = {f"N{i}": {"nation": f"N{i}", "strength": 80 - i}
                   for i in range(n)}
        for seed in range(20):
            out = intl._resolve_bracket(rosters, random.Random(seed))
            medals = [out[k] for k in ("gold", "silver", "bronze") if out[k]]
            assert len(set(medals)) == len(medals) == min(n, 3)


def test_801_streaks_use_the_newest_games():
    import arena_atmosphere as aa
    assert aa._home_skid(NS(recent_results=["W"] * 5 + ["L", "OTL"])) == 2
    assert aa._home_streak(NS(recent_results=["L", "L", "W", "W", "W"])) == 3


def test_805_assist_pairs_show_names():
    from native_ui.screens import analytics
    with open(analytics.__file__, encoding="utf-8") as f:
        assert "name_lookup[pid] = name_lookup[str(pid)]" in f.read()
    rows = analytics._assist_pair_rows([{"assist_pairs": [(7, 9, "A")]}],
                                       {7: "Passer", 9: "Scorer"})
    assert rows[0]["passer"] == "Passer" and rows[0]["scorer"] == "Scorer"


def test_804_daily_results_find_last_nights_games():
    from native_ui.dialogs.daily_results import DailyResultsDialog as Dlg
    night = {"date": date(2026, 11, 3), "home_score": 3, "away_score": 1}
    gm = NS(current_date=date(2026, 11, 4), league=NS(schedule=[
        {"date": date(2026, 11, 1), "home_score": 1, "away_score": 0},
        night, {"date": date(2026, 11, 4), "home_score": None}]))
    assert Dlg._get_todays_games(None, gm) == [night]


def test_863_full_opinion_book_drops_the_oldest(monkeypatch):
    import scout_synthesis as ss
    monkeypatch.setattr(ss, "MAX_PLAYERS_TRACKED", 2)
    team, scout = NS(team_name="T"), NS(id="s", full_name="S")
    for pid, season in (("old", 2024), ("mid", 2025), ("new", 2026)):
        assert ss.record_opinion(team, NS(id=pid, full_name=pid), scout,
                                 "B", season=season)
    assert set(ss.ensure_synthesis(team)["opinions"]) == {"mid", "new"}


def test_909_version_is_read_once(monkeypatch):
    import telemetry
    calls = []
    monkeypatch.setattr(telemetry, "_VERSION_CACHE", None)
    monkeypatch.setattr(telemetry, "_read_sim_version",
                        lambda: calls.append(1) or "v")
    assert [telemetry._sim_version() for _ in range(5)] == ["v"] * 5
    assert len(calls) == 1


def test_931_ltir_retiree_leaves_in_the_summer(monkeypatch):
    import immortality
    import ir_system
    monkeypatch.setattr(immortality, "retire_probability", lambda *a: 0.0)
    done = _player("done", 80, age=36, is_injured=False, ir_status="LTIR",
                   ir_placed_date="2023-10-01")
    stays = _player("stays", 80, age=36)
    team = NS(team_name="T", roster=[done, stays])
    ok, _ = ir_system.resolve_ltir_decision(team, done, False)
    assert ok and done.ir_status == "LTIR"
    league = NS(teams=[team], retired_players=[])
    immortality.process_retirements(league, 2027)
    assert team.roster == [stays] and len(league.retired_players) == 1


def test_932_saving_one_setting_keeps_the_others(tmp_path, monkeypatch):
    import settings_store
    from native_ui.screens import settings as ss
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"ui_preferences": {
        "ui_scale": 125, "made_up_key": "keep"}}))
    monkeypatch.setattr(ss, "_loader", lambda: (
        lambda: settings_store.load_settings(str(path)), str(path)))
    ss.set_setting("simulation", "always_show_daily_results", False)
    kept = json.loads(path.read_text())
    assert kept["ui_preferences"]["ui_scale"] == 125
    assert kept["ui_preferences"]["made_up_key"] == "keep"
    assert kept["simulation"]["always_show_daily_results"] is False


def test_948_only_graded_tips_count():
    import analytics_scouting as an
    scout = NS(tip_record={"calls": 12, "hits": 0}, tip_history=[])
    assert an.scout_record_line(scout) == "no graded calls yet"
    an.grade_scout_call(scout, "hit", "X", "buy", "2026-11-01")
    an.grade_scout_call(scout, "miss", "Y", "buy", "2026-11-01")
    assert "1 hits in 2 graded calls" in an.scout_record_line(scout)


def test_910_landmarks_read_the_stats_the_game_keeps():
    import history_engine as he
    p = NS(stats=NS(goals=60, assists=50, wins=0),
           playoff_stats=NS(goals=8, assists=2, wins=0),
           season_history=[{"g": 450, "a": 500, "w": 0}])
    assert he._live_total(p, "goals") == 52
    assert he._live_total(p, "points") == 100
    assert he._live_total(p, "career_goals") == 502
    assert he._live_total(p, "career_points") == 1050


def test_738_require_fix_ends_an_exemption():
    import host_rulings as hr
    rows = [{"team": "T", "kind": "cap", "decision": "exempt_until",
             "until": "2026-12-01"}]
    league = NS(host_rulings=rows)
    assert hr.ruling_active(league, "T", "cap", "2026-11-01")
    rows.append({"team": "T", "kind": "cap", "decision": "require_fix"})
    assert hr.ruling_active(league, "T", "cap", "2026-11-01") is None


def test_867_outdoor_opponent_plays_near_the_date(monkeypatch):
    import outdoor_games as og
    host, rival, other = (NS(team_name=n) for n in ("H", "Rival", "Other"))
    monkeypatch.setattr(og, "_memory_weight",
                        lambda a, b: 99 if b == "Rival" else 1)
    sched = [{"home_team": host, "away_team": rival,
              "date": date(2026, 10, 10)},
             {"home_team": host, "away_team": other,
              "date": date(2027, 1, 3)}]
    assert og._pick_opponent(None, host, sched, date(2027, 1, 1)) is other


def test_568_staff_ask_window_matches_the_engine():
    from native_ui.screens.staff_detail import _negotiation_preview
    out = _negotiation_preview(NS(user_team=None),
                               NS(salary=1_000_000, reputation=50,
                                  contract_years=1))
    assert (out["ask_min"], out["ask_max"]) == (900_000, 1_400_000)


def test_618_camp_invites_only_young_prospects():
    import training_camp as tc
    team = NS(team_name="T", roster=[NS(id=1)], ahl_roster=[NS(id=2)],
              prospects=[NS(id=3, rights_team="T", age=19),
                         NS(id=4, rights_team="T", age=27)])
    assert [p.id for p in tc._camp_invitees(team)] == [1, 2, 3]
