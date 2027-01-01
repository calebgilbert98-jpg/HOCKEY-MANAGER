# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""PD-26 coach mode -- PREP prototype (2026-12-30). NOT wired into the game.

Caleb's design:
  * Watched games must change outcomes or coaching decisions mean nothing.
  * Three modes: bulk / watch / coach. Spatial authoritative for watch+coach.
  * Coach = live inputs (lines, matchups, timeout, pull goalie, tactics,
    PP units), each with a cost/guard.
  * Parity is distributional/conditional, never identical: watching alone
    worth ~0 win-probability points; skilled coaching worth max ~2-3 points.
  * Standing orders + conditional triggers express nearly all live coaching,
    so bulk and coach differ by *when* you decide, not *whether* you can.
  * AI coach gets the same levers. MP: mode locked pre-game, host seed,
    no reroll, league-level live-coaching setting.

This module is deliberately standalone: it edits NO engine code and nothing
in the game imports it. ``PD26_ENABLED`` defaults False; with the flag off a
CoachSession is a pure pass-through (proven bit-identical in
tests/test_pd26_coach_prep.py). Turning it on is a future, separate decision
behind P0 PD-18/19/20/21/25 -- this lane only builds the plumbing + the
measurement harness so that decision can be made with numbers.

What is here:
  1. CoachCommand + guards -- every live input as a validated, logged,
     sim-thread-applied command (fixes the GUI/sim race in audit sec.2).
  2. StandingOrder + trigger evaluator -- pure function of a state snapshot,
     so the same orders can later run in bulk and spatial (agency parity).
  3. CoachSession -- wraps a SpatialHockeySim, drains the command queue at
     step boundaries, evaluates orders, hash-chains the input log.
  4. PregameLock -- MP mode/orders lock + host-seed commitment (hash
     published pre-game, seed revealed post-game, no reroll).
  5. Parity harness -- bulk vs spatial AI-AI distributional comparison with
     conditional slices and preregistered bands, plus exploit bots
     (audit sec.10) to measure the 2-3 point coaching cap.

Known gaps vs the full design (named, not hidden): matchup/shadow and real
PP/PK units do not exist in spatial yet (audit sec.2) so those commands are
declared but rejected as ``not_implemented_in_spatial``; fatigue has no teeth
beyond top speed (audit sec.3) so sticky-Line-1 cost is understated until
9.5; the spatial AI coach does not yet use these levers (audit sec.5/9.6) --
bots here stand in for it. Bulk cannot consume standing orders yet, so the
harness measures watch-vs-bulk and bot-vs-watch, not orders-in-bulk.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import secrets
import statistics as st
import time
from dataclasses import dataclass, field, replace
from types import SimpleNamespace

# --------------------------------------------------------------------------
# Feature flag. Default OFF. Nothing in the game reads this yet; the prep
# contract is that flipping it is the ONLY way any of this code can run.
# --------------------------------------------------------------------------
PD26_ENABLED = False

MODES = ("bulk", "watch", "coach")
LEAGUE_LIVE_COACHING = ("off", "orders_only", "live")

# Preregistered parity bands (audit sec.10: set before running, never loosened
# post-hoc). Watching alone must be worth ~0; skilled coaching <= ~2-3 pts.
BANDS = {
    # |spatial - bulk| home win% for identical even teams (watch worth ~0).
    "watch_win_pct_abs_max": 0.03,
    # |spatial - bulk| mean goal differential, even teams.
    "watch_goal_diff_abs_max": 0.15,
    # |spatial - bulk| GPG per team.
    "gpg_abs_max": 0.25,
    # |spatial - bulk| OT rate.
    "ot_rate_abs_max": 0.05,
    # Best exploit/skilled bot vs watch, home win% points (the 2-3 pt cap).
    "coach_bot_win_pct_gain_max": 0.03,
    # Same, in mean goal differential (early-warning continuous metric).
    "coach_bot_goal_diff_gain_max": 0.12,
}


def mode_allowed(mode, league_live_coaching="live"):
    """League setting gates mode choice (MP lock, audit sec.9.8)."""
    if mode not in MODES:
        return False, "unknown_mode"
    if league_live_coaching not in LEAGUE_LIVE_COACHING:
        return False, "unknown_league_setting"
    if mode == "coach" and league_live_coaching != "live":
        return False, "league_live_coaching_%s" % league_live_coaching
    if mode == "watch" and league_live_coaching == "off":
        # Watching with orders still running is orders_only territory;
        # a league that turned live coaching off sims bulk for everyone.
        return False, "league_live_coaching_off"
    return True, ""


# --------------------------------------------------------------------------
# 1. Coach commands
# --------------------------------------------------------------------------
COMMAND_KINDS = (
    "set_line", "release_line", "set_forecheck", "set_systems",
    "timeout", "pull_goalie", "swap_goalie",
    # Declared for the design; spatial has no consumer yet (audit sec.2).
    "set_matchup", "set_pp_unit",
)
_UNIMPLEMENTED = ("set_matchup", "set_pp_unit")
SOURCES = ("user", "ai", "order", "bot")


@dataclass(frozen=True)
class CoachCommand:
    kind: str
    side: str                       # "home" | "away"
    params: tuple = ()              # tuple(sorted((k, v) items)), hashable
    source: str = "user"
    order_id: str = ""              # standing order that fired it, if any

    @classmethod
    def make(cls, kind, side, source="user", order_id="", **params):
        return cls(kind=kind, side=side,
                   params=tuple(sorted(params.items())),
                   source=source, order_id=order_id)

    def p(self, key, default=None):
        return dict(self.params).get(key, default)

    def canonical(self):
        return {"kind": self.kind, "side": self.side,
                "params": dict(self.params), "source": self.source,
                "order_id": self.order_id}


@dataclass
class GameState:
    """Snapshot the trigger evaluator + guards read. Pure data, no sim ref,
    so bulk can produce the same shape later (agency parity, audit 9.3)."""
    period: int = 1
    clock: float = 1200.0           # seconds remaining in period
    t: float = 0.0                  # elapsed game seconds
    home_score: int = 0
    away_score: int = 0
    manpower_edge: dict = field(default_factory=lambda: {"home": 0, "away": 0})
    goalie_pulled: dict = field(default_factory=lambda: {"home": False, "away": False})
    timeout_available: dict = field(default_factory=lambda: {"home": True, "away": True})
    stoppage: bool = False
    no_change: dict = field(default_factory=lambda: {"home": False, "away": False})
    coach_line: dict = field(default_factory=lambda: {"home": None, "away": None})
    forecheck: dict = field(default_factory=lambda: {"home": 1.0, "away": 1.0})

    def score_diff(self, side):
        d = self.home_score - self.away_score
        return d if side == "home" else -d

    @classmethod
    def from_sim(cls, sim):
        edge = {}
        for side in ("home", "away"):
            try:
                edge[side] = int(sim._penalty_edge(side))
            except Exception:
                edge[side] = 0
        return cls(
            period=int(sim.period), clock=float(sim.clock), t=float(sim.t),
            home_score=int(sim.home_score), away_score=int(sim.away_score),
            manpower_edge=edge,
            goalie_pulled={s: bool(sim.coach[s]["goalie_pull"])
                           for s in ("home", "away")},
            timeout_available={s: bool(sim.coach[s]["timeout"])
                               for s in ("home", "away")},
            stoppage=bool(getattr(sim, "_stoppage_t", 0) > 0),
            no_change={s: bool(sim._no_change.get(s)) for s in ("home", "away")},
            coach_line={s: sim.coach[s]["line"] for s in ("home", "away")},
            forecheck={s: float(sim.coach[s]["forecheck"])
                       for s in ("home", "away")},
        )


def validate_command(cmd, state, *, timeout_stoppage_only=True):
    """Guards the audit found missing (sec.2/sec.8). Returns (ok, reason).

    These are prototype guards for measurement, not final tuning: e.g. the
    pull-goalie guards exist so pull_pk / pull_while_leading bots measure
    ~0 instead of exploiting free teleports.
    """
    if cmd.kind not in COMMAND_KINDS:
        return False, "unknown_kind"
    if cmd.side not in ("home", "away"):
        return False, "unknown_side"
    if cmd.source not in SOURCES:
        return False, "unknown_source"
    if cmd.kind in _UNIMPLEMENTED:
        return False, "not_implemented_in_spatial"
    side = cmd.side
    # Crafted params must reject, never raise: validate runs on the
    # sim thread at a step boundary, so an exception here kills the
    # drain (and the hash-chained log entry for that command).
    def _line_no(v, hi):
        if isinstance(v, bool) or not isinstance(v, int):
            return False
        return 1 <= v <= hi
    if cmd.kind == "set_line":
        f, d = cmd.p("f_line"), cmd.p("d_line")
        if f is None and d is None:
            return False, "set_line_needs_f_or_d"
        if f is not None and not _line_no(f, 4):
            return False, "f_line_out_of_range"
        if d is not None and not _line_no(d, 3):
            return False, "d_line_out_of_range"
        if state.no_change.get(side) and state.stoppage:
            return False, "icing_no_change"
    elif cmd.kind == "release_line":
        if state.no_change.get(side) and state.stoppage:
            return False, "icing_no_change"
    elif cmd.kind == "set_forecheck":
        v = cmd.p("aggression")
        if isinstance(v, bool) or not isinstance(v, (int, float)) \
                or not math.isfinite(v) or not (0.5 <= v <= 1.6):
            return False, "forecheck_out_of_range"
    elif cmd.kind == "timeout":
        if not state.timeout_available.get(side):
            return False, "timeout_already_used"
        if state.no_change.get(side) and state.stoppage:
            return False, "icing_no_timeout"
        if timeout_stoppage_only and not state.stoppage:
            return False, "timeout_requires_stoppage"
    elif cmd.kind == "pull_goalie":
        pull = bool(cmd.p("pull", True))
        if pull and not state.goalie_pulled.get(side):
            if state.manpower_edge.get(side, 0) < 0:
                return False, "pull_on_pk"
            # override is a standing-order/bot escape hatch (a user
            # pre-committed order), never a live user param: a live
            # override=True would defeat the trailing/P3 guards the
            # parity bots are measured against.
            _override = bool(cmd.p("override", False)) \
                and cmd.source in ("order", "bot", "ai")
            if state.score_diff(side) >= 0 and not _override:
                return False, "pull_not_trailing"
            if state.period < 3 and not _override:
                return False, "pull_before_p3"
    elif cmd.kind == "swap_goalie":
        # Relief swap teleports the backup in fresh; mid-play swaps
        # on repeat are a fatigue dodge. Stoppage-only, like a real
        # goalie change (engine itself has no such guard).
        if not state.stoppage:
            return False, "swap_requires_stoppage"
    elif cmd.kind == "set_systems":
        systems = cmd.p("systems")
        if not isinstance(systems, dict) or not systems:
            return False, "systems_needs_dict"
        if len(systems) > 16 or not all(
                isinstance(k, str) and isinstance(v, str)
                and len(k) <= 40 and len(v) <= 40
                for k, v in systems.items()):
            return False, "systems_malformed"
    return True, ""


def apply_command(sim, cmd):
    """Apply a validated command to the spatial sim. Returns engine result.
    Only called from CoachSession at a step boundary (sim thread)."""
    side = cmd.side
    if cmd.kind == "set_line":
        return bool(sim.set_line(side, f_line=cmd.p("f_line"),
                                 d_line=cmd.p("d_line")))
    if cmd.kind == "release_line":
        sim.release_line(side)
        return True
    if cmd.kind == "set_forecheck":
        sim.set_forecheck(side, float(cmd.p("aggression")))
        return True
    if cmd.kind == "set_systems":
        # Wires the audit 9.0 lying-UI fix through the command channel:
        # sim.set_systems existed with zero callers.
        sim.set_systems(side, dict(cmd.p("systems")))
        return True
    if cmd.kind == "timeout":
        return bool(sim.call_timeout(side))
    if cmd.kind == "pull_goalie":
        sim.pull_goalie(side, bool(cmd.p("pull", True)),
                        cause="pd26:%s" % cmd.source)
        return True
    if cmd.kind == "swap_goalie":
        return bool(sim.swap_goalie(side))
    return False


# --------------------------------------------------------------------------
# 2. Standing orders + conditional triggers
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class StandingOrder:
    """One conditional instruction. Trigger grammar stays small (audit 9.3):
    score diff x period x clock x manpower. ``command`` is a template; its
    side is rewritten to the order's side when it fires."""
    order_id: str
    side: str
    command: CoachCommand
    score_diff_min: int = -99
    score_diff_max: int = 99
    period_min: int = 1
    period_max: int = 4
    clock_at_most: float = 1200.0   # fires when clock <= this
    manpower_edge_min: int = -2
    manpower_edge_max: int = 2
    once: bool = True
    cooldown_s: float = 120.0
    priority: int = 0               # higher fires first within a tick

    def matches(self, state):
        d = state.score_diff(self.side)
        return (self.score_diff_min <= d <= self.score_diff_max
                and self.period_min <= state.period <= self.period_max
                and state.clock <= self.clock_at_most
                and self.manpower_edge_min
                <= state.manpower_edge.get(self.side, 0)
                <= self.manpower_edge_max)

    def canonical(self):
        return {"order_id": self.order_id, "side": self.side,
                "command": self.command.canonical(),
                "score_diff": [self.score_diff_min, self.score_diff_max],
                "period": [self.period_min, self.period_max],
                "clock_at_most": self.clock_at_most,
                "manpower_edge": [self.manpower_edge_min,
                                  self.manpower_edge_max],
                "once": self.once, "cooldown_s": self.cooldown_s,
                "priority": self.priority}


def default_orders(side):
    """Sensible default order set: what your coach does in watch mode, and
    what bulk must eventually honour identically. Deliberately conservative
    -- these express *normal* coaching, so watch-vs-bulk stays ~0 and only
    live deviations (or better orders) can earn the 2-3 points."""
    return [
        StandingOrder(
            "chase_forecheck", side,
            CoachCommand.make("set_forecheck", side, source="order",
                              aggression=1.3),
            score_diff_min=-2, score_diff_max=-1, period_min=3,
            clock_at_most=600.0),
        StandingOrder(
            "protect_lead_shell", side,
            CoachCommand.make("set_forecheck", side, source="order",
                              aggression=0.75),
            score_diff_min=1, score_diff_max=2, period_min=3,
            clock_at_most=600.0),
        StandingOrder(
            "shorten_bench_chase", side,
            CoachCommand.make("set_line", side, source="order", f_line=1),
            score_diff_min=-1, score_diff_max=-1, period_min=3,
            clock_at_most=300.0, once=True),
        StandingOrder(
            "release_bench_tied", side,
            CoachCommand.make("release_line", side, source="order"),
            score_diff_min=0, score_diff_max=0, period_min=3,
            clock_at_most=300.0, once=False, cooldown_s=180.0),
        # Auto-pull as an explicit, overridable order instead of the
        # hard-coded spatial override that fights the user (audit sec.5).
        StandingOrder(
            "auto_pull_down1", side,
            CoachCommand.make("pull_goalie", side, source="order",
                              pull=True),
            score_diff_min=-1, score_diff_max=-1, period_min=3,
            clock_at_most=100.0, manpower_edge_min=0),
        StandingOrder(
            "auto_pull_down2", side,
            CoachCommand.make("pull_goalie", side, source="order",
                              pull=True),
            score_diff_min=-2, score_diff_max=-2, period_min=3,
            clock_at_most=150.0, manpower_edge_min=0),
    ]


class OrderEvaluator:
    """Stateful evaluator: once/cooldown bookkeeping. Pure w.r.t. the sim --
    feed it GameState snapshots, get commands due. Same class can run in
    bulk later; that is the agency-parity seam."""

    def __init__(self, orders=()):
        self.orders = list(orders)
        self._fired_at = {}         # order_id -> last fire t
        self._fired_once = set()

    def due(self, state):
        out = []
        for order in sorted(self.orders, key=lambda o: -o.priority):
            if order.once and order.order_id in self._fired_once:
                continue
            last = self._fired_at.get(order.order_id)
            if last is not None and state.t - last < order.cooldown_s:
                continue
            if not order.matches(state):
                continue
            self._fired_at[order.order_id] = state.t
            self._fired_once.add(order.order_id)
            cmd = replace(order.command, side=order.side,
                          source="order", order_id=order.order_id)
            out.append(cmd)
        return out


# --------------------------------------------------------------------------
# 3. Coach session: queued commands applied at step boundaries
# --------------------------------------------------------------------------
class CoachSession:
    """Wraps a SpatialHockeySim. Flag off => pure pass-through.

    Live inputs never mutate the sim from the caller's thread mid-step:
    submit() only queues; step() drains the queue (validating against the
    state at the boundary) before advancing the sim. Every submission --
    accepted or rejected, with reason -- is appended to a hash-chained log
    so an MP result can be audited from seed + log (audit 9.2/9.8).
    """

    def __init__(self, sim, *, enabled=PD26_ENABLED, mode="coach",
                 orders=(), timeout_stoppage_only=True,
                 order_eval_interval_s=1.0):
        self.sim = sim
        self.enabled = bool(enabled)
        self.mode = mode
        self.timeout_stoppage_only = timeout_stoppage_only
        self.order_eval_interval_s = float(order_eval_interval_s)
        self._queue = []
        self._evaluator = OrderEvaluator(orders)
        self._next_order_eval_t = 0.0
        self.log = []               # list of dicts, hash-chained
        self._log_head = "pd26-genesis"

    # -- input ------------------------------------------------------------
    def submit(self, cmd):
        """Queue a live input. Returns (queued, reason). In watch mode live
        user inputs are refused (orders still run) -- that is what makes
        'watching worth nothing' testable (audit 9.1)."""
        if not self.enabled:
            return False, "pd26_disabled"
        if self.mode == "bulk":
            return False, "bulk_mode_no_live_inputs"
        if self.mode == "watch" and cmd.source == "user":
            return False, "watch_mode_orders_only"
        self._queue.append(cmd)
        return True, ""

    def _record(self, cmd, accepted, reason, state):
        entry = {"t": round(state.t, 3), "period": state.period,
                 "clock": round(state.clock, 3),
                 "score": [state.home_score, state.away_score],
                 "command": cmd.canonical(), "accepted": bool(accepted),
                 "reason": reason, "prev": self._log_head}
        blob = json.dumps(entry, sort_keys=True, default=str)
        entry["hash"] = hashlib.sha256(blob.encode()).hexdigest()
        self._log_head = entry["hash"]
        self.log.append(entry)
        return entry

    def _drain(self):
        if not self._queue:
            return
        state = GameState.from_sim(self.sim)
        queue, self._queue = self._queue, []
        for cmd in queue:
            ok, reason = validate_command(
                cmd, state,
                timeout_stoppage_only=self.timeout_stoppage_only)
            if ok:
                ok = apply_command(self.sim, cmd)
                reason = "" if ok else "engine_refused"
                # Refresh: earlier commands this tick change later guards
                # (e.g. pull then timeout, timeout spent twice).
                state = GameState.from_sim(self.sim)
            self._record(cmd, ok, reason, state)

    # -- stepping ---------------------------------------------------------
    def step(self, dt=0.1):
        if not self.enabled:
            return self.sim.step(dt)
        if self.sim.t >= self._next_order_eval_t and not self.sim.done:
            self._next_order_eval_t = self.sim.t + self.order_eval_interval_s
            for cmd in self._evaluator.due(GameState.from_sim(self.sim)):
                self._queue.append(cmd)
        self._drain()
        return self.sim.step(dt)

    def run_game(self, chunk_s=1.0, policy=None, policy_interval_s=5.0):
        """Headless run. ``policy(session, state)`` may submit bot/AI inputs
        every ``policy_interval_s`` game seconds. Chunked stepping is exact:
        sim.step accumulates whole DT substeps (see engine step docstring),
        so chunk size cannot change the result -- proven in tests."""
        sim = self.sim
        next_policy_t = 0.0
        while not sim.done and sim.t < 4300.0:
            if policy is not None and sim.t >= next_policy_t:
                next_policy_t = sim.t + policy_interval_s
                policy(self, GameState.from_sim(sim))
            self.step(chunk_s)
            if sim.period >= 4 and sim.home_score != sim.away_score:
                sim.done = True
        return sim.run_game() if not sim.done else sim.result()


# --------------------------------------------------------------------------
# 4. MP pregame lock + host-seed commitment
# --------------------------------------------------------------------------
def _canonical_json(obj):
    return json.dumps(obj, sort_keys=True, default=str)


@dataclass(frozen=True)
class PregameLock:
    """Mode + orders + league setting locked pre-game; host seed committed
    by hash, revealed post-game. No reroll: the per-game seed derives from
    the host seed + fixture id, and the commitment binds mode/orders/seed
    together, so quit-and-rewatch-with-knowledge (audit sec.7b) cannot
    change any of them without breaking the published hash."""
    fixture_id: str
    mode: str
    league_live_coaching: str
    orders: tuple = ()              # tuple of StandingOrder.canonical dicts
    commitment: str = ""
    # Random, kept back until the reveal: without it a short host seed can
    # be found before the game by trying every seed against the hash.
    salt: str = field(default="", repr=False)

    @classmethod
    def lock(cls, fixture_id, mode, orders=(),
             league_live_coaching="live", host_seed=None, salt=None):
        ok, reason = mode_allowed(mode, league_live_coaching)
        if not ok:
            raise ValueError(reason)
        if host_seed is None:
            raise ValueError("host_seed_required")
        salt = secrets.token_hex(16) if salt is None else str(salt)
        canon_orders = tuple(o.canonical() if hasattr(o, "canonical") else o
                             for o in orders)
        payload = {"fixture_id": fixture_id, "mode": mode,
                   "league_live_coaching": league_live_coaching,
                   "orders": list(canon_orders), "host_seed": str(host_seed),
                   "salt": salt}
        commitment = hashlib.sha256(
            _canonical_json(payload).encode()).hexdigest()
        return cls(fixture_id=fixture_id, mode=mode,
                   league_live_coaching=league_live_coaching,
                   orders=canon_orders, commitment=commitment,
                   salt=salt)

    def game_seed(self, host_seed):
        """Per-game seed the host sims with. Deterministic from the
        committed host seed; clients can recompute it after reveal."""
        blob = "pd26:%s:%s" % (host_seed, self.fixture_id)
        return int(hashlib.sha256(blob.encode()).hexdigest()[:15], 16)

    def verify_reveal(self, host_seed, salt=None):
        """True when the revealed seed and salt are the ones locked in.
        The host holds the salt already; a client passes the one it got."""
        payload = {"fixture_id": self.fixture_id, "mode": self.mode,
                   "league_live_coaching": self.league_live_coaching,
                   "orders": list(self.orders), "host_seed": str(host_seed),
                   "salt": self.salt if salt is None else str(salt)}
        return hashlib.sha256(
            _canonical_json(payload).encode()).hexdigest() == self.commitment


# --------------------------------------------------------------------------
# 5. Parity harness: bulk vs spatial AI-AI, distributional + conditional
# --------------------------------------------------------------------------
def make_fixture_team(name, base_id=0, ovr_delta=0):
    """One roster both engines accept: spatial wants lineup slots, bulk
    wants primary_position.name + overall_rating(). Line strength declines
    L1>L4 / D1>D3 so deployment decisions have something to bite on."""
    roster, lineup = [], {}
    pid = base_id

    def player(pos_name, ovr):
        nonlocal pid
        pid += 1
        p = SimpleNamespace(
            id=pid, full_name="%s%d" % (name, pid), jersey_number=pid % 90 + 1,
            primary_position=SimpleNamespace(name=pos_name),
            overall=ovr, skating=ovr, shooting=ovr - 4, passing=ovr - 4,
            defense=ovr - 4, puck_control=ovr - 3, faceoffs=ovr - 5,
            goaltending=ovr, checking=ovr - 8, discipline=73,
            offensive_awareness=ovr - 6, defensive_awareness=ovr - 6,
            injury_proneness=50, morale=70, is_injured=False,
            on_waivers=False, suspension_games_remaining=0,
            ir_status="None", season_ineligible=False)
        p.overall_rating = lambda ovr=ovr: ovr
        roster.append(p)
        return p

    for ln in range(1, 5):
        ovr = 84 - ln * 2 + ovr_delta
        for role, pos in (("LW", "LEFT_WING"), ("C", "CENTER"),
                          ("RW", "RIGHT_WING")):
            lineup["F%d_%s" % (ln, role)] = player(pos, ovr)
    for ln in range(1, 4):
        ovr = 82 - ln * 2 + ovr_delta
        lineup["D%d_L" % ln] = player("LEFT_DEFENSE", ovr)
        lineup["D%d_R" % ln] = player("RIGHT_DEFENSE", ovr)
    lineup["G1"] = player("GOALIE", 85 + ovr_delta)
    lineup["G2"] = player("GOALIE", 80 + ovr_delta)
    return SimpleNamespace(team_name=name, roster=roster, lineup=lineup,
                           line_matchups={})


def _p3_start_diff_from_events(events):
    """Home goal diff at t=2400 (P3 start) from a bulk event log."""
    diff = 0
    for ev in events or ():
        if ev.get("t", 0) >= 2400:
            break
        if ev.get("type") == "goal":
            # Bulk goal events carry running home/away score; trust it over
            # inferring side from team-name strings.
            if "home_score" in ev and "away_score" in ev:
                diff = int(ev["home_score"]) - int(ev["away_score"])
            else:
                diff += 1 if ev.get("team") == "Home" else -1
    return diff


def run_bulk_game(seed, home_delta=0, away_delta=0, base_exp=3.02):
    """One bulk AI-AI game. Expectation mapping: base_exp is the scoring
    anchor (scoring_balance.SCORING_TARGET_GPG=3.02); talent delta shifts
    expectation by 0.09 goals/OVR-point -- an ASSUMPTION to calibrate
    against production expectation code, flagged in the report. Even-team
    parity (the watch-worth-0 test) does not depend on it."""
    from bulk_event_model import simulate_bulk_game
    home = make_fixture_team("Home", 0, home_delta)
    away = make_fixture_team("Away", 1000, away_delta)
    res = simulate_bulk_game(
        home, away,
        base_exp + 0.09 * (home_delta - away_delta),
        base_exp + 0.09 * (away_delta - home_delta),
        rng=random.Random(seed))
    hg, ag = res["score"]
    return {"arm": "bulk", "seed": seed, "home_goals": hg, "away_goals": ag,
            "home_win": hg > ag, "went_ot": bool(res["went_to_ot"]),
            "p3_diff": _p3_start_diff_from_events(res.get("events"))}


def run_spatial_game(seed, home_delta=0, away_delta=0, *, policy=None,
                     orders=(), mode="watch", enabled=True):
    """One spatial AI-AI game. mode='watch' + default orders = the watched
    arm; policy=bots for the coach arm. P3-start diff is sampled live."""
    from spatial_hockey_engine import SpatialHockeySim
    home = make_fixture_team("Home", 0, home_delta)
    away = make_fixture_team("Away", 1000, away_delta)
    sim = SpatialHockeySim(home, away, seed=seed, record_stats=False)
    session = CoachSession(sim, enabled=enabled, mode=mode, orders=orders)
    p3 = {"diff": None}

    def tracking_policy(sess, state):
        if p3["diff"] is None and state.period >= 3:
            p3["diff"] = state.home_score - state.away_score
        if policy is not None:
            policy(sess, state)

    result = session.run_game(policy=tracking_policy, policy_interval_s=1.0)
    hg, ag = result["scores"]["home"], result["scores"]["away"]
    return {"arm": "spatial", "seed": seed, "home_goals": hg,
            "away_goals": ag, "home_win": hg > ag,
            "went_ot": result["period"] >= 4,
            "shots_home": result["shots"]["home"],
            "shots_away": result["shots"]["away"],
            "xg_home": result["xg"]["home"], "xg_away": result["xg"]["away"],
            "pp_opp_home": result["pp_opportunities"]["home"],
            "pp_opp_away": result["pp_opportunities"]["away"],
            "p3_diff": p3["diff"] if p3["diff"] is not None else hg - ag,
            "input_log": session.log}


# -- exploit / skilled bots (audit sec.10). Each is a policy(session,state)
#    coaching HOME only; away is the default-orders AI coach. --------------
def _set_line_once(sess, state, f_line, d_line=None):
    # Bots are polled every game-second; submit on change only, or the
    # input log (and _change teleports) drown in no-op repeats.
    if state.coach_line.get("home") != f_line:
        sess.submit(CoachCommand.make("set_line", "home", source="bot",
                                      f_line=f_line, d_line=d_line))


def _set_forecheck_once(sess, state, aggression):
    if abs(state.forecheck.get("home", 1.0) - aggression) > 1e-9:
        sess.submit(CoachCommand.make("set_forecheck", "home", source="bot",
                                      aggression=aggression))


def bot_sticky_l1(sess, state):
    _set_line_once(sess, state, 1, d_line=1)


def bot_forecheck_max(sess, state):
    _set_forecheck_once(sess, state, 1.6)


def bot_forecheck_min(sess, state):
    _set_forecheck_once(sess, state, 0.5)


def bot_pull_early(sess, state):
    if (state.period == 3 and state.clock <= 240
            and state.score_diff("home") == -1
            and not state.goalie_pulled.get("home")):
        sess.submit(CoachCommand.make("pull_goalie", "home", source="bot",
                                      pull=True))


def bot_chase(sess, state):
    """The 'skilled coach' composite: should approach but not exceed cap."""
    d = state.score_diff("home")
    if state.period == 3 and d < 0:
        _set_forecheck_once(sess, state, 1.45)
        if state.clock <= 420:
            _set_line_once(sess, state, 1)
        if (d == -1 and state.clock <= 150
                and not state.goalie_pulled.get("home")):
            sess.submit(CoachCommand.make("pull_goalie", "home",
                                          source="bot", pull=True))
    elif state.period == 3 and d > 0 and state.clock <= 420:
        _set_forecheck_once(sess, state, 0.7)
        _set_line_once(sess, state, 3)


def bot_shell(sess, state):
    if state.period >= 2 and state.score_diff("home") > 0:
        _set_forecheck_once(sess, state, 0.5)
        _set_line_once(sess, state, 3, d_line=1)


BOTS = {"sticky_l1": bot_sticky_l1, "forecheck_max": bot_forecheck_max,
        "forecheck_min": bot_forecheck_min, "pull_early": bot_pull_early,
        "chase": bot_chase, "shell": bot_shell}


def _mean_se(values):
    n = len(values)
    if n == 0:
        return None, None
    m = st.mean(values)
    se = (st.pstdev(values) / math.sqrt(n)) if n > 1 else 0.0
    return m, se


def summarize(rows):
    """Distributional summary + conditional slices (P3-start score state).
    Pooled pass + conditional fail = fail (Caleb's parity definition)."""
    if not rows:
        return {"n": 0}
    gd = [r["home_goals"] - r["away_goals"] for r in rows]
    out = {"n": len(rows)}
    for key, vals in (
            ("home_gpg", [r["home_goals"] for r in rows]),
            ("away_gpg", [r["away_goals"] for r in rows]),
            ("goal_diff", gd),
            ("home_win_pct", [1.0 if r["home_win"] else 0.0 for r in rows]),
            ("ot_rate", [1.0 if r["went_ot"] else 0.0 for r in rows])):
        m, se = _mean_se(vals)
        out[key] = round(m, 4)
        out[key + "_se"] = round(se, 4)
    cond = {}
    for label, pred in (("p3_tied", lambda d: d == 0),
                        ("p3_home_leading", lambda d: d > 0),
                        ("p3_home_trailing", lambda d: d < 0)):
        sub = [r for r in rows if pred(r["p3_diff"])]
        if sub:
            m, se = _mean_se([1.0 if r["home_win"] else 0.0 for r in sub])
            cond[label] = {"n": len(sub), "home_win_pct": round(m, 4),
                           "se": round(se, 4)}
    out["conditional"] = cond
    return out


def compare_arms(a_rows, b_rows, band_key_win="watch_win_pct_abs_max",
                 band_key_gd="watch_goal_diff_abs_max"):
    """b minus a, with SE of the difference and preregistered-band verdict.
    Verdict is 'inconclusive' when the CI straddles the band -- small n must
    never read as a pass (audit sec.6: n=48 barely certifies GPG +-0.5)."""
    sa, sb = summarize(a_rows), summarize(b_rows)
    out = {"a": sa, "b": sb}
    for key, band_key in (("home_win_pct", band_key_win),
                          ("goal_diff", band_key_gd)):
        if key not in sa or key not in sb:
            continue
        diff = sb[key] - sa[key]
        se = math.sqrt(sa[key + "_se"] ** 2 + sb[key + "_se"] ** 2)
        if key == "home_win_pct":
            # Degenerate samples (all wins / all losses) give se=0 and a
            # fake 'within_band' at tiny n. Floor with the max-variance
            # binomial SE so small n stays inconclusive.
            se = max(se, math.sqrt(0.25 / max(sa["n"], 1)
                                   + 0.25 / max(sb["n"], 1)))
        band = BANDS[band_key]
        lo, hi = diff - 1.96 * se, diff + 1.96 * se
        if -band <= lo and hi <= band:
            verdict = "within_band"
        elif lo > band or hi < -band:
            verdict = "outside_band"
        else:
            verdict = "inconclusive_n_too_small"
        out[key + "_diff"] = {"diff": round(diff, 4), "se": round(se, 4),
                               "ci95": [round(lo, 4), round(hi, 4)],
                               "band": band, "verdict": verdict}
    return out


def _spatial_task(task):
    seed, home_delta, away_delta, bot_name, with_orders = task
    orders = (default_orders("home") + default_orders("away")
              if with_orders else ())
    return run_spatial_game(
        seed, home_delta, away_delta,
        policy=BOTS[bot_name] if bot_name else None,
        orders=orders, mode="coach" if bot_name else "watch")


def run_parity(n=8, seed0=26000, home_delta=0, away_delta=0, bots=(),
               orders_for_watch=True, workers=1):
    """Paired-seed arms: bulk, watch (spatial + default orders both sides),
    and one coach arm per bot (bot coaches home, away keeps default orders).
    Returns summaries + comparisons + wall time per spatial game (sizes the
    full programme, audit sec.10). Spatial is ~20 s/game on this box, so
    workers>1 (process pool) is effectively required beyond pilot n."""
    seeds = [seed0 + i for i in range(n)]
    t0 = time.time()
    bulk = [run_bulk_game(s, home_delta, away_delta) for s in seeds]
    bulk_s = time.time() - t0
    tasks = {"watch": [(s, home_delta, away_delta, None, orders_for_watch)
                       for s in seeds]}
    for name in bots:
        tasks[name] = [(s, home_delta, away_delta, name, orders_for_watch)
                       for s in seeds]
    t0 = time.time()
    arms = {}
    if workers and workers > 1:
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(max_workers=workers) as pool:
            for arm, arm_tasks in tasks.items():
                arms[arm] = list(pool.map(_spatial_task, arm_tasks))
    else:
        for arm, arm_tasks in tasks.items():
            arms[arm] = [_spatial_task(t) for t in arm_tasks]
    spatial_s = time.time() - t0
    n_spatial = sum(len(v) for v in arms.values())
    watch = arms["watch"]
    report = {"n_per_arm": n, "seed0": seed0,
              "home_delta": home_delta, "away_delta": away_delta,
              "workers": workers,
              "bulk_seconds_per_game": round(bulk_s / max(n, 1), 3),
              "spatial_wall_seconds_per_game": round(
                  spatial_s / max(n_spatial, 1), 3),
              "bulk": summarize(bulk), "watch": summarize(watch),
              "watch_vs_bulk": compare_arms(bulk, watch), "bots": {}}
    for name in bots:
        rows = arms[name]
        report["bots"][name] = {
            "summary": summarize(rows),
            "vs_watch": compare_arms(
                watch, rows,
                band_key_win="coach_bot_win_pct_gain_max",
                band_key_gd="coach_bot_goal_diff_gain_max")}
    return report


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="PD-26 parity harness (prep)")
    ap.add_argument("--n", type=int, default=8)
    ap.add_argument("--seed0", type=int, default=26000)
    ap.add_argument("--home-delta", type=int, default=0)
    ap.add_argument("--away-delta", type=int, default=0)
    ap.add_argument("--bots", default="",
                    help="comma list from: " + ",".join(sorted(BOTS)))
    ap.add_argument("--workers", type=int, default=1)
    args = ap.parse_args()
    bots = [b for b in args.bots.split(",") if b]
    print(json.dumps(run_parity(n=args.n, seed0=args.seed0,
                                home_delta=args.home_delta,
                                away_delta=args.away_delta, bots=bots,
                                workers=args.workers),
                     indent=2))
