# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Client-side multiplayer connection for Puck Dynasty (Phase 1).

Connects to a :class:`multiplayer.net_host.MultiplayerHost` over a
virtual LAN (Radmin VPN / ZeroTier / Hamachi). The client holds no
authority: it renders whatever STATE_SYNC snapshots the host sends
and funnels management intent back as ACTION messages.

Threading model
---------------
* One daemon receive thread decodes the stream and pushes UI-ready
  events onto ``events``. The UI thread drains it with
  a polling timer -- network threads never touch widgets.
* Sends are serialized with a lock; ``send_action`` returns the
  message seq so ACTION_ACK / ACTION_REJECT can be correlated.

Crash fallback
--------------
Every applied STATE_SYNC snapshot is also written to a single
rotating file (``saves/checkpoints/client_last_sync.hm``). If the
host dies mid-session, any client can promote that file to a new
hosted game. One file, overwritten each time -- the checkpoints
folder never grows.

Snapshot trust + coalescing
---------------------------
STATE_SYNC payloads are SIGNED data-only envelopes
(multiplayer/snapshot.py) decoded on a dedicated decoder thread --
never ``pickle.loads`` of network bytes. Unsigned envelopes and
legacy pickle snapshots are rejected outright (no trusted-host
override); a pairing code / join secret is required to connect at
all. The event handed to the game layer still carries
``save_bytes`` in the legacy gzip-pickle byte format the game
already consumes, but those bytes are re-encoded locally from
validated data (fallback file likewise), so Load Game /
promote-to-host are unchanged. The host must prove secret
knowledge in WELCOME before the client sends its rejoin token.

Acting-host recovery
--------------------
The client tracks lineage/epoch/successor order, verifies and
persists signed HOST_HANDOFF bundles (full bundle only when it is
the designated successor), and can rediscover + reconnect to an
acting host after the original host process dies
(discover_and_reconnect / watch_for_acting_host). A WELCOME from a
lower epoch than one already seen is refused as stale/split-brain.

Snapshots coalesce latest-only at two points: a sync arriving while
the decoder is busy replaces the pending one, and poll_events()
drops all but the newest state_sync in a drained batch. A burst of
broadcasts therefore costs one decode + one game-layer restore, not
one per broadcast; skipped snapshots are counted in ``stats``.
"""

from __future__ import annotations

import os
import queue
import socket
import threading
import time
from typing import Dict, List, Optional, Tuple

import user_paths

from . import PROTOCOL_VERSION
from . import acting_host as AH
from . import protocol as P
from . import snapshot as SNAP
from . import spectator as SPEC
from .protocol import MessageReader, ProtocolError

RECV_BYTES = 65536
CONNECT_TIMEOUT = 10.0
WELCOME_TIMEOUT = 10.0
#: Per-syscall socket timeout once connected. Without it a sendall to
#: a dead-but-not-reset host blocks forever, hanging disconnect/exit.
#: It also applies to recv; the recv loop treats timeouts as idle.
#: Per send() wait, not per message, so a slow-but-progressing
#: STATE_SYNC transfer is unaffected.
SEND_TIMEOUT = 10.0

#: Single rotating emergency fallback written on every STATE_SYNC.
CLIENT_FALLBACK_PATH = os.path.join(user_paths.saves_dir(), "checkpoints",
                                    "client_last_sync.hm")


class ConnectionError(Exception):
    """Raised when the client cannot reach / handshake with a host."""


def get_machine_token() -> str:
    """This machine's stable multiplayer identity, persisted across sessions.

    Used as the GM token: the host stamps it on claimed teams and saves it,
    so the GM's seat survives host restarts and they reclaim their club on
    rejoin. Also used by a host to stamp its own team.
    """
    try:
        from user_paths import saves_dir
        _dir = saves_dir()
        os.makedirs(_dir, exist_ok=True)
        _path = os.path.join(_dir, "mp_client_token")
        # It used to be one file per computer: a seat claimed then is still
        # found, unless this profile keeps its own data folder.
        _old = os.path.join(os.path.expanduser("~"), ".puck-dynasty",
                            "mp_client_token")
        _tok = ""
        for _from in (_path,) if os.environ.get("PD_USER_DATA") \
                else (_path, _old):
            try:
                with open(_from, "r") as fh:
                    _tok = (fh.read() or "").strip()
            except OSError:
                continue
            if _tok and _from == _path:
                return _tok
        import uuid as _uuid
        _tok = _tok or _uuid.uuid4().hex
        try:
            with open(_path, "w") as fh:
                fh.write(_tok)
        except OSError:
            pass
        return _tok
    except Exception:
        import uuid as _uuid
        return _uuid.uuid4().hex


class MultiplayerClient:
    """Connection to a multiplayer host. UI-agnostic; see module docstring."""

    def __init__(self, name: str,
                 fallback_path: str = CLIENT_FALLBACK_PATH,
                 join_secret=None,
                 allow_legacy_pickle: Optional[bool] = None,
                 expose_save_data: bool = False,
                 handoff_path: str = AH.HANDOFF_PATH,
                 build_identity: Optional[Dict[str, str]] = None):
        """``join_secret`` (or env PUCK_MP_JOIN_SECRET) is the league
        pairing code: REQUIRED. Hosts generate one by default and
        show it in their lobby; with no code configured connect()
        refuses with instructions instead of joining unsigned.
        ``allow_legacy_pickle`` is accepted for call-site
        compatibility but no longer accepts anything -- legacy
        snapshots are always rejected.
        ``expose_save_data`` adds the decoded dict to state_sync
        events so the game layer can skip unpickling save_bytes
        (integrator hook; off by default to avoid holding both)."""
        self.name = (name or "Player")[:32]
        #: The name the host actually gave us (it renames duplicates,
        #: "Player" -> "Player (2)"); TEAM_CLAIMED is matched against it.
        self.assigned_name = None
        #: PD-29: this client's pinned build, sent in HELLO and
        #: checked against the host's WELCOME before the rejoin
        #: token is presented.
        self.build_identity = P.normalize_build_identity(
            build_identity if build_identity is not None
            else P.local_build_identity())
        self._join_secret = SNAP._secret_bytes(join_secret)
        self._allow_legacy_pickle = False
        self._handoff_path = handoff_path
        self._expose_save_data = bool(expose_save_data)
        self._legacy_warning_shown = False
        #: Counters for perf/trust observability (qa + diagnostics).
        self.stats = {
            "syncs_received": 0, "syncs_decoded": 0,
            "syncs_coalesced": 0, "syncs_rejected": 0,
            "fallback_writes": 0,
            "handoffs_received": 0, "handoffs_rejected": 0,
            "reconnects": 0,
            "spectator_applied": 0, "spectator_rejected": 0,
        }
        #: Spectator feed ordering/dedupe/gap state; survives
        #: reconnect so resubscribe replays exactly what was missed.
        self.spectator = SPEC.SpectatorReceiver()
        self.spectator_supported = False
        self._spectator_subscribed = False
        # Acting-host tracking (lineage/epoch/successors/endpoint).
        self.lineage_id: str = ""
        self.host_epoch: int = 0
        self.successor_order: List[str] = []
        self.host_team_id: str = ""
        self.host_addr: str = ""
        self.handoff_bundle: Optional[Dict] = None
        self.successor_endpoint: Dict = {}
        self._last_team_id: Optional[str] = None
        # Latest-only pending snapshot slot for the decoder thread.
        self._sync_cond = threading.Condition()
        self._pending_sync: Optional[Tuple[bytes, str, str, str]] = None
        self._decoder_thread: Optional[threading.Thread] = None
        self._decoder_stop = False
        # Events that arrived during connect()'s WELCOME wait (a
        # late-join STATE_SYNC can land in the same batch) -- spilled
        # here and delivered by the next poll_events(), never dropped.
        self._connect_spill: List[Tuple[str, Dict]] = []
        self.events: "queue.Queue[Tuple[str, Dict]]" = queue.Queue()
        self._sock: Optional[socket.socket] = None
        self._reader = MessageReader()
        self._seq = 0
        self._seq_lock = threading.Lock()
        self._send_lock = threading.Lock()
        self._running = threading.Event()
        self._recv_thread: Optional[threading.Thread] = None
        self._fallback_path = fallback_path
        self._disconnect_reported = False

        self.session_id: Optional[str] = None
        self.team_id: Optional[str] = None
        #: Host advertised async-league submissions in WELCOME.
        #: False on an old host: submit raises with an update message
        #: instead of silently dropping moves.
        self.async_supported: bool = False
        self._async_warned: bool = False
        #: Port of the host we're connected to (for host-migration reuse).
        self.port: int = 0
        self.game_date: str = "unknown"
        self.managers: List[Dict[str, str]] = []
        #: Full claimable team roster from WELCOME (may be empty on old hosts).
        self.teams: List[Dict[str, str]] = []
        #: seq -> action name, for correlating ACKs.
        self._pending_actions: Dict[int, str] = {}

    @property
    def join_secret_configured(self) -> bool:
        """True when a join secret authenticates the host (UI only)."""
        return bool(self._join_secret)

    def join_secret_for_local_display(self) -> str:
        """The configured secret, for this machine's UI / host
        promotion only. Never log, persist, or broadcast it; the
        host only ever sees HMAC proofs of it."""
        value = self._join_secret or ""
        return value.decode("utf-8", "replace") \
            if isinstance(value, bytes) else str(value)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    @staticmethod
    def _rejoin_token() -> str:
        """Stable client identity for rejoin, persisted across sessions.

        Stored in the user's saves dir so a dropped client is recognized
        when it reconnects and gets its team claim restored by the host.
        """
        return get_machine_token()

    @property
    def is_successor(self) -> bool:
        """True when this client is the designated acting host."""
        team = self.team_id or self._last_team_id
        return bool(team and self.successor_order
                    and self.successor_order[0] == team)

    def connect(self, host: str, port: int,
                timeout: float = CONNECT_TIMEOUT) -> Dict:
        """Connect + handshake. Returns the WELCOME payload.

        Raises ConnectionError on any failure (no pairing code,
        unreachable host, protocol mismatch, stale host epoch,
        timeout waiting for WELCOME)."""
        if self._running.is_set():
            raise ConnectionError("already connected")
        if not self._join_secret:
            raise ConnectionError(
                "pairing code required: enter the league pairing "
                "code / join secret shown in the host lobby (hosts "
                "generate one by default), then reconnect. A blank "
                "code can no longer join an unsigned league.")
        # Fresh connection state (reconnect after host death reuses
        # this object; lineage/epoch/team memory deliberately kept).
        self._reader = MessageReader()
        self._connect_spill = []
        # Drop stale events from a previous connection: a queued
        # ERROR (e.g. spectator ready refusal) must not be mistaken
        # for this handshake's refusal on reconnect.
        self._drain_nowait()
        self._pending_actions = {}
        self.session_id = None
        if self.team_id:
            self._last_team_id = self.team_id
        self.team_id = None
        self.async_supported = False
        self.spectator_supported = False
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            sock.connect((host, port))
        except OSError as exc:
            sock.close()
            raise ConnectionError(f"could not reach {host}:{port} ({exc})")
        sock.settimeout(SEND_TIMEOUT)
        self._sock = sock
        self.host_addr = str(host)
        try:
            self.port = int(port)
        except Exception:
            pass
        self._running.set()
        self._disconnect_reported = False
        self._start_decoder()
        self._recv_thread = threading.Thread(target=self._recv_loop,
                                             name="mp-client-recv",
                                             daemon=True)
        self._recv_thread.start()
        # Prove pairing-code knowledge, but withhold the rejoin
        # token until the host proves itself in WELCOME (a fake host
        # must not harvest the club-reclaim credential).
        import uuid as _uuid
        nonce = _uuid.uuid4().hex
        proof = P.client_proof(self._join_secret, nonce, self.name)
        self._send_raw(P.encode_message(
            P.HELLO, self._next_seq(),
            P.hello(self.name, PROTOCOL_VERSION, "",
                    auth_nonce=nonce, client_proof=proof,
                    known_lineage_id=self.lineage_id,
                    known_host_epoch=self.host_epoch,
                    build_identity=self.build_identity)))
        deadline = time.time() + WELCOME_TIMEOUT
        while time.time() < deadline:
            batch = self._drain_nowait()
            for index, (kind, payload) in enumerate(batch):
                if kind not in ("welcome", "error"):
                    self._connect_spill.append((kind, payload))
                    continue
                self._connect_spill.extend(batch[index + 1:])
                if kind == "welcome":
                    # Stale/split-brain guard before trusting it.
                    w_lineage = str(payload.get("lineage_id") or "")
                    try:
                        w_epoch = int(payload.get("host_epoch") or 0)
                    except (TypeError, ValueError):
                        w_epoch = 0
                    if w_lineage and w_lineage == self.lineage_id \
                            and w_epoch and w_epoch < self.host_epoch:
                        self.disconnect()
                        raise ConnectionError(
                            "stale host rejected: this host is an "
                            "older incarnation of your league than "
                            "the acting host you already saw. "
                            "Rediscover the acting host instead.")
                    expected = P.host_proof(
                        self._join_secret, nonce,
                        payload.get("session_id") or "")
                    if not P.proof_matches(
                            self._join_secret, expected,
                            payload.get("host_proof")):
                        self.disconnect()
                        raise ConnectionError(
                            "host authentication failed: the host "
                            "did not prove it knows the pairing "
                            "code. Check the code you entered "
                            "matches the host lobby exactly; if it "
                            "does, this may not be your league host "
                            "(or the host runs an old build).")
                    # PD-29 build pin (client side): refuse a host on
                    # any other version/commit BEFORE presenting the
                    # rejoin token or trusting its state.
                    mismatch = P.build_pin_mismatch(
                        self.build_identity,
                        {"app_version": payload.get("app_version"),
                         "build_commit": payload.get("build_commit")})
                    if mismatch:
                        self.disconnect()
                        raise ConnectionError(mismatch)
                    if w_lineage:
                        if w_lineage != self.lineage_id:
                            self.host_epoch = 0
                            self.handoff_bundle = None
                        self.lineage_id = w_lineage
                    if w_epoch:
                        self.host_epoch = max(self.host_epoch, w_epoch)
                    self.host_team_id = payload.get("host_team_id") or ""
                    if payload.get("successor_order") is not None:
                        self.successor_order = payload["successor_order"]
                    else:
                        payload["successor_order"] = list(
                            self.successor_order)
                    # Host authenticated: now present the token so a
                    # reserved club is restored (acting-host
                    # reconnect reclaims the same seat).
                    try:
                        self._send(P.REJOIN_TOKEN, {
                            "type": P.REJOIN_TOKEN,
                            "rejoin_token": self._rejoin_token()})
                    except ConnectionError:
                        pass
                    # Spectator reconnect: replay batches missed
                    # while disconnected (gap -> needs_resync).
                    if self._spectator_subscribed:
                        try:
                            self.subscribe_spectator()
                        except ConnectionError:
                            pass
                    return payload
                if kind == "error":
                    self.disconnect()
                    raise ConnectionError(payload.get("message",
                                                      "host refused connection"))
            time.sleep(0.05)
        self.disconnect()
        raise ConnectionError("host did not answer in time")

    def discover_and_reconnect(self, candidates=(),
                               timeout: float = 2.0,
                               min_epoch: Optional[int] = None
                               ) -> Optional[Dict]:
        """Rediscover the (acting) host and reconnect to it.

        Primary: authenticated TCP probes of known endpoints -- the
        successor's address from the handoff bundle and the last
        host address, across the rebind port range (preferred port
        .. +20). Fallback: UDP broadcast discovery. Only a reply
        proving the pairing code for THIS lineage at epoch >=
        ``min_epoch`` (default: current epoch) is followed, then
        the normal WELCOME proof + signed sync gate the connection.
        Returns the WELCOME payload, or None if no live host
        answered."""
        if not self._join_secret or not self.lineage_id:
            return None
        if min_epoch is None:
            min_epoch = self.host_epoch
        base_port = int(self.port or 27107)
        endpoints = []
        seen = set()

        def _add(host, port):
            key = (str(host), int(port))
            if host and key not in seen:
                seen.add(key)
                endpoints.append(key)

        succ = self.successor_endpoint or {}
        succ_port = int(succ.get("port") or base_port)
        for i in range(21):
            _add(succ.get("host"), succ_port + i)
        for cand in candidates or ():
            if isinstance(cand, (tuple, list)) and len(cand) == 2:
                _add(cand[0], cand[1])
            else:
                for i in range(21):
                    _add(cand, base_port + i)
        for i in range(21):
            _add(self.host_addr, base_port + i)
        found = AH.probe_endpoints(
            endpoints, lineage_id=self.lineage_id,
            secret=self._join_secret, min_epoch=min_epoch,
            timeout=min(1.0, max(0.1, timeout)))
        if not found:
            addrs = [self.host_addr] + [
                str(c) for c in candidates or ()
                if not isinstance(c, (tuple, list))]
            found = AH.discover_host(
                lineage_id=self.lineage_id, secret=self._join_secret,
                udp_port=base_port, candidates=addrs,
                min_epoch=min_epoch, timeout=timeout)
        if not found:
            return None
        welcome = self.connect(found["host"], found["tcp_port"])
        self.stats["reconnects"] += 1
        self.events.put(("reconnected", {
            "host": found["host"], "port": found["tcp_port"],
            "host_epoch": self.host_epoch,
            "lineage_id": self.lineage_id}))
        return welcome

    def watch_for_acting_host(self, candidates=(),
                              wait_seconds: float = 120.0,
                              probe_timeout: float = 2.0,
                              probe_interval: float = 1.0
                              ) -> Optional[Dict]:
        """Block (worker thread) until an acting host with a HIGHER
        epoch appears, then reconnect. None on timeout -- the game
        layer then offers manual promotion as the last resort."""
        deadline = time.time() + max(0.0, float(wait_seconds))
        while time.time() < deadline:
            try:
                welcome = self.discover_and_reconnect(
                    candidates=candidates, timeout=probe_timeout,
                    min_epoch=self.host_epoch + 1)
            except ConnectionError:
                welcome = None
            if welcome is not None:
                return welcome
            time.sleep(max(0.05, float(probe_interval)))
        return None

    def probe_original_host(self, timeout: float = 2.0
                            ) -> Optional[Dict]:
        """Authenticated discovery probe of the last endpoint only.
        A successor uses this before promoting: if the original
        host (same/higher epoch) answers, do NOT promote -- that
        would split the league; reconnect instead."""
        if not self._join_secret or not self.lineage_id \
                or not self.host_addr:
            return None
        base_port = int(self.port or 27107)
        return AH.probe_endpoints(
            [(self.host_addr, base_port + i) for i in range(21)],
            lineage_id=self.lineage_id, secret=self._join_secret,
            min_epoch=self.host_epoch,
            timeout=min(1.0, max(0.1, timeout)))

    def disconnect(self) -> None:
        # Idempotent, and still closes the socket when the recv loop
        # already cleared _running on a lost connection (previously
        # that path leaked the open socket).
        # Flush a pending snapshot decode first so the fallback file
        # and state_sync event reflect the last sync the host sent
        # (promote-to-host depends on it), bounded so teardown
        # cannot hang on a pathological decode.
        self._stop_decoder(join_timeout=5.0)
        self._running.clear()
        sock, self._sock = self._sock, None
        if sock is not None:
            # Best-effort GOODBYE under the send lock (an unlocked
            # sendall could interleave bytes with a concurrent send),
            # but never queue teardown behind a send blocked on a
            # dead host: short lock timeout, skip the farewell if
            # contended, and let shutdown() interrupt the stuck send.
            # The socket timeout bounds the GOODBYE sendall itself.
            if self._send_lock.acquire(timeout=2.0):
                try:
                    sock.sendall(P.encode_message(
                        P.GOODBYE, self._next_seq(),
                        {"type": P.GOODBYE, "reason": "leaving"}))
                except OSError:
                    pass
                finally:
                    self._send_lock.release()
            # shutdown() before close(): wakes the recv thread blocked
            # in recv immediately; close() alone does not reliably.
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        self._report_disconnected("left")

    @property
    def connected(self) -> bool:
        return self._running.is_set()

    def poll_events(self) -> List[Tuple[str, Dict]]:
        """Drain queued events. Call from the UI thread.

        Latest-only snapshot coalescing: if several state_sync
        events queued since the last poll (host broadcast faster
        than the game layer restores), all but the newest are
        dropped -- restoring a stale snapshot only to overwrite it
        is pure waste. Other event kinds keep their order; the
        surviving sync stays at its original position.
        """
        events = self._connect_spill + self._drain_nowait()
        self._connect_spill = []
        sync_indexes = [i for i, (kind, _p) in enumerate(events)
                        if kind == "state_sync"]
        if len(sync_indexes) > 1:
            dropped = len(sync_indexes) - 1
            self.stats["syncs_coalesced"] += dropped
            keep = sync_indexes[-1]
            events[keep][1]["coalesced_dropped"] = dropped
            events = [e for i, e in enumerate(events)
                      if e[0] != "state_sync" or i == keep]
        return events

    # ------------------------------------------------------------------
    # Outgoing
    # ------------------------------------------------------------------

    def claim_team(self, team_id: str) -> None:
        self._send(P.CLAIM_TEAM, P.claim_team(team_id))

    def send_action(self, action_name: str, params: Dict) -> int:
        """Send a management intent. Returns seq for ACK correlation."""
        if action_name not in P.SUPPORTED_ACTIONS:
            raise ValueError(f"unsupported action: {action_name!r}")
        seq = self._next_seq()
        self._pending_actions[seq] = action_name
        self._send(P.ACTION, dict(P.action(action_name, dict(params)),
                                 seq=seq))
        return seq

    def request_state(self) -> None:
        self._send(P.REQUEST_STATE, {"type": P.REQUEST_STATE})

    def subscribe_spectator(self, since_seq=None) -> None:
        """Subscribe to the host PBP/event feed. Default since_seq is
        the last batch applied (0 = live+latest on first join), so a
        reconnect replays exactly the missed batches. Raises
        ConnectionError on an old host without spectator support."""
        if not self.spectator_supported:
            raise ConnectionError(
                "this host runs an old build without the spectator "
                "event feed; ask the host to update, then reconnect.")
        since = self.spectator.last_seq if since_seq is None \
            else int(since_seq)
        self._spectator_subscribed = True
        self._send(P.SPECTATOR_SUBSCRIBE,
                   P.spectator_subscribe_msg(since))

    def send_ready(self) -> None:
        """Mark this manager ready for the day's advance (EHM-style)."""
        self._send(P.READY, {"type": P.READY})

    def send_unready(self) -> None:
        """Rescind readiness for the day's advance."""
        self._send(P.UNREADY, {"type": P.UNREADY})

    def send_trade_response(self, offer_id: str, decision: str) -> None:
        """Answer a human-to-human trade offer: accept | reject."""
        if decision not in ("accept", "reject"):
            raise ValueError(f"bad trade decision: {decision!r}")
        self._send(P.TRADE_RESPONSE,
                   {"type": P.TRADE_RESPONSE, "offer_id": offer_id,
                    "decision": decision})

    def send_ntc_waiver_answer(self, player_id: str,
                               choice: str = "ask",
                               waiver_id: str = "") -> None:
        """Answer a no-trade/no-movement waiver prompt.

        choice: "ask" (ask the player to waive), "remove" (pull him from
        the offer), or "cancel" (kill the deal). A bare bool is still
        accepted for back-compat (True -> "ask", False -> "cancel").
        """
        if isinstance(choice, bool):
            choice = "ask" if choice else "cancel"
        if choice not in ("ask", "remove", "cancel"):
            raise ValueError(f"bad waiver choice: {choice!r}")
        self._send(P.NTC_WAIVER_ANSWER,
                   {"type": P.NTC_WAIVER_ANSWER,
                    "waiver_id": str(waiver_id),
                    "player_id": str(player_id), "choice": choice,
                    "approved": choice == "ask"})

    def send_chat(self, text: str) -> None:
        self._send(P.CHAT, P.chat_msg(self.name, text[:500]))

    def send_async_submit(self, submission_kind: str, payload: Dict,
                          version: int = 1,
                          client_submission_id: str = "") -> str:
        """Send one async-league submission (lines/trade/waiver_claim/
        trade_accept/trade_reject/withdraw) in a signed envelope.
        Returns the client_submission_id (generated if not given) --
        resending with the same id after a reconnect is idempotent.
        Raises ConnectionError on an old host without async support."""
        if not self.async_supported:
            raise ConnectionError(
                "this host runs an old build without async-league "
                "submissions; ask the host to update, then reconnect. "
                "Nothing was submitted.")
        from . import async_bridge as AB
        if not client_submission_id:
            import uuid as _uuid
            client_submission_id = _uuid.uuid4().hex[:24]
        envelope = AB.wrap_envelope(AB.KIND_SUBMIT, {
            "submission_kind": str(submission_kind),
            "payload": dict(payload or {}),
            "version": int(version),
            "client_submission_id": client_submission_id,
        }, secret=self._join_secret)
        self._send(P.ASYNC_SUBMIT,
                   P.async_envelope_msg(P.ASYNC_SUBMIT, envelope))
        return client_submission_id

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _next_seq(self) -> int:
        with self._seq_lock:
            self._seq += 1
            return self._seq

    def _send(self, msg_type: str, body: Dict) -> None:
        # NOTE: send_action pre-assigns seq; every other call site lets
        # _send assign one. Keep both paths consistent.
        seq = body.pop("seq", None)
        if seq is None:
            seq = self._next_seq()
        self._send_raw(P.encode_message(msg_type, seq, body))

    def _send_raw(self, wire: bytes) -> None:
        sock = self._sock
        if sock is None or not self._running.is_set():
            raise ConnectionError("not connected")
        with self._send_lock:
            try:
                sock.sendall(wire)
            except OSError as exc:
                raise ConnectionError(f"send failed: {exc}") from exc

    def _drain_nowait(self) -> List[Tuple[str, Dict]]:
        out = []
        try:
            while True:
                out.append(self.events.get_nowait())
        except queue.Empty:
            pass
        return out

    def _report_disconnected(self, reason: str) -> None:
        if self._disconnect_reported:
            return
        self._disconnect_reported = True
        if self.team_id:
            self._last_team_id = self.team_id
        self.events.put(("disconnected", {
            "reason": reason,
            "lineage_id": self.lineage_id,
            "host_epoch": self.host_epoch,
            "successor_order": list(self.successor_order),
            "is_successor": self.is_successor,
            "team_id": self.team_id or self._last_team_id or "",
            "host_addr": self.host_addr, "port": self.port,
            "fallback_path": self._fallback_path,
            "handoff_path": self._handoff_path,
            "handoff_full": bool(self.handoff_bundle
                                 and self.handoff_bundle.get("full")),
        }))

    def _recv_loop(self) -> None:
        # Capture the socket locally: disconnect() swaps self._sock to
        # None, and re-reading the attribute could race that into an
        # AttributeError on None.
        sock = self._sock
        if sock is None:
            self._running.clear()
            self._report_disconnected("connection lost")
            return
        try:
            while self._running.is_set():
                try:
                    data = sock.recv(RECV_BYTES)
                except socket.timeout:
                    continue  # idle timeout; not a disconnect
                except OSError:
                    break
                if not data:
                    break
                try:
                    messages = list(self._reader.feed(data))
                except ProtocolError:
                    break
                for msg in messages:
                    self._dispatch(msg)
        finally:
            self._running.clear()
            self._report_disconnected("connection lost")

    def _dispatch(self, msg: Dict) -> None:
        mtype = msg.get("type")
        if mtype == P.PING:
            try:
                self._send_raw(P.encode_message(P.PONG, self._next_seq(),
                                                {"type": P.PONG}))
            except ConnectionError:
                pass
        elif mtype == P.WELCOME:
            # Who the host says it is (lineage, epoch, host club, successors)
            # is taken over in connect(), once it has proved the code.
            self.session_id = msg.get("session_id")
            self.assigned_name = str(msg.get("assigned_name") or "") or None
            self.game_date = msg.get("game_date", "unknown")
            self.teams = msg.get("teams", []) or []
            caps = msg.get("capabilities")
            caps = [str(c) for c in caps] if isinstance(caps, list) \
                else []
            self.async_supported = P.CAP_ASYNC in caps
            self.spectator_supported = P.CAP_SPECTATOR in caps
            #: PD-29 host build identity from WELCOME (pin-checked in
            #: connect() before the rejoin token is presented).
            self.host_build_identity = P.normalize_build_identity(
                {"app_version": msg.get("app_version"),
                 "build_commit": msg.get("build_commit")})
            order = msg.get("successor_order")
            self.events.put(("welcome", {
                "session_id": self.session_id,
                "game_date": self.game_date,
                "teams_taken": msg.get("teams_taken", {}),
                "teams": self.teams,
                "host_proof": msg.get("host_proof", ""),
                "capabilities": caps,
                "async_supported": self.async_supported,
                "lineage_id": str(msg.get("lineage_id") or ""),
                "host_epoch": msg.get("host_epoch") or 0,
                "host_team_id": str(msg.get("host_team_id") or ""),
                "game_started": bool(msg.get("game_started")),
                "endpoint_port": msg.get("endpoint_port", 0),
                "successor_order": [str(t) for t in order]
                if isinstance(order, list) else None,
                "app_version": self.host_build_identity["app_version"],
                "build_commit": self.host_build_identity["build_commit"],
            }))
            if not self.async_supported and not self._async_warned:
                self._async_warned = True
                self.events.put(("async_unsupported", {
                    "message": (
                        "This host runs an old build without "
                        "async-league submissions; live play works, "
                        "but lines/trade submissions and digests "
                        "need the host to update.")}))
        elif mtype == P.LOBBY_STATE:
            self.managers = msg.get("managers", [])
            if isinstance(msg.get("successor_order"), list):
                self.successor_order = [
                    str(t) for t in msg["successor_order"]]
            self.events.put(("lobby", {
                "managers": self.managers,
                "successor_order": list(self.successor_order),
                "is_successor": self.is_successor}))
        elif mtype == P.TEAM_CLAIMED:
            if msg.get("manager_name") == (self.assigned_name or self.name):
                self.team_id = msg.get("team_id")
                self._last_team_id = self.team_id
            self.events.put(("team_claimed", {
                "team_id": msg.get("team_id"),
                "manager_name": msg.get("manager_name"),
            }))
        elif mtype == P.START_GAME:
            self.events.put(("game_started", {}))
        elif mtype == P.STATE_SYNC:
            self.game_date = msg.get("game_date", self.game_date)
            self.stats["syncs_received"] += 1
            pending = (bytes(msg.get("save_bytes", b"") or b""),
                       self.game_date, msg.get("label", ""),
                       msg.get("snapshot_format", "") or "",
                       bytes(msg.get("private", b"") or b""))
            with self._sync_cond:
                if self._pending_sync is not None:
                    # Decoder hasn't taken the previous sync yet:
                    # it is already stale, skip its decode entirely.
                    self.stats["syncs_coalesced"] += 1
                self._pending_sync = pending
                self._sync_cond.notify()
            self._start_decoder()
        elif mtype == P.CONTINUE_DAY:
            self.game_date = msg.get("game_date", self.game_date)
            self.events.put(("day_advanced", {"game_date": self.game_date}))
        elif mtype == P.ADVANCE_STATUS:
            self.events.put(("advance_status", {
                "ready": msg.get("ready", []),
                "waiting": msg.get("waiting", []),
                "ready_count": msg.get("ready_count", 0),
                "needed_count": msg.get("needed_count", 0),
                "host_ready": msg.get("host_ready", False),
                "all_ready": msg.get("all_ready", False),
                "day_paused": bool(msg.get("day_paused", False)),
                "next_phase": msg.get("next_phase", ""),
            }))
        elif mtype == P.TRADE_OFFER:
            self.events.put(("trade_offer", {
                "offer_id": msg.get("offer_id", ""),
                "from_team": msg.get("from_team", ""),
                "from_manager": msg.get("from_manager", ""),
                "offer": msg.get("offer", {}),
            }))
        elif mtype == P.NTC_WAIVER_REQUEST:
            self.events.put(("ntc_waiver_request", {
                "waiver_id": msg.get("waiver_id", ""),
                "player_id": msg.get("player_id", ""),
                "player_name": msg.get("player_name", ""),
                "clause": msg.get("clause", ""),
                "dest_team": msg.get("dest_team", ""),
                "context": msg.get("context", ""),
            }))
        elif mtype == P.DRAFT_CLOCK:
            self.events.put(("draft_clock", {
                "board": msg.get("board", []) or [],
                "clock_id": msg.get("clock_id", ""),
                "team_id": msg.get("team_id", ""),
                "overall": msg.get("overall", 0),
                "round_num": msg.get("round_num", 0),
                "prospects": msg.get("prospects", []) or [],
            }))
        elif mtype == P.FANTASY_DRAFT_CLOCK:
            self.events.put(("fantasy_draft_clock", {
                "board": msg.get("board", []) or [],
                "clock_id": msg.get("clock_id", ""),
                "team_id": msg.get("team_id", ""),
                "overall": msg.get("overall", 0),
                "round_num": msg.get("round_num", 0),
                "available_ids": msg.get("available_ids", []) or [],
                "shortlist": msg.get("shortlist", []) or [],
                "seconds": msg.get("seconds", 60),
                "epoch": msg.get("epoch", 0),
            }))
        elif mtype == P.DRAFT_UPDATE:
            self.events.put(("draft_update", {
                "draft": msg.get("draft", ""),
                "overall": msg.get("overall", 0),
                "round_num": msg.get("round_num", 0),
                "team_id": msg.get("team_id", ""),
                "player_name": msg.get("player_name", ""),
                "player_id": msg.get("player_id", ""),
                "epoch": msg.get("epoch", 0),
            }))
        elif mtype == P.ACTION_ACK:
            seq = msg.get("action_seq")
            self.events.put(("action_ack", {
                "seq": seq,
                "action": self._pending_actions.pop(seq, "?"),
                "result": msg.get("result", ""),
            }))
        elif mtype == P.ACTION_REJECT:
            seq = msg.get("action_seq")
            self.events.put(("action_rejected", {
                "seq": seq,
                "action": self._pending_actions.pop(seq, "?"),
                "reason": msg.get("reason", ""),
            }))
        elif mtype == P.CHECKPOINT_NOTICE:
            self.events.put(("checkpoint", {
                "label": msg.get("label", ""),
                "game_date": msg.get("game_date", ""),
            }))
        elif mtype in (P.ASYNC_ACK, P.ASYNC_STATE, P.ASYNC_DIGEST):
            # Signed-envelope payloads: verify before surfacing. A
            # fake host cannot forge acks/digests when a join secret
            # is configured, and legacy pickle is never accepted.
            from . import async_bridge as AB
            kind = {P.ASYNC_ACK: AB.KIND_ACK,
                    P.ASYNC_STATE: AB.KIND_STATE,
                    P.ASYNC_DIGEST: AB.KIND_DIGEST}[mtype]
            event = {P.ASYNC_ACK: "async_ack",
                     P.ASYNC_STATE: "async_state",
                     P.ASYNC_DIGEST: "async_digest"}[mtype]
            try:
                body = AB.unwrap_envelope(
                    bytes(msg.get("envelope", b"") or b""), kind,
                    secret=self._join_secret)
            except SNAP.SnapshotError as exc:
                self.events.put(("security_warning",
                                 {"message": f"rejected async "
                                             f"message: {exc}"}))
                self.events.put(("error",
                                 {"message": f"rejected async "
                                             f"message: {exc}"}))
                return
            self.events.put((event, body))
        elif mtype == P.SPECTATOR_EVENT:
            # Signed envelope only: a fake host cannot forge PBP.
            try:
                body = SPEC.unwrap(
                    bytes(msg.get("envelope", b"") or b""),
                    secret=self._join_secret)
            except SNAP.SnapshotError as exc:
                self.stats["spectator_rejected"] += 1
                self.spectator.stats["rejected"] += 1
                self.events.put(("security_warning", {
                    "message": f"rejected spectator event: {exc}"}))
                return
            status = self.spectator.accept(body)
            if status == "duplicate":
                return
            self.stats["spectator_applied"] += 1
            body = dict(body)
            body["feed_status"] = status
            body["needs_resync"] = self.spectator.needs_resync
            self.events.put(("spectator_event", body))
        elif mtype == P.HOST_HANDOFF:
            self._on_host_handoff(msg)
        elif mtype == P.CHAT:
            self.events.put(("chat", {"from": msg.get("from", "?"),
                                      "text": msg.get("text", "")}))
        elif mtype == P.ERROR:
            self.events.put(("error", {"message": msg.get("message", "")}))
        elif mtype == P.GOODBYE:
            self._running.clear()
            self._report_disconnected(msg.get("reason", "host closed"))
        # PONG and unknown types are ignored.

    def _on_host_handoff(self, msg: Dict) -> None:
        """Verify + persist a signed acting-host bundle.

        Forged/unsigned bundles are rejected and never persisted.
        A metadata bundle never overwrites a full bundle at the same
        epoch (the successor's async/reservation state must not be
        downgraded by a later metadata refresh); a higher epoch
        always wins."""
        blob = bytes(msg.get("envelope", b"") or b"")
        try:
            bundle = AH.decode_handoff(blob, secret=self._join_secret)
        except SNAP.SnapshotError as exc:
            self.stats["handoffs_rejected"] += 1
            self.events.put(("security_warning", {
                "message": f"rejected host handoff bundle: {exc}"}))
            return
        if self.lineage_id and bundle.get("lineage_id") != self.lineage_id:
            self.stats["handoffs_rejected"] += 1
            self.events.put(("security_warning", {
                "message": "rejected host handoff bundle for a "
                           "different league lineage"}))
            return
        epoch = int(bundle.get("host_epoch") or 0)
        if epoch < self.host_epoch:
            self.stats["handoffs_rejected"] += 1
            return
        self.stats["handoffs_received"] += 1
        self.lineage_id = str(bundle.get("lineage_id") or self.lineage_id)
        self.host_epoch = max(self.host_epoch, epoch)
        if isinstance(bundle.get("successor_order"), list):
            self.successor_order = [
                str(t) for t in bundle["successor_order"]]
        if isinstance(bundle.get("successor_endpoint"), dict) \
                and bundle["successor_endpoint"].get("host"):
            self.successor_endpoint = dict(bundle["successor_endpoint"])
        prior = self.handoff_bundle
        keep_prior_full = bool(
            prior and prior.get("full") and not bundle.get("full")
            and int(prior.get("host_epoch") or 0) == epoch)
        if not keep_prior_full:
            self.handoff_bundle = bundle
            AH.persist_handoff(self._handoff_path, blob)
        self.events.put(("host_handoff", {
            "lineage_id": self.lineage_id, "host_epoch": epoch,
            "full": bool(bundle.get("full")),
            "successor_order": list(self.successor_order),
            "is_successor": self.is_successor,
            "game_started": bool(bundle.get("game_started")),
        }))

    # -- snapshot decoder thread (trust gate + coalescing) ----------

    def _start_decoder(self) -> None:
        with self._sync_cond:
            if self._decoder_thread is not None \
                    and self._decoder_thread.is_alive():
                return
            self._decoder_stop = False
            self._decoder_thread = threading.Thread(
                target=self._decoder_loop, name="mp-client-snapshot",
                daemon=True)
            self._decoder_thread.start()

    def _stop_decoder(self, join_timeout: float = 5.0) -> None:
        with self._sync_cond:
            self._decoder_stop = True
            self._sync_cond.notify_all()
            thread = self._decoder_thread
        if thread is not None and thread.is_alive() \
                and thread is not threading.current_thread():
            thread.join(join_timeout)

    def _decoder_loop(self) -> None:
        while True:
            with self._sync_cond:
                while self._pending_sync is None \
                        and not self._decoder_stop:
                    self._sync_cond.wait()
                pending, self._pending_sync = self._pending_sync, None
                stopping = self._decoder_stop
            if pending is None:
                return  # stopping with nothing pending
            self._decode_and_queue_sync(pending)
            if stopping:
                # disconnect() asked us to flush then exit; a sync
                # that arrived during the flush is handled by the
                # next connection's decoder only if still pending --
                # drain it here instead of dropping it.
                with self._sync_cond:
                    if self._pending_sync is None:
                        return

    def _decode_and_queue_sync(self, pending) -> None:
        save_bytes, game_date, label, fmt, private = pending
        try:
            # Signed envelopes only: unsigned/legacy always reject.
            data = SNAP.decode_snapshot(
                save_bytes, secret=self._join_secret)
            if private:
                clubs = SNAP.decode_signed_payload(
                    private, secret=self._join_secret).get("clubs") or {}
                for row in (data.get("league") or {}).get("teams") or []:
                    mine = clubs.get(row.get("team_name")) or {}
                    if "inbox" in mine:
                        row["inbox"] = mine["inbox"]
                data["club_scouting_reports"] = {
                    name: club["reports"] for name, club in clubs.items()
                    if club.get("reports")}
        except SNAP.SnapshotTrustError as exc:
            # Trust rejection (legacy pickle / bad signature): never
            # queue it, never write it to the fallback file, and
            # disconnect -- this is not a host we can safely play on.
            self.stats["syncs_rejected"] += 1
            self.events.put(("security_warning",
                             {"message": str(exc)}))
            self.events.put(("error", {"message": str(exc)}))
            self.disconnect()
            return
        except SNAP.SnapshotError as exc:
            self.stats["syncs_rejected"] += 1
            self.events.put(("error", {
                "message": f"could not decode host snapshot: {exc}. "
                           f"Make sure both sides run the same "
                           f"build."}))
            return
        self.stats["syncs_decoded"] += 1
        # Re-encode locally in the byte format the game layer and
        # fallback file already consume. These bytes are constructed
        # here from validated, signature-verified data.
        # Signed again with the pairing code, so taking over as host can
        # tell this file from one somebody else put there.
        legacy = SNAP.encode_snapshot(data, secret=self._join_secret)
        fmt = fmt or "pd-snapshot-1"
        self._write_fallback(legacy)
        payload = {
            "save_bytes": legacy,
            "game_date": game_date,
            "label": label,
            "snapshot_format": fmt,
        }
        if self._expose_save_data:
            payload["save_data"] = data
        self.events.put(("state_sync", payload))

    def _write_fallback(self, save_bytes: bytes) -> None:
        """Best-effort emergency copy of the latest snapshot.

        A single rotating file -- never grows the checkpoints folder.
        Failures are swallowed: this must never break the recv loop.
        """
        if not save_bytes:
            return
        try:
            directory = os.path.dirname(self._fallback_path)
            os.makedirs(directory, exist_ok=True)
            # Unique tmp + fsync (mirror acting_host.persist_handoff):
            # a fixed tmp name lets two clients sharing a saves dir
            # interleave writes, and no fsync can leave a torn
            # fallback after a crash -- the one file promotion needs.
            tmp = "%s.tmp.%d.%d" % (self._fallback_path, os.getpid(),
                                    time.time_ns())
            try:
                with open(tmp, "wb") as fh:
                    fh.write(save_bytes)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp, self._fallback_path)
            except OSError:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise
            self.stats["fallback_writes"] += 1
        except OSError:
            pass
