# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Acting-host transport: survive host process death.

Model
-----
One league lineage (``lineage_id``) is served by a sequence of host
incarnations. Each incarnation has a monotonically increasing
``host_epoch`` (1 = original host, 2 = first acting host, ...).
Clients remember (lineage, epoch); a WELCOME with a lower epoch than
one already seen is a stale/split-brain host and is refused, and a
host that hears a HELLO claiming a higher epoch refuses to serve
(it has been superseded) instead of forking the league.

State handoff
-------------
The host periodically broadcasts a signed HANDOFF bundle (PDSS
envelope, HMAC with the pairing code / join secret -- unsigned or
forged bundles are rejected like every other envelope):

* metadata for every client: lineage, epoch, host name/team,
  game-started flag, game date, bound endpoint port, and the
  deterministic successor order;
* the FULL bundle only for the designated successor (first claimed
  client in successor order): GM reservations as token *hashes*
  (raw rejoin tokens never leave the host), ready set, and the
  game layer's ``extra`` state -- in production the async-league
  session state, which otherwise only rides STATE_SYNC and would
  lose submissions made since the last broadcast if the host died.

Clients persist the newest bundle atomically next to the fallback
snapshot. On host death the successor promotes from fallback +
bundle (epoch+1, reservations and async state restored); everyone
else rediscovers the acting host and reconnects, reclaiming their
club with the rejoin token. A non-successor who promotes manually
from the fallback alone gets a clear warning that async state may
be stale -- that path is a last resort, not the design.

Discovery / endpoint rebinding
------------------------------
The acting host may be on a different machine (different IP) and,
if the preferred port is taken, a different port: ``MultiplayerHost``
rebinds to the next free port and advertises the *actual* bound
port. Clients find it primarily by authenticated TCP probes of
known endpoints: the handoff metadata names the successor's
address as seen by the old host (VPN addresses are stable), and
the successor binds the original port or the next free one, so
probing that address across the rebind range finds it. UDP
broadcast discovery on the same numeric port is the fallback when
the acting host's address is unknown. Probe replies are HMAC
proofs keyed by the pairing code and bound to the client's nonce +
lineage + epoch + TCP port, so a fake host cannot redirect
clients, and the highest epoch wins. Discovery is a hint only --
the TCP WELCOME host proof and signed STATE_SYNC still gate trust.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import socket
import time
import uuid
from typing import Any, Dict, Iterable, List, Optional, Tuple

from . import snapshot as SNAP

HANDOFF_KIND = "host_handoff"
DISCOVERY_KIND_QUERY = "pd_discover"
DISCOVERY_KIND_REPLY = "pd_host_here"

#: Default handoff bundle location, next to the client fallback.
HANDOFF_PATH = os.path.join("saves", "checkpoints",
                            "client_handoff.pdss")


def new_lineage_id() -> str:
    return uuid.uuid4().hex


def token_hash(token: str) -> str:
    """Hash a GM rejoin token for handoff/reservation seeding.

    The bundle and the promoted host only ever hold this hash; a
    returning GM proves the token itself over the authenticated
    connection and the host compares hashes."""
    return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()


def successor_order(team_ids: Iterable[str],
                    host_team_id: Optional[str] = None) -> List[str]:
    """Deterministic acting-host succession: claimed client clubs in
    sorted team-id order (mirrors the async league's sorted-gm_id
    acting-host rule), host's own club excluded."""
    return sorted({str(t) for t in team_ids
                   if t and str(t) != str(host_team_id or "")})


def make_handoff(*, lineage_id: str, host_epoch: int, host_name: str,
                 host_team_id: Optional[str], game_started: bool,
                 game_date: str, endpoint_port: int,
                 successors: List[str], full: bool,
                 successor_endpoint: Optional[Dict[str, Any]] = None,
                 reservations_hashed: Optional[Dict[str, str]] = None,
                 reservation_names: Optional[Dict[str, str]] = None,
                 ready_teams: Optional[List[str]] = None,
                 extra: Optional[Dict[str, Any]] = None,
                 secret=None) -> bytes:
    """Signed handoff envelope. ``full=False`` is metadata-only."""
    body: Dict[str, Any] = {
        "kind": HANDOFF_KIND,
        "lineage_id": str(lineage_id),
        "host_epoch": int(host_epoch),
        "host_name": str(host_name or ""),
        "host_team_id": str(host_team_id or ""),
        "game_started": bool(game_started),
        "game_date": str(game_date or ""),
        "endpoint_port": int(endpoint_port or 0),
        "successor_order": list(successors or []),
        # Where the successor will listen if it promotes (address
        # as seen by this host + preferred port). League members
        # only -- the bundle is signed and pairing-gated.
        "successor_endpoint": dict(successor_endpoint or {}),
        "full": bool(full),
        "issued_at": time.time(),
    }
    if full:
        body["reservations_hashed"] = dict(reservations_hashed or {})
        body["reservation_names"] = dict(reservation_names or {})
        body["ready_teams"] = list(ready_teams or [])
        body["extra"] = dict(extra or {})
    return SNAP.encode_signed_payload(body, secret=secret)


def decode_handoff(blob: bytes, secret=None) -> Dict[str, Any]:
    """Verify + decode a handoff bundle. Forged/unsigned/legacy
    bundles raise SNAP.SnapshotTrustError -- never accepted."""
    body = SNAP.decode_signed_payload(bytes(blob or b""), secret=secret)
    if body.get("kind") != HANDOFF_KIND:
        raise SNAP.SnapshotTrustError(
            "handoff bundle has the wrong kind; rejected")
    _epoch = body.get("host_epoch")
    if not isinstance(body.get("lineage_id"), str) \
            or not body.get("lineage_id") \
            or not isinstance(_epoch, int) or isinstance(_epoch, bool) \
            or _epoch < 1:
        # Epoch 0/negative/bool would promote into a stale incarnation
        # clients rightly refuse -- reject at decode, not at rejoin.
        raise SNAP.SnapshotTrustError(
            "handoff bundle is missing lineage/epoch; rejected")
    return body


def persist_handoff(path: str, blob: bytes) -> bool:
    """Atomically persist the newest verified bundle. Best-effort."""
    tmp = None
    try:
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        # Unique tmp + fsync: concurrent persists must not interleave
        # on one tmp name, and a crash must not leave a torn bundle
        # as the newest verified handoff.
        tmp = "%s.tmp.%d.%d" % (path, os.getpid(), time.time_ns())
        with open(tmp, "wb") as fh:
            fh.write(blob)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        return True
    except OSError:
        try:
            if tmp:
                os.remove(tmp)
        except Exception:
            pass
        return False


def load_handoff(path: str, secret=None) -> Optional[Dict[str, Any]]:
    """Load + verify a persisted bundle, or None if absent/forged."""
    try:
        with open(path, "rb") as fh:
            blob = fh.read()
    except OSError:
        return None
    try:
        return decode_handoff(blob, secret=secret)
    except SNAP.SnapshotError:
        return None


def promotion_plan(bundle: Optional[Dict[str, Any]],
                   promoted_team_id: str,
                   save_data: Optional[Dict[str, Any]] = None,
                   allow_belief_sim: bool = False,
                   known_lineage: str = "") -> Dict[str, Any]:
    """What a promoting client should restore, and what is missing.

    ``known_lineage``: the league's id as the old host gave it. The other
    clubs only follow a new host that answers under it.

    Returns epoch+1 for the new incarnation, whether the bundle was
    the full successor bundle, and a user-facing warning when it was
    not (async/reservation state may be stale)."""
    # PD-25 fog prep (flag default OFF): when the caller supplies
    # the state it would promote from, a fog-redacted view is
    # belief, not truth -- plan carries the guard verdict and the
    # warning; from_handoff refuses unless allow_belief_sim.
    fog = {"ok": True, "belief_sim": False, "warning": ""}
    if save_data is not None:
        from . import fog_redact as _fr
        fog = _fr.promotion_guard(
            save_data, allow_belief_sim=allow_belief_sim)
    if not bundle:
        return {"lineage_id": known_lineage or new_lineage_id(),
                "host_epoch": 2,
                "fog_guard": fog,
                "full": False, "game_started": True,
                "reservations_hashed": {}, "reservation_names": {},
                "extra": {},
                "warning": ((fog["warning"] + " ") if fog["warning"] else "") + ("No signed handoff bundle was received "
                            "from the old host; promoting from the "
                            "last synced state only. Async-league "
                            "submissions since that sync may be "
                            "missing.")}
    full = bool(bundle.get("full"))
    return {
        "fog_guard": fog,
        "lineage_id": str(bundle.get("lineage_id") or known_lineage
                          or new_lineage_id()),
        "host_epoch": int(bundle.get("host_epoch") or 1) + 1,
        "full": full,
        "game_started": bool(bundle.get("game_started", True)),
        "reservations_hashed": dict(
            bundle.get("reservations_hashed") or {}),
        "reservation_names": dict(
            bundle.get("reservation_names") or {}),
        "extra": dict(bundle.get("extra") or {}),
        "warning": ((fog["warning"] + " ") if fog["warning"] else "")
        + ("" if full else
                    "You were not the designated successor, so your "
                    "handoff bundle is metadata-only; promoting "
                    "from the last synced state. Async-league "
                    "submissions since that sync may be missing."),
    }


# ---------------------------------------------------------------------------
# UDP discovery (authenticated replies; hint only, TCP still gates)
# ---------------------------------------------------------------------------

def _discovery_proof(secret, nonce: str, lineage_id: str,
                     epoch: int, tcp_port: int) -> str:
    key = secret if isinstance(secret, bytes) \
        else str(secret or "").encode("utf-8")
    msg = f"pd-discovery:{nonce}:{lineage_id}:{epoch}:{tcp_port}"
    return hmac.new(key, msg.encode("utf-8"),
                    hashlib.sha256).hexdigest()


def discovery_reply(query: Dict[str, Any], *, lineage_id: str,
                    host_epoch: int, tcp_port: int, host_name: str,
                    host_team_id: Optional[str], game_started: bool,
                    secret) -> Optional[bytes]:
    """Build a signed reply to a discovery query, or None to ignore.

    Queries for a different lineage are ignored (a client only ever
    follows its own league), and a query naming NO lineage is ignored
    too: the responder must not leak host/team identity or act as a
    proof oracle for unauthenticated scanners. The reply proof binds
    nonce+lineage+epoch+port to the pairing code."""
    if not isinstance(query, dict) \
            or query.get("kind") != DISCOVERY_KIND_QUERY:
        return None
    want = str(query.get("lineage_id") or "")
    if not want or want != lineage_id:
        return None
    nonce = str(query.get("nonce") or "")
    if not nonce:
        return None
    body = {
        "kind": DISCOVERY_KIND_REPLY,
        "lineage_id": lineage_id,
        "host_epoch": int(host_epoch),
        "tcp_port": int(tcp_port),
        "host_name": str(host_name or ""),
        "host_team_id": str(host_team_id or ""),
        "game_started": bool(game_started),
        "nonce": nonce,
        "proof": _discovery_proof(secret, nonce, lineage_id,
                                  int(host_epoch), int(tcp_port)),
    }
    return json.dumps(body, separators=(",", ":")).encode("utf-8")


def verify_discovery_reply(raw: bytes, *, nonce: str,
                           lineage_id: str, secret,
                           min_epoch: int = 0) -> Optional[Dict[str, Any]]:
    """Verify a discovery reply; None for forged/stale/wrong-league."""
    try:
        body = json.loads(bytes(raw).decode("utf-8"))
    except Exception:
        return None
    if not isinstance(body, dict) \
            or body.get("kind") != DISCOVERY_KIND_REPLY:
        return None
    if str(body.get("nonce") or "") != nonce:
        return None
    if lineage_id and str(body.get("lineage_id") or "") != lineage_id:
        return None
    try:
        epoch = int(body.get("host_epoch") or 0)
        tcp_port = int(body.get("tcp_port") or 0)
    except (TypeError, ValueError):
        return None
    if epoch < min_epoch or not (1 <= tcp_port <= 65535):
        return None
    expected = _discovery_proof(secret, nonce,
                                str(body.get("lineage_id") or ""),
                                epoch, tcp_port)
    if not hmac.compare_digest(str(body.get("proof") or ""), expected):
        return None
    body["host_epoch"] = epoch
    body["tcp_port"] = tcp_port
    return body


def discover_host(*, lineage_id: str, secret, udp_port: int,
                  candidates: Iterable[str] = (),
                  min_epoch: int = 0, timeout: float = 2.0,
                  broadcast: bool = True) -> Optional[Dict[str, Any]]:
    """Probe for the current host of ``lineage_id``.

    Sends the query by broadcast and unicast to ``candidates``
    (last known host address first), collects authenticated replies
    for ``timeout`` seconds, and returns the highest-epoch one with
    ``host`` set to the responder's address. None = no live host
    found (the successor may promote; others keep waiting)."""
    nonce = uuid.uuid4().hex
    query = json.dumps(
        {"kind": DISCOVERY_KIND_QUERY, "lineage_id": lineage_id,
         "nonce": nonce}, separators=(",", ":")).encode("utf-8")
    targets: List[Tuple[str, int]] = []
    seen = set()
    for addr in candidates or ():
        addr = str(addr or "").strip()
        if addr and addr not in seen:
            seen.add(addr)
            targets.append((addr, int(udp_port)))
    if broadcast:
        targets.append(("255.255.255.255", int(udp_port)))
        targets.append(("127.0.0.1", int(udp_port)))
    if not targets:
        return None
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        for target in targets:
            try:
                sock.sendto(query, target)
            except OSError:
                pass
        best: Optional[Dict[str, Any]] = None
        deadline = time.time() + max(0.05, float(timeout))
        while time.time() < deadline:
            sock.settimeout(max(0.01, deadline - time.time()))
            try:
                raw, addr = sock.recvfrom(65536)
            except (socket.timeout, OSError):
                break
            body = verify_discovery_reply(
                raw, nonce=nonce, lineage_id=lineage_id,
                secret=secret, min_epoch=min_epoch)
            if body is None:
                continue
            body = dict(body, host=addr[0])
            if best is None or body["host_epoch"] > best["host_epoch"]:
                best = body
        return best
    finally:
        try:
            sock.close()
        except OSError:
            pass


# ---------------------------------------------------------------------------
# TCP endpoint probes (primary discovery; works where UDP broadcast
# is filtered, which includes many VPN setups)
# ---------------------------------------------------------------------------

def probe_reply_body(query: Dict[str, Any], *, lineage_id: str,
                     host_epoch: int, tcp_port: int, host_name: str,
                     host_team_id: Optional[str], game_started: bool,
                     secret) -> Optional[Dict[str, Any]]:
    """DISCOVERY_REPLY payload for a TCP probe, or None to ignore."""
    raw = discovery_reply(query, lineage_id=lineage_id,
                          host_epoch=host_epoch, tcp_port=tcp_port,
                          host_name=host_name,
                          host_team_id=host_team_id,
                          game_started=game_started, secret=secret)
    if raw is None:
        return None
    body = json.loads(raw.decode("utf-8"))
    body["type"] = "discovery_reply"
    return body


def probe_endpoint(host: str, port: int, *, lineage_id: str, secret,
                   min_epoch: int = 0,
                   timeout: float = 1.0) -> Optional[Dict[str, Any]]:
    """Authenticated TCP probe of one endpoint. Returns the verified
    reply (with host/tcp_port) or None -- unreachable, wrong league,
    forged proof, and stale epoch all look the same: keep looking."""
    from . import protocol as P
    nonce = uuid.uuid4().hex
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(max(0.05, float(timeout)))
    try:
        sock.connect((host, int(port)))
        sock.sendall(P.encode_message(P.DISCOVERY_PROBE, 1, {
            "type": P.DISCOVERY_PROBE, "kind": DISCOVERY_KIND_QUERY,
            "nonce": nonce, "lineage_id": lineage_id}))
        reader = P.MessageReader()
        deadline = time.time() + max(0.05, float(timeout))
        while time.time() < deadline:
            data = sock.recv(65536)
            if not data:
                return None
            for msg in reader.feed(data):
                if msg.get("type") != P.DISCOVERY_REPLY:
                    return None
                raw = json.dumps(msg).encode("utf-8")
                body = verify_discovery_reply(
                    raw, nonce=nonce, lineage_id=lineage_id,
                    secret=secret, min_epoch=min_epoch)
                if body is None:
                    return None
                return dict(body, host=str(host))
        return None
    except Exception:
        return None
    finally:
        try:
            sock.close()
        except OSError:
            pass


def probe_endpoints(endpoints, *, lineage_id: str, secret,
                    min_epoch: int = 0, timeout: float = 1.0
                    ) -> Optional[Dict[str, Any]]:
    """Probe (host, port) endpoints in parallel; highest epoch wins."""
    endpoints = [(str(h), int(p)) for h, p in endpoints if h and p]
    if not endpoints:
        return None
    import threading
    results: List[Dict[str, Any]] = []
    lock = threading.Lock()

    def _one(ep):
        found = probe_endpoint(ep[0], ep[1], lineage_id=lineage_id,
                               secret=secret, min_epoch=min_epoch,
                               timeout=timeout)
        if found:
            with lock:
                results.append(found)

    threads = [threading.Thread(target=_one, args=(ep,), daemon=True)
               for ep in endpoints]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout + 1.0)
    if not results:
        return None
    return max(results, key=lambda r: r["host_epoch"])
