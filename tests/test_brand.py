# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""The official art is used wherever a screen shows the game's name."""
import glob
import os
import re
import time

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from native_ui import brand  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = QApplication.instance() or QApplication([])


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def test_the_art_is_there_and_in_both_bundles():
    for name in (brand.LOGO, brand.NAME, brand.TITLE):
        assert not brand.pixmap(name, 40).isNull(), name
    assert "('assets/brand', 'assets/brand')" in _read(
        "puck_dynasty_native.spec")
    setup = _read("puck_dynasty_setup.spec")
    assert brand.LOGO in setup and brand.NAME in setup


def test_no_screen_types_the_name_in_another_font():
    typed = re.compile(r"""(QLabel|_label|setText)\(\s*f?["']Puck Dynasty""",
                       re.I)
    for path in glob.glob(os.path.join(ROOT, "native_ui", "**", "*.py"),
                          recursive=True):
        with open(path, encoding="utf-8") as f:
            assert not typed.search(f.read()), path


def test_gold_gets_a_dark_plate_on_a_light_look():
    from native_ui import skin
    mark = brand.BrandMark(brand.LOGO, 40, look="app")
    was = skin.app()
    try:
        skin.set_app(skin.THEMES["ice"][2])
        plate = mark.grab().toImage().pixelColor(mark.width() // 2, 1)
        assert plate.lightness() < 20
    finally:
        skin.set_app(was)


def test_the_title_stays_its_time_and_a_key_moves_on():
    title = brand.TitleScreen()
    title.show()
    start = time.monotonic()
    title.wait(0.4)
    assert 0.3 < time.monotonic() - start < 2
    title._since = time.monotonic()
    QTimer.singleShot(50, title._move_on)
    title.wait(30)
    assert time.monotonic() - title._since < 5
    title.close()
