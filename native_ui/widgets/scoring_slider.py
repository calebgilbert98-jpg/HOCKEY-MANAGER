"""Scoring-rate slider (Dec 23 league rule, Qt surface).

70-140% with Low/NHL/High/Arcade presets. The engine side already
exists (scoring_balance.normalize/resolve/apply, league.scoring_rate
authoritative, saved, MP host-governs); this is only the missing
widget, shared by Settings (new-career default) and Setup (the new
league's rule). Emits rate_changed(float) on user change only --
set_rate() is silent so refresh() never writes settings back.
"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout, QWidget,
)
from native_ui.theme import style_text


def _label(rate):
    try:
        from scoring_balance import scoring_rate_label
        return scoring_rate_label(rate)
    except Exception:
        return f"{int(round(rate * 100))}%"


def _presets():
    try:
        from scoring_balance import SCORING_PRESETS
        return list(SCORING_PRESETS)
    except Exception:
        return [("Low", 0.85), ("NHL", 1.00), ("High", 1.15),
                ("Arcade", 1.30)]


class _NoWheelSlider(QSlider):
    def wheelEvent(self, event):
        event.ignore()


class ScoringSlider(QWidget):
    rate_changed = Signal(float)

    def __init__(self, rate=1.0, parent=None):
        super().__init__(parent)
        self._rate = 1.0
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        row = QHBoxLayout()
        self.slider = _NoWheelSlider(Qt.Horizontal)
        self.slider.setRange(70, 140)
        self.slider.setSingleStep(1)
        self.slider.setPageStep(5)
        self.slider.setTickInterval(10)
        self.slider.setTickPosition(QSlider.TicksBelow)
        self.slider.setMinimumWidth(220)
        self.slider.setToolTip(
            "League scoring environment: 100% is the calibrated NHL "
            "baseline (~3.02 goals/team/game). Applies to every sim "
            "path exactly once; empty-net goals excluded.")
        self.slider.valueChanged.connect(self._on_slider)
        row.addWidget(self.slider, 1)
        self.value_label = QLabel("")
        style_text(self.value_label, None, None, 800)
        self.value_label.setMinimumWidth(210)
        row.addWidget(self.value_label)
        lay.addLayout(row)
        prow = QHBoxLayout()
        prow.setSpacing(6)
        self._preset_btns = []
        for name, val in _presets():
            btn = QPushButton(f"{name} {int(round(val * 100))}%")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(
                lambda _c=False, v=val: self._user_set(v))
            prow.addWidget(btn)
            self._preset_btns.append(btn)
        prow.addStretch(1)
        lay.addLayout(prow)
        self.set_rate(rate)

    def rate(self):
        return self._rate

    def set_rate(self, rate):
        """Silent set (refresh/reset): no rate_changed emission."""
        try:
            from scoring_balance import normalize_scoring_rate
            rate = normalize_scoring_rate(rate)
        except Exception:
            rate = max(0.70, min(1.40, float(rate or 1.0)))
        self._rate = rate
        self.slider.blockSignals(True)
        self.slider.setValue(int(round(rate * 100)))
        self.slider.blockSignals(False)
        self.value_label.setText(_label(rate))

    def _user_set(self, rate):
        self.set_rate(rate)
        self.rate_changed.emit(self._rate)

    def _on_slider(self, pct):
        self._rate = pct / 100.0
        self.value_label.setText(_label(self._rate))
        self.rate_changed.emit(self._rate)
