# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Disputes inside a club move through stages and mostly cool off (PD-51)."""
import random
from datetime import date, timedelta
from types import SimpleNamespace as NS

import pytest

import fallouts
import headlines
from game_manager import GameManager

DAY = date(2026, 12, 7)


def man(**kw):
    base = dict(id=7, full_name="Al Ames", controversy=20, loyalty=50,
                leadership=50, happiness=70, morale=70, ambition="home",
                transfer_requested=False, fallout=None)
    base.update(kw)
    return NS(**base)


def club(player, **kw):
    base = dict(coach=None, games=30, pct=0.5, units={}, led=0.6, skates=0,
                places={id(player): ("F", 2)}, stance="neutral", context={})
    base.update(kw)
    return base


TEAM = NS(team_name="Testers", roster=[])


def weeks(player, n, what, monkeypatch, **kw):
    """The stages he reaches in n weeks with the same complaints."""
    monkeypatch.setattr(fallouts, "complaints", lambda *a: dict(what))
    day, reached = DAY, []
    for _ in range(n):
        got = fallouts._weigh(player, TEAM, club(player, **kw), day)
        if got is not None:
            reached.append((got, day))
            if got == fallouts.REQUEST:
                break
        day += timedelta(7)
    return reached


def test_it_builds_one_stage_at_a_time(monkeypatch):
    random.seed(1)
    monkeypatch.setattr(fallouts, "tendencies", lambda p: {
        "patience": .1, "press": .98, "forgives": .1})
    got = weeks(man(), 200, {"scratched": 1.5}, monkeypatch)
    assert [s for s, _ in got] == [0, 1, 2, 3, 4]
    days = [d for _, d in got]
    assert all((b - a).days >= fallouts.MIN_DAYS
               for a, b in zip(days, days[1:]))


def test_it_cools_off_once_the_cause_is_gone(monkeypatch):
    random.seed(2)
    p = man()
    fallouts.push(p, TEAM, 50, "scratched", DAY)
    p.fallout["stage"] = fallouts.MEETING
    assert weeks(p, 30, {}, monkeypatch)[-1][0] == "over"
    assert p.fallout is None


def test_a_quiet_professional_keeps_it_inside(monkeypatch):
    def public(**kw):
        n = 0
        for i in range(150):
            p = man(id=i, **kw)
            n += any(s == fallouts.PUBLIC for s, _ in weeks(
                p, 20, {"scratched": .7}, monkeypatch))
        return n
    random.seed(3)
    quiet = public(controversy=5, loyalty=85, leadership=85)
    loud = public(controversy=85, loyalty=20, leadership=30)
    assert loud > 5 * max(1, quiet)


def test_healthy_weeks_out_count_and_injured_ones_do_not():
    p = man(stats=NS(games_played=10), is_injured=False)
    for games in (20, 23, 26, 29):
        out = fallouts._sat_out(p, games)
    assert out == 3
    for _ in range(4):                  # summer: it fades, slowly
        out = fallouts._sat_out(p, 29)
    assert out == 2
    hurt = man(stats=NS(games_played=10), is_injured=True)
    for games in (20, 23, 26, 29):
        assert fallouts._sat_out(hurt, games) == 0
    p.stats.games_played = 0            # a new season starts clean
    assert fallouts._sat_out(p, 1) == 0


def test_a_good_talk_cools_it_and_a_bad_one_does_not():
    import manager_career as mc
    p = man(first_name="Al", last_name="Ames", playing_time_concern=0)
    fallouts.push(p, TEAM, 50, "unhappy", DAY)
    mc.chat_with_player(p, "praise", today=DAY)
    assert p.fallout["heat"] < 50
    low = p.fallout["heat"]
    mc.chat_with_player(p, "discipline", today=DAY + timedelta(8))
    assert p.fallout["heat"] > low


def test_a_dispute_stays_behind_when_he_is_traded(monkeypatch):
    p = man()
    fallouts.push(p, TEAM, 90, "unhappy", DAY)
    p.fallout["stage"] = fallouts.PUBLIC
    there = NS(team_name="Elsewhere", roster=[p])
    assert fallouts.words(p, there) == ""
    monkeypatch.setattr(fallouts, "complaints", lambda *a: {})
    fallouts._weigh(p, there, club(p), DAY)
    assert p.fallout is None


def test_signing_or_taking_it_back_ends_it(monkeypatch):
    monkeypatch.setattr(fallouts, "complaints", lambda *a: {})
    p = man(transfer_requested=True)
    fallouts._weigh(p, TEAM, club(p), DAY)
    assert fallouts.stage_of(p, TEAM) == fallouts.REQUEST
    p.transfer_requested = False
    assert fallouts._weigh(p, TEAM, club(p), DAY) == "over"
    assert p.fallout is None


def test_the_monthly_roll_only_adds_heat(monkeypatch):
    import reputation_system as rs
    monkeypatch.setattr(rs, "trade_request_risk", lambda *a, **k: 5.0)
    p = man()
    team = NS(team_name="Testers", league_name=fallouts.NHL, wins=1,
              losses=1, roster=[p])
    headlines.monthly_trade_request_check(
        NS(league=NS(teams=[team]), current_date=DAY))
    assert not p.transfer_requested
    assert p.fallout["heat"] > 0 and p.fallout["stage"] is None


@pytest.fixture(scope="module")
def game():
    random.seed(5)
    gm = GameManager()
    gm._headless_sim = True
    gm.apply_startup_settings({
        "database_size": "Small", "fantasy_draft": False,
        "user_league": "NHL", "gm_name": "A"})
    gm.set_user_team("Detroit Red Wings")
    gm.setup_new_game()
    return gm


def test_a_new_league_is_quiet_and_you_get_the_letter(game):
    assert not fallouts.weekly(game)
    team = game.user_team
    p = team.roster[0]
    fallouts.push(p, team, 60, "unhappy", game.current_date)
    c = fallouts._club(game, team, game.current_date)
    before = len(team.inbox.messages)
    for stage in (fallouts.TENSION, fallouts.MEETING, fallouts.LEAK,
                  fallouts.PUBLIC):
        p.fallout["stage"] = stage
        fallouts._reached(game, team, p, stage, c, game.current_date)
        assert fallouts.words(p, team)
    assert len(team.inbox.messages) == before + 3
    assert not p.transfer_requested
    p.fallout["stage"] = fallouts.REQUEST
    fallouts._reached(game, team, p, fallouts.REQUEST, c, game.current_date)
    assert p.transfer_requested


def test_it_is_saved_with_him(game):
    from save_load_system import GameSaveManager
    saver = GameSaveManager(game)
    p = game.user_team.roster[1]
    fallouts.push(p, game.user_team, 50, "promise", DAY)
    assert saver._serialize_player(p)["fallout"] == p.fallout


# --- your answer ------------------------------------------------------------

@pytest.fixture
def split(game):
    """A public split between a player and his coach at the user's club."""
    team = game.user_team
    for mate in team.roster:
        mate.fallout = None
    p = team.roster[2]
    p.happiness = p.morale = 70
    fallouts.push(p, team, 80, "scratched", game.current_date)
    p.fallout["stage"] = fallouts.PUBLIC
    import dressing_room
    coach = dressing_room._room_head_coach(team)
    coach.gm_trust = coach.influence = 70
    yield game, team, p, coach
    p.fallout = None


def test_backing_either_man_has_a_price(split):
    game, team, p, coach = split
    mate = team.roster[5]
    mate.happiness, mate.fallout = 70, None
    p.relationships[mate.id] = 60
    fallouts.answer(game, team, p, "player")
    assert p.fallout["heat"] == 50 and p.happiness > 70
    assert mate.happiness > 70
    assert coach.gm_trust < 70 and coach.influence < 70

    p.fallout["heat"], p.happiness, mate.happiness = 80, 70, 70
    coach.gm_trust = coach.influence = 70
    fallouts.answer(game, team, p, "coach")
    assert p.fallout["heat"] > 80 and p.happiness < 70
    assert mate.happiness < 70
    assert coach.gm_trust > 70 and coach.influence == 70


def test_staying_out_of_it_upsets_both_a_little(split):
    game, team, p, coach = split
    fallouts.answer(game, team, p, "neutral")
    assert 70 < p.fallout["heat"] < 80
    assert 65 < p.happiness < 70 and 65 < coach.gm_trust < 70


def test_sides_form_among_men_with_the_same_problem(split):
    game, team, p, coach = split
    other = team.roster[6]
    p.relationships[other.id] = 0
    fallouts.push(other, team, 40, "coach", game.current_date)
    other.fallout["stage"] = fallouts.TENSION
    assert other in fallouts.sides(team, p)
    other.fallout["with"] = "gm"        # his problem is with you
    assert other not in fallouts.sides(team, p)
    other.fallout = None


def test_a_promise_is_checked_later():
    p = man(contract=NS(years_remaining=1, pending_extension_years=0),
            extension_talks={"refused": 3}, stats=NS(games_played=30),
            is_injured=False, pending_extension=None)
    fallouts.push(p, TEAM, 40, "contract", DAY)
    p.fallout["promised"] = DAY.isoformat()
    soon, late = DAY + timedelta(20), DAY + timedelta(60)
    assert "promise" not in fallouts.complaints(p, club(p), soon)
    assert "promise" in fallouts.complaints(p, club(p), late)
    p.extension_talks = None            # you sorted it out
    assert "promise" not in fallouts.complaints(
        p, club(p), date(2027, 7, 10))
    assert "promised" not in p.fallout


def test_a_letter_is_answered_once_and_never_stops_the_day(split):
    import workflow_inbox
    game, team, p, coach = split
    c = fallouts._club(game, team, game.current_date)
    p.fallout["stage"] = fallouts.LEAK
    fallouts._reached(game, team, p, fallouts.LEAK, c, game.current_date)
    letter = team.inbox.messages[0] if getattr(
        team.inbox.messages[0], "action_type", "") == "fallout" \
        else team.inbox.messages[-1]
    assert letter.action_type == "fallout"
    assert set(letter.action_data["choices"]) == {
        "coach", "player", "neutral"}
    assert workflow_inbox.classify(letter, game.current_date)[0] \
        != workflow_inbox.TIER_BLOCKER
    ok, _said = game._mp_fallout_answer(
        {"message_id": letter.id, "choice": "sack him"}, team, None)
    assert not ok and not letter.action_done
    ok, said = game._mp_fallout_answer(
        {"message_id": letter.id, "choice": "neutral"}, team, None)
    assert ok and letter.action_data["outcome"] == said
    heat = p.fallout["heat"]
    ok, _said = game._mp_fallout_answer(
        {"message_id": letter.id, "choice": "player"}, team, None)
    assert not ok and p.fallout["heat"] == heat


def test_ai_clubs_answer_their_own(game):
    team = next(t for t in game.league.teams
                if t.league_name == fallouts.NHL and t is not game.user_team)
    p = team.roster[0]
    fallouts.push(p, team, 50, "scratched", game.current_date)
    p.fallout["stage"] = fallouts.MEETING
    c = fallouts._club(game, team, game.current_date)
    fallouts._reached(game, team, p, fallouts.MEETING, c, game.current_date)
    assert p.fallout["answered"] == fallouts.MEETING
    p.fallout = None


# --- meetings, talks and the press (PD-58) ----------------------------------

def test_what_you_tell_the_press_starts_or_calms_a_dispute(game):
    import dressing_room
    team = game.user_team
    p = team.roster[3]
    p.fallout = None
    event = {"player_name": p.full_name}
    name = dressing_room._event_player_names(event)
    if p.full_name not in name:
        event = NS(players_involved=[p.full_name], player=p.full_name,
                   player_name=p.full_name)
    dressing_room.cascade_on_press(team, event, "critical")
    hot = p.fallout["heat"]
    assert hot > 0 and p.fallout["why"] == "press"
    dressing_room.cascade_on_press(team, event, "supportive")
    assert p.fallout["heat"] < hot
    p.fallout = None


def test_a_coach_at_odds_with_a_leader_is_heard_less(split):
    import dressing_room
    import reputation_system as rs
    game, team, p, coach = split
    p.fallout = None
    lead = rs.team_hierarchy(team.roster)["Team Leaders"][0]
    before = dressing_room.talk_taste(team, lead)[0]
    assert fallouts.talk_weight(team) == 0
    fallouts.push(lead, team, 60, "coach", game.current_date)
    lead.fallout["stage"] = fallouts.MEETING
    assert fallouts.talk_weight(team) > 0
    after, words = dressing_room.talk_taste(team, lead)
    assert after["calm"] < before["calm"] or before["calm"] == -2
    assert "odds" in words
    lead.fallout = None


def test_the_coach_brings_it_up_and_straight_talk_helps(split):
    import coach_checkins
    game, team, p, coach = split
    room = coach_checkins.room_state(team)
    assert room["messy"] and room["dispute"]["name"] == p.full_name
    heat = p.fallout["heat"]
    fallouts.after_checkin(team, "direct")
    assert p.fallout["heat"] < heat
    heat = p.fallout["heat"]
    fallouts.after_checkin(team, "demand")
    assert p.fallout["heat"] > heat


# --- what is left of it -----------------------------------------------------

def _left_angry(player, **kw):
    player.fallout = {"club": "Testers", "why": "coach", "with": "coach",
                      "coach": "9", "heat": 80.0, "stage": fallouts.PUBLIC,
                      "moved": DAY.isoformat(), **kw}


def test_he_remembers_the_coach_wherever_he_goes(monkeypatch):
    import dressing_room
    import reputation_system as rs
    monkeypatch.setattr(rs, "_now", lambda: DAY)
    bench = {"Testers": NS(id=8, full_name="New Man"),
             "Elsewhere": NS(id=9, full_name="Old Foe")}
    monkeypatch.setattr(dressing_room, "_room_head_coach",
                        lambda t: bench[t.team_name])
    p = man()
    _left_angry(p)
    there = NS(team_name="Elsewhere", roster=[])
    pull, words = rs.who_he_knows(p, there)
    assert pull == -1 and "Old Foe" in words
    assert rs.who_he_knows(p, TEAM) == (0.0, "")    # the coach is gone
    # He signs there all the same: it starts again.
    monkeypatch.setattr(fallouts, "complaints", lambda *a: {})
    fallouts._weigh(p, there, club(p, coach=bench["Elsewhere"]), DAY)
    assert p.fallout["club"] == "Elsewhere" and p.fallout["heat"] > 10
    assert len(p.fallout_past) == 1


def test_an_old_fallout_with_the_club_fades(monkeypatch):
    import reputation_system as rs
    p = man(fallout_past=[{"club": "Testers", "with": "gm", "coach": None,
                           "day": DAY.isoformat()}])
    seen = []
    for years in (0, 2, 5):
        monkeypatch.setattr(rs, "_now",
                            lambda y=years: date(2026 + y, 12, 7))
        seen.append(fallouts.what_he_remembers(p, TEAM)[0])
    assert seen[0] == -1 and -0.6 < seen[1] < -0.4 and seen[2] == 0


def test_a_new_coach_ends_it(monkeypatch):
    monkeypatch.setattr(fallouts, "complaints", lambda *a: {})
    p = man()
    _left_angry(p)
    assert fallouts._weigh(p, TEAM, club(
        p, coach=NS(id=10, full_name="Fresh Start")), DAY) == "over"
    assert p.fallout is None


def test_a_trade_demand_is_remembered_on_his_first_night_back():
    import reputation_system as rs
    p = man(first_name="Al", last_name="Ames", reputation=60)
    old, new = (NS(team_name="Testers", team_id=1, roster=[]),
                NS(team_name="Elsewhere", team_id=2, roster=[p]))
    store = []
    rs.record_fan_hate(store, p, old, "trade_demand", "He asked out.",
                       intensity=40, grudge=55)
    assert len(rs.consume_homecomings(store, old, new)) == 1
    assert not rs.consume_homecomings(store, old, new)
    assert rs.simmering_hate(store, old, new)


def test_how_many_depends_on_the_league_not_on_a_quota(monkeypatch):
    """Chris, 2027-01-02: real-life averages that move with the league."""
    def blowups(temper, sore):
        random.seed(8)
        n = 0
        for i in range(120):
            p = man(id=i, controversy=temper, loyalty=40, leadership=40)
            n += any(s == fallouts.PUBLIC for s, _ in weeks(
                p, 26, {"scratched": sore}, monkeypatch))
        return n
    calm, angry = blowups(10, .5), blowups(70, 1.0)
    assert angry > calm + 10
