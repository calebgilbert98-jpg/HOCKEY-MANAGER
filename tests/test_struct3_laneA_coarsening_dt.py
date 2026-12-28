"""Structural pass3 laneA permanent guards (REGRESSION_GUARDS.md).

Repeat classes guarded: DT/tick locking, allocated-as-emergent bulk
entries, definition drift.  Full distributions: qa_struct3_laneA/REPORT.md
(pre-registered in qa_struct3_laneA/PREREG.md).  These are the fast CI
forms: exact DT invariance, RNG stream isolation, entry-choice units,
carry-gate equal-matchup band, regroup chain.
"""
import copy
import hashlib
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from spatial_hockey_engine import SpatialHockeySim


class _P:
    def __init__(self, i, pos, ovr=78):
        self.id = i; self.primary_position = pos; self.full_name = "P%d" % i
        self.overall = ovr; self.skating = ovr; self.shooting = ovr
        self.defense = ovr; self.puck_control = ovr; self.faceoffs = ovr
        self.goaltending = ovr; self.jersey_number = i % 90 + 1
        self.hockey_iq = ovr; self.discipline = ovr


class _T:
    def __init__(self, name, base):
        self.team_name = name; self.roster = []; self.lineup = {}
        self.tactics = {}
        i = base
        for ln in range(1, 5):
            for role in ("LW", "C", "RW"):
                p = _P(i, role); i += 1; self.roster.append(p)
                self.lineup["F%d_%s" % (ln, role)] = p
        for ln in range(1, 4):
            for role, key in (("LD", "D%d_L" % ln), ("RD", "D%d_R" % ln)):
                p = _P(i, role); i += 1; self.roster.append(p)
                self.lineup[key] = p
        g = _P(i, "G"); self.roster.append(g); self.lineup["G1"] = g
        g2 = _P(i + 1, "G"); self.roster.append(g2); self.lineup["G2"] = g2


def _mk(seed=1000):
    return SpatialHockeySim(_T("Home", 0), _T("Away", 100), seed=seed,
                            record_stats=False)


def _state_hash(sim):
    payload = {
        "t": round(sim.t, 6), "score": [sim.home_score, sim.away_score],
        "entries": sim.entries, "controlled": sim.controlled_entries,
        "dump": sim.dump_entries, "shots": sim.shots,
        "events": [e.get("type") for e in sim.event_log],
        "puck": [round(sim.puck_x, 6), round(sim.puck_y, 6)],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def test_dt_chunking_exact_invariance():
    """step() cadence is presentation, not calibration: 0.05/0.1/0.2 and
    irregular chunking over the same total time execute identical
    canonical substeps (pass2 probe: attempts monotone in dt, controlled
    share KS 1.0 at dt=0.2)."""
    hashes = []
    for chunks in ([0.05] * 600, [0.1] * 300, [0.2] * 150,
                   [0.03, 0.07, 0.13, 0.07] * 100):
        sim = _mk(1000)
        for dt in chunks:
            sim.step(dt)
        assert abs(sim.t - 30.0) < 1e-6, sim.t
        hashes.append(_state_hash(sim))
    assert len(set(hashes)) == 1, hashes


def test_dt_rejects_bad_input_loud():
    sim = _mk(1)
    for bad in (-0.1, float("nan"), float("inf"), "0.1", True):
        try:
            sim.step(bad)
        except (TypeError, ValueError):
            pass
        else:
            raise AssertionError("step(%r) must fail loud" % (bad,))


def test_rng_streams_isolated_and_replayable():
    a, b = _mk(42), _mk(42)
    for _ in range(100):
        a.rng_streams["penalties"].random()
    assert ([a.rng_streams["decisions"].random() for _ in range(20)]
            == [b.rng_streams["decisions"].random() for _ in range(20)])
    # Streams are not copies of each other.
    seqs = {name: tuple(_mk(42).rng_streams[name].random()
                         for _ in range(5))
            for name in ("decisions", "penalties", "puck", "shooting")}
    assert len(set(seqs.values())) == len(seqs)
    # Replay: same seed, same hash; determinism only, not correctness.
    x, y = _mk(7), _mk(7)
    for _ in range(100):
        x.step(0.1); y.step(0.1)
    assert _state_hash(x) == _state_hash(y)


def _bulk_stub():
    from simulation import GameSim
    sim = object.__new__(GameSim)
    sim._energy_mult = lambda p: 1.0
    sim._tendency = lambda p, k: 1.0
    sim._trait = lambda p, k: 1.0
    return sim


class _Skater:
    skating = puck_handling = hockey_iq = 78
    checking = defensive_awareness = 78


def test_entry_choice_like_units_equal_matchup():
    """Equal carrier vs equal defenders must take the balanced branch
    (controlled attempt share 0.7), not the legacy dump-heavy branch
    caused by comparing a per-attribute mean to mean+25."""
    from simulation import ZoneEntryType
    sim = _bulk_stub()
    captured = {}
    sim._weighted_random_choice = lambda w: captured.update(w) or None
    sim._determine_zone_entry_type(_Skater(), [_Skater()] * 5, 1.0)
    controlled = (captured[ZoneEntryType.CONTROLLED_CARRY]
                  + captured[ZoneEntryType.PASS_IN])
    total = sum(captured.values())
    assert controlled / total >= 0.65, captured


def test_carry_gate_equal_matchup_band():
    """At equal skill the carry battle must not be ~94% defender
    (legacy intercept -13).  Band, not a pinned value: the shipped
    intercept is Jacobian-measured in qa_struct3_laneA."""
    from simulation import GameSim
    random.seed(20261228)
    wins = sum(
        GameSim._battle_margin(234.0, 234.0, 10, 0.22,
                               intercept=GameSim.CARRY_ENTRY_INTERCEPT) > 0
        for _ in range(4000))
    rate = wins / 4000
    assert 0.15 <= rate <= 0.55, rate


def test_regroup_reentry_chains_same_tick():
    """ZONE_EXIT with possession retained in NZ: pass5 regroup
    episodes defer the re-entry to the next sub-event(s) (NZ dwell
    attributed); with episodes off the pass3 same-tick chain stands
    exactly. (Superseded mechanism, qa_struct5_laneA/REPORT.md.)"""
    from simulation import GameSim, Zone
    sim = _bulk_stub()
    sim.clock = 600
    sim.period = 1
    sim.game_log = []
    sim.event_log = []
    sim._regroup_episode = None
    sim._regroup_counts = {}
    import types
    home = types.SimpleNamespace(team_name="Home")
    away = types.SimpleNamespace(team_name="Away")
    sim.home_team, sim.away_team = home, away
    sim.possession_team = home
    sim.current_zone = Zone.OFFENSIVE_ZONE
    sim.puck_pos = [160.0, 42.5]
    sim._ppos_ensure = lambda: None
    sim._get_on_ice = lambda team: []
    calls = []

    def oz(att, dfn):
        calls.append("oz")
        sim.current_zone = Zone.NEUTRAL_ZONE
        return "ZONE_EXIT"

    def nz(att, dfn):
        calls.append("nz")
        return "ZONE_ENTRY"

    sim._resolve_offensive_zone_play = oz
    sim._resolve_neutral_zone_play = nz
    orig = GameSim.REGROUP_EPISODES
    try:
        GameSim.REGROUP_EPISODES = True
        random.seed(1)   # background-penalty roll must not fire
        out = sim._resolve_zone_based_event()
        assert calls == ["oz"], calls
        assert out == "ZONE_EXIT_REGROUP"
        assert sim._regroup_episode["team"] is home
        GameSim.REGROUP_EPISODES = False
        sim._regroup_episode = None
        sim.current_zone = Zone.OFFENSIVE_ZONE
        sim.possession_team = home
        calls.clear()
        random.seed(1)
        out = sim._resolve_zone_based_event()
        assert calls == ["oz", "nz"], calls
        assert out == "ZONE_ENTRY"
    finally:
        GameSim.REGROUP_EPISODES = orig


def test_bulk_short_run_entry_floor():
    """Two paired fixture games: bulk entries/controlled share must stay
    clear of the legacy dump-heavy regime (23.2/team, 0.148 share).
    Floors are conservative; distributions live in the lane report."""
    import importlib.util
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spec = importlib.util.spec_from_file_location(
        "conf2", os.path.join(
            root, "qa_fresh_fix2_laneA", "conformance_harness.py"))
    conf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(conf)
    entries, controlled, total = [], 0, 0
    for seed in (1000, 1001):
        counts, _segs, checks, _raw = conf.run_bulk(seed)
        c = counts["entries_controlled"]; d = counts["entries_dump"]
        entries.append((c + d) / 2.0)
        controlled += c; total += c + d
        ev = checks["entries_from_events"]
        assert ev["entries_controlled"] == c and ev["entries_dump"] == d
    assert sum(entries) / len(entries) >= 15.0, entries
    assert controlled / total >= 0.25, (controlled, total)
