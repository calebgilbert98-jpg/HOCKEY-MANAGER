"""A career on one sheet: a bar for every season, and the numbers under it."""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import (QGridLayout, QLabel, QSizePolicy, QToolTip,
                               QVBoxLayout, QWidget)

from native_ui import skin
from native_ui.palette import semantic
from native_ui.theme import TOKENS, style_text


def _n(row, key):
    return int(row.get(key, 0) or 0)


def by_season(rows):
    """[(season, [rows])] oldest first; a traded man has several rows."""
    years = {}
    for row in rows:
        if isinstance(row, dict) and _n(row, "gp"):
            years.setdefault(row.get("season"), []).append(row)
    return sorted(years.items(), key=lambda kv: (
        kv[0] is None, kv[0] if isinstance(kv[0], int) else 9999))


class CareerBars(QWidget):
    """Goals and assists on top of each other, or a goalie's wins."""

    def __init__(self, seasons, goalie, label, parent=None):
        super().__init__(parent)
        self._bars = []
        for season, rows in seasons:
            lower = sum(_n(r, "w" if goalie else "g") for r in rows)
            upper = 0 if goalie else sum(_n(r, "a") for r in rows)
            self._bars.append((label(season), lower, upper))
        self._goalie = goalie
        self.setMinimumHeight(150)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        if self._bars:
            best = max(self._bars, key=lambda b: b[1] + b[2])
            self.setAccessibleName(
                f"Best season {best[0]}: {best[1] + best[2]} "
                f"{'wins' if goalie else 'points'}")

    def _slot(self):
        return self.width() / max(8, len(self._bars))

    def paintEvent(self, _event):
        if not self._bars:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        font = QFont(p.font())
        slot, floor = self._slot(), self.height() - 20
        high = max(1, max(a + b for _l, a, b in self._bars))
        scale = (floor - 22) / high
        low_tone = skin.plain(semantic("good"))
        top_tone = skin.QColor(TOKENS["accent"])
        for i, (word, a, b) in enumerate(self._bars):
            wide = min(46, slot * 0.66)
            x = i * slot + (slot - wide) / 2
            p.setPen(Qt.NoPen)
            y = floor
            for value, tone in ((a, low_tone), (b, top_tone)):
                if value:
                    tall = value * scale
                    p.setBrush(tone)
                    p.drawRect(QRectF(x, y - tall, wide, tall))
                    y -= tall
            font.setPixelSize(13)
            font.setBold(True)
            p.setFont(font)
            p.setPen(skin.QColor(TOKENS["text_strong"]))
            p.drawText(QRectF(i * slot, y - 19, slot, 17), Qt.AlignCenter,
                       str(a + b))
            font.setPixelSize(11)
            font.setBold(False)
            p.setFont(font)
            p.setPen(skin.QColor(TOKENS["muted"]))
            p.drawText(QRectF(i * slot, floor + 3, slot, 16),
                       Qt.AlignCenter, word[2:] if slot < 52 else word)
        p.end()

    def mouseMoveEvent(self, event):
        i = int(event.position().x() // self._slot())
        if 0 <= i < len(self._bars):
            word, a, b = self._bars[i]
            QToolTip.showText(
                event.globalPosition().toPoint(),
                f"{word}: {a} wins" if self._goalie else
                f"{word}: {a} goals, {b} assists", self)
        else:
            QToolTip.hideText()


def _cells(row, goalie):
    if goalie:
        faced = _n(row, "sa")
        return (_n(row, "gp"), _n(row, "w"), _n(row, "l"), _n(row, "so"),
                f"{_n(row, 'sv') / faced:.3f}".lstrip("0") if faced else "")
    return (_n(row, "gp"), _n(row, "g"), _n(row, "a"),
            _n(row, "g") + _n(row, "a"), _n(row, "pim"))


class CareerSheet(QWidget):
    """``label`` names a season and ``club`` a club code in full."""

    def __init__(self, rows, goalie, label, club, parent=None):
        super().__init__(parent)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(10)
        seasons = by_season(rows)
        box.addWidget(CareerBars(seasons, goalie, label))
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(5)
        grid.setColumnStretch(1, 1)
        heads = (("Season", "Club", "Games", "Wins", "Losses", "Shutouts",
                  "Save %") if goalie else
                 ("Season", "Club", "Games", "Goals", "Assists", "Points",
                  "Penalty min"))

        def put(line, values, tone, bold=False):
            for col, value in enumerate(values):
                lab = QLabel(str(value))
                style_text(lab, tone if col != 5 or goalie
                                else "text_strong", 13,
                                700 if bold or (col == 5 and not goalie)
                                else 500)
                lab.setAlignment((Qt.AlignLeft if col < 2 else Qt.AlignRight)
                                 | Qt.AlignVCenter)
                grid.addWidget(lab, line, col)
        put(0, heads, "muted", True)
        line = 1
        for season, men in reversed(seasons):
            for k, row in enumerate(men):
                put(line, ("" if k else label(season),
                           club(row.get("team")), *_cells(row, goalie)),
                    "text_soft")
                line += 1
        total = {k: sum(_n(r, k) for _s, men in seasons for r in men)
                 for k in ("gp", "g", "a", "pim", "w", "l", "so", "sv",
                           "sa")}
        put(line, ("Career", "", *_cells(total, goalie)), "text_strong",
            True)
        box.addLayout(grid)
        box.addStretch(1)
