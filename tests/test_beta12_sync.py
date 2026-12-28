"""Beta12 lane A: commentary/visual sync + speed calibration regression.

Caleb beta11 footage: "The animations dont keep up with the commentary.
Every player and puck seems to be moving in slow motion."

Plain asserts, no Qt, no fixtures -- runs under pytest or direct import.
Covers: PresentationSync release gating (visual start, dwell, highlight
preempt, bounded lag, dead-gap fast-forward, speed scaling, no drops),
engine speed calibration constants (real hockey speeds in game-time),
and that a synthetic stream's median skater speed is no longer the
beta11 slow-motion creep (~2 ft/game-s).
"""
import math
import statistics

from visualizer_engine import (
    PresentationSync, VisualizerEngine, visual_duration_game_s,
    PRESENT_BASE_RATE,
)


def _run(events, speed=1.0, max_wall=3600.0, max_t=None):
    sync = PresentationSync()
    sync.set_events(events)
    wall = 0.0
    releases = []          # (wall, event, present_t_at_release)
    while wall < max_wall:
        present_t, released = sync.advance(1.0 / 60.0, speed=speed,
                                           max_t=max_t)
        wall += 1.0 / 60.0
        releases.extend((wall, ev, present_t) for ev in released)
        if sync.pending_count == 0 and (
                max_t is None or present_t >= max_t - 1e-9):
            break
    return sync, wall, releases


def _burst_stream(n=40):
    """Dense pass burst like the real stream (median gap 0.33 game-s)."""
    return [{"t": 10.0 + i * 0.33, "type": "pass"} for i in range(n)]


def test_no_release_before_visual_start():
    events = [{"t": 5.0, "type": "shot"}, {"t": 9.0, "type": "goal"}]
    _sync, _wall, releases = _run(events, max_t=12.0)
    assert len(releases) == 2
    for _w, ev, present_t in releases:
        assert present_t >= ev["t"] - 1e-9, (ev, present_t)


def test_next_line_waits_for_dwell_not_burst():
    """Beta11 released burst lines in one 50ms pump tick (61% of gaps
    <0.2 wall-s).  Sync must space routine lines by readable dwell."""
    _sync, _wall, releases = _run(_burst_stream(), max_t=40.0)
    assert len(releases) == 40                      # nothing dropped
    gaps = [b[0] - a[0] for a, b in zip(releases, releases[1:])]
    assert min(gaps) >= 0.15, min(gaps)
    # A never-ending burst at the real stream's median spacing cannot
    # have full 0.34s dwell + bounded lag + a non-frozen clock all at
    # once; equilibrium median is ~0.22 wall-s here vs beta11's
    # same-tick bursts.  On the real (bursty, then quiet) stream the
    # measured median gap is 0.35 wall-s (qa_beta12_laneA).
    assert statistics.median(gaps) >= 0.2, statistics.median(gaps)
    assert sum(1 for g in gaps if g < 0.2) / len(gaps) < 0.1


def test_highlight_preempts_dwell_then_imposes_its_own():
    events = [{"t": 1.0, "type": "pass"}, {"t": 1.2, "type": "pass"},
              {"t": 1.45, "type": "goal"}, {"t": 1.8, "type": "pass"},
              {"t": 2.1, "type": "faceoff"}]
    _sync, _wall, releases = _run(events, max_t=20.0)
    by_type = [(ev["type"], w) for w, ev, _pt in releases]
    assert [t for t, _w in by_type] == \
        ["pass", "pass", "goal", "pass", "faceoff"]
    goal_wall = by_type[2][1]
    # Line after a goal waits out the goal dwell (1.6s, adaptively
    # shrunk only if a queue built -- here at most a little).
    assert by_type[3][1] - goal_wall >= 0.8, by_type


def test_dead_gap_fast_forwards_and_dense_action_slows():
    sync = PresentationSync()
    sync.set_events([{"t": 60.0, "type": "faceoff"}])
    sync.advance(1.0 / 60.0, speed=1.0)
    assert sync.rate > PRESENT_BASE_RATE * 1.5, sync.rate   # dead gap
    sync2 = PresentationSync()
    sync2.set_events(_burst_stream())
    for _ in range(600):                                    # into burst
        sync2.advance(1.0 / 60.0, speed=1.0)
        if sync2.present_t > 12.0:
            break
    assert sync2.rate < PRESENT_BASE_RATE, sync2.rate       # dense: slow
    assert sync2.rate >= 1.0                                # never freeze


def test_speed_options_scale_clock_and_dwell_together():
    walls = {}
    for speed in (0.5, 1.0, 2.0, 4.0):
        events = _burst_stream(20) + [{"t": 120.0, "type": "game_end"}]
        _s, wall, releases = _run(events, speed=speed, max_t=120.0)
        assert len(releases) == 21
        walls[speed] = wall
    assert walls[0.5] > walls[1.0] > walls[2.0] > walls[4.0], walls
    # Roughly proportional (time-warp shape preserved at every speed).
    assert 1.6 < walls[1.0] / walls[2.0] < 2.5, walls
    assert 1.6 < walls[0.5] / walls[1.0] < 2.5, walls


def test_commentary_lag_is_bounded_in_burst():
    """Dwell must not turn into commentary describing ancient play:
    lag behind the presentation clock stays a few game-seconds."""
    _s, _w, releases = _run(_burst_stream(80), max_t=80.0)
    lags = [pt - ev["t"] for _w, ev, pt in releases]
    assert statistics.median(lags) < 2.0, statistics.median(lags)
    assert max(lags) < 6.0, max(lags)


def test_visual_durations_match_flight_family():
    assert visual_duration_game_s({"type": "pass"}) < \
        visual_duration_game_s({"type": "goal"})
    assert visual_duration_game_s({"type": "shot"}) < 0.6
    assert visual_duration_game_s({"type": "unknown"}) > 0


def test_speed_calibration_is_real_hockey_in_game_time():
    """Rink is 200 ft.  Beta11 caps were ~half real speed (cruise
    13 ft/game-s ~9 mph, shot 72 ~49 mph) under a 6x clock."""
    e = VisualizerEngine
    assert 20.0 <= e.MAX_SPEED <= 28.0          # cruise ft/game-s
    assert 30.0 <= e.BURST_SPEED <= 38.0        # burst ~23 mph
    assert e.PUCK_SPEED_CAPS["pass"] >= 55.0
    assert e.PUCK_SPEED_CAPS["shot"] >= 100.0   # ~80 mph shot
    assert e.ACCEL >= 35.0
    # Wall-clock check at 1x base rate: a bursting skater crosses the
    # rink in a believable few wall-seconds, not slow motion, and a
    # shot is a snap, not a glide.
    assert 200.0 / (e.BURST_SPEED * PRESENT_BASE_RATE) < 2.0
    assert 60.0 / (e.PUCK_SPEED_CAPS["shot"] * PRESENT_BASE_RATE) < 0.2


def test_median_skater_speed_not_slow_motion_creep():
    """Synthetic stream through the real engine: median on-ice skater
    speed must clear the beta11 creep (~2 ft/game-s measured on a real
    GameSim stream; synthetic stream is sparser, so bar is lower)."""
    from qa_visualizer_engine import build_events, PLAYERS, HOME, AWAY
    eng = VisualizerEngine(HOME, AWAY)
    for side, ids in (("home", range(1, 9)), ("away", range(11, 18))):
        for pid in ids:
            if pid in PLAYERS:
                eng.register_player(PLAYERS[pid], side=side)
    for ev in build_events():
        eng.feed(ev)
    speeds = []
    for step in range(60, 300):
        eng.playhead = step * 0.1
        fr = eng.playback_frame()
        speeds += [p.speed for p in fr.players
                   if p.on_ice and p.role != "G"]
    assert speeds
    med = statistics.median(speeds)
    assert med > 1.2, med
    # And men actually reach skating speed sometimes.
    speeds.sort()
    assert speeds[int(0.9 * len(speeds))] > 8.0
