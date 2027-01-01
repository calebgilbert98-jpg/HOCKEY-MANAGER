"""Staff attribute bars: number first/prominent, short bar (Chris 2026-12-28).

Regression: compact AttributeBar stretched full width (1100-1500px at
1300-1700 window widths) with an 11px number at the far right edge.
Runnable directly (no pytest in the dev venv): python tests/<this>.py
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout  # noqa: E402

from native_ui.widgets.attribute_bar import AttributeBar  # noqa: E402


def main():
    app = QApplication.instance() or QApplication([])
    for width in (1300, 1500, 1700):
        host = QWidget()
        host.resize(width, 200)
        lay = QVBoxLayout(host)
        bar = AttributeBar("Working With Youngsters", 88, compact=True)
        lay.addWidget(bar)
        lay.addStretch()
        host.show()
        app.processEvents()
        assert bar._bar.width() <= 120, (width, bar._bar.width())
        assert bar._val_label.x() < bar._bar.x()
        assert bar._val_label.x() < 220, (width, bar._val_label.x())
        assert bar._val_label.text() == "88"
        host.close()
    bar = AttributeBar("Coaching Forwards", 50, compact=True)
    bar.set_value(91)
    # Number truthful; fill on the player-card 40-100 scale.
    assert bar._val_label.text() == "91" and bar._bar.value() == 85
    assert "#e8b34b" in bar._bar.styleSheet()  # 91 = gold great
    bar.set_value(70)
    from native_ui import skin  # the look draws the palette its own way
    white = skin.sheet("#x { color: #f1f5f9; }").split(": ")[1].split(";")[0]
    assert white in bar._bar.styleSheet()  # 70 = white ok
    bar.set_value(52)
    assert "#ef4444" in bar._bar.styleSheet()  # 52 = red bad
    print("test_staff_attribute_bars: PASS")


def test_everything():
    assert not main()


if __name__ == "__main__":
    main()
