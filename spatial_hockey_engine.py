"""Spatial authoritative hockey sim (beta17) -- clean-room EHM-framework model.

Architecture: space is the simulation. Agents hold roles/lanes, the puck
has possession/velocity, commentary/stats derive from spatial events.
No EHM code/assets/text copied; framework concepts only.

Beta17 (Lane A + Lane D positional integration):
- Steering targets come from positional_rules.plan_team (per-phase systems
  from tactics.team_tactics, F1/F2/F3 + coverage assignment by arrival,
  pinch/gap reads, goalie angle/depth/post, faceoff plans). The beta16
  anchor tables -- whose defensive phases were inverted (D at own blue
  line in DZ coverage, D at the far goal line on the forecheck) -- are
  deleted as a steering source; a corrected minimal fallback remains only
  if positional_rules is unavailable at packaging time.
- Carrier reads sampled from positional_rules carrier/breakout options:
  shoot/pass/carry plus dump-in, regroup, delay, chip/clear.
- Rules: offside (entry + pass-reception, delayed tag-up), icing with
  hybrid race + no-change, PK icing waived, dump vs controlled entries.
- Attack direction flips each period (home +x in P1/P3, -x in P2/OT);
  benches stay fixed, so P2 is the long change. zone_time keys are
  territorial ends ("home" = puck in home's defensive end) in every period.
- Coaching live: sticky line match, forecheck aggression (F2 depth,
  pinch, turnover rate vs rush risk), timeout (rest + settled window),
  goalie pull (6v5 shape, empty-net reads), set_systems for system calls.

Coordinates: center-origin feet, x in [-100,100], y in [-42.5,42.5].
Blue lines x=+/-25, goal lines x=+/-89. Events/snapshots use
corner-origin positions for watch compatibility.
"""
import composite_events as _ce
from fight_night import FightNight
from mesh_system import (consistency_conversion_mult, goalie_skill_composite,
                         record_performance, roll_consistency_factors,
                         shooter_skill_composite)
from player_traits import shootout_goal_chance
import logging, math, random
from dataclasses import dataclass, field

try:
    import engine_contract as _contract
except Exception:  # packaging fallback: contract is additive
    _contract = None

# Canonical definitions (definitions_ledger v2, pass2 lane1): PP
# advantage sequences, dwell segments and hazard conversion are the
# shared ledger implementations, not spatial-local re-derivations.
# Direct import, fail loud: a build without the ledger has no
# canonical instrumentation and must not silently invent counters.
import definitions_ledger as _dl

try:
    from positional_rules import (plan_team, normalize_systems, Situation,
                                  PuckView, carrier_options,
                                  breakout_options, faceoff_plan,
                                  gap_target, sense_profile)
    _POSITIONAL = True
except Exception:  # packaging fallback: corrected shapes, no systems
    logging.getLogger(__name__).error(
        "positional rules did not load; watched games use plain shapes",
        exc_info=True)
    _POSITIONAL = False

_ATTR_ALIASES = {
    "puck_control": ("puck_protection", "stickhandling"),
    "shot_accuracy": ("shooting_accuracy",),
    "defense": ("defensive_awareness", "checking"),
    "defensive_positioning": ("defensive_awareness", "positioning"),
    "offensive_positioning": ("offensive_awareness", "positioning"),
}
def _attr(p, *names, default=70.0):
    expanded = []
    for n in names:
        expanded.append(n)
        expanded.extend(_ATTR_ALIASES.get(n, ()))
    for n in expanded:
        if n == "overall":
            v = _overall(p)
            if v is not None:
                return v
            continue
        v = getattr(p, n, None)
        if v is None and isinstance(p, dict): v = p.get(n)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v)
    return default

def _overall(p):
    """Real overall: overall_rating() method on Player, else attr, else
    mean of core attrs. Never a flat 70 for a real player."""
    if p is None:
        return None
    fn = getattr(p, "overall_rating", None)
    if callable(fn):
        try:
            v = fn()
            if isinstance(v, (int, float)) and v > 0:
                return float(v)
        except Exception:
            pass
    for n in ("overall", "rating"):
        v = getattr(p, n, None)
        if v is None and isinstance(p, dict): v = p.get(n)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
            return float(v)
    vals = []
    for n in ("skating", "shooting", "passing", "checking", "faceoffs",
              "goaltending", "hockey_iq"):
        v = getattr(p, n, None)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            vals.append(float(v))
    return sum(vals)/len(vals) if vals else None

def _name(p):
    return str(getattr(p, "full_name", None) or getattr(p, "name", None)
               or (p.get("name") if isinstance(p, dict) else None) or "Player")

def _pos(p):
    v = getattr(p, "primary_position", None)
    v = getattr(v, "value", v)
    if v is None and isinstance(p, dict): v = p.get("primary_position") or p.get("position")
    return str(v or "C").upper()

@dataclass
class Agent:
    player: object; pid: object; side: str; role: str; line: int
    x: float = 0.0; y: float = 0.0; vx: float = 0.0; vy: float = 0.0
    tx: float = 0.0; ty: float = 0.0; job: str = "anchor"
    shift_t: float = 0.0; toi: float = 0.0; fatigue: float = 0.0
    on_ice: bool = False; changing: bool = False; bench_t: float = 0.0
    oop_factor: float = 1.0  # designated-slot OOP rate (1.0 natural)
    priority: float = 1.0; cover_pid: object = None; extra: bool = False
    # Cached sense/skating attrs: positional_rules reads these off the
    # agent directly instead of walking player attrs every plan tick.
    skating: float = 70.0; hockey_iq: float = 70.0; anticipation: float = 70.0
    decision_making: float = 70.0; defensive_positioning: float = 70.0
    offensive_positioning: float = 70.0; off_the_puck: float = 70.0
    work_rate: float = 70.0; aggressiveness: float = 50.0
    pp_toi: float = 0.0; pk_toi: float = 0.0
    @property
    def speed(self): return math.hypot(self.vx, self.vy)

class SpatialHockeySim:
    #: Watch sets this: its sim runs on a thread of its own, and only the
    #: GUI thread may add the night to the players' season lines.
    hold_stats = False
    DT = 0.1
    PASS_ERROR = 0.11        # feet off target per foot beyond 12 (75 hands)
    REACT_FREE = 0.68        # seconds of read delay the plan cadence covers
    REACT_SCALE = 1.2
    PLAN_EVERY = 0.75        # plan refresh cadence (reaction lag, perf)
    # Conversion bundle (structural pass4 laneB, qa_struct4_laneB/PREREG;
    # shipped strength = bundle_weak, the only arm in the primary band
    # n=32: weak 2.844, standard 2.172, strong 2.094 vs anchor 2.60):
    # spatial GPG 3.25-3.45 vs one anchor 2.60 at SOG ~29. Mechanism
    # levers only (shot quality / save / context / rebound / deflection),
    # no scoring slider, no shot-decision weights. Flags off = legacy
    # conversion bit-identical (Jacobian baseline arm); a lever rejected
    # by its arm is removed, not left inert.
    CONV_QUALITY_V2 = True     # attacking screen bodies + defender pressure
    CONV_SAVE_V2 = True        # goalie skill slope + positioning/set term
    CONV_CONTEXT_V2 = True     # subadditive context premiums, PP de-doubled
    CONV_REBOUND_V2 = True     # quality/rebound_control freeze, corner spill
    CONV_DEFLECTION_V2 = True  # attacker-tip rescue only, discounted xg
    # 2026-12-29 retarget: league anchor 2.60 -> 3.02 GPG/team
    # (modern NHL). Spatial sat ~2.84 at XG base 0.23; 0.25 lifts
    # conversion ~+9% toward ~3.05 without touching shot decisions.
    XG_BASE = 0.25
    XG_SCREEN_PER = 0.08       # per attacking screen body
    XG_SCREEN_CAP = 0.12
    XG_PRESSURE_FLOOR = 0.9   # xg scale at 0 ft nearest defender
    XG_PRESSURE_RANGE = 6.0    # ft; no pressure effect beyond
    GOALIE_SKILL_SLOPE = 0.009  # per goaltending point vs 70 (legacy .006)
    GOALIE_POS_COEF = 0.02     # per ft off the shot line beyond 2.5 ft
    GOALIE_POS_LO = 0.94
    GOALIE_POS_HI = 1.14
    CTX_PP = 1.65              # PP quality priced ONCE here; shoot volume 2.1x (was 3.4x x 1.55 multi-priced)
    CTX_REBOUND = 1.44         # legacy 1.50
    CTX_ONE_TIMER = 1.4       # legacy 1.45
    CTX_RUSH = 1.21            # legacy 1.25
    CTX_DAMP = 0.7             # weight on 2nd+ context excess
    FREEZE_BASE = 0.30         # + rebound_control + low-xg terms (legacy .36 flat)
    REBOUND_SPILL_ANGLE_LO = 0.45   # rad toward nearest boards
    REBOUND_SPILL_ANGLE_HI = 1.05
    REBOUND_SPILL_SPEED = 26.0      # ft/s (legacy 28 into the slot)
    SHOOT_W = 2.8              # shooting against every other choice
    SHOT_SPREAD = 2.5          # ft of aim error for a perfect shooter
    FINISH_HIT = 0.10          # checks finished a second of close contact
    FINISH_REST = 4.0          # s before the same man finishes another
    BLOCK_REACH = 3.4          # ft either side of the shot's path
    BLOCK_P = 0.72             # a man in the lane gets a piece of it
    DEFLECT_RESCUE_P = 0.24    # legacy 0.30 on any-body screen
    DEFLECT_XG_MULT = 0.82     # redirected miss, not a clean look
    # PP/assist bundle (structural pass5 laneB, qa_struct5_laneB/PREREG):
    # spatial PP% pooled ~.16 (held-out .114 miss) and A/G ~1.1 emergent
    # vs bulk ~1.55 allocated. Mechanism only: penalty-edge truth
    # (goalie-pull extra attacker is not a power play), PP setup/quality
    # decision pricing, assist touch-ledger truth (distinct last-two,
    # wall-seal/tip touches booked), support-pass pricing. No xG slider,
    # no allocation dice. Flags off = pass4 shipped behaviour.
    PPAG_MANPOWER_V2 = True    # M: PP/PK pricing on penalty edge only
    # P/S rejected by pass5 Jacobian (PP setup PP% -.053; support
    # A/G interaction negative vs MA, offsides +1.1): defaults off,
    # retained only as Jacobian baseline arms (qa_struct5_laneB).
    PPAG_PP_SETUP_V2 = False   # P: PP seam setup vs point-shot pricing
    PPAG_LEDGER_V2 = True      # A: distinct last-two touch ledger
    PPAG_SUPPORT_V2 = False    # S: support pass over solo attempt
    PP_PASS_W = 1.60           # PP OZ pass weight (setup/seam)
    PP_POINT_SHOOT_W = 0.55    # PP dist>42 non-fresh-reception shoot
    PP_SLOT_SHOOT_W = 1.25     # PP dist<30 shoot
    SOLO_SHOOT_W = 0.60        # legacy 0.72
    SOLO_PASS_W = 1.70         # legacy 1.45
    LOOSE_SHOOT_W = 0.70       # legacy 0.82
    LOOSE_PASS_W = 1.60        # legacy 1.35
    # Goal-shape bundle (structural pass6 laneA, qa_struct6_laneA/
    # PREREG): spatial A/G pooled 1.125 vs 1.28, EV ~1.06 -- solo/
    # loose first-touch goals, not missing credit. Mechanism only:
    # trailer weak-side arrival geometry, hold-for-support decision
    # timing, second-touch sequence read. No xG/shoot-probability
    # slider, no assist dice. Flags off = pass5 MA behaviour.
    GOALSHAPE_TRAILER_V2 = False  # T: weak-side slot arrival target
    GOALSHAPE_HOLD_V2 = False     # H: first-touch hold for support
    GOALSHAPE_SEQ_V2 = False      # C: point second-touch sequence
    # Pass7 laneA (qa_struct7_laneA/PREREG): narrowed hold. Hn =
    # chain0-only first-touch hold (chain1 already has an assist
    # touch booked; holding it was pass6 H's SOG-volume cost).
    # HnS adds the volume-preserving support-open gate: hold only
    # when an OZ support mate is actually open (>11ft separation).
    GOALSHAPE_HOLD_CHAIN0_V2 = False   # Hn: chain0-only hold
    GOALSHAPE_HOLD_SUPPORT_V2 = False  # HnS: support-open gate
    # Pass8 laneA (qa_struct8_laneA/PREREG): arrival-timed second
    # touch. Hn leaked: blind delay, no pass boost, gain-age window
    # expired during delay, hold fired with nobody arriving. AT
    # holds only when a trailer/point arrival (ETA<=1.4s, open
    # target) creates the second touch, delay timed to ETA, feed
    # pass forced to trailer on arrival. PS: point-sequence timing
    # (screen-arrival hold / partner-open D-to-D / low-to-high bias).
    GOALSHAPE_ARRIVAL_V2 = False   # AT: arrival-timed hold+feed
    GOALSHAPE_POINTSEQ_V2 = False  # PS: point sequence timing
    # Pass10 laneA (qa_struct10_laneA/PREREG): ATF feed-only AT.
    # Pass9: AT hold ate attempts (datt -4.2 both sets); feed did
    # not. ATF feeds an arriving trailer (ETA<=1.0, pass flight
    # leads him in) and NEVER holds/delays; ETA>1.0 = baseline.
    GOALSHAPE_ARRIVAL_FEED_V2 = False  # ATF: feed-only arrival
    # Pass11 laneA (qa_struct11_laneA/PREREG): FS receiver-attempt-
    # preserving feed. Pass10 ATF pooled A/G 1.301 but datt -6.02/
    # -3.87: receiver re-decide (re-pass/carry/delay/turnover) ate
    # the attempt. FS = ATF feed read/dose variant + tagged feed
    # receiver shoots prime/low-to-high on reception (shoot x10,
    # non-shoot x0.03, first decision only). Dose: FS45 chain0
    # ETA<=0.45; FS70 chain0/1 ETA<=0.70; FS100 chain0/1 ETA<=1.0.
    GOALSHAPE_FS45_V2 = False
    GOALSHAPE_FS70_V2 = False
    GOALSHAPE_FS100_V2 = False
    # Pass10 laneB (qa_struct10_laneB/PREREG): NZ loose geometry.
    # 0 = legacy-exact; 1 = intercept-point chase + chase2 support
    # (NZ only); 2 = + NZ stick-reach/margin gather. Distinct from
    # laneA assists/arrival code; no ledger/carrier-decision edits.
    NZLOOSE_V2 = 0
    # Pass11 laneB (qa_struct11_laneB/PREREG): tag-up-aware gather
    # + pass-flight loose geometry. NZLOOSE_V3 1 = tag-up/support
    # clamp, 2 = + winner hold at line; PASSFLIGHT_V3 1/2 =
    # distance-scaled pass speed + flight-time lead + swept/
    # target-plane reception resolve. Distinct from laneA
    # assists/receiver decision; no ledger/carrier-decision edits.
    NZLOOSE_V3 = 0
    PASSFLIGHT_V3 = 0
    def __init__(self, home_team, away_team, seed=None, is_playoff=False,
                 series_game=1, preseason=False, record_stats=None, **kw):
        self.home_team, self.away_team = home_team, away_team
        self._marks = {}  # how each side last won the puck: (time, side)
        self._tonight = {}  # per-game form from the consistency attribute
        self.scenario_counts = {}  # scenario -> shots it decided
        self.home_name = str(getattr(home_team, "team_name", "Home"))
        self.away_name = str(getattr(away_team, "team_name", "Away"))
        # Seeded independent RNG streams per subsystem (pass3): a draw
        # added/removed in one subsystem cannot re-roll another, and
        # replay is seed+stream deterministic.  self.rng is retained as
        # the master/compat handle only; production draws use streams.
        # seed=None draws from the global career stream (persisted in
        # saves), never entropy: an entropy seed made every reload of
        # a watched game a free reroll. Callers that know the fixture
        # pass a per-event seed (rng_state.event_seed) so burning
        # global draws beforehand cannot shift the game either.
        self.seed = (seed if seed is not None
                     else random.getrandbits(63))
        self.rng = random.Random(self.seed)
        self.rng_streams = {
            name: random.Random("puck-dynasty:%s:%s" % (self.seed, name))
            for name in ("agents", "faceoff", "decisions", "shooting",
                         "penalties", "puck", "shootout", "fights")}
        self._step_accum = 0.0
        self.is_playoff, self.series_game = is_playoff, series_game
        self.preseason = bool(preseason)
        self.record_stats = (not self.preseason) if record_stats is None else bool(record_stats)
        self._season_stats_flushed = False
        #: Tonight's circumstances and temper. Also what the shared
        #: composite battles read (see _context).
        self.fight_night = self._composite_ctx = FightNight(
            home_team, away_team, kw.get("rivalries"), is_playoff,
            series_game=series_game if is_playoff else 0,
            rng=self.rng_streams["fights"], live=self.record_stats)
        self._pp_edges = None
        # Home ice: the crowd full sim has, and the last change Watch's
        # coaches don't use (Chris, 2027-01-02: home clubs won 45%).
        home_mult, away_mult = 1.02, .985
        if self.fight_night.crowd:
            from arena_atmosphere import crowd_effects
            home_mult, away_mult = crowd_effects(
                self.fight_night.crowd["energy"],
                self.fight_night.crowd["mood"])
        self._home_ice = {"home": home_mult * self.LAST_CHANGE,
                          "away": away_mult / self.LAST_CHANGE}
        self._scoring_rate = None
        self._last_finish = {}
        self._hit_dice = random.Random(f"{self.seed}:finish")
        # Parity engine: same shared pregame decision as bulk/
        # GameSim/AdvGS (spatial was missing it); applied on shot
        # conversion, recorded once in _flush_season_stats.
        self._parity_mult = {"home": 1.0, "away": 1.0}
        if not self.preseason:
            try:
                import parity_engine as _pe_sp
                self._parity_mult = {
                    "home": _pe_sp.pregame_multiplier(
                        home_team, away_team, playoffs=is_playoff),
                    "away": _pe_sp.pregame_multiplier(
                        away_team, home_team, playoffs=is_playoff)}
            except Exception:
                pass
        self.pbp_listeners = []; self.league = kw.get("league")
        self._injuries_rolled = self.went_to_shootout = False
        self._blamed = []    # injuries somebody caused: (victim, games, what)
        self.home_score = self.away_score = 0
        self.period = 1; self.clock = 1200.0; self._period_length = 1200
        self.t = 0.0; self.done = False
        self.game_log = []; self.notable_events = []; self.event_log = []
        # Item 8: commentary ledger (categories/priorities/highlights)
        # fed by _emit; lazy-created there so construction order and
        # packaging fallbacks cannot break the sim.
        self.micro_event_ledger = None
        self.game_stats = {}; self.stats = {self.home_name: {}, self.away_name: {}}
        self.team_stats = {n: {"shots":0,"goals":0,"hits":0,"faceoff_wins":0,
            "faceoff_losses":0,"penalty_minutes":0,"power_play_goals":0,
            # Canonical PP opportunities = advantage sequences (ledger
            # v2); the per-penalty count is raw audit only.
            "power_play_opportunities":0,
            "power_play_opportunities_per_penalty_raw":0}
            for n in (self.home_name, self.away_name)}
        self._pp_sequences = _dl.AdvantageSequenceTracker()
        self._dwell = _dl.DwellSegmentAccumulator()
        self.zone_time = {"home":0.0,"neutral":0.0,"away":0.0}
        self.entries = {"home":0,"away":0}
        self.controlled_entries = {"home":0,"away":0}
        self.dump_entries = {"home":0,"away":0}
        self.stoppages = {"offside":0,"icing":0,"over_glass":0,
                          "out_of_play":0,"net_dislodged":0}
        self.shots = {"home":0,"away":0}; self.saves = {"home":0,"away":0}
        self.poss_time = {"home":0.0,"away":0.0}
        self.forced_turnovers = {"home":0,"away":0}
        self.xg_for = {"home":0.0,"away":0.0}
        # Item 6 tactical report: per-side shot-grade mix (xG bands)
        # and line-pair matchup attribution, home perspective.
        self._shot_grades = {k:{"a":0,"b":0,"c":0} for k in ("home","away")}
        self._matchup_chances = {}
        self.shot_kinds = {"rush":0,"rebound":0,"one_timer":0,"point":0}
        self._cluster_sum = 0.0; self._cluster9_sum = 0.0
        self._cluster_n = 0; self._nn_sum = 0.0; self._tm_nn_sum = 0.0
        self._spread_x = 0.0; self._spread_y = 0.0; self._metric_t = 0.0
        self.coach = {"home":{"forecheck":1.0,"line":None,"timeout":True,"goalie_pull":False},
                      "away":{"forecheck":1.0,"line":None,"timeout":True,"goalie_pull":False}}
        self.systems = {}
        for side, team in (("home", home_team), ("away", away_team)):
            raw = kw.get(f"{side}_systems")
            if raw is None:
                try:
                    import tactics as _tactics
                    raw = _tactics.team_tactics(team)
                except Exception:
                    raw = None
            self.systems[side] = normalize_systems(raw) if _POSITIONAL else raw
        self.penalties = []  # dicts: side/until/agent/kind/minutes/manpower
        self._delayed = None; self._returning = []; self._delayed_offside = None
        self._goal_seq = []; self._so_winner = None
        self._goal_goalies = []  # (home_pid, away_pid) in net per goal
        self._relieved = set()   # sides that already used relief
        self._headless = False
        self._build_units()
        self.puck_x = self.puck_y = 0.0; self.puck_vx = self.puck_vy = 0.0
        self.carrier = None; self.puck_mode = "faceoff"
        self._flight = None; self._decision_t = 0.0; self._stoppage_t = 0.0
        self._last_touch = None; self._assist_chain = []
        self._chain_side = None  # side the assist touch-ledger belongs to
        self._possession_since = 0.0; self._poss_side = None
        self._entry_t = {"home":-99.0,"away":-99.0}
        self._last_pass = None; self._gain_t = -99.0; self._gain_kind = ""
        self._gs_arrival = None  # AT live arrival-hold window
        self._gs_shoot_pending = None  # FS tagged feed receiver
        self._gs_feed_pid = None; self._gs_delay_eta = None
        self._last_save_t = -99.0; self._last_save_side = None
        self._no_change = {"home":False,"away":False}
        self._settled_until = {"home":-1.0,"away":-1.0}
        self._prev_plan = {}; self._plans = {}; self._plan_t = 0.0
        self._sense_offset = {}; self._plan_phase = {}
        self._react = {}         # pid -> (until, old x, old y)
        self._period_dirs = {1: 1.0}
        self._prev_puck_u = {"home":0.0,"away":0.0}
        self._last_regroup = {"home":-99.0,"away":-99.0}
        self._faceoff((0.0, 0.0), opening=True)
        self._emit("game_start", home_team=self.home_name, away_team=self.away_name)

    # ---------- units ----------
    def _roster(self, team):
        r = list(getattr(team, "roster", None) or (team.get("roster") if isinstance(team, dict) else []) or [])
        return r
    def _build_units(self):
        self.agents = []; self.units = {"home":{}, "away":{}}; self.goalies = {}
        self.backup_goalies = {}
        for side, team in (("home", self.home_team), ("away", self.away_team)):
            roster = self._roster(team)
            lineup = getattr(team, "lineup", None) or {}
            # GM->coach role requests: watched dress honors accepted
            # requests the same way bulk resolve_game_lineup does.
            # Work on a copy so the stored lineup is not rewritten
            # by a watched game. PP/PK requests map to the ES line
            # the player lands on (spatial ST uses whole lines).
            self._role_st_line = getattr(self, "_role_st_line", {})
            try:
                from coach_role_requests import (active_requests,
                                                 apply_role_requests)
                if active_requests(team) and isinstance(lineup, dict) \
                        and getattr(team, "line_control", "coach") != "gm":
                    import copy as _copy
                    nested = _copy.copy(lineup)
                    if not nested.get("Forwards"):
                        nested["Forwards"] = [
                            [lineup.get(f"F{ln}_{r}")
                             for r in ("LW", "C", "RW")]
                            for ln in range(1, 5)]
                    if not nested.get("Defense"):
                        nested["Defense"] = [
                            [lineup.get(f"D{ln}_L"), lineup.get(f"D{ln}_R")]
                            for ln in range(1, 4)]
                    nested = apply_role_requests(team, nested)
                    for ln, line in enumerate(
                            nested.get("Forwards") or [], 1):
                        for r, p in zip(("LW", "C", "RW"), line or []):
                            if p is not None:
                                nested[f"F{ln}_{r}"] = p
                    for ln, pair in enumerate(
                            nested.get("Defense") or [], 1):
                        for k, p in zip(("L", "R"), pair or []):
                            if p is not None:
                                nested[f"D{ln}_{k}"] = p
                    # Scratch: clear any flat slot still holding him.
                    for p in active_requests(team):
                        if p.coach_role_request.get("role") == "scratch":
                            for k in list(nested.keys()):
                                if nested.get(k) is p and "_" in k:
                                    del nested[k]
                    lineup = nested
            except Exception:
                pass
            def eligible(p):
                # Dress guard (watched-injuries lane): same eligibility
                # bulk/quick apply -- injured, IR/LTIR, suspended,
                # season-ineligible and waiver-wire players cannot
                # dress watched.
                return (not getattr(p, "is_injured", False)
                        and not (getattr(p, "suspension_games_remaining", 0)
                                 or 0)
                        and not getattr(p, "season_ineligible", False)
                        and not getattr(p, "on_waivers", False)
                        and str(getattr(p, "ir_status", "None") or "None")
                        not in ("IR", "LTIR"))
            # Canonical slots (beta hunt): spatial read only sim-flat
            # keys, so a native-only or nested-only lineup dressed
            # best-natural cover instead of the designated men --
            # lines (and their OOP designations) silently vanished
            # watched.  Every spelling resolves to the same slots
            # bulk/GameSim dress.
            try:
                from position_training import canonical_lineup_slots as _cls
                _canon = _cls(lineup) if isinstance(lineup, dict) else {}
            except Exception:
                _canon = {}
            _designated_ids = {getattr(q, "id", None)
                               for q in _canon.values()}
            self._designated_ids = getattr(self, "_designated_ids", set())
            self._designated_ids |= _designated_ids
            def slot(key):
                p = None
                # F1_LW -> LW1, D1_L -> D1, G1 -> G1 (canonical)
                _ck = key
                if len(key) >= 4 and key[0] == "F" and key[2] == "_":
                    _ck = key[3:] + key[1]
                elif len(key) == 4 and key[0] == "D" and key[2] == "_":
                    _pair = int(key[1])
                    _ck = f"D{2 * _pair - 1 if key[3] == 'L' else 2 * _pair}"
                p = _canon.get(_ck)
                if p is None and isinstance(lineup, dict):
                    p = lineup.get(key)
                if p is None or not eligible(p):
                    return None
                # Designated man must still be rostered.
                if roster and p not in roster and getattr(p, "id", None) \
                        not in {getattr(q, "id", None) for q in roster}:
                    return None
                return p if hasattr(p, "id") or isinstance(p, dict) else None
            fwds = sorted([p for p in roster if eligible(p)
                           and _pos(p) in ("LW","C","RW","F")],
                          key=lambda p: -_attr(p,"overall","rating"))
            defs = sorted([p for p in roster if eligible(p)
                           and _pos(p) in ("LD","RD","D")],
                          key=lambda p: -_attr(p,"overall","rating"))
            gls = sorted([p for p in roster if eligible(p)
                          and _pos(p) == "G"],
                         key=lambda p: -_attr(p,"overall","rating"))
            used = set()
            def pick(p, *pools):
                """Him, else the first man nobody has dressed yet. None when
                the club has run out: no one plays two slots at once."""
                for c in [p] + [q for pool in pools for q in pool]:
                    if c is not None and id(c) not in used:
                        used.add(id(c)); return c
                return None
            for ln in range(1, 5):
                unit = []
                for role in ("LW","C","RW"):
                    p = pick(slot(f"F{ln}_{role}"), [q for q in fwds if _pos(q)==role], fwds, defs)
                    if p is not None: unit.append(self._mk(p, side, role, ln))
                self.units[side][f"F{ln}"] = unit
            for ln in range(1, 4):
                unit = []
                for role, key in (("LD",f"D{ln}_L"),("RD",f"D{ln}_R")):
                    p = pick(slot(key), [q for q in defs if _pos(q)==role], defs, fwds)
                    if p is not None: unit.append(self._mk(p, side, role, ln))
                self.units[side][f"D{ln}"] = unit
            # G1 is the starter, full stop. The old +3 OVR override
            # silently started a different goalie than the Lines /
            # pregame G1 the user set (starter mismatch lie).
            g = pick(slot("G1"), gls)
            self.goalies[side] = self._mk(g, side, "G", 1) if g is not None else None
            # Dressed backup: a real agent with a canonical stat line
            # (bulk dresses 40, spatial dressed 38 -- lane A), off ice
            # until a relief swap.  No GP/TOI unless he plays.
            g2 = pick(slot("G2"), gls)
            self.backup_goalies[side] = (
                self._mk(g2, side, "G", 2)
                if g2 is not None and g2 is not g else None)
            self._cur = getattr(self, "_cur", {})
            self._cur[side] = {"F":1, "D":1}
            for a in self.units[side]["F1"] + self.units[side]["D1"]:
                a.on_ice = True
            if self.goalies[side]: self.goalies[side].on_ice = True
        for a in self.agents:
            # Shared contract template (engine_contract): identical
            # canonical keys to bulk GameSim after its final sync.
            line = _contract.new_stat_line() if _contract else {
                "goals":0,"assists":0,"shots_on_goal":0,"saves":0,
                "shots_against":0,"goals_against":0,"plus_minus":0,
                "hits":0,"blocked_shots_by":0,"penalty_minutes":0,
                "power_play_goals":0,"power_play_assists":0,"toi":0.0,
                "faceoff_wins":0,"faceoff_losses":0,"takeaways":0,
                "giveaways":0,"shorthanded_goals":0,
                "shorthanded_assists":0,"empty_net_goals":0,
                "shot_attempts":0,"missed_shots":0,"pp_toi":0.0,
                "pk_toi":0.0,"penalties":0,"shootout_goals":0,
                "game_winning_goals":0,"shootout_attempts":0}
            line["player"] = a.player
            self.game_stats[a.pid] = line
            tn = self.home_name if a.side=="home" else self.away_name
            self.stats[tn][a.pid] = self.game_stats[a.pid]
    def _mk(self, p, side, role, line):
        pid = getattr(p, "id", None)
        if pid is None and isinstance(p, dict): pid = p.get("id")
        if pid is None: pid = f"{side}-{role}{line}-{len(self.agents)}"
        a = Agent(p, pid, side, role, line)
        # OOP rate from the designated slot (role IS the slot here):
        # a D designated LW, winger at C, skater in net or goalie
        # skating out pays familiarity in skating/reads and at the
        # faceoff/shot/save/defense consumers below.  Auto-filled
        # cover with no designation pays nothing.
        a.oop_factor = 1.0
        if pid in getattr(self, "_designated_ids", set()):
            try:
                from position_training import performance_modifier
                a.oop_factor = performance_modifier(p, role)
            except Exception:
                a.oop_factor = 1.0
        a.skating = _attr(p, "skating", "speed", "overall") * a.oop_factor
        for f in ("hockey_iq","anticipation","decision_making",
                  "defensive_positioning","offensive_positioning",
                  "off_the_puck","work_rate"):
            setattr(a, f, _attr(p, f, "overall") * a.oop_factor)
        a.aggressiveness = _attr(p, "aggressiveness", "hitting_tendency",
                                 default=50.0)
        self.agents.append(a); return a
    def on_ice(self, side):
        return [a for a in self.agents if a.side==side and a.on_ice and a.role!="G"]
    def _dir(self, side):
        """Attack direction: home +x in odd periods, -x in even (P2/OT)."""
        home_dir = 1.0 if self.period % 2 == 1 else -1.0
        return home_dir if side == "home" else -home_dir
    def _bench_gate(self, side):
        return (-8.0, 38.0) if side == "home" else (8.0, -38.0)
    def _strength(self, side):
        return len(self.on_ice(side))
    def _active_pens(self, side=None):
        return [q for q in self.penalties if q["until"] > self.t
                and q["manpower"] and (side is None or q["side"] == side)]
    def _is_reg_ot(self):
        return self.period == 4 and not self.is_playoff
    def _target_skaters(self, side):
        other = "away" if side == "home" else "home"
        if self._is_reg_ot():
            # 3-on-3, and nobody skates with fewer: a penalty gives the
            # other side a man instead (4-on-3, then 5-on-3).
            n = min(5, 3 + max(0, len(self._active_pens(other))
                               - len(self._active_pens(side))))
        else:
            n = 5 - len(self._active_pens(side))
        if self.coach[side]["goalie_pull"]:
            n += 1
        return max(3, n)
    def _manpower(self, side):
        sig = (tuple((q["side"], q["until"]) for q in self._active_pens()),
               self.coach["home"]["goalie_pull"],
               self.coach["away"]["goalie_pull"], self.period)
        cache = getattr(self, "_mp_cache", None)
        if cache is not None and cache[0] == sig and side in cache[1]:
            return cache[1][side]
        other = "away" if side == "home" else "home"
        d = len(self._active_pens(other)) - len(self._active_pens(side))
        if self.coach[side]["goalie_pull"] and not self.coach[other]["goalie_pull"]:
            d += 1
        elif self.coach[other]["goalie_pull"] and not self.coach[side]["goalie_pull"]:
            d -= 1
        d = max(-2, min(2, d))
        if cache is None or cache[0] != sig:
            self._mp_cache = (sig, {side: d})
        else:
            cache[1][side] = d
        return d
    def _penalty_edge(self, side):
        """Penalty manpower edge only (pass5 M): opp pens - own pens.
        A pulled goalie (6v5 EN, delayed-penalty extra attacker) is a
        skater-count edge, not a power play: it must not earn the PP
        conversion premium / PP decision pricing, and the team facing
        it is not on the PK. _manpower() stays the skater-count truth
        for positional plans. Flags off: legacy conflated edge."""
        if not self.PPAG_MANPOWER_V2:
            return self._manpower(side)
        other = "away" if side == "home" else "home"
        return max(-2, min(2, len(self._active_pens(other))
                           - len(self._active_pens(side))))
    def _score_diff(self, side):
        d = self.home_score - self.away_score
        return d if side == "home" else -d
    def _penalty_side(self):
        act = self._active_pens()
        return act[0]["side"] if act else None
    @staticmethod
    def special_teams_shoot_mult(edge, prime=False, ahead=1, u=0.0):
        """ONE special-teams shoot-decision pricing (PP parity lane).

        Targets live in scoring_balance (PP conversion 0.225/opp,
        SH ~0.012/PK opp -- the bulk prices). Spatial reaches them
        by VOLUME: PP shoots more (quality priced once in xG via
        CTX_PP, not again here at the old 3.4x), PK shoots almost
        never except a true breakaway (prime, nobody ahead) --
        clear/outlet is the PK decision. Old pricing multi-counted
        PP (3.4x volume x 1.55 xG) yet PP% still trailed bulk,
        while PK rushes converted at EV rates: SHG 0.297/tg vs
        bulk ~0.03, PPG 0.422 vs bulk ~0.60 (n=32 paired seeds).
        """
        if edge > 0:
            return 2.9   # 2.1 until SHOOT_W was halved
        if edge < 0:
            if prime and ahead == 0:
                return 0.9   # breakaway: the real SH chance
            if prime:
                return 0.22
            return 0.07
        return 1.0

    def _team_name(self, side):
        return self.home_name if side == "home" else self.away_name

    # ---------- events ----------
    def _emit(self, etype, **kw):
        ev = {"type":etype,"period":self.period,"clock":max(0.0,self.clock),
              "elapsed":max(0.0,self._period_length-self.clock),
              "t":(self.period-1)*1200+max(0.0,self._period_length-self.clock),
              "home_score":self.home_score,"away_score":self.away_score,
              "spatial":True,"attack_dir_home":self._dir("home")}
        ev.update(kw)
        if etype != "skate":
            # Item 8 event-grain commentary: table-driven category /
            # priority / delay + original line on every event, and
            # the ledger aggregates counts + priority highlights for
            # reports.  Hash-deterministic, no RNG: outcomes and the
            # event stream order are untouched.
            ev.setdefault("home_team", self.home_name)
            ev.setdefault("away_team", self.away_name)
            try:
                import commentary_micro_events as _cme_sp
                _cme_sp.enrich_event(ev)
                _led = getattr(self, "micro_event_ledger", None)
                if _led is None:
                    _led = _cme_sp.MicroEventLedger()
                    self.micro_event_ledger = _led
                _led.record(ev)
            except Exception:
                pass
        self.event_log.append(ev)
        for cb in list(self.pbp_listeners):
            try: cb(dict(ev))
            except Exception: pass
        return ev
    def _skate_snapshot(self):
        pos = {}
        for a in self.agents:
            if a.on_ice:
                pos[a.pid] = (a.x+100.0, a.y+42.5)
        return {"positions":pos,"puck":(self.puck_x+100.0,self.puck_y+42.5),
            "puck_mode":self.puck_mode,
            "possession_player":self.carrier.pid if self.carrier else None,
            "on_ice_home":[a.pid for a in self.on_ice("home")],
            "on_ice_away":[a.pid for a in self.on_ice("away")],
            "jobs":{a.pid:a.job for a in self.agents if a.on_ice},
            "phase":{s:(self._plans[s].phase if s in self._plans else "")
                     for s in ("home","away")},
            "attack_dir":{"home":self._dir("home"),"away":self._dir("away")}}

    # ---------- positional plan (Lane D) ----------
    def _phase(self, side):
        """Corrected phase label (debug/fallback). Defending: puck deep in
        own end is dz_coverage, puck deep in their end is forecheck --
        beta16 had these inverted."""
        d = self._dir(side); u = d*self.puck_x
        poss = self.carrier.side if self.carrier else None
        if poss == side:
            return "breakout" if u < -25 else "neutral_attack" if u < 25 else "oz_established"
        if poss is not None:
            return "dz_coverage" if u < -25 else "neutral_defend" if u < 25 else "forecheck"
        return "loose"

    def _refresh_plans(self, force=False):
        self._plan_t -= self.DT
        if not force and self._plan_t > 0:
            return
        self._plan_t = self.PLAN_EVERY
        for side in ("home", "away"):
            self._plan_side(side)

    def _plan_side(self, side):
        other = "away" if side == "home" else "home"
        men = self.on_ice(side)
        if not men:
            return
        if not _POSITIONAL:
            for a in men:
                if a is not self.carrier:
                    a.job = "anchor"; a.tx, a.ty = self._fallback_anchor(a)
            return
        if self.carrier is not None:
            poss = "us" if self.carrier.side == side else "them"
        elif self._flight and self._flight.get("receiver") is not None:
            poss = "us" if self._flight["receiver"].side == side else "them"
        elif self.puck_mode == "faceoff":
            poss = "faceoff"
        else:
            poss = "loose"
        skaters = list(men)
        g = self.goalies[side]
        if g is not None and g.on_ice:
            skaters.append(g)
        sit = Situation(score_diff=self._score_diff(side), clock=self.clock,
                        period=self.period, manpower=self._manpower(side),
                        goalie_pulled_us=self.coach[side]["goalie_pull"],
                        goalie_pulled_them=self.coach[other]["goalie_pull"],
                        aggression=self.coach[side]["forecheck"])
        plan = plan_team(
            direction=self._dir(side), skaters=skaters,
            opponents=self.on_ice(other),
            puck=PuckView(x=self.puck_x, y=self.puck_y,
                          vx=self.puck_vx, vy=self.puck_vy, possession=poss,
                          carrier_pid=self.carrier.pid if self.carrier else None,
                          possession_age=self.t - self._possession_since),
            systems=self.systems[side], situation=sit,
            prev=self._prev_plan.get(side), rng=self.rng, apply_sense=False)
        self._prev_plan[side] = plan; self._plans[side] = plan
        # Persistent sense error: resampled on phase change, held between.
        # (plan_team apply_sense per step would be white-noise anchors --
        # bodies chasing jitter reads as wandering, the Caleb complaint.
        # Held offsets + plan cadence give reaction lag + stable error.)
        if self._plan_phase.get(side) != plan.phase:
            self._plan_phase[side] = plan.phase
            for a in men:
                prof = sense_profile(a.player)
                # A man who reads the play turns with it; one who doesn't
                # keeps skating to his old spot for a beat.
                late = (prof["reaction_lag_s"] - self.REACT_FREE) * self.REACT_SCALE
                if late > 0.05 and a.role != "G":
                    self._react[a.pid] = (self.t + late, a.tx, a.ty)
                sig = prof["anchor_sigma_ft"] * 0.45
                self._sense_offset[a.pid] = (
                    max(-6.0, min(6.0, self.rng_streams['agents'].gauss(0, sig))),
                    max(-6.0, min(6.0, self.rng_streams['agents'].gauss(0, sig))),
                    prof["puck_side_drift"])
        by_pid = {a.pid: a for a in self.agents if a.on_ice}
        step_up = None
        c = self.carrier
        if c is not None and c.side != side and abs(c.x) < 32.0:
            # Trap: the man in the wall nearest the puck steps up on it, and
            # the last man back gives ground instead of being walked.
            wall = [a for a in men if (plan.assignments.get(a.pid) is not None
                    and plan.assignments[a.pid].job.startswith("wall_")
                    and self._dir(side) * (c.x - a.x) > -3.0)]
            if wall:
                step_up = min(wall, key=lambda a: math.hypot(a.x-c.x, a.y-c.y))
                if math.hypot(step_up.x-c.x, step_up.y-c.y) > 13.0:
                    step_up = None
        for a in men:
            asg = plan.assignments.get(a.pid)
            if asg is None:
                continue
            a.job = asg.job; a.priority = asg.priority
            a.cover_pid = asg.cover_pid
            if a is self.carrier:
                continue  # carrier target set by carrier read
            tx, ty = asg.x, asg.y
            ox, oy, drift = self._sense_offset.get(a.pid, (0.0, 0.0, 0.0))
            tx += ox; ty += oy
            if asg.v * plan.strong < -6:  # weak-side discipline drift
                ty += (self.puck_y - ty) * drift * 0.16
            # Pinch read execution: pinch = close down the wall to the puck;
            # retreat = back to NZ safety. Hold = plan anchor.
            pd = plan.pinch.get(a.pid)
            if pd is not None and a.role in ("LD", "RD") \
                    and a.job != "stretch_cover":
                d = self._dir(side); u_p = d * self.puck_x
                if pd.action == "pinch" and u_p > 25 and abs(self.puck_y) > 18:
                    tx = self.puck_x - d * 5.0
                    ty = (36.0 if self.puck_y >= 0 else -36.0)
                    a.job = "pinch_" + a.job
                elif pd.action == "retreat" and u_p > 25:
                    tx, ty = d * 14.0, asg.y * 0.5
            if a is step_up:
                a.job = "pressure_plus1"; a.priority = 1.2
                tx = c.x + c.vx * 0.35 - self._dir(side) * 2.0
                ty = c.y + c.vy * 0.35
            elif a.job == "safety_weak_d" and c is not None \
                    and c.side != side:
                d = self._dir(side)
                tx = d * max(-62.0, min(d * tx, d * c.x - 24.0))
            # Gap read execution: strong D meets carrier at managed gap.
            if a.job == "gap_strong" and self.carrier is not None \
                    and self.carrier.side != side:
                c = self.carrier; d = self._dir(side)
                gap = gap_target(c.speed, d * self.puck_x,
                                 _attr(a.player, "skating", "overall"),
                                 _attr(c.player, "skating", "overall"),
                                 manpower=self._manpower(side))
                tx = c.x - d * gap
                ty = c.y * 0.72
            a.tx = max(-97.0, min(97.0, tx)); a.ty = max(-40.0, min(40.0, ty))
        if g is not None and g.on_ice and plan.goalie is not None:
            g.tx, g.ty = plan.goalie.x, plan.goalie.y
            g.job = "goalie_" + (plan.goalie.post or plan.goalie.play_puck)
        if self.GOALSHAPE_TRAILER_V2:
            self._trailer_arrival(side, men)
        if int(getattr(self, "NZLOOSE_V2", 0) or 0) >= 1:
            self._nz_loose_support(side, men)

    # ---------- NZ loose geometry (pass10 laneB) ----------
    def _nz_loose_live(self):
        """NZ loose/flight race live: no carrier, puck in/approaching
        NZ, loose or receiver-less chip/clear/dump flight."""
        if self.carrier is not None or abs(self.puck_x) > 30.0:
            return False
        if self.puck_mode == "loose":
            return True
        fl = self._flight
        return bool(self.puck_mode == "flight" and fl
                    and fl.get("receiver") is None
                    and fl.get("kind") in ("chip", "clear", "dump"))

    def _nz_chase_target(self, a):
        """Intercept point, not tail-chase: flight -> landing spot;
        loose -> friction-decayed trajectory integral over the
        chaser's arrival horizon (puck friction 1.6/s in _move_puck)."""
        fl = self._flight
        if self.puck_mode == "flight" and fl \
                and fl.get("kind") in ("chip", "clear", "dump"):
            return (max(-97.0, min(97.0, fl["tx"])),
                    max(-40.0, min(40.0, fl["ty"])))
        dist = math.hypot(a.x - self.puck_x, a.y - self.puck_y)
        tau = max(0.25, min(0.9, dist / 25.0))
        k = (1.0 - math.exp(-1.6 * tau)) / 1.6
        return (max(-97.0, min(97.0, self.puck_x + self.puck_vx * k)),
                max(-40.0, min(40.0, self.puck_y + self.puck_vy * k)))

    def _nz_loose_support(self, side, men):
        """Second man converges on an NZ loose puck: nearest
        non-chaser teammate within 34ft takes chase2 (support lane
        offset in _move_agents). One-chaser structure elsewhere."""
        if not self._nz_loose_live():
            return
        chasers = [a for a in men if a.job == "chase"]
        if not chasers:
            return
        cand = [a for a in men if a.role != "G" and a.job != "chase"
                and not a.changing]
        if not cand:
            return
        near = min(cand, key=lambda a: math.hypot(
            a.x - self.puck_x, a.y - self.puck_y))
        if math.hypot(near.x - self.puck_x,
                      near.y - self.puck_y) > 34.0:
            return
        near.job = "chase2"; near.cover_pid = None
        near.priority = max(near.priority, 1.2)
        self._nzloose_support_count = \
            getattr(self, "_nzloose_support_count", 0) + 1

    def _trailer_arrival(self, side, men):
        """T (pass6 laneA): weak-side trailer arrival. Carrier in the
        OZ with <2 distinct chain touches: the nearest support
        forward who is not net-front arrives at the weak-side slot
        (u=68, v=-sign(puck_y)*10) so a royal-road option exists
        before the solo attempt. Geometry only; carrier reads and
        shot pricing untouched. Returns the trailer agent or None."""
        c = self.carrier
        if c is None or c.side != side:
            return None
        d = self._dir(side)
        if d * c.x <= 25 or self._penalty_edge(side) < 0:
            return None
        chain_n = len({id(a) for a in self._assist_chain
                       if a is not c and a.side == side})
        if chain_n >= 2:
            return None
        cands = [a for a in men if a is not c
                 and a.role in ("LW", "C", "RW")
                 and "net_front" not in (a.job or "")]
        if not cands:
            return None
        sgn = 1.0 if self.puck_y >= 0 else -1.0
        tx, ty = d * 68.0, -sgn * 10.0
        trailer = min(cands, key=lambda a: math.hypot(a.x - tx, a.y - ty))
        trailer.tx, trailer.ty = tx, ty
        trailer.job = "weak_side_trailer"
        return trailer

    def _goalshape_gates(self, c, u, dist_net, angle, mates,
                         opps=None):
        """H/C gate reads (pass6 laneA, pass7 narrowed Hn/HnS),
        pure in sim state so guard tests pin them. The hold read is
        the carrier's belief state: chain touches booked, gain kind/
        age, and (HnS) whether support is actually open. Returns
        (hold, seq)."""
        edge = self._penalty_edge(c.side)
        chain_n = len({id(a) for a in self._assist_chain
                       if a is not c and a.side == c.side})
        prime = dist_net < 26 and angle < 0.65
        _hold_flag = (self.GOALSHAPE_HOLD_V2
                      or self.GOALSHAPE_HOLD_CHAIN0_V2)
        _chain_ok = (chain_n == 0 if self.GOALSHAPE_HOLD_CHAIN0_V2
                     else chain_n < 2)
        hold = bool(_hold_flag and edge >= 0 and u > 25
                    and _chain_ok and not prime
                    and not self._is_rebound(c)
                    and self._gain_kind in ("loose", "interception",
                                            "dump", "chip", "clear")
                    and self.t - self._gain_t < 1.6)
        if hold and self.GOALSHAPE_HOLD_SUPPORT_V2:
            # Volume-preserving: no open OZ support, no hold --
            # holding into coverage ate SOG in pass6 H/THC.
            d = self._dir(c.side)
            hold = any(
                d * m.x > 25 and min(
                    (math.hypot(o.x - m.x, o.y - m.y)
                     for o in (opps or [])),
                    default=99) > 11 for m in mates)
        d = self._dir(c.side)
        screen = any(math.hypot(89 * d - m.x, m.y) < 16 for m in mates)
        seq = bool(self.GOALSHAPE_SEQ_V2 and edge >= 0 and u > 25
                   and chain_n == 1 and c.role in ("LD", "RD")
                   and self._gain_kind == "pass"
                   and self.t - self._gain_t < 1.2 and not screen)
        return hold, seq

    def _arrival_read(self, c, mates, opps):
        """AT belief read (pass8 laneA): nearest qualifying trailer/
        point arrival. F target weak-side slot (u=68, opposite
        puck side), D target point (u=38, own side). Qualifies iff
        ETA<=1.4s, mate u>15, open now (>10ft) or target open
        (>11ft). Returns (mate, eta, (tx,ty)) or None. Pure read;
        caller sets the trailer target (arrival geometry)."""
        d = self._dir(c.side)
        sgn = 1.0 if self.puck_y >= 0 else -1.0
        best = None
        for m in mates:
            if m.role in ("LW", "C", "RW"):
                if "net_front" in (m.job or ""):
                    continue
                tu, tv = 68.0, -sgn * 10.0
            elif m.role in ("LD", "RD"):
                tu, tv = 38.0, (16.0 if m.y >= 0 else -16.0)
            else:
                continue
            if d * m.x <= 15:
                continue
            tx, ty = d * tu, tv
            dist = math.hypot(m.x - tx, m.y - ty)
            vmax = 0.85 * (15.0 + 0.13 * getattr(m, "skating", 70.0))
            eta = dist / max(8.0, vmax)
            if eta > 1.4:
                continue
            open_now = min((math.hypot(o.x - m.x, o.y - m.y)
                            for o in (opps or [])), default=99)
            open_tgt = min((math.hypot(o.x - tx, o.y - ty)
                            for o in (opps or [])), default=99)
            if open_now <= 10 and open_tgt <= 11:
                continue
            if best is None or eta < best[1]:
                best = (m, eta, (tx, ty))
        return best

    def _screen_arrival_eta(self, c, mates):
        """PS belief read: soonest mate arrival to net-front
        (u=84, v=0), ETA seconds or None if >1.3s / nobody."""
        d = self._dir(c.side)
        best = None
        for m in mates:
            if m.role not in ("LW", "C", "RW"):
                continue
            dist = math.hypot(m.x - d * 84.0, m.y)
            vmax = 0.85 * (15.0 + 0.13 * getattr(m, "skating", 70.0))
            eta = dist / max(8.0, vmax)
            if eta <= 1.3 and (best is None or eta < best):
                best = eta
        return best

    def _fs_dose(self):
        """FS dose (pass11 laneA): (eta_cap, chain_max) or None.
        Smallest dose wins if combined (arms never combine)."""
        if self.GOALSHAPE_FS45_V2:
            return (0.45, 0)
        if self.GOALSHAPE_FS70_V2:
            return (0.70, 1)
        if self.GOALSHAPE_FS100_V2:
            return (1.0, 1)
        return None

    def _gs_shoot_read(self, c, u):
        """FS receiver read (pass11): tagged feed receiver's first
        decision preserves the attempt. Pure in sim state; caller
        clears the tag on use/expiry. No tag = baseline."""
        p = getattr(self, "_gs_shoot_pending", None)
        return bool(p is not None and p.get("pid") == c.pid
                    and self.t <= p.get("until", -1.0)
                    and self._gain_kind == "pass"
                    and self.t - self._gain_t < 1.2
                    and u > 25 and self._penalty_edge(c.side) >= 0)

    def _arrival_gates(self, c, u, dist_net, angle, mates, opps=None):
        """AT/PS gate reads (pass8 laneA), pure in sim state so
        guard tests pin them. Returns dict: mode in
        None|'feed'|'hold'|'ps_screen_hold'|'ps_seq', trailer,
        eta. No qualifying arrival = None (volume preserved)."""
        out = {"mode": None, "trailer": None, "eta": None}
        edge = self._penalty_edge(c.side)
        chain_n = len({id(a) for a in self._assist_chain
                       if a is not c and a.side == c.side})
        prime = dist_net < 26 and angle < 0.65
        if self.GOALSHAPE_POINTSEQ_V2 and edge >= 0 and u > 25 \
                and chain_n == 1 and c.role in ("LD", "RD") \
                and self._gain_kind == "pass" \
                and self.t - self._gain_t < 1.2:
            d = self._dir(c.side)
            screen = any(math.hypot(89 * d - m.x, m.y) < 16
                         for m in mates)
            if not screen:
                eta = self._screen_arrival_eta(c, mates)
                if eta is not None and eta > 0.30:
                    return {"mode": "ps_screen_hold",
                            "trailer": None, "eta": eta}
                partner = [m for m in mates
                           if m.role in ("LD", "RD")]
                if any(min((math.hypot(o.x - m.x, o.y - m.y)
                            for o in (opps or [])), default=99) > 11
                       for m in partner):
                    return {"mode": "ps_seq", "trailer": None,
                            "eta": None}
                return out  # partner covered: shoot, volume kept
        _fs = self._fs_dose()
        if _fs is not None:
            # FS (pass11): ATF feed read at dose _fs=(eta_cap,
            # chain_max), precedence over ATF/AT; receiver tagged
            # attempt-preserving in _carrier_decide. Never hold.
            if edge < 0 or u <= 25 or prime or self._is_rebound(c):
                return out
            if chain_n > _fs[1]:
                return out
            if self._gain_kind not in ("loose", "interception",
                                       "dump", "chip", "clear",
                                       "pass"):
                return out
            if self.t - self._gain_t >= (3.0 if chain_n == 0
                                         else 2.2):
                return out
            read = self._arrival_read(c, mates, opps)
            if read is None or read[1] > _fs[0]:
                return out  # no imminent arrival: baseline, no hold
            return {"mode": "fs_feed", "trailer": read[0],
                    "eta": read[1]}
        if self.GOALSHAPE_ARRIVAL_FEED_V2:
            # ATF (pass10): feed-only, precedence over AT hold.
            if edge < 0 or u <= 25 or prime or self._is_rebound(c):
                return out
            if chain_n > 1:
                return out
            if self._gain_kind not in ("loose", "interception",
                                       "dump", "chip", "clear",
                                       "pass"):
                return out
            if self.t - self._gain_t >= (3.0 if chain_n == 0
                                         else 2.2):
                return out
            read = self._arrival_read(c, mates, opps)
            if read is None or read[1] > 1.0:
                return out  # no imminent arrival: baseline, no hold
            return {"mode": "atf_feed", "trailer": read[0],
                    "eta": read[1]}
        if not self.GOALSHAPE_ARRIVAL_V2:
            return out
        if edge < 0 or u <= 25 or prime or self._is_rebound(c):
            return out
        live = (self._gs_arrival is not None
                and self._gs_arrival.get("pid") == c.pid
                and self.t <= self._gs_arrival.get("until", -1.0))
        first_touch = self._gain_kind in ("loose", "interception",
                                          "dump", "chip", "clear")
        if chain_n == 0:
            if not first_touch:
                return out
            if self.t - self._gain_t >= 2.2 and not live:
                return out
        elif chain_n == 1:
            if not first_touch and self._gain_kind != "pass":
                return out
            if self.t - self._gain_t >= 1.6 and not live:
                return out
        else:
            return out
        read = self._arrival_read(c, mates, opps)
        if read is None:
            return out
        trailer, eta, _tgt = read
        if eta <= 0.45:
            return {"mode": "feed", "trailer": trailer, "eta": eta}
        if chain_n == 1:
            return out  # chain1 immediate-feed only, no delay cost
        return {"mode": "hold", "trailer": trailer, "eta": eta}

    def _fallback_anchor(self, a):
        """Corrected minimal shapes if positional_rules is missing."""
        d = self._dir(a.side); u_p = d * self.puck_x; left = d
        phase = self._phase(a.side)
        strong = 1.0 if (self.puck_y * left) >= 0 else -1.0
        tables = {
            "breakout": {"LW":(-51,33*left),"C":(-66,0),"RW":(-51,-33*left),
                         "LD":(-80,14*left),"RD":(-80,-14*left)},
            "neutral_attack": {"LW":(14,27*left),"C":(0,0),"RW":(14,-27*left),
                               "LD":(-30,14*left),"RD":(-30,-14*left)},
            "oz_established": {"LW":(72,20*left),"C":(60,0),"RW":(72,-20*left),
                               "LD":(31,16*left),"RD":(31,-16*left)},
            "forecheck": {"LW":(58,18*left),"C":(42,0),"RW":(58,-18*left),
                          "LD":(28,14*left),"RD":(28,-14*left)},
            "neutral_defend": {"LW":(6,22*left),"C":(-4,0),"RW":(6,-22*left),
                               "LD":(-28,13*left),"RD":(-28,-13*left)},
            "dz_coverage": {"LW":(-38,22*left),"C":(-68,strong*5*left),
                            "RW":(-38,-22*left),"LD":(-80,13*left),
                            "RD":(-80,-13*left)},
            "loose": {"LW":(u_p-16,24*left),"C":(u_p-24,0),"RW":(u_p-16,-24*left),
                      "LD":(u_p-40,14*left),"RD":(u_p-40,-14*left)},
        }
        u, y = tables[phase].get(a.role, (u_p - 20, 0.0))
        if phase in ("neutral_attack",) and u_p <= 25:
            u = min(u, 23.5)
        return (d * u, max(-38.0, min(38.0, y)))

    # ---------- faceoff / stoppage ----------
    def _faceoff(self, spot, opening=False):
        sx, sy = spot
        self.puck_x, self.puck_y = sx, sy; self.puck_vx = self.puck_vy = 0.0
        self.carrier = None; self.puck_mode = "faceoff"; self._flight = None
        self._stoppage_t = 0.0 if opening else 1.2
        self._possession_since = self.t; self._poss_side = None
        self._prev_puck_u = {s: self._dir(s) * sx for s in ("home", "away")}
        for side in ("home", "away"):
            d = self._dir(side)
            men = self.on_ice(side)
            placed = set()
            if _POSITIONAL:
                spots = faceoff_plan(d, d * sx, d * sy)
                # greedy role-eligible placement on hash marks
                for job, su, sv, roles, _cover in spots:
                    cand = [a for a in men if a.pid not in placed
                            and (roles is None or a.role in roles)]
                    if not cand:
                        cand = [a for a in men if a.pid not in placed]
                    if not cand:
                        break
                    a = min(cand, key=lambda a: math.hypot(a.x - d*su, a.y - d*sv))
                    placed.add(a.pid)
                    a.x = max(-97, min(97, d * su)); a.y = max(-39, min(39, d * sv))
                    a.vx = a.vy = 0.0; a.job = job
            extra = 0
            for a in men:
                if a.pid not in placed:
                    a.x = max(-97, min(97, sx - d * 16))
                    a.y = max(-39, min(39, sy + extra)); extra += 8
                    a.vx = a.vy = 0.0
            g = self.goalies[side]
            if g: g.x, g.y = -89 * d, 0.0
        # Taker fallback: PK/OT units may dress no centre; the draw
        # still needs a credited taker on BOTH sides or faceoff W/L
        # sums diverge (engine_contract invariant).
        ch = next((a for a in self.on_ice("home") if a.role == "C"), None) \
            or next(iter(self.on_ice("home")), None)
        ca = next((a for a in self.on_ice("away") if a.role == "C"), None) \
            or next(iter(self.on_ice("away")), None)
        ph = 0.5 + (_attr(ch.player,"faceoffs","overall")*ch.oop_factor-_attr(ca.player,"faceoffs","overall")*ca.oop_factor)*0.006 if ch and ca else 0.5
        if ch and ca:
            ph += 0.5 * (_ce.faceoff_factor(
                self._context(), ch.player, ca.player, self.home_team,
                self.away_team, set_play=abs(sx) > 25) - 1.0)
        win_side = "home" if self.rng_streams['faceoff'].random() < max(0.35, min(0.65, ph)) else "away"
        winner = ch if win_side == "home" else ca
        d = self._dir(win_side)
        if d * sx > 25:
            self._marks["draw"] = (self.t, win_side)
        # Draw back to a defenceman (breakout / point set play from the
        # drop): the D behind the spot closest to it (strong point in
        # the OZ), not whichever D happens to be first on the ice.
        _ds = [a for a in self.on_ice(win_side) if a.role in ("LD", "RD")]
        _behind = [a for a in _ds if d * a.x < d * sx]
        recv = (max(_behind, key=lambda a: d * a.x) if _behind
                else _ds[0] if _ds else winner)
        if recv is not None:
            self._start_flight(recv, kind="pass", speed=34.0)
            self._pending_possession = win_side
        if winner:
            self.game_stats[winner.pid]["faceoff_wins"] += 1
            tn = self._team_name(win_side)
            self.team_stats[tn]["faceoff_wins"] += 1
            lose = "away" if win_side == "home" else "home"
            self.team_stats[self._team_name(lose)]["faceoff_losses"] += 1
            loser_c = ca if win_side == "home" else ch
            if loser_c:
                self.game_stats[loser_c.pid]["faceoff_losses"] += 1
            self._emit("faceoff", player=winner.player, winner_player=winner.player, team=tn,
                       x=sx+100.0, y=sy+42.5)
        # Assist touch-ledger restarts at the draw: the winner is the
        # first touch, so a draw-back point shot / set play credits
        # him (previously chain=[] and _last_touch was stale, so
        # faceoff goals were unassisted or credited a ghost).
        self._assist_chain = []
        self._chain_side = win_side
        self._last_touch = winner
        self._plan_t = 0.0

    def _start_flight(self, receiver, kind="pass", speed=52.0, target=None,
                      origin_side=None):
        tx, ty = target if target else (receiver.x, receiver.y)
        dx, dy = tx - self.puck_x, ty - self.puck_y
        dist = max(1.0, math.hypot(dx, dy))
        self.puck_vx, self.puck_vy = dx/dist*speed, dy/dist*speed
        self.puck_mode = "flight"; self.carrier = None
        side = origin_side or (receiver.side if receiver is not None else None)
        self._flight = {"receiver":receiver,"kind":kind,"tx":tx,"ty":ty,"t":0.0,
                        "side":side,
                        "puck_u0": self._dir(side)*self.puck_x if side else 0.0,
                        "recv_u0": self._dir(receiver.side)*receiver.x
                                   if receiver is not None else None,
                        "pk": self._penalty_edge(side) < 0 if side else False}

    # ---------- coaching ----------
    def set_line(self, side, f_line=None, d_line=None):
        """Sticky line match. Returns False if a no-change (icing) is in
        effect for that side before the drop."""
        if self._no_change.get(side) and self._stoppage_t > 0:
            return False
        if f_line:
            self._cur[side]["F"] = max(1, min(4, f_line))
            self.coach[side]["line"] = self._cur[side]["F"]
            self._change(side, "F")
        if d_line:
            self._cur[side]["D"] = max(1, min(3, d_line))
            self._change(side, "D")
        self._plan_t = 0.0
        return True
    def release_line(self, side):
        self.coach[side]["line"] = None
    def set_forecheck(self, side, aggression):
        self.coach[side]["forecheck"] = max(0.5, min(1.6, aggression))
        self._plan_t = 0.0
    def set_systems(self, side, raw):
        if _POSITIONAL:
            self.systems[side] = normalize_systems(raw)
        else:
            self.systems[side] = raw
        self._plan_t = 0.0
    def call_timeout(self, side):
        if not self.coach[side]["timeout"]: return False
        if self._no_change.get(side) and self._stoppage_t > 0:
            return False  # NHL: no timeout after an icing
        self.coach[side]["timeout"] = False
        for a in self.agents:
            if a.side == side:
                a.fatigue *= 0.30 if a.on_ice else 0.70
                if a.on_ice: a.shift_t *= 0.5
            elif a.on_ice:
                a.fatigue *= 0.60  # both benches rest
        self._settled_until[side] = self.t + 75.0
        self._emit("timeout", team=self._team_name(side))
        return True
    def pull_goalie(self, side, pull=True, cause=None):
        self.coach[side]["goalie_pull"] = pull
        g = self.goalies[side]
        if g: g.on_ice = not pull
        if pull:
            bench = [a for a in self.agents if a.side == side and not a.on_ice
                     and a.role in ("LW","C","RW")]
            bench.sort(key=lambda a: (a.line, -_attr(a.player, "overall")))
            if bench:
                bench[0].on_ice = True; bench[0].extra = True
                bench[0].x, bench[0].y = self._bench_gate(side)
                bench[0].shift_t = 0.0
        else:
            for a in self.agents:
                if a.side == side and a.extra:
                    a.on_ice = False; a.extra = False
        self._plan_t = 0.0
        # Canonical name goalie_back (engine_contract); the old
        # goalie_returned was unknown to the visualizer/bulk.
        self._emit("goalie_pulled" if pull else "goalie_back",
                   team=self._team_name(side), cause=cause)

    def swap_goalie(self, side):
        """Relief appearance: dressed backup takes the net, starter's
        line/TOI stand as booked.  Works while pulled for the extra
        attacker too (relief goalie is the one who returns)."""
        cur = self.goalies.get(side)
        bak = getattr(self, "backup_goalies", {}).get(side)
        if cur is None or bak is None or bak is cur:
            return False
        bak.x, bak.y, bak.vx, bak.vy = cur.x, cur.y, 0.0, 0.0
        bak.on_ice = not self.coach[side]["goalie_pull"]
        bak.changing = False; bak.shift_t = 0.0
        cur.on_ice = False; cur.changing = False
        self.goalies[side] = bak
        self.backup_goalies[side] = cur
        self._plan_t = 0.0
        self._emit("goalie_change", team=self._team_name(side),
                   player=bak.player, goalie=bak.player,
                   replaced=cur.player)
        return True

    def _change(self, side, kind):
        cur = self._cur[side][kind]
        new = self.units[side][f"{kind}{cur}"]
        old = [a for a in self.on_ice(side)
               if (a.role in ("LW","C","RW")) == (kind == "F") and not a.extra]
        target = self._target_skaters(side)
        if self._is_reg_ot():
            want = (target - 1) if kind == "F" else 1
        elif kind == "F":
            want = target - 2
        else:
            want = 2
        want = max(1, min(len(new), want))
        keep = [a for a in new[:want] if a.on_ice]
        for a in old:
            if a not in keep:
                a.on_ice = False; a.changing = True; a.shift_t = 0.0
        gx, gy = self._bench_gate(side)
        for a in new[:want]:
            if not a.on_ice:
                a.on_ice = True; a.changing = False; a.shift_t = 0.0
                a.x, a.y = gx, gy; a.vx = a.vy = 0.0
        if self.carrier is not None and not self.carrier.on_ice:
            self._last_touch = self.carrier
            self.carrier = None; self.puck_mode = "loose"
        self._plan_t = 0.0

    # ---------- carrier decisions ----------
    def _carrier_decide(self):
        c = self.carrier
        if c is None: return
        d = self._dir(c.side); u = d * c.x; v = d * c.y
        mates = [a for a in self.on_ice(c.side) if a is not c]
        other = "away" if c.side == "home" else "home"
        opps = self.on_ice(other)
        pressure = min((math.hypot(a.x-c.x, a.y-c.y) for a in opps), default=99)
        opp_goalie_out = self.coach[other]["goalie_pull"]
        dist_net = math.hypot(89*d - c.x, c.y)
        angle = abs(math.atan2(c.y, max(1.0, 89 - u)))

        # Reads from positional_rules (scores), guardrailed + sampled.
        opts = []
        if _POSITIONAL:
            sit = Situation(score_diff=self._score_diff(c.side),
                            clock=self.clock, period=self.period,
                            manpower=self._manpower(c.side),
                            goalie_pulled_us=self.coach[c.side]["goalie_pull"],
                            goalie_pulled_them=opp_goalie_out,
                            aggression=self.coach[c.side]["forecheck"])
            try:
                if u < -25:
                    raw = breakout_options(d, c, mates, opps,
                                           self.systems[c.side], sit)
                else:
                    raw = carrier_options(d, c, mates, opps,
                                          self.systems[c.side], sit)
                opts = [(o.name, o.score, o) for o in raw]
            except Exception:
                opts = []
        if not opts:
            opts = [("shoot", 10.0, None), ("pass", 12.0, None),
                    ("carry_wide", 14.0, None)]
        ahead = sum(1 for o in opps if d * o.x > u - 4)
        lane_closed = any(d*o.x > u and d*o.x < 32
                          and abs(o.y - c.y) < 11 for o in opps)
        late_tied = (self.period == 3 and self.clock < 300
                     and self.home_score == self.away_score)
        # Goal-shape (lane C third pass, diagnosis n=48): assists/goal
        # ~0.88-1.05 vs NHL 1.6-1.8 because 59% of goals are scored by
        # a loose-puck gainer (A/G 0.66), interception goals are all
        # unassisted, SH goals are ~20% of all goals (NHL ~3%) and EN
        # ~11% (NHL ~5%) -- solo first-touch attempts, not missing
        # credit. Mechanism only (decision weights; no xG/shoot
        # probability touched): a carrier whose touch-ledger would
        # credit <2 assists looks for the cycle/low-to-high/support
        # pass instead of the solo attempt, PK carriers clear/outlet
        # first instead of rushing solo, and EN sealers carry/pass
        # instead of shooting the length of the ice alone. Prime
        # looks (slot, rebound) still shoot.
        _mp = self._penalty_edge(c.side)
        _chain_n = len({id(a) for a in self._assist_chain
                        if a is not c and a.side == c.side})
        _solo = _chain_n < 2
        _prime = dist_net < 26 and angle < 0.65
        # Loose first-touch goals are the assists gap (diag4: scorer
        # loose-gain 50% of goals at A/G 0.66, first-touch <1 s 62%).
        # The extra touch is only priced when a support mate is
        # actually open -- forcing it into coverage eats shots.
        _support_open = any(
            min((math.hypot(o.x - m.x, o.y - m.y) for o in opps),
                default=99) > 11 and d * m.x > 25 for m in mates)
        _loose_touch = (self._gain_kind == "loose" and _solo
                        and u > 25 and _support_open
                        and not self._is_rebound(c))
        _gs_hold, _gs_seq = self._goalshape_gates(
            c, u, dist_net, angle, mates, opps=opps)
        # AT/PS (pass8): arrival-timed second touch / point timing.
        _gs_arr = self._arrival_gates(c, u, dist_net, angle, mates,
                                      opps=opps)
        _gs_mode = _gs_arr["mode"]
        # FS (pass11): tagged feed receiver shoots on reception;
        # tag is first-decision only, cleared on use/expiry/other.
        _gs_shoot = self._gs_shoot_read(c, u)
        if getattr(self, "_gs_shoot_pending", None) is not None:
            self._gs_shoot_pending = None
        self._gs_feed_pid = None; self._gs_delay_eta = None
        if _gs_mode in ("feed", "hold", "atf_feed", "fs_feed") and _gs_arr["trailer"] is not None:
            _tr = _gs_arr["trailer"]
            _read = self._arrival_read(c, mates, opps)
            if _read is not None:
                _tr.tx, _tr.ty = _read[2]  # arrival geometry
                _tr.job = "arrival_trailer"
            if _gs_mode in ("feed", "atf_feed", "fs_feed"):
                self._gs_feed_pid = _tr.pid
            else:
                self._gs_delay_eta = _gs_arr["eta"]
                self._gs_arrival = {"pid": c.pid,
                                    "until": self.t + _gs_arr["eta"] + 0.6}
        elif _gs_mode == "ps_screen_hold":
            self._gs_delay_eta = _gs_arr["eta"]
        if (_gs_hold or _gs_mode in ("hold", "ps_screen_hold")) \
                and not any(n == "delay" for n, _, _ in opts):
            # H: protect-the-puck delay enters the choice set (the
            # positional read rarely offers it in the OZ); support
            # arrives during the hold, then pass/shoot is re-read.
            opts = list(opts) + [("delay", 12.0, None)]
        if _mp < 0 and u < 25 and not any(
                n == "chip_out" for n, _, _ in opts):
            # PK clear must be IN the choice set (positional reads
            # often omit it in the DZ/NZ, leaving rush/shoot as the
            # only priced exits -- the SHG volume root).
            opts = list(opts) + [("chip_out", 14.0, None)]
        # Playmaking against the shell: how many looks this unit creates.
        # Late on, a push against a team protecting its lead.
        _opp = "away" if c.side == "home" else "home"
        _push = _ce.volume_factor(
            self._context(), [a.player for a in self.on_ice(c.side)],
            [a.player for a in self.on_ice(_opp)], self._team(c.side),
            self._team(_opp), strength=self._composite_strength(c.side)) if self._dir(c.side) * c.x > 25 else 1.0
        # Power play: the puck finds the hot stick and the big shot.
        _unit = ({a.pid: a.player for a in (c, *mates)}
                 if u > 25 and _mp > 0 else {})
        weighted = []
        for name, score, o in opts:
            w = math.exp(max(-30.0, min(30.0, score)) / 7.0)
            _to = _unit.get(getattr(o, "receiver_pid", None))
            if _to is not None:
                w *= _ce.look_share(self._composite_ctx, _unit.values(),
                                    _to, self._team(c.side)) ** 2
            if name == "shoot":
                w *= self.SHOOT_W
                if u <= 28 and not opp_goalie_out and not _gs_shoot: continue
                if angle > 0.95 and dist_net > 34 and not _gs_shoot: continue
                if dist_net < 26 and angle < 0.65: w *= 3.8
                if c.role in ("LD","RD") and dist_net > 48: w *= 0.55
                if self._is_rebound(c) or self._is_rush(c): w *= 1.8
                # Low-to-high reception: point shot before the box resets
                # is the cycle's payoff, not another pass around.
                if (c.role in ("LD", "RD") and 28 < u < 52
                        and self._gain_kind == "pass"
                        and self.t - self._gain_t < 1.2):
                    w *= 1.7
                if _mp > 0: w *= self.special_teams_shoot_mult(_mp, _prime, ahead, u)
                if _mp > 0 and self.PPAG_PP_SETUP_V2:
                    # P: PP quality mix -- seam/slot looks shoot,
                    # static point looks move it (freeze/clear bait).
                    _fresh = (self._gain_kind == "pass"
                              and self.t - self._gain_t < 1.2)
                    if dist_net > 42 and not _fresh:
                        w *= self.PP_POINT_SHOOT_W
                    elif dist_net < 30:
                        w *= self.PP_SLOT_SHOOT_W
                if opp_goalie_out: w *= 2.5
                # Goal-shape solo-attempt pricing (see _solo above).
                if _mp < 0:
                    w *= self.special_teams_shoot_mult(
                        _mp, _prime, ahead, u)
                elif opp_goalie_out and u < 25 and _solo:
                    w *= 0.45  # EN: carry/pass to seal, not length solo
                elif (u > 25 and _solo and not _prime and _mp >= 0
                        and not self._is_rebound(c)):
                    w *= (self.SOLO_SHOOT_W if self.PPAG_SUPPORT_V2
                          else 0.72)  # OZ: cycle before solo try
                if _loose_touch and not _prime:
                    w *= (self.LOOSE_SHOOT_W if self.PPAG_SUPPORT_V2
                          else 0.82)  # loose gain: open support first
                if _gs_hold:
                    w *= 0.35  # H: first touch holds for support
                if _gs_seq:
                    w *= 0.55  # C: unscreened point moves it on
                if _gs_mode in ("atf_feed", "fs_feed"):
                    w *= 0.15  # ATF/FS: feed arriving trailer now
                elif _gs_mode == "feed":
                    w *= 0.30  # AT: trailer arrived, feed it
                elif _gs_mode == "hold":
                    w *= 0.25  # AT: arrival imminent, protect puck
                elif _gs_mode == "ps_screen_hold":
                    w *= 0.30  # PS: wait for screen arrival
                elif _gs_mode == "ps_seq":
                    w *= 0.45  # PS: partner open, move it D-to-D
            elif name == "dump_in":
                w *= 0.78
                if u < -2 or u > 32: continue
                if not (lane_closed or ahead >= 3): w *= 0.22
                # vs a passive (low-aggression) stand the carry is on:
                # dumping is the cost of not taking the free entry.
                w *= 0.55 + 0.45 * self.coach[other]["forecheck"]
                w *= 1.0 + 1.6 * self._trap_grip(c)
                if self._plays_trap(c.side):
                    w *= 2.2   # get it deep and get back
                if self.systems[c.side] is not None and _POSITIONAL and \
                        getattr(self.systems[c.side], "breakout", "") == "bo_direct":
                    w *= 1.5
                if _mp < 0 and ahead >= 1:
                    w *= 3.0  # PK: dump to the corner is the clear
            elif name == "regroup":
                if not (-12 < u <= 30 and ahead >= 3 and lane_closed):
                    continue
                if self.t - self._last_regroup[c.side] < 9.0: continue
                w *= 0.45
                if pressure > 12: w *= 0.35  # stand not closing: go
                if _mp > 0: w *= 0.2  # PP: enter, don't reload
            elif name == "delay":
                if pressure < 9 and not _gs_hold \
                        and _gs_mode not in ("hold", "ps_screen_hold"):
                    continue
                if -25 < u <= 25: w *= 0.8 if _mp <= 0 else 0.3   # NZ button-hook vs set stand
                if _gs_hold: w *= 2.2  # H: hold is the support read
                if _gs_mode in ("hold", "ps_screen_hold"):
                    w *= 3.0  # AT/PS: delay timed to arrival
            elif name in ("pass", "reverse", "d_to_d", "up_boards",
                          "centre_swing", "stretch", "weak_side_outlet"):
                w *= 0.62
                if pressure < 9: w *= 1.5
                # OZ pass = cycle/retention read (ledger REPORT2: OZ
                # passes 9.5/game); PP breakout outlets go forward with
                # numbers, not suppressed into a DZ reload loop.
                if u > 25: w *= 1.15
                if self.t < self._settled_until[c.side]: w *= 1.25
                # Goal-shape support pass (see _solo above): the
                # extra touch is what makes cycle/point/rush goals
                # two-assist goals in the NHL.
                if u > 25 and _solo and _mp >= 0:
                    w *= (self.SOLO_PASS_W if self.PPAG_SUPPORT_V2
                          else 1.45)
                if _loose_touch:
                    w *= (self.LOOSE_PASS_W if self.PPAG_SUPPORT_V2
                          else 1.35)
                if _mp > 0 and u > 25:
                    w *= 1.25  # PP seam setup touch (PPA/PPG parity)
                if _gs_seq:
                    w *= 1.5  # C: D-to-D/seam second touch
                if _gs_mode in ("atf_feed", "fs_feed"):
                    w *= 4.0  # ATF/FS: second-touch feed, no hold
                elif _gs_mode == "feed":
                    w *= 3.0  # AT: second-touch feed to trailer
                elif _gs_mode == "hold":
                    w *= 0.7  # AT: not yet, arrival pending
                elif _gs_mode == "ps_seq":
                    w *= 2.0  # PS: D-to-D second touch
                if opp_goalie_out and u < 25: w *= 1.8
                if _mp < 0 and u < 25: w *= 1.6  # PK outlet to support
            elif name == "chip_out":
                pk = _mp < 0
                if not (pk or pressure < 6 or c.fatigue > 0.8): continue
                w *= 10.0 if pk else 0.16  # PK clear-first (PP parity)
            elif name == "carry_out":
                if _mp > 0: w *= 1.8
            elif name in ("carry_wide", "wheel", "cut_middle"):
                w *= 1.6
                if _mp > 0 and u < 25 and name == "carry_wide":
                    w *= 3.2  # PP entry: carry with numbers
                if -25 < u < 25 and not lane_closed: w *= 1.45
                if pressure < 6: w *= 0.55
                w *= 1.0 - 0.40 * self._trap_grip(c)
                if u < 25 and self._plays_trap(c.side):
                    w *= 0.55  # a trap club doesn't gamble off the rush
                if _mp < 0: w *= 0.30  # PK: clear/outlet, no solo rush
            if late_tied:
                if name in ("shoot", "cut_middle"):
                    w *= 0.55
                elif name in ("regroup", "delay", "dump_in"):
                    w *= 1.7
            if name == "shoot":
                w *= _push
            if _gs_shoot:
                # FS: receiver preserves attempt (prime/low-to-high
                # shoot; no re-pass/carry/delay clock eat).
                w *= 10.0 if name == "shoot" else 0.03
            weighted.append((w, name, o))
        if not weighted:
            weighted = [(1.0, "carry_wide", None)]
        total = sum(w for w, _, _ in weighted)
        pick = self.rng_streams['decisions'].random() * total; chosen = weighted[-1]
        for item in weighted:
            pick -= item[0]
            if pick <= 0:
                chosen = item; break
        _, name, o = chosen

        if name == "shoot":
            return self._shoot(c)
        if name == "dump_in":
            s = 1.0 if c.y >= 0 else -1.0
            self._last_touch = c
            self._emit("dump_in", player=c.player, team=self._team_name(c.side))
            # Soft chip to the short-corner wall, not a rim behind the
            # net: F1/F2 race is winnable and the puck dies on the
            # boards for a battle instead of a free D retrieval
            # (lane A diag3: deep dump first gain 81% defence, race
            # margin -20 ft, att F max u=10 at the dump decision).
            return self._start_flight(None, "dump", speed=56.0,
                                      target=(d*73.0, s*34.0),
                                      origin_side=c.side)
        if name == "chip_out":
            pk = self._penalty_edge(c.side) < 0
            s = 1.0 if c.y >= 0 else -1.0
            self._last_touch = c
            if pk or (pressure < 4.0 and c.shift_t > 50
                      and self.rng_streams['decisions'].random() < 0.18) \
                    or self.rng_streams['decisions'].random() < 0.02:
                # Full clear: icing risk priced by rules engine (PK waived).
                # Even-strength it is the desperate/overshot rim, not the
                # default breakout -- that is the chip to the neutral zone.
                self._emit("clear", player=c.player, team=self._team_name(c.side))
                return self._start_flight(None, "clear", speed=82.0,
                                          target=(d*96.0, s*27.0),
                                          origin_side=c.side)
            self._emit("chip_out", player=c.player, team=self._team_name(c.side))
            return self._start_flight(None, "chip", speed=62.0,
                                      target=(d*2.0, s*35.0),
                                      origin_side=c.side)
        if name == "regroup":
            self._last_regroup[c.side] = self.t
            backs = [m for m in mates if m.role in ("LD","RD")]
            self._emit("regroup", player=c.player, team=self._team_name(c.side))
            if backs and self.rng_streams['decisions'].random() < 0.8:
                recv = min(backs, key=lambda m: abs(m.y - c.y))
                return self._pass_to(c, recv)
            c.tx, c.ty = d * (u - 26), c.y * 0.6
            return
        if name == "delay":
            s = 1.0 if c.y >= 0 else -1.0
            if u <= 25:   # NZ button-hook: wide and slightly back
                c.tx, c.ty = d * max(-20.0, u - 7), s * 35.0
                self._decision_t = self.rng_streams['decisions'].uniform(1.1, 1.7)
            else:
                c.tx, c.ty = d * min(84.0, u + 4), s * 34.0
                if self._gs_delay_eta is not None:
                    # AT/PS: re-read exactly when arrival lands.
                    self._decision_t = max(0.35, min(1.2,
                                                     self._gs_delay_eta))
                else:
                    self._decision_t = self.rng_streams['decisions'].uniform(0.8, 1.3)
            return
        if name in ("pass", "reverse", "d_to_d", "up_boards",
                    "centre_swing", "stretch", "weak_side_outlet"):
            recv = None
            if self._gs_feed_pid is not None:
                # AT: the feed goes to the arrived trailer, not a
                # covered option the positional read preferred.
                recv = next((m for m in mates
                             if m.pid == self._gs_feed_pid), None)
            if recv is None and o is not None and o.receiver_pid is not None:
                recv = next((m for m in mates if m.pid == o.receiver_pid), None)
            if recv is None:
                recv = self._best_pass(c, mates, opps, u)
            if recv is not None:
                if _gs_mode == "fs_feed" and recv.pid == self._gs_feed_pid:
                    self._gs_shoot_pending = {"pid": recv.pid,
                                              "until": self.t + 2.5}
                return self._pass_to(c, recv)
        # carry / wheel / cut middle
        if name == "wheel":
            s = 1.0 if c.y >= 0 else -1.0
            c.tx, c.ty = d * -84.0, -s * 18.0
        elif name == "cut_middle":
            c.tx, c.ty = d * 78.0, 0.0
        else:
            lane_y = max(-34, min(34, c.y * 0.96))
            if -25 < u < 25 and lane_closed:
                lane_y = (33.0 if c.y >= 0 else -33.0)  # take it wide
            c.tx, c.ty = d * min(88, u + 42), lane_y

    def _best_pass(self, c, mates, opps, u):
        d = self._dir(c.side); opts = []
        for m in mates:
            lane_block = min((self._seg_dist(o.x,o.y,c.x,c.y,m.x,m.y)
                              for o in opps), default=99)
            prog = d * (m.x - c.x)
            open_ = min((math.hypot(o.x-m.x, o.y-m.y) for o in opps), default=99)
            prog_term = prog*0.45 if u <= 25 else max(-2.0, prog*0.12)
            score = open_*0.7 + prog_term + min(lane_block, 12)*1.1
            mu, mv = d * m.x, d * m.y
            if u > 25 and mu <= 25: score -= 16.0  # pass out of the zone
            if 52 < mu < 82 and abs(mv) < 18: score += 10   # slot feed
            if u > 40 and m.y * c.y < 0 and abs(m.y) > 8: score += 9  # royal road
            if u < -25 and m.role in ("LD","RD"): score += 6
            if u > 25 and m.role in ("LD","RD"): score += 7  # low-to-high
            if self.GOALSHAPE_POINTSEQ_V2 and u > 50 \
                    and m.role in ("LD", "RD") and 28 < mu < 48 \
                    and open_ > 10:
                _cn = len({id(a) for a in self._assist_chain
                           if a is not c and a.side == c.side})
                if _cn == 0:
                    score += 12  # PS: point shot replaces solo try
            opts.append((score, m))
        if not opts: return None
        opts.sort(key=lambda z: -z[0])
        top = opts[:3]
        weights = [math.exp((s - top[0][0]) / 9.0) for s, _ in top]
        pick = self.rng_streams['decisions'].random() * sum(weights)
        for (s, m), w in zip(top, weights):
            pick -= w
            if pick <= 0: return m
        return top[0][1]

    def _pf_pass_form(self, c, recv):
        """PASSFLIGHT_V3 speed/lead geometry (pass11 laneB):
        distance-scaled speed + flight-time lead replacing flat
        48ft/s + fixed 0.35s lead. Receiver choice untouched."""
        mode = int(getattr(self, "PASSFLIGHT_V3", 0) or 0)
        dist = math.hypot(recv.x - c.x, recv.y - c.y)
        if mode >= 2:
            speed = max(52.0, min(78.0, 48.0 + 0.8 * dist))
        else:
            speed = max(48.0, min(68.0, 44.0 + 0.55 * dist))
        lead_t = min(1.1, dist / speed)
        lx, ly = recv.vx * lead_t, recv.vy * lead_t
        ll = math.hypot(lx, ly)
        if ll > 18.0:
            lx, ly = lx * 18.0 / ll, ly * 18.0 / ll
        self._pf_pass_count = getattr(self, "_pf_pass_count", 0) + 1
        return speed, (recv.x + lx, recv.y + ly)

    def _pf_flight_resolve(self, fl, recv, prev_x, prev_y):
        """PASSFLIGHT_V3 reception resolve: swept segment within
        legacy 4ft radius, or target-plane crossing resolving at
        legacy 9ft timeout radius now instead of t>2.2. Returns
        True if flight resolved (gain/loose/whistle)."""
        if self._seg_dist(recv.x, recv.y, prev_x, prev_y,
                          self.puck_x, self.puck_y) < 4.0:
            self._pf_swept_gain_count = getattr(
                self, "_pf_swept_gain_count", 0) + 1
            return self._pf_gain_or_offside(fl, recv)
        # Past the lead point along flight direction?
        vx, vy = self.puck_vx, self.puck_vy
        sp2 = vx * vx + vy * vy
        if fl["t"] <= 0.12 or sp2 <= 0:
            return False
        past = ((self.puck_x - fl["tx"]) * vx
                + (self.puck_y - fl["ty"]) * vy) / sp2
        if past < 0:
            return False
        if math.hypot(recv.x - self.puck_x,
                      recv.y - self.puck_y) < 9.0:
            self._pf_plane_gain_count = getattr(
                self, "_pf_plane_gain_count", 0) + 1
            return self._pf_gain_or_offside(fl, recv)
        self._pf_plane_miss_count = getattr(
            self, "_pf_plane_miss_count", 0) + 1
        self.puck_mode = "loose"; self._flight = None
        self.puck_vx *= 0.6; self.puck_vy *= 0.6
        return True

    def _pf_gain_or_offside(self, fl, recv):
        if fl["puck_u0"] <= 25 and (fl["recv_u0"] or 0) > 25.8 \
                and self._dir(recv.side) * recv.x > 25:
            self._whistle_offside(recv.side)
            return True
        self._gain(recv, kind="pass")
        return True

    def _plays_trap(self, side):
        """A club sitting in the 1-3-1, not one chasing the game late."""
        return (getattr(self.systems.get(side), "neutral_zone", "")
                == "nz_trap_131" and self._manpower(side) >= 0
                and not (self.period >= 3 and self._score_diff(side) < 0))

    def _trap_grip(self, c):
        """0 = no trap in front of this carrier; about 1 = a set wall of men
        who read the game; up to 1.5 with the right players, and well under 1
        with a line that isn't suited to it."""
        side = "away" if c.side == "home" else "home"
        if abs(c.x) > 30.0 \
                or not self._plays_trap(side) \
                or getattr(self._plans.get(side), "phase", "") != "neutral_defend":
            return 0.0
        d = self._dir(c.side)
        wall = [a for a in self.on_ice(side) if d * (a.x - c.x) > -4.0
                and d * (a.x - c.x) < 32.0]
        if len(wall) < 3:
            return 0.0
        read = sum(_attr(a.player, "defensive_positioning", "positioning",
                         "overall") + _attr(a.player, "anticipation",
                         "hockey_iq", "overall")
                   for a in wall) / (2.0 * len(wall))
        return max(0.4, min(1.5, 1.0 + (read - 72.0) * 0.035))

    def _pass_error(self, c, recv, lead):
        """Where the pass really goes. Hands, pressure and distance decide
        how far off it is: a short pass is nearly always on the tape, a
        60-foot one through traffic often isn't."""
        scale = self.PASS_ERROR
        if scale <= 0:
            return lead
        dist = math.hypot(lead[0] - c.x, lead[1] - c.y)
        hands = (0.6 * _attr(c.player, "passing", "overall")
                 + 0.4 * _attr(c.player, "vision", "playmaking", "passing",
                               "overall")) * c.oop_factor
        near = min((math.hypot(o.x - c.x, o.y - c.y) for o in
                    self.on_ice("away" if c.side == "home" else "home")),
                   default=99.0)
        skill = max(0.35, min(2.2, 1.0 - (hands - 75.0) * 0.030))
        sigma = scale * max(0.0, dist - 12.0) * skill
        if near < 6.0:
            sigma *= 1.35
        rng = self.rng_streams["puck"]
        return (lead[0] + rng.gauss(0.0, sigma),
                max(-41.0, min(41.0, lead[1] + rng.gauss(0.0, sigma))))

    def _reach(self, a, feet):
        """Feet of puck ``a`` can handle: soft hands take in a bad pass."""
        if self.PASS_ERROR <= 0:
            return feet
        return feet * max(0.7, min(1.35, 1.0 + (_attr(
            a.player, "puck_handling", "overall") * a.oop_factor
            - 69.0) * 0.012))

    def _pass_to(self, c, recv):
        if int(getattr(self, "PASSFLIGHT_V3", 0) or 0) >= 1:
            _pf_speed, lead = self._pf_pass_form(c, recv)
        else:
            _pf_speed = 48.0
            lead = (recv.x + recv.vx*0.35, recv.y + recv.vy*0.35)
        lead = self._pass_error(c, recv, lead)
        self._last_touch = c
        self._last_pass = {"from": c, "to": recv, "t": self.t,
                           "lateral": abs(recv.y - c.y),
                           "from_u": self._dir(c.side) * c.x}
        self._emit("pass", player=c.player, passer=c.player,
                   receiver=recv.player, team=self._team_name(c.side),
                   attacking_team=self._team_name(c.side),
                   passer_pos=(round(c.x+100.0, 1), round(c.y+42.5, 1)),
                   receiver_pos=(round(recv.x+100.0, 1),
                                 round(recv.y+42.5, 1)),
                   completed=None)
        return self._start_flight(recv, "pass", speed=_pf_speed,
                                  target=lead, origin_side=c.side)

    @staticmethod
    def _seg_dist(px,py,x1,y1,x2,y2):
        dx,dy = x2-x1,y2-y1; L2 = dx*dx+dy*dy or 1.0
        t = max(0.0,min(1.0,((px-x1)*dx+(py-y1)*dy)/L2))
        return math.hypot(px-(x1+t*dx), py-(y1+t*dy))

    def _is_rush(self, c):
        return self.t - self._entry_t[c.side] < 4.0
    def _is_rebound(self, c):
        return (self._last_save_side is not None
                and self._last_save_side != c.side
                and self.t - self._last_save_t < 2.5
                and self._gain_kind == "loose")

    def _shoot(self, c):
        d = self._dir(c.side)
        self._last_touch = c
        one_timer = bool(self._last_pass and self._last_pass["to"] is c
                         and self.t - self._gain_t < 1.3
                         and self._last_pass["lateral"] > 16)
        ctx = {"one_timer": one_timer, "rush": self._is_rush(c),
               "rebound": self._is_rebound(c), "point": c.role in ("LD","RD")}
        for k, val in ctx.items():
            if val: self.shot_kinds[k] += 1
        self.game_stats[c.pid]["shot_attempts"] += 1
        self._emit("shot", player=c.player, shooter=c.player,
                   attacking_team=self._team_name(c.side),
                   team=self._team_name(c.side),
                   shot_type=("one_timer" if ctx["one_timer"] else
                              "rebound" if ctx["rebound"] else
                              "rush" if ctx["rush"] else
                              "point" if ctx["point"] else None),
                   x=c.x+100.0, y=c.y+42.5)
        err = (100-_attr(c.player,"shooting","shot_accuracy","overall")*c.oop_factor)*0.030
        sd = self.SHOT_SPREAD + err + (0.70 if ctx["point"] else 0.0) \
            - (0.35 if one_timer else 0.0)
        ty = self.rng_streams['shooting'].gauss(0, max(0.7, sd))
        self._start_flight(None, "shot", speed=104.0, target=(89*d, ty),
                           origin_side=c.side)
        self._flight["shooter"] = c; self._flight["ctx"] = ctx

    #: What the last change is worth on a home chance.
    LAST_CHANGE = 1.02

    def _pp_edge(self, side):
        """Tonight's power play: the men, the setup and the night, and the
        setup against the kill, which Watch used to leave out."""
        if self._pp_edges is None:
            import power_play
            import tactics
            edges = power_play.tonight(self.home_team, self.away_team)
            try:
                plan = tactics.matchup_modifiers(self.home_team,
                                                 self.away_team)
            except Exception:       # a stand-in club without systems
                plan = {}
            self._pp_edges = {s: edges[s] * float(plan.get(f"{s}_pp", 1.0))
                              for s in ("home", "away")}
        return self._pp_edges[side]

    def _finish_check(self, hitter, carrier, ctx, dt):
        """Most hits don't win the puck: he finishes his check and play goes
        on. Its own dice, so the puck rolls as it did without them."""
        if self.t - self._last_finish.get(hitter.pid, -99.0) \
                < self.FINISH_REST:
            return
        rate = self.FINISH_HIT * (1.6 if abs(carrier.y) > 28 else 1.0)
        team, other = self._team(hitter.side), self._team(carrier.side)
        if self._hit_dice.random() >= rate * dt * _ce.hit_factor(
                ctx, hitter.player, carrier.player, team, other):
            return
        self._last_finish[hitter.pid] = self.t
        name = self._team_name(hitter.side)
        self.game_stats[hitter.pid]["hits"] += 1
        self.team_stats[name]["hits"] += 1
        self._emit("hit", player=hitter.player, victim=carrier.player,
                   hitting_player=hitter.player,
                   target_player=carrier.player, result="finished",
                   team=name)

    def _rate(self):
        """The Scoring Rate slider, as in every other engine. The league is
        handed over after the sim is built, so it is read at a shot."""
        if self._scoring_rate is None:
            from simulation import resolve_engine_scoring_rate
            self._scoring_rate = resolve_engine_scoring_rate(
                None, getattr(self, "league", None))
        return self._scoring_rate

    def _shot_probability(self, shooter, ctx, dist, angle, screen_all,
                          screen_att, pressure_ft, goalie, pp,
                          deflected=False):
        """Goal probability for an on-net shot (pass4 laneB bundle).
        Pure in its inputs (no RNG): guard tests pin each lever's
        direction. Flags off reproduce the legacy conversion exactly."""
        xg = self.XG_BASE*math.exp(-dist/34.0)*(1.0-angle*0.50)
        xg *= getattr(self, "_parity_mult", {}).get(shooter.side, 1.0)
        xg *= self._rate()
        xg *= 0.82 + (self._skill(shooter, "finish")*shooter.oop_factor-70)*0.008
        if self.CONV_QUALITY_V2:
            # Only attacking bodies screen their own goalie; the legacy
            # count credited a set goalie + box defenders as a screen.
            xg *= 1.0 + min(self.XG_SCREEN_CAP,
                            screen_att*self.XG_SCREEN_PER)
            if pressure_ft < self.XG_PRESSURE_RANGE:
                xg *= (self.XG_PRESSURE_FLOOR
                       + (1.0-self.XG_PRESSURE_FLOOR)
                       * pressure_ft/self.XG_PRESSURE_RANGE)
        else:
            xg *= 1.0 + max(0, screen_all-2)*0.08
        if self.CONV_CONTEXT_V2:
            excess = []
            if ctx.get("one_timer"): excess.append(self.CTX_ONE_TIMER-1.0)
            if ctx.get("rebound"): excess.append(self.CTX_REBOUND-1.0)
            if ctx.get("rush"): excess.append(self.CTX_RUSH-1.0)
            xg *= self._home_ice[shooter.side]
            if pp:
                excess.append(self.CTX_PP-1.0)
                xg *= self._pp_edge(shooter.side)
            if excess:
                excess.sort(reverse=True)
                xg *= 1.0 + excess[0] + self.CTX_DAMP*sum(excess[1:])
        else:
            if ctx.get("one_timer"): xg *= 1.45
            if ctx.get("rebound"): xg *= 1.50
            if ctx.get("rush"): xg *= 1.25
            if pp: xg *= 1.9  # PP quality (seam/screen)
        if goalie is None or not goalie.on_ice:
            xg = max(xg, 0.78 if dist < 70 else 0.45)  # empty net
        elif self.CONV_SAVE_V2:
            xg *= 1.0 - (self._skill(goalie, "save")*goalie.oop_factor-70) \
                * self.GOALIE_SKILL_SLOPE
            # Positioning: lateral offset from the shot line (shooter
            # to net centre) at the goalie's depth. Set on the line
            # saves more; beaten across concedes more.
            d = self._dir(shooter.side)
            span = 89*d - shooter.x
            if abs(span) > 1.0:
                line_y = shooter.y + (0.0-shooter.y) \
                    * (goalie.x-shooter.x)/span
                offset = abs(goalie.y - line_y)
                xg *= max(self.GOALIE_POS_LO, min(self.GOALIE_POS_HI,
                          1.0 + (offset-2.5)*self.GOALIE_POS_COEF))
        else:
            xg *= 1.0 - (self._skill(goalie, "save")*goalie.oop_factor-70)*0.006
        if deflected and self.CONV_DEFLECTION_V2:
            xg *= self.DEFLECT_XG_MULT
        return max(0.012, min(0.82, xg))

    #: League mean of the single attribute minus league mean of the
    #: composite, so scoring keeps its level while skill reads the whole
    #: toolkit (measured on 600 skaters and 64 goalies).
    SKILL_OFFSET = {"finish": 3.4, "save": 3.1}

    def _skill(self, agent, what):
        """Finishing or save composite on the old attribute's scale."""
        read = (shooter_skill_composite if what == "finish"
                else goalie_skill_composite)
        return read(agent.player) + self.SKILL_OFFSET[what]

    def _team(self, side):
        return self.home_team if side == "home" else self.away_team

    def _context(self):
        """Circumstance for the shared composite battles, brought up to
        date: score, clock and everyone's legs."""
        ctx = self._composite_ctx
        ctx.home_score, ctx.away_score = (self.home_score,
                                          self.away_score)
        ctx.period, ctx.clock = self.period, self.clock
        for a in self.agents:
            if a.on_ice:
                pool = (ctx.goaltender_fatigue if a.role == "G"
                        else ctx.player_fatigue)
                pool[a.pid] = 100.0 * (1.0 - a.fatigue)
                ctx.slot_factor[a.pid] = a.oop_factor
        return ctx

    def _win_battle(self, first, men):
        """Two men on a puck along the wall: first there usually keeps
        it, unless the other one is simply better at this."""
        rival = min((a for a in men if a.side != first.side),
                    key=lambda a: math.hypot(a.x-self.puck_x,
                                             a.y-self.puck_y))
        edge = _ce.puck_battle_factor(
            self._context(), first.player, rival.player,
            self._team(first.side), self._team(rival.side))
        lost = self.rng_streams['puck'].random() < (1.0 - edge) * 4.0
        return rival if lost else first

    def _moments_ago(self, mark, side, seconds):
        """Did ``side`` win the puck this way in the last few seconds?"""
        when, who = self._marks.get(mark, (-99.0, None))
        return who == side and self.t - when <= seconds

    def _composite_strength(self, side):
        edge = self._penalty_edge(side)
        return ("pp2" if edge >= 2 else "pp" if edge > 0 else
                "sh" if edge < 0 else "ev")

    def _feeder(self, shooter):
        """The team-mate whose pass set this shot up."""
        last = self._last_pass
        if last and last["to"] is shooter and self.t - last["t"] < 4.0:
            return last["from"].player
        return None

    def _composite_shot(self, shooter, ctx, goalie, pp, deflected):
        """The shared shot battle: same decision as the full sim."""
        opp = "away" if shooter.side == "home" else "home"
        men = sorted(self.on_ice(opp), key=lambda a: math.hypot(
            a.x - shooter.x, a.y - shooter.y))
        mates = self.on_ice(shooter.side)
        empty = goalie is None or not goalie.on_ice
        if ctx.get("rebound"):
            kind = "rebound"
        elif deflected:
            kind = "netfront"
        elif ctx.get("rush"):
            back = sum(1 for a in men if self._dir(shooter.side)
                       * (a.x - shooter.x) > 0)
            ahead = sum(1 for a in mates if self._dir(shooter.side)
                        * (a.x - shooter.x) > -15)
            alone = not men or math.hypot(
                men[0].x - shooter.x, men[0].y - shooter.y) > 18
            kind = ("breakaway" if back == 0 and alone else
                    "odd_man" if ahead > back + 1 else "rush")
        elif ctx.get("one_timer"):
            kind = "one_timer"
        else:
            kind = "point" if ctx.get("point") else "shot"
        factor, name = _ce.shot_factor(
            self._context(), shooter.player,
            None if empty else goalie.player, [a.player for a in men],
            self._team(shooter.side), self._team(opp), kind=kind,
            strength=self._composite_strength(shooter.side),
            passer=self._feeder(shooter),
            strike=self._moments_ago("strike", shooter.side, 5.0),
            set_play=self._moments_ago("draw", shooter.side, 5.0),
            empty_net=empty, three_on_three=self._is_reg_ot(),
            attackers=[a.player for a in mates],
            location="point" if kind == "point" else "slot")
        if not self._tonight:  # who has it tonight and who does not
            self._tonight = roll_consistency_factors(
                [a.player for a in self.agents], self.rng_streams["decisions"])
        factor *= consistency_conversion_mult(
            self._tonight, shooter.player, None if empty else goalie.player)
        factor *= self.fight_night.spark(self._team(shooter.side))
        self.scenario_counts[name] = self.scenario_counts.get(name, 0) + 1
        return factor

    def _freeze_probability(self, goalie, xg):
        """Save outcome (pass4 laneB): low-danger shots are smothered,
        slot shots spill; rebound_control is read, not decorative."""
        if not self.CONV_REBOUND_V2:
            return 0.36
        rc = _attr(goalie.player, "rebound_control", "goaltending",
                   "overall") if goalie is not None else 70.0
        return max(0.18, min(0.68, self.FREEZE_BASE + (rc-70)*0.006
                             + (0.10-xg)*0.9))

    def _resolve_shot(self, shooter, ctx=None):
        ctx = ctx or {}
        side = shooter.side; d = self._dir(side)
        opp = "away" if side == "home" else "home"
        goalie = self.goalies[opp]
        dist = math.hypot(89*d-shooter.x, shooter.y)
        angle = abs(math.atan2(shooter.y, max(1.0, 89-d*shooter.x)))
        screen = sum(1 for a in self.agents if a.on_ice
                     and abs(a.x-89*d) < 16 and abs(a.y) < 9)
        screen_att = sum(1 for a in self.agents if a.on_ice
                         and a.side == side and a.role != "G"
                         and abs(a.x-89*d) < 16 and abs(a.y) < 9)
        pressure_ft = min((math.hypot(a.x-shooter.x, a.y-shooter.y)
                           for a in self.agents
                           if a.on_ice and a.side == opp and a.role != "G"),
                          default=99.0)
        pp = self._penalty_edge(side) > 0
        xg = self._shot_probability(shooter, ctx, dist, angle, screen,
                                    screen_att, pressure_ft, goalie, pp)
        on_net = abs(self.puck_y) <= 3.0
        _deflected = False
        if not on_net and self.CONV_DEFLECTION_V2:
            # A tip needs an attacking stick in the lane; the rescued
            # puck is a redirected miss, priced below a clean look.
            if screen_att >= 1 and \
                    self.rng_streams['shooting'].random() < self.DEFLECT_RESCUE_P:
                on_net = _deflected = True
                if self.PPAG_LEDGER_V2:
                    # Tip touch booked: nearest attacking screen body
                    # redirected it (assist credit; scorer stays the
                    # shooter -- attribution residual, REPORT pass5).
                    _tips = [a for a in self.agents if a.on_ice
                             and a.side == side and a.role != "G"
                             and a is not shooter
                             and abs(a.x-89*d) < 16 and abs(a.y) < 9]
                    if _tips:
                        _tip = min(_tips, key=lambda a: math.hypot(
                            a.x-self.puck_x, a.y-self.puck_y))
                        if not self._assist_chain or \
                                self._assist_chain[-1] is not shooter:
                            self._assist_chain = \
                                (self._assist_chain + [shooter])[-6:]
                        self._assist_chain = \
                            (self._assist_chain + [_tip])[-6:]
                        self._chain_side = side
                xg = self._shot_probability(
                    shooter, ctx, dist, angle, screen, screen_att,
                    pressure_ft, goalie, pp, deflected=True)
        elif not on_net and screen >= 3 and self.rng_streams['shooting'].random() < 0.30:
            on_net = True  # deflection through traffic
        xg = min(0.82, xg * self._composite_shot(
            shooter, ctx, goalie, pp, _deflected))
        _grade = "a" if xg >= 0.14 else "b" if xg >= 0.07 else "c"
        self._shot_grades[side][_grade] += 1
        scored = on_net and self.rng_streams['shooting'].random() < xg
        if not (scored or (goalie and goalie.on_ice)):
            # At an empty net it goes in or it is no shot on goal (NHL).
            on_net = False
        if not on_net:
            # Wide of the net is toward the glass/netting; a miss
            # just past the post stays in play off the boards.
            if self.rng_streams['shooting'].random() < (0.42 if abs(self.puck_y) > 7
                                    else 0.14):
                # over the glass / into the netting: DZ draw (stoppage
                # completeness; faceoff volume toward NHL ~58)
                self.game_stats[shooter.pid]["missed_shots"] += 1
                self.stoppages["over_glass"] += 1
                self._emit("puck_over_glass", team=self._team_name(side),
                           cause="missed_shot")
                self._faceoff((d*69, 22 if shooter.y >= 0 else -22))
                return
            self.game_stats[shooter.pid]["missed_shots"] += 1
            self._emit("missed_shot", player=shooter.player, shooter=shooter.player,
                       attacking_team=self._team_name(side),
                       team=self._team_name(side),
                       shooter_pos=(round(shooter.x+100.0, 1),
                                    round(shooter.y+42.5, 1)),
                       quality=round(xg, 3),
                       shot_type=("one_timer" if ctx.get("one_timer") else
                                  "rebound" if ctx.get("rebound") else
                                  "rush" if ctx.get("rush") else
                                  "point" if ctx.get("point") else None))
            self.puck_mode = "loose"; self._flight = None; return
        self.xg_for[side] += xg
        if _grade in ("a", "b"):
            try:
                _hf = int(self._cur["home"]["F"]); _af = int(self._cur["away"]["F"])
                _row = self._matchup_chances.setdefault(
                    (_hf, _af), {"hd":0,"hd_a":0,"md":0,"md_a":0,"gf":0,"ga":0})
                _col = "hd" if _grade == "a" else "md"
                _row[_col if side == "home" else _col + "_a"] += 1
            except Exception:
                pass
        self.shots[side] += 1; self.game_stats[shooter.pid]["shots_on_goal"] += 1
        self.team_stats[self._team_name(side)]["shots"] += 1
        if goalie and goalie.on_ice:
            self.game_stats[goalie.pid]["shots_against"] += 1
        if scored:
            self._goal(shooter, goalie, ctx=ctx, quality=xg)
        else:
            if goalie and goalie.on_ice:
                self.saves[opp] += 1; self.game_stats[goalie.pid]["saves"] += 1
            # A pulled goalie stopped nothing, so the event names nobody.
            self._emit("save", player=shooter.player,
                       shooter=shooter.player,
                       goalie=(goalie.player if goalie and goalie.on_ice
                               else None),
                       attacking_team=self._team_name(side),
                       defending_team=self._team_name(opp),
                       team=self._team_name(opp),
                       shooter_pos=(round(shooter.x+100.0, 1),
                                    round(shooter.y+42.5, 1)),
                       quality=round(xg, 3),
                       shot_type=("one_timer" if ctx.get("one_timer") else
                                  "rebound" if ctx.get("rebound") else
                                  "rush" if ctx.get("rush") else
                                  "point" if ctx.get("point") else None))
            self._last_save_t = self.t; self._last_save_side = opp
            _crash = min((a for a in self.on_ice(side) if a is not shooter),
                         key=lambda a: math.hypot(a.x-89*d, a.y),
                         default=None)
            if self.rng_streams['shooting'].random() < \
                    self._freeze_probability(goalie, xg) \
                    * _ce.rebound_control_factor(
                        self._context(), goalie and goalie.player,
                        _crash and _crash.player, self._team(opp),
                        self._team(side)):
                self._emit("goalie_freeze", goalie=goalie.player if goalie else None,
                           team=self._team_name(opp))
                self._faceoff((d*69, 22 if self.puck_y >= 0 else -22))
            else:
                if self.CONV_REBOUND_V2:
                    # Controlled spill to the nearest boards/corner,
                    # not back into the slot at full speed.
                    sgn = 1.0 if self.puck_y >= 0 else -1.0
                    ang = sgn*self.rng_streams['shooting'].uniform(
                        self.REBOUND_SPILL_ANGLE_LO,
                        self.REBOUND_SPILL_ANGLE_HI)
                    spd = self.REBOUND_SPILL_SPEED
                else:
                    ang = self.rng_streams['shooting'].uniform(-0.9, 0.9)
                    spd = 28
                self.puck_vx = -d*math.cos(ang)*spd
                self.puck_vy = math.sin(ang)*spd
                self.puck_mode = "loose"; self._flight = None
                # Rebound: _last_touch is the shooter, so the ledger
                # appends him behind the original passer on the next
                # teammate gain (primary + secondary, NHL scoring).
                # The old chain=[shooter] erased the secondary.

    def _goal(self, shooter, goalie, ctx=None, quality=None):
        side = shooter.side
        if side == "home": self.home_score += 1
        else: self.away_score += 1
        tn = self._team_name(side)
        self.team_stats[tn]["goals"] += 1
        gs = self.game_stats[shooter.pid]; gs["goals"] += 1
        opp = "away" if side == "home" else "home"
        pen_against = len(self._active_pens(opp)) > len(self._active_pens(side))
        shorthanded = len(self._active_pens(side)) > len(self._active_pens(opp))
        # Delayed penalty on a goal (Rule 26, pass7 laneB spec d,
        # mirror bulk/NHL): a minor is washed out, a delayed
        # double-minor reduces to a single minor assessed after the
        # goal faceoff, a major is assessed in full. Washing the
        # double entirely was the pass6 definition defect.
        _deferred_delayed = None
        if self._delayed and self._delayed["side"] != side:
            _dcall = self._delayed
            if _dcall["kind"] == "double":
                _deferred_delayed = dict(_dcall, kind="minor",
                                         minutes=2)
            elif _dcall["kind"] == "major":
                _deferred_delayed = _dcall
            self._end_delayed(apply=False)
        if pen_against:
            gs["power_play_goals"] += 1; self.team_stats[tn]["power_play_goals"] += 1
            # Terminate ONE minor (double-minor stages); majors served full.
            cand = [q for q in self._active_pens(opp)
                    if q["kind"] in ("minor", "double")]
            if cand:
                q = min(cand, key=lambda q: q["until"])
                if q["kind"] == "double" and q["until"] - self.t > 120:
                    q["until"] -= 120.0; q["kind"] = "minor"
                else:
                    self.penalties.remove(q)
                    self._returning.append(q["agent"])
                self._restore_strength()
                self._observe_pp_sequences()
        if shorthanded:
            gs["shorthanded_goals"] += 1
        if goalie is not None and not goalie.on_ice:
            gs["empty_net_goals"] += 1
        try:
            _hf = int(self._cur["home"]["F"]); _af = int(self._cur["away"]["F"])
            _row = self._matchup_chances.setdefault(
                (_hf, _af), {"hd":0,"hd_a":0,"md":0,"md_a":0,"gf":0,"ga":0})
            _row["gf" if side == "home" else "ga"] += 1
        except Exception:
            pass
        self._goal_seq.append((side, shooter.pid))
        self._goal_goalies.append(tuple(
            self.goalies[s].pid if self.goalies.get(s) else None
            for s in ("home", "away")))
        assists = []
        # Primary assist first (chain is oldest -> newest touch).
        # Pass5 A: last two DISTINCT non-shooter teammates; legacy
        # took chain[-2:] then filtered (give-and-go lost secondary).
        _chain = (self._assist_chain if self.PPAG_LEDGER_V2
                  else self._assist_chain[-2:])
        for a in reversed(_chain):
            if len(assists) >= 2:
                break
            if a is not shooter and a.side == side and a not in assists:
                assists.append(a); self.game_stats[a.pid]["assists"] += 1
                if pen_against: self.game_stats[a.pid]["power_play_assists"] += 1
                if shorthanded: self.game_stats[a.pid]["shorthanded_assists"]+=1
        if not pen_against:  # NHL: no plus/minus on power-play goals
            for a in self.on_ice(side): self.game_stats[a.pid]["plus_minus"] += 1
            for a in self.on_ice(opp):
                self.game_stats[a.pid]["plus_minus"] -= 1
        if goalie and goalie.on_ice: self.game_stats[goalie.pid]["goals_against"] += 1
        self.notable_events.append({"player":shooter.player,"event":"Goal",
            "period":self.period,"team":tn,
            "details":f"{_name(shooter.player)} goal"})
        self.game_log.append(f"P{self.period} {_name(shooter.player)} scores ({tn})")
        _ctx_g = ctx or {}
        self._emit("goal", player=shooter.player, scorer=shooter.player,
                   shooter=shooter.player, scoring_team=tn, team=tn,
                   empty_net=bool(goalie is not None and not goalie.on_ice),
                   strength=("en" if goalie is not None
                             and not goalie.on_ice else
                             "pp" if pen_against else
                             "sh" if shorthanded else "ev"),
                   shot_type=("one_timer" if _ctx_g.get("one_timer") else
                              "rebound" if _ctx_g.get("rebound") else
                              "rush" if _ctx_g.get("rush") else
                              "point" if _ctx_g.get("point") else None),
                   quality=(round(quality, 3)
                            if quality is not None else None),
                   x=shooter.x+100.0, y=shooter.y+42.5,
                   goalie=goalie.player if goalie else None,
                   assists=[a.player for a in assists])
        night, told = self._context(), len(self.fight_night.story)
        night.scored(shooter.player, self._team(side),
                     [a.player for a in self.on_ice(opp)])
        self.game_log.extend(text for _, text in night.story[told:])
        # Tied it with the goalie pulled: restore.
        if self.home_score == self.away_score and self.coach[side]["goalie_pull"]:
            self.pull_goalie(side, False)
        # Relief: a starter beaten 5 times gets the hook (once per
        # team; the backup's appearance/line then book normally).
        if goalie is not None and goalie.on_ice and self.period <= 3 \
                and opp not in self._relieved \
                and self.game_stats[goalie.pid]["goals_against"] >= 5 \
                and self.swap_goalie(opp):
            self._relieved.add(opp)
        self._faceoff((0.0, 0.0))
        if _deferred_delayed is not None:
            # Reduced double / major assessed now; goal faceoff was
            # the whistle, no second draw.
            self._apply_penalty(_deferred_delayed, faceoff=False)

    def _restore_strength(self):
        for side in ("home", "away"):
            target = self._target_skaters(side)
            men = self.on_ice(side)
            if len(men) < target:
                from_box = [a for a in self._returning if a.side == side]
                cands = list(from_box)
                self._returning = [a for a in self._returning
                                   if a.side != side]
                unit = (self.units[side][f"F{self._cur[side]['F']}"]
                        + self.units[side][f"D{self._cur[side]['D']}"])
                cands += [a for a in unit if not a.on_ice and a not in cands]
                bench = sorted([a for a in self.agents if a.side == side
                                and not a.on_ice and a.role != "G"
                                and a not in cands],
                               key=lambda a: -(_overall(a.player) or 0))
                cands += bench
                for a in cands[:target-len(men)]:
                    a.on_ice = True; a.changing = False; a.shift_t = 0.0
                    # Culprits rejoin from the penalty box, others bench gate
                    a.x, a.y = ((0.0, -38.0 if side == "home" else 38.0)
                                if a in from_box else self._bench_gate(side))
            elif len(men) > target:
                excess = sorted(men, key=lambda a: (
                    0 if a.extra else 1, -a.line))
                for a in excess[:len(men)-target]:
                    a.on_ice = False; a.changing = True; a.extra = False
                    if self.carrier is a:
                        self._last_touch = a
                        self.carrier = None; self.puck_mode = "loose"
        self._plan_t = 0.0

    # ---------- main step ----------
    def step(self, dt=DT):
        """Fixed-timestep accumulator (pass3, research-fix principle 3).

        Caller dt is presentation/coaching cadence, NOT simulation
        resolution: it accumulates and only whole canonical DT substeps
        execute, remainder carried.  step(0.05)x2 == step(0.1) ==
        step(0.2)/2 exactly (same substeps, same RNG stream draws), so
        a perf/presentation change can no longer be a calibration
        change.  dt is clamped to [0, 1.0]s per call as a spiral guard;
        sub-DT calls may execute zero substeps and return the current
        frame (rendering interpolates; state truth is the substep).
        """
        if self.done: return None
        if isinstance(dt, bool) or not isinstance(dt, (int, float)):
            raise TypeError("dt must be a number, got %r" % (dt,))
        if dt != dt or dt in (float("inf"), float("-inf")) or dt < 0:
            raise ValueError("dt must be finite and >= 0, got %r" % (dt,))
        self._step_accum += min(1.0, float(dt))
        frame = None
        # Epsilon guards float chunking (0.05+0.05) without ever
        # executing a substep the caller has not paid for in time.
        while self._step_accum >= self.DT - 1e-9 and not self.done:
            self._step_accum = max(0.0, self._step_accum - self.DT)
            frame = self._step_fixed(self.DT)
        return frame if frame is not None else self._frame()

    def _step_fixed(self, dt=DT):
        if self.done: return None
        assert dt == self.DT, "canonical substep only"
        # Canonical dwell segment (ledger v2): pre-step territorial
        # state, reference = home.  Stoppage seconds are decomposed
        # separately and excluded from zone shares by the ledger.
        _u_home = self._dir("home") * self.puck_x
        self._dwell.add(
            dt,
            "OZ" if _u_home > 25 else "DZ" if _u_home < -25 else "NZ",
            "stoppage" if self._stoppage_t > 0 else
            "for" if self.carrier is not None
            and self.carrier.side == "home" else
            "against" if self.carrier is not None else "loose")
        if self._stoppage_t > 0:
            # The whistle has gone: neither the game clock nor a penalty
            # runs until the puck is dropped.
            for q in self.penalties:
                q["until"] += dt
        else:
            self.clock -= dt
        self.t += dt
        # Zone accounting, territorial ends (period-flip proof)
        u_home = self._dir("home") * self.puck_x
        self.zone_time["home" if u_home < -25 else
                       "away" if u_home > 25 else "neutral"] += dt
        if self.carrier: self.poss_time[self.carrier.side] += dt
        if self._stoppage_t > 0:
            self._stoppage_t -= dt
            if self._stoppage_t <= 0:
                self._no_change = {"home": False, "away": False}
                self._plan_t = 0.0
            return self._frame()
        expired = [q for q in self.penalties if q["until"] <= self.t]
        if expired:
            self.penalties = [q for q in self.penalties if q["until"] > self.t]
            for q in expired:
                self._returning.append(q["agent"])
                self._emit("penalty_expired", player=q["agent"].player,
                           team=self._team_name(q["side"]))
            self._restore_strength()
            self._observe_pp_sequences()
        self._maybe_penalty(dt)
        self._maybe_fight(dt)
        self._refresh_plans()
        self._decision_t -= dt
        if self.carrier is not None and self._decision_t <= 0:
            u = self._dir(self.carrier.side) * self.carrier.x
            if u > 25:
                self._decision_t = self.rng_streams['decisions'].uniform(0.34, 0.60)
            elif u > -25:
                self._decision_t = self.rng_streams['decisions'].uniform(0.60, 0.95)
            else:
                self._decision_t = self.rng_streams['decisions'].uniform(0.65, 1.10)
            self._carrier_decide()
        self._move_puck(dt)
        if self._stoppage_t <= 0:      # a whistle may have blown in flight
            self._check_rules()
            self._move_agents(dt)
            self._lc_t = getattr(self, "_lc_t", 0.0) - dt
            if self._lc_t <= 0:
                self._lc_t = 0.5
                self._line_changes(dt)
        self._sample_metrics(dt)
        if self.clock <= 0:
            self._end_period()
        if self.pbp_listeners and int(round(self.t*10)) % 2 == 0:
            self._emit("skate", **self._skate_snapshot())
        return self._frame()

    def _sample_metrics(self, dt):
        self._metric_t -= dt
        if self._metric_t > 0: return
        self._metric_t = 1.0
        men = [a for a in self.agents if a.on_ice and a.role != "G"]
        if len(men) < 4: return
        nn, tm = [], []
        for a in men:
            nn.append(min(math.hypot(a.x-b.x, a.y-b.y)
                          for b in men if b is not a))
            mates = [b for b in men if b is not a and b.side == a.side]
            if mates:
                tm.append(min(math.hypot(a.x-b.x, a.y-b.y) for b in mates))
        self._nn_sum += sum(nn)/len(nn)
        self._tm_nn_sum += sum(tm)/len(tm) if tm else 0.0
        self._cluster_sum += sum(1 for v in nn if v < 6.0)/len(nn)
        self._cluster9_sum += sum(1 for v in nn if v < 9.0)/len(nn)
        for side in ("home", "away"):
            sm = [a for a in men if a.side == side]
            if len(sm) >= 3:
                mx = sum(a.x for a in sm)/len(sm)
                my = sum(a.y for a in sm)/len(sm)
                self._spread_x += math.sqrt(
                    sum((a.x-mx)**2 for a in sm)/len(sm)) / 2
                self._spread_y += math.sqrt(
                    sum((a.y-my)**2 for a in sm)/len(sm)) / 2
        self._cluster_n += 1

    _INFRACTIONS = [("tripping", 18), ("hooking", 16), ("holding", 12),
                    ("interference", 12), ("slashing", 10),
                    ("cross-checking", 8), ("high-sticking", 8),
                    ("boarding", 5), ("delay of game", 4),
                    ("roughing", 4), ("too many men", 3)]
    def _maybe_penalty(self, dt):
        # ~5.5-6 calls/game total; multiple simultaneous allowed (5v3),
        # min 3 skaters, defending team likelier, discipline-weighted.
        import game_intensity
        rate = 0.0016 * (0.8 if self.is_playoff else 1.0) \
            * game_intensity.whistles(self.fight_night)
        if self.rng_streams['penalties'].random() >= dt * rate or self._delayed:
            return
        if self.carrier is not None and self.rng_streams['penalties'].random() < 0.65:
            side = "away" if self.carrier.side == "home" else "home"
        else:
            side = self.rng_streams['penalties'].choice(["home", "away"])
        if len(self._active_pens(side)) >= 2:
            return
        men = self.on_ice(side)
        if len(men) <= 3:
            return
        def weight(a):
            disc = _attr(a.player, "discipline", default=70.0)
            other = "away" if side == "home" else "home"
            victim = (self.carrier.player if self.carrier is not None
                      and self.carrier.side == other else None)
            return max(0.2, 1.0 + (70-disc)*0.03
                       + (a.aggressiveness-50)*0.008) * _ce.penalty_factor(
                           self._context(), a.player, victim,
                           self._team(side), self._team(other))
        culprit = self.rng_streams['penalties'].choices(men, weights=[weight(a) for a in men])[0]
        names = [n for n, _ in self._INFRACTIONS]
        infraction = self.rng_streams['penalties'].choices(
            names, weights=[w for _, w in self._INFRACTIONS])[0]
        kind, minutes = "minor", 2
        r = self.rng_streams['penalties'].random()
        if infraction == "high-sticking" and r < 0.35:
            kind, minutes = "double", 4
        elif infraction == "boarding" and r < 0.30:
            kind, minutes = "major", 5
        elif r < 0.02:
            kind, minutes = "misconduct", 10
        call = {"side": side, "agent": culprit, "kind": kind,
                "minutes": minutes, "infraction": infraction}
        # Delayed penalty: offending team doesn't have it -> arm up,
        # extra attacker, whistle on their touch, goal washes the minor.
        if self.carrier is not None and self.carrier.side != side \
                and kind in ("minor", "double") and self.rng_streams['penalties'].random() < 0.85:
            self._delayed = call
            other = "away" if side == "home" else "home"
            self._delayed_extra = not self.coach[other]["goalie_pull"]
            if self._delayed_extra:
                self.pull_goalie(other, True, cause="delayed_penalty")
            self._emit("delayed_penalty", player=culprit.player,
                       team=self._team_name(side), infraction=infraction)
            return
        self._apply_penalty(call, faceoff=True)

    #: Seconds of play between looks at whether somebody has had enough.
    FIGHT_LOOK = 5.0
    def _maybe_fight(self, dt):
        """Fights and payback, by the rules every engine shares
        (fight_night, physicality). Even strength only."""
        self._fight_t = getattr(self, "_fight_t", 0.0) + dt
        if self._fight_t < self.FIGHT_LOOK:
            return
        # Time spent short-handed or stopped is not lost: it waits for
        # the next even shift.
        if self._stoppage_t > 0 or self._delayed or self._active_pens() \
                or any(c["goalie_pull"] for c in self.coach.values()):
            return
        waited, self._fight_t = self._fight_t, 0.0
        self._context()
        men = {s: self.on_ice(s) for s in ("home", "away")}
        self.fight_night.goalies = {
            self._team_name(s): self.goalies[s].player
            for s in men if self.goalies.get(s)}
        for bout in self.fight_night.tick(
                waited, [a.player for a in men["home"]],
                [a.player for a in men["away"]]):
            self._drop_the_gloves(bout, men)
        brawl = self.fight_night.brawl
        if brawl and not brawl.get("shown"):
            brawl["shown"] = True
            self._emit("brawl", home_team=self.home_name,
                       away_team=self.away_name,
                       pairs=[(_name(h), _name(a))
                              for h, a in brawl["pairs"]])
            self.game_log.append(next(
                text for _, text in reversed(self.fight_night.story)
                if text.startswith("LINE BRAWL")))

    def _drop_the_gloves(self, bout, men):
        """Five minutes each. Both sit and nobody is a man short."""
        first = ("home" if bout["team"] is self.home_team else "away")
        for man in (bout["player"], bout["opponent"]):
            agent = next(a for s in men.values() for a in s
                         if a.player is man)
            name = self._team_name(agent.side)
            self.penalties.append({
                "side": agent.side, "until": self.t + 300.0, "agent": agent,
                "kind": "fighting", "minutes": 5, "manpower": False,
                "infraction": "fighting"})
            agent.on_ice = agent.changing = False
            self.team_stats[name]["penalty_minutes"] += 5
            self.game_stats[agent.pid]["penalty_minutes"] += 5
            self.game_stats[agent.pid]["penalties"] += 1
        winner, club = bout["winner"], bout["winner_team"]
        self._emit("fight", player=bout["player"],
                   team=self._team_name(first), opponent=bout["opponent"],
                   winner=winner, method=bout["method"],
                   winner_team=club and club.team_name)
        self.game_log.append(
            f"FIGHT: {_name(bout['player'])} and {_name(bout['opponent'])} "
            + ("fight to a draw." if winner is None else
               f"drop the gloves. {_name(winner)} takes it."))
        self._restore_strength()
        self._faceoff((0.0, 0.0))

    def _end_delayed(self, apply=True):
        call, self._delayed = self._delayed, None
        other = "away" if call["side"] == "home" else "home"
        if getattr(self, "_delayed_extra", False) \
                and self.coach[other]["goalie_pull"]:
            self.pull_goalie(other, False)
        self._delayed_extra = False
        if apply:
            self._apply_penalty(call, faceoff=True)

    def _apply_penalty(self, call, faceoff=False):
        side, culprit = call["side"], call["agent"]
        manpower = call["kind"] != "misconduct"
        self.penalties.append({
            "side": side, "until": self.t + call["minutes"]*60.0,
            "agent": culprit, "kind": call["kind"],
            "minutes": call["minutes"], "manpower": manpower,
            "infraction": call["infraction"]})
        culprit.on_ice = False; culprit.changing = False
        if self.carrier is culprit:
            self._last_touch = culprit
            self.carrier = None; self.puck_mode = "loose"
        tn = self._team_name(side)
        other = "away" if side == "home" else "home"
        self.team_stats[tn]["penalty_minutes"] += call["minutes"]
        if manpower:
            self.team_stats[self._team_name(other)][
                "power_play_opportunities_per_penalty_raw"] += 1
        gs = self.game_stats[culprit.pid]
        gs["penalty_minutes"] += call["minutes"]; gs["penalties"] += 1
        self._emit("penalty", player=culprit.player, team=tn,
                   minutes=call["minutes"], infraction=call["infraction"],
                   kind=call["kind"])
        self._special_units(side, other)
        self._restore_strength()
        self._observe_pp_sequences()
        if faceoff and self.clock > 0:
            d = self._dir(side)
            self._faceoff((-d*69.0, 22.0 if self.puck_y >= 0 else -22.0))

    def _observe_pp_sequences(self):
        """Sync canonical PP opportunities from the shared advantage-
        sequence tracker after a manpower change.  Emits a
        power_play_start event when a sequence starts, so the event
        ledger is the truth and team_stats is its projection.
        Returns the side whose sequence started, or None."""
        before = dict(self._pp_sequences.opportunities)
        self._pp_sequences.observe_penalties(
            self.period, self.is_playoff,
            len(self._active_pens("home")),
            len(self._active_pens("away")))
        started = None
        for side in ("home", "away"):
            self.team_stats[self._team_name(side)][
                "power_play_opportunities"] = \
                self._pp_sequences.opportunities[side]
            if self._pp_sequences.opportunities[side] > before[side]:
                started = side
        if started is not None:
            self._emit("power_play_start",
                       team=self._team_name(started))
        return started

    def canonical_metrics_block(self):
        """Ledger-validated canonical counts + dwell segments for
        this game (definitions_ledger.make_canonical_block).  Stats
        are projections of the event/state ledger; raw counters ride
        along under raw_noncanonical names only."""
        sums = {k: 0 for k in ("goals", "assists", "shots_on_goal",
                               "shot_attempts", "faceoff_wins")}
        for line in self.game_stats.values():
            for k in sums:
                sums[k] += int(line.get(k, 0) or 0)
        counts = {
            "games": 1,
            "goals_player_credited": sums["goals"],
            "assists": sums["assists"],
            "shots_on_goal": sums["shots_on_goal"],
            "shot_attempts": sums["shot_attempts"],
            "faceoff_draws": sums["faceoff_wins"],
            "offsides": int(self.stoppages["offside"]),
            "pp_goals": sum(v["power_play_goals"]
                            for v in self.team_stats.values()),
            "pp_opportunities": sum(
                v["power_play_opportunities"]
                for v in self.team_stats.values()),
            "entries_controlled": sum(
                self.controlled_entries.values()),
            "entries_dump": sum(self.dump_entries.values()),
        }
        raw = {
            "power_play_opportunities_per_penalty": {
                n: v["power_play_opportunities_per_penalty_raw"]
                for n, v in self.team_stats.items()},
            "zone_time_stoppage_included": dict(self.zone_time),
            "poss_time_carrier_only": dict(self.poss_time),
            "stoppages": dict(self.stoppages),
        }
        return _dl.make_canonical_block(
            "spatial", counts, segments=self._dwell.segments(),
            raw_noncanonical=raw)

    def _special_units(self, pk_side, pp_side):
        """PP1 personnel for the power play, best defensive unit to kill."""
        if not self.coach[pp_side]["line"]:
            # Accepted PP1 role request: his ES line is the PP line.
            pp_line = 1
            try:
                for ln in range(1, 5):
                    if any(isinstance(getattr(a.player,
                                              "coach_role_request", None),
                                      dict)
                           and a.player.coach_role_request.get("role")
                           == "pp1"
                           and a.player.coach_role_request.get("status")
                           == "accepted"
                           for a in self.units[pp_side][f"F{ln}"]):
                        pp_line = ln
                        break
            except Exception:
                pass
            self._cur[pp_side] = {"F": pp_line, "D": 1}
            self._change(pp_side, "F"); self._change(pp_side, "D")
        def def_score(unit):
            return sum(_attr(a.player, "defense", "overall")*a.oop_factor for a in unit)
        if not self.coach[pk_side]["line"]:
            f = max((2, 3, 4), key=lambda ln: def_score(
                self.units[pk_side][f"F{ln}"]))
            dd = max((1, 2, 3), key=lambda ln: def_score(
                self.units[pk_side][f"D{ln}"]))
            self._cur[pk_side] = {"F": f, "D": dd}
            self._change(pk_side, "F"); self._change(pk_side, "D")

    def _move_puck(self, dt):
        if self.carrier is not None:
            c = self.carrier; d = self._dir(c.side)
            heading = math.atan2(c.vy, c.vx) if c.speed > 1 else (0 if d > 0 else math.pi)
            self.puck_x = c.x + math.cos(heading) * 2.2
            self.puck_y = c.y + (1.2 if c.y >= 0 else -1.2)
            self.puck_vx, self.puck_vy = c.vx, c.vy
            opps = self.on_ice("away" if c.side == "home" else "home")
            near = min(opps, key=lambda a: math.hypot(a.x-c.x, a.y-c.y),
                       default=None)
            if near is not None and math.hypot(near.x-c.x, near.y-c.y) < 4.6:
                # Poke/hit turnover rate per second of close pressure.
                # Forecheck aggression + wall pin raise it; settled carrier
                # (post-timeout) protects better.
                rate = 0.24
                if d*c.x > 55 and abs(c.y) < 20: rate *= 1.7  # house defence
                if near.job in ("F1", "F2", "pressure_plus1", "pk_top"):
                    rate *= 0.70 + 0.45 * self.coach[near.side]["forecheck"]
                grip = self._trap_grip(c)
                if grip > 0:
                    rate *= 1.0 + 1.3 * grip
                if near.job == "F2":
                    rate *= 1.18  # second hunter seals the reverse
                if abs(c.y) > 28: rate += 0.25       # pinned on the wall
                rate += (_attr(near.player,"defense","checking","overall")*near.oop_factor
                         - _attr(c.player,"puck_control","overall")*c.oop_factor) * 0.012
                _ctx = self._context()
                if d*c.x < -25:  # breaking out under a forecheck
                    rate /= _ce.clear_factor(
                        _ctx, c.player, near.player, self._team(c.side),
                        self._team(near.side),
                        self._penalty_edge(c.side) < 0)
                elif abs(c.y) > 28:
                    rate /= _ce.cycle_factor(
                        _ctx, [c.player], [near.player], self._team(c.side),
                        self._team(near.side))
                else:
                    rate /= _ce.entry_factor(
                        _ctx, c.player, near.player, self._team(c.side),
                        self._team(near.side))
                if self.t < self._settled_until[c.side]: rate *= 0.75
                if self._penalty_edge(c.side) > 0: rate *= 0.55  # PP outlets
                if self.rng_streams['puck'].random() < max(0.02, rate) * dt:
                    self.forced_turnovers[near.side] += 1
                    if d*c.x < -25:  # won in their end: strike now
                        self._marks["strike"] = (self.t, near.side)
                    self.game_stats[near.pid]["takeaways"] += 1
                    self.game_stats[c.pid]["giveaways"] += 1
                    if self.rng_streams['puck'].random() < \
                            0.35 * _ce.hit_factor(
                                _ctx, near.player, c.player,
                                self._team(near.side), self._team(c.side)):
                        self.game_stats[near.pid]["hits"] += 1
                        self.team_stats[self._team_name(near.side)]["hits"] += 1
                        self._emit("hit", player=near.player, victim=c.player,
                                   hitting_player=near.player,
                                   target_player=c.player,
                                   result="turnover_caused",
                                   team=self._team_name(near.side))
                    self._emit("turnover", player=near.player,
                               cause="forced",
                               team=self._team_name(near.side))
                    # Ledger: carrier touched last.  (Crediting the
                    # poke itself as a deflection touch was measured
                    # net-negative: it erased more attacking chains
                    # on recovery than it created for the poking
                    # team, and NHL scorers do not break a chain for
                    # a poke that never becomes possession.)
                    self._last_touch = c
                    self.carrier = None; self.puck_mode = "loose"
                    self._possession_since = self.t; self._poss_side = None
                    self.puck_vx = self.rng_streams['puck'].uniform(-14, 14)
                    self.puck_vy = self.rng_streams['puck'].uniform(-14, 14)
                    self._plan_t = 0.0
                else:
                    self._finish_check(near, c, _ctx, dt)
            return
        prev_x, prev_y = self.puck_x, self.puck_y
        self.puck_x += self.puck_vx*dt; self.puck_y += self.puck_vy*dt
        if abs(self.puck_y) > 41:
            self.puck_y = 41 if self.puck_y > 0 else -41; self.puck_vy *= -0.55
        fl = self._flight
        # Icing: untouched clear from own side of centre crossing the far
        # goal line. PK clears waived; hybrid race decides the rest.
        if fl and fl["kind"] in ("clear", "chip", "dump") and fl.get("side"):
            side = fl["side"]; d = self._dir(side)
            if d * self.puck_x >= 89:
                if fl["kind"] == "clear" and fl["puck_u0"] < 0 and not fl["pk"]:
                    own = [a for a in self.on_ice(side)]
                    opp = [a for a in self.on_ice(
                        "away" if side == "home" else "home")]
                    d_own = min((math.hypot(a.x-self.puck_x, a.y-self.puck_y)
                                 for a in own), default=99)
                    d_opp = min((math.hypot(a.x-self.puck_x, a.y-self.puck_y)
                                 for a in opp), default=99)
                    if d_opp < d_own + 10.0:
                        return self._whistle_icing(side)
                self.puck_mode = "loose"; self._flight = None
                self.puck_x = d * 94.0; self.puck_vx *= -0.35
                return
        if abs(self.puck_x) > 98:
            if not (fl and fl["kind"] == "shot"):
                self.puck_x = 98 if self.puck_x > 0 else -98
                self.puck_vx *= -0.5
        if self.puck_mode == "loose":
            # Net dislodged: crease scramble with bodies piled in
            # tight around a loose puck (diag4 scramble time
            # ~3.9 s/game; hazard only while the pile exists).
            for sgn in (1.0, -1.0):
                if math.hypot(self.puck_x - 89 * sgn, self.puck_y) < 11:
                    bodies = sum(1 for a in self.agents if a.on_ice
                                 and a.role != "G" and math.hypot(
                                     a.x - 89 * sgn, a.y) < 12)
                    if bodies >= 4 and self.rng_streams['puck'].random() < _dl.hazard_probability(0.012, dt):
                        self.stoppages["net_dislodged"] += 1
                        self._emit("puck_over_glass",
                                   cause="net_dislodged")
                        self._faceoff((69 * sgn,
                                       22 if self.puck_y >= 0 else -22))
                        return
                    break
            f = max(0.0, 1.0-1.6*dt); self.puck_vx *= f; self.puck_vy *= f
            men = [a for a in self.agents if a.on_ice and a.role != "G"]
            near = min(men, key=lambda a: math.hypot(a.x-self.puck_x,
                                                     a.y-self.puck_y),
                       default=None)
            # Pass10 laneB mode2: NZ stick reach (4.4ft, puck slow)
            # + first-stick-wins margin hazard. NZ only; territorial
            # gather/battle legacy.
            _nz2 = int(getattr(self, "NZLOOSE_V2", 0) or 0) >= 2 \
                and abs(self.puck_x) <= 25.0 \
                and math.hypot(self.puck_vx, self.puck_vy) < 18.0
            _reach = 4.4 if _nz2 else 3.2
            if near is not None and math.hypot(near.x-self.puck_x,
                                               near.y-self.puck_y) < _reach:
                # Board battle: opponent also in tight -> contested gather
                opp_near = min((math.hypot(a.x-self.puck_x, a.y-self.puck_y)
                                for a in men if a.side != near.side),
                               default=99)
                # Board battle: both men in tight on the wall in a
                # territorial end is a real battle lasting seconds,
                # not a 0.25s coin flip. NZ loose puck stays quick
                # (that dwell is already the problem).
                _battle = opp_near <= 6.0 and abs(self.puck_y) > 24 \
                    and abs(self.puck_x) > 25
                _haz = 0.10 if _battle else 0.40
                if _nz2 and not _battle:
                    _margin = opp_near - math.hypot(
                        near.x - self.puck_x, near.y - self.puck_y)
                    _haz = min(0.92, 0.40 + 0.12 * max(0.0, _margin))
                if opp_near <= 6.0 and abs(self.puck_x) > 80:
                    # A goalie who can handle it sets it up for his man
                    # or leaves it for the forecheck.
                    _own = "home" if self._dir("home") * self.puck_x < 0 \
                        else "away"
                    _g = self.goalies[_own]
                    _fc = min((a for a in men if a.side != _own),
                              key=lambda a: math.hypot(
                                  a.x-self.puck_x, a.y-self.puck_y))
                    if _g is not None and _g.on_ice:
                        _gf = _ce.goalie_puck_factor(
                            self._context(), _g.player, _fc.player,
                            self._team(_own), self._team(_fc.side))
                        _haz *= _gf if near.side == _own else 1.0 / _gf
                if opp_near > 6.0 or self.rng_streams['puck'].random() < _dl.hazard_probability(_haz, dt):
                    if _battle:
                        near = self._win_battle(near, men)
                    if _nz2:
                        self._nzloose_gather_count = getattr(
                            self, "_nzloose_gather_count", 0) + 1
                    self._gain(near, kind="loose")
        elif self.puck_mode == "flight" and fl:
            fl["t"] += dt
            recv = fl["receiver"]
            if fl["kind"] in ("dump", "chip", "clear"):
                if fl["kind"] in ("chip", "clear") and fl["t"] > 0.25 \
                        and self._wall_seal(fl, dt):
                    return
                # Anyone can gather a dump/chip once it slows or arrives;
                # the race is the point (forecheck vs retrieval).
                _nz2f = int(getattr(self, "NZLOOSE_V2", 0) or 0) >= 2 \
                    and abs(self.puck_x) <= 25.0
                if fl["t"] > (0.35 if _nz2f else 0.55):
                    men = [a for a in self.agents if a.on_ice and a.role != "G"]
                    near = min(men, key=lambda a: math.hypot(
                        a.x-self.puck_x, a.y-self.puck_y), default=None)
                    if near is not None and math.hypot(
                            near.x-self.puck_x, near.y-self.puck_y) \
                            < (4.4 if _nz2f else 3.4):
                        if _nz2f:
                            self._nzloose_gather_count = getattr(
                                self, "_nzloose_gather_count", 0) + 1
                        return self._gain(near, kind=fl["kind"])
                if math.hypot(self.puck_x-fl["tx"], self.puck_y-fl["ty"]) < 4 \
                        or fl["t"] > 2.4:
                    self.puck_mode = "loose"; self._flight = None
                return
            if fl["kind"] == "pass" and recv is not None:
                if fl["t"] > 0.15 and self._wall_seal(fl, dt):
                    return
                opps = self.on_ice("away" if recv.side == "home" else "home")
                # Wall pass deflected over the glass off a stick in
                # the lane (real stoppage; middle passes stay in).
                if abs(self.puck_y) > 26 and any(
                        math.hypot(o.x-self.puck_x, o.y-self.puck_y) < 4.5
                        for o in opps) and self.rng_streams['puck'].random() < _dl.hazard_probability(0.035, dt):
                    self.stoppages["over_glass"] += 1
                    self._emit("puck_over_glass",
                               team=self._team_name(recv.side),
                               cause="pass_deflection")
                    dd = self._dir(recv.side)
                    spot_u = max(-69.0, min(69.0, dd * self.puck_x))
                    self._faceoff((dd * spot_u,
                                   22 if self.puck_y >= 0 else -22))
                    return
                for o in opps:
                    if math.hypot(o.x-self.puck_x, o.y-self.puck_y) < 3.2:
                        # A defender who reads the play has his stick there.
                        p = 0.10 * max(0.4, min(1.9, 1.0 + (_attr(
                            o.player, "anticipation", "hockey_iq",
                            "overall") * o.oop_factor - 75.0) * 0.030))
                        if self.t < self._settled_until[recv.side]: p *= 0.7
                        if self.rng_streams['puck'].random() < _dl.hazard_probability(p, dt):
                            self.forced_turnovers[o.side] += 1
                            self.game_stats[o.pid]["takeaways"] += 1
                            if self._last_touch is not None:
                                self.game_stats[self._last_touch.pid][
                                    "giveaways"] += 1
                            self._emit("turnover", player=o.player,
                                       cause="interception",
                                       team=self._team_name(o.side))
                            return self._gain(o, kind="interception")
                if int(getattr(self, "PASSFLIGHT_V3", 0) or 0) >= 1 \
                        and self._pf_flight_resolve(fl, recv,
                                                    prev_x, prev_y):
                    return
                _reach = self._reach(recv, 4.0)
                if math.hypot(recv.x-self.puck_x, recv.y-self.puck_y) < _reach \
                        or fl["t"] > 2.2:
                    if math.hypot(recv.x-self.puck_x, recv.y-self.puck_y) < 9.0:
                        # Offside: receiver was already in the zone when a
                        # puck from outside the zone was played to him.
                        if fl["puck_u0"] <= 25 and (fl["recv_u0"] or 0) > 25.8 \
                                and self._dir(recv.side)*recv.x > 25:
                            return self._whistle_offside(recv.side)
                        # Ledger books the passer in _gain (one
                        # place for every transfer kind).
                        return self._gain(recv, kind="pass")
                    self.puck_mode = "loose"; self._flight = None; return
            if fl["kind"] == "shot":
                shooter = fl.get("shooter"); d = self._dir(shooter.side)
                if d*self.puck_x >= 89:
                    # Interpolate y at the goal line: at 104 ft/s the puck
                    # jumps ~10 ft/step, raw puck_y overshoots the aim.
                    span = d*(self.puck_x-prev_x)
                    frac = (89-d*prev_x)/span if span > 0 else 1.0
                    self.puck_y = prev_y + (self.puck_y-prev_y)*max(0.0,min(1.0,frac))
                    self.puck_x = d*89.0
                    ctx = fl.get("ctx"); self._flight = None
                    return self._resolve_shot(shooter, ctx)
                opps = self.on_ice("away" if shooter.side == "home" else "home")
                tried = fl.setdefault("tried", set())
                for o in opps:
                    # A shot covers ten feet a step, so measure to its
                    # path: looking only where it landed, it jumped clean
                    # over most of the men in the lane. One try each.
                    if o.pid not in tried and self._seg_dist(
                            o.x, o.y, prev_x, prev_y, self.puck_x,
                            self.puck_y) < self.BLOCK_REACH \
                            and not tried.add(o.pid) \
                            and self.rng_streams['puck'].random() < \
                            self.BLOCK_P * _ce.block_factor(
                                self._context(), o.player, shooter.player,
                                self._team(o.side),
                                self._team(shooter.side)):
                        self.game_stats[o.pid]["blocked_shots_by"] += 1
                        self._emit("blocked_shot", player=shooter.player,
                                   shooter=shooter.player, blocker=o.player,
                                   attacking_team=self._team_name(shooter.side),
                                   defending_team=self._team_name(o.side),
                                   shooter_pos=(round(shooter.x+100.0, 1),
                                                round(shooter.y+42.5, 1)),
                                   team=self._team_name(shooter.side))
                        # Block deflection over the glass: wall-side
                        # blocks deflect out far more than middle ones.
                        if self.rng_streams['puck'].random() < (0.30 if abs(self.puck_y) > 18
                                                else 0.10):
                            self.stoppages["out_of_play"] += 1
                            self._emit("puck_over_glass",
                                       team=self._team_name(shooter.side),
                                       cause="blocked_shot_deflection")
                            self._faceoff((d*69, 22 if shooter.y >= 0 else -22))
                            return
                        self.puck_mode = "loose"; self._flight = None
                        self.puck_vx *= -0.25
                        self.puck_vy = self.rng_streams['puck'].uniform(-18, 18)
                        return

    def _wall_seal(self, fl, dt=DT):
        """Point/F3 wall seal on a defensive exit (lane A 4th pass).

        Diag4: OZ episode att possession 0.97 s, def 3.70 s; exits are
        def pass-out 36/game + chip-out 28 + clear 9, and the chip
        crosses the line on the wall (|y|~35) past a point anchored
        inside it -- no stick ever contests the exit lane, so every
        OZ episode becomes a counter-entry. A sealing skater within
        stick reach of the exit flight on the wall deflects it:
        gain, loose keep-in (his touch books in the ledger), or over
        the glass (real stoppage, OZ draw). Geometry-gated: no
        skater in reach, no seal."""
        side = fl.get("side")
        if not side or abs(self.puck_y) <= 23:
            return False
        att = "away" if side == "home" else "home"
        d = self._dir(att); u = d * self.puck_x
        if not (12.0 < u < 42.0):
            return False
        if fl["kind"] == "pass":
            recv = fl.get("receiver")
            if recv is None or d * recv.x > 28.0:
                return False  # not an exit pass
        men = self.on_ice(att)
        if not men:
            return False
        sealer = min(men, key=lambda a: math.hypot(a.x - self.puck_x,
                                                   a.y - self.puck_y))
        dist = math.hypot(sealer.x - self.puck_x, sealer.y - self.puck_y)
        if dist > 7.5:
            return False
        if self.rng_streams['puck'].random() >= _dl.hazard_probability(
                0.50 * (1.0 - dist / 8.2), dt):
            return False
        r = self.rng_streams['puck'].random()
        if r < 0.12:
            # Deflected over the glass off the sealing stick.
            self.stoppages["over_glass"] += 1
            self._emit("puck_over_glass", team=self._team_name(side),
                       cause="wall_seal_deflection")
            self._faceoff((d * 69, 22 if self.puck_y >= 0 else -22))
            return True
        if r < 0.62:
            self._gain(sealer, kind="loose")
            return True
        # Loose keep-in: puck stays in the zone, sealer's touch is
        # the first ledger touch for the retained possession.
        self.puck_mode = "loose"; self._flight = None
        self.puck_vx = d * self.rng_streams['puck'].uniform(6.0, 14.0)
        self.puck_vy = (-1.0 if self.puck_y >= 0 else 1.0) * \
            self.rng_streams['puck'].uniform(4.0, 10.0)
        if self.PPAG_LEDGER_V2:
            # Retained possession: sealer touch appends to the chain
            # (legacy erased it, unassisting keep-in goals).
            if self._chain_side == att and self._last_touch is not None \
                    and self._last_touch.side == att \
                    and self._last_touch is not sealer:
                if not self._assist_chain or \
                        self._assist_chain[-1] is not self._last_touch:
                    self._assist_chain = \
                        (self._assist_chain + [self._last_touch])[-6:]
            elif self._chain_side != att:
                self._assist_chain = []
            self._chain_side = att
        else:
            self._assist_chain = []; self._chain_side = att
        self._last_touch = sealer; self._poss_side = None
        self._emit("battle", player=sealer.player,
                   team=self._team_name(att), cause="wall_seal_keep_in")
        return True

    def _gain(self, a, kind="loose"):
        if self._delayed_offside and a.side == self._delayed_offside["side"] \
                and a.pid in self._delayed_offside["pids"] \
                and self.t < self._delayed_offside["until"] \
                and self._dir(a.side)*a.x > 25:
            self._delayed_offside = None
            self._whistle_offside(a.side)
            return
        if self._delayed and a.side == self._delayed["side"]:
            self.carrier = a
            self._end_delayed(apply=True)
            return
        if self._poss_side != a.side:
            self._possession_since = self.t
        self._poss_side = a.side
        self.carrier = a; self.puck_mode = "carrier"; self._flight = None
        self._gain_t = self.t; self._gain_kind = kind
        # OZ pass reception is catch-and-shoot / one-touch cycle timing;
        # a full decision delay after every pass ate the shot volume
        # the cycle created (ledger iter1: passes up, attempts down).
        if kind == "pass" and self._dir(a.side) * a.x > 25:
            self._decision_t = self.rng_streams['decisions'].uniform(0.15, 0.40)
        else:
            self._decision_t = self.rng_streams['decisions'].uniform(0.45, 0.85)
        # Assist touch-ledger: _assist_chain holds the last two
        # distinct teammate touches before the current carrier, in
        # order, for the current uninterrupted team possession.
        # Every possession transfer books the previous toucher --
        # completed pass, faceoff draw, dump/chip/clear retrieval,
        # rebound/block/miss recovery, loose recovery after a poke
        # turnover -- not only completed passes (the old ledger,
        # which left most spatial goals unassisted: 0.71 A/G).
        # An opponent gain restarts the ledger; regaining your own
        # loose puck changes nothing.  No touch, no assist: solo
        # turnover/interception goals stay unassisted.
        prev = self._last_touch
        if prev is not None and prev is not a and prev.side == a.side \
                and self._chain_side == a.side:
            if not self._assist_chain or self._assist_chain[-1] is not prev:
                # Pass5 A: keep last 6 touches; distinct last-two is
                # selected at the goal (truncating to 2 here lost the
                # valid secondary on give-and-go A->B->A goals).
                _keep = 6 if self.PPAG_LEDGER_V2 else 2
                self._assist_chain = (self._assist_chain + [prev])[-_keep:]
        elif prev is not a:
            self._assist_chain = []
        self._chain_side = a.side
        self._last_touch = a
        a.job = "carrier"
        c = a; d = self._dir(c.side)
        c.tx, c.ty = d * min(88, d*c.x + 42), c.y * 0.95
        self._plan_t = min(self._plan_t, 0.2)  # shapes flip with reaction lag

    # ---------- rules: entries, offside ----------
    def _check_rules(self):
        for side in ("home", "away"):
            d = self._dir(side); u = d * self.puck_x
            prev = self._prev_puck_u[side]
            self._prev_puck_u[side] = u
            if prev <= 25 < u:
                # Puck crossed side's attacking blue line. Whose entry?
                fl = self._flight
                if self.carrier is not None and self.carrier.side == side:
                    kind = "controlled"
                elif fl and fl.get("side") == side and fl["kind"] == "dump":
                    kind = "dump"
                elif fl and fl.get("side") == side and fl["kind"] == "pass":
                    kind = "controlled"
                else:
                    continue
                # Offside: teammate already deep in the zone, not tagging
                # up (moving back toward the blue line nullifies delayed).
                offenders = [a for a in self.on_ice(side)
                             if a is not self.carrier and d*a.x > 25.8
                             and d*a.vx > -6.0]
                if offenders and kind == "controlled":
                    self._whistle_offside(side)
                    return
                if offenders and kind == "dump":
                    # Delayed offside: arm up; whistle if an offender
                    # touches it before tagging up.
                    self._delayed_offside = {
                        "side": side, "until": self.t + 3.0,
                        "pids": {a.pid for a in offenders}}
                self.entries[side] += 1
                if kind == "dump": self.dump_entries[side] += 1
                else: self.controlled_entries[side] += 1
                self._entry_t[side] = self.t
                _entry_p = (self.carrier.player
                            if self.carrier is not None
                            and self.carrier.side == side else
                            self._last_touch.player
                            if self._last_touch is not None
                            and self._last_touch.side == side else None)
                self._emit("zone_entry", team=self._team_name(side),
                           kind=kind, player=_entry_p)

    def _whistle_offside(self, side):
        self.stoppages["offside"] += 1
        d = self._dir(side)
        self._emit("offside", team=self._team_name(side))
        self.carrier = None; self._flight = None
        self._faceoff((d*20.0, 22.0 if self.puck_y >= 0 else -22.0))

    def _whistle_icing(self, side):
        self.stoppages["icing"] += 1
        d = self._dir(side)
        self._emit("icing", team=self._team_name(side))
        self.carrier = None; self._flight = None
        self._no_change[side] = True
        self._faceoff((-d*69.0, 22.0 if self.puck_y >= 0 else -22.0))
        self._no_change[side] = True  # faceoff does not clear the ban

    # ---------- steering ----------
    def _nz_loose_reassign(self):
        """Per-step NZ loose race identity (pass10 laneB): plan
        cadence 0.75s leaves a stale chaser; nearest by arrival
        chases, second within 34ft supports, rest release."""
        for side in ("home", "away"):
            cand = [a for a in self.on_ice(side)
                    if a.role != "G" and not a.changing]
            if not cand:
                continue
            cand.sort(key=lambda a: math.hypot(
                a.x - self.puck_x, a.y - self.puck_y))
            for i, a in enumerate(cand):
                if i == 0:
                    a.job = "chase"; a.cover_pid = None
                elif i == 1 and math.hypot(
                        a.x - self.puck_x, a.y - self.puck_y) <= 34.0:
                    if a.job != "chase2":
                        self._nzloose_support_count = getattr(
                            self, "_nzloose_support_count", 0) + 1
                    a.job = "chase2"; a.cover_pid = None
                    a.priority = max(a.priority, 1.2)
                elif a.job in ("chase", "chase2"):
                    a.job = "support"

    def _nz3_offenders(self, side, exclude=None):
        """Mates in offside position vs puck not yet in OZ:
        _check_rules offender definition (u>25.8, not tagging
        back at d*vx<=-6)."""
        d = self._dir(side)
        return [a for a in self.on_ice(side)
                if a is not exclude and a.role != "G"
                and d * a.x > 25.8 and d * a.vx > -6.0]

    def _nz3_tagup_target(self, a):
        """NZLOOSE_V3 mode>=1: skater ahead of the blue line
        while puck not in his OZ skates back to tag up (u=23.5);
        support target held onside (u<=24) while puck not in
        his OZ (straddle the line until puck enters).
        Chase/chase2/carrier/goalie excluded by caller."""
        d = self._dir(a.side)
        puck_u = d * self.puck_x
        if puck_u <= 25.0 and d * a.x > 25.8:
            a.tx = d * 23.5
            self._nz3_tagup_target_count = getattr(
                self, "_nz3_tagup_target_count", 0) + 1
            return True
        if puck_u <= 25.0 and d * a.tx > 24.0:
            a.tx = d * 24.0
            self._nz3_clamp_count = getattr(
                self, "_nz3_clamp_count", 0) + 1
            return True
        return False

    def _nz3_hold_step(self):
        """NZLOOSE_V3 mode2 winner hold: fresh NZ gain with
        offenders ahead => carrier holds at the line (target
        u<=23) while mates tag up, max 1.6s. Detected per-step
        from gain stamp; no _gain/carrier-decision edit."""
        hold = getattr(self, "_nz3_hold", None)
        c = self.carrier
        if hold is not None:
            done = (c is None or c.pid != hold["pid"]
                    or self.t > hold["until"]
                    or self._dir(c.side) * c.x > 25.0
                    or not [a for a in self.on_ice(c.side)
                            if a is not c and a.role != "G"
                            and self._dir(c.side) * a.x > 25.2])
            if done:
                self._nz3_hold = None
                self._nz3_hold_release_count = getattr(
                    self, "_nz3_hold_release_count", 0) + 1
                hold = None
        if hold is None and c is not None \
                and self.t - self._gain_t <= 0.4 \
                and getattr(self, "_nz3_hold_gain_t", None) \
                != self._gain_t:
            d = self._dir(c.side)
            if 0.0 <= d * c.x <= 25.0 \
                    and self._nz3_offenders(c.side, exclude=c):
                self._nz3_hold = {"pid": c.pid,
                                  "until": self.t + 1.6}
                self._nz3_hold_gain_t = self._gain_t
                self._nz3_hold_arm_count = getattr(
                    self, "_nz3_hold_arm_count", 0) + 1
                hold = self._nz3_hold
        if hold is not None and c is not None \
                and c.pid == hold["pid"]:
            d = self._dir(c.side)
            if d * c.tx > 23.0:
                c.tx = d * 23.0

    def _move_agents(self, dt):
        if int(getattr(self, "NZLOOSE_V2", 0) or 0) >= 1 \
                and self._nz_loose_live():
            self._nz_loose_reassign()
        _nz3 = int(getattr(self, "NZLOOSE_V3", 0) or 0)
        if _nz3 >= 2:
            self._nz3_hold_step()
        men = [a for a in self.agents if a.on_ice or a.changing]
        mp = {"home": self._penalty_edge("home"),
              "away": self._penalty_edge("away")}  # pp/pk TOI: penalty only
        by_pid = {a.pid: a for a in men}
        for a in men:
            if a.role == "G":
                pass  # target from plan.goalie (angle/depth/post)
            elif a.changing:
                a.tx, a.ty = self._bench_gate(a.side)
                if math.hypot(a.x-a.tx, a.y-a.ty) < 4:
                    a.changing = False; continue
            elif a is self.carrier:
                if a.tx == 0 and a.ty == 0:
                    a.tx, a.ty = self._dir(a.side)*80, a.y*0.7
            elif a.job == "chase":
                if int(getattr(self, "NZLOOSE_V2", 0) or 0) >= 1 \
                        and self._nz_loose_live():
                    a.tx, a.ty = self._nz_chase_target(a)
                else:
                    a.tx = self.puck_x + self.puck_vx*0.25
                    a.ty = self.puck_y + self.puck_vy*0.25
            elif a.job == "chase2" \
                    and int(getattr(self, "NZLOOSE_V2", 0) or 0) >= 1 \
                    and self._nz_loose_live():
                # Support lane: intercept offset toward own net +
                # weak side (rebound/keep-in), not a pile on puck.
                ix, iy = self._nz_chase_target(a)
                d = self._dir(a.side)
                a.tx = max(-97.0, min(97.0, ix - d * 9.0))
                a.ty = max(-40.0, min(40.0,
                           iy - (6.0 if iy >= 0 else -6.0)))
            elif a.job in ("F1", "pressure_plus1") and self.carrier is not None:
                # Angle inside-out: middle shoulder, force to the wall.
                c = self.carrier; d = self._dir(c.side)
                a.tx = c.x - d*2.5
                a.ty = c.y - (5.0 if c.y >= 0 else -5.0)
            elif a.cover_pid is not None and a.cover_pid in by_pid:
                # Man/hybrid check: stay goal-side of the assignment.
                o = by_pid[a.cover_pid]; d = self._dir(a.side)
                gx, gy = -89*d - o.x, -o.y
                gl = math.hypot(gx, gy) or 1.0
                tx = o.x + gx/gl*4.5; ty = o.y + gy/gl*4.5
                if d*tx < -46:      # house outranks the man
                    a.tx, a.ty = tx, ty
            # else: plan anchor target held from last refresh
            if _nz3 >= 1 and a.role != "G" and not a.changing \
                    and a is not self.carrier \
                    and a.job not in ("chase", "chase2"):
                self._nz3_tagup_target(a)
            dx, dy = a.tx-a.x, a.ty-a.y
            late = self._react.get(a.pid)
            if late is not None:
                if self.t >= late[0] or a is self.carrier or a.changing \
                        or a.job in ("chase", "chase2"):
                    del self._react[a.pid]
                else:
                    dx, dy = late[1]-a.x, late[2]-a.y
            dist = math.hypot(dx, dy)
            skating = a.skating
            vmax = (15.0 + skating*0.13) * (1.0 - a.fatigue*0.28)
            vmax *= 0.85 + 0.18 * a.priority
            if a.job in ("F1", "chase", "chase2", "pressure_plus1",
                         "backcheck_middle"):
                vmax *= 1.10
            if a is self.carrier:
                vmax *= 0.90  # puck slows carrier
                if abs(a.x) < 25:
                    opp_agg = self.coach["away" if a.side == "home"
                                         else "home"]["forecheck"]
                    # Defence is already modelled by gap position + poke
                    # turnover; a further 20% carrier slowdown double-
                    # counts the stand (diag3: NZ carrier mean speed
                    # 12.5 ft/s vs ~23 ft/s skating model).
                    stand = 0.92 + 0.05 * (1.6 - opp_agg)  # passive = faster entry
                    # set layers ahead force the carrier wide/slow
                    d_a = self._dir(a.side)
                    blocked = any(b.side != a.side and b.role != "G"
                                  and 0 < d_a * (b.x - a.x) < 20
                                  and abs(b.y - a.y) < 13 for b in men)
                    vmax *= stand if blocked else 1.0
                    vmax *= 1.0 - 0.16 * self._trap_grip(a)
            if a.role == "G": vmax = 14.0
            # Structure glide: only the chaser/pressure/carrier skate at
            # full speed; everyone else arrives under control and holds
            # his lane. All five at vmax toward shifting anchors is the
            # peewee-swarm read (Caleb footage Dec 29).
            _urgent = a.job in ("chase", "chase2", "F1", "pressure_plus1",
                                "backcheck_middle", "carrier") \
                or a is self.carrier or a.changing or a.role == "G"
            desired = min(vmax if _urgent else vmax * 0.90, dist*1.4)
            if a.job in ("chase", "chase2") \
                    and int(getattr(self, "NZLOOSE_V2", 0) or 0) >= 1 \
                    and self._nz_loose_live():
                # Arrive with speed, gather on the fly (no crawl).
                desired = min(vmax, max(dist * 2.0, 14.0)) \
                    if dist > 3.0 else min(vmax, dist * 2.0)
            dvx = dx/dist*desired if dist > 0.5 else 0.0
            dvy = dy/dist*desired if dist > 0.5 else 0.0
            # Separation: teammates 10 ft, opponents 6 ft (anti-bees);
            # pressure man exempt vs carrier so checks can land.
            for b in men:
                if b is a or b.role == "G": continue
                want = 10.0 if b.side == a.side else 6.0
                if b is self.carrier and a.job in ("F1", "pressure_plus1"):
                    want = 3.5
                if a.job in ("chase", "chase2") \
                        and int(getattr(self, "NZLOOSE_V2", 0) or 0) >= 1 \
                        and self._nz_loose_live():
                    want = 5.0 if b.side == a.side else 3.5
                dxb, dyb = a.x-b.x, a.y-b.y
                dd2 = dxb*dxb + dyb*dyb
                if 0.01 < dd2 < want*want:
                    dd = math.sqrt(dd2)
                    push = (want-dd) * 2.2
                    dvx += dxb/dd*push; dvy += dyb/dd*push
            accel = 38.0
            dvx_c = max(-accel*dt, min(accel*dt, dvx-a.vx))
            dvy_c = max(-accel*dt, min(accel*dt, dvy-a.vy))
            # Turn-rate limit: lateral (perpendicular to current velocity)
            # acceleration is capped well below straight-line accel, so
            # skaters carve arcs instead of pivoting instantly toward
            # every new anchor -- direct-line direction changes are the
            # other half of the peewee read.
            sp0 = a.speed
            if sp0 > 4.0 and a.role != "G":
                ux, uy = a.vx / sp0, a.vy / sp0
                lat = -uy * dvx_c + ux * dvy_c
                lat_cap = (16.0 + skating * 0.20) * dt
                if abs(lat) > lat_cap:
                    excess = lat - math.copysign(lat_cap, lat)
                    dvx_c += uy * excess
                    dvy_c -= ux * excess
            a.vx += dvx_c
            a.vy += dvy_c
            sp = a.speed
            if sp > vmax*1.15:
                a.vx *= vmax*1.15/sp; a.vy *= vmax*1.15/sp
            a.x = max(-97, min(97, a.x+a.vx*dt))
            a.y = max(-40, min(40, a.y+a.vy*dt))
            if a.on_ice:
                a.shift_t += dt; a.toi += dt
                if mp[a.side] > 0: a.pp_toi += dt
                elif mp[a.side] < 0: a.pk_toi += dt
                a.fatigue = min(1.0, a.fatigue+dt/95.0*(0.82+0.28*self.coach[a.side]["forecheck"]))
                gs = self.game_stats[a.pid]
                gs["toi"] = a.toi; gs["pp_toi"] = a.pp_toi
                gs["pk_toi"] = a.pk_toi
            else:
                a.fatigue = max(0.0, a.fatigue-dt/45.0)
        for a in self.agents:
            if not a.on_ice and not a.changing:
                a.fatigue = max(0.0, a.fatigue-dt/45.0); a.bench_t += dt

    def _next_line(self, side, kind):
        coach_line = self.coach[side]["line"] if kind == "F" else None
        if coach_line:
            return coach_line
        cur = self._cur[side][kind]
        if kind == "F":
            pool = [1, 2, 3, 4]
            # Short bench: trailing late, 4th line (then 3rd) sits.
            if self.period == 3 and self._score_diff(side) < 0:
                if self.clock < 600: pool = [1, 2, 3]
                if self.clock < 300 and self._score_diff(side) <= -2:
                    pool = [1, 2]
            weights = {1: 3.0, 2: 2.6, 3: 2.0, 4: 1.4}
        else:
            pool = [1, 2, 3]
            weights = {1: 3.0, 2: 2.0, 3: 1.0}
        pool = [ln for ln in pool if ln != cur] or pool
        return self.rng_streams['agents'].choices(pool, weights=[weights[ln] for ln in pool])[0]

    def _line_changes(self, dt):
        for side in ("home", "away"):
            men = self.on_ice(side)
            if not men: continue
            poss = self.carrier.side if self.carrier else None
            u = self._dir(side) * self.puck_x
            safe = (poss == side and u > 10) or \
                   (poss is not None and poss != side and u < -40)
            if self._no_change.get(side):
                safe = False
            # Staggered: forwards and defence change on their own clocks,
            # top lines take longer shifts (TOI spread by deployment).
            for kind, roles in (("F", ("LW","C","RW")), ("D", ("LD","RD"))):
                unit = [a for a in men if a.role in roles and not a.extra]
                if not unit: continue
                avg = sum(a.shift_t for a in unit)/len(unit)
                line = self._cur[side][kind]
                thresh = (60 - 4*line) if kind == "F" else (64 - 4*line)
                if avg > thresh and (safe or avg > thresh + 24):
                    self._cur[side][kind] = self._next_line(side, kind)
                    self._change(side, kind)
                    self._emit("line_change", team=self._team_name(side),
                               line=self._cur[side][kind], kind=kind)
            if self.period == 3 and not self.coach[side]["goalie_pull"]:
                diff = self._score_diff(side)
                if (diff == -1 and self.clock < 100) or \
                        (diff == -2 and self.clock < 150):
                    if poss == side or u > 0:
                        self.pull_goalie(side, True)

    def _set_ot_units(self):
        for side in ("home", "away"):
            self._cur[side] = {"F": 1, "D": 1}
            self._change(side, "F"); self._change(side, "D")
            self._restore_strength()

    def _end_period(self):
        self._emit("period_end", period=self.period)
        tied = self.home_score == self.away_score
        if self.period < 3:
            self.period += 1; self.clock = 1200.0
            self._period_dirs[self.period] = self._dir("home")
            for side in ("home", "away"):
                if self.coach[side]["goalie_pull"]:
                    self.pull_goalie(side, False)
                self._cur[side] = {"F":1, "D":1}
                self._change(side, "F"); self._change(side, "D")
                for a in self.agents:
                    if a.side == side:
                        a.fatigue = max(0.0, a.fatigue-0.5)
            self._emit("period_start", period=self.period,
                       attack_dir_home=self._dir("home"))
            self._faceoff((0.0, 0.0))
        elif tied and self.is_playoff:
            # Playoff OT: continuous 20-min 5v5 periods, flip each period,
            # never a shootout, never award a tied game.
            self.period += 1; self.clock = 1200.0; self._period_length = 1200
            self._period_dirs[self.period] = self._dir("home")
            for side in ("home", "away"):
                if self.coach[side]["goalie_pull"]:
                    self.pull_goalie(side, False)
                self._cur[side] = {"F":1, "D":1}
                self._change(side, "F"); self._change(side, "D")
                for a in self.agents:
                    if a.side == side:
                        a.fatigue = max(0.0, a.fatigue-0.5)
            self._emit("period_start", period=self.period,
                       attack_dir_home=self._dir("home"))
            self._faceoff((0.0, 0.0))
        elif tied and self.period == 3:
            # Regular-season OT: 5 min 3v3 sudden death.
            self.period = 4; self.clock = 300.0; self._period_length = 300
            self._period_dirs[4] = self._dir("home")
            self._emit("period_start", period=4,
                       attack_dir_home=self._dir("home"))
            self._set_ot_units()
            self._faceoff((0.0, 0.0))
        else:
            self.done = True

    def _shootout(self):
        """3 rounds, distinct shooters, then sudden death. +1 team goal,
        no player goal stat (NHL), attempts emitted."""
        self.went_to_shootout = True
        shooters = {}
        for side in ("home", "away"):
            pool = [a for a in self.agents if a.side == side and a.role != "G"]
            shooters[side] = sorted(
                pool, key=lambda a: -self._skill(a, "finish"))
        # PD-27: idempotent -- a second finalize/run must never
        # re-shoot (extra attempts, stats, or a second +1 goal).
        if getattr(self, "_so_winner", None) is not None:
            return
        goals = {"home": 0, "away": 0}; taken = {"home": 0, "away": 0}
        rnd = 0
        clinched = False
        while True:
            rnd += 1
            for side in ("home", "away"):
                opp = "away" if side == "home" else "home"
                pool = shooters[side]
                shooter = pool[taken[side] % len(pool)]
                taken[side] += 1
                self.game_stats[shooter.pid]["shootout_attempts"] += 1
                goalie = self.goalies[opp]
                p_goal = 0.5
                if goalie:
                    # The attempt every engine plays (player_traits).
                    p_goal = shootout_goal_chance(
                        shooter.player, goalie.player)
                    p_goal *= _ce.shootout_factor(
                        self._context(), shooter.player, goalie.player,
                        self._team(side), self._team(opp))
                scored = self.rng_streams['shootout'].random() < max(0.12, min(0.60, p_goal))
                if scored:
                    goals[side] += 1
                    self.game_stats[shooter.pid]["shootout_goals"] += 1
                self._emit("shootout_attempt", player=shooter.player,
                           shooter=shooter.player,
                           goalie=goalie.player if goalie else None,
                           team=self._team_name(side), scored=scored,
                           round=rnd)
                # Early clinch in the first three rounds: decided is
                # decided -- stop the WHOLE shootout, not just this
                # round. (The old bare break fell through to another
                # round: 20/200 probed shootouts took an attempt
                # after the result was mathematically final, crediting
                # extra shooter/goalie stats.)
                if rnd <= 3:
                    rem_h = 3 - taken["home"]; rem_a = 3 - taken["away"]
                    if goals["home"] > goals["away"] + rem_a or \
                            goals["away"] > goals["home"] + rem_h:
                        clinched = True
                        break
            if clinched:
                break
            if rnd >= 3 and goals["home"] != goals["away"]:
                break
            # PD-27: sudden death is unlimited (NHL). The old
            # rnd>20 cap truncated a still-tied shootout and
            # awarded it to "away" by default (home>away else away).
        winner = "home" if goals["home"] > goals["away"] else "away"
        self._so_winner = winner
        if winner == "home": self.home_score += 1
        else: self.away_score += 1
        self.period = 5
        self._emit("shootout_end", team=self._team_name(winner),
                   home_goals=goals["home"], away_goals=goals["away"])

    def _frame(self):
        if self._headless:
            return {"t": self.t, "period": self.period,
                    "home_score": self.home_score,
                    "away_score": self.away_score, "done": self.done}
        return {"t":self.t,"period":self.period,"clock":max(0.0,self.clock),
            "home_score":self.home_score,"away_score":self.away_score,
            "attack_dir":{"home":self._dir("home"),"away":self._dir("away")},
            "phase":{s:(self._plans[s].phase if s in self._plans else "")
                     for s in ("home","away")},
            "players":[{"pid":a.pid,"x":a.x,"y":a.y,"vx":a.vx,"vy":a.vy,
                        "team":a.side,"role":a.role,"job":a.job,
                        "name":_name(a.player)}
                       for a in self.agents if a.on_ice],
            "puck":{"x":self.puck_x,"y":self.puck_y,"mode":self.puck_mode,
                    "carrier":self.carrier.pid if self.carrier else None},
            "done":self.done}

    def clustering(self):
        return self._cluster_sum/self._cluster_n if self._cluster_n else 0.0
    def mean_nn_spacing(self):
        return self._nn_sum/self._cluster_n if self._cluster_n else 0.0
    def spacing(self):
        n = self._cluster_n or 1
        return {"nn_ft": self._nn_sum/n,
                "teammate_nn_ft": self._tm_nn_sum/n,
                "cluster_lt6": self._cluster_sum/n,
                "cluster_lt9": self._cluster9_sum/n,
                "spread_x_ft": self._spread_x/n,
                "spread_y_ft": self._spread_y/n}

    def _roll_watched_injuries(self):
        """Watched-game injuries via the ONE shared injury decision.

        Spatial has no hit-injury conversion path, so like the quick
        engines the general roll carries the full grounded load
        (injury_data.QUICK_ENGINE_GENERAL_RATE = 0.31/team-game, the
        bulk rate). Victim is drawn from dressed players only;
        apply_injury writes the same flags/history/long-term ledger
        bulk writes -- no parallel system. Idempotent; exhibitions
        (record_stats=False) never sideline anyone.
        """
        if self._injuries_rolled:
            return []
        self._injuries_rolled = True
        if not self.record_stats:
            return []
        import types as _types
        import injury_data as _inj
        out = []
        for side, team in (("home", self.home_team),
                           ("away", self.away_team)):
            dressed, seen = [], set()
            for a in self.agents:
                if a.side == side and id(a.player) not in seen:
                    seen.add(id(a.player)); dressed.append(a.player)
            if not dressed:
                continue
            shim = _types.SimpleNamespace(roster=dressed)
            victim, spec = _inj.roll_general_injury(
                shim, base_prob=_inj.QUICK_ENGINE_GENERAL_RATE)
            if victim is None or spec is None:
                continue
            games = _inj.apply_injury(victim, spec, team=team)
            self._blame_a_hit(side, victim, games, spec.get("type", ""))
            entry = {"player": victim, "event": "Injury",
                     "details": f"{spec.get('type')} ({games} games)"}
            self.notable_events.append(entry)
            self.game_log.append(
                f"INJURY: {_name(victim)} ({spec.get('type', 'injury')}, "
                f"~{games} games)")
            self._emit("injury", player=victim,
                       team=self._team_name(side),
                       injury_type=spec.get("type", "injury"),
                       games=games)
            out.append(entry)
        return out
    def _blame_a_hit(self, side, victim, games, injury):
        """Some of tonight's injuries were somebody's doing: most likely
        a man who has been finishing his checks all night."""
        hitters = [a for a in self.agents if a.side != side
                   and self.game_stats[a.pid]["hits"]]
        if hitters:
            self.fight_night.injured_by(self.rng_streams["fights"].choices(
                hitters, [self.game_stats[a.pid]["hits"] for a in hitters]
            )[0].player, victim)
            self._blamed.append((victim, games, injury))
    def is_complete(self):
        """True only when regulation/OT has actually finished.

        State-based, deliberately ignoring ``self.done`` (callers and
        probes set it by hand): a truncated game -- max_t hit in any
        period, tied or not -- is NOT complete and must never be
        treated as final (no shootout, no injuries, no stat flush,
        no winner). Shootout (period 5) only exists post-completion.
        """
        if self.period >= 5:
            # Period 5 exists only after a decided shootout; a tied
            # period-5 state (hand-set/probe) is not a final.
            return self.home_score != self.away_score
        tied = self.home_score == self.away_score
        if self.period >= 4:
            # OT goal ends it (regular or playoff sudden death);
            # regular-season OT expiring tied sends it to a shootout.
            # Playoff OT expiring tied just starts another OT period.
            if not tied:
                return True
            return not self.is_playoff and self.clock <= 0
        if self.period == 3:
            return self.clock <= 0 and not tied
        return False

    def _finalize_if_complete(self):
        """Shootout + injuries, only for a genuinely completed game.

        Returns True iff the game is final after this call. An
        incomplete (truncated/aborted) game is left resumable:
        ``done`` cleared, no shootout, no injury roll.
        """
        if self.period >= 5 and self.home_score == self.away_score \
                and not self.is_playoff:
            # Tied period-5 (unreachable in normal flow -- the
            # shootout unties before setting period 5): resolve it
            # with the shootout rather than stranding it incomplete
            # or, worse, recording a tied final.
            self._shootout()
        if not self.is_complete():
            self.done = False
            return False
        if self.home_score == self.away_score and not self.is_playoff:
            self._shootout()
        self.done = True
        self._roll_watched_injuries()
        return True

    def run_game(self, max_t=None):
        if max_t is None:
            max_t = 20000.0 if self.is_playoff else 4300.0
        self._headless = True
        while not self.done and self.t < max_t:
            self.step(self.DT)
            if self.period >= 4 and self.home_score != self.away_score:
                self.done = True
        # Lane I: completion gate BEFORE any shootout/final marking.
        # A max_t-truncated tied game previously went straight to a
        # shootout and returned as a final (period 5) result.
        _final = self._finalize_if_complete()
        if _final and _contract is not None:
            _contract.sync_canonical_stats(self, "spatial")
        return self.result()
    def contract_report(self, events=None):
        """engine_contract invariant report for this game."""
        if _contract is None:
            return {"engine": "spatial", "ok": False,
                    "violations": ["engine_contract unavailable"]}
        _contract.sync_canonical_stats(self, "spatial")
        return _contract.validate_game(self, "spatial", events=events)
    def result(self):
        zt = sum(self.zone_time.values()) or 1.0
        _final = self.is_complete()
        return {"final":_final,"complete":_final,
            "truncated":not _final,"period":self.period,
            "clock":max(0.0,self.clock),
            "scores":{"home":self.home_score,"away":self.away_score},
            "home_score":self.home_score,"away_score":self.away_score,
            "shots":dict(self.shots),"saves":dict(self.saves),
            "zone_time":{k:v/zt for k,v in self.zone_time.items()},
            "entries":dict(self.entries),
            "controlled_entries":dict(self.controlled_entries),
            "dump_entries":dict(self.dump_entries),
            "stoppages":dict(self.stoppages),
            "forced_turnovers":dict(self.forced_turnovers),
            "xg":dict(self.xg_for),"shot_kinds":dict(self.shot_kinds),
            "possession":dict(self.poss_time),
            "dwell_decomposition":(self._dwell.decomposition()
                                   if self._dwell.total_seconds > 0
                                   else None),
            "pp_opportunities":{s:self._pp_sequences.opportunities[s]
                                for s in ("home", "away")},
            "clustering":self.clustering(),"nn_spacing":self.mean_nn_spacing(),
            "spacing":self.spacing(),
            "attack_dir":{"home":self._dir("home"),"away":self._dir("away")},
            "period_dirs":dict(self._period_dirs)}
    def run_paced(self, pace):
        """Live coaching pace: pace() -> game-s per wall-s (0=paused,
        huge=sim-end). Sim advances only as watched, so coach calls
        land in the game they affect (EHM framework)."""
        import time as _time
        snap = None
        if not self.record_stats:
            snap = []
            for team in (self.home_team, self.away_team):
                for p in self._roster(team):
                    st = getattr(p, "stats", None)
                    if st is not None:
                        snap.append((p, dict(getattr(st, "__dict__", {}) or {})))
        last = _time.monotonic(); acc = 0.0
        while not self.done:
            rate = pace()
            now = _time.monotonic(); wall = min(0.25, now-last); last = now
            if rate <= 0:
                _time.sleep(0.05); continue
            acc += wall*rate
            steps = 0
            while acc >= self.DT and steps < 400 and not self.done:
                self.step(self.DT); acc -= self.DT; steps += 1
                if self.period >= 4 and self.home_score != self.away_score:
                    self.done = True
            if steps >= 400: acc = 0.0
            _time.sleep(0.01)
        if not self._finalize_if_complete():
            raise RuntimeError(
                "watched game ended incomplete "
                f"(period {self.period}, clock {self.clock:.1f}, "
                f"{self.home_score}-{self.away_score}); "
                "refusing to record it as final")
        if _contract is not None:
            _contract.sync_canonical_stats(self, "spatial")
        if self.record_stats:
            if not self.hold_stats: self._flush_season_stats()
        elif snap:
            for p, d in snap:
                try: p.stats.__dict__.update(d)
                except Exception: pass
        self._emit("game_end", winner=self.home_name
                   if self.home_score > self.away_score else self.away_name)
        winner = self.home_team if self.home_score > self.away_score else self.away_team
        loser = self.away_team if winner is self.home_team else self.home_team
        return winner, loser, (self.home_score, self.away_score), \
            self.game_log, self.notable_events
    def run(self):
        """GameSim-compatible: returns winner,loser,scores,log,notable."""
        snap = None
        if not self.record_stats:
            snap = []
            for team in (self.home_team, self.away_team):
                for p in self._roster(team):
                    st = getattr(p, "stats", None)
                    if st is not None:
                        snap.append((p, dict(getattr(st, "__dict__", {}) or {})))
        _res = self.run_game()
        if not _res.get("final"):
            raise RuntimeError(
                "spatial game did not complete "
                f"(period {self.period}, clock {self.clock:.1f}, "
                f"{self.home_score}-{self.away_score}); "
                "refusing to flush stats or declare a winner")
        if self.record_stats: self._flush_season_stats()
        elif snap:
            for p, d in snap:
                try: p.stats.__dict__.update(d)
                except Exception: pass
        self._emit("game_end", winner=self.home_name
                   if self.home_score > self.away_score else self.away_name)
        winner = self.home_team if self.home_score > self.away_score else self.away_team
        loser = self.away_team if winner is self.home_team else self.home_team
        return winner, loser, (self.home_score, self.away_score), \
            self.game_log, self.notable_events
    def _flush_season_stats(self):
        if self._season_stats_flushed: return
        self._season_stats_flushed = True
        self.stat_sheets_before = {
            id(p): dict(vars(p.stats))
            for t in (self.home_team, self.away_team) for p in t.roster
            if getattr(p, "stats", None) is not None}
        # The result stands, so tonight's fights cost what they cost and
        # both clubs remember them.
        night = self.fight_night
        night.league = self.league
        for hurt in self._blamed:
            night.remember(*hurt)
        night.settle()
        if not self.preseason:
            try:
                import parity_engine as _pe_sp2
                _pe_sp2.record_result(
                    self.home_team, self.away_team,
                    self.home_score > self.away_score,
                    went_ot=self.period > 3
                    or self._so_winner is not None)
            except Exception:
                pass
        dressed = {a.pid for a in self.agents if a.toi > 0}
        # Game-winning goal: winner's (loser_total+1)th goal.
        gwg_pid = None
        # Goalie decision (NHL): one per team -- the goalies of
        # record when the GWG was scored (shootout: in net at the
        # end).  A relief appearance books GP/SA/GA/TOI but no
        # decision unless he was in for the GWG; previously every
        # dressed goalie took the win/loss and shutout.
        decision_pid = {}
        if self.home_score != self.away_score:
            winner = "home" if self.home_score > self.away_score else "away"
            if self._so_winner is not None:
                decision_pid = {
                    s: self.goalies[s].pid if self.goalies.get(s) else None
                    for s in ("home", "away")}
            else:
                need = min(self.home_score, self.away_score) + 1
                count = 0
                for i, (side, pid) in enumerate(self._goal_seq):
                    if side == winner:
                        count += 1
                        if count == need:
                            gwg_pid = pid
                            if i < len(self._goal_goalies):
                                decision_pid = dict(zip(
                                    ("home", "away"),
                                    self._goal_goalies[i]))
                            break
        for a in self.agents:
            gs = self.game_stats[a.pid]; st = getattr(a.player, "stats", None)
            if st is None: continue
            try:
                if a.pid in dressed: st.games_played += 1
                if a.role == "G":
                    st.saves += gs["saves"]
                    st.shots_against += gs["shots_against"]
                    st.goals_against += gs["goals_against"]
                    opp_goals = self.away_score if a.side == "home" \
                        else self.home_score
                    my_goals = self.home_score if a.side == "home" \
                        else self.away_score
                    st.minutes_played = float(
                        getattr(st, "minutes_played", 0.0) or 0.0) \
                        + float(getattr(a, "toi", 0.0) or 0.0) / 60.0
                    if a.pid in dressed and \
                            decision_pid.get(a.side) == a.pid:
                        from game_classes import (
                            record_goalie_decision as _rgd_sp)
                        _rgd_sp(st, my_goals > opp_goals,
                                went_ot=(self.period > 3
                                         or self._so_winner is not None),
                                is_playoff=bool(getattr(
                                    self, "is_playoff", False)))
                    # Individual shutout only for a complete game:
                    # a combined shutout credits neither goalie.
                    if a.pid in dressed and opp_goals == 0 \
                            and gs["goals_against"] == 0 \
                            and not any(b is not a and b.role == "G"
                                        and b.side == a.side and b.toi > 0
                                        for b in self.agents) \
                            and hasattr(st, "shutouts"):
                        st.shutouts += 1
                    if hasattr(st, "_update_goalie_stats"):
                        st._update_goalie_stats()
                    try:
                        from game_classes import (
                            sync_player_stat_mirrors as _sync_sp)
                        _sync_sp(a.player)
                    except Exception:
                        pass
                else:
                    st.goals += gs["goals"]; st.assists += gs["assists"]
                    st.shots += gs["shots_on_goal"]
                    st.plus_minus = int(getattr(st,"plus_minus",0) or 0) \
                        + gs["plus_minus"]
                    st.hits += gs["hits"]
                    st.blocked_shots += gs["blocked_shots_by"]
                    if hasattr(st, "takeaways"):
                        st.takeaways += gs["takeaways"]
                    st.power_play_goals = int(
                        getattr(st,"power_play_goals",0) or 0) \
                        + gs["power_play_goals"]
                    st.power_play_assists = int(
                        getattr(st,"power_play_assists",0) or 0) \
                        + gs["power_play_assists"]
                # Momentum: the same form tracker full-sim games feed.
                _note = record_performance(
                    a.player, gs["goals"], gs["assists"],
                    team=self._team(a.side), is_playoff=self.is_playoff,
                    saves=gs["saves"], shots_against=gs["shots_against"])
                if _note:
                    self.notable_events.append(
                        {"player": a.player, "event": _note})
                st.penalties_in_minutes = int(
                    getattr(st,"penalties_in_minutes",0) or 0) \
                    + gs["penalty_minutes"]
                if hasattr(st, "penalties"):
                    st.penalties += gs["penalties"]
                # Extended fields (getattr-read by screens/analytics;
                # schema promotion in game_classes is the parent lane).
                for field_name, val in (
                        ("time_on_ice", a.toi), ("pp_toi", a.pp_toi),
                        ("pk_toi", a.pk_toi),
                        ("faceoff_wins", gs["faceoff_wins"]),
                        ("faceoff_losses", gs["faceoff_losses"]),
                        ("giveaways", gs["giveaways"]),
                        ("shorthanded_goals", gs["shorthanded_goals"]),
                        ("shorthanded_assists", gs["shorthanded_assists"]),
                        ("empty_net_goals", gs["empty_net_goals"]),
                        ("shot_attempts", gs["shot_attempts"]),
                        ("missed_shots", gs["missed_shots"]),
                        ("game_winning_goals", 1 if a.pid == gwg_pid else 0)):
                    try:
                        setattr(st, field_name,
                                (getattr(st, field_name, 0) or 0) + val)
                    except Exception:
                        pass
            except Exception:
                pass
