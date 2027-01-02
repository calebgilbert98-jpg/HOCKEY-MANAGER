#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Event-grain commentary (Item 8; original implementation).

One table (``CATEGORIES``) drives every commentary line: each event
type any generator emits (spatial / GameSim / bulk) has a category,
a priority (0-100; >=85 is a highlight) and a delay (dwell
wall-seconds at 1x).  Underneath, each event is classified into a
*subtype* derived from the payload the engine already computed
(geometry, lane pressure, shot type/location, quality, impact tier,
assists, strength, empty-net flag) and given an original commentary
line for that subtype.  One classification feeds all consumers, so
the feed text, the on-ice animation, the presentation clock and
the stat/report ledger can never disagree about what just happened:

- PBP / feed: ``ev["commentary"]`` + category/priority/delay/subtype
- visualizer: ``ev["viz_hint"]`` = {animation, focus, intensity, subtype}
- PresentationSync: dwell = delay, highlight flush = priority >= 85
- stats/reports: :class:`MicroEventLedger` aggregates counts by
  category/type/subtype plus priority highlights, and round-trips
  through plain dicts (save/MP safe).

Determinism: template choice is a stable hash of the event identity,
never the global RNG -- enriching an event cannot perturb sim outcomes,
and replaying the same event stream reproduces the same lines.
See COMMENTARY.md.
"""
from __future__ import annotations

import hashlib
import math
from typing import Any, Dict, Iterable, List, Optional

__all__ = [
    "TARGET_TYPES", "SUBTYPES", "CATEGORIES", "ALL_TYPES",
    "HIGHLIGHT_PRIORITY", "category_row", "coverage_report",
    "classify_event", "enrich_event", "commentary_for",
    "feed_line", "commentary_feed", "feed_summary",
    "MicroEventLedger", "ledger_summary",
]

TARGET_TYPES = ("pass", "shot", "save", "goal", "blocked_shot",
                "missed_shot")

# Subtype taxonomy per family.  Labels are display strings; keys are the
# stable identifiers stats/persistence use.
SUBTYPES: Dict[str, Dict[str, str]] = {
    "pass": {
        "tape_to_tape": "Tape-to-tape pass",
        "stretch_pass": "Stretch pass",
        "cross_ice_feed": "Cross-ice feed",
        "drop_pass": "Drop pass",
        "board_feed": "Board feed",
        "seam_pass": "Seam pass",
        "intercepted": "Intercepted pass",
        "broken_up": "Broken-up pass",
        "off_target": "Off-target pass",
    },
    "shot": {
        "one_timer": "One-timer",
        "point_shot": "Point shot",
        "slot_chance": "Slot chance",
        "crease_scramble": "Crease scramble",
        "wraparound_try": "Wraparound try",
        "breakaway_try": "Breakaway try",
        "tip_try": "Tip try",
        "backhand_try": "Backhand try",
        "rush_shot": "Rush shot",
        "perimeter_shot": "Perimeter shot",
    },
    "save": {
        "robbery": "Robbery save",
        "glove_stop": "Glove stop",
        "pad_stop": "Pad stop",
        "blocker_stop": "Blocker stop",
        "desperation_stop": "Desperation stop",
        "screened_stop": "Screened stop",
        "routine_stop": "Routine stop",
    },
    "goal": {
        "empty_netter": "Empty-net goal",
        "one_timer_goal": "One-timer goal",
        "tip_goal": "Tip-in goal",
        "rebound_goal": "Rebound goal",
        "wraparound_goal": "Wraparound goal",
        "breakaway_goal": "Breakaway goal",
        "slot_finish": "Slot finish",
        "point_goal": "Point-shot goal",
        "solo_effort": "Solo effort",
        "setup_finish": "Setup finish",
    },
    "blocked_shot": {
        "lane_block": "Lane block",
        "point_block": "Point block",
        "sacrifice_block": "Sacrifice block",
    },
    "missed_shot": {
        "wide_miss": "Wide miss",
        "post_miss": "Off the iron",
        "over_net_miss": "Over the net",
    },
}

# Original commentary templates.  Placeholders: {P} passer, {R} receiver,
# {I} interceptor, {S} shooter/scorer, {G} goalie, {B} blocker,
# {A} assist list.  Missing names degrade to role words, never blanks.
_TEMPLATES: Dict[str, List[str]] = {
    "tape_to_tape": [
        "{P} puts it right on {R}'s tape.",
        "Crisp puck movement -- {P} to {R}.",
        "{P} finds {R} in stride.",
    ],
    "stretch_pass": [
        "{P} stretches the ice, springing {R} with a long feed.",
        "A long outlet from {P} hits {R} at full speed.",
        "{P} goes the length of the zone to {R}.",
    ],
    "cross_ice_feed": [
        "{P} slides it across the ice to {R}.",
        "Cross-ice from {P}, and {R} takes it cleanly.",
        "{P} changes the angle of attack, feeding {R}.",
    ],
    "drop_pass": [
        "{P} leaves it behind for {R}.",
        "A neat drop from {P} to the trailing {R}.",
    ],
    "board_feed": [
        "{P} works it along the wall to {R}.",
        "Off the boards from {P}, gathered by {R}.",
    ],
    "seam_pass": [
        "{P} threads it through the seam to {R}!",
        "What a feed -- {P} splits the coverage and finds {R}.",
        "{P} picks the lane apart and hits {R} in space.",
    ],
    "intercepted": [
        "Picked off! {I} reads {P}'s pass and steps in front.",
        "{I} jumps the lane and takes {P}'s feed away.",
        "Read all the way -- {I} intercepts {P}.",
    ],
    "broken_up": [
        "{P}'s feed is knocked away before it reaches {R}.",
        "The lane closes on {P}; the pass never gets through.",
    ],
    "off_target": [
        "{P}'s pass skips past {R} and rolls away.",
        "Too far in front of {R} -- {P} misses the connection.",
    ],
    "one_timer": [
        "{S} unloads the one-timer!",
        "One-timed by {S} -- no dusting it off!",
    ],
    "point_shot": [
        "{S} lets it go from the point through traffic.",
        "A drive from the blue line by {S}.",
    ],
    "slot_chance": [
        "{S} gets a clean look from the slot!",
        "Right in the scoring area, {S} fires!",
    ],
    "crease_scramble": [
        "A scramble at the crease -- {S} jabs at it!",
        "{S} whacks at the loose puck on the doorstep!",
    ],
    "wraparound_try": [
        "{S} swings around the net and tries to tuck it in!",
        "Wraparound attempt by {S}!",
    ],
    "breakaway_try": [
        "{S} is in alone and shoots!",
        "Breakaway -- {S} bears down and lets it go!",
    ],
    "tip_try": [
        "{S} gets a stick on it in front!",
        "Tipped on the way through by {S}!",
    ],
    "backhand_try": [
        "{S} flips a backhand toward the net.",
        "Backhand try from {S}.",
    ],
    "rush_shot": [
        "{S} fires on the rush!",
        "Coming with speed, {S} shoots!",
    ],
    "perimeter_shot": [
        "{S} throws it on net from the outside.",
        "A look from distance by {S}.",
    ],
    "robbery": [
        "Robbery! {G} takes it away from {S}!",
        "{G} with a sensational stop on {S}!",
        "How did that stay out? {G} denies {S}!",
    ],
    "glove_stop": [
        "{G} snaps the glove shut on {S}.",
        "Gloved down by {G} -- {S} is turned away.",
    ],
    "pad_stop": [
        "{G} gets a pad on {S}'s shot.",
        "Kicked out by {G}; {S} can't finish.",
    ],
    "blocker_stop": [
        "{G} punches it aside with the blocker.",
        "Blocker save by {G} on {S}.",
    ],
    "desperation_stop": [
        "{G} sprawls across and somehow keeps {S} out!",
        "Desperation from {G} -- the puck stays out!",
    ],
    "screened_stop": [
        "Through a screen, {G} still finds {S}'s shot.",
        "{G} fights through traffic to stop {S}.",
    ],
    "routine_stop": [
        "{G} handles {S}'s shot without trouble.",
        "An easy stop for {G} on {S}.",
    ],
    "empty_netter": [
        "{S} slides it into the empty net.",
        "Into the vacant cage -- {S} seals it.",
    ],
    "one_timer_goal": [
        "One-timer, buried! {S} scores{A}!",
        "{S} hammers the one-timer home{A}!",
    ],
    "tip_goal": [
        "Tipped in front -- {S} redirects it home{A}!",
        "{S} gets a piece of it and it beats the goalie{A}!",
    ],
    "rebound_goal": [
        "{S} pounces on the rebound and scores{A}!",
        "Second chance, converted -- {S} cleans it up{A}!",
    ],
    "wraparound_goal": [
        "{S} wraps it around and tucks it in{A}!",
        "Around the net and in -- {S} scores{A}!",
    ],
    "breakaway_goal": [
        "In alone, {S} finishes the breakaway{A}!",
        "{S} makes no mistake on the breakaway{A}!",
    ],
    "slot_finish": [
        "{S} buries it from the slot{A}!",
        "From the scoring area, {S} picks his spot{A}!",
    ],
    "point_goal": [
        "From the point -- {S}'s drive finds its way in{A}!",
        "{S} scores from the blue line{A}!",
    ],
    "solo_effort": [
        "{S} does it all himself and scores!",
        "A solo rush ends with {S} lighting the lamp!",
    ],
    "setup_finish": [
        "{S} finishes the play{A}!",
        "Set up and finished -- {S} scores{A}!",
    ],
    "lane_block": [
        "{B} steps into the lane and blocks {S}.",
        "Blocked by {B} before it ever reaches the net.",
    ],
    "point_block": [
        "{B} gets in front of {S}'s point shot.",
        "The drive from {S} is swallowed up by {B}.",
    ],
    "sacrifice_block": [
        "{B} lays out to block {S} -- what a sacrifice!",
        "Full-extension block by {B} on {S}!",
    ],
    "wide_miss": [
        "{S} fires wide of the far post.",
        "Wide -- {S} can't find the target.",
    ],
    "post_miss": [
        "Off the iron! {S} rings it off the post!",
        "{S} beats the goalie but not the post!",
    ],
    "over_net_miss": [
        "{S} sails it over the net.",
        "Too high from {S} -- over the cage.",
    ],
}

# Visualizer animation per subtype (consumed as a hint; the visualizer
# may ignore unknown values and fall back to its family animation).
_VIZ_ANIMATION = {
    "stretch_pass": "long_flight", "cross_ice_feed": "lateral_flight",
    "seam_pass": "thread_flight", "intercepted": "pickoff",
    "drop_pass": "drop_flight", "board_feed": "wall_flight",
    "one_timer": "quick_release", "one_timer_goal": "quick_release",
    "point_shot": "point_drive", "point_goal": "point_drive",
    "robbery": "glove_flash", "desperation_stop": "sprawl",
    "empty_netter": "empty_net", "breakaway_try": "breakaway",
    "breakaway_goal": "breakaway", "wraparound_try": "wraparound",
    "wraparound_goal": "wraparound", "sacrifice_block": "layout_block",
    "post_miss": "post_ping",
}


def _name(player: Any, fallback: str) -> str:
    if player is None:
        return fallback
    if isinstance(player, str):
        return player or fallback
    if isinstance(player, dict):
        return str(player.get("full_name") or player.get("name")
                   or fallback)
    return str(getattr(player, "full_name", None)
               or getattr(player, "name", None)
               or getattr(player, "team_name", None) or fallback)


def _pid(player: Any) -> Optional[str]:
    if player is None:
        return None
    if isinstance(player, dict):
        v = player.get("id")
        return None if v is None else str(v)
    v = getattr(player, "id", None)
    return None if v is None else str(v)


def _num(value: Any, default: float = 0.0) -> float:
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _pos(value: Any):
    try:
        return float(value[0]), float(value[1])
    except (TypeError, ValueError, IndexError):
        return None


def _classify_pass(ev: Dict[str, Any]) -> str:
    if ev.get("completed", True) is False:
        if ev.get("interceptor") is not None or \
                ev.get("intervention_type") == "interception":
            return "intercepted"
        if _num(ev.get("lane_pressure")) >= 5.0:
            return "broken_up"
        return "off_target"
    kind = str(ev.get("kind") or "")
    pp, rp = _pos(ev.get("passer_pos")), _pos(ev.get("receiver_pos"))
    dx = dy = dist = 0.0
    if pp and rp:
        dx, dy = rp[0] - pp[0], rp[1] - pp[1]
        dist = math.hypot(dx, dy)
    # Direction toward the attacked net.  Spatial flips attack
    # direction each period and stamps attack_dir_home; GameSim rink
    # coords keep home attacking +x.
    attacking_home = str(ev.get("attacking_team") or "") == \
        str(ev.get("home_team") or "\0")
    home_plus = _num(ev.get("attack_dir_home"), 1.0) >= 0
    attacker_plus = home_plus if attacking_home else not home_plus
    fwd = dx if attacker_plus else -dx
    # NB: kind="cycle" is the engine's default possession pass, not a
    # board play -- only geometry (both ends near the same wall) or an
    # explicit wall kind earns board_feed, else every pass is one.
    if kind == "wall" or (pp and rp and dist and dist < 45
                          and ((pp[1] < 16 and rp[1] < 20)
                               or (pp[1] > 69 and rp[1] > 65))):
        return "board_feed"
    if ev.get("got_open") and _num(ev.get("lane_pressure")) >= 4.0:
        return "seam_pass"
    if pp and rp and fwd > 4 and abs(dy) >= 20:
        # Spatial geometry seam: cross-ice feed landing in the slot
        # area (receiver within 36 ft of the attacked net, central).
        net_x = 189.0 if attacker_plus else 11.0
        if math.hypot(net_x - rp[0], 42.5 - rp[1]) <= 36 \
                and abs(rp[1] - 42.5) <= 20:
            return "seam_pass"
    if dist >= 55 and fwd > 25:
        return "stretch_pass"
    if abs(dy) >= 28 and abs(dy) > abs(dx):
        return "cross_ice_feed"
    if fwd < -16 and dist >= 16:
        return "drop_pass"
    return "tape_to_tape"


def _loc_of(ev: Dict[str, Any]) -> str:
    """Shot location: explicit field, else rink geometry (spatial
    x/y in 0-200/0-85 coords, nets at x=11/189, centre y=42.5)."""
    loc = str(ev.get("location") or "")
    if loc:
        return loc
    x, y = ev.get("x"), ev.get("y")
    pos = _pos(ev.get("shooter_pos"))
    if (x is None or y is None) and pos:
        x, y = pos
    if x is None or y is None:
        return ""
    attacking_home = str(ev.get("attacking_team")
                         or ev.get("scoring_team") or ev.get("team")
                         or "") == str(ev.get("home_team") or "\0")
    home_plus = _num(ev.get("attack_dir_home"), 1.0) >= 0
    attacker_plus = home_plus if attacking_home else not home_plus
    net_x = 189.0 if attacker_plus else 11.0
    dist = math.hypot(net_x - _num(x), 42.5 - _num(y))
    ev.setdefault("distance", round(dist, 1))
    if dist <= 13:
        return "crease"
    if dist <= 34 and abs(_num(y) - 42.5) <= 20:
        return "low_slot" if dist <= 24 else "high_slot"
    if dist >= 55:
        return "point"
    return "perimeter"


def _classify_shot(ev: Dict[str, Any]) -> str:
    st = str(ev.get("shot_type") or "")
    loc = _loc_of(ev)
    if st == "one_timer":
        return "one_timer"
    if st == "breakaway":
        return "breakaway_try"
    if st == "wraparound" or loc == "behind_net":
        return "wraparound_try"
    if st in ("tip_in", "deflection"):
        return "tip_try"
    if st == "rebound":
        return "crease_scramble"
    if loc == "crease":
        return "crease_scramble"
    if loc in ("high_slot", "low_slot"):
        return "slot_chance"
    if loc == "point" or st == "point":
        return "point_shot"
    if st == "backhand":
        return "backhand_try"
    if st == "rush" or (_num(ev.get("distance"), 99.0) <= 32 and
                        _num(ev.get("quality")) >= 0.45):
        return "rush_shot"
    return "perimeter_shot"


def _classify_save(ev: Dict[str, Any]) -> str:
    explicit = str(ev.get("save_type") or "")
    mapped = {"glove_save": "glove_stop", "pad_save": "pad_stop",
              "blocker_save": "blocker_stop",
              "desperation_save": "desperation_stop",
              "diving_save": "desperation_stop",
              "chest_save": "routine_stop", "stick_save": "pad_stop",
              "mask_save": "desperation_stop"}
    impact = str(ev.get("impact") or "normal")
    quality = _num(ev.get("quality"), -1.0)
    if impact == "big" or ev.get("story") or quality >= 0.13:
        return "robbery"
    if explicit in mapped:
        return mapped[explicit]
    if quality >= 0.09:
        return "desperation_stop"
    if str(ev.get("shot_type") or "") in ("slap_shot",) and quality >= 0.4:
        return "screened_stop"
    if impact == "tired" or (0.0 <= quality < 0.035):
        return "routine_stop"
    # Stable variety for mid-grade stops without touching sim RNG.
    seed = f"{_pid(ev.get('goalie'))}|{_pid(ev.get('shooter'))}|{ev.get('t')}"
    pick = int(hashlib.sha1(seed.encode()).hexdigest()[:6], 16) % 3
    return ("glove_stop", "pad_stop", "blocker_stop")[pick]


def _classify_goal(ev: Dict[str, Any]) -> str:
    if ev.get("empty_net"):
        return "empty_netter"
    st = str(ev.get("shot_type") or "")
    loc = _loc_of(ev)
    assists = ev.get("assists") or []
    if st == "one_timer":
        return "one_timer_goal"
    if st in ("tip_in", "deflection"):
        return "tip_goal"
    if st == "rebound":
        return "rebound_goal"
    if st == "wraparound" or loc == "behind_net":
        return "wraparound_goal"
    if st == "breakaway":
        return "breakaway_goal"
    if loc in ("high_slot", "low_slot", "crease"):
        return "slot_finish"
    if loc == "point" or st == "point":
        return "point_goal"
    return "setup_finish" if assists else "solo_effort"


def _classify_block(ev: Dict[str, Any]) -> str:
    if str(ev.get("impact") or "") == "big" or ev.get("story"):
        return "sacrifice_block"
    if _loc_of(ev) == "point":
        return "point_block"
    sp = _pos(ev.get("shooter_pos"))
    if sp:
        attacking_home = str(ev.get("attacking_team")
                             or ev.get("team") or "") == \
            str(ev.get("home_team") or "\0")
        home_plus = _num(ev.get("attack_dir_home"), 1.0) >= 0
        attacker_plus = home_plus if attacking_home else not home_plus
        net_x = 189.0 if attacker_plus else 11.0
        if abs(net_x - sp[0]) >= 55:
            return "point_block"
    return "lane_block"


def _classify_miss(ev: Dict[str, Any]) -> str:
    hint = str(ev.get("miss_kind") or ev.get("outcome_detail") or "")
    if "post" in hint or "iron" in hint:
        return "post_miss"
    if "over" in hint or "high" in hint:
        return "over_net_miss"
    return "wide_miss"


_CLASSIFIERS = {
    "pass": _classify_pass, "shot": _classify_shot,
    "save": _classify_save, "goal": _classify_goal,
    "blocked_shot": _classify_block, "missed_shot": _classify_miss,
}

_INTENSITY = {
    "robbery": 3, "seam_pass": 2, "intercepted": 2, "slot_chance": 2,
    "breakaway_try": 3, "breakaway_goal": 3, "one_timer_goal": 2,
    "sacrifice_block": 2, "post_miss": 2, "desperation_stop": 2,
    "routine_stop": 0, "tape_to_tape": 0, "board_feed": 0,
    "perimeter_shot": 0, "empty_netter": 1,
}


# ----------------------------------------------------------------------
# Item 8: table-driven commentary categories.
#
# Every event type any generator emits (spatial / GameSim / bulk) has
# one row here: category (feed grouping), priority (0-100; >=85 is a
# highlight that flushes the routine queue and presents in
# fast-forward), delay_s (minimum wall-seconds the line stays newest
# at 1x -- the PresentationSync dwell).  Subtype intensity nudges both
# (+2 priority / +0.05s per intensity point, capped).  All lines are
# original to this project; variant choice is hash-deterministic.
# ----------------------------------------------------------------------

HIGHLIGHT_PRIORITY = 85

# type -> (category, priority, delay_s)
CATEGORIES: Dict[str, Any] = {
    "game_start": ("ceremony", 70, 0.9),
    "period_start": ("ceremony", 86, 0.8),
    "period_end": ("ceremony", 87, 1.0),
    "game_end": ("ceremony", 92, 1.5),
    "goal": ("scoring", 100, 1.6),
    "shootout_goal": ("shootout", 96, 1.4),
    "penalty_shot": ("scoring", 95, 1.2),
    "shootout_attempt": ("shootout", 90, 1.1),
    "shootout_start": ("shootout", 84, 0.9),
    "shootout_end": ("shootout", 91, 1.2),
    "milestone": ("milestone", 88, 0.9),
    "fight": ("physical", 90, 1.4),
    "brawl": ("physical", 93, 1.4),
    "injury": ("physical", 85, 1.0),
    "penalty": ("discipline", 75, 0.85),
    "delayed_penalty": ("discipline", 72, 0.7),
    "power_play_start": ("special_teams", 68, 0.65),
    "penalty_expired": ("special_teams", 45, 0.45),
    "goalie_pulled": ("bench", 78, 0.8),
    "delayed_extra_attacker": ("bench", 76, 0.75),
    "goalie_back": ("bench", 55, 0.55),
    "goalie_change": ("bench", 66, 0.7),
    "timeout": ("bench", 62, 0.65),
    "coach_order": ("bench", 70, 0.8),
    "tactics_change": ("bench", 58, 0.6),
    "save": ("goaltending", 62, 0.6),
    "goalie_freeze": ("goaltending", 50, 0.55),
    "shot": ("chance", 55, 0.5),
    "blocked_shot": ("chance", 52, 0.45),
    "missed_shot": ("chance", 50, 0.45),
    "hit": ("physical", 48, 0.6),
    "battle": ("possession", 38, 0.28),
    "turnover": ("possession", 44, 0.38),
    "pass": ("possession", 30, 0.29),
    "zone_entry": ("transition", 40, 0.34),
    "entry": ("transition", 40, 0.34),
    "dump_in": ("transition", 34, 0.30),
    "chip_out": ("transition", 32, 0.28),
    "clear": ("transition", 36, 0.32),
    "regroup": ("transition", 33, 0.29),
    "faceoff": ("stoppage", 42, 0.50),
    "icing": ("stoppage", 56, 0.6),
    "offside": ("stoppage", 54, 0.6),
    "delayed_offside_tagup": ("stoppage", 46, 0.45),
    "puck_over_glass": ("stoppage", 57, 0.6),
    "line_change": ("bench", 22, 0.24),
    "controversy": ("discipline", 74, 0.8),
    "missed_call": ("discipline", 76, 0.8),
    "statement_goal": ("scoring", 92, 1.2),
    "receipt_open": ("physical", 72, 0.8),
    "sim_error": ("system", 99, 1.2),
    "skate": ("silent", 0, 0.0),
}

ALL_TYPES = tuple(CATEGORIES)

# Subtypes + original variant lines for every non-micro family, plus
# strength/OT goal subtypes.  Placeholders are filled by
# commentary_for; missing payload degrades to role/team words.
_EXTRA_SUBTYPES: Dict[str, Dict[str, str]] = {
    "goal": {"pp_goal": "Power-play goal",
             "sh_goal": "Short-handed goal",
             "ot_goal": "Overtime winner"},
    "game_start": {"puck_drop": "Puck drop"},
    "period_start": {"period_open": "Period start",
                     "ot_open": "Overtime start"},
    "period_end": {"period_close": "Period end"},
    "game_end": {"final": "Final"},
    "faceoff": {"centre_draw": "Centre-ice draw",
                "zone_draw": "Zone draw",
                "clean_win": "Clean faceoff win"},
    "hit": {"big_hit": "Big hit", "rub_out": "Rub-out",
            "open_ice_hit": "Open-ice hit"},
    "penalty": {"minor_penalty": "Minor penalty",
                "double_minor": "Double minor",
                "major_penalty": "Major penalty"},
    "delayed_penalty": {"delayed_call": "Delayed penalty"},
    "power_play_start": {"pp_start": "Power play"},
    "penalty_expired": {"penalty_done": "Penalty expired"},
    "zone_entry": {"controlled_entry": "Controlled entry",
                   "dump_entry": "Dump-in entry",
                   "chip_entry": "Chip-in entry"},
    "entry": {"controlled_entry": "Controlled entry",
              "dump_entry": "Dump-in entry",
              "chip_entry": "Chip-in entry"},
    "dump_in": {"dump_and_chase": "Dump and chase"},
    "chip_out": {"chip_out_play": "Chip out"},
    "clear": {"zone_clear": "Zone clear"},
    "regroup": {"regroup_play": "Regroup"},
    "turnover": {"takeaway": "Takeaway",
                 "forced_turnover": "Forced turnover"},
    "battle": {"battle_won": "Board battle won",
               "battle_joined": "Board battle"},
    "icing": {"icing_call": "Icing"},
    "offside": {"offside_call": "Offside",
                "intentional_offside": "Intentional offside"},
    "delayed_offside_tagup": {"tagup": "Tag-up"},
    "puck_over_glass": {"over_glass": "Puck over glass"},
    "goalie_freeze": {"freeze": "Goalie freeze"},
    "goalie_pulled": {"extra_attacker": "Goalie pulled",
                      "delayed_pull": "Delayed-penalty pull"},
    "delayed_extra_attacker": {"delayed_pull": "Delayed pull"},
    "goalie_back": {"goalie_return": "Goalie returns"},
    "goalie_change": {"relief_goalie": "Goalie change"},
    "timeout": {"bench_timeout": "Timeout"},
    "line_change": {"forward_change": "Forward change",
                    "defence_change": "Defence change",
                    "unit_change": "Line change"},
    "fight": {"gloves_off": "Fight"},
    "brawl": {"line_brawl": "Line brawl"},
    "milestone": {"hat_trick": "Hat trick",
                  "hat_trick_watch": "Hat-trick watch",
                  "shutout_bid": "Shutout bid",
                  "milestone_mark": "Milestone"},
    "injury": {"player_hurt": "Injury"},
    "penalty_shot": {"penalty_shot_awarded": "Penalty shot"},
    "shootout_start": {"shootout_open": "Shootout"},
    "shootout_attempt": {"shootout_scored": "Shootout goal",
                         "shootout_stopped": "Shootout stop"},
    "shootout_goal": {"shootout_winner": "Shootout winner"},
    "shootout_end": {"shootout_final": "Shootout final"},
    "coach_order": {"bench_order": "Coach's order"},
    "tactics_change": {"system_tweak": "Tactics change"},
    "controversy": {"controversy_call": "Controversy"},
    "missed_call": {"no_call": "Missed call"},
    "statement_goal": {"statement": "Statement goal"},
    "receipt_open": {"receipt": "Receipt opened"},
    "sim_error": {"sim_fault": "Sim error"},
    "skate": {"skate_frame": "Skate frame"},
}
for _fam, _subs in _EXTRA_SUBTYPES.items():
    SUBTYPES.setdefault(_fam, {}).update(_subs)

_TEMPLATES.update({
    "pp_goal": [
        "Power-play goal! {S} cashes in with the extra man{A}!",
        "The man advantage pays off -- {S} scores{A}!",
        "{S} converts on the power play{A}!",
    ],
    "sh_goal": [
        "Short-handed goal! {S} strikes while killing the penalty{A}!",
        "Down a man and scoring anyway -- {S} buries it{A}!",
        "{S} turns the penalty kill into a goal{A}!",
    ],
    "ot_goal": [
        "Overtime winner! {S} ends it{A}!",
        "{S} scores in overtime and that is the game{A}!",
        "Sudden death, settled by {S}{A}!",
    ],
    "puck_drop": [
        "Puck drop: {AT} at {HT}.",
        "We are underway -- {AT} visiting {HT}.",
        "{HT} host {AT}, and the puck is down.",
    ],
    "period_open": [
        "Start of period {period}.",
        "Period {period} is underway.",
        "Back at it for period {period}.",
    ],
    "ot_open": [
        "Overtime -- next goal wins.",
        "We head to overtime, tied {AS}-{HS}.",
        "Extra time, and one goal settles it.",
    ],
    "period_close": [
        "End of period {period}: {AT} {AS}, {HT} {HS}.",
        "That closes period {period}, {AS}-{HS} away-home.",
        "Horn sounds on period {period} with the score {AS}-{HS}.",
    ],
    "final": [
        "Final: {AT} {AS}, {HT} {HS}.",
        "That is the game -- {AS}-{HS} away-home at the horn.",
        "Full time, and the scoreboard reads {AS}-{HS}.",
    ],
    "centre_draw": [
        "{P} wins the draw at centre for {T}.",
        "Centre-ice faceoff taken by {P}.",
        "{T} start with it -- {P} wins the drop.",
        "The opening draw goes to {P}.",
    ],
    "zone_draw": [
        "{P} wins the draw for {T}.",
        "Faceoff won by {P}; {T} take possession.",
        "{T} come away with the draw through {P}.",
        "Drawn back by {P} for {T}.",
        "{P} ties up the other centre and {T} collect it.",
    ],
    "clean_win": [
        "Clean win at the dot by {P}.",
        "{P} snaps it straight back for {T}.",
        "No scramble there -- {P} wins it clean.",
    ],
    "big_hit": [
        "Big hit! {H} runs over {V}!",
        "{H} lowers the shoulder and {V} feels all of it!",
        "A heavy collision -- {H} flattens {V}!",
        "{V} gets rocked by {H} along the wall!",
    ],
    "rub_out": [
        "{H} rubs {V} out along the boards.",
        "Finished check by {H} on {V}.",
        "{H} pins {V} to the wall and separates him from the puck.",
        "Contact from {H}; {V} has to fight through it.",
    ],
    "open_ice_hit": [
        "{H} catches {V} in open ice!",
        "Stepped up by {H} -- {V} goes down in the neutral zone!",
        "Open-ice contact, {H} on {V}!",
    ],
    "minor_penalty": [
        "Penalty -- {P} heads to the box{inf} ({min} min).",
        "{P} is called{inf}; {T} go short-handed.",
        "The arm is up on {P}{inf} ({min} minutes).",
    ],
    "double_minor": [
        "Double minor to {P}{inf} -- four minutes in the box.",
        "{P} takes a double minor{inf}; a long kill ahead for {T}.",
        "Four minutes against {P}{inf}.",
    ],
    "major_penalty": [
        "Major penalty -- {P} is gone for five{inf}!",
        "{P} takes a major{inf}; {T} face a long kill.",
        "Five minutes to {P}{inf}, and the building lets him hear it.",
    ],
    "delayed_call": [
        "Delayed penalty coming against {T} -- {P} is the culprit{inf}.",
        "Arm up: a call is coming on {P}{inf} once {T} touch it.",
        "Extra attacker on with a delayed penalty to {P}{inf}.",
    ],
    "pp_start": [
        "Power play for {T}.",
        "{T} go to the man advantage.",
        "Extra man out there for {T}.",
    ],
    "penalty_done": [
        "{P} is out of the box; {T} are back to full strength.",
        "Penalty killed -- {P} rejoins the play for {T}.",
        "{T} survive it as {P} steps back on.",
    ],
    "controlled_entry": [
        "{T} carry it in with control.",
        "Controlled entry by {T}, sticks on the puck.",
        "{T} skate it over the blue line.",
        "In with possession -- {T} set up in the zone.",
        "{T} gain the zone with numbers.",
    ],
    "dump_entry": [
        "{T} dump it in and go to work on the forecheck.",
        "Sent deep by {T}; the chase is on.",
        "{T} put it behind the net and hunt it down.",
        "Dumped in by {T}, first man in hard.",
    ],
    "chip_entry": [
        "{T} chip it in past the defence.",
        "Chipped deep by {T} for the forwards to chase.",
        "{T} lift it in and send the forecheck.",
    ],
    "dump_and_chase": [
        "{P} dumps it in for {T} and the chase begins.",
        "Deep dump from {P}; {T} race in after it.",
        "{P} sends it to the corner and {T} go hunting.",
        "Off the glass and in from {P}.",
        "{P} puts it where only his winger can get it.",
    ],
    "chip_out_play": [
        "{P} chips it out to centre.",
        "Chipped off the wall by {P} and out it goes.",
        "{P} lifts it out of trouble for {T}.",
        "A soft chip from {P} relieves the pressure.",
        "{P} banks it out to the neutral zone.",
    ],
    "zone_clear": [
        "{P} clears the zone for {T}.",
        "Cleared by {P} -- {T} can breathe and change.",
        "{P} hammers it out of the zone.",
        "Out it comes off {P}'s stick.",
    ],
    "regroup_play": [
        "{T} regroup behind the play through {P}.",
        "{P} pulls it back and {T} reset the attack.",
        "No lane there, so {T} circle back and reload.",
        "{P} retreats with it; {T} will come again.",
        "Regroup for {T} -- patience in the neutral zone.",
    ],
    "takeaway": [
        "Takeaway! {P} strips it away for {T}.",
        "{P} picks the pocket and {T} turn back up ice.",
        "Stolen by {P} -- possession flips to {T}.",
        "{P} lifts the stick and takes it clean.",
    ],
    "forced_turnover": [
        "Turnover forced by {P}; {T} come away with it.",
        "{P} pressures the puck loose for {T}.",
        "The forecheck pays -- {P} forces the giveaway.",
        "{T} swarm it and {P} comes out with the puck.",
    ],
    "battle_won": [
        "Board battle won by {W}.",
        "{W} digs it free along the wall.",
        "Out of the scrum with it: {W}.",
        "{W} wins the puck battle on the boards.",
    ],
    "battle_joined": [
        "A battle along the boards -- {P} in the middle of it.",
        "Bodies pile up on the wall as {T} fight for it.",
        "Scrum for the loose puck involving {P}.",
        "{T} tie it up along the boards.",
    ],
    "icing_call": [
        "Icing against {T} -- no change allowed.",
        "All the way down: icing on {T}.",
        "{T} ice it and the draw comes back.",
    ],
    "offside_call": [
        "Offside against {T}.",
        "Whistle -- {T} were over the line early.",
        "Offside, and the play comes back to neutral ice.",
    ],
    "intentional_offside": [
        "Intentional offside by {T}; the draw stays deep.",
        "{T} kill the play on purpose -- intentional offside.",
        "Deliberate offside from {T}, faceoff in their end.",
    ],
    "tagup": [
        "Delayed offside -- {T} tag up and keep the attack alive.",
        "{T} clear the zone, tag up, and re-enter legally.",
        "Tag-up by {T}; no whistle.",
    ],
    "over_glass": [
        "Puck over the glass -- stoppage.",
        "Out of play over the glass; we will have a draw.",
        "That one sails into the netting. Whistle blown.",
    ],
    "freeze": [
        "{G} freezes the puck and gets the whistle.",
        "Smothered by {G}; faceoff coming.",
        "{G} covers up and calms things down.",
        "Held by {G} -- the {T} bench gets a breather.",
    ],
    "extra_attacker": [
        "Goalie pulled -- {T} send the extra attacker.",
        "Empty net at the {T} end; six skaters out there.",
        "{T} pull the goalie and go for it.",
    ],
    "delayed_pull": [
        "Delayed call, and {T} get the extra attacker on.",
        "Arm up against the other side -- {T} add a sixth skater.",
        "{T} use the delayed penalty to load up the attack.",
    ],
    "goalie_return": [
        "Goalie back in for {T}.",
        "{T} restore their goaltender to the net.",
        "The extra attacker comes off; {T} have a goalie again.",
    ],
    "relief_goalie": [
        "Goalie change for {T}: {G} comes in{repl}.",
        "{T} make the switch in net -- {G} takes over{repl}.",
        "The hook comes out; {G} is in for {T}{repl}.",
    ],
    "bench_timeout": [
        "Timeout called by {T}.",
        "{T} use their timeout to settle things down.",
        "The {T} bench wants a word -- timeout.",
    ],
    "forward_change": [
        "{T} change the forwards on the fly.",
        "Fresh legs up front for {T}.",
        "Forward unit {line} hops over the boards for {T}.",
        "{T} roll the next forward line.",
    ],
    "defence_change": [
        "{T} change the defence pair.",
        "Fresh pair on the back end for {T}.",
        "Defence unit {line} takes over for {T}.",
    ],
    "unit_change": [
        "Line change for {T}.",
        "{T} get fresh skaters over the boards.",
        "On-the-fly change by {T}.",
        "{T} shuffle the unit mid-shift.",
    ],
    "fight_won": [
        "{P} and {V} drop the gloves, and {W} takes it!",
        "Fight! {P} goes with {V}. {W} gets the better of it.",
        "{V} answers {P} and the gloves are off. {W} wins it.",
    ],
    "fight_even": [
        "{P} and {V} drop the gloves, and nobody wins it.",
        "Fight! {P} goes with {V}, and it ends even.",
    ],
    "gloves_off": [
        "Gloves are off -- {P} drops them for {T}!",
        "A fight breaks out involving {P}!",
        "{P} squares up and the benches are on their feet!",
    ],
    "line_brawl": [
        "Line brawl! Pairs everywhere: {pairs}.",
        "Everybody is paired off -- {pairs}.",
        "A full line brawl erupts: {pairs}.",
    ],
    "hat_trick": [
        "Hat trick for {P}! The lids rain down!",
        "Three for {P} -- hats on the ice!",
        "{P} completes the hat trick for {T}!",
    ],
    "hat_trick_watch": [
        "{P} has two -- the hat-trick watch is on.",
        "One more for {P} and the hats come out.",
        "{P} sits on a pair; the building knows it.",
    ],
    "shutout_bid": [
        "{P} is carrying a shutout bid for {T}.",
        "Still nothing past {P} -- the shutout watch is real.",
        "{T} are protecting a clean sheet for {P}.",
    ],
    "milestone_mark": [
        "Milestone moment for {P} ({kind}).",
        "{P} reaches a mark worth noting: {kind}.",
        "A career note for {P} -- {kind}.",
    ],
    "player_hurt": [
        "{P} is hurt and needs attention for {T}.",
        "Concern on the {T} bench as {P} stays down.",
        "{P} leaves the ice hurt; {T} will be short a man.",
    ],
    "penalty_shot_awarded": [
        "Penalty shot awarded -- {P} will take it for {T}!",
        "One-on-one coming: {P} gets the penalty shot!",
        "The referee points to centre ice. {P}, penalty shot!",
    ],
    "shootout_open": [
        "We go to a shootout.",
        "Nothing settled in overtime -- shootout time.",
        "The skills competition decides it: shootout.",
    ],
    "shootout_scored": [
        "{S} scores in the shootout!",
        "Shootout goal -- {S} beats {G}!",
        "{S} converts his shootout attempt!",
    ],
    "shootout_stopped": [
        "{G} stops {S} in the shootout!",
        "Shootout denial -- {G} turns {S} away!",
        "{S} is stopped; no shootout goal there.",
    ],
    "shootout_winner": [
        "{T} take the shootout and the extra point!",
        "Shootout winner for {T}!",
        "The shootout goes to {T}.",
    ],
    "shootout_final": [
        "Shootout final: {W} take it.",
        "That settles the shootout for {W}.",
        "{W} win the shootout.",
    ],
    "bench_order": [
        "Word from the {T} bench: the temperature is about to rise.",
        "{coach} sends a message with that deployment for {T}.",
        "The {T} coach is not hiding his intent here.",
    ],
    "system_tweak": [
        "{T} adjust their system between periods.",
        "A tactical tweak from the {T} bench.",
        "{T} change the look for the next period.",
    ],
    "sim_fault": [
        "Sim error: {err}",
        "The simulation hit a fault: {err}",
        "Play halted by a sim error: {err}",
    ],
    "controversy_call": [
        "Controversy on the ice -- the benches are shouting.",
        "A disputed moment, and neither bench likes the ruling.",
        "The crowd lets the officials hear about that one.",
    ],
    "no_call": [
        "No call! {P} gets away with one{inf} on {V}!",
        "The arm stays down -- {P}'s play on {V} goes uncalled{inf}.",
        "Play on, says the referee, and the {T} bench cannot believe it.",
    ],
    "statement": [
        "Statement goal! {S} answers for {T}!",
        "{S} makes them pay -- a statement finish for {T}!",
        "That is how {T} respond: {S} scores the statement goal!",
    ],
    "receipt": [
        "A receipt is open: {H}'s hit on {V} will not be forgotten.",
        "{V}'s bench has marked that one down against {H}.",
        "Bad blood now -- {H} on {V}, and the debt is noted.",
    ],
    "skate_frame": [""],
})

# Extra variants for the highest-frequency micro subtypes, so a full
# watched feed does not cycle the same two or three lines all night.
_TEMPLATES["tape_to_tape"] += [
    "{P} moves it on to {R}.",
    "Quick touch from {P}, onto {R}'s stick.",
    "{P} keeps it moving through {R}.",
]
_TEMPLATES["board_feed"] += [
    "{P} rims it around to {R}.",
    "Along the wall, {P} to {R}.",
]
_TEMPLATES["cross_ice_feed"] += [
    "{P} goes east-west to {R}.",
    "The puck crosses the ice from {P} to {R}.",
]
_TEMPLATES["stretch_pass"] += [
    "{P} launches {R} in behind the defence.",
    "Head-man pass from {P} sends {R} away.",
]
_TEMPLATES["slot_chance"] += [
    "Between the circles, {S} lets it fly!",
    "{S} walks into the slot and shoots!",
]
_TEMPLATES["point_shot"] += [
    "{S} winds up from the point!",
    "Kept in and fired by {S} at the blue line.",
]
_TEMPLATES["perimeter_shot"] += [
    "{S} tries his luck from the boards.",
    "A low-percentage look from {S} out wide.",
]
_TEMPLATES["routine_stop"] += [
    "{G} sees it all the way and holds on.",
    "No rebound offered by {G}.",
]
_TEMPLATES["pad_stop"] += [
    "Low shot, lower pad -- {G} shuts the door.",
    "{G} steers it to the corner with the pad.",
]
_TEMPLATES["glove_stop"] += [
    "{G} flashes the leather on {S}.",
    "Snagged out of the air by {G}.",
]
_TEMPLATES["setup_finish"] += [
    "Finished off by {S}{A}!",
    "{S} puts the final touch on it{A}!",
]
_TEMPLATES["slot_finish"] += [
    "Right down Main Street -- {S} scores{A}!",
    "{S} finds the soft ice and finishes{A}!",
]
_TEMPLATES["lane_block"] += [
    "In the lane and in the way -- {B} blocks it.",
    "{B} fronts the shot and eats it.",
]
_TEMPLATES["wide_miss"] += [
    "{S} misses the net entirely.",
    "Just wide off {S}'s stick.",
]

# Third variants for the remaining two-line micro subtypes.
for _sub, _line in {
    "empty_netter": "No goalie, no doubt -- {S} puts it away.",
    "one_timer_goal": "Wound up and buried by {S}{A}!",
    "tip_goal": "A deft touch from {S} in front{A}!",
    "rebound_goal": "Loose in the crease and {S} jams it home{A}!",
    "wraparound_goal": "Out from behind the net, {S} stuffs it in{A}!",
    "breakaway_goal": "All alone and clinical -- {S} scores{A}!",
    "point_goal": "Traffic in front, and {S}'s shot gets through{A}!",
    "solo_effort": "{S} takes it the whole way and finishes!",
    "blocker_stop": "{G} turns it aside with the blocker hand.",
    "desperation_stop": "Somehow {G} gets a piece of it -- still out!",
    "screened_stop": "Bodies everywhere, but {G} tracks it down.",
    "one_timer": "{S} meets it first time!",
    "crease_scramble": "Hack and whack at the top of the crease from {S}!",
    "wraparound_try": "{S} tries the stuff play at the far post!",
    "breakaway_try": "In clear, {S} makes his move and shoots!",
    "tip_try": "{S} redirects it on goal!",
    "backhand_try": "{S} shovels a backhand on net.",
    "rush_shot": "Off the rush, {S} lets it go!",
    "point_block": "{B} fronts {S}'s drive from the line.",
    "sacrifice_block": "{B} throws himself in front of {S}'s shot!",
    "post_miss": "Clang! {S} finds iron instead of twine!",
    "over_net_miss": "{S} lifts it over the crossbar.",
    "drop_pass": "{P} drops it into {R}'s path.",
    "broken_up": "A stick in the lane breaks up {P}'s feed.",
    "off_target": "{P} puts it into {R}'s skates and it bounces away.",
}.items():
    _TEMPLATES[_sub].append(_line)


for _sub, _lines in {
    "forward_change": [
        "{T} send forward unit {line} over the boards.",
        "Shift change up front -- {T} forwards rotate.",
        "{T} get the next trio out there.",
    ],
    "defence_change": [
        "{T} send defence unit {line} over the boards.",
        "Back-end rotation for {T}.",
        "{T} swap the pair behind the play.",
    ],
    "dump_entry": [
        "{T} play it deep and send two in.",
        "Behind the goal line it goes; {T} forecheck.",
    ],
    "controlled_entry": [
        "{T} cross the line in stride.",
        "Entry with support -- {T} keep the puck.",
    ],
    "chip_out_play": [
        "{P} gets it out past the blue line.",
        "Out to centre off {P}'s stick; {T} reset.",
    ],
    "dump_and_chase": [
        "{P} fires it in deep for the chase.",
        "Rimmed in by {P}; {T} forwards converge.",
    ],
    "regroup_play": [
        "{T} swing it back and rebuild through {P}.",
        "Reset at centre for {T}.",
    ],
}.items():
    _TEMPLATES[_sub] += _lines

# Spatial passes are emitted at release, before completion is known:
# in-flight lines describe the attempt without asserting the outcome.
_INFLIGHT_TEMPLATES: Dict[str, List[str]] = {
    "tape_to_tape": [
        "{P} sends it toward {R}.",
        "{P} moves the puck on for {R}.",
        "On its way from {P} to {R}.",
    ],
    "stretch_pass": [
        "{P} launches a long one looking for {R}.",
        "Stretch feed from {P}, aimed at {R} in stride.",
        "{P} goes long toward {R}.",
    ],
    "cross_ice_feed": [
        "{P} slides it across looking for {R}.",
        "Cross-ice from {P} toward {R}.",
        "{P} changes the side of the attack, feeding toward {R}.",
    ],
    "drop_pass": [
        "{P} leaves it behind for the trailing {R}.",
        "Drop pass from {P}, {R} coming onto it.",
    ],
    "board_feed": [
        "{P} works it along the wall toward {R}.",
        "Off the boards from {P}, {R} the target.",
    ],
    "seam_pass": [
        "{P} tries to thread it through the seam to {R}!",
        "Ambitious feed from {P}, hunting {R} through coverage.",
        "{P} looks for the seam and {R} beyond it.",
    ],
}


def _strength_of(ev: Dict[str, Any]) -> str:
    s = str(ev.get("strength") or ev.get("kind") or "").lower()
    if s in ("pp", "power_play", "powerplay"):
        return "pp"
    if s in ("pk", "sh", "short_handed", "shorthanded"):
        return "sh"
    if s in ("en", "empty_net"):
        return "en"
    return s


def _classify_goal_v2(ev: Dict[str, Any]) -> str:
    if ev.get("empty_net") or _strength_of(ev) == "en":
        return "empty_netter"
    st = _strength_of(ev)
    if st == "pp":
        return "pp_goal"
    if st == "sh":
        return "sh_goal"
    try:
        if int(ev.get("period") or 1) >= 4:
            return "ot_goal"
    except (TypeError, ValueError):
        pass
    return _classify_goal(ev)


def _classify_faceoff(ev):
    outcome = str(ev.get("outcome") or "").lower()
    if "clean" in outcome:
        return "clean_win"
    x = _num(ev.get("x"), -1.0)
    zone = str(ev.get("zone") or "").lower()
    if zone in ("neutral", "centre", "center") or 85.0 <= x <= 115.0:
        return "centre_draw"
    return "zone_draw"


def _classify_hit(ev):
    impact = str(ev.get("impact") or "").lower()
    result = str(ev.get("result") or "").lower()
    if impact == "big" or _num(ev.get("magnitude")) >= 8.0:
        return "big_hit"
    if result == "turnover_caused":
        # Spatial poke/hit turnovers carry no magnitude: only a
        # deterministic third read as the big collision, the rest
        # are rub-outs that jarred the puck loose.
        seed = f"{_pid(ev.get('hitting_player'))}|{ev.get('t')}"
        if int(hashlib.sha1(seed.encode()).hexdigest()[:6], 16) % 3 == 0:
            return "big_hit"
        return "rub_out"
    if str(ev.get("hit_type") or "").lower() in ("open_ice", "step_up"):
        return "open_ice_hit"
    return "rub_out"


def _classify_penalty(ev):
    mins = _num(ev.get("minutes"), 2.0)
    kind = str(ev.get("kind") or "").lower()
    if mins >= 5 or kind == "major":
        return "major_penalty"
    if mins >= 4 or kind == "double":
        return "double_minor"
    return "minor_penalty"


def _classify_entry(ev):
    kind = str(ev.get("kind") or ev.get("entry_type") or "").lower()
    if ev.get("controlled") is True or "control" in kind \
            or kind in ("carry", "skate", "pass"):
        return "controlled_entry"
    if "chip" in kind:
        return "chip_entry"
    return "dump_entry"


def _classify_turnover(ev):
    cause = str(ev.get("cause") or ev.get("kind") or "").lower()
    if cause in ("interception", "takeaway", "poke", "stick_lift"):
        return "takeaway"
    return "forced_turnover"


def _classify_battle(ev):
    return "battle_won" if (ev.get("winner") or ev.get("winner_team")) \
        else "battle_joined"


def _classify_offside(ev):
    return "intentional_offside" if ev.get("intentional") \
        else "offside_call"


def _classify_period_start(ev):
    try:
        return "ot_open" if int(ev.get("period") or 1) >= 4 \
            else "period_open"
    except (TypeError, ValueError):
        return "period_open"


def _classify_milestone(ev):
    kind = str(ev.get("kind") or "").lower()
    return kind if kind in SUBTYPES["milestone"] else "milestone_mark"


def _classify_shootout_attempt(ev):
    return "shootout_scored" if ev.get("scored") else "shootout_stopped"


def _classify_line_change(ev):
    kind = str(ev.get("kind") or "").upper()
    if kind == "F":
        return "forward_change"
    if kind == "D":
        return "defence_change"
    return "unit_change"


def _fixed(subtype):
    return lambda ev: subtype


_CLASSIFIERS.update({
    "goal": _classify_goal_v2,
    "game_start": _fixed("puck_drop"),
    "period_start": _classify_period_start,
    "period_end": _fixed("period_close"),
    "game_end": _fixed("final"),
    "faceoff": _classify_faceoff,
    "hit": _classify_hit,
    "penalty": _classify_penalty,
    "delayed_penalty": _fixed("delayed_call"),
    "power_play_start": _fixed("pp_start"),
    "penalty_expired": _fixed("penalty_done"),
    "zone_entry": _classify_entry,
    "entry": _classify_entry,
    "dump_in": _fixed("dump_and_chase"),
    "chip_out": _fixed("chip_out_play"),
    "clear": _fixed("zone_clear"),
    "regroup": _fixed("regroup_play"),
    "turnover": _classify_turnover,
    "battle": _classify_battle,
    "icing": _fixed("icing_call"),
    "offside": _classify_offside,
    "delayed_offside_tagup": _fixed("tagup"),
    "puck_over_glass": _fixed("over_glass"),
    "goalie_freeze": _fixed("freeze"),
    "delayed_extra_attacker": _fixed("delayed_pull"),
    "goalie_back": _fixed("goalie_return"),
    "goalie_change": _fixed("relief_goalie"),
    "timeout": _fixed("bench_timeout"),
    "line_change": _classify_line_change,
    "fight": _fixed("gloves_off"),
    "brawl": _fixed("line_brawl"),
    "milestone": _classify_milestone,
    "injury": _fixed("player_hurt"),
    "penalty_shot": _fixed("penalty_shot_awarded"),
    "shootout_start": _fixed("shootout_open"),
    "shootout_attempt": _classify_shootout_attempt,
    "shootout_goal": _fixed("shootout_winner"),
    "shootout_end": _fixed("shootout_final"),
    "coach_order": _fixed("bench_order"),
    "tactics_change": _fixed("system_tweak"),
    "controversy": _fixed("controversy_call"),
    "missed_call": _fixed("no_call"),
    "statement_goal": _fixed("statement"),
    "receipt_open": _fixed("receipt"),
    "goalie_pulled": lambda ev: "delayed_pull"
    if str(ev.get("cause") or "") == "delayed_penalty"
    else "extra_attacker",
    "sim_error": _fixed("sim_fault"),
    "skate": _fixed("skate_frame"),
})

_INTENSITY.update({
    "big_hit": 3, "open_ice_hit": 2, "major_penalty": 3,
    "double_minor": 2, "hat_trick": 3, "pp_goal": 2, "sh_goal": 3,
    "ot_goal": 3, "takeaway": 2, "controlled_entry": 1,
    "shootout_scored": 3, "gloves_off": 3, "line_brawl": 3,
    "player_hurt": 2, "penalty_shot_awarded": 3,
})


# Subtype priority adjustments where the type base would misread
# the moment (a delayed-penalty extra attacker is not a late pull).
_PRIORITY_DELTA = {"delayed_pull": -18}


def category_row(event_type: str):
    """(category, priority, delay_s) for a type; misc fallback."""
    return CATEGORIES.get(str(event_type or ""),
                          ("misc", 40, 0.4))


def coverage_report() -> Dict[str, Any]:
    """Table self-audit: every type categorized, subtyped, varianted."""
    problems = []
    seen_templates = {}
    counted = set()
    for etype in CATEGORIES:
        if etype not in _CLASSIFIERS:
            problems.append(f"{etype}: no classifier")
        subs = SUBTYPES.get(etype) or {}
        if not subs:
            problems.append(f"{etype}: no subtypes")
        for sub in subs:
            if sub in counted:
                continue
            counted.add(sub)
            pool = _TEMPLATES.get(sub) or []
            if etype != "skate" and len(pool) < 3:
                problems.append(f"{etype}/{sub}: {len(pool)} variants")
            for tpl in pool:
                if tpl and tpl in seen_templates:
                    problems.append(
                        f"duplicate line {tpl!r} in {sub} and "
                        f"{seen_templates[tpl]}")
                seen_templates[tpl] = sub
    return {"types": len(CATEGORIES),
            "subtypes": sum(len(s) for s in SUBTYPES.values()),
            "variants": sum(len(_TEMPLATES.get(s) or [])
                            for s in counted),
            "problems": problems}


def classify_event(ev: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Classify one event dict into category/subtype/priority/delay.

    None only for non-dict input.  Unknown types fall back to a misc
    row (humanized line) so the feed never prints a raw type token;
    coverage_report() + the coverage test keep every real engine type
    in the table, so the fallback cannot mask a missing category.
    """
    if not isinstance(ev, dict):
        return None
    family = str(ev.get("type") or "")
    fn = _CLASSIFIERS.get(family)
    category, priority, delay = category_row(family)
    if fn is None:
        subtype, label, intensity = "misc_event", "Play", 1
    else:
        subtype = fn(ev)
        label = (SUBTYPES.get(family) or {}).get(subtype, subtype)
        intensity = _INTENSITY.get(subtype, 1)
    if family != "skate":
        priority = min(100, priority + 2 * intensity
                       + _PRIORITY_DELTA.get(subtype, 0))
        delay = round(delay + 0.05 * intensity, 3)
    return {
        "family": family,
        "category": category,
        "subtype": subtype,
        "label": label,
        "intensity": intensity,
        "priority": priority,
        "delay_s": delay,
        "big": priority >= HIGHLIGHT_PRIORITY,
        "viz_hint": {
            "animation": _VIZ_ANIMATION.get(subtype, family),
            "focus": subtype,
            "intensity": intensity,
        },
    }


def _team_name_of(value, fallback):
    if value is None:
        return fallback
    if isinstance(value, str):
        return value or fallback
    return str(getattr(value, "team_name", None)
               or getattr(value, "full_name", None)
               or getattr(value, "name", None) or fallback)


def commentary_for(ev: Dict[str, Any],
                   classification: Optional[Dict[str, Any]] = None) -> str:
    """Original commentary line for an event (deterministic choice)."""
    cls = classification or classify_event(ev)
    if cls is None or cls["family"] == "skate":
        return ""
    # Bench lines the engine already wrote in words ride verbatim;
    # the table variants cover payloads without text.
    if cls["family"] in ("tactics_change", "coach_order",
                         "controversy"):
        written = str(ev.get("text") or ev.get("story") or "").strip()
        if written:
            return written
    if cls["subtype"] == "misc_event":
        return str(ev.get("type") or "play").replace("_", " ") + "."
    pool = _TEMPLATES.get(cls["subtype"]) or ["{P} makes the play."]
    if cls["family"] == "pass" and "completed" in ev \
            and ev.get("completed") is None:
        pool = _INFLIGHT_TEMPLATES.get(cls["subtype"], pool)
    if cls["subtype"] == "gloves_off" and ev.get("opponent") is not None:
        pool = _TEMPLATES["fight_won" if ev.get("winner") is not None
                          else "fight_even"]
    identity = "|".join(str(x) for x in (
        cls["family"], cls["subtype"], ev.get("t"), ev.get("period"),
        _pid(ev.get("passer")) or _name(ev.get("passer"), ""),
        _pid(ev.get("shooter")) or _name(ev.get("shooter"), ""),
        _pid(ev.get("receiver")) or _name(ev.get("receiver"), ""),
        _pid(ev.get("goalie")) or _name(ev.get("goalie"), ""),
        _pid(ev.get("player")) or _name(ev.get("player"), ""),
        ev.get("team"), ev.get("clock"),
    ))
    idx = int(hashlib.sha1(identity.encode()).hexdigest()[:8], 16) % len(pool)
    assists = ev.get("assists") or []
    assist_txt = ""
    if assists:
        assist_txt = " (assists: " + ", ".join(
            _name(a, "a teammate") for a in assists) + ")"
    infraction = str(ev.get("infraction") or ev.get("reason") or "")
    pairs = ev.get("pairs") or []
    pairs_txt = "; ".join(
        f"{_name(p[0], 'one skater')} vs {_name(p[1], 'another')}"
        if isinstance(p, (list, tuple)) and len(p) >= 2
        else _name(p, "a pair") for p in pairs) or "skaters paired off"
    replaced = ev.get("replaced")
    minutes = ev.get("minutes")
    return pool[idx].format(
        P=_name(ev.get("player") or ev.get("winner_player")
                or ev.get("passer") or ev.get("shooter"), "The skater"),
        R=_name(ev.get("receiver"), "a teammate"),
        I=_name(ev.get("interceptor"), "The defender"),
        S=_name(ev.get("shooter") or ev.get("scorer")
                or ev.get("player"), "The shooter"),
        G=_name(ev.get("goalie") or ev.get("goaltender"), "The goalie"),
        B=_name(ev.get("blocker"), "The defender"),
        A=assist_txt,
        T=_team_name_of(ev.get("team") or ev.get("scoring_team")
                        or ev.get("attacking_team")
                        or ev.get("offending_team")
                        or ev.get("winner_team"), "The team"),
        HT=_team_name_of(ev.get("home_team"), "the home team"),
        AT=_team_name_of(ev.get("away_team"), "the visitors"),
        W=_name(ev.get("winner") or ev.get("winner_player"), "")
        or _team_name_of(ev.get("winner_team") or ev.get("team"),
                         "The winners"),
        V=_name(ev.get("victim") or ev.get("target_player")
                or ev.get("opponent"), "the puck carrier"),
        H=_name(ev.get("hitting_player") or ev.get("hitter")
                or ev.get("player"), "The checker"),
        inf=(f" for {infraction}" if infraction else ""),
        min=(str(int(minutes)) if isinstance(minutes, (int, float))
             else str(minutes or 2)),
        period=ev.get("period") or 1,
        HS=ev.get("home_score", 0), AS=ev.get("away_score", 0),
        kind=str(ev.get("kind") or "milestone").replace("_", " "),
        text=str(ev.get("text") or ev.get("story") or ""),
        coach=_name(ev.get("coach"), "The coach"),
        line=ev.get("line") or "",
        round=ev.get("round") or "",
        pairs=pairs_txt,
        repl=(f", replacing {_name(replaced, 'the starter')}"
              if replaced else ""),
        err=str(ev.get("error") or "unknown fault"),
    )


def enrich_event(ev: Dict[str, Any]) -> Dict[str, Any]:
    """Add category/subtype/commentary/priority/delay to ``ev``.

    Idempotent and never raises on malformed payloads: a classification
    failure leaves the event exactly as the engine produced it.  Skate
    frames stay silent (no line, no dwell) and are left untouched.
    """
    try:
        if not isinstance(ev, dict) or ev.get("subtype"):
            return ev
        if str(ev.get("type") or "") == "skate":
            return ev
        cls = classify_event(ev)
        if cls is None:
            return ev
        ev["subtype"] = cls["subtype"]
        ev["subtype_label"] = cls["label"]
        ev["commentary"] = commentary_for(ev, cls)
        ev["commentary_category"] = cls["category"]
        ev["commentary_priority"] = cls["priority"]
        ev["commentary_delay_s"] = cls["delay_s"]
        ev["commentary_big"] = cls["big"]
        ev["viz_hint"] = cls["viz_hint"]
    except Exception:
        pass
    return ev


def feed_line(ev: Dict[str, Any]) -> Dict[str, Any]:
    """Plain-data feed row for one (possibly unenriched) event."""
    cls = classify_event(ev) or {}
    t = _num(ev.get("t"), 0.0)
    period = ev.get("period")
    if period is None:
        period = min(5, int(t // 1200) + 1)
    clock = ev.get("clock")
    if clock is None:
        clock = max(0.0, 1200.0 - (t % 1200.0)) if t < 3600 else 0.0
    return {
        "t": round(t, 1), "period": int(period),
        "clock": round(float(clock), 1),
        "type": str(ev.get("type") or ""),
        "category": ev.get("commentary_category")
        or cls.get("category", "misc"),
        "subtype": ev.get("subtype") or cls.get("subtype", ""),
        "priority": int(ev.get("commentary_priority")
                        or cls.get("priority", 40)),
        "delay_s": float(ev.get("commentary_delay_s")
                         or cls.get("delay_s", 0.4)),
        "text": ev.get("commentary") or commentary_for(ev, cls),
    }


def commentary_feed(events: Iterable[Dict[str, Any]],
                    min_priority: int = 0,
                    limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """Chronological commentary rows from an event stream.

    Enriches copies' classification only -- input events are not
    mutated beyond the enrichment fields enrich_event already adds
    in the engines (here: not at all; feed_line is read-only).
    """
    rows = []
    for ev in events or []:
        if not isinstance(ev, dict) \
                or str(ev.get("type") or "") == "skate":
            continue
        row = feed_line(ev)
        if row["priority"] >= min_priority and row["text"]:
            rows.append(row)
    rows.sort(key=lambda r: r["t"])
    return rows[:limit] if limit else rows


# Routine ceremony/special-teams starts never crowd report highlights.
_HIGHLIGHT_EXCLUDE = frozenset(
    {"game_start", "period_start", "power_play_start", "line_change"})


def select_highlights(rows, min_priority=65, limit=14):
    """Chronological story lines: goals/final mandatory, rest by
    table priority (ties chronological), capped at limit."""
    has_final = any(r.get("type") == "game_end" for r in rows)
    cand = [r for r in rows
            if r.get("type") not in _HIGHLIGHT_EXCLUDE
            and not (has_final and r.get("type") == "period_end"
                     and int(r.get("period") or 1) >= 3)
            and (int(r.get("priority") or 0) >= min_priority
                 or r.get("type") in ("goal", "shootout_goal"))]
    mandatory = [r for r in cand
                 if r.get("type") in ("goal", "shootout_goal",
                                      "game_end")]
    rest = sorted((r for r in cand if r not in mandatory),
                  key=lambda r: (-int(r.get("priority") or 0),
                                 float(r.get("t") or 0)))
    picked = mandatory + rest[:max(0, limit - len(mandatory))]
    return sorted(picked,
                  key=lambda r: (float(r.get("t") or 0),
                                 r.get("type") == "game_end"))


def feed_summary(events: Iterable[Dict[str, Any]],
                 highlight_priority: int = 65,
                 highlight_limit: int = 14) -> Dict[str, Any]:
    """Report block: category counts + priority highlights.

    Highlights are chronological (the story of the game), selected by
    table priority; goals always qualify.  Plain JSON-able data.
    """
    rows = commentary_feed(events)
    by_category: Dict[str, int] = {}
    by_type: Dict[str, int] = {}
    for r in rows:
        by_category[r["category"]] = by_category.get(r["category"], 0) + 1
        by_type[r["type"]] = by_type.get(r["type"], 0) + 1
    return {"total_lines": len(rows), "by_category": by_category,
            "by_type": by_type,
            "highlights": select_highlights(rows, highlight_priority,
                                            highlight_limit)}


class MicroEventLedger:
    """Aggregates micro-events into team/player subtype statistics.

    Plain-dict persistence (``to_dict``/``from_dict``); the recent log
    is capped so a season of ledgers stays small.
    """

    LOG_CAP = 400

    def __init__(self):
        self.teams: Dict[str, Dict[str, float]] = {}
        self.players: Dict[str, Dict[str, Any]] = {}
        self.log: List[Dict[str, Any]] = []
        self.counts: Dict[str, int] = {}
        self.categories: Dict[str, int] = {}
        self.highlights: List[Dict[str, Any]] = []
        self.total_lines = 0

    # -- recording ------------------------------------------------------
    def _team(self, name: Optional[str]) -> Optional[Dict[str, float]]:
        if not name:
            return None
        return self.teams.setdefault(str(name), {})

    @staticmethod
    def _bump(bucket: Optional[Dict[str, float]], key: str,
              amount: float = 1.0):
        if bucket is not None:
            bucket[key] = bucket.get(key, 0.0) + amount

    def _player(self, player: Any) -> Optional[Dict[str, Any]]:
        pid = _pid(player)
        if pid is None:
            return None
        rec = self.players.get(pid)
        if rec is None:
            rec = {"name": _name(player, pid), "stats": {}}
            self.players[pid] = rec
        return rec["stats"]

    def record(self, ev: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Record one (possibly unenriched) event; returns its class."""
        cls = classify_event(ev) if isinstance(ev, dict) else None
        if cls is None or cls["family"] == "skate":
            return None
        family, subtype = cls["family"], cls["subtype"]
        self.total_lines += 1
        self.categories[cls["category"]] = \
            self.categories.get(cls["category"], 0) + 1
        self.counts[family] = self.counts.get(family, 0) + 1
        self.counts[f"{family}:{subtype}"] = \
            self.counts.get(f"{family}:{subtype}", 0) + 1
        quality = _num(ev.get("quality"), 0.0)
        if family == "pass":
            team = self._team(ev.get("attacking_team"))
            passer = self._player(ev.get("passer"))
            # completed=None is an in-flight spatial pass: attempt
            # only, neither completion nor failure is asserted.
            done = ev.get("completed", True) is True
            failed = ev.get("completed", True) is False
            for bucket in (team, passer):
                self._bump(bucket, "pass_attempts")
                self._bump(bucket, f"pass:{subtype}")
                if done:
                    self._bump(bucket, "pass_completed")
                elif failed:
                    self._bump(bucket, "pass_failed")
            if subtype == "intercepted":
                self._bump(self._player(ev.get("interceptor")),
                           "pass_interceptions")
                self._bump(self._team(ev.get("defending_team")),
                           "pass_interceptions")
            if done:
                self._bump(self._player(ev.get("receiver")),
                           "pass_received")
        elif family in ("shot", "blocked_shot", "missed_shot", "goal"):
            team = self._team(ev.get("attacking_team")
                              or ev.get("scoring_team"))
            shooter = self._player(ev.get("shooter"))
            for bucket in (team, shooter):
                if family != "goal":    # its shot was counted already
                    self._bump(bucket, "shot_attempts")
                self._bump(bucket, f"shot:{subtype}" if family == "shot"
                           else f"{family}:{subtype}")
                if quality:
                    self._bump(bucket, "shot_quality", round(quality, 4))
            if family == "goal":
                for bucket in (team, shooter):
                    self._bump(bucket, "goals")
                for a in ev.get("assists") or []:
                    self._bump(self._player(a), "goal_assists")
            if family == "blocked_shot":
                self._bump(self._player(ev.get("blocker")), "blocks")
        elif family == "save":
            team = self._team(ev.get("defending_team"))
            goalie = self._player(ev.get("goalie"))
            for bucket in (team, goalie):
                self._bump(bucket, "saves")
                self._bump(bucket, f"save:{subtype}")
                if quality:
                    self._bump(bucket, "save_quality_faced",
                               round(quality, 4))
        row = feed_line(ev)
        self.log.append({
            "t": ev.get("t"), "period": row["period"],
            "clock": row["clock"], "family": family,
            "type": family, "category": cls["category"],
            "subtype": subtype, "priority": cls["priority"],
            "commentary": row["text"], "text": row["text"],
        })
        if family not in _HIGHLIGHT_EXCLUDE and (
                cls["priority"] >= 65
                or family in ("goal", "shootout_goal")):
            self.highlights.append(row)
            if len(self.highlights) > 64:
                del self.highlights[:len(self.highlights) - 64]
        if len(self.log) > self.LOG_CAP:
            del self.log[:len(self.log) - self.LOG_CAP]
        return cls

    def record_all(self, events: Iterable[Dict[str, Any]]) -> int:
        return sum(1 for ev in events if self.record(ev) is not None)

    # -- reporting / persistence ---------------------------------------
    def summary(self) -> Dict[str, Any]:
        teams = {}
        for name, st in self.teams.items():
            att = st.get("pass_attempts", 0.0)
            teams[name] = dict(st)
            teams[name]["pass_completion_pct"] = (
                round(100.0 * st.get("pass_completed", 0.0) / att, 1)
                if att else None)
        return {"counts": dict(self.counts),
                "by_category": dict(self.categories),
                "by_type": {k: v for k, v in self.counts.items()
                            if ":" not in k},
                "total_lines": self.total_lines,
                "highlights": select_highlights(self.highlights),
                "teams": teams,
                "players": {k: {"name": v["name"],
                                "stats": dict(v["stats"])}
                            for k, v in self.players.items()},
                "log_tail": list(self.log[-25:])}

    def to_dict(self) -> Dict[str, Any]:
        return {"version": 2, "counts": dict(self.counts),
                "categories": dict(self.categories),
                "total_lines": self.total_lines,
                "highlights": list(self.highlights),
                "teams": {k: dict(v) for k, v in self.teams.items()},
                "players": {k: {"name": v["name"],
                                "stats": dict(v["stats"])}
                            for k, v in self.players.items()},
                "log": list(self.log)}

    @classmethod
    def from_dict(cls, data: Any) -> "MicroEventLedger":
        led = cls()
        if isinstance(data, dict):
            led.counts = {str(k): int(v) for k, v in
                          (data.get("counts") or {}).items()}
            led.teams = {str(k): {str(a): float(b) for a, b in
                                  (v or {}).items()}
                         for k, v in (data.get("teams") or {}).items()}
            for pid, rec in (data.get("players") or {}).items():
                if isinstance(rec, dict):
                    led.players[str(pid)] = {
                        "name": str(rec.get("name") or pid),
                        "stats": {str(a): float(b) for a, b in
                                  (rec.get("stats") or {}).items()}}
            led.log = [dict(x) for x in (data.get("log") or [])
                       if isinstance(x, dict)][-cls.LOG_CAP:]
            led.categories = {str(k): int(v) for k, v in
                              (data.get("categories") or {}).items()}
            led.total_lines = int(data.get("total_lines") or 0)
            led.highlights = [dict(x) for x in
                              (data.get("highlights") or [])
                              if isinstance(x, dict)][-64:]
        return led


def ledger_summary(ledger: Any) -> Dict[str, Any]:
    """Summary dict from a ledger / persisted dict / None (never raises)."""
    try:
        if isinstance(ledger, MicroEventLedger):
            return ledger.summary()
        if isinstance(ledger, dict):
            return MicroEventLedger.from_dict(ledger).summary()
    except Exception:
        pass
    return {"counts": {}, "by_category": {}, "by_type": {},
            "total_lines": 0, "highlights": [], "teams": {},
            "players": {}, "log_tail": []}
