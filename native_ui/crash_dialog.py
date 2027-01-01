"""Crash dialog: what the player sees when the game dies.

Extracted from puck_dynasty_native so it can be filmed/tested
offscreen. UX rules (feedback lane):
- Say plainly the game has to close; don't claim the save is safe
  or lost -- we don't know. Point at the last save/autosave.
- One preferred action: Export report bundle (one zip to attach).
  The raw report path is shown selectable, with Copy path and
  Open logs folder so nobody has to retype a %LOCALAPPDATA% path.
- Export failure is NEVER silent (it used to be ``except: pass``):
  readable reason + the fallback (attach the report file itself).
- Nothing is sent anywhere; the bundle is a local file the player
  chooses to attach. Say so.
"""
import logging
import os

log = logging.getLogger(__name__)


def build_crash_dialog(path, parent=None, export_fn=None,
                       open_folder_fn=None):
    """Return (dialog, buttons dict). Caller execs it.

    export_fn() -> bundle path or None (default crash_report's).
    open_folder_fn(dir) -> bool (default QDesktopServices).
    Injectable so tests/film drive the real dialog without a
    real crash or a real file manager.
    """
    from PySide6.QtWidgets import QMessageBox

    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Critical)
    box.setWindowTitle("Puck Dynasty crashed")
    if path:
        box.setText(
            "Something went wrong and Puck Dynasty has to close.\n\n"
            "When you relaunch, load your last save from Load Game. "
            "If the game closed while it was saving, or anything looks "
            "wrong, load an older save or autosave instead and don't "
            "overwrite it.\n\n"
            "A crash report was saved on this PC (nothing is sent "
            "anywhere automatically). Export the report bundle — "
            "one zip — and attach it to your beta report, with a "
            "note on what you clicked just before it died.")
        box.setDetailedText(f"Crash report file:\n{path}")
    else:
        box.setText(
            "Something went wrong and Puck Dynasty has to close.\n\n"
            "When you relaunch, load your last save from Load Game. "
            "If the game closed while it was saving, or anything looks "
            "wrong, load an older save or autosave instead and don't "
            "overwrite it.\n\n"
            "No crash report could be written (the logs folder "
            "may not be writable). Please note what you clicked "
            "just before it died in your beta report.")
    buttons = {}
    buttons["export"] = box.addButton(
        "Export report bundle", QMessageBox.ActionRole)
    buttons["open"] = box.addButton(
        "Open logs folder", QMessageBox.ActionRole)
    if path:
        buttons["copy"] = box.addButton(
            "Copy report path", QMessageBox.ActionRole)
    buttons["close"] = box.addButton(QMessageBox.Close)
    box.setDefaultButton(buttons["export"])

    def _export():
        try:
            if export_fn is not None:
                bundle = export_fn()
            else:
                from crash_report import export_report_bundle
                bundle = export_report_bundle()
        except Exception as e:
            log.exception("crash bundle export failed")
            bundle = None
            _export_error = e
        else:
            _export_error = None
        from PySide6.QtWidgets import QMessageBox as _MB
        if bundle:
            _MB.information(
                box, "Report bundle ready",
                f"Saved to:\n{bundle}\n\nAttach that one zip to "
                "your beta report. It contains recent crash "
                "reports and a redacted log tail — no save data, "
                "no settings, and nothing was sent anywhere.")
        else:
            from native_ui.user_errors import friendly_error
            detail = (friendly_error(_export_error,
                                     "The bundle couldn't be created")
                      if _export_error is not None else
                      "The bundle couldn't be created.")
            _MB.warning(
                box, "Bundle export failed",
                detail + "\n\nAttach the crash report file itself "
                "instead"
                + (f":\n{path}" if path else
                   " (use Open logs folder to find it)."))

    def _open():
        target = os.path.dirname(os.path.abspath(path)) if path else None
        if target is None:
            try:
                from crash_report import log_dir
                target = log_dir()
            except Exception:
                log.exception("crash dialog: log_dir failed")
                target = None
        ok = False
        if target:
            try:
                if open_folder_fn is not None:
                    ok = bool(open_folder_fn(target))
                else:
                    from PySide6.QtCore import QUrl
                    from PySide6.QtGui import QDesktopServices
                    ok = bool(QDesktopServices.openUrl(
                        QUrl.fromLocalFile(target)))
            except Exception:
                log.exception("crash dialog: open folder failed")
        if not ok:
            from PySide6.QtWidgets import QMessageBox as _MB
            _MB.warning(
                box, "Couldn't open the logs folder",
                "The folder couldn't be opened automatically."
                + (f"\n\nIt is:\n{target}" if target else ""))

    def _copy():
        try:
            from PySide6.QtWidgets import QApplication
            QApplication.clipboard().setText(str(path))
            buttons["copy"].setText("Path copied")
        except Exception:
            log.exception("crash dialog: copy path failed")

    buttons["export"].clicked.connect(_export)
    buttons["open"].clicked.connect(_open)
    if path:
        buttons["copy"].clicked.connect(_copy)
    box._lane5_buttons = buttons
    return box, buttons


def show_crash_dialog(path):
    """Best-effort modal; only when a QApplication already exists."""
    try:
        from PySide6.QtWidgets import QApplication
        if QApplication.instance() is None:
            log.error("crash with no QApplication; report at %s", path)
            return False
        box, _buttons = build_crash_dialog(path)
        box.exec()
        return True
    except Exception:
        log.exception("crash dialog failed (report at %s)", path)
        return False
