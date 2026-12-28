"""Structural pass5 laneA permanent guards (REGRESSION_GUARDS.md).

Repeat classes guarded: bulk not a coarsening of spatial (pass4
entries 39.7 vs spatial 61.2/team KS 0.938, controlled 0.377 vs
0.482, NZ dwell 0.180 vs 0.228), coupled tuning oscillation (k3
entries parity but PP breach), wired-but-inert levers, stale state
silently acted on. Mechanism: OZ-exit -> NZ regroup -> controlled
re-entry episode sub-events. Bundle + distributions:
qa_struct5_laneA/PREREG.md + REPORT.md.
"""
import os
import random
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _stub():
    from simulation import GameSim
    sim = object.__new__(GameSim)
    sim._regroup_episode = None
    sim._regroup_counts = {}
    sim.possession_team = None
    sim.current_zone = None
    sim.zone_time = 0
    sim._zone_time_credited = 0.0
    sim._log_event = lambda *a, **k: None
    return sim


def _team(name):
    return SimpleNamespace(team_name=name)


def test_regroup_bad_lever_values_loud():
    from simulation import GameSim
    sim = _stub()
    orig = {n: getattr(GameSim, n) for n in (
        "REGROUP_EPISODES", "REGROUP_CLEAR_MARGIN", "REGROUP_CYCLE_MARGIN",
        "REGROUP_ENTRY_BONUS", "REGROUP_CONTROLLED_WEIGHT",
        "REGROUP_DUMP_WEIGHT", "REGROUP_MAX_DEPTH", "REGROUP_PHASES",
        "REGROUP_OFFSIDE_MULT")}
    try:
        sim._validate_regroup_levers()  # shipped values valid
        for name, bad in (("REGROUP_EPISODES", "yes"),
                          ("REGROUP_CLEAR_MARGIN", -1.0),
                          ("REGROUP_CYCLE_MARGIN", "4"),
                          ("REGROUP_ENTRY_BONUS", None),
                          ("REGROUP_CONTROLLED_WEIGHT", True),
                          ("REGROUP_DUMP_WEIGHT", -0.1),
                          ("REGROUP_MAX_DEPTH", 99),
                          ("REGROUP_MAX_DEPTH", 1.5),
                          ("REGROUP_PHASES", 0),
                          ("REGROUP_PHASES", 3),
                          ("REGROUP_OFFSIDE_MULT", -0.5)):
            setattr(GameSim, name, bad)
            try:
                sim._validate_regroup_levers()
            except ValueError:
                pass
            else:
                raise AssertionError("%s=%r must fail loud" % (name, bad))
            setattr(GameSim, name, orig[name])
    finally:
        for n, v in orig.items():
            setattr(GameSim, n, v)


def test_regroup_episode_depth_cap_and_stale_drop():
    from simulation import GameSim, Zone
    sim = _stub()
    home, away = _team("Home"), _team("Away")
    orig = (GameSim.REGROUP_EPISODES, GameSim.REGROUP_MAX_DEPTH,
            GameSim.REGROUP_PHASES, GameSim.REGROUP_ENTRY_BONUS)
    try:
        GameSim.REGROUP_EPISODES = True
        GameSim.REGROUP_MAX_DEPTH = 2
        GameSim.REGROUP_PHASES = 2
        GameSim.REGROUP_ENTRY_BONUS = 4.0
        assert sim._start_regroup_episode(home, "weak_clear")
        assert sim.current_zone == Zone.NEUTRAL_ZONE
        assert sim._regroup_episode["depth"] == 1
        assert sim._regroup_episode["phase"] == "regroup"
        # Entry bonus only in entry phase, decaying with depth.
        assert sim._regroup_entry_bonus() == 0.0
        sim._regroup_episode["phase"] = "entry"
        assert sim._regroup_entry_bonus() == 4.0
        sim._regroup_episode["phase"] = "in_zone"
        assert sim._start_regroup_episode(home, "weak_cycle")
        assert sim._regroup_episode["depth"] == 2
        sim._regroup_episode["phase"] = "entry"
        assert 0 < sim._regroup_entry_bonus() < 4.0
        # Depth cap: caller falls back to legacy flip/clear.
        sim._regroup_episode["phase"] = "in_zone"
        assert not sim._start_regroup_episode(home, "weak_clear")
        assert sim._regroup_episode is None
        assert sim._regroup_counts["depth_cap_fallbacks"] == 1
        # Stale episode (possession flipped) dropped + counted.
        assert sim._start_regroup_episode(home, "keep_in_exit")
        sim.possession_team = away
        assert sim._active_regroup_episode(home) is None
        assert sim._regroup_counts["stale_drops"] == 1
        # Episodes off: never starts (legacy chain stands).
        GameSim.REGROUP_EPISODES = False
        assert not sim._start_regroup_episode(home, "weak_clear")
    finally:
        (GameSim.REGROUP_EPISODES, GameSim.REGROUP_MAX_DEPTH,
         GameSim.REGROUP_PHASES,
         GameSim.REGROUP_ENTRY_BONUS) = orig


def test_regroup_entry_profile_effect_exists():
    """Controlled-weight/dump-weight levers must move the entry-type
    mix (effect exists, not wired-but-inert)."""
    from simulation import GameSim, ZoneEntryType
    sim = _stub()
    carrier = SimpleNamespace(skating=78, puck_handling=78, hockey_iq=78)
    defender = SimpleNamespace(checking=78, defensive_awareness=78)
    sim._energy_mult = lambda p: 1.0
    sim._tendency = lambda p, k: 1.0
    sim._trait = lambda p, k, default=1.0: 1.0
    orig = (GameSim.REGROUP_EPISODES, GameSim.REGROUP_CONTROLLED_WEIGHT,
            GameSim.REGROUP_DUMP_WEIGHT)
    try:
        shares = {}
        for label, ep in (("rush", None),
                          ("regroup", {"team": _team("H"),
                                       "phase": "entry", "depth": 1})):
            GameSim.REGROUP_EPISODES = True
            GameSim.REGROUP_CONTROLLED_WEIGHT = 2.0
            GameSim.REGROUP_DUMP_WEIGHT = 0.35
            sim._regroup_episode = ep
            random.seed(20261228)
            n = 4000
            controlled = sum(
                sim._determine_zone_entry_type(carrier, [defender], 1.0)
                in (ZoneEntryType.CONTROLLED_CARRY,
                    ZoneEntryType.PASS_IN)
                for _ in range(n))
            shares[label] = controlled / n
        assert shares["regroup"] > shares["rush"] + 0.10, shares
    finally:
        (GameSim.REGROUP_EPISODES, GameSim.REGROUP_CONTROLLED_WEIGHT,
         GameSim.REGROUP_DUMP_WEIGHT) = orig


_CONF = None


def _run_fixture(seed):
    # Cache the harness module: reloading rebuilds the fixture with
    # new global player ids, which alone breaks exact replay.
    global _CONF
    if _CONF is None:
        import importlib.util
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        spec = importlib.util.spec_from_file_location(
            "conf2", os.path.join(
                root, "qa_fresh_fix2_laneA", "conformance_harness.py"))
        _CONF = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_CONF)
    return _CONF.run_bulk(seed)


def test_regroup_off_exact_replay():
    """REGROUP_EPISODES=False is the shipped pass4 bundle exactly:
    lever extremes cannot move a single canonical count."""
    from simulation import GameSim
    names = ("REGROUP_EPISODES", "REGROUP_CLEAR_MARGIN",
             "REGROUP_CYCLE_MARGIN", "REGROUP_ENTRY_BONUS",
             "REGROUP_CONTROLLED_WEIGHT", "REGROUP_DUMP_WEIGHT",
             "REGROUP_PHASES", "REGROUP_OFFSIDE_MULT", "ZONE_SUB_EVENTS", "OZ_SHOT_GATE_MULT",
             "OZ_TURNOVER_MULT", "BACKGROUND_PENALTY_MULT",
             "PP_SHOT_GATE_MULT", "FOLLOWUP_SHOT_PROB")
    orig = {n: getattr(GameSim, n) for n in names}
    try:
        # Pass4 shipped C4 levers, regroup off.
        GameSim.ZONE_SUB_EVENTS = 2
        GameSim.OZ_SHOT_GATE_MULT = 1.07
        GameSim.OZ_TURNOVER_MULT = 1.5
        GameSim.BACKGROUND_PENALTY_MULT = 0.85
        GameSim.PP_SHOT_GATE_MULT = 0.95
        GameSim.FOLLOWUP_SHOT_PROB = 0.0
        GameSim.REGROUP_EPISODES = False
        counts_a, _s, _c, raw_a = _run_fixture(4000)
        GameSim.REGROUP_CLEAR_MARGIN = 99.0
        GameSim.REGROUP_CYCLE_MARGIN = 99.0
        GameSim.REGROUP_ENTRY_BONUS = 99.0
        GameSim.REGROUP_CONTROLLED_WEIGHT = 99.0
        GameSim.REGROUP_DUMP_WEIGHT = 0.0
        GameSim.REGROUP_PHASES = 1
        GameSim.REGROUP_OFFSIDE_MULT = 0.0
        counts_b, _s, _c, raw_b = _run_fixture(4000)
        assert counts_a == counts_b, (counts_a, counts_b)
        assert not (raw_a.get("regroup_counts") or {})
        assert not (raw_b.get("regroup_counts") or {})
    finally:
        for n, v in orig.items():
            setattr(GameSim, n, v)


def test_shipped_regroup_fixture_floors_and_reconciliation():
    """Shipped defaults: regroup episodes fire, entries/controlled/NZ
    clear conservative floors vs the pass4 regime (39.7 / 0.377 /
    0.180), SOG in band, dwell conserved, ledgers reconcile.
    Distributions: qa_struct5_laneA/REPORT.md."""
    from simulation import GameSim
    assert GameSim.REGROUP_EPISODES
    entries, sog, controlled, total = [], [], 0, 0
    nz_seconds, dwell_total, episodes = 0.0, 0.0, 0
    for seed in (4000, 4001):
        counts, segments, checks, raw = _run_fixture(seed)
        c = counts["entries_controlled"]; d = counts["entries_dump"]
        entries.append((c + d) / 2.0)
        sog.append(counts["shots_on_goal"] / 2.0)
        controlled += c; total += c + d
        ev = checks["entries_from_events"]
        assert ev["entries_controlled"] == c and ev["entries_dump"] == d
        rc = raw.get("regroup_counts") or {}
        episodes += rc.get("episodes", 0)
        assert (rc.get("regroup_entries_controlled", 0)
                + rc.get("regroup_entries_dump", 0) <= c + d), rc
        dwell_s = sum(s["duration_s"] for s in segments)
        assert 3500 <= dwell_s <= 4300, dwell_s
        dwell_total += dwell_s
        nz_seconds += sum(s["duration_s"] for s in segments
                          if s["zone"] == "NZ")
    assert episodes > 0
    assert sum(entries) / len(entries) >= 44.0, entries
    assert controlled / total >= 0.36, (controlled, total)
    assert nz_seconds / dwell_total >= 0.17, nz_seconds / dwell_total
    assert 22.0 <= sum(sog) / len(sog) <= 38.0, sog
