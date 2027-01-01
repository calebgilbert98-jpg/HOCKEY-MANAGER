# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Host-side multiplayer server for Puck Dynasty (Phase 1).

The host is authoritative: it owns the canonical game state, applies
management actions, advances days, and broadcasts full-state snapshots.
Designed for virtual-LAN play (Radmin VPN / ZeroTier / Hamachi) -- bind
to all interfaces and hand clients the host's VPN address.

Threading model
---------------
* One daemon accept thread, one daemon thread per peer, one daemon
  heartbeat monitor thread.
* ALL game-state mutation happens on the caller's (UI) thread:
  incoming ACTIONs are placed on ``events`` and only applied when the
  UI calls :meth:`resolve_action`. Network threads never touch game
  objects.
* ``state_provider`` is only ever called from the single snapshot
  worker thread (broadcasts, REQUEST_STATE and late-join syncs all
  route through it), never concurrently and never on a peer thread.
  While ``snapshot_busy`` is set the game layer holds client actions
  and day advances; a read torn by the host's own click is retried.
  Completion is signalled with the
  ``("snapshot_done", {})`` event once the worker is truly idle.

Typical wiring (done by the game, not here)::

    host = MultiplayerHost(state_provider=lambda: (
        gzip.compress(pickle.dumps(
            save_mgr.create_save_data(strip_mp_tokens=True),
            protocol=pickle.HIGHEST_PROTOCOL)),
        str(gui.current_date), "manual"))
    host.start()
    # in the UI event loop:
    root.after(250, poll_host_events)

Snapshot trust: whatever the provider returns, clients are sent a
SIGNED data-only snapshot envelope (multiplayer/snapshot.py) -- the
host decodes its own provider bytes under a restricted unpickler,
strips GM tokens, and re-encodes. A fake host therefore cannot
execute code on a joining client, unsigned/legacy snapshots are
never sent or accepted, and pre-envelope clients are refused at
HELLO with an update message. Preferred wiring (serialize-once) is
``save_data_provider`` returning the save-data dict directly plus a
``checkpoint_sink`` receiving legacy checkpoint bytes derived from
the same dict, so one ``create_save_data()`` serves checkpoint +
broadcast. The join secret / pairing code HMAC-signs snapshots,
gates HELLO, signs acting-host handoff bundles and discovery
replies; when none is configured the host GENERATES one by default
(``pairing_code_generated``) for the lobby to show -- there is no
unsigned mode. Do NOT expose the host port to the open internet
regardless; this is a trusted-LAN design.

Acting host: lineage/epoch + signed handoff bundles + authenticated
UDP discovery + endpoint rebinding (multiplayer/acting_host.py) let
the designated successor promote after this process dies and let
the other clients rediscover/reconnect to it. See that module.
"""

from __future__ import annotations

import collections
import logging
import os
import queue
import socket
import threading
import time
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import PROTOCOL_VERSION, generate_join_secret
from . import acting_host as AH
from . import protocol as P
from . import snapshot as SNAP
from . import spectator as SPEC
from .protocol import MessageReader, ProtocolError

_log = logging.getLogger(__name__)

DEFAULT_PORT = 27107
HEARTBEAT_INTERVAL = 15.0
HEARTBEAT_TIMEOUT = 45.0
LISTEN_BACKLOG = 8
RECV_BYTES = 65536
#: Per-syscall socket timeout on peer connections. Without it a sendall
#: to a dead-but-not-reset peer (full kernel buffer) blocks forever,
#: hanging broadcast and exit teardown. The timeout also applies to
#: recv; the peer loop treats recv timeouts as "still idle", and the
#: heartbeat monitor remains the authority on dead peers. 10s is per
#: send() wait, not per message, so a slow-but-progressing STATE_SYNC
#: transfer is unaffected.
SEND_TIMEOUT = 10.0
#: Minimum seconds between accepted REQUEST_STATE snapshots per peer.
#: Each one is a full save serialization; without a cooldown a client
#: can pin the host CPU by spamming it.
REQUEST_STATE_COOLDOWN = 3.0
#: Per-peer token buckets (burst, refill/sec) for client-driven
#: traffic. Without them a crafted client queues unbounded ACTIONs
#: for the main thread and floods chat broadcasts (lane C round 2:
#: 100 actions + 100 chats in 0.40s). Bursts are sized for legit
#: bulk UI flows (auto-answer presser, inbox decision sweeps);
#: sustained human click rates are far below the refill.
ACTION_RATE = (40.0, 20.0)
#: Connections that have not said who they are yet, held at one time.
MAX_UNGREETED = 32
#: Answers remembered per manager, for an action sent twice.
ACTIONS_REMEMBERED = 256
CHAT_RATE = (10.0, 2.0)
CLAIM_RATE = (6.0, 0.2)

#: () -> (save_bytes, game_date_display, label)
StateProvider = Callable[[], Tuple[bytes, str, str]]


class _Peer:
    __slots__ = ("sock", "addr", "reader", "session_id", "name",
                 "team_id", "seq", "last_seen", "send_lock",
                 "handshake_done", "alive", "rejoin_token",
                 "last_state_request", "snapshot_formats",
                 "legacy_warned", "capabilities", "async_warned", "app_version", "build_commit",
                 "rate_buckets")

    def __init__(self, sock: socket.socket, addr):
        self.sock = sock
        self.addr = addr
        self.reader = MessageReader()
        self.session_id = uuid.uuid4().hex[:12]
        self.name = "?"
        self.team_id: Optional[str] = None
        self.rejoin_token: str = ""
        self.seq = 0
        self.last_seen = time.time()
        self.send_lock = threading.Lock()
        self.handshake_done = False
        self.alive = True
        self.last_state_request = 0.0
        #: Snapshot formats advertised in HELLO; empty = old client
        #: that only understands legacy pickle snapshots.
        self.snapshot_formats: List[str] = []
        #: Old-build (legacy snapshot) warning already sent to this peer.
        self.legacy_warned = False
        #: Capability flags from HELLO; empty = old build.
        self.capabilities: List[str] = []
        #: Old-build (no async submissions) warning sent to this peer.
        self.async_warned = False
        #: PD-29 build pin identity from HELLO.
        self.app_version = ""
        self.build_commit = ""
        #: kind -> [tokens, last_refill_monotonic]
        self.rate_buckets: Dict[str, list] = {}


class MultiplayerHost:
    """Authoritative multiplayer host."""

    def __init__(self, state_provider: Optional[StateProvider] = None,
                 host_name: str = "Host",
                 port: int = DEFAULT_PORT,
                 get_teams: Optional[Callable[[], List[Dict[str, str]]]] = None,
                 save_data_provider: Optional[Callable[
                     [], Tuple[Dict[str, Any], str, str]]] = None,
                 checkpoint_sink: Optional[Callable[
                     [bytes, str, str], None]] = None,
                 join_secret=None,
                 snapshot_cache_ttl: float = 5.0,
                 lineage_id: Optional[str] = None,
                 host_epoch: int = 1,
                 handoff_provider: Optional[Callable[[], Dict]] = None,
                 discovery: bool = True,
                 bind_host: str = "0.0.0.0",
                 rebind_attempts: int = 20,
                 fog_redact: Optional[bool] = None,
                 build_identity: Optional[Dict[str, str]] = None):
        """``state_provider`` (legacy) returns snapshot bytes;
        ``save_data_provider`` (preferred) returns
        ``(save_data_dict, game_date, label)`` with tokens unstripped
        -- the host strips them for the wire and, when a broadcast
        requests ``checkpoint=True``, hands ``checkpoint_sink``
        legacy-format checkpoint bytes (tokens kept) derived from the
        same dict: one create_save_data() per day-advance instead of
        checkpoint + broadcast serializing separately.

        ``join_secret`` (or env PUCK_MP_JOIN_SECRET) HMAC-signs
        snapshots/handoffs and gates HELLO. There is no unsigned
        mode: with no secret configured (None or "") a secure
        pairing code is generated by default and exposed via
        ``join_secret_for_local_display()`` for the host lobby.
        ``snapshot_cache_ttl`` bounds serving a just-broadcast
        snapshot to REQUEST_STATE/late-join without re-serializing.
        ``lineage_id``/``host_epoch`` identify this incarnation for
        acting-host recovery (see from_handoff). ``handoff_provider``
        returns extra state (async-league session) for the full
        successor bundle; it must be cheap and thread-safe, or use
        set_handoff_extra() from the game layer instead.
        """
        if state_provider is None and save_data_provider is None:
            raise ValueError(
                "MultiplayerHost needs state_provider or "
                "save_data_provider")
        self._state_provider = state_provider
        self._save_data_provider = save_data_provider
        self._checkpoint_sink = checkpoint_sink
        self._join_secret = SNAP._secret_bytes(join_secret)
        #: True when the pairing code was generated by default (the
        #: lobby must show it; clients cannot join without it).
        self.pairing_code_generated = False
        if not self._join_secret:
            self._join_secret = generate_join_secret().encode("utf-8")
            self.pairing_code_generated = True
        self.lineage_id = str(lineage_id or AH.new_lineage_id())
        self.host_epoch = max(1, int(host_epoch or 1))
        self._handoff_provider = handoff_provider
        self._handoff_extra: Dict[str, Any] = {}
        # PD-25 prototype, DEFAULT OFF: per-viewer fog-redacted
        # snapshots (multiplayer/fog_redact.py). None = env flag
        # PUCK_MP_FOG_REDACT. Off = today's serialize-once broadcast
        # of the full-truth save, less the mail: each club's inbox goes
        # only to whoever runs it (see _take_private). Exact ratings and
        # potential do travel, so it is not proof against a client that
        # reads the save.
        if fog_redact is None:
            from . import fog_redact as _fr
            fog_redact = _fr.enabled_from_env()
        self.fog_redact = bool(fog_redact)
        self._discovery_enabled = bool(discovery)
        self._bind_host = bind_host
        self._rebind_attempts = max(0, int(rebind_attempts))
        self.preferred_port = port
        self._discovery_sock: Optional[socket.socket] = None
        self._snapshot_cache_ttl = max(0.0, float(snapshot_cache_ttl))
        self.host_name = host_name
        self.port = port
        #: PD-29: this host's pinned build; HELLOs from any other
        #: version/commit are refused (see protocol.build_pin_mismatch).
        self.build_identity = P.normalize_build_identity(
            build_identity if build_identity is not None
            else P.local_build_identity())
        self.build_rejections = 0
        # () -> [{"id":..., "name":...}] claimable teams, for the lobby.
        self._get_teams = get_teams
        self.events: "queue.Queue[Tuple[str, Dict]]" = queue.Queue()
        self._peers: Dict[str, _Peer] = {}
        self._peers_lock = threading.Lock()
        #: HELLO nonces already accepted. The client picks the nonce,
        #: so without this a captured HELLO frame could be replayed
        #: verbatim to join as that player. Bounded, oldest out first.
        self._used_hello_nonces = collections.OrderedDict()
        self._running = threading.Event()
        self._listener: Optional[socket.socket] = None
        self._threads: List[threading.Thread] = []
        #: Inboxes and scouting reports cut from the snapshot last made:
        #: {club: {"inbox": [...], "reports": {...}}}.
        self._private_rows: Dict[str, Dict[str, Any]] = {}
        #: (manager, action id) -> None while it waits, then the answer.
        self._actions_seen: collections.OrderedDict = \
            collections.OrderedDict()
        #: (session, frame number) -> that key, for resolve_action.
        self._action_keys: Dict[Tuple[str, int], Tuple[str, str]] = {}
        self._last_game_date = "unknown"
        # Once start_game() fires, the lobby is over: late joiners get the
        # live state immediately instead of waiting for another start.
        self._game_started = False
        # The host's own club (managed locally, not as a peer). Clients
        # may not claim it -- set by the game layer after host start.
        self.host_team_id: Optional[str] = None
        # EHM-style advance sync: session_ids of client managers who have
        # readied for the day's advance. Reset every day. Only peers with
        # a claimed team count as active (spectators never block).
        # The host's own readiness lives in the game layer and is passed
        # into the all_ready() / broadcast calls below.
        self._ready: Dict[str, str] = {}
        self._ready_lock = threading.Lock()
        # Responder auth for trade offers / NTC waiver prompts:
        # offer_id/waiver_id -> (session_id, team_id) of the ONLY
        # peer that may answer. Registered when the prompt is sent,
        # consumed by the first valid answer. Without this, any
        # connected peer who learned/guessed an id could accept a
        # trade for another club or waive another club's clause --
        # the game layer popped its pending table with no team check.
        self._trade_responders: Dict[str, Tuple[str, Optional[str]]] = {}
        self._ntc_responders: Dict[str, Tuple[str, Optional[str]]] = {}
        self._responder_lock = threading.Lock()
        # Rejoin: stable client token -> team_id. Survives disconnects;
        # a returning client with a known token gets its team back
        # without re-claiming (and without losing it to someone else).
        # Seeded from save data on host start so reservations survive
        # host restarts (see seed_reservations).
        self._rejoin: Dict[str, str] = {}
        self._rejoin_names: Dict[str, str] = {}
        # Hashed reservations restored from a handoff bundle:
        # sha256(token) -> team_id. Raw tokens never travel in the
        # bundle, so a promoted host can honour seats it never saw
        # claimed.
        self._rejoin_hashed: Dict[str, str] = {}
        self._rejoin_lock = threading.Lock()
        # Async snapshot state: only one serialization worker runs at a
        # time; extra requests coalesce into _snapshot_pending, a
        # (label, pre_broadcast, target_session_id) tuple where a None
        # target means broadcast-to-all. Coalescing rules are in
        # _queue_snapshot_locked: a broadcast covers a peer-targeted
        # request, two different peer targets upgrade to a broadcast,
        # and queued pre_broadcast callbacks are never dropped.
        self._snapshot_lock = threading.Lock()
        self._snapshot_busy = False
        self._snapshot_pending: Optional[Tuple[
            str, Optional[Callable[[], None]], Optional[str], bool]] = None
        # Last broadcast snapshot, servable to targeted requests
        # (REQUEST_STATE / late join) for snapshot_cache_ttl seconds
        # without re-serializing. Invalidated the moment a new
        # broadcast is requested (the caller's mutation signal) or a
        # day is announced, so it can never serve pre-mutation state
        # after the game layer has told us state changed.
        self._snapshot_cache: Optional[Tuple[bytes, str, str, str,
                                             float]] = None
        #: Counters for perf/trust observability (qa + diagnostics).
        self.snapshot_stats = {
            "serializations": 0, "cache_hits": 0,
            "legacy_fallbacks": 0, "broadcast_frames_encoded": 0,
            "checkpoints_from_snapshot": 0, "legacy_peers_served": 0,
        }
        self._legacy_peer_warned = False
        #: Pre-envelope / unsigned peers refused at HELLO (counted).
        self.legacy_peers_rejected = 0
        #: Handshake rejections (protocol / join secret): counted, and
        #: surfaced to the host UI once so a probing peer cannot spam
        #: toasts. Never carries the secret or any presented proof.
        self.auth_rejections = 0
        self._auth_reject_warned = False
        #: Async league enabled by the game layer: old-build peers
        #: (no "async-1" capability) get an explicit warning at join
        #: instead of silently missing submissions/digests.
        self.async_enabled = False
        #: Spectator PBP/event feed (signed batches, bounded ring).
        self.spectator_feed = SPEC.SpectatorFeed(self._join_secret)
        #: Extra state restored from a handoff bundle (promotion).
        self.handoff_extra: Dict[str, Any] = {}
        self.promotion_warning = ""
        self.promotion_fog_guard = {}
        self.promotion_full_bundle = False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    @property
    def join_secret_configured(self) -> bool:
        """True when HELLO is gated by a join secret (UI label only)."""
        return bool(self._join_secret)

    def join_secret_for_local_display(self) -> str:
        """The configured secret, for the HOST's own show/copy UI only.

        Never log, persist, or broadcast the return value; peers only
        ever see HMAC proofs of it.
        """
        value = self._join_secret or ""
        return value.decode("utf-8", "replace") \
            if isinstance(value, bytes) else str(value)

    def _warn_handshake_rejected(self, name: str, reason: str) -> None:
        """Count a HELLO rejection; warn the host UI once (no secret,
        no presented proof, peer name only)."""
        self.auth_rejections += 1
        if not self._auth_reject_warned:
            self._auth_reject_warned = True
            self.events.put(("security_warning", {
                "message": (
                    f"rejected a join from {name!r}: {reason}. "
                    f"Further rejections are counted silently "
                    f"(auth_rejections).")}))

    @property
    def endpoint_port(self) -> int:
        """Actual bound TCP port (after rebinding), 0 before start."""
        listener = self._listener
        if listener is not None:
            try:
                return int(listener.getsockname()[1])
            except (OSError, AttributeError, TypeError, IndexError):
                pass
        return int(self.port or 0)

    def start(self) -> None:
        """Bind and begin accepting clients.

        Endpoint rebinding: if the preferred port is taken (the old
        host's socket lingering, another process, a promoted host on
        a machine where the port is busy), bind the next free port
        instead of failing; discovery + WELCOME advertise the actual
        bound port, and ``self.port`` is updated to it. Port 0 asks
        the OS for an ephemeral port (tests). Raises OSError only
        when every candidate port is busy.
        """
        if self._running.is_set():
            return
        preferred = int(self.port or 0)
        candidates = [preferred] if preferred == 0 else [
            preferred + i for i in range(self._rebind_attempts + 1)
            if preferred + i <= 65535]
        last_exc: Optional[OSError] = None
        listener = None
        for candidate in candidates:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((self._bind_host, candidate))
                sock.listen(LISTEN_BACKLOG)
                sock.settimeout(1.0)
                listener = sock
                break
            except OSError as exc:
                last_exc = exc
                try:
                    sock.close()
                except OSError:
                    pass
        if listener is None:
            raise last_exc or OSError("could not bind host port")
        self._listener = listener
        self.port = self.endpoint_port
        if self.port != preferred and preferred != 0:
            self.events.put(("security_warning", {
                "message": (
                    f"preferred host port {preferred} was busy; "
                    f"rebound to {self.port}. Clients rediscover "
                    f"this endpoint automatically (acting-host "
                    f"discovery); manual joiners should use port "
                    f"{self.port}.")}))
        self._running.set()
        self._spawn(self._accept_loop, "mp-accept")
        self._spawn(self._heartbeat_loop, "mp-heartbeat")
        if self._discovery_enabled:
            self._start_discovery()

    def _start_discovery(self) -> None:
        """UDP discovery responder on the bound TCP port number.

        Replies are HMAC proofs (acting_host.discovery_reply); a
        failure to bind UDP (busy) degrades to manual-IP reconnect,
        never a failed host start."""
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((self._bind_host, self.port))
            sock.settimeout(1.0)
        except OSError as exc:
            self.events.put(("security_warning", {
                "message": (
                    f"acting-host discovery unavailable on UDP "
                    f"{self.port} ({exc}); clients that lose this "
                    f"host will need the acting host's IP/port "
                    f"entered manually.")}))
            return
        self._discovery_sock = sock
        self._spawn(self._discovery_loop, "mp-discovery")

    def _discovery_loop(self) -> None:
        sock = self._discovery_sock
        if sock is None:
            return
        while self._running.is_set():
            try:
                raw, addr = sock.recvfrom(65536)
            except socket.timeout:
                continue
            except OSError:
                return
            try:
                import json as _json
                query = _json.loads(raw.decode("utf-8"))
            except Exception:
                continue
            reply = AH.discovery_reply(
                query, lineage_id=self.lineage_id,
                host_epoch=self.host_epoch, tcp_port=self.port,
                host_name=self.host_name,
                host_team_id=self.host_team_id,
                game_started=self._game_started,
                secret=self._join_secret)
            if reply is not None:
                try:
                    sock.sendto(reply, addr)
                except OSError:
                    pass

    def stop(self) -> None:
        # Clear _running first: _drop_peer suppresses its lobby
        # broadcast while stopping (pointless sends to peers that are
        # all being dropped anyway, each a potential teardown stall),
        # and the snapshot worker will not re-arm a pending snapshot.
        self._running.clear()
        # Detach the listener before closing it so the accept loop can
        # never observe a half-closed socket through self._listener.
        listener, self._listener = self._listener, None
        discovery, self._discovery_sock = self._discovery_sock, None
        if discovery is not None:
            try:
                discovery.close()
            except OSError:
                pass
        with self._peers_lock:
            peers = list(self._peers.values())
        for peer in peers:
            self._drop_peer(peer, "host shutting down", notify=False)
        if listener is not None:
            try:
                # shutdown() first: it wakes the accept thread blocked in
                # accept() immediately. close() alone does NOT interrupt a
                # thread stuck in accept(), so the bind would linger ~1s
                # (the socket timeout) and a prompt restart on the same
                # port would fail with EADDRINUSE.
                listener.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                listener.close()
            except OSError:
                pass

    @property
    def running(self) -> bool:
        return self._running.is_set()

    def peer_count(self) -> int:
        with self._peers_lock:
            return len(self._peers)

    def claimed_teams(self) -> List[str]:
        """Team ids currently managed by a connected client.

        Lets game logic (e.g. headline delivery) reach every human
        manager, not just the host's local team.
        """
        with self._peers_lock:
            return [p.team_id for p in self._peers.values()
                    if p.handshake_done and p.team_id]

    def seed_reservations(self, reservations: Dict[str, str],
                          names: Optional[Dict[str, str]] = None) -> None:
        """Seed token -> team_id reservations from save data.

        Call right after host start: teams whose saves carry an mp_gm_token
        are reserved for that GM. A returning GM auto-reclaims on HELLO;
        someone else who claims the club gets it with a notice to the
        table (the friends agree who runs what; _on_claim_team).
        """
        try:
            with self._rejoin_lock:
                for _tok, _team in (reservations or {}).items():
                    if _tok and _team:
                        self._rejoin[_tok] = _team
                for _tok, _name in (names or {}).items():
                    if _tok and _name:
                        self._rejoin_names[_tok] = _name
        except Exception:
            pass

    def seed_reservations_hashed(self, hashed: Dict[str, str],
                                 names: Optional[Dict[str, str]] = None
                                 ) -> None:
        """Seed sha256(token) -> team_id reservations (handoff)."""
        try:
            with self._rejoin_lock:
                for _hash, _team in (hashed or {}).items():
                    if _hash and _team:
                        self._rejoin_hashed[str(_hash)] = str(_team)
                for _hash, _name in (names or {}).items():
                    if _hash and _name:
                        self._rejoin_names[str(_hash)] = str(_name)
        except Exception:
            pass

    def successor_order(self) -> List[str]:
        """Designated acting-host succession (claimed client clubs,
        deterministic sorted order; see acting_host)."""
        return AH.successor_order(self.claimed_teams(),
                                  self.host_team_id)

    def set_handoff_extra(self, extra: Dict[str, Any]) -> None:
        """Cache game-layer state for the full successor bundle
        (async-league session). Call whenever that state changes,
        then broadcast_handoff(). Stored by reference-copy: the
        caller must hand over a snapshot dict it will not mutate."""
        self._handoff_extra = dict(extra or {})

    def _handoff_extra_now(self) -> Dict[str, Any]:
        if self._handoff_provider is not None:
            try:
                extra = self._handoff_provider() or {}
                if isinstance(extra, dict):
                    self._handoff_extra = dict(extra)
            except Exception as exc:
                self.events.put(("error", {
                    "message": f"handoff state provider failed: {exc}"}))
        return dict(self._handoff_extra)

    def broadcast_handoff(self, reason: str = "") -> int:
        """Send the signed acting-host bundle to every peer.

        The designated successor gets the FULL bundle (hashed
        reservations + game-layer extra state); everyone else gets
        metadata only (lineage/epoch/successor order/endpoint), so
        private async submissions are not broadcast to the league.
        Returns peers reached. Safe to call often: claim/leave,
        game start, async-state change, snapshot broadcast."""
        with self._peers_lock:
            peers = [p for p in self._peers.values()
                     if p.handshake_done]
        if not peers:
            return 0
        successors = self.successor_order()
        successor_team = successors[0] if successors else None
        with self._rejoin_lock:
            hashed = {AH.token_hash(tok): team
                      for tok, team in self._rejoin.items() if tok}
            hashed.update(self._rejoin_hashed)
            names = {}
            for tok, team in self._rejoin.items():
                if tok and self._rejoin_names.get(tok):
                    names[AH.token_hash(tok)] = self._rejoin_names[tok]
            for h in self._rejoin_hashed:
                if self._rejoin_names.get(h):
                    names[h] = self._rejoin_names[h]
        with self._ready_lock:
            ready_ids = set(self._ready)
        ready_teams = [p.team_id for p in peers
                       if p.session_id in ready_ids and p.team_id]
        extra = self._handoff_extra_now()
        successor_endpoint = {}
        if successor_team:
            succ_peer = self.find_peer_by_team(successor_team)
            if succ_peer is not None:
                try:
                    successor_endpoint = {
                        "team_id": successor_team,
                        "host": str(succ_peer.addr[0]),
                        "port": int(self.preferred_port or self.port),
                    }
                except Exception:
                    successor_endpoint = {}
        reached = 0
        for peer in peers:
            full = bool(successor_team
                        and peer.team_id == successor_team)
            envelope = AH.make_handoff(
                lineage_id=self.lineage_id,
                host_epoch=self.host_epoch,
                host_name=self.host_name,
                host_team_id=self.host_team_id,
                game_started=self._game_started,
                game_date=self._last_game_date,
                endpoint_port=self.endpoint_port,
                successors=successors, full=full,
                successor_endpoint=successor_endpoint,
                reservations_hashed=hashed if full else None,
                reservation_names=names if full else None,
                ready_teams=ready_teams if full else None,
                extra=extra if full else None,
                secret=self._join_secret)
            if self._send(peer, P.HOST_HANDOFF,
                          P.host_handoff_msg(envelope)):
                reached += 1
        return reached

    @classmethod
    def from_handoff(cls, bundle: Optional[Dict[str, Any]],
                     promoted_team_id: str,
                     save_data: Optional[Dict[str, Any]] = None,
                     allow_belief_sim: bool = False,
                     known_lineage: str = "", **kwargs):
        """Construct the acting host from a verified handoff bundle.

        Epoch advances by one, lineage/game-started/reservations
        carry over, and the bundle's extra state is available as
        ``host.handoff_extra`` for the game layer to restore (async
        session) before serving. ``join_secret`` must be the same
        pairing code (kwargs); without it a new code is generated
        and reconnecting clients would be refused -- callers pass
        the code they joined with."""
        plan = AH.promotion_plan(
            bundle, promoted_team_id, save_data=save_data,
            allow_belief_sim=allow_belief_sim,
            known_lineage=known_lineage)
        fog = plan.get("fog_guard") or {}
        if save_data is not None and not fog.get("ok", True):
            # PD-25: never silently promote belief to canonical
            # truth. Caller must pass allow_belief_sim=True (the
            # league's explicit acceptance) or supply truth state.
            raise ValueError(fog.get("warning")
                             or "promotion from fog-redacted view "
                                "refused")
        if fog.get("belief_sim"):
            # Belief state cannot serve other clubs' fog views
            # (fog_redact refuses re-derivation); serve it as the
            # league's accepted truth with fog redaction off.
            kwargs["fog_redact"] = False
        kwargs.setdefault("lineage_id", plan["lineage_id"])
        kwargs.setdefault("host_epoch", plan["host_epoch"])
        host = cls(**kwargs)
        host.host_team_id = promoted_team_id or host.host_team_id
        host._game_started = bool(plan["game_started"])
        host.seed_reservations_hashed(plan["reservations_hashed"],
                                      plan["reservation_names"])
        host.handoff_extra = dict(plan["extra"])
        host._handoff_extra = dict(plan["extra"])
        host.promotion_warning = plan["warning"]
        host.promotion_full_bundle = plan["full"]
        host.promotion_fog_guard = fog
        return host

    def drop_reservation(self, team_id: str) -> bool:
        """Release a team's GM reservation (host-side). Returns True when
        one was held. The team becomes claimable by anyone."""
        try:
            with self._rejoin_lock:
                for _tok, _team in list(self._rejoin.items()):
                    if _team == team_id:
                        del self._rejoin[_tok]
                        self._rejoin_names.pop(_tok, None)
                        return True
                for _hash, _team in list(self._rejoin_hashed.items()):
                    if _team == team_id:
                        del self._rejoin_hashed[_hash]
                        self._rejoin_names.pop(_hash, None)
                        return True
        except Exception:
            pass
        return False

    def reservation_holder(self, team_id: str) -> Optional[str]:
        """Display name holding the reservation on team_id, if any."""
        try:
            with self._rejoin_lock:
                for _tok, _team in self._rejoin.items():
                    if _team == team_id:
                        return self._rejoin_names.get(_tok)
                for _hash, _team in self._rejoin_hashed.items():
                    if _team == team_id:
                        return self._rejoin_names.get(_hash)
        except Exception:
            pass
        return None

    def get_lobby(self) -> List[Dict[str, str]]:
        # ready is additive (#39 lobby life): the lobby screen shows
        # claim + ready state per GM instead of name--team only.
        # Older clients ignore unknown keys.
        with self._ready_lock:
            ready_ids = set(self._ready)
        with self._peers_lock:
            return [{"session_id": p.session_id, "name": p.name,
                     "team_id": p.team_id or "",
                     "ready": bool(p.session_id in ready_ids
                                   and p.team_id)}
                    for p in self._peers.values() if p.handshake_done]

    def poll_events(self) -> List[Tuple[str, Dict]]:
        """Drain queued events. Call from the UI thread (a Qt timer does)."""
        out = []
        try:
            while True:
                out.append(self.events.get_nowait())
        except queue.Empty:
            pass
        return out

    # ------------------------------------------------------------------
    # Outgoing (call from the main thread)
    # ------------------------------------------------------------------

    def broadcast_state(self, label: str = "") -> None:
        """Snapshot and push STATE_SYNC to every client.

        Synchronous: runs the provider + snapshot encode on the
        calling thread. Prefer broadcast_state_async() from UI code
        so the main thread never freezes; this variant stays for
        tests and one-shot callers that already own their thread.
        """
        if self.fog_redact:
            data, game_date, auto_label = \
                self._produce_snapshot_data(label, checkpoint=False)
            self._last_game_date = game_date
            self._broadcast_state_views(data, game_date,
                                        label or auto_label)
            return
        save_bytes, game_date, auto_label, fmt = \
            self._produce_snapshot(label, checkpoint=False)
        self._last_game_date = game_date
        used_label = label or auto_label
        self._store_snapshot_cache(save_bytes, game_date, used_label,
                                   fmt)
        self._broadcast_state_sync(save_bytes, game_date, used_label,
                                   fmt)

    @property
    def snapshot_busy(self) -> bool:
        """True while a snapshot worker is serializing game state.

        The GUI must not mutate game objects while this is set (no day
        advance, no action application); see broadcast_state_async.
        """
        with self._snapshot_lock:
            return self._snapshot_busy

    def broadcast_state_async(self, label: str = "",
                              pre_broadcast: Optional[Callable[[], None]] = None,
                              checkpoint: bool = False) -> bool:
        """Serialize + broadcast STATE_SYNC on a worker thread.

        ``pre_broadcast`` (e.g. the host's checkpoint-to-disk) runs first
        on the same worker, so one serialization window covers both.
        With ``checkpoint=True`` and a checkpoint_sink +
        save_data_provider configured, the checkpoint bytes are
        derived from the same save-data dict as the broadcast
        (serialize-once) and ``pre_broadcast`` is not needed.

        Returns True if a worker was started. If one is already running,
        the request is coalesced into a single pending snapshot and
        False is returned; a queued ``pre_broadcast`` is preserved
        (composed, never dropped) even if a later request has none.

        Completion is reported as a ("snapshot_done", {}) event ONLY
        once the worker is truly idle -- if a pending snapshot follows
        immediately, ``snapshot_busy`` stays set across the hand-off
        and no done event fires in between, so the main thread can
        never resume mutating game objects while the follow-up
        serialization is reading them. Failures also queue an
        ("error", ...) event.

        Threading contract: while snapshot_busy is True the game layer
        defers client actions and refuses day advances. The host's own
        clicks are not blocked: a read torn by one is taken again
        (_steady), and the click's own broadcast follows.
        """
        return self._request_snapshot(label, pre_broadcast, None,
                                      checkpoint=checkpoint)

    def _request_snapshot(self, label: str,
                          pre_broadcast: Optional[Callable[[], None]],
                          target_session_id: Optional[str],
                          checkpoint: bool = False) -> bool:
        """Start a snapshot worker, or coalesce into the pending slot.

        ``target_session_id`` None = broadcast to all; otherwise the
        STATE_SYNC goes only to that peer (REQUEST_STATE / late join).
        Returns True if a worker was started now (or a cached
        just-broadcast snapshot was served to a targeted request).
        """
        cached = None
        with self._snapshot_lock:
            if target_session_id is None:
                # Broadcast = caller's mutation signal: any cached
                # snapshot is now potentially stale.
                self._snapshot_cache = None
            elif not self.fog_redact and not self._snapshot_busy \
                    and self._snapshot_cache is not None:
                # Fog-redacted views are per-viewer: a cached view
                # must never serve a different club (or a spectator).
                save_bytes, game_date, cached_label, fmt, stored_at = \
                    self._snapshot_cache
                if time.monotonic() - stored_at \
                        <= self._snapshot_cache_ttl:
                    peer = self._find_peer(target_session_id)
                    if peer is not None:
                        self.snapshot_stats["cache_hits"] += 1
                        # Send outside the snapshot lock below.
                        cached = (peer, save_bytes, game_date,
                                  label or cached_label, fmt)
                    else:
                        cached = None
                else:
                    cached = None
            else:
                cached = None
            if cached is None:
                if self._snapshot_busy:
                    self._queue_snapshot_locked(
                        label, pre_broadcast, target_session_id,
                        checkpoint)
                    return False
                self._snapshot_busy = True
        if cached is not None:
            peer, save_bytes, game_date, used_label, fmt = cached
            self._send_state_sync(peer, save_bytes, game_date,
                                  used_label, fmt)
            return True
        self._spawn(
            lambda: self._snapshot_worker(label, pre_broadcast,
                                          target_session_id,
                                          checkpoint),
            "mp-snapshot")
        return True

    def _queue_snapshot_locked(self, label, pre_broadcast,
                               target_session_id,
                               checkpoint: bool = False) -> None:
        """Merge a request into _snapshot_pending. Caller holds the lock."""
        pending = self._snapshot_pending
        if pending is None:
            self._snapshot_pending = (label, pre_broadcast,
                                      target_session_id, checkpoint)
            return
        p_label, p_pre, p_target, p_checkpoint = pending
        # Latest label wins (an empty label keeps the queued one).
        label = label or p_label
        # Never drop a pre_broadcast: compose queued-then-new so both
        # run, in order, before the pending snapshot serializes.
        if p_pre is not None and pre_broadcast is not None \
                and p_pre is not pre_broadcast:
            def _both(_first=p_pre, _second=pre_broadcast):
                _first()
                _second()
            pre_broadcast = _both
        elif pre_broadcast is None:
            pre_broadcast = p_pre
        # Target merge: a broadcast covers a peer-targeted request;
        # two different peer targets upgrade to a broadcast.
        if p_target is None or target_session_id is None:
            target = None
        elif p_target == target_session_id:
            target = p_target
        else:
            target = None
        # A queued checkpoint request is never dropped either.
        self._snapshot_pending = (label, pre_broadcast, target,
                                  bool(p_checkpoint or checkpoint))

    def _store_snapshot_cache(self, save_bytes, game_date, label,
                              fmt) -> None:
        with self._snapshot_lock:
            self._snapshot_cache = (save_bytes, game_date, label, fmt,
                                    time.monotonic())

    def _encode_view(self, stripped, viewer_team_id) -> bytes:
        """Signed envelope for one viewer. Flag off: the shared
        full-truth view every client receives today. Flag on
        (PD-25 prototype): that club's belief-materialized view;
        viewer None = spectator (no own organization)."""
        data = stripped
        if self.fog_redact:
            from . import fog_redact as _fr
            data = _fr.redact_save_data(stripped, viewer_team_id)
            self.snapshot_stats["fog_redacted_views"] = \
                self.snapshot_stats.get("fog_redacted_views", 0) + 1
        return SNAP.encode_snapshot(data, secret=vars(self).get('_join_secret'))

    def _broadcast_state_views(self, stripped, game_date,
                               used_label) -> None:
        """Fog-redacted broadcast: one serialization, one encode per
        distinct viewer club (spectators share the teamless view).
        Loses serialize-once/frame-once; that cost is the PD-25
        measurement, not an accident."""
        with self._peers_lock:
            peers = [p for p in self._peers.values()
                     if p.handshake_done]
        views: Dict[Optional[str], bytes] = {}
        for peer in peers:
            if peer.team_id not in views:
                try:
                    views[peer.team_id] = self._encode_view(
                        stripped, peer.team_id)
                except Exception as exc:
                    # One club's view must not cost the others theirs.
                    _log.exception("view for %s failed", peer.team_id)
                    views[peer.team_id] = b""
                    self.events.put(("error", {"message": (
                        f"{peer.name} could not be sent the league: "
                        f"{exc}")}))
            if not views[peer.team_id]:
                continue
            self._send_state_sync(peer, views[peer.team_id],
                                  game_date, used_label,
                                  "pd-snapshot-1")
        try:
            self.broadcast_handoff("state_sync")
        except Exception:
            pass

    def _produce_snapshot(self, label: str, checkpoint: bool,
                          viewer_team_id=None):
        stripped, game_date, auto_label = \
            self._produce_snapshot_data(label, checkpoint)
        self._private_rows = self._take_private(stripped)
        return (self._encode_view(stripped, viewer_team_id),
                game_date, auto_label, "pd-snapshot-1")

    @staticmethod
    def _take_private(
            stripped: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        """Cut every club's mail and scouting reports, and the async
        league's waiting submissions, out of a snapshot meant for
        everyone. Returns what was cut, by club. ``stripped`` is the copy strip_mp_tokens made."""
        league = stripped.get("league")
        if not isinstance(league, dict):
            return {}
        rows: Dict[str, Dict[str, Any]] = {}
        for row in league.get("teams") or []:
            if isinstance(row, dict) and row.get("inbox"):
                rows[row.get("team_name")] = {"inbox": row["inbox"]}
                row["inbox"] = []
        for name, reports in (stripped.pop("club_scouting_reports", None)
                              or {}).items():
            rows.setdefault(name, {})["reports"] = reports
        session = ((league.get("revolutionary_state") or {})
                   .get("async_mp") or {})
        if stripped.get("scouting_reports"):
            # The host's own; nobody else has a use for them.
            stripped["scouting_reports"] = {}
        if (session.get("league") or {}).get("inbox"):
            # The successor has them in its handoff bundle.
            session["league"]["inbox"] = []
        return rows

    def _private_for(self, peer: "_Peer") -> bytes:
        """What only this peer may read, signed like the snapshot. The
        designated successor gets every club's: it may have to host."""
        rows = self._private_rows
        if not peer.team_id or not rows:
            return b""
        if peer.team_id not in self.successor_order()[:1]:
            rows = {name: row for name, row in rows.items()
                    if name == peer.team_id}
        if not rows:
            return b""
        return SNAP.encode_signed_payload({"clubs": rows},
                                          secret=self._join_secret)

    def _produce_snapshot_data(self, label: str, checkpoint: bool):
        """Serialize once -> (stripped_dict, game_date, auto_label).

        Wire bytes are ALWAYS a signed data-only envelope with GM
        tokens stripped. There is no legacy-pickle fallback on the
        wire: if data-only encoding fails, this raises SnapshotError
        and the snapshot worker surfaces it as an error event --
        visible failure, never unsigned/legacy bytes to a client.
        (PUCK_MP_LEGACY_SNAPSHOT is ignored for the same reason.)
        With checkpoint=True + checkpoint_sink + save_data_provider,
        the sink receives legacy checkpoint bytes (tokens kept, a
        local file format) from the same dict: one
        create_save_data() for both.
        """
        self.snapshot_stats["serializations"] += 1
        if os.environ.get("PUCK_MP_LEGACY_SNAPSHOT") == "1" \
                and not self._legacy_peer_warned:
            self._legacy_peer_warned = True
            self.events.put(("security_warning", {
                "message": (
                    "PUCK_MP_LEGACY_SNAPSHOT=1 is ignored: legacy "
                    "pickle snapshots are no longer sent or "
                    "accepted. Signed envelopes only.")}))
        if self._save_data_provider is not None:
            data, game_date, auto_label = self._save_data_provider()
            if checkpoint and self._checkpoint_sink is not None:
                self._checkpoint_sink(
                    SNAP.legacy_bytes(data), label or auto_label,
                    game_date)
                self.snapshot_stats["checkpoints_from_snapshot"] += 1
            stripped = SNAP.strip_mp_tokens(data)
            return stripped, game_date, auto_label
        raw, game_date, auto_label = self._state_provider()
        raw = bytes(raw)
        # Host's own provider bytes: decode under the restricted
        # unpickler (legacy local format) or unverified-local
        # envelope decode, strip tokens, re-encode signed data-only.
        # An unsigned provider envelope is re-signed here, never
        # passed through unsigned.
        if SNAP.is_envelope(raw):
            data = SNAP.decode_snapshot_local(raw)
        else:
            data = SNAP.decode_legacy_restricted(raw)
        stripped = SNAP.strip_mp_tokens(data)
        return stripped, game_date, auto_label

    @staticmethod
    def _steady(read, tries: int = 3):
        """Read the league, again if the host's own screen changed it
        meanwhile (a torn read fails the save's count check or trips over
        a list that changed size)."""
        for left in range(tries - 1, -1, -1):
            try:
                return read()
            except Exception:
                if not left:
                    raise
                time.sleep(0.25)

    def _snapshot_worker(self, label: str,
                         pre_broadcast: Optional[Callable[[], None]],
                         target_session_id: Optional[str] = None,
                         checkpoint: bool = False) -> None:
        while True:
            try:
                if pre_broadcast is not None:
                    self._steady(pre_broadcast)
                if self.fog_redact:
                    data, game_date, auto_label = \
                        self._steady(lambda: self._produce_snapshot_data(
                            label, checkpoint))
                    self._last_game_date = game_date
                    used_label = label or auto_label
                    if target_session_id is None:
                        self._broadcast_state_views(
                            data, game_date, used_label)
                    else:
                        peer = self._find_peer(target_session_id)
                        if peer is not None:
                            self._send_state_sync(
                                peer,
                                self._encode_view(data, peer.team_id),
                                game_date, used_label,
                                "pd-snapshot-1")
                else:
                    save_bytes, game_date, auto_label, fmt = \
                        self._steady(lambda: self._produce_snapshot(
                            label, checkpoint))
                    self._last_game_date = game_date
                    used_label = label or auto_label
                    if target_session_id is None:
                        self._store_snapshot_cache(
                            save_bytes, game_date, used_label, fmt)
                        self._broadcast_state_sync(
                            save_bytes, game_date, used_label, fmt)
                    else:
                        peer = self._find_peer(target_session_id)
                        if peer is not None:
                            self._send_state_sync(
                                peer, save_bytes, game_date,
                                used_label, fmt)
            except Exception as e:
                self.events.put(("error",
                                 {"message": f"state snapshot failed: {e}"}))
            with self._snapshot_lock:
                pending, self._snapshot_pending = self._snapshot_pending, None
                # Re-arm in this same worker only while the host is
                # running; _snapshot_busy stays set across the hand-off
                # so there is no window where the main thread believes
                # mutations may resume. On stop, the pending snapshot
                # is dropped rather than serializing during teardown.
                rearm = pending is not None and self._running.is_set()
                if not rearm:
                    self._snapshot_busy = False
            if not rearm:
                # Main-thread bridge: mutations may resume on this event.
                self.events.put(("snapshot_done", {}))
                return
            label, pre_broadcast, target_session_id, checkpoint = \
                pending

    def start_game(self) -> None:
        """Leave the lobby: tell clients the game is starting, then sync state."""
        self._game_started = True
        self._broadcast(P.START_GAME, {"type": P.START_GAME})
        try:
            self.broadcast_handoff("start_game")
        except Exception:
            pass
        self.broadcast_state_async("Game started")

    def announce_day(self, game_date: str) -> None:
        """Call right after the host advances a day, then broadcast_state()."""
        self._last_game_date = game_date
        with self._snapshot_lock:
            self._snapshot_cache = None
        # New day, new cycle: nobody is ready for the NEXT advance yet.
        self.reset_advance_cycle()
        self._broadcast(P.CONTINUE_DAY, P.continue_day(game_date))

    # ------------------------------------------------------------------
    # EHM-style advance sync: every active human manager readies up, the
    # day advances only when all have. The host's own readiness is owned
    # by the game layer (it manages its team locally) and passed in.
    # ------------------------------------------------------------------

    def active_managers(self) -> List[Dict[str, str]]:
        """Connected peers with a claimed team: the managers whose
        readiness gates the day's advance. Spectators never block."""
        with self._peers_lock:
            return [{"session_id": p.session_id, "name": p.name,
                     "team_id": p.team_id}
                    for p in self._peers.values()
                    if p.handshake_done and p.team_id]

    def mark_ready(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Record a client's readiness. Returns the status payload, or
        None if the peer isn't an active manager."""
        peer = self._find_peer(session_id)
        if peer is None or not peer.team_id:
            return None
        with self._ready_lock:
            self._ready[session_id] = peer.name
        return self._advance_status_payload(False)

    def mark_unready(self, session_id: str) -> Optional[Dict[str, Any]]:
        peer = self._find_peer(session_id)
        if peer is None:
            return None
        with self._ready_lock:
            self._ready.pop(session_id, None)
        return self._advance_status_payload(False)

    def reset_advance_cycle(self) -> None:
        """Clear all readiness for a new day (called on day advance)."""
        with self._ready_lock:
            self._ready.clear()

    def set_day_paused(self, paused: bool, next_phase: str = "") -> None:
        """Host parked/resumed the day advance (Slice C cancel).

        Stored on the host so every subsequent ADVANCE_STATUS --
        including ready-change broadcasts -- carries the paused
        state until the resumed day completes.
        """
        self._day_paused = bool(paused)
        self._day_paused_next_phase = str(next_phase or "")[:120] \
            if paused else ""

    def _advance_status_payload(self, host_ready: bool) -> Dict[str, Any]:
        managers = self.active_managers()
        with self._ready_lock:
            ready_ids = set(self._ready)
        ready_names = [m["name"] for m in managers
                       if m["session_id"] in ready_ids]
        waiting_names = [m["name"] for m in managers
                         if m["session_id"] not in ready_ids]
        return {"ready": ready_names, "waiting": waiting_names,
                "ready_count": len(ready_names) + (1 if host_ready else 0),
                "needed_count": len(managers) + 1,
                "host_ready": host_ready,
                "all_ready": (host_ready
                              and all(m["session_id"] in ready_ids
                                      for m in managers)),
                "day_paused": bool(getattr(self, "_day_paused", False)),
                "next_phase": getattr(self, "_day_paused_next_phase", "")}

    def broadcast_advance_status(self, host_ready: bool) -> Dict[str, Any]:
        """Push ADVANCE_STATUS to every client. Returns the payload (with
        ``all_ready``) so the game layer can trigger the day's advance."""
        payload = self._advance_status_payload(host_ready)
        self._broadcast(P.ADVANCE_STATUS, P.advance_status(
            payload["ready"], payload["waiting"], host_ready,
            payload["all_ready"],
            day_paused=payload["day_paused"],
            next_phase=payload["next_phase"]))
        return payload

    def all_ready(self, host_ready: bool) -> bool:
        return bool(self._advance_status_payload(host_ready)["all_ready"])

    def notify_checkpoint(self, label: str, game_date: str) -> None:
        self._broadcast(P.CHECKPOINT_NOTICE,
                        P.checkpoint_notice(label, game_date))

    def broadcast_chat(self, text: str) -> None:
        self._broadcast(P.CHAT, P.chat_msg(self.host_name, text))

    def broadcast_draft_update(self, draft: str, overall: int,
                               round_num: int, team_id: str,
                               player_name: str, player_id: str = "",
                               epoch: int = 0) -> None:
        """Lightweight pick notice so spectators see draft progress."""
        self._broadcast(P.DRAFT_UPDATE, {
            "draft": draft, "overall": overall, "round_num": round_num,
            "team_id": team_id, "player_name": player_name,
            "player_id": player_id, "epoch": epoch})

    def broadcast_spectator_events(self, game_id: str, events,
                                   meta: Optional[Dict] = None) -> int:
        """Publish one PBP/event batch to every peer (spectators and
        managers alike) as a signed envelope; returns feed_seq.
        Never blocks the sim: bounded ring + existing drop-on-send-
        failure broadcast. Game layer calls this as events occur."""
        seq, envelope = self.spectator_feed.publish(game_id, events, meta)
        self._broadcast(P.SPECTATOR_EVENT, P.spectator_event_msg(envelope))
        return seq

    def _on_spectator_subscribe(self, peer: _Peer, msg: Dict) -> None:
        """Replay missed spectator batches to one peer. Malformed
        since_seq degrades to live+latest; a ring-eviction gap is a
        signed notice, then replay continues (no softlock)."""
        try:
            since = int(msg.get("since_seq") or 0)
        except (TypeError, ValueError):
            since = 0
        gap, envelopes = self.spectator_feed.replay(since)
        if gap is not None:
            self._send(peer, P.SPECTATOR_EVENT,
                       P.spectator_event_msg(gap))
        for envelope in envelopes:
            if not self._send(peer, P.SPECTATOR_EVENT,
                              P.spectator_event_msg(envelope)):
                break  # peer dropped; replay stops, host unaffected

    def find_peer_by_team(self, team_id: str) -> Optional["_Peer"]:
        """The connected client managing ``team_id``, if any."""
        with self._peers_lock:
            for p in self._peers.values():
                if p.handshake_done and p.team_id == team_id:
                    return p
        return None

    # -- async league (signed-envelope submissions) ----------------------

    def peer_supports_async(self, session_id: str) -> bool:
        peer = self._find_peer(session_id)
        return bool(peer and P.CAP_ASYNC in peer.capabilities)

    def _warn_async_old_peers(self, peers) -> None:
        """Old-build peers cannot send/receive async submissions.
        Warn the host UI naming each once and tell each peer once
        (CHAT, which old builds render); live play keeps working."""
        fresh = [p for p in peers
                 if P.CAP_ASYNC not in p.capabilities
                 and not p.async_warned]
        if not fresh:
            return
        for p in fresh:
            p.async_warned = True
        names = ", ".join(p.name for p in fresh)
        self.events.put(("security_warning", {
            "message": (
                f"{names} run(s) an old build without async-league "
                f"submissions; they cannot submit lines/trades or "
                f"receive digests until they update to this build.")}))
        for p in fresh:
            self._send(p, P.CHAT, P.chat_msg(
                "Host",
                "Your build is old: it does not support async-league "
                "submissions (lines/trades/digests). Please update "
                "to the host's build."))

    def _on_async_submit(self, peer: _Peer, msg: Dict) -> None:
        """Queue a signed-envelope submission for the main thread.

        The envelope is verified here (signature only -- no game
        objects touched) so forged/unsigned submissions are rejected
        on the peer thread and never reach the inbox. The submitting
        team is stamped from the peer session, never the envelope."""
        from . import async_bridge as AB
        envelope = msg.get("envelope")
        if peer.team_id is None:
            self._send(peer, P.ERROR, P.error_msg(
                "claim a team before submitting async moves"))
            return
        if not isinstance(envelope, (bytes, bytearray)) \
                or not envelope or len(envelope) > 1024 * 1024:
            self._send(peer, P.ERROR, P.error_msg(
                "async submission missing or oversized"))
            return
        try:
            body = AB.unwrap_envelope(bytes(envelope), AB.KIND_SUBMIT,
                                      secret=self._join_secret)
        except SNAP.SnapshotError as exc:
            self.auth_rejections += 1
            self.events.put(("security_warning", {
                "message": f"rejected async submission from "
                           f"{peer.name!r}: {exc}"}))
            self._send(peer, P.ERROR, P.error_msg(
                f"async submission rejected: {exc}"))
            return
        self.events.put(("async_submit", {
            "client_id": peer.session_id, "manager": peer.name,
            "team_id": peer.team_id,
            "submission_kind": str(body.get("submission_kind", "")),
            "payload": body.get("payload") or {},
            "version": body.get("version", 1),
            "client_submission_id": str(
                body.get("client_submission_id", "") or ""),
        }))

    def _send_async(self, peer, msg_type: str, kind: str,
                    body: Dict) -> bool:
        if P.CAP_ASYNC not in peer.capabilities:
            self._warn_async_old_peers([peer])
            return False
        from . import async_bridge as AB
        envelope = AB.wrap_envelope(kind, body,
                                    secret=self._join_secret)
        return self._send(peer, msg_type,
                          P.async_envelope_msg(msg_type, envelope))

    def send_async_ack(self, session_id: str, ack: Dict) -> bool:
        from . import async_bridge as AB
        peer = self._find_peer(session_id)
        return bool(peer) and self._send_async(
            peer, P.ASYNC_ACK, AB.KIND_ACK, ack)

    def send_async_state(self, session_id: str, summary: Dict) -> bool:
        from . import async_bridge as AB
        peer = self._find_peer(session_id)
        return bool(peer) and self._send_async(
            peer, P.ASYNC_STATE, AB.KIND_STATE, summary)

    def broadcast_async_digest(self, digest_body: Dict) -> int:
        """Signed story digest to every async-capable peer; old
        peers are warned once. Returns peers reached."""
        from . import async_bridge as AB
        with self._peers_lock:
            peers = [p for p in self._peers.values()
                     if p.handshake_done]
        self._warn_async_old_peers(peers)
        reached = 0
        for peer in peers:
            if self._send_async(peer, P.ASYNC_DIGEST, AB.KIND_DIGEST,
                                digest_body):
                reached += 1
        return reached

    def send_trade_offer(self, session_id: str, offer_id: str,
                         from_team: str, from_manager: str,
                         offer: Dict) -> bool:
        """Deliver a human-to-human trade offer to one client.

        Registers the recipient as the only authorized responder
        for offer_id (see _authorize_responder)."""
        peer = self._find_peer(session_id)
        if peer is None:
            return False
        ok = self._send(peer, P.TRADE_OFFER, P.trade_offer_msg(
            offer_id, from_team, from_manager, offer))
        if ok:
            with self._responder_lock:
                self._trade_responders[str(offer_id)] = (
                    peer.session_id, peer.team_id)
        return ok

    def send_ntc_waiver_request(self, session_id: str, waiver_id: str,
                                player_id: str, player_name: str,
                                clause: str, dest_team: str,
                                context: str) -> bool:
        """Ask a client's player to waive his movement clause.

        Registers the recipient as the only authorized responder
        for waiver_id; successive veto prompts re-register."""
        peer = self._find_peer(session_id)
        if peer is None:
            return False
        ok = self._send(peer, P.NTC_WAIVER_REQUEST,
                        P.ntc_waiver_request_msg(
                            waiver_id, player_id, player_name, clause,
                            dest_team, context))
        if ok:
            with self._responder_lock:
                self._ntc_responders[str(waiver_id)] = (
                    peer.session_id, peer.team_id)
        return ok

    def _authorize_responder(self, registry, prompt_id, peer,
                             kind: str) -> bool:
        """True iff ``peer`` is the registered responder for a prompt.

        The registration is consumed ONLY by a valid answer, so a
        wrong-team/spectator attempt neither answers nor burns the
        prompt for the real recipient. Rejections are counted,
        surfaced to the host UI, and answered with an ERROR.
        """
        with self._responder_lock:
            expected = registry.get(str(prompt_id))
            if expected is not None and expected[0] == peer.session_id \
                    and peer.team_id is not None \
                    and expected[1] == peer.team_id:
                del registry[str(prompt_id)]
                return True
        self.auth_rejections += 1
        self.events.put(("security_warning", {
            "message": (
                f"rejected {kind} answer from {peer.name!r} "
                f"(team {peer.team_id!r}): not the manager this "
                f"prompt was sent to. Nothing was applied.")}))
        self._send(peer, P.ERROR, P.error_msg(
            f"you are not the manager this {kind} prompt was sent "
            "to; answer rejected"))
        return False

    def send_draft_clock(self, session_id: str, clock_id: str, team_id: str,
                         overall: int, round_num: int,
                         prospects: list, board: list = None) -> bool:
        """Put a client's team on the draft clock for one pick."""
        peer = self._find_peer(session_id)
        if peer is None:
            return False
        return self._send(peer, P.DRAFT_CLOCK, P.draft_clock_msg(
            clock_id, team_id, overall, round_num, prospects, board))

    def send_fantasy_draft_clock(self, session_id: str, clock_id: str,
                                 team_id: str, overall: int, round_num: int,
                                 available_ids: list,
                                 shortlist: list,
                                 board: list = None, seconds: int = 60,
                                 epoch: int = 0) -> bool:
        """Put a client's team on the fantasy-draft clock for one pick."""
        peer = self._find_peer(session_id)
        if peer is None:
            return False
        return self._send(peer, P.FANTASY_DRAFT_CLOCK,
                           P.fantasy_draft_clock_msg(
                               clock_id, team_id, overall, round_num,
                               available_ids, shortlist, board,
                               seconds, epoch))

    def resolve_action(self, client_id: str, msg_seq: int, ok: bool,
                       detail: str = "", broadcast: bool = True) -> None:
        """Answer a queued ACTION. Call from the main thread after applying it.

        ``ok`` True  -> ACTION_ACK (+ fresh STATE_SYNC to everyone).
        ``ok`` False -> ACTION_REJECT with ``detail`` as the reason.
        """
        key = self._action_keys.pop((client_id, msg_seq), None)
        if key is not None:
            self._actions_seen[key] = (ok, detail)
            # The same action sent again meanwhile, over a new connection.
            for (other, seq), waiting in list(self._action_keys.items()):
                if waiting == key:
                    self.resolve_action(other, seq, ok, detail,
                                        broadcast=False)
        peer = self._find_peer(client_id)
        if peer is None:
            return
        if ok:
            self._send(peer, P.ACTION_ACK,
                       {"type": P.ACTION_ACK, "action_seq": msg_seq,
                        "result": detail})
            if broadcast:
                self.broadcast_state_async(
                    f"After action ({detail})" if detail else "State update")
        else:
            self._send(peer, P.ACTION_REJECT,
                       {"type": P.ACTION_REJECT, "action_seq": msg_seq,
                        "reason": detail or "rejected by host"})

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _spawn(self, target, name: str) -> None:
        t = threading.Thread(target=target, name=name, daemon=True)
        self._threads = [x for x in self._threads if x.is_alive()] + [t]
        t.start()

    def _accept_loop(self) -> None:
        # Capture the listener locally: stop() detaches self._listener
        # before closing it, and re-reading the attribute here could
        # race that into an AttributeError on None.
        listener = self._listener
        if listener is None:
            return
        while self._running.is_set():
            try:
                conn, addr = listener.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            try:
                conn.settimeout(SEND_TIMEOUT)
            except OSError:
                pass
            peer = _Peer(conn, addr)
            with self._peers_lock:
                waiting = sum(not p.handshake_done
                              for p in self._peers.values())
                full = waiting >= MAX_UNGREETED
                if not full:
                    self._peers[peer.session_id] = peer
            if full:
                conn.close()
                continue
            self._spawn(lambda p=peer: self._peer_loop(p),
                        f"mp-peer-{peer.session_id}")

    def _heartbeat_loop(self) -> None:
        while self._running.is_set():
            time.sleep(HEARTBEAT_INTERVAL)
            now = time.time()
            with self._peers_lock:
                peers = list(self._peers.values())
            for peer in peers:
                if now - peer.last_seen > HEARTBEAT_TIMEOUT:
                    self._drop_peer(peer, "heartbeat timeout")
                else:
                    self._send(peer, P.PING, {"type": P.PING})

    def _peer_loop(self, peer: _Peer) -> None:
        try:
            while self._running.is_set() and peer.alive:
                try:
                    data = peer.sock.recv(RECV_BYTES)
                except socket.timeout:
                    # Idle recv timeout (the socket timeout exists to
                    # bound sends); the heartbeat monitor decides when
                    # a peer is actually dead.
                    continue
                except OSError:
                    break
                if not data:
                    break  # clean close
                peer.last_seen = time.time()
                try:
                    messages = list(peer.reader.feed(data))
                except ProtocolError:
                    break  # corrupt stream -> drop
                for msg in messages:
                    if not peer.alive:
                        break  # GOODBYE / rejected HELLO ends the batch
                    self._dispatch(peer, msg)
        finally:
            self._drop_peer(peer, "disconnected")

    def _rate_ok(self, peer: _Peer, kind: str, rate) -> bool:
        """Token bucket per peer/kind. True (and spends a token) when
        the message is within budget; False = drop/reject it."""
        burst, refill = rate
        now = time.monotonic()
        bucket = peer.rate_buckets.get(kind)
        if bucket is None:
            bucket = [burst, now]
            peer.rate_buckets[kind] = bucket
        bucket[0] = min(burst, bucket[0] + (now - bucket[1]) * refill)
        bucket[1] = now
        if bucket[0] < 1.0:
            return False
        bucket[0] -= 1.0
        return True

    def _dispatch(self, peer: _Peer, msg: Dict) -> None:
        mtype = msg.get("type")
        if mtype == P.DISCOVERY_PROBE:
            # Authenticated endpoint discovery: reply with an HMAC
            # proof and close. No handshake, no claim, no state.
            body = AH.probe_reply_body(
                msg, lineage_id=self.lineage_id,
                host_epoch=self.host_epoch, tcp_port=self.port,
                host_name=self.host_name,
                host_team_id=self.host_team_id,
                game_started=self._game_started,
                secret=self._join_secret)
            if body is not None:
                self._send(peer, P.DISCOVERY_REPLY, body)
            peer.alive = False
        elif mtype == P.PING:
            self._send(peer, P.PONG, {"type": P.PONG})
        elif mtype == P.PONG:
            pass
        elif mtype == P.HELLO:
            if peer.handshake_done:
                # A second HELLO on an established peer would re-run
                # naming + rejoin-restore mid-session (identity/team
                # confusion). A legitimate client never sends one.
                self._send(peer, P.ERROR, P.error_msg(
                    "already handshaked: duplicate HELLO rejected"))
                peer.alive = False
            else:
                self._on_hello(peer, msg)
        elif not peer.handshake_done:
            self._send(peer, P.ERROR,
                       P.error_msg("handshake required: send HELLO first"))
        elif mtype == P.REJOIN_TOKEN:
            # Deferred token presentation (join-secret mode): the
            # client verified our WELCOME proof before sending the
            # credential that reclaims its reserved club.
            token = str(msg.get("rejoin_token", "") or "")
            if token and not peer.team_id:
                peer.rejoin_token = token
                self._restore_rejoin(peer, token)
        elif mtype == P.CLAIM_TEAM:
            if self._rate_ok(peer, "claim", CLAIM_RATE):
                self._on_claim_team(peer, msg)
            else:
                self._send(peer, P.ERROR, P.error_msg(
                    "claiming too fast; wait a moment"))
        elif mtype == P.READY:
            self._on_ready_changed(peer, True)
        elif mtype == P.UNREADY:
            self._on_ready_changed(peer, False)
        elif mtype == P.TRADE_RESPONSE:
            # Only the peer the offer was sent to may answer it.
            if self._authorize_responder(
                    self._trade_responders,
                    str(msg.get("offer_id", "")), peer, "trade offer"):
                self.events.put(("trade_response", {
                    "client_id": peer.session_id,
                    "manager": peer.name,
                    "team_id": peer.team_id,
                    "offer_id": str(msg.get("offer_id", "")),
                    "decision": str(msg.get("decision", "")),
                }))
        elif mtype == P.NTC_WAIVER_ANSWER:
            if self._authorize_responder(
                    self._ntc_responders,
                    str(msg.get("waiver_id", "")), peer, "NTC waiver"):
                _choice = str(msg.get("choice", "") or "")
                if _choice not in ("ask", "remove", "cancel"):
                    # Back-compat with the old approved:bool shape.
                    _choice = "ask" if msg.get("approved") else "cancel"
                self.events.put(("ntc_waiver_answer", {
                    "client_id": peer.session_id,
                    "manager": peer.name,
                    "team_id": peer.team_id,
                    "waiver_id": str(msg.get("waiver_id", "")),
                    "player_id": str(msg.get("player_id", "")),
                    "choice": _choice,
                }))
        elif mtype == P.ASYNC_SUBMIT:
            self._on_async_submit(peer, msg)
        elif mtype == P.SPECTATOR_SUBSCRIBE:
            self._on_spectator_subscribe(peer, msg)
        elif mtype == P.ACTION:
            self._on_action(peer, msg)
        elif mtype == P.REQUEST_STATE:
            self._on_request_state(peer)
        elif mtype == P.CHAT:
            if not self._rate_ok(peer, "chat", CHAT_RATE):
                return  # drop silently; an error per spam amplifies
            text = str(msg.get("text", ""))[:500]
            self.events.put(("chat", {"from": peer.name, "text": text}))
            self._broadcast(P.CHAT, P.chat_msg(peer.name, text),
                            exclude=peer.session_id)
        elif mtype == P.GOODBYE:
            peer.alive = False
        else:
            self._send(peer, P.ERROR,
                       P.error_msg(f"unsupported message: {mtype!r}"))

    def _claimable_team_ids(self) -> Optional[set]:
        """Ids a client may claim, from the game layer's get_teams hook.

        Both production wirings (launcher host flow, main.py host
        promotion) pass get_teams returning the NHL clubs only, so
        membership here rejects nonexistent and AHL team ids alike.
        Returns None when the hook is absent or yields nothing (bare
        test hosts, or the game layer's league lookup failed): the
        host then has no league knowledge to validate against and
        claims fall back to the taken-check only.
        """
        if self._get_teams is None:
            return None
        try:
            teams = self._get_teams() or []
        except Exception:
            return None
        ids = set()
        for team in teams:
            if isinstance(team, dict):
                tid = team.get("id") or team.get("name")
            else:
                tid = team
            if tid:
                ids.add(str(tid))
        return ids or None

    def _on_request_state(self, peer: _Peer) -> None:
        """REQUEST_STATE: full serialization, so route it through the
        snapshot worker (never on the peer thread, never concurrent
        with a broadcast snapshot) and rate-limit per peer."""
        now = time.monotonic()
        if now - peer.last_state_request < REQUEST_STATE_COOLDOWN:
            self._send(peer, P.ERROR, P.error_msg(
                "state sync already requested; please wait a moment"))
            return
        peer.last_state_request = now
        self._request_snapshot("Requested sync", None, peer.session_id)

    def _lobby_payload(self):
        return P.lobby_state(self.get_lobby(),
                             successor_order=self.successor_order(),
                             lineage_id=self.lineage_id,
                             host_epoch=self.host_epoch)

    def _on_hello(self, peer: _Peer, msg: Dict) -> None:
        name = str(msg.get("name", "Player"))[:32] or "Player"
        version = msg.get("version")
        if version != PROTOCOL_VERSION:
            self._warn_handshake_rejected(
                name, f"incompatible build (protocol v{version}, "
                      f"host speaks v{PROTOCOL_VERSION})")
            self._send(peer, P.ERROR, P.error_msg(
                f"incompatible build: this host speaks protocol "
                f"v{PROTOCOL_VERSION}, your build sent v{version}. "
                f"Update to the same build as the host and reconnect; "
                f"no team was claimed."))
            peer.alive = False
            return
        # PD-29 build pin: exact same version + commit or no join.
        # Checked before pairing so a mismatched peer gets the real
        # reason (update), not a pairing-code error.
        peer.app_version = str(msg.get("app_version") or "")[:32]
        peer.build_commit = str(msg.get("build_commit") or "")[:64]
        mismatch = P.build_pin_mismatch(
            self.build_identity,
            {"app_version": peer.app_version,
             "build_commit": peer.build_commit})
        if mismatch:
            self.build_rejections += 1
            self._warn_handshake_rejected(
                name, f"build pin mismatch (client "
                      f"{peer.app_version or '?'} / "
                      f"{peer.build_commit[:12] or 'unstamped'}, host "
                      f"{self.build_identity['app_version'] or '?'} / "
                      f"{self.build_identity['build_commit'][:12]})")
            self._send(peer, P.ERROR, P.error_msg(mismatch))
            peer.alive = False
            return
        # Legacy gate: pre-envelope clients only understand unsigned
        # pickle snapshots, which are never sent or accepted any
        # more. Refuse at HELLO with the fix, not a silent lobby.
        formats = msg.get("snapshot_formats")
        formats = [str(f) for f in formats] \
            if isinstance(formats, list) else []
        if "pd-snapshot-1" not in formats:
            self.legacy_peers_rejected += 1
            self._warn_handshake_rejected(
                name, "legacy build without signed snapshots")
            self._send(peer, P.ERROR, P.error_msg(
                "legacy build rejected: your build does not support "
                "signed data-only snapshots, and unsigned/legacy "
                "snapshots are no longer accepted. Update Puck "
                "Dynasty to the same build as the host, then "
                "reconnect with the pairing code. "
                "No team was claimed."))
            peer.alive = False
            return
        # Split-brain guard: a client that has already seen a newer
        # host incarnation for this lineage must not write to this
        # superseded host.
        known_lineage = str(msg.get("known_lineage_id", "") or "")
        try:
            known_epoch = int(msg.get("known_host_epoch", 0) or 0)
        except (TypeError, ValueError):
            known_epoch = 0
        if known_lineage == self.lineage_id \
                and known_epoch > self.host_epoch:
            self._warn_handshake_rejected(
                name, f"stale host epoch {self.host_epoch} "
                      f"< known {known_epoch}")
            self._send(peer, P.ERROR, P.error_msg(
                "stale host: an acting host has already taken over "
                "this league (newer host epoch). Rediscover the "
                "acting host instead of reconnecting here; "
                "no team was claimed."))
            peer.alive = False
            return
        # Pairing gate (always on: a code is generated by default).
        nonce = str(msg.get("auth_nonce", "") or "")
        presented_name = str(msg.get("name", "Player"))
        expected = P.client_proof(self._join_secret, nonce,
                                  presented_name)
        presented = msg.get("client_proof")
        if not nonce or not P.proof_matches(
                self._join_secret, expected, presented):
            if not nonce or not presented:
                reason = ("no pairing code presented (old build, "
                          "or the field was left blank)")
                detail = (
                    "pairing code required: this league host "
                    "requires the pairing code / join secret shown "
                    "in the host lobby (hosts generate one by "
                    "default). Enter it exactly in Join "
                    "Multiplayer; if your build has no such field, "
                    "update to the host's build first. "
                    "No team was claimed.")
            else:
                reason = "incorrect pairing code"
                detail = (
                    "pairing code incorrect: it does not match "
                    "this host's code. Copy the exact code from "
                    "the host lobby (check for typos/extra spaces) "
                    "and reconnect. No team was claimed.")
            self._warn_handshake_rejected(name, reason)
            self._send(peer, P.ERROR, P.error_msg(detail))
            peer.alive = False
            return
        with self._peers_lock:
            replayed = nonce in self._used_hello_nonces
            if not replayed:
                self._used_hello_nonces[nonce] = True
                while len(self._used_hello_nonces) > 4096:
                    self._used_hello_nonces.popitem(last=False)
        if replayed:
            self._warn_handshake_rejected(name, "replayed join request")
            self._send(peer, P.ERROR, P.error_msg(
                "this join request was already used. Reconnect from "
                "the game (each connect sends a fresh request). No team "
                "was claimed."))
            peer.alive = False
            return
        # Unique-ify duplicate display names.
        with self._peers_lock:
            taken = {p.name for p in self._peers.values() if p is not peer}
            base, i = name, 2
            while name in taken:
                name = f"{base} ({i})"
                i += 1
            peer.name = name
            peer.handshake_done = True
        peer.snapshot_formats = formats
        caps = msg.get("capabilities")
        peer.capabilities = [str(c) for c in caps] \
            if isinstance(caps, list) else []
        if not peer.capabilities and peer.snapshot_formats:
            peer.capabilities = list(peer.snapshot_formats)
        # Rejoin token is withheld until WELCOME proof verifies
        # (client sends REJOIN_TOKEN then); a token in HELLO is only
        # from an old build and is ignored for restore purposes.
        peer.rejoin_token = ""
        try:
            teams = self._get_teams() if self._get_teams else []
        except Exception:
            teams = []
        host_proof = P.host_proof(self._join_secret, nonce,
                                  peer.session_id)
        self._send(peer, P.WELCOME,
                   P.welcome(peer.session_id, self._last_game_date,
                             self._teams_taken(), teams,
                             host_proof=host_proof,
                             lineage_id=self.lineage_id,
                             host_epoch=self.host_epoch,
                             host_team_id=self.host_team_id or "",
                             game_started=self._game_started,
                             endpoint_port=self.endpoint_port,
                             successor_order=self.successor_order(),
                             build_identity=self.build_identity,
                             assigned_name=peer.name))
        self._send(peer, P.LOBBY_STATE, self._lobby_payload())
        if self._game_started:
            try:
                self._request_snapshot("Joined game in progress", None,
                                       peer.session_id)
            except Exception:
                pass
        if self.async_enabled:
            self._warn_async_old_peers([peer])
        self.events.put(("manager_joined",
                         {"session_id": peer.session_id, "name": name}))
        # New peer may be / displace the successor: refresh bundles.
        try:
            self.broadcast_handoff("join")
        except Exception:
            pass

    def _restore_rejoin(self, peer: _Peer, _tok: str) -> None:
        """Hand a returning GM their reserved club back, validated
        the same way a fresh claim is: never the host's own club,
        and (when the game layer reports the claimable list) a team
        that still exists. Used by REJOIN_TOKEN, after the client
        verified the host's WELCOME proof. Reservations restored
        from a handoff bundle are hashed; both forms are honoured.
        """
        _restored_team = None
        try:
            if _tok:
                with self._rejoin_lock:
                    _restored_team = self._rejoin.get(_tok) or \
                        self._rejoin_hashed.get(AH.token_hash(_tok))
        except Exception:
            pass
        # Rejoin restore: if this token owned a team and nobody took it
        # while they were gone, hand it straight back. The restored
        # team is validated the same way a fresh claim is: never the
        # host's own club, and (when the game layer reports the
        # claimable list) a team that still exists.
        try:
            if _restored_team:
                _claimable = self._claimable_team_ids()
                if _restored_team == self.host_team_id:
                    # Reservation belongs to the host's own seat (the
                    # save stamps it with this machine's token); a peer
                    # presenting that token must not be handed the
                    # host's club. Keep the reservation itself.
                    _restored_team = None
                elif _claimable is not None \
                        and _restored_team not in _claimable:
                    # Stale reservation for a team that no longer
                    # exists / isn't claimable: drop it so it doesn't
                    # retry on every join.
                    with self._rejoin_lock:
                        if self._rejoin.get(_tok) == _restored_team:
                            del self._rejoin[_tok]
                        _h = AH.token_hash(_tok)
                        if self._rejoin_hashed.get(_h) == _restored_team:
                            del self._rejoin_hashed[_h]
                        self._rejoin_names.pop(_tok, None)
                        self._rejoin_names.pop(_h, None)
                    _restored_team = None
            if _restored_team:
                _taken_now = self._teams_taken()
                if _restored_team not in _taken_now:
                    peer.team_id = _restored_team
                    self._broadcast(P.TEAM_CLAIMED,
                                   P.team_claimed(_restored_team, peer.name))
                    self._broadcast(P.LOBBY_STATE,
                                   self._lobby_payload())
                    self.events.put(
                        ("team_claimed",
                         {"session_id": peer.session_id, "name": peer.name,
                          "team_id": _restored_team, "rejoin": True,
                          "gm_token": _tok}))
                    self.events.put(("advance_changed", {}))
                    try:
                        self.broadcast_handoff("rejoin")
                    except Exception:
                        pass
        except Exception:
            pass

    def _on_ready_changed(self, peer: _Peer, is_ready: bool) -> None:
        """A client readied/unreadied for the day's advance.

        Only the ready-set changes here; the game layer owns host
        readiness and the actual broadcast, so the ("advance_changed",)
        event just tells it to re-evaluate and push ADVANCE_STATUS.
        """
        if is_ready:
            ok = self.mark_ready(peer.session_id) is not None
        else:
            ok = self.mark_unready(peer.session_id) is not None
        if not ok:
            self._send(peer, P.ERROR, P.error_msg(
                "claim a team before readying up for the advance"))
            return
        self.events.put(("advance_changed", {}))

    def _on_claim_team(self, peer: _Peer, msg: Dict) -> None:
        team_id = str(msg.get("team_id", "") or "").strip()
        if not team_id or len(team_id) > 64:
            self._send(peer, P.ERROR, P.error_msg("no team specified"))
            return
        if team_id == peer.team_id:
            # Re-claiming your own club: idempotent success (the taken
            # check below would otherwise reject it as held by yourself).
            self._send(peer, P.TEAM_CLAIMED,
                       P.team_claimed(team_id, peer.name))
            self._send(peer, P.LOBBY_STATE,
                       self._lobby_payload())
            return
        if self._game_started and peer.team_id:
            # Mid-game club switch: claim an unclaimed AI club, strip
            # or extend its stars, switch back. A manager's club is
            # locked once the game starts; late joiners (no club yet)
            # and lobby switches are unaffected. Rejoin restore hands
            # back the reserved club before any claim, so returning
            # GMs land here already holding their own team.
            self._send(peer, P.ERROR, P.error_msg(
                "your club is locked once the game has started; "
                "you cannot switch teams mid-game"))
            return
        # Validate against the claimable clubs the game layer reports
        # (NHL teams only in both production wirings): nonexistent and
        # AHL ids are rejected here instead of becoming a phantom
        # human-managed team no game logic can find.
        claimable = self._claimable_team_ids()
        if claimable is not None and team_id not in claimable:
            self._send(peer, P.ERROR, P.error_msg(
                f"{team_id} is not a claimable team"))
            return
        taken = self._teams_taken()
        if team_id in taken:
            # Includes the host's own club (host_team_id is folded into
            # _teams_taken), so clients can never claim it.
            self._send(peer, P.ERROR, P.error_msg(
                f"{team_id} is already managed by {taken[team_id]}"))
            return
        _tok = getattr(peer, "rejoin_token", "") or ""
        same_place = []
        if self._game_started:
            with self._peers_lock:
                others = [p for p in self._peers.values()
                          if p is not peer and p.team_id]
            if _tok and any(p.rejoin_token == _tok for p in others):
                self._send(peer, P.ERROR, P.error_msg(
                    "you already run a club in this league from another "
                    "window; close it first"))
                return
            same_place = [p.team_id for p in others
                          if p.addr[0] == peer.addr[0]]
        # Good-faith multiplayer (Chris, 2026-10-05): no persistent
        # reservation refusals. Anyone may claim any claimable club
        # that isn't held by a currently-connected peer (or the host).
        # Returning GMs still get their seat back automatically via
        # the rejoin token (see _on_hello).
        previous_team_id = peer.team_id or ""
        peer.team_id = team_id
        if previous_team_id:
            # Switching clubs: readiness was voted as the old club's
            # manager, so it does not carry over. The game layer
            # clears the old club's is_human_managed from the
            # previous_team_id field on the team_claimed event below
            # (team objects are not reachable from this layer).
            with self._ready_lock:
                self._ready.pop(peer.session_id, None)
        # Remember for rejoin: this token owns this team until explicitly
        # released (drop_reservation) or the GM claims a different club.
        try:
            if _tok:
                with self._rejoin_lock:
                    self._rejoin[_tok] = team_id
                    self._rejoin_names[_tok] = peer.name
        except Exception:
            pass
        self._broadcast(P.TEAM_CLAIMED, P.team_claimed(team_id, peer.name))
        self._broadcast(P.LOBBY_STATE, self._lobby_payload())
        self.events.put(("team_claimed",
                         {"session_id": peer.session_id,
                          "name": peer.name, "team_id": team_id,
                          "previous_team_id": previous_team_id,
                          "same_address_as": same_place,
                          "gm_token": _tok}))
        # A newly active manager joins the advance gate for this cycle.
        self.events.put(("advance_changed", {}))
        # Successor order / reservations changed: refresh bundles so
        # the (possibly new) successor holds current full state.
        try:
            self.broadcast_handoff("claim")
        except Exception:
            pass

    def _on_action(self, peer: _Peer, msg: Dict) -> None:
        action = msg.get("action")
        params = msg.get("params")
        if not self._rate_ok(peer, "action", ACTION_RATE):
            self._send(peer, P.ACTION_REJECT,
                       {"type": P.ACTION_REJECT,
                        "action_seq": msg.get("seq", 0),
                        "reason": "too many actions; slow down"})
            return
        if peer.team_id is None:
            self._send(peer, P.ACTION_REJECT,
                       {"type": P.ACTION_REJECT,
                        "action_seq": msg.get("seq", 0),
                        "reason": "claim a team before managing it"})
            return
        if action not in P.SUPPORTED_ACTIONS or not isinstance(params, dict):
            self._send(peer, P.ACTION_REJECT,
                       {"type": P.ACTION_REJECT,
                        "action_seq": msg.get("seq", 0),
                        "reason": f"unsupported action: {action!r}"})
            return
        # A manager may only act on their own club.
        if "team_id" in params and params["team_id"] != peer.team_id:
            self._send(peer, P.ACTION_REJECT,
                       {"type": P.ACTION_REJECT,
                        "action_seq": msg.get("seq", 0),
                        "reason": "you can only manage your own team"})
            return
        seq = msg.get("seq", 0)
        action_id = str(msg.get("action_id", "") or "")[:64]
        if action_id:
            key = (peer.rejoin_token or peer.session_id, action_id)
            if key in self._actions_seen:
                # Sent twice: the first one's answer, or its turn to come.
                answer = self._actions_seen[key]
                if answer is None:
                    self._action_keys[(peer.session_id, seq)] = key
                else:
                    self.resolve_action(peer.session_id, seq, *answer,
                                        broadcast=False)
                return
            self._actions_seen[key] = None
            self._action_keys[(peer.session_id, seq)] = key
            while len(self._actions_seen) > ACTIONS_REMEMBERED * max(
                    1, self.peer_count()):
                self._actions_seen.popitem(last=False)
            while len(self._action_keys) > 4 * ACTIONS_REMEMBERED:
                self._action_keys.pop(next(iter(self._action_keys)))
        params = dict(params)
        params.setdefault("team_id", peer.team_id)
        # Queue for the main thread -- game objects are never touched here.
        self.events.put(("action", {
            "client_id": peer.session_id,
            "seq": msg.get("seq", 0),
            "action": action,
            "params": params,
            "manager": peer.name,
        }))

    # -- sending helpers -------------------------------------------------

    def _teams_taken(self) -> Dict[str, str]:
        with self._peers_lock:
            taken = {p.team_id: p.name for p in self._peers.values()
                     if p.team_id}
        if self.host_team_id:
            taken.setdefault(self.host_team_id, self.host_name)
        return taken

    def _find_peer(self, session_id: str) -> Optional[_Peer]:
        with self._peers_lock:
            return self._peers.get(session_id)

    def _next_seq(self, peer: _Peer) -> int:
        peer.seq += 1
        return peer.seq

    def _send(self, peer: _Peer, msg_type: str, body: Dict) -> bool:
        try:
            wire = P.encode_message(msg_type, self._next_seq(peer), body)
        except P.ProtocolError:
            return False
        with peer.send_lock:
            try:
                peer.sock.sendall(wire)
                return True
            except OSError:
                pass
        self._drop_peer(peer, "send failed")
        return False

    def _send_state_sync(self, peer, save_bytes, game_date, label,
                         fmt) -> bool:
        # Pre-envelope peers are refused at HELLO, so every peer here
        # speaks signed envelopes. No legacy format is ever sent.
        private = b"" if self.fog_redact else self._private_for(peer)
        return self._send(peer, P.STATE_SYNC,
                          P.state_sync(save_bytes, game_date, label,
                                       snapshot_format=fmt,
                                       private=private))

    def _broadcast_state_sync(self, save_bytes, game_date, label,
                              fmt) -> None:
        """Broadcast STATE_SYNC: one frame for everyone, unless there is
        mail to go with it for each of them."""
        if self._private_rows:
            with self._peers_lock:
                peers = [p for p in self._peers.values()
                         if p.handshake_done]
            for peer in peers:
                self._send_state_sync(peer, save_bytes, game_date, label,
                                      fmt)
        else:
            self._broadcast(P.STATE_SYNC,
                            P.state_sync(save_bytes, game_date, label,
                                         snapshot_format=fmt))
        # Every broadcast is also a handoff refresh: the successor's
        # bundle must never be older than the last synced state.
        try:
            self.broadcast_handoff("state_sync")
        except Exception:
            pass

    def _broadcast(self, msg_type: str, body: Dict,
                   exclude: Optional[str] = None) -> None:
        """Send one frame to every peer, encoding it exactly once.

        Previously encode_message ran per peer -- for STATE_SYNC that
        re-pickled the multi-MB snapshot body once per client. The
        shared frame carries seq = max(peer seq)+1 and every peer's
        counter advances to it, so per-connection seq stays strictly
        monotonic even though the bytes are shared.
        """
        with self._peers_lock:
            peers = [p for p in self._peers.values()
                     if p.handshake_done and p.session_id != exclude]
        self._broadcast_peers(peers, msg_type, body)

    def _broadcast_peers(self, peers, msg_type: str,
                         body: Dict) -> None:
        if not peers:
            return
        seq = max(p.seq for p in peers) + 1
        try:
            wire = P.encode_message(msg_type, seq, body)
        except P.ProtocolError:
            return
        self.snapshot_stats["broadcast_frames_encoded"] += 1
        failed = []
        for peer in peers:
            peer.seq = seq
            with peer.send_lock:
                try:
                    peer.sock.sendall(wire)
                    continue
                except OSError:
                    pass
            failed.append(peer)
        for peer in failed:
            self._drop_peer(peer, "send failed")

    def _drop_peer(self, peer: _Peer, reason: str, notify: bool = True) -> None:
        with self._peers_lock:
            gone = self._peers.pop(peer.session_id, None)
        if gone is None:
            return
        peer.alive = False
        if notify:
            # Best-effort GOODBYE, but never let teardown queue behind
            # a sendall blocked on a dead peer: take the send lock
            # with a short timeout and skip the farewell if another
            # thread is stuck in a send (the shutdown below then
            # interrupts that send). The socket timeout bounds the
            # GOODBYE sendall itself.
            if peer.send_lock.acquire(timeout=2.0):
                try:
                    peer.sock.sendall(P.encode_message(
                        P.GOODBYE, self._next_seq(peer),
                        {"type": P.GOODBYE, "reason": reason}))
                except OSError:
                    pass
                finally:
                    peer.send_lock.release()
        # shutdown() before close(): wakes the peer thread blocked in
        # recv (and any thread blocked in sendall) immediately --
        # close() alone does not reliably interrupt either.
        try:
            peer.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            peer.sock.close()
        except OSError:
            pass
        if not peer.handshake_done:
            # Discovery probe / rejected HELLO: never a manager, so
            # no manager_left, no lobby/handoff churn.
            return
        self.events.put(("manager_left",
                         {"session_id": peer.session_id,
                          "name": peer.name, "reason": reason,
                          "team_id": peer.team_id or ""}))
        # A departed manager no longer blocks the advance gate.
        with self._ready_lock:
            self._ready.pop(peer.session_id, None)
        self.events.put(("advance_changed", {}))
        # No lobby broadcast while the host is stopping: every peer is
        # being dropped, and each send is a potential teardown stall.
        if self._running.is_set():
            self._broadcast(P.LOBBY_STATE, self._lobby_payload())
            # If the successor just left, the next in line needs the
            # full bundle NOW, not at the next state broadcast.
            try:
                self.broadcast_handoff("leave")
            except Exception:
                pass
