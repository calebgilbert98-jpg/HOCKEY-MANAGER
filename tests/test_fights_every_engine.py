"""Fights and payback are one set of rules in every engine (PD-62, PD-53).

Full sim, quick sim and Watch must all have real fights: somebody starts
it, somebody answers, the physicality composite decides it, it costs
something, and a hit that looked meant is answered in the next meeting.
If a test here fails, reconnect the engine.

Run: python -m pytest tests/test_fights_every_engine.py -q
"""
import contextlib
import copy
import io
import os
import random
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import physicality as ph  # noqa: E402
import reputation_system as rs  # noqa: E402
from fight_night import FightNight  # noqa: E402

ENGINES = ("full", "quick", "watch")


@pytest.fixture(scope="module")
def gm():
    random.seed(11)
    with contextlib.redirect_stdout(io.StringIO()):
        from game_manager import GameManager
        game = GameManager()
        game._headless_sim = True
        game.apply_startup_settings({
            "database_size": "Small", "fantasy_draft": False,
            "user_league": "NHL", "gm_name": "A"})
        game.set_user_team("Detroit Red Wings")
        game.setup_new_game()
    return game


@pytest.fixture
def clubs(gm):
    """Two clubs of our own, fit and with no history."""
    nhl = [t for t in gm.league.teams
           if t.league_name == "National Hockey League"][:2]
    home, away = copy.deepcopy(nhl)
    for man in home.roster + away.roster:
        man.is_injured = False
        man.games_remaining_injured = 0
        man.suspension_games_remaining = 0
    return home, away


def play(gm, engine, home, away, rivalries, seed, **kw):
    """One game; returns the sim that holds its fights."""
    random.seed(seed)
    with contextlib.redirect_stdout(io.StringIO()):
        if engine == "full":
            from simulation import GameSim
            sim = GameSim(home, away, rivalries=rivalries, **kw)
            sim.simulate_game()
            return sim
        if engine == "watch":
            from spatial_hockey_engine import SpatialHockeySim
            sim = SpatialHockeySim(home, away, seed=seed,
                                   rivalries=rivalries, **kw)
            sim.run()
            return sim.fight_night
        kept = gm.league.rivalries
        nights = []
        import bulk_event_model as bem
        real = bem.simulate_bulk_game

        def spy(*args, **kwargs):
            result = real(*args, **kwargs)
            nights.append(result["night"])
            return result

        gm.league.rivalries, bem.simulate_bulk_game = rivalries, spy
        try:
            gm._simulate_game_lightweight(home, away, **kw)
        finally:
            gm.league.rivalries, bem.simulate_bulk_game = kept, real
        return nights[0]


def fights_of(sim):
    return sim._fight_log


def skaters(team):
    return [p for p in team.roster
            if "GOALIE" not in p.primary_position.name]


@pytest.mark.parametrize("engine", ENGINES)
def test_every_engine_fights_and_books_it(gm, clubs, engine, monkeypatch):
    home, away = clubs
    monkeypatch.setattr(rs, "fight_probability", lambda *a, **k: 3.0)
    battles = []
    import composite_events as ce
    real = ce.apply_scenario

    def spy(prob, offense, defense, scenario, **kw):
        if scenario == "drop_the_gloves":
            battles.append(scenario)
        return real(prob, offense, defense, scenario, **kw)

    monkeypatch.setattr(ce, "apply_scenario", spy)
    for seed in range(5, 25):
        rivalries = []
        battles.clear()
        sim = play(gm, engine, home, away, rivalries, seed)
        bouts = fights_of(sim)
        if bouts:
            break
    assert bouts, "nobody fought"
    assert len(battles) == len(bouts), "a fight skipped the composites"
    men = {p.full_name: p for p in home.roster + away.roster}
    for bout in bouts:
        for who in (bout["a"], bout["b"]):
            assert men[who].stats.fights >= 1
            assert men[who].stats.penalties_in_minutes >= 5
        assert bout["a_team"] != bout["b_team"]
    feud = [r for r in rivalries if r["kind"] == "team_team"]
    assert feud and any(i["kind"] == "fight" for i in feud[0]["incidents"])
    # The winner's bench got its lift.
    if any(b["winner"] != "nobody" for b in bouts):
        assert sim._fight_spark


def test_the_tougher_man_usually_wins(clubs):
    home, away = clubs
    a, b = copy.copy(skaters(home)[0]), copy.copy(skaters(away)[0])
    for man, level in ((a, 92), (b, 55)):
        for attr in ("strength", "balance", "checking", "bodycheck",
                     "aggressiveness", "determination"):
            setattr(man, attr, level)
    night = FightNight(home, away, [], rng=random.Random(3))

    def share(tired=100.0):
        night.player_fatigue[a.id] = tired
        won = [ph.fight_outcome(a, b, night, home, away)[0]
               for _ in range(4000)]
        return sum(w is a for w in won) / sum(w is not None for w in won)

    fresh = share()
    assert 0.60 < fresh < 0.90          # usually, never always
    assert share(tired=0.0) < fresh     # legs matter, less than toughness


def test_temper_and_history_decide_who_plays_dirty(clubs):
    home, away = clubs
    hitter, victim = copy.copy(skaters(home)[0]), skaters(away)[0]
    night = FightNight(home, away, [], rng=random.Random(1))

    def chance(instigation, rivalries=()):
        night.rivalries = list(rivalries)
        night.__dict__.pop("_composite_feuds", None)
        night.__dict__.pop("_composite_standing", None)
        keep, ph._instigation = ph._instigation, lambda _p: instigation
        try:
            return ph.dirty_hit_chance(hitter, victim, night)
        finally:
            ph._instigation = keep

    feud = [{"a": ("player", hitter.id), "b": ("player", victim.id),
             "kind": "player_player", "intensity": 90}]
    assert chance(0.6) > 2 * chance(0.2)
    assert chance(0.2, feud) > 1.8 * chance(0.2)
    assert chance(0.95, feud) <= 0.25


def owe(rivalries, off, vic, hitter, victim):
    """``hitter`` hurt ``victim`` and nobody answered that night."""
    night = FightNight(off, vic, rivalries, rng=random.Random(1))
    assert ph.maybe_open_receipt(night, hitter, victim, "boarding", 2)
    night.settle()


@pytest.mark.parametrize("engine", ENGINES)
def test_payback_waits_for_the_next_meeting_and_the_right_man(
        gm, clubs, engine, monkeypatch):
    home, away = clubs
    # Nobody fights tonight except over the old hit, and the bench is sure.
    monkeypatch.setattr(rs, "fight_probability", lambda *a, **k: 0.0)
    monkeypatch.setattr(ph, "receipt_gate", lambda *a: (True, "coach"))
    monkeypatch.setattr(ph, "perceive_intent", lambda *a, **k: 0.9
                        if a[0].home_score < 0 else 0.0)
    hitter = max(skaters(away)[:9], key=lambda p: p.overall_rating())
    answered = 0
    for seed in range(3):
        rivalries = []
        monkeypatch.setattr(ph, "RECEIPT_INTENT_FLOOR", -1.0)
        owe(rivalries, away, home, hitter, skaters(home)[3])
        monkeypatch.setattr(ph, "RECEIPT_INTENT_FLOOR", 0.45)
        feud, = [r for r in rivalries if r["kind"] == "team_team"]
        assert len(feud["paybacks"]) == 1
        for man in home.roster + away.roster:
            man.is_injured, man.suspension_games_remaining = False, 0
        sim = play(gm, engine, home, away, rivalries, seed)
        for bout in fights_of(sim):
            assert bout["b"] == hitter.full_name
            answered += 1
        assert not feud["paybacks"], "the rematch closes it either way"
    assert answered


def test_hurting_him_in_payback_makes_it_club_against_club(
        clubs, monkeypatch):
    home, away = clubs
    monkeypatch.setattr(ph, "_roll_fight_injury_spec", lambda *a: {
        "games": 3, "type": "Broken hand", "region": "HAND",
        "concussion": False})
    avenger, hitter = skaters(home)[0], skaters(away)[0]
    for debt, intensity in ((None, 15), (
            {"avenger": avenger, "target": hitter}, 50)):
        rivalries = []
        night = FightNight(home, away, rivalries, rng=random.Random(2))
        night._payback_live = debt
        night._book_fight_pair(avenger, home, hitter, away)
        night._payback_live = None
        night.settle()
        feud, = [r for r in rivalries if r["kind"] == "team_team"]
        assert feud["intensity"] == intensity


def test_a_serious_injury_is_personal_in_quick_sim(clubs):
    home, away = clubs
    hitter, victim = skaters(home)[0], skaters(away)[0]
    for games, personal in ((3, 0), (12, 1)):
        rivalries = []
        night = FightNight(home, away, rivalries, rng=random.Random(2))
        night.hurt[victim.id] = (hitter, True)
        night.remember(victim, games, "Concussion")
        kinds = [r["kind"] for r in rivalries]
        assert kinds.count("team_team") == 1
        assert kinds.count("player_player") == personal


@pytest.mark.parametrize("engine", ("quick", "watch"))
def test_exhibitions_leave_no_grudges(gm, clubs, engine, monkeypatch):
    home, away = clubs
    monkeypatch.setattr(rs, "fight_probability", lambda *a, **k: 3.0)
    rivalries = []
    play(gm, engine, home, away, rivalries, seed=5, preseason=True)
    assert rivalries == []
    assert not any(getattr(p.stats, "fights", 0)
                   for p in home.roster + away.roster)


def test_watching_it_again_is_the_same_night(gm, clubs, monkeypatch):
    monkeypatch.setattr(rs, "fight_probability", lambda *a, **k: 3.0)
    runs = []
    for _ in range(2):
        home, away = copy.deepcopy(clubs)
        runs.append([(b["a"], b["b"], b["winner"], b["elapsed"])
                     for b in fights_of(
                         play(gm, "watch", home, away, [], seed=9))])
    assert runs[0] and runs[0] == runs[1]


def test_quick_fights_reach_the_news_once(gm, clubs, monkeypatch):
    """The pairs in the headline are the men who fought, not a new roll."""
    import narrative_incidents as ni
    home, away = clubs
    monkeypatch.setattr(rs, "fight_probability", lambda *a, **k: 3.0)
    night = play(gm, "quick", home, away, [], seed=5)
    res = ni.process_postgame(None, home, away, 3, 2, rivalries=[],
                              roll_incidents=False, fights=night.pairs())
    assert res["fights"] == len(night.fights)
    detail, = [d for d in res["incident_details"] if d["kind"] == "fight"]
    assert detail["pairs"] == night.pairs()
