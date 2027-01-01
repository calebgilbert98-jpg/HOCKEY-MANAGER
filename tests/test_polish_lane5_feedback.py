"""Polish lane 5 FEEDBACK: honest progress, readable errors,
crash-bundle UX, no silent-failure masking on top user paths."""
import errno
import os
import sys
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


# -- readable errors ---------------------------------------------------
def test_friendly_permission_no_errno_no_home_path():
    from native_ui.user_errors import friendly_error
    home = os.path.expanduser("~")
    e = PermissionError(errno.EACCES, "Permission denied",
                        os.path.join(home, "saves", "career.hm"))
    msg = friendly_error(e, "Couldn't load career.hm")
    assert "Errno" not in msg and home not in msg
    assert "read-only" in msg and "career.hm" in msg


def test_friendly_disk_full_and_port_and_generic():
    from native_ui.user_errors import friendly_error
    full = friendly_error(OSError(errno.ENOSPC, "No space"),
                          "Save failed")
    assert "disk is full" in full and "not overwritten" in full
    port = friendly_error(OSError(errno.EADDRINUSE, "in use"),
                          "Couldn't host on port 27107")
    assert "already in use" in port and "27107" in port
    gen = friendly_error(RuntimeError("boom " + "x" * 500),
                         "Couldn't start your career")
    assert "unexpected" in gen and len(gen) < 700
    assert "Details:" in gen  # detail kept, not masked


def test_clean_engine_message_redacts_and_keeps_cause():
    from native_ui.user_errors import clean_engine_message
    home = os.path.expanduser("~")
    msg = clean_engine_message(
        f"Load failed and the previous game was restored. ({home}/x.hm)",
        "Couldn't load x.hm")
    assert "previous game was restored" in msg and home not in msg
    assert clean_engine_message("", "Couldn't load") == ""


def test_log_and_friendly_logs(caplog):
    import logging
    from native_ui.user_errors import log_and_friendly
    with caplog.at_level(logging.ERROR):
        try:
            raise ValueError("kaput")
        except ValueError as e:
            msg = log_and_friendly(e, "Save failed", "test/save")
    assert "Save failed" in msg
    assert any("kaput" in r.getMessage() or r.exc_info
               for r in caplog.records)


# -- honest progress ---------------------------------------------------
def test_load_overlay_indeterminate_no_fake_zero_or_checklist():
    _app()
    from PySide6.QtWidgets import QWidget
    from native_ui.screens.setup import CareerProgressOverlay
    host = QWidget(); host.resize(1200, 800)
    ov = CareerProgressOverlay(host); ov.resize(1200, 800)
    ov.start("Loading your career…", show_cancel=False,
             note="Reading your save — no percentage is shown.")
    ov.set_progress(None, "Loading game", "career.hm")
    assert ov._bar.maximum() == 0            # indeterminate
    assert "%" not in ov._bar.format()       # no fake 0%
    assert ov._checklist.text() == ""        # no fake stage
    assert "no percentage" in ov._note.text()
    assert "Building the full league" not in ov._note.text()
    ov.stop()
    # New-career path still determinate/monotonic with real %.
    ov.start(team_name="Boston Bruins")
    ov.set_progress(50, "Generating league database")
    assert ov._bar.maximum() == 100 and ov._bar.value() == 35
    assert "Building the full league" in ov._note.text()
    ov.stop()


def test_run_off_ui_thread_value_and_reraise():
    _app()
    from native_ui.screens.setup import _run_off_ui_thread
    assert _run_off_ui_thread(lambda: 41 + 1) == 42
    try:
        _run_off_ui_thread(lambda: (_ for _ in ()).throw(
            RuntimeError("disk")))
        raise AssertionError("should re-raise")
    except RuntimeError:
        pass


# -- crash bundle UX ---------------------------------------------------
def test_crash_dialog_buttons_and_copy(tmp_path, monkeypatch):
    _app()
    monkeypatch.setenv("PD_CRASH_DIR", str(tmp_path))
    import crash_report as cr
    try:
        raise RuntimeError("boom")
    except RuntimeError as e:
        path = cr.write_crash_report(e, context="test")
    from native_ui.crash_dialog import build_crash_dialog
    opened = []
    box, btns = build_crash_dialog(
        path, open_folder_fn=lambda d: opened.append(d) or True)
    assert set(btns) == {"export", "open", "copy", "close"}
    assert "nothing is sent" in box.text()
    # A crash can happen in the middle of a save: say what to do then.
    assert "may not open" in box.text() and "autosave" in box.text()
    btns["copy"].click()
    from PySide6.QtWidgets import QApplication
    assert QApplication.clipboard().text() == path
    btns["open"].click()
    assert opened == [str(tmp_path)]
    box.close()


def test_crash_dialog_export_success_and_failure_not_silent(
        tmp_path, monkeypatch):
    _app()
    monkeypatch.setenv("PD_CRASH_DIR", str(tmp_path))
    import crash_report as cr
    try:
        raise RuntimeError("boom")
    except RuntimeError as e:
        path = cr.write_crash_report(e, context="test")
    # Real bundle: zip with manifest naming build, no saves.
    (tmp_path / "career.hm").write_bytes(b"save")
    bundle = cr.export_report_bundle()
    names = zipfile.ZipFile(bundle).namelist()
    assert "manifest.json" in names
    assert not any(n.endswith(".hm") for n in names)
    import json
    manifest = json.loads(zipfile.ZipFile(bundle).read("manifest.json"))
    assert manifest["version"] and "build" in manifest
    # Failure path surfaces a warning dialog (not except: pass).
    from PySide6.QtWidgets import QMessageBox
    seen = []
    monkeypatch.setattr(QMessageBox, "warning",
                        staticmethod(lambda *a, **k: seen.append(a)))
    from native_ui.crash_dialog import build_crash_dialog
    def _boom_export():
        raise PermissionError(errno.EACCES, "denied",
                              str(tmp_path / "b.zip"))
    box, btns = build_crash_dialog(path, export_fn=_boom_export)
    btns["export"].click()
    assert seen and "Bundle export failed" in str(seen[0])
    assert "Attach the crash report file itself" in str(seen[0])
    box.close()


def test_crash_dialog_no_report_written():
    _app()
    from native_ui.crash_dialog import build_crash_dialog
    box, btns = build_crash_dialog(None)
    assert "No crash report could be written" in box.text()
    assert "copy" not in btns
    box.close()


# -- engine reason surfaced --------------------------------------------
def test_last_save_error_set_and_cleared(tmp_path):
    from save_load_system import GameSaveManager
    import inspect
    src = inspect.getsource(GameSaveManager)
    assert "_last_save_error" in src
    # Behavioural: advance-running refusal names the reason.
    sm = GameSaveManager.__new__(GameSaveManager)
    sm._last_save_error = ""
    sm._advance_in_progress_elsewhere = lambda: True
    assert sm.save_game("x.hm") is False
    assert "day advance is still running" in sm._last_save_error
    assert sm.save_enhanced_game("x.hm") is False
    assert "day advance" in sm._last_save_error


def test_top_paths_no_raw_exception_in_user_text():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for rel in ("native_ui/screens/setup.py",
                "native_ui/screens/save.py"):
        src = open(os.path.join(root, rel)).read()
        for bad in ('f"Load failed: {e}"', 'f"Save failed: {e}"',
                    'f"Delete failed: {e}"', 'f"Import failed: {e}"',
                    'f"Host failed: {e}"'):
            assert bad not in src, (rel, bad)
    # Load warnings/engine reason wired in both load UIs.
    for rel in ("native_ui/screens/setup.py",
                "native_ui/screens/save.py"):
        src = open(os.path.join(root, rel)).read()
        assert "_last_load_error" in src and "_last_load_warnings" in src
