"""engine_contract.py -- ONE hockey truth for bulk + spatial (Prompt Pack 1).

The watched game (spatial_hockey_engine.SpatialHockeySim) and the bulk /
day-sim game (simulation.GameSim) are different *fidelities* of the same
hockey.  ("bulk" here always means GameSim. bulk_event_model, which
plays Quick games, has no sim object to check; it books its own lines.)
They may disagree about outcomes; they may not disagree about
what a stat is called, what manpower a penalty state produces, how long
a period is, or which invariants a finished box score satisfies.  This
module is that shared contract:

* ``CANONICAL_STAT_KEYS`` -- the per-player per-game stat line both
  engines must be able to produce, under exactly these names.
  ``ALIASES`` maps each engine's legacy spellings onto them
  (bulk ``g``/``faceoffs_won``/``power_play_time`` vs spatial
  ``goals``/``faceoff_wins``/``pp_toi``).  ``normalize_stat_line``
  projects any engine line onto the canonical set -- identical keys,
  every player, both engines.  Engine-specific extension keys (corsi,
  zone entries, grade-a shots, ...) may exist alongside; they are not
  part of the contract and consumers must not require them.
* Rules as pure functions: period lengths, base/target skaters
  (incl. 3v3 OT -> 4v3 on a penalty, minimum 3 skaters, goalie pull),
  PP-goal termination by penalty kind, plus/minus eligibility,
  standings points + NHL tiebreak order, faceoff dot by stoppage.
  Engines call these (or are conformance-tested against them) instead
  of re-deriving them.
* Event contract: ``CANONICAL_EVENT_TYPES`` + required fields
  (type/period/clock/home_score/away_score).  Both engines already
  emit this envelope; ``validate_events`` proves it.
* ``sync_canonical_stats(sim, engine)`` -- final-whistle hook each
  engine calls so its own ``game_stats`` lines carry every canonical
  key with the canonical value (bulk mirrors ``g`` -> ``goals`` etc.;
  spatial syncs agent TOI splits and the game-winning goal).  After
  sync, a consumer reading canonical keys gets the same truth from
  either engine with no per-engine branching.
* ``validate_game(sim, engine, events=None)`` -- invariant report:
  identical stat keys, score == player goals (+1 shootout winner),
  assists <= 2/goals, PP/SH/EN subsets, exactly one GWG in a decided
  non-shootout game, faceoff wins == opponent losses, goalie
  saves+GA vs shots against, skater TOI sums inside the manpower
  envelope, clock/period in range, event scores/clocks monotone.
  Returns a report dict; never raises on engine state.

* Definitions ledger (fresh-audit fix lane A): metric *meanings*
  (zone dwell, entries, assists/goal, PP%, offside, faceoffs, shots,
  GPG -- numerator/denominator/unit, which generators can emit each,
  loud schema validation) live in ``definitions_ledger.py`` and are
  re-exported below as ``DEFINITIONS`` / ``compute_metrics`` /
  ``dwell_decomposition`` / ``SchemaError``.  This module remains the
  stat-key/rules/invariant contract; the ledger is the metric-
  definition contract.  A number reported under a canonical metric
  name must come from the ledger, or be marked
  incommensurable/unavailable -- never a generator-local counter
  wearing the canonical name.

Dead-engine note (lane F P2-13): ``quick_sim.AdvancedGameSim`` has no
production caller (only tests / validate_scoring_season /
playtest_driver / archive), but ``quick_sim`` the *module* is shipped
production code -- game_manager/main/native_ui import ``best_lines``,
``flatten_lineup``, ``roll_game_injury``, ``resolve_game_lineup`` from
it, and simulation.py itself imports ``resolve_game_lineup``.  Archiving
the module would break the shipped game; extracting the class is a
separate, larger move.  The guard test in
tests/test_promptpack_conformance.py pins the current truth: no
production file may instantiate AdvancedGameSim or import
coordinate_simulation outside quick_sim, so the dead engine cannot
quietly come back to life.  See qa_promptpack_laneA/REPORT.md.
"""
from __future__ import annotations

import definitions_ledger as _definitions

# Definitions ledger re-exports (lane A): one import surface for the
# contract + the metric definitions.  No engine behaviour changes.
DEFINITIONS = _definitions.METRICS
LEDGER_VERSION = _definitions.LEDGER_VERSION
MetricDef = _definitions.MetricDef
SchemaError = _definitions.SchemaError
compute_metrics = _definitions.compute_metrics
validate_count_block = _definitions.validate_count_block
dwell_decomposition = _definitions.dwell_decomposition
entries_from_events = _definitions.entries_from_events
assists_from_goal_events = _definitions.assists_from_goal_events
# Ledger v2 shared adapters (pass2 lane1): one implementation of entry
# classification, PP advantage sequences, dwell segments, hazard
# conversion and loud unavailable status for every generator.
classify_entry = _definitions.classify_entry
penalty_skaters = _definitions.penalty_skaters
AdvantageSequenceTracker = _definitions.AdvantageSequenceTracker
pp_opportunities_from_strength_states = (
    _definitions.pp_opportunities_from_strength_states)
DwellSegmentAccumulator = _definitions.DwellSegmentAccumulator
generator_capability = _definitions.generator_capability
unavailable_metrics = _definitions.unavailable_metrics
make_canonical_block = _definitions.make_canonical_block
hazard_probability = _definitions.hazard_probability
ONE_GENERATOR_CONVERGENCE = _definitions.ONE_GENERATOR_CONVERGENCE

CONTRACT_VERSION = 3  # v3: ledger v2 adapters + power_play_start event

# ---------------------------------------------------------------- stats
# Canonical per-player per-game keys.  Order is presentation order.
CANONICAL_STAT_KEYS = (
    "goals", "assists",
    "shots_on_goal", "shot_attempts", "missed_shots", "blocked_shots_by",
    "hits", "plus_minus",
    "penalty_minutes", "penalties",
    "power_play_goals", "power_play_assists",
    "shorthanded_goals", "shorthanded_assists",
    "empty_net_goals", "game_winning_goals",
    "faceoff_wins", "faceoff_losses",
    "takeaways", "giveaways",
    "toi", "pp_toi", "pk_toi",
    "saves", "shots_against", "goals_against",
    "shootout_goals", "shootout_attempts",
)
_CANON = frozenset(CANONICAL_STAT_KEYS)
_FLOAT_KEYS = frozenset(("toi", "pp_toi", "pk_toi"))

# Legacy spellings per engine -> canonical.  Spatial is already
# canonical except the keys sync adds; bulk carries the historical
# short names.  ``blocked_shots_by``/``shots_blocked`` in bulk are two
# ledgers for the same event class (template key vs shot-resolution
# key); normalize takes the max, never the sum (no double count).
ALIASES = {
    "bulk": {
        "g": "goals", "a": "assists",
        "faceoffs_won": "faceoff_wins", "faceoffs_lost": "faceoff_losses",
        "power_play_time": "pp_toi", "penalty_kill_time": "pk_toi",
        "short_handed_goals": "shorthanded_goals",
        "penalty_kill_goals": "shorthanded_goals",
        "penalty_kill_assists": "shorthanded_assists",
        "time_on_ice": "toi",
        "shots_blocked": "blocked_shots_by",
        "pim": "penalty_minutes",
    },
    "spatial": {
        "time_on_ice": "toi",
        "faceoffs_won": "faceoff_wins", "faceoffs_lost": "faceoff_losses",
        "short_handed_goals": "shorthanded_goals",
        "pim": "penalty_minutes",
    },
}
# Canonical keys an engine historically did not track at all in
# game_stats (sync_canonical_stats now fills them; listed so the gap
# stays visible if a hook is ever dropped).
HISTORICAL_GAPS = {
    "bulk": ("goals", "assists", "faceoff_wins", "faceoff_losses",
             "pp_toi", "pk_toi", "toi", "shorthanded_goals",
             "shorthanded_assists", "penalty_minutes", "penalties",
             "game_winning_goals", "shootout_goals",
             "shootout_attempts", "plus_minus"),
    "spatial": ("game_winning_goals", "shootout_attempts"),
}


def new_stat_line():
    """A zeroed canonical stat line (the shared template)."""
    return {k: (0.0 if k in _FLOAT_KEYS else 0)
            for k in CANONICAL_STAT_KEYS}


def _num(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def normalize_stat_line(raw, engine):
    """Project one engine stat dict onto the canonical keys.

    Identical key set for every player in both engines.  When both a
    canonical key and a legacy alias are present the canonical value
    wins if nonzero, else the alias (post-sync lines carry both and
    agree; pre-sync bulk lines carry only the alias).  The one
    exception is blocked shots, where bulk's two ledgers take max().
    """
    raw = raw or {}
    aliases = ALIASES.get(engine, {})
    out = new_stat_line()
    for key, val in raw.items():
        canon = key if key in _CANON else aliases.get(key)
        if canon is None:
            continue
        v = _num(val)
        if canon == "blocked_shots_by":
            out[canon] = max(out[canon], v)
        elif v and not out[canon]:
            out[canon] = v
        elif key in _CANON and v:
            out[canon] = v
    for k in CANONICAL_STAT_KEYS:
        if k not in _FLOAT_KEYS:
            out[k] = int(round(out[k]))
    return out


def raw_key_gaps(raw, engine):
    """Canonical keys with neither canonical nor alias spelling present
    in a raw engine line (i.e. the engine does not track them there)."""
    raw = raw or {}
    aliases = ALIASES.get(engine, {})
    covered = set()
    for key in raw:
        if key in _CANON:
            covered.add(key)
        elif key in aliases:
            covered.add(aliases[key])
    return [k for k in CANONICAL_STAT_KEYS if k not in covered]


# ---------------------------------------------------------------- rules
REG_PERIODS = 3
PERIOD_SECONDS = 1200
REG_OT_SECONDS = 300
MIN_SKATERS = 3
MAX_SKATERS = 6  # 5 + pulled-goalie extra attacker


def is_reg_ot(period, is_playoff):
    """Regular-season overtime: period 4, 5 min, 3v3, then shootout.
    Playoff OT is continuous 20-min 5v5 periods, never a shootout."""
    return period == 4 and not is_playoff


def period_length(period, is_playoff=False):
    if is_reg_ot(period, is_playoff):
        return REG_OT_SECONDS
    return PERIOD_SECONDS


def base_skaters(period, is_playoff=False, any_penalty=False):
    """Even-strength skaters per side before penalties/pull.

    Reg OT is 3v3; a penalty there gives the other side a man instead of
    taking one away (4v3, then 5v3): see target_skaters.
    """
    if is_reg_ot(period, is_playoff):
        return 4 if any_penalty else 3
    return 5


def target_skaters(period=1, is_playoff=False, own_penalties=0,
                   opp_penalties=0, goalie_pulled=False):
    """Skaters a side should have on the ice for a penalty state.

    own/opp_penalties count *manpower-loss* penalties only
    (coincidental/misconduct excluded).  Minimum 3 skaters: further
    penalties queue with frozen clocks (Rule 19.1) instead of
    dropping a team to 2.
    """
    own, opp = int(own_penalties or 0), int(opp_penalties or 0)
    if is_reg_ot(period, is_playoff):
        n = min(5, 3 + max(0, opp - own))
    else:
        n = base_skaters(period, is_playoff) - own
    if goalie_pulled:
        n += 1
    return max(MIN_SKATERS, min(MAX_SKATERS, n))


def manpower_state(period=1, is_playoff=False, home_penalties=0,
                   away_penalties=0, home_pulled=False, away_pulled=False):
    """(home_skaters, away_skaters, label) for a penalty/pull state."""
    h = target_skaters(period, is_playoff, home_penalties,
                       away_penalties, home_pulled)
    a = target_skaters(period, is_playoff, away_penalties,
                       home_penalties, away_pulled)
    return h, a, f"{h}v{a}"


# Penalty kinds and what a power-play goal does to them.
PENALTY_KINDS = ("minor", "double", "major", "misconduct", "fighting")
PENALTY_MINUTES = {"minor": 2, "double": 4, "major": 5,
                   "misconduct": 10, "fighting": 5}
_MANPOWER_KINDS = frozenset(("minor", "double", "major"))


def penalty_reduces_manpower(kind):
    return kind in _MANPOWER_KINDS


def pp_goal_penalty_effect(kind, seconds_remaining=None):
    """'terminate' | 'stage' | 'serve_full' for a PP goal against a
    penalty of this kind.  Minor ends; double-minor stages down to a
    single minor (or ends if already inside its second half); major,
    misconduct and fighting are served in full."""
    if kind == "minor":
        return "terminate"
    if kind == "double":
        if seconds_remaining is not None and seconds_remaining <= 120:
            return "terminate"
        return "stage"
    return "serve_full"


def plus_minus_counts(power_play_goal):
    """NHL: no plus/minus on power-play goals; SH and EN goals count."""
    return not power_play_goal


def standings_points(won, ot_so_loss, is_playoff=False):
    """2 for a win, 1 for an OT/SO loss (regular season only)."""
    if is_playoff:
        return 0
    return 2 if won else (1 if ot_so_loss else 0)


def standings_sort_key(row):
    """NHL tiebreak order as a descending sort key:
    points -> regulation wins (RW) -> regulation+OT wins (ROW) ->
    total wins -> goal differential -> goals for.  Head-to-head is
    pairwise and cannot live in a sort key; callers apply it between
    still-tied teams.  Missing RW/ROW read as 0 (the historical
    standings dict tracked neither -- lane F 1.1; writers now book
    them via apply_standings_result, readers backfill old rows from
    game_results via rw_row_from_results)."""
    g = lambda k: _num(row.get(k, 0)) if isinstance(row, dict) else 0
    return (g("Points") or g("points"), g("RW"), g("ROW"),
            g("W") or g("wins"),
            g("GD") or (g("GF") - g("GA")), g("GF"))


# Standings row shape every writer books.  RW = regulation wins,
# ROW = regulation + overtime wins (shootout wins count in W only).
STANDINGS_KEYS = ("W", "L", "OTL", "RW", "ROW", "Points")


def new_standings_row():
    return {k: 0 for k in STANDINGS_KEYS}


def decided_in(overtime=False, shootout=False):
    """'REG' | 'OT' | 'SO' from a result's OT/SO flags.  A shootout
    game also went through OT, but the win is neither RW nor ROW."""
    if shootout:
        return "SO"
    return "OT" if overtime else "REG"


def standings_delta(won, overtime=False, shootout=False,
                    is_playoff=False):
    """One team's standings increment for one game.  Playoff and
    preseason games book nothing (callers gate preseason)."""
    d = new_standings_row()
    if is_playoff:
        return d
    kind = decided_in(overtime, shootout)
    if won:
        d["W"] = 1
        d["Points"] = 2
        if kind == "REG":
            d["RW"] = 1
        if kind in ("REG", "OT"):
            d["ROW"] = 1
    elif kind in ("OT", "SO"):
        d["OTL"] = 1
        d["Points"] = 1
    else:
        d["L"] = 1
    return d


def apply_standings_result(row, won, overtime=False, shootout=False,
                           is_playoff=False):
    """Book one result into a standings row in place (old rows that
    predate RW/ROW gain the keys at 0; backfill of their history is
    the caller's one-time rw_row_from_results job)."""
    if not isinstance(row, dict):
        row = new_standings_row()
    for k in STANDINGS_KEYS:
        row.setdefault(k, 0)
    for k, v in standings_delta(won, overtime, shootout,
                                 is_playoff).items():
        row[k] = int(_num(row.get(k))) + v
    return row


def _result_team_name(v):
    if v is None:
        return ""
    return str(getattr(v, "team_name", v) or "")


def regular_season_results(gm):
    """This season's regular-season results, oldest first. The list keeps
    more than one season, exhibitions and playoff games included."""
    league = getattr(gm, "league", None)
    year = getattr(league, "season_year", None)
    playoff_games = {
        (e.get("date"), _result_team_name(e.get("home_team")))
        for e in getattr(league, "schedule", None) or ()
        if isinstance(e, dict) and e.get("playoff")}
    out = []
    for r in getattr(gm, "game_results", None) or ():
        if not isinstance(r, dict) or r.get("preseason") \
                or r.get("playoff") or r.get("is_playoff"):
            continue
        day = r.get("date")
        if year and day is not None and (day.year, day.month) < (year, 9):
            continue
        if (day, _result_team_name(r.get("home_team"))) in playoff_games:
            continue
        out.append(r)
    return out


def rw_row_from_results(results):
    """Derive {team_name: standings row} from recorded game_results
    OT/SO flags.  Preseason/playoff-flagged and undecided entries are
    skipped; winner falls back to the score.  Used to backfill
    RW/ROW on standings rows written before they were tracked --
    exact only over the results still retained (game_manager trims
    game_results), so live writers must book incrementally."""
    out = {}
    for r in results or []:
        if not isinstance(r, dict):
            continue
        if r.get("preseason") or r.get("playoff") or r.get("is_playoff"):
            continue
        hn = _result_team_name(r.get("home_team"))
        an = _result_team_name(r.get("away_team"))
        wn = _result_team_name(r.get("winner"))
        if not hn or not an or hn == an:
            continue
        if wn not in (hn, an):
            hs, aws = r.get("home_score"), r.get("away_score")
            if hs is None or aws is None or hs == aws:
                continue
            wn = hn if hs > aws else an
        for name in (hn, an):
            row = out.setdefault(name, new_standings_row())
            apply_standings_result(
                row, name == wn,
                overtime=bool(r.get("overtime")),
                shootout=bool(r.get("shootout")))
    return out


# Faceoff dot (attacking-team-relative zone) by stoppage reason.
FACEOFF_ZONE = {
    "opening": "neutral", "goal": "neutral", "period_start": "neutral",
    "offside": "neutral", "intentional_offside": "defensive",
    "icing": "defensive", "goalie_freeze": "defensive",
    "penalty": "defensive", "puck_out_defending": "defensive",
    "hand_pass_defensive": "defensive",
}


def faceoff_zone(reason):
    return FACEOFF_ZONE.get(str(reason or "").lower(), "neutral")


# Named infractions both engines draw from (name -> base minutes).
# Weights stay engine calibration; the *vocabulary* is shared so a
# penalty event means the same thing in either engine.  Spatial's
# lowercase spellings normalize onto these names.
INFRACTIONS = {
    "Tripping": 2, "Hooking": 2, "Slashing": 2, "Interference": 2,
    "High-sticking": 2, "Cross-checking": 2, "Roughing": 2,
    "Holding": 2, "Boarding": 2, "Charging": 2, "Elbowing": 2,
    "Delay of game": 2, "Too many men": 2,
    "Unsportsmanlike conduct": 2, "Kneeing": 2, "Fighting": 5,
}


def canonical_infraction(name):
    n = str(name or "").strip().lower()
    for canon in INFRACTIONS:
        if canon.lower() == n:
            return canon
    return None


# --------------------------------------------------------------- events
# Types either engine may emit.  An engine need not emit all of them
# (bulk has fights/brawls, spatial has zone_entry/regroup), but it may
# not invent a type outside this set without adding it here -- that is
# what stops watch-screen features silently dying per engine.
CANONICAL_EVENT_TYPES = frozenset((
    "game_start", "game_end", "period_start", "period_end",
    "faceoff", "goal", "shot", "save", "missed_shot", "blocked_shot",
    "pass", "hit", "turnover", "battle",
    "penalty", "delayed_penalty", "delayed_extra_attacker",
    # Canonical PP advantage-sequence start (ledger v2): emitted by
    # spatial and bulk when a sequence starts; counting these events
    # must equal team_stats power_play_opportunities.
    "power_play_start",
    "penalty_expired", "penalty_shot", "fight", "brawl",
    "offside", "delayed_offside_tagup", "icing", "puck_over_glass",
    "goalie_freeze",
    "goalie_pulled", "goalie_back", "goalie_change",
    "line_change", "timeout", "tactics_change", "coach_order",
    "zone_entry", "dump_in", "clear", "chip_out", "regroup",
    "shootout_start", "shootout_attempt", "shootout_end",
    "milestone", "skate",
    # Bulk emits this via controversy_system.period_controversy_tick;
    # it was missing here, so validate_events flagged a legitimate
    # bulk stream (found lane A conformance regression run).
    "controversy",
    # The physical game: an uncalled foul, a debt opened by a hit that hurt
    # somebody, and the goal that answers one; injuries in watched games.
    "missed_call", "receipt_open", "statement_goal", "injury",
))
REQUIRED_EVENT_FIELDS = ("type", "period", "clock",
                         "home_score", "away_score")


def validate_events(events, is_playoff=False):
    """Envelope/monotonicity violations for an event stream."""
    out = []
    prev_t = None
    prev_h = prev_a = 0
    for i, ev in enumerate(events or []):
        if not isinstance(ev, dict):
            out.append(f"event[{i}] not a dict")
            continue
        for f in REQUIRED_EVENT_FIELDS:
            if f not in ev:
                out.append(f"event[{i}] {ev.get('type')} missing {f}")
        if ev.get("type") not in CANONICAL_EVENT_TYPES:
            out.append(f"event[{i}] unknown type {ev.get('type')!r}")
        period = int(_num(ev.get("period", 1))) or 1
        clock = _num(ev.get("clock", 0))
        if period < 1:
            out.append(f"event[{i}] period {period}")
        if not (-30 <= clock <= period_length(period, is_playoff) + 1):
            out.append(f"event[{i}] clock {clock} period {period}")
        t = ev.get("t")
        if t is not None:
            if prev_t is not None and _num(t) < prev_t - 1.0:
                out.append(f"event[{i}] t goes backwards "
                           f"{prev_t}->{t}")
            prev_t = max(prev_t or 0.0, _num(t))
        h, a = int(_num(ev.get("home_score", 0))), \
            int(_num(ev.get("away_score", 0)))
        if h < prev_h or a < prev_a:
            out.append(f"event[{i}] score goes backwards "
                       f"{prev_h}-{prev_a}->{h}-{a}")
        prev_h, prev_a = max(prev_h, h), max(prev_a, a)
    return out


# ------------------------------------------------------------- syncing
def _pos_of(player):
    v = getattr(player, "primary_position", None)
    v = getattr(v, "value", v)
    if v is None and isinstance(player, dict):
        v = player.get("primary_position") or player.get("position")
    return str(v or "").upper()


def _goal_winning_pid(goal_seq, home_score, away_score, shootout=False):
    """GWG scorer pid: the winner's (loser_total+1)th goal.  Shootout
    deciders credit no player GWG (the +1 team goal is not a player
    goal)."""
    if shootout or home_score == away_score:
        return None
    winner = "home" if home_score > away_score else "away"
    need = min(home_score, away_score) + 1
    count = 0
    for side, pid in goal_seq or []:
        if side == winner:
            count += 1
            if count == need:
                return pid
    return None


_SHORT_NAMES = {"g": "goals", "a": "assists",
                "faceoffs_won": "faceoff_wins",
                "faceoffs_lost": "faceoff_losses"}


def sync_canonical_stats(sim, engine):
    """Final-whistle hook: write every canonical key into each
    game_stats line with its canonical value.  Idempotent; touches no
    calibration, no season stats, no legacy keys (bulk ``g`` stays).
    Returns the number of lines synced."""
    gs_all = getattr(sim, "game_stats", None) or {}
    home_score = int(_num(getattr(sim, "home_score", 0)))
    away_score = int(_num(getattr(sim, "away_score", 0)))
    shootout = bool(getattr(sim, "went_to_shootout", False)
                    or getattr(sim, "_so_winner", None))
    if engine == "spatial":
        for a in getattr(sim, "agents", []) or []:
            line = gs_all.get(a.pid)
            if line is None:
                continue
            line["toi"] = float(getattr(a, "toi", 0.0) or 0.0)
            line["pp_toi"] = float(getattr(a, "pp_toi", 0.0) or 0.0)
            line["pk_toi"] = float(getattr(a, "pk_toi", 0.0) or 0.0)
        goal_seq = getattr(sim, "_goal_seq", [])
    else:
        goal_seq = getattr(sim, "_contract_goal_seq", [])
        pim0 = getattr(sim, "_contract_pim0", None) or {}
        pen0 = getattr(sim, "_contract_pen0", None) or {}
        toi_map = getattr(sim, "player_toi", None) or {}
        for pid, line in gs_all.items():
            if not isinstance(line, dict):
                continue
            player = line.get("player")
            # Per-game PIM/penalties: bulk books them live onto season
            # stats only; the diff vs the pre-game snapshot is the
            # per-game truth (snapshot taken in GameSim.__init__).
            if pid in pim0 and player is not None:
                st = getattr(player, "stats", None)
                if st is not None:
                    # max() keeps sync idempotent: with
                    # record_stats=False the season sheet is restored
                    # after the first sync, so a second sync's diff
                    # reads 0 and must not erase the booked truth.
                    line["penalty_minutes"] = max(
                        int(_num(line.get("penalty_minutes"))), 0,
                        int(_num(getattr(
                            st, "penalties_in_minutes", 0))) - pim0[pid])
                    line["penalties"] = max(
                        int(_num(line.get("penalties"))), 0,
                        int(_num(getattr(st, "penalties", 0)))
                        - pen0.get(pid, 0))
            if not _num(line.get("time_on_ice")) and pid in toi_map:
                line["time_on_ice"] = _num(toi_map[pid])
    gwg_pid = _goal_winning_pid(goal_seq, home_score, away_score,
                                shootout)
    n = 0
    for pid, line in gs_all.items():
        if not isinstance(line, dict):
            continue
        canon = normalize_stat_line(line, engine)
        canon["game_winning_goals"] = 1 if pid == gwg_pid else 0
        line.update(canon)
        if engine == "spatial":
            # The box score, three stars and impact stories read the short
            # names the day simulation writes.
            for short, full in _SHORT_NAMES.items():
                line[short] = canon[full]
        n += 1
    return n


def snapshot_penalty_baseline(sim):
    """Bulk hook (GameSim.__init__): remember season PIM/penalty counts
    so sync_canonical_stats can diff out this game's bookings."""
    pim0, pen0 = {}, {}
    for team in (getattr(sim, "home_team", None),
                 getattr(sim, "away_team", None)):
        for p in getattr(team, "roster", None) or []:
            st = getattr(p, "stats", None)
            if st is None or getattr(p, "id", None) is None:
                continue
            pim0[p.id] = int(_num(getattr(st, "penalties_in_minutes", 0)))
            pen0[p.id] = int(_num(getattr(st, "penalties", 0)))
    sim._contract_pim0, sim._contract_pen0 = pim0, pen0
    sim._contract_goal_seq = []
    return len(pim0)


def record_goal(sim, side, pid):
    """Bulk hook (_handle_goal): append to the shared goal sequence
    GWG derivation reads.  Spatial already keeps ``_goal_seq``."""
    seq = getattr(sim, "_contract_goal_seq", None)
    if seq is None:
        seq = sim._contract_goal_seq = []
    seq.append((side, pid))


# ----------------------------------------------------------- validation
def _team_of_pid(sim, engine):
    """pid -> 'home'/'away' from agents (spatial) or rosters (bulk)."""
    out = {}
    if engine == "spatial":
        for a in getattr(sim, "agents", []) or []:
            out[a.pid] = a.side
    for side, team in (("home", getattr(sim, "home_team", None)),
                       ("away", getattr(sim, "away_team", None))):
        for p in getattr(team, "roster", None) or []:
            if getattr(p, "id", None) is not None:
                out.setdefault(p.id, side)
    return out


def elapsed_seconds(sim, is_playoff=False):
    """Game seconds played, from period/clock (shootout adds none)."""
    period = int(_num(getattr(sim, "period", 1))) or 1
    clock = _num(getattr(sim, "clock", 0))
    total = 0.0
    for p in range(1, min(period, 5)):
        total += period_length(p, is_playoff)
    if period >= 5 and not is_playoff:
        return total  # shootout: no clock
    total += max(0.0, period_length(period, is_playoff)
                     - max(0.0, clock))
    return total


def validate_game(sim, engine, events=None, final=True):
    """Invariant report for one engine's game.  ``ok`` is True iff no
    hard violations; soft mismatches (known engine accounting quirks,
    e.g. EN goals charged to a pulled goalie's GA in bulk but not
    spatial) land in ``warnings`` with numbers, never silently."""
    is_playoff = bool(getattr(sim, "is_playoff", False))
    home_score = int(_num(getattr(sim, "home_score", 0)))
    away_score = int(_num(getattr(sim, "away_score", 0)))
    period = int(_num(getattr(sim, "period", 1))) or 1
    clock = _num(getattr(sim, "clock", 0))
    shootout = bool(getattr(sim, "went_to_shootout", False)
                    or getattr(sim, "_so_winner", None))
    violations, warnings = [], []

    gs_all = getattr(sim, "game_stats", None) or {}
    team_of = _team_of_pid(sim, engine)
    lines = {}
    gap_counts = {}
    for pid, raw in gs_all.items():
        if not isinstance(raw, dict):
            continue
        lines[pid] = normalize_stat_line(raw, engine)
        for k in raw_key_gaps(raw, engine):
            gap_counts[k] = gap_counts.get(k, 0) + 1
    if not lines:
        violations.append("no game_stats lines")
    key_sets = {frozenset(l) for l in lines.values()}
    if key_sets != {_CANON}:
        violations.append(f"canonical key sets differ: {key_sets}")
    if gap_counts:
        warnings.append(
            "raw lines missing canonical/alias keys (sync fills): "
            + ", ".join(f"{k}x{v}" for k, v in sorted(gap_counts.items())))

    sums = {s: new_stat_line() for s in ("home", "away")}
    skater_toi = {"home": 0.0, "away": 0.0}
    for pid, line in lines.items():
        side = team_of.get(pid)
        if side not in sums:
            continue
        for k in CANONICAL_STAT_KEYS:
            sums[side][k] += line[k]
        raw = gs_all.get(pid) or {}
        if _pos_of(raw.get("player")) != "G":
            skater_toi[side] += line["toi"]

    if final:
        if home_score == away_score:
            violations.append(f"tied final {home_score}-{away_score}")
        if is_playoff and shootout:
            violations.append("playoff game decided by shootout")
        for side, score in (("home", home_score), ("away", away_score)):
            player_goals = sums[side]["goals"]
            so_bonus = 1 if (shootout and score > (
                away_score if side == "home" else home_score)) else 0
            if player_goals + so_bonus != score:
                violations.append(
                    f"{side} score {score} != player goals "
                    f"{player_goals} + shootout bonus {so_bonus}")
        gwg = sums["home"]["game_winning_goals"] + \
            sums["away"]["game_winning_goals"]
        want_gwg = 0 if shootout else 1
        if gwg != want_gwg:
            violations.append(f"GWG total {gwg} != {want_gwg}")

    for side in ("home", "away"):
        s, opp = sums[side], sums["away" if side == "home" else "home"]
        if s["assists"] > 2 * s["goals"]:
            violations.append(f"{side} assists {s['assists']} > "
                              f"2*goals {s['goals']}")
        for k in ("power_play_goals", "shorthanded_goals",
                  "empty_net_goals"):
            if s[k] > s["goals"]:
                violations.append(f"{side} {k} {s[k]} > goals {s['goals']}")
        if s["power_play_assists"] > s["assists"]:
            violations.append(f"{side} PP assists > assists")
        if s["shorthanded_assists"] > s["assists"]:
            violations.append(f"{side} SH assists > assists")
        if s["faceoff_wins"] != opp["faceoff_losses"]:
            warnings.append(
                f"{side} faceoff wins {s['faceoff_wins']} != opp "
                f"losses {opp['faceoff_losses']}")
        # Shots vs goalie ledger: SOG = opp SA + EN goals (EN shot
        # counts as SOG, no SA).  Bulk also charges some EN goals to
        # GA, hence warning-level with the numbers attached.
        expect_sa = s["shots_on_goal"] - s["empty_net_goals"]
        if opp["shots_against"] != expect_sa:
            warnings.append(
                f"{side} SOG {s['shots_on_goal']} - EN "
                f"{s['empty_net_goals']} != opp SA "
                f"{opp['shots_against']}")
        if opp["saves"] + opp["goals_against"] != opp["shots_against"]:
            warnings.append(
                f"{side} opp saves {opp['saves']} + GA "
                f"{opp['goals_against']} != SA {opp['shots_against']}")

    # TOI envelope: skater TOI per team is the integral of skaters on
    # ice, so it must sit inside [MIN,MAX] x elapsed (goalies excluded).
    elapsed = elapsed_seconds(sim, is_playoff)
    if final and elapsed > 0:
        for side in ("home", "away"):
            lo, hi = MIN_SKATERS * elapsed, MAX_SKATERS * elapsed
            # Small tolerance: engines credit the opening unit for the
            # first tick / stoppage handling differs by seconds.
            if not (lo * 0.97 <= skater_toi[side] <= hi * 1.03):
                violations.append(
                    f"{side} skater TOI {skater_toi[side]:.0f}s outside "
                    f"[{lo:.0f},{hi:.0f}] for {elapsed:.0f}s elapsed")
    # Bulk's final tick can overshoot the horn by a few seconds
    # (clock -2 observed); spatial lands on ~0.  One tick of slack.
    if period < 1 or not (-30 <= clock <=
                          period_length(period, is_playoff) + 1):
        violations.append(f"clock {clock} period {period} out of range")

    ev = events
    if ev is None:
        ev = getattr(sim, "event_log", None) or []
        # Spatial keeps its stream in event_log; bulk only streams to
        # pbp_listeners (event_log there is a different ledger), so
        # bulk callers pass the captured stream explicitly.
        if engine == "bulk":
            ev = []
    ev_violations = validate_events(ev, is_playoff)

    return {
        "engine": engine, "contract_version": CONTRACT_VERSION,
        "ok": not violations and not ev_violations,
        "violations": violations, "event_violations": ev_violations,
        "warnings": warnings,
        "score": (home_score, away_score), "period": period,
        "clock": clock, "elapsed": elapsed, "shootout": shootout,
        "players": len(lines), "sums": sums, "skater_toi": skater_toi,
        "events": len(ev),
    }
