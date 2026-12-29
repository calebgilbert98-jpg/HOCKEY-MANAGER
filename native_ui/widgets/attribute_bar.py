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


# Player-card tier ramp (Caleb 2026-12-29: bars all looked the same).
# Six tiers so 62 / 72 / 82 / 92 read at a glance; colourblind mode
# falls back to the semantic palette (number always printed anyway).
_CARD_TIERS = ((90, "#2dd4bf"), (85, "#22c55e"), (75, "#a3e635"),
               (65, "#eab308"), (55, "#f97316"), (0, "#ef4444"))


def card_tier_color(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = 0
    from native_ui.palette import colour_vision_mode, semantic
    if str(colour_vision_mode()).lower().startswith("colourblind"):
        return semantic("elite" if v >= 90 else "good" if v >= 75
                        else "warn" if v >= 60 else "bad")
    for floor, hex_ in _CARD_TIERS:
        if v >= floor:
            return hex_
    return _CARD_TIERS[-1][1]


def rescale(value, domain=(40, 100)):
    """Map a rating onto bar-fill % over `domain` instead of 0-100.

    Real attributes live ~45-97; on a 0-100 bar a 70 and an 85 differ
    by 15% of the track and every bar looks alike. Over 40-100 the
    same gap is 25% of the track. Clamped; number stays truthful.
    """
    lo, hi = domain
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = lo
    return max(0, min(100, round((v - lo) * 100.0 / (hi - lo))))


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

    def __init__(self, name, value, parent=None, compact=False,
                 card=False, value_text=None):
        # value_text: display string instead of the exact value
        # (scout-belief range; fill still tracks the centre).
        super().__init__(parent)
        self._compact = compact
        self._card = card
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
        base_w = 126 if card else 96 if compact else 140
        need = label.fontMetrics().horizontalAdvance(name) + 6
        label.setFixedWidth(min(max(base_w, need), 190 if card else 175))
        if name:
            label.setToolTip(name)
        style_text(label, "text_soft" if card else "muted",
                   13 if card else 11 if compact else 12,
                   extra="background: transparent;")
        layout.addWidget(label)

        color = card_tier_color(value) if card else _bar_color(value)
        # Compact (staff/player attribute grids): number FIRST and
        # prominent, bar short and fixed -- a full-width bar pushed
        # the small number to the far edge where it was hard to read
        # (Chris playtest 2026-12-28: bars 1100-1500px at 1300-1700w).
        self._val_label = QLabel(value_text or str(int(value)))
        self._val_label.setFixedWidth(
            max(40 if card else 32 if compact else 36,
                self._val_label.fontMetrics().horizontalAdvance(
                    self._val_label.text()) + 4))
        self._val_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        style_text(self._val_label, color,
                   16 if card else 13 if compact else 12,
                   800 if (compact or card) else 700,
                   extra="background: transparent;")
        if compact or card:
            layout.addWidget(self._val_label)

        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        # Card bars fill over the 40-100 domain (labelled on the
        # profile) so real differences read; other bars stay 0-100.
        self._bar.setValue(rescale(value) if card else
                           max(0, min(100, int(value))))
        self._bar.setTextVisible(False)
        self._bar.setFixedHeight(11 if card else 7 if compact else 10)
        if compact and not card:
            self._bar.setFixedWidth(110)
        if card:
            self._bar.setMinimumWidth(90)
        self._apply_bar_color(color)
        # Card: bar stretches to fill its column (no void, no fixed
        # 110px stub). Compact staff bars keep the short fixed bar.
        layout.addWidget(self._bar, 1 if (card or not compact) else 0)
        if card:
            self.setFixedHeight(20)
            self.setToolTip(f"{name}: {int(value)} (bar scale 40-100)")
        elif compact:
            layout.addStretch(1)
            self.setFixedHeight(16)
        else:
            layout.addWidget(self._val_label)

    def set_value(self, value):
        color = (card_tier_color(value) if getattr(self, "_card", False)
                 else _bar_color(value))
        self._bar.setValue(rescale(value) if getattr(self, "_card", False)
                           else max(0, min(100, int(value))))
        self._apply_bar_color(color)
        self._val_label.setText(str(int(value)))
        style_text(self._val_label, color,
                   16 if getattr(self, "_card", False)
                   else 13 if self._compact else 12,
                   800 if (self._compact or getattr(self, "_card", False))
                   else 700,
                   extra="background: transparent;")
