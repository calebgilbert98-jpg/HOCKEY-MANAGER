"""Structural pass 3 lane C guards (beta22 footage defects).

Repeat classes guarded:
- Degraded badge wired-but-inert for engine failures: badge polled
  safe_call's counter only, so 161-371 trade_engine ERROR lines per
  footage run never showed.  Guard: an ERROR log from an engine
  logger increments the same registry the badge renders; safe_call
  counts exactly once (no double via its own log line).
- Watch ledger irreconcilable: Sim-to-End skipped accounting
  non-highlight events and header shots double-counted attempts,
  while box/Three Stars read game_stats with wrong keys (G=0).
  Guard: accounting every event (fast-forward presentation may skip
  text, never accounting) makes header SOG == skater SOG sum ==
  goalie SA + empty-net, exactly; canonical stat keys read.
- RSS slope: seeded-pure gauss memo caps bound retention and are
  bit-identical across eviction.
"""
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))


# --- degraded registry -------------------------------------------------

def test_engine_error_log_reaches_badge_registry():
    from native_ui.degraded import (degraded_count, degraded_counts,
                                    install_degraded_handler,
                                    reset_degraded_counts)
    install_degraded_handler()
    install_degraded_handler()  # idempotent: one handler, one count
    reset_degraded_counts()
    logging.getLogger("trade_engine").error(
        "_perceived_ovr: belief failed for ?; using prior centre")
    assert degraded_count("trade_engine") == 1
    assert degraded_count() == 1
    assert degraded_counts() == {"trade_engine": 1}
    # WARNING is not degraded; only ERROR+ fallbacks surface.
    logging.getLogger("trade_engine").warning("routine")
    assert degraded_count() == 1
    reset_degraded_counts()


def test_safe_call_counts_once_not_twice():
    from native_ui.degraded import (degraded_count,
                                    install_degraded_handler,
                                    reset_degraded_counts)
    from native_ui.safe import safe_call
    install_degraded_handler()
    reset_degraded_counts()
    assert safe_call(lambda: 1 / 0, "fallback",
                     context="watch/box:game_stats") == "fallback"
    # Counted at the source; its ERROR log line must not recount.
    assert degraded_count() == 1
    assert degraded_count("watch/box:game_stats") == 1
    reset_degraded_counts()


def test_badge_refresh_renders_engine_errors():
    """TopBar.refresh_degraded logic against a stub badge (no Qt)."""
    from native_ui.degraded import (degraded_count, degraded_counts,
                                    install_degraded_handler,
                                    report_degraded,
                                    reset_degraded_counts)
    install_degraded_handler()
    reset_degraded_counts()
    logging.getLogger("trade_engine").error("belief failed")
    report_degraded("watch/ledger-reconcile")
    n = degraded_count()
    assert n == 2
    worst = sorted(degraded_counts().items(), key=lambda kv: -kv[1])
    assert {k for k, _ in worst} == {"trade_engine",
                                     "watch/ledger-reconcile"}
    reset_degraded_counts()


# --- watch ledger --------------------------------------------------------

HOME, AWAY = "Boston Bruins", "Buffalo Sabres"
HIGHLIGHTS = {"goal", "hit", "penalty", "fight", "milestone",
              "goalie_pulled", "icing", "offside", "penalty_shot"}


def _stream():
    """Attempt/outcome stream in spatial-engine semantics."""
    evs = []
    hs = aws = 0
    # home: 10 attempts -> 6 saves, 2 goals, 1 missed, 1 blocked
    for _ in range(6):
        evs += [{"type": "shot", "attacking_team": HOME},
                {"type": "save", "team": AWAY}]
    for _ in range(2):
        hs += 1
        evs += [{"type": "shot", "attacking_team": HOME},
                {"type": "goal", "scoring_team": HOME,
                 "home_score": hs, "away_score": aws}]
    evs += [{"type": "shot", "attacking_team": HOME},
            {"type": "missed_shot", "attacking_team": HOME},
            {"type": "shot", "attacking_team": HOME},
            {"type": "blocked_shot", "attacking_team": HOME}]
    # away: 5 attempts -> 3 saves, 1 empty-net goal, 1 missed
    for _ in range(3):
        evs += [{"type": "shot", "attacking_team": AWAY},
                {"type": "save", "team": HOME}]
    aws += 1
    evs += [{"type": "shot", "attacking_team": AWAY},
            {"type": "goal", "scoring_team": AWAY, "empty_net": True,
             "home_score": hs, "away_score": aws},
            {"type": "shot", "attacking_team": AWAY},
            {"type": "missed_shot", "attacking_team": AWAY},
            {"type": "game_end", "home_score": hs, "away_score": aws}]
    return evs


def test_ledger_sog_is_save_plus_goal_not_attempts():
    from native_ui.watch_ledger import WatchLedger
    led = WatchLedger(HOME, AWAY)
    for ev in _stream():
        led.account(ev)
    assert led.score == {"home": 2, "away": 1}
    assert led.shots == {"home": 8, "away": 4}       # SOG
    assert led.attempts == {"home": 10, "away": 5}
    assert led.empty_net_goals == {"home": 0, "away": 1}
    assert led.counts["goal"] == 3
    assert led.counts["shot"] == 15


def test_fast_forward_accounting_reconciles_exactly():
    """FF presents highlights only but accounts everything: the
    beta22 failure (header 16-8 vs SA 35/24) cannot recur."""
    from native_ui.watch_ledger import WatchLedger, reconcile
    led = WatchLedger(HOME, AWAY)
    presented = []
    for ev in _stream():
        led.account(ev)  # accounting: never skipped
        if ev["type"] in HIGHLIGHTS or ev["type"] == "game_end":
            presented.append(ev)  # presentation: highlights only
    assert len(presented) < len(_stream())
    game_stats = {
        "1": {"shots_on_goal": 8, "goals": 2, "assists": 1},
        "2": {"shots_on_goal": 4, "goals": 1, "assists": 0},
        "3": {"shots_against": 8, "saves": 6, "goals_against": 2},
        "4": {"shots_against": 3, "saves": 3, "goals_against": 0},
    }
    meta = {"1": {"team": 0}, "2": {"team": 1},
            "3": {"team": 1, "goalie": True},
            "4": {"team": 0, "goalie": True}}
    assert reconcile(led, game_stats, meta) == []


def test_reconcile_names_mismatch_instead_of_hiding_it():
    from native_ui.watch_ledger import WatchLedger, reconcile
    led = WatchLedger(HOME, AWAY)
    for ev in _stream():
        led.account(ev)
    bad = {"1": {"shots_on_goal": 99, "goals": 2},
           "3": {"shots_against": 35, "saves": 30}}
    meta = {"1": {"team": 0}, "3": {"team": 1, "goalie": True}}
    problems = reconcile(led, bad, meta)
    assert any("home SOG" in p for p in problems)
    assert any("away goalie SA" in p for p in problems)


def test_stat_line_reads_canonical_keys():
    from native_ui.watch_ledger import stat_line
    line = stat_line({"goals": 2, "assists": 3, "shots_on_goal": 7,
                      "faceoff_wins": 9, "faceoff_losses": 4,
                      "blocked_shots_by": 2, "hits": 5})
    assert line == {"g": 2, "a": 3, "sog": 7, "hits": 5, "blk": 2,
                    "fo_w": 9, "fo_l": 4, "saves": 0, "sa": 0,
                    "ga": 0}
    # Legacy keys still read when canonical absent.
    assert stat_line({"g": 1, "a": 1})["g"] == 1


def test_watch_screen_accounts_in_fast_forward_source():
    """Production-path guard: the pump's FF branch accounts."""
    path = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "native_ui", "screens",
        "watch.py")
    src = open(path, encoding="utf-8").read()
    ff = src.split("if self._fast_forward and not _is_highlight_ev(ev)")[1]
    ff = ff[:ff.index("continue")]
    assert "self._account_event(ev)" in ff
    assert "WatchLedger" in src and "_ledger_reconcile" in src


# --- retention caps ------------------------------------------------------

def test_gauss_cache_bounded_and_bit_identical():
    import scouting_profiles as sp
    assert sp._GAUSS_CACHE_MAX <= 65536
    for i in range(sp._GAUSS_CACHE_MAX + 5000):
        sp._ovr_gauss("guard-scout", str(i))
    assert len(sp._OVR_GAUSS) <= sp._GAUSS_CACHE_MAX
    # Evicted and retained keys both recompute bit-identically.
    for pid in ("0", "12345", str(sp._GAUSS_CACHE_MAX + 4999)):
        assert sp._ovr_gauss("guard-scout", pid) == \
            sp._seeded_gauss("belief-ovr-guard-scout-" + pid)


def test_real_spatial_stream_reconciles():
    """Full spatial game, FF accounting: ledger == game_stats.

    Pulled-goalie saves are the one known engine-side identity gap
    (save event, no SA booked); if this seed hits one, reconcile
    must name it -- assert no *other* mismatch class appears.
    """
    from spatial_hockey_engine import SpatialHockeySim
    from native_ui.watch_ledger import WatchLedger, reconcile

    class P:
        def __init__(self, i, pos, ovr=78):
            self.id = i; self.primary_position = pos
            self.full_name = "P%d" % i; self.overall = ovr
            self.skating = ovr; self.shooting = ovr
            self.defense = ovr; self.puck_control = ovr
            self.faceoffs = ovr; self.goaltending = ovr
            self.jersey_number = i % 90 + 1

    class T:
        def __init__(self, name, base):
            self.team_name = name; self.roster = []; self.lineup = {}
            i = base
            for ln in range(1, 5):
                for role in ("LW", "C", "RW"):
                    p = P(i, role, 84 - ln * 2); i += 1
                    self.roster.append(p)
                    self.lineup["F%d_%s" % (ln, role)] = p
            for ln in range(1, 4):
                for role, key in (("LD", "D%d_L" % ln),
                                  ("RD", "D%d_R" % ln)):
                    p = P(i, role, 82 - ln * 2); i += 1
                    self.roster.append(p); self.lineup[key] = p
            g = P(i, "G", 85); self.roster.append(g)
            self.lineup["G1"] = g

    sim = SpatialHockeySim(T("Home", 0), T("Away", 100), seed=11,
                           record_stats=False)
    events = []
    sim.pbp_listeners.append(events.append)
    sim.run_game()
    led = WatchLedger("Home", "Away")
    for ev in events:  # fast-forward: account all, present few
        led.account(ev)
    meta = {str(a.pid): {"team": 0 if a.side == "home" else 1,
                         "goalie": a.role == "G"}
            for a in sim.agents}
    problems = reconcile(led, sim.game_stats, meta,
                         went_to_shootout=sim.went_to_shootout)
    assert led.shots["home"] + led.shots["away"] >= 18
    assert problems == []
