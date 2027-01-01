"""HARD RULE guard: composites are the core of every game engine.

Chris and Caleb, 2026-12-31 (CLAUDE.md on the coordination branch):
never remove or bypass composites, and never add an engine without
them. If a test here fails, reconnect the engine. Do not edit the test
to make it pass without a yes from Caleb or Chris, by name, in the PR.

Run: python -m pytest tests/test_composites_drive_every_engine.py -q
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

import attribute_composites as ac  # noqa: E402
import composite_events as ce  # noqa: E402
import scenario_composites as sc  # noqa: E402

ENGINES = ("full", "quick", "watch")

#: Real attributes with a job outside the composites: usage and shot
#: selection, injuries, dressing room, development, per-game form.
ELSEWHERE = {
    "hitting_tendency", "consistency", "leadership", "endurance",
    "durability", "injury_proneness",
}
#: On-ice attributes that must reach the engines through a composite.
ON_ICE = {
    "vision", "passing", "passing_accuracy", "passing_creativity",
    "creativity", "offensive_awareness", "hockey_iq", "flair",
    "stickhandling", "deking", "puck_control", "puck_handling",
    "puck_protection", "shooting_accuracy", "shooting_power",
    "screen_shots", "offensive_positioning", "off_the_puck",
    "deflections", "defensive_awareness", "defensive_positioning",
    "shot_blocking", "pokecheck", "breakout_passes", "first_pass",
    "checking", "bodycheck", "strength", "balance", "aggressiveness",
    "determination", "faceoffs", "faceoff_wins", "loose_puck",
    "work_rate", "work_ethic", "forechecking", "speed", "acceleration",
    "agility", "stamina", "discipline", "composure", "decision_making",
    "anticipation", "pressure_player", "focus", "teamwork",
    "coachability", "positioning", "reflexes", "rebound_control",
    "glove_hand", "stick_side", "breakaway_skill",
}


@pytest.fixture(scope="module")
def world():
    random.seed(11)
    with contextlib.redirect_stdout(io.StringIO()):
        from game_manager import GameManager
        gm = GameManager()
        gm._headless_sim = True
        gm.apply_startup_settings({
            "database_size": "Small", "fantasy_draft": False,
            "user_league": "NHL", "gm_name": "T",
            "playoff_format": "divisional"})
        gm.set_user_team("Detroit Red Wings")
        gm.setup_new_game()
    nhl = [t for t in gm.league.teams
           if t.league_name == "National Hockey League"]
    return gm, nhl


def play(engine, gm, home, away, seed):
    """Play one game; return {scenario: shots it decided}."""
    random.seed(seed)
    with contextlib.redirect_stdout(io.StringIO()):
        if engine == "full":
            from simulation import GameSim
            sim = GameSim(home, away)
            sim.simulate_game()
            return dict(sim.scenario_counts)
        if engine == "watch":
            from spatial_hockey_engine import SpatialHockeySim
            sim = SpatialHockeySim(home, away, seed=seed,
                                   record_stats=False)
            sim.run()
            return dict(sim.scenario_counts)
        from bulk_event_model import simulate_bulk_game
        return simulate_bulk_game(home, away, 3.0, 3.0,
                                  rng=random)["scenario_counts"]


@pytest.mark.parametrize("engine", ENGINES)
def test_engine_uses_every_composite(world, monkeypatch, engine):
    gm, nhl = world
    used = set()
    real = ac.raw_composite

    def spy(player, key):
        used.add(key)
        return real(player, key)

    monkeypatch.setattr(ac, "raw_composite", spy)
    monkeypatch.setattr(sc, "_raw", spy)
    shots = {}
    for seed in (1, 2, 3):
        for name, n in play(engine, gm, nhl[0], nhl[1], seed).items():
            shots[name] = shots.get(name, 0) + n
    missing = set(ac.COMPOSITE_KEYS) - used
    assert not missing, f"{engine} no longer uses {sorted(missing)}"
    # Shots are decided by scenarios, not one flat formula.
    assert len(shots) >= 6, shots


#: Moments a dozen games may not contain. Their trigger is checked below.
RARE = {
    "five_on_three", "shootout_duel", "settle_the_score",
    "empty_net_gamble", "ot_3v3_dash", "late_push", "protect_lead",
    "d_to_d_onetimer",
}


@pytest.mark.parametrize("engine", ENGINES)
def test_every_scenario_is_live(world, monkeypatch, engine):
    """No scenario may sit in the table unused, in any engine."""
    gm, nhl = world
    seen = set()
    real = ce.apply_scenario

    def spy(base, offense, defense, name, **kw):
        seen.add(name)
        return real(base, offense, defense, name, **kw)

    monkeypatch.setattr(ce, "apply_scenario", spy)
    # The rarest plays, made common so a dozen games must show them.
    from simulation import GameSim
    monkeypatch.setattr(GameSim, "SHORTHANDED_BREAK_SHARE", 0.8)
    monkeypatch.setattr(GameSim, "BREAKAWAY_SHARE", 0.6)
    import reputation_system
    monkeypatch.setattr(reputation_system, "NHL_FIGHTS_PER_GAME", 2.0)
    for seed in range({"full": 12, "quick": 60, "watch": 5}[engine]):
        play(engine, gm, nhl[2 + seed % 4], nhl[8 + seed % 5], seed)
    missing = set(sc.SCENARIOS) - RARE - seen
    assert not missing, f"{engine} never reaches {sorted(missing)}"


def test_rare_moments_have_a_trigger(world):
    _gm, nhl = world
    pick = ce.shot_scenario
    assert pick("shot", strength="pp2") == "five_on_three"
    assert pick("shot", empty_net=True) == "empty_net_gamble"
    assert pick("shot", three_on_three=True) == "ot_3v3_dash"
    assert pick("shot", late_trailing=True) == "late_push"
    assert pick("one_timer", from_point=True) == "d_to_d_onetimer"

    home, away = nhl[2], nhl[3]
    one = [p for p in home.roster if not sc._is_goalie(p)][0]
    two = [p for p in away.roster if not sc._is_goalie(p)][0]
    goalie = [p for p in away.roster if sc._is_goalie(p)][0]
    feud = [{"a": ("player", one.id), "b": ("player", two.id),
             "kind": "player_player", "intensity": 60}]
    ctx = ce.EventContext(home, away, feud)
    ctx.period, ctx.clock, ctx.away_score = 3, 100.0, 1
    ce.hit_factor(ctx, one, two, home, away)
    ce.shootout_factor(ctx, one, goalie, home, away)
    ce.volume_factor(ctx, [one], [two], home, away)
    assert {"settle_the_score", "shootout_duel",
            "protect_lead"} <= set(ctx.battle_counts)


@pytest.mark.parametrize("engine", ENGINES)
def test_units_and_goalie_types_count(world, monkeypatch, engine):
    """Line fit, power-play looks and penalty-kill coverage reach every
    engine; they once lived only in one the game stopped using."""
    gm, nhl = world
    used = set()
    for name in ("unit_efficiency", "pk_denial_factor",
                 "pp_zone_sustenance", "pp_look_shares"):
        real = getattr(ce, name)
        monkeypatch.setattr(ce, name, lambda *a, _r=real, _n=name, **k: (
            used.add(_n), _r(*a, **k))[1])
    real_edge = sc._goalie_edge
    monkeypatch.setattr(sc, "_goalie_edge", lambda g, name, sim: (
        used.add(sc.GOALIE_SITUATION.get(name)),
        real_edge(g, name, sim))[1])
    for seed in range({"full": 4, "quick": 12, "watch": 3}[engine]):
        play(engine, gm, nhl[1], nhl[4], seed)
    assert {"unit_efficiency", "pk_denial_factor", "pp_zone_sustenance",
            "pp_look_shares", "tip", "screened"} <= used


def test_shootout_uses_dressed_shooters(world, monkeypatch):
    """Scratches once took shootout attempts, in a random order."""
    from simulation import GameSim
    _gm, nhl = world
    sim = GameSim(nhl[5], nhl[6])
    dressed = {getattr(sim._lineup_player(t, f"{pos}{n}"), "id", None)
               for t in (nhl[5], nhl[6]) for pos in ("LW", "C", "RW", "D")
               for n in range(1, 7)}
    shooters = []
    monkeypatch.setattr(sim, "_resolve_shootout_attempt",
                        lambda p, g: shooters.append(p) or False)
    with contextlib.redirect_stdout(io.StringIO()):
        sim._handle_shootout()
    assert len(shooters) >= 6
    assert {p.id for p in shooters} <= dressed
    skaters = [p for t in (nhl[5], nhl[6]) for p in t.roster
               if p.id in dressed and not sc._is_goalie(p)]

    def level(men):
        return sum(ac.raw_composite(p, "finishing") for p in men) / len(men)

    assert level(shooters[:6]) > level(skaters)


def test_out_of_position_men_bring_less(world):
    _gm, nhl = world
    men = [p for p in nhl[0].roster if not sc._is_goalie(p)]
    natural, moved = (ce.EventContext(nhl[0], nhl[1]) for _ in range(2))
    moved.slot_factor[men[0].id] = 0.85

    def battle(ctx):
        return ce.entry_factor(ctx, men[0], men[1], nhl[0], nhl[1])

    assert battle(moved) < battle(natural)


def test_average_sides_are_even(world):
    """Composites separate teams; they do not move league scoring."""
    _gm, nhl = world
    for name, spec in sc.SCENARIOS.items():
        ratings = {"offense": [], "defense": []}
        for team in nhl:
            men = sorted((p for p in team.roster if not sc._is_goalie(p)),
                         key=lambda p: -p.overall_rating())[:18]
            goalie = max((p for p in team.roster if sc._is_goalie(p)),
                         key=lambda p: p.overall_rating())
            for side in ratings:
                keys = spec[side]
                who = ([goalie] if "goalie_save" in keys else []) + (
                    [p for p in men if "CENTER" in p.primary_position.name]
                    if "faceoff" in keys else men)
                ratings[side].append(sc.scenario_rating(who, keys))
        edge = (sum(ratings["offense"]) - sum(ratings["defense"])) / len(nhl)
        assert abs(edge) < 4.0, (name, round(edge, 1))


@pytest.mark.parametrize("name", sorted(sc.SCENARIOS))
def test_better_players_win_each_battle(world, name):
    _gm, nhl = world
    men = [p for p in nhl[0].roster if not sc._is_goalie(p)]
    goalie = [p for p in nhl[0].roster if sc._is_goalie(p)][0]
    shooter = goalie if name == "goalie_puckplay" else men[0]
    if name == "rebound_control":
        shooter = goalie
    guard = [goalie, men[1]]

    def factor(level):
        ctx = ce.EventContext(nhl[0], nhl[1])
        man = copy.copy(shooter)
        for key in ac._COMPOSITES.values():
            for attr, _w in key["members"]:
                if hasattr(man, attr):
                    setattr(man, attr, level)
        return ce.battle(name, [man], guard, ctx, nhl[0], nhl[1])

    assert factor(95) > factor(45)


def test_every_on_ice_attribute_reaches_a_composite():
    in_use = {a for c in ac._COMPOSITES.values() for a, _w in c["members"]}
    in_use |= {a for rows in ac._SUPPORT.values() for a, _w, _m in rows}
    assert not ON_ICE - in_use, sorted(ON_ICE - in_use)
    assert not ON_ICE & ELSEWHERE


def _shift(player, key, ctx, team):
    ctx.__dict__.pop("_composite_standing", None)
    ctx.__dict__.pop("_composite_dressed", None)
    return ac.circumstance_shift(player, key, sim=ctx, team=team)


def test_circumstance_colours_every_battle(world):
    """Chris, 2026-12-31: feuds, pressure, home ice, injuries, tired
    legs, back-to-backs, playoffs and morale all count, but less than
    the composites do."""
    _gm, nhl = world
    home, away = nhl[0], nhl[1]
    man = copy.copy([p for p in home.roster if not sc._is_goalie(p)][0])
    foe = [p for p in away.roster if not sc._is_goalie(p)][0]
    man.morale, man.condition, man.confidence = 70, 100.0, 70
    man.games_since_return = None
    man.composure = man.pressure_player = man.important_matches = 90

    def ctx(**kw):
        c = ce.EventContext(home, away)
        c.__dict__.update(kw)
        return c

    base = _shift(man, "skating", ctx(), home)

    assert _shift(man, "skating", ctx(home_team=away, away_team=home),
                  home) < base                                # home ice
    assert _shift(man, "skating", ctx(player_fatigue={man.id: 40}),
                  home) < base                                # tired legs
    assert _shift(man, "skating", ctx(is_playoff=True),
                  home) > base                                # big games
    late = ctx(period=3, clock=60.0, away_score=1)
    assert _shift(man, "skating", late, home) > base          # pressure
    late = ctx(home_team=away, away_team=home, period=3, clock=60.0,
               home_score=1)
    calm = ctx(home_team=away, away_team=home)
    assert _shift(man, "skating", late, home) > _shift(
        man, "skating", calm, home)                           # on the road
    for field, value in (("morale", 30), ("condition", 65.0),
                         ("games_since_return", 0), ("confidence", 40)):
        other = copy.copy(man)
        setattr(other, field, value)
        assert _shift(other, "skating", ctx(), home) < base, field

    feud = [{"a": ("player", man.id), "b": ("player", foe.id),
             "kind": "player_player", "intensity": 90}]
    calm = _shift(man, "physicality", ctx(), home)
    assert _shift(man, "physicality", ctx(rivalries=feud), home) > calm
    calm = _shift(man, "discipline", ctx(), home)
    assert _shift(man, "discipline", ctx(rivalries=feud), home) < calm
    # Everything at once still cannot outweigh the ratings.
    worst = copy.copy(man)
    worst.morale, worst.condition, worst.games_since_return = 1, 0.0, 0
    assert abs(_shift(worst, "skating", ctx(player_fatigue={man.id: 0}),
                      home)) <= 3.0


def test_the_display_option_never_reaches_an_engine():
    for name in ("simulation", "bulk_event_model", "composite_events",
                 "spatial_hockey_engine", "attribute_composites",
                 "scenario_composites"):
        with open(os.path.join(REPO, name + ".py"),
                  encoding="utf-8") as f:
            assert "show_composite_ratings" not in f.read(), name
