"""Setup wizard: full launcher parity with web_ui/templates/setup.html.

Tabs: Create GM / Choose Team / Advanced Setup / Load Game / Multiplayer.
New careers go through GameManager.apply_startup_settings (database
generation with the wizard's options) then setup_new_game, mirroring the
web launcher's _do_setup_new_game flow.
"""
import os
import random
import re
import shutil
import socket
import sys
import time

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit,
    QComboBox, QTabWidget, QListWidget, QListWidgetItem, QMessageBox,
    QCheckBox, QScrollArea, QFileDialog, QGridLayout,
    QGroupBox, QApplication, QProgressBar, QFrame, QButtonGroup,
    QSizePolicy,
)
import importlib  # R18: deferred Tk-module imports use importlib.import_module
                  # (invisible to PyInstaller's static analysis).
from PySide6.QtCore import Qt, QTimer

from .base import BaseScreen, clear_layout


class _NoWheelCombo(QComboBox):
    """Scroll wheel over a combo must scroll the page, not change it."""
    def wheelEvent(self, event):
        event.ignore()

from native_ui.dialogs import modal
from native_ui.user_errors import clean_engine_message, log_and_friendly
from native_ui.theme import TOKENS, style_text


# ---------------------------------------------------------------------------
# Qt shim for progress_window.DatabaseGenerationProgress (Tkinter).
#
# GameManager.apply_startup_settings does a function-local
# `from progress_window import DatabaseGenerationProgress` and drives it as
# a context manager with .update(pct, status, detail).  In the native Qt app
# we shim the module in sys.modules so the import resolves to this Qt-backed
# version.  Contained entirely in native code -- shared engine untouched.
# ---------------------------------------------------------------------------
# Pass11 defect 3: career generation showed TWO progress surfaces
# with identical values -- a modal QProgressDialog over the
# CareerProgressOverlay page bar, obscuring the page heading.
# Single surface now: the overlay only (richer: stage checklist,
# elapsed clock). Cancel lives on the overlay; the shim polls its
# cancelled flag on every engine progress callback.
class _QtDatabaseGenerationProgress:
    """Qt-backed drop-in for the Tkinter DatabaseGenerationProgress."""

    _overlay = None

    def __enter__(self):
        # Overlay is started by _do_new_career before generation;
        # no second (modal) surface is shown here.
        QApplication.processEvents()
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def update(self, percentage, status, detail=""):
        ov = getattr(self, "_overlay", None)
        if ov is not None:
            try:
                ov.set_progress(percentage, "Generating league database",
                                " \u00b7 ".join(
                                    x for x in (str(status or ""),
                                                str(detail or "")) if x))
            except Exception:
                pass
        QApplication.processEvents()
        if ov is not None and getattr(ov, "cancelled", False):
            raise RuntimeError("Database generation cancelled.")


class _ProgressShimModule:
    """Fake module object exposing DatabaseGenerationProgress."""
    DatabaseGenerationProgress = _QtDatabaseGenerationProgress


def _install_overlay(overlay):
    _QtDatabaseGenerationProgress._overlay = overlay


def _install_qt_progress_shim():
    sys.modules["progress_window"] = _ProgressShimModule()


def _remove_qt_progress_shim():
    sys.modules.pop("progress_window", None)



# ---------------------------------------------------------------------------
# Full-window progress overlay (beta11 lane J; lane A rework).
#
# New-career generation took ~80-133s behind a small QProgressDialog
# label on an otherwise static screen -- indistinguishable from a hang.
# This overlay covers the setup screen: team-colour rink accent, big
# stage title, % bar, stage checklist, rotating tips, elapsed clock
# and an animated spinner ticking on a timer, so the screen visibly
# lives even between engine progress callbacks.
#
# PROGRESS TRUTH (lane A): the bar is ONE overall fraction, determinate
# from zero. It used to be stage-local (generation 0-100%, then an
# indeterminate segment floating offset from the left edge, then
# fast-forward 0-100% again) -- the fill claimed completion, vanished
# and restarted, and the indeterminate chunk's inset read as progress
# already made. Now each stage owns a slice of the whole (generation
# is the long pole, so it owns most of it), a stage-local % scales
# into its slice, a stage without a % holds at its slice floor (at
# least that far -- no invented motion), the value never decreases,
# and 100 is never claimed before the overlay closes. The chunk is
# flush with the track's left edge (no border inset) so 0% is empty
# and every % starts exactly at zero.
# ---------------------------------------------------------------------------
_LOADING_TIPS = [
    "Press ? anywhere for the keyboard shortcuts cheat sheet.",
    "On the main menu: N new game, L load, S settings, M multiplayer.",
    "Inbox blockers stop Continue — clear the red items first.",
    "Fog of war means scouted ratings are estimates. Send scouts "
    "before you trust a number.",
    "Lines matter: chemistry grows when linemates stay together.",
    "Watch the cap before deadline day — space is a trade asset.",
    "Fantasy draft redistributes every player in the league. "
    "Try it from Advanced Setup.",
    "GM difficulty scales fog, trade pressure and owner patience — "
    "change it in Settings.",
    "Your career autosaves on close; Ctrl+S quick-saves any time.",
]


class _RinkAccent(QFrame):
    """Slim code-drawn rink in the chosen club's colours: dark ice
    tinted toward the primary, club-colour centre line, blue lines,
    faceoff circles, boards in the secondary. Generic broadcast
    blue when no club is known yet (load path)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(92)
        self._primary = TOKENS["accent"]
        self._secondary = TOKENS["gold"]
        self._label = ""

    def set_team(self, team_name):
        self._label = str(team_name or "")
        if team_name:
            try:
                from native_ui.team_colors import colors
                c = colors(team_name)
                self._primary = c["primary"]
                self._secondary = c["secondary"]
                self._label = f"{c['abbr']}  ·  {team_name}"
            except Exception:
                pass
        else:
            self._primary = TOKENS["accent"]
            self._secondary = TOKENS["gold"]
        self.update()

    def paintEvent(self, event):
        from PySide6.QtCore import QPointF, QRectF
        from PySide6.QtGui import (QColor, QLinearGradient, QPainter,
                                   QPen)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        grad = QLinearGradient(r.left(), 0, r.right(), 0)
        grad.setColorAt(0.0, QColor("#0b1830"))
        grad.setColorAt(0.5, QColor(self._primary).darker(220))
        grad.setColorAt(1.0, QColor("#0b1830"))
        p.setBrush(grad)
        p.setPen(QPen(QColor(self._secondary), 2))
        p.drawRoundedRect(r, 12, 12)
        ice = r.adjusted(10, 8, -10, -8)
        w, h = ice.width(), ice.height()
        cx, cy = ice.center().x(), ice.center().y()
        p.save()
        p.setClipRect(ice)

        def vline(frac, color, width):
            x = ice.left() + w * frac
            p.setPen(QPen(color, width))
            p.drawLine(QPointF(x, ice.top()), QPointF(x, ice.bottom()))

        centre = QColor(self._secondary)
        centre.setAlpha(200)
        vline(0.5, centre, 5)
        vline(0.36, QColor(70, 130, 240, 170), 9)
        vline(0.64, QColor(70, 130, 240, 170), 9)
        vline(0.07, QColor(220, 60, 70, 110), 2)
        vline(0.93, QColor(220, 60, 70, 110), 2)
        rad = min(h * 0.16, w * 0.045)
        for fx in (0.20, 0.50, 0.80):
            for fy in ((0.5,) if fx == 0.50 else (0.32, 0.68)):
                x, y = ice.left() + w * fx, ice.top() + h * fy
                col = QColor(230, 90, 100, 150) if fx != 0.50 \
                    else QColor(120, 170, 255, 180)
                p.setPen(QPen(col, 2))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(QPointF(x, y), rad, rad)
                p.setBrush(col)
                p.drawEllipse(QPointF(x, y), 3, 3)
        p.restore()
        if self._label:
            # Dark backing so the club name stays readable over the
            # centre line/circle whatever the club colours are.
            from PySide6.QtCore import QRectF as _RF
            tw = min(r.width() - 24, 30 + 11 * len(self._label))
            back = _RF(cx - tw / 2, cy - 15, tw, 30)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(6, 12, 26, 165))
            p.drawRoundedRect(back, 8, 8)
            p.setPen(QColor("#ffffff"))
            font = p.font()
            font.setPixelSize(15)
            font.setBold(True)
            from PySide6.QtGui import QFont
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2)
            p.setFont(font)
            p.drawText(r, Qt.AlignCenter, self._label.upper())
        p.end()


def _run_off_ui_thread(fn):
    """Run fn() off the UI thread, pumping events so the overlay's
    spinner/elapsed/indeterminate bar stay alive. Returns fn()'s
    value; re-raises its exception on this thread. Callers must
    cover the screen (overlay) so nothing else touches game state
    meanwhile, and fn must not touch widgets."""
    import threading
    box = {}

    def _run():
        try:
            box["ok"] = fn()
        except Exception as e:  # surfaced below, same as inline
            box["err"] = e

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    while t.is_alive():
        QApplication.processEvents()
        t.join(0.03)
    if "err" in box:
        raise box["err"]
    return box.get("ok")


def _save_off_ui_thread(save_manager, filename):
    """Run the initial career save off the UI thread, pumping events
    so the overlay's spinner/elapsed/indeterminate bar stay alive.
    The overlay covers the screen and Cancel is disabled during
    Saving, so nothing else can touch game state meanwhile (the
    autosave thread already saves this way). Returns save_game's
    bool; re-raises its exception on this thread."""
    return bool(_run_off_ui_thread(
        lambda: save_manager.save_game(filename)))


class CareerProgressOverlay(QFrame):
    STAGES = ["Generating league database", "Setting up your team",
              "Starting game", "Simulating to start date",
              "Saving your career"]
    # Each stage's slice of the OVERALL bar (floor, ceiling).
    # Generation dominates wall time; saving is short but last, so
    # it owns the run-up to (never reaching) 100.
    _STAGE_SPAN = {
        "Generating league database": (0, 70),
        "Setting up your team": (70, 76),
        "Starting game": (76, 82),
        "Simulating to start date": (82, 94),
        "Saving your career": (94, 99),
    }
    _TIP_EVERY_S = 4.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("career-progress")
        self.setStyleSheet(
            f"#career-progress {{ background: {TOKENS['bg']}; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(60, 40, 60, 40)
        lay.setSpacing(14)
        lay.addStretch(1)
        self._rink = _RinkAccent()
        lay.addWidget(self._rink)
        self._spin = QLabel("\u27f3")
        style_text(self._spin, "accent", 44, 800)
        self._spin.setAlignment(Qt.AlignCenter)
        lay.addWidget(self._spin)
        self._title = QLabel("Building your dynasty\u2026")
        style_text(self._title, "text_strong", 30, 900)
        self._title.setAlignment(Qt.AlignCenter)
        lay.addWidget(self._title)
        self._stage = QLabel("Starting\u2026")
        style_text(self._stage, "accent_pale", 16, 700)
        self._stage.setAlignment(Qt.AlignCenter)
        self._stage.setWordWrap(True)
        lay.addWidget(self._stage)
        # Determinate from zero, chunk flush with the left edge:
        # border:none + chunk margin:0 removes the inset that made
        # the old indeterminate segment float off zero.
        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setValue(0)
        self._bar.setFormat("0%")
        self._bar.setMinimumHeight(22)
        self._apply_bar_colour(TOKENS["accent"])
        lay.addWidget(self._bar)
        self._detail = QLabel("")
        style_text(self._detail, "muted_blue", 13)
        self._detail.setAlignment(Qt.AlignCenter)
        self._detail.setWordWrap(True)
        lay.addWidget(self._detail)
        self._checklist = QLabel("")
        style_text(self._checklist, "muted_blue", 13)
        self._checklist.setAlignment(Qt.AlignCenter)
        lay.addWidget(self._checklist)
        self._tip = QLabel("")
        style_text(self._tip, "gold", 13, 600)
        self._tip.setAlignment(Qt.AlignCenter)
        self._tip.setWordWrap(True)
        lay.addWidget(self._tip)
        self._elapsed = QLabel("")
        style_text(self._elapsed, "faint", 12)
        self._elapsed.setAlignment(Qt.AlignCenter)
        lay.addWidget(self._elapsed)
        self._note = QLabel("")
        style_text(self._note, "faint", 12)
        self._note.setAlignment(Qt.AlignCenter)
        self._note.setWordWrap(True)
        lay.addWidget(self._note)
        # Cancel lives on the single progress surface (was the
        # modal QProgressDialog's Cancel button).
        self.cancelled = False
        self._saving = False
        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.setMaximumWidth(160)
        self._cancel_btn.clicked.connect(self._on_cancel)
        lay.addWidget(self._cancel_btn, 0, Qt.AlignCenter)
        lay.addStretch(1)
        self._t0 = None
        self._frame = 0
        self._value = 0
        self._tip_idx = 0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self.hide()

    # -- accent ----------------------------------------------------
    def _apply_bar_colour(self, colour):
        self._bar.setStyleSheet(
            f"QProgressBar {{ background: {TOKENS['panel_alt']};"
            " border: none; border-radius: 8px; text-align: center;"
            f" color: {TOKENS['text_strong']}; font-weight: 800; }}"
            f"QProgressBar::chunk {{ background: {colour};"
            " margin: 0px; border-radius: 8px; }")

    def _set_team_accent(self, team_name):
        self._rink.set_team(team_name)
        colour = TOKENS["accent"]
        if team_name:
            try:
                from native_ui.team_colors import colors
                c = colors(team_name)
                # Near-black primaries (BOS/LAK) would vanish on the
                # track; their secondary is the visible identity.
                from PySide6.QtGui import QColor
                primary = QColor(c["primary"])
                lum = (0.299 * primary.red() + 0.587 * primary.green()
                       + 0.114 * primary.blue()) / 255.0
                colour = c["primary"] if lum > 0.22 else c["secondary"]
            except Exception:
                pass
        self._apply_bar_colour(colour)
        style_text(self._spin, None, 44, 800,
                   extra=f"color: {colour}; background: transparent;")

    # -- lifecycle ---------------------------------------------------
    def _notify_topbar(self, loading):
        """Hide INBOX/SAVE/GAME + section row while loading (the
        career underneath may be half-built). Best-effort: a
        standalone overlay (tests) has no topbar to notify."""
        try:
            topbar = getattr(self.window(), "topbar", None)
            if topbar is not None:
                topbar.set_loading(loading)
        except Exception:
            pass

    def _on_cancel(self):
        if self._saving:
            return  # write in flight: cancelling now corrupts it
        self.cancelled = True
        self._cancel_btn.setText("Cancelling\u2026")
        self._cancel_btn.setEnabled(False)

    _DEFAULT_NOTE = ("Building the full league database — usually "
                     "under a minute. Your career is saved "
                     "automatically when it opens.")

    def start(self, title="Building your dynasty\u2026",
              show_cancel=True, team_name=None, note=None):
        # The note must describe THIS job: the load path used to
        # inherit the new-career text ("Building the full league
        # database… saved automatically") while loading a save.
        self._note.setText(self._DEFAULT_NOTE if note is None else note)
        self.cancelled = False
        self._saving = False
        self._cancel_btn.setText("Cancel")
        self._cancel_btn.setEnabled(True)
        self._cancel_btn.setToolTip("")
        # Load path has no cancel poller -- never show a dead button.
        self._cancel_btn.setVisible(show_cancel)
        self._title.setText(title)
        self._set_team_accent(team_name)
        self._t0 = time.time()
        self._frame = 0
        self._value = 0
        self._tip_idx = 0
        self._show_tip()
        self.set_progress(None, "Starting\u2026")  # bar at honest 0
        if self.parentWidget() is not None:
            self.resize(self.parentWidget().size())
        self.show()
        self.raise_()
        self._notify_topbar(True)
        self._timer.start(120)
        QApplication.processEvents()

    def stop(self):
        self._timer.stop()
        self.hide()
        self._notify_topbar(False)

    # -- ticking: spinner, elapsed, rotating tips --------------------
    def _show_tip(self):
        self._tip.setText(
            "TIP  ·  " + _LOADING_TIPS[self._tip_idx % len(_LOADING_TIPS)])

    def _tick(self):
        # Animation heartbeat: spinner glyph + elapsed clock + tip
        # rotation. Runs on the UI thread between engine callbacks
        # (processEvents in the shim / stage setters), proving the
        # app is alive even while the bar honestly holds.
        self._frame += 1
        glyphs = "\u27f3\u27f2"
        self._spin.setText(glyphs[self._frame % 2])
        if self._t0:
            el = time.time() - self._t0
            self._elapsed.setText(
                f"Elapsed {int(el) // 60}:{int(el) % 60:02d}")
            idx = int(el // self._TIP_EVERY_S)
            if idx != self._tip_idx:
                self._tip_idx = idx
                self._show_tip()

    # -- progress ------------------------------------------------------
    def _overall_value(self, pct, stage):
        """Stage-local report -> overall bar value (monotonic)."""
        span = None
        for name, s in self._STAGE_SPAN.items():
            if str(stage or "").startswith(name):
                span = s
                break
        if span is None:
            # Unknown/single-stage work (load game, universe pack):
            # no fraction exists, so claim none -- hold current.
            return self._value
        floor, ceil = span
        if pct is None:
            value = floor
        else:
            pct = max(0, min(100, int(pct)))
            value = floor + (ceil - floor) * pct // 100
        return max(self._value, min(99, value))

    def _known_stage(self, stage):
        return any(str(stage or "").startswith(n)
                   for n in self._STAGE_SPAN)

    def set_progress(self, pct, stage, detail=""):
        self._value = self._overall_value(pct, stage)
        stage_s = str(stage or "")
        if pct is None and stage_s and not stage_s.startswith("Starting") \
                and not self._known_stage(stage_s):
            # Single monolithic job with no measurable fraction
            # (loading a save, applying a universe pack): the bar
            # used to sit determinate at a frozen 0% for the whole
            # load -- a stall lie. Claim no percent: indeterminate
            # bar + elapsed clock (the work runs off the UI thread
            # so both keep moving).
            self._bar.setRange(0, 0)
            self._bar.setFormat(stage_s.rstrip("…") + "…")
        elif stage_s.startswith("Saving") and pct is None:
            # The save is one monolithic write with no measurable
            # fraction: a determinate bar sat frozen at the 94%
            # stage floor for the whole write (stall lie). Claim
            # no percent -- indeterminate bar + elapsed clock,
            # which keep moving because the write runs off the UI
            # thread (see _save_off_ui_thread).
            self._bar.setRange(0, 0)
            self._bar.setFormat("Saving…")
        else:
            self._bar.setRange(0, 100)
            self._bar.setValue(self._value)
            self._bar.setFormat(f"{self._value}%")
        self._stage.setText(str(stage or ""))
        self._detail.setText(str(detail or ""))
        # Saving stage: the write must finish -- Cancel disables
        # (and _on_cancel refuses) until the stage moves on.
        saving = str(stage or "").startswith("Saving")
        if saving != self._saving:
            self._saving = saving
            if saving and not self.cancelled:
                self._cancel_btn.setEnabled(False)
                self._cancel_btn.setText("Saving\u2026")
                self._cancel_btn.setToolTip(
                    "Can't cancel while your career is being saved "
                    "— the write has to finish.")
            elif not self.cancelled:
                self._cancel_btn.setEnabled(True)
                self._cancel_btn.setText("Cancel")
                self._cancel_btn.setToolTip("")
        cur = str(stage or "")
        if cur and not cur.startswith("Starting") \
                and not self._known_stage(cur):
            # Not a new-career stage: don't pretend "Generating
            # league database" is the current step of a load.
            self._checklist.setText("")
            self._tick()
            QApplication.processEvents()
            return
        lines = []
        for st in self.STAGES:
            mark = "\u2713" if self.STAGES.index(st) < self._stage_idx(cur) \
                else ("\u25b6" if st == cur else "\u00b7")
            lines.append(f"{mark} {st}")
        self._checklist.setText("    ".join(lines))
        self._tick()
        QApplication.processEvents()

    def _stage_idx(self, cur):
        for i, st in enumerate(self.STAGES):
            if cur.startswith(st) or st.startswith(cur[:18]):
                return i
        return 0

# ---------------------------------------------------------------------------
# Pill button groups (single- or multi-select), mirroring the HTML .fpills.
# ---------------------------------------------------------------------------
# Pill buttons use the shared chip-btn theme style (beta14 lane D);
# :checked carries the selected state, no stylesheet swapping.


class PillGroup(QWidget):
    """Row of toggle pill buttons."""

    def __init__(self, options, multi=False, parent=None):
        """
        options: list of (value, label[, tooltip]) tuples or plain labels.
        multi: allow multiple selection (checkbox behavior).
        """
        super().__init__(parent)
        self._multi = multi
        self._buttons = {}  # value -> QPushButton
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        for opt in options:
            if isinstance(opt, (list, tuple)):
                value = opt[0]
                label = opt[1] if len(opt) > 1 else str(opt[0])
                tip = opt[2] if len(opt) > 2 else ""
            else:
                value, label, tip = opt, str(opt), ""
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setMinimumHeight(34)
            btn.setCursor(Qt.PointingHandCursor)
            if tip:
                btn.setToolTip(tip)
            btn.setObjectName("chip-btn")
            btn.toggled.connect(lambda checked, v=value: self._on_toggled(v, checked))
            lay.addWidget(btn)
            self._buttons[value] = btn
        lay.addStretch(1)

    def _on_toggled(self, value, checked):
        if checked and not self._multi:
            for v, b in self._buttons.items():
                if v != value and b.isChecked():
                    b.setChecked(False)

    def set_selected(self, values):
        if isinstance(values, str):
            values = [values]
        values = set(values)
        for v, b in self._buttons.items():
            b.setChecked(v in values)

    def selected(self):
        vals = [v for v, b in self._buttons.items() if b.isChecked()]
        return vals if self._multi else (vals[0] if vals else None)


# ---------------------------------------------------------------------------
# Setup screen
# ---------------------------------------------------------------------------
_GM_FIRST = ["Alex", "Jordan", "Casey", "Taylor", "Morgan", "Jamie", "Riley",
             "Cameron", "Blake", "Avery", "Michael", "David", "John",
             "Robert", "Chris", "Daniel", "Mark", "Paul", "Steve", "Kevin"]
_GM_LAST = ["Anderson", "Johnson", "Williams", "Brown", "Jones", "Garcia",
            "Miller", "Davis", "Rodriguez", "Martinez", "Hernandez", "Lopez",
            "Gonzalez", "Wilson", "Thomas", "Taylor", "Moore", "Jackson",
            "Martin", "Lee"]

_DB_SIZES = [
    ("default", "Default", "~8,000 players · recommended"),
    ("small", "Small", "~2,500 players · fastest"),
    ("medium", "Medium", "~6,000 players · balanced"),
    ("large", "Large", "~12,000 players · slowest"),
]
_START_DATES = ["August 1, 2026", "September 1, 2026",
                "October 1, 2026", "November 1, 2026"]
_SEASON_LENGTHS = ["Default (84 Games)", "Short Season (20 Games)",
                   "Half Season (41 Games)", "Extended Season (100 Games)"]
# Four pills = the engine's four real levels. "Realistic" used to sit
# beside "Professional" while mapping to the identical Veteran level.
_DIFFICULTIES = [
    ("Rookie", "Rookie", "Easiest trades and board patience — learn the ropes"),
    ("Amateur", "Amateur", "Recommended first career: fair trades, normal pressure"),
    ("Professional", "Professional", "Harder trades (AI drives a bargain), less board patience"),
    ("Hall of Fame", "Hall of Fame", "Hardest trades and board — for veteran GMs"),
]
_LEAGUES = ["NHL", "AHL", "ECHL", "KHL"]
# Lane D (prompt 4): the engine has two real paths (full event sim vs
# lightweight); the old third 'scores' option ran the identical
# lightweight path as 'quick'. sim_detail_levels is the one honest
# list, with measured estimated speed in each label. Changeable
# mid-career in Settings > Simulation; saved with the career.
try:
    from sim_detail_levels import LEVELS as _DETAIL_LEVELS
    from sim_detail_levels import picker_label as _detail_picker_label
    from sim_detail_levels import estimate_note as _detail_estimate_note
except Exception:  # pragma: no cover - helper ships with the tree
    _DETAIL_LEVELS = [("full", "Full", "", ""), ("quick", "Quick", "", "")]
    _detail_picker_label = lambda v: str(v)
    _detail_estimate_note = lambda: ""
_SIM_DETAILS = [(v, _detail_picker_label(v)) for v, _l, _d, _s
                in _DETAIL_LEVELS]
_SIM_DEFAULTS = {"NHL": "full", "AHL": "quick",
                 "ECHL": "quick", "KHL": "quick"}

_MP_DEFAULT_PORT = 27107


class SetupScreen(BaseScreen):
    title = "Setup"

    # -- BaseScreen hooks -------------------------------------------------
    def _build_header(self):
        # Custom hero below replaces the default header.
        pass

    def _build_body(self):
        # Hero
        hero = QVBoxLayout()
        hero.setSpacing(2)
        crest = QLabel("🏒")
        style_text(crest, None, 22)
        crest.setAlignment(Qt.AlignCenter)
        hero.addWidget(crest)
        kicker = QLabel("FRANCHISE MODE · OFFLINE")
        style_text(kicker, "accent", 12, 700, extra="letter-spacing: 3px;")
        kicker.setAlignment(Qt.AlignCenter)
        hero.addWidget(kicker)
        title = QLabel("Puck Dynasty")
        style_text(title, "text_strong", 30, 900)
        title.setAlignment(Qt.AlignCenter)
        hero.addWidget(title)
        tag = QLabel("Build your <b>dynasty</b>. Choose your path to the Cup.")
        style_text(tag, "muted_blue", 14)
        tag.setAlignment(Qt.AlignCenter)
        hero.addWidget(tag)
        self._layout.addLayout(hero)

        # Tabs
        self._tabs = QTabWidget()
        # Tabs inherit the shared theme tab style.
        self._tab_gm = self._make_gm_tab()
        self._tab_team = self._make_team_tab()
        self._tab_adv = self._make_advanced_tab()
        self._tab_load = self._make_load_tab()
        self._tab_mp = self._make_mp_tab()
        self._tab_universe = self._make_universe_tab()
        self._tabs.addTab(self._tab_team, "1 · Choose Team")
        self._tabs.addTab(self._tab_gm, "2 · Create GM (optional)")
        self._tabs.addTab(self._tab_universe, "Universe Packs")
        self._tabs.addTab(self._tab_adv, "Advanced Setup")
        self._tabs.addTab(self._tab_load, "Load Game")
        self._tabs.addTab(self._tab_mp, "Multiplayer")
        self._layout.addWidget(self._tabs, 1)
        self._init_option_state()

        # Bottom action bar (always visible, like the HTML .setup-actions)
        bar = QHBoxLayout()
        bar.setSpacing(12)
        self._hint = QLabel("Pick a team — everything else has sensible defaults.")
        style_text(self._hint, "muted_blue", 13)
        bar.addWidget(self._hint, 1)

        quick_btn = QPushButton("⚡ Quick Start")
        quick_btn.setCursor(Qt.PointingHandCursor)
        quick_btn.setToolTip(
            "Random GM, random team, default settings — straight into the game")
        quick_btn.clicked.connect(self._quick_start)
        bar.addWidget(quick_btn)
        self._quick_btn = quick_btn

        self._start_btn = QPushButton("Start Career →")
        self._start_btn.setObjectName("primary-btn")
        self._start_btn.setCursor(Qt.PointingHandCursor)
        self._start_btn.setEnabled(False)
        self._start_btn.clicked.connect(self._start_career)
        bar.addWidget(self._start_btn)
        self._layout.addLayout(bar)
        # Universe tab has its own gated Start; the career bar would be
        # a second, ungated way in. Swap hint + disable it there.
        self._tabs.currentChanged.connect(self._on_setup_tab_changed)

        foot = QLabel("Puck Dynasty runs <b>fully offline</b> — "
                      "your franchise lives on this machine.")
        style_text(foot, "faint", 12)
        foot.setAlignment(Qt.AlignCenter)
        self._layout.addWidget(foot)

        # Full-window progress overlay for new-career / load (lane J)
        self._progress = CareerProgressOverlay(self)
        self._progress.setGeometry(self.rect())

        # Multiplayer state
        self._mp_host = None
        self._mp_client = None
        self._mp_pending_host = None  # {name, port} staged by Host button
        self._mp_timer = QTimer(self)
        self._mp_timer.timeout.connect(self._mp_poll)

    def _on_setup_tab_changed(self, index):
        on_universe = self._tabs.tabText(index) == "Universe Packs"
        self._quick_btn.setEnabled(not on_universe)
        if on_universe:
            self._start_btn.setEnabled(False)
            self._hint.setText(
                "Universe Packs: validate + test-sim a fictional "
                "league, then start from inside the tab.")
        else:
            self._update_start_state()

    def showEvent(self, event):
        super().showEvent(event)
        # Footage: tab content opened scrolled, pills clipped under tab bar.
        for sc in self.findChildren(QScrollArea):
            sc.verticalScrollBar().setValue(0)
            sc.horizontalScrollBar().setValue(0)

    # -- shared builders --------------------------------------------------
    def _section_label(self, text):
        lbl = QLabel(text)
        style_text(lbl, "accent_pale", 14, 700, extra="margin-top: 10px;")
        return lbl

    def _field_label(self, text):
        lbl = QLabel(text)
        style_text(lbl, "muted_blue", 12)
        return lbl

    def _scroll_wrap(self, inner):
        """Put a widget in a scroll area (for the tall option tabs)."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; }")
        scroll.setWidget(inner)
        return scroll

    # -- TAB: Create GM ---------------------------------------------------
    def _make_gm_tab(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(10)

        head = QLabel("General Manager Profile")
        style_text(head, "text_strong", 20, 800)
        lay.addWidget(head)
        sub = QLabel("Define your identity as a hockey executive. Your choices "
                     "affect team morale, trade negotiations, and media relations.")
        style_text(sub, "muted_blue", 13)
        sub.setWordWrap(True)
        lay.addWidget(sub)

        # Name + random
        lay.addWidget(self._field_label("Full name"))
        row = QHBoxLayout()
        self._gm_name = QLineEdit("General Manager")
        self._gm_name.setMaxLength(40)
        self._gm_name.textChanged.connect(self._update_start_state)
        row.addWidget(self._gm_name, 1)
        dice = QPushButton("🎲")
        dice.setToolTip("Random name")
        dice.setCursor(Qt.PointingHandCursor)
        dice.clicked.connect(self._random_gm_name)
        row.addWidget(dice)
        lay.addLayout(row)

        # Age + experience
        row = QHBoxLayout()
        box = QVBoxLayout()
        box.addWidget(self._field_label("Age"))
        self._gm_age = _NoWheelCombo()
        for a in range(28, 66):
            self._gm_age.addItem(str(a), a)
        self._gm_age.setCurrentText("35")
        box.addWidget(self._gm_age)
        row.addLayout(box, 1)
        box = QVBoxLayout()
        box.addWidget(self._field_label("Experience"))
        self._gm_exp = _NoWheelCombo()
        self._gm_exp.addItems(["First-Time GM", "Assistant GM Experience",
                              "Former GM", "Veteran Executive"])
        box.addWidget(self._gm_exp)
        row.addLayout(box, 1)
        lay.addLayout(row)

        # Background + style
        row = QHBoxLayout()
        box = QVBoxLayout()
        box.addWidget(self._field_label("Hockey background"))
        self._gm_bg = _NoWheelCombo()
        self._gm_bg.addItems(["Former Player", "Former Coach", "Former Scout",
                              "Business Executive", "Analytics Expert"])
        box.addWidget(self._gm_bg)
        row.addLayout(box, 1)
        box = QVBoxLayout()
        box.addWidget(self._field_label("Management style"))
        self._gm_style = _NoWheelCombo()
        self._gm_style.addItems(["Players' GM", "Strict Disciplinarian",
                                "Analytics-Focused", "Balanced", "Old-School"])
        self._gm_style.setCurrentText("Balanced")
        box.addWidget(self._gm_style)
        row.addLayout(box, 1)
        lay.addLayout(row)

        # Contract + reputation
        row = QHBoxLayout()
        box = QVBoxLayout()
        box.addWidget(self._field_label("Contract length"))
        self._gm_contract = _NoWheelCombo()
        self._gm_contract.addItems(["1 Year (Prove It)", "2 Years", "3 Years",
                                   "4 Years", "5 Years (Long-term)"])
        self._gm_contract.setCurrentText("2 Years")
        box.addWidget(self._gm_contract)
        row.addLayout(box, 1)
        box = QVBoxLayout()
        box.addWidget(self._field_label("Initial reputation"))
        self._gm_rep = _NoWheelCombo()
        self._gm_rep.addItems(["Unknown", "Rising Star", "Proven Executive",
                               "Legendary"])
        box.addWidget(self._gm_rep)
        row.addLayout(box, 1)
        lay.addLayout(row)

        # Preview + random profile
        self._gm_preview = QLabel()
        style_text(self._gm_preview, "accent_pale", 13, None, extra=f"background: {TOKENS['panel_alt']}; border: 1px solid {TOKENS['border_strong']}; border-radius: 8px; padding: 10px;")
        self._gm_preview.setWordWrap(True)
        lay.addWidget(self._gm_preview)
        for w in (self._gm_name, self._gm_age, self._gm_exp, self._gm_bg,
                  self._gm_style, self._gm_contract, self._gm_rep):
            if isinstance(w, QLineEdit):
                w.textChanged.connect(self._update_gm_preview)
            else:
                w.currentIndexChanged.connect(self._update_gm_preview)

        rnd = QPushButton("Generate Random Profile")
        rnd.setCursor(Qt.PointingHandCursor)
        rnd.clicked.connect(self._random_gm_profile)
        lay.addWidget(rnd, 0, Qt.AlignLeft)
        lay.addStretch(1)
        self._update_gm_preview()
        return self._scroll_wrap(page)

    def _gm_profile_dict(self):
        try:
            age = int(self._gm_age.currentText())
        except Exception:
            age = 35
        return {
            "name": self._gm_name.text().strip() or "General Manager",
            "age": age,
            "experience": self._gm_exp.currentText(),
            "background": self._gm_bg.currentText(),
            "management_style": self._gm_style.currentText(),
            "contract_length": self._gm_contract.currentText(),
            "reputation": self._gm_rep.currentText(),
        }

    def _update_gm_preview(self, *args):
        p = self._gm_profile_dict()
        self._gm_preview.setText(
            f"<b>{p['name']}</b>, {p['age']} — {p['background']} · "
            f"{p['experience']}<br>Style: {p['management_style']} · "
            f"{p['contract_length']} · Reputation: {p['reputation']}")

    def _random_gm_name(self):
        self._gm_name.setText(
            f"{random.choice(_GM_FIRST)} {random.choice(_GM_LAST)}")

    def _random_gm_profile(self):
        self._random_gm_name()
        self._gm_age.setCurrentText(str(random.randint(28, 65)))
        for combo in (self._gm_exp, self._gm_bg, self._gm_style,
                      self._gm_contract, self._gm_rep):
            combo.setCurrentIndex(random.randrange(combo.count()))
        self._update_gm_preview()

    # -- TAB: Choose Team -------------------------------------------------
    def _make_team_tab(self):
        """Choose Team: two columns (beta11 lane J).

        Was: one narrow left column of options + a text combo for the
        team, right half of the screen empty, no team identity. Now:
        left = career options, right = a colour-identity team grid
        with a live preview card. The combo survives hidden as the
        data holder every other flow already reads."""
        page = QWidget()
        outer = QHBoxLayout(page)
        outer.setContentsMargins(14, 14, 14, 14)
        outer.setSpacing(18)
        lay = QVBoxLayout()
        lay.setSpacing(8)
        lay.setContentsMargins(0, 0, 10, 0)  # clear of its scrollbar

        head = QLabel("New Career")
        style_text(head, "text_strong", 20, 800)
        lay.addWidget(head)
        sub = QLabel("Take over a franchise from opening night and shape its future.")
        style_text(sub, "muted_blue", 13)
        sub.setWordWrap(True)
        lay.addWidget(sub)

        row = QHBoxLayout()
        box = QVBoxLayout()
        box.addWidget(self._field_label("League"))
        self._league_picker = _NoWheelCombo()
        self._league_picker.setMinimumWidth(0)
        self._league_picker.setSizePolicy(
            QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._league_picker.addItems(["NHL", "AHL"])
        self._league_picker.currentIndexChanged.connect(self._on_league_changed)
        box.addWidget(self._league_picker)
        row.addLayout(box, 1)
        dice = QPushButton("\U0001f3b2 Random team")
        dice.setToolTip("Random team")
        dice.setCursor(Qt.PointingHandCursor)
        dice.clicked.connect(self._random_team)
        row.addWidget(dice, 0, Qt.AlignBottom)
        lay.addLayout(row)
        # Hidden data holder (grid below is the real picker).
        self._team_combo = _NoWheelCombo()
        self._team_combo.hide()
        self._team_combo.currentIndexChanged.connect(self._on_team_combo_changed)
        lay.addWidget(self._team_combo)

        lay.addWidget(self._section_label("Database size"))
        self._db_pills = PillGroup(
            [(v, lbl, tip) for v, lbl, tip in _DB_SIZES])
        self._db_pills.set_selected(["default"])
        lay.addWidget(self._db_pills)
        self._db_hint = QLabel("~8,000 players \u00b7 recommended")
        _db_tips = {v: tip for v, _lbl, tip in _DB_SIZES}
        for _v, _b in self._db_pills._buttons.items():
            _b.toggled.connect(
                lambda checked, v=_v: checked and
                self._db_hint.setText(_db_tips.get(v, "")))
        style_text(self._db_hint, "faint", 12)
        lay.addWidget(self._db_hint)

        lay.addWidget(self._section_label("Season start date"))
        self._date_pills = PillGroup([
            ("August 1, 2026", "Aug 1"),
            ("September 1, 2026", "Sep 1"),
            ("October 1, 2026", "Oct 1"),
            ("November 1, 2026", "Nov 1"),
        ])
        self._date_pills.set_selected(["September 1, 2026"])
        lay.addWidget(self._date_pills)

        lay.addWidget(self._section_label("Difficulty"))
        self._diff_pills = PillGroup(list(_DIFFICULTIES))
        self._diff_pills.set_selected(["Amateur"])
        lay.addWidget(self._diff_pills)

        lay.addWidget(self._section_label("Leagues"))
        self._league_pills = PillGroup([(lg, lg) for lg in _LEAGUES], multi=True)
        self._league_pills.set_selected(["NHL", "AHL"])
        for _v, _b in self._league_pills._buttons.items():
            _b.toggled.connect(self._on_league_pills_changed)
        lay.addWidget(self._league_pills)

        lay.addWidget(self._section_label("Simulation detail"))
        self._sim_detail_box = QVBoxLayout()
        self._sim_detail_box.setSpacing(4)
        self._sim_detail_combos = {}
        sim_wrap = QWidget()
        sim_wrap.setLayout(self._sim_detail_box)
        lay.addWidget(sim_wrap)
        self._rebuild_sim_detail()
        _est = QLabel(_detail_estimate_note()
                      + " You can change this mid-career in "
                        "Settings → Simulation.")
        _est.setWordWrap(True)
        style_text(_est, "muted", 12)
        lay.addWidget(_est)

        lay.addWidget(self._section_label("Scoring rate"))
        try:
            from ..widgets.scoring_slider import ScoringSlider
            _default_rate = 1.0
            try:
                from .settings import _read_settings
                from scoring_balance import resolve_scoring_rate
                _default_rate = resolve_scoring_rate(_read_settings())
            except Exception:
                pass
            self._scoring_slider = ScoringSlider(_default_rate)
        except Exception:
            self._scoring_slider = None
        if self._scoring_slider is not None:
            lay.addWidget(self._scoring_slider)
            _note = QLabel("League rule for this career \u2014 saved with "
                           "the game, applies to every sim path.")
            style_text(_note, "faint", 12)
            _note.setWordWrap(True)
            lay.addWidget(_note)

        lay.addWidget(self._section_label("Options"))
        self._opt_fog = QCheckBox("Fog of war \u2014 unscouted ratings are estimates\n(scout to sharpen them)")
        self._opt_fog.setChecked(True)
        self._opt_fantasy = QCheckBox("Fantasy draft \u2014 redistribute all players at startup")
        self._opt_cap = QCheckBox("Salary cap \u2014 realistic cap management ($104M)")
        self._opt_cap.setChecked(True)
        self._opt_inj = QCheckBox("Injuries \u2014 player injuries and recovery system")
        self._opt_inj.setChecked(True)
        self._opt_morale = QCheckBox("Morale system \u2014 morale and team chemistry effects")
        self._opt_morale.setChecked(True)
        # Caleb: only GM difficulty is a startup choice. Draft-room
        # necessities (queue, Assistant GM, board, filters, undo,
        # auto-pick, pick trades) are always on; timer/live rounds
        # are draft-room controls, not startup settings.
        self._gm_difficulty = _NoWheelCombo()
        for label in ("GM difficulty: Easy", "GM difficulty: Normal",
                      "GM difficulty: Hard", "GM difficulty: Elite"):
            self._gm_difficulty.addItem(label, label.rsplit(" ", 1)[-1])
        self._gm_difficulty.setCurrentIndex(1)
        for cb in (self._opt_fog, self._opt_fantasy, self._opt_cap,
                   self._opt_inj, self._opt_morale):
            cb.setMinimumWidth(0)
            cb.setSizePolicy(QSizePolicy.Ignored,
                             QSizePolicy.Preferred)
            cb.setToolTip(cb.text())
            style_text(cb, "accent_pale", 14)
            cb.setMinimumHeight(36)  # big hit target (footage review)
            cb.setStyleSheet("QCheckBox::indicator{width:22px;height:22px;}")
            lay.addWidget(cb)
        lay.addWidget(self._gm_difficulty)

        lay.addWidget(self._section_label("Playoff format"))
        self._playoff_pills = PillGroup([
            ("divisional", "Divisional", "Top 3 per division + 2 wild cards"),
            ("conference", "Conference", "Top 8 per conference, classic 1v8"),
        ])
        self._playoff_pills.set_selected(["divisional"])
        lay.addWidget(self._playoff_pills)
        lay.addStretch(1)
        # Left options scroll on their own; the team grid (right)
        # stays pinned and fully visible. Was: one scroll for the
        # whole tab, so scrolling the options dragged the grid off
        # the top (clipped) and left the right side an empty void.
        left_host = QWidget()
        left_host.setLayout(lay)
        left_scroll = self._scroll_wrap(left_host)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(left_scroll, 5)

        # ---- right column: team grid + identity preview ----
        right = QVBoxLayout()
        right.setSpacing(8)
        rhead = QLabel("Take control of")
        style_text(rhead, "text_strong", 16, 800)
        right.addWidget(rhead)
        self._team_preview = QLabel("Pick a club")
        self._team_preview.setWordWrap(True)
        self._team_preview.setMinimumHeight(64)
        right.addWidget(self._team_preview)
        self._team_grid_host = QWidget()
        self._team_grid = QGridLayout(self._team_grid_host)
        self._team_grid.setSpacing(6)
        self._team_grid.setContentsMargins(0, 0, 0, 0)
        # Grid fills the column height (buttons stretch, see
        # _rebuild_team_grid); its own scroll only kicks in on
        # short windows where 11 rows cannot fit.
        grid_scroll = self._scroll_wrap(self._team_grid_host)
        grid_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        right.addWidget(grid_scroll, 1)
        right_host = QWidget()
        right_host.setLayout(right)
        outer.addWidget(right_host, 6)
        self._team_buttons = {}
        return page

    def _on_team_combo_changed(self, *args):
        name = self._team_combo.currentData()
        for n, b in getattr(self, "_team_buttons", {}).items():
            b.setChecked(n == name)
        self._update_team_preview(name)
        self._update_start_state()

    def _update_team_preview(self, name):
        if not name:
            self._team_preview.setText("Pick a club")
            self._team_preview.setStyleSheet("")
            return
        try:
            from native_ui.team_colors import colors as _tc
            c = _tc(name)
        except Exception:
            c = {"primary": TOKENS["accent"], "secondary": TOKENS["accent"],
                 "on_primary": "#ffffff", "abbr": name[:3].upper(),
                 "deep": TOKENS["panel"]}
        league = self._league_picker.currentText() or "NHL"
        self._team_preview.setText(
            f"<span style='font-size:26px;font-weight:900;'>"
            f"{c['abbr']}</span>  "
            f"<span style='font-size:19px;font-weight:800;'>{name}</span>"
            f"<br><span style='font-size:12px;'>{league} \u00b7 your "
            f"franchise from opening night \u00b7 Start Career below</span>")
        self._team_preview.setStyleSheet(
            f"background: {TOKENS['panel_alt']};"
            f" color: {TOKENS['text_strong']};"
            f" border: 1px solid {c['primary']};"
            f" border-left: 8px solid {c['primary']};"
            " border-radius: 8px; padding: 10px 14px;")

    def _rebuild_team_grid(self, names):
        clear_layout(self._team_grid)
        self._team_buttons = {}
        try:
            from native_ui.team_colors import colors as _tc
        except Exception:
            _tc = None
        # 3 cols: 4 clipped the right column at 1280 (lane J shot);
        # 32 teams = 11 rows, still fits the tab height.
        cols = 3
        for i, name in enumerate(names):
            c = _tc(name) if _tc else {"primary": TOKENS["accent"],
                                       "abbr": name[:3].upper(),
                                       "on_primary": "#fff"}
            btn = QPushButton(f"{c['abbr']}  {name}")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumHeight(28)
            btn.setMinimumWidth(0)
            from PySide6.QtWidgets import QSizePolicy as _QSP
            # Expanding vertically: 11 rows fill the pinned right
            # column at any window height instead of stopping
            # short and leaving dead space under the grid.
            btn.setSizePolicy(_QSP.Ignored, _QSP.Expanding)
            btn.setToolTip(name)
            btn.setStyleSheet(
                f"QPushButton {{ background: {TOKENS['panel_alt']};"
                f" color: {TOKENS['text']}; text-align: left;"
                f" border: 1px solid {TOKENS['border_strong']};"
                f" border-left: 6px solid {c['primary']};"
                " border-radius: 6px; padding: 5px 8px; font-size: 12px;"
                " font-weight: 700; }"
                f"QPushButton:hover {{ border-color: {c['primary']}; }}"
                f"QPushButton:checked {{ background: {c['primary']};"
                f" color: {c['on_primary']};"
                f" border-color: {c['primary']}; }}")
            btn.clicked.connect(
                lambda _c=False, n=name: self._select_team(n))
            self._team_grid.addWidget(btn, i // cols, i % cols)
            self._team_buttons[name] = btn
        for col in range(cols):
            self._team_grid.setColumnStretch(col, 1)
        for row in range((len(names) + cols - 1) // cols):
            self._team_grid.setRowStretch(row, 1)
        cur = self._team_combo.currentData()
        if cur in self._team_buttons:
            self._team_buttons[cur].setChecked(True)
        self._update_team_preview(cur)

    def _select_team(self, name):
        idx = self._team_combo.findData(name)
        if idx >= 0:
            self._team_combo.setCurrentIndex(idx)  # fires preview/state
        else:
            self._update_team_preview(name)

    def preselect_team(self, name):
        """Menu club-chip quick-start: land on Choose Team with that
        club already selected (Start Career armed). Names differ by
        source -- menu says "New York Rangers", the picker says
        "NY Rangers" -- so fall back to abbreviation match. Returns
        the picker name actually selected, or None."""
        if not name:
            return None
        if self._team_combo.count() == 0:
            self._populate_teams()
        target = name
        if self._team_combo.findData(target) < 0:
            try:
                from native_ui.team_colors import abbr
                want = abbr(name)
                target = next(
                    (self._team_combo.itemData(i)
                     for i in range(self._team_combo.count())
                     if abbr(self._team_combo.itemData(i)) == want),
                    None)
            except Exception:
                target = None
        if not target:
            return None
        self._tabs.setCurrentIndex(0)  # 1 · Choose Team
        self._select_team(target)
        return target

    def _on_league_pills_changed(self):
        sel = self._league_pills.selected()
        if not sel:
            # keep at least one league
            self._league_pills.set_selected(["NHL"])
            sel = ["NHL"]
        # sync the league picker
        cur = self._league_picker.currentText()
        self._league_picker.blockSignals(True)
        self._league_picker.clear()
        self._league_picker.addItems(sel)
        idx = self._league_picker.findText(cur)
        self._league_picker.setCurrentIndex(idx if idx >= 0 else 0)
        self._league_picker.blockSignals(False)
        self._rebuild_sim_detail()
        self._populate_teams()

    def _rebuild_sim_detail(self):
        # clear
        clear_layout(self._sim_detail_box)
        self._sim_detail_combos = {}
        for lg in self._league_pills.selected():
            row = QHBoxLayout()
            lbl = QLabel(lg)
            style_text(lbl, "muted_blue", 13)
            lbl.setMinimumWidth(60)
            row.addWidget(lbl)
            combo = _NoWheelCombo()
            combo.setMinimumWidth(0)
            combo.setSizePolicy(QSizePolicy.Ignored,
                                QSizePolicy.Preferred)
            for val, lab in _SIM_DETAILS:
                combo.addItem(lab, val)
            dflt = _SIM_DEFAULTS.get(lg, "quick")
            combo.setCurrentIndex(
                max(0, combo.findData(dflt)))
            row.addWidget(combo, 1)
            wrap = QWidget()
            wrap.setLayout(row)
            self._sim_detail_box.addWidget(wrap)
            self._sim_detail_combos[lg] = combo

    def _on_league_changed(self):
        self._populate_teams()

    def _random_team(self):
        if self._team_combo.count():
            self._team_combo.setCurrentIndex(
                random.randrange(self._team_combo.count()))

    def _populate_teams(self):
        """Fill the team picker with the CHOSEN league's teams.

        Pre-generation names come from new_game_config.preview_team_names
        (real NHL/AHL lists); the template league only holds NHL clubs,
        so reading it unfiltered put NHL names under the AHL picker and
        make_config silently substituted a different team."""
        try:
            self._team_combo.blockSignals(True)
            self._team_combo.clear()
            names = []
            try:
                import new_game_config as _ngs
                names = _ngs.preview_team_names(
                    self._league_picker.currentText() or "NHL")
            except Exception:
                names = []
            if not names:
                league = getattr(self.game, "league", None)
                teams = getattr(league, "teams", []) if league else []
                names = [getattr(t, "team_name", str(t)) for t in teams]
            for name in names:
                self._team_combo.addItem(name, name)
            self._team_names = names
        finally:
            try:
                self._team_combo.blockSignals(False)
            except Exception:
                pass
        try:
            self._rebuild_team_grid(getattr(self, "_team_names", []))
        except Exception as e:
            print(f"[setup] team grid failed: {e}")
        self._update_start_state()

    # -- TAB: Advanced Setup ----------------------------------------------
    def _make_advanced_tab(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(8)

        head = QLabel("Advanced Configuration")
        style_text(head, "text_strong", 20, 800)
        lay.addWidget(head)
        sub = QLabel("Fine-tune your hockey management experience.")
        style_text(sub, "muted_blue", 13)
        lay.addWidget(sub)

        lay.addWidget(self._section_label("Presets"))
        self._preset_pills = PillGroup([
            ("arcade", "🕹️ Arcade", "Fast, fun, fantasy draft, no cap"),
            ("realistic", "📊 Realistic", "Full sim, real difficulty"),
            ("challenge", "🔥 Challenge", "Maximum difficulty"),
            ("quick", "⚡ Quick", "Short season, fast"),
        ])
        for _v, _b in self._preset_pills._buttons.items():
            _b.toggled.connect(
                lambda checked, v=_v: checked and self._apply_preset(v))
        lay.addWidget(self._preset_pills)
        # PD-02: presets (Realistic) silently unchecked Fantasy on
        # the OTHER tab -- Chris read it as "tab switch untoggled
        # it". Show the live option state where the preset is
        # clicked so any change is visible immediately.
        self._options_summary = QLabel("")
        self._options_summary.setWordWrap(True)
        style_text(self._options_summary, "accent_pale", 13, 700)
        lay.addWidget(self._options_summary)
        # Presets/modes overwrote options with no way back.
        _reset_btn = QPushButton("Reset options to defaults")
        _reset_btn.setCursor(Qt.PointingHandCursor)
        _reset_btn.clicked.connect(self._reset_options)
        lay.addWidget(_reset_btn, 0, Qt.AlignLeft)

        lay.addWidget(self._section_label("AI difficulty"))
        row = QHBoxLayout()
        box = QVBoxLayout()
        box.addWidget(self._field_label("Trade difficulty"))
        self._opt_trade_diff = _NoWheelCombo()
        self._opt_trade_diff.addItems(["Very Easy", "Easy", "Realistic",
                                      "Hard", "Nearly Impossible"])
        self._opt_trade_diff.setCurrentText("Realistic")
        box.addWidget(self._opt_trade_diff)
        row.addLayout(box, 1)
        lay.addLayout(row)

        lay.addWidget(self._section_label("Gameplay features"))
        # NOTE: International players / Realistic progression /
        # CPU GM intelligence / Season length controls were removed
        # 2026-12-24: no engine consumer exists for them, so they
        # were dead options promising effects that never happened.
        self._opt_no_pen = QCheckBox(
            "Start without cap penalties — clear real-life dead cap")
        # No composite ratings anywhere (Caleb, 2026-12-30): no
        # opt-in checkbox; the setting is forced False below.
        for cb in (self._opt_no_pen,):
            style_text(cb, "accent_pale", 13)
            lay.addWidget(cb)

        lay.addStretch(1)
        return self._scroll_wrap(page)

    def _reset_options(self):
        """Undo preset/mode changes: shipped defaults, no preset."""
        for b in self._preset_pills._buttons.values():
            b.blockSignals(True); b.setChecked(False); b.blockSignals(False)
        self._opt_fog.setChecked(True)
        self._opt_fantasy.setChecked(False)
        self._opt_cap.setChecked(True)
        self._opt_inj.setChecked(True)
        self._opt_morale.setChecked(True)
        self._opt_no_pen.setChecked(False)
        self._opt_trade_diff.setCurrentText("Realistic")
        self._gm_difficulty.setCurrentIndex(1)
        self._diff_pills.set_selected(["Amateur"])
        self._db_pills.set_selected(["default"])
        self._playoff_pills.set_selected(["divisional"])

    def _apply_preset(self, name):
        """Apply an advanced preset bundle (HTML preset-pills parity)."""
        if name == "arcade":
            self._opt_fantasy.setChecked(True)
            self._opt_cap.setChecked(False)
            self._diff_pills.set_selected(["Rookie"])
            self._opt_trade_diff.setCurrentText("Very Easy")
        elif name == "realistic":
            self._opt_fantasy.setChecked(False)
            self._opt_cap.setChecked(True)
            self._diff_pills.set_selected(["Professional"])
            self._opt_trade_diff.setCurrentText("Realistic")
            self._opt_fog.setChecked(True)
        elif name == "challenge":
            self._diff_pills.set_selected(["Hall of Fame"])
            self._opt_trade_diff.setCurrentText("Nearly Impossible")
            self._opt_cap.setChecked(True)
        elif name == "quick":
            self._db_pills.set_selected(["small"])
            self._diff_pills.set_selected(["Amateur"])

    # -- TAB: Load Game ---------------------------------------------------
    def _make_load_tab(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(10)

        head = QLabel("Load Game")
        style_text(head, "text_strong", 20, 800)
        lay.addWidget(head)
        sub = QLabel("Pick up right where you left off.")
        style_text(sub, "muted_blue", 13)
        lay.addWidget(sub)
        self._saves_dir_label = QLabel("")
        style_text(self._saves_dir_label, "faint", 12)
        self._saves_dir_label.setWordWrap(True)
        lay.addWidget(self._saves_dir_label)

        self._save_list = QListWidget()
        # Save list inherits the shared theme list style.
        # Beta22: double-click must load the row actually clicked, not
        # whatever currentRow happens to hold.
        self._save_list.itemDoubleClicked.connect(
            lambda item: self._load_selected_save(
                self._save_list.row(item)))
        self._save_list.currentRowChanged.connect(
            lambda _i: self._sync_load_buttons())
        lay.addWidget(self._save_list, 1)
        self._save_rows = []
        # Visible outcome line: every Load/Delete click lands here even
        # if a modal is missed -- beta22 "Load Selected dead, no
        # feedback" must be impossible to repeat silently.
        self._load_status = QLabel("")
        style_text(self._load_status, "muted_blue", 13)
        self._load_status.setWordWrap(True)
        lay.addWidget(self._load_status)

        row = QHBoxLayout()
        load_btn = QPushButton("Load Selected")
        load_btn.setObjectName("primary-btn")
        load_btn.setCursor(Qt.PointingHandCursor)
        load_btn.clicked.connect(lambda: self._load_selected_save())
        row.addWidget(load_btn)
        self._load_btn = load_btn
        del_btn = QPushButton("Delete Selected")
        del_btn.setCursor(Qt.PointingHandCursor)
        del_btn.clicked.connect(self._delete_selected_save)
        row.addWidget(del_btn)
        self._delete_save_btn = del_btn
        imp_btn = QPushButton("Import Save")
        imp_btn.setCursor(Qt.PointingHandCursor)
        imp_btn.clicked.connect(self._import_save)
        row.addWidget(imp_btn)
        row.addStretch(1)
        lay.addLayout(row)
        return page

    def _refresh_save_list(self):
        """Lane J: shared discovery (manual saves first, fallback
        snapshots collapsed to one labelled Continue row), the actual
        saves folder named on screen, and errors shown instead of a
        bare "No saves found." that hid why."""
        self._save_list.clear()
        self._save_rows = []
        err = ""
        base = ""
        try:
            from .save import _save_manager, discover_saves
            sm = _save_manager(self.game)
            rows, base, err = discover_saves(sm)
            for f in rows:
                name = str(f.get("label") or f.get("filename", ""))
                mod = f.get("modified")
                mod_s = (mod.strftime("%Y-%m-%d %H:%M")
                         if hasattr(mod, "strftime") else str(mod or ""))
                size_mb = (f.get("size") or 0) / 1048576.0
                label = name
                extra = " \u00b7 ".join(
                    x for x in (mod_s, f"{size_mb:.1f} MB" if size_mb else "")
                    if x)
                if extra:
                    label = f"{label}   ({extra})"
                self._save_list.addItem(label)
                self._save_rows.append(f)
        except Exception as e:
            err = log_and_friendly(
                e, "Couldn't read the saves folder",
                "setup/list-saves").split("\n")[0]
        try:
            self._saves_dir_label.setText(
                f"Saves folder: {base}" if base else "")
        except Exception:
            pass
        if not self._save_rows:
            self._save_list.addItem(
                err or "No saves yet \u2014 start a career and it is "
                       "saved automatically, or import a .hm save.")
        else:
            # Preselect the newest save so Load Selected is live on
            # arrival (a click with no selection read as "dead").
            self._save_list.setCurrentRow(0)
        self._sync_load_buttons()

    def _sync_load_buttons(self):
        has = self._selected_save_row() is not None
        for btn in (getattr(self, "_load_btn", None),
                    getattr(self, "_delete_save_btn", None)):
            if btn is not None:
                btn.setEnabled(has)

    def _load_note(self, msg):
        try:
            self._load_status.setText(msg)
        except Exception:
            pass
        print(f"[setup/load] {msg}")

    def _selected_save_row(self, row=None):
        idx = self._save_list.currentRow() if row is None else row
        if 0 <= idx < len(self._save_rows):
            return self._save_rows[idx]
        return None

    @staticmethod
    def _save_display_name(s):
        """Real filename first; label only as a qualifier. The confirm
        dialog naming a different string than the file it loads was a
        beta22 defect."""
        fname = str(s.get("filename", "") or "")
        label = str(s.get("label", "") or "")
        if label and fname and label != fname:
            return f"{fname} ({label})"
        return fname or label or "save"

    def _resolve_row_path(self, sm, s):
        """Try every reference shape the row carries, in order."""
        from .save import _resolve_save_id
        # No bare-filename fallback: a missing filepath must fail
        # loudly, not load a same-named save from another folder.
        for ref in (s.get("filepath", ""), s.get("id", "")):
            if ref:
                path = _resolve_save_id(sm, ref)
                if path and os.path.exists(path):
                    return path
        return None

    def _load_selected_save(self, row=None):
        # Whole handler guarded: an exception escaping a Qt slot is
        # invisible in the packaged build -- that IS the dead button.
        try:
            self._load_selected_save_inner(row)
        except Exception as e:
            msg = log_and_friendly(e, "Couldn't load that save",
                                   "setup/load")
            self._load_note(msg.split("\n")[0])
            modal.warning(self, "Load Game", msg)

    def _load_selected_save_inner(self, row=None):
        s = self._selected_save_row(row)
        if not s:
            self._load_note("Select a save first.")
            modal.information(self, "Load Game", "Select a save first.")
            return
        name = self._save_display_name(s)
        self._load_note(f"Loading {name}\u2026")
        from .save import _save_manager, _suppress_tk_popups
        sm = _save_manager(self.game)
        if sm is None:
            self._load_note("Save system unavailable.")
            modal.warning(self, "Load Game", "Save system unavailable.")
            return
        path = self._resolve_row_path(sm, s)
        if not path:
            self._load_note(f"Save file not found: {name}")
            modal.warning(
                self, "Load Game",
                f"Save file not found: {name}\n"
                "It may have been moved or deleted outside the game.")
            self._refresh_save_list()
            return
        ans = modal.question(
            self, "Load game",
            f'Load "{name}"?',
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ans != QMessageBox.Yes:
            self._load_note("Load cancelled.")
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        err_msg = ""
        try:
            self._progress.start(
                "Loading your career\u2026", show_cancel=False,
                note="Reading your save — no percentage is shown "
                     "because loading is one step with no "
                     "measurable halfway point. The elapsed clock "
                     "shows it is still working.")
            self._progress.set_progress(
                None, "Loading game",
                f"{name} — rebuilding the league from your save; "
                "this can take half a minute.")
            # Off the UI thread (overlay covers the screen, no
            # cancel): inline, the spinner/elapsed/indeterminate
            # bar all froze for the whole load and read as a hang.
            def _load():
                with _suppress_tk_popups():
                    return bool(sm.load_game(path))
            ok = bool(_run_off_ui_thread(_load))
        except Exception as e:
            ok = False
            err_msg = log_and_friendly(
                e, f"Couldn't load {name}", "setup/load")
        finally:
            try:
                self._progress.stop()
            except Exception:
                pass
            QApplication.restoreOverrideCursor()
        if not ok:
            # The engine names the real cause (integrity check,
            # rollback, advance still running) in _last_load_error;
            # guessing "incompatible version" misled players and
            # hid the actionable reason.
            if not err_msg:
                err_msg = clean_engine_message(
                    getattr(sm, "_last_load_error", ""),
                    f"Couldn't load {name}") or (
                    f"Couldn't load {name}. The save could not be "
                    "read — it may be damaged or from a much older "
                    "version. Try another save; this file was not "
                    "changed.")
            self._load_note(err_msg.split("\n")[0])
            modal.warning(self, "Load Game", err_msg)
            return
        self._load_note(f"Loaded {name}.")
        # Load warnings used to go to a Tk popup this screen
        # suppresses, so "some state may be missing" never reached
        # the player. Surface them in Qt.
        _warns = [str(w) for w in
                  (getattr(sm, "_last_load_warnings", None) or [])]
        if _warns:
            modal.warning(
                self, "Loaded with warnings",
                f"{name} loaded, but some state may be missing:\n"
                + "\n".join(f"- {w}" for w in _warns[:8])
                + ("\n… and more (see the app log)."
                   if len(_warns) > 8 else ""))
        try:
            hook = getattr(self.game, "on_game_loaded", None)
            if callable(hook):
                hook()
        except Exception as e:
            print(f"[setup/load] on_game_loaded hook failed: {e}")
        self._stop_mp()
        self.main_window.refresh()
        self.main_window.show_screen("hub")

    def _delete_selected_save(self):
        try:
            s = self._selected_save_row()
            if not s:
                self._load_note("Select a save first.")
                modal.information(self, "Delete save",
                                  "Select a save first.")
                return
            name = self._save_display_name(s)
            from .save import _save_manager
            sm = _save_manager(self.game)
            path = self._resolve_row_path(sm, s) if sm else None
            if not path:
                self._load_note(f"Save file not found: {name}")
                modal.warning(self, "Delete save",
                              f"Save file not found: {name}")
                self._refresh_save_list()
                return
            ans = modal.question(
                self, "Delete save",
                f'Delete "{name}" permanently?',
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ans != QMessageBox.Yes:
                self._load_note("Delete cancelled.")
                return
            os.remove(path)
            self._load_note(f"Deleted {name}.")
            self._refresh_save_list()
        except Exception as e:
            msg = log_and_friendly(e, "Couldn't delete that save",
                                   "setup/delete-save")
            self._load_note(msg.split("\n")[0])
            modal.warning(self, "Delete save", msg)

    def _import_save(self):
        from .save import _save_manager, _saves_dir
        sm = _save_manager(self.game)
        if sm is None:
            modal.warning(self, "Import Save", "Save system unavailable.")
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Import save", "",
            "Save files (*.dat *.save *.pkl *.hm);;All files (*)")
        if not path:
            return
        try:
            dest_dir = _saves_dir(sm)
            os.makedirs(dest_dir, exist_ok=True)
            name = os.path.basename(path)
            dest = os.path.join(dest_dir, name)
            if os.path.exists(dest):
                if os.path.samefile(path, dest):
                    modal.information(self, "Import Save",
                                      "That save is already in your list.")
                    return
                ans = modal.question(
                    self, "Import Save",
                    f'You already have a save called "{name}". Replace it? '
                    "The one you have now will be lost.",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                if ans != QMessageBox.Yes:
                    return
            shutil.copy2(path, dest)
        except Exception as e:
            modal.warning(self, "Import Save", log_and_friendly(
                e, "Couldn't import that save", "setup/import-save"))
            return
        self._refresh_save_list()
        modal.information(self, "Import Save", "Save imported.")

    # -- TAB: Multiplayer -------------------------------------------------
    def _make_mp_tab(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(10)

        head = QLabel("Multiplayer")
        style_text(head, "text_strong", 20, 800)
        lay.addWidget(head)
        sub = QLabel("Play with friends over your Radmin VPN / virtual LAN network. "
                     "One player hosts the canonical game; others join and claim teams.")
        style_text(sub, "muted_blue", 13)
        sub.setWordWrap(True)
        lay.addWidget(sub)

        cols = QHBoxLayout()
        cols.setSpacing(16)

        # Host panel
        host_box = QGroupBox("Host a Game")
        # Group boxes inherit the shared theme style.
        hl = QVBoxLayout(host_box)
        hl.addWidget(self._field_label("Display name"))
        self._mp_host_name = QLineEdit()
        self._mp_host_name.setMaxLength(30)
        self._mp_host_name.setPlaceholderText("Your name")
        hl.addWidget(self._mp_host_name)
        hl.addWidget(self._field_label("Port"))
        self._mp_host_port = QLineEdit(str(_MP_DEFAULT_PORT))
        self._mp_host_port.setMaxLength(5)
        hl.addWidget(self._mp_host_port)
        hint = QLabel("Friends join using your Radmin VPN IP address.")
        style_text(hint, "faint", 12)
        hint.setWordWrap(True)
        hl.addWidget(hint)
        host_btn = QPushButton("Host Game →")
        host_btn.setObjectName("primary-btn")
        host_btn.setCursor(Qt.PointingHandCursor)
        host_btn.clicked.connect(self._mp_host_clicked)
        hl.addWidget(host_btn)
        self._mp_host_status = QLabel("")
        style_text(self._mp_host_status, "muted_blue", 12)
        self._mp_host_status.setWordWrap(True)
        hl.addWidget(self._mp_host_status)
        self._mp_lobby_box = QWidget()
        ll = QVBoxLayout(self._mp_lobby_box)
        ll.setContentsMargins(0, 0, 0, 0)
        lobby_head = QLabel("Lobby — connected GMs")
        style_text(lobby_head, "accent_pale", 13, 700)
        ll.addWidget(lobby_head)
        self._mp_lobby_list = QListWidget()
        self._mp_lobby_list.setMaximumHeight(120)
        ll.addWidget(self._mp_lobby_list)
        start_mp_btn = QPushButton("Start Multiplayer Game →")
        start_mp_btn.setObjectName("primary-btn")
        start_mp_btn.setCursor(Qt.PointingHandCursor)
        start_mp_btn.clicked.connect(self._mp_start_hosted_game)
        ll.addWidget(start_mp_btn)
        self._mp_lobby_box.setVisible(False)
        hl.addWidget(self._mp_lobby_box)
        hl.addStretch(1)
        cols.addWidget(host_box, 1)

        # Join panel
        join_box = QGroupBox("Join a Game")
        jl = QVBoxLayout(join_box)
        jl.addWidget(self._field_label("Host IP address"))
        self._mp_join_ip = QLineEdit()
        self._mp_join_ip.setPlaceholderText("e.g. 26.123.45.67")
        jl.addWidget(self._mp_join_ip)
        jl.addWidget(self._field_label("Port"))
        self._mp_join_port = QLineEdit(str(_MP_DEFAULT_PORT))
        self._mp_join_port.setMaxLength(5)
        jl.addWidget(self._mp_join_port)
        jl.addWidget(self._field_label("Your name"))
        self._mp_join_name = QLineEdit()
        self._mp_join_name.setMaxLength(30)
        self._mp_join_name.setPlaceholderText("Your name")
        jl.addWidget(self._mp_join_name)
        join_btn = QPushButton("Join Game →")
        join_btn.setObjectName("primary-btn")
        join_btn.setCursor(Qt.PointingHandCursor)
        join_btn.clicked.connect(self._mp_join_clicked)
        jl.addWidget(join_btn)
        self._mp_join_status = QLabel("")
        style_text(self._mp_join_status, "muted_blue", 12)
        self._mp_join_status.setWordWrap(True)
        jl.addWidget(self._mp_join_status)
        self._mp_claim_box = QWidget()
        cl = QVBoxLayout(self._mp_claim_box)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.addWidget(QLabel("Claim your team"))
        self._mp_team_list = QListWidget()
        self._mp_team_list.setMaximumHeight(160)
        self._mp_team_list.itemDoubleClicked.connect(
            lambda item: self._mp_claim_team(item))
        cl.addWidget(self._mp_team_list)
        claim_btn = QPushButton("Claim Selected Team")
        claim_btn.setCursor(Qt.PointingHandCursor)
        claim_btn.clicked.connect(
            lambda: self._mp_claim_team(self._mp_team_list.currentItem()))
        cl.addWidget(claim_btn)
        spec_btn = QPushButton("Join as spectator instead")
        spec_btn.setCursor(Qt.PointingHandCursor)
        spec_btn.clicked.connect(self._mp_spectate)
        cl.addWidget(spec_btn)
        self._mp_claim_box.setVisible(False)
        jl.addWidget(self._mp_claim_box)
        jl.addStretch(1)
        cols.addWidget(join_box, 1)

        lay.addLayout(cols, 1)
        return self._scroll_wrap(page)

    # -- multiplayer logic ------------------------------------------------
    def _local_ips(self):
        ips = []
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None):
                ip = info[4][0]
                if ":" not in ip and not ip.startswith("127.") and ip not in ips:
                    ips.append(ip)
        except Exception:
            pass
        return ips or ["127.0.0.1"]

    def _mp_host_clicked(self):
        name = self._mp_host_name.text().strip() or "Host"
        try:
            port = int(self._mp_host_port.text().strip() or _MP_DEFAULT_PORT)
        except ValueError:
            self._mp_host_status.setText("Port must be a number.")
            return
        self._mp_pending_host = {"name": name, "port": port}
        ips = ", ".join(self._local_ips())
        self._mp_host_status.setText(
            f"Hosting on {ips}:{port}\nShare your Radmin VPN IP with friends.")
        self._mp_lobby_box.setVisible(True)
        self._mp_lobby_list.clear()
        self._mp_lobby_list.addItem("Waiting for players…")

    def _mp_start_hosted_game(self):
        """Create the career, wire the MultiplayerHost, start the league."""
        if not self._mp_pending_host:
            return
        cfg = self._mp_pending_host
        # 1) run the normal new-career flow
        if not self._do_new_career():
            return
        # 2) wire the host on the fresh game
        try:
            from multiplayer.net_host import MultiplayerHost
            from .save import _save_manager
            sm = _save_manager(self.game)
            if sm is None:
                raise RuntimeError("save system unavailable")

            def _state_provider():
                blob = sm.state_provider_blob()
                return blob, str(getattr(self.game, "current_date", "")), "host-sync"

            def _get_teams():
                try:
                    return [{"id": t.team_name, "name": t.team_name}
                            for t in self.game.league.teams]
                except Exception:
                    return []

            self._stop_mp()
            self._mp_host = MultiplayerHost(
                _state_provider, host_name=cfg["name"],
                port=cfg["port"], get_teams=_get_teams)
            self._mp_host.start()
            try:
                self._mp_host.start_game()
            except Exception:
                pass
            self._mp_timer.start(2000)
            self._mp_poll()
            modal.information(
                self, "Multiplayer",
                f"League started — welcome, Commissioner.\n"
                f"Hosting on {', '.join(self._local_ips())}:{cfg['port']}")
        except OSError as e:
            modal.warning(self, "Multiplayer", log_and_friendly(
                e, f"Couldn't host on port {cfg['port']}",
                "setup/mp-host"))
            return
        except Exception as e:
            modal.warning(self, "Multiplayer", log_and_friendly(
                e, "Couldn't start hosting", "setup/mp-host"))
            return
        self.main_window.refresh()
        self.main_window.show_screen("hub")

    def _mp_join_clicked(self):
        ip = self._mp_join_ip.text().strip()
        name = self._mp_join_name.text().strip() or "Player"
        try:
            port = int(self._mp_join_port.text().strip() or _MP_DEFAULT_PORT)
        except ValueError:
            self._mp_join_status.setText("Port must be a number.")
            return
        if not ip:
            self._mp_join_status.setText("Enter the host IP address.")
            return
        try:
            from multiplayer.net_client import MultiplayerClient
            self._stop_mp()
            self._mp_client = MultiplayerClient(name)
            self._mp_client.connect(ip, port)
        except Exception as e:
            self._mp_join_status.setText(log_and_friendly(
                e, "Couldn't join that game", "setup/mp-join"))
            self._mp_client = None
            return
        self._mp_join_status.setText("Connected — waiting for lobby…")
        self._mp_claim_box.setVisible(True)
        self._mp_timer.start(1500)

    def _mp_claim_team(self, item):
        if item is None or self._mp_client is None:
            return
        team_id = item.data(Qt.UserRole)
        if not team_id:
            return
        try:
            self._mp_client.claim_team(team_id)
            self._mp_join_status.setText(
                "Team claimed! Waiting for host to start…")
        except Exception as e:
            self._mp_join_status.setText(log_and_friendly(
                e, "Couldn't claim that team", "setup/mp-claim"))

    def _mp_spectate(self):
        self._mp_join_status.setText(
            "Spectating — waiting for host to start…")

    def _mp_poll(self):
        # Host lobby
        if self._mp_host is not None:
            try:
                members = self._mp_host.get_lobby() or []
                self._mp_lobby_list.clear()
                if members:
                    for m in members:
                        nm = m.get("name", "?")
                        tm = m.get("team")
                        self._mp_lobby_list.addItem(
                            f"{nm}" + (f" — {tm}" if tm else " (no team)"))
                else:
                    self._mp_lobby_list.addItem("Waiting for players…")
            except Exception:
                pass
        # Client events
        if self._mp_client is not None:
            try:
                for etype, data in self._mp_client.poll_events():
                    self._mp_on_client_event(etype, data or {})
            except Exception:
                pass

    def _mp_on_client_event(self, etype, data):
        if etype == "welcome":
            teams = data.get("teams") or []
            taken = data.get("teams_taken") or {}
            self._mp_team_list.clear()
            for t in teams:
                tid = t.get("id") if isinstance(t, dict) else str(t)
                nm = t.get("name") if isinstance(t, dict) else str(t)
                holder = taken.get(tid)
                item = QListWidgetItem(
                    f"{nm}" + (f" — taken by {holder}" if holder else ""))
                item.setData(Qt.UserRole, tid)
                if holder:
                    item.setFlags(item.flags() & ~Qt.ItemIsEnabled)
                self._mp_team_list.addItem(item)
            self._mp_join_status.setText("Choose your team (double-click).")
        elif etype == "team_claimed":
            if data.get("manager_name") == (self._mp_client.name if self._mp_client else ""):
                self._mp_join_status.setText(
                    "Team claimed! Waiting for host to start…")
        elif etype in ("game_started", "state_sync"):
            self._mp_apply_snapshot(data.get("save_bytes"))
        elif etype == "error":
            self._mp_join_status.setText(
                f"Error: {data.get('message', 'unknown')}")
        elif etype == "disconnected":
            self._mp_join_status.setText(
                f"Disconnected: {data.get('reason', 'host closed')}")
            self._stop_mp()

    def _mp_apply_snapshot(self, save_bytes):
        if not save_bytes:
            self._mp_join_status.setText("Waiting for host sync…")
            return
        self._mp_join_status.setText("Host started — downloading game state…")
        QApplication.processEvents()
        try:
            from save_load_system import decode_save_bytes
            data = decode_save_bytes(bytes(save_bytes))
        except Exception as e:
            self._mp_join_status.setText(log_and_friendly(
                e, "Couldn't sync with the host", "setup/mp-sync"))
            return
        try:
            from .save import _save_manager
            sm = _save_manager(self.game)
            if sm is None:
                raise RuntimeError("save system unavailable")
            ok = bool(sm._restore_game_state(data))
            if not ok:
                raise RuntimeError("could not apply the host's update")
            # point at the claimed club (or spectate)
            team_id = getattr(self._mp_client, "team_id", None)
            gm = self.game
            if team_id:
                for t in getattr(getattr(gm, "league", None), "teams", []) or []:
                    if str(getattr(t, "team_name", "")) == str(team_id):
                        gm.user_team = t
                        break
            try:
                hook = getattr(gm, "on_game_loaded", None)
                if callable(hook):
                    hook()
            except Exception:
                pass
        except Exception as e:
            self._mp_join_status.setText(log_and_friendly(
                e, "Couldn't join that game", "setup/mp-join"))
            return
        self._mp_join_status.setText("Synced — entering the league…")
        self._stop_mp()
        self.main_window.refresh()
        self.main_window.show_screen("hub")

    def _stop_mp(self):
        try:
            self._mp_timer.stop()
        except Exception:
            pass
        if self._mp_host is not None:
            try:
                self._mp_host.stop()
            except Exception:
                pass
            self._mp_host = None
        if self._mp_client is not None:
            try:
                self._mp_client.disconnect()
            except Exception:
                pass
            self._mp_client = None

    # -- config collection (HTML collectConfig parity) ----------------------
    # -- TAB: Universe Packs (Item 3) --------------------------------------
    def _make_universe_tab(self):
        from native_ui.screens.universe_packs import UniversePackWizard
        self._universe_wizard = UniversePackWizard(self._do_pack_career)
        return self._scroll_wrap(self._universe_wizard)

    def _do_pack_career(self, pack, team_name, gm_name):
        """Start a career in a validated, test-sim-gated universe pack."""
        import universe_packs as _up
        manifest = pack.get("manifest") or {}
        try:
            self._progress.start(
                title="Building your universe…", team_name=team_name,
                note="Applying the universe pack — no percentage is "
                     "shown because this is one step with no "
                     "measurable halfway point.")
            self._progress.set_progress(
                None, "Loading universe pack",
                f"{manifest.get('name', '')} · {team_name}")
            QApplication.processEvents()
            _up.apply_pack_to_game(
                self.game, pack, team_name, gm_name,
                fog_of_war=self._opt_fog.isChecked(),
                show_composite_ratings=False)
            try:
                from roster_limits import ensure_all_teams_lines
                ensure_all_teams_lines(
                    getattr(getattr(self.game, "league", None),
                            "teams", None) or
                    [getattr(self.game, "user_team", None)],
                    user_team=getattr(self.game, "user_team", None))
            except Exception as e:
                print(f"[setup] pack auto-populate lines failed: {e}")
            # Same lane-J persist as a normal career: save immediately
            # so Load Game always finds it.
            try:
                self._progress.set_progress(
                    None, "Saving your career",
                    "So Load Game always finds this career")
                sm = getattr(self.game, "save_manager", None)
                if sm is not None and getattr(self.game, "user_team", None):
                    _tname = self.game.user_team.team_name.replace(" ", "_")
                    _save_off_ui_thread(
                        sm, sm.unused_file_name(f"{_tname}_career"))
            except Exception as e:
                # Was print-only: the career opened unsaved and
                # vanished on next launch with no explanation.
                _pack_save_err = log_and_friendly(
                    e, "Your career started, but its first save "
                    "failed", "setup/pack-initial-save")
                modal.warning(
                    self, "Universe Packs",
                    _pack_save_err + "\n\nSave manually from the "
                    "Save screen before you quit, or this career "
                    "won't be there next launch.")
        except Exception as e:
            modal.warning(self, "Universe Packs", log_and_friendly(
                e, "Couldn't start a career in this pack",
                "setup/pack-career"))
            return
        finally:
            try:
                self._progress.stop()
            except Exception:
                pass
        self.main_window.refresh()
        self.main_window.show_screen("hub")

    def _collect_config(self):
        # PD-02: Start must honour the persisted option choices even
        # if a widget was reset by a path that bypassed toggled
        # (blockSignals setChecked, preset, screen rebuild).
        self._apply_option_state()
        leagues = self._league_pills.selected() or ["NHL"]
        sim_detail = {}
        for lg in leagues:
            combo = self._sim_detail_combos.get(lg)
            sim_detail[lg] = (combo.currentData()
                              if combo else _SIM_DEFAULTS.get(lg, "quick"))
        team = self._team_combo.currentData()
        gm = self._gm_profile_dict()
        return {
            "team": team,
            "gm_name": gm["name"],
            "gm_profile": gm,
            "database_size": (self._db_pills.selected() or "default"),
            "leagues": leagues,
            "sim_detail": sim_detail,
            "fog_of_war": self._opt_fog.isChecked(),
            "fantasy_draft": self._opt_fantasy.isChecked(),
            "gm_difficulty": self._gm_difficulty.currentData(),
            "salary_cap": self._opt_cap.isChecked(),
            "injuries": self._opt_inj.isChecked(),
            "morale_system": self._opt_morale.isChecked(),
            "start_date": (self._date_pills.selected()
                           or "September 1, 2026"),
            "season_length": "Default (84 Games)",
            "difficulty": (self._diff_pills.selected() or "Amateur"),
            "trade_difficulty": self._opt_trade_diff.currentText(),
            "cpu_gm_intelligence": "Medium (Balanced)",
            "international_players": True,
            "start_without_cap_penalties": self._opt_no_pen.isChecked(),
            "realistic_progression": True,
            "show_composite_ratings": False,
            "playoff_format": (self._playoff_pills.selected() or "divisional"),
            "user_league": self._league_picker.currentText() or "NHL",
            "scoring_rate": (self._scoring_slider.rate()
                             if getattr(self, "_scoring_slider", None)
                             else 1.0),
        }

    def _build_engine_settings(self, cfg):
        """Translate the wizard config into apply_startup_settings keys,
        mirroring web_ui/bridge._do_setup_new_game."""
        _size_map = {"small": "Small", "default": "Default",
                     "medium": "Medium", "large": "Large"}
        db_size = _size_map.get(str(cfg["database_size"]).lower(), "Default")
        settings = {
            "database_size": db_size,
            "fantasy_draft": bool(cfg["fantasy_draft"]),
            "gm_difficulty": str(cfg.get("gm_difficulty", "Normal") or "Normal"),
            "user_team": cfg["team"],
            "user_league": cfg["user_league"],
            "gm_name": cfg["gm_name"],
            "fog_of_war": bool(cfg["fog_of_war"]),
            "sim_detail": dict(cfg["sim_detail"]),
            "playoff_format": cfg["playoff_format"],
            "start_date": cfg["start_date"],
            "season_length": cfg["season_length"],
            "difficulty": cfg["difficulty"],
            "trade_difficulty": cfg["trade_difficulty"],
            "cpu_gm_intelligence": cfg["cpu_gm_intelligence"],
            "salary_cap": bool(cfg["salary_cap"]),
            "injuries": bool(cfg["injuries"]),
            "injuries_enabled": bool(cfg["injuries"]),
            "morale_system": bool(cfg["morale_system"]),
            "international_players": bool(cfg["international_players"]),
            "start_without_cap_penalties": bool(cfg["start_without_cap_penalties"]),
            "realistic_progression": bool(cfg["realistic_progression"]),
            "show_composite_ratings": False,
            "scoring_rate": float(cfg.get("scoring_rate", 1.0) or 1.0),
        }
        # League selection -> DatabaseConfig (web parity via new_game_config;
        # pass4 lane D: logic extracted from the Tk wizard module).
        try:
            _ngs = importlib.import_module("new_game_config")
            wiz = _ngs.make_config(
                mode="custom",
                database_size=str(cfg["database_size"]).lower(),
                leagues=list(cfg["leagues"]),
                sim_detail=dict(cfg["sim_detail"]),
                fog_of_war=bool(cfg["fog_of_war"]),
                gm_name=cfg["gm_name"],
                user_league=cfg["user_league"],
                user_team=cfg["team"],
                playoff_format=cfg["playoff_format"],
            )
            settings["database_config"] = _ngs.build_database_config(wiz)
            # validated values back into the settings
            settings["user_team"] = wiz["user_team"]
            settings["user_league"] = wiz["user_league"]
        except Exception as e:
            print(f"[setup] database_config build skipped: {e}")
        # GM profile object (web parity)
        try:
            from game_classes import GMProfile
            gp = cfg["gm_profile"]
            settings["gm_profile"] = GMProfile(
                name=gp.get("name") or cfg["gm_name"],
                age=int(gp.get("age") or 35),
                former_player=(gp.get("background") == "Former Player"),
                coaching_experience=(gp.get("background") == "Former Coach"),
                management_style=gp.get("management_style") or "Balanced",
            )
        except Exception:
            pass
        return settings

    # -- new-career flows --------------------------------------------------
    def _update_start_state(self, *args):
        has_team = bool(self._team_combo.currentData())
        teams_loaded = self._team_combo.count() > 0
        self._start_btn.setEnabled(has_team)
        self._quick_btn.setEnabled(teams_loaded)
        self._hint.setText(
            "Ready — Start Career, or tweak GM/Advanced first (optional)."
            if has_team else
            "Pick a team on the Choose Team tab — everything else has "
            "sensible defaults. Or hit Quick Start.")

    def _quick_start(self):
        """Randomize GM profile and team, defaults, straight in (HTML parity)."""
        self._random_gm_profile()
        self._random_team()
        cfg = self._collect_config()
        # HTML basicConfig: default database, NHL+AHL, standard options
        cfg.update({
            "database_size": "default",
            "leagues": ["NHL", "AHL"],
            "sim_detail": {"NHL": "full", "AHL": "quick"},
            "fog_of_war": True,
            "fantasy_draft": False,
            "salary_cap": True,
            "injuries": True,
            "morale_system": True,
            "start_date": "September 1, 2026",
            "season_length": "Default (84 Games)",
            "difficulty": "Amateur",
            "trade_difficulty": "Realistic",
            "cpu_gm_intelligence": "Medium (Balanced)",
            "international_players": True,
            "start_without_cap_penalties": False,
            "realistic_progression": True,
            "show_composite_ratings": False,
            "playoff_format": "divisional",
        })
        # sync the visible pills to the quick-start config
        try:
            self._db_pills.set_selected(["default"])
            self._league_pills.set_selected(["NHL", "AHL"])
            self._rebuild_sim_detail()
            self._date_pills.set_selected(["September 1, 2026"])
            self._diff_pills.set_selected(["Amateur"])
            self._playoff_pills.set_selected(["divisional"])
            self._opt_fog.setChecked(True)
            self._opt_fantasy.setChecked(False)
            self._opt_cap.setChecked(True)
            self._opt_inj.setChecked(True)
            self._opt_morale.setChecked(True)
            self._opt_no_pen.setChecked(False)
            self._opt_trade_diff.setCurrentText("Realistic")
        except Exception:
            pass
        if not self._do_new_career(cfg):
            return
        self.main_window.refresh()
        self.main_window.show_screen("hub")

    def _start_career(self):
        """Start a new career with the wizard's options."""
        if not self._team_combo.currentData():
            modal.warning(self, "New Career", "Please select a team.")
            return
        if not self._do_new_career():
            return
        self.main_window.refresh()
        self.main_window.show_screen("hub")

    def _do_new_career(self, cfg=None):
        """Full new-game flow. Returns True on success.

        Mirrors web _do_setup_new_game: apply_startup_settings (database
        generation with the wizard's options) -> set_user_team ->
        setup_new_game (DB manager, media, schedule, camp).
        """
        cfg = cfg or self._collect_config()
        team = cfg.get("team")
        if not team:
            modal.warning(self, "New Career", "Please select a team.")
            return False
        settings = self._build_engine_settings(cfg)

        # Pass11 defect 3: no modal QProgressDialog here -- the
        # CareerProgressOverlay below is the single progress
        # surface (incl. its Cancel button).
        _install_qt_progress_shim()
        _install_overlay(getattr(self, "_progress", None))
        try:
            self._progress.start(team_name=team)
            self._progress.set_progress(
                None, "Generating league database",
                f"{cfg.get('team')} \u00b7 {cfg.get('database_size')} "
                f"database \u00b7 {', '.join(cfg.get('leagues') or [])}")
            QApplication.processEvents()
            self.game.apply_startup_settings(settings)
            if getattr(self._progress, "cancelled", False):
                return False
            # Wire the wizard's gameplay options into the engine.
            # apply_startup_settings only consumes database/fog/sim
            # detail/scoring; difficulty, trade difficulty, salary
            # cap, injuries and morale live in
            # apply_all_game_settings, which the wizard never called
            # -- those controls were dead. Translate label vocabularies
            # (wizard "Professional"/"Nearly Impossible" vs engine
            # "Veteran"/"Very Hard").
            try:
                _diff_map = {"Rookie": "Rookie", "Amateur": "Normal",
                             "Professional": "Veteran",
                             "Realistic": "Veteran",  # legacy configs
                             "Hall of Fame": "Legend"}
                _trade_map = {"Very Easy": "Easy", "Easy": "Easy",
                              "Realistic": "Realistic", "Hard": "Hard",
                              "Nearly Impossible": "Very Hard"}
                self.game.apply_all_game_settings({
                    "selected_team": settings.get("user_team") or team,
                    "difficulty": _diff_map.get(
                        cfg.get("difficulty"), "Normal"),
                    "season_length": cfg.get("season_length"),
                    "salary_cap": bool(cfg.get("salary_cap", True)),
                    "injuries_enabled": bool(cfg.get("injuries", True)),
                    "morale_system": bool(cfg.get("morale_system", True)),
                    "trade_difficulty": _trade_map.get(
                        cfg.get("trade_difficulty"), "Realistic"),
                    "show_composite_ratings": False,
                })
            except Exception as e:
                # Was print-only: difficulty/cap/injury choices
                # silently didn't apply.
                self._settings_apply_err = log_and_friendly(
                    e, "Some of your setup choices couldn't be "
                    "applied", "setup/apply-settings")
            self._progress.set_progress(None, "Setting up your team",
                                        str(team))
            QApplication.processEvents()
            self.game.set_user_team(settings.get("user_team") or team)
            # stash the GM profile for MP display + career screens
            try:
                self.game.gm_profile = dict(cfg.get("gm_profile") or {})
                self.game.gm_name = cfg.get("gm_name") or "General Manager"
            except Exception:
                pass
            self._progress.set_progress(None, "Starting game",
                                        "Schedule, camp and media")
            QApplication.processEvents()
            self.game.setup_new_game()
            # Onboarding: dress the club immediately -- a new GM must
            # not land on four empty lines (blind-lane quit point).
            # No-op if the engine already set a lineup.
            try:
                from roster_limits import ensure_all_teams_lines
                ensure_all_teams_lines(
                    getattr(getattr(self.game, "league", None),
                            "teams", None) or
                    [getattr(self.game, "user_team", None)],
                    user_team=getattr(self.game, "user_team", None))
            except Exception as e:
                print(f"[setup] auto-populate lines failed: {e}")
            # Season start date: NEVER teleport current_date (that
            # left a month of unplayed fixtures in the past). Sim
            # real days caretaker-style to the chosen start; on a
            # blocker FF stops and names it, landing on rep date.
            self._ff_report = None
            try:
                import new_game_config as _ngs_ff

                def _ff_progress(done, total, cur):
                    self._progress.set_progress(
                        int(100 * done / max(1, total)),
                        "Simulating to start date",
                        f"day {done}/{total} ({cur})")
                    QApplication.processEvents()

                QApplication.processEvents()
                self._ff_report = _ngs_ff.fast_forward_to_start_date(
                    self.game, cfg.get("start_date"),
                    progress=_ff_progress)
            except Exception as e:
                print(f"[setup] start-date fast-forward failed: {e}")
                self._ff_report = {"reached": False,
                                   "blockers": [f"sim_error:{e}"],
                                   "date": str(getattr(
                                       self.game, "current_date", ""))}
            # Lane J persist: a career that was played but never
            # explicitly saved used to vanish ("No saves found" next
            # launch). Save the fresh career now, named and findable.
            try:
                self._progress.set_progress(
                    None, "Saving your career",
                    "So Load Game always finds this career")
                sm = getattr(self.game, "save_manager", None)
                if sm is not None and getattr(self.game, "user_team", None):
                    _tname = self.game.user_team.team_name.replace(" ", "_")
                    _fname = sm.unused_file_name(f"{_tname}_career")
                    if _save_off_ui_thread(sm, _fname):
                        print(f"[setup] initial career save: {_fname}")
                    else:
                        self._initial_save_err = clean_engine_message(
                            getattr(sm, "_last_save_error", ""),
                            "Your career started, but its first "
                            "save failed") or (
                            "Your career started, but its first "
                            "save failed. Save manually from the "
                            "Save screen before you quit.")
            except Exception as e:
                self._initial_save_err = log_and_friendly(
                    e, "Your career started, but its first save "
                    "failed", "setup/initial-save")
        except Exception as e:
            try:
                self._progress.stop()
            except Exception:
                pass
            if getattr(self._progress, "cancelled", False):
                modal.information(
                    self, "New Career",
                    "Career creation cancelled. Nothing was saved.")
            else:
                modal.warning(self, "New Career", log_and_friendly(
                    e, "Couldn't start your career",
                    "setup/new-career"))
            return False
        finally:
            _install_overlay(None)
            _remove_qt_progress_shim()
            try:
                self._progress.stop()
            except Exception:
                pass
        # sanity: the team must exist after generation
        if getattr(self.game, "user_team", None) is None:
            modal.warning(
                self, "New Career",
                "The selected team was not found after league generation.")
            return False
        for _attr, _title in (("_settings_apply_err", "New Career"),
                              ("_initial_save_err", "New Career")):
            _msg = getattr(self, _attr, "")
            if _msg:
                setattr(self, _attr, "")
                modal.warning(self, _title, _msg)
        _rep = getattr(self, "_ff_report", None) or {}
        if _rep and not _rep.get("reached"):
            modal.warning(
                self, "New Career",
                "Could not simulate all the way to "
                f"{cfg.get('start_date')}. Starting on "
                f"{_rep.get('date') or self.game.current_date} "
                "instead. Blockers: "
                + (", ".join(str(b) for b in _rep.get("blockers") or [])
                   or "unknown"))
        return True

    def resizeEvent(self, event):
        super().resizeEvent(event)
        try:
            self._progress.setGeometry(self.rect())
        except Exception:
            pass

    # -- option state persistence -------------------------------------------
    # Chris playtest: fantasy-draft checkbox unchecked itself on tab
    # switch. The widget was the only holder of the choice, so any
    # rebuild/recreate/refresh path that reset it lost the pick.
    # Persist option checkboxes in a dict on the main window (survives
    # tab switches, refresh, and SetupScreen recreation), sync on
    # every toggle (presets/quick-start setChecked included), and
    # re-apply on tab change.
    _OPTION_ATTRS = ("_opt_fog", "_opt_fantasy", "_opt_cap", "_opt_inj", "_opt_assistant",
                     "_opt_morale", "_opt_no_pen")

    def _option_state(self):
        mw = self.main_window
        state = getattr(mw, "_setup_option_state", None)
        if state is None:
            state = {}
            try:
                mw._setup_option_state = state
            except Exception:
                state = getattr(self, "_local_option_state", None)
                if state is None:
                    state = self._local_option_state = {}
        return state

    def _init_option_state(self):
        state = self._option_state()
        for attr in self._OPTION_ATTRS:
            cb = getattr(self, attr, None)
            if cb is None:
                continue
            if attr in state:
                cb.setChecked(bool(state[attr]))
            else:
                state[attr] = cb.isChecked()
            cb.toggled.connect(
                lambda checked, a=attr: self._option_state().__setitem__(
                    a, bool(checked)))
            cb.toggled.connect(lambda *_: self._refresh_options_summary())
        self._tabs.currentChanged.connect(
            lambda _i: self._apply_option_state())
        self._refresh_options_summary()

    def _refresh_options_summary(self):
        lbl = getattr(self, "_options_summary", None)
        if lbl is None:
            return
        def _on(attr):
            cb = getattr(self, attr, None)
            return "ON" if cb is not None and cb.isChecked() else "OFF"
        lbl.setText(
            "Current options — Fantasy draft: %s · Salary cap: %s · "
            "Fog of war: %s · Injuries: %s · Morale: %s"
            % (_on("_opt_fantasy"), _on("_opt_cap"), _on("_opt_fog"),
               _on("_opt_inj"), _on("_opt_morale")))

    def _apply_option_state(self):
        state = self._option_state()
        for attr in self._OPTION_ATTRS:
            cb = getattr(self, attr, None)
            if cb is not None and attr in state:
                if cb.isChecked() != bool(state[attr]):
                    cb.setChecked(bool(state[attr]))

    # -- refresh -----------------------------------------------------------
    def refresh(self):
        """Populate team list and saves."""
        self._populate_teams()
        self._refresh_save_list()
        self._update_start_state()
        self._update_gm_preview()
