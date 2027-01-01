"""Jersey Numbers: full roster, click to reassign.

Port of main.open_jersey_numbers_window. The Tkinter version opens as a
NON-MODAL popup; for native this is a regular screen (simpler, fine).

Rules (same as main.assign_jersey_number):
- Numbers are 1-98, validated client-side.
- Retired numbers stay retired -- the rafters are not negotiable.
- Goalie numbers stay with goalies (1 and 30 are skater-barred).
- Duplicates are blocked across the NHL + AHL rosters (shared pool).
"""
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QAbstractItemView, QInputDialog, QMessageBox,
    QHeaderView,
)
from PySide6.QtCore import Qt

from .base import BaseScreen, make_table, player_pos, decorate_player_row
from .stats import fit_table_weights
from native_ui.dialogs import modal
from native_ui.theme import style_text

try:
    import immortality as _im
except Exception:
    _im = None


class _NumericItem(QTableWidgetItem):
    """Table item that sorts numerically on its stored value."""

    def __init__(self, text, value):
        super().__init__(text)
        try:
            self.setData(Qt.UserRole, int(value))
        except Exception:
            self.setData(Qt.UserRole, 0)

    def __lt__(self, other):
        try:
            return self.data(Qt.UserRole) < other.data(Qt.UserRole)
        except Exception:
            return self.text() < other.text()


class JerseyNumbersScreen(BaseScreen):
    """Click-to-reassign jersey numbers for the full roster."""

    title = "Jersey Numbers"

    def _build_body(self):
        explainer = QLabel(
            "Click a name for the player card; double-click a row (or "
            "Reassign Selected) to change their "
            "number. Numbers 1-98 only. Retired numbers stay retired, "
            "goalie numbers (1, 30) stay with goalies, duplicates blocked.")
        explainer.setWordWrap(True)
        style_text(explainer, "muted", 12)
        self._layout.addWidget(explainer)

        self._table = make_table(
            ["#", "C", "Player", "Pos", "OVR", "Age", "Archetype",
             "Cap Hit", "Yrs"],
            [56, 44, 248, 56, 64, 52, 180, 110, 56])
        # Fill the full width (was squeezed into the left ~45%).
        fit_table_weights(self._table,
                          [0.7, 0.5, 3.4, 0.7, 0.8, 0.6, 2.4, 1.1, 0.6])
        self._table.setSelectionMode(QAbstractItemView.SingleSelection)
        self._table.itemDoubleClicked.connect(self._on_reassign)
        self._table.cellClicked.connect(self._on_name_click)
        self._layout.addWidget(self._table, 1)

        btn_row = QHBoxLayout()
        self._reassign_btn = QPushButton("Reassign Selected")
        self._reassign_btn.setObjectName("primary-btn")
        self._reassign_btn.clicked.connect(self._on_reassign)
        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.refresh)
        btn_row.addWidget(self._reassign_btn)
        btn_row.addStretch()
        btn_row.addWidget(refresh_btn)
        self._layout.addLayout(btn_row)

        self._retired_lbl = QLabel("")
        self._retired_lbl.setWordWrap(True)
        style_text(self._retired_lbl, "muted", 11)
        self._layout.addWidget(self._retired_lbl)

        self._players = []
        self.refresh()

    # ------------------------------------------------------------------
    # Data
    # ------------------------------------------------------------------
    @staticmethod
    def _pos_str(p):
        return player_pos(p)

    @staticmethod
    def _ovr(p):
        try:
            return int(p.overall_rating())
        except Exception:
            return 0

    @staticmethod
    def _is_goalie(p):
        from position_utils import is_goalie as _shared_is_goalie
        return _shared_is_goalie(p)

    def refresh(self):
        if self.game is None:
            return
        try:
            team = getattr(self.game, "user_team", None)
            roster = sorted(
                list(getattr(team, "roster", None) or []),
                key=lambda p: (int(getattr(p, "jersey_number", 99) or 99),
                               getattr(p, "full_name", "") or ""))
        except Exception:
            team, roster = None, []
        self._players = roster
        self._table.setSortingEnabled(False)
        self._table.setRowCount(len(roster))
        for row, p in enumerate(roster):
            num = int(getattr(p, "jersey_number", 0) or 0)
            cap = getattr(p, "captaincy", "") or ""
            from .fog_display import archetype_label
            _c = getattr(p, "contract", None)
            _hit = float(getattr(_c, "cap_hit",
                                 getattr(_c, "salary", 0)) or 0) if _c else 0
            items = [
                _NumericItem(f"#{num}", num),
                QTableWidgetItem(str(cap)),
                QTableWidgetItem(getattr(p, "full_name", "?")),
                QTableWidgetItem(self._pos_str(p)),
                _NumericItem(str(self._ovr(p)), self._ovr(p)),
                _NumericItem(str(getattr(p, "age", "?")),
                             int(getattr(p, "age", 0) or 0)),
                QTableWidgetItem(archetype_label(p)),
                _NumericItem(f"${_hit / 1e6:.2f}M" if _hit else "—", _hit),
                _NumericItem(
                    str(int(getattr(_c, "years_remaining", 0) or 0))
                    if _c else "—",
                    int(getattr(_c, "years_remaining", 0) or 0) if _c else 0),
            ]
            items[2].setData(Qt.UserRole + 1, p)
            for col, item in enumerate(items):
                self._table.setItem(row, col, item)
            decorate_player_row(self._table, row, p, 2, 3, 4)
        self._table.setSortingEnabled(True)
        fit_table_weights(self._table,
                          [0.7, 0.5, 3.4, 0.7, 0.8, 0.6, 2.4, 1.1, 0.6])
        # Footer: team's retired numbers, for reference.
        try:
            retired = _im.retired_numbers(team) if _im else []
            nums = sorted(
                {int(r.get("number")) for r in (retired or [])
                 if str(r.get("number", "")).isdigit()})
            if nums:
                tname = getattr(team, "team_name", "Team")
                self._retired_lbl.setText(
                    f"Retired by {tname}: "
                    + ", ".join(f"#{n}" for n in nums))
            else:
                self._retired_lbl.setText("")
        except Exception:
            self._retired_lbl.setText("")

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def _selected_player(self):
        row = self._table.currentRow()
        if row < 0:
            return None
        # Row order may differ from _players after sorting; read the
        # player object off the name cell (col 2) instead.
        item = self._table.item(row, 2)
        if item is None:
            return None
        return item.data(Qt.UserRole + 1)

    def _on_name_click(self, row, col):
        if col != 2:
            return
        item = self._table.item(row, 2)
        p = item.data(Qt.UserRole + 1) if item else None
        if p is not None and self.main_window is not None:
            self.main_window.show_player(p)

    def _on_reassign(self, *args):
        p = self._selected_player()
        if p is None:
            modal.information(
                self, "Jersey Numbers", "Select a player first.")
            return
        name = getattr(p, "full_name", "?")
        current = int(getattr(p, "jersey_number", 0) or 0)
        # Client-side validation: 1-98 enforced by the dialog bounds.
        new_number, ok = modal.get_int(
            self, "Assign Jersey Number",
            f"Enter a new jersey number for {name}:",
            value=current if current else 1, min=1, max=98)
        if not ok:
            return
        team = getattr(self.game, "user_team", None)
        goalie = self._is_goalie(p)
        blocked_reason = None
        if _im is not None and new_number != current:
            try:
                if not _im.number_selectable(team, new_number, goalie):
                    if (_im.is_number_retired(team, new_number)):
                        blocked_reason = (
                            "Retired Number",
                            f"No. {new_number} is retired by "
                            f"{getattr(team, 'team_name', 'the team')} "
                            "-- pick another.")
                    elif (not goalie
                          and int(new_number)
                          in _im.SKATER_BARRED_NUMBERS):
                        blocked_reason = (
                            "Goalie Number",
                            f"No. {new_number} is reserved for "
                            "goaltenders -- pick another.")
                    else:
                        blocked_reason = (
                            "Number Taken",
                            f"No. {new_number} is unavailable "
                            "-- pick another.")
            except Exception:
                pass
        if blocked_reason:
            modal.warning(self, blocked_reason[0], blocked_reason[1])
            return
        try:
            p.jersey_number = int(new_number)
            try:
                p.jersey_number_since = int(
                    getattr(getattr(self.game, "league", None),
                            "season_year", 2026))
            except Exception:
                pass
            modal.information(
                self, "Jersey Numbers",
                f"{name} now wears No. {new_number}.")
        except Exception as exc:
            modal.warning(self, "Jersey Numbers",
                                f"Could not assign: {exc}")
            return
        self.refresh()
