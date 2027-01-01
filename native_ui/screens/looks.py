# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Themes: pick how the app looks, or how one page looks.

Ready-made themes, and a theme of your own built from set choices
(colours, accent, text size, corners and so on). native_ui.skin does the
drawing; this page only chooses.
"""
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import (QComboBox, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QVBoxLayout, QWidget)

from native_ui import skin

from ..theme import style_text
from .base import BaseScreen, clear_layout

_COLUMNS = 5


class ThemePreview(QWidget):
    """A small page drawn in a look. Clickable when it has a name."""

    picked = Signal()

    def __init__(self, look, name="", about="", chosen=False, big=False):
        super().__init__()
        self._look, self._name = skin.clean(look), name
        self._chosen, self._big = chosen, big
        self.setMinimumSize(*((340, 260) if big else (150, 124)))
        self.setMaximumHeight(330 if big else 132)
        if name:
            self.setCursor(Qt.PointingHandCursor)
            self.setFocusPolicy(Qt.StrongFocus)
            self.setToolTip(about)
            self.setAccessibleName(f"{name} theme. {about}")

    def show_look(self, look):
        self._look = skin.clean(look)
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self._name:
            self.picked.emit()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.picked.emit()
        else:
            super().keyPressEvent(event)

    def _font(self, px, heavy=False):
        font = QFont()
        font.setFamilies(skin.families(self._look))
        font.setPixelSize(max(7, round(px * skin.text_scale(self._look))))
        font.setWeight(QFont.Bold if heavy else QFont.Normal)
        return font

    def paintEvent(self, _event):
        t = {k: skin.plain(v) for k, v in skin.tones(self._look).items()
             if isinstance(v, str)}
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        k = 2.0 if self._big else 1.0
        heavy = self._look["lettering"] == "heavy"
        corner = {"square": 0, "soft": 4, "round": 8}[
            self._look["corners"]] * (1.5 if self._big else 1)
        gap = {"tight": 0.7, "normal": 1.0, "roomy": 1.35}[
            self._look["spacing"]]
        caption = 24 if self._name else 0
        page = QRectF(self.rect()).adjusted(2, 2, -2, -2 - caption)
        p.setPen(Qt.NoPen)
        p.setBrush(t["bg"])
        p.drawRoundedRect(page, 5, 5)
        # the page's name, and the menu where this theme puts it
        p.setBrush(t["panel"])
        p.drawRect(QRectF(page.x(), page.y() + 3, page.width(), 13 * k))
        p.setPen(t["text_strong"])
        p.setFont(self._font(8 * k, True))
        p.drawText(QRectF(page.x() + 8, page.y() + 3, page.width(), 13 * k),
                   Qt.AlignVCenter, "Home")
        p.setPen(Qt.NoPen)
        place, rail = self._look["menu"], 14 * k
        body = QRectF(page.x(), page.y() + 16 * k + 3, page.width(),
                      page.height() - 16 * k - 3)
        if place == "top":
            for i in range(5):
                p.setBrush(t["accent" if not i else "muted"])
                p.drawRoundedRect(QRectF(
                    body.x() + 8 + i * 20 * k, body.y() + 2 * k,
                    14 * k, 2.5 * k), 1, 1)
            body.adjust(0, 5 * k, 0, 0)
        else:
            left = place == "left"
            side = QRectF(body.x() if left else body.right() - rail,
                          body.y(), rail, body.height())
            p.setBrush(t["panel"])
            p.drawRect(side)
            for i in range(5):
                p.setBrush(t["accent" if not i else "muted"])
                p.drawRoundedRect(QRectF(
                    side.x() + 3 * k, side.y() + (4 + i * 8) * k,
                    8 * k, 3 * k), 1, 1)
            body.adjust(rail if left else 0, 0, 0 if left else -rail, 0)
        # a panel with three players
        box = body.adjusted(7, 4 * k, -7, -5 * k)
        boxes = self._look["boxes"]
        p.setPen(Qt.NoPen if boxes in ("filled", "open")
                 else t["border_strong"])
        p.setBrush(Qt.NoBrush if boxes == "open" else t["panel"])
        p.drawRoundedRect(box, corner, corner)
        line = 12.5 * k * gap
        y = box.y() + 3 * k
        heads = self._look["headings"]
        p.setPen(Qt.NoPen)
        if heads == "block":
            p.setBrush(t["accent_dark"])
            p.drawRect(QRectF(box.x(), box.y(), box.width(), line + 3 * k))
        elif heads != "plain":
            p.setBrush(t["accent"])
            p.drawRect(QRectF(box.x(), y + line - 1, box.width(), 1.5)
                       if heads == "ruled" else
                       QRectF(box.x(), y, 2.5 * k, line))
        p.setPen(skin.plain(skin.best_text_on(skin.tones(
            self._look)["accent_dark"])) if heads == "block"
            else t["text_strong"])
        p.setFont(self._font(7.5 * k, True))
        p.drawText(QRectF(box.x() + 8, y, box.width(), line),
                   Qt.AlignVCenter, "Roster")
        for i, (name, rating, hue) in enumerate((
                ("A. Centre", "88", "#e8b34b"), ("B. Winger", "81", "#166534"),
                ("C. Defender", "67", "#7f1d1d"))):
            y += line
            if y + line > box.bottom() - 2:
                break
            if i == 1:
                p.setPen(Qt.NoPen)
                p.setBrush(t["selection"])
                p.drawRect(QRectF(box.x() + 1, y, box.width() - 2, line))
            p.setPen(t["text"])
            p.setFont(self._font(8 * k, heavy))
            p.drawText(QRectF(box.x() + 8, y, box.width(), line),
                       Qt.AlignVCenter, name)
            pill = QRectF(box.right() - 24 * k, y + 1, 18 * k, line - 2)
            bg, fg = skin.badge(hue, "#ffffff", look=self._look)
            p.setPen(Qt.NoPen)
            p.setBrush(skin.plain(bg))
            r = min(corner * 1.6, pill.height() / 2)
            p.drawRoundedRect(pill, r, r)
            p.setPen(skin.plain(fg))
            p.drawText(pill, Qt.AlignCenter, rating)
        if self._big and y + 2.4 * line < box.bottom():
            button = QRectF(box.x() + 8, y + 1.5 * line, 96, 26)
            p.setPen(Qt.NoPen)
            p.setBrush(t["accent_dark"])
            p.drawRoundedRect(button, corner, corner)
            p.setPen(skin.plain(skin.best_text_on(
                skin.tones(self._look)["accent_dark"])))
            p.drawText(button, Qt.AlignCenter, "Continue")
        if self._name:
            p.setPen(skin.plain(skin.tone(
                "accent" if self._chosen else "text")))
            font = QFont()
            font.setPixelSize(12)
            font.setBold(True)
            p.setFont(font)
            p.drawText(QRectF(4, page.bottom() + 2, self.width() - 8, 20),
                       Qt.AlignVCenter,
                       ("✓ " if self._chosen else "") + self._name)
        if self._chosen or self.hasFocus():
            pen = p.pen()
            pen.setColor(skin.plain(skin.tone("accent")))
            pen.setWidth(2)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(page, 5, 5)


def page_names(main):
    """[(label, page)] of every page that can have its own look."""
    labels = getattr(main, "_SCREEN_LABELS", {})
    skip = {"looks", "records", "team_analytics", "launcher"}
    found = {n: str(labels.get(n) or n.replace("_", " ")).title()
             for n in getattr(main, "_screen_classes", {}) if n not in skip}
    found["hub"] = "Home"
    return sorted((label, page) for page, label in found.items())


class LooksScreen(BaseScreen):
    title = "Themes"

    def _build_body(self):
        self._page = None           # None: the whole app
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Change the look of"))
        self.where = QComboBox()
        self.where.setMaxVisibleItems(24)
        self.where.setMinimumWidth(240)
        self.where.setAccessibleName("What the theme applies to")
        self.where.activated.connect(
            lambda _i: self.edit(self.where.currentData()))
        bar.addWidget(self.where)
        self.follow = QPushButton("Follow the app again")
        self.follow.clicked.connect(lambda _c=False: self._choose(None))
        bar.addWidget(self.follow)
        self.home = QPushButton("Customize Home in depth")
        self.home.setToolTip("Move, resize, hide and paint the widgets on "
                             "Home, and pick its colours one by one")
        self.home.clicked.connect(lambda _c=False: self._customize_home())
        bar.addWidget(self.home)
        self.theirs = QPushButton("Use the theme's Home layout")
        self.theirs.setToolTip("Home's widgets go back to where this theme "
                               "puts them. Their colours stay.")
        self.theirs.clicked.connect(lambda _c=False: self._theme_home())
        bar.addWidget(self.theirs)
        self.note = QLabel("")
        style_text(self.note, "muted", 12)
        bar.addWidget(self.note, 1)
        self._layout.addLayout(bar)

        self._cards = QGridLayout()
        self._cards.setSpacing(10)
        self._layout.addLayout(self._cards)

        lower = QHBoxLayout()
        lower.setSpacing(18)
        left = QVBoxLayout()
        left.setSpacing(6)
        head = QLabel("Make it your own")
        head.setObjectName("panel-title")
        left.addWidget(head)
        self._chips, self._rows = {}, {}
        grid = QGridLayout()
        grid.setVerticalSpacing(6)
        for row, (key, (label, choices)) in enumerate(skin.OPTIONS.items()):
            name = QLabel(label)
            style_text(name, "text_soft", 12.5, 700)
            grid.addWidget(name, row, 0)
            line = QHBoxLayout()
            line.setSpacing(5)
            for value, text in choices:
                chip = QPushButton(text)
                chip.setObjectName("chip-btn")
                chip.setCheckable(True)
                chip.setAccessibleName(f"{label}: {text}")
                chip.clicked.connect(
                    lambda _c=False, k=key, v=value: self._set(k, v))
                self._chips[key, value] = chip
                line.addWidget(chip)
            self._rows[key] = [name, *(self._chips[key, v]
                                       for v, _t in choices)]
            line.addStretch(1)
            grid.addLayout(line, row, 1)
        grid.setColumnStretch(1, 1)
        left.addLayout(grid)
        keep = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText("Name your theme")
        self.name.setMaxLength(40)
        self.name.setMaximumWidth(240)
        self.name.returnPressed.connect(self._save)
        keep.addWidget(self.name)
        save = QPushButton("Save as my theme")
        save.clicked.connect(lambda _c=False: self._save())
        keep.addWidget(save)
        self.drop = QPushButton("Delete this theme")
        self.drop.setObjectName("danger-btn")
        self.drop.clicked.connect(lambda _c=False: self._forget())
        keep.addWidget(self.drop)
        keep.addStretch(1)
        left.addLayout(keep)
        left.addStretch(1)
        lower.addLayout(left, 3)
        right = QVBoxLayout()
        self.preview_head = QLabel("")
        self.preview_head.setObjectName("panel-title")
        right.addWidget(self.preview_head)
        self.preview = ThemePreview(skin.app(), big=True)
        right.addWidget(self.preview)
        right.addStretch(1)
        lower.addLayout(right, 2)
        self._layout.addLayout(lower)
        self._layout.addStretch(1)

    # -- choosing ----------------------------------------------------------

    def edit(self, page):
        self._page = page
        self.refresh()

    def _now(self):
        return (skin.page_look(self._page) if self._page else None) \
            or skin.app()

    def _choose(self, look):
        if self._page:
            skin.set_page(self._page, look)
        elif look:
            skin.set_app(look)
        main = self.main_window
        if main is not None and hasattr(main, "apply_look"):
            main.apply_look()       # refreshes this page too
        else:
            self.refresh()

    def _customize_home(self):
        main = self.main_window
        main.show_screen("hub")
        main.hub._open_customize_menu()

    def _theme_home(self):
        self.main_window.hub._hub_reset_layout()
        self.refresh()

    def _set(self, key, value):
        self._choose({**self._now(), key: value})

    def _mine(self):
        """The saved theme now in use, if it is one of the player's."""
        now = self._now()
        return next((n for n, k in skin.saved().items() if k == now), None)

    def _save(self):
        if skin.save(self.name.text(), self._now()):
            self.name.clear()
            self.refresh()
        else:
            self.name.setFocus()

    def _forget(self):
        mine = self._mine()
        if mine:
            skin.forget(mine)
            self.refresh()

    # -- drawing -----------------------------------------------------------

    def refresh(self):
        now, page = self._now(), self._page
        main = self.main_window
        self.where.clear()
        self.where.addItem("The whole app", None)
        for label, name in page_names(main):
            own = skin.page_look(name) is not None
            self.where.addItem(label + ("  (own look)" if own else ""), name)
        self.where.setCurrentIndex(max(0, self.where.findData(page)))
        own = bool(page) and skin.page_look(page) is not None
        self.follow.setVisible(own)
        self.home.setVisible(page in (None, "hub")
                             and bool(getattr(main, "hub", None)))
        hub = getattr(main, "hub", None)
        mine_home = bool(getattr(hub, "_hub_own", False))
        self.theirs.setVisible(mine_home and page in (None, "hub"))
        painted = getattr(getattr(main, "hub", None), "_is_default_theme",
                          lambda: True)()
        if page and not own:
            note = "This page follows the app. Pick anything to change it."
        elif page == "hub" and not painted:
            note = ("Home also has its own colours, set in Customize Home "
                    "Screen. Choose Match the app there to use these.")
        elif page not in (None, "hub"):
            note = "Only this page looks like this."
        elif mine_home:
            note = ("Home keeps the layout you made. Use the theme's to "
                    "swap it.")
        elif page:
            note = "Only this page looks like this."
        else:
            note = "Every page without a look of its own."
        self.note.setText(note)

        clear_layout(self._cards)
        mine = self._mine()
        cards = [(n, about, look, skin.theme_of(now) == key)
                 for key, (n, about, look) in skin.THEMES.items()]
        cards += [(n, "Your own theme.", look, n == mine)
                  for n, look in sorted(skin.saved().items())]
        for i, (name, about, look, chosen) in enumerate(cards):
            card = ThemePreview(look, name, about, chosen)
            card.picked.connect(lambda look=look: self._choose(look))
            self._cards.addWidget(card, i // _COLUMNS, i % _COLUMNS)
        for (key, value), chip in self._chips.items():
            chip.setChecked(now[key] == value)
        for key, parts in self._rows.items():
            shown = (key not in skin.APP_ONLY or not page) and (
                key != "home" or page in (None, "hub"))
            for part in parts:
                part.setVisible(shown)
        self.drop.setVisible(mine is not None)
        self.preview.show_look(now)
        self.preview_head.setText(
            self.where.currentText() if page else "The whole app")


def editing(main, page):
    """Open the page's own look for editing ("Theme for This Page")."""
    scroll = getattr(main, "_screens", {}).get("looks")
    screen = scroll.widget() if hasattr(scroll, "widget") else scroll
    if screen is not None and page and page != "looks":
        screen.edit(page)
