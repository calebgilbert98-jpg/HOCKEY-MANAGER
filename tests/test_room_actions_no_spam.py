"""Room actions can't be spammed (Chris, playing 0.26.119).

Bag skates and coach advice had no limit, and a speech, a practice and a
public backing each worked again every single day.
"""
import os
import random
import sys
from datetime import date, timedelta
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import coach_role_requests as crr  # noqa: E402
import dressing_room as dr  # noqa: E402
import manager_career as mc  # noqa: E402
import media_engine as me  # noqa: E402
import reputation_system as rs  # noqa: E402


class Clock:
    now = date(2026, 11, 2)


@pytest.fixture
def room(monkeypatch):
    random.seed(3)
    clock = Clock()
    monkeypatch.setattr(rs, "_now_provider", lambda: clock.now)
    men = [NS(id=i, first_name="Al", last_name=f"A{i}", full_name=f"Al A{i}",
              age=27, happiness=50, morale=50, controversy=10, reputation=50,
              relationships={}, playing_time_concern=0)
           for i in range(20)]
    team = NS(team_name="Detroit Red Wings", roster=men, ahl_roster=[],
              dynamics_log=[], line_control="coach", staff=[])
    coach = NS(full_name="Coach C", motivating=90, leadership=90,
               adaptability=99, man_management=99, controversy=0,
               gm_trust=100, control_need=10, reputation=50)
    return clock, team, coach


def mood(team):
    return [(p.happiness, p.morale) for p in team.roster]


ACTIONS = {
    "speech": lambda t, c: rs.apply_inspiring_speech(t, c, t.roster),
    "practice": lambda t, c: rs.apply_great_practice(t, c, t.roster),
    "bag_skate": lambda t, c: rs.apply_bag_skate(t, c, t.roster),
    "gm_advice": lambda t, c: rs.advise_coach(
        c, next(k for k in rs.ADVICE_TYPES if k != "feature_player"),
        t, t.roster),
    "gm_backing": lambda t, c: me.gm_public_backing(
        NS(media_narratives=[]), t, "room", user_triggered=True),
}


@pytest.mark.parametrize("kind", sorted(ACTIONS))
def test_a_repeat_moves_nothing_until_the_wait_is_over(room, kind):
    clock, team, coach = room
    act = ACTIONS[kind]
    act(team, coach)
    assert rs.action_wait(team, kind) == rs.ACTION_REST[kind]
    before, trust, log = mood(team), coach.gm_trust, len(team.dynamics_log)
    for day in range(rs.ACTION_REST[kind]):
        for _ in range(5):
            out = act(team, coach)
            assert out["too_soon"] and "again in" in str(
                out.get("text"))
        clock.now += timedelta(days=1)
    assert mood(team) == before and coach.gm_trust == trust
    assert len(team.dynamics_log) == log
    assert rs.action_wait(team, kind) == 0
    assert not act(team, coach).get("too_soon")


def test_a_refused_role_cannot_be_asked_until_he_says_yes(room):
    _clock, team, coach = room
    role = next(iter(crr.ROLES))
    crr.request_role(coach, team, team.roster[0], role,
                     rng=NS(random=lambda: 1.0))
    trust = coach.gm_trust
    again = crr.request_role(coach, team, team.roster[0], role,
                             rng=NS(random=lambda: 0.0))
    assert again["too_soon"] and not again["listened"]
    assert coach.gm_trust == trust


def test_swapping_the_lineup_pen_earns_nothing(room):
    _clock, team, coach = room
    start = sum(h for h, _m in mood(team))
    for _ in range(10):
        rs.set_line_control(team, "gm", {"win_pct": .3}, team.roster,
                            coach=coach, approach="discuss")
        rs.set_line_control(team, "coach", {}, team.roster, coach=coach)
    assert sum(h for h, _m in mood(team)) <= start


def test_a_talk_every_day_does_not_lift_the_room_every_day(room, monkeypatch):
    clock, team, _coach = room
    monkeypatch.setattr(dr, "_coach_influence", lambda t: 100)
    lifts = 0
    for _ in range(7):
        before = mood(team)
        out = dr.give_talk(team, "calm", {"situation": "pregame"},
                           day_key=clock.now.isoformat())
        assert out["boost"] >= 1        # still helps that night
        lifts += mood(team) != before
        clock.now += timedelta(days=1)
    assert lifts == 1


def test_private_chats_are_few_and_asking_again_resets_nothing(room):
    clock, team, _coach = room
    for i, p in enumerate(team.roster[:mc.CHATS_PER_WEEK]):
        assert mc.chats_left(team, clock.now) == mc.CHATS_PER_WEEK - i
        mc.chat_with_player(p, "praise", today=clock.now)
    assert mc.chats_left(team, clock.now) == 0
    p = team.roster[0]
    happy = p.happiness
    for _ in range(mc.CHAT_REST_DAYS - 1):
        clock.now += timedelta(days=1)
        mc.chat_with_player(p, "praise", today=clock.now)
    assert p.happiness == happy
    clock.now += timedelta(days=1)
    mc.chat_with_player(p, "praise", today=clock.now)
    assert p.happiness > happy


def test_the_waits_are_kept_with_what_the_save_keeps(room):
    _clock, team, coach = room
    rs.apply_bag_skate(team, coach, team.roster)
    # The save writes team.dressing_room; a loose field on the club is lost.
    assert "bag_skate" in team.dressing_room["action_days"]
