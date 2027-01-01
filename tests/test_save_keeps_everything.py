"""Saves: nothing is lost on reload and careers never overwrite each other."""
import os
from datetime import date

import pytest

import game_classes as gc
from game_classes import (League, Player, PlayerPosition, Staff, StaffRole,
                          Team)
from game_manager import GameManager
from save_load_system import GameSaveManager


def _player(name, pid=None, club=None):
    p = Player(name, "Test", 19, PlayerPosition.CENTER)
    if pid:
        p.id = pid
    if club:
        p.team_name = club
    return p


@pytest.fixture
def gm(tmp_path):
    g = GameManager()
    lg = g.league = League("NHL")
    lg.teams[:] = lg.teams[:2]
    for t in lg.teams:
        t.roster, t.ahl_roster, t.prospects = [], [], []
    g.user_team = lg.teams[0]
    g.user_team.is_user_team = True
    g.current_date = date(2026, 11, 1)
    g.save_manager = GameSaveManager(g)
    g.save_manager.save_directory = str(tmp_path)
    return g


def _reload(g):
    assert g.save_manager.save_game("x.hm"), g.save_manager._last_save_error
    assert g.save_manager.load_game(
        os.path.join(g.save_manager.save_directory, "x.hm"), quiet=True), \
        g.save_manager._last_load_error
    return g


def test_club_history_and_dead_money_survive(gm):
    t = gm.user_team
    t.staff_severance = [{"staff_name": "A B", "amount": 500_000,
                          "seasons_remaining": 2}]
    t.season_reviews = {2026: {"season": 2026, "label": "x", "lines": ["y"],
                               "scores": {"z": 1}, "meta": {}}}
    t.prev_roster_names, t.roster_churn = ["A B"], 0.4
    t = _reload(gm).user_team
    assert t.staff_severance[0]["amount"] == 500_000
    assert t.season_reviews[2026]["lines"] == ["y"]
    assert t.prev_roster_names == ["A B"] and t.roster_churn == 0.4


def test_scouting_work_on_free_agents_and_juniors_survives(gm):
    scout = Staff("Sam", "Scout", StaffRole.HEAD_SCOUT)
    gm.user_team.staff = [scout]
    fa, kid = _player("Free"), _player("Kid")
    gm.league.free_agents = [fa]
    gm.league.prospect_world_pool = [kid]
    gm.scouting_assignments = {kid: scout}
    gm.user_team.scouting_reports = {
        p.id: gc.ScoutingReport(player=p, scout=scout) for p in (fa, kid)}
    _reload(gm)
    assert set(gm.user_team.scouting_reports) == {fa.id, kid.id}
    (p, s), = gm.scouting_assignments.items()
    assert p is gm.league.prospect_world_pool[0]
    assert s in gm.user_team.staff
    assert gm.user_team.scouting_reports[kid.id].player is p


def test_pending_staff_renewal_survives(gm):
    coach = Staff("Con", "Coach", StaffRole.HEAD_COACH)
    gm.user_team.staff = [coach]
    gm.league.staff_renewal_offers = [{"team": gm.user_team, "staff": coach}]
    _reload(gm)
    offer, = gm.league.staff_renewal_offers
    assert offer["team"] is gm.user_team
    assert any(offer["staff"] is s for s in gm.user_team.staff)


def test_trade_block_holds_the_real_player_after_load(gm):
    p = _player("Block", club=gm.user_team.team_name)
    gm.user_team.roster = [p]
    gm.user_team.trade_block = [p]
    _reload(gm)
    assert gm.user_team.trade_block[0] is gm.user_team.roster[0]


def test_new_players_never_reuse_a_junior_id(gm):
    gm.league.prospect_world_pool = [_player("Kid", pid=900_000)]
    import itertools
    assert gm.save_manager.save_game("x.hm")
    gc.player_id_counter = itertools.count(1)   # a fresh launch
    gm.save_manager.load_game(
        os.path.join(gm.save_manager.save_directory, "x.hm"), quiet=True)
    assert _player("New").id > 900_000


def test_shared_junior_id_keeps_both_players(gm):
    vet = _player("Vet", pid=500, club=gm.user_team.team_name)
    gm.user_team.roster = [vet]
    gm.league.prospect_world_pool = [_player("Kid", pid=500)]
    _reload(gm)
    kid, = gm.league.prospect_world_pool
    assert gm.user_team.roster[0].id == 500
    assert kid.first_name == "Kid" and kid.id != 500


def test_player_on_two_clubs_stays_with_his_own(gm):
    first, second = gm.league.teams
    p = _player("Two", club=second.team_name)
    first.roster, second.roster = [p], [p]
    _reload(gm)
    first, second = gm.league.teams
    assert [len(first.roster), len(second.roster)] == [0, 1]


def test_loading_clears_the_previous_career(gm):
    assert gm.save_manager.save_game("x.hm")
    gm._schedule_cache = {1: 2}
    gm._season_end_handled_year = 2030
    gm.league.playoff_bracket = object()
    gm.save_manager.load_game(
        os.path.join(gm.save_manager.save_directory, "x.hm"), quiet=True)
    assert gm._schedule_cache == {} and gm._season_end_handled_year is None
    assert gm.league.playoff_bracket is None


def test_autosaves_belong_to_one_career(gm):
    sm = gm.save_manager
    days = [date(2026, 9, 15), date(2026, 9, 22), date(2026, 9, 29),
            date(2026, 10, 6)]
    a = [sm.autosave_game_day(d) for d in days]
    gm.league.career_id = ""                    # a second career starts
    b = [sm.autosave_game_day(d) for d in days]
    assert all(a) and all(b) and not set(a) & set(b)
    left = {f for f in os.listdir(sm.save_directory) if f.endswith(".hm")}
    assert left == set(a[1:]) | set(b[1:])


def test_career_id_survives_and_names_are_free(gm):
    sm = gm.save_manager
    name = sm.career_file_name("Continue_X")
    _reload(gm)
    assert sm.career_file_name("Continue_X") == name
    assert sm.unused_file_name("x") == "x_2.hm"


def test_broken_schedule_refuses_to_save(gm):
    class Bad(list):
        def __iter__(self):
            raise RuntimeError("boom")
    gm.league.schedule = Bad()
    assert not gm.save_manager.save_game("bad.hm")
    assert not os.path.exists(
        os.path.join(gm.save_manager.save_directory, "bad.hm"))


def test_career_year_ignores_the_pc_clock(gm):
    import game_manager
    from draft_generator import _default_draft_year
    from salary_cap_system import _season_year_or_current
    assert game_manager.START_DATE == date(2026, 9, 1)
    assert gm.league.season_year == 2026
    gc.set_pick_value_anchor_year(2031)
    assert _season_year_or_current() == 2030
    assert _default_draft_year() == 2031


def test_closing_the_window_always_saves():
    src = open(os.path.join(os.path.dirname(__file__), "..", "native_ui",
                            "main_window.py"), encoding="utf-8").read()
    body = src[src.index("def closeEvent(self, event)"):]
    body = body[:body.index("def _pyinstaller_screen_imports")]
    assert "career_file_name" in body and "_career_dirty" not in body
