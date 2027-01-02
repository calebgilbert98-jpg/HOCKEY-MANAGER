# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""The season meeting and the owner know what is wrong in the room (PD-58)."""
import random
from datetime import date, timedelta
from types import SimpleNamespace as NS

import fallouts
import room_talk
from manager_career import BoardSystem

DAY = date(2026, 9, 15)


def man(i, ovr=80, **kw):
    base = dict(id=i, first_name="Al", last_name=f"Man{i}",
                full_name=f"Al Man{i}", fallout=None, relationships={},
                composure=70, teamwork=70, discipline=70, happiness=70,
                morale=70, transfer_requested=False,
                overall_rating=lambda: ovr)
    base.update(kw)
    return NS(**base)


def club(*men):
    coach = NS(id="c1", full_name="Bo Bench", gm_trust=60.0,
               man_management=80)
    return NS(team_name="Testers", roster=list(men)), coach


def test_a_quiet_room_has_nothing_to_bring_up():
    team, coach = club(man(1), man(2))
    assert room_talk.topic(team) is None
    assert room_talk.raises(team, coach) == ""
    assert room_talk.settle(team, coach, "mine") == ("", 0, "")


def test_he_brings_up_the_worst_dispute_by_name():
    a, b = man(1), man(2)
    team, coach = club(a, b)
    for p, heat, stage in ((a, 30, 0), (b, 60, 1)):
        fallouts.push(p, team, heat, "contract")
        p.fallout["stage"] = stage
    said = room_talk.raises(team, coach)
    assert "Man2" in said and "his contract" in said


def test_a_feud_between_two_players_comes_up():
    a, b = man(1), man(2)
    a.relationships[2] = b.relationships[1] = -70
    team, coach = club(a, b)
    assert {"Man1", "Man2"} <= set(
        room_talk.raises(team, coach).replace(".", "").split())
    room_talk.settle(team, coach, "sit")
    assert a.relationships[2] > -70


def test_hotheads_dont_make_up():
    a, b = (man(i, composure=35, teamwork=35, discipline=35)
            for i in (1, 2))
    a.relationships[2] = b.relationships[1] = -60
    team, coach = club(a, b)
    room_talk.settle(team, coach, "sit")
    assert a.relationships[2] < -60


def _promise(monkeypatch, after):
    p = man(1)
    team, coach = club(p)
    fallouts.push(p, team, 50, "contract")
    p.fallout["stage"] = 1
    room_talk.settle(team, coach, "mine", DAY)
    held, trust = p.fallout["told_coach"], coach.gm_trust
    sent = []
    monkeypatch.setattr(room_talk, "_letter", lambda *a: sent.append(a[4]))
    p.fallout["heat"] = after
    early = room_talk.look_again(None, team, coach, p, held, False,
                                 DAY + timedelta(20))
    assert early == "" and not sent
    room_talk.look_again(None, team, coach, p, held, False,
                         DAY + timedelta(43))
    assert "told_coach" not in p.fallout and len(sent) == 1
    return coach.gm_trust - trust


def test_what_you_said_you_would_do_is_looked_at_again(monkeypatch):
    assert _promise(monkeypatch, 55.0) < 0
    assert _promise(monkeypatch, 15.0) > 0


def test_an_ai_club_settles_it_too():
    p = man(1)
    team, coach = club(p)
    fallouts.push(p, team, 50, "contract")
    p.fallout["stage"] = 1
    assert room_talk.ai_settle(team, coach, DAY) == "coach"
    assert p.fallout["heat"] < 50


def test_the_owner_has_read_the_papers():
    p = man(1)
    team, _coach = club(p)
    fallouts.push(p, team, 80, "contract")
    p.fallout["stage"] = fallouts.PUBLIC

    def asked(who):
        random.seed(4)
        got, words = 0, ""
        for _ in range(300):
            board = BoardSystem()
            board.confidence = 30
            ok, _h, words = board.request_patience("2026-12-01", who)
            got += ok
        return got, words
    quiet, loud = asked(None), asked(team)
    assert loud[0] < quiet[0] and "Man1" in loud[1]


def test_the_meeting_has_the_step_only_when_needed():
    from test_season_meeting_layout import _screen
    screen = _screen("rookies")
    screen._choose("rookies", "earned")
    assert screen.draft["stage"] == "tactics"
    screen = _screen("rookies")
    p = screen.team.roster[0]
    p.fallout = None
    fallouts.push(p, screen.team, 50, "contract")
    p.fallout["stage"] = 1
    screen._choose("rookies", "earned")
    assert screen.draft["stage"] == "room"
    assert p.full_name.split()[-1] in screen.draft["log"][-1]["text"]
    screen._choose("room", "mine")
    assert screen.draft["stage"] == "tactics"
    assert p.fallout["told_coach"]
