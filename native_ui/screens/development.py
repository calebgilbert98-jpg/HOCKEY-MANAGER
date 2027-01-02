"""Development hub: training programs, per-player practice, positional
training, offseason programs, development analytics, prospect watchlist.

Native Qt port of the web development screen (Batch D). Calls the game
object directly -- no Flask/HTTP. The practice engine lives in
``enhanced_practice_system`` (a tkinter/customtkinter module), so every
import of it is lazy and guarded: engine-dependent sections show an
"unavailable" notice instead of crashing when it can't be loaded.

OVERLAP NOTE (kept separate per port plan): practice_center.py (Wave 1)
is the dedicated Practice Center screen covering the drill engine;
this screen keeps the web-faithful development-hub view -- per-player
practice controls alongside training programs, positional training, the
seasonal offseason panel, and dev analytics.
"""
from datetime import date

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton,
    QComboBox, QSpinBox, QGroupBox, QScrollArea, QMessageBox, QRadioButton,
    QButtonGroup, QLineEdit, QCheckBox, QFrame,
)
import importlib  # R18: deferred Tk-module imports use importlib.import_module
                  # (invisible to PyInstaller's static analysis).
from PySide6.QtCore import Qt

from .base import (BaseScreen, clear_layout, cross_link_row, pos_pill,
                   team_accent, user_team)
from .spice import (heatmap_panel, initials_disc, severity_pill,
                    sparkline_panel, tier_colour)
from ..widgets.attribute_bar import AttributeBar
from native_ui.wording import sentence
from native_ui.safe import safe_call
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_text


class DevelopmentScreen(BaseScreen):
    title = "Development"

    # Desktop vocabulary (web parity: web_ui/screens/development.py
    # _DEV_FOCUSES / _DEV_INTENSITIES).
    DEV_FOCUSES = [
        "Skating & Speed", "Shooting Accuracy", "Passing & Vision",
        "Defensive Positioning", "Physical Conditioning", "Mental Toughness",
        "Position-Specific Skills", "Hockey IQ Development",
    ]
    DEV_INTENSITIES = ["Light", "Standard", "Intensive"]

    # Desktop key-attribute groups (web parity: _DEV_KEY_ATTRS).
    DEV_KEY_ATTRS = {
        "C": ["skating", "passing", "faceoffs", "hockey_iq", "vision",
              "determination"],
        "LW": ["skating", "shooting", "passing", "checking", "determination",
               "endurance"],
        "RW": ["skating", "shooting", "passing", "checking", "determination",
               "endurance"],
        "D": ["skating", "defensive_awareness", "passing", "checking",
              "shot_blocking", "hockey_iq"],
        "G": ["goaltending", "reflexes", "positioning", "rebound_control",
              "composure", "focus"],
    }

    # ------------------------------------------------------------------
    # layout
    # ------------------------------------------------------------------
    def _build_body(self):
        self._layout.addLayout(cross_link_row(self, [
            ("Practice Center", "practice_center"),
            ("Offseason programs", "offseason_programs"),
            ("Season goals", "season_goals")]))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        content = QWidget()
        self._content = QVBoxLayout(content)
        self._content.setSpacing(12)
        # Summary strip + two columns: eight full-width form
        # sections read as sparse walls with a void on the right
        # half of every row at desktop widths.
        self._summary = QLabel("")
        self._summary.setWordWrap(True)
        self._summary.setObjectName("tile")
        style_text(self._summary, "text_soft", 13, 600)
        self._content.addWidget(self._summary)
        self._pipeline_host = QWidget()
        self._pipeline_lay = QHBoxLayout(self._pipeline_host)
        self._pipeline_lay.setContentsMargins(0, 0, 0, 0)
        self._pipeline_lay.setSpacing(8)
        self._content.addWidget(self._pipeline_host)
        # Who has a chance in front of him, and who took it.
        self._chance_host = QGroupBox()
        self._chance_host.setProperty("untitled", "true")
        chance_lay = QVBoxLayout(self._chance_host)
        chance_lay.setSpacing(8)
        head = QLabel("Taking their chance")
        head.setObjectName("panel-title")
        chance_lay.addWidget(head)
        chance_lay.addWidget(self._dim(
            "Playing above his level makes a player better and lifts his "
            "potential, most of all after a call-up or in a bigger role. "
            "Judged against what players with his rating produce, about "
            "every 10 games.", 12))
        self._chance_list = self._list_widget(self._chance_host)
        self._content.addWidget(self._chance_host)
        cols = QHBoxLayout()
        cols.setSpacing(12)
        self._col_left = QVBoxLayout()
        self._col_left.setSpacing(12)
        self._col_right = QVBoxLayout()
        self._col_right.setSpacing(12)
        cols.addLayout(self._col_left, 1)
        cols.addLayout(self._col_right, 1)
        self._content.addLayout(cols)
        self._section_count = 0
        scroll.setWidget(content)
        self._layout.addWidget(scroll, 1)

        # Section shells; dynamic content is rebuilt in refresh().
        self._programs_box = self._make_section("ACTIVE TRAINING PROGRAMS")
        self._assign_box = self._make_section(
            "ASSIGN TRAINING PROGRAM",
            "per-player focus + intensity")
        self._practice_box = self._make_section(
            "PRACTICE CENTER", "per-player drills")
        self._pos_box = self._make_section(
            "POSITIONAL TRAINING", "train a new position")
        self._off_box = self._make_section(
            "OFFSEASON PROGRAMS", "summer focuses")
        self._analytics_box = self._make_section(
            "DEVELOPMENT ANALYTICS", "team overview + per-player focus")
        self._authority_box = self._make_section(
            "DEVELOPMENT AUTHORITY",
            "one ledger: monthly / pipeline / star / practice points "
            "share a season budget under the potential ceiling; the "
            "yearly curve settles against it")
        self._prospects_box = self._make_section(
            "PROSPECT WATCHLIST", "age 23 and under")

        self._programs_list = self._list_widget(self._programs_box)
        self._build_assign_form(self._assign_box)
        self._build_practice_form(self._practice_box)
        self._build_position_form(self._pos_box)
        self._off_list = self._list_widget(self._off_box)
        self._build_analytics_form(self._analytics_box)
        self._authority_list = self._list_widget(self._authority_box)
        self._prospects_list = self._list_widget(self._prospects_box)
        # Stretch at each column's foot, or the first section in
        # the shorter column balloons to fill the scroll height.
        self._col_left.addStretch(1)
        self._col_right.addStretch(1)

        self._analytics = {"overview": {}, "positions": [],
                           "age_bands": [], "players": []}
        self._programs = []
        self._all_players = []  # (player, squad) for dropdowns
        self._status = QLabel("")
        style_text(self._status, "warn", 13)
        self._status.setWordWrap(True)
        self._layout.addWidget(self._status)

    def _make_section(self, title, sub=""):
        grp = QGroupBox()
        grp.setProperty("untitled", "true")
        lay = QVBoxLayout(grp)
        lay.setSpacing(8)
        head = QLabel(sentence(title))
        head.setObjectName("panel-title")
        lay.addWidget(head)
        if sub:
            note = QLabel(sub)
            style_text(note, "faint", 12)
            lay.addWidget(note)
        # Alternate columns, balancing form-heavy left against
        # list-heavy right.
        target = (self._col_left if self._section_count % 2 == 0
                  else self._col_right)
        self._section_count += 1
        target.addWidget(grp)
        return grp

    @staticmethod
    def _list_widget(box):
        """Container layout inside a section for rebuilt content."""
        holder = QWidget()
        lay = QVBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        box.layout().addWidget(holder)
        return lay

    @staticmethod
    def _clear(lay):
        clear_layout(lay)

    def _dim(self, text, size=13):
        lbl = QLabel(text)
        style_text(lbl, "muted", size)
        lbl.setWordWrap(True)
        return lbl

    # ------------------------------------------------------------------
    # game access
    # ------------------------------------------------------------------
    def _gm_team(self):
        """(game_manager, user team) -- web parity: _batchd_gm_team."""
        try:
            gm = getattr(self.game, "game_manager", None)
            team = (getattr(gm, "user_team", None)
                    if gm is not None else None)
            if team is None:
                team = getattr(self.game, "user_team", None)
            return gm, team
        except Exception:
            return None, None

    def _squads(self):
        """(roster, ahl, prospects) -- web parity: _batchd_squads."""
        _gm, team = self._gm_team()
        out = []
        for attr in ("roster", "ahl_roster", "prospects"):
            try:
                out.append(list(getattr(team, attr, None) or []))
            except Exception:
                out.append([])
        return out

    def _engine(self):
        """Shared PracticeEngine, or None when the module can't load."""
        eng = getattr(self, "_practice_engine", None)
        if eng is not None:
            return eng
        for src in (self.game,
                    getattr(self.game, "game_manager", None)):
            if src is None:
                continue
            try:
                eng = getattr(src, "practice_engine", None)
            except Exception:
                eng = None
            if eng is not None:
                self._practice_engine = eng
                return eng
        try:
            PracticeEngine = importlib.import_module("enhanced_practice_system").PracticeEngine
            eng = PracticeEngine()
            self._practice_engine = eng
            try:
                if self.game is not None:
                    self.game.practice_engine = eng
            except Exception:
                pass
            return eng
        except Exception:
            return None

    @staticmethod
    def _enums():
        """(PracticeType, PracticeIntensity) or (None, None)."""
        try:
            PracticeType = importlib.import_module("enhanced_practice_system").PracticeType
            PracticeIntensity = importlib.import_module("enhanced_practice_system").PracticeIntensity
            return PracticeType, PracticeIntensity
        except Exception:
            return None, None

    @staticmethod
    def _ovr(p):
        from .base import _ovr
        return _ovr(p)

    @staticmethod
    def _pos_str(p):
        from .base import player_pos
        return player_pos(p)

    def _find_player(self, pid):
        """Player object across the user's squads, or None."""
        _, roster, ahl, prospects = (None, *self._squads())
        for p in list(roster) + list(ahl) + list(prospects):
            try:
                if str(getattr(p, "id", None)) == str(pid):
                    return p
            except Exception:
                continue
        return None

    def _player_team(self, team, player):
        """The club whose coaching staff runs a drill -- web parity:
        _batchd_player_team."""
        try:
            gm = getattr(self.game, "game_manager", None)
            league = getattr(gm, "league", None) \
                or getattr(self.game, "league", None)
            for t in list(getattr(league, "teams", None) or []):
                try:
                    for lst in (getattr(t, "roster", None),
                                getattr(t, "ahl_roster", None),
                                getattr(t, "prospects", None)):
                        if player in (lst or []):
                            return t
                except Exception:
                    continue
        except Exception:
            pass
        return team

    def _fill_player_combo(self, combo):
        """Fill with all squad players; injured options are disabled.

        Web parity: injured players are excluded from practice/position
        forms and disabled in every player select.
        """
        combo.clear()
        for p, squad in self._all_players:
            try:
                name = getattr(p, "full_name", "?")
                label = (f"{name} ({self._pos_str(p)}) · "
                         f"Age {getattr(p, 'age', '?')} · {squad}")
                injured = bool(getattr(p, "is_injured", False))
                if injured:
                    label += " · INJURED"
                combo.addItem(label, p)
                if injured:
                    combo.model().item(
                        combo.count() - 1).setEnabled(False)
            except Exception:
                continue

    # ------------------------------------------------------------------
    # section: active training programs
    # ------------------------------------------------------------------
    def _load_programs(self):
        """Merge program sources, de-duplicated by normalized player id.

        Web parity: get_development() merges live.training_programs,
        gm.training_programs, and enhanced_practice_system's
        ACTIVE_TRAINING_PROGRAMS.
        """
        sources = []
        gm, _team = self._gm_team()
        try:
            sources.append(getattr(self.game, "training_programs", None))
        except Exception:
            pass
        if gm is not None:
            try:
                sources.append(getattr(gm, "training_programs", None))
            except Exception:
                pass
        try:
            ACTIVE_TRAINING_PROGRAMS = importlib.import_module("enhanced_practice_system").ACTIVE_TRAINING_PROGRAMS
            sources.append(ACTIVE_TRAINING_PROGRAMS)
        except Exception:
            pass
        programs = {}
        for src in sources:
            if not isinstance(src, dict):
                continue
            for pid, prog in src.items():
                if not isinstance(prog, dict):
                    continue
                norm = str(pid)
                if norm in programs:
                    continue
                programs[norm] = (pid, prog)
        entries = []
        for norm, (pid, prog) in programs.items():
            player = self._find_player(pid)
            if player is None:
                continue    # another club's program
            entries.append({
                "pid": norm,
                "player": player,
                "name": (getattr(player, "full_name", "?") if player
                         else str(prog.get("player_name") or "?")),
                "focus": str(prog.get("focus") or "—"),
                "intensity": str(prog.get("intensity") or "—"),
                "assigned": self._date_str(prog.get("assigned")),
            })
        entries.sort(key=lambda e: (e["name"] or "").lower())
        return entries

    @staticmethod
    def _date_str(d):
        try:
            return d.strftime("%b %d, %Y")
        except Exception:
            return str(d) if d is not None else ""

    def _refresh_programs(self):
        self._clear(self._programs_list)
        self._programs = self._load_programs()
        if not self._programs:
            self._programs_list.addWidget(
                self._dim("No active training programs. Why: nobody is on a per-player focus right now. Next step: assign one in the Assign Training Program panel — focus + intensity, then it runs weekly."))
            return
        count = QLabel(f"{len(self._programs)} active program(s)")
        count.setObjectName("section-header")
        self._programs_list.addWidget(count)
        for entry in self._programs:
            card = QFrame()
            card.setObjectName("tile")
            lay = QHBoxLayout(card)
            info = QVBoxLayout()
            nm = QLabel(entry["name"])
            style_text(nm, "text_strong", 14, 700)
            info.addWidget(nm)
            tags = QLabel(f"{entry['focus']} · {entry['intensity']}"
                          + (f" · since {entry['assigned']}"
                             if entry["assigned"] else ""))
            style_text(tags, "muted", 12)
            tags.setWordWrap(True)
            info.addWidget(tags)
            lay.addLayout(info, 1)
            cancel = QPushButton("Cancel Program")
            style_text(cancel, "danger_light", None, None, extra=f"background-color: {TOKENS['danger_bg']}; border: none; border-radius: 6px; padding: 8px 14px;")
            cancel.setCursor(Qt.PointingHandCursor)
            cancel.clicked.connect(
                lambda _c=False, pid=entry["pid"]:
                self._cancel_program(pid))
            lay.addWidget(cancel)
            self._programs_list.addWidget(card)

    def _cancel_program(self, pid):
        if self._mp_host_only("Training Program"):
            return
        removed = False
        gm, _team = self._gm_team()
        try:
            ACTIVE_TRAINING_PROGRAMS = importlib.import_module("enhanced_practice_system").ACTIVE_TRAINING_PROGRAMS
            sources = [ACTIVE_TRAINING_PROGRAMS]
        except Exception:
            sources = []
        if gm is not None:
            try:
                sources.append(getattr(gm, "training_programs", None))
            except Exception:
                pass
        try:
            sources.append(getattr(self.game, "training_programs", None))
        except Exception:
            pass
        for src in sources:
            if not isinstance(src, dict):
                continue
            for key in (pid, str(pid)):
                if key in src:
                    src.pop(key, None)
                    removed = True
        player = self._find_player(pid)
        name = getattr(player, "full_name", "?") if player else "?"
        modal.information(
            self, "Training Program",
            f"{name}'s training program "
            f"{'cancelled' if removed else 'was not active'}.")
        self.refresh()

    # ------------------------------------------------------------------
    # section: assign training program
    # ------------------------------------------------------------------
    def _build_assign_form(self, box):
        lay = box.layout()
        row = QHBoxLayout()
        row.addWidget(QLabel("Player"))
        self._assign_player = QComboBox()
        self._assign_player.setMinimumWidth(320)
        self._assign_player.currentIndexChanged.connect(
            self._update_assign_note)
        row.addWidget(self._assign_player, 1)
        lay.addLayout(row)

        focus_grp = QGroupBox("Training Focus")
        fgrid = QGridLayout(focus_grp)
        self._focus_btns = QButtonGroup(self)
        for i, f in enumerate(self.DEV_FOCUSES):
            rb = QRadioButton(f.replace("&", "&&"))  # & = mnemonic
            if i == 0:
                rb.setChecked(True)
            rb.toggled.connect(self._update_assign_note)
            self._focus_btns.addButton(rb, i)
            fgrid.addWidget(rb, i // 2, i % 2)
        lay.addWidget(focus_grp)

        int_grp = QGroupBox("Intensity")
        irow = QHBoxLayout(int_grp)
        self._int_btns = QButtonGroup(self)
        for i, iv in enumerate(self.DEV_INTENSITIES):
            rb = QRadioButton(iv)
            if iv == "Standard":
                rb.setChecked(True)
            self._int_btns.addButton(rb, i)
            irow.addWidget(rb)
        lay.addWidget(int_grp)

        btn_row = QHBoxLayout()
        self._assign_btn = QPushButton("Assign Training Program")
        self._assign_btn.setObjectName("primary-btn")
        self._assign_btn.setCursor(Qt.PointingHandCursor)
        self._assign_btn.clicked.connect(self._assign_program)
        btn_row.addWidget(self._assign_btn)
        btn_row.addStretch()
        self._assign_note = self._dim("", 12)
        lay.addWidget(self._assign_note)
        lay.addLayout(btn_row)

    def _training_read(self, player, practice_type):
        """Who runs it, what it builds and whether there's room, or None."""
        try:
            read = importlib.import_module(
                "enhanced_practice_system").training_read
            return read(player, practice_type,
                        self._player_team(self._gm_team()[1], player))
        except Exception:
            return None

    def _focus_text(self, player, focus):
        """The same, in lines, for a program focus."""
        try:
            ptype = importlib.import_module(
                "enhanced_practice_system").FOCUS_TO_PRACTICE_TYPE[focus]
        except Exception:
            return ""
        read = self._training_read(player, ptype)
        if read is None:
            return ""
        return (f"Builds {read['trains']}.\nRun by {read['coach']}.\n"
                f"{read['room']}")

    def _update_assign_note(self, _idx=None):
        if not hasattr(self, "_assign_note"):
            return      # the form is still being built
        player = self._assign_player.currentData()
        if player is None:
            self._assign_note.setText("")
            return
        eng = self._engine()
        fatigue = "?"
        if eng is not None:
            try:
                fatigue = eng.get_player_history(
                    getattr(player, "id", None)).current_fatigue
            except Exception:
                fatigue = "?"
        focus = self.DEV_FOCUSES[max(0, self._focus_btns.checkedId())]
        self._assign_note.setText(
            f"{self._focus_text(player, focus)}\n"
            f"Fatigue {fatigue}% · Program runs weekly for 30 days; "
            "a first session runs immediately.".lstrip())

    def _assign_program(self):
        """Web parity: /api/development/assign-program op -- records the
        program (gm.training_programs + ACTIVE_TRAINING_PROGRAMS) and runs
        a real first session immediately (desktop parity with
        _assign_training_confirmed)."""
        player = self._assign_player.currentData()
        if player is None:
            modal.warning(self, "Assign Program",
                                "Pick a player first.")
            return
        focus = self.DEV_FOCUSES[self._focus_btns.checkedId()] \
            if self._focus_btns.checkedId() >= 0 else ""
        intensity_label = self.DEV_INTENSITIES[self._int_btns.checkedId()] \
            if self._int_btns.checkedId() >= 0 else "Standard"
        if not focus:
            modal.warning(self, "Assign Program",
                                "Pick a training focus.")
            return
        try:
            FOCUS_TO_PRACTICE_TYPE = importlib.import_module("enhanced_practice_system").FOCUS_TO_PRACTICE_TYPE
            INTENSITY_LABEL_TO_ENUM = importlib.import_module("enhanced_practice_system").INTENSITY_LABEL_TO_ENUM
            ACTIVE_TRAINING_PROGRAMS = importlib.import_module("enhanced_practice_system").ACTIVE_TRAINING_PROGRAMS
        except Exception as e:
            modal.warning(self, "Assign Program",
                                f"Training system unavailable: {e}")
            return
        if focus not in FOCUS_TO_PRACTICE_TYPE:
            modal.warning(self, "Assign Program",
                                f"Unknown focus: {focus}")
            return
        if intensity_label not in INTENSITY_LABEL_TO_ENUM:
            modal.warning(self, "Assign Program",
                                f"Unknown intensity: {intensity_label}")
            return
        if self._mp_send_or_warn("Assign Program", "set_practice", {
                "focus": focus, "intensity": intensity_label,
                "player_ids": [str(getattr(player, "id", ""))]}):
            return
        ptype = FOCUS_TO_PRACTICE_TYPE[focus]
        pint = INTENSITY_LABEL_TO_ENUM[intensity_label]
        engine = self._engine()
        if engine is None:
            modal.warning(self, "Assign Program",
                                "Practice engine unavailable.")
            return
        try:
            can, why = engine.can_practice(player, ptype, pint)
        except Exception as e:
            modal.warning(self, "Assign Program",
                                f"Cannot check eligibility: {e}")
            return
        if not can:
            modal.warning(self, "Cannot Assign", str(why))
            return
        gm, _team = self._gm_team()
        try:
            prog = {
                "focus": focus,
                "intensity": intensity_label,
                "assigned": (getattr(self.game, "current_date", None)
                             or date.today()),
                "player_name": getattr(player, "full_name", "?"),
            }
            pkey = getattr(player, "id", None)
            ACTIVE_TRAINING_PROGRAMS[pkey] = prog
            if gm is not None:
                if not getattr(gm, "training_programs", None):
                    gm.training_programs = {}
                gm.training_programs[pkey] = prog
            # First session runs immediately, with the club's own coaches
            # like Run Single Session.
            session = engine.execute_practice(player, ptype, pint, 60, 12,
                                              team=_team)
            modal.information(
                self, "Training Program Assigned",
                f"{getattr(player, 'full_name', 'Player')} assigned to "
                f"{focus} ({intensity_label}).\nFirst session: "
                f"+{getattr(session, 'skill_gain', 0):.2f} skill, "
                f"+{getattr(session, 'fatigue_cost', 0)}% fatigue.")
        except Exception as e:
            modal.warning(self, "Assign Program",
                                f"Failed: {e}")
        self.refresh()

    # ------------------------------------------------------------------
    # section: practice center (per-player drills)
    # ------------------------------------------------------------------
    def _build_practice_form(self, box):
        lay = box.layout()
        row = QHBoxLayout()
        row.addWidget(QLabel("Player"))
        self._prac_player = QComboBox()
        self._prac_player.setMinimumWidth(220)
        row.addWidget(self._prac_player, 1)
        row.addWidget(QLabel("Drill"))
        self._prac_drill = QComboBox()
        row.addWidget(self._prac_drill, 1)
        row.addWidget(QLabel("Intensity"))
        self._prac_intensity = QComboBox()
        row.addWidget(self._prac_intensity, 1)
        lay.addLayout(row)

        # Trains + cost/eligibility preview (live, updated on every change)
        prev = QGridLayout()
        prev.addWidget(QLabel("Trains"), 0, 0)
        self._prac_trains = self._dim("", 12)
        prev.addWidget(self._prac_trains, 0, 1)
        prev.addWidget(QLabel("Run by"), 1, 0)
        self._prac_coach_lbl = self._dim("", 12)
        prev.addWidget(self._prac_coach_lbl, 1, 1)
        prev.addWidget(QLabel("Room to grow"), 2, 0)
        self._prac_room = self._dim("", 12)
        prev.addWidget(self._prac_room, 2, 1)
        prev.addWidget(QLabel("Cost"), 3, 0)
        self._prac_cost = self._dim("", 12)
        prev.addWidget(self._prac_cost, 3, 1)
        prev.addWidget(QLabel("Eligibility"), 4, 0)
        self._prac_elig = QLabel("")
        style_text(self._prac_elig, None, 13, 700)
        self._prac_elig.setWordWrap(True)
        prev.addWidget(self._prac_elig, 4, 1)
        prev.setColumnStretch(1, 1)
        lay.addLayout(prev)
        self._prac_current = self._dim("", 12)
        lay.addWidget(self._prac_current)

        sched = QHBoxLayout()
        sched.addWidget(QLabel("Sessions per week"))
        self._prac_per_week = QSpinBox()
        self._prac_per_week.setRange(1, 7)
        self._prac_per_week.setValue(3)
        sched.addWidget(self._prac_per_week)
        sched.addWidget(QLabel("Weeks"))
        self._prac_weeks = QSpinBox()
        self._prac_weeks.setRange(1, 12)
        self._prac_weeks.setValue(4)
        sched.addWidget(self._prac_weeks)
        sched.addStretch()
        lay.addLayout(sched)

        btns = QHBoxLayout()
        self._prac_run = QPushButton("Run Single Session")
        self._prac_run.setObjectName("primary-btn")
        self._prac_run.setCursor(Qt.PointingHandCursor)
        self._prac_sched = QPushButton("Start Schedule")
        self._prac_stop = QPushButton("Stop Schedule")
        style_text(self._prac_stop, "danger_light", None, None, extra=f"background-color: {TOKENS['danger_bg']}; border: none; border-radius: 6px; padding: 8px 14px;")
        self._prac_coach = QPushButton("Coach Runs Practice")
        style_text(self._prac_coach, "text_strong", None, None, extra=f"background-color: {TOKENS['accent']}; border: none; border-radius: 6px; padding: 8px 14px;")
        for b in (self._prac_run, self._prac_sched, self._prac_stop,
                  self._prac_coach):
            b.setCursor(Qt.PointingHandCursor)
        self._prac_run.clicked.connect(self._practice_run)
        self._prac_sched.clicked.connect(self._practice_schedule)
        self._prac_stop.clicked.connect(self._practice_stop)
        self._prac_coach.clicked.connect(self._coach_runs_practice)
        for b in (self._prac_run, self._prac_sched, self._prac_stop,
                  self._prac_coach):
            btns.addWidget(b)
        btns.addStretch()
        lay.addLayout(btns)

        # Live eligibility preview updates on every change.
        for combo in (self._prac_player, self._prac_drill,
                      self._prac_intensity):
            combo.currentIndexChanged.connect(self._update_practice_preview)

    def _practice_catalog(self):
        """(drills, intensities, fatigue_costs) -- web parity:
        _dev_practice_catalog."""
        PracticeType, PracticeIntensity = self._enums()
        engine = self._engine()
        if PracticeType is None or PracticeIntensity is None:
            return [], [], {}
        drills = []
        for pt in PracticeType:
            drills.append({
                "key": pt.value,
                "label": pt.value.replace("_", " ").title()
                .replace("Iq", "IQ"),
            })
        intensities = [pi.value for pi in PracticeIntensity]
        costs = {}
        if engine is not None:
            for pi in PracticeIntensity:
                try:
                    costs[pi.value] = engine._calculate_fatigue_cost(pi, 60)
                except Exception:
                    pass
        return drills, intensities, costs

    def _refresh_practice_catalog(self):
        drills, intensities, self._prac_costs = self._practice_catalog()
        keep_d = self._prac_drill.currentData()
        keep_i = self._prac_intensity.currentData()
        self._prac_drill.blockSignals(True)
        self._prac_intensity.blockSignals(True)
        self._prac_drill.clear()
        self._prac_intensity.clear()
        for d in drills:
            self._prac_drill.addItem(d["label"], d["key"])
        for iv in intensities:
            self._prac_intensity.addItem(
                iv[0].upper() + iv[1:], iv)
        if keep_d:
            idx = self._prac_drill.findData(keep_d)
            if idx >= 0:
                self._prac_drill.setCurrentIndex(idx)
        if keep_i:
            idx = self._prac_intensity.findData(keep_i)
            if idx >= 0:
                self._prac_intensity.setCurrentIndex(idx)
        else:
            # Default like the web: moderate
            idx = self._prac_intensity.findData("moderate")
            if idx >= 0:
                self._prac_intensity.setCurrentIndex(idx)
        self._prac_drill.blockSignals(False)
        self._prac_intensity.blockSignals(False)
        engine_ok = self._engine() is not None
        for b in (self._prac_run, self._prac_sched, self._prac_stop):
            b.setEnabled(engine_ok)
        if not engine_ok:
            self._prac_elig.setText(
                "Practice engine unavailable in this environment.")
            style_text(self._prac_elig, "warn", 13)

    def _update_practice_preview(self, _idx=None):
        """Live eligibility indicator (check/cross) on every change --
        calls engine.can_practice directly (side-effect-free)."""
        eng = self._engine()
        if eng is None:
            return
        PracticeType, PracticeIntensity = self._enums()
        player = self._prac_player.currentData()
        drill_key = self._prac_drill.currentData()
        int_key = self._prac_intensity.currentData()
        read = (self._training_read(player, PracticeType(str(drill_key)))
                if player is not None and drill_key is not None else None)
        read = read or {"trains": "—", "coach": "—", "room": "—"}
        self._prac_trains.setText(read["trains"])
        self._prac_coach_lbl.setText(read["coach"])
        self._prac_room.setText(read["room"])
        # Current schedule
        sched_txt = ""
        fatigue = "?"
        if player is not None:
            try:
                history = eng.get_player_history(getattr(player, "id", None))
                fatigue = int(getattr(history, "current_fatigue", 0) or 0)
                schedule = getattr(history, "current_schedule", None)
                if schedule:
                    try:
                        sched_txt = (
                            f"{schedule['type'].value.replace('_', ' ').title()} "
                            f"({schedule['intensity'].value}) - "
                            f"{schedule['sessions_remaining']} left")
                    except Exception:
                        sched_txt = "active"
            except Exception:
                pass
        self._prac_current.setText(
            f"Current schedule: {sched_txt}" if sched_txt else "")
        if player is None or drill_key is None or int_key is None:
            self._prac_elig.setText("")
            self._prac_cost.setText("")
            return
        cost = self._prac_costs.get(int_key) if hasattr(
            self, "_prac_costs") else None
        try:
            drill = PracticeType(str(drill_key))
            pint = PracticeIntensity(str(int_key))
            can, why = eng.can_practice(player, drill, pint)
            fatigue_cost = eng._calculate_fatigue_cost(pint, 60)
        except Exception as e:
            can, why, fatigue_cost = False, str(e), cost
        self._prac_cost.setText(
            f"+{fatigue_cost if fatigue_cost is not None else '?'}% "
            f"fatigue (now {fatigue}%)")
        if can:
            self._prac_elig.setText(f"✓ {why or 'Ready to practice'}")
            style_text(self._prac_elig, "good", 13, 700)
        else:
            self._prac_elig.setText(f"✗ {why or 'Unavailable.'}")
            style_text(self._prac_elig, "danger", 13, 700)

    def _practice_run(self):
        """Web parity: run_practice_session op -- one real per-player
        drill through the engine with coaching staff."""
        player = self._prac_player.currentData()
        if player is None:
            modal.warning(self, "Practice",
                                "Pick a player first.")
            return
        eng = self._engine()
        PracticeType, PracticeIntensity = self._enums()
        if eng is None or PracticeType is None:
            modal.warning(self, "Practice",
                                "Practice engine unavailable.")
            return
        try:
            drill = PracticeType(str(self._prac_drill.currentData()))
            pint = PracticeIntensity(str(self._prac_intensity.currentData()))
        except Exception as e:
            modal.warning(self, "Practice",
                                f"Unknown drill/intensity: {e}")
            return
        try:
            can, why = eng.can_practice(player, drill, pint)
        except Exception as e:
            modal.warning(self, "Practice", f"Cannot check: {e}")
            return
        if not can:
            modal.warning(self, "Cannot Practice", str(why))
            return
        if self._mp_send_or_warn("Practice", "practice_session", {
                "player_id": str(getattr(player, "id", "")),
                "practice_type": drill.value, "intensity": pint.value,
                "duration": 60, "trainer_quality": 10}):
            return
        try:
            gm, team = self._gm_team()
            coach_team = self._player_team(team, player)
            session = eng.execute_practice(
                player, drill, pint, 60, 10, team=coach_team)
            gains = ""
            try:
                bd = getattr(session, "breakdown", None) or {}
                coach = bd.get("coach_name") or ""
                gains = f" ({coach} ran it)" if coach else ""
            except Exception:
                pass
            modal.information(
                self, "Practice Complete",
                f"{getattr(player, 'full_name', 'Player')}: "
                f"{drill.value.replace('_', ' ').title()} "
                f"({pint.value}) complete{gains}. "
                f"+{getattr(session, 'skill_gain', 0):.2f} skill, "
                f"+{getattr(session, 'fatigue_cost', 0)}% fatigue.")
        except Exception as e:
            modal.warning(self, "Practice", f"Failed: {e}")
        self.refresh()

    def _practice_schedule(self):
        eng = self._engine()
        PracticeType, PracticeIntensity = self._enums()
        player = self._prac_player.currentData()
        if player is None:
            modal.warning(self, "Practice",
                                "Pick a player first.")
            return
        if eng is None or PracticeType is None:
            modal.warning(self, "Practice",
                                "Practice engine unavailable.")
            return
        try:
            drill = PracticeType(str(self._prac_drill.currentData()))
            pint = PracticeIntensity(str(self._prac_intensity.currentData()))
        except Exception as e:
            modal.warning(self, "Practice",
                                f"Unknown drill/intensity: {e}")
            return
        total = max(1, min(84, self._prac_per_week.value()
                           * self._prac_weeks.value()))
        if self._mp_send_or_warn("Practice", "start_practice_plan", {
                "player_id": str(getattr(player, "id", "")),
                "practice_type": drill.value, "intensity": pint.value,
                "total_sessions": total,
                "per_week": self._prac_per_week.value()}):
            return
        try:
            result = eng.schedule_practice(
                player, drill, pint, total,
                per_week=self._prac_per_week.value())
        except Exception as e:
            modal.warning(self, "Practice", f"Failed: {e}")
            return
        if getattr(result, "success", False):
            modal.information(self, "Practice Scheduled",
                                    str(getattr(result, "message",
                                                "Schedule started.")))
        else:
            modal.warning(self, "Schedule Failed",
                                str(getattr(result, "message",
                                            "Unknown error")))
        self.refresh()

    def _practice_stop(self):
        eng = self._engine()
        player = self._prac_player.currentData()
        if player is None or eng is None or self._mp_host_only("Practice"):
            return
        try:
            eng.stop_practice_schedule(player)
            modal.information(
                self, "Practice Stopped",
                f"{getattr(player, 'full_name', 'Player')}'s practice "
                "schedule stopped.")
        except Exception as e:
            modal.warning(self, "Practice", f"Failed: {e}")
        self.refresh()

    def _coach_runs_practice(self):
        """Headline button: weakness-targeted drills + fatigue-aware
        intensity for the whole roster via the real auto_resolve entry
        point -- the same call PracticeCenterScreen uses."""
        if self._mp_host_only("Coach Runs Practice"):
            return
        gm, team = self._gm_team()
        if team is None:
            modal.warning(self, "Coach Runs Practice",
                                "No game loaded.")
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

    # ------------------------------------------------------------------
    # section: positional training
    # ------------------------------------------------------------------
    def _build_position_form(self, box):
        lay = box.layout()
        row = QHBoxLayout()
        row.addWidget(QLabel("Player"))
        self._pos_player = QComboBox()
        self._pos_player.setMinimumWidth(320)
        self._pos_player.currentIndexChanged.connect(self._render_pos_fam)
        row.addWidget(self._pos_player, 1)
        lay.addLayout(row)

        lay.addWidget(QLabel("Familiarity"))
        self._pos_fam = QWidget()
        self._pos_fam_lay = QVBoxLayout(self._pos_fam)
        self._pos_fam_lay.setContentsMargins(0, 0, 0, 0)
        self._pos_fam_lay.setSpacing(6)
        self._pos_target_btns = QButtonGroup(self)
        lay.addWidget(self._pos_fam)

        self._pos_note = self._dim(
            "Young, high-IQ players learn fastest. Diminishing returns "
            "near 100.", 12)
        lay.addWidget(self._pos_note)

        self._pos_train_btn = QPushButton("Start Weekly Training")
        self._pos_train_btn.setObjectName("primary-btn")
        self._pos_train_btn.setCursor(Qt.PointingHandCursor)
        self._pos_train_btn.clicked.connect(self._position_train)
        self._pos_stop_btn = QPushButton("Stop Training")
        self._pos_stop_btn.setCursor(Qt.PointingHandCursor)
        self._pos_stop_btn.clicked.connect(self._position_stop)
        row = QHBoxLayout()
        row.addWidget(self._pos_train_btn)
        row.addWidget(self._pos_stop_btn)
        row.addStretch()
        lay.addLayout(row)

    def _render_pos_fam(self, _idx=None):
        self._clear(self._pos_fam_lay)
        for btn in list(self._pos_target_btns.buttons()):
            self._pos_target_btns.removeButton(btn)
        player = self._pos_player.currentData()
        self._pos_stop_btn.setEnabled(
            bool(getattr(player, "position_training_target", "")))
        if player is None:
            self._pos_fam_lay.addWidget(
                self._dim("No player selected.", 12))
            return
        try:
            import position_training as _pt
        except Exception as e:
            self._pos_fam_lay.addWidget(
                self._dim(f"Position training unavailable: {e}", 12))
            return
        try:
            primary = str(getattr(player, "primary_position", "") or "")
            try:
                pp = getattr(player, "primary_position", None)
                primary = (pp.value if hasattr(pp, "value") else primary)
            except Exception:
                pass
            eligible = _pt.eligible_training_positions(player)
            target = str(
                getattr(player, "position_training_target", "") or "")
        except Exception as e:
            self._pos_fam_lay.addWidget(
                self._dim(f"Could not load familiarity: {e}", 12))
            return
        if not eligible:
            self._pos_note.setText("Goalies cannot train skater positions.")
            self._pos_fam_lay.addWidget(
                self._dim("No trainable positions.", 12))
            return
        self._pos_note.setText(
            f"Primary {primary}. One session now, then one a week until he "
            "knows the position. Young, high-IQ players learn fastest, and "
            "a good head coach or skills coach helps.")
        for pos in eligible:
            try:
                v = float(_pt.get_familiarity(player, pos))
            except Exception:
                v = 0.0
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            rb = QRadioButton(pos)
            if target == pos:
                rb.setChecked(True)
            self._pos_target_btns.addButton(rb)
            rl.addWidget(rb)
            bar = AttributeBar("", v)
            rl.addWidget(bar, 1)
            badge = QLabel("Training" if target == pos else "")
            style_text(badge, "accent", 11, 700)
            rl.addWidget(badge)
            self._pos_fam_lay.addWidget(row)

    def _position_train(self):
        """Web parity: assign_position_training op -- one real session
        toward the target position, persisted on
        player.position_familiarity."""
        if self._mp_host_only("Positional Training"):
            return
        player = self._pos_player.currentData()
        if player is None:
            modal.warning(self, "Positional Training",
                                "Pick a player first.")
            return
        btn = self._pos_target_btns.checkedButton()
        target = btn.text() if btn is not None else ""
        if not target:
            modal.warning(self, "Positional Training",
                                "Pick a target position.")
            return
        try:
            import position_training as _pt
        except Exception as e:
            modal.warning(self, "Positional Training",
                                f"Position training unavailable: {e}")
            return
        try:
            eligible = _pt.eligible_training_positions(player)
        except Exception as e:
            modal.warning(self, "Positional Training",
                                f"Could not check eligibility: {e}")
            return
        if target.upper() not in [str(x).upper() for x in eligible]:
            modal.warning(
                self, "Positional Training",
                f"{target} is not a trainable position for this player.")
            return
        gm, team = self._gm_team()
        try:
            today = (getattr(self.game, "current_date", None)
                     or getattr(gm, "current_date", None))
            if _pt.trained_today(player, today):
                modal.information(
                    self, "Positional Training",
                    f"{getattr(player, 'full_name', 'He')} already had a "
                    "session today. Advance a day first.")
                return
            old_fam = _pt.get_familiarity(player, target)
            from coach_practice import position_teaching
            cq = position_teaching(team)
            new_fam, gain = _pt.train_position(
                player, target, cq, on_date=today)
            if new_fam < 99.5:
                _pt.start_position_training(player, target)
            modal.information(
                self, "Positional Training",
                f"{getattr(player, 'full_name', 'Player')}: {target} "
                f"familiarity {old_fam:.0f} → {new_fam:.0f} "
                f"(+{gain:.1f} this session)."
                + (" He'll work on it every week."
                   if new_fam < 99.5 else ""))
        except Exception as e:
            modal.warning(self, "Positional Training",
                                f"Failed: {e}")
        self.refresh()

    def _position_stop(self):
        player = self._pos_player.currentData()
        if player is None or self._mp_host_only("Positional Training"):
            return
        import position_training as _pt
        _pt.stop_position_training(player)
        self._render_pos_fam()

    # ------------------------------------------------------------------
    # section: offseason programs (inline panel, seasonal)
    # ------------------------------------------------------------------
    def _offseason_gate(self):
        """Web parity: _dev_offseason -- assignable Jun-Aug."""
        try:
            import offseason_programs as _osp
            gm, _team = self._gm_team()
            game_date = (getattr(self.game, "current_date", None)
                         or getattr(gm, "current_date", None)
                         or date.today())
            return {"assignable": bool(_osp.is_offseason(game_date)),
                    "month": int(getattr(game_date, "month", 0) or 0)}
        except Exception:
            return {"assignable": False, "month": 0}

    def _refresh_offseason(self):
        self._clear(self._off_list)
        gate = self._offseason_gate()
        if not gate["assignable"]:
            self._off_list.addWidget(self._dim(
                "Offseason programs unlock June–August. Assign one focus "
                "per player for the summer; weekly development runs "
                "July–August and shows up in camp reports.", 13))
            return
        try:
            import offseason_programs as _osp
        except Exception as e:
            self._off_list.addWidget(
                self._dim(f"Offseason module unavailable: {e}", 12))
            return
        row = QHBoxLayout()
        row.addWidget(QLabel("Player"))
        self._off_player = QComboBox()
        self._off_player.setMinimumWidth(220)
        row.addWidget(self._off_player, 1)
        row.addWidget(QLabel("Focus"))
        self._off_focus = QComboBox()
        for f in self.DEV_FOCUSES:
            self._off_focus.addItem(f)
        row.addWidget(self._off_focus, 1)
        row.addWidget(QLabel("Intensity"))
        self._off_int = QComboBox()
        for iv in self.DEV_INTENSITIES:
            self._off_int.addItem(iv)
        self._off_int.setCurrentText("Standard")
        row.addWidget(self._off_int, 1)
        form = QWidget()
        form.setLayout(row)
        self._off_list.addWidget(form)

        self._off_note = self._dim("", 12)
        self._off_list.addWidget(self._off_note)
        self._fill_player_combo(self._off_player)
        for combo in (self._off_player, self._off_focus):
            combo.currentIndexChanged.connect(self._update_offseason_note)
        self._update_offseason_note()

        btns = QHBoxLayout()
        assign = QPushButton("Assign Summer Program")
        assign.setObjectName("primary-btn")
        assign.setCursor(Qt.PointingHandCursor)
        assign.clicked.connect(
            lambda: self._offseason_assign(_osp))
        clear = QPushButton("Clear Program")
        style_text(clear, "danger_light", None, None, extra=f"background-color: {TOKENS['danger_bg']}; border: none; border-radius: 6px; padding: 8px 14px;")
        clear.setCursor(Qt.PointingHandCursor)
        clear.clicked.connect(lambda: self._offseason_clear(_osp))
        btns.addWidget(assign)
        btns.addWidget(clear)
        btns.addStretch()
        bw = QWidget()
        bw.setLayout(btns)
        self._off_list.addWidget(bw)

    def _update_offseason_note(self, _idx=None):
        player = getattr(self, "_off_player", None)
        note = getattr(self, "_off_note", None)
        if player is None or note is None:
            return
        try:
            import offseason_programs as _osp
            p = player.currentData()
            osp = _osp.get_offseason_program(p) if p else None
            lines = [self._focus_text(p, self._off_focus.currentText())
                     if p else ""]
            if isinstance(osp, dict):
                lines.insert(0, f"Set now: {osp.get('focus')} "
                                f"({osp.get('intensity')})")
            note.setText("\n".join(lines))
        except Exception:
            note.setText("")

    def _offseason_assign(self, _osp):
        player = self._off_player.currentData()
        if player is None:
            modal.warning(self, "Offseason Program",
                                "Pick a player first.")
            return
        gm, _team = self._gm_team()
        game_date = (getattr(self.game, "current_date", None)
                     or getattr(gm, "current_date", None)
                     or date.today())
        if not _osp.is_offseason(game_date):
            modal.warning(
                self, "Offseason Program",
                "Offseason programs can only be assigned June–August.")
            return
        try:  # MP client: host applies it (S2-2)
            if self._mp_route("set_offseason_program", {
                    "player_id": str(getattr(player, "id", "")),
                    "focus": self._off_focus.currentText(),
                    "intensity": self._off_int.currentText()},
                    team=_team):
                modal.information(
                    self, "Offseason Program",
                    "Sent to the host — applies after the next sync.")
                return
        except Exception as exc:
            modal.warning(self, "Offseason Program",
                                f"Could not send to host: {exc}")
            return
        try:
            ok, msg = _osp.assign_offseason_program(
                player, self._off_focus.currentText(),
                self._off_int.currentText(), on_date=game_date)
        except Exception as e:
            ok, msg = False, str(e)
        if ok:
            modal.information(self, "Offseason Program", str(msg))
        else:
            modal.warning(self, "Offseason Program",
                                str(msg or "Failed."))
        self.refresh()

    def _offseason_clear(self, _osp):
        player = self._off_player.currentData()
        if player is None:
            return
        try:  # MP client: host applies it (S2-2)
            _gm2, _team2 = self._gm_team()
            if self._mp_route("set_offseason_program", {
                    "player_id": str(getattr(player, "id", "")),
                    "clear": True}, team=_team2):
                modal.information(
                    self, "Offseason Program",
                    "Sent to the host — clears after the next sync.")
                return
        except Exception as exc:
            modal.warning(self, "Offseason Program",
                                f"Could not send to host: {exc}")
            return
        try:
            _osp.clear_offseason_program(player)
            modal.information(
                self, "Offseason Program",
                f"{getattr(player, 'full_name', 'Player')}'s summer "
                "program cleared.")
        except Exception as e:
            modal.warning(self, "Offseason Program",
                                f"Failed: {e}")
        self.refresh()

    # ------------------------------------------------------------------
    # section: development analytics
    # ------------------------------------------------------------------
    def _build_analytics_form(self, box):
        lay = box.layout()
        self._an_overview = QHBoxLayout()
        lay.addLayout(self._an_overview)

        cards = QHBoxLayout()
        self._an_positions = QVBoxLayout()
        self._an_ages = QVBoxLayout()
        pos_card = QGroupBox("Position Analysis")
        pos_card.setLayout(self._an_positions)
        age_card = QGroupBox("Age Distribution")
        age_card.setLayout(self._an_ages)
        cards.addWidget(pos_card, 1)
        cards.addWidget(age_card, 1)
        lay.addLayout(cards)

        filt = QHBoxLayout()
        self._an_search = QLineEdit()
        self._an_search.setPlaceholderText("Search player…")
        self._an_search.textChanged.connect(
            lambda _t: self._render_analytics())
        filt.addWidget(self._an_search, 1)
        self._an_squad = QComboBox()
        for s in ("all", "NHL", "AHL", "Prospect"):
            self._an_squad.addItem("All squads" if s == "all" else s, s)
        self._an_squad.currentIndexChanged.connect(
            lambda _i: self._render_analytics())
        filt.addWidget(self._an_squad)
        self._an_recs = QCheckBox("Only players with recommendations")
        self._an_recs.stateChanged.connect(
            lambda _s: self._render_analytics())
        filt.addWidget(self._an_recs)
        lay.addLayout(filt)

        self._an_cards = QWidget()
        self._an_cards_lay = QVBoxLayout(self._an_cards)
        self._an_cards_lay.setContentsMargins(0, 0, 0, 0)
        self._an_cards_lay.setSpacing(10)
        lay.addWidget(self._an_cards)

    @staticmethod
    def _dev_pos_group(p):
        """Primary position -> desktop key-attribute group (web parity)."""
        try:
            pos = getattr(p, "primary_position", None)
            v = str(getattr(pos, "value", pos) or "").upper()
        except Exception:
            v = ""
        if v in ("C", "CENTER"):
            return "C"
        if v in ("LW", "LEFT_WING"):
            return "LW"
        if v in ("RW", "RIGHT_WING"):
            return "RW"
        if v in ("D", "LD", "RD", "DEFENSE", "DEFENCE", "DEFENSEMAN"):
            return "D"
        if v in ("G", "GOALIE", "GOALTENDER"):
            return "G"
        return "C"

    @staticmethod
    def _dev_grade(value):
        """100-scale letter grade (desktop's 20-scale grades x5)."""
        if value >= 90:
            return "A+"
        if value >= 80:
            return "A"
        if value >= 70:
            return "B+"
        if value >= 60:
            return "B"
        if value >= 50:
            return "C+"
        if value >= 40:
            return "C"
        return "D"

    @staticmethod
    def _focus_for(p, attr):
        """The program that builds this skill most in him."""
        eps = importlib.import_module("enhanced_practice_system")
        return max(eps.FOCUS_TO_PRACTICE_TYPE, key=lambda f: eps.drill_skills(
            p, eps.FOCUS_TO_PRACTICE_TYPE[f]).get(attr, 0.0))

    @staticmethod
    def _dev_recommendations(p, key_attrs):
        """Desktop _generate_recommendations parity: weakness-first,
        age and position aware, top 3 with HIGH/MED/LOW priority."""
        recs = []
        vals = []
        for attr in key_attrs:
            try:
                v = int(getattr(p, attr, 50) or 50)
            except Exception:
                v = 50
            vals.append((attr, v))
        vals.sort(key=lambda x: x[1])
        if vals:
            lowest_attr, lowest_val = vals[0]
            if lowest_val < 70:
                recs.append({
                    "area": lowest_attr.replace("_", " ").title(),
                    "reason": f"Currently {lowest_val}/100, below team "
                              "standard. Try "
                              + DevelopmentScreen._focus_for(p, lowest_attr),
                })
        try:
            age = int(getattr(p, "age", 26) or 26)
        except Exception:
            age = 26
        if age <= 20:
            recs.append({"area": "Intensive Training",
                         "reason": "Young age allows for rapid development"})
        elif age >= 30:
            recs.append({"area": "Maintenance Focus",
                         "reason": "Prevent attribute decline due to age"})
        if DevelopmentScreen._dev_pos_group(p) == "G":
            try:
                mt = int(getattr(p, "composure", 50) or 50)
            except Exception:
                mt = 50
            if mt < 75:
                recs.append({"area": "Mental Training",
                             "reason": "Critical for goalie consistency"})
        prios = ["HIGH", "MED", "LOW"]
        out = []
        for i, r in enumerate(recs[:3]):
            r = dict(r)
            r["priority"] = prios[i] if i < len(prios) else "LOW"
            out.append(r)
        return out

    def _shown_potential(self, p):
        """Centre of the scouted range shown everywhere else; the true
        ceiling stays hidden."""
        from .fog_display import pot_band
        _gm, team = self._gm_team()
        return float(pot_band(p, team=team)[1] or 50.0)

    def _load_analytics(self):
        """Web parity: api_development_analytics payload."""
        roster, ahl, prospects = self._squads()
        all_players = list(roster) + list(ahl) + list(prospects)
        total = len(all_players)
        overview = {
            "total_players": total,
            "avg_age": round(sum(getattr(p, "age", 0) or 0
                                 for p in all_players) / total, 1)
            if total else 0,
            "avg_potential": round(sum(self._shown_potential(p)
                                       for p in all_players) / total, 1)
            if total else 0,
        }
        pos_groups = {}
        for p in all_players:
            pos_groups.setdefault(self._dev_pos_group(p), []).append(p)
        positions = []
        for g in ("C", "LW", "RW", "D", "G"):
            ps = pos_groups.get(g, [])
            if not ps:
                continue
            positions.append({
                "position": g, "count": len(ps),
                "avg_potential": round(sum(self._shown_potential(p)
                                           for p in ps) / len(ps), 1),
            })
        age_bands = []
        for label, lo, hi in (("18-22", 18, 22), ("23-25", 23, 25),
                              ("26-29", 26, 29), ("30+", 30, 99)):
            n = sum(1 for p in all_players
                    if lo <= (getattr(p, "age", 0) or 0) <= hi)
            age_bands.append({"band": label, "count": n})
        ahl_ids = {id(p) for p in ahl}
        prospect_ids = {id(p) for p in prospects}
        players = []
        for p in all_players:
            try:
                g = self._dev_pos_group(p)
                key_attrs = self.DEV_KEY_ATTRS[g]
                attrs = []
                for attr in key_attrs:
                    try:
                        from game_classes import to_100_scale
                        v = int(to_100_scale(getattr(p, attr, 50)))
                    except Exception:
                        v = 50
                    attrs.append({
                        "name": attr.replace("_", " ").title(),
                        "value": v, "grade": self._dev_grade(v)})
                pid = id(p)
                players.append({
                    "id": getattr(p, "id", None),
                    "name": getattr(p, "full_name", "?"),
                    "position": self._pos_str(p),
                    "age": getattr(p, "age", "?"),
                    "overall": self._ovr(p),
                    "squad": ("AHL" if pid in ahl_ids
                              else "Prospect" if pid in prospect_ids
                              else "NHL"),
                    "key_attributes": attrs,
                    "recommendations": self._dev_recommendations(
                        p, key_attrs),
                })
            except Exception:
                continue
        players.sort(key=lambda e: (
            e.get("age") if isinstance(e.get("age"), int) else 99,
            -(e.get("overall") if isinstance(e.get("overall"), int)
               else 0)))
        return {"overview": overview, "positions": positions,
                "age_bands": age_bands, "players": players}

    def _refresh_analytics(self):
        self._analytics = self._load_analytics()
        self._clear(self._an_overview)
        o = self._analytics["overview"]
        for val, lbl in ((o.get("total_players", 0), "Total players"),
                         (o.get("avg_age", 0), "Average age"),
                         (o.get("avg_potential", 0), "Average potential")):
            stat = QVBoxLayout()
            v = QLabel(str(val))
            style_text(v, "text_strong", 22, 800)
            v.setAlignment(Qt.AlignCenter)
            l = QLabel(lbl)
            style_text(l, "muted", 11)
            l.setAlignment(Qt.AlignCenter)
            stat.addWidget(v)
            stat.addWidget(l)
            self._an_overview.addLayout(stat, 1)
        self._clear(self._an_positions)
        for p in self._analytics["positions"]:
            self._an_positions.addWidget(self._dim(
                f"{p['position']}: {p['count']} players · "
                f"Pot {p['avg_potential']}", 12))
        if not self._analytics["positions"]:
            self._an_positions.addWidget(self._dim("No data.", 12))
        self._clear(self._an_ages)
        tot = o.get("total_players") or 1
        for b in self._analytics["age_bands"]:
            self._an_ages.addWidget(self._dim(
                f"{b['band']}: {b['count']} players "
                f"({round(b['count'] / tot * 100)}%)", 12))
        self._render_analytics()

    def _render_analytics(self):
        """Filter pipeline over cached analytics (web parity)."""
        self._clear(self._an_cards_lay)
        d = self._analytics
        q = (self._an_search.text() or "").lower()
        squad = self._an_squad.currentData() or "all"
        only_recs = self._an_recs.isChecked()
        prio_colors = {"HIGH": TOKENS["danger"], "MED": TOKENS["warn"], "LOW": TOKENS["accent"]}
        shown = 0
        for p in d["players"]:
            if q and q not in (p["name"] or "").lower():
                continue
            if squad != "all" and p["squad"] != squad:
                continue
            if only_recs and not p["recommendations"]:
                continue
            if shown >= 40:
                break
            shown += 1
            card = QFrame()
            card.setObjectName("tile")
            cl = QVBoxLayout(card)
            head = QLabel(
                f"{p['name']} · {p['position']} · Age {p['age']} · "
                f"OVR {p['overall']} · {p['squad']}")
            style_text(head, "text_strong", 14, 700)
            head.setWordWrap(True)
            cl.addWidget(head)
            for a in p["key_attributes"]:
                bar = AttributeBar(
                    f"{a['name']} ({a['grade']})", a["value"])
                cl.addWidget(bar)
            if p["recommendations"]:
                recs = QVBoxLayout()
                rt = QLabel("Development Focus Recommendations")
                style_text(rt, "accent", 12, 700)
                recs.addWidget(rt)
                for r in p["recommendations"]:
                    c = prio_colors.get(r["priority"], TOKENS["muted"])
                    _rec_lbl = self._dim(
                        f"[{r['priority']}] {r['area']}: {r['reason']}",
                        12)
                    style_text(_rec_lbl, "text_soft", 12, None,
                               extra=f"border-left: 3px solid {c}; "
                                     f"padding-left: 6px;")
                    recs.addWidget(_rec_lbl)
                rw = QWidget()
                rw.setLayout(recs)
                cl.addWidget(rw)
            else:
                cl.addWidget(self._dim(
                    "No recommendations — a balanced profile.", 11))
            self._an_cards_lay.addWidget(card)
        if shown == 0:
            self._an_cards_lay.addWidget(self._dim("No players match.", 13))

    # ------------------------------------------------------------------
    # section: prospect watchlist
    # ------------------------------------------------------------------
    def _refresh_prospects(self):
        self._clear(self._prospects_list)
        roster, ahl, prospects = self._squads()
        ahl_ids = {id(p) for p in ahl}
        in_program = {e["pid"] for e in self._programs}
        young = []
        for p in list(roster) + list(ahl):
            try:
                age = int(getattr(p, "age", 99) or 99)
            except Exception:
                age = 99
            if age <= 23:
                young.append(p)
        young.sort(key=lambda p: (
            -(self._ovr(p) if isinstance(self._ovr(p), int) else 0)))
        if not young:
            self._prospects_list.addWidget(
                self._dim("No young prospects on the roster. Why: nobody aged 23 and under is in the system. Next step: draft, sign or trade for youth — the watchlist fills automatically.", 13))
            return
        for p in young[:12]:
            pid = id(p)
            squad = "AHL" if pid in ahl_ids else "NHL"
            row = QHBoxLayout()
            row.setSpacing(6)
            _team = user_team(self.game)
            row.addWidget(initials_disc(
                getattr(p, "full_name", "?"),
                getattr(_team, "team_name", "") or "", 26))
            row.addWidget(pos_pill(self._pos_str(p)))
            row.addWidget(severity_pill(
                squad, "info" if squad == "NHL" else "violet"))
            nm = QLabel(f"{getattr(p, 'full_name', '?')} "
                        f"· Age {getattr(p, 'age', '?')} "
                        f"· OVR {self._ovr(p)}")
            style_text(nm, "text", 13, 700)
            row.addWidget(nm, 1)
            if str(getattr(p, "id", None)) in in_program:
                row.addWidget(severity_pill("IN PROGRAM", "good"))
            w = QWidget()
            w.setLayout(row)
            self._prospects_list.addWidget(w)

    # ------------------------------------------------------------------
    # section: who is taking his chance
    # ------------------------------------------------------------------
    def _refresh_chances(self):
        self._clear(self._chance_list)
        import development_authority as _da
        _gm, team = self._gm_team()
        roster, ahl, _prospects = self._squads()
        rows = []
        for p in list(roster) + list(ahl):
            m = _da.moment_of(p)
            if not m.get("log"):
                continue
            e = m["log"][-1]
            # This season's, or last season's while the summer lasts.
            if int(getattr(p, "age", 0) or 0) - int(e.get("age", 0)) > 1:
                continue
            rows.append((str(e.get("when") or ""), p, e))
        rows.sort(key=lambda r: r[0], reverse=True)
        for _when, p, e in rows[:6]:
            line = QLabel(f"{getattr(p, 'full_name', '?')} "
                          f"({self._ovr(p)} OVR): {_da.moment_line(e)}"
                          + (" Potential raised." if e.get("noticed") else ""))
            line.setWordWrap(True)
            style_text(line, "danger" if e["kind"] == "slipped" else "good", 13)
            self._chance_list.addWidget(line)
        waiting = _da.club_chances(team) if team is not None else []
        for p, chance, gp, runs, pts in waiting[:8]:
            goalie = getattr(getattr(p, "primary_position", None),
                             "name", "") == "GOALIE"
            got = ("" if goalie else
                   f", {pts} point{'s' * (pts != 1)}")
            self._chance_list.addWidget(self._dim(
                f"{getattr(p, 'full_name', '?')} ({self._ovr(p)} OVR): "
                f"{'called up' if chance == 'call-up' else 'playing a bigger role than his rating'}"
                f", {min(gp, runs)} of {runs} games into this look{got}.", 13))
        if not rows and not waiting:
            self._chance_list.addWidget(self._dim(
                "Nobody has one yet. Call a player up, or play him above "
                "his usual spot, and his next stretch shows here.", 13))

    # ------------------------------------------------------------------
    # section: development authority ledger (Item 9)
    # ------------------------------------------------------------------
    def _refresh_authority(self):
        self._clear(self._authority_list)
        try:
            import development_authority as _da
        except Exception:
            self._authority_list.addWidget(
                self._dim("Development authority unavailable.", 13))
            return
        roster, ahl, prospects = self._squads()
        players = [p for p in list(roster) + list(ahl) + list(prospects)
                   if int(getattr(p, "age", 99) or 99) <= 27]
        players.sort(key=lambda p: (
            int(getattr(p, "age", 99) or 99),
            -(self._ovr(p) if isinstance(self._ovr(p), int) else 0)))
        if not players:
            self._authority_list.addWidget(
                self._dim("No developing players. Why: nobody is under their potential ceiling with points to spend. Next step: young players under their ceiling appear here as the season budget opens.", 13))
            return
        try:
            _rows = []
            for p in players[:8]:
                _s = _da.ledger_summary(p)
                _rows.append({
                    "label": getattr(p, "full_name", "?"), "player": p,
                    "sub": f"Age {getattr(p, 'age', '?')}",
                    "value": max(0.0, _s["pos"]), "max": _s["budget"] or 1,
                    "right": f"+{_s['pos']:.1f} / {_s['budget']:.0f} budget",
                    "colour": tier_colour(_s["overall"]),
                    "pill": f"{_s['overall']:.0f} OVR",
                    "pill_kind": "gold" if _s["overall"] >= 85 else
                    "good" if _s["overall"] >= 75 else "info"})
            _team = user_team(self.game)
            self._authority_list.addWidget(heatmap_panel(
                "Season budget spent (development points)", _rows,
                team_accent(self.game),
                team_name=getattr(_team, "team_name", "") or ""))
        except Exception:
            pass
        for p in players[:14]:
            s = _da.ledger_summary(p)
            src = " · ".join(
                f"{k} {v:+.1f}" for k, v in
                sorted(s["by_source"].items(),
                       key=lambda kv: -abs(kv[1]))) or "no points yet"
            hist = ""
            if s["history"]:
                last = s["history"][-1]
                hist = (f" · last season +{last['pos']:.0f}/"
                        f"-{last['neg']:.0f}")
            self._authority_list.addWidget(self._dim(
                f"{getattr(p, 'full_name', '?')} · Age "
                f"{getattr(p, 'age', '?')} · OVR {s['overall']:.0f} / "
                f"ceiling {s['ceiling']:.0f} · in-season "
                f"+{s['pos']:.1f}/-{s['neg']:.1f} of "
                f"{s['budget']:.0f} budget ({src}){hist}", 12))

    # ------------------------------------------------------------------
    # refresh
    # ------------------------------------------------------------------
    def refresh(self):
        try:
            roster, ahl, prospects = self._squads()
            ahl_ids = {id(p) for p in ahl}
            prospect_ids = {id(p) for p in prospects}
            self._all_players = []
            for p in list(roster) + list(ahl) + list(prospects):
                pid = id(p)
                squad = ("AHL" if pid in ahl_ids
                         else "Prospect" if pid in prospect_ids else "NHL")
                self._all_players.append((p, squad))
            self._all_players.sort(
                key=lambda e: str(getattr(e[0], "full_name", "?")).lower())

            for combo in (self._assign_player, self._prac_player,
                          self._pos_player):
                keep = combo.currentData()
                self._fill_player_combo(combo)
                if keep is not None:
                    idx = combo.findData(keep)
                    if idx >= 0:
                        combo.setCurrentIndex(idx)

            self._refresh_programs()
            self._refresh_practice_catalog()
            self._update_practice_preview()
            self._update_assign_note()
            self._render_pos_fam()
            self._refresh_offseason()
            self._refresh_analytics()
            self._refresh_chances()
            self._refresh_authority()
            self._refresh_prospects()
            young = [p for p, _sq in self._all_players
                     if int(getattr(p, "age", 99) or 99) <= 23]
            squads = {}
            for _p, sq in self._all_players:
                squads[sq] = squads.get(sq, 0) + 1
            squad_txt = " · ".join(f"{k} {v}" for k, v in
                                   sorted(squads.items()))
            self._summary.setText(
                f"<b>{len(self._all_players)} players</b> in the "
                f"system ({squad_txt}) &nbsp;·&nbsp; "
                f"<b>{len(young)}</b> aged 23 and under &nbsp;·&nbsp; "
                f"<b>{len(getattr(self, '_programs', []) or [])}</b> "
                f"active training program(s). Development points "
                f"share one season budget under each player's "
                f"potential ceiling — spend them where the ceiling "
                f"is highest.")
            self._status.setText("")
            self._refresh_pipeline()
        except Exception as e:
            self._status.setText(f"Could not load development data: {e}")

    def _refresh_pipeline(self):
        """Age-band pipeline timeline (real roster ages) + form
        sparkline for the best young player with real game grades."""
        try:
            clear_layout(self._pipeline_lay)
            team = user_team(self.game)
            tname = getattr(team, "team_name", "") or ""
            bands = [("18–20", 18, 20, "violet", "PROSPECTS"),
                     ("21–23", 21, 23, "info", "BREAKING IN"),
                     ("24–27", 24, 27, "good", "PRIME"),
                     ("28+", 28, 99, "warn", "VETERANS")]
            players = [p for p, _sq in self._all_players]
            counts = []
            for label, lo, hi, kind, word in bands:
                grp = [p for p in players
                       if lo <= int(getattr(p, "age", 99) or 99) <= hi]
                avg = (sum(self._ovr(p) for p in grp) / len(grp)
                       if grp else 0)
                counts.append((label, len(grp), avg, kind, word))
            _max_n = max((n for _l, n, _a, _k, _w in counts),
                         default=1) or 1
            self._pipeline_lay.addWidget(heatmap_panel(
                "Pipeline timeline — age bands",
                [{"label": f"Age {label}", "value": n, "max": _max_n,
                  "right": f"{n} players · {avg:.0f} avg OVR",
                  "pill": word, "pill_kind": kind}
                 for label, n, avg, kind, word in counts],
                team_accent(self.game), team_name=tname), 1)
            young = sorted(
                (p for p in players
                 if int(getattr(p, "age", 99) or 99) <= 23),
                key=lambda p: -(self._ovr(p)
                                if isinstance(self._ovr(p), int) else 0))
            for p in young:
                grades = [float(g) for g in
                          (getattr(p, "recent_game_grades", None) or [])
                          if isinstance(g, (int, float))]
                if len(grades) >= 2:
                    from form_rating import game_ratings as _gr
                    spark = sparkline_panel(
                        f"Form — {getattr(p, 'full_name', '?')} "
                        "(last 5 game ratings \u2605 /10)",
                        _gr(p),
                        fmt=lambda v: f"{v:.1f}",
                        accent=team_accent(self.game), team_name=tname,
                        note="Real recent game grades, oldest → latest.")
                    if spark is not None:
                        self._pipeline_lay.addWidget(spark, 1)
                    break
        except Exception as e:
            print(f"[development] pipeline failed: {e}")
