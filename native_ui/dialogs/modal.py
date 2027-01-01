"""Centralized modal dialogs with automation bypass.

Root-cause fix for automation hard-blocks: every QMessageBox / QDialog.exec()
/ QInputDialog call in native_ui goes through these helpers, so a single choke
point honors ``PUCK_DYNASTY_NO_MODAL=1``. Visual test bots and scripted UI
drivers set that env var; real users are unaffected (helpers delegate to the
real Qt calls with identical signatures).

API mirrors the Qt statics so migration is mechanical:
    QMessageBox.information(p, t, m)  ->  modal.information(p, t, m)
    QMessageBox.question(p, t, m)     ->  modal.question(p, t, m)
    dlg.exec()                        ->  modal.exec_dialog(dlg)
    QInputDialog.getText(...)         ->  modal.get_text(...)

Automation behavior (env var set):
  - information / warning / critical: log + return QMessageBox.Ok (no block)
  - question: log + return QMessageBox.No (safe default: do NOT perform the
    action being confirmed; destructive confirms must never auto-accept)
  - exec_dialog: log + return QDialog.Rejected (dialog treated as dismissed)
  - get_text / get_item / get_int: log + return ("", False) / (0, False) so
    the caller takes its cancel path

All wrappers are pass-through (*args/**kwargs), so they accept any signature
the underlying Qt static accepts.
"""
import contextlib
import os

from PySide6.QtWidgets import QDialog, QMessageBox


@contextlib.contextmanager
def _suspend_progress_dialogs():
    """Hide any visible sim-progress modal while another modal execs.

    Beta22 footage root (modal trap): on_continue's progress dialog is
    modal via show(), and simulate_day's _ui_notify handlers exec a
    SECOND modal (Daily Results / blockers / ask-*) on top of it.
    Dismissing the top dialog left the progress modal still open
    underneath, eating the next tile click and making Escape look
    inconsistent (one press per stacked dialog). One modal at a time:
    suspend the progress surface for the nested dialog's lifetime and
    restore it afterwards iff the worker is still running (the
    dialog's _closed flag is set when run_threaded finishes/abandons).
    """
    suspended = []
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is not None:
            for w in app.topLevelWidgets():
                if (type(w).__name__ == "SimProgressDialog"
                        and w.isVisible() and w.isModal()
                        and not getattr(w, "_closed", False)):
                    w.hide()
                    suspended.append(w)
    except Exception:
        suspended = []
    try:
        yield
    finally:
        for w in suspended:
            try:
                if not getattr(w, "_closed", False):
                    w.show()
                    w.raise_()
            except Exception as e:
                print(f"[modal] progress restore failed: {e}")


def automation_bypass():
    """True when scripted UI drivers should skip modal dialogs."""
    return os.environ.get("PUCK_DYNASTY_NO_MODAL") == "1"


def _short(text, n=140):
    try:
        s = str(text).replace("\n", " ")
    except Exception:
        s = "?"
    return s[:n]


def information(parent, title, text, *args, **kwargs):
    if automation_bypass():
        print(f"[modal:auto-skip] info '{title}': {_short(text)}")
        return QMessageBox.Ok
    with _suspend_progress_dialogs():
        return QMessageBox.information(parent, title, text, *args, **kwargs)


def warning(parent, title, text, *args, **kwargs):
    if automation_bypass():
        print(f"[modal:auto-skip] warning '{title}': {_short(text)}")
        return QMessageBox.Ok
    with _suspend_progress_dialogs():
        return QMessageBox.warning(parent, title, text, *args, **kwargs)


def critical(parent, title, text, *args, **kwargs):
    if automation_bypass():
        print(f"[modal:auto-skip] critical '{title}': {_short(text)}")
        return QMessageBox.Ok
    with _suspend_progress_dialogs():
        return QMessageBox.critical(parent, title, text, *args, **kwargs)


def question(parent, title, text, *args, **kwargs):
    """Yes/No confirmation. Under automation returns No (safe default)."""
    if automation_bypass():
        print(f"[modal:auto-skip] question '{title}': {_short(text)} -> No")
        return QMessageBox.No
    with _suspend_progress_dialogs():
        return QMessageBox.question(parent, title, text, *args, **kwargs)


def exec_dialog(dlg, name=None):
    """Run a QDialog modally, bypassed under automation.

    Returns the dialog result code. Under automation the dialog is treated
    as dismissed (Rejected) without ever blocking.
    """
    try:
        label = name or _short(dlg.windowTitle())
    except Exception:
        label = "dialog"
    if automation_bypass():
        print(f"[modal:auto-skip] dialog '{label}' not exec'd -> Rejected")
        return QDialog.Rejected
    with _suspend_progress_dialogs():
        return dlg.exec()


def get_text(parent, title, label, *args, **kwargs):
    """QInputDialog.getText wrapper. Under automation: cancelled."""
    if automation_bypass():
        print(f"[modal:auto-skip] getText '{title}' -> cancelled")
        return "", False
    from PySide6.QtWidgets import QInputDialog
    with _suspend_progress_dialogs():
        return QInputDialog.getText(parent, title, label, *args, **kwargs)


def get_item(parent, title, label, items, *args, **kwargs):
    """QInputDialog.getItem wrapper. Under automation: cancelled."""
    if automation_bypass():
        print(f"[modal:auto-skip] getItem '{title}' -> cancelled")
        return "", False
    from PySide6.QtWidgets import QInputDialog
    with _suspend_progress_dialogs():
        return QInputDialog.getItem(parent, title, label, items, *args, **kwargs)


def get_int(parent, title, label, *args, **kwargs):
    """QInputDialog.getInt wrapper. Under automation: cancelled."""
    if automation_bypass():
        print(f"[modal:auto-skip] getInt '{title}' -> cancelled")
        return 0, False
    from PySide6.QtWidgets import QInputDialog
    with _suspend_progress_dialogs():
        return QInputDialog.getInt(parent, title, label, *args, **kwargs)


def confirm(parent, title, text):
    """Convenience Yes/No confirm. Returns True if user said Yes."""
    return question(parent, title, text,
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No) == QMessageBox.Yes


# ---------------------------------------------------------------------------
# Responsive clamp (Lane C port of Dec 24 Tk popup_system fix).
# Tk fix: non-destructive clamp to window, re-fit on resize/DPI, text wraps
# to card width, Escape closes top card only. Native reality check
# 2026-12-24: 388 raw QMessageBox/QDialog call sites bypass the wrappers
# above, so clamping must be app-level, not per-call-site. This filter
# clamps every QDialog on Show to 92% of the available screen, wraps long
# labels, and re-clamps when the parent window shrinks. Wanted size is
# remembered and restored when space allows (non-destructive).
# ---------------------------------------------------------------------------
from PySide6.QtCore import QEvent, QObject


class DialogClampFilter(QObject):
    # Beta9 perf: app-level filter sees EVERY Qt event (86k in one
    # news refresh x2). Single type() call + cached enum members;
    # the old body called event.type() up to twice and re-resolved
    # QEvent.Show/Resize attributes per event.
    _SHOW = QEvent.Show
    _RESIZE = QEvent.Resize

    def eventFilter(self, obj, event):
        t = event.type()
        if t is self._SHOW or t is self._RESIZE:
            try:
                if isinstance(obj, QDialog):
                    self._clamp(obj, only_shrink=t is self._RESIZE)
            except Exception:
                pass
        return False

    @staticmethod
    def _clamp(dlg, only_shrink=False):
        from PySide6.QtWidgets import QApplication, QLabel
        screen = dlg.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        max_w, max_h = int(avail.width() * 0.92), int(avail.height() * 0.92)
        wanted = getattr(dlg, "_lane_c_wanted", None)
        if wanted is None:
            wanted = (dlg.width(), dlg.height())
            dlg._lane_c_wanted = wanted
        w = min(wanted[0], max_w)
        h = min(wanted[1], max_h)
        if only_shrink:
            w, h = min(dlg.width(), max_w), min(dlg.height(), max_h)
        if (w, h) != (dlg.width(), dlg.height()):
            dlg.resize(max(320, w), max(200, h))
        # wrap long body text to card width (Tk fix parity)
        for lbl in dlg.findChildren(QLabel):
            if len(lbl.text()) > 90 and not lbl.wordWrap():
                lbl.setWordWrap(True)
        # keep fully on-screen
        geo = dlg.frameGeometry()
        x = min(max(geo.x(), avail.x()), avail.x() + avail.width() - geo.width())
        y = min(max(geo.y(), avail.y()), avail.y() + avail.height() - geo.height())
        if (x, y) != (geo.x(), geo.y()):
            dlg.move(x, y)


def install_dialog_clamp(app):
    """Install once on QApplication; returns the filter (keep a ref)."""
    f = DialogClampFilter(app)
    app.installEventFilter(f)
    return f
