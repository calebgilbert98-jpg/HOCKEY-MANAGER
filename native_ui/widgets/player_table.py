"""Reusable player table widget.

Sortable, clickable player list used across roster, free agents,
scouting, draft, and other screens. Replaces the HTML tables in web UI.
"""
from PySide6.QtWidgets import QTableWidget, QTableWidgetItem, QHeaderView, QMenu
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QColor, QFont

from native_ui.screens.base import SortItem
from native_ui.theme import TOKENS, TABLE_ROW_H


class PlayerTable(QTableWidget):
    """Sortable table of players with click-to-open-profile."""

    player_clicked = Signal(object)  # emits the player object

    # Columns: (key, header, width)
    COLUMNS = [
        ("name", "PLAYER", 180),
        ("pos", "POS", 60),
        ("age", "AGE", 50),
        ("overall", "OVR", 60),
        ("cap_hit", "CAP HIT", 100),
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setColumnCount(len(self.COLUMNS))
        self.setHorizontalHeaderLabels([c[1] for c in self.COLUMNS])
        self.verticalHeader().setVisible(False)
        self.setAlternatingRowColors(True)
        self.setSelectionBehavior(QTableWidget.SelectRows)
        self.setEditTriggers(QTableWidget.NoEditTriggers)
        self.setSortingEnabled(True)

        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        for i, (_, _, w) in enumerate(self.COLUMNS):
            self.setColumnWidth(i, w)
        # Density: name column stretches to fill the table width
        # (fixed widths left the right ~45% blank on roster/FA/scout).
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        self.verticalHeader().setDefaultSectionSize(TABLE_ROW_H)
        # Table font density: shared theme style.

        self._players = []
        self.cellDoubleClicked.connect(self._on_double_click)

        # Right-click context menu (Caleb: "everything should be clickable")
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)
        self._main_window = None  # set via set_main_window()

    def set_main_window(self, main_window):
        """Set for context menu navigation."""
        self._main_window = main_window

    def _on_context_menu(self, pos):
        if not self._main_window:
            return
        try:
            from .context_menu import EntityContextMenu
            row = self.rowAt(pos.y())
            if row < 0 or row >= self.rowCount():
                return
            # Sort changes displayed row order, so self._players[row]
            # would target the wrong player. Use the player reference
            # stored on the name-column item instead.
            item = self.item(row, 0)
            player = item.data(Qt.UserRole + 1) if item is not None else None
            if player is None:
                return
            # Check if this is the user's team (for extra menu items)
            is_user = False
            try:
                team = getattr(
                    self._main_window.game, "user_team", None)
                if team and player in (getattr(team, "roster", None) or []):
                    is_user = True
            except Exception:
                pass
            menu = EntityContextMenu.player_menu(
                self._main_window, player, is_user_team=is_user)
            menu.exec(self.mapToGlobal(pos))
        except Exception as e:
            print(f"[player-table] context menu failed: {e}")

    def set_players(self, players):
        """Populate from a list of player objects. Direct Python objects,
        no JSON serialization."""
        self._players = list(players or [])
        hdr = self.horizontalHeader()
        sort_col, sort_order = hdr.sortIndicatorSection(), hdr.sortIndicatorOrder()
        self.setSortingEnabled(False)
        self.setRowCount(len(self._players))
        for row, p in enumerate(self._players):
            self._set_row(row, p)
        self.setSortingEnabled(True)
        if sort_col >= 0:
            self.sortByColumn(sort_col, sort_order)

    def _set_row(self, row, p):
        vals = {
            "name": getattr(p, "full_name", "?"),
            "pos": self._pos_str(p),
            "age": str(getattr(p, "age", "?")),
            "overall": str(self._overall(p)),
            "cap_hit": self._cap_str(p),
        }
        for col, (key, _, _) in enumerate(self.COLUMNS):
            sort_key = None
            if key in ("age", "overall"):
                try:
                    sort_key = int(vals[key])
                except (ValueError, TypeError):
                    sort_key = -1
            elif key == "cap_hit":
                sort_key = self._cap_value(p)
            item = SortItem(vals[key], sort_key)
            # Store player ref on the name column
            if key == "name":
                item.setData(Qt.UserRole + 1, p)
                f = QFont(); f.setBold(True); item.setFont(f)
            elif key == "overall":
                try:
                    v = int(vals[key])
                    from native_ui.palette import semantic
                    item.setForeground(QColor(
                        semantic("elite") if v >= 85
                        else semantic("strong") if v >= 78
                        else TOKENS["text"] if v >= 70 else TOKENS["muted2"]))
                    f = QFont(); f.setBold(True); item.setFont(f)
                except (ValueError, TypeError):
                    pass
                item.setTextAlignment(Qt.AlignCenter)
            elif key in ("pos", "age"):
                item.setForeground(QColor(TOKENS["muted"]))
                item.setTextAlignment(Qt.AlignCenter)
            self.setItem(row, col, item)

    def _on_double_click(self, row, col):
        # Sort changes displayed row order, so self._players[row] would
        # emit the wrong player. Use the stored player reference instead.
        item = self.item(row, 0)
        player = item.data(Qt.UserRole + 1) if item is not None else None
        if player is not None:
            self.player_clicked.emit(player)

    @staticmethod
    def _pos_str(p):
        # Players carry primary_position (PlayerPosition enum); there is
        # no `position` attribute, so reading it rendered "?" for every
        # roster row (lane D tour_09). Clean via the canonical mapper.
        pos = getattr(p, "primary_position", None)
        if pos is None:
            pos = getattr(p, "position", None)
        try:
            from native_ui.utils import _clean_position
            return _clean_position(pos)
        except Exception:
            return str(getattr(pos, "value", pos) or "?")

    def _perceiver(self):
        # The perceiving club for scout-belief display (fog of war).
        try:
            game = getattr(self._main_window, "game", None)
            gm = getattr(game, "game_manager", None) or game
            return getattr(gm, "user_team", None)
        except Exception:
            return None

    def _overall(self, p):
        # Lane E: p.overall is a stale generation-time field (measured
        # MAE 10.1 vs true overall, 1.2% exact) -- the OVR column was
        # neither truth nor scout belief. Show displayed_overall:
        # exact for own players, JPA belief for everyone else.
        try:
            from scouting_profiles import belief_overall_fail_closed
            return int(round(belief_overall_fail_closed(
                p, team=self._perceiver())))
        except Exception:
            # Fail closed (pass-2 lane C): prior centre, never truth.
            import logging
            logging.getLogger(__name__).exception(
                "player_table overall belief failed for %s",
                getattr(p, "full_name", "?"))
            return 70

    @staticmethod
    def _cap_value(p):
        try:
            contract = getattr(p, "contract", None)
            if contract:
                return float(getattr(contract, "cap_hit",
                                     getattr(contract, "salary", 0)) or 0)
        except Exception:
            pass
        return -1.0

    @staticmethod
    def _cap_str(p):
        try:
            contract = getattr(p, "contract", None)
            if contract:
                hit = getattr(contract, "cap_hit",
                              getattr(contract, "salary", 0))
                return f"${hit / 1e6:.2f}M"
        except Exception:
            pass
        return "—"
