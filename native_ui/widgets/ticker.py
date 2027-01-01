# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""A news ticker that glides: the line is drawn once and slid along by
the clock, so its speed doesn't depend on how busy the game is."""
from PySide6.QtCore import QElapsedTimer, QPointF, Qt, QTimer
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QLabel

from native_ui import skin

SPEED = {"normal": 55, "slow": 26}      # pixels a second
FRAME_MS = 16
PAGE_MS = 7000      # with movement off, the line turns like a page
GAP = "   \u2022   "


class Ticker(QLabel):
    """A QLabel whose text scrolls when it is too long to fit. Holds
    still while the mouse is over it, so a score can be read."""

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._line = None
        self._offset = 0.0
        self._clock = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._motion = None
        self._timer.timeout.connect(self._step)
        self.setText(text)

    def setText(self, text):
        if text == self.text():
            return      # the same news keeps its place
        super().setText(text)
        self._line, self._offset = None, 0.0
        self._sync()

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        hint.setWidth(0)
        return hint

    def sizeHint(self):
        return self.minimumSizeHint()

    def scrolls(self):
        return (self.fontMetrics().horizontalAdvance(self.text())
                > self.contentsRect().width() > 0)

    def _sync(self):
        if self.isVisible() and self.scrolls() and not self.underMouse():
            motion = skin.active()["motion"]
            if not self._timer.isActive() or motion != self._motion:
                self._motion = motion
                self._clock.start()
                self._timer.start(PAGE_MS if motion == "off" else FRAME_MS)
        else:
            self._timer.stop()

    def _step(self):
        if self._motion == "off":
            self._offset += self.contentsRect().width() * 0.8
        else:       # a long stall pauses the line; it never leaps
            self._offset += (SPEED[self._motion]
                             * min(self._clock.restart(), 100) / 1000.0)
        self.update()

    def _draw_line(self):
        ratio = self.devicePixelRatioF()
        metrics = self.fontMetrics()
        line = self.text() + GAP
        pix = QPixmap(int(metrics.horizontalAdvance(line) * ratio) + 1,
                      int(metrics.height() * ratio) + 1)
        pix.setDevicePixelRatio(ratio)
        pix.fill(Qt.transparent)
        painter = QPainter(pix)
        painter.setFont(self.font())
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(QPointF(0, metrics.ascent()), line)
        painter.end()
        return pix

    def paintEvent(self, event):
        if not self.scrolls():
            super().paintEvent(event)
            return
        if self._line is None:
            self._line = self._draw_line()
        width = self._line.width() / self._line.devicePixelRatio()
        self._offset %= width
        area = self.contentsRect()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.setClipRect(area)
        height = self._line.height() / self._line.devicePixelRatio()
        x = area.left() - self._offset
        y = area.top() + int((area.height() - height) / 2)
        while x < area.right():
            painter.drawPixmap(QPointF(x, y), self._line)
            x += width
        painter.end()

    def changeEvent(self, event):
        super().changeEvent(event)
        self._line = None
        self._sync()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._timer.stop()

    def enterEvent(self, event):
        super().enterEvent(event)
        self._timer.stop()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._sync()
