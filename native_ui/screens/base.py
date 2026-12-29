"""Base screen class for all native UI pages.

Every screen gets a direct reference to the game object and a reference
to the main window for navigation. No HTTP, no serialization -- just
Python method calls.
"""
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                               QTableWidgetItem,
                               QFrame, QGridLayout, QTableWidget, QHeaderView,
                               QPushButton, QComboBox, QLineEdit, QListWidget,
                               QCheckBox, QRadioButton, QSpinBox,
                               QDoubleSpinBox, QSlider, QTabWidget,
                               QTextEdit, QPlainTextEdit)
from PySide6.QtCore import Qt, QRect, QSize, QPoint
from PySide6.QtWidgets import QLayout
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
            pass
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
        w.setParent(None)
    except Exception:
        pass
    try:
        w.deleteLater()
    except Exception:
        pass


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
            pass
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
    (11px muted, table/column group). Text is upper-cased here so
    callers pass normal case."""
    lab = QLabel(str(text).upper())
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


def apply_table_density(table, row_h=TABLE_ROW_H):
    """Shared table density: row height + no vertical header.

    Font/header sizes come from the theme QSS; screens must not
    re-declare them. Pass a taller row_h only for in-cell controls."""
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(int(row_h))
    table.setAlternatingRowColors(True)
    return table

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
            v = fn()
            if v:
                return int(round(float(v)))
        v = float(getattr(p, "overall", 0) or 0)
        return int(round(v * 100)) if 0 < v <= 1.5 else int(round(v))
    except Exception:
        return 0


def _pos(p):
    pos = getattr(p, "primary_position", None) or getattr(p, "position", "?")
    pos = getattr(pos, "value", str(pos))
    return {"CENTER": "C", "LEFT_WING": "LW", "RIGHT_WING": "RW",
            "LEFT_DEFENSE": "LD", "RIGHT_DEFENSE": "RD",
            "GOALIE": "G"}.get(pos.upper(), pos)


def make_panel(title, rows, accent=TOKENS["accent"]):
    """rows: [(left, right)] or [str]. Dense card, accent top rule."""
    frame = QFrame()
    frame.setObjectName("panel")
    frame.setStyleSheet(
        f"QFrame#panel {{ border-top: 3px solid {accent}; }}")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(10, SPACE["sm"], 10, SPACE["md"])
    lay.setSpacing(3)
    head = QLabel(str(title).upper())
    head.setObjectName("panel-title")
    lay.addWidget(head)
    for row in rows or [("—", "")]:
        if isinstance(row, (tuple, list)):
            left, right = (list(row) + [""])[:2]
        else:
            left, right = row, ""
        h = QHBoxLayout()
        h.setSpacing(8)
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
    lay.addStretch()
    return frame


def make_tiles(items, accent=TOKENS["accent"]):
    """items: [(label, value)] -> one row of stat tiles."""
    row = QHBoxLayout()
    row.setSpacing(6)
    for label, value in items:
        card = QFrame()
        card.setObjectName("tile")
        card.setStyleSheet(
            f"QFrame#tile {{ border-top: 3px solid {accent}; }}")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(10, 4, 10, 4)
        cl.setSpacing(0)
        v = QLabel(str(value))
        style_text(v, "text_strong", 19, 900, extra="background:transparent;")  # tile value: display step, denser than TYPE display
        k = QLabel(str(label).upper())
        k.setObjectName("tile-title")
        cl.addWidget(v)
        cl.addWidget(k)
        row.addWidget(card, 1)
    return row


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
    rows = [(name, f"{w}-{l}-{otl}")]
    div = getattr(team, "division", "") or ""
    conf = getattr(team, "conference", "") or ""
    if div or conf:
        rows.append(("Division", " · ".join(x for x in (div, conf) if x)))
    if roster:
        top = sorted(roster, key=_ovr, reverse=True)
        rows.append(("Roster", f"{len(roster)} players"))
        rows.append(("Team OVR (top 18)",
                     str(round(sum(_ovr(p) for p in top[:18]) /
                               max(1, min(18, len(top)))))))
        rows.append(("Best player",
                     f"{getattr(top[0], 'full_name', '?')} · {_ovr(top[0])}"))
    cap = getattr(team, "cap_space", None)
    if cap is None:
        cap = getattr(team, "salary_cap_space", None)
    if isinstance(cap, (int, float)) and cap:
        rows.append(("Cap space", f"${cap / 1e6:.1f}M"))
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
    return [(f"{getattr(p, 'full_name', '?')}  ({_pos(p)})", str(_ovr(p)))
            for p in players[:n]] or [("No players", "")]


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
    return [(f"{getattr(p, 'full_name', '?')} ({abbr(tn)})", str(ovr))
            for ovr, _i, p, tn in top] or [("No players", "")]


def empty_state_data(game):
    """Rows behind empty_state_panels, computed once.

    Beta9 perf: player profile built these panels for all 7 tabs and
    stats/analytics for every empty section -- each call rescanned
    every league roster for League Best. Callers building several
    panel sets in one refresh compute the data once and pass it to
    empty_state_panels(_data=...); renders are identical."""
    from native_ui.team_colors import colors
    team = user_team(game)
    accent = colors(getattr(team, "team_name", "") if team else "")["primary"]
    club_rows, _ = club_snapshot_rows(game)
    return (accent, club_rows, top_player_rows(game),
            league_snapshot_rows(game), league_best_rows(game))


def empty_state_panels(game, note="", _data=None):
    """Standard 3-panel fill for empty screens: club / top players /
    division. Returns a QWidget to add under the empty-state note."""
    accent, club_rows, top_rows, div_rows, best_rows = \
        _data if _data is not None else empty_state_data(game)
    wrap = QWidget()
    lay = QVBoxLayout(wrap)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    if note:
        lab = QLabel(note)
        lab.setWordWrap(True)
        style_text(lab, "muted", 13)
        lay.addWidget(lab)
    row = QHBoxLayout()
    row.setSpacing(8)
    row.addWidget(make_panel("Club snapshot", club_rows, accent), 1)
    row.addWidget(make_panel("Top players", top_rows, accent), 1)
    row.addWidget(make_panel("Division", div_rows, accent), 1)
    row.addWidget(make_panel("League best (OVR)", best_rows, accent), 1)
    lay.addLayout(row, 1)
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
        self._build_header()
        self._build_body()

    def _build_header(self):
        """Identity band: team-colour bar + title + club chip/context.

        Was one plain-text label. Updated on every show so record/date
        are never stale."""
        band = QFrame()
        band.setObjectName("identity-band")
        band.setFixedHeight(38)  # chip stretched into a giant block when band grew
        h = QHBoxLayout(band)
        h.setContentsMargins(0, 4, 10, 4)
        h.setSpacing(10)
        self._identity_bar = QFrame()
        self._identity_bar.setFixedWidth(6)
        h.addWidget(self._identity_bar)
        header = QLabel(self.title.upper())
        header.setObjectName("section-header")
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

    def _refresh_identity(self):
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
            style_text(self._identity_bar, None, None, None, extra=f"background:{c['primary']}; border-radius:2px;")
            self._identity_chip.setText(f"{c['abbr']}  {name}")
            style_text(self._identity_chip, c['on_primary'], 12, 800, extra=f"background:{c['primary']}; letter-spacing:1px; border:1px solid {c['secondary']}; border-radius:4px; padding:3px 10px;")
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
        """Tables fill the width: stretch the name/team/player column
        instead of leaving the right 40% blank (roster/standings).
        Only touches tables whose columns under-fill the viewport."""
        try:
            for t in self.findChildren(QTableWidget):
                if t.columnCount() < 2 or t.width() < 200:
                    continue
                total = sum(t.columnWidth(c) for c in range(t.columnCount()))
                if total >= t.viewport().width() - 24:
                    continue
                if getattr(t, "_density_fitted", False):
                    continue
                # Screen already declared its own stretch column(s)
                # (roster PLAYER+HEALTH, standings spread): respect it
                # instead of re-stretching the name column over them.
                if any(t.horizontalHeader().sectionResizeMode(c)
                       == QHeaderView.Stretch
                       for c in range(t.columnCount())):
                    continue
                pick = None
                for c in range(t.columnCount()):
                    item = t.horizontalHeaderItem(c)
                    label = (item.text() if item else "").upper()
                    if any(k in label for k in ("PLAYER", "TEAM", "NAME")):
                        pick = c
                        break
                if pick is None:
                    pick = max(range(t.columnCount()),
                               key=lambda c: t.columnWidth(c))
                t.horizontalHeader().setSectionResizeMode(
                    pick, QHeaderView.Stretch)
                t._density_fitted = True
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

    def navigate_to(self, screen_name):
        """Navigate to another screen."""
        self.main_window.show_screen(screen_name)
