"""The next game as a picture: two crests, two records, the last five
results and the man to watch on each side."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFont, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from native_ui import skin
from native_ui.palette import semantic
from native_ui.theme import TOKENS

CREST, FACE = 62, 50
_TWO_WORDS = ("Maple Leafs", "Red Wings", "Blue Jackets", "Golden Knights")


class Side:
    """One club. `star` is (portrait pixmap, name, line) or None."""

    def __init__(self, name, short, colours, record="", form=(), star=None):
        self.name, self.short = name, short
        self.colours = colours
        self.record, self.form, self.star = record, tuple(form), star


class Matchup(QWidget):
    """Visitors on the left, home club on the right."""

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(76)
        self.setMinimumWidth(420)
        self.away = self.home = None
        self.middle = self.under = ""
        self.hide()

    def show_game(self, away, home, middle, under=""):
        self.away, self.home = away, home
        self.middle, self.under = middle, under
        self.setAccessibleName(
            f"{away.name} at {home.name}, {middle}" if away else "")
        self.setVisible(away is not None)
        self.update()

    def paintEvent(self, _event):
        if self.away is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        mid = self.width() / 2
        self._ice(p, mid)
        half = mid - 62
        stars = half >= 330
        self._side(p, self.away, QRectF(0, 0, half, self.height()), True,
                   stars)
        self._side(p, self.home,
                   QRectF(self.width() - half, 0, half, self.height()),
                   False, stars)
        box = QRectF(mid - 60, 10, 120, 56)
        self._text(p, QRectF(box.x(), box.y(), 120, 18), "at",
                   12, QFont.Medium, TOKENS["muted"], Qt.AlignCenter)
        self._text(p, QRectF(box.x(), box.y() + 17, 120, 20), self.middle,
                   14, QFont.Bold, TOKENS["text_strong"], Qt.AlignCenter)
        self._text(p, QRectF(box.x(), box.y() + 37, 120, 16), self.under,
                   11, QFont.Medium, TOKENS["muted"], Qt.AlignCenter)
        p.end()

    def _ice(self, p, mid):
        """Centre ice, just visible, behind the date."""
        line = skin.QColor(TOKENS["border"])
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(line, 1.4))
        p.setClipRect(self.rect())
        p.drawEllipse(QPointF(mid, self.height() / 2), 60, 60)

    @staticmethod
    def _text(p, box, text, size, weight, colour, align):
        font = QFont(p.font())
        font.setPixelSize(size)
        font.setWeight(weight)
        p.setFont(font)
        p.setPen(skin.QColor(colour))
        p.drawText(box, align | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(
                       str(text), Qt.ElideRight, int(box.width())))

    def _side(self, p, side, box, left, stars):
        """Crest outside, words next to it, the star nearest the middle."""
        y = (box.height() - CREST) / 2
        crest = QRectF(box.left() + 2 if left else box.right() - CREST - 2,
                       y, CREST, CREST)
        main = skin.plain(side.colours["primary"])
        p.setPen(QPen(skin.plain(side.colours.get("secondary") or "#ffffff"),
                      2.5))
        p.setBrush(main)
        p.drawEllipse(crest)
        font = QFont(p.font())
        font.setPixelSize(19)
        font.setWeight(QFont.Black)
        p.setFont(font)
        p.setPen(skin.plain(side.colours.get("on_primary") or "#ffffff"))
        p.drawText(crest, Qt.AlignCenter, side.short)

        star_w = 142 if stars and side.star else 0
        wide = box.width() - CREST - 16 - star_w
        words = QRectF(crest.right() + 12 if left
                       else crest.left() - 12 - wide, y, wide, CREST)
        align = Qt.AlignLeft if left else Qt.AlignRight
        self._text(p, QRectF(words.x(), y + 1, wide, 23),
                   self._fitting(p, side.name, wide),
                   17, QFont.ExtraBold, TOKENS["text_strong"], align)
        self._text(p, QRectF(words.x(), y + 24, wide, 16), side.record,
                   12, QFont.Medium, TOKENS["text_soft"], align)
        self._form(p, side.form, words, y + 46, left)
        if star_w:
            self._star(p, side, words, y, left)

    @staticmethod
    def _fitting(p, name, wide):
        """`Carolina Hurricanes`, or `Hurricanes` where that is all there
        is room for."""
        font = QFont(p.font())
        font.setPixelSize(17)
        font.setWeight(QFont.ExtraBold)
        p.setFont(font)
        if p.fontMetrics().horizontalAdvance(name) <= wide:
            return name
        words = name.split()
        two = " ".join(words[-2:]) in _TWO_WORDS
        return " ".join(words[-2 if two else -1:])

    def _form(self, p, form, words, y, left):
        """Last five, oldest first: filled for a win, hollow for a loss."""
        size, gap = 10, 5
        run = len(form) * (size + gap) - gap
        x = words.x() if left else words.right() - run
        for res in form:
            kind = str(res).upper()
            colour = skin.plain(
                semantic("good") if kind.startswith("W") else
                semantic("bad") if kind.startswith("L") else
                TOKENS["warn2"])
            dot = QRectF(x + 1, y + 1, size - 2, size - 2)
            p.setPen(QPen(colour, 2))
            p.setBrush(colour if kind.startswith("W") else Qt.NoBrush)
            p.drawEllipse(dot)
            x += size + gap

    def _star(self, p, side, words, y, left):
        face, name, line = side.star
        x = words.right() + 4 if left else words.left() - 4 - 138
        picture = QRectF(x if left else x + 138 - FACE, y + 6, FACE, FACE)
        p.drawPixmap(picture, face, QRectF(face.rect()))
        tx = picture.right() + 8 if left else x
        align = Qt.AlignLeft if left else Qt.AlignRight
        self._text(p, QRectF(tx, y + 14, 80, 17), name, 12, QFont.DemiBold,
                   TOKENS["text"], align)
        self._text(p, QRectF(tx, y + 31, 80, 16), line, 12, QFont.Bold,
                   TOKENS["text_strong"], align)
