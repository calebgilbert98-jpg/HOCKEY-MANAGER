"""Updater UX: plain words only, one button, retry, done screen.

Offscreen. Asserts no hash/path/URL/jargon ever reaches the screen,
even when the underlying error is full of it; the success screen is
driven by the helper's marker file after relaunch.
"""
import os
import re
import sys
import tempfile
import time
import urllib.error
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from native_ui import updater
from native_ui.update_dialog import (UpdateDialog, UpdateFlow,
                                     plain_failure, schedule_update_check)

BANNED = re.compile(
    r"sha|hash|[0-9a-f]{32,}|\.zip|payload|github|https?://|"
    r"[A-Za-z]:\\|/home/|/tmp/|traceback|exception|manifest|rollback",
    re.IGNORECASE)

_app = QApplication.instance() or QApplication([])


def visible_text(dialog):
    parts = [dialog.windowTitle()]
    for cls in (QLabel, QPushButton):
        parts += [w.text() for w in dialog.findChildren(cls)
                  if w.isVisible() and w.text()]
    return "\n".join(parts)


def assert_plain(dialog, *must_contain):
    text = visible_text(dialog)
    assert not BANNED.search(text), f"jargon on screen:\n{text}"
    for needle in must_contain:
        assert needle in text, f"{needle!r} missing from:\n{text}"
    return text


def pump_until(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        _app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return cond()


def test_prompt_progress_done_states():
    d = UpdateDialog()
    d.show_prompt("0.26.79", "0.26.78")
    d.show()
    assert_plain(d, "A new version is ready", "0.26.79", "0.26.78",
                 "Update now", "Not now", "saves")
    d.show_progress(42)
    assert_plain(d, "Updating Puck Dynasty", "Downloading", "saves")
    assert d._bar.value() == 42
    assert not d._primary.isVisible()  # nothing to press, just wait
    d.reject()  # Esc mid-update must not close it
    assert d.isVisible() and d.state == "progress"
    d.show_done("0.26.79")
    assert_plain(d, "You're up to date!", "0.26.79", "Play", "saves")
    d.close()


def test_flow_success_and_failure_retry():
    manifest = {"version": "0.26.79", "payload_name": "x.zip",
                "payload_url": "https://example.invalid/x.zip"}
    calls = {"helper": [], "quit": 0}

    def bad_fetch(m, progress):
        progress(30, "Downloading the update…")
        raise ValueError("SHA-256 mismatch deadbeef" * 4 +
                         " at C:\\Users\\caleb\\AppData\\Temp\\x.zip")

    d = UpdateDialog()
    flow = UpdateFlow(d, manifest, fetch=bad_fetch,
                      helper=calls["helper"].append,
                      quit_app=lambda: calls.__setitem__(
                          "quit", calls["quit"] + 1))
    flow.prompt()
    d._primary.click()  # Update now
    assert pump_until(lambda: d.state == "failed")
    assert_plain(d, "The update didn't finish", "Try again", "Not now",
                 "saves are fine")
    assert not calls["helper"] and calls["quit"] == 0

    def good_fetch(m, progress):
        progress(80, "Downloading the update…")
        progress(None, "Checking the update is safe…")
        return "/stage"
    flow._fetch = good_fetch
    d._primary.click()  # Try again
    assert pump_until(lambda: calls["quit"] == 1)
    assert calls["helper"] == ["/stage"]
    assert d.state == "progress"
    assert_plain(d, "Almost done", "restarting")
    d.close()


def test_plain_failure_wording():
    assert "internet" in plain_failure(urllib.error.URLError("dns"))
    assert "space" in plain_failure(OSError(28, "No space left"))
    assert "download" in plain_failure(zipfile.BadZipFile("bad"))
    junk = plain_failure(RuntimeError("/tmp/x sha256=abc123"))
    assert not BANNED.search(junk)


def test_marker_roundtrip_and_helper_failure():
    tmp = tempfile.mkdtemp()
    install = os.path.join(tmp, "PuckDynasty")
    os.makedirs(os.path.join(install, "saves"))
    open(os.path.join(install, "VERSION"), "w").write("0.26.78")
    open(os.path.join(install, "saves", "career.hm"), "w").write("CAREER")

    # Failed apply: old version + saves intact, failure marker left.
    rc = updater.cli(["x", "--apply-update",
                      os.path.join(tmp, "missing-stage"), install])
    assert rc == 1
    assert open(os.path.join(install, "VERSION")).read() == "0.26.78"
    assert open(os.path.join(install, "saves", "career.hm")).read() == "CAREER"
    marker = updater.take_update_marker(install)
    assert marker["status"] == "failed"
    assert updater.take_update_marker(install) is None  # consumed once

    # Successful apply: done marker carries the new version.
    stage = os.path.join(tmp, "stage")
    os.makedirs(stage)
    open(os.path.join(stage, "VERSION"), "w").write("0.26.79")
    updater.apply_update(stage, install, relaunch=False)
    marker = updater.take_update_marker(install)
    assert marker == {"status": "done", "version": "0.26.79"}
    assert open(os.path.join(install, "saves", "career.hm")).read() == "CAREER"


def test_hash_refusal_is_plain():
    tmp = tempfile.mkdtemp()
    payload = os.path.join(tmp, "p.zip")
    with zipfile.ZipFile(payload, "w") as z:
        z.writestr("VERSION", "9.9.9")
    try:
        updater.stage_payload(payload, "0" * 64)
        assert False, "hash mismatch must still be refused"
    except ValueError as exc:
        assert not BANNED.search(str(exc)), str(exc)
        assert plain_failure(exc) == str(exc)


def test_launch_reports_done_then_failed(tmp_path, monkeypatch):
    tmp = str(tmp_path)
    real_install_dir = updater.install_dir
    updater.install_dir = lambda: tmp
    monkeypatch.delenv("PD_NO_UPDATE_CHECK", raising=False)
    try:
        updater.write_update_marker(tmp, "done", "0.26.79")
        schedule_update_check(_app, delay_ms=0)
        assert pump_until(lambda: getattr(_app, "_update_flows", [])
                          and isinstance(_app._update_flows[-1],
                                         UpdateDialog))
        dialog = _app._update_flows[-1]
        assert dialog.state == "done"
        assert_plain(dialog, "You're up to date!", "0.26.79", "Play")
        dialog.close()

        updater.write_update_marker(tmp, "failed", "0.26.78")
        schedule_update_check(_app, delay_ms=0)
        assert pump_until(lambda: isinstance(_app._update_flows[-1],
                                             UpdateFlow))
        dialog = _app._update_flows[-1].dialog
        assert dialog.state == "failed"
        assert_plain(dialog, "didn't finish", "Try again", "saves are fine")
        dialog.close()
    finally:
        updater.install_dir = real_install_dir


def main():
    for fn in (test_prompt_progress_done_states,
               test_flow_success_and_failure_retry,
               test_plain_failure_wording,
               test_marker_roundtrip_and_helper_failure,
               test_hash_refusal_is_plain,
               test_launch_reports_done_then_failed):
        fn()
        print(f"  {fn.__name__}: ok")
    print("test_update_dialog_ux: PASS")


if __name__ == "__main__":
    main()
