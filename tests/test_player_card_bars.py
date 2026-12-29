"""Player-card bars (Caleb 2026-12-29): 40-100 rescaled fill, tier
colours, bar stretches to column; compact staff bars unchanged.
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
    tiers = {card_tier_color(v) for v in (50, 60, 70, 80, 87, 95)}
    assert len(tiers) == 6, tiers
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
    assert staff._bar.value() == 50        # compact unchanged 0-100
    print("test_player_card_bars: PASS")

if __name__ == "__main__":
    main()
