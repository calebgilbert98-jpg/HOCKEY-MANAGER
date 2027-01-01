#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""World event scheduler: dated events that change the hockey world.

A career world is not static: arenas open, affiliations flip, players
transfer between leagues, bans start and expire, veterans retire on a
known date, rule sheets change era, expansion clubs arrive.  This
module is the single dated queue for all of that (original design):

- events are plain data (``kind`` + ISO ``date`` + JSON payload), so
  they persist in the save and ride MP state sync;
- :meth:`WorldEventScheduler.advance_to` applies everything due, in
  date order, exactly once -- catch-up jumps and day-by-day play land
  on the same world, and re-advancing is a no-op;
- applying an event mutates a plain ``world`` dict (arenas,
  affiliations, player locations, bans, retirements, pending
  expansion) and, for rule changes, edits the rule-sheet book into a
  new era.  Heavy machinery (actually running an expansion draft,
  moving a rostered player) stays with its owning system: the
  scheduler records the dated fact and queues the work, it does not
  reach into live rosters;
- every application returns a news line, so the inbox/headlines layer
  can announce world changes the day they happen.
"""
from __future__ import annotations

import copy
import itertools
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable, Dict, List, Optional, Tuple

__all__ = [
    "EVENT_KINDS", "WorldEvent", "WorldEventScheduler", "empty_world",
    "validate_payload",
]

EVENT_KINDS = (
    "arena",        # {team, arena, capacity?, city?}
    "affiliation",  # {club, parent}  (parent None = independent)
    "transfer",     # {player, from_team?, to_team, league?}
    "ban",          # {player, until?, reason?}
    "retirement",   # {player, team?}
    "rule_change",  # {league_code, from_season, changes:{field:value}}
    "expansion",    # {league_code, teams:[{name, city, ...}], season?}
)

_REQUIRED = {
    "arena": ("team", "arena"),
    "affiliation": ("club",),
    "transfer": ("player", "to_team"),
    "ban": ("player",),
    "retirement": ("player",),
    "rule_change": ("league_code", "from_season", "changes"),
    "expansion": ("league_code", "teams"),
}


def _as_date(value: Any) -> Optional[date]:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (ValueError, TypeError):
        return None


def validate_payload(kind: str, payload: Any) -> List[str]:
    """Payload legality for one event kind; empty list = schedulable."""
    if kind not in EVENT_KINDS:
        return [f"unknown event kind {kind!r}"]
    if not isinstance(payload, dict):
        return ["payload must be a dict"]
    errors = [f"{kind} event missing {k!r}"
              for k in _REQUIRED[kind] if payload.get(k) in (None, "")]
    if kind == "arena" and payload.get("capacity") is not None:
        try:
            if int(payload["capacity"]) < 1000:
                errors.append("arena capacity below 1000")
        except (TypeError, ValueError):
            errors.append("arena capacity is not a number")
    if kind == "ban" and payload.get("until") is not None \
            and _as_date(payload["until"]) is None:
        errors.append("ban 'until' is not an ISO date")
    if kind == "rule_change":
        if not isinstance(payload.get("changes"), dict) \
                or not payload.get("changes"):
            errors.append("rule_change needs a non-empty changes dict")
        try:
            int(payload.get("from_season"))
        except (TypeError, ValueError):
            errors.append("rule_change from_season is not a year")
    if kind == "expansion":
        teams = payload.get("teams")
        if not isinstance(teams, list) or not teams:
            errors.append("expansion needs at least one team spec")
        elif any(not isinstance(t, dict) or not t.get("name")
                 for t in teams):
            errors.append("each expansion team needs a name")
    return errors


def empty_world() -> Dict[str, Any]:
    """The plain-dict world the scheduler mutates (persisted as-is)."""
    return {"arenas": {}, "affiliations": {}, "player_teams": {},
            "transfers": [], "bans": {}, "retirements": [],
            "pending_expansion": [], "applied_log": []}


@dataclass
class WorldEvent:
    id: str
    date: str                       # ISO yyyy-mm-dd
    kind: str
    payload: Dict[str, Any] = field(default_factory=dict)
    status: str = "pending"         # pending | applied | cancelled
    applied_on: Optional[str] = None
    note: str = ""
    repeat_years: int = 0           # >0: reschedule +N years on apply

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "date": self.date, "kind": self.kind,
                "payload": copy.deepcopy(self.payload),
                "status": self.status, "applied_on": self.applied_on,
                "note": self.note, "repeat_years": self.repeat_years}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WorldEvent":
        return cls(id=str(data["id"]), date=str(data["date"]),
                   kind=str(data["kind"]),
                   payload=dict(data.get("payload") or {}),
                   status=str(data.get("status") or "pending"),
                   applied_on=data.get("applied_on"),
                   note=str(data.get("note") or ""),
                   repeat_years=int(data.get("repeat_years") or 0))


class WorldEventScheduler:
    """Dated event queue with idempotent, catch-up-safe application."""

    VERSION = 1
    _ids = itertools.count(1)

    def __init__(self, events: Optional[List[WorldEvent]] = None):
        self.events: List[WorldEvent] = list(events or [])
        self.last_advance: Optional[str] = None

    # -- queue management ------------------------------------------------
    def schedule(self, on: Any, kind: str, payload: Dict[str, Any],
                 note: str = "", repeat_years: int = 0,
                 event_id: Optional[str] = None
                 ) -> Tuple[Optional[WorldEvent], List[str]]:
        """Queue an event; ``(event, [])`` or ``(None, errors)``."""
        d = _as_date(on)
        if d is None:
            return None, [f"unparseable date {on!r}"]
        errors = validate_payload(kind, payload)
        if errors:
            return None, errors
        ev = WorldEvent(
            id=event_id or f"we{next(self._ids):06d}-{d.isoformat()}",
            date=d.isoformat(), kind=kind,
            payload=copy.deepcopy(payload), note=note,
            repeat_years=int(repeat_years or 0))
        if any(e.id == ev.id for e in self.events):
            return None, [f"duplicate event id {ev.id!r}"]
        self.events.append(ev)
        return ev, []

    def cancel(self, event_id: str) -> bool:
        for ev in self.events:
            if ev.id == event_id and ev.status == "pending":
                ev.status = "cancelled"
                return True
        return False

    def reschedule(self, event_id: str, on: Any) -> bool:
        d = _as_date(on)
        if d is None:
            return False
        for ev in self.events:
            if ev.id == event_id and ev.status == "pending":
                ev.date = d.isoformat()
                return True
        return False

    def pending(self, kind: Optional[str] = None) -> List[WorldEvent]:
        return sorted((e for e in self.events
                       if e.status == "pending"
                       and (kind is None or e.kind == kind)),
                      key=lambda e: (e.date, e.id))

    def due(self, on: Any) -> List[WorldEvent]:
        d = _as_date(on)
        if d is None:
            return []
        return [e for e in self.pending() if e.date <= d.isoformat()]

    # -- application -----------------------------------------------------
    def advance_to(self, on: Any, world: Dict[str, Any],
                   rule_book: Any = None,
                   handlers: Optional[Dict[str, Callable]] = None
                   ) -> List[Dict[str, Any]]:
        """Apply every event due by ``on``; return applied records.

        Each record: ``{id, date, kind, news}``.  Already-applied and
        cancelled events never re-fire; expired bans are lifted and
        reported the same way.  ``handlers[kind](event, world)`` may
        override the built-in application for a kind (return a news
        string); a handler raising leaves the event pending.
        """
        d = _as_date(on)
        if d is None:
            return []
        applied: List[Dict[str, Any]] = []

        def _expire_bans(through):
            bans = world.get("bans") or {}
            for player, ban in list(bans.items()):
                until = _as_date((ban or {}).get("until"))
                if until is not None and until <= through:
                    del bans[player]
                    news = (f"{player}'s ban expires; "
                            f"he is eligible again.")
                    world.setdefault("applied_log", []).append(
                        {"id": f"ban-expiry-{player}",
                         "date": until.isoformat(),
                         "kind": "ban_expiry", "news": news})
                    applied.append({"id": f"ban-expiry-{player}",
                                    "date": until.isoformat(),
                                    "kind": "ban_expiry", "news": news})

        # A yearly event books its next date while it is applied, so a long
        # jump keeps asking until nothing new is due.
        tried = set()
        while True:
            ev = next((e for e in self.due(d) if id(e) not in tried), None)
            if ev is None:
                break
            tried.add(id(ev))
            _expire_bans(_as_date(ev.date))
            try:
                news = self._apply(ev, world, rule_book, handlers)
            except Exception as exc:
                applied.append({"id": ev.id, "date": ev.date,
                                "kind": ev.kind, "news": None,
                                "error": str(exc)})
                continue
            ev.status = "applied"
            ev.applied_on = d.isoformat()
            world.setdefault("applied_log", []).append(
                {"id": ev.id, "date": ev.date, "kind": ev.kind,
                 "news": news})
            applied.append({"id": ev.id, "date": ev.date,
                            "kind": ev.kind, "news": news})
            if ev.repeat_years > 0:
                nxt = _as_date(ev.date)
                try:
                    nxt = nxt.replace(year=nxt.year + ev.repeat_years)
                except ValueError:      # Feb 29 -> Feb 28
                    nxt = nxt.replace(year=nxt.year + ev.repeat_years,
                                      day=28)
                self.schedule(nxt, ev.kind, ev.payload, note=ev.note,
                              repeat_years=ev.repeat_years)
        # Ban expiry is a dated world change too.
        _expire_bans(d)
        if self.last_advance is None or d.isoformat() > self.last_advance:
            self.last_advance = d.isoformat()
        return applied

    def _apply(self, ev: WorldEvent, world: Dict[str, Any],
               rule_book: Any, handlers) -> str:
        if handlers and ev.kind in handlers:
            return str(handlers[ev.kind](ev, world) or "")
        p = ev.payload
        if ev.kind == "arena":
            world.setdefault("arenas", {})[str(p["team"])] = {
                "arena": p["arena"], "capacity": p.get("capacity"),
                "city": p.get("city"), "since": ev.date}
            cap = (f" ({int(p['capacity']):,} seats)"
                   if p.get("capacity") else "")
            return f"{p['team']} move into {p['arena']}{cap}."
        if ev.kind == "affiliation":
            parent = p.get("parent")
            world.setdefault("affiliations", {})[str(p["club"])] = parent
            return (f"{p['club']} become the affiliate of {parent}."
                    if parent else
                    f"{p['club']} go independent, ending their affiliation.")
        if ev.kind == "transfer":
            world.setdefault("player_teams", {})[str(p["player"])] = \
                p["to_team"]
            world.setdefault("transfers", []).append(
                {"player": p["player"], "from_team": p.get("from_team"),
                 "to_team": p["to_team"], "league": p.get("league"),
                 "date": ev.date})
            src = f" from {p['from_team']}" if p.get("from_team") else ""
            return f"{p['player']} transfers{src} to {p['to_team']}."
        if ev.kind == "ban":
            world.setdefault("bans", {})[str(p["player"])] = {
                "since": ev.date, "until": p.get("until"),
                "reason": p.get("reason") or ""}
            until = f" until {p['until']}" if p.get("until") else ""
            return f"{p['player']} is banned{until}."
        if ev.kind == "retirement":
            rec = {"player": p["player"], "team": p.get("team"),
                   "date": ev.date}
            world.setdefault("retirements", []).append(rec)
            world.get("player_teams", {}).pop(str(p["player"]), None)
            return f"{p['player']} announces his retirement."
        if ev.kind == "rule_change":
            if rule_book is None:
                raise ValueError("rule_change event needs a rule book")
            ok, errors = rule_book.schedule_rule_change(
                str(p["league_code"]), int(p["from_season"]),
                dict(p["changes"]))
            if not ok:
                raise ValueError("; ".join(errors))
            fields_txt = ", ".join(sorted(p["changes"]))
            return (f"{p['league_code']} rule change from "
                    f"{p['from_season']}: {fields_txt}.")
        if ev.kind == "expansion":
            world.setdefault("pending_expansion", []).append(
                {"league_code": p["league_code"],
                 "teams": copy.deepcopy(p["teams"]),
                 "season": p.get("season"), "date": ev.date,
                 "event_id": ev.id})
            names = ", ".join(str(t["name"]) for t in p["teams"])
            return f"{p['league_code']} expansion approved: {names}."
        raise ValueError(f"unknown event kind {ev.kind!r}")

    # -- queries ---------------------------------------------------------
    def is_banned(self, world: Dict[str, Any], player: Any,
                  on: Any = None) -> bool:
        ban = (world.get("bans") or {}).get(str(player))
        if not ban:
            return False
        d, until = _as_date(on), _as_date(ban.get("until"))
        return not (d is not None and until is not None and until <= d)

    def upcoming(self, on: Any, days: int = 30) -> List[WorldEvent]:
        d = _as_date(on)
        if d is None:
            return []
        from datetime import timedelta
        end = (d + timedelta(days=int(days))).isoformat()
        return [e for e in self.pending()
                if d.isoformat() <= e.date <= end]

    # -- persistence -----------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        return {"version": self.VERSION,
                "last_advance": self.last_advance,
                "events": [e.to_dict() for e in self.events]}

    @classmethod
    def from_dict(cls, data: Any) -> "WorldEventScheduler":
        sched = cls()
        if isinstance(data, dict):
            sched.last_advance = data.get("last_advance")
            for row in data.get("events") or []:
                try:
                    sched.events.append(WorldEvent.from_dict(row))
                except (KeyError, TypeError, ValueError):
                    continue
        return sched
