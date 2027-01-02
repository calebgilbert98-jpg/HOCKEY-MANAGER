"""Season Flow: automated season progression (native Qt port).

Ports season_flow_ui.py (SeasonFlowControlPanel, AutomationSettingsView,
MilestoneNotificationView) to PySide6. Calls the real
``automated_season_flow.AutomatedSeasonFlow`` engine directly -- no Flask,
no HTTP.

Native differences from the tkinter original (all deliberate):
  - The engine's ``_automation_loop`` uses tkinter ``after()``, which does
    not exist under Qt. The loop is driven here by a ``QTimer`` that calls
    the engine's ``should_auto_advance()`` / milestone APIs directly.
    ``AutomatedSeasonFlow.start_automation()`` is never called (it would
    crash on ``game_manager.after``).
  - OBS-2 root-cause fix: ``simulate_day()`` NEVER runs on the Qt UI
    thread here. The automation loop and the quick-advance actions run the
    sim on a worker thread and marshal completion back to the UI thread
    (mirroring ``run_threaded`` from ``native_ui.dialogs.sim_progress``,
    the same pattern ``MainWindow.on_continue`` uses). The automation
    loop shows the non-modal ``DaySimLoadingOverlay`` so the app stays
    usable between days; quick advances use the cancelable
    ``run_threaded`` progress dialog with per-day progress.
  - Worker-thread ``_ui_notify`` guard (``_install_worker_notify_guard``):
    ``MainWindow`` rebinds ``game._ui_notify`` to a dispatcher whose
    worker-thread path deadlocks (``QTimer.singleShot`` from a non-Qt
    thread never fires). While a season-flow worker sims, notifies from
    that thread are answered with the native headless defaults instead
    of blocking; the original is restored afterwards. The main_window
    marshal itself is owned by whoever owns that file.
  - The engine's ``_show_milestone_notification`` imports tkinter's
    messagebox. Critical milestones are surfaced here with a native
    ``QDialog`` instead.
  - The auto loop respects native blockers: if ``get_continue_state()``
    reports blockers, automation stops and the blocker dialog opens
    instead of simming past decisions the user must make.
  - The single ``AutomatedSeasonFlow`` instance is cached on the main
    window so mode/speed/settings survive screen navigation.

Engine functions used (all real):
  - automated_season_flow.AutomatedSeasonFlow, AutoAdvanceMode,
    SeasonPhase, format_days_until_milestone
  - automation.update_season_phase(), get_next_milestone(),
    should_auto_advance(), _get_upcoming_user_games(),
    _check_milestone_triggers() is replicated natively (see above)
  - game.get_continue_state(), game.simulate_day(),
    game.add_news(), main_window.show_blockers()
"""

from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QFrame,
    QGridLayout, QGroupBox, QHBoxLayout, QLabel, QListWidget,
    QPushButton, QCheckBox, QScrollArea, QSlider, QVBoxLayout, QWidget,
)
from PySide6.QtCore import QEvent, QObject, Qt, QTimer

import queue
import threading

from .base import BaseScreen, clear_layout, team_icon
from native_ui.safe import safe_call

# ---------------------------------------------------------------------------
# Bulk-advance core (P0, 2026-12-24)
# ---------------------------------------------------------------------------
import contextlib as _contextlib
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_text


@_contextlib.contextmanager
def bulk_simming(game):
    """Set ``game._bulk_simming`` for the duration, restoring the prior
    value afterwards.

    The old code read ``getattr(game, "_bulk_simming", None)`` and only
    set the flag ``if _bulk is not None`` -- but GameManager never
    initializes the attribute (only the Tk GUI did), so bulk advance
    NEVER set it and every bulk-gated sim path (career prompts, pressers,
    auto-resolve) behaved as manual play. Set unconditionally.
    """
    prev = getattr(game, "_bulk_simming", False)
    try:
        game._bulk_simming = True
    except Exception:
        pass
    try:
        yield
    finally:
        try:
            game._bulk_simming = prev
        except Exception:
            pass


def _maybe_prompt_wrapped(screen):
    """Beta13 lane C: Season Wrapped prompt on EVERY advance path.

    The prompt used to hang only off MainWindow._refresh_after_continue
    (single Continue), so Skip Week/Month and automation crossing the
    season-end rollover archived the season silently and the player
    was never offered their Wrapped. Guarded, once per season (the
    seen flag lives in season_wrapped), non-modal."""
    try:
        mw = getattr(screen, "main_window", None)
        if mw is None:
            return
        from native_ui.screens.season_wrapped import (
            maybe_prompt_season_wrapped)
        maybe_prompt_season_wrapped(mw)
    except Exception as e:
        print(f"[season_flow] wrapped prompt failed: {e}")


def run_bulk_advance(game, days, cancel_event=None, progress=None,
                     stop_on=None):
    """Advance up to ``days`` days in bulk mode. Returns
    ``(days_done, blockers_or_None)``.

    Stops BEFORE simming a day when ``get_continue_state()`` reports
    blockers -- Skip Week/Month used to check only once up front and
    then sim straight past blockers that arose mid-run (season meeting,
    dress minimum, cap...). The caller surfaces the blockers.

    ``stop_on(date)`` is asked about every new day; True ends the run there.
    """
    # Beta13 lane C (live drive): count CALENDAR days, not
    # simulate_day() calls. On trade-deadline day each call is a
    # 30-minute clock tick that holds the date, so Skip Month
    # Mar 1 -> Mar 20 (19 calendar days for 30 calls). Loop until
    # the date has advanced `days`, capped so a date that never
    # moves cannot spin forever.
    start = getattr(game, "current_date", None)
    done = 0
    with bulk_simming(game):
        for _i in range(days + 40):
            if done >= days:
                break
            if cancel_event is not None and cancel_event.is_set():
                break
            try:
                _label, blockers = game.get_continue_state()
            except Exception:
                blockers = []
            if blockers:
                return done, blockers
            day = getattr(game, "current_date", None)
            game.simulate_day()
            now = getattr(game, "current_date", None)
            if start is not None and now is not None:
                try:
                    done = max(done, (now - start).days)
                except Exception:
                    done += 1
            else:
                done += 1
            if progress is not None:
                progress(min(1.0, done / days) if days else 1.0,
                         f"Day {min(done, days)} of {days}\u2026")
            if stop_on is not None and now != day and stop_on(now):
                break
    return min(done, days), None


class _SimLock(QObject):
    """While a day is being simulated off the UI thread, clicks and keys do
    nothing: a trade made then would change the league under the sim. The
    overlay's Stop button and Escape still work."""

    _BLOCKED = {QEvent.MouseButtonPress, QEvent.MouseButtonRelease,
                QEvent.MouseButtonDblClick, QEvent.KeyPress, QEvent.Wheel,
                QEvent.Shortcut, QEvent.ContextMenu, QEvent.Drop,
                QEvent.Close}

    def __init__(self, free=None):
        super().__init__()
        self._free = free

    def eventFilter(self, target, event):
        kind = event.type()
        if kind not in self._BLOCKED:
            return False
        if kind == QEvent.KeyPress and event.key() == Qt.Key_Escape:
            return False
        free = self._free
        if free is not None and isinstance(target, QWidget) \
                and (target is free or free.isAncestorOf(target)):
            return False
        # The window system hands input to the window before the widget.
        if free is not None and not isinstance(target, QWidget) \
                and target is free.windowHandle():
            return False
        event.ignore()          # or a refused window close still counts
        return True

    def hold(self):
        QApplication.instance().installEventFilter(self)

    def release(self):
        QApplication.instance().removeEventFilter(self)


def _is_client(game):
    gm = getattr(game, "game_manager", None) or game
    return getattr(gm, "mp_client", None) is not None


# The engine module is stdlib-only at import time (datetime/enum/dataclass),
# so this top-level import is bundling-safe. Its tkinter usage is confined
# to function bodies we never call (see module docstring).
try:
    from automated_season_flow import (
        AutomatedSeasonFlow,
        AutoAdvanceMode,
        SeasonPhase,
        format_days_until_milestone,
    )
    _ENGINE_OK = True
    _ENGINE_ERR = ""
except Exception as e:  # pragma: no cover - defensive
    AutomatedSeasonFlow = None
    AutoAdvanceMode = None
    SeasonPhase = None
    format_days_until_milestone = None
    _ENGINE_OK = False
    _ENGINE_ERR = str(e)


# Phase -> native screen name for the milestone dialog's "open" button.

_PHASE_SCREENS = {
    "Trade Deadline Period": "deadline",
    "Playoffs": "playoffs",
    "Playoff Push": "playoffs",
    "Entry Draft": "draft_central",
    "Draft Lottery": "draft_central",
    "Free Agency": "free_agents",
    "Pre-Season": "schedule",
    "Regular Season": "schedule",
    "Off-Season": "schedule",
}

_PHASE_ICONS = {
    "Trade Deadline Period": "\u23f0",
    "Playoffs": "\U0001f3d2",
    "Entry Draft": "\U0001f4cb",
    "Free Agency": "\U0001f4b0",
}


def _install_worker_notify_guard(game):
    """Make ``game._ui_notify`` safe to call from a sim worker thread.

    WHY (root cause, cross-file): ``MainWindow.__init__`` rebinds
    ``game._ui_notify`` to its dispatcher, whose worker-thread path
    (``QTimer.singleShot(0, ...)`` from a non-Qt thread, then
    ``threading.Event.wait()``) never fires -- a worker-thread
    ``simulate_day()`` deadlocks on the first ``_set_continue_feedback``
    instead of simming. Until that marshal is fixed in main_window.py,
    this guard answers worker-thread notifies with the native headless
    defaults instead of blocking forever.

    Worker-thread answers mirror the native UI-thread behavior:
      - "continue_feedback" -> None (our progress UI covers feedback)
      - "game_day_bundle"   -> False (== MainWindow._notify_game_day_bundle)
      - "ask_game_mode"     -> "quick" (background advance: quick-sim,
        never open the viewer/modal off-thread)
      - "ask_playoffs_mode" -> False (non-interactive)
      - everything else      -> None (fire-and-forget kinds)

    Calls made on the UI thread still delegate to the original. The
    guard is nesting-safe via a depth counter; the returned ``restore``
    callable must be called exactly once per install (use try/finally).
    """
    depth = getattr(game, "_sf_notify_guard_depth", 0)
    if depth == 0:
        original = game._ui_notify
        ui_thread = threading.current_thread()

        def _guard(kind, *args, **kwargs):
            if threading.current_thread() is ui_thread:
                return original(kind, *args, **kwargs)
            if kind == "game_day_bundle":
                return False
            if kind == "ask_game_mode":
                return "quick"
            if kind == "ask_playoffs_mode":
                return False
            return None

        game._ui_notify = _guard
        game._sf_notify_guard_original = original
    game._sf_notify_guard_depth = depth + 1

    def _restore():
        left = getattr(game, "_sf_notify_guard_depth", 1) - 1
        game._sf_notify_guard_depth = max(left, 0)
        if left <= 0:
            try:
                game._ui_notify = game._sf_notify_guard_original
            except Exception:
                pass
            try:
                del game._sf_notify_guard_original
            except Exception:
                pass

    return _restore


class MilestoneDialog(QDialog):
    """Native milestone notification (ports MilestoneNotificationView)."""

    def __init__(self, parent, milestone, main_window):
        super().__init__(parent)
        self._milestone = milestone
        self._main_window = main_window
        phase_value = safe_call(
            lambda: milestone.phase.value, "",
            context="season_flow:milestone:phase")
        self.setWindowTitle(f"Milestone: {milestone.name}")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        icon = QLabel(_PHASE_ICONS.get(phase_value, "\U0001f3af"))
        icon.setAlignment(Qt.AlignCenter)
        style_text(icon, None, 40)
        layout.addWidget(icon)

        title = QLabel(milestone.name)
        title.setObjectName("dialog-title")
        title.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)

        date_lbl = QLabel(safe_call(
            lambda: milestone.date.strftime("%B %d, %Y"), "",
            context="season_flow:milestone:date"))
        date_lbl.setAlignment(Qt.AlignCenter)
        style_text(date_lbl, "muted", 13)
        layout.addWidget(date_lbl)

        desc = QLabel(milestone.description or "")
        desc.setWordWrap(True)
        desc.setAlignment(Qt.AlignCenter)
        layout.addWidget(desc)

        phase_row = QLabel(f"Season phase: {phase_value}")
        phase_row.setAlignment(Qt.AlignCenter)
        style_text(phase_row, "muted")
        layout.addWidget(phase_row)

        btns = QDialogButtonBox(QDialogButtonBox.Ok)
        btns.button(QDialogButtonBox.Ok).setText("Continue")
        btns.accepted.connect(self.accept)
        if safe_call(lambda: milestone.is_critical, False,
                       context="season_flow:milestone:critical"):
            target = _PHASE_SCREENS.get(phase_value)
            if target:
                open_btn = QPushButton("Open Related Screen")
                open_btn.clicked.connect(
                    lambda: self._open_related(target))
                btns.addButton(open_btn, QDialogButtonBox.ActionRole)
        layout.addWidget(btns)

    def _open_related(self, screen_name):
        try:
            self.accept()
            self._main_window.show_screen(screen_name)
        except Exception as e:
            print(f"[season_flow] open related screen failed: {e}")


class AutomationSettingsDialog(QDialog):
    """Native automation settings (ports AutomationSettingsView)."""

    def __init__(self, parent, automation):
        super().__init__(parent)
        self._automation = automation
        self.setWindowTitle("Automation Settings")
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        # --- game simulation ---
        sim_box = QGroupBox("Game Simulation")
        sim_form = QFormLayout(sim_box)
        s = automation.settings
        self._sim_away = QCheckBox("Simulate away games automatically")
        self._sim_away.setChecked(bool(s.simulate_away_games))
        self._viewer_home = QCheckBox("Show game viewer for home games")
        self._viewer_home.setChecked(bool(s.show_game_viewer_for_home))
        self._viewer_away = QCheckBox("Show game viewer for away games")
        self._viewer_away.setChecked(bool(s.show_game_viewer_for_away))
        for cb in (self._sim_away, self._viewer_home, self._viewer_away):
            sim_form.addRow(cb)
        layout.addWidget(sim_box)

        # --- automation behavior ---
        beh_box = QGroupBox("Automation Behavior")
        beh_form = QFormLayout(beh_box)
        self._pause_milestones = QCheckBox("Pause at important milestones")
        self._pause_milestones.setChecked(bool(s.pause_at_milestones))
        self._pause_games = QCheckBox("Pause at user team games")
        self._pause_games.setChecked(bool(s.pause_at_user_games))
        self._skip_offseason = QCheckBox("Automatically skip off-season")
        self._skip_offseason.setChecked(bool(s.auto_skip_offseason))
        for cb in (self._pause_milestones, self._pause_games,
                   self._skip_offseason):
            beh_form.addRow(cb)
        layout.addWidget(beh_box)

        # --- upcoming milestones (read-only) ---
        ms_box = QGroupBox("Upcoming Milestones")
        ms_layout = QVBoxLayout(ms_box)
        self._ms_list = QListWidget()
        self._ms_list.setMaximumHeight(180)
        try:
            current = automation.game_manager.current_date
            upcoming = [m for m in automation.milestones
                        if m.date > current][:10]
            for m in upcoming:
                days = (m.date - current).days
                self._ms_list.addItem(
                    f"{m.date.strftime('%b %d')}  \u2014  {m.name}  "
                    f"({days} day{'s' if days != 1 else ''})")
        except Exception as e:
            self._ms_list.addItem(f"Could not load milestones: {e}")
        ms_layout.addWidget(self._ms_list)
        layout.addWidget(ms_box)

        btns = QDialogButtonBox(
            QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._save)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _save(self):
        try:
            s = self._automation.settings
            s.simulate_away_games = self._sim_away.isChecked()
            s.show_game_viewer_for_home = self._viewer_home.isChecked()
            s.show_game_viewer_for_away = self._viewer_away.isChecked()
            s.pause_at_milestones = self._pause_milestones.isChecked()
            s.pause_at_user_games = self._pause_games.isChecked()
            s.auto_skip_offseason = self._skip_offseason.isChecked()
        except Exception as e:
            print(f"[season_flow] save settings failed: {e}")
        self.accept()


class SeasonFlowScreen(BaseScreen):
    """Automated season progression control panel (native Qt port)."""
    title = "Season Flow"

    # QTimer tick drives one automation step; delay recomputed from speed.
    _MIN_DELAY_MS = 100

    def _build_body(self):
        # Worker-thread state (OBS-2): the day sim never runs on the UI
        # thread, so these guards live for the whole screen lifetime.
        self._sim_in_progress = False
        self._auto_overlay = None
        self._quick_btns = []
        self._running = False
        self._day_result_q = None
        self._day_restore_notify = None
        # FIX-1: _day_worker_in_flight tracks whether a real season-flow day
        # worker thread exists. The poll chain and the busy guard key off
        # this, not off _sim_in_progress, so _stop_automation() can clear
        # the busy latch without stranding an in-flight worker's result
        # or its notify-guard restore.
        self._day_worker_in_flight = False
        # FIX-D1(c): independent quick-advance state. run_threaded's _poll
        # returns early when its dialog is X-closed, so its on_done never
        # fires -- the worker reports to our own queue (finally) and the
        # _poll_quick_abandon watchdog reclaims the guard independently.
        self._quick_dlg = None
        self._quick_result_q = None
        self._quick_restore_notify = None
        self._quick_on_done_fired = False
        self._quick_cleaned = False
        # FIX-3: set by teardown_inflight_automation (the closeEvent path);
        # once True no widget/dialog work happens.
        self._closed = False

        if not _ENGINE_OK:
            err = QLabel(
                "Season automation is unavailable: "
                f"could not load automated_season_flow ({_ENGINE_ERR})")
            err.setWordWrap(True)
            self._layout.addWidget(err)
            self._layout.addStretch()
            self._automation = None
            return
        if self.game is None or safe_call(
                lambda: self.game.league, None,
                context="season_flow:build:league") is None:
            msg = QLabel("Start or load a career to use automated season flow.")
            style_text(msg, "muted", 14)
            msg.setAlignment(Qt.AlignCenter)
            self._layout.addWidget(msg)
            self._layout.addStretch()
            self._automation = None
            return

        self._automation = self._get_automation()

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 6, 0)
        lay.setSpacing(12)
        scroll.setWidget(body)
        self._layout.addWidget(scroll, 1)

        # ---- where the season is, and the next game ----
        top, tl = self._tile(QHBoxLayout)
        left = QVBoxLayout()
        left.setSpacing(2)
        self._today_lbl = self._text("", "text_strong", 24, 700)
        self._phase_lbl = self._text("", "accent", 14, 700)
        self._milestone_lbl = self._text("", "text_soft", 13)
        for w in (self._today_lbl, self._phase_lbl, self._milestone_lbl):
            left.addWidget(w)
        tl.addLayout(left, 1)
        self._next_row = QHBoxLayout()
        self._next_row.setSpacing(10)
        tl.addLayout(self._next_row)
        lay.addWidget(top)

        # ---- jump ahead ----
        jump, jl = self._tile()
        jl.addWidget(self._text("Jump ahead", "text_strong", 15, 700))
        quick_row = QHBoxLayout()
        for label, handler in (
            ("Next game", self._advance_to_next_game),
            ("One week", lambda: self._advance_days(7)),
            ("One month", lambda: self._advance_days(30)),
            ("Next big date", self._advance_to_milestone),
        ):
            btn = QPushButton(label)
            btn.setMinimumHeight(38)
            btn.clicked.connect(handler)
            self._quick_btns.append(btn)
            quick_row.addWidget(btn, 1)
        self._sim_to_date_btn = QPushButton("Pick a date\u2026")
        self._sim_to_date_btn.setObjectName("primary-btn")
        self._sim_to_date_btn.setMinimumHeight(38)
        self._sim_to_date_btn.setToolTip(
            "Choose whether it stops to ask you, or your assistant GM "
            "makes the calls and lists them at the end")
        self._sim_to_date_btn.clicked.connect(
            lambda _=False: self._open_sim_to_date())
        quick_row.addWidget(self._sim_to_date_btn, 1)
        self._resume_sim_btn = QPushButton("Resume Sim \u2192")
        self._resume_sim_btn.setVisible(False)
        self._resume_sim_btn.clicked.connect(self._resume_sim_to_date)
        quick_row.addWidget(self._resume_sim_btn, 1)
        jl.addLayout(quick_row)
        lay.addWidget(jump)

        # ---- the year as a road ----
        road, rl = self._tile()
        rl.addWidget(self._text("The year ahead", "text_strong", 15, 700))
        rl.addWidget(self._text(
            "Click a date to play through to it.", "muted", 12))
        self._road = QGridLayout()
        self._road.setSpacing(8)
        for c in range(4):
            self._road.setColumnStretch(c, 1)
        rl.addLayout(self._road)
        lay.addWidget(road)

        # ---- let it run ----
        auto_box, al = self._tile()
        al.addWidget(self._text("Let it run", "text_strong", 15, 700))
        row = QHBoxLayout()
        self._mode_combo = QComboBox()
        self._modes = list(AutoAdvanceMode)
        for m in self._modes:
            self._mode_combo.addItem(m.value)
        self._mode_combo.setCurrentText(
            self._automation.settings.mode.value)
        self._mode_combo.currentIndexChanged.connect(self._on_mode_change)
        row.addWidget(self._mode_combo)
        row.addWidget(QLabel("Speed"))
        self._speed_slider = QSlider(Qt.Horizontal)
        self._speed_slider.setRange(1, 100)  # 0.1x .. 10.0x
        self._speed_slider.setValue(
            max(1, min(100, int(self._automation.settings.days_per_second * 10))))
        self._speed_slider.valueChanged.connect(self._on_speed_change)
        row.addWidget(self._speed_slider, 1)
        self._speed_lbl = QLabel()
        self._update_speed_label()
        row.addWidget(self._speed_lbl)
        self._start_btn = QPushButton("Start")
        self._start_btn.clicked.connect(self._start_automation)
        self._stop_btn = QPushButton("Stop")
        self._stop_btn.clicked.connect(lambda _=False: self._stop_automation())
        self._settings_btn = QPushButton("Settings")
        self._settings_btn.clicked.connect(self._open_settings)
        for b in (self._start_btn, self._stop_btn, self._settings_btn):
            row.addWidget(b)
        al.addLayout(row)
        self._auto_status_lbl = self._text("", "muted", 12)
        self._auto_status_lbl.setWordWrap(True)
        al.addWidget(self._auto_status_lbl)
        lay.addWidget(auto_box)
        lay.addStretch()

        # ---- automation timer (schedules days; the sim itself runs on a
        # worker thread -- see _automation_tick) ----
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._automation_tick)
        self.refresh()

    @staticmethod
    def _tile(layout=QVBoxLayout):
        box = QFrame()
        box.setObjectName("tile")
        lay = layout(box)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(8)
        return box, lay

    @staticmethod
    def _text(text, tone, px, weight=400):
        lab = QLabel(text)
        style_text(lab, tone, px, weight)
        return lab

    def _paint_next_game(self, today):
        """The next opponent, with the badge and where they stand."""
        clear_layout(self._next_row)
        soon = safe_call(lambda: self._automation._get_upcoming_user_games(30),
                         [], context="season_flow/next_game") or []
        if not soon:
            return
        g = soon[0]
        day = g.get("date") if isinstance(g, dict) else g[0]
        home, away = ((g.get("home_team"), g.get("away_team")) if isinstance(g, dict)
                      else g[1:3])
        mine = getattr(getattr(self.game, "user_team", None),
                       "team_name", "")
        names = [getattr(t, "team_name", t) for t in (home, away)]
        other = names[1] if names[0] == mine else names[0]
        words = QVBoxLayout()
        words.setSpacing(2)
        gap = (day - today).days
        when = ("Tomorrow" if gap == 1
                else f"{day:%A}, in {gap} days")
        row = (getattr(self.game.league, "standings", None) or {}).get(
            other) or {}
        words.addWidget(self._text(when, "muted", 12))
        words.addWidget(self._text(
            ("vs " if names[0] == mine else "at ") + str(other),
            "text_strong", 16, 700))
        if row:
            words.addWidget(self._text(
                f"{row.get('W', 0)}-{row.get('L', 0)}-{row.get('OTL', 0)}",
                "text_soft", 12))
        badge = QLabel()
        icon = team_icon(other, 56)
        if icon is not None:
            badge.setPixmap(icon.pixmap(56, 56))
        self._next_row.addWidget(badge)
        self._next_row.addLayout(words)

    def _paint_road(self, today, busy):
        """Every big date, the past ones dimmed and the next one lit."""
        clear_layout(self._road)
        nxt = self._automation.get_next_milestone()
        for i, m in enumerate(self._automation.milestones):
            gap = (m.date - today).days
            card = QPushButton()
            card.setObjectName("road-stop")
            lay = QVBoxLayout(card)
            lay.setContentsMargins(12, 8, 12, 8)
            lay.setSpacing(1)
            past, now = gap < 0, m is nxt
            lay.addWidget(self._text(
                f"{m.date:%b} {m.date.day}",
                "accent" if now else "muted", 12, 700))
            lay.addWidget(self._text(
                m.name, "muted" if past else "text_strong", 14,
                400 if past else 700))
            lay.addWidget(self._text(
                "Done" if past else "Today" if not gap else
                f"{gap} day{'s' if gap != 1 else ''} away",
                "muted" if past else "text_soft", 12))
            for lab in card.findChildren(QLabel):
                lab.setAttribute(Qt.WA_TransparentForMouseEvents)
            card.setMinimumHeight(70)
            card.setToolTip(m.description)
            card.setEnabled(gap > 0 and not busy)
            edge = TOKENS["accent"] if now else TOKENS["border"]
            card.setStyleSheet(
                "QPushButton#road-stop { text-align: left; border: 1px solid "
                f"{edge}; border-radius: 8px; background: "
                f"{TOKENS['surface_alt'] if now else 'transparent'}; }}"
                f"QPushButton#road-stop:hover {{ border-color: "
                f"{TOKENS['accent']}; }}")
            card.clicked.connect(
                lambda _=False, d=m.date: self._open_sim_to_date(d))
            self._road.addWidget(card, i // 4, i % 4)

    # ------------------------------------------------------------------
    # automation instance (cached on the main window for persistence)
    # ------------------------------------------------------------------
    def _get_automation(self):
        auto = getattr(self.main_window, "_season_flow_automation", None)
        if auto is None:
            try:
                auto = AutomatedSeasonFlow(self.game)
            except Exception as e:
                print(f"[season_flow] automation init failed: {e}")
                return None
            try:
                self.main_window._season_flow_automation = auto
            except Exception:
                pass
        auto.refresh_milestones()
        return auto

    # ------------------------------------------------------------------
    # display
    # ------------------------------------------------------------------
    def refresh(self):
        # Beta13 live drive: identity band (record/date) only
        # refreshed on showEvent, so staying on this screen through
        # Skip Month left "45-7-2 · 2030-03-01" up in July.
        try:
            self._refresh_identity()
        except Exception:
            pass
        if not getattr(self, "_automation", None):
            return
        try:
            # Pure read: visiting/refreshing this screen must not
            # mutate phase or fire phase-change hooks (beta7).
            phase = self._automation.display_phase()
            self._phase_lbl.setText(
                safe_call(lambda: phase.value, "Unknown",
                          context="season_flow:refresh:phase"))
            nxt = self._automation.get_next_milestone()
            if nxt and format_days_until_milestone:
                days_txt = format_days_until_milestone(
                    nxt, self.game.current_date)
                self._milestone_lbl.setText(f"{nxt.name}: {days_txt}")
            else:
                self._milestone_lbl.setText("No upcoming milestones")
            # OBS-2: while a worker sim is in flight (automation day or
            # quick advance), all sim-triggering controls stay disabled so
            # the user cannot stack overlapping workers. FIX-1: the worker
            # flag is authoritative -- the busy latch is cleared by
            # _stop_automation() even with a mid-day worker still in flight.
            busy = (bool(self._running)
                    or bool(getattr(self, "_sim_in_progress", False))
                    or bool(getattr(self, "_day_worker_in_flight", False))
                    or bool(getattr(self.main_window,
                                    "_sim_to_date_running", False)))
            today = self.game.current_date
            self._today_lbl.setText(f"{today:%A}, {today:%B} {today.day}")
            self._paint_next_game(today)
            self._paint_road(today, busy)
            self._start_btn.setEnabled(not busy)
            self._stop_btn.setEnabled(bool(self._running))
            self._stop_btn.setToolTip(
                "Stop automation" if self._running else
                "Automation is not running — Start it first")
            self._start_btn.setToolTip(
                "A simulation is already running" if busy else
                "Start automated day advance")
            lbl = getattr(self, "_auto_status_lbl", None)
            if lbl is not None:
                if self._running:
                    lbl.setText("Auto-advancing — press ESC or Stop to "
                                "cancel. Stops on blockers, game days "
                                "and new important email.")
                elif getattr(self, "_auto_stop_reason", ""):
                    lbl.setText("Stopped: " + self._auto_stop_reason)
                else:
                    lbl.setText("")
            self._mode_combo.setEnabled(not busy)
            self._settings_btn.setEnabled(not busy)
            for btn in getattr(self, "_quick_btns", []):
                btn.setEnabled(not busy)
            sim_btn = getattr(self, "_sim_to_date_btn", None)
            if sim_btn is not None:
                sim_btn.setEnabled(not busy)
            resume_btn = getattr(self, "_resume_sim_btn", None)
            if resume_btn is not None:
                pending = getattr(self.main_window,
                                  "_sim_to_date_pending", None)
                if pending:
                    resume_btn.setText(
                        "Resume Sim to "
                        f"{pending[0].strftime('%b %d, %Y')} →")
                    resume_btn.setVisible(True)
                    resume_btn.setEnabled(not busy)
                else:
                    resume_btn.setVisible(False)
        except Exception as e:
            print(f"[season_flow] refresh failed: {e}")

    def is_background_sim_running(self) -> bool:
        """True while a season-flow simulation is in flight.

        Covers the automation day worker (also while an abandoned dialog
        is being reclaimed), the quick-advance dialog path, and the
        legacy automation busy latch. main_window.py consumes this to
        guard Continue while a season-flow worker is in flight.
        Pure read -- no side effects.
        """
        return bool(
            getattr(self, "_quick_dlg", None) is not None
            or getattr(self, "_sim_in_progress", False)
            or getattr(self, "_running", False)
            or getattr(self, "_day_worker_in_flight", False)
            or getattr(self.main_window, "_sim_to_date_running", False)
        )

    # ------------------------------------------------------------------
    # controls
    # ------------------------------------------------------------------
    def _on_mode_change(self, idx):
        try:
            if 0 <= idx < len(self._modes):
                self._automation.settings.mode = self._modes[idx]
        except Exception as e:
            print(f"[season_flow] mode change failed: {e}")

    def _on_speed_change(self, _value):
        try:
            self._automation.settings.days_per_second = (
                self._speed_slider.value() / 10.0)
            self._update_speed_label()
            if self._running:
                self._timer.setInterval(self._tick_delay_ms())
        except Exception as e:
            print(f"[season_flow] speed change failed: {e}")

    def _update_speed_label(self):
        self._speed_lbl.setText(
            f"{self._speed_slider.value() / 10.0:.1f}x")

    def _tick_delay_ms(self):
        speed = safe_call(
            lambda: self._automation.settings.days_per_second, 1.0,
            context="season_flow:tick:speed") or 1.0
        return max(self._MIN_DELAY_MS, int(1000 / speed))

    def _start_automation(self):
        if self._running or not self._automation:
            return
        if _is_client(self.game):
            self._auto_stop_reason = (
                "The host moves the league's days forward. Use Ready Up.")
            self.refresh()
            return
        # MANUAL mode can never advance: starting used to sit
        # "running" forever with nothing happening (stuck). Refuse
        # with the reason instead of a silent dead loop.
        try:
            mode = self._automation.settings.mode
            if AutoAdvanceMode is not None and mode == AutoAdvanceMode.MANUAL:
                self._auto_stop_reason = (
                    "Pick an auto-advance mode first — Manual never "
                    "advances on its own.")
                self.refresh()
                return
        except Exception:
            pass
        self._auto_stop_reason = ""
        # Snapshot important mail: only NEW important email stops us.
        try:
            from automated_season_flow import important_inbox_ids
            self._auto_seen_mail = important_inbox_ids(self.game)
        except Exception:
            self._auto_seen_mail = set()
        self._running = True
        try:
            self._automation.automation_active = True
        except Exception:
            pass
        self._timer.start(self._tick_delay_ms())
        self.refresh()

    def _stop_automation(self, reason=""):
        if reason:
            self._auto_stop_reason = reason
        self._running = False
        self._timer.stop()
        try:
            self._automation.automation_active = False
        except Exception:
            pass
        # FIX-1 (root cause): _stop_automation means "automation is not
        # running", so the busy latch must reflect that -- unconditionally.
        # The verified stuck scenario was _install_worker_notify_guard
        # raising between the latch being set and the worker truly starting:
        # the tick handler's _stop_automation() left _sim_in_progress True
        # forever, refresh() disabled every sim control, and ticks
        # early-returned with no recovery. The in-flight day worker is
        # tracked separately by _day_worker_in_flight (which refresh(),
        # _automation_tick, and _advance_days all honor), so clearing the
        # latch here can never let a new worker overlap it -- and the poll
        # chain still drains its result and runs the notify-guard restore.
        # Net invariant: the flag is never True while no worker exists.
        self._sim_in_progress = False
        self._hide_auto_overlay()
        self.refresh()

    def teardown_inflight_automation(self):
        """Stop automation and mark the screen closed (FIX-3, defense-in-depth).

        DEFENSE-IN-DEPTH: in production SeasonFlowScreen lives in a
        QScrollArea inside MainWindow's QStackedWidget and navigation uses
        setCurrentWidget, so the screen is never closed or destroyed --
        closeEvent never fires in production and this runs only if the
        screen is explicitly closed. Nothing calls it on navigation;
        automation intentionally survives navigation (the automation
        instance is cached on the main window and the QTimer loop is
        driven by the app event loop).

        Stops the timer and automation state immediately. An in-flight day
        worker still drains through _poll_day_worker, which skips all
        widget/dialog work once _closed is set (see the _closed branch
        there) and stops the poll chain, so no dialog ever parents to a
        destroyed widget. Matches the closeEvent convention in
        contracts.py / staff.py.
        """
        self._closed = True
        try:
            self._stop_automation()
        except Exception:
            pass

    def closeEvent(self, event):
        """Delegate to teardown_inflight_automation (defense-in-depth).

        Production note: MainWindow.show_screen wraps screens in a
        QScrollArea inside a QStackedWidget and navigates with
        setCurrentWidget -- Qt delivers no closeEvent to a screen on
        navigation or app shutdown, and nothing ever calls screen.close().
        This fires only if the screen is explicitly closed.
        """
        self.teardown_inflight_automation()
        super().closeEvent(event)

    def _open_settings(self):
        try:
            dlg = AutomationSettingsDialog(self, self._automation)
            modal.exec_dialog(dlg)
            self.refresh()
        except Exception as e:
            print(f"[season_flow] settings dialog failed: {e}")

    # ------------------------------------------------------------------
    # automation tick (native replacement for the engine's tkinter loop)
    # ------------------------------------------------------------------
    def _automation_tick(self):
        """Schedule one automation step.

        OBS-2: the QTimer only schedules. ``simulate_day()`` runs on a
        daemon worker thread (see ``_start_day_worker``); per-day
        UI-thread logic (milestones, refresh) runs in
        ``_on_day_sim_done``, which the worker marshals back to the UI
        thread via ``QTimer.singleShot(0, ...)``. The UI stays responsive
        the whole time.
        """
        auto = self._automation
        if getattr(self, "_closed", False):
            return
        if not self._running or auto is None:
            return
        if self._sim_in_progress or getattr(self, "_day_worker_in_flight",
                                            False):
            # Previous day's worker still running -- skip this tick; the
            # next tick will pick up where it left off. Keys off the worker
            # flag too: _stop_automation() clears the busy latch while a
            # mid-day worker is still in flight, and a new worker must not
            # overlap it.
            return
        try:
            if not safe_call(auto.should_auto_advance, False,
                             context="season_flow:auto:should_advance"):
                # Paused condition reached (user game day / critical
                # milestone / mode target). Staying "running" here
                # read as stuck and later resumed unexpectedly after
                # a manual Continue. Stop cleanly with the reason.
                self._stop_automation(
                    "reached a pause point (your game day, a critical "
                    "milestone, or the mode's target).")
                return
            # Native improvement: never sim past blockers the user must
            # resolve -- stop and surface them instead.
            _label, blockers = safe_call(
                lambda: self.game.get_continue_state(), (None, []),
                context="season_flow:auto:continue_state")
            if blockers:
                self._stop_automation("a decision needs you (blocker).")
                try:
                    self.main_window.show_blockers(blockers)
                except Exception as e:
                    print(f"[season_flow] show_blockers failed: {e}")
                return
            self._start_day_worker()
        except Exception as e:
            print(f"[season_flow] automation tick failed: {e}")
            self._stop_automation()

    def _start_day_worker(self):
        """Run one day of sim on a worker thread.

        Completion is reported through a ``queue.Queue`` which the UI
        thread drains via ``_poll_day_worker`` -- the same structure as
        ``run_threaded`` in ``native_ui.dialogs.sim_progress``. (A plain
        ``QTimer.singleShot(0, ...)`` issued from the worker thread never
        fires: the timer is created in the calling thread, which has no
        event loop.) The worker touches only sim objects, never widgets.

        The worker-thread ``_ui_notify`` guard is installed here on the
        UI thread and restored in ``_poll_day_worker`` once the result is
        drained -- see ``_install_worker_notify_guard``.
        """
        game = self.game
        restore_notify = None
        try:
            self._sim_in_progress = True
            self._show_auto_overlay()
            self.refresh()
            result_q = queue.Queue()
            self._day_result_q = result_q
            self._day_worker_in_flight = True
            self._sim_lock = _SimLock(self._auto_overlay)
            self._sim_lock.hold()
            restore_notify = _install_worker_notify_guard(game)

            def _worker():
                try:
                    with bulk_simming(game):
                        game.simulate_day()
                    result_q.put((False, None))
                except Exception as e:  # noqa: BLE001 -- reported on UI thread
                    result_q.put((True, e))

            threading.Thread(target=_worker, daemon=True,
                             name="season-flow-day").start()
            QTimer.singleShot(100, self._poll_day_worker)
            # Keep restore paired with this worker even if the poll chain is
            # somehow dropped: stash it for the poll to consume.
            self._day_restore_notify = restore_notify
        except Exception:
            # FIX-1 (root cause): the worker is NOT in flight -- the guard
            # install (or thread start) raised before it began. It must be
            # impossible for _sim_in_progress to stay True here, or the
            # screen deadlocks with every sim control disabled. Reset both
            # flags, undo the partial guard install, and re-raise so the
            # caller's handler (_automation_tick) stops automation cleanly.
            if restore_notify is not None:
                try:
                    restore_notify()
                except Exception:
                    pass
            self._day_result_q = None
            self._day_worker_in_flight = False
            self._release_sim_lock()
            self._day_restore_notify = None
            self._sim_in_progress = False
            raise

    def _release_sim_lock(self):
        lock, self._sim_lock = getattr(self, "_sim_lock", None), None
        if lock is not None:
            lock.release()

    def _poll_day_worker(self):
        """Drain the day worker's result queue. Runs ON the UI thread."""
        if getattr(self, "_closed", False):
            # FIX-3: the screen closed mid-sim. Still drain the queue and
            # restore the notify guard (it must never leak onto the shared
            # game object), but touch no widgets and show no dialogs; the
            # poll chain stops here.
            try:
                result_q = getattr(self, "_day_result_q", None)
                if result_q is not None:
                    try:
                        result_q.get_nowait()
                    except queue.Empty:
                        # Worker still running -- keep draining till it lands.
                        QTimer.singleShot(100, self._poll_day_worker)
                        return
            except Exception:
                pass
            self._day_result_q = None
            self._day_worker_in_flight = False
            self._release_sim_lock()
            restore = getattr(self, "_day_restore_notify", None)
            self._day_restore_notify = None
            if restore is not None:
                try:
                    restore()
                except Exception:
                    pass
            return
        result_q = getattr(self, "_day_result_q", None)
        if result_q is None:
            return
        try:
            failed, payload = result_q.get_nowait()
        except queue.Empty:
            # FIX-1: keep polling while a real worker is in flight -- keyed
            # off _day_worker_in_flight, not the busy latch, so
            # _stop_automation() can clear the latch without stranding the
            # result or the notify-guard restore.
            if getattr(self, "_day_worker_in_flight", False):
                QTimer.singleShot(100, self._poll_day_worker)
            return
        self._day_result_q = None
        self._day_worker_in_flight = False
        self._release_sim_lock()
        restore = getattr(self, "_day_restore_notify", None)
        self._day_restore_notify = None
        try:
            self._on_day_sim_done(payload if failed else None)
        finally:
            if restore is not None:
                try:
                    restore()
                except Exception:
                    pass

    def _on_day_sim_done(self, error):
        """Day worker finished. Runs ON the UI thread.

        On error: stop automation, report, leave state consistent -- the
        failed day is the only one affected; no further days are simmed.
        """
        self._sim_in_progress = False
        if error is not None:
            print(f"[season_flow] automation day sim failed: {error}")
            self._stop_automation()
            modal.critical(
                self, "Simulation Error",
                "The day simulation failed and automation was stopped:\n"
                f"{error}\n\n"
                "No further days were simulated.")
            return
        if not self._running:
            # Stopped while the worker was in flight (e.g. user hit Stop
            # mid-day). The day completed atomically; just clean up.
            self._hide_auto_overlay()
            self.refresh()
            return
        # New important email stops auto-advance (legacy parity):
        # simming past a trade offer / injury decision buried it.
        try:
            from automated_season_flow import new_important_emails
            fresh = new_important_emails(
                self.game, getattr(self, "_auto_seen_mail", set()))
        except Exception:
            fresh = []
        if fresh:
            self._stop_automation(
                "important email: " + fresh[0])
            try:
                hub = getattr(self.main_window, "hub", None)
                if hub is not None and hasattr(hub, "refresh"):
                    hub.refresh(self.game)
            except Exception:
                pass
            return
        safe_call(self._automation.update_season_phase,
                  context="season_flow:auto:update_phase")
        self._check_milestone_triggers()
        if self._running:
            # A critical milestone may have stopped automation above.
            self._update_auto_overlay()
        self.refresh()
        # Keep the hub/dashboard behind us fresh.
        try:
            hub = getattr(self.main_window, "hub", None)
            if hub is not None and hasattr(hub, "refresh"):
                hub.refresh(self.game)
        except Exception:
            pass
        _maybe_prompt_wrapped(self)

    # -- non-modal progress indicator for the automation loop --
    def _show_auto_overlay(self):
        """Show the day-sim toast. Between days the app stays usable; while
        a day runs, _SimLock holds input back."""
        if self._auto_overlay is not None:
            return
        try:
            from native_ui.dialogs.sim_progress import DaySimLoadingOverlay
        except Exception as e:
            print(f"[season_flow] overlay import failed: {e}")
            return
        try:
            parent = self.main_window if self.main_window is not None else self
            self._auto_overlay = DaySimLoadingOverlay(parent)
            self._auto_overlay.on_stop = (
                lambda: self._stop_automation("cancelled from overlay."))
            self._auto_overlay.set_auto_mode(True)
            self._update_auto_overlay()
        except Exception as e:
            print(f"[season_flow] overlay show failed: {e}")
            self._auto_overlay = None

    def _update_auto_overlay(self):
        if self._auto_overlay is None:
            return
        try:
            date_txt = safe_call(
                lambda: self.game.current_date.strftime("%b %d, %Y"), "",
                context="season_flow:auto:overlay_date")
            self._auto_overlay.set_status(
                f"Auto-advancing\u2026 {date_txt}".strip())
        except Exception:
            pass

    def _hide_auto_overlay(self):
        overlay, self._auto_overlay = self._auto_overlay, None
        if overlay is not None:
            try:
                overlay.destroy()
            except Exception:
                pass

    def _check_milestone_triggers(self):
        """Native milestone trigger check.

        Replicates ``AutomatedSeasonFlow._check_milestone_triggers`` but
        surfaces critical milestones with a native dialog instead of the
        engine's tkinter messagebox (which cannot run under Qt).
        """
        auto = self._automation
        try:
            current = self.game.current_date
        except Exception:
            return
        self._reach_milestones(
            [m for m in list(getattr(auto, "milestones", []))
             if m.date == current], stop=self._running)

    def _reach_milestones(self, milestones, stop):
        """Run what each milestone does and say so. A critical one ends the
        automation (``stop``) and gets its own dialog."""
        for m in milestones:
            print(f"[season_flow] milestone: {m.name}")
            try:
                if callable(getattr(m, "action", None)):
                    m.action()
            except Exception as e:
                print(f"[season_flow] milestone action failed: {e}")
            try:
                self.game.add_news(f"Milestone: {m.name} -- {m.description}")
            except Exception as e:
                print(f"[season_flow] milestone news failed: {e}")
            if stop and getattr(m, "is_critical", False):
                self._stop_automation()
                try:
                    modal.exec_dialog(MilestoneDialog(self, m, self.main_window))
                except Exception as e:
                    print(f"[season_flow] milestone dialog failed: {e}")

    # ------------------------------------------------------------------
    # quick actions
    # ------------------------------------------------------------------
    def _advance_days(self, days):
        """Advance N days off the UI thread via run_threaded.

        Mirrors ``MainWindow.on_continue``: the sim runs on a worker
        thread with a cancelable progress dialog (per-day progress);
        ``_on_done`` runs on the UI thread and does all widget updates.
        A busy guard rejects overlapping runs (double-click safe).

        FIX-D1: cleanup never depends solely on run_threaded's on_done.
        The worker reports its actual completed-day count to our own queue
        in a finally; if the user X-closes the progress dialog
        (SimProgressDialog.closeEvent sets _closed WITHOUT the cancel
        event, so run_threaded's _poll returns early and on_done never
        fires), the _poll_quick_abandon watchdog sets the cancel event
        itself -- X-close behaves like Cancel -- then reclaims the notify
        guard and clears the busy latch with no dialogs.
        """
        if not self._automation:
            return
        if _is_client(self.game):
            modal.information(
                self, "Multiplayer",
                "The host moves the league's days forward. Use Ready Up "
                "when your club is set.")
            return
        # FIX-1: also refuse while a season-flow day worker is in flight
        # (the busy latch may have been cleared by _stop_automation).
        # FIX-B (latch-independent quick-advance guard): _quick_dlg is set
        # only after run_threaded() returns successfully and cleared only
        # by _finish_quick_advance(), so a non-None _quick_dlg precisely
        # means "quick advance in flight" -- the quick path never sets
        # _day_worker_in_flight. Without this disjunct, a mid-advance
        # latch clear (e.g. via _stop_automation) would let a second
        # _advance_days clobber _quick_dlg / _quick_result_q /
        # _quick_restore_notify and strand the first run's notify-guard
        # restore.
        if (self._sim_in_progress or self._running
                or getattr(self, "_day_worker_in_flight", False)
                or getattr(self, "_quick_dlg", None) is not None):
            modal.information(
                self, "Busy",
                "A simulation is already running. "
                "Wait for it to finish before advancing again.")
            return
        restore_notify = None
        try:
            _label, blockers = self.game.get_continue_state()
            if blockers:
                self.main_window.show_blockers(blockers)
                return
            try:
                from native_ui.dialogs.sim_progress import (
                    run_threaded, create_fallback_save)
            except Exception as e:
                print(f"[season_flow] sim progress import failed: {e}")
                modal.critical(
                    self, "Error",
                    "Could not start the background sim. Try again.")
                return

            create_fallback_save(self.game, "season_flow_advance")
            self._sim_in_progress = True
            self.refresh()
            game = self.game
            restore_notify = _install_worker_notify_guard(game)
            # Our own completion channel: the worker always reports its
            # ACTUAL completed-day count here (finally), even on cancel or
            # error, so the watchdog can finish the job when on_done never
            # fires. run_threaded discards the worker's return value, so
            # this queue (plus the days_completed cell) is the honest
            # plumbing for FIX-2 as well.
            quick_q = queue.Queue()
            self._quick_result_q = quick_q
            self._quick_restore_notify = restore_notify
            self._quick_on_done_fired = False
            self._quick_cleaned = False
            days_completed = [0]
            stopped_blockers = [None]
            reached = []
            milestones = list(getattr(self._automation, "milestones", []))
            first_day = game.current_date

            def _stop_on(day):
                hit = [m for m in milestones if m.date == day]
                reached.extend(hit)
                return any(getattr(m, "is_critical", False) for m in hit)

            def _worker(cancel_event, progress):
                # Runs OFF the UI thread. Must not touch widgets.
                done = 0
                try:
                    # Stops at the first NEW blocker instead of simming
                    # past it (Skip Week/Month P0); _on_done surfaces it.
                    done, blockers = run_bulk_advance(
                        game, days, cancel_event=cancel_event,
                        progress=progress, stop_on=_stop_on)
                    stopped_blockers[0] = blockers
                finally:
                    # Always report, even on cancel/error: the watchdog
                    # reclaims the guard from this, independent of on_done.
                    # By the calendar: an error loses the count above.
                    done = max(done, (game.current_date - first_day).days)
                    days_completed[0] = done
                    try:
                        quick_q.put(done)
                    except Exception:
                        pass
                return done

            def _on_done(cancelled, error):
                # Runs ON the UI thread via run_threaded's poll. Never
                # fires if the user X-closed the progress dialog -- then
                # _poll_quick_abandon owns cleanup (silent, no dialogs).
                # FIX-3: if the SCREEN closed meanwhile, clean up silently.
                self._quick_on_done_fired = True
                if getattr(self, "_closed", False):
                    self._finish_quick_advance(update_ui=False)
                    return
                done = days_completed[0]
                try:
                    if error is not None:
                        print(f"[season_flow] advance days failed: {error}")
                        modal.critical(
                            self, "Error",
                            f"Failed to advance: {error}\n\n"
                            f"Advanced {done} of {days} days "
                            "before the failure.")
                    else:
                        try:
                            hub = getattr(self.main_window, "hub", None)
                            if hub is not None and hasattr(hub, "refresh"):
                                hub.refresh(self.game)
                        except Exception:
                            pass
                        self._reach_milestones(reached, stop=True)
                        if stopped_blockers[0]:
                            # Stopped early on a blocker that arose
                            # mid-run: surface it, don't claim success.
                            try:
                                self.main_window.show_blockers(
                                    stopped_blockers[0])
                            except Exception as e:
                                print(f"[season_flow] show_blockers "
                                      f"failed: {e}")
                        elif not cancelled:
                            modal.information(
                                self, "Advanced",
                                f"Advanced {done} day"
                                f"{'s' if done != 1 else ''}.")
                        else:
                            # FIX-2 (root cause): report the ACTUAL days the
                            # worker completed, never the requested count.
                            modal.information(
                                self, "Advance Cancelled",
                                f"Advanced {done} of {days} days "
                                "(cancelled).")
                finally:
                    self._finish_quick_advance(update_ui=True)

            dlg = run_threaded(self, f"Advancing {days} day"
                                     f"{'s' if days != 1 else ''}\u2026",
                               _worker, on_done=_on_done,
                               status="Starting\u2026")
            # FIX-BACK (580e693 re-review): run_threaded can complete
            # synchronously under automation bypass (PUCK_DYNASTY_NO_MODAL=1):
            # on_done -> _finish_quick_advance already ran inside the call
            # and cleared this run's state (_quick_dlg=None,
            # _quick_cleaned=True). Arming _quick_dlg afterwards would leave
            # a stale non-None marker that the busy guard reads as "quick
            # advance in flight", refusing every later advance as "Busy".
            # _quick_cleaned was reset to False in the in-try init above, so
            # True here means this run's on_done already fired
            # synchronously (bypass only -- the normal path cannot deliver
            # on_done re-entrantly: the dialog is non-modal and completion
            # is polled via the event loop).
            if not self._quick_cleaned:
                self._quick_dlg = dlg
            # FIX-D1(c): independent watchdog for a user-abandoned dialog.
            QTimer.singleShot(100, self._poll_quick_abandon)
        except Exception as e:
            # FIX-D1(b): run_threaded (or anything above) raised
            # synchronously after the guard was installed. _on_done will
            # never run, so restore the guard here -- otherwise
            # game._ui_notify stays guarded (depth counter stuck) forever.
            # Force _quick_cleaned open: the raise may have happened before
            # the in-try init, and _quick_restore_notify is None in that
            # case (always reset to None by the previous cleanup), so the
            # restore below is a safe no-op then.
            print(f"[season_flow] advance days failed: {e}")
            self._quick_cleaned = False
            self._finish_quick_advance(update_ui=True)
            modal.critical(self, "Error", f"Failed to advance: {e}")

    def _finish_quick_advance(self, update_ui=True):
        """Idempotent quick-advance cleanup (FIX-D1).

        Restores the worker notify guard and clears the busy latch exactly
        once, whether reached from _on_done (normal completion), the
        X-close watchdog, or the synchronous-failure path. update_ui=False
        skips widget touches (screen already closed).
        """
        if getattr(self, "_quick_cleaned", False):
            return
        self._quick_cleaned = True
        self._sim_in_progress = False
        restore = getattr(self, "_quick_restore_notify", None)
        self._quick_restore_notify = None
        if restore is not None:
            try:
                restore()
            except Exception:
                pass
        self._quick_dlg = None
        if update_ui:
            try:
                self.refresh()
            except Exception:
                pass
            _maybe_prompt_wrapped(self)

    def _poll_quick_abandon(self):
        """Watchdog for an X-closed quick-advance dialog (FIX-D1(c)).

        Runs ON the UI thread. run_threaded's _poll returns early when its
        dialog closes, so _on_done never fires after an X-close -- without
        this watchdog the notify guard would leak and _sim_in_progress
        would stay True forever ("Busy" forever). Instead: make X-close
        behave like Cancel (set the dialog's cancel event via its public
        property), wait for the worker's result in our own queue, then
        clean up silently -- no dialogs, just a reclaimed guard and a
        cleared latch.
        """
        if getattr(self, "_quick_on_done_fired", False):
            return
        if getattr(self, "_closed", False):
            # Screen closed mid-advance: reclaim the guard, touch no
            # widgets; the worker's result still lands in our queue.
            try:
                q = getattr(self, "_quick_result_q", None)
                if q is not None:
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        QTimer.singleShot(100, self._poll_quick_abandon)
                        return
            except Exception:
                pass
            self._quick_result_q = None
            self._finish_quick_advance(update_ui=False)
            return
        dlg = getattr(self, "_quick_dlg", None)
        if dlg is None:
            return
        if not getattr(dlg, "_closed", False):
            # Dialog still open: run_threaded's own poll owns completion
            # and will deliver _on_done. Keep watching.
            QTimer.singleShot(100, self._poll_quick_abandon)
            return
        # The dialog was abandoned (user X-closed it): behave like Cancel.
        try:
            dlg.cancel_event.set()
        except Exception:
            pass
        try:
            self._quick_result_q.get_nowait()
        except queue.Empty:
            # Worker still finishing the current day -- keep polling until
            # its result lands, then clean up.
            QTimer.singleShot(100, self._poll_quick_abandon)
            return
        except Exception:
            pass
        self._quick_result_q = None
        self._finish_quick_advance(update_ui=True)

    def _open_sim_to_date(self, day=None):
        try:
            from native_ui.sim_to_date import open_sim_to_date
            open_sim_to_date(self, self.game, self.main_window,
                             initial_date=day,
                             on_finished=lambda _r: self.refresh())
        except Exception as e:
            print(f"[season_flow] sim-to-date failed: {e}")
            modal.critical(self, "Sim to Date",
                           f"Could not start the sim: {e}")
        self.refresh()

    def _resume_sim_to_date(self):
        try:
            from native_ui.sim_to_date import resume_sim_to_date
            if not resume_sim_to_date(
                    self, self.game, self.main_window,
                    on_finished=lambda _r: self.refresh()):
                modal.information(
                    self, "Resume Sim",
                    "No paused sim-to-date run to resume.")
        except Exception as e:
            print(f"[season_flow] resume sim failed: {e}")
        self.refresh()

    def _advance_to_next_game(self):
        try:
            upcoming = self._automation._get_upcoming_user_games(30)
            if not upcoming:
                modal.information(
                    self, "No Games",
                    "No upcoming user team games found in the next 30 days.")
                return
            game = upcoming[0]
            if isinstance(game, dict):
                target = game.get("date")
            else:
                target = game[0]
            days = (target - self.game.current_date).days
            if days > 0:
                self._advance_days(days)
            else:
                modal.information(
                    self, "Next Game", "The next user game is today.")
        except Exception as e:
            print(f"[season_flow] advance to next game failed: {e}")
            modal.critical(self, "Error", f"Failed: {e}")

    def _advance_to_milestone(self):
        try:
            nxt = self._automation.get_next_milestone()
            if not nxt:
                modal.information(
                    self, "No Milestones", "No upcoming milestones found.")
                return
            days = (nxt.date - self.game.current_date).days
            if days > 0:
                self._advance_days(days)
            else:
                modal.information(
                    self, "Milestone", f"{nxt.name} is today.")
        except Exception as e:
            print(f"[season_flow] advance to milestone failed: {e}")
            modal.critical(self, "Error", f"Failed: {e}")
