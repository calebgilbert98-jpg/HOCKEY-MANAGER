# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""QA: snapshot pickle trust + serialize-once/coalescing perf counts.

Run:  python3 qa_mp_snapshot_trust.py
(Perf is asserted as deterministic counts -- provider calls, frame
encodes, coalesced syncs, fallback writes -- not wall time.)

Covers: signed data-only envelope round-trip (int keys, tuples/sets,
dates, Decimal/UUID, collections, enums, allowlisted game objects,
shared refs), malicious pickle payload rejection (unit + fake host
over a socket; payload must not execute), crafted-envelope
class-reference rejection, unsigned/legacy rejection with no
override, local-save/fallback byte-format compatibility, pairing-code
host authentication (default generation, HELLO gate, WELCOME proof,
deferred rejoin token, HMAC snapshots, tamper), host serialize-once
(save_data_provider + checkpoint_sink), token stripping, broadcast
snapshot cache, encode-once broadcast frames with monotonic seq, and
client latest-only coalescing.
"""
import collections
import datetime
import decimal
import gzip
import os
import pickle
import socket
import sys
import tempfile
import threading
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.chdir(tempfile.mkdtemp(prefix="pd_mp_trust_"))  # isolate saves/

from multiplayer import PROTOCOL_VERSION
from multiplayer import protocol as P
from multiplayer import snapshot as SNAP
from multiplayer.net_host import MultiplayerHost, _Peer
from multiplayer.net_client import MultiplayerClient

assert PROTOCOL_VERSION == 1, "PROTOCOL_VERSION must not be bumped"
# Deterministic rejoin token (avoid touching the real ~/.puck-dynasty).
MultiplayerClient._rejoin_token = staticmethod(lambda: "test-gm-token")

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS: {name}")
    else:
        failed += 1
        print(f"  FAIL: {name} {detail}")


def wait_for(predicate, timeout=5.0, what="condition"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    print(f"  (timeout waiting for {what})")
    return False


def drain_until(client, want, timeout=5.0):
    seen = []
    deadline = time.time() + timeout
    while time.time() < deadline:
        for kind, payload in client.poll_events():
            seen.append((kind, payload))
            if kind == want:
                return payload, seen
        time.sleep(0.02)
    return None, seen


def next_port():
    """A port the system says is free right now."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


SAVE = {
    "version": "test", "game_date": "2026-10-05",
    "league": {"teams": [
        {"team_name": "TOR", "mp_gm_token": "token-tor-secret",
         "roster": [{"name": "A", "overall": 90}]},
        {"team_name": "EDM", "mp_gm_token": "token-edm-secret",
         "roster": []}]},
}

# ---------------------------------------------------------------------------
print("== 1. Envelope round-trip: plain + tagged types ==")
from game_classes import Staff, StaffRole, PlayerPosition
from trade_engine import CompletedTrade

coach = Staff("Jane", "Doe", StaffRole.HEAD_COACH)
coach.morale = 37
rich = dict(SAVE)
rich.update({
    "int_keys": {3: "a", 1: [1, 2]},
    "tuple": (1, "x"), "set": {1, 2}, "frozenset": frozenset("ab"),
    "date": datetime.date(2026, 10, 1),
    "datetime": datetime.datetime(2026, 10, 1, 12, 30,
                                  tzinfo=datetime.timezone.utc),
    "timedelta": datetime.timedelta(days=2, seconds=3),
    "decimal": decimal.Decimal("1.25"), "uuid": uuid.UUID(int=42),
    "ordered": collections.OrderedDict([("a", 1), ("b", 2)]),
    "counter": collections.Counter({"x": 3}),
    "defaultdict": collections.defaultdict(list, {"a": [1]}),
    "deque": collections.deque([1, 2], maxlen=5),
    "bytes": b"\x00\xff", "pos": PlayerPosition.CENTER,
    "trade_history": [CompletedTrade("2026-10-01", "TOR", "EDM",
                                     ["a"], ["b"], "sum")],
    "coach_carousel": [{"coach": coach, "again": coach}],
    "tag_collision": {"__pd__": "not-a-tag", "v": 1},
})
blob = SNAP.encode_snapshot(rich, secret="join-code")
check("envelope magic", SNAP.is_envelope(blob))
out = SNAP.decode_snapshot(blob, secret="join-code")
check("round-trip equal (plain/tagged)", out["int_keys"] == {3: "a", 1: [1, 2]}
      and out["tuple"] == (1, "x") and out["set"] == {1, 2}
      and out["date"] == rich["date"]
      and out["datetime"] == rich["datetime"]
      and out["decimal"] == rich["decimal"]
      and out["uuid"] == rich["uuid"]
      and list(out["ordered"].items()) == [("a", 1), ("b", 2)]
      and out["defaultdict"].default_factory is list
      and out["pos"] is PlayerPosition.CENTER
      and out["trade_history"][0].summary == "sum"
      and out["tag_collision"] == {"__pd__": "not-a-tag", "v": 1})
c = out["coach_carousel"][0]["coach"]
check("game object rebuilt without constructor, shared ref kept",
      type(c).__name__ == "Staff" and c.first_name == "Jane"
      and c.role is StaffRole.HEAD_COACH and c.morale == 37
      and c is out["coach_carousel"][0]["again"])

# ---------------------------------------------------------------------------
print("== 2. Malicious payloads must not execute ==")
PWNED = os.path.join(os.getcwd(), "pwned.txt")


class Evil:
    def __reduce__(self):
        return (os.system, (f"touch {PWNED}",))


evil_legacy = gzip.compress(pickle.dumps({"x": Evil()}))
for allow in (False, True):
    try:
        SNAP.decode_snapshot(evil_legacy, allow_legacy_pickle=allow)
        check(f"evil pickle rejected (allow_legacy={allow})", False)
    except SNAP.SnapshotTrustError:
        check(f"evil pickle rejected (allow_legacy={allow})", True)
check("evil payload did not execute", not os.path.exists(PWNED))

# Crafted envelope referencing dangerous classes.
import json as _json
import zlib as _zlib


def crafted(graph):
    # Correctly signed (attacker knows the code / insider): class
    # allowlist must still reject dangerous references.
    import hashlib as _hashlib
    import hmac as _hmac
    import struct as _struct
    payload = _zlib.compress(_json.dumps(graph).encode())
    unsigned = {"format": "pd-snapshot", "version": 1,
                "encoding": "json-graph+zlib", "hmac": None}
    canonical = _json.dumps(unsigned, sort_keys=True,
                            separators=(",", ":")).encode()
    mac = _hmac.new(b"join-code", SNAP.MAGIC + canonical + payload,
                    _hashlib.sha256).hexdigest()
    header = _json.dumps(dict(unsigned, hmac=mac), sort_keys=True,
                         separators=(",", ":")).encode()
    return SNAP.MAGIC + _struct.pack(">I", len(header)) + header + payload


for ref in ("os:system", "subprocess:Popen", "builtins:eval",
            "__main__:Evil", "game_classes:os"):
    try:
        SNAP.decode_snapshot(crafted(
            {"x": {"__pd__": "object", "cls": ref,
                   "state": {}, "slots": None}}), secret="join-code")
        check(f"crafted envelope {ref} rejected", False)
    except SNAP.SnapshotError:
        check(f"crafted envelope {ref} rejected", True)
check("crafted payloads did not execute", not os.path.exists(PWNED))

# Decompression / node caps (shrunk for the test).
_old_cap = SNAP.MAX_DECOMPRESSED
SNAP.MAX_DECOMPRESSED = 1024
try:
    SNAP.decode_snapshot(SNAP.encode_snapshot(
        {"pad": "x" * 5000}, secret="join-code"), secret="join-code")
    check("decompressed-size cap enforced", False)
except SNAP.SnapshotError:
    check("decompressed-size cap enforced", True)
finally:
    SNAP.MAX_DECOMPRESSED = _old_cap

# ---------------------------------------------------------------------------
print("== 3. Legacy policy + local-save compatibility ==")
legacy = gzip.compress(pickle.dumps(SAVE))
for kwargs in ({}, {"allow_legacy_pickle": True},
               {"secret": "join-code", "allow_legacy_pickle": True}):
    try:
        SNAP.decode_snapshot(legacy, **kwargs)
        check(f"legacy always rejected {kwargs}", False)
    except SNAP.SnapshotTrustError as exc:
        check(f"legacy always rejected {kwargs}",
              "Legacy snapshot rejected" in str(exc)
              and "no longer accepted" in str(exc)
              and "same build" in str(exc), str(exc))
try:
    SNAP.decode_snapshot(SNAP.encode_snapshot(SAVE))
    check("unsigned envelope rejected (no secret anywhere)", False)
except SNAP.SnapshotTrustError as exc:
    check("unsigned envelope rejected (no secret anywhere)",
          "Unsigned snapshot rejected" in str(exc), str(exc))
# Local save / fallback bytes are data-only PDSS now (Lane B S1:
# no new pickle files); load paths decode PDSS + legacy restricted.
check("legacy_bytes is data-only PDSS, decodes to same save",
      SNAP.is_envelope(SNAP.legacy_bytes(SAVE))
      and SNAP.decode_snapshot_local(SNAP.legacy_bytes(SAVE)) == SAVE)
stripped = SNAP.strip_mp_tokens(SAVE)
check("strip_mp_tokens blanks wire tokens, keeps host copy",
      all(t["mp_gm_token"] == ""
          for t in stripped["league"]["teams"])
      and SAVE["league"]["teams"][0]["mp_gm_token"]
      == "token-tor-secret")

# ---------------------------------------------------------------------------
print("== 4. Join-secret HMAC snapshots ==")
signed = SNAP.encode_snapshot(SAVE, secret="join-code")
check("signed round-trip",
      SNAP.decode_snapshot(signed, secret="join-code") == SAVE)
for kwargs, name in [
        ({}, "signed snapshot to no-secret client rejected"),
        ({"secret": "wrong"}, "wrong-secret snapshot rejected")]:
    try:
        SNAP.decode_snapshot(signed, **kwargs)
        check(name, False)
    except SNAP.SnapshotTrustError:
        check(name, True)
try:
    SNAP.decode_snapshot(SNAP.encode_snapshot(SAVE),
                         secret="join-code")
    check("unsigned snapshot to secret client rejected", False)
except SNAP.SnapshotTrustError:
    check("unsigned snapshot to secret client rejected", True)
tampered = bytearray(signed)
tampered[-1] ^= 0xFF
try:
    SNAP.decode_snapshot(bytes(tampered), secret="join-code")
    check("tampered snapshot rejected", False)
except SNAP.SnapshotError:
    check("tampered snapshot rejected", True)

# ---------------------------------------------------------------------------
print("== 5. Host pipeline: legacy provider -> envelope, tokens stripped ==")
port = next_port()
host = MultiplayerHost(
    lambda: (gzip.compress(pickle.dumps(SAVE)), "2026-10-05", "sync"),
    host_name="Commish", port=port,
    get_teams=lambda: [{"id": t, "name": t} for t in ("TOR", "EDM")])
host.host_team_id = "EDM"
host.start()
client = MultiplayerClient(
    "Muck", join_secret=host.join_secret_for_local_display(),
    fallback_path="saves/checkpoints/fb1.hm")
client.connect("127.0.0.1", port)
host.broadcast_state("Day 1")
payload, _seen = drain_until(client, "state_sync")
check("client received sync", payload is not None)
data = SNAP.decode_snapshot_local(payload["save_bytes"])
check("wire snapshot had GM tokens stripped (provider forgot)",
      all(t["mp_gm_token"] == "" for t in data["league"]["teams"]))
check("fallback file is PDSS, token-free, loadable",
      SNAP.decode_snapshot_local(
          open("saves/checkpoints/fb1.hm", "rb").read())
      ["league"]["teams"][0]["mp_gm_token"] == "")

# Broadcast cache: REQUEST_STATE right after broadcast reuses it.
serials_before = host.snapshot_stats["serializations"]
client.request_state()
payload2, _ = drain_until(client, "state_sync")
check("REQUEST_STATE served from broadcast cache (no re-serialize)",
      payload2 is not None
      and host.snapshot_stats["serializations"] == serials_before
      and host.snapshot_stats["cache_hits"] >= 1,
      str(host.snapshot_stats))
host.announce_day("2026-10-06")
drain_until(client, "day_advanced")
# The host answers one peer at most once per cooldown: ask until it does.
payload3, _until = None, time.time() + 15
while payload3 is None and time.time() < _until:
    client.request_state()
    payload3, _ = drain_until(client, "state_sync", timeout=0.5)
check("cache invalidated by announce_day (re-serializes)",
      payload3 is not None
      and host.snapshot_stats["serializations"] > serials_before)
client.disconnect()
host.stop()

# ---------------------------------------------------------------------------
print("== 6. Serialize-once: save_data_provider + checkpoint_sink ==")
calls = {"provider": 0}
sink = {}


def save_data_provider():
    calls["provider"] += 1
    return SAVE, "2026-10-05", "auto"


def checkpoint_sink(blob_bytes, label, game_date):
    sink["bytes"] = blob_bytes
    sink["label"] = label
    sink["date"] = game_date


port = next_port()
host2 = MultiplayerHost(
    None, host_name="Commish2", port=port,
    get_teams=lambda: [{"id": t, "name": t} for t in ("TOR", "EDM")],
    save_data_provider=save_data_provider,
    checkpoint_sink=checkpoint_sink)
host2.start()
client2 = MultiplayerClient(
    "Cale", join_secret=host2.join_secret_for_local_display(),
    fallback_path="saves/checkpoints/fb2.hm")
client2.connect("127.0.0.1", port)
assert host2.broadcast_state_async("Day 1", checkpoint=True) is True
payload, _ = drain_until(client2, "state_sync")
check("one provider call served checkpoint + broadcast",
      calls["provider"] == 1 and payload is not None, str(calls))
ckpt = SNAP.decode_snapshot_local(sink["bytes"])
check("checkpoint bytes keep GM tokens (host-side format)",
      ckpt["league"]["teams"][0]["mp_gm_token"] == "token-tor-secret"
      and sink["label"] == "Day 1")
wire = SNAP.decode_snapshot_local(payload["save_bytes"])
check("broadcast from same dict has tokens stripped",
      all(t["mp_gm_token"] == "" for t in wire["league"]["teams"]))
client2.disconnect()
host2.stop()

# ---------------------------------------------------------------------------
print("== 7. Encode-once broadcast + monotonic seq ==")


class FakeSock:
    def __init__(self):
        self.sent = []

    def sendall(self, data):
        self.sent.append(bytes(data))

    def shutdown(self, how):
        pass

    def close(self):
        pass

    def frames(self):
        reader = P.MessageReader()
        out = []
        for chunk in self.sent:
            out.extend(reader.feed(chunk))
        return out


host3 = MultiplayerHost(lambda: (b"blob", "d", "sync"),
                        host_name="H", port=0)
peers = []
for i in range(3):
    sock = FakeSock()
    peer = _Peer(sock, ("127.0.0.1", 1000 + i))
    peer.handshake_done = True
    peer.name = f"P{i}"
    with host3._peers_lock:
        host3._peers[peer.session_id] = peer
    peers.append((peer, sock))
frames_before = host3.snapshot_stats["broadcast_frames_encoded"]
host3._broadcast(P.CHAT, P.chat_msg("H", "hello"))
host3._send(peers[0][0], P.CHAT, P.chat_msg("H", "unicast"))
host3._broadcast(P.CHAT, P.chat_msg("H", "again"))
check("2 broadcasts = 2 frame encodes for 3 peers (not 6)",
      host3.snapshot_stats["broadcast_frames_encoded"]
      - frames_before == 2)
for peer, sock in peers:
    seqs = [f["seq"] for f in sock.frames()]
    check(f"seq strictly monotonic for {peer.name}",
          seqs == sorted(seqs) and len(set(seqs)) == len(seqs),
          str(seqs))

# ---------------------------------------------------------------------------
print("== 8. Client latest-only coalescing ==")
client3 = MultiplayerClient(
    "Burst", join_secret="join-code",
    fallback_path="saves/checkpoints/fb3.hm")
# Block the decoder inside decode so a burst piles into the slot.
real_decode = SNAP.decode_snapshot
gate = threading.Event()
entered = threading.Event()


def blocking_decode(blob_bytes, **kwargs):
    entered.set()
    gate.wait(5.0)
    return real_decode(blob_bytes, **kwargs)


SNAP.decode_snapshot = blocking_decode
try:
    for i in range(5):
        client3._dispatch({
            "type": P.STATE_SYNC,
            "save_bytes": SNAP.encode_snapshot(
                {"day": i}, secret="join-code"),
            "game_date": "d", "label": f"sync-{i}",
            "snapshot_format": "pd-snapshot-1"})
        if i == 0:
            entered.wait(5.0)  # decoder busy with sync-0
finally:
    gate.set()
    SNAP.decode_snapshot = real_decode
check("burst coalesced in pending slot",
      wait_for(lambda: client3.stats["syncs_decoded"] >= 2,
               what="decoder drain")
      and client3.stats["syncs_coalesced"] >= 3,
      str(client3.stats))
events = client3.poll_events()
syncs = [p for k, p in events if k == "state_sync"]
check("poll returns exactly one (latest) state_sync",
      len(syncs) == 1 and syncs[0]["label"] == "sync-4",
      str([(k, p.get("label")) for k, p in events]))
check("fallback written once per decoded sync, not per broadcast",
      1 <= client3.stats["fallback_writes"]
      <= client3.stats["syncs_decoded"] < 5, str(client3.stats))
client3.disconnect()

# ---------------------------------------------------------------------------
print("== 9. Fake host: malicious legacy snapshot over the wire ==")


def fake_host(send_blob, listener):
    """Authenticated-looking host (knows the code, valid WELCOME
    proof) that then sends a legacy pickle STATE_SYNC."""
    listener.settimeout(5.0)
    conn, _addr = listener.accept()
    reader = P.MessageReader()
    msgs = []
    while not msgs:
        msgs = list(reader.feed(conn.recv(65536)))
    hello = msgs[0]
    proof = P.host_proof("join-code", hello.get("auth_nonce", ""),
                         "fake-session")
    conn.sendall(P.encode_message(
        P.WELCOME, 1, P.welcome("fake-session", "2026-10-05", {},
                                host_proof=proof)))
    conn.sendall(P.encode_message(
        P.STATE_SYNC, 2, P.state_sync(send_blob, "2026-10-05",
                                      "evil",
                                      snapshot_format="legacy-pickle")))
    time.sleep(1.0)
    conn.close()
    listener.close()


for label, send_blob, fb in (
        ("evil", evil_legacy, "saves/checkpoints/fb_evil.hm"),
        ("benign legacy", legacy, "saves/checkpoints/fb4.hm")):
    port = next_port()
    _listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    _listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    _listener.bind(("127.0.0.1", port))
    _listener.listen(1)
    threading.Thread(target=fake_host, args=(send_blob, _listener),
                     daemon=True).start()
    # allow_legacy_pickle=True must not accept anything any more.
    victim = MultiplayerClient("Victim", join_secret="join-code",
                               allow_legacy_pickle=True,
                               fallback_path=fb)
    victim.connect("127.0.0.1", port)
    seen = []
    deadline = time.time() + 5.0
    while time.time() < deadline:
        seen.extend(victim.poll_events())
        if any(k == "security_warning" for k, _ in seen):
            break
        time.sleep(0.02)
    time.sleep(0.3)
    seen.extend(victim.poll_events())
    check(f"fake-host {label} snapshot rejected with warning",
          any(k == "security_warning" for k, _ in seen)
          and not any(k == "state_sync" for k, _ in seen), str(seen))
    check(f"{label} snapshot not written to fallback file",
          not os.path.exists(fb))
    victim.disconnect()
check("evil payload still did not execute",
      not os.path.exists(PWNED))

print("== 10. Join-secret handshake end to end ==")
port = next_port()
host4 = MultiplayerHost(
    lambda: (gzip.compress(pickle.dumps(SAVE)), "2026-10-05", "sync"),
    host_name="SecretHost", port=port,
    get_teams=lambda: [{"id": t, "name": t} for t in ("TOR", "EDM")],
    join_secret="join-code")
host4.host_team_id = "EDM"
host4.seed_reservations({"test-gm-token": "TOR"},
                        {"test-gm-token": "Muck"})
host4.start()

# No-secret client is refused at HELLO.
try:
    MultiplayerClient("NoSecret").connect("127.0.0.1", port)
    check("no-secret client refused by secret host", False)
except Exception as exc:
    check("no-secret client refused by secret host",
          "pairing code" in str(exc), str(exc))
# Wrong-secret client is refused.
try:
    MultiplayerClient("Wrong", join_secret="nope").connect(
        "127.0.0.1", port)
    check("wrong-secret client refused", False)
except Exception:
    check("wrong-secret client refused", True)
# Correct secret: connects, deferred token restores reserved club,
# signed snapshot applies.
member = MultiplayerClient("Muck", join_secret="join-code",
                           fallback_path="saves/checkpoints/fb5.hm")
member.connect("127.0.0.1", port)
check("deferred rejoin token restored reserved team",
      wait_for(lambda: member.team_id == "TOR",
               what="team restore"))
host4.broadcast_state("Secret day")
payload, _ = drain_until(member, "state_sync")
check("signed snapshot applied by secret client",
      payload is not None
      and SNAP.decode_snapshot_local(payload["save_bytes"])
      ["league"]["teams"][0]["team_name"] == "TOR")
member.disconnect()
host4.stop()

# Secret client vs host with a different (generated) code.
port = next_port()
host5 = MultiplayerHost(lambda: (b"blob", "d", "sync"),
                        host_name="Open", port=port)
host5.start()
try:
    MultiplayerClient("Member", join_secret="join-code").connect(
        "127.0.0.1", port)
    check("secret client refuses unauthenticated host", False)
except Exception as exc:
    check("secret client refuses host with different code",
          "pairing code incorrect" in str(exc), str(exc))
host5.stop()


# ---------------------------------------------------------------------------
print("== 11. Mixed-version league: legacy rejected, new gets envelope ==")
port = next_port()
host6 = MultiplayerHost(
    lambda: (gzip.compress(pickle.dumps(SAVE)), "2026-10-05", "sync"),
    host_name="Mixed", port=port,
    get_teams=lambda: [{"id": t, "name": t} for t in ("TOR", "EDM")])
host6.start()
new_client = MultiplayerClient(
    "New", join_secret=host6.join_secret_for_local_display(),
    fallback_path="saves/checkpoints/fb6.hm")
new_client.connect("127.0.0.1", port)
old_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
old_sock.connect(("127.0.0.1", port))
old_sock.settimeout(5.0)
old_sock.sendall(P.encode_message(P.HELLO, 1, {
    "type": P.HELLO, "name": "OldTimer",
    "version": PROTOCOL_VERSION, "rejoin_token": ""}))
reader = P.MessageReader()
old_frames = []
deadline = time.time() + 5.0
while time.time() < deadline and not any(
        f["type"] in (P.WELCOME, P.ERROR) for f in old_frames):
    old_frames.extend(reader.feed(old_sock.recv(65536)))
# PD-28 restore: PD-29 build pin now gates HELLO before the
# legacy-format gate, so a pre-pin client (no build identity) is
# rejected as a version mismatch with update guidance. The legacy
# gate itself is exercised separately below with a correct build
# identity but no pd-snapshot-1 support -- both gates stay pinned.
check("old client rejected at HELLO with update guidance",
      any(f["type"] == P.ERROR
          and "version mismatch" in f["message"]
          and "update to the host's build" in f["message"]
          for f in old_frames)
      and not any(f["type"] == P.WELCOME for f in old_frames)
      and host6.build_rejections >= 1,
      str(old_frames))
leg_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
leg_sock.connect(("127.0.0.1", port))
leg_sock.settimeout(5.0)
leg_sock.sendall(P.encode_message(P.HELLO, 1, {
    "type": P.HELLO, "name": "LegacyTimer",
    "version": PROTOCOL_VERSION, "rejoin_token": "",
    "app_version": host6.build_identity["app_version"],
    "build_commit": host6.build_identity["build_commit"]}))
leg_reader = P.MessageReader()
leg_frames = []
deadline = time.time() + 5.0
while time.time() < deadline and not any(
        f["type"] in (P.WELCOME, P.ERROR) for f in leg_frames):
    leg_frames.extend(leg_reader.feed(leg_sock.recv(65536)))
check("legacy-format client rejected at HELLO with update guidance",
      any(f["type"] == P.ERROR
          and "legacy build rejected" in f["message"]
          for f in leg_frames)
      and not any(f["type"] == P.WELCOME for f in leg_frames),
      str(leg_frames))
leg_sock.close()
host6.broadcast_state("Mixed day")
payload, _ = drain_until(new_client, "state_sync")
check("new client got signed envelope sync",
      payload is not None
      and payload["snapshot_format"] == "pd-snapshot-1")
check("legacy rejection counted + warned",
      host6.legacy_peers_rejected >= 1
      and any(k == "security_warning"
              for k, _ in host6.poll_events()))
old_sock.close()
new_client.disconnect()
host6.stop()

print(f"\n{passed} passed, {failed} failed")
if failed:
    sys.exit(1)
print("ALL SNAPSHOT TRUST TESTS PASSED")
