# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Async-league bridge: transport envelopes <-> AsyncMPLeague rules core.

The host owns one :class:`AsyncHostSession`. Clients send lines/trade
submissions inside signed PDSS envelopes (see snapshot.py); the bridge
is the trust boundary between the wire and the rules core:

* The submitting team is stamped by the host from the peer session.
  Anything the envelope claims about identity is ignored.
* Client payloads are sanitized to plain bounded data. In particular
  ``partner_accepted`` / ``host_approved`` are stripped -- a client
  can never assert its trade partner's consent or the host's
  approval. Consent arrives as its own ``trade_accept`` submission
  from the partner's session; host approval only from the host UI.
* ``client_submission_id`` makes retries idempotent: a reconnecting
  client that resends gets the original ack, not a duplicate inbox
  entry (lines versions already supersede, trades would double-book).
* Resolution is host authority in the published RESOLUTION_ORDER.
  The bridge returns what the game layer must apply (accepted
  trades, final lines, waiver winners); the game layer applies,
  sims one day, and hands results back for the story digest.
  Apply failures are reported into the digest and ownership is
  re-synced from canonical state before the next round, so a
  refused trade can never wedge the league (no softlock).

State is one plain dict (``to_state``/``from_state``) persisted by
the game layer in ``league.revolutionary_state["async_mp"]``, so it
rides saves and the signed STATE_SYNC envelope to every client, there
without the submissions still waiting: those go to the designated
successor only, in its handoff bundle. No secrets are stored in it.
"""

from __future__ import annotations

import copy
import time
from typing import Any, Callable, Dict, Optional

import async_trade_assets as _assets
from async_mp_league import AsyncMPLeague

from . import snapshot as SNAP

#: Envelope kinds (inside the signed payload's "kind" field).
KIND_SUBMIT = "async_submit"
KIND_ACK = "async_ack"
KIND_STATE = "async_state"
KIND_DIGEST = "async_digest"

SUBMIT_KINDS = ("lines", "trade", "waiver_claim",
                "trade_accept", "trade_reject", "withdraw")

MAX_ID_LEN = 64
MAX_TRADE_ASSETS = _assets.MAX_ASSETS_PER_SIDE


def _sends(payload, side):
    """The players and picks one side of a trade gives up."""
    return frozenset(
        [f"player:{p}" for p in payload.get(side) or []]
        + [f"pick:{k}" for k in payload.get(f"{side}_picks") or []])

MAX_LINES_NODES = 400


def gm_id_for_team(team_id: str) -> str:
    """Stable GM identity for a human-run club. The transport already
    authenticated WHICH team a peer runs (claim + rejoin token +
    join secret); the rules core only needs a stable per-club GM."""
    return f"gm:{team_id}"


def wrap_envelope(kind: str, body: Dict[str, Any], secret=None) -> bytes:
    payload = {"kind": kind}
    payload.update(body or {})
    return SNAP.encode_signed_payload(payload, secret=secret)


def unwrap_envelope(blob: bytes, expected_kind: str,
                    secret=None) -> Dict[str, Any]:
    """Verify signature + kind. Raises SNAP.SnapshotTrustError /
    SnapshotError on any mismatch -- callers reject, never guess."""
    payload = SNAP.decode_signed_payload(blob, secret=secret)
    if payload.get("kind") != expected_kind:
        raise SNAP.SnapshotTrustError(
            f"async envelope kind {payload.get('kind')!r} != "
            f"{expected_kind!r}; rejected")
    return payload


# ---------------------------------------------------------------------------
# Sanitization (wire -> rules core)
# ---------------------------------------------------------------------------

def _clean_id(value) -> str:
    return str(value or "").strip()[:MAX_ID_LEN]




def _clean_lines(node, budget):
    """Bounded plain-data copy of a lines payload. Empty-string
    slots become None (the editor's empty slot), non-scalars that
    are not list/dict are dropped, total nodes are capped."""
    budget[0] -= 1
    if budget[0] < 0:
        return None
    if node is None or isinstance(node, bool):
        return node
    if isinstance(node, str):
        return _clean_id(node) or None
    if isinstance(node, (int, float)):
        return None  # player ids are strings; numbers are junk here
    if isinstance(node, (list, tuple)):
        return [_clean_lines(v, budget) for v in list(node)[:64]]
    if isinstance(node, dict):
        return {_clean_id(k): _clean_lines(v, budget)
                for k, v in list(node.items())[:32] if _clean_id(k)}
    return None


def sanitize_submission(kind: str, payload) -> Dict[str, Any]:
    """Whitelist one client submission payload. Raises ValueError
    with a player-readable reason on malformed input."""
    if kind not in SUBMIT_KINDS:
        raise ValueError(f"unsupported async submission kind: {kind!r}")
    if not isinstance(payload, dict):
        raise ValueError("submission payload must be an object")
    if kind == "lines":
        lines = payload.get("lines")
        if not isinstance(lines, (dict, list)):
            raise ValueError("lines submission needs a lines payload")
        return {"lines": _clean_lines(lines, [MAX_LINES_NODES])}
    if kind == "trade":
        # Players (roster/AHL/prospects/rights), draft picks,
        # retained salary both ways, pick protection -- whitelisted
        # by async_trade_assets. partner_accepted/host_approved are
        # deliberately NOT copied: consent/approval have their own
        # authenticated paths.
        return _assets.sanitize_trade_payload(payload)
    if kind == "waiver_claim":
        return _assets.sanitize_waiver_payload(payload)
    # trade_accept / trade_reject / withdraw reference an inbox entry.
    sid = _clean_id(payload.get("submission_id"))
    if not sid:
        raise ValueError("missing submission_id")
    return {"submission_id": sid}


def _unpack_canonical(raw):
    """Normalize a canonical_provider() result.

    Legacy shape: (teams, player_owners, waiver_wire, default_lines).
    Extended shape adds a fifth extras dict (pick_owners,
    player_info, pick_info, team_cap, waiver_priority -- see
    async_trade_assets.canonical_extras_from_teams), or the whole
    result may be one dict with those keys. Missing extras stay
    empty and the rules core fails picks/retention closed.
    """
    if isinstance(raw, dict):
        return (raw.get("teams") or {}, raw.get("player_owners") or {},
                raw.get("waiver_wire") or [],
                raw.get("default_lines") or {}, raw)
    teams, owners, wire, defaults = raw[:4]
    extras = raw[4] if len(raw) > 4 and isinstance(raw[4], dict) else {}
    return teams, owners, wire, defaults, extras


def _league_kwargs(extras):
    extras = extras or {}
    return {"pick_owners": extras.get("pick_owners"),
            "player_info": extras.get("player_info"),
            "pick_info": extras.get("pick_info"),
            "team_cap": extras.get("team_cap")}


# ---------------------------------------------------------------------------
# Host session
# ---------------------------------------------------------------------------

class AsyncHostSession:
    """Host-authoritative async league over the LAN transport.

    ``canonical_provider()`` returns ``(teams, player_owners,
    waiver_wire, default_lines)`` from the real game state, where
    ``teams`` maps team_id -> gm_id-or-None (use gm_id_for_team for
    human clubs). It is consulted before every submission/resolve
    so validation always runs against current truth.
    """

    def __init__(self, host_team_id: str,
                 canonical_provider: Callable,
                 league_id: str = "async-lan",
                 deadline_hours: float = 24.0,
                 caretaker_after: float = 7 * 24 * 3600):
        self.host_team_id = host_team_id
        self._canonical = canonical_provider
        self.enabled = False
        self.deadline_hours = float(deadline_hours)
        self._seen_client_ids: Dict[str, Dict[str, str]] = {}
        teams, owners, wire, defaults, extras = _unpack_canonical(
            self._canonical())
        self.league = AsyncMPLeague(
            league_id, host_gm_id=gm_id_for_team(host_team_id),
            teams=teams, player_owners=owners, waiver_wire=wire,
            default_lines=defaults, deadline=None,
            caretaker_after=caretaker_after, **_league_kwargs(extras))
        if extras.get("waiver_priority"):
            self.league.sync_canonical(
                waiver_priority=extras["waiver_priority"])

    # -- persistence -------------------------------------------------------
    def to_state(self) -> Dict[str, Any]:
        return {"version": 1, "enabled": self.enabled,
                "host_team_id": self.host_team_id,
                "deadline_hours": self.deadline_hours,
                "seen_client_ids": copy.deepcopy(self._seen_client_ids),
                "league": self.league.to_dict()}

    @classmethod
    def from_state(cls, state, host_team_id, canonical_provider):
        session = cls.__new__(cls)
        session.host_team_id = host_team_id
        session._canonical = canonical_provider
        session.enabled = bool((state or {}).get("enabled"))
        session.deadline_hours = float(
            (state or {}).get("deadline_hours", 24.0))
        session._seen_client_ids = copy.deepcopy(
            (state or {}).get("seen_client_ids") or {})
        league_dict = (state or {}).get("league")
        if isinstance(league_dict, dict) and league_dict:
            session.league = AsyncMPLeague.from_dict(league_dict)
            # Host seat may have moved (promoted client): authority
            # follows the current host club.
            session.league.host_gm_id = gm_id_for_team(host_team_id)
        else:
            teams, owners, wire, defaults, extras = _unpack_canonical(
                canonical_provider())
            session.league = AsyncMPLeague(
                "async-lan", host_gm_id=gm_id_for_team(host_team_id),
                teams=teams, player_owners=owners, waiver_wire=wire,
                default_lines=defaults, deadline=None,
                **_league_kwargs(extras))
        session.sync_canonical()
        return session

    # -- canonical sync / presence -----------------------------------------
    def sync_canonical(self):
        teams, owners, wire, defaults, extras = _unpack_canonical(
            self._canonical())
        self.league.sync_canonical(
            teams=teams, player_owners=owners, waiver_wire=wire,
            default_lines=defaults,
            waiver_priority=extras.get("waiver_priority"),
            **_league_kwargs(extras))

    def note_present(self, team_id: str, now: Optional[float] = None):
        """Connect/reconnect/claim: GM is back, caretaker stands down."""
        if team_id:
            self.league.heartbeat(gm_id_for_team(team_id),
                                  time.time() if now is None else now)

    def note_disconnect(self, team_id: str,
                        now: Optional[float] = None):
        """Disconnect: caretaker-eligible at once; submissions stand."""
        if team_id and team_id != self.host_team_id:
            self.league.note_absent(gm_id_for_team(team_id),
                                    time.time() if now is None else now)

    def enable(self, deadline_hours: Optional[float] = None,
               now: Optional[float] = None):
        now = time.time() if now is None else now
        if deadline_hours is not None:
            self.deadline_hours = max(0.05, float(deadline_hours))
        self.enabled = True
        self.sync_canonical()
        if self.league.round_state != "open":
            self.league.start_next_round(
                deadline=now + self.deadline_hours * 3600)
        elif self.league.deadline is None:
            self.league.deadline = now + self.deadline_hours * 3600
        return self.summary(for_team=self.host_team_id, now=now)

    def disable(self):
        self.enabled = False

    def due(self, now: Optional[float] = None) -> bool:
        return bool(self.enabled and self.league.due(
            time.time() if now is None else now))

    # -- submissions ---------------------------------------------------------
    def submit(self, team_id: str, kind: str, payload,
               version: int = 1, client_submission_id: str = "",
               now: Optional[float] = None) -> Dict[str, Any]:
        """Accept one submission from ``team_id`` (host-stamped).
        Returns the ack body for ASYNC_ACK. Never raises for bad
        input -- rejection is data the client renders."""
        now = time.time() if now is None else now
        ack = {"kind": KIND_ACK, "team_id": team_id,
               "submission_kind": kind, "round_id": self.league.round_id}
        if not self.enabled:
            return dict(ack, ok=False, status="rejected",
                        reason="async_disabled",
                        detail="The host has not enabled the async "
                               "league for this game.")
        if not team_id:
            return dict(ack, ok=False, status="rejected",
                        reason="no_team",
                        detail="Claim a team before submitting.")
        try:
            clean = sanitize_submission(kind, payload)
        except ValueError as exc:
            return dict(ack, ok=False, status="rejected",
                        reason="malformed", detail=str(exc))
        self.sync_canonical()
        if self.league.teams.get(team_id) != gm_id_for_team(team_id):
            return dict(ack, ok=False, status="rejected",
                        reason="not_human_team",
                        detail=f"{team_id} is not a human-run club.")
        client_id = _clean_id(client_submission_id)
        if client_id:
            prior = self._seen_client_ids.get(team_id, {}).get(client_id)
            if prior:
                sub = self.league.find_submission(prior,
                                                  include_archive=True)
                return dict(ack, ok=True, duplicate=True,
                            submission_id=prior,
                            status=sub.status if sub else "resolved",
                            reason=sub.reason if sub else "",
                            detail="Already received (retry ignored).")
        self.note_present(team_id, now)
        if kind in ("trade_accept", "trade_reject"):
            ok, detail = self.league.consent_trade(
                clean["submission_id"], team_id,
                accept=(kind == "trade_accept"))
            return dict(ack, ok=ok, submission_id=clean["submission_id"],
                        status="pending" if ok else "rejected",
                        reason="" if ok else "consent_refused",
                        detail=detail)
        if kind == "withdraw":
            ok, detail = self.league.withdraw(clean["submission_id"],
                                              team_id)
            return dict(ack, ok=ok, submission_id=clean["submission_id"],
                        status="rejected" if ok else "pending",
                        reason="withdrawn" if ok else "withdraw_refused",
                        detail=detail)
        try:
            version = int(version)
        except (TypeError, ValueError):
            version = 1
        if kind == "lines" and version < 1:
            # Client counters restart on reinstall; host assigns the
            # next version so a fresh client is never stale-locked.
            existing = [s.version for s in self.league.inbox
                        if s.team_id == team_id and s.kind == "lines"]
            version = (max(existing) + 1) if existing else 1
        sub = self.league.submit(team_id, gm_id_for_team(team_id), kind,
                                 clean, submitted_at=now,
                                 version=max(1, version))
        if client_id:
            self._seen_client_ids.setdefault(team_id, {})[client_id] = \
                sub.submission_id
        # Dry-run preview (ownership/picks/retention/cap, or waiver
        # eligibility) so the GM learns NOW that a deal is cap-illegal
        # instead of at the deadline. Still queued: earlier deals in
        # the round may free the room, and consent is still pending.
        preview = {}
        p_proj = {}
        if sub.status == "pending" and kind in ("trade", "waiver_claim"):
            try:
                p_ok, p_reason, p_detail, p_proj = \
                    self.league.preview_submission(sub)
                preview = {"preview_ok": p_ok,
                           "preview_reason": p_reason,
                           "preview_detail": p_detail,
                           "cap_projection": (p_proj.get("cap") or {}),
                           "retention_amounts": (
                               p_proj.get("retention_amounts") or {})}
            except Exception:
                preview = {}
        detail = sub.detail or (
            f"{kind} submission in the host inbox for "
            f"round {self.league.round_id}.")
        if preview and not preview["preview_ok"]:
            detail += (f" Preview: would be rejected at resolution "
                       f"({preview['preview_reason']}: "
                       f"{preview['preview_detail']})")
        elif preview:
            for warning in (p_proj.get("warnings") or []):
                detail += f" Warning: {warning}"
        return dict(ack, ok=sub.status == "pending",
                    submission_id=sub.submission_id, status=sub.status,
                    reason=sub.reason, detail=detail, **preview)

    def host_decide(self, submission_id: str, approve: bool,
                    note: str = "") -> Dict[str, Any]:
        sub = self.league.host_decide(_clean_id(submission_id),
                                      bool(approve), note)
        if sub is None:
            return {"ok": False,
                    "detail": "No pending submission with that id."}
        return {"ok": True, "submission_id": sub.submission_id,
                "host_decision": sub.host_decision,
                "detail": f"{sub.submission_id} "
                          f"{'approved' if approve else 'rejected'} "
                          f"by host."}

    # -- resolve / sim / digest ---------------------------------------------
    def resolve(self, force: bool = False,
                now: Optional[float] = None) -> Dict[str, Any]:
        """Resolve the open round (host authority). Returns the apply
        plan for the game layer; round is then LOCKED awaiting sim.
        Raises ValueError/PermissionError from the core unchanged."""
        now = time.time() if now is None else now
        self.sync_canonical()
        self.note_present(self.host_team_id, now)
        report = self.league.resolve_round(
            gm_id_for_team(self.host_team_id), now=now, force=force)
        by_id = {s.submission_id: s for s in self.league.inbox}
        trades, waivers = [], []
        seen_trade_keys = set()
        for sid in report.accepted:
            sub = by_id.get(sid)
            if sub is None:
                continue
            if sub.kind == "trade":
                # Each side with what it gives, whoever sent it in.
                key = frozenset({
                    (sub.team_id, _sends(sub.payload, "give")),
                    (sub.payload.get("partner_team", ""),
                     _sends(sub.payload, "get"))})
                if key in seen_trade_keys:
                    continue  # mirror submission: same deal
                seen_trade_keys.add(key)
                trades.append({
                    "submission_id": sid, "team_id": sub.team_id,
                    "partner_team": sub.payload.get("partner_team"),
                    "give": list(sub.payload.get("give", [])),
                    "get": list(sub.payload.get("get", [])),
                    "give_picks": list(
                        sub.payload.get("give_picks", [])),
                    "get_picks": list(sub.payload.get("get_picks", [])),
                    "retention_give": dict(
                        sub.payload.get("retention_give") or {}),
                    "retention_get": dict(
                        sub.payload.get("retention_get") or {}),
                    # Merged map = canonical proposal shape.
                    "retention": _assets.merged_retention(sub.payload),
                    "pick_protection": dict(
                        sub.payload.get("pick_protection") or {}),
                    "cap_projection": copy.deepcopy(
                        report.trade_projections.get(sid) or {}),
                    "manager": sub.gm_id})
            elif sub.kind == "waiver_claim":
                waivers.append({
                    "submission_id": sid, "team_id": sub.team_id,
                    "player_id": sub.payload.get("player_id")})
        human_teams = {t for t, gm in self.league.teams.items() if gm}
        final_lines = {t: copy.deepcopy(lines)
                       for t, lines in report.final_lines.items()
                       if t in human_teams}
        return {"report": report.to_dict(), "trades": trades,
                "waiver_claims": waivers, "final_lines": final_lines,
                "caretaker_teams": list(report.caretaker_teams),
                "can_sim": report.can_sim}

    def finish_round(self, results, apply_errors=(),
                     now: Optional[float] = None) -> Dict[str, Any]:
        """Record sim results, build the story digest, open the next
        round with a fresh deadline. Returns the digest body for
        ASYNC_DIGEST broadcast."""
        now = time.time() if now is None else now
        digest = self.league.mark_simmed(list(results or []))
        bullets = list(digest.bullets)
        for err in apply_errors or ():
            bullets.append(f"League office note: {err}")
        body = {"kind": KIND_DIGEST, "round_id": digest.round_id,
                "headline": digest.headline, "bullets": bullets,
                "digest": {"round_id": digest.round_id,
                           "headline": digest.headline,
                           "bullets": bullets},
                "report": (self.league.last_report.to_dict()
                           if self.league.last_report else None)}
        if self.enabled:
            self.league.start_next_round(
                deadline=now + self.deadline_hours * 3600)
            # Keep the seen ids across rounds: a client that resends
            # after the round rolls over must not double-book its trade
            # or claim. Bounded per club instead of cleared.
            for _tid, _ids in list(self._seen_client_ids.items()):
                while len(_ids) > 256:
                    _ids.pop(next(iter(_ids)))
            self.sync_canonical()
        return body

    def summary(self, for_team: Optional[str] = None,
                now: Optional[float] = None) -> Dict[str, Any]:
        now = time.time() if now is None else now
        body = self.league.summary(for_team=for_team, now=now)
        body.update({"kind": KIND_STATE, "enabled": self.enabled,
                     "host_team_id": self.host_team_id,
                     "deadline_hours": self.deadline_hours})
        if for_team == self.host_team_id:
            # Host inbox: every pending submission in full.
            body["inbox"] = [s.to_dict()
                             for s in self.league.inbox]
        return body
