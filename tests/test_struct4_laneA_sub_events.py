"""Structural pass4 laneA permanent guards (REGRESSION_GUARDS.md).

Repeat classes guarded: bulk not a coarsening of spatial (entries
21.4 vs 61.2/team, KS 1.0), coupled tuning oscillation (B6 sub-events
alone: SOG +11.9, GPG +1.33, FO +12, NZ dwell -0.068), tick locking.
Bundle + distributions: qa_struct4_laneA/PREREG.md + REPORT.md.
Fast CI forms: hazard math, bad-k loud, lever wiring, shipped-default
entries/SOG floor on paired fixture games, dwell conservation.
"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _stub():
    from simulation import GameSim
    return object.__new__(GameSim)


def test_sub_hazard_identity_and_scaling():
    sim = _stub()
    sim._sub_k = 1
    assert sim._sub_hazard(0.44) == 0.44
    assert sim._sub_hazard(1.7) == 1.7  # legacy certain-shot passthrough
    for k in (2, 3, 4):
        sim._sub_k = k
        p = sim._sub_hazard(0.44)
        # k sub-events compound back to the legacy per-tick hazard.
        assert abs(1 - (1 - p) ** k - 0.44) < 1e-12
        assert 0 < p < 0.44
    sim._sub_k = 3
    assert sim._sub_hazard(0.0) == 0.0
    assert sim._sub_hazard(1.0) == 1.0


def test_zone_sub_events_bad_value_loud():
    from simulation import GameSim
    sim = _stub()
    orig = GameSim.ZONE_SUB_EVENTS
    try:
        for bad in (0, -1, 2.5, "3", True, None):
            GameSim.ZONE_SUB_EVENTS = bad
            try:
                sim._refresh_sub_k()
            except ValueError:
                pass
            else:
                raise AssertionError(
                    "ZONE_SUB_EVENTS=%r must fail loud" % (bad,))
        GameSim.ZONE_SUB_EVENTS = 3
        assert sim._refresh_sub_k() == 3 and sim._sub_k == 3
    finally:
        GameSim.ZONE_SUB_EVENTS = orig


def test_rebound_trigger_lever_wired():
    """REBOUND_TRIGGER_MULT must move the rebound category rate
    (effect exists, not wired-but-inert)."""
    from simulation import GameSim, ReboundControl, SaveType, ShotType

    class G:
        rebound_control = 69
    sim = _stub()
    orig = GameSim.REBOUND_TRIGGER_MULT
    try:
        rates = {}
        for mult in (0.2, 1.0, 3.0):
            GameSim.REBOUND_TRIGGER_MULT = mult
            random.seed(20261228)
            n = 4000
            hits = sum(
                sim._determine_rebound_control(
                    G(), SaveType.PAD_SAVE, ShotType.WRIST_SHOT, 50)
                in (ReboundControl.WEAK_REBOUND,
                    ReboundControl.DANGEROUS_REBOUND)
                for _ in range(n))
            rates[mult] = hits / n
        assert rates[0.2] < rates[1.0] < rates[3.0], rates
    finally:
        GameSim.REBOUND_TRIGGER_MULT = orig


def test_shipped_bundle_defaults_are_sub_event():
    """The shipped bundle is sub-event resolution with the follow-up
    second look replaced (B6 failure channel), not left inert."""
    from simulation import GameSim
    assert GameSim.ZONE_SUB_EVENTS >= 2
    assert GameSim.FOLLOWUP_SHOT_PROB < 0.78
    assert GameSim.ENTRY_PRESSURE_LIKE_UNITS
    assert GameSim.REGROUP_REENTRY_CHAIN


def test_bulk_sub_event_entries_floor_and_dwell_conservation():
    """Paired fixture games at shipped defaults: entries/team clear of
    the pass3 regime (21.4, KS 1.0 vs spatial 61.2) while SOG stays in
    the NHL band; canonical dwell seconds conserve game length.
    Floors conservative; distributions in qa_struct4_laneA/REPORT.md."""
    import importlib.util
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spec = importlib.util.spec_from_file_location(
        "conf2", os.path.join(
            root, "qa_fresh_fix2_laneA", "conformance_harness.py"))
    conf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(conf)
    entries, sog, controlled, total = [], [], 0, 0
    for seed in (4000, 4001):
        counts, segments, checks, _raw = conf.run_bulk(seed)
        c = counts["entries_controlled"]; d = counts["entries_dump"]
        entries.append((c + d) / 2.0)
        sog.append(counts["shots_on_goal"] / 2.0)
        controlled += c; total += c + d
        ev = checks["entries_from_events"]
        assert ev["entries_controlled"] == c and ev["entries_dump"] == d
        dwell_s = sum(s["duration_s"] for s in segments)
        assert 3500 <= dwell_s <= 4300, dwell_s
    assert sum(entries) / len(entries) >= 31.0, entries
    assert controlled / total >= 0.30, (controlled, total)
    assert 22.0 <= sum(sog) / len(sog) <= 38.0, sog
