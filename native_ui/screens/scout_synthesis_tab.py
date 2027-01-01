"""Scout Synthesis tab (Item 5): consensus board + disagreement +
reliability, dense on one screen.

Renders scout_synthesis only: the club's weighted board vs the public
consensus, every scout's filed grade per player (split rooms flagged),
and each scout's graded track record (MAE/bias vs realized outcomes)
with the consensus weight that record earns. The one action --
Cross-check -- files independent second opinions through
scout_synthesis.cross_check. No sealed truth is read here: rows come
from consensus_board(), which consumes filed opinions + public card.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from native_ui.wording import sentence
from native_ui.skin import QColor
from PySide6.QtWidgets import (
    QComboBox, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QPushButton, QTableWidget, QVBoxLayout, QWidget,
)

from native_ui.safe import safe_call
from native_ui.screens.base import SortItem
from native_ui.theme import TOKENS, style_text

_FILTERS = ("All board", "Split rooms", "Our leans", "Multi-voice",
            "Public only")


def _gm(game):
    return safe_call(lambda: getattr(game, "game_manager", None),
                     context="synthesis/gm") or game


def _user_team(game):
    gm = _gm(game)
    return (safe_call(lambda: gm.user_team, context="synthesis/team")
            or safe_call(lambda: getattr(game, "user_team", None),
                         context="synthesis/team"))


def _season_date(game):
    gm = _gm(game)
    season = safe_call(
        lambda: int(getattr(gm.league, "season_year", 0) or 0), 0,
        context="synthesis/season") or 0
    date_str = safe_call(lambda: str(gm.current_date), "",
                         context="synthesis/date") or ""
    return season, date_str


def _pool(game):
    """Draft pool + anyone the department has a report on (pro targets
    included), deduped. The board is about who we might draft or
    acquire, not the whole league."""
    gm = _gm(game)
    league = safe_call(lambda: gm.league, context="synthesis/league")
    team = _user_team(game)
    out, seen = [], set()

    def _add(p):
        pid = str(getattr(p, "id", "") or "")
        if pid and pid not in seen:
            seen.add(pid)
            out.append(p)

    for attr in ("draft_prospects", "draft_reentries"):
        for p in safe_call(
                lambda a=attr: list(getattr(league, a, None) or []), [],
                context="synthesis/pool") or []:
            _add(p)
    for rep in (getattr(team, "scouting_reports", None) or {}).values():
        p = getattr(rep, "player", None)
        if p is not None:
            _add(p)
    return out


class ScoutSynthesisTab(QWidget):
    def __init__(self, game, main_window=None, parent=None):
        super().__init__(parent)
        self.game = game
        self.main_window = main_window
        self._rows = []
        self._by_id = {}
        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        layout.setContentsMargins(8, 8, 8, 8)

        self._strip = QLabel("")
        self._strip.setWordWrap(True)
        layout.addWidget(self._strip)
        self._tiles = QHBoxLayout()
        self._tiles.setSpacing(10)
        layout.addLayout(self._tiles)

        controls = QHBoxLayout()
        controls.setSpacing(6)
        self._filter = QComboBox()
        self._filter.addItems(list(_FILTERS))
        self._filter.currentIndexChanged.connect(
            lambda _i: self._render_board())
        controls.addWidget(QLabel("Show:"))
        controls.addWidget(self._filter)
        self._cross_btn = QPushButton("Cross-check top reports")
        self._cross_btn.setObjectName("primary-btn")
        self._cross_btn.setCursor(Qt.PointingHandCursor)
        self._cross_btn.setToolTip(
            "A second scout files an independent grade on players who "
            "only have one voice on file. Disagreement is information: "
            "split rooms get flagged on the board.")
        self._cross_btn.clicked.connect(self._cross_check)
        controls.addWidget(self._cross_btn)
        self._result = QLabel("")
        style_text(self._result, "muted2", 11)
        controls.addWidget(self._result, 1)
        layout.addLayout(controls)

        cols = QHBoxLayout()
        cols.setSpacing(8)
        board_box = QGroupBox(
            "Consensus board — our synthesis vs public consensus")
        board_layout = QVBoxLayout(board_box)
        self._board = QTableWidget()
        self._board.setColumnCount(10)
        self._board.setHorizontalHeaderLabels(
            ["#", "Player", "Pos/Age", "Public", "Ours", "Lean",
             "Scout grades", "Spread", "Confidence", "Rank Δ"])
        self._board.setEditTriggers(QTableWidget.NoEditTriggers)
        self._board.setSelectionBehavior(QTableWidget.SelectRows)
        self._board.setAlternatingRowColors(True)
        self._board.verticalHeader().setVisible(False)
        self._board.verticalHeader().setDefaultSectionSize(24)
        hdr = self._board.horizontalHeader()
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setSectionResizeMode(6, QHeaderView.Stretch)
        for c, w in ((0, 46), (2, 62), (3, 74), (4, 52), (5, 48),
                     (7, 56), (8, 86), (9, 56)):
            hdr.setSectionResizeMode(c, QHeaderView.Interactive)
            self._board.setColumnWidth(c, w)
        self._board.cellDoubleClicked.connect(self._open_row)
        board_layout.addWidget(self._board, 1)
        self._board_foot = QLabel("")
        self._board_foot.setWordWrap(True)
        style_text(self._board_foot, "muted2", 11)
        board_layout.addWidget(self._board_foot)
        cols.addWidget(board_box, 3)

        right = QVBoxLayout()
        right.setSpacing(8)
        rel_box = QGroupBox("Scout reliability — grades vs outcomes")
        rel_layout = QVBoxLayout(rel_box)
        self._rel = QTableWidget()
        self._rel.setColumnCount(7)
        self._rel.setHorizontalHeaderLabels(
            ["Scout", "Graded", "MAE", "Bias", "Exact", "±1", "Weight"])
        self._rel.setEditTriggers(QTableWidget.NoEditTriggers)
        self._rel.setSelectionBehavior(QTableWidget.SelectRows)
        self._rel.setAlternatingRowColors(True)
        self._rel.verticalHeader().setVisible(False)
        self._rel.verticalHeader().setDefaultSectionSize(24)
        rhdr = self._rel.horizontalHeader()
        rhdr.setSectionResizeMode(0, QHeaderView.Stretch)
        for c, w in ((1, 66), (2, 54), (3, 58), (4, 54), (5, 54),
                     (6, 62)):
            rhdr.setSectionResizeMode(c, QHeaderView.Interactive)
            self._rel.setColumnWidth(c, w)
        rel_layout.addWidget(self._rel)
        self._rel_note = QLabel("")
        self._rel_note.setWordWrap(True)
        style_text(self._rel_note, "muted2", 11)
        rel_layout.addWidget(self._rel_note)
        right.addWidget(rel_box, 1)

        split_box = QGroupBox("Split rooms — scouts disagree")
        split_layout = QVBoxLayout(split_box)
        self._splits = QLabel("")
        self._splits.setWordWrap(True)
        self._splits.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        split_layout.addWidget(self._splits, 1)
        right.addWidget(split_box, 1)
        how_box = QGroupBox("How this board works — and what's next")
        how_layout = QVBoxLayout(how_box)
        self._how = QLabel("")
        self._how.setWordWrap(True)
        self._how.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        how_layout.addWidget(self._how, 1)
        right.addWidget(how_box, 1)
        cols.addLayout(right, 2)
        layout.addLayout(cols, 1)

    # -- actions ------------------------------------------------------
    def _cross_check(self):
        import scout_synthesis as ss
        team = _user_team(self.game)
        if team is None:
            self._result.setText("No club loaded.")
            return
        from mp_routes import HOST_ONLY_TEXT, is_mp_client
        if is_mp_client(self.game):
            self._result.setText(HOST_ONLY_TEXT)
            return
        season, date_str = _season_date(self.game)
        try:
            ss.sync_from_reports(team, season=season, date_str=date_str)
            res = ss.ask_for_cross_checks(
                team, _pool(self.game), season=season, date_str=date_str)
        except Exception as e:
            self._result.setText(f"The cross-check failed: {e}")
            return
        if res.get("wait"):
            self._result.setText(
                f"Your scouts are still on the last round. They can take "
                f"new names in {res['wait']} day"
                f"{'s' if res['wait'] != 1 else ''}.")
        elif res["filed"]:
            self._result.setText(
                f"{res['filed']} second opinion(s) filed: "
                + ", ".join(res["players"][:4])
                + ("…" if len(res["players"]) > 4 else ""))
        else:
            self._result.setText(
                "No cross-checks filed — every tracked player already "
                "has three voices, or no scouts are on staff.")
        self.refresh()

    def _open_row(self, row, _col):
        item = self._board.item(row, 1)
        if item is None:
            return
        player = self._by_id.get(item.data(Qt.UserRole))
        if player is not None and self.main_window is not None:
            try:
                self.main_window.show_player(player)
            except Exception:
                pass

    # -- rendering ----------------------------------------------------
    def refresh(self):
        import scout_synthesis as ss
        team = _user_team(self.game)
        if team is None:
            self._strip.setText("No club loaded.")
            return
        season, date_str = _season_date(self.game)
        # Harvest reports + grade any matured snapshots on open, so
        # the screen is never stale and old saves light up.
        safe_call(lambda: ss.sync_from_reports(
            team, season=season, date_str=date_str), 0,
            context="synthesis/sync")
        pool = _pool(self.game)
        self._by_id = {str(getattr(p, "id", "") or ""): p for p in pool}
        # Outcome grading needs players beyond the draft pool (they
        # graduate to rosters -- or bust out to FA/retirement, which
        # is the outcome reliability most needs to see).
        gm = _gm(self.game)
        league = safe_call(lambda: gm.league, context="synthesis/league")
        everyone = dict(self._by_id)
        for pid, p in ss.league_player_index(league).items():
            everyone.setdefault(pid, p)
        safe_call(lambda: ss.grade_outcomes(
            team, everyone, season=season, date_str=date_str), None,
            context="synthesis/grade")
        self._rows = ss.consensus_board(team, pool)
        summary = ss.board_summary(self._rows)
        self._strip.setText(
            f"<b>{getattr(team, 'team_name', '')} synthesis</b> · "
            f"{summary['players']} on board · "
            f"{summary['with_opinions']} with scout grades · "
            f"{summary['multi_voice']} multi-voice · "
            f"<b>{summary['splits']} split room"
            f"{'s' if summary['splits'] != 1 else ''}</b> · "
            f"leaning up on {summary['leans_up']}, down on "
            f"{summary['leans_down']} · {summary['public_only']} "
            f"public-only (no scout has filed)")
        self._render_tiles(summary)
        self._render_board()
        self._render_reliability(team)
        self._render_splits()
        nxt = []
        if summary['public_only']:
            nxt.append(f"{summary['public_only']} player(s) are "
                       f"public-only — no scout of yours has filed. "
                       f"Cross-check or assign viewings before "
                       f"trusting their public grade.")
        if summary['splits']:
            nxt.append(f"{summary['splits']} split room(s): your "
                       f"scouts disagree by 2+ rungs. That "
                       f"disagreement is information — read both "
                       f"grades before moving the player.")
        if not summary['multi_voice']:
            nxt.append("Nobody has a second voice yet. Cross-check "
                       "top reports to create multi-voice rows.")
        if not nxt:
            nxt.append("Board is covered: multi-voice rows exist "
                       "and no room is split. Keep filing viewings "
                       "as the class develops.")
        self._how.setText(
            "Our grade weights each scout's filed opinion by report "
            "depth and their graded track record (right); public is "
            "the consensus everyone sees. Lean is how far we sit "
            "from public, in grade rungs.<br><br><b>Next:</b> "
            + " ".join(nxt))

    def _render_tiles(self, summary):
        from PySide6.QtWidgets import QFrame
        while self._tiles.count():
            item = self._tiles.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        items = [
            (summary['players'], "On board", TOKENS["text_strong"]),
            (summary['with_opinions'], "With scout grades",
             TOKENS["good"]),
            (summary['multi_voice'], "Multi-voice",
             TOKENS["accent_light"]),
            (summary['splits'], "Split rooms", TOKENS["warn2"]),
            (summary['public_only'], "Public only", TOKENS["danger"]),
        ]
        for value, label, colour in items:
            tile = QFrame()
            tile.setObjectName("tile")
            tv = QVBoxLayout(tile)
            tv.setContentsMargins(12, 6, 12, 6)
            tv.setSpacing(0)
            val = QLabel(str(value))
            style_text(val, colour, 26, 800,
                       extra="background: transparent;")
            val.setAlignment(Qt.AlignCenter)
            tv.addWidget(val)
            lab = QLabel(sentence(label))
            style_text(lab, "muted", 10, 700,
                       extra="background: transparent; "
                             "letter-spacing: 1px;")
            lab.setAlignment(Qt.AlignCenter)
            tv.addWidget(lab)
            self._tiles.addWidget(tile, 1)

    def _visible_rows(self):
        mode = self._filter.currentText()
        if mode == "Split rooms":
            return [r for r in self._rows if r["split"]]
        if mode == "Our leans":
            return [r for r in self._rows
                    if abs(r["lean_rungs"]) >= 1.0]
        if mode == "Multi-voice":
            return [r for r in self._rows if r["n_opinions"] >= 2]
        if mode == "Public only":
            return [r for r in self._rows if r["source"] == "public"]
        return list(self._rows)

    def _render_board(self):
        rows = self._visible_rows()
        # Cap the render, not the board: top 150 of the filtered view
        # (filters reach every split/lean; the full pool is ~1k).
        shown = rows[:150]
        self._board_foot.setText(
            f"Showing {len(shown)} of {len(rows)} in this view "
            f"({len(self._rows)} on the full board). Double-click a "
            f"player to open his card. Grades are filed opinions "
            f"weighted by track record — belief, not sealed truth."
            if rows else
            "Nothing in this view yet. Why: no player matches this "
            "filter — e.g. no split rooms means your scouts agree, "
            "or nobody has a second voice. Next: cross-check top "
            "reports, or switch the filter back to All board.")
        self._board.setRowCount(len(shown))
        for i, r in enumerate(shown):
            voices = " · ".join(
                f"{o.get('scout_name', '?').split()[-1]} {o.get('grade')}"
                for o in r["opinions"]) or "— no scout grade —"
            lean = r["lean_rungs"]
            lean_txt = (f"+{lean:.1f}" if lean > 0.05 else
                        f"{lean:.1f}" if lean < -0.05 else "—")
            delta = r["rank_delta"]
            cells = [
                (str(r["board_rank"]), r["board_rank"]),
                (r["player_name"], None),
                (f"{r['position']} {r['age']}", r["age"]),
                (f"{r['public_grade'] or '?'} (#{r['public_rank']})",
                 r["public_rank"]),
                (r["synthesis_grade"] or "?", r["synthesis_rank"]),
                (lean_txt, lean),
                (voices, None),
                (str(r["spread_rungs"]) if r["n_opinions"] >= 2
                 else "—", r["spread_rungs"]),
                (r["confidence"], None),
                (f"+{delta}" if delta > 0 else str(delta), delta),
            ]
            for c, (text, key) in enumerate(cells):
                item = SortItem(text, key)
                if c not in (1, 6):
                    item.setTextAlignment(Qt.AlignCenter)
                if r["split"] and c in (5, 7, 8):
                    item.setForeground(QColor("#e8b93c"))
                if c == 5 and lean >= 1.0:
                    item.setForeground(QColor("#7bd747"))
                elif c == 5 and lean <= -1.0:
                    item.setForeground(QColor("#e74c3c"))
                self._board.setItem(i, c, item)
            name_item = self._board.item(i, 1)
            _pl = self._by_id.get(str(r["player_id"]))
            if _pl is not None:
                from .base import decorate_player_row, people_table_style
                people_table_style(self._board)
                decorate_player_row(self._board, i, _pl, 1, None, None)
                _pa = self._board.item(i, 2)
                if _pa is not None:
                    from .base import POS_PILL, player_pos
                    _bg, _fg = POS_PILL.get(player_pos(_pl),
                                            ("#263449", "#c7d0e0"))
                    _pa.setData(Qt.UserRole + 2, _bg)
                    _pa.setData(Qt.UserRole + 3, _fg)
            if name_item is not None:
                name_item.setData(Qt.UserRole, r["player_id"])
                name_item.setToolTip(
                    "Double-click to open the player card. Scout grades "
                    "are filed opinions; our grade weights them by "
                    "report depth and each scout's graded track record.")

    def _render_reliability(self, team):
        import scout_synthesis as ss
        rows = ss.reliability_rows(team)
        if not rows:
            self._rel.setRowCount(1)
            item = SortItem(
                "No scouts on staff yet — hire from Staff; their "
                "graded record builds here.", None)
            self._rel.setItem(0, 0, item)
            self._rel.setSpan(0, 0, 1, 7)
            self._rel_note.setText(
                "Reliability grades filed opinions against realized "
                "outcomes (3+ seasons and age 23+, or 26+). Until "
                "then every scout's weight is neutral.")
            return
        self._rel.clearSpans()
        self._rel.setRowCount(len(rows))
        for i, r in enumerate(rows):
            cells = [
                (r["name"], None),
                (f"{r['graded']} · {r['pending']}p" if r["pending"]
                 else str(r["graded"]), r["graded"]),
                (f"{r['mae']:.2f}" if r["mae"] is not None else "—",
                 r["mae"] if r["mae"] is not None else 99),
                (f"{r['bias']:+.2f}" if r["bias"] is not None else "—",
                 r["bias"] if r["bias"] is not None else 0),
                (f"{r['exact_pct']}%" if r["exact_pct"] is not None
                 else "—", r["exact_pct"] or 0),
                (f"{r['within1_pct']}%" if r["within1_pct"] is not None
                 else "—", r["within1_pct"] or 0),
                (f"×{r['weight']:.1f}" if r["weight"] == 1.0 else f"×{r['weight']:.2f}", r["weight"]),
            ]
            for c, (text, key) in enumerate(cells):
                item = SortItem(text, key)
                if c:
                    item.setTextAlignment(Qt.AlignCenter)
                self._rel.setItem(i, c, item)
            from .base import avatar_icon, people_table_style
            from types import SimpleNamespace
            people_table_style(self._rel)
            _sc = self._rel.item(i, 0)
            if _sc is not None:
                _sc.setIcon(avatar_icon(SimpleNamespace(
                    full_name=r["name"], id=f"scout:{r['name']}",
                    primary_position="")))
            if r["history"]:
                last = r["history"][-3:]
                self._rel.item(i, 0).setToolTip(
                    "Recent graded calls: " + "; ".join(
                        f"{h['player']} filed {h['filed']} → "
                        f"{h['outcome']}" for h in last))
        graded_total = sum(r["graded"] for r in rows)
        pending_total = sum(r["pending"] for r in rows)
        self._rel_note.setText(
            f"{graded_total} opinion(s) graded against realized "
            f"outcomes, {pending_total} pending maturity (3+ seasons "
            f"and age 23+, or 26+). MAE is in grade rungs; bias + = "
            f"optimistic. Weight moves the consensus board once a "
            f"scout has 5+ graded calls.")

    def _render_splits(self):
        splits = [r for r in self._rows if r["split"]][:8]
        if not splits:
            multi = [r for r in self._rows if r["n_opinions"] >= 2]
            lines = ["No split rooms right now"
                     + (f" across {len(multi)} multi-voice players — "
                        f"the room agrees." if multi else
                        " — cross-check top reports to get second "
                        "voices on file.")]
            closest = sorted(multi, key=lambda r: -r["spread_rungs"])[:5]
            if closest:
                lines.append("<b>Closest disagreements:</b>")
                for r in closest:
                    voices = ", ".join(
                        f"{o.get('scout_name', '?')} {o.get('grade')}"
                        for o in r["opinions"])
                    lines.append(
                        f"<b>{r['player_name']}</b> — {voices} "
                        f"(spread {r['spread_rungs']} rung(s), "
                        f"synthesis {r['synthesis_grade']})")
            else:
                public = [r for r in self._rows
                          if r["source"] == "public"][:5]
                if public:
                    lines.append(
                        "<b>First cross-check targets</b> (public "
                        "grade only, no voice of yours):")
                    for r in public:
                        lines.append(
                            f"<b>{r['player_name']}</b> "
                            f"({r['position']} {r['age']}) — public "
                            f"{r['public_grade']} (#{r['public_rank']})")
            self._splits.setText("<br><br>".join(lines))
            return
        lines = []
        for r in splits:
            voices = ", ".join(
                f"{o.get('scout_name', '?')} {o.get('grade')}"
                for o in r["opinions"])
            lines.append(
                f"<b>{r['player_name']}</b> ({r['position']} "
                f"{r['age']}) — {voices}. Synthesis "
                f"{r['synthesis_grade']} vs public "
                f"{r['public_grade']}.")
        self._splits.setText("<br><br>".join(lines))
