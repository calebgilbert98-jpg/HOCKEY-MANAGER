"""Crash-capture guards: ring buffer, redaction, bundle, hooks."""
import os
import sys
import threading
import zipfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
import crash_report as cr


@pytest.fixture(autouse=True)
def crash_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("PD_CRASH_DIR", str(tmp_path))
    cr._ring.clear()
    cr.set_state_metadata({})
    cr.register_state_provider(None)
    return tmp_path


@pytest.fixture(autouse=True)
def _hooks_back(monkeypatch):
    """What install_crash_hooks() puts in place goes with the test."""
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(sys, "unraisablehook", sys.unraisablehook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)


def _boom():
    raise RuntimeError(f"boom in {os.path.expanduser('~')}/secret.hm")


def test_report_has_actions_state_and_redacted_traceback(crash_dir):
    cr.record_action("screen:hub")
    cr.record_action("screen:roster")
    cr.set_state_metadata({"screen": "roster",
                           "career_date": "2026-10-30",
                           "user_team": "Boston Bruins",
                           "nested": {"attributes": [99]}})  # dropped
    try:
        _boom()
    except RuntimeError as e:
        path = cr.write_crash_report(e, context="test")
    text = open(path).read()
    assert "screen:hub" in text and "screen:roster" in text
    assert "Boston Bruins" in text and "2026-10-30" in text
    assert "attributes" not in text
    assert os.path.expanduser("~") not in text
    assert "<home>" in text
    assert sys.executable not in text  # basename only, no username path


def test_ring_buffer_capped():
    for i in range(200):
        cr.record_action(f"screen:s{i}")
    actions = cr.recent_actions()
    assert len(actions) == cr._RING_MAX
    assert actions[-1][1] == "screen:s199"


def test_bundle_contains_reports_no_saves(crash_dir):
    (crash_dir / "career.hm").write_bytes(b"save-data")
    cr.record_action("screen:hub")
    try:
        _boom()
    except RuntimeError as e:
        cr.write_crash_report(e, context="test")
    bundle = cr.export_report_bundle()
    assert bundle and os.path.isfile(bundle)
    names = zipfile.ZipFile(bundle).namelist()
    assert any(n.startswith("crash_") for n in names)
    assert "manifest.json" in names
    assert not any(n.endswith(".hm") for n in names)


def test_thread_hook_writes_report(crash_dir):
    cr.install_crash_hooks()
    cr.install_crash_hooks()  # idempotent

    def bad():
        raise ValueError("thread boom")

    t = threading.Thread(target=bad, name="sim-worker")
    t.start(); t.join()
    reports = [n for n in os.listdir(crash_dir)
               if n.startswith("crash_")]
    assert reports
    text = open(os.path.join(crash_dir, reports[0])).read()
    assert "thread sim-worker" in text
    assert "ValueError" in text


def test_state_provider_sampled_and_sanitized(crash_dir):
    cr.register_state_provider(
        lambda: {"career_date": "2027-01-01", "blob": [1, 2]})
    path = cr.write_crash_report(None, context="test")
    text = open(path).read()
    assert "2027-01-01" in text and "blob" not in text


def test_log_dir_override(crash_dir):
    assert cr.log_dir() == str(crash_dir)
