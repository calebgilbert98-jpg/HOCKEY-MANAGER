"""Quick-fix queue, batch 20: traits, automation, shortlist, undo, async
trades, settings cache, development log."""
import os
import random
import threading
from datetime import date, timedelta
from types import SimpleNamespace as NS

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _man(**over):
    import game_classes as gc
    p = gc.Player("Max", "Test", 25, "Canada", gc.PlayerPosition.CENTER)
    for a in ("speed", "acceleration", "checking", "shooting", "passing",
              "durability", "deking", "forechecking", "shot_blocking",
              "defensive_awareness", "strength", "one_timer",
              "pressure_player"):
        setattr(p, a, 60)
    for k, v in over.items():
        setattr(p, k, v)
    return p


def test_every_advertised_trait_effect_is_read_by_an_engine():
    from player_traits import ALL_TRAITS
    code = "".join(open(f, encoding="utf-8").read() for f in
                   ("simulation.py", "quick_sim.py", "physicality.py",
                    "injury_data.py"))
    own = open("player_traits.py", encoding="utf-8").read()
    own = own[own.index("def finish_mult"):]
    for t in ALL_TRAITS.values():
        for key in t.sim_effects:
            assert f'"{key}"' in code + own, (t.id, key)


def test_traits_follow_the_attributes_and_do_not_flicker():
    from player_traits import refresh_league
    p = _man(speed=88, acceleration=80)
    league = NS(teams=[NS(roster=[p], ahl_roster=[], prospects=[])],
                free_agents=[], draft_prospects=[])
    assert refresh_league(league) == {str(p.id): ["speedster"]}
    p.speed = 84                                # a small slip
    assert refresh_league(league) == {} and p.traits == ["speedster"]
    p.speed = 70
    refresh_league(league)
    assert p.traits == []


def test_finishing_traits_move_a_quick_sim_shot():
    from player_traits import finish_mult
    plain, sniper, wall = _man(), _man(), _man()
    sniper.traits, wall.traits = ["sniper", "clutch"], ["wall"]
    assert finish_mult(plain, plain) == 1.0
    assert finish_mult(sniper, plain) > 1.0 > finish_mult(plain, wall)
    assert finish_mult(sniper, plain, overtime=True) > \
        finish_mult(sniper, plain)


def test_iron_man_is_back_sooner():
    import injury_data
    random.seed(4)
    out = []
    for traits in ([], ["iron_man"]):
        p = _man()
        p.traits = traits
        out.append(injury_data.apply_injury(
            p, {"games": 10, "type": "Knee", "region": "leg"}))
    assert out[1] < out[0]


def test_bulk_advance_ends_on_a_critical_day():
    from native_ui.screens.season_flow import run_bulk_advance

    class Game:
        current_date = date(2027, 3, 1)

        def get_continue_state(self):
            return "", []

        def simulate_day(self):
            self.current_date += timedelta(days=1)

    g, seen = Game(), []

    def stop(day):
        seen.append(day)
        return day == date(2027, 3, 4)
    done, blockers = run_bulk_advance(g, 30, threading.Event(), stop_on=stop)
    assert (done, blockers, g.current_date) == (3, None, date(2027, 3, 4))
    assert len(seen) == 3


def test_input_waits_while_a_day_is_simulated(app):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QPushButton, QWidget
    from native_ui.screens.season_flow import _SimLock
    hits = []
    main, overlay = QWidget(), QWidget()
    b, stop = QPushButton("Trade", main), QPushButton("Stop", overlay)
    b.clicked.connect(lambda: hits.append("trade"))
    stop.clicked.connect(lambda: hits.append("stop"))
    main.show(), overlay.show()
    lock = _SimLock(overlay)
    lock.hold()
    try:
        QTest.mouseClick(b, Qt.LeftButton)
        QTest.mouseClick(stop, Qt.LeftButton)
        main.close()
    finally:
        lock.release()
    assert hits == ["stop"]
    QTest.mouseClick(b, Qt.LeftButton)
    assert hits == ["stop", "trade"]


def test_shortlist_key_survives_an_unsaved_look_and_an_mp_sync():
    from trade_market import league_shortlist_key
    assert league_shortlist_key(NS(career_id="abc123", shortlist_key="")) \
        == league_shortlist_key(NS(career_id="abc123", shortlist_key=""))
    a = NS(career_id="abc123", shortlist_key="host", mp_client_club="Boston")
    b = NS(career_id="abc123", shortlist_key="", mp_client_club="Boston")
    assert league_shortlist_key(a) == league_shortlist_key(b) != "host"


def test_undo_puts_everyone_back_where_he_was():
    import assistant_gm_delegate as agd
    mine, theirs, free = (_man(team_name=n) for n in
                          ("Ours", "Theirs", "Free Agent"))
    deal = free.contract
    us = NS(team_name="Ours", roster=[mine], ahl_roster=[], prospects=[],
            lineup={})
    them = NS(team_name="Theirs", roster=[theirs], ahl_roster=[],
              prospects=[])
    league = NS(teams=[us, them], free_agents=[free], waiver_wire=[theirs])
    game = NS(league=league, user_team=us, news_log=[], waiver_list=[],
              add_news=lambda *_: None)
    before = agd._snapshot(game)
    them.roster.remove(theirs), league.waiver_wire.remove(theirs)
    theirs.team_name = free.team_name = "Ours"
    league.free_agents.remove(free)
    free.contract = NS(salary=1)
    us.roster += [theirs, free, _man(team_name="Ours")]   # one made up
    ok, _ = agd._make_undo(game, before)()
    assert ok
    assert us.roster == [mine] and them.roster == [theirs]
    assert league.free_agents == [free] and league.waiver_wire == [theirs]
    assert (theirs.team_name, free.team_name) == ("Theirs", "Free Agent")
    assert free.contract is deal


def test_async_round_goes_through_the_trade_engine_once(app):
    from native_ui.screens import async_mp as am
    calls = []

    class GM:
        league = NS(teams=[NS(team_name="A", roster=[], league_level=1),
                           NS(team_name="B", roster=[], league_level=1)],
                    revolutionary_state={})
        user_team = None

        def _mp_execute_mp_trade(self, proposal):
            calls.append(proposal)
            return (False, "over the cap") if len(calls) > 1 else (True, "")
    gm = GM()
    game = NS(game_manager=gm, league=gm.league, user_team=None)
    trade = {"team_id": "A", "partner_team": "B", "give": ["1"],
             "get": ["2"], "give_picks": ["k"], "retention": {"1": 25}}
    notes, errors = am.apply_resolution(game, {"trades": [trade, trade]})
    assert calls[0]["picks_out"] == ["k"] and calls[0]["retention"]
    assert len(notes) == 1 and "over the cap" in errors[0]
    am._keep_plan(game, {"trades": [trade]})
    assert am._kept_plan(game)["trades"]
    am._keep_plan(game, None)
    assert am._kept_plan(game) is None


def test_settings_are_read_from_disk_only_when_the_file_changed(
        tmp_path, monkeypatch):
    from native_ui.screens import settings as st
    path, reads = tmp_path / "settings.json", []
    path.write_text("{}")
    monkeypatch.setattr(st, "_loader", lambda: (
        lambda p=None: reads.append(1) or st._local_defaults(), str(path)))
    monkeypatch.setattr(st, "_cache", (None, None))
    for _ in range(5):
        st.get_ui_scale()
    assert len(reads) == 1
    path.write_text('{"ui_preferences": {"ui_scale": "125%"}}')
    assert st.get_ui_scale() == 1.25 and len(reads) == 2


def test_development_log_is_the_players_own_and_short():
    import player_development_system as pds
    e, p = pds.PlayerDevelopmentEngine(), _man()
    for i in range(40):
        e.record_development_change(p, "speed", 1, "Natural development",
                                    date(2027, 1, 1) + timedelta(days=i))
    assert len(p.development_log) == pds.MAX_DEV_LOG
    assert p.development_log[-1][0] == "2027-02-09"


def test_box_score_keeps_a_traded_player_with_the_club_he_played_for():
    from native_ui.dialogs.boxscore import _box_player_stats, _side_of
    p = _man(team_name="Theirs")
    r = {"game_stats": {p.id: {"player": p, "team": "Ours", "g": 2}}}
    assert _side_of(r, p.id, {}) == "Ours"
    teams = _box_player_stats(r, {p.id: p}, "Ours", "Boston")
    assert [s["g"] for s in teams["Ours"]["skaters"]] == [2]
    del r["game_stats"][p.id]["team"]
    assert _side_of(r, p.id, {}) == "Theirs"


def test_a_payload_cannot_rename_its_frame():
    from multiplayer import protocol as pr
    with pytest.raises(pr.ProtocolError):
        pr.encode_message(pr.TRADE_RESPONSE, 3, {"type": "other"})
    assert pr.encode_message(pr.TRADE_RESPONSE, 3, {"type": pr.TRADE_RESPONSE})


def test_shot_chart_of_a_watched_game():
    from shot_charts import ShotChartStore, chart_of
    log = [{"x": 180, "y": 42.5, "team": "H", "outcome": "goal",
            "shooter_id": 1},
           {"x": 20, "y": 17, "team": "A", "outcome": "blocked",
            "shooter_id": 2},
           {"x": 20, "y": 17, "team": "A", "outcome": "pending",
            "shooter_id": 2}]
    sim = NS(home_team=NS(team_name="H"), away_team=NS(team_name="A"),
             _analytics_logs=lambda: (log, []))
    chart = chart_of(sim, "2027-01-02")
    assert [s["result"] for s in chart["shots"]] == ["goal", "block", "miss"]
    store = ShotChartStore()
    store.add(chart)
    assert store.aggregate_team_shots("H")[0]["x"] == 90
    assert store.aggregate_team_shots("A")[0]["x"] == 90   # same net


def test_the_assistants_calls_run_on_the_gui_thread(app):
    import time
    from PySide6.QtCore import QThread
    from native_ui.dialogs.sim_progress import on_gui_thread
    out = {}

    def work():
        out["gui"] = on_gui_thread(
            lambda: QThread.currentThread() is app.thread())
        try:
            on_gui_thread(lambda: 1 / 0)
        except ZeroDivisionError:
            out["raised"] = True
    t = threading.Thread(target=work)
    t.start()
    end = time.time() + 5
    while t.is_alive() and time.time() < end:
        app.processEvents()
    assert out == {"gui": True, "raised": True}


def test_source_checkouts_are_never_offered_an_update(app, monkeypatch):
    from native_ui import update_dialog as ud
    asked = []
    monkeypatch.delenv("PD_NO_UPDATE_CHECK", raising=False)
    monkeypatch.setattr(ud.updater, "clean_update_temp", lambda: None)
    monkeypatch.setattr(ud.updater, "take_update_marker", lambda: None)
    monkeypatch.setattr(ud.updater, "check_for_update",
                        lambda: asked.append(1))
    monkeypatch.setattr(ud.QTimer, "singleShot", lambda _ms, fn: fn())
    ud.schedule_update_check(app)
    assert not asked
