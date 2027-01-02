"""Systems: Discipline List (read-only).

The league-wide DoPS ledger: who's suspended right now (games
remaining) and each club's season suspension history. Reads
Player.suspension_games_remaining and the controversy_history
suspension events (the same source the year-end Discipline Report
reads).
"""
from PySide6.QtWidgets import (QLabel, QFrame, QHeaderView, QVBoxLayout,
                               QHBoxLayout)

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont

from .availability_rows import availability_row
from .base import (BaseScreen, SortItem, avatar_icon, decorate_player_row,
                   head_like_column, make_table, pill_label, team_icon)
from .systems_common import (league_of, tone_color, explainer_label,
                             section_title, no_game_label, clear_layout,
                             player_name, pos_short, user_team,
                             systems_nav_bar, fit_rows,
                             add_scroll_content)
from native_ui.skin import QColor
from native_ui.theme import TOKENS, style_text
from native_ui.hub_widgets_data import _ordinal as ordinal


class SystemsDisciplineScreen(BaseScreen):
    """Discipline List -- the league DoPS ledger."""

    title = "Discipline"

    def _open_player(self, player):
        try:
            self.main_window.show_player(player)
        except Exception:
            pass

    def _build_body(self):
        self._layout.addLayout(systems_nav_bar(self))
        self._content = add_scroll_content(self)
        self.refresh()

    def refresh(self):
        content = getattr(self, "_content", None)
        if content is None:
            return
        clear_layout(content)
        league = league_of(self.game)
        if league is None:
            content.addWidget(no_game_label())
            content.addStretch()
            return

        active, history = [], {}
        # A rap sheet is this season's; it follows the man to a new club.
        opened = f"{int(getattr(league, 'season_year', 0) or 0)}-07-01"
        for team in list(getattr(league, "teams", None) or []):
            tname = str(getattr(team, "team_name", "?"))
            for p in list(getattr(team, "roster", None) or []):
                try:
                    rem = int(getattr(p, "suspension_games_remaining",
                                      0) or 0)
                except (TypeError, ValueError):
                    rem = 0
                if rem > 0:
                    active.append({"name": player_name(p), "team": tname,
                                   "games": rem, "player": p,
                                   "reason": str(getattr(
                                       p, "suspension_reason", "")
                                       or "").strip()})
                susp_evs = []
                for e in (getattr(p, "controversy_history", None) or []):
                    if not isinstance(e, dict):
                        continue
                    if str(e.get("type", "") or "").lower() == "suspension" \
                            and str(e.get("date", "") or "")[:10] >= opened:
                        susp_evs.append(e)
                if susp_evs:
                    latest = susp_evs[-1]
                    history.setdefault(tname, []).append({
                        "name": player_name(p), "player": p,
                        "count": len(susp_evs),
                        "desc": str(latest.get("description", "") or ""
                                    ).strip()[:90],
                        "date": str(latest.get("date", "") or ""),
                    })
        active.sort(key=lambda a: -a["games"])

        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(self._box_card(), 3)
        side = QVBoxLayout()
        side.setSpacing(12)
        side.addWidget(self._clubs_card(league))
        quiet, _lay = self._tile("Suspensions", "Nobody in the league is "
                                "suspended" + (
                                    ", and nobody has been this season."
                                    if not history else " right now."))
        quiet.setVisible(not active)
        side.addWidget(quiet)
        side.addStretch()
        row.addLayout(side, 2)
        content.addLayout(row)

        # --- Serving suspensions right now ---
        if active:
            content.addWidget(section_title("Suspended right now"))
        for a in active:
            ban = ("Major ban" if a["games"] >= 14 else
                   "Long ban" if a["games"] >= 4 else "Short ban")
            content.addWidget(availability_row(
                a["player"], team_name=a["team"],
                headline=a["reason"] or "Suspended",
                detail=a["team"], remaining=a["games"],
                severity_text=ban, on_name=self._open_player))

        # --- Season rap sheet ---
        hist = [{"team": t,
                 "entries": sorted(v, key=lambda e: -e["count"])[:6]}
                for t, v in sorted(history.items())]
        if hist:
            content.addWidget(section_title("Suspensions this season"))
        for h in hist:
            from native_ui.team_colors import colors as _tc
            tc = _tc(h["team"])
            card = QFrame()
            card.setObjectName("tile")
            card.setStyleSheet(
                "QFrame#tile{border-left:4px solid %s;}" % tc["primary"])
            cl = QVBoxLayout(card)
            ct = QLabel(h["team"])
            ct.setObjectName("tile-title")
            cl.addWidget(ct)
            for e in h["entries"]:
                line_row = QHBoxLayout()
                line_row.setSpacing(8)
                face = QLabel()
                face.setPixmap(avatar_icon(e["player"], tc, 26)
                               .pixmap(26, 26))
                line_row.addWidget(face, 0, Qt.AlignVCenter)
                line = QLabel(e["name"])
                style_text(line, "text", 13, 700,
                           extra="background: transparent;")
                line_row.addWidget(line)
                if e["count"] > 1:
                    line_row.addWidget(pill_label(
                        "repeat \u00d7%d" % e["count"],
                        "#713f12", "#fde68a"))
                line_row.addStretch(1)
                cl.addLayout(line_row)
                detail = f"{e['desc']}" + (
                    f"  \u00b7  {e['date']}" if e["date"] else "")
                dl = QLabel(detail)
                dl.setObjectName("tile-sub")
                dl.setWordWrap(True)
                cl.addWidget(dl)
            content.addWidget(card)

        content.addStretch()

    @staticmethod
    def _tile(title, words):
        frame = QFrame()
        frame.setObjectName("tile")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(14, 10, 14, 12)
        lay.setSpacing(6)
        lay.addWidget(section_title(title))
        lay.addWidget(explainer_label(words))
        return frame, lay

    def _box_card(self):
        """Your men by time in the box."""
        team = user_team(self.game)
        men = sorted(getattr(team, "roster", None) or [],
                     key=lambda p: -_minutes(p))
        total = sum(map(_minutes, getattr(team, "roster", None) or []))
        frame, lay = self._tile(
            "Your time in the box",
            f"{total} penalty minutes this season. Every two of them is a "
            "power play for the other side.")
        table = make_table(
            ["Player", "Pos", "GP", "PIM", "A game", "Suspended"],
            [210, 52, 48, 56, 64, 96])
        table._keep_stretch = True
        table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.Stretch)
        table.setSortingEnabled(False)
        table.setRowCount(len(men))
        for i, p in enumerate(men):
            games = int(getattr(getattr(p, "stats", None), "games_played",
                                0) or 0)
            pim = _minutes(p)
            bans = sum(1 for e in getattr(p, "controversy_history", None) or ()
                       if isinstance(e, dict) and str(
                           e.get("type", "")).lower() == "suspension")
            name = SortItem(player_name(p))
            name.setData(Qt.UserRole + 1, p)
            table.setItem(i, 0, name)
            each = pim / games if games else 0.0
            for c, (text, key) in enumerate((
                    (pos_short(p), None), (str(games), games),
                    (str(pim), pim), (f"{each:.1f}", each),
                    ("Never" if not bans else
                     "Once" if bans == 1 else f"{bans} times", bans)), 1):
                item = SortItem(text, key)
                item.setTextAlignment(Qt.AlignCenter)
                if c == 4 and each >= 2:
                    item.setForeground(QColor(tone_color("red")))
                table.setItem(i, c, item)
            decorate_player_row(table, i, p, 0, pos_col=1)
        head_like_column(table)
        table.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
        table.setSortingEnabled(True)
        table.cellClicked.connect(
            lambda r, c: self._open_player(
                table.item(r, 0).data(Qt.UserRole + 1)) if c == 0 else None)
        fit_rows(table)
        lay.addWidget(table)
        return frame

    def _clubs_card(self, league):
        """The league's clubs by penalty minutes a game, yours marked."""
        mine = getattr(user_team(self.game), "team_name", "")
        rows = []
        for t in getattr(league, "teams", None) or []:
            played = sum(int(getattr(t, k, 0) or 0)
                         for k in ("wins", "losses", "ot_losses"))
            if played:
                rows.append((sum(map(
                    _minutes, getattr(t, "roster", None) or [])) / played,
                    str(getattr(t, "team_name", "?"))))
        rows.sort(reverse=True)
        place = next((i for i, r in enumerate(rows) if r[1] == mine), None)
        frame, lay = self._tile(
            "Around the league",
            "No games played yet." if not rows else
            "Penalty minutes a game, most first." if place is None else
            f"You are {ordinal(place + 1)} of {len(rows)} for penalty "
            "minutes a game, counting the men on each roster now.")
        shown = list(enumerate(rows))[:8]
        if place is not None and place >= 8:
            shown = shown[:7] + [(place, rows[place])]
        table = make_table(["", "Club", "A game"], [36, 200, 64],
                           sortable=False)
        table._keep_stretch = True
        table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.Stretch)
        table.setRowCount(len(shown))
        for i, (rank, (each, name)) in enumerate(shown):
            club = SortItem(name)
            icon = team_icon(name)
            if icon is not None:
                club.setIcon(icon)
            cells = (SortItem(str(rank + 1)), club, SortItem(f"{each:.1f}"))
            for c, item in enumerate(cells):
                if c != 1:
                    item.setTextAlignment(Qt.AlignCenter)
                if name == mine:
                    font = QFont()
                    font.setBold(True)
                    item.setFont(font)
                    item.setForeground(QColor(TOKENS["accent"]))
                table.setItem(i, c, item)
        head_like_column(table)
        fit_rows(table)
        table.setVisible(bool(shown))
        lay.addWidget(table)
        return frame


def _minutes(p):
    return int(getattr(getattr(p, "stats", None), "penalty_minutes", 0) or 0)
