"""Manager Hub — the GM dashboard.

Native port of web_ui/screens/manager.py + manager.js (itself a port of
manager_hub_window.py, season_goals.py, gm_relationships_window.py and
analytics_hub.py). All reads are direct Python calls on the game object;
writes (set expectation, request patience) call the real board methods.
"""
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
    QTableWidget, QTableWidgetItem, QProgressBar, QGridLayout, QFrame,
    QScrollArea, QSizePolicy,
)
from PySide6.QtCore import Qt

from .base import (BaseScreen, apply_table_layout, clear_layout,
                   cross_link_row, make_panel, team_accent)
from .spice import (apply_table_spice, identity_header, kpi_card_grid,
                    spice_bar_panel, spice_empty)
from .history_book import man_row
from .tactics_boards import bar, text
from native_ui.wording import sentence
from native_ui.safe import safe_call
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_text


# Rough full-season point targets per expectation (estimates, labeled as
# such -- ported from manager_hub_window.ManagerHubView._EXPECTATION_TARGETS).
_EXPECTATION_TARGETS = {
    "win_cup": (108, "roughly 108+ points — a top seed and a full Cup run"),
    "contend": (100, "roughly 100+ points — a top-four seed for a deep run"),
    "playoffs": (94, "roughly 94+ points — the usual playoff cutoff range"),
    "rebuild": (None, "no points target — player development is the goal"),
}

_ASK_NAMES = {"win_cup": "Win the Cup", "contend": "Deep run",
              "playoffs": "Playoffs", "rebuild": "Rebuild"}

_OWNER_WORDS = {
    "patient_builder": "The owner is a patient builder and gives time freely.",
    "demanding": "The owner wants to win now and seldom gives more time.",
    "meddler": "The owner likes a say: more time comes with conditions.",
    "distant": "The owner barely watches. Nobody can guess the answer.",
}

_VERDICT_STYLE = {
    "preseason": (TOKENS["faint"], "Preseason"),
    "rebuild": (TOKENS["good_light"], "Rebuilding"),
    "on_track": (TOKENS["good"], "On track"),
    "within_reach": (TOKENS["warn2"], "Within reach"),
    "off_the_pace": (TOKENS["danger"], "Off the pace"),
}

_GOAL_STATUS_STYLE = {
    "hit": (TOKENS["good"], "Hit"),
    "on_track": (TOKENS["good_light"], "On track"),
    "at_risk": (TOKENS["warn2"], "At risk"),
    "behind": (TOKENS["danger"], "Behind"),
    "preseason": (TOKENS["faint"], "Preseason"),
}

_TREND_ARROW = {"warming": "\u2191", "cooling": "\u2193", "steady": "\u2192"}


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
            return (self.data(Qt.UserRole)
                    < other.data(Qt.UserRole))
        except Exception:
            return self.text() < other.text()


def _section(title):
    """Section container with a theme header."""
    box = QFrame()
    box.setObjectName("tile")
    box.setMinimumWidth(0)  # content min-widths forced h-scroll at 1024
    box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    lay = QVBoxLayout(box)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(8)
    head = QLabel(sentence(title))
    head.setObjectName("section-header")
    lay.addWidget(head)
    return box, lay


def _is_goalie(p):
    from position_utils import is_goalie
    return is_goalie(p)


def _pill(text, color):
    lbl = QLabel(text)
    style_text(lbl, color, 12, 700, extra=f"background: {color}22; border: 1px solid {color}; border-radius: 10px; padding: 2px 10px;")
    return lbl


class _PaceTrack(QWidget):
    """What the board could ask for, in points, and where the season is
    heading."""

    def __init__(self, asks, current, pace, parent=None):
        super().__init__(parent)
        self._asks, self._current, self._pace = asks, current, pace
        self.setMinimumHeight(92)
        self.setToolTip("The marks are rough: a playoff place usually takes "
                        "about 94 points.")

    def paintEvent(self, _ev):
        from PySide6.QtCore import QPointF, QRectF
        from PySide6.QtGui import QFont, QPainter, QPen
        from native_ui.skin import QColor
        pts = [v for _n, v in self._asks] + (
            [self._pace] if self._pace is not None else [])
        lo, hi = min(pts) - 12, max(pts) + 8
        left, width, y = 8, max(1, self.width() - 16), 46

        def x(v):
            return left + width * (v - lo) / (hi - lo)
        q = QPainter(self)
        q.setRenderHint(QPainter.Antialiasing)
        q.setPen(Qt.NoPen)
        q.setBrush(QColor(TOKENS["border"]))
        q.drawRoundedRect(QRectF(left, y - 4, width, 8), 4, 4)
        ask = next((v for n, v in self._asks if n == self._current), None)
        font = QFont(self.font())
        if self._pace is not None:
            good = ask is None or self._pace >= ask - 2
            tone = QColor(TOKENS["good"] if good else
                          TOKENS["warn2"] if self._pace >= ask - 8
                          else TOKENS["danger"])
            q.setBrush(tone)
            q.drawRoundedRect(QRectF(left, y - 4, x(self._pace) - left, 8),
                              4, 4)
        for name, v in self._asks:
            mine = name == self._current
            q.setPen(QPen(QColor(TOKENS["text_strong" if mine else "muted"]),
                          3 if mine else 2))
            q.drawLine(QPointF(x(v), y - 9), QPointF(x(v), y + 9))
            font.setPixelSize(12)
            font.setBold(mine)
            q.setFont(font)
            q.drawText(QRectF(x(v) - 60, y + 12, 120, 16), Qt.AlignCenter,
                       name)
            q.drawText(QRectF(x(v) - 60, y + 27, 120, 16), Qt.AlignCenter,
                       str(v))
        if self._pace is not None:
            at = x(self._pace)
            q.setPen(QPen(QColor(TOKENS["text_strong"]), 2))
            q.setBrush(tone)
            q.drawEllipse(QPointF(at, y), 8, 8)
            font.setPixelSize(13)
            font.setBold(True)
            q.setFont(font)
            box = QRectF(at - 70, 8, 140, 18)
            if box.right() > self.width():
                box.moveRight(self.width())
            q.drawText(box, Qt.AlignRight | Qt.AlignVCenter
                       if box.right() >= self.width() else Qt.AlignCenter,
                       f"Heading for {self._pace:.0f}")
        q.end()


# Team facet display names: plain attribute averages, never
# composite-rating names (no composite ratings anywhere).
_FACET_LABELS = {
    "shooting": "Shooting",
    "defense": "Defending",
    "physicality": "Strength",
    "skating": "Skating",
    "goaltending": "Goaltending",
}


class ManagerScreen(BaseScreen):
    """GM hub: board, season goals summary, analytics, relationships,
    profile, press."""

    title = "Manager"

    def __init__(self, game, main_window, parent=None):
        self._exp_combo = None
        self._rels_table = None
        self._rels_rows = []
        self._squad_table = None
        # Weekly training schedule widgets (rebuilt by refresh()).
        self._training_preset_combo = None
        self._training_unit_combos = {}
        # Active press-conference session: survives refresh() so a presser
        # is parked (not lost) when the user navigates away and back.
        self._presser = None
        super().__init__(game, main_window, parent)

    # ------------------------------------------------------------------
    # navigation helper (show_screen lands when the shell wires it)
    # ------------------------------------------------------------------
    def _navigate(self, name):
        fn = getattr(self.main_window, "show_screen", None)
        if callable(fn):
            try:
                fn(name)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # game access
    # ------------------------------------------------------------------
    def _gm(self):
        return getattr(self.game, "game_manager", None) or self.game

    def _league(self):
        gm = self._gm()
        return (safe_call(lambda: getattr(gm, "league", None), context='manager/_league')
                or safe_call(lambda: getattr(self.game, "league", None), context='manager/_league'))

    def _user_team(self):
        gm = self._gm()
        return (safe_call(lambda: getattr(gm, "user_team", None), context='manager/_user_team')
                or safe_call(lambda: getattr(self.game, "user_team", None), context='manager/_user_team'))

    def _career(self):
        return (safe_call(lambda: getattr(self._gm(), "career", None), context='manager/_career')
                or safe_call(lambda: getattr(self.game, "career", None), context='manager/_career'))

    def _board(self):
        career = self._career()
        return safe_call(lambda: getattr(career, "board", None), context='manager/_board')

    # ------------------------------------------------------------------
    # layout
    # ------------------------------------------------------------------
    def _build_body(self):
        # Manager owns the dashboard; GM Options/Relations are tools,
        # not duplicate dashboards -- link, don't duplicate panels.
        self._layout.addLayout(cross_link_row(self, [
            ("GM Options (tools)", "gm_options"),
            ("GM Relationships", "gm_relationships"),
            ("Rivalry", "systems_rivalry")]))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        content.setMinimumWidth(0)
        grid = QGridLayout(content)
        grid.setSpacing(14)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        board_box, board_lay = _section("Board")
        self._build_board(board_lay)
        # Two columns that each find their own height: side by side in
        # rows, the shorter of a pair was half empty.
        left, right = QVBoxLayout(), QVBoxLayout()
        for c, col in enumerate((left, right)):
            col.setSpacing(14)
            grid.addLayout(col, 0, c)
        left.addWidget(board_box)

        profile_box, profile_lay = _section("Profile")
        self._build_profile(profile_lay)
        right.addWidget(profile_box)

        goals_box, goals_lay = _section("Season Goals")
        self._build_goals(goals_lay)
        left.addWidget(goals_box)

        analytics_box, analytics_lay = _section("Team Analytics")
        self._build_analytics(analytics_lay)
        right.addWidget(analytics_box)

        rels_box, rels_lay = _section("GM Relationships")
        self._build_relationships(rels_lay)
        left.addWidget(rels_box)

        press_box, press_lay = _section("Press")
        self._build_press(press_lay)
        right.addWidget(press_box)

        left.addStretch(1)
        right.addStretch(1)

        opp_box, opp_lay = _section("Opposition Report")
        self._build_opposition(opp_lay)
        grid.addWidget(opp_box, 3, 0, 1, 2)

        training_box, training_lay = _section("Weekly Training Schedule")
        self._build_training(training_lay)
        grid.addWidget(training_box, 4, 0, 1, 2)

        squad_box, squad_lay = _section("Squad — Private Chats")
        self._build_squad(squad_lay)
        grid.addWidget(squad_box, 5, 0, 1, 2)

        # Inner tables/combos/labels must not force content wider
        # than the viewport (right column clipped at 1024).
        for w in content.findChildren(QWidget):
            w.setMinimumWidth(0)
            if isinstance(w, QLabel):
                w.setWordWrap(True)
        scroll.setWidget(content)
        self._layout.addWidget(scroll, 1)

    def refresh(self):
        # Rebuild everything from the live game state.
        while self._layout.count() > 1:
            item = self._layout.takeAt(1)
            child = item.widget()
            if child is not None:
                child.hide()  # film-review: visible orphan becomes white top-level window
                child.setParent(None)
                child.deleteLater()
            elif item.layout() is not None:
                clear_layout(item.layout())
        self._build_body()
        # Rebuilt tables miss BaseScreen's show/resize fit and
        # render squeezed-left with a right void; fit once laid out.
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self._fit_tables)

    # ------------------------------------------------------------------
    # Board
    # ------------------------------------------------------------------
    def _board_data(self):
        import manager_career as mc
        board = self._board()
        if board is None:
            return None
        league = self._league()
        cd = safe_call(lambda: getattr(self.game, "current_date", None), context='manager/_board_data')
        today = cd.isoformat() if cd is not None and hasattr(
            cd, "isoformat") else ""

        expectations = [{"key": k, "label": v["label"],
                         "description": v["description"]}
                        for k, v in mc.EXPECTATIONS.items()]
        exp = safe_call(lambda: getattr(board, "expectation", None), context='manager/_board_data') or "playoffs"
        exp_info = mc.EXPECTATIONS.get(exp, mc.EXPECTATIONS["playoffs"])

        w = safe_call(lambda: int(getattr(board, "season_wins", 0) or 0), 0, context='manager/_board_data')
        l = safe_call(lambda: int(getattr(board, "season_losses", 0) or 0), 0, context='manager/_board_data')
        otl = safe_call(lambda: int(getattr(board, "season_otl", 0) or 0), 0, context='manager/_board_data')
        gp = w + l + otl
        pts = w * 2 + otl
        slate = safe_call(lambda: int(
            getattr(league, "season_games_count", 82) or 82), 82, context='manager/_board_data')
        target, note = _EXPECTATION_TARGETS.get(exp, (94, ""))

        pace = round(pts / gp * slate, 1) if gp else None
        if gp == 0:
            verdict, gap = "preseason", None
        elif target is None:
            verdict, gap = "rebuild", None
        else:
            gap = round(pace - target, 1)
            verdict = ("on_track" if gap >= -2
                       else "within_reach" if gap >= -8
                       else "off_the_pace")

        return {
            "confidence": safe_call(lambda: int(
                getattr(board, "confidence", 60) or 0), 60, context='manager/_board_data'),
            "job_status": safe_call(lambda: str(
                getattr(board, "job_status", "Stable")), "Stable", context='manager/_board_data'),
            "sacked": bool(safe_call(lambda: getattr(board, "sacked", False),
                                 False, context='manager/_board_data')),
            "expectation": exp,
            "expectation_label": exp_info["label"],
            "expectation_description": exp_info["description"],
            "expectations": expectations,
            "record": {"w": w, "l": l, "otl": otl, "pts": pts, "gp": gp,
                       "slate": slate, "pace": pace},
            "verdict": verdict,
            "verdict_gap": gap,
            "target_note": note,
            "last_review": safe_call(lambda: str(
                getattr(board, "last_review", "") or ""), "", context='manager/_board_data'),
            "patience_status": safe_call(lambda: str(
                (board.patience_status(today) if hasattr(board, 'patience_status') else '')), "", context='manager/_board_data'),
            "owner_archetype": safe_call(lambda: str(
                getattr(getattr(board, "owner", None), "archetype", "")),
                "", context='manager/_board_data'),
            "consequences": safe_call(lambda: list(
                (board.current_consequences() if hasattr(board, 'current_consequences') else [])), [], context='manager/_board_data') or [],
            "cutoff_pace": self._playoff_cutoff_pace(league, slate),
        }

    def _playoff_cutoff_pace(self, league, slate):
        """Approximate full-slate pace of the 16th-place team, or None."""
        try:
            if league is None:
                return None
            gm = self._gm()
            standings = (safe_call(lambda: getattr(league, "standings", None), context='manager/_playoff_cutoff_pace')
                         or safe_call(lambda: getattr(gm, "standings", None), context='manager/_playoff_cutoff_pace'))
            if not standings or len(standings) < 16:
                return None
            paces = []
            for s in standings.values():
                g = s.get("W", 0) + s.get("L", 0) + s.get("OTL", 0)
                if g > 0:
                    paces.append(s.get("Points", 0) / g * slate)
            if len(paces) < 16:
                return None
            return round(sorted(paces, reverse=True)[15], 0)
        except Exception:
            return None

    def _build_board(self, lay):
        d = safe_call(self._board_data, context='manager/_build_board')
        if not d:
            lay.addWidget(spice_empty(
                "No board to answer to yet",
                "Start a career and the board lands here: "
                "confidence, job status, season expectation and "
                "the points pace they demand.",
                accent=team_accent(self.game),
                chips=[("NO CAREER", "warn")]))
            lay.addWidget(make_panel("Expectation ladder", [
                (v["label"],
                 f"~{_EXPECTATION_TARGETS[k][0]} pts"
                 if _EXPECTATION_TARGETS.get(k, (None,))[0]
                 else "development")
                for k, v in __import__("manager_career").EXPECTATIONS.items()
            ], team_accent(self.game)))
            return

        rec = d["record"]
        top = QHBoxLayout()
        top.setSpacing(18)
        conf = d["confidence"]
        tone = "good" if conf >= 60 else "warn2" if conf >= 35 else "danger"
        num = QLabel(f"{conf}")
        style_text(num, tone, 40, 800)
        top.addWidget(num)
        words = QVBoxLayout()
        words.setSpacing(3)
        words.addWidget(text(
            "You have been let go" if d["sacked"] else
            f"The board's trust in you, out of 100. Your job is "
            f"{d['job_status'].lower()}.", "text_strong", 13, 600))
        words.addWidget(bar(conf / 100, tone))
        owner = _OWNER_WORDS.get(d["owner_archetype"], "")
        if owner:
            words.addWidget(text(owner, "muted", 12))
        top.addLayout(words, 1)
        lay.addLayout(top)

        # What they ask, and where the season is heading.
        asks = [(_ASK_NAMES[k], t[0]) for k, t in
                sorted(_EXPECTATION_TARGETS.items(),
                       key=lambda kv: kv[1][0] or 0) if t[0]]
        lay.addWidget(_PaceTrack(asks, _ASK_NAMES.get(d["expectation"]),
                                 rec["pace"]))
        _colour, verdict = _VERDICT_STYLE.get(
            d["verdict"], (TOKENS["faint"], d["verdict"]))
        gap = d["verdict_gap"]
        lay.addWidget(text(
            "No games played yet." if not rec["gp"] else
            f"{rec['w']}-{rec['l']}-{rec['otl']}, {rec['pts']} points from "
            f"{rec['gp']} games. {verdict}"
            + ("" if gap is None else
               f", {abs(gap):.0f} points {'above' if gap >= 0 else 'below'} "
               "what they ask") + ".", "text_soft", 13))

        pick = QHBoxLayout()
        pick.addWidget(text("They ask you to", "muted", 12, wrap=False))
        self._exp_combo = QComboBox()
        self._exp_combo.setMinimumContentsLength(10)
        self._exp_combo.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon)
        for e in d["expectations"]:
            self._exp_combo.addItem(e["label"], e["key"])
        idx = self._exp_combo.findData(d["expectation"])
        if idx >= 0:
            self._exp_combo.setCurrentIndex(idx)
        self._exp_combo.currentIndexChanged.connect(self._update_exp_desc)
        pick.addWidget(self._exp_combo, 1)
        save_btn = QPushButton("Ask to Change It")
        save_btn.setObjectName("primary-btn")
        save_btn.clicked.connect(self._on_save_expectation)
        pick.addWidget(save_btn)
        patience_btn = QPushButton("Request Patience")
        patience_btn.clicked.connect(self._on_request_patience)
        pick.addWidget(patience_btn)
        lay.addLayout(pick)
        self._exp_desc = text(d["expectation_description"], "muted", 12)
        lay.addWidget(self._exp_desc)
        if d["patience_status"]:
            lay.addWidget(text(d["patience_status"], "text_soft", 12))
        for c in d["consequences"]:
            lay.addWidget(text(str(c), "warn2", 12))
        lay.addStretch(1)

    def _update_exp_desc(self):
        if self._exp_combo is None:
            return
        d = safe_call(self._board_data, context='manager/_update_exp_desc')
        if not d:
            return
        key = self._exp_combo.currentData()
        ex = next((e for e in d["expectations"] if e["key"] == key), None)
        if ex:
            self._exp_desc.setText(ex["description"])

    def _on_save_expectation(self):
        import manager_career as mc
        board = self._board()
        if board is None or self._exp_combo is None:
            return
        key = str(self._exp_combo.currentData() or "").strip()
        if key not in mc.EXPECTATIONS:
            modal.warning(self, "Board", "Unknown expectation.")
            return
        try:
            from ai_gm_identity import (ask_owner_for_target,
                                        league_relative_expectation)
            gm = getattr(self.game, "game_manager", None) or self.game
            clubs = [t for t in gm.league.teams
                     if int(getattr(t, "league_level", 1) or 1) == 1]
            ok, msg = ask_owner_for_target(
                board, key, league_relative_expectation(self._user_team(), clubs))
        except Exception as exc:
            modal.warning(self, "Board",
                                f"Could not save: {exc}")
            return
        if not ok:
            modal.information(self, "Board", msg)
        self.refresh()

    def _on_request_patience(self):
        board = self._board()
        if board is None:
            return
        from mp_routes import _mp_route
        gm = self._gm()
        if _mp_route(gm, "owner_meeting", {}, on_sent=lambda: modal.information(
                self, "Board", "Your request went to the host.")):
            return
        # The engine asks the owner and settles the room, as it does for
        # a remote manager.
        _ok, text = gm._mp_owner_meeting({}, self._user_team(), None)
        modal.information(self, "Board", text.replace(": ", "\n\n", 1))
        self.refresh()

    # ------------------------------------------------------------------
    # Weekly training schedule
    # ------------------------------------------------------------------
    def _training(self):
        career = self._career()
        return safe_call(lambda: getattr(career, "training", None), context='manager/_training')

    def _build_training(self, lay):
        import manager_career as mc
        training = self._training()
        if training is None:
            lay.addWidget(spice_empty(
                "No training schedule yet",
                "Start a career to set the weekly training "
                "schedule — presets and per-unit intensity/focus "
                "drive development, injury risk and morale.",
                accent=team_accent(self.game),
                chips=[("NO CAREER", "warn")]))
            return

        hint = QLabel("Presets set every unit at once; customise per unit below. "
                      "The schedule drives weekly development rate, injury risk "
                      "and squad morale for your club.")
        hint.setWordWrap(True)
        hint.setObjectName("muted")
        lay.addWidget(hint)

        # Two columns: controls left, live effects right -- the
        # full-width tile was controls over a bullet list with the
        # right half void.
        cols = QHBoxLayout(); cols.setSpacing(14)
        left = QVBoxLayout(); left.setSpacing(8)
        prow = QHBoxLayout()
        prow.addWidget(QLabel("Preset:"))
        self._training_preset_combo = QComboBox()
        presets = list(mc.TRAINING_PRESETS.keys())
        if training.preset_name not in presets:
            presets = presets + ["Custom"]
        self._training_preset_combo.addItems(presets)
        self._training_preset_combo.setCurrentText(training.preset_name)
        self._training_preset_combo.activated.connect(
            self._on_training_preset_changed)
        prow.addWidget(self._training_preset_combo, 1)
        left.addLayout(prow)

        grid = QGridLayout()
        grid.setSpacing(6)
        for c, h in enumerate(("Unit", "Intensity", "Focus")):
            hl = QLabel(h)
            hl.setObjectName("section-header")
            grid.addWidget(hl, 0, c)
        self._training_unit_combos = {}
        for i, unit in enumerate(mc.TRAINING_UNITS, start=1):
            ul = QLabel(unit)
            grid.addWidget(ul, i, 0)
            cur_int, cur_foc = safe_call(
                lambda u=unit: training.schedule.get(u, ("Normal", "Balanced")),
                ("Normal", "Balanced"), context='manager/_build_training')
            icombo = QComboBox()
            icombo.addItems(list(mc.TRAINING_INTENSITIES))
            icombo.setCurrentText(cur_int)
            grid.addWidget(icombo, i, 1)
            fcombo = QComboBox()
            fcombo.addItems(list(mc.TRAINING_FOCI))
            fcombo.setCurrentText(cur_foc)
            grid.addWidget(fcombo, i, 2)
            self._training_unit_combos[unit] = (icombo, fcombo)
        left.addLayout(grid)
        apply_btn = QPushButton("Apply Custom Schedule")
        apply_btn.clicked.connect(self._on_apply_custom_training)
        left.addWidget(apply_btn, alignment=Qt.AlignLeft)
        left.addStretch()
        cols.addLayout(left, 3)

        right = QVBoxLayout(); right.setSpacing(8)
        fx = safe_call(lambda: training.weekly_effects(), None,
                       context='manager/_build_training') or {}
        dev = fx.get("development_mult", 1.0)
        inj = fx.get("injury_risk_mult", 1.0)
        mor = fx.get("morale_delta", 0)
        right.addWidget(kpi_card_grid([
            ("Development", f"x{dev}", "weekly rate",
             "good" if dev >= 1 else "warn"),
            ("Injury risk", f"x{inj}", "weekly",
             "good" if inj <= 1 else "danger"),
            ("Squad morale", f"{mor:+}" if isinstance(mor, (int, float)) else str(mor),
             "per week", "good" if (mor or 0) >= 0 else "warn"),
        ], accent=team_accent(self.game), columns=3))
        for n in fx.get("notes", []) or []:
            if n:
                right.addWidget(text(str(n), "text_soft", 12))
        right.addStretch()
        cols.addLayout(right, 2)
        lay.addLayout(cols)

    def _on_training_preset_changed(self, index):
        import manager_career as mc
        training = self._training()
        if training is None or self._training_preset_combo is None:
            return
        name = self._training_preset_combo.itemText(index)
        if name not in mc.TRAINING_PRESETS:
            return
        try:
            training.set_preset(name)
        except Exception as exc:
            modal.warning(self, "Training",
                                f"Could not apply preset: {exc}")
            return
        self.refresh()

    def _on_apply_custom_training(self):
        import manager_career as mc
        training = self._training()
        if training is None:
            return
        try:
            for unit, (icombo, fcombo) in self._training_unit_combos.items():
                training.set_unit(unit, icombo.currentText(),
                                  fcombo.currentText())
        except Exception as exc:
            modal.warning(self, "Training",
                                f"Could not apply schedule: {exc}")
            return
        # set_unit() flips preset_name to "Custom" itself.
        self.refresh()

    # ------------------------------------------------------------------
    # Season goals summary
    # ------------------------------------------------------------------
    def _goals_data(self):
        import season_goals as sg
        team = self._user_team()
        if team is None:
            return []
        board = self._board()
        w = safe_call(lambda: int(getattr(board, "season_wins", 0) or 0), 0, context='manager/_goals_data')
        l = safe_call(lambda: int(getattr(board, "season_losses", 0) or 0), 0, context='manager/_goals_data')
        otl = safe_call(lambda: int(getattr(board, "season_otl", 0) or 0), 0, context='manager/_goals_data')
        gp = w + l + otl
        league = self._league()
        slate = safe_call(lambda: int(
            getattr(league, "season_games_count", 82) or 82), 82, context='manager/_goals_data')
        expected_pct = (gp / slate * 100) if gp and slate else 0

        roster = safe_call(lambda: list(getattr(team, "roster", []) or []),
                       [], context='manager/_goals_data') or []
        goals = []
        for p in roster:
            prog = safe_call(lambda: sg.goal_progress(p), context='manager/_goals_data')
            if not prog:
                continue
            pct = prog.get("pct", 0) or 0
            if prog.get("hit"):
                status = "hit"
            elif not gp:
                status = "preseason"
            elif pct >= expected_pct * 0.9:
                status = "on_track"
            elif pct >= expected_pct * 0.5:
                status = "at_risk"
            else:
                status = "behind"
            goals.append({
                "name": safe_call(lambda: getattr(p, "full_name", "?"), "?", context='manager/_goals_data'),
                "label": prog["label"],
                "current": prog["current"],
                "target": prog["target"],
                "pct": pct,
                "status": status,
            })
        goals.sort(key=lambda g: (g["status"] != "hit", -g["pct"]))
        return goals

    def _build_goals(self, lay):
        head = QHBoxLayout()
        head.addStretch()
        open_btn = QPushButton("Open Season Goals →")
        open_btn.clicked.connect(lambda: self._navigate("season_goals"))
        head.addWidget(open_btn)
        lay.addLayout(head)

        goals = safe_call(self._goals_data, [], context='manager/_build_goals')
        if not goals:
            team = self._user_team()
            from .news_pages import season_stat_line
            from .tactics_boards import _opener
            roster = sorted(
                list(getattr(team, "roster", []) or []),
                key=lambda pl: -(safe_call(
                    lambda: pl.overall_rating(), 0,
                    context='manager/_build_goals') or 0))[:6]
            lay.addWidget(text(
                "Nobody has a goal set for the year. Give your best men a "
                "number to chase." if roster else "No roster loaded."))
            grid = QGridLayout()
            grid.setSpacing(8)
            for i, pl in enumerate(roster):
                grid.addWidget(man_row(pl, season_stat_line(pl)[1], "muted",
                                       _opener(self), 48), i // 2, i % 2)
            lay.addLayout(grid)
            lay.addStretch(1)
            return
        for g in goals[:8]:
            row = QVBoxLayout()
            top = QHBoxLayout()
            name = QLabel(f"{g['name']} — {g['label']}")
            style_text(name, None, 13, 600)
            top.addWidget(name)
            top.addStretch()
            color, txt = _GOAL_STATUS_STYLE.get(
                g["status"], (TOKENS["faint"], g["status"]))
            top.addWidget(_pill(txt, color))
            row.addLayout(top)
            bar_row = QHBoxLayout()
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(int(max(0, min(100, g["pct"]))))
            bar.setTextVisible(False)
            bar.setFixedHeight(8)
            bar_row.addWidget(bar, 1)
            bar_row.addWidget(QLabel(f"{g['current']}/{g['target']}"))
            row.addLayout(bar_row)
            lay.addLayout(row)
        if len(goals) > 8:
            more = QLabel(f"…and {len(goals) - 8} more in Season Goals.")
            style_text(more, "faint", 12)
            lay.addWidget(more)

    # ------------------------------------------------------------------
    # Profile
    # ------------------------------------------------------------------
    def _profile_data(self):
        career = self._career()
        if career is None:
            return None
        gm = self._gm()
        team = self._user_team()
        prof = safe_call(lambda: getattr(career, "profile", None), context='manager/_profile_data')
        gmp = safe_call(lambda: getattr(team, "gm_profile", None), context='manager/_profile_data') if team else None
        board = self._board()
        profile = {}
        if prof is not None:
            profile = {
                "reputation": safe_call(lambda: int(
                    getattr(prof, "reputation", 0) or 0), 0, context='manager/_profile_data'),
                "level": safe_call(lambda: str(getattr(prof, "level", "")), "", context='manager/_profile_data'),
                "career_wins": safe_call(lambda: int(
                    getattr(prof, "career_wins", 0) or 0), 0, context='manager/_profile_data'),
                "career_losses": safe_call(lambda: int(
                    getattr(prof, "career_losses", 0) or 0), 0, context='manager/_profile_data'),
                "career_otl": safe_call(lambda: int(
                    getattr(prof, "career_otl", 0) or 0), 0, context='manager/_profile_data'),
                "titles_won": safe_call(lambda: int(
                    getattr(prof, "titles_won", 0) or 0), 0, context='manager/_profile_data'),
                "playoff_appearances": safe_call(lambda: int(
                    getattr(prof, "playoff_appearances", 0) or 0), 0, context='manager/_profile_data'),
                "seasons_managed": safe_call(lambda: int(
                    getattr(prof, "seasons_managed", 0) or 0), 0, context='manager/_profile_data'),
            }
        bio = []
        if gmp is not None:
            for label, attr in (("Age", "age"), ("Birthplace", "birthplace"),
                                ("Nationality", "nationality"),
                                ("Education", "education_level")):
                v = safe_call(lambda: getattr(gmp, attr, None), context='manager/_profile_data')
                if v:
                    bio.append(f"{label}: {v}")
            if bio:
                bio.append("")
            for label, attr in (("Style", "management_style"),
                                ("Risk tolerance", "risk_tolerance"),
                                ("Loyalty to players", "loyalty_to_players"),
                                ("Media savvy", "media_savvy")):
                v = safe_call(lambda: getattr(gmp, attr, None), context='manager/_profile_data')
                if v:
                    bio.append(f"{label}: {v}")
            if safe_call(lambda: getattr(gmp, "former_player", False), False, context='manager/_profile_data'):
                bio.append("")
                bio.append(
                    f"Former {safe_call(lambda: getattr(gmp, 'playing_position', 'player'), 'player', context='manager/_profile_data')}: "
                    f"{safe_call(lambda: getattr(gmp, 'nhl_games_played', 0), 0, context='manager/_profile_data')} NHL games, "
                    f"{safe_call(lambda: getattr(gmp, 'career_points', 0), 0, context='manager/_profile_data')} career points.")
            if safe_call(lambda: getattr(gmp, "coaching_experience", False),
                     False, context='manager/_profile_data'):
                bio.append(
                    f"{safe_call(lambda: getattr(gmp, 'years_coaching', 0), 0, context='manager/_profile_data')} "
                    f"years coaching experience.")
            if safe_call(lambda: getattr(gmp, "assistant_gm_experience", False),
                     False, context='manager/_profile_data'):
                bio.append(
                    f"{safe_call(lambda: getattr(gmp, 'years_as_assistant', 0), 0, context='manager/_profile_data')} "
                    f"years as an assistant GM.")
        appt = {}
        if team is not None:
            appt["club"] = safe_call(lambda: str(getattr(team, "team_name", "")),
                                 "", context='manager/_profile_data')
        start = safe_call(lambda: getattr(career, "career_start_date", ""),
                      "", context='manager/_profile_data') or ""
        if start:
            appt["since"] = str(start)
        return {"profile": profile, "bio": bio, "appointment": appt,
                "season_record": None if board is None else {
                    "w": safe_call(lambda: int(
                        getattr(board, "season_wins", 0) or 0), 0, context='manager/_profile_data'),
                    "l": safe_call(lambda: int(
                        getattr(board, "season_losses", 0) or 0), 0, context='manager/_profile_data'),
                    "otl": safe_call(lambda: int(
                        getattr(board, "season_otl", 0) or 0), 0, context='manager/_profile_data'),
                }}

    def _build_profile(self, lay):
        d = safe_call(self._profile_data, context='manager/_build_profile')
        if not d:
            lay.addWidget(spice_empty(
                "No GM profile yet",
                "Your reputation, career record, titles and "
                "management style build here once a career starts.",
                accent=team_accent(self.game),
                chips=[("NO CAREER", "warn")]))
            lay.addWidget(make_panel("What gets tracked", [
                ("Reputation", "board + league standing"),
                ("Career record", "W-L-OTL across seasons"),
                ("Titles", "championships won"),
                ("Playoff apps", "postseasons reached"),
                ("Style", "risk, loyalty, media savvy"),
            ], team_accent(self.game)))
            return
        p = d["profile"]
        appt = d["appointment"]
        club_name = appt.get("club") or ""
        if club_name or p:
            since = f" since {appt['since']}" if appt.get("since") else ""
            lay.addWidget(identity_header(
                f"GM of the {club_name}" if club_name else "Your profile",
                (p.get("level") or "General manager") + since,
                team_name=club_name, accent=team_accent(self.game),
                person=not club_name,
                chips=[(f"REPUTATION {p['reputation']}",
                        "gold" if p.get("reputation", 0) >= 75 else
                        "good" if p.get("reputation", 0) >= 55 else
                        "warn") if p else ("", "neutral"),
                       (str(p.get("level") or "").upper(), "violet")
                       if p and p.get("level") else ("", "neutral")]))
        if p:
            rec = (f"{p['career_wins']}-{p['career_losses']}-"
                   f"{p['career_otl']}")
            sr = d["season_record"]
            sr = d["season_record"]
            years = p["seasons_managed"]
            cards = [("Record", rec, "in your career", "info")]
            if years and sr:
                cards.append(("This season",
                              f"{sr['w']}-{sr['l']}-{sr['otl']}", "", "info"))
            cards += [
                ("Seasons", years or "First", "in charge", "violet"),
                ("Playoffs", p["playoff_appearances"] or "None yet",
                 "times reached", "good" if p["playoff_appearances"]
                 else "neutral"),
                ("Stanley Cups", p["titles_won"] or "None yet", "won",
                 "gold" if p["titles_won"] else "neutral")]
            lay.addWidget(kpi_card_grid(
                cards, accent=team_accent(self.game),
                columns=3 if len(cards) > 4 else 2))
        facts = QGridLayout()
        facts.setHorizontalSpacing(16)
        facts.setVerticalSpacing(6)
        at = 0
        for line in d["bio"]:
            if not line:
                continue
            name, _, value = line.partition(": ")
            if not value:
                lay.addWidget(text(line, "muted", 12))
                continue
            cell = QVBoxLayout()
            cell.setSpacing(0)
            cell.addWidget(text(value, "text_strong", 13, 600))
            cell.addWidget(text(name, "muted", 11))
            facts.addLayout(cell, at // 2, at % 2)
            at += 1
        lay.addLayout(facts)
        lay.addStretch(1)

    # ------------------------------------------------------------------
    # Analytics
    # ------------------------------------------------------------------
    def _analytics_data(self):
        team = self._user_team()
        if team is None:
            return {"available": False,
                    "message": "No game attached."}
        # Pass4 lane D: aggregations from the native analytics screen
        # (verbatim ports), not the Tk analytics_hub module -- that
        # import was analytics_hub's sole closure importer and needed
        # a customtkinter stub hack in the native bundle.
        try:
            from native_ui.screens import analytics as ah
        except Exception:
            return {"available": False,
                    "message": "Analytics module unavailable."}
        name = safe_call(lambda: str(getattr(team, "team_name", "")), "", context='manager/_analytics_data')
        games = safe_call(lambda: ah.team_games(team), [], context='manager/_analytics_data') or []
        recent = games[-5:]
        if not recent:
            return {"available": False,
                    "message": "Play a game and the analyst will have "
                               "something to work with."}

        per_game, all_shots, all_entries = [], [], []
        for rec in recent:
            shots = safe_call(lambda: ah.shots_for(rec, name), [], context='manager/_analytics_data') or []
            try:
                home, away = str(rec.get("home", "")), str(rec.get("away",
                                                                   ""))
                opp = away if name == home else home
            except Exception:
                opp = ""
            opp_shots = [s for s in (rec.get("shots") or [])
                         if str(s.get("team", "")) == opp]
            xg = round(sum(float(s.get("xg", 0) or 0) for s in shots), 2)
            gf = sum(1 for s in shots if s.get("outcome") == "goal")
            xga = round(sum(float(s.get("xg", 0) or 0)
                            for s in opp_shots), 2)
            per_game.append({
                "label": safe_call(lambda: ah.game_label(rec, name), "game", context='manager/_analytics_data'),
                "xg_for": xg, "goals_for": gf, "xg_against": xga,
                "shots": len(shots),
            })
            all_shots.extend(shots)
            all_entries.extend(
                safe_call(lambda: ah.entries_for(rec, name), [], context='manager/_analytics_data') or [])

        xg_for = round(sum(g["xg_for"] for g in per_game), 2)
        goals_for = sum(g["goals_for"] for g in per_game)
        xg_against = round(sum(g["xg_against"] for g in per_game), 2)
        n_shots = sum(g["shots"] for g in per_game)
        diff = round(goals_for - xg_for, 2)
        hd = sum(1 for s in all_shots
                 if float(s.get("xg", 0) or 0) >= 0.12)
        eb = safe_call(lambda: ah.entry_breakdown(all_entries),
                   {"controlled": 0, "total": 0,
                    "controlled_pct": 0.0}, context='manager/_analytics_data') or {}
        shooters = safe_call(lambda: ah.player_xg_rows(all_shots), [], context='manager/_analytics_data') or []
        mpts = []
        try:
            mpts = ah.momentum_points(recent[-1], name) or []
        except Exception:
            pass
        mom = None
        if mpts:
            vals = [p.get("value", 0) for p in mpts]
            mom = {"shifts": len(mpts), "swing": max(vals) - min(vals),
                   "latest": vals[-1]}
        return {
            "available": True, "team": name, "window": len(recent),
            "xg_for": xg_for, "goals_for": goals_for,
            "xg_against": xg_against, "shots": n_shots, "diff": diff,
            "avg_chance_quality": (round(xg_for / n_shots, 3)
                                   if n_shots else 0.0),
            "high_danger_share": (round(hd / n_shots, 3)
                                  if n_shots else 0.0),
            "high_danger_count": hd,
            "controlled_entries_pct": eb.get("controlled_pct", 0.0),
            "entries_total": eb.get("total", 0),
            "hot_shooter": shooters[0] if shooters else None,
            "momentum": mom,
        }

    def _build_analytics(self, lay):
        d = safe_call(self._analytics_data,
                  {"available": False, "message": "Unavailable."}, context='manager/_build_analytics')
        if not d.get("available"):
            team = self._user_team()
            lay.addWidget(spice_empty(
                "No games on the analyst's desk yet",
                d.get("message", "Unavailable.")
                + " xG, chance quality, entries and momentum "
                  "appear here after your first games. Until then, "
                  "the roster's on-paper facets:",
                accent=team_accent(self.game),
                team_name=str(getattr(team, "team_name", "") or ""),
                chips=[("PRESEASON", "neutral"),
                       ("LAST 5 GAMES WINDOW", "info")]))
            facets = self._team_facet_avgs(team) if team else None
            if facets:
                lay.addWidget(spice_bar_panel(
                    "Roster facets",
                    [(_FACET_LABELS.get(k, k.title()), v, 100,
                      f"{v:.1f}") for k, v in facets.items()],
                    accent=team_accent(self.game),
                    team_name=str(getattr(team, "team_name", "")
                                  or ""),
                    note="Attribute averages, not results — the "
                         "analyst replaces this with xG once "
                         "games are played."))
            opp, _gd = self._next_opponent()
            if opp is not None:
                lay.addWidget(make_panel("First test", [
                    ("Next opponent",
                     str(getattr(opp, "team_name", "?"))),
                    ("Date", str(_gd)[:10]),
                    ("Scout report", "Opposition panel below"),
                ], team_accent(self.game)))
            return
        lay.addWidget(text(f"Your last {d['window']} games", "muted", 12))
        for name, ours, theirs, note in (
                ("Chances made, in goals", d["xg_for"], d["xg_against"],
                 f"They made {d['xg_against']:.1f}"),
                ("Goals scored", d["goals_for"], d["xg_for"],
                 f"{abs(d['diff']):.0f} "
                 f"{'more' if d['diff'] >= 0 else 'fewer'} than the chances "
                 "were worth"),
                ("Shots from close in", d["high_danger_share"] * 100, 30,
                 f"{d['high_danger_count']} of {d['shots']} shots")):
            row = QHBoxLayout()
            left = QVBoxLayout()
            left.setSpacing(0)
            left.addWidget(text(name, "text_strong", 13, 600))
            left.addWidget(text(note, "muted", 12))
            row.addLayout(left, 1)
            pct = name.startswith("Shots")
            big = QLabel(f"{ours:.0f}%" if pct else f"{ours:g}"
                         if isinstance(ours, int) else f"{ours:.1f}")
            style_text(big, "good" if ours >= theirs else "warn2", 22, 800)
            row.addWidget(big)
            lay.addLayout(row)
            lay.addWidget(bar(min(1, ours / 100 if pct else
                                  ours / (ours + theirs or 1)),
                              "good" if ours >= theirs else "warn2"))
        hs = d.get("hot_shooter")
        man = next((p for p in getattr(self._user_team(), "roster", []) or []
                    if p.full_name == (hs or {}).get("shooter")), None)
        if man is not None:
            from .tactics_boards import _opener
            lay.addWidget(man_row(man, "Your most dangerous man lately",
                                  "good", _opener(self), 48))
        lay.addStretch(1)

    # ------------------------------------------------------------------
    # GM relationships summary
    # ------------------------------------------------------------------
    def _relationships_data(self):
        try:
            import reputation_system as rs
        except Exception:
            return {"available": False}
        gm = self._gm()
        team = self._user_team()
        league = self._league()
        if team is None or league is None:
            return {"available": False}
        teams = safe_call(lambda: list(getattr(league, "teams", []) or []),
                      [], context='manager/_relationships_data') or []
        from .standings import _is_nhl_team  # NHL only, not AHL shells
        teams = [t for t in teams if _is_nhl_team(t)]
        uid = safe_call(lambda: getattr(team, "id", None), context='manager/_relationships_data')
        rows = []
        for t in teams:
            try:
                tid = safe_call(lambda: getattr(t, "id", None), context='manager/_relationships_data')
                if t is team or (uid is not None and tid == uid):
                    continue
                if getattr(t, "team_name", None) == getattr(
                        team, "team_name", None):
                    continue
                stature = safe_call(lambda: int(rs.gm_stature(t)), 50, context='manager/_relationships_data')
                respect = safe_call(lambda: int(
                    rs.gm_gm_respect(league, team, t)), 50, context='manager/_relationships_data')
                heat = safe_call(lambda: int(
                    rs.gm_gm_heat(league, team, t)), 0, context='manager/_relationships_data')
                tier = safe_call(lambda: str(
                    rs.respect_tier_label(respect)), "wary", context='manager/_relationships_data')
                trend = safe_call(lambda: str(
                    rs.respect_trend(league, team, t)), "steady", context='manager/_relationships_data')
                staff = safe_call(lambda: rs._team_gm_staff(t), context='manager/_relationships_data')
                gm_name = (safe_call(lambda: getattr(staff, "full_name", None), context='manager/_relationships_data')
                           or safe_call(lambda: getattr(staff, "name", None), context='manager/_relationships_data')
                           or f"{safe_call(lambda: getattr(t, 'team_name', 'Unknown'), 'Unknown', context='manager/_relationships_data')} GM")
                rows.append({
                    "team": safe_call(lambda: str(
                        getattr(t, "team_name", "Unknown")), "Unknown", context='manager/_relationships_data'),
                    "team_key": "" if tid is None else str(tid),
                    "gm": str(gm_name),
                    "stature": stature,
                    "respect": respect,
                    "tier": tier,
                    "heat": heat,
                    "trend": trend,
                    "arrow": _TREND_ARROW.get(trend, "→"),
                })
            except Exception:
                continue
        rows.sort(key=lambda r: -r["respect"])
        own = {
            "stature": safe_call(lambda: int(rs.gm_stature(team)), 50, context='manager/_relationships_data'),
            "team": safe_call(lambda: str(getattr(team, "team_name", "")), "", context='manager/_relationships_data'),
        }
        return {"available": True, "own": own, "rows": rows}

    def _build_relationships(self, lay):
        head = QHBoxLayout()
        self._own_stature = QLabel("")
        head.addWidget(self._own_stature)
        head.addStretch()
        open_btn = QPushButton("Open GM Relationships →")
        open_btn.clicked.connect(lambda: self._navigate("gm_relationships"))
        head.addWidget(open_btn)
        lay.addLayout(head)

        d = safe_call(self._relationships_data, {"available": False}, context='manager/_build_relationships')
        if not d.get("available"):
            lay.addWidget(QLabel("Relationship data unavailable."))
            return
        self._own_stature.setText(
            f"Your standing among GMs: {d['own']['stature']} out of 100")
        self._rels_rows = d["rows"]

        cols = ["GM", "Team", "How you get on", "Respect", "Bad blood"]
        t = QTableWidget()
        t.setColumnCount(len(cols))
        t.setHorizontalHeaderLabels(cols)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        t.setSelectionBehavior(QTableWidget.SelectRows)
        t.setSelectionMode(QTableWidget.SingleSelection)
        t.setSortingEnabled(False)
        t.setRowCount(len(self._rels_rows))
        apply_table_spice(t)
        from .spice import team_disc_icon as _team_icon
        from native_ui.skin import QColor as _QColor
        _tier_col = {"warm": TOKENS["good"], "cordial": TOKENS["good_light"],
                     "wary": TOKENS["warn2"], "cold": TOKENS["danger"]}
        for r, row in enumerate(self._rels_rows):
            _team_item = QTableWidgetItem(row["team"])
            _ic = _team_icon(row["team"], 24)
            if _ic is not None:
                _team_item.setIcon(_ic)
            t.setItem(r, 0, QTableWidgetItem(row["gm"]))
            t.setItem(r, 1, _team_item)
            t.setItem(r, 2, QTableWidgetItem(
                f"{row['tier'].title()} {row['arrow']}"))
            t.setItem(r, 3, _NumericItem(str(row["respect"]),
                                         row["respect"]))
            t.setItem(r, 4, _NumericItem(
                str(row["heat"]) if row["heat"] else "None", row["heat"]))
            t.item(r, 2).setForeground(_QColor(
                _tier_col.get(row["tier"], TOKENS["muted"])))
            t.item(r, 3).setForeground(_QColor(
                TOKENS["good"] if row["respect"] >= 50 else
                TOKENS["danger"] if row["respect"] <= -25
                else TOKENS["text_soft"]))
            t.item(r, 4).setForeground(_QColor(
                TOKENS["danger"] if row["heat"] >= 60
                else TOKENS["text_soft"]))
            for c in range(len(cols)):
                t.item(r, c).setData(Qt.UserRole + 1, row)
        apply_table_layout(t, [190, 190, 120, 80, 90])
        t.setSortingEnabled(True)   # client-side sortable headers
        t.sortByColumn(3, Qt.DescendingOrder)
        t.setMaximumHeight(240)
        t.itemSelectionChanged.connect(self._on_rel_selected)
        self._rels_table = t
        lay.addWidget(t)

        self._rel_detail = QLabel("Pick a GM to see more.")
        self._rel_detail.setWordWrap(True)
        style_text(self._rel_detail, "muted", 12)
        lay.addWidget(self._rel_detail)
        self._rel_detail_host = QWidget()
        self._rel_detail_lay = QVBoxLayout(self._rel_detail_host)
        self._rel_detail_lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._rel_detail_host)

    def _on_rel_selected(self):
        t = self._rels_table
        if t is None:
            return
        items = t.selectedItems()
        if not items:
            return
        row = items[0].data(Qt.UserRole + 1)
        if not row:
            return
        detail = self._rel_detail_data(row)
        if detail:
            try:
                clear_layout(self._rel_detail_lay)
                self._rel_detail_lay.addWidget(identity_header(
                    detail["gm"], detail["team"],
                    team_name=detail["team"],
                    accent=team_accent(self.game), person=True,
                    chips=[(detail["tier"].upper(),
                            "good" if detail["tier"] in ("warm", "cordial")
                            else "warn" if detail["tier"] == "wary"
                            else "bad"),
                           (f"{detail['trend'].upper()} "
                            f"{_TREND_ARROW.get(detail['trend'], '')}",
                            "info")]))
                self._rel_detail_lay.addWidget(spice_bar_panel(
                    "Relationship", [
                        {"label": "Respect",
                         "value": detail["respect"] + 100, "max": 200,
                         "right": f"{detail['respect']:+d}",
                         "pill": detail["tier"].upper(),
                         "pill_kind": ("good" if detail["respect"] >= 50
                                       else "bad"
                                       if detail["respect"] <= -25
                                       else "warn")},
                        {"label": "Heat", "value": detail["heat"],
                         "max": 100, "right": str(detail["heat"]),
                         "pill": ("HOT" if detail["heat"] >= 60 else
                                  "CALM" if detail["heat"] <= 20
                                  else "WARM"),
                         "pill_kind": ("bad" if detail["heat"] >= 60
                                       else "good"
                                       if detail["heat"] <= 20
                                       else "warn")},
                        {"label": "Stature", "value": detail["stature"],
                         "max": 100, "right": str(detail["stature"]),
                         "pill_kind": "gold"}],
                    team_accent(self.game), team_name=detail["team"]))
            except Exception:
                pass
            self._rel_detail.setText(
                f"{detail['gm']} ({detail['team']}): stature "
                f"{detail['stature']}, respect {detail['respect']} "
                f"({detail['tier']}), heat {detail['heat']}, trend "
                f"{detail['trend']}"
                + (f", baseline {detail['respect_baseline']:.0f}"
                   if detail.get("respect_baseline") is not None else "")
                + ".")

    def _rel_detail_data(self, row):
        try:
            import reputation_system as rs
        except Exception:
            return None
        gm = self._gm()
        team = self._user_team()
        league = self._league()
        if team is None or league is None:
            return None
        key = (row.get("team_key") or row.get("team") or "").strip().lower()
        target = None
        for t in (safe_call(lambda: list(getattr(league, "teams", []) or []),
                        [], context='manager/_rel_detail_data') or []):
            tn = safe_call(lambda: str(getattr(t, "team_name", "")).strip().lower(),
                       "", context='manager/_rel_detail_data')
            tid = safe_call(lambda: str(getattr(t, "id", "")), "", context='manager/_rel_detail_data')
            if tn == key or tid == key:
                target = t
                break
        if target is None:
            return None
        stature = safe_call(lambda: int(rs.gm_stature(target)), 50, context='manager/_rel_detail_data')
        respect = safe_call(lambda: int(rs.gm_gm_respect(league, team, target)),
                        50, context='manager/_rel_detail_data')
        heat = safe_call(lambda: int(rs.gm_gm_heat(league, team, target)), 0, context='manager/_rel_detail_data')
        tier = safe_call(lambda: str(rs.respect_tier_label(respect)), "wary", context='manager/_rel_detail_data')
        trend = safe_call(lambda: str(rs.respect_trend(league, team, target)),
                      "steady", context='manager/_rel_detail_data')
        baseline = safe_call(lambda: float(rs.respect_baseline_for(target)),
                         None, context='manager/_rel_detail_data')
        staff = safe_call(lambda: rs._team_gm_staff(target), context='manager/_rel_detail_data')
        gm_name = (safe_call(lambda: getattr(staff, "full_name", None), context='manager/_rel_detail_data')
                   or safe_call(lambda: getattr(staff, "name", None), context='manager/_rel_detail_data')
                   or f"{safe_call(lambda: getattr(target, 'team_name', 'Unknown'), 'Unknown', context='manager/_rel_detail_data')} GM")
        return {
            "team": safe_call(lambda: str(
                getattr(target, "team_name", "Unknown")), "Unknown", context='manager/_rel_detail_data'),
            "gm": str(gm_name),
            "stature": stature, "respect": respect, "tier": tier,
            "heat": heat, "trend": trend, "respect_baseline": baseline,
        }

    # ------------------------------------------------------------------
    # Press (interactive press-conference focus card + history)
    # ------------------------------------------------------------------
    _PRESSER_FOCI = (
        ("upcoming_game", "Upcoming game"),
        ("player_performance", "Player performance"),
        ("trade_rumors", "Trade rumors"),
    )

    _PRESSER_JOURNALISTS = (
        "Sarah Chen (Hockey Night)",
        "Mike Ross (The Athletic)",
        "Dave Tremblay (TSN)",
        "Lisa Park (Sportsnet)",
    )

    def _build_press(self, lay):
        self._render_presser_card(lay)
        sep = QLabel("Recent press conferences:")
        style_text(sep, "muted", 12, 700, extra="margin-top: 8px;")
        lay.addWidget(sep)
        self._build_press_history(lay)

    def _render_presser_card(self, lay):
        """Interactive focus card: pick a focus, answer questions."""
        st = self._presser
        if not st and self._presser_held_today():
            done_lbl = QLabel("You've called the press in this week. They "
                              "will come again a week after the last one.")
            done_lbl.setWordWrap(True)
            style_text(done_lbl, "muted", 13)
            lay.addWidget(done_lbl)
            return
        if not st:
            intro = QLabel("Hold a press conference and face the media. "
                           "Pick a focus:")
            intro.setWordWrap(True)
            style_text(intro, None, 13)
            lay.addWidget(intro)
            row = QHBoxLayout()
            for key, label in self._PRESSER_FOCI:
                b = QPushButton(label)
                b.clicked.connect(
                    lambda _=False, k=key: self._start_presser(k))
                row.addWidget(b)
            row.addStretch()
            lay.addLayout(row)
            return
        focus_lbl = QLabel(f"Focus: {st.get('focus_label', '')}")
        style_text(focus_lbl, "muted", 12, 700)
        lay.addWidget(focus_lbl)
        if st.get("done"):
            s = QLabel(st.get("summary") or "Press conference complete.")
            s.setWordWrap(True)
            style_text(s, None, 13)
            lay.addWidget(s)
            again = QPushButton("Hold another press conference")
            again.clicked.connect(self._reset_presser)
            lay.addWidget(again)
            return
        for rec in st.get("answers") or []:
            q, a = rec.get("question", {}), rec.get("answer", {})
            ql = QLabel(f"Q: {q.get('question', '')}")
            ql.setWordWrap(True)
            style_text(ql, "muted", 12)
            al = QLabel(f"A: {a.get('label', '')}")
            al.setWordWrap(True)
            style_text(al, None, 13)
            lay.addWidget(ql)
            lay.addWidget(al)
            reaction = a.get("reaction", "")
            if reaction:
                rl = QLabel(reaction)
                rl.setWordWrap(True)
                style_text(rl, "good_light", 12)
                lay.addWidget(rl)
        questions = st.get("questions") or []
        idx = st.get("index", 0)
        if idx < len(questions):
            q = questions[idx]
            prog = QLabel(f"Question {idx + 1} of {len(questions)} — "
                          f"{q.get('journalist', 'Press')}")
            style_text(prog, "muted", 12, 700)
            lay.addWidget(prog)
            qt = QLabel(q.get("question", ""))
            qt.setWordWrap(True)
            style_text(qt, None, 14, 700)
            lay.addWidget(qt)
            for ans in q.get("answers") or []:
                b = QPushButton(str(ans.get("label", "")))
                style_text(b, None, None, None, extra="text-align: left; padding: 8px 12px;")
                b.clicked.connect(
                    lambda _=False, _q=q, _a=ans:
                    self._answer_presser_question(_q, _a))
                lay.addWidget(b)
            wrap = QPushButton("Wrap up (no more questions)")
            wrap.clicked.connect(self._finish_presser)
            lay.addWidget(wrap)

    def _build_press_history(self, lay):
        career = self._career()
        hist = safe_call(lambda: list(getattr(career, "press_history", [])
                                  or []), [], context='manager/_build_press_history') or []
        entries = list(reversed(hist[-20:]))
        if not entries:
            lay.addWidget(text(
                "None yet. What a presser moves: the mood of your men, the "
                "board's trust and the fans. The same answer twice counts "
                "for less.", "muted", 12))
            return
        for e in entries[:10]:
            date = str(e.get("date", ""))
            etype = str(e.get("type", ""))
            summary = str(e.get("summary", ""))
            row = QVBoxLayout()
            head = QLabel(f"{date} — {etype}")
            style_text(head, "muted", 12, 700)
            body = QLabel(summary)
            body.setWordWrap(True)
            style_text(body, None, 13)
            row.addWidget(head)
            row.addWidget(body)
            lay.addLayout(row)
        if len(entries) > 10:
            lay.addWidget(QLabel(f"…and {len(entries) - 10} more."))

    # ------------------------------------------------------------------
    # Press conference flow
    # ------------------------------------------------------------------
    def _presser_form_word(self):
        """Recent-form word, mirroring mainline _career_form_word."""
        board = self._board()
        w = safe_call(lambda: int(getattr(board, "season_wins", 0) or 0), 0, context='manager/_presser_form_word')
        l = safe_call(lambda: int(getattr(board, "season_losses", 0) or 0), 0, context='manager/_presser_form_word')
        otl = safe_call(lambda: int(getattr(board, "season_otl", 0) or 0), 0, context='manager/_presser_form_word')
        games = w + l + otl
        if games < 3:
            return "mixed"
        pct = (w * 2 + otl) / (games * 2)
        if pct >= 0.65:
            return "excellent"
        if pct >= 0.5:
            return "decent"
        return "poor"

    def _presser_questions(self, focus):
        """Build the question list for a presser focus. Never raises."""
        try:
            if focus == "upcoming_game":
                return self._presser_game_questions()
            if focus == "player_performance":
                return self._presser_player_questions()
            if focus == "trade_rumors":
                return self._presser_rumor_questions()
        except Exception:
            pass
        return []

    def _presser_game_questions(self):
        """Upcoming-game focus: mainline pre-match question bank."""
        import manager_career as mc
        team = self._user_team()
        opp, _gdate = self._next_opponent()
        if team is None or opp is None:
            return []
        standings = safe_call(
            lambda: getattr(self._league(), "standings", None), {}, context='manager/_presser_game_questions') or {}
        report = safe_call(
            lambda: mc.generate_opposition_report(opp, standings), {}, context='manager/_presser_game_questions') or {}
        ctx = {
            "form_word": self._presser_form_word(),
            "opp": report.get("team") or getattr(opp, "team_name", "them"),
            "opp_word": str(report.get("danger_level", "dangerous")).lower(),
        }
        # League-memory callback (beta7 integration): the prematch
        # presser only asks its memory question when ctx carries a
        # line; postmatch already supplied one, prematch never did.
        try:
            import revolutionary_systems as _rev_pre
            _lg = self._league()
            _cb = _rev_pre.memory_callback_lines(
                _lg, team, opp,
                season=getattr(_lg, "season_year", None),
                audience="media", limit=1)
            if _cb:
                ctx["memory_callback"] = _cb[0]
        except Exception:
            pass
        return safe_call(
            lambda: mc.build_prematch_presser(team, opp, ctx), [], context='manager/_presser_game_questions') or []

    def _presser_player_questions(self):
        """Player-performance focus: questions built from real roster stats."""
        team = self._user_team()
        roster = [p for p in (safe_call(
            lambda: list(getattr(team, "roster", []) or []), [], context='manager/_presser_player_questions') or [])
            if not _is_goalie(p)]
        if not roster:
            return []

        def _nm(p):
            return (f"{getattr(p, 'first_name', '?')} "
                    f"{getattr(p, 'last_name', '?')}").strip()

        def _pts(p):
            return float(getattr(p, "points", 0) or 0)

        sk = sorted(roster, key=_pts, reverse=True)
        star, slump = sk[0], sk[-1]
        star_nm, slump_nm = _nm(star), _nm(slump)
        star_pts, slump_pts = int(_pts(star)), int(_pts(slump))
        star_gp = int(safe_call(lambda: getattr(star, "games_played", 0), 0, context='manager/_presser_player_questions') or 0)
        journalists = self._PRESSER_JOURNALISTS
        return [
            {
                "id": "star_form",
                "journalist": journalists[0],
                "question": (f"{star_nm} has {star_pts} points"
                             f"{f' in {star_gp} games' if star_gp else ''} "
                             f"— is he your MVP so far?"),
                "answers": [
                    {"label": "Praise him: 'He's been our best player'",
                     "tone": "confident", "morale_effect": 1,
                     "board_effect": 0, "fan_effect": 2,
                     "reaction": (f"{star_nm} hears the praise — the room "
                                  "lifts. The fans love a coach who backs "
                                  "his stars.")},
                    {"label": "Share credit: 'It's a team game'",
                     "tone": "calm", "morale_effect": 0,
                     "board_effect": 1, "fan_effect": 0,
                     "reaction": ("Measured. The board likes the no-ego "
                                  "message.")},
                    {"label": "Demand more: 'I need more from everyone'",
                     "tone": "honest", "morale_effect": -1,
                     "board_effect": 0, "fan_effect": -1,
                     "reaction": ("Blunt. The dressing room didn't enjoy "
                                  "that, and the fans grumble.")},
                ],
            },
            {
                "id": "slump",
                "journalist": journalists[1],
                "question": (f"{slump_nm} has {slump_pts} points and looks "
                             f"lost out there. Are you worried?"),
                "answers": [
                    {"label": "Back him: 'He's working through it'",
                     "tone": "supportive", "morale_effect": 1,
                     "board_effect": 0, "fan_effect": 1,
                     "reaction": (f"{slump_nm} hears his coach went to bat "
                                  "for him — the room tightens.")},
                    {"label": "Steady: 'He knows the standard'",
                     "tone": "calm", "morale_effect": 0,
                     "board_effect": 0, "fan_effect": 0,
                     "reaction": "A shrug. Nobody learned anything."},
                    {"label": "Tough love: 'If he doesn't produce, he sits'",
                     "tone": "tough", "morale_effect": -1,
                     "board_effect": 1, "fan_effect": -1,
                     "reaction": ("The board likes the accountability. The "
                                  "room went quiet.")},
                ],
            },
        ]

    def _presser_rumor_questions(self):
        """Trade-rumor focus: questions built from real roster names."""
        team = self._user_team()
        roster = [p for p in (safe_call(
            lambda: list(getattr(team, "roster", []) or []), [], context='manager/_presser_rumor_questions') or [])
            if not _is_goalie(p)]
        if not roster:
            return []

        def _nm(p):
            return (f"{getattr(p, 'first_name', '?')} "
                    f"{getattr(p, 'last_name', '?')}").strip()

        def _age(p):
            return int(safe_call(lambda: getattr(p, "age", 99), 99, context='manager/_age') or 99)

        young = min(roster, key=_age)
        young_nm, young_age = _nm(young), _age(young)
        journalists = self._PRESSER_JOURNALISTS
        return [
            {
                "id": "rumor_player",
                "journalist": journalists[2],
                "question": (f"{young_nm} ({young_age}) is all over the "
                             f"rumor mill this week. Is he going anywhere?"),
                "answers": [
                    {"label": "Shut it down: 'He's part of the future'",
                     "tone": "confident", "morale_effect": 1,
                     "board_effect": 0, "fan_effect": 2,
                     "reaction": (f"{young_nm} hears he's wanted — the room "
                                  "loves it, and so do the fans.")},
                    {"label": "Open for business: 'We listen to every call'",
                     "tone": "honest", "morale_effect": -1,
                     "board_effect": 1, "fan_effect": 0,
                     "reaction": ("The board likes a GM maximizing assets. "
                                  "The room reads the writing on the wall.")},
                    {"label": "No comment on rumors",
                     "tone": "evasive", "morale_effect": 0,
                     "board_effect": 0, "fan_effect": -1,
                     "reaction": ("Terse. The rumor mill spins faster, and "
                                  "the fans grumble.")},
                ],
            },
            {
                "id": "deadline_add",
                "journalist": journalists[3],
                "question": "Are you looking to add before the deadline?",
                "answers": [
                    {"label": "Aggressive: 'If the right deal is there, "
                              "we strike'",
                     "tone": "confident", "morale_effect": 0,
                     "board_effect": 1, "fan_effect": 1,
                     "reaction": ("Ambition plays well in the boardroom and "
                                  "the stands.")},
                    {"label": "Loyal: 'I believe in this group'",
                     "tone": "calm", "morale_effect": 1,
                     "board_effect": 0, "fan_effect": 0,
                     "reaction": ("The room appreciates the vote of "
                                  "confidence.")},
                    {"label": "Noncommittal: 'We're always looking'",
                     "tone": "evasive", "morale_effect": 0,
                     "board_effect": 0, "fan_effect": 0,
                     "reaction": "GM-speak. Nobody learned anything."},
                ],
            },
        ]

    def _presser_held_today(self):
        """One Manager-screen presser a week. One a day was enough to
        hold the room, the fans and the board near 100. press_history is
        persisted in the save, so the guard survives reload.  (The
        card was repeatable -- "Hold another" farmed +5 roster
        morale per question, uncapped.)"""
        career = self._career()
        hist = safe_call(
            lambda: list(getattr(career, "press_history", []) or []),
            [], context='manager/_presser_held_today') or []
        gm = self._gm()
        cd = (safe_call(lambda: getattr(gm, "current_date", None),
                        context='manager/_presser_held_today')
              or safe_call(lambda: getattr(self.game, "current_date",
                                           None),
                           context='manager/_presser_held_today'))
        iso = cd.isoformat() if cd is not None and hasattr(
            cd, "isoformat") else ""
        if not iso:
            return False
        from datetime import timedelta
        since = (cd - timedelta(days=6)).isoformat()
        return any(since <= str(e.get("date", "")) <= iso
                   and str(e.get("type", "")).startswith("presser (")
                   for e in hist if isinstance(e, dict))

    def _start_presser(self, focus):
        """Open a presser on a focus: pick questions, show the card."""
        if self._presser_held_today():
            self._presser = None
            self.refresh()
            return
        label = dict(self._PRESSER_FOCI).get(focus, focus)
        questions = self._presser_questions(focus)
        if not questions:
            self._presser = {
                "focus": focus, "focus_label": label, "questions": [],
                "index": 0, "answers": [], "done": True,
                "summary": (f"No questions from the press on '{label}' "
                            f"today — nothing to answer."),
            }
        else:
            self._presser = {
                "focus": focus, "focus_label": label,
                "questions": questions, "index": 0, "answers": [],
                "done": False, "summary": "", "morale_applied": 0,
            }
        self.refresh()

    def _reset_presser(self):
        self._presser = None
        self.refresh()

    def _answer_presser_question(self, q, ans):
        """Record one answer; its effects apply immediately (mainline
        applies each answer as given); advance or finish the presser."""
        st = self._presser
        if not st or st.get("done"):
            return
        label = st.get("focus_label") or st.get("focus") or "presser"
        st["answers"].append({
            "question": q, "answer": ans,
            "reaction": ans.get("reaction", "") if isinstance(ans, dict)
            else "",
        })
        st["index"] = st.get("index", 0) + 1
        st["morale_applied"] = st.get("morale_applied", 0) + \
            self._apply_press_answers(
                [ans], label, record=False,
                morale_used=st.get("morale_applied", 0))
        if st["index"] >= len(st.get("questions") or []):
            self._finish_presser()
        else:
            self.refresh()

    def _finish_presser(self):
        """Record the presser in history and close it (effects were
        already applied answer-by-answer)."""
        st = self._presser
        if not st:
            return
        answers = [rec.get("answer") for rec in (st.get("answers") or [])
                   if isinstance(rec.get("answer"), dict)]
        label = st.get("focus_label") or st.get("focus") or "presser"
        if answers:
            summary = self._presser_summary(answers, label)
            self._record_presser_history(label, summary)
        else:
            # Nothing answered: no history entry, so wrapping up
            # early doesn't burn the day's one presser.
            summary = "No questions answered — the presser ended quietly."
        st["done"] = True
        st["summary"] = summary
        self.refresh()

    def _presser_summary(self, answers, kind):
        """Combined summary line for a finished presser."""
        total_fan = sum(int(a.get("fan_effect", 0) or 0) for a in answers)
        summary = (f"{kind}: "
                   + "; ".join(str(a.get("label", "")) for a in answers))
        if total_fan:
            summary += (f" [fans {'loved' if total_fan > 0 else 'hated'} "
                        f"it: {total_fan:+d}]")
        return summary

    def _record_presser_history(self, kind, summary):
        career = self._career()
        hist = safe_call(lambda: getattr(career, "press_history", None), context='manager/_record_presser_history')
        if not isinstance(hist, list):
            return
        gm = self._gm()
        cd = (safe_call(lambda: getattr(gm, "current_date", None), context='manager/_record_presser_history')
              or safe_call(lambda: getattr(self.game, "current_date", None), context='manager/_record_presser_history'))
        iso = cd.isoformat() if cd is not None and hasattr(
            cd, "isoformat") else ""
        try:
            hist.append({"date": iso, "type": f"presser ({kind})",
                         "summary": summary})
        except Exception:
            pass

    def _apply_press_answers(self, answers, kind, record=True,
                             morale_used=0):
        """Apply press-conference answer effects.

        Mirrors mainline ``_career_apply_press_answers``: roster morale,
        board confidence, fan sentiment, and (unless record=False) a
        press_history entry. Returns the morale delta applied; the
        whole presser caps at +-3 total (``morale_used`` carries the
        signed amount earlier questions already applied).
        """
        if not answers:
            return 0
        team = self._user_team()
        gm = self._gm()
        from mp_routes import _mp_route
        if _mp_route(gm, "press_conference",
                     {"answers": list(answers), "kind": str(kind)}):
            return 0        # the host moves the room
        cd = (safe_call(lambda: getattr(gm, "current_date", None), context='manager/_apply_press_answers')
              or safe_call(lambda: getattr(self.game, "current_date", None), context='manager/_apply_press_answers'))
        iso = cd.isoformat() if cd is not None and hasattr(
            cd, "isoformat") else ""
        total_morale = sum(int(a.get("morale_effect", 0) or 0)
                           for a in answers)
        total_board = sum(int(a.get("board_effect", 0) or 0)
                          for a in answers)
        total_fan = sum(int(a.get("fan_effect", 0) or 0) for a in answers)
        _used = max(-3, min(3, morale_used or 0))
        _delta = max(-3, min(3, _used + max(
            -3, min(3, total_morale)))) - _used
        if team is not None:
            from reputation_system import press_lift
            _delta = press_lift(team, _delta)
        if _delta and team is not None:
            for p in (getattr(team, "roster", []) or []):
                try:
                    m = float(getattr(p, "morale", 70) or 70)
                    p.morale = max(1.0, min(100.0, m + _delta))
                except Exception:
                    pass
        if total_board:
            board = self._board()
            if board is not None:
                safe_call(lambda: board.apply_press_board_effect(
                    total_board, iso), context='manager/_apply_press_answers')
        if total_fan and team is not None:
            try:
                from fan_sentiment import nudge_fan_sentiment
                safe_call(lambda: nudge_fan_sentiment(
                    team, total_fan * 2.5,
                    reason=f"presser ({kind}): {total_fan:+d}",
                    current_date=cd), context='manager/_apply_press_answers')
            except Exception:
                pass
        summary = self._presser_summary(answers, kind)
        if record:
            self._record_presser_history(kind, summary)
        return _delta if team is not None else 0

    # ------------------------------------------------------------------
    # Opposition report (scouting)
    # ------------------------------------------------------------------
    def _next_opponent(self):
        """(opponent_team, game_date) for the next unplayed user-team game.

        Returns (None, None) when there is no upcoming game.
        """
        team = self._user_team()
        league = self._league()
        if team is None or league is None:
            return None, None
        try:
            from .schedule import (_schedule_entries, _game_played_state,
                                   _results_by_date, _date_key)
        except Exception:
            return None, None
        gm = self._gm()
        today = (safe_call(lambda: getattr(gm, "current_date", None), context='manager/_next_opponent')
                 or safe_call(lambda: getattr(self.game, "current_date", None), context='manager/_next_opponent'))
        today_k = safe_call(lambda: _date_key(today), context='manager/_next_opponent')
        by_date = safe_call(lambda: _results_by_date(self.game), {}, context='manager/_next_opponent') or {}
        my_name = safe_call(lambda: str(getattr(team, "team_name", "")), "", context='manager/_next_opponent') \
            or ""

        def _is_mine(x):
            return x is team or str(getattr(x, "team_name", x) or "") \
                == my_name

        def _resolve(x):
            """Team object for a schedule entry side (object or name)."""
            if getattr(x, "team_name", None) is not None:
                return x
            want = str(x or "")
            for t in (safe_call(lambda: list(getattr(league, "teams", [])
                                         or []), [], context='manager/_resolve') or []):
                if str(getattr(t, "team_name", "") or "") == want:
                    return t
            return None

        cands = []
        for entry in (safe_call(lambda: list(_schedule_entries(self.game)), [], context='manager/_next_opponent')
                      or []):
            try:
                home, away = (entry.get("home_team"),
                              entry.get("away_team"))
                if not (_is_mine(home) or _is_mine(away)):
                    continue
                played = safe_call(lambda: _game_played_state(
                    entry, self.game, by_date)[0], True, context='manager/_next_opponent')
                if played:
                    continue
                dk = safe_call(lambda: _date_key(entry.get("date")), context='manager/_next_opponent')
                if dk is None:
                    continue
                if today_k is not None and dk < today_k:
                    continue
                opp = _resolve(away if _is_mine(home) else home)
                if opp is None:
                    continue
                cands.append((dk, opp, entry.get("date")))
            except Exception:
                continue
        if not cands:
            return None, None
        cands.sort(key=lambda c: c[0])
        return cands[0][1], cands[0][2]

    def _team_facet_avgs(self, team):
        """Average shooting/defense/physicality/skating/goaltending."""
        roster = [p for p in (safe_call(
            lambda: list(getattr(team, "roster", []) or []), [], context='manager/_team_facet_avgs') or [])
            if not getattr(p, "is_injured", False)]
        if not roster:
            return None

        # What our scouts believe; our own players are read exactly.
        from scouting_profiles import displayed_attribute
        mine = self._user_team()

        def _read(p, attr):
            return float(displayed_attribute(p, attr, mine) or 0)

        def _avg(players, attr):
            vals = [_read(p, attr) for p in players]
            return round(sum(vals) / len(vals), 1) if vals else 0.0

        skaters = [p for p in roster
                   if not _is_goalie(p)]
        goalies = [p for p in roster
                   if _is_goalie(p)]
        # Real 0-100 attributes (defense/physicality attrs do not
        # exist -- they averaged 0.0 and lied on every bar).
        def _avg2(players, attrs):
            vals = []
            for pl in players:
                got = [_read(pl, a) for a in attrs
                       if getattr(pl, a, None)]
                if got:
                    vals.append(sum(got) / len(got))
            return round(sum(vals) / len(vals), 1) if vals else 0.0
        return {
            "shooting": _avg(skaters, "shooting"),
            "defense": _avg2(skaters, ("defensive_awareness",
                                       "shot_blocking", "pokecheck")),
            "physicality": _avg2(skaters, ("checking", "strength")),
            "skating": _avg(skaters, "skating"),
            "goaltending": _avg(goalies, "goaltending") if goalies else 50.0,
        }

    def _extra_tactical_advice(self, opp):
        """Matchup advice from real user-team vs opponent stat comparisons."""
        mine = self._team_facet_avgs(self._user_team())
        theirs = self._team_facet_avgs(opp)
        if not mine or not theirs:
            return []
        out = []
        m, t = mine, theirs
        for ours, theirs, words in (
                ("shooting", "defense",
                 "We shoot better than they defend: get pucks to the net "
                 "from the slot."),
                ("goaltending", "goaltending",
                 "We have the better goalie. Stay patient and they will have "
                 "to open up."),
                ("defense", "shooting",
                 "We defend better than they shoot: guard the slot and let "
                 "them shoot from outside."),
                ("physicality", "physicality",
                 "We are the heavier side. Finish every check early and wear "
                 "them down."),
                ("skating", "skating",
                 "We are faster. Push the pace when the puck turns over.")):
            if m[ours] > t[theirs] + 3.0:
                out.append(words)
        if t["shooting"] > m["defense"] + 3.0:
            out.append("They shoot better than we defend: stay close to our "
                       "net and block the middle.")
        if t["goaltending"] > m["goaltending"] + 3.0:
            out.append("They have the better goalie. He has to be screened: "
                       "traffic and tips.")
        return out

    def _opposition_report_data(self):
        """Full scout report for the next opponent, or None.

        Combines mainline generate_opposition_report with extra tactical
        advice derived from real user-vs-opponent stat comparisons, and
        guarantees at least 3 advice items.
        """
        opp, gdate = self._next_opponent()
        if opp is None:
            return None
        import manager_career as mc
        league = self._league()
        standings = safe_call(
            lambda: getattr(league, "standings", None), {}, context='manager/_opposition_report_data') or {}
        report = safe_call(lambda: mc.generate_opposition_report(opp, standings), context='manager/_opposition_report_data')
        if not report:
            return None
        advice = [a for a in (report.get("tactical_advice") or []) if a]
        for a in self._extra_tactical_advice(opp):
            if a and a not in advice:
                advice.append(a)
        if len(advice) < 3:
            danger = report.get("danger_level", "unknown")
            record = report.get("record", "unknown")
            team_nm = report.get("team", "the opposition")
            fillers = [
                f"No clear matchup edge on paper (danger: {danger}, "
                f"record {record}) — win the special-teams battle.",
                f"Limited tape on {team_nm} — establish the forecheck "
                "early and force them to show their hand.",
            ]
            for f in fillers:
                if len(advice) >= 3:
                    break
                if f not in advice:
                    advice.append(f)
        while len(advice) < 3:
            advice.append("Play our game: manage the puck, finish checks, "
                          "and stay out of the box.")
        report["tactical_advice"] = advice
        report["game_date_str"] = safe_call(
            lambda: gdate.isoformat()
            if hasattr(gdate, "isoformat") else str(gdate), "", context='manager/_opposition_report_data') or ""
        return report

    def _build_opposition(self, lay):
        data = safe_call(self._opposition_report_data, context='manager/_build_opposition')
        if not data:
            team = self._user_team()
            lay.addWidget(spice_empty(
                "No upcoming game — no opposition report",
                "The scout report builds itself from your next "
                "fixture: strengths, weaknesses, key players, "
                "matchup facets and tactical advice.",
                accent=team_accent(self.game),
                team_name=str(getattr(team, "team_name", "") or ""),
                chips=[("NO FIXTURE", "neutral")]))
            brow = QHBoxLayout(); brow.setSpacing(8)
            for label, target in (("Schedule →", "schedule"),
                                  ("Tactics →", "tactics"),
                                  ("Scouting →", "scouting")):
                b = QPushButton(label)
                b.clicked.connect(
                    lambda _=False, t=target: self._navigate(t))
                brow.addWidget(b)
            brow.addStretch()
            lay.addLayout(brow)
            return
        head = QLabel(f"{data.get('team', 'Opponent')}  ·  "
                      f"{data.get('game_date_str', '')}")
        style_text(head, "gold", 15, 800)
        lay.addWidget(head)
        meta = QLabel(f"{data.get('record', '?')} this season. Danger: "
                      f"{str(data.get('danger_level', '?')).lower()}.")
        style_text(meta, "muted", 12)
        lay.addWidget(meta)
        # Two columns: scout read left, matchup facets + advice
        # right -- full-width text list was sparse on the right.
        cols = QHBoxLayout(); cols.setSpacing(14)
        left = QVBoxLayout(); left.setSpacing(8)
        for title, items, tone in (
                ("What they do well", data.get("strengths"), "danger"),
                ("Where to hurt them", data.get("weaknesses"), "good")):
            left.addWidget(text(title, tone, 13, 700))
            for it in items or ["Nothing stands out."]:
                left.addWidget(text(str(it), "text_soft", 13))
        opp, _gd = self._next_opponent()
        from .news_pages import season_stat_line
        from .tactics_boards import _opener
        names = [str(k).rsplit(" (", 1)[0]
                 for k in data.get("key_players") or []]
        men = [p for n in names for p in getattr(opp, "roster", []) or []
               if p.full_name == n]
        if men:
            left.addWidget(text("Watch out for", "text_strong", 13, 700))
            for p in men:
                left.addWidget(man_row(p, season_stat_line(p)[1], "muted",
                                       _opener(self), 48))
        left.addStretch()
        cols.addLayout(left, 1)

        right = QVBoxLayout(); right.setSpacing(8)
        mine = self._team_facet_avgs(self._user_team())
        theirs = self._team_facet_avgs(opp) if opp else None
        if mine and theirs:
            rows = []
            for k in ("shooting", "defense", "physicality",
                      "skating", "goaltending"):
                m, t = mine[k], theirs[k]
                rows.append({
                    "label": _FACET_LABELS.get(k, k.title()),
                    "value": m, "max": 100,
                    "right": "",
                    "kind": "good" if m >= t else "danger",
                    "pill": ("You" if m > t + 0.5 else
                             "Them" if t > m + 0.5 else "Even"),
                    "pill_kind": ("good" if m > t + 0.5 else
                                  "danger" if t > m + 0.5
                                  else "neutral")})
            right.addWidget(spice_bar_panel(
                "Who is better at what", rows,
                accent=team_accent(self.game),
                team_name=str(getattr(opp, "team_name", "") or ""),
                note="The bars are your men. The word says who has the edge."))
        advice = data.get("tactical_advice") or []
        right.addWidget(make_panel(
            "Tactical advice",
            [(str(a).replace(" — ", ": "), "") for a in advice]
            or [("Play our game.", "")],
            team_accent(self.game)))
        brow = QHBoxLayout(); brow.setSpacing(8)
        for label, target in (("Tactics →", "tactics"),
                              ("Lines →", "lines"),
                              ("Schedule →", "schedule")):
            b = QPushButton(label)
            b.clicked.connect(
                lambda _=False, t=target: self._navigate(t))
            brow.addWidget(b)
        brow.addStretch()
        right.addLayout(brow)
        right.addStretch()
        cols.addLayout(right, 1)
        lay.addLayout(cols)

    # ------------------------------------------------------------------
    # Squad — private player chats (port of manager_hub_window._build_squad_tab)
    # ------------------------------------------------------------------
    def _build_squad(self, lay):
        """Squad list + private-chat buttons for the selected player."""
        team = self._user_team()
        if team is None:
            lay.addWidget(spice_empty(
                "No squad to manage yet",
                "Start a career and your roster lands here: "
                "morale, mood, squad status and private chats "
                "with every player.",
                accent=team_accent(self.game),
                chips=[("NO CAREER", "warn")]))
            return
        roster = list(getattr(team, "roster", []) or [])
        if roster:
            def _avg(attr):
                vals = [float(getattr(pl, attr, 70) or 70)
                        for pl in roster]
                return round(sum(vals) / len(vals)) if vals else 0
            concerns = [pl for pl in roster
                        if (getattr(pl, "playing_time_concern", 0)
                            or 0) >= 40]
            low = sorted(roster, key=lambda pl: float(
                getattr(pl, "morale", 70) or 70))[:1]
            lay.addWidget(kpi_card_grid([
                ("Squad", len(roster), "players", "info"),
                ("Avg morale", _avg("morale"), "room temperature",
                 "good" if _avg("morale") >= 65 else "warn"),
                ("Avg happiness", _avg("happiness"), "off-ice mood",
                 "good" if _avg("happiness") >= 65 else "warn"),
                ("Ice-time concerns", len(concerns),
                 "at 40%+ concern",
                 "danger" if concerns else "good"),
                ("Lowest morale",
                 str(getattr(low[0], "full_name", "—")) if low else "—",
                 f"{int(getattr(low[0], 'morale', 70) or 70)} morale"
                 if low else "", "warn"),
                ("Captain",
                 next((str(getattr(pl, "full_name", ""))
                       for pl in roster
                       if getattr(pl, "captaincy", "") == "C"),
                      "not named"), "wears the C", "gold"),
            ], accent=team_accent(self.game), columns=3))

        cols = ["Player", "Pos", "Age", "Morale", "Mood", "Squad Status",
                "Concern"]
        t = QTableWidget()
        t.setColumnCount(len(cols))
        t.setHorizontalHeaderLabels(cols)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        t.setSelectionBehavior(QTableWidget.SelectRows)
        t.setSelectionMode(QTableWidget.SingleSelection)
        t.setSortingEnabled(False)
        t.setMaximumHeight(340)
        apply_table_layout(t, [420, 90, 80, 140, 160, 200, 120])
        lay.addWidget(t)
        self._squad_table = t

        # Chat buttons — one per CHAT_ACTIONS entry (mainline parity).
        import manager_career as mc
        # Grid, not one row: six long labels forced the whole
        # Manager content to 1231px (clipped at 1024/1280).
        btn_row = QGridLayout()
        btn_row.setSpacing(6)
        for i, (key, info) in enumerate(mc.CHAT_ACTIONS.items()):
            btn = QPushButton(info["label"])
            btn.setToolTip(info.get("desc", ""))
            btn.clicked.connect(
                lambda _checked=False, k=key: self._do_chat(k))
            btn_row.addWidget(btn, i // 3, i % 3)
        lay.addLayout(btn_row)

        hint = QLabel("Select a player, then pick a private chat action. "
                      "Chats lose their punch if repeated within 3 days.")
        hint.setWordWrap(True)
        style_text(hint, "muted", 12)
        lay.addWidget(hint)
        # Needs-attention strip: who to talk to first, from real
        # concern/morale -- fills the panel under the buttons.
        roster = list(getattr(team, "roster", []) or [])
        flagged = sorted(
            roster,
            key=lambda pl: -((getattr(pl, "playing_time_concern", 0)
                               or 0)
                              + max(0, 65 - float(
                                  getattr(pl, "morale", 70) or 70))))
        att_rows = []
        for pl in flagged[:6]:
            concern = int(getattr(pl, "playing_time_concern", 0) or 0)
            morale = int(getattr(pl, "morale", 70) or 70)
            if concern < 20 and morale >= 60 and att_rows:
                break
            att_rows.append((
                str(getattr(pl, "full_name", "?")),
                f"concern {concern}% · morale {morale}"))
        lay.addWidget(make_panel(
            "Talk to these first",
            att_rows or [("Room is settled",
                          "no concerns flagged")],
            team_accent(self.game)))

        self._refresh_squad_table()

    def _refresh_squad_table(self):
        """Rebuild the squad table from the live roster (post-chat refresh)."""
        t = self._squad_table
        if t is None:
            return
        import manager_career as mc
        try:
            from game_classes import position_label as _pl
        except Exception:
            _pl = None
        team = self._user_team()
        roster = sorted(getattr(team, "roster", []) or [],
                        key=lambda p: (getattr(p, "last_name", ""),
                                       getattr(p, "first_name", "")))
        t.setSortingEnabled(False)
        t.setRowCount(len(roster))
        for r, p in enumerate(roster):
            name = (f"{getattr(p, 'first_name', '')} "
                    f"{getattr(p, 'last_name', '')}").strip()
            letter = getattr(p, "captaincy", None)
            if letter:
                name = f"{name} ({letter})"
            pos = safe_call(lambda: _pl(p), context='manager/_refresh_squad_table') if _pl else "?"
            morale = getattr(p, "morale", 70) or 70
            happiness = getattr(p, "happiness", 70) or 70
            t.setItem(r, 0, QTableWidgetItem(name))
            t.setItem(r, 1, QTableWidgetItem(str(pos or "?")))
            t.setItem(r, 2, _NumericItem(str(getattr(p, "age", "") or ""),
                                         getattr(p, "age", 0) or 0))
            t.setItem(r, 3, QTableWidgetItem(
                safe_call(lambda: mc.morale_label(morale), context='manager/_refresh_squad_table') or str(morale)))
            t.setItem(r, 4, QTableWidgetItem(
                safe_call(lambda: mc.happiness_label(happiness), context='manager/_refresh_squad_table')
                or str(happiness)))
            t.setItem(r, 5, QTableWidgetItem(
                str(getattr(p, "squad_status", "Rotation") or "Rotation")))
            t.setItem(r, 6, QTableWidgetItem(
                f"{getattr(p, 'playing_time_concern', 0) or 0}%"))
            for c in range(7):
                t.item(r, c).setData(Qt.UserRole + 1, p)
            from .base import decorate_player_row
            decorate_player_row(t, r, p, 0, 1, None)
        t.setSortingEnabled(True)

    def _selected_squad_player(self):
        t = self._squad_table
        if t is None:
            return None
        items = t.selectedItems()
        if not items:
            return None
        return items[0].data(Qt.UserRole + 1)

    def _do_chat(self, action):
        """Private chat with the selected player (mainline _do_chat parity)."""
        p = self._selected_squad_player()
        if p is None:
            modal.information(self, "Squad", "Select a player first.")
            return
        import manager_career as mc
        from mp_routes import HOST_ONLY_TEXT, is_mp_client
        gm = self._gm()
        if is_mp_client(gm):
            modal.information(self, "Private Chat", HOST_ONLY_TEXT)
            return
        today = (safe_call(lambda: getattr(gm, "current_date", None), context='manager/_do_chat')
                 or safe_call(lambda: getattr(self.game, "current_date", None), context='manager/_do_chat'))
        if mc.chats_left(self._user_team(), today) <= 0:
            modal.information(
                self, "Private Chat",
                f"You've had {mc.CHATS_PER_WEEK} private chats this week. "
                "More than that and they stop meaning anything.")
            return
        try:
            text, _effects = mc.chat_with_player(p, action, today=today)
        except Exception as exc:
            modal.warning(self, "Private Chat",
                                f"Chat failed: {exc}")
            return
        modal.information(self, "Private Chat", text)
        self._refresh_squad_table()
