# simulation.py
# A deep, event-based simulation engine inspired by Eastside Hockey Manager.
# Stage 1: Enhanced Event System & Shot Quality
# Stage 2: Advanced Possession & Zone Play
# Stage 3: Faceoffs & Special Situations
# Stage 4: Physical Play & Defensive Systems
# Stage 5: Goaltending Excellence

import composite_events as _ce
import importlib  # R18 deferred Tk-module imports
import random
from collections import deque
import math
from enum import Enum
from game_classes import Team, Player, PlayerPosition
import injury_data
try:
    DressingRoom = importlib.import_module("dressing_room").DressingRoom
except (ImportError, AttributeError):
    DressingRoom = None
from player_archetypes import (
    get_archetype, complementarity, matchup_multiplier, get_tendency,
    ARCHETYPE_FIT, ARCHETYPE_TO_ROLE_NAME, attribute_value as _arch_attr,
)
from player_traits import get_sim_bonus as _trait_bonus
import physicality as _physicality
# Lane7 perf: position_training is stdlib-only (math/re), so import
# once at module load instead of a from-import per sim event
# (_familiarity_factor/_lineup_player run ~100k-400k times per
# 10 sim days). Same functions, same try/except at call sites.
from position_training import (
    canonical_slot_player as _canonical_slot_player,
    oop_factor as _oop_factor,
    slot_position as _slot_position,
)

# Canonical definitions (definitions_ledger v2, pass2 lane1): bulk is
# a coarsening of the same event model as spatial, not a separate
# allocation -- entries/dwell/PP sequences use the shared ledger
# adapters.  Direct import, fail loud (no silent counter invention).
import definitions_ledger as _dl

def _hit_magnitude(hitter, target):
    """Shared hitting-model magnitude for PBP/visualizer (1.0 = average)."""
    try:
        import hitting_model as _hm
        return round(_hm.hit_magnitude(hitter, target), 3)
    except Exception:
        return 1.0


class ShotType(Enum):
    WRIST_SHOT = "wrist_shot"
    SLAP_SHOT = "slap_shot"
    SNAP_SHOT = "snap_shot"
    TIP_IN = "tip_in"
    DEFLECTION = "deflection"
    REBOUND = "rebound"
    BACKHAND = "backhand"
    WRAPAROUND = "wraparound"
    ONE_TIMER = "one_timer"
    BREAKAWAY = "breakaway"
    PENALTY_SHOT = "penalty_shot"

class ShotLocation(Enum):
    HIGH_SLOT = "high_slot"
    LOW_SLOT = "low_slot"
    LEFT_CIRCLE = "left_circle"
    RIGHT_CIRCLE = "right_circle"
    POINT = "point"
    LEFT_WING = "left_wing"
    RIGHT_WING = "right_wing"
    BEHIND_NET = "behind_net"
    CREASE = "crease"

class EventType(Enum):
    SHOT_ATTEMPT = "shot_attempt"
    SHOT_ON_GOAL = "shot_on_goal"
    BLOCKED_SHOT = "blocked_shot"
    MISSED_SHOT = "missed_shot"
    GOAL = "goal"
    SAVE = "save"
    FACEOFF = "faceoff"
    HIT = "hit"
    PENALTY = "penalty"
    TURNOVER = "turnover"

# Stage 2: Zone and Possession Classes
class Zone(Enum):
    DEFENSIVE_ZONE = "defensive_zone"
    NEUTRAL_ZONE = "neutral_zone"
    OFFENSIVE_ZONE = "offensive_zone"

class ZoneEntryType(Enum):
    CONTROLLED_CARRY = "controlled_carry"
    DUMP_IN = "dump_in"
    PASS_IN = "pass_in"
    CHIP_IN = "chip_in"

class PossessionType(Enum):
    CLEAN_POSSESSION = "clean_possession"
    LOOSE_PUCK = "loose_puck"
    BATTLE = "battle"
    TURNOVER = "turnover"

# Stage 3: Faceoff and Special Situations
class FaceoffZone(Enum):
    OFFENSIVE_ZONE = "offensive_zone"
    NEUTRAL_ZONE = "neutral_zone"
    DEFENSIVE_ZONE = "defensive_zone"

class FaceoffOutcome(Enum):
    CLEAN_WIN = "clean_win"
    DIRTY_WIN = "dirty_win"
    BATTLE = "battle"
    LOSS = "loss"

class SpecialSituation(Enum):
    EVEN_STRENGTH = "even_strength"
    POWER_PLAY = "power_play"
    PENALTY_KILL = "penalty_kill"
    FOUR_ON_FOUR = "four_on_four"
    THREE_ON_THREE = "three_on_three"
    SIX_ON_FIVE = "six_on_five"
    FIVE_ON_SIX = "five_on_six"
    FOUR_ON_THREE = "four_on_three"
    THREE_ON_FOUR = "three_on_four"

class PowerPlayFormation(Enum):
    UMBRELLA = "umbrella"
    OVERLOAD = "overload"
    SPREAD = "spread"
    CRASH_NET = "crash_net"

class PenaltyKillFormation(Enum):
    BOX = "box"
    DIAMOND = "diamond"
    TRIANGLE = "triangle"
    AGGRESSIVE = "aggressive"

# Stage 4: Physical Play & Defensive Systems
class HitType(Enum):
    BODY_CHECK = "body_check"
    POKE_CHECK = "poke_check"
    STICK_CHECK = "stick_check"
    BOARD_CHECK = "board_check"
    CLEAN_HIT = "clean_hit"
    CHARGING = "charging"
    BOARDING = "boarding"

class HitResult(Enum):
    SUCCESSFUL = "successful"
    MISSED = "missed"
    TURNOVER_CAUSED = "turnover_caused"
    PENALTY_DRAWN = "penalty_drawn"
    INJURY_CAUSED = "injury_caused"

class DefensiveAction(Enum):
    STICK_LIFT = "stick_lift"
    BODY_POSITION = "body_position"
    ACTIVE_STICK = "active_stick"
    SHOT_BLOCK = "shot_block"
    PASS_INTERCEPTION = "pass_interception"
    FORECHECKING = "forechecking"
    BACKCHECKING = "backchecking"

class TurnoverType(Enum):
    TAKEAWAY = "takeaway"
    GIVEAWAY = "giveaway"
    FORCED_ERROR = "forced_error"
    UNFORCED_ERROR = "unforced_error"
    STRIP = "strip"
    INTERCEPTION = "interception"

class DefensiveSystem(Enum):
    ZONE_COVERAGE = "zone_coverage"
    MAN_TO_MAN = "man_to_man"
    HYBRID = "hybrid"
    AGGRESSIVE_FORECHECK = "aggressive_forecheck"
    DEFENSIVE_SHELL = "defensive_shell"
    NEUTRAL_ZONE_TRAP = "neutral_zone_trap"

# Stage 5: Goaltending Excellence
class SaveType(Enum):
    GLOVE_SAVE = "glove_save"
    BLOCKER_SAVE = "blocker_save"
    PAD_SAVE = "pad_save"
    STICK_SAVE = "stick_save"
    CHEST_SAVE = "chest_save"
    MASK_SAVE = "mask_save"
    DESPERATION_SAVE = "desperation_save"
    DIVING_SAVE = "diving_save"

class GoalType(Enum):
    FIVE_HOLE = "five_hole"
    TOP_SHELF = "top_shelf"
    LOW_GLOVE = "low_glove"
    LOW_BLOCKER = "low_blocker"
    HIGH_GLOVE = "high_glove"
    HIGH_BLOCKER = "high_blocker"
    SCREEN_SHOT = "screen_shot"
    DEFLECTION = "deflection"
    REBOUND = "rebound"

class GoaltenderPosition(Enum):
    IN_NET = "in_net"
    CHALLENGING = "challenging"
    DEEP_NET = "deep_net"
    AGGRESSIVE = "aggressive"
    BUTTERFLY = "butterfly"
    STAND_UP = "stand_up"
    HYBRID = "hybrid"

class ReboundControl(Enum):
    ABSORBED = "absorbed"
    CONTROLLED = "controlled"
    WEAK_REBOUND = "weak_rebound"
    DANGEROUS_REBOUND = "dangerous_rebound"
    DEFLECTED_AWAY = "deflected_away"
    KICKED_OUT = "kicked_out"

class GoaltenderStyle(Enum):
    BUTTERFLY = "butterfly"
    HYBRID = "hybrid"
    STAND_UP = "stand_up"
    REACTIONARY = "reactionary"
    POSITIONAL = "positional"

# ===== STAGE 6: ADVANCED PLAYER CHEMISTRY & LINE COMBINATIONS =====

# ===== STAGE 7: MICRO-EVENTS & GAME FLOW =====

# ===== STAGE 8: ADVANCED ANALYTICS INTEGRATION =====

class MicroEventType(Enum):
    # Puck control micro-events
    PUCK_PICKUP = "puck_pickup"
    PUCK_LOSE = "puck_lose"
    PUCK_BATTLE = "puck_battle"
    PUCK_FLIP = "puck_flip"
    PUCK_CLEAR = "puck_clear"
    
    # Movement micro-events
    PLAYER_ACCELERATION = "player_acceleration"
    PLAYER_DECELERATION = "player_deceleration"
    PLAYER_TURN = "player_turn"
    PLAYER_STOP = "player_stop"
    POSITION_CHANGE = "position_change"
    
    # Tactical micro-events
    LINE_CHANGE = "line_change"
    FORMATION_SHIFT = "formation_shift"
    PRESSURE_APPLICATION = "pressure_application"
    SUPPORT_MOVEMENT = "support_movement"
    DEFENSIVE_POSITIONING = "defensive_positioning"
    
    # Communication micro-events
    PLAYER_COMMUNICATION = "player_communication"
    COACH_INSTRUCTION = "coach_instruction"
    CAPTAIN_LEADERSHIP = "captain_leadership"
    
    # Physical micro-events
    CONTACT_INITIATED = "contact_initiated"
    CONTACT_AVOIDED = "contact_avoided"
    BALANCE_LOST = "balance_lost"
    BALANCE_RECOVERED = "balance_recovered"
    
    # Mental micro-events
    CONFIDENCE_BOOST = "confidence_boost"
    PRESSURE_FELT = "pressure_felt"
    FOCUS_GAINED = "focus_gained"
    MOMENTUM_SHIFT = "momentum_shift"

class GameMomentum(Enum):
    HEAVILY_FAVORING_HOME = "heavily_favoring_home"  # +3
    FAVORING_HOME = "favoring_home"                  # +2
    SLIGHTLY_FAVORING_HOME = "slightly_favoring_home" # +1
    NEUTRAL = "neutral"                              # 0
    SLIGHTLY_FAVORING_AWAY = "slightly_favoring_away" # -1
    FAVORING_AWAY = "favoring_away"                  # -2
    HEAVILY_FAVORING_AWAY = "heavily_favoring_away"  # -3

class GameFlow(Enum):
    VERY_SLOW = "very_slow"          # 0.7x event frequency
    SLOW = "slow"                    # 0.85x event frequency
    NORMAL = "normal"                # 1.0x event frequency
    FAST = "fast"                    # 1.15x event frequency
    VERY_FAST = "very_fast"          # 1.3x event frequency
    FRANTIC = "frantic"              # 1.5x event frequency

class PressureLevel(Enum):
    MINIMAL = "minimal"              # 0-20%
    LOW = "low"                      # 21-40%
    MODERATE = "moderate"            # 41-60%
    HIGH = "high"                    # 61-80%
    INTENSE = "intense"              # 81-100%


class LineRole(Enum):
    PRIMARY_SCORER = "primary_scorer"
    PLAYMAKER = "playmaker"
    GRINDER = "grinder"
    DEFENSIVE_FORWARD = "defensive_forward"
    POWER_FORWARD = "power_forward"
    SHUTDOWN_DEFENDER = "shutdown_defender"
    OFFENSIVE_DEFENDER = "offensive_defender"
    TWO_WAY_DEFENDER = "two_way_defender"
    ENFORCER = "enforcer"
    PENALTY_KILLER = "penalty_killer"
    POWER_PLAY_SPECIALIST = "power_play_specialist"



class TacticalSystem(Enum):
    # Offensive Systems
    CYCLE_GAME = "cycle_game"
    RUSH_OFFENSE = "rush_offense"
    POWER_PLAY_UMBRELLA = "power_play_umbrella"
    OVERLOAD = "overload"
    
    # Defensive Systems  
    NEUTRAL_ZONE_TRAP = "neutral_zone_trap"
    AGGRESSIVE_FORECHECK = "aggressive_forecheck"
    CONSERVATIVE_DEFENSE = "conservative_defense"
    PENALTY_KILL_BOX = "penalty_kill_box"
    
    # Special Situations
    FOUR_ON_FOUR_OPEN = "four_on_four_open"
    THREE_ON_THREE_CHAOS = "three_on_three_chaos"

# ===== STAGE 8: ADVANCED ANALYTICS ENUMS =====

class AnalyticsModel(Enum):
    EXPECTED_GOALS = "expected_goals"
    WIN_PROBABILITY = "win_probability"
    PLAYER_IMPACT = "player_impact"
    LINEUP_OPTIMIZATION = "lineup_optimization"
    GAME_SCRIPT = "game_script"
    MATCHUP_ANALYSIS = "matchup_analysis"
    MOMENTUM_TRACKING = "momentum_tracking"
    CLUTCH_FACTOR = "clutch_factor"


class TrendDirection(Enum):
    IMPROVING = "improving"
    DECLINING = "declining"
    STABLE = "stable"
    VOLATILE = "volatile"
    HOT_STREAK = "hot_streak"
    COLD_STREAK = "cold_streak"
    BREAKOUT_CANDIDATE = "breakout_candidate"
    REGRESSION_CANDIDATE = "regression_candidate"



# ---------------------------------------------------------------------------
# NHL penalty system: named infractions with realistic weights and lengths.
# (name, weight, base_minutes, upgrade) where upgrade can be:
#   None            -> always base_minutes
#   "double_minor"  -> chance to become a 4-minute double minor
#   "major"         -> chance to become a 5-minute major
# ---------------------------------------------------------------------------
INFRACTIONS = [
    ("Tripping", 16, 2, None),
    ("Hooking", 14, 2, None),
    ("Slashing", 11, 2, None),
    ("Interference", 10, 2, None),
    ("High-sticking", 9, 2, "double_minor"),
    ("Cross-checking", 7, 2, None),
    ("Roughing", 7, 2, None),
    ("Holding", 7, 2, None),
    ("Boarding", 4, 2, "major"),
    ("Charging", 3, 2, "major"),
    ("Elbowing", 3, 2, None),
    ("Delay of game", 3, 2, None),
    ("Too many men", 3, 2, None),
    ("Unsportsmanlike conduct", 2, 2, None),
    ("Kneeing", 2, 2, None),
    ("Fighting", 2, 5, None),
]

_INFRACTION_WEIGHTS = [w for _, w, _, _ in INFRACTIONS]


#: All defenseman positions (LD/RD plus generic DEFENSE).
DEFENSEMEN_POSITIONS = (PlayerPosition.LEFT_DEFENSE, PlayerPosition.RIGHT_DEFENSE,
                        PlayerPosition.DEFENSE)


def _draw_infraction(fight_mult: float = 1.0, scrum_mult: float = 1.0,
                     play_mult: float = 1.0, double_p: float = 0.30,
                     major_p: float = 0.35):
    """Draw a (name, minutes, detail) infraction with NHL-realistic lengths.

    fight_mult scales the Fighting weight (tension meter, coach orders);
    scrum_mult scales post-whistle minors (Roughing, Unsportsmanlike) -- the
    playoffs swallow the whistle on retaliation; play_mult scales every other
    infraction (early-series desperation bump, fading late). All default to
    1.0, which reproduces the original draw exactly."""
    names = [n for n, _, _, _ in INFRACTIONS]
    weights = [w * (fight_mult if n == "Fighting"
                    else scrum_mult if n in ("Roughing", "Unsportsmanlike conduct")
                    else play_mult)
               for n, w, _, _ in INFRACTIONS]
    name = random.choices(names, weights=weights, k=1)[0]
    base = next(b for n, _, b, _ in INFRACTIONS if n == name)
    upgrade = next(u for n, _, _, u in INFRACTIONS if n == name)
    minutes = base
    detail = ""
    if upgrade == "double_minor" and random.random() < double_p:
        minutes, detail = 4, "double minor"
    elif upgrade == "major" and random.random() < major_p:
        minutes, detail = 5, "major"
    return name, minutes, detail

#: This engine labels shot quality in words; the shared save, rebound and
#: goalie models take 0-1.
SHOT_QUALITY_VALUE = {"high": 0.85, "medium": 0.45, "low": 0.15}

# ---------------------------------------------------------------------------
# Scoring level (user setting): Low = current tuning, Medium = NHL baseline,
# High = arcade. Applied as a multiplier on per-shot goal probability.
#
# Recalibrated after the tactics rework (team-by-team shot volume), which
# re-anchored scoring to the 2.70-3.60 GPG design band: a 128-game GameSim
# sample measured 29.3 SOG/team and 3.36 GPG at multiplier 1.00
# (archive/docs_2026-09/TACTICS_REWORK_GUIDE.md). The old paired-batch figures
# (1.00 -> 4.92 gpg etc.) predated that rework and are obsolete.
# ---------------------------------------------------------------------------
_SCORING_MULTIPLIERS = {
    "low": 1.00,
    "medium": 1.09,
    "high": 1.30,
}

# GameSim base-xG re-anchor (beta-blocker fix, 2026-12-23): the watched
# engine now applies the SAME final personal grade clamp quick-sim does
# (mesh_system.personal_grade_ceiling, protected envelope untouched), so
# the scoring level is re-tuned honestly on the base xG instead of by
# letting conversion leak past the ceilings / sit on the old flat 6%
# goal floor implied by the 0.94 save-probability cap. 1.00 = pre-fix
# base. Measured 2026-12-23 on the generated-league harness
# (balance_validate population, seed 20260927): pre-fix 2.445 GPG/team
# (128g, envelope leaking); clamp-only 2.367 (128g); final config
# 2.070 (256g, SOG 25.6, grade conv A .086/B .034/C .021 per attempt,
# PP 7.6%). Lifting the base further only saturates A/B at their
# personal ceilings and re-creates the asymmetry, so the volume
# follow-up (2026-12-23, same day) carried the level instead: fixed
# the out-of-zone shooter draw (~13 dead chances/team/game), setup-
# pass attrition, zone-exit keep-ins, slot-heavier location mix, real
# screened-goalie flag, PP flank/slot shape + PP contest discount +
# PP keep-in, and rebalanced the OZ gate (base 0.66->0.565, clamp
# 0.85->0.92; 0.66 x SHOT_LIFT had sat above the clamp, erasing the
# PP volume modifier). Final 256g generated league: 2.539 GPG,
# SOG 29.2, PP 11.2% (210/1869), OT 14.5%, grade conv per attempt
# A .085/B .043/C .021 -- at the 2.58 target within sample noise
# (SE ~0.07) with NHL-range SOG, envelope untouched. PP% remains
# below mid-teens: PP opps run 3.65/team (NHL ~3.1) and the man-
# advantage xG factor is clamped by the personal envelope, so
# mid-teens PP at 2.58 GPG needs a design call (PP-specific ceiling
# or fewer PP opportunities), not more volume. See balance bands.
_GAMESIM_XG_BASE_MULT = 2.15
# OZ shot-volume gate base (Slice C): score-state volume is net-
# negative on total attempts (leading shell + tied-late protect),
# so the base gate carries the level back to SOG/GPG parity.
# OT-parity (2026-12-24): GameSim score-state compression exponent.
# Shared table at exponent 1.0 measured OT 18.2% / GPG 2.53 (n=600);
# sticky possession dilutes the volume channel, so GameSim applies
# the shared decision at ^1.75 (OT 21.2% / GPG 2.45) while AdvGS
# keeps its ^0.30 damping. Same decision, two fidelities.
# Beta11 laneB: 1.75 -> 1.25 with the mean-preserving score-state
# table (scoring_balance): convexity of ^1.75 alone re-inflated pair
# means by ~4% in P3 and crushed tied-late volume to 0.16x.
# 2026-12-29 retarget: 1.25 -> 0.65. At ~3.0 GPG the ^1.25
# double-channel (entry + shot) over-manufactured ties:
# season-form OT 31.8% vs NHL 20.7% (bulk ^0.38 single channel
# measured 22.5%). OT was still 30.5% at 0.65, so the live value is 0.35;
# the exponents above are history.
GAMESIM_SS_EXP = 0.35
# Shot-volume/PP lane 2026-12-24 (qa_event_season paired 2x164g):
# anchor 0.76 baseline GPG 2.708 SOG 33.7 SV .926 PP 17.7. Iter1
# (OZ gate .60->.525, xG base 1.90->2.15, PP contest .35->.18,
# PP keep-in +.18): GPG 2.584 SOG 32.2 SV .923 PP 18.4 OT 23.5 --
# xG-base lift fully clamp-absorbed (conv flat 8.0%), gate SOG
# elasticity only ~0.35 (cycle follow-ups refill volume). Iter2
# therefore cuts cadence harder (gate .47, follow-up .85->.78) and
# lifts conversion via grade QUALITY (contest/location mix), the
# channel that moves personal ceilings, not pre-clamp xG.
# Iter2: GPG 2.525 SOG 31.1 SV .922 PP 18.5 OT 18.6. Iter3 (gate
# .45, contest .62, point .17->.12/low-slot .16->.21, PP umbrella
# flank shape, PP contest .09): 2.712/31.1/.916/20.4/19.8; fresh-
# seed confirm 2.576/30.2/.919/20.1/24.7. Pooled 4x164g: GPG
# 2.644 SOG 30.7 SV .917 PP 20.3 OT 22.3 -- all bands pass, anchor
# 0.76 untouched. Iter4 (gate .43/follow .74) overshot/noise
# 2.494/30.3/.921/18.0, reverted. Watched HF 2x64g: 2.520/31.2/
# .923/19.8/19.5 (was 2.438/32.0/.926/16.4). PP SOG/opp ~2.0
# still above NHL ~1.8; Art Ross leader pace ~160-168 unchanged
# (concentration, not level -- shooter weight is shared with
# AdvGS, flattening it is not a cheap local knob).
# RE-ANCHOR 2026-12-24 (post-deflation, qa_event_season pooled
# 328g fresh leagues): GPG 2.569 in band at anchor 0.76, but SOG
# 32.6 / SV .925 / PP 16.7 / OT 20.1 -- volume up, quality down
# (weaker defenders let more low-grade looks through; finishers
# deflated more than goalies). Gate .45->.40 cuts volume, contest
# .62->.52 lifts grade quality; PP contest in scoring_balance.
# Iter2 (gate .38/contest .48/PP .02) pooled 328g: GPG 2.474 SOG
# 30.9 SV .924 PP 17.0 OT 24.7 -- worse than iter1, REVERTED to
# iter1 constants. PP/SV marginal miss remains (see ledger): PP
# conversion is personal-ceiling-bound post-deflation; lifting it
# further is an envelope design call, not a contest knob.
_GAMESIM_CONTEST_MULT = 0.52
# 2026-12-30 PP/SOG structural lane: 0.270 -> 0.285 EV volume back
# (PP volume cut via PP_SHOT_GATE_MULT carries the PP% fix; this
# gate + anchor restore EV GPG/SOG composition). Season-form
# 768g: GPG 2.868->2.943, SOG 31.43->30.54, PP 26.5->20.5%.
# Prior: 2026-12-29 season SOG 37.3->34.8 at 0.30 vs NHL 28.1.
# 2027-01-01: 0.279 -> 0.309. Careers from the wizard ran 25.5 SOG and 2.45
# GPG (a full season, then 660 games in three leagues); see
# scoring_balance.GAMESIM_LEVEL_ANCHOR for the numbers after.
_GAMESIM_OZ_SHOT_GATE = 0.309

_scoring_multiplier_cache = {"value": 1.0, "mtime": None}


def get_scoring_level() -> str:
    """Read the scoring level from settings.json ('low'|'medium'|'high')."""
    import json
    import os
    try:
        import user_paths
        path = user_paths.settings_path()
        with open(path) as f:
            settings = json.load(f)
        level = str(settings.get("simulation", {}).get(
            "scoring_level", "Low (Current)"))
    except Exception:
        return "low"
    low = level.lower()
    if "medium" in low or "nhl" in low:
        return "medium"
    if "high" in low or "arcade" in low:
        return "high"
    return "low"


def get_scoring_multiplier() -> float:
    """Scoring Rate default from settings.json (cached by mtime).

    Prefers numeric simulation.scoring_rate (slider, 2026-12-23);
    falls back to legacy scoring_level Low/Medium/High. This is only
    the fallback: a league/save rate or explicit engine argument wins.
    """
    import json
    import os
    try:
        import user_paths
        path = user_paths.settings_path()
        mtime = os.path.getmtime(path)
    except Exception:
        path, mtime = None, None
    cache = _scoring_multiplier_cache
    if cache["mtime"] != mtime:
        value = None
        try:
            with open(path) as f:
                sim = json.load(f).get("simulation", {})
            if sim.get("scoring_rate") is not None:
                from scoring_balance import normalize_scoring_rate
                value = normalize_scoring_rate(sim["scoring_rate"])
        except Exception:
            value = None
        if value is None:
            value = _SCORING_MULTIPLIERS.get(get_scoring_level(), 1.0)
        cache["value"] = value
        cache["mtime"] = mtime
    return cache["value"]


def resolve_engine_scoring_rate(explicit=None, league=None):
    """Explicit arg > league rule > active-league mirror > settings."""
    from scoring_balance import (normalize_scoring_rate,
                                 get_active_scoring_rate,
                                 _active_scoring_rate)
    if explicit is not None:
        return normalize_scoring_rate(explicit)
    rate = getattr(league, "scoring_rate", None)
    if rate is not None:
        return normalize_scoring_rate(rate)
    if _active_scoring_rate is not None:
        return get_active_scoring_rate()
    return get_scoring_multiplier()


class _AutoRegisterGameStats(dict):
    """game_stats dict that auto-registers missing player ids.

    Any sim event that selects a player object not on either roster at
    game start (stale reference, mid-game roster change) gets a template
    stat entry on first access instead of raising KeyError. The 'player'
    key is None for auto-registered entries; callers with the player
    object should use _ensure_player_registered() to populate it.
    """
    def __init__(self, template=None):
        # Plain-data template ONLY: a factory lambda here made every
        # save after games began fail pickle ("Can't pickle local
        # object GameSim.__init__.<locals>.<lambda>", playtest
        # 2026-12-24 x23 checkpoints). The template dict deep-copies
        # identically and pickles.
        super().__init__()
        self.template = template

    def __missing__(self, key):
        import copy as _copy
        entry = _copy.deepcopy(self.template) if self.template else {}
        self[key] = entry
        return entry


def _micro_summary(sim):
    """Micro-event ledger summary for a finished sim (never raises)."""
    try:
        import commentary_micro_events as _cme
        return _cme.ledger_summary(getattr(sim, "micro_event_ledger", None))
    except Exception:
        return {"counts": {}, "teams": {}, "players": {}, "log_tail": []}


def _forecheck_shape(team):
    import tactics
    return tactics.forecheck_shape(team)


def st_destack_excluded_ids(lineup, special_unit):
    """Player ids that must not dress in this PP/PK unit phase.

    Lane C v102 (G13): a player designated on both PP units (or both
    PK units) dressed in both phases -- ~100% of special-teams
    deployment, the leader-inflation pattern bulk de-stacks since
    PD-18. Share-account it the same way: unit 1 has priority, so in
    the unit-2 phase unit-1 members are excluded outright; in the
    unit-1 phase, unit-2-only members are excluded from top-up/fill
    (a stacked star still dresses with unit 1). The stored lineup is
    never mutated -- human designation stays, deployment accounts it.
    Reads canonical slots (flat + nested spellings). Never raises.
    """
    try:
        if not special_unit or len(special_unit) != 3:
            return set()
        kind, idx = special_unit[:2], special_unit[2]
        if kind not in ("PP", "PK") or idx not in ("1", "2"):
            return set()
        sibling = kind + ("2" if idx == "1" else "1")

        def _ids(unit_key):
            out = set()
            try:
                from position_training import canonical_lineup_slots
                slots = canonical_lineup_slots(lineup or {})
                keys = ([f"{unit_key}_{k}" for k in
                         ("LW", "C", "RW", "D1", "D2")]
                        if kind == "PP" else
                        [f"{unit_key}_{k}" for k in
                         ("F1", "F2", "D1", "D2")])
                for k in keys:
                    p = slots.get(k)
                    if p is not None:
                        out.add(getattr(p, "id", id(p)))
            except Exception:
                unit = (lineup or {}).get(unit_key) or {}
                if isinstance(unit, dict):
                    for grp in ("Forwards", "Defense"):
                        for p in (unit.get(grp) or []):
                            if p is not None:
                                out.add(getattr(p, "id", id(p)))
            return out

        sibling_ids = _ids(sibling)
        if idx == "2":
            return sibling_ids
        return sibling_ids - _ids(special_unit)
    except Exception:
        return set()


class GameSim:
    """
    Manages the state and logic for simulating a single hockey game.
    Stage 1: Enhanced with detailed shot tracking, quality metrics, and Corsi events.
    Stage 2: Advanced possession tracking, zone play, and fatigue system.
    Stage 3: Detailed faceoffs, special situations, and power play systems.
    Stage 4: Physical play mechanics, defensive systems, and turnover tracking.
    Stage 5: Advanced goaltending mechanics, save types, and positioning systems.
    """
    # Structural pass3 coarsening levers (qa_struct3_laneA/PREREG.md).
    # Class-level so Jacobian arms can monkeypatch them paired-seed;
    # production defaults are the shipped structural values.
    ENTRY_PRESSURE_LIKE_UNITS = True
    CARRY_ENTRY_INTERCEPT = -2.0
    REGROUP_REENTRY_CHAIN = True
    # Structural pass4 sub-event bundle (qa_struct4_laneA/PREREG.md):
    # coarse tick resolves ZONE_SUB_EVENTS zone sub-events. Transition
    # battles unscaled per sub-event (episodes shrink in seconds,
    # entries converge, dwell shares preserved); per-time hazards
    # hazard-scaled via _sub_hazard; setup touches thinned; follow-up
    # second look replaced by sub-event resolution. Class-level so
    # Jacobian arms monkeypatch paired-seed; defaults = shipped bundle.
    # Pass4 shipped C4 (k=2, shot 1.07, turnover 1.5, pp 0.95).
    # Pass5 shipped values = pass5b arm B3 (qa_struct5_laneA/
    # REPORT.md): k=3 + regroup episodes, held-out entries
    # 61.9/team KS 0.167 vs spatial 61.2, controlled 0.463,
    # NZ dwell 0.234, GPG 2.656 on the 2.60 anchor.
    ZONE_SUB_EVENTS = 3
    OZ_SHOT_GATE_MULT = 1.00
    OZ_TURNOVER_MULT = 1.7
    FOLLOWUP_SHOT_PROB = 0.0
    REBOUND_TRIGGER_MULT = 1.0
    BACKGROUND_PENALTY_MULT = 1.12  # candE: PPO 2.57->2.84 projected
    # 2026-12-30: 0.90 -> 0.60. PP% decomposition (season-form
    # 768g): 26.5% = 2.54 PP SOG/opp x 10.4% conv/SOG vs NHL
    # ~1.75 x ~12.3% -- PP VOLUME was multi-priced (1.75x
    # PP_VOLUME_MODIFIER + setup-attrition cut + keep-in +
    # possession share), conversion was actually low. Contest
    # sweeps plateaued (PP_CONTEST_MULT 0.05->0.26: PP 33->29)
    # because grading was never the binding term. This gate is
    # the PP-only volume lever (pass4 recalibration site);
    # PP_VOLUME_MODIFIER/BACKGROUND_PENALTY_MULT stay at their
    # structural-parity pins. After: 1.76 SOG/opp, PP 20.5%.
    PP_SHOT_GATE_MULT = 0.613  # candE: PP gate product preserved
    _sub_k = 1
    # Structural pass5 regroup episodes (qa_struct5_laneA/PREREG.md):
    # OZ-exit -> NZ regroup -> re-entry as sub-events inside one
    # possession episode. Weak clear / weak cycle-turnover battle
    # margins (puck out, not to a teammate) and keep-in failures
    # start an episode; NZ regroup sub-event(s) attribute NZ dwell;
    # re-entry is controlled-biased (set unit, defence backing off).
    # Shipped defaults = pass5b B3 centre; REGROUP_EPISODES
    # False reproduces the shipped pass4 bundle exactly (no extra
    # RNG draws, legacy same-sub-event re-entry chain).
    REGROUP_EPISODES = True
    REGROUP_CLEAR_MARGIN = 4.0
    REGROUP_CYCLE_MARGIN = 4.0
    REGROUP_MAX_DEPTH = 3
    REGROUP_ENTRY_BONUS = 4.0
    REGROUP_CONTROLLED_WEIGHT = 2.0
    REGROUP_DUMP_WEIGHT = 0.35
    REGROUP_PHASES = 2
    REGROUP_OFFSIDE_MULT = 1.0
    # Structural pass6 emergent assists (qa_struct6_laneA/PREREG;
    # pass5 laneB patch spec): assists credit the last two distinct
    # non-shooter touches in the real touch ledger, no allocation
    # dice (invented primary p=.75 / secondary p=.78 deleted from
    # the shipped path). False = allocated legacy, paired-baseline
    # arm only. Ledger booking itself draws no RNG either way.
    EMERGENT_ASSISTS_V2 = True
    # Structural pass7 PP parity patch (qa_struct7_laneB/PREREG;
    # qa_struct6_laneB REPORT patch spec). Legacy defaults below =
    # pass6 shipped behaviour exactly (paired-baseline arm);
    # candidate values: OVER_GLASS_ENABLED True (possession_model
    # miss .24/block .15 OUT_OF_PLAY rows), BACKGROUND_PENALTY_MULT
    # 1.00 weakest / 1.35, PP_VOLUME_MODIFIER 1.15 (extra man was
    # priced twice: possession battles + x1.75 volume), tag-up
    # p .35 rush / .65 regroup-entry (prototype flat .45 centre,
    # shipped form reads regroup/carrier-wait state). Ship verdict
    # pins these defaults; struct7 guards pin the verdict.
    # Pass7 verdict (qa_struct7_laneB/REPORT): per-set PP parity
    # FAIL both candidates, so mult/modifier stay legacy.
    # Definition-truth (a) over-glass + (c) tag-up SHIPPED under
    # disclosed deviation (deftag arm: no guardrail breach either
    # set, FO diff -6.6/-7.5 -> -2.6/-4.9, offside diff improves).
    OVER_GLASS_ENABLED = True
    PP_VOLUME_MODIFIER = 1.75
    TAGUP_P_RUSH = 0.35
    TAGUP_P_REGROUP = 0.65
    # Structural pass8 joint PP (qa_struct8_laneB/PREREG):
    # extra-man retrieval -- possession_model retain_shift on
    # PP shots (PK box cannot chase rim/block spray; tables
    # were manpower-blind), symmetric negative shorthanded.
    # SOG compensation for a PP_VOLUME_MODIFIER cut between
    # 1.15-1.75, not an EV slider. Default 0.0 = shipped
    # deftag behaviour exactly (no extra RNG); candidate 0.20
    # ships only on per-set confirm+held-out multivariate
    # pass vs both spatial comparators, else stays 0.0.
    PP_RETAIN_SHIFT = 0.0
    # Structural pass9 (qa_struct9_laneB/PREREG): FO stoppage
    # parity + NZ transit. Defaults legacy-exact (zero extra RNG
    # when off); candidate values ship only on per-set
    # confirm+held-out multivariate pass, else stay legacy.
    # ICING_PRESSURE_COEF: _maybe_icing reads forecheck pressure
    # vs clearer skill (pressured full clear), not fatigue only.
    # PASS_DEFLECT_OG_P: failed wall pass under lane pressure
    # deflects over glass (spatial pass-deflection/wall-seal
    # class, no bulk analogue before).
    # NZ_TRANSIT_CHAIN: 1 = regroup recycle chain (phase +
    # entry one sub-event), 2 = also breakout/clear chain
    # (strong probe). Amendment 1, qa_struct9_laneB/PREREG.
    ICING_PRESSURE_COEF = 0.0
    PASS_DEFLECT_OG_P = 0.0
    NZ_TRANSIT_CHAIN = 0
    # Structural pass11 laneC bulk PP opp-mix form
    # (qa_struct11_laneC/PREREG): bulk PP was volume-heavy /
    # conversion-light vs spatial (ppS/min above NHL band,
    # goals/shot below), double/major tail below spatial mix,
    # and the 5v3 volume premium was dead code (5v3 maps to
    # POWER_PLAY, SIX_ON_FIVE branch never fires). Mode 0 =
    # legacy exact (zero extra RNG). Mode 1/2 grade conversion
    # by strength, trim PP volume, revive edge>=2 volume
    # premium, raise double-minor/major upgrade share.
    # Candidate ships only on per-set n=192 confirm+held-out
    # multivariate pass (joint integration rerun), else 0.
    PP_OPPMIX_V2 = 0
    _PP_OPPMIX_PARAMS = {
        # mode: (xg_edge1, xg_edge2, vol_scalar, vol_edge2_extra,
        #        double_p, major_p)
        0: (2.2, 3.0, 1.0, 1.0, 0.30, 0.35),
        1: (2.60, 3.40, 0.94, 1.20, 0.42, 0.45),
        2: (2.90, 3.90, 0.88, 1.30, 0.50, 0.50),
    }

    def _pp_oppmix_params(self):
        mode = int(getattr(self, "PP_OPPMIX_V2", 0) or 0)
        return self._PP_OPPMIX_PARAMS.get(
            mode, self._PP_OPPMIX_PARAMS[0])

    def _validate_regroup_levers(self):
        if not isinstance(self.REGROUP_EPISODES, bool):
            raise ValueError("REGROUP_EPISODES must be bool, got %r"
                             % (self.REGROUP_EPISODES,))
        for _name in ("REGROUP_CLEAR_MARGIN", "REGROUP_CYCLE_MARGIN",
                      "REGROUP_ENTRY_BONUS",
                      "REGROUP_CONTROLLED_WEIGHT",
                      "REGROUP_DUMP_WEIGHT", "REGROUP_OFFSIDE_MULT"):
            _v = getattr(self, _name)
            if (isinstance(_v, bool)
                    or not isinstance(_v, (int, float)) or _v < 0):
                raise ValueError("%s must be a number >= 0, got %r"
                                 % (_name, _v))
        for _name, _lo, _hi in (("REGROUP_MAX_DEPTH", 0, 10),
                                ("REGROUP_PHASES", 1, 2)):
            _v = getattr(self, _name)
            if (isinstance(_v, bool) or not isinstance(_v, int)
                    or not _lo <= _v <= _hi):
                raise ValueError("%s must be an int in [%d, %d], got %r"
                                 % (_name, _lo, _hi, _v))

    def _regroup_count(self, key):
        counts = getattr(self, "_regroup_counts", None)
        if counts is None:
            counts = self._regroup_counts = {}
        counts[key] = counts.get(key, 0) + 1

    def _start_regroup_episode(self, team, source):
        """Puck squirted out of the OZ, retained in the NZ: start (or
        deepen) a regroup episode for `team`. Returns True when the
        episode stands; False at the depth cap, where the caller
        falls back to the legacy flip/clear outcome."""
        if not self.REGROUP_EPISODES:
            return False
        self._validate_regroup_levers()
        ep = getattr(self, "_regroup_episode", None)
        depth = 1
        if ep is not None and ep.get("team") is team:
            depth = ep.get("depth", 0) + 1
        if depth > self.REGROUP_MAX_DEPTH:
            self._regroup_count("depth_cap_fallbacks")
            self._regroup_episode = None
            return False
        self._regroup_episode = {
            "team": team, "source": source, "depth": depth,
            "phase": "regroup" if self.REGROUP_PHASES >= 2 else "entry"}
        self.possession_team = team
        self.current_zone = Zone.NEUTRAL_ZONE
        self.zone_time = 0
        self._zone_time_credited = 0.0
        self._regroup_count("episodes")
        self._regroup_count("episodes_" + source)
        self._log_event(
            f"{team.team_name} puck squirts out -- regroup in the "
            f"neutral zone", "REGROUP")
        return True

    def _active_regroup_episode(self, attacking_team):
        """The live regroup episode for this NZ sub-event, or None.
        Stale state (possession flipped, zone moved, whistle) is
        dropped and counted, never silently acted on."""
        ep = getattr(self, "_regroup_episode", None)
        if ep is None or not self.REGROUP_EPISODES:
            return None
        if (ep.get("team") is not attacking_team
                or self.possession_team is not attacking_team
                or self.current_zone != Zone.NEUTRAL_ZONE):
            self._regroup_count("stale_drops")
            self._regroup_episode = None
            return None
        return ep

    def _regroup_entry_bonus(self):
        ep = getattr(self, "_regroup_episode", None)
        if ep is None or ep.get("phase") != "entry":
            return 0.0
        # Gap decays as the regrouping unit tires / defence sets.
        return float(self.REGROUP_ENTRY_BONUS) * (
            0.65 ** (ep.get("depth", 1) - 1))

    def _resolve_regroup_sub_event(self, attacking_team, defending_team):
        """One NZ regroup sub-event: D retrieves, D-to-D / regroup
        pass while forwards tag up. Dwell for this sub-event was
        already attributed NZ by the tick loop (pre-event state).
        The entry attempt is the NEXT sub-event (also NZ dwell)."""
        ep = self._regroup_episode
        skaters = [p for p in self._get_on_ice(attacking_team)
                   if p.primary_position != PlayerPosition.GOALIE]
        if not skaters:
            self._regroup_episode = None
            return self._turnover_possession(defending_team)
        dmen = [p for p in skaters
                if p.primary_position in DEFENSEMEN_POSITIONS]
        carrier = (max(dmen, key=lambda p: p.passing
                       + p.defensive_awareness)
                   if dmen else random.choice(skaters))
        self.possession_player = carrier
        hit_outcome = self._maybe_throw_hit(
            defending_team, attacking_team, carrier, 0.35)
        if hit_outcome is not None:
            if self.possession_team is not attacking_team:
                self._regroup_episode = None
                self._regroup_count("regroup_turnovers")
            return hit_outcome
        res = self._attempt_pass(carrier, attacking_team,
                                 defending_team, kind="regroup")
        if res is not None and self.possession_team != attacking_team:
            self._regroup_episode = None
            self._regroup_count("regroup_turnovers")
            return "Turnover", defending_team
        ep["phase"] = "entry"
        return "REGROUP"

    def _refresh_sub_k(self):
        k = self.ZONE_SUB_EVENTS
        if isinstance(k, bool) or not isinstance(k, int) or k < 1:
            raise ValueError(
                "ZONE_SUB_EVENTS must be a positive int, got %r" % (k,))
        self._sub_k = k
        return k

    def _sub_hazard(self, p):
        """Per-time hazard at sub-event resolution: p_sub such that
        k sub-events compound to the legacy per-tick p. Identity at
        k=1 (pass3 draw sequence preserved exactly)."""
        k = getattr(self, "_sub_k", 1)
        if k <= 1:
            return p
        p = min(max(float(p), 0.0), 1.0)
        return 1.0 - (1.0 - p) ** (1.0 / k)
    def _familiarity_factor(self, player, team, situation=None):
        """OOP performance multiplier for the player's designated slot.

        Canonicalization (beta hunt): the old read iterated
        team.lineup in dict order and only understood sim-flat ES
        keys (F1_LW/D1_L), breaking on the first match -- a Lines
        save (native LW1/C1/D1/PP1_LW keys first, sim keys merged
        after) therefore returned 1.0 for EVERY player, nested and
        PP/PK designations likewise, and a skater designated G1 or
        a goalie designated LW1 paid nothing.  Now every spelling
        resolves through position_training.canonical_lineup_slots,
        situation-aware (PP/PK slot on special teams, ES otherwise).
        1.0 only when the player holds no designated slot.
        """
        try:
            if situation is None:
                situation = self._oop_situation(team)
            # Nobody's slot or positions change during a game, and finding
            # a man's slot reads the whole line-up.
            lineup = team.lineup
            seen = self.__dict__.setdefault("_oop_seen", {})
            known = seen.get(team.team_name)
            if known is None or known[0] is not lineup \
                    or known[1] != len(lineup):
                known = seen[team.team_name] = (lineup, len(lineup), {})
            key = (player.id, situation)
            factor = known[2].get(key)
            if factor is None:
                factor = known[2][key] = _oop_factor(player, lineup,
                                                     situation)
            return factor
        except Exception:
            return 1.0

    def _oop_situation(self, team):
        """'PP'/'PK'/'ES' for `team` from manpower-loss penalties."""
        try:
            def _mp(pens):
                return sum(1 for q in (pens or [])
                           if q.get("manpower_loss", True))
            mine = _mp(self.home_penalties if team is self.home_team
                       else self.away_penalties)
            theirs = _mp(self.away_penalties if team is self.home_team
                         else self.home_penalties)
            if mine < theirs:
                return "PP"
            if mine > theirs:
                return "PK"
        except Exception:
            pass
        return "ES"

    def _eff(self, player, team, value):
        """Familiarity-adjusted attribute value (OOP choke point)."""
        try:
            return value * self._familiarity_factor(player, team)
        except Exception:
            return value

    def _slot_to_position(self, slot):
        """Map any lineup slot spelling to its position key."""
        try:
            return _slot_position(slot)
        except Exception:
            return None

    def __init__(self, home_team: Team, away_team: Team, is_playoff: bool = False,
                 rivalries=None, series_game: int = 1, crowd_hype: float = 0.0,
                 atmosphere=None, league=None, high_fidelity: bool = False,
                 scoring_rate=None, preseason: bool = False,
                 record_stats=None):
        # S2-1: GameSim writes season stats live + flushes at the whistle.
        # Preseason exhibitions must not pollute season lines: snapshot
        # every roster player's stat sheet in run() and restore it.
        self.preseason = bool(preseason)
        self.record_stats = ((not self.preseason) if record_stats is None
                             else bool(record_stats))
        self._season_stats_flushed = False
        self.home_team = home_team
        self.away_team = away_team
        # League passthrough (unification 2026-10-04): enables ot_drama,
        # team_clutch, and other league-aware systems. Same interface as
        # AdvancedGameSim for drop-in replacement.
        self.league = league
        # High-fidelity mode (2026-10-04): 1-second ticks for the user's
        # team games, matching visualizer fidelity. Other games use
        # coarse 8-20s ticks for speed. Same engine, same outcomes --
        # just finer position resolution for games the user cares about.
        self.high_fidelity = high_fidelity
        # Team-talk boost (unification 2026-10-04): FM-style morale multiplier
        self.team_boost = {home_team.team_name: 1.0, away_team.team_name: 1.0}
        # F3 dressing-room dynamics: each team gets a people-sim.
        if DressingRoom is not None:
            self.home_room = DressingRoom(home_team)
            self.away_room = DressingRoom(away_team)
        else:
            self.home_room = self.away_room = None
        self.is_playoff = is_playoff
        # Suspended players can't dress: scrub them from both dressed
        # lineups (best-available skater takes the slot). The quick and
        # lightweight paths filter at selection time; the detailed sim
        # reads team.lineup directly, so the lineup itself is cleaned.
        try:
            from narrative_incidents import _scrub_suspended_from_lineup
            _scrub_suspended_from_lineup(home_team)
            _scrub_suspended_from_lineup(away_team)
        except Exception:
            pass
        # Part B: bounded assist-pairs ledger (passer_id, scorer_id,
        # team_name) for the analytics_hub line-combination views.
        # Attached to the analytics game record
        # at game end.
        self.assist_pairs = deque(maxlen=4000)
        # Pass6 touch ledger: [(team_name, player)] last 8 touches of
        # the current uninterrupted possession (emergent assists).
        self._touch_ledger = []
        if rivalries is None:
            rivalries = getattr(league, "rivalries", None)
        self.rivalries = rivalries if rivalries is not None else []
        # Installed NHL systems: every team skates an identity.
        try:
            import tactics as _tx
            _tx.ensure_team_tactics(home_team)
            _tx.ensure_team_tactics(away_team)
            # New voice behind either bench? He installs his systems
            # (AI teams get customized tactics too).
            _tx.maybe_install_coach_systems(home_team)
            _tx.maybe_install_coach_systems(away_team)
        except Exception:
            pass
        self.series_game = series_game
        # --- Crowd (arena_atmosphere; additive) --------------------------------
        # The building is a two-sided factor: loud raises everyone's pulse
        # (via the tension channel below), and the mood moves finishing
        # through the impact-tier ctx. Live: goals swing it in _handle_goal.
        self._crowd_energy = 50.0
        self._crowd_mood = 30.0        # home perspective
        # Crowd finishing edge (divergence #9): the same crowd_effects
        # decision quick-sim applies on shot_chance -- clamped [0.97, 1.03],
        # a factor, never the game. Applied on xG in _resolve_shot_on_goal.
        self._crowd_home_mult = 1.0
        self._crowd_away_mult = 1.0
        # Readable momentum (momentum.py): rolling event log; read-only for
        # the visualizer, risk-only for AI decisions. Never touches conversion.
        self._momentum_events = []
        # Matchup chance attribution: (home_line, away_line) -> chances/goals.
        self._matchup_chances = {}
        try:
            if isinstance(atmosphere, dict):
                self._crowd_energy = float(atmosphere.get("energy", 50.0))
                self._crowd_mood = float(atmosphere.get("mood", 30.0))
                self.crowd = dict(atmosphere)   # what it does to each man
            from arena_atmosphere import crowd_effects as _ce, roster_avg_age as _raa
            _hm, _am = _ce(self._crowd_energy, self._crowd_mood,
                           away_avg_age=_raa(self.away_team))
            # The slow climate under tonight's weather, as quick sim has it.
            from fan_narratives import fanbase_crowd_layer as _fcl
            self._crowd_home_mult = _fcl(_hm, self.home_team)
            self._crowd_away_mult = _am
        except Exception:
            pass
        # --- Tension / punishment / brawl state (additive; inert when unused) ---
        # Base tension comes from the same breakdown the visualizer's meter
        # uses, so the engine and the meter agree on how heated this game is.
        # Crowd hype feeds it: an electric barn raises everyone's pulse.
        self._tension_base = 10.0
        self._live_heat = 0.0          # in-game: fights +6, majors +4, brawls +10
        self._brawl_happened = False   # at most one line brawl per game
        self._in_brawl = False         # recursion guard while booking brawl fights
        self._opening_brawl = None     # team_name if a premeditated opening-draw
                                       # brawl is scripted (see _evaluate_punishment_orders)
        self._retaliation_mod = 1.0
        # --- Physicality (physicality.py owns the rules) ---
        self._fight_spark = {}         # team_name -> {"until", "mult"}
        self._dirty_watch = {}         # victim club -> statement-goal watch
        self._fight_log = []           # tonight's fights: who, winner, when
        self._receipts = []            # debts for hits that hurt somebody
        self._stevens = {}             # grudges by hitter id
        self._last_missed_dirty = None
        _physicality.init_crew(self)
        # --- Impact-tier engine (additive; inert when unused) ---
        # Coach instructions keyed by team name (e.g. "play_harder").
        # Derived automatically from coach makeup + game state when unset;
        # the game-day bundle / team talk can set one explicitly.
        self._coach_instructions = {}
        self._punishment_orders = {}   # team_name -> order_punishment() dict
        self._home_coach = None
        self._away_coach = None
        self._bench_systems = []    # (team, systems, familiarity) pre-tweak
        self._tactics_tweaks = set()  # team names that already adjusted tonight
        try:
            from reputation_system import game_tension_breakdown
            bd = game_tension_breakdown(home_team, away_team,
                                        rivalries=self.rivalries,
                                        is_playoff=is_playoff,
                                        series_game=series_game,
                                        crowd_hype=crowd_hype)
            self._tension_base = float(bd.get("tension", 10.0))
        except Exception:
            pass
        try:
            self._home_coach = self._find_head_coach(home_team)
            self._away_coach = self._find_head_coach(away_team)
        except Exception:
            pass
        # --- Situations factor: computed after log fields exist (it may log
        # its pre-game story line). Set in _init_situations().
        self.home_score = 0
        self.away_score = 0
        self.period = 1
        self.clock = 1200  # 20 minutes in seconds
        self._period_length = 1200  # for event_log elapsed timestamps
        # Log/listener fields must exist before pre-game punishment orders,
        # which announce themselves via _log_event/_emit_pbp.
        self.game_log = []
        self.notable_events = []
        self.event_log = []  # Structured event dicts (GOAL_ADVANCED, SAVE_ADVANCED, ...)
        self.pbp_listeners = []
        self.starters = {}      # team name -> tonight's goalie
        # Parity engine: per-game multiplier cache (computed once, lazily).
        # Set in _parity_factor(); None until the first shot of the game.
        self._parity_mult = None
        # Headline specs for the lore system (drained by the caller after the
        # game via headlines.drain_sim_headlines). Brawls are rare enough
        # that one list-append per game is the entire overhead.
        self.pending_headlines = []
        self.scenario_counts = {}  # scenario -> shots it decided
        # Pre-game punishment orders need score/period fields set first.
        self._init_situations()
        self._evaluate_punishment_orders()
        # Hostile homecomings: first game back in the old barn after a
        # perceived betrayal. The building is rowdy -- crowd energy and mood
        # carry it (the designed channel: mood moves finishing), and the
        # tension breakdown above already added the driver. One night only.
        try:
            import reputation_system as _rs_hc
            for _hit in _rs_hc.consume_homecomings(
                    self.rivalries, self.home_team, self.away_team):
                _pname = getattr(_hit["player"], "full_name",
                                 "The returnee").strip() or "The returnee"
                _barn = getattr(self.home_team, "team_name", "the old barn")
                self._log_event(
                    f"Pregame -- {_pname} returns to {_barn} for the first "
                    f"time since the betrayal. Expect a hostile reception.",
                    "SITUATION")
                self._crowd_energy = min(100.0, self._crowd_energy + 15.0)
                self._crowd_mood = min(100.0, self._crowd_mood + 10.0)
        except Exception:
            pass

        # Recent shooters: keeps one sniper from monopolizing every shot.
        # After you shoot, the puck moves on -- someone else shoots next.
        self._recent_shooters = deque(maxlen=8)

        # Play-by-play visualizer hooks (additive; zero overhead when unused).
        # Listeners are callables receiving one event dict each.
        # (pbp_listeners is initialized earlier, before pre-game orders.)
        # Live-PBP tick buffer: while a tick runs, _emit_pbp stashes events
        # here instead of dispatching immediately. At tick end
        # _spread_tick_timestamps stamps each buffered event with its own
        # slice of the tick's game time (like game_log/event_log) and
        # flushes them in order, so the visualizer never sees a burst of
        # plays sharing one timestamp.
        self._pbp_tick_buffer = []
        self._pbp_buffering = False
        # Sudden-death OT bookkeeping (set by _handle_overtime)
        self._ot_sudden_death = False
        self._ot_start_score = None

        # Scoring Rate slider: league rule (save/MP-synced), read once
        # per game. Applied once, post-clamp, at shot resolution.
        self.scoring_rate = resolve_engine_scoring_rate(scoring_rate, league)
        self.scoring_multiplier = self.scoring_rate
        
        self.home_penalties = []
        self.away_penalties = []
        # 10-minute misconduct benchings: {player, team, time}. The player
        # sits; the team dresses a substitute at full strength (no manpower
        # change), mirroring NHL Rule 22.
        self._misconduct_bench = []
        # Where men and puck drift to has its own random stream, so a
        # change in presentation never shifts the decisions.
        self._pos_rng = random.Random(random.getrandbits(64))
        # Beta-telemetry counters (see telemetry.py)
        self.penalties_called = 0
        self.home_penalties_called = 0
        self.away_penalties_called = 0
        self.home_pim_called = 0
        self.away_pim_called = 0
        self.misconducts_called = 0
        self.icings_called = 0
        self.offsides_called = 0
        self.tagups_called = 0
        self.over_glass_called = 0
        self.fights_called = 0
        self.penalty_shots_called = 0
        
        self.home_on_ice = []
        self.away_on_ice = []

        # Every team needs a real lineup for the shift engine to rotate.
        # Generated/AI teams often arrive with an empty lineup dict, in
        # which case _get_on_ice fell back to "best 5 by overall" every
        # tick -- the same skaters played the whole game, fatigue hit
        # zero, clears became impossible, and OZ possessions stretched
        # without bound. Build best-available lines when none exist.
        # Shared lineup resolution (followup 2026-12-24): GameSim never
        # called resolve_game_lineup, so a lineup built once dressed all
        # season (injured/traded/duplicated slots included). Resolve --
        # and scrub stale slots -- for both clubs every game, exactly
        # like AdvancedGameSim. Fall back to default lines on failure.
        self._club_lineups = []
        for _tm in (self.home_team, self.away_team):
            try:
                from quick_sim import resolve_game_lineup as _rgl
                _own = getattr(_tm, "lineup", None)
                _tm.lineup = _rgl(_tm, {"playoffs": bool(self.is_playoff)})
                if _own:    # tonight's lines only; run() hands his back
                    self._club_lineups.append((_tm, _own))
            except Exception:
                self._ensure_default_lineup(_tm)

        # Empty-net state: team NAMES currently skating 6 with the goalie
        # pulled (Team objects are unhashable). Reset every game in run().
        self.goalie_pulled = set()
        # Rule 84.2: an OT penalty expiry leaves 4v4 until the next whistle.
        self._ot_4v4_until_whistle = False
        # Rule 26: a signaled-but-unwhistled penalty (delayed call).
        self._delayed_penalty = None
        
        # Stage 2: Zone and possession tracking
        self.current_zone = Zone.NEUTRAL_ZONE
        self.possession_team = None
        self.possession_player = None
        self.possession_type = PossessionType.CLEAN_POSSESSION
        self.zone_time = 0
        self._zone_time_credited = 0.0  # Time spent in current zone
        self.possession_time = 0  # Time current player has had possession
        self._init_canonical_instrumentation()
        
        # Stage 2: Fatigue tracking (mirror of the shared pool)
        self.player_fatigue = {}
        self.player_toi = {}  # also reset in run(); init here so
        # _update_fatigue is safe before puck drop (qa_condition_wear)
        self.line_change_timer = 0
        # Real shift engine: per-team shift state (see shift_engine.py).
        # Initialized lazily by shift_engine.get_shift_state; the dict just
        # needs to exist before the first _get_on_ice call.
        self._shift_states = {}
        # EHM Work Rate: shift-to-shift consistency, rolled once per game.
        # High-work-rate players are steady; low-work-rate stars drift in
        # and out. Applied as a small multiplier on decision quality.
        self._game_effort = {}
        for _tm in (home_team, away_team):
            for _p in _tm.roster:
                _wr = getattr(_p, 'work_rate', 50)
                if _wr >= 80:
                    _lo, _hi = 0.95, 1.05   # metronome
                elif _wr >= 60:
                    _lo, _hi = 0.85, 1.10   # normal variance
                else:
                    _lo, _hi = 0.70, 1.20   # streaky: invisible or dominant
                self._game_effort[_p.id] = random.uniform(_lo, _hi)
        # Consistency (2026-12-23): shared per-game variance factor,
        # rolled once here, applied pre-personal-clamp on conversion
        # (same decision/point as AdvGS). Mean 1.0 -- redistributes
        # when players produce, never moves league scoring.
        try:
            from mesh_system import roll_consistency_factors as _rcf_gs
            self._consistency_factors = _rcf_gs(
                list(home_team.roster) + list(away_team.roster))
        except Exception:
            self._consistency_factors = {}

        
        # Stage 3: Special situations and faceoffs
        self.current_situation = SpecialSituation.EVEN_STRENGTH
        self.faceoff_zone = FaceoffZone.NEUTRAL_ZONE
        self.power_play_formation = PowerPlayFormation.UMBRELLA
        self.penalty_kill_formation = PenaltyKillFormation.BOX
        
        # Stage 4: Physical play and defensive systems
        self.current_defensive_system = DefensiveSystem.ZONE_COVERAGE
        self.hit_tracking = {'successful_hits': 0, 'missed_hits': 0, 'penalties_from_hits': 0}
        self.physical_intensity = 1.0  # Base physical play intensity
        self.defensive_pressure = 1.0  # Current defensive pressure level
        
        # Stage 5: Goaltending systems
        self.goaltender_fatigue = {}  # Track goalie fatigue
        self.goaltender_positioning = {}  # Track goalie positioning
        # Goalie personality: per-goalie, per-game state (bounce-back clock,
        # tilt, unorthodox swing) + remaining puck-handling turnovers.
        # See goalie_personality.py.
        self.goalie_personality_state = {}
        self.goalie_turnovers_left = {}
        self.expected_goals = {}  # team_name -> xG; track expected goals for GSAx calculation
        self.save_quality_tracking = {}  # Track save difficulty and quality
        
        # Stage 6: Player chemistry and line combinations
        self.line_chemistry = {}  # line_id -> chemistry_rating (0-100)
        self.chemistry_bonuses = {}  # player_id -> current_bonus
        self.coaching_adjustments = {}  # situation -> adjustment_factor
        self.role_performance = {}  # player_id -> role_effectiveness
        self.line_matchups = {}  # tracking line vs line performance
        self.tactical_system = TacticalSystem.CYCLE_GAME  # Current team system
        self.line_fatigue = {}  # line_id -> fatigue_level
        self.chemistry_evolution = {}  # Track how chemistry changes over time
        
        # Stage 7: Micro-events and game flow
        self.momentum = GameMomentum.NEUTRAL  # Current game momentum
        self.shot_log = []  # Module 04: per-shot analytics records
        self.zone_entry_log = []  # Module 04: per-entry records
        self.game_flow = GameFlow.NORMAL  # Current pace of play
        self.pressure_level = PressureLevel.MODERATE  # Current pressure level
        self.situational_context = SituationalContext.GAME_OPENING
        self.micro_events = []  # Detailed micro-event log
        self.momentum_history = []  # Track momentum changes over time
        self.pressure_zones = {}  # Track pressure by ice zone
        self.transition_sequences = []  # Track complex event sequences
        self.contextual_adjustments = {}  # Situation-specific performance changes
        self.flow_multipliers = {}  # Game flow impact on different actions
        
        # Stage 8: Advanced analytics integration
        self.analytics_engine = {}  # Real-time analytics calculations
        self.prediction_models = {}  # Predictive modeling systems
        self.performance_trends = {}  # Player performance tracking over time
        self.expected_goals_model = {}  # xG calculations and tracking
        self.win_probability = 0.5  # Real-time win probability
        self.player_war_tracking = {}  # Wins Above Replacement tracking
        self.clutch_situations = []  # High-leverage situation tracking
        self.game_script_analysis = {}  # How game is unfolding vs expectations
        self.lineup_analytics = {}  # Line combination effectiveness tracking
        self.momentum_predictors = {}  # Momentum shift prediction variables
        self.situational_analytics = {}  # Context-aware performance metrics
        self.real_time_adjustments = {}  # Analytics-driven coaching adjustments
        
        # Enhanced stats tracking for Stages 1, 2 & 3
        self.game_stats = _AutoRegisterGameStats()
        self.game_stats.update({p.id: {
            'g': 0, 'a': 0, 'player': p,
            # Shot tracking (Stage 1)
            'shots_on_goal': 0,
            'shot_attempts': 0,
            'blocked_shots': 0,
            'missed_shots': 0,
            'shots_blocked': 0,
            # Shot quality (Stage 1)
            'high_danger_shots': 0,
            'medium_danger_shots': 0,
            'low_danger_shots': 0,
            'shot_distance_total': 0,
            'rebounds_created': 0,
            'rebounds_scored': 0,
            # Corsi events (Stage 1)
            'corsi_for': 0,
            'corsi_against': 0,
            # Zone play (Stage 2)
            'zone_entries': 0,
            'zone_exits': 0,
            'controlled_zone_entries': 0,
            'dump_ins': 0,
            'zone_time_offensive': 0,
            'zone_time_defensive': 0,
            'zone_starts_offensive': 0,
            'zone_starts_defensive': 0,
            # Possession (Stage 2)
            'possession_time': 0,
            'possession_gains': 0,
            'possession_losses': 0,
            'puck_battles_won': 0,
            'puck_battles_lost': 0,
            # Faceoffs (Stage 3)
            'faceoffs_taken': 0,
            'faceoffs_won': 0,
            'faceoffs_lost': 0,
            'faceoffs_neutral_zone': 0,
            'faceoffs_offensive_zone': 0,
            'faceoffs_defensive_zone': 0,
            # Special teams (Stage 3)
            'power_play_goals': 0,
            'power_play_assists': 0,
            'power_play_shots': 0,
            'penalty_kill_goals': 0,
            'penalty_kill_assists': 0,
            'short_handed_goals': 0,
            'power_play_time': 0,
            'penalty_kill_time': 0,
            # Physical play (Stage 4)
            'hits': 0,
            'hits_taken': 0,
            # Chance grades (2026-09-28, per Muck): xG backbone
            'grade_a_shots': 0, 'grade_b_shots': 0, 'grade_c_shots': 0,
            'grade_a_goals': 0, 'grade_b_goals': 0, 'grade_c_goals': 0,
            'takeaways': 0,
            'giveaways': 0,
            'blocked_shots_by': 0,  # Shots blocked by this player
            'shots_blocked_against': 0,  # This player's shots blocked
            'checks': 0,
            'defensive_plays': 0,
            'turnovers_forced': 0,
            'turnovers_committed': 0,
            'physical_penalties': 0,
            # Goaltending (Stage 5)
            'saves': 0,
            'goals_against': 0,
            'shots_against': 0,
            'save_percentage': 0.0,
            'goals_saved_above_expected': 0.0,
            'high_danger_saves': 0,
            'medium_danger_saves': 0,
            'low_danger_saves': 0,
            'glove_saves': 0,
            'blocker_saves': 0,
            'pad_saves': 0,
            'stick_saves': 0,
            'desperation_saves': 0,
            'rebounds_allowed': 0,
            'rebounds_controlled': 0,
            'shutouts': 0,
            'quality_starts': 0,
            # Chemistry and line combinations (Stage 6)
            'chemistry_bonus': 0.0,
            'chemistry_goals': 0,
            'chemistry_assists': 0,
            'chemistry_rating': 50.0,  # Start neutral
            'role_effectiveness': 0.0,
            'line_matching_advantage': 0,
            'coaching_bonus': 0.0,
            'tactical_plays_successful': 0,
            'tactical_plays_attempted': 0,
            'linemate_synergy': {},  # Track chemistry with specific players
            'system_fitness': 0.0,  # How well player fits current tactical system
            
            # Micro-events and game flow (Stage 7)
            'momentum_events': 0,
            'pressure_applied': 0.0,
            'pressure_withstood': 0.0,
            'micro_battles_won': 0,
            'micro_battles_lost': 0,
            'transition_success': 0,
            'transition_failures': 0,
            'situational_awareness': 0.0,
            'clutch_performance': 0.0,
            'flow_adaptation': 0.0,  # How well player adapts to game flow
            'communication_events': 0,
            'leadership_moments': 0,
            
            # Advanced analytics (Stage 8)
            'expected_goals': 0.0,
            'goals_above_expected': 0.0,
            'war': 0.0,  # Wins Above Replacement
            'par': 0.0,  # Points Above Replacement
            'clutch_factor': 0.0,
            'situational_impact': {},  # Impact in different situations
            'predictive_performance': 0.0,  # How well performance matches predictions
            'analytics_rating': 0.0,  # Overall analytics-based rating
            'trend_direction': TrendDirection.STABLE,
            'breakout_probability': 0.0,
            'regression_risk': 0.0,
            'optimal_usage': {},  # Analytics-suggested usage patterns
            'real_time_adjustments': 0,
            
            # Stage 9 stats - Situational Awareness & AI
            'ai_decisions_influenced': 0,
            'situational_context_success': 0.0,
            'adaptive_performance': 0.0,
            'context_aware_rating': 0.0,
            'ai_coaching_impact': 0.0,
            'decision_confidence_affected': 0.0,
            'intelligent_usage_optimization': 0.0,
            'situational_adaptation_speed': 0.0,
            'ai_learning_contribution': 0.0,
            'context_recognition_accuracy': 0.0,
            'strategic_awareness_impact': 0.0,
            'momentum_ai_response': 0.0,
            'game_state_awareness': 0.0,
            
            # Stage 10 stats - Machine Learning & Performance Prediction
            'development_prediction': DevelopmentPhase.DEVELOPING,
            'performance_trajectory': 0.0,
            'injury_risk_score': 0.0,
            'career_projection_confidence': 0.0,
            'ml_learning_rate': 0.0,
            'regression_prediction': 0.0,
            'breakout_probability_ml': 0.0,
            'optimal_deployment_score': 0.0,
            'performance_variance': 0.0,
            'prediction_accuracy': PredictionAccuracy.MODERATE,
            'development_tracking_points': 0,
            'ml_model_updates': 0,
            'prediction_error_rate': 0.0
        } for p in home_team.roster + away_team.roster})
        
        # Template for on-demand registration. Created from the first
        # rostered player's entry; _ensure_player_registered and the
        # _AutoRegisterGameStats.__missing__ hook deep-copy it.
        import copy as _copy
        self._game_stat_template = _copy.deepcopy(next(iter(self.game_stats.values())))
        self._game_stat_template['player'] = None
        # Hand the plain-data template to the auto-register dict now
        # that it exists (no factory closure -- saves must pickle).
        self.game_stats.template = self._game_stat_template
        # engine_contract: baseline for per-game PIM/penalty diff +
        # goal sequence for GWG (bulk booked both only onto season
        # stats / nowhere; spatial already tracks them per game).
        try:
            import engine_contract as _ec
            _ec.snapshot_penalty_baseline(self)
        except Exception:
            self._contract_pim0 = {}; self._contract_pen0 = {}
            self._contract_goal_seq = []

        # Initialize the shared per-game energy pool (condition_system
        # game_energy, unified with AdvGS 2026-12-23): reset at puck
        # drop so a previous game's drained pool never leaks in.
        # player_fatigue mirrors it for legacy readers.
        try:
            from condition_system import reset_game_fatigue as _rgf_gs
        except Exception:
            _rgf_gs = None
        for player in home_team.roster + away_team.roster:
            if _rgf_gs is not None:
                _rgf_gs(player)
            self.player_fatigue[player.id] = 100  # Start at 100% energy
            
        # Initialize Stage 5 goaltender tracking
        for player in home_team.roster + away_team.roster:
            if player.primary_position == PlayerPosition.GOALIE:
                self.goaltender_fatigue[player.id] = 100  # Start at 100% energy
                self.goaltender_positioning[player.id] = GoaltenderPosition.IN_NET
                # Goalie personality: fresh per-game state + puck-handling
                # turnover budget (bad puck-handlers gift high-danger chances).
                try:
                    import goalie_personality as _gp0
                    self.goalie_personality_state[player.id] = _gp0.new_game_state()
                    self.goalie_turnovers_left[player.id] = _gp0.roll_turnovers(player)
                except Exception:
                    pass
                self.save_quality_tracking[player.id] = {
                    'total_expected_goals_against': 0.0,
                    'actual_goals_against': 0,
                    'saves_by_type': {},
                    'save_difficulty_distribution': {'easy': 0, 'medium': 0, 'hard': 0}
                }
        
        # Team-level advanced stats (Stages 1, 2 & 3)
        self.team_stats = {
            self.home_team.team_name: {
                # Stage 1 stats
                'shots_on_goal': 0,
                'shot_attempts': 0,
                'blocked_shots': 0,
                'shots_blocked': 0,
                'high_danger_chances': 0,
                'corsi_for': 0,
                'corsi_against': 0,
                # Stage 2 stats
                'zone_time_offensive': 0,
                'zone_time_defensive': 0,
                'zone_entries': 0,
                'zone_exits': 0,
                'controlled_entries': 0,
                'dump_ins': 0,
                # Canonical entries (ledger v2): every blue-line
                # crossing, retrieval-ungated.  Legacy zone_entries/
                # controlled_entries/dump_ins above are raw audit.
                'canonical_entries_controlled': 0,
                'canonical_entries_dump': 0,
                'entry_attempts_failed_controlled': 0,
                'possession_time': 0,
                'puck_battles_won': 0,
                'puck_battles_lost': 0,
                # Stage 3 stats
                'faceoffs_won': 0,
                'faceoffs_lost': 0,
                'faceoff_win_percentage': 0,
                # Canonical PP opportunities = advantage sequences
                # (ledger v2); per-penalty count is raw audit only.
                'power_play_opportunities': 0,
                'power_play_opportunities_per_penalty_raw': 0,
                'power_play_goals': 0,
                'power_play_percentage': 0,
                'penalty_kill_opportunities': 0,
                'penalty_kill_goals_against': 0,
                'penalty_kill_percentage': 0,
                'short_handed_goals': 0,
                'power_play_shots': 0,
                'penalty_kill_shots_against': 0,
                # Stage 4 stats
                'hits': 0,
                'hits_against': 0,
                # Chance grades (2026-09-28, per Muck): xG backbone
                'grade_a_shots': 0, 'grade_b_shots': 0, 'grade_c_shots': 0,
                'grade_a_goals': 0, 'grade_b_goals': 0, 'grade_c_goals': 0,
                'takeaways': 0,
                'giveaways': 0,
                'turnovers_forced': 0,
                'turnovers_committed': 0,
                'blocked_shots_by_team': 0,
                'shots_blocked_against_team': 0,
                'defensive_zone_time': 0,
                'checking_effectiveness': 0,
                'physical_penalties': 0,
                # Stage 5 stats
                # SIM TRUTH lane: goals_for/by_period/by_strength were
                # created lazily on first goal, so a scoreless team's
                # ledger read None instead of 0/empty.
                'goals_for': 0,
                'goals_by_period': {},
                'goals_by_strength': {'pp': 0, 'pk': 0, 'ev': 0, 'en': 0},
                'goals_against': 0,
                'saves': 0,
                'shots_against': 0,
                'team_save_percentage': 0.0,
                'goals_saved_above_expected': 0.0,
                'high_danger_saves': 0,
                'medium_danger_saves': 0,
                'low_danger_saves': 0,
                'shutouts': 0,
                'quality_starts': 0,
                'goaltending_rating': 0.0,
                # Stage 6 stats
                'line_chemistry_average': 0.0,
                'chemistry_bonuses_applied': 0,
                'coaching_adjustments': 0,
                'role_effectiveness': 0.0,
                'tactical_success_rate': 0.0,
                'line_matching_advantage': 0,
                'chemistry_goals': 0,
                'chemistry_assists': 0,
                
                # Stage 7 stats
                'momentum_shifts': 0,
                'momentum_advantage_time': 0.0,
                'pressure_generated': 0.0,
                'pressure_sustained': 0.0,
                'micro_event_wins': 0,
                'micro_event_losses': 0,
                'transition_efficiency': 0.0,
                'situational_success_rate': 0.0,
                'flow_control': 0.0,
                'clutch_moments': 0,
                'clutch_success': 0,
                'leadership_interventions': 0,
                'communication_quality': 0.0,
                
                # Stage 8 stats - Advanced Analytics
                'expected_goals_for': 0.0,
                'expected_goals_against': 0.0,
                'goals_above_expected': 0.0,
                'predicted_win_probability': 0.5,
                'team_war': 0.0,  # Wins Above Replacement
                'clutch_rating': 0.0,
                'situational_performance': {},  # Performance by situation
                'lineup_efficiency': {},  # Line combination analytics
                'game_script_adherence': 0.0,  # How close to predicted game flow
                'momentum_prediction_accuracy': 0.0,
                'analytics_adjustments_made': 0,
                'predictive_model_accuracy': 0.0,
                'real_time_optimizations': 0,
                
                # Stage 9 stats - Situational Awareness & AI
                'ai_decisions_made': 0,
                'situational_awareness_accuracy': 0.0,
                'adaptive_strategy_changes': 0,
                'context_recognition_success': 0.0,
                'intelligent_timeout_usage': 0,
                'tactical_adaptation_rate': 0.0,
                'decision_confidence_average': 0.0,
                'ai_learning_improvements': 0,
                'opponent_pattern_recognition': 0.0,
                'game_state_management_score': 0.0,
                'coaching_intervention_success': 0.0,
                'momentum_response_effectiveness': 0.0,
                'situational_context_switches': 0,
                
                # Stage 10 stats - Machine Learning & Performance Prediction
                'ml_predictions_made': 0,
                'prediction_accuracy_rate': 0.0,
                'development_projections': 0,
                'performance_regression_accuracy': 0.0,
                'injury_predictions': 0,
                'game_outcome_predictions': 0,
                'lineup_optimizations': 0,
                'ml_model_confidence': 0.0,
                'prediction_variance': 0.0,
                'development_tracking_score': 0.0,
                'performance_prediction_error': 0.0,
                'optimization_improvements': 0.0,
                'ml_learning_rate': 0.0
            },
            self.away_team.team_name: {
                # Stage 1 stats
                'shots_on_goal': 0,
                'shot_attempts': 0,
                'blocked_shots': 0,
                'shots_blocked': 0,
                'high_danger_chances': 0,
                'corsi_for': 0,
                'corsi_against': 0,
                # Stage 2 stats
                'zone_time_offensive': 0,
                'zone_time_defensive': 0,
                'zone_entries': 0,
                'zone_exits': 0,
                'controlled_entries': 0,
                'dump_ins': 0,
                # Canonical entries (ledger v2): every blue-line
                # crossing, retrieval-ungated.  Legacy zone_entries/
                # controlled_entries/dump_ins above are raw audit.
                'canonical_entries_controlled': 0,
                'canonical_entries_dump': 0,
                'entry_attempts_failed_controlled': 0,
                'possession_time': 0,
                'puck_battles_won': 0,
                'puck_battles_lost': 0,
                # Stage 3 stats
                'faceoffs_won': 0,
                'faceoffs_lost': 0,
                'faceoff_win_percentage': 0,
                # Canonical PP opportunities = advantage sequences
                # (ledger v2); per-penalty count is raw audit only.
                'power_play_opportunities': 0,
                'power_play_opportunities_per_penalty_raw': 0,
                'power_play_goals': 0,
                'power_play_percentage': 0,
                'penalty_kill_opportunities': 0,
                'penalty_kill_goals_against': 0,
                'penalty_kill_percentage': 0,
                'short_handed_goals': 0,
                'power_play_shots': 0,
                'penalty_kill_shots_against': 0,
                # Stage 4 stats
                'hits': 0,
                'hits_against': 0,
                # Chance grades (2026-09-28, per Muck): xG backbone
                'grade_a_shots': 0, 'grade_b_shots': 0, 'grade_c_shots': 0,
                'grade_a_goals': 0, 'grade_b_goals': 0, 'grade_c_goals': 0,
                'takeaways': 0,
                'giveaways': 0,
                'turnovers_forced': 0,
                'turnovers_committed': 0,
                'blocked_shots_by_team': 0,
                'shots_blocked_against_team': 0,
                'defensive_zone_time': 0,
                'checking_effectiveness': 0,
                'physical_penalties': 0,
                # Stage 5 stats
                # SIM TRUTH lane: goals_for/by_period/by_strength were
                # created lazily on first goal, so a scoreless team's
                # ledger read None instead of 0/empty.
                'goals_for': 0,
                'goals_by_period': {},
                'goals_by_strength': {'pp': 0, 'pk': 0, 'ev': 0, 'en': 0},
                'goals_against': 0,
                'saves': 0,
                'shots_against': 0,
                'team_save_percentage': 0.0,
                'goals_saved_above_expected': 0.0,
                'high_danger_saves': 0,
                'medium_danger_saves': 0,
                'low_danger_saves': 0,
                'shutouts': 0,
                'quality_starts': 0,
                'goaltending_rating': 0.0,
                # Stage 6 stats
                'line_chemistry_average': 0.0,
                'chemistry_bonuses_applied': 0,
                'coaching_adjustments': 0,
                'role_effectiveness': 0.0,
                'tactical_success_rate': 0.0,
                'line_matching_advantage': 0,
                'chemistry_goals': 0,
                'chemistry_assists': 0,
                
                # Stage 7 stats
                'momentum_shifts': 0,
                'momentum_advantage_time': 0.0,
                'pressure_generated': 0.0,
                'pressure_sustained': 0.0,
                'micro_event_wins': 0,
                'micro_event_losses': 0,
                'transition_efficiency': 0.0,
                'situational_success_rate': 0.0,
                'flow_control': 0.0,
                'clutch_moments': 0,
                'clutch_success': 0,
                'leadership_interventions': 0,
                'communication_quality': 0.0,
                
                # Stage 8 stats - Advanced Analytics
                'expected_goals_for': 0.0,
                'expected_goals_against': 0.0,
                'goals_above_expected': 0.0,
                'predicted_win_probability': 0.5,
                'team_war': 0.0,  # Wins Above Replacement
                'clutch_rating': 0.0,
                'situational_performance': {},  # Performance by situation
                'lineup_efficiency': {},  # Line combination analytics
                'game_script_adherence': 0.0,  # How close to predicted game flow
                'momentum_prediction_accuracy': 0.0,
                'analytics_adjustments_made': 0,
                'predictive_model_accuracy': 0.0,
                'real_time_optimizations': 0,
                
                # Stage 9 stats - Situational Awareness & AI
                'ai_decisions_made': 0,
                'situational_awareness_accuracy': 0.0,
                'adaptive_strategy_changes': 0,
                'context_recognition_success': 0.0,
                'intelligent_timeout_usage': 0,
                'tactical_adaptation_rate': 0.0,
                'decision_confidence_average': 0.0,
                'ai_learning_improvements': 0,
                'opponent_pattern_recognition': 0.0,
                'game_state_management_score': 0.0,
                'coaching_intervention_success': 0.0,
                'momentum_response_effectiveness': 0.0,
                'situational_context_switches': 0,
                
                # Stage 10 stats - Machine Learning & Performance Prediction
                'ml_predictions_made': 0,
                'prediction_accuracy_rate': 0.0,
                'development_projections': 0,
                'performance_regression_accuracy': 0.0,
                'injury_predictions': 0,
                'game_outcome_predictions': 0,
                'lineup_optimizations': 0,
                'ml_model_confidence': 0.0,
                'prediction_variance': 0.0,
                'development_tracking_score': 0.0,
                'performance_prediction_error': 0.0,
                'optimization_improvements': 0.0,
                'ml_learning_rate': 0.0
            }
        }
        
        # Initialize Stage 6 systems
        self._initialize_stage6_systems()
        
        # Initialize Stage 7 systems
        self._initialize_stage7_systems()
        
        # Initialize Stage 8 systems
        self._initialize_stage8_systems()
        
        # Initialize Stage 9 systems
        self._initialize_stage9_systems()
        
        # Initialize Stage 10 systems
        self._initialize_stage10_systems()

    def _initialize_stage6_systems(self):
        """
        Stage 6: Initialize chemistry, coaching, and line combination systems.
        """
        # Calculate initial line chemistry for all possible line combinations
        self._calculate_initial_chemistry()
        
        # Set default coaching style and tactical system
        self._set_default_coaching_styles()
        
        # Initialize role assignments for all players
        self._assign_player_roles()
        
        # Set up line tracking systems
        self._initialize_line_tracking()

    def _calculate_initial_chemistry(self):
        """
        Stage 6: Calculate starting chemistry between all potential linemates.
        """
        for team in [self.home_team, self.away_team]:
            forwards = [p for p in team.roster if p.primary_position in 
                       [PlayerPosition.CENTER, PlayerPosition.LEFT_WING, PlayerPosition.RIGHT_WING]]
            defensemen = [p for p in team.roster if p.primary_position in 
                         [PlayerPosition.LEFT_DEFENSE, PlayerPosition.RIGHT_DEFENSE, PlayerPosition.DEFENSE]]
            
            # Calculate forward line chemistry (groups of 3)
            for i in range(0, len(forwards), 3):
                if i + 2 < len(forwards):
                    line_players = forwards[i:i+3]
                    line_id = f"{team.team_name}_forward_line_{i//3 + 1}"
                    chemistry = self._calculate_line_chemistry(line_players)
                    self.line_chemistry[line_id] = chemistry
                    
                    # Track individual player chemistry with linemates
                    for player in line_players:
                        for linemate in line_players:
                            if player != linemate:
                                if player.id not in self.game_stats:
                                    continue
                                if 'linemate_synergy' not in self.game_stats[player.id]:
                                    self.game_stats[player.id]['linemate_synergy'] = {}
                                self.game_stats[player.id]['linemate_synergy'][linemate.id] = chemistry
            
            # Calculate defense pair chemistry (groups of 2)
            for i in range(0, len(defensemen), 2):
                if i + 1 < len(defensemen):
                    pair_players = defensemen[i:i+2]
                    pair_id = f"{team.team_name}_defense_pair_{i//2 + 1}"
                    chemistry = self._calculate_line_chemistry(pair_players)
                    self.line_chemistry[pair_id] = chemistry
                    
                    # Track individual player chemistry
                    for player in pair_players:
                        for linemate in pair_players:
                            if player != linemate:
                                if player.id not in self.game_stats:
                                    continue
                                if 'linemate_synergy' not in self.game_stats[player.id]:
                                    self.game_stats[player.id]['linemate_synergy'] = {}
                                self.game_stats[player.id]['linemate_synergy'][linemate.id] = chemistry

    def _calculate_line_chemistry(self, players):
        """
        Stage 6: Calculate chemistry rating between a group of players (0-100).
        """
        if len(players) < 2:
            return 50.0  # Neutral chemistry for single player
        
        total_chemistry = 0
        comparisons = 0
        
        for i, player1 in enumerate(players):
            for j, player2 in enumerate(players):
                if i != j:
                    # Base chemistry from compatible attributes
                    chemistry = 50.0  # Start neutral
                    
                    # Personality compatibility
                    leadership_diff = abs(player1.leadership - player2.leadership)
                    teamwork_compatibility = (player1.teamwork + player2.teamwork) / 2
                    chemistry += (teamwork_compatibility - 10) * 2  # Teamwork bonus
                    chemistry -= leadership_diff * 0.5  # Leadership clash penalty
                    
                    # Skill compatibility (players of similar skill work better together)
                    skill1 = (player1.skating + player1.passing + player1.hockey_iq) / 3
                    skill2 = (player2.skating + player2.passing + player2.hockey_iq) / 3
                    skill_gap = abs(skill1 - skill2)
                    chemistry -= skill_gap * 0.3  # Skill gap penalty
                    
                    # Playing style compatibility
                    style1 = (player1.flair + player1.offensive_awareness) / 2
                    style2 = (player2.flair + player2.offensive_awareness) / 2
                    style_compatibility = 100 - abs(style1 - style2)
                    chemistry += style_compatibility * 0.2
                    
                    # Age compatibility (similar ages work better)
                    age_diff = abs(player1.age - player2.age)
                    if age_diff <= 2:
                        chemistry += 5  # Close age bonus
                    elif age_diff >= 8:
                        chemistry -= 3  # Large age gap penalty
                    
                    # Position synergy bonuses
                    chemistry += self._get_position_synergy_bonus(player1, player2)
                    
                    # Archetype complementarity: playmakers feed snipers,
                    # shutdown pairings balance offensive defensemen, etc.
                    try:
                        chemistry += complementarity(
                            self._arch(player1), self._arch(player2))
                    except Exception:
                        pass

                    total_chemistry += max(0, min(100, chemistry))
                    comparisons += 1
        
        return total_chemistry / comparisons if comparisons > 0 else 50.0

    def _get_position_synergy_bonus(self, player1, player2):
        """
        Stage 6: Calculate position-specific synergy bonuses.
        """
        pos1, pos2 = player1.primary_position, player2.primary_position
        
        # Center-Winger synergy
        if ((pos1 == PlayerPosition.CENTER and pos2 in [PlayerPosition.LEFT_WING, PlayerPosition.RIGHT_WING]) or
            (pos2 == PlayerPosition.CENTER and pos1 in [PlayerPosition.LEFT_WING, PlayerPosition.RIGHT_WING])):
            
            center = player1 if pos1 == PlayerPosition.CENTER else player2
            winger = player2 if pos1 == PlayerPosition.CENTER else player1
            
            # Playmaking center with skilled winger (1-100 scale)
            if center.passing >= 60 and winger.offensive_awareness >= 60:
                return 8
            elif center.passing >= 50 and winger.offensive_awareness >= 50:
                return 4
            return 2
        
        # Defense pair synergy
        if (pos1 in [PlayerPosition.LEFT_DEFENSE, PlayerPosition.RIGHT_DEFENSE, PlayerPosition.DEFENSE] and
            pos2 in [PlayerPosition.LEFT_DEFENSE, PlayerPosition.RIGHT_DEFENSE, PlayerPosition.DEFENSE]):
            
            # Offensive-Defensive pairing
            off_defender = player1 if player1.offensive_awareness > player1.defensive_awareness else player2
            def_defender = player2 if player1.offensive_awareness > player1.defensive_awareness else player1
            
            if (off_defender.offensive_awareness >= 28 and def_defender.defensive_awareness >= 28):
                return 6
            return 2
        
        return 0

    def _set_default_coaching_styles(self):
        """
        Stage 6: Set default coaching styles and tactical systems for teams.
        """
        # Default coaching adjustments (can be modified by actual coaching stats)
        self.coaching_adjustments = {
            SpecialSituation.EVEN_STRENGTH: {'home': 1.0, 'away': 1.0},
            SpecialSituation.POWER_PLAY: {'home': 1.1, 'away': 1.1},
            SpecialSituation.PENALTY_KILL: {'home': 1.05, 'away': 1.05},
            SpecialSituation.FOUR_ON_FOUR: {'home': 1.08, 'away': 1.08},
            SpecialSituation.THREE_ON_THREE: {'home': 1.15, 'away': 1.15}
        }
        
        # Set default tactical system (could be based on team attributes)
        self.tactical_system = TacticalSystem.CYCLE_GAME

    def _assign_player_roles(self):
        """
        Stage 6: Assign optimal roles to players based on their attributes.
        """
        for team in [self.home_team, self.away_team]:
            for player in team.roster:
                if player.id not in self.game_stats:
                    continue
                    
                role = self._determine_player_role(player)
                effectiveness = self._calculate_role_effectiveness(player, role)
                
                self.role_performance[player.id] = {
                    'role': role,
                    'effectiveness': effectiveness,
                    'role_bonus': effectiveness / 100.0
                }
                
                self.game_stats[player.id]['role_effectiveness'] = effectiveness

    def _determine_player_role(self, player):
        """
        Determine the optimal role for a player from their archetype.
        Archetypes are classified from true attributes (player_archetypes),
        replacing the old hard-coded thresholds.
        """
        try:
            arch = self._arch(player)
            role_name = ARCHETYPE_TO_ROLE_NAME.get(arch)
            if role_name and hasattr(LineRole, role_name):
                return getattr(LineRole, role_name)
        except Exception:
            pass
        # Fallbacks by position group
        pos = player.primary_position
        if pos in [PlayerPosition.CENTER, PlayerPosition.LEFT_WING,
                   PlayerPosition.RIGHT_WING]:
            return LineRole.GRINDER
        elif pos in [PlayerPosition.LEFT_DEFENSE, PlayerPosition.RIGHT_DEFENSE,
                     PlayerPosition.DEFENSE]:
            return LineRole.TWO_WAY_DEFENDER
        return LineRole.GRINDER

    def _calculate_role_effectiveness(self, player, role):
        """
        Stage 6: Calculate how effectively a player can perform their assigned role (0-100).
        """
        base_effectiveness = 50.0
        
        # Effectiveness comes from the player's archetype fit: average the
        # archetype's key attributes (50-point scale) into a 0-100 rating.
        # Map: 25 -> 0, 37.5 -> 50, 50 -> 100.
        try:
            arch = self._arch(player)
            fit = ARCHETYPE_FIT.get(arch)
            if fit and fit.get("attributes"):
                vals = [_arch_attr(player, k)
                        for k in fit["attributes"]]
                vals = [v for v in vals if v > 0]
                if vals:
                    avg = sum(vals) / len(vals)
                    base_effectiveness = max(0.0, min(100.0, (avg - 25.0) * 4.0))
        except Exception:
            pass

        # Personality modifiers (1-100 scale: 50 is average)
        if role == LineRole.ENFORCER:
            base_effectiveness += (player.aggressiveness - 50) * 0.5
        elif role == LineRole.DEFENSIVE_FORWARD:
            base_effectiveness += (player.work_rate - 50) * 0.3
        elif role == LineRole.PLAYMAKER:
            base_effectiveness += (player.hockey_iq - 50) * 0.3

        return max(0, min(100, base_effectiveness))

    def _initialize_line_tracking(self):
        """
        Stage 6: Initialize systems for tracking line performance and fatigue.
        """
        # Initialize line fatigue tracking
        for line_id in self.line_chemistry.keys():
            self.line_fatigue[line_id] = 100.0  # Start at 100% energy
        
        # Initialize chemistry evolution tracking
        self.chemistry_evolution = {
            'positive_events': {},  # Events that improve chemistry
            'negative_events': {},  # Events that hurt chemistry
            'games_together': {}    # Track how long players have been together
        }

    def _initialize_stage7_systems(self):
        """
        Stage 7: Initialize micro-event tracking, momentum, and game flow systems.
        """
        # Initialize momentum and flow
        self.momentum = GameMomentum.NEUTRAL
        self.game_flow = GameFlow.NORMAL
        self.pressure_level = PressureLevel.MODERATE
        self.situational_context = SituationalContext.GAME_OPENING
        
        # Initialize micro-event tracking
        self.micro_events = []
        self.momentum_history = []
        
        # Initialize pressure zones (by ice location)
        self.pressure_zones = {
            'offensive_zone': 0.0,
            'neutral_zone': 0.0,
            'defensive_zone': 0.0
        }
        
        # Initialize transition tracking
        self.transition_sequences = []
        
        # Initialize contextual adjustments
        self.contextual_adjustments = {
            'late_period': 1.0,
            'overtime': 1.0,
            'empty_net': 1.0,
            'final_minute': 1.0,
            'momentum_building': 1.0
        }
        
        # Initialize flow multipliers for different actions
        self.flow_multipliers = {
            'shot_frequency': 1.0,
            'passing_accuracy': 1.0,
            'checking_intensity': 1.0,
            'line_changes': 1.0,
            'mistake_likelihood': 1.0
        }

    def _initialize_stage8_systems(self):
        """
        Stage 8: Initialize advanced analytics integration, predictive modeling, and real-time analysis.
        """
        # Initialize analytics engine
        self.analytics_engine = {
            'expected_goals': 0.0,
            'win_probability': 0.5,
            'momentum_tracker': 0.0,
            'clutch_factor': 1.0
        }
        
        # Initialize prediction models
        self.prediction_models = {
            AnalyticsModel.EXPECTED_GOALS: {'accuracy': 0.0, 'predictions': []},
            AnalyticsModel.WIN_PROBABILITY: {'current': 0.5, 'history': []},
            AnalyticsModel.PLAYER_IMPACT: {'calculations': {}, 'trends': {}},
            AnalyticsModel.LINEUP_OPTIMIZATION: {'suggestions': {}, 'effectiveness': {}},
            AnalyticsModel.GAME_SCRIPT: {'predicted_flow': [], 'actual_flow': []},
            AnalyticsModel.MOMENTUM_TRACKING: {'shifts': [], 'predictions': []},
            AnalyticsModel.CLUTCH_FACTOR: {'situations': [], 'performance': {}}
        }
        
        # Initialize performance trends for all players
        for player in self.home_team.roster + self.away_team.roster:
            self.performance_trends[player.id] = {
                'recent_games': [],
                'trend_direction': TrendDirection.STABLE,
                'hot_streak': False,
                'cold_streak': False,
                'breakout_probability': 0.0,
                'regression_risk': 0.0
            }
        
        # Initialize expected goals model
        self.expected_goals_model = {
            'shot_quality_weights': {
                'distance': 0.3,
                'angle': 0.2,
                'shot_type': 0.25,
                'traffic': 0.15,
                'rush': 0.1
            },
            'historical_conversion_rates': {},
            'goalie_adjustments': {},
            'situational_modifiers': {}
        }
        
        # Initialize WAR tracking
        self.player_war_tracking = {}
        for player in self.home_team.roster + self.away_team.roster:
            self.player_war_tracking[player.id] = {
                'offense_war': 0.0,
                'defense_war': 0.0,
                'special_teams_war': 0.0,
                'total_war': 0.0,
                'replacement_level': self._calculate_replacement_level(player)
            }
        
        # Initialize clutch situation tracking
        self.clutch_situations = []
        
        # Initialize game script analysis
        self.game_script_analysis = {
            'predicted_events': [],
            'actual_events': [],
            'adherence_score': 1.0,
            'major_deviations': []
        }
        
        # Initialize lineup analytics
        self.lineup_analytics = {}
        
        # Initialize momentum predictors
        self.momentum_predictors = {
            'recent_events_weight': 0.4,
            'score_differential_weight': 0.3,
            'time_remaining_weight': 0.2,
            'special_situations_weight': 0.1
        }
        
        # Initialize situational analytics
        self.situational_analytics = {
            'even_strength': {'efficiency': 1.0, 'sample_size': 0},
            'power_play': {'efficiency': 1.0, 'sample_size': 0},
            'penalty_kill': {'efficiency': 1.0, 'sample_size': 0},
            'late_game': {'efficiency': 1.0, 'sample_size': 0},
            'overtime': {'efficiency': 1.0, 'sample_size': 0}
        }
        
        # Initialize real-time adjustments
        self.real_time_adjustments = {
            'line_changes': [],
            'tactical_shifts': [],
            'special_teams_adjustments': [],
            'analytics_driven_decisions': []
        }

    def _initialize_stage9_systems(self):
        """
        Stage 9: Initialize situational awareness and AI decision-making systems.
        """
        # AI Decision Engine
        self.ai_decision_engine = {
            'decision_history': [],
            'confidence_tracker': {},
            'learning_patterns': {},
            'situational_memory': [],
            'adaptation_rate': 0.1,
            'decision_success_rate': 0.0
        }
        
        # Situational Awareness System
        self.situational_awareness = {
            'current_context': SituationalContext.GAME_OPENING,
            'context_history': [],
            'context_confidence': AIConfidenceLevel.MODERATE,
            'situation_weights': {},
            'pattern_recognition': {},
            'contextual_modifiers': {}
        }
        
        # Adaptive Strategy Engine
        self.adaptive_strategy = {
            'current_strategy': AdaptiveStrategy.BALANCED_ATTACK,
            'strategy_history': [],
            'strategy_effectiveness': {},
            'adaptation_triggers': {},
            'real_time_adjustments': [],
            'opponent_counters': {}
        }
        
        # AI Learning System
        self.ai_learning = {
            'learning_mode': AILearningMode.REAL_TIME_ADJUSTMENT,
            'pattern_database': {},
            'success_patterns': {},
            'failure_patterns': {},
            'adaptation_insights': [],
            'opponent_tendencies': {}
        }
        
        # Intelligent Coaching System
        self.intelligent_coaching = {
            'timeout_strategy': {},
            'line_optimization': {},
            'tactical_responses': {},
            'momentum_management': {},
            'game_state_responses': {},
            'player_management': {}
        }
        
        # Context-Aware Decision Making
        self.context_decisions = {
            'decision_queue': [],
            'priority_decisions': [],
            'contextual_weights': {},
            'decision_timing': {},
            'outcome_tracking': {},
            'confidence_adjustments': {}
        }

    def _initialize_stage10_systems(self):
        """
        Stage 10: Initialize machine learning and performance prediction systems.
        """
        # ML Model Registry
        self.ml_models = {
            'player_development': {
                'model_type': MLModelType.PLAYER_DEVELOPMENT,
                'training_data': [],
                'accuracy': PredictionAccuracy.MODERATE,
                'last_update': 0,
                'prediction_count': 0,
                'confidence_threshold': 0.7
            },
            'performance_regression': {
                'model_type': MLModelType.PERFORMANCE_REGRESSION,
                'training_data': [],
                'accuracy': PredictionAccuracy.MODERATE,
                'last_update': 0,
                'prediction_count': 0,
                'confidence_threshold': 0.75
            },
            'injury_prediction': {
                'model_type': MLModelType.INJURY_PREDICTION,
                'training_data': [],
                'accuracy': PredictionAccuracy.MODERATE,
                'last_update': 0,
                'prediction_count': 0,
                'confidence_threshold': 0.8
            },
            'game_outcome': {
                'model_type': MLModelType.GAME_OUTCOME,
                'training_data': [],
                'accuracy': PredictionAccuracy.MODERATE,
                'last_update': 0,
                'prediction_count': 0,
                'confidence_threshold': 0.65
            },
            'lineup_optimization': {
                'model_type': MLModelType.LINEUP_OPTIMIZATION,
                'training_data': [],
                'accuracy': PredictionAccuracy.MODERATE,
                'last_update': 0,
                'prediction_count': 0,
                'confidence_threshold': 0.6
            },
            'trade_value': {
                'model_type': MLModelType.TRADE_VALUE,
                'training_data': [],
                'accuracy': PredictionAccuracy.MODERATE,
                'last_update': 0,
                'prediction_count': 0,
                'confidence_threshold': 0.7
            },
            'season_projection': {
                'model_type': MLModelType.SEASON_PROJECTION,
                'training_data': [],
                'accuracy': PredictionAccuracy.MODERATE,
                'last_update': 0,
                'prediction_count': 0,
                'confidence_threshold': 0.65
            }
        }
        
        # Performance Prediction Engine
        self.performance_predictor = {
            'prediction_history': [],
            'accuracy_tracking': {},
            'model_confidence': {},
            'prediction_variance': {},
            'learning_rate': 0.05,
            'adaptation_speed': OptimizationTarget.BALANCE_OFFENSE_DEFENSE,
            'validation_results': {}
        }
        
        # Player Development Tracker
        self.development_tracker = {
            'development_patterns': {},
            'trajectory_models': {},
            'breakout_indicators': {},
            'regression_markers': {},
            'career_phase_tracking': {},
            'potential_realizations': {}
        }
        
        # ML Optimization Engine
        self.ml_optimizer = {
            'optimization_targets': [OptimizationTarget.MAXIMIZE_GOALS, OptimizationTarget.MINIMIZE_GOALS_AGAINST],
            'optimization_history': [],
            'success_metrics': {},
            'learning_adjustments': {},
            'model_improvements': {},
            'predictive_insights': {}
        }
        
        # Advanced Analytics ML
        self.advanced_ml_analytics = {
            'performance_metrics': [PerformanceMetric.EXPECTED_PERFORMANCE, PerformanceMetric.REGRESSION_COEFFICIENT],
            'metric_predictions': {},
            'trend_analysis': {},
            'anomaly_detection': {},
            'pattern_recognition': {},
            'predictive_modeling': {}
        }

    def _calculate_replacement_level(self, player):
        """
        Stage 8: Calculate replacement level baseline for WAR calculations.
        """
        # Basic replacement level based on position and league average
        position_baselines = {
            PlayerPosition.CENTER: 0.45,
            PlayerPosition.LEFT_WING: 0.40,
            PlayerPosition.RIGHT_WING: 0.40,
            PlayerPosition.DEFENSE: 0.35,
            PlayerPosition.GOALIE: 0.50
        }
        
        base_replacement = position_baselines.get(player.primary_position, 0.40)
        
        # Adjust for player's overall rating relative to league average (assumed 75)
        league_average = 75
        rating_adjustment = (player.overall_rating() - league_average) / 100
        
        return max(0.1, base_replacement + rating_adjustment)

    # =====================================================
    # STAGE 10: MACHINE LEARNING & PERFORMANCE PREDICTION METHODS
    # =====================================================

    def _train_prediction_models(self):
        """Stage 10: Train ML models using accumulated game data."""
        for model_name, model_data in self.ml_models.items():
            if len(model_data['training_data']) >= 10:  # Minimum training data
                # Simulate model training and accuracy improvement
                training_effectiveness = min(len(model_data['training_data']) / 100, 0.95)
                
                # Update model accuracy based on training data
                current_accuracy = model_data['accuracy']
                if current_accuracy == PredictionAccuracy.LOW:
                    if training_effectiveness > 0.3:
                        model_data['accuracy'] = PredictionAccuracy.MODERATE
                elif current_accuracy == PredictionAccuracy.MODERATE:
                    if training_effectiveness > 0.6:
                        model_data['accuracy'] = PredictionAccuracy.HIGH
                elif current_accuracy == PredictionAccuracy.HIGH:
                    if training_effectiveness > 0.8:
                        model_data['accuracy'] = PredictionAccuracy.VERY_HIGH
                
                model_data['last_update'] = self.clock
                
                # Update team ML stats
                for team_name in self.team_stats:
                    self.team_stats[team_name]['ml_learning_rate'] += 0.1

    def _predict_player_development(self, player):
        """Stage 10: Predict player's development trajectory using ML."""
        player_id = player.id
        current_performance = self.game_stats[player_id]
        
        # Factor in various performance metrics
        scoring_trend = current_performance['g'] + current_performance['a']
        advanced_metrics = current_performance['expected_goals'] + current_performance['war']
        consistency = 1.0 - current_performance['performance_variance']
        
        # Calculate development prediction
        development_score = (scoring_trend * 0.3 + advanced_metrics * 0.4 + consistency * 0.3)
        
        # Determine development phase
        if development_score > 2.0:
            phase = DevelopmentPhase.PRIME_PEAK
        elif development_score > 1.5:
            phase = DevelopmentPhase.PRIME_EARLY
        elif development_score > 1.0:
            phase = DevelopmentPhase.DEVELOPING
        elif development_score > 0.5:
            phase = DevelopmentPhase.PROSPECT
        elif development_score > 0.0:
            phase = DevelopmentPhase.DECLINING
        else:
            phase = DevelopmentPhase.VETERAN
        
        # Update player stats
        self.game_stats[player_id]['development_prediction'] = phase
        self.game_stats[player_id]['development_tracking_points'] += 1
        
        # Track prediction for model training
        model_data = self.ml_models['player_development']
        model_data['training_data'].append({
            'player_id': player_id,
            'prediction': phase,
            'timestamp': self.clock,
            'input_data': development_score
        })
        model_data['prediction_count'] += 1
        
        return phase

    def _calculate_performance_projection(self, player):
        """Stage 10: Calculate expected performance trajectory."""
        player_id = player.id
        current_stats = self.game_stats[player_id]
        
        # Analyze recent performance trends
        recent_performance = (
            current_stats['expected_goals'] + 
            current_stats['goals_above_expected'] + 
            current_stats['war'] * 0.5
        )
        
        # Factor in age and experience (simulated)
        age_factor = 1.0  # Would be based on actual player age
        experience_factor = min(current_stats['ai_learning_contribution'] / 10, 1.0)
        
        # Calculate projection confidence
        prediction_variance = abs(recent_performance - current_stats['predictive_performance'])
        confidence = max(0.1, 1.0 - (prediction_variance / 5.0))
        
        # Update player projections
        trajectory = recent_performance * age_factor * experience_factor
        self.game_stats[player_id]['performance_trajectory'] = trajectory
        self.game_stats[player_id]['career_projection_confidence'] = confidence
        
        # Update team predictions (skip if team unresolvable)
        team_name = self._get_player_team_name(player)
        if team_name is not None:
            self.team_stats[team_name]['development_projections'] += 1
        
        return trajectory, confidence

    def _assess_injury_risk(self, player):
        """Stage 10: Use ML to assess injury probability."""
        player_id = player.id
        current_stats = self.game_stats[player_id]
        
        # Risk factors
        physical_load = (
            current_stats['hits'] + 
            current_stats['hits_taken'] + 
            current_stats['physical_penalties']
        )
        fatigue_factor = (100 - self.player_fatigue.get(player_id, 100)) / 100
        usage_intensity = current_stats['possession_time'] / max(1, self.clock)
        
        # Calculate risk score
        base_risk = 0.05  # 5% baseline risk
        physical_risk = physical_load * 0.01
        fatigue_risk = fatigue_factor * 0.15
        usage_risk = usage_intensity * 0.05
        
        total_risk = min(0.95, base_risk + physical_risk + fatigue_risk + usage_risk)
        
        # Update player stats
        self.game_stats[player_id]['injury_risk_score'] = total_risk
        
        # Update team injury predictions (skip if team unresolvable)
        team_name = self._get_player_team_name(player)
        if team_name is not None:
            self.team_stats[team_name]['injury_predictions'] += 1
        
        # Add to ML training data
        model_data = self.ml_models['injury_prediction']
        model_data['training_data'].append({
            'player_id': player_id,
            'risk_score': total_risk,
            'factors': {
                'physical_load': physical_load,
                'fatigue': fatigue_factor,
                'usage': usage_intensity
            },
            'timestamp': self.clock
        })
        
        return total_risk

    def _optimize_lineup_deployment(self, team):
        """Stage 10: ML-driven lineup optimization."""
        optimization_score = 0.0
        
        for player in team.roster:
            player_id = player.id
            current_stats = self.game_stats[player_id]
            
            # Calculate optimal deployment score
            effectiveness = current_stats['role_effectiveness']
            chemistry = current_stats['chemistry_rating'] / 100
            situational_fit = current_stats['situational_impact'].get('current', 0.5)
            
            player_optimization = effectiveness * chemistry * situational_fit
            optimization_score += player_optimization
            
            # Update individual player optimization
            self.game_stats[player_id]['optimal_deployment_score'] = player_optimization
        
        # Update team optimization stats
        self.team_stats[team.team_name]['lineup_optimizations'] += 1
        self.team_stats[team.team_name]['optimization_improvements'] += optimization_score / len(team.roster)
        
        # Track in ML model
        model_data = self.ml_models['lineup_optimization']
        model_data['training_data'].append({
            'team': team.team_name,
            'optimization_score': optimization_score,
            'timestamp': self.clock,
            'roster_size': len(team.roster)
        })
        
        return optimization_score

    def _predict_game_outcome(self):
        """Stage 10: ML prediction of game outcome probabilities."""
        home_factors = self._calculate_team_strength(self.home_team)
        away_factors = self._calculate_team_strength(self.away_team)
        
        # Current game state factors
        score_differential = self.home_score - self.away_score
        time_remaining = self.clock / 1200  # Normalize to 0-1
        momentum_factor = self._calculate_team_momentum(self.home_team) - self._calculate_team_momentum(self.away_team)
        
        # ML prediction calculation
        home_win_probability = 0.5 + (
            (home_factors - away_factors) * 0.3 +
            score_differential * 0.1 +
            momentum_factor * 0.1
        )
        home_win_probability = max(0.05, min(0.95, home_win_probability))
        
        # Update team predictions
        self.team_stats[self.home_team.team_name]['game_outcome_predictions'] += 1
        self.team_stats[self.away_team.team_name]['game_outcome_predictions'] += 1
        
        # Track prediction accuracy
        model_data = self.ml_models['game_outcome']
        model_data['training_data'].append({
            'home_probability': home_win_probability,
            'away_probability': 1 - home_win_probability,
            'game_state': {
                'score_diff': score_differential,
                'time_remaining': time_remaining,
                'momentum': momentum_factor
            },
            'timestamp': self.clock
        })
        
        return home_win_probability

    def _update_ml_learning_rates(self):
        """Stage 10: Dynamically adjust ML learning parameters."""
        for player in self.home_team.roster + self.away_team.roster:
            player_id = player.id
            current_stats = self.game_stats[player_id]
            
            # Calculate learning rate based on performance variance
            variance = current_stats['performance_variance']
            prediction_error = current_stats['prediction_error_rate']
            
            # Adaptive learning rate
            base_rate = 0.05
            variance_adjustment = variance * 0.02
            error_adjustment = prediction_error * 0.03
            
            new_learning_rate = max(0.01, min(0.15, base_rate + variance_adjustment + error_adjustment))
            
            # Update player ML stats
            self.game_stats[player_id]['ml_learning_rate'] = new_learning_rate
            self.game_stats[player_id]['ml_model_updates'] += 1
        
        # Update team-wide learning rates
        for team_name in self.team_stats:
            team_variance = sum(self.game_stats[p.id]['performance_variance'] 
                              for p in self.home_team.roster + self.away_team.roster 
                              if self._get_player_team_name(p) == team_name) / 23
            self.team_stats[team_name]['ml_learning_rate'] = max(0.01, min(0.2, 0.1 + team_variance * 0.05))

    
    def _get_player_team_name(self, player):
        """Helper method to get team name for a player."""
        team = self._get_player_team(player)
        return team.team_name if team is not None else None

    def _update_ml_predictions(self):
        """Stage 10: Periodic ML updates during gameplay."""
        # Train models if enough data
        self._train_prediction_models()
        
        # Update predictions for key players (currently on ice)
        active_players = self.home_on_ice + self.away_on_ice
        
        for player in active_players:
            # Degenerate rosters (no dressed goalie -> throwaway "Default Goalie"
            # not present in either roster) must degrade, never crash the sim.
            if player.id not in self.game_stats:
                continue
            # Update development predictions
            self._predict_player_development(player)
            
            # Calculate performance projections
            self._calculate_performance_projection(player)
            
            # Assess injury risk
            self._assess_injury_risk(player)
        
        # Optimize lineup deployment for both teams
        self._optimize_lineup_deployment(self.home_team)
        self._optimize_lineup_deployment(self.away_team)
        
        # Predict game outcome
        win_probability = self._predict_game_outcome()
        
        # Update learning rates
        self._update_ml_learning_rates()
        
        # Update ML confidence tracking
        for team_name in self.team_stats:
            self.team_stats[team_name]['ml_predictions_made'] += 5  # 5 types of predictions
            
            # Calculate overall prediction accuracy (simulated improvement over time)
            base_accuracy = 0.6
            experience_bonus = min(self.team_stats[team_name]['ml_predictions_made'] / 1000, 0.3)
            self.team_stats[team_name]['prediction_accuracy_rate'] = base_accuracy + experience_bonus

    def _calculate_team_strength(self, team):
        """Stage 10: Calculate overall team strength for ML predictions."""
        total_strength = 0.0
        player_count = 0
        
        for player in team.roster:
            player_stats = self.game_stats[player.id]
            
            # Combine multiple performance indicators
            offensive_contribution = player_stats['expected_goals'] + player_stats['goals_above_expected']
            defensive_contribution = player_stats['takeaways'] - player_stats['giveaways']
            advanced_metrics = player_stats['war'] + player_stats['par']
            
            player_strength = offensive_contribution + defensive_contribution + advanced_metrics
            total_strength += player_strength
            player_count += 1
        
        return total_strength / max(1, player_count)

    def _calculate_team_momentum(self, team):
        """Stage 10: Calculate team momentum for game prediction."""
        momentum_factors = 0.0
        
        for player in team.roster:
            player_stats = self.game_stats[player.id]
            
            # Recent performance indicators
            momentum_events = player_stats['momentum_events']
            clutch_performance = player_stats['clutch_performance']
            flow_adaptation = player_stats['flow_adaptation']
            
            player_momentum = momentum_events + clutch_performance + flow_adaptation
            momentum_factors += player_momentum
        
        # Normalize by roster size
        return momentum_factors / len(team.roster)

    def run(self):
        """Play the game, then give each club back its own lines and systems:
        what changed for tonight ends with the night."""
        try:
            return self._run_game()
        finally:
            for team, lineup in self._club_lineups:
                team.lineup = lineup
            for team, systems, familiarity in self._bench_systems:
                team.tactics = systems
                team.tactics_familiarity = familiarity
                team._tactics_cache = None
            self._club_lineups, self._bench_systems = [], []

    def _run_game(self):
        """Runs the entire game simulation from period 1 through OT/shootout if necessary."""
        # Exact perf: prime deployment direction cache for this game
        # (see shift_engine.prime_team_directions); removed before
        # return. In-body (no wrapper frame): an extra stack frame
        # was observed to flip a watched-game deployment threshold.
        try:
            from shift_engine import prime_team_directions as _prime_dir
            _added_dir = _prime_dir(self)
        except Exception:
            _added_dir = None
        # The sheets as they were before puck drop. The game writes to them
        # as it is played, so this is what a discarded game goes back to.
        _stat_snap = []
        for _t in (self.home_team, self.away_team):
            for _pl in (getattr(_t, "roster", []) or []):
                _st = getattr(_pl, "stats", None)
                if _st is not None:
                    _stat_snap.append(
                        (_pl, dict(getattr(_st, "__dict__", {}) or {}),
                         getattr(_pl, "plus_minus", None),
                         getattr(_pl, "penalty_minutes", None)))
        self.stat_sheets_before = {
            id(_pl): _sheet for _pl, _sheet, _, _ in _stat_snap}
        if getattr(self, "record_stats", True):
            _stat_snap = None
        self._ppos_ensure()
        self.goalie_pulled = set()  # no carryover between games
        self._game_elapsed = 0.0  # shift clocks run on cumulative game time
        self._team_poss_time = {}  # team_name -> seconds of possession
        self._shift = {}
        self.shift_log = []
        self.player_toi = {}
        self.player_shifts = {}
        self._ot_4v4_until_whistle = False
        self._delayed_penalty = None
        self._init_canonical_instrumentation()
        # OT drama (ported from AdvancedGameSim 2026-10-04): the live levers
        # (pull aggression, OT matchup tilt, shootout edge) read this context.
        # Initialized here; the tilt is computed when OT starts.
        self._drama_ctx = None
        self._ot_tilt = 0.0
        try:
            from ot_drama import ot_context as _otc
            _league = getattr(self, "league", None)
            if _league is not None:
                self._drama_ctx = _otc(
                    self.home_team, self.away_team, league=_league,
                    atmosphere={"energy": getattr(self, "_crowd_energy", 50.0)},
                    is_playoff=bool(getattr(self, "is_playoff", False)))
        except Exception:
            pass
        self._log_event("Game Start!", "PERIOD_START")
        self._emit_pbp("game_start",
                       home_team=self.home_team.team_name,
                       away_team=self.away_team.team_name)
        _physicality.load_paybacks(self)   # owed since the last meeting
        # Premeditated line brawl: both teams knew this was coming before
        # the puck dropped. Two seconds in, gloves everywhere.
        if getattr(self, "_opening_brawl", None):
            try:
                self._run_brawl("the opening faceoff")
            except Exception:
                pass

        # Dressing-room talks (module 03): pre-game words move the
        # first-period momentum needle.
        try:
            self._apply_dressing_room_pregame()
        except Exception:
            pass

        for p in range(1, 4):
            self.period = p
            self.clock = 1200
            self._period_length = 1200
            self._emit_pbp("period_start", period=p)
            if p == 3:
                # Intermission talks (module 03): second-break words move
                # the third-period momentum needle.
                try:
                    self._apply_dressing_room_intermission()
                except Exception:
                    pass
                # The Maurice spot develops mid-game: a coach getting run out
                # of the building may send his guys out now.
                self._reevaluate_punishment_orders()
                # a perfect goalie through 40:00 is a broadcast storyline
                try:
                    if self.away_score == 0:
                        self._emit_pbp(
                            "milestone", kind="shutout_bid",
                            player=self._selected_goalie(self.home_team),
                            team=self.home_team.team_name)
                    if self.home_score == 0:
                        self._emit_pbp(
                            "milestone", kind="shutout_bid",
                            player=self._selected_goalie(self.away_team),
                            team=self.away_team.team_name)
                except Exception:
                    pass
            self._simulate_period()
            self._log_event(f"End of Period {self.period}. Score: {self.home_score}-{self.away_score}", "PERIOD_END")
            self._emit_pbp("period_end", period=p)
            if p in (1, 2):
                # Coaches who own the whiteboard adjust between periods.
                self._ai_tactics_intermission()

        self.went_to_overtime = False
        self.went_to_shootout = False
        if self.home_score == self.away_score:
            self.went_to_overtime = True
            self._handle_overtime()

        # Shootout only in regular season; playoffs use continuous sudden-death OT
        if self.home_score == self.away_score and not self.is_playoff:
            self.went_to_shootout = True
            self._handle_shootout()
        
        self._check_for_notable_performances()

        # General (non-hit) injuries: the shared injury_data decision
        # quick/bulk already roll post-game. GameSim never rolled it, so
        # watched injuries were hit-only: 6 types, mean 2.6 games vs the
        # NHL-grounded 8.0 MGL/injury (SIM TRUTH lane). Base rate is the
        # non-hit mechanism share (0.22/team-game); the hit path above
        # is scaled to its ~0.09 share, total ~0.31 like every engine.
        try:
            if self.record_stats:   # exhibitions sideline nobody
                import injury_data as _inj_gs
                for _team in (self.home_team, self.away_team):
                    _victim, _spec = _inj_gs.roll_general_injury(_team)
                    if _victim is not None and _spec is not None:
                        _inj_gs.apply_injury(_victim, _spec, team=_team)
                        self._log_event(
                            f"INJURY: {_victim.full_name} "
                            f"({_spec.get('type', 'injury')}, "
                            f"~{_victim.games_remaining_injured} games)",
                            "INJURY")
                        self.notable_events.append({
                            'player': _victim, 'event': 'Injury',
                            'details': f"{_spec.get('type')} "
                                       f"({_victim.games_remaining_injured} games)"})
        except Exception:
            pass

        # Games played: only dressed players get credit.
        # Healthy scratches (roster players not in lineup) do NOT get GP.
        # Skaters: credit from F1-F4 and D1-D3 slots.
        # Goalies: ONLY the goalie who actually played (faced shots) gets GP.
        # The backup (G2) dressing as backup does NOT get a GP.
        # Falls back to full roster only if lineup is empty (shouldn't happen
        # in normal app flow, but keeps standalone sims working).
        _dressed_skater_ids = set()
        for team in (self.home_team, self.away_team):
            lineup = getattr(team, 'lineup', None) or {}
            dressed = []
            goalie_played_ids = set()
            # First, find which goalies actually played (from game_stats)
            for stats in self.game_stats.values():
                p = stats.get('player')
                if p is None:
                    continue
                if getattr(getattr(p, 'primary_position', None), 'value', '') == 'G':
                    if stats.get('shots_against', 0) > 0 or stats.get('saves', 0) > 0:
                        goalie_played_ids.add(p.id)
            # Collect dressed skaters from F*/D* slots, and only the playing goalie
            for key, p in lineup.items():
                if p is None or isinstance(p, dict):
                    continue
                if not hasattr(p, 'id'):
                    continue
                # Skip goalie slots unless this goalie actually played
                if key.startswith('G'):
                    if p.id in goalie_played_ids:
                        dressed.append(p)
                    # Backup goalie (G2) who didn't play gets NO GP
                    continue
                # Only count F and D slots (skip PP/PK nested or other keys)
                if key.startswith('F') or key.startswith('D'):
                    dressed.append(p)
            # A backup who started need not be written in the lineup.
            dressed += [p for p in team.roster if p.id in goalie_played_ids]
            # Deduplicate (a player could theoretically appear twice)
            seen = set()
            dressed_unique = []
            for p in dressed:
                pid = id(p)
                if pid not in seen:
                    seen.add(pid)
                    dressed_unique.append(p)
            # Fallback: if no lineup set, use full roster (old behavior)
            players_to_credit = dressed_unique if dressed_unique else team.roster
            for _dp in players_to_credit:
                if getattr(getattr(_dp, 'primary_position', None),
                           'value', '') != 'G':
                    _dressed_skater_ids.add(getattr(_dp, 'id', None))
            for player in players_to_credit:
                try:
                    player.stats.games_played += 1
                except Exception:
                    pass
            # beta13 laneB: publish the GP-credited set so the playoff
            # fold credits playoff GP to exactly the dressed players
            # (it folded every roster player in game_stats, so
            # scratches/backup goalies banked playoff GP that the
            # reg-season stint snapshot then subtracted).
            _credited = getattr(self, "_gp_credited_ids", None)
            if not isinstance(_credited, set):
                _credited = self._gp_credited_ids = set()
            for _dp in players_to_credit:
                _credited.add(getattr(_dp, 'id', None))

        from game_classes import winning_goal
        _winner_id = winning_goal(getattr(self, "_goal_order", ()),
                                  self.home_score, self.away_score)
        # Flush per-game skater shots into season stats (goals/assists/PIM
        # are written live; shots were only in game_stats and never flushed).
        for stats in self.game_stats.values():
            player = stats.get('player')
            if player is None:
                continue
            try:
                if getattr(getattr(player, 'primary_position', None), 'value', '') == 'G':
                    continue
                player.stats.shots += stats.get('shots_on_goal', 0)
                # PP goals/assists were tracked per-game only and never
                # flushed: season PPG read 0 in watched games while the
                # team ledger had them (SIM TRUTH lane, 53/128 mismatch).
                player.stats.power_play_goals = int(
                    getattr(player.stats, 'power_play_goals', 0) or 0) \
                    + int(stats.get('power_play_goals', 0) or 0)
                player.stats.power_play_assists = int(
                    getattr(player.stats, 'power_play_assists', 0) or 0) \
                    + int(stats.get('power_play_assists', 0) or 0)
                player.stats.book_game_extras(
                    seconds=stats.get('time_on_ice'),
                    won=stats.get('faceoffs_won'),
                    lost=stats.get('faceoffs_lost'),
                    shorthanded=stats.get('short_handed_goals'),
                    empty_net=stats.get('empty_net_goals'),
                    winner=player.id == _winner_id)
            except Exception:
                pass

        # Flush plus/minus (tracked per-game above, previously dropped
        # at the whistle) + sync flat mirrors (PIM was written live to
        # stats.penalties_in_minutes; player.penalty_minutes never moved).
        try:
            from game_classes import sync_player_stat_mirrors as _sync_gs
            for _st_pm in self.game_stats.values():
                _pl_pm = _st_pm.get('player')
                if _pl_pm is None:
                    continue
                if getattr(getattr(_pl_pm, 'primary_position', None),
                           'value', '') == 'G':
                    continue
                _pl_pm.stats.plus_minus = int(
                    getattr(_pl_pm.stats, 'plus_minus', 0) or 0) \
                    + int(_st_pm.get('plus_minus', 0) or 0)
                _sync_gs(_pl_pm)
        except Exception as _pme_gs:
            print(f"GameSim plus/minus flush failed: {_pme_gs}")

        # Defensive record: the shared attribute-driven roll, so a watched
        # game produces the same statistical distribution as every other
        # sim path (shutdown defensemen need a season trail for the
        # potential evaluator, not just points).
        try:
            from game_classes import roll_defensive_game_stats as _rdg
            _seen_ids = set()
            for stats in self.game_stats.values():
                player = stats.get('player')
                if player is None:
                    continue
                try:
                    _pid = getattr(player, 'id', None)
                    if _pid in _seen_ids:
                        continue
                    _seen_ids.add(_pid)
                    if getattr(getattr(player, 'primary_position', None),
                               'value', '') == 'G':
                        continue
                    # Dressed only for the takeaways ROLL (followup):
                    # rolling every roster skater incl. scratches
                    # inflated hits to ~37/tg. Actual hits/blocks
                    # flush for every game_stats contributor (SIM
                    # TRUTH: dressed filter dropped mid-game lineup
                    # changes, 5/64 team-games mismatched).
                    _dressed = (not _dressed_skater_ids
                                or _pid in _dressed_skater_ids)
                    _h, _t, _b = _rdg(player) if _dressed else (0, 0, 0)
                    # SIM TRUTH lane: season hits/blocks were this
                    # separate re-roll, incoherent with the box score
                    # (player hits summed to team hits in 4/128
                    # team-games; blocks 17.9 vs actual 10.7/team).
                    # Flush the actual per-game ledger; only
                    # takeaways (not tracked live) keep the roll.
                    player.stats.hits += int(stats.get('hits', 0) or 0)
                    player.stats.takeaways += _t
                    player.stats.blocked_shots += int(
                        stats.get('blocked_shots_by', 0) or 0)
                except Exception:
                    continue
        except Exception:
            pass

        # Flush per-game goalie stats into season stats so saves / shots
        # against / goals against accumulate on every GameSim path.
        for stats in self.game_stats.values():
            player = stats.get('player')
            if player is None:
                continue
            try:
                if getattr(getattr(player, 'primary_position', None), 'value', '') != 'G':
                    continue
                player.stats.saves += stats.get('saves', 0)
                player.stats.shots_against += stats.get('shots_against', 0)
                player.stats.goals_against += stats.get('goals_against', 0)
                _toi = float(stats.get('time_on_ice', 0) or 0)
                player.stats.minutes_played = float(
                    getattr(player.stats, 'minutes_played', 0.0) or 0.0) \
                    + (_toi / 60.0 if _toi > 0 else
                       (65.0 if getattr(self, 'went_to_overtime', False)
                        else 60.0))
                # Recalculate SV% now that saves/shots_against changed
                player.stats._update_goalie_stats()
            except Exception:
                pass

        winner = self.home_team if self.home_score > self.away_score else self.away_team
        loser = self.away_team if self.home_score > self.away_score else self.home_team

        # Credit goalie wins/losses (only the goalies who played)
        home_ids = {p.id for p in self.home_team.roster}
        in_net = [r['player'].id in home_ids for r in self.game_stats.values()
                  if r.get('player') is not None
                  and (r.get('shots_against', 0) or r.get('saves', 0))]
        for stats in self.game_stats.values():
            player = stats.get('player')
            if player is None:
                continue
            try:
                if getattr(getattr(player, 'primary_position', None), 'value', '') != 'G':
                    continue
                # Only goalies who faced shots played in the game
                if stats.get('shots_against', 0) == 0 and stats.get('saves', 0) == 0:
                    continue
                # Determine if this goalie's team won
                is_home = player.id in home_ids
                goalie_won = (is_home and self.home_score > self.away_score) or \
                            (not is_home and self.away_score > self.home_score)
                goalie_lost = (is_home and self.home_score < self.away_score) or \
                             (not is_home and self.away_score < self.home_score)
                if goalie_won or goalie_lost:
                    from game_classes import (
                        record_goalie_decision as _rgd_gs,
                        sync_player_stat_mirrors as _sync_gs2)
                    _rgd_gs(player.stats, goalie_won,
                            went_ot=bool(getattr(
                                self, 'went_to_overtime', False)),
                            is_playoff=bool(getattr(
                                self, 'is_playoff', False)))
                    # A shutout is one man's: two goalies share none.
                    if not (stats.get('goals_against', 0) or 0) and \
                            not (self.away_score if is_home
                                 else self.home_score) and \
                            in_net.count(is_home) == 1:
                        player.stats.shutouts = int(getattr(
                            player.stats, 'shutouts', 0) or 0) + 1
                        stats['shutouts'] = 1
                    player.stats._update_goalie_stats()
                    _sync_gs2(player)
            except Exception:
                pass
        
        self._return_all_goalies()  # final whistle: nets are full again
        self._emit_pbp("game_end", winner=winner.team_name,
                       home_score=self.home_score, away_score=self.away_score)

        # -- Perfect mesh: feed finished-game lines into the form tracker
        # (moments -> streaks -> breakouts). Additive; touches no stat flow.
        try:
            from mesh_system import record_performance as _rec
            _is_po = bool(getattr(self, "is_playoff", False))
            for _stats in (self.game_stats.values()
                           if self.record_stats else ()):
                _pl = _stats.get('player')
                if _pl is None:
                    continue
                # Goalies: feed saves/shots-against so the last-10
                # performance ledger grades on save% (ported from
                # AdvancedGameSim 2026-10-04).
                _sv = _stats.get('saves', 0) or 0
                _ga = _stats.get('goals_against', 0) or 0
                _note = _rec(_pl, _stats.get('g', 0), _stats.get('a', 0),
                             is_playoff=_is_po,
                             saves=_sv, shots_against=_sv + _ga)
                if _note:
                    self.notable_events.append({'player': _pl, 'event': _note})
        except Exception:
            pass

        # -- Parity engine: feed the finished result into cross-game team
        # form (streaks carried across games) and the season table that
        # drives target-on-back / trap-game compression. Additive; never
        # touches stat flow.
        try:
            if self.record_stats and not self.preseason:
                import parity_engine as _pe2
                _pe2.record_result(
                    self.home_team, self.away_team,
                    self.home_score > self.away_score,
                    went_ot=self.period > 3)
        except Exception:
            pass

        # Final team-stat sync (xG for/against, faceoff %, possession):
        # _sync_final_team_stats existed but was never called, so team
        # xG/FO% read 0 forever (SIM TRUTH lane).
        try:
            self._sync_final_team_stats()
        except Exception:
            pass
        _physicality.settle_receipts(self)  # unpaid debts carry over
        self._emit_telemetry()

        # engine_contract: canonical stat keys/values on every line,
        # identical to spatial, before any preseason restore reverts
        # the season sheets the PIM diff reads.
        try:
            import engine_contract as _ec_sync
            _ec_sync.sync_canonical_stats(self, 'bulk')
        except Exception:
            pass
        # S2-1: mark that season stats were already flushed by this
        # engine (callers must use stats_from_events=False), or restore
        # the pre-game sheets for preseason / record_stats=False.
        if _stat_snap is not None:
            for _pl, _d, _pm, _pim in _stat_snap:
                try:
                    _st = getattr(_pl, "stats", None)
                    if _st is not None:
                        _st.__dict__.clear(); _st.__dict__.update(_d)
                    if _pm is not None:
                        _pl.plus_minus = _pm
                    if _pim is not None:
                        _pl.penalty_minutes = _pim
                except Exception:
                    pass
            self._season_stats_flushed = False
        else:
            self._season_stats_flushed = True

        try:
            from shift_engine import unprime_team_directions as _unprime_dir
            _unprime_dir(_added_dir)
        except Exception:
            pass
        return winner, loser, (self.home_score, self.away_score), self.game_log, self.notable_events

    def contract_report(self, events=None):
        """engine_contract invariant report for this game.  Bulk
        streams events to pbp_listeners only, so pass the captured
        stream to validate it; stats/score/TOI validate regardless."""
        import engine_contract as _ec
        _ec.sync_canonical_stats(self, 'bulk')
        return _ec.validate_game(self, 'bulk', events=events)

    def _sync_final_team_stats(self):
        """Copy sim-level accumulators into team_stats at the final whistle.

        Fixes: expected_goals_for/against (tracked in self.expected_goals
        but never copied), faceoff_win_percentage (computed but never
        stored), possession_time (never tracked per-team).
        """
        hn = self.home_team.team_name
        an = self.away_team.team_name
        for tn, opp in ((hn, an), (an, hn)):
            st = self.team_stats.get(tn)
            if not st:
                continue
            # xG: self.expected_goals[team] accumulates per-shot xG
            xg_for = self.expected_goals.get(tn, 0.0)
            xg_against = self.expected_goals.get(opp, 0.0)
            st['expected_goals_for'] = round(xg_for, 2)
            st['expected_goals_against'] = round(xg_against, 2)
            # Faceoff %: from won/lost counts
            won = st.get('faceoffs_won', 0)
            lost = st.get('faceoffs_lost', 0)
            total = won + lost
            st['faceoff_win_percentage'] = round(won / total * 100, 1) if total else 0.0
            # Possession time: per-team seconds tracked in the tick loop
            st['possession_time'] = round(self._team_poss_time.get(tn, 0.0), 1)
            # Canonical dwell (ledger v2, home-relative territorial
            # live seconds; away reads OZ/DZ swapped).  Legacy
            # zone_time_offensive/defensive stay raw handler credits.
            try:
                _dwell = self._canonical_dwell.decomposition()
                _is_home = tn == hn
                st['canonical_dwell_live_seconds'] = round(
                    _dwell["live_seconds"], 1)
                st['canonical_dwell_oz_seconds'] = round(
                    _dwell["seconds"]["OZ" if _is_home else "DZ"]
                    ["for" if _is_home else "against"]
                    + _dwell["seconds"]["OZ" if _is_home else "DZ"]
                    ["against" if _is_home else "for"]
                    + _dwell["seconds"]["OZ" if _is_home else "DZ"]
                    ["loose"], 1)
                st['canonical_dwell_nz_seconds'] = round(
                    sum(_dwell["seconds"]["NZ"][k] for k in
                        ("for", "against", "loose")), 1)
                st['canonical_dwell_dz_seconds'] = round(
                    _dwell["seconds"]["DZ" if _is_home else "OZ"]
                    ["for" if _is_home else "against"]
                    + _dwell["seconds"]["DZ" if _is_home else "OZ"]
                    ["against" if _is_home else "for"]
                    + _dwell["seconds"]["DZ" if _is_home else "OZ"]
                    ["loose"], 1)
            except Exception:
                pass

    def _emit_telemetry(self):
        """Append this game's stats to the local beta-telemetry log.

        Never raises: telemetry must not break the game. See telemetry.py.
        """
        try:
            from telemetry import log_game
            log_game(self)
        except Exception:
            pass
        # Module 04: persist per-game analytics records (never raises).
        try:
            self._persist_analytics()
        except Exception:
            pass
    
    def _apply_dressing_room_pregame(self):
        """Module 03: pre-game talks move the first-period momentum needle.

        Additive and safe: impact_system.nudge_momentum caps the swing.
        """
        try:
            _dr = importlib.import_module("dressing_room")
            _dr.apply_pregame_talks(self)
            _dr.apply_practice_edge(self)
        except Exception:
            pass

    def _apply_dressing_room_intermission(self):
        """Module 03: intermission talks move the third-period needle."""
        try:
            _dr = importlib.import_module("dressing_room")
            _dr.apply_intermission_talk(self)
        except Exception:
            pass

    def _ai_tactics_intermission(self):
        """Between periods, a coach in control may tweak his systems.

        Personality-gated (adaptability, style, score state), once per team
        per game. Changes apply mid-game with a soft familiarity hit and
        are announced on the broadcast feed.
        """
        try:
            import tactics as _tx
            pairs = ((self.home_team, self.home_score - self.away_score),
                     (self.away_team, self.away_score - self.home_score))
            for team, diff in pairs:
                tname = getattr(team, "team_name", "")
                if tname in self._tactics_tweaks:
                    continue
                tw = _tx.ai_intermission_adjustment(team, diff)
                if not tw:
                    continue
                self._tactics_tweaks.add(tname)
                self._bench_systems.append(
                    (team, dict(team.tactics),
                     getattr(team, "tactics_familiarity", 85)))
                _tx.set_team_system(team, tw["category"], tw["new_key"],
                                    mid_game=True)
                line = tw.get("line", "")
                if line:
                    self._log_event(line, "TACTICS")
                    try:
                        self._emit_pbp("tactics_change", team=tname, text=line)
                    except Exception:
                        pass
        except Exception:
            pass

    def simulate_game(self):
        """Compatibility wrapper for playoff_system.py.
        
        Calls run() and returns a dict with home_score/away_score,
        matching the interface playoff_system expects.
        """
        winner, loser, scores, game_log, notable_events = self.run()
        home_score, away_score = scores
        return {
            'home_score': home_score,
            'away_score': away_score,
            'winner': winner,
            'loser': loser,
            'game_log': game_log,
            'notable_events': notable_events,
            'micro_events': _micro_summary(self),
        }

    def _simulate_period(self):
        """
        Stage 2 Enhancement: Simulates a single 20-minute period with zone-based gameplay.
        """
        self._recover_intermission_fatigue()
        self._select_starting_lines()
        possession_team = self._resolve_faceoff(reason="period_start")
        self.possession_team = possession_team
        self.current_zone = Zone.NEUTRAL_ZONE
        self.zone_time = 0
        self._zone_time_credited = 0.0
        self.possession_time = 0

        while self.clock > 0:
            # High-fidelity: 1-second ticks for user-team games (visualizer
            # fidelity). Standard: 8-20s ticks for bulk sim speed.
            if getattr(self, "high_fidelity", False):
                time_elapsed = 1
            else:
                time_elapsed = random.randint(6, 16)  # followup: volume (att 34.6, SOG 23.6 -> NHL ~29.5/tg)
            tick_start_clock = self.clock
            self._last_tick_seconds = time_elapsed
            self.clock -= time_elapsed
            self._game_elapsed += time_elapsed
            self.zone_time += time_elapsed
            self.possession_time += time_elapsed
            _physicality.decay_heat(self, time_elapsed)
            _physicality.tick_receipts(self)
            # Tick-local log indices: used below to spread this tick's
            # elapsed game time across the events logged during the tick,
            # so sequential plays get distinct chronological timestamps.
            tick_log_start = len(self.game_log)
            tick_elog_start = len(self.event_log)
            # Live-PBP buffer scope: events emitted during this tick are
            # held until _spread_tick_timestamps stamps + flushes them.
            # Flush stragglers first (a previous tick that died mid-spread).
            if getattr(self, "_pbp_tick_buffer", None):
                self._flush_pbp_buffer()
            tick_pbp_start = len(self._pbp_tick_buffer)
            self._pbp_buffering = True

            # Sudden-death OT: stop the period as soon as someone scores
            if getattr(self, '_ot_sudden_death', False) and self._ot_start_score is not None:
                if (self.home_score, self.away_score) != self._ot_start_score:
                    self._log_event(
                        f"Sudden-death goal! Game over: "
                        f"{self.home_score}-{self.away_score}",
                        "GOAL",
                    )
                    break
            # Event cadence first (beta10 laneB parity): every decision
            # tuned per coarse 6-16s tick -- controversy, situational
            # AI, line changes -- must run on event ticks in HF too.
            # Running them per 1s tick made watched shifts ~8s shorter
            # (per-call change probability + never-reset line timer),
            # cutting watched shot volume vs coarse on identical
            # rosters/seeds. Continuous clocks (fatigue, penalties,
            # TOI) still integrate every second below.
            _resolve_event = True
            if getattr(self, "high_fidelity", False):
                self._event_accum = getattr(self, "_event_accum", 0) + time_elapsed
                if self._event_accum < getattr(self, "_next_event_in", 14):
                    _resolve_event = False
                else:
                    self._event_accum = 0
                    self._next_event_in = random.randint(6, 16)

            # -- Controversy engine (additive): uncalled incidents and
            #    pot-stirring. Internally gated to ~1 roll each per period.
            if _resolve_event:
                try:
                    from controversy_system import period_controversy_tick
                    period_controversy_tick(self)
                except Exception:
                    pass

            # Update fatigue and check for line changes
            self._update_fatigue(time_elapsed)
            self._update_penalties(time_elapsed)

            # Stage 9: Analyze situational context and make AI decisions
            if _resolve_event:
                self._analyze_situational_context()
            
            # Stage 10: Update ML predictions and learning
            # Every 5 minutes of game time, whatever the tick length.
            _ml_mark = (self.period, int(self.clock // 300))
            if _ml_mark != getattr(self, "_ml_mark", None):
                self._ml_mark = _ml_mark
                self._update_ml_predictions()

            # Determine what happens based on current zone and possession.
            # Event cadence (RED FLAG fix): zone events are tuned per
            # coarse 8-20s tick. High-fidelity 1s ticks must NOT resolve
            # a full event every second (~14x events -> 31-29 "scores"
            # in user games); accumulate to the same 8-20s cadence.
            # Fatigue/penalties/positions still update every 1s tick.
            # Pass4 sub-events: one coarse tick resolves k zone
            # sub-events (qa_struct4_laneA/PREREG.md). Clock/fatigue/
            # penalties/shift clocks stay per coarse tick; dwell is
            # attributed per sub-event (tick/k seconds, same total);
            # delayed-penalty whistle and empty-net flip are checked
            # per sub-event so play resumes inside the tick. At k=1
            # this is exactly the pass3 sequence. HF non-event ticks
            # resolve nothing and attribute the whole second.
            _k = self._refresh_sub_k() if _resolve_event else 1
            _sub_seconds = time_elapsed / _k
            event_outcome = None
            for _sub in range(_k):
                if (getattr(self, '_ot_sudden_death', False)
                        and self._ot_start_score is not None
                        and (self.home_score, self.away_score)
                        != self._ot_start_score):
                    break
                prev_possession = self.possession_team
                # Canonical dwell (ledger v2): this sub-event's
                # seconds belong to the pre-event territorial state
                # (possession-relative zone mapped to home-relative
                # DZ/NZ/OZ). Bulk whistles consume no clock, so all
                # tick time is live play.
                self._sample_canonical_dwell(_sub_seconds)
                if _resolve_event:
                    event_outcome = self._resolve_zone_based_event()

                # Rule 26: a delayed penalty is whistled the instant
                # the offending team touches the puck (or forced after
                # ~12 game-seconds as a safety). This MUST run before
                # the empty-net check: the touch that ends the delay
                # kills the play, so the offending team can never
                # score into the vacated net on that touch.
                dp = getattr(self, "_delayed_penalty", None)
                if dp is not None:
                    dp["ticks"] = dp.get("ticks", 0) + 1
                    dp["seconds"] = dp.get("seconds", 0) + _sub_seconds
                    if (self.possession_team == dp["team"]
                            or dp["seconds"] >= dp.get("cap_seconds", 12)):
                        self._delayed_penalty = None
                        self._whistle_penalty(dp["player"], dp["team"],
                                              *dp["infraction"])

                # Empty net: a live-play turnover to the other team is
                # an empty-net chance (whistles return the goalie, so
                # a pulled goalie here means live play).
                if (self.possession_team is not None
                        and self.possession_team != prev_possession):
                    self._maybe_empty_net_goal(self.possession_team)

            # Late-game: trailing teams pull the goalie on the fly with
            # offensive-zone possession.
            self._maybe_pull_goalies()

            # Shift engine: each team's units change on their own stamina-gated
            # shift clocks, before positions publish, so the emitted on-ice
            # units always match the carrier's unit.
            # Refresh units when the shift engine changed a line OR the
            # strength state moved under the dressed unit (penalty
            # booked/expired, goalie pull/return): home_on_ice was only
            # refreshed at period start/goals/pulls, so the stream could
            # dress 6v4 long after the whistle. Caller also ignored
            # _should_change_lines' return entirely.
            _changed = self._should_change_lines() if _resolve_event else False
            if (_changed or self._unit_mismatch()) and not getattr(
                    self, "_no_unit_refresh", False):
                self._select_starting_lines()
            self._check_unit_sizes()

            # Positional safety net: flush any un-emitted movement (throttled)
            try:
                self._emit_skate()
            except Exception:
                pass

            # EHM-style clock realism: spread this tick's elapsed time over
            # its events so the PBP feed never shows a burst of plays all
            # stamped with the exact same second.
            self._spread_tick_timestamps(tick_start_clock, time_elapsed,
                                         tick_log_start, tick_elog_start,
                                         tick_pbp_start)
            # Single source of truth (2026-10-04): emit positions every tick,
            # even if no one moved. The visualizer must never fall back to its
            # own tactical engine due to sim silence -- holding formation is
            # a valid position, not missing data.
            self._emit_skate(force=True)

        # Rule 26: a delayed call can't survive the horn -- force the
        # whistle at the period boundary.
        dp = getattr(self, "_delayed_penalty", None)
        if dp is not None:
            self._delayed_penalty = None
            self._whistle_penalty(dp["player"], dp["team"], *dp["infraction"])

    # Per-tick background penalty probability. Tuned so total penalties
    # (background + hit-path + defensive-play triggers) land near the NHL
    # average of ~6.5 per game. See _call_background_penalty.
    # Slice C (2026-12-23): 0.016 -> 0.013. PP opportunities ran
    # 3.63/team (NHL ~3.1); fewer, better power plays is half the
    # PP% fix (the other half is PP chance quality, see
    # scoring_balance.PP_CONTEST_MULT).
    # Beta8 parity (2026-12-26): measured PPO was 2.73/team in both
    # GameSim fidelities vs 2.93 bulk / 3.03 AdvGS on paired rosters.
    # A small raise in background calls moves opportunity rate, not PP conversion.
    BACKGROUND_PENALTY_PROB = 0.0096  # scaled for 6-16s cadence

    def _resolve_zone_based_event(self):
        """
        Stage 2: Resolve events based on current zone and possession state.
        """
        if not self.possession_team:
            return self._resolve_loose_puck_battle()

        attacking_team = self.possession_team
        defending_team = self.away_team if attacking_team is self.home_team else self.home_team

        # Background obstruction penalties: hooking/holding/interference away
        # from the puck happen all game in real hockey, not just on hits.
        # Discipline rate channel (SIM TRUTH lane): the background call
        # rate was fixed, so a discipline-20 roster and a discipline-95
        # roster took identical penalties (2.67 vs 2.63 PPO/team) --
        # discipline only picked the culprit. Scale by on-ice mean
        # discipline, centered on the measured league mean (73.3) so
        # the league penalty level is preserved.
        _bg_prob = (self.BACKGROUND_PENALTY_PROB
                    * self.BACKGROUND_PENALTY_MULT)
        try:
            _onice = [p for t in (attacking_team, defending_team)
                      for p in self._get_on_ice(t)
                      if p.primary_position != PlayerPosition.GOALIE]
            if _onice:
                _mean_disc = sum(float(getattr(p, 'discipline', 73) or 73)
                                 for p in _onice) / len(_onice)
                _bg_prob *= max(0.45, min(1.9,
                                          1.0 + (73.3 - _mean_disc) * 0.016))
        except Exception:
            pass
        import game_intensity
        _bg_prob *= game_intensity.whistles(self)
        if random.random() < self._sub_hazard(_bg_prob):
            return self._call_background_penalty(attacking_team, defending_team)

        # Pass5 regroup episode sub-events (NZ): phase 1 is the
        # regroup itself; the entry attempt runs as a normal NZ
        # sub-event with the regroup profile (see NZ play / entry
        # handlers). Background penalty above already applied.
        if self.current_zone == Zone.NEUTRAL_ZONE:
            _ep = self._active_regroup_episode(attacking_team)
            if _ep is not None and _ep.get("phase") == "regroup":
                _out = self._resolve_regroup_sub_event(
                    attacking_team, defending_team)
                # Pass9 B3 mode>=1: recycle chain -- the regroup
                # pass and its entry attempt are one continuous
                # NZ transit (spatial), not two NZ dwell credits.
                if (int(getattr(self, "NZ_TRANSIT_CHAIN", 0) or 0)
                        >= 1
                        and self.possession_team is attacking_team
                        and self.current_zone
                        == Zone.NEUTRAL_ZONE
                        and getattr(self, "_regroup_episode", None)
                        is not None
                        and self._regroup_episode.get("phase")
                        == "entry"):
                    self._nz_chain_count = getattr(
                        self, "_nz_chain_count", 0) + 1
                    return self._resolve_neutral_zone_play(
                        attacking_team, defending_team)
                return _out
            return self._resolve_neutral_zone_play(attacking_team, defending_team)
        elif self.current_zone == Zone.OFFENSIVE_ZONE:
            outcome = self._resolve_offensive_zone_play(
                attacking_team, defending_team)
            # Pass3 regroup coarsening: spatial entries include
            # OZ-exit -> regroup -> re-entry crossings inside one
            # possession episode.  Bulk ZONE_EXIT (keep-in failed,
            # possession retained, puck in NZ) used to burn a whole
            # 6-16s coarse tick in NZ before the re-entry attempt,
            # deleting those crossings from the coarsening.  Chain the
            # re-entry attempt inside the same tick (bounded depth 1,
            # existing entry handlers/events only -- no allocation).
            if (outcome == "ZONE_EXIT"
                    and self.possession_team is attacking_team
                    and self.current_zone == Zone.NEUTRAL_ZONE):
                # Pass5: the exit starts a regroup episode resolved
                # over the next sub-event(s) (NZ dwell attributed,
                # controlled-biased re-entry). At the depth cap or
                # with episodes off, the pass3 same-sub-event chain
                # stands exactly as shipped.
                if self._start_regroup_episode(attacking_team,
                                               "keep_in_exit"):
                    return "ZONE_EXIT_REGROUP"
                if self.REGROUP_REENTRY_CHAIN:
                    return self._resolve_neutral_zone_play(
                        attacking_team, defending_team)
            return self._maybe_nz_transit_chain(
                outcome, attacking_team, defending_team)
        else:  # DEFENSIVE_ZONE
            outcome = self._resolve_defensive_zone_play(
                attacking_team, defending_team)
            return self._maybe_nz_transit_chain(
                outcome, attacking_team, defending_team)

    def _maybe_nz_transit_chain(self, outcome, attacking_team,
                                defending_team):
        """Pass9 NZ transit chain (qa_struct9_laneB/PREREG B3,
        amendment 1). Mode 2 only here: breakout/clear chain
        (strong probe; mode 1 regroup chain lives in the NZ
        branch). Only with possession retained in the NZ and
        no live regroup episode. Default 0/1 = legacy exact
        on this path."""
        mode = int(getattr(self, "NZ_TRANSIT_CHAIN", 0) or 0)
        if mode < 2:
            return outcome
        allowed = ("BREAKOUT", "ZONE_CLEAR")
        if outcome not in allowed:
            return outcome
        poss = getattr(self, "possession_team", None)
        if poss is None or self.current_zone != Zone.NEUTRAL_ZONE:
            return outcome
        if getattr(self, "_regroup_episode", None) is not None:
            return outcome
        other = (self.away_team if poss is self.home_team
                 else self.home_team)
        self._nz_chain_count = getattr(
            self, "_nz_chain_count", 0) + 1
        return self._resolve_neutral_zone_play(poss, other)

    def _resolve_neutral_zone_play(self, attacking_team, defending_team):
        """
        Stage 4 Enhancement: Handle play in the neutral zone with physical checking and defensive systems.
        """
        attacking_skaters = [p for p in self._get_on_ice(attacking_team) if p.primary_position != PlayerPosition.GOALIE]
        defending_skaters = [p for p in self._get_on_ice(defending_team) if p.primary_position != PlayerPosition.GOALIE]
        
        if not attacking_skaters:
            return self._turnover_possession(defending_team)
        
        puck_carrier = random.choice(attacking_skaters)
        self.possession_player = puck_carrier
        
        # Apply defensive system effects (Stage 4)
        if self.current_defensive_system == DefensiveSystem.NEUTRAL_ZONE_TRAP:
            # Neutral zone trap increases chance of turnover
            if random.random() < self._sub_hazard(0.25):  # trap jump
                # the trap's middle-layer forward jumps the lane -- nearest
                # defender, not a random one across the ice
                defender, _ = self._nearest_defender(
                    puck_carrier, defending_skaters)
                if defender is None:
                    defender = random.choice(defending_skaters)
                if self._attempt_defensive_play(defender, puck_carrier, DefensiveAction.PASS_INTERCEPTION):
                    return self._resolve_turnover(puck_carrier, defender, TurnoverType.INTERCEPTION)
        
        # Check for physical play in neutral zone (Stage 4)
        hit_outcome = self._maybe_throw_hit(defending_team, attacking_team, puck_carrier, 0.35)
        if hit_outcome is not None:
            return hit_outcome
        
        # Apply fatigue effects
        fatigue_factor = self._energy_mult(puck_carrier)

        # Regroup: move the puck with a pass before the entry attempt
        if random.random() < self._sub_hazard(0.35):
            self.puck_pos = self._ppos_get(puck_carrier)[:]
            self._shape_positions(attacking_team, self.puck_pos)
            res = self._attempt_pass(puck_carrier, attacking_team, defending_team,
                                     kind="regroup")
            if res is not None and self.possession_team != attacking_team:
                return "Turnover", defending_team
            puck_carrier = getattr(self, "possession_player", None) or puck_carrier

        # Decide on zone entry attempt
        entry_type = self._determine_zone_entry_type(puck_carrier, defending_skaters, fatigue_factor)
        
        try:
            from momentum import observe as _mom_observe3
            if entry_type in (ZoneEntryType.CONTROLLED_CARRY, ZoneEntryType.PASS_IN):
                _mom_observe3(self, "oz_entry", attacking_team)
        except Exception:
            pass
        _ep_before = getattr(self, "_regroup_episode", None)
        _regroup_entry = (
            _ep_before is not None
            and _ep_before.get("phase") == "entry"
            and _ep_before.get("team") is attacking_team)
        if entry_type == ZoneEntryType.CONTROLLED_CARRY:
            _out = self._attempt_controlled_entry(puck_carrier, attacking_team, defending_team)
        elif entry_type == ZoneEntryType.DUMP_IN:
            _out = self._attempt_dump_in(puck_carrier, attacking_team, defending_team)
        elif entry_type == ZoneEntryType.PASS_IN:
            _out = self._attempt_pass_entry(puck_carrier, attacking_team, defending_team)
        else:  # CHIP_IN
            _out = self._attempt_chip_in(puck_carrier, attacking_team, defending_team)
        if _regroup_entry:
            # Episode consumed by the entry attempt. A successful
            # re-entry keeps the depth on record for this possession
            # episode (next exit deepens it); a flip ends it.
            if self.possession_team is attacking_team and \
                    self.current_zone == Zone.OFFENSIVE_ZONE:
                self._regroup_count(
                    "regroup_entries_controlled"
                    if entry_type in (ZoneEntryType.CONTROLLED_CARRY,
                                      ZoneEntryType.PASS_IN)
                    else "regroup_entries_dump")
                # A whistle/clear inside the entry handler may have
                # already ended the episode; only a still-live
                # episode keeps its depth on record.
                if getattr(self, "_regroup_episode", None) is _ep_before:
                    self._regroup_episode = dict(
                        _ep_before, phase="in_zone")
            else:
                if self.possession_team is not attacking_team:
                    self._regroup_count("regroup_turnovers")
                if getattr(self, "_regroup_episode", None) is _ep_before:
                    self._regroup_episode = None
        return _out


    def _resolve_defensive_zone_play(self, attacking_team, defending_team):
        """Handle play in the defensive zone - breakouts, clears."""
        # Note: attacking_team has possession but is in their defensive zone
        defending_skaters = [p for p in self._get_on_ice(defending_team) if p.primary_position != PlayerPosition.GOALIE]
        
        # Update zone time stats
        self._update_zone_time_stats(defending_team, attacking_team)  # Flip for defensive zone

        # The forechecking unit stays alive -- without this all five
        # hunters stand frozen while the breakout develops.
        self._defense_tick(defending_team, mode="forecheck")

        # Attempt breakout
        return self._attempt_breakout(attacking_team, defending_team)

    def _determine_zone_entry_type(self, puck_carrier, defenders, fatigue_factor):
        """Determine how the player will attempt to enter the zone."""
        skill_factor = (puck_carrier.skating + puck_carrier.puck_handling + puck_carrier.hockey_iq) / 3
        skill_factor *= fatigue_factor
        
        # Pressure from defenders.  Pass3 units fix: skill_factor is a
        # per-attribute mean (~78 for an equal fixture, fatigue-scaled);
        # the legacy pressure added 5*len(defenders) to the best
        # defender's per-attribute mean (~103 at 5v5), so equal teams
        # ALWAYS took the dump-heavy branch -- a units bug, not hockey.
        # Like-for-like: best gap defender mean, fatigue-symmetric,
        # manpower explicit (each extra/missing defender shifts the
        # gap by 4 attribute points).  Equal matchup -> middle branch.
        best_defender = max(defenders, key=lambda p: p.checking + p.defensive_awareness) if defenders else None
        if self.ENTRY_PRESSURE_LIKE_UNITS:
            pressure = 0.0
            if best_defender:
                pressure = ((best_defender.checking
                             + best_defender.defensive_awareness) / 2
                            * self._energy_mult(best_defender))
            pressure += (len(defenders) - 5) * 4.0
            middle_floor = pressure - 5.0
        else:  # legacy arm, Jacobian A/B only
            pressure = len(defenders) * 5
            if best_defender:
                pressure += (best_defender.checking + best_defender.defensive_awareness) / 2
            middle_floor = pressure

        # Weights based on skill and pressure (weights unchanged pass3)
        if skill_factor > pressure + 10:
            weights = {
                ZoneEntryType.CONTROLLED_CARRY: 0.6,
                ZoneEntryType.PASS_IN: 0.25,
                ZoneEntryType.CHIP_IN: 0.1,
                ZoneEntryType.DUMP_IN: 0.05
            }
        elif skill_factor > middle_floor:
            weights = {
                ZoneEntryType.CONTROLLED_CARRY: 0.4,
                ZoneEntryType.PASS_IN: 0.3,
                ZoneEntryType.CHIP_IN: 0.2,
                ZoneEntryType.DUMP_IN: 0.1
            }
        else:
            weights = {
                ZoneEntryType.CONTROLLED_CARRY: 0.2,
                ZoneEntryType.PASS_IN: 0.2,
                ZoneEntryType.CHIP_IN: 0.3,
                ZoneEntryType.DUMP_IN: 0.3
            }

        # Archetype tendency: puck-movers and skilled carriers try to beat
        # defenders one-on-one; grinders and defensive types dump it in.
        try:
            weights[ZoneEntryType.CONTROLLED_CARRY] *= self._tendency(puck_carrier, "carry")
            # Playmakers/PMD pass it in; grinders/shutdown D dump & chase.
            weights[ZoneEntryType.PASS_IN] *= self._tendency(puck_carrier, "pass")
            weights[ZoneEntryType.DUMP_IN] *= self._tendency(puck_carrier, "dump")
            weights[ZoneEntryType.CHIP_IN] *= (
                self._tendency(puck_carrier, "dump") ** 0.5)
        except Exception:
            pass

        # Pass5 regroup profile: a set unit tagging up after a
        # regroup attacks with control (carry/pass); dumping it back
        # in is the exception, not the default rush mix.
        _ep = getattr(self, "_regroup_episode", None)
        if (_ep is not None and _ep.get("phase") == "entry"
                and self.REGROUP_EPISODES):
            weights[ZoneEntryType.CONTROLLED_CARRY] *= \
                self.REGROUP_CONTROLLED_WEIGHT
            weights[ZoneEntryType.PASS_IN] *= \
                self.REGROUP_CONTROLLED_WEIGHT
            weights[ZoneEntryType.DUMP_IN] *= self.REGROUP_DUMP_WEIGHT
            weights[ZoneEntryType.CHIP_IN] *= self.REGROUP_DUMP_WEIGHT

        # Traits: Speedsters and Danglers attempt more controlled entries
        try:
            weights[ZoneEntryType.CONTROLLED_CARRY] *= self._trait(puck_carrier, "zone_entry_mult")
            weights[ZoneEntryType.CONTROLLED_CARRY] *= self._trait(puck_carrier, "controlled_entry_mult")
            weights[ZoneEntryType.CONTROLLED_CARRY] *= self._trait(puck_carrier, "transition_mult")
        except Exception:
            pass

        return self._weighted_random_choice(weights)

    @staticmethod
    def _battle_roll(skill, center, noise, damp=0.26):
        """Roll a possession battle without attribute-gap compounding.

        Beta8 factor parity found the old form -- sums of two or three
        1-100 attributes against +/-6..15 noise, repeated at entry,
        breakout, clear, cycle, pass and faceoff gates -- turned a
        uniform +8 roster edge into near-deterministic possession
        (coarse SOG 53.3-17.5; bulk/quick scoring response only ~+0.88
        GPG).  Compressing each skill's deviation from its league-mean
        centre preserves the ordering and the mean battle at equal
        talent, while one gate no longer decides the whole shift.
        Situational bonuses (manpower, score state, chip placement)
        are added by callers after this roll and keep their size.
        Beta10 laneB: damp 0.40/0.45/0.55 -> 0.32/0.36/0.45. Factor
        arms still showed possession monopoly shape (talent+8 SOG
        +17/-7, injured-top3 opponent SOG +10) even where the goal
        margin was defensible; talent should carry more through
        chance quality/conversion than through shot-count monopoly.
        Gate skill means measured near centres (qa_beta10_laneB
        diag_gates), so this is a slope change, not a level retune.
        Beta11 laneB: 0.32/0.36/0.45 -> 0.22/0.26/0.38. Beta10's step
        barely moved the monopoly (talent+8 SOG +15.4/-8.9, margin
        +2.17/-0.89 vs bulk +0.88/-0.29): a uniform +8 roster edge
        is +24 on a 3-attribute gate sum, and 0.32 damp still left a
        +7.7 roll gap vs +/-10 noise (~82% gate win), compounded at
        entry/cycle/clear/breakout/pass gates. 0.22 leaves +5.3
        (~74%); talent still separates through shooter choice,
        finishing ceilings and goalie quality, not shot monopoly.
        """
        return (float(center)
                + (float(skill) - float(center)) * float(damp)
                + random.randint(-int(noise), int(noise)))

    @staticmethod
    def _battle_margin(att_skill, def_skill, noise, damp,
                       intercept=0.0, bonus=0.0):
        """Pairwise battle margin: compressed gap + gate intercept.

        Beta11 laneB iter2: cutting _battle_roll damp alone
        (0.32 -> 0.22) RAISED GameSim level +0.41 GPG/t coarse
        (same-population A/B n=128: 2.707 -> 3.121, SOG 29.3 ->
        32.4). The gates are not centred battles: the entry carrier
        (fatigue-scaled skill sum, mean ~204) faces the BEST
        defender (mean ~258), a typical gap of -54, so compressing
        each deviation toward the centre moved the uphill side
        toward 50% and tripled controlled-entry success. Slope
        compression must pivot around the gate's typical gap, not
        around zero: margin = intercept + (att-def)*damp + noise,
        with intercept = typical_gap*(damp_old-damp_new) (+ old
        centre/bonus offsets), preserving the mean margin at the
        measured typical gap (qa_beta11_laneB/diag_gates2.py)
        while a uniform +8 talent edge moves the margin by
        24*0.22=5.3 instead of 24*0.32=7.7 per 3-attribute gate.
        Noise is the same two uniform draws the paired rolls used.
        """
        return (float(intercept) + float(bonus)
                + (float(att_skill) - float(def_skill)) * float(damp)
                + random.randint(-int(noise), int(noise))
                - random.randint(-int(noise), int(noise)))

    def _attempt_controlled_entry(self, puck_carrier, attacking_team, defending_team):
        """Attempt a controlled zone entry."""
        # Offside: mistimed rush gets whistled down (~NHL rate).
        # Per-time hazard: carry attempts multiply with sub-events,
        # offsides per game must not (pass4 bundle).
        _offside_p = 0.120
        _ep = getattr(self, "_regroup_episode", None)
        if (_ep is not None and _ep.get("phase") == "entry"
                and self.REGROUP_EPISODES):
            # Pass5b: regroup carrier waits for the tag-up; offside
            # risk per attempt is lower than a rush at speed.
            _offside_p *= self.REGROUP_OFFSIDE_MULT
        if random.random() < self._sub_hazard(_offside_p):
            return self._call_offside(puck_carrier, attacking_team)

        defenders = [p for p in self._get_on_ice(defending_team) if p.primary_position != PlayerPosition.GOALIE]

        if not defenders:
            return self._successful_zone_entry(puck_carrier, attacking_team, ZoneEntryType.CONTROLLED_CARRY)
        
        # Best defender attempts to stop entry
        best_defender = max(defenders, key=lambda p: p.checking + p.defensive_awareness + p.anticipation)
        
        # Skill battle
        fatigue_factor = self._energy_mult(puck_carrier)
        carrier_skill = (puck_carrier.skating + puck_carrier.deking + puck_carrier.puck_handling) * fatigue_factor
        # Traits: Danglers deke through, Speedsters blow by
        carrier_skill *= self._trait(puck_carrier, "deke_success_mult")
        carrier_skill *= self._trait(puck_carrier, "zone_entry_mult")
        # Beta13 laneB: fatigue-symmetric -- the carrier was energy-
        # scaled, the best defender was not. Intercept pivoted
        # -5.4 -> -11.1 for the typical defender skill (~258 x ~0.90
        # energy mult) so the baseline entry rate is preserved.
        defender_skill = (best_defender.checking + best_defender.defensive_awareness + best_defender.anticipation) * self._energy_mult(best_defender)
        
        _entry_bonus = 0.0
        # Manpower: a 5v4 (or 5v3) carrier has far more room at the blue line
        try:
            att_n = len([p for p in self._get_on_ice(attacking_team)
                         if p.primary_position != PlayerPosition.GOALIE])
            def_n = len([p for p in self._get_on_ice(defending_team)
                         if p.primary_position != PlayerPosition.GOALIE])
            # Slice C: 8 -> 16/man. A 5v4 entry against a passive
            # kill is the highest-success entry in hockey; PP
            # possession share was starving PP shot volume.
            _entry_bonus += max(0, att_n - def_n) * 16
        except Exception:
            pass
        # Score-state entry pressure (Slice C): the OZ volume gate
        # alone is possession-diluted in GameSim -- trailing teams
        # also force entries, leading teams concede the blue line
        # and shell. Same shared score-state decision, possession
        # channel (AdvGS possession is a coin flip, so its volume
        # gate already carries the full effect).
        try:
            import scoring_balance as _sbal_entry
            _ediff = ((self.home_score - self.away_score)
                      if attacking_team is self.home_team
                      else (self.away_score - self.home_score))
            _emult = _sbal_entry.score_state_volume_mult(
                getattr(self, 'period', 1), getattr(self, 'clock', 1200),
                _ediff)
            _entry_bonus += ((_emult ** GAMESIM_SS_EXP) - 1.0) * 30.0
        except Exception:
            pass
        # Trait: Shutdown defenders are harder to beat on entries
        defender_skill *= self._trait(best_defender, "takeaway_mult")
        defender_skill *= self._trait(best_defender, "defensive_stops_mult")
        # Pass3: intercept -13 gave ~6% carry success at equal
        # skill/fatigue/manpower (margin noise-diff sd ~8.2) -- the
        # pivot preserved a legacy baseline, not a blue-line battle.
        # CARRY_ENTRY_INTERCEPT is the Jacobian-measured lever
        # (qa_struct3_laneA/PREREG.md); manpower/score bonus rides on top.
        _entry_bonus += _ce.margin(_ce.entry_factor(
            self, puck_carrier, best_defender, attacking_team,
            defending_team), 10)
        if self._battle_margin(
                carrier_skill, defender_skill, 10, 0.22,
                intercept=(self.CARRY_ENTRY_INTERCEPT
                           + self._regroup_entry_bonus()),
                bonus=_entry_bonus) > 0:
            return self._successful_zone_entry(puck_carrier, attacking_team, ZoneEntryType.CONTROLLED_CARRY)
        else:
            # Stopped at the line: no crossing, no canonical entry.
            self._record_failed_entry_attempt(attacking_team)
            self._log_event(f"{best_defender.full_name} forces turnover at the blue line!", "TURNOVER")
            return self._turnover_possession(defending_team)

    def _attempt_dump_in(self, puck_carrier, attacking_team, defending_team):
        """Attempt a dump-in zone entry."""
        self._log_event(f"{puck_carrier.full_name} dumps the puck in deep", "DUMP_IN")
        
        # Update stats
        self.game_stats[puck_carrier.id]['dump_ins'] += 1
        self.team_stats[attacking_team.team_name]['dump_ins'] += 1
        # Canonical entry: sent in uncontrolled; retrieval success
        # does not gate the count (ledger v2).
        self._record_canonical_entry(attacking_team, "dump_in",
                                     player=puck_carrier)
        
        # Enter offensive zone
        self.current_zone = Zone.OFFENSIVE_ZONE
        self.zone_time = 0
        self._zone_time_credited = 0.0
        
        # Determine who recovers the puck
        attacking_forecheckers = self._get_forecheckers(attacking_team)
        defending_dmen = [p for p in self._get_on_ice(defending_team) 
                         if p.primary_position in DEFENSEMEN_POSITIONS]
        
        if attacking_forecheckers and defending_dmen:
            best_attacker = max(attacking_forecheckers, key=lambda p: p.skating + p.anticipation)
            best_defender = max(defending_dmen, key=lambda p: p.defensive_awareness + p.anticipation)
            
            # Beta13 laneB gate-gradient: dump recovery was the
            # steepest gate (talent+8 win .706 vs .432, n=96 paired).
            # A dump-in is structure + bounce luck (F1/F2 timing, D
            # pair + centre support, boards), not a best-vs-best
            # duel: slope compressed, noise widened, intercept
            # pivoted to hold the baseline win rate, fatigue read
            # on both sides (forecheckers tire).
            if self._battle_margin(
                    (best_attacker.skating + best_attacker.anticipation)
                    * self._energy_mult(best_attacker),
                    (best_defender.defensive_awareness
                     + best_defender.anticipation)
                    * self._energy_mult(best_defender),
                    12, 0.10, intercept=-1.6,
                    bonus=-_ce.margin(self._goalie_puck_edge(
                        defending_team, attacking_team, best_attacker),
                        12)) > 0:
                self.possession_team = attacking_team
                self.possession_player = best_attacker
                self._touch_book(attacking_team, best_attacker)
                self._log_event(f"{best_attacker.full_name} wins the puck battle", "PUCK_RECOVERY")
                self.game_stats[best_attacker.id]['puck_battles_won'] += 1
            else:
                self.possession_team = defending_team
                self.possession_player = best_defender
                self._touch_book(defending_team, best_defender)
                self._log_event(f"{best_defender.full_name} clears the puck", "ZONE_CLEAR")
                self.game_stats[best_defender.id]['puck_battles_won'] += 1
                # Forechecker finishes his check while the D retrieves the puck
                self._maybe_throw_hit(attacking_team, defending_team, best_defender, 0.40)
                return self._zone_clear(defending_team)

    def _goalie_puck_edge(self, defending_team, attacking_team, forechecker):
        """A goalie who handles the puck beats the forecheck to a dump."""
        goalie = next((p for p in self._get_on_ice(defending_team)
                       if p.primary_position == PlayerPosition.GOALIE), None)
        if goalie is None:
            return 1.0
        # Trait: a Puck Handler kills dump-ins and starts the breakout.
        return (_ce.goalie_puck_factor(self, goalie, forechecker,
                                       defending_team, attacking_team)
                * (1.0 + self._trait(goalie, "dump_in_negation", 0.0))
                * self._trait(goalie, "breakout_pass_mult"))

    def _get_forecheckers(self, team):
        """Get players who would forecheck on a dump-in."""
        forwards = [p for p in self._get_on_ice(team) 
                   if p.primary_position in [PlayerPosition.LEFT_WING, PlayerPosition.CENTER, PlayerPosition.RIGHT_WING]]
        return forwards[:2]  # First 2 forwards forecheck

    # -- Fatigue unification (2026-12-23): ONE pool, ONE curve ----------
    # condition_system.game_energy on the player is the only per-game
    # energy state, shared with AdvGS. self.player_fatigue is a
    # write-through mirror for legacy readers (main.py box score,
    # attribute_composites, goalie_pull, impact_system) -- every write
    # goes through _set_energy so the mirror can never diverge.
    def _set_energy(self, player, value):
        try:
            _sync = self.__dict__.get("_sync_energy_fn")
            if _sync is None:
                from condition_system import sync_game_energy as _sync
                self.__dict__["_sync_energy_fn"] = _sync
            _sync(player, value)
            value = float(getattr(player, "game_energy", value))
        except Exception:
            value = max(0.0, min(100.0, float(value)))
        if getattr(player, "id", None) is not None:
            self.player_fatigue[player.id] = value
        return value

    def _energy_mult(self, player):
        """Shared fatigue performance curve (condition_system)."""
        try:
            # condition_system.energy_performance_mult, with the part that
            # can't change during a game worked out once.
            tires = self.__dict__.setdefault("_tires", {})
            pid = player.id
            rate = tires.get(pid)
            if rate is None:
                from condition_system import fatigue_resistance
                rate = tires[pid] = 70.0 / max(30.0,
                                               fatigue_resistance(player))
            e = max(0.0, min(100.0, float(player.game_energy)))
            return max(0.5, 1.0 - 0.5 * ((100.0 - e) / 100.0) * rate)
        except Exception:
            e = self.player_fatigue.get(getattr(player, "id", None), 100)
            return 0.5 + 0.5 * (e / 100.0)

    def _unit_energy_mult(self, skaters):
        """Mean energy multiplier of an on-ice unit (beta13 laneB:
        fatigue-symmetric battle gates)."""
        if not skaters:
            return 1.0
        return (sum(self._energy_mult(p) for p in skaters)
                / len(skaters))

    def _update_fatigue(self, time_elapsed):
        """
        Drain on-ice skaters / recover benched skaters on the shared
        condition_system pool (same decisions AdvGS applies per shift;
        this engine applies them per tick with its live zone factor).
        TOI accumulates for on-ice players.

        Bench recovery is real here as of the 2026-12-23 unification:
        the old docstring promised it but the code never delivered --
        energy drained monotonically to the intermission reset, so
        regulars skated most of the game near empty while AdvGS legs
        recovered on the bench. Same legs, same pool, same recovery.

        Beta9 perf (exact): drain/bench rates are pure functions of
        static attributes (stamina/endurance/durability) plus pk/pp/
        zone flags, so the exact float is cached per player per game;
        pk/pp flags are computed once per team per tick instead of
        per skater; energy get/set inlines condition_system's clamp.
        Values and RNG sequence are unchanged.
        """
        try:
            from condition_system import (energy_drain_per_s as _drain,
                                          bench_recovery_per_s as _bench,
                                          get_game_energy as _ge)
        except Exception:
            _drain = _bench = _ge = None
        fatigue = self.player_fatigue
        toi = self.player_toi
        pts = getattr(self, "player_toi_seconds", None)
        if pts is None:
            pts = self.player_toi_seconds = {}
        game_stats = self.game_stats
        zone_mult = 1.3 if self.current_zone != Zone.NEUTRAL_ZONE else 1.0
        # Beta13 laneB (Chris bounce: fatigue/forecheck/structure
        # breaks, not rubber-band): OZ work is asymmetric. The
        # attacking unit cycling/board-grinding and the forecheck
        # leaning on clears drain faster than the defending unit in
        # its structure, so a team that monopolizes OZ time pays for
        # it in legs at the retention gates (which now read energy
        # on both sides). Mean drain is ~preserved (1.55/1.15 vs
        # the old flat 1.3); gate energy was equal (~80 both sides)
        # in the talent arm before this, so fatigue alone could not
        # break possession.
        _oz_att_mult = 1.0
        _oz_def_mult = 1.0
        if self.current_zone == Zone.OFFENSIVE_ZONE:
            _oz_att_mult = 1.55 / 1.3
            _oz_def_mult = 1.15 / 1.3
        # Per-team pk/pp flags, identical definitions to
        # _is_on_penalty_kill (raw box counts) / _is_on_power_play
        # (manpower-loss counts), hoisted out of the skater loop.
        _hp, _ap = self.home_penalties, self.away_penalties
        home_pk = len(_hp) > len(_ap)
        away_pk = len(_ap) > len(_hp)
        _hmp = len(self._manpower_penalties(self.home_team))
        _amp = len(self._manpower_penalties(self.away_team))
        home_pp = _amp > _hmp
        away_pp = _hmp > _amp
        rate_cache = self.__dict__.setdefault("_fatigue_rate_cache", {})
        home_on_ice = self.home_on_ice
        home_ids = {p.id for p in home_on_ice}
        on_ice_ids = set(home_ids)
        for player in home_on_ice + self.away_on_ice:
            pid = player.id
            on_ice_ids.add(pid)
            is_goalie = (player.primary_position == PlayerPosition.GOALIE)
            if pid in fatigue and not is_goalie and _drain is not None:
                # A player listed on both units read as home in the
                # original per-player check; preserve that.
                if pid in home_ids:
                    pk, pp = home_pk, home_pp
                else:
                    pk, pp = away_pk, away_pp
                _zm = zone_mult * (
                    _oz_att_mult
                    if getattr(self, "possession_team", None) is not None
                    and ((pid in home_ids)
                         == (self.possession_team is self.home_team))
                    else _oz_def_mult)
                rk = (pid, pk, pp, _zm)
                rate = rate_cache.get(rk)
                if rate is None:
                    rate = _drain(player, on_pk=pk, on_pp=pp,
                                  zone_mult=_zm)
                    rate_cache[rk] = rate
                # _ge(player) - rate*t, then sync clamp (exact inline
                # of get_game_energy/sync_game_energy + _set_energy).
                try:
                    cur = float(getattr(player, "game_energy", 100.0))
                except (TypeError, ValueError):
                    cur = 100.0
                if cur != cur:
                    cur = 100.0
                cur = max(0.0, min(100.0, cur))
                new = cur - rate * time_elapsed
                new = max(0.0, min(100.0, float(new)))
                try:
                    player.game_energy = new
                except Exception:
                    pass
                fatigue[pid] = float(getattr(player, "game_energy", new))
            # TOI accounting (G4)
            toi[pid] = toi.get(pid, 0) + time_elapsed
            # TOI governor ledger (ported from AdvancedGameSim 2026-10-04):
            # deployment_policy._raw_toi reads player_toi_seconds; without it
            # the soft-cap governor sees 0.0 for everyone and never binds.
            pts[pid] = pts.get(pid, 0) + time_elapsed
            gs = game_stats.get(pid)
            if gs is not None:
                gs['time_on_ice'] = gs.get('time_on_ice', 0) + time_elapsed
        # Bench recovery: benched skaters regain energy at the shared
        # rate (AdvGS applies the same per shift). Goalies excluded --
        # own pool, never drained here.
        if _bench is not None:
            bench_cache = self.__dict__.setdefault("_bench_rate_cache", {})
            for team in (self.home_team, self.away_team):
                for player in getattr(team, "roster", None) or []:
                    pid = player.id
                    if pid in on_ice_ids:
                        continue
                    if player.primary_position == PlayerPosition.GOALIE:
                        continue
                    if pid not in fatigue:
                        continue
                    try:
                        cur = float(getattr(player, "game_energy", 100.0))
                    except (TypeError, ValueError):
                        cur = 100.0
                    if cur != cur:
                        cur = 100.0
                    cur = max(0.0, min(100.0, cur))
                    # Beta11 laneB: recover toward the condition
                    # ceiling, not 100 (see condition_system).
                    _ceil = float(getattr(player, "_energy_ceiling",
                                          100.0) or 100.0)
                    if cur < _ceil:
                        rate = bench_cache.get(pid)
                        if rate is None:
                            rate = _bench(player)
                            bench_cache[pid] = rate
                        new = max(0.0, min(_ceil, float(
                            cur + rate * time_elapsed)))
                        try:
                            player.game_energy = new
                        except Exception:
                            pass
                        fatigue[pid] = float(
                            getattr(player, "game_energy", new))

    def _should_change_lines(self):
        """Determine if lines should be changed based on shift state.

        Real shift engine (shift_engine.py): evaluates on-the-fly change
        conditions per team (shift age, puck safety, staggered F/D). If any
        unit changes, returns True so the caller refreshes on-ice units.
        """
        self.line_change_timer += getattr(self, "_last_tick_seconds", 11)
        try:
            from shift_engine import (
                get_shift_state, should_change_on_fly, change_lines,
                emit_line_change_event,
            )
            changed = False
            for team in (self.home_team, self.away_team):
                # Icing freeze: the offending team's tired skaters stay out.
                if getattr(self, '_no_line_change_team', None) is team:
                    continue
                st = get_shift_state(self, team)
                change_f, change_d = should_change_on_fly(self, team, st)
                # Hard cap: no shift beyond 60s without a whistle. Force
                # the change even if the puck isn't safe (tired legs).
                clock = getattr(self, "clock", 0)
                if st.f_age(clock) >= 50:
                    change_f = True
                if st.d_age(clock) >= 50:
                    change_d = True
                if change_f or change_d:
                    info = change_lines(self, team, st,
                                        change_f=change_f, change_d=change_d,
                                        reason="on_the_fly")
                    emit_line_change_event(self, team, info)
                    changed = True
            # Legacy safety net: if the shift engine didn't change anything
            # for a long time (e.g. disabled), force a rotation.
            # Timer is in game seconds and resets on any change (beta10:
            # it counted ticks and never reset, so HF forced a unit
            # refresh every second from tick 91 on).
            if changed:
                self.line_change_timer = 0
            elif self.line_change_timer > 90:
                self.line_change_timer = 0
                return True
            return changed
        except Exception:
            pass

        # Fallback: legacy timer-based rotation (shift engine unavailable).
        phase = (self.clock // 45, self.clock // 60)
        if phase != getattr(self, "_line_phase", None):
            self._line_phase = phase
            return True
        if self.line_change_timer > random.randint(45, 60):
            return True
        try:
            on_ice = (getattr(self, "home_on_ice", []) or []) + \
                     (getattr(self, "away_on_ice", []) or [])
            if on_ice:
                avg_fatigue = sum(
                    self.player_fatigue.get(p.id, 100) for p in on_ice
                ) / len(on_ice)
                if avg_fatigue < 70:
                    return True
        except Exception:
            pass
        return False

    def _successful_zone_entry(self, player, team, entry_type):
        """Handle a successful zone entry."""
        self.current_zone = Zone.OFFENSIVE_ZONE
        self._entry_mark = (self.period, self.clock, team.team_name)
        self.zone_time = 0
        self._zone_time_credited = 0.0
        self.possession_team = team
        self.possession_player = player

        
        # Update stats
        self.game_stats[player.id]['zone_entries'] += 1
        self.team_stats[team.team_name]['zone_entries'] += 1
        
        if entry_type == ZoneEntryType.CONTROLLED_CARRY:
            self.game_stats[player.id]['controlled_zone_entries'] += 1
            self.team_stats[team.team_name]['controlled_entries'] += 1
            self._log_event(f"{player.full_name} carries the puck into the zone", "ZONE_ENTRY")
        
        # Canonical entry: the puck crossed the attacking blue line
        # under control (carry or pass reception).
        self._record_canonical_entry(team, entry_type.value,
                                     player=player)
        # Module 04: log the entry for the Analytics Hub.
        self._analytics_record_entry(player, team, entry_type)

        return "ZONE_ENTRY"

    #: A shot this soon after carrying the zone is a rush chance.
    RUSH_SECONDS = 12
    #: Share of rush looks where the shooter gets in behind everyone.
    #: Better skaters against slower defenders get there more often.
    BREAKAWAY_SHARE = 0.10

    def _off_the_rush(self):
        return self._moments_ago("_entry_mark",
                                 getattr(self, "possession_team", None),
                                 self.RUSH_SECONDS)

    def _moments_ago(self, mark, team, seconds):
        """Did ``team`` leave this mark within the last few seconds?"""
        period, clock, name = getattr(self, mark, (0, 0, None))
        return (team is not None and name == team.team_name
                and period == self.period
                and 0 <= clock - self.clock <= seconds)

    #: Share of penalty-kill clears that turn into a rush the other way.
    SHORTHANDED_BREAK_SHARE = 0.20

    def _maybe_shorthanded_break(self, killers, power_play):
        """The killers jump the puck and go."""
        men = [p for p in self._get_on_ice(killers)
               if p.primary_position not in (
                   PlayerPosition.GOALIE, *DEFENSEMEN_POSITIONS)]
        last = [p for p in self._get_on_ice(power_play)
                if p.primary_position != PlayerPosition.GOALIE]
        if not men or not last or self.possession_team is not killers:
            return
        runner = max(men, key=lambda p: p.speed + p.anticipation)
        edge = _ce.entry_factor(self, runner, last[-1], killers, power_play)
        if random.random() >= self.SHORTHANDED_BREAK_SHARE * edge ** 3:
            return
        self._successful_zone_entry(runner, killers,
                                    ZoneEntryType.CONTROLLED_CARRY)
        self.puck_pos = [168.0 if killers is self.home_team else 32.0, 42.5]
        self.player_positions[runner.id] = list(self.puck_pos)
        self._resolve_scoring_chance(runner, killers, power_play)

    def _in_alone(self, shooter, team):
        """Did the rush spring him behind the defence?"""
        if team is None or not self._off_the_rush():
            return False
        other = self.away_team if team is self.home_team else self.home_team
        back = [p for p in self._get_on_ice(other)
                if p.primary_position != PlayerPosition.GOALIE]
        if not back:
            return False
        last = min(back, key=lambda p: self._ppos_dist(
            self._ppos_get(shooter), self._ppos_get(p)))
        edge = _ce.entry_factor(self, shooter, last, team, other)
        # The battle's own rails are tight; a step on the last man is
        # where a speed gap shows most.
        # Traits: a Speedster springs loose, and chases one down.
        return random.random() < (
            self.BREAKAWAY_SHARE * edge ** 6
            * self._trait(shooter, "breakaway_chance_mult")
            / self._trait(last, "backcheck_mult"))

    def composite_familiarity(self, player):
        """How well he plays the slot he dressed in tonight."""
        team = self._get_player_team(player)
        return self._familiarity_factor(player, team) if team else 1.0

    def _composite_strength(self, team, other):
        if self._is_team_on_power_play(team):
            men_down = (len(self._manpower_penalties(other))
                        - len(self._manpower_penalties(team)))
            return "pp2" if men_down >= 2 else "pp"
        return "sh" if self._is_team_on_power_play(other) else "ev"

    def _last_passer(self, shooter, team):
        """The team-mate who moved it to the shooter this possession."""
        return next((p for name, p in reversed(self._touch_ledger)
                     if name == team.team_name and p is not shooter), None)

    def _turnover_possession(self, new_team):
        """Handle a change of possession."""
        # Pass5: a possession flip ends any regroup episode/depth.
        self._regroup_episode = None
        self._touch_clear()  # pass6: opponent possession breaks chain
        old_team = self.possession_team
        self.possession_team = new_team
        self.possession_player = None
        self.possession_time = 0
        
        if old_team:
            # Log possession loss for old team players on ice
            for player in self._get_on_ice(old_team):
                if player.id in self.game_stats:
                    self.game_stats[player.id]['possession_losses'] += 1
        
        # Log possession gain for new team
        for player in self._get_on_ice(new_team):
            if player.id in self.game_stats:
                self.game_stats[player.id]['possession_gains'] += 1

        # Positional: transition shape (throttled emit)
        try:
            self._ppos_ensure()
            self._shape_positions(new_team, self.puck_pos)
            self._emit_skate()
        except Exception:
            pass

        # Zone state is team-relative: the same ice is one team's
        # offensive zone and the other's defensive zone. Recompute it on
        # every possession change so the tick dispatch never runs an
        # offensive sequence from the wrong end of the rink.
        self._refresh_zone_state(new_team)

        # A turnover kills any backdoor cut -- the play is dead.
        try:
            self._lost_coverage_ids.clear()
        except Exception:
            pass

        return "TURNOVER"

    def _refresh_zone_state(self, attacking_team):
        """Recompute current_zone from the puck and who's attacking."""
        self._ppos_ensure()
        px = self.puck_pos[0]
        adir = 1 if attacking_team is self.home_team else -1
        if (adir == 1 and px >= 125.0) or (adir == -1 and px <= 75.0):
            self.current_zone = Zone.OFFENSIVE_ZONE
        elif (adir == 1 and px <= 75.0) or (adir == -1 and px >= 125.0):
            self.current_zone = Zone.DEFENSIVE_ZONE
        else:
            self.current_zone = Zone.NEUTRAL_ZONE
        self.zone_time = 0
        self._zone_time_credited = 0.0

    def _icing_probability(self, clearing_team, clearer):
        """Icing prob per clear (pass9 laneB B2a): fatigue term
        (legacy) + pressured-full-clear term when
        ICING_PRESSURE_COEF > 0: top-2 opposing forecheckers
        (energy/tactic scaled, as _attempt_breakout) vs clearer
        skill. Coef 0 = legacy form exactly, no extra reads
        that draw RNG (none here either way)."""
        fatigue = self.player_fatigue.get(
            getattr(clearer, 'id', None), 100) / 100
        prob = 0.05 + (1.0 - fatigue) * 0.30
        coef = float(getattr(self, "ICING_PRESSURE_COEF", 0.0)
                     or 0.0)
        if coef:
            other = (self.away_team
                     if clearing_team is self.home_team
                     else self.home_team)
            forecheckers = [
                p for p in self._get_on_ice(other)
                if p.primary_position != PlayerPosition.GOALIE]
            if forecheckers:
                top_fc = sorted(
                    forecheckers,
                    key=lambda p: p.forechecking + p.checking,
                    reverse=True)[:2]
                pressure = sum(
                    (p.forechecking + p.checking) / 2
                    for p in top_fc) / len(top_fc)
                pressure *= (sum(self._energy_mult(p)
                                 for p in top_fc)
                             / max(1, len(top_fc)))
                fc = _forecheck_shape(other)
                pressure *= {"2-1-2": 1.05, "1-2-2": 1.0,
                             "1-4": 0.85}.get(fc, 1.0)
                skill = (float(getattr(clearer, "passing", 70))
                         + float(getattr(
                             clearer, "defensive_awareness",
                             70))) / 2.0
                prob += coef * max(0.0, pressure - skill) / 100.0
        return max(0.0, min(0.95, prob))

    def _maybe_icing(self, clearing_team, clearer):
        """NHL icing: no icing while shorthanded; tired/pressured clears get iced."""
        pens = self.home_penalties if clearing_team is self.home_team else self.away_penalties
        if any(p for p in pens if p.get('manpower_loss', True)):
            return False  # shorthanded (manpower loss): no icing
        icing_prob = self._icing_probability(clearing_team, clearer)
        # Per-time hazard: clears multiply with sub-events (pass4).
        if random.random() < self._sub_hazard(icing_prob):
            self._call_icing(clearing_team, clearer)
            return True
        return False

    def _call_icing(self, offending_team, icer):
        """Whistle: defensive-zone faceoff, offending team cannot change lines."""
        self.icings_called += 1
        self._log_event(f"Icing on {offending_team.team_name} ({icer.full_name}) -- no line change.",
                        "ICING")
        self._emit_pbp("icing", player=icer, team=offending_team.team_name)
        # Freeze current lines BEFORE the faceoff clears the flag; the faceoff
        # itself is the whistle, then the freeze applies until the next whistle.
        # (Shift engine: freeze the state-chosen units, not clock math.)
        try:
            from shift_engine import get_shift_state as _gss
            _fsst = _gss(self, offending_team)
            self._frozen_line = _fsst.f_line
            self._frozen_d_pair = _fsst.d_pair
        except Exception:
            self._frozen_line = (self.clock // 45) % 4 + 1
            self._frozen_d_pair = (self.clock // 60) % 3 + 1
        self._forced_faceoff_team = offending_team
        # Freeze starts at the icing whistle: the offending team's tired
        # skaters take the draw and can't change until the next stoppage.
        self._no_line_change_team = offending_team
        self.possession_team = self._resolve_faceoff(reason="icing",
                                                     offending_team=offending_team)
        # Tired legs are stuck out: extra fatigue for the frozen skaters
        for p in self._get_on_ice(offending_team):
            if p.primary_position != PlayerPosition.GOALIE:
                pid = getattr(p, 'id', None)
                if pid is not None:
                    self._set_energy(p, self.player_fatigue.get(pid, 100) - 8)
        self.current_situation = self._get_current_situation()

    def _tagup_probability(self, attacking_team):
        """Delayed-offside tag-up read (pass7 laneB spec c): a
        regroup entry-phase carrier has waited at the line while
        forwards tag up (REGROUP_OFFSIDE state), so the delayed
        offside clears more often than a rush entry at speed.
        Pure state read, guard-pinned."""
        ep = getattr(self, "_regroup_episode", None)
        if (ep is not None and ep.get("phase") == "entry"
                and ep.get("team") is attacking_team):
            return float(self.TAGUP_P_REGROUP)
        return float(self.TAGUP_P_RUSH)

    def _call_offside(self, carrier, attacking_team):
        """Delayed offside first (pass7): mistimed entry -> tag-up
        clears with _tagup_probability, play continues in the NZ,
        no whistle/FO/entry. Else whistle: offside -> neutral-zone
        faceoff (Rule 83.4 intentional: defensive-zone draw)."""
        _tag_p = self._tagup_probability(attacking_team)
        if _tag_p > 0 and random.random() < _tag_p:
            self.tagups_called = getattr(self, "tagups_called", 0) + 1
            self._log_event(
                f"Delayed offside on {attacking_team.team_name} -- "
                f"forwards tag up, play continues.", "OFFSIDE")
            self._emit_pbp("delayed_offside_tagup", player=carrier,
                           team=attacking_team.team_name)
            self.current_zone = Zone.NEUTRAL_ZONE
            self.possession_team = attacking_team
            self.possession_player = carrier
            return "TagUp", attacking_team
        self.offsides_called += 1
        # ~8% of offsides are judged intentional (shot/pass deliberately
        # played off a teammate deep in the zone, no tag-up attempt).
        intentional = random.random() < 0.08
        if intentional:
            self._log_event(f"Intentional offside on {attacking_team.team_name} "
                            f"({carrier.full_name}) -- faceoff comes all the way back.",
                            "OFFSIDE")
            reason = "offside_intentional"
        else:
            self._log_event(f"Offside on {attacking_team.team_name} ({carrier.full_name}).",
                            "OFFSIDE")
            reason = "offside"
        self._emit_pbp("offside", player=carrier, team=attacking_team.team_name,
                       intentional=intentional)
        self.current_zone = Zone.NEUTRAL_ZONE
        self._forced_faceoff_team = None
        self.possession_team = self._resolve_faceoff(reason=reason,
                                                     offending_team=attacking_team)
        self.current_situation = self._get_current_situation()
        return "Offside", self.possession_team

    def _zone_clear(self, clearing_team):
        """Handle a defensive zone clear."""
        # Pass5: a clear that stands ends any regroup episode/depth
        # (weak-clear regroups bypass this handler by design).
        self._regroup_episode = None
        self.current_zone = Zone.NEUTRAL_ZONE
        self.zone_time = 0
        self._zone_time_credited = 0.0
        self.possession_team = clearing_team

        # Find best clearing player
        defenders = [p for p in self._get_on_ice(clearing_team)
                    if p.primary_position in DEFENSEMEN_POSITIONS]
        if defenders:
            clearer = max(defenders, key=lambda p: p.passing + p.defensive_awareness)
            # Icing check before the breakout pass
            if self._maybe_icing(clearing_team, clearer):
                return "Icing", self.possession_team
            self.possession_player = clearer
            self.game_stats[clearer.id]['zone_exits'] += 1
            self._log_event(f"{clearer.full_name} clears the zone", "ZONE_CLEAR")
            # outlet pass to start the breakout
            other = self.away_team if clearing_team is self.home_team else self.home_team
            self.puck_pos = self._ppos_get(clearer)[:]
            self._shape_positions(clearing_team, self.puck_pos)
            self._attempt_pass(clearer, clearing_team, other, kind="breakout")

        self.team_stats[clearing_team.team_name]['zone_exits'] += 1
        return "ZONE_CLEAR"

    # -- Canonical instrumentation (definitions_ledger v2) ----------
    def _init_canonical_instrumentation(self):
        """Reset canonical entry/dwell/PP-sequence state.  Called in
        __init__ and run(); touches no RNG and no outcome state."""
        self._canonical_entries = {
            self.home_team.team_name: {"controlled": 0, "dump": 0},
            self.away_team.team_name: {"controlled": 0, "dump": 0}}
        self._canonical_dwell = _dl.DwellSegmentAccumulator()
        self._canonical_dwell_fallbacks = 0
        self._pp_sequences = _dl.AdvantageSequenceTracker()
        self._regroup_episode = None
        self._regroup_counts = {}

    def _record_canonical_entry(self, team, kind, player=None):
        """One canonical blue-line crossing.  Classification is the
        shared ledger's (unknown kinds fail loud); the zone_entry
        event makes the event ledger the truth and the counters its
        projection (entries_from_events must reconcile)."""
        cls = _dl.classify_entry(kind)
        counter = self._canonical_entries[team.team_name]
        counter[cls] += 1
        ts = self.team_stats.get(team.team_name)
        if ts is not None:
            ts['canonical_entries_controlled'] = counter["controlled"]
            ts['canonical_entries_dump'] = counter["dump"]
        self._emit_pbp("zone_entry", team=team.team_name, kind=cls,
                       entry_type=str(kind), player=player)

    def _record_failed_entry_attempt(self, team):
        """Controlled attempt stopped before crossing: raw audit
        only, never a canonical entry."""
        ts = self.team_stats.get(team.team_name)
        if ts is not None:
            ts['entry_attempts_failed_controlled'] = \
                ts.get('entry_attempts_failed_controlled', 0) + 1

    def _sample_canonical_dwell(self, time_elapsed):
        """Attribute one tick to the pre-event territorial state.

        current_zone is possession-team-relative; map to home-
        relative DZ/NZ/OZ (reference team = home, as spatial).
        Loose puck (no possession team) reads territorial puck_pos
        (0-200 coords, blue lines 75/125); a missing puck_pos is
        counted in _canonical_dwell_fallbacks and surfaced in the
        canonical block, never silently absorbed."""
        if time_elapsed <= 0:
            return
        poss_team = getattr(self, "possession_team", None)
        if poss_team is None:
            possession = "loose"
            puck_pos = getattr(self, "puck_pos", None)
            if puck_pos:
                px = puck_pos[0]
                zone = "OZ" if px > 125.0 else "DZ" if px < 75.0 else "NZ"
            else:
                self._canonical_dwell_fallbacks += 1
                zone = "NZ"
        else:
            possession = ("for" if poss_team is self.home_team
                          else "against")
            if self.current_zone == Zone.NEUTRAL_ZONE:
                zone = "NZ"
            elif self.current_zone == Zone.OFFENSIVE_ZONE:
                zone = "OZ" if possession == "for" else "DZ"
            else:  # DEFENSIVE_ZONE: possession team's own end
                zone = "DZ" if possession == "for" else "OZ"
        self._canonical_dwell.add(float(time_elapsed), zone, possession)

    def _observe_pp_sequences(self):
        """Sync canonical PP opportunities (advantage sequences)
        after a manpower change; emit power_play_start on a sequence
        start so the event ledger reconciles with team_stats."""
        before = dict(self._pp_sequences.opportunities)
        self._pp_sequences.observe_penalties(
            int(getattr(self, "period", 1) or 1),
            bool(getattr(self, "is_playoff", False)),
            len(self._manpower_penalties(self.home_team)),
            len(self._manpower_penalties(self.away_team)))
        started = None
        for side, team in (("home", self.home_team),
                           ("away", self.away_team)):
            opp = (self.away_team if side == "home"
                   else self.home_team)
            ts = self.team_stats.get(team.team_name)
            if ts is not None:
                ts['power_play_opportunities'] = \
                    self._pp_sequences.opportunities[side]
            ots = self.team_stats.get(opp.team_name)
            if ots is not None:
                ots['penalty_kill_opportunities'] = \
                    self._pp_sequences.opportunities[side]
            if self._pp_sequences.opportunities[side] > before[side]:
                started = team
        if started is not None:
            self._emit_pbp("power_play_start", team=started.team_name)
        return started

    def canonical_metrics_block(self):
        """Ledger-validated canonical counts + dwell segments.
        Raw legacy counters (success-gated zone_entries, handler-
        credited zone_time_*, per-penalty PP) ride along under
        raw_noncanonical names only."""
        sums = {k: 0 for k in ("g", "a", "shots_on_goal",
                               "shot_attempts", "faceoffs_won")}
        for line in (self.game_stats or {}).values():
            if not isinstance(line, dict):
                continue
            for k in sums:
                sums[k] += int(line.get(k, 0) or 0)
        counts = {
            "games": 1,
            "goals_player_credited": sums["g"],
            "assists": sums["a"],
            "shots_on_goal": sums["shots_on_goal"],
            "shot_attempts": sums["shot_attempts"],
            "faceoff_draws": sums["faceoffs_won"],
            "offsides": int(self.offsides_called),
            "pp_goals": sum(v.get('power_play_goals', 0)
                            for v in self.team_stats.values()),
            "pp_opportunities": sum(
                v.get('power_play_opportunities', 0)
                for v in self.team_stats.values()),
            "entries_controlled": sum(
                c["controlled"]
                for c in self._canonical_entries.values()),
            "entries_dump": sum(
                c["dump"] for c in self._canonical_entries.values()),
        }
        raw = {
            "zone_entries_success_gated": {
                n: v.get('zone_entries') for n, v in
                self.team_stats.items()},
            "controlled_entries_carry_only": {
                n: v.get('controlled_entries') for n, v in
                self.team_stats.items()},
            "dump_ins": {n: v.get('dump_ins') for n, v in
                         self.team_stats.items()},
            "entry_attempts_failed_controlled": {
                n: v.get('entry_attempts_failed_controlled')
                for n, v in self.team_stats.items()},
            "zone_time_offensive_handler_credited": {
                n: v.get('zone_time_offensive') for n, v in
                self.team_stats.items()},
            "zone_time_defensive_handler_credited": {
                n: v.get('zone_time_defensive') for n, v in
                self.team_stats.items()},
            "power_play_opportunities_per_penalty": {
                n: v.get('power_play_opportunities_per_penalty_raw')
                for n, v in self.team_stats.items()},
            "canonical_dwell_fallbacks":
                self._canonical_dwell_fallbacks,
            "regroup_counts": dict(
                getattr(self, "_regroup_counts", {}) or {}),
        }
        return _dl.make_canonical_block(
            "bulk", counts,
            segments=self._canonical_dwell.segments(),
            raw_noncanonical=raw)

    def _update_zone_time_stats(self, offensive_team, defensive_team):
        """Update zone time statistics."""
        # Delta since last credit: zone_time accumulates across ticks, so
        # credit only the new portion (the old min(5, ...) cap undercounted
        # long possessions).
        time_increment = max(0.0, self.zone_time - getattr(self, '_zone_time_credited', 0.0))
        self._zone_time_credited = self.zone_time
        
        # Update team stats
        self.team_stats[offensive_team.team_name]['zone_time_offensive'] += time_increment
        self.team_stats[defensive_team.team_name]['zone_time_defensive'] += time_increment
        
        # Update player stats for players on ice
        for player in self._get_on_ice(offensive_team):
            if player.id in self.game_stats:
                self.game_stats[player.id]['zone_time_offensive'] += time_increment
        
        for player in self._get_on_ice(defensive_team):
            if player.id in self.game_stats:
                self.game_stats[player.id]['zone_time_defensive'] += time_increment

    def _resolve_offensive_cycle(self, attacking_team, defending_team):
        """Resolve a cycling play in the offensive zone."""
        attacking_skaters = [p for p in self._get_on_ice(attacking_team) if p.primary_position != PlayerPosition.GOALIE]
        defending_skaters = [p for p in self._get_on_ice(defending_team) if p.primary_position != PlayerPosition.GOALIE]
        
        if not attacking_skaters or not defending_skaters:
            return self._zone_clear(defending_team)
        
        # Skill battle for maintaining possession (per-attribute averages
        # so the 3-attribute attack sum and 2-attribute defense sum compare fairly)
        att_skill = sum((p.puck_handling + p.passing + p.vision) / 3 for p in attacking_skaters) / len(attacking_skaters)
        def_skill = sum((p.checking + p.defensive_awareness) / 2 for p in defending_skaters) / len(defending_skaters)
        
        try:
            _cyc = sum(self._tendency(p, "cycle")
                       for p in attacking_skaters) / len(attacking_skaters)
            att_skill *= max(0.92, min(1.10, _cyc ** 0.5))
        except Exception:
            pass
        # Beta13 laneB: cycle gate read NO fatigue on either side --
        # an extended OZ shift was free at the retention gate.
        # Unit energy now scales both sides (attackers grinding vs
        # defending structure); slope compressed + intercept pivoted
        # (talent win .532/.401 -> target ~.54/.46 at equal energy,
        # fatigue state does the rest).
        att_skill *= self._unit_energy_mult(attacking_skaters)
        def_skill *= self._unit_energy_mult(defending_skaters)
        _cycle_margin = self._battle_margin(
            att_skill, def_skill, 16, 0.16, intercept=1.2,
            bonus=_ce.margin(_ce.cycle_factor(
                self, attacking_skaters, defending_skaters, attacking_team,
                defending_team), 16))
        if _cycle_margin > 0:
            # Successful cycle: work the puck -- someone gets open down low
            self._log_event(f"{attacking_team.team_name} maintains possession with cycling", "CYCLE")
            carrier = getattr(self, "possession_player", None) or random.choice(attacking_skaters)
            # Board battle: defender tries to rub the carrier out
            hit_outcome = self._maybe_throw_hit(defending_team, attacking_team, carrier, 0.25)
            if hit_outcome is not None:
                return hit_outcome
            if random.random() < 0.65:
                res = self._attempt_pass(carrier, attacking_team, defending_team, kind="cycle")
                if res is not None and self.possession_team != attacking_team:
                    return "TURNOVER"
            self._shape_positions(attacking_team)
            self._emit_skate()
            return "CYCLE"
        else:
            # Pass5 weak cycle turnover: puck squirted out of the
            # zone and retained -- regroup episode, not a clean
            # in-zone takeaway flip.
            if (_cycle_margin >= -self.REGROUP_CYCLE_MARGIN
                    and self._start_regroup_episode(attacking_team,
                                                    "weak_cycle")):
                return "ZONE_EXIT_REGROUP"
            return self._turnover_possession(defending_team)

    def _maintain_offensive_possession(self, attacking_team):
        """Keep the cycle alive: work the puck laterally (D-to-D, low to
        high) instead of standing still. A real pass event, so the
        visualizer shows the puck moving and a defender can jump it."""
        defending_team = (self.away_team if attacking_team is self.home_team
                          else self.home_team)
        skaters = [p for p in self._get_on_ice(attacking_team)
                   if p.primary_position != PlayerPosition.GOALIE]
        carrier = getattr(self, "possession_player", None)
        if carrier not in skaters:
            carrier = random.choice(skaters) if skaters else None
        if carrier is None:
            return "MAINTAIN_POSSESSION"
        self.possession_player = carrier
        self.possession_time += random.randint(3, 8)
        res = self._attempt_pass(carrier, attacking_team, defending_team,
                                 kind="cycle")
        if res is not None and self.possession_team != attacking_team:
            return "TURNOVER"
        return "MAINTAIN_POSSESSION"

    def _attempt_zone_clear(self, defending_team, attacking_team):
        """Attempt to clear the puck from defensive zone."""
        defenders = [p for p in self._get_on_ice(defending_team) if p.primary_position != PlayerPosition.GOALIE]
        attackers = [p for p in self._get_on_ice(attacking_team) if p.primary_position != PlayerPosition.GOALIE]
        
        if not defenders:
            return "MAINTAIN_POSSESSION"
        
        # Find best clearing player
        best_defender = max(defenders, key=lambda p: p.passing + p.defensive_awareness + p.composure
                            + (self._tendency(p, "breakout") - 1.0) * 14.0)

        # Pressure from forecheckers
        pressure = 0
        best_forechecker = None
        if attackers:
            best_forechecker = max(attackers, key=lambda p: p.checking + p.anticipation)
            # Per-attribute average so it compares fairly with the 3-attribute clear skill
            pressure = (best_forechecker.checking + best_forechecker.anticipation) / 2
            # Forecheckers tire too: a gassed forecheck leans on nothing.
            pressure *= self._energy_mult(best_forechecker)
            # Coach's forecheck sets the commitment on the clear attempt too.
            fc = _forecheck_shape(attacking_team)
            pressure *= {"2-1-2": 1.05, "1-2-2": 1.0, "1-4": 0.85}.get(fc, 1.0)

        # Clear attempt (per-attribute average of the 3 clear attributes)
        clear_skill = (best_defender.passing + best_defender.defensive_awareness + best_defender.composure) / 3
        # Gassed players are worse, not statues: fatigue scales skill from
        # 100% (fresh) to 50% (empty), never to zero. A zeroed factor
        # made clears/breakouts literally impossible for tired units,
        # stretching OZ possessions without bound.
        fatigue_factor = self._energy_mult(best_defender)
        
        # Manpower matters: a 5-man forecheck leans on PK clears far harder
        # than a shorthanded unit can pressure a 5-man breakout.
        _man_ratio = 1.0
        if defenders:
            _man_ratio = min(1.6, max(0.7,
                                      len(attackers) / max(1, len(defenders))))
        _clear_margin = self._battle_margin(
            clear_skill * fatigue_factor, pressure * _man_ratio,
            12, 0.16, intercept=-1.7,
            bonus=_ce.margin(_ce.clear_factor(
                self, best_defender, best_forechecker, defending_team,
                attacking_team,
                self._is_team_on_penalty_kill(defending_team)), 12))
        if _clear_margin > 0:
            # Pass5 weak clear: puck out but not to a teammate --
            # the attacking D retrieves in the NZ and the unit
            # regroups for a controlled re-entry, instead of a
            # possession flip the spatial engine does not make.
            if (_clear_margin <= self.REGROUP_CLEAR_MARGIN
                    and self._start_regroup_episode(attacking_team,
                                                    "weak_clear")):
                return "ZONE_EXIT_REGROUP"
            return self._zone_clear(defending_team)
        else:
            # Failed clear, maintain attack
            self._log_event(f"{best_defender.full_name}'s clear attempt is blocked", "FAILED_CLEAR")
            return "MAINTAIN_POSSESSION"

    def _attempt_breakout(self, attacking_team, defending_team):
        """Attempt to break out of defensive zone."""
        # This is when the "attacking" team is actually trying to get out of their own zone
        defenders = [p for p in self._get_on_ice(attacking_team) if p.primary_position != PlayerPosition.GOALIE]
        forecheckers = [p for p in self._get_on_ice(defending_team) if p.primary_position != PlayerPosition.GOALIE]
        
        if not defenders:
            return self._turnover_possession(defending_team)
        
        # Find best breakout player
        best_defender = max(defenders, key=lambda p: p.passing + p.first_pass + p.breakout_passes
                            + (self._tendency(p, "breakout") - 1.0) * 22.0)
        
        # Forecheck pressure (per-attribute average of the top 2 forecheckers)
        pressure = 0
        if forecheckers:
            top_fc = sorted(forecheckers, key=lambda p: p.forechecking + p.checking, reverse=True)[:2]
            pressure = sum((p.forechecking + p.checking) / 2 for p in top_fc) / 2  # Top 2 forecheckers
            # Forecheckers tire too: a gassed forecheck leans on nothing.
            pressure *= (sum(self._energy_mult(p) for p in top_fc)
                         / max(1, len(top_fc)))
            # Coach's forecheck sets the commitment: 2-1-2 leans on the
            # breakout hard, 1-4 concedes the zone and barely pressures.
            fc = _forecheck_shape(defending_team)
            pressure *= {"2-1-2": 1.05, "1-2-2": 1.0, "1-4": 0.85}.get(fc, 1.0)
            # Traits: Grinders force it; a Big Hitter or Enforcer coming
            # in makes a man hurry.
            pressure *= sum(
                self._trait(p, "forecheck_pressure_mult")
                * self._trait(p, "turnover_forcing_mult")
                * (1.0 + self._trait(p, "intimidation", 0.0))
                for p in top_fc) / len(top_fc)

        # Forecheck pressure is physical: finish the check on the breakout passer
        hit_outcome = self._maybe_throw_hit(defending_team, attacking_team, best_defender, 0.30)
        if hit_outcome is not None:
            return hit_outcome

        # Breakout attempt (per-attribute average, comparable to pressure)
        breakout_skill = (best_defender.passing + best_defender.first_pass + best_defender.vision) / 3
        breakout_skill *= self._trait(best_defender, "transition_mult")
        # Gassed players are worse, not statues: fatigue scales skill from
        # 100% (fresh) to 50% (empty), never to zero. A zeroed factor
        # made clears/breakouts literally impossible for tired units,
        # stretching OZ possessions without bound.
        fatigue_factor = self._energy_mult(best_defender)
        
        if self._battle_margin(
                breakout_skill * fatigue_factor * (
                    1.0 + (self._tendency(best_defender, "breakout") - 1.0)
                    * 0.05),
                pressure, 12, 0.16, intercept=-0.6,
                bonus=_ce.margin(_ce.clear_factor(
                    self, best_defender,
                    top_fc[0] if forecheckers else None, attacking_team,
                    defending_team, False), 12)) > 0:
            self._log_event(f"{best_defender.full_name} completes the breakout", "BREAKOUT")
            # The breakout is a real pass -- D to a forward up the ice --
            # so the puck visibly moves out and a forechecker can jump it.
            self.possession_player = best_defender
            res = self._attempt_pass(best_defender, attacking_team,
                                     defending_team, kind="breakout")
            if res is not None and self.possession_team != attacking_team:
                return "TURNOVER"
            self.current_zone = Zone.NEUTRAL_ZONE
            self.zone_time = 0
            self._zone_time_credited = 0.0
            return "BREAKOUT"
        else:
            # Failed breakout
            self._log_event(f"Breakout attempt by {best_defender.full_name} is pressured", "FAILED_BREAKOUT")
            self._strike_mark = (self.period, self.clock,
                                 defending_team.team_name)
            return self._turnover_possession(defending_team)

    def _attempt_pass_entry(self, puck_carrier, attacking_team, defending_team):
        """Attempt a pass-based zone entry."""
        teammates = [p for p in self._get_on_ice(attacking_team) 
                    if p != puck_carrier and p.primary_position != PlayerPosition.GOALIE]
        
        if not teammates:
            return self._attempt_controlled_entry(puck_carrier, attacking_team, defending_team)
        
        target = random.choice(teammates)
        
        # Pass skill vs defensive awareness
        pass_skill = ((puck_carrier.passing + puck_carrier.vision)
                      * self._energy_mult(puck_carrier))
        
        defenders = [p for p in self._get_on_ice(defending_team) if p.primary_position != PlayerPosition.GOALIE]
        defensive_pressure = (sum((p.defensive_awareness + p.anticipation) * self._energy_mult(p) for p in defenders) / len(defenders) if defenders else 0)
        
        # Beta13 laneB: pass-entry was tied-steepest (talent win
        # .652/.375). NZ structure (gap control, backpressure) caps
        # the individual edge: slope/noise/intercept as dump-in.
        if self._battle_margin(
                pass_skill, defensive_pressure, 12, 0.10,
                intercept=-0.5 + self._regroup_entry_bonus()) > 0:
            self._log_event(f"{puck_carrier.full_name} finds {target.full_name} with a pass", "PASS_ENTRY")
            return self._successful_zone_entry(target, attacking_team, ZoneEntryType.PASS_IN)
        else:
            # Intercepted before entering the OZ state: no crossing.
            self._record_failed_entry_attempt(attacking_team)
            self._log_event(f"Pass by {puck_carrier.full_name} is intercepted", "TURNOVER")
            return self._turnover_possession(defending_team)

    def _attempt_chip_in(self, puck_carrier, attacking_team, defending_team):
        """Attempt a chip-in zone entry."""
        # Similar to dump-in but with more skill involved
        self._log_event(f"{puck_carrier.full_name} chips the puck into the zone", "CHIP_IN")
        # Canonical entry (dump class): chip crosses uncontrolled;
        # retrieval does not gate the count (ledger v2).
        self._record_canonical_entry(attacking_team, "chip_in",
                                     player=puck_carrier)
        
        # Enter offensive zone
        self.current_zone = Zone.OFFENSIVE_ZONE
        self.zone_time = 0
        self._zone_time_credited = 0.0
        
        # Higher chance of recovery than dump-in due to placement
        attacking_forwards = [p for p in self._get_on_ice(attacking_team) 
                             if p.primary_position in [PlayerPosition.LEFT_WING, PlayerPosition.CENTER, PlayerPosition.RIGHT_WING]]
        defending_dmen = [p for p in self._get_on_ice(defending_team) 
                         if p.primary_position in DEFENSEMEN_POSITIONS]
        
        if attacking_forwards and defending_dmen:
            best_attacker = max(attacking_forwards, key=lambda p: p.skating + p.anticipation + p.hockey_iq)
            best_defender = max(defending_dmen, key=lambda p: p.defensive_awareness + p.anticipation)
            
            # Chip-in gives a slight placement advantage to the attacker.
            # Beta8 bug fix: this compared a THREE-attribute attacker sum
            # with a TWO-attribute defender sum, so the forechecker won
            # almost every chip regardless of talent.  Compare per-
            # attribute averages through the shared battle roll; the
            # placement edge is the explicit +3 after compression.
            if self._battle_margin(
                    (best_attacker.skating + best_attacker.anticipation
                     + best_attacker.hockey_iq) / 3.0
                    * self._energy_mult(best_attacker),
                    (best_defender.defensive_awareness
                     + best_defender.anticipation) / 2.0
                    * self._energy_mult(best_defender),
                    12, 0.16, intercept=5.2) > 0:
                self.possession_team = attacking_team
                self.possession_player = best_attacker
                self._log_event(f"{best_attacker.full_name} retrieves the chip-in", "PUCK_RECOVERY")
            else:
                return self._zone_clear(defending_team)

    def _resolve_loose_puck_battle(self):
        """A real puck battle: the nearest skater from each side converges
        on the loose puck and they fight for it (strength/balance/checking).
        The winner's team gets possession; support players collapse around."""
        self._ppos_ensure()
        px, py = self.puck_pos

        def nearest(team):
            sk = self._on_ice_skaters(team)
            if not sk:
                return None
            return min(sk, key=lambda p: self._ppos_dist(self._ppos_get(p), (px, py)))

        hb, ab = nearest(self.home_team), nearest(self.away_team)
        if hb is None and ab is None:
            return "FACEOFF"
        if hb is None or ab is None:
            winner = hb or ab
            loser = None
        else:
            _h_skill = (hb.strength * 0.45 + hb.balance * 0.25
                        + hb.checking * 0.20 + hb.anticipation * 0.10) \
                * self._energy_mult(hb)
            _a_skill = (ab.strength * 0.45 + ab.balance * 0.25
                        + ab.checking * 0.20 + ab.anticipation * 0.10) \
                * self._energy_mult(ab)
            # Trait: Grinders win more puck battles (bonus form)
            _trait_bonus = ((self._trait(hb, "puck_battle_mult") - 1.0)
                            - (self._trait(ab, "puck_battle_mult") - 1.0)) * 74.0
            _margin = self._battle_margin(_h_skill, _a_skill, 13, 0.17,
                                          bonus=_trait_bonus + _ce.margin(
                                              _ce.puck_battle_factor(
                                                  self, hb, ab,
                                                  self.home_team,
                                                  self.away_team), 13))
            winner, loser = (hb, ab) if _margin >= 0 else (ab, hb)
        wteam = self.home_team if winner.id in [p.id for p in self._get_on_ice(self.home_team)] \
            else self.away_team

        # both battlers converge on the puck; support collapses around it
        for b in (hb, ab):
            if b is not None:
                self._ppos_place(b, px, py, jitter=1.5)
        self.possession_team = wteam
        self.possession_player = winner
        self.possession_time = 0
        self.puck_pos = self._clamp_boards(px, py)

        self.game_stats[winner.id]['puck_battles_won'] += 1
        if loser is not None and loser.id in self.game_stats:
            self.game_stats[loser.id]['puck_battles_lost'] += 1
        self._log_event(f"{winner.full_name} wins the battle for the loose puck",
                        "PUCK_RECOVERY")
        self._emit_pbp("battle",
                       player_a=hb, player_b=ab, winner=winner,
                       puck_spot=(round(px, 1), round(py, 1)),
                       winner_team=wteam.team_name)
        self._shape_positions(wteam, (px, py))
        # keep the battlers at the pile (inside the boards)
        for b in (hb, ab):
            if b is not None:
                self.player_positions[b.id] = self._clamp_boards(px, py)
        self._emit_skate()
        # Battles are scrums: the losing side throws a hit at the winner
        if loser is not None:
            lteam = self.away_team if wteam is self.home_team else self.home_team
            self._maybe_throw_hit(lteam, wteam, winner, 0.35)
        return "PUCK_RECOVERY"

    # ------------------------------------------------------------------
    # Positional tracking + off-puck play (drives the live visual sim)
    # Every on-ice skater has an (x, y) in rink coords (0-200 x, 0-85 y)
    # that follows what the sim is actually doing: formations, breakouts,
    # forechecks, battles. The UI tweens dots to these spots.
    # ------------------------------------------------------------------

    # --- Beta9 exact per-game caches -----------------------------------
    # Archetype, tendencies, trait bonuses and finishing inputs are
    # functions of player attributes/traits, which do not change during
    # a game (development/trades happen between games). Caching the
    # exact float per (player id, key) on the sim therefore preserves
    # every value and the RNG draw sequence bit-for-bit.
    def _arch(self, p):
        c = self.__dict__.setdefault("_arch_cache", {})
        pid = p.id
        v = c.get(pid)
        if v is None:
            v = get_archetype(p)
            c[pid] = v
        return v

    def _tendency(self, p, key):
        c = self.__dict__.setdefault("_tendency_cache", {})
        k = (getattr(p, 'id', None) or id(p), key)  # id-less fakes must not silently lose archetype mix (beta11 integration)
        v = c.get(k)
        if v is None:
            v = get_tendency(p, key)
            c[k] = v
        return v

    def _trait(self, p, key, default=1.0):
        c = self.__dict__.setdefault("_trait_cache", {})
        k = (getattr(p, 'id', None) or id(p), key, default)
        v = c.get(k)
        if v is None:
            v = _trait_bonus(p, key, default)
            c[k] = v
        return v

    def _finishing(self, shooter, base):
        c = self.__dict__.setdefault("_finishing_cache", {})
        k = (shooter.id, base)
        v = c.get(k)
        if v is None:
            from mesh_system import shooter_skill_composite as _ssc
            v = _ssc(shooter, base)
            c[k] = v
        return v

    def _tactics(self, team):
        """tactics.engine_tactics with a sim-level exact cache.

        tactics.resolve_team_tactics already memoizes on the team, but
        rebuilding its cache key (roster-id tuple, sorted coach prefs)
        costs more than the lookup on this ~2k-call/game path. This
        key covers every input that can change during a game: legacy
        sliders, familiarity, the seven system choices, coach prefs,
        and roster identity/size (roster membership never changes
        mid-game; trades/development are between-game events, and a
        replaced/resized roster list busts the key).
        """
        try:
            raw = getattr(team, "tactics", None) or {}
            coach = getattr(team, "head_coach", None) or getattr(
                team, "coach", None)
            prefs = getattr(coach, "tactics_prefs", None) or {}
            roster = getattr(team, "roster", None) or []
            key = (id(team),
                   getattr(team, "tactic_even_strength", None),
                   getattr(team, "tactic_power_play", None),
                   getattr(team, "tactic_penalty_kill", None),
                   getattr(team, "tactics_familiarity", 85),
                   tuple(raw.items()) if isinstance(raw, dict) else (),
                   tuple(prefs.items()) if isinstance(prefs, dict) else (),
                   id(roster), len(roster),
                   roster[0].id if roster else None,
                   roster[-1].id if roster else None)
            c = self.__dict__.setdefault("_tactics_cache_sim", {})
            v = c.get(key)
            if v is None:
                import tactics as _tx
                v = _tx.engine_tactics(team)
                if len(c) > 64:
                    c.clear()
                c[key] = v
            return v
        except Exception:
            import tactics as _tx
            return _tx.engine_tactics(team)

    def _ppos_ensure(self):
        # Fast path: these are created once and never deleted (the only
        # assignments are below), so a single dict-membership test replaces
        # four hasattr() calls on this ~100k-call-per-game hot path.
        if "_ppos_ready" in self.__dict__:
            return
        self.player_positions = {}   # player.id -> [x, y]
        self.puck_pos = [100.0, 42.5]
        self._last_skate_sent = {}
        # player.id -> job code describing the skater's current tactical
        # intent (e.g. "f1_pressure", "slot", "point", "carrier"). This
        # is the sim-to-renderer contract: the visualizer is a VIEW of
        # the sim, so the sim must say what everyone is TRYING to do,
        # not just where they are.
        self.player_jobs = {}
        # team_name -> phase code (e.g. "oz_attack", "dz_coverage",
        # "forecheck", "breakout", "pp_setup"). One plan per team per
        # possession phase; every skater's job serves the plan.
        self.team_phases = {}
        # player.id set: give-and-go cutters whose checker lost them
        # (backdoor). The next pass read treats them as open;
        # consumed on that read, cleared on turnovers.
        self._lost_coverage_ids = set()
        self.__dict__["_ppos_ready"] = True

    def _set_job(self, p, job):
        """Tag a skater's current tactical job for the visualizer."""
        self._ppos_ensure()
        self.player_jobs[p.id] = job

    _PPOS_ROLES = {PlayerPosition.CENTER: "C",
                   PlayerPosition.LEFT_WING: "LW",
                   PlayerPosition.RIGHT_WING: "RW",
                   PlayerPosition.GOALIE: "G"}

    @staticmethod
    def _ppos_role(p):
        return GameSim._PPOS_ROLES.get(p.primary_position, "D")

    def _ppos_get(self, p):
        try:
            return self.player_positions[p.id]
        except (KeyError, AttributeError):
            self._ppos_ensure()
            return self.player_positions.get(
                getattr(p, "id", None), [100.0, 42.5])

    @staticmethod
    def _ppos_dist(a, b):
        return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5

    @staticmethod
    def _clamp_boards(x, y, margin=2.0):
        """Project (x, y) onto the legal ice surface: the 200x85 rink with
        NHL-regulation 28-ft rounded corners (matching the drawn rink).
        The boards are impenetrable -- no skater and no puck may leave
        the ice through them."""
        R = 28.0
        x = min(200.0 - margin, max(margin, x))
        y = min(85.0 - margin, max(margin, y))
        # Only one corner can contain the point; identical projection
        # math to the former four-corner loop.
        if x < R:
            cx = R
        elif x > 200.0 - R:
            cx = 200.0 - R
        else:
            return [x, y]
        if y < R:
            cy = R
        elif y > 85.0 - R:
            cy = 85.0 - R
        else:
            return [x, y]
        dx, dy = x - cx, y - cy
        d = math.hypot(dx, dy)
        lim = R - margin
        if d > lim:
            s = lim / d if d else 0.0
            x, y = cx + dx * s, cy + dy * s
        return [x, y]

    def _ppos_place(self, p, x, y, jitter=2.5):
        x += self._pos_rng.uniform(-jitter, jitter)
        y += self._pos_rng.uniform(-jitter, jitter)
        self.player_positions[p.id] = self._clamp_boards(x, y)

    def _on_ice_skaters(self, team):
        # _ppos_role(p) == "G" iff primary_position is GOALIE.
        key, _, unit, _ = self._on_ice_cache_lookup(
            team, team is self.home_team)
        if unit is None:
            return [p for p in self._get_on_ice(team)
                    if p.primary_position != PlayerPosition.GOALIE]
        seen = self.__dict__.setdefault("_skaters_seen", {})
        known = seen.get(key)
        if known is None or known[0] is not unit:
            if len(seen) > 1024:
                seen.clear()
            known = seen[key] = (unit, [
                p for p in unit
                if p.primary_position != PlayerPosition.GOALIE])
        return list(known[1])

    def _on_ice_goalie(self, team):
        for p in self._get_on_ice(team):
            if p.primary_position == PlayerPosition.GOALIE:
                return p
        return None

    def _archetype_spot(self, p, shape, adir, att_net, def_net, px, py):
        """Style spot for one skater, or None to keep the generic spot.

        The authoritative-position half of archetype differentiation:
        same role, same overall, different archetype -> different ice.
        Power forwards/grinders park at the crease, snipers find the
        circle, playmakers work the half-boards, two-way forwards stay
        high as the safety, offensive D walk in/pinch, shutdown D hold
        the point and gap tight, puck-movers retrieve on the breakout
        while stay-at-home D guard the weak post. The visualizer reads
        the same profile (player_archetypes.style_profile) for its
        formation targets, so watched and authoritative shapes agree.
        """
        try:
            arch = self._arch(p)
            role = self._ppos_role(p)
            _cx, cy = self._ppos_get(p)
            lane_lo = cy < 42.5
            shy = 22.0 if py < 42.5 else 63.0
            why = 63.0 if py < 42.5 else 22.0
            if shape == "attack":
                if role != "D" and self._tendency(p, "net_front") >= 1.25:
                    return (att_net - 13 * adir,
                            36.0 if lane_lo else 49.0, "net_front")
                if arch == "Sniper":
                    return (att_net - 27 * adir,
                            27.0 if lane_lo else 58.0, "slot")
                if arch == "Playmaker":
                    return (att_net - 33 * adir,
                            20.0 if lane_lo else 65.0, "half_boards")
                if arch == "Two-Way Forward":
                    return (att_net - 41 * adir, 42.5, "slot")
                if arch == "Offensive Defenseman":
                    return (att_net - 41 * adir,
                            30.0 if lane_lo else 55.0, "point")
                if arch == "Puck-Moving Defenseman":
                    return (att_net - 47 * adir,
                            30.0 if lane_lo else 55.0, "point")
                if arch in ("Defensive Defenseman", "Physical Defenseman"):
                    return (att_net - 58 * adir,
                            30.0 if lane_lo else 55.0, "point")
                if arch == "Two-Way Defenseman":
                    return (att_net - 51 * adir,
                            30.0 if lane_lo else 55.0, "point")
            elif shape == "breakout":
                if role == "D" and self._tendency(p, "breakout") >= 1.30:
                    return (def_net + 9 * adir,
                            max(18.0, min(67.0, py)), "outlet")
                if role == "D" and self._tendency(p, "breakout") <= 0.85:
                    return (def_net + 13 * adir,
                            36.0 if lane_lo else 49.0, "slot_coverage")
                if arch == "Sniper":
                    return (def_net + 52 * adir,
                            22.0 if lane_lo else 63.0, "outlet")
                if arch == "Playmaker" and role == "C":
                    return (def_net + 17 * adir, 42.5, "outlet")
                if arch == "Grinder":
                    return (def_net + 30 * adir, shy, "outlet")
            elif shape == "dzone":
                if arch in ("Defensive Defenseman", "Physical Defenseman",
                            "Two-Way Defenseman"):
                    return (def_net + 12 * adir,
                            36.0 if lane_lo else 49.0, "slot_coverage")
                if arch in ("Offensive Defenseman",
                            "Puck-Moving Defenseman"):
                    return (def_net + 27 * adir, why, "outlet")
                if arch in ("Two-Way Forward", "Grinder"):
                    return (def_net + 35 * adir, shy, "point_coverage")
                if arch == "Sniper":
                    return (def_net + 47 * adir, why, "lane")
                if arch == "Power Forward":
                    return (def_net + 20 * adir, 42.5, "low_support")
            elif shape == "forecheck":
                if arch == "Offensive Defenseman":
                    return (px - 22 * adir, shy, "d_gap")
                if arch in ("Defensive Defenseman", "Physical Defenseman"):
                    return (px - 38 * adir,
                            32.0 if lane_lo else 53.0, "d_gap")
            else:  # neutral
                if arch in ("Offensive Defenseman",
                            "Puck-Moving Defenseman"):
                    return (px - 5 * adir,
                            32.0 if lane_lo else 53.0, "lane")
                if arch in ("Defensive Defenseman", "Physical Defenseman"):
                    return (px - 21 * adir,
                            32.0 if lane_lo else 53.0, "d_gap")
                if arch == "Sniper":
                    return (px + 17 * adir,
                            25.0 if lane_lo else 60.0, "lane")
                if arch == "Grinder":
                    return (px + 6 * adir, shy, "f1_pressure")
                if arch == "Playmaker":
                    return (px - 2 * adir, 42.5, "lane")
        except Exception:
            return None
        return None

    def _shape_positions(self, attacking_team, puck=None):
        """Position both on-ice units for the current situation.

        attacking_team: team with possession (or pressing). puck: (x, y).
        Shapes: attack (ozone setup), breakout (own end), neutral,
        dzone (defending), forecheck (2-1-2 with F1/F2/F3 by proximity).
        """
        self._ppos_ensure()
        if puck is None:
            puck = self.puck_pos
        px, py = puck
        defending_team = (self.away_team if attacking_team is self.home_team
                          else self.home_team)
        carrier = getattr(self, "possession_player", None)
        carrier_id = getattr(carrier, "id", None)

        for team in (attacking_team, defending_team):
            is_att = (team == attacking_team)
            adir = 1 if team is self.home_team else -1  # direction team attacks
            att_net = 189.0 if adir == 1 else 11.0     # net this team attacks
            def_net = 11.0 if adir == 1 else 189.0     # net this team defends
            # where is the puck relative to this team?
            deep_off = (adir == 1 and px > 125) or (adir == -1 and px < 75)
            deep_def = (adir == 1 and px < 75) or (adir == -1 and px > 125)
            if is_att:
                shape = "attack" if deep_off else ("breakout" if deep_def else "neutral")
            else:
                shape = "dzone" if deep_def else ("forecheck" if deep_off else "neutral")
            # Team phase: the plan everyone is executing. Special-teams
            # check: if we have more skaters, it's a power play.
            n_us = len(self._on_ice_skaters(team))
            n_them = len(self._on_ice_skaters(attacking_team if not is_att
                                              else defending_team))
            is_pp = n_us > n_them
            is_pk = n_us < n_them
            if shape == "attack":
                phase = "pp_setup" if is_pp else "oz_attack"
            elif shape == "dzone":
                phase = "pk_coverage" if is_pk else "dz_coverage"
            elif shape == "breakout":
                phase = "pp_breakout" if is_pp else "breakout"
            elif shape == "forecheck":
                phase = "pk_forecheck" if is_pk else "forecheck"
            else:
                phase = "nz_play"
            self.team_phases[team.team_name] = phase

            skaters = self._on_ice_skaters(team)
            by_role = {"C": [], "W": [], "D": []}
            for p in skaters:
                r = self._ppos_role(p)
                by_role["C" if r == "C" else "W" if r in ("LW", "RW") else "D"].append(p)
            centers, wings, ds = by_role["C"], by_role["W"], by_role["D"]

            spots = self._shape_spots(team, shape, adir, att_net,
                                      def_net, px, py)

            for p in centers[:1]:
                self._ppos_place(p, *spots["C"][0])
            for p, s in zip(wings, spots["W"]):
                self._ppos_place(p, *s)
            for p, s in zip(ds, spots["D"]):
                self._ppos_place(p, *s)
            # extras (odd-man units) fill nearest free spot
            extras = centers[1:] + wings[2:] + ds[2:]
            for p in extras:
                self._ppos_place(p, px - 18 * adir, 42.5)
            if shape == "forecheck":
                # Forecheck roles by proximity, shaped by the coach's tactic.
                # F1 is the nearest forward (not always the center).
                fwds = centers + wings
                by_dist = sorted(
                    fwds,
                    key=lambda p: self._ppos_dist(self._ppos_get(p), (px, py))
                    - (self._tendency(p, "forecheck") - 1.0) * 14.0
                    - (self._tendency(p, "hit") - 1.0) * 4.0)
                strong_y = 24.0 if py < 42.5 else 61.0
                weak_y = 61.0 if py < 42.5 else 24.0
                mid_side = -1.0 if py < 42.5 else 1.0  # angle from the middle
                fc = _forecheck_shape(team)
                if fc == "1-4":
                    # one checker contains from the middle, everyone else
                    # holds the neutral-zone wall (base spots above)
                    if by_dist:
                        self._ppos_place(by_dist[0], px - 6 * adir,
                                         py + mid_side * 4.0, jitter=1.2)
                        self._set_job(by_dist[0], "f1_contain")
                    for p in by_dist[1:]:
                        self._set_job(p, "nz_wall")
                elif fc == "1-2-2":
                    # F1 pressures, F2/F3 stagger through the middle, D back
                    if by_dist:
                        self._ppos_place(by_dist[0], px + 2 * adir,
                                         py + mid_side * 4.0, jitter=1.2)
                        self._set_job(by_dist[0], "f1_pressure")
                    if len(by_dist) > 1:
                        self._ppos_place(by_dist[1], px - 18 * adir,
                                         strong_y, jitter=1.5)
                        self._set_job(by_dist[1], "f2_support")
                    if len(by_dist) > 2:
                        self._ppos_place(by_dist[2], px - 18 * adir,
                                         weak_y, jitter=1.5)
                        self._set_job(by_dist[2], "f3_high")
                else:
                    # 2-1-2: F1 pressures the carrier from the middle
                    # (steering him to the boards), F2 supports on the
                    # strong side and kills the middle outlet, F3 stays
                    # high as the safety valve; D hold the line with gap.
                    if by_dist:
                        self._ppos_place(by_dist[0], px + 2 * adir,
                                         py + mid_side * 4.0, jitter=1.2)
                        self._set_job(by_dist[0], "f1_pressure")
                    if len(by_dist) > 1:
                        self._ppos_place(by_dist[1], px - 11 * adir,
                                         (py + strong_y) / 2.0, jitter=1.5)
                        self._set_job(by_dist[1], "f2_support")
                    if len(by_dist) > 2:
                        self._ppos_place(by_dist[2], px - 20 * adir,
                                         (py + weak_y) / 2.0, jitter=1.5)
                        self._set_job(by_dist[2], "f3_high")
                    ds_sorted = sorted(
                        ds, key=lambda p: abs(self._ppos_get(p)[1] - py))
                    if ds_sorted:
                        self._ppos_place(ds_sorted[0], px - 26 * adir,
                                         strong_y, jitter=1.5)
                    if len(ds_sorted) > 1:
                        self._ppos_place(ds_sorted[1], px - 30 * adir,
                                         42.5, jitter=1.5)
            # puck carrier skates with the puck
            if carrier_id and is_att:
                for p in skaters:
                    if p.id == carrier_id:
                        self._ppos_place(p, px, py, jitter=1.0)
            self._shape_tag_jobs(team, skaters, centers, wings, ds,
                                 shape, is_att, carrier_id)
            # Archetype style spots override the generic role spots
            # (carrier keeps the puck spot).
            for p in skaters:
                if is_att and carrier_id and p.id == carrier_id:
                    continue
                _spot = self._archetype_spot(p, shape, adir, att_net,
                                             def_net, px, py)
                if _spot is not None:
                    self._ppos_place(p, _spot[0], _spot[1], jitter=1.2)
                    self._set_job(p, _spot[2])
            # goalie holds his net, shuffling with the puck; depth and
            # puck-playing range follow his style (athletic challenges,
            # butterfly sits deep, puck-handler roams to play it).
            g = self._on_ice_goalie(team)
            if g is not None:
                try:
                    from player_archetypes import goalie_style as _gs
                    _gst = _gs(g)
                    _depth = (_gst["depth"] - 1.0) * 4.0
                    _roam = max(0.0, _gst["puckplay"] - 1.0) * 5.0 \
                        if deep_def else 0.0
                except Exception:
                    _depth = _roam = 0.0
                self._ppos_place(g, def_net + adir * (_depth + _roam),
                                 42.5 + max(-9.0, min(9.0, (py - 42.5) * 0.3)),
                                 jitter=0.5)

    def _shape_spots(self, team, shape, adir, att_net, def_net, px, py):
        # R21: verbatim extraction from _shape_positions (formation
        # spot table per shape/tactic). Pure computation, no RNG.
        if shape == "attack":
            # Offensive-zone formation follows the coach's tactic.
            off = getattr(team, "tactic_offense", "Spread")
            shy = 22.0 if py < 42.5 else 63.0   # strong-side y
            why = 63.0 if py < 42.5 else 22.0   # weak-side y
            if off == "Umbrella":
                # two D walk the blue line, C in the high slot, wingers low
                spots = {"C": [(att_net - 40 * adir, 42.5)],
                         "W": [(att_net - 22 * adir, 24.0),
                               (att_net - 22 * adir, 61.0)],
                         "D": [(att_net - 54 * adir, 30.0),
                               (att_net - 54 * adir, 55.0)]}
            elif off == "Overload":
                # numbers to the strong side: C + strong W + strong D low
                spots = {"C": [(att_net - 26 * adir, 42.5)],
                         "W": [(att_net - 24 * adir, shy),
                               (att_net - 44 * adir, why)],
                         "D": [(att_net - 40 * adir, shy),
                               (att_net - 54 * adir, 42.5)]}
            elif off == "Crash the Net":
                # two bodies on the doorstep, D bombing from the points
                spots = {"C": [(att_net - 14 * adir, 42.5)],
                         "W": [(att_net - 12 * adir, 38.0),
                               (att_net - 12 * adir, 47.0)],
                         "D": [(att_net - 50 * adir, 30.0),
                               (att_net - 50 * adir, 55.0)]}
            else:  # Spread: slot + wide wingers + active points
                spots = {"C": [(att_net - 24 * adir, 42.5)],
                         "W": [(att_net - 36 * adir, 22.0),
                               (att_net - 36 * adir, 63.0)],
                         "D": [(att_net - 54 * adir, 30.0),
                               (att_net - 54 * adir, 55.0)]}
        elif shape == "breakout":
            spots = {"C": [(def_net + 20 * adir, 42.5)],
                     "W": [(def_net + 34 * adir, 22.0), (def_net + 34 * adir, 63.0)],
                     "D": [(def_net + 8 * adir, 42.5), (def_net + 28 * adir, 42.5)]}
        elif shape == "dzone":
            # low-zone coverage: D tie up in front of the net, C gives
            # low support, strong-side W takes the point, weak-side W
            # collapses to the back door.
            shy = 24.0 if py < 42.5 else 61.0
            why = 61.0 if py < 42.5 else 24.0
            spots = {"C": [(def_net + 24 * adir, 42.5)],
                     "W": [(def_net + 40 * adir, shy),
                           (def_net + 30 * adir, why)],
                     "D": [(def_net + 13 * adir, 36.0),
                           (def_net + 13 * adir, 49.0)]}
        elif shape == "forecheck":
            # Forecheck shape follows the coach's tactic: 2-1-2 sends
            # two hunters deep, 1-2-2 keeps F2/F3 staggered, 1-4 drops
            # four back and concedes the zone. F1/F2/F3 roles are
            # assigned below by proximity.
            fc = _forecheck_shape(team)
            if fc == "1-4":
                spots = {"C": [(px - 26 * adir, 42.5)],
                         "W": [(px - 24 * adir, 28.0), (px - 24 * adir, 57.0)],
                         "D": [(px - 40 * adir, 32.0), (px - 40 * adir, 53.0)]}
            elif fc == "1-2-2":
                spots = {"C": [(px - 16 * adir, 42.5)],
                         "W": [(px - 18 * adir, 28.0), (px - 18 * adir, 57.0)],
                         "D": [(px - 32 * adir, 32.0), (px - 32 * adir, 53.0)]}
            else:  # 2-1-2
                spots = {"C": [(px - 10 * adir, 42.5)],
                         "W": [(px - 10 * adir, 28.0), (px - 10 * adir, 57.0)],
                         "D": [(px - 32 * adir, 32.0), (px - 32 * adir, 53.0)]}
        else:  # neutral: lanes stretched through the middle
            spots = {"C": [(px + 2 * adir, 42.5)],
                     "W": [(px + 10 * adir, 25.0), (px + 10 * adir, 60.0)],
                     "D": [(px - 14 * adir, 32.0), (px - 14 * adir, 53.0)]}
        return spots

    def _shape_tag_jobs(self, team, skaters, centers, wings, ds, shape,
                        is_att, carrier_id):
        # R21: verbatim extraction from _shape_positions (tactical
        # job tagging). No RNG.
        # Tag every skater's tactical job -- the sim-to-renderer
        # contract. The visualizer reads these to show INTENT
        # (what each player is trying to do), not just positions.
        if is_att:
            if shape == "attack":
                off = getattr(team, "tactic_offense", "Spread")
                for p in centers[:1]:
                    self._set_job(p, "net_front" if off == "Crash the Net"
                                  else "slot")
                for i, p in enumerate(wings[:2]):
                    if off == "Umbrella":
                        self._set_job(p, "half_boards")
                    elif off == "Overload":
                        self._set_job(p, "net_front" if i == 0
                                      else "half_boards")
                    elif off == "Crash the Net":
                        self._set_job(p, "net_front")
                    else:
                        self._set_job(p, "half_boards")
                for p in ds[:2]:
                    self._set_job(p, "point")
            elif shape == "breakout":
                for p in skaters:
                    if p.id != carrier_id:
                        self._set_job(p, "outlet")
            else:  # neutral: stretch lanes through the middle
                for p in skaters:
                    if p.id != carrier_id:
                        self._set_job(p, "lane")
            if carrier_id:
                for p in skaters:
                    if p.id == carrier_id:
                        self._set_job(p, "carrier")
        else:
            if shape == "dzone":
                for p in ds[:2]:
                    self._set_job(p, "slot_coverage")
                for p in centers[:1]:
                    self._set_job(p, "low_support")
                for p in wings[:2]:
                    self._set_job(p, "point_coverage")
            elif shape == "forecheck":
                for p in ds:
                    self._set_job(p, "d_gap")
                # F1/F2/F3 jobs set by proximity in the block above
            else:  # neutral: get back through the middle
                for p in skaters:
                    self._set_job(p, "backcheck")

    def _defense_tick(self, defending_team, mode="dzone"):
        """Keep the defending unit alive between whistles.

        _shape_positions only runs on turnovers and zone entries, so a
        long possession used to leave all five defenders standing frozen
        while the attack worked the puck around. This runs every tick:
        defenders adjust incrementally (capped stride, no teleporting) so
        the unit tracks the puck like real penalty-killers and checkers.

        mode="dzone": low-zone coverage -- nearest defender takes a step
        at the puck staying goal-side, the rest slide toward their
        coverage landmarks as the puck moves.
        mode="forecheck": press the breakout -- nearest forward hunts the
        carrier, the rest hold the forecheck structure.
        """
        self._ppos_ensure()
        px, py = self.puck_pos
        adir = 1 if defending_team is self.home_team else -1
        def_net = 11.0 if adir == 1 else 189.0
        skaters = self._on_ice_skaters(defending_team)
        if not skaters:
            return
        by_dist = sorted(skaters,
                         key=lambda p: self._ppos_dist(self._ppos_get(p),
                                                       (px, py)))

        def slide(p, tx, ty, max_step):
            x, y = self._ppos_get(p)
            dx, dy = tx - x, ty - y
            dist = math.hypot(dx, dy)
            if dist < 0.5:
                return
            step = min(dist, max_step)
            self.player_positions[p.id] = self._clamp_boards(
                x + dx / dist * step, y + dy / dist * step)

        if mode == "dzone":
            # coverage landmarks (mirror the "dzone" shape in
            # _shape_positions)
            shy = 24.0 if py < 42.5 else 61.0
            why = 61.0 if py < 42.5 else 24.0
            by_role = {"C": [], "W": [], "D": []}
            for p in skaters:
                r = self._ppos_role(p)
                by_role["C" if r == "C" else
                        "W" if r in ("LW", "RW") else "D"].append(p)
            targets = {}
            if by_role["C"]:
                targets[by_role["C"][0].id] = (def_net + 24 * adir, 42.5)
            ws = by_role["W"]
            if len(ws) > 0:
                targets[ws[0].id] = (def_net + 40 * adir, shy)
            if len(ws) > 1:
                targets[ws[1].id] = (def_net + 30 * adir, why)
            ds = by_role["D"]
            if len(ds) > 0:
                targets[ds[0].id] = (def_net + 13 * adir, 36.0)
            if len(ds) > 1:
                targets[ds[1].id] = (def_net + 13 * adir, 49.0)
            # nearest defender pressures: step at the puck but stay
            # goal-side (between the puck and his own net)
            pressurer = by_dist[0]
            px_, py_ = self._ppos_get(pressurer)
            ang = math.atan2(py_ - py, px_ - px)  # from puck to defender
            # Gap control: the tighter the danger, the tighter the gap.
            # A carrier in the slot gets stick-on-puck pressure (4 ft);
            # a perimeter carrier gets contained (7 ft). This is what
            # keeps shooters from walking in uncontested.
            puck_danger = abs(px - def_net)
            if puck_danger < 30.0:
                gap = 4.0  # high danger: stick on puck
            elif puck_danger < 50.0:
                gap = 5.5  # medium danger: close the gap
            else:
                gap = 7.0  # perimeter: contain
            # Attribute IQ: a smart defender (high defensive awareness +
            # anticipation) takes a tighter gap and closes faster; a low-IQ
            # defender gives the carrier room and reacts late. Same
            # situation, different defender, different pressure -- this is
            # what the ratings are for.
            diq = (pressurer.defensive_awareness + pressurer.anticipation) / 2.0
            gap *= 1.45 - (diq / 100.0) * 0.75   # elite ~0.70x, plug ~1.08x
            # Gap identity: shutdown D step up tight, offensive D
            # contain loose and protect against the beat.
            gap *= self._tendency(pressurer, "gap")
            close_mult = 0.75 + (diq / 100.0) * 0.55
            gx, gy = def_net, 42.5
            gang = math.atan2(gy - py, gx - px)
            tx = px + math.cos(gang) * gap
            ty = py + math.sin(gang) * gap
            # Faster close when dangerous -- the defender sprints to
            # engage, doesn't glide.
            close_speed = (12.0 if puck_danger < 30.0 else 9.0) * close_mult
            slide(pressurer, tx, ty, close_speed)
            self._set_job(pressurer, "pressure")
            # Shooting lane denial: the second-nearest defender gets
            # between the puck and the net -- actually in the lane, not
            # at a static landmark. This is the help that keeps point
            # shots and slot feeds from being clean looks.
            # Attribute IQ: reading the lane is a skill, and it's
            # graduated, not binary. A smart defender (awareness +
            # anticipation) gets all the way into the lane; an average
            # defender gets halfway there, late; a low-IQ defender
            # ball-watches and drifts to his landmark, leaving the lane
            # open.
            lane_defender = by_dist[1] if len(by_dist) > 1 else None
            read_q = 0.0
            if lane_defender is not None:
                # Beta8 scale fix: liq was a two-attribute SUM fed to a
                # 58..86 window, so read_q saturated at 1.0 for every
                # real defender.  Use the per-attribute average; an
                # average reader (75) gets halfway into the lane, an
                # elite reader (~89) gets all the way there.
                liq = ((lane_defender.defensive_awareness
                        + lane_defender.anticipation) / 2.0
                       + random.randint(-3, 3))
                read_q = max(0.0, min(1.0, (liq - 59.5) / 28.0))
            for p in skaters:
                if p.id == pressurer.id:
                    continue
                if lane_defender is not None and p.id == lane_defender.id:
                    # Lane spot: on the puck-to-net line, ~40% from puck
                    # toward net. Blend from his landmark by read quality.
                    gx, gy = def_net, 42.5
                    lx = px + (gx - px) * 0.4
                    ly = py + (gy - py) * 0.4
                    t = targets.get(p.id)
                    if t is not None and read_q < 1.0:
                        lx = t[0] + (lx - t[0]) * read_q
                        ly = t[1] + (ly - t[1]) * read_q
                    slide(p, lx, ly, 8.0)
                    self._set_job(p, "slot_coverage"
                                  if read_q >= 0.5 else "coverage")
                    continue
                t = targets.get(p.id)
                if t:
                    slide(p, t[0], t[1], 7.0)
                    if p.id not in self.player_jobs:
                        self._set_job(p, "coverage")
        else:  # forecheck
            # F1 hunts the carrier; the rest hold structure relative to
            # the puck so the forecheck breathes with the breakout.
            # Attribute IQ: a smart F1 (anticipation + defensive awareness)
            # takes a direct line at speed; a low-IQ F1 glides and the
            # carrier beats him wide.
            f1 = min(skaters, key=lambda p: self._ppos_dist(
                self._ppos_get(p), (px, py))
                - (self._tendency(p, "forecheck") - 1.0) * 14.0)
            f1_iq = (f1.defensive_awareness + f1.anticipation) / 2.0
            f1_speed = 10.0 * (0.75 + (f1_iq / 100.0) * 0.55) \
                * self._tendency(f1, "forecheck") ** 0.5
            slide(f1, px + 3 * adir, py, f1_speed)
            self._set_job(f1, "f1_pressure")
            for i, p in enumerate([q for q in by_dist if q is not f1], 1):
                # stagger back through the middle, strong side first
                sy = (24.0 if py < 42.5 else 61.0) if i % 2 == 1 else \
                     (61.0 if py < 42.5 else 24.0)
                slide(p, px - (10 + i * 6) * adir, (py + sy) / 2.0, 7.0)
                self._set_job(p, "f2_support" if i == 1 else "f3_high")
        self._emit_skate()

    def _offense_tick(self, attacking_team):
        """Keep the attacking unit alive between whistles.

        The companion to _defense_tick: while the puck cycles, off-puck
        attackers don't stand at fixed formation slots -- they read and
        react. Weak-side wingers drift toward the play, points walk the
        line, net-front battles for inside position. Runs every OZ tick
        so the attack breathes with the puck (the 4-10 Hz tactical
        reassessment from the FM/EHM model).
        """
        self._ppos_ensure()
        px, py = self.puck_pos
        adir = 1 if attacking_team is self.home_team else -1
        att_net = 189.0 if adir == 1 else 11.0
        carrier = getattr(self, "possession_player", None)
        carrier_id = getattr(carrier, "id", None)
        skaters = self._on_ice_skaters(attacking_team)
        if not skaters:
            return

        def slide(p, tx, ty, max_step):
            x, y = self._ppos_get(p)
            dx, dy = tx - x, ty - y
            dist = math.hypot(dx, dy)
            if dist < 0.5:
                return
            step = min(dist, max_step)
            self.player_positions[p.id] = self._clamp_boards(
                x + dx / dist * step, y + dy / dist * step)

        # Formation targets follow the coach's tactic, anchored to the
        # CURRENT puck (not where it was at zone entry).
        off = getattr(attacking_team, "tactic_offense", "Spread")
        shy = 22.0 if py < 42.5 else 63.0
        why = 63.0 if py < 42.5 else 22.0
        by_role = {"C": [], "W": [], "D": []}
        for p in skaters:
            r = self._ppos_role(p)
            by_role["C" if r == "C" else
                    "W" if r in ("LW", "RW") else "D"].append(p)
        targets = {}
        if off == "Umbrella":
            spots = {"C": [(att_net - 40 * adir, 42.5)],
                     "W": [(att_net - 22 * adir, 24.0),
                           (att_net - 22 * adir, 61.0)],
                     "D": [(att_net - 54 * adir, 30.0),
                           (att_net - 54 * adir, 55.0)]}
        elif off == "Overload":
            spots = {"C": [(att_net - 26 * adir, 42.5)],
                     "W": [(att_net - 24 * adir, shy),
                           (att_net - 44 * adir, why)],
                     "D": [(att_net - 40 * adir, shy),
                           (att_net - 54 * adir, 42.5)]}
        elif off == "Crash the Net":
            spots = {"C": [(att_net - 14 * adir, 42.5)],
                     "W": [(att_net - 12 * adir, 38.0),
                           (att_net - 12 * adir, 47.0)],
                     "D": [(att_net - 50 * adir, 30.0),
                           (att_net - 50 * adir, 55.0)]}
        else:  # Spread
            spots = {"C": [(att_net - 24 * adir, 42.5)],
                     "W": [(att_net - 36 * adir, 22.0),
                           (att_net - 36 * adir, 63.0)],
                     "D": [(att_net - 54 * adir, 30.0),
                           (att_net - 54 * adir, 55.0)]}
        # Nudge the strong-side spots toward the puck so the formation
        # tilts with the play instead of staying symmetric.
        for role in ("C", "W", "D"):
            for i, (sx, sy) in enumerate(spots[role]):
                # pull 15% toward the puck's y (but keep the net-front
                # man glued to the crease)
                if role == "C" and off == "Crash the Net":
                    continue
                spots[role][i] = (sx, sy + (py - sy) * 0.15)
        if by_role["C"]:
            targets[by_role["C"][0].id] = spots["C"][0]
        for i, p in enumerate(by_role["W"][:2]):
            targets[p.id] = spots["W"][i]
        for i, p in enumerate(by_role["D"][:2]):
            targets[p.id] = spots["D"][i]
        for p in skaters:
            _spot = self._archetype_spot(p, "attack", adir, att_net,
                                         att_net, px, py)
            if _spot is not None:
                targets[p.id] = (_spot[0], _spot[1])
        for p in skaters:
            if p.id == carrier_id:
                continue
            # Give-and-go: the passer cuts hard to the net, not to his
            # formation spot. This is the return-feed option.
            job = self.player_jobs.get(p.id, "")
            if job == "give_and_go":
                # Cut to the net: 12 ft out, toward the puck side.
                gx = att_net - 12 * adir
                gy = 42.5 + (py - 42.5) * 0.3
                slide(p, gx, gy, 10.0)
                # Clear the job once he's arrived (within 5 ft).
                px_, py_ = self._ppos_get(p)
                if math.hypot(px_ - gx, py_ - gy) < 5.0:
                    self.player_jobs.pop(p.id, None)
                continue
            t = targets.get(p.id)
            if t:
                # Points walk the line faster; net-front battles slower.
                step = 5.0 if job == "net_front" else 8.0
                slide(p, t[0], t[1], step)
        self._emit_skate()

    def _emit_skate(self, force=False):
        """Send position snapshot to visual listeners if anyone moved."""
        self._ppos_ensure()
        # A listener only watches: nothing below may move a player, draw a
        # random number or otherwise change the game.
        if not self.pbp_listeners or getattr(self, "_suppress_skate", False):
            return
        snap, changed = {}, force
        for team in (self.home_team, self.away_team):
            for p in self._get_on_ice(team):
                # No stale center-ice fallback: a skater with no
                # formation spot yet (e.g. just hopped over the boards)
                # waits by the bench until the next shape places him.
                x, y = self.player_positions.get(p.id, (100.0, 8.0))
                snap[p.id] = (round(x, 1), round(y, 1))
                old = self._last_skate_sent.get(p.id)
                if old is None or abs(old[0] - x) > 1 or abs(old[1] - y) > 1:
                    changed = True
        if changed:
            self._last_skate_sent = dict(snap)
            carrier = getattr(self, "possession_player", None)
            # Authoritative on-ice units: the visualizer syncs its dots to
            # the sim's stored units (the same lists game logic uses for
            # shots, passes, and stats) so the players on screen are the
            # sim's actual players.
            def _skater_ids(team):
                return [p.id for p in self._get_on_ice(team)
                        if p.primary_position != PlayerPosition.GOALIE]
            self._emit_pbp("skate", positions=snap,
                           puck=(round(self.puck_pos[0], 1), round(self.puck_pos[1], 1)),
                           possession_player=getattr(carrier, "id", None),
                           on_ice_home=_skater_ids(self.home_team),
                           on_ice_away=_skater_ids(self.away_team),
                           jobs=dict(self.player_jobs),
                           phases=dict(self.team_phases))

    def _faceoff_formation(self, winner, zone, dot=None):
        """Line everyone up for the draw, then tell the visual sim.

        dot: explicit (dx, dy) faceoff spot from _faceoff_location; falls
        back to the old zone-based heuristic when not provided.
        """
        self._ppos_ensure()
        wdir = 1 if winner is self.home_team else -1   # direction winner attacks
        wnet = 189.0 if wdir == 1 else 11.0
        if dot is not None:
            dx, dy = dot
        elif zone == FaceoffZone.NEUTRAL_ZONE:
            # dot: neutral -> center ice; else the relevant end-zone dot
            dx, dy = 100.0, 42.5
        else:
            # offensive-zone draw ~20 ft outside the attacked net, else own end
            nx = wnet - 20 * wdir if zone == FaceoffZone.OFFENSIVE_ZONE else (11.0 if wdir == 1 else 189.0) + 20 * wdir
            dx, dy = nx, random.choice((20.5, 64.5))
        loser = self.away_team if winner is self.home_team else self.home_team
        for team in (winner, loser):
            won = (team == winner)
            tdir = wdir if won else -wdir
            skaters = self._on_ice_skaters(team)
            centers = [p for p in skaters if self._ppos_role(p) == "C"]
            wings = [p for p in skaters if self._ppos_role(p) in ("LW", "RW")]
            ds = [p for p in skaters if self._ppos_role(p) == "D"]
            if centers:
                self._ppos_place(centers[0], dx - (2 if won else -2), dy, jitter=0.5)
            for p, s in zip(wings, (-9, 9)):
                self._ppos_place(p, dx + (0 if won else 6 * tdir), dy + s, jitter=1.0)
            for p, s in zip(ds, (30, 55)):
                # D hold back toward their own end
                own = 11.0 if team is self.home_team else 189.0
                bx = dx + (24 if (own < dx) else -24)
                self._ppos_place(p, bx, s, jitter=1.5)
            for p in centers[1:] + wings[2:] + ds[2:]:
                self._ppos_place(p, dx + 18 * tdir, 42.5)
            g = self._on_ice_goalie(team)
            if g is not None:
                own = 11.0 if team is self.home_team else 189.0
                self._ppos_place(g, own, 42.5, jitter=0.5)
        self.puck_pos = self._clamp_boards(dx, dy)
        self._emit_skate(force=True)

    def _nearest_defender(self, player, defenders):
        px, py = self._ppos_get(player)
        best, bd = None, 1e9
        for d in defenders:
            dd = self._ppos_dist((px, py), self._ppos_get(d))
            if dd < bd:
                best, bd = d, dd
        return best, bd

    def _attempt_pass(self, passer, attacking_team, defending_team, kind="cycle",
                      safe=False):
        """A real pass with off-puck play.

        Each potential receiver first battles his coverage to get open
        (offensive awareness + agility vs defensive awareness + anticipation).
        Winners shake to space; the passer then picks a target and the pass
        is completed or picked off. Returns the receiver, the interceptor,
        or None. safe=True marks routine puck movement (perimeter, D-to-D)
        that pros complete at a very high rate.
        """
        self._ppos_ensure()
        mates = [p for p in self._on_ice_skaters(attacking_team) if p.id != passer.id]
        if not mates:
            return None
        self._touch_book(attacking_team, passer)
        defenders = self._on_ice_skaters(defending_team)
        adir = 1 if attacking_team is self.home_team else -1
        att_net = 189.0 if adir == 1 else 11.0
        px, py = self._ppos_get(passer)

        cands, pressurer = self._pass_candidates(
            passer, mates, defenders, kind, adir, att_net, px, py)
        # decision_making, previously unused anywhere in the sim: low-IQ
        # passers sometimes just make the wrong read and throw it into
        # coverage -- the forced pass that gets picked. Attributes are 1-100.
        dm = getattr(passer, "decision_making", 60)
        force_prob = max(0.0, (70.0 - dm) / 70.0) * 0.20
        covered = [c for c in cands[1:] if not c[6]]
        if covered and random.random() < force_prob:
            _, receiver, rx, ry, nd, dd, got_open = max(
                covered, key=lambda t: t[0])
        else:
            _, receiver, rx, ry, nd, dd, got_open = cands[0]

        # --- pass execution ---
        # NHL-authentic: the passer's job is to put it on the tape. Routine
        # puck movement (safe=True: D-to-D, low-to-high, around the wall)
        # is completed at a very high rate -- failures come from defenders
        # reading the lane and making a play, not from random incompetence.
        lane_pressure = max(0.0, 10.0 - dd) if nd is not None else 0.0
        # Composure: a calm passer (high composure) still puts it on the
        # tape with a checker in his face; a rattled passer sails it.
        # This is the pressure half of the passing attribute story.
        pressure_bite = lane_pressure * 3.0 * (
            1.3 - (passer.composure / 100.0) * 0.6)
        # Beta8 factor parity: passing entered at 0.7pp per attribute
        # point on every setup pass, so a uniform +8 roster compounded
        # through 2-3 touches before the shot gate.  Recentre the same
        # completion level at passing=75 with a flatter talent slope.
        # Beta13 laneB: completion slope 0.45 -> 0.30pp/attr, centre
        # pivoted near the measured mean (54 + 0.30*70 = 75).
        # Setup passes compound ~2.15x per OZ tick; structure/lane
        # pressure (dd, composure) carries more of the outcome.
        q = (54.0 + passer.passing
             * self._familiarity_factor(passer, attacking_team) * 0.30
             + min(dd, 10.0) * 1.2 - pressure_bite)
        if safe:
            q += 14
        # Trait: Playmakers complete more passes
        q *= self._trait(passer, "pass_success_mult")
        q = max(10.0, min(98.0 if safe else 95.0, q))
        completed = random.uniform(0, 100) < q
        interceptor = None
        if not completed and defenders:
            mid = ((px + rx) / 2.0, (py + ry) / 2.0)
            interceptor = min(defenders,
                              key=lambda d: self._ppos_dist(mid, self._ppos_get(d)))

        self._emit_pbp("pass",
                       passer=passer, receiver=receiver,
                       passer_pos=(round(px, 1), round(py, 1)),
                       receiver_pos=(round(rx, 1), round(ry, 1)),
                       completed=completed, got_open=got_open,
                       interceptor=interceptor,
                       # Causal intervention: the visualizer shows the
                       # defender reading THIS lane with THIS much pressure,
                       # not a random dice failure.
                       lane_pressure=round(lane_pressure, 1),
                       intervention_type=("interception" if interceptor is not None
                                          else "missed"),
                       attacking_team=attacking_team.team_name,
                       kind=kind)
        if completed:
            self._touch_book(attacking_team, receiver)
            self.possession_player = receiver
            self.puck_pos = self._clamp_boards(rx, ry)
            # Give-and-go: the passer cuts to the net after dishing.
            # This creates the return-feed option and is the most
            # recognizable playmaking movement in hockey.
            if kind in ("attack", "cycle"):
                self._set_job(passer, "give_and_go")
                # Attribute IQ: does his checker pick up the cut? The
                # checker's defensive awareness + anticipation against the
                # cutter's offensive awareness + agility. A smart checker
                # stays with the cutter; a low-IQ checker ball-watches the
                # puck and the cutter gets a step -- the backdoor. The
                # next pass read will treat a lost cutter as open.
                _cut_margin = 99
                if pressurer is not None:
                    _cut_margin = self._battle_margin(
                        (passer.offensive_awareness + passer.agility)
                        * self._energy_mult(passer),
                        (pressurer.defensive_awareness
                         + pressurer.anticipation)
                        * self._energy_mult(pressurer), 8, 0.14,
                        intercept=-1.6)
                if _cut_margin > 4:
                    self._lost_coverage_ids.add(passer.id)
            self._emit_skate()
            return receiver
        # Pass9 laneB B2b: failed wall pass under lane pressure
        # deflects over the glass (spatial pass-deflection /
        # wall-seal stoppage class) instead of an interception
        # turnover. Default P=0: no draw, legacy exact.
        _og_p = float(getattr(self, "PASS_DEFLECT_OG_P", 0.0)
                      or 0.0)
        # Wall gate >18: bulk positions are compressed
        # (|py-42.5| mean 8.8, p90 18.4; pass9 amendment 2) --
        # outer-decile wall pass, spatial |y|>26 equivalent.
        if (_og_p and abs(py - 42.5) > 18.0
                and lane_pressure > 0
                and random.random() < _og_p * lane_pressure / 10.0):
            self._pass_deflect_og_count = getattr(
                self, "_pass_deflect_og_count", 0) + 1
            self.over_glass_called = getattr(
                self, "over_glass_called", 0) + 1
            self._log_event(
                "Pass deflected over the glass -- out of play, "
                f"faceoff in the {defending_team.team_name} zone.",
                "STOPPAGE")
            self._emit_pbp("puck_over_glass",
                           team=attacking_team.team_name,
                           offending_team=defending_team.team_name,
                           cause="pass_deflection")
            self._forced_faceoff_team = defending_team
            self.possession_team = self._resolve_faceoff(
                reason="over_glass", offending_team=defending_team)
            self.current_situation = self._get_current_situation()
            self._emit_skate()
            return interceptor
        if interceptor is not None:
            self._touch_book(defending_team, interceptor)
            self._resolve_turnover(passer, interceptor, TurnoverType.INTERCEPTION)
        else:
            self._turnover_possession(defending_team)
        self._emit_skate()
        return interceptor

    def _pass_candidates(self, passer, mates, defenders, kind, adir,
                         att_net, px, py):
        # R21: verbatim extraction from _attempt_pass (off-puck battle
        # + receiver scoring). RNG call order unchanged: per-mate
        # _battle_margin / _ppos_place jitter / random.uniform in the
        # original mate order. Returns (cands, pressurer).
        # --- off-puck battle: get open ---
        # Playmaking: identify the pressurer (defender on the puck). If
        # he's committed to the carrier, his man is open by scheme -- the
        # fundamental draw-and-dish of hockey offense.
        pressurer, press_dist = self._nearest_defender(passer, defenders)
        # Backdoor cuts: consumed on this read -- the return feed is now
        # or never. A cut older than one pass is stale.
        backdoor_ids = set(self._lost_coverage_ids)
        self._lost_coverage_ids.clear()
        cands = []
        for m in mates:
            mx, my = self._ppos_get(m)
            nd, dd = self._nearest_defender(m, defenders)
            _open_margin = (self._battle_margin(
                (m.offensive_awareness + m.agility)
                * self._energy_mult(m),
                (nd.defensive_awareness + nd.anticipation)
                * self._energy_mult(nd), 10, 0.14,
                intercept=-2.0) if nd is not None else 99)
            # Scheme-open: if your checker is the pressurer (he left you
            # to hunt the puck), you're open without beating anyone.
            scheme_open = (nd is not None and pressurer is not None
                           and nd.id == pressurer.id and press_dist < 8.0)
            # Backdoor: this cutter lost his checker on the give-and-go.
            backdoor = m.id in backdoor_ids
            if scheme_open or backdoor:
                # The checker committed -- you're wide open.
                got_open = True
            else:
                got_open = _open_margin > 0
            if got_open and nd is not None:
                # shake the checker: step away into space, drift dangerous
                nx_, ny_ = self._ppos_get(nd)
                ang = math.atan2(my - ny_, mx - nx_)
                mx2 = mx + math.cos(ang) * 7 + (adir * 4 if kind in ("cycle", "attack") else 0)
                my2 = my + math.sin(ang) * 7
                self._ppos_place(m, mx2, my2, jitter=1.0)
                mx, my = self.player_positions[m.id]
                dd = self._ppos_dist((mx, my), self._ppos_get(nd))
            fwd = (mx - px) * adir
            danger = -abs(mx - att_net) / 10.0
            # Playmaking bonuses: reward the hockey play, not just the safe one.
            # Attribute IQ: the PASSER's vision and offensive awareness gate
            # whether he even sees the play. A 96-vision playmaker hits the
            # seam and the draw-and-dish; a 46-vision plug doesn't register
            # the open man and dishes to the safe perimeter option. Same
            # ice, different brain, different pass.
            pv = (passer.vision + passer.offensive_awareness) / 2.0
            play_mult = max(0.5, min(1.4, pv / 70.0))
            play_mult *= self._tendency(passer, "pass") ** 0.5
            playmaking = 0.0
            if scheme_open:
                # Draw-and-dish: hit the man whose checker committed.
                playmaking += 12.0 * play_mult
            if backdoor:
                # Backdoor cut: his checker lost him -- the return feed.
                playmaking += 8.0 * play_mult
            # Seam pass: cross the middle (royal road) to danger.
            crosses_middle = (py - 42.5) * (my - 42.5) < 0
            receiver_danger = abs(mx - att_net)
            if crosses_middle and receiver_danger < 35.0:
                playmaking += 10.0 * play_mult
            # Weak-side exploit: puck on one side, open man on the other.
            weak_side = (py < 42.5) != (my < 42.5)
            if weak_side and dd > 10.0 and receiver_danger < 40.0:
                playmaking += 8.0 * play_mult
            # Smart passers don't force it into coverage; low-IQ passers
            # don't discriminate -- the pass goes where it goes.
            force_penalty = (pv / 100.0) * 8.0 if not (got_open or scheme_open) else 0.0
            # Feed the finisher: snipers get found in the slot, power
            # forwards get found at the crease.
            _feed = (self._tendency(m, "shoot") - 1.0) * 3.0
            if receiver_danger < 22.0:
                _feed += (self._tendency(m, "net_front") - 1.0) * 3.0
            score = ((14 if got_open else 0) + dd * 0.6 + fwd * 0.25 + danger
                     + playmaking - force_penalty + _feed
                     + random.uniform(0, 4))
            cands.append((score, m, mx, my, nd, dd, got_open))
        cands.sort(key=lambda t: -t[0])
        return cands, pressurer

    def _is_on_penalty_kill(self, player):
        """Check if player is on penalty kill."""
        team = self.home_team if player in self.home_on_ice else self.away_team
        opposing_team = self.away_team if team is self.home_team else self.home_team
        
        return (len(self._manpower_penalties(team))
                > len(self._manpower_penalties(opposing_team)))

    def _is_on_power_play(self, player):
        """Check if player is on power play."""
        team = self.home_team if player in self.home_on_ice else self.away_team
        opposing_team = self.away_team if team is self.home_team else self.home_team
        
        # Man-advantage = OPPONENT's box fuller (was inverted: identical
        # to _is_on_penalty_kill, so PP skaters drained at PK rate).
        return (len(self._manpower_penalties(opposing_team))
                > len(self._manpower_penalties(team)))
        """Determines and resolves the next gameplay event."""
        attacking_skaters = [p for p in self._get_on_ice(attacking_team) if p.primary_position != PlayerPosition.GOALIE]
        defending_skaters = [p for p in self._get_on_ice(defending_team) if p.primary_position != PlayerPosition.GOALIE]

        if not attacking_skaters or not defending_skaters:
            return "Turnover", self._resolve_faceoff(reason="stoppage")

        attacker = random.choice(attacking_skaters)
        # the 1v1 battle is against the nearest checker, not a random
        # defender across the ice
        defender, _ = self._nearest_defender(attacker, defending_skaters)
        if defender is None:
            defender = random.choice(defending_skaters)

        if self._battle_margin(
                attacker.skating + attacker.deking
                + attacker.offensive_awareness,
                defender.checking + defender.strength
                + defender.defensive_awareness,
                10, 0.22, intercept=-5.4) > 0:
            self._resolve_scoring_chance(attacker, attacking_team, defending_team)
            return "Scoring Chance", attacking_team 
        else:
            # Installed systems: undisciplined teams foul more when they
            # lose the 1v1 battle.
            try:
                import tactics as _txd
                _disc = self._tactics(
                    defending_team).get("discipline", 1.0)
            except Exception:
                _disc = 1.0
            if random.random() < (defender.hitting_tendency / 1000.0) * max(0.5, min(1.5, 2.0 - _disc)) and (100 - defender.discipline) / 5 > random.randint(1, 20):
                self._resolve_penalty(defender, defending_team)
                return "Penalty", attacking_team 
            
            self._log_event(f"{defender.full_name} breaks up the play.", "TURNOVER")
            return "Turnover", defending_team

    def _resolve_scoring_chance(self, shooter, attacking_team, defending_team):
        """
        Stage 1 Enhancement: Resolves a shot attempt with detailed tracking.
        Determines shot type, location, quality, and whether it's blocked, missed, or on goal.
        """
        # IQ: shots come from inside the blue line, basically always. A
        # shooter caught outside the offensive zone makes a hockey play --
        # moves the puck -- instead of firing a prayer from distance.
        _px, _py = self._ppos_get(shooter)
        _in_zone = (_px >= 124.0) if attacking_team is self.home_team \
            else (_px <= 76.0)
        if not _in_zone:
            # Scoring retune 2026-12-23: the weighted shooter draw ignores
            # position, so ~13 chances/team/game died here when the drawn
            # shooter was standing outside the blue line -- a positional-
            # model artifact, not a hockey decision (the puck is already
            # in the OZ; somebody in there takes the shot). Re-draw the
            # shooter from the in-zone skaters with the same shoot
            # weights. Only when NOBODY is in the zone does the old
            # move-the-puck behaviour stand.
            _pool = []
            for _p in self._get_on_ice(attacking_team):
                if _p.primary_position == PlayerPosition.GOALIE:
                    continue
                _qx, _qy = self._ppos_get(_p)
                if ((_qx >= 124.0) if attacking_team is self.home_team
                        else (_qx <= 76.0)):
                    _pool.append(_p)
            if _pool:
                shooter = self._weighted_skater_choice(_pool, "shoot")
            else:
                self._attempt_pass(shooter, attacking_team, defending_team,
                                   kind="cycle", safe=True)
                return

        # Determine shot location based on player position and situation
        shot_location = self._determine_shot_location(shooter, attacking_team)

        # Positional honesty: the shooter has the puck at his spot when he
        # lets it go -- he skated there as the chance developed.
        _sx, _sy = self._shot_spot_coords(shot_location, attacking_team)
        self._ppos_place(shooter, _sx, _sy, jitter=2.0)
        _sx, _sy = self._ppos_get(shooter)
        self.possession_player = shooter
        self.possession_team = attacking_team
        self.puck_pos = self._clamp_boards(_sx, _sy)
        self._emit_skate()
        
        # Calculate distance from goal (affects shot quality)
        distance = self._calculate_shot_distance(shot_location)

        # Determine shot type based on player attributes and situation
        shot_type = self._determine_shot_type(
            shooter, shot_location, distance,
            attacking_team=attacking_team)

        # Calculate shot quality (high/medium/low danger)
        # Defensive pressure matters: a defender in your face (within
        # 6 ft) rushes the release and cuts the quality. Wide open
        # looks get the full quality.
        sx, sy = self._ppos_get(shooter)
        defenders = self._on_ice_skaters(defending_team)
        pressurer = min(
            defenders,
            key=lambda d: self._ppos_dist((sx, sy), self._ppos_get(d)),
            default=None)
        pressure_dist = (self._ppos_dist((sx, sy), self._ppos_get(pressurer))
                         if pressurer is not None else 30.0)
        shot_quality, quality_factor = self._calculate_shot_quality(
            shot_location, distance, shot_type, attacking_team, shooter,
            pressure_dist=pressure_dist, pressurer=pressurer)

        # Grade with full info (shot type + pressure known) -- the
        # shared A/B/C decision both engines use. Blocked/missed
        # attempts are chances too and record this grade.
        chance_grade = self._roll_chance_grade(
            shot_location, shot_type, shooter, attacking_team,
            defending_team, pressurer=pressurer,
            pressure_dist=pressure_dist)

        # Shot fate (D11 landed 2026-12-23): ONE shared block/miss
        # decision (mesh_system.shot_fate), live inputs from this
        # engine, level calibrated to preserve GameSim's measured
        # block/miss rates. Replaces the bespoke location-table block
        # + quality-bucket miss paths.
        _fate = self._resolve_shot_fate(shooter, defending_team,
                                        shot_location, chance_grade,
                                        distance)
        if _fate.fate == "blocked":
            self._handle_blocked_shot(shooter, _fate.blocker,
                                      attacking_team, defending_team)
            # Module 04: blocked attempts still count as shot attempts.
            self._analytics_record_shot(shooter, attacking_team,
                                        defending_team, shot_location,
                                        distance, None, 0.0,
                                        grade=chance_grade)
            self._analytics_tag_shot("blocked")
            self._record_chance_grade(shooter, chance_grade, False)
            return
        if _fate.fate == "missed":
            self._handle_missed_shot(shooter, attacking_team,
                                     shot_location, shot_type)
            self._record_chance_grade(shooter, chance_grade, False)
            return

        # Fouled from behind on a clear breakaway -> penalty shot
        # (rare, ~NHL rate). After fate: a blocked/missed breakaway
        # attempt already resolved as an attempt.
        if shot_type == ShotType.BREAKAWAY and random.random() < 0.010:
            defending_skaters = [p for p in self._get_on_ice(defending_team)
                                 if p.primary_position != PlayerPosition.GOALIE]
            if defending_skaters:
                fouler = random.choice(defending_skaters)
                self._resolve_penalty_shot(shooter, attacking_team, defending_team, fouler)
                return

        # Shot is on goal - resolve against goalie
        self._resolve_shot_on_goal(shooter, attacking_team, defending_team, shot_type, shot_location, shot_quality, distance, grade=chance_grade)

    def _determine_shot_location(self, shooter, attacking_team):
        """Determine where the shot is taken from based on player position and game flow."""
        # Base mix mirrors NHL shot-location data: ~22% point, ~30% slot,
        # ~24% circles, ~20% wings/perimeter, ~4% crease.
        # Scoring retune 2026-12-23: grade-mix shift toward the slot.
        # The old mix (22% point / 20% wings before position multipliers,
        # D point x3 on top) graded ~38% of attempts C; NHL shot maps put
        # the bulk of attempts in the slot/circles with point shots the
        # minority. Point/perimeter mass moves to high/low slot + crease.
        location_weights = {
            ShotLocation.HIGH_SLOT: 0.20,
            ShotLocation.LOW_SLOT: 0.21,
            ShotLocation.LEFT_CIRCLE: 0.12,
            ShotLocation.RIGHT_CIRCLE: 0.12,
            ShotLocation.POINT: 0.12,
            ShotLocation.LEFT_WING: 0.07,
            ShotLocation.RIGHT_WING: 0.07,
            ShotLocation.CREASE: 0.09
        }
        
        # Adjust weights based on player position
        if shooter.primary_position in DEFENSEMEN_POSITIONS:
            location_weights[ShotLocation.POINT] *= 3
            location_weights[ShotLocation.HIGH_SLOT] *= 0.5
        elif shooter.primary_position == PlayerPosition.CENTER:
            location_weights[ShotLocation.HIGH_SLOT] *= 1.5
            location_weights[ShotLocation.LOW_SLOT] *= 1.3

        # Coach's offensive formation shapes where shots come from.
        off = getattr(attacking_team, "tactic_offense", "Spread")
        if off == "Umbrella":
            location_weights[ShotLocation.POINT] *= 1.8
            location_weights[ShotLocation.HIGH_SLOT] *= 1.2
        elif off == "Overload":
            location_weights[ShotLocation.LOW_SLOT] *= 1.5
            location_weights[ShotLocation.LEFT_CIRCLE] *= 1.2
            location_weights[ShotLocation.RIGHT_CIRCLE] *= 1.2
        elif off == "Crash the Net":
            location_weights[ShotLocation.POINT] *= 1.3
            location_weights[ShotLocation.CREASE] *= 2.5
            location_weights[ShotLocation.LOW_SLOT] *= 1.3

        # E1: on the power play, the PP formation overrides the ES shape.
        # The installed whiteboard system (tactics.py) is the authority;
        # the legacy tactic_pp attribute was never written by any UI, so
        # every PP shot map was umbrella regardless of the coach's system
        # (differentiation gate 2026-12-24).
        if self._special_unit_active(attacking_team, 'PP'):
            try:
                import tactics as _txpp
                pp = _txpp.team_tactics(attacking_team).get("pp", "umbrella")
            except Exception:
                pp = getattr(attacking_team, "tactic_pp", "umbrella")
            # Scoring retune 2026-12-23: a modern PP shoots from the
            # flanks/slot (one-timers, bumper, net-front), not mostly
            # point bombs -- the old umbrella point x1.6 graded PP
            # chances like EV perimeter looks and capped PP% near 8-10.
            if pp == "umbrella":
                location_weights[ShotLocation.POINT] *= 0.7
                location_weights[ShotLocation.HIGH_SLOT] *= 1.5
                location_weights[ShotLocation.LOW_SLOT] *= 1.6
                location_weights[ShotLocation.CREASE] *= 1.4
                location_weights[ShotLocation.LEFT_CIRCLE] *= 1.5
                location_weights[ShotLocation.RIGHT_CIRCLE] *= 1.5
            elif pp in ("net_crash", "funnel"):
                # Two bodies on the goalie: crease/low-slot jam plays.
                location_weights[ShotLocation.CREASE] *= 2.2
                location_weights[ShotLocation.LOW_SLOT] *= 1.7
                location_weights[ShotLocation.HIGH_SLOT] *= 1.2
                location_weights[ShotLocation.POINT] *= 0.8
            elif pp == "one_three_one":
                # Flank one-timers + bumper, QB distributes from the top.
                location_weights[ShotLocation.LEFT_CIRCLE] *= 1.7
                location_weights[ShotLocation.RIGHT_CIRCLE] *= 1.7
                location_weights[ShotLocation.HIGH_SLOT] *= 1.5
                location_weights[ShotLocation.LOW_SLOT] *= 1.2
                location_weights[ShotLocation.POINT] *= 0.7
            elif pp == "shoot_first":
                # Point barrage: volume from the blue line, traffic tips.
                location_weights[ShotLocation.POINT] *= 1.9
                location_weights[ShotLocation.CREASE] *= 1.5
                location_weights[ShotLocation.LOW_SLOT] *= 1.2
            elif pp == "overload":
                # Stacked side: low-slot seam + backdoor circle.
                location_weights[ShotLocation.LOW_SLOT] *= 1.8
                location_weights[ShotLocation.LEFT_CIRCLE] *= 1.4
                location_weights[ShotLocation.RIGHT_CIRCLE] *= 1.4
                location_weights[ShotLocation.CREASE] *= 1.3
            elif pp == "spread":
                # Two D up top: point lanes, space down low.
                location_weights[ShotLocation.POINT] *= 1.6
                location_weights[ShotLocation.HIGH_SLOT] *= 1.2
                location_weights[ShotLocation.LOW_SLOT] *= 1.1
            elif pp == "motion":
                # Rotation opens the slot; nobody camps the point.
                location_weights[ShotLocation.HIGH_SLOT] *= 1.6
                location_weights[ShotLocation.LOW_SLOT] *= 1.5
                location_weights[ShotLocation.LEFT_CIRCLE] *= 1.3
                location_weights[ShotLocation.RIGHT_CIRCLE] *= 1.3
                location_weights[ShotLocation.POINT] *= 0.6

        # Archetype shot map: PF/grinder crease, sniper circles, OFD
        # point/walk-in, shutdown D point-only (player_archetypes).
        try:
            from player_archetypes import shot_location_tilt as _slt
            for _loc in list(location_weights):
                location_weights[_loc] *= _slt(shooter, _loc.value)
        except Exception:
            pass
        return self._weighted_random_choice(location_weights)

    def _calculate_shot_distance(self, location):
        """Calculate approximate distance from goal in feet."""
        distance_map = {
            ShotLocation.CREASE: 6,
            ShotLocation.LOW_SLOT: 15,
            ShotLocation.HIGH_SLOT: 25,
            ShotLocation.LEFT_CIRCLE: 30,
            ShotLocation.RIGHT_CIRCLE: 30,
            ShotLocation.LEFT_WING: 35,
            ShotLocation.RIGHT_WING: 35,
            ShotLocation.POINT: 50,
            ShotLocation.BEHIND_NET: 10
        }
        return distance_map.get(location, 30) + random.randint(-3, 3)

    def _resolve_shot_fate(self, shooter, defending_team, location,
                           grade, distance):
        """D11: the ONE shared block/miss decision, GameSim fidelity.

        mesh_system.shot_fate with this engine's honest inputs:
        proximity candidate pool (nobody blocks from across the ice),
        archetype block tendency as selection weights + situation
        input, defensive system / DZ coverage / pressure / installed
        tactics as situation multipliers, defensive-play composite of
        the resolved blocker. Levels (mesh GAMESIM_*_LEVEL) preserve
        GameSim's measured pre-consolidation block/miss rates under
        the shared formula. Fatigue is a volume channel here, so the
        fatigue situation input stays neutral (AdvGS passes its
        shift-fatigue curve). Never raises: on failure the shot is
        on net, exactly shot_fate's own fallback.
        """
        try:
            from mesh_system import (shot_fate as _sf,
                                     GAMESIM_BLOCK_LEVEL as _bl,
                                     GAMESIM_MISS_LEVEL as _ml)
            defending_skaters = [
                p for p in self._get_on_ice(defending_team)
                if p.primary_position != PlayerPosition.GOALIE]
            if not defending_skaters:
                from mesh_system import ShotFate as _SF
                return _SF("on_net", None)
            # Proximity pool: nearest 3 defenders to the shooter.
            _sx, _sy = self._ppos_get(shooter)
            pool = sorted(
                defending_skaters,
                key=lambda p: self._ppos_dist((_sx, _sy),
                                              self._ppos_get(p)))[:3]
            # Defensive system / DZ coverage / pressure / tactics:
            # the same live modifiers the old bespoke block path read.
            _sys = 1.0
            if self.current_defensive_system == DefensiveSystem.DEFENSIVE_SHELL:
                _sys = 1.2
            elif self.current_defensive_system == DefensiveSystem.AGGRESSIVE_FORECHECK:
                _sys = 0.9
            _dz = {"collapse": 1.25, "positional": 1.0, "open": 0.85}.get(
                getattr(defending_team, "tactic_dz_coverage", "positional"),
                1.0)
            try:
                import tactics as _txb
                _tactics = self._tactics(
                    defending_team).get("blocks", 1.0)
            except Exception:
                _tactics = 1.0

            def _tendency(blocker):
                try:
                    return max(0.05, self._tendency(blocker, "block"))
                except Exception:
                    return 1.0

            def _composite(blocker):
                try:
                    return _ce.block_factor(self, blocker, shooter,
                                            defending_team,
                                            self.possession_team)
                except Exception:
                    return 1.0

            _loc = getattr(location, "value", location)
            fate = _sf(
                shooter, pool, grade=grade, location=str(_loc),
                distance=distance,
                situation={"sys": _sys, "dz": _dz,
                           "pressure": float(self.defensive_pressure),
                           "tactics": _tactics,
                           "tendency": _tendency,
                           "composite": _composite},
                weights=_tendency,
                block_level=_bl, miss_level=_ml)
            if fate.fate == "blocked" and fate.blocker is not None:
                self._record_defensive_success(fate.blocker,
                                               DefensiveAction.SHOT_BLOCK)
            return fate
        except Exception:
            try:
                from mesh_system import ShotFate as _SF2
                return _SF2("on_net", None)
            except Exception:
                class _F:
                    fate = "on_net"
                    blocker = None
                return _F()

    def _determine_shot_type(self, shooter, location, distance,
                             attacking_team=None):
        """Determine shot type from attributes and situation.

        Beta8 parity root cause: GameSim never generated ONE_TIMER,
        although its grade roll, shot-tool clamp, xG modifier and
        rebound model all handle it.  That made mesh_system's slot +
        low-contest + quick-release grade-A gate unreachable here,
        while AdvGS generated PP one-timers at 30%.  Mirror that
        decision, with the shooting-team check AdvGS lacked: PP
        flank/slot/point looks are one-timers 30% of the time; EV
        forward looks use the same talent-gated probability as AdvGS;
        regular-season 3v3 open ice also creates quick-release looks.
        Shorthanded shooters do not inherit the PP rate.
        """
        _slot_or_circle = location in (
            ShotLocation.LOW_SLOT, ShotLocation.HIGH_SLOT,
            ShotLocation.LEFT_CIRCLE, ShotLocation.RIGHT_CIRCLE)
        _on_pp = False
        _on_pk = False
        if attacking_team is not None:
            try:
                _on_pp = self._is_team_on_power_play(attacking_team)
                _on_pk = self._is_team_on_penalty_kill(attacking_team)
            except Exception:
                _on_pp = _on_pk = False
        if _on_pp and (_slot_or_circle
                       or location == ShotLocation.POINT):
            if random.random() < 0.30:
                return ShotType.ONE_TIMER
        elif not _on_pk and _slot_or_circle:
            _is_forward = shooter.primary_position in (
                PlayerPosition.LEFT_WING, PlayerPosition.RIGHT_WING,
                PlayerPosition.CENTER)
            _ot_open_ice = (getattr(self, "period", 1) >= 4
                            and not getattr(self, "is_playoff", False))
            if _ot_open_ice:
                if random.random() < 0.18:
                    return ShotType.ONE_TIMER
            elif _is_forward:
                _one_timer = float(getattr(shooter, "one_timer", 10) or 10)
                _prob = max(0.0, min(0.20, (_one_timer - 60.0) / 200.0))
                try:
                    from scenario_composites import (
                        onetimer_talent_gate as _ot_gate,
                        onetimer_archetype_factor as _ot_arch)
                    _prob *= _ot_gate(shooter) * _ot_arch(shooter)
                except Exception:
                    pass
                if random.random() < _prob:
                    return ShotType.ONE_TIMER
        if not _on_pp and self._in_alone(shooter, attacking_team):
            return ShotType.BREAKAWAY
        # Base probabilities
        type_weights = {
            ShotType.WRIST_SHOT: 0.4,
            ShotType.SNAP_SHOT: 0.25,
            ShotType.SLAP_SHOT: 0.15,
            ShotType.BACKHAND: 0.1,
            ShotType.TIP_IN: 0.05,
            ShotType.WRAPAROUND: 0.03,
            ShotType.DEFLECTION: 0.01,
            ShotType.REBOUND: 0.01
        }
        
        # Adjust based on distance
        if distance > 40:
            type_weights[ShotType.SLAP_SHOT] *= 2
            type_weights[ShotType.WRIST_SHOT] *= 0.7
        elif distance < 15:
            type_weights[ShotType.TIP_IN] *= 3
            type_weights[ShotType.BACKHAND] *= 2
            type_weights[ShotType.SLAP_SHOT] *= 0.3
        
        # Adjust based on location
        if location in [ShotLocation.CREASE, ShotLocation.LOW_SLOT]:
            type_weights[ShotType.TIP_IN] *= 2
            type_weights[ShotType.REBOUND] *= 2
        elif location == ShotLocation.POINT:
            type_weights[ShotType.SLAP_SHOT] *= 2.5
        
        return self._weighted_random_choice(type_weights)

    def _calculate_shot_quality(self, location, distance, shot_type, attacking_team, shooter=None,
                                pressure_dist=30.0, pressurer=None):
        """Calculate shot quality (high/medium/low danger).

        Returns (bucket, factor): the danger bucket for display/miss checks,
        and the continuous shooter/pressure factor (~1.0) for the xG model.

        pressure_dist: distance (ft) of the nearest defender at release.
        Tight pressure (<6 ft) rushes the shot; open looks (>15 ft) get
        full quality.
        pressurer: the nearest defender, if known -- his checking and
        defensive awareness scale how rushed the release is.
        """
        base_quality = {
            ShotLocation.CREASE: 0.9,
            ShotLocation.LOW_SLOT: 0.8,
            ShotLocation.HIGH_SLOT: 0.6,
            ShotLocation.LEFT_CIRCLE: 0.5,
            ShotLocation.RIGHT_CIRCLE: 0.5,
            ShotLocation.LEFT_WING: 0.3,
            ShotLocation.RIGHT_WING: 0.3,
            ShotLocation.POINT: 0.2
        }.get(location, 0.4)
        
        # Adjust for shot type
        type_modifier = {
            ShotType.TIP_IN: 1.3,
            ShotType.REBOUND: 1.4,
            ShotType.DEFLECTION: 1.2,
            ShotType.WRIST_SHOT: 1.0,
            ShotType.SNAP_SHOT: 1.1,
            ShotType.SLAP_SHOT: 0.9,
            ShotType.BACKHAND: 0.8,
            ShotType.WRAPAROUND: 1.1,
            ShotType.ONE_TIMER: 1.15
        }.get(shot_type, 1.0)
        
        # Distance penalty
        distance_modifier = max(0.3, 1.0 - (distance - 10) * 0.02)
        
        # Defensive pressure: a defender in your kitchen (<6 ft) forces
        # a rushed release; the quality drops. Open ice (>15 ft) is
        # full value. Linear between.
        # Attribute IQ: WHO is pressuring matters, not just how close.
        # An elite shutdown defender draped on you rushes the release
        # far more than a plug standing in the same spot.
        if pressure_dist < 6.0:
            base_rush = 0.65
        elif pressure_dist > 15.0:
            base_rush = 1.0
        else:
            base_rush = 0.65 + (pressure_dist - 6.0) / 9.0 * 0.35
        if pressurer is not None and base_rush < 1.0:
            piq = (pressurer.checking + pressurer.defensive_awareness) / 2.0
            rush_depth = ((1.0 - base_rush)
                          * (0.76 + (piq / 100.0) * 0.48))
            pressure_modifier = max(0.5, 1.0 - rush_depth)
        else:
            pressure_modifier = base_rush
        
        quality_score = (base_quality * type_modifier * distance_modifier
                         * pressure_modifier)

        # factor carries the shooter/pressure components (continuous,
        # centered ~1.0) for the xG model; the bucket carries the folded
        # danger level for display and miss checks. Location, shot type and
        # distance shape the bucket only -- the xG model counts them once.
        factor = pressure_modifier

        # Trait: Sniper / Two-Way / One-Timer Specialist elevate shot quality
        if shooter is not None:
            try:
                _tb = self._trait(shooter, "shot_quality_mult")
                quality_score *= _tb
                factor *= _tb
                if shot_type in (ShotType.SLAP_SHOT, ShotType.ONE_TIMER if hasattr(ShotType, 'ONE_TIMER') else None):
                    _otb = self._trait(shooter, "one_timer_mult")
                    quality_score *= _otb
                    factor *= _otb
                if self._is_team_on_power_play(attacking_team):
                    _ppb = self._trait(shooter, "pp_shot_quality_mult")
                    quality_score *= _ppb
                    factor *= _ppb
                # Trait: Clutch players elevate in OT and late-game pressure
                # OT is period 4+; late game is last 5 min of 3rd, tied or down 1
                is_ot = getattr(self, 'period', 1) >= 4
                is_late = False
                try:
                    # clock counts down; period_length is typical 20 min
                    time_left = self.clock
                    score_diff = abs(self.home_score - self.away_score)
                    is_late = (getattr(self, 'period', 1) == 3 and time_left < 300
                               and score_diff <= 1)
                except Exception:
                    pass
                if is_ot:
                    _omb = self._trait(shooter, "overtime_mult")
                    quality_score *= _omb
                    factor *= _omb
                if is_late:
                    _lmb = self._trait(shooter, "late_game_mult")
                    quality_score *= _lmb
                    factor *= _lmb
            except Exception:
                pass

        # Categorize danger level (calibrated for ~30% high, 30% medium, 40% low)
        if quality_score >= 0.5:
            return "high", factor
        elif quality_score >= 0.25:
            return "medium", factor
        else:
            return "low", factor

    # -- Chance grading (2026-09-28, per Muck) ---------------------------
    # Shared-layer grade roll (mesh_system.roll_chance_grade): grades the
    # chance A/B/C at creation time. Same decision as quick-sim; this
    # engine's fidelity maps the grade onto its high/medium/low xG
    # quality strings. Never raises -- falls back to "B".
    _GRADE_LOCATION_MAP = {
        ShotLocation.CREASE: "crease",
        ShotLocation.LOW_SLOT: "slot",
        ShotLocation.HIGH_SLOT: "slot",
        ShotLocation.LEFT_CIRCLE: "slot",
        ShotLocation.RIGHT_CIRCLE: "slot",
        ShotLocation.POINT: "point",
        ShotLocation.LEFT_WING: "perimeter",
        ShotLocation.RIGHT_WING: "perimeter",
        ShotLocation.BEHIND_NET: "perimeter",
    }

    def _roll_chance_grade(self, shot_location, shot_type, shooter,
                          attacking_team, defending_team,
                          pressurer=None, pressure_dist=30.0):
        """Roll the shared A/B/C chance grade for one shot attempt."""
        _grade = "B"
        try:
            from mesh_system import roll_chance_grade as _rcg
            # -- location ------------------------------------------------
            if shot_type == ShotType.BREAKAWAY:
                _loc = "breakaway"
            elif shot_type in (ShotType.TIP_IN, ShotType.DEFLECTION):
                _loc = "netfront"
            elif shot_type == ShotType.WRAPAROUND:
                _loc = "crease"
            else:
                _loc = self._GRADE_LOCATION_MAP.get(shot_location, "slot")
            # -- contest from defender distance (ft) --------------------
            try:
                _pd = float(pressure_dist if pressure_dist is not None
                            else 30.0)
            except Exception:
                _pd = 30.0
            _contest = max(0.0, min(1.0, 1.0 - _pd / 50.0))
            # Scoring retune 2026-12-23 (PP grade mix, no PP ceiling):
            # nearest-defender distance overstates contest on the PP --
            # the kill box concedes the outside and protects the middle,
            # so the shooter often has time/space the raw distance
            # misses, and the goalie is moving across on seam plays.
            # Discount contest on the man advantage (more at 5v3) so PP
            # chances GRADE like PP chances; conversion still runs
            # through the same protected personal clamp as EV.
            _contest *= _GAMESIM_CONTEST_MULT
            try:
                if self._is_team_on_power_play(attacking_team):
                    _opp_pens = (self.home_penalties
                                 if defending_team is self.home_team
                                 else self.away_penalties)
                    _n_opp = sum(1 for _pp in _opp_pens
                                 if _pp.get('minutes', 2) >= 2)
                    import scoring_balance as _sbal_pp
                    _contest *= (_sbal_pp.PP_CONTEST_MULT_5V3
                                 if _n_opp >= 2
                                 else _sbal_pp.PP_CONTEST_MULT)
            except Exception:
                pass
            # Screened goalie: a teammate set at the net front (within
            # ~14 ft of the crease) screens the release. GameSim hard-
            # coded False, so every point shot folded its grade-A mass
            # into B/C (mesh point-clean rule) even through traffic --
            # quick-sim passes its real screen state. Derive it from
            # positions the same way contest is derived.
            _screened = False
            try:
                _net_x = 189.0 if attacking_team is self.home_team else 11.0
                for _mate in self._get_on_ice(attacking_team):
                    if (_mate is shooter
                            or _mate.primary_position
                            == PlayerPosition.GOALIE):
                        continue
                    _mx, _my = self._ppos_get(_mate)
                    if (abs(_mx - _net_x) < 14.0
                            and abs(_my - 42.5) < 12.0):
                        _screened = True
                        break
            except Exception:
                _screened = False
            # Parity 2026-09-28: the old /20 scale parked typical shots
            # (mean pressure ~23ft) at ~0.17 contest -- nearly "clean" --
            # while quick-sim's attribute-based contest averages ~0.68.
            # Same 0-1 meaning both engines: 50ft is open ice, 0ft is
            # smothered; typical NHL pressure (~23ft) reads ~0.55.
            # -- defending D pair ----------------------------------------
            try:
                _onice_d = self._on_ice_skaters(defending_team)
            except Exception:
                try:
                    _onice_d = self._get_on_ice(defending_team)
                except Exception:
                    _onice_d = []
            _defenders = [p for p in (_onice_d or [])
                          if getattr(p, "primary_position", None)
                          in DEFENSEMEN_POSITIONS]
            # -- goalie ---------------------------------------------------
            try:
                _goalie = self._selected_goalie(defending_team)
            except Exception:
                _goalie = None
            # -- D fatigue: a pair pinned past a normal 45-second shift
            # gives up better looks (60 is where that starts to count).
            _d_fatigue = 50.0
            try:
                from shift_engine import get_shift_state
                _on = get_shift_state(self, defending_team).d_age(self.clock)
                _d_fatigue = max(50.0, min(100.0, 60.0 + (_on - 45.0)))
            except Exception:
                pass
            # -- team defensive weakness ----------------------------------
            _team_d_weak = 1.0
            try:
                _ga = float(getattr(defending_team, "goals_against", 0) or 0)
                _gp = float(getattr(defending_team, "games_played", 0) or 0)
                if _gp > 5 and _ga > 0:
                    # Compressed (followup): raw GA/GP feedback was a
                    # rich-get-richer loop widening standings spread.
                    _team_d_weak = max(0.92, min(1.12,
                        1.0 + ((_ga / _gp) / 3.0 - 1.0) * 0.4))
            except Exception:
                pass
            # -- gametime --------------------------------------------------
            _rivalry_heat = 0.0
            try:
                import reputation_system as _rs2
                _rh = _rs2.get_rivalry_heat(self.rivalries or [],
                                             attacking_team, defending_team)
                _rivalry_heat = float(_rh.get("heat", 0) or 0)
            except Exception:
                pass
            try:
                _morale = float(getattr(shooter, "morale", 70) or 70)
            except Exception:
                _morale = 70.0
            try:
                _sdiff = abs(float(getattr(self, "home_score", 0) or 0)
                             - float(getattr(self, "away_score", 0) or 0))
                _per = int(getattr(self, "period", 1) or 1)
                _clk = float(getattr(self, "clock", 1200) or 1200)
                _clutch = (_per >= 4) or (_per == 3 and _sdiff <= 1
                                          and _clk < 300)
            except Exception:
                _clutch = False
            try:
                _is_home = attacking_team is self.home_team
                _cm = (self._crowd_home_mult if _is_home
                       else self._crowd_away_mult)
                _crowd_edge = max(-1.0, min(1.0, (float(_cm) - 1.0) * 15.0))
            except Exception:
                _crowd_edge = 0.0
            # Beta8 parity: AdvGS passes six_on_five.ot_open_ice_tilt
            # into the shared grade roll; GameSim omitted it, so its
            # 3v3 chances graded like regulation chances and OT went
            # to a shootout far too often.  Same decision, both
            # fidelities.  Playoff OT is 5v5 and gets no tilt.
            _ot_3v3_tilt = 1.0
            try:
                if (getattr(self, "period", 1) >= 4
                        and not getattr(self, "is_playoff", False)):
                    from six_on_five import ot_open_ice_tilt as _ot_tilt_fn
                    _ot_3v3_tilt = _ot_tilt_fn(
                        self._on_ice_skaters(attacking_team),
                        self._on_ice_skaters(defending_team))
            except Exception:
                _ot_3v3_tilt = 1.0
            _grade = _rcg(
                _loc, _contest, shooter,
                defenders=_defenders, goalie=_goalie,
                situation={
                    "quick_release": shot_type == ShotType.ONE_TIMER,
                    "screened_goalie": _screened,
                    "won_spot": False,
                    "rebound": shot_type == ShotType.REBOUND,
                    "tip": shot_type in (ShotType.TIP_IN,
                                         ShotType.DEFLECTION),
                },
                game_ctx={
                    "rivalry_heat": _rivalry_heat,
                    "morale": _morale,
                    "clutch": _clutch,
                    "crowd_edge": _crowd_edge,
                    "is_playoff": bool(getattr(self, "is_playoff", False)),
                    "d_fatigue": _d_fatigue,
                    "team_d_weakness": _team_d_weak,
                    "ot_3v3_tilt": _ot_3v3_tilt,
                })
        except Exception:
            pass
        return _grade

    def _record_chance_grade(self, shooter, grade, scored):
        """Per-player chance-grade analytics: grade_a/b/c_shots and
        grade_a/b/c_goals in game_stats -- the xG backbone for the
        analytics stack (same flat shape as quick-sim's stats dicts).
        Never raises."""
        try:
            _g = str(grade or "B").upper()
            if _g not in ("A", "B", "C"):
                _g = "B"
            _pid = getattr(shooter, "id", None)
            if _pid is None:
                return
            if _pid not in self.game_stats:
                return
            _st = self.game_stats[_pid]
            _sk = f'grade_{_g.lower()}_shots'
            # A goal's shot is booked when it is taken.
            _shots = 0 if scored else 1
            _st[_sk] = _st.get(_sk, 0) + _shots
            if scored:
                _gk = f'grade_{_g.lower()}_goals'
                _st[_gk] = _st.get(_gk, 0) + 1
            # Team grade mix (Item 6): team_stats keys existed but
            # were never booked -- post-game shot quality read 0-0.
            for _team in (getattr(self, "home_team", None),
                          getattr(self, "away_team", None)):
                if _team is not None and shooter in (
                        getattr(_team, "roster", None) or []):
                    _ts = self.team_stats[_team.team_name]
                    _ts[_sk] = _ts.get(_sk, 0) + _shots
                    if scored:
                        _ts[_gk] = _ts.get(_gk, 0) + 1
                    break
        except Exception:
            pass

    def _weighted_random_choice(self, weights_dict):
        """Helper method to make weighted random choices."""
        items = list(weights_dict.keys())
        weights = list(weights_dict.values())
        total = sum(weights)
        
        r = random.uniform(0, total)
        upto = 0
        for item, weight in zip(items, weights):
            if upto + weight >= r:
                return item
            upto += weight
        return items[-1]  # Fallback

    def _weighted_skater_choice(self, skaters, tendency_key, near=None,
                                near_n=3):
        """Pick a skater weighted by archetype behavioral tendency.

        E.g. "shoot" makes snipers the shooter far more often than
        playmakers; "hit" makes power forwards/enforcers throw the hits.
        Trait bonuses (Big Hitter, Sniper, etc.) further weight selection.
        Falls back to uniform choice if anything goes wrong.

        near: optional (x, y) point -- the draw is restricted to the
        near_n closest skaters first, so hits come from F1 (the checker
        actually on the puck) and blocks come from nearby defenders,
        then tendency weights pick among them. Hockey IQ: nobody throws
        a hit from across the ice.
        """
        if not skaters:
            return None
        try:
            pool = skaters
            if near is not None and len(skaters) > near_n:
                pool = sorted(
                    skaters,
                    key=lambda p: self._ppos_dist(near, self._ppos_get(p))
                )[:near_n]
            # Trait frequency multipliers per tendency
            _TRAIT_FREQ = {
                "hit": "hit_frequency_mult",
                "shoot": "shot_frequency_mult",
                "block": "block_chance_mult",
            }
            freq_key = _TRAIT_FREQ.get(tendency_key)
            recent = getattr(self, "_recent_shooters", None) \
                if tendency_key == "shoot" else ()
            weights = []
            _pp_unit = (tendency_key == "shoot" and self.possession_team
                        and self._is_team_on_power_play(self.possession_team))
            for p in pool:
                # ONE decision (divergence #14): the shared shooter-choice
                # weight -- archetype shoot tendency x shot_frequency_mult,
                # flattened. Both engines use this; only the recency
                # penalty below is GameSim-side texture.
                if tendency_key == "shoot":
                    from player_archetypes import shooter_choice_weight as _scw
                    w = _scw(p)
                else:
                    w = max(0.05, self._tendency(p, tendency_key))
                    if freq_key:
                        w *= self._trait(p, freq_key)
                if tendency_key == "shoot":
                    if recent and getattr(p, "id", None) in recent:
                        w *= 0.35  # you just shot; the puck moves on
                    if _pp_unit:
                        w *= _ce.look_share(self, pool, p,
                                            self.possession_team)
                weights.append(w)
            pick = random.choices(pool, weights=weights, k=1)[0]
            if tendency_key == "shoot" and recent is not None:
                recent.append(getattr(pick, "id", None))
            return pick
        except Exception:
            return random.choice(skaters)

    def _handle_blocked_shot(self, shooter, blocker, attacking_team, defending_team):
        """Handle a blocked shot event with proper stat tracking."""
        # Update player stats
        self.game_stats[shooter.id]['shot_attempts'] += 1
        self.game_stats[shooter.id]['blocked_shots'] += 1
        self.game_stats[blocker.id]['shots_blocked'] += 1
        
        # Update team stats
        att_team_name = attacking_team.team_name
        def_team_name = defending_team.team_name
        
        self.team_stats[att_team_name]['shot_attempts'] += 1
        self.team_stats[att_team_name]['blocked_shots'] += 1
        self.team_stats[def_team_name]['shots_blocked'] += 1
        
        # Corsi tracking
        self.game_stats[shooter.id]['corsi_for'] += 1
        for player in self._get_on_ice(defending_team):
            if player.id in self.game_stats:
                self.game_stats[player.id]['corsi_against'] += 1
        
        self.team_stats[att_team_name]['corsi_for'] += 1
        self.team_stats[def_team_name]['corsi_against'] += 1
        
        self._log_event(f"Shot by {shooter.full_name} blocked by {blocker.full_name}!", "BLOCKED_SHOT")
        self._ppos_ensure()
        _bsx, _bsy = self._ppos_get(shooter)
        self._emit_pbp("blocked_shot",
                       shooter=shooter,
                       blocker=blocker,
                       attacking_team=attacking_team.team_name,
                       defending_team=defending_team.team_name,
                       shooter_pos=(round(_bsx, 1), round(_bsy, 1)))
        # Blocked shot sprays the puck -- possession model decides: usually
        # loose at the block spot or gathered by the defense, sometimes the
        # shooter keeps it, never a silent retain by default.
        try:
            import possession_model as _pmb
            _bout = _pmb.after_shot(
                "block", over_glass=self.OVER_GLASS_ENABLED,
                retain_shift=self._pp_retain_shift(attacking_team))
        except Exception:
            _bout = "loose"
        if _bout in ("loose", "defense"):
            self._ppos_ensure()
            bx, by = self._ppos_get(blocker)
            self.puck_pos = self._clamp_boards(bx, by)
        self._apply_shot_outcome(_bout, attacking_team, defending_team)

    def _handle_missed_shot(self, shooter, attacking_team, location, shot_type):
        """Handle a missed shot event."""
        # Update player stats
        self.game_stats[shooter.id]['shot_attempts'] += 1
        self.game_stats[shooter.id]['missed_shots'] += 1
        
        # Update team stats
        att_team_name = attacking_team.team_name
        self.team_stats[att_team_name]['shot_attempts'] += 1
        
        # Corsi tracking
        self.game_stats[shooter.id]['corsi_for'] += 1
        self.team_stats[att_team_name]['corsi_for'] += 1
        
        self._log_event(f"Shot by {shooter.full_name} misses the net!", "MISSED_SHOT")
        self._ppos_ensure()
        _msx, _msy = self._ppos_get(shooter)
        self._emit_pbp("missed_shot",
                       shooter=shooter,
                       attacking_team=attacking_team.team_name,
                       shot_type=shot_type.value if hasattr(shot_type, "value") else str(shot_type),
                       location=location.value if hasattr(location, "value") else str(location),
                       shooter_pos=(round(_msx, 1), round(_msy, 1)))
        # Missed shot rims around -- possession model decides: usually
        # retrieved or loose behind the net, sometimes out of play.
        try:
            import possession_model as _pmm
            _mout = _pmm.after_shot(
                "miss", over_glass=self.OVER_GLASS_ENABLED,
                retain_shift=self._pp_retain_shift(attacking_team))
        except Exception:
            _mout = "retain"
        _defending = (self.away_team if attacking_team is self.home_team
                      else self.home_team)
        if _mout in ("loose", "defense"):
            self._ppos_ensure()
            nx = 189.0 if attacking_team is self.home_team else 11.0
            self.puck_pos = self._clamp_boards(
                nx + self._pos_rng.uniform(-8, 8),
                42.5 + self._pos_rng.uniform(-14, 14))
        self._apply_shot_outcome(_mout, attacking_team, _defending)

    # (Parity 2026-09-28: _apply_archetype_matchup removed -- it was dead
    # code multiplying the quality STRING by a float, and archetype
    # matchup already lives in the shared chance-grade roll.)

    # ShotLocation -> rink coords (for a team attacking in +x; mirrored
    # for the other way). The shooter skates to his spot before shooting,
    # so the sim's positions stay honest about where the shot came from.
    _SHOT_SPOTS = {
        "high_slot": (160, 42.5),
        "low_slot": (172, 42.5),
        "left_circle": (166, 27),
        "right_circle": (166, 58),
        "point": (145, 42.5),
        "left_wing": (170, 20),
        "right_wing": (170, 65),
        "behind_net": (195, 42.5),
        "crease": (182, 42.5),
    }

    def _shot_spot_coords(self, location, attacking_team):
        key = location.value if hasattr(location, "value") else str(location)
        x, y = self._SHOT_SPOTS.get(key, (160, 42.5))
        if attacking_team is not self.home_team:
            x = 200.0 - x
        return x, y

    # ---- pass6 emergent assist touch ledger ----
    def _touch_book(self, team, player):
        """Book a real touch. Team flip restarts the ledger (an
        opponent touch breaks the chain); consecutive same-player
        touches collapse. No RNG: booking is identical flag on/off,
        so the allocated baseline arm stays paired."""
        if team is None or player is None:
            return
        led = getattr(self, "_touch_ledger", None)
        if led is None:
            led = self._touch_ledger = []
        tn = getattr(team, "team_name", "")
        if led and led[-1][0] != tn:
            led.clear()
        if not led or led[-1][1] is not player:
            led.append((tn, player))
            del led[:-8]

    def _touch_clear(self):
        led = getattr(self, "_touch_ledger", None)
        if led is not None:
            led.clear()

    def _award_assists(self, shooter, attacking_team, passer=None):
        """Assist credit dispatch (pass6): emergent touch ledger
        when EMERGENT_ASSISTS_V2, else allocated legacy. The thread
        passer (shot-resolution setup man) is NOT booked or credited
        in the emergent path -- shot quality only, per pass5 spec."""
        if self.EMERGENT_ASSISTS_V2:
            return self._award_assists_emergent(shooter, attacking_team)
        return self._award_assists_allocated(shooter, attacking_team,
                                             passer)

    def _award_assists_emergent(self, shooter, attacking_team):
        """Last two distinct non-shooter ledger touches for the
        attacking team, primary first. No dice, no invented setup
        man: solo/loose goals are unassisted, give-and-go keeps its
        secondary."""
        tn = getattr(attacking_team, "team_name", "")
        assists = []
        for _tn, pl in reversed(getattr(self, "_touch_ledger", [])):
            if len(assists) >= 2:
                break
            if _tn == tn and pl is not shooter and pl not in assists:
                assists.append(pl)
        if assists:
            try:
                from mesh_system import record_assist_pair as _rap
                _rap(self.assist_pairs, assists[0], shooter, tn)
            except Exception:
                pass
        return assists

    def _award_assists_allocated(self, shooter, attacking_team, passer=None):
        """Part B: build the assist list for a goal via the ONE shared decision.

        Primary: the pass-branch passer when given; otherwise the setup
        man is SELECTED by playmaking x relationship-with-scorer x line
        chemistry (rebound/scramble goals still come off a teammate's
        work -- the brief's passer selection, attributes 70-80% of the
        weight). Secondary: rolled at the tuned rate, selection is
        attribute-weighted via the shared assist_weight, not a dice roll.
        Every awarded pair is ledgered for line-combination analytics.
        Returns the list of assisting player objects.
        """
        from mesh_system import (playmaking_score as _pms,
                                 relationship_mult as _relm,
                                 mesh_chance_factor as _mcf,
                                 assist_weight as _aw,
                                 record_assist_pair as _rap)
        assists = []
        _iso = bool(getattr(self, "is_playoff", False))
        _on_ice = [p for p in self._get_on_ice(attacking_team)
                   if p.primary_position != PlayerPosition.GOALIE]
        _team_name = getattr(attacking_team, "team_name", "")

        # Primary: given passer, else select the setup man.
        _primary = passer
        if _primary is None:
            _pool = [p for p in _on_ice if p != shooter]
            if _pool and random.random() < 0.75:
                try:
                    _pw = []
                    for _pp in _pool:
                        _w = (_pms(_pp) * _relm(_pp, shooter)
                              * self._tendency(_pp, "pass") ** 0.7)
                        try:
                            _w *= _mcf(_pp, [shooter], attacking_team,
                                        is_playoff=_iso)
                        except Exception:
                            pass
                        _pw.append(max(1.0, _w))
                    _primary = random.choices(_pool, weights=_pw, k=1)[0]
                except Exception:
                    _primary = None
        if _primary is not None:
            assists.append(_primary)
            try:
                _rap(self.assist_pairs, _primary, shooter, _team_name)
            except Exception:
                pass

        # Secondary: tuned rate, attribute-weighted selection.
        # Part B tuning: base 0.78 targets assists/goal ~1.6 with the
        # reworked primary rate (~0.8) across the main and rebound paths.
        secondary_chance = 0.78
        for p in _on_ice:
            if p != shooter and p != _primary:
                secondary_chance *= self._trait(p, "assist_chance_mult")
                break  # Only apply once (highest bonus)
        if random.random() < min(0.92, secondary_chance):
            _cands = [p for p in _on_ice
                      if p != shooter and p != _primary]
            if _cands:
                _sw = [max(0.05, _aw(p, shooter, attacking_team,
                                      is_playoff=_iso)
                            * self._trait(p, "assist_chance_mult"))
                       for p in _cands]
                assists.append(random.choices(_cands, weights=_sw, k=1)[0])
        return assists

    def _resolve_shot_on_goal(self, shooter, attacking_team, defending_team, shot_type, location, quality, distance, grade="B"):
        """
        Stage 5: Enhanced shot resolution with advanced goaltending excellence.
        """
        # Chance grade (2026-09-28, per Muck): the shared A/B/C grade IS the
        # danger categorization -- one decision, two fidelities. Map onto
        # this engine's high/medium/low xG quality strings.
        try:
            _g = str(grade or "B").upper()
            if _g in ("A", "B", "C"):
                quality = {"A": "high", "B": "medium", "C": "low"}[_g]
        except Exception:
            pass
        grade = str(grade or "B").upper()
        if grade not in ("A", "B", "C"):
            grade = "B"
        goalie = self._selected_goalie(defending_team)
        # Empty net: the defending goalie is on the bench. There is no one
        # to beat -- the shot is either in or the shooter flubs the gimme.
        # No save can or will be credited to the pulled goalie.
        empty_net = defending_team.team_name in getattr(self, "goalie_pulled", set())
        
        # Handle passing play possibility -- Part B rework.
        # The SETUP MAN is chosen first: weighted by playmaking attributes
        # (passing, vision, offensive awareness) x relationship closeness
        # with the puck carrier x line chemistry -- playmakers run the
        # narrative, and linemates are preferred. The thread probability
        # is kept low (~0.15-0.20) because the scoring pass bonus below
        # (passer.passing x 0.3) doubles goal probability when it fires;
        # the primary assist RATE is handled separately by
        # _award_assists' setup-man selection (not tied to this roll).
        passer = None
        if shot_type not in [ShotType.REBOUND, ShotType.TIP_IN]:
            _setup_pool = [p for p in self._get_on_ice(attacking_team)
                           if p is not shooter
                           and p.primary_position != PlayerPosition.GOALIE]
            if _setup_pool:
                _passer, _thread = None, 0.0
                try:
                    from mesh_system import (playmaking_score as _pms,
                                             relationship_mult as _relm3,
                                             mesh_chance_factor as _mcf2)
                    _iso2 = bool(getattr(self, "is_playoff", False))
                    _sw = []
                    for _sp in _setup_pool:
                        _w = _pms(_sp) * _relm3(shooter, _sp)
                        try:
                            _w *= _mcf2(_sp, [shooter], attacking_team,
                                        is_playoff=_iso2)
                        except Exception:
                            pass
                        _sw.append(max(1.0, _w))
                    _passer = random.choices(_setup_pool, weights=_sw, k=1)[0]
                    # Thread rate targets ~0.15 (the old calibrated pass-branch
                    # rate): the scoring pass bonus (passer.passing x 0.3
                    # below) DOUBLES goal probability when it fires, so this
                    # must stay low. The primary assist rate is handled
                    # separately by _award_assists' setup-man selection.
                    _thread = (0.08 + 0.14 * (_pms(_passer) / 100.0))
                    try:
                        _thread *= _mcf2(_passer, [shooter], attacking_team,
                                         is_playoff=_iso2)
                    except Exception:
                        pass
                except Exception:
                    pass
                if _passer is not None and random.random() < _thread:
                    passer = _passer
                    # The setup man finds the FINISHER -- weight the
                    # receiver by finishing (the shared
                    # shooter_choice_weight) x relationship closeness
                    # with the passer. Snipers get the one-timer, not
                    # grinders. (Give-and-go allowed: the original
                    # carrier can be the receiver.)
                    _rcv_pool = [p for p in self._get_on_ice(attacking_team)
                                 if p is not passer
                                 and p.primary_position != PlayerPosition.GOALIE]
                    try:
                        from player_archetypes import shooter_choice_weight as _scw4
                        _rw = [max(0.05, _scw4(_tm) * _relm3(passer, _tm))
                               for _tm in _rcv_pool]
                        shooter = random.choices(_rcv_pool, weights=_rw, k=1)[0]
                    except Exception:
                        shooter = random.choice(_rcv_pool)
                    # The one-timer man arrives at the same spot and takes it;
                    # place him so his position is honest too.
                    _sx, _sy = self._shot_spot_coords(location, attacking_team)
                    self._ppos_place(shooter, _sx, _sy, jitter=2.0)
                    self.possession_player = shooter
                    self.possession_team = attacking_team
                    self.puck_pos = self._clamp_boards(_sx, _sy)
                    self._emit_skate()
                    self._log_event(f"Pass from {passer.full_name} to {shooter.full_name}...", "PASS")
        
        # Pass6: the shooter's touch books (a rebound recoverer's
        # goal then credits him primary, NHL scoring; his own goal
        # filters him out). Thread passer deliberately not booked.
        self._touch_book(attacking_team, shooter)
        # Calculate expected goal value (xG)
        # (Parity 2026-09-28: the old _apply_archetype_matchup call was
        # dead code -- it multiplied the "high"/"medium"/"low" STRING by a
        # float, which always raised and fell back to unchanged quality.
        # Archetype matchup already lives in the shared chance-grade roll
        # (mesh_system._chance_matchup_tilt), so there is no second
        # matchup layer -- one decision, two fidelities.)

        # Goalie personality: a puck-handling turnover behind the net turns
        # this rush into a high-danger chance against the offending goalie.
        # (Upgrades the GRADE to A -- the shared hard gate says a rebound
        # is grade A -- BEFORE xG is computed so the chance is real.)
        try:
            _left = self.goalie_turnovers_left.get(goalie.id, 0)
            # Spread over the ~28 shots of a night, not the first ones.
            _remaining = 28.0 * max(0.0, (3 - self.period) * 1200.0
                                    + self.clock) / 3600.0
            if _left > 0 and self._pos_rng.random() < _left / max(
                    _left, _remaining):
                self.goalie_turnovers_left[goalie.id] -= 1
                quality = "high"
                grade = "A"
                shot_type = ShotType.REBOUND
        except Exception:
            pass

        expected_goal = self._calculate_expected_goal_value(location, shot_type, quality, distance, grade=grade)

        # Shooter talent (divergence #2): the shooter's attributes move
        # finishing -- the ONE shared shooter_skill_composite with the same
        # 0.30/0.25/0.20/0.15/0.10 weights quick-sim uses. Mean-preserving
        # around the measured league average (65.3, n=2220, 2026-09-28):
        # an average shooter is 1.0x; the piecewise slope (flat middle,
        # convex top) is the shared talent decision -- see mesh_system.
        # Elite (~70) finishes a touch above, depth (~62) a touch below --
        # additive on top of the volume edge snipers already get from
        # shooter_choice_weight.
        try:
            from mesh_system import (shooter_skill_composite as _ssc2,
                                     shooter_finish_mult as _sfm2)
            _sbase = {
                ShotType.ONE_TIMER: getattr(shooter, "one_timer", 10),
                ShotType.SLAP_SHOT: getattr(shooter, "slapshot", 10),
                ShotType.BACKHAND: getattr(shooter, "backhand", 10),
            }.get(shot_type, getattr(shooter, "wristshot", 10))
            _ss = self._finishing(shooter, _sbase)
            _sf = _sfm2(_ss)
            expected_goal = min(0.95, expected_goal * _sf)
        except Exception:
            pass

        # Team tactics shape finishing: systems and special-teams approach
        # move xG up/down for both sides.
        expected_goal = min(0.95, expected_goal * self._team_tactics_xg_factor(
            attacking_team, defending_team))

        # Parity engine: cross-game form + the corrective layer (coach
        # adjustments on skids, new-coach bounce, veteran pride,
        # target-on-back, trap-game flatness). Same shared decision both
        # engines call; this engine applies it on shot quality.
        expected_goal = min(0.95, expected_goal * self._parity_factor(
            attacking_team, defending_team))

        # Man-advantage finishing: extra space and tired penalty killers mean
        # markedly better looks; shorthanded shots are desperate heaves.
        expected_goal = min(0.95, expected_goal * self._man_advantage_xg_factor(
            attacking_team, defending_team))

        # Situations channel: the room, the bench, and the kids move
        # finishing a few percent either way. Own channel, like the
        # controversy momentum channel -- not part of any capped budget.
        expected_goal = min(0.95, expected_goal * self._situation_xg_factor(
            attacking_team))
        # A won fight lifts his bench for about five minutes.
        expected_goal = min(0.95, expected_goal
                            * _physicality.fight_spark_mult(
                                self, attacking_team))

        # Tie-late / score-state tightening moved to the VOLUME gate
        # (Slice C): the conversion factor here was clamp-absorbed by
        # the personal grade clamp (measured OT 13.3% -> 14.1% even at
        # 0.35x). scoring_balance.score_state_volume_mult on the OZ
        # shot gate is the live decision now, both engines.

        # -- Perfect mesh (additive): situational alignment -- chemistry,
        # system fit, morale, form -- pays a super-additive kicker with an
        # underdog tilt, plus playoff elevators in April. Own channel next to
        # the tactics/situation factors above; never overrides them.
        try:
            from mesh_system import mesh_factor as _mesh_factor
            _mates = [pl for pl in self._get_on_ice(attacking_team)
                      if pl is not shooter
                      and pl.primary_position != PlayerPosition.GOALIE]
            _mf = _mesh_factor(shooter, _mates, attacking_team,
                               is_playoff=bool(getattr(self, "is_playoff", False)))
            if _mf != 1.0:
                expected_goal = min(0.95, expected_goal * _mf)
        except Exception:
            pass

        # Crowd finishing edge (divergence #9): the building's mood moves
        # finishing +/-3% -- the same crowd_effects decision quick-sim
        # applies on shot_chance. Own channel, never overrides the above.
        try:
            _cm = (self._crowd_home_mult
                   if attacking_team is self.home_team
                   else self._crowd_away_mult)
            if _cm != 1.0:
                expected_goal = min(0.95, expected_goal * _cm)
        except Exception:
            pass

        # OOP penalty, consumed (beta hunt): the shooter's designated
        # slot scales his finishing, and a defending unit skating out
        # of position concedes better looks (inverse, sqrt-damped so
        # one OOP skater is a leak, not a collapse).  Natural units
        # are exactly 1.0 -- no baseline shift.
        try:
            _oop_sh = self._familiarity_factor(shooter, attacking_team)
            if _oop_sh != 1.0:
                expected_goal = min(0.95, expected_goal * _oop_sh)
            _def_unit = [pl for pl in self._get_on_ice(defending_team)
                         if pl.primary_position != PlayerPosition.GOALIE]
            if _def_unit:
                _oop_def = (sum(self._familiarity_factor(pl, defending_team)
                                for pl in _def_unit) / len(_def_unit))
                if _oop_def < 1.0:
                    expected_goal = min(
                        0.95, expected_goal
                        * min(1.25, (1.0 / _oop_def) ** 0.5))
        except Exception:
            pass

        # Update expected goals tracking
        self.expected_goals[attacking_team.team_name] = \
            self.expected_goals.get(attacking_team.team_name, 0.0) + expected_goal

        # -- Impact tier (additive): tired / normal / big shot, classified
        # from personnel, fatigue, game state and coaching. Used for the
        # pbp payload here and the goal-probability scaling below.
        shot_impact = 1  # NORMAL
        try:
            import impact_system as _imp
            _ictx = _imp.build_context(self, shooter, attacking_team)
            shot_impact = _imp.classify_shot_impact(shooter, _ictx)
        except Exception:
            shot_impact = 1

        # Positional honesty: the shooter was already placed at his shot
        # location when the chance developed; report the authoritative spot.
        sx, sy = self._ppos_get(shooter)
        self._emit_pbp("shot",
                       shooter=shooter,
                       passer=passer,
                       attacking_team=attacking_team.team_name,
                       defending_team=defending_team.team_name,
                       shot_type=shot_type.value if hasattr(shot_type, "value") else str(shot_type),
                       location=location.value if hasattr(location, "value") else str(location),
                       quality=self._pbp_num(expected_goal),
                       distance=self._pbp_num(distance),
                       impact={0: "tired", 1: "normal", 2: "big"}[shot_impact],
                       shooter_pos=(round(sx, 1), round(sy, 1)))
        # Positional: the shot heads for the net
        self._ppos_ensure()
        self.puck_pos = [189.0 if attacking_team is self.home_team else 11.0, 42.5]
        
        # Determine goaltender positioning and style (skipped: no goalie in net)
        if not empty_net:
            self._adjust_goaltender_positioning(goalie, location, self.current_situation)
        goalie_style = (self._determine_goaltender_style(goalie)
                        if not empty_net else None)
        goalie_position = self.goaltender_positioning.get(goalie.id, GoaltenderPosition.IN_NET)
        
        # Calculate save probability with advanced goaltending model
        save_probability = self._calculate_save_probability(
            goalie, location, shot_type, quality, distance, expected_goal,
            defending_team=defending_team, shooter=shooter,
        )
        
        # Add passing bonus to shot skill
        shot_skill_bonus = 0
        if passer:
            shot_skill_bonus = passer.passing * 0.3
        
        # Determine save type
        save_type = self._get_save_type(location, shot_type, goalie_position, goalie_style)
        
        if empty_net:
            # On net with nobody in it is in. (A look that misses was
            # already booked, once, as a miss by the shot-fate roll.)
            self.expected_goals[attacking_team.team_name] -= expected_goal
            self._analytics_record_shot(
                shooter, attacking_team, defending_team, location, distance,
                shot_type, 1.0, grade=grade)
            self._analytics_tag_shot("goal")
            self._record_chance_grade(shooter, grade, False)
            self._record_chance_grade(shooter, grade, True)
            self._score_empty_net(
                attacking_team, defending_team, shooter,
                self._award_assists(shooter, attacking_team, passer),
                shot_type, location, distance)
            return
        # Update shot statistics regardless of outcome
        self._update_shot_stats(shooter, attacking_team, defending_team, quality, distance, shot_type)
        # Module 04: log the shot for the Analytics Hub (outcome tagged below).
        self._analytics_record_shot(shooter, attacking_team, defending_team,
                                    location, distance, shot_type,
                                    expected_goal, grade=grade)
        # Chance-grade analytics (2026-09-28, per Muck): per-player
        # grade_a/b/c_shots -- the xG backbone, same shape as quick-sim.
        self._record_chance_grade(shooter, grade, False)
        
        # Apply shot skill bonus to save probability
        adjusted_save_prob = save_probability * (1.0 - (shot_skill_bonus / 200))  # Slight reduction for good passes
        # A skater designated G1 (or any OOP netminder) pays the OOP
        # rate in net; a natural goalie is exactly 1.0.
        if not empty_net:
            adjusted_save_prob *= self._familiarity_factor(
                goalie, defending_team, situation="ES")
        # F3: morale affects finishing. Subtle: +/-3%.
        # Morale is native 1-100 with 70 neutral (the old 1-10 gate
        # meant this never applied to a real roster).
        try:
            morale = float(getattr(shooter, 'morale', 70) or 70)
            morale_edge = max(-0.03, min(0.03, (morale - 70.0) / 1000.0))
            adjusted_save_prob *= (1.0 - morale_edge)
        except Exception:
            pass
        # E6: composure decides late in close games and in overtime: up to
        # 15% more or fewer goals around the average man's 63. ("poise"
        # was read here, which no player has, so the moment never mattered.)
        try:
            if self._is_clutch_moment():
                edge = max(-0.15, min(0.15, (shooter.composure - 63) / 200.0))
                adjusted_save_prob = 1.0 - min(0.98, (
                    1.0 - adjusted_save_prob) * (1.0 + edge))
        except Exception:
            pass

        # NOTE: the scoring-level preference is applied AFTER the final
        # personal grade clamp below -- it is an explicit user override
        # of the envelope, not part of the calibrated conversion chain.

        # Superstar tune 2026-09-28 (shared decisions, one decision two
        # fidelities): D point-shot conversion discount + sniper archetype
        # finishing tilt -- the same multipliers quick-sim applies.
        try:
            from mesh_system import (defense_point_shot_discount as _dpsd,
                                     archetype_finish_tilt as _aft)
            _tilt = _dpsd(shooter) * _aft(shooter)
            if _tilt != 1.0:
                goal_prob = (1.0 - adjusted_save_prob) * _tilt
                adjusted_save_prob = 1.0 - min(0.98, max(0.0, goal_prob))
        except Exception:
            pass

        # OT drama tilt (ported from AdvancedGameSim 2026-10-04): the matchup
        # tilt is home-positive; apply it to the attacking team's goal chance
        # during sudden-death OT only.
        try:
            _ot_tilt = getattr(self, "_ot_tilt", 0.0)
            if _ot_tilt != 0.0 and getattr(self, "_ot_sudden_death", False):
                _is_home_attacking = (attacking_team.team_name
                                      == self.home_team.team_name)
                _signed = _ot_tilt if _is_home_attacking else -_ot_tilt
                goal_prob = (1.0 - adjusted_save_prob) * (1.0 + _signed)
                adjusted_save_prob = 1.0 - min(0.98, max(0.0, goal_prob))
        except Exception:
            pass

        # Team clutch (ported from AdvancedGameSim 2026-10-04): in clutch
        # moments (OT, or 3rd period under 5:00 within a goal), big-game
        # rosters elevate and fragile rooms shrink. Cached per team per game.
        try:
            _per = getattr(self, "period", 1)
            _sdiff = abs(self.home_score - self.away_score)
            # GameSim clock counts down from 1200; under 5:00 = clock <= 300
            _clutch_moment = (_per >= 4) or (_per == 3 and _sdiff <= 1
                                            and getattr(self, "clock", 1200) <= 300)
            if _clutch_moment:
                from team_clutch import team_clutch_factor as _tcf
                _cc = getattr(self, "_team_clutch_cache", None)
                if _cc is None:
                    _cc = self._team_clutch_cache = {}
                _ck = attacking_team.team_name
                _cf = _cc.get(_ck)
                if _cf is None:
                    _cf = _cc[_ck] = _tcf(
                        attacking_team,
                        league=getattr(self, "league", None),
                        matchup_heat=0.0)
                if _cf != 1.0:
                    goal_prob = (1.0 - adjusted_save_prob) * _cf
                    adjusted_save_prob = 1.0 - min(0.98, max(0.0, goal_prob))
        except Exception:
            pass

        # Defensive contest 2026-09-28 (shared decision, one decision two
        # fidelities): on-ice defenders contest via blocks/gap/angles/sticks.
        try:
            from mesh_system import defensive_contest_mult as _dcm
            from game_classes import PlayerPosition as _PP
            _dskaters = [p for p in self._get_on_ice(defending_team)
                         if getattr(p, "primary_position", None) in
                         (_PP.DEFENSE, _PP.LEFT_DEFENSE, _PP.RIGHT_DEFENSE)]
            _contest = _dcm(_dskaters)
            if _contest != 1.0:
                goal_prob = (1.0 - adjusted_save_prob) * _contest
                adjusted_save_prob = 1.0 - min(0.98, max(0.0, goal_prob))
        except Exception:
            pass

        # -- Impact scaling (additive): apply the classified tier on top
        # of the existing math, exactly like the scoring-level preference
        # above. Big shots beat goalies cleaner; tired ones are easier.
        try:
            _seff = _imp.shot_effects(shot_impact)
            _sm = _seff["save_prob_mult"]
            if _sm != 1.0:
                _gp = (1.0 - adjusted_save_prob) / _sm
                adjusted_save_prob = 1.0 - min(0.98, max(0.0, _gp))
        except Exception:
            pass
        
        # Consistency: tonight's form factor (shared mesh decision,
        # rolled per game; shooter / sqrt(goalie)), pre-clamp like
        # every situational multiplier. Empty-net shots skip it with
        # the clamp below (no goalie to beat, no form to read).
        if not empty_net:
            try:
                from mesh_system import consistency_conversion_mult as _ccm_gs
                _cf_gs = _ccm_gs(getattr(self, "_consistency_factors", {}),
                                 shooter, goalie)
                if _cf_gs != 1.0:
                    _gp_cf = (1.0 - adjusted_save_prob) * _cf_gs
                    adjusted_save_prob = 1.0 - min(0.98, max(0.0, _gp_cf))
            except Exception:
                pass

        # -- Final personal grade clamp (E4 / luck-asymmetry fix) ------
        # One decision, two fidelities: quick-sim's _apply_chance_grade
        # ends with max(lo, min(hi, shot_chance)) using the shooter's
        # PERSONAL bounds (mesh_system.personal_grade_ceiling: E4 floor
        # AND ceiling both scale with finishing, inside the protected
        # league envelope A 0.10-0.18 / B 0.04-0.12 / C 0.015-0.09).
        # GameSim previously applied NEITHER bound: conversion could
        # leak far past the grade ceiling on stacked multipliers, while
        # the 0.94 save-probability cap imposed a flat ~6% goal floor
        # that flattened the B/C gradient and clipped downside factors
        # asymmetrically. The personal clamp is therefore the LAST
        # calibrated step here -- every situational multiplier above
        # (tactics, parity, man advantage, mesh, crowd, pass bonus,
        # morale/poise, archetype tilt, OT/clutch, defensive contest,
        # impact) lands BEFORE it, so no mean-one-ish factor is clipped
        # on its upside while keeping its downside. The envelope stays
        # absolute; the scoring level is re-tuned on the base xG
        # (_GAMESIM_XG_BASE_MULT), not by widening the clamps.
        # Empty-net shots skip it: there is no goalie to beat and
        # quick-sim likewise resolves EN outside the grade clamp.
        if not empty_net:
            try:
                from mesh_system import (personal_grade_ceiling as _pgc_gs,
                                         ceiling_scenario_mult as _csm_gs)
                _tool_gs = {
                    ShotType.ONE_TIMER: getattr(shooter, "one_timer", 10),
                    ShotType.SLAP_SHOT: getattr(shooter, "slapshot", 10),
                    ShotType.BACKHAND: getattr(shooter, "backhand", 10),
                }.get(shot_type, getattr(shooter, "wristshot", 10))
                _mates_gs = [pl for pl in self._get_on_ice(attacking_team)
                             if pl is not shooter
                             and pl.primary_position != PlayerPosition.GOALIE]
                _sm_gs = _csm_gs(shooter, linemates=_mates_gs)
                try:
                    if self._is_team_on_power_play(attacking_team):
                        import scoring_balance as _sbal_ppl
                        _sm_gs = min(1.5, _sm_gs
                                     * _sbal_ppl.PP_SCENARIO_LIFT)
                except Exception:
                    pass
                _lo_gs, _hi_gs = _pgc_gs(
                    shooter, grade, shot_tool=_tool_gs,
                    scenario_mult=_sm_gs)
                from mesh_system import goalie_clamp_factor as _gcf_gs
                _gf_gs = _gcf_gs(goalie)
                _lo_gs, _hi_gs = _lo_gs * _gf_gs, _hi_gs * _gf_gs
                _gp_gs = max(_lo_gs, min(_hi_gs, 1.0 - adjusted_save_prob))
                adjusted_save_prob = 1.0 - _gp_gs
            except Exception:
                pass

        # Composite battle for this shot. After the personal clamp, which
        # would swallow it: most looks sit on one of the clamp's bounds.
        _skaters_d = [pl for pl in self._get_on_ice(defending_team)
                      if pl.primary_position != PlayerPosition.GOALIE]
        _skaters_a = [pl for pl in self._get_on_ice(attacking_team)
                      if pl.primary_position != PlayerPosition.GOALIE]
        _shot_xy = self._ppos_get(shooter)
        _skaters_d.sort(key=lambda d: self._ppos_dist(
            _shot_xy, self._ppos_get(d)))
        _kind = {ShotType.BREAKAWAY: "breakaway",
                 ShotType.TIP_IN: "netfront", ShotType.DEFLECTION: "netfront",
                 ShotType.REBOUND: "rebound",
                 ShotType.ONE_TIMER: "one_timer"}.get(
                     shot_type, "point" if location == ShotLocation.POINT
                     else "rush" if self._off_the_rush() else "shot")
        if _kind == "rush" and len(_skaters_a) > len(_skaters_d):
            _kind = "odd_man"
        _cf, _scenario = _ce.shot_factor(
            self, shooter, None if empty_net else goalie, _skaters_d,
            attacking_team, defending_team, kind=_kind,
            strength=self._composite_strength(
                attacking_team, defending_team),
            passer=self._last_passer(shooter, attacking_team),
            strike=self._moments_ago("_strike_mark", attacking_team, 5),
            set_play=self._moments_ago("_draw_mark", attacking_team, 6),
            empty_net=empty_net,
            three_on_three=self.period == 4 and not self.is_playoff,
            attackers=_skaters_a, location=str(
                getattr(location, "value", location)))
        self.scenario_counts[_scenario] = \
            self.scenario_counts.get(_scenario, 0) + 1
        adjusted_save_prob = 1.0 - min(0.98, max(
            0.0, (1.0 - adjusted_save_prob) * _cf))

        # Scoring Rate slider (explicit user override of the envelope,
        # applied exactly once here, after the personal clamp).
        mult = getattr(self, "scoring_multiplier", 1.0)
        try:
            import scoring_balance as _sbal_anchor
            mult = mult * _sbal_anchor.GAMESIM_LEVEL_ANCHOR
        except Exception:
            pass
        if mult != 1.0:
            goal_prob = (1.0 - adjusted_save_prob) * mult
            adjusted_save_prob = 1.0 - min(0.98, max(0.0, goal_prob))

        # Honest xG (SIM TRUTH lane): expected_goal above is a pre-goalie,
        # pre-clamp index -- logged team xG ran 5.89/team-game vs 2.59
        # goals and calibration buckets overstated goal rate up to 5x.
        # The final goal probability (post goalie/clamp/tilts) is the
        # probability the shot scores, so that is what the shot log, the
        # team xG ledger and GSAx tracking record.
        _final_goal_prob = max(0.0, min(0.98, 1.0 - adjusted_save_prob))
        try:
            _shots_log, _ = self._analytics_logs()
            if _shots_log and _shots_log[-1].get('shooter_id') == shooter.id:
                _shots_log[-1]['xg'] = round(_final_goal_prob, 3)
            self.expected_goals[attacking_team.team_name] = \
                self.expected_goals.get(attacking_team.team_name, 0.0) \
                - expected_goal + _final_goal_prob
        except Exception:
            pass
        expected_goal = _final_goal_prob

        # Resolve the shot
        if random.random() > adjusted_save_prob:
            # Goal scored
            # -- Controversy review (additive): a borderline crease play can
            #    be challenged by the defending coach BEFORE the goal hits
            #    the scoresheet, so a disallowed goal never needs stat surgery.
            _cz_verdict = "goal"
            try:
                from controversy_system import review_goal_scoring_play
                _cz_verdict = review_goal_scoring_play(
                    self, attacking_team, defending_team, shooter,
                    location, shot_type)
            except Exception:
                _cz_verdict = "goal"
            if _cz_verdict == "disallowed":
                # Waved off after review: no stats, restart with a faceoff.
                self._analytics_tag_shot("disallowed")
                self._resolve_faceoff(reason="disallowed goal",
                                       offending_team=attacking_team)
            else:
                goal_type = self._determine_goal_type(shot_type, location, save_type)
            
                # Record the goal
                self._record_goaltender_stats(goalie, 'goal', save_type, expected_goal, quality)
                self._analytics_tag_shot("goal")
                self._record_chance_grade(shooter, grade, True)
            
                # Handle assists -- Part B: the ONE shared decision.
                assists = self._award_assists(shooter, attacking_team, passer)
            
                self._handle_goal(attacking_team, shooter, assists, shot_type, location)
            
                # Log advanced goal details
                defending_team = (self.away_team if attacking_team is self.home_team
                                  else self.home_team)
                if defending_team.team_name in getattr(self, "goalie_pulled", set()):
                    _goal_strength = 'EN'
                elif self._is_team_on_power_play(attacking_team):
                    _goal_strength = 'PP'
                elif self._is_team_on_penalty_kill(attacking_team):
                    _goal_strength = 'SH'
                else:
                    _goal_strength = 'EV'
                _elapsed = max(0.0, self._period_length - self.clock)
                self.event_log.append({
                    'timestamp': _elapsed,
                    'duration': 1.0,
                    'type': 'GOAL_ADVANCED',
                    'details': {
                        'scorer_id': shooter.id,
                        'assist_ids': [p.id for p in assists],
                        'goaltender_id': goalie.id,
                        'goal_type': goal_type.value,
                        'expected_goal': round(expected_goal, 3),
                        'save_probability': round(adjusted_save_prob, 3),
                        'shot_quality': quality,
                        'period': self.period,
                        'strength': _goal_strength,
                        'time_str': f"{int(_elapsed // 60)}:{int(_elapsed % 60):02d}",
                    }
                })
        else:
            # Save made
            shot_power = random.randint(1, 10)  # Shot power factor
            rebound_control = self._determine_rebound_control(goalie, save_type, shot_type, shot_power)

            # Goalie personality: temperament shapes rebound control --
            # athletic scramblers kick out more second chances, technicians
            # swallow pucks. Shifts the outcome one rung up/down the ladder.
            try:
                import goalie_personality as _gp3
                _rshift = _gp3.rebound_shift(goalie)
                if _rshift > 0 and random.random() < _rshift:
                    _up = {ReboundControl.ABSORBED: ReboundControl.WEAK_REBOUND,
                           ReboundControl.CONTROLLED: ReboundControl.WEAK_REBOUND,
                           ReboundControl.DEFLECTED_AWAY: ReboundControl.WEAK_REBOUND,
                           ReboundControl.KICKED_OUT: ReboundControl.WEAK_REBOUND,
                           ReboundControl.WEAK_REBOUND: ReboundControl.DANGEROUS_REBOUND}
                    rebound_control = _up.get(rebound_control, rebound_control)
                elif _rshift < 0 and random.random() < -_rshift:
                    _down = {ReboundControl.DANGEROUS_REBOUND: ReboundControl.WEAK_REBOUND,
                             ReboundControl.WEAK_REBOUND: ReboundControl.CONTROLLED,
                             ReboundControl.KICKED_OUT: ReboundControl.CONTROLLED}
                    rebound_control = _down.get(rebound_control, rebound_control)
            except Exception:
                pass
            
            # Record the save
            self._record_goaltender_stats(goalie, 'save', save_type, expected_goal, quality)
            self._analytics_tag_shot("save")
            
            # Handle rebound outcome
            if rebound_control in [ReboundControl.WEAK_REBOUND, ReboundControl.DANGEROUS_REBOUND]:
                # Create a rebound opportunity
                self._resolve_rebound_chance(attacking_team, defending_team)
            else:
                # Regular save
                self._handle_save(goalie, shooter, shot_type, quality,
                                  defending_team=defending_team,
                                  shot_impact=shot_impact, distance=distance,
                                  xg=expected_goal)
            
            # Update goaltender fatigue
            self._update_goaltender_fatigue(goalie, quality)
            
            # Log advanced save details
            self.event_log.append({
                'timestamp': self._period_length - self.clock,
                'duration': 0.5,
                'type': 'SAVE_ADVANCED',
                'details': {
                    'shooter_id': shooter.id,
                    'goaltender_id': goalie.id,
                    'save_type': save_type.value,
                    'rebound_control': rebound_control.value,
                    'expected_goal': round(expected_goal, 3),
                    'save_probability': round(adjusted_save_prob, 3),
                    'shot_quality': quality
                }
            })

    def _calculate_shooter_skill(self, shooter, shot_type, quality, distance):
        """Calculate the shooter's skill for this specific shot.

        Revived (divergence #2): delegates to the ONE shared
        shooter_skill_composite -- the same 0.30/0.25/0.20/0.15/0.10
        weights both engines use. Kept as a method so any external
        callers keep working.
        """
        from mesh_system import shooter_skill_composite as _ssc3
        _sbase = {
            ShotType.ONE_TIMER: getattr(shooter, "one_timer", 10),
            ShotType.SLAP_SHOT: getattr(shooter, "slapshot", 10),
            ShotType.BACKHAND: getattr(shooter, "backhand", 10),
        }.get(shot_type, getattr(shooter, "wristshot", 10))
        return self._finishing(shooter, _sbase)

    def _calculate_goalie_skill(self, goalie, shot_type, location, quality):
        """Calculate goalie's skill for stopping this specific shot (legacy method for compatibility)."""
        base_skill = (
            goalie.goaltending * 0.4 +
            goalie.reflexes * 0.2 +
            goalie.positioning * 0.15 +
            goalie.rebound_control * 0.1 +
            goalie.composure * 0.1 +
            goalie.anticipation * 0.05
        )
        
        # Location-based adjustments
        location_modifier = {
            ShotLocation.CREASE: -5,
            ShotLocation.LOW_SLOT: -3,
            ShotLocation.HIGH_SLOT: 0,
            ShotLocation.LEFT_CIRCLE: 1,
            ShotLocation.RIGHT_CIRCLE: 1,
            ShotLocation.POINT: 3,
            ShotLocation.LEFT_WING: 2,
            ShotLocation.RIGHT_WING: 2
        }.get(location, 0)
        
        # Shot type modifiers
        type_modifier = {
            ShotType.TIP_IN: -4,
            ShotType.DEFLECTION: -3,
            ShotType.REBOUND: -2,
            ShotType.WRAPAROUND: -1,
            ShotType.SLAP_SHOT: 1,
            ShotType.WRIST_SHOT: 0,
            ShotType.SNAP_SHOT: 0,
            ShotType.BACKHAND: 1
        }.get(shot_type, 0)
        
        return base_skill + location_modifier + type_modifier


    def _check_rebound_created(self, goalie, shot_type):
        """Check if the save creates a rebound opportunity (legacy compatibility method)."""
        base_rebound_chance = 0.25
        
        # Shot type affects rebound chance
        type_modifier = {
            ShotType.SLAP_SHOT: 1.3,
            ShotType.WRIST_SHOT: 1.0,
            ShotType.SNAP_SHOT: 1.1,
            ShotType.TIP_IN: 0.8,
            ShotType.BACKHAND: 0.9,
            ShotType.WRAPAROUND: 0.7
        }.get(shot_type, 1.0)
        
        # Goalie rebound control (1-100 scale: avg ~69 -> factor 0.31;
        # the old (20 - rc)/20 assumed a 1-20 scale and went negative here)
        rebound_control_factor = max(0.05, (100 - goalie.rebound_control) / 100)
        
        rebound_chance = base_rebound_chance * type_modifier * rebound_control_factor
        
        return random.random() < rebound_chance

    def _resolve_rebound_chance(self, attacking_team, defending_team):
        """Resolve who gets the rebound and if it results in a goal.

        The goalie who kicked the puck out is credited with creating the
        rebound; the net-front battle then decides whether the attacker
        gets a second chance or the defender clears it.
        """
        attackers = [p for p in self._get_on_ice(attacking_team) if p.primary_position != PlayerPosition.GOALIE]
        defenders = [p for p in self._get_on_ice(defending_team) if p.primary_position != PlayerPosition.GOALIE]
        
        if not attackers:
            return False

        goalie = self._selected_goalie(defending_team)
        if goalie is not None:
            # The goalie kicked this puck out: he created the rebound.
            self.game_stats[goalie.id]['rebounds_created'] += 1
        
        # Rebound scramble: net-front battle, not a coronation. Smarter
        # players get there more often, but anyone can win the lottery.
        _rw = [max(1.0, p.anticipation + p.offensive_awareness)
               for p in attackers]
        best_attacker = random.choices(attackers, weights=_rw, k=1)[0]
        best_defender = max(defenders, key=lambda p: p.anticipation + p.defensive_awareness) if defenders else None
        
        _reb_margin = (self._battle_margin(
            (best_attacker.anticipation
             + best_attacker.offensive_awareness)
            * self._energy_mult(best_attacker),
            (best_defender.anticipation
             + best_defender.defensive_awareness)
            * self._energy_mult(best_defender), 10, 0.14,
            intercept=-0.7, bonus=-_ce.margin(_ce.rebound_control_factor(
                self, goalie, best_attacker, defending_team,
                attacking_team), 10)) if best_defender else 99)
        if _reb_margin > 0:
            # Attacker gets rebound - quick shot attempt

            # Rebound conversion via the shared netfront decision
            # (beta11 laneB: was flat 0.22, bypassing goalie quality,
            # fatigue, level anchor and scoring slider).
            try:
                from mesh_system import netfront_finish_chance as _nffc_gs
                _reb_p = _nffc_gs(best_attacker, goalie)
            except Exception:
                _reb_p = 0.185
            try:
                import scoring_balance as _sbal_reb
                _reb_p *= (_sbal_reb.GAMESIM_LEVEL_ANCHOR
                           * getattr(self, "scoring_multiplier", 1.0))
            except Exception:
                pass
            _reb_goal = random.random() < _reb_p
            # A second chance is a shot like any other: it was missing from
            # expected goals and the shot map, so every club seemed to
            # score about a goal a game more than its chances.
            self.expected_goals[attacking_team.team_name] = \
                self.expected_goals.get(attacking_team.team_name, 0.0) + _reb_p
            self._analytics_record_shot(
                best_attacker, attacking_team, defending_team,
                ShotLocation.CREASE, 8.0, ShotType.REBOUND, _reb_p, grade="A")
            self._analytics_tag_shot("goal" if _reb_goal else "save")
            self._record_chance_grade(best_attacker, "A", False)
            if _reb_goal:
                self._record_chance_grade(best_attacker, "A", True)
            if _reb_goal:
                self.game_stats[best_attacker.id]['rebounds_scored'] += 1
                self._update_shot_stats(best_attacker, attacking_team, defending_team,
                                        'high', 8.0, ShotType.REBOUND)
                self._record_goaltender_stats(goalie, 'goal', SaveType.PAD_SAVE, _reb_p, 'high')
                # Part B: rebound goals earn assists too -- the setup man is
                # selected by the shared decision (no pass branch ran here).
                self._touch_book(attacking_team, best_attacker)
                _reb_assists = self._award_assists(best_attacker, attacking_team)
                self._handle_goal(attacking_team, best_attacker, _reb_assists, ShotType.REBOUND, ShotLocation.CREASE)
                return True
            else:
                self._update_shot_stats(best_attacker, attacking_team, defending_team,
                                        'high', 8.0, ShotType.REBOUND)
                self._record_goaltender_stats(goalie, 'save', SaveType.PAD_SAVE, _reb_p, 'high')
                self._log_event(f"Rebound chance by {best_attacker.full_name}, saved by {goalie.full_name}!", "SAVE")
                # Possession model: the rebound save breaks up like any save.
                try:
                    import possession_model as _pmr
                    _rout = _pmr.after_shot(
                        "save", quality=0.55,
                        retain_shift=self._pp_retain_shift(
                            attacking_team))
                except Exception:
                    _rout = "retain"
                self._apply_shot_outcome(_rout, attacking_team,
                                         defending_team, goalie=goalie)
        else:
            # Defender wins the scramble: the siege is broken honestly --
            # the puck is cleared or goes loose, never silently retained.
            # (This was the second stickiness leak: the old code just
            # returned, leaving the attack in the O-zone.)
            try:
                import possession_model as _pmr2
                _dout = _pmr2.after_shot(
                    "save", quality=0.55,
                    retain_shift=self._pp_retain_shift(
                        attacking_team))
                if _dout == _pmr2.RETAIN:
                    _dout = _pmr2.DEFENSE  # won the battle: usually comes away with it
            except Exception:
                _dout = "defense"
            self._apply_shot_outcome(
                _dout, attacking_team, defending_team,
                goalie=self._selected_goalie(defending_team))
        
        return False

    def _pp_retain_shift(self, attacking_team):
        """Manpower retrieval shift for possession_model.after_shot
        (pass8 laneB): +PP_RETAIN_SHIFT attacking on the power
        play, -PP_RETAIN_SHIFT shorthanded, 0 even strength or
        when the lever is off (legacy exact)."""
        shift = float(getattr(self, "PP_RETAIN_SHIFT", 0.0) or 0.0)
        if not shift or attacking_team is None:
            return 0.0
        if self._is_team_on_power_play(attacking_team):
            return shift
        if self._is_team_on_penalty_kill(attacking_team):
            return -shift
        return 0.0

    def _apply_shot_outcome(self, outcome, attacking_team, defending_team,
                            goalie=None):
        """Apply the possession model's post-shot decision (shared decision).

        OUT_OF_PLAY -> puck over glass: whistle, defending-team
                   end-zone faceoff (pass7 laneB spec a).
        FREEZE  -> whistle, faceoff (the old goalie-freeze path).
        DEFENSE -> defending team gains clean possession; their breakout
                   comes next tick (the siege is broken, honestly).
        LOOSE   -> puck loose; the battle resolves next tick.
        RETAIN  -> nothing: the attack keeps the O-zone (the old default).
        """
        try:
            import possession_model as _pm
        except Exception:
            return  # fail safe: retain, exactly the old behavior
        if outcome == _pm.OUT_OF_PLAY and defending_team is not None:
            self.over_glass_called = \
                getattr(self, "over_glass_called", 0) + 1
            self._log_event(
                "Puck over the glass -- out of play, faceoff in the "
                f"{defending_team.team_name} zone.", "STOPPAGE")
            self._emit_pbp("puck_over_glass",
                           team=attacking_team.team_name,
                           offending_team=defending_team.team_name)
            self._forced_faceoff_team = defending_team
            self.possession_team = self._resolve_faceoff(
                reason="over_glass", offending_team=defending_team)
            self.current_situation = self._get_current_situation()
        elif outcome == _pm.FREEZE and defending_team is not None:
            self._log_event(
                f"{goalie.full_name} covers the puck for a faceoff."
                if goalie is not None else "Puck covered for a faceoff.",
                "STOPPAGE")
            self._emit_pbp("goalie_freeze", goalie=goalie,
                           team=defending_team.team_name,
                           home_score=self.home_score,
                           away_score=self.away_score)
            self._forced_faceoff_team = None
            self.possession_team = self._resolve_faceoff(reason="stoppage")
            self.current_situation = self._get_current_situation()
        elif outcome == _pm.DEFENSE and defending_team is not None:
            self.possession_team = defending_team
            self.possession_player = None
            self.possession_time = 0
            self._log_event(f"{defending_team.team_name} clears the rebound.",
                            "CLEAR")
        elif outcome == _pm.LOOSE:
            self.possession_team = None
            self.possession_player = None
            self.possession_time = 0
            self._log_event("Puck is loose after the shot.", "LOOSE_PUCK")
        # RETAIN: intentional no-op -- the attack keeps buzzing.

    def _handle_save(self, goalie, shooter, shot_type, quality, defending_team=None,
                     shot_impact=1, distance=None, xg=None):
        """Handle a save event. xg: the shot's chance of going in, for the
        commentary."""
        # The save tiers and the freeze/rebound model take a number. Handed
        # the word, both quietly treated every shot as an average one.
        quality = SHOT_QUALITY_VALUE.get(quality, quality)
        # -- Impact tier (additive): classify the save. A robbery on a
        # grade-A look can steal momentum; a tired wobbler just gets
        # stopped. Never changes whether the puck was stopped.
        save_impact = 1  # NORMAL
        try:
            import impact_system as _imp
            _sctx = _imp.build_context(self, goalie, defending_team)
            save_impact = _imp.classify_save_impact(
                goalie, shooter, quality, distance if distance is not None else 25.0, _sctx)
            _seff = _imp.save_effects(save_impact)
            if _seff["heat"]:
                self._live_heat = min(40.0, self._live_heat + _seff["heat"])
            _story = _imp.story_worthy(save_impact, goalie, _sctx)
            if save_impact == 2 and _story and defending_team is not None \
                    and _seff["momentum"]:
                # Momentum only moves at story moments -- a big save by a
                # star, at a key moment, or by a goalie having a special
                # night. Routine big stops stay quiet so the moment keeps
                # its meaning (mirrors the hit path's story gating).
                _imp.nudge_momentum(self, defending_team, _seff["momentum"])
                try:
                    from momentum import observe as _mom_observe6
                    _mom_observe6(self, "big_save", defending_team)
                except Exception:
                    pass
            _freeze_mult = _seff["freeze_mult"]
        except Exception:
            _story = False
            _freeze_mult = 1.0
        self._log_event(f"Shot by {shooter.full_name}, saved by {goalie.full_name}!", "SAVE")
        self._emit_pbp("save",
                       goalie=goalie,
                       shooter=shooter,
                       defending_team=getattr(goalie, "team_name", None),
                       shot_type=shot_type.value if hasattr(shot_type, "value") else str(shot_type),
                       quality=GameSim._pbp_num(xg),
                       impact={0: "tired", 1: "normal", 2: "big"}[save_impact],
                       story=_story)
        # Possession model (shared decision): a save breaks the attack up
        # like real hockey -- covers, clearances and loose pucks -- instead
        # of the old ~91% silent retain that chained saves into marathon
        # sieges (single-game SOG std ~13 vs real ~6). The OZ per-tick shot
        # rate is tuned against these tables so the ~29 SOG mean holds:
        # more, shorter possessions, same total volume. Goalie-personality
        # channels (freeze_mult, rebound_shift) stay live inside the model.
        _outcome = "retain"
        try:
            import possession_model as _pm2
            import goalie_personality as _gp4
            try:
                _rshift = _gp4.rebound_shift(goalie)
            except Exception:
                _rshift = 0.0
            _outcome = _pm2.after_shot(
                "save", quality=quality, freeze_mult=_freeze_mult,
                rebound_shift=_rshift,
                retain_shift=self._pp_retain_shift(
                    self._get_player_team(shooter)))
        except Exception:
            pass
        _attacking = self._get_player_team(shooter)
        self._apply_shot_outcome(_outcome, _attacking, defending_team,
                                 goalie=goalie)


    def _resolve_faceoff(self, reason=None, offending_team=None):
        """
        Stage 3 Enhancement: Determines faceoff winner with detailed mechanics and zone tracking.

        reason: stoppage that caused the draw ("period_start", "goal",
        "icing", "offside", "penalty", "penalty_shot", "stoppage"). The
        faceoff dot follows NHL placement rules (see _faceoff_location).
        offending_team: the team at fault for icing/offside/penalty whistles.
        """
        # The empty-net gamble survives ordinary whistles (icing, offside,
        # stoppages): the goalie stays out, as in real hockey. Only a penalty
        # whistle -- which changes manpower -- sends him back; goals and
        # period ends are handled by their own callers.
        if reason in ("penalty", "penalty_shot"):
            self._return_all_goalies()
        # Pass5: any whistle ends a regroup episode.
        self._regroup_episode = None
        # Rule 26: a delayed penalty is assessed at the next stoppage --
        # booked quietly, since this faceoff is the whistle.
        dp = getattr(self, "_delayed_penalty", None)
        if dp is not None and reason != "penalty":
            self._delayed_penalty = None
            self._book_penalty(dp["player"], dp["team"], *dp["infraction"])
        # Icing no-line-change: the restriction ends when the ensuing
        # faceoff is taken (cleared at the end of _resolve_faceoff for
        # reason == "icing"). This is a safety net for any other whistle.
        if reason != "icing":
            self._no_line_change_team = None
        # Any whistle ends the post-penalty OT 4v4: back to 3v3 (Rule 84.2)
        self._ot_4v4_until_whistle = False
        # A forced faceoff team (penalty/icing whistle) pins the draw to that
        # team's defensive zone; resolved winner-relative below.
        forced_team = getattr(self, '_forced_faceoff_team', None)
        self._forced_faceoff_team = None
        # Determine faceoff zone based on current zone
        if forced_team is not None:
            self.faceoff_zone = FaceoffZone.NEUTRAL_ZONE  # placeholder; remapped after winner known
        elif self.current_zone == Zone.OFFENSIVE_ZONE:
            # If we're in offensive zone, faceoff could be in either offensive or defensive zone of one team
            self.faceoff_zone = random.choice([FaceoffZone.OFFENSIVE_ZONE, FaceoffZone.DEFENSIVE_ZONE])
        elif self.current_zone == Zone.DEFENSIVE_ZONE:
            self.faceoff_zone = random.choice([FaceoffZone.OFFENSIVE_ZONE, FaceoffZone.DEFENSIVE_ZONE])
        else:
            self.faceoff_zone = FaceoffZone.NEUTRAL_ZONE

        self._faceoff_stoppage_line_changes()

        # Get centers for faceoff
        home_centers = [p for p in self._get_on_ice(self.home_team) if p.primary_position == PlayerPosition.CENTER]
        away_centers = [p for p in self._get_on_ice(self.away_team) if p.primary_position == PlayerPosition.CENTER]
        
        # Fallback to any non-goalie skater if no centers available
        # (a goalie must never take a faceoff)
        home_fallback = [p for p in self._get_on_ice(self.home_team)
                         if p.primary_position != PlayerPosition.GOALIE]
        away_fallback = [p for p in self._get_on_ice(self.away_team)
                         if p.primary_position != PlayerPosition.GOALIE]
        # Degenerate case: no skaters on ice for a side (shouldn't happen,
        # but must not crash the sim). Keep current possession.
        if not home_centers and not home_fallback:
            return self.possession_team or self.home_team
        if not away_centers and not away_fallback:
            return self.possession_team or self.home_team
        home_player = random.choice(home_centers) if home_centers else random.choice(home_fallback)
        away_player = random.choice(away_centers) if away_centers else random.choice(away_fallback)
        
        # Calculate faceoff skills with situational modifiers
        home_faceoff_skill = self._calculate_faceoff_skill(home_player, self.faceoff_zone, self.home_team)
        away_faceoff_skill = self._calculate_faceoff_skill(away_player, self.faceoff_zone, self.away_team)
        
        # Faceoff battle
        # Beta13 laneB: faceoff slope 0.38 -> 0.22 (talent gap
        # ~19 skill points moved the margin ~7 vs noise sd ~12;
        # real FO% spreads are ~55/45, not 62/38).
        _fo_margin = self._battle_margin(home_faceoff_skill,
                                         away_faceoff_skill, 15, 0.22,
                                         intercept=0.1,
                                         bonus=_ce.margin(_ce.faceoff_factor(
                                             self, home_player, away_player,
                                             self.home_team, self.away_team,
                                             set_play=self.faceoff_zone
                                             != FaceoffZone.NEUTRAL_ZONE),
                                             15))
        home_roll, away_roll = _fo_margin, 0.0
        
        # Determine outcome
        if home_roll > away_roll + 10:
            outcome = FaceoffOutcome.CLEAN_WIN
            winner = self.home_team
            winner_player = home_player
        elif home_roll > away_roll:
            outcome = FaceoffOutcome.DIRTY_WIN
            winner = self.home_team
            winner_player = home_player
        elif away_roll > home_roll + 10:
            outcome = FaceoffOutcome.CLEAN_WIN
            winner = self.away_team
            winner_player = away_player
        elif away_roll > home_roll:
            outcome = FaceoffOutcome.DIRTY_WIN
            winner = self.away_team
            winner_player = away_player
        else:
            outcome = FaceoffOutcome.BATTLE
            winner = random.choice([self.home_team, self.away_team])
            winner_player = home_player if winner is self.home_team else away_player
        
        if forced_team is not None:
            # Winner-relative: draw is in the forced team's defensive zone
            self.faceoff_zone = (FaceoffZone.DEFENSIVE_ZONE if winner == forced_team
                                 else FaceoffZone.OFFENSIVE_ZONE)
        # Update faceoff statistics
        self._update_faceoff_stats(home_player, away_player, winner_player, outcome)

        # Set zone based on faceoff location and update zone starts
        self._update_zone_starts(winner, self.faceoff_zone)
        if self.faceoff_zone == FaceoffZone.OFFENSIVE_ZONE:
            self._draw_mark = (self.period, self.clock, winner.team_name)

        # NHL faceoff dot for this stoppage (center ice after goals, the
        # offending team's end zone after icing/penalties, neutral-zone dots
        # after offsides, nearest dot otherwise).
        fx, fy = self._faceoff_location(reason, offending_team)

        # Log the faceoff
        zone_desc = self.faceoff_zone.value.replace('_', ' ')
        outcome_desc = outcome.value.replace('_', ' ')
        self._log_event(f"Faceoff in {zone_desc}: {winner_player.full_name} wins ({outcome_desc})", "FACEOFF")
        self._emit_pbp("faceoff",
                       winner_team=winner.team_name,
                       winner_player=winner_player,
                       home_center=home_player,
                       away_center=away_player,
                       zone=self.faceoff_zone.value,
                       outcome=outcome.value,
                       faceoff_x=round(fx, 1),
                       faceoff_y=round(fy, 1))
        self._faceoff_formation(winner, self.faceoff_zone, dot=(fx, fy))

        # A trailing coach may burn his timeout to set up the 6-on-5, then
        # keeps the goalie out for an offensive-zone draw (or a neutral-zone
        # draw for aggressive coaches).
        try:
            from goalie_pull import maybe_timeout_before_draw as _to_draw
            _to_draw(self, self.home_team, fx)
            _to_draw(self, self.away_team, fx)
        except Exception:
            pass
        self._maybe_pull_goalie_for_draw(fx)

        # Rule 81.2: the icing no-change restriction ends once the ensuing
        # faceoff is taken -- the tired line took its draw, play is live.
        if reason == "icing":
            self._no_line_change_team = None

        # The faceoff winner has clean possession: set both the team and
        # the carrier. (Callers used to leave possession_player=None, which
        # corrupted the state -- the sim thought a team was "attacking" with
        # no one carrying the puck, killing shots via the OZ gate and
        # producing the wild game-to-game SOG swings.)
        self.possession_team = winner
        self.possession_player = winner_player
        self.possession_time = 0
        self._touch_clear()  # pass6: ledger restarts at the draw
        self._touch_book(winner, winner_player)
        # The draw is at a known dot -- recompute the zone from the winner's
        # perspective so the next tick dispatches to the right zone handler.
        self._refresh_zone_state(winner)
        return winner

    def _faceoff_stoppage_line_changes(self):
        # R21: verbatim extraction from _resolve_faceoff (stoppage
        # line changes before the draw). Reads self.faceoff_zone /
        # self.current_zone; no return value.
        # Real shift engine: line changes at the stoppage, before the draw.
        # Away team declares first (rolls rotation); home team matches with
        # last change (if the coach's tactic_line_matching is Aggressive).
        # Icing-frozen team cannot change.
        try:
            from shift_engine import (
                get_shift_state, stoppage_change, emit_line_change_event,
            )
            _fz = self.faceoff_zone
            # Zone from each team's perspective for the stoppage logic
            def _zone_for(team):
                is_home = team is self.home_team
                if _fz == FaceoffZone.OFFENSIVE_ZONE:
                    # Offensive zone faceoff: need to know WHOSE zone.
                    # Use the winner-relative logic below; for now, use
                    # current_zone as an approximation.
                    return "offensive" if (
                        (is_home and self.current_zone == Zone.OFFENSIVE_ZONE) or
                        (not is_home and self.current_zone == Zone.DEFENSIVE_ZONE)
                    ) else "defensive"
                elif _fz == FaceoffZone.DEFENSIVE_ZONE:
                    return "defensive" if (
                        (is_home and self.current_zone == Zone.DEFENSIVE_ZONE) or
                        (not is_home and self.current_zone == Zone.OFFENSIVE_ZONE)
                    ) else "offensive"
                return "neutral"
            _frozen = getattr(self, "_no_line_change_team", None)
            # Away declares first
            _ast = get_shift_state(self, self.away_team)
            _ainfo = stoppage_change(
                self, self.away_team, _ast, is_home=False,
                zone=_zone_for(self.away_team),
                icing_frozen=_frozen is self.away_team)
            emit_line_change_event(self, self.away_team, _ainfo)
            # Home matches (if Aggressive matching; otherwise rolls)
            _hst = get_shift_state(self, self.home_team)
            _do_match = (getattr(self.home_team, "tactic_line_matching",
                                 "Standard") == "Aggressive")
            _hinfo = stoppage_change(
                self, self.home_team, _hst, is_home=True,
                away_line=_ast.f_line if _do_match else None,
                zone=_zone_for(self.home_team),
                icing_frozen=_frozen is self.home_team)
            emit_line_change_event(self, self.home_team, _hinfo)
        except Exception:
            pass

    # The nine NHL faceoff dots (x, y): center, four neutral-zone, four end-zone.
    _FACEOFF_DOT_CENTER = (100.0, 42.5)
    _FACEOFF_DOTS_NZ = ((69.0, 30.0), (69.0, 55.0), (131.0, 30.0), (131.0, 55.0))
    _FACEOFF_DOTS_EZ_HOME = ((31.0, 30.0), (31.0, 55.0))
    _FACEOFF_DOTS_EZ_AWAY = ((169.0, 30.0), (169.0, 55.0))

    def _faceoff_location(self, reason, offending_team):
        """Pick the NHL faceoff dot for a stoppage.

        Rules (simplified but true to the NHL rulebook):
        - goals / period starts / penalty shots -> center ice
        - icing -> offending team's defensive-zone dot, strong side
        - penalty -> penalized team's defensive-zone dot, strong side
          (the power play starts with an offensive-zone draw)
        - offside -> nearest neutral-zone dot
        - intentional offside (Rule 83.4) -> offending team's defensive zone
        - everything else -> nearest dot to the puck
        """
        px, py = self.puck_pos if getattr(self, 'puck_pos', None) else (100.0, 42.5)
        strong_left = py < 42.5

        def ez_dot(team):
            dots = (self._FACEOFF_DOTS_EZ_HOME if team is self.home_team
                    else self._FACEOFF_DOTS_EZ_AWAY)
            return dots[0] if strong_left else dots[1]

        def nearest(dots):
            return min(dots, key=lambda d: (d[0] - px) ** 2 + (d[1] - py) ** 2)

        if reason in ("period_start", "goal", "penalty_shot"):
            return self._FACEOFF_DOT_CENTER
        if reason == "icing" and offending_team is not None:
            return ez_dot(offending_team)
        if reason == "penalty" and offending_team is not None:
            return ez_dot(offending_team)
        if reason == "over_glass" and offending_team is not None:
            # Puck out of play in the attacking zone: draw at the
            # defending (offending-for-placement) end-zone dot.
            return ez_dot(offending_team)
        if reason == "offside":
            return nearest(self._FACEOFF_DOTS_NZ)
        if reason == "offside_intentional" and offending_team is not None:
            return ez_dot(offending_team)
        all_dots = ((self._FACEOFF_DOT_CENTER,) + self._FACEOFF_DOTS_NZ
                    + self._FACEOFF_DOTS_EZ_HOME + self._FACEOFF_DOTS_EZ_AWAY)
        return nearest(all_dots)

    def _calculate_faceoff_skill(self, player, faceoff_zone, team):
        """Calculate faceoff skill with zone and situation modifiers."""
        base_skill = player.faceoffs * 1.0

        # A fresh timeout steadies the draw unit: one-shot bonus.
        try:
            from goalie_pull import timeout_faceoff_boost as _to_boost
            base_skill += _to_boost(self, team)
        except Exception:
            pass

        # Fatigue affects faceoff performance
        fatigue_factor = self._energy_mult(player)
        base_skill *= fatigue_factor
        base_skill *= self._familiarity_factor(player, team)
        
        # Zone modifiers
        if faceoff_zone == FaceoffZone.OFFENSIVE_ZONE:
            # Offensive zone faceoffs favor attacking mindset
            base_skill += player.offensive_awareness * 0.3
        elif faceoff_zone == FaceoffZone.DEFENSIVE_ZONE:
            # Defensive zone faceoffs favor defensive awareness
            base_skill += player.defensive_awareness * 0.3
        
        # Special situation modifiers (team-centric: the home-centric
        # situation enum would give the wrong team the bonus on away PPs)
        if self._is_team_on_power_play(team):
            base_skill += 3  # Slight advantage on power play
        elif self._is_team_on_penalty_kill(team):
            base_skill += 5  # Bigger advantage when shorthanded (more important)
        
        return base_skill

    def _update_faceoff_stats(self, home_player, away_player, winner_player, outcome):
        """Update faceoff statistics for both players."""
        # Ensure both participants are registered (they were selected for
        # the event, so they must have stat entries)
        self._ensure_player_registered(home_player)
        self._ensure_player_registered(away_player)
        # Update basic faceoff stats
        self.game_stats[home_player.id]['faceoffs_taken'] += 1
        self.game_stats[away_player.id]['faceoffs_taken'] += 1
        
        # Update zone-specific stats
        zone_stat_key = f"faceoffs_{self.faceoff_zone.value}"
        self.game_stats[home_player.id][zone_stat_key] += 1
        self.game_stats[away_player.id][zone_stat_key] += 1
        
        # Update win/loss stats
        if winner_player == home_player:
            self.game_stats[home_player.id]['faceoffs_won'] += 1
            self.game_stats[away_player.id]['faceoffs_lost'] += 1
            self.team_stats[self.home_team.team_name]['faceoffs_won'] += 1
            self.team_stats[self.away_team.team_name]['faceoffs_lost'] += 1
        else:
            self.game_stats[away_player.id]['faceoffs_won'] += 1
            self.game_stats[home_player.id]['faceoffs_lost'] += 1
            self.team_stats[self.away_team.team_name]['faceoffs_won'] += 1
            self.team_stats[self.home_team.team_name]['faceoffs_lost'] += 1

    def _update_zone_starts(self, winning_team, faceoff_zone):
        """Update zone start statistics and set current zone."""
        if faceoff_zone == FaceoffZone.OFFENSIVE_ZONE:
            # Winning team starts in offensive zone
            self.current_zone = Zone.OFFENSIVE_ZONE
            for player in self._get_on_ice(winning_team):
                if player.id in self.game_stats:
                    self.game_stats[player.id]['zone_starts_offensive'] += 1
            
            # Losing team starts in defensive zone
            losing_team = self.away_team if winning_team is self.home_team else self.home_team
            for player in self._get_on_ice(losing_team):
                if player.id in self.game_stats:
                    self.game_stats[player.id]['zone_starts_defensive'] += 1
                    
        elif faceoff_zone == FaceoffZone.DEFENSIVE_ZONE:
            # Winning team starts in defensive zone (their own end)
            self.current_zone = Zone.DEFENSIVE_ZONE
            for player in self._get_on_ice(winning_team):
                if player.id in self.game_stats:
                    self.game_stats[player.id]['zone_starts_defensive'] += 1
            
            # Losing team starts in offensive zone
            losing_team = self.away_team if winning_team is self.home_team else self.home_team
            for player in self._get_on_ice(losing_team):
                if player.id in self.game_stats:
                    self.game_stats[player.id]['zone_starts_offensive'] += 1
        else:
            # Neutral zone start
            self.current_zone = Zone.NEUTRAL_ZONE

    def _manpower_penalties(self, team):
        """Penalties that actually reduce on-ice strength.

        Excludes coincidental minors/majors (offsetting) and misconducts,
        which keep a player in the box without changing manpower.
        """
        plist = self.home_penalties if team is self.home_team else self.away_penalties
        return [p for p in plist if p.get('manpower_loss', True)]

    def _get_current_situation(self):
        """
        Stage 3: Determine the current special situation based on penalties.

        Regular-season overtime is 3v3 (NHL Rule 84), so the manpower base
        there is 4 (3 skaters + goalie); penalties adjust from there (4v3,
        3v3, ...). Everywhere else the base is 6 (5 skaters + goalie).
        """
        home_penalty_count = len(self._manpower_penalties(self.home_team))
        away_penalty_count = len(self._manpower_penalties(self.away_team))

        # Regular-season overtime is 3v3: base manpower is 4 (3 skaters +
        # goalie), not 6. Without this the OT period read EVEN_STRENGTH and
        # the intended 3v3 1.25x open-ice volume boost never fired.
        # Playoff OT is 5v5 sudden death -- base stays 6.
        _ot_3v3 = (getattr(self, "_ot_sudden_death", False)
                   and not getattr(self, "is_playoff", False))
        _base = 4 if _ot_3v3 else 6

        home_skaters = _base - home_penalty_count
        away_skaters = _base - away_penalty_count

        # Ensure minimum of 3 skaters per team
        home_skaters = max(3, home_skaters)
        away_skaters = max(3, away_skaters)

        if home_skaters == away_skaters:
            if home_skaters == _base:
                return (SpecialSituation.THREE_ON_THREE if _ot_3v3
                        else SpecialSituation.EVEN_STRENGTH)
            elif home_skaters == _base - 1:
                return SpecialSituation.FOUR_ON_FOUR
            elif home_skaters == _base - 2:
                return SpecialSituation.THREE_ON_THREE
            else:
                return SpecialSituation.EVEN_STRENGTH  # Fallback
        elif home_skaters > away_skaters:
            if home_skaters == _base and away_skaters == _base - 1:
                return SpecialSituation.POWER_PLAY  # Home team power play
            elif home_skaters == _base and away_skaters == _base - 2:
                # 5v3 (two minor penalties): a power play, not 6v5. The old
                # SIX_ON_FIVE label starved the 5v3 xG branch (3.0x) because
                # _man_advantage_xg_factor only fires on POWER_PLAY.
                return SpecialSituation.POWER_PLAY
            elif home_skaters == _base - 1 and away_skaters == _base - 2:
                return SpecialSituation.POWER_PLAY
            elif home_skaters == _base - 1 and away_skaters == _base - 3:
                return SpecialSituation.FOUR_ON_THREE
            elif home_skaters == 4 and away_skaters == 3:
                return SpecialSituation.FOUR_ON_THREE  # OT 4v3
            else:
                return SpecialSituation.POWER_PLAY
        else:  # away_skaters > home_skaters
            if away_skaters == _base and home_skaters == _base - 1:
                return SpecialSituation.PENALTY_KILL  # Home team penalty kill
            elif away_skaters == _base and home_skaters == _base - 2:
                # 3v5 (two minors against): a penalty kill. See note above.
                return SpecialSituation.PENALTY_KILL
            elif away_skaters == _base - 1 and home_skaters == _base - 2:
                return SpecialSituation.PENALTY_KILL
            elif away_skaters == _base - 1 and home_skaters == _base - 3:
                return SpecialSituation.THREE_ON_FOUR
            elif away_skaters == 4 and home_skaters == 3:
                return SpecialSituation.THREE_ON_FOUR  # OT 3v4
            else:
                return SpecialSituation.PENALTY_KILL

    def _select_formation(self, team, situation):
        """
        Stage 3: Select appropriate formation based on situation.

        The team's installed PP/PK system (tactics.py) -- a coaching
        decision, not a dice roll. Falls back to the old random pick
        when no system is installed.
        """
        try:
            import tactics as _tx
            tk = _tx.team_tactics(team)
            if situation == SpecialSituation.POWER_PLAY:
                key = tk.get("pp", "umbrella")
                if key in _tx.POWERPLAY_SYSTEMS:
                    return ("pp", key)
            elif situation == SpecialSituation.PENALTY_KILL:
                key = tk.get("pk", "diamond")
                if key in _tx.PENALTY_KILL_SYSTEMS:
                    return ("pk", key)
        except Exception:
            pass
        if situation == SpecialSituation.POWER_PLAY:
            formations = list(PowerPlayFormation)
            return random.choice(formations)
        elif situation == SpecialSituation.PENALTY_KILL:
            formations = list(PenaltyKillFormation)
            return random.choice(formations)
        else:
            return None  # Even strength doesn't use special formations

    def _apply_situation_modifiers(self, base_chance, situation, formation=None, attacking_team=None, defending_team=None):
        """
        Stage 3: Apply modifiers based on special situations.
        """
        modifier = 1.0
        
        if situation == SpecialSituation.POWER_PLAY:
            # Pass7 laneB: PP_VOLUME_MODIFIER legacy 1.75 priced the
            # extra man twice (possession battles already price
            # entry/keep-in/clear/setup); candidate 1.15 = NHL
            # PP/EV shot-rate ratio. Formation pp_shots factor
            # still multiplies on top (re-measured, laneB census).
            modifier = float(self.PP_VOLUME_MODIFIER)
            # Pass11 laneC opp-mix: volume scalar + graded
            # edge>=2 premium (5v3 maps to POWER_PLAY, so the
            # SIX_ON_FIVE branch below is dead; mode 0 = x1.0).
            _om = self._pp_oppmix_params()
            modifier *= _om[2]
            if _om[3] != 1.0:
                try:
                    _edge = abs(
                        len(self._manpower_penalties(self.home_team))
                        - len(self._manpower_penalties(self.away_team)))
                except Exception:
                    _edge = 0
                if _edge >= 2:
                    modifier *= _om[3]
            if isinstance(formation, tuple) and formation[0] == "pp":
                try:
                    import tactics as _tx
                    modifier *= _tx.POWERPLAY_SYSTEMS[formation[1]].get(
                        "pp_shots", 1.0)
                except Exception:
                    pass
            elif formation == PowerPlayFormation.UMBRELLA:
                modifier += 0.1  # Extra 10% for umbrella formation
            elif formation == PowerPlayFormation.OVERLOAD:
                modifier += 0.05  # Extra 5% for overload
        elif situation == SpecialSituation.SIX_ON_FIVE:
            modifier = 2.4  # 5v3: near-automatic pressure
        elif situation == SpecialSituation.FOUR_ON_THREE:
            modifier = 2.6  # 4v3: maximum space
        elif situation == SpecialSituation.PENALTY_KILL:
            modifier = 0.6  # 40% reduction for penalty kill
            if isinstance(formation, tuple) and formation[0] == "pk":
                # The shorthanded team's own system: an aggressive kill
                # hunts shorthanded rushes, a passive box just survives.
                try:
                    # One channel: resolve_team_tactics carries the
                    # PK system threat x legacy PK posture, and the
                    # PP side's aggression (pp_sh_risk) feeds it --
                    # same numbers quick_sim reads via matchup.
                    if attacking_team is not None:
                        _sh = self._tactics(attacking_team).get(
                            "sh_threat", 1.0)
                        if defending_team is not None:
                            _sh *= self._tactics(defending_team).get(
                                "pp_sh_risk", 1.0)
                    else:
                        import tactics as _tx
                        _sh = _tx.PENALTY_KILL_SYSTEMS[formation[1]].get(
                            "sh_threat", 1.0)
                    modifier *= 0.7 + 0.3 * _sh
                except Exception:
                    pass
            elif formation == PenaltyKillFormation.DIAMOND:
                modifier += 0.1  # Better defense with diamond
            elif formation == PenaltyKillFormation.BOX:
                modifier += 0.05  # Slight improvement with box
        elif situation == SpecialSituation.FIVE_ON_SIX:
            modifier = 0.45  # 3v5: almost no offense
        elif situation == SpecialSituation.THREE_ON_FOUR:
            modifier = 0.5  # 3v4: desperate heaves
        elif situation == SpecialSituation.FOUR_ON_FOUR:
            modifier = 1.15  # Slight increase for 4v4 (more open ice)
        elif situation == SpecialSituation.THREE_ON_THREE:
            modifier = 1.25  # Significant increase for 3v3 (very open)
        
        return base_chance * modifier

    def _is_team_on_power_play(self, team):
        """Check if a team is currently on the power play.

        Any man-advantage counts: 5v4, 5v3 (SIX_ON_FIVE), 4v3
        (FOUR_ON_THREE). Situation enums are from the home team's
        perspective.
        """
        situation = self._get_current_situation()
        if team is self.home_team:
            return situation in (SpecialSituation.POWER_PLAY,
                                 SpecialSituation.FOUR_ON_THREE,
                                 SpecialSituation.SIX_ON_FIVE)
        else:
            # Away team is on the PP when the home team is killing one.
            return situation in (SpecialSituation.PENALTY_KILL,
                                 SpecialSituation.FIVE_ON_SIX,
                                 SpecialSituation.THREE_ON_FOUR)

    def _is_team_on_penalty_kill(self, team):
        """Check if a team is currently on the penalty kill.

        Any man-disadvantage counts: 4v5, 3v5 (FIVE_ON_SIX), 3v4
        (THREE_ON_FOUR).
        """
        situation = self._get_current_situation()
        if team is self.home_team:
            return situation in (SpecialSituation.PENALTY_KILL,
                                 SpecialSituation.THREE_ON_FOUR,
                                 SpecialSituation.FIVE_ON_SIX)
        else:
            # Away team is killing when the home team has the advantage.
            return situation in (SpecialSituation.POWER_PLAY,
                                 SpecialSituation.SIX_ON_FIVE,
                                 SpecialSituation.FOUR_ON_THREE)

    def _select_special_teams_formation(self, team, situation):
        """
        Stage 3: Select appropriate formation based on situation.
        """
        if situation in [SpecialSituation.POWER_PLAY, SpecialSituation.SIX_ON_FIVE, SpecialSituation.FOUR_ON_THREE]:
            # Power play formations
            formations = [PowerPlayFormation.UMBRELLA, PowerPlayFormation.OVERLOAD, 
                         PowerPlayFormation.SPREAD, PowerPlayFormation.CRASH_NET]
            return random.choice(formations)
        elif situation in [SpecialSituation.PENALTY_KILL, SpecialSituation.FIVE_ON_SIX, SpecialSituation.THREE_ON_FOUR]:
            # Penalty kill formations
            formations = [PenaltyKillFormation.BOX, PenaltyKillFormation.DIAMOND,
                         PenaltyKillFormation.TRIANGLE, PenaltyKillFormation.AGGRESSIVE]
            return random.choice(formations)
        else:
            return None

    def _call_background_penalty(self, attacking_team, defending_team):
        """Obstruction-type penalty away from the puck (both teams at risk)."""
        # Slightly more likely against the defending team (they're chasing)
        team = defending_team if random.random() < 0.55 else attacking_team
        skaters = [p for p in self._get_on_ice(team)
                   if p.primary_position != PlayerPosition.GOALIE]
        if not skaters:
            return self._resolve_loose_puck_battle()
        # Undisciplined players (low discipline) take more penalties.
        # Attributes are 1-100: weight runs ~2x (saintly) to ~10x (goon).
        carrier = getattr(self, "possession_player", None)
        victim = carrier if team is defending_team else None
        other = attacking_team if team is defending_team else defending_team

        def _pen_weight(p):
            return (max(1.0, (100 - getattr(p, 'discipline', 70)) * 0.2)
                    * _ce.penalty_factor(self, p, victim, team, other))
        total = sum(_pen_weight(p) for p in skaters)
        r = random.random() * total
        culprit = skaters[0]
        for p in skaters:
            r -= _pen_weight(p)
            if r <= 0:
                culprit = p
                break
        # Obstruction fouls only for the background call
        name = random.choices(
            ["Hooking", "Holding", "Interference", "Tripping", "Slashing",
             "High-sticking", "Cross-checking", "Too many men", "Delay of game",
             "Fighting"],
            weights=[16, 14, 12, 12, 8, 6, 5, 3, 2, 1.5])[0]
        minutes, detail = 2, ""
        if name == "High-sticking" and random.random() < \
                self._pp_oppmix_params()[4]:
            minutes, detail = 4, "double minor"
        elif name == "Fighting":
            minutes, detail = 5, "major"
        self._resolve_penalty(culprit, team, infraction=(name, minutes, detail))
        return "Penalty", attacking_team

    def _resolve_penalty(self, player, team, infraction=None, victim=None):
        """
        NHL-style penalty call: named infraction, realistic length, whistle,
        and a defensive-zone faceoff for the offending team.
        infraction may be a (name, minutes, detail) tuple to force a call.

        Rule 26 (delayed penalty): when the offending team does not have the
        puck, the referee signals but play continues -- the non-offending
        team gets the extra attacker, and the whistle comes when the
        offending team touches the puck. A goal during the delay washes out
        a minor (handled in _handle_goal); any other stoppage assesses the
        call (handled in _resolve_faceoff).
        """
        if infraction is None:
            _om = self._pp_oppmix_params()
            name, penalty_length, detail = _draw_infraction(
                fight_mult=self._fight_weight_mult(),
                scrum_mult=self._scrum_weight_mult(),
                play_mult=self._play_weight_mult(),
                double_p=_om[4], major_p=_om[5])
        else:
            name, penalty_length, detail = infraction

        # Dirty plays are usually called. A miss goes unwhistled and the
        # other bench remembers it.
        if name in _physicality.DIRTY_INFRACTIONS:
            _physicality.note_dirty_watch(self, player, team, name)
            if _physicality.is_missed_call(self, name):
                _physicality.apply_missed_call(self, player, team, name,
                                               victim=victim)
                return
        opponent = None
        if name == "Fighting":
            # The willing drop the gloves, not whoever stood nearest.
            others = (self.away_team if team is self.home_team
                      else self.home_team)
            player = _physicality.pick_fight_instigator(
                self._on_ice_skaters(team), heat=self._live_heat,
                rivalry=_physicality.rivalry_heat_between(
                    self.rivalries, self.home_team, self.away_team),
                sim=self) or player
            opponent = _physicality.pick_willing_combatant(
                self._on_ice_skaters(others), foe=player, sim=self)

        if (name != "Fighting"
                and getattr(self, "_delayed_penalty", None) is None
                and getattr(self, "possession_team", None) is not None
                and self.possession_team != team):
            self._delayed_penalty = {"player": player, "team": team,
                                     "infraction": (name, penalty_length, detail),
                                     "ticks": 0, "seconds": 0,
                                     "cap_seconds": random.randint(6, 14)}
            opposing = self.away_team if team is self.home_team else self.home_team
            self._pull_goalie(opposing, delayed=True)  # 6th attacker
            self._log_event(
                f"Delayed penalty coming up on {player.full_name} "
                f"({team.team_name}, {name}) -- play continues!", "PENALTY")
            self._emit_pbp("delayed_penalty", player=player,
                           team=team.team_name, infraction=name,
                           minutes=penalty_length,
                           home_score=self.home_score,
                           away_score=self.away_score)
            return

        self._whistle_penalty(player, team, name, penalty_length, detail,
                              opponent=opponent)

    def _whistle_penalty(self, player, team, name, penalty_length, detail,
                         opponent=None):
        """Book a penalty and blow the whistle immediately (faceoff in the
        offending team's defensive zone). Used for immediate calls and for
        forcing a delayed call at a period boundary. opponent: the man who
        answered, for Fighting."""
        self._book_penalty(player, team, name, penalty_length, detail,
                           opponent=opponent)
        # Whistle: play stops, faceoff in the offending team's defensive zone
        self._forced_faceoff_team = team
        self.possession_team = self._resolve_faceoff(reason="penalty",
                                                     offending_team=team)
        self.current_situation = self._get_current_situation()

    # ------------------------------------------------------------------
    # Tension / punishment / brawl hooks (reputation_system logic, engine
    # mechanics). All guarded: if reputation_system is unavailable the sim
    # behaves exactly as before.
    # ------------------------------------------------------------------
    def _find_head_coach(self, team):
        try:
            from game_classes import StaffRole
            found = team.get_staff_by_role(StaffRole.HEAD_COACH)
            return found[0] if found else None
        except Exception:
            return None

    # -- Coach instructions (impact-tier engine; additive) --
    def set_coach_instruction(self, team_name, instruction):
        """Set a coach instruction for a team (e.g. "play_harder").

        Consumed by the impact-tier classifiers. Pass None to clear.
        """
        try:
            if not hasattr(self, "_coach_instructions"):
                self._coach_instructions = {}
            if instruction:
                self._coach_instructions[team_name] = instruction
            else:
                self._coach_instructions.pop(team_name, None)
        except Exception:
            pass

    def set_team_talk_boost(self, team_name: str, multiplier: float):
        """FM-style: apply a team-talk/morale multiplier to a team's scoring.
        Ported from AdvancedGameSim 2026-10-04 for unified engine interface.
        """
        try:
            if not hasattr(self, "team_boost"):
                self.team_boost = {}
            self.team_boost[team_name] = max(0.9, min(1.1, multiplier))
        except Exception:
            pass

    def _instruction_effect(self, team_name, channel, default=1.0):
        """D1: this team's instruction effect channel (ported from
        AdvancedGameSim 2026-10-04). Multipliers are efficacy-scaled on
        the delta (bounded). Never raises.
        """
        try:
            from mesh_system import (coach_instruction_effects as _cie,
                                     coach_instruction_efficacy as _ceff)
            _instrs = getattr(self, "_coach_instructions", {}) or {}
            _fx = _cie(_instrs.get(team_name, ""))
            _v = float(_fx.get(channel, default))
            if _v == default:
                return default
            # GameSim doesn't track separate coach objects; use default efficacy
            _eff = 0.7  # conservative default
            try:
                _coach = None  # GameSim coach lookup would go here
                if _coach is not None:
                    _eff = _ceff(_coach)
            except Exception:
                pass
            return 1.0 + (_v - 1.0) * _eff
        except Exception:
            return default

    def get_coach_instruction(self, team):
        try:
            return self._coach_instructions.get(
                getattr(team, "team_name", None))
        except Exception:
            return None

    def _live_tension(self):
        return min(100.0, self._tension_base + self._live_heat)

    def _game_state_for(self, team):
        sd = self.home_score - self.away_score
        if team is not self.home_team:
            sd = -sd
        return {"score_diff": sd, "period": getattr(self, "period", 1),
                "is_playoff": self.is_playoff, "tension": self._live_tension(),
                "opponent": (self.away_team if team is self.home_team
                             else self.home_team)}

    def _evaluate_punishment_orders(self):
        """Pre-game: does either coach send his guys out? Score is 0-0, so
        only real bad blood can trigger it this early."""
        try:
            from reputation_system import order_punishment, respond_to_punishment
        except Exception:
            return
        self._punishment_orders = {}
        self._retaliation_mod = 1.0
        for team, coach, opp_coach in (
                (self.home_team, self._home_coach, self._away_coach),
                (self.away_team, self._away_coach, self._home_coach)):
            if coach is None:
                continue
            try:
                res = order_punishment(coach, team, self._game_state_for(team),
                                       rivalries=self.rivalries)
            except Exception:
                continue
            self._punishment_orders[team.team_name] = res
            if res.get("ordered"):
                self._log_event(res.get("story", ""), "COACH")
                self._emit_pbp("coach_order", team=team.team_name,
                               coach=getattr(coach, "full_name", "Coach"),
                               story=res.get("story", ""))
                self._note_retaliation(opp_coach)
                # The rarest script in hockey: a premeditated line brawl off
                # the opening draw, answering a fresh violent incident
                # (NYR-NJD, Apr 3 2024: five simultaneous fights two seconds
                # in, after Rempe's suspendable elbow the last meeting).
                # ~1 in 5 NHL seasons: keep the roll tiny.
                try:
                    from reputation_system import fresh_violent_incident
                    opp_team = (self.away_team if team is self.home_team
                                else self.home_team)
                    if (self._opening_brawl is None
                            and fresh_violent_incident(self.rivalries, team,
                                                       opp_team)
                            and random.random() < 0.04):
                        self._opening_brawl = team.team_name
                except Exception:
                    pass

    def _reevaluate_punishment_orders(self):
        """Start of the 3rd: the Maurice spot develops mid-game. Only newly
        ordered coaches get announced."""
        try:
            from reputation_system import order_punishment
        except Exception:
            return
        for team, coach, opp_coach in (
                (self.home_team, self._home_coach, self._away_coach),
                (self.away_team, self._away_coach, self._home_coach)):
            if coach is None or self._punishment_orders.get(team.team_name, {}).get("ordered"):
                continue
            try:
                res = order_punishment(coach, team, self._game_state_for(team),
                                       rivalries=self.rivalries)
            except Exception:
                continue
            self._punishment_orders[team.team_name] = res
            if res.get("ordered"):
                self._log_event(f"3rd period -- {res.get('story', '')}", "COACH")
                self._emit_pbp("coach_order", team=team.team_name,
                               coach=getattr(coach, "full_name", "Coach"),
                               story=res.get("story", ""))
                self._note_retaliation(opp_coach)

    def _note_retaliation(self, opp_coach):
        """The other bench answers a punishment order -- or pointedly doesn't."""
        try:
            from reputation_system import respond_to_punishment
            resp = respond_to_punishment(opp_coach, {"tension": self._live_tension()})
        except Exception:
            return
        if resp and resp.get("responds"):
            self._retaliation_mod = max(self._retaliation_mod,
                                        resp.get("retaliation_mod", 1.0))
            self._live_heat = min(40.0, self._live_heat + resp.get("tension_delta", 0) / 2.0)
            self._log_event(resp.get("story", ""), "COACH")

    def _init_situations(self):
        """Per-team pre-game situational finishing edge.

        Compounds morale (room state, chemistry, recent dynamics), coaching
        (influence, buy-in, GM trust, line control) and youth hunger into one
        xG multiplier per side. Additive and inert when unused; never raises.
        """
        self._situation_edge = {"home": 1.0, "away": 1.0}
        self._situation_breakdown = {}
        try:
            from reputation_system import situations_factor as _sf
            for _key, _team in (("home", self.home_team), ("away", self.away_team)):
                _bd = _sf(_team, {"is_playoff": self.is_playoff})
                self._situation_breakdown[_key] = _bd
                self._situation_edge[_key] = float(_bd.get("xg_mult", 1.0))
                if abs(_bd.get("score", 0)) >= 3.5:
                    self._log_event(f"Pregame -- {_bd.get('story', '')}",
                                    "SITUATION")
        except Exception:
            pass

    def _situation_xg_factor(self, attacking_team):
        """Finishing multiplier for the attacking side from the situations
        factor (+/-8% at the extremes)."""
        try:
            if attacking_team is self.home_team:
                return self._situation_edge["home"]
            return self._situation_edge["away"]
        except Exception:
            return 1.0

    def _fight_weight_mult(self):
        """Scale the Fighting draw weight so the sim's fight rate tracks the
        tension meter. Base sim: ~0.062 fights/game (measured); target from the
        NHL-grounded fight_probability()."""
        try:
            from reputation_system import fight_probability
            ordered = any(o.get("ordered") for o in
                          getattr(self, "_punishment_orders", {}).values())
            target = fight_probability(self._live_tension(),
                                       is_playoff=self.is_playoff,
                                       ordered=ordered,
                                       retaliation_mod=getattr(self, "_retaliation_mod", 1.0),
                                       personnel_mult=_physicality.personnel_fight_mult(
                                           getattr(self.home_team, "roster", ()),
                                           getattr(self.away_team, "roster", ())))
            target *= _physicality.stevens_fight_mult(self)
            # Denominator is the MEASURED unscaled base (SIM TRUTH lane:
            # 0.062 fights/game over 64 watched games), not the assumed
            # 0.175 -- with 0.175 the tension target could never be hit.
            return max(0.25, min(6.0, target / 0.062))
        except Exception:
            return 1.0

    def _scrum_weight_mult(self):
        """Post-whistle minors (roughing, unsportsmanlike): the playoffs
        swallow the whistle on retaliation, more so late in a series.
        Overtime officials are cautious too -- scrums in OT (period 4+) get
        the same let-them-play treatment, while fights and majors are still
        called."""
        try:
            from reputation_system import after_whistle_penalty_mult
            m = after_whistle_penalty_mult(self.is_playoff,
                                           getattr(self, "series_game", 1))
            if getattr(self, "period", 1) >= 4:
                m *= 0.6
            return m
        except Exception:
            return 1.0

    def _play_weight_mult(self):
        """Ordinary infractions in the playoffs: a touch of early-series
        desperation (more hooking/holding/tripping in Games 1-2), easing off
        by Game 7. Regular season: 1.0."""
        try:
            from reputation_system import playoff_penalty_mult
            return playoff_penalty_mult(self.is_playoff,
                                        getattr(self, "series_game", 1))
        except Exception:
            return 1.0

    def _maybe_brawl(self, trigger):
        """A flashpoint (fight, major) in a heated game can erupt into a line
        brawl: 3+ combatants at once. Grounded at ~1.2 per NHL season (6 in
        5 seasons, 2021-22..2025-26) -- rare."""
        if self._brawl_happened or self._in_brawl:
            return
        try:
            from reputation_system import brawl_probability
        except Exception:
            return
        sd = abs(self.home_score - self.away_score)
        ordered = any(o.get("ordered") for o in self._punishment_orders.values())
        p = brawl_probability(self._live_tension(), is_playoff=self.is_playoff,
                              ordered=ordered, blowout=sd >= 3,
                              period=getattr(self, "period", 1))
        if random.random() >= p:
            return
        self._run_brawl(trigger)

    def _run_brawl(self, trigger):
        """The full script: 2-4 pairs drop the gloves, every skater on the
        ice gets a 10-minute misconduct -- the NHL's actual answer to a line
        brawl (Nov 27 '23: all 10 skaters). Misconducts, not suspensions: no
        bloodbath, the game goes on. Logged as an incident so the next
        meeting's meter remembers."""
        self._brawl_happened = True
        self._in_brawl = True
        try:
            home_skaters = [p for p in self._get_on_ice(self.home_team)
                            if p.primary_position != PlayerPosition.GOALIE]
            away_skaters = [p for p in self._get_on_ice(self.away_team)
                            if p.primary_position != PlayerPosition.GOALIE]
            import line_brawl
            _wanted = line_brawl.pair_up(self, home_skaters, away_skaters)
            n_pairs = len(_wanted)
            if n_pairs < 2:
                self._brawl_happened = False  # not enough skaters; may try again later
                return
            pairs = []
            for i in range(n_pairs):
                hp, ap = _wanted[i]
                pairs.append((hp, ap))
                self._book_fight_pair(hp, self.home_team, ap, self.away_team)
                self.penalties_called += 2  # second half of each coincidental pair
            for p in home_skaters:
                self._book_misconduct(p, self.home_team)
            for p in away_skaters:
                self._book_misconduct(p, self.away_team)
            names = ", ".join(f"{h.full_name.split()[-1]} vs {a.full_name.split()[-1]}"
                              for h, a in pairs)
            self._log_event(
                f"LINE BRAWL! It started with {trigger} and now {names} -- "
                f"every skater on the ice gets a 10-minute misconduct.", "BRAWL")
            self._emit_pbp("brawl", pairs=[(h.full_name, a.full_name) for h, a in pairs],
                           home_team=self.home_team.team_name,
                           away_team=self.away_team.team_name)
            self._live_heat = min(40.0, self._live_heat + 10.0)
            # Lore: a line brawl is headline news everywhere it happens.
            # Spec only -- the caller builds/delivers via headlines.py.
            try:
                self.pending_headlines.append({
                    "kind": "line_brawl",
                    "home": getattr(self.home_team, "team_name", "Home"),
                    "away": getattr(self.away_team, "team_name", "Away"),
                    "pairs": [(h.full_name, a.full_name) for h, a in pairs],
                    "home_score": getattr(self, "home_score", 0),
                    "away_score": getattr(self, "away_score", 0),
                    "period": getattr(self, "period", 3),
                    "involved": (
                        getattr(self.home_team, "team_name", ""),
                        getattr(self.away_team, "team_name", ""),
                    ),
                })
            except Exception:
                pass
            # Once in a very long while, the goalies.
            _nets = [next((p for p in self._get_on_ice(t)
                           if p.primary_position == PlayerPosition.GOALIE),
                          None) for t in (self.home_team, self.away_team)]
            _goalies = None
            if line_brawl.goalies_go(self, *_nets):
                _goalies = tuple(_nets)
                for _g in _nets:
                    line_brawl.book(_g, 5, fight=True)
                self._log_event(
                    f"THE GOALIES ARE GOING! {_nets[0].full_name} and "
                    f"{_nets[1].full_name} meet at centre ice!", "BRAWL")
            self.brawl = {"pairs": pairs, "goalies": _goalies}
            line_brawl.remember(self, pairs, _goalies)
        finally:
            self._in_brawl = False

    def _book_fight_pair(self, player, team, opponent=None, opposing_team=None):
        """Book one coincidental fighting-major pair (5 each, teams stay 5v5).
        Shared by the normal fight path and brawls."""
        if opposing_team is None:
            opposing_team = self.away_team if team is self.home_team else self.home_team
        team_penalties = self.home_penalties if team is self.home_team else self.away_penalties
        opp_penalties = self.away_penalties if team is self.home_team else self.home_penalties
        player.stats.penalties_in_minutes += 5
        player.stats.penalties = int(
            getattr(player.stats, 'penalties', 0) or 0) + 1
        # Fight counter (Chris 2026-10-04): make fights visible in stats.
        # The 10-season playthrough recorded 0 fights because no counter existed.
        try:
            player.stats.fights = int(getattr(player.stats, "fights", 0) or 0) + 1
        except Exception:
            pass
        team_penalties.append({'player': player, 'time': 5 * 60, 'minutes': 5,
                               'infraction': "Fighting", 'manpower_loss': False,
                               'terminates_on_goal': False})
        if opponent is None:
            opp_skaters = [p for p in self._get_on_ice(opposing_team)
                           if p.primary_position != PlayerPosition.GOALIE]
            opponent = random.choice(opp_skaters) if opp_skaters else None
        if opponent is not None:
            opponent.stats.penalties_in_minutes += 5
            opponent.stats.penalties = int(
                getattr(opponent.stats, 'penalties', 0) or 0) + 1
            try:
                opponent.stats.fights = int(getattr(opponent.stats, "fights", 0) or 0) + 1
            except Exception:
                pass
            opp_penalties.append({'player': opponent, 'time': 5 * 60, 'minutes': 5,
                                  'infraction': "Fighting", 'manpower_loss': False,
                                  'terminates_on_goal': False})
            self._log_event(
                f"{player.full_name} ({team.team_name}) and "
                f"{opponent.full_name} ({opposing_team.team_name}) drop the gloves! "
                f"Coincidental 5-minute fighting majors -- teams stay at full strength.",
                "FIGHT")
        else:
            self._log_event(f"{player.full_name} drops the gloves!", "FIGHT")
        winner, _loser, method = self._settle_fight(
            player, team, opponent, opposing_team)
        winner_team = opposing_team if winner is opponent else team
        self._emit_pbp("fight", player=player, team=team.team_name,
                       opponent=getattr(opponent, "full_name", None),
                       winner=getattr(winner, "full_name", None),
                       method=method,
                       winner_team=(winner_team.team_name if winner
                                    else None))
        try:
            from momentum import observe as _mom_observe4
            _mom_observe4(self, "fight", winner_team)
        except Exception:
            pass
        self.fights_called += 1
        if team is self.home_team:
            self.home_penalties_called += 1
            self.home_pim_called += 5
            self.away_penalties_called += 1
            self.away_pim_called += 5
        else:
            self.away_penalties_called += 1
            self.away_pim_called += 5
            self.home_penalties_called += 1
            self.home_pim_called += 5
        if not self._in_brawl:
            self._live_heat = min(40.0, self._live_heat + (
                8.0 if self._is_heated() else 6.0))
            self._maybe_brawl("fight")

    def _is_heated(self):
        return (self._live_tension() >= 65.0
                or _physicality.rivalry_heat_between(
                    self.rivalries, self.home_team, self.away_team) >= 40.0)

    def _settle_fight(self, player, team, opponent, opposing_team):
        """Who won, what it does for his bench, what the clubs remember and
        what it costs. Returns (winner, loser, method)."""
        if opponent is None:
            return player, None, "decision"
        winner, loser, method = _physicality.fight_outcome(
            player, opponent, self, team, opposing_team)
        winner_team = opposing_team if winner is opponent else team
        if winner is not None:
            _physicality.apply_fight_spark(self, winner_team,
                                           heated=self._is_heated())
        _physicality.store_fight(self, player, team, opponent, opposing_team,
                                 winner, method)
        if not self._in_brawl:
            self._log_event(
                "Nobody wins that one: a draw." if winner is None else
                f"{winner.full_name} takes the fight ({method}) -- the "
                f"{winner_team.team_name} bench is buzzing.", "FIGHT")
            # A line brawl has its own answer: misconducts for everybody.
            _physicality.apply_fight_consequences(
                self, player, team, opponent, opposing_team, winner, loser,
                method, instigator=player)
        return winner, loser, method

    def _book_misconduct(self, player, team):
        """10-minute misconduct: the player sits, no manpower change."""
        player.stats.penalties_in_minutes += 10
        player.stats.penalties = int(
            getattr(player.stats, 'penalties', 0) or 0) + 1
        team_penalties = self.home_penalties if team is self.home_team else self.away_penalties
        team_penalties.append({'player': player, 'time': 10 * 60, 'minutes': 10,
                               'infraction': "Misconduct", 'manpower_loss': False,
                               'terminates_on_goal': False})
        self.misconducts_called += 1
        if team is self.home_team:
            self.home_pim_called += 10
        else:
            self.away_pim_called += 10

    def _book_penalty(self, player, team, name, penalty_length, detail,
                      opponent=None):
        """Record a penalty (box time, PIM, PP/PK bookkeeping, PBP) without
        stopping play. The whistle/faceoff is the caller's job."""
        opposing_team = self.away_team if team is self.home_team else self.home_team
        team_penalties = self.home_penalties if team is self.home_team else self.away_penalties
        opp_penalties = self.away_penalties if team is self.home_team else self.home_penalties

        # Penalty semantics by type:
        # - minor (2): reduces manpower, ends on PP goal
        # - double minor (4): reduces manpower; a PP goal wipes only the first 2 min
        # - major (5): reduces manpower, does NOT end on PP goal
        # - fighting (5): coincidental -- both players sit, no manpower change
        # - misconduct (10): player sits, no manpower change
        manpower_loss = True
        terminates_on_goal = penalty_length == 2 or penalty_length == 4

        if name == "Fighting":
            # Coincidental fighting majors: both combatants get 5, teams stay 5v5.
            self._book_fight_pair(player, team, opponent)
            self.penalties_called += 1  # second penalty of the pair
        else:
            player.stats.penalties_in_minutes += penalty_length
            player.stats.penalties = int(
                getattr(player.stats, 'penalties', 0) or 0) + 1
            team_penalties.append({'player': player, 'time': penalty_length * 60,
                                   'minutes': penalty_length, 'infraction': name,
                                   'manpower_loss': manpower_loss,
                                   'terminates_on_goal': terminates_on_goal})

            # Raw per-penalty audit count.  Canonical opportunities
            # are advantage sequences, synced by
            # _observe_pp_sequences() below (ledger v2): a second
            # overlapping penalty (5v3) does not recount.
            opposing_team_name = opposing_team.team_name
            self.team_stats[opposing_team_name][
                'power_play_opportunities_per_penalty_raw'] += 1

        # A non-fighting major is a flashpoint: heat rises, and in a heated
        # game it can be the spark a line brawl needs.
        if name != "Fighting" and penalty_length == 5 and not self._in_brawl:
            self._live_heat = min(40.0, self._live_heat + 4.0)
            self._maybe_brawl("major")

        # Occasional 10-minute misconduct tacked onto a minor (no extra manpower loss)
        misconduct = ""
        if name != "Fighting" and penalty_length == 2 and random.random() < 0.04:
            player.stats.penalties_in_minutes += 10
            misconduct = " plus a 10-minute misconduct"
            # Served after the minor; the club keeps its manpower.
            self._misconduct_bench.append(
                {'player': player, 'time': (penalty_length + 10) * 60})
            self.misconducts_called += 1
            if team is self.home_team:
                self.home_pim_called += 10
            else:
                self.away_pim_called += 10
            self._log_event(f"{player.full_name} also gets a 10-minute misconduct.", "PENALTY")

        # Update current situation
        self.current_situation = self._get_current_situation()
        self._observe_pp_sequences()

        # Select formations for special teams
        if self._is_team_on_power_play(opposing_team):
            self.power_play_formation = self._select_special_teams_formation(opposing_team, self.current_situation)
        if self._is_team_on_penalty_kill(team):
            self.penalty_kill_formation = self._select_special_teams_formation(team, self.current_situation)

        self.penalties_called += 1
        if name == "Fighting":
            # Already logged/counted in the coincidental-fighting branch above.
            pass
        else:
            length_desc = f"{penalty_length}-minute {detail} " if detail else f"{penalty_length}-minute "
            self._log_event(f"{length_desc}{name}{misconduct} to {player.full_name} ({team.team_name}). "
                            f"{opposing_team.team_name} on power play.", "PENALTY")
            self._emit_pbp("penalty",
                           player=player,
                           team=team.team_name,
                           minutes=penalty_length,
                           infraction=name)
            if team is self.home_team:
                self.home_penalties_called += 1
                self.home_pim_called += penalty_length
            else:
                self.away_penalties_called += 1
                self.away_pim_called += penalty_length

    def _resolve_penalty_shot(self, shooter, attacking_team, defending_team, fouler):
        """Rare NHL event: a penalty shot for a foul on a clear breakaway."""
        self.penalty_shots_called += 1
        self._log_event(f"{fouler.full_name} hauls down {shooter.full_name} on the breakaway -- PENALTY SHOT!",
                        "PENALTY")
        self._emit_pbp("penalty_shot", player=shooter, team=attacking_team.team_name,
                       fouler=fouler)
        # The same decision as a shootout attempt.
        goalie = self._selected_goalie(defending_team)
        from player_traits import resolve_shootout_attempt
        scored = resolve_shootout_attempt(
            shooter, goalie, edge=_ce.shootout_factor(
                self, shooter, goalie, attacking_team, defending_team) - 1.0)
        score_prob = 0.33    # ~1 in 3 NHL penalty shots score
        self._update_shot_stats(shooter, attacking_team, defending_team,
                                'high', 12.0, ShotType.PENALTY_SHOT)
        if scored:
            self._log_event(f"{shooter.full_name} SCORES on the penalty shot!", "GOAL")
            if goalie is not None:
                self._record_goaltender_stats(goalie, 'goal', SaveType.DESPERATION_SAVE,
                                              score_prob, 'high')
            self._handle_goal(attacking_team, shooter, [], shot_type=ShotType.PENALTY_SHOT)
        else:
            who = goalie.full_name if goalie is not None else "the goaltender"
            if goalie is not None:
                self._record_goaltender_stats(goalie, 'save', SaveType.DESPERATION_SAVE,
                                              score_prob, 'high')
            self._log_event(f"{who} stops {shooter.full_name} on the penalty shot!", "SAVE")
        # Faceoff at center ice after the attempt
        self._forced_faceoff_team = None
        self.current_zone = Zone.NEUTRAL_ZONE
        self.possession_team = self._resolve_faceoff(reason="penalty_shot")

    def _update_penalties(self, time_elapsed):
        """
        Stage 3 Enhancement: Enhanced penalty tracking with special teams time.
        """
        # Track power play and penalty kill time
        current_situation = self._get_current_situation()
        
        if current_situation in [SpecialSituation.POWER_PLAY, SpecialSituation.SIX_ON_FIVE, SpecialSituation.FOUR_ON_THREE]:
            # Home team on power play
            for player in self._get_on_ice(self.home_team):
                if player.id in self.game_stats:
                    self.game_stats[player.id]['power_play_time'] += time_elapsed
            for player in self._get_on_ice(self.away_team):
                if player.id in self.game_stats:
                    self.game_stats[player.id]['penalty_kill_time'] += time_elapsed
                    
        elif current_situation in [SpecialSituation.PENALTY_KILL, SpecialSituation.FIVE_ON_SIX, SpecialSituation.THREE_ON_FOUR]:
            # Away team on power play
            for player in self._get_on_ice(self.away_team):
                if player.id in self.game_stats:
                    self.game_stats[player.id]['power_play_time'] += time_elapsed
            for player in self._get_on_ice(self.home_team):
                if player.id in self.game_stats:
                    self.game_stats[player.id]['penalty_kill_time'] += time_elapsed
        
        # Process penalty time
        ot_was_uneven = (self.period == 4 and not self.is_playoff and
                         any(p.get('manpower_loss', True)
                             for p in self.home_penalties + self.away_penalties))
        # Rule 19.1: a team can never dress fewer than 3 skaters, so when
        # 3+ manpower-loss penalties stack, the extras' clocks are delayed
        # (frozen) until the team is back above the floor.
        for penalty_list in [self.home_penalties, self.away_penalties]:
            mp = [p for p in penalty_list if p.get('manpower_loss', True)]
            # The box list is in the order the calls were made.
            frozen = {id(p) for p in mp[2:]}
            for penalty in penalty_list[:]:
                if id(penalty) in frozen:
                    continue
                penalty['time'] -= time_elapsed
                if penalty['time'] <= 0:
                    self._log_event(f"{penalty['player'].full_name} is out of the penalty box.", "PENALTY_END")
                    penalty_list.remove(penalty)

        # Rule 84.2: when an OT penalty expires leaving even strength, play
        # continues 4-on-4 until the next stoppage, then reverts to 3-on-3.
        if ot_was_uneven and not any(p.get('manpower_loss', True)
                                     for p in self.home_penalties + self.away_penalties):
            self._ot_4v4_until_whistle = True

        # 10-minute misconducts: the benched player sits out; the clock
        # runs and he returns when it expires.
        for entry in self._misconduct_bench[:]:
            entry['time'] -= time_elapsed
            if entry['time'] <= 0:
                self._log_event(
                    f"{entry['player'].full_name} returns from the misconduct.",
                    "PENALTY_END")
                self._misconduct_bench.remove(entry)

        # Update situation after penalty changes
        self.current_situation = self._get_current_situation()
        self._observe_pp_sequences()

    def _handle_goal(self, scoring_team, shooter, assists, shot_type=None, location=None,
                     empty_net=False):
        """
        Stage 3 Enhancement: Enhanced goal handling with special teams tracking.

        empty_net: scored into an empty net. It is not charged to the
        pulled goalie (NHL rule), and both goalies return (the trailing
        coach may re-pull after).
        """
        self._touch_clear()  # pass6: goal ends the touch chain
        # Rule 26: a goal during a delayed call washes out a minor. A double
        # minor is reduced to a single minor; majors are still fully assessed
        # (booked after the goal faceoff -- the goal is the whistle).
        dp = getattr(self, "_delayed_penalty", None)
        _deferred_after_goal = None
        if dp is not None and dp["team"] != scoring_team:
            self._delayed_penalty = None
            _dname, _dminutes, _ddetail = dp["infraction"]
            if _dminutes == 2:
                self._log_event(
                    f"{scoring_team.team_name} score during the delayed call -- "
                    f"the minor to {dp['player'].full_name} is waved off!",
                    "GOAL")
            else:
                reduced = (_dname, 2, _ddetail) if _dminutes == 4 else dp["infraction"]
                _deferred_after_goal = (dp["player"], dp["team"], reduced)
                self._log_event(
                    f"{scoring_team.team_name} score during the delayed call -- "
                    f"{_dname} to {dp['player'].full_name} is still assessed.",
                    "GOAL")
        # Any goal ends the empty-net gamble: goalies go back in.
        self._return_all_goalies()
        self._handle_goal_stat_capture(scoring_team, shooter, empty_net)
        
        # Check if it's a special teams goal
        current_situation = self._get_current_situation()
        
        if self._is_team_on_power_play(scoring_team):
            # Power play goal
            self.game_stats[shooter.id]['power_play_goals'] += 1
            self.team_stats[scoring_team.team_name]['power_play_goals'] += 1
            # Mirror: a PP goal is a PK goal against for the opponent
            # (re-soak: PPG 21,419 vs PKGA 19,905 pooled).
            _opp_pp = (self.away_team if scoring_team is self.home_team
                       else self.home_team)
            self.team_stats[_opp_pp.team_name][
                'penalty_kill_goals_against'] += 1
            
            for assist_player in assists:
                self.game_stats[assist_player.id]['power_play_assists'] += 1
                
        elif self._is_team_on_penalty_kill(scoring_team):
            # Short-handed goal
            self.game_stats[shooter.id]['short_handed_goals'] += 1
            self.team_stats[scoring_team.team_name]['short_handed_goals'] += 1
            for assist_player in assists:
                _gs_sha = self.game_stats[assist_player.id]
                _gs_sha['penalty_kill_assists'] = \
                    _gs_sha.get('penalty_kill_assists', 0) + 1
            
            # Short-handed goal: NOT a PK goal against for anyone --
            # the opponent's PP simply failed (counted in PK opps).
        
        assist_str = []
        for assist_player in assists:
            assist_player.stats.assists += 1
            self.game_stats[assist_player.id]['a'] += 1
            assist_str.append(assist_player.last_name)
        
        self.__dict__.setdefault("_goal_order", []).append(
            (scoring_team is self.home_team, shooter.id))
        if scoring_team is self.home_team:
            self.home_score += 1
        else:
            self.away_score += 1

        # Crowd: the building swings on every goal (live mood/energy feeds
        # the impact-tier ctx and the tension channel from here on).
        # The finishing mults swing with it -- same live decision as
        # quick-sim's _crowd_on_goal.
        try:
            from arena_atmosphere import live_crowd_update
            _st = {"energy": self._crowd_energy, "mood": self._crowd_mood}
            live_crowd_update(_st, scoring_team is self.home_team,
                              self.home_score, self.away_score,
                              int(getattr(self, "period", 1) or 1))
            self._crowd_energy = _st["energy"]
            self._crowd_mood = _st["mood"]
            from arena_atmosphere import (crowd_effects as _ce2,
                                          roster_avg_age as _raa2)
            _hm2, _am2 = _ce2(self._crowd_energy, self._crowd_mood,
                              away_avg_age=_raa2(self.away_team))
            self._crowd_home_mult = _hm2
            self._crowd_away_mult = _am2
        except Exception:
            pass
        # Momentum: goals are the heaviest event.
        try:
            from momentum import observe as _mom_observe
            _mom_observe(self, "goal", scoring_team)
        except Exception:
            pass
        # Every goal once, empty nets too (the event log leaves those out).
        self.__dict__.setdefault("goal_ledger", []).append({
            "type": "goal", "period": self.period,
            "timestamp": 1200.0 * self.period - float(self.clock),
            "scorer_id": shooter.id, "home_score": self.home_score,
            "away_score": self.away_score})
        _physicality.check_statement_goal(self, scoring_team, shooter)
        try:
            import bad_blood
            _opp = (self.away_team if scoring_team is self.home_team
                    else self.home_team)
            bad_blood.goal(self, shooter, scoring_team, _opp,
                           self._get_on_ice(_opp))
        except Exception:
            pass
        try:
            from matchups import record_goal as _mu_goal
            _mu_goal(self, scoring_team)
        except Exception:
            pass
            
        log_msg = f"GOAL for {scoring_team.team_name}! Scored by {shooter.full_name}"
        
        # Add special teams context
        if self._is_team_on_power_play(scoring_team):
            log_msg += " (POWER PLAY GOAL)"
        elif self._is_team_on_penalty_kill(scoring_team):
            log_msg += " (SHORT-HANDED GOAL)"
        if empty_net:
            log_msg += " (EMPTY NET)"
        
        if shot_type:
            log_msg += f" ({shot_type.value.replace('_', ' ').title()})"
        if assist_str:
            log_msg += f" (Assists: {', '.join(assist_str)})"
        log_msg += f". Score: {self.home_score}-{self.away_score}"
        self._log_event(log_msg, "GOAL")
        self._emit_pbp("goal",
                       scoring_team=scoring_team.team_name,
                       shooter=shooter,
                       assists=list(assists),
                       shot_type=shot_type.value if shot_type is not None and hasattr(shot_type, "value") else None,
                       location=location.value if location is not None and hasattr(location, "value") else None,
                       empty_net=empty_net,
                       strength=("en" if empty_net else
                                 "pp" if self._is_team_on_power_play(
                                     scoring_team) else
                                 "sh" if self._is_team_on_penalty_kill(
                                     scoring_team) else "ev"),
                       home_score=self.home_score,
                       away_score=self.away_score)
        # Broadcast milestone moments: hat-trick watch on #2, hats on #3.
        # Pure presentation signal; changes nothing about the outcome.
        try:
            ng = self.game_stats.get(getattr(shooter, "id", None), {}).get("g", 0)
            if ng == 2:
                self._emit_pbp("milestone", kind="hat_trick_watch",
                               player=shooter,
                               team=scoring_team.team_name)
            elif ng == 3:
                self._emit_pbp("milestone", kind="hat_trick", player=shooter,
                               team=scoring_team.team_name)
        except Exception:
            pass
        
        # End (or stage down) a penalty on a power play goal.
        # - minors terminate; majors do NOT (full 5 served)
        # - double minors stage down: a goal wipes the first 2 min only
        # - coincidental calls never terminate on a goal
        if self._is_team_on_power_play(scoring_team):
            opposing_team = self.away_team if scoring_team is self.home_team else self.home_team
            opposing_penalties = self.away_penalties if scoring_team is self.home_team else self.home_penalties

            terminating = [p for p in opposing_penalties
                           if p.get('manpower_loss', True) and p.get('terminates_on_goal', True)]
            if terminating:
                victim = terminating[0]  # oldest qualifying penalty
                if victim.get('minutes') == 4 and victim.get('time', 0) > 120:
                    victim['time'] = 120  # first minor wiped, second minor remains
                    self._log_event(
                        f"Power play goal -- {victim['player'].full_name}'s double minor "
                        f"stages down to 2 minutes.", "PENALTY_END")
                else:
                    opposing_penalties.remove(victim)
                    self._log_event(
                        f"Power play ends - {victim['player'].full_name} released "
                        f"from penalty box.", "PENALTY_END")
        
        self._observe_pp_sequences()
        self._select_starting_lines()
        self._resolve_faceoff(reason="goal")
        # Rule 26: a major (or reduced double minor) from a delayed call that
        # produced a goal is assessed now that the goal faceoff is done.
        if _deferred_after_goal is not None:
            _dp, _dt, _di = _deferred_after_goal
            self._book_penalty(_dp, _dt, *_di)
            self.current_situation = self._get_current_situation()

    def _handle_goal_stat_capture(self, scoring_team, shooter, empty_net):
        # R21: verbatim extraction from _handle_goal (audit capture,
        # plus/minus, goalie-personality charge). No RNG, no returns.
        # Audit capture (#7): goals by period + strength, per team.
        try:
            _ts = self.team_stats[scoring_team.team_name]
            # GF/GA were dead fields (initialized, never incremented).
            _ts['goals_for'] = _ts.get('goals_for', 0) + 1
            _opp_ts = self.team_stats[
                (self.away_team if scoring_team is self.home_team
                 else self.home_team).team_name]
            _opp_ts['goals_against'] = \
                _opp_ts.get('goals_against', 0) + 1
            _bp = _ts.setdefault('goals_by_period', {})
            _pk = str(int(getattr(self, 'period', 1) or 1))
            _bp[_pk] = _bp.get(_pk, 0) + 1
            _bs = _ts.setdefault('goals_by_strength',
                                 {'pp': 0, 'pk': 0, 'ev': 0, 'en': 0})
            if empty_net:
                _bs['en'] += 1
            elif self._is_team_on_power_play(scoring_team):
                _bs['pp'] += 1
            elif self._is_team_on_penalty_kill(scoring_team):
                _bs['pk'] += 1
            else:
                _bs['ev'] += 1
        except Exception:
            pass
        shooter.stats.goals += 1
        self.game_stats[shooter.id]['g'] += 1
        try:
            import engine_contract as _ec_goal
            _ec_goal.record_goal(
                self, 'home' if scoring_team is self.home_team else 'away',
                shooter.id)
        except Exception:
            pass
        # Plus/minus: even-strength goals only, on-ice skaters (not goalies)
        try:
            is_pp = self._is_team_on_power_play(scoring_team)
            # NHL rule: SH goals DO count for plus/minus; PP goals don't.
            if not is_pp:
                opp = self.away_team if scoring_team == self.home_team else self.home_team
                for p in self._get_on_ice(scoring_team):
                    if p.primary_position != PlayerPosition.GOALIE and p.id in self.game_stats:
                        self.game_stats[p.id]['plus_minus'] = \
                            self.game_stats[p.id].get('plus_minus', 0) + 1
                for p in self._get_on_ice(opp):
                    if p.primary_position != PlayerPosition.GOALIE and p.id in self.game_stats:
                        self.game_stats[p.id]['plus_minus'] = \
                            self.game_stats[p.id].get('plus_minus', 0) - 1
        except Exception:
            pass
        if empty_net:
            self.game_stats[shooter.id]['empty_net_goals'] = \
                self.game_stats[shooter.id].get('empty_net_goals', 0) + 1

        # Goalie personality: charge the goal to the beaten goalie --
        # bounce-back clock starts, tilt check for shelled battlers.
        try:
            import goalie_personality as _gp2
            _defending = (self.away_team if scoring_team is self.home_team
                          else self.home_team)
            _beaten = self._selected_goalie(_defending)
            if _beaten is not None and not empty_net:
                _st2 = self.goalie_personality_state.get(_beaten.id)
                if _st2 is None:
                    _st2 = _gp2.new_game_state()
                    self.goalie_personality_state[_beaten.id] = _st2
                if _st2.get("period") != getattr(self, "period", 1):
                    _st2["period"] = getattr(self, "period", 1)
                    _st2["goals_this_period"] = 0
                _gp2.record_goal_allowed(_st2)
                _gp2.check_tilt(_beaten, _st2)
        except Exception:
            pass

    def _update_shot_stats(self, shooter, attacking_team, defending_team, quality, distance, shot_type):
        """
        Stage 3 Enhancement: Enhanced shot stats with special teams tracking.
        """
        # Basic shot stats (Stage 1)
        self.game_stats[shooter.id]['shots_on_goal'] += 1
        self.game_stats[shooter.id]['shot_attempts'] += 1
        self.game_stats[shooter.id]['shot_distance_total'] += distance
        
        # Quality tracking (Stage 1)
        quality_key = f"{quality}_danger_shots"
        self.game_stats[shooter.id][quality_key] += 1
        
        # Special teams shot tracking (Stage 3)
        if self._is_team_on_power_play(attacking_team):
            self.game_stats[shooter.id]['power_play_shots'] += 1
            self.team_stats[attacking_team.team_name]['power_play_shots'] += 1
            
            # Track shots against for penalty kill
            defending_team_name = defending_team.team_name
            self.team_stats[defending_team_name]['penalty_kill_shots_against'] += 1
        
        # Team stats (Stage 1)
        att_team_name = attacking_team.team_name
        def_team_name = defending_team.team_name
        
        self.team_stats[att_team_name]['shots_on_goal'] += 1
        self.team_stats[att_team_name]['shot_attempts'] += 1
        
        if quality == "high":
            self.team_stats[att_team_name]['high_danger_chances'] += 1
        try:
            from momentum import observe as _mom_observe2
            if quality == "high":
                _mom_observe2(self, "high_danger", attacking_team)
            elif quality == "medium":
                _mom_observe2(self, "medium_danger", attacking_team)
        except Exception:
            pass
        try:
            from matchups import record_chance as _mu_chance
            _mu_chance(self, attacking_team, quality)
        except Exception:
            pass
        
        # Corsi tracking (Stage 1)
        self.game_stats[shooter.id]['corsi_for'] += 1
        for player in self._get_on_ice(defending_team):
            if player.id in self.game_stats:
                self.game_stats[player.id]['corsi_against'] += 1
        
        self.team_stats[att_team_name]['corsi_for'] += 1
        self.team_stats[def_team_name]['corsi_against'] += 1

    # -- Module 04: analytics recording (additive; never affects sim) ----
    def _analytics_logs(self):
        if not hasattr(self, "shot_log") or self.shot_log is None:
            self.shot_log = []
        if not hasattr(self, "zone_entry_log") or self.zone_entry_log is None:
            self.zone_entry_log = []
        return self.shot_log, self.zone_entry_log

    def _analytics_line_of(self, player, team):
        """Forward line the player dresses on (L1..L4), '-' if none.

        Reads the lineup. Counting down the roster list named the
        wrong line for about half of all forwards."""
        from deployment_policy import _game_lineup_for, _unit_players
        lineup = _game_lineup_for(self, team)
        for idx in range(1, 5):
            if any(p is player for p in _unit_players(lineup, "F", idx)):
                return f"L{idx}"
        return "-"

    def _analytics_record_shot(self, shooter, attacking_team, defending_team,
                               location, distance, shot_type, xg, grade=None):
        """Log one shot attempt for the Analytics Hub (module 04)."""
        try:
            shots, _ = self._analytics_logs()
            try:
                sx, sy = self._shot_spot_coords(location, attacking_team)
            except Exception:
                sx, sy = 0.0, 0.0
            try:
                _gr = str(grade or "").upper()
                if _gr not in ("A", "B", "C"):
                    _gr = None
            except Exception:
                _gr = None
            shots.append({
                "shooter_id": getattr(shooter, "id", None),
                "shooter": getattr(shooter, "full_name",
                                   getattr(shooter, "name", "?")),
                "team": getattr(attacking_team, "team_name", ""),
                "opp": getattr(defending_team, "team_name", ""),
                "period": int(getattr(self, "period", 1) or 1),
                "clock": round(float(getattr(self, "clock", 0) or 0), 1),
                "location": getattr(location, "name", str(location)),
                "x": round(float(sx), 1), "y": round(float(sy), 1),
                "distance": round(float(distance or 0), 1),
                "shot_type": getattr(shot_type, "name", str(shot_type)),
                "xg": round(float(xg or 0), 3),
                "grade": _gr,
                "outcome": "pending",
                "line": self._analytics_line_of(shooter, attacking_team),
            })
        except Exception:
            pass

    def _analytics_tag_shot(self, outcome):
        """Stamp the outcome on the most recent logged shot."""
        try:
            shots, _ = self._analytics_logs()
            if shots:
                shots[-1]["outcome"] = outcome
        except Exception:
            pass

    def _analytics_record_entry(self, player, team, entry_type):
        """Log one successful zone entry for the Analytics Hub."""
        try:
            _, entries = self._analytics_logs()
            try:
                px, py = self._ppos_get(player)
            except Exception:
                try:
                    px, py = self.puck_pos
                except Exception:
                    px, py = 0.0, 0.0
            entries.append({
                "carrier_id": getattr(player, "id", None),
                "carrier": getattr(player, "full_name",
                                   getattr(player, "name", "?")),
                "team": getattr(team, "team_name", ""),
                "period": int(getattr(self, "period", 1) or 1),
                "clock": round(float(getattr(self, "clock", 0) or 0), 1),
                "type": getattr(entry_type, "name", str(entry_type)),
                "x": round(float(px), 1), "y": round(float(py), 1),
                "line": self._analytics_line_of(player, team),
            })
        except Exception:
            pass

    def _persist_analytics(self):
        """Module 04: keep the last 10 games of analytics per team.

        Called once per game from _emit_telemetry. Old-save safe: the
        hub reads via getattr.
        """
        try:
            home = getattr(self, "home_team", None)
            away = getattr(self, "away_team", None)
            if home is None or away is None:
                return
            shots, entries = self._analytics_logs()
            try:
                momentum = []
                for _m in getattr(self, "momentum_history", []):
                    if isinstance(_m, dict):
                        _d = dict(_m)
                    else:
                        # Tuple form (period, momentum) from nudge_momentum.
                        try:
                            _p, _mo = _m
                        except Exception:
                            continue
                        _d = {"period": _p, "time": 0,
                              "trigger": "team talk",
                              "momentum": _mo}
                    _mo = _d.get("momentum")
                    _d["momentum"] = getattr(_mo, "value", str(_mo))
                    momentum.append(_d)
            except Exception:
                momentum = []
            try:
                lines = {str(k): {"chemistry": round(float(v), 1)}
                         for k, v in
                         getattr(self, "line_chemistry", {}).items()}
            except Exception:
                lines = {}
            rec = {
                "date": str(getattr(self, "game_date", "") or ""),
                "home": getattr(home, "team_name", ""),
                "away": getattr(away, "team_name", ""),
                "score": (int(getattr(self, "home_score", 0) or 0),
                          int(getattr(self, "away_score", 0) or 0)),
                "shots": [dict(s) for s in shots],
                "momentum": momentum,
                "entries": [dict(e) for e in entries],
                "lines": lines,
                # Part B: bounded assist-pairs ledger for line-combination
                # effectiveness views (analytics_hub / advanced_stats).
                "assist_pairs": [list(t) for t in
                                 getattr(self, "assist_pairs", [])],
            }
            for team in (home, away):
                try:
                    lst = list(getattr(team, "analytics_games", None) or [])
                    lst.append(rec)
                    del lst[:-10]
                    team.analytics_games = lst
                except Exception:
                    pass
        except Exception:
            pass

    def _attempt_keep_in(self, attacking_team, defending_team):
        """The point man tries to hold the blue line as the puck drifts out.

        Returns True when the puck is kept in (play continues in the OZ
        with the puck at the point); False when the exit stands. Driven
        by the pinching defenseman's awareness/hands against the pressure
        on him -- good puck-moving D hold it ~2 in 3, pylons ~1 in 3.
        A nearby forechecker can still blow it up (rare).
        """
        import random as _r
        dmen = [p for p in self._get_on_ice(attacking_team)
                if p.primary_position in DEFENSEMEN_POSITIONS]
        if not dmen:
            # Fallback: anyone on the roster who plays the point.
            try:
                dmen = [p for p in attacking_team.roster
                        if getattr(p, "primary_position", None)
                        in DEFENSEMEN_POSITIONS][:2]
            except Exception:
                dmen = []
        if not dmen:
            return False
        # The point man nearest the puck does the keeping.
        try:
            px, py = self._ppos_get(self.possession_player)
            # The activating D pinches; the stay-at-home D backs off.
            pincher = min(dmen,
                          key=lambda d: abs(self._ppos_get(d)[0] - px)
                          + abs(self._ppos_get(d)[1] - py)
                          - (self._tendency(d, "pinch") - 1.0) * 16.0)
        except Exception:
            px = self.puck_pos[0]
            pincher = _r.choice(dmen)
        skill = (pincher.defensive_awareness + pincher.puck_handling
                 + pincher.composure) / 3.0
        # Scoring retune 2026-12-23: 0.60 -> 0.68 base. Zone exits were
        # killing ~10 OZ ticks/team/game; an NHL point man holds a
        # drifting puck in most of the time (the forechecker blow-up
        # roll below is the separate honest failure mode).
        keep_prob = max(0.48, min(0.86, 0.68 + (skill - 68.0) * 0.007
                                  + (self._tendency(pincher, "pinch") - 1.0)
                                  * 0.07))
        # PP keep-in (retune 2026-12-23): the extra man means a second
        # point option and a passive kill -- PP units hold the line
        # and re-set instead of chasing clears. PP volume lever.
        try:
            if self._is_team_on_power_play(attacking_team):
                # Slice C: +0.08 -> +0.18 (cap 0.96). PP SOG/opp
                # was 1.25 vs NHL ~1.8; sustained OZ time is the
                # volume half of PP% within the envelope.
                keep_prob = min(0.96, keep_prob + 0.18)
        except Exception:
            pass
        # A forechecker bearing down contests the keep -- if he wins the
        # battle he takes the puck (turnover), not just the zone exit.
        try:
            _fcheckers = [p for p in self._get_on_ice(defending_team)
                          if p.primary_position != PlayerPosition.GOALIE]
            _fc = min(_fcheckers,
                      key=lambda f: abs(self._ppos_get(f)[0] - px)
                      + abs(self._ppos_get(f)[1] - py)) if _fcheckers else None
            if _fc is not None:
                _fskill = (_fc.forechecking + _fc.checking
                           + _fc.anticipation) / 3.0
                # Forechecker wins outright ~1 in 4 contested keeps.
                if _r.random() < max(0.10, min(0.40,
                                               0.25 + (_fskill - 68.0) * 0.006)):
                    self._log_event(
                        f"{_fc.full_name} blows up the keep-in, takes the puck.",
                        "TURNOVER")
                    self._turnover_possession(defending_team)
                    return False
        except Exception:
            pass
        # Heavy forecheck pressure makes the keep harder.
        try:
            import tactics as _txk
            keep_prob *= max(0.85, min(1.0,
                                       2.0 - self._tactics(
                                           defending_team).get("pressure", 1.0)))
        except Exception:
            pass
        if _r.random() < keep_prob:
            self._log_event(f"{pincher.full_name} holds the line, keeps it in.",
                            "KEEP_IN")
            # Puck stays at the point in the OZ; the pincher has it.
            self._ppos_ensure()
            nx = 128.0 if attacking_team is self.home_team else 72.0
            try:
                self.puck_pos = self._clamp_boards(
                    nx, self._ppos_get(pincher)[1])
            except Exception:
                pass
            self.possession_player = pincher
            return True
        return False

    def _resolve_offensive_zone_play(self, attacking_team, defending_team):
        """
        Stage 3 Enhancement: Enhanced offensive zone play with special situations.
        """
        attacking_skaters = [p for p in self._get_on_ice(attacking_team) if p.primary_position != PlayerPosition.GOALIE]
        defending_skaters = [p for p in self._get_on_ice(defending_team) if p.primary_position != PlayerPosition.GOALIE]
        
        if not attacking_skaters:
            return self._zone_clear(defending_team)

        # Shorthanded teams don't set up offense: they kill time along the
        # boards and fire it down the ice.
        if self._is_team_on_penalty_kill(attacking_team):
            if random.random() < 0.65:
                return self._zone_clear(attacking_team)

        # Update zone time stats (Stage 2)
        self._update_zone_time_stats(attacking_team, defending_team)
        
        # Get current special situation and formation (Stage 3)
        current_situation = self._get_current_situation()
        # _get_current_situation is home-centric (POWER_PLAY = home has the
        # manpower). Flip it when the AWAY team is attacking so modifiers and
        # formations reflect the attacking team's actual situation.
        if attacking_team is not self.home_team:
            current_situation = {
                SpecialSituation.POWER_PLAY: SpecialSituation.PENALTY_KILL,
                SpecialSituation.PENALTY_KILL: SpecialSituation.POWER_PLAY,
                SpecialSituation.SIX_ON_FIVE: SpecialSituation.FIVE_ON_SIX,
                SpecialSituation.FIVE_ON_SIX: SpecialSituation.SIX_ON_FIVE,
                SpecialSituation.FOUR_ON_THREE: SpecialSituation.THREE_ON_FOUR,
                SpecialSituation.THREE_ON_FOUR: SpecialSituation.FOUR_ON_THREE,
            }.get(current_situation, current_situation)
        formation = self._select_formation(attacking_team, current_situation)
        
        # Base event probabilities (shot_chance tuned so team SOG lands
        # near NHL ~30/game with the flattened shooter distribution;
        # nudged up 2026-09-26 to offset the honest scoring loss from
        # goalie freezes breaking up sustained pressure; raised again for
        # the possession-sequence rework so the extra setup passes don't
        # starve the shot count; raised again after the zone-state honesty
        # fix (turnovers now recompute the zone) removed phantom
        # defensive-zone "shots" that had been inflating scoring.
        # Tuned for the hockey-IQ update: the playmaking (draw-and-dish,
        # seam passes) creates better chances, so we need fewer of them
        # to hit the scoring target.
        # Base OZ event mix. The league-wide volume knob is
        # tactics.SHOT_LIFT (recalibrated for the honest possession model);
        # the base stays moderate so the 0.85 clamp below preserves the
        # turnover/cycle texture and team-to-team shot_vol spread.
        # Re-anchored 0.54 -> 0.66 (beta-blocker fix, 2026-12-23):
        # with the personal grade envelope now binding in GameSim,
        # conversion alone cannot honestly reach the 2.58 GPG target --
        # SOG was 23.5/team vs the NHL ~29.5 this gate claims to target.
        # Volume (an S3_REANCHOR available lever) carries the level;
        # the protected grade clamps stay untouched.
        # Retune 2026-12-23 (volume follow-up): 0.66 x SHOT_LIFT 1.38
        # = 0.91 sat ABOVE the 0.85 clamp, so the gate was clamp-bound
        # for EV and PP alike -- the PP 2.0x situation modifier and
        # team shot_vol spread were both erased by the clamp, and
        # raising the base did nothing. The real volume leak was
        # upstream (out-of-zone shooter draw, setup attrition, zone
        # exits; fixed in _resolve_scoring_chance / setup / keep-in).
        # With those fixed the base comes back down so the clamp only
        # binds on the PP / high-volume teams, restoring the PP>EV
        # volume differential honestly.
        # Fatigue-unification trim (2026-12-23): bench recovery +
        # shared curve + D11 fate + consistency lifted GameSim to
        # 2.758 GPG (256g same-seed) from the 2.645 pooled default;
        # the xG base is clamp-absorbed, so the level is restored on
        # this volume gate (0.565 -> 0.545), envelope untouched.
        shot_chance = _GAMESIM_OZ_SHOT_GATE
        turnover_chance = 0.2
        cycle_chance = 0.2
        maintain_chance = 0.3

        # Installed systems: the defending side's forecheck pressure
        # forces turnovers (swarm teams strip pucks, passive teams
        # contain). The attacking side's rush identity tilts the mix
        # from cycle to shots off the rush.
        try:
            import tactics as _txo
            _dtx = self._tactics(defending_team)
            _atx = self._tactics(attacking_team)
            turnover_chance = max(0.05, min(0.5,
                turnover_chance * _dtx.get("pressure", 1.0)))
            _rush = _atx.get("rush", 1.0)
            if _rush != 1.0:
                _shift = cycle_chance * (1.0 - 1.0 / _rush)
                _shift = max(-shot_chance * 0.5,
                             min(cycle_chance * 0.5, _shift))
                cycle_chance -= _shift
                shot_chance += _shift
        except Exception:
            pass
        
        # Apply special situation modifiers (Stage 3)
        shot_chance = self._apply_situation_modifiers(shot_chance, current_situation, formation, attacking_team, defending_team)

        # Score-state volume (Slice C, shared decision): leading
        # teams shell, trailing teams push, tied-late teams protect
        # the point. Volume channel -- the old tie-late xG factor
        # was clamp-absorbed (see scoring_balance). Compresses
        # margins toward NHL OT rates; mean-preserving-ish.
        try:
            import scoring_balance as _sbal_ss
            _ss_diff = ((self.home_score - self.away_score)
                        if attacking_team is self.home_team
                        else (self.away_score - self.home_score))
            shot_chance *= _sbal_ss.score_state_volume_mult(
                getattr(self, 'period', 1), getattr(self, 'clock', 1200),
                _ss_diff) ** GAMESIM_SS_EXP
        except Exception:
            pass

        # Installed NHL systems (tactics.py): pace + PK suppression.
        # Pace is the geometric mean of both teams' tempo -- a trap team
        # drags even a rush team into a slower game, and vice versa.
        try:
            import tactics as _tx
            _att = self._tactics(attacking_team)
            _dfn = self._tactics(defending_team)
            shot_chance *= (_att["pace"] * _dfn["pace"]) ** 0.5
            # Zone modules drive shot volume team-by-team: swarm/rush/
            # net-front teams shoot more, trap teams shoot less. SHOT_LIFT
            # raises the league to real NHL volume (~29.5 SOG/team/game).
            shot_chance *= _att.get("shot_vol", 1.0) * _tx.SHOT_LIFT
            if (current_situation == SpecialSituation.POWER_PLAY
                    and self._is_team_on_power_play(attacking_team)):
                # A good kill smothers PP shot volume, not just finishing.
                shot_chance *= (2.0 - _dfn["pk"])
        except Exception:
            pass

        # -- Perfect mesh (additive): aligned units generate more -- the extra
        # look, the extra pass. Half the conversion effect; the playmaker's
        # night counts as much as the sniper's.
        try:
            from mesh_system import mesh_chance_factor as _mesh_chance
            _ref = (self.possession_player
                    if self.possession_player in attacking_skaters
                    else attacking_skaters[0])
            _mm = [pl for pl in attacking_skaters if pl is not _ref]
            _cf = _mesh_chance(_ref, _mm, attacking_team,
                               is_playoff=bool(getattr(self, "is_playoff", False)))
            if _cf != 1.0:
                shot_chance *= _cf
        except Exception:
            pass

        # -- Shift fatigue (EHM lesson, additive): a unit kept out past ~40s
        # degrades -- tired legs lose the battles that make shots. Small,
        # capped, and on its own channel; conversion untouched elsewhere.
        try:
            from shift_engine import shift_fatigue_mult as _sfm
            _sf = _sfm(self, attacking_team)
            if _sf != 1.0:
                shot_chance *= _sf
        except Exception:
            pass

        # Playmaking creates the look; late, the push meets the shell.
        shot_chance *= _ce.volume_factor(
            self, attacking_skaters, defending_skaters, attacking_team,
            defending_team, strength=self._composite_strength(
                attacking_team, defending_team))

        # Track formation usage
        if formation:
            if not hasattr(self, 'formation_usage'):
                self.formation_usage = {'power_play': {}, 'penalty_kill': {}}
            
            if current_situation == SpecialSituation.POWER_PLAY:
                self.formation_usage['power_play'][formation] = self.formation_usage['power_play'].get(formation, 0) + 1
            elif current_situation == SpecialSituation.PENALTY_KILL:
                self.formation_usage['penalty_kill'][formation] = self.formation_usage['penalty_kill'].get(formation, 0) + 1
        
        # A real offensive-zone shift is a possession sequence, not one die
        # roll: the puck moves (1-3 setup passes working it around, each of
        # which a defender can read and break up), bodies bump on every
        # touch, and only then does the chance come -- shot, clear, or the
        # cycle grinding on. Per-tick shot rate is unchanged on purpose so
        # scoring calibration holds; the connective tissue is what's new.
        carrier = getattr(self, "possession_player", None)
        if carrier not in attacking_skaters:
            carrier = (random.choice(attacking_skaters)
                       if attacking_skaters else None)
        if carrier is not None:
            # Coaching style drives OZ tempo: cycle teams grind (3-5
            # passes), rush teams strike quick (1-2), balanced in between.
            # The tactic comes from the team's coach, not a hardcoded number.
            if current_situation == SpecialSituation.POWER_PLAY:
                # PP puck movement is quick: 1-3 touches to the shot look.
                # The old 2-5 setup gave the kill extra breakup rolls
                # per tick and starved PP volume (retune 2026-12-23).
                # Slice C: mean setup 1.85 -> 1.0 touches. Each setup
                # pass is a breakup roll; PP SOG/opp was 1.31 (NHL
                # ~1.8) with the OZ gate already clamp-saturated, so
                # entry/setup attrition is the PP volume bottleneck.
                n_setup = random.choices([0, 1, 2, 3], weights=[0.30, 0.45, 0.20, 0.05])[0]
            elif self._is_team_on_penalty_kill(attacking_team):
                n_setup = random.choices([0, 1], weights=[0.7, 0.3])[0]
            else:
                # The coach biases; the opportunity decides. A cycle team
                # on a 2-on-1 scores off the rush -- it doesn't pull up to
                # set up the cycle. Distributions overlap heavily; the
                # tactic just shifts the weight.
                _sys = self._team_tactical_system(attacking_team)
                if _sys == TacticalSystem.RUSH_OFFENSE:
                    n_setup = random.choices(
                        [1, 2, 3, 4], weights=[0.45, 0.35, 0.15, 0.05])[0]
                elif _sys == TacticalSystem.CYCLE_GAME:
                    n_setup = random.choices(
                        [1, 2, 3, 4, 5], weights=[0.15, 0.30, 0.30, 0.17, 0.08])[0]
                else:
                    # Retune 2026-12-23: mean setup 2.85 -> 2.15 touches.
                    # Each setup pass is a breakup/zone-exit roll; the
                    # old count attrited ~1/3 of OZ ticks before the
                    # shot roll, starving volume below NHL SOG.
                    n_setup = random.choices(
                        [1, 2, 3, 4, 5], weights=[0.25, 0.40, 0.25, 0.07, 0.03])[0]
            # Carrier style sets the tempo: playmakers work it around
            # for one more look, snipers get it off quick.
            try:
                _pass_t = self._tendency(carrier, "pass")
                _bias_t = self._tendency(carrier, "shoot_bias")
                if random.random() < max(0.0, (_pass_t - 1.0)) * 1.1:
                    n_setup += 1
                if random.random() < max(0.0, (_bias_t - 1.0)) * 0.9:
                    n_setup = max(0, n_setup - 1)
                if random.random() < max(0.0, (1.0 - _bias_t)) * 0.7:
                    n_setup += 1
            except Exception:
                pass
            # Pass4: setup touches are per-OZ-second connective
            # tissue (each a breakup + hit roll); thin binomially so
            # passes per coarse tick are preserved at sub-resolution.
            if getattr(self, "_sub_k", 1) > 1 and n_setup:
                _keep = 1.0 / self._sub_k
                n_setup = sum(1 for _ in range(n_setup)
                              if random.random() < _keep)
            for _ in range(n_setup):
                self.possession_player = carrier
                res = self._attempt_pass(carrier, attacking_team,
                                         defending_team, kind="cycle",
                                         safe=True)
                if res is not None and self.possession_team != attacking_team:
                    return "TURNOVER"
                carrier = getattr(self, "possession_player", None) or carrier
                # The defense tracks every puck movement -- not just once
                # after the sequence. Without this the pressurer is always
                # chasing and shots go off with defenders 20+ feet away.
                self._defense_tick(defending_team, mode="dzone")
                self._offense_tick(attacking_team)
                self._emit_skate()
                # Contact on the touch: rub-outs along the wall happen all
                # game in real hockey, not just on highlight hits.
                hit_outcome = self._maybe_throw_hit(
                    defending_team, attacking_team, carrier, 0.12)
                if hit_outcome is not None:
                    return hit_outcome

        # Both units react to every puck movement -- without this one
        # team stands frozen while the other cycles. Defenders track the
        # puck; attackers read and rotate off it.
        self._defense_tick(defending_team, mode="dzone")
        self._offense_tick(attacking_team)

        # Random events in offensive zone -- but only if the puck is still
        # there. The setup sequence can carry it back out (D-to-D, a
        # broken play); shooting from the neutral zone isn't hockey IQ.
        # Before conceding the exit, the point man tries to HOLD THE BLUE
        # LINE -- pinching to keep the puck in is one of a defenseman's
        # core jobs, and the position sim was conceding it too cheaply
        # (~1 in 4 OZ ticks died here, starving shot volume). Attribute-
        # driven, never guaranteed; on a failure the exit stands.
        self._refresh_zone_state(attacking_team)
        if self.current_zone != Zone.OFFENSIVE_ZONE:
            if not self._attempt_keep_in(attacking_team, defending_team):
                return "ZONE_EXIT"
            self.current_zone = Zone.OFFENSIVE_ZONE
            self.zone_time = 0
        # Attribute IQ: smart carriers are selective about when they
        # shoot. High offensive awareness + decision making in a
        # dangerous spot means take it; the same brain on the perimeter
        # means keep working it, don't fling a prayer. A low-IQ carrier
        # doesn't discriminate -- he forces bad ones and passes up good
        # ones at the same flat rate.
        _shot_carrier = getattr(self, "possession_player", None)
        if _shot_carrier is not None and _shot_carrier in attacking_skaters:
            ciq = (_shot_carrier.offensive_awareness
                   + _shot_carrier.decision_making) / 2.0
            # Work Rate consistency: a drifting star reads the play worse
            # tonight; a dialed-in grinder reads it better.
            _effort = self._game_effort.get(_shot_carrier.id, 1.0)
            ciq = ciq * (0.85 + 0.15 * _effort)
            # Flatter than /100 for the same compounding reason: IQ is
            # already in grade, pass reads and shot selection.
            iq_factor = (ciq - 72.0) / 160.0
            _att_net = 189.0 if attacking_team is self.home_team else 11.0
            _ccx, _ = self._ppos_get(_shot_carrier)
            if abs(_ccx - _att_net) < 35.0:
                shot_chance *= 1.0 + iq_factor * 1.2
            else:
                shot_chance *= 1.0 - iq_factor * 0.8
            # Shoot-vs-pass identity of the carrier (damped: the shooter
            # draw already concentrates volume on snipers).
            shot_chance *= self._tendency(_shot_carrier, "shoot_bias") ** 0.45 / 0.985
            # Coach instruction effects (ported from AdvancedGameSim 2026-10-04):
            # D1 instructions modify shot volume via the instruction channel.
            try:
                _instr_fx = self._instruction_effect(
                    attacking_team.team_name, "shot_volume_mult", 1.0)
                if _instr_fx != 1.0:
                    shot_chance *= _instr_fx
            except Exception:
                pass
            # Team-talk boost (ported from AdvancedGameSim 2026-10-04):
            # FM-style morale multiplier on scoring.
            try:
                _tb = getattr(self, "team_boost", {}).get(
                    attacking_team.team_name, 1.0)
                if _tb != 1.0:
                    shot_chance *= _tb
            except Exception:
                pass
            # Clamp 0.85 -> 0.92 (retune 2026-12-23): with the base at
            # 0.565 the EV gate lands ~0.78 and only PP/high-volume
            # teams reach the clamp; 0.92 lets the PP modifier show
            # while the proportional split keeps cycle texture alive.
            shot_chance = max(0.2, min(0.95, shot_chance))
        # Beta8 home-edge parity: crowd finishing is applied before the
        # personal grade clamp and is mostly absorbed there.  Last
        # change / matchup control is a shot-volume edge in real hockey,
        # so carry a small part of home ice on this gate, after the
        # clamp.  Mean-preserving-ish across the two benches.
        shot_chance *= 1.025 if attacking_team is self.home_team else 0.992
        # 6-on-5 (divergence #13): the pulled-goalie extra attacker. The
        # canonical 2.2x lived in the dead _apply_special_situation_modifiers
        # (zero callers); revived here on the live volume gate, AFTER the
        # 0.85 clamp so the boost survives it. Gated on the ATTACKING team --
        # when the other side has the puck it's an empty-net situation for
        # them, not a 6v5.
        # Personnel-scaled 6v5 (ported from AdvancedGameSim 2026-10-04):
        # replaces the flat 2.2x with the six_on_five volume model (1.30-1.90
        # based on net-front/shooting/IQ vs box-out). Same decision QuickSim
        # makes -- one decision, two fidelities.
        try:
            if attacking_team.team_name in getattr(self, "goalie_pulled", set()):
                from six_on_five import six_on_five_volume as _v65
                _att_unit = [p for p in self._get_on_ice(attacking_team) if p]
                _def_unit = [p for p in self._get_on_ice(defending_team) if p]
                _vol65 = _v65(_att_unit, _def_unit)
                # Scale the legacy 2.2x by the personnel edge ratio:
                # 1.55 base -> 2.2x, so multiply by (_vol65 / 1.55)
                shot_chance *= 2.2 * (_vol65 / 1.55)
        except Exception:
            # Fallback to legacy flat boost if personnel model unavailable
            try:
                if attacking_team.team_name in getattr(self, "goalie_pulled", set()):
                    shot_chance *= 2.2
            except Exception:
                pass
        # Proportional split: the 0.85 clamp used to push shot+turnover
        # past 1.0, silently killing the cycle/maintain branches (and any
        # follow-up attached to them). Now the non-shot outcomes split
        # whatever probability is left after the shot, by their relative
        # weights -- P(shot) is unchanged, texture is revived.
        try:
            _unit_cyc = sum(self._tendency(p, "cycle")
                            for p in attacking_skaters) / max(
                                1, len(attacking_skaters))
            cycle_chance *= _unit_cyc ** 0.7
            maintain_chance *= (sum(self._tendency(p, "pass")
                                    for p in attacking_skaters) / max(
                                        1, len(attacking_skaters))) ** 0.5
        except Exception:
            pass
        _leftover = max(0.0, 1.0 - shot_chance)
        _w_sum = turnover_chance + cycle_chance + maintain_chance
        if _w_sum > 0 and _leftover < turnover_chance + cycle_chance:
            turnover_chance = _leftover * turnover_chance / _w_sum
            cycle_chance = _leftover * cycle_chance / _w_sum
            # maintain_chance takes the rest implicitly in the else branch.
        # Pass4 sub-event partition (qa_struct4_laneA/PREREG.md): the
        # shot gate is a per-time hazard (scaled, lever applied to the
        # legacy probability first); the turnover branch is a zone-exit
        # TRANSITION and stays unscaled per sub-event so OZ episodes
        # shrink in seconds like every other zone (B6 scaled it down
        # and NZ dwell collapsed); cycle/maintain split the remainder.
        _pp_gate = (self.PP_SHOT_GATE_MULT
                    if current_situation == SpecialSituation.POWER_PLAY
                    else 1.0)
        if (getattr(self, "_sub_k", 1) > 1
                or self.OZ_SHOT_GATE_MULT != 1.0
                or self.OZ_TURNOVER_MULT != 1.0
                or _pp_gate != 1.0):
            _maintain_w = max(0.0, 1.0 - shot_chance
                              - turnover_chance - cycle_chance)
            # PP gate recalibrated separately (pass4b): PP OZ
            # possession share rises under sub-events (clear+re-entry
            # inside one tick), so the legacy clamp-bound PP modifier
            # over-converts unless the PP gate itself is trimmed.
            shot_chance = self._sub_hazard(min(
                0.98, shot_chance * self.OZ_SHOT_GATE_MULT * _pp_gate))
            turnover_chance = min(
                turnover_chance * self.OZ_TURNOVER_MULT,
                max(0.0, 0.95 - shot_chance))
            _rest = max(0.0, 1.0 - shot_chance - turnover_chance)
            _cm = cycle_chance + _maintain_w
            cycle_chance = (_rest * cycle_chance / _cm
                            if _cm > 0 else 0.0)
        event_roll = random.random()

        def _follow_up():
            # Sustained pressure produces a second look within the same
            # 8-20s tick -- a cycle down low generates 2-3 shots in that
            # span in real hockey, not one. Bounded: one extra roll, shot
            # or clear only, no recursion. The possession model still
            # governs what happens after any shot, so chains stay honest.
            # The look comes from down low (forwards, net-front) -- that's
            # where sustained pressure lives, not the point. And it's
            # decisive: a team cycling down low gets the puck to the net
            # ~5 in 6 (the defense is scrambling, not set).
            # Pass4: FOLLOWUP_SHOT_PROB is the bundle lever (legacy
            # 0.78 at k=1; shipped bundle 0.0 -- the next sub-event is
            # the second look, B6's unscaled follow-up exploded SOG).
            # Clear mass keeps its legacy size max(0, shot+turn-0.78).
            _fr = random.random()
            if _fr < self.FOLLOWUP_SHOT_PROB:
                _fwds = [p for p in attacking_skaters
                         if p.primary_position != PlayerPosition.DEFENSE
                         and p.primary_position != PlayerPosition.GOALIE]
                _fs = (self._weighted_skater_choice(_fwds, "shoot")
                       if _fwds else
                       self._weighted_skater_choice(attacking_skaters, "shoot"))
                self._resolve_scoring_chance(_fs, attacking_team,
                                             defending_team)
            elif _fr < (self.FOLLOWUP_SHOT_PROB + max(
                    0.0, shot_chance + turnover_chance - 0.78)):
                return self._attempt_zone_clear(defending_team,
                                                attacking_team)
            return None

        if event_roll < shot_chance:
            shooter = self._weighted_skater_choice(attacking_skaters, "shoot")
            # EHM Teamwork: an unselfish carrier with a teammate in a more
            # dangerous spot dishes instead of forcing it. Teamwork >= 65
            # makes the read; higher teamwork = more likely to pass it up.
            _tw_carrier = getattr(self, "possession_player", None)
            if (_tw_carrier is not None and _tw_carrier in attacking_skaters
                    and getattr(_tw_carrier, "teamwork", 50) >= 65):
                try:
                    _att_net = (189.0 if attacking_team == self.home_team
                                else 11.0)
                    _ccx, _ = self._ppos_get(_tw_carrier)
                    _c_dist = abs(_ccx - _att_net)
                    _best_mate = None
                    _best_dist = _c_dist - 15.0  # must be clearly better
                    for _mate in attacking_skaters:
                        if _mate is _tw_carrier:
                            continue
                        _mx, _ = self._ppos_get(_mate)
                        _m_dist = abs(_mx - _att_net)
                        if _m_dist < _best_dist:
                            _best_dist = _m_dist
                            _best_mate = _mate
                    if _best_mate is not None:
                        _tw = _tw_carrier.teamwork
                        if random.random() < (_tw - 60) / 100.0:
                            # Dish to the better-placed teammate: transfer
                            # possession; the mate now carries in a more
                            # dangerous spot.
                            self.possession_player = _best_mate
                            self.possession_team = attacking_team
                            self.possession_time = 0.0
                            try:
                                _mx, _my = self._ppos_get(_best_mate)
                                self.puck_pos = (_mx, _my)
                            except Exception:
                                pass
                            self._log_event(
                                f"{_tw_carrier.full_name} dishes to "
                                f"{_best_mate.full_name} instead of forcing "
                                f"it.", "PASS")
                            return "PASS"
                except Exception:
                    pass
            self._resolve_scoring_chance(shooter, attacking_team, defending_team)
        elif event_roll < shot_chance + turnover_chance:
            out = self._attempt_zone_clear(defending_team, attacking_team)
            if out == "ZONE_CLEAR" and self._is_team_on_penalty_kill(
                    defending_team):
                self._maybe_shorthanded_break(defending_team, attacking_team)
            return out
        elif event_roll < shot_chance + turnover_chance + cycle_chance:
            _cr = self._resolve_offensive_cycle(attacking_team, defending_team)
            if _cr == "CYCLE":
                _follow_up()
            return _cr
        else:
            _mr = self._maintain_offensive_possession(attacking_team)
            if _mr == "MAINTAIN_POSSESSION":
                _follow_up()
            return _mr

    def _handle_overtime(self):
        """Simulates overtime.

        Regular season: 5-minute 3-on-3 sudden death, then shootout.
        Playoffs: 20-minute 5-on-5 sudden-death periods until someone scores.
        """
        # Sudden-death bookkeeping consumed by _simulate_period
        self._ot_sudden_death = True
        # OT drama tilt (ported from AdvancedGameSim): the coach's personnel
        # acumen + room/crowd edge tilt OT finishing. Computed once at OT start.
        try:
            from ot_drama import ot_matchup_tilt as _omt
            self._ot_tilt = _omt(
                getattr(self, "_drama_ctx", None),
                home_coach=getattr(self, "_home_coach", None),
                away_coach=getattr(self, "_away_coach", None))
        except Exception:
            self._ot_tilt = 0.0
        try:
            if self.is_playoff:
                ot_num = 1
                while self.home_score == self.away_score:
                    label = f"OT{ot_num}" if ot_num > 1 else "OT"
                    self._log_event(
                        f"End of {'regulation' if ot_num == 1 else 'overtime'}, game is tied. "
                        f"Starting {label} (20-min 5-on-5 sudden death)!",
                        "PERIOD_START",
                    )
                    self.period = 3 + ot_num
                    self.clock = 1200  # 20 minutes, 5-on-5
                    self._period_length = 1200
                    self._ot_start_score = (self.home_score, self.away_score)
                    self._simulate_period()
                    ot_num += 1
                    # Marathon guard: should essentially never trigger (sudden death
                    # always ends on a goal), but prevents an infinite loop if
                    # scoring somehow stalls. NO shootout in playoffs — resolve
                    # with a strength-weighted golden goal instead.
                    if ot_num > 10:
                        self._log_event(
                            f"Marathon game! {ot_num - 1} scoreless OT periods — "
                            "going to a golden-goal resolution.",
                            "PERIOD_START",
                        )
                        self._resolve_marathon_golden_goal()
                        break
            else:
                self._log_event("End of regulation, game is tied. Starting Overtime!", "PERIOD_START")
                self.period = 4
                self.clock = 300  # 5-minute 3-on-3
                self._period_length = 300
                self._ot_start_score = (self.home_score, self.away_score)
                self._simulate_period()
        finally:
            self._ot_sudden_death = False
            self._ot_start_score = None

    def _resolve_marathon_golden_goal(self):
        """Resolve a marathon playoff OT (10+ scoreless periods) with a
        strength-weighted golden goal. Playoffs never use shootouts."""
        def ot_strength(team):
            skaters = self._dressed_skaters(team)
            if not skaters:
                return 75.0
            return sum((p.shooting_accuracy + p.offensive_awareness + p.skating) / 3
                       for p in skaters) / len(skaters)

        home_s = ot_strength(self.home_team)
        away_s = ot_strength(self.away_team)
        home_prob = home_s / (home_s + away_s)
        winner = self.home_team if random.random() < home_prob else self.away_team
        candidates = [p for p in self._get_on_ice(winner)
                      if p.primary_position != PlayerPosition.GOALIE]
        if not candidates:
            candidates = [p for p in winner.roster
                          if p.primary_position != PlayerPosition.GOALIE]
        scorer = max(candidates,
                     key=lambda p: p.shooting_accuracy + p.offensive_awareness)
        loser = self.away_team if winner is self.home_team else self.home_team
        _gg_goalie = self._selected_goalie(loser)
        self._update_shot_stats(scorer, winner, loser, 'high', 15.0, ShotType.WRIST_SHOT)
        if _gg_goalie is not None:
            self._record_goaltender_stats(_gg_goalie, 'goal', SaveType.DESPERATION_SAVE,
                                          0.5, 'high')
        self._handle_goal(winner, scorer, [], ShotType.WRIST_SHOT,
                          ShotLocation.HIGH_SLOT)
        self._log_event(
            f"GOLDEN GOAL in marathon OT! {scorer.full_name} wins it for "
            f"{winner.team_name}. Final: {self.home_score}-{self.away_score}",
            "GOAL",
        )

    def _dressed_skaters(self, team):
        """Tonight's dressed, healthy skaters (the roster's if no lineup)."""
        slots = [f"{pos}{n}" for pos in ("LW", "C", "RW")
                 for n in range(1, 5)] + [f"D{n}" for n in range(1, 7)]
        dressed = {p.id: p for p in (
            self._lineup_player(team, slot) for slot in slots) if p}
        return list(dressed.values()) or [
            p for p in team.roster
            if p.primary_position != PlayerPosition.GOALIE]

    def _handle_shootout(self):
        """Simulates a 3-round shootout if the game is still tied.

        Shooters cycle through every skater (no repeats until the whole
        bench has gone). Sudden death is hard-capped: a marathon shootout
        still tied after 15 extra rounds is decided by a coin flip, so this
        method always terminates.
        """
        self._log_event("Overtime ends, still tied. Heading to a shootout!", "SHOOTOUT_START")
        self._emit_pbp("shootout_start")

        def make_pool(team):
            """Tonight's dressed skaters, best finishers first. A coach
            goes with his shooters, and with a hunch now and then."""
            return sorted(self._dressed_skaters(team),
                          key=lambda p: -_ce.game_rating(
                p, "finishing", self) - random.gauss(0, 4))

        home_pool = make_pool(self.home_team)
        away_pool = make_pool(self.away_team)

        def next_shooter(pool, used):
            # No shooter goes twice until everyone has gone once.
            if len(used) >= len(pool):
                used.clear()
            for p in pool:
                if p not in used:
                    used.append(p)
                    return p
            used.append(pool[0])
            return pool[0]

        home_goalie = self._selected_goalie(self.home_team)
        away_goalie = self._selected_goalie(self.away_team)
        home_used, away_used = [], []

        # NHL rule: shootout attempts never touch the real score or player
        # stats. Only the winner gets a single goal added at the end.
        home_so_goals, away_so_goals = 0, 0

        # Rule 84.4: the home team chooses whether to shoot first or second.
        home_first = random.random() < 0.5
        self._log_event(
            f"Shootout: home team elects to shoot "
            f"{'first' if home_first else 'second'}.",
            "SHOOTOUT_START",
        )

        def one_round():
            nonlocal home_so_goals, away_so_goals
            order = ((away_pool, away_used, home_goalie, "away"),
                     (home_pool, home_used, away_goalie, "home"))
            if home_first:
                order = (order[1], order[0])
            for pool, used, goalie, side in order:
                if self._resolve_shootout_attempt(next_shooter(pool, used), goalie):
                    if side == "away":
                        away_so_goals += 1
                    else:
                        home_so_goals += 1

        for _ in range(3):
            one_round()

        extra_rounds = 0
        while home_so_goals == away_so_goals and extra_rounds < 15:
            extra_rounds += 1
            one_round()

        if home_so_goals > away_so_goals:
            self.home_score += 1
            winner_name = self.home_team.team_name
        elif away_so_goals > home_so_goals:
            self.away_score += 1
            winner_name = self.away_team.team_name
        else:
            # 18 rounds without a winner: coin flip. Logged, deterministic end.
            if random.random() < 0.5:
                self.home_score += 1
                winner_name = self.home_team.team_name
            else:
                self.away_score += 1
                winner_name = self.away_team.team_name
            self._log_event(
                f"Marathon shootout ({3 + extra_rounds} rounds) still tied — "
                f"{winner_name} wins the coin flip!", "SHOOTOUT_END")
        # SIM TRUTH lane: book the shootout winner's goal into the
        # team ledger (GF/GA + period 5, no strength bucket) so
        # goals_for/goals_by_period sum to the final score, matching
        # bulk/quick. Player/goalie ledgers correctly exclude it.
        try:
            _loser_name = (self.away_team.team_name
                           if winner_name == self.home_team.team_name
                           else self.home_team.team_name)
            _wts = self.team_stats[winner_name]
            _wts['goals_for'] = _wts.get('goals_for', 0) + 1
            _bp = _wts.setdefault('goals_by_period', {})
            _bp['5'] = _bp.get('5', 0) + 1
            _lts = self.team_stats[_loser_name]
            _lts['goals_against'] = _lts.get('goals_against', 0) + 1
        except Exception:
            pass
        self._log_event(
            f"Shootout: {winner_name} wins ({home_so_goals}-{away_so_goals}). "
            f"Final: {self.home_score}-{self.away_score}", "SHOOTOUT_END")

        self._emit_pbp("shootout_end",
                       winner=self.home_team.team_name if self.home_score > self.away_score else self.away_team.team_name,
                       home_score=self.home_score, away_score=self.away_score)

    def _resolve_shootout_attempt(self, shooter, goalie):
        """Resolves a single shootout attempt.

        The probability core is the ONE shared decision
        (player_traits.resolve_shootout_attempt) -- this method only adds
        the GameSim logging/pbp around it.
        """
        from player_traits import resolve_shootout_attempt as _shared_so
        home = shooter.team_name == self.home_team.team_name
        off_team = self.home_team if home else self.away_team
        def_team = self.away_team if home else self.home_team
        is_goal = _shared_so(shooter, goalie, edge=_ce.shootout_factor(
            self, shooter, goalie, off_team, def_team) - 1.0)
        try:
            _gs_so = self.game_stats[shooter.id]
            _gs_so['shootout_attempts'] = \
                _gs_so.get('shootout_attempts', 0) + 1
            if is_goal:
                _gs_so['shootout_goals'] = \
                    _gs_so.get('shootout_goals', 0) + 1
        except Exception:
            pass
        result = "scores" if is_goal else "is stopped"
        self._log_event(f"Shootout: {shooter.full_name} {result} against {goalie.full_name}!", "SHOOTOUT_ATTEMPT")
        self._emit_pbp("shootout_attempt", shooter=shooter, goalie=goalie,
                       scored=is_goal,
                       shooting_team=getattr(shooter, "team_name", None))
        return is_goal
        
    def _check_for_notable_performances(self):
        """Checks for hat-tricks, shutouts, etc., and adds them to the log."""
        for player_id, stats in self.game_stats.items():
            if stats['g'] >= 3:
                self.notable_events.append({'player': stats['player'], 'event': 'records a hat-trick'})
        
        if self.home_score == 0:
            goalie = self._selected_goalie(self.away_team)
            self.notable_events.append({'player': goalie, 'event': 'earns a shutout'})
        if self.away_score == 0:
            goalie = self._selected_goalie(self.home_team)
            self.notable_events.append({'player': goalie, 'event': 'earns a shutout'})

    def _selected_goalie(self, team):
        """Who is in net: the goalie the coach picked for tonight
        (`starters`, set by the career), else the lineup's G1, else the
        best goalie on the roster. Single authority."""
        tonight = self.starters.get(team.team_name)
        if tonight is not None:
            return tonight
        return self._lineup_player(team, 'G1') or team.get_starting_goalie()

    def _ensure_default_lineup(self, team):
        """Dress best-available lines when a team arrives with no lineup.

        Writes the flat keys GameSim._get_on_ice reads (F1_LW..F4_RW,
        D1_L..D3_R, G1..G2) plus nested PP1/PP2/PK1/PK2 units. Never
        overwrites an existing user/editor lineup.
        """
        lineup = getattr(team, 'lineup', None)
        if lineup is None:
            lineup = {}
            team.lineup = lineup
        try:
            from position_training import canonical_lineup_slots as _cls
            if _cls(lineup):
                return  # designated slots in ANY spelling are a lineup;
                # overwriting a native-only editor lineup with
                # best-available was an OOP/lines bypass.
        except Exception:
            if any(k in lineup for k in ("F1_C", "D1_L", "G1")):
                return
        roster = list(getattr(team, 'roster', []) or [])

        def by_pos(*pos_names):
            names = {p.name if hasattr(p, 'name') else str(p) for p in pos_names}
            ps = [p for p in roster
                  if getattr(getattr(p, 'primary_position', None), 'name', '') in names]
            return sorted(ps, key=lambda p: p.overall_rating(), reverse=True)

        # Forwards: prefer natural position, fill with best available.
        lw = by_pos('LEFT_WING'); c = by_pos('CENTER'); rw = by_pos('RIGHT_WING')
        fw_pool = by_pos('LEFT_WING', 'CENTER', 'RIGHT_WING')
        used = set()
        lines = []
        for i in range(4):
            line = []
            for pool in (lw, c, rw):
                pick = next((p for p in pool if id(p) not in used), None)
                if pick is None:
                    pick = next((p for p in fw_pool if id(p) not in used), None)
                if pick is not None:
                    used.add(id(pick))
                line.append(pick)
            lines.append(line)
        for i, line in enumerate(lines):
            for key, p in zip(('LW', 'C', 'RW'), line):
                if p is not None:
                    lineup[f"F{i + 1}_{key}"] = p
        lineup['Forwards'] = lines

        # Defense pairs: best with best.
        dmen = by_pos('LEFT_DEFENSE', 'RIGHT_DEFENSE')
        pairs = []
        for i in range(3):
            pair = [dmen[i * 2] if i * 2 < len(dmen) else None,
                    dmen[i * 2 + 1] if i * 2 + 1 < len(dmen) else None]
            pairs.append(pair)
            if pair[0] is not None:
                lineup[f"D{i + 1}_L"] = pair[0]
            if pair[1] is not None:
                lineup[f"D{i + 1}_R"] = pair[1]
        lineup['Defense'] = pairs

        # Goalies.
        goalies = by_pos('GOALIE', 'GOALTENDER')
        if not goalies:
            goalies = [p for p in roster if 'GOAL' in
                       getattr(getattr(p, 'primary_position', None), 'name', '')]
            goalies.sort(key=lambda p: p.overall_rating(), reverse=True)
        for i, g in enumerate(goalies[:2]):
            lineup[f"G{i + 1}"] = g
        lineup['Goalies'] = goalies[:2]

        # Special teams: PP1 = best offensive, PK1 = best defensive.
        # PP identity: snipers/playmakers/net-front PF over equal-ovr
        # checkers; PK identity: blockers with a tight gap.
        off_fw = sorted(fw_pool, key=lambda p: p.overall_rating()
                        + (self._tendency(p, "shoot_bias")
                           + self._tendency(p, "pass")
                           + self._tendency(p, "net_front") - 3.0) * 2.0,
                        reverse=True)
        def_fw = sorted(fw_pool,
                        key=lambda p: (p.defensive_awareness + p.shot_blocking
                                       + p.checking
                                       + (self._tendency(p, "block") - 1.0) * 12.0
                                       + (1.0 - self._tendency(p, "gap")) * 20.0),
                        reverse=True)
        off_d = sorted(dmen, key=lambda p: p.overall_rating()
                       + (self._tendency(p, "pinch")
                          + self._tendency(p, "pass") - 2.0) * 2.0,
                       reverse=True)
        def_d = sorted(dmen,
                       key=lambda p: (p.defensive_awareness + p.shot_blocking
                                      + p.checking
                                      + (self._tendency(p, "block") - 1.0) * 12.0
                                      + (1.0 - self._tendency(p, "gap")) * 20.0),
                       reverse=True)
        lineup['PP1'] = {'Forwards': off_fw[:3], 'Defense': off_d[:2]}
        lineup['PP2'] = {'Forwards': off_fw[3:6], 'Defense': off_d[2:4]}
        lineup['PK1'] = {'Forwards': def_fw[:2], 'Defense': def_d[:2]}
        lineup['PK2'] = {'Forwards': def_fw[2:4], 'Defense': def_d[2:4]}

    def _recover_intermission_fatigue(self):
        """Intermission recovery: the shared condition_system decision
        (+INTERMISSION_RECOVERY x stamina-blend mult), same as AdvGS.
        Called at every period start incl. the first (pool already at
        100, so a no-op) and OT. Goalies excluded (own pool).
        """
        try:
            from condition_system import apply_intermission_recovery as _air
        except Exception:
            _air = None
        for team in (self.home_team, self.away_team):
            for p in team.roster:
                if p.primary_position == PlayerPosition.GOALIE:
                    continue
                if _air is not None:
                    self.player_fatigue[p.id] = _air(p)
                else:
                    cur = self.player_fatigue.get(p.id, 100)
                    self._set_energy(p, min(100, cur + 12))

    def _is_clutch_moment(self):
        """E6: late and close, or overtime/playoffs."""
        try:
            late = getattr(self, 'period', 1) >= 3 and getattr(self, 'clock', 0) <= 300
            close_game = abs(self.home_score - self.away_score) <= 1
            ot = getattr(self, 'period', 1) > 3
            return (late and close_game) or ot
        except Exception:
            return False

    def _special_unit_active(self, team, group):
        """Is this team's PP (or PK) unit currently on the ice?"""
        pen = (self.home_penalties if team == self.home_team
               else self.away_penalties)
        opp = self.away_team if team == self.home_team else self.home_team
        opp_pen = (self.home_penalties if opp == self.home_team
                   else self.away_penalties)
        my_loss = sum(1 for p in pen if p.get('manpower_loss', True))
        opp_loss = sum(1 for p in opp_pen if p.get('manpower_loss', True))
        if group == 'PP':
            return opp_loss > my_loss
        return my_loss > opp_loss

    def _lineup_player(self, team, flat_key):
        """Read one lineup slot in any spelling (canonical resolution).

        Sim-flat first, nested second, native editor keys last -- the
        same precedence position_training.canonical_lineup_slots
        uses, so who dresses and who pays the OOP rate always agree.
        Hard eligibility on every spelling: injured/IR/LTIR,
        suspended, season-ineligible and waiver-wire players never
        dress (the flat path used to check injury only).
        """
        lineup = getattr(team, 'lineup', None) or {}
        def _dressable(p):
            return (p is not None
                    and not getattr(p, 'is_injured', False)
                    and (getattr(p, 'injury_games_remaining', 0) or 0) <= 0
                    and not (getattr(p, 'suspension_games_remaining', 0)
                             or 0)
                    and not getattr(p, 'season_ineligible', False)
                    and not getattr(p, 'on_waivers', False)
                    and str(getattr(p, 'ir_status', 'None') or 'None')
                    not in ('IR', 'LTIR')
                    and any(getattr(q, 'id', None) == getattr(p, 'id', None)
                            for q in getattr(team, 'roster', None) or []))

        # Canonical slot for the requested flat key.
        canon = flat_key
        try:
            parts = str(flat_key).split('_')
            if len(parts) == 2 and parts[0].startswith('F'):
                canon = f"{parts[1]}{parts[0][1:]}"
            elif len(parts) == 2 and parts[0].startswith('D'):
                pair = int(parts[0][1:])
                canon = f"D{2 * pair - 1 if parts[1] == 'L' else 2 * pair}"
        except Exception:
            canon = flat_key
        try:
            # Lane7 perf: resolve only the requested slot (identical
            # precedence/result to canonical_lineup_slots(lineup)
            # .get(canon)); the full 38-slot rebuild per call was
            # ~369k calls / 10 sim days.
            player = _canonical_slot_player(lineup, canon)
        except Exception:
            player = lineup.get(flat_key)
        return player if _dressable(player) else None

    def _is_benched(self, player):
        """A 10-minute misconduct benches the player: he sits while the
        team dresses a substitute at full strength."""
        return player in [e['player'] for e in self._misconduct_bench]

    def _get_on_ice(self, team):
        """Returns the list of players currently on the ice for a team, based on lines."""
        is_home = team is self.home_team
        # Fast path: the answer only changes when the game state below
        # changes, but this runs ~5k times per game. Key on everything read.
        _key, _cache, _hit, _nlc = self._on_ice_cache_lookup(team, is_home)
        if _hit is not None:
            return list(_hit)
        all_penalties = self.home_penalties if is_home else self.away_penalties
        penalized_players = [p['player'] for p in all_penalties] + [
            e['player'] for e in self._misconduct_bench]
        penalized_ids = {p.id for p in penalized_players}
        # Only manpower-loss penalties reduce strength: 5v5 -> 5v4 -> 5v3
        # (never below 3). Coincidental majors/minors and misconducts keep
        # the player in the box but the team at full strength.
        penalized_skaters = [p['player'] for p in all_penalties
                             if p.get('manpower_loss', True)
                             and getattr(p['player'], 'primary_position', None) != PlayerPosition.GOALIE]
        opp = self.away_team if is_home else self.home_team
        opp_mp_skaters = [p['player'] for p in
                          (self.home_penalties if opp is self.home_team else self.away_penalties)
                          if p.get('manpower_loss', True)
                          and getattr(p['player'], 'primary_position', None) != PlayerPosition.GOALIE]
        num_skaters = 5
        if self.period == 4 and not self.is_playoff:
            # 3-on-3 regular-season OT only (playoff OT is 5-on-5, Rule 84.5).
            # The non-offending team adds skaters for its advantage: 4-on-3 on
            # a one-man edge, 5-on-3 on a two-man edge (Rule 84.2, incl. a
            # two-penalty carryover from regulation); the offending team
            # never drops below 3. Offsetting calls keep it 3-on-3.
            # A penalty that just expired leaves 4-on-4 until the next
            # whistle (Rule 84.2).
            if (getattr(self, '_ot_4v4_until_whistle', False)
                    and not penalized_skaters and not opp_mp_skaters):
                num_skaters = 4
            else:
                edge = len(opp_mp_skaters) - len(penalized_skaters)
                num_skaters = 3 + min(2, max(0, edge))
        else:
            num_skaters = max(3, 5 - len(penalized_skaters))
        
        # Real shift engine: the on-ice unit comes from shift state, not
        # clock math. Falls back to the old rotation if state is missing.
        try:
            from shift_engine import get_shift_state as _gss
            _sst = _gss(self, team)
            current_line = _sst.f_line
            current_d_pair = _sst.d_pair
        except Exception:
            current_line = (self.clock // 45) % 4 + 1 # Change lines every 45 seconds
            current_d_pair = (self.clock // 60) % 3 + 1
        # Icing: offending team cannot change lines (tired skaters stay out)
        if _nlc is team:
            current_line = getattr(self, '_frozen_line', current_line)
            current_d_pair = getattr(self, '_frozen_d_pair', current_d_pair)

        # Line matching: aggressive home-ice deployment reacts to score state
        if is_home and getattr(team, 'tactic_line_matching', 'Standard') == 'Aggressive':
            goal_diff = self.home_score - self.away_score
            rotation = (self.clock // 45) % 2
            if goal_diff <= -2:
                current_line = 1 if rotation == 0 else 2  # chase the game: top six
            elif goal_diff >= 2:
                current_line = 3 if rotation == 0 else 4  # protect the lead: bottom six
        # (Shift engine mirrors this score-state rule at stoppages --
        # see shift_engine.stoppage_change chase_game/protect_lead.)

        on_ice = []
        on_ice_ids = set()

        # Special teams: dress the PP/PK units when manpower differs.
        # Regular-season 3v3 OT (period 4, not playoff) is the only exception:
        # playoff OT is 5v5, so PP/PK units dress normally there.
        special_unit = None
        if not (self.period == 4 and not self.is_playoff):
            # Unit rotation: shift_engine.special_unit_for is the one
            # decision (PP1 holds its deployment share of each 120s
            # cycle, PP2 the rest; a fresh manpower state starts with
            # unit 1). TOI credit reads the same function.
            try:
                from shift_engine import (special_unit_for as _suf,
                                          note_even_strength as _nes)
                if len(penalized_skaters) < len(opp_mp_skaters):
                    special_unit = f"PP{_suf(self, team, _sst, 'PP')}"
                elif len(penalized_skaters) > len(opp_mp_skaters):
                    special_unit = f"PK{_suf(self, team, _sst, 'PK')}"
                else:
                    _nes(_sst)
            except Exception:
                if len(penalized_skaters) < len(opp_mp_skaters):
                    special_unit = "PP1"
                elif len(penalized_skaters) > len(opp_mp_skaters):
                    special_unit = "PK1"
        # Lane C v102 (G13): de-stack double designation at
        # deployment (unit-1 priority, see st_destack_excluded_ids).
        _st_excluded = (st_destack_excluded_ids(
            getattr(team, 'lineup', None), special_unit)
            if special_unit else set())
        if special_unit:
            # Canonical ST slots: a user PP/PK unit saved as flat
            # editor/sim keys (PP1_LW/PP1_F_LW) used to be invisible
            # here -- only the nested dict dressed, so the unit was
            # silently topped up from the ES line.
            try:
                from position_training import canonical_lineup_slots as _cls2
                _slots = _cls2(getattr(team, 'lineup', None) or {})
                if special_unit.startswith('PP'):
                    _order = [f"{special_unit}_{k}" for k in
                              ('LW', 'C', 'RW', 'D1', 'D2')]
                else:
                    _order = [f"{special_unit}_{k}" for k in
                              ('F1', 'F2', 'D1', 'D2')]
                _unit_players = [_slots[k] for k in _order if k in _slots]
            except Exception:
                unit = (getattr(team, 'lineup', None) or {}).get(
                    special_unit) or {}
                _unit_players = ((unit.get('Forwards') or [])
                                 + (unit.get('Defense') or []))
            for p in _unit_players:
                # Clamp to exact manpower: never dress more skaters than the
                # penalty situation allows (5v4 -> 4, 5v3 -> 3).
                if len(on_ice) >= num_skaters:
                    break
                if p and p in team.roster \
                        and not getattr(p, 'is_injured', False) \
                        and not (getattr(p, 'suspension_games_remaining', 0) or 0) \
                        and not getattr(p, 'on_waivers', False) \
                        and not getattr(p, 'season_ineligible', False) \
                        and str(getattr(p, 'ir_status', 'None') or 'None') \
                        not in ('IR', 'LTIR') \
                        and p.id not in penalized_ids and p.id not in on_ice_ids \
                        and p.id not in _st_excluded:
                    on_ice.append(p)
                    on_ice_ids.add(p.id)

        # Get forwards from the current line (only tops up when the special
        # unit left gaps, or for even strength / 3v3 OT)
        # 3-on-3 is two forwards and a defenceman, 4-on-4 two and two.
        _ot_open = self.period == 4 and not self.is_playoff
        for pos in (['C', 'LW', 'RW'] if _ot_open else ['LW', 'C', 'RW']):
            if len(on_ice) >= (2 if _ot_open and num_skaters < 5
                               else num_skaters):
                break
            player = self._lineup_player(team, f"F{current_line}_{pos}")
            if player and player.id not in penalized_ids and player.id not in on_ice_ids \
                    and player.id not in _st_excluded:
                on_ice.append(player)
                on_ice_ids.add(player.id)

        # Get defensemen from the current pairing
        for pos in ['L', 'R']:
            if len(on_ice) >= num_skaters:
                break
            player = self._lineup_player(team, f"D{current_d_pair}_{pos}")
            if player and player.id not in penalized_ids and player.id not in on_ice_ids \
                    and player.id not in _st_excluded:
                on_ice.append(player)
                on_ice_ids.add(player.id)
        
        # Empty net: the pulled team skates six (extra attacker, no goalie)
        pulled = team.team_name in getattr(self, "goalie_pulled", set())
        if pulled:
            num_skaters += 1
        # If lineup is incomplete, fill with best available players
        if len(on_ice) < num_skaters:
            # Skater fill never dresses the goalie (he is appended
            # separately; including him produced 4-skater units with
            # the goalie listed twice).
            pool = [pl for pl in team.roster
                    if pl.id not in on_ice_ids and pl.id not in penalized_ids
                    and pl.primary_position != PlayerPosition.GOALIE
                    and not getattr(pl, 'is_injured', False)
                    and not (getattr(pl, 'suspension_games_remaining', 0) or 0)
                    and not getattr(pl, 'season_ineligible', False)
                    and not getattr(pl, 'on_waivers', False)
                    and str(getattr(pl, 'ir_status', 'None') or 'None')
                    not in ('IR', 'LTIR')]
            best_available = sorted(pool, key=lambda pl: pl.overall_rating(),
                                    reverse=True)
            # De-stack first; only a degenerate short bench may dress
            # an excluded (sibling-unit) man rather than skate short.
            fill = [pl for pl in best_available
                    if pl.id not in _st_excluded]
            fill += [pl for pl in best_available
                     if pl.id in _st_excluded]
            on_ice.extend(fill[:num_skaters - len(on_ice)])

        if pulled:
            if _cache is not None and _key is not None:
                _cache[_key] = list(on_ice)
            return on_ice  # net is empty
        # Selected starter (G1) first; fall back to best goalie on the roster.
        goalie = self._selected_goalie(team)
        on_ice.append(goalie)
        if _cache is not None and _key is not None:
            _cache[_key] = list(on_ice)
        return on_ice

    def _on_ice_cache_lookup(self, team, is_home):
        # R21: verbatim extraction from _get_on_ice (cache fast path).
        # Returns (_key, _cache, hit_or_None, _nlc); caller returns
        # list(hit) exactly as the inline code did.
        _nlc = None
        try:
            _read = self.__dict__.get
            _nlc = _read('_no_line_change_team')
            _gp = _read('goalie_pulled', ())
            # Beta10 laneB: the shift unit itself was missing from the
            # cache key, so a line change inside a 15s clock bucket
            # kept dressing the old unit (HF hit this constantly).
            _st0 = (_read('_shift_states') or {}).get(team.team_name)
            _unit_key = ((_st0.f_line, _st0.d_pair, _st0.pp_unit,
                          _st0.pk_unit) if _st0 is not None else None)
            if self._misconduct_bench:
                _unit_key = (_unit_key, tuple(
                    e['player'].id for e in self._misconduct_bench))
            if (not self.home_penalties and not self.away_penalties
                    and not _gp and _nlc is None):
                # Common case (even strength, goalies in, no icing
                # freeze): short exact key. Distinct shape from the
                # full key below, so no cross-state collision.
                _key = (is_home, self.period, self.clock // 15,
                        self.clock // 60, self.home_score,
                        self.away_score,
                        bool(_read('_ot_4v4_until_whistle')),
                        _read('_frozen_line', 0),
                        _read('_frozen_d_pair', 0),
                        _unit_key, id(team.lineup))
            else:
                _key = (
                    is_home, self.period, self.clock // 15,
                    self.clock // 60,
                    tuple((p['player'].id,
                           1 if p.get('manpower_loss', True) else 0)
                          for p in self.home_penalties),
                    tuple((p['player'].id,
                           1 if p.get('manpower_loss', True) else 0)
                          for p in self.away_penalties),
                    self.home_score, self.away_score,
                    bool(getattr(self, '_ot_4v4_until_whistle', False)),
                    (0 if _nlc is None else
                     1 if _nlc is self.home_team else 2),
                    getattr(self, '_frozen_line', 0),
                    getattr(self, '_frozen_d_pair', 0),
                    self.home_team.team_name in _gp,
                    self.away_team.team_name in _gp,
                    _unit_key,
                    id(getattr(team, 'lineup', None)),
                )
            _cache = self.__dict__.setdefault('_on_ice_cache', {})
            if len(_cache) > 1024:
                _cache.clear()
            _hit = _cache.get(_key)
            if _hit is not None:
                return _key, _cache, _hit, _nlc
        except Exception:
            _key, _cache = None, None
        return _key, _cache, None, _nlc

    def expected_skaters(self, team):
        """Authoritative skater count for the current strength state
        (mirrors _get_on_ice manpower math; +1 when goalie pulled)."""
        is_home = team is self.home_team
        def _mp(t):
            pens = self.home_penalties if t is self.home_team else self.away_penalties
            return sum(1 for p in pens if p.get('manpower_loss', True)
                       and getattr(p['player'], 'primary_position', None)
                       != PlayerPosition.GOALIE)
        opp = self.away_team if is_home else self.home_team
        own, theirs = _mp(team), _mp(opp)
        if self.period == 4 and not self.is_playoff:
            if (getattr(self, '_ot_4v4_until_whistle', False)
                    and not own and not theirs):
                n = 4
            else:
                n = 3 + min(2, max(0, theirs - own))
        else:
            n = max(3, 5 - own)
        if team.team_name in getattr(self, "goalie_pulled", set()):
            n += 1
        return n

    def _unit_mismatch(self):
        try:
            for team, on_ice in ((self.home_team, self.home_on_ice),
                                 (self.away_team, self.away_on_ice)):
                got = sum(1 for p in on_ice
                          if p.primary_position != PlayerPosition.GOALIE)
                if got != self.expected_skaters(team):
                    return True
        except Exception:
            pass
        return False

    def _check_unit_sizes(self):
        """Record (never raise) any tick where dressed skaters != the
        strength state -- the stream must never show 6v4/5v3 phantoms.
        QA asserts unit_violations == []."""
        try:
            for team, on_ice in ((self.home_team, self.home_on_ice),
                                 (self.away_team, self.away_on_ice)):
                got = sum(1 for p in on_ice
                          if p.primary_position != PlayerPosition.GOALIE)
                want = self.expected_skaters(team)
                if got != want:
                    v = self.__dict__.setdefault('unit_violations', [])
                    if len(v) < 50:
                        v.append({'team': team.team_name, 'got': got,
                                  'want': want, 'period': self.period,
                                  'clock': self.clock,
                                  'pulled': team.team_name in
                                  getattr(self, 'goalie_pulled', set())})
        except Exception:
            pass

    def _select_starting_lines(self):
        """Selects the players to start a shift."""
        old_home = set(self.home_on_ice)
        old_away = set(self.away_on_ice)
        self.home_on_ice = self._get_on_ice(self.home_team)
        self.away_on_ice = self._get_on_ice(self.away_team)
        # possession can't stay with a player who just left the ice: hand
        # the puck to the same-position player on the fresh unit
        carrier = getattr(self, "possession_player", None)
        if carrier is not None:
            for old, new in ((old_home, self.home_on_ice),
                             (old_away, self.away_on_ice)):
                if carrier in old and carrier not in new:
                    skaters = [p for p in new
                               if p.primary_position != PlayerPosition.GOALIE]
                    same_pos = [p for p in skaters
                                if p.primary_position == carrier.primary_position]
                    self.possession_player = (
                        same_pos[0] if same_pos
                        else (skaters[0] if skaters else None))
                    break
        # Fresh skaters have no visualizer position yet (_ppos_get defaults
        # to center ice). A line change mid-possession used to leave the new
        # unit standing at center ice, so the OZ shot gate read the puck as
        # "not in the zone" and killed legitimate scoring chances -- the
        # source of the wild game-to-game SOG swings. Re-shape on personnel
        # change so everyone skates from a real formation spot.
        if set(self.home_on_ice) != old_home or set(self.away_on_ice) != old_away:
            try:
                anchor = getattr(self, "possession_team", None) or self.home_team
                self._ppos_ensure()
                self._shape_positions(anchor, self.puck_pos)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Empty net / goalie pulling (NHL late-game + delayed-penalty logic)
    # ------------------------------------------------------------------
    def _pull_eligible(self, team):
        """Can this team pull its goalie right now? Late 3rd, trailing by
        1-2, not shorthanded, not in OT.

        Timing comes from goalie_pull.pull_windows: the head coach's style
        (aggressive/balanced/conservative) sets the base window and the
        momentum risk reading shifts it +-15s. Conversion is untouched --
        this is risk, not a boost.
        """
        if getattr(self, "period", 1) != 3:
            return False
        if team.team_name in getattr(self, "goalie_pulled", set()):
            return False
        diff = ((self.home_score - self.away_score) if team is self.home_team
                else (self.away_score - self.home_score))
        if diff >= 0:
            return False
        try:
            from goalie_pull import pull_windows as _gp_windows
            _d1, _d2, _style = _gp_windows(self, team)
        except Exception:
            _d1, _d2 = 120, 60
        deficit = -diff
        if deficit == 1 and self.clock > _d1:
            return False
        if deficit == 2 and self.clock > _d2:
            return False
        if deficit > 2:
            return False
        if self._is_team_on_penalty_kill(team):
            return False  # never pull while shorthanded
        return True

    def _team_in_oz(self, team):
        """Puck deep in this team's attacking end (on-the-fly pull spot)."""
        px = self.puck_pos[0] if getattr(self, "puck_pos", None) else 100.0
        return ((team is self.home_team and px > 125)
                or (team is self.away_team and px < 75))

    def _pull_goalie(self, team, delayed=False):
        """Pull the goalie for the extra attacker (6 skaters, empty net).

        delayed=True: 6th attacker during a delayed penalty (routine, not a
        strategic pull) -- logged distinctly so it never reads as a coach's
        late-game decision.
        """
        if team.team_name in self.goalie_pulled:
            return
        self.goalie_pulled.add(team.team_name)
        self._select_starting_lines()
        try:
            self._emit_skate(force=True)
        except Exception:
            pass
        if delayed:
            self._log_event(
                f"{team.team_name} get the extra attacker on the delayed "
                f"penalty.", "DELAYED_EXTRA_ATTACKER")
            self._emit_pbp("delayed_extra_attacker", team=team.team_name,
                           home_score=self.home_score,
                           away_score=self.away_score)
        else:
            self._log_event(
                f"{team.team_name} pull the goalie for the extra attacker!",
                "GOALIE_PULLED")
            self._emit_pbp("goalie_pulled", team=team.team_name,
                           home_score=self.home_score,
                           away_score=self.away_score)

    def _return_goalie(self, team):
        """Goalie back in the net (whistles, goals, period ends)."""
        if team.team_name not in self.goalie_pulled:
            return
        self.goalie_pulled.discard(team.team_name)
        self._select_starting_lines()
        self._emit_pbp("goalie_back", team=team.team_name,
                       home_score=self.home_score, away_score=self.away_score)

    def _return_all_goalies(self):
        self._return_goalie(self.home_team)
        self._return_goalie(self.away_team)

    def give_team_talk(self, team, tone, phase='pregame'):
        """F3: deliver a team talk; nudges momentum for the phase.

        tone: one of dressing_room.TONES. phase: 'pregame' or 'intermission'.
        Returns the momentum modifier applied.
        """
        room = (self.home_room if team == self.home_team else self.away_room)
        if room is None:
            return 0.0
        mod = room.team_talk(tone, phase)
        # Convert modifier to momentum steps (0.1 mod ~= 1 step)
        steps = int(round(mod * 10))
        if steps != 0:
            order = [GameMomentum.HEAVILY_FAVORING_AWAY,
                     GameMomentum.FAVORING_AWAY,
                     GameMomentum.SLIGHTLY_FAVORING_AWAY,
                     GameMomentum.NEUTRAL,
                     GameMomentum.SLIGHTLY_FAVORING_HOME,
                     GameMomentum.FAVORING_HOME,
                     GameMomentum.HEAVILY_FAVORING_HOME]
            cur = order.index(self.momentum)
            # Positive mod favors the talking team
            direction = 1 if team == self.home_team else -1
            new_idx = max(0, min(6, cur + steps * direction))
            self.momentum = order[new_idx]
            self._log_event(
                f"{team.team_name} team talk ({tone}): momentum shifts.",
                "TEAM_TALK")
        return mod

    def get_highlight_events(self):
        """E5: return only highlight-worthy events for Highlights mode.

        Goals, high-danger saves, big hits, major penalties, fights.
        Used by the viewer to skip the routine play-by-play.
        """
        highlights = []
        for e in getattr(self, 'event_log', []):
            et = str(e.get('type', '')).upper()
            details = e.get('details', {}) or {}
            # Goals are always highlights
            if 'GOAL' in et:
                highlights.append(e)
            # High-danger saves
            elif 'SAVE' in et:
                quality = str(details.get('shot_quality', '')).lower()
                if quality in ('high',):
                    highlights.append(e)
            # Major penalties and fights
            elif 'PENALTY' in et:
                if details.get('minutes', 0) >= 5:
                    highlights.append(e)
            # Big hits
            elif 'HIT' in et:
                if details.get('big', False):
                    highlights.append(e)
        return highlights

    def _maybe_pull_goalies(self):
        """Once-per-tick: trailing teams pull on the fly with OZ possession."""
        for team in (self.home_team, self.away_team):
            if (self._pull_eligible(team)
                    and self.possession_team == team
                    and self._team_in_oz(team)):
                self._pull_goalie(team)

    def _maybe_pull_goalie_for_draw(self, fx):
        """A trailing coach keeps the goalie out for an offensive-zone draw.

        A coach who just burned his timeout to set up the 6-on-5 also pulls
        for the neutral-zone draw if his style allows it -- never for a
        defensive-zone draw.
        """
        for team in (self.home_team, self.away_team):
            if not self._pull_eligible(team):
                continue
            adir = 1 if team is self.home_team else -1
            in_oz = (adir == 1 and fx > 125) or (adir == -1 and fx < 75)
            in_nz = 75 <= fx <= 125
            try:
                from goalie_pull import (
                    timeout_pending_pull as _tpp,
                    pull_style as _pstyle,
                    coach_for as _cfor,
                )
            except Exception:
                _tpp = _pstyle = _cfor = None
            if in_oz:
                if _tpp is not None:
                    _tpp(self, team)  # single-use flag, consumed either way
                self._pull_goalie(team)
                continue
            if in_nz and _tpp is not None:
                if _pstyle(_cfor(self, team))["nz_draw"] and _tpp(self, team):
                    self._pull_goalie(team)

    def _maybe_empty_net_goal(self, team_with_puck):
        """The other team's net is empty and they just turned it over."""
        other = (self.away_team if team_with_puck is self.home_team
                 else self.home_team)
        if other.team_name not in self.goalie_pulled:
            return
        px = self.puck_pos[0] if getattr(self, "puck_pos", None) else 100.0
        adir = 1 if team_with_puck is self.home_team else -1
        deep_off = (adir == 1 and px > 125) or (adir == -1 and px < 75)
        neutral = (adir == 1 and px > 75) or (adir == -1 and px < 125)
        prob = 0.30 if deep_off else (0.10 if neutral else 0.03)
        # Flips multiply with sub-events; EN shot is a per-time hazard.
        if random.random() >= self._sub_hazard(prob):
            return
        skaters = [p for p in self._get_on_ice(team_with_puck)
                   if p.primary_position != PlayerPosition.GOALIE]
        if not skaters:
            return
        # the guy who picked it off fires it down the ice
        scorer = min(skaters,
                     key=lambda p: self._ppos_dist(self._ppos_get(p),
                                                   (px, self.puck_pos[1])))
        # Hockey sense: nobody fires from center ice on camera. If we're
        # not already deep, the scorer skates the puck into the zone first
        # so the visual shows a proper play, not a prayer from distance.
        if not deep_off:
            anx = 189.0 if team_with_puck is self.home_team else 11.0
            adir = 1 if team_with_puck is self.home_team else -1
            self._ppos_place(scorer, anx - 25 * adir, 42.5, jitter=3.0)
            self.possession_player = scorer
            self.possession_team = team_with_puck
            sx, sy = self._ppos_get(scorer)
            self.puck_pos = self._clamp_boards(sx, sy)
            self._emit_skate(force=True)
        self._score_empty_net(
            team_with_puck, other, scorer, [], ShotType.WRIST_SHOT,
            ShotLocation.CREASE,
            10.0 if not deep_off else self._calculate_shot_distance(
                ShotLocation.HIGH_SLOT))

    def _score_empty_net(self, team, other, scorer, assists, shot_type,
                         location, distance):
        """An on-net shot at an empty net: one shot, one EN goal, nothing
        on the pulled goalie's line."""
        self._update_shot_stats(scorer, team, other, 'high', distance,
                                shot_type)
        self.expected_goals[team.team_name] = \
            self.expected_goals.get(team.team_name, 0.0) + 1.0
        self._log_event(
            f"{scorer.full_name} scores into the EMPTY NET!", "GOAL")
        self._handle_goal(team, scorer, assists, shot_type=shot_type,
                          location=location, empty_net=True)
        _en_elapsed = max(0.0, self._period_length - self.clock)
        self.event_log.append({
            'timestamp': _en_elapsed,
            'duration': 1.0,
            'type': 'GOAL_ADVANCED',
            'details': {
                'scorer_id': scorer.id,
                'assist_ids': [p.id for p in assists],
                'goaltender_id': None,
                'goal_type': 'empty_net',
                'expected_goal': 1.0,
                'save_probability': 0.0,
                'shot_quality': 'high',
                'period': self.period,
                'strength': 'EN',
                'time_str': f"{int(_en_elapsed // 60)}:{int(_en_elapsed % 60):02d}",
            }
        })

    def _emit_pbp(self, event_type, **payload):
        """Emit a play-by-play event to registered listeners.

        Event-grain commentary (commentary_micro_events, Item 8):
        every non-skate event is classified by the category table
        (category/priority/delay/subtype) with an original line and
        recorded in the commentary ledger even when nobody is
        listening, so headless sims still accumulate counts and
        priority highlights for reports.  Classification is
        hash-deterministic and never touches the sim RNG.
        """
        if event_type == "skate" and not self.pbp_listeners:
            return
        try:
            clock = max(0, self.clock)
            elapsed = max(0, self._period_length - clock)
        except Exception:
            clock, elapsed = 0, 0
        ev = {
            "type": event_type,
            "period": getattr(self, "period", 1),
            "clock": clock,               # seconds remaining in period (clamped)
            "elapsed": elapsed,            # seconds elapsed in period
            "t": (max(1, getattr(self, "period", 1)) - 1) * 1200 + elapsed,
            "home_score": getattr(self, "home_score", 0),
            "away_score": getattr(self, "away_score", 0),
        }
        ev.update(payload)
        if event_type != "skate":
            try:
                import commentary_micro_events as _cme
                ev.setdefault("home_team",
                              getattr(self.home_team, "team_name", None))
                ev.setdefault("away_team",
                              getattr(self.away_team, "team_name", None))
                _cme.enrich_event(ev)
                _led = getattr(self, "micro_event_ledger", None)
                if _led is None:
                    _led = _cme.MicroEventLedger()
                    self.micro_event_ledger = _led
                _led.record(ev)
            except Exception:
                pass
            if not self.pbp_listeners:
                return
        if getattr(self, "_pbp_buffering", False):
            # Inside a tick: hold for end-of-tick timestamp spreading.
            self._pbp_tick_buffer.append(ev)
            return
        # Defensive: never strand a previous tick's events if a tick died
        # before its spread/flush ran.
        if getattr(self, "_pbp_tick_buffer", None):
            self._flush_pbp_buffer()
        for cb in list(self.pbp_listeners):
            try:
                cb(ev)
            except Exception:
                pass

    def _flush_pbp_buffer(self):
        """Deliver buffered tick events to listeners, in emission order."""
        buf = self._pbp_tick_buffer
        self._pbp_tick_buffer = []
        self._pbp_buffering = False
        for e in buf:
            for cb in list(self.pbp_listeners):
                try:
                    cb(e)
                except Exception:
                    pass

    @staticmethod
    def _pbp_num(value):
        """Best-effort numeric coercion for PBP payloads (quality may be an enum/str)."""
        try:
            return round(float(value), 3)
        except (TypeError, ValueError):
            return str(value) if value is not None else None

    def _spread_tick_timestamps(self, tick_start_clock, time_elapsed,
                                  log_start, elog_start, pbp_start=0):
        """Distribute a tick's elapsed game time across its logged events.

        The tick loop advances the clock once per tick but a tick can log
        several plays (pass -> shot -> save). Without this, every play in
        the tick shares one timestamp and the PBP feed shows bursts like
        five events at "P1 14:13". EHM-style realism: each action consumes
        a slice of the tick's game time, so sequential plays get distinct,
        chronologically ordered stamps. The live visualizer stream
        (buffered during the tick) gets the same treatment, then flushes
        to listeners in emission order.
        """
        import re
        n = len(self.game_log) - log_start
        if n > 0 and time_elapsed > 0:
            for j in range(n):
                ev_clock = max(0.0,
                               tick_start_clock - (j + 1) * time_elapsed / n)
                stamp = (f"[P{self.period} - {int(ev_clock // 60):02d}:"
                         f"{int(ev_clock % 60):02d}]")
                idx = log_start + j
                self.game_log[idx] = re.sub(r'^\[P\d+ - \d{2}:\d{2}\]',
                                            stamp, self.game_log[idx], count=1)
        m = len(self.event_log) - elog_start
        if m > 0 and time_elapsed > 0:
            for j in range(m):
                ev_clock = max(0.0,
                               tick_start_clock - (j + 1) * time_elapsed / m)
                elapsed = max(0.0, self._period_length - ev_clock)
                e = self.event_log[elog_start + j]
                try:
                    e['timestamp'] = elapsed
                    det = e.get('details')
                    if isinstance(det, dict) and 'time_str' in det:
                        det['time_str'] = (f"{int(elapsed // 60)}:"
                                           f"{int(elapsed % 60):02d}")
                except Exception:
                    pass
        # Live visualizer stream: stamp each buffered event with its own
        # slice of the tick (emission order == chronological order), then
        # flush to listeners. Ends the tick's buffering scope even when
        # nothing was buffered.
        try:
            pb = self._pbp_tick_buffer
            k = len(pb) - pbp_start
            if k > 0 and time_elapsed > 0:
                for j in range(k):
                    ev_clock = max(0.0, tick_start_clock
                                   - (j + 1) * time_elapsed / k)
                    el = max(0.0, self._period_length - ev_clock)
                    e = pb[pbp_start + j]
                    try:
                        e["clock"] = ev_clock
                        e["elapsed"] = el
                        e["t"] = ((max(1, self.period) - 1) * 1200 + el)
                    except Exception:
                        pass
        finally:
            self._flush_pbp_buffer()

    def _log_event(self, message, event_type="INFO"):
        """Adds an event to the game log with a timestamp."""
        minutes = self.clock // 60
        seconds = self.clock % 60
        timestamp = f"P{self.period} - {minutes:02d}:{seconds:02d}"
        self.game_log.append(f"[{timestamp}] [{event_type}] {message}")

    def get_advanced_team_stats(self, team_name):
        """Get advanced statistics for a team from this game (Stages 1, 2, 3 & 4)."""
        stats = self.team_stats.get(team_name, {})
        
        # Stage 1: Calculate derived stats
        corsi_for = stats.get('corsi_for', 0)
        corsi_against = stats.get('corsi_against', 0)
        corsi_total = corsi_for + corsi_against
        
        corsi_percentage = (corsi_for / corsi_total * 100) if corsi_total > 0 else 0
        
        shots_on_goal = stats.get('shots_on_goal', 0)
        shooting_percentage = (self._get_team_goals(team_name) / shots_on_goal * 100) if shots_on_goal > 0 else 0
        
        # Stage 2: Zone and possession stats
        zone_time_off = stats.get('zone_time_offensive', 0)
        zone_time_def = stats.get('zone_time_defensive', 0)
        total_zone_time = zone_time_off + zone_time_def
        
        zone_time_percentage = (zone_time_off / total_zone_time * 100) if total_zone_time > 0 else 0
        
        zone_entries = stats.get('zone_entries', 0)
        controlled_entries = stats.get('controlled_entries', 0)
        controlled_entry_percentage = (controlled_entries / zone_entries * 100) if zone_entries > 0 else 0
        
        # Stage 3: Special teams stats
        faceoffs_won = stats.get('faceoffs_won', 0)
        faceoffs_lost = stats.get('faceoffs_lost', 0)
        total_faceoffs = faceoffs_won + faceoffs_lost
        faceoff_win_percentage = (faceoffs_won / total_faceoffs * 100) if total_faceoffs > 0 else 0
        
        pp_opportunities = stats.get('power_play_opportunities', 0)
        pp_goals = stats.get('power_play_goals', 0)
        power_play_percentage = (pp_goals / pp_opportunities * 100) if pp_opportunities > 0 else 0
        
        pk_opportunities = stats.get('penalty_kill_opportunities', 0)
        pk_goals_against = stats.get('penalty_kill_goals_against', 0)
        penalty_kill_percentage = ((pk_opportunities - pk_goals_against) / pk_opportunities * 100) if pk_opportunities > 0 else 0
        
        return {
            # Stage 1 stats
            'shots_on_goal': shots_on_goal,
            'shot_attempts': stats.get('shot_attempts', 0),
            'blocked_shots': stats.get('blocked_shots', 0),
            'shots_blocked': stats.get('shots_blocked', 0),
            'high_danger_chances': stats.get('high_danger_chances', 0),
            'corsi_for': corsi_for,
            'corsi_against': corsi_against,
            'corsi_percentage': round(corsi_percentage, 1),
            'shooting_percentage': round(shooting_percentage, 1),
            # Stage 2 stats
            'zone_time_offensive': round(zone_time_off, 1),
            'zone_time_defensive': round(zone_time_def, 1),
            'zone_time_percentage': round(zone_time_percentage, 1),
            'zone_entries': zone_entries,
            'zone_exits': stats.get('zone_exits', 0),
            'controlled_entries': controlled_entries,
            'controlled_entry_percentage': round(controlled_entry_percentage, 1),
            'dump_ins': stats.get('dump_ins', 0),
            'possession_time': round(stats.get('possession_time', 0), 1),
            'puck_battles_won': stats.get('puck_battles_won', 0),
            'puck_battles_lost': stats.get('puck_battles_lost', 0),
            # Stage 3 stats
            'faceoffs_won': faceoffs_won,
            'faceoffs_lost': faceoffs_lost,
            'faceoff_win_percentage': round(faceoff_win_percentage, 1),
            'power_play_opportunities': pp_opportunities,
            'power_play_goals': pp_goals,
            'power_play_percentage': round(power_play_percentage, 1),
            'penalty_kill_opportunities': pk_opportunities,
            'penalty_kill_goals_against': pk_goals_against,
            'penalty_kill_percentage': round(penalty_kill_percentage, 1),
            'short_handed_goals': stats.get('short_handed_goals', 0),
            'power_play_shots': stats.get('power_play_shots', 0),
            'penalty_kill_shots_against': stats.get('penalty_kill_shots_against', 0),
            # Stage 4 stats
            'hits': stats.get('hits', 0),
            'hits_against': stats.get('hits_against', 0),
            'takeaways': stats.get('takeaways', 0),
            'giveaways': stats.get('giveaways', 0),
            'turnovers_forced': stats.get('turnovers_forced', 0),
            'turnovers_committed': stats.get('turnovers_committed', 0),
            'blocked_shots_by_team': stats.get('blocked_shots_by_team', 0),
            'shots_blocked_against_team': stats.get('shots_blocked_against_team', 0),
            'checking_effectiveness': round((stats.get('hits', 0) / max(stats.get('hits', 0) + stats.get('takeaways', 0), 1) * 100), 1),
            'physical_penalties': stats.get('physical_penalties', 0),
            'defensive_zone_time': round(stats.get('defensive_zone_time', 0), 1)
        }

    def get_advanced_player_stats(self, player_id):
        """Get advanced statistics for a player from this game (Stages 1, 2, 3 & 4)."""
        stats = self.game_stats.get(player_id, {})
        
        # Stage 1: Basic calculations
        shots_on_goal = stats.get('shots_on_goal', 0)
        shot_attempts = stats.get('shot_attempts', 0)
        
        shooting_percentage = (stats.get('g', 0) / shots_on_goal * 100) if shots_on_goal > 0 else 0
        avg_shot_distance = (stats.get('shot_distance_total', 0) / shots_on_goal) if shots_on_goal > 0 else 0
        
        corsi_for = stats.get('corsi_for', 0)
        corsi_against = stats.get('corsi_against', 0)
        corsi_total = corsi_for + corsi_against
        corsi_percentage = (corsi_for / corsi_total * 100) if corsi_total > 0 else 0
        
        # Stage 2: Zone and possession calculations
        zone_entries = stats.get('zone_entries', 0)
        controlled_entries = stats.get('controlled_zone_entries', 0)
        controlled_entry_rate = (controlled_entries / zone_entries * 100) if zone_entries > 0 else 0
        
        puck_battles_won = stats.get('puck_battles_won', 0)
        puck_battles_lost = stats.get('puck_battles_lost', 0)
        puck_battle_total = puck_battles_won + puck_battles_lost
        puck_battle_win_rate = (puck_battles_won / puck_battle_total * 100) if puck_battle_total > 0 else 0
        
        # Stage 3: Faceoff and special teams calculations
        faceoffs_taken = stats.get('faceoffs_taken', 0)
        faceoffs_won = stats.get('faceoffs_won', 0)
        faceoff_win_percentage = (faceoffs_won / faceoffs_taken * 100) if faceoffs_taken > 0 else 0
        
        pp_goals = stats.get('power_play_goals', 0)
        pp_assists = stats.get('power_play_assists', 0)
        pp_points = pp_goals + pp_assists
        
        return {
            # Stage 1 stats
            'goals': stats.get('g', 0),
            'assists': stats.get('a', 0),
            'shots_on_goal': shots_on_goal,
            'shot_attempts': shot_attempts,
            'blocked_shots': stats.get('blocked_shots', 0),
            'missed_shots': stats.get('missed_shots', 0),
            'shots_blocked': stats.get('shots_blocked', 0),
            'high_danger_shots': stats.get('high_danger_shots', 0),
            'medium_danger_shots': stats.get('medium_danger_shots', 0),
            'low_danger_shots': stats.get('low_danger_shots', 0),
            'rebounds_created': stats.get('rebounds_created', 0),
            'rebounds_scored': stats.get('rebounds_scored', 0),
            'corsi_for': corsi_for,
            'corsi_against': corsi_against,
            'corsi_percentage': round(corsi_percentage, 1),
            'shooting_percentage': round(shooting_percentage, 1),
            'avg_shot_distance': round(avg_shot_distance, 1),
            # Stage 2 stats
            'zone_entries': zone_entries,
            'zone_exits': stats.get('zone_exits', 0),
            'controlled_zone_entries': controlled_entries,
            'controlled_entry_rate': round(controlled_entry_rate, 1),
            'dump_ins': stats.get('dump_ins', 0),
            'zone_time_offensive': round(stats.get('zone_time_offensive', 0), 1),
            'zone_time_defensive': round(stats.get('zone_time_defensive', 0), 1),
            'zone_starts_offensive': stats.get('zone_starts_offensive', 0),
            'zone_starts_defensive': stats.get('zone_starts_defensive', 0),
            'possession_time': round(stats.get('possession_time', 0), 1),
            'possession_gains': stats.get('possession_gains', 0),
            'possession_losses': stats.get('possession_losses', 0),
            'puck_battles_won': puck_battles_won,
            'puck_battles_lost': puck_battles_lost,
            'puck_battle_win_rate': round(puck_battle_win_rate, 1),
            # Stage 3 stats
            'faceoffs_taken': faceoffs_taken,
            'faceoffs_won': faceoffs_won,
            'faceoffs_lost': stats.get('faceoffs_lost', 0),
            'faceoff_win_percentage': round(faceoff_win_percentage, 1),
            'faceoffs_neutral_zone': stats.get('faceoffs_neutral_zone', 0),
            'faceoffs_offensive_zone': stats.get('faceoffs_offensive_zone', 0),
            'faceoffs_defensive_zone': stats.get('faceoffs_defensive_zone', 0),
            'power_play_goals': pp_goals,
            'power_play_assists': pp_assists,
            'power_play_points': pp_points,
            'power_play_shots': stats.get('power_play_shots', 0),
            'penalty_kill_goals': stats.get('penalty_kill_goals', 0),
            'penalty_kill_assists': stats.get('penalty_kill_assists', 0),
            'short_handed_goals': stats.get('short_handed_goals', 0),
            'power_play_time': round(stats.get('power_play_time', 0) / 60, 1),  # Convert to minutes
            'penalty_kill_time': round(stats.get('penalty_kill_time', 0) / 60, 1),  # Convert to minutes
            # Stage 4 stats
            'hits': stats.get('hits', 0),
            'hits_taken': stats.get('hits_taken', 0),
            'takeaways': stats.get('takeaways', 0),
            'giveaways': stats.get('giveaways', 0),
            'blocked_shots_by': stats.get('blocked_shots_by', 0),
            'shots_blocked_against': stats.get('shots_blocked_against', 0),
            'checks': stats.get('checks', 0),
            'defensive_plays': stats.get('defensive_plays', 0),
            'turnovers_forced': stats.get('turnovers_forced', 0),
            'turnovers_committed': stats.get('turnovers_committed', 0),
            'physical_penalties': stats.get('physical_penalties', 0),
            'plus_minus_physical': stats.get('hits', 0) - stats.get('hits_taken', 0),
            'takeaway_giveaway_ratio': round(stats.get('takeaways', 0) / max(stats.get('giveaways', 1), 1), 2)
        }

    def _get_team_goals(self, team_name):
        """Helper to get total goals for a team."""
        if team_name == self.home_team.team_name:
            return self.home_score
        elif team_name == self.away_team.team_name:
            return self.away_score
        return 0

    def get_state(self, step):
        """
        Returns a dict with player positions, puck position, and events for the given step.
        This is a stub for integration with GAME_VIEWER.
        """
        # For now, just return dummy positions and events based on current score and period
        # You can expand this to track actual positions and puck movement if desired
        home_players = [
            {'x': 20 + step % 60, 'y': 20, 'number': p.jersey_number, 'team': 'home'}
            for p in self.home_team.roster[:6]
        ]
        away_players = [
            {'x': 80 - step % 60, 'y': 30, 'number': p.jersey_number, 'team': 'away'}
            for p in self.away_team.roster[:6]
        ]
        puck = {'x': 50 + (step % 20), 'y': 25}
        # Show a goal event if score changes
        events = []
        if step == 50:
            events.append(f"Goal by {self.home_team.roster[0].full_name}!")
        if step == 100:
            events.append(f"Penalty to {self.away_team.roster[0].full_name}")
        if step == 150:
            events.append(f"Shot by {self.home_team.roster[1].full_name}")
        return {
            'players': home_players + away_players,
            'puck': puck,
            'events': events
        }

    # ===== STAGE 4: PHYSICAL PLAY & DEFENSIVE SYSTEMS =====
    
    def _maybe_throw_hit(self, hitting_team, carrier_team, puck_carrier, base_chance):
        """Optional body check by the hitting team on the puck carrier.

        Shared by the neutral zone, breakouts, dump-in races, puck battles
        and offensive-zone cycles so hit totals land near NHL rates (~40-50
        combined per game) instead of only coming from one rare event.

        Returns the outcome the caller should return immediately when the
        hit causes a turnover, else None. (A drawn penalty is whistled
        inside and play continues from the resulting faceoff.)
        """
        hit_chance = base_chance * self.physical_intensity * 0.57  # followup: 30->~22 hits/tg NHL
        try:
            # Installed systems (tactics.py): heavy teams finish checks,
            # skill teams angle off. Normalized, so the league average is
            # untouched -- only the identity moves.
            import tactics as _tx
            _phys = self._tactics(hitting_team)["physical"]
            hit_chance *= max(0.8, min(1.3, _phys))
        except Exception:
            pass
        try:
            # Enforcer deterrence: carriers skate freer with a tough guy
            # on the ice alongside them.
            mates = [p for p in self._get_on_ice(carrier_team)
                     if p.primary_position != PlayerPosition.GOALIE]
            if any(self._arch(p) == "Enforcer" for p in mates):
                hit_chance *= 0.55
        except Exception:
            pass
        try:
            _hitters = [p for p in self._get_on_ice(hitting_team)
                        if p.primary_position != PlayerPosition.GOALIE]
            if _hitters:
                # /1.095: league-mean unit hit tendency ~1.20, sqrt
                # normalized so identity moves share, not the level.
                hit_chance *= (sum(self._tendency(p, "hit")
                                   for p in _hitters)
                               / len(_hitters)) ** 0.5 / 1.095
        except Exception:
            pass
        # Per-time hazard: touches multiply with sub-events, hits
        # (and hit-path penalties/injuries) per game must not.
        if random.random() >= self._sub_hazard(hit_chance):
            return None
        defending_skaters = [p for p in self._get_on_ice(hitting_team)
                             if p.primary_position != PlayerPosition.GOALIE]
        if not defending_skaters or puck_carrier is None:
            return None
        # Archetype tendency: the hitter is usually a power forward,
        # enforcer, grinder or physical defenseman - not a sniper.
        # Proximity: it's F1 (nearest to the puck), not someone across
        # the ice.
        potential_hitter = self._weighted_skater_choice(
            defending_skaters, "hit",
            near=self._ppos_get(puck_carrier) if puck_carrier else None)
        if potential_hitter is None:
            return None
        hit_type = _physicality.choose_hit_type(
            potential_hitter, puck_carrier, sim=self) or HitType.BODY_CHECK
        hit_result = self._attempt_hit(potential_hitter, puck_carrier, hit_type)
        if hit_result == HitResult.TURNOVER_CAUSED:
            return self._resolve_turnover(puck_carrier, potential_hitter, TurnoverType.FORCED_ERROR)
        elif hit_result == HitResult.PENALTY_DRAWN:
            self._resolve_penalty(potential_hitter, hitting_team,
                                  victim=puck_carrier)
        return None

    def _attempt_hit(self, hitting_player, target_player, hit_type=HitType.BODY_CHECK):
        """
        Stage 4: Simulate a hitting attempt with detailed mechanics.
        """
        # Base success rate depends on player attributes
        # Shared hitting model: attribute composite primary, bounded
        # size modifier; avoidance blends speed/agility/anticipation
        # with target resistance (balance/strength/size).
        try:
            import hitting_model as _hm
            hit_skill = _hm.hitting_rating(hitting_player)
            target_avoidance = 0.6 * (target_player.speed + target_player.agility + target_player.anticipation) / 3 \
                + 0.4 * _hm.resistance_rating(target_player)
        except Exception:
            hit_skill = (hitting_player.checking + hitting_player.aggressiveness + hitting_player.determination) / 3
            target_avoidance = (target_player.speed + target_player.agility + target_player.anticipation) / 3

        # OOP: a forward skating defense (or vice versa) checks and
        # evades at his familiarity rate, not his natural one.
        try:
            _ht = self._get_player_team(hitting_player)
            if _ht is not None:
                hit_skill *= self._familiarity_factor(hitting_player, _ht)
            _tt = self._get_player_team(target_player)
            if _tt is not None:
                target_avoidance *= self._familiarity_factor(
                    target_player, _tt)
        except Exception:
            pass
        # Trait: Big Hitter throws harder, more effective checks
        hit_skill *= self._trait(hitting_player, "hit_force_mult")

        # Trait: Enforcer aura - teammates hit harder when enforcer is on ice
        try:
            hitting_team = self._get_player_team(hitting_player)
            if hitting_team is None:
                raise ValueError("skip: hitting team unresolvable")
            on_ice = self._on_ice_skaters(hitting_team)
            for teammate in on_ice:
                if teammate.id != hitting_player.id:
                    aura = self._trait(teammate, "team_toughness_aura", 0.0)
                    if aura:
                        hit_skill *= (1.0 + aura)
                        break  # Only one enforcer aura applies
        except Exception:
            pass
        
        # Hit type modifiers
        type_modifier = {
            HitType.BODY_CHECK: 1.0,
            HitType.POKE_CHECK: 1.2,
            HitType.STICK_CHECK: 1.1,
            HitType.BOARD_CHECK: 0.9,
            HitType.CLEAN_HIT: 0.8,
            HitType.CHARGING: 0.7,
            HitType.BOARDING: 0.6
        }.get(hit_type, 1.0)
        
        # Calculate success probability
        base_success = (hit_skill / (hit_skill + target_avoidance)) * type_modifier
        success_chance = max(0.1, min(0.9, base_success))
        
        # Physical intensity affects hit frequency
        success_chance *= self.physical_intensity
        success_chance *= _ce.hit_factor(
            self, hitting_player, target_player,
            self._get_player_team(hitting_player),
            self._get_player_team(target_player))
        
        hit_successful = random.random() < success_chance
        
        # -- Impact tier (additive): tired / normal / big hit, from
        # personnel, fatigue and coaching. A coach's "play harder"
        # instruction shifts the distribution up (capped).
        hit_impact = 1  # NORMAL
        try:
            import impact_system as _imp
            _hteam = self._get_player_team(hitting_player)
            _hctx = _imp.build_context(self, hitting_player, _hteam)
            hit_impact = _imp.classify_hit_impact(hitting_player, target_player, _hctx)
        except Exception:
            hit_impact = 1
        hit_impact = _physicality.stevens_impact_bump(
            self, hitting_player, hit_impact)
        _physicality.set_last_hit_context(
            self, _physicality.build_hit_context(
                hitting_player, target_player, hit_type, hit_impact,
                sim=self))

        try:
            from momentum import observe as _mom_observe5
            if hit_successful and hit_impact == 2:
                _mom_observe5(self, "big_hit", _hteam)
        except Exception:
            pass
        if hit_successful:
            result = self._resolve_hit_result(hitting_player, target_player, hit_type,
                                              impact=hit_impact)
            self._record_hit_stats(hitting_player, target_player, hit_type, result,
                                   impact=hit_impact)
            return result
        else:
            self._record_hit_stats(hitting_player, target_player, hit_type, HitResult.MISSED,
                                   impact=hit_impact)
            return HitResult.MISSED

    def _resolve_hit_result(self, hitting_player, target_player, hit_type, impact=1):
        """
        Stage 4: Determine the outcome of a successful hit.

        `impact` (0 tired / 1 normal / 2 big) scales the existing result
        weights on top of the hit-type logic below -- big hits force more
        turnovers and carry more injury risk, tired ones less.
        """
        # Installed systems: the hitting side's forecheck pressure turns
        # more hits into turnovers; its discipline decides how often the
        # big hit draws a penalty instead. HIT_INJURY_PROB_SCALE below
        # brings the injury weight down to the NHL rate.
        _hpress = _hdisc = 1.0
        try:
            _htx = self._tactics(
                self._get_player_team(hitting_player))
            _hpress = _htx.get("pressure", 1.0)
            _hdisc = max(0.5, min(1.5,
                                  2.0 - _htx.get("discipline", 1.0)))
        except Exception:
            pass
        results = [
            (HitResult.SUCCESSFUL, 0.6),
            (HitResult.TURNOVER_CAUSED, 0.25 * _hpress),
            (HitResult.PENALTY_DRAWN, 0.1 * _hdisc),
            (HitResult.INJURY_CAUSED, 0.05)
        ]

        # Trait: Iron Man recipients are harder to injure (0.75x chance).
        try:
            iron_mult = self._trait(target_player, "injury_chance_mult", 1.0)
            if iron_mult != 1.0:
                results = [
                    (r, p * iron_mult if r == HitResult.INJURY_CAUSED else p)
                    for r, p in results
                ]
        except Exception:
            pass        
        # Adjust probabilities based on hit type
        if hit_type in [HitType.CHARGING, HitType.BOARDING]:
            # Dirty hits more likely to cause penalties/injuries
            results = [
                (HitResult.SUCCESSFUL, 0.3),
                (HitResult.TURNOVER_CAUSED, 0.2),
                (HitResult.PENALTY_DRAWN, 0.4),
                (HitResult.INJURY_CAUSED, 0.1)
            ]
        elif hit_type in [HitType.POKE_CHECK, HitType.STICK_CHECK]:
            # Skill-based hits more likely to cause turnovers
            results = [
                (HitResult.SUCCESSFUL, 0.4),
                (HitResult.TURNOVER_CAUSED, 0.5),
                (HitResult.PENALTY_DRAWN, 0.05),
                (HitResult.INJURY_CAUSED, 0.05)
            ]

        # Trait: Big Hitter's heavy hits carry a slightly higher injury risk
        # for the recipient (subtle: +3% flat, not game-breaking).
        try:
            injury_bonus = self._trait(hitting_player, "big_hit_injury_bonus", 0.0)
        except Exception:
            injury_bonus = 0.0
        if injury_bonus:
            results = [
                (r, p + injury_bonus if r == HitResult.INJURY_CAUSED else p)
                for r, p in results
            ]

        # Hit-injury conversion scale (injury_data.HIT_INJURY_PROB_SCALE):
        # the constant existed but was never applied, and the tactics
        # branch above tripled the base injury weight, so hit injuries
        # ran 0.31/team-game -- the ENTIRE NHL injury load through the
        # hit path alone, at 2.6 games mean (SIM TRUTH lane). Scaling
        # here lands the hit path near its 0.09/team-game mechanism
        # share; the general roll in run() carries the rest.
        try:
            from injury_data import HIT_INJURY_PROB_SCALE as _hips
            results = [
                (r, p * _hips if r == HitResult.INJURY_CAUSED else p)
                for r, p in results
            ]
        except Exception:
            pass
        # Select result based on probabilities
        # -- Impact scaling (additive): applied AFTER the hit-type and
        # trait logic above, so all existing tuning is preserved.
        try:
            import impact_system as _imp
            _heff = _imp.hit_effects(impact)
            results = [
                (r, p * _heff["turnover_mult"] if r == HitResult.TURNOVER_CAUSED
                 else p * _heff["injury_mult"] if r == HitResult.INJURY_CAUSED
                 else p * _heff["penalty_mult"] if r == HitResult.PENALTY_DRAWN
                 else p)
                for r, p in results
            ]
        except Exception:
            pass
        rand = random.random()
        cumulative = 0
        for result, prob in results:
            cumulative += prob
            if rand < cumulative:
                return result
        
        return HitResult.SUCCESSFUL

    def _record_hit_stats(self, hitting_player, target_player, hit_type, result, impact=1):
        """
        Stage 4: Record hitting statistics and update tracking.
        """
        hitting_team = self._get_player_team(hitting_player)
        target_team = self._get_player_team(target_player)
        impact_name = {0: "tired", 1: "normal", 2: "big"}[impact] \
            if impact in (0, 1, 2) else "normal"

        # -- Impact consequences (additive): big hits raise the
        # temperature and can swing momentum at the right moment.
        try:
            import impact_system as _imp
            _heff = _imp.hit_effects(impact)
            if _heff["heat"]:
                self._live_heat = min(40.0, self._live_heat + _heff["heat"])
            if impact == 2 and _heff["momentum"] and hitting_team is not None:
                _hctx = _imp.build_context(self, hitting_player, hitting_team)
                if _imp.story_worthy(impact, hitting_player, _hctx):
                    _imp.nudge_momentum(self, hitting_team, _heff["momentum"])
        except Exception:
            pass
        
        # Update individual stats
        if hitting_player.id in self.game_stats:
            self.game_stats[hitting_player.id]['hits'] += 1
            if hit_type in [HitType.CHARGING, HitType.BOARDING] and result == HitResult.PENALTY_DRAWN:
                self.game_stats[hitting_player.id]['physical_penalties'] += 1
        
        if target_player.id in self.game_stats:
            self.game_stats[target_player.id]['hits_taken'] += 1
        
        # Update team stats (team may be None if player truly on neither
        # roster; skip team update then, individual stats already recorded)
        hitting_team_name = hitting_team.team_name if hitting_team else None
        target_team_name = target_team.team_name if target_team else None
        
        if hitting_team_name in self.team_stats:
            self.team_stats[hitting_team_name]['hits'] += 1
            if result == HitResult.PENALTY_DRAWN:
                self.team_stats[hitting_team_name]['physical_penalties'] += 1
        
        if target_team_name in self.team_stats:
            self.team_stats[target_team_name]['hits_against'] += 1
        
        # Update global tracking
        if result == HitResult.SUCCESSFUL:
            self.hit_tracking['successful_hits'] += 1
        elif result == HitResult.MISSED:
            self.hit_tracking['missed_hits'] += 1
        elif result == HitResult.PENALTY_DRAWN:
            self.hit_tracking['penalties_from_hits'] += 1
        
        # Log significant hits
        if result in [HitResult.TURNOVER_CAUSED, HitResult.PENALTY_DRAWN, HitResult.INJURY_CAUSED]:
            self._log_event(f"{hit_type.value.title()} by {hitting_player.full_name} on {target_player.full_name} - {result.value}", "HIT")
            self._emit_pbp("hit",
                           hitting_player=hitting_player,
                           target_player=target_player,
                           hit_type=hit_type.value,
                           result=result.value,
                           impact=impact_name,
                           magnitude=_hit_magnitude(hitting_player, target_player))
        elif result == HitResult.SUCCESSFUL:
            # Routine contact is still hockey: rub-outs along the wall and
            # finishes on the forecheck happen all game. Emit it so the
            # broadcast shows the physical play instead of hiding it.
            self._emit_pbp("hit",
                           hitting_player=hitting_player,
                           target_player=target_player,
                           hit_type=hit_type.value,
                           result=result.value,
                           impact=impact_name,
                           magnitude=_hit_magnitude(hitting_player, target_player))

        # -- Bad blood (additive): a hit that injures an opponent is real --
        # the victim misses games, and both clubs remember who did it. The
        # rivalry log carries it into future in-game tension meters; the
        # narrative-ledger bridge carries it into headlines and series
        # storylines. Nothing else about the hit changes.
        if result == HitResult.INJURY_CAUSED and injury_data.injuries_on():
            self._apply_hit_injury(target_player, hitting_player,
                                   hitting_team, target_team,
                                   hit_type, impact)
            _physicality.maybe_open_receipt(
                self, hitting_player, target_player, hit_type, impact)
        _physicality.mark_stevens(self, hitting_player, hit_type, impact)

    def _apply_hit_injury(self, victim, hitter, hitting_team, target_team,
                          hit_type, impact):
        """Sideline the victim of an injury-causing hit and log the feud.

        Games missed scale with the hit: dirty hits (charging/boarding)
        cost weeks, big-impact hits cost days, routine ones cost a game or
        two. Uses the same injury attributes as the quick sim
        (is_injured / injury_type / games_remaining_injured / last_injury /
        injured_today) so lineups, the AHL confidence pass, and recovery
        all treat it identically.
        """
        injury_type = ""
        try:
            dirty = hit_type in (HitType.CHARGING, HitType.BOARDING)
            big = impact == 2
            if dirty:
                lo, hi = 4, 10
            elif big:
                lo, hi = 2, 6
            else:
                lo, hi = 1, 4
            games_missed = random.randint(lo, hi)
            if games_missed >= 8:
                injury_type = random.choice(
                    ['Separated shoulder', 'Concussion', 'Broken jaw'])
            elif games_missed >= 4:
                injury_type = random.choice(
                    ['Sprained knee', 'Shoulder strain', 'High ankle sprain'])
            else:
                injury_type = random.choice(
                    ['Bruised ribs', 'Charley horse', 'Cut needing stitches'])
            victim.is_injured = True
            victim.injury_type = injury_type
            victim.games_remaining_injured = games_missed
            victim.last_injury = injury_type
            victim.injured_today = True
            self._on_ice_cache = {}    # he is off the ice now
            try:
                self._log_event(
                    f"{victim.full_name} injured ({injury_type}, "
                    f"~{games_missed} games) on the {hit_type.value} by "
                    f"{hitter.full_name}", "INJURY")
            except Exception:
                pass
        except Exception:
            pass
        # Both clubs remember, and a serious one is personal between the
        # two men. The same rule quick sim and Watch use.
        try:
            _physicality.remember_injury(
                self, hitter, victim, games_missed,
                f"{getattr(hitter, 'full_name', 'An opponent')} injured "
                f"{getattr(victim, 'full_name', 'a player')}"
                + (f" ({injury_type})" if injury_type else "")
                + f" with a {hit_type.value} hit")
        except Exception:
            pass

    def _resolve_turnover(self, player_losing_puck, player_gaining_puck, turnover_type):
        """
        Stage 4: Handle detailed turnover tracking and resolution.
        """
        # Register both participants: they were selected for this event,
        # so they must have stat entries and resolvable teams.
        self._ensure_player_registered(player_losing_puck)
        self._ensure_player_registered(player_gaining_puck)
        losing_team = self._get_player_team(player_losing_puck)
        gaining_team = self._get_player_team(player_gaining_puck)

        # Record turnover stats
        if True:  # both players now guaranteed registered above
            if turnover_type in [TurnoverType.GIVEAWAY, TurnoverType.UNFORCED_ERROR]:
                # Trait: Playmakers commit fewer giveaways (10% reduction)
                try:
                    reduction = self._trait(player_losing_puck, "giveaway_reduction", 0.0)
                    if reduction and random.random() < reduction:
                        # Playmaker protects the puck - no giveaway recorded
                        pass
                    else:
                        self.game_stats[player_losing_puck.id]['giveaways'] += 1
                        self.game_stats[player_losing_puck.id]['turnovers_committed'] += 1
                except Exception:
                    self.game_stats[player_losing_puck.id]['giveaways'] += 1
                    self.game_stats[player_losing_puck.id]['turnovers_committed'] += 1
        
        if True:  # guaranteed registered above
            if turnover_type in [TurnoverType.TAKEAWAY, TurnoverType.FORCED_ERROR, TurnoverType.STRIP, TurnoverType.INTERCEPTION]:
                self.game_stats[player_gaining_puck.id]['takeaways'] += 1
                self.game_stats[player_gaining_puck.id]['turnovers_forced'] += 1
                self.game_stats[player_gaining_puck.id]['defensive_plays'] += 1
        
        # Update team stats (team may be None only if the player is truly
        # on neither roster even by id -- skip team stats then, but never
        # crash; possession still transfers to the gaining player object)
        losing_team_name = losing_team.team_name if losing_team else None
        gaining_team_name = gaining_team.team_name if gaining_team else None

        if losing_team_name in self.team_stats:
            if turnover_type in [TurnoverType.GIVEAWAY, TurnoverType.UNFORCED_ERROR]:
                self.team_stats[losing_team_name]['giveaways'] += 1
                self.team_stats[losing_team_name]['turnovers_committed'] += 1
        
        if gaining_team_name in self.team_stats:
            if turnover_type in [TurnoverType.TAKEAWAY, TurnoverType.FORCED_ERROR, TurnoverType.STRIP, TurnoverType.INTERCEPTION]:
                self.team_stats[gaining_team_name]['takeaways'] += 1
                self.team_stats[gaining_team_name]['turnovers_forced'] += 1
        
        # Change possession (fall back to opponent of losing team if
        # gaining team unresolvable, else keep current possession)
        if gaining_team is not None:
            self.possession_team = gaining_team
        elif losing_team is not None:
            self.possession_team = (self.away_team if losing_team is self.home_team
                                   else self.home_team)
        self.possession_player = player_gaining_puck

        # Positional: puck jumps to the thief, teams transition
        # Use possession_team (guaranteed set above) not gaining_team
        # (which may be None if the interceptor's team was unresolvable)
        self._ppos_ensure()
        self.puck_pos = self._ppos_get(player_gaining_puck)[:]
        self._shape_positions(self.possession_team, self.puck_pos)
        self._emit_skate()

        # Zone state follows the new attacking team (see _refresh_zone_state)
        self._refresh_zone_state(self.possession_team)

        # Log event
        self._log_event(f"{turnover_type.value.title()}: {player_gaining_puck.full_name} strips puck from {player_losing_puck.full_name}", "TURNOVER")

        return gaining_team

    def _attempt_defensive_play(self, defending_player, attacking_player, action_type):
        """
        Stage 4: Simulate defensive actions like stick lifts, interceptions, etc.
        """
        # Base success rate depends on defensive attributes
        try:
            from mesh_system import defensive_positioning as _def_pos2
            _dp = _def_pos2(defending_player)
        except Exception:
            _dp = getattr(defending_player, "positioning", 50)
        defensive_skill = (defending_player.checking + defending_player.anticipation + _dp) / 3
        offensive_skill = (attacking_player.puck_handling + attacking_player.vision + attacking_player.composure) / 3
        
        # Action type modifiers
        action_modifier = {
            DefensiveAction.STICK_LIFT: 1.1,
            DefensiveAction.BODY_POSITION: 1.0,
            DefensiveAction.ACTIVE_STICK: 1.2,
            DefensiveAction.SHOT_BLOCK: 0.8,
            DefensiveAction.PASS_INTERCEPTION: 0.9,
            DefensiveAction.FORECHECKING: 1.0,
            DefensiveAction.BACKCHECKING: 0.9
        }.get(action_type, 1.0)
        
        # Defensive pressure affects success
        success_rate = (defensive_skill / (defensive_skill + offensive_skill)) * action_modifier * self.defensive_pressure
        success_rate = max(0.1, min(0.8, success_rate))
        
        if random.random() < success_rate:
            self._record_defensive_success(defending_player, action_type)
            return True
        else:
            return False

    def _record_defensive_success(self, defending_player, action_type):
        """
        Stage 4: Record successful defensive plays.
        """
        if defending_player.id in self.game_stats:
            self.game_stats[defending_player.id]['defensive_plays'] += 1
            
            if action_type == DefensiveAction.SHOT_BLOCK:
                self.game_stats[defending_player.id]['blocked_shots_by'] += 1
        
        # Update team defensive stats
        self._ensure_player_registered(defending_player)
        defending_team = self._get_player_team(defending_player)
        if defending_team is None:
            # Player truly not on either roster; player stats above are
            # recorded, so just skip the team-level update.
            return
        team_name = defending_team.team_name
        
        if team_name in self.team_stats:
            if action_type == DefensiveAction.SHOT_BLOCK:
                self.team_stats[team_name]['blocked_shots_by_team'] += 1

    def _apply_defensive_system(self, defending_team, system_type):
        """
        Stage 4: Apply team defensive system modifiers.
        """
        if system_type == DefensiveSystem.AGGRESSIVE_FORECHECK:
            self.defensive_pressure = 1.3
            self.physical_intensity = 1.2
        elif system_type == DefensiveSystem.DEFENSIVE_SHELL:
            self.defensive_pressure = 0.8
            self.physical_intensity = 0.9
        elif system_type == DefensiveSystem.NEUTRAL_ZONE_TRAP:
            self.defensive_pressure = 1.1
            self.physical_intensity = 1.0
        elif system_type == DefensiveSystem.ZONE_COVERAGE:
            self.defensive_pressure = 1.0
            self.physical_intensity = 1.0
        elif system_type == DefensiveSystem.MAN_TO_MAN:
            self.defensive_pressure = 1.1
            self.physical_intensity = 1.1
        else:  # HYBRID
            self.defensive_pressure = 1.05
            self.physical_intensity = 1.05
        
        self.current_defensive_system = system_type

    def _get_player_team(self, player):
        """Helper method to determine which team a player belongs to."""
        # Compare by id, not object identity: the sim may hold a different
        # object instance than the roster list (e.g. after serialization).
        pid = player.id
        for p in self.home_team.roster:
            if p.id == pid:
                return self.home_team
        for p in self.away_team.roster:
            if p.id == pid:
                return self.away_team
        return None

    def _ensure_player_registered(self, player):
        """Register a player in game_stats if not already present.

        Players selected for sim events (faceoffs, shot blocks, turnovers)
        must have a game_stats entry. If the player wasn't on either roster
        at game start, create their entry on demand from the template
        rather than crashing on the missing key.
        """
        if player.id not in self.game_stats:
            import copy as _copy
            entry = _copy.deepcopy(self._game_stat_template)
            entry['player'] = player
            self.game_stats[player.id] = entry

    # ===== STAGE 5: GOALTENDING EXCELLENCE =====
    
    def _calculate_expected_goal_value(self, shot_location, shot_type, shot_quality, distance, grade="B"):
        """
        Stage 5: Calculate the expected goal value for a shot (xG calculation).

        grade: the shared A/B/C chance grade. The grade's conversion
        multiplier is the ONE shared decision (mesh_system.
        chance_grade_finish_mult) -- the same mult quick-sim applies.
        One decision, two fidelities; never a second copy here.
        """
        # Base xG values by shot location (calibrated to NHL ~9% avg conversion)
        base_xg = {
            ShotLocation.CREASE: 0.28,
            ShotLocation.LOW_SLOT: 0.15,
            ShotLocation.HIGH_SLOT: 0.09,
            ShotLocation.LEFT_CIRCLE: 0.07,
            ShotLocation.RIGHT_CIRCLE: 0.07,
            ShotLocation.POINT: 0.03,
            ShotLocation.LEFT_WING: 0.045,
            ShotLocation.RIGHT_WING: 0.045
        }.get(shot_location, 0.06)

        # Shot type modifiers
        type_modifier = {
            ShotType.WRIST_SHOT: 1.0,
            ShotType.SLAP_SHOT: 1.1,
            ShotType.SNAP_SHOT: 1.05,
            ShotType.BACKHAND: 0.8,
            ShotType.TIP_IN: 1.3,
            ShotType.DEFLECTION: 1.4,
            ShotType.WRAPAROUND: 0.9,
            ShotType.ONE_TIMER: 1.2,
            ShotType.REBOUND: 1.5
        }.get(shot_type, 1.0)
        
        # Chance-grade multiplier (2026-09-28, parity fix): the shared
        # A/B/C finish mult -- NOT a local copy. Grade A carries the NHL
        # high-danger premium; grade C is suppressed. Same decision
        # quick-sim makes in _apply_chance_grade.
        try:
            from mesh_system import chance_grade_finish_mult as _cgfm
            quality_modifier = _cgfm(grade)
        except Exception:
            quality_modifier = {'high': 1.3, 'medium': 1.0,
                                'low': 0.7}.get(shot_quality, 1.0)
        
        # Distance modifier (closer = higher xG)
        distance_modifier = max(0.3, 1.2 - (distance / 50))

        xg = (base_xg * type_modifier * distance_modifier * quality_modifier
              * _GAMESIM_XG_BASE_MULT)
        return min(xg, 0.95)  # Cap at 95%

    def _determine_goaltender_style(self, goaltender):
        """
        Stage 5: Determine goaltender's playing style based on attributes.
        """
        # Analyze goalie attributes to determine style.
        # Thresholds are on the live 1-100 attribute scale (the old 16/18/17
        # assumed a 1-20 scale, which parked every goalie as POSITIONAL and
        # left the other branches dead). Mapping is x5 of the original
        # intent: elite positioning -> positional, elite reflexes ->
        # reactionary, elite flexibility -> butterfly.
        positioning_score = (goaltender.positioning + goaltender.anticipation) / 2
        reflexes_score = goaltender.reflexes
        flexibility = getattr(goaltender, 'flexibility', 75)  # Default if not defined

        if positioning_score >= 80:
            return GoaltenderStyle.POSITIONAL
        elif reflexes_score >= 90:
            return GoaltenderStyle.REACTIONARY
        elif flexibility >= 85:
            return GoaltenderStyle.BUTTERFLY
        elif positioning_score >= 70 and reflexes_score >= 75:
            return GoaltenderStyle.HYBRID
        else:
            return GoaltenderStyle.STAND_UP

    def _determine_goal_type(self, shot_type, location, save_type):
        """Classify how a goal beat the goalie (for advanced logging)."""
        if shot_type == ShotType.REBOUND:
            return GoalType.REBOUND
        if shot_type in (ShotType.TIP_IN, ShotType.DEFLECTION):
            return GoalType.DEFLECTION
        if location in (ShotLocation.CREASE, ShotLocation.LOW_SLOT):
            return random.choice([GoalType.FIVE_HOLE, GoalType.SCREEN_SHOT])
        if location in (ShotLocation.LEFT_CIRCLE, ShotLocation.RIGHT_CIRCLE):
            return random.choice([GoalType.TOP_SHELF, GoalType.HIGH_GLOVE,
                                  GoalType.HIGH_BLOCKER])
        if location == ShotLocation.POINT:
            return GoalType.SCREEN_SHOT
        return random.choice([GoalType.LOW_GLOVE, GoalType.LOW_BLOCKER,
                              GoalType.FIVE_HOLE, GoalType.TOP_SHELF])

    def _get_save_type(self, shot_location, shot_type, goaltender_position, goaltender_style):
        """
        Stage 5: Determine the type of save attempt based on shot and goalie positioning.
        """
        # Base probabilities for different save types
        save_probabilities = {
            SaveType.GLOVE_SAVE: 0.2,
            SaveType.BLOCKER_SAVE: 0.2,
            SaveType.PAD_SAVE: 0.3,
            SaveType.STICK_SAVE: 0.1,
            SaveType.CHEST_SAVE: 0.15,
            SaveType.DESPERATION_SAVE: 0.04,
            SaveType.DIVING_SAVE: 0.01
        }
        
        # Adjust probabilities based on shot location
        if shot_location in [ShotLocation.CREASE, ShotLocation.LOW_SLOT]:
            save_probabilities[SaveType.PAD_SAVE] += 0.2
            save_probabilities[SaveType.DESPERATION_SAVE] += 0.1
        elif shot_location in [ShotLocation.LEFT_CIRCLE, ShotLocation.RIGHT_CIRCLE]:
            save_probabilities[SaveType.GLOVE_SAVE] += 0.15
            save_probabilities[SaveType.BLOCKER_SAVE] += 0.15
        elif shot_location == ShotLocation.POINT:
            save_probabilities[SaveType.CHEST_SAVE] += 0.2
            save_probabilities[SaveType.STICK_SAVE] += 0.1
        
        # Adjust based on shot type
        if shot_type in [ShotType.TIP_IN, ShotType.DEFLECTION]:
            save_probabilities[SaveType.DESPERATION_SAVE] += 0.2
            save_probabilities[SaveType.DIVING_SAVE] += 0.1
        elif shot_type == ShotType.REBOUND:
            save_probabilities[SaveType.PAD_SAVE] += 0.3
        
        # Adjust based on goaltender style
        if goaltender_style == GoaltenderStyle.BUTTERFLY:
            save_probabilities[SaveType.PAD_SAVE] += 0.2
        elif goaltender_style == GoaltenderStyle.STAND_UP:
            save_probabilities[SaveType.STICK_SAVE] += 0.15
        elif goaltender_style == GoaltenderStyle.REACTIONARY:
            save_probabilities[SaveType.GLOVE_SAVE] += 0.1
            save_probabilities[SaveType.BLOCKER_SAVE] += 0.1
        
        # Normalize probabilities
        total = sum(save_probabilities.values())
        for save_type in save_probabilities:
            save_probabilities[save_type] /= total
        
        # Select save type based on probabilities
        rand = random.random()
        cumulative = 0
        for save_type, prob in save_probabilities.items():
            cumulative += prob
            if rand < cumulative:
                return save_type
        
        return SaveType.PAD_SAVE  # Default fallback

    def _calculate_save_probability(self, goaltender, shot_location, shot_type, shot_quality, distance, expected_goal,
                                    defending_team=None, shooter=None):
        """
        Stage 5: Calculate the probability of a save based on goaltender skills and shot characteristics.
        """
        # Goaltender skill factors -- the ONE shared goalie_skill_composite
        # (divergence #5): goaltending .40 / reflexes .25 / positioning .20 /
        # rebound_control .10 / composure .05, the same weights quick-sim
        # uses. (The old equal-split of three pair-averages is retired.)
        from mesh_system import goalie_skill_composite as _gsc2
        goalie_skill = _gsc2(goaltender)

        # Skill edge: good goalies reduce xG, bad goalies increase it.
        # Recalibrated 2026-09-28 on live rosters: the weighted composite
        # averages 69.3 (n=253, sd 11.8) -- up from the old 67.5 anchor,
        # and with wider spread than the old equal-split (sd 8.9), so
        # goalies differentiate more. Anchor-preserving: the average
        # goalie keeps the historically calibrated 0.70x; each point of
        # skill moves xG by 2% around that anchor, so the game's scoring
        # balance is unchanged.
        LEAGUE_AVG_GOALIE_SKILL = 69.3
        # Shared parity compression (mesh_system.GOALIE_PARITY_K=0.5,
        # applied by AdvancedGameSim): raw 2%/pt over sd 11.8 gave
        # +/-24% xG by goalie alone -- GA sd 44 vs quick 20, standings
        # 133/37. Halve the gap, mean-preserving.
        try:
            from mesh_system import GOALIE_PARITY_K as _gpk
        except Exception:
            _gpk = 0.5
        skill_diff = (goalie_skill - LEAGUE_AVG_GOALIE_SKILL) * _gpk
        # scoring_balance.BASE_SAVE_TUNE: the shared "slight" SV% nudge
        # toward .900 both engines apply. The average goalie keeps the
        # calibrated anchor shape, scaled by the tune; GPG stays in band.
        try:
            import scoring_balance as _sbal2
            _tune = float(_sbal2.BASE_SAVE_TUNE)
        except Exception:
            _tune = 1.0
        xg_multiplier = max(0.49, min(0.91, 0.70 * _tune * (1.0 - skill_diff * 0.02)))
        effective_xg = expected_goal * xg_multiplier
        
        # Base save probability (inverse of effective xG)
        save_probability = 1.0 - effective_xg
        
        # Fatigue factor (tired goalies allow more goals)
        fatigue = self.goaltender_fatigue.get(goaltender.id, 100) / 100
        # Fatigue below 80 starts to hurt: each 10 points below 80 = -0.01 save prob
        if fatigue < 0.8:
            save_probability -= (0.8 - fatigue) * 0.1
        
        # Position modifier (additive, not multiplicative, to avoid stacking)
        position = self.goaltender_positioning.get(goaltender.id, GoaltenderPosition.IN_NET)
        position_bonus = {
            GoaltenderPosition.IN_NET: 0.0,
            GoaltenderPosition.CHALLENGING: 0.02,
            GoaltenderPosition.DEEP_NET: -0.02,
            GoaltenderPosition.AGGRESSIVE: 0.03,
            GoaltenderPosition.BUTTERFLY: 0.01,
            GoaltenderPosition.STAND_UP: -0.01
        }.get(position, 0.0)
        save_probability += position_bonus
        
        # Apply style-specific modifiers (additive)
        goalie_style = self._determine_goaltender_style(goaltender)
        if goalie_style == GoaltenderStyle.POSITIONAL and shot_type in [ShotType.WRIST_SHOT, ShotType.SNAP_SHOT]:
            save_probability += 0.02
        elif goalie_style == GoaltenderStyle.REACTIONARY and shot_type in [ShotType.TIP_IN, ShotType.DEFLECTION]:
            save_probability += 0.03
        elif goalie_style == GoaltenderStyle.BUTTERFLY and shot_location in [ShotLocation.LOW_SLOT, ShotLocation.CREASE]:
            save_probability += 0.02

        # Trait: Wall goalies are harder to beat. Traits act on what gets
        # past him, as in the shootout: 1.04 is 4% fewer goals.
        save_probability = 1.0 - (1.0 - save_probability) / self._trait(
                goaltender, "save_chance_mult")

        # The shooter's finishing matters: elite snipers pick corners and
        # change the angle; weak shooters telegraph it. finishing is 1-100;
        # each point above/below the ~70 average moves goal probability
        # about 0.15%. Modest on purpose -- placement is the goalie's job.
        if shooter is not None:
            finishing = (shooter.shooting_accuracy + shooter.composure) / 2.0
            save_probability -= (finishing - 70.0) * 0.0015

        # Trait: Big-game goalies elevate in playoffs and OT
        try:
            if getattr(self, 'is_playoff', False):
                save_probability = 1.0 - (1.0 - save_probability) / self._trait(
                goaltender, "playoff_mult")
            if getattr(self, 'period', 1) >= 4:
                save_probability = 1.0 - (1.0 - save_probability) / self._trait(
                goaltender, "overtime_mult")
        except Exception:
            pass

        # Goalie personality (additive): temperament x traffic, battler
        # bounce-back/tilt, technician soft-goal suppression, the screen
        # tax on low-exposure goalies, youth tax, playoff elevator.
        # See goalie_personality.py -- shared math with AdvancedGameSim.
        try:
            import goalie_personality as _gp
            _st = self.goalie_personality_state.get(goaltender.id)
            if _st is None:
                _st = _gp.new_game_state()
                self.goalie_personality_state[goaltender.id] = _st
            # ~90s of game time per shot faced; drives the bounce-back clock.
            _st["seconds_since_goal"] = _st.get("seconds_since_goal", 9999.0) + 90.0
            _qv = SHOT_QUALITY_VALUE.get(shot_quality, shot_quality)
            _traffic = shot_type in (ShotType.TIP_IN, ShotType.DEFLECTION,
                                     ShotType.REBOUND) or _qv >= 0.75
            # Net-front slot shots through bodies are traffic too, even at
            # medium quality -- the screen is the weapon, not the shot.
            try:
                if (not _traffic and _qv >= 0.40 and shot_location in
                        (ShotLocation.CREASE, ShotLocation.LOW_SLOT,
                         ShotLocation.HIGH_SLOT)):
                    _traffic = True
            except Exception:
                pass
            _soft = _qv <= 0.25 and (distance or 0) > 40
            try:
                _cgp = _gp.career_games_of(goaltender)
            except Exception:
                _cgp = 0
            _gp_mult = _gp.save_prob_mult(
                goaltender,
                {"traffic": _traffic, "soft": _soft},
                state=_st,
                is_playoff=bool(getattr(self, "is_playoff", False)),
                career_gp=_cgp,
            )
            if _gp_mult != 1.0:
                save_probability *= _gp_mult
        except Exception:
            pass

        # Coach trust / room fit (divergence #11): the same
        # goalie_mesh_factor decision quick-sim applies -- a save-side
        # multiplier (0.985-1.02 coach, 0.99-1.015 room). Own channel.
        try:
            import goalie_personality as _gp3
            _dt = defending_team
            try:
                _gcoach3 = _gp3.goalie_coach_of(_dt)
            except Exception:
                _gcoach3 = None
            try:
                _gcgp3 = _gp3.career_games_of(goaltender)
            except Exception:
                _gcgp3 = 0
            _mesh3 = _gp3.goalie_mesh_factor(
                goaltender, team=_dt, coach=_gcoach3,
                is_playoff=bool(getattr(self, "is_playoff", False)),
                career_gp=_gcgp3)
            if _mesh3 != 1.0:
                save_probability *= _mesh3
        except Exception:
            pass

        # Global calibration: NHL average SV% is ~.905.
        # (Removed - formula now naturally calibrates via xG reduction)

        # Sanity bounds only. The old 0.94 cap floored EVERY on-net shot
        # at ~6% goal probability (a season-aggregate SV% number misused
        # as a per-shot cap): it flattened the B/C grade gradient, ate
        # base-xG re-tunes whole (additive save bonuses pushed most
        # shots back onto the cap), and clipped downside factors while
        # upside factors leaked past the grade ceilings -- the luck
        # asymmetry. The final personal grade clamp in
        # _resolve_shot_on_goal is now the binding envelope, so this
        # only guards against degenerate arithmetic.
        return min(max(save_probability, 0.02), 0.995)

    def _determine_rebound_control(self, goaltender, save_type, shot_type, shot_power):
        """
        Stage 5: Determine how well the goaltender controls the rebound.
        """
        # Base rebound control, calibrated for the live 1-100 scale.
        # (The old formula assumed a 1-20 scale with avg ~12; on 1-100 it
        # evaluated above 2.2 for every goalie and pegged at the 0.97 cap, so
        # rebound_control did nothing and rebounds barely existed.)
        # Average goalie (~69) controls ~80% of saves cleanly;
        # elite (~85) ~93%, weak (~55) ~69%.
        base_control = min(0.97, max(0.50,
                                     0.87 + (goaltender.rebound_control - 69.0) * 0.008))  # beta11 laneB: rebound trigger was ~32% of saves vs NHL ~20%
        
        # Save type modifiers
        save_type_modifier = {
            SaveType.GLOVE_SAVE: 1.3,      # Glove saves usually absorb the puck
            SaveType.CHEST_SAVE: 1.2,     # Chest saves tend to be controlled
            SaveType.STICK_SAVE: 0.7,     # Stick saves often create rebounds
            SaveType.PAD_SAVE: 0.8,       # Pad saves can create rebounds
            SaveType.BLOCKER_SAVE: 0.6,   # Blocker saves often kick out rebounds
            SaveType.DESPERATION_SAVE: 0.4, # Desperation saves rarely controlled
            SaveType.DIVING_SAVE: 0.5     # Diving saves often uncontrolled
        }.get(save_type, 1.0)
        
        # Shot type modifiers
        shot_type_modifier = {
            ShotType.SLAP_SHOT: 0.7,      # Hard shots harder to control
            ShotType.ONE_TIMER: 0.6,      # One-timers hard to control
            ShotType.TIP_IN: 0.5,         # Tips very hard to control
            ShotType.DEFLECTION: 0.4,     # Deflections extremely hard to control
            ShotType.REBOUND: 0.8         # Rebounds somewhat easier
        }.get(shot_type, 1.0)
        
        # Calculate final rebound control probability
        control_probability = min(base_control * save_type_modifier * shot_type_modifier, 0.97)
        # Pass4 joint recalibration lever: scale the rebound-trigger
        # mass (1-control). Per-shot, NOT hazard-scaled -- shots per
        # game are held by the shot gate, rebounds ride on them.
        if self.REBOUND_TRIGGER_MULT != 1.0:
            control_probability = min(0.99, max(0.02,
                1.0 - (1.0 - control_probability)
                * self.REBOUND_TRIGGER_MULT))

        # Determine rebound outcome: controlled outcomes scale with the
        # goalie's control; the remainder become rebound chances
        # (split weak/dangerous for flavor)
        rand = random.random()
        if rand < control_probability * 0.45:
            return ReboundControl.ABSORBED
        elif rand < control_probability * 0.75:
            return ReboundControl.CONTROLLED
        elif rand < control_probability:
            return ReboundControl.DEFLECTED_AWAY
        elif rand < control_probability + (1 - control_probability) * 0.7:
            return ReboundControl.WEAK_REBOUND
        else:
            return ReboundControl.DANGEROUS_REBOUND

    def _record_goaltender_stats(self, goaltender, shot_result, save_type, expected_goal, shot_quality,
                                 empty_net=False):
        """
        Stage 5: Record detailed goaltending statistics.

        empty_net: the goalie was pulled. An empty-net goal still counts
        against his GAA (NHL rule), but no shot is recorded against him --
        and a "save" is impossible, so none is ever credited.
        """
        goalie_id = goaltender.id
        defending_team = self._get_player_team(goaltender)
        # Degenerate rosters (no dressed goalie -> throwaway "Default Goalie"
        # not present in either roster) must degrade, never crash the sim.
        team_name = defending_team.team_name if defending_team else None
        
        # Update individual goalie stats
        if goalie_id in self.game_stats:
            # No shot recorded against a pulled goalie -- the net was empty.
            if not empty_net:
                self.game_stats[goalie_id]['shots_against'] += 1
            
            if shot_result == 'save':
                self.game_stats[goalie_id]['saves'] += 1
                
                # Record save by type
                save_type_attr = f"{save_type.value}_saves"
                if save_type_attr in self.game_stats[goalie_id]:
                    self.game_stats[goalie_id][save_type_attr] += 1
                
                # Record save by danger level
                if shot_quality == 'high':
                    self.game_stats[goalie_id]['high_danger_saves'] += 1
                elif shot_quality == 'medium':
                    self.game_stats[goalie_id]['medium_danger_saves'] += 1
                else:
                    self.game_stats[goalie_id]['low_danger_saves'] += 1
                    
            elif shot_result == 'goal':
                self.game_stats[goalie_id]['goals_against'] += 1
            
            # Update save percentage (decimal 0-1 scale, consistent with player.stats)
            shots_against = self.game_stats[goalie_id]['shots_against']
            saves = self.game_stats[goalie_id]['saves']
            if shots_against > 0:
                self.game_stats[goalie_id]['save_percentage'] = saves / shots_against
        
        # Update team goaltending stats
        if team_name in self.team_stats:
            # No shot recorded against a pulled goalie -- the net was empty.
            if not empty_net:
                self.team_stats[team_name]['shots_against'] += 1
            
            if shot_result == 'save':
                self.team_stats[team_name]['saves'] += 1
                
                if shot_quality == 'high':
                    self.team_stats[team_name]['high_danger_saves'] += 1
                elif shot_quality == 'medium':
                    self.team_stats[team_name]['medium_danger_saves'] += 1
                else:
                    self.team_stats[team_name]['low_danger_saves'] += 1
                    
            elif shot_result == 'goal':
                # Team GA is booked once in _handle_goal (which also
                # covers empty-net goals). Incrementing here too
                # double-counted every goal against (SIM TRUTH lane:
                # ts GA = 2x score in 111/128 team-games).
                pass
            
            # Update team save percentage
            team_shots = self.team_stats[team_name]['shots_against']
            team_saves = self.team_stats[team_name]['saves']
            if team_shots > 0:
                self.team_stats[team_name]['team_save_percentage'] = (team_saves / team_shots) * 100
        
        # Update GSAx tracking
        if goalie_id in self.save_quality_tracking:
            self.save_quality_tracking[goalie_id]['total_expected_goals_against'] += expected_goal
            
            if shot_result == 'goal':
                self.save_quality_tracking[goalie_id]['actual_goals_against'] += 1
            
            # Calculate Goals Saved Above Expected
            expected_ga = self.save_quality_tracking[goalie_id]['total_expected_goals_against']
            actual_ga = self.save_quality_tracking[goalie_id]['actual_goals_against']
            gsax = expected_ga - actual_ga
            
            # Update individual and team GSAx
            self.game_stats[goalie_id]['goals_saved_above_expected'] = round(gsax, 2)
            self.team_stats[team_name]['goals_saved_above_expected'] = round(gsax, 2)

    def _update_goaltender_fatigue(self, goaltender, shot_difficulty):
        """
        Stage 5: Update goaltender fatigue based on saves and shot difficulty.
        """
        if goaltender.id in self.goaltender_fatigue:
            # Base fatigue loss per shot
            fatigue_loss = 0.1
            
            # Additional fatigue for difficult saves
            if shot_difficulty == 'high':
                fatigue_loss += 0.3
            elif shot_difficulty == 'medium':
                fatigue_loss += 0.1
            
            self.goaltender_fatigue[goaltender.id] = max(0, 
                self.goaltender_fatigue[goaltender.id] - fatigue_loss)

    def _adjust_goaltender_positioning(self, goaltender, shot_location, situation):
        """
        Stage 5: Dynamically adjust goaltender positioning based on game situation.
        """
        # Determine optimal positioning based on shot location and situation
        if shot_location in [ShotLocation.CREASE, ShotLocation.LOW_SLOT]:
            # Close shots - challenge the shooter
            self.goaltender_positioning[goaltender.id] = GoaltenderPosition.CHALLENGING
        elif shot_location == ShotLocation.POINT:
            # Point shots - stay deep for screen/deflection
            self.goaltender_positioning[goaltender.id] = GoaltenderPosition.DEEP_NET
        elif situation in [SpecialSituation.PENALTY_KILL]:
            # Penalty kill - more aggressive positioning
            self.goaltender_positioning[goaltender.id] = GoaltenderPosition.AGGRESSIVE
        else:
            # Default positioning
            self.goaltender_positioning[goaltender.id] = GoaltenderPosition.IN_NET

    # ===== STAGE 6: CHEMISTRY & COACHING METHODS =====
    
    def _apply_chemistry_bonus(self, player, action_type='general'):
        """
        Stage 6: Apply chemistry bonuses to player actions based on linemates.
        """
        if player.id not in self.game_stats:
            return 1.0
        
        # Get current linemates (simplified - assume top 6 players on ice)
        team = self._get_player_team(player)
        if not team:
            return 1.0
        
        on_ice_teammates = [p for p in self._get_on_ice(team) if p != player and p.primary_position != PlayerPosition.GOALIE]
        
        if not on_ice_teammates:
            return 1.0
        
        # Calculate average chemistry with current linemates
        total_chemistry = 0
        chemistry_count = 0
        
        for teammate in on_ice_teammates:
            if ('linemate_synergy' in self.game_stats[player.id] and 
                teammate.id in self.game_stats[player.id]['linemate_synergy']):
                chemistry = self.game_stats[player.id]['linemate_synergy'][teammate.id]
                total_chemistry += chemistry
                chemistry_count += 1
        
        if chemistry_count == 0:
            return 1.0
        
        avg_chemistry = total_chemistry / chemistry_count
        
        # Convert chemistry rating to bonus multiplier
        if avg_chemistry >= 85:
            bonus_multiplier = 1.15  # Excellent chemistry
        elif avg_chemistry >= 70:
            bonus_multiplier = 1.10  # Good chemistry
        elif avg_chemistry >= 55:
            bonus_multiplier = 1.05  # Above average chemistry
        elif avg_chemistry >= 40:
            bonus_multiplier = 1.0   # Neutral chemistry
        else:
            bonus_multiplier = 0.90  # Poor chemistry
        
        # Action-specific bonuses
        if action_type == 'passing' and avg_chemistry >= 75:
            bonus_multiplier += 0.05  # Extra passing bonus for good chemistry
        elif action_type == 'shooting' and avg_chemistry >= 80:
            bonus_multiplier += 0.03  # Shooting bonus from setup plays
        elif action_type == 'defensive' and avg_chemistry >= 70:
            bonus_multiplier += 0.04  # Defensive coordination bonus
        
        # Update player stats
        self.game_stats[player.id]['chemistry_bonus'] = bonus_multiplier - 1.0
        
        return bonus_multiplier

    def _apply_coaching_adjustments(self, team, situation):
        """
        Stage 6: Apply coaching bonuses based on game situation and team strategy.
        """
        team_name = team.team_name
        
        # Get base coaching adjustment for situation
        base_adjustment = self.coaching_adjustments.get(situation, {}).get(
            'home' if team is self.home_team else 'away', 1.0
        )
        
        # Tactical system bonuses
        tactical_bonus = self._get_tactical_system_bonus(team, situation)
        
        # Special situation coaching
        situational_bonus = 1.0
        if situation == SpecialSituation.POWER_PLAY:
            # Power play coaching effectiveness
            situational_bonus = 1.08 + (random.random() * 0.04)  # 8-12% bonus
        elif situation == SpecialSituation.PENALTY_KILL:
            # Penalty kill coaching effectiveness  
            situational_bonus = 1.06 + (random.random() * 0.04)  # 6-10% bonus
        elif situation in [SpecialSituation.FOUR_ON_FOUR, SpecialSituation.THREE_ON_THREE]:
            # Open ice coaching
            situational_bonus = 1.05 + (random.random() * 0.05)  # 5-10% bonus
        
        total_adjustment = base_adjustment * tactical_bonus * situational_bonus
        
        # Track coaching adjustments
        if team_name in self.team_stats:
            self.team_stats[team_name]['coaching_adjustments'] += 1
        
        return total_adjustment

    def _team_situation(self, team, situation):
        """Translate the home-centric situation to the given team's perspective."""
        if team is self.home_team:
            return situation
        swap = {SpecialSituation.POWER_PLAY: SpecialSituation.PENALTY_KILL,
                SpecialSituation.PENALTY_KILL: SpecialSituation.POWER_PLAY,
                SpecialSituation.FOUR_ON_THREE: SpecialSituation.THREE_ON_FOUR,
                SpecialSituation.THREE_ON_FOUR: SpecialSituation.FOUR_ON_THREE,
                SpecialSituation.SIX_ON_FIVE: SpecialSituation.FIVE_ON_SIX,
                SpecialSituation.FIVE_ON_SIX: SpecialSituation.SIX_ON_FIVE}
        return swap.get(situation, situation)

    def _team_tactical_system(self, team):
        """Map a team's even-strength tactic choice to the sim's tactical system."""
        es = getattr(team, 'tactic_even_strength', 'Balanced')
        return {
            'Very Defensive': TacticalSystem.NEUTRAL_ZONE_TRAP,
            'Defensive': TacticalSystem.NEUTRAL_ZONE_TRAP,
            'Balanced': TacticalSystem.CYCLE_GAME,
            'Offensive': TacticalSystem.AGGRESSIVE_FORECHECK,
            'Very Offensive': TacticalSystem.RUSH_OFFENSE,
        }.get(es, TacticalSystem.CYCLE_GAME)

    def _man_advantage_xg_factor(self, attacking_team, defending_team):
        """xG multiplier from the manpower situation.

        A 5v4 power play converts shots at roughly 1.5-2x the even-strength
        rate in real hockey; 5v3 is close to automatic pressure. Shorthanded
        shots go the other way.
        """
        # Team-perspective, not home-centric situation: the old form
        # required situation==POWER_PLAY (HOME advantage), so away
        # power plays got NO xG boost and home shorthanded shots no
        # discount -- half the league's PP% was structurally ~EV.
        if self._is_team_on_power_play(attacking_team):
            opp_pens = self._manpower_penalties(defending_team)
            own_pens = self._manpower_penalties(attacking_team)
            edge = len(opp_pens) - len(own_pens)
            _om = self._pp_oppmix_params()
            return _om[1] if edge >= 2 else _om[0]
        if self._is_team_on_penalty_kill(attacking_team):
            return 0.7
        # 3v3 OT: breakaways and 2-on-1s convert well above regulation.
        # Measured OT conversion was 5.4% (same as regulation) on 5.3
        # shots/OT, so 67% of OT games went to a shootout vs the NHL's
        # ~35% (SIM TRUTH lane). Open-ice finishing lift, pre-clamp.
        if getattr(self, 'period', 1) >= 4 and not getattr(
                self, 'is_playoff', False):
            return 1.9
        return 1.0

    def _team_tactics_xg_factor(self, attacking_team, defending_team):
        """xG multiplier from both teams' tactic settings.

        Even-strength style boosts your own finishing and suppresses (or
        leaks) opponent chances; special-teams approach moves power-play
        and penalty-kill efficiency. Net effect is ~+/-8% per side.
        """
        situation = self._get_current_situation()
        sit_att = self._team_situation(attacking_team, situation)
        sit_def = self._team_situation(defending_team, situation)

        # Installed NHL systems (tactics.py) -- the single tactics channel.
        # The legacy aggression sliders (tactic_even_strength /
        # tactic_power_play / tactic_penalty_kill) fold into
        # resolve_team_tactics itself now, so the old string maps below
        # are retired: one number per side, no double-counting.
        factor = 1.0

        # Your attack against their structure; your power play against
        # their kill.
        try:
            import tactics as _tx
            _att = self._tactics(attacking_team)
            _dfn = self._tactics(defending_team)
            _even, _st = _tx.answer_edges(attacking_team, defending_team)
            factor *= _att["attack"] * _dfn["defense"]
            # O-zone system sets chance quality: cycle/volume teams get
            # better looks, rush teams get more looks. SHOT_LIFT_DILUTION
            # keeps scoring sane as league volume rises (extra shots are
            # worse shots).
            factor *= _att.get("shot_qual", 1.0) / _tx.SHOT_LIFT_DILUTION
            if sit_att == SpecialSituation.POWER_PLAY:
                factor *= _att["pp"] * (2.0 - _dfn["pk"]) * _st \
                    * self._power_play_edge(attacking_team)
            else:
                factor *= _even
        except Exception:
            pass

        return max(0.75, min(1.35, factor))

    def _power_play_edge(self, team):
        """Tonight's power play: the men, the setup and the night."""
        edges = getattr(self, "_pp_edges", None)
        if edges is None:
            import power_play
            edges = self._pp_edges = power_play.tonight(
                self.home_team, self.away_team)
        return edges["home" if team is self.home_team else "away"]

    def _parity_factor(self, attacking_team, defending_team):
        """Parity-engine multiplier for the attacking side, cached per game.

        Same shared decision both engines call (parity_engine.
        pregame_multiplier); this engine applies it on shot quality next
        to the tactics xG factor. Never raises; inert (1.0) on failure.
        """
        try:
            if self._parity_mult is None:
                import parity_engine as _pe
                _po = bool(getattr(self, "is_playoff", False))
                self._parity_mult = {
                    self.home_team.team_name: _pe.pregame_multiplier(
                        self.home_team, self.away_team, playoffs=_po),
                    self.away_team.team_name: _pe.pregame_multiplier(
                        self.away_team, self.home_team, playoffs=_po),
                }
            return self._parity_mult.get(
                getattr(attacking_team, "team_name", ""), 1.0)
        except Exception:
            return 1.0

    def _get_tactical_system_bonus(self, team, situation):
        """
        Stage 6: Get tactical system effectiveness bonus for the given team
        and situation, based on that team's even-strength tactic setting.
        """
        system = self._team_tactical_system(team)
        system_bonuses = {
            TacticalSystem.CYCLE_GAME: {
                SpecialSituation.EVEN_STRENGTH: 1.05,
                SpecialSituation.POWER_PLAY: 1.08,
                SpecialSituation.PENALTY_KILL: 1.02
            },
            TacticalSystem.RUSH_OFFENSE: {
                SpecialSituation.EVEN_STRENGTH: 1.04,
                SpecialSituation.FOUR_ON_FOUR: 1.10,
                SpecialSituation.THREE_ON_THREE: 1.15
            },
            TacticalSystem.AGGRESSIVE_FORECHECK: {
                SpecialSituation.EVEN_STRENGTH: 1.06,
                SpecialSituation.PENALTY_KILL: 1.08,
                SpecialSituation.POWER_PLAY: 1.03
            },
            TacticalSystem.NEUTRAL_ZONE_TRAP: {
                SpecialSituation.EVEN_STRENGTH: 1.03,
                SpecialSituation.PENALTY_KILL: 1.12,
                SpecialSituation.POWER_PLAY: 0.98
            }
        }
        
        return system_bonuses.get(system, {}).get(situation, 1.0)

    def _calculate_role_bonus(self, player, action_type):
        """
        Stage 6: Calculate role-specific performance bonus.
        """
        if player.id not in self.role_performance:
            return 1.0
        
        role = self.role_performance[player.id]['role']
        effectiveness = self.role_performance[player.id]['effectiveness']
        
        # Base role bonus from effectiveness
        role_bonus = 0.8 + (effectiveness / 100.0) * 0.4  # 0.8-1.2 range
        
        # Action-specific role bonuses
        if action_type == 'shooting':
            if role == LineRole.PRIMARY_SCORER:
                role_bonus += 0.1
            elif role == LineRole.POWER_PLAY_SPECIALIST:
                role_bonus += 0.08
        elif action_type == 'passing':
            if role == LineRole.PLAYMAKER:
                role_bonus += 0.12
            elif role == LineRole.OFFENSIVE_DEFENDER:
                role_bonus += 0.06
        elif action_type == 'defensive':
            if role == LineRole.SHUTDOWN_DEFENDER:
                role_bonus += 0.15
            elif role == LineRole.DEFENSIVE_FORWARD:
                role_bonus += 0.10
            elif role == LineRole.PENALTY_KILLER:
                role_bonus += 0.12
        elif action_type == 'physical':
            if role == LineRole.ENFORCER:
                role_bonus += 0.20
            elif role == LineRole.POWER_FORWARD:
                role_bonus += 0.15
        
        # Update player stats
        if player.id in self.game_stats:
            self.game_stats[player.id]['coaching_bonus'] = role_bonus - 1.0
        
        return role_bonus

    def _update_chemistry_through_play(self, player1, player2, event_type, success=True):
        """
        Stage 6: Update chemistry between players based on game events.
        """
        if (player1.id not in self.game_stats or player2.id not in self.game_stats):
            return
        
        # Ensure linemate synergy exists
        for player in [player1, player2]:
            if 'linemate_synergy' not in self.game_stats[player.id]:
                self.game_stats[player.id]['linemate_synergy'] = {}
        
        # Get current chemistry between players
        current_chemistry_1_2 = self.game_stats[player1.id]['linemate_synergy'].get(player2.id, 50.0)
        current_chemistry_2_1 = self.game_stats[player2.id]['linemate_synergy'].get(player1.id, 50.0)
        
        # Chemistry change based on event type and success
        chemistry_change = 0
        
        if event_type == 'goal_assist' and success:
            chemistry_change = 2.0  # Big positive boost for goal+assist
        elif event_type == 'pass_completion' and success:
            chemistry_change = 0.3  # Small boost for successful passes
        elif event_type == 'defensive_play' and success:
            chemistry_change = 0.5  # Boost for defensive coordination
        elif event_type == 'failed_pass' and not success:
            chemistry_change = -0.2  # Small penalty for failed connection
        elif event_type == 'turnover' and not success:
            chemistry_change = -0.4  # Larger penalty for turnovers
        elif event_type == 'argument':
            chemistry_change = -1.0  # Penalty for conflict
        
        # Apply personality modifiers
        if player1.teamwork >= 60 and player2.teamwork >= 60:
            chemistry_change *= 1.2  # High teamwork players build chemistry faster
        
        if abs(player1.leadership - player2.leadership) >= 5:
            chemistry_change *= 0.8  # Leadership conflicts slow chemistry growth
        
        # Update chemistry (capped at 0-100)
        new_chemistry_1_2 = max(0, min(100, current_chemistry_1_2 + chemistry_change))
        new_chemistry_2_1 = max(0, min(100, current_chemistry_2_1 + chemistry_change))
        
        self.game_stats[player1.id]['linemate_synergy'][player2.id] = new_chemistry_1_2
        self.game_stats[player2.id]['linemate_synergy'][player1.id] = new_chemistry_2_1
        
        # Track chemistry evolution
        if chemistry_change > 0:
            if 'positive_events' not in self.chemistry_evolution:
                self.chemistry_evolution['positive_events'] = {}
            pair_key = f"{min(player1.id, player2.id)}_{max(player1.id, player2.id)}"
            self.chemistry_evolution['positive_events'][pair_key] = self.chemistry_evolution['positive_events'].get(pair_key, 0) + 1
        elif chemistry_change < 0:
            if 'negative_events' not in self.chemistry_evolution:
                self.chemistry_evolution['negative_events'] = {}
            pair_key = f"{min(player1.id, player2.id)}_{max(player1.id, player2.id)}"
            self.chemistry_evolution['negative_events'][pair_key] = self.chemistry_evolution['negative_events'].get(pair_key, 0) + 1

    def _evaluate_line_matchup(self, attacking_line, defending_line):
        """
        Stage 6: Evaluate the effectiveness of one line against another.
        """
        if not attacking_line or not defending_line:
            return 1.0
        
        # Calculate average ratings for each line
        attacking_strength = sum(p.overall_rating() for p in attacking_line) / len(attacking_line)
        defending_strength = sum(p.overall_rating() for p in defending_line) / len(defending_line)
        
        # Get line chemistry bonuses
        attacking_chemistry = self._get_line_chemistry_average(attacking_line)
        defending_chemistry = self._get_line_chemistry_average(defending_line)
        
        # Calculate chemistry-adjusted strength
        attacking_adjusted = attacking_strength * (1 + (attacking_chemistry - 50) / 200)
        defending_adjusted = defending_strength * (1 + (defending_chemistry - 50) / 200)
        
        # Matchup advantage calculation
        strength_diff = attacking_adjusted - defending_adjusted
        matchup_bonus = 1.0 + (strength_diff / 100)  # Convert rating difference to multiplier
        
        # Clamp the bonus to reasonable range
        matchup_bonus = max(0.7, min(1.4, matchup_bonus))
        
        # Track line matchup data
        for player in attacking_line:
            if player.id in self.game_stats:
                if matchup_bonus > 1.05:
                    self.game_stats[player.id]['line_matching_advantage'] += 1
        
        return matchup_bonus

    def _get_line_chemistry_average(self, players):
        """
        Stage 6: Get average chemistry rating for a group of players.
        """
        if len(players) < 2:
            return 50.0
        
        total_chemistry = 0
        comparisons = 0
        
        for i, player1 in enumerate(players):
            for j, player2 in enumerate(players):
                if i != j and player1.id in self.game_stats and player2.id in self.game_stats:
                    if ('linemate_synergy' in self.game_stats[player1.id] and 
                        player2.id in self.game_stats[player1.id]['linemate_synergy']):
                        chemistry = self.game_stats[player1.id]['linemate_synergy'][player2.id]
                        total_chemistry += chemistry
                        comparisons += 1
        
        return total_chemistry / comparisons if comparisons > 0 else 50.0

    # ===== STAGE 7: MICRO-EVENTS & GAME FLOW METHODS =====
    
    def _track_micro_event(self, event_type, player=None, details=None):
        """
        Stage 7: Track and log micro-events during gameplay.
        """
        micro_event = {
            'event_type': event_type,
            'player': player,
            'details': details or {},
            'time': self.clock,
            'period': self.period,
            'momentum': self.momentum,
            'flow': self.game_flow,
            'pressure': self.pressure_level
        }
        
        self.micro_events.append(micro_event)
        
        # Update player statistics
        if player and player.id in self.game_stats:
            if event_type in [MicroEventType.MOMENTUM_SHIFT, MicroEventType.CONFIDENCE_BOOST]:
                self.game_stats[player.id]['momentum_events'] += 1
            elif event_type in [MicroEventType.PRESSURE_APPLICATION]:
                self.game_stats[player.id]['pressure_applied'] += 0.1
            elif event_type in [MicroEventType.PLAYER_COMMUNICATION, MicroEventType.CAPTAIN_LEADERSHIP]:
                self.game_stats[player.id]['communication_events'] += 1
                if player.captaincy:
                    self.game_stats[player.id]['leadership_moments'] += 1
    
    def _update_momentum(self, triggering_event, intensity=1):
        """
        Stage 7: Update game momentum based on events.
        """
        momentum_change = 0
        team_benefiting = None
        
        # Determine momentum impact based on event type
        if triggering_event == 'goal':
            momentum_change = 2 * intensity
        elif triggering_event == 'big_hit':
            momentum_change = 1 * intensity
        elif triggering_event == 'save':
            momentum_change = 1 * intensity
        elif triggering_event == 'penalty':
            momentum_change = -1 * intensity
        elif triggering_event == 'turnover':
            momentum_change = 1 * intensity
        elif triggering_event == 'fight':
            momentum_change = 2 * intensity
        
        # Apply momentum change
        current_value = list(GameMomentum).index(self.momentum) - 3  # Convert to -3 to +3 scale
        new_value = max(-3, min(3, current_value + momentum_change))
        self.momentum = list(GameMomentum)[new_value + 3]  # Convert back to enum
        
        # Track momentum history
        self.momentum_history.append({
            'time': self.clock,
            'period': self.period,
            'momentum': self.momentum,
            'trigger': triggering_event,
            'intensity': intensity
        })
        
        # Update team statistics
        for team_name in self.team_stats:
            if new_value > current_value:  # Momentum increased
                self.team_stats[team_name]['momentum_shifts'] += 1
    
    def _update_game_flow(self, factors):
        """
        Stage 7: Update game flow based on multiple factors.
        """
        flow_adjustment = 0
        
        # Factors that affect game flow
        if 'penalties' in factors:
            flow_adjustment -= 1  # Penalties slow the game
        if 'hits' in factors:
            flow_adjustment += 1  # Hitting speeds up the game
        if 'line_changes' in factors:
            flow_adjustment -= 0.5  # Frequent line changes slow the game
        if 'turnovers' in factors:
            flow_adjustment += 1  # Turnovers create fast play
        if 'momentum' in factors:
            momentum_value = list(GameMomentum).index(self.momentum) - 3
            flow_adjustment += abs(momentum_value) * 0.3  # High momentum = faster play
        
        # Convert current flow to numeric value
        flow_values = [GameFlow.VERY_SLOW, GameFlow.SLOW, GameFlow.NORMAL, 
                      GameFlow.FAST, GameFlow.VERY_FAST, GameFlow.FRANTIC]
        current_index = flow_values.index(self.game_flow)
        
        # Apply adjustment
        new_index = max(0, min(len(flow_values) - 1, current_index + int(flow_adjustment)))
        self.game_flow = flow_values[new_index]
        
        # Update flow multipliers
        flow_multiplier = [0.7, 0.85, 1.0, 1.15, 1.3, 1.5][new_index]
        self.flow_multipliers['shot_frequency'] = flow_multiplier
        self.flow_multipliers['mistake_likelihood'] = 2.0 - flow_multiplier  # Faster = more mistakes
    
    def _calculate_pressure_level(self, zone, attacking_team):
        """
        Stage 7: Calculate current pressure level in a zone.
        """
        pressure = 0
        
        # Base pressure from zone control
        if zone == 'offensive_zone':
            pressure += 40
        elif zone == 'neutral_zone':
            pressure += 20
        elif zone == 'defensive_zone':
            pressure += 10
        
        # Momentum impact on pressure
        momentum_value = list(GameMomentum).index(self.momentum) - 3
        pressure += momentum_value * 10
        
        # Game flow impact
        flow_values = [GameFlow.VERY_SLOW, GameFlow.SLOW, GameFlow.NORMAL, 
                      GameFlow.FAST, GameFlow.VERY_FAST, GameFlow.FRANTIC]
        flow_index = flow_values.index(self.game_flow)
        pressure += (flow_index - 2) * 5
        
        # Constrain to 0-100 range
        pressure = max(0, min(100, pressure))
        
        # Convert to pressure level enum
        if pressure <= 20:
            self.pressure_level = PressureLevel.MINIMAL
        elif pressure <= 40:
            self.pressure_level = PressureLevel.LOW
        elif pressure <= 60:
            self.pressure_level = PressureLevel.MODERATE
        elif pressure <= 80:
            self.pressure_level = PressureLevel.HIGH
        else:
            self.pressure_level = PressureLevel.INTENSE
        
        return pressure
    
    
    def _get_situational_multiplier(self, action_type, player):
        """
        Stage 7: Get performance multiplier based on current situation.
        """
        multiplier = 1.0
        
        # Pressure-based adjustments
        if self.pressure_level == PressureLevel.INTENSE:
            if player.composure >= 64:
                multiplier *= 1.1  # High composure players thrive under pressure
            else:
                multiplier *= 0.9  # Others struggle
        elif self.pressure_level == PressureLevel.MINIMAL:
            if player.focus >= 64:
                multiplier *= 1.05  # High focus maintains performance
            else:
                multiplier *= 0.95  # Others get complacent
        
        # Momentum-based adjustments
        momentum_value = list(GameMomentum).index(self.momentum) - 3
        if abs(momentum_value) >= 2:  # High momentum situations
            if player.confidence >= 64:
                multiplier *= 1.05  # Confident players ride momentum
            if action_type == 'offensive' and momentum_value > 0:
                multiplier *= 1.1  # Positive momentum helps offense
            elif action_type == 'defensive' and momentum_value < 0:
                multiplier *= 1.1  # Negative momentum helps defense
        
        # Flow-based adjustments
        flow_values = [GameFlow.VERY_SLOW, GameFlow.SLOW, GameFlow.NORMAL, 
                      GameFlow.FAST, GameFlow.VERY_FAST, GameFlow.FRANTIC]
        flow_index = flow_values.index(self.game_flow)
        
        if flow_index >= 4:  # Very fast or frantic
            if player.speed >= 64 and player.agility >= 64:
                multiplier *= 1.1  # Fast players excel in fast games
            else:
                multiplier *= 0.95  # Slower players struggle
        elif flow_index <= 1:  # Very slow or slow
            if player.hockey_iq >= 64:
                multiplier *= 1.05  # Smart players excel in slow games
        
        return multiplier
    
    def _process_transition_sequence(self, sequence_type, players_involved):
        """
        Stage 7: Process complex transition sequences (zone entries, rushes, etc.).
        """
        sequence = {
            'type': sequence_type,
            'players': players_involved,
            'time': self.clock,
            'period': self.period,
            'success': False,
            'micro_events': []
        }
        
        # Simulate micro-events within the sequence
        success_probability = 0.5
        
        for player in players_involved:
            # Track micro-events for each player
            self._track_micro_event(MicroEventType.POSITION_CHANGE, player)
            
            # Adjust success probability based on player attributes
            if sequence_type == 'zone_entry':
                success_probability += (player.skating + player.deking) / 200
            elif sequence_type == 'rush':
                success_probability += (player.speed + player.passing) / 200
            elif sequence_type == 'cycle':
                success_probability += (player.puck_protection + player.vision) / 200
            
            # Apply situational multipliers
            situational_mult = self._get_situational_multiplier('offensive', player)
            success_probability *= situational_mult
        
        # Determine success
        sequence['success'] = random.random() < success_probability
        
        # Update statistics
        for player in players_involved:
            if player.id in self.game_stats:
                if sequence['success']:
                    self.game_stats[player.id]['transition_success'] += 1
                else:
                    self.game_stats[player.id]['transition_failures'] += 1
        
        self.transition_sequences.append(sequence)
        return sequence['success']

    # ===== STAGE 8: ADVANCED ANALYTICS INTEGRATION METHODS =====

    def _calculate_expected_goals(self, shot_data):
        """
        Stage 8: Calculate expected goals (xG) for a shot attempt.
        """
        base_xg = 0.1  # Base conversion rate
        
        # Distance factor (closer = higher xG)
        distance_factor = max(0.1, 1.0 - (shot_data.get('distance', 30) / 100))
        
        # Angle factor (better angle = higher xG)
        angle_factor = max(0.3, 1.0 - abs(shot_data.get('angle', 0)) / 90)
        
        # Shot type multiplier
        shot_type_multipliers = {
            ShotType.REBOUND: 2.5,
            ShotType.TIP_IN: 2.0,
            ShotType.ONE_TIMER: 1.8,
            ShotType.BREAKAWAY: 3.0,
            ShotType.SLAP_SHOT: 1.2,
            ShotType.WRIST_SHOT: 1.0,
            ShotType.SNAP_SHOT: 1.1,
            ShotType.BACKHAND: 0.8,
            ShotType.WRAPAROUND: 0.6
        }
        
        shot_type = shot_data.get('shot_type', ShotType.WRIST_SHOT)
        type_multiplier = shot_type_multipliers.get(shot_type, 1.0)
        
        # Traffic factor (more traffic = higher xG for deflections, lower for clean shots)
        traffic = shot_data.get('traffic', 0)
        if shot_type in [ShotType.TIP_IN, ShotType.DEFLECTION]:
            traffic_factor = 1.0 + (traffic * 0.3)
        else:
            traffic_factor = max(0.7, 1.0 - (traffic * 0.2))
        
        # Rush factor (rush shots are slightly easier)
        rush_factor = 1.3 if shot_data.get('rush', False) else 1.0
        
        # Situational factor
        situation_multipliers = {
            SpecialSituation.POWER_PLAY: 1.4,
            SpecialSituation.PENALTY_KILL: 0.6,
            SpecialSituation.FOUR_ON_FOUR: 1.2,
            SpecialSituation.THREE_ON_THREE: 1.5,
            SpecialSituation.EVEN_STRENGTH: 1.0
        }
        
        situation_factor = situation_multipliers.get(self.current_situation, 1.0)
        
        # Calculate final xG
        expected_goals = (base_xg * distance_factor * angle_factor * 
                         type_multiplier * traffic_factor * rush_factor * situation_factor)
        
        return min(0.8, max(0.01, expected_goals))  # Cap between 1% and 80%

    def _update_win_probability(self):
        """
        Stage 8: Update real-time win probability based on current game state.
        """
        # Base probability from score differential
        score_diff = self.home_score - self.away_score
        time_remaining = self.clock + (1200 * (3 - self.period))
        
        # Score differential impact (improved sigmoid function)
        if score_diff == 0:
            score_factor = 0.5  # Tied game
        else:
            # Use tanh for better score differential handling
            score_factor = 0.5 + (math.tanh(score_diff * 0.7) * 0.4)
        
        # Time remaining impact
        time_factor = time_remaining / 3600  # Normalize to game length
        
        # Momentum factor
        momentum_values = {
            GameMomentum.HEAVILY_FAVORING_HOME: 0.7,
            GameMomentum.FAVORING_HOME: 0.6,
            GameMomentum.SLIGHTLY_FAVORING_HOME: 0.55,
            GameMomentum.NEUTRAL: 0.5,
            GameMomentum.SLIGHTLY_FAVORING_AWAY: 0.45,
            GameMomentum.FAVORING_AWAY: 0.4,
            GameMomentum.HEAVILY_FAVORING_AWAY: 0.3
        }
        
        momentum_factor = momentum_values.get(self.momentum, 0.5)
        
        # Special situations impact
        special_teams_factor = 0.5  # Default neutral
        if self.current_situation == SpecialSituation.POWER_PLAY:
            special_teams_factor = 0.65 if len(self.home_penalties) < len(self.away_penalties) else 0.35
        
        # Combine factors (weighted average)
        weights = {
            'score': 0.4,
            'time': 0.2,
            'momentum': 0.25,
            'special_teams': 0.15
        }
        
        win_prob = (score_factor * weights['score'] + 
                   (1.0 - time_factor) * weights['time'] +  # Less time = more certainty
                   momentum_factor * weights['momentum'] +
                   special_teams_factor * weights['special_teams'])
        
        self.win_probability = max(0.01, min(0.99, win_prob))
        
        # Update prediction model history
        self.prediction_models[AnalyticsModel.WIN_PROBABILITY]['history'].append({
            'time': self.clock,
            'period': self.period,
            'probability': self.win_probability,
            'score_home': self.home_score,
            'score_away': self.away_score
        })

    def _calculate_player_war(self, player):
        """
        Stage 8: Calculate Wins Above Replacement (WAR) for a player.
        """
        if player.id not in self.game_stats:
            return 0.0
        
        stats = self.game_stats[player.id]
        replacement_level = self.player_war_tracking[player.id]['replacement_level']
        
        # Offensive contribution
        offensive_war = ((stats['g'] * 3 + stats['a'] * 2) * 0.1) - replacement_level
        
        # Defensive contribution (more complex, based on possession metrics)
        defensive_war = ((stats['takeaways'] - stats['giveaways']) * 0.05 +
                        stats['blocked_shots'] * 0.02 +
                        stats['hits'] * 0.01) - (replacement_level * 0.5)
        
        # Special teams contribution
        special_teams_war = (stats['power_play_goals'] * 0.15 +
                           stats['short_handed_goals'] * 0.25) - (replacement_level * 0.2)
        
        # Ice time factor (more ice time = more opportunity for impact)
        ice_time_factor = stats.get('ice_time', 1000) / 1200  # Normalize to full game
        
        total_war = (offensive_war + defensive_war + special_teams_war) * ice_time_factor
        
        # Update tracking
        self.player_war_tracking[player.id]['offense_war'] = offensive_war
        self.player_war_tracking[player.id]['defense_war'] = defensive_war
        self.player_war_tracking[player.id]['special_teams_war'] = special_teams_war
        self.player_war_tracking[player.id]['total_war'] = total_war
        
        return total_war

    def _analyze_clutch_performance(self, player, event_type, success):
        """
        Stage 8: Analyze and track clutch performance in high-leverage situations.
        """
        # Determine if this is a clutch situation
        is_clutch = (
            self.clock < 120 or  # Final 2 minutes
            abs(self.home_score - self.away_score) <= 1 or  # Close game
            self.current_situation in [SpecialSituation.POWER_PLAY, SpecialSituation.PENALTY_KILL] or
            self.period >= 3  # Third period or overtime
        )
        
        if not is_clutch:
            return
        
        # Calculate leverage factor (how much this situation affects win probability)
        leverage_factor = 1.0
        if self.clock < 60:  # Final minute
            leverage_factor = 2.0
        elif abs(self.home_score - self.away_score) == 0:  # Tied game
            leverage_factor = 1.5
        elif self.period > 3:  # Overtime
            leverage_factor = 3.0
        
        # Track clutch situation
        clutch_event = {
            'player_id': player.id,
            'event_type': event_type,
            'success': success,
            'leverage': leverage_factor,
            'time': self.clock,
            'period': self.period,
            'score_diff': abs(self.home_score - self.away_score)
        }
        
        self.clutch_situations.append(clutch_event)
        
        # Update player clutch stats
        if success:
            self.game_stats[player.id]['clutch_performance'] += leverage_factor
            
            # Update team clutch stats - determine team by checking rosters
            if player in self.home_team.roster:
                team_stats = self.team_stats[self.home_team.team_name]
            else:
                team_stats = self.team_stats[self.away_team.team_name]
            team_stats['clutch_success'] += 1
        
        # Update total clutch moments for team
        if player in self.home_team.roster:
            team_stats = self.team_stats[self.home_team.team_name]
        else:
            team_stats = self.team_stats[self.away_team.team_name]
        team_stats['clutch_moments'] += 1

    def _predict_lineup_optimization(self):
        """
        Stage 8: Use analytics to suggest optimal line combinations.
        """
        optimizations = {}
        
        # Analyze current line performance
        for team in [self.home_team, self.away_team]:
            team_optimizations = {}
            
            # Get current lines (simplified - assuming we track line combinations)
            # In a real implementation, this would analyze actual line performance
            
            # Suggest changes based on:
            # 1. Chemistry ratings
            # 2. Situational performance
            # 3. Fatigue levels
            # 4. Matchup advantages
            
            # For now, create basic optimization suggestions
            team_optimizations['line_changes'] = []
            team_optimizations['special_teams'] = []
            team_optimizations['defensive_pairs'] = []
            
            optimizations[team.team_name] = team_optimizations
        
        self.lineup_analytics = optimizations
        return optimizations

    def _update_performance_trends(self, player):
        """
        Stage 8: Update performance trend analysis for players.
        """
        if player.id not in self.performance_trends:
            return
        
        current_stats = self.game_stats[player.id]
        trends = self.performance_trends[player.id]
        
        # Calculate current game performance score
        performance_score = (current_stats['g'] * 3 + 
                           current_stats['a'] * 2 + 
                           current_stats['shots_on_goal'] * 0.5 +
                           current_stats['takeaways'] * 0.3 -
                           current_stats['giveaways'] * 0.5)
        
        # Add to recent games (in a real implementation, this would be persistent)
        trends['recent_games'].append(performance_score)
        
        # Keep only last few games (simulate game history)
        if len(trends['recent_games']) > 5:
            trends['recent_games'].pop(0)
        
        # Analyze trend direction
        if len(trends['recent_games']) >= 3:
            recent_avg = sum(trends['recent_games'][-3:]) / 3
            older_avg = sum(trends['recent_games'][:-3]) / max(1, len(trends['recent_games']) - 3)
            
            if recent_avg > older_avg * 1.2:
                trends['trend_direction'] = TrendDirection.HOT_STREAK
                trends['hot_streak'] = True
                trends['cold_streak'] = False
            elif recent_avg < older_avg * 0.8:
                trends['trend_direction'] = TrendDirection.COLD_STREAK
                trends['hot_streak'] = False
                trends['cold_streak'] = True
            else:
                trends['trend_direction'] = TrendDirection.STABLE
                trends['hot_streak'] = False
                trends['cold_streak'] = False

    def _generate_analytics_report(self):
        """
        Stage 8: Generate comprehensive analytics report for the game.
        """
        report = {
            'game_summary': {
                'final_score': f"{self.home_score}-{self.away_score}",
                'total_shots': sum(self.team_stats[team]['shots_on_goal'] for team in self.team_stats),
                'total_expected_goals': sum(self.team_stats[team]['expected_goals_for'] for team in self.team_stats),
                'momentum_shifts': len(self.momentum_history),
                'clutch_situations': len(self.clutch_situations)
            },
            'team_analytics': {},
            'player_analytics': {},
            'predictive_accuracy': {},
            'key_insights': []
        }
        
        # Team analytics
        for team_name, stats in self.team_stats.items():
            report['team_analytics'][team_name] = {
                'expected_goals': stats['expected_goals_for'],
                'goals_above_expected': stats['goals_above_expected'],
                'win_probability_final': self.win_probability if team_name is self.home_team.team_name else 1 - self.win_probability,
                'clutch_rating': stats['clutch_rating']
            }
        
        # Top player performances
        top_performers = sorted(
            [(p_id, self.game_stats[p_id]) for p_id in self.game_stats],
            key=lambda x: x[1]['g'] + x[1]['a'] + x[1]['war'],
            reverse=True
        )[:5]
        
        for player_id, stats in top_performers:
            report['player_analytics'][player_id] = {
                'points': stats['g'] + stats['a'],
                'war': stats['war'],
                'expected_goals': stats['expected_goals'],
                'clutch_factor': stats['clutch_factor']
            }
        
        return report

    # ===== STAGE 9: SITUATIONAL AWARENESS & AI METHODS =====

    def _analyze_situational_context(self):
        """
        Stage 9: Analyze current game context and update situational awareness.
        """
        previous_context = self.situational_awareness['current_context']
        
        # Determine current situational context
        new_context = self._determine_situational_context()
        
        # Update context if changed
        if new_context != previous_context:
            self.situational_awareness['context_history'].append({
                'previous': previous_context,
                'new': new_context,
                'time': self.clock,
                'period': self.period,
                'trigger': self._identify_context_trigger(previous_context, new_context)
            })
            
            self.situational_awareness['current_context'] = new_context
            
            # Update stats safely
            home_team_name = self.home_team.team_name
            if home_team_name in self.team_stats and 'situational_context_switches' in self.team_stats[home_team_name]:
                self.team_stats[home_team_name]['situational_context_switches'] += 1
            
            # Trigger AI response to context change
            self._ai_respond_to_context_change(previous_context, new_context)

    def _determine_situational_context(self):
        """
        Stage 9: Determine the current situational context based on game state.
        """
        # Late game situations (last 5 minutes of 3rd period or OT)
        if self.period >= 3 and self.clock <= 300:
            score_diff = self.home_score - self.away_score
            if score_diff == 0:
                return SituationalContext.OVERTIME_SITUATION if self.period > 3 else SituationalContext.CLOSE_GAME_LATE
            elif abs(score_diff) == 1:
                return SituationalContext.TRAILING_LATE if score_diff < 0 else SituationalContext.LEADING_LATE
            elif self.clock <= 120 and abs(score_diff) <= 2:  # Last 2 minutes, within 2 goals
                return SituationalContext.DESPERATION_TIME
        
        # Special teams situations
        if self.current_situation == SpecialSituation.POWER_PLAY:
            return SituationalContext.POWER_PLAY_OPPORTUNITY
        elif self.current_situation == SpecialSituation.PENALTY_KILL:
            return SituationalContext.PENALTY_KILL_SITUATION
        
        # Period boundaries
        if self.clock >= 1140:  # First minute of period
            return SituationalContext.PERIOD_START
        elif self.clock <= 60:  # Last minute of period
            return SituationalContext.PERIOD_END
        
        # Momentum-based contexts
        momentum_index = list(GameMomentum).index(self.momentum)
        if momentum_index <= 1:  # Heavily favoring one team
            return SituationalContext.DOMINANT_PERFORMANCE
        elif abs(momentum_index - 3) >= 2:  # Significant momentum
            return SituationalContext.MOMENTUM_SHIFT
        
        # Default contexts
        if self.period == 1 and self.clock >= 600:  # First half of first period
            return SituationalContext.GAME_OPENING
        
        return SituationalContext.GAME_OPENING  # Default fallback

    def _ai_respond_to_context_change(self, previous_context, new_context):
        """
        Stage 9: AI system responds intelligently to situational context changes.
        """
        # Calculate confidence in context recognition
        confidence = self._calculate_context_confidence(new_context)
        self.situational_awareness['context_confidence'] = confidence
        
        # Determine appropriate AI decision based on context
        decision = self._make_contextual_decision(new_context, confidence)
        
        if decision:
            self._execute_ai_decision(decision, confidence)
            
            # Track decision success for learning
            self.ai_decision_engine['decision_history'].append({
                'context': new_context,
                'decision': decision,
                'confidence': confidence,
                'time': self.clock,
                'period': self.period
            })

    def _make_contextual_decision(self, context, confidence):
        """
        Stage 9: Make intelligent coaching decision based on situational context.
        """
        # Confidence level mapping for comparison
        confidence_levels = {
            AIConfidenceLevel.VERY_LOW: 1,
            AIConfidenceLevel.LOW: 2,
            AIConfidenceLevel.MODERATE: 3,
            AIConfidenceLevel.HIGH: 4,
            AIConfidenceLevel.VERY_HIGH: 5,
            AIConfidenceLevel.CERTAIN: 6
        }
        
        # Only make decisions if confidence is sufficient
        if confidence_levels[confidence] < confidence_levels[AIConfidenceLevel.MODERATE]:
            return None
        
        decisions = []
        
        # Context-specific decision logic
        if context == SituationalContext.TRAILING_LATE:
            if confidence_levels[confidence] >= confidence_levels[AIConfidenceLevel.HIGH]:
                decisions.extend([
                    {'type': AIDecisionType.GOALIE_PULL, 'priority': 0.9},
                    {'type': AIDecisionType.TACTICAL_SHIFT, 'strategy': AdaptiveStrategy.DESPERATION_MODE, 'priority': 0.8},
                    {'type': AIDecisionType.TIMEOUT_CALL, 'priority': 0.7}
                ])
        
        elif context == SituationalContext.LEADING_LATE:
            decisions.extend([
                {'type': AIDecisionType.TACTICAL_SHIFT, 'strategy': AdaptiveStrategy.DEFENSIVE_SHELL, 'priority': 0.8},
                {'type': AIDecisionType.LINE_CHANGE, 'focus': 'defensive', 'priority': 0.7}
            ])
        
        elif context == SituationalContext.POWER_PLAY_OPPORTUNITY:
            decisions.extend([
                {'type': AIDecisionType.SPECIAL_TEAMS_ADJUSTMENT, 'unit': 'power_play', 'priority': 0.9},
                {'type': AIDecisionType.TACTICAL_SHIFT, 'strategy': AdaptiveStrategy.AGGRESSIVE_FORECHECKING, 'priority': 0.6}
            ])
        
        elif context == SituationalContext.MOMENTUM_SHIFT:
            momentum_favors_home = list(GameMomentum).index(self.momentum) < 3
            if momentum_favors_home:
                decisions.append({'type': AIDecisionType.MOMENTUM_RESPONSE, 'action': 'capitalize', 'priority': 0.7})
            else:
                decisions.append({'type': AIDecisionType.MOMENTUM_RESPONSE, 'action': 'counter', 'priority': 0.8})
        
        # Return highest priority decision
        if decisions:
            return max(decisions, key=lambda x: x['priority'])
        
        return None

    def _execute_ai_decision(self, decision, confidence):
        """
        Stage 9: Execute AI coaching decision with confidence-based implementation.
        """
        decision_type = decision['type']
        
        # Adjust execution based on confidence
        execution_strength = self._calculate_execution_strength(confidence)
        
        # Track the decision safely
        home_team_name = self.home_team.team_name
        if home_team_name in self.team_stats and 'ai_decisions_made' in self.team_stats[home_team_name]:
            self.team_stats[home_team_name]['ai_decisions_made'] += 1
        
        # Execute specific decision types
        if decision_type == AIDecisionType.TACTICAL_SHIFT:
            self._execute_tactical_shift(decision.get('strategy'), execution_strength)
        elif decision_type == AIDecisionType.LINE_CHANGE:
            self._execute_intelligent_line_change(decision.get('focus'), execution_strength)
        elif decision_type == AIDecisionType.TIMEOUT_CALL:
            self._execute_strategic_timeout(execution_strength)
        elif decision_type == AIDecisionType.MOMENTUM_RESPONSE:
            self._execute_momentum_response(decision.get('action'), execution_strength)
        
        # Update AI learning based on decision execution
        self._update_ai_learning(decision, execution_strength)

    def _execute_tactical_shift(self, strategy, strength):
        """
        Stage 9: Execute tactical strategy shift with AI-driven adjustments.
        """
        if not strategy:
            return
        
        # Update adaptive strategy
        previous_strategy = self.adaptive_strategy['current_strategy']
        self.adaptive_strategy['current_strategy'] = strategy
        self.adaptive_strategy['strategy_history'].append({
            'from': previous_strategy,
            'to': strategy,
            'strength': strength,
            'time': self.clock
        })
        
        # Apply strategy effects to team performance
        strategy_modifier = self._get_strategy_modifier(strategy, strength)
        
        # Update team stats safely
        home_team_name = self.home_team.team_name
        if home_team_name in self.team_stats:
            if 'adaptive_strategy_changes' in self.team_stats[home_team_name]:
                self.team_stats[home_team_name]['adaptive_strategy_changes'] += 1
            if 'tactical_adaptation_rate' in self.team_stats[home_team_name]:
                self.team_stats[home_team_name]['tactical_adaptation_rate'] += strength

    def _get_strategy_modifier(self, strategy, strength):
        """
        Stage 9: Get performance modifiers for adaptive strategies.
        """
        base_modifiers = {
            AdaptiveStrategy.AGGRESSIVE_FORECHECKING: {'offensive': 1.15, 'defensive': 0.95, 'fatigue': 1.1},
            AdaptiveStrategy.DEFENSIVE_SHELL: {'offensive': 0.85, 'defensive': 1.2, 'fatigue': 0.9},
            AdaptiveStrategy.BALANCED_ATTACK: {'offensive': 1.0, 'defensive': 1.0, 'fatigue': 1.0},
            AdaptiveStrategy.HIGH_TEMPO: {'offensive': 1.1, 'defensive': 0.9, 'fatigue': 1.2},
            AdaptiveStrategy.DESPERATION_MODE: {'offensive': 1.3, 'defensive': 0.7, 'fatigue': 1.3}
        }
        
        modifiers = base_modifiers.get(strategy, {'offensive': 1.0, 'defensive': 1.0, 'fatigue': 1.0})
        
        # Adjust based on execution strength
        for key in modifiers:
            if key != 'fatigue':
                modifiers[key] = 1.0 + (modifiers[key] - 1.0) * strength
        
        return modifiers

    def _update_ai_learning(self, decision, execution_strength):
        """
        Stage 9: Update AI learning patterns based on decision outcomes.
        """
        # Create learning entry
        learning_entry = {
            'decision': decision,
            'execution_strength': execution_strength,
            'context': self.situational_awareness['current_context'],
            'game_state': {
                'score_diff': self.home_score - self.away_score,
                'time_remaining': self.clock + (1200 * (3 - self.period)),
                'momentum': self.momentum,
                'situation': self.current_situation
            },
            'timestamp': self.clock
        }
        
        # Store in learning database
        decision_key = decision['type'].value
        if decision_key not in self.ai_learning['pattern_database']:
            self.ai_learning['pattern_database'][decision_key] = []
        
        self.ai_learning['pattern_database'][decision_key].append(learning_entry)
        
        # Update learning improvements tracker safely
        home_team_name = self.home_team.team_name
        if home_team_name in self.team_stats and 'ai_learning_improvements' in self.team_stats[home_team_name]:
            self.team_stats[home_team_name]['ai_learning_improvements'] += 1

    def _calculate_context_confidence(self, context):
        """
        Stage 9: Calculate AI confidence in situational context recognition.
        """
        base_confidence = AIConfidenceLevel.MODERATE
        
        # Increase confidence for clear-cut situations
        high_confidence_contexts = [
            SituationalContext.POWER_PLAY_OPPORTUNITY,
            SituationalContext.PENALTY_KILL_SITUATION,
            SituationalContext.OVERTIME_SITUATION
        ]
        
        if context in high_confidence_contexts:
            base_confidence = AIConfidenceLevel.HIGH
        
        # Adjust based on game state clarity
        score_diff = abs(self.home_score - self.away_score)
        time_factor = min(self.clock / 1200, 1.0)  # Confidence increases as game progresses
        
        if score_diff >= 3:  # Clear lead
            base_confidence = AIConfidenceLevel.HIGH
        elif score_diff == 0 and self.clock <= 300:  # Tie game, late
            base_confidence = AIConfidenceLevel.VERY_HIGH
        
        return base_confidence

    def _calculate_execution_strength(self, confidence):
        """
        Stage 9: Calculate execution strength based on AI confidence.
        """
        confidence_values = {
            AIConfidenceLevel.VERY_LOW: 0.3,
            AIConfidenceLevel.LOW: 0.5,
            AIConfidenceLevel.MODERATE: 0.7,
            AIConfidenceLevel.HIGH: 0.9,
            AIConfidenceLevel.VERY_HIGH: 1.0,
            AIConfidenceLevel.CERTAIN: 1.0
        }
        
        return confidence_values.get(confidence, 0.7)

    def _identify_context_trigger(self, previous_context, new_context):
        """
        Stage 9: Identify what triggered the context change for learning.
        """
        triggers = {
            (SituationalContext.GAME_OPENING, SituationalContext.POWER_PLAY_OPPORTUNITY): 'penalty_taken',
            (SituationalContext.CLOSE_GAME_LATE, SituationalContext.TRAILING_LATE): 'goal_against',
            (SituationalContext.LEADING_LATE, SituationalContext.CLOSE_GAME_LATE): 'goal_against',
            (SituationalContext.MOMENTUM_SHIFT, SituationalContext.DOMINANT_PERFORMANCE): 'sustained_pressure'
        }
        
        return triggers.get((previous_context, new_context), 'unknown')

    def _execute_intelligent_line_change(self, focus, strength):
        """
        Stage 9: Execute AI-driven intelligent line changes.
        """
        if focus == 'defensive':
            # Prioritize defensive players
            self.team_stats[self.home_team.team_name]['coaching_intervention_success'] += strength * 0.1
        elif focus == 'offensive':
            # Prioritize offensive players
            self.team_stats[self.home_team.team_name]['coaching_intervention_success'] += strength * 0.15
        
        # Force a line change with AI considerations
        self._select_starting_lines()

    def _execute_strategic_timeout(self, strength):
        """
        Stage 9: Execute strategic timeout with AI reasoning.
        """
        # Implement timeout logic (simplified for now)
        self.team_stats[self.home_team.team_name]['intelligent_timeout_usage'] += 1
        
        # Timeout effects: momentum reset, fatigue recovery (both teams --
        # a timeout is a rest for everyone on the benches).
        self.momentum = GameMomentum.NEUTRAL

        # Restore energy for both teams on the shared pool:
        # TIMEOUT_RECOVERY x stamina-blend mult x execution strength
        # (the shared timeout decision; AdvGS has no timeout state).
        try:
            from condition_system import (TIMEOUT_RECOVERY as _tor,
                                          fatigue_recovery_mult as _frm,
                                          get_game_energy as _ge_to)
        except Exception:
            _tor = _frm = _ge_to = None
        for player in self.home_team.roster + self.away_team.roster:
            if player.primary_position == PlayerPosition.GOALIE:
                continue
            if _tor is not None:
                self._set_energy(player, min(
                    float(getattr(player, "_energy_ceiling", 100.0)
                          or 100.0),
                    _ge_to(player) + _tor * _frm(player) * strength))
            else:
                current_fatigue = self.player_fatigue.get(player.id, 80)
                self._set_energy(player,
                                 min(100, current_fatigue + (strength * 15)))

    def _execute_momentum_response(self, action, strength):
        """
        Stage 9: Execute AI response to momentum shifts.
        """
        home_team_name = self.home_team.team_name
        if action == 'capitalize':
            # Take advantage of positive momentum
            if home_team_name in self.team_stats and 'momentum_response_effectiveness' in self.team_stats[home_team_name]:
                self.team_stats[home_team_name]['momentum_response_effectiveness'] += strength * 0.2
        elif action == 'counter':
            # Counter negative momentum
            if home_team_name in self.team_stats and 'momentum_response_effectiveness' in self.team_stats[home_team_name]:
                self.team_stats[home_team_name]['momentum_response_effectiveness'] += strength * 0.15
            
            # Slight momentum adjustment toward neutral
            current_momentum_index = list(GameMomentum).index(self.momentum)
            if current_momentum_index > 3:  # Favoring away
                new_index = current_momentum_index - 1
                self.momentum = list(GameMomentum)[new_index]

# =============================================================================
# STAGE 9: SITUATIONAL AWARENESS & AI
# =============================================================================

# =============================================================================
# STAGE 9: SITUATIONAL AWARENESS & AI
# =============================================================================

# ===== STAGE 9: SITUATIONAL AWARENESS & AI ENUMS =====

class AIDecisionType(Enum):
    """Types of AI decisions that can be made during gameplay."""
    TIMEOUT_CALL = "timeout_call"
    LINE_CHANGE = "line_change" 
    GOALIE_PULL = "goalie_pull"
    TACTICAL_SHIFT = "tactical_shift"
    SPECIAL_TEAMS_ADJUSTMENT = "special_teams_adjustment"
    DEFENSIVE_STRATEGY = "defensive_strategy"
    OFFENSIVE_STRATEGY = "offensive_strategy"
    MOMENTUM_RESPONSE = "momentum_response"

class SituationalContext(Enum):
    """Contextual game situations that influence AI decision-making."""
    GAME_OPENING = "game_opening"
    PERIOD_START = "period_start"
    PERIOD_END = "period_end"
    MOMENTUM_SHIFT = "momentum_shift"
    POWER_PLAY_OPPORTUNITY = "power_play_opportunity"
    PENALTY_KILL_SITUATION = "penalty_kill_situation"
    CLOSE_GAME_LATE = "close_game_late"
    TRAILING_LATE = "trailing_late"
    LEADING_LATE = "leading_late"
    OVERTIME_SITUATION = "overtime_situation"
    DESPERATION_TIME = "desperation_time"
    DOMINANT_PERFORMANCE = "dominant_performance"

class AIConfidenceLevel(Enum):
    """AI confidence levels for decision-making."""
    VERY_LOW = "very_low"
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    VERY_HIGH = "very_high"
    CERTAIN = "certain"

class AdaptiveStrategy(Enum):
    """Adaptive strategies the AI can employ."""
    AGGRESSIVE_FORECHECKING = "aggressive_forechecking"
    DEFENSIVE_SHELL = "defensive_shell"
    BALANCED_ATTACK = "balanced_attack"
    HIGH_TEMPO = "high_tempo"
    SLOW_METHODICAL = "slow_methodical"
    SPECIAL_TEAMS_FOCUS = "special_teams_focus"
    MOMENTUM_BUILDING = "momentum_building"
    PRESSURE_RELIEF = "pressure_relief"
    LATE_GAME_MANAGEMENT = "late_game_management"
    DESPERATION_MODE = "desperation_mode"

class AILearningMode(Enum):
    """Learning modes for AI adaptation."""
    PATTERN_RECOGNITION = "pattern_recognition"
    OUTCOME_BASED = "outcome_based"
    SITUATIONAL_LEARNING = "situational_learning"
    OPPONENT_ADAPTATION = "opponent_adaptation"
    REAL_TIME_ADJUSTMENT = "real_time_adjustment"

def simulate_game(home_team: Team, away_team: Team):
    """
    Initializes and runs a GameSim instance, returning the results.
    """
    sim = GameSim(home_team, away_team)
    return sim.run()

# ================================
# STAGE 10: MACHINE LEARNING & PERFORMANCE PREDICTION
# ================================

class MLModelType(Enum):
    """Types of machine learning models for different predictions."""
    PLAYER_DEVELOPMENT = "player_development"
    PERFORMANCE_REGRESSION = "performance_regression"
    INJURY_PREDICTION = "injury_prediction"
    GAME_OUTCOME = "game_outcome"
    SEASON_PROJECTION = "season_projection"
    TRADE_VALUE = "trade_value"
    LINEUP_OPTIMIZATION = "lineup_optimization"

class PredictionAccuracy(Enum):
    """Confidence levels for ML predictions."""
    VERY_LOW = "very_low"
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    VERY_HIGH = "very_high"
    CERTAIN = "certain"

class DevelopmentPhase(Enum):
    """Player career development phases."""
    PROSPECT = "prospect"
    DEVELOPING = "developing"
    PRIME_EARLY = "prime_early"
    PRIME_PEAK = "prime_peak"
    PRIME_LATE = "prime_late"
    DECLINING = "declining"
    VETERAN = "veteran"

class PerformanceMetric(Enum):
    """Advanced ML performance metrics."""
    EXPECTED_PERFORMANCE = "expected_performance"
    REGRESSION_COEFFICIENT = "regression_coefficient"
    DEVELOPMENT_TRAJECTORY = "development_trajectory"
    INJURY_RISK_FACTOR = "injury_risk_factor"
    CLUTCH_RELIABILITY = "clutch_reliability"
    CONSISTENCY_INDEX = "consistency_index"
    POTENTIAL_REALIZATION = "potential_realization"
    CAREER_VALUE_PROJECTION = "career_value_projection"

class OptimizationTarget(Enum):
    """Optimization targets for ML algorithms."""
    MAXIMIZE_WINS = "maximize_wins"
    MAXIMIZE_GOALS = "maximize_goals"
    MINIMIZE_GOALS_AGAINST = "minimize_goals_against"
    MAXIMIZE_CORSI = "maximize_corsi"
    OPTIMIZE_CHEMISTRY = "optimize_chemistry"
    BALANCE_OFFENSE_DEFENSE = "balance_offense_defense"
    MAXIMIZE_DEVELOPMENT = "maximize_development"
    OPTIMIZE_SALARY_CAP = "optimize_salary_cap"



