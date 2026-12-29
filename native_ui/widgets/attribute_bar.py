"""Attribute bar widget: red/yellow/green bars for player ratings.

Matches the v0.18.4 desktop visual: horizontal bars colored by 1-100 value.
"""
from PySide6.QtWidgets import QWidget, QHBoxLayout, QLabel, QProgressBar
from PySide6.QtCore import Qt
from native_ui.theme import TOKENS, style_text


def _bar_color(value):
    """bad < 60, warn 60-79, good 80+ (palette: colourblind-safe aware).
    The number is always printed beside the bar -- colour is redundant."""
    from native_ui.palette import rating_color
    return rating_color(value)


class AttributeBar(QWidget):
    """Single labeled attribute bar."""

    _sheet_cache = {}

    @classmethod
    def _bar_stylesheet(cls, color):
        sheet = cls._sheet_cache.get(color)
        if sheet is not None:
            return sheet
        sheet = f"""
            QProgressBar {{
                background-color: {TOKENS["surface"]};
                border: none;
                border-radius: 5px;
            }}
            QProgressBar::chunk {{
                background-color: {color};
                border-radius: 5px;
            }}
        """
        cls._sheet_cache[color] = sheet
        return sheet

    def _apply_bar_color(self, color):
        sheet = self._bar_stylesheet(color)
        if self._bar.styleSheet() != sheet:
            self._bar.setStyleSheet(sheet)

    def __init__(self, name, value, parent=None, compact=False):
        super().__init__(parent)
        self._compact = compact
        # Compact: EHM-dense row (thin bar, small type) for the player
        # profile attribute grid -- all attributes one glance, no scroll.
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0 if compact else 2,
                                  0, 0 if compact else 2)
        layout.setSpacing(5 if compact else 8)

        label = QLabel(name)
        # Fixed 96px clipped long staff attribute names ("Working With
        # Youngsters"); size to the text, capped, tooltip carries the
        # full name. Short player labels keep the dense 96/140px.
        base_w = 96 if compact else 140
        need = label.fontMetrics().horizontalAdvance(name) + 6
        label.setFixedWidth(min(max(base_w, need), 175))
        if name:
            label.setToolTip(name)
        style_text(label, "muted", 11 if compact else 12,
                   extra="background: transparent;")
        layout.addWidget(label)

        color = _bar_color(value)
        # Compact (staff/player attribute grids): number FIRST and
        # prominent, bar short and fixed -- a full-width bar pushed
        # the small number to the far edge where it was hard to read
        # (Chris playtest 2026-12-28: bars 1100-1500px at 1300-1700w).
        self._val_label = QLabel(str(int(value)))
        self._val_label.setFixedWidth(32 if compact else 36)
        self._val_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        style_text(self._val_label, color, 13 if compact else 12,
                   800 if compact else 700,
                   extra="background: transparent;")
        if compact:
            layout.addWidget(self._val_label)

        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setValue(max(0, min(100, int(value))))
        self._bar.setTextVisible(False)
        self._bar.setFixedHeight(7 if compact else 10)
        if compact:
            self._bar.setFixedWidth(110)
        self._apply_bar_color(color)
        layout.addWidget(self._bar, 0 if compact else 1)
        if compact:
            layout.addStretch(1)
            self.setFixedHeight(16)
        else:
            layout.addWidget(self._val_label)

    def set_value(self, value):
        color = _bar_color(value)
        self._bar.setValue(max(0, min(100, int(value))))
        self._apply_bar_color(color)
        self._val_label.setText(str(int(value)))
        style_text(self._val_label, color,
                   13 if self._compact else 12,
                   800 if self._compact else 700,
                   extra="background: transparent;")
