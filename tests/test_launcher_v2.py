"""Launcher v2: state machine, install engine, plans, Qt states."""
import io
import json
import os
import sys
import zipfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from native_ui import launcher_content, launcher_core, updater


def _payload(tmp_path, version="0.26.93", extra=None):
    path = tmp_path / "PuckDynasty-v0.26.93-update.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("PuckDynasty.exe", "fake-exe")
        z.writestr("VERSION", version)
        for name, body in (extra or {}).items():
            z.writestr(name, body)
    return str(path)


# ---------- state machine ----------
def test_state_happy_paths():
    s = launcher_core.LauncherState("not_installed")
    s.go("installing"); s.go("installed"); s.go("update_ready")
    s.go("updating"); s.go("installed")
    assert s.state == "installed"


def test_state_illegal_jump_raises():
    s = launcher_core.LauncherState("not_installed")
    with pytest.raises(ValueError):
        s.go("update_ready")
    with pytest.raises(ValueError):
        launcher_core.LauncherState("bogus")


def test_state_error_retry_returns_to_resting():
    s = launcher_core.LauncherState("installed")
    s.go("update_ready"); s.go("updating")
    s.fail("network died")
    assert s.state == "error" and s.error == "network died"
    assert s.retry_state() == "update_ready"
    s.go(s.retry_state())
    assert s.state == "update_ready" and s.error is None


def test_state_cancel_install_returns_not_installed():
    s = launcher_core.LauncherState("not_installed")
    s.go("installing"); s.go("not_installed")
    assert s.retry_state() == "not_installed"


# ---------- install engine ----------
def test_fresh_install_and_detect(tmp_path):
    target = str(tmp_path / "Programs" / "PuckDynasty")
    payload = _payload(tmp_path)
    version = launcher_core.install_payload(
        payload, target, expected_sha=updater.sha256(payload))
    assert version == "0.26.93"
    found = launcher_core.detect_install(target)
    assert found["version"] == "0.26.93"
    assert os.path.isfile(os.path.join(
        target, launcher_core.INSTALL_MARKER))


def test_hash_mismatch_refuses_and_touches_nothing(tmp_path):
    target = tmp_path / "PuckDynasty"
    target.mkdir()
    (target / "keep.txt").write_text("mine")
    payload = _payload(tmp_path)
    with pytest.raises(ValueError):
        launcher_core.install_payload(
            payload, str(target), expected_sha="0" * 64)
    assert (target / "keep.txt").read_text() == "mine"
    assert not (target / "PuckDynasty.exe").exists()


def test_update_replaces_and_rolls_back(tmp_path):
    target = str(tmp_path / "PuckDynasty")
    _p92 = _payload(tmp_path, "0.26.92")
    launcher_core.install_payload(
        _p92, target, expected_sha=updater.sha256(_p92))
    # User data inside target under a PRESERVE name survives.
    saves = tmp_path / "PuckDynasty" / "saves"
    saves.mkdir()
    (saves / "career.hm").write_text("career")
    _p93 = _payload(tmp_path, "0.26.93")
    version = launcher_core.install_payload(
        _p93, target, expected_sha=updater.sha256(_p93))
    assert version == "0.26.93"
    assert (saves / "career.hm").read_text() == "career"
    assert os.path.isdir(os.path.join(target, ".rollback"))
    updater._restore_rollback(target)
    assert updater.current_version(target) == "0.26.92"


def test_detect_install_rejects_partial(tmp_path):
    assert launcher_core.detect_install(str(tmp_path)) is None
    (tmp_path / "PuckDynasty.exe").write_text("x")
    assert launcher_core.detect_install(str(tmp_path)) is None


# ---------- download ----------
class _Resp(io.BytesIO):
    headers = {"Content-Length": "11"}


def test_download_progress_and_part_cleanup(tmp_path):
    dest = str(tmp_path / "payload.zip")
    seen = []
    launcher_core.download_payload(
        "https://example.invalid/x.zip", dest,
        progress=lambda d, t, s: seen.append((d, t)),
        opener=lambda req, timeout=0: _Resp(b"hello world"))
    assert open(dest, "rb").read() == b"hello world"
    assert seen and seen[-1] == (11, 11)
    assert not os.path.exists(dest + ".part")


class _Resp206(io.BytesIO):
    status = 206
    headers = {"Content-Length": "6"}


def test_download_resumes_partial_with_range(tmp_path):
    dest = str(tmp_path / "payload.zip")
    open(dest + ".part", "wb").write(b"hello")
    seen = {}

    def opener(req, timeout=0):
        seen["range"] = req.headers.get("Range")
        return _Resp206(b" world")

    launcher_core.download_payload(
        "https://example.invalid/x.zip", dest, opener=opener)
    assert seen["range"] == "bytes=5-"
    assert open(dest, "rb").read() == b"hello world"


def test_download_restarts_when_range_ignored(tmp_path):
    dest = str(tmp_path / "payload.zip")
    open(dest + ".part", "wb").write(b"stale-partial")
    launcher_core.download_payload(
        "https://example.invalid/x.zip", dest,
        opener=lambda req, timeout=0: _Resp(b"hello world"))
    assert open(dest, "rb").read() == b"hello world"


def test_download_network_failure_keeps_partial(tmp_path):
    dest = str(tmp_path / "payload.zip")

    def opener(req, timeout=0):
        raise OSError("connection dropped")

    # What an earlier try fetched is still there to resume from.
    part = dest + ".part"
    with open(part, "wb") as fh:
        fh.write(b"half a file")
    with pytest.raises(OSError):
        launcher_core.download_payload(
            "https://example.invalid/x.zip", dest, opener=opener)
    with open(part, "rb") as fh:
        assert fh.read() == b"half a file"
    assert not os.path.exists(dest)


def test_download_cancel_removes_partial(tmp_path):
    dest = str(tmp_path / "payload.zip")
    control = launcher_core.DownloadControl()
    control.cancel()
    with pytest.raises(launcher_core.InstallCancelled):
        launcher_core.download_payload(
            "https://example.invalid/x.zip", dest, control=control,
            opener=lambda req, timeout=0: _Resp(b"hello world"))
    assert not os.path.exists(dest)
    assert not os.path.exists(dest + ".part")


# ---------- manifest / plans ----------
def test_fetch_latest_manifest_first_install():
    release = {
        "tag_name": "native-v0.26.93", "body": "notes",
        "html_url": "https://github.com/x/y/releases/tag/native-v0.26.93",
        "assets": [
            {"name": "update.json",
             "browser_download_url": "https://x/update.json"},
            {"name": "PuckDynasty-v0.26.93-update.zip",
             "browser_download_url": "https://x/payload.zip",
             "size": 61000000, "digest": "sha256:" + "a" * 64},
        ]}

    def opener(req, timeout=0):
        url = req if isinstance(req, str) else req.full_url
        body = ({"version": "0.26.93", "sha256": "a" * 64}
                if url.endswith("update.json") else release)
        return io.BytesIO(json.dumps(body).encode())

    m = launcher_core.fetch_latest_manifest(opener=opener)
    assert m["version"] == "0.26.93"
    assert m["payload_url"] == "https://x/payload.zip"
    assert m["sha256"] == "a" * 64
    assert m["size"] == 61000000


def test_shortcut_and_uninstall_plans(tmp_path):
    target = str(tmp_path / "PuckDynasty")
    plan = launcher_core.plan_install(
        target,
        {"version": "0.26.93", "payload_url": "https://x/p.zip",
         "sha256": "c" * 64, "size": 61_000_000},
        desktop=str(tmp_path / "Desktop"),
        start_menu=str(tmp_path / "Programs"))
    args = [s["args"] for s in plan["shortcuts"]]
    assert args == ["--launcher", "--launcher", "--game"]
    assert all(s["target"].endswith("PuckDynasty.exe")
               for s in plan["shortcuts"])
    entry = plan["uninstall"]
    assert entry["DisplayName"] == "Puck Dynasty"
    assert entry["UninstallString"].endswith('--uninstall"') or \
        entry["UninstallString"].endswith("--uninstall")
    assert entry["EstimatedSize"] == 61_000_000 // 1024
    assert plan["preserves_user_data"] is True


def test_uninstall_plan_keeps_careers_by_default(tmp_path):
    plan = launcher_core.uninstall_plan(str(tmp_path))
    assert plan["remove_user_data"] is False
    assert launcher_core.uninstall_plan(
        str(tmp_path), remove_user_data=True)["remove_user_data"]


def test_default_install_dir_per_user():
    path = launcher_core.default_install_dir(
        {"LOCALAPPDATA": r"C:\Users\caleb\AppData\Local"})
    assert path.endswith(os.path.join("Programs", "PuckDynasty"))


def test_changelog_parse_reused_from_v1():
    entries = launcher_content.load_patch_notes()
    latest = launcher_content.latest_release(entries)
    assert latest and latest["version"] == updater.current_version()


# ---------- Qt surface (offscreen) ----------
def test_launcher_window_states(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from native_ui.launcher_app import LauncherWindow
    expect = {"not_installed": "INSTALL", "installed": "PLAY",
              "update_ready": "UPDATE"}
    for state, label in expect.items():
        win = LauncherWindow(target=str(tmp_path), demo=True,
                             demo_state=state)
        win.show()
        app.processEvents()
        assert label in win.primary.text()
        assert not win.grab().isNull()
        win.close()


def test_whats_new_is_a_list():
    """Chris, 2027-01-02: the notes ran together into one paragraph."""
    from PySide6.QtWidgets import QApplication, QLabel

    from native_ui.launcher_app import LauncherWindow
    _app = QApplication.instance() or QApplication([])
    win = LauncherWindow(demo=True)
    card = win._note_card({"version": "1.0.0", "date": "", "body":
                           "- One thing; with more.\n- Another."}, True)
    words = [w.text() for w in card.findChildren(QLabel)]
    assert "\u2022  One thing; with more.\n\u2022  Another." in words
    win.close()
