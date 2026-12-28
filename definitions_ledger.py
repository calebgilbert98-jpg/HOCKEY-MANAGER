"""definitions_ledger.py -- ONE definitions truth for every result generator.

Fresh-audit fix lane A (2026-12-27).  The audit (FRESH_AUDIT_20261227.md,
qa_fresh_laneB/REPORT.md) found 4+ live NHL result generators feeding one
ledger with *different definitions of the same metric names*: zone time,
entries, assists/goal, PP%, offside and faceoffs were incommensurable
quantities sharing labels, so calibration bands and conformance claims
built on cross-engine comparisons of those names are INVALID until rerun
against this ledger (see qa_fresh_fix_laneA/REPORT.md for the explicit
invalidation list).  This module is the single place a metric name gets
its meaning:

* ``METRICS`` -- canonical definition per metric: numerator, denominator,
  unit, the exact event/count semantics, and which generators can emit it
  (``emit`` / ``incommensurable: <why>`` / ``unavailable: <why>``), with
  provenance (emergent vs allocated-by-table) where a generator emits it.
* Pure functions only.  No engine imports, no RNG, no calibration constants
  (this lane does NO tuning).  Engines/adapters supply raw counts or
  segments; every reported number is computed here.
* LOUD SCHEMA (Chris's Muse update): unknown fields, missing required
  fields, negative/non-finite counts, unknown zones/possession states/
  entry kinds, and impossible ratios (numerator > 0, denominator == 0;
  assists > 2*goals; controlled+dump != entries when both supplied)
  raise ``SchemaError``.  Nothing defaults to 0, nothing is silently
  dropped.  A metric a generator cannot emit canonically is reported as
  INCOMMENSURABLE or UNAVAILABLE by ``compute_metrics`` -- never as a
  plausible-looking number under the canonical name.  The one defined
  non-number is a 0/0 ratio (e.g. PP% with zero opportunities), which
  returns ``None`` = undefined, explicitly.

Canonical choices (frozen here; changing one is a definitions change and
re-invalidates downstream comparisons):
* Goals are player-credited goals.  A shootout decider's +1 team goal is
  NOT a goal for GPG or A/G (no scorer, no assists).
* Zone dwell is territorial puck location, live play only: stoppage
  seconds are decomposed separately and excluded from zone shares.
  Zones are reference-team-relative (OZ = reference team attacking).
* An entry is the puck crossing the attacking blue line into the OZ:
  controlled = crossing under the entering team's control (carry or
  pass reception); dump = sent in uncontrolled (dump/chip).  Success of
  the subsequent retrieval does not gate the count; re-crossings after
  the puck leaves the zone count again.  A controlled attempt stopped
  at the line (bulk blue-line turnover / intercepted pass that never
  enters the OZ state, spatial controlled offside whistle) is not a
  crossing and does not count; clears/icings/shots crossing the line
  are not entries in either engine.  Bulk counts every crossing its
  state machine makes (carry/pass success + every dump/chip, retrieval
  ungated) -- pass2 lane1; its legacy zone_entries/controlled_entries/
  dump_ins counters remain raw_noncanonical.
* A PP opportunity is one contiguous advantage sequence: it starts
  when penalty manpower (goalie pulls excluded) first makes a team
  numerically advantaged and ends when that advantage ends.  A second
  overlapping penalty (5v4 -> 5v3), a goal that stages 5v3 -> 5v4, a
  double-minor stage-down and further goals on a major do NOT start a
  new opportunity; coincidental/misconduct/fighting penalties create
  none.  Spatial and bulk both count sequences through the shared
  AdvantageSequenceTracker below (pass2 lane1); the old per-penalty
  counters survive only as raw_noncanonical audit counters.  This is
  deliberately not the NHL office's per-penalty opportunity count.
* Shots on goal include goals (incl. empty-net goals); shot attempts =
  SOG + missed + blocked.
"""
from __future__ import annotations

import math
from typing import NamedTuple

LEDGER_VERSION = 2  # v2: bulk canonical entries/dwell + PP advantage
# sequences (pass2 lane1); lightweight state metrics loud-unavailable


class SchemaError(ValueError):
    """Loud schema failure: unknown/missing/impossible metric input."""


GENERATORS = ("spatial", "bulk", "lightweight")
# Generators that exist but are outside this ledger's conformance scope
# (named so their absence is explicit, not an oversight):
OUT_OF_SCOPE_GENERATORS = (
    "bulk_playoff (simulation.GameSim is_playoff=True; same counters as "
    "bulk, not separately conformance-run)",
    "ahl_poisson (ahl_league.simulate_ahl_game)",
    "pipeline_poisson (pipeline_leagues._simulate_game)",
    "fallback_scoreline (game_manager._slate_deterministic_result / 2-1)",
    "dead: quick_sim.AdvancedGameSim, coordinate_simulation, "
    "performance_optimizations.FastGameSimulation",
)

EMIT = "emit"


class MetricDef(NamedTuple):
    name: str
    numerator: str
    denominator: str
    unit: str
    definition: str
    # generator -> EMIT or "incommensurable: ..." / "unavailable: ..."
    generators: dict
    # generator -> "emergent" | "allocated" (only where it emits)
    provenance: dict


def _g(spatial, bulk, lightweight):
    return {"spatial": spatial, "bulk": bulk, "lightweight": lightweight}


METRICS = {m.name: m for m in (
    MetricDef(
        "goals_per_team_game",
        "player-credited goals, both teams (shootout decider excluded)",
        "team-games (2 per game)", "goals/team-game",
        "Player-credited goals per team-game. The shootout +1 team goal "
        "has no scorer and is excluded from numerator and from A/G.",
        _g(EMIT, EMIT, EMIT),
        _g("emergent", "emergent", "allocated")),
    MetricDef(
        "assists_per_goal",
        "assists credited to players, both teams (max 2 per goal)",
        "player-credited goals, both teams", "assists/goal",
        "Credited assists divided by player-credited goals. Same count "
        "definition everywhere; provenance differs (spatial touch-ledger "
        "emergent vs bulk/lightweight allocation tables) and must be "
        "stated whenever the number is compared.",
        _g(EMIT, EMIT, EMIT),
        _g("emergent", "allocated", "allocated")),
    MetricDef(
        "shots_on_goal_per_team_game",
        "shots on goal credited, both teams (goals incl. EN count)",
        "team-games", "SOG/team-game",
        "Shots that score or are saved. Empty-net goals count as SOG.",
        _g(EMIT, EMIT, EMIT),
        _g("emergent", "emergent", "allocated")),
    MetricDef(
        "shot_attempts_per_team_game",
        "SOG + missed shots + blocked shots, both teams",
        "team-games", "attempts/team-game",
        "All shot attempts (Corsi-for summed over both teams).",
        _g(EMIT, EMIT,
           "unavailable: lightweight draws SOG only; no missed/blocked "
           "ledger exists to form attempts"),
        _g("emergent", "emergent", "allocated")),
    MetricDef(
        "faceoffs_per_game",
        "faceoff draws taken, both teams (wins+losses of either side)",
        "games", "draws/game",
        "Completed draws. One draw credits one win and one loss.",
        _g(EMIT, EMIT, EMIT),
        _g("emergent", "emergent", "allocated")),
    MetricDef(
        "offsides_per_game",
        "offside whistles, both teams", "games", "offsides/game",
        "Offside stoppages whistled. Delayed-offside tag-ups that clear "
        "do not count.",
        _g(EMIT, EMIT,
           "unavailable: lightweight has no offside state or counter"),
        _g("emergent", "emergent", "allocated")),
    MetricDef(
        "pp_pct",
        "power-play goals, both teams",
        "power-play opportunities (advantage sequences started by a "
        "manpower penalty; coincidental/misconduct/fighting excluded)",
        "fraction",
        "PP goals / PP opportunities, where an opportunity is one "
        "contiguous penalty-manpower advantage sequence (shared "
        "AdvantageSequenceTracker; 5v3 overlap and 5v3->5v4 stage-down "
        "do not recount). PP goals may exceed opportunities on a "
        "major (multiple goals, one sequence) -- PP% can exceed 1 in "
        "a single game by construction; aggregate PP% is the metric.",
        _g(EMIT, EMIT,
           "incommensurable: lightweight opportunities are drawn from a "
           "weights table independent of penalties and PP goals are "
           "capped by goals already drawn; numerator/denominator are "
           "not counts of canonical events"),
        _g("emergent", "emergent", "allocated")),
    MetricDef(
        "entries_per_team_game",
        "OZ entries (controlled + dump), both teams",
        "team-games", "entries/team-game",
        "Puck crossings of the attacking blue line into the OZ, "
        "controlled (carry/pass reception) plus dump (sent in "
        "uncontrolled). Retrieval success does not gate the count.",
        _g(EMIT, EMIT,
           "unavailable: lightweight has no zone/entry state"),
        _g("emergent", "emergent", "allocated")),
    MetricDef(
        "controlled_entry_share",
        "controlled entries, both teams",
        "all entries (controlled + dump), both teams", "fraction",
        "Share of canonical entries made under control.",
        _g(EMIT, EMIT,
           "unavailable: lightweight has no zone/entry state"),
        _g("emergent", "emergent", "allocated")),
    MetricDef(
        "oz_dwell_share",
        "live-play seconds puck in reference team's OZ",
        "live-play seconds (stoppage excluded)", "fraction",
        "Territorial dwell share, reference-team-relative, stoppage "
        "seconds excluded from numerator and denominator. Spatial "
        "samples puck position every DT (0.1s, pre-step state); bulk "
        "samples its possession-relative zone state once per coarse "
        "tick (6-16s, pre-event state; bulk whistles consume no clock "
        "so bulk stoppage seconds are 0). Same definition, different "
        "sampling resolution -- stated, not hidden.",
        _g(EMIT, EMIT,
           "unavailable: lightweight has no clock/zone state"),
        _g("emergent", "emergent", "allocated")),
    MetricDef(
        "nz_dwell_share",
        "live-play seconds puck in the neutral zone",
        "live-play seconds (stoppage excluded)", "fraction",
        "Territorial NZ dwell share, stoppage excluded. Spatial's raw "
        "zone_time includes stoppage seconds and bulk's raw "
        "zone_time_offensive/defensive are handler-credited mirror "
        "counters; neither raw counter is this metric. Both engines "
        "now emit canonical dwell segments natively (pass2 lane1).",
        _g(EMIT, EMIT,
           "unavailable: lightweight has no clock/zone state"),
        _g("emergent", "emergent", "allocated")),
    MetricDef(
        "dz_dwell_share",
        "live-play seconds puck in reference team's DZ",
        "live-play seconds (stoppage excluded)", "fraction",
        "Territorial dwell share, reference-team-relative, stoppage "
        "seconds excluded.",
        _g(EMIT, EMIT,
           "unavailable: lightweight has no clock/zone state"),
        _g("emergent", "emergent", "allocated")),
)}

# Raw count fields an adapter may supply.  Anything else is unknown and
# fails loud.  Dwell shares come from segments, not counts.
COUNT_FIELDS = frozenset((
    "games", "goals_player_credited", "assists", "shots_on_goal",
    "shot_attempts", "faceoff_draws", "offsides",
    "pp_goals", "pp_opportunities",
    "entries_controlled", "entries_dump",
))

# Fields each generator MUST supply (its emit set).  Missing = loud.
REQUIRED_FIELDS = {
    "spatial": COUNT_FIELDS,
    "bulk": COUNT_FIELDS,
    "lightweight": frozenset((
        "games", "goals_player_credited", "assists", "shots_on_goal",
        "faceoff_draws")),
}
# Fields a generator must NOT supply under canonical names because its
# counter does not implement the canonical definition.  Supplying one is
# exactly the definition-drift failure this ledger exists to stop.
FORBIDDEN_FIELDS = {
    "spatial": frozenset(),
    "bulk": frozenset(),
    "lightweight": COUNT_FIELDS - REQUIRED_FIELDS["lightweight"],
}

_ZONES = ("DZ", "NZ", "OZ")
_POSSESSION = ("for", "against", "loose", "stoppage")


def _check_generator(generator):
    if generator not in GENERATORS:
        raise SchemaError(
            f"unknown generator {generator!r}; known: {GENERATORS} "
            f"(out of scope: {OUT_OF_SCOPE_GENERATORS})")


def validate_count_block(generator, counts):
    """Loud-validate one generator's aggregated raw counts.

    Unknown field, forbidden (incommensurable/unavailable) field,
    missing required field, or a negative/non-finite/non-numeric value
    all raise SchemaError.  Returns the block unchanged."""
    _check_generator(generator)
    if not isinstance(counts, dict):
        raise SchemaError(f"{generator}: counts must be a dict, "
                          f"got {type(counts).__name__}")
    unknown = set(counts) - COUNT_FIELDS
    if unknown:
        raise SchemaError(f"{generator}: unknown count fields "
                          f"{sorted(unknown)}; canonical: "
                          f"{sorted(COUNT_FIELDS)}")
    forbidden = set(counts) & FORBIDDEN_FIELDS[generator]
    if forbidden:
        raise SchemaError(
            f"{generator}: fields {sorted(forbidden)} supplied under "
            f"canonical names but this generator does not implement "
            f"the canonical definition for them (see METRICS); report "
            f"them as raw_noncanonical instead")
    missing = REQUIRED_FIELDS[generator] - set(counts)
    if missing:
        raise SchemaError(f"{generator}: missing required count fields "
                          f"{sorted(missing)} (no silent defaults)")
    for k, v in counts.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise SchemaError(f"{generator}.{k}: not a number: {v!r}")
        if not math.isfinite(v) or v < 0:
            raise SchemaError(f"{generator}.{k}: negative/non-finite: {v!r}")
    if counts["games"] <= 0:
        raise SchemaError(f"{generator}.games must be > 0")
    if counts["assists"] > 2 * counts["goals_player_credited"]:
        raise SchemaError(
            f"{generator}: assists {counts['assists']} > 2*goals "
            f"{counts['goals_player_credited']} (impossible ledger)")
    if "pp_goals" in counts and \
            counts["pp_goals"] > counts["goals_player_credited"]:
        raise SchemaError(f"{generator}: pp_goals exceeds total goals")
    if "shot_attempts" in counts and \
            counts["shot_attempts"] < counts["shots_on_goal"]:
        raise SchemaError(f"{generator}: attempts < SOG (impossible)")
    return counts


def _ratio(generator, metric, numerator, denominator):
    if denominator == 0:
        if numerator == 0:
            return None  # undefined, explicitly -- not 0.0
        raise SchemaError(
            f"{generator}.{metric}: numerator {numerator} with zero "
            f"denominator (impossible ledger)")
    return numerator / denominator


def compute_metrics(generator, counts, segments=None):
    """All canonical metrics for one generator from raw counts (+segments).

    Returns {metric: {"value": float|None, "status": "ok"|"undefined"|
    "incommensurable"|"unavailable", "reason": str|None,
    "provenance": str|None}}.  Incommensurable/unavailable metrics carry
    value=None and the ledger reason -- never an invented number.
    Dwell shares require segments (see dwell_decomposition); a generator
    that can emit dwell but is given no segments fails loud."""
    _check_generator(generator)
    validate_count_block(generator, counts)
    g = counts["games"]
    team_games = 2 * g
    raw = {
        "goals_per_team_game": (counts["goals_player_credited"],
                                team_games),
        "assists_per_goal": (counts["assists"],
                             counts["goals_player_credited"]),
        "shots_on_goal_per_team_game": (counts["shots_on_goal"],
                                        team_games),
        "shot_attempts_per_team_game": (
            counts.get("shot_attempts"), team_games),
        "faceoffs_per_game": (counts["faceoff_draws"], g),
        "offsides_per_game": (counts.get("offsides"), g),
        "pp_pct": (counts.get("pp_goals"), counts.get("pp_opportunities")),
        "entries_per_team_game": (
            None if "entries_controlled" not in counts else
            counts["entries_controlled"] + counts["entries_dump"],
            team_games),
        "controlled_entry_share": (
            counts.get("entries_controlled"),
            None if "entries_controlled" not in counts else
            counts["entries_controlled"] + counts["entries_dump"]),
    }
    dwell = None
    if segments is not None:
        dwell = dwell_decomposition(segments)
    out = {}
    for name, mdef in METRICS.items():
        cap = mdef.generators[generator]
        if cap != EMIT:
            status, _, reason = cap.partition(": ")
            out[name] = {"value": None, "status": status,
                         "reason": reason, "provenance": None}
            continue
        if name.endswith("_dwell_share"):
            if dwell is None:
                raise SchemaError(
                    f"{generator}.{name}: generator can emit dwell but "
                    f"no segments supplied (no silent default)")
            zone = name[:2].upper()
            value = dwell["zone_share_live"][zone]
        else:
            num, den = raw[name]
            if num is None or den is None:
                raise SchemaError(
                    f"{generator}.{name}: marked emit but raw counts "
                    f"missing (ledger/adapter mismatch)")
            value = _ratio(generator, name, num, den)
        out[name] = {
            "value": value,
            "status": "ok" if value is not None else "undefined",
            "reason": None if value is not None else "0/0 ratio",
            "provenance": mdef.provenance[generator],
        }
    return out


# ---------------------------------------------------------------- segments
_SEGMENT_KEYS = frozenset(("duration_s", "zone", "possession"))


def validate_segment(seg, index=None):
    """One dwell segment: {duration_s>0, zone DZ|NZ|OZ (reference-team
    relative), possession for|against|loose|stoppage}.  Exact keys --
    unknown/missing fail loud."""
    where = f"segment[{index}]" if index is not None else "segment"
    if not isinstance(seg, dict):
        raise SchemaError(f"{where}: not a dict: {seg!r}")
    if set(seg) != _SEGMENT_KEYS:
        raise SchemaError(f"{where}: keys {sorted(seg)} != "
                          f"{sorted(_SEGMENT_KEYS)}")
    d = seg["duration_s"]
    if isinstance(d, bool) or not isinstance(d, (int, float)) \
            or not math.isfinite(d) or d <= 0:
        raise SchemaError(f"{where}: duration_s must be finite > 0: {d!r}")
    if seg["zone"] not in _ZONES:
        raise SchemaError(f"{where}: zone {seg['zone']!r} not in {_ZONES}")
    if seg["possession"] not in _POSSESSION:
        raise SchemaError(f"{where}: possession {seg['possession']!r} "
                          f"not in {_POSSESSION}")
    return seg


def dwell_decomposition(segments):
    """Dwell by phase: zone (DZ/NZ/OZ) x possession state, pure function
    over a segment list.

    Returns {"seconds": {zone: {possession: s}}, "live_seconds",
    "stoppage_seconds", "total_seconds", "zone_share_live": {zone: frac},
    "possession_share_live": {state: frac}}.  Zone shares exclude
    stoppage seconds from numerator and denominator (canonical dwell).
    Empty segment list fails loud."""
    if not segments:
        raise SchemaError("dwell_decomposition: no segments")
    seconds = {z: {p: 0.0 for p in _POSSESSION} for z in _ZONES}
    for i, seg in enumerate(segments):
        validate_segment(seg, i)
        seconds[seg["zone"]][seg["possession"]] += float(seg["duration_s"])
    stoppage = sum(seconds[z]["stoppage"] for z in _ZONES)
    live_by_zone = {z: sum(seconds[z][p] for p in _POSSESSION
                           if p != "stoppage") for z in _ZONES}
    live = sum(live_by_zone.values())
    if live <= 0:
        raise SchemaError("dwell_decomposition: zero live-play seconds")
    poss_live = {p: sum(seconds[z][p] for z in _ZONES)
                 for p in ("for", "against", "loose")}
    return {
        "seconds": seconds,
        "live_seconds": live,
        "stoppage_seconds": stoppage,
        "total_seconds": live + stoppage,
        "zone_share_live": {z: live_by_zone[z] / live for z in _ZONES},
        "possession_share_live": {p: poss_live[p] / live
                                  for p in poss_live},
    }


# ------------------------------------------------------------------- events
_ENTRY_KINDS = {"controlled": "entries_controlled",
                "carry": "entries_controlled",
                "pass": "entries_controlled",
                "dump": "entries_dump", "chip": "entries_dump"}


def entries_from_events(events):
    """Canonical entry counts from an event stream.

    Counts zone_entry events by kind (controlled/carry/pass -> controlled;
    dump/chip -> dump).  ``dump_in`` is a companion sub-event of a dump
    zone_entry in the spatial stream (verified lane A conformance:
    counting both double-counts dumps ~2x) and is ignored; the
    zone_entry is the canonical entry event.  A zone_entry with a
    missing/unknown kind fails loud -- guessing its class is exactly the
    drift this ledger removes.  Other event types are ignored."""
    out = {"entries_controlled": 0, "entries_dump": 0}
    for i, ev in enumerate(events or []):
        if not isinstance(ev, dict):
            raise SchemaError(f"event[{i}]: not a dict")
        if ev.get("type") == "zone_entry":
            kind = ev.get("kind")
            if kind not in _ENTRY_KINDS:
                raise SchemaError(
                    f"event[{i}]: zone_entry kind {kind!r} not in "
                    f"{sorted(_ENTRY_KINDS)}")
            out[_ENTRY_KINDS[kind]] += 1
    return out


def assists_from_goal_events(events):
    """(goals, assists) from goal events.  A goal event without an
    'assists' list fails loud (missing is not zero).  Shootout-attempt
    events are not goals and are ignored."""
    goals = assists = 0
    for i, ev in enumerate(events or []):
        if not isinstance(ev, dict):
            raise SchemaError(f"event[{i}]: not a dict")
        if ev.get("type") != "goal":
            continue
        if "assists" not in ev or not isinstance(ev["assists"], (list, tuple)):
            raise SchemaError(f"event[{i}]: goal without assists list")
        if len(ev["assists"]) > 2:
            raise SchemaError(f"event[{i}]: {len(ev['assists'])} assists "
                              f"on one goal (max 2)")
        goals += 1
        assists += len(ev["assists"])
    return goals, assists


# ------------------------------------------------- shared engine adapters
# Pass2 lane1 (structural convergence, tuning LAST): the three stateful
# definitions -- entry classification, PP advantage sequences, dwell
# segments -- live here ONCE.  Spatial and bulk call these adapters at
# their own state transitions; neither re-derives the semantics.  This
# is the safe one-generator step that does not touch calibration: one
# definition implementation, two fidelities.  Lightweight has no hockey
# state to adapt (see ONE_GENERATOR_CONVERGENCE) and gets loud
# unavailable/incommensurable status instead of allocated numbers
# wearing canonical names.

_ENTRY_CLASS = {
    # spatial flight/carrier kinds
    "controlled": "controlled", "carry": "controlled",
    "pass": "controlled", "dump": "dump", "chip": "dump",
    # bulk ZoneEntryType values / names
    "controlled_carry": "controlled", "pass_in": "controlled",
    "dump_in": "dump", "chip_in": "dump",
    "CONTROLLED_CARRY": "controlled", "PASS_IN": "controlled",
    "CONTROLLED_PASS": "controlled", "controlled_pass": "controlled",
    "DUMP_IN": "dump", "CHIP_IN": "dump",
}


def classify_entry(kind):
    """Canonical entry class ('controlled'|'dump') for an engine entry
    kind.  Unknown kinds fail loud -- guessing a class is definition
    drift.  Clears/icings/shots are not entries and are rejected here
    so an engine cannot count them by accident."""
    cls = _ENTRY_CLASS.get(kind)
    if cls is None:
        raise SchemaError(
            f"entry kind {kind!r} is not a canonical entry kind; "
            f"known: {sorted(_ENTRY_CLASS)}")
    return cls


def penalty_skaters(period, is_playoff, own_penalties, opp_penalties):
    """Skaters on ice for one side from penalty manpower only.

    Mirrors engine_contract.target_skaters(goalie_pulled=False)
    exactly (reg-OT 3v3 -> 4v3 on any penalty, floor 3); cross-checked
    against the contract in qa_fresh_fix2_laneA tests.  Goalie pulls
    are excluded by design: a 6v5 empty-net advantage is not a power
    play and must never start a PP opportunity sequence."""
    for v in (own_penalties, opp_penalties):
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            raise SchemaError(f"penalty count must be int >= 0: {v!r}")
    if period == 4 and not is_playoff:
        base = 4 if (own_penalties or opp_penalties) else 3
    else:
        base = 5
    return max(3, base - own_penalties)


class AdvantageSequenceTracker:
    """Counts canonical PP opportunities = advantage sequences.

    Engines call observe(home_skaters, away_skaters) after every
    manpower-changing event (penalty booked, penalty expired, PP-goal
    termination/stage-down) with penalty-only skater counts from
    penalty_skaters().  A sequence starts on the transition into a
    strict advantage for a side; overlapping penalties, stage-downs
    that preserve the advantage, period boundaries and OT base changes
    that preserve it do not recount.  Observing the same state twice
    is a no-op, so engines may observe defensively at every whistle.
    """

    def __init__(self):
        self.opportunities = {"home": 0, "away": 0}
        self._advantaged = None  # None | "home" | "away"

    @property
    def advantaged(self):
        return self._advantaged

    def observe(self, home_skaters, away_skaters):
        for v in (home_skaters, away_skaters):
            if isinstance(v, bool) or not isinstance(v, int) \
                    or not 3 <= v <= 6:
                raise SchemaError(
                    f"skater count must be int in [3, 6]: {v!r}")
        now = ("home" if home_skaters > away_skaters else
               "away" if away_skaters > home_skaters else None)
        if now is not None and now != self._advantaged:
            self.opportunities[now] += 1
        self._advantaged = now
        return now

    def observe_penalties(self, period, is_playoff,
                          home_penalties, away_penalties):
        """Observe from manpower-penalty counts (the engine-native
        state in both spatial and bulk)."""
        return self.observe(
            penalty_skaters(period, is_playoff,
                            home_penalties, away_penalties),
            penalty_skaters(period, is_playoff,
                            away_penalties, home_penalties))


def pp_opportunities_from_strength_states(states):
    """Pure form of the tracker for tests/audits: states is an iterable
    of (home_skaters, away_skaters) snapshots in chronological order.
    Returns {"home": n, "away": n} advantage-sequence counts."""
    tracker = AdvantageSequenceTracker()
    for home_skaters, away_skaters in states:
        tracker.observe(home_skaters, away_skaters)
    return dict(tracker.opportunities)


class DwellSegmentAccumulator:
    """Merging accumulator for canonical dwell segments.

    Engines add(duration_s, zone, possession) at their sampling
    cadence (spatial DT pre-step state; bulk coarse-tick pre-event
    state).  Validation is the ledger's validate_segment -- an engine
    sampling an unknown zone/possession fails loud at the sample, not
    at report time.  segments() returns the merged list
    dwell_decomposition/compute_metrics consume."""

    def __init__(self):
        self._segments = []

    def add(self, duration_s, zone, possession):
        seg = {"duration_s": duration_s, "zone": zone,
               "possession": possession}
        validate_segment(seg, len(self._segments))
        if self._segments and self._segments[-1]["zone"] == zone \
                and self._segments[-1]["possession"] == possession:
            self._segments[-1]["duration_s"] += float(duration_s)
        else:
            seg["duration_s"] = float(duration_s)
            self._segments.append(seg)
        return self

    def segments(self):
        return [dict(s) for s in self._segments]

    def decomposition(self):
        return dwell_decomposition(self.segments())

    @property
    def total_seconds(self):
        return sum(s["duration_s"] for s in self._segments)


def generator_capability(generator, metric):
    """'emit' or the full 'incommensurable: ...'/'unavailable: ...'
    string for one generator/metric.  Unknown names fail loud."""
    _check_generator(generator)
    if metric not in METRICS:
        raise SchemaError(f"unknown metric {metric!r}; "
                          f"known: {sorted(METRICS)}")
    return METRICS[metric].generators[generator]


def unavailable_metrics(generator):
    """{metric: {"status": ..., "reason": ...}} for every canonical
    metric this generator cannot emit.  This is the loud adapter
    surface for lightweight: consumers render these statuses, never a
    number.  Empty for spatial/bulk as of ledger v2."""
    _check_generator(generator)
    out = {}
    for name, mdef in METRICS.items():
        cap = mdef.generators[generator]
        if cap != EMIT:
            status, _, reason = cap.partition(": ")
            out[name] = {"status": status, "reason": reason}
    return out


def make_canonical_block(generator, counts, segments=None,
                         raw_noncanonical=None):
    """Validated canonical block: the one shape every generator
    adapter returns.  Counts are loud-validated; a generator that can
    emit dwell must supply segments (compute_metrics enforces this
    too); raw_noncanonical carries legacy/drawn counters under their
    own names for audit, never under canonical names."""
    _check_generator(generator)
    validate_count_block(generator, counts)
    if generator in ("spatial", "bulk") and not segments:
        raise SchemaError(
            f"{generator}: canonical block requires dwell segments "
            f"(no silent default)")
    if segments is not None:
        dwell_decomposition(segments)  # loud-validate every segment
    return {
        "generator": generator,
        "ledger_version": LEDGER_VERSION,
        "counts": dict(counts),
        "segments": ([dict(s) for s in segments]
                     if segments is not None else None),
        "raw_noncanonical": dict(raw_noncanonical or {}),
        "unavailable": unavailable_metrics(generator),
    }


# One-generator convergence path (pass2 lane1, documented + safe step
# implemented; routing/anchor changes are later passes, tuning LAST).
# The parity failure (same fixture spatial 3.46 / bulk 2.62 /
# lightweight 1.94 GPG, n=48) is structural: three generators, three
# scoring anchors, three definitions.  Converging definitions first
# (this pass) is what makes the remaining GPG gap a measurable
# calibration gap instead of an incommensurable-names artefact.
ONE_GENERATOR_CONVERGENCE = {
    "canonical_state_generators": (
        "One match truth, many views: spatial (watched, fine DT) is "
        "the canonical event model; bulk GameSim (coarse tick, incl. "
        "high-fidelity 1s event cadence) must be a coarsening of the "
        "same event model (episode-level), NOT a separate Poisson/"
        "table allocation.  Both emit every canonical metric as of "
        "ledger v2, which makes the coarsening testable: it must "
        "preserve DISTRIBUTIONS vs spatial on the same fixture "
        "(sd/quantiles/KS), not just means.  Known allocated "
        "residual inside bulk: assists/goal is still table-allocated "
        "(spatial emergent) -- counts are commensurable, provenance "
        "must be stated, and the allocation is a named gap, not "
        "truth.  Event ledger is the source of truth (goal/entry/"
        "power_play_start/penalty/stoppage events); team_stats and "
        "canonical blocks are projections that must reconcile with "
        "event counts.  Replay-hash equality proves determinism "
        "only, never hockey correctness."),
    "lightweight_status": (
        "game_manager._simulate_game_lightweight is a scoreline "
        "allocator, not a hockey-state generator: goals/SOG/assists/"
        "faceoffs/PP are drawn or table-allocated with no clock, zone, "
        "possession or penalty sequence.  Attempts/offside/entries/"
        "dwell are honestly UNAVAILABLE and PP% INCOMMENSURABLE there; "
        "no adapter can derive them without inventing state.  Its "
        "legacy team_stats keys (power_play_opportunities = drawn "
        "count) are kept for boxscore/season-aggregate compatibility "
        "and must be read as allocated, never canonical."),
    "lightweight_callers": (
        "GameManager._sim_game_guaranteed tier 0 for non-'full' "
        "detail leagues and tier 1 fallback when full-batch fails; "
        "preseason exhibitions; batch slate paths.  Routing any of "
        "these to bulk is a product/perf decision for a later pass "
        "(bulk per-game cost is measured in the conformance harness); "
        "until then lightweight results carry loud unavailable "
        "statuses via unavailable_metrics('lightweight')."),
    "scoring_anchor_ownership": (
        "One anchor: scoring_balance.SCORING_TARGET_GPG=2.60 at slider "
        "100%.  Bulk reads the Scoring Rate slider "
        "(resolve_engine_scoring_rate) and sits ON anchor on the "
        "conformance fixture (2.62, pass2 n=48); spatial reads no "
        "anchor/slider (geometry-emergent) and sits OFF anchor high "
        "(3.45); lightweight reads LIGHTWEIGHT_BASE_GOALS + slope and "
        "sits low/allocated (1.94).  Convergence therefore does NOT "
        "raise bulk scoring toward spatial: spatial conversion must "
        "come down to the anchor in the tuning pass (last), and "
        "lightweight must route to bulk or retire.  Pass3 laneA "
        "(qa_struct3_laneA/REPORT.md): bulk entry-choice units + "
        "carry-gate pivot + regroup re-entry chain (controlled share "
        "0.148->0.367, entries residual KS 1.0 vs spatial), spatial "
        "fixed-timestep accumulator + seeded RNG streams (DT "
        "invariance exact).  Coupled calibration stays multivariate: "
        "pre-registered primary + guardrails, Jacobian before levers "
        "move, paired CRN seeds within engine, held-out confirmation, "
        "distributions not means, no single-metric chasing."),
    "retirement_criterion": (
        "Lightweight retires as a result generator when every NHL "
        "caller routes to bulk/spatial at acceptable slate cost, or "
        "is explicitly re-scoped to preseason/fallback with allocated "
        "labels.  Dead engines (AdvancedGameSim/CoordinateSim/"
        "FastGameSimulation) stay out of scope per "
        "OUT_OF_SCOPE_GENERATORS."),
}


def hazard_probability(p_ref, dt, dt_ref=0.1):
    """Per-step probability -> fixed-timestep hazard probability.

    Research-fix principle 3: rates, not per-step probabilities.  An
    engine gate tuned as probability p_ref per reference step dt_ref
    is a hazard rate lambda = -ln(1-p_ref)/dt_ref; at step dt the
    firing probability is 1-(1-p_ref)**(dt/dt_ref).  At dt == dt_ref
    this returns p_ref exactly, so converting a gate changes nothing
    at the reference timestep (same RNG draws, same thresholds, same
    outcomes -- common-random-number proof in qa_fresh_fix2_laneA)
    and removes the DT-locking that made halving DT change attempt
    volume.  Decision-epoch probabilities (carrier reads, shot
    resolution, faceoffs) are NOT hazards and must not use this."""
    if isinstance(p_ref, bool) or not isinstance(p_ref, (int, float)) \
            or not math.isfinite(p_ref) or not 0.0 <= p_ref <= 1.0:
        raise SchemaError(f"p_ref must be in [0, 1]: {p_ref!r}")
    for v in (dt, dt_ref):
        if isinstance(v, bool) or not isinstance(v, (int, float)) \
                or not math.isfinite(v) or v <= 0:
            raise SchemaError(f"dt/dt_ref must be finite > 0: {v!r}")
    if dt == dt_ref or p_ref in (0.0, 1.0):
        return float(p_ref)
    return 1.0 - (1.0 - float(p_ref)) ** (float(dt) / float(dt_ref))


# ------------------------------------------------- season/analytics consumers
# Audit2 ranked #1: the ledger was built but season/analytics surfaces
# re-derived PP% / entry% themselves, mixing lightweight DRAWN
# opportunities (incommensurable) with bulk/spatial advantage sequences
# under one "PP%" label, and analytics counted any type containing
# "CARRY"/"CONTROLLED" (a third entry definition).  These are the ONE
# aggregation implementations those surfaces must consume.

#: Names that may only ever carry raw/noncanonical counters.  Putting a
#: drawn/allocated/per-penalty count under a canonical METRICS name (or
#: a bare ``pp_pct``/``controlled_entry_share`` season field fed by
#: drawn data) is the definition-drift failure; guards ban it.
RAW_ONLY_NAMES = frozenset((
    "pp_opportunities_drawn_raw",
    "power_play_opportunities_per_penalty_raw",
    "pp_pct_drawn_raw",
    "pk_pct_drawn_raw",
))


def _ts_int(ts, key):
    v = ts.get(key, 0) or 0
    if isinstance(v, bool) or not isinstance(v, (int, float)) \
            or not math.isfinite(v) or v < 0:
        raise SchemaError(f"team_stats[{key!r}] not a count: {v!r}")
    return int(v)


def _is_drawn_team_stats(ts):
    """Lightweight allocated team_stats: drawn PP opportunities."""
    return (ts.get("canonical_provenance") == "allocated"
            or "pp_opportunities_drawn_raw" in ts)


def season_special_teams_aggregate(team_stats_rows):
    """Season PP/PK from per-game team_stats, definitions separated.

    Canonical PP% = PP goals / advantage sequences (bulk/spatial rows
    only).  Lightweight rows contribute ONLY to the labelled drawn-raw
    aggregate -- never summed into the canonical numerator/denominator.
    Returns both, plus ``pp_pct``/``pk_pct`` display values that are
    canonical when any sequence data exists, else the drawn-raw value
    with ``provenance='drawn_raw'`` so the UI must label it as such
    (Quick/allocated), and ``mixed=True`` when both kinds were present
    (drawn games excluded from the canonical rate, stated not hidden).
    Percentages are 0-100, None when the denominator is 0 (undefined,
    never a plausible 0.0)."""
    seq = {"ppg": 0, "ppo": 0, "pkga": 0, "pko": 0, "games": 0}
    drawn = {"ppg": 0, "ppo": 0, "pkga": 0, "pko": 0, "games": 0}
    for ts in team_stats_rows or []:
        if not isinstance(ts, dict):
            raise SchemaError(f"team_stats row not a dict: {ts!r}")
        bucket = drawn if _is_drawn_team_stats(ts) else seq
        bucket["games"] += 1
        bucket["ppg"] += _ts_int(ts, "power_play_goals")
        bucket["ppo"] += _ts_int(
            ts, "pp_opportunities_drawn_raw"
            if bucket is drawn and "pp_opportunities_drawn_raw" in ts
            else "power_play_opportunities")
        bucket["pkga"] += _ts_int(ts, "penalty_kill_goals_against")
        bucket["pko"] += _ts_int(ts, "penalty_kill_opportunities")

    def _pct(num, den):
        return (100.0 * num / den) if den else None

    canonical_pp = _pct(seq["ppg"], seq["ppo"])
    drawn_pp = _pct(drawn["ppg"], drawn["ppo"])
    canonical_pk = _pct(seq["pko"] - seq["pkga"], seq["pko"])
    drawn_pk = _pct(drawn["pko"] - drawn["pkga"], drawn["pko"])
    if seq["games"]:
        pp_pct, pk_pct, provenance = canonical_pp, canonical_pk, "sequences"
    elif drawn["games"]:
        pp_pct, pk_pct, provenance = drawn_pp, drawn_pk, "drawn_raw"
    else:
        pp_pct = pk_pct = None
        provenance = "no_data"
    return {
        "pp_pct": pp_pct, "pk_pct": pk_pct, "provenance": provenance,
        "mixed": bool(seq["games"] and drawn["games"]),
        "canonical": dict(seq, pp_pct=canonical_pp, pk_pct=canonical_pk),
        "drawn_raw": dict(drawn, pp_pct_drawn_raw=drawn_pp,
                          pk_pct_drawn_raw=drawn_pk),
        "pp_label": ("PP% (advantage sequences)" if provenance == "sequences"
                     else "PP% (drawn, Quick/allocated -- not canonical)"
                     if provenance == "drawn_raw" else "PP% (no data)"),
    }


def entry_breakdown(entries):
    """Canonical controlled/dump split for analytics entry records.

    Each record's ``type``/``kind`` goes through classify_entry -- the
    same classification the engines emit with.  Unknown kinds are
    counted as ``unknown_raw`` and excluded from the canonical share
    (never substring-guessed into controlled, the old third
    definition); ``controlled_pct`` is None when no canonical entries
    exist.  Counts by raw type are kept for the map legend."""
    counts = {}
    controlled = dump = unknown = 0
    for e in entries or []:
        if not isinstance(e, dict):
            unknown += 1
            continue
        kind = e.get("type", e.get("kind", "?"))
        counts[str(kind)] = counts.get(str(kind), 0) + 1
        try:
            cls = classify_entry(kind)
        except SchemaError:
            unknown += 1
            continue
        if cls == "controlled":
            controlled += 1
        else:
            dump += 1
    total = controlled + dump
    return {
        "counts": counts, "total": total, "controlled": controlled,
        "dump": dump, "unknown_raw": unknown,
        "controlled_pct": (round(100.0 * controlled / total, 1)
                           if total else None),
        "definition": METRICS["controlled_entry_share"].definition,
    }
