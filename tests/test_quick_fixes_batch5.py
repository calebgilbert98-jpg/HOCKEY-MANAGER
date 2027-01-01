"""Queue rows in game_manager.py (2027-01-01): the wizard's switches, quick
sim on composites, multiplayer seats, mail, and a game that fails to book."""
import os
import random
import re
import sys
from datetime import date
from types import SimpleNamespace as NS

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import gm_difficulty as gd  # noqa: E402
import injury_data as inj  # noqa: E402


@pytest.fixture(autouse=True)
def _default_rules():
    gd.set_career_rules()
    yield
    gd.set_career_rules()


def _manager():
    from game_manager import GameManager
    gm = GameManager.__new__(GameManager)
    gm.news_log = []
    return gm


# -- the setup wizard ------------------------------------------------------

def test_injuries_off_means_no_engine_hurts_anyone(monkeypatch):
    monkeypatch.setattr(random, "random", lambda: 0.0)
    man = NS(injury_proneness=90, durability=10, age=36)
    gd.set_career_rules({"injuries": False})
    assert inj.roll_general_injury(man, 1.0) == (None, None)
    import pipeline_live
    assert pipeline_live._injury_roll(random.Random(1), man, {}, None, 20) == 0


def test_trade_ask_and_board_blame_follow_the_wizard():
    rules = gd.set_career_rules(
        {"difficulty": "Legend", "trade_difficulty": "Very Hard", "junk": 1})
    assert rules.trade_ask == pytest.approx(1.16)
    assert rules.board_blame > 1
    easy = gd.set_career_rules(
        {"difficulty": "Rookie", "trade_difficulty": "Easy"})
    assert easy.trade_ask < 1 and easy.board_blame < 1
    plain = gd.set_career_rules()
    assert (plain.trade_ask, plain.board_blame, plain.injury_rate) == (1, 1, 1)


def test_morale_off_holds_every_player_level():
    p = NS(morale=12)
    league = NS(teams=[NS(roster=[p])])
    gd.hold_morale_level(league)
    assert p.morale == 12
    gd.set_career_rules({"morale": False})
    gd.hold_morale_level(league)
    assert p.morale == gd.NEUTRAL_MORALE


def test_rules_round_trip():
    gd.set_career_rules({"injuries": False, "difficulty": "Veteran"})
    saved = gd.career_rules_dict()
    gd.set_career_rules()
    assert gd.set_career_rules(saved).difficulty == "Veteran"
    assert not gd.career_rules().injuries


# -- quick sim -------------------------------------------------------------

def test_quick_sim_strength_reads_composites_not_overall():
    src = open(os.path.join(ROOT, "game_manager.py"), encoding="utf-8").read()
    for name in ("_calculate_team_strength", "_calculate_star_player_effects",
                 "_simulate_game_lightweight"):
        body = re.search(r"    def %s\(.*?(?=\n    def )" % name, src, re.S)
        assert "overall_rating" not in body[0], name


# -- multiplayer -----------------------------------------------------------

def _host_app(holder):
    gm = _manager()
    club = NS(team_name="B", is_human_managed=True, mp_gm_token="t",
              mp_gm_name="n")
    dropped = []
    gm.user_team = NS(team_name="A")
    gm.league = NS(teams=[gm.user_team, club])
    gm.mp_host = NS(reservation_holder=lambda t: holder,
                    drop_reservation=dropped.append, snapshot_busy=False,
                    broadcast_state_async=lambda label: None,
                    peer_for=lambda t: None)
    gm._mp_find_team = lambda t: club if t == "B" else None
    gm._mp_peer_session_for_team = lambda t: None
    gm._mp_notify = gm._mp_toast = lambda *a, **k: None
    gm._mp_evaluate_advance_gate = lambda why="": None
    gm._mp_pending_ntc, gm._mp_pending_offers = {}, {}
    return gm, club, dropped


def test_a_dropped_connection_keeps_the_club_human():
    gm, club, _ = _host_app("Pat")
    gm._handle_host_event("manager_left", {"team_id": "B", "name": "Pat"})
    assert club.is_human_managed
    gm, club, _ = _host_app(None)
    gm._handle_host_event("manager_left", {"team_id": "B", "name": "Pat"})
    assert not club.is_human_managed


def test_host_can_hand_an_absent_gms_club_back():
    gm, club, dropped = _host_app("Pat")
    ok, _ = gm.mp_release_club("B")
    assert ok and dropped == ["B"] and not club.is_human_managed
    gm._mp_peer_session_for_team = lambda t: "session"
    assert gm.mp_release_club("B")[0] is False


def test_actions_held_during_a_snapshot_cost_one_snapshot():
    gm, _, _ = _host_app("Pat")
    sent, answered, gates = [], [], []
    gm.mp_host.broadcast_state_async = sent.append
    gm.mp_host.resolve_action = (
        lambda c, seq, ok, detail, broadcast: answered.append(broadcast))
    gm._apply_multiplayer_action = lambda a, p, m: (True, "ok")
    gm._mp_evaluate_advance_gate = gates.append
    gm._mp_gate_pending = True
    gm._mp_deferred_actions = [{"action": "x", "seq": i} for i in range(3)]
    gm._handle_host_event("snapshot_done", {})
    assert answered == [False] * 3
    assert len(gates) == 1 and len(sent) == 1


def test_a_torn_snapshot_read_is_taken_again(monkeypatch):
    from multiplayer import net_host
    monkeypatch.setattr(net_host.time, "sleep", lambda s: None)
    reads = []

    def read():
        reads.append(1)
        if len(reads) < 3:
            raise RuntimeError("list changed size during iteration")
        return "whole"
    assert net_host.MultiplayerHost._steady(read) == "whole"


# -- event days and awards -------------------------------------------------

def test_event_days_needs_no_widgets():
    import event_days as ed
    src = open(ed.__file__, encoding="utf-8").read()
    assert re.findall(r"^(?:from|import) (\w+)", src, re.M) == ["datetime"]
    assert ed.get_todays_event(date(2027, 6, 24)) == "draft"
    assert ed.get_todays_event(date(2027, 7, 1)) == "free_agency"


def test_season_awards_run_once_even_after_a_reload(monkeypatch):
    import accolades
    gm = _manager()
    gm.league = NS(season_year=2026, teams=[NS(roster=[NS()])])
    accolades.mark_season_awards_processed(gm.league, 2026)
    gm._calculate_season_awards = lambda *a: pytest.fail("ran again")
    gm._update_player_reputations()


# -- stat sheets -----------------------------------------------------------

def test_a_game_that_fails_to_book_goes_back_to_before_puck_drop():
    src = open(os.path.join(ROOT, "game_manager.py"), encoding="utf-8").read()
    body = src[src.index("    def _process_single_game_result("):]
    assert body.index("stat_sheets_before") < body.index(
        "self._apply_game_result_body(")
    for engine in ("simulation.py", "spatial_hockey_engine.py"):
        text = open(os.path.join(ROOT, engine), encoding="utf-8").read()
        assert "self.stat_sheets_before = {" in text
