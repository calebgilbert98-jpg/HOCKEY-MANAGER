"""Sim progress dialog + fallback-save helper for long sim operations.

Native Qt port of the mainline ``sim_progress.py`` and ``day_sim_loading.py``.

Two progress surfaces:
  * ``SimProgressDialog`` -- modal dialog with a progress bar and Cancel
    button. PROGRESS TRUTH (pass5, beta24 footage: modal showed 0% for a
    whole ~240s single-day advance -- a human-trust fail): the bar is
    INDETERMINATE (no percent claimed) until a caller reports an actual
    work fraction via ``update(fraction, ...)``; only then does it show
    that fraction as a percent. A worker that never reports (single-day
    Continue: simulate_day is monolithic, no fraction exists) therefore
    shows an honest indeterminate bar + elapsed clock, never a frozen
    lying 0%. ``update(None, status)`` is a status-only heartbeat. Two
    modes:
      - synchronous: caller pumps ``dlg.update(fraction, status)`` between
        sim steps so the app shows live progress instead of freezing;
      - threaded (``run_threaded``): the sim runs in a worker thread while
        the dialog stays responsive, with Cancel support.
  * ``DaySimLoadingOverlay`` -- non-modal toast pinned to the bottom-right
    corner for day simulation. Indeterminate spinner + status text. Never
    modal, never grabs focus (matches the mainline design note: it must not
    block the Game Day Watch/Quick choice).

Also ported:
  * ``create_fallback_save`` -- snapshot before a heavy sim; never raises.
  * ``confirm_heavy_sim`` / ``ask_heavy_sim`` -- heavy-sim confirmation gates.

All helpers are try/except guarded and never raise -- a broken progress UI
must never block the sim itself.
"""
import os
import queue
import time
import threading
from datetime import datetime

from PySide6.QtCore import (
    QCoreApplication, QObject, Qt, QThread, QTimer, Signal, Slot)
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout,
    QWidget,
)

from . import modal
from native_ui.theme import TOKENS, style_text


# ---------------------------------------------------------------------------
# SimProgressDialog
# ---------------------------------------------------------------------------

class SimProgressDialog(QDialog):
    """Modal progress dialog for a long sim operation.

    Usage:
        dlg = SimProgressDialog(parent, title="Simulating Playoffs",
                                warning="...")
        try:
            for i, step in enumerate(steps):
                ... do work ...
                dlg.update((i + 1) / len(steps), f"Working on {step}...")
        finally:
            dlg.close()

    For a cancelable background sim, use ``run_threaded`` instead.
    """

    def __init__(self, parent=None, title="Simulating...",
                 status="Starting...",
                 warning=("This can take a minute or two. The app may appear "
                          "frozen while it works -- this is normal."),
                 cancelable=False):
        super().__init__(parent)
        self._closed = False
        self._threaded = False      # run_threaded: stays until the work ends
        self._cancel_event = threading.Event()
        self._cancelable = bool(cancelable)

        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(460)
        self.setMaximumWidth(460)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(24, 20, 24, 20)

        title_lbl = QLabel(title)
        title_lbl.setObjectName("dialog-title")
        title_lbl.setAlignment(Qt.AlignCenter)
        layout.addWidget(title_lbl)

        self._status_lbl = QLabel(status)
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setAlignment(Qt.AlignCenter)
        style_text(self._status_lbl, "text", 13)
        layout.addWidget(self._status_lbl)

        # Pass5 laneD modal-truth fix (beta24 footage: Continue modal
        # sat at 0% for a whole advance -- the single-day worker
        # reports no fraction, so a determinate 0% was a lying label
        # and a human-trust fail). Start INDETERMINATE with no percent
        # claim; only a real update(fraction) from the worker makes
        # it determinate. An elapsed ticker proves liveness honestly.
        self._determinate = False
        self._fraction = None  # no work fraction reported: claim none
        self._started = time.monotonic()
        self._bar = QProgressBar()
        self._bar.setRange(0, 0)
        self._bar.setTextVisible(False)
        self._bar.setStyleSheet(
            f"QProgressBar {{ border: 1px solid {TOKENS['border_strong']}; border-radius: 4px;"
            f" background: {TOKENS['panel']}; height: 22px; text-align: center;"
            f" color: {TOKENS['text']}; font-size: 12px; }}"
            f"QProgressBar::chunk {{ background: {TOKENS['accent']}; border-radius: 3px; }}"
        )
        layout.addWidget(self._bar)

        self._elapsed_lbl = QLabel("Elapsed 0:00 \u2014 working\u2026")
        self._elapsed_lbl.setAlignment(Qt.AlignCenter)
        style_text(self._elapsed_lbl, "muted", 11)
        layout.addWidget(self._elapsed_lbl)
        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(500)
        self._elapsed_timer.timeout.connect(self._tick_elapsed)
        self._elapsed_timer.start()

        warn_lbl = QLabel(warning)
        warn_lbl.setWordWrap(True)
        warn_lbl.setAlignment(Qt.AlignCenter)
        style_text(warn_lbl, "muted", 11)
        layout.addWidget(warn_lbl)

        if self._cancelable:
            btn_row = QHBoxLayout()
            btn_row.addStretch()
            cancel_btn = QPushButton("Cancel")
            cancel_btn.setCursor(Qt.PointingHandCursor)
            cancel_btn.clicked.connect(self._on_cancel)
            btn_row.addWidget(cancel_btn)
            btn_row.addStretch()
            layout.addLayout(btn_row)

    def _tick_elapsed(self):
        try:
            secs = int(time.monotonic() - self._started)
            self._elapsed_lbl.setText(
                f"Elapsed {secs // 60}:{secs % 60:02d} \u2014 working\u2026")
        except Exception:
            pass

    @property
    def fraction(self):
        """Last actual work fraction reported, or None if none was.
        None means the bar is (honestly) indeterminate."""
        return self._fraction

    def _on_cancel(self):
        """User hit Cancel: the worker finishes the current step, then stops."""
        self._cancel_event.set()
        try:
            self._status_lbl.setText("Cancelling... finishing the current step.")
        except Exception:
            pass

    @property
    def cancel_event(self):
        """threading.Event the worker checks between sim steps."""
        return self._cancel_event

    def was_cancelled(self):
        return self._cancel_event.is_set()

    def update(self, fraction=None, status=None):
        """Advance the bar (0.0-1.0) and pump the UI. Safe to call often."""
        if self._closed:
            return
        try:
            if fraction is None:
                # Status-only heartbeat: stay indeterminate, claim no %.
                if status is not None:
                    self._status_lbl.setText(str(status))
                self._tick_elapsed()
                return
            self._fraction = max(0.0, min(1.0, float(fraction)))
            pct = self._fraction * 100.0
            if not self._determinate:
                self._determinate = True
                self._bar.setRange(0, 100)
                self._bar.setTextVisible(True)
            self._bar.setValue(int(pct))
            if status is not None:
                self._status_lbl.setText(str(status))
            # Pump the event loop so the dialog repaints during a
            # synchronous (same-thread) sim.
            from PySide6.QtWidgets import QApplication
            QApplication.processEvents()
        except Exception:
            pass

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            self._elapsed_timer.stop()
        except Exception:
            pass
        try:
            super().close()
        except Exception:
            pass

    def _hold_open(self):
        """X or Esc while the worker runs: ask it to stop, keep the window.
        The league is half a step along, so nothing else may be touched."""
        if not self._threaded or self._closed:
            return False
        if self._cancelable:
            self._on_cancel()
        return True

    def reject(self):
        if not self._hold_open():
            super().reject()

    # QDialog.closeEvent -> mark closed so update() becomes a no-op.
    def closeEvent(self, event):
        if self._hold_open():
            event.ignore()
            return
        self._closed = True
        try:
            self._elapsed_timer.stop()
        except Exception:
            pass
        super().closeEvent(event)


class _GuiCaller(QObject):
    """Lives on the GUI thread; runs what is sent to it there."""
    call = Signal(object)

    def __init__(self):
        super().__init__()
        self.moveToThread(QCoreApplication.instance().thread())
        self.call.connect(self._run, Qt.QueuedConnection)

    @Slot(object)
    def _run(self, job):
        job()


def on_gui_thread(fn):
    """Run ``fn`` on the GUI thread and return its result (or raise what it
    raised). Called there, or without an app, it just runs."""
    app = QCoreApplication.instance()
    if app is None or QThread.currentThread() is app.thread():
        return fn()
    done, out = threading.Event(), {}

    def job():
        try:
            out["value"] = fn()
        except BaseException as e:  # noqa: BLE001 -- raised to the caller
            out["error"] = e
        finally:
            done.set()
    caller = _GuiCaller()
    caller.call.emit(job)
    while not done.wait(0.5):
        if QCoreApplication.closingDown():
            raise RuntimeError("the game is closing")
    if "error" in out:
        raise out["error"]
    return out["value"]


def run_threaded(parent, title, worker, on_done=None,
                 status="Starting...", cancelable=True):
    """Run a heavy sim in a worker thread with a progress dialog.

    The dialog stays up until the worker ends. Pass cancelable=False when
    the worker is a single step that cannot stop halfway.

    worker(cancel_event, progress) runs OFF the UI thread and must not touch
    widgets -- only sim objects. progress(fraction, status) is thread-safe
    (it queues to the UI thread). The worker should check
    cancel_event.is_set() between steps and return early when set.

    on_done(cancelled, error) runs ON the UI thread after the worker
    finishes, so it can safely refresh widgets. Returns the dialog.
    """
    dlg = SimProgressDialog(
        parent, title=title, status=status, cancelable=cancelable,
        warning=("You can cancel anytime; the current step finishes first."
                 if cancelable else "This closes by itself when it's done."))

    # Under automation, skip the dialog entirely and run synchronously.
    if modal.automation_bypass():
        print(f"[sim-progress:auto-skip] '{title}' running synchronously")
        try:
            worker(dlg.cancel_event,
                   lambda f, s=None: None)
            if on_done is not None:
                on_done(False, None)
        except Exception as e:
            if on_done is not None:
                on_done(False, e)
        dlg._closed = True
        return dlg

    q = queue.Queue()

    def progress(fraction=None, status_text=None):
        try:
            q.put(("progress",
                   None if fraction is None else float(fraction),
                   status_text))
        except Exception:
            pass

    def _worker():
        try:
            worker(dlg.cancel_event, progress)
            q.put(("done", None, None))
        except Exception as e:  # noqa: BLE001 -- reported on UI thread
            q.put(("error", e, None))

    def _poll():
        if dlg._closed:
            return
        try:
            while True:
                kind, a, b = q.get_nowait()
                if kind == "progress":
                    dlg.update(a, b)
                elif kind in ("done", "error"):
                    err = a if kind == "error" else None
                    cancelled = dlg.was_cancelled()
                    dlg.close()
                    if on_done is not None:
                        try:
                            on_done(cancelled, err)
                        except Exception:
                            pass
                    return
        except queue.Empty:
            pass
        QTimer.singleShot(100, _poll)

    dlg._threaded = True
    threading.Thread(target=_worker, daemon=True).start()
    # The dialog must be visible or the user never sees progress and can
    # never press Cancel -- a QDialog is hidden until show()/open()/exec().
    dlg.show()
    QTimer.singleShot(100, _poll)
    return dlg


# ---------------------------------------------------------------------------
# Fallback save
# ---------------------------------------------------------------------------

FALLBACK_KEEP = 5


def create_fallback_save(game, context: str):
    """Save a fallback snapshot before a heavy sim. Returns the filename
    or None. Never raises -- a failed fallback save must not block the sim.
    """
    try:
        mgr = getattr(game, "save_manager", None)
        if mgr is None:
            # game may BE the GameManager; look for save via app attribute
            app = getattr(game, "app", None)
            mgr = getattr(app, "save_manager", None) if app else None
        if mgr is None:
            return None
        save_dir = getattr(mgr, "save_directory", "saves")
        fallback_dir = os.path.join(save_dir, "fallback")
        os.makedirs(fallback_dir, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        named = getattr(mgr, "career_file_name", None)
        prefix = f"fallback_{context}"
        filename = os.path.join(
            "fallback", named(prefix, stamp) if named
            else f"{prefix}_{stamp}.hm")
        ok = mgr.save_game(filename, compress=True)
        if ok:
            # One of these is written on every Continue: keep the newest
            # few of this career's, never touch another career's.
            if named:
                mgr.prune_career_files(
                    fallback_dir, named(prefix)[:-3] + "_", FALLBACK_KEEP)
            print(f"[sim-progress] Fallback save created: {filename}")
            return filename
    except Exception as e:
        print(f"[sim-progress] Fallback save failed (non-fatal): {e}")
    return None


SAFETY_COPY_DAYS = 3


def _club_as_you_left_it(gm):
    """What a person can change about the club: its men, deals, letters and
    systems. Different from last time means there is work to lose."""
    club = getattr(gm, "user_team", None)
    men = []
    for shelf in ("roster", "ahl_roster", "prospects", "staff"):
        for p in getattr(club, shelf, None) or []:
            deal = getattr(p, "contract", None)
            men.append((shelf, getattr(p, "id", None),
                        getattr(deal, "salary", None),
                        getattr(deal, "pending_extension_years", None),
                        getattr(p, "captaincy", None)))
    return men, repr(getattr(club, "tactics", None))


def safety_copy_due(game) -> bool:
    """Whether a single Continue needs a fresh copy first. Writing one takes
    several times as long as a quiet day, so a copy serves for three days
    unless you have changed something about your club since."""
    gm = getattr(game, "game_manager", None) or game
    try:
        was_gm, was_day, was_club = getattr(
            gm, "_safety_copy", None) or (None, None, None)
        days = (gm.current_date - was_day).days
        return not (was_gm is gm.league and 0 <= days < SAFETY_COPY_DAYS
                    and was_club == _club_as_you_left_it(gm))
    except Exception:
        return True


def create_daily_fallback_save(game):
    """The copy behind a single Continue, when one is due."""
    if not safety_copy_due(game):
        return None
    gm = getattr(game, "game_manager", None) or game
    gm.state_busy = True
    try:
        name = create_fallback_save(game, "continue")
        if name:
            gm._safety_copy = (gm.league, gm.current_date,
                               _club_as_you_left_it(gm))
        return name
    finally:
        gm.state_busy = False


# ---------------------------------------------------------------------------
# Heavy-sim confirmation gates
# ---------------------------------------------------------------------------

def confirm_heavy_sim(parent, title, detail):
    """Yes/No gate with the unresponsiveness warning. Returns True to proceed.

    Uses the centralized modal helper so automation bypass is honored
    (returns False under automation -- safe default).
    """
    return modal.confirm(
        parent, title,
        f"{detail}\n\n"
        "This can take a minute or two, during which the app may appear "
        "frozen -- this is normal. A fallback save will be created first "
        "so you can restore if anything goes wrong.\n\n"
        "Proceed?")


def ask_heavy_sim(parent, title, detail, on_yes=None, on_answer=None):
    """Heavy-sim gate: confirm, then run the continuation.

    Yes runs on_yes (the caller should create the fallback save first,
    then start the sim); No/dismiss does nothing. Returns the answer bool.
    """
    answer = confirm_heavy_sim(parent, title, detail)
    if on_answer is not None:
        try:
            on_answer(answer)
        except Exception:
            pass
    if answer and on_yes is not None:
        try:
            on_yes()
        except Exception as e:
            print(f"[sim-progress] heavy-sim continuation failed: {e}")
    return answer


# ---------------------------------------------------------------------------
# DaySimLoadingOverlay -- non-modal toast for day simulation
# ---------------------------------------------------------------------------

class DaySimLoadingOverlay(QWidget):
    """Non-modal loading toast for day simulation.

    A small status toast pinned to the bottom-right corner -- deliberately
    NOT modal and NOT centered, so it never covers crucial info and can
    never block other UI. No grab, ever.

    Usage:
        overlay = DaySimLoadingOverlay(parent)
        overlay.set_status("Simulating games...")
        ...
        overlay.destroy()

    All methods are try/except guarded and never raise.
    """

    _W = 300
    _H = 108
    _H_AUTO = 168  # hint label + Stop button
    _MARGIN = 24   # px from the parent's bottom-right corner

    def __init__(self, parent=None):
        super().__init__(parent)
        self._status_lbl = None
        self._bar = None
        self._hint_lbl = None
        self._stop_btn = None
        self.on_stop = None  # callable: cancel auto-advance
        self._auto_mode = False
        try:
            self._build(parent)
        except Exception:
            pass

    def _build(self, parent):
        self.setWindowTitle("Simulating...")
        self.setFixedSize(self._W, self._H)
        self.setWindowFlags(
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        style_text(self, None, None, None, extra=f"background: {TOKENS['panel']}; border: 1px solid {TOKENS['border_strong']}; border-radius: 8px;")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)

        self._status_lbl = QLabel("Starting...")
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setAlignment(Qt.AlignCenter)
        style_text(self._status_lbl, "text", 13, None, extra="border: none;")
        layout.addWidget(self._status_lbl)

        self._bar = QProgressBar()
        self._bar.setRange(0, 0)  # indeterminate
        self._bar.setTextVisible(False)
        self._bar.setFixedHeight(10)
        self._bar.setStyleSheet(
            f"QProgressBar {{ border: none; background: {TOKENS['border_strong']};"
            " border-radius: 5px; }"
            f"QProgressBar::chunk {{ background: {TOKENS['accent']}; border-radius: 5px; }}"
        )
        layout.addWidget(self._bar)

        # Bottom-right corner of the parent: out of the way.
        try:
            if parent is not None:
                geo = parent.geometry()
                x = geo.x() + geo.width() - self._W - self._MARGIN
                y = geo.y() + geo.height() - self._H - self._MARGIN
                self.move(max(x, 0), max(y, 0))
        except Exception:
            pass

        # Paint BEFORE the blocking sim starts.
        try:
            self.show()
            from PySide6.QtWidgets import QApplication
            QApplication.processEvents()
        except Exception:
            pass

    def set_status(self, text):
        """Update the status text and force a repaint."""
        try:
            if self._status_lbl is not None:
                self._status_lbl.setText(text or "Working...")
            from PySide6.QtWidgets import QApplication
            QApplication.processEvents()
        except Exception:
            pass

    def set_auto_mode(self, on):
        """Show/hide the auto-advance hint ("press ESC to stop")."""
        try:
            on = bool(on)
            if on == self._auto_mode:
                return
            self._auto_mode = on
            if on and self._hint_lbl is None:
                self._hint_lbl = QLabel("Auto-advancing \u2014 press ESC to stop")
                self._hint_lbl.setAlignment(Qt.AlignCenter)
                style_text(self._hint_lbl, "muted", 11, None, extra="border: none;")
                self.layout().addWidget(self._hint_lbl)
                # Clickable cancel too: ESC alone is undiscoverable
                # when focus sits in a field/dialog.
                self._stop_btn = QPushButton("\u23f9 Stop auto-advance")
                self._stop_btn.setCursor(Qt.PointingHandCursor)
                self._stop_btn.clicked.connect(self._fire_stop)
                self.layout().addWidget(self._stop_btn)
                self.setFixedSize(self._W, self._H_AUTO)
            elif not on and self._hint_lbl is not None:
                self.layout().removeWidget(self._hint_lbl)
                self._hint_lbl.deleteLater()
                self._hint_lbl = None
                if self._stop_btn is not None:
                    self.layout().removeWidget(self._stop_btn)
                    self._stop_btn.deleteLater()
                    self._stop_btn = None
                self.setFixedSize(self._W, self._H)
            from PySide6.QtWidgets import QApplication
            QApplication.processEvents()
        except Exception:
            pass

    def _fire_stop(self):
        try:
            if callable(self.on_stop):
                self.on_stop()
        except Exception:
            pass

    def destroy(self):
        """Close the toast. Never raises."""
        try:
            self.close()
            self.deleteLater()
        except Exception:
            pass
        finally:
            self._status_lbl = None
            self._bar = None
            self._hint_lbl = None

    @property
    def is_showing(self):
        """True if the overlay is currently visible."""
        try:
            return bool(self.isVisible())
        except Exception:
            return False
