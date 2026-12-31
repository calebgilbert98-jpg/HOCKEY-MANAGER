# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""PD-29 provenance + PD-30 archive/docs guards.

PD-29: (a) both PyInstaller specs stamp BUILD from
$PD_BUILD_COMMIT/$GITHUB_SHA and fail loud in CI without one, so a
release bundle names its exact commit (no workflow edit needed --
Actions sets GITHUB_SHA itself); (b) multiplayer HELLO/WELCOME carry
app_version + build_commit and a mismatch is refused at the
handshake, host-side and client-side, before any team claim or
rejoin-token presentation.

PD-30: archive/ stays out of both bundles (spec datas/hiddenimports
carry no archive entry; legacy Tk modules hard-excluded; the retired
Inno script only recurses dist/PuckDynasty), and every current-version
doc stamp agrees with VERSION.
"""

import os
import re
import socket
import sys
import threading

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from multiplayer import protocol as P  # noqa: E402

SHA_A = "a" * 40
SHA_B = "b" * 40
PIN_A = {"app_version": "0.26.94", "build_commit": SHA_A}
PIN_B = {"app_version": "0.26.94", "build_commit": SHA_B}
DEV = {"app_version": "0.26.94", "build_commit": "dev"}


# ---------------------------------------------------------------------------
# PD-29 pin matrix (pure)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("local,remote,ok", [
    (PIN_A, PIN_A, True),
    (PIN_A, {"app_version": "0.26.94", "build_commit": SHA_A[:12]}, True),
    (DEV, DEV, True),                      # source runs stay joinable
    (PIN_A, PIN_B, False),                 # same version, other build
    (PIN_A, DEV, False),                   # pinned vs unpinned/old
    (DEV, PIN_A, False),
    (PIN_A, {"app_version": "", "build_commit": ""}, False),  # old build
    (PIN_A, {"app_version": "0.26.93", "build_commit": SHA_A}, False),
    (DEV, {"app_version": "0.26.93", "build_commit": "dev"}, False),
])
def test_build_pin_matrix(local, remote, ok):
    mismatch = P.build_pin_mismatch(local, remote)
    assert (mismatch is None) is ok
    if not ok:
        assert "same" in mismatch and "build" in mismatch


def test_hello_welcome_carry_identity():
    hello = P.hello("A", 1, build_identity=PIN_A)
    assert hello["app_version"] == "0.26.94"
    assert hello["build_commit"] == SHA_A
    welcome = P.welcome("s", "2026-11-01", {}, build_identity=PIN_B)
    assert welcome["build_commit"] == SHA_B
    # Default: this tree's own stamps.
    ident = P.local_build_identity()
    assert ident["app_version"] == open(
        os.path.join(ROOT, "VERSION")).read().strip()


def test_local_identity_reads_stamps(tmp_path):
    (tmp_path / "VERSION").write_text("9.9.9\n")
    (tmp_path / "BUILD").write_text("dev\n")
    (tmp_path / "BUILD.json").write_text(
        '{"version": "9.9.9", "commit": "%s"}' % SHA_A)
    ident = P.local_build_identity(roots=[str(tmp_path)])
    assert ident == {"app_version": "9.9.9", "build_commit": SHA_A}


# ---------------------------------------------------------------------------
# PD-29 host-side HELLO gate
# ---------------------------------------------------------------------------

def _host(identity):
    from multiplayer.net_host import MultiplayerHost
    return MultiplayerHost(
        state_provider=lambda: (b"x", "2026-11-01", "t"),
        get_teams=lambda: [{"id": "Alpha"}, {"id": "Beta"}],
        join_secret="pair-code", discovery=False,
        build_identity=identity)


def _hello_frames(host, identity):
    from multiplayer.net_host import _Peer
    s1, s2 = socket.socketpair()
    s1.settimeout(2)
    s2.settimeout(2)
    peer = _Peer(s1, ("127.0.0.1", 1))
    host._peers[peer.session_id] = peer
    nonce = "nonce-1"
    msg = P.hello("Guest", 1, auth_nonce=nonce,
                  client_proof=P.client_proof(
                      "pair-code", nonce, "Guest"),
                  build_identity=identity)
    host._on_hello(peer, msg)
    reader = P.MessageReader()
    frames = []
    try:
        while len(frames) < 2:
            data = s2.recv(65536)
            if not data:
                break
            frames.extend(reader.feed(data))
    except socket.timeout:
        pass
    s1.close()
    s2.close()
    return peer, frames


def test_host_rejects_mismatched_build_hello():
    host = _host(PIN_A)
    peer, frames = _hello_frames(host, PIN_B)
    assert not peer.handshake_done and not peer.alive
    assert host.build_rejections == 1
    assert frames and frames[0]["type"] == P.ERROR
    assert "build mismatch" in frames[0]["message"]


def test_host_rejects_old_build_hello_without_identity():
    host = _host(PIN_A)
    peer, frames = _hello_frames(
        host, {"app_version": "", "build_commit": ""})
    assert not peer.handshake_done
    assert "version mismatch" in frames[0]["message"]


def test_host_accepts_same_build_hello():
    host = _host(PIN_A)
    peer, frames = _hello_frames(host, PIN_A)
    assert peer.handshake_done
    assert peer.build_commit == SHA_A
    welcome = next(f for f in frames if f["type"] == P.WELCOME)
    assert welcome["app_version"] == "0.26.94"
    assert welcome["build_commit"] == SHA_A


def test_host_dev_accepts_dev():
    host = _host(DEV)
    peer, _frames = _hello_frames(host, DEV)
    assert peer.handshake_done


# ---------------------------------------------------------------------------
# PD-29 client-side WELCOME gate (fake host, correct proof, wrong build)
# ---------------------------------------------------------------------------

def test_client_rejects_mismatched_welcome_before_rejoin_token():
    from multiplayer.net_client import ConnectionError, MultiplayerClient
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    seen = {}

    def fake_host():
        conn, _ = listener.accept()
        conn.settimeout(3)
        reader = P.MessageReader()
        hello = None
        while hello is None:
            for msg in reader.feed(conn.recv(65536)):
                if msg["type"] == P.HELLO:
                    hello = msg
        seen["hello"] = hello
        proof = P.host_proof("pair-code", hello["auth_nonce"], "sess-1")
        conn.sendall(P.encode_message(P.WELCOME, 1, P.welcome(
            "sess-1", "2026-11-01", {}, host_proof=proof,
            build_identity=PIN_B)))
        try:
            seen["after"] = conn.recv(65536)
        except socket.timeout:
            seen["after"] = b"<timeout>"
        conn.close()

    thread = threading.Thread(target=fake_host, daemon=True)
    thread.start()
    client = MultiplayerClient(
        "Guest", join_secret="pair-code", build_identity=PIN_A)
    with pytest.raises(ConnectionError, match="build mismatch"):
        client.connect("127.0.0.1", port, timeout=5)
    thread.join(timeout=5)
    listener.close()
    assert seen["hello"]["build_commit"] == SHA_A
    # No REJOIN_TOKEN was presented to the wrong build (a GOODBYE
    # from disconnect() is fine and expected).
    assert b"rejoin_token" not in seen["after"]


# ---------------------------------------------------------------------------
# PD-29 spec BUILD stamp (extracted block, executed for real)
# ---------------------------------------------------------------------------

def _stamp_block(spec_name):
    text = open(os.path.join(ROOT, spec_name)).read()
    m = re.search(r"# --- PD-29 BUILD stamp begin.*?# --- PD-29 BUILD "
                  r"stamp end[^\n]*\n", text, re.S)
    assert m, f"{spec_name} lost its PD-29 BUILD stamp block"
    return m.group(0)


@pytest.mark.parametrize("spec", ["puck_dynasty_native.spec",
                                  "puck_dynasty_setup.spec"])
def test_spec_stamps_build_from_env(spec, tmp_path, monkeypatch):
    block = _stamp_block(spec)
    monkeypatch.setenv("GITHUB_SHA", SHA_A.upper())
    monkeypatch.delenv("PD_BUILD_COMMIT", raising=False)
    exec(block, {"_os": os, "_spec_dir": str(tmp_path)})
    assert (tmp_path / "BUILD").read_text().strip() == SHA_A


@pytest.mark.parametrize("spec", ["puck_dynasty_native.spec",
                                  "puck_dynasty_setup.spec"])
def test_spec_stamp_fails_loud(spec, tmp_path, monkeypatch):
    block = _stamp_block(spec)
    monkeypatch.setenv("PD_BUILD_COMMIT", "not-a-sha")
    with pytest.raises(RuntimeError, match="not a commit SHA"):
        exec(block, {"_os": os, "_spec_dir": str(tmp_path)})
    monkeypatch.delenv("PD_BUILD_COMMIT")
    monkeypatch.delenv("GITHUB_SHA", raising=False)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    with pytest.raises(RuntimeError, match="no GITHUB_SHA"):
        exec(block, {"_os": os, "_spec_dir": str(tmp_path)})
    # Plain local build: placeholder kept, no error, no stamp written.
    monkeypatch.delenv("GITHUB_ACTIONS")
    exec(block, {"_os": os, "_spec_dir": str(tmp_path)})
    assert not (tmp_path / "BUILD").exists()


def test_both_specs_bundle_build_datas():
    for spec in ("puck_dynasty_native.spec", "puck_dynasty_setup.spec"):
        text = open(os.path.join(ROOT, spec)).read()
        assert "('BUILD', '.')" in text, spec
        assert "('VERSION', '.')" in text, spec


# ---------------------------------------------------------------------------
# PD-30 archive out of bundle
# ---------------------------------------------------------------------------

def test_archive_not_in_bundle_specs():
    for spec in ("puck_dynasty_native.spec", "puck_dynasty_setup.spec"):
        text = open(os.path.join(ROOT, spec)).read()
        # No datas/hiddenimports entry may reference archive/ (the
        # word may appear only in comments / noarchive=False).
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            assert "archive/" not in line and "'archive" not in line \
                and '"archive' not in line, (spec, line)
    native = open(os.path.join(ROOT, "puck_dynasty_native.spec")).read()
    for legacy in ("'main'", "'windows'", "'GAME_VIEWER'",
                   "'bulk_ai_club'", "'checkpoint_manager'"):
        # Quarantined legacy modules stay hard-excluded (or, for
        # checkpoint_manager, at minimum never allowlisted).
        assert legacy not in native.split("_ENGINE_ALLOWLIST")[1] \
            .split("]")[0], legacy
    # Retired Inno script only ever recursed the built dist folder.
    iss = open(os.path.join(ROOT, "packaging", "installer.iss")).read()
    assert 'SourceDir "..\\dist\\PuckDynasty"' in iss
    assert "archive" not in iss


def test_no_live_module_imports_archive():
    offenders = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in (
            "archive", "tests", "__pycache__", ".git")]
        for f in filenames:
            if not f.endswith(".py"):
                continue
            text = open(os.path.join(dirpath, f),
                        errors="ignore").read()
            if re.search(r"^\s*(from|import)\s+archive\b", text, re.M):
                offenders.append(os.path.relpath(
                    os.path.join(dirpath, f), ROOT))
    assert offenders == []


# ---------------------------------------------------------------------------
# PD-30 docs version agreement
# ---------------------------------------------------------------------------

def test_docs_version_agree():
    version = open(os.path.join(ROOT, "VERSION")).read().strip()
    assert open(os.path.join(
        ROOT, "native_ui", "VERSION")).read().strip() == version

    def read(rel):
        return open(os.path.join(ROOT, rel)).read()

    assert f"**Version:** {version}" in read("README.md")
    assert f"Current version is **{version}**" in read("KNOWN_ISSUES.md")
    changelog_top = re.search(r"^## \[([0-9.]+)\]", read("CHANGELOG.md"),
                              re.M)
    assert changelog_top and changelog_top.group(1) == version
    assert read("packaging/whats_new.txt").startswith(
        f"What's new in Puck Dynasty {version}")
    version_info = read("packaging/version_info.txt")
    assert f"StringStruct('FileVersion', '{version}')" in version_info
    assert f"StringStruct('ProductVersion', '{version}')" in version_info
    assert f'!define APP_VERSION "{version}"' in read("installer.nsi")
    iss = read("packaging/installer.iss")
    assert f'#define AppVersion "{version}"' in iss
