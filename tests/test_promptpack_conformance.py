"""Prompt Pack 1 -- one hockey truth: bulk/spatial conformance.

Same fixture through both engines; identical canonical stat keys,
manpower/clock/score/TOI invariants (engine_contract.validate_game),
shared rules table, event envelope, and the dead-engine guard
(AdvancedGameSim has no production caller; quick_sim the module is
still shipped production code and must not be archived wholesale).

The full-game conformance test runs one spatial game (~36k steps,
~1 min on the audit VM) and one bulk game (~10 s).  That is the
point: conformance is behavioural, not existence-of-code.
"""
import ast
import copy
import os
import random
import re
import sys

try:
    import pytest
except ImportError:  # audit VM has no pytest; __main__ runner below
    class _Mark:
        @staticmethod
        def parametrize(names, cases):
            def deco(fn):
                fn._cases = cases
                return fn
            return deco
    class _PytestStub:
        mark = _Mark()
        @staticmethod
        def fixture(scope=None):
            return lambda fn: fn
    pytest = _PytestStub()

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import engine_contract as ec


# ---------------------------------------------------------------- rules
@pytest.mark.parametrize("kw,want", [
    (dict(), (5, 5, "5v5")),
    (dict(home_penalties=1), (4, 5, "4v5")),
    (dict(home_penalties=2), (3, 5, "3v5")),          # 5v3 the other way
    (dict(home_penalties=1, away_penalties=1), (4, 4, "4v4")),
    (dict(home_penalties=4), (3, 5, "3v5")),          # min 3, clocks freeze
    (dict(away_pulled=True), (5, 6, "5v6")),          # empty-net extra man
    (dict(home_penalties=1, home_pulled=True), (5, 5, "5v5")),  # 6-on-4 base
    (dict(period=4), (3, 3, "3v3")),                  # reg OT
    (dict(period=4, home_penalties=1), (3, 4, "3v4")),  # OT penalty -> 4v3
    (dict(period=4, is_playoff=True), (5, 5, "5v5")),  # playoff OT 5v5
    (dict(period=5, is_playoff=True, away_penalties=1), (5, 4, "5v4")),
])
def test_manpower_table(kw, want):
    assert ec.manpower_state(**kw) == want


def test_period_lengths():
    assert ec.period_length(1) == ec.period_length(3) == 1200
    assert ec.period_length(4) == 300
    assert ec.period_length(4, is_playoff=True) == 1200
    assert ec.period_length(7, is_playoff=True) == 1200


def test_penalty_rules():
    assert ec.pp_goal_penalty_effect("minor") == "terminate"
    assert ec.pp_goal_penalty_effect("double", 200) == "stage"
    assert ec.pp_goal_penalty_effect("double", 90) == "terminate"
    for kind in ("major", "misconduct", "fighting"):
        assert ec.pp_goal_penalty_effect(kind) == "serve_full"
    assert ec.penalty_reduces_manpower("minor")
    assert not ec.penalty_reduces_manpower("misconduct")
    assert not ec.penalty_reduces_manpower("fighting")
    assert ec.plus_minus_counts(power_play_goal=False)
    assert not ec.plus_minus_counts(power_play_goal=True)


def test_points_and_tiebreak():
    assert ec.standings_points(True, False) == 2
    assert ec.standings_points(False, True) == 1
    assert ec.standings_points(False, False) == 0
    assert ec.standings_points(True, False, is_playoff=True) == 0
    rows = [
        {"Points": 90, "RW": 30, "ROW": 40, "W": 45, "GF": 250, "GA": 240},
        {"Points": 90, "RW": 35, "ROW": 38, "W": 42, "GF": 240, "GA": 250},
        {"Points": 92, "RW": 20, "ROW": 25, "W": 30, "GF": 200, "GA": 260},
    ]
    ordered = sorted(rows, key=ec.standings_sort_key, reverse=True)
    assert ordered[0]["Points"] == 92          # points first
    assert ordered[1]["RW"] == 35              # then regulation wins


def test_infraction_vocabulary_shared():
    # Spatial draws lowercase, bulk Title Case; one vocabulary.
    assert ec.canonical_infraction("tripping") == "Tripping"
    assert ec.canonical_infraction("High-sticking") == "High-sticking"
    assert ec.canonical_infraction("boarding") == "Boarding"
    assert ec.canonical_infraction("spearing") is None
    assert ec.faceoff_zone("icing") == "defensive"
    assert ec.faceoff_zone("offside") == "neutral"
    assert ec.faceoff_zone("intentional_offside") == "defensive"


# ----------------------------------------------------------------- stats
def test_normalize_identical_keys_both_engines():
    bulk = {"g": 2, "a": 1, "faceoffs_won": 9, "faceoffs_lost": 7,
            "power_play_time": 120, "penalty_kill_time": 60,
            "short_handed_goals": 1, "time_on_ice": 900,
            "blocked_shots_by": 2, "shots_blocked": 3,
            "shots_on_goal": 5, "corsi_for": 11}
    spatial = {"goals": 2, "assists": 1, "faceoff_wins": 9,
               "faceoff_losses": 7, "pp_toi": 120, "pk_toi": 60,
               "shorthanded_goals": 1, "toi": 900, "blocked_shots_by": 3,
               "shots_on_goal": 5}
    b, s = ec.normalize_stat_line(bulk, "bulk"), \
        ec.normalize_stat_line(spatial, "spatial")
    assert set(b) == set(s) == set(ec.CANONICAL_STAT_KEYS)
    assert b == s
    assert b["blocked_shots_by"] == 3      # max of bulk's two ledgers
    assert "corsi_for" not in b            # extensions stay out


def test_event_envelope():
    good = [{"type": "goal", "period": 1, "clock": 600, "t": 600,
             "home_score": 1, "away_score": 0}]
    assert ec.validate_events(good) == []
    bad = [{"type": "invented_type", "period": 1, "clock": 9999,
            "home_score": 0, "away_score": 0},
           {"type": "goal", "period": 1, "clock": 10, "t": 5,
            "home_score": -1, "away_score": 0}]
    problems = ec.validate_events(bad)
    assert any("unknown type" in p for p in problems)
    assert any("clock" in p for p in problems)
    assert any("backwards" in p for p in problems)


# --------------------------------------------------------------- fixture
def _mk_team(name, base):
    from game_classes import Player, PlayerPosition, Team
    t = Team(team_name=name, city=name, division="D", conference="C")
    i = base
    for ln in range(1, 5):
        for role, pos in (("LW", PlayerPosition.LEFT_WING),
                          ("C", PlayerPosition.CENTER),
                          ("RW", PlayerPosition.RIGHT_WING)):
            p = Player(first_name=f"F{i}", last_name=name, age=26,
                       primary_position=pos)
            i += 1
            t.roster.append(p)
            t.lineup[f"F{ln}_{role}"] = p
    for ln in range(1, 4):
        for key, pos in ((f"D{ln}_L", PlayerPosition.LEFT_DEFENSE),
                         (f"D{ln}_R", PlayerPosition.RIGHT_DEFENSE)):
            p = Player(first_name=f"D{i}", last_name=name, age=27,
                       primary_position=pos)
            i += 1
            t.roster.append(p)
            t.lineup[key] = p
    for gn in (1, 2):
        p = Player(first_name=f"G{i}", last_name=name, age=28,
                   primary_position=PlayerPosition.GOALIE)
        i += 1
        t.roster.append(p)
        t.lineup[f"G{gn}"] = p
    for p in t.roster:
        for a in ("skating", "shooting", "passing", "checking",
                  "faceoffs", "goaltending", "hockey_iq", "discipline",
                  "shooting_accuracy", "defensive_awareness",
                  "offensive_awareness", "anticipation", "positioning",
                  "reflexes", "rebound_control", "composure",
                  "strength", "endurance", "durability",
                  "puck_protection", "stickhandling"):
            if hasattr(p, a):
                setattr(p, a, 78)
    return t


@pytest.fixture(scope="module")
def fixture_teams():
    random.seed(7)
    return _mk_team("Home", 0), _mk_team("Away", 100)


def test_spatial_manpower_matches_contract(fixture_teams):
    from spatial_hockey_engine import SpatialHockeySim
    home, away = fixture_teams
    sim = SpatialHockeySim(copy.deepcopy(home), copy.deepcopy(away),
                           seed=3, record_stats=False)
    assert (len(sim.on_ice("home")), len(sim.on_ice("away"))) == (5, 5)
    # Two overlapping minors against home -> 3v5, never below 3.
    men = sim.on_ice("home")[:2]
    for culprit in men:
        sim._apply_penalty({"side": "home", "agent": culprit,
                            "kind": "minor", "minutes": 2,
                            "infraction": "tripping"})
    want = ec.manpower_state(home_penalties=2)
    got = (len(sim.on_ice("home")), len(sim.on_ice("away")))
    assert got == want[:2] == (3, 5), (got, want)
    assert sim._target_skaters("home") == ec.target_skaters(
        own_penalties=2)
    # Reg OT: 3v3 base, penalty -> 4v3 for the other side.
    sim.period = 4
    sim.penalties = []
    assert sim._target_skaters("home") == \
        ec.target_skaters(period=4) == 3
    sim.penalties = [{"side": "home", "until": sim.t + 120,
                      "agent": men[0], "kind": "minor", "minutes": 2,
                      "manpower": True, "infraction": "tripping"}]
    assert sim._target_skaters("home") == ec.target_skaters(
        period=4, own_penalties=1) == 3
    assert sim._target_skaters("away") == ec.target_skaters(
        period=4, opp_penalties=1) == 4


def test_bulk_manpower_direction_matches_contract(fixture_teams):
    from simulation import GameSim
    home, away = fixture_teams
    random.seed(3)
    sim = GameSim(copy.deepcopy(home), copy.deepcopy(away),
                  record_stats=False)
    # One manpower penalty against home: contract says 4v5 (home PK);
    # bulk's situation enum is home-centric PENALTY_KILL.
    sim.home_penalties = [{"player": sim.home_team.roster[0],
                           "time": 120, "minutes": 2,
                           "infraction": "Tripping",
                           "manpower_loss": True,
                           "terminates_on_goal": True}]
    assert ec.manpower_state(home_penalties=1)[:2] == (4, 5)
    assert "PENALTY_KILL" in str(sim._get_current_situation())
    sim.home_penalties = []
    sim.away_penalties = [{"player": sim.away_team.roster[0],
                           "time": 120, "minutes": 2,
                           "infraction": "Tripping",
                           "manpower_loss": True,
                           "terminates_on_goal": True}]
    assert ec.manpower_state(away_penalties=1)[:2] == (5, 4)
    assert "POWER_PLAY" in str(sim._get_current_situation())


@pytest.fixture(scope="module")
def both_games(fixture_teams):
    """The same fixture, one full game per engine."""
    home, away = fixture_teams
    from spatial_hockey_engine import SpatialHockeySim
    spatial = SpatialHockeySim(copy.deepcopy(home), copy.deepcopy(away),
                               seed=11, record_stats=False)
    spatial.run_game()
    from simulation import GameSim
    random.seed(11)
    bulk = GameSim(copy.deepcopy(home), copy.deepcopy(away),
                   record_stats=False)
    events = []
    bulk.pbp_listeners.append(events.append)
    bulk.run()
    return spatial, bulk, events


def test_same_fixture_identical_stat_keys(both_games):
    spatial, bulk, _ = both_games
    for sim, engine in ((spatial, "spatial"), (bulk, "bulk")):
        assert sim.game_stats, engine
        for pid, raw in sim.game_stats.items():
            # After the final-whistle sync the RAW line itself carries
            # every canonical key -- consumers need no alias table.
            missing = [k for k in ec.CANONICAL_STAT_KEYS if k not in raw]
            assert not missing, (engine, pid, missing)
            assert set(ec.normalize_stat_line(raw, engine)) == \
                set(ec.CANONICAL_STAT_KEYS)


def test_same_fixture_invariants_both_engines(both_games):
    spatial, bulk, events = both_games
    reports = {"spatial": spatial.contract_report(),
               "bulk": bulk.contract_report(events=events)}
    for engine, r in reports.items():
        assert r["ok"], (engine, r["violations"],
                         r["event_violations"][:5], r["warnings"])
        assert r["score"][0] != r["score"][1], engine   # no tied final
        assert r["players"] >= 36, engine
        for side in ("home", "away"):
            s = r["sums"][side]
            assert 0 <= s["goals"] <= 12, (engine, side, s["goals"])
            assert 10 <= s["shots_on_goal"] <= 60, (engine, side)
            assert s["assists"] <= 2 * s["goals"], (engine, side)
            # TOI envelope already hard-checked in validate_game;
            # assert the numbers are hockey-shaped, not just legal.
            assert 4.2 * r["elapsed"] <= r["skater_toi"][side] \
                <= 5.6 * r["elapsed"], (engine, side, r["skater_toi"])
    # Faceoff ledger balances in both engines (spatial taker fallback).
    for engine, r in reports.items():
        assert r["sums"]["home"]["faceoff_wins"] == \
            r["sums"]["away"]["faceoff_losses"], engine
        assert r["sums"]["away"]["faceoff_wins"] == \
            r["sums"]["home"]["faceoff_losses"], engine
    # PIM is a per-game truth in both engines now (bulk diff-sync).
    total_pim = sum(reports[e]["sums"][s]["penalty_minutes"]
                    for e in reports for s in ("home", "away"))
    assert total_pim > 0


def test_sync_is_idempotent(both_games):
    spatial, bulk, _ = both_games
    for sim, engine in ((spatial, "spatial"), (bulk, "bulk")):
        before = {pid: ec.normalize_stat_line(raw, engine)
                  for pid, raw in sim.game_stats.items()}
        ec.sync_canonical_stats(sim, engine)
        after = {pid: ec.normalize_stat_line(raw, engine)
                 for pid, raw in sim.game_stats.items()}
        assert before == after, engine


# ------------------------------------------------------------ dead engine
_PRODUCTION_SKIP_DIRS = {"archive", "__pycache__", "tests"}
_PRODUCTION_SKIP_FILES = {"quick_sim.py", "coordinate_simulation.py",
                          "playtest_driver.py",
                          "validate_scoring_season.py",
                          "engine_contract.py"}


def _production_sources():
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs
                   if d not in _PRODUCTION_SKIP_DIRS
                   and not d.startswith("qa_")]
        for f in files:
            if f.endswith(".py") and f not in _PRODUCTION_SKIP_FILES \
                    and not f.startswith("qa_"):
                yield os.path.join(base, f)


def test_dead_engine_has_no_production_caller():
    """AdvancedGameSim/coordinate_simulation must stay dead: no
    production file may instantiate the class or import the module.
    (quick_sim's helper functions ARE production -- see next test --
    which is why the module cannot simply be archived.)"""
    offenders = []
    for path in _production_sources():
        with open(path, encoding="utf-8", errors="ignore") as fh:
            src = fh.read()
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        bad = False
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and \
                    getattr(node.func, "id", None) == "AdvancedGameSim":
                bad = True
            elif isinstance(node, ast.ImportFrom) and \
                    node.module in ("quick_sim", "coordinate_simulation") and \
                    (node.module == "coordinate_simulation" or
                     any(a.name == "AdvancedGameSim"
                         for a in node.names)):
                bad = True
            elif isinstance(node, ast.Import) and \
                    any(a.name == "coordinate_simulation"
                        for a in node.names):
                bad = True
        if bad:
            offenders.append(os.path.relpath(path, ROOT))
    assert offenders == [], offenders


def test_quick_sim_helpers_are_production():
    """Why quick_sim.py stays in the shipped tree: production code
    imports its helpers.  If this ever empties, archive the module."""
    users = {}
    for path in _production_sources():
        with open(path, encoding="utf-8", errors="ignore") as fh:
            src = fh.read()
        m = re.findall(r"from\s+quick_sim\s+import\s+([^\n)]+)", src)
        if m:
            users[os.path.relpath(path, ROOT)] = m
    assert users, "no production quick_sim helper users -- archive it"
    flat = " ".join(v for vs in users.values() for v in vs)
    for helper in ("best_lines", "flatten_lineup"):
        assert helper in flat, (helper, users)


if __name__ == "__main__":
    # Script runner (no pytest on the audit VM): same assertions.
    _fails = []
    def _run(name, fn, *args):
        try:
            fn(*args)
            print(f"PASS {name}")
        except Exception as e:
            _fails.append(name)
            print(f"FAIL {name}: {type(e).__name__}: {e}")
    for _name, _fn in sorted(list(globals().items())):
        if not _name.startswith("test_") or not callable(_fn):
            continue
        if _name in ("test_spatial_manpower_matches_contract",
                     "test_bulk_manpower_direction_matches_contract",
                     "test_same_fixture_identical_stat_keys",
                     "test_same_fixture_invariants_both_engines",
                     "test_sync_is_idempotent"):
            continue  # fixture-driven, run below once
        for _case in getattr(_fn, "_cases", [None]):
            _run(_name, _fn, *_case) if _case else _run(_name, _fn)
    _teams = fixture_teams()
    _run("test_spatial_manpower_matches_contract",
         test_spatial_manpower_matches_contract, _teams)
    _run("test_bulk_manpower_direction_matches_contract",
         test_bulk_manpower_direction_matches_contract, _teams)
    _both = both_games(_teams)
    _run("test_same_fixture_identical_stat_keys",
         test_same_fixture_identical_stat_keys, _both)
    _run("test_same_fixture_invariants_both_engines",
         test_same_fixture_invariants_both_engines, _both)
    _run("test_sync_is_idempotent", test_sync_is_idempotent, _both)
    print(f"{'FAIL' if _fails else 'OK'}: {len(_fails)} failures")
    raise SystemExit(1 if _fails else 0)
