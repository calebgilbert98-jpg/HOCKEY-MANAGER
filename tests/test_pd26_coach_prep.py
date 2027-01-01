"""PD-26 coach prep: flag-off identity proof + plumbing/harness units.

The load-bearing test is test_flag_off_is_bit_identical: with PD26 off
(the default, and nothing in the game imports coach_pd26), a CoachSession
must not change the sim at all. Enabled-with-no-inputs must also match,
so the command channel itself is not a calibration change.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import coach_pd26 as pd26
from coach_pd26 import (CoachCommand, CoachSession, GameState, OrderEvaluator,
                        PregameLock, default_orders, mode_allowed,
                        validate_command)
from spatial_hockey_engine import SpatialHockeySim


def _sim(seed=26001):
    return SpatialHockeySim(pd26.make_fixture_team("Home", 0),
                            pd26.make_fixture_team("Away", 1000),
                            seed=seed, record_stats=False)


def _fingerprint(sim):
    return (sim.home_score, sim.away_score, sim.period, round(sim.clock, 6),
            dict(sim.shots), {k: round(v, 9) for k, v in sim.xg_for.items()},
            tuple((round(a.x, 6), round(a.y, 6), round(a.fatigue, 9),
                   a.on_ice) for a in sim.agents))


def test_flag_defaults_off_and_nothing_imports_it():
    assert pd26.PD26_ENABLED is False
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in (
            "tests", "archive", "node_modules", "build", "dist")
            and not d.startswith((".", "qa_", "__", "pyi_"))]
        for name in files:
            if name.endswith(".py") and name != "coach_pd26.py":
                with open(os.path.join(folder, name), encoding="utf-8",
                          errors="ignore") as fh:
                    assert "coach_pd26" not in fh.read(), name


def test_flag_off_is_bit_identical():
    plain = _sim()
    for _ in range(9000):            # 900 game-seconds at DT=0.1
        plain.step(0.1)
    wrapped_sim = _sim()
    session = CoachSession(wrapped_sim)          # enabled defaults to flag
    assert session.enabled is False
    ok, reason = session.submit(
        CoachCommand.make("set_line", "home", f_line=1))
    assert not ok and reason == "pd26_disabled"
    for _ in range(900):             # chunked 1.0s steps
        session.step(1.0)
    assert _fingerprint(plain) == _fingerprint(wrapped_sim)
    assert session.log == []


def test_enabled_no_inputs_is_bit_identical():
    plain = _sim(26002)
    for _ in range(6000):
        plain.step(0.1)
    wrapped_sim = _sim(26002)
    session = CoachSession(wrapped_sim, enabled=True, mode="coach")
    for _ in range(600):
        session.step(1.0)
    assert _fingerprint(plain) == _fingerprint(wrapped_sim)


def test_watch_mode_refuses_live_user_inputs_but_orders_run():
    sim = _sim(26003)
    session = CoachSession(sim, enabled=True, mode="watch",
                           orders=default_orders("home"))
    ok, reason = session.submit(
        CoachCommand.make("set_forecheck", "home", aggression=1.6))
    assert not ok and reason == "watch_mode_orders_only"
    # Force a chase state; the standing order must still fire in watch.
    sim.period, sim.clock, sim.home_score, sim.away_score = 3, 500.0, 1, 2
    session.step(0.1)
    fired = [e for e in session.log if e["accepted"]]
    assert any(e["command"]["order_id"] == "chase_forecheck"
               for e in fired), session.log
    assert sim.coach["home"]["forecheck"] == 1.3


def test_guards_close_audit_exploits():
    tied = GameState(period=3, clock=200.0, home_score=2, away_score=2)
    ok, why = validate_command(
        CoachCommand.make("pull_goalie", "home", pull=True), tied)
    assert not ok and why == "pull_not_trailing"
    pk = GameState(period=3, clock=200.0, home_score=1, away_score=2,
                   manpower_edge={"home": -1, "away": 1})
    ok, why = validate_command(
        CoachCommand.make("pull_goalie", "home", pull=True), pk)
    assert not ok and why == "pull_on_pk"
    ok, why = validate_command(
        CoachCommand.make("timeout", "home"),
        GameState(period=2, stoppage=False))
    assert not ok and why == "timeout_requires_stoppage"
    ok, _ = validate_command(CoachCommand.make("timeout", "home"),
                             GameState(period=2, stoppage=True))
    assert ok
    ok, why = validate_command(
        CoachCommand.make("set_matchup", "home", f_line=3, vs_f_line=1),
        GameState())
    assert not ok and why == "not_implemented_in_spatial"
    ok, why = validate_command(
        CoachCommand.make("set_forecheck", "home", aggression=2.0),
        GameState())
    assert not ok and why == "forecheck_out_of_range"


def test_command_applies_at_step_boundary_and_log_hash_chains():
    sim = _sim(26004)
    session = CoachSession(sim, enabled=True, mode="coach")
    assert session.submit(CoachCommand.make(
        "set_forecheck", "home", aggression=1.45))[0]
    assert sim.coach["home"]["forecheck"] == 1.0   # queued, not applied
    session.step(0.1)
    assert sim.coach["home"]["forecheck"] == 1.45
    assert len(session.log) == 1 and session.log[0]["accepted"]
    assert session.log[0]["prev"] == "pd26-genesis"
    session.submit(CoachCommand.make("pull_goalie", "home", pull=True))
    session.step(0.1)                              # tied/early: rejected
    assert session.log[1]["accepted"] is False
    assert session.log[1]["prev"] == session.log[0]["hash"]


def test_order_evaluator_once_and_cooldown():
    ev = OrderEvaluator(default_orders("home"))
    state = GameState(period=3, clock=90.0, t=3510.0,
                      home_score=1, away_score=2)
    due = ev.due(state)
    ids = {c.order_id for c in due}
    assert "auto_pull_down1" in ids and "chase_forecheck" in ids
    assert ev.due(state) == []                     # once + cooldown


def test_mode_lock_and_host_seed_commitment():
    assert mode_allowed("coach", "orders_only")[0] is False
    assert mode_allowed("watch", "orders_only")[0] is True
    assert mode_allowed("bulk", "off")[0] is True
    lock = PregameLock.lock("2026-12-30-BOS-EDM", "coach",
                            orders=default_orders("home"),
                            league_live_coaching="live", host_seed="s3cret")
    assert lock.verify_reveal("s3cret")
    assert not lock.verify_reveal("rerolled")
    assert lock.game_seed("s3cret") == lock.game_seed("s3cret")
    other = PregameLock.lock("2026-12-30-BOS-EDM", "watch",
                             orders=default_orders("home"),
                             league_live_coaching="live", host_seed="s3cret")
    assert other.commitment != lock.commitment     # mode is bound in


def test_harness_bulk_smoke_and_verdict_honesty():
    rows = [pd26.run_bulk_game(26100 + i) for i in range(6)]
    summary = pd26.summarize(rows)
    assert summary["n"] == 6 and 0 <= summary["home_win_pct"] <= 1
    assert set(summary["conditional"]) <= {
        "p3_tied", "p3_home_leading", "p3_home_trailing"}
    # Tiny n must never read as a parity pass.
    cmp_ = pd26.compare_arms(rows, rows)
    assert cmp_["home_win_pct_diff"]["verdict"] == "inconclusive_n_too_small"
