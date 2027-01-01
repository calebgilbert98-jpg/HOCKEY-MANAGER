"""An NHL rink drawn to scale, in feet (200 by 85, rule book sizes).

paint_rink() fits it, or a stretch of it, inside a rectangle without
ever bending its shape, and returns the place of any (x, y) on the ice.
The ice looks the same in every theme.
"""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPainterPath, QPen

from native_ui.skin import plain

LENGTH, WIDTH, MID = 200.0, 85.0, 42.5
ICE, EDGE = plain("#eef3f8"), plain("#8fa0b5")
RED, BLUE = plain("#d3283c"), plain("#1f5fc4")
CREASE = plain("#a9d3f5")
SPOTS = (20.5, 64.5)            # faceoff spots: 22 ft either side of middle


def paint_rink(p, area, x0=0.0, x1=LENGTH):
    """Draw the ice from x0 to x1 in `area`; returns (place, scale)."""
    area = QRectF(area)
    k = min(area.width() / (x1 - x0), area.height() / WIDTH)
    left = area.center().x() - k * (x1 - x0) / 2
    top = area.center().y() - k * WIDTH / 2

    def at(x, y):
        return QPointF(left + (x - x0) * k, top + y * k)

    p.save()
    p.setClipRect(QRectF(left - 3, top - 3, k * (x1 - x0) + 6,
                         k * WIDTH + 6), Qt.IntersectClip)
    p.translate(left - x0 * k, top)
    p.scale(k, k)
    ice = QPainterPath()
    ice.addRoundedRect(QRectF(0, 0, LENGTH, WIDTH), 28, 28)
    p.fillPath(ice, ICE)
    p.save()
    p.setClipPath(ice, Qt.IntersectClip)
    p.setBrush(Qt.NoBrush)

    def ink(colour, width):
        p.setPen(QPen(colour, width, Qt.SolidLine, Qt.FlatCap))

    def line(ax, ay, bx, by):
        p.drawLine(QPointF(ax, ay), QPointF(bx, by))

    def spot(x, y, colour, r=1.0):
        p.setPen(Qt.NoPen)
        p.setBrush(colour)
        p.drawEllipse(QPointF(x, y), r, r)
        p.setBrush(Qt.NoBrush)

    for goal, inward in ((11.0, 1), (189.0, -1)):
        # Crease: 8 ft wide, sides of 4.5 ft, closed by a 6 ft arc.
        crease = QPainterPath(QPointF(goal, MID - 4))
        crease.lineTo(goal + inward * 4.5, MID - 4)
        crease.quadTo(goal + inward * 7.5, MID, goal + inward * 4.5, MID + 4)
        crease.lineTo(goal, MID + 4)
        p.fillPath(crease, CREASE)
        ink(RED, 0.35)
        p.drawPath(crease)
        # The goalie's trapezoid, and the net behind the line.
        line(goal, MID - 11, goal - inward * 11, MID - 14)
        line(goal, MID + 11, goal - inward * 11, MID + 14)
        net = QPainterPath()
        net.addRoundedRect(QRectF(min(goal, goal - inward * 3.4), MID - 3,
                                  3.4, 6), 1, 1)
        p.fillPath(net, plain("#d5dde6"))
        ink(RED, 0.5)
        p.drawPath(net)
        ink(RED, 0.5)
        line(goal, 0, goal, WIDTH)
        for y in SPOTS:
            x = goal + inward * 20
            ink(RED, 0.4)
            p.drawEllipse(QPointF(x, y), 15, 15)
            for side in (-1, 1):            # hash marks on the circle
                for dx in (-2.8, 2.8):
                    line(x + dx, y + side * 14.7, x + dx, y + side * 17)
                for dy in (-1, 1):          # where the sticks go down
                    line(x + side * 2, y + dy * 0.9,
                         x + side * 6, y + dy * 0.9)
                    line(x + side * 2, y + dy * 0.9,
                         x + side * 2, y + dy * 3.9)
            spot(x, y, RED)
            spot(100 - inward * 20, y, RED)
    ink(BLUE, 1.0)
    line(75, 0, 75, WIDTH)
    line(125, 0, 125, WIDTH)
    ink(RED, 1.0)
    line(100, 0, 100, WIDTH)
    ink(BLUE, 0.4)
    p.drawEllipse(QPointF(100, MID), 15, 15)
    spot(100, MID, BLUE, 0.8)
    ink(RED, 0.4)                           # the officials' half circle
    p.drawArc(QRectF(90, WIDTH - 10, 20, 20), 0, 180 * 16)
    p.restore()
    ink(EDGE, 0.9)
    p.drawPath(ice)
    p.restore()
    return at, k


def spread(points, step):
    """Offsets that lay marks from one and the same spot side by side."""
    import math
    seen, out = {}, []
    for x, y in points:
        n = seen.get((round(x), round(y)), 0)
        seen[(round(x), round(y))] = n + 1
        r, turn = step * math.sqrt(n), n * 2.39996
        out.append((r * math.cos(turn), r * math.sin(turn)))
    return out
