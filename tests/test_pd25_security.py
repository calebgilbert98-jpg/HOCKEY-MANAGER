"""PD-25 security/integrity audit regressions.

Crafted PDSS graphs must fail as SnapshotError (the only exception
peer/decoder threads catch), never as a bare TypeError/ValueError
that kills the thread; update payloads are never installed without a
verified hash; update.json cannot redirect the download.
"""
import collections
import io
import json
import os
import struct
import sys
import zipfile
import zlib

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from multiplayer import snapshot as S
from native_ui import launcher_core, updater


def _blob(graph):
    hdr = json.dumps(
        {"format": "pd-snapshot", "version": 1,
         "encoding": "json-graph+zlib", "hmac": None},
        sort_keys=True, separators=(",", ":")).encode()
    payload = zlib.compress(json.dumps(graph).encode())
    return S.MAGIC + struct.pack(">I", len(hdr)) + hdr + payload


@pytest.mark.parametrize("graph", [
    {"x": {"__pd__": "Fraction", "num": 1, "den": 0}},
    {"x": {"__pd__": "datetime", "iso": "nope"}},
    {"x": {"__pd__": "bytes", "b64": "!!!"}},
    {"x": {"__pd__": "deque", "maxlen": -1, "items": []}},
    {"x": {"__pd__": "set", "items": [[1]]}},
    {"x": {"__pd__": "dict", "items": [[[1], 2]]}},
    {"x": {"__pd__": "timedelta", "days": 10 ** 12,
           "seconds": 0, "microseconds": 0}},
    {"x": {"__pd__": "object", "cls": "game_classes:Player",
           "state": {"id": 1}, "slots": {"__class__": "evil"}}},
    {"x": {"__pd__": "defaultdict",
           "factory": "dressing_room:DressingRoomView", "items": []}},
])
def test_crafted_graph_fails_as_snapshot_error(graph):
    with pytest.raises(S.SnapshotError):
        S.decode_snapshot_local(_blob(graph))


def test_defaultdict_counter_round_trips():
    data = {"x": collections.defaultdict(collections.Counter,
                                         {"a": collections.Counter(b=2)})}
    out = S.decode_snapshot_local(S.encode_snapshot(data))
    assert out["x"]["a"]["b"] == 2
    assert out["x"].default_factory is collections.Counter


def _zip(tmp_path, entries):
    path = str(tmp_path / "payload.zip")
    with zipfile.ZipFile(path, "w") as z:
        for name, body in entries.items():
            z.writestr(name, body)
    return path


def test_stage_payload_requires_hash(tmp_path):
    payload = _zip(tmp_path, {"VERSION": "0.26.93"})
    with pytest.raises(ValueError):
        updater.stage_payload(payload)  # no hash: fail closed
    with pytest.raises(ValueError):
        updater.stage_payload(payload, "")
    stage = updater.stage_payload(payload, updater.sha256(payload))
    assert os.path.isfile(os.path.join(stage, "VERSION"))


def test_stage_payload_rejects_backslash_traversal(tmp_path):
    payload = _zip(tmp_path, {"..\\..\\evil.txt": "x", "VERSION": "1"})
    with pytest.raises(ValueError):
        updater.stage_payload(payload, updater.sha256(payload))


def _two_source_release(manifest_sha):
    release = {
        "tag_name": "native-v0.26.93", "body": "notes",
        "html_url": "https://github.com/x/y/releases/tag/native-v0.26.93",
        "assets": [
            {"name": "update.json",
             "browser_download_url": "https://x/update.json"},
            {"name": "PuckDynasty-v0.26.93-update.zip",
             "browser_download_url": "https://x/payload.zip",
             "size": 61, "digest": "sha256:" + "a" * 64},
        ]}

    def opener(req, timeout=0):
        url = req if isinstance(req, str) else req.full_url
        body = ({"version": "9.9.9", "sha256": manifest_sha,
                 "payload_url": "https://evil.example/p.zip",
                 "payload_name": "../../evil.zip"}
                if url.endswith("update.json") else release)
        return io.BytesIO(json.dumps(body).encode())
    return opener


def test_launcher_refuses_two_different_hashes():
    with pytest.raises(ValueError):
        launcher_core.fetch_latest_manifest(
            opener=_two_source_release("b" * 64))


def test_updater_refuses_two_different_hashes():
    with pytest.raises(ValueError):
        updater.check_for_update("0.26.90", opener=_two_source_release("b" * 64))


def test_updater_asks_for_the_latest_full_release():
    # GitHub leaves drafts and prereleases out of this address; a list
    # of every release would not.
    assert updater.API.endswith("/releases/latest")


def test_manifest_cannot_redirect_download():
    m = launcher_core.fetch_latest_manifest(
        opener=_two_source_release("a" * 64))
    assert m["version"] == "0.26.93"          # tag wins
    assert m["payload_url"] == "https://x/payload.zip"  # asset wins
    assert m["payload_name"] == "PuckDynasty-v0.26.93-update.zip"
    assert m["sha256"] == "a" * 64


def test_download_https_only(tmp_path):
    with pytest.raises(ValueError):
        updater.download("http://x/p.zip", str(tmp_path / "p.zip"))
    with pytest.raises(ValueError):
        launcher_core.download_payload(
            "file:///etc/passwd", str(tmp_path / "p.zip"))
