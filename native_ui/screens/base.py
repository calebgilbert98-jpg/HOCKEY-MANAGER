"""Base screen class for all native UI pages.

Every screen gets a direct reference to the game object and a reference
to the main window for navigation. No HTTP, no serialization -- just
Python method calls.
"""
import logging as _logging
import weakref

from shiboken6 import isValid
_logger = _logging.getLogger(__name__)
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                               QTableWidgetItem,
                               QFrame, QGridLayout, QTableWidget, QHeaderView,
                               QPushButton, QComboBox, QLineEdit, QListWidget,
                               QCheckBox, QRadioButton, QSpinBox,
                               QDoubleSpinBox, QSlider, QTabWidget,
                               QTextEdit, QPlainTextEdit,
                               QStyledItemDelegate, QSizePolicy)
from PySide6.QtCore import Qt, QRect, QSize, QPoint
from PySide6.QtWidgets import QLayout
from native_ui import skin
from native_ui.wording import sentence
from native_ui.theme import (TOKENS, style_text, TYPE, SPACE,
                             TABLE_ROW_H, SCREEN_MARGINS,
                             SCREEN_SPACING)


class FlowLayout(QLayout):
    """Left-to-right layout that wraps to the next line when full.

    Pill/chip rows built on QHBoxLayout force a minimum width wider
    than a 1024px window (tactics systems tab h-scrolled 33px);
    wrapping keeps every pill reachable at any width, EHM-dense.
    """

    def __init__(self, parent=None, spacing=6):
        super().__init__(parent)
        self._items = []
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do_layout(self, rect, test_only):
        m = self.contentsMargins()
        x, y = rect.x() + m.left(), rect.y() + m.top()
        line_height = 0
        right = rect.right() - m.right()
        for item in self._items:
            w, h = item.sizeHint().width(), item.sizeHint().height()
            if x + w > right and line_height > 0:
                x = rect.x() + m.left()
                y += line_height + self.spacing()
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), QSize(w, h)))
            x += w + self.spacing()
            line_height = max(line_height, h)
        return y + line_height + m.bottom() - rect.y()


def left_click(fn):
    """mousePressEvent handler that only fires on the LEFT button.

    Bare ``lambda e: action()`` handlers fired on right-click too --
    right-clicking the hub hero advanced the day (2026-12-24 audit).
    """
    def handler(event):
        try:
            if event is not None and event.button() == Qt.LeftButton:
                fn()
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
    return handler


def clear_layout(layout, keep_stretch=False):
    """Recursively empty a layout, detaching widgets immediately.

    The old per-screen clear loops only deleteLater()'d top-level
    widgets: widgets inside nested sub-layouts were never deleted
    (leaked as children forever), and deleteLater alone leaves the
    whole subtree parented until the event loop drains DeferredDelete
    -- revisiting Free Agents grew 8,095 -> 28,175 children over 5
    refreshes. Detach (setParent(None)) + deleteLater recursively so
    the child count drops now, not whenever Qt gets around to it.
    """
    if layout is None:
        return
    while layout.count() > (1 if keep_stretch else 0):
        item = layout.takeAt(0)
        if item is None:
            continue
        w = item.widget()
        if w is not None:
            w.hide()  # film-review: visible orphan becomes white top-level window
            w.setParent(None)
            w.deleteLater()
            continue
        sub = item.layout()
        if sub is not None:
            clear_layout(sub)
            sub.deleteLater()



def dispose_widget(w):
    """Detach + deleteLater a widget NOW (beta7 leak class).

    deleteLater alone leaves the subtree parented (findChildren still
    sees it, signals still counted) until DeferredDelete drains;
    screens that rebuild pills/cards/tabs on every refresh grew
    without bound between drains. Same doctrine as clear_layout."""
    if w is None:
        return
    try:
        w.hide()  # film-review: visible orphan becomes white top-level window
        w.setParent(None)
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)
    try:
        w.deleteLater()
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)


def clear_tab_pages(tabs):
    """Remove AND dispose every page of a QTabWidget.

    QTabWidget.clear() only removes tabs -- pages stay parented to the
    stack widget forever (staff_detail grew +124 widgets/refresh)."""
    if tabs is None:
        return
    while tabs.count():
        page = tabs.widget(0)
        tabs.removeTab(0)
        dispose_widget(page)


class SortItem(QTableWidgetItem):
    """Table item sorting on a stored key, not display text.

    Plain QTableWidgetItem sorts as text, so "$9.57M" < "$10.0M" is
    False, OVR 9 > 85, and dates scramble. Pass sort_key for numeric/
    date columns; text columns keep default ordering. Consolidates
    the per-screen _SortItem/_NumericItem copies (beta7)."""

    def __init__(self, text, sort_key=None):
        super().__init__(str(text))
        self._sort_key = sort_key
        if sort_key is not None:
            self.setData(Qt.UserRole, sort_key)

    def __lt__(self, other):
        try:
            a = self._sort_key
            b = getattr(other, "_sort_key", None)
            if a is not None and b is not None:
                return a < b
            if a is not None:
                return True
            if b is not None:
                return False
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        return self.text() < other.text()


def ui_scale():
    """Current interface scale factor (Settings > Interface)."""
    try:
        from native_ui.screens.settings import get_ui_scale
        return get_ui_scale()
    except Exception:
        return 1.0


def scaled(px):
    """Scale-aware fixed size: theme_qss grows fonts/padding, so a
    hard-coded 40px strip clips its pills at 150% unless it grows too."""
    return int(round(px * ui_scale()))


# ---- shared style helpers (beta14 lane D) ------------------------------
# Caleb: screens looked like different styles. The drift was mostly
# headers (17px screen title borrowed for sub-panels, or plain caps),
# buttons (hero primary vs plain vs pill copies) and table density.
# New/changed screens use these; the objectNames live in theme.py.

def make_section_header(text, level="sub"):
    """Panel/screen heading at the shared type step.

    level: "title" (17px, screen), "sub" (13px, panel), "caption"
    (11px muted, table/column group)."""
    lab = QLabel(sentence(text))
    lab.setObjectName({"title": "section-header",
                       "caption": "caption"}.get(
                           level, "section-subheader"))
    return lab


def make_caption(text):
    """Muted 12px note under a header/control (one style everywhere)."""
    lab = QLabel(str(text))
    lab.setObjectName("muted-note")
    lab.setWordWrap(True)
    return lab


_BUTTON_KINDS = {"primary": "primary-btn", "chip": "chip-btn",
                 "danger": "danger-btn", "link": "link-btn",
                 "secondary": "", "plain": ""}


def make_button(text, kind="secondary", tooltip=""):
    """Button in a shared kind: primary/chip/danger/link/secondary.

    One primary per view (the main action); everything else is
    secondary or a chip. Chip buttons are checkable by the caller."""
    btn = QPushButton(str(text))
    name = _BUTTON_KINDS.get(kind, "")
    if name:
        btn.setObjectName(name)
    if tooltip:
        btn.setToolTip(tooltip)
    return btn


class _EmptyStateRing(QLabel):
    """Icon ring with a hard size hint: stylesheet polish resets
    min/max size on plain QLabels, squeezing the ring to emoji
    text width inside hub panels (film-verified)."""

    def __init__(self, icon, size):
        super().__init__(str(icon or "🏒"))
        self._ring_size = int(size)

    def sizeHint(self):
        return QSize(self._ring_size, self._ring_size)

    def minimumSizeHint(self):
        return QSize(self._ring_size, self._ring_size)


def designed_empty_state(icon="🏒", title="", body="", actions=(),
                         compact=False):
    """Designed empty state: icon ring, headline, honest body copy and
    a next-action button -- never a lone grey line in a blank box
    (polish lane 3). Navy/gold house style; ``actions`` is a sequence
    of (label, callable) pairs, first one styled primary. Pure UI:
    callers pass navigation callbacks, no game state is touched."""
    card = QFrame()
    card.setObjectName("designed-empty-state")
    card.setAccessibleName(str(title or "Nothing here yet"))
    card.setStyleSheet(
        "QFrame#designed-empty-state {"
        " background: qlineargradient(x1:0, y1:0, x2:1, y2:1,"
        f" stop:0 {TOKENS['panel_alt']}, stop:1 {TOKENS['panel']});"
        f" border: 1px solid {TOKENS['border_strong']};"
        f" border-left: 3px solid {TOKENS['gold']};"
        " border-radius: 8px; }")
    acts = [(str(lbl), fn) for lbl, fn in (actions or ())
            if lbl and callable(fn)]

    def _ring(size):
        ring = _EmptyStateRing(icon, size)
        ring.setAlignment(Qt.AlignCenter)
        # Stylesheet first: polish resets min/max size from the
        # stylesheet box, clobbering an earlier setFixedSize and
        # squeezing the ring to emoji-text width in hub panels.
        ring.setStyleSheet(
            f"background: {TOKENS['surface']};"
            f" border: 2px solid {TOKENS['gold']};"
            f" border-radius: {size // 2}px;"
            f" font-size: {max(15, size * 2 // 5)}px;")
        ring.setFixedSize(size, size)
        ring.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        return ring

    def _head(align):
        head = QLabel(str(title))
        head.setObjectName("designed-empty-title")
        head.setAlignment(align)
        head.setWordWrap(True)
        head.setMinimumWidth(0)
        style_text(head, "text_strong", 13.5 if compact else 16,
                   "bold", extra="background: transparent;")
        return head

    def _body(align):
        sub = QLabel(str(body))
        sub.setObjectName("designed-empty-body")
        sub.setAlignment(align)
        sub.setWordWrap(True)
        sub.setMinimumWidth(0)
        style_text(sub, "muted", 11.5 if compact else 12, None,
                   extra="background: transparent;")
        return sub

    def _buttons(centre):
        brow = QHBoxLayout()
        brow.setSpacing(8)
        if centre:
            brow.addStretch()
        for i, (lbl, fn) in enumerate(acts):
            btn = make_button(lbl, "primary" if i == 0 else "secondary")
            btn.setProperty("empty_state_action", True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, f=fn: f())
            brow.addWidget(btn)
        if centre:
            brow.addStretch()
        return brow

    if compact:
        # Horizontal: icon ring left, headline/body/action right.
        # Hub panels are short; a stacked card inflated every
        # empty widget's minimum height and broke one-screen fit.
        lay = QHBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(10)
        lay.addWidget(_ring(40), 0, Qt.AlignVCenter)
        col = QVBoxLayout()
        col.setSpacing(3)
        col.addStretch()
        if title:
            col.addWidget(_head(Qt.AlignLeft))
        if body:
            col.addWidget(_body(Qt.AlignLeft))
        if acts:
            col.addLayout(_buttons(centre=False))
        col.addStretch()
        lay.addLayout(col, 1)
        return card
    lay = QVBoxLayout(card)
    lay.setContentsMargins(16, 18, 16, 18)
    lay.setSpacing(6)
    lay.addStretch()
    lay.addWidget(_ring(56), 0, Qt.AlignCenter)
    if title:
        lay.addWidget(_head(Qt.AlignCenter))
    if body:
        lay.addWidget(_body(Qt.AlignCenter))
    if acts:
        lay.addLayout(_buttons(centre=True))
    lay.addStretch()
    return card


def make_home_button(screen):
    """⌂ HOME button: the visible mouse route back to the hub.

    The topbar carries sections/INBOX/SAVE/GAME but no Home, the
    brand is a plain label, and the GAME menu has no Hub item --
    the only routes home were Esc (which is really Back: hub only
    at the history root), the "1" key, or pressing Back repeatedly.
    Every BaseScreen identity band carries this button; screens
    with a custom header (player profile) add it via this factory
    so label/style/behaviour stay single-sourced. Visibility is
    career-gated by BaseScreen._refresh_home_btn, mirroring the
    topbar chrome doctrine (no hub-to-nowhere before a career)."""
    btn = QPushButton("⌂ HOME")
    btn.setObjectName("home-btn")
    btn.setToolTip("Back to hub (Home) — shortcut: 1")
    btn.setAccessibleName("Home (hub)")
    btn.setCursor(Qt.PointingHandCursor)
    btn.setStyleSheet(
        "QPushButton#home-btn {"
        f" background: {TOKENS['surface']}; color: {TOKENS['text_soft']};"
        f" border: 1px solid {TOKENS['border_strong']};"
        " border-radius: 4px; padding: 3px 10px;"
        " font-size: 12px; font-weight: 800; letter-spacing: 1px; }"
        "QPushButton#home-btn:hover {"
        f" border-color: {TOKENS['accent']};"
        f" color: {TOKENS['text_strong']}; }}"
        "QPushButton#home-btn:focus {"
        f" border-color: {TOKENS['accent']}; }}")
    btn.clicked.connect(lambda _c=False: screen._go_home())
    btn.setVisible(
        user_team(getattr(screen, "game", None)) is not None
        and getattr(getattr(screen, "main_window", None), "sidebar",
                    None) is None)
    return btn


def apply_table_density(table, row_h=TABLE_ROW_H):
    """Shared table density: row height + no vertical header.

    Font/header sizes come from the theme QSS; screens must not
    re-declare them. Pass a taller row_h only for in-cell controls."""
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(int(row_h))
    table.setAlternatingRowColors(True)
    return table


# ---- canonical position labels (lane B) ---------------------------------
# PlayerPosition.CENTER / "LEFT_WING" / "Left Wing" must never reach a
# table cell: every screen shows LW/C/RW/LD/RD/G (DEFENSE stays "D" --
# inventing a side would be a lie). One mapper, used everywhere.
_POS_ABBR = {
    "CENTER": "C", "CENTRE": "C", "C": "C",
    "LEFT_WING": "LW", "LEFTWING": "LW", "LW": "LW", "L": "LW",
    "RIGHT_WING": "RW", "RIGHTWING": "RW", "RW": "RW", "R": "RW",
    "LEFT_DEFENSE": "LD", "LEFT_DEFENCE": "LD", "LD": "LD",
    "RIGHT_DEFENSE": "RD", "RIGHT_DEFENCE": "RD", "RD": "RD",
    "DEFENSE": "D", "DEFENCE": "D", "D": "D",
    "GOALIE": "G", "GOALTENDER": "G", "G": "G",
}


def pos_abbr(pos):
    """Enum / enum-name / enum-value / prose -> LW/C/RW/LD/RD/G."""
    if pos is None:
        return "?"
    raw = getattr(pos, "name", None) or getattr(pos, "value", None) or pos
    key = str(raw).split(".")[-1].strip().upper().replace(" ", "_")
    key = key.replace("-", "_")
    return _POS_ABBR.get(key, key[:2] if key else "?")


def player_pos(p):
    return pos_abbr(getattr(p, "primary_position", None)
                    or getattr(p, "position", None))


# ---- shared table layout: kill the giant PLAYER column (lane B) ---------
# Root cause was BaseScreen._fit_tables stretching the PLAYER/TEAM/NAME
# column to swallow ALL slack (900px name, 52px POS), copied by screens
# that set Stretch on column 0 / every column. Roster already proved the
# fix (PLAYER ~248 capped, slack spread over flex columns); this is that
# pattern as the shared component. Name columns are capped, slack is
# distributed proportionally, and genuinely flexible prose columns
# (Goal/Progress/Detail/...) may take a larger share -- never all of it.
_NAME_HEADERS = ("PLAYER", "NAME", "TEAM", "CLUB", "PROSPECT", "GOALIE")
# Short-word columns (POT/MORALE/LEADERSHIP/HEALTH/TIER/FORM) are NOT
# flex: footage showed "B 80-84" centred in a 330px POT column.
_FLEX_HEADERS = ("GOAL", "PROGRESS", "DETAIL", "FOCUS", "STATUS", "ROLE",
                 "NOTE", "NOTES", "DESCRIPTION", "RESPONSE",
                 "ENGAGEMENT", "HAPPINESS", "INTENSITY", "TERM")
_HEADER_WIDTHS = {
    "POS": 52, "AGE": 48, "OVR": 56, "#": 48, "C": 40, "GP": 48,
    "G": 44, "A": 44, "PTS": 52, "CAP HIT": 96, "SALARY": 96,
    "COND": 62, "ENERGY": 72, "RISK": 62, "LAST TOI": 76,
    "POT": 96, "LEADERSHIP": 112, "MORALE": 96, "FORM": 72,
    "HEALTH": 96, "TIER": 72,
}
NAME_COL_MAX = 248


def _is_name_header(label):
    u = str(label or "").upper().strip()
    return any(u == h or u.startswith(h + " ") for h in _NAME_HEADERS)


def default_column_width(label):
    u = str(label or "").upper().strip()
    if _is_name_header(u):
        return 232
    if u in _HEADER_WIDTHS:
        return _HEADER_WIDTHS[u]
    if any(u.startswith(h) for h in _FLEX_HEADERS):
        return 132
    return 104


def distribute_column_widths(widths, headers, viewport):
    """Pure: fit `widths` into `viewport`, capping name columns.

    Slack spreads proportionally (flex prose columns weighted 2x);
    overflow shrinks name columns first, then everything to a floor.
    Returns a new list summing to ~viewport (or the caps' sum)."""
    widths = [max(36, int(w or default_column_width(h)))
              for w, h in zip(widths, headers)]
    if viewport is None or viewport < 200 or not widths:
        return widths
    caps = []
    for h in headers:
        u = str(h or "").upper().strip()
        if _is_name_header(u):
            caps.append(NAME_COL_MAX)
        elif any(u.startswith(f) for f in _FLEX_HEADERS):
            caps.append(180)
        elif u in _HEADER_WIDTHS:
            caps.append(_HEADER_WIDTHS[u] + 20)
        else:
            caps.append(180)
    widths = [min(w, c) for w, c in zip(widths, caps)]
    total = sum(widths)
    if total < viewport:
        slack = viewport - total
        weights = [2.0 if any(str(h or "").upper().startswith(f)
                              for f in _FLEX_HEADERS) else 1.0
                   for h in headers]
        # Water-fill proportionally until slack or headroom runs out.
        for _ in range(4):
            room = [max(0, c - w) for w, c in zip(widths, caps)]
            wsum = sum(wt for wt, r in zip(weights, room) if r > 0)
            if slack <= 0 or wsum <= 0:
                break
            used = 0
            for i in range(len(widths)):
                if room[i] <= 0:
                    continue
                add = min(room[i], int(slack * weights[i] / wsum))
                widths[i] += add
                used += add
            slack -= used
            if used == 0:
                break
        if slack > 0:
            # Caps exhausted: spread the rest over non-name columns,
            # none past ~13% of the viewport (footage: POT/FORM at
            # 330px). Leftover slack stays unfilled rather than
            # inflating short-word columns past readability.
            ceiling = max(170, int(viewport * 0.13))
            for _ in range(4):
                # Header-capped short columns (POS/AGE/OVR/POT/...)
                # may take at most cap+40 here -- footage contracts
                # POS/OVR pills inflated to ~200px when this phase
                # ignored their caps, but leaving 400px of table
                # unfilled reads as missing columns.
                room = []
                for w, h, c in zip(widths, headers, caps):
                    if _is_name_header(h):
                        room.append(0)
                    elif str(h or "").upper().strip() in _HEADER_WIDTHS:
                        room.append(max(0, min(c + 40, ceiling) - w))
                    else:
                        room.append(max(0, ceiling - w))
                wsum = sum(w for w, r in zip(widths, room) if r > 0)
                if slack <= 0 or wsum <= 0:
                    break
                used = 0
                for i in range(len(widths)):
                    if room[i] <= 0:
                        continue
                    add = min(room[i], int(slack * widths[i] / wsum))
                    widths[i] += add
                    used += add
                slack -= used
                if used == 0:
                    break
    elif total > viewport:
        over = total - viewport
        # Shrink name columns to 170 first, then all to floors.
        for floor_name, floor_other in ((170, 44), (130, 36), (110, 30)):
            for i, h in enumerate(headers):
                if over <= 0:
                    break
                floor = floor_name if _is_name_header(h) else floor_other
                cut = min(over, max(0, widths[i] - floor))
                widths[i] -= cut
                over -= cut
        if over > 0 and sum(widths) > viewport:
            # Last resort: proportional squeeze so the table NEVER
            # needs a horizontal scrollbar at usable widths.
            scale = viewport / sum(widths)
            widths = [max(28, int(w * scale)) for w in widths]
            while sum(widths) > viewport:
                i = max(range(len(widths)), key=lambda j: widths[j])
                if widths[i] <= 28:
                    break
                widths[i] -= 1
    return widths


def head_like_column(table):
    """A column's heading stands where its cells do: over the names on
    the left, over the figures in the middle."""
    if not table.rowCount():
        return
    for c in range(table.columnCount()):
        head, cell = table.horizontalHeaderItem(c), table.item(0, c)
        if head is None or cell is None:
            continue
        side = cell.textAlignment() & int(Qt.AlignHorizontal_Mask)
        head.setTextAlignment((side or int(Qt.AlignLeft))
                              | int(Qt.AlignVCenter))


def apply_table_layout(table, widths=None):
    """Shared column policy for any QTableWidget.

    Interactive columns at sane widths; no Stretch (the giant-column
    source). BaseScreen._fit_tables distributes real viewport slack
    on show/resize via distribute_column_widths()."""
    headers = []
    for c in range(table.columnCount()):
        item = table.horizontalHeaderItem(c)
        headers.append(item.text() if item else "")
    if widths is None:
        widths = [default_column_width(h) for h in headers]
    hdr = table.horizontalHeader()
    hdr.setStretchLastSection(False)
    for c, w in enumerate(widths):
        hdr.setSectionResizeMode(c, QHeaderView.Interactive)
        table.setColumnWidth(c, int(w))
    table._lane_b_widths = list(widths)
    table._density_fitted = False
    apply_table_density(table)
    return table


class PillDelegate(QStyledItemDelegate):
    """Rounded pos/OVR/jersey pills; colours ride UserRole+2/+3."""

    def paint(self, painter, option, index):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainter
        from PySide6.QtWidgets import QStyle
        from native_ui.skin import paint_badge, plain
        bg = index.data(Qt.UserRole + 2)
        # Role collision guard: some screens (contracts/schedule) store
        # a row payload in UserRole+2; only a colour string/QColor is a pill.
        if not isinstance(bg, (str, plain)):
            super().paint(painter, option, index)
            return
        painter.save()
        style = option.widget.style() if option.widget else None
        if style is not None:
            style.drawPrimitive(QStyle.PE_PanelItemViewItem, option,
                                painter, option.widget)
        rect = QRectF(option.rect).adjusted(3, 4, -3, -4)
        painter.setRenderHint(QPainter.Antialiasing)
        fg = index.data(Qt.UserRole + 3)
        text = str(index.data() or "")
        paint_badge(painter, rect, text, bg,
                    fg if isinstance(fg, (str, plain)) else "#ffffff",
                    option.font, neutral=text in POS_PILL
                    or index.model().headerData(
                        index.column(), Qt.Horizontal) == "ARCHETYPE")
        painter.restore()


def decorate_player_row(table, row, player, name_col=0, pos_col=None,
                        ovr_col=None, team_colours=None):
    """Roster-soul cells on any table: face/# on the name, pos pill,
    OVR tier pill. Call after the row's items are set."""
    if name_col is not None:
        item = table.item(row, name_col)
        if item is not None and player is not None:
            item.setIcon(avatar_icon(player, team_colours))
            num = getattr(player, "jersey_number", None)
            if num and f"#{num}" not in item.text():
                item.setText(f"{item.text()}  #{num}")
            from PySide6.QtGui import QFont
            f = QFont(); f.setBold(True); item.setFont(f)
    if pos_col is not None:
        item = table.item(row, pos_col)
        if item is not None:
            pos = pos_abbr(item.text()) if player is None else player_pos(player)
            item.setText(pos)
            bg, fg = POS_PILL.get(pos, ("#263449", "#c7d0e0"))
            item.setData(Qt.UserRole + 2, bg)
            item.setData(Qt.UserRole + 3, fg)
            item.setTextAlignment(Qt.AlignCenter)
    if ovr_col is not None:
        item = table.item(row, ovr_col)
        if item is not None:
            try:
                bg, fg = ovr_pill(int(float(item.text())))
                item.setData(Qt.UserRole + 2, bg)
                item.setData(Qt.UserRole + 3, fg)
            except (ValueError, TypeError):
                _logger.debug("suppressed exception", exc_info=True)
            item.setTextAlignment(Qt.AlignCenter)


def make_table(headers, widths=None, sortable=True, row_h=TABLE_ROW_H):
    """The shared table component: headers + capped/distributed widths."""
    table = QTableWidget()
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(list(headers))
    table.setSelectionBehavior(QTableWidget.SelectRows)
    table.setEditTriggers(QTableWidget.NoEditTriggers)
    table.setSortingEnabled(bool(sortable))
    apply_table_layout(table, widths)
    table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    table.setVerticalScrollMode(table.__class__.ScrollMode.ScrollPerPixel)
    table.setItemDelegate(PillDelegate(table))
    table.setIconSize(QSize(28, 28))
    table.verticalHeader().setDefaultSectionSize(max(int(row_h), 28))
    return table


def team_accent(game):
    """User club primary colour (identity soul), brand blue fallback."""
    try:
        from native_ui.team_colors import colors
        team = user_team(game)
        name = getattr(team, "team_name", "") if team else ""
        return colors(name)["primary"] if name else TOKENS["accent"]
    except Exception:
        return TOKENS["accent"]


# ---- roster-soul components, shared (lane B follow-up) ------------------
# Caleb: roster screens are the bar; depth chart + similar table screens
# get the same people-rows. These are roster.py's pill/avatar/status
# language lifted into base so every screen renders players identically
# instead of copying hex per screen.
# Archetype chip: bold white on slate. Caleb 2026-12-29/30: rating
# language is red/white/green/gold, NO light blue -- the old
# #164e7e/#bfe3ff archetype pill read as a rating tier and drowned
# the pos pill beside it. One constant so roster/camp/draft/people
# rows cannot drift apart again.
ARCHETYPE_PILL = ("#334155", "#ffffff")

POS_PILL = {
    "C": ("#164e7e", "#bfe3ff"), "LW": ("#14532d", "#bbf7d0"),
    "RW": ("#4c1d95", "#ddd6fe"), "LD": ("#713f12", "#fde68a"),
    "RD": ("#7c2d12", "#fed7aa"), "D": ("#713f12", "#fde68a"),
    "G": ("#831843", "#fbcfe8"),
}


def _colourblind():
    from native_ui.palette import colour_vision_mode
    return colour_vision_mode() != "Standard"


def ovr_pill(ovr):
    """(bg, fg) OVR tier colours -- same tiers as the roster table."""
    try:
        o = int(ovr or 0)
    except (TypeError, ValueError):
        o = 0
    # Shared ramp (palette.rating_color): gold great / green good /
    # white ok / red bad. Pill bgs are dark tints of the ramp colour
    # (white pill would glare); fg carries the ramp colour itself.
    safe = _colourblind()
    if o >= 85:
        return "#e8b34b", "#1a1205"
    if o >= 75:
        return ("#1e4976", "#dbeafe") if safe else ("#166534", "#dcfce7")
    if o >= 60:
        return "#334155", "#f1f5f9"
    return ("#7c4a03", "#ffedd5") if safe else ("#7f1d1d", "#fecaca")


def tier_label(ovr, player=None):
    """Tier wording for a rating: the same scale as the profile, the
    trade screens and the AI (attribute_composites.talent_tier)."""
    from attribute_composites import talent_tier_at
    return talent_tier_at(player, ovr)


def initials(name):
    import re as _re
    parts = [w for w in _re.split(r"\s+", str(name or "?")) if w]
    if not parts:
        return "?"
    return (parts[0][0] + (parts[-1][0] if len(parts) > 1 else "")).upper()


_AVATAR_CACHE = {}
_PORTRAIT_FILES = None
# PD-35: scaled portrait faces by (file, size). Only ~20 source
# files exist, but every new player re-read + smooth-scaled one
# from disk (~33ms) -- 2 per draft pick. Cache the face; the
# per-player icon (ring colour) still builds on top.
_PORTRAIT_FACE_CACHE = {}


# The bundled faces that have some years on them: staff wear these, and no
# player under 30 does.
_OLDER = {2, 4, 6, 9, 11, 16, 17, 19}


def _under_30(person):
    try:
        return 0 < int(getattr(person, "age", 0) or 0) < 30
    except (TypeError, ValueError):
        return False


def portrait_file(person):
    """His picture, picked by his id: always the same one, but a player who
    draws a veteran's face wears a young one until he is 30. Staff get a
    face of their age, not a junior's. None without the picture set."""
    global _PORTRAIT_FILES
    import os
    root = os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    d = os.path.join(root, "assets", "web_portraits")
    if _PORTRAIT_FILES is None:
        _PORTRAIT_FILES = sorted(
            f for f in os.listdir(d)
            if f.lower().endswith((".webp", ".png", ".jpg", ".jpeg")))
    files, number = _PORTRAIT_FILES, _face_number(person)

    def veteran(f):
        return int("".join(c for c in f if c.isdigit()) or 0) in _OLDER
    if hasattr(person, "role") and not hasattr(person, "stats"):
        files = [f for f in files if veteran(f)] or files
    if not files:
        return None
    face = files[number % len(files)]
    if _under_30(person) and veteran(face):
        young = [f for f in files if not veteran(f)] or files
        face = young[number // len(files) % len(young)]
    return os.path.join(d, face)


def _face_number(person):
    import hashlib
    key = str(getattr(person, "id", "")
              or getattr(person, "full_name", "?") or "?")
    return int(hashlib.md5(key.encode("utf-8")).hexdigest(), 16)


def face_picture(person):
    """His picture. Half the men face the other way,
    so two with the same picture are not twins side by side."""
    from PySide6.QtGui import QPixmap, QTransform
    path = portrait_file(person)
    turned = bool(_face_number(person) // 1009 % 2)
    pic = QPixmap(path or "")
    if turned and not pic.isNull():
        pic = pic.transformed(QTransform().scale(-1, 1))
    return pic


def portrait(person, size=84, radius=12, ring=None):
    """The whole picture with rounded corners: nothing cut off. None when
    there is no picture of him."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QPainter, QPainterPath, QPen, QPixmap
    from native_ui.skin import QColor
    try:
        src = face_picture(person)
    except OSError:
        return None
    if src.isNull():
        return None
    out = QPixmap(size, size)
    out.fill(Qt.transparent)
    pt = QPainter(out)
    pt.setRenderHint(QPainter.Antialiasing)
    box = QRectF(1, 1, size - 2, size - 2)
    path = QPainterPath()
    path.addRoundedRect(box, radius, radius)
    pt.setClipPath(path)
    pt.drawPixmap(1, 1, src.scaled(size - 2, size - 2, Qt.KeepAspectRatio,
                                   Qt.SmoothTransformation))
    pt.setClipping(False)
    pt.setPen(QPen(QColor(ring or TOKENS["border_strong"]), 2))
    pt.drawPath(path)
    pt.end()
    return out


def avatar_icon(player, team_colours=None, size=28, faces=True):
    """Face thumb (assets/web_portraits, md5 pick like profile/roster)
    or initials disc in club colour. Cached QIcon."""
    from PySide6.QtGui import (QIcon, QPixmap, QPainter, QBrush, QPen, QFont,
                               QPainterPath)
    from native_ui.skin import QColor
    from PySide6.QtCore import QRectF
    name = str(getattr(player, "full_name", "?") or "?")
    pid = str(getattr(player, "id", "") or name)
    bg = (team_colours or {}).get("primary") or POS_PILL.get(
        player_pos(player), ("#263449", ""))[0]
    key = (pid, bg, size, bool((team_colours or {}).get("primary")), faces,
           _under_30(player))
    if key in _AVATAR_CACHE:
        return _AVATAR_CACHE[key]
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    face = None
    try:
        if faces:
            which = (portrait_file(player),
                     bool(_face_number(player) // 1009 % 2), size)
            face = _PORTRAIT_FACE_CACHE.get(which)
            if face is None:
                src = face_picture(player)
                if not src.isNull():
                    face = src.scaled(size, size, Qt.KeepAspectRatio,
                                      Qt.SmoothTransformation)
                    _PORTRAIT_FACE_CACHE[which] = face
    except Exception:
        face = None
    pt = QPainter(pm)
    pt.setRenderHint(QPainter.Antialiasing)
    if face is not None and not face.isNull():
        path = QPainterPath()
        path.addEllipse(QRectF(1, 1, size - 2, size - 2))
        pt.setClipPath(path)
        pt.drawPixmap(0, 0, face)
        pt.setClipping(False)
        # The ring is his club's colour. Without a club it is quiet.
        pt.setPen(QPen(QColor(bg if (team_colours or {}).get("primary")
                              else TOKENS["border_strong"]), 2))
        pt.setBrush(Qt.NoBrush)
        pt.drawEllipse(QRectF(1, 1, size - 2, size - 2))
    else:
        pt.setBrush(QBrush(QColor(bg)))
        pt.setPen(Qt.NoPen)
        pt.drawEllipse(QRectF(1, 1, size - 2, size - 2))
        pt.setPen(QColor((team_colours or {}).get("on_primary")
                         or "#ffffff"))
        f = QFont()
        f.setBold(True)
        f.setPixelSize(max(9, size * 2 // 5))
        pt.setFont(f)
        pt.drawText(pm.rect(), Qt.AlignCenter, initials(name))
    pt.end()
    icon = QIcon(pm)
    if len(_AVATAR_CACHE) < 768:
        _AVATAR_CACHE[key] = icon
    return icon


def pill_label(text, bg, fg, tooltip="", neutral=False):
    from native_ui.skin import active, badge, plain
    words = neutral and active()["badges"] == "quiet"
    # As rgb(): the look has already chosen these.
    bg, fg = ("rgb(%d,%d,%d)" % plain(c).getRgb()[:3]
              for c in badge(bg, fg, neutral))
    if words:
        bg = "transparent"      # a position is something to read
    lab = QLabel(str(text))
    lab.setAlignment(Qt.AlignCenter)
    lab.setStyleSheet(
        f"background:{bg}; color:{fg}; font-size:11px; font-weight:800;"
        "border-radius:8px; padding:2px 7px;")
    if tooltip:
        lab.setToolTip(tooltip)
    return lab


def pos_pill(player_or_pos):
    pos = (player_pos(player_or_pos)
           if hasattr(player_or_pos, "full_name")
           or hasattr(player_or_pos, "primary_position")
           else pos_abbr(player_or_pos))
    bg, fg = POS_PILL.get(pos, ("#263449", "#c7d0e0"))
    pill = pill_label(pos, bg, fg, neutral=True)
    pill.setMinimumWidth(38)        # names below each other line up
    return pill


def _column(widget, width, right=False):
    """A part of a people-row that stands under the one above it."""
    widget.setMinimumWidth(width)
    if right:
        widget.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    return widget


def last_season_line(player):
    """Normalised last-season dict {gp,g,a,pts,w,sv_pct} or None.

    One reader for the several stash shapes (last_season dict,
    prior_season_stats object, season_history tail) so preseason
    screens seed from LS identically instead of showing dead zeros."""
    ls = getattr(player, "last_season", None)
    if isinstance(ls, dict) and int(ls.get("gp", 0) or 0) > 0:
        g, a = int(ls.get("g", 0) or 0), int(ls.get("a", 0) or 0)
        return {"gp": int(ls.get("gp", 0) or 0), "g": g, "a": a,
                "pts": int(ls.get("pts", g + a) or (g + a)),
                "w": int(ls.get("w", ls.get("wins", 0)) or 0),
                "sv_pct": float(ls.get("sv_pct", ls.get("save_percentage", 0)) or 0)}
    prior = getattr(player, "prior_season_stats", None)
    if prior is not None and int(getattr(prior, "games_played", 0) or 0) > 0:
        g = int(getattr(prior, "goals", 0) or 0)
        a = int(getattr(prior, "assists", 0) or 0)
        return {"gp": int(prior.games_played), "g": g, "a": a, "pts": g + a,
                "w": int(getattr(prior, "wins", 0) or 0),
                "sv_pct": float(getattr(prior, "save_percentage", 0) or 0)}
    hist = getattr(player, "season_history", None) or []
    for entry in reversed(list(hist)):
        if isinstance(entry, dict) and int(entry.get("gp", entry.get("games_played", 0)) or 0) > 0:
            g = int(entry.get("g", entry.get("goals", 0)) or 0)
            a = int(entry.get("a", entry.get("assists", 0)) or 0)
            return {"gp": int(entry.get("gp", entry.get("games_played", 0)) or 0),
                    "g": g, "a": a, "pts": g + a,
                    "w": int(entry.get("w", entry.get("wins", 0)) or 0),
                    "sv_pct": float(entry.get("sv_pct", 0) or 0)}
    return None


def form_text(player):
    """(text, colour) form (PD-14): simple average of his last 5
    game ratings, shown out of 10 with a star ("7.2 \u2605") via
    form_rating -- the one definition user and AI share. No hidden
    mesh_form fallback: form is visible game performance only.
    Preseason (no graded games) keeps the labelled last-season
    seed (LS) -- a column of dead dashes told the GM nothing."""
    from form_rating import form_average, form_band
    avg = form_average(player)
    if avg is not None:
        band = form_band(avg)
        colour = (TOKENS["good_light"] if band == "hot"
                  else TOKENS["danger_light"] if band == "cold"
                  else TOKENS["muted"])
        return f"{avg:.1f} \u2605", colour
    ls = last_season_line(player)
    if ls:
        if player_pos(player) == "G":
            return (f"LS {ls['w']}W" if ls["w"] else f"LS {ls['gp']}GP"), TOKENS["muted"]
        return f"LS {ls['pts']}", TOKENS["muted"]
    return "—", TOKENS["faint"]


def morale_text(player):
    """(word, colour, icon-kind) -- word, not fake-precision number."""
    try:
        v = float(getattr(player, "morale", 70) or 70)
    except (TypeError, ValueError):
        v = 70.0
    if v >= 80:
        return "Elated", TOKENS["good_light"], "morale_up"
    if v >= 60:
        return "Happy", TOKENS["good"], "morale_up"
    if v >= 40:
        return "Content", TOKENS["warn"], "morale_flat"
    if v >= 20:
        return "Unhappy", TOKENS["danger_light"], "morale_down"
    return "Angry", TOKENS["danger"], "morale_down"


def health_text(player):
    """(label, ok) from IR/injury state -- exact engine read."""
    try:
        import ir_system as _irs
        st = _irs.ir_status_of(player)
        if st and st != "None":
            return str(st), False
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)
    if getattr(player, "is_injured", False):
        return "INJ", False
    return "Healthy", True


def pot_text(player, team=None):
    """Scout POT band (never sealed ceiling), fog_display contract."""
    try:
        from .fog_display import pot_band
        return pot_band(player, team=team)
    except Exception:
        return "—", 0.0, "Potential band unavailable."


class PeopleRow(QFrame):
    """A player card that fits its column. What can be spared goes first
    (ambition, temper, age line, club, contract), whole and not cut in
    half, and comes back when there is room."""

    def __init__(self):
        super().__init__()
        self._spare = []    # (line, widget, gap), the first to go first
        self.bars = ()
        self._last = []     # parts that go only after the bars have gone
        self._name = None    # set where the name stands over the chips

    def can_go(self, line, widget, gap):
        self._spare.append((line, widget, gap))

    def _need(self, kept):
        """Width with these spare parts showing. Name and age line share
        the block with the chips below; the rest stands in the row."""
        lines = {"top": max(150, self._name.sizeHint().width())
                 if self._name else 0,
                 "chips": 0, "row": 0}
        for line, widget, gap in kept:
            lines[line] += widget.sizeHint().width() + gap
        return max(lines["top"], lines["chips"]) + lines["row"]

    def _measure(self):
        """Width of what always shows, parts a screen added included.
        Counted with the two rating bars, whether they show or not."""
        for widget in self.findChildren(QWidget):
            widget.ensurePolished()    # or the text measures too short
        row = self.layout()
        left, _t, right, _b = row.getContentsMargins()
        spare = {id(widget) for _line, widget, _gap in self._spare}
        spare |= {id(widget) for widget in self._last}
        width = left + right + 4
        for i in range(row.count()):
            widget = row.itemAt(i).widget()
            if widget is None:
                width += row.spacing() * (row.itemAt(i).layout() is not None)
            elif id(widget) not in spare:
                width += widget.sizeHint().width() + row.spacing()
        if self.bars and self.bars[0].isHidden():
            width += self._bar_width()
        return width

    def _least(self):
        return self._name.sizeHint().width() if self._name else 0

    def _bar_width(self):
        return self.bars[0].width() + 4 if self.bars else 0

    def minimumSizeHint(self):
        return QSize(self._measure() + self._least() - self._bar_width(),
                     super().minimumSizeHint().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        room = self.width() - self._measure()
        last = sum(w.sizeHint().width() + self.layout().spacing()
                   for w in self._last)
        kept = list(self._spare)
        while kept and self._need(kept) + last > room:
            kept.pop(0)
        for bar in self.bars:
            bar.setVisible(self._need([]) + last <= room)
        no_bars = room + self._bar_width()
        for widget in self._last:
            widget.setVisible(self._least() + last <= no_bars)
        keep = {id(widget) for _line, widget, _gap in kept}
        for _line, widget, _gap in self._spare:
            if widget.isHidden() == (id(widget) in keep):
                widget.setVisible(id(widget) in keep)


def player_row_widget(player, team_colours=None, team=None, slot="",
                      on_click=None, show_pot=True):
    """One people-row: face/# chip, pos pill, name (+C/A), OVR tier
    pill, POT band, form/morale/health. Click -> profile. This is the
    depth-chart / similar-screen row; tables use the pill delegate."""
    from PySide6.QtGui import QCursor
    frame = PeopleRow()
    frame.setObjectName("tile")
    frame.setProperty("people", "true")
    frame.setMinimumHeight(42)  # last row in a scroll host clipped at 32px face + margins
    accent = (team_colours or {}).get("primary") or TOKENS["accent"]
    frame.setStyleSheet(
        "QFrame#tile[people=\"true\"] { background: transparent; border: none;"
        f" border-bottom: 1px solid {TOKENS['border']}; border-radius: 0;"
        f" border-left: 3px solid {accent}; }}"
        f"QFrame#tile[people=\"true\"]:hover {{"
        f" background: {TOKENS['surface_alt']}; }}")
    row = QHBoxLayout(frame)
    row.setContentsMargins(8, 4, 8, 4)
    row.setSpacing(8)
    face = QLabel()
    face.setPixmap(avatar_icon(player, team_colours, 32).pixmap(32, 32))
    row.addWidget(face)
    if slot:
        row.addWidget(pill_label(slot, TOKENS["surface_alt"],
                                 TOKENS["muted_blue"], "Lineup slot"))
    row.addWidget(pos_pill(player))
    name = str(getattr(player, "full_name", "?") or "?")
    cap = str(getattr(player, "captaincy", "") or "").strip()
    if cap in ("C", "A"):
        name = f"{name}  ({cap})"
    name_lab = QLabel(name)
    style_text(name_lab, "text_strong", 13, 700)
    num = getattr(player, "jersey_number", None)
    name_lab.setToolTip(f"{name}  #{num}" if num else name)
    row.addWidget(name_lab, 1)
    ovr = shown_ovr(player, team)
    bg, fg = ovr_pill(ovr)
    row.addWidget(_column(pill_label(f"{ovr} {tier_label(ovr, player)}",
                                     bg, fg, "Overall / tier"), 104))
    if show_pot:
        text, _sort, tip = pot_text(player, team=team)
        pot = QLabel(f"POT {text}")
        style_text(pot, "muted", 11, 600)
        pot.setToolTip(tip)
        row.addWidget(pot)
    ftext, fcol = form_text(player)
    form = QLabel(ftext)
    style_text(form, fcol, 12, 700)
    from form_rating import form_explanation as _form_expl
    form.setToolTip(_form_expl(player)
                    + " LS = last-season points, shown only before "
                      "he has a graded game.")
    row.addWidget(_column(form, 42, True))
    mword, mcol, _kind = morale_text(player)
    mor = QLabel(mword)
    style_text(mor, mcol, 11, 600)
    mor.setToolTip("Morale")
    row.addWidget(_column(mor, 52))
    hlabel, ok = health_text(player)
    health = QLabel(("✚ " if ok else "⚠ ") + hlabel)
    style_text(health, TOKENS["good"] if ok else TOKENS["danger_light"],
               11, 700)
    row.addWidget(_column(health, 62))
    for widget in (mor, form) + ((health,) if ok else ()):
        frame.can_go("row", widget, 8)
    if on_click is not None:
        frame.setCursor(QCursor(Qt.PointingHandCursor))
        frame.mousePressEvent = left_click(
            lambda p=player: on_click(p))
    return frame


_GRADE_POT = {"A+":96,"A":93,"A-":90,"B+":87,"B":84,"B-":81,"C+":78,"C":75,"C-":72,"D+":68,"D":64,"D-":60,"F":50}

def _tier_bar(label, value, text):
    from PySide6.QtWidgets import QProgressBar
    wrap=QWidget(); wrap.setObjectName("bare"); lay=QHBoxLayout(wrap); lay.setContentsMargins(0,0,0,0); lay.setSpacing(4)
    lab=QLabel(label); style_text(lab,"muted",10,800); lab.setFixedWidth(28); lay.addWidget(lab)
    bar=QProgressBar(); bar.setRange(40,100); bar.setValue(max(40,min(100,int(value or 40)))); bar.setTextVisible(False); bar.setFixedSize(72,6)
    from native_ui.palette import rating_color
    bg=rating_color(value)
    bar.setStyleSheet(f"QProgressBar{{background:{TOKENS['surface']};border:none;border-radius:3px;}}QProgressBar::chunk{{background:{bg};border-radius:3px;}}")
    lay.addWidget(bar)
    val=QLabel(str(text)); style_text(val,bg if label=="OVR" else "text_soft",12,700); val.setMinimumWidth(50); lay.addWidget(val)
    wrap.bar=bar
    return wrap

def draft_people_row(d, team_name="", on_name=None, selected=False, badge=""):
    """Caleb lifeless-text fix: draft Available people-row (fantasy+entry).
    Portrait, team-colour accent stripe (never text fill), pos pill,
    archetype/personality/ambition chips, OVR+POT tier bars, contract
    pill, hover + selected states. Dict-only, fog-safe: POT is the
    grade/band already in the dict, never a sealed ceiling."""
    from types import SimpleNamespace
    from native_ui.team_colors import colors as _team_colors
    team_name = team_name or d.get("former_team") or d.get("team") or d.get("junior_league") or ""
    tc=_team_colors(team_name) if team_name else {"primary":TOKENS["accent"],"on_primary":"#fff","abbr":""}
    accent=tc.get("primary") or TOKENS["accent"]
    frame=PeopleRow(); frame.setObjectName("draft-people-row"); frame.setMinimumHeight(58)
    frame.setProperty("selected", bool(selected))
    frame.setStyleSheet(
      f"QFrame#draft-people-row{{background:transparent;border:none;border-bottom:1px solid {TOKENS['border']};border-left:5px solid {accent};border-radius:0;}}"
      f"QFrame#draft-people-row:hover{{background:{TOKENS['surface_alt']};border-left:5px solid {accent};}}"
      f"QFrame#draft-people-row[selected=true]{{background:{TOKENS['surface_alt']};border:2px solid {accent};border-left:6px solid {accent};}}")
    row=QHBoxLayout(frame); row.setContentsMargins(8,5,8,5); row.setSpacing(9)
    proxy=SimpleNamespace(full_name=d.get("name","?"), id=d.get("id",""), age=d.get("age"), primary_position=d.get("position",""))
    face=QLabel(); face.setPixmap(avatar_icon(proxy,tc,42).pixmap(42,42)); row.addWidget(face)
    if tc.get("abbr"):
        _ab=pill_label(tc["abbr"],accent,tc.get("on_primary") or "#fff",str(team_name)); _ab.setMaximumHeight(24); row.addWidget(_ab)
    else:
        _ab=None
    _pp=pos_pill(d.get("position") or "?"); _pp.setMaximumHeight(24); row.addWidget(_pp)
    info=QVBoxLayout(); info.setSpacing(3)
    top=QHBoxLayout(); top.setSpacing(7)
    if on_name is not None:
        nm=QPushButton(str(d.get("name","?"))); nm.setFlat(True); nm.setCursor(Qt.PointingHandCursor)
        nm.setStyleSheet("QPushButton{text-align:left;font-size:15px;font-weight:800;background:transparent;border:none;padding:0;}QPushButton:hover{text-decoration:underline;}")
        nm.clicked.connect(lambda _=False: on_name())
    else:
        nm=QLabel(str(d.get("name","?"))); style_text(nm,"text_strong",15,800)
    top.addWidget(nm); ml=None
    meta=" · ".join(str(x) for x in (f"Age {d.get('age')}" if d.get("age") else "", d.get("nationality") or "", team_name if d.get("former_team") else "") if x)
    if meta:
        ml=QLabel(meta); style_text(ml,"muted",11,600); top.addWidget(ml)
    top.addStretch(1); info.addLayout(top)
    chips=QHBoxLayout(); chips.setSpacing(5)
    chip_specs=[(d.get("archetype"),ARCHETYPE_PILL[0],ARCHETYPE_PILL[1]),(d.get("personality"),"#4c1d95","#ddd6fe"),
                ((f"wants {d['ambition']}" if d.get("ambition") else ""),"#713f12","#fde68a"),
                (d.get("junior_league") if not d.get("former_team") else "","#14532d","#bbf7d0")]
    shown=[]
    for text,bg,fg in chip_specs:
        if text and text!="—":
            _ch=pill_label(text,bg,fg); _ch.setMaximumHeight(22); chips.addWidget(_ch)
            shown.append(_ch)
    chips.addStretch(1); info.addLayout(chips)
    row.addLayout(info,1)
    # film-review: middle was a void between identity and bars.
    _mid_bits=[str(d.get(k) or "") for k in ("height","weight","shoots")]
    _mid=" · ".join(x for x in _mid_bits if x)
    _summ=str(d.get("contract") or "")
    _mid_w=None
    if _mid or _summ:
        _mid_w=QWidget()
        _mv=QVBoxLayout(_mid_w); _mv.setSpacing(3); _mv.setContentsMargins(0,0,0,0)
        if _mid:
            _ml=QLabel(_mid); style_text(_ml,"muted",11,700); _mv.addWidget(_ml)
        if _summ:
            _sl=QLabel(_summ); style_text(_sl,"muted",11,600)
            _sl.setWordWrap(True); _sl.setMaximumWidth(380); _mv.addWidget(_sl)
        _mv.addStretch(1); row.addWidget(_mid_w,1)
    _bars_w=QWidget(); _bars_w.setObjectName("bare"); bars=QVBoxLayout(_bars_w); bars.setSpacing(4); bars.setContentsMargins(0,0,0,0)
    ovr=d.get("overall") or 0
    ovr_row=_tier_bar("OVR",ovr,d.get("ovr_text") or ovr or "—"); bars.addWidget(ovr_row)
    grade=str(d.get("potential_grade") or d.get("potential") or "")
    pot_val=_GRADE_POT.get(grade, ovr)
    pot_row=_tier_bar("POT",pot_val,d.get("pot_text") or grade or "—"); bars.addWidget(pot_row)
    row.addWidget(_bars_w)
    _bd=_ct=None
    if badge:
        _bd=QLabel(str(badge)); style_text(_bd,"text",12,700); row.addWidget(_column(_bd,104,True))
    contract=d.get("contract_short") or d.get("contract") or ""
    if contract:
        _ct=QLabel(str(contract)); style_text(_ct,"text_soft",12,600); _ct.setToolTip("Contract"); row.addWidget(_column(_ct,104,True))
    frame._name=nm
    for chip in reversed(shown[1:]):
        frame.can_go("chips", chip, 5)
    for line, widget, gap in (("row",_mid_w,9),("top",ml,7),("row",_ab,9),
                              ("chips",shown[0] if shown else None,5),
                              ("row",_ct,9)):
        if widget is not None:
            frame.can_go(line, widget, gap)
    frame._last=[_pp]
    frame.bars=(ovr_row.bar, pot_row.bar)    # the numbers stay, always
    return frame

def set_draft_row_selected(frame, selected):
    frame.setProperty("selected", bool(selected))
    frame.style().unpolish(frame); frame.style().polish(frame)


def shown_ovr(player, team=None):
    """His overall as `team` knows it: exact for its own men, its scouts'
    read of everyone else."""
    if team is None or any(player is p for p in _own_players(team)):
        return _ovr(player)
    try:
        from scouting_profiles import displayed_overall
        return int(round(displayed_overall(player, team)))
    except Exception:
        _logger.exception("shown_ovr: the scouts' read failed")
        return 0


def _own_players(team):
    return [p for pool in ("roster", "ahl_roster", "prospects")
            for p in (getattr(team, pool, None) or [])]


def people_dict(player, team_name="", badge="", ovr_override=None,
                team=None):
    """Player object -> fog-safe dict for draft_people_row. Retains
    identity/contract; POT is scout band, never sealed ceiling.
    team is the perceiving (user) club: its filed beliefs centre the
    POT band; None reads the public-consensus band."""
    if isinstance(player, dict):
        d=dict(player)
    else:
        d={"name": str(getattr(player,"full_name","?") or "?"),
           "id": str(getattr(player,"id","") or ""),
           "position": player_pos(player),
           "age": getattr(player,"age",""),
           "overall": _ovr(player),
           "team": team_name or str(getattr(player,"team_name","") or "")}
        draft_year = getattr(player, "draft_year", 0)
        waits = bool(getattr(player, "junior_league", "") and draft_year
                     and not getattr(player, "drafted_year", 0)
                     and not getattr(player, "rights_team", "")
                     and d["team"] in ("", "Free Agent"))
        if waits:
            d["team"] = ""
        try:
            from .fantasy_draft import contract_info, identity_info
            d.update(identity_info(player))
            # Nobody has signed a boy who waits for the draft.
            d["contract_short"]=("" if waits else
                                 contract_info(player).get("short",""))
        except Exception:
            _logger.debug("people_dict identity/contract failed",
                          exc_info=True)
        try:
            txt,_sort,_tip=pot_text(player, team=team)
            d["pot_text"]=txt
            # grade letter drives POT bar; band text stays visible
            d["potential_grade"]=str(txt).split()[0] if txt else ""
        except Exception:
            _logger.debug("people_dict pot_text failed",
                          exc_info=True)
        if team is not None and player not in _own_players(team):
            # Another club's man: the bar shows what your scouts think.
            try:
                from scouting_profiles import displayed_overall
                d["overall"] = int(round(displayed_overall(player, team)))
            except Exception:
                _logger.exception("people_dict scouted overall failed")
                d["overall"] = 0
    if ovr_override is not None:
        # fog: (bar_value, display_text) e.g. scout estimate range
        d["overall"], d["ovr_text"] = ovr_override
    if team_name: d["team"]=team_name
    if badge: d["badge"]=badge
    return d


class _BehindRow(QStyledItemDelegate):
    """A list entry that carries a people-row keeps its words for search
    and screen readers, but the row does the drawing: without this the
    words and tick box showed through it."""

    def initStyleOption(self, option, index):
        from PySide6.QtWidgets import QStyleOptionViewItem
        super().initStyleOption(option, index)
        if option.widget is not None and option.widget.indexWidget(index):
            option.text = ""
            option.features &= ~QStyleOptionViewItem.HasCheckIndicator


def add_people_item(list_widget, item, player, team_name="", badge="",
                    on_name=None, ovr_override=None, team=None):
    """Add QListWidgetItem as a people-row widget, preserving its
    data/flags/check state. Selection paints the row accent."""
    from PySide6.QtWidgets import QListWidgetItem as _Item
    if item is None:
        item=_Item("")
    if item.text() and not item.toolTip():
        item.setToolTip(item.text())
    list_widget.addItem(item)
    row=draft_people_row(people_dict(player, team_name, badge, ovr_override,
                                     team=team),
                         team_name=team_name, on_name=on_name,
                         selected=item.isSelected(), badge=badge)
    # checkable pickers: real checkbox synced to item state
    if item.flags() & Qt.ItemIsUserCheckable:
        cb=QCheckBox(); cb.setChecked(item.checkState()==Qt.Checked)
        def _sync(state, _item=item):
            _item.setCheckState(Qt.Checked if state else Qt.Unchecked)
        cb.toggled.connect(_sync)
        row.layout().insertWidget(0, cb)
    item.setSizeHint(QSize(0, 64))
    list_widget.setItemWidget(item, row)
    if not getattr(list_widget, "_people_sel_wired", False):
        list_widget._people_sel_wired=True
        list_widget.setItemDelegate(_BehindRow(list_widget))
        def _paint(_lw=list_widget):
            for i in range(_lw.count()):
                it=_lw.item(i); w=_lw.itemWidget(it)
                if w is not None and w.objectName()=="draft-people-row":
                    set_draft_row_selected(w, it.isSelected())
        list_widget.itemSelectionChanged.connect(_paint)
    return item


def team_icon(team_name, size=28):
    """Club disc (abbr initials in club colour) for team cells.

    Drawn directly -- routing through avatar_icon hash-picked a
    stock portrait face inside the disc (Caleb: no portrait spam
    in tables/reports)."""
    if not team_name:
        return None
    try:
        from PySide6.QtGui import QBrush, QFont, QIcon, QPainter, QPixmap
        # The club's own colours, in a light look too.
        from native_ui.skin import plain as QColor
        from PySide6.QtCore import QRectF
        from native_ui.team_colors import colors as _c, abbr as _a
        tc = _c(team_name)
        bg = tc.get("primary") or "#263449"
        fg = tc.get("on_primary") or "#ffffff"
        text = _a(team_name) or str(team_name)[:3].upper()
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        pt = QPainter(pm)
        pt.setRenderHint(QPainter.Antialiasing)
        pt.setBrush(QBrush(QColor(bg)))
        pt.setPen(Qt.NoPen)
        pt.drawEllipse(QRectF(1, 1, size - 2, size - 2))
        pt.setPen(QColor(fg))
        f = QFont()
        f.setBold(True)
        f.setPixelSize(max(8, size * 3 // 8))
        pt.setFont(f)
        pt.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, text)
        pt.end()
        return QIcon(pm)
    except Exception:
        return None


def people_table_style(table):
    """Pill delegate + face size + row height on any table."""
    table.setItemDelegate(PillDelegate(table))
    table.setIconSize(QSize(28, 28))
    if table.verticalHeader().defaultSectionSize() < 30:
        table.verticalHeader().setDefaultSectionSize(32)
    table.setAlternatingRowColors(True)
    return table


def fill_people_table(table, rows):
    """Fill table from rows; player-object cells retain identity
    (avatar/bold), POS/OVR/archetype cells become pills, team cells
    get club discs. Numeric cells sort numerically."""
    people_table_style(table)
    headers = [(table.horizontalHeaderItem(c).text().upper()
                if table.horizontalHeaderItem(c) else "")
               for c in range(table.columnCount())]
    table.setRowCount(len(rows))
    for r, row in enumerate(rows):
        player = None; name_c = None
        for c, val in enumerate(row):
            if isinstance(val, dict) and val.get("name"):
                from types import SimpleNamespace
                player = SimpleNamespace(
                    full_name=val["name"], id=val.get("id", val["name"]),
                    primary_position=val.get("position", ""))
                name_c = c
                item = SortItem(str(val["name"]))
                item.setData(Qt.UserRole + 9, player)
            elif hasattr(val, "full_name"):
                player = val; name_c = c
                item = SortItem(str(val.full_name))
                item.setData(Qt.UserRole + 9, val)
            else:
                txt = str(val)
                try:
                    key = float(txt.replace("$", "").replace("M", "")
                                .replace("%", "").replace(",", ""))
                    item = SortItem(txt, key)
                except (ValueError, TypeError):
                    item = SortItem(txt)
                if headers[c:c+1] and headers[c] in (
                        "TEAM", "CLUB", "NHL AFFILIATE", "FARM CLUB",
                        "CHAMPION", "RUNNER-UP", "OPPONENT", "HOME",
                        "AWAY") and txt and txt != "—":
                    icon = team_icon(txt)
                    if icon is not None:
                        item.setIcon(icon)
                        from PySide6.QtGui import QFont
                        f = QFont(); f.setBold(True); item.setFont(f)
            table.setItem(r, c, item)
        pos_c = next((c for c, h in enumerate(headers)
                      if h in ("POS", "POSITION")), None)
        ovr_c = next((c for c, h in enumerate(headers)
                      if h in ("OVR", "OVERALL")), None)
        if player is not None or pos_c is not None or ovr_c is not None:
            decorate_player_row(table, r, player, name_c, pos_c, ovr_c)
        for c, h in enumerate(headers):
            if h in ("ARCHETYPE", "PERSONALITY", "TIER", "STATUS",
                     "ROLE", "TYPE"):
                it = table.item(r, c)
                if it is not None and it.text() and it.text() != "—":
                    bg, fg = {"ARCHETYPE": ARCHETYPE_PILL,
                              "PERSONALITY": ("#4c1d95", "#ddd6fe"),
                              }.get(h, ("#263449", "#c7d0e0"))
                    it.setData(Qt.UserRole + 2, bg)
                    it.setData(Qt.UserRole + 3, fg)
                    it.setTextAlignment(Qt.AlignCenter)
    return table


def decorate_table_people(table, rows, name_col=0, pos_col=None,
                          ovr_col=None, team_name=""):
    """rows: player objects aligned to table rows (None = skip)."""
    from native_ui.team_colors import colors as _colors
    tc=_colors(team_name) if team_name else None
    for r, player in enumerate(rows):
        if player is not None:
            decorate_player_row(table, r, player, name_col, pos_col,
                                ovr_col, team_colours=tc)


def section_header_row(title, accent, right=""):
    """Grouped-section header with club-accent rule (FORWARDS etc.)."""
    row = QHBoxLayout()
    row.setSpacing(8)
    bar = QFrame()
    bar.setFixedWidth(4)
    bar.setStyleSheet(f"background:{accent}; border-radius:2px;")
    bar.setVisible(skin.active()["badges"] != "quiet")
    row.addWidget(bar)
    lab = QLabel(sentence(title))
    lab.setObjectName("section-subheader")
    row.addWidget(lab)
    if right:
        r = QLabel(str(right))
        style_text(r, "muted", 11, 600)
        row.addWidget(r)
    row.addStretch()
    return row


def cross_link_row(screen, links):
    """Dedupe navigation: [(label, screen_name)] chip row so sibling
    screens (Morale/Dressing, Dev/Practice, Goals/Offseason,
    Manager/GM) point at each other instead of duplicating panels."""
    row = QHBoxLayout()
    row.setSpacing(6)
    lab = QLabel("Also:")
    lab.setObjectName("caption")
    row.addWidget(lab)
    for label, name in links:
        btn = make_button(label.replace("&", "&&"), "chip")
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(
            lambda _c=False, n=name: screen.main_window.show_screen(n))
        row.addWidget(btn)
    row.addStretch()
    return row

# ---- dense panel / tile helpers (density pass 2026-12-24) ----------------
# Empty-state screens were one plain-text line in a sea of blank.
# These build EHM-style one-glance panels from real game data; screens
# drop them into their empty branch instead of a lone label.

def _gm(game):
    return getattr(game, "game_manager", None) or game


def user_team(game):
    gm = _gm(game)
    return getattr(gm, "user_team", None) or getattr(game, "user_team", None)


def _ovr(p):
    # overall attr is a 0-1 fraction on fresh players; overall_rating()
    # is the 100-scale number every other screen shows.
    try:
        fn = getattr(p, "overall_rating", None)
        if callable(fn):
            v = float(fn())
            if v:
                return int(round(v * 100)) if 0 < v <= 1.5 else int(round(v))
        v = float(getattr(p, "overall", 0) or 0)
        return int(round(v * 100)) if 0 < v <= 1.5 else int(round(v))
    except Exception:
        return 0


def _pos(p):
    return player_pos(p)


def _open_panel_target(widget, target):
    """Panel name click -> player card / team page via the live window.
    Panels are built detached by many screens that never pass a
    callback, so resolve MainWindow at click time (window())."""
    win = widget.window() if widget is not None else None
    if win is None or target is None:
        return
    if hasattr(target, "full_name"):
        fn = getattr(win, "show_player", None) or getattr(win, "open_player", None)
        if fn: fn(target)
    elif hasattr(target, "team_name"):
        fn = getattr(win, "open_team", None)
        if fn: fn(getattr(target, "team_name", ""))


def make_panel(title, rows, accent=TOKENS["accent"], team=None):
    """rows: [(left, right)] / [(left, right, target)] / [str].
    Player/team targets render as clickable names. Dense card."""
    frame = QFrame()
    frame.setObjectName("panel")
    frame.setStyleSheet(
        f"QFrame#panel {{ border-top: 3px solid {accent}; }}")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(10, SPACE["sm"], 10, SPACE["md"])
    lay.setSpacing(6)
    head = QLabel(sentence(title))
    head.setObjectName("panel-title")
    lay.addWidget(head)
    _rows = list(rows or [("—", "")])
    for row in _rows:
        target = None
        if isinstance(row, (tuple, list)):
            parts = list(row) + ["", None]
            left, right, target = parts[0], parts[1], parts[2]
        else:
            left, right = row, ""
        if hasattr(left, "full_name"):
            # retained player object -> people-row, badge = right,
            # name clickable to the card (was dead text).
            card = people_dict(left, team=team)
            if str(right) == f"{card.get('overall')} OVR":
                right = ""    # the card's own OVR bar says it
            lay.addWidget(draft_people_row(
                card, badge=str(right or ""),
                on_name=lambda p=left: _open_panel_target(frame, p)))
            continue
        if target is None and hasattr(left, "team_name"):
            target, left = left, getattr(left, "team_name", "?")
        h = QHBoxLayout()
        h.setSpacing(8)
        mark = team_icon(getattr(target, "team_name", ""), 22)
        if mark is not None:
            disc = QLabel()
            disc.setPixmap(mark.pixmap(22, 22))
            h.addWidget(disc)
        if target is not None:
            ll = QPushButton(str(left).replace("&", "&&")); ll.setFlat(True)
            ll.setCursor(Qt.PointingHandCursor)
            ll.setStyleSheet(
                "QPushButton{text-align:left;background:transparent;"
                "border:none;padding:0;font-weight:700;}"
                "QPushButton:hover{text-decoration:underline;}")
            ll.clicked.connect(
                lambda _=False, t=target: _open_panel_target(frame, t))
        else:
            ll = QLabel(str(left))
            ll.setObjectName("panel-row")
            ll.setWordWrap(True)
        h.addWidget(ll, 1)
        if str(right) != "":
            rl = QLabel(str(right))
            rl.setObjectName("panel-row-b")
            rl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            h.addWidget(rl)
        lay.addLayout(h)
    lay.addStretch(1)
    return frame


def make_tiles(items, accent=TOKENS["accent"]):
    """items: [(label, value)] -> one row of stat tiles."""
    row = QHBoxLayout()
    row.setSpacing(6)
    for label, value in items:
        card = QFrame()
        card.setObjectName("tile")
        card.setStyleSheet(
            "QFrame#tile { background: transparent; border: none;"
            f" border-top: 3px solid {accent}; }}")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(0, 4, 10, 2)
        cl.setSpacing(0)
        v = QLabel(str(value))
        style_text(v, "text_strong", 19, 900, extra="background:transparent;")  # tile value: display step, denser than TYPE display
        k = QLabel(sentence(label))
        k.setObjectName("tile-title")
        cl.addWidget(v)
        cl.addWidget(k)
        row.addWidget(card, 1)
    return row



# ---- soul pass: lifeless text pages (Caleb 2026-12-29) ------------------
# Camp/stats/records/media/waivers/etc. were walls of small text in
# bordered boxes. Shared language: big hero + stat tiles, people-rows
# (face/# /pos/OVR/archetype), visual bars instead of prose lines.
# Neutral panels, club colour accent only (colour-fix rule).

def soul_hero(title, subtitle, tiles, accent=TOKENS["accent"]):
    """Big screen hero: title, one-line story, stat tiles row."""
    frame = QFrame(); frame.setObjectName("panel")
    frame.setStyleSheet(f"QFrame#panel {{ border-left: 5px solid {accent}; }}")
    lay = QVBoxLayout(frame); lay.setContentsMargins(14, 8, 14, 10); lay.setSpacing(4)
    t = QLabel(str(title)); style_text(t, "text_strong", 18, 800); lay.addWidget(t)
    if subtitle:
        sub = QLabel(str(subtitle)); style_text(sub, "muted", 13); sub.setWordWrap(True); lay.addWidget(sub)
    if tiles:
        lay.addLayout(make_tiles(tiles, accent))
    return frame


def people_panel(title, entries, accent=TOKENS["accent"], team_colours=None,
                 team=None, on_click=None, empty="Nobody here yet."):
    """entries: [(player, badge_text)] -> panel of people-rows.
    Badge (LOCK/BUBBLE/role/…) sits right; archetype under name."""
    from .fog_display import archetype_label
    frame = QFrame(); frame.setObjectName("panel")
    frame.setStyleSheet(f"QFrame#panel {{ border-top: 3px solid {accent}; }}")
    lay = QVBoxLayout(frame); lay.setContentsMargins(10, 6, 10, 8); lay.setSpacing(4)
    head = QLabel(sentence(title)); head.setObjectName("panel-title"); lay.addWidget(head)
    if not entries:
        lab = QLabel(empty); style_text(lab, "muted", 13); lab.setWordWrap(True); lay.addWidget(lab)
    for player, badge in entries:
        row_w = player_row_widget(player, team_colours, team=team,
                                  on_click=on_click, show_pot=False)
        # archetype + badge appended into the row layout
        rl = row_w.layout()
        arch = QLabel(archetype_label(player)); style_text(arch, "text_soft", 12, 600)
        _column(arch, 136)
        rl.insertWidget(rl.count() - 3, arch)
        row_w.can_go("row", arch, 8)
        if badge:
            words = str(badge)
            tag = QLabel(words if any(c.isdigit() for c in words)
                         else sentence(words))
            style_text(tag, "muted_blue", 11, 700)
            rl.addWidget(_column(tag, 84, True))
        lay.addWidget(row_w)
    lay.addStretch()
    return frame


def bar_panel(title, rows, accent=TOKENS["accent"], middle=False):
    """rows: [(label, value, max, right_text)] -> labelled visual bars.
    middle: half full is neutral (a standing from bad to good)."""
    frame = QFrame(); frame.setObjectName("panel")
    frame.setStyleSheet(f"QFrame#panel {{ border-top: 3px solid {accent}; }}")
    lay = QVBoxLayout(frame); lay.setContentsMargins(10, 6, 10, 8); lay.setSpacing(5)
    head = QLabel(sentence(title)); head.setObjectName("panel-title"); lay.addWidget(head)
    for label, value, vmax, right in rows:
        h = QHBoxLayout(); h.setSpacing(8)
        ll = QLabel(str(label)); style_text(ll, "text_soft", 12, 600); ll.setMinimumWidth(150)
        h.addWidget(ll)
        track = QFrame(); track.setFixedHeight(6)
        track.setStyleSheet(f"background:{TOKENS['surface_alt']}; border-radius:3px;")
        fill = QFrame(track); fill.setFixedHeight(6)
        frac = max(0.0, min(1.0, float(value) / float(vmax))) if vmax else 0.0
        # Ramp by share (red/white/green/gold, no light-blue bar):
        # identical blue bars read as decoration, not data.
        from native_ui.palette import semantic
        _bc = ("#e8b34b" if frac >= 0.92 else semantic("good")
               if frac >= (0.6 if middle else 0.78) else "#f1f5f9"
               if frac >= (0.4 if middle else 0.55) else semantic("bad"))
        fill.setStyleSheet(f"background:{_bc}; border-radius:3px;")
        # width set on resize via stretch trick: use layout proportions
        th = QHBoxLayout(track); th.setContentsMargins(0, 0, 0, 0); th.setSpacing(0)
        th.addWidget(fill, max(1, int(frac * 100))); th.addStretch(max(1, int((1 - frac) * 100)))
        h.addWidget(track, 1)
        rl = QLabel(str(right)); style_text(rl, "text_strong", 12, 700); h.addWidget(rl)
        lay.addLayout(h)
    lay.addStretch()
    return frame

def club_snapshot_rows(game):
    """(rows, accent) -- record / division / cap / roster strength."""
    from native_ui.team_colors import colors
    team = user_team(game)
    if team is None:
        return [("No club loaded", "")], TOKENS["accent"]
    name = getattr(team, "team_name", "") or ""
    roster = list(getattr(team, "roster", []) or [])
    w = getattr(team, "wins", 0) or 0
    l = getattr(team, "losses", 0) or 0
    otl = getattr(team, "ot_losses", 0) or getattr(team, "otl", 0) or 0
    pts = 2 * w + otl + getattr(team, "bonus_points", 0)
    rows = [(name, f"{w}-{l}-{otl} · {pts} pts")]
    div = getattr(team, "division", "") or ""
    conf = getattr(team, "conference", "") or ""
    if div or conf:
        rows.append(("Division", " · ".join(x for x in (div, conf) if x)))
    if roster:
        top = sorted(roster, key=_ovr, reverse=True)
        ahl = list(getattr(team, "ahl_roster", []) or [])
        rows.append(("NHL roster", f"{len(roster)} players"
                     + (f" (+{len(ahl)} AHL)" if ahl else "")))
        n_top = min(18, len(top))
        rows.append((f"Team OVR (top {n_top})",
                     str(round(sum(_ovr(p) for p in top[:n_top]) /
                               max(1, n_top)))))
        rows.append(("Best player",
                     f"{getattr(top[0], 'full_name', '?')} · {_ovr(top[0])}"))
    # Cap space must reconcile with Contracts/Finances: derive from
    # the real cap charge, never a stale team.cap_space attribute.
    cap = None
    try:
        from salary_cap_system import cap_breakdown
        cap = float(cap_breakdown(team).get("space"))
    except Exception:
        cap = getattr(team, "cap_space", None)
        if cap is None:
            cap = getattr(team, "salary_cap_space", None)
    if isinstance(cap, (int, float)):
        rows.append(("Cap space (after charge)", f"${cap / 1e6:.1f}M"))
    gm = _gm(game)
    date = getattr(gm, "current_date", None) or getattr(
        game, "current_date", None)
    if date:
        rows.append(("Date", str(date)[:10]))
    return rows, colors(name)["primary"]


def top_player_rows(game, n=8, pool="roster"):
    team = user_team(game)
    players = list(getattr(team, pool, []) or []) if team else []
    players.sort(key=_ovr, reverse=True)
    return [(p, f"{_ovr(p)} OVR") for p in players[:n]] or [("No players", "")]


def league_snapshot_rows(game, n=8):
    """Division of the user club, by points (identity chips as text)."""
    from native_ui.team_colors import abbr
    gm = _gm(game)
    league = getattr(gm, "league", None) or getattr(game, "league", None)
    teams = list(getattr(league, "teams", []) or [])
    team = user_team(game)
    div = getattr(team, "division", "") if team else ""
    pool = [t for t in teams if div and getattr(t, "division", "") == div] \
        or teams
    def pts(t):
        return 2 * (getattr(t, "wins", 0) or 0) + \
            (getattr(t, "ot_losses", 0) or 0)
    pool.sort(key=pts, reverse=True)
    rows = []
    for i, t in enumerate(pool[:n], 1):
        nm = getattr(t, "team_name", "?")
        mark = " ◀" if team is not None and t is team else ""
        rows.append((f"{i}. {abbr(nm)} {nm}{mark}",
                     f"{getattr(t, 'wins', 0) or 0}-"
                     f"{getattr(t, 'losses', 0) or 0}-"
                     f"{getattr(t, 'ot_losses', 0) or 0} · {pts(t)} pts"))
    return rows or [("No league loaded", "")]


def league_best_rows(game, n=8):
    from native_ui.team_colors import abbr
    gm = _gm(game)
    league = getattr(gm, "league", None) or getattr(game, "league", None)
    pool = []
    for t in list(getattr(league, "teams", []) or []):
        tn = getattr(t, "team_name", "")
        for p in list(getattr(t, "roster", []) or []):
            pool.append((p, tn))
    # Beta9 perf: this scanned + full-sorted ~4,750 roster players
    # (overall_rating each) for an 8-row panel, and empty-state
    # screens built it repeatedly per refresh. nlargest is
    # documented-equivalent to sorted(reverse=True)[:n] (same tie
    # order) without the O(n log n) sort; the ovr is computed once
    # per player and carried into the row instead of recomputed.
    import heapq
    scored = [(_ovr(p), i, p, tn) for i, (p, tn) in enumerate(pool)]
    top = heapq.nlargest(n, scored, key=lambda x: (x[0], -x[1]))
    return [(p, f"{abbr(tn)} · {ovr} OVR")
            for ovr, _i, p, tn in top] or [("No players", "")]


def empty_state_data(game):
    """Back-compat shim: (accent, club, top, division, best) rows.

    Lane B: empty_state_panels no longer renders these generic
    snapshot panels (they were filler on Draft/History/Analytics/...).
    Kept for callers that pass _data=; the panels ignore it."""
    from native_ui.team_colors import colors
    team = user_team(game)
    accent = colors(getattr(team, "team_name", "") if team else "")["primary"]
    club_rows, _ = club_snapshot_rows(game)
    return (accent, club_rows, top_player_rows(game),
            league_snapshot_rows(game), league_best_rows(game))


def _league(game):
    gm = _gm(game)
    return getattr(gm, "league", None) or getattr(game, "league", None)


def _roster(game):
    team = user_team(game)
    return list(getattr(team, "roster", []) or []) if team else []


def _team_strength(team):
    roster = list(getattr(team, "roster", []) or [])
    top = sorted((_ovr(p) for p in roster), reverse=True)[:18]
    return round(sum(top) / max(1, len(top)), 1) if top else 0


def _proj_label(team):
    """Projected-strength label; a club with no roster data reads
    honest, never a fake "proj 0.0 OVR"."""
    v = _team_strength(team)
    return f"proj {v:.1f} OVR" if v > 0 else "no roster data"


def _played(team):
    return sum(int(getattr(team, k, 0) or 0)
               for k in ("wins", "losses", "ot_losses"))


def _season_on(game):
    """Enough games for the table to mean more than the rosters do."""
    team = user_team(game)
    return team is not None and _played(team) >= 10


def _points(team):
    return (2 * int(getattr(team, "wins", 0) or 0)
            + int(getattr(team, "ot_losses", 0) or 0))


def _club_rank(game):
    """(key to sort clubs by, what to say beside each)."""
    if not _season_on(game):
        return _team_strength, _proj_label
    return ((lambda t: (_points(t) / max(1, 2 * _played(t)), _points(t))),
            lambda t: "%d-%d-%d · %d pts" % (
                int(getattr(t, "wins", 0) or 0),
                int(getattr(t, "losses", 0) or 0),
                int(getattr(t, "ot_losses", 0) or 0), _points(t)))


def _ranked_clubs(game):
    """NHL clubs only: farm shells have no roster of their own."""
    teams = list(getattr(_league(game), "teams", []) or [])
    return [t for t in teams if getattr(
        t, "league_name", "National Hockey League")
        == "National Hockey League"] or teams


def _projected_rows(game, division_only=False, n=8):
    """Projected order by roster strength (labelled projected, never
    presented as standings). Own club marked."""
    team = user_team(game)
    teams = _ranked_clubs(game)
    rank, say = _club_rank(game)
    if division_only and team is not None:
        div = getattr(team, "division", "")
        pool = [t for t in teams if div and getattr(t, "division", "") == div]
        teams = pool or teams
    ranked = sorted(teams, key=rank, reverse=True)
    rows = []
    for i, t in enumerate(ranked[:n], 1):
        nm = getattr(t, "team_name", "?")
        mark = " ◀ you" if team is not None and t is team else ""
        rows.append((f"{i}. {nm}{mark}",
                     say(t), t))
    return rows or [("No league loaded", "")]


def _last_season_rows(game, n=8):
    """Last-season scoring from prior-season stashes; honest empty."""
    out = []
    for p in _roster(game):
        ls = last_season_line(p)
        if ls and player_pos(p) != "G":
            out.append((ls["pts"], p, ls["gp"], ls["g"], ls["a"]))
    out.sort(key=lambda x: -x[0])
    return [(p, f"{gp} GP · {g}G {a}A · {pts} PTS")
            for pts, p, gp, g, a in out[:n]]


def _position_rows(game):
    counts = {}
    for p in _roster(game):
        counts[player_pos(p)] = counts.get(player_pos(p), 0) + 1
    order = ("LW", "C", "RW", "LD", "RD", "D", "G")
    return [(pos, str(counts[pos])) for pos in order if counts.get(pos)] \
        or [("No roster loaded", "")]


def _age_rows(game):
    roster = _roster(game)
    if not roster:
        return [("No roster loaded", "")]
    bands = [("U23", 0), ("23-27 prime", 0), ("28-32", 0), ("33+", 0)]
    bands = [[k, 0] for k, _ in bands]
    for p in roster:
        age = int(getattr(p, "age", 25) or 25)
        bands[0 if age < 23 else 1 if age <= 27 else 2 if age <= 32 else 3][1] += 1
    avg = sum(int(getattr(p, "age", 25) or 25) for p in roster) / len(roster)
    rows = [(k, str(v)) for k, v in bands] + [("Average age", f"{avg:.1f}")]
    young = min(roster, key=lambda p: int(getattr(p, "age", 25) or 25))
    old = max(roster, key=lambda p: int(getattr(p, "age", 25) or 25))
    rows.append((young, f"youngest · {int(getattr(young, 'age', 0) or 0)}"))
    if old is not young:
        rows.append((old, f"oldest · {int(getattr(old, 'age', 0) or 0)}"))
    return rows


def _contract_rows(game):
    expiring, total = [], 0.0
    for p in _roster(game):
        c = getattr(p, "contract", None)
        hit = float(getattr(c, "cap_hit", getattr(c, "salary", 0)) or 0) \
            if c else 0.0
        total += hit
        yrs = int(getattr(c, "years_remaining", 0) or 0) if c else 0
        if yrs <= 1:
            expiring.append((hit, p, yrs))
    expiring.sort(key=lambda x: -x[0])
    rows = [(p, f"${hit / 1e6:.2f}M · {'expiring' if yrs <= 0 else '1 yr'}")
            for hit, p, yrs in expiring[:10]]
    return rows or [("No expiring deals", f"payroll ${total / 1e6:.1f}M")]


def _rfa_rows(game):
    """Own deals running out, the ones an offer sheet could take first."""
    from rfa_system import is_ufa_eligible
    rows = []
    for p in _roster(game):
        deal = getattr(p, "contract", None)
        if int(getattr(deal, "years_remaining", 0) or 0) <= 1:
            rows.append((is_ufa_eligible(p),
                         -float(getattr(deal, "salary", 0) or 0), p))
    rows.sort(key=lambda row: row[:2])
    return [(p, f"{'UFA' if free else 'RFA'} · ${-pay / 1e6:.2f}M")
            for free, pay, p in rows[:10]] \
        or [("No deals run out next summer", "")]


def _room_rows(game):
    roster = _roster(game)
    if not roster:
        return [("No roster loaded", "")]
    morale = [float(getattr(p, "morale", 70) or 70) for p in roster]
    hurt = [p for p in roster if not health_text(p)[1]]
    captains = [f"{getattr(p, 'full_name', '?')} ({p.captaincy})"
                for p in roster
                if str(getattr(p, "captaincy", "") or "") in ("C", "A")]
    rows = [("Room morale",
             ("Elated" if sum(morale) / len(morale) >= 80 else
              "Happy" if sum(morale) / len(morale) >= 60 else
              "Content" if sum(morale) / len(morale) >= 40 else "Unhappy"))]
    # Player objects (not name strings) so every name renders as a
    # clickable button to the player card (Caleb 2026-12-29).
    letters = [p for p in roster
               if str(getattr(p, "captaincy", "") or "") in ("C", "A")]
    low = min(roster, key=lambda p: float(getattr(p, "morale", 70) or 70))
    said = [(p, f"letter {p.captaincy}") for p in letters]
    said += [(p, "unavailable") for p in hurt[:4]]
    mood = morale_text(low)[0]
    said.append((low, mood if any(p is low for p, _why in said)
                 else f"watch · {mood}"))
    if not letters:
        rows.append(("Leadership", "no letters yet"))
    if not hurt:
        rows.append(("Unavailable", "everyone healthy"))
    # One card per man, however many reasons he has to be here.
    for man in dict.fromkeys(id(p) for p, _why in said):
        rows.append((next(p for p, _why in said if id(p) == man),
                     " · ".join(why for p, why in said if id(p) == man)))
    return rows


def _rival_rows(game, n=7):
    """Division rivals by projected strength -- day-one differentiation
    without inventing a rivalry history that has not happened yet."""
    team = user_team(game)
    if team is None:
        return [("No club loaded", "")]
    rank, say = _club_rank(game)
    div = getattr(team, "division", "")
    rivals = [t for t in _ranked_clubs(game)
              if t is not team and (not div
                                    or getattr(t, "division", "") == div)]
    rivals.sort(key=rank, reverse=True)
    return [(getattr(t, "team_name", "?"), say(t), t)
            for t in rivals[:n]] \
        or [("No division rivals loaded", "")]


def _lottery_rows(game, n=16):
    """Projected lottery odds order: weakest club holds the best
    odds, so it is #1 -- never the strongest-first standings order
    renumbered backwards."""
    team = user_team(game)
    teams = _ranked_clubs(game)
    rank, say = _club_rank(game)
    ranked = sorted(teams, key=rank)
    rows = []
    for i, t in enumerate(ranked[:n], 1):
        nm = getattr(t, "team_name", "?")
        mark = " \u25c0 you" if team is not None and t is team else ""
        rows.append((f"{i}. {nm}{mark}", say(t), t))
    return rows or [("No league loaded", "")]


# Context -> [(panel title, rows-fn)] : each empty/preseason screen
# shows ITS OWN next content (projected / last-season / watch-list),
# never the old Club snapshot / Top players / Division / League best
# filler that made Draft, History, Analytics, Journal and Discipline
# all look like the same screen.
_CONTEXT_PANELS = {
    "draft": [("Your draft needs (by position)", _position_rows),
              ("Age curve to draft against", _age_rows),
              ("Expiring deals creating holes", _contract_rows)],
    "history": [("Franchise cornerstones today", lambda g: top_player_rows(g, 12)),
                ("Projected division order", lambda g: _projected_rows(g, True, 8)),
                ("Last season's leaders", lambda g: _last_season_rows(g, 12)
                 or [("No prior season on file", "history starts now")])],
    "records": [("Last season's leaders", lambda g: _last_season_rows(g, 12)
                 or [("No prior season on file", "records start now")]),
                ("Closest to the book (OVR)", lambda g: top_player_rows(g, 12))],
    "analytics": [("Projected strength by position", _position_rows),
                  ("Last season's production", lambda g: _last_season_rows(g, 12)
                   or [("No prior season on file", "xG starts game one")]),
                  ("Projected division order", lambda g: _projected_rows(g, True, 8))],
    "journal": [("Decisions coming due", _contract_rows),
                ("Room state behind them", _room_rows)],
    "discipline": [("Clean sheet watch", _room_rows),
                   ("Division rivals to keep cool against", _rival_rows)],
    "stats": [("Last season (LS) leaders", lambda g: _last_season_rows(g, 12)
               or [("No prior season on file", "stats start game one")]),
              ("Projected club leaders (OVR)", lambda g: top_player_rows(g, 12))],
    "standings": [("Projected division order", lambda g: _projected_rows(g, True, 8)),
                  ("Projected league order", lambda g: _projected_rows(g, False, 16))],
    "playoffs": [("Projected bracket seeds", lambda g: _projected_rows(g, False, 16)),
                 ("Division rivals in the way", _rival_rows)],
    "ahl": [("Call-up depth by position", _position_rows),
            ("Youngest NHLers (option watch)", _age_rows)],
    "news": [("Storylines to watch", _room_rows),
             ("Rivals making noise", _rival_rows)],
    "camp": [("Camp battles by position", _position_rows),
             ("Room entering camp", _room_rows),
             ("Age curve in camp", _age_rows)],
    "offer_sheets": [("Your deals running out, RFAs first", _rfa_rows),
                     ("Needs an offer sheet could fill", _position_rows)],
    "trade_block": [("Surplus by position", _position_rows),
                    ("Expiring deals to shop", _contract_rows)],
    "shortlist": [("Needs to shortlist for", _position_rows),
                  ("Age curve to target", _age_rows)],
    "draft_central": [("Your draft needs", _position_rows),
                      ("Holes opening up", _contract_rows),
                      ("Age curve to replace", _age_rows),
                      ("Young core to build around",
                       lambda g: top_player_rows(g, 8))],
    "lottery": [("Projected lottery odds order (weakest first)",
                 _lottery_rows),
                ("Your age curve", _age_rows),
                ("Young core the pick joins",
                 lambda g: top_player_rows(g, 12))],
    "compare": [("Start with your best", lambda g: top_player_rows(g, 10)),
                ("Last season's leaders", lambda g: _last_season_rows(g, 10)
                 or [("No prior season on file", "")])],
    "fantasy": [("Your core to build around", lambda g: top_player_rows(g, 12)),
                ("Positional scarcity on your roster", _position_rows)],
    "multiplayer": [("Your club entering the league", lambda g: top_player_rows(g, 12)),
                    ("Division rivals (human or AI)", _rival_rows)],
    "gm_options": [("Front-office watch list", _contract_rows),
                   ("Room state", _room_rows)],
    "inbox": [("While it's quiet: watch list", _contract_rows),
              ("Room state", _room_rows)],
    "manager": [("GM watch list", _contract_rows),
                ("Division rivals", _rival_rows), ("Room state", _room_rows)],
    "morale": [("Room state", _room_rows)],
    "condition": [("Availability", _room_rows),
                  ("Workload by position", _position_rows)],
}
_CONTEXT_KEYS = (
    ("draft central", "draft_central"), ("offer sheet", "offer_sheets"),
    ("trade block", "trade_block"), ("shortlist", "shortlist"),
    ("lottery", "lottery"), ("compare", "compare"),
    ("fantasy", "fantasy"), ("multiplayer", "multiplayer"),
    ("gm option", "gm_options"), ("inbox", "inbox"),
    ("discipline", "discipline"), ("suspension", "discipline"),
    ("journal", "journal"), ("decision", "journal"),
    ("homegrown", "journal"), ("analytics", "analytics"),
    ("shot/xg", "analytics"), ("history", "history"),
    ("champion", "history"), ("record", "records"),
    ("draft", "draft"), ("standings", "standings"),
    ("playoff", "playoffs"), ("ahl", "ahl"), ("news", "news"),
    ("camp", "camp"), ("stats", "stats"), ("manager", "manager"),
    ("morale", "morale"), ("condition", "condition"),
)


def infer_context(note="", title=""):
    text = f"{title} {note}".lower()
    for needle, key in _CONTEXT_KEYS:
        if needle in text:
            return key
    return ""


# What a projection is called once the table has taken over from it.
_IN_SEASON = {
    "Projected division order": "Your division",
    "Projected league order": "League table",
    "Projected bracket seeds": "Best records",
    "Projected lottery odds order (weakest first)":
        "Lottery order today (weakest first)",
    "Projected club leaders (OVR)": "Best on the club (OVR)",
}


def context_panels(game, context="", note="", title=""):
    """[(title, rows)] for a screen's own empty/preseason content."""
    key = context or infer_context(note, title)
    spec = _CONTEXT_PANELS.get(key)
    if not spec:
        # Generic but still own-club specific, not snapshot filler.
        spec = [("Watch list", _contract_rows), ("Room state", _room_rows),
                ("Division rivals", _rival_rows)]
    out = []
    on = _season_on(game)
    for panel_title, fn in spec:
        if on:
            panel_title = _IN_SEASON.get(panel_title, panel_title)
        try:
            rows = fn(game)
        except Exception:
            rows = [("Unavailable right now", "")]
        out.append((panel_title, rows or [("Nothing yet", "")]))
    return out


def empty_state_panels(game, note="", _data=None, context="", title="",
                       panels=None):
    """Empty/preseason fill: the screen's OWN projected/last-season/
    watch-list panels in club colours. `_data` accepted for back-compat
    and ignored -- the generic snapshot panels are gone."""
    accent = team_accent(game)
    club = user_team(game)
    wrap = QWidget()
    lay = QVBoxLayout(wrap)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    if note:
        lab = QLabel(note)
        lab.setWordWrap(True)
        style_text(lab, "muted", 13)
        lay.addWidget(lab)
    spec = panels if panels is not None else context_panels(
        game, context=context, note=note, title=title)
    if len(spec) > 3:
        # Two rows of three: six panels in one row squeezed every
        # card to a sliver (analytics preseason).
        grid = QGridLayout()
        grid.setSpacing(8)
        for i, (panel_title, rows) in enumerate(spec):
            grid.addWidget(make_panel(panel_title, rows, accent, team=club),
                           i // 3, i % 3)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        # Panels hug their rows: stretching rows turned 1-line
        # empty panels into giant void cards (analytics/history
        # film). Slack goes below the grid, not inside the cards.
        lay.addLayout(grid)
    else:
        row = QHBoxLayout()
        row.setSpacing(8)
        for panel_title, rows in spec:
            row.addWidget(make_panel(panel_title, rows, accent, team=club), 1)
        lay.addLayout(row)
    lay.addStretch(1)
    return wrap


class BaseScreen(QWidget):
    """Base class for all game screens."""

    #: Human-readable name shown in nav
    title = "Screen"

    def __init__(self, game, main_window, parent=None):
        super().__init__(parent)
        self.game = game
        self.main_window = main_window
        self._layout = QVBoxLayout(self)
        # Density: 24/16 margins + 12 spacing wasted ~8% of a 1280x800
        # screen on blank frame. EHM-dense instead.
        self._layout.setContentsMargins(*SCREEN_MARGINS)
        self._layout.setSpacing(SCREEN_SPACING)
        self._identity_chip = None
        self._identity_context = None
        self._identity_bar = None
        self._home_btn = None
        self._build_header()
        self._build_body()
        # Career state can flip while this screen stays current
        # (load/new career routes through other screens, but a
        # same-screen re-show fires no showEvent and refresh()
        # overrides never call super). Poll like the topbar's
        # degraded badge; only the visible screen does any work.
        from PySide6.QtCore import QTimer
        # One timer for every screen: about 70 are open at once.
        cls = BaseScreen
        if cls._home_timer is None:
            cls._home_timer = QTimer()
            cls._home_timer.timeout.connect(cls._poll_home_btns)
            cls._home_timer.start(1000)
        cls._open_screens.add(self)

    def _build_header(self):
        """Identity band: team-colour bar + title + club chip/context.

        Was one plain-text label. Updated on every show so record/date
        are never stale."""
        band = QFrame()
        self._identity_band = self._page_band = band
        band.setObjectName("identity-band")
        band.setFixedHeight(42)  # chip stretched into a giant block when band grew
        h = QHBoxLayout(band)
        h.setContentsMargins(0, 4, 10, 4)
        h.setSpacing(10)
        self._identity_bar = QFrame()
        self._identity_bar.setFixedWidth(4)
        h.addWidget(self._identity_bar)
        # Visible mouse route home on every screen (see
        # make_home_button); career-gated in _refresh_home_btn.
        self._home_btn = make_home_button(self)
        h.addWidget(self._home_btn, 0, Qt.AlignVCenter)
        header = QLabel(sentence(self.title))
        header.setObjectName("section-header")
        header.setMinimumWidth(0)  # elides instead of overlapping chip mid-transition
        self._identity_title = header
        h.addWidget(header)
        h.addStretch()
        self._identity_context = QLabel("")
        self._identity_context.setObjectName("identity-context")
        h.addWidget(self._identity_context)
        self._identity_chip = QLabel("")
        self._identity_chip.setAlignment(Qt.AlignCenter)
        h.addWidget(self._identity_chip, 0, Qt.AlignVCenter)
        self._layout.addWidget(band)
        self._refresh_identity()

    def _go_home(self):
        """⌂ HOME: straight to the hub, whatever the back-history."""
        if self.main_window is not None:
            self.navigate_to("hub")

    def _refresh_home_btn(self):
        """HOME shows only once a career exists (topbar doctrine:
        pre-career chrome must not promise a hub that isn't there).
        Runs even when the identity band is suppressed (player
        profile's custom header carries the same button)."""
        btn = getattr(self, "_home_btn", None)
        if btn is not None:
            want = (user_team(self.game) is not None and getattr(
                self.main_window, "sidebar", None) is None)
            if btn.isVisible() != want:
                btn.setVisible(want)

    _home_timer = None
    _open_screens = weakref.WeakSet()

    @staticmethod
    def _poll_home_btns():
        for screen in list(BaseScreen._open_screens):
            if isValid(screen) and screen.isVisible():
                screen._refresh_home_btn()

    def _refresh_identity(self):
        if getattr(self.main_window, "sidebar", None) is not None:
            # The window's own header says all of this on every page.
            band = getattr(self, "_page_band", None)
            if band is not None:
                band.hide()
            return
        self._refresh_home_btn()
        if self._identity_chip is None:
            return
        try:
            from native_ui.team_colors import colors
            team = user_team(self.game)
            if team is None:
                self._identity_chip.hide()
                self._identity_context.setText("")
                style_text(self._identity_bar, None, None, None, extra=f"background:{TOKENS['accent']};")
                return
            name = getattr(team, "team_name", "") or ""
            c = colors(name)
            # Caleb 2026-12-29: team-colour fill behind text boxes
            # looks awful (muddy gold/brown gradient on every
            # screen). Neutral panel behind text; club colour is
            # only a thin accent rule + chip outline.
            band = getattr(self, "_identity_band", None)
            if band is not None:
                band.setStyleSheet(
                    "QFrame#identity-band { "
                    f"background: {TOKENS['panel']}; "
                    f"border: 1px solid {TOKENS['border']}; "
                    f"border-bottom: 2px solid {c['primary']}; "
                    "border-radius: 4px; }")
            style_text(self._identity_bar, None, None, None, extra=f"background:{c['primary']}; border-radius:2px;")
            narrow = self.width() and self.width() < 900
            self._identity_chip.setText(
                c['abbr'] if narrow else f"{c['abbr']}  {name}")
            self._identity_chip.setToolTip(name)
            # Context (record/date) drops first, chip second: at
            # transition widths all three overlapped/clipped.
            self._identity_context.setVisible(
                not (self.width() and self.width() < 1180))
            style_text(self._identity_chip, c['primary'], 12, 800, extra=f"background:{TOKENS['panel_alt']}; letter-spacing:1px; border:1px solid {c['primary']}; border-radius:4px; padding:3px 10px;")
            self._identity_chip.show()
            w = getattr(team, "wins", 0) or 0
            l = getattr(team, "losses", 0) or 0
            otl = getattr(team, "ot_losses", 0) or 0
            gm = _gm(self.game)
            date = getattr(gm, "current_date", None) or getattr(
                self.game, "current_date", None)
            bits = [f"{w}-{l}-{otl}"]
            if date:
                bits.append(str(date)[:10])
            self._identity_context.setText(" · ".join(bits))
        except Exception as e:
            print(f"[base] identity header failed: {e}")

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh_identity()
        # Beta9 perf: MainWindow.show_screen sets _navigating while it
        # switches + refreshes, then fits/names once AFTER the refresh
        # rebuild. Doing it here too walked the whole widget subtree
        # twice per switch (pre-refresh naming was discarded by the
        # rebuild anyway). Standalone shows (window restore) still
        # fit/name here.
        if not getattr(self.main_window, "_navigating", False):
            self._fit_tables()
            self._name_controls()
        hook = getattr(self, "_apply_scale_heights", None)
        if callable(hook):
            try:
                hook()
            except Exception as e:
                print(f"[base] scale heights failed: {e}")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Transition/window-resize: refit tables + identity instead of
        # leaving giant/clipped columns from the previous width.
        w = event.size().width()
        if abs(w - getattr(self, "_last_fit_w", 0)) >= 8:
            self._last_fit_w = w
            self._refresh_identity()
            self._fit_tables()

    def _name_controls(self):
        """Screen-reader names for key controls (a11y lane 4: only one
        setAccessibleName existed in the whole UI). Derived from the
        visible text / tooltip / placeholder; never overwrites a name
        a screen set deliberately."""
        try:
            kinds = (QPushButton, QComboBox, QLineEdit, QListWidget,
                     QCheckBox, QRadioButton, QSpinBox, QDoubleSpinBox,
                     QSlider, QTabWidget, QTableWidget, QTextEdit,
                     QPlainTextEdit)
            for w in self.findChildren(QWidget):
                if not isinstance(w, kinds) or w.accessibleName():
                    continue
                name = ""
                text = getattr(w, "text", None)
                if callable(text):
                    try:
                        name = str(text() or "").strip()
                    except Exception:
                        name = ""
                if not name and isinstance(w, QLineEdit):
                    name = w.placeholderText().strip()
                if not name:
                    name = (w.toolTip() or "").strip()
                if not name:
                    name = f"{self.title} {type(w).__name__[1:]}"
                # Strip emoji/symbols screen readers mangle.
                name = "".join(c for c in name
                               if c.isalnum() or c in " -/&()%.:").strip()
                if name:
                    w.setAccessibleName(name[:80])
        except Exception as e:
            print(f"[base] accessible naming failed: {e}")

    def _fit_tables(self):
        """Tables fill the width WITHOUT a giant PLAYER column.

        Lane B: slack is distributed across columns with name columns
        capped (distribute_column_widths, roster pattern). Tables a
        screen deliberately multi-stretched (roster/standings) and
        tables flagged _keep_stretch/_density_fitted are left alone;
        all-Stretch and single name-Stretch tables are converted."""
        for table in self.findChildren(QTableWidget):
            head_like_column(table)
        try:
            for t in self.findChildren(QTableWidget):
                if t.columnCount() < 2 or t.width() < 200:
                    continue
                if getattr(t, "_keep_stretch", False) or \
                        getattr(t, "_density_fitted", False):
                    continue
                hdr = t.horizontalHeader()
                headers = [(t.horizontalHeaderItem(c).text()
                            if t.horizontalHeaderItem(c) else "")
                           for c in range(t.columnCount())]
                stretch = [c for c in range(t.columnCount())
                           if hdr.sectionResizeMode(c) == QHeaderView.Stretch]
                # Deliberate multi-column spread (roster/standings):
                # respect it. A lone stretch on a prose column is fine.
                if len(stretch) >= 2:
                    continue
                # A lone Stretch (name OR prose: POT/LEADERSHIP/Form)
                # is the giant-column source -- convert it too and let
                # distribute_column_widths cap every column.
                viewport = t.viewport().width()
                if viewport < 200:
                    continue
                base_widths = getattr(t, "_lane_b_widths", None) or [
                    t.columnWidth(c) or default_column_width(headers[c])
                    for c in range(t.columnCount())]
                widths = distribute_column_widths(
                    base_widths, headers, viewport)
                hdr.setStretchLastSection(False)
                for c, w in enumerate(widths):
                    hdr.setSectionResizeMode(c, QHeaderView.Interactive)
                    if t.columnWidth(c) != w:
                        t.setColumnWidth(c, w)
        except Exception as e:
            print(f"[base] table fit failed: {e}")

    def _build_body(self):
        """Override in subclasses to build the screen content."""
        self._layout.addWidget(empty_state_panels(
            self.game, f"{self.title} — nothing here yet."))
        self._layout.addStretch()

    def refresh(self):
        """Reload data from the game object. Called on navigation."""
        pass

    def _mp_route(self, action, params, team=None):
        """Route a management intent to the MP host on a client machine.

        Returns True when routed (caller must NOT mutate local state --
        it would vanish on the next STATE_SYNC; the host applies the
        action and the sync refreshes the screen). Returns False in
        single-player / on the host, where local mutation is canonical.
        Raises on send failure so the caller can show the error instead
        of silently mutating client-local state.
        """
        gm = _gm(self.game)
        client = getattr(gm, "mp_client", None) or getattr(
            self.game, "mp_client", None)
        if client is None or getattr(gm, "mp_host", None) is not None:
            return False
        params = dict(params or {})
        if not params.get("team_id"):
            t = team or user_team(self.game)
            params["team_id"] = getattr(t, "team_name", "") or ""
        client.send_action(action, params)
        return True

    def _mp_send_or_warn(self, title, action, params):
        """`_mp_route` for a button: says it was sent, or why not.
        True when this computer must not change anything itself."""
        from native_ui.dialogs import modal
        try:
            if not self._mp_route(action, params):
                return False
            modal.information(self, title, "Sent to the host.")
        except Exception as e:
            modal.warning(self, title, f"Couldn't reach the host: {e}")
        return True

    def _mp_host_only(self, title):
        """True (after saying so) when only the host can do this."""
        from mp_routes import HOST_ONLY_TEXT, is_mp_client
        from native_ui.dialogs import modal
        if not is_mp_client(self.game):
            return False
        modal.information(self, title, HOST_ONLY_TEXT)
        return True

    def navigate_to(self, screen_name):
        """Navigate to another screen."""
        self.main_window.show_screen(screen_name)
