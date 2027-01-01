"""Qt calls must not use up Python's None.

PySide6 6.12.0 dropped one reference to None on every call that returns
nothing. Python 3.11, which the game ships with, aborts once the count
reaches zero: about ten visits to the hub.
"""
import sys

import pytest

pytest.importorskip("PySide6")


@pytest.mark.skipif(sys.version_info >= (3, 12),
                    reason="None cannot run out from Python 3.12 on")
def test_calls_that_return_nothing_keep_the_none_count():
    from PySide6.QtWidgets import QApplication, QLabel
    app = QApplication.instance() or QApplication([])
    label = QLabel("x")
    before = sys.getrefcount(None)
    for _ in range(500):
        label.setText("y")
        label.parent()
    assert app is not None
    assert sys.getrefcount(None) > before - 100
