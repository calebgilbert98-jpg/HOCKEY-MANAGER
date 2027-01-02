"""Practice Center: drill assignment + "Coach Runs Practice" (v0.15.0 headline).

Calls the game object directly -- no Flask/HTTP. The "Coach Runs
Practice" button calls the real game method
``auto_resolve.auto_run_practice`` (the same entry point the tkinter
PracticeCenterView used). Individual drill controls call the real
PracticeEngine (schedule_practice / execute_practice /
stop_practice_schedule) when the engine can be loaded.

The practice engine lives in ``enhanced_practice_system`` (a tkinter /
customtkinter module), so every import of it is lazy and guarded: in an
environment without customtkinter the screen shows an "unavailable"
message instead of crashing.
"""
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
    QSpinBox, QGroupBox, QScrollArea, QMessageBox,
)
import importlib  # R18: deferred Tk-module imports use importlib.import_module
                  # (invisible to PyInstaller's static analysis).
from PySide6.QtCore import Qt

from .base import BaseScreen, clear_layout, cross_link_row
from ..widgets.player_table import PlayerTable
from native_ui.dialogs import modal
from native_ui.theme import style_text

# PracticeType values from enhanced_practice_system (kept as strings so this
# module imports cleanly even when the engine module is unavailable).
DRILL_TYPES = [
    ("skating", "Skating"),
    ("shooting", "Shooting"),
    ("passing", "Passing"),
    ("checking", "Checking"),
    ("defense", "Defense"),
    ("faceoffs", "Faceoffs"),
    ("conditioning", "Conditioning"),
    ("hockey_iq", "Hockey IQ"),
    ("teamwork", "Teamwork"),
    ("leadership", "Leadership"),
    ("mental_toughness", "Mental toughness"),
    ("position_skills", "Position skills"),
]

INTENSITIES = [
    ("light", "Light"),
    ("moderate", "Moderate"),
    ("intense", "Intense"),
    ("extreme", "Extreme"),
]


def _top_player(roster):
    """Highest-OVR healthy roster player (preselection), or None."""
    def ovr(pl):
        try:
            fn = getattr(pl, "overall_rating", None)
            if callable(fn) and fn():
                return int(fn())
        except Exception:
            pass
        try:
            return int(getattr(pl, "overall", 0) or 0)
        except Exception:
            return 0
    healthy = [pl for pl in roster
               if not getattr(pl, "is_injured", False)]
    pool = healthy or roster
    return max(pool, key=ovr) if pool else None


class PracticeCenterScreen(BaseScreen):
    title = "Practice Center"

    def _build_body(self):
        # Headline: Coach Runs Practice (v0.15.0)
        head = QHBoxLayout()
        coach_btn = QPushButton("Coach Runs Practice")
        coach_btn.setObjectName("primary-btn")
        coach_btn.setCursor(Qt.PointingHandCursor)
        coach_btn.clicked.connect(self._coach_runs_practice)
        head.addWidget(coach_btn)
        head.addStretch()
        self._layout.addLayout(head)

        subtitle = QLabel(
            "Schedule individual practice sessions for players on the "
            "active roster — or let the coach auto-assign weakness-targeted "
            "drills for everyone.")
        style_text(subtitle, "muted", 13)
        subtitle.setWordWrap(True)
        self._layout.addWidget(subtitle)
        self._layout.addLayout(cross_link_row(self, [
            ("Development programs", "development"),
            ("Condition", "systems_condition")]))

        body = QHBoxLayout()
        body.setSpacing(16)

        # Left: player list
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_head = QLabel("Active roster")
        left_head.setObjectName("section-header")
        left_layout.addWidget(left_head)
        self._table = PlayerTable()
        self._table.set_main_window(self.main_window)
        self._table.cellClicked.connect(
            lambda row, _col: self._select_player(row))
        self._table.player_clicked.connect(
            lambda player: self.main_window.show_player(player))
        # What a practice turns on; the rest is on the Roster page.
        from PySide6.QtWidgets import QHeaderView
        keys = [key for key, _head, _width in self._table.COLUMNS]
        for key in ("cap_hit", "pot", "age"):
            self._table.setColumnHidden(keys.index(key), True)
        for key, width in (("pos", 46), ("archetype", 178), ("overall", 60),
                           ("form", 70), ("morale", 78), ("health", 90)):
            self._table.setColumnWidth(keys.index(key), width)
        self._table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.Stretch)
        self._table._keep_stretch = True
        left_layout.addWidget(self._table, 1)
        body.addWidget(left, 3)

        # Right: practice controls (scrollable)
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_head = QLabel("Practice session")
        right_head.setObjectName("section-header")
        right_layout.addWidget(right_head)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self._controls = QWidget()
        self._controls_layout = QVBoxLayout(self._controls)
        self._controls_layout.setSpacing(10)
        scroll.setWidget(self._controls)
        right_layout.addWidget(scroll, 1)
        body.addWidget(right, 2)

        self._layout.addLayout(body, 1)

        self._selected_player = None
        self._status = QLabel("")
        style_text(self._status, "warn", 13)
        self._status.setWordWrap(True)
        self._layout.addWidget(self._status)

    # --- game access ----------------------------------------------------
    def _user_team(self):
        """Resolve the human club from the game object."""
        candidates = [self.game]
        try:
            candidates.append(getattr(self.game, "game_manager", None))
        except Exception:
            pass
        for src in candidates:
            if src is None:
                continue
            try:
                team = getattr(src, "user_team", None)
            except Exception:
                team = None
            if team is not None:
                return team
        return None

    def _engine(self):
        """Return a PracticeEngine instance, or None when unavailable."""
        for src in (self.game,
                    getattr(self.game, "game_manager", None)
                    if self.game is not None else None):
            if src is None:
                continue
            try:
                eng = getattr(src, "practice_engine", None)
            except Exception:
                eng = None
            if eng is not None:
                return eng
        # Build one directly (lazy: module needs customtkinter).
        try:
            PracticeEngine = importlib.import_module("enhanced_practice_system").PracticeEngine
            eng = PracticeEngine()
            try:
                if self.game is not None:
                    self.game.practice_engine = eng
            except Exception:
                pass
            return eng
        except Exception:
            return None

    def _enums(self):
        """(PracticeType, PracticeIntensity) or (None, None)."""
        try:
            PracticeType = importlib.import_module("enhanced_practice_system").PracticeType
            PracticeIntensity = importlib.import_module("enhanced_practice_system").PracticeIntensity
            return PracticeType, PracticeIntensity
        except Exception:
            return None, None

    def _condition_text(self, player):
        try:
            import condition_ui
            return condition_ui.condition_text(player)
        except Exception:
            pass
        try:
            return str(int(getattr(player, "condition", 100) or 100))
        except Exception:
            return "100"

    # --- headline feature -----------------------------------------------
    def _coach_runs_practice(self):
        """Auto-assign weakness-targeted drills for the whole roster.

        Calls the real game method: auto_resolve.auto_run_practice(team,
        app) -- the same entry point the tkinter PracticeCenterView's
        "Coach Runs Practice" button used. Returns (sessions, error_msg).
        """
        team = self._user_team()
        if team is None:
            modal.warning(self, "Coach Runs Practice",
                                "No game loaded.")
            return
        if self._client_refuses("Coach Runs Practice"):
            return
        try:
            from auto_resolve import auto_run_practice
        except Exception as e:
            modal.warning(self, "Coach Runs Practice",
                                f"Coach logic unavailable: {e}")
            return
        try:
            sessions, err = auto_run_practice(team, self.game)
        except Exception as e:
            modal.warning(self, "Coach Runs Practice",
                                f"Coach run failed: {e}")
            return
        if err:
            modal.warning(self, "Coach Runs Practice", str(err))
        else:
            try:
                self.game.add_news(
                    f"Coach ran practice: {sessions} sessions assigned "
                    "(weakness-targeted drills, fatigue-aware intensity).")
            except Exception:
                pass
            modal.information(
                self, "Coach Runs Practice",
                f"Coach assigned {sessions} practice sessions.\n\n"
                "Drills target each player's weakest role-relevant "
                "attributes; intensity is matched to fatigue, age, and "
                "injury status (injured players are skipped).")
        self.refresh()

    # --- player selection ------------------------------------------------
    def _client_refuses(self, title):
        """True (and says so) on a multiplayer client for an action the
        host has no network action for: running it here would change
        only this machine's copy, and the next sync would undo it."""
        try:
            gm = getattr(self.game, "game_manager", None) or self.game
            client = getattr(gm, "mp_client", None) or getattr(
                self.game, "mp_client", None)
            if client is None or getattr(gm, "mp_host", None) is not None:
                return False
        except Exception:
            return False
        modal.information(
            self, title,
            "In multiplayer this runs on the host, and the host can't "
            "take it yet. Use Run Session or Start Schedule instead.")
        return True

    def _row_player(self, row):
        """The player on a table row. The table sorts, so the row no
        longer lines up with the list it was given; each row's name
        cell keeps its player (PlayerTable stores it at UserRole + 1)."""
        try:
            item = self._table.item(row, 0)
            p = item.data(Qt.UserRole + 1) if item is not None else None
            if p is not None:
                return p
        except Exception:
            pass
        return None

    def _select_player(self, row):
        try:
            p = self._row_player(row)
            if p is not None:
                self._selected_player = p
                self._rebuild_controls()
        except Exception:
            pass

    # --- controls ----------------------------------------------------------
    def _clear_controls(self):
        clear_layout(self._controls_layout)

    def _rebuild_controls(self):
        self._clear_controls()
        eng = self._engine()
        if eng is None:
            note = QLabel(
                "Practice isn't available right now.\n"
                "Load or start a career first.")
            style_text(note, "warn", 13)
            note.setWordWrap(True)
            self._controls_layout.addWidget(note)
            return
        if self._selected_player is None:
            note = QLabel("Select a player to configure practice.")
            style_text(note, "faint", 14)
            note.setAlignment(Qt.AlignCenter)
            self._controls_layout.addWidget(note)
            return

        player = self._selected_player
        PracticeType, PracticeIntensity = self._enums()

        # Player info
        info = QGroupBox("Player")
        info_layout = QVBoxLayout(info)
        name_lbl = QLabel(getattr(player, "full_name", "?"))
        style_text(name_lbl, "text_strong", 16, 700)
        info_layout.addWidget(name_lbl)
        try:
            history = eng.get_player_history(player.id)
            fatigue = getattr(history, "current_fatigue", 0)
        except Exception:
            history, fatigue = None, 0
        injured = bool(getattr(player, "is_injured", False))
        stat_lbl = QLabel(
            f"Fatigue: {fatigue}%  •  Condition: "
            f"{self._condition_text(player)}"
            + ("  •  INJURED" if injured else ""))
        style_text(stat_lbl, "muted", 13)
        stat_lbl.setWordWrap(True)
        info_layout.addWidget(stat_lbl)

        # Current schedule
        schedule = getattr(history, "current_schedule", None) if history else None
        if schedule:
            try:
                stype = schedule["type"]
                sint = schedule["intensity"]
                stype = getattr(stype, "value", stype)
                sint = getattr(sint, "value", sint)
                remaining = schedule.get("sessions_remaining", "?")
                sched_lbl = QLabel(
                    f"Current: {str(stype).replace('_', ' ').title()} "
                    f"({str(sint).replace('_', ' ').title()}) — "
                    f"{remaining} sessions remaining")
            except Exception:
                sched_lbl = QLabel("Current practice schedule active.")
            style_text(sched_lbl, "accent", 13)
            sched_lbl.setWordWrap(True)
            info_layout.addWidget(sched_lbl)
            stop_btn = QPushButton("Stop Current Practice")
            stop_btn.clicked.connect(self._stop_practice)
            info_layout.addWidget(stop_btn)
        self._controls_layout.addWidget(info)

        # Drill type
        type_box = QGroupBox("Practice Type")
        type_layout = QVBoxLayout(type_box)
        self._drill_combo = QComboBox()
        for value, label in DRILL_TYPES:
            self._drill_combo.addItem(label, value)
        self._drill_combo.currentIndexChanged.connect(
            self._update_coaching_read)
        type_layout.addWidget(self._drill_combo)
        self._controls_layout.addWidget(type_box)

        # Coaching read (who runs the drill, how it lands)
        read_box = QGroupBox("Coaching Read")
        read_layout = QVBoxLayout(read_box)
        self._read_lbl = QLabel("")
        style_text(self._read_lbl, "muted", 13)
        self._read_lbl.setWordWrap(True)
        read_layout.addWidget(self._read_lbl)
        self._controls_layout.addWidget(read_box)
        self._update_coaching_read()

        # Intensity
        int_box = QGroupBox("Intensity")
        int_layout = QVBoxLayout(int_box)
        self._intensity_combo = QComboBox()
        for value, label in INTENSITIES:
            self._intensity_combo.addItem(label, value)
        self._intensity_combo.setCurrentIndex(1)  # Moderate
        int_layout.addWidget(self._intensity_combo)
        self._controls_layout.addWidget(int_box)

        # Schedule
        sched_box = QGroupBox("Schedule")
        sched_layout = QVBoxLayout(sched_box)
        row1 = QHBoxLayout()
        row1.addWidget(QLabel("Sessions per week:"))
        self._sessions_spin = QSpinBox()
        self._sessions_spin.setRange(1, 7)
        self._sessions_spin.setValue(3)
        row1.addWidget(self._sessions_spin)
        row1.addStretch()
        sched_layout.addLayout(row1)
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Duration (weeks):"))
        self._weeks_spin = QSpinBox()
        self._weeks_spin.setRange(1, 12)
        self._weeks_spin.setValue(4)
        row2.addWidget(self._weeks_spin)
        row2.addStretch()
        sched_layout.addLayout(row2)
        self._controls_layout.addWidget(sched_box)

        # Actions
        btn_row = QHBoxLayout()
        start_btn = QPushButton("Start Practice Schedule")
        start_btn.setObjectName("primary-btn")
        start_btn.clicked.connect(self._start_schedule)
        single_btn = QPushButton("Single Session")
        single_btn.clicked.connect(self._run_single_session)
        btn_row.addWidget(start_btn)
        btn_row.addWidget(single_btn)
        btn_row.addStretch()
        self._controls_layout.addLayout(btn_row)
        self._controls_layout.addStretch()

    def _update_coaching_read(self, _idx=None):
        lbl = getattr(self, "_read_lbl", None)
        if lbl is None or self._selected_player is None:
            return
        try:
            import coach_practice as _cp
            team = self._user_team()
            eps = importlib.import_module("enhanced_practice_system")
            drill = eps.PracticeType(str(self._drill_combo.currentData()))
            read = eps.training_read(self._selected_player, drill, team)
            bd = _cp.practice_breakdown(
                team, self._selected_player,
                eps.drill_for(self._selected_player, drill).value)
            desc = _cp.describe_session(bd)
            if desc:
                desc = [f"Builds {read['trains']}", read["room"]] + desc
                lbl.setText("\n".join("• " + line for line in desc))
            else:
                lbl.setText("No coaching staff on file.")
        except Exception:
            lbl.setText("Coaching read unavailable.")

    def _drill_and_intensity(self):
        """Resolve combo selections to PracticeType/PracticeIntensity enums."""
        PracticeType, PracticeIntensity = self._enums()
        if PracticeType is None or PracticeIntensity is None:
            return None, None
        try:
            drill = PracticeType(self._drill_combo.currentData())
        except Exception:
            return None, None
        try:
            intensity = PracticeIntensity(self._intensity_combo.currentData())
        except Exception:
            return None, None
        return drill, intensity

    def _start_schedule(self):
        if self._selected_player is None:
            return
        eng = self._engine()
        if eng is None:
            modal.warning(self, "Practice",
                                "Practice system unavailable.")
            return
        drill, intensity = self._drill_and_intensity()
        if drill is None or intensity is None:
            modal.warning(self, "Practice",
                                "Select a drill type and intensity.")
            return
        total = self._sessions_spin.value() * self._weeks_spin.value()
        try:
            if self._mp_route("start_practice_plan", {
                    "player_id": str(getattr(self._selected_player, "id", "")),
                    "practice_type": drill.value,
                    "intensity": intensity.value,
                    "total_sessions": int(total),
                    "per_week": int(self._sessions_spin.value())},
                    self._user_team()):
                modal.information(
                    self, "Practice Scheduled",
                    "Sent to the host: "
                    f"{getattr(self._selected_player, 'full_name', '?')}, "
                    f"{self._drill_combo.currentText()}, {total} sessions.")
                return
        except Exception as e:
            modal.warning(self, "Practice", f"Couldn't reach the host: {e}")
            return
        try:
            result = eng.schedule_practice(
                self._selected_player, drill, intensity, total,
                per_week=self._sessions_spin.value())
        except Exception as e:
            modal.warning(self, "Practice",
                                f"Failed to schedule practice: {e}")
            return
        if getattr(result, "success", False):
            modal.information(
                self, "Practice Scheduled",
                f"Practice schedule started for "
                f"{getattr(self._selected_player, 'full_name', '?')}!\n"
                f"Type: {self._drill_combo.currentText()}\n"
                f"Intensity: {self._intensity_combo.currentText()}\n"
                f"Sessions: {total}")
            self.refresh()
        else:
            modal.warning(self, "Schedule Failed",
                                str(getattr(result, "message",
                                            "Unknown error")))

    def _run_single_session(self):
        if self._selected_player is None:
            modal.warning(self, "Practice",
                                "Please select a player first.")
            return
        eng = self._engine()
        if eng is None:
            modal.warning(self, "Practice",
                                "Practice system unavailable.")
            return
        drill, intensity = self._drill_and_intensity()
        if drill is None or intensity is None:
            modal.warning(self, "Practice",
                                "Select a drill type and intensity.")
            return
        try:
            if self._mp_route("practice_session", {
                    "player_id": str(getattr(self._selected_player, "id", "")),
                    "practice_type": drill.value,
                    "intensity": intensity.value,
                    "duration": 60, "trainer_quality": 10},
                    self._user_team()):
                modal.information(
                    self, "Practice",
                    "Session sent to the host for "
                    f"{getattr(self._selected_player, 'full_name', '?')}. "
                    "The gain shows after the host runs it.")
                return
        except Exception as e:
            modal.warning(self, "Practice", f"Couldn't reach the host: {e}")
            return
        try:
            can, reason = eng.can_practice(self._selected_player, drill,
                                           intensity)
        except Exception as e:
            modal.warning(self, "Practice", f"Cannot check: {e}")
            return
        if not can:
            modal.warning(self, "Cannot Practice", str(reason))
            return
        try:
            session = eng.execute_practice(
                self._selected_player, drill, intensity,
                duration_minutes=60, trainer_quality=10,
                team=self._user_team())
        except Exception as e:
            modal.warning(self, "Practice",
                                f"Failed to run practice: {e}")
            return
        if session:
            modal.information(
                self, "Practice Complete",
                f"Practice session completed for "
                f"{getattr(self._selected_player, 'full_name', '?')}!\n"
                f"Skill gain: {getattr(session, 'skill_gain', 0):.2f}\n"
                f"Fatigue: +{getattr(session, 'fatigue_cost', 0)}%\n"
                f"Duration: {getattr(session, 'duration_minutes', 60)} "
                "minutes")
            self.refresh()
        else:
            modal.warning(self, "Practice Failed",
                                "Failed to complete practice session.")

    def _stop_practice(self):
        if self._selected_player is None:
            return
        if self._client_refuses("Practice"):
            return
        eng = self._engine()
        if eng is None:
            return
        try:
            eng.stop_practice_schedule(self._selected_player)
            modal.information(
                self, "Practice Stopped",
                f"Practice schedule stopped for "
                f"{getattr(self._selected_player, 'full_name', '?')}.")
        except Exception as e:
            modal.warning(self, "Practice", f"Failed: {e}")
        self.refresh()

    # --- refresh ----------------------------------------------------------
    def refresh(self):
        try:
            team = self._user_team()
            roster = list(getattr(team, "roster", None) or []) \
                if team is not None else []
            self._table.set_players(roster)
            # Keep selection on refresh; preselect the top player on
            # open so the session panel is populated, not a void.
            ids = [str(getattr(p, "id", "")) for p in roster]
            sel = str(getattr(self._selected_player, "id", ""))
            if self._selected_player is None or sel not in ids:
                self._selected_player = _top_player(roster)
                sel = str(getattr(self._selected_player, "id", ""))
            if self._selected_player is not None and sel in ids:
                # The table may be sorted: find the row that holds him.
                for _r in range(self._table.rowCount()):
                    _p = self._row_player(_r)
                    if _p is not None and str(getattr(_p, "id", "")) == sel:
                        self._table.selectRow(_r)
                        break
            self._rebuild_controls()
            self._status.setText("")
        except Exception as e:
            self._status.setText(f"Could not load practice data: {e}")
