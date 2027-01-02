# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""The official Puck Dynasty art: the PD logo, the full name and the
title screen. The name is never typed out in another font: screens use
LOGO or NAME through BrandMark, or `pixmap` where they paint it.
"""
import os
import sys
import time

from PySide6.QtCore import QEventLoop, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QSizePolicy, QWidget

LOGO, NAME, TITLE = "pd_logo.png", "pd_wordmark.png", "title_screen.png"
GOLD, BRICK = "#ffc700", "#843529"
TITLE_SECONDS = 5.0


def path(name):
    """The art file, in a checkout or a bundle; "" when it is missing."""
    for root in (getattr(sys, "_MEIPASS", ""),
                 os.path.dirname(os.path.dirname(os.path.abspath(__file__)))):
        found = os.path.join(root, "assets", "brand", name)
        if root and os.path.isfile(found):
            return found
    return ""


def pixmap(name, height, ratio=1.0):
    """The art `height` points high, sharp at a screen ratio."""
    art = QPixmap(path(name))
    if art.isNull():
        return art
    art = art.scaledToHeight(max(1, round(height * ratio)),
                             Qt.SmoothTransformation)
    art.setDevicePixelRatio(ratio)
    return art


class BrandMark(QWidget):
    """LOGO or NAME on a page. On a light look it gets a black plate,
    as gold on white can't be read. `look` names the look to go by: the
    page's own, or the app's for the top bar. None: always on dark.
    `grow` lets it fill a taller page, up to that height."""

    def __init__(self, name, height, look="page", grow=None, parent=None):
        super().__init__(parent)
        self._name, self._look, self._drawn = name, look, (None, None)
        art = QPixmap(path(name))
        shape = art.width() / art.height() if not art.isNull() else 4.0
        self._pad = max(3, round(height * 0.12)) if look else 0
        self.setFixedWidth(round((grow or height) * shape) + 2 * self._pad)
        self.setMinimumHeight(height + 2 * self._pad)
        self.setMaximumHeight((grow or height) + 2 * self._pad)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding
                           if grow else QSizePolicy.Fixed)
        self.setAccessibleName("Puck Dynasty")

    def sizeHint(self):
        return self.minimumSize()

    def _on_light(self):
        if not self._look:
            return False
        from native_ui import skin
        look = skin.app() if self._look == "app" else skin.active()
        return bool(skin.tones(look)["light"])

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        if self._on_light():
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#000000"))
            painter.drawRoundedRect(QRectF(self.rect()), 6, 6)
        wanted = (self.height() - 2 * self._pad, self.devicePixelRatioF())
        if self._drawn[0] != wanted:
            self._drawn = (wanted, pixmap(self._name, *wanted))
        art = self._drawn[1]
        if art.isNull():
            painter.setPen(QColor(GOLD))
            painter.drawText(self.rect(), Qt.AlignCenter, "PUCK DYNASTY")
        else:
            wide = art.deviceIndependentSize().width()
            painter.drawPixmap(round((self.width() - wide) / 2), self._pad,
                               art)
        painter.end()


class TitleScreen(QWidget):
    """The title art over the whole screen while the game loads. It stays
    at least TITLE_SECONDS; once loaded, a key or a click moves on."""

    def __init__(self):
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint)
        self.setWindowTitle("Puck Dynasty")
        self.setCursor(Qt.BlankCursor)
        self._art = QPixmap(path(TITLE))
        self._stage = ""
        self._since = time.monotonic()
        self._waiting = None

    def set_stage(self, text):
        self._stage = text
        self.repaint()      # the next step holds this thread for seconds

    def wait(self, seconds=TITLE_SECONDS):
        """Keep the art up until it has had its time."""
        self.set_stage("")
        left = seconds - (time.monotonic() - self._since)
        if left <= 0 or not self.isVisible():
            return
        self._waiting = QEventLoop()
        QTimer.singleShot(round(left * 1000), self._waiting.quit)
        self._waiting.exec()
        self._waiting = None

    def _move_on(self):
        if self._waiting is not None:
            self._waiting.quit()

    def keyPressEvent(self, _event):
        self._move_on()

    def mousePressEvent(self, _event):
        self._move_on()

    def closeEvent(self, event):
        self._move_on()
        super().closeEvent(event)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#000000"))
        if not self._art.isNull():
            ratio = self.devicePixelRatioF()
            art = self._art.scaled(self.size() * ratio, Qt.KeepAspectRatio,
                                   Qt.SmoothTransformation)
            art.setDevicePixelRatio(ratio)
            size = art.deviceIndependentSize()
            painter.drawPixmap(round((self.width() - size.width()) / 2),
                               round((self.height() - size.height()) / 2),
                               art)
        if self._stage:
            painter.setPen(QColor(GOLD))
            painter.drawText(self.rect().adjusted(0, 0, 0, -16),
                             Qt.AlignHCenter | Qt.AlignBottom, self._stage)
        painter.end()
