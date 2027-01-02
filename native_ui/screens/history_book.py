"""The record book: each club's records, who set them, and the man on the
roster closest to taking them. And the road to the Hall of Fame."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QProgressBar, QVBoxLayout,
    QWidget,
)

from league_history import (
    HOF_GOALIE_WINS, HOF_GOALS, HOF_POINTS, career_totals)
from native_ui.theme import TOKENS, style_text
from .base import avatar_icon, clear_layout, left_click, player_pos

SEASON = [("season_records", "points", "Points", False),
          ("season_records", "goals", "Goals", False),
          ("season_records", "assists", "Assists", False),
          ("goalie_season_records", "wins", "Wins in net", True),
          ("goalie_season_records", "shutouts", "Shutouts", True)]
CAREER = [("career_records", "points", "Points", False),
          ("career_records", "goals", "Goals", False),
          ("career_records", "assists", "Assists", False),
          ("career_records", "games", "Games", False),
          ("goalie_career_records", "wins", "Wins in net", True),
          ("goalie_career_records", "shutouts", "Shutouts", True)]


def this_season(p, cat):
    """His regular season so far. Shared `stats` hold the playoffs too."""
    def n(key):
        return max(0, int(getattr(getattr(p, "stats", None), key, 0) or 0)
                   - int(getattr(getattr(p, "playoff_stats", None), key, 0)
                         or 0))
    if cat == "points":
        return n("goals") + n("assists")
    return n("games_played" if cat == "games" else cat)


def chase(book, team, store, cat, in_net):
    """(record, player closest to it, his number) for one record. The
    career ones count what he has done for this club."""
    record = (getattr(book, store, None) or {}).get(
        team.team_name, {}).get(cat)
    done = (getattr(book, "franchise_career", None) or {}).get(
        team.team_name, {}) if "career" in store else {}
    best, top = None, 0
    for p in getattr(team, "roster", None) or []:
        if (player_pos(p) == "G") != in_net:
            continue
        v = this_season(p, cat) + int(
            (done.get(str(getattr(p, "id", ""))) or {}).get(cat, 0) or 0)
        if v > top:
            best, top = p, v
    return record, best, top


def chase_words(record, man, now, left):
    """Where he is against the record. `left`: games still to play in a
    season, None for a career."""
    old = int(record["value"])
    if now > old:
        return f"Has broken it, by {now - old}", "gold"
    if now == old:
        return "Level with the record", "gold"
    gap = old - now
    if left == 0:
        return f"Finished {gap} short", "muted"
    if left is not None:
        played = max(1, this_season(man, "games"))
        pace = now + now / played * left
        if pace > old:
            return f"{gap} short, on pace to break it", "good"
        return (f"{gap} short with {left} game{'s' * (left != 1)} left",
                "text_soft")
    return f"{gap:,} short", "text_soft"


def hall_bar(p):
    """(share of the way in, in words) by whichever mark he is nearest."""
    c = career_totals(p)
    marks = [("wins", HOF_GOALIE_WINS)] if player_pos(p) == "G" else [
        ("points", HOF_POINTS), ("goals", HOF_GOALS)]
    share, key, need = max((c.get(k, 0) / n, k, n) for k, n in marks)
    return share, f"{int(c.get(key, 0)):,} of {need:,} {key}"


def bar(share, tone="accent"):
    b = QProgressBar()
    b.setRange(0, 1000)
    b.setValue(int(max(0.0, min(1.0, share)) * 1000))
    b.setTextVisible(False)
    b.setFixedHeight(6)
    b.setStyleSheet(
        f"QProgressBar {{ background: {TOKENS['surface_alt']}; border: 0;"
        " border-radius: 3px; } QProgressBar::chunk { background: "
        f"{TOKENS[tone]}; border-radius: 3px; }}")
    return b


def man_row(p, line, tone, open_player, size=44):
    holder = QWidget()
    holder.setCursor(Qt.PointingHandCursor)
    row = QHBoxLayout(holder)
    row.setContentsMargins(0, 2, 0, 0)
    row.setSpacing(10)
    face = QLabel()
    face.setPixmap(avatar_icon(p, size=size).pixmap(size, size))
    row.addWidget(face)
    words = QVBoxLayout()
    words.setSpacing(0)
    for text, colour, px, weight in (
            (str(getattr(p, "full_name", "?")), "text_strong", 13, 700),
            (line, tone, 12, 600)):
        lab = QLabel(text)
        style_text(lab, colour, px, weight)
        words.addWidget(lab)
    row.addLayout(words, 1)
    holder.mouseReleaseEvent = left_click(lambda: open_player(p))
    return holder


class RecordBook(QWidget):
    """One club's records as cards."""

    def __init__(self, open_player, parent=None):
        super().__init__(parent)
        self._open = open_player
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(8)

    def show_club(self, book, team, games_left):
        clear_layout(self._lay)
        broken = 0
        for title, rows, left in (("In one season", SEASON, games_left),
                                  ("With the club", CAREER, None)):
            head = QLabel(title)
            style_text(head, "text_strong", 15, 700)
            self._lay.addWidget(head)
            grid = QGridLayout()
            grid.setSpacing(10)
            for c in range(3):
                grid.setColumnStretch(c, 1)
            at = 0
            for store, cat, label, in_net in rows:
                record, man, now = chase(book, team, store, cat, in_net)
                if not record:
                    continue
                broken += bool(man and now > record["value"])
                grid.addWidget(self._card(label, record, man, now, left),
                               at // 3, at % 3)
                at += 1
            if not at:
                none = QLabel("Nothing in the book yet. The first season "
                              "sets these.")
                style_text(none, "muted", 12)
                grid.addWidget(none, 0, 0, 1, 3)
            self._lay.addLayout(grid)
        return broken

    def _card(self, label, record, man, now, left):
        near = man is not None and not (
            label == "Games" and now < record["value"] * 0.25)
        return record_card(label, record, man if near else None, now, left,
                           self._open)


def record_card(label, record, man, now, left, open_player, nobody=(
        "Nobody on the roster is close."), notes=()):
    """Who holds it, by how much, and the man nearest to taking it."""
    card = QFrame()
    card.setObjectName("tile")
    lay = QVBoxLayout(card)
    lay.setContentsMargins(14, 8, 14, 10)
    lay.setSpacing(4)
    top = QHBoxLayout()
    words = QVBoxLayout()
    words.setSpacing(0)
    for text, tone, px, weight in (
            (label, "muted", 12, 600),
            (str(record.get("player") or "?"), "text_strong", 15, 800),
            (str(record.get("season") or "Career"), "muted", 12, 500)):
        lab = QLabel(text)
        style_text(lab, tone, px, weight)
        words.addWidget(lab)
    top.addLayout(words, 1)
    value = record["value"]
    big = QLabel(f"{value:,}")
    style_text(big, "gold", 30, 800)
    top.addWidget(big)
    lay.addLayout(top)
    for text in notes:
        lab = QLabel(text)
        lab.setWordWrap(True)
        style_text(lab, "text_soft", 12)
        lay.addWidget(lab)
    if man is not None:
        say, tone = chase_words(record, man, now, left)
        lay.addWidget(man_row(man, f"{now:,}. {say}", tone, open_player))
        lay.addWidget(bar(now / max(1, value), tone if tone in (
            "gold", "good") else "accent"))
    elif nobody:
        none = QLabel(nobody)
        style_text(none, "muted", 12)
        lay.addWidget(none)
    lay.addStretch()
    return card
