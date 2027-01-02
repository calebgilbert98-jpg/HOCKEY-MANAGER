# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Stars who plan to play together (Chris, 2027-01-02)."""
import random
from types import SimpleNamespace as NS

import pytest

import pair_chemistry as pc
import player_decision as pd
import star_pacts as sp
from game_manager import GameManager


@pytest.fixture(scope="module")
def game():
    random.seed(12)
    gm = GameManager()
    gm._headless_sim = True
    gm.apply_startup_settings({
        "database_size": "Small", "fantasy_draft": False,
        "user_league": "NHL", "gm_name": "A"})
    gm.set_user_team("Detroit Red Wings")
    gm.setup_new_game()
    return gm


@pytest.fixture(scope="module")
def clubs(game):
    return [t for t in game.league.teams
            if t.league_name == "National Hockey League"]


@pytest.fixture()
def three(clubs):
    """Three stars of three clubs, contracts up, friends."""
    men = [max(t.roster, key=lambda p: p.overall_rating())
           for t in clubs[:3]]
    was = [dict(vars(p)) for p in men]
    for p in men:
        p.age, p.contract.years_remaining, p.ambition = 29, 1, "cup"
        p.pact = None
        for name in p._ovr_attributes():
            setattr(p, name, 90)
    for a, b in ((0, 1), (0, 2), (1, 2)):
        sp.befriend(men[a], men[b])
    yield men
    for p, old in zip(men, was):
        vars(p).clear()
        vars(p).update(old)


def talks(game, seeds=40):
    out = []
    for seed in range(seeds):
        game.league._pacts_year = None      # the same winter, afresh
        for t in game.league.teams:
            for p in t.roster:
                p.pact = None
        out += sp.plot(game.league, random.Random(seed))
    return out


def test_friends_with_contracts_up_talk(game, three):
    told = [(g, w) for g, w in talks(game)
            if sum(p in g for p in three) >= 2]
    assert len(told) >= 10
    assert any(all(p in g for p in three) for g, _ in told)
    assert "friends since junior" in told[0][1]
    assert sp.plot(game.league) == []       # once a season


def test_not_two_who_each_need_it_to_be_his(game, three):
    for p in three:
        p.ambition, p.confidence, p.selfishness = "ice_time", 97, 90
        p.flair, p.base_controversy, p.teamwork = 92, 75, 30
    assert not sp.can_share(three[0], three[1])
    three[1].ambition = "cup"               # he only wants to win
    assert sp.can_share(three[0], three[1])


def test_get_one_and_the_others_follow(game, clubs, three):
    a, b, c = three
    for p in three:
        p.pact = {"mates": [q.id for q in three if q is not p],
                  "names": [q.full_name for q in three if q is not p],
                  "year": game.league.season_year}
    home, away = clubs[1], clubs[9]         # b's club
    worth = pd._market_value(a)
    there, why = pd.contract_appeal(a, home, worth, 6, league=game.league)
    plan, a.pact = a.pact, None
    without = pd.contract_appeal(a, home, worth, 6, league=game.league)[0]
    from where_to_live import ask_mult
    full = ask_mult(a, home)
    a.pact = plan
    assert there > without + .08 and "planned this" in " ".join(why)
    assert ask_mult(a, home) == pytest.approx(.9 * full)
    assert sp.pull(a, away, game.league)[0] < 1
    later = NS(season_year=game.league.season_year + 2)
    assert sp.pull(a, home, later) == (0.0, "")


def test_they_chose_each_other_so_it_sours_less(three):
    a, b, _c = three
    for p, works in ((a, 40), (b, 90)):
        p.ambition, p.confidence, p.selfishness = "ice_time", 97, 90
        p.flair, p.base_controversy, p.teamwork = 92, 75, 30
        p.work_ethic = p.determination = p.discipline = works
        p.stanley_cups = 2
        p.season_history = [{"season": n, "team": "MIA"} for n in range(5)]
    before = pc.two_egos(a, b)
    a.pact = {"mates": [b.id], "names": [b.full_name], "year": 2026}
    assert before > 2 * pc.two_egos(a, b)


def test_it_is_rare_in_an_ordinary_year(game):
    for t in game.league.teams:
        for p in t.roster:
            p.pact = None
    friends = sum(bool(getattr(p, "old_friends", None))
                  for t in game.league.teams for p in t.roster)
    assert 20 <= friends <= 250
    assert len(talks(game, 40)) / 40 < 2.5


# --- the rumour mill --------------------------------------------------------

def months(game, n=60):
    import rumour_mill as rm
    out = []
    for seed in range(n):
        for t in game.league.teams:
            for p in t.roster:
                p.last_rumour = None
        out += rm.monthly(game.league, random.Random(seed))
    return out


def test_some_are_true_some_are_not_and_nobody_says_which(game, three):
    for p in three:
        p.transfer_requested = True
    told = months(game)
    true = sum(t["true"] for t in told)
    assert .25 < true / len(told) < .8
    assert {t["says"] for t in told} == {
        "admits", "denies", "laughs", "silent", "angry"}
    for t in told:
        assert t["text"].startswith("Rumour, from ")
        assert "true" not in t["text"].lower()
        # What he says is so. Only saying nothing leaves it open.
        assert not (t["says"] == "admits" and not t["true"])
        assert not (t["says"] in ("denies", "laughs") and t["true"])
    for says in ("silent", "angry"):
        assert {t["true"] for t in told if t["says"] == says} == {
            True, False}


def test_big_markets_get_more_stories(game):
    from media_engine import market_of
    clubs = [market_of(t["team"].team_name)["intensity"]
             for t in months(game, 60) if not t["true"]]
    every = [market_of(t.team_name)["intensity"] for t in game.league.teams
             if t.league_name == "National Hockey League"]
    assert sum(clubs) / len(clubs) > sum(every) / len(every) + 3


def test_the_answer_is_his_own():
    import rumour_mill as rm
    calm = NS(composure=92, adaptability=90, discipline=92, confidence=60,
              flair=50, focus=90, aggressiveness=30, base_controversy=5)
    hot = NS(composure=25, adaptability=40, discipline=30, confidence=92,
             flair=90, focus=50, aggressiveness=90, base_controversy=80)

    def share(man, what, true=True):
        rng = random.Random(3)
        return sum(rm.answer(man, true, rng) == what
                   for _ in range(400)) / 400
    assert share(calm, "denies", False) > 1.5 * share(hot, "denies", False)
    assert share(hot, "angry") > 4 * max(.01, share(calm, "angry"))
    assert share(hot, "admits") > share(calm, "admits")
    assert share(hot, "admits", true=False) == 0


def test_it_weighs_more_where_hockey_is_everything(game):
    import rumour_mill as rm
    by = {t.team_name: t for t in game.league.teams}

    def after(club):
        team = by[club]
        p = team.roster[0]
        p.morale = 70
        rm._cost({"story": (1, "out", p, team, ""), "true": False,
                  "says": "angry"}, team)
        return p.morale
    assert after("Montreal Canadiens") < after("Anaheim Ducks") < 70


def test_the_game_tells_them_once_a_month_in_the_season(game):
    import datetime
    told = []
    was = game.current_date, game.add_news
    game.add_news = told.append
    try:
        for month in (11, 8):
            game.current_date = datetime.date(2026, month, 1)
            count = len(told)
            game._rumour_mill()
            assert (len(told) > count) == (month == 11)
    finally:
        game.current_date, game.add_news = was


def test_loading_a_save_does_not_start_it_all_again():
    """The league's own note of it isn't saved; what is on the men is."""
    import star_pacts
    from types import SimpleNamespace as NS
    man = NS(pact={"mates": [2], "names": ["B"], "year": 2030}, id=1)
    club = NS(team_name="A", league_name="National Hockey League",
              roster=[man])
    assert star_pacts.plot(NS(season_year=2030, teams=[club])) == []
