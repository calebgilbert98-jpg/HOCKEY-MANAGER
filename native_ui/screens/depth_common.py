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
    pos = getattr(p, "primary_position", None) or getattr(p, "position", "?")
    v = str(getattr(pos, "value", pos) or "?")
    return {"CENTER": "C", "LEFT_WING": "LW", "RIGHT_WING": "RW",
            "LEFT_DEFENSE": "LD", "RIGHT_DEFENSE": "RD",
            "GOALIE": "G"}.get(v.upper(), v)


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
    t._stretch_col = stretch_col
    if 0 <= stretch_col < len(headers):
        t.horizontalHeader().setSectionResizeMode(
            stretch_col, QHeaderView.Stretch)
    if tooltip:
        t.setToolTip(tooltip)
    return t


def fill_table(t, rows):
    t.setSortingEnabled(False)
    t.setRowCount(len(rows))
    for i, row in enumerate(rows):
        for c, val in enumerate(row):
            item = QTableWidgetItem(str(val))
            if c > 0:
                item.setTextAlignment(Qt.AlignCenter)
            t.setItem(i, c, item)
    t.setSortingEnabled(True)
    # Non-stretch columns size to their content (capped); the
    # stretch column takes the rest. Rows stay at TABLE_ROW_H.
    stretch = getattr(t, "_stretch_col", 1)
    for c in range(t.columnCount()):
        if c == stretch:
            continue
        t.resizeColumnToContents(c)
        if t.columnWidth(c) > 220:
            t.setColumnWidth(c, 220)
