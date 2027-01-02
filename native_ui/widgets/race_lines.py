"""A race over the season: each club's points against one a game, so the
lines cross where the places changed hands."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from native_ui import skin
from native_ui.theme import TOKENS

RIGHT = 62


def _score(game, side):
    for key in (f"{side}_score", f"{side}_goals"):
        if game.get(key) is not None:
            return int(game[key])
    return None


def _name(value):
    return str(getattr(value, "team_name", value) or "")


def played(schedule):
    """[(home, away, home goals, away goals, past regulation)], in order."""
    out = []
    for g in schedule or ():
        if not isinstance(g, dict) or not g.get("played") \
                or g.get("preseason") or g.get("playoff"):
            continue
        h, a = _score(g, "home"), _score(g, "away")
        if h is None or a is None or h == a:
            continue
        late = any(g.get(k) for k in ("overtime", "shootout", "ot", "so"))
        out.append((str(g.get("date"))[:10], _name(g.get("home_team")),
                    _name(g.get("away_team")), h, a, bool(late)))
    out.sort(key=lambda r: r[0])
    return [r[1:] for r in out]


def races(games, clubs):
    """{club: [points above one a game after each game]}"""
    lines = {c: [0] for c in clubs}
    for home, away, h, a, late in games:
        for club, won in ((home, h > a), (away, a > h)):
            if club in lines:
                step = 1 if won else 0 if late else -1
                lines[club].append(lines[club][-1] + step)
    return lines


def head_to_head(games, clubs):
    """{(club, other): [wins, losses, losses past regulation]}"""
    rec = {}
    for home, away, h, a, late in games:
        if home not in clubs or away not in clubs:
            continue
        for one, two, won in ((home, away, h > a), (away, home, a > h)):
            row = rec.setdefault((one, two), [0, 0, 0])
            row[0 if won else 2 if late else 1] += 1
    return rec


class RaceLines(QWidget):
    """show_race([(name, short, colour, [values], is_mine)])"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []
        self.setMinimumHeight(190)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def show_race(self, rows):
        self._rows = [r for r in rows if len(r[3]) > 1]
        self.setAccessibleName("The race: " + ", ".join(
            f"{r[0]} {r[3][-1]:+d}" for r in self._rows))
        self.update()

    def paintEvent(self, _event):
        if not self._rows:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = QRectF(34, 8, max(20, self.width() - 34 - RIGHT),
                     max(20, self.height() - 32))
        longest = max(len(r[3]) for r in self._rows) - 1
        high = max(4, max(max(r[3]) for r in self._rows) + 1)
        low = min(-4, min(min(r[3]) for r in self._rows) - 1)

        def at(i, v):
            return QPointF(box.left() + box.width() * i / longest,
                           box.bottom() - box.height() * (v - low)
                           / (high - low))
        font = QFont(p.font())
        font.setPixelSize(11)
        p.setFont(font)
        step = 5 if high - low < 30 else 10 if high - low < 70 else 20
        for v in range(-(-low // step) * step, high + 1, step):
            y = at(0, v).y()
            p.setPen(QPen(skin.QColor(TOKENS["muted" if not v else
                                             "border"]), 1))
            p.drawLine(QPointF(box.left(), y), QPointF(box.right(), y))
            p.setPen(skin.QColor(TOKENS["muted"]))
            p.drawText(QRectF(0, y - 8, 28, 16),
                       Qt.AlignRight | Qt.AlignVCenter,
                       f"{v:+d}" if v else "0")
        ends = []
        for _n, short, colour, line, mine in sorted(
                self._rows, key=lambda r: r[4]):
            p.setPen(QPen(colour, 3.5 if mine else 1.8))
            p.setBrush(Qt.NoBrush)
            p.drawPolyline(QPolygonF([at(i, v) for i, v in enumerate(line)]))
            ends.append([at(len(line) - 1, line[-1]).y(), short, colour,
                         mine])
        # Names sit beside their line, never on each other.
        ends.sort(key=lambda e: e[0])
        gap = min(15.0, box.height() / max(1, len(ends)))
        for one, two in zip(ends, ends[1:]):
            two[0] = max(two[0], one[0] + gap)
        over = ends[-1][0] - box.bottom()
        for i in range(len(ends) - 1, -1, -1):
            limit = box.bottom() - (len(ends) - 1 - i) * gap
            if over > 0:
                ends[i][0] = min(ends[i][0], limit)
        for y, short, colour, mine in ends:
            p.setPen(QPen(colour, 4))
            p.drawLine(QPointF(box.right() + 8, y), QPointF(
                box.right() + 16, y))
            font.setBold(mine)
            p.setFont(font)
            p.setPen(skin.QColor(TOKENS["text_strong" if mine
                                        else "text_soft"]))
            p.drawText(QRectF(box.right() + 21, y - 8, RIGHT - 21, 16),
                       Qt.AlignLeft | Qt.AlignVCenter, short)
        font.setBold(False)
        p.setFont(font)
        p.setPen(skin.QColor(TOKENS["muted"]))
        foot = QRectF(box.left(), box.bottom() + 5, box.width(), 16)
        p.drawText(foot, Qt.AlignLeft, "Opening night")
        p.drawText(foot, Qt.AlignRight, f"Game {longest}")
        p.end()
