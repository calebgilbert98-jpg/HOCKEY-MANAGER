"""Where a club stands: one row a number, every club in the league a dot
from worst to best, yours the big one with its badge colour. Hover a dot
for whose it is."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from native_ui import skin
from native_ui.palette import semantic
from native_ui.theme import TOKENS

ROW, LABEL, FIGURE, RANK = 38, 150, 62, 54


def ordinal(n):
    end = "th" if 10 <= n % 100 <= 20 else \
        {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{end}"


def standing(values, mine, high_is_good):
    """1 for the best. None when your club has no number yet."""
    me = values.get(mine)
    if me is None:
        return None
    return 1 + sum((v > me) if high_is_good else (v < me)
                   for v in values.values() if v is not None)


class LeagueDots(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows, self._mine = [], ""
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def show_rows(self, rows, mine):
        """rows: [(label, {club: number}, high is good, text of a number)]"""
        self._mine = mine
        self._rows = [(label, {k: v for k, v in values.items()
                               if v is not None}, good, text)
                      for label, values, good, text in rows
                      if values.get(mine) is not None]
        self.setFixedHeight(ROW * len(self._rows) + 18)
        self.setAccessibleName("; ".join(
            f"{label} {text(v[mine])}, {ordinal(standing(v, mine, good))} "
            f"of {len(v)}" for label, v, good, text in self._rows))
        self.update()

    def _track(self):
        return LABEL + FIGURE + 14, max(40, self.width() - LABEL - FIGURE
                                        - RANK - 34)

    def _x(self, values, good, v):
        left, wide = self._track()
        low, high = min(values.values()), max(values.values())
        part = (v - low) / (high - low) if high > low else 0.5
        return left + (part if good else 1 - part) * wide

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        left, wide = self._track()

        def words(x, y, w, text, tone, px, bold=False, side=Qt.AlignLeft):
            font = QFont(p.font())
            font.setPixelSize(px)
            font.setBold(bold)
            p.setFont(font)
            p.setPen(tone)
            p.drawText(QRectF(x, y, w, ROW), side | Qt.AlignVCenter, text)

        for i, (label, values, good, text) in enumerate(self._rows):
            y, mid = i * ROW, i * ROW + ROW / 2
            place = standing(values, self._mine, good)
            tone = skin.plain(semantic("good")) if place <= 10 else \
                skin.plain(semantic("bad")) if place > len(values) - 10 \
                else skin.QColor(TOKENS["text_strong"])
            words(0, y, LABEL, label, skin.QColor(TOKENS["text"]), 13)
            words(LABEL, y, FIGURE, text(values[self._mine]),
                  skin.QColor(TOKENS["text_strong"]), 15, True,
                  Qt.AlignRight)
            words(self.width() - RANK, y, RANK, ordinal(place), tone, 15,
                  True, Qt.AlignRight)
            p.setPen(Qt.NoPen)
            p.setBrush(skin.QColor(TOKENS["border"]))
            p.drawRect(QRectF(left, mid - 0.5, wide, 1))
            dot = skin.QColor(TOKENS["muted"])
            dot.setAlpha(120)
            p.setBrush(dot)
            for club, v in values.items():
                if club != self._mine:
                    p.drawEllipse(QPointF(self._x(values, good, v), mid),
                                  4, 4)
            p.setBrush(tone)
            p.drawEllipse(QPointF(self._x(
                values, good, values[self._mine]), mid), 8, 8)
        foot = len(self._rows) * ROW - (ROW - 16) / 2
        for text, side in (("Worst", Qt.AlignLeft), ("Best", Qt.AlignRight)):
            words(left, foot, wide, text, skin.QColor(TOKENS["muted"]), 11,
                  False, side)
        p.end()

    def mouseMoveEvent(self, event):
        at = event.position()
        i = int(at.y() // ROW)
        if 0 <= i < len(self._rows):
            label, values, good, text = self._rows[i]
            near = sorted((abs(self._x(values, good, v) - at.x()), club)
                          for club, v in values.items())
            close = [c for d, c in near if d < 7][:4]
            if close:
                QToolTip.showText(
                    event.globalPosition().toPoint(), "\n".join(
                        f"{c}: {text(values[c])}, "
                        f"{ordinal(standing(values, c, good))}"
                        for c in close), self)
                return
        QToolTip.hideText()
