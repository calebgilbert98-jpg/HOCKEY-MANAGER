"""Reusable player table widget.

Sortable, clickable player list used across roster, free agents,
scouting, draft, and other screens. Replaces the HTML tables in web UI.
"""
from PySide6.QtWidgets import QTableWidget, QTableWidgetItem, QMenu

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QColor, QFont

from native_ui.screens.base import (SortItem, POS_PILL, ovr_pill,
                                    avatar_icon, apply_table_layout,
                                    player_pos, PillDelegate as _PillDelegate, pot_text,
                                    morale_text, health_text, form_text)
from native_ui.screens.fog_display import archetype_label
from native_ui.theme import TOKENS


class PlayerTable(QTableWidget):
    """Sortable table of players with click-to-open-profile."""

    player_clicked = Signal(object)  # emits the player object

    # Columns: (key, header, width)
    COLUMNS = [
        ("name", "PLAYER", 218),
        ("pos", "POS", 52),
        ("archetype", "ARCHETYPE", 158),
        ("age", "AGE", 48),
        ("overall", "OVR", 64),
        ("pot", "POT", 96),
        ("form", "FORM", 72),
        ("morale", "MORALE", 96),
        ("health", "HEALTH", 96),
        ("cap_hit", "CAP HIT", 92),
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

        # Lane B: NO giant PLAYER column. Shared layout caps the name
        # column and BaseScreen._fit_tables distributes slack across
        # columns (roster pattern); subclasses with wider COLUMNS get
        # the same policy from their own widths.
        apply_table_layout(self, [w for _, _, w in self.COLUMNS])
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(self.__class__.ScrollMode.ScrollPerPixel)  # bottom row never half-clipped
        self.setIconSize(self.iconSize().__class__(28, 28))
        self.verticalHeader().setDefaultSectionSize(32)
        self.setItemDelegate(_PillDelegate(self))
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
                # Own AHL players too: roster-only hid Sign
                # Extension (and IR/waivers) for the whole affiliate.
                if team and player in (
                        list(getattr(team, "roster", None) or [])
                        + list(getattr(team, "ahl_roster", None) or [])):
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
            "archetype": archetype_label(p),
            "age": str(getattr(p, "age", "?")),
            "overall": str(self._overall(p)),
            "pot": pot_text(p, team=self._perceiver())[0],
            "form": form_text(p)[0],
            "morale": morale_text(p)[0],
            "health": ("✚ " if health_text(p)[1] else "⚠ ")
                      + health_text(p)[0],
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
                item.setIcon(avatar_icon(p, getattr(
                    self, "team_colours", None)))
                num = getattr(p, "jersey_number", None)
                cap = str(getattr(p, "captaincy", "") or "").strip()
                suffix = (f"  #{num}" if num else "") + \
                    (f"  ({cap})" if cap in ("C", "A") else "")
                if suffix:
                    item.setText(vals[key] + suffix)
                item.setToolTip(vals[key])
                f = QFont(); f.setBold(True); item.setFont(f)
            elif key == "pos":
                bg, fg = POS_PILL.get(vals[key], ("#263449", "#c7d0e0"))
                item.setData(Qt.UserRole + 2, bg)
                item.setData(Qt.UserRole + 3, fg)
                item.setTextAlignment(Qt.AlignCenter)
            elif key == "archetype":
                item.setData(Qt.UserRole + 2, TOKENS["panel_alt"])
                item.setData(Qt.UserRole + 3, TOKENS["accent_light"])
                item.setToolTip(f"Archetype: {vals[key]} — how he plays")
                f = QFont(); f.setBold(True); f.setPixelSize(13)
                item.setFont(f)
                item.setTextAlignment(Qt.AlignCenter)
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
                try:
                    bg, fg = ovr_pill(int(vals[key]))
                    item.setData(Qt.UserRole + 2, bg)
                    item.setData(Qt.UserRole + 3, fg)
                except (ValueError, TypeError):
                    pass
                item.setTextAlignment(Qt.AlignCenter)
            elif key == "form":
                item.setToolTip("Form: last-5 grades; LS = last-season "
                                "production before games are played")
                item.setForeground(QColor(form_text(p)[1]))
                item.setTextAlignment(Qt.AlignCenter)
            elif key in ("morale", "health"):
                colour = (form_text(p)[1] if key == "form"
                       else morale_text(p)[1] if key == "morale"
                       else TOKENS["good"] if health_text(p)[1]
                       else TOKENS["danger_light"])
                item.setForeground(QColor(colour))
                item.setTextAlignment(Qt.AlignCenter)
            elif key in ("age", "pot"):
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
        return player_pos(p)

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
