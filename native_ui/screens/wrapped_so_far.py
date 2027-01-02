"""Season Wrapped before the season is over: the story so far. Your
men, every game, the nights that stand out, and how the months and the
opponents have treated you. The cards themselves come at the end."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QScrollArea,
    QVBoxLayout, QWidget,
)

from native_ui.theme import TOKENS, style_text
from ..widgets.season_strip import SeasonStrip, StarCard, games_of
from .base import SortItem, head_like_column, make_table, team_icon
from .systems_common import fit_rows


def nights_of(name, results):
    """[(month, other club, goals, against, "W"/"L"/"OTL", text)]."""
    def club(v):
        return getattr(v, "team_name", v)
    rows = [r for r in results if name in (
        club(r.get("home_team")), club(r.get("away_team")))]
    out = []
    for r, (text, _margin, kind) in zip(rows, games_of(name, rows)):
        home = club(r.get("home_team")) == name
        us, them = (int(r.get(k, 0) or 0) for k in (
            ("home_score", "away_score") if home
            else ("away_score", "home_score")))
        day = r.get("date")
        out.append((f"{day:%B}" if hasattr(day, "day") else "",
                    club(r.get("away_team" if home else "home_team")),
                    us, them, kind, text))
    return out


def _longest(nights, wins):
    """(length, first, last) of the longest run of wins, or without."""
    best, start = (0, None, None), 0
    for i, g in enumerate(nights):
        if (g[4] == "W") != wins:
            start = i + 1
        elif i + 1 - start > best[0]:
            best = (i + 1 - start, nights[start], g)
    return best


def moments(nights):
    """(title, big figure, words, tone, club) of the nights that stand
    out. Nothing is said that did not happen."""
    def score(g):
        return f"{g[2]}-{g[3]}"

    def cap(text):
        return text.replace(": ", ", ", 1)
    out = []
    wins = [g for g in nights if g[4] == "W"]
    losses = [g for g in nights if g[4] != "W"]
    if wins:
        g = max(wins, key=lambda g: (g[2] - g[3], g[2]))
        out.append(("Best night", score(g), cap(g[5]), "good", g[1]))
    if losses:
        g = max(losses, key=lambda g: (g[3] - g[2], g[3]))
        out.append(("Worst night", score(g), cap(g[5]), "danger", g[1]))
    if nights:
        g = max(nights, key=lambda g: g[2] + g[3])
        out.append(("Wildest game", f"{g[2] + g[3]} goals", cap(g[5]),
                    "gold", g[1]))
    for won, title, tone in ((True, "Longest winning run", "good"),
                             (False, "Longest run without a win",
                              "danger")):
        n, first, last = _longest(nights, won)
        if n > 1:
            out.append((title, f"{n} games",
                        f"From {first[5].split(':')[0]} to "
                        f"{last[5].split(':')[0]}", tone, None))
    late = [g for g in nights if "overtime" in g[5]]
    if late:
        won = sum(g[4] == "W" for g in late)
        out.append(("Past sixty minutes", f"{won} of {len(late)}",
                    "won in overtime or the shootout", "text", None))
    return out


def tally(nights, by):
    """Group the games: {key: [won, lost, lost late, for, against]}."""
    out = {}
    for g in nights:
        row = out.setdefault(g[by], [0, 0, 0, 0, 0])
        row[("W", "L", "OTL").index(g[4])] += 1
        row[3] += g[2]
        row[4] += g[3]
    return out


def _share(row):
    return (2 * row[0] + row[2]) / (2 * max(1, sum(row[:3])))


def _moment_card(title, figure, words, tone, club):
    card = QFrame()
    card.setObjectName("tile")
    row = QHBoxLayout(card)
    row.setContentsMargins(14, 10, 14, 10)
    col = QVBoxLayout()
    col.setSpacing(1)
    for text, t, size, weight in ((title, "muted", 12, 600),
                                  (figure, tone, 24, 800),
                                  (words, "text_soft", 12, 500)):
        lab = QLabel(text)
        lab.setWordWrap(True)
        style_text(lab, t, size, weight)
        col.addWidget(lab)
    row.addLayout(col, 1)
    icon = team_icon(club, size=44) if club else None
    if icon:
        crest = QLabel()
        crest.setPixmap(icon.pixmap(44, 44))
        row.addWidget(crest, 0, Qt.AlignVCenter)
    return card


def _table(title, head, rows):
    """rows: (name, tally row, club for the crest or None)."""
    box = QFrame()
    box.setObjectName("tile")
    lay = QVBoxLayout(box)
    lay.setContentsMargins(12, 8, 12, 10)
    lab = QLabel(title)
    style_text(lab, "text_strong", 15, 700)
    lay.addWidget(lab)
    table = make_table([head, "Record", "Goals", "Against"],
                       [180, 90, 64, 72], sortable=False)
    table._keep_stretch = True
    table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
    table.setRowCount(len(rows))
    for i, (name, row, club) in enumerate(rows):
        cells = [SortItem(name),
                 SortItem("-".join(str(x) for x in row[:3])),
                 SortItem(str(row[3])), SortItem(str(row[4]))]
        icon = team_icon(club) if club else None
        if icon:
            cells[0].setIcon(icon)
        share = _share(row)
        cells[1].setForeground(QColor(TOKENS[
            "good" if share > 0.6 else "danger" if share < 0.4
            else "text"]))
        for c, item in enumerate(cells):
            if c:
                item.setTextAlignment(Qt.AlignCenter)
            table.setItem(i, c, item)
    head_like_column(table)
    fit_rows(table)
    lay.addWidget(table)
    lay.addStretch()
    return box


class SoFar(QScrollArea):
    def __init__(self, team, results, open_player, parent=None):
        super().__init__(parent)
        from .season_summary import SeasonSummaryScreen as Summary
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(10)
        self.setWidget(host)
        nights = nights_of(team.team_name, results)
        games = games_of(team.team_name, results)
        head = QLabel("The season so far")
        style_text(head, "text_strong", 20, 800)
        lay.addWidget(head)
        line = QLabel(
            f"{team.team_name}, {len(nights)} games in. "
            f"{Summary._run_words(games)} Your cards are dealt when the "
            "season ends.")
        line.setWordWrap(True)
        style_text(line, "text_soft", 13)
        lay.addWidget(line)
        stars = QHBoxLayout()
        stars.setSpacing(10)
        for star in Summary._stars(team):
            card = StarCard(*star)
            card.clicked.connect(open_player)
            stars.addWidget(card, 1)
        lay.addLayout(stars)
        strip = SeasonStrip()
        strip.show_games(games)
        lay.addWidget(strip)
        grid = QGridLayout()
        grid.setSpacing(10)
        for i, m in enumerate(moments(nights)):
            grid.addWidget(_moment_card(*m), i // 3, i % 3)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        lay.addLayout(grid)
        clubs = sorted(tally(nights, 1).items(),
                       key=lambda kv: (-_share(kv[1]), -sum(kv[1][:3])))
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(_table("Month by month", "Month", [
            (k, v, None) for k, v in tally(nights, 0).items()]), 1)
        row.addWidget(_table("You have their number", "Club", [
            (k, v, k) for k, v in clubs if _share(v) > 0.5][:6]), 1)
        row.addWidget(_table("They have yours", "Club", [
            (k, v, k) for k, v in reversed(clubs)
            if _share(v) <= 0.5][:6]), 1)
        lay.addLayout(row)
        lay.addStretch()
