"""Offseason Programs: GM assigns summer training focuses (June-Aug).

Port of main.open_offseason_programs_window (Tkinter non-modal popup).

Each player gets one focus + intensity; weekly development ticks run
through July and August (no game fatigue in summer, smaller gains than
in-season programs). Results surface at training camp (Sept 12-30).
"""
import importlib
from datetime import date

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QAbstractItemView, QComboBox, QHeaderView, QMessageBox,
)
from PySide6.QtCore import Qt

from .base import (BaseScreen, make_table, player_pos, cross_link_row,
                   decorate_player_row, pot_text, health_text)
from .stats import fit_table_weights
from .fog_display import archetype_label
from native_ui.dialogs import modal
from native_ui.theme import style_text

try:
    import offseason_programs as _osp
except Exception:
    _osp = None


class OffseasonProgramsScreen(BaseScreen):
    """Assign summer training focuses per player."""

    title = "Offseason"

    def _build_body(self):
        explainer = QLabel(
            "Assign a summer focus per player. Weekly development ticks run "
            "through July and August -- no game fatigue, but smaller gains "
            "than in-season programs. Results show up in camp reports.")
        explainer.setWordWrap(True)
        style_text(explainer, "muted", 12)
        self._layout.addWidget(explainer)
        self._layout.addLayout(cross_link_row(self, [
            ("Season goals", "season_goals"),
            ("Development", "development"),
            ("Camp", "camp")]))

        self._window_lbl = QLabel("")
        style_text(self._window_lbl, "muted", 12)
        self._layout.addWidget(self._window_lbl)

        self._table = make_table(
            ["Player", "Pos", "Age", "OVR", "POT", "Archetype",
             "Health", "Focus", "Intensity"],
            [248, 56, 52, 64, 120, 180, 110, 220, 160])
        # Fill the full width (was squeezed left, right ~25% void).
        fit_table_weights(self._table,
                          [3.2, 0.7, 0.6, 0.8, 1.2, 2.2, 1.2, 2.4, 1.4])
        self._table.setSelectionMode(QAbstractItemView.SingleSelection)
        self._table.itemSelectionChanged.connect(self._sync_controls)
        self._table.cellClicked.connect(self._on_name_click)
        self._layout.addWidget(self._table, 1)

        ctrl = QHBoxLayout()
        focuses = getattr(_osp, "OFFSEASON_FOCUSES", []) if _osp else []
        intensities = (getattr(_osp, "OFFSEASON_INTENSITIES", [])
                       if _osp else ["Light", "Standard", "Intensive"])
        ctrl.addWidget(QLabel("Focus:"))
        self._focus_combo = QComboBox()
        self._focus_combo.addItems(focuses)
        self._focus_combo.setEditable(False)
        ctrl.addWidget(self._focus_combo, 1)
        ctrl.addWidget(QLabel("Intensity:"))
        self._int_combo = QComboBox()
        self._int_combo.addItems(intensities)
        self._int_combo.setEditable(False)
        self._int_combo.setCurrentText("Standard")
        ctrl.addWidget(self._int_combo)
        self._layout.addLayout(ctrl)
        self._read_lbl = QLabel("")
        self._read_lbl.setWordWrap(True)
        style_text(self._read_lbl, "muted", 12)
        self._layout.addWidget(self._read_lbl)
        self._focus_combo.currentIndexChanged.connect(self._update_read)

        btn_row = QHBoxLayout()
        self._assign_btn = QPushButton("Assign to Selected")
        self._assign_btn.setObjectName("primary-btn")
        self._assign_btn.clicked.connect(self._on_assign)
        self._clear_btn = QPushButton("Clear")
        self._clear_btn.clicked.connect(self._on_clear)
        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.refresh)
        btn_row.addWidget(self._assign_btn)
        btn_row.addWidget(self._clear_btn)
        btn_row.addStretch()
        btn_row.addWidget(refresh_btn)
        self._layout.addLayout(btn_row)

        self._players = []
        self.refresh()

    # ------------------------------------------------------------------
    # Data
    # ------------------------------------------------------------------
    @staticmethod
    def _pos_str(p):
        return player_pos(p)

    def refresh(self):
        # Window status: programs run Jul-Aug, assigning opens in June.
        try:
            # Game date, not the real calendar: a September career
            # opened in June must not claim the window is open.
            _gd = getattr(self.game, "current_date", None) or \
                getattr(getattr(self.game, "league", None),
                        "current_date", None)
            today = _gd.date() if hasattr(_gd, "date") else \
                (_gd if isinstance(_gd, date) else date.today())
            open_ = _osp.is_offseason(today) if _osp else False
            if open_:
                if today.month == 6:
                    status = ("Assigning is open -- weekly development runs "
                              "July-August.")
                else:
                    status = "Offseason window: programs are running."
            else:
                status = ("Offseason window closed (June-Aug). Assignments "
                          "below are view-only until the Cup is lifted.")
            self._window_lbl.setText(status)
            for _w in (self._assign_btn, self._clear_btn,
                       self._focus_combo, self._int_combo):
                _w.setEnabled(bool(open_))
            self._assign_btn.setToolTip(
                "" if open_ else "Offseason window closed (June-Aug)")
        except Exception:
            pass
        if self.game is None:
            return
        try:
            team = getattr(self.game, "user_team", None)
            roster = sorted(
                list(getattr(team, "roster", None) or []),
                key=lambda p: getattr(p, "full_name", "") or "")
        except Exception:
            team, roster = None, []
        self._players = roster
        self._table.setSortingEnabled(False)
        self._table.setRowCount(len(roster))
        for row, p in enumerate(roster):
            focus, intensity = "--", "--"
            if _osp is not None:
                try:
                    prog = _osp.get_offseason_program(p)
                    if prog:
                        focus = str(prog.get("focus", "--"))
                        intensity = str(prog.get("intensity", "--"))
                except Exception:
                    pass
            items = [
                QTableWidgetItem(getattr(p, "full_name", "?")),
                QTableWidgetItem(self._pos_str(p)),
                QTableWidgetItem(str(getattr(p, "age", "?"))),
                QTableWidgetItem(str(int(p.overall_rating()))
                                 if hasattr(p, "overall_rating") else "?"),
                QTableWidgetItem(pot_text(p, team=team)[0]),
                QTableWidgetItem(archetype_label(p)),
                QTableWidgetItem(health_text(p)[0]),
                QTableWidgetItem(focus),
                QTableWidgetItem(intensity),
            ]
            items[0].setData(Qt.UserRole + 1, p)
            for col, item in enumerate(items):
                self._table.setItem(row, col, item)
            decorate_player_row(self._table, row, p, 0, 1, 3)
        self._table.setSortingEnabled(True)
        fit_table_weights(self._table,
                          [3.2, 0.7, 0.6, 0.8, 1.2, 2.2, 1.2, 2.4, 1.4])

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def _selected_player(self):
        row = self._table.currentRow()
        if row < 0:
            return None
        # Row order may differ from _players after sorting; read the
        # player object off the name cell (col 0) instead.
        item = self._table.item(row, 0)
        if item is None:
            return None
        return item.data(Qt.UserRole + 1)

    def _on_name_click(self, row, col):
        if col != 0:
            return
        item = self._table.item(row, 0)
        p = item.data(Qt.UserRole + 1) if item else None
        if p is not None and self.main_window is not None:
            self.main_window.show_player(p)

    def _sync_controls(self):
        """Show the selected player's current program in the combos."""
        p = self._selected_player()
        if p is None or _osp is None:
            return
        try:
            prog = _osp.get_offseason_program(p)
            if prog:
                self._focus_combo.setCurrentText(str(prog.get("focus", "")))
                self._int_combo.setCurrentText(str(prog.get("intensity", "")))
        except Exception:
            pass
        self._update_read()

    def _update_read(self, _idx=None):
        """What the chosen focus builds in the selected player."""
        p = self._selected_player()
        if p is None:
            self._read_lbl.setText("")
            return
        try:
            eps = importlib.import_module("enhanced_practice_system")
            read = eps.training_read(
                p, eps.FOCUS_TO_PRACTICE_TYPE[self._focus_combo.currentText()],
                getattr(self.game, "user_team", None))
            self._read_lbl.setText(
                f"{getattr(p, 'full_name', '')}: builds {read['trains']}. "
                f"Run by {read['coach']}. {read['room']}")
        except Exception:
            self._read_lbl.setText("")

    def _on_assign(self):
        p = self._selected_player()
        if p is None:
            modal.information(
                self, "Offseason", "Select a player first.")
            return
        if _osp is None:
            return
        try:  # MP client: host applies it (S2-2)
            if self._mp_route("set_offseason_program", {
                    "player_id": str(getattr(p, "id", "")),
                    "focus": self._focus_combo.currentText(),
                    "intensity": self._int_combo.currentText()}):
                modal.information(
                    self, "Offseason",
                    "Sent to the host — applies after the next sync.")
                return
        except Exception as exc:
            modal.warning(self, "Offseason",
                                f"Could not send to host: {exc}")
            return
        try:
            ok, msg = _osp.assign_offseason_program(
                p, self._focus_combo.currentText(),
                self._int_combo.currentText(),
                on_date=getattr(self.game, "current_date", None))
        except Exception as exc:
            ok, msg = False, str(exc)
        if not ok:
            modal.warning(self, "Offseason", msg)
            return
        self.refresh()

    def _on_clear(self):
        p = self._selected_player()
        if p is None or _osp is None:
            return
        try:  # MP client: host applies it (S2-2)
            if self._mp_route("set_offseason_program", {
                    "player_id": str(getattr(p, "id", "")),
                    "clear": True}):
                modal.information(
                    self, "Offseason",
                    "Sent to the host — clears after the next sync.")
                return
        except Exception as exc:
            modal.warning(self, "Offseason",
                                f"Could not send to host: {exc}")
            return
        try:
            _osp.clear_offseason_program(p)
        except Exception:
            pass
        self.refresh()
