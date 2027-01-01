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

from native_ui.wording import sentence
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
        lab = QLabel(sentence(text))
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
        if isinstance(pot, int):
            # Recaps from older saves stored the hidden true numbers.
            pot = ovr = None
        return [
            f"#{p.get('overall_pick')}",
            str(p.get("round") or ""),
            {"name": str(p.get("player_name") or "?"),
             "position": str(p.get("position") or "")},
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
        # Zebra rows + coloured sticky header: cap the height and
        # scroll rows internally so the header stays pinned (was
        # full-height, header scrolled away with the page).
        table.setAlternatingRowColors(True)
        from .base import fill_people_table, team_accent
        accent = team_accent(self.game)
        table.setStyleSheet(
            f"QTableWidget {{ background:{TOKENS['panel']};"
            f" alternate-background-color:{TOKENS['surface']};"
            f" gridline-color:{TOKENS['border']}; }}"
            "QHeaderView::section {"
            f" background:{TOKENS['surface_alt']};"
            f" color:{TOKENS['text_strong']}; font-weight:800;"
            f" border:none; border-bottom:3px solid {accent};"
            " padding:5px 6px; }")
        fill_people_table(table, rows)
        table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.Stretch)
        table.horizontalHeader().setSectionResizeMode(
            7, QHeaderView.Stretch)
        table.horizontalHeader().setFixedHeight(32)
        visible = min(max(1, len(rows)), 10)
        table.setMinimumHeight(34 + 30 * visible)
        table.setMaximumHeight(34 + 30 * visible)
        table.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        table.setVerticalScrollMode(
            QAbstractItemView.ScrollPerPixel)
        return table

    def _user_team_name(self):
        # On a multiplayer client the flagged club is the host's.
        gm = _gm(self.game)
        return str(safe_call(lambda: getattr(
            getattr(gm, "user_team", None), "team_name", ""), "",
            context="draft_recap/get_user_team_name") or "")


    def _dense_panel(self, title, rows, accent):
        from .base import make_panel, user_team
        return make_panel(title, rows, accent, team=user_team(self.game))

    def _what_panel(self, what_rows, accent):
        """Zebra chip rows (was plain tiny text tuples)."""
        from .base import pill_label
        from .draft import _spice_panel
        frame, lay = _spice_panel("What the recap will show", accent)
        for i, (left, right) in enumerate(what_rows):
            row_w = QWidget()
            row_w.setStyleSheet(
                "background:%s; border-radius:5px;" % (
                    TOKENS["surface"] if i % 2 else "transparent"))
            row = QHBoxLayout(row_w)
            row.setContentsMargins(6, 3, 6, 3); row.setSpacing(6)
            lab = QLabel(str(left))
            style_text(lab, "text_soft", 12, 700)
            row.addWidget(lab, 1)
            chip = pill_label(str(right), TOKENS["surface_alt"],
                              TOKENS["muted_blue"])
            chip.setMaximumHeight(20)
            row.addWidget(chip)
            lay.addWidget(row_w)
        lay.addStretch()
        return frame

    def _render_empty(self):
        """Honest preseason state: no recap exists yet, so show the
        next draft's board/capital/needs and what the recap will
        contain -- filling the screen instead of a note over a void."""
        from PySide6.QtWidgets import QGridLayout
        from .base import (clear_layout as _cl, context_panels, soul_hero,
                           team_accent, top_player_rows)
        from .draft import (available_prospects,
                            capital_panel, class_panel, needs_panel)
        _cl(self._empty_panels_lay)
        accent = team_accent(self.game)
        cls = available_prospects(self.game)
        gm = _gm(self.game)
        team = getattr(gm, "user_team", None)
        capital = {}
        try:
            for year, picks in dict(
                    getattr(team, "draft_picks", None) or {}).items():
                rows = sorted(
                    (int(getattr(pk, "round", 0) or 0),
                     str(getattr(pk, "original_team", "") or ""))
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
        team_name = getattr(team, "team_name", "") if team else ""
        # Spice sweep (shared with war room): ranked cards + POT heat
        # bars, pick timeline, needs heatmap. No age panel here --
        # "What the recap will show" keeps its slot.
        panels = [
            class_panel(cls, accent,
                        title="Top of the incoming class", n=5),
            capital_panel(capital, accent, team_name),
            self._what_panel(what_rows, accent),
            needs_panel(list(ctx[0][1]) if ctx else [],
                        list(ctx[2][1]) if len(ctx) > 2 else [],
                        accent, team_name, holes_n=3),
            self._dense_panel("Core the picks join",
                              top_player_rows(self.game, 6), accent),
            self._dense_panel(
                "Pipeline already here",
                top_player_rows(self.game, 6, pool="prospects"),
                accent),
        ]
        grid = QGridLayout(); grid.setSpacing(8)
        for i, panel in enumerate(panels):
            grid.addWidget(panel, i // 3, i % 3)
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
        # A reach is an early pick below slot value, not any late flier.
        reach = sorted((p for p in valued if p["value_ratio"] < 1.0
                        and int(p.get("round") or 99) <= 3),
                       key=lambda p: p["value_ratio"])[:8]
        self._section_title("Best values -- late-round steals")
        if best:
            self._content_layout.addWidget(self._make_table(
                self.PICK_COLS, [self._pick_row(p) for p in best]))
        self._section_title("Biggest reaches -- rounds 1 to 3, low return")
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
