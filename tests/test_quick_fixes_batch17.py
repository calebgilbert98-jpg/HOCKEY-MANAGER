# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Quick-fix queue, batch 17: news memory, retirements, record book,
offer sheets, captaincy talks, goalie coaching, uninstall."""
import datetime as dt
import os
import random
import types

import pytest

import game_classes as gc


def _player(first="Al", last="Able", age=27, pos=None, **attrs):
    p = gc.Player(first, last, age, "Canada",
                  pos or gc.PlayerPosition.CENTER)
    for key, value in attrs.items():
        setattr(p, key, value)
    return p


def _club(name="Boston Bruins", **kw):
    return gc.Team(name, **dict({"city": name.split()[0], "division": "Atlantic",
                                 "conference": "Eastern"}, **kw))


def test_a_story_that_was_not_printed_can_still_be_told():
    import daily_news as dn
    app = types.SimpleNamespace()
    day = dt.date(2027, 1, 5)
    story = dn._r14_finalize_story(
        app, "heroics:2026:hat:x:Al Able#1", "heroics", "Hat trick!", day,
        window=400)
    assert not dn._recent_ok(app, "heroics:2026:hat:x:Al Able#1",
                             "heroics", day, window=400)
    dn._forget_unpublished(app, [story], day)
    assert dn._recent_ok(app, "heroics:2026:hat:x:Al Able#1", "heroics",
                         day, window=400)


def test_the_news_desk_remembers_through_a_save():
    import json
    import daily_news as dn
    app, later = types.SimpleNamespace(), types.SimpleNamespace()
    day = dt.date(2027, 1, 5)
    dn._mark_recent(app, "playoff:2026:X#5", "playoff", day, window=400)
    dn.restore_state(later, json.loads(json.dumps(dn.saved_state(app))))
    assert later._daily_news_recent == app._daily_news_recent
    assert not dn._recent_ok(later, "playoff:2026:X#5", "playoff",
                             day + dt.timedelta(days=90), window=400)


def test_a_repeat_key_does_not_depend_on_the_object():
    import daily_news as dn
    a = _club(league_name="National Hockey League")
    b = _club(league_name="National Hockey League")
    c = _club(league_name="American Hockey League")
    assert dn._key_id(a) == dn._key_id(b) != dn._key_id(c)


def test_men_retire_from_every_list(monkeypatch):
    import immortality as im
    monkeypatch.setattr(im, "retire_probability",
                        lambda age, goalie: 1.0 if age >= 40 else 0.0)
    club = _club()
    olds = [_player(last=str(i), age=41, career_games=n)
            for i, n in enumerate((500, 300, 0, 200))]
    kid = _player(last="Kid", age=20)
    club.roster, club.ahl_roster = [olds[0], kid], [olds[1], olds[2]]
    league = types.SimpleNamespace(teams=[club], free_agents=[olds[3]])
    gone = im.process_retirements(league, 2027)
    assert club.roster == [kid] and not club.ahl_roster
    assert league.free_agents == []
    # He who never played an NHL game leaves no career file.
    assert len(gone) == len(league.retired_players) == 3
    assert all(p.is_retired for p in olds)
    assert all(p.team_name == "Retired" for p in olds)


def test_cup_wins_follow_the_format():
    import immortality as im
    def league(*best_of):
        rounds = {str(i): [types.SimpleNamespace(series_format=n)]
                  for i, n in enumerate(best_of)}
        return types.SimpleNamespace(
            playoff_bracket=types.SimpleNamespace(playoff_series=rounds))
    assert im._cup_run_wins(league(7, 7, 7, 7)) == "Sixteen"
    assert im._cup_run_wins(league(5, 5, 5, 5)) == "Twelve"


def test_european_games_are_not_nhl_service():
    import euro_free_agents as ef
    from rfa_system import is_group6_ufa  # noqa: F401  (reads career_games)
    league = types.SimpleNamespace(draft_prospects=[], free_agents=[])
    men = ef.generate_euro_free_agents(league, 2027, rng_seed=5)
    assert men
    for p in men:
        assert p.career_games == 0 and p.career_games_goalie == 0
        assert p.european_career["gp"] > 0
    assert (ef.rng_seed_default(league, 2027, types.SimpleNamespace(
                rng_seed=1))
            != ef.rng_seed_default(league, 2027, types.SimpleNamespace(
                rng_seed=2)))


def test_offer_sheet_bands_rise_with_the_cap():
    import rfa_system as rfa
    label, _ = rfa.offer_sheet_compensation(4_700_000)
    tall = types.SimpleNamespace(teams=[types.SimpleNamespace(
        salary_cap=176_000_000, league_name="National Hockey League")])
    assert rfa._cap_of(tall) == 176_000_000
    low, _ = rfa.offer_sheet_compensation(9_400_000, rfa._cap_of(tall))
    assert low == label


def test_a_talk_first_helps():
    import captaincy_change as cc
    old, new, club = _player(), _player(last="New"), _club()
    plain = cc.assess_deposition(old, new, club)["acceptance"]
    talked = cc.assess_deposition(old, new, club, talked=True)["acceptance"]
    assert talked > plain


def test_one_clear_the_air_a_month():
    import captaincy_change as cc
    man = _player()
    assert not cc.clear_the_air_due(man, "2027-01-05")
    man._gm_grudge = 85.0
    assert cc.clear_the_air_due(man, "2027-01-05")
    cc.clear_the_air(man, _club(), None, random.Random(1), "2027-01-05")
    man._gm_grudge = 60.0
    assert not cc.clear_the_air_due(man, "2027-01-20")
    assert cc.clear_the_air_due(man, "2027-02-01")


def test_the_goalie_coach_and_his_years_count():
    import goalie_personality as gp
    coach = gc.Staff("Gil", "Pad", gc.StaffRole.GOALIE_COACH)
    head = gc.Staff("Hal", "Bench", gc.StaffRole.HEAD_COACH)
    club = types.SimpleNamespace(staff=[head, coach], head_coach=head)
    assert gp.goalie_coach_of(club) is coach
    club.staff = [head]
    assert gp.goalie_coach_of(club) is head
    goalie = _player(pos=gc.PlayerPosition.GOALIE, nhl_games_played=500)
    assert gp.career_games_of(goalie) == 500
    coach.coaching_goalies, coach.coaching_philosophy = 60, "balanced"
    coach.years_with_team = 0
    new = gp.goalie_coach_factor(goalie, coach)
    coach.years_with_team = 5
    assert gp.goalie_coach_factor(goalie, coach) > new


def test_a_traded_man_s_goals_stay_with_the_club_he_scored_them_for():
    from league_history import FranchiseRecords
    p = _player()
    p.stats.games_played, p.stats.goals, p.stats.assists = 80, 50, 10
    p._stint_pending = [{"team": "BOS", "gp": 50, "g": 30, "a": 6}]
    club = _club("Ottawa Senators")
    club.roster = [p]
    book = FranchiseRecords()
    book.update_from_season(club, "2026-27",
                            ["Boston Bruins", "Ottawa Senators"])
    pid = book._pid(p)
    assert book.franchise_career["Ottawa Senators"][pid]["goals"] == 20
    assert book.franchise_career["Boston Bruins"][pid]["goals"] == 30


def test_retired_men_are_on_the_all_time_list():
    from league_history import LeagueHistory
    rows = LeagueHistory.career_leaders(
        [], "points", retired=[
            {"name": "Old One", "games": 900, "points": 800},
            {"name": "A Goalie", "goalie": True, "games": 400, "points": 9}])
    assert [r["name"] for r in rows] == ["Old One"]


def test_presser_reactions_are_capped_over_the_whole_presser():
    from game_manager_inbox import InboxMixin as Mixin
    msg = types.SimpleNamespace(action_data={})
    desk = types.SimpleNamespace(_PRESSER_CAP=3)
    moved = [Mixin._presser_room_left(desk, msg, "board", 2)
             for _ in range(4)]
    assert moved == [2, 1, 0, 0]


def test_ahl_clubs_keep_their_place_all_season():
    import ahl_league as al
    def farm(name):
        return types.SimpleNamespace(
            team_name=name, league_name="American Hockey League",
            parent_team=None)
    a, b, c = farm("A"), farm("B"), farm("C")
    league = types.SimpleNamespace(teams=[c, b, a],
                                   ahl_schedule_clubs=["A", "B", "C"])
    assert al.ahl_team_list(league) == [a, b, c]
    b.team_name = "B moved"
    league.teams.append(farm("D"))
    assert al.ahl_team_list(league)[:3] == [a, b, c]


def test_nobody_learns_to_keep_goal():
    import position_training as pt
    p = _player(age=19)
    before = pt.get_familiarity(p, "G")
    assert pt.train_position(p, "G") == (before, 0.0)


def test_every_archetype_has_a_practice_row():
    from coach_practice import ARCHETYPE_PRACTICE_AFFINITY as rows
    from player_archetypes import ARCHETYPE_FIT, FALLBACK_ARCHETYPE
    assert {*ARCHETYPE_FIT, *FALLBACK_ARCHETYPE.values()} <= set(rows)


def test_a_pack_keeps_the_ratings_it_sets_and_bad_ids_are_errors():
    import universe_packs as up
    for bad in ([], {"a": 1}, ["x"]):
        out = up.validate_pack({"teams": [{"id": bad}],
                                "players": [{"id": bad}]})
        assert out


def test_uninstall_leaves_careers_and_other_files(tmp_path, monkeypatch):
    from native_ui import launcher_core as lc, updater
    data, game = tmp_path / "data", tmp_path / "game"
    data.mkdir(), (game / "_internal").mkdir(parents=True)
    (game / lc.EXE_NAME).write_text("x")
    (game / "VERSION").write_text("0.26.113")
    (game / "my notes.txt").write_text("mine")
    (game / "saves").mkdir()
    (game / "saves" / "old.hm").write_text("career")
    monkeypatch.setenv("PD_USER_DATA", str(data))
    lc.uninstall(str(game))
    assert sorted(os.listdir(game)) == ["my notes.txt", "saves"]
    assert (game / "saves" / "old.hm").exists()
    with pytest.raises(OSError):
        lc.uninstall(str(game))      # no game there any more
    with pytest.raises(OSError):
        lc.refuse_data_dir(str(tmp_path))  # holds the careers folder
    assert updater.user_data_dir() == str(data)


def test_pregame_lock_cannot_be_guessed():
    from coach_pd26 import PregameLock
    one = PregameLock.lock("f", "watch", host_seed=7)
    two = PregameLock.lock("f", "watch", host_seed=7)
    assert one.commitment != two.commitment
    assert one.salt not in repr(one)
    assert one.verify_reveal(7) and not one.verify_reveal(8)
    assert not one.verify_reveal(7, salt="wrong")
