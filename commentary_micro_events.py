#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Event-grain commentary micro-events (original implementation).

The sim already emits coarse play-by-play events (``pass``, ``shot``,
``save``, ``goal``, ``blocked_shot``, ``missed_shot``).  This module is
the finer grain underneath them: every such event is classified into a
*subtype* derived from the payload the engine already computed
(geometry, lane pressure, shot type/location, quality, impact tier,
assists, empty-net flag), given an original commentary line for that
subtype, a visualizer hint, and stat keys.  One classification feeds
all three consumers, so the feed text, the on-ice animation and the
stat ledger can never disagree about what kind of play just happened:

- PBP / feed: ``ev["commentary"]`` + ``ev["subtype"]``/``ev["subtype_label"]``
- visualizer: ``ev["viz_hint"]`` = {animation, focus, intensity, subtype}
- stats: :class:`MicroEventLedger` aggregates by team/player/subtype
  and round-trips through plain dicts (save/MP safe).

Determinism: template choice is a stable hash of the event identity,
never the global RNG -- enriching an event cannot perturb sim outcomes,
and replaying the same event stream reproduces the same lines.
"""
from __future__ import annotations

import hashlib
import math
from typing import Any, Dict, Iterable, List, Optional

__all__ = [
    "TARGET_TYPES", "SUBTYPES", "classify_event", "enrich_event",
    "commentary_for", "MicroEventLedger", "ledger_summary",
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
               or getattr(player, "name", None) or fallback)


def _pid(player: Any) -> Optional[str]:
    if player is None:
        return None
    if isinstance(player, dict):
        v = player.get("id")
        return None if v is None else str(v)
    v = getattr(player, "id", None)
    return None if v is None else str(v)


def _num(value: Any, default: float = 0.0) -> float:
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
    if not ev.get("completed", True):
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
    # Direction toward the attacked net: home attacks +x in rink coords.
    attacking_home = str(ev.get("attacking_team") or "") == \
        str(ev.get("home_team") or "\0")
    fwd = dx if attacking_home else -dx
    # NB: kind="cycle" is the engine's default possession pass, not a
    # board play -- only geometry (both ends near the same wall) or an
    # explicit wall kind earns board_feed, else every pass is one.
    if kind == "wall" or (pp and rp and dist and dist < 45
                          and ((pp[1] < 16 and rp[1] < 20)
                               or (pp[1] > 69 and rp[1] > 65))):
        return "board_feed"
    if ev.get("got_open") and _num(ev.get("lane_pressure")) >= 4.0:
        return "seam_pass"
    if dist >= 55 and fwd > 25:
        return "stretch_pass"
    if abs(dy) >= 28 and abs(dy) > abs(dx):
        return "cross_ice_feed"
    if fwd < -12 and dist >= 14:
        return "drop_pass"
    return "tape_to_tape"


def _classify_shot(ev: Dict[str, Any]) -> str:
    st = str(ev.get("shot_type") or "")
    loc = str(ev.get("location") or "")
    if st == "one_timer":
        return "one_timer"
    if st == "breakaway":
        return "breakaway_try"
    if st == "wraparound" or loc == "behind_net":
        return "wraparound_try"
    if st in ("tip_in", "deflection"):
        return "tip_try"
    if loc == "crease":
        return "crease_scramble"
    if loc in ("high_slot", "low_slot"):
        return "slot_chance"
    if loc == "point":
        return "point_shot"
    if st == "backhand":
        return "backhand_try"
    if _num(ev.get("distance"), 99.0) <= 32 and \
            _num(ev.get("quality")) >= 0.45:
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
    if impact == "big" or ev.get("story"):
        return "robbery"
    if explicit in mapped:
        return mapped[explicit]
    if quality >= 0.62:
        return "desperation_stop"
    if str(ev.get("shot_type") or "") in ("slap_shot",) and quality >= 0.4:
        return "screened_stop"
    if impact == "tired" or (0.0 <= quality < 0.22):
        return "routine_stop"
    # Stable variety for mid-grade stops without touching sim RNG.
    seed = f"{_pid(ev.get('goalie'))}|{_pid(ev.get('shooter'))}|{ev.get('t')}"
    pick = int(hashlib.sha1(seed.encode()).hexdigest()[:6], 16) % 3
    return ("glove_stop", "pad_stop", "blocker_stop")[pick]


def _classify_goal(ev: Dict[str, Any]) -> str:
    if ev.get("empty_net"):
        return "empty_netter"
    st = str(ev.get("shot_type") or "")
    loc = str(ev.get("location") or "")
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
    if loc == "point":
        return "point_goal"
    return "setup_finish" if assists else "solo_effort"


def _classify_block(ev: Dict[str, Any]) -> str:
    if str(ev.get("impact") or "") == "big" or ev.get("story"):
        return "sacrifice_block"
    if str(ev.get("location") or "") == "point":
        return "point_block"
    sp = _pos(ev.get("shooter_pos"))
    if sp:
        attacking_home = str(ev.get("attacking_team") or "") == \
            str(ev.get("home_team") or "\0")
        net_x = 189.0 if attacking_home else 11.0
        if abs(net_x - sp[0]) >= 55:
            return "point_block"
    return "lane_block"


def _classify_miss(ev: Dict[str, Any]) -> str:
    hint = str(ev.get("miss_kind") or ev.get("outcome_detail") or "")
    if "post" in hint or "iron" in hint:
        return "post_miss"
    if "over" in hint or "high" in hint:
        return "over_net_miss"
    if _num(ev.get("quality")) >= 0.6:
        return "post_miss"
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


def classify_event(ev: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Classify one PBP event dict; None for non-target types."""
    if not isinstance(ev, dict):
        return None
    family = str(ev.get("type") or "")
    fn = _CLASSIFIERS.get(family)
    if fn is None:
        return None
    subtype = fn(ev)
    return {
        "family": family,
        "subtype": subtype,
        "label": SUBTYPES[family][subtype],
        "intensity": _INTENSITY.get(subtype, 1),
        "viz_hint": {
            "animation": _VIZ_ANIMATION.get(subtype, family),
            "focus": subtype,
            "intensity": _INTENSITY.get(subtype, 1),
        },
    }


def commentary_for(ev: Dict[str, Any],
                   classification: Optional[Dict[str, Any]] = None) -> str:
    """Original commentary line for an event (deterministic choice)."""
    cls = classification or classify_event(ev)
    if cls is None:
        return ""
    pool = _TEMPLATES[cls["subtype"]]
    identity = "|".join(str(x) for x in (
        cls["family"], cls["subtype"], ev.get("t"), ev.get("period"),
        _pid(ev.get("passer")) or _name(ev.get("passer"), ""),
        _pid(ev.get("shooter")) or _name(ev.get("shooter"), ""),
        _pid(ev.get("receiver")) or _name(ev.get("receiver"), ""),
        _pid(ev.get("goalie")) or _name(ev.get("goalie"), ""),
    ))
    idx = int(hashlib.sha1(identity.encode()).hexdigest()[:8], 16) % len(pool)
    assists = ev.get("assists") or []
    assist_txt = ""
    if assists:
        assist_txt = " (assists: " + ", ".join(
            _name(a, "a teammate") for a in assists) + ")"
    return pool[idx].format(
        P=_name(ev.get("passer"), "The passer"),
        R=_name(ev.get("receiver"), "a teammate"),
        I=_name(ev.get("interceptor"), "The defender"),
        S=_name(ev.get("shooter"), "The shooter"),
        G=_name(ev.get("goalie"), "The goalie"),
        B=_name(ev.get("blocker"), "The defender"),
        A=assist_txt,
    )


def enrich_event(ev: Dict[str, Any]) -> Dict[str, Any]:
    """Add subtype/commentary/viz_hint to ``ev`` in place; return it.

    Idempotent and never raises on malformed payloads: a classification
    failure leaves the event exactly as the engine produced it.
    """
    try:
        if not isinstance(ev, dict) or ev.get("subtype"):
            return ev
        cls = classify_event(ev)
        if cls is None:
            return ev
        ev["subtype"] = cls["subtype"]
        ev["subtype_label"] = cls["label"]
        ev["commentary"] = commentary_for(ev, cls)
        ev["viz_hint"] = cls["viz_hint"]
    except Exception:
        pass
    return ev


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
        if cls is None:
            return None
        family, subtype = cls["family"], cls["subtype"]
        self.counts[family] = self.counts.get(family, 0) + 1
        self.counts[f"{family}:{subtype}"] = \
            self.counts.get(f"{family}:{subtype}", 0) + 1
        quality = _num(ev.get("quality"), 0.0)
        if family == "pass":
            team = self._team(ev.get("attacking_team"))
            passer = self._player(ev.get("passer"))
            done = bool(ev.get("completed", True))
            for bucket in (team, passer):
                self._bump(bucket, "pass_attempts")
                self._bump(bucket, f"pass:{subtype}")
                self._bump(bucket, "pass_completed" if done
                           else "pass_failed")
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
        self.log.append({
            "t": ev.get("t"), "period": ev.get("period"),
            "family": family, "subtype": subtype,
            "commentary": ev.get("commentary") or commentary_for(ev, cls),
        })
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
        return {"counts": dict(self.counts), "teams": teams,
                "players": {k: {"name": v["name"],
                                "stats": dict(v["stats"])}
                            for k, v in self.players.items()},
                "log_tail": list(self.log[-25:])}

    def to_dict(self) -> Dict[str, Any]:
        return {"version": 1, "counts": dict(self.counts),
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
    return {"counts": {}, "teams": {}, "players": {}, "log_tail": []}
