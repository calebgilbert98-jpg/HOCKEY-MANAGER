"""Shot chart viewer: native Qt port.

Ports main.py open_shot_chart_viewer (shot_charts.ShotChartStore).
Renders shots on a rink diagram using QPainter.

Shot dict format: {x, y, side ('home'|'away'), result ('goal'|'save'|'block'|'miss')}.

Direct navigation auto-loads the latest stored game (it used to open
on an empty rink because nothing called set_view); scope/side/result
filters, a breakdown rail, and an honest empty state with next steps
when no game has been captured yet. No invented shots, ever.
"""
from collections import Counter

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton,
    QVBoxLayout, QWidget,
)
from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QColor, QPainter, QPen, QBrush, QPolygon

from .base import BaseScreen, clear_layout
from native_ui.theme import TOKENS, style_text


class RinkWidget(QWidget):
    """Custom widget that paints a rink with shot markers."""

    # Rink dimensions (NHL: 200ft x 85ft), normalized 0-100
    def __init__(self, parent=None):
        super().__init__(parent)
        self._shots = []
        self._empty_text = ""
        self.setMinimumSize(600, 300)

    def set_shots(self, shots):
        self._shots = list(shots or [])
        self.update()

    def set_empty_text(self, text):
        self._empty_text = str(text or "")
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        # Fit the 200x85 rink inside the widget, centred -- the old
        # paint stretched it to whatever rectangle it was given.
        avail_w, avail_h = self.width(), self.height()
        scale = min(avail_w / 200.0, avail_h / 85.0)
        w, h = int(200 * scale), int(85 * scale)
        ox, oy = (avail_w - w) // 2, (avail_h - h) // 2
        p.fillRect(0, 0, avail_w, avail_h, QColor(TOKENS["panel"]))

        # Ice
        margin = 10
        p.setPen(QPen(QColor(TOKENS["text"]), 2))
        p.setBrush(QBrush(QColor("#dbe7f3")))
        p.drawRoundedRect(ox + margin, oy + margin,
                          w - 2 * margin, h - 2 * margin, 30, 30)

        # Center line (red) and blue lines
        p.setPen(QPen(QColor(TOKENS["danger"]), 3))
        p.drawLine(ox + w // 2, oy + margin, ox + w // 2,
                   oy + h - margin)
        p.setPen(QPen(QColor("#2456c8"), 5))
        # Blue lines at 75/125 ft of 200 (3/8 and 5/8), not quarters.
        p.drawLine(ox + margin + 3 * (w - 2 * margin) // 8, oy + margin,
                   ox + margin + 3 * (w - 2 * margin) // 8,
                   oy + h - margin)
        p.drawLine(ox + margin + 5 * (w - 2 * margin) // 8, oy + margin,
                   ox + margin + 5 * (w - 2 * margin) // 8,
                   oy + h - margin)
        # Goal lines at 11/189 ft
        p.setPen(QPen(QColor(TOKENS["danger"]), 2))
        for frac in (11 / 200.0, 189 / 200.0):
            gx = ox + margin + int(frac * (w - 2 * margin))
            p.drawLine(gx, oy + margin, gx, oy + h - margin)

        # Center circle + faceoff circles/dots
        p.setPen(QPen(QColor("#2456c8"), 2))
        p.setBrush(QBrush(Qt.NoBrush))
        r_c = max(14, int(15 * scale))
        p.drawEllipse(ox + w // 2 - r_c, oy + h // 2 - r_c,
                      2 * r_c, 2 * r_c)
        for fx in (31 / 200.0, 169 / 200.0):
            for fy in (20.5 / 85.0, 64.5 / 85.0):
                cx = ox + margin + int(fx * (w - 2 * margin))
                cy = oy + margin + int(fy * (h - 2 * margin))
                p.setPen(QPen(QColor(TOKENS["danger"]), 2))
                p.drawEllipse(cx - r_c, cy - r_c, 2 * r_c, 2 * r_c)
                p.fillRect(cx - 3, cy - 3, 6, 6,
                           QColor(TOKENS["danger"]))

        # Goals (nets at each end)
        p.setPen(QPen(QColor(TOKENS["danger"]), 3))
        net_w, net_h = 8, max(20, int(36 * scale))
        p.drawRect(ox + margin - net_w, oy + h // 2 - net_h // 2,
                   net_w, net_h)
        p.drawRect(ox + w - margin, oy + h // 2 - net_h // 2,
                   net_w, net_h)

        # Shots
        for s in self._shots:
            try:
                x = float(s.get("x", 50)) / 100.0  # 0-100 -> 0-1
                y = float(s.get("y", 50)) / 100.0
                px = ox + margin + x * (w - 2 * margin)
                py = oy + margin + y * (h - 2 * margin)
                side = s.get("side", "home")
                result = s.get("result", "miss")
                base = QColor("#0a7d4f") if side == "home" \
                    else QColor("#c0392b")

                if result == "goal":
                    # Gold X
                    r = 8
                    p.setPen(QPen(QColor("#b8860b"), 4))
                    p.drawLine(int(px - r), int(py), int(px + r), int(py))
                    p.drawLine(int(px), int(py - r), int(px), int(py + r))
                elif result == "save":
                    p.setPen(QPen(QColor("white"), 1))
                    p.setBrush(QBrush(base))
                    p.drawEllipse(int(px - 6), int(py - 6), 12, 12)
                elif result == "block":
                    p.setPen(QPen(base, 3))
                    pts = [(int(px), int(py - 7)),
                           (int(px - 7), int(py + 6)),
                           (int(px + 7), int(py + 6))]
                    p.drawPolygon(QPolygon([QPoint(*pt) for pt in pts]))
                else:  # miss
                    p.setPen(QPen(base, 2))
                    p.setBrush(QBrush(Qt.NoBrush))
                    p.drawEllipse(int(px - 4), int(py - 4), 8, 8)
            except Exception:
                continue

        if not self._shots and self._empty_text:
            p.setPen(QPen(QColor("#33506e"), 2))
            font = p.font()
            font.setPointSize(15)
            font.setBold(True)
            p.setFont(font)
            p.drawText(ox + margin, oy + margin, w - 2 * margin,
                       h - 2 * margin, Qt.AlignCenter,
                       self._empty_text)

        p.end()


class ShotChartViewerScreen(BaseScreen):
    title = "Shot Chart"

    def __init__(self, game, main_window, parent=None):
        self._shots = []
        self._all_shots = []
        self._chart_title = "Shot Chart"
        self._explicit = False
        super().__init__(game, main_window, parent)

    # -- data ------------------------------------------------------------
    def _store(self):
        from shot_charts import ShotChartStore
        game = getattr(self.game, "game_manager", None) or self.game
        store = getattr(game, "shot_chart_store", None)
        if store is None:
            store = ShotChartStore()
            try:
                game.shot_chart_store = store
            except Exception:
                pass
        return store

    def set_view(self, game_id=None, team_name=None, player_id=None):
        """Load shots for a game, team, or player."""
        try:
            store = self._store()
            shots = []
            if game_id:
                g = store.get(game_id)
                if g:
                    shots = g.get("shots", [])
                    self._chart_title = (
                        f"Shot Chart: {g.get('away', '')} @ "
                        f"{g.get('home', '')}")
            elif team_name:
                shots = store.aggregate_team_shots(team_name, last_n=5)
                self._chart_title = f"Shot Chart: {team_name} (last 5)"
            elif player_id:
                shots = store.for_player(player_id)
                self._chart_title = "Shot Chart: Player"
            self._explicit = True
            self._all_shots = list(shots or [])
            self._apply_filters()
        except Exception:
            pass

    def _load_scope(self):
        """Auto-load from the scope picker (latest game by default)."""
        try:
            store = self._store()
            games = list(getattr(store, "games", []) or [])
        except Exception:
            games = []
        scope = self._scope.currentData() if hasattr(
            self, "_scope") else "latest"
        # Rebuild the game picker from what's actually stored.
        if hasattr(self, "_game_combo"):
            cur = self._game_combo.currentData()
            self._game_combo.blockSignals(True)
            self._game_combo.clear()
            for g in reversed(games):
                label = (f"{g.get('date', '')} {g.get('away', '?')} @ "
                         f"{g.get('home', '?')} "
                         f"({len(g.get('shots', []) or [])} shots)")
                self._game_combo.addItem(label, g.get("game_id"))
            if cur is not None:
                idx = self._game_combo.findData(cur)
                if idx >= 0:
                    self._game_combo.setCurrentIndex(idx)
            self._game_combo.blockSignals(False)
            self._game_combo.setVisible(scope == "game" and bool(games))
        if not games:
            self._all_shots = []
            self._chart_title = "Shot Chart — no games captured yet"
            self._apply_filters()
            return
        if scope == "team":
            gm = getattr(self.game, "game_manager", None) or self.game
            team = getattr(gm, "user_team", None) or getattr(
                self.game, "user_team", None)
            name = getattr(team, "team_name", "") if team else ""
            self._all_shots = list(
                store.aggregate_team_shots(name, last_n=5) or [])
            self._chart_title = f"Shot Chart: {name} (last 5 games)"
        elif scope == "all":
            self._all_shots = [s for g in games
                               for s in (g.get("shots", []) or [])]
            self._chart_title = (
                f"Shot Chart: all {len(games)} stored games")
        elif scope == "game":
            gid = self._game_combo.currentData()
            g = store.get(gid) if gid else games[-1]
            g = g or games[-1]
            self._all_shots = list(g.get("shots", []) or [])
            self._chart_title = (f"Shot Chart: {g.get('away', '')} @ "
                                 f"{g.get('home', '')}")
        else:  # latest
            g = games[-1]
            self._all_shots = list(g.get("shots", []) or [])
            self._chart_title = (f"Shot Chart: {g.get('away', '')} @ "
                                 f"{g.get('home', '')} (latest)")
        self._apply_filters()

    def _filtered(self):
        side = self._side.currentData() if hasattr(self, "_side") \
            else "all"
        results = {r for r, cb in getattr(self, "_result_cbs", {}).items()
                   if cb.isChecked()} or {"goal", "save", "block", "miss"}
        out = []
        for s in self._all_shots:
            if not isinstance(s, dict):
                continue
            if side != "all" and s.get("side", "home") != side:
                continue
            if s.get("result", "miss") not in results:
                continue
            out.append(s)
        return out

    def _apply_filters(self):
        self._shots = self._filtered()
        self.refresh()

    # -- build -------------------------------------------------------------
    def _build_body(self):
        self._title_label = QLabel("Shot Chart")
        style_text(self._title_label, "text_strong", 18, 800)
        self._layout.addWidget(self._title_label)

        controls = QHBoxLayout(); controls.setSpacing(8)
        controls.addWidget(QLabel("Scope:"))
        self._scope = QComboBox()
        for label, val in (("Latest game", "latest"),
                           ("My team — last 5", "team"),
                           ("All stored games", "all"),
                           ("Pick a game…", "game")):
            self._scope.addItem(label, val)
        self._scope.currentIndexChanged.connect(
            lambda _i: (setattr(self, "_explicit", False),
                        self._load_scope()))
        controls.addWidget(self._scope)
        self._game_combo = QComboBox()
        self._game_combo.setVisible(False)
        self._game_combo.currentIndexChanged.connect(
            lambda _i: self._load_scope())
        controls.addWidget(self._game_combo, 1)
        controls.addWidget(QLabel("Side:"))
        self._side = QComboBox()
        for label, val in (("Both teams", "all"), ("Home", "home"),
                           ("Away", "away")):
            self._side.addItem(label, val)
        self._side.currentIndexChanged.connect(
            lambda _i: self._apply_filters())
        controls.addWidget(self._side)
        self._result_cbs = {}
        for result, label, color in (
                ("goal", "Goals", TOKENS["gold"]),
                ("save", "Saves", "#00ff9d"),
                ("block", "Blocks", TOKENS["danger_light"]),
                ("miss", "Misses", TOKENS["muted2"])):
            cb = QCheckBox(label)
            cb.setChecked(True)
            style_text(cb, color, 12, 700)
            cb.toggled.connect(lambda _c: self._apply_filters())
            self._result_cbs[result] = cb
            controls.addWidget(cb)
        controls.addStretch()
        self._layout.addLayout(controls)

        legend = QHBoxLayout()
        for text, color in [("✕ Goal", TOKENS["gold"]),
                            ("● Save (home green / away red)", "#00ff9d"),
                            ("△ Block", TOKENS["danger_light"]),
                            ("○ Miss", TOKENS["muted2"])]:
            lbl = QLabel(text)
            style_text(lbl, color, 12)
            legend.addWidget(lbl)
        legend.addStretch()
        self._count_label = QLabel("")
        style_text(self._count_label, "muted2", 12)
        legend.addWidget(self._count_label)
        self._layout.addLayout(legend)

        split = QHBoxLayout(); split.setSpacing(10)
        self._rink = RinkWidget()
        split.addWidget(self._rink, 3)
        self._rail_host = QWidget()
        self._rail_lay = QVBoxLayout(self._rail_host)
        self._rail_lay.setContentsMargins(0, 0, 0, 0)
        self._rail_lay.setSpacing(8)
        self._rail_host.setMinimumWidth(330)
        self._rail_host.setMaximumWidth(410)
        split.addWidget(self._rail_host, 1)
        self._layout.addLayout(split, 1)

    def _dense_panel(self, title, rows, accent):
        frame = QFrame(); frame.setObjectName("panel")
        frame.setStyleSheet(
            f"QFrame#panel {{ border-top: 3px solid {accent}; }}")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(12, 8, 12, 10); lay.setSpacing(2)
        head = QLabel(str(title).upper()); head.setObjectName("panel-title")
        lay.addWidget(head)
        for row in rows or [("—", "")]:
            left, right = (list(row) + [""])[:2] if isinstance(
                row, (tuple, list)) else (row, "")
            h = QHBoxLayout(); h.setSpacing(8)
            ll = QLabel(str(left)); style_text(ll, "text_soft", 13)
            ll.setWordWrap(True); ll.setMinimumHeight(26)
            h.addWidget(ll, 1)
            if str(right) != "":
                rl = QLabel(str(right))
                style_text(rl, "text_strong", 13, 700)
                rl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                h.addWidget(rl)
            lay.addLayout(h)
        lay.addStretch()
        return frame

    def _render_rail(self, shots):
        from .base import soul_hero, team_accent
        clear_layout(self._rail_lay)
        accent = team_accent(self.game)
        n = len(shots)
        goals = sum(1 for s in shots if s.get("result") == "goal")
        saves = sum(1 for s in shots if s.get("result") == "save")
        blocks = sum(1 for s in shots if s.get("result") == "block")
        misses = sum(1 for s in shots if s.get("result") == "miss")
        on_net = goals + saves
        self._rail_lay.addWidget(soul_hero(
            "Shot breakdown",
            "Every marker on the ice, counted — filters above apply."
            if n else
            "No shots captured yet. Charts are stored when a game "
            "finishes in the visualizer (last 50 games kept).",
            [("Shots", str(n)), ("Goals", str(goals)),
             ("On net", f"{on_net} ({on_net / n:.0%})" if n else "—"),
             ("Shooting", f"{goals / n:.1%}" if n else "—")], accent))
        home = [s for s in shots if s.get("side", "home") == "home"]
        away = [s for s in shots if s.get("side", "home") != "home"]

        def zone_rows(pool, label):
            def frac(pred):
                c = sum(1 for s in pool if pred(float(s.get("x", 50))))
                return f"{c} ({c / len(pool):.0%})" if pool else "0"
            return [(f"{label} defensive third", frac(lambda x: x < 33)),
                    (f"{label} neutral third",
                     frac(lambda x: 33 <= x < 67)),
                    (f"{label} offensive third", frac(lambda x: x >= 67))]
        central = sum(1 for s in shots
                      if abs(float(s.get("y", 50)) - 50) <= 18)
        shooters = Counter(
            str(s.get("shooter_name") or s.get("shooter_id") or "")
            for s in shots)
        shooter_rows = [(name, str(c)) for name, c in
                        shooters.most_common(8) if name] or [
            ("Shooter not recorded", "on stored shots"),
            ("Scope", "latest / last 5 / all / pick"),
            ("Side filter", "home vs away pressure"),
            ("Result filter", "isolate goals or blocks"),
            ("Charts kept", "last 50 games"),
            ("Captured", "when a game finishes"),
            ("Next", "play a game from Schedule"),
            ("Then", "come back — it auto-loads")]
        try:
            stored = len(list(getattr(self._store(), "games", []) or []))
        except Exception:
            stored = 0
        panels = [
            ("By result", [("Goals", str(goals)), ("Saves", str(saves)),
                           ("Blocks", str(blocks)),
                           ("Misses", str(misses)),
                           ("Home shots", str(len(home))),
                           ("Away shots", str(len(away))),
                           ("Central shots (|y−50|≤18)",
                            f"{central} ({central / n:.0%})" if n
                            else "0"),
                           ("Stored games", str(stored))]),
            ("By zone (x thirds)",
             zone_rows(home, "Home") + zone_rows(away, "Away") + [
                 ("Reading it", "attacking third = pressure"),
                 ("Slot", "central + offensive = danger")]),
            ("Top shooters", shooter_rows),
        ]
        for title, rows in panels:
            self._rail_lay.addWidget(
                self._dense_panel(title, rows, accent), 1)
        btns = QHBoxLayout(); btns.setSpacing(8)
        for label, target in (("Schedule →", "schedule"),
                              ("Stats / xG →", "stats"),
                              ("Replay →", "replay")):
            b = QPushButton(label)
            b.clicked.connect(
                lambda _=False, t=target: self.navigate_to(t))
            btns.addWidget(b)
        btns.addStretch()
        self._rail_lay.addLayout(btns)

    def refresh(self):
        # Direct navigation (no set_view call) loads the latest game.
        if not self._explicit and not getattr(self, "_loading", False):
            self._loading = True
            try:
                self._load_scope()
                return
            except Exception:
                pass
            finally:
                self._loading = False
        self._title_label.setText(self._chart_title)
        self._rink.set_shots(self._shots or [])
        self._rink.set_empty_text(
            "" if self._shots else
            "No shots captured yet\nPlay / watch a game and its shot "
            "chart lands here.")
        shots = self._shots or []
        n = len(shots)
        goals = sum(1 for s in shots
                    if isinstance(s, dict) and s.get("result") == "goal")
        total = len(self._all_shots)
        self._count_label.setText(
            f"{n} shots, {goals} goals"
            + (f" (of {total} before filters)" if total != n else ""))
        self._render_rail(shots)
