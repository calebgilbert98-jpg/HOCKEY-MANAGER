"""In-app update, in plain words.

The player should never need to know what a hash, a path or a payload
is. One screen at a time, one obvious button:

  prompt    "A new version is ready"        [Update now] [Not now]
  progress  bar + "Downloading…"            (no buttons, just wait)
  done      "You're up to date! Version X"  [Play]   (shown after the
            game restarts itself, via the helper's marker file)
  failed    "The update didn't finish"      [Try again] [Not now]

Every screen repeats the reassurance that matters: saves are safe.
Technical detail (the real exception) goes to logs/update.log for
support, never on screen. SHA verification stays inside updater.py.
"""
import errno
import os
import sys
import tempfile
import threading
import urllib.error
import zipfile

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QDialog, QLabel,
                               QProgressBar, QPushButton, QVBoxLayout,
                               QHBoxLayout)

from native_ui import updater
from native_ui.brand import LOGO, BrandMark

try:
    from native_ui.theme import TOKENS as _T
except Exception:  # theme is cosmetic; never block an update on it
    _T = {"bg": "#0a0e17", "panel": "#0d1320", "border": "#1e2a44",
          "text": "#e8edf5", "muted": "#9aa4b8", "accent": "#3B82F6",
          "accent_dark": "#2563eb", "gold": "#e8b34b", "good": "#22c55e",
          "warn": "#eab308"}

_SAVES_SAFE = "Your saves and settings stay exactly as they are."

_STYLE = f"""
QDialog#updateDialog {{ background: {_T['panel']}; }}
QLabel {{ color: {_T['text']}; background: transparent; }}
QLabel#updateTitle {{ font-size: 21px; font-weight: bold; }}
QLabel#updateBody {{ font-size: 14px; color: {_T['text']}; }}
QLabel#updateReassure {{ font-size: 13px; color: {_T['good']}; }}
QLabel#updateStatus {{ font-size: 14px; color: {_T['muted']}; }}
QPushButton#updatePrimary {{
    background: {_T['accent']}; color: white; border: none;
    border-radius: 8px; padding: 12px 28px;
    font-size: 16px; font-weight: bold; }}
QPushButton#updatePrimary:hover {{ background: {_T['accent_dark']}; }}
QPushButton#updateSecondary {{
    background: transparent; color: {_T['muted']};
    border: 1px solid {_T['border']}; border-radius: 8px;
    padding: 12px 20px; font-size: 14px; }}
QProgressBar {{
    background: {_T['bg']}; border: 1px solid {_T['border']};
    border-radius: 8px; height: 18px; text-align: center;
    color: {_T['text']}; font-size: 12px; }}
QProgressBar::chunk {{ background: {_T['accent']}; border-radius: 7px; }}
"""


def plain_failure(exc):
    """Turn any update error into one plain sentence for the player.
    The real error is logged separately; it is never shown."""
    if isinstance(exc, (urllib.error.URLError, ConnectionError,
                        TimeoutError)):
        return ("The game couldn't reach the internet to get the "
                "update. Check your connection and try again.")
    if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
        return ("There isn't enough free space on this computer for "
                "the update. Free up some space and try again.")
    if isinstance(exc, zipfile.BadZipFile):
        return "The update didn't download completely. Try again."
    if isinstance(exc, ValueError) and str(exc).startswith(
            ("The update didn't", "That update file")):
        return str(exc)  # already plain (see updater.stage_payload)
    return "Something went wrong while updating. Try again."


def _log_detail(exc):
    """Keep the technical detail where support can find it: a log
    file, not the player's screen."""
    try:
        folder = os.path.join(updater.user_data_dir(), "logs")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "update.log"), "a") as f:
            f.write(f"{type(exc).__name__}: {exc}\n")
    except OSError:
        pass


class UpdateDialog(QDialog):
    """One dialog, four plain states. Buttons emit signals; the flow
    controller below does the work."""
    update_clicked = Signal()
    retry_clicked = Signal()
    dismissed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("updateDialog")
        self.setWindowTitle("Puck Dynasty update")
        self.setModal(True)
        self.setFixedWidth(460)
        self.setStyleSheet(_STYLE)
        self.state = None
        try:
            from native_ui.app_icon import app_icon
            icon = app_icon()
            if icon is not None:
                self.setWindowIcon(icon)
        except Exception:
            pass

        self._glyph = QLabel("", alignment=Qt.AlignCenter)
        self._glyph.setStyleSheet("font-size: 44px; font-weight: bold;")
        self._title = QLabel("", objectName="updateTitle",
                             alignment=Qt.AlignCenter, wordWrap=True)
        self._body = QLabel("", objectName="updateBody",
                            alignment=Qt.AlignCenter, wordWrap=True)
        self._reassure = QLabel("", objectName="updateReassure",
                                alignment=Qt.AlignCenter, wordWrap=True)
        self._status = QLabel("", objectName="updateStatus",
                              alignment=Qt.AlignCenter, wordWrap=True)
        self._bar = QProgressBar(minimum=0, maximum=100, value=0)
        self._primary = QPushButton("", objectName="updatePrimary")
        self._primary.setDefault(True)
        self._secondary = QPushButton("Not now",
                                      objectName="updateSecondary")
        self._primary.clicked.connect(self._on_primary)
        self._secondary.clicked.connect(self._on_secondary)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self._secondary)
        buttons.addWidget(self._primary)
        buttons.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(12)
        layout.addWidget(BrandMark(LOGO, 52, look=None), 0, Qt.AlignCenter)
        for w in (self._glyph, self._title, self._body, self._reassure,
                  self._status, self._bar):
            layout.addWidget(w)
        layout.addSpacing(6)
        layout.addLayout(buttons)

    # -- states -----------------------------------------------------
    def _show(self, state, glyph, colour, title, body, reassure,
              primary=None, secondary=False, bar=False, status=""):
        self.state = state
        self._glyph.setText(glyph)
        self._glyph.setStyleSheet(
            f"font-size: 44px; font-weight: bold; color: {colour};")
        self._glyph.setVisible(bool(glyph))
        self._title.setText(title)
        self._body.setText(body)
        self._body.setVisible(bool(body))
        self._reassure.setText(reassure)
        self._reassure.setVisible(bool(reassure))
        self._status.setText(status)
        self._status.setVisible(bar)
        self._bar.setVisible(bar)
        self._primary.setText(primary or "")
        self._primary.setVisible(bool(primary))
        self._secondary.setVisible(secondary)
        if primary:
            self._primary.setFocus()
        self.adjustSize()

    def show_prompt(self, new_version, current_version):
        self._show(
            "prompt", "★", _T["gold"], "A new version is ready",
            f"Version {new_version} is ready.\n"
            f"You're on version {current_version}.",
            f"✓ {_SAVES_SAFE}\n"
            "The game restarts by itself when it's done.",
            primary="Update now", secondary=True)

    def show_progress(self, percent=None, status="Downloading the update…"):
        self._show("progress", "", _T["accent"], "Updating the game",
                   "", "Your saves stay safe. Please don't close the game.",
                   bar=True, status=status)
        if percent is None:  # size unknown: moving bar, no fake number
            self._bar.setRange(0, 0)
        else:
            self._bar.setRange(0, 100)
            self._bar.setValue(max(0, min(100, int(percent))))

    def show_done(self, version):
        self._show(
            "done", "✓", _T["good"], "You're up to date!",
            f"The game is now version {version}." if version
            else "The game is up to date.",
            "✓ Your saves are right where you left them.",
            primary="Play")

    def show_failed(self, message):
        self._show(
            "failed", "!", _T["warn"], "The update didn't finish",
            message,
            "✓ Your game and saves are fine — nothing was lost. "
            "If the swap had started, your previous version was "
            "put back automatically.",
            primary="Try again", secondary=True)

    # -- input ------------------------------------------------------
    def _on_primary(self):
        if self.state == "prompt":
            self.update_clicked.emit()
        elif self.state == "failed":
            self.retry_clicked.emit()
        elif self.state == "done":
            self.dismissed.emit()
            self.accept()

    def _on_secondary(self):
        self.dismissed.emit()
        self.reject()

    def reject(self):  # Esc / close button
        if self.state == "progress":
            return  # mid-update: closing helps nobody
        self.dismissed.emit()
        super().reject()

    def closeEvent(self, event):
        if self.state == "progress":
            event.ignore()
        else:
            super().closeEvent(event)


class _Signals(QObject):
    progress = Signal(object, str)   # percent or None, status words
    staged = Signal(str)
    failed = Signal(object)          # the exception; shown plainly
    found = Signal(object)           # manifest dict or None
    check_failed = Signal(object)


def _fetch(manifest, progress):
    """Download + verify + unpack. Runs on a worker thread."""
    dest = os.path.join(tempfile.mkdtemp(prefix="pd-download-"),
                        manifest["payload_name"])
    updater.download(
        manifest["payload_url"], dest,
        progress=lambda done, total: progress(
            int(done * 100 / total) if total else None,
            "Downloading the update…"))
    progress(None, "Checking the update is safe…")
    return updater.stage_payload(dest, manifest.get("sha256"))


class UpdateFlow(QObject):
    """Drives one dialog through prompt -> progress -> restart, or
    failed -> Try again. Seams (fetch/helper/quit/check) exist so
    tests can run the whole flow offscreen without touching disk,
    network, or the real app's life."""

    def __init__(self, dialog, manifest=None, fetch=None, helper=None,
                 quit_app=None, check=None, parent=None):
        super().__init__(parent)
        self.dialog = dialog
        self.manifest = manifest
        self._fetch = fetch or _fetch
        self._helper = helper or (
            lambda stage: updater.launch_helper(stage,
                                                updater.install_dir()))
        self._quit = quit_app or QApplication.quit
        self._check = check or updater.check_for_update
        self._sig = _Signals(self)
        # Queued: the download thread emits this.
        self._sig.progress.connect(self._on_progress, Qt.QueuedConnection)
        self._sig.staged.connect(self._on_staged)
        self._sig.failed.connect(self._on_failed)
        self._sig.found.connect(self._on_found)
        self._sig.check_failed.connect(self._on_failed)
        dialog.update_clicked.connect(self.start)
        dialog.retry_clicked.connect(self.retry)

    def prompt(self):
        self.dialog.show_prompt(self.manifest["version"],
                                updater.current_version())
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()

    def start(self):
        """Player pressed Update now (or Try again with a manifest)."""
        self.dialog.show_progress(0)
        self.dialog.show()

        def work():
            try:
                stage = self._fetch(
                    self.manifest,
                    lambda pct, words: self._sig.progress.emit(pct, words))
                self._sig.staged.emit(stage)
            except Exception as exc:  # shown plainly, logged in detail
                self._sig.failed.emit(exc)
        threading.Thread(target=work, daemon=True).start()

    def retry(self):
        if self.manifest:
            self.start()
            return
        # Came from a failed marker after restart: look again first.
        self.dialog.show_progress(None, "Looking for the update…")
        self.dialog.show()

        def work():
            try:
                self._sig.found.emit(self._check())
            except Exception as exc:
                self._sig.check_failed.emit(exc)
        threading.Thread(target=work, daemon=True).start()

    def _on_progress(self, pct, words):
        self.dialog.show_progress(pct, words)

    def _on_found(self, manifest):
        if manifest:
            self.manifest = manifest
            self.start()
        else:  # nothing newer: they already have the latest
            self.dialog.show_done(updater.current_version())

    def _on_staged(self, stage):
        self.dialog.show_progress(
            100, "Almost done — restarting the game…")
        try:
            self._helper(stage)
        except Exception as exc:
            self._on_failed(exc)
            return
        # Let the player read "Almost done" before the window goes;
        # the helper waits for exit, swaps files, relaunches, and the
        # new copy shows the "You're up to date!" screen.
        QTimer.singleShot(900, self._quit)

    def _on_failed(self, exc):
        _log_detail(exc)
        self.dialog.show_failed(plain_failure(exc))
        self.dialog.show()


def schedule_update_check(app, delay_ms=4000):
    """Called once at launch. Reports how the last update went, or
    quietly looks for a new one. Never blocks or breaks launch."""
    if os.environ.get("PD_NO_UPDATE_CHECK"):
        return
    keep = getattr(app, "_update_flows", None)
    if keep is None:
        keep = app._update_flows = []

    def run():
        try:
            updater.clean_update_temp()
        except OSError:
            pass  # leftover files must never stop the game starting
        marker = updater.take_update_marker()
        if marker and marker.get("status") == "done":
            dialog = UpdateDialog()
            dialog.show_done(marker.get("version")
                             or updater.current_version())
            keep.append(dialog)
            dialog.show()
            return
        if marker and marker.get("status") == "failed":
            dialog = UpdateDialog()
            flow = UpdateFlow(dialog)  # Try again re-checks, then runs
            keep.append(flow)
            dialog.show_failed(
                "The last update didn't finish. "
                "Press Try again when you're ready.")
            dialog.show()
            return

        if not getattr(sys, "frozen", False):
            return      # a source checkout: an update would replace it

        sig = _Signals(app)

        def work():
            try:
                manifest = updater.check_for_update()
                if manifest:
                    sig.found.emit(manifest)
            except Exception:
                pass  # offline / rate-limited: never bother the player

        def prompt(manifest):
            flow = UpdateFlow(UpdateDialog(), manifest)
            keep.append(flow)
            flow.prompt()

        sig.found.connect(prompt)
        threading.Thread(target=work, daemon=True).start()

    QTimer.singleShot(delay_ms, run)
