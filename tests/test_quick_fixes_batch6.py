"""Queue rows in game_classes.py and game_manager_mp.py (2027-01-01)."""
import os
import re
import sys
from datetime import date, timedelta
from types import SimpleNamespace as NS

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import game_classes as gc  # noqa: E402

C = gc.PlayerPosition.CENTER


def _man(**kw):
    return gc.Player("A", "B", kw.pop("age", 24), kw.pop("pos", C), **kw)


# -- game_classes ----------------------------------------------------------

def test_lines_screen_lineup_is_snapshotted():
    men = {k: _man() for k in ("LW1", "C1", "RW1", "D1", "D2")}
    snap = gc.snapshot_team_lines(NS(lineup=dict(men)))
    assert snap["Forwards"][0] == [men[k].id for k in ("LW1", "C1", "RW1")]
    assert snap["Defense"][0] == [men["D1"].id, men["D2"].id]


def test_mail_runs_on_the_careers_calendar():
    now = [date(2031, 2, 1)]
    before = gc._career_clock
    gc.set_career_clock(lambda: now[0])
    try:
        mail = gc.EmailMessage(requires_response=True,
                               response_deadline=date(2031, 2, 4))
        assert mail.date_sent == date(2031, 2, 1) and not mail.is_overdue()
        now[0] = date(2031, 2, 10)
        assert mail.is_overdue() and mail.get_age_days() == 9
        mail.mark_as_read()
        assert mail.date_read == date(2031, 2, 10)
    finally:
        gc.set_career_clock(before)


def test_every_potential_rung_has_its_own_pace_and_value():
    speeds = [gc.Player.GRADE_DEVELOPMENT[g]["development_speed"]
              for g in gc.Player.POTENTIAL_LADDER]
    assert speeds == sorted(speeds) and len(set(speeds)) == len(speeds)
    top, next_ = _man(age=20), _man(age=20)
    next_.__dict__.update({k: v for k, v in top.__dict__.items()
                           if k != "id"})
    top.potential_grade, next_.potential_grade = "A+", "A"
    assert top.value >= next_.value


def test_default_players_are_hockey_sized_and_can_do_their_job():
    for _ in range(40):
        feet, inches = re.match(r"(\d)'(\d+)\"", _man().height).groups()
        assert 69 <= int(feet) * 12 + int(inches) <= 77


def test_a_club_with_no_goalie_invents_none():
    team = NS(get_players_by_position=lambda pos: [])
    assert gc.Team.get_starting_goalie(team) is None


def test_last_placed_games_avoid_breaks_and_have_a_start_time():
    lg = gc.League.__new__(gc.League)
    a, b = NS(team_name="A"), NS(team_name="B")
    start = date(2027, 2, 1)
    games, count = [], {"A": 0, "B": 0}
    left = lg._force_schedule_remaining(
        [(a, b, "HOME")], [a, b], games, {}, {}, {}, count,
        start, start + timedelta(days=9),
        breaks=[(start, start + timedelta(days=5))])
    assert not left and games[0]["time"]
    assert games[0]["date"] > start + timedelta(days=5)
    # Nowhere else to go: a break day beats a missing game.
    left = lg._force_schedule_remaining(
        [(a, b, "HOME")], [a, b], games, {}, {}, {}, count,
        start, start + timedelta(days=1),
        breaks=[(start, start + timedelta(days=5))])
    assert not left and len(games) == 2


# -- multiplayer -----------------------------------------------------------

class Host:
    host_name = "Host GM"

    def __init__(self):
        self.synced = []

    def broadcast_state_async(self, label):
        self.synced.append(label)


def _gm():
    from game_manager import GameManager
    gm = GameManager.__new__(GameManager)
    gm._mp_pending_offers, gm.mp_client, gm.mp_host = {}, None, Host()
    gm.news_log = []
    return gm


def test_an_offer_to_the_hosts_club_waits_for_the_host():
    gm = _gm()
    shown, answers = [], []
    gm._mp_show_trade_offer = shown.append
    gm._mp_resolve_trade_response = answers.append
    star = _man()
    star.overall_rating = lambda: 88
    res = gm._mp_offer_to_host(
        {"manager": "Pat"}, NS(team_name="A"), NS(team_name="H"),
        [star], [], [], [])
    assert res[0] and res[2] is False
    offer = shown[0]
    assert offer["offer_id"] in gm._mp_pending_offers
    assert offer["offer"]["players_out"][0]["ovr"] == 88
    gm._mp_answer_trade_offer(offer["offer_id"], "accept")
    assert answers[0]["decision"] == "accept" and gm.mp_host.synced


def test_offer_text_is_readable():
    pytest.importorskip("PySide6")
    from native_ui.screens.multiplayer import MultiplayerScreen
    text = MultiplayerScreen._offer_text({
        "players_out": [{"id": "1", "name": "Al Ba", "pos": "C",
                         "salary": 5000000, "clause": "NTC"}],
        "retention": {"1": 25},
        "picks_in": [{"desc": "2028 Round 1 (A)"}]})
    assert "Al Ba (C), $5,000,000, 25% retained, NTC" in text
    assert "You send:\n  2028 Round 1 (A) pick" in text and "{" not in text


def test_a_clients_deal_leaves_the_hosts_board_alone():
    gm = _gm()
    gm.user_team, gm.career = NS(team_name="H"), object()
    mine = gm.career
    with gm._mp_acting_as(NS(team_name="A")):
        assert gm.career is not mine and gm.user_team.team_name == "A"
    assert gm.career is mine and gm.user_team.team_name == "H"


def test_clients_cannot_make_the_host_save_over_and_over():
    gm = _gm()
    saves = []
    gm.save_manager = NS(save_game=lambda: saves.append(1))
    assert gm._mp_request_save({}, None, "Pat")[0]
    assert not gm._mp_request_save({}, None, "Pat")[0]
    assert len(saves) == 1


def test_a_free_agents_counter_is_sent_as_a_signing(monkeypatch):
    import mp_routes
    gm = _gm()
    sent = []
    monkeypatch.setattr(mp_routes, "_mp_route",
                        lambda app, action, params: sent.append(
                            (action, params)) or True)
    gm._mp_client_mode = lambda: True
    gm._find_inbox_player = lambda data: NS(id="9")
    for extension, action in ((False, "sign_free_agent"),
                              (True, "extend_contract")):
        card = NS(action_done=False, id="m1", action_data={
            "asking_price": 5, "years": 2, "is_extension": extension})
        assert gm.accept_contract_counter(card)
        assert sent[-1][0] == action and sent[-1][1]["message_id"] == "m1"
        assert card.action_done is False    # the host closes the card


def test_a_special_teams_extra_can_shoot_in_the_quick_sim():
    src = open(os.path.join(ROOT, "bulk_event_model.py"),
               encoding="utf-8").read()
    assert "self.finish[p.id] = shooter_skill_composite(p)" in src
