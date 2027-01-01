# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Data-only snapshot format for STATE_SYNC (snapshot trust model).

Threat model
------------
Before this module, a STATE_SYNC carried ``gzip(pickle(save_data))`` and
the client fed those bytes to ``pickle.loads`` in the game layer.
Joining a fake/malicious host was therefore remote code execution, and
the client fallback file (``client_last_sync.hm``) persisted the same
payload for later promotion. The wire *frame* was already decoded with
a restricted unpickler (see protocol.py); the snapshot *inside* the
frame was the hole.

What the signature does NOT prove: the HMAC key is the league's pairing
code, which every member has. It keeps strangers out; it cannot tell the
host from another member. A member who means harm can sign a snapshot, a
handoff or a discovery answer as if he were the host. Play with people
you trust.

Format (``PDSS`` envelope)
--------------------------
::

    magic b"PDSS\\x01" | 4-byte BE header length | header JSON | payload

Header: ``{"format": "pd-snapshot", "version": 1,
"encoding": "json-graph+zlib", "hmac": <hex|null>}``.
Payload is zlib-compressed JSON encoding the save-data graph:

* plain JSON values (dict with str keys / list / str / int / float /
  bool / None) encode as themselves;
* everything else is a tagged node ``{"__pd__": <kind>, ...}``:
  non-str-key dicts, tuple/set/frozenset, bytes/bytearray,
  date/datetime/time/timedelta, Decimal, UUID, Fraction,
  OrderedDict/Counter/defaultdict/deque, Enum members, and instances
  of allowlisted game classes (state = ``__dict__``/``__slots__``).
* shared references / cycles among tagged nodes are preserved with
  ``ref`` ids. Sharing of *plain* dicts/lists is not preserved (they
  decode as equal copies; save data does not rely on their identity)
  and a cycle through plain containers is rejected at encode time.

Decoding never calls a constructor from the payload: game objects are
rebuilt with ``object.__new__`` + state assignment, enums by member
lookup, stdlib values by explicit parsers. A crafted payload can at
worst describe bogus game data -- it cannot execute code. Resource
caps (decompressed size, node count, depth) bound decompression /
graph bombs inside the 64 MB frame cap.

Host authentication (required, integrity)
-----------------------------------------
Every envelope accepted from the network MUST carry an HMAC-SHA256
over header+payload keyed by the league join secret / pairing code.
Unsigned envelopes, wrongly-signed envelopes, and signed envelopes
presented to a peer with no secret configured are ALL rejected --
there is no unsigned acceptance path. Hosts that are given no secret
generate a secure ephemeral pairing code by default (net_host), so
"no secret" is never a silent downgrade; clients must enter that
code (or a configured join secret / PUCK_MP_JOIN_SECRET).

Legacy pickle snapshots
-----------------------
Old hosts send ``gzip(pickle(...))``. Those are rejected outright on
the network -- the former trusted-host opt-in
(``allow_legacy_pickle`` / ``PUCK_MP_TRUST_LEGACY_HOST``) no longer
accepts anything; it only changes the rejection wording so the user
knows to update both builds. Local save files are untouched by all
of this: manual saves/checkpoints remain gzip-pickle, the host may
still decode its OWN provider bytes locally
(:func:`decode_snapshot_local`), and the client fallback file is
written from locally re-encoded bytes (see :func:`legacy_bytes`), so
promote-to-host / Load Game keep working.
"""

from __future__ import annotations

import base64
import collections
import datetime as _dt
import decimal
import fractions
import gzip
import hashlib
import hmac
import io
import json
import os
import pickle
import struct
import uuid
import zlib
from enum import Enum
from typing import Any, Dict, Optional

MAGIC = b"PDSS\x01"
FORMAT_NAME = "pd-snapshot"
FORMAT_VERSION = 1
ENCODING = "json-graph+zlib"

#: Caps bounding hostile payloads (frame cap is 64 MB compressed).
MAX_DECOMPRESSED = 256 * 1024 * 1024
MAX_NODES = 25_000_000
MAX_DEPTH = 128

#: zlib level for the envelope payload. Level 1: on a generated
#: league it measured 0.31s/3.67MB vs level 6 at 1.01s/2.31MB --
#: CPU-bound worker thread vs LAN milliseconds, so speed wins.
#: (Legacy gzip-pickle was 1.44MB; JSON keys repeat where pickle
#: memoizes. The size cost is the price of a data-only format.)
ZLIB_LEVEL = 1
#: gzip level for locally re-encoded legacy bytes (checkpoint/
#: fallback). Level 1 measured 0.11s/1.78MB vs level 6 at
#: 0.31s/1.45MB on a generated league; these bytes are produced
#: inside the snapshot-busy window / decoder thread, so CPU wins.
LEGACY_GZIP_LEVEL = 1

TAG = "__pd__"
_SCALARS = frozenset({str, int, float, bool})

#: Modules whose classes may appear as live objects in save data
#: (coach carousel Staff, CompletedTrade, EmailMessage, ...). Classes
#: must be defined in the module itself; UI/entry modules are excluded
#: on purpose (importing them has side effects). Extend this tuple --
#: never widen it to stdlib/OS modules -- if a new persisted object
#: type appears; encode/decode errors name the offending class.
ALLOWED_OBJECT_MODULES = frozenset({
    "game_classes",
    "trade_engine",
    "trade_negotiation",
    "dressing_room",
    "league_history",
    "narrative_ledger",
    "shot_charts",
    "manager_career",
})

#: Individual classes allowed from modules that are NOT allowlisted
#: wholesale. PlayerPotential is a plain dataclass of 14 int fields
#: (no __setstate__/__reduce__/__getattr__; its constructor only fills
#: random ints, and PDSS decode never calls it anyway). It rides in
#: player rows as ``potential_info`` (set lazily by pipeline_live's
#: weekly development), so legacy gzip-pickle saves contain it and the
#: restricted unpickler must accept exactly this class or every such
#: old save becomes unloadable. New saves serialize it to a plain
#: dict (save_load_system._serialize_player), so this entry is for
#: legacy decode / stray in-memory graphs, not the new format. The
#: rest of player_development_system (engine, training programs,
#: enums) stays rejected -- class-level, never module-level, here.
ALLOWED_OBJECT_CLASSES = frozenset({
    "player_development_system:PlayerPotential",
})

TRUSTED_HOST_WARNING = (
    "Legacy snapshot rejected: this host sent an old unsigned pickle "
    "snapshot, which is no longer accepted from the network (there "
    "is no trusted-host override). Ask the host to update Puck "
    "Dynasty to the same build as you, then reconnect with the "
    "league pairing code / join secret. No state was applied."
)

UNSIGNED_WARNING = (
    "Unsigned snapshot rejected: multiplayer state must be signed "
    "with the league pairing code / join secret. Enter the exact "
    "code the host shows in its lobby (hosts generate one by "
    "default) and reconnect. If the host has no pairing code, it "
    "runs an old build -- update both sides to the same build. "
    "No state was applied."
)

NO_SECRET_WARNING = (
    "Pairing code required: enter the league pairing code / join "
    "secret the host shows in its lobby, then reconnect. Hosts "
    "generate a pairing code by default, so a blank code can no "
    "longer join. No state was applied."
)


class SnapshotError(Exception):
    """Snapshot cannot be encoded/decoded safely."""


class SnapshotTrustError(SnapshotError):
    """Snapshot rejected on trust grounds (legacy pickle / bad HMAC)."""


def _secret_bytes(secret) -> Optional[bytes]:
    if secret is None:
        secret = os.environ.get("PUCK_MP_JOIN_SECRET") or None
    if not secret:
        return None
    if isinstance(secret, bytes):
        return secret
    return str(secret).encode("utf-8")


def is_envelope(blob: bytes) -> bool:
    return isinstance(blob, (bytes, bytearray)) \
        and bytes(blob[:len(MAGIC)]) == MAGIC


# ---------------------------------------------------------------------------
# Class allowlist
# ---------------------------------------------------------------------------

def _class_ref(cls) -> str:
    return f"{cls.__module__}:{cls.__qualname__}"


def _class_allowed(module: str, qualname: str) -> bool:
    if "<locals>" in qualname:
        return False
    return module in ALLOWED_OBJECT_MODULES \
        or f"{module}:{qualname}" in ALLOWED_OBJECT_CLASSES


def _check_encodable_class(cls) -> None:
    module = getattr(cls, "__module__", "")
    qualname = getattr(cls, "__qualname__", "")
    if not _class_allowed(module, qualname):
        raise SnapshotError(
            f"snapshot object type {_class_ref(cls)} is not in the "
            f"data-only allowlist (multiplayer.snapshot."
            f"ALLOWED_OBJECT_MODULES / ALLOWED_OBJECT_CLASSES); "
            f"refusing to send it as pickle")


_RESOLVED_CLASSES: Dict[str, Any] = {}


def _resolve_class(ref: str):
    """Resolve ``module:Qualname`` to an allowlisted class or raise."""
    hit = _RESOLVED_CLASSES.get(ref) if isinstance(ref, str) else None
    if hit is not None:
        return hit
    if not isinstance(ref, str) or ":" not in ref:
        raise SnapshotError(f"bad class reference: {ref!r}")
    module_name, qualname = ref.split(":", 1)
    if not _class_allowed(module_name, qualname):
        raise SnapshotTrustError(
            f"snapshot references disallowed class {ref!r}; rejected")
    import importlib
    module = importlib.import_module(module_name)
    obj: Any = module
    for part in qualname.split("."):
        obj = getattr(obj, part, None)
        if obj is None:
            raise SnapshotError(f"unknown snapshot class {ref!r}")
    if not isinstance(obj, type) or obj.__module__ != module_name \
            or obj.__qualname__ != qualname:
        raise SnapshotTrustError(
            f"snapshot class reference {ref!r} does not resolve to a "
            f"class defined in {module_name}; rejected")
    _RESOLVED_CLASSES[ref] = obj
    return obj


# ---------------------------------------------------------------------------
# Graph codec: encode
# ---------------------------------------------------------------------------

class _Encoder:
    def __init__(self):
        self._memo: Dict[int, int] = {}   # id(tagged node) -> ref id
        self._next_ref = 0
        self._active: set = set()          # plain containers on stack
        self.nodes = 0

    def encode(self, obj):
        return self._enc(obj, 0)

    def _ref_or_none(self, obj):
        ref = self._memo.get(id(obj))
        if ref is not None:
            return {TAG: "ref", "ref": ref}
        return None

    def _register(self, obj, node):
        self._next_ref += 1
        self._memo[id(obj)] = self._next_ref
        node["ref"] = self._next_ref
        return node

    def _enc(self, obj, depth):
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise SnapshotError("snapshot graph too large to encode")
        if depth > MAX_DEPTH:
            raise SnapshotError("snapshot graph nested too deeply")
        ty = type(obj)
        if obj is None or ty is bool or ty is int or ty is float \
                or ty is str:
            return obj
        if ty is dict:
            if id(obj) in self._active:
                raise SnapshotError(
                    "cycle through plain dict/list in save data; "
                    "cannot encode as data-only snapshot")
            self._active.add(id(obj))
            self.nodes += len(obj)
            try:
                if TAG not in obj and set(map(type, obj)) <= {str}:
                    # Scalars inlined: they are ~92% of save-graph
                    # nodes and a recursive call each dominated
                    # encode time on a generated league.
                    # Copy-on-write: a subtree with no tagged
                    # descendant is returned as-is (the JSON writer
                    # never mutates it) instead of building a second
                    # graph beside the save data -- same JSON bytes,
                    # one graph less of allocation/peak (beta9).
                    out = None
                    for k, v in obj.items():
                        if v is None or type(v) in _SCALARS:
                            nv = v
                        else:
                            nv = self._enc(v, depth + 1)
                        if nv is not v:
                            if out is None:
                                out = dict(obj)
                            out[k] = nv
                    return obj if out is None else out
                node = self._ref_or_none(obj)
                if node is not None:
                    return node
                node = self._register(obj, {TAG: "dict", "items": []})
                node["items"] = [[self._enc(k, depth + 1),
                                  self._enc(v, depth + 1)]
                                 for k, v in obj.items()]
                return node
            finally:
                self._active.discard(id(obj))
        if ty is list:
            if id(obj) in self._active:
                raise SnapshotError(
                    "cycle through plain dict/list in save data; "
                    "cannot encode as data-only snapshot")
            self._active.add(id(obj))
            self.nodes += len(obj)
            try:
                out = None
                for i, v in enumerate(obj):
                    if v is None or type(v) in _SCALARS:
                        nv = v
                    else:
                        nv = self._enc(v, depth + 1)
                    if nv is not v:
                        if out is None:
                            out = list(obj)
                        out[i] = nv
                return obj if out is None else out
            finally:
                self._active.discard(id(obj))
        # ---- tagged nodes (memoized: sharing/cycles preserved) ----
        node = self._ref_or_none(obj)
        if node is not None:
            return node
        if ty is tuple or ty is set or ty is frozenset:
            kind = ty.__name__
            node = self._register(obj, {TAG: kind, "items": []})
            node["items"] = [self._enc(v, depth + 1) for v in obj]
            return node
        if ty is bytes or ty is bytearray:
            return self._register(obj, {
                TAG: ty.__name__,
                "b64": base64.b64encode(bytes(obj)).decode("ascii")})
        if ty is _dt.datetime or ty is _dt.date or ty is _dt.time:
            return self._register(obj, {TAG: ty.__name__,
                                        "iso": obj.isoformat()})
        if ty is _dt.timedelta:
            return self._register(obj, {
                TAG: "timedelta", "days": obj.days,
                "seconds": obj.seconds,
                "microseconds": obj.microseconds})
        if ty is decimal.Decimal:
            return self._register(obj, {TAG: "Decimal", "str": str(obj)})
        if ty is uuid.UUID:
            return self._register(obj, {TAG: "UUID", "str": str(obj)})
        if ty is fractions.Fraction:
            return self._register(obj, {
                TAG: "Fraction", "num": obj.numerator,
                "den": obj.denominator})
        if ty is collections.OrderedDict or ty is collections.Counter:
            node = self._register(obj, {TAG: ty.__name__, "items": []})
            node["items"] = [[self._enc(k, depth + 1),
                              self._enc(v, depth + 1)]
                             for k, v in obj.items()]
            return node
        if ty is collections.defaultdict:
            factory = obj.default_factory
            if factory is None:
                factory_ref = None
            elif isinstance(factory, type) and factory in (
                    int, float, str, bool, list, dict, set):
                factory_ref = "builtins:" + factory.__name__
            elif factory is collections.Counter:
                factory_ref = "collections:Counter"
            elif isinstance(factory, type):
                _check_encodable_class(factory)
                factory_ref = _class_ref(factory)
            else:
                raise SnapshotError(
                    "defaultdict with non-class default_factory in "
                    "save data; cannot encode as data-only snapshot")
            node = self._register(obj, {TAG: "defaultdict",
                                        "factory": factory_ref,
                                        "items": []})
            node["items"] = [[self._enc(k, depth + 1),
                              self._enc(v, depth + 1)]
                             for k, v in obj.items()]
            return node
        if ty is collections.deque:
            node = self._register(obj, {TAG: "deque",
                                        "maxlen": obj.maxlen,
                                        "items": []})
            node["items"] = [self._enc(v, depth + 1) for v in obj]
            return node
        if isinstance(obj, Enum):
            _check_encodable_class(ty)
            return self._register(obj, {TAG: "enum",
                                        "cls": _class_ref(ty),
                                        "name": obj.name})
        if isinstance(obj, dict):
            # dict subclass other than the collections types above:
            # encode as plain mapping data (subclass identity lost).
            return self._enc(dict(obj), depth)
        if isinstance(obj, (list, tuple)):
            return self._enc(list(obj), depth)
        # ---- allowlisted game object: state only, no constructor ----
        _check_encodable_class(ty)
        node = self._register(obj, {TAG: "object",
                                    "cls": _class_ref(ty),
                                    "state": None, "slots": None})
        state = getattr(obj, "__dict__", None)
        node["state"] = self._enc(dict(state), depth + 1) \
            if isinstance(state, dict) else None
        slots = {}
        for klass in ty.__mro__:
            for name in getattr(klass, "__slots__", ()) or ():
                if name in ("__dict__", "__weakref__"):
                    continue
                if hasattr(obj, name):
                    slots[name] = self._enc(getattr(obj, name),
                                            depth + 1)
        node["slots"] = slots or None
        return node


# ---------------------------------------------------------------------------
# Graph codec: decode
# ---------------------------------------------------------------------------

_PLAIN_FACTORIES = {"builtins:" + t.__name__: t
                    for t in (int, float, str, bool, list, dict, set)}
_PLAIN_FACTORIES["collections:Counter"] = collections.Counter


class _Decoder:
    def __init__(self):
        self._refs: Dict[int, Any] = {}
        self.nodes = 0

    def decode(self, node):
        return self._dec(node, 0)

    def _register(self, node, obj):
        ref = node.get("ref")
        if isinstance(ref, int):
            self._refs[ref] = obj
        return obj

    def _dec(self, node, depth):
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise SnapshotError("snapshot graph too large; rejected")
        if depth > MAX_DEPTH:
            raise SnapshotError("snapshot graph nested too deeply; "
                                "rejected")
        ty = type(node)
        if node is None or ty is bool or ty is int or ty is float \
                or ty is str:
            return node
        if ty is list:
            self.nodes += len(node)
            # In place: the JSON graph is ours alone (fresh from
            # json.loads, discarded after decode), so rewriting
            # tagged children into it avoids a second full graph
            # beside it -- same values, ~half the decode peak.
            for i, v in enumerate(node):
                tv = type(v)
                if tv is dict or tv is list:
                    node[i] = self._dec(v, depth + 1)
            return node
        if ty is not dict:
            raise SnapshotError(f"bad snapshot node type {ty.__name__}")
        kind = node.get(TAG)
        if kind is None:
            self.nodes += len(node)
            for k, v in node.items():
                tv = type(v)
                if tv is dict or tv is list:
                    node[k] = self._dec(v, depth + 1)
            return node
        if kind == "ref":
            ref = node.get("ref")
            if ref not in self._refs:
                raise SnapshotError(f"dangling snapshot ref {ref!r}")
            return self._refs[ref]
        if kind == "dict" or kind == "OrderedDict" \
                or kind == "Counter" or kind == "defaultdict":
            if kind == "dict":
                out: Any = {}
            elif kind == "OrderedDict":
                out = collections.OrderedDict()
            elif kind == "Counter":
                out = collections.Counter()
            else:
                factory_ref = node.get("factory")
                if factory_ref is None:
                    factory = None
                elif factory_ref in _PLAIN_FACTORIES:
                    factory = _PLAIN_FACTORIES[factory_ref]
                else:
                    # Never resolve an arbitrary allowlisted class as a
                    # defaultdict factory: a later missing-key access
                    # would call its constructor with no arguments
                    # (e.g. the dressing-room UI view). Plain container
                    # factories are the only ones save data uses.
                    raise SnapshotTrustError(
                        f"snapshot defaultdict factory {factory_ref!r} "
                        f"is not a plain container factory; rejected")
                out = collections.defaultdict(factory)
            self._register(node, out)
            for pair in node.get("items") or []:
                key = self._dec(pair[0], depth + 1)
                out[key] = self._dec(pair[1], depth + 1)
            return out
        if kind == "tuple" or kind == "set" or kind == "frozenset" \
                or kind == "deque":
            items = [self._dec(v, depth + 1)
                     for v in node.get("items") or []]
            if kind == "tuple":
                out = tuple(items)
            elif kind == "set":
                out = set(items)
            elif kind == "frozenset":
                out = frozenset(items)
            else:
                out = collections.deque(items,
                                        maxlen=node.get("maxlen"))
            return self._register(node, out)
        if kind == "bytes" or kind == "bytearray":
            raw = base64.b64decode(node.get("b64") or "",
                                   validate=True)
            out = raw if kind == "bytes" else bytearray(raw)
            return self._register(node, out)
        if kind == "datetime":
            out = _dt.datetime.fromisoformat(node["iso"])
            return self._register(node, out)
        if kind == "date":
            out = _dt.date.fromisoformat(node["iso"])
            return self._register(node, out)
        if kind == "time":
            out = _dt.time.fromisoformat(node["iso"])
            return self._register(node, out)
        if kind == "timedelta":
            out = _dt.timedelta(days=node["days"],
                                seconds=node["seconds"],
                                microseconds=node["microseconds"])
            return self._register(node, out)
        if kind == "Decimal":
            return self._register(node, decimal.Decimal(node["str"]))
        if kind == "UUID":
            return self._register(node, uuid.UUID(node["str"]))
        if kind == "Fraction":
            return self._register(
                node, fractions.Fraction(node["num"], node["den"]))
        if kind == "enum":
            cls = _resolve_class(node.get("cls"))
            if not (isinstance(cls, type) and issubclass(cls, Enum)):
                raise SnapshotTrustError(
                    f"snapshot enum reference {node.get('cls')!r} is "
                    f"not an enum class; rejected")
            try:
                member = cls[node["name"]]
            except (KeyError, TypeError):
                raise SnapshotError(
                    f"unknown enum member {node.get('cls')}:"
                    f"{node.get('name')!r}")
            return self._register(node, member)
        if kind == "object":
            cls = _resolve_class(node.get("cls"))
            if issubclass(cls, Enum):
                raise SnapshotTrustError(
                    "enum encoded as object in snapshot; rejected")
            # No constructor call: allocate + assign state only. Any
            # __setstate__ backfill (e.g. Player) still runs later if
            # the game layer unpickles our locally re-encoded bytes.
            obj = object.__new__(cls)
            self._register(node, obj)
            state = node.get("state")
            if state is not None:
                decoded_state = self._dec(state, depth + 1)
                if not isinstance(decoded_state, dict):
                    raise SnapshotError("object state is not a dict")
                obj.__dict__.update(decoded_state)
            slots = node.get("slots")
            if slots:
                for name, value in slots.items():
                    if not isinstance(name, str) or (
                            name.startswith("__")
                            and name.endswith("__")):
                        raise SnapshotTrustError(
                            f"snapshot object slot {name!r} rejected")
                    object.__setattr__(
                        obj, name, self._dec(value, depth + 1))
            return obj
        raise SnapshotError(f"unknown snapshot node kind {kind!r}")


# ---------------------------------------------------------------------------
# Envelope
# ---------------------------------------------------------------------------

def encode_snapshot(save_data: Dict[str, Any], secret=None,
                    zlib_level: int = None) -> bytes:
    """Encode save data as a data-only PDSS envelope.

    Wire callers MUST pass a secret (hosts/clients always have one:
    configured join secret or the host-generated pairing code).
    Encoding without a secret still produces an envelope for local
    round-trips, but every network decoder rejects it unsigned --
    fail-closed at acceptance, never silently trusted."""
    if not isinstance(save_data, dict):
        raise SnapshotError("save data must be a dict")
    # Stream JSON -> zlib in bounded chunks, byte-identical to
    # json.dumps(_Encoder().encode(save_data), separators=(",", ":"),
    # ensure_ascii=False):
    #  * JSONEncoder.iterencode (the beta8 streamer) is the pure-
    #    Python encoder -- _one_shot=False never reaches the C
    #    encoder -- and dominated save CPU (profile: ~89% of encode).
    #    Chunk subtrees go through JSONEncoder.encode (C encoder).
    #  * Plain containers near the top / with a large child are
    #    emitted structurally (braces + per-child chunks) so no
    #    chunk string is ever league-sized; smaller subtrees are
    #    _enc-transformed and C-encoded whole. Traversal order is
    #    _enc's order, so ref ids and bytes are unchanged.
    from json.encoder import encode_basestring as _json_str
    _encoder = _Encoder()
    _comp = zlib.compressobj(
        ZLIB_LEVEL if zlib_level is None else zlib_level)
    _chunks = []
    _buf = []
    _buf_len = 0
    _dumps = json.JSONEncoder(separators=(",", ":"),
                              ensure_ascii=False).encode

    def _flush():
        nonlocal _buf_len
        if _buf:
            _chunks.append(_comp.compress(
                "".join(_buf).encode("utf-8")))
            _buf.clear()
            _buf_len = 0

    def _write(piece):
        # Only for chunk-sized pieces; structural punctuation is
        # appended inline in _emit (1.4M _write calls dominated).
        nonlocal _buf_len
        _buf.append(piece)
        _buf_len += len(piece)
        if _buf_len >= 262144:
            _flush()

    def _emit_scalar(v):
        _encoder.nodes += 1
        if _encoder.nodes > MAX_NODES:
            raise SnapshotError("snapshot graph too large to encode")
        if v is None:
            _buf.append("null")
        elif v is True:
            _buf.append("true")
        elif v is False:
            _buf.append("false")
        elif type(v) is str:
            _buf.append(_json_str(v))
        elif type(v) is int:
            _buf.append(str(v))
        else:  # float: json floatstr (repr; NaN/Infinity spelled)
            _write(_dumps(v))

    def _emit(obj, depth):
        if len(_buf) >= 65536:
            _flush()
        ty = type(obj)
        if obj is None or ty in _SCALARS:
            _emit_scalar(obj)
            return
        if depth > MAX_DEPTH:
            raise SnapshotError("snapshot graph nested too deeply")
        if ty is dict and TAG not in obj and \
                set(map(type, obj)) <= {str} and \
                (depth < 3 or any(
                    type(v) in (dict, list) and len(v) >= 64
                    for v in obj.values())):
            if id(obj) in _encoder._active:
                raise SnapshotError(
                    "cycle through plain dict/list in save data; "
                    "cannot encode as data-only snapshot")
            _encoder._active.add(id(obj))
            _encoder.nodes += 1 + len(obj)
            if _encoder.nodes > MAX_NODES:
                raise SnapshotError(
                    "snapshot graph too large to encode")
            try:
                _buf.append("{")
                first = True
                for k, v in obj.items():
                    _buf.append(_json_str(k) if first
                                else "," + _json_str(k))
                    _buf.append(":")
                    first = False
                    _emit(v, depth + 1)
                _buf.append("}")
            finally:
                _encoder._active.discard(id(obj))
            return
        if ty is list and (depth < 3 or any(
                type(v) in (dict, list) and len(v) >= 64
                for v in obj)):
            if id(obj) in _encoder._active:
                raise SnapshotError(
                    "cycle through plain dict/list in save data; "
                    "cannot encode as data-only snapshot")
            _encoder._active.add(id(obj))
            _encoder.nodes += 1 + len(obj)
            if _encoder.nodes > MAX_NODES:
                raise SnapshotError(
                    "snapshot graph too large to encode")
            try:
                _buf.append("[")
                first = True
                for v in obj:
                    if first:
                        first = False
                    else:
                        _buf.append(",")
                    _emit(v, depth + 1)
                _buf.append("]")
            finally:
                _encoder._active.discard(id(obj))
            return
        _write(_dumps(_encoder._enc(obj, depth)))

    _emit(save_data, 0)
    _flush()
    _chunks.append(_comp.flush())
    payload = b"".join(_chunks)
    del _chunks, _buf
    header = {"format": FORMAT_NAME, "version": FORMAT_VERSION,
              "encoding": ENCODING, "hmac": None}
    key = _secret_bytes(secret)
    if key:
        canonical = json.dumps(header, sort_keys=True,
                               separators=(",", ":")).encode("utf-8")
        _mac = hmac.new(key, digestmod=hashlib.sha256)
        _mac.update(MAGIC); _mac.update(canonical); _mac.update(payload)
        header["hmac"] = _mac.hexdigest()
    header_bytes = json.dumps(header, sort_keys=True,
                              separators=(",", ":")).encode("utf-8")
    return MAGIC + struct.pack(">I", len(header_bytes)) \
        + header_bytes + payload


def unpacked_size(blob: bytes) -> int:
    """Bytes of text inside an envelope. Raises when it is more than any
    reader accepts: a file nobody can open must not replace a good one."""
    (header_len,) = struct.unpack_from(">I", blob, len(MAGIC))
    decomp = zlib.decompressobj()
    data, size = blob[len(MAGIC) + 4 + header_len:], 0
    while data:
        size += len(decomp.decompress(data, 1 << 22))
        if size > MAX_DECOMPRESSED:
            raise SnapshotError("the save is larger than the game can read "
                                f"back ({MAX_DECOMPRESSED >> 20} MB)")
        data = decomp.unconsumed_tail
    return size


def _decode_envelope(blob: bytes, secret=None,
                     _local: bool = False) -> Dict[str, Any]:
    # _local is ONLY for decode_snapshot_local (the host decoding its
    # own provider bytes / a locally-written fallback). It is never
    # reachable from network bytes: decode_snapshot/decode_signed_
    # payload do not pass it.
    try:
        (header_len,) = struct.unpack_from(">I", blob, len(MAGIC))
        header_start = len(MAGIC) + 4
        header = json.loads(
            blob[header_start:header_start + header_len].decode("utf-8"))
        # memoryview: slicing bytes copies the whole payload
        # (~8MB on a year-3 save) for no reason; zlib/hmac accept
        # the view directly.
        payload = memoryview(blob)[header_start + header_len:]
    except Exception as exc:
        raise SnapshotError(f"corrupt snapshot envelope: {exc}") from exc
    if not isinstance(header, dict) \
            or header.get("format") != FORMAT_NAME \
            or header.get("version") != FORMAT_VERSION \
            or header.get("encoding") != ENCODING:
        raise SnapshotError("unsupported snapshot envelope header")
    key = _secret_bytes(secret)
    mac = header.get("hmac")
    # No unsigned acceptance, ever: a missing signature is a forged
    # or old-build envelope, and a missing local secret means the
    # signature cannot be verified. Both fail closed with UX that
    # names the fix (pairing code), never a silent downgrade.
    if not _local and not mac:
        raise SnapshotTrustError(UNSIGNED_WARNING)
    if not _local and not key:
        raise SnapshotTrustError(NO_SECRET_WARNING)
    if not _local:
        unsigned = dict(header, hmac=None)
        canonical = json.dumps(unsigned, sort_keys=True,
                               separators=(",", ":")).encode("utf-8")
        _mac = hmac.new(key, digestmod=hashlib.sha256)
        _mac.update(MAGIC); _mac.update(canonical); _mac.update(payload)
        expected = _mac.hexdigest()
    if not _local and not hmac.compare_digest(str(mac), expected):
        raise SnapshotTrustError(
            "Snapshot signature rejected: it does not match the "
            "pairing code / join secret you entered. Copy the exact "
            "code from the host lobby and reconnect; if it matches, "
            "this may not be your league host. No state was applied.")
    # Bounded decompression: a small frame must not expand unboundedly.
    decomp = zlib.decompressobj()
    try:
        raw = decomp.decompress(payload, MAX_DECOMPRESSED + 1)
    except zlib.error as exc:
        raise SnapshotError(f"corrupt snapshot payload: {exc}") from exc
    if len(raw) > MAX_DECOMPRESSED or decomp.unconsumed_tail:
        raise SnapshotError("snapshot decompresses beyond the size "
                            "cap; rejected")
    del payload, blob
    try:
        # Decode then drop the raw bytes BEFORE parsing: holding
        # raw (~170MB year-3) + text (~170MB) + graph through
        # json.loads was the load peak. json.loads(bytes) does the
        # same decode internally while the caller still holds raw.
        text = raw.decode("utf-8")
        del raw
        graph = json.loads(text)
        del text
    except Exception as exc:
        raise SnapshotError(f"corrupt snapshot graph: {exc}") from exc
    try:
        data = _Decoder().decode(graph)
    except SnapshotError:
        raise
    except Exception as exc:
        raise SnapshotError(
            f"corrupt snapshot graph: {type(exc).__name__}: {exc}"
        ) from exc
    if not isinstance(data, dict):
        raise SnapshotError("snapshot top level is not a dict")
    return data


# ---------------------------------------------------------------------------
# Legacy pickle (restricted; explicit trusted-host opt-in only)
# ---------------------------------------------------------------------------

_LEGACY_SAFE_GLOBALS = frozenset({
    ("builtins", "dict"), ("builtins", "list"), ("builtins", "tuple"),
    ("builtins", "set"), ("builtins", "frozenset"),
    ("builtins", "str"), ("builtins", "int"), ("builtins", "float"),
    ("builtins", "bool"), ("builtins", "bytes"),
    ("builtins", "bytearray"), ("builtins", "complex"),
    ("datetime", "date"), ("datetime", "datetime"),
    ("datetime", "time"), ("datetime", "timedelta"),
    ("datetime", "timezone"),
    ("collections", "OrderedDict"), ("collections", "Counter"),
    ("collections", "defaultdict"), ("collections", "deque"),
    ("decimal", "Decimal"), ("uuid", "UUID"),
    ("fractions", "Fraction"),
})


class _RestrictedUnpickler(pickle.Unpickler):
    """Unpickler for legacy snapshots: plain types + allowlisted
    game classes only. Every GLOBAL/STACK_GLOBAL/INST/OBJ lookup goes
    through find_class, so a payload referencing os/subprocess/eval/
    __main__/copyreg reconstructors is rejected before it can run."""

    def find_class(self, module: str, name: str):
        if (module, name) in _LEGACY_SAFE_GLOBALS:
            return super().find_class(module, name)
        if "." not in name and _class_allowed(module, name):
            # _resolve_class verifies it is a class defined there;
            # nested qualnames cannot appear via pickle GLOBAL (name
            # is a single attribute), so reject dotted names above.
            return _resolve_class(f"{module}:{name}")
        raise SnapshotTrustError(
            f"legacy snapshot references disallowed global "
            f"{module}.{name}; rejected")


def _gunzip_capped(blob: bytes) -> bytes:
    decomp = zlib.decompressobj(31)  # gzip wrapper
    try:
        raw = decomp.decompress(blob, MAX_DECOMPRESSED + 1)
    except zlib.error as exc:
        raise SnapshotError(f"corrupt gzip snapshot: {exc}") from exc
    if len(raw) > MAX_DECOMPRESSED or decomp.unconsumed_tail:
        raise SnapshotError("snapshot decompresses beyond the size "
                            "cap; rejected")
    return raw


def decode_legacy_restricted(blob: bytes) -> Dict[str, Any]:
    """Decode a legacy gzip-pickle snapshot under the restricted
    unpickler. Raises SnapshotTrustError on any disallowed global."""
    raw = _gunzip_capped(blob) if blob[:2] == b"\x1f\x8b" else blob
    if len(raw) > MAX_DECOMPRESSED:
        raise SnapshotError("snapshot beyond the size cap; rejected")
    try:
        data = _RestrictedUnpickler(io.BytesIO(raw)).load()
    except SnapshotTrustError:
        raise
    except Exception as exc:
        raise SnapshotError(
            f"legacy snapshot failed restricted decode: {exc}") from exc
    if not isinstance(data, dict):
        raise SnapshotError("snapshot top level is not a dict")
    return data


def local_save_bytes(save_data: Dict[str, Any]) -> bytes:
    """Locally encode save data as a data-only PDSS envelope.

    Used for the client fallback file and checkpoint sink. These
    files are later loaded as saves, so they get the same data-only
    format as manual saves -- never pickle a file that a load path
    (ours or a future one) might treat as trusted.
    """
    return encode_snapshot(save_data)


def legacy_bytes(save_data: Dict[str, Any]) -> bytes:
    """Back-compat name for local_save_bytes (data-only PDSS now,
    no longer gzip-pickle; load paths decode both)."""
    return local_save_bytes(save_data)


def decode_snapshot(blob: bytes, secret=None,
                    allow_legacy_pickle: bool = False) -> Dict[str, Any]:
    """Decode a STATE_SYNC snapshot blob received from the network.

    Only signed PDSS envelopes verify. Legacy pickle blobs ALWAYS
    raise SnapshotTrustError; ``allow_legacy_pickle`` is retained
    for call-site compatibility but no longer accepts anything
    (the trusted-host override was removed -- update both builds).
    """
    if not blob:
        raise SnapshotError("empty snapshot")
    blob = bytes(blob)
    if is_envelope(blob):
        return _decode_envelope(blob, secret=secret)
    raise SnapshotTrustError(TRUSTED_HOST_WARNING)


def decode_snapshot_local(blob: bytes) -> Dict[str, Any]:
    """Decode a snapshot produced *locally* (host's own provider),
    envelope or legacy, without trust policy. Never use on network
    bytes: the legacy branch is restricted, but the envelope branch
    skips HMAC verification by design (the host re-signs)."""
    blob = bytes(blob)
    if is_envelope(blob):
        return _decode_envelope(blob, _local=True)
    return decode_legacy_restricted(blob)


def encode_signed_payload(payload: Dict[str, Any], secret=None) -> bytes:
    """Wrap a small plain-data dict (e.g. an async-league submission,
    ack, state summary or story digest) in the same signed data-only
    PDSS envelope STATE_SYNC uses. A secret is required for the
    envelope to be accepted anywhere; unsigned envelopes are
    rejected by :func:`decode_signed_payload`."""
    if not isinstance(payload, dict):
        raise SnapshotError("signed payload must be a dict")
    return encode_snapshot(payload, secret=secret)


def decode_signed_payload(blob: bytes, secret=None) -> Dict[str, Any]:
    """Verify + decode a signed-payload envelope. Legacy pickle and
    unsigned envelopes are NEVER accepted here: a non-envelope,
    unsigned, or wrongly-signed blob raises SnapshotTrustError."""
    if not blob or not is_envelope(bytes(blob)):
        raise SnapshotTrustError(
            "Legacy/unsigned payload rejected: this is not a signed "
            "data-only envelope. Update both sides to the same "
            "build and reconnect with the pairing code. "
            "Nothing was accepted.")
    return _decode_envelope(bytes(blob), secret=secret)


#: Dict keys that carry credentials wherever they appear in save data.
_TOKEN_KEYS = frozenset({
    "mp_gm_token", "rejoin_token", "gm_token", "join_secret",
    "pairing_code",
})

#: RNG prediction material: career seed/state and private stream
#: states (draft session, salary cap) wherever they appear. A client
#: holding these can precompute future rolls (per-event seeds are
#: keyed by the career seed), so client-bound snapshots blank them;
#: the client's load derives a local seed instead. Host checkpoints
#: (unstripped) keep them.
_RNG_KEYS = frozenset({"rng_seed", "rng_state"})


def strip_mp_tokens(save_data: Dict[str, Any]) -> Dict[str, Any]:
    """Return a copy of save data with GM credential tokens blanked.

    Fail-closed: malformed input or any token surviving the strip
    raises SnapshotError -- the old version returned the input
    UNSTRIPPED on any exception (and only looked at
    league.teams[].mp_gm_token), so one unexpected shape broadcast
    every rejoin credential to every client. The strip walks the
    whole plain-container graph (memoized, cycle-safe) and blanks
    every credential key at any depth; live objects are shared
    (they carry no token keys in save data -- team rows are dicts).
    """
    if not isinstance(save_data, dict):
        raise SnapshotError(
            "strip_mp_tokens: save data is not a dict; refusing to "
            "send an unstripped snapshot")
    memo: Dict[int, Any] = {}

    def _strip(node):
        if isinstance(node, dict):
            hit = memo.get(id(node))
            if hit is not None:
                return hit
            out: Dict[Any, Any] = {}
            memo[id(node)] = out
            for k, v in node.items():
                if k in _TOKEN_KEYS and v:
                    out[k] = ""
                elif k in _RNG_KEYS and v is not None:
                    out[k] = None
                elif k == "rng_sha256":
                    # Integrity binding for the (now blanked) RNG
                    # fields; the signed envelope authenticates the
                    # snapshot, and keeping the hash would fail the
                    # client's save validation against blanked RNG.
                    continue
                else:
                    out[k] = _strip(v)
            return out
        if isinstance(node, list):
            hit = memo.get(id(node))
            if hit is not None:
                return hit
            out_list: list = []
            memo[id(node)] = out_list
            out_list.extend(_strip(v) for v in node)
            return out_list
        if isinstance(node, tuple):
            return tuple(_strip(v) for v in node)
        return node

    stripped = _strip(save_data)
    # Verify: no credential key anywhere still holds a value.
    seen = set()
    stack = [stripped]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if id(node) in seen:
                continue
            seen.add(id(node))
            for k, v in node.items():
                if k in _TOKEN_KEYS and v:
                    raise SnapshotError(
                        f"strip_mp_tokens: {k} survived stripping; "
                        "refusing to send snapshot")
                if k in _RNG_KEYS and v is not None:
                    raise SnapshotError(
                        f"strip_mp_tokens: {k} survived stripping; "
                        "refusing to send snapshot")
                stack.append(v)
        elif isinstance(node, (list, tuple)):
            if id(node) in seen:
                continue
            seen.add(id(node))
            stack.extend(node)
        elif (getattr(node, "__dict__", None)
                and not isinstance(node, type) and id(node) not in seen):
            # A live object that rides along is looked into as well.
            seen.add(id(node))
            stack.append(vars(node))
    return stripped
