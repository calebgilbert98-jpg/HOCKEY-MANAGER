# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Hockey families, and chemistry man to man (Chris, 2027-01-02)."""
import random
import statistics
from types import SimpleNamespace as NS

import pytest

import hockey_families as hf
import pair_chemistry as pc
import player_decision as pd
from game_manager import GameManager


@pytest.fixture(scope="module")
def game():
    random.seed(11)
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


def test_a_new_world_has_real_families(game):
    men = {p.id: p for p in hf._pools(game.league)}
    family = [p for p in men.values() if getattr(p, "family_ids", None)]
    assert 30 <= len(family) <= 220
    assert sum(p.nationality in ("USA", "Canada") for p in family) >= 12
    for p in family:
        assert len(p.family_ids) <= 2
        for who in p.family_ids:
            if who not in men:      # a coach's or a GM's boy
                assert p.kin[str(who)]["is"] == "father"
                continue
            other = men[who]
            assert other.last_name == p.last_name
            if p.kin[str(who)]["is"] in ("father", "son"):
                continue
            assert other.birthplace == p.birthplace
            assert abs(other.age - p.age) <= hf.MOST_YEARS
            assert p.id in other.family_ids
            assert p.relationships[who] >= 80
            assert "brother" in p.kin[str(who)]["is"]
    assert len({p.full_name for p in men.values()}) == len(men)


def test_brothers_are_alike_more_than_strangers_are(game):
    men = {p.id: p for p in hf._pools(game.league)}
    pairs = [(p, men[w]) for p in men.values()
             for w in getattr(p, "family_ids", None) or () if w in men]
    pool = list(men.values())
    rng = random.Random(1)
    others = [(a, rng.choice(pool)) for a, _ in pairs for _ in range(5)]

    def apart(group):
        return statistics.mean(
            abs(getattr(a, n) - getattr(b, n)) for a, b in group
            for n in ("determination", "leadership", "flair", "discipline"))
    assert apart(pairs) < .85 * apart(others)

    def same(group):
        return statistics.mean(a.ambition == b.ambition for a, b in group)
    assert same(pairs) > same(others) + .15


def test_he_wants_to_play_with_his_brother(clubs):
    here, there = clubs[0], clubs[1]
    a, b = (next(p for p in t.roster if p.age >= 27
                 and not getattr(p, "family_ids", None))
            for t in (here, there))
    worth = pd._market_value(a)
    before = pd.contract_appeal(a, there, worth, 4)[0]
    from trade_engine import _place_factor
    block = _place_factor(a, there)[0]
    hf._tie(a, b, "brother", "brother")
    after, why = pd.contract_appeal(a, there, worth, 4)
    assert after > before + .06 and any("brother" in w for w in why)
    assert _place_factor(a, there)[0] < block
    assert hf.family_lines(a) == [f"Brother: {b.full_name}"]


def test_little_brothers_and_sons_come_up_in_the_draft(game):
    league = game.league
    league.retired_players = [{
        "player_id": "dad", "name": "Keith Testa", "nationality": "USA",
        "birthplace": "St. Louis, MO", "games": 1200, "age": 36,
        "retired_year": league.season_year - 20,
        "team_name": "St. Louis Blues"}]
    for p in league.draft_prospects:
        p.family_ids, p.kin = [], {}
    for team in league.teams:       # no coaches' boys in this one
        for man in team.staff:
            man.age = 35
    sons = brothers = 0
    for seed in range(12):
        told = hf.into_the_class(league, random.Random(seed))
        for kid, words in told:
            sons += "son of Keith Testa" in words
            brothers += "younger brother" in words
            if "son of" in words:
                assert kid.last_name == "Testa"
                assert hf.kin_at(kid, NS(team_name="St. Louis Blues"))[0]
            kid.family_ids, kid.kin = [], {}
    assert sons >= 3 and 24 <= brothers <= 110


def test_sons_of_coaches_and_managers_too_and_few_twins(game):
    league = game.league
    league.retired_players = []
    for team in league.teams:
        for man in team.staff:
            man.age = 50
    kinds, twins, classes = set(), 0, 60
    for seed in range(classes):
        for kid, words in hf.into_the_class(league, random.Random(seed)):
            twins += "twin" in words
            if "son of" in words:
                kinds.add(words.rsplit(", ", 1)[-1])
        for p in league.draft_prospects:
            p.family_ids, p.kin = [], {}
    assert "a head coach" in kinds and "a general manager" in kinds
    assert 3 <= twins <= 40


def test_hurting_a_mans_brother_makes_an_enemy():
    from physicality import remember_injury

    def man(name, club):
        return NS(id=name, full_name=name, first_name=name, last_name="X",
                  primary_position="C", team_name=club, relationships={},
                  overall_rating=lambda: 75)
    a, b, goon = man("a", "H"), man("b", "H"), man("goon", "A")
    hf._tie(a, b, "brother", "brother")
    home = NS(team_name="H", roster=[a, b])
    away = NS(team_name="A", roster=[goon])
    sim = NS(home_team=home, away_team=away, rivalries=[],
             _get_player_team=lambda p: home if p in home.roster else away)
    remember_injury(sim, goon, b, 10, "a hit")
    feuds = [r for r in sim.rivalries if r["kind"] == "player_player"]
    assert {"a", "goon"} in [{r["a_name"], r["b_name"]} for r in feuds]


# --- man to man -------------------------------------------------------------

def test_home_ice_in_watched_games(clubs):
    from spatial_hockey_engine import SpatialHockeySim
    ice = SpatialHockeySim(clubs[0], clubs[1], seed=1,
                           record_stats=False)._home_ice
    assert 1.03 < ice["home"] < 1.08 and .92 < ice["away"] < .98


def trio(bond=0, games=0, family=False):
    men = [NS(id=str(i), first_name=f"F{i}", last_name=f"L{i}",
              nationality="USA", relationships={}, family_ids=[])
           for i in range(3)]
    for a in men:
        a.linemates = {b.id: games for b in men if b is not a}
        for b in men:
            if b is not a:
                a.relationships[b.id] = bond
                if family:
                    a.family_ids.append(b.id)
    return men


@pytest.fixture()
def plain(monkeypatch):
    """Pairs with nothing special between them either way."""
    monkeypatch.setattr(pc, "click", lambda a, b: 0.0)


def test_two_men_who_clash_can_be_magic(monkeypatch):
    """Chris, 2027-01-02: an unspoken connection."""
    def mult(magic, bond, games=60):
        monkeypatch.setattr(pc, "click", lambda a, b: magic)
        return pc.unit_mult(trio(bond, games))
    assert mult(.8, -80) > mult(0, 70) + .01 > mult(-.8, 90) + .02
    assert mult(.8, -80, 0) < mult(.8, -80)     # you have to play them
    monkeypatch.setattr(pc, "click", lambda a, b: .8)
    assert "can't stand each other" in pc.words(trio(-80, 60))


def test_the_connection_is_its_own_thing(clubs):
    men = [p for t in clubs[:8] for p in t.roster]
    rng = random.Random(5)
    pairs = [rng.sample(men, 2) for _ in range(900)]
    clicks = [pc.click(a, b) for a, b in pairs]
    assert .3 < statistics.pstdev(clicks) < .55
    assert abs(statistics.mean(clicks)) < .2
    drama = [abs(a.base_controversy - b.base_controversy) for a, b in pairs]
    assert abs(statistics.correlation(clicks, drama)) < .12
    a, b = pairs[0]
    assert pc.click(a, b) == pc.click(b, a)


def test_who_they_play_with_matters(plain):
    enemies, strangers, mates, brothers = (pc.unit_mult(trio(*x)) for x in (
        (-80, 0), (0, 0), (50, 60), (90, 60, True)))
    assert enemies < strangers < 1 < mates < brothers
    assert brothers - enemies > .05
    assert 1 - pc.MOST <= enemies and brothers <= 1 + pc.MOST
    assert pc.unit_mult(trio(90, 0, True)) > pc.unit_mult(trio(0, 0)) + .03
    assert "don't get on" in pc.words(trio(-80))


def test_the_league_stays_level(clubs):
    units = [u for t in clubs for u in pc._rows(t)]
    assert len(units) > 150
    mults = [pc.unit_mult(u) for u in units]
    assert .985 < statistics.mean(mults) < 1.015


def test_time_together_counts_and_lasts(clubs):
    team = clubs[4]
    a, b, *_rest = next(pc._rows(team))
    for p in (a, b):
        p.linemates = {}
    for _ in range(40):
        pc.remember(team)
    assert 35 <= pc.games_together(a, b) <= 41
    for p in (a, b):
        for _ in range(30):
            pc.add(p, [], 0)
    assert 15 < pc.games_together(a, b) < 30


def test_a_national_team_together(clubs):
    from reputation_system import apply_international_tournament
    men = [clubs[i].roster[0] for i in (6, 7, 8)]
    was = pc.spark(men[0], men[1])
    apply_international_tournament([], men, "Sweden", "gold")
    assert pc.games_together(men[0], men[1]) >= 8
    assert pc.spark(men[0], men[1]) != was


def test_every_engine_reads_it_on_the_ice(clubs, plain):
    import composite_events as ce
    a, b = clubs[9], clubs[10]
    units = [next(pc._rows(t)) for t in (a, b)]

    def factor(bond):
        for p in units[0]:
            for q in units[0]:
                if p is not q:
                    p.relationships[q.id] = bond
        ctx = ce.EventContext(a, b)
        return ce.unit_factor(ctx, units[0], units[1], a, b)
    assert factor(95) > factor(-95) * 1.03
    for name in ("simulation", "bulk_event_model", "spatial_hockey_engine"):
        text = open(f"{name}.py", encoding="utf-8").read()
        assert "_ce.shot_factor(" in text, name     # asks unit_factor


def test_it_survives_a_save(clubs):
    import json
    pc.remember(clubs[5])
    p = next(q for q in clubs[5].roster if getattr(q, "linemates", None))
    assert json.loads(json.dumps(p.linemates)) == p.linemates


def test_two_big_egos_fall_out_after_a_few_cups(clubs):
    """Chris, 2027-01-02: Shaq and Kobe."""
    def star(name, big=True, seasons=0, cups=0, wants="ice_time",
             works=50):
        high, low = (95, 30) if big else (62, 88)
        return NS(id=name, full_name=name, first_name=name, last_name=name,
                  overall_rating=lambda: 91, confidence=high,
                  selfishness=high - 10 if big else 30, flair=90 if big else 55,
                  base_controversy=70 if big else 8, teamwork=low,
                  stanley_cups=cups, nationality="USA", team_name="LAK",
                  ambition=wants, work_ethic=works, determination=works,
                  discipline=works, leadership=works,
                  relationships={}, season_history=[
                      {"season": 2026 + n, "team": "LAK"}
                      for n in range(seasons)])

    def drift(**kw):
        return pc.two_egos(star("shaq", **kw),
                           star("kobe", **{"works": 90, **kw}))
    assert drift() == 0 < drift(seasons=3) < drift(seasons=3, cups=3)
    assert drift(seasons=4, cups=3) > 80
    assert drift(big=False, seasons=8, cups=3) < 5
    # The same kind of man, or one who is happy as the 1B: no trouble.
    assert drift(seasons=4, cups=3, works=90) < 20
    assert pc.two_egos(star("a", seasons=4, cups=3),
                       star("b", seasons=4, cups=3, works=90,
                            wants="cup")) < .7 * drift(seasons=4, cups=3)
    assert drift(seasons=4, cups=3, wants="cup") < 35
    assert pc.two_egos(star("shaq", seasons=5, cups=3),
                       star("pro", big=False, seasons=5, cups=3)) < 30
    men = [p for t in clubs for p in t.roster]
    egos = sum(pc.ego(p) > .5 for p in men)
    assert 3 <= egos <= 60
