"""How a man compares with the others at his position: one bar a figure,
long when he leads the league in it, short when he trails."""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import QSizePolicy, QWidget

from native_ui import skin
from native_ui.palette import semantic
from native_ui.theme import TOKENS


def _group(player):
    pos = getattr(player, "primary_position", None)
    pos = str(getattr(pos, "value", pos) or "").upper()
    return "G" if pos == "G" else "D" if pos in ("LD", "RD", "D") else "F"


def _games(player):
    return int(getattr(getattr(player, "stats", None),
                       "games_played", 0) or 0)


def _num(name):
    return lambda p: float(getattr(p.stats, name, 0) or 0)


def _a_game(name):
    get = _num(name)
    return lambda p: get(p) / max(1, _games(p))


def _clock(seconds):
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


#: (words, reading, how it is written, a small figure is the good one)
SKATER = (
    ("Goals a game", _a_game("goals"), "{:.2f}".format, False),
    ("Assists a game", _a_game("assists"), "{:.2f}".format, False),
    ("Shots a game", _a_game("shots"), "{:.1f}".format, False),
    ("Shots that go in",
     lambda p: p.stats.goals / max(1, p.stats.shots), "{:.0%}".format, False),
    ("Plus/minus", _num("plus_minus"), "{:+.0f}".format, False),
    ("Hits a game", _a_game("hits"), "{:.1f}".format, False),
    ("Blocks a game", _a_game("blocked_shots"), "{:.1f}".format, False),
    ("Ice time", _a_game("time_on_ice"), _clock, False),
    ("Penalty minutes a game", _a_game("penalties_in_minutes"),
     "{:.1f}".format, True),
)
GOALIE = (
    ("Saves", lambda p: p.stats.saves / max(1, p.stats.shots_against),
     "{:.3f}".format, False),
    ("Goals against a game", lambda p: p.stats.goals_against
     / max(1, _games(p)), "{:.2f}".format, True),
    ("Wins", _num("wins"), "{:.0f}".format, False),
    ("Shutouts", _num("shutouts"), "{:.0f}".format, False),
    ("Shots faced a game", _a_game("shots_against"), "{:.1f}".format, False),
    ("Games", lambda p: _games(p), "{:.0f}".format, False),
)


def compare(player, teams):
    """([(words, his figure, share of the others he beats)], how many he is
    measured against). Empty until he has played enough to say anything."""
    mine = _group(player)
    others = [p for t in teams or () for p in getattr(t, "roster", None) or ()
              if _group(p) == mine]
    most = max((_games(p) for p in others), default=0)
    enough = max(5, most * (0.15 if mine == "G" else 0.3))
    others = [p for p in others if p is not player and _games(p) >= enough]
    if _games(player) < 5 or len(others) < 10:
        return [], 0
    rows = []
    for words, read, write, less in GOALIE if mine == "G" else SKATER:
        try:
            his = read(player)
            rest = [read(p) for p in others]
        except (AttributeError, TypeError):
            continue
        if not any(rest) and not his:
            continue
        below = sum(v < his for v in rest) + sum(v == his for v in rest) / 2
        share = below / len(rest)
        rows.append((words, write(his), 1 - share if less else share))
    return rows, len(others)


class LeagueRank(QWidget):
    ROW = 30

    def __init__(self, rows, parent=None):
        super().__init__(parent)
        self._rows = list(rows)
        self.setMinimumHeight(self.ROW * len(self._rows))
        self.setMinimumWidth(300)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setAccessibleName("; ".join(
            f"{w} {v}, better than {s:.0%}" for w, v, s in self._rows))

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        high = min(44.0, self.height() / max(1, len(self._rows)))
        label, value, end = 158, 52, 46
        wide = max(30, self.width() - label - value - end)
        font = QFont(p.font())
        for i, (words, text, share) in enumerate(self._rows):
            y = i * high

            def write(x, w, what, align, tone, size, bold=False):
                font.setPixelSize(size)
                font.setBold(bold)
                p.setFont(font)
                p.setPen(skin.QColor(tone))
                p.drawText(QRectF(x, y, w, high),
                           align | Qt.AlignVCenter, what)
            write(0, label, words, Qt.AlignLeft, TOKENS["text_soft"], 13)
            write(label, value - 10, text, Qt.AlignRight,
                  TOKENS["text_strong"], 14, True)
            tone = semantic("good" if share >= 0.66 else
                            "bad" if share < 0.33 else "warn")
            x = label + value
            p.setPen(Qt.NoPen)
            p.setBrush(skin.QColor(TOKENS["border"]))
            track = QRectF(x, y + high / 2 - 4, wide, 8)
            p.drawRoundedRect(track, 4, 4)
            p.setBrush(skin.plain(tone))
            p.drawRoundedRect(QRectF(track.left(), track.top(),
                                     max(8.0, wide * share), 8), 4, 4)
            write(x + wide + 8, end - 8, f"{min(99, round(share * 100))}%",
                  Qt.AlignRight, tone, 12, True)
        p.end()
