# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Life after playing, and loyalty (Chris, 2027-01-02)."""
import collections
import random
from types import SimpleNamespace as NS

import pytest

import immortality
import second_career as sc
import staff_market
from game_manager import GameManager


@pytest.fixture(scope="module")
def game():
    random.seed(9)
    gm = GameManager()
    gm._headless_sim = True
    gm.apply_startup_settings({
        "database_size": "Small", "fantasy_draft": False,
        "user_league": "NHL", "gm_name": "Chris"})
    gm.set_user_team("Montreal Canadiens")
    gm.setup_new_game()
    return gm


@pytest.fixture(scope="module")
def clubs(game):
    return {t.team_name: t for t in game.league.teams
            if t.league_name == "National Hockey League"}


def veteran(game, club, years=10, skater=0, **kw):
    """One of the club's men, with a career there."""
    from game_classes import _team_abbr_safe
    man = [p for p in club.roster
           if "GOAL" not in str(p.primary_position).upper()][skater]
    man.season_history = [
        {"season": 2025 - n, "team": _team_abbr_safe(club.team_name),
         "gp": 80, "g": 30, "a": 40} for n in range(years)]
    traits = dict(career_games=80 * years, career_goals=30 * years,
                  career_assists=40 * years, career_points=70 * years,
                  stanley_cups=2, leadership=88, hockey_iq=85, morale=90,
                  happiness=90, loyalty=85, age=38, composure=80,
                  birthplace="Québec, QC", nationality="Canada",
                  last_team_name=club.team_name,
                  career_accolades=[{"award": "hart"}, {"award": "selke"}])
    traits.update(kw)
    for key, value in traits.items():
        setattr(man, key, value)
    return man


def hire(game, man):
    for seed in range(40):
        staff = staff_market.veteran_to_staff(
            man, game.league, random.Random(seed))
        if staff is not None:
            return staff
    raise AssertionError("he never wanted a job")


def test_ten_years_and_respect_for_the_gm_mean_something(game, clubs):
    mine, other = clubs["Montreal Canadiens"], clubs["Dallas Stars"]
    staff = hire(game, veteran(game, mine))
    assert staff.played_for == {mine.team_name: 10}
    assert sc.gm_respect(staff, mine) >= .8 and \
        sc.gm_respect(staff, other) == 0
    pay = staff_market.ask_of(staff)
    chance = [staff_market.acceptance_chance(staff, t, pay)
              for t in (mine, other)]
    assert chance[0] > chance[1] + .2
    assert sc.starting_trust(staff, mine) >= 88 and \
        sc.starting_trust(staff, other) == 70
    assert "10 seasons" in sc.belonging(staff, mine)[1]
    # A new GM has to earn it himself.
    was, mine.gm_name = mine.gm_name, "Somebody Else"
    assert sc.gm_respect(staff, mine) == 0
    mine.gm_name = was


def test_as_your_assistant_gm_the_players_talk_to_him(game, clubs):
    from game_classes import StaffRole
    from reputation_system import who_he_knows
    mine = clubs["Montreal Canadiens"]
    mate = clubs["Dallas Stars"].roster[3]
    man = veteran(game, mine, skater=1)
    man.relationships[mate.id] = 80
    staff = hire(game, man)
    staff.role, staff.assignment = StaffRole.ASSISTANT_GENERAL_MANAGER, "nhl"
    before = who_he_knows(mate, mine)[0], sc.room_voice(mine)
    mine.staff.append(staff)
    try:
        assert sc.room_voice(mine) > before[1] + .3
        pull, words = who_he_knows(mate, mine)
        assert pull >= .7 > before[0] and staff.last_name in words
    finally:
        mine.staff.remove(staff)


def test_a_quebec_born_habs_legend_has_the_city_behind_him(game, clubs):
    from fan_sentiment import nudge_for_coaching_change
    from reputation_system import coach_fan_appeal
    mtl, ana = clubs["Montreal Canadiens"], clubs["Anaheim Ducks"]
    legend = hire(game, veteran(game, mtl, skater=2))
    stranger = NS(birthplace="Dallas, TX", id="x", controversy=20,
                  base_controversy=20, years_with_team=0)
    assert legend.icon_team == mtl.team_name and legend.icon_level == "icon"
    assert legend.favorite_team == mtl.team_name
    assert sc.backing(legend, mtl) > .7 > .1 > sc.backing(stranger, mtl)
    assert sc.backing(legend, ana) < .1
    assert sc.leash(legend, mtl) > 9
    ctx = {"win_pct": .45, "team_name": mtl.team_name}
    assert coach_fan_appeal(legend, ctx)["score"] > 12 + coach_fan_appeal(
        stranger, ctx)["score"]

    def reaction(coach, fired):
        mtl.fan_sentiment = 60.0
        return nudge_for_coaching_change(mtl, fired, coach=coach)
    assert reaction(legend, False) > reaction(stranger, False) + 3
    assert reaction(legend, True) < reaction(stranger, True) - 3


def test_the_microphones_suit_some_men(clubs):
    mtl, ana = clubs["Montreal Canadiens"], clubs["Anaheim Ducks"]
    able, lost = (NS(media_handling=v, adaptability=v, confidence=v,
                     controversy=100 - v, birthplace="", id=str(v))
                  for v in (88, 38))
    assert sc.media_ease(able, mtl) > sc.media_ease(able, ana) > 0
    assert sc.media_ease(lost, mtl) < sc.media_ease(lost, ana) < 0


def test_a_coach_becomes_a_legend_too(clubs):
    """Scotty Bowman."""
    det, chi = clubs["Detroit Red Wings"], clubs["Chicago Blackhawks"]
    bowman = NS(birthplace="", id="b", career_record=[
        {"team": det.team_name, "role": "Head Coach",
         "playoff": "Won Stanley Cup" if n % 3 == 0 else "Lost Round 2",
         "jack_adams": n == 2} for n in range(9)])
    assert sc.legend_at(bowman, det.team_name) > .9
    assert sc.backing(bowman, det) > .6 > sc.backing(bowman, chi)
    helper = NS(birthplace="", id="h", career_record=[
        dict(row, role="Video Coach") for row in bowman.career_record])
    assert sc.legend_at(helper, det.team_name) < .45


def test_the_number_hangs_where_he_became_a_legend(game, clubs):
    mtl, fla = clubs["Montreal Canadiens"], clubs["Florida Panthers"]
    man = veteran(game, mtl, years=12, skater=3)
    man.season_history.append({"season": 2026, "team": "FLA", "gp": 60})
    snap = immortality.snapshot_player(man, fla.team_name, 2026)
    assert sc.legend_of(snap, sc.clubs_of(man, clubs.values()))[0] == \
        mtl.team_name


def test_there_is_a_place_for_different_men(game, clubs):
    roles = collections.Counter()
    rng = random.Random(4)
    for club in clubs.values():
        for p in club.roster:
            roles[sc.choose_role(p, rng).value] += 1
    assert len(roles) >= 8
    assert roles["Assistant Coach"] + roles["Skills Coach"] > 100
    assert roles["Professional Scout"] + roles["Amateur Scout"] > 60
    assert 5 < roles["Assistant General Manager"] < 150


def test_boys_dream_of_the_club_down_the_road(clubs):
    teams = list(clubs.values())
    for where, club in (("Laval, QC", "Montreal Canadiens"),
                        ("Winnipeg, MB", "Winnipeg Jets"),
                        ("Dallas, TX", "Dallas Stars")):
        assert sc.boyhood_team(NS(birthplace=where, nationality="", id="1"),
                               teams) == club
    assert sc.boyhood_team(NS(birthplace="Stockholm", nationality="Sweden",
                              id="2"), teams) == ""


def test_when_a_man_retires_depends_on_the_man():
    def chance(level=74, **kw):
        kw = dict(dict(determination=70, stanley_cups=0), **kw)
        signed = kw.pop("signed", True)
        return immortality.retire_chance(
            NS(overall_rating=lambda: level, **kw), kw.pop("age", 38),
            False, signed)
    assert chance(86) < chance() < chance(64)
    assert chance(76, ambition="cup") < chance(76, ambition="cup",
                                               stanley_cups=1)
    assert chance(signed=False) > chance()
    assert chance(80, age=34) == 0 == chance(62, age=32, signed=False)
    assert chance(64, age=34, signed=False) > 0


def test_your_own_man_writes_to_you_and_it_survives_a_save(game, clubs):
    mine = clubs["Montreal Canadiens"]
    man = veteran(game, mine, skater=4, age=45)
    mail = len(game.user_team.inbox.messages)
    name = man.full_name
    for seed in range(60):
        random.seed(seed)
        state = random.Random(seed)
        staff = staff_market.veteran_to_staff(man, game.league, state)
        if staff:
            break
    mine.second_career_asks = [sc.ask_letter(staff, mine, {
        "games": 800, "points": 700})]
    game._second_career_mail()
    letter = max(game.user_team.inbox.messages,
                 key=lambda m: m.subject == f"{name} retires")
    assert len(game.user_team.inbox.messages) == mail + 1 and name in letter.subject
    assert "10 seasons with us" in letter.content and \
        "trusts you" in letter.content
    from save_load_system import GameSaveManager
    store = GameSaveManager(game)
    back = store._restore_staff(store._serialize_staff(staff))
    assert back.played_for == staff.played_for
    assert back.gm_tie == staff.gm_tie and back.legend == staff.legend
