"""GM Relationships dashboard: stature, respect, heat, trend.

Port of main.open_gm_relationships_window / gm_relationships_window.py
(GMRelationshipsView). Read-only: all data comes from reputation_system,
nothing is reimplemented here.

Table: Team | GM | Stature | Respect | Tier | Heat | Trend.
Click a row to open the per-GM detail panel. Color-coded: green = high
respect, red = high heat.
"""
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QAbstractItemView, QHeaderView, QFrame, QSplitter,
)
from PySide6.QtCore import Qt
from native_ui.skin import QColor

from game_classes import is_human_managed

from .base import BaseScreen, clear_layout, team_accent
from .spice import (apply_table_spice, identity_header, kpi_card_grid,
                    spice_bar_panel)
from native_ui.theme import TOKENS, style_text

try:
    import reputation_system as _rs
except Exception:
    _rs = None


_TREND_ARROW = {"warming": "\u2191", "cooling": "\u2193", "steady": "\u2192"}

_TIER_COLORS = {
    "warm": TOKENS["good"],      # green
    "cordial": TOKENS["good_light"],   # light green
    "wary": TOKENS["warn2"],      # orange
    "cold": TOKENS["danger"],      # red
}

_TIER_BLURBS = {
    "warm": "Deals flow easily here -- this GM gives your proposals the "
            "benefit of the doubt.",
    "cordial": "A generally positive working relationship. Standard "
               "negotiations apply.",
    "wary": "Tread carefully -- your offers get extra scrutiny and "
            "counteroffers run harder.",
    "cold": "Hostile. Expect rejections, hard counters, and cold "
            "shoulders on the trade call.",
}

_TREND_BLURBS = {
    "warming": "Respect has been warming over the last 90 days of dealings.",
    "cooling": "Respect has been cooling over the last 90 days of dealings.",
    "steady": "Respect is holding steady -- no recent drift.",
}


class _NumericItem(QTableWidgetItem):
    """Table item that sorts numerically on its stored value."""

    def __init__(self, text, value):
        super().__init__(text)
        try:
            self.setData(Qt.UserRole, float(value))
        except Exception:
            self.setData(Qt.UserRole, 0.0)

    def __lt__(self, other):
        try:
            return self.data(Qt.UserRole) < other.data(Qt.UserRole)
        except Exception:
            return self.text() < other.text()


class GmRelationshipsScreen(BaseScreen):
    """Dashboard of all 31 rival GMs: stature, respect, heat, trend."""

    title = "GM Relationships"

    def _build_body(self):
        top = QHBoxLayout()
        explainer = QLabel(
            "Stature: your league-wide reputation (0-100).  "
            "Respect: how this GM views you (-100 to 100).  "
            "Heat: personal friction (0-100).  "
            "Trend: which way respect is moving (\u2191 warming, "
            "\u2193 cooling, \u2192 steady).\n"
            "Respect decays toward your stature baseline over time.")
        explainer.setWordWrap(True)
        style_text(explainer, "muted", 12)
        top.addWidget(explainer, 1)
        self._own_stature_lbl = QLabel("")
        style_text(self._own_stature_lbl, "gold", 13, 700)
        top.addWidget(self._own_stature_lbl)
        self._layout.addLayout(top)

        splitter = QSplitter(Qt.Horizontal)

        self._table = QTableWidget()
        self._table.setColumnCount(7)
        self._table.setHorizontalHeaderLabels(
            ["Team", "GM", "Stature", "Respect", "Tier", "Heat", "Trend"])
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SingleSelection)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.setSortingEnabled(True)
        self._table.verticalHeader().setVisible(False)
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        for col, width in ((2, 70), (3, 75), (4, 85), (5, 65), (6, 110)):
            self._table.setColumnWidth(col, width)
        apply_table_spice(self._table)
        self._table.itemSelectionChanged.connect(self._on_row_selected)
        self._table.cellClicked.connect(self._on_team_click)
        splitter.addWidget(self._table)

        self._detail = QFrame()
        self._detail.setObjectName("tile")
        self._detail.setMinimumWidth(260)
        detail_layout = QVBoxLayout(self._detail)
        self._detail_title = QLabel("Select a GM")
        style_text(self._detail_title, None, 15, 700)
        self._detail_title.setWordWrap(True)
        detail_layout.addWidget(self._detail_title)
        self._detail_body = QLabel("")
        self._detail_body.setWordWrap(True)
        self._detail_body.setAlignment(Qt.AlignTop)
        style_text(self._detail_body, None, 12)
        detail_layout.addWidget(self._detail_body)
        self._detail_host = QWidget()
        self._detail_lay = QVBoxLayout(self._detail_host)
        self._detail_lay.setContentsMargins(0, 0, 0, 0)
        detail_layout.addWidget(self._detail_host, 1)
        splitter.addWidget(self._detail)
        splitter.setSizes([700, 300])

        self._layout.addWidget(splitter, 1)

        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.refresh)
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_row.addWidget(refresh_btn)
        self._layout.addLayout(btn_row)

        self._rows = []
        self.refresh()

    # ------------------------------------------------------------------
    # Data
    # ------------------------------------------------------------------
    @staticmethod
    def _safe_int(fn, *args, default=0):
        try:
            return int(fn(*args))
        except Exception:
            return default

    @staticmethod
    def _safe_str(fn, *args, default=""):
        try:
            v = fn(*args)
            return str(v) if v is not None else default
        except Exception:
            return default

    @staticmethod
    def _gm_name(team):
        try:
            gm = _rs._team_gm_staff(team)
            if gm is not None:
                name = (getattr(gm, "full_name", None)
                        or getattr(gm, "name", None))
                if name:
                    return str(name)
        except Exception:
            pass
        try:
            return f"{getattr(team, 'team_name', '')} GM"
        except Exception:
            return "Unknown GM"

    @staticmethod
    def _team_name(team):
        try:
            return str(getattr(team, "team_name", "Unknown") or "Unknown")
        except Exception:
            return "Unknown"

    def _collect_rows(self):
        rows = []
        if _rs is None or self.game is None:
            return rows
        try:
            league = getattr(self.game, "league", None)
            user_team = getattr(self.game, "user_team", None)
            teams = list(getattr(league, "teams", []) or [])
            # NHL clubs only: AHL shells made this 63 rows (standings class)
            from .standings import _is_nhl_team
            teams = [t for t in teams if _is_nhl_team(t)]
        except Exception:
            return rows
        user_id = getattr(user_team, "id", None)
        for team in teams:
            try:
                if team is user_team:
                    continue
                if user_id is not None and getattr(team, "id", None) == user_id:
                    continue
                stature = self._safe_int(_rs.gm_stature, team, default=50)
                respect = self._safe_int(
                    _rs.gm_gm_respect, league, user_team, team, default=0)
                heat = self._safe_int(
                    _rs.gm_gm_heat, league, user_team, team, default=0)
                tier = self._safe_str(
                    _rs.respect_tier_label, respect, default="wary")
                trend = self._safe_str(
                    _rs.respect_trend, league, user_team, team,
                    default="steady")
                rows.append({
                    "team": self._team_name(team),
                    "gm": self._gm_name(team),
                    "stature": stature,
                    "respect": respect,
                    "tier": tier,
                    "heat": heat,
                    "trend": trend,
                    "arrow": _TREND_ARROW.get(trend, "\u2192"),
                    "human": is_human_managed(team),
                })
            except Exception:
                continue
        return rows

    def refresh(self):
        if _rs is not None and self.game is not None:
            try:
                user_team = getattr(self.game, "user_team", None)
                own = self._safe_int(_rs.gm_stature, user_team, default=50)
                self._own_stature_lbl.setText(f"Your stature: {own}/100")
            except Exception:
                self._own_stature_lbl.setText("")
        self._rows = self._collect_rows()
        # Default sort: highest respect first (matches the Tkinter view).
        self._rows.sort(key=lambda r: r["respect"], reverse=True)
        self._table.setSortingEnabled(False)
        self._table.setRowCount(len(self._rows))
        for row, r in enumerate(self._rows):
            tier_color = _TIER_COLORS.get(r["tier"], TOKENS["muted"])
            respect_color = (TOKENS["good"] if r["respect"] >= 50
                             else TOKENS["danger"] if r["respect"] <= -25
                             else None)
            heat_color = (TOKENS["danger"] if r["heat"] >= 60
                          else TOKENS["good"] if r["heat"] <= 20
                          else None)
            _team_item = QTableWidgetItem(r["team"])
            try:
                from .spice import team_disc_icon as _team_icon
                _ic = _team_icon(r["team"], 24)
                if _ic is not None:
                    _team_item.setIcon(_ic)
            except Exception:
                pass
            items = [
                _team_item,
                QTableWidgetItem(r["gm"]),
                _NumericItem(str(r["stature"]), r["stature"]),
                _NumericItem(f"{r['respect']:+d}", r["respect"]),
                QTableWidgetItem(r["tier"].capitalize()),
                _NumericItem(str(r["heat"]), r["heat"]),
                QTableWidgetItem(f"{r['arrow']} {r['trend']}"),
            ]
            # Row identity rides on the item: headers are sortable, so
            # currentRow() no longer indexes self._rows after a sort
            # (beta11 lane F: detail panel showed the wrong GM).
            items[0].setData(Qt.UserRole + 1, r)
            if respect_color:
                items[3].setForeground(QColor(respect_color))
            if heat_color:
                items[5].setForeground(QColor(heat_color))
            items[4].setForeground(QColor(tier_color))
            for col, item in enumerate(items):
                self._table.setItem(row, col, item)
        self._table.setSortingEnabled(True)
        self._detail_title.setText("Your standing with"
                                   if self._rows else "Select a GM")
        self._detail_body.setText("")
        if self._table.rowCount():
            self._table.selectRow(0)

    # ------------------------------------------------------------------
    # Detail panel
    # ------------------------------------------------------------------
    def _on_team_click(self, row, col):
        if col != 0:
            return
        item = self._table.item(row, 0)
        r = item.data(Qt.UserRole + 1) if item else None
        if r and self.main_window is not None:
            self.main_window.open_team(r["team"])

    def _on_row_selected(self):
        row = self._table.currentRow()
        if row < 0:
            return
        item = self._table.item(row, 0)
        r = item.data(Qt.UserRole + 1) if item is not None else None
        if not isinstance(r, dict):
            if not (0 <= row < len(self._rows)):
                return
            r = self._rows[row]
        tier = r["tier"]
        self._detail_title.setText(f"{r['gm']}\n{r['team']}")
        own = ""
        if _rs is not None and self.game is not None:
            try:
                own_val = self._safe_int(
                    _rs.gm_stature,
                    getattr(self.game, "user_team", None), default=50)
                own = f"Your stature: {own_val}/100\n"
            except Exception:
                pass
        lines = [
            own + f"Their stature: {r['stature']}/100",
            f"Respect: {r['respect']:+d}  ({r['trend']})",
            f"Heat: {r['heat']}/100",
            "",
            # The blurbs describe how an AI GM treats offers.
            ("Run by another player: respect does not decide how they "
             "answer you." if r.get("human") else _TIER_BLURBS.get(tier, "")),
            "",
            "" if r.get("human") else _TREND_BLURBS.get(r["trend"], ""),
            "",
            "Respect decays toward your stature baseline over time.",
        ]
        self._detail_body.setText("\n".join(lines))
        style_text(self._detail_body, "text_soft", 12)
        try:
            clear_layout(self._detail_lay)
            accent = team_accent(self.game)
            self._detail_lay.addWidget(identity_header(
                r["gm"], r["team"], team_name=r["team"], accent=accent,
                person=True,
                chips=[(tier.upper(),
                        "good" if tier in ("warm", "cordial") else
                        "warn" if tier == "wary" else "bad"),
                       (f"{r['trend'].upper()} {r['arrow']}", "info")]))
            self._detail_lay.addWidget(spice_bar_panel(
                "Relationship", [
                    {"label": "Respect", "value": r["respect"] + 100,
                     "max": 200, "right": f"{r['respect']:+d}",
                     "pill": tier.upper(),
                     "pill_kind": ("good" if r["respect"] >= 50 else
                                   "bad" if r["respect"] <= -25
                                   else "warn")},
                    {"label": "Heat", "value": r["heat"], "max": 100,
                     "right": str(r["heat"]),
                     "pill": ("HOT" if r["heat"] >= 60 else
                              "CALM" if r["heat"] <= 20 else "WARM"),
                     "pill_kind": ("bad" if r["heat"] >= 60 else
                                   "good" if r["heat"] <= 20
                                   else "warn")},
                    {"label": "Stature", "value": r["stature"],
                     "max": 100, "right": str(r["stature"]),
                     "pill_kind": "gold"}],
                accent, team_name=r["team"]))
        except Exception:
            pass
