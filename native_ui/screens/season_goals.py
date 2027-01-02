"""Season Goals: GM sets per-player season targets in preseason.

Port of main.open_season_goals_window (Tkinter non-modal popup).

Hit: +4 to two relevant attributes, +5 potential, +10 morale (young
<24 who smash the goal by 20%+ can also jump a potential grade).
Miss: -5 morale, no attribute penalty -- ambition is rewarded, not
punished. Includes the nested "Set Goal" dialog (300x180-style).
"""
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QAbstractItemView, QDialog, QFormLayout, QComboBox,
    QSpinBox, QDialogButtonBox, QMessageBox, QHeaderView,
)
from PySide6.QtCore import Qt

from .base import (BaseScreen, make_table, player_pos, cross_link_row,
                   decorate_player_row, pot_text, last_season_line,
                   avatar_icon, pos_pill, pill_label, ovr_pill)
from native_ui.dialogs import modal
from native_ui.theme import style_text

try:
    import season_goals as _sg
except Exception:
    _sg = None


def _career_date(screen):
    """In-game date (never the real-world calendar)."""
    for obj in (getattr(screen, "game", None),
                getattr(screen, "_game", None),
                getattr(getattr(screen, "game", None),
                        "game_manager", None)):
        d = getattr(obj, "current_date", None)
        if d is not None and hasattr(d, "month"):
            return d
    return None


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


def suggested_target(player, goal_type):
    """(target, basis) inside the range the rules allow."""
    target, basis = _suggested_target(player, goal_type)
    if goal_type != "gaa":
        # Never suggest what the rules would turn down.
        from season_goals import _goal_floor
        target = max(target, _goal_floor(player, goal_type))
    low, high = _sg.GOAL_TARGET_RANGES.get(goal_type, (1, target))
    return max(low, min(high, target)), basis


def _suggested_target(player, goal_type):
    """(target, basis) preseason-usable suggestion.

    Last season scaled to 84 games + ~10% stretch when LS exists;
    otherwise an OVR/age projection (young players projected up,
    veterans flat). Never a bare default 20 for everyone."""
    ls = last_season_line(player)
    age = int(getattr(player, "age", 26) or 26)
    from salary_cap_system import _public_belief_overall
    ovr = int(_public_belief_overall(player))
    stretch = 1.15 if age < 24 else 1.10 if age <= 29 else 1.03
    if goal_type == "gaa":
        stretch = 2 - stretch       # fewer is better
    if ls and ls["gp"] >= 20:
        per82 = lambda v: v / ls["gp"] * 84
        base = {"goals": per82(ls["g"]), "assists": per82(ls["a"]),
                "points": per82(ls["pts"]), "games_played": 78,
                "wins": ls["w"] / max(1, ls["gp"]) * 55,
                "hits": None, "blocked_shots": None,
                "takeaways": None, "shutouts": None,
                "save_pct": int(ls["sv_pct"] * 1000) if ls["sv_pct"] else None,
                "gaa": None}.get(goal_type)
        if base:
            if goal_type in ("save_pct",):
                return max(880, min(940, int(base) + 3)), \
                    f"last season .{int(base)} + a nudge"
            return max(1, round(base * stretch)), \
                (f"last season {ls['gp']} GP pace over 84, "
                 f"+{int((stretch - 1) * 100)}% stretch (age {age})")
    # Projection from OVR when no LS on file.
    proj = {"goals": max(3, (ovr - 55) * 0.9),
            "assists": max(4, (ovr - 52) * 1.1),
            "points": max(8, (ovr - 50) * 1.9),
            "hits": 90, "blocked_shots": 70, "takeaways": 35,
            "games_played": 76, "wins": max(8, (ovr - 55) * 0.8),
            "shutouts": 3, "save_pct": 905, "gaa": 280}.get(goal_type, 20)
    if player_pos(player) in ("LD", "RD", "D") and goal_type in (
            "goals", "assists", "points"):
        proj *= 0.55
    return max(1, round(proj * stretch)), \
        f"projected from his reputation, age {age} (no last season on file)"


def ls_text(player):
    ls = last_season_line(player)
    if not ls:
        return "—"
    if player_pos(player) == "G":
        return f"{ls['gp']}GP {ls['w']}W"
    return f"{ls['gp']}GP {ls['g']}G {ls['a']}A"


class SetGoalDialog(QDialog):
    """Nested "Set Goal" dialog: pick goal type + target for one player."""

    def __init__(self, player, team, parent=None, screen=None):
        super().__init__(parent)
        self._player = player
        self._team = team
        self._screen = screen
        self.setWindowTitle("Set Goal")
        # Was fixed 320x210: clips at 125/150% interface scale.
        from .base import scaled
        self.setMinimumSize(scaled(320), scaled(210))
        self.resize(scaled(340), scaled(230))

        layout = QVBoxLayout(self)
        name = getattr(player, "full_name", "?")
        head = QHBoxLayout()
        face = QLabel()
        face.setPixmap(avatar_icon(player, size=36).pixmap(36, 36))
        head.addWidget(face)
        head.addWidget(pos_pill(player))
        name_lbl = QLabel(name)
        style_text(name_lbl, None, 14, 700)
        head.addWidget(name_lbl, 1)
        try:
            ovr = int(player.overall_rating())
        except Exception:
            ovr = 0
        bg, fg = ovr_pill(ovr)
        head.addWidget(pill_label(f"{ovr} OVR", bg, fg))
        layout.addLayout(head)
        meta = QLabel(
            f"Age {getattr(player, 'age', '?')} · Last season: "
            f"{ls_text(player)} · POT {pot_text(player, team=team)[0]}")
        style_text(meta, "muted", 12)
        meta.setWordWrap(True)
        layout.addWidget(meta)

        form = QFormLayout()
        self._type_combo = QComboBox()
        self._types = {}
        if _sg is not None:
            try:
                self._types = dict(_sg.available_goal_types(player))
            except Exception:
                self._types = {}
        for key, spec in self._types.items():
            label = spec[1] if len(spec) > 1 else key
            self._type_combo.addItem(f"{key} ({label})", key)
        form.addRow("Type:", self._type_combo)

        self._target_spin = QSpinBox()
        self._target_spin.setRange(1, 999)
        form.addRow("Target:", self._target_spin)
        self._basis_lbl = QLabel("")
        self._basis_lbl.setWordWrap(True)
        style_text(self._basis_lbl, "muted", 11)
        form.addRow("Suggested:", self._basis_lbl)
        layout.addLayout(form)

        self._reward_lbl = QLabel("")
        self._reward_lbl.setWordWrap(True)
        style_text(self._reward_lbl, "muted", 11)
        layout.addWidget(self._reward_lbl)
        self._type_combo.currentIndexChanged.connect(self._update_reward)
        self._update_reward()

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._on_ok)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _update_reward(self):
        key = self._type_combo.currentData()
        if key:
            target, basis = suggested_target(self._player, key)
            lo_hi = getattr(_sg, "GOAL_TARGET_RANGES", {}).get(key) \
                if _sg is not None else None
            if lo_hi:
                self._target_spin.setRange(int(lo_hi[0]), int(lo_hi[1]))
                target = max(int(lo_hi[0]), min(int(lo_hi[1]), target))
            self._target_spin.setValue(int(target))
            self._basis_lbl.setText(f"{target} — {basis}")
        try:
            spec = self._types.get(key)
            attrs = spec[3] if spec and len(spec) > 3 else []
            pretty = ", ".join(a.replace("_", " ") for a in attrs[:2])
            self._reward_lbl.setText(
                f"Reward on hit: +4 {pretty}, +5 potential, morale surge. "
                "Miss: -5 morale.")
        except Exception:
            self._reward_lbl.setText("")

    def _on_ok(self):
        key = self._type_combo.currentData()
        target = int(self._target_spin.value())
        if _sg is None or not key:
            self.reject()
            return
        # MP client: route to host, never mutate client-local state
        # (it vanishes on the next STATE_SYNC). S2-2.
        if self._screen is not None:
            try:
                if self._screen._mp_route("set_season_goal", {
                        "player_id": str(getattr(self._player, "id", "")),
                        "type": key, "target": target},
                        team=self._team):
                    modal.information(
                        self, "Season Goals",
                        "Sent to the host — the goal applies after "
                        "the next sync.")
                    self.accept()
                    return
            except Exception as exc:
                modal.warning(self, "Season Goals",
                                    f"Could not send to host: {exc}")
                return
        try:
            ok, msg = _sg.set_season_goal(
                self._player, key, target,
                on_date=_career_date(self._screen), team=self._team)
        except Exception as exc:
            ok, msg = False, str(exc)
        if not ok:
            # One-per-type rejection: keep the dialog open so the GM can
            # pick a different type instead of silently closing.
            modal.warning(self, "Goal Taken", msg)
            return
        self.accept()


class SeasonGoalsScreen(BaseScreen):
    """Set per-player season goals in preseason."""

    title = "Season Goals"

    def _build_body(self):
        explainer = QLabel(
            "Set a target per player. Hit it: +4 to two skills, +5 potential, "
            "+10 morale. Miss: -5 morale, no attribute penalty.\n"
            "One goal type per team -- a teammate must clear theirs before "
            "you reassign it.")
        explainer.setWordWrap(True)
        style_text(explainer, "muted", 12)
        self._layout.addWidget(explainer)
        self._layout.addLayout(cross_link_row(self, [
            ("Offseason programs", "offseason_programs"),
            ("Development", "development")]))

        self._table = make_table(
            ["Player", "Pos", "Age", "OVR", "POT", "Last Season",
             "Suggested", "Goal", "Progress"],
            [248, 56, 48, 64, 96, 128, 112, 150, 150])
        self._table.setSelectionMode(QAbstractItemView.SingleSelection)
        self._table.itemDoubleClicked.connect(self._on_set_goal)
        self._table.cellClicked.connect(self._on_name_click)
        self._table.itemSelectionChanged.connect(self._sync_buttons)
        self._layout.addWidget(self._table, 1)

        btn_row = QHBoxLayout()
        self._set_btn = QPushButton("Set Goal")
        self._set_btn.setObjectName("primary-btn")
        self._set_btn.clicked.connect(self._on_set_goal)
        self._clear_btn = QPushButton("Clear")
        self._clear_btn.clicked.connect(self._on_clear_goal)
        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.refresh)
        btn_row.addWidget(self._set_btn)
        btn_row.addWidget(self._clear_btn)
        btn_row.addStretch()
        btn_row.addWidget(refresh_btn)
        self._layout.addLayout(btn_row)
        hint = QLabel("Select a player (sorted by OVR), then Set Goal — "
                      "the dialog pre-fills a last-season/projected "
                      "target you can adjust.")
        style_text(hint, "muted", 12)
        hint.setWordWrap(True)
        self._layout.addWidget(hint)

        self._players = []
        self.refresh()

    # ------------------------------------------------------------------
    # Data
    # ------------------------------------------------------------------
    def _roster(self):
        try:
            team = getattr(self.game, "user_team", None)
            roster = list(getattr(team, "roster", None) or [])
            roster.sort(key=lambda p: -self._ovr(p))
            return team, roster
        except Exception:
            return None, []

    @staticmethod
    def _pos_str(p):
        return player_pos(p)

    @staticmethod
    def _ovr(p):
        try:
            return int(p.overall_rating())
        except Exception:
            return 0

    def _goal_text(self, p):
        """(goal label, progress text) for one player."""
        if _sg is None:
            return "--", "--"
        try:
            goal = _sg.get_season_goal(p)
            prog = _sg.goal_progress(p)
        except Exception:
            return "--", "--"
        if goal and prog:
            label = (f"{prog['label']}: {prog['target']}")
            if prog.get("hit"):
                progress = "HIT"
            elif not prog["current"]:
                ls = last_season_line(p)
                progress = ("preseason — not started"
                            + (f" (LS {ls['pts']} pts)" if ls and
                               player_pos(p) != "G" else ""))
            else:
                progress = (f"{prog['current']}/{prog['target']} "
                            f"({prog['pct']}%)")
            return label, progress
        if goal:
            return f"{goal.get('type')}: {goal.get('target')}", "--"
        return "--", "--"

    def _sync_buttons(self):
        has = self._selected_player() is not None
        self._set_btn.setEnabled(has)
        self._clear_btn.setEnabled(has)

    def refresh(self):
        if self.game is None:
            return
        keep = self._selected_player() if hasattr(self, "_table") else None
        team, roster = self._roster()
        self._players = roster
        self._team = team
        self._table.setSortingEnabled(False)
        self._table.setRowCount(len(roster))
        for row, p in enumerate(roster):
            goal_label, progress = self._goal_text(p)
            default_type = "wins" if self._pos_str(p) == "G" else "points"
            sugg, _basis = suggested_target(p, default_type)
            items = [
                QTableWidgetItem(getattr(p, "full_name", "?")),
                QTableWidgetItem(self._pos_str(p)),
                _NumericItem(str(getattr(p, "age", "?")),
                             getattr(p, "age", 0) or 0),
                _NumericItem(str(self._ovr(p)), self._ovr(p)),
                QTableWidgetItem(pot_text(p, team=team)[0]),
                QTableWidgetItem(ls_text(p)),
                QTableWidgetItem(f"{sugg} {default_type}"),
                QTableWidgetItem(goal_label),
                QTableWidgetItem(progress),
            ]
            items[0].setData(Qt.UserRole + 1, p)
            for col, item in enumerate(items):
                self._table.setItem(row, col, item)
            decorate_player_row(self._table, row, p, 0, 1, 3)
        self._table.setSortingEnabled(True)
        # Selection is usable preseason: first player selected on
        # open, and refresh/sort never loses the GM's place.
        target_row = 0
        for r in range(self._table.rowCount()):
            it = self._table.item(r, 0)
            if keep is not None and it is not None and \
                    it.data(Qt.UserRole + 1) is keep:
                target_row = r
                break
        if self._table.rowCount():
            self._table.selectRow(target_row)
            self._table.setCurrentCell(target_row, 0)
        self._sync_buttons()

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

    def _on_set_goal(self, *args):
        p = self._selected_player()
        if p is None:
            modal.information(
                self, "Season Goals", "Select a player first.")
            return
        dlg = SetGoalDialog(p, getattr(self, "_team", None), self,
                            screen=self)
        if modal.exec_dialog(dlg):
            self.refresh()

    def _on_clear_goal(self):
        p = self._selected_player()
        if p is None or _sg is None:
            return
        try:
            if self._mp_route("set_season_goal", {
                    "player_id": str(getattr(p, "id", "")),
                    "clear": True}, team=getattr(self, "_team", None)):
                modal.information(
                    self, "Season Goals",
                    "Sent to the host — clears after the next sync.")
                return
        except Exception as exc:
            modal.warning(self, "Season Goals",
                                f"Could not send to host: {exc}")
            return
        try:
            if not _sg.clear_season_goal(p, on_date=_career_date(self)):
                modal.warning(
                    self, "Season Goals",
                    "Goals are locked outside the preseason window "
                    "(July-October).")
                return
        except Exception:
            pass
        self.refresh()
