"""In-app update prompt: check in background, ask, download with
progress, hand off to the temp helper, quit so files can swap."""
import os, tempfile, threading
from PySide6.QtCore import QObject, Signal, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox, QProgressDialog
from native_ui import updater


class _Signals(QObject):
    found = Signal(object)
    progress = Signal(int, int)
    failed = Signal(str)
    staged = Signal(str)


def schedule_update_check(app, delay_ms=4000):
    if os.environ.get("PD_NO_UPDATE_CHECK"):
        return
    sig = _Signals(app)

    def work():
        try:
            m = updater.check_for_update()
            if m:
                sig.found.emit(m)
        except Exception:
            pass  # offline / rate-limited: never block launch

    def prompt(m):
        box = QMessageBox(QMessageBox.Information,
                          "Puck Dynasty update available",
                          f"Puck Dynasty {m['version']} is available "
                          f"(you have {updater.current_version()}).\n\n"
                          "Download and install now? Your saves and "
                          "settings are kept; the game restarts itself.",
                          QMessageBox.Yes | QMessageBox.No)
        from native_ui.app_icon import app_icon
        _icon = app_icon()
        if _icon is not None:
            box.setWindowIcon(_icon)
            box.setIconPixmap(_icon.pixmap(64, 64))
        if m.get("notes"):
            box.setDetailedText(m["notes"][:4000])
        if box.exec() != QMessageBox.Yes:
            return
        dlg = QProgressDialog("Downloading update…", None, 0, 100)
        dlg.setWindowTitle("Puck Dynasty update")
        if _icon is not None:
            dlg.setWindowIcon(_icon)
        dlg.show()
        sig.progress.connect(lambda d, t: dlg.setValue(
            int(d * 100 / t) if t else 0))
        sig.failed.connect(lambda e: (dlg.close(), QMessageBox.warning(
            None, "Update failed", e)))
        sig.staged.connect(lambda stage: (
            dlg.close(), updater.launch_helper(stage, updater.install_dir()),
            QApplication.quit()))

        def fetch():
            try:
                dest = os.path.join(tempfile.mkdtemp(), m["payload_name"])
                updater.download(m["payload_url"], dest,
                                 progress=lambda d, t: sig.progress.emit(d, t))
                sig.staged.emit(updater.stage_payload(dest, m.get("sha256")))
            except Exception as e:
                sig.failed.emit(str(e))
        threading.Thread(target=fetch, daemon=True).start()

    sig.found.connect(prompt)
    QTimer.singleShot(delay_ms, lambda: threading.Thread(
        target=work, daemon=True).start())
