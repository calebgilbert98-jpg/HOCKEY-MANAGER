"""Morale's Groups tab: whose voice counts, who sticks together, who is
still settling in, and what has moved the room lately."""
import importlib

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout, QHeaderView, QScrollArea, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from native_ui.safe import safe_call
from native_ui.skin import QColor
from native_ui.theme import TOKENS
from .base import (
    SortItem, clear_layout, decorate_player_row, head_like_column, make_table,
)

try:
    _dr = importlib.import_module("dressing_room")
except Exception:
    _dr = None


class GroupsTabMixin:
    """The Groups tab of MoraleScreen."""

    def _make_groups_tab(self):
        page = QWidget()
        body = QHBoxLayout(page)
        body.setContentsMargins(0, 8, 0, 0)
        body.setSpacing(12)
        self._groups_table = make_table(
            ["Voice", "Player", "Pos", "Morale", "Group", "Settled in"],
            [58, 230, 52, 76, 260, 96])
        head = self._groups_table.horizontalHeader()
        for c, width in ((0, 58), (1, 230), (2, 52), (3, 76), (5, 96)):
            head.setSectionResizeMode(c, QHeaderView.Interactive)
            head.resizeSection(c, width)
        head.setSectionResizeMode(4, QHeaderView.Stretch)
        self._groups_table._keep_stretch = True
        self._groups_table.horizontalHeaderItem(0).setToolTip(
            "Whose word carries most: letter, leadership, standing on the "
            "ice, years here and mood")
        self._groups_table.cellClicked.connect(self._on_group_click)
        body.addWidget(self._groups_table, 1)

        side = QScrollArea()
        side.setWidgetResizable(True)
        side.setFixedWidth(330)
        side.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        col = QVBoxLayout(inner)
        col.setContentsMargins(0, 0, 4, 0)
        col.setSpacing(10)
        side.setWidget(inner)
        body.addWidget(side)
        self._atmosphere_body = self._side_text(
            self._side_card(col, "How close they are"))
        self._group_cards = QVBoxLayout()
        self._group_cards.setSpacing(10)
        col.addLayout(self._group_cards)
        self._room_log = self._side_text(self._side_card(col, "What moved "
                                                              "the room"))
        col.addStretch()
        return page

    def _on_group_click(self, row, col):
        item = self._groups_table.item(row, 1) if col == 1 else None
        player = item.data(Qt.UserRole + 1) if item else None
        if player is not None and self.main_window:
            self.main_window.show_player(player)

    def _load_groups(self):
        _gm, team, _league = self._resolve()
        if team is None or _dr is None:
            return
        groups = safe_call(lambda: _dr.form_cliques(team), []) or []
        atmo = safe_call(lambda: _dr.room_atmosphere(team), {}) or {}
        men = _dr.hierarchy(team)
        names = {row["id"]: row["name"] for row in men}
        inside = {pid: g for g in groups for pid in g.get("member_ids") or ()}
        alone = len(men) - sum(row["id"] in inside for row in men)
        self._atmosphere_body.setText(
            f"<b>{atmo.get('label', 'Steady')}</b><br>"
            + (f"{len(groups)} group{'s' if len(groups) != 1 else ''}, and "
               f"{alone} who keep to themselves." if groups else
               "No groups have formed yet. They grow from shared lines, "
               "countries and years together."))
        clear_layout(self._group_cards)
        for g in groups:
            body = self._side_text(self._side_card(
                self._group_cards, str(g.get("name", "Group"))))
            members = sorted(names[i] for i in g.get("member_ids") or ()
                             if i in names)
            lead = g.get("leader")
            body.setText(
                (f"<span style='color:{TOKENS['muted']}'>{lead} speaks for "
                 "them</span><br>" if lead else "") + ", ".join(members))
        log = list(_dr.ensure_dressing_room_fields(team).get("mood_log")
                   or [])
        # Practice reports and the coach's own talks are routine.
        log = [str(x) for x in reversed(log) if not str(x).startswith(
            ("Practice:", "Systems work:", "The Coach gave"))]
        self._room_log.setText(
            "<br><br>".join(log[:8]) or "Nothing yet. Arrivals, departures, "
            "talks and big wins show up here.")
        self._fill_groups_table(team, men, inside)

    def _fill_groups_table(self, team, men, inside):
        from .room_tab import mood_colour
        t = self._groups_table
        t.setSortingEnabled(False)
        t.setRowCount(len(men))
        for i, row in enumerate(men):
            p = row["player"]
            name = SortItem(row["name"])
            name.setData(Qt.UserRole + 1, p)
            pos = getattr(getattr(p, "primary_position", None), "value",
                          getattr(p, "position", ""))
            level = int(row["morale"])
            mood = SortItem(f"{level}/100", level)
            mood.setForeground(QColor(mood_colour(level)))
            group = QTableWidgetItem(str(
                inside.get(row["id"], {}).get("name") or "On his own"))
            if row["id"] not in inside:
                group.setForeground(QColor(TOKENS["muted"]))
            settled = int(safe_call(
                lambda _p=p: _dr.integration_of(team, _p), 100) or 0)
            fit = SortItem("Yes" if settled >= 100 else f"{settled}%",
                           settled)
            fit.setForeground(QColor(
                TOKENS["muted"] if settled >= 100 else TOKENS["warn"]))
            for c, item in enumerate((
                    SortItem(f"#{i + 1}", i), name,
                    QTableWidgetItem(str(getattr(pos, "value", pos))),
                    mood, group, fit)):
                t.setItem(i, c, item)
            decorate_player_row(t, i, p, 1, pos_col=2)
        head_like_column(t)
        t.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
        t.setSortingEnabled(True)
