"""Player-card bars (Caleb 2026-12-29): 40-100 rescaled fill, the
one ramp everywhere (red bad <60, white ok 60-74, green good
75-84, gold great 85+; no light blue), bar stretches to column;
compact staff bars share the same scale and ramp.
Runnable directly: python tests/test_player_card_bars.py"""
import os, sys
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
from native_ui.widgets.attribute_bar import (AttributeBar, rescale,
                                             card_tier_color)

def main():
    app = QApplication.instance() or QApplication([])
    assert rescale(40) == 0 and rescale(100) == 100
    assert rescale(70) == 50 and rescale(85) == 75
    assert rescale(20) == 0 and rescale(120) == 100
    # Four ramp tiers, exact colours, no blue/teal anywhere.
    assert card_tier_color(50) == "#ef4444"   # red bad
    assert card_tier_color(59) == "#ef4444"
    assert card_tier_color(60) == "#f1f5f9"   # white ok
    assert card_tier_color(74) == "#f1f5f9"
    assert card_tier_color(75) == "#22c55e"   # green good
    assert card_tier_color(84) == "#22c55e"
    assert card_tier_color(85) == "#e8b34b"   # gold great
    assert card_tier_color(95) == "#e8b34b"
    from native_ui.palette import rating_color
    assert all(card_tier_color(v) == rating_color(v)
               for v in range(0, 101))
    host = QWidget(); host.resize(560, 200)
    lay = QVBoxLayout(host)
    bar = AttributeBar("Shooting", 85, card=True)
    lay.addWidget(bar); lay.addStretch()
    host.show(); app.processEvents()
    assert bar._bar.value() == 75          # rescaled, not 85
    assert bar._val_label.text() == "85"   # number stays truthful
    assert bar._bar.width() > 200, bar._bar.width()  # fills column
    bar.set_value(52)
    assert bar._bar.value() == 20 and bar._val_label.text() == "52"
    host.close()
    staff = AttributeBar("Coaching", 50, compact=True)
    assert staff._bar.value() == rescale(50)  # compact = card scale
    staff.set_value(85)
    assert staff._bar.value() == 75
    assert "#e8b34b" in staff._bar.styleSheet()  # gold great
    print("test_player_card_bars: PASS")


def test_everything():
    assert not main()


if __name__ == "__main__":
    main()
