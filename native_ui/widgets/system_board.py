"""A system drawn on the ice: where the five men stand, and where they go.

One half of the rink, your men attacking to the right. Each shape is a
list of (x, y) spots in feet for C, LW, RW, LD, RD, with an optional
(x, y) each man moves to. Numbers only: the words live in tactics.py.
"""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from native_ui.skin import plain
from native_ui.widgets.rink import paint_rink

# The part of the ice each phase is played on.
STRETCH = {"forecheck": (100, 200), "ozone": (100, 200), "pp": (100, 200),
           "neutral_zone": (50, 150), "dzone": (0, 100),
           "breakout": (0, 100), "pk": (0, 100)}

# spots, then moves (None: he holds). Penalty killers are four men.
SHAPES = {
    "forecheck_122": ([(172, 42), (148, 20), (148, 65), (118, 28), (118, 57)],
                      [(186, 30), None, None, None, None]),
    "forecheck_212_swarm": (
        [(160, 42), (178, 14), (178, 71), (136, 20), (136, 65)],
        [None, (193, 24), (193, 61), (152, 12), (152, 73)]),
    "nz_trap_131": ([(122, 42), (100, 14), (100, 71), (101, 42), (64, 42)],
                    [(132, 24), None, None, None, None]),
    "nz_regroup": ([(88, 42), (104, 10), (104, 75), (64, 28), (64, 57)],
                   [(112, 42), (136, 10), (136, 75), None, (78, 46)]),
    "nz_counterpress": (
        [(116, 42), (130, 16), (130, 69), (92, 16), (92, 69)],
        [(132, 42), None, None, (112, 10), (112, 75)]),
    "dz_hybrid": ([(36, 42), (62, 22), (62, 63), (16, 32), (18, 62)],
                  [(28, 54), None, None, None, (10, 74)]),
    "dz_box": ([(30, 42), (48, 26), (48, 59), (18, 30), (18, 55)],
               [None, None, None, None, None]),
    "dz_slide_match": (
        [(34, 42), (62, 16), (62, 69), (20, 24), (20, 61)],
        [(24, 54), (70, 10), (70, 75), (10, 12), (8, 70)]),
    "oz_micro": ([(154, 42), (140, 12), (150, 72), (130, 30), (128, 58)],
                 [(170, 50), (156, 22), (172, 62), None, None]),
    "oz_cycle": ([(174, 34), (192, 14), (178, 10), (130, 20), (130, 65)],
                 [None, (196, 34), (190, 8), None, None]),
    "oz_flow": ([(160, 42), (176, 18), (176, 67), (138, 22), (138, 63)],
                [(180, 60), (150, 14), (190, 52), (164, 16), None]),
    "oz_rush": ([(138, 42), (134, 10), (134, 75), (112, 30), (112, 55)],
                [(168, 42), (176, 26), (176, 59), None, (126, 55)]),
    "oz_netfront": ([(183, 42), (180, 34), (180, 51), (132, 22), (132, 63)],
                    [None, None, None, (150, 30), None]),
    "bo_controlled": ([(36, 42), (52, 8), (52, 77), (10, 30), (12, 56)],
                      [(60, 50), (72, 8), (72, 77), None, (30, 56)]),
    "bo_stretch": ([(46, 42), (88, 14), (72, 75), (14, 30), (14, 55)],
                   [(64, 36), (98, 30), None, None, None]),
    "bo_direct": ([(40, 42), (56, 8), (56, 77), (10, 16), (16, 56)],
                  [(62, 30), (84, 8), None, None, None]),
    "umbrella": ([(178, 42), (156, 14), (156, 71), (130, 42), (176, 54)],
                 [None, None, None, None, None]),
    "one_three_one": ([(162, 42), (160, 12), (160, 73), (130, 42),
                       (182, 42)], [None] * 5),
    "overload": ([(164, 24), (160, 8), (184, 48), (132, 20), (190, 14)],
                 [None, None, None, (132, 42), None]),
    "spread": ([(168, 42), (182, 12), (182, 73), (130, 20), (130, 65)],
               [None] * 5),
    "net_crash": ([(181, 36), (181, 49), (164, 72), (130, 42), (160, 14)],
                  [None] * 5),
    "shoot_first": ([(176, 42), (150, 14), (150, 71), (132, 30), (132, 55)],
                    [(184, 42), None, None, None, None]),
    "motion": ([(160, 42), (164, 12), (176, 70), (130, 34), (182, 30)],
               [(176, 58), (136, 16), (160, 70), (150, 14), (184, 46)]),
    "diamond": ([(56, 42), (36, 22), (36, 63), (17, 42)], [None] * 4),
    "passive_box": ([(42, 28), (42, 57), (20, 32), (20, 53)], [None] * 4),
    "wedge_plus_one": ([(58, 42), (34, 42), (19, 30), (19, 55)],
                       [(64, 26), None, None, None]),
    "aggressive_swarm": ([(60, 24), (46, 50), (26, 18), (19, 48)],
                         [(66, 12), (54, 26), (32, 8), None]),
    "czech_press": ([(92, 42), (74, 18), (74, 67), (40, 42)],
                    [(98, 28), None, None, None]),
    "split": ([(54, 30), (40, 57), (20, 32), (22, 54)],
              [(44, 28), (54, 50), None, None]),
}
INK, MAN, BACK = plain("#1c2b40"), plain("#1f5fc4"), plain("#c5303f")


class SystemBoard(QWidget):
    """One system, drawn. show_system() swaps it for another."""

    def __init__(self, category="", key="", parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(150)
        self.setMinimumWidth(176)
        self.show_system(category, key)

    def show_system(self, category, key):
        self._category, self._key = category, key
        self.setAccessibleName(str(key).replace("_", " "))
        self.update()

    def paintEvent(self, _event):
        shape = SHAPES.get(self._key)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        x0, x1 = STRETCH.get(self._category, (100, 200))
        at, k = paint_rink(
            p, QRectF(self.rect()).adjusted(3, 3, -3, -3), x0, x1)
        if shape is None:
            return
        spots, moves = shape
        r = max(7.0, 4.6 * k)
        for (x, y), to in zip(spots, moves):
            if to:
                self._arrow(p, at(x, y), at(*to), r)
        font = QFont(self.font())
        font.setPixelSize(max(8, int(r * 1.15)))
        font.setBold(True)
        p.setFont(font)
        four = len(spots) == 4
        for i, (x, y) in enumerate(spots):
            c = at(x, y)
            back = i >= (2 if four else 3)
            p.setPen(QPen(Qt.white, 1.4))
            p.setBrush(BACK if back else MAN)
            p.drawEllipse(c, r, r)
            p.setPen(Qt.white)
            p.drawText(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r),
                       Qt.AlignCenter, "D" if back else "F")

    @staticmethod
    def _arrow(p, a, b, r):
        """From the edge of a man's disc to where he is going."""
        from math import hypot
        d = hypot(b.x() - a.x(), b.y() - a.y()) or 1
        ux, uy = (b.x() - a.x()) / d, (b.y() - a.y()) / d
        start = QPointF(a.x() + ux * r, a.y() + uy * r)
        neck = QPointF(b.x() - ux * 6, b.y() - uy * 6)
        p.setPen(QPen(INK, 2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(start, neck)
        p.setBrush(INK)
        p.setPen(Qt.NoPen)
        p.drawPolygon(QPolygonF([
            b, QPointF(neck.x() - uy * 4, neck.y() + ux * 4),
            QPointF(neck.x() + uy * 4, neck.y() - ux * 4)]))
