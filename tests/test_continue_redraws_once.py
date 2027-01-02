# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""A day with a lot of news redraws Home once, not once per item (PD-98)."""
import os
from types import SimpleNamespace as NS

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtCore import QObject  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from native_ui.main_window import MainWindow  # noqa: E402

_APP = QApplication.instance() or QApplication([])


class Window(QObject):
    """Just the parts of the main window that redraw on news."""
    for _n in ("_notify_news_updated", "_notify_inbox_notification_updated",
               "_refresh_inbox_soon", "_refresh_inbox_ui",
               "_refresh_inbox_screen", "_notify_update_views"):
        locals()[_n] = getattr(MainWindow, _n)

    def __init__(self):
        super().__init__()
        self.drawn = 0
        self.game = None
        self._screens = {}
        self.hub = NS(refresh=self._draw)

    def _draw(self, _game=None):
        self.drawn += 1

    refresh = _draw


def test_a_burst_of_news_is_one_redraw():
    win = Window()
    for _ in range(40):
        win._notify_news_updated()
        win._notify_inbox_notification_updated()
    assert win.drawn == 0
    QTest.qWait(200)
    assert win.drawn == 1


def test_nothing_is_drawn_while_the_day_is_played():
    win = Window()
    win._continue_worker_in_flight = True
    win._notify_news_updated()
    win._notify_update_views()
    QTest.qWait(200)
    assert win.drawn == 0 and win._inbox_ui_stale
