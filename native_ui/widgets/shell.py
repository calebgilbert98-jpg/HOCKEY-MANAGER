"""The frame every page sits in: the sidebar and the search box.

The top bar makes the buttons and decides when they may be seen (see
main_window.TopBar). The sidebar takes those same buttons in and draws
them as a list, so there is one set of them whichever way they are laid
out.
"""
import re

from PySide6.QtCore import QEvent, QPoint, QRectF, QSettings, Qt
from PySide6.QtGui import QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (QBoxLayout, QFrame, QLabel, QLineEdit, QListWidget, QSizePolicy,
                               QListWidgetItem, QPushButton, QScrollArea,
                               QSpacerItem, QToolButton, QVBoxLayout, QWidget)

from native_ui import icons, skin
from native_ui.theme import TOKENS
from native_ui.wording import sentence

WIDE, SLIM = 204, 56
_ICONS = {"Home": "home", "Inbox": "inbox", "Save": "save", "Game": "menu",
          "Club": "club", "Front office": "office", "League": "league",
          "Transactions": "trade", "Finances": "money",
          "Systems": "systems", "Collapse": "back", "Expand": "forward"}
# Pages are laid out for about 1300 px. Under this the names fold away
# unless the player says otherwise.
ROOMY = 1500


class RailButton:
    """Mixed into a nav button: once it lives in the sidebar (`rail` is
    set) it draws itself as an icon, a name and a count."""
    rail = None
    rail_name = ""
    rail_open = None        # a section: is its list open

    def paintEvent(self, event):
        if self.rail is None:
            super().paintEvent(event)
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect()).adjusted(8, 1, -8, -1)
        on, over = self.isChecked(), self.underMouse() and self.isEnabled()
        if on or over:
            painter.setPen(Qt.NoPen)
            painter.setBrush(skin.QColor(
                TOKENS["surface"] if on else TOKENS["panel_alt"]))
            painter.drawRoundedRect(box, 7, 7)
        if self.hasFocus():
            painter.setPen(skin.QColor(TOKENS["accent_light"]))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(box.adjusted(.5, .5, -.5, -.5), 7, 7)
        ink = skin.QColor(TOKENS["text_strong"] if on or over
                          else TOKENS["text_soft"])
        mark = skin.QColor(TOKENS["accent"]) if on else ink
        slim = self.rail.slim
        if self.rail.place == "top":
            self._paint_tab(painter, box.adjusted(-6, 0, 6, 0), ink, mark,
                            on)
            painter.end()
            return
        x = box.center().x() - 9 if slim else box.left() + 10
        icons.draw(painter, _ICONS.get(self.rail_name, "menu"),
                   QRectF(x, box.center().y() - 9, 18, 18), mark)
        count = (re.findall(r"\d+", self.text()) or [""])[0]
        if slim:
            if count:
                painter.setPen(Qt.NoPen)
                painter.setBrush(skin.QColor(TOKENS["danger"]))
                painter.drawEllipse(QRectF(x + 14, box.top() + 5, 8, 8))
            painter.end()
            return
        font = QFont(self.font())
        font.setPixelSize(13)
        font.setLetterSpacing(QFont.AbsoluteSpacing, 0)
        font.setWeight(QFont.DemiBold if on else QFont.Medium)
        painter.setFont(font)
        painter.setPen(ink)
        painter.drawText(box.adjusted(40, 0, -30, 0),
                         Qt.AlignVCenter | Qt.AlignLeft, self.rail_name)
        if count:
            font.setPixelSize(11)
            font.setWeight(QFont.DemiBold)
            painter.setFont(font)
            wide = max(20, painter.fontMetrics().horizontalAdvance(count) + 12)
            pill = QRectF(box.right() - wide - 8, box.center().y() - 9,
                          wide, 18)
            painter.setPen(Qt.NoPen)
            painter.setBrush(skin.plain(TOKENS["danger2"]))
            painter.drawRoundedRect(pill, 9, 9)
            painter.setPen(skin.plain("#ffffff"))
            painter.drawText(pill, Qt.AlignCenter, count)
        elif self.rail_open is not None:
            icons.draw(painter, "down" if self.rail_open else "forward",
                       QRectF(box.right() - 24, box.center().y() - 7, 14, 14),
                       skin.QColor(TOKENS["faint"]))
        painter.end()


    def _tab_font(self, on=True):
        font = QFont(self.font())
        font.setPixelSize(13)
        font.setLetterSpacing(QFont.AbsoluteSpacing, 0)
        font.setWeight(QFont.DemiBold if on else QFont.Medium)
        return font

    def tab_width(self, icons_too):
        """Room this button wants in a menu along the top."""
        count = re.findall(r"\d+", self.text())
        return (QFontMetrics(self._tab_font()).horizontalAdvance(
            self.rail_name) + 22 + (22 if icons_too else 0)
            + (26 if count else 0)
            + (14 if self.rail_open is not None else 0))

    def _paint_tab(self, painter, box, ink, mark, on):
        """A name in the menu along the top, underlined when it is open."""
        x = box.left() + 9
        if self.rail.tab_icons:
            icons.draw(painter, _ICONS.get(self.rail_name, "menu"),
                       QRectF(x, box.center().y() - 8, 16, 16), mark)
            x += 22
        font = self._tab_font(on)
        painter.setFont(font)
        painter.setPen(ink)
        text = QRectF(x, box.top(), box.right() - x, box.height())
        painter.drawText(text, Qt.AlignVCenter | Qt.AlignLeft,
                         self.rail_name)
        end = x + painter.fontMetrics().horizontalAdvance(self.rail_name)
        count = (re.findall(r"\d+", self.text()) or [""])[0]
        if count:
            font.setPixelSize(11)
            painter.setFont(font)
            pill = QRectF(end + 6, box.center().y() - 8, 20, 16)
            painter.setPen(Qt.NoPen)
            painter.setBrush(skin.plain(TOKENS["danger2"]))
            painter.drawRoundedRect(pill, 8, 8)
            painter.setPen(skin.plain("#ffffff"))
            painter.drawText(pill, Qt.AlignCenter,
                             count if len(count) < 3 else "99")
        elif self.rail_open is not None:
            icons.draw(painter, "down",
                       QRectF(end + 4, box.center().y() - 5, 11, 11),
                       skin.QColor(TOKENS["faint"]))
        if on:
            painter.setPen(Qt.NoPen)
            painter.setBrush(mark)
            painter.drawRect(QRectF(box.left() + 9, box.bottom() - 2,
                                    box.width() - 18, 2.5))


class NavPush(RailButton, QPushButton):
    pass


class NavTool(RailButton, QToolButton):
    pass


class SideBar(QWidget):
    """Home, Inbox, the six sections with the open one's pages under it,
    then Save and the Game menu."""

    def __init__(self, main_window, topbar):
        super().__init__()
        self.setObjectName("sidebar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self._main, self._bar = main_window, topbar
        self.slim = False
        self.place = "left"     # or "right", or "top"
        self.tab_icons = True
        self._open = None
        self._links = {}
        self._screen = None
        self.setStyleSheet(
            "QWidget#sidebar { background: %s; border-right: 1px solid %s; }"
            "QWidget#sidebar[place=\"right\"] { border-right: none;"
            " border-left: 1px solid %s; }"
            "QWidget#sidebar[place=\"top\"] { border-right: none;"
            " border-bottom: 1px solid %s; }"
            "QPushButton#rail-link { background: transparent; border: none;"
            " border-radius: 6px; color: %s; font-size: 12.5px;"
            " text-align: left; padding: 4px 8px 4px 40px;"
            " margin: 0px 8px; }"
            "QPushButton#rail-link:hover { color: %s; background: %s; }"
            "QPushButton#rail-link:disabled { color: %s; }"
            "QPushButton#rail-link:checked { color: %s;"
            " font-weight: 600; background: %s; }"
            "QPushButton#rail-link:focus { border: 1px solid %s; }"
            % (TOKENS["panel"], *[TOKENS["border"]] * 3, TOKENS["muted"],
               TOKENS["text_strong"], TOKENS["panel_alt"], TOKENS["faint"],
               TOKENS["text_strong"], TOKENS["panel_alt"],
               TOKENS["accent_light"]))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 10, 0, 10)
        outer.setSpacing(2)
        self._adopt(topbar.home_btn, "Home", outer)
        topbar.home_btn.setObjectName("home-btn")
        topbar.home_btn.setAccessibleName("Home (hub)")
        self._adopt(topbar.inbox_btn, "Inbox", outer)
        self._gaps = [QSpacerItem(0, 10), QSpacerItem(0, 6)]
        outer.addItem(self._gaps[0])
        self._area = QScrollArea()
        self._area.setObjectName("rail-area")
        self._area.setWidgetResizable(True)
        self._area.setFrameShape(QFrame.NoFrame)
        self._area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._area.setStyleSheet(
            "QScrollArea#rail-area, QWidget#rail-list"
            " { background: transparent; border: none; }"
            "QScrollBar:vertical { width: 6px; background: transparent; }"
            "QScrollBar::handle:vertical { background: %s; min-height: 24px;"
            " border-radius: 3px; }" % TOKENS["border_strong"])
        inner = QWidget()
        inner.setObjectName("rail-list")
        rows = QVBoxLayout(inner)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(2)
        self._lists = {}
        for section, button in topbar._nav_buttons.items():
            self._adopt(button, sentence(section), rows)
            button.rail_open = False
            pages = QWidget()
            pages.setObjectName("rail-list")
            held = QVBoxLayout(pages)
            held.setContentsMargins(0, 0, 0, 6)
            held.setSpacing(0)
            pages.hide()
            rows.addWidget(pages)
            self._lists[section] = pages
        rows.addStretch()
        self._area.setWidget(inner)
        outer.addWidget(self._area, 1)
        outer.addItem(self._gaps[1])
        self._adopt(topbar.save_btn, "Save", outer)
        self._adopt(topbar.game_btn, "Game", outer)
        self.fold_btn = NavPush("")
        self.fold_btn.setObjectName("nav-btn")
        self.fold_btn.setCursor(Qt.PointingHandCursor)
        self.fold_btn.setFocusPolicy(Qt.NoFocus)
        self.fold_btn.clicked.connect(self._fold)
        self._adopt(self.fold_btn, "Collapse", outer)
        self.set_slim(False)

    def _adopt(self, button, name, layout):
        button.rail, button.rail_name = self, name
        button.setMinimumWidth(0)
        button.setFixedHeight(34)
        button.setSizePolicy(button.sizePolicy().Policy.Ignored,
                             button.sizePolicy().Policy.Fixed)
        layout.addWidget(button)

    @staticmethod
    def _stored():
        return QSettings("Puck Dynasty", "Sidebar")

    def _buttons(self):
        bar = self._bar
        return [bar.home_btn, bar.inbox_btn, *bar._nav_buttons.values(),
                bar.save_btn, bar.game_btn]

    def set_place(self, place):
        """Down the left or right side, or along the top."""
        self.place = place
        top = place == "top"
        self.setProperty("place", place)
        self.style().unpolish(self)
        self.style().polish(self)
        way = QBoxLayout.LeftToRight if top else QBoxLayout.TopToBottom
        rows = self._area.widget().layout()
        self.layout().setDirection(way)
        rows.setDirection(way)
        self.layout().setContentsMargins(
            *((8, 1, 8, 1) if top else (0, 10, 0, 10)))
        self.fold_btn.setVisible(not top)
        self._area.setVerticalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff if top else Qt.ScrollBarAsNeeded)
        if not top:
            self.setMinimumHeight(0)
            self.setMaximumHeight(16777215)
            self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
            for button in self._buttons():
                button.setMinimumWidth(0)
                button.setMaximumWidth(16777215)
                button.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

    def _fit_top(self, window_width):
        self.setMinimumWidth(0)
        self.setMaximumWidth(16777215)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(40)
        buttons = self._buttons()
        self.tab_icons = sum(
            b.tab_width(True) + 2 for b in buttons) + 24 < window_width
        for button in buttons:
            button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            button.setFixedWidth(button.tab_width(self.tab_icons))

    def fit(self, window_width):
        """Names or icons only: the player's choice, else what fits."""
        if self.place == "top":
            self.set_slim(False)
            self._fit_top(window_width)
            return
        chosen = str(self._stored().value("folded", "") or "")
        self.set_slim(chosen == "yes" if chosen else window_width < ROOMY)

    def _fold(self):
        self._stored().setValue("folded", "no" if self.slim else "yes")
        self.fit(self.window().width())

    def set_slim(self, slim):
        """Icons only, for narrow windows: a section opens its menu."""
        self.slim = bool(slim)
        top = self.place == "top"
        if not top:
            self.setFixedWidth(SLIM if slim else WIDE)
        for button in self._bar._nav_buttons.values():
            button.setPopupMode(QToolButton.InstantPopup if slim or top
                                else QToolButton.DelayedPopup)
        self._show_lists()
        self.fold_btn.rail_name = "Expand" if slim else "Collapse"
        for button in self.findChildren(RailButton):
            if button.property("rail-tip") or not button.toolTip():
                button.setProperty("rail-tip", True)
                button.setToolTip(button.rail_name if slim else "")
            button.update()

    def _fill(self, section):
        """The open section's pages, from the menu that lists them."""
        pages = self._lists[section]
        menu = getattr(self._main, "_nav_menus", {}).get(section)
        if menu is None:
            return
        actions = [a for a in menu.actions() if not a.isSeparator()
                   and a.data() != "inbox"]
        if getattr(pages, "_made_from", None) != len(actions):
            pages._made_from = len(actions)
            layout = pages.layout()
            while layout.count():
                layout.takeAt(0).widget().deleteLater()
            for action in actions:
                # "Analytics (Player + Team)": the aside goes in the tip,
                # and no name may push the sidebar's contents wider.
                name = action.text()
                link = QPushButton(
                    name.split(" (")[0].removesuffix(" Systems"))
                link._name = name
                link.setMinimumWidth(0)
                link.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
                link.setObjectName("rail-link")
                link.setCheckable(True)
                link.setCursor(Qt.PointingHandCursor)
                link.setFixedHeight(27)
                link._action = action
                link.clicked.connect(lambda _c=False, a=action: a.trigger())
                layout.addWidget(link)
            self._links[section] = [layout.itemAt(i).widget()
                                    for i in range(layout.count())]
        for link in self._links.get(section, ()):
            link.setChecked(link._action.data() == self._screen)
            link.setEnabled(link._action.isEnabled())
            link.setToolTip(link._action.statusTip() or (
                link._name if link._name != link.text() else ""))

    def _show_lists(self):
        for section, pages in self._lists.items():
            on = (section == self._open and not self.slim
                  and self.place != "top")
            if on:
                self._fill(section)
            pages.setVisible(on)
            button = self._bar._nav_buttons[section]
            button.rail_open = on
            button.update()

    def go_to(self, section, screen):
        """The page that is up now, and the section it belongs to."""
        self._screen = screen
        if section in self._lists:
            self._open = section
        elif screen in ("hub", "inbox"):
            self._open = None
        with skin.app_look():
            self._show_lists()


class JumpBox(QLineEdit):
    """Type a few letters to open any page, club or player."""

    def __init__(self, main_window):
        super().__init__()
        self._main = main_window
        self.setObjectName("jump-box")
        self.setPlaceholderText("Search players, clubs and pages")
        self.setAccessibleName("Search players, clubs and pages")
        self.setToolTip("Ctrl+K")
        # Reached by a click or Ctrl+K, never by a page opening: the
        # letters a page listens for would land in here.
        self.setFocusPolicy(Qt.ClickFocus)
        self.setClearButtonEnabled(True)
        self.list = None
        self.textChanged.connect(self._look_up)

    def matches(self, text, most=9):
        """[(title, note, open it)] best first."""
        text = str(text or "").strip().lower()
        if len(text) < 2:
            return []
        found = []

        def add(kind, title, note, go):
            low = title.lower()
            if low.startswith(text):
                rank = 0
            elif any(w.startswith(text) for w in low.split()):
                rank = 1
            elif text in low:
                rank = 2
            else:
                return
            found.append((rank, kind, title, note, go))

        seen = set()
        for section, menu in getattr(self._main, "_nav_menus", {}).items():
            for action in menu.actions():
                name = action.text().replace("&&", "&")
                if action.isSeparator() or not name or name in seen \
                        or not action.isEnabled():
                    continue
                seen.add(name)
                add(0, name, sentence(section), action.trigger)
        game = getattr(self._main, "game", None)
        league = getattr(getattr(game, "game_manager", None) or game,
                         "league", None) or getattr(game, "league", None)
        for team in list(getattr(league, "teams", None) or []):
            name = str(getattr(team, "team_name", "") or "")
            add(1, name, "Club", lambda n=name: self._main.open_team(n))
            for squad, where in (("roster", ""), ("ahl_roster", "AHL"),
                                 ("prospects", "Prospect")):
                for p in list(getattr(team, squad, None) or []):
                    add(2, str(getattr(p, "full_name", "") or ""),
                        " · ".join(x for x in (name, where) if x),
                        lambda p=p: self._main.show_player(p))
        found.sort(key=lambda f: f[:3])
        return [f[2:] for f in found[:most]]

    def _look_up(self, text):
        with skin.app_look():
            self._offer(self.matches(text))

    def _offer(self, rows):
        if self.list is None:
            if not rows:
                return
            self.list = QListWidget(self.window())
            self.list.setObjectName("jump-list")
            self.list.setFocusPolicy(Qt.NoFocus)
            self.list.itemClicked.connect(self._open)
        self.list.setStyleSheet(
            "QListWidget#jump-list { background: %s; border: 1px solid %s;"
            " border-radius: 8px; padding: 4px; font-size: 13px; }"
            "QListWidget#jump-list::item { padding: 6px 8px;"
            " border-radius: 5px; color: %s; }"
            "QListWidget#jump-list::item:selected { background: %s;"
            " color: %s; }"
            % (TOKENS["panel_alt"], TOKENS["border_strong"], TOKENS["text"],
               TOKENS["selection"], TOKENS["text_strong"]))
        self.list.clear()
        for title, note, go in rows:
            item = QListWidgetItem(f"{title}   ·   {note}")
            item.setData(Qt.UserRole, go)
            self.list.addItem(item)
        if not rows:
            self.list.hide()
            return
        self.list.setCurrentRow(0)
        at = self.mapTo(self.window(), QPoint(0, self.height() + 4))
        self.list.setGeometry(at.x(), at.y(), max(self.width(), 360),
                              12 + 32 * len(rows))
        self.list.show()
        self.list.raise_()

    def _open(self, item=None):
        item = item or (self.list.currentItem() if self.list else None)
        if item is None:
            return
        go = item.data(Qt.UserRole)
        self.put_away()
        go()

    def put_away(self):
        self.clear()
        if self.list is not None:
            self.list.hide()
        self.clearFocus()

    def event(self, event):
        # Esc is an app-wide shortcut (back); while the list is up it is
        # the search box's.
        if event.type() == QEvent.ShortcutOverride \
                and event.key() in (Qt.Key_Escape, Qt.Key_Space):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_Escape:
            self.put_away()
        elif key in (Qt.Key_Return, Qt.Key_Enter):
            self._open()
        elif key in (Qt.Key_Down, Qt.Key_Up) and self.list is not None \
                and self.list.isVisible():
            step = 1 if key == Qt.Key_Down else -1
            self.list.setCurrentRow(
                (self.list.currentRow() + step) % self.list.count())
        else:
            super().keyPressEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if self.list is not None:
            self.list.hide()


class PageTitle(QLabel):
    """The name of the page, in the one place it is written."""

    def __init__(self):
        super().__init__("")
        self.setObjectName("page-title")
