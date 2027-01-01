"""Beta13 lane A: goal atomicity, one-ledger renderers, dwell/clock
separation, pass variety, clock-rate trade.

Beta12 footage slip: scorebug showed BOS 1-0 ~2 wall-s before the
GOAL line (snapshot score vs commentary queue = two ledgers), and
centre text read "pass." for ~10 wall-s (537/537 identical pass
lines on the seed-7 stream).  Plain asserts, pytest-compatible.
"""
import statistics

from visualizer_engine import PresentationSync, PRESENT_BASE_RATE


def _run(events, speed=1.0, dwell_speed=None, max_wall=3600.0):
    sync = PresentationSync()
    sync.set_events(events)
    wall = 0.0
    releases = []
    while wall < max_wall:
        present_t, released = sync.advance(
            1.0 / 60.0, speed=speed, dwell_speed=dwell_speed)
        wall += 1.0 / 60.0
        releases.extend((wall, ev, present_t) for ev in released)
        if sync.pending_count == 0:
            break
    return sync, wall, releases


def test_goal_flushes_stale_queue_atomically():
    """Routine lines queued ahead of a due goal release in the SAME
    advance() call as the goal -- text/score/shots/banner one
    transaction, goal delay after visual start ~0 (beta12: p50
    0.60 / max 1.70 wall-s on the real stream)."""
    events = [{"t": 1.0 + i * 0.3, "type": "pass",
               "home_score": 0, "away_score": 0} for i in range(6)]
    events.append({"t": 2.9, "type": "goal",
                   "home_score": 1, "away_score": 0})
    events.append({"t": 4.0, "type": "faceoff",
                   "home_score": 1, "away_score": 0})
    sync = PresentationSync()
    sync.set_events(events)
    goal_tick = None
    wall = 0.0
    for _ in range(60 * 30):
        present_t, released = sync.advance(1.0 / 60.0, speed=1.0)
        wall += 1.0 / 60.0
        types = [ev["type"] for ev in released]
        if "goal" in types:
            goal_tick = (wall, present_t, types)
            # Ledger score flips in the goal's own tick, not before.
            assert sync.ledger_score == {"home": 1, "away": 0}
            assert sync.ledger_last["type"] == "goal"
            break
        # Before the goal tick the presented score must not lead.
        assert sync.ledger_score == {"home": 0, "away": 0}
    assert goal_tick is not None
    _wall, present_t, types = goal_tick
    # Released the tick the clock reached the goal visual (one frame
    # of clock travel at most), with any stale passes flushed ahead
    # of it in the same call, in order, nothing dropped.
    assert present_t - 2.9 < 0.25, present_t
    assert types[-1] == "goal"
    assert sync.released_count == 7


def test_ledger_score_never_leads_released_line():
    events = [{"t": 1.0, "type": "shot", "home_score": 0,
               "away_score": 0},
              {"t": 2.0, "type": "goal", "home_score": 0,
               "away_score": 1},
              {"t": 3.0, "type": "pass", "home_score": 0,
               "away_score": 1}]
    sync, _wall, releases = _run(events)
    assert [ev["type"] for _w, ev, _pt in releases] == \
        ["shot", "goal", "pass"]
    assert sync.ledger_score == {"home": 0, "away": 1}
    assert sync.ledger_last["type"] == "pass"


def test_dwell_does_not_inherit_slowmo_factor():
    """Clock speed 0.22x (goal slow-mo) with dwell_speed 1.0: the
    next routine line waits ~pass dwell, not dwell/0.22."""
    events = [{"t": 0.5, "type": "pass"}, {"t": 0.8, "type": "pass"},
              {"t": 1.1, "type": "pass"}]
    _s, _w, releases = _run(events, speed=0.22, dwell_speed=1.0)
    gaps = [b[0] - a[0] for a, b in zip(releases, releases[1:])]
    assert gaps and max(gaps) < 1.0, gaps


def test_legibility_floor_at_fastest_speed():
    """At 4x a goal line stays newest >=0.8 wall-s before a routine
    line replaces it (beta12: 1.6/4 = 0.4).  Clock keeps running --
    dwell is on events, it never lies to the clock."""
    events = [{"t": 1.0, "type": "goal", "home_score": 1,
               "away_score": 0},
              {"t": 1.3, "type": "faceoff", "home_score": 1,
               "away_score": 0}]
    sync, _wall, releases = _run(events, speed=4.0)
    assert [ev["type"] for _w, ev, _pt in releases] == \
        ["goal", "faceoff"]
    assert releases[1][0] - releases[0][0] >= 0.75, releases
    # Clock advanced through the dwell (not frozen to protect text).
    assert releases[1][2] > releases[0][2] + 5.0, releases


def test_clock_never_freezes_or_rewinds_under_queue():
    events = [{"t": 1.0 + i * 0.2, "type": "pass"} for i in range(60)]
    sync = PresentationSync()
    sync.set_events(events)
    prev = 0.0
    for _ in range(60 * 20):
        present_t, _rel = sync.advance(1.0 / 60.0, speed=1.0)
        assert present_t > prev          # strictly advancing
        assert sync.rate >= 1.6 - 1e-9   # floor, never a freeze
        prev = present_t
        if sync.pending_count == 0:
            break
    assert sync.pending_count == 0       # nothing dropped


def test_clock_rate_trade_constants():
    # Caleb's beta15 pacing call set 5.0 (test_beta14_visualizer pins
    # the same band). Still short of 5.2, where lag p95 blew out.
    assert 4.8 <= PRESENT_BASE_RATE < 5.2


def test_pass_and_save_text_varied_and_named():
    """Pure renderer: same event -> same text; pass uses enriched
    commentary / named fallback; save reads goalie= (beta12 read
    goaltender= and printed Unknown for every save)."""
    from native_ui.screens.watch import _event_text, _plain_no_clock

    class P:
        def __init__(self, n):
            self.full_name = n
    ev = {"type": "pass", "period": 1, "clock": 900,
          "commentary": "Crisp puck movement -- A to B."}
    text1 = _plain_no_clock(_event_text(ev)[0])
    text2 = _plain_no_clock(_event_text(dict(ev))[0])
    assert text1 == text2 == "Crisp puck movement -- A to B."
    fallback = {"type": "pass", "period": 1, "clock": 900,
                "passer": P("Alpha One"), "receiver": P("Beta Two"),
                "completed": True}
    assert _plain_no_clock(_event_text(fallback)[0]) == \
        "Alpha One to Beta Two."
    picked = {"type": "pass", "period": 1, "clock": 900,
              "passer": P("Alpha One"), "receiver": P("Beta Two"),
              "completed": False, "interceptor": P("Gamma Three")}
    assert "Gamma Three" in _plain_no_clock(_event_text(picked)[0])
    save = {"type": "save", "period": 1, "clock": 900,
            "goalie": P("Felix Bell")}
    assert _plain_no_clock(_event_text(save)[0]) == "Save — Felix Bell."
    battle = {"type": "battle", "period": 1, "clock": 900,
              "player_a": P("Alpha One"), "player_b": P("Beta Two"),
              "winner": P("Beta Two")}
    assert "Beta Two" in _plain_no_clock(_event_text(battle)[0])


def test_burst_gaps_stay_readable_with_flush():
    """Flush must not reintroduce beta11 burst release for routine
    play: dense pass burst gaps stay spaced (flush only fires when
    a highlight is due)."""
    events = [{"t": 10.0 + i * 0.33, "type": "pass"}
              for i in range(40)]
    _s, _w, releases = _run(events)
    gaps = [b[0] - a[0] for a, b in zip(releases, releases[1:])]
    assert len(releases) == 40
    assert statistics.median(gaps) >= 0.2, statistics.median(gaps)
    assert sum(1 for g in gaps if g < 0.2) / len(gaps) < 0.1
