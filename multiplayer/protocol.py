# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Wire protocol for Puck Dynasty multiplayer (Phase 1).

Framing: every message on the wire is::

    +------------------+-------------------------+
    | 4-byte BE length | pickle payload (length) |
    +------------------+-------------------------+

The unpickled payload is always a dict with at least::

    {"type": <MSG_* constant>, "seq": <int>, "ts": <float>}

``seq`` is a per-connection monotonically increasing number assigned
by the sender. ``ts`` is time.time() at send.

Message types
-------------
Handshake / lobby:
    HELLO          client -> host   {name, version, app_version,
                                    build_commit}  (PD-29 build pin)
    WELCOME        host -> client   {session_id, game_date, teams_taken,
                                    your_team, app_version, build_commit}
    CLAIM_TEAM     client -> host   {team_id}
    TEAM_CLAIMED   host -> all      {team_id, manager_name}
    LOBBY_STATE    host -> all      {managers: [{name, team_id}], can_start}
    START_GAME     host -> all      {} (+ STATE_SYNC follows)

Gameplay:
    ACTION         client -> host   {action, params}
    ACTION_ACK     host -> client   {action, result}
    ACTION_REJECT  host -> client   {action, reason}
    REQUEST_STATE  client -> host   {}
    STATE_SYNC     host -> client   {save_bytes, game_date, label}
    CONTINUE_DAY   host -> all      {game_date}      (day was advanced;
                                                     STATE_SYNC follows)
    CHECKPOINT_NOTICE host -> all   {label, game_date}

Utility:
    CHAT           either -> all    {from, text}      (Phase 2 UI)
    PING           either -> either {}
    PONG           either -> either {}
    ERROR          host -> client   {message}
    GOODBYE        either -> either {reason}

Design notes (from the SI playbook):
* Full-state sync, not deltas. The save blob is a few MB; on a LAN
  that is milliseconds. Deltas are a Phase-2 optimisation and a
  Phase-1 bug farm.
* Pickle is used because the game's own save format is pickle, but frames
  are decoded with a restricted unpickler that only allows plain data
  types (dict/list/str/int/float/bool/bytes/None) -- a malicious peer
  cannot execute code via the wire protocol. Do NOT expose the host port
  to the open internet regardless.
* STATE_SYNC ``save_bytes`` is a signed data-only snapshot envelope
  (multiplayer/snapshot.py), NOT pickle: a fake host cannot execute
  code on a joining client. Unsigned envelopes and legacy pickle
  snapshots are rejected outright -- no trusted-host override.
  Hosts generate a pairing code by default when no join secret is
  configured, so the signature key always exists.
* HOST_HANDOFF carries the signed acting-host bundle
  (multiplayer/acting_host.py): lineage/epoch/successor metadata
  for everyone, full async/reservation state only for the
  designated successor, so host process death is survivable.
* ACTION messages carry *intent* ("sign free agent X to 2yr deal"),
  never mutated state. The host is the only writer of truth.
"""

from __future__ import annotations

import io
import json
import os
import pickle
import struct
import sys
import time
import uuid
from typing import Any, Dict, Iterator, List, Optional

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

HEADER_FMT = ">I"
HEADER_SIZE = struct.calcsize(HEADER_FMT)

#: Refuse any single message larger than this (corrupt-stream guard).
#: The largest legitimate frame is a STATE_SYNC carrying the gzipped
#: save blob -- "a few MB" (see design notes above). 64 MB leaves
#: >10x headroom for late-game saves while bounding how much a corrupt
#: or hostile stream can make a peer buffer before rejection.
MAX_MESSAGE_SIZE = 64 * 1024 * 1024  # 64 MB

# Message types: handshake / lobby
HELLO = "hello"
WELCOME = "welcome"
CLAIM_TEAM = "claim_team"
TEAM_CLAIMED = "team_claimed"
LOBBY_STATE = "lobby_state"
START_GAME = "start_game"

# Message types: gameplay
ACTION = "action"
ACTION_ACK = "action_ack"
ACTION_REJECT = "action_reject"
REQUEST_STATE = "request_state"
STATE_SYNC = "state_sync"
CONTINUE_DAY = "continue_day"
CHECKPOINT_NOTICE = "checkpoint_notice"

# Message types: EHM-style advance sync (all human managers ready up).
# Every active manager -- host included -- marks themselves ready for the
# day to advance; the host advances only when everyone is ready.
READY = "ready"                    # client -> host   {} (done for today)
UNREADY = "unready"                # client -> host   {} (rescind readiness)
ADVANCE_STATUS = "advance_status"  # host -> all      {ready, waiting,
                                   #  ready_count, needed_count, host_ready}

# Message types: human-to-human trade negotiation.
TRADE_OFFER = "trade_offer"        # host -> client   {offer_id, from_team,
                                   #  from_manager, offer: {...}}
TRADE_RESPONSE = "trade_response"  # client -> host   {offer_id,
                                   #  decision: accept|reject}

# Message types: NTC/NMC waiver prompts for a client's player.
# Mirrors the single-player askyesnocancel: the client answers "ask" (ask
# the player to waive), "remove" (pull him from the offer) or "cancel".
NTC_WAIVER_REQUEST = "ntc_waiver_request"  # host -> client {waiver_id,
                                           #  player_id, player_name,
                                           #  clause, dest_team,
                                           #  context: trade|waivers}
NTC_WAIVER_ANSWER = "ntc_waiver_answer"    # client -> host {waiver_id,
                                          #  player_id, choice:
                                          #  ask|remove|cancel}

# Message types: entry-draft pick clock for a client's team.
DRAFT_CLOCK = "draft_clock"        # host -> client   {clock_id, team_id,
                                   #  overall, round_num, prospects:
                                   #  [{id, name, pos, ranking}]}

# Message types: live draft-pick notification for spectators.
DRAFT_UPDATE = "draft_update"    # host -> all    {draft: "entry"|"fantasy",
                                 #  overall, round_num, team_id,
                                 #  player_name}

# Message types: fantasy-draft pick clock for a client's team.
FANTASY_DRAFT_CLOCK = "fantasy_draft_clock"  # host -> client {clock_id,
                                   #  team_id, overall, round_num,
                                   #  available_ids: [id], shortlist:
                                   #  [{id, name, pos, ovr}]}

# Deferred rejoin-token presentation: when a join secret is configured
# the client withholds its rejoin token from HELLO (a fake host must not
# harvest the credential that reclaims a reserved club) and sends it
# only after verifying the host's WELCOME proof.
REJOIN_TOKEN = "rejoin_token"    # client -> host   {rejoin_token}

# Acting-host handoff: signed PDSS envelope (acting_host.py) with
# lineage/epoch/successor order; full state only for the successor.
HOST_HANDOFF = "host_handoff"    # host -> client   {envelope: bytes}

# Authenticated endpoint discovery over TCP (primary; UDP broadcast
# in acting_host is the fallback when the acting host's address is
# unknown). Probe carries no credential; the reply is an HMAC proof.
DISCOVERY_PROBE = "discovery_probe"  # client -> host {nonce, lineage_id}
DISCOVERY_REPLY = "discovery_reply"  # host -> client {proof, epoch...}

# Message types: async (play-by-mail) league submissions. The payload
# rides inside a signed data-only PDSS envelope (multiplayer/snapshot.py,
# HMAC with the join secret when one is configured) in the ``envelope``
# field -- the frame itself only carries bytes. The host is the only
# authority: it stamps the submitting team from the peer session, never
# from the envelope. Capability "async-1" is advertised in HELLO/WELCOME
# so old builds are warned instead of silently dropping submissions.
ASYNC_SUBMIT = "async_submit"  # client -> host {envelope: bytes}
ASYNC_ACK = "async_ack"        # host -> client {envelope: bytes}
ASYNC_STATE = "async_state"    # host -> client {envelope: bytes}
ASYNC_DIGEST = "async_digest"  # host -> all    {envelope: bytes}

# Spectator PBP/event stream (multiplayer/spectator.py): signed PDSS
# envelope batches host -> all; subscribe carries the last feed_seq
# applied so a reconnecting spectator replays what it missed (or gets
# a signed spectator_gap and resyncs via REQUEST_STATE -- no softlock).
SPECTATOR_EVENT = "spectator_event"        # host -> all {envelope: bytes}
SPECTATOR_SUBSCRIBE = "spectator_subscribe"  # client -> host {since_seq}

#: Capability flags exchanged in HELLO/WELCOME.
CAP_SNAPSHOT = "pd-snapshot-1"
CAP_ASYNC = "async-1"
CAP_ACTING_HOST = "acting-host-1"
CAP_SPECTATOR = "spectator-1"
CAPABILITIES = [CAP_SNAPSHOT, CAP_ASYNC, CAP_ACTING_HOST, CAP_SPECTATOR]

# Message types: utility
CHAT = "chat"
PING = "ping"
PONG = "pong"
ERROR = "error"
GOODBYE = "goodbye"

ALL_TYPES = {
    HELLO, WELCOME, CLAIM_TEAM, TEAM_CLAIMED, LOBBY_STATE, START_GAME,
    ACTION, ACTION_ACK, ACTION_REJECT, REQUEST_STATE, STATE_SYNC,
    CONTINUE_DAY, CHECKPOINT_NOTICE,
    READY, UNREADY, ADVANCE_STATUS,
    TRADE_OFFER, TRADE_RESPONSE,
    NTC_WAIVER_REQUEST, NTC_WAIVER_ANSWER,
    DRAFT_CLOCK,
    FANTASY_DRAFT_CLOCK,
    DRAFT_UPDATE,
    REJOIN_TOKEN, HOST_HANDOFF, DISCOVERY_PROBE, DISCOVERY_REPLY,
    ASYNC_SUBMIT, ASYNC_ACK, ASYNC_STATE, ASYNC_DIGEST,
    SPECTATOR_EVENT, SPECTATOR_SUBSCRIBE,
    CHAT, PING, PONG, ERROR, GOODBYE,
}

# Phase-1 supported ACTION names (intent strings the host knows how to apply).
# Anything else -> ACTION_REJECT "unsupported_action".
SUPPORTED_ACTIONS = {
    "set_lines",        # params: {team_id, lines: {...}}
    "set_tactics",      # params: {team_id, tactics: {...}}
    "set_captaincy",    # params: {team_id, captain_id, alt_ids: [...]}
    "set_jersey",       # params: {team_id, player_id, number}
    "set_weekly_practice",  # params: {team_id, focus, intensity, bag_skate}
    "set_trade_block",  # params: {team_id, player_ids: [...]}
    # Morale / coaching-room actions (Phase 2): mutate the canonical room
    # state on the host; every manager sees the effects via STATE_SYNC.
    "advise_coach",     # params: {team_id, advice_type, target_player_id?}
    "unfeature_player", # params: {team_id, player_id}
    "team_event",       # params: {team_id, event: bag_skate|inspiring_speech|great_practice}
    "set_line_control", # params: {team_id, holder: coach|gm, approach?: discuss|seize}
    "declare_rivalry",  # params: {team_id, target_team, target_kind: team|coach}
    "renounce_rivalry", # params: {team_id, target_team, target_kind: team|coach}
    # Roster management (Phase 2): the client's daily GM verbs, applied to
    # the host's canonical state with the same validation the host's own
    # windows use.
    "sign_free_agent",  # params: {team_id, player_id, salary, years}
    "release_player",   # params: {team_id, player_id}
    "send_to_minors",   # params: {team_id, player_id}; NMC consent is
                       # host-side (NTC_WAIVER_REQUEST, context="waivers")
    "call_up",          # params: {team_id, player_id}
    "claim_waivers",    # params: {team_id, player_id}
    "place_on_waivers", # params: {team_id, player_id} -- expose to the wire
                        # (2-day window, claimed at noon in priority order)
    "buyout_player",    # params: {team_id, player_id, message_id?,
                       #          buyout?: bool} -- message shape is the
                       #          one-shot inbox card (False = Keep)
    "extend_contract",  # params: {team_id, player_id, salary, years,
                        #          clause?: none|ntc|nmc|mntc, clause_teams?: int}
    "propose_trade",    # params: {team_id, partner_team_id, offer: {...}}
    # Staff / scouting / practice / room (Phase 2).
    "hire_staff",       # params: {team_id, staff_id, role, salary, years, assignment: nhl|ahl}
    "fire_staff",       # params: {team_id, staff_id}
    "assign_scout",     # params: {team_id, scout_id, region} or
                        #   {scout_id, player_id} or {player_id, cancel}
    "set_practice",     # params: {team_id, focus, intensity}
    "start_practice_plan",  # params: {team_id, player_id, practice_type,
                           #          intensity, total_sessions}
    "offer_sheet",        # params: {team_id, player_id, aav, years}
    "request_save",       # params: {team_id} -- client asks host to save
    "practice_session", # params: {team_id, player_id, practice_type, intensity, duration, trainer_quality}
    "team_talk",        # params: {team_id, tone, situation, speaker?} or
                       #          {option, message_id, opt_index} bundle
    "press_conference", # params: {team_id, stance, topic?} or
                       #          {answers, message_id, q_index, ans_index}
    "draft_pick",       # params: {team_id, clock_id, player_id} (entry draft)
    "return_to_junior", # params: {team_id, player_id}
    "injured_reserve",  # params: {team_id, player_id, move: IR|LTIR|activate}
    "fantasy_draft_pick",  # params: {team_id, clock_id, player_id}
    "answer_ai_offer",  # params: {team_id, negotiation_id,
                        #          decision: accept|decline} -- AI's inbox offer
    # July offseason decisions (host-authoritative; each human club's
    # inbox carries its own message; the host marks it done so the sync
    # retires the buttons -- no silent RFA-rights loss for clients).
    "rfa_qualify",        # params: {team_id, message_id, player_id,
                          #          qualify: bool}
    "staff_renew",        # params: {team_id, message_id, staff_id,
                          #          years: 1|2|3|null}
    "offer_sheet_match",  # params: {team_id, message_id, match: bool}
    "offer_sheet_trade_alt",  # params: {team_id, message_id, accept: bool}
    "arbitration_walkaway",   # params: {team_id, message_id, walk_away: bool}
    "fallout_answer",         # params: {team_id, message_id, choice}
    "media_fine_answer",      # params: {team_id, message_id,
                              #          choice: appeal|accept}
    # Manager-hub decisions (host-authoritative; team-scoped effects).
    "set_offseason_program",  # params: {team_id, player_id, focus,
                              #          intensity} or {player_id, clear}
    "set_season_goal",  # params: {team_id, player_id, type, target}
                        # or {player_id, clear: true}
    "coach_checkin",    # params: {team_id, fields: {...}}
    "emergency_fill",   # params: {team_id} -- summon league fill-ins
    "owner_meeting",    # params: {team_id} -- patience request + morale
}


# ---------------------------------------------------------------------------
# Encoding
# ---------------------------------------------------------------------------

class ProtocolError(Exception):
    """Raised when a byte stream violates the wire protocol."""


class _SafeUnpickler(pickle.Unpickler):
    """Unpickler restricted to plain protocol data types.

    ``pickle.loads`` on network bytes is remote code execution: a malicious
    peer can run arbitrary Python while the payload decodes. The protocol
    only ever carries plain data (dicts, lists, strings, numbers, bytes,
    booleans, None), so every class lookup outside that allowlist is
    rejected. The wire format is unchanged -- safe peers interoperate.
    """

    _SAFE = frozenset({
        ("builtins", "dict"), ("builtins", "list"), ("builtins", "tuple"),
        ("builtins", "set"), ("builtins", "frozenset"),
        ("builtins", "str"), ("builtins", "int"), ("builtins", "float"),
        ("builtins", "bool"), ("builtins", "bytes"), ("builtins", "bytearray"),
        ("builtins", "complex"),
    })

    def find_class(self, module: str, name: str):
        if (module, name) in self._SAFE:
            return super().find_class(module, name)
        raise pickle.UnpicklingError(
            f"blocked unpickle of {module}.{name}: "
            f"not a protocol data type")


def _safe_loads(blob: bytes) -> Any:
    """Decode a protocol frame without allowing code execution."""
    return _SafeUnpickler(io.BytesIO(blob)).load()


def encode_message(msg_type: str, seq: int, payload: Optional[Dict[str, Any]] = None) -> bytes:
    """Serialize one message to length-prefixed bytes ready for send()."""
    if msg_type not in ALL_TYPES:
        raise ProtocolError(f"unknown message type: {msg_type!r}")
    body = {"type": msg_type, "seq": seq, "ts": time.time()}
    if payload:
        # The frame header is the sender's: a payload can't rename it.
        if payload.get("type", msg_type) != msg_type \
                or payload.get("seq", seq) != seq:
            raise ProtocolError(
                f"{msg_type} payload carries its own type or seq")
        body.update(payload)
    blob = pickle.dumps(body, protocol=pickle.HIGHEST_PROTOCOL)
    if len(blob) > MAX_MESSAGE_SIZE:
        raise ProtocolError(f"message too large: {len(blob)} bytes")
    return struct.pack(HEADER_FMT, len(blob)) + blob


class MessageReader:
    """Incremental decoder for the length-prefixed stream.

    TCP gives you arbitrary chunks; feed() whatever arrives and
    iterate the generator for each complete message decoded::

        reader = MessageReader()
        for msg in reader.feed(sock.recv(65536)):
            handle(msg)
    """

    def __init__(self) -> None:
        self._buf = bytearray()
        # Read offset into _buf. Consuming a frame advances the offset
        # instead of deleting from the front of the bytearray (which
        # memmoves the whole remainder per frame -- quadratic when a
        # multi-MB STATE_SYNC arrives in many small recv chunks with
        # further frames queued behind it). The consumed prefix is
        # dropped in bulk by _compact().
        self._off = 0

    def _compact(self) -> None:
        if not self._off:
            return
        if self._off >= len(self._buf):
            self._buf.clear()
            self._off = 0
        elif self._off >= 65536:
            del self._buf[:self._off]
            self._off = 0

    def feed(self, data: bytes) -> Iterator[Dict[str, Any]]:
        if data:
            self._buf.extend(data)
        while True:
            available = len(self._buf) - self._off
            if available < HEADER_SIZE:
                self._compact()
                return
            (length,) = struct.unpack_from(HEADER_FMT, self._buf, self._off)
            if length > MAX_MESSAGE_SIZE:
                raise ProtocolError(f"frame too large: {length} bytes")
            if available < HEADER_SIZE + length:
                self._compact()
                return  # wait for more bytes
            start = self._off + HEADER_SIZE
            blob = bytes(self._buf[start:start + length])
            # Advance past the frame BEFORE yielding, so the buffer
            # state stays consistent even if the caller stops
            # iterating this generator mid-feed.
            self._off = start + length
            try:
                msg = _safe_loads(blob)
            except Exception as exc:  # corrupt frame -> drop connection
                raise ProtocolError(f"unpicklable frame: {exc}") from exc
            if not isinstance(msg, dict) or "type" not in msg:
                raise ProtocolError("malformed message: not a protocol dict")
            yield msg

    def reset(self) -> None:
        self._buf.clear()
        self._off = 0


# ---------------------------------------------------------------------------
# PD-29 build pin: app version + commit SHA exchanged in HELLO/WELCOME.
# A league only runs when every peer is on the exact same build -- a
# version or commit mismatch is refused at the handshake with plain
# instructions, instead of desyncing a career days later. Release
# builds carry a real SHA (spec stamps BUILD from $GITHUB_SHA /
# $PD_BUILD_COMMIT; update payloads stamp BUILD/BUILD.json). Source
# runs carry the "dev" placeholder on both sides and stay joinable;
# a pinned build refuses an unpinned/old peer and vice versa.
# ---------------------------------------------------------------------------

_UNPINNED = {"", "dev", "unknown"}


def normalize_build_identity(identity=None) -> Dict[str, str]:
    """Coerce a dict / None into {app_version, build_commit} strings."""
    identity = identity if isinstance(identity, dict) else {}
    return {
        "app_version": str(identity.get("app_version") or "").strip(),
        "build_commit": str(
            identity.get("build_commit") or "").strip().lower(),
    }


def _read_stamp(path) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read().strip()


def local_build_identity(roots=None) -> Dict[str, str]:
    """This build's {app_version, build_commit} from VERSION + BUILD /
    BUILD.json beside the code, in the frozen bundle (_MEIPASS), beside
    the exe, or in the cwd (each also checked one level up, where the
    updater stamps them at the install root). Never guessed: missing
    stamps yield "" / "dev", which the pin treats as unpinned."""
    if roots is None:
        roots = [getattr(sys, "_MEIPASS", ""),
                 os.path.dirname(os.path.dirname(
                     os.path.abspath(__file__))),
                 os.path.dirname(os.path.abspath(
                     sys.executable or "")),
                 os.getcwd()]
    version = ""
    commit = ""
    for root in roots:
        if not root:
            continue
        for base in (root, os.path.join(root, "..")):
            if not version:
                try:
                    version = _read_stamp(os.path.join(base, "VERSION"))
                except OSError:
                    pass
            candidates = []
            try:
                candidates.append(_read_stamp(os.path.join(base, "BUILD")))
            except OSError:
                pass
            try:
                with open(os.path.join(base, "BUILD.json")) as f:
                    candidates.append(str(
                        json.load(f).get("commit") or "").strip())
            except (OSError, ValueError, AttributeError):
                pass
            for cand in candidates:
                if cand.lower() not in _UNPINNED:
                    commit = cand.lower()
                    break
                commit = commit or cand.lower()
            if version and commit not in _UNPINNED:
                return {"app_version": version, "build_commit": commit}
    return {"app_version": version, "build_commit": commit or "dev"}


def _short(commit: str) -> str:
    return commit[:12] if commit else "(none)"


def build_pin_mismatch(local, remote) -> Optional[str]:
    """None when the two build identities may play together, else a
    plain-English reason naming both builds. Symmetric: host checks
    the client's HELLO, client checks the host's WELCOME."""
    local = normalize_build_identity(local)
    remote = normalize_build_identity(remote)
    lv, rv = local["app_version"], remote["app_version"]
    if lv != rv:
        return (f"version mismatch: this build is "
                f"{lv or '(unknown)'}, the other build is "
                f"{rv or '(unknown - old build)'}. Everyone in the "
                f"league must run the exact same Puck Dynasty build; "
                f"update to the host's build and reconnect. "
                f"No team was claimed.")
    lc, rc = local["build_commit"], remote["build_commit"]
    l_real, r_real = lc not in _UNPINNED, rc not in _UNPINNED
    if l_real and r_real:
        # A short SHA and its full form are the same build.
        if lc != rc and not (min(len(lc), len(rc)) >= 7
                             and (lc.startswith(rc)
                                  or rc.startswith(lc))):
            return (f"build mismatch: both builds say version "
                    f"{lv or '(unknown)'} but they are different "
                    f"builds ({_short(lc)} here, {_short(rc)} there). "
                    f"Everyone in the league must run the exact same "
                    f"Puck Dynasty build; update to the host's build "
                    f"and reconnect. No team was claimed.")
    elif l_real != r_real:
        return (f"build mismatch: one side is a pinned release build "
                f"({_short(lc if l_real else rc)}) and the other is "
                f"an unpinned/old build with no build stamp. Everyone "
                f"in the league must run the exact same Puck Dynasty "
                f"build; update to the host's build and reconnect. "
                f"No team was claimed.")
    return None


# ---------------------------------------------------------------------------
# Message constructors (keeps call sites honest about required fields)
# ---------------------------------------------------------------------------

def hello(name: str, version: int,
          rejoin_token: str = "",
          auth_nonce: str = "",
          client_proof: str = "",
          known_lineage_id: str = "",
          known_host_epoch: int = 0,
          build_identity: Optional[Dict[str, str]] = None
          ) -> Dict[str, Any]:
    """HELLO payload. ``rejoin_token`` is the client's stable identity
    (persisted locally across sessions); a host that remembers it
    restores the client's team claim instead of requiring a re-claim.
    With a join secret configured the token is withheld here and sent
    via REJOIN_TOKEN after the host's WELCOME proof verifies;
    ``auth_nonce``/``client_proof`` carry the join-secret handshake."""
    _ident = normalize_build_identity(
        build_identity if build_identity is not None
        else local_build_identity())
    return {"type": HELLO, "name": name, "version": version,
            "app_version": _ident["app_version"],
            "build_commit": _ident["build_commit"],
            "rejoin_token": rejoin_token or "",
            "auth_nonce": auth_nonce or "",
            "client_proof": client_proof or "",
            # Acting-host split-brain guard: the newest host
            # incarnation this client has seen for its league.
            "known_lineage_id": known_lineage_id or "",
            "known_host_epoch": int(known_host_epoch or 0),
            "snapshot_formats": ["pd-snapshot-1"],
            "capabilities": list(CAPABILITIES)}


def welcome(session_id: str, game_date: str, teams_taken: Dict[str, str],
            teams: Optional[List[Dict[str, str]]] = None,
            host_proof: str = "",
            lineage_id: str = "", host_epoch: int = 1,
            host_team_id: str = "", game_started: bool = False,
            endpoint_port: int = 0,
            successor_order: Optional[List[str]] = None,
            build_identity: Optional[Dict[str, str]] = None,
            assigned_name: str = ""
            ) -> Dict[str, Any]:
    """WELCOME payload. ``teams`` is the full claimable roster
    (additive optional field -- older hosts simply omit it).
    ``host_proof`` proves join-secret knowledge to the client.
    Lineage/epoch identify this host incarnation (acting-host
    recovery); clients refuse a lower epoch than one already seen."""
    _ident = normalize_build_identity(
        build_identity if build_identity is not None
        else local_build_identity())
    return {"type": WELCOME, "session_id": session_id,
            "app_version": _ident["app_version"],
            "build_commit": _ident["build_commit"],
            "game_date": game_date, "teams_taken": teams_taken,
            "teams": teams or [], "host_proof": host_proof or "",
            "lineage_id": lineage_id or "",
            "host_epoch": int(host_epoch or 1),
            "host_team_id": host_team_id or "",
            "game_started": bool(game_started),
            "endpoint_port": int(endpoint_port or 0),
            "successor_order": list(successor_order or []),
            # The display name the host gave this peer (duplicates get
            # " (2)"); additive, older clients ignore it.
            "assigned_name": str(assigned_name or ""),
            "capabilities": list(CAPABILITIES)}


# ---------------------------------------------------------------------------
# Join-secret proofs (host authentication)
# ---------------------------------------------------------------------------

def _proof(secret, message: str) -> str:
    import hashlib
    import hmac as _hmac
    key = secret if isinstance(secret, bytes) \
        else str(secret).encode("utf-8")
    return _hmac.new(key, message.encode("utf-8"),
                     hashlib.sha256).hexdigest()


def client_proof(secret, nonce: str, name: str) -> str:
    """Client -> host proof of join-secret knowledge (in HELLO)."""
    return _proof(secret, f"pd-hello:{nonce}:{name}")


def host_proof(secret, nonce: str, session_id: str) -> str:
    """Host -> client proof of join-secret knowledge (in WELCOME),
    bound to the client's nonce and the assigned session id."""
    return _proof(secret, f"pd-welcome:{nonce}:{session_id}")


def proof_matches(secret, expected: str, presented) -> bool:
    import hmac as _hmac
    return bool(presented) and _hmac.compare_digest(
        str(presented), expected)


def claim_team(team_id: str) -> Dict[str, Any]:
    return {"type": CLAIM_TEAM, "team_id": team_id}


def team_claimed(team_id: str, manager_name: str) -> Dict[str, Any]:
    return {"type": TEAM_CLAIMED, "team_id": team_id, "manager_name": manager_name}


def lobby_state(managers: List[Dict[str, str]],
                successor_order: Optional[List[str]] = None,
                lineage_id: str = "",
                host_epoch: int = 1) -> Dict[str, Any]:
    return {"type": LOBBY_STATE, "managers": managers,
            "successor_order": list(successor_order or []),
            "lineage_id": lineage_id or "",
            "host_epoch": int(host_epoch or 1)}


def action(action_name: str, params: Dict[str, Any],
           action_id: str = "") -> Dict[str, Any]:
    """``action_id`` names one decision: sent again with the same one, it
    is answered again and not done again."""
    return {"type": ACTION, "action": action_name, "params": params,
            "action_id": action_id or uuid.uuid4().hex}


def state_sync(save_bytes: bytes, game_date: str, label: str,
               snapshot_format: str = "pd-snapshot-1",
               private: bytes = b"") -> Dict[str, Any]:
    """STATE_SYNC payload. ``save_bytes`` is a signed data-only
    snapshot envelope (multiplayer/snapshot.py). There is no legacy
    fallback format on the wire any more. ``private`` is a second signed
    envelope with what only this viewer may read: their club's inbox and scouting reports."""
    return {"type": STATE_SYNC, "save_bytes": save_bytes,
            "private": private,
            "game_date": game_date, "label": label,
            "snapshot_format": snapshot_format}


def continue_day(game_date: str) -> Dict[str, Any]:
    return {"type": CONTINUE_DAY, "game_date": game_date}


def checkpoint_notice(label: str, game_date: str) -> Dict[str, Any]:
    return {"type": CHECKPOINT_NOTICE, "label": label, "game_date": game_date}


def chat_msg(from_name: str, text: str) -> Dict[str, Any]:
    return {"type": CHAT, "from": from_name, "text": text}


def advance_status(ready: List[str], waiting: List[str],
                   host_ready: bool, all_ready: bool = False,
                   day_paused: bool = False,
                   next_phase: str = "") -> Dict[str, Any]:
    """ADVANCE_STATUS payload: who has readied for the day's advance.

    day_paused/next_phase (Slice C host-authoritative cancel): the
    host parked the advance at a checkpoint; ready votes stand and
    the host re-readying resumes it. Additive fields -- old clients
    ignore them.
    """
    return {"type": ADVANCE_STATUS, "ready": ready, "waiting": waiting,
            "ready_count": len(ready) + (1 if host_ready else 0),
            "needed_count": len(ready) + len(waiting) + 1,
            "host_ready": host_ready, "all_ready": all_ready,
            "day_paused": bool(day_paused),
            "next_phase": str(next_phase or "")[:120]}


def trade_offer_msg(offer_id: str, from_team: str, from_manager: str,
                    offer: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": TRADE_OFFER, "offer_id": offer_id,
            "from_team": from_team, "from_manager": from_manager,
            "offer": offer}


def ntc_waiver_request_msg(waiver_id: str, player_id: str, player_name: str,
                           clause: str, dest_team: str,
                           context: str) -> Dict[str, Any]:
    return {"type": NTC_WAIVER_REQUEST, "waiver_id": waiver_id,
            "player_id": player_id, "player_name": player_name,
            "clause": clause, "dest_team": dest_team, "context": context}


def draft_clock_msg(clock_id: str, team_id: str, overall: int,
                    round_num: int,
                    prospects: List[Dict[str, Any]],
                    board: List[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {"type": DRAFT_CLOCK, "clock_id": clock_id, "team_id": team_id,
            "overall": overall, "round_num": round_num,
            "prospects": prospects, "board": board or []}


def fantasy_draft_clock_msg(clock_id: str, team_id: str, overall: int,
                            round_num: int,
                            available_ids: List[str],
                            shortlist: List[Dict[str, Any]],
                            board: List[Dict[str, Any]] = None,
                            seconds: int = 60, epoch: int = 0
                            ) -> Dict[str, Any]:
    return {"type": FANTASY_DRAFT_CLOCK, "clock_id": clock_id,
            "team_id": team_id, "overall": overall, "round_num": round_num,
            "available_ids": available_ids, "shortlist": shortlist,
            "board": board or [], "seconds": seconds, "epoch": epoch}


def async_envelope_msg(msg_type: str, envelope: bytes) -> Dict[str, Any]:
    """Async-league frame: signed PDSS envelope bytes only."""
    if msg_type not in (ASYNC_SUBMIT, ASYNC_ACK, ASYNC_STATE,
                        ASYNC_DIGEST):
        raise ProtocolError(f"not an async message type: {msg_type!r}")
    return {"type": msg_type, "envelope": bytes(envelope)}


def spectator_event_msg(envelope: bytes) -> Dict[str, Any]:
    """SPECTATOR_EVENT frame: signed spectator batch/gap bytes only."""
    return {"type": SPECTATOR_EVENT, "envelope": bytes(envelope)}


def spectator_subscribe_msg(since_seq: int = 0) -> Dict[str, Any]:
    """SPECTATOR_SUBSCRIBE: 0 = live+latest, >0 = replay after seq,
    <0 = replay all buffered."""
    return {"type": SPECTATOR_SUBSCRIBE, "since_seq": int(since_seq)}


def host_handoff_msg(envelope: bytes) -> Dict[str, Any]:
    """HOST_HANDOFF frame: signed acting-host bundle bytes only."""
    return {"type": HOST_HANDOFF, "envelope": bytes(envelope)}


def error_msg(message: str) -> Dict[str, Any]:
    return {"type": ERROR, "message": message}
