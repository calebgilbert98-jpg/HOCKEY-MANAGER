"""A sit-down with one person: his face and manner on top, what has been
said as speech bubbles, and your replies underneath."""
import html

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from native_ui.theme import TOKENS, style_text

BUBBLE_W = 620


def tidy(text):
    """Typed dashes read as code on screen."""
    return str(text or "").replace(" -- ", " \u2014 ").replace("--", "\u2014")


class PersonHead(QFrame):
    """Face, name, a line about him, and how much he trusts you."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("tile")
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 10, 14, 10)
        row.setSpacing(12)
        self._face = QLabel()
        self._face.setFixedSize(52, 52)
        row.addWidget(self._face)
        mid = QVBoxLayout()
        mid.setSpacing(2)
        self._name = QLabel("")
        style_text(self._name, "text_strong", 17, 800)
        self.about = QLabel("")
        self.about.setWordWrap(True)
        style_text(self.about, "text_soft", 12, 600)
        mid.addWidget(self._name)
        mid.addWidget(self.about)
        row.addLayout(mid, 1)
        side = QVBoxLayout()
        side.setSpacing(4)
        self._trust_lab = QLabel("")
        style_text(self._trust_lab, "text_soft", 12, 700)
        self._trust = QProgressBar()
        self._trust.setRange(0, 100)
        self._trust.setTextVisible(False)
        self._trust.setFixedSize(150, 9)
        side.addStretch()
        side.addWidget(self._trust_lab)
        side.addWidget(self._trust)
        side.addStretch()
        row.addLayout(side)

    def show_person(self, person, about, trust=None):
        from native_ui.screens.base import avatar_icon
        self._name.setText(str(getattr(person, "full_name", "")
                               or getattr(person, "name", "")
                               or "Your head coach"))
        self.about.setText(about)
        if person is not None:
            self._face.setPixmap(avatar_icon(person, size=52).pixmap(52, 52))
        for w in (self._trust_lab, self._trust):
            w.setVisible(trust is not None)
        if trust is not None:
            level = int(max(0, min(100, trust)))
            self._trust_lab.setText(f"Trusts you  {level}")
            self._trust.setValue(level)
            tone = ("good" if level >= 60 else
                    "warn" if level >= 40 else "danger")
            self._trust.setStyleSheet(
                f"QProgressBar {{ background:{TOKENS['bg']}; border:none;"
                "border-radius:4px; }"
                f"QProgressBar::chunk {{ background:{TOKENS[tone]};"
                "border-radius:4px; }")


class ChatLog(QScrollArea):
    """What has been said: him on the left, you on the right."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMinimumHeight(110)
        inner = QWidget()
        self._lay = QVBoxLayout(inner)
        self._lay.setContentsMargins(2, 6, 10, 6)
        self._lay.setSpacing(8)
        self.setWidget(inner)
        # The newest line stays in view, however late the layout settles.
        bar = self.verticalScrollBar()
        bar.rangeChanged.connect(lambda _low, high: bar.setValue(high))
        self.start_over()

    def start_over(self):
        from native_ui.screens.base import clear_layout
        clear_layout(self._lay)
        self._lay.addStretch()          # the newest line sits by your replies
        self._said = []

    def text(self):
        """Everything said, for tests and screen readers."""
        return "\n".join(self._said)

    def _add(self, text, side, fill, colour, size=14):
        self._said.append(str(text))
        lab = QLabel(html.escape(tidy(text)))
        lab.setTextFormat(Qt.RichText)
        lab.setWordWrap(True)
        room = lab.fontMetrics().horizontalAdvance(str(text)) + 60
        lab.setFixedWidth(min(BUBBLE_W, max(90, int(room * 1.15))))
        lab.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Minimum)
        style_text(lab, colour, size, None, extra=(
            f"background:{TOKENS[fill]}; border-radius:10px;"
            "padding:8px 12px;" if fill else "padding:0 12px;"))
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        if side == "right":
            row.addStretch()
        row.addWidget(lab)
        if side == "left":
            row.addStretch()
        holder = QWidget()
        holder.setLayout(row)
        self._lay.addWidget(holder)

    def he_says(self, text, trust=None):
        self._add(text, "left", "panel_alt", "text")
        if trust:
            self._add(f"He trusts you {'more' if trust > 0 else 'less'} "
                      f"({trust:+d})", "left", None,
                      "good" if trust > 0 else "danger", 12)

    def you_say(self, text):
        self._add(text, "right", "accent_dark", "text_strong")

    def note(self, text):
        self._add(text, "left", None, "muted", 12)


def reply_button(label, line, callback):
    """One thing you could say: what it is, then the words."""
    btn = QPushButton(tidy(f"{label}\n{line}" if line else label))
    btn.setObjectName("reply-btn")
    btn.setCursor(Qt.PointingHandCursor)
    btn.setMinimumHeight(50 if line else 38)
    btn.setStyleSheet(
        f"QPushButton#reply-btn {{ text-align:left; padding:7px 14px;"
        f"background:{TOKENS['panel_alt']}; color:{TOKENS['text']};"
        f"border:1px solid {TOKENS['border']}; border-radius:8px;"
        "font-size:13px; font-weight:600; }"
        f"QPushButton#reply-btn:hover {{ border-color:{TOKENS['accent']}; }}"
        f"QPushButton#reply-btn:disabled {{ color:{TOKENS['muted']}; }}")
    # clicked(checked) must not reach the callback: its False overwrote the
    # choice the callback carries.
    btn.clicked.connect(lambda _checked=False, cb=callback: cb())
    return btn
