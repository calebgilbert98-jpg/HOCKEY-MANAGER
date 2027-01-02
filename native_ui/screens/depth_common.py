"""Shared helpers for the beta7 depth screens (almanac / onboarding /
player editor / async MP). New file, lane 3; existing screens untouched.
"""
from PySide6.QtWidgets import (QTableWidget, QTableWidgetItem,
                               QAbstractItemView, QHeaderView)
from PySide6.QtCore import Qt

from native_ui.theme import TABLE_ROW_H


def gm_of(game):
    return getattr(game, "game_manager", None) or game


def league_of(game):
    gm = gm_of(game)
    return getattr(gm, "league", None) or getattr(game, "league", None)


def user_team_of(game):
    gm = gm_of(game)
    return getattr(gm, "user_team", None) or getattr(game, "user_team", None)


def history_of(game):
    """LeagueHistory, creating+attaching one if the career has none yet
    (fresh careers only got one at season end / load; the seeded record
    book should be browsable from day one)."""
    gm = gm_of(game)
    hist = getattr(gm, "league_history", None) or getattr(
        game, "league_history", None)
    if hist is None:
        try:
            from league_history import LeagueHistory
            hist = LeagueHistory()
            gm.league_history = hist
        except Exception:
            hist = None
    return hist


def nhl_teams(game):
    league = league_of(game)
    teams = list(getattr(league, "teams", None) or [])
    nhl = [t for t in teams
           if str(getattr(t, "league_name", "") or "")
           in ("", "National Hockey League")]
    return nhl or teams


def all_players(game):
    out = []
    for t in nhl_teams(game):
        for p in list(getattr(t, "roster", None) or []):
            out.append((p, getattr(t, "team_name", "")))
    league = league_of(game)
    for p in list(getattr(league, "free_agents", None) or []):
        out.append((p, "Free Agent"))
    return out


def pos_label(p):
    from .base import player_pos
    return player_pos(p)


def make_table(headers, stretch_col=1, tooltip=""):
    t = QTableWidget()
    t.setColumnCount(len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setEditTriggers(QTableWidget.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setAlternatingRowColors(True)
    # Beta14 lane D: shared table density (theme owns font/header).
    # Single-line elided cells like every other table -- word-wrap
    # made Almanac rows 3-4 lines tall and squeezed name columns
    # to "A... Li..." while numeric columns sat at default width.
    t.verticalHeader().setVisible(False)
    t.verticalHeader().setDefaultSectionSize(TABLE_ROW_H)
    t.setWordWrap(False)
    # Lane B: no giant stretch column; shared capped/distributed
    # layout (stretch_col kept for call-site compatibility).
    t._stretch_col = -1
    from .base import apply_table_layout, people_table_style, PillDelegate
    apply_table_layout(t)
    people_table_style(t)
    t.verticalHeader().setDefaultSectionSize(30)
    t.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    t.setVerticalScrollMode(t.__class__.ScrollMode.ScrollPerPixel)
    t.setItemDelegate(PillDelegate(t))
    if tooltip:
        t.setToolTip(tooltip)
    return t


# Columns of names, which line up on the left however short they are.
_NAMES = {"TEAM", "CLUB", "HOME", "AWAY", "CHAMPION", "RUNNER-UP", "WINNER"}


def fill_table(t, rows):
    t.setSortingEnabled(False)
    headers = [(t.horizontalHeaderItem(c).text().upper()
                if t.horizontalHeaderItem(c) else "")
               for c in range(t.columnCount())]
    t.setRowCount(len(rows))
    for i, row in enumerate(rows):
        for c, val in enumerate(row):
            # retained player object cell -> people-row identity
            if hasattr(val, "full_name"):
                item = QTableWidgetItem(str(val.full_name))
                item.setData(Qt.UserRole + 9, val)
            else:
                item = QTableWidgetItem(str(val))
            words = isinstance(val, str) and len(val) > 7 \
                and val[0].isalpha()
            if c > 0 and not words and headers[c] not in _NAMES:
                item.setTextAlignment(Qt.AlignCenter)
            t.setItem(i, c, item)
    t.setSortingEnabled(True)
    from .base import decorate_player_row
    # Identity by header: team discs, bold names, gold champions --
    # plain text rows were the almanac/history lifeless look.
    from PySide6.QtGui import QFont
    from native_ui.skin import QColor
    from .base import team_icon
    for r in range(t.rowCount()):
        for c, h in enumerate(headers):
            it = t.item(r, c)
            if it is None or not it.text() or it.text() == "—":
                continue
            if h in ("TEAM", "CHAMPION", "RUNNER-UP", "CLUB",
                     "FRANCHISE", "PRESIDENTS' TROPHY"):
                icon = team_icon(it.text(), 24)
                if icon is not None:
                    it.setIcon(icon)
                _f = QFont(); _f.setBold(True); it.setFont(_f)
                if h == "CHAMPION":
                    it.setForeground(QColor("#e8b34b"))
            elif h in ("PLAYER", "HOLDER", "WINNER", "NAME", "GM",
                       "CONN SMYTHE", "ART ROSS"):
                _f = QFont(); _f.setBold(True); it.setFont(_f)
                if h in ("WINNER", "CONN SMYTHE"):
                    it.setForeground(QColor("#e8b34b"))
            elif h in ("PTS", "VALUE", "POINTS"):
                _f = QFont(); _f.setBold(True); it.setFont(_f)
    pos_c = next((c for c, h in enumerate(headers)
                  if h in ("POS", "POSITION")), None)
    ovr_c = next((c for c, h in enumerate(headers)
                  if h in ("OVR", "OVERALL")), None)
    for r in range(t.rowCount()):
        player = None; name_c = None
        for c in range(t.columnCount()):
            it = t.item(r, c)
            if it is not None and it.data(Qt.UserRole + 9) is not None:
                player = it.data(Qt.UserRole + 9); name_c = c; break
        if player is not None or pos_c is not None or ovr_c is not None:
            decorate_player_row(t, r, player, name_c, pos_c, ovr_c)
    # Last, so discs, faces and bold names count: columns fit their
    # content, up to a limit.
    for c in range(t.columnCount()):
        t.resizeColumnToContents(c)
        cap = 248 if c == 1 or headers[c] in _NAMES | {"PLAYER"} else 180
        if t.columnWidth(c) > cap:
            t.setColumnWidth(c, cap)
