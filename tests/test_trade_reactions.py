"""Fans, room, board and the other GM judge a trade on who moved, what
the club is doing and the GM's record (Chris's rulings, PD-52)."""
import contextlib
import copy
import io
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import reputation_system as rs
import trade_reaction as tr

TODAY = "2026-11-20"


@pytest.fixture(autouse=True)
def _put_back(world):
    """One league for the file, as it was before each test."""
    league = world.league
    keep = {t: {k: dict(v) if isinstance(v, dict) else
                list(v) if isinstance(v, list) else v
                for k, v in vars(t).items()} for t in league.teams}
    people = {p: dict(vars(p)) for t in league.teams for p in t.roster}
    own = {k: dict(v) if isinstance(v, dict) else
           list(v) if isinstance(v, list) else v
           for k, v in vars(league).items()}
    yield
    for thing, was in [*keep.items(), *people.items(), (league, own)]:
        vars(thing).clear()
        vars(thing).update(was)


@pytest.fixture(scope="module")
def world():
    random.seed(5)
    with contextlib.redirect_stdout(io.StringIO()):
        from game_manager import GameManager
        gm = GameManager()
        gm._headless_sim = True
        gm.apply_startup_settings({
            "database_size": "Small", "fantasy_draft": False,
            "fog_of_war": True, "user_league": "NHL", "gm_name": "A",
            "playoff_format": "divisional"})
        gm.set_user_team("Detroit Red Wings")
        gm.setup_new_game()
    return gm


@pytest.fixture
def club(world, monkeypatch):
    """(league, team, goal setter, love setter) with quiet defaults."""
    league = world.league
    team = [t for t in rs._league_teams(league)
            if t.league_name == "National Hockey League"][3]
    love = {}
    monkeypatch.setattr(rs, "fan_favourite_score",
                        lambda p, t=None, rivalries=None:
                        {"score": love.get(p.id, 40)})
    monkeypatch.setattr(rs, "is_star_player", lambda p: False)
    goal = ["playoffs"]
    monkeypatch.setattr(tr, "_club_goal", lambda t, b: goal[0])
    return league, team, goal, love


def _man(team, **over):
    p = copy.copy(team.roster[5])
    p.id = "x%s" % random.random()
    p.captaincy, p.happiness, p.loyalty, p.age = None, 70, 60, 27
    p.transfer_requested, p.leadership, p.controversy = False, 40, 20
    p.contract = copy.copy(p.contract)
    p.contract.years_remaining = 3
    for k, v in over.items():
        setattr(p, k, v)
    return p


def _read(club, gave, got, received=1000, given=1000):
    league, team, _g, _l = club
    return tr.read_trade(team, gave, got, received, given, league, TODAY)


def test_a_bad_ratio_between_depth_players_upsets_nobody(club):
    _lg, team, _g, _l = club
    a, b = _man(team), _man(team)
    small = _read(club, [a], [b], received=200, given=400)
    big = _read(club, [a], [b], received=1000, given=2000)
    assert not tr.is_upset(small)
    assert big["fans"] < small["fans"] < 0


def test_losing_a_loved_player_hurts_even_at_fair_value(club):
    _lg, team, _g, love = club
    idol, nobody, back = _man(team), _man(team), _man(team)
    love[idol.id] = 90
    assert _read(club, [idol], [back])["fans"] <= -6
    assert _read(club, [nobody], [back])["fans"] == 0


def test_fans_forgive_when_he_asked_to_leave(club):
    _lg, team, _g, love = club
    a, b, back = _man(team), _man(team, transfer_requested=True), _man(team)
    love[a.id] = love[b.id] = 90
    stays, left = _read(club, [a], [back]), _read(club, [b], [back])
    assert stays["fans"] < left["fans"] < 0
    assert any("wanted out" in r for r in left["fan_reasons"])


def test_same_sale_reads_differently_by_club_goal(club):
    _lg, team, goal, _l = club
    vet, kid = _man(team, age=33), _man(team, age=20)
    seen = {}
    for goal[0] in ("rebuild", "contend"):
        seen[goal[0]] = _read(club, [vet], [kid])["board"]
    assert seen["rebuild"] > 0 >= seen["contend"]


def test_losing_a_star_costs_a_contender_more(club, monkeypatch):
    _lg, team, goal, _l = club
    star, back = _man(team), _man(team)
    monkeypatch.setattr(rs, "is_star_player", lambda p: p is star)
    seen = {}
    for goal[0] in ("playoffs", "contend"):
        seen[goal[0]] = _read(club, [star], [back])["board"]
    assert seen["contend"] < seen["playoffs"] < 0


def test_good_record_earns_patience_and_bad_one_uses_it_up(
        club, monkeypatch):
    _lg, team, _g, love = club
    idol, back = _man(team), _man(team)
    love[idol.id] = 90
    seen = {}
    for stature in (90, 50, 10):
        monkeypatch.setattr(rs, "gm_stature", lambda t, s=stature: s)
        seen[stature] = _read(club, [idol], [back])["fans"]
    assert seen[90] > seen[50] > seen[10]
    monkeypatch.setattr(rs, "gm_stature", lambda t: 50)
    monkeypatch.setattr(tr, "recent_trade_record", lambda *a: -30.0)
    assert _read(club, [idol], [back])["fans"] < seen[50]


def test_trading_the_captain_upsets_the_room(club):
    _lg, team, _g, _l = club
    cap, back = _man(team, captaincy="C"), _man(team)
    assert tr.is_upset(_read(club, [cap], [back]))


def test_stripping_the_team_for_value_does_not_delight_the_fans(club):
    """Eight good-value sales in a row used to send the fans to 100."""
    _lg, team, goal, _l = club
    good, scrub = _man(team), _man(team)
    good.overall_rating = lambda: 82
    scrub.overall_rating = lambda: 66
    seen = {}
    for goal[0] in ("playoffs", "contend"):
        seen[goal[0]] = _read(club, [good], [scrub], 3000, 1500)
        assert seen[goal[0]]["fans"] < 0 and seen[goal[0]]["board"] < 0
    good.age, scrub.age = 32, 20
    goal[0] = "rebuild"
    rebuild = _read(club, [good], [scrub], 3000, 1500)
    assert rebuild["fans"] > seen["playoffs"]["fans"]
    assert rebuild["board"] > 0


def _respect(league, a, b):
    return rs.gm_gm_respect(league, a, b)


def test_fleece_costs_respect_only_if_the_other_club_is_upset(world):
    league = world.league
    nhl = [t for t in rs._league_teams(league)
           if t.league_name == "National Hockey League"]
    a, b, c = nhl[10], nhl[11], nhl[12]
    r_b, r_c = _respect(league, a, b), _respect(league, a, c)
    rs.record_trade_outcome(league, a, b, 1.6, upset_b=False)
    assert _respect(league, a, b) == r_b
    assert rs.gm_gm_heat(league, a, b) == 0
    rs.record_trade_outcome(league, a, c, 1.6, upset_b=True)
    assert _respect(league, a, c) < r_c
    assert rs.gm_gm_heat(league, a, c) == 40


def _trade(world, i, j):
    """A real trade through the engine between two AI clubs."""
    import trade_engine as te
    nhl = [t for t in rs._league_teams(world.league)
           if t.league_name == "National Hockey League"]
    a, b = nhl[i], nhl[j]
    def wings(team):
        return sorted((p for p in team.roster
                       if p.primary_position.name.endswith("WING")),
                      key=lambda p: -p.overall_rating())
    pa, pb = wings(a)[0], wings(b)[-1]
    for p in (pa, pb):
        p.contract.no_trade_clause = p.contract.no_movement_clause = False
        p.contract.clause_kind = "none"
        for k in ("ntc", "nmc", "clause_type"):
            if hasattr(p.contract, k):
                setattr(p.contract, k, None)
    done = te.execute_trade(a, b, [pa], [pb], TODAY, league=world.league)
    assert not done.summary.startswith("BLOCKED"), done.summary
    entry = [e for e in world.league.decision_journal
             if e["kind"] == "trade"][-1]
    return a, b, pa, pb, entry


def test_ai_clubs_react_and_the_first_season_settles_it(world):
    a, b, pa, pb, entry = _trade(world, 20, 21)
    seen = entry["context"]["reactions"]
    assert set(seen) == {a.team_name, b.team_name}
    assert seen[a.team_name]["ratio"] < 0.75
    assert seen[a.team_name]["board"] < seen[b.team_name]["board"]
    # Too soon: nothing to say yet.
    assert tr.review_trades(world.league, "2026-12-20") == 0
    # The scrub a got back outscores the star he gave up.
    pb.stats.goals = getattr(pb.stats, "goals", 0) + 40
    pb.stats.games_played = getattr(pb.stats, "games_played", 0) + 80
    fans, conf = a.fan_sentiment, a.board_confidence
    before = _respect(world.league, a, b)
    assert tr.review_trades(world.league, "2027-06-25") == 1
    assert a.fan_sentiment > fans or fans >= 100
    assert a.board_confidence > conf or conf >= 100
    assert _respect(world.league, a, b) > before
    assert tr.review_trades(world.league, "2027-06-25") == 0


def test_reactions_survive_a_json_save(world):
    import json
    _a, _b, _pa, _pb, entry = _trade(world, 24, 25)
    assert json.loads(json.dumps(entry)) == entry
