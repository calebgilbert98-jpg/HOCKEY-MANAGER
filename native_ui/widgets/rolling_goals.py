"""Goals for and against, ten games at a time: is the club getting
better or worse? The gap is filled in the colour of who is ahead."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from native_ui import skin
from native_ui.palette import semantic
from native_ui.theme import TOKENS


def rolling(games, span=10):
    """games: [(goals, against)] oldest first -> [(per game, per game)],
    each over the `span` games up to that one."""
    out = []
    if not games:
        return out
    for i in range(min(span, len(games)) - 1, len(games)):
        part = games[max(0, i - span + 1):i + 1]
        out.append(tuple(sum(g[k] for g in part) / len(part)
                         for k in (0, 1)))
    return out


class RollingGoals(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._points, self._first = [], 1
        self.setMinimumHeight(150)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def show_games(self, games, span=10):
        self._points = rolling(games, span)
        self._first = len(games) - len(self._points) + 1
        if self._points:
            self.setAccessibleName(
                "Latest games: {:.1f} goals for and {:.1f} against a "
                "night".format(*self._points[-1]))
        self.update()

    def _frame(self):
        return QRectF(26, 8, max(20, self.width() - 110),
                      max(20, self.height() - 30))

    def paintEvent(self, _event):
        if not self._points:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box, pts = self._frame(), self._points
        high = max(max(a) for a in pts) + 0.4
        low = max(0.0, min(min(a) for a in pts) - 0.4)
        n = max(1, len(pts) - 1)

        def at(i, v):
            return QPointF(box.left() + box.width() * i / n,
                           box.bottom() - box.height() * (v - low)
                           / (high - low))
        font = QFont(p.font())
        font.setPixelSize(11)
        p.setFont(font)
        for v in range(int(low) + 1, int(high) + 1):
            y = at(0, v).y()
            p.setPen(QPen(skin.QColor(TOKENS["border"]), 1))
            p.drawLine(QPointF(box.left(), y), QPointF(box.right(), y))
            p.setPen(skin.QColor(TOKENS["muted"]))
            p.drawText(QRectF(0, y - 8, 20, 16),
                       Qt.AlignRight | Qt.AlignVCenter, str(v))
        good, bad = skin.plain(semantic("good")), skin.plain(semantic("bad"))
        p.setPen(Qt.NoPen)
        for i in range(len(pts) - 1):
            (a, b), (c, d) = pts[i], pts[i + 1]
            tone = type(good)(good if a + c >= b + d else bad)
            tone.setAlpha(46)
            p.setBrush(tone)
            p.drawPolygon(QPolygonF(
                [at(i, a), at(i + 1, c), at(i + 1, d), at(i, b)]))
        ends = []
        for k, tone, word in ((0, good, "For"), (1, bad, "Against")):
            p.setPen(QPen(tone, 2.5))
            p.setBrush(Qt.NoBrush)
            p.drawPolyline(QPolygonF([at(i, a[k])
                                      for i, a in enumerate(pts)]))
            ends.append([at(n if len(pts) > 1 else 0, pts[-1][k]).y(), tone,
                         f"{word} {pts[-1][k]:.1f}"])
        # Two labels never sit on each other.
        ends.sort(key=lambda e: e[0])
        if ends[1][0] - ends[0][0] < 18:
            ends[1][0] = ends[0][0] + 18
        font.setPixelSize(13)
        font.setBold(True)
        p.setFont(font)
        for y, tone, word in ends:
            p.setPen(tone)
            p.drawText(QRectF(box.right() + 8, y - 9, 80, 18),
                       Qt.AlignLeft | Qt.AlignVCenter, word)
        font.setPixelSize(11)
        font.setBold(False)
        p.setFont(font)
        p.setPen(skin.QColor(TOKENS["muted"]))
        foot = QRectF(box.left(), box.bottom() + 4, box.width(), 16)
        p.drawText(foot, Qt.AlignLeft, f"Game {self._first}")
        p.drawText(foot, Qt.AlignRight,
                   f"Game {self._first + len(pts) - 1}")
        p.end()

    def mouseMoveEvent(self, event):
        box = self._frame()
        n = len(self._points)
        i = round((event.position().x() - box.left())
                  / max(1, box.width()) * max(1, n - 1))
        if 0 <= i < n:
            QToolTip.showText(
                event.globalPosition().toPoint(),
                "Up to game {}: {:.1f} for, {:.1f} against a night".format(
                    self._first + i, *self._points[i]), self)
        else:
            QToolTip.hideText()
