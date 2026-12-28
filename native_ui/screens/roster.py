"""Roster screen: 5 tabs (NHL / AHL / Prospects / Depth Chart / Salary Cap).

Native port of web_ui roster (templates/roster.html + screens/roster.py +
static/js/roster.js). Calls the game object directly -- no Flask/HTTP.
"""
import re

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTabWidget,
    QLineEdit, QButtonGroup, QTableWidgetItem, QMenu, QMessageBox,
    QInputDialog, QFrame, QGridLayout, QScrollArea, QTableWidget,
    QProgressBar, QHeaderView, QSizePolicy,
)
import importlib  # R18: deferred Tk-module imports use importlib.import_module
                  # (invisible to PyInstaller's static analysis).
from PySide6.QtCore import Qt

from .base import BaseScreen, clear_layout
from .fog_display import morale_tip, morale_word, pot_band, slot_label
from ..widgets.player_table import PlayerTable
from native_ui.safe import safe_call
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_text


# ---------------------------------------------------------------------------
# helpers (ported from web_ui roster.js / screens/roster.py)
# ---------------------------------------------------------------------------

_POSITION_ABBR = {
    "CENTER": "C", "LEFT_WING": "LW", "RIGHT_WING": "RW",
    "LEFT_DEFENSE": "LD", "RIGHT_DEFENSE": "RD", "GOALIE": "G",
    "C": "C", "LW": "LW", "RW": "RW", "LD": "LD", "RD": "RD", "G": "G",
}

_SLOT_RE = re.compile(r"^([A-Z]+?)(\d*)$")


def _clean_position(pos):
    try:
        s = str(pos or "")
        if "." in s:
            s = s.split(".")[-1]
        s = s.strip().upper()
        return _POSITION_ABBR.get(s, s or "?")
    except Exception:
        return "?"


def _pos_group(pos_abbr):
    """F / D / G grouping used by the Pos pill filter."""
    p = (pos_abbr or "").upper()
    if p == "G":
        return "G"
    if p in ("D", "LD", "RD"):
        return "D"
    return "F"


def _fmt_money(v):
    try:
        v = int(v or 0)
    except Exception:
        return "--"
    if v >= 1_000_000:
        return f"${v / 1_000_000:.2f}M"
    if v >= 1_000:
        return f"${v / 1_000:.0f}K"
    return f"${v:,}"


def _player_ovr(p):
    try:
        fn = getattr(p, "overall_rating", None)
        if callable(fn):
            v = fn()
            if v:
                return int(v)
        v = getattr(p, "overall", None)
        if v:
            return int(v)
    except Exception:
        pass
    return 0


def _tier_label(ovr):
    try:
        o = int(ovr or 0)
    except Exception:
        return "?"
    if o >= 90:
        return "Elite"
    if o >= 85:
        return "Top"
    if o >= 80:
        return "1st"
    if o >= 75:
        return "2nd"
    if o >= 70:
        return "3rd"
    if o >= 65:
        return "4th"
    if o >= 60:
        return "Depth"
    return "Minors"


def _health_badges(p):
    badges = []
    try:
        import ir_system as _irs
        st = _irs.ir_status_of(p)
        if st and st != "None":
            badges.append(st)
    except Exception:
        pass
    if safe_call(lambda: bool(getattr(p, "is_injured", False)), False, context="roster/get_is_injured"):
        if "IR" not in badges and "LTIR" not in badges:
            badges.append("INJ")
    try:
        import roster_limits as _rl
        if _rl.is_emergency_filler(p):
            badges.append("EMERGENCY")
    except Exception:
        pass
    return badges


def _morale_label(v):
    if v >= 80:
        return "Elated"
    if v >= 60:
        return "Happy"
    if v >= 40:
        return "Content"
    if v >= 20:
        return "Unhappy"
    return "Angry"


def _player_salary(p):
    """Per-player cap hit: contract salary first (matches finances screen),
    then direct .salary. The direct Player.salary attr is legacy/unset."""
    c = safe_call(lambda: getattr(p, "contract", None), context="roster/get_contract")
    if c is not None:
        hit = safe_call(lambda: int(getattr(c, "salary", 0) or 0), 0, context="roster/get_contract_salary")
        if hit:
            return hit
    return safe_call(lambda: int(getattr(p, "salary", 0) or 0), 0, context="roster/get_player_salary") or 0


def _contract_years(p):
    c = safe_call(lambda: getattr(p, "contract", None), context="roster/get_contract")
    if c is None:
        return 0
    return safe_call(lambda: int(getattr(c, "years_remaining", 0) or 0), 0, context="roster/get_contract_years")


def _jersey_validation(team, player, number):
    """(ok, reason) -- desktop rulebook for a jersey number change.
    Never raises. Ported from web_ui/screens/roster.py."""
    try:
        n = int(number)
    except (TypeError, ValueError):
        return False, "Enter a number between 1 and 98."
    if not (1 <= n <= 98):
        return False, "Numbers run 1-98."
    try:
        import immortality as _im
        from game_classes import PlayerPosition as _PP
        goalie = getattr(player, "primary_position", None) == _PP.GOALIE
        if _im.is_number_retired(team, n) or n in _im.LEAGUE_RETIRED_NUMBERS:
            return False, (f"No. {n} is retired by "
                           f"{getattr(team, 'team_name', 'the club')} "
                           f"-- pick another.")
        if not goalie and n in _im.SKATER_BARRED_NUMBERS:
            return False, (f"No. {n} is reserved for goaltenders "
                           f"-- pick another.")
        taken = set()
        for attr in ("roster", "ahl_roster"):
            for q in (getattr(team, attr, None) or []):
                if q is player:
                    continue
                try:
                    taken.add(int(getattr(q, "jersey_number", 0) or 0))
                except Exception:
                    continue
        if n in taken:
            return False, (f"No. {n} is already worn on the NHL/AHL roster "
                           f"-- pick another.")
        return True, ""
    except Exception:
        return False, "Could not validate the number."


def _unit_label(slot_prefix, idx):
    n = idx if idx else 1
    if slot_prefix in ("LW", "C", "RW"):
        return ("forwards", f"Line {n}", n)
    if slot_prefix in ("LD", "RD"):
        return ("defense", f"Pairing {n}", n)
    if slot_prefix in ("G", "GK"):
        return ("goalies", "Goalies", 0)
    return ("other", "Other", 99)


def _group_lineup(lineup):
    """Group lineup dict into ordered units of slots (player objects)."""
    buckets = {}
    for slot, player in (safe_call(lambda: list(lineup.items()), [], context="roster/group_lineup_items") or []):
        try:
            slot = str(slot or "")
            m = _SLOT_RE.match(slot)
            prefix = m.group(1) if m else ""
            idx = int(m.group(2)) if m and m.group(2) else 1
            group, label, order = _unit_label(prefix, idx)
            buckets.setdefault((group, label, order),
                               []).append((idx, slot, player))
        except Exception:
            continue
    units = []
    group_rank = {"forwards": 0, "defense": 1, "goalies": 2, "other": 3}
    for (group, label, order), slots in sorted(
            buckets.items(),
            key=lambda kv: (group_rank.get(kv[0][0], 9), kv[0][2])):
        slots.sort(key=lambda s: (s[0], s[1]))
        units.append({
            "group": group,
            "label": label,
            "slots": [{"slot": s[1], "player": s[2]} for s in slots],
        })
    return units


# ---------------------------------------------------------------------------
# sortable item (numeric UserRole wins over display text)
# ---------------------------------------------------------------------------

class _SortItem(QTableWidgetItem):
    def __lt__(self, other):
        a = self.data(Qt.UserRole)
        b = other.data(Qt.UserRole)
        if a is not None and b is not None:
            try:
                return float(a) < float(b)
            except (TypeError, ValueError):
                pass
        return self.text() < other.text()


class RosterTable(PlayerTable):
    """PlayerTable with the full web roster columns.

    Columns: # | PLAYER | POS | AGE | OVR | TIER | POT (scout band) |
    ROLE | CAP HIT | YRS | GP | G | A | PTS | +/- | MOR (word) | HEALTH.
    Lane K (tester defect 8): HEALTH was ~25% of the table for the word
    "Healthy", POT was the exact internal ceiling, MOR was identical
    seeded 70s. Now HEALTH is fixed narrow, POT is the scout belief
    band, MOR is a word, and the freed width carries real role/stats
    columns instead of blank. Single-click the player name opens the
    profile; the # column click edits the jersey number; right-click
    shows the row context menu.
    """

    COLUMNS = [
        ("jersey", "#", 40),
        ("name", "PLAYER", 210),
        ("pos", "POS", 46),
        ("age", "AGE", 42),
        ("ovr", "OVR", 46),
        ("tier", "TIER", 58),
        ("pot", "POT", 96),
        ("role", "ROLE", 152),
        ("salary", "CAP HIT", 84),
        ("yrs", "YRS", 38),
        ("gp", "GP", 38),
        ("goals", "G", 36),
        ("assists", "A", 36),
        ("pts", "PTS", 42),
        ("plusminus", "+/-", 42),
        ("morale", "MORALE", 82),
        ("health", "HEALTH", 92),
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.role_map = {}      # player id -> human role label
        self._morale_unvaried = False
        # Only PLAYER stretches; every other column is fixed at its
        # content width (HEALTH stretching was defect 8).
        header = self.horizontalHeader()
        for c, (_key, _label, w) in enumerate(self.COLUMNS):
            header.setSectionResizeMode(
                c, QHeaderView.Stretch if c == 1
                else QHeaderView.Interactive)
            self.setColumnWidth(c, w)
        header.setStretchLastSection(False)

    def set_players(self, players):
        players = list(players or [])
        vals = {int(getattr(p, "morale", 0) or 0) for p in players}
        # Seeded-constant room (career start): word only, no fake spread.
        self._morale_unvaried = len(vals) <= 2 and (
            not vals or max(vals) - min(vals) <= 5)
        super().set_players(players)

    def _set_row(self, row, p):
        from PySide6.QtGui import QColor, QFont
        c = safe_call(lambda: getattr(p, "contract", None), context="roster/get_contract")
        ovr = _player_ovr(p)
        sal = _player_salary(p)
        morale100 = safe_call(lambda: int(getattr(p, "morale", 0) or 0), 0, context="roster/get_morale")
        pot_text, pot_sort, pot_tip = pot_band(p)
        cap = str(getattr(p, "captaincy", "") or "").strip()
        name = safe_call(lambda: getattr(p, "full_name", "?"), "?", context="roster/get_full_name")
        if cap in ("C", "A"):
            name = f"{name}  ({cap})"
        gp = int(getattr(p, "games_played", 0) or 0)
        goals = int(getattr(p, "goals", 0) or 0)
        assists = int(getattr(p, "assists", 0) or 0)
        pts = int(getattr(p, "points", 0) or 0) or (goals + assists)
        pm = int(getattr(p, "plus_minus", 0) or 0)
        health = ", ".join(_health_badges(p)) or "Healthy"
        vals = {
            "jersey": str(safe_call(lambda: getattr(p, "jersey_number", ""), "", context="roster/get_jersey_number")),
            "name": name,
            "pos": _clean_position(safe_call(lambda: getattr(
                p, "primary_position", ""), "", context="roster/get_primary_position")),
            "age": str(safe_call(lambda: getattr(p, "age", "?"), "?", context="roster/get_age")),
            "ovr": str(ovr),
            "tier": _tier_label(ovr),
            "pot": pot_text,
            "role": self.role_map.get(str(getattr(p, "id", "")), "—"),
            "salary": _fmt_money(sal),
            "yrs": str(_contract_years(p)) if c is not None else "--",
            "gp": str(gp), "goals": str(goals), "assists": str(assists),
            "pts": str(pts), "plusminus": f"{pm:+d}" if gp else "—",
            "morale": morale_word(morale100),
            "health": health,
        }
        numeric = {
            "jersey": safe_call(lambda: int(getattr(p, "jersey_number", 0) or 0), 0, context="roster/get_jersey_number"),
            "age": safe_call(lambda: int(getattr(p, "age", 0) or 0), 0, context="roster/get_age"),
            "ovr": ovr, "pot": pot_sort, "salary": sal,
            "yrs": _contract_years(p), "gp": gp, "goals": goals,
            "assists": assists, "pts": pts, "plusminus": pm,
            "morale": morale100,
        }
        for col, (key, _, _) in enumerate(self.COLUMNS):
            item = _SortItem(vals[key])
            if key in numeric:
                item.setData(Qt.UserRole, numeric[key])
            if key == "name":
                item.setData(Qt.UserRole + 1, p)
                item.setToolTip("Click to open profile")
                f = QFont(); f.setBold(True); item.setFont(f)
            elif key == "pot":
                item.setToolTip(pot_tip)
                item.setTextAlignment(Qt.AlignCenter)
            elif key == "jersey":
                item.setToolTip("Click to change jersey number")
                item.setTextAlignment(Qt.AlignCenter)
            elif key == "morale":
                item.setToolTip(morale_tip(morale100, self._morale_unvaried))
                item.setTextAlignment(Qt.AlignCenter)
                if morale100 >= 80:
                    item.setForeground(QColor(TOKENS["good"]))
                elif morale100 < 40:
                    item.setForeground(QColor(TOKENS["danger_light"]))
            elif key == "health":
                # Colour AND word: never colour-only coding.
                item.setForeground(QColor(
                    TOKENS["muted2"] if health == "Healthy"
                    else TOKENS["danger_light"]))
                if health != "Healthy":
                    f = QFont(); f.setBold(True); item.setFont(f)
            elif key == "ovr":
                from native_ui.palette import semantic
                item.setForeground(QColor(
                    semantic("elite") if ovr >= 85 else
                    semantic("strong") if ovr >= 78 else
                    TOKENS["text"] if ovr >= 70 else TOKENS["muted2"]))
                f = QFont(); f.setBold(True); item.setFont(f)
                item.setTextAlignment(Qt.AlignCenter)
            elif key in ("pos", "age", "tier", "yrs", "gp", "goals",
                         "assists", "pts", "plusminus"):
                item.setTextAlignment(Qt.AlignCenter)
                if key in ("pos", "tier"):
                    item.setForeground(QColor(TOKENS["muted"]))
            elif key == "role":
                item.setForeground(QColor(TOKENS["muted"]))
            self.setItem(row, col, item)

    def _on_double_click(self, row, col):
        # Row order may differ from _players after sorting; read the
        # player object off the name cell instead.
        item = self.item(row, 1)
        if item is None:
            return
        p = item.data(Qt.UserRole + 1)
        if p is not None:
            self.player_clicked.emit(p)

    def row_player(self, row):
        item = self.item(row, 1)
        if item is None:
            return None
        return item.data(Qt.UserRole + 1)


# ---------------------------------------------------------------------------
# screen
# ---------------------------------------------------------------------------

BULK_ACTIONS = {
    "nhl": [("Send to AHL", "ahl", False)],
    "ahl": [("Call Up", "nhl", True), ("Return to Junior", "prospects", False)],
    "prospects": [("Promote to AHL", "ahl", True)],
}

TAB_DEFS = [
    ("nhl", "NHL Roster"),
    ("ahl", "AHL Roster"),
    ("prospects", "Prospects"),
    ("depth", "Depth Chart"),
    ("cap", "Salary Cap"),
]


class RosterScreen(BaseScreen):
    """Team roster: NHL / AHL / Prospects / Depth Chart / Salary Cap."""

    title = "Roster"

    def _build_body(self):
        self._headline = QLabel("")
        self._headline.setObjectName("tile-title")
        self._layout.addWidget(self._headline)
        # Density/identity: club strength tiles (was a lone text line)
        self._tiles_host = QWidget()
        self._tiles_lay = QVBoxLayout(self._tiles_host)
        self._tiles_lay.setContentsMargins(0, 0, 0, 0)
        self._layout.addWidget(self._tiles_host)

        # Captaincy-crisis banner (hidden unless a crisis is detected).
        self._crisis_banner = QPushButton("")
        self._crisis_banner.setCursor(Qt.PointingHandCursor)
        self._crisis_banner.setStyleSheet(
            f"QPushButton {{ background: {TOKENS["danger_bg"]}; color: {TOKENS["danger_light"]}; "
            f"font-size: 13px; font-weight: 700; border: 1px solid {TOKENS["danger_bg"]}; "
            "border-radius: 6px; padding: 8px; text-align: left; } "
            f"QPushButton:hover {{ background: {TOKENS["danger_bg"]}; }}")
        # NOTE: QPushButton has no setWordWrap() in Qt -- calling it raises
        # AttributeError and kills _build_body(). Banner text stays single-line.
        self._crisis_banner.clicked.connect(
            lambda: self._try_navigate("morale"))
        self._crisis_banner.hide()
        self._layout.addWidget(self._crisis_banner)

        self._tabs = QTabWidget()
        self._layout.addWidget(self._tabs)

        # --- table tabs ---
        self._views = {}
        for key, label in TAB_DEFS[:3]:
            view = self._make_table_view(key)
            self._tabs.addTab(view["widget"], label)
            self._views[key] = view

        # --- depth chart ---
        depth_w = QWidget()
        depth_layout = QVBoxLayout(depth_w)
        self._depth_scroll = QScrollArea()
        self._depth_scroll.setWidgetResizable(True)
        self._depth_inner = QWidget()
        self._depth_layout = QVBoxLayout(self._depth_inner)
        self._depth_scroll.setWidget(self._depth_inner)
        depth_layout.addWidget(self._depth_scroll)
        self._tabs.addTab(depth_w, "Depth Chart")

        # --- cap ---
        cap_w = QWidget()
        cap_layout = QVBoxLayout(cap_w)
        self._cap_overview = QLabel("")
        self._cap_overview.setWordWrap(True)
        cap_layout.addWidget(self._cap_overview)
        self._cap_bar = QProgressBar()
        self._cap_bar.setRange(0, 1000)
        self._cap_bar.setTextVisible(False)
        self._cap_bar.setFixedHeight(10)
        cap_layout.addWidget(self._cap_bar)
        self._cap_table = QTableWidget()
        self._cap_table.setColumnCount(5)
        self._cap_table.setHorizontalHeaderLabels(
            ["Player", "Pos", "Cap Hit", "Yrs", "Clauses"])
        self._cap_table.verticalHeader().setVisible(False)
        self._cap_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._cap_table.setSelectionBehavior(QTableWidget.SelectRows)
        _ch = self._cap_table.horizontalHeader()
        _ch.setSectionResizeMode(0, QHeaderView.Stretch)
        for _c, _w in ((1, 60), (2, 110), (3, 60), (4, 110)):
            _ch.setSectionResizeMode(_c, QHeaderView.Interactive)
            self._cap_table.setColumnWidth(_c, _w)
        _ch.setStretchLastSection(False)
        self._cap_table.setSortingEnabled(True)
        self._cap_table.cellDoubleClicked.connect(self._on_cap_double_click)
        self._cap_table.cellClicked.connect(
            lambda r, c: c == 0 and self._on_cap_double_click(r, c))
        cap_layout.addWidget(self._cap_table)
        self._tabs.addTab(cap_w, "Salary Cap")

        self._tabs.currentChanged.connect(self._on_tab_changed)

    # -- table view construction -------------------------------------------

    def _make_table_view(self, key):
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(0, 4, 0, 4)

        # toolbar: filters + search
        toolbar = QHBoxLayout()
        toolbar.setSpacing(12)
        filters = {"pos": "All", "age": "All", "ovr": "All", "search": ""}
        toolbar.addWidget(QLabel("Pos"))
        toolbar.addWidget(self._make_pills(
            ["All", "F", "D", "G"], "All",
            lambda v: self._set_filter(key, "pos", v)))
        toolbar.addWidget(QLabel("Age"))
        toolbar.addWidget(self._make_pills(
            ["All", "U23", "23-29", "30+"], "All",
            lambda v: self._set_filter(key, "age", v)))
        toolbar.addWidget(QLabel("OVR"))
        toolbar.addWidget(self._make_pills(
            ["All", "70+", "80+", "90+"], "All",
            lambda v: self._set_filter(key, "ovr", v)))
        search = QLineEdit()
        search.setPlaceholderText("Search name...")
        search.setMaximumWidth(200)
        search.textChanged.connect(
            lambda t: self._set_filter(key, "search", t))
        toolbar.addWidget(search)
        toolbar.addStretch()
        layout.addLayout(toolbar)

        # bulk actions
        bulk_bar = QHBoxLayout()
        bulk_bar.setSpacing(8)
        for label, to, primary in BULK_ACTIONS[key]:
            btn = QPushButton(label)
            if primary:
                btn.setObjectName("primary-btn")
            btn.clicked.connect(
                lambda checked=False, _to=to, _key=key: self._bulk_move(
                    _key, _to))
            bulk_bar.addWidget(btn)
        if key == "nhl":
            edit = QPushButton("Edit Lines")
            edit.setObjectName("primary-btn")
            edit.clicked.connect(lambda: self._try_navigate("lines"))
            bulk_bar.addWidget(edit)
        bulk_bar.addStretch()
        layout.addLayout(bulk_bar)

        # table
        table = RosterTable()
        table.player_clicked.connect(self._open_profile)
        table.cellClicked.connect(
            lambda r, c, _key=key: self._on_cell_clicked(_key, r, c))
        table.customContextMenuRequested.connect(
            lambda pos, _key=key: self._on_context_menu(_key, pos))
        layout.addWidget(table)

        # summary
        summary = QLabel("")
        layout.addWidget(summary)

        return {"widget": w, "table": table, "filters": filters,
                "summary": summary, "players": []}

    def _make_pills(self, values, default, on_change):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(4)
        group = QButtonGroup(self)
        for v in values:
            b = QPushButton(str(v))
            b.setCheckable(True)
            b.setChecked(v == default)
            b.setCursor(Qt.PointingHandCursor)
            b.setObjectName("chip-btn")
            group.addButton(b)
            b.clicked.connect(lambda checked, _v=v: on_change(_v))
            h.addWidget(b)
        return w

    def _try_navigate(self, name):
        try:
            self.navigate_to(name)
        except Exception:
            modal.information(
                self, name.title(),
                f"The {name} screen is not available in this build yet.")

    # -- data ---------------------------------------------------------------

    def _resolve_gm(self):
        return (safe_call(lambda: getattr(self.game, "game_manager", None),
                          context="roster/resolve_gm")
                or self.game)

    def _user_team(self):
        gm = self._resolve_gm()
        return (safe_call(lambda: gm.user_team,
                          context="roster/user_team")
                or safe_call(lambda: getattr(self.game, "user_team", None),
                             context="roster/user_team_fallback"))

    def _team_lists(self):
        team = self._user_team()
        if team is None:
            return [], [], []
        nhl = safe_call(lambda: list(team.roster), [],
                        context="roster/team_lists") or []
        ahl = safe_call(lambda: list(getattr(team, "ahl_roster", [])),
                        [], context="roster/team_lists") or []
        pros = safe_call(lambda: list(getattr(team, "prospects", [])),
                         [], context="roster/team_lists") or []
        return nhl, ahl, pros

    def refresh(self):
        self._load_table("nhl")
        self._load_table("ahl")
        self._load_table("prospects")
        self._load_depth()
        self._load_cap()
        self._update_headline()
        self._update_crisis_banner()

    def _update_crisis_banner(self):
        """Show a captaincy-crisis banner when the room is in crisis."""
        try:
            self._crisis_banner.hide()
            team = self._user_team()
            if team is None:
                return
            gm = self._resolve_gm()
            league = safe_call(lambda: getattr(gm, "league", None), context="roster/load_league")
            crisis = None
            try:
                _dr = importlib.import_module("dressing_room")
                # Prefer a stored crisis flag; fall back to live detection.
                dr = _dr.ensure_dressing_room_fields(team)
                if dr.get("captaincy_crisis"):
                    detail = dict(dr.get("captaincy_crisis_detail") or {})
                    crisis = {"captain_name": detail.get("captain_name", ""),
                              "severity": detail.get("severity", 1)}
                else:
                    hit = _dr.detect_captaincy_crisis(team, league)
                    if hit is not None:
                        crisis = {"captain_name": hit.get("captain_name", ""),
                                  "severity": hit.get("severity", 1)}
            except Exception:
                crisis = None
            if not crisis:
                return
            sev = "\U0001F534" * max(1, int(crisis.get("severity", 1) or 1))
            cap = crisis.get("captain_name", "") or "your captain"
            self._crisis_banner.setText(
                f"{sev}  Captaincy crisis: {cap} is losing the room.  "
                f"Click to open Morale →")
            self._crisis_banner.show()
        except Exception:
            try:
                self._crisis_banner.hide()
            except Exception:
                pass

    def _update_headline(self):
        counts = {k: len(self._views[k]["players"]) for k in self._views}
        self._headline.hide()  # strip below carries the same counts
        try:
            from .base import clear_layout as _cl, _ovr, _pos
            from native_ui.team_colors import colors
            team = self._user_team()
            roster = list(getattr(team, "roster", []) or []) if team else []
            c = colors(getattr(team, "team_name", "") if team else "")
            top = sorted(roster, key=_ovr, reverse=True)
            def avg(pool):
                return str(round(sum(_ovr(p) for p in pool) / len(pool))) \
                    if pool else "—"
            fwds = [p for p in top if _pos(p) in ("LW", "C", "RW")]
            defs = [p for p in top if _pos(p) in ("LD", "RD", "D")]
            goal = [p for p in top if _pos(p) == "G"]
            cap_txt = ""
            try:
                from salary_cap_system import cap_breakdown
                cap_txt = f"  ·  Cap space {_fmt_money(cap_breakdown(team)['space'])}"
            except Exception:
                pass
            mor = [int(getattr(p, "morale", 0) or 0) for p in roster]
            mor_txt = (f"  ·  Room morale {morale_word(sum(mor)/len(mor))}"
                       if mor else "")
            _cl(self._tiles_lay)
            strip = QFrame()
            strip.setStyleSheet(
                f"QFrame {{ background:{c['wash']}; "
                f"border-left:6px solid {c['primary']}; "
                f"border-bottom:2px solid {c['secondary']}; "
                "border-radius:4px; }")
            h = QHBoxLayout(strip)
            h.setContentsMargins(10, 5, 10, 5); h.setSpacing(10)
            chip = QLabel(f"{c['abbr']}")
            chip.setStyleSheet(
                f"background:{c['primary']}; color:{c['on_primary']}; "
                "font-weight:900; border-radius:3px; padding:2px 8px;")
            h.addWidget(chip)
            best = (f"{getattr(top[0], 'full_name', '—')} {_ovr(top[0])}"
                    if top else "—")
            info = QLabel(
                f"<b>{getattr(team, 'team_name', '') if team else ''}</b>"
                f"  ·  {counts.get('nhl', 0)}/23 NHL"
                f"  ·  {counts.get('ahl', 0)} AHL"
                f"  ·  {counts.get('prospects', 0)} Prospects"
                f"  ·  Top-18 OVR <b>{avg(top[:18])}</b>"
                f"  ·  F <b>{avg(fwds[:12])}</b>  D <b>{avg(defs[:6])}</b>"
                f"  G <b>{avg(goal[:1])}</b>"
                f"  ·  Best <b>{best}</b>{cap_txt}{mor_txt}")
            info.setWordWrap(True)
            h.addWidget(info, 1)
            self._tiles_lay.addWidget(strip)
        except Exception as e:
            print(f"[roster] identity strip failed: {e}")

    def _role_map(self):
        """player id -> human role from the saved lineup (Line 1, PP1...).
        Internal slot ids are translated, never shown raw."""
        team = self._user_team()
        lineup = getattr(team, "lineup", None) or {} if team else {}
        roles = {}
        # Native slot keys only; sim keys (F1_LW, PP1_F_LW, D1_L) are
        # the same assignments in engine spelling and must not double up.
        native = re.compile(
            r"^(LW|C|RW)[1-4]$|^D[1-6]$|^G[12]$"
            r"|^(PP|PK)[12]_(LW|C|RW|D[12]|F[12])$")
        # ES role wins; special teams appended. Sort so ES lands first.
        for slot, player in sorted(lineup.items(),
                                   key=lambda kv: "_" in str(kv[0])):
            if player is None or not native.match(str(slot)):
                continue
            pid = str(getattr(player, "id", ""))
            label = slot_label(slot)
            if pid not in roles:
                roles[pid] = label.split(" · ")[0]
            elif ("Power Play" in label or "Penalty Kill" in label) \
                    and label.split(" · ")[0] not in roles[pid]:
                roles[pid] += " + " + label.split(" · ")[0].replace(
                    "Power Play ", "PP").replace("Penalty Kill ", "PK")
        return roles

    def _on_tab_changed(self, idx):
        key = TAB_DEFS[idx][0]
        if key == "ahl":
            # The full AHL experience (standings, scores, Calder race,
            # farm-club roster, prospects) lives on the AhIScreen -- the
            # tab is a shortcut there, not a second roster table.
            # Reset to the NHL tab so a return visit doesn't strand the
            # tab bar on a tab that always navigates away.
            self._tabs.blockSignals(True)
            try:
                self._tabs.setCurrentIndex(0)
            finally:
                self._tabs.blockSignals(False)
            self._try_navigate("ahl")
            return
        if key in self._views:
            self._load_table(key)
        elif key == "depth":
            self._load_depth()
        elif key == "cap":
            self._load_cap()

    # -- table tabs ----------------------------------------------------------

    def _load_table(self, key):
        view = self._views[key]
        nhl, ahl, pros = self._team_lists()
        players = {"nhl": nhl, "ahl": ahl, "prospects": pros}[key]
        view["players"] = list(players)
        self._render_table(key)

    def _set_filter(self, key, name, value):
        self._views[key]["filters"][name] = value
        self._render_table(key)

    def _filtered(self, key):
        f = self._views[key]["filters"]
        out = []
        for p in self._views[key]["players"]:
            if f["pos"] != "All":
                pos = _clean_position(safe_call(lambda: getattr(
                    p, "primary_position", ""), "", context="roster/get_primary_position"))
                if _pos_group(pos) != f["pos"]:
                    continue
            age = safe_call(lambda: int(getattr(p, "age", 0) or 0), 0, context="roster/get_age")
            if f["age"] == "U23" and age >= 23:
                continue
            if f["age"] == "23-29" and (age < 23 or age > 29):
                continue
            if f["age"] == "30+" and age < 30:
                continue
            if f["ovr"] != "All" and _player_ovr(p) < int(f["ovr"].rstrip("+")):
                continue
            if f["search"]:
                name = safe_call(lambda: getattr(p, "full_name", ""), "", context="roster/get_full_name")
                if f["search"].lower() not in str(name).lower():
                    continue
            out.append(p)
        return out

    def _render_table(self, key):
        view = self._views[key]
        players = self._filtered(key)
        if key == "nhl":
            view["table"].role_map = self._role_map()
        else:
            view["table"].role_map = {
                str(getattr(p, "id", "")): (
                    str(getattr(p, "playing_where", "") or "")
                    or ("AHL" if key == "ahl" else "Prospect"))
                for p in view["players"]}
        view["table"].set_players(players)
        n = len(view["players"])
        note = ""
        if getattr(view["table"], "_morale_unvaried", False) and players:
            note = ("  ·  Morale shown as a word: the room starts at one "
                    "seeded level and differentiates with results/role")
        view["summary"].setText(
            f"{len(players)} shown  ·  {n} total"
            f"  ·  POT is the scout band, not an exact ceiling{note}")

    # -- jersey editing -------------------------------------------------------

    def _on_cell_clicked(self, key, row, col):
        if col == 1:  # player name: single-click opens profile
            player = self._views[key]["table"].row_player(row)
            if player is not None:
                self._open_profile(player)
            return
        if col != 0:  # jersey column edits; other columns just select
            return
        table = self._views[key]["table"]
        player = table.row_player(row)
        if player is None:
            return
        cur = safe_call(lambda: int(getattr(player, "jersey_number", 0) or 0), 0, context="roster/get_jersey_number")
        name = safe_call(lambda: getattr(player, "full_name", "?"), "?", context="roster/get_full_name")
        n, ok = modal.get_int(
            self, "Jersey Number",
            f"Number for {name} (current #{cur}).\n"
            f"Retired numbers stay retired; goalie numbers stay with "
            f"goalies; duplicates blocked.",
            cur, 1, 98)
        if not ok or n == cur:
            return
        team = self._user_team()
        valid, reason = _jersey_validation(team, player, n)
        if not valid:
            modal.warning(self, "Jersey Number", reason)
            return
        try:
            player.jersey_number = n
        except Exception as e:
            modal.warning(
                self, "Jersey Number", f"Could not set number: {e}")
            return
        self._render_table(key)

    # -- context menu ----------------------------------------------------------

    def _on_context_menu(self, key, pos):
        table = self._views[key]["table"]
        index = table.indexAt(pos)
        if not index.isValid():
            return
        player = table.row_player(index.row())
        if player is None:
            return
        menu = QMenu(self)
        menu.addAction("View Profile",
                       lambda: self._open_profile(player))
        menu.addAction("Add to Trade Block",
                       lambda: self._add_trade_block(player))
        menu.addAction("Contract Extension",
                       lambda: self._open_contracts(player))
        # IR place/activate -- mirrors EntityContextMenu.player_menu.
        try:
            import ir_system as _irs
            _ir_status = _irs.ir_status_of(player)
        except Exception:
            _ir_status = "None"
        if _ir_status in ("IR", "LTIR"):
            menu.addAction(f"Activate from {_ir_status}",
                           lambda: self._ir_activate(player))
        else:
            menu.addAction("Place on IR",
                           lambda: self._ir_place(player, "IR"))
            menu.addAction("Place on LTIR",
                           lambda: self._ir_place(player, "LTIR"))
        if key == "prospects" and getattr(player, "contract", None) is None:
            menu.addAction("Offer ELC",
                           lambda: self._open_contracts(player, elc=True))
        menu.exec(table.viewport().mapToGlobal(pos))

    def _open_profile(self, player):
        try:
            self.main_window.show_player(player)
        except Exception:
            try:
                self.navigate_to("player")
            except Exception:
                pass

    def _add_trade_block(self, player):
        """Right-click 'Add to Trade Block': open the TradeBlockScreen
        with the player on the block. Delegates to the shared context-
        menu helper so both right-click paths run the same code."""
        try:
            from ..widgets.context_menu import EntityContextMenu
            EntityContextMenu._add_trade_block(
                self.main_window, self.game, player)
        except Exception as e:
            modal.warning(self, "Trade Block",
                                f"Could not open the trade block: {e}")

    def _open_contracts(self, player, elc=False):
        """Right-click 'Contract Extension' / 'Offer ELC': open the Contracts
        screen deep-linked to the player via set_player(player, elc=...),
        following the main_window.show_player deep-link pattern. The player
        and ELC/extension mode are no longer discarded on navigation."""
        try:
            self.navigate_to("contracts")
            scroll = self.main_window._screens.get("contracts")
            inner = scroll.widget() if scroll is not None and hasattr(
                scroll, "widget") else scroll
            setter = getattr(inner, "set_player", None)
            if callable(setter):
                setter(player, elc=elc)
            else:
                raise RuntimeError("contracts screen has no set_player")
        except Exception:
            what = "an entry-level contract" if elc else "a contract extension"
            name = safe_call(lambda: getattr(player, "full_name", "?"), "?", context="roster/get_full_name")
            modal.information(
                self, "Contracts",
                f"Offer {what} to {name} on the Contracts screen, "
                f"which is not available in this build yet.")

    def _ir_place(self, player, kind):
        """Place a player on IR/LTIR. Delegates to the shared context-menu
        helper so both right-click paths run the same code."""
        try:
            from ..widgets.context_menu import EntityContextMenu
            EntityContextMenu._ir_place(self.main_window, player, kind)
        except Exception as e:
            modal.warning(self, "Injured Reserve",
                                f"Could not place on {kind}: {e}")

    def _ir_activate(self, player):
        """Activate a player off IR/LTIR. Delegates to the shared helper."""
        try:
            from ..widgets.context_menu import EntityContextMenu
            EntityContextMenu._ir_activate(self.main_window, player)
        except Exception as e:
            modal.warning(self, "Injured Reserve",
                                f"Could not activate: {e}")

    # -- bulk moves ------------------------------------------------------------

    def _selected_players(self, key):
        table = self._views[key]["table"]
        rows = {i.row() for i in table.selectedIndexes()}
        return [table.row_player(r) for r in sorted(rows)
                if table.row_player(r) is not None]

    def _bulk_move(self, key, to):
        players = self._selected_players(key)
        if not players:
            modal.information(
                self, "Roster Move", "Select players first.")
            return
        dest = {"nhl": "NHL", "ahl": "AHL", "prospects": "prospects"}[to]
        ok = modal.question(
            self, "Roster Move",
            f"Move {len(players)} player(s) to {dest}?")
        if ok != QMessageBox.Yes:
            return
        moved, errors = self._move_players(players, key, to)
        if errors:
            modal.warning(
                self, "Roster Move",
                f"Moved {moved}. Some moves blocked:\n" + "\n".join(errors))
        elif moved:
            modal.information(
                self, "Roster Move", f"Moved {moved} player(s).")
        for k in self._views:
            self._load_table(k)
        self._update_headline()

    def _move_players(self, players, frm, to):
        """CBA-validated roster moves. Port of execute_roster_move
        (web_ui/screens/roster.py) -- runs synchronously on the Qt thread.

        Move-type matrix (each with its own validation):
          prospects -> nhl/ahl : promotion (ELC gate, CHL-NHL agreement,
                                 23-man NHL limit)
          ahl -> nhl           : recall (23-man NHL limit, AHL
                                 paper-transaction gate)
          nhl -> ahl           : demotion (waiver check: eligible players
                                 go on the 2-day wire and stay rostered;
                                 exempt players go straight down)
          nhl/ahl -> prospects : junior return (junior-aged CHL check)

        All mutations go through Team.remove_player / Team.add_player so
        team_name, last_team_name, season-history stints, and history stay
        consistent (direct list surgery skipped all of these -- and the old
        src.remove() even operated on a list() copy, duplicating players
        instead of moving them).

        Affiliate sync: none needed. AHL clubs are level-2 Team shells that
        own no players of their own -- ahl_league.py reads the farm roster
        dynamically as ahl_team.parent_team.ahl_roster (the NHL club's own
        list, the sole source of truth). Mutating the NHL club's lists in
        place via the Team APIs keeps the affiliate view current
        automatically.

        NHL capacity uses roster_limits.active_roster_count (excludes
        IR/LTIR, on-waivers, emergency fillers, and players without active
        contracts) against roster_limits.ACTIVE_ROSTER_MAX.

        Waiver eligibility is tri-state: eligible -> 2-day wire placement
        (player stays rostered); exempt -> direct demotion via the Team
        APIs; unknown (lookup failure) -> the demotion is BLOCKED with a
        visible error instead of silently bypassing waivers.
        """
        team = self._user_team()
        if team is None:
            return 0, ["no team"]
        if frm == to:
            # OBS-4: no-op move -- the players are already on the
            # destination roster. Skip every CBA check (including the
            # NHL capacity gate, which would otherwise fire a bogus
            # "roster full" error on an NHL->NHL non-move) and skip the
            # remove/add cycle, which would stamp spurious history
            # stints for a move that changed nothing.
            return 0, []
        src_map = {
            "nhl": safe_call(lambda: list(team.roster), [],
                             context="roster/move_src_lists") or [],
            "ahl": safe_call(lambda: list(getattr(team, "ahl_roster", [])),
                             [], context="roster/move_src_lists") or [],
            "prospects": safe_call(
                lambda: list(getattr(team, "prospects", [])), [],
                context="roster/move_src_lists") or [],
        }
        src = src_map.get(frm, [])
        # Team.add_player roster_type values ("roster" = NHL).
        roster_type = {"nhl": "roster", "ahl": "ahl",
                       "prospects": "prospects"}.get(to)
        if roster_type is None:
            return 0, ["bad destination"]
        by_id = {str(safe_call(lambda: getattr(p, "id", ""), "",
                                   context="roster/move_player_lookup")): p
                 for p in src}
        wanted = [by_id.get(str(safe_call(lambda: getattr(p, "id", ""),
                                          context="roster/move_player_lookup")))
                  for p in players]
        wanted = [p for p in wanted if p is not None]
        try:
            import game_classes as _gc
        except Exception:
            _gc = None
        moved, errors = 0, []
        is_promotion = frm == "prospects" and to in ("nhl", "ahl")
        is_recall = frm == "ahl" and to == "nhl"
        is_demotion = frm == "nhl" and to == "ahl"
        is_junior_return = frm in ("nhl", "ahl") and to == "prospects"
        for player in wanted:
            name = safe_call(lambda: getattr(player, "full_name", "?"), "?",
                             context="roster/move_player_name")
            # --- NHL active-roster limit: EVERY move into the NHL,
            # --- regardless of source (promotion OR recall). Canonical
            # --- count excludes IR/LTIR, on-waivers, emergency fillers,
            # --- and players without active contracts.
            if to == "nhl":
                try:
                    import roster_limits as _rl
                    _active_n = _rl.active_roster_count(team)
                    _active_max = _rl.ACTIVE_ROSTER_MAX
                except Exception:
                    _active_n = len(
                        safe_call(lambda: list(team.roster), [],
                                  context="roster/active_count_fallback")
                        or [])
                    _active_max = 23
                if _active_n >= _active_max:
                    errors.append(f"{name}: NHL roster full ({_active_max})")
                    continue
            if is_promotion:
                if to == "ahl" and _gc is not None:
                    try:
                        if not _gc.prospect_ahl_eligible(player):
                            errors.append(
                                f"{name}: not AHL-eligible "
                                f"(CHL-NHL agreement)")
                            continue
                    except Exception:
                        pass
                if getattr(player, "contract", None) is None:
                    errors.append(
                        f"{name}: needs an entry-level contract first")
                    continue
                try:
                    player.playing_where = "NHL" if to == "nhl" else "AHL"
                except Exception:
                    pass
            elif is_recall:
                # New-CBA paper-transaction rule (mirrors windows.py
                # move_player): a player assigned to the AHL must play at
                # least one game down there before he can be recalled.
                try:
                    import ahl_system as _ahl_gate
                    _block = _ahl_gate.ahl_recall_block_reason(player)
                except Exception:
                    _block = None
                if _block:
                    errors.append(f"{name}: recall blocked ({_block})")
                    continue
                try:
                    player.playing_where = "NHL"
                except Exception:
                    pass
            elif is_demotion:
                # Waiver check (mirrors waivers.py _place_on_waivers /
                # _demote_exempt): eligible players go on the 2-day wire
                # and STAY rostered -- the move does not complete here.
                # Exempt players go straight down via the Team APIs below.
                #
                # Tri-state: eligible -> wire; exempt -> direct demotion;
                # unknown (lookup failure) -> BLOCK with a visible error.
                # Treating "unknown" as exempt would silently bypass
                # waivers, so it must never fall through to the direct
                # demotion path.
                try:
                    import waiver_logic as _wl
                    _eligible = bool(_wl.is_waiver_eligible(player))
                except Exception as e:
                    errors.append(
                        f"{name}: waiver eligibility check failed "
                        f"({e or 'unknown error'}) -- demotion blocked")
                    continue
                if _eligible:
                    try:
                        from .waivers import _place_on_waivers as _pow
                        ok, msg = _pow(self.game, player)
                    except Exception as e:
                        ok, msg = False, str(e)
                    if ok:
                        errors.append(
                            f"{name}: placed on waivers (2-day wire) -- "
                            f"stays on NHL roster until he clears")
                    else:
                        errors.append(
                            f"{name}: waiver placement failed "
                            f"({msg or 'unknown error'})")
                    continue
                try:
                    player.playing_where = "AHL"
                except Exception:
                    pass
                # Stamp the AHL assignment (new-CBA recall gate).
                try:
                    import ahl_system as _ahl_stamp
                    _ahl_stamp.stamp_ahl_assignment(player)
                except Exception:
                    pass
            elif is_junior_return:
                if getattr(player, "contract", None) is not None \
                        and _gc is not None:
                    try:
                        track = _gc.junior_track_of(player)
                        jage = int(getattr(player, "age", 20) or 20)
                        if not (track == "CHL" and jage < 20):
                            errors.append(
                                f"{name}: only junior-aged CHL prospects "
                                f"can return to junior")
                            continue
                    except Exception:
                        pass
                try:
                    if _gc is not None:
                        player.playing_where = _gc.junior_assignment_label(
                            player)
                    else:
                        player.playing_where = "Junior"
                except Exception:
                    pass
            # --- Execute via the Team APIs (never raw list surgery) ---
            try:
                team.remove_player(player)
                team.add_player(player, roster_type)
                moved += 1
            except Exception as e:
                errors.append(f"{name}: move failed ({e})")
        return moved, errors

    # -- depth chart -------------------------------------------------------------

    def _lines_units(self, team):
        lineup = safe_call(lambda: getattr(team, "lineup", None), None, context="roster/get_lineup") or {}
        if not lineup or not lineup.get("Forwards"):
            # Fresh game: use the game's own best-lines algorithm.
            try:
                from quick_sim import best_lines
                raw = best_lines(team) or {}
                norm = {}
                for k, v in raw.items():
                    ks = str(k)
                    if ks.startswith("F") and "_" in ks:
                        parts = ks.split("_", 1)
                        norm[f"{parts[1]}{parts[0][1:]}"] = v
                    elif ks.startswith("D") and "_" in ks:
                        parts = ks.split("_", 1)
                        side = "L" if parts[1] == "L" else "R"
                        norm[f"{side}D{parts[0][1:]}"] = v
                    elif ks in ("G1", "G2"):
                        norm[ks] = v
                lineup = norm
            except Exception:
                lineup = {}
        return _group_lineup(lineup)

    def _load_depth(self):
        clear_layout(self._depth_layout)
        team = self._user_team()
        if team is None:
            self._depth_layout.addWidget(QLabel("No team loaded."))
            return
        units = self._lines_units(team)
        if not units:
            self._depth_layout.addWidget(QLabel("No lines set."))
        for unit in units:
            frame = QFrame()
            frame.setObjectName("tile")
            fl = QVBoxLayout(frame)
            title = QLabel(unit["label"])
            title.setObjectName("tile-title")
            fl.addWidget(title)
            grid = QGridLayout()
            grid.setSpacing(6)
            for i, slot in enumerate(unit["slots"]):
                p = slot["player"]
                if p is not None:
                    name = safe_call(lambda: getattr(p, "full_name", "?"), "?", context="roster/get_full_name")
                    pos = _clean_position(safe_call(lambda: getattr(
                        p, "primary_position", ""), "", context="roster/get_primary_position"))
                    btn = QPushButton(
                        f"{slot_label(slot['slot'])}: {name}  "
                        f"({pos} · {_player_ovr(p)} OVR)")
                    btn.setCursor(Qt.PointingHandCursor)
                    btn.clicked.connect(
                        lambda checked=False, _p=p: self._open_profile(_p))
                    grid.addWidget(btn, i // 2, i % 2)
                else:
                    lab = QLabel(f"{slot_label(slot['slot'])}: Empty")
                    style_text(lab, "faint")
                    grid.addWidget(lab, i // 2, i % 2)
            fl.addLayout(grid)
            self._depth_layout.addWidget(frame)
        self._depth_layout.addStretch()

    # -- salary cap ---------------------------------------------------------------

    def _load_cap(self):
        team = self._user_team()
        if team is None:
            self._cap_overview.setText("No team loaded.")
            return
        try:
            from salary_cap_system import cap_breakdown
            bd = cap_breakdown(team)
            cap = bd["cap"]
            total = bd["total"]
            space = bd["space"]
            dead = bd["dead_cap"]
            extra = {
                "Retained": bd.get("seeded_retained", 0),
                "Overage": bd.get("seeded_overage", 0),
                "Buyouts": bd.get("seeded_buyout", 0),
            }
        except Exception:
            cap = safe_call(lambda: getattr(team, "salary_cap", 104_000_000),
                        104_000_000, context="roster/get_salary_cap") or 104_000_000
            nhl, _, _ = self._team_lists()
            total = sum(_player_salary(p) for p in nhl)
            space = cap - total
            dead = 0
            extra = {}
        pct = round(total / cap * 100, 1) if cap else 0
        self._cap_bar.setValue(int(min(100, pct) * 10))

        lines = [
            f"Salary Cap: {_fmt_money(cap)}",
            f"Payroll: {_fmt_money(total)}  ({pct}%)",
            f"Cap Space: {_fmt_money(space)}",
        ]
        if dead:
            lines.append(f"Dead Cap: {_fmt_money(dead)}")
        for k, v in extra.items():
            if v:
                lines.append(f"{k}: {_fmt_money(v)}")
        self._cap_overview.setText("   ·   ".join(lines))

        nhl, _, _ = self._team_lists()
        contracts = []
        for p in nhl:
            c = safe_call(lambda: getattr(p, "contract", None), context="roster/get_contract")
            clauses = []
            if c is not None and safe_call(
                    lambda: bool(getattr(c, "no_movement_clause", False)),
                    False, context="roster/get_no_movement_clause"):
                clauses.append("NMC")
            elif c is not None and safe_call(
                    lambda: bool(getattr(c, "no_trade_clause", False)),
                    False, context="roster/get_no_trade_clause"):
                clauses.append("NTC")
            contracts.append({
                "name": safe_call(lambda: getattr(p, "full_name", "?"), "?", context="roster/get_full_name"),
                "pos": _clean_position(safe_call(lambda: getattr(
                    p, "primary_position", ""), "", context="roster/get_primary_position")),
                "salary": _player_salary(p),
                "yrs": _contract_years(p) if c is not None else "--",
                "clauses": " ".join(clauses),
                "player": p,
            })
        contracts.sort(key=lambda c: c["salary"], reverse=True)

        self._cap_table.setSortingEnabled(False)
        self._cap_table.setRowCount(len(contracts))
        for r, cinfo in enumerate(contracts):
            cells = [cinfo["name"], cinfo["pos"],
                     _fmt_money(cinfo["salary"]), str(cinfo["yrs"]),
                     cinfo["clauses"]]
            for col, text in enumerate(cells):
                item = _SortItem(text)
                if col == 2:
                    item.setData(Qt.UserRole, cinfo["salary"])
                if col == 0:
                    item.setData(Qt.UserRole + 1, cinfo["player"])
                self._cap_table.setItem(r, col, item)
        self._cap_table.setSortingEnabled(True)

    def _on_cap_double_click(self, row, col):
        item = self._cap_table.item(row, 0)
        if item is None:
            return
        p = item.data(Qt.UserRole + 1)
        if p is not None:
            self._open_profile(p)
