"""One set of line icons, drawn on a 24-unit square.

Emoji came out in a different style on every computer and ignored the
theme. These are strokes, so they take any colour and any size.
"""
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPainterPath, QPen, QPixmap

from native_ui.skin import plain

# ("l", x, y, x, y, ...) a line through points; ("p", ...) the same, closed;
# ("c", x, y, r) a circle; ("r", x, y, w, h, radius) a box;
# ("a", x, y, r, start, sweep) an arc in degrees; ("d", x, y, r) a dot.
_SHAPES = {
    "home": [("l", 3, 11, 12, 3.5, 21, 11),
             ("l", 5.5, 9, 5.5, 20, 18.5, 20, 18.5, 9),
             ("l", 10, 20, 10, 14, 14, 14, 14, 20)],
    "inbox": [("r", 3, 5, 18, 14, 2), ("l", 3.5, 7, 12, 13, 20.5, 7)],
    "club": [("p", 12, 3, 20, 6, 20, 12, 17, 17.5, 12, 21, 7, 17.5, 4, 12,
              4, 6)],
    "office": [("r", 3, 8, 18, 12, 2), ("l", 9, 8, 9, 4.5, 15, 4.5, 15, 8),
               ("l", 3, 13, 21, 13)],
    "league": [("l", 7, 4, 17, 4, 17, 10), ("l", 7, 4, 7, 10),
               ("a", 12, 10, 5, 180, 180), ("l", 12, 15, 12, 20),
               ("l", 8, 20, 16, 20), ("l", 7, 6, 4, 6, 4, 9, 7, 11),
               ("l", 17, 6, 20, 6, 20, 9, 17, 11)],
    "trade": [("l", 4, 8, 20, 8), ("l", 16, 4, 20, 8, 16, 12),
              ("l", 20, 16, 4, 16), ("l", 8, 12, 4, 16, 8, 20)],
    "money": [("c", 12, 12, 9), ("l", 15, 9, 13.5, 8, 10.5, 8, 9, 9.5,
                                 10, 11.5, 14, 12.5, 15, 14.5, 13.5, 16,
                                 10.5, 16, 9, 15), ("l", 12, 6, 12, 18)],
    "systems": [("l", 4, 7, 20, 7), ("l", 4, 12, 20, 12),
                ("l", 4, 17, 20, 17), ("d", 9, 7, 2.2), ("d", 15, 12, 2.2),
                ("d", 7, 17, 2.2)],
    "save": [("p", 4, 4, 16.5, 4, 20, 7.5, 20, 20, 4, 20),
             ("l", 8, 4, 8, 9, 15, 9, 15, 4), ("r", 8, 13, 8, 7, 0)],
    "menu": [("l", 4, 7, 20, 7), ("l", 4, 12, 20, 12), ("l", 4, 17, 20, 17)],
    "help": [("c", 12, 12, 9), ("a", 12, 9.8, 2.6, 190, -215),
             ("l", 12, 12.6, 12, 14), ("d", 12, 16.8, 0.9)],
    "search": [("c", 10.5, 10.5, 6.5), ("l", 15.5, 15.5, 20.5, 20.5)],
    "back": [("l", 14.5, 5, 7.5, 12, 14.5, 19)],
    "forward": [("l", 9.5, 5, 16.5, 12, 9.5, 19)],
    "down": [("l", 6, 9.5, 12, 15.5, 18, 9.5)],
    "play": [("p", 8, 5, 19, 12, 8, 19)],
    "roster": [("c", 9, 8, 3.4), ("a", 9, 20, 6, 0, 180),
               ("a", 16, 8.2, 2.8, -70, 190), ("a", 15.5, 20, 5.5, 0, 75)],
    "schedule": [("r", 3.5, 5, 17, 15.5, 2), ("l", 3.5, 10, 20.5, 10),
                 ("l", 8, 3, 8, 7), ("l", 16, 3, 16, 7)],
    "stats": [("l", 4, 20, 20, 20), ("l", 7, 20, 7, 12),
              ("l", 12, 20, 12, 5), ("l", 17, 20, 17, 9)],
    "lines": [("c", 6, 7, 2.2), ("c", 12, 7, 2.2), ("c", 18, 7, 2.2),
              ("c", 9, 16, 2.2), ("c", 15, 16, 2.2)],
    "staff": [("r", 5, 4, 14, 17, 2), ("l", 9, 4, 9, 6.5, 15, 6.5, 15, 4),
              ("l", 8.5, 11, 15.5, 11), ("l", 8.5, 15, 15.5, 15)],
    "tactics": [("c", 6, 18, 2.2), ("l", 15, 5, 20, 10),
                ("l", 20, 5, 15, 10), ("l", 8, 16, 11, 11, 15, 14, 19, 14)],
    "practice": [("l", 6, 3, 14, 17, 20, 17, 20, 20, 12.5, 20, 4, 5),
                 ("d", 6, 19, 1.8)],
    "target": [("c", 12, 12, 9), ("c", 12, 12, 5), ("d", 12, 12, 1.4)],
    "sun": [("c", 12, 12, 4), ("l", 12, 2.5, 12, 5), ("l", 12, 19, 12, 21.5),
            ("l", 2.5, 12, 5, 12), ("l", 19, 12, 21.5, 12),
            ("l", 5.3, 5.3, 7, 7), ("l", 17, 17, 18.7, 18.7),
            ("l", 5.3, 18.7, 7, 17), ("l", 17, 7, 18.7, 5.3)],
    "jersey": [("p", 8, 3.5, 3, 7, 5, 11, 7, 10, 7, 20.5, 17, 20.5, 17, 10,
                19, 11, 21, 7, 16, 3.5, 14, 5.5, 10, 5.5)],
    "people": [("c", 8, 9, 3), ("c", 16, 9, 3), ("a", 8, 20, 5, 0, 180),
               ("a", 16, 20, 5, 0, 180)],
    "brush": [("l", 20, 4, 11, 13), ("p", 11, 13, 8, 13, 5, 16, 4, 20,
                                     8, 19, 11, 16)],
    "player": [("c", 12, 8, 4), ("a", 12, 21, 7.5, 0, 180)],
}


def _ink(colour):
    """A plain colour, whether it came as text or already drawn."""
    return plain(colour if isinstance(colour, str) else colour.name())


def names():
    return sorted(_SHAPES)


def draw(painter, name, rect, colour, weight=1.7):
    """Draw one icon in `rect`. The colour is used as it is given."""
    rect = QRectF(rect)
    k = min(rect.width(), rect.height()) / 24.0
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.translate(rect.center().x() - 12 * k, rect.center().y() - 12 * k)
    painter.scale(k, k)
    ink = _ink(colour)
    pen = QPen(ink, weight / max(k, 0.55) * 0.8, Qt.SolidLine, Qt.RoundCap,
               Qt.RoundJoin)
    for shape in _SHAPES.get(name, ()):
        kind, v = shape[0], shape[1:]
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        if kind in "lp":
            path = QPainterPath(QPointF(v[0], v[1]))
            for x, y in zip(v[2::2], v[3::2]):
                path.lineTo(x, y)
            if kind == "p":
                path.closeSubpath()
            painter.drawPath(path)
        elif kind == "r":
            painter.drawRoundedRect(QRectF(*v[:4]), v[4], v[4])
        elif kind == "a":
            box = QRectF(v[0] - v[2], v[1] - v[2], 2 * v[2], 2 * v[2])
            painter.drawArc(box, int(v[3] * 16), int(v[4] * 16))
        else:
            if kind == "d":
                painter.setPen(Qt.NoPen)
                painter.setBrush(ink)
            painter.drawEllipse(QPointF(v[0], v[1]), v[2], v[2])
    painter.restore()


@lru_cache(maxsize=512)
def _pixmap(name, colour, size):
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    draw(painter, name, QRectF(0, 0, size * 2, size * 2), colour)
    painter.end()
    pm.setDevicePixelRatio(2)
    return pm


def pixmap(name, colour, size=18):
    return _pixmap(name, _ink(colour).name(), int(size))


def icon(name, colour, size=18):
    return QIcon(pixmap(name, colour, size))
