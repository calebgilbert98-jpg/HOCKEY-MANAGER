#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""EHM-lessons world layer: one persisted home for the four systems.

- ``commentary_micro_events`` -- event-grain PBP subtypes/commentary/stats
- ``league_rule_sheets``      -- per-league editable, era-aware rules
- ``league_structure_validator`` -- pre-career legality gate
- ``world_event_scheduler``   -- dated arena/affiliation/transfer/ban/
  retirement/rule/expansion events

State lives in ``league.revolutionary_state["ehm_world"]`` as plain
JSON-able data, so it rides the existing save system and MP host
snapshot with no save-format change; old saves lazy-init defaults.
The day loop advances the scheduler from ``pipeline_live.daily_tick``
(host authority, idempotent), and every applied event's news line is
queued on the state for the inbox/headlines layer to drain.
"""
from __future__ import annotations

import copy
import logging
from typing import Any, Dict, List, Optional, Tuple

__all__ = [
    "ensure_state", "rule_book", "save_rule_book", "scheduler",
    "save_scheduler", "world", "schedule_event", "advance_world",
    "drain_news", "validate_career", "summary",
]

VERSION = 1
_NEWS_CAP = 200


_log = logging.getLogger(__name__)


def ensure_state(league: Any) -> Dict[str, Any]:
    """The ehm_world state dict on the league (created lazily)."""
    try:
        import revolutionary_systems as _rs
        root = _rs.ensure_state(league)
    except Exception:
        root = getattr(league, "revolutionary_state", None)
        if not isinstance(root, dict):
            root = {}
            try:
                league.revolutionary_state = root
            except Exception:
                pass
    st = root.get("ehm_world")
    if not isinstance(st, dict):
        from league_rule_sheets import default_book
        from world_event_scheduler import empty_world
        st = {"version": VERSION,
              "rule_sheets": default_book().to_dict(),
              "scheduler": {"version": 1, "last_advance": None,
                            "events": []},
              "world": empty_world(),
              "news_queue": []}
        root["ehm_world"] = st
    elif st.get("version") != VERSION:
        # An older save: keep what it has, fill in what it lacks (below).
        st["version"] = VERSION
    st.setdefault("news_queue", [])
    if not isinstance(st.get("world"), dict):
        from world_event_scheduler import empty_world
        st["world"] = empty_world()
    return st


def rule_book(league: Any):
    from league_rule_sheets import RuleSheetBook
    return RuleSheetBook.from_dict(ensure_state(league).get("rule_sheets"))


def save_rule_book(league: Any, book: Any) -> None:
    ensure_state(league)["rule_sheets"] = book.to_dict()


def scheduler(league: Any):
    from world_event_scheduler import WorldEventScheduler
    return WorldEventScheduler.from_dict(
        ensure_state(league).get("scheduler"))


def save_scheduler(league: Any, sched: Any) -> None:
    ensure_state(league)["scheduler"] = sched.to_dict()


def world(league: Any) -> Dict[str, Any]:
    return ensure_state(league)["world"]


def schedule_event(league: Any, on: Any, kind: str,
                   payload: Dict[str, Any], **kwargs
                   ) -> Tuple[Optional[Any], List[str]]:
    """Queue a dated world event and persist the queue."""
    sched = scheduler(league)
    ev, errors = sched.schedule(on, kind, payload, **kwargs)
    if ev is not None:
        save_scheduler(league, sched)
    return ev, errors


def advance_world(league: Any, on: Any) -> List[Dict[str, Any]]:
    """Apply due world events; queue news; persist.  Never raises."""
    try:
        st = ensure_state(league)
        sched = scheduler(league)
        book = rule_book(league)
        applied = sched.advance_to(on, st["world"], rule_book=book)
        if applied:
            save_scheduler(league, sched)
            save_rule_book(league, book)
            queue = st.setdefault("news_queue", [])
            for rec in applied:
                if rec.get("news"):
                    queue.append({"date": rec["date"], "kind": rec["kind"],
                                  "news": rec["news"]})
            del queue[:-_NEWS_CAP]
        return applied
    except Exception:
        _log.warning("world events could not advance", exc_info=True)
        return []


def drain_news(league: Any) -> List[Dict[str, Any]]:
    st = ensure_state(league)
    news = list(st.get("news_queue") or [])
    st["news_queue"] = []
    return news


def validate_career(league: Any, season: Optional[int] = None,
                    league_code: str = "NHL"):
    """Pre-career legality report for the live league + its rule book."""
    from league_structure_validator import validate_live_league
    return validate_live_league(league, season=season,
                                rule_book=rule_book(league),
                                league_code=league_code)


def summary(league: Any) -> Dict[str, Any]:
    st = ensure_state(league)
    sched = scheduler(league)
    w = st["world"]
    return {
        "leagues": rule_book(league).league_codes(),
        "pending_events": len(sched.pending()),
        "next_events": [{"date": e.date, "kind": e.kind}
                        for e in sched.pending()[:5]],
        "arenas": len(w.get("arenas") or {}),
        "affiliations": len(w.get("affiliations") or {}),
        "bans": len(w.get("bans") or {}),
        "retirements": len(w.get("retirements") or []),
        "pending_expansion": len(w.get("pending_expansion") or []),
        "news_queued": len(st.get("news_queue") or []),
    }


def serialize(league: Any) -> Dict[str, Any]:
    return copy.deepcopy(ensure_state(league))


def restore(league: Any, data: Any) -> Dict[str, Any]:
    if isinstance(data, dict) and data.get("version") == VERSION:
        try:
            import revolutionary_systems as _rs
            root = _rs.ensure_state(league)
        except Exception:
            root = getattr(league, "revolutionary_state", None)
            if not isinstance(root, dict):
                root = {}
                league.revolutionary_state = root
        root["ehm_world"] = copy.deepcopy(data)
    return ensure_state(league)
