"""Player comparison screen: side-by-side comparison of 2-4 players.

Native port of web_ui/screens/compare.py + compare.js.
Direct Python calls -- no HTTP. Winner highlighting per row is
direction-aware (higher_better per attribute/stat), matching the web
logic: best = green, worst = red, ties get no highlight.
"""
import logging as _logging
_logger = _logging.getLogger(__name__)
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QTableWidget, QTableWidgetItem, QFrame, QPushButton,
    QScrollArea, QAbstractItemView, QMessageBox, QHeaderView,
    QGridLayout, QSizePolicy,
)
from PySide6.QtCore import Qt, QTimer

from .base import (BaseScreen, clear_layout, avatar_icon, pos_pill,
                   pill_label, ovr_pill, player_pos, last_season_line,
                   distribute_column_widths)
from native_ui.wording import sentence
from native_ui.skin import QColor

from native_ui.safe import safe_call
from ..widgets.attribute_bar import AttributeBar
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_text

try:
    import game_classes as _gc
except Exception:
    _gc = None


def _to100(v):
    if _gc is not None:
        return safe_call(lambda: _gc.to_100_scale(v), 50, context="compare/_to100") or 50
    try:
        return int(v)
    except Exception:
        return 50


# -- attribute field lists (verbatim from web_ui/screens/player.py) --------
_SKATER_TECHNICAL = [
    ("Shooting", "shooting"), ("Shot Accuracy", "shooting_accuracy"),
    ("Shot Power", "shooting_power"), ("Wrist Shot", "wristshot"),
    ("Slap Shot", "slapshot"), ("One Timer", "one_timer"),
    ("Backhand", "backhand"), ("Deflections", "deflections"),
    ("Passing", "passing"), ("Pass Accuracy", "passing_accuracy"),
    ("Passing Creativity", "passing_creativity"),
    ("Puck Handling", "puck_handling"), ("Stickhandling", "stickhandling"),
    ("Deking", "deking"), ("Off. Positioning", "offensive_positioning"),
    ("Faceoffs", "faceoffs"), ("First Pass", "first_pass"),
    ("Breakout Passes", "breakout_passes"),
    ("Puck Protection", "puck_protection"), ("Loose Puck", "loose_puck"),
    ("Pokecheck", "pokecheck"),
]
_SKATER_MENTAL = [
    ("Vision", "vision"), ("Hockey IQ", "hockey_iq"),
    ("Anticipation", "anticipation"), ("Decisions", "decision_making"),
    ("Off. Awareness", "off_the_puck"),
    ("Def. Awareness", "defensive_awareness"),
    ("Creativity", "creativity"), ("Determination", "determination"),
    ("Composure", "composure"), ("Confidence", "confidence"),
    ("Focus", "focus"), ("Pressure Player", "pressure_player"),
    ("Teamwork", "teamwork"), ("Discipline", "discipline"),
    ("Flair", "flair"), ("Work Ethic", "work_ethic"),
    ("Coachability", "coachability"), ("Adaptability", "adaptability"),
]
_SKATER_PHYSICAL = [
    ("Skating", "skating"), ("Speed", "speed"), ("Agility", "agility"),
    ("Balance", "balance"), ("Strength", "strength"),
    ("Stamina", "stamina"), ("Endurance", "endurance"),
    ("Durability", "durability"), ("Injury Proneness", "injury_proneness"),
    ("Aggression", "aggressiveness"), ("Checking", "checking"),
    ("Bodycheck", "bodycheck"), ("Shot Blocking", "shot_blocking"),
    ("Forechecking", "forechecking"), ("Screening", "screen_shots"),
    ("Work Rate", "work_rate"), ("Shoot Tendency", "shoot_pass_tendency"),
    ("Hitting Tendency", "hitting_tendency"),
]
_GOALIE_TECHNICAL = [
    ("Goaltending", "goaltending"), ("Positioning", "positioning"),
    ("Reflexes", "reflexes"), ("Glove Hand", "glove_hand"),
    ("Stick Side", "stick_side"), ("Rebound Ctrl", "rebound_control"),
    ("Breakaway Skill", "breakaway_skill"),
    ("Puck Handling", "puck_handling"), ("Passing", "passing"),
]
_GOALIE_MENTAL = [
    ("Anticipation", "anticipation"), ("Decisions", "decision_making"),
    ("Vision", "vision"), ("Focus", "focus"),
    ("Determination", "determination"), ("Composure", "composure"),
    ("Confidence", "confidence"), ("Teamwork", "teamwork"),
    ("Discipline", "discipline"), ("Work Ethic", "work_ethic"),
    ("Adaptability", "adaptability"),
]
_GOALIE_PHYSICAL = [
    ("Skating", "skating"), ("Speed", "speed"), ("Agility", "agility"),
    ("Balance", "balance"), ("Strength", "strength"),
    ("Stamina", "stamina"), ("Endurance", "endurance"),
    ("Durability", "durability"), ("Injury Proneness", "injury_proneness"),
    ("Aggression", "aggressiveness"),
]

# lower_is_better rows (direction-aware highlighting)
_STAT_DEFS_SKATER = [
    ("GP", "Games Played", "games_played", True),
    ("G", "Goals", "goals", True),
    ("A", "Assists", "assists", True),
    ("PTS", "Points", None, True),
    ("+/-", "Plus/Minus", "plus_minus", True),
    ("PIM", "Penalty Minutes", "penalties_in_minutes", False),
    ("HIT", "Hits", "hits", True),
    ("BLK", "Blocked Shots", "blocked_shots", True),
    ("SOG", "Shots on Goal", "shots", True),
]
_STAT_DEFS_GOALIE = [
    ("GP", "Games Played", "games_played", True),
    ("W", "Wins", "wins", True),
    ("SV%", "Save %", "save_percentage", True),
    ("GAA", "Goals Against Avg", "goals_against_avg", False),
    ("SO", "Shutouts", "shutouts", True),
    ("SA", "Shots Against", "shots_against", True),
]
STAT_ORDER = ["GP", "G", "A", "PTS", "+/-", "PIM", "HIT", "BLK", "SOG",
              "W", "SV%", "GAA", "SO", "SA"]

WIN_STYLE = (f"QFrame {{ border: 2px solid {TOKENS['good']}; border-radius: 6px; "
             "background-color: rgba(76, 175, 80, 0.10); }")
LOSE_STYLE = (f"QFrame {{ border: 2px solid {TOKENS['danger']}; border-radius: 6px; "
              "background-color: rgba(244, 67, 54, 0.08); }")
NEUTRAL_STYLE = "QFrame { border: 2px solid transparent; border-radius: 6px; }"


def _compact_bar(value):
    """AttributeBar without the name label (labels live in column 0)."""
    bar = AttributeBar("", value, card=True)
    lay = bar.layout()
    if lay is not None and lay.count() >= 1:
        w = lay.itemAt(0).widget()
        if w is not None:
            w.hide()
    return bar


def _fmt_money(v):
    try:
        v = int(v or 0)
    except Exception:
        return "--"
    if v < 0:
        return "-" + _fmt_money(-v)
    if v >= 1_000_000:
        return f"${v / 1_000_000:.2f}M".rstrip("0").rstrip(".")
    if v >= 1_000:
        return f"${v / 1_000:.0f}K"
    return f"${v}" if v else "--"


# Per-player identity colours for diff bars (no light blue).
_DIFF_COLORS = ("#f1f5f9", "#f59e0b", "#a78bfa", "#34d399")


class _DiffBars(QWidget):
    """Attribute-diff bars: one row per attribute, one bar per
    player (30-100 scale so real gaps read), winner full colour,
    others dimmed, value at the bar end. Fills the compare lower
    half with the actual gaps instead of a void under the table."""

    def __init__(self, rows, parent=None):
        # rows: [(label, [value|None per player], winner_idx)]
        super().__init__(parent)
        self._rows = list(rows or [])
        self._n = max((len(r[1]) for r in self._rows), default=2)
        self._row_h = 12 + self._n * 11
        self.setMinimumHeight(max(1, len(self._rows)) * self._row_h + 4)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def paintEvent(self, _e):
        from PySide6.QtGui import QFont, QPainter
        from native_ui.skin import QColor
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        label_w = min(132, max(84, w // 4))
        track_x = label_w + 8
        track_w = max(30, w - track_x - 40)
        f = QFont(); f.setPixelSize(11)
        for ri, (label, vals, winner) in enumerate(self._rows):
            y0 = 2 + ri * self._row_h
            p.setFont(f)
            p.setPen(QColor(TOKENS["muted"]))
            p.drawText(0, y0, label_w, self._row_h,
                       Qt.AlignRight | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(
                           str(label), Qt.ElideRight, label_w))
            for i, v in enumerate(vals):
                y = y0 + 4 + i * 11
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(30, 42, 68, 160))
                p.drawRoundedRect(track_x, y, track_w, 7, 3, 3)
                if v is None:
                    continue
                frac = max(0.04, min(1.0, (float(v) - 30) / 70.0))
                col = QColor(_DIFF_COLORS[i % len(_DIFF_COLORS)])
                if i != winner:
                    col.setAlpha(110)
                p.setBrush(col)
                p.drawRoundedRect(track_x, y, track_w * frac, 7, 3, 3)
                p.setPen(QColor("#34d399" if i == winner
                                else TOKENS["muted"]))
                bf = QFont(); bf.setPixelSize(11)
                bf.setBold(i == winner)
                p.setFont(bf)
                p.drawText(track_x + track_w + 5, y - 3, 36, 14,
                           Qt.AlignLeft | Qt.AlignVCenter,
                           str(int(round(float(v)))))
        p.end()


class CompareScreen(BaseScreen):
    """Side-by-side player comparison, up to 4 players."""

    title = "Compare"
    MAX_PLAYERS = 4

    def __init__(self, game, main_window, parent=None):
        self._players = []          # resolved player objects
        self._active_slot = -1      # slot being filled by search
        self._search_timer = QTimer()
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(220)
        self._search_timer.timeout.connect(self._run_search)
        self._slot_frames = []
        super().__init__(game, main_window, parent)

    # ------------------------------------------------------------------
    # game access helpers
    # ------------------------------------------------------------------
    def _gm(self):
        return getattr(self.game, "game_manager", None) or self.game

    def _league(self):
        gm = self._gm()
        return (safe_call(lambda: getattr(gm, "league", None), context="compare/_league")
                or safe_call(lambda: getattr(self.game, "league", None), context="compare/_league"))

    def _user_team(self):
        gm = self._gm()
        return (safe_call(lambda: getattr(gm, "user_team", None), context="compare/_user_team")
                or safe_call(lambda: getattr(self.game, "user_team", None), context="compare/_user_team"))

    def _is_goalie(self, p):
        from position_utils import is_goalie as _shared_is_goalie
        return _shared_is_goalie(p)

    def _overall(self, p):
        # Lane E: belief OVR (own exact, others JPA-noisy); p.overall
        # is stale (MAE ~10 vs truth) and overall_rating is the answer.
        try:
            from scouting_profiles import displayed_overall
            return int(round(displayed_overall(p, self._user_team())))
        except Exception:
            raw = safe_call(lambda: getattr(p, "overall", 50), 50, context="compare/_overall")
            return int(_to100(raw))

    def _pos_str(self, p):
        return player_pos(p)  # canonical LW/C/RW/LD/RD/G, never enum repr

    def _find_player(self, pid):
        league = self._league()
        teams = safe_call(lambda: list(getattr(league, "teams", []) or []), [], context="compare/_find_player") or []
        user_team = self._user_team()
        if user_team is not None and all(t is not user_team for t in teams):
            teams = [user_team] + teams
        for team in teams:
            for lname in ("roster", "ahl_roster", "prospects"):
                lst = safe_call(lambda: list(getattr(team, lname, []) or []),
                            [], context="compare/_find_player") or []
                for p in lst:
                    if str(safe_call(lambda: getattr(p, "id", ""), "", context="compare/_find_player")) == str(pid):
                        return p, team
        return None, None

    def _all_players(self):
        """Search index: every rostered/AHL/prospect player in the league."""
        league = self._league()
        teams = safe_call(lambda: list(getattr(league, "teams", []) or []), [], context="compare/_all_players") or []
        user_team = self._user_team()
        if user_team is not None and all(t is not user_team for t in teams):
            teams = [user_team] + teams
        out, seen = [], set()
        for team in teams:
            tname = safe_call(lambda: str(getattr(team, "team_name", "")), "", context="compare/_all_players")
            for lname in ("roster", "ahl_roster", "prospects"):
                lst = safe_call(lambda: list(getattr(team, lname, []) or []),
                            [], context="compare/_all_players") or []
                for p in lst:
                    pid = str(safe_call(lambda: getattr(p, "id", ""), "", context="compare/_all_players"))
                    if not pid or pid in seen:
                        continue
                    seen.add(pid)
                    out.append((p, tname))
        return out

    # ------------------------------------------------------------------
    # layout
    # ------------------------------------------------------------------
    def _build_body(self):
        hint = QLabel("Add up to 4 players. Best value in each row is "
                      "highlighted green, worst red.")
        style_text(hint, "muted", 13)
        self._layout.addWidget(hint)

        # slots
        slots_row = QHBoxLayout()
        slots_row.setSpacing(10)
        for i in range(self.MAX_PLAYERS):
            frame = QFrame()
            frame.setObjectName("tile")
            frame.setMinimumHeight(86)
            frame.setMinimumWidth(0)
            lay = QVBoxLayout(frame)
            lay.setContentsMargins(10, 8, 10, 8)
            self._slot_frames.append(frame)
            slots_row.addWidget(frame, 1)
        self._layout.addLayout(slots_row)
        self._render_slots()

        # search
        self._search = QLineEdit()
        self._search.setPlaceholderText(
            "Type a player name to add… (click a slot first)")
        self._search.textChanged.connect(self._on_search_text)
        self._layout.addWidget(self._search)

        self._results = QListWidget()
        self._results.setMaximumHeight(200)
        self._results.hide()
        self._results.itemClicked.connect(self._on_result_chosen)
        self._layout.addWidget(self._results)

        # empty state
        self._empty = QLabel("Select at least two players to start comparing.")
        self._empty.setAlignment(Qt.AlignCenter)
        style_text(self._empty, "faint", 15, None, extra="padding: 12px;")
        self._layout.addWidget(self._empty)
        # Clickable suggestions fill the slots (the old panels were
        # dead text rows that looked clickable and did nothing).
        self._empty_panels = QWidget()
        self._suggest_layout = QVBoxLayout(self._empty_panels)
        self._suggest_layout.setContentsMargins(0, 0, 0, 0)
        self._layout.addWidget(self._empty_panels, 1)
        self._render_suggestions()

        # verdict strip (category wins + biggest gaps, derived live)
        self._verdict = QLabel("")
        self._verdict.setWordWrap(True)
        self._verdict.setMinimumWidth(0)
        self._verdict.setMinimumHeight(38)
        self._verdict.setObjectName("tile")
        style_text(self._verdict, "text_soft", 13, 600,
                   extra="padding: 8px 10px;")
        self._verdict.hide()
        self._layout.addWidget(self._verdict)

        # Head-to-head fill ABOVE the table: attribute diff bars,
        # contract comparison, category scorecard. It used to sit
        # under a 91-row table, so at 1600x1000 the visible lower
        # half was void and the scorecard needed a long scroll.
        self._scorecard = QWidget()
        self._scorecard.setMinimumWidth(0)
        self._scorecard.setMinimumHeight(238)
        self._scorecard_lay = QHBoxLayout(self._scorecard)
        self._scorecard_lay.setContentsMargins(0, 0, 0, 0)
        self._scorecard_lay.setSpacing(10)
        self._scorecard.hide()
        self._layout.addWidget(self._scorecard)

        # comparison table: stretches to the bottom edge (its own
        # scrollbar handles the 91 rows), minimum height small
        # enough that the whole screen fits a 1000px viewport
        # instead of forcing the page scroll into a void.
        self._table = QTableWidget()
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.verticalHeader().setVisible(False)
        self._table.horizontalHeader().setVisible(False)
        self._table.setMinimumHeight(240)
        self._table.setMinimumWidth(0)
        # Ignored: the table's content sizeHint (91 rows) must not
        # force the page taller than the viewport (scroll void).
        self._table.setSizePolicy(QSizePolicy.Ignored,
                                  QSizePolicy.Expanding)
        self._table.hide()
        self._layout.addWidget(self._table, 1)

        self._rebuild_table()

    def _suggestions(self):
        """[(label, [players])] real matchups from the user's club."""
        team = self._user_team()
        roster = list(getattr(team, "roster", []) or []) if team else []
        if len(roster) < 2:
            return []
        by_ovr = sorted(roster, key=self._overall, reverse=True)
        out = []
        # Best vs second-best at the same position.
        for pos in ("C", "LW", "RW", "LD", "RD", "G"):
            same = [p for p in by_ovr if player_pos(p) == pos]
            if len(same) >= 2:
                out.append((f"Top two {pos}: {same[0].full_name} vs "
                            f"{same[1].full_name}", same[:2]))
                break
        out.append((f"Best vs next best: {by_ovr[0].full_name} vs "
                    f"{by_ovr[1].full_name}", by_ovr[:2]))
        young = [p for p in by_ovr if int(getattr(p, "age", 99) or 99) <= 23]
        vet = [p for p in by_ovr if int(getattr(p, "age", 0) or 0) >= 30]
        if young and vet and young[0] is not vet[0]:
            out.append((f"Future vs veteran: {young[0].full_name} "
                        f"({young[0].age}) vs {vet[0].full_name} "
                        f"({vet[0].age})", [young[0], vet[0]]))
        ls = [(last_season_line(p) or {}).get("pts", 0) for p in roster]
        if any(ls):
            ranked = [p for _v, p in sorted(zip(ls, roster),
                                            key=lambda x: -x[0])]
            if ranked[0] is not by_ovr[0]:
                out.append((f"Last season's top scorer vs best OVR: "
                            f"{ranked[0].full_name} vs "
                            f"{by_ovr[0].full_name}",
                            [ranked[0], by_ovr[0]]))
        return out[:4]

    def _render_suggestions(self):
        if not hasattr(self, "_suggest_layout"):
            return
        clear_layout(self._suggest_layout)
        head = QLabel("Suggested comparisons — click to load")
        head.setObjectName("section-subheader")
        self._suggest_layout.addWidget(head)
        sugg = self._suggestions()
        if not sugg:
            self._suggest_layout.addWidget(
                QLabel("Add players above to start comparing."))
        grid = QGridLayout()
        grid.setSpacing(10)
        for i, (label, players) in enumerate(sugg):
            btn = QPushButton(label)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumHeight(52)
            btn.clicked.connect(
                lambda _c=False, ps=list(players): self.set_players(ps))
            grid.addWidget(btn, i // 2, i % 2)
        for c in range(2):
            grid.setColumnStretch(c, 1)
        self._suggest_layout.addLayout(grid)
        # Individual quick-add chips for the club's best.
        team = self._user_team()
        roster = sorted(list(getattr(team, "roster", []) or [])
                        if team else [], key=self._overall, reverse=True)
        if roster:
            lab = QLabel("Or click a player to add them:")
            style_text(lab, "muted", 12)
            self._suggest_layout.addWidget(lab)
            row = QGridLayout()
            row.setSpacing(8)
            for _i, p in enumerate(roster[:12]):
                from .base import draft_people_row, people_dict
                chip = draft_people_row(
                    people_dict(p, team=self._user_team()), on_name=lambda q=p: self._add_player(q))
                chip.setCursor(Qt.PointingHandCursor)
                row.addWidget(chip, _i // 2, _i % 2)
            for _c in range(2):
                row.setColumnStretch(_c, 1)
            self._suggest_layout.addLayout(row)
        # Fill the empty state with the club's own boards instead
        # of a void under the chips (footage).
        try:
            from .base import empty_state_panels
            panels = empty_state_panels(
                self.game, "Or start from your best:", context="compare")
            self._suggest_layout.addWidget(panels, 1)
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
    def _add_player(self, p):
        if p in self._players or len(self._players) >= self.MAX_PLAYERS:
            return
        self._players.append(p)
        self._render_slots()
        self._rebuild_table()

    # ------------------------------------------------------------------
    # slots
    # ------------------------------------------------------------------
    def _render_slots(self):
        for i, frame in enumerate(self._slot_frames):
            lay = frame.layout()
            clear_layout(lay)
            if i < len(self._players):
                p = self._players[i]
                name = safe_call(lambda: getattr(p, "full_name", "?"), "?", context='compare/_render_slots')
                meta = (f"{safe_call(lambda: str(getattr(p, 'team_name', '')), '', context='compare/_render_slots') or 'Your club'} · "
                        f"Age {getattr(p, 'age', '?')}")
                top = QHBoxLayout()
                face = QLabel()
                face.setPixmap(avatar_icon(p, size=36).pixmap(36, 36))
                top.addWidget(face)
                top.addWidget(pos_pill(p))
                ovr = self._overall(p)
                bg, fg = ovr_pill(ovr)
                top.addWidget(pill_label(f"{ovr} OVR", bg, fg))
                top.addStretch()
                lay.addLayout(top)
                name_l = QLabel(str(name))
                style_text(name_l, None, 14, 700)
                name_l.setWordWrap(True)
                meta_l = QLabel(meta)
                style_text(meta_l, "muted", 12)
                rm = QPushButton("Remove")
                rm.setProperty("slot", i)
                rm.clicked.connect(self._on_remove_slot)
                lay.addWidget(name_l)
                lay.addWidget(meta_l)
                lay.addWidget(rm)
                frame.setStyleSheet("")  # shared theme tile style
            else:
                btn = QPushButton("+  Add player")
                btn.setProperty("slot", i)
                btn.setMinimumHeight(60)
                btn.clicked.connect(self._on_slot_clicked)
                lay.addWidget(btn)
                if i == self._active_slot:
                    frame.setStyleSheet(
                        f"QFrame#tile {{ border: 2px solid {TOKENS['accent']}; "
                        f"border-radius: 8px; background: {TOKENS['panel_alt']}; }}")
                else:
                    frame.setStyleSheet(
                        f"QFrame#tile {{ border: 1px dashed {TOKENS['border_strong']}; "
                        "border-radius: 8px; background: transparent; }")

    def _on_slot_clicked(self):
        btn = self.sender()
        self._active_slot = int(btn.property("slot"))
        self._render_slots()  # no setFocus: it yanked scroll to search (auto-jump)

    def _on_remove_slot(self):
        btn = self.sender()
        idx = int(btn.property("slot"))
        if 0 <= idx < len(self._players):
            del self._players[idx]
        if self._active_slot >= len(self._players):
            self._active_slot = -1
        self._render_slots()
        self._rebuild_table()

    # ------------------------------------------------------------------
    # search
    # ------------------------------------------------------------------
    def _on_search_text(self, _text):
        self._search_timer.start()

    def _run_search(self):
        q = self._search.text().strip().lower()
        self._results.clear()
        if len(q) < 2:
            self._results.hide()
            return
        added_ids = {str(safe_call(lambda: getattr(p, "id", ""), "", context="compare/_run_search"))
                     for p in self._players}
        shown = 0
        for p, tname in self._all_players():
            if shown >= 25:
                break
            name = safe_call(lambda: getattr(p, "full_name", ""), "", context="compare/_run_search") or ""
            if q not in name.lower():
                continue
            pid = str(safe_call(lambda: getattr(p, "id", ""), "", context="compare/_run_search"))
            item = QListWidgetItem(
                f"{name}  ·  {tname or 'Free Agent'}  ·  {self._pos_str(p)}"
                f"  ·  {self._overall(p)} OVR")
            item.setData(Qt.UserRole, p)
            if pid in added_ids:
                item.setFlags(item.flags() & ~Qt.ItemIsEnabled)
            from .base import add_people_item
            add_people_item(self._results, item, p, team_name=tname,
                            team=self._user_team())
            shown += 1
        if shown == 0:
            self._results.addItem(QListWidgetItem("No matches"))
        self._results.show()

    def _on_result_chosen(self, item):
        p = item.data(Qt.UserRole)
        if p is None:
            return
        if len(self._players) >= self.MAX_PLAYERS:
            modal.information(self, "Compare",
                                    "You can compare at most 4 players.")
            return
        ids = {str(safe_call(lambda: getattr(q, "id", ""), "", context="compare/_on_result_chosen"))
               for q in self._players}
        if str(safe_call(lambda: getattr(p, "id", ""), "", context="compare/_on_result_chosen")) in ids:
            return
        slot = self._active_slot
        if 0 <= slot < self.MAX_PLAYERS:
            if slot < len(self._players):
                self._players[slot] = p
            else:
                while len(self._players) < slot:
                    self._players.append(None)
                self._players.append(p)
            self._players = [q for q in self._players if q is not None]
        else:
            self._players.append(p)
        self._active_slot = -1
        self._search.clear()
        self._results.hide()
        self._render_slots()
        self._rebuild_table()

    # ------------------------------------------------------------------
    # deep-link equivalent: web used ?p1=&p2=&p3=&p4=
    # ------------------------------------------------------------------
    def set_players(self, players):
        """Seed the comparison with player objects or id strings."""
        resolved = []
        seen = set()
        for entry in (players or [])[:self.MAX_PLAYERS]:
            if isinstance(entry, (str, int)):
                obj, _team = self._find_player(entry)
            else:
                obj = entry
            if obj is None:
                continue
            pid = str(safe_call(lambda: getattr(obj, "id", ""), "", context="compare/set_players"))
            if pid and pid in seen:
                continue
            seen.add(pid)
            resolved.append(obj)
        self._players = resolved
        self._active_slot = -1
        self._render_slots()
        self._rebuild_table()

    def refresh(self):
        self._render_slots()
        self._render_suggestions()
        self._rebuild_table()

    # ------------------------------------------------------------------
    # player data (port of web _player_payload)
    # ------------------------------------------------------------------
    def _player_data(self, p):
        goalie = self._is_goalie(p)
        name = safe_call(lambda: getattr(p, "full_name", "?"), "?", context="compare/_player_data")
        team_name = (safe_call(lambda: str(getattr(p, "team_name", "")), "", context="compare/_player_data")
                     or "Free Agent")
        pos = self._pos_str(p)
        age = safe_call(lambda: int(getattr(p, "age", 0) or 0), 0, context="compare/_player_data")

        # stats (preseason: last-season line, labelled, not dead zeros)
        st = safe_call(lambda: getattr(p, "stats", None), context="compare/_player_data")
        ls = last_season_line(p)
        gp_now = safe_call(lambda: int(getattr(st, "games_played", 0) or 0),
                           0, context="compare/_player_data")
        stats_from = ("This season" if gp_now else
                      "Last season" if ls else "No games yet")
        stats = []
        if goalie:
            for key, label, field, hb in _STAT_DEFS_GOALIE:
                raw = safe_call(lambda: getattr(st, field, 0) or 0, 0, context="compare/_player_data")
                if key == "SV%":
                    disp, num = f"{float(raw):.3f}", float(raw)
                elif key == "GAA":
                    disp, num = f"{float(raw):.2f}", float(raw)
                else:
                    disp, num = str(int(raw)), int(raw)
                stats.append({"key": key, "label": label, "display": disp,
                              "numval": num, "higher_better": hb,
                              "bar": False})
        else:
            g = safe_call(lambda: int(getattr(st, "goals", 0) or 0), 0, context="compare/_player_data")
            a = safe_call(lambda: int(getattr(st, "assists", 0) or 0), 0, context="compare/_player_data")
            if not gp_now and ls:
                g, a = ls["g"], ls["a"]
            pm = safe_call(lambda: int(getattr(p, "plus_minus", 0) or 0), 0, context="compare/_player_data")
            vals = {"G": g, "A": a, "PTS": g + a, "+/-": pm}
            for key, label, field, hb in _STAT_DEFS_SKATER:
                if key in vals:
                    num = vals[key]
                elif key == "GP" and not gp_now and ls:
                    num = ls["gp"]
                else:
                    num = safe_call(lambda: int(getattr(st, field, 0) or 0), 0, context="compare/_player_data")
                stats.append({"key": key, "label": label,
                              "display": str(num), "numval": num,
                              "higher_better": hb, "bar": False})

        # contract (PD-03: full deal, not salary-only)
        try:
            from .fantasy_draft import contract_info, identity_info, \
                season_year_of
            _ci = contract_info(p, season_year_of(self.game))
            _ident = identity_info(p)
        except Exception:
            _logger.exception("compare contract/identity failed")
            _ci = {"salary": 0, "years": 0, "expires": "", "clause": "",
                   "type": "", "bonuses": "", "summary": "—",
                   "status_at_expiry": ""}
            _ident = {"archetype": "—", "personality": "",
                      "ambition": "", "nationality": "",
                      "junior_league": ""}
        sal, yrs = _ci["salary"], _ci["years"]
        def _row(key, label, disp, num=None, hb=True):
            return {"key": key, "label": label, "display": disp or "—",
                    "numval": num, "higher_better": hb, "bar": False}
        contract = [
            _row("CONTRACT", "Contract", _ci["summary"]),
            _row("CAPHIT", "Cap Hit (AAV)",
                 _fmt_money(sal) if sal else "--",
                 sal if sal else None, hb=False),
            _row("TERM", "Term Remaining",
                 (f"{yrs} yr{'s' if yrs != 1 else ''}" if yrs else "--"),
                 yrs if yrs else None),
            _row("EXPIRES", "Expires",
                 _ci["expires"] + (f" → {_ci['status_at_expiry']}"
                                    if _ci.get("status_at_expiry")
                                    else "")),
            _row("CLAUSE", "Clause", _ci["clause"] or "none"),
            _row("CTYPE", "Contract Type", _ci["type"]),
            _row("BONUSES", "Bonuses", _ci["bonuses"] or "none"),
        ]

        # attribute groups
        lists = ([("Technical", _GOALIE_TECHNICAL),
                  ("Mental", _GOALIE_MENTAL),
                  ("Physical", _GOALIE_PHYSICAL)] if goalie else
                 [("Technical", _SKATER_TECHNICAL),
                  ("Mental", _SKATER_MENTAL),
                  ("Physical", _SKATER_PHYSICAL)])
        attr_groups = []
        for gname, fields in lists:
            rows = []
            for label, field in fields:
                # Fog: scout belief for other clubs, exact for own.
                # Raw getattr here leaked sealed attributes.
                val = safe_call(
                    lambda f=field: __import__(
                        "scouting_profiles").displayed_attribute(
                            p, f, self._user_team()),
                    None, context="compare/_player_data")
                if val is None:
                    continue
                rows.append((label, int(_to100(val))))
            attr_groups.append({"name": gname, "rows": rows})

        from form_rating import form_average as _form_average
        _favg = _form_average(p)
        profile = [
            {"key": "AGE", "label": "Age", "display": str(age),
             "numval": age, "higher_better": False, "bar": False},
            {"key": "OVR", "label": "Overall (belief)",
             "display": str(self._overall(p)),
             "numval": self._overall(p), "higher_better": True,
             "bar": True},
            {"key": "FORM", "label": "Form (avg last 5 \u2605 /10)",
             "display": (f"{_favg:.1f} \u2605"
                         if _favg is not None else "—"),
             "numval": _favg,
             "higher_better": True, "bar": _favg is not None},
            {"key": "HEIGHT", "label": "Height",
             "display": str(safe_call(lambda: getattr(p, "height", "—"),
                                      "—", context="compare/_player_data")),
             "numval": None, "higher_better": True, "bar": False},
            {"key": "WEIGHT", "label": "Weight",
             "display": (f"{p.weight} lb" if safe_call(
                 lambda: getattr(p, "weight", None), None,
                 context="compare/_player_data") else "—"),
             "numval": safe_call(lambda: getattr(p, "weight", None),
                                 None, context="compare/_player_data"),
             "higher_better": True, "bar": False},
            {"key": "HAND", "label": "Shoots",
             "display": str(safe_call(
                 lambda: getattr(p, "handedness", "—"), "—",
                 context="compare/_player_data")),
             "numval": None, "higher_better": True, "bar": False},
            {"key": "ARCH", "label": "Archetype",
             "display": _ident.get("archetype") or "—",
             "numval": None, "higher_better": True, "bar": False},
            {"key": "PERS", "label": "Personality",
             "display": _ident.get("personality") or "—",
             "numval": None, "higher_better": True, "bar": False},
            {"key": "AMB", "label": "Ambition",
             "display": _ident.get("ambition") or "—",
             "numval": None, "higher_better": True, "bar": False},
            {"key": "NAT", "label": "Nationality / Junior",
             "display": " · ".join(x for x in (
                 _ident.get("nationality"),
                 _ident.get("junior_league")) if x) or "—",
             "numval": None, "higher_better": True, "bar": False},
            {"key": "DRAFT", "label": "Drafted",
             "display": (f"{getattr(p, 'draft_year', '')} "
                         f"{getattr(p, 'draft_position', '')}".strip()
                         or "—"),
             "numval": None, "higher_better": True, "bar": False},
        ]
        return {"obj": p, "name": str(name), "team": team_name,
                "position": pos, "age": age, "overall": self._overall(p),
                "is_goalie": goalie, "stats": stats, "contract": contract,
                "stats_from": stats_from,
                "contract_summary": _ci["summary"], **_ident,
                "profile": profile, "attr_groups": attr_groups}

    # ------------------------------------------------------------------
    # table
    # ------------------------------------------------------------------
    def _rebuild_table(self):
        _sb=self._table.verticalScrollBar(); _pos=_sb.value()
        datas = []
        for p in self._players:
            try:
                datas.append(self._player_data(p))
            except Exception:
                continue
        n = len(datas)
        if n < 2:
            self._table.hide()
            self._scorecard.hide()
            self._verdict.hide()
            self._empty.show()
            self._empty_panels.show()
            return
        self._empty.hide()
        self._empty_panels.hide()
        self._table.show()
        self._scorecard.show()
        self._verdict.show()

        # Build unified row list:
        # ("section", title) | ("row", label, [cellspec...])
        # cellspec: {display, numval|None, higher_better, bar}
        rows = []
        def _cells_for(key, source):
            cells = []
            for d in datas:
                match = next((s for s in d[source] if s["key"] == key),
                             None)
                cells.append(match or {"display": "—", "numval": None,
                                       "higher_better": True, "bar": False})
            return cells

        rows.append(("section", "Profile & Form"))
        for key in ("AGE", "OVR", "FORM", "ARCH", "PERS", "AMB", "NAT",
                    "HEIGHT", "WEIGHT", "HAND", "DRAFT"):
            label = next((s_["label"] for d in datas
                          for s_ in d.get("profile", [])
                          if s_["key"] == key), key)
            rows.append(("row", label, _cells_for(key, "profile")))
        seasons = [d.get("stats_from", "") for d in datas]
        rows.append(("section", "Last Season Stats"
                     if "Last season" in seasons
                     and "This season" not in seasons else "Season Stats"))
        if "Last season" in seasons and len(set(seasons)) > 1:
            # One heading can't name both: say which season per player.
            rows.append(("row", "Stats from", [
                {"display": s, "numval": None, "higher_better": True,
                 "bar": False} for s in seasons]))
        stat_labels = {}
        for d in datas:
            for s in d["stats"]:
                stat_labels[s["key"]] = s["label"]
        for key in STAT_ORDER:
            if key not in stat_labels:
                continue
            rows.append(("row", stat_labels[key],
                         _cells_for(key, "stats")))

        rows.append(("section", "Contract"))
        for key in ("CONTRACT", "CAPHIT", "TERM", "EXPIRES", "CLAUSE",
                    "CTYPE", "BONUSES"):
            label = next((s_["label"] for d in datas
                          for s_ in d.get("contract", [])
                          if s_["key"] == key), key)
            rows.append(("row", label, _cells_for(key, "contract")))

        # -- attributes: union of labels per group, in profile order --
        groups = []
        for d in datas:
            for g in d["attr_groups"]:
                ex = next((x for x in groups if x["name"] == g["name"]),
                          None)
                if ex is None:
                    ex = {"name": g["name"], "labels": []}
                    groups.append(ex)
                for label, _v in g["rows"]:
                    if label not in ex["labels"]:
                        ex["labels"].append(label)
        for g in groups:
            rows.append(("section", f"{g['name']} Attributes"))
            for label in g["labels"]:
                cells = []
                for d in datas:
                    val = None
                    for gg in d["attr_groups"]:
                        if gg["name"] == g["name"]:
                            for rl, rv in gg["rows"]:
                                if rl == label:
                                    val = rv
                                    break
                    cells.append({"display": str(val) if val is not None
                                  else "—",
                                  "numval": val, "higher_better": True,
                                  "bar": val is not None})
                rows.append(("row", label, cells))

        self._update_verdict(datas, rows)
        t = self._table
        t.setSortingEnabled(False)
        t.clear()
        t.setRowCount(len(rows) + 1)   # + header row
        t.setColumnCount(n + 1)
        t.setHorizontalHeaderLabels([""] + [d["name"] for d in datas])
        t.horizontalHeader().setStretchLastSection(False)
        t.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        t.setVerticalScrollMode(t.__class__.ScrollMode.ScrollPerPixel)
        # Player columns stretch to fill whatever width the screen
        # actually has (the old fixed-width math ran while the
        # table was hidden, so a 2-player compare ended at half
        # width with a void on the right).
        hdr = t.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Interactive)
        t.setColumnWidth(0, 240)
        for c in range(1, n + 1):
            hdr.setSectionResizeMode(c, QHeaderView.Stretch)

        # header row (row 0): player cards
        for c, d in enumerate(datas, start=1):
            _bg, _fg = ovr_pill(d["overall"])
            head = QLabel(
                f"<b style='font-size:14px'>{d['name']}</b><br>"
                f"<span style='color:{TOKENS['muted']}'>{d['team']} · {d['position']} "
                f"· Age {d['age']}</span><br>"
                f"<span style='background:{_bg}; color:{_fg}; "
                f"font-weight:800'>&nbsp;{d['overall']} OVR&nbsp;</span><br>"
                f"<span style='color:{TOKENS['muted']}'>"
                f"{' · '.join(x for x in (d.get('archetype'), d.get('personality'), ('ambition: ' + d['ambition']) if d.get('ambition') else '') if x and x != '—')}"
                f"</span><br>"
                f"<span style='color:{TOKENS['muted']}'>"
                f"{d.get('contract_summary') or ''}</span>")
            head.setAlignment(Qt.AlignCenter)
            head.setWordWrap(True)
            t.setCellWidget(0, c, head)
        t.setRowHeight(0, 118)
        corner = QTableWidgetItem("")
        corner.setFlags(Qt.NoItemFlags)
        t.setItem(0, 0, corner)

        for r, row in enumerate(rows, start=1):
            if row[0] == "section":
                item = QTableWidgetItem(row[1].upper())
                item.setFlags(Qt.NoItemFlags)
                font = item.font()
                font.setBold(True)
                item.setFont(font)
                item.setForeground(Qt.GlobalColor.white)
                item.setBackground(Qt.darkBlue)
                t.setItem(r, 0, item)
                t.setSpan(r, 0, 1, n + 1)
                t.setRowHeight(r, 28)
                continue
            _tag, label, cells = row
            lab = QTableWidgetItem(label)
            lab.setFlags(Qt.NoItemFlags)
            lab.setForeground(Qt.lightGray)
            t.setItem(r, 0, lab)

            # winner highlighting (direction-aware)
            vals = [c["numval"] for c in cells
                    if isinstance(c["numval"], (int, float))]
            win_idx, lose_idx = set(), set()
            if len(vals) >= 2:
                hb = cells[0]["higher_better"]
                best = max(vals) if hb else min(vals)
                worst = min(vals) if hb else max(vals)
                if best != worst:
                    for i, c in enumerate(cells):
                        if c["numval"] == best:
                            win_idx.add(i)
                        elif c["numval"] == worst:
                            lose_idx.add(i)

            for c, cell in enumerate(cells, start=1):
                i = c - 1
                if cell.get("bar") and isinstance(cell["numval"],
                                                 (int, float)):
                    wrap = QFrame()
                    lay = QVBoxLayout(wrap)
                    lay.setContentsMargins(8, 2, 8, 2)
                    lay.addWidget(_compact_bar(int(cell["numval"])))
                    if i in win_idx:
                        wrap.setStyleSheet(WIN_STYLE)
                    elif i in lose_idx:
                        wrap.setStyleSheet(LOSE_STYLE)
                    else:
                        wrap.setStyleSheet(NEUTRAL_STYLE)
                    t.setCellWidget(r, c, wrap)
                    t.setRowHeight(r, 32)
                else:
                    item = QTableWidgetItem(str(cell["display"]))
                    item.setFlags(Qt.NoItemFlags)
                    item.setTextAlignment(Qt.AlignCenter)
                    if i in win_idx:
                        item.setForeground(QColor(TOKENS["good"]))
                        font = item.font()
                        font.setBold(True)
                        item.setFont(font)
                    elif i in lose_idx:
                        item.setForeground(QColor(TOKENS["danger_light"]))
                    t.setItem(r, c, item)
                    if t.rowHeight(r) < 26:
                        t.setRowHeight(r, 26)
        from PySide6.QtCore import QTimer as _QT
        _QT.singleShot(0, lambda: _sb.setValue(min(_pos,_sb.maximum())))

    def _update_verdict(self, datas, rows):
        wins = [0] * len(datas)
        gaps = []
        # Verdict counts performance only: age/height/weight/contract
        # rows used to pad the win total (younger + cheaper + shorter
        # term "won" three rows before a puck dropped).
        _skip = {"Age", "Height", "Weight", "Shoots", "Drafted",
                 "Archetype", "Personality", "Ambition",
                 "Nationality / Junior", "Contract", "Cap Hit (AAV)",
                 "Term Remaining", "Expires", "Clause",
                 "Contract Type", "Bonuses"}
        for row in rows:
            if row[0] != "row":
                continue
            _tag, label, cells = row
            if label in _skip:
                continue
            vals = [(i, c["numval"]) for i, c in enumerate(cells)
                    if isinstance(c.get("numval"), (int, float))]
            if len(vals) < 2:
                continue
            hb = cells[0]["higher_better"]
            best = (max if hb else min)(v for _i, v in vals)
            worst = (min if hb else max)(v for _i, v in vals)
            if best == worst:
                continue
            for i, v in vals:
                if v == best:
                    wins[i] += 1
            if cells[0].get("bar"):
                bi = next(i for i, v in vals if v == best)
                gaps.append((abs(best - worst), label,
                             datas[bi]["name"], best, worst))
        gaps.sort(reverse=True)
        parts = [f"<b>{d['name']}</b> wins {wins[i]} row(s)"
                 for i, d in enumerate(datas)]
        text = "VERDICT — " + " · ".join(parts) + "."
        if gaps:
            text += " Biggest gaps: " + "; ".join(
                f"{label} ({name} {best:.0f} vs {worst:.0f})"
                for _g, label, name, best, worst in gaps[:3]) + "."
        text += (" Attributes are scout belief for other clubs, "
                 "exact for your own.")
        self._verdict.setText(text)
        self._render_scorecard(datas, rows)

    def _render_scorecard(self, datas, rows):
        """Head-to-head fill: attribute diff bars + contract
        comparison + category scorecard, all derived from the same
        rows as the table (fog-safe: belief values only)."""
        from .base import make_panel, team_accent
        clear_layout(self._scorecard_lay)
        cats = {}
        section = "Profile"
        gaps = []
        for row in rows:
            if row[0] == "section":
                section = row[1]
                continue
            _tag, label, cells = row
            vals = [(i, c["numval"]) for i, c in enumerate(cells)
                    if isinstance(c.get("numval"), (int, float))]
            if len(vals) < 2:
                continue
            hb = cells[0]["higher_better"]
            best = (max if hb else min)(v for _i, v in vals)
            worst = (min if hb else max)(v for _i, v in vals)
            if best == worst:
                continue
            wins = cats.setdefault(section, [0] * len(datas))
            for i, v in vals:
                if v == best:
                    wins[i] += 1
            if cells[0].get("bar") and "Attributes" in section:
                bi = next(i for i, v in vals if v == best)
                per = [c["numval"] if isinstance(c.get("numval"),
                                                 (int, float)) else None
                       for c in cells]
                gaps.append((abs(best - worst), label, per, bi))
        gaps.sort(key=lambda g: -g[0])
        accent = team_accent(self.game)

        # 1) Attribute diff bars (widest gaps, per-player bars).
        diff_frame = QFrame()
        diff_frame.setObjectName("panel")
        diff_frame.setMinimumWidth(0)
        diff_frame.setStyleSheet(
            f"QFrame#panel {{ border-top: 3px solid {accent}; }}")
        dl = QVBoxLayout(diff_frame)
        dl.setContentsMargins(10, 8, 10, 10); dl.setSpacing(4)
        head = QLabel(sentence("Biggest attribute gaps"))
        head.setObjectName("panel-title")
        dl.addWidget(head)
        legend = QLabel("  ".join(
            f"<span style='color:{_DIFF_COLORS[i % 4]}'>■</span> "
            f"{d['name']}" for i, d in enumerate(datas)))
        legend.setTextFormat(Qt.RichText)
        legend.setWordWrap(True)
        legend.setMinimumWidth(0)
        style_text(legend, "muted", 11.5, 700)
        dl.addWidget(legend)
        if gaps:
            dl.addWidget(_DiffBars(
                [(label, per, bi) for _g, label, per, bi in gaps[:6]]), 1)
        else:
            even = QLabel("Dead even — no attribute gaps.")
            style_text(even, "muted", 12)
            dl.addWidget(even, 1)
        self._scorecard_lay.addWidget(diff_frame, 2)

        # 2) Contract comparison (cap / term / expiry / clause /
        #    value per OVR point), not just a salary line.
        contract_rows = []
        values = []
        for d in datas:
            by_key = {c["key"]: c for c in d.get("contract", [])}
            last = d["name"].split()[-1]
            cap = by_key.get("CAPHIT", {})
            contract_rows.append((
                f"{last} cap hit",
                f"{cap.get('display', '--')} · "
                f"{by_key.get('TERM', {}).get('display', '--')}"))
            contract_rows.append((
                f"{last} expires",
                str(by_key.get("EXPIRES", {}).get("display", "—"))))
            contract_rows.append((
                f"{last} clause / type",
                f"{by_key.get('CLAUSE', {}).get('display', 'none')} · "
                f"{by_key.get('CTYPE', {}).get('display', '—')}"))
            sal = cap.get("numval")
            if sal and d.get("overall"):
                values.append((sal / d["overall"], d["name"]))
        if values:
            per_ovr, vname = min(values)
            contract_rows.append((
                "Best value",
                f"{vname} · ${per_ovr / 1000:.0f}K per OVR pt"))
            dear = max(values)
            if dear[1] != vname:
                contract_rows.append((
                    "Priciest per OVR",
                    f"{dear[1]} · ${dear[0] / 1000:.0f}K per OVR pt"))
        panel = make_panel("Contract comparison", contract_rows, accent)
        panel.setMinimumWidth(0)
        self._scorecard_lay.addWidget(panel, 1)

        # 3) Category scorecard + who's in it / how to read it.
        score_rows = []
        for section, wins in cats.items():
            leader = max(range(len(datas)), key=lambda i: wins[i])
            score_rows.append((
                section,
                " · ".join(f"{d['name'].split()[-1]} {wins[i]}"
                           for i, d in enumerate(datas))
                + f"  → {datas[leader]['name'].split()[-1]}"))
        for d in datas:
            score_rows.append((
                f"{d['name']} · {d['position']} · age {d['age']}",
                f"{d['overall']} OVR · {d['team']}"))
        score_rows.append(("Reading it",
                           "green = best in row, red = worst"))
        score_rows.append(("Fog", "other clubs = scout belief"))
        panel = make_panel("Category scorecard",
                           score_rows or [("No rows yet", "")], accent)
        panel.setMinimumWidth(0)
        self._scorecard_lay.addWidget(panel, 1)
