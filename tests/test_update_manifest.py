"""PD-01: update payload zip + update.json manifest builder.

The payload's install-root VERSION must be exactly the manifest
version, written once -- never the repo working-tree VERSION (a
bump in flight would disagree with update.json) and never a
duplicate of a dist-root VERSION.
"""
import collections
import hashlib
import json
import os
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# make_update_manifest refuses any version but the tree's own.
with open(os.path.join(ROOT, "VERSION")) as _f:
    VERSION = _f.read().strip()


def test_manifest_payload_version_exact_and_hashed(tmp_path):
    src = tmp_path / "dist" / "PuckDynasty"
    (src / "_internal").mkdir(parents=True)
    (src / "saves").mkdir()
    (src / "PuckDynasty.exe").write_text("exe")
    (src / "VERSION").write_text("9.9.9-stale\n")
    (src / "_internal" / "lib.txt").write_text("lib")
    (src / "saves" / "career.hm").write_text("CAREER")
    (src / "settings.json").write_text("{}")
    subprocess.run(
        [sys.executable,
         os.path.join(ROOT, "packaging", "make_update_manifest.py"),
         VERSION, str(tmp_path / "dist")],
        cwd=ROOT, check=True, capture_output=True, text=True)
    payload = tmp_path / "dist" / f"PuckDynasty-v{VERSION}-update.zip"
    manifest = json.loads((tmp_path / "dist" / "update.json").read_text())
    assert manifest["version"] == VERSION
    assert manifest["payload_name"] == payload.name
    assert manifest["size"] == payload.stat().st_size
    assert manifest["sha256"] == hashlib.sha256(
        payload.read_bytes()).hexdigest()
    with zipfile.ZipFile(payload) as z:
        names = z.namelist()
        assert [n for n, c in collections.Counter(names).items()
                if c > 1] == []
        assert z.read("VERSION") == f"{VERSION}\n".encode()
        assert "PuckDynasty.exe" in names
        assert "_internal/lib.txt" in names
        assert not any(n.startswith("saves/") for n in names)
        assert "settings.json" not in names
