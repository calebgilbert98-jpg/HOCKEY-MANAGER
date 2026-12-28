# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Spectator PBP/event stream: host feed + client receiver.

The host publishes play-by-play/event batches (one batch = one
``broadcast_spectator_events`` call, e.g. a period's events or a live
tick) inside signed data-only PDSS envelopes (snapshot.py, HMAC with
the join secret) -- a fake host cannot forge a feed a spectator
client will accept, and unsigned/legacy payloads are rejected.

No-softlock contract:
* Publishing never blocks on spectators: batches land in a bounded
  ring buffer (drop-oldest); a slow/dead peer is dropped by the
  host's existing broadcast path, never wedging the sim or advance.
* Spectators are teamless peers; they never enter the ready gate
  (net_host.active_managers), so a spectator disconnect cannot park
  the day.
* Reconnect: the client remembers the last ``feed_seq`` it applied
  and resubscribes with it; the host replays buffered batches after
  it. If the ring has already evicted what was missed, the host
  sends a signed ``spectator_gap`` notice and the client flags
  ``needs_resync`` (caller issues REQUEST_STATE) while continuing to
  apply the live stream -- a gap degrades to a resync, never a hang.
* Duplicates (replay overlapping live) are dropped by feed_seq.
"""
from __future__ import annotations

import math
import threading
import time
from collections import deque
from typing import Any, Dict, List, Optional, Tuple

from . import snapshot as SNAP

KIND_EVENT = "spectator_event"
KIND_GAP = "spectator_gap"

MAX_BATCHES = 512          # ring capacity (batches, not events)
MAX_EVENTS_PER_BATCH = 200
MAX_STR = 500
MAX_DEPTH = 4
MAX_ITEMS = 64
_DROP_KEYS = frozenset({
    "mp_gm_token", "rejoin_token", "gm_token", "join_secret",
    "pairing_code", "token", "password",
})


def _clean(node, depth=0):
    """Bounded plain-data copy; non-plain values become their str()."""
    if node is None or isinstance(node, bool):
        return node
    if isinstance(node, int):
        return node
    if isinstance(node, float):
        return node if math.isfinite(node) else 0.0
    if isinstance(node, str):
        return node[:MAX_STR]
    if depth >= MAX_DEPTH:
        return str(node)[:MAX_STR]
    if isinstance(node, dict):
        out = {}
        for k, v in list(node.items())[:MAX_ITEMS]:
            key = str(k)[:64]
            if key.lower() in _DROP_KEYS:
                continue
            out[key] = _clean(v, depth + 1)
        return out
    if isinstance(node, (list, tuple)):
        return [_clean(v, depth + 1) for v in list(node)[:MAX_ITEMS]]
    return str(node)[:MAX_STR]


def sanitize_events(events) -> Tuple[List[Dict[str, Any]], int]:
    """(clean events, dropped count). Non-dict events are wrapped."""
    clean, dropped = [], 0
    for ev in list(events or []):
        if len(clean) >= MAX_EVENTS_PER_BATCH:
            dropped += 1
            continue
        clean.append(_clean(ev) if isinstance(ev, dict)
                     else {"text": str(ev)[:MAX_STR]})
    return clean, dropped


class SpectatorFeed:
    """Host-side bounded ring of signed event batches."""

    def __init__(self, secret, max_batches: int = MAX_BATCHES):
        self._secret = secret
        self._lock = threading.Lock()
        self._ring: deque = deque(maxlen=max(1, int(max_batches)))
        self._seq = 0
        self.stats = {"published": 0, "events": 0, "dropped_events": 0,
                      "replays": 0, "gaps": 0}

    @property
    def latest_seq(self) -> int:
        with self._lock:
            return self._seq

    def publish(self, game_id: str, events, meta: Optional[Dict] = None
                ) -> Tuple[int, bytes]:
        """Append one batch; returns (feed_seq, signed envelope)."""
        clean, dropped = sanitize_events(events)
        with self._lock:
            self._seq += 1
            seq = self._seq
            body = {"kind": KIND_EVENT, "feed_seq": seq,
                    "game_id": str(game_id or "")[:64],
                    "ts": time.time(), "events": clean,
                    "meta": _clean(meta or {})}
            envelope = SNAP.encode_signed_payload(body, secret=self._secret)
            self._ring.append((seq, envelope))
            self.stats["published"] += 1
            self.stats["events"] += len(clean)
            self.stats["dropped_events"] += dropped
            return seq, envelope

    def replay(self, since_seq: int) -> Tuple[Optional[bytes], List[bytes]]:
        """(gap_envelope_or_None, [envelopes after since_seq]).

        since_seq == 0: live-only join -- just the latest batch for
        context (full state comes via STATE_SYNC). since_seq < 0:
        everything buffered. since_seq > 0: reconnect replay; a gap
        envelope precedes the replay when missed batches were evicted.
        """
        with self._lock:
            items = list(self._ring)
            latest = self._seq
            if not items:
                return None, []
            if since_seq == 0:
                return None, [items[-1][1]]
            if since_seq < 0:
                self.stats["replays"] += len(items)
                return None, [env for _, env in items]
            missed = [env for seq, env in items if seq > since_seq]
            oldest = items[0][0]
            self.stats["replays"] += len(missed)
            if since_seq < latest and oldest > since_seq + 1:
                self.stats["gaps"] += 1
                gap = SNAP.encode_signed_payload({
                    "kind": KIND_GAP, "requested_since": int(since_seq),
                    "oldest_available": oldest, "latest": latest,
                }, secret=self._secret)
                return gap, missed
            return None, missed


def unwrap(blob: bytes, secret) -> Dict[str, Any]:
    """Verify a spectator envelope. Raises SNAP.SnapshotError."""
    body = SNAP.decode_signed_payload(bytes(blob or b""), secret=secret)
    if body.get("kind") not in (KIND_EVENT, KIND_GAP):
        raise SNAP.SnapshotTrustError(
            f"spectator envelope kind {body.get('kind')!r} rejected")
    return body


class SpectatorReceiver:
    """Client-side ordering/dedupe/gap tracking for the feed."""

    def __init__(self):
        self.last_seq = 0
        self.needs_resync = False
        self.stats = {"applied": 0, "duplicates": 0, "gaps": 0,
                      "rejected": 0}

    def accept(self, body: Dict[str, Any]) -> str:
        """Apply one verified envelope body.

        Returns "ok" | "duplicate" | "gap". On gap the batch is still
        applied and last_seq advances (live stream continues);
        needs_resync tells the caller to REQUEST_STATE.
        """
        if body.get("kind") == KIND_GAP:
            self.needs_resync = True
            self.stats["gaps"] += 1
            return "gap"
        try:
            seq = int(body.get("feed_seq") or 0)
        except (TypeError, ValueError):
            seq = 0
        if seq <= 0 or seq <= self.last_seq:
            self.stats["duplicates"] += 1
            return "duplicate"
        status = "ok"
        if self.last_seq and seq > self.last_seq + 1:
            status = "gap"
            self.needs_resync = True
            self.stats["gaps"] += 1
        self.last_seq = seq
        self.stats["applied"] += 1
        return status

    def mark_resynced(self) -> None:
        self.needs_resync = False
