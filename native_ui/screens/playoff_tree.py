"""The NHL playoff bracket as one picture: West on the left, East on the
right, the Cup in the middle. Every slot is a card; a slot still to be
played shows who should get there."""
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QSizePolicy, QVBoxLayout, QWidget)

from native_ui.skin import QColor
from native_ui.theme import TOKENS, style_text

from .base import left_click
from .spice import team_disc_icon
from .tactics_boards import text

ROUNDS = ("wild_card", "division_semifinals", "division_finals")


def _side(name, abbr, wins, tone, px=13):
    row = QHBoxLayout()
    row.setSpacing(6)
    disc = QLabel()
    icon = team_disc_icon(name, 22) if name else None
    if icon is not None:
        disc.setPixmap(icon.pixmap(22, 22))
    disc.setFixedWidth(24)
    row.addWidget(disc)
    lab = QLabel(abbr or "?")
    style_text(lab, tone, px, 700)
    lab.setToolTip(name or "")
    row.addWidget(lab, 1)
    if wins is not None:
        num = QLabel(str(wins))
        style_text(num, tone, 15, 800)
        row.addWidget(num)
    return row


class BracketTree(QWidget):
    """`sides`: {"Western": [round][card], "Eastern": ...}; `final`: a card.
    A card: a/b (abbr), a_name/b_name, a_wins/b_wins (None = to come),
    winner (abbr or None), open (callable or None)."""

    def __init__(self, sides, final, mine="", accent=None, pick=None,
                 trophy="Stanley Cup", parent=None):
        super().__init__(parent)
        self._links = []
        self._mine, self._accent = mine, accent
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(22)
        grid.setVerticalSpacing(0)
        west, east = sides.get("Western") or [], sides.get("Eastern") or []
        for c in range(7):
            grid.setColumnStretch(c, 1)
        for r in range(1, 9):
            grid.setRowStretch(r, 1)
            grid.setRowMinimumHeight(r, 41)
        for c, name in enumerate(("Round 1", "Round 2", "West final",
                                  trophy, "East final", "Round 2",
                                  "Round 1")):
            lab = text(name, "gold" if c == 3 else "muted", 12, 700)
            lab.setAlignment(Qt.AlignCenter)
            grid.addWidget(lab, 0, c)
        ends = []
        for side, rounds in ((0, west), (1, east)):
            before = []
            for r, cards in enumerate(rounds[:3]):
                span, col = 2 << r, r if side == 0 else 6 - r
                now = []
                for i, card in enumerate(cards[:4 >> r]):
                    w = self._card(card)
                    grid.addWidget(w, 1 + i * span, col, span, 1,
                                   Qt.AlignVCenter)
                    now.append(w)
                for i, w in enumerate(before):
                    if i // 2 < len(now):
                        self._links.append((w, now[i // 2], side))
                before = now
            ends.append(before[0] if len(before) == 1 else None)
        mid = QVBoxLayout()
        mid.setSpacing(6)
        mid.addStretch(1)
        if pick:
            disc = QLabel()
            icon = team_disc_icon(pick[0], 64)
            if icon is not None:
                disc.setPixmap(icon.pixmap(64, 64))
            disc.setAlignment(Qt.AlignCenter)
            mid.addWidget(disc)
            for words, tone, px in ((pick[0], "gold", 15),
                                    (pick[1], "muted", 12)):
                lab = text(words, tone, px, 700 if px > 12 else 400)
                lab.setAlignment(Qt.AlignCenter)
                mid.addWidget(lab)
        if final:
            w = self._card(final)
            mid.addWidget(w)
            for end, side in zip(ends, (0, 1)):
                if end is not None:
                    self._links.append((end, w, side))
        mid.addStretch(1)
        if pick:
            # Keeps the final level with the two conference finals.
            mid.addSpacing(100)
        grid.addLayout(mid, 1, 3, 8, 1)

    def _card(self, c):
        box = QFrame()
        box.setObjectName("tile")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(9, 5, 9, 5)
        lay.setSpacing(2)
        if self._mine and self._mine in (c.get("a_name"), c.get("b_name")):
            box.setStyleSheet("QFrame#tile { border: 2px solid %s; }"
                              % (self._accent or TOKENS["accent"]))
        to_come = c.get("a_wins") is None
        for k in ("a", "b"):
            if not c.get(k):
                continue        # nobody yet: one line says so
            lost = c.get("winner") and c["winner"] != c.get(k)
            lay.addLayout(_side(
                c.get(k + "_name"), c.get(k), c.get(k + "_wins"),
                "faint" if lost else "muted" if to_come else "text_strong"))
        box.setToolTip("Who should get there, by the strength of the "
                       "rosters" if to_come else c.get("tip", ""))
        if callable(c.get("open")):
            box.setCursor(Qt.PointingHandCursor)
            box.mousePressEvent = left_click(c["open"])
        return box

    def paintEvent(self, _ev):
        q = QPainter(self)
        q.setPen(QPen(QColor(TOKENS["border_strong"]), 2))
        for a, b, side in self._links:
            pa = a.geometry()
            tl = b.mapTo(self, b.rect().topLeft())
            ya = pa.center().y()
            yb = tl.y() + b.height() / 2
            xa, xb = ((pa.right(), tl.x()) if side == 0
                      else (pa.left(), tl.x() + b.width()))
            m = (xa + xb) / 2
            for p1, p2 in (((xa, ya), (m, ya)), ((m, ya), (m, yb)),
                           ((m, yb), (xb, yb))):
                q.drawLine(QPointF(*p1), QPointF(*p2))
        q.end()
