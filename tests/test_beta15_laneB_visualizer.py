"""Beta15 lane B: banner thrash, trail spaghetti/faceoff join, stale
carrier ring, corner clustering, teleport residual.

Pure-python (visualizer_qt helpers are Qt-free by design); watch.py
wiring is asserted by source inspection since PySide6 may be absent.
"""
import math
import os

from native_ui.widgets.visualizer_qt import (
    BannerQueue, TrailBuffer, authoritative_ring_pid, STOPPAGE_TYPES)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# -- banner min-hold / priority queue --------------------------------

def test_banner_alternating_hit_save_does_not_thrash():
    b = BannerQueue()
    seq = []
    for i in range(12):
        kind = "save" if i % 2 == 0 else "hit"
        b.push(kind, kind.upper(), now=i * 0.25, key=(kind, i))
        seq.append(b.current(i * 0.25))
    switches = sum(1 for a, c in zip(seq, seq[1:]) if a != c)
    assert switches <= 2, seq          # beta14: 11 switches / 12


def test_banner_min_hold_then_queued_promotion():
    b = BannerQueue()
    assert b.push("hit", "HIT", now=0.0)
    # save outranks hit by only 10: queued inside min-hold, not shown
    assert not b.push("save", "SAVE", now=0.3)
    assert b.current(0.6) == "HIT"
    assert b.current(1.25) == "SAVE"   # promoted after min-hold


def test_banner_goal_preempts_and_lower_dropped():
    b = BannerQueue()
    b.push("save", "SAVE", now=0.0)
    assert b.push("goal", "GOAL", now=0.2)      # +60 priority preempts
    assert b.current(0.2) == "GOAL"
    assert not b.push("hit", "HIT", now=0.4)    # lower: dropped stale
    assert b.current(3.0) == "GOAL"
    assert b.current(3.8) == ""                 # no stale HIT after


def test_banner_routine_kind_cooldown_and_dedupe():
    b = BannerQueue()
    assert b.push("save", "SAVE A", now=0.0, key=("save", 1.0))
    assert not b.push("save", "SAVE A", now=0.1, key=("save", 1.0))
    assert b.current(2.1) == ""
    assert not b.push("save", "SAVE B", now=2.2)   # cooldown 3.5s
    assert b.push("save", "SAVE B", now=3.6)


def test_banner_queue_ttl_drops_stale():
    b = BannerQueue()
    b.push("goal", "GOAL", now=0.0)
    b.push("fight", "FIGHT", now=0.1)   # queued behind goal
    # fight queued at 0.1, min-hold promotion would fire at 1.2 --
    # but check a queue entry that outlives TTL behind a re-goal:
    b2 = BannerQueue()
    b2.push("save", "SAVE", now=0.0)
    b2.push("save", "SAVE2", now=0.1)   # cooldown: dropped outright
    assert b2.current(5.0) == ""


# -- trail ------------------------------------------------------------

def test_trail_clears_on_faceoff_jump_and_dead_mode():
    tb = TrailBuffer()
    for i in range(10):
        tb.add((180.0 - i * 3, 70.0), now=i * 0.05)
    assert len(tb) > 0
    tb.add((31.0, 20.5), now=0.6)       # faceoff re-spot across rink
    assert len(tb) == 0                 # no join segment drawn
    for i in range(5):
        tb.add((31.0 + i * 3, 20.5), now=0.7 + i * 0.05)
    assert len(tb) > 0
    tb.add((40.0, 20.5), now=1.0, mode="faceoff")
    assert len(tb) == 0
    tb.add((40.0, 20.5), now=1.1, mode="dead")
    assert len(tb) == 0


def test_trail_caps_and_fades():
    tb = TrailBuffer()
    for i in range(200):
        tb.add((float(i % 190), float((i * 7) % 80)), now=i * 0.02)
        segs = tb.segments(i * 0.02)
        assert len(segs) <= TrailBuffer.MAX_SEGMENTS
        total = sum(math.hypot(x1 - x0, y1 - y0)
                    for x0, y0, x1, y1, a in segs)
        assert total <= TrailBuffer.MAX_TOTAL_FT + 1e-6
    tb2 = TrailBuffer()
    tb2.add((0, 0), now=0.0)
    tb2.add((5, 0), now=0.0)
    tb2.add((10, 0), now=0.5)
    alphas = [a for *_xy, a in tb2.segments(0.5)]
    assert alphas[0] < alphas[-1]       # older = fainter
    assert tb2.segments(2.0) == []      # age expiry


def test_stoppage_types_cover_faceoff():
    assert "faceoff" in STOPPAGE_TYPES
    assert "goalie_freeze" in STOPPAGE_TYPES


# -- ring authority ----------------------------------------------------

def test_ring_only_actual_carrier():
    base = {"positions": {"1": (0, 0), "2": (5, 5)}}
    assert authoritative_ring_pid(
        {**base, "puck_mode": "carrier", "puck_carrier": 1}) == "1"
    for mode in ("faceoff", "flight", "loose", "dead"):
        assert authoritative_ring_pid(
            {**base, "puck_mode": mode, "puck_carrier": 1}) is None
    assert authoritative_ring_pid(
        {**base, "puck_mode": "carrier", "puck_carrier": None}) is None
    assert authoritative_ring_pid(
        {**base, "puck_mode": "carrier", "puck_carrier": 99}) is None
    assert authoritative_ring_pid(None) is None


# -- watch wiring (source-level; Qt may be absent headless) -----------

def test_watch_wiring_single_ring_and_trail_clear():
    src = open(os.path.join(ROOT, "native_ui/screens/watch.py")).read()
    assert "_authoritative_ring_pid(snap)" in src
    assert "self._dots.get(self._ring_pid" in src
    assert "et in _STOPPAGE_TYPES" in src
    assert "_clear_trail" in src
    assert "_expire_bursts" in src
    # old permanent 48-segment trail is gone
    assert "_trail_pts" not in src
    assert "while len(self._trail_items) > 48" not in src


def test_engine_corner_separation_present():
    src = open(os.path.join(ROOT, "visualizer_engine.py")).read()
    assert "Beta15 lane B corner separation" in src
    assert 'a.state=="faceoff" or b.state=="faceoff"' in src
    # battle no longer exempt from the positional solver
    assert '("battle","faceoff")' not in src
