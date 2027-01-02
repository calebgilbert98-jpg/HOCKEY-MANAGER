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
from native_ui.screens.base import SortItem, clear_layout
from native_ui.screens.history_book import man_row
from native_ui.screens.tactics_boards import text, tile
from native_ui.theme import TOKENS, style_text

_FILTERS = ("Everyone", "Scouts disagree", "We see him differently",
            "Two scouts or more", "Nobody has seen him")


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
        self._cross_btn = QPushButton("Get second opinions")
        self._cross_btn.setObjectName("primary-btn")
        self._cross_btn.setCursor(Qt.PointingHandCursor)
        self._cross_btn.setToolTip(
            "Sends a second scout to see the men only one has seen.")
        self._cross_btn.clicked.connect(self._cross_check)
        controls.addWidget(self._cross_btn)
        self._result = QLabel("")
        style_text(self._result, "muted2", 11)
        controls.addWidget(self._result, 1)
        layout.addLayout(controls)

        cols = QHBoxLayout()
        cols.setSpacing(8)
        board_box = QGroupBox("The draft as your scouts see it")
        board_layout = QVBoxLayout(board_box)
        self._board = QTableWidget()
        self._board.setColumnCount(7)
        self._board.setHorizontalHeaderLabels(
            ["#", "Player", "Pos", "Public", "Ours", "Ours is",
             "Who said what"])
        self._board.setEditTriggers(QTableWidget.NoEditTriggers)
        self._board.setSelectionBehavior(QTableWidget.SelectRows)
        self._board.setAlternatingRowColors(True)
        self._board.verticalHeader().setVisible(False)
        self._board.verticalHeader().setDefaultSectionSize(24)
        hdr = self._board.horizontalHeader()
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        for c, w in ((0, 40), (2, 60), (3, 76), (4, 48), (5, 76),
                     (6, 170)):
            hdr.setSectionResizeMode(c, QHeaderView.Interactive)
            self._board.setColumnWidth(c, w)
        self._board.cellDoubleClicked.connect(self._open_row)
        board_layout.addWidget(self._board, 1)
        self._board_foot = QLabel("")
        self._board_foot.setWordWrap(True)
        style_text(self._board_foot, "muted2", 11)
        board_layout.addWidget(self._board_foot)
        cols.addWidget(board_box, 9)

        right = QVBoxLayout()
        right.setSpacing(8)
        self._side = QVBoxLayout()
        self._side.setSpacing(8)
        right.addLayout(self._side)
        self._how = QLabel("")
        self._how.setWordWrap(True)
        self._how.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        style_text(self._how, "muted", 12)
        right.addWidget(self._how)
        right.addStretch(1)
        cols.addLayout(right, 4)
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
                f"{res['filed']} new second "
                f"opinion{'s' if res['filed'] != 1 else ''}: "
                + ", ".join(res["players"][:4])
                + ("…" if len(res["players"]) > 4 else ""))
        else:
            self._result.setText(
                "Nobody to send: every man you follow has three opinions "
                "already, or you have no scouts.")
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
            self._how.setText("No club loaded.")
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
        self._render_tiles(summary)
        self._render_board()
        clear_layout(self._side)
        self._render_splits()
        self._render_reliability(team)
        if summary["splits"]:
            nxt = ("see the men your scouts disagree on yourself, or send "
                   "a third scout.")
        elif summary["multi_voice"]:
            nxt = "send scouts to the men nobody of yours has seen."
        else:
            nxt = "get second opinions on the men at the top."
        self._how.setText("Next: " + nxt)

    def _render_tiles(self, summary):
        from PySide6.QtWidgets import QFrame
        while self._tiles.count():
            item = self._tiles.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        items = [
            (summary['players'], "On the board", TOKENS["text_strong"]),
            (summary['with_opinions'], "Seen by your scouts",
             TOKENS["good"]),
            (summary['multi_voice'], "Seen by two or more",
             TOKENS["accent_light"]),
            (summary['splits'], "Your scouts disagree on", TOKENS["warn2"]),
            (summary['public_only'], "Nobody has seen", TOKENS["muted"]),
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
        if mode == _FILTERS[1]:
            return [r for r in self._rows if r["split"]]
        if mode == _FILTERS[2]:
            return [r for r in self._rows
                    if abs(r["lean_rungs"]) >= 1.0]
        if mode == _FILTERS[3]:
            return [r for r in self._rows if r["n_opinions"] >= 2]
        if mode == _FILTERS[4]:
            return [r for r in self._rows if r["source"] == "public"]
        return list(self._rows)

    def _render_board(self):
        rows = self._visible_rows()
        # Cap the render, not the board: top 150 of the filtered view
        # (filters reach every split/lean; the full pool is ~1k).
        shown = rows[:150]
        self._board_foot.setText(
            f"Showing {len(shown)} of {len(rows)}. Double-click a man to "
            "open his card."
            if rows else
            "Nobody here. Get second opinions, or show everyone.")
        self._board.setRowCount(len(shown))
        for i, r in enumerate(shown):
            voices = " · ".join(
                f"{o.get('scout_name', '?').split()[-1]} {o.get('grade')}"
                for o in r["opinions"]) or "Nobody yet"
            lean = r["lean_rungs"]
            steps = abs(int(round(lean)))
            lean_txt = ("Same" if not steps else
                        f"{steps} {'higher' if lean > 0 else 'lower'}")
            cells = [
                (str(r["board_rank"]), r["board_rank"]),
                (r["player_name"], None),
                (f"{r['position']} {r['age']}", r["age"]),
                (f"{r['public_grade'] or '?'} (#{r['public_rank']})",
                 r["public_rank"]),
                (r["synthesis_grade"] or "?", r["synthesis_rank"]),
                (lean_txt if r["n_opinions"] else "", lean),
                (voices, None),
            ]
            for c, (word, key) in enumerate(cells):
                item = SortItem(word, key)
                if c not in (1, 6):
                    item.setTextAlignment(Qt.AlignCenter)
                if r["split"] and c == 6:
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
                    "Double-click to open his card. A scout who has been "
                    "right before counts for more in our grade.")

    def _render_reliability(self, team):
        """Who has been right: each scout, his face and his record."""
        import scout_synthesis as ss
        from types import SimpleNamespace
        box, lay = tile("How often your scouts are right",
                        "We only know once a player is 23 or older. A scout "
                        "who has been right counts for more.")
        rows = ss.reliability_rows(team)
        if not rows:
            lay.addWidget(text("You have no scouts. Hire some on the Staff "
                               "page.", "text_soft"))
        for r in rows:
            right = r["within1_pct"]
            if right is None:
                line, tone = f"{r['pending']} calls still open", "muted"
            else:
                bias = r["bias"] or 0
                line = (f"Close on {right}% of {r['graded']} calls"
                        + (", usually too high" if bias >= 0.5 else
                           ", usually too low" if bias <= -0.5 else ""))
                tone = ("good" if right >= 70 else
                        "warn" if right >= 45 else "danger")
            who = SimpleNamespace(full_name=r["name"], role="scout",
                                  id=f"scout:{r['name']}",
                                  primary_position="")
            row = man_row(who, line, tone, lambda _p: None, size=36)
            if r["history"]:
                row.setToolTip("Lately: " + "; ".join(
                    f"{h['player']}, said {h['filed']}, became "
                    f"{h['outcome']}" for h in r["history"][-3:]))
            lay.addWidget(row)
        self._side.addWidget(box)

    def _render_splits(self):
        """The men your scouts cannot agree on, with each one's grade."""
        box, lay = tile("Where your scouts disagree")
        splits = [r for r in self._rows if r["split"]][:5]
        if not splits:
            lay.addWidget(text(
                "They see every player about the same."
                if any(r["n_opinions"] >= 2 for r in self._rows) else
                "No player has been seen by two of your scouts yet.",
                "text_soft"))
        for r in splits:
            said = ", ".join(f"{o.get('scout_name', '?')} {o.get('grade')}"
                             for o in r["opinions"])
            p = self._by_id.get(str(r["player_id"]))
            if p is None:
                lay.addWidget(text(f"{r['player_name']}: {said}"))
                continue
            row = man_row(p, said, "warn", self._show, size=40)
            row.setToolTip(f"We have him at {r['synthesis_grade']}, the "
                           f"public list at {r['public_grade']}.")
            lay.addWidget(row)
        self._side.addWidget(box)

    def _show(self, player):
        show = getattr(self.main_window, "show_player", None)
        if callable(show):
            show(player)
