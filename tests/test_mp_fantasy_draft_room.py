"""Fantasy draft with a friend: two games, a real connection, one draft."""
import contextlib
import io
import random
import time
import types

import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication

import native_ui.screens.fantasy_draft as FD
from multiplayer import fantasy_room as R
from multiplayer.net_client import MultiplayerClient
from multiplayer.net_host import MultiplayerHost

MINE, FRIEND = "Carolina Hurricanes", "Boston Bruins"
SECRET = "pairing-code-1"


class Table:
    """The host's game and a friend's, pumped like the two apps do."""

    def __init__(self, tmp_path):
        from game_manager import GameManager
        random.seed(4)
        self.host = GameManager()
        self.host.apply_startup_settings({
            "database_size": "Small", "fantasy_draft": True,
            "user_league": "NHL", "gm_name": "T",
            "playoff_format": "divisional"})
        self.host.set_user_team(MINE)
        self.host.setup_new_game()
        self.host.pending_fantasy_draft = True
        self.friend = GameManager()
        self.opened = []
        self.friend._ui_notify = lambda kind, *a, **k: self.opened.append(kind)
        gm = self.host
        gm.mp_host = MultiplayerHost(
            save_data_provider=lambda: (gm.save_manager.create_save_data(),
                                        str(gm.current_date), "x"),
            get_teams=lambda: [{"id": t.team_name, "name": t.team_name}
                               for t in gm.league.teams],
            port=0, join_secret=SECRET, discovery=False)
        gm.mp_host.host_team_id = MINE
        gm.mp_host.start()
        self.friend.mp_client = self.net = MultiplayerClient(
            "Pal", join_secret=SECRET, fallback_path=str(tmp_path / "f.sav"),
            handoff_path=str(tmp_path / "h"))
        self.net.connect("127.0.0.1", gm.mp_host.endpoint_port)
        self.net.claim_team(FRIEND)
        self.until(lambda: FRIEND in gm.mp_host.claimed_teams())
        next(t for t in gm.league.teams
             if t.team_name == FRIEND).is_human_managed = True
        gm.mp_host.start_game()

    def pump(self):
        for kind, payload in self.host.mp_host.poll_events():
            self.host._handle_host_event(kind, payload)
        for kind, payload in self.net.poll_events():
            self.friend._handle_client_event(kind, payload)

    def until(self, check, seconds=90):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.pump()
            found = check()
            if found:
                return found
            time.sleep(0.02)
        raise AssertionError("timed out")

    def rooms(self):
        return R.manager_of(self.host), R.manager_of(self.friend)

    def same(self):
        a, b = self.rooms()
        return a and b and R._epoch(a) == R._epoch(b) and [
            (p.team.team_name, getattr(p.player, "id", None))
            for p in a.draft_picks] == [
            (p.team.team_name, getattr(p.player, "id", None))
            for p in b.draft_picks]

    def to_friend(self):
        """Sim until the friend's club is up, the host picking for itself."""
        for _ in range(80):
            pick = R.manager_of(self.host).get_current_pick()
            if pick.team.team_name == FRIEND:
                return pick
            if pick.team.team_name == MINE:
                assert FD.auto_pick_user(self.host) == ""
            else:
                assert FD.advance_fantasy_draft(self.host) == ""
        raise AssertionError("the friend's turn never came")

    def clock_up(self):
        self.to_friend()
        self.until(lambda: FD.friend_tick(self.host) == "waiting"
                   and R.my_clock(self.friend))


@pytest.fixture(scope="module")
def table(tmp_path_factory):
    QApplication.instance() or QApplication([])
    with contextlib.redirect_stdout(io.StringIO()):
        t = Table(tmp_path_factory.mktemp("mp"))
        t.until(lambda: getattr(t.friend, "user_team", None)
                and t.friend.user_team.team_name == FRIEND)
        assert FD.begin_fantasy_draft(t.host) == ""
        t.until(lambda: R.manager_of(t.friend)
                and R.manager_of(t.friend).draft_started)
        yield t
        t.net.disconnect()
        t.host.mp_host.stop()


def test_friend_drafts_for_their_own_club(table):
    table.opened.clear()
    table.clock_up()
    assert "open_fantasy_draft" in table.opened
    table.until(table.same)
    now = FD.get_fantasy_status(table.friend)["current"]
    assert now["is_user_pick"] and not now["for_friend"]
    there = FD.get_fantasy_status(table.host)["current"]
    assert there["friend_picking"] and not there["is_user_pick"]
    # Nobody else can take the pick.
    host_mgr, mgr = table.rooms()
    pick, want = mgr.get_current_pick(), mgr.assistant_recommendations(
        table.friend.user_team, 3)[2][1]
    assert "own computer" in FD.make_fantasy_pick(table.host, want.id)
    assert "own computer" in FD.auto_pick_user(table.host)
    assert host_mgr.get_current_pick().overall_pick == pick.overall_pick
    assert FD.make_fantasy_pick(table.friend, want.id) == ""
    assert "on its way" in FD.make_fantasy_pick(table.friend, want.id)
    table.until(lambda: host_mgr.current_pick == pick.overall_pick)
    table.until(table.same)
    made = host_mgr.draft_picks[pick.overall_pick - 1]
    assert made.player.id == want.id and made.team.team_name == FRIEND
    assert made.player in made.team.roster


def test_only_the_host_runs_the_draft(table):
    f = table.friend
    for act in (lambda: FD.advance_fantasy_draft(f, step=True),
                lambda: FD.advance_fantasy_draft(f, whole=True),
                lambda: FD.undo_last_user_pick(f),
                lambda: FD.trade_pick_swap(f, 200),
                lambda: FD.set_room_setting(f, "timer_seconds", 30)):
        assert act() == FD.HOST_RUNS_IT


def test_a_refused_pick_can_be_tried_again(table):
    table.clock_up()
    table.until(table.same)
    mgr = R.manager_of(table.friend)
    gone = mgr.draft_picks[0].player
    clock = R.my_clock(table.friend)
    clock["answered"] = True
    table.net.send_action("fantasy_draft_pick", {
        "team_id": FRIEND, "clock_id": clock["clock_id"],
        "player_id": str(gone.id)})
    table.until(lambda: not clock["answered"])
    assert FD.auto_pick_user(table.friend) == ""
    table.until(lambda: R.manager_of(table.host).get_current_pick()
                .overall_pick != clock["overall"])


def test_queue_is_the_friends_own_and_clock_runs_out(table):
    host_mgr = R.manager_of(table.host)
    free = host_mgr.get_available_players()
    FD.queue_action(table.host, "add", free[30].id)
    FD.queue_action(table.friend, "add", free[31].id)
    assert FD._get_manager(table.friend)[0].user_queue == [str(free[31].id)]
    table.clock_up()
    clock = table.host._mp_fantasy_clock
    at = host_mgr.current_pick
    assert FD.friend_tick(table.host, now=clock["deadline"] + 1) == "waiting"
    assert FD.friend_tick(table.host,
                          now=clock["deadline"] + 99) == "picked"
    assert host_mgr.draft_picks[at].player and host_mgr.current_pick == at + 1
    table.until(table.same)
    # Too late: the old clock can't spend the next pick.
    ok, why, _ = R.take_pick(table.host, host_mgr.draft_picks[at].team, {
        "clock_id": clock["clock_id"], "player_id": str(free[31].id)})
    assert not ok and host_mgr.current_pick == at + 1


def test_undo_never_touches_a_friends_pick(table):
    mgr = R.manager_of(table.host)
    last = next(p for p in reversed(mgr.draft_picks[:mgr.current_pick])
                if p.team.team_name in (MINE, FRIEND))
    if last.team.team_name == FRIEND:
        assert "picked since" in FD.undo_last_user_pick(table.host)
        while mgr.get_current_pick().team.team_name != MINE:
            if mgr.get_current_pick().team.team_name == FRIEND:
                table.clock_up()
                assert FD.auto_pick_user(table.friend) == ""
                at = mgr.current_pick
                table.until(lambda: mgr.current_pick != at)
            FD.advance_fantasy_draft(table.host)
        assert FD.auto_pick_user(table.host) == ""
    at, epoch = mgr.current_pick, R._epoch(mgr)
    assert FD.undo_last_user_pick(table.host) == ""
    assert R._epoch(mgr) == epoch + 1 and mgr.current_pick == at - 1
    table.until(table.same)


def test_screens_show_whose_turn_it_is(table):
    table.clock_up()
    table.until(table.same)
    mw = types.SimpleNamespace(show_screen=lambda *a: None)
    here = FD.FantasyDraftScreen(table.host, mw)
    there = FD.FantasyDraftScreen(table.friend, mw)
    for s in (here, there):
        s.refresh()
    assert "picking now" in here._big_lbl.text()
    assert "you are up" in there._big_lbl.text()
    assert there._btn_sim_rest.isHidden() and not here._btn_sim_rest.isHidden()
    assert there._btn_auto.isEnabled() and not here._btn_auto.isEnabled()
    assert not here._pace_timer.isActive()
    assert there._client_tick(table.friend).startswith("YOUR TURN")


def test_lost_notices_are_caught_up(table):
    mgr = R.manager_of(table.friend)
    epoch = R._epoch(mgr)
    table.friend._mp_fantasy_log = {(epoch, mgr.current_pick + 5): "x"}
    asked = []
    table.friend.mp_client = types.SimpleNamespace(
        request_state=lambda: asked.append(1))
    try:
        R.catch_up(table.friend, now=100)
        R.catch_up(table.friend, now=105)
        assert not asked
        R.catch_up(table.friend, now=111)
        assert asked == [1]
    finally:
        table.friend.mp_client = table.net
        table.friend._mp_fantasy_log = {}


def test_offline_friend_waits_for_the_host_and_the_draft_finishes(table):
    table.to_friend()
    table.net.disconnect()
    table.until(lambda: FD.friend_tick(table.host) == "offline")
    mgr = R.manager_of(table.host)
    assert FD.get_fantasy_status(table.host)["current"]["is_user_pick"]
    assert FD.auto_pick_user(table.host) == ""
    while R.manager_of(table.host) is mgr:
        if mgr.get_current_pick().team.team_name == FRIEND:
            assert FD.auto_pick_user(table.host) == ""
        else:
            assert FD.advance_fantasy_draft(table.host, whole=True) == ""
    assert not table.host.pending_fantasy_draft
    club = next(t for t in table.host.league.teams if t.team_name == FRIEND)
    assert len(club.roster) >= 20
