"""Entry draft: nobody picks, trades or signs for a club a person runs."""
import importlib
import os
import sys
import types
from datetime import date

import pytest

import draft_night as dn
from draft_generator import generate_draft_class
from game_classes import League, Player, PlayerPosition
from game_manager import GameManager

try:
    import PySide6  # noqa: F401
except ImportError:
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..",
                                    "qtstub"))
draft = importlib.import_module("native_ui.screens.draft")


class Host:
    def __init__(self, online):
        self.online, self.sent, self.synced = online, [], 0

    def find_peer_by_team(self, name):
        return types.SimpleNamespace(session_id="s1") \
            if name == self.online else None

    def send_draft_clock(self, *a):
        self.sent.append(a)
        return True

    def broadcast_state_async(self, *a, **k):
        self.synced += 1


@pytest.fixture
def gm():
    g = GameManager()
    lg = g.league = League("NHL")
    nhl = [t for t in lg.teams
           if t.league_name == "National Hockey League"][:4]
    lg.teams[:] = nhl
    g.user_team, remote = nhl[0], nhl[1]
    g.user_team.is_user_team = True
    remote.is_human_managed = True
    g.remote = remote
    lg.draft_prospects = generate_draft_class(num_prospects=224,
                                              draft_year=2027)
    lg.draft_prospects_year = 2027
    for t in nhl:
        t.prospects = []
    return g


def _up(gm, team):
    """Put one club on the clock for the first pick."""
    assert dn.park_draft_for_user(gm.league, 2027, app=gm)
    s = gm.league.entry_draft_session
    s.slots[0]["owner"] = team.team_name
    return s


def test_draft_waits_when_only_a_remote_gm_has_picks(gm, monkeypatch):
    monkeypatch.setattr(
        dn, "user_pick_slots",
        lambda lg, name, yr: [1] if name == gm.remote.team_name else [])
    for bulk in (False, True):
        gm.league.entry_draft_session = None
        assert dn.conduct_entry_draft(gm.league, 2027, app=gm,
                                      allow_user_autodraft=bulk) == []
        assert gm.league.entry_draft_session is not None
        assert gm.league.entry_draft_session.picks == []


def test_computer_will_not_pick_for_a_remote_gm(gm):
    s = _up(gm, gm.remote)
    ok, msg = draft.do_sim_pick(gm)
    assert not ok and "GM" in msg and s.picks == []


def test_remote_gm_gets_the_clock_and_their_pick_lands(gm):
    s = _up(gm, gm.remote)
    gm.mp_host = Host(gm.remote.team_name)
    assert draft.remote_pick_tick(gm, now=0) == "waiting"
    clock = gm._mp_draft_clock
    kid = gm.league.draft_prospects[30]
    res = gm._mp_draft_pick({"player_id": str(kid.id),
                             "clock_id": clock["clock_id"]},
                            gm.remote, "Pal")
    assert res[0], res
    assert draft.remote_pick_tick(gm, now=5) == "picked"
    assert gm.remote.prospects == [kid]
    assert kid.team_name == gm.remote.team_name
    assert kid not in gm.league.draft_prospects
    assert len(s.picks) == 1 and gm.mp_host.synced == 1


def test_remote_clock_runs_out(gm):
    s = _up(gm, gm.remote)
    gm.mp_host = Host(gm.remote.team_name)
    draft.remote_pick_tick(gm, now=0)
    assert draft.remote_pick_tick(gm, now=59) == "waiting"
    assert draft.remote_pick_tick(gm, now=61) == "picked"
    assert len(s.picks) == 1 and len(gm.remote.prospects) == 1


def test_offline_gm_is_never_picked_for_without_the_host_asking(gm):
    s = _up(gm, gm.remote)
    gm.mp_host = Host(None)
    for now in (0, 100, 1000):
        assert draft.remote_pick_tick(gm, now=now) == "offline"
    assert s.picks == []
    assert draft.do_sim_pick(gm, for_remote_gm=True)[0]


def test_client_pick_goes_to_the_host(gm):
    _up(gm, gm.user_team)
    sent = []
    gm.mp_client = types.SimpleNamespace(
        send_action=lambda *a: sent.append(a))
    kid = gm.league.draft_prospects[0]
    assert not draft.do_draft_pick(gm, kid.id)[0]
    gm._mp_draft_answer = {"clock_id": "c1", "answered": False}
    assert draft.do_draft_pick(gm, kid.id)[0]
    assert sent[0][0] == "draft_pick"
    assert sent[0][1]["player_id"] == str(kid.id)
    assert kid in gm.league.draft_prospects
    assert not draft.do_sim_pick(gm)[0]


def test_pick_trades_leave_out_other_people(gm):
    _up(gm, gm.user_team)
    info = draft.trade_pick_info(gm)
    names = {p["name"] for p in info["partners"]}
    assert names and gm.remote.team_name not in names
    slot = next(s for s in gm.league.entry_draft_session.slots
                if s["owner"] == gm.remote.team_name)
    res = draft.do_trade_pick_propose(
        gm, gm.remote.team_name, slot["overall"], info)
    assert not res["ok"] and "another GM" in res["error"]


def _older(n):
    out = []
    for i in range(n):
        p = Player("Old%d" % i, "Kid", 21, PlayerPosition.CENTER)
        p.nationality, p.birth_date = "Canada", "2006-01-01"
        out.append(p)
    return out


def test_undrafted_never_land_on_a_persons_farm_or_vanish(gm):
    lg = gm.league
    for t in lg.teams:
        t.ahl_roster = []
        t.affiliate_team = types.SimpleNamespace(parent_team=t)
    lg.free_agents = []
    lg.undrafted_pool = kids = _older(30)
    signed, _e, _r = dn.process_undrafted_pool(lg, 2027)
    assert signed > 0
    assert gm.user_team.ahl_roster == [] and gm.remote.ahl_roster == []
    farm = [p for t in lg.teams for p in t.ahl_roster]
    assert {p.id for p in farm + lg.free_agents} == {p.id for p in kids}


def test_farm_cleanup_leaves_a_persons_prospects_alone(gm):
    import ahl_league as al
    for t in gm.league.teams:
        t.prospects = [Player("P%d" % i, t.team_name, 20,
                              PlayerPosition.CENTER) for i in range(al.PROSPECTS_MAX + 8)]
    al.prune_long_run(gm.league, rollover=False)
    size = {t.team_name: len(t.prospects) for t in gm.league.teams}
    assert size[gm.user_team.team_name] == al.PROSPECTS_MAX + 8
    assert size[gm.remote.team_name] == al.PROSPECTS_MAX + 8
    assert min(size.values()) == al.PROSPECTS_MAX


def test_prospect_stories_reach_the_inbox(gm, monkeypatch):
    import draft_stories
    import headlines
    got = []
    monkeypatch.setattr(headlines, "deliver",
                        lambda app, msg, **k: got.append(msg))
    gm.current_date = date(2027, 6, 20)
    kid = gm.league.draft_prospects[0]
    draft_stories.deliver_prospect_stories(
        gm, {kid: {"title": "T", "body": "B"}})
    assert got[0].content == "B" and got[0].date_sent == date(2027, 6, 20)


def test_recap_shows_the_scouts_view_not_the_truth(gm):
    import draft_recap
    from scouting_profiles import belief_overall
    kid = gm.league.draft_prospects[0]
    row = draft_recap._pick_dict(1, 1, "X", kid, 2027)
    assert row["overall_rating"] == round(belief_overall(kid, team=None))
    assert row["potential"] == kid.potential_grade


def test_class_uses_real_defence_positions(gm):
    assert not [p for p in gm.league.draft_prospects
                if p.primary_position is PlayerPosition.DEFENSE]
    from prospect_development import _pos_group
    for pos in (PlayerPosition.LEFT_DEFENSE, PlayerPosition.RIGHT_DEFENSE):
        assert _pos_group(Player("A", "B", 19, pos)) == "D"
