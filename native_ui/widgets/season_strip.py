"""A season as a picture: every game a bar, up for a win and down for a
loss, as tall as the margin. And the men who made it, as portraits."""
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QSizePolicy, QToolTip, QVBoxLayout, QWidget,
)

from native_ui import skin
from native_ui.palette import semantic
from native_ui.theme import TOKENS, style_text


def games_of(name, results):
    """[(text, goal difference, "W", "L" or "OTL")] oldest first."""
    def club(v):
        return getattr(v, "team_name", v)
    out = []
    for r in results:
        home, away = club(r.get("home_team")), club(r.get("away_team"))
        if name not in (home, away):
            continue
        mine, theirs = (int(r.get(k, 0) or 0)
                        for k in ("home_score", "away_score"))
        if name == away:
            mine, theirs = theirs, mine
        late = bool(r.get("overtime") or r.get("shootout"))
        won = club(r.get("winner")) == name
        day = r.get("date")
        when = f"{day:%b} {day.day}" if hasattr(day, "day") \
            else str(day or "")[:10]
        text = (f"{when}: {'won' if won else 'lost'} {mine}-{theirs} "
                f"{'against' if name == home else 'at'} "
                f"{away if name == home else home}"
                f"{' in overtime' if late else ''}")
        out.append((text, mine - theirs,
                    "W" if won else "OTL" if late else "L"))
    return out


class SeasonStrip(QWidget):
    """Hover a bar for the score."""

    def __init__(self, season_games=82, parent=None):
        super().__init__(parent)
        self._games, self._length = [], season_games
        self.setFixedHeight(112)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def show_games(self, games, length=None):
        self._games = list(games)
        self._length = max(length or self._length, len(self._games), 1)
        won = sum(g[2] == "W" for g in games)
        self.setAccessibleName(
            f"{len(games)} games played, {won} won")
        self.update()

    def _step(self):
        return self.width() / self._length

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        mid = (self.height() - 16) / 2
        step = self._step()
        wide = max(2.0, min(14.0, step * 0.68))
        p.setPen(Qt.NoPen)
        p.setBrush(skin.QColor(TOKENS["border"]))
        for i in range(len(self._games), self._length):
            p.drawEllipse(QRectF(i * step + step / 2 - 1.5, mid - 1.5, 3, 3))
        p.drawRect(QRectF(0, mid - 0.5, len(self._games) * step, 1))
        tones = {"W": semantic("good"), "L": semantic("bad"),
                 "OTL": TOKENS["warn2"]}
        for i, (_text, margin, kind) in enumerate(self._games):
            tall = 9 + min(5, max(1, abs(margin))) / 5 * (mid - 12)
            p.setBrush(skin.plain(tones[kind]))
            p.drawRoundedRect(QRectF(
                i * step + (step - wide) / 2,
                mid - tall - 2 if kind == "W" else mid + 2, wide, tall),
                2.5, 2.5)
        font = QFont(p.font())
        font.setPixelSize(11)
        p.setFont(font)
        p.setPen(skin.QColor(TOKENS["muted"]))
        foot = QRectF(0, self.height() - 15, self.width(), 15)
        p.drawText(foot, Qt.AlignLeft | Qt.AlignVCenter, "Game 1")
        p.drawText(foot, Qt.AlignRight | Qt.AlignVCenter,
                   f"Game {self._length}")
        p.end()

    def mouseMoveEvent(self, event):
        i = int(event.position().x() / self._step())
        if 0 <= i < len(self._games):
            QToolTip.showText(event.globalPosition().toPoint(),
                              self._games[i][0], self)
        else:
            QToolTip.hideText()


class StarCard(QFrame):
    """A portrait, what he leads in, and by how much. Click for his page."""

    clicked = Signal(object)

    def __init__(self, player, title, figure, line, parent=None):
        super().__init__(parent)
        from native_ui.screens.base import avatar_icon
        self._player = player
        self.setObjectName("tile")
        self.setCursor(Qt.PointingHandCursor)
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 10, 14, 10)
        row.setSpacing(12)
        face = QLabel()
        face.setPixmap(avatar_icon(player, size=72).pixmap(72, 72))
        row.addWidget(face)
        words = QVBoxLayout()
        words.setSpacing(1)
        name = str(getattr(player, "full_name", "?"))
        for text, tone, size, weight in (
                (title, "muted", 12, 600), (name, "text_strong", 15, 800),
                (line, "text_soft", 12, 500)):
            lab = QLabel(text)
            style_text(lab, tone, size, weight)
            words.addWidget(lab)
        row.addLayout(words, 1)
        big = QLabel(figure)
        style_text(big, "gold", 28, 800)
        row.addWidget(big, 0, Qt.AlignVCenter)
        self.setAccessibleName(f"{title}: {name}, {figure}")

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self._player)
