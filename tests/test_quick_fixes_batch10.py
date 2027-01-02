"""Quick-fix queue, batch 10: watching a game."""
import contextlib
import io
import random
import threading
import time
from types import SimpleNamespace as NS

import pytest

from PySide6.QtWidgets import QApplication

import native_ui.screens.watch as W


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def gm(app):
    with contextlib.redirect_stdout(io.StringIO()):
        random.seed(4)
        from game_manager import GameManager
        gm = GameManager()
        gm.apply_startup_settings({
            "database_size": "Small", "fantasy_draft": False,
            "user_league": "NHL", "gm_name": "T",
            "playoff_format": "divisional"})
        gm.set_user_team("Carolina Hurricanes")
        gm.setup_new_game()
    return gm


def _entry(gm, home, away):
    entry = {"date": gm.current_date, "home_team": home, "away_team": away,
             "event_type": "GAME"}
    gm.league.schedule.append(entry)
    return entry


def test_result_waits_for_the_gui_thread(app, gm, monkeypatch):
    others = [t for t in gm.league.teams if t is not gm.user_team][:2]
    entry = _entry(gm, *others)
    monkeypatch.setattr(gm, "get_continue_state", lambda: ("Next Day", []))
    W.set_target_entry(entry)
    W._watch["pace_rate"] = 1e9
    where = []
    real = gm._process_single_game_result
    monkeypatch.setattr(
        gm, "_process_single_game_result",
        lambda *a, **k: (where.append(threading.current_thread()),
                         real(*a, **k))[1])
    played = len(gm.game_results)
    assert W._ensure_live_sim(gm) is not None, W._watch["error"]
    monkeypatch.delattr(gm, "get_continue_state")
    assert any(b["id"] == "watched_game"
               for b in gm.get_continue_state()[1])
    scr = W.WatchScreen.__new__(W.WatchScreen)
    scr.game = gm
    assert scr._my_tac_team() is None       # two other clubs play
    W._watch["thread"].join(90)
    assert W._watch["finish"] is not None and not entry.get("watched")
    sim = W._watch["sim"]
    assert sim.hold_stats
    with contextlib.redirect_stdout(io.StringIO()):
        end = time.time() + 20
        while not W._watch["done"] and time.time() < end:
            app.processEvents()
    assert where == [threading.main_thread()]
    assert len(gm.game_results) == played + 1 and entry["watched"]
    assert not sim.hold_stats and not gm.watched_game_live
    assert W._watch["finish_alert"] is None
    assert W._watch["pace_rate"] == W.PRESENT_RATE     # not for the next one
    W.record_finished_game()                # nothing left to record
    assert len(gm.game_results) == played + 1

    # The night's stars are the ones the box score keeps.
    stars = gm.game_results[-1]["three_stars"]
    from stars import select_three_stars
    home, away = W._watch["home"], W._watch["away"]
    again = select_three_stars({
        "game_stats": sim.game_stats, "home_score": sim.home_score,
        "away_score": sim.away_score,
        "winner": home if sim.home_score > sim.away_score else away,
        "notable_events": sim.notable_events}, home, away)
    if sim.preseason:
        assert stars == []
    else:
        assert [s["name"] for s in stars] == [s["name"] for s in again]
    assert len(again) == 3 and any("G," in s["line"] for s in again)

    assert sum(st["g"] for st in sim.game_stats.values()) >= max(
        sim.home_score, sim.away_score) - 1

    # A player's line from the shown events ends where the sim's does.
    ledger = W.WatchLedger(W._watch["home_name"], W._watch["away_name"])
    while not W._watch["queue"].empty():
        ledger.account(W._watch["queue"].get())
    for p in home.roster:
        st = sim.game_stats.get(p.id)
        if st:
            mine, sims = ledger.player_line(p.id), W._stat_line(st)
            for key in ("g", "a", "sog", "hits", "saves"):
                assert mine[key] == sims[key], (p.full_name, key)


def test_result_of_another_career_is_dropped(gm):
    sim = NS(league=object())
    before = len(gm.game_results)
    W._finish_sim_impl(gm, sim, None, None, 1, 0, 3, None)
    assert len(gm.game_results) == before


def test_client_cannot_watch(gm, monkeypatch):
    import mp_routes
    monkeypatch.setattr(mp_routes, "is_mp_client", lambda g: True)
    W.set_target_entry({"date": gm.current_date})
    assert W._ensure_live_sim(gm) is None
    assert "host" in W._watch["error"]


# --- the watch engine -----------------------------------------------------

def _sim(gm, **kw):
    from spatial_hockey_engine import SpatialHockeySim
    home, away = [t for t in gm.league.teams if t is not gm.user_team][2:4]
    return SpatialHockeySim(home, away, seed=5, preseason=True, **kw)


def _pen(sim, side):
    return {"side": side, "until": sim.t + 120, "manpower": True,
            "agent": sim.on_ice(side)[0]}


def test_overtime_penalties_add_a_man(gm):
    sim = _sim(gm)
    sim.period = 4
    assert sim._target_skaters("home") == 3
    sim.penalties = [_pen(sim, "away")]
    assert (sim._target_skaters("home"), sim._target_skaters("away")) == (4, 3)
    sim.penalties.append(_pen(sim, "away"))
    assert (sim._target_skaters("home"), sim._target_skaters("away")) == (5, 3)
    assert sim._manpower("home") == 2
    sim.penalties = [_pen(sim, "home"), _pen(sim, "away")]
    assert sim._target_skaters("home") == 3
    assert sim._manpower("home") == 0       # not last look's answer


def test_clock_stands_still_at_a_whistle(gm):
    sim = _sim(gm)
    sim.penalties = [_pen(sim, "away")]
    sim._faceoff((0.0, 0.0))
    clock, left = sim.clock, sim.penalties[0]["until"] - sim.t
    for _ in range(5):
        sim.step(0.1)
    assert sim.clock == clock
    assert sim.penalties[0]["until"] - sim.t == pytest.approx(left)


def test_nobody_is_dressed_twice(gm):
    from game_classes import PlayerPosition as P
    club = [t for t in gm.league.teams if t is not gm.user_team][2]
    wings = [p for p in club.roster if p.primary_position == P.LEFT_WING]
    for p in wings[2:]:
        p.is_injured = True
    try:
        sim = _sim(gm)
        home = [a.pid for a in sim.agents if a.side == "home"]
        assert len(home) == len(set(home))
    finally:
        for p in wings[2:]:
            p.is_injured = False


# --- the board and the press ----------------------------------------------

def test_season_review_is_not_swallowed_by_the_monthly_cap():
    import manager_career as mc
    board = mc.BoardSystem()
    board.expectation, board.confidence, board.season_number = "playoffs", 80, 4
    board.patience_factor = 1.0
    board._month_key, board._month_delta = "2027-06", -12
    board.season_review(False, 0, False, "2027-06-20")
    assert board.confidence < 75


def test_profile_counts_seasons_and_cups():
    import manager_career as mc
    prof = mc.ManagerProfile()
    prof.record_season(False, 0, False)
    prof.record_season(True, 4, True)
    assert (prof.seasons_managed, prof.playoff_appearances,
            prof.titles_won) == (2, 1, 1)
    assert prof.reputation == 30 + 32 + 15


def test_postmatch_presser_is_short_and_counts_the_skid(gm):
    import manager_career as mc
    opp = gm.league.teams[0]
    asked = set()
    for _ in range(60):
        qs = mc.build_postmatch_presser(
            gm.user_team, opp, False, False, "1-4", "X",
            {"losing_streak": 4, "home": True})
        assert 1 <= len(qs) <= 6
        asked |= {q["question"] for q in qs}
    assert any("4 straight defeats" in q for q in asked)
    for _ in range(60):
        qs = mc.build_postmatch_presser(
            gm.user_team, opp, False, False, "1-4", "X", {"home": False})
        assert not any("straight defeats" in q["question"]
                       or "your own fans" in q["question"] for q in qs)
