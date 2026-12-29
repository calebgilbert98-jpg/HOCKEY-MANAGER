"""Draft Recap screen -- round-by-round review of completed drafts.

Shows every completed draft stored in ``league.draft_recap_history``
(see draft_recap.py): the one-time fantasy draft plus each annual entry
draft. Sections:

- Top 10 picks (quick glance)
- Your picks with the draft grade
- Best values (highest value returned vs pick-slot expectation)
- Biggest reaches (lowest value returned vs pick-slot expectation)
- Positional breakdown
- Full draft board, browsable round by round

Grading and value analysis come from the recap data itself, which was
built with draft_night.draft_grades / pick_slot_value /
drafted_player_value -- nothing is re-graded here.
"""
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox,
    QTableWidget, QTableWidgetItem, QAbstractItemView, QHeaderView,
    QFrame, QPushButton, QScrollArea,
)
from PySide6.QtCore import Qt

from .base import BaseScreen, clear_layout

from native_ui.safe import safe_call
from native_ui.theme import TOKENS, style_text


def _gm(game):
    return safe_call(lambda: getattr(game, "game_manager", None),
                     context="draft_recap/get_game_manager") or game


def _league(game):
    return safe_call(lambda: _gm(game).league, context="draft_recap/load_league")


def _draft_label(key):
    if key == "fantasy":
        return "Fantasy Draft"
    return f"{key} Entry Draft"


def _grade_color(grade):
    try:
        from draft_night import grade_color
        return grade_color(grade)
    except Exception:
        return TOKENS["text"]


class DraftRecapScreen(BaseScreen):
    title = "Draft Recap"

    PICK_COLS = ["Pick", "Rd", "Player", "OVR", "Age", "Pot", "Pos",
                 "Team", "Value"]

    def _build_body(self):
        # -- controls ------------------------------------------------
        ctl = QHBoxLayout()
        d_lbl = QLabel("Draft")
        style_text(d_lbl, "muted", 13)
        ctl.addWidget(d_lbl)
        self._draft_combo = QComboBox()
        self._draft_combo.currentIndexChanged.connect(
            lambda _i: self._on_draft_changed())
        ctl.addWidget(self._draft_combo)
        r_lbl = QLabel("Round")
        style_text(r_lbl, "muted", 13)
        ctl.addWidget(r_lbl)
        self._round_combo = QComboBox()
        self._round_combo.currentIndexChanged.connect(
            lambda _i: self._render_board())
        ctl.addWidget(self._round_combo)
        ctl.addStretch()
        self._layout.addLayout(ctl)

        self._empty = QLabel("")
        self._empty.setWordWrap(True)
        style_text(self._empty, "faint", 15)
        self._empty.setAlignment(Qt.AlignCenter)
        self._layout.addWidget(self._empty)
        self._empty_panels_host = QWidget()
        self._empty_panels_lay = QVBoxLayout(self._empty_panels_host)
        self._empty_panels_lay.setContentsMargins(0, 0, 0, 0)
        self._layout.addWidget(self._empty_panels_host, 1)

        self._content = QWidget()
        self._content_layout = QVBoxLayout(self._content)
        self._content_layout.setContentsMargins(0, 0, 0, 0)
        self._content_layout.setSpacing(14)
        self._content_scroll = QScrollArea()
        self._content_scroll.setWidgetResizable(True)
        self._content_scroll.setFrameShape(QScrollArea.NoFrame)
        self._content_scroll.setWidget(self._content)
        self._layout.addWidget(self._content_scroll, 1)

        self._recap = None
        self._recap_key = ""

    # -- data ----------------------------------------------------------

    def _recaps(self):
        league = _league(self.game)
        try:
            import draft_recap as dr
            keys = dr.list_draft_recaps(league)
            latest = str(getattr(league, "draft_recap_latest", "") or "")
            return keys, latest, league
        except Exception:
            return [], "", league

    def refresh(self):
        keys, latest, _league_obj = self._recaps()
        combo = self._draft_combo
        combo.blockSignals(True)
        combo.clear()
        for k in keys:
            combo.addItem(_draft_label(k), k)
        combo.blockSignals(False)
        if not keys:
            self._recap = None
            self._recap_key = ""
            self._render()
            return
        pick = latest if latest in keys else keys[-1]
        combo.setCurrentIndex(combo.findData(pick))
        self._on_draft_changed()

    def _on_draft_changed(self):
        key = self._draft_combo.currentData() or ""
        league = _league(self.game)
        try:
            import draft_recap as dr
            self._recap = dr.get_draft_recap(league, key)
        except Exception:
            self._recap = None
        self._recap_key = key
        # rebuild round selector
        rc = self._round_combo
        rc.blockSignals(True)
        rc.clear()
        n_rounds = int((self._recap or {}).get("num_rounds") or 0)
        for r in range(1, n_rounds + 1):
            rc.addItem(f"Round {r}", r)
        rc.blockSignals(False)
        if n_rounds:
            rc.setCurrentIndex(0)
        self._render()

    # -- rendering -----------------------------------------------------

    def _clear_content(self):
        layout = self._content_layout
        clear_layout(layout)

    def _section_title(self, text):
        lab = QLabel(text.upper())
        style_text(lab, "muted", 12, "bold", extra="letter-spacing: 1px;")
        self._content_layout.addWidget(lab)

    def _sep(self):
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        style_text(line, "border")
        self._content_layout.addWidget(line)

    @staticmethod
    def _fmt_value(v):
        if v is None:
            return "--"
        try:
            return f"{float(v):.2f}x"
        except Exception:
            return "--"

    def _pick_row(self, p):
        age = p.get("age")
        pot = p.get("potential")
        ovr = p.get("overall_rating")
        return [
            f"#{p.get('overall_pick')}",
            str(p.get("round") or ""),
            str(p.get("player_name") or "?"),
            str(ovr) if ovr is not None else "--",
            str(age) if age is not None else "--",
            str(pot) if pot is not None else "--",
            str(p.get("position") or "?"),
            str(p.get("team_name") or "?"),
            self._fmt_value(p.get("value_ratio")),
        ]

    def _make_table(self, columns, rows):
        table = QTableWidget()
        table.setColumnCount(len(columns))
        table.setHorizontalHeaderLabels(columns)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.verticalHeader().setVisible(False)
        table.setAlternatingRowColors(True)
        table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for col, txt in enumerate(row):
                table.setItem(i, col, QTableWidgetItem(str(txt)))
        table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.Stretch)
        table.horizontalHeader().setSectionResizeMode(
            7, QHeaderView.Stretch)
        table.setMinimumHeight(34 + 30 * max(1, len(rows)))
        table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        return table

    def _user_team_name(self):
        league = _league(self.game)
        try:
            for t in (getattr(league, "teams", None) or []):
                if bool(getattr(t, "is_user_team", False)):
                    return str(getattr(t, "team_name", "") or "")
        except Exception:
            pass
        gm = _gm(self.game)
        return str(safe_call(lambda: getattr(
            getattr(gm, "user_team", None), "team_name", ""), "",
            context="draft_recap/get_user_team_name") or "")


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
            ll = QLabel(str(left)); style_text(ll, "text_soft", 14)
            ll.setWordWrap(True); ll.setMinimumHeight(28)
            h.addWidget(ll, 1)
            if str(right) != "":
                rl = QLabel(str(right))
                style_text(rl, "text_strong", 14, 700)
                rl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                h.addWidget(rl)
            lay.addLayout(h)
        lay.addStretch()
        return frame

    def _render_empty(self):
        """Honest preseason state: no recap exists yet, so show the
        next draft's board/capital/needs and what the recap will
        contain -- filling the screen instead of a note over a void."""
        from collections import Counter
        from PySide6.QtWidgets import QGridLayout
        from .base import (clear_layout as _cl, context_panels, soul_hero,
                           team_accent, top_player_rows)
        from .draft import available_prospects
        _cl(self._empty_panels_lay)
        accent = team_accent(self.game)
        cls = available_prospects(self.game)
        gm = _gm(self.game)
        team = getattr(gm, "user_team", None)
        capital = {}
        try:
            for year, picks in dict(
                    getattr(team, "draft_picks", None) or {}).items():
                rows = sorted(int(getattr(pk, "round", 0) or 0)
                              for pk in list(picks or []))
                if rows:
                    capital[str(year)] = rows
        except Exception:
            pass
        n_picks = sum(len(v) for v in capital.values())
        self._empty_panels_lay.addWidget(soul_hero(
            "No draft recaps yet",
            "Complete a fantasy draft or an entry draft (June 23–25) "
            "and the full round-by-round recap lands here. Until "
            "then, the next draft you will be graded on:",
            [("Recaps on file", "0"),
             ("Next class", f"{len(cls)} prospects" if cls else "—"),
             ("Your picks", str(n_picks)),
             ("Top of class", cls[0]["name"] if cls else "—")], accent))
        class_rows = [
            (f"#{i} {c['name']} ({c['position']})",
             f"{c.get('ovr_text') or c['overall']} · POT "
             f"{c.get('pot_text') or c.get('potential') or '—'}")
            for i, c in enumerate(cls[:12], 1)] or [
            ("No draft class generated yet", "")]
        cap_rows = [(f"{y} · Round {r}", "your own")
                    for y in sorted(capital) for r in capital[y][:7]][:11]
        cap_rows.append(("Total picks", str(n_picks)))
        ctx = context_panels(self.game, context="draft")
        what_rows = [
            ("Top 10 picks", "quick glance"),
            ("Your picks + draft grade", "A–F"),
            ("Best values", "steals vs slot"),
            ("Biggest reaches", "vs slot expectation"),
            ("Positional breakdown", "C / W / D / G"),
            ("Full board", "round by round"),
            ("Value", "drafted value ÷ slot value"),
            (">1.00x", "a steal"),
            ("<1.00x", "a reach"),
            ("Fantasy draft", "recapped too"),
            ("Every entry draft", "kept by year"),
            ("Selector above", "switch drafts"),
        ]
        panels = [
            ("Top of the incoming class", class_rows),
            ("Your pick capital", cap_rows or [("No picks on file", "")]),
            ("What the recap will show", what_rows),
            ("Needs + holes opening up",
             (list(ctx[0][1]) + list(ctx[2][1]))[:12] if len(ctx) > 2
             else []),
            ("Core the picks join", top_player_rows(self.game, 12)),
            ("Pipeline already here",
             top_player_rows(self.game, 12, pool="prospects")),
        ]
        grid = QGridLayout(); grid.setSpacing(8)
        for i, (t, rows) in enumerate(panels):
            grid.addWidget(self._dense_panel(t, rows, accent),
                           i // 3, i % 3)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        grid.setRowStretch(0, 1); grid.setRowStretch(1, 1)
        self._empty_panels_lay.addLayout(grid, 1)
        btns = QHBoxLayout(); btns.setSpacing(8)
        for label, target in (("Draft Central →", "draft_central"),
                              ("War room →", "draft"),
                              ("Scouting →", "scouting"),
                              ("Fantasy draft →", "fantasy_draft")):
            b = QPushButton(label)
            b.clicked.connect(
                lambda _=False, t=target: self.navigate_to(t))
            btns.addWidget(b)
        btns.addStretch()
        self._empty_panels_lay.addLayout(btns)

    def _render(self):
        self._clear_content()
        recap = self._recap
        if not recap or not (recap.get("picks") or []):
            self._empty.setVisible(False)
            self._render_empty()
            self._empty_panels_host.show()
            self._content_scroll.setVisible(False)
            return
        self._empty.setVisible(False)
        self._empty_panels_host.hide()
        self._content_scroll.setVisible(True)

        picks = recap["picks"]
        user = self._user_team_name()

        # -- headline ------------------------------------------------
        dtype = recap.get("draft_type", "entry")
        year = recap.get("year", "")
        head = (f"FANTASY DRAFT RECAP" if dtype == "fantasy"
                else f"{year} ENTRY DRAFT RECAP")
        sub = (f"{recap.get('num_picks', 0)} picks - "
               f"{recap.get('num_teams', 0)} teams - "
               f"{recap.get('num_rounds', 0)} rounds")
        h = QLabel(head)
        style_text(h, None, 20, "bold")
        self._content_layout.addWidget(h)
        s = QLabel(sub)
        style_text(s, "muted", 13)
        self._content_layout.addWidget(s)
        self._sep()

        # -- top 10 quick glance --------------------------------------
        self._section_title("Top 10 -- quick glance")
        self._content_layout.addWidget(self._make_table(
            self.PICK_COLS, [self._pick_row(p) for p in picks[:10]]))
        self._sep()

        # -- user picks with grade ------------------------------------
        grades = {t: g for t, g, _r in (recap.get("grades") or [])}
        my_grade = grades.get(user, "") if user else ""
        self._section_title(
            f"Your picks{(' -- grade ' + my_grade) if my_grade else ''}")
        if my_grade:
            gl = QLabel(f"Draft grade: {my_grade}")
            style_text(gl, _grade_color(my_grade), 18, "bold")
            self._content_layout.addWidget(gl)
        mine = [p for p in picks if p["team_name"] == user] if user else []
        if mine:
            self._content_layout.addWidget(self._make_table(
                self.PICK_COLS, [self._pick_row(p) for p in mine]))
        else:
            nl = QLabel("No picks found for your club in this draft.")
            style_text(nl, "faint", 13)
            self._content_layout.addWidget(nl)
        self._sep()

        # -- best values / biggest reaches -----------------------------
        valued = [p for p in picks if p.get("value_ratio") is not None]
        best = sorted(valued, key=lambda p: p["value_ratio"],
                      reverse=True)[:8]
        reach = sorted(valued, key=lambda p: p["value_ratio"])[:8]
        self._section_title("Best values -- late-round steals")
        if best:
            self._content_layout.addWidget(self._make_table(
                self.PICK_COLS, [self._pick_row(p) for p in best]))
        self._section_title("Biggest reaches -- early picks, low return")
        if reach:
            self._content_layout.addWidget(self._make_table(
                self.PICK_COLS, [self._pick_row(p) for p in reach]))
        note = QLabel("Value = drafted value vs pick-slot expectation "
                      "(>1.00x is a steal, <1.00x is a reach).")
        style_text(note, "faint", 12, None, italic=True)
        self._content_layout.addWidget(note)
        self._sep()

        # -- positional breakdown --------------------------------------
        bd = recap.get("positional_breakdown") or {}
        self._section_title("Positional breakdown")
        bl = QLabel("   ".join(
            f"{pos}: {bd.get(pos, 0)}" for pos in ("C", "W", "D", "G")))
        style_text(bl, None, 15)
        self._content_layout.addWidget(bl)
        self._sep()

        # -- full board, round by round --------------------------------
        self._section_title("Full draft board -- by round")
        self._board_host = QWidget()
        self._board_layout = QVBoxLayout(self._board_host)
        self._board_layout.setContentsMargins(0, 0, 0, 0)
        self._content_layout.addWidget(self._board_host)
        self._render_board()

    def _render_board(self):
        if not hasattr(self, "_board_layout") or self._recap is None:
            return
        layout = self._board_layout
        clear_layout(layout)
        rnd = self._round_combo.currentData()
        if rnd is None:
            return
        picks = [p for p in (self._recap.get("picks") or [])
                 if int(p.get("round") or 0) == int(rnd)]
        rl = QLabel(f"Round {rnd} -- {len(picks)} picks")
        style_text(rl, "muted", 13)
        layout.addWidget(rl)
        layout.addWidget(self._make_table(
            self.PICK_COLS, [self._pick_row(p) for p in picks]))
