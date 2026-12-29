"""Puck Dynasty native main window (PySide6).

Steam-style native application shell. Hosts the hub dashboard and all
game screens as Qt widgets. No browser, no HTTP -- direct Python calls
into the game logic.
"""
import logging
import sys
import os
import re
import threading

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QStackedWidget, QScrollArea, QFrame, QGridLayout,
    QSizePolicy, QComboBox, QToolButton, QMenu,
)
from PySide6.QtCore import (
    Qt, QTimer, Signal, Slot, QSettings, QCoreApplication,
    QEventLoop)
from PySide6.QtGui import QAction, QFont, QShortcut, QKeySequence

from .theme import THEME_QSS, theme_qss, TOKENS, style_text
from native_ui.dialogs import modal as _modal
from native_ui.screens.base import clear_layout, left_click

_log = logging.getLogger(__name__)


# Canonical NHL abbreviations (Team objects don't carry an `abbreviation`
# attribute). Mirrors web_ui/bridge.py TEAM_ABBR and playoff_system.TEAM_ABBREVIATIONS.
_TEAM_ABBR = {
    "Anaheim Ducks": "ANA", "Boston Bruins": "BOS", "Buffalo Sabres": "BUF",
    "Calgary Flames": "CGY", "Carolina Hurricanes": "CAR",
    "Chicago Blackhawks": "CHI", "Colorado Avalanche": "COL",
    "Columbus Blue Jackets": "CBJ", "Dallas Stars": "DAL",
    "Detroit Red Wings": "DET", "Edmonton Oilers": "EDM",
    "Florida Panthers": "FLA", "Los Angeles Kings": "LAK",
    "Minnesota Wild": "MIN", "Montreal Canadiens": "MTL",
    "Montréal Canadiens": "MTL", "Nashville Predators": "NSH",
    "New Jersey Devils": "NJD", "New York Islanders": "NYI",
    "NY Islanders": "NYI", "New York Rangers": "NYR",
    "NY Rangers": "NYR", "Ottawa Senators": "OTT",
    "Philadelphia Flyers": "PHI", "Pittsburgh Penguins": "PIT",
    "San Jose Sharks": "SJS", "Seattle Kraken": "SEA",
    "St. Louis Blues": "STL", "Tampa Bay Lightning": "TBL",
    "Toronto Maple Leafs": "TOR", "Utah Hockey Club": "UTA",
    "Utah Mammoth": "UTA", "Vancouver Canucks": "VAN",
    "Vegas Golden Knights": "VGK", "Washington Capitals": "WSH",
    "Winnipeg Jets": "WPG",
}


def _team_abbr(team_name):
    """Canonical NHL 3-letter abbreviation (Team objects don't carry one)."""
    if not team_name:
        return "???"
    hit = _TEAM_ABBR.get(str(team_name).strip())
    if hit:
        return hit
    try:  # alias-aware table; [:3] made both NY clubs read "NY"
        from native_ui.team_colors import abbr as _abbr
        return _abbr(team_name)
    except Exception:
        return str(team_name)[:3].upper()


def _inbox_messages(game, gm, team=None):
    """The user's mail: team.inbox.messages (EmailInbox).

    Hub badge/tile used to iterate game.inbox/gm.inbox (both None) and
    read msg.read (EmailMessage has is_read), so the hub said "All
    caught up" with 34 unread in the lane D in-season save. The inbox
    screen and _fill_inbox_recent already read team.inbox.messages.
    """
    if team is None:
        team = (getattr(gm, "user_team", None)
                or getattr(game, "user_team", None))
    inbox = getattr(team, "inbox", None)
    msgs = getattr(inbox, "messages", None)
    if msgs is None and isinstance(inbox, (list, tuple)):
        msgs = inbox
    return list(msgs or [])


def _msg_is_read(m):
    if isinstance(m, dict):
        return bool(m.get("is_read", m.get("read", False)))
    return bool(getattr(m, "is_read", getattr(m, "read", False)))


def _inbox_unread_count(game, gm, team=None):
    """Unread as the inbox screen counts it: deduped, archived out.

    Raw count included duplicate copies + archived mail, so the hub
    INBOX badge disagreed with the inbox's own unread pill."""
    msgs = [m for m in _inbox_messages(game, gm, team)
            if not (m.get("is_archived") if isinstance(m, dict)
                    else getattr(m, "is_archived", False))]
    try:
        import workflow_inbox as _wi
        today = getattr(gm, "current_date", None) or \
            getattr(game, "current_date", None)
        msgs = [m for m, _n in _wi.dedupe_messages(msgs, today)]
    except Exception:
        pass
    return sum(1 for m in msgs if not _msg_is_read(m))


def _external_blockers(game):
    """Non-mail Continue blockers (captains, coach meeting, ...).

    They have no inbox message, so message-only counts said
    "0 blockers / All caught up" while the hub showed 2.  The inbox
    screen pins them as task rows; every hub count adds them too.
    """
    try:
        from native_ui.screens.inbox import (
            _external_blockers as _ext)
        return _ext(game)
    except Exception:
        return []


def _special_teams_pct(gm, team):
    """(pp_pct, pk_pct) for the hub strip, None when no opportunities.

    Same wrong-attribute class as the hub inbox bug: Team carries no
    power_play_pct/penalty_kill_pct (nor the raw counters), so the
    strip showed "—" forever. The recorded truth is per-game
    team_stats in gm.game_results (what the standings screen
    aggregates). Regular season only -- the strip sits next to the
    regular record/streak; preseason results are flagged in the
    ledger and would dilute both rates."""
    detail = _special_teams_detail(gm, team)
    return detail["pp_pct"], detail["pk_pct"]


def _special_teams_detail(gm, team):
    """Ledger-separated season PP/PK (audit2 #1).

    Canonical PP% is advantage sequences only; lightweight drawn
    opportunities are a separate labelled aggregate and are never
    summed into it (the old code mixed both under one PP%)."""
    from definitions_ledger import season_special_teams_aggregate
    name = getattr(team, "team_name", None)
    rows = []
    for res in (getattr(gm, "game_results", None) or []):
        if not isinstance(res, dict) or res.get("preseason"):
            continue
        ts = (res.get("team_stats") or {}).get(name)
        if isinstance(ts, dict):
            rows.append(ts)
    return season_special_teams_aggregate(rows)


class TopBar(QWidget):
    """Application header: brand + nav + inbox/save."""

    def __init__(self, main_window, parent=None):
        super().__init__(parent)
        self.setObjectName("topbar")
        self._main = main_window
        # Chrome visibility state (lane A): ONE source of truth.
        # INBOX/SAVE/GAME (and the section row) exist only once a
        # career is loaded, never on the main menu (they duplicate
        # its own buttons) and never over the loading screen (the
        # career may be half-built; nav clicks queued during the
        # overlay's processEvents would land mid-generation).
        # Defaults are the pre-career truth, so a freshly built
        # topbar never flashes career chrome before gating runs.
        self._has_career = False
        self._on_main_menu = True
        self._loading = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.setSpacing(8)

        # Brand (never shrink below content: truncated "PUCK DYN." otherwise)
        brand_box = QVBoxLayout()
        brand_box.setSpacing(0)
        brand = QLabel("PUCK DYNASTY")
        brand.setObjectName("brand")
        brand.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Preferred)
        self._brand = brand
        # Approved menu identity: static HOCKEY MANAGER sub-brand.
        # (Breadcrumb-under-brand replaced it and read as a redundant
        # "HUB" on the hub / broke the approved main menu.)
        brand_sub = QLabel("HOCKEY MANAGER")
        brand_sub.setObjectName("brand-sub")
        brand_sub.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Preferred)
        brand_sub.setToolTip("Puck Dynasty Hockey Manager")
        self._brand_sub = brand_sub
        self.breadcrumb = brand_sub
        brand_box.addWidget(brand)
        brand_box.addWidget(brand_sub)
        layout.addLayout(brand_box)
        layout.addSpacing(12)
        self.back_btn = QPushButton("\u25c0")  # Lane C EHM back/forward
        self.back_btn.setObjectName("nav-btn")
        self.back_btn.setToolTip("Back (Alt+Left / Esc)")
        self.back_btn.setAccessibleName("Back")
        self.back_btn.setEnabled(False)
        self.back_btn.setCursor(Qt.PointingHandCursor)
        self.back_btn.setFixedWidth(30)
        self.back_btn.clicked.connect(lambda: self._main.go_back())
        layout.addWidget(self.back_btn)
        self.fwd_btn = QPushButton("\u25b6")
        self.fwd_btn.setObjectName("nav-btn")
        self.fwd_btn.setToolTip("Forward (Alt+Right)")
        self.fwd_btn.setAccessibleName("Forward")
        self.fwd_btn.setEnabled(False)
        self.fwd_btn.setCursor(Qt.PointingHandCursor)
        self.fwd_btn.setFixedWidth(30)
        self.fwd_btn.clicked.connect(lambda: self._main.go_forward())
        layout.addWidget(self.fwd_btn)
        # HOME exists only once a career does (and never over the
        # loading screen): pre-career it promised a hub that did
        # not exist and duplicated the main menu it landed on.
        # With a career it is reachable from every screen incl.
        # the main menu. Visibility: _apply_chrome_visibility.
        self.home_btn = QPushButton("HOME")
        self.home_btn.setObjectName("nav-btn")
        self.home_btn.setCheckable(True)
        self.home_btn.setToolTip("Home (career hub)")
        self.home_btn.setAccessibleName("Home")
        self.home_btn.setCursor(Qt.PointingHandCursor)
        self.home_btn.clicked.connect(lambda: self._main.go_home())
        layout.addWidget(self.home_btn)
        layout.addSpacing(12)

        # ONE nav system (beta11 lane J, defect 6): the old OS menu row
        # (Club/League/Transactions/Front Office...) duplicated this
        # tab row with different labels for the same places. Now each
        # section is a split button -- click goes to the section's
        # home screen, the arrow opens its full directory menu (the
        # former menu-bar items, same labels). No second chrome row.
        self.setStyleSheet(
            "QToolButton#nav-btn { background: transparent; border: none;"
            f" color: {TOKENS['muted']}; font-size: 13px; font-weight: 700;"
            " letter-spacing: 1px; padding: 7px 34px 7px 10px; }"
            "QToolButton#nav-btn:hover { color: #ffffff;"
            " background-color: #162032; }"
            "QToolButton#nav-btn:checked { color: #ffffff;"
            " background-color: #1a2740;"
            " border-bottom: 3px solid #3B82F6; }"
            "QToolButton#nav-btn:disabled { color: #55617a; }"
            # Pass9 footage: the 18px dropdown arrow was the only route
            # to LEAGUE > Watch Live and was missed on first pass.
            # Wider, visibly separated arrow target.
            "QToolButton#nav-btn::menu-button { border: none;"
            " border-left: 1px solid #2a3a56; width: 26px; }")
        # Responsive labels (Chris dynamic screen sizes): full at
        # >=1600, short 1400-1599, shorter <1400.  Section keys
        # (routing/tooltips) always stay the full name.
        self._nav_labels = {
            "CLUB": ("CLUB", "CLUB", "CLUB"),
            "FRONT OFFICE": ("FRONT OFFICE", "FRONT OFF.", "STAFF"),
            "LEAGUE": ("LEAGUE", "LEAGUE", "LEAGUE"),
            "TRANSACTIONS": ("TRANSACTIONS", "TRANS.", "TRADES"),
            "FINANCES": ("FINANCES", "FINANCES", "MONEY"),
            "SYSTEMS": ("SYSTEMS", "SYSTEMS", "SYS."),
        }
        self._nav_buttons = {}
        for name in ["CLUB", "FRONT OFFICE", "LEAGUE", "TRANSACTIONS",
                     "FINANCES", "SYSTEMS"]:
            btn = QToolButton()
            btn.setText(name)
            btn.setObjectName("nav-btn")
            btn.setCheckable(True)
            btn.setPopupMode(QToolButton.MenuButtonPopup)
            btn.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Preferred)
            btn.setCursor(Qt.PointingHandCursor)
            btn._nav_tip = (
                f"{name}: click for section home, "
                f"arrow for all {name.title()} screens"
                + (" (incl. Watch Live)" if name == "LEAGUE" else ""))
            btn.setToolTip(btn._nav_tip)
            btn.clicked.connect(
                lambda checked, n=name: self._main.show_section(n))
            layout.addWidget(btn)
            self._nav_buttons[name] = btn

        layout.addStretch()

        # Audit2 #7: degraded-counter consumer.  safe_call counted
        # swallowed UI failures but nothing rendered the count, so a
        # broken getter still showed plausible zeros.  Badge appears
        # (and stays) once any degraded call is recorded; tooltip
        # names the worst contexts.  Polled, not per-refresh coupled.
        self.degraded_badge = QLabel("")
        self.degraded_badge.setObjectName("degraded-badge")
        self.degraded_badge.setAccessibleName(
            "Screen data incomplete warning")
        self.degraded_badge.setStyleSheet(
            "color: #f5c542; font-weight: 700; padding: 4px 8px;"
            " border: 1px solid #f5c542; border-radius: 4px;")
        self.degraded_badge.setVisible(False)
        layout.addWidget(self.degraded_badge)
        # Idempotent: launcher installs this too, but a main window
        # built without the launcher must still surface engine
        # ERROR fallbacks, not only safe_call UI failures.
        try:
            from native_ui.degraded import install_degraded_handler
            install_degraded_handler()
        except Exception:
            _log.debug("suppressed in __init__", exc_info=True)
        self._degraded_timer = QTimer(self)
        self._degraded_timer.timeout.connect(self.refresh_degraded)
        self._degraded_timer.start(2000)
        self.refresh_degraded()

        # Inbox + Save
        self.inbox_btn = QPushButton("INBOX")
        self.inbox_btn.setObjectName("nav-btn")
        self.inbox_btn.setCheckable(True)
        self.inbox_btn.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Preferred)
        self.inbox_btn.setCursor(Qt.PointingHandCursor)
        self.inbox_btn.clicked.connect(self._main.show_inbox)
        layout.addWidget(self.inbox_btn)

        self.save_btn = QPushButton("SAVE")
        self.save_btn.setObjectName("nav-btn")
        self.save_btn.setCheckable(True)
        self.save_btn.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Preferred)
        self.save_btn.setCursor(Qt.PointingHandCursor)
        self.save_btn.clicked.connect(lambda: self._main.show_screen("save"))
        layout.addWidget(self.save_btn)

        # GAME menu: setup/load/settings/multiplayer/shortcuts live
        # here (formerly a second menu row + two more topbar buttons).
        self.game_btn = QToolButton()
        self.game_btn.setText("GAME")
        self.game_btn.setObjectName("nav-btn")
        self.game_btn.setPopupMode(QToolButton.InstantPopup)
        self.game_btn.setSizePolicy(QSizePolicy.Minimum,
                                    QSizePolicy.Preferred)
        self.game_btn.setCursor(Qt.PointingHandCursor)
        layout.addWidget(self.game_btn)
        # Back-compat aliases (gating/resize code referenced these).
        self.mp_btn = self.game_btn
        self.settings_btn = self.game_btn

        self.shortcuts_btn = QPushButton("?")
        self.shortcuts_btn.setObjectName("nav-btn")
        self.shortcuts_btn.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        self.shortcuts_btn.setCursor(Qt.PointingHandCursor)
        self.shortcuts_btn.setToolTip("Keyboard shortcuts (?)")
        self.shortcuts_btn.setAccessibleName("Keyboard shortcuts")
        self.shortcuts_btn.clicked.connect(
            lambda: self._main.show_shortcuts_dialog())
        layout.addWidget(self.shortcuts_btn)
        self._apply_nav_labels(self.width())
        self._apply_chrome_visibility()

    def _apply_nav_labels(self, width):
        idx = 0 if width >= 1600 else 1 if width >= 1400 else 2
        for name, btn in self._nav_buttons.items():
            label = self._nav_labels[name][idx]
            if btn.text() != label:
                btn.setText(label)

    def refresh_degraded(self):
        """Render safe_call degraded count; injected fault -> visible."""
        try:
            from native_ui.degraded import degraded_count, degraded_counts
            n = degraded_count()
        except Exception:
            return
        badge = getattr(self, "degraded_badge", None)
        if badge is None:
            return
        if n:
            badge.setText(f"\u26a0 DATA INCOMPLETE ({n})")
            worst = sorted(degraded_counts().items(),
                           key=lambda kv: -kv[1])[:5]
            badge.setToolTip(
                "Some screen data failed to load and is showing "
                "fallbacks.\n" + "\n".join(
                    f"{ctx or '(no context)'}: {c}" for ctx, c in worst)
                + "\nDetails in the game log.")
            badge.setVisible(True)
        else:
            badge.setVisible(False)

    def set_active(self, name, screen=None):
        """Exactly one topbar highlight, naming the current screen.

        Stale-double root: only section buttons were checked, while
        HOME/INBOX/SAVE (QPushButton#nav-btn) kept keyboard focus
        after a click -- the :focus rule painted the old button
        white beside the newly checked section. Now HOME/INBOX/
        SAVE are checkable members of the same exclusive set, and
        focus left on a non-current nav button is cleared."""
        self.refresh_degraded()
        current = {"hub": self.home_btn, "inbox": self.inbox_btn,
                   "save": self.save_btn}.get(screen)
        for n, btn in self._nav_buttons.items():
            btn.setChecked(current is None and n == name)
        for btn in (self.home_btn, self.inbox_btn, self.save_btn):
            btn.setChecked(btn is current)
            if btn is not current and btn.hasFocus():
                btn.clearFocus()

    def set_breadcrumb(self, section, screen_label):
        """Record location; do NOT overwrite the HOCKEY MANAGER
        sub-brand (redundant HUB breadcrumb in footage). Screen
        identity bands already name the current screen."""
        parts = [p for p in (section, screen_label) if p]
        self._breadcrumb_text = " › ".join(parts) if parts else "HUB"
        self.breadcrumb.setToolTip(self._breadcrumb_text)

    def _apply_chrome_visibility(self):
        """INBOX/SAVE/GAME + section row: career-loaded only, off
        the main menu, and never over the loading screen. Every
        state change funnels here so refresh_gating (career just
        set mid-generation) cannot resurrect chrome over the
        loading overlay, and leaving the menu cannot resurrect it
        before a career exists (setup/settings/load screens)."""
        show = (self._has_career and not self._on_main_menu
                and not self._loading)
        for btn in list(self._nav_buttons.values()) + [
                self.inbox_btn, self.save_btn, self.game_btn,
                self.back_btn, self.fwd_btn]:
            btn.setVisible(show)
        # HOME: career-only (incl. from the main menu once a career
        # exists), hidden pre-career and while loading. Shortcuts
        # (?) stay always reachable.
        self.home_btn.setVisible(self._has_career and not self._loading)

    def set_breadcrumb(self, section, screen_label):
        """Record location; do NOT overwrite the HOCKEY MANAGER
        sub-brand (redundant HUB breadcrumb in footage). Screen
        identity bands already name the current screen."""
        parts = [p for p in (section, screen_label) if p]
        self._breadcrumb_text = " › ".join(parts) if parts else "HUB"
        self.breadcrumb.setToolTip(self._breadcrumb_text)

    def _apply_chrome_visibility(self):
        """INBOX/SAVE/GAME + section row: career-loaded only, off
        the main menu, and never over the loading screen. Every
        state change funnels here so refresh_gating (career just
        set mid-generation) cannot resurrect chrome over the
        loading overlay, and leaving the menu cannot resurrect it
        before a career exists (setup/settings/load screens)."""
        show = (self._has_career and not self._on_main_menu
                and not self._loading)
        for btn in list(self._nav_buttons.values()) + [
                self.inbox_btn, self.save_btn, self.game_btn,
                self.back_btn, self.fwd_btn]:
            btn.setVisible(show)

    def set_main_menu_mode(self, on_main_menu):
        """Main menu only: SAVE/GAME/INBOX duplicate the menu's own
        buttons, so hide them there; elsewhere they still wait for
        a loaded career (see _apply_chrome_visibility)."""
        self._on_main_menu = bool(on_main_menu)
        self._apply_chrome_visibility()

    def set_loading(self, loading):
        """Loading screen up/down (career generation / load): all
        career chrome hides for the duration, whatever the career
        state underneath, and restores exactly as it was after."""
        self._loading = bool(loading)
        self._apply_chrome_visibility()

    def refresh_gating(self, has_career):
        """Pre-career: career chrome is hidden entirely (beta11
        lane F: topbar LEAGUE opened an empty Standings screen
        before any career existed; lane A: SAVE/GAME over the
        setup/loading screens promised a career that did not
        exist yet). Brand + ? stay -- they are how a career
        starts / help is reached."""
        self._has_career = bool(has_career)
        reason = "Start or load a career first (Game > Setup Wizard)."
        for btn in list(self._nav_buttons.values()) + [self.inbox_btn]:
            btn.setEnabled(bool(has_career))
            btn.setToolTip(getattr(btn, "_nav_tip", "")
                           if has_career else reason)
            if not has_career:
                btn.setChecked(False)
        self._apply_chrome_visibility()

    # Short labels for narrow windows: full labels measured 1,249px
    # minimum against the 1,024px window floor, so the topbar forced
    # horizontal clipping/scroll at small sizes.
    _SHORT_LABELS = {"FRONT OFFICE": "STAFF", "TRANSACTIONS": "TRADES",
                     "FINANCES": "MONEY", "MULTIPLAYER": "MP",
                     "SETTINGS": "\u2699"}

    def resizeEvent(self, event):
        # Lane C: brand clipped ("PUCK DYNAS") at 1280 with back/fwd added;
        # drop the sub-brand and tighten spacing on narrow windows.
        w = event.size().width()
        narrow = w < 1450
        compact = w < 1280
        try:
            # Breadcrumb stays visible at every width -- hiding the
            # location cue on narrow windows was the complaint.
            self._brand_sub.setVisible(True)
            self.layout().setSpacing(3 if compact else 4 if narrow else 8)
            self.layout().setContentsMargins(
                6 if compact else 8 if narrow else 16, 8,
                6 if compact else 8 if narrow else 16, 8)
            self._apply_nav_labels(w)
            self.game_btn.setText("GAME")
            pad = "QPushButton#nav-btn { padding: 6px 5px; }" if compact \
                else ""
            for btn in list(self._nav_buttons.values()) + [
                    self.inbox_btn, self.save_btn]:
                btn.setStyleSheet(pad)
        except Exception:
            _log.debug("suppressed in resizeEvent", exc_info=True)
        super().resizeEvent(event)


class HubPage(QWidget):
    """Main dashboard: HTML-hub clone — team header, hero, tiles,
    stat strip, panels, scrolling ticker. Team-color themed."""

    # ---------- color helpers (mirror web hub.js) ----------
    @staticmethod
    def _hex_rgb(hexstr):
        m = re.match(r'^#([0-9a-fA-F]{6})$', str(hexstr or '').strip())
        if not m:
            return None
        n = int(m.group(1), 16)
        return ((n >> 16) & 255, (n >> 8) & 255, n & 255)

    @classmethod
    def _mix_hex(cls, a, b, t):
        ca, cb = cls._hex_rgb(a), cls._hex_rgb(b)
        if not ca or not cb:
            return a
        c = [round(ca[i] + (cb[i] - ca[i]) * t) for i in range(3)]
        return '#%02x%02x%02x' % tuple(c)

    @classmethod
    def _rgba(cls, hexstr, alpha):
        c = cls._hex_rgb(hexstr)
        if not c:
            return hexstr
        return 'rgba(%d,%d,%d,%s)' % (c[0], c[1], c[2], alpha)

    @staticmethod
    def _contrast_text(hexstr):
        """Black or white, whichever reads on a solid team colour."""
        c = HubPage._hex_rgb(hexstr)
        if not c:
            return "#ffffff"
        r, g, b = (v / 255.0 for v in c)
        lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
        return "#111111" if lum > 0.55 else "#ffffff"

    @staticmethod
    def _pos_group(p):
        pos = str(getattr(getattr(p, "primary_position", ""),
                          "value",
                          getattr(p, "primary_position", ""))
                  or "").upper()
        if getattr(p, "is_goalie", False) or "GOALIE" in pos \
                or pos == "G":
            return "G"
        if "DEFENSE" in pos or pos in ("LD", "RD", "D"):
            return "D"
        return "F"

    def _team_colors(self, team_name):
        """Return (primary, deep, soft, wash, glow) from real team data."""
        primary = TOKENS["accent"]
        try:
            from team_identity_system import NHLTeamIdentity
            ident = NHLTeamIdentity()
            tc = ident.get_team_colors(team_name or '')
            if tc and self._hex_rgb(getattr(tc, 'primary', '')):
                primary = tc.primary
        except Exception:
            _log.debug("suppressed in _team_colors", exc_info=True)
        deep = self._mix_hex(primary, TOKENS["black"], 0.45)
        soft = self._mix_hex(primary, TOKENS["panel"], 0.55)
        wash = self._rgba(primary, 0.10)
        glow = self._rgba(primary, 0.28)
        return primary, deep, soft, wash, glow

    # ---------- construction ----------
    def __init__(self, main_window, parent=None):
        super().__init__(parent)
        self._main = main_window
        self.setObjectName("hub-page")
        self._ticker_items = []
        self._ticker_pos = 0
        # Refresh perf: per-refresh memo (continue blockers, tier
        # counts, schedule parsing) + a results-join index cached
        # across refreshes.  _hub_painted gates the full-screen
        # loading overlay to the first career paint only.
        self._refresh_memo = None
        self._results_index = None
        self._results_index_key = None
        self._hub_painted = False
        self._refreshing = False

        self._outer = QVBoxLayout(self)
        self._outer.setContentsMargins(18, 6, 18, 0)
        self._outer.setSpacing(0)
        self._has_career = False

        self._hero_fg = "#ffffff"
        self._panel_user_hidden = self._load_panel_prefs()
        self._build_header()
        # Lane J: ACTION NEEDED above the Continue banner -- blockers
        # were buried under it (tester defect 7).
        self._build_first_tasks()
        self._build_hero()
        self._build_tiles()
        self._build_strip()
        self._build_panels()
        self._build_ticker()
        self._build_footer()

    def _build_header(self):
        """Build the franchise header (team name, pills, record)."""
        # ---- franchise header ----
        fhead = QHBoxLayout()
        fhead.setSpacing(16)
        left = QVBoxLayout()
        left.setSpacing(2)
        self.eyebrow = QLabel("FRANCHISE")
        self.eyebrow.setObjectName("hub-eyebrow")
        left.addWidget(self.eyebrow)
        self.team_label = QLabel("\u2014")
        self.team_label.setObjectName("hub-team")
        left.addWidget(self.team_label)
        # pills row (date + streak)
        pills = QHBoxLayout()
        pills.setSpacing(8)
        self.date_pill = QLabel("\u2014")
        self.date_pill.setObjectName("hub-pill")
        self.streak_pill = QLabel("\u2014")
        self.streak_pill.setObjectName("hub-pill")
        pills.addWidget(self.date_pill)
        pills.addWidget(self.streak_pill)
        pills.addStretch()
        left.addLayout(pills)
        fhead.addLayout(left)
        fhead.addStretch()
        self.record_label = QLabel("0-0-0")
        self.record_label.setObjectName("hub-record")
        self.record_label.setAlignment(Qt.AlignRight | Qt.AlignBottom)
        fhead.addWidget(self.record_label)
        self._outer.addLayout(fhead)

        # thin rule
        rule = QFrame()
        rule.setObjectName("hub-rule")
        rule.setFixedHeight(1)
        self._outer.addWidget(rule)
        self._outer.addSpacing(6)


    def _build_hero(self):
        """Build the CONTINUE SEASON hero banner."""
        # ---- hero CONTINUE SEASON banner ----
        self.hero = QFrame()
        self.hero.setObjectName("hub-hero")
        self.hero.setCursor(Qt.PointingHandCursor)
        # Pre-career the hero is the launch pad (New Career), not a
        # Continue that promises "Ready to play" over an empty franchise.
        self.hero.mousePressEvent = left_click(
            lambda: (self._main.on_continue() if self._has_career
                     else self._main.show_screen("setup")))
        hero_l = QVBoxLayout(self.hero)
        hero_l.setContentsMargins(18, 4, 18, 4)
        hero_l.setSpacing(3)
        hero_top = QHBoxLayout()
        hero_top.setSpacing(14)
        self.ready_pill = QLabel("\u25cf Ready to play")
        self.ready_pill.setObjectName("hub-ready-pill")
        self.ready_pill.setWordWrap(False)
        self.ready_pill.setMaximumWidth(460)
        self.ready_pill.setMinimumWidth(170)
        hero_top.addWidget(self.ready_pill)
        hero_title = QLabel("CONTINUE SEASON")
        hero_title.setObjectName("hub-hero-title")
        self.hero_title = hero_title
        hero_top.addWidget(hero_title)
        hero_top.addStretch()
        # arrow circle + next game
        self.hero_arrow = QLabel("\u2192")
        self.hero_arrow.setObjectName("hub-hero-arrow")
        self.hero_arrow.setAlignment(Qt.AlignCenter)
        hero_top.addWidget(self.hero_arrow)
        self.hero_next = QLabel("Next: \u2014")
        self.hero_next.setObjectName("hub-hero-next")
        self.hero_next.setWordWrap(True)
        self.hero_next.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.hero_next.setMinimumWidth(0)
        hero_top.addWidget(self.hero_next, 1)
        # Child labels ate the hero click (only bare frame area
        # continued); make every hero label click-transparent.
        for _lab in (self.ready_pill, hero_title, self.hero_arrow,
                     self.hero_next):
            _lab.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        hero_l.addLayout(hero_top)
        # auto-advance row
        hero_foot = QHBoxLayout()
        hero_foot.setSpacing(10)
        self.new_career_btn = QPushButton("\u25b6 New Career")
        self.new_career_btn.setObjectName("hub-new-btn")
        self.new_career_btn.setCursor(Qt.PointingHandCursor)
        self.new_career_btn.setToolTip(
            "Pick your club and GM profile in the setup wizard")
        self.new_career_btn.clicked.connect(
            lambda _c=False: self._main.show_screen("setup"))
        hero_foot.addWidget(self.new_career_btn)
        self.load_btn = QPushButton("Load Game")
        self.load_btn.setObjectName("hub-auto-btn")
        self.load_btn.setCursor(Qt.PointingHandCursor)
        self.load_btn.setToolTip("Load a saved career")
        self.load_btn.clicked.connect(
            lambda _c=False: self._main.show_screen("save"))
        hero_foot.addWidget(self.load_btn)
        self.auto_btn = QPushButton("\u25b6 Auto-advance")
        self.auto_btn.setObjectName("hub-auto-btn")
        self.auto_btn.setCursor(Qt.PointingHandCursor)
        self.auto_btn.clicked.connect(self._on_auto_advance)
        hero_foot.addWidget(self.auto_btn)
        # auto-advance status note (mirrors web th-auto-note)
        self.auto_note = QLabel("")
        self.auto_note.setAttribute(
            Qt.WA_TransparentForMouseEvents, True)
        self.auto_note.setObjectName("hub-auto-note")
        hero_foot.addWidget(self.auto_note)
        hero_foot.addStretch()
        hero_l.addLayout(hero_foot)
        self._outer.addWidget(self.hero)
        self._outer.addSpacing(5)


    def _build_first_tasks(self):
        """First-tasks / needs-attention card under the hero.

        Reuses the Continue blockers (same titles/actions as the
        blocker dialog) plus lines/save onboarding rows, so a new GM
        sees the next actions on the hub instead of discovering them
        by bouncing off Continue. Hidden when nothing needs doing.
        """
        self.first_tasks = QFrame()
        self.first_tasks.setObjectName("hub-first-tasks")
        lay = QVBoxLayout(self.first_tasks)
        lay.setContentsMargins(16, 4, 16, 4)
        lay.setSpacing(2)
        self.first_tasks_head = QLabel("FIRST TASKS — START HERE")
        self.first_tasks_head.setObjectName("hub-first-tasks-head")
        lay.addWidget(self.first_tasks_head)
        self._first_tasks_rows = QVBoxLayout()
        self._first_tasks_rows.setSpacing(4)
        lay.addLayout(self._first_tasks_rows)
        self.first_tasks.hide()
        self._outer.addWidget(self.first_tasks)
        self._outer.addSpacing(5)

    def _build_tiles(self):
        """Build primary and secondary navigation tiles."""
        # ---- primary tiles: ROSTER / INBOX / SCHEDULE / TEAM STATS ----
        tile_grid = QGridLayout()
        tile_grid.setSpacing(8)
        self._nav_tiles = {}
        # Meaningful glyphs (footage: abstract geometric marks read
        # as decoration): people / envelope / calendar / chart.
        primary = [
            ("roster", "ROSTER", "\U0001f465", "roster"),
            ("inbox", "INBOX", "\u2709", "inbox"),
            ("schedule", "SCHEDULE", "\U0001f4c5", "schedule"),
            ("stats", "TEAM STATS", "\U0001f4ca", "stats"),
        ]
        for i, (key, label, icon, screen) in enumerate(primary):
            tile = self._make_nav_tile(label, icon, screen, big=True)
            tile_grid.addWidget(tile, 0, i)
            self._nav_tiles[key] = tile
        # inbox badge
        self.inbox_badge = QLabel("0")
        self.inbox_badge.setObjectName("hub-badge")
        self.inbox_badge.setAlignment(Qt.AlignCenter)
        self.inbox_badge.hide()
        self._nav_tiles["inbox"]._badge_holder.addWidget(self.inbox_badge)
        for _c in range(4):
            tile_grid.setColumnStretch(_c, 1)
        self._outer.addLayout(tile_grid)
        self._outer.addSpacing(6)

        # Lane J density: no "MORE" label row -- it cost the Atlantic
        # panel its 8th row when the blockers card is up.
        self._more_label = None

        # ---- secondary tiles ----
        more_grid = QGridLayout()
        more_grid.setSpacing(8)
        secondary = [
            ("lines", "LINES", "\U0001f9e9", "Line combinations", "lines"),
            ("trades", "TRADES", "\u21c4", "Trade center", "trades"),
            ("scouting", "SCOUTING", "\U0001f50d", "Assignments", "scouting"),
            ("staff", "STAFF", "\U0001f4cb", "Coaches & management", "staff"),
            ("tactics", "TACTICS", "\u265f", "Systems & practice", "tactics"),
            ("standings", "STANDINGS", "\U0001f3c6", "League table", "standings"),
        ]
        for i, (key, label, icon, sub, screen) in enumerate(secondary):
            tile = self._make_nav_tile(label, icon, screen, big=False,
                                       sub=sub)
            tile.setParent(self); tile.hide()  # calm hub: shortcut row below
            self._nav_tiles[key] = tile
        # ---- secondary tiles row 2: mainline feature ports ----
        secondary2 = [
            ("practice", "PRACTICE", "\U0001f3d2", "Drills & coach runs", "practice_center"),
            ("goals", "SEASON GOALS", "\U0001f3af", "Player targets", "season_goals"),
            ("offseason", "OFFSEASON", "\u2600", "Summer programs", "offseason_programs"),
            ("jerseys", "JERSEYS", "\U0001f455", "Jersey numbers", "jersey_numbers"),
            ("gmrels", "GM RELATIONS", "\U0001f91d", "GM relationships", "gm_relationships"),
            ("gmopts", "GM OPTIONS", "\u2699", "Front-office tools", "gm_options"),
        ]
        for i, (key, label, icon, sub, screen) in enumerate(secondary2):
            tile = self._make_nav_tile(label, icon, screen, big=False,
                                       sub=sub)
            tile.setParent(self); tile.hide()
            self._nav_tiles[key] = tile
        # Calm hub (Caleb: main screen way too much going on):
        # 12 secondary destinations collapse to one flat shortcut
        # row; top nav + these links carry navigation, panels get
        # the screen. Live subs still refresh on the hidden tiles.
        self._shortcut_row = QHBoxLayout()
        self._shortcut_row.setSpacing(2)
        self._shortcut_btns = {}
        for key, label, _icon, _sub, screen in secondary + secondary2:
            btn = QPushButton(label.title())
            btn.setObjectName("hub-shortcut")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip("Open %s" % label.title())
            btn.clicked.connect(
                lambda _c=False, sc=screen: self._tile_click(sc))
            self._shortcut_row.addWidget(btn, 1)
            self._shortcut_btns[key] = btn
        self._outer.addLayout(self._shortcut_row)
        self._outer.addSpacing(8)


    def _build_strip(self):
        """Build the 8-block stat strip."""
        # ---- stat strip (8 blocks) ----
        strip = QHBoxLayout()
        strip.setSpacing(6)
        self._strip = {}
        strip_defs = [
            ("record", "RECORD"), ("points", "POINTS"),
            ("gf", "GOALS / GM"), ("ga", "AGAINST / GM"),
            ("pp", "POWER PLAY"), ("pk", "PENALTY KILL"),
            ("streak", "STREAK"), ("cap", "CAP SPACE"),
        ]
        for key, label in strip_defs:
            cell = self._make_strip_cell(label)
            strip.addWidget(cell, 1)
            self._strip[key] = cell
        self._outer.addLayout(strip)
        self._outer.addSpacing(5)


    def _build_panels(self):
        """Build the panels grid."""
        # ---- panels grid (4 columns, matching HTML .th-panels) ----
        panels = QGridLayout()
        panels.setSpacing(6)
        self._panels_grid = panels
        self.panel_next = self._make_panel("NEXT GAME", click_screen="schedule")
        self.panel_next.setMinimumHeight(126)
        # No AlignTop here: aligned widgets overflow their grid cell
        # when taller than the row (Atlantic panel overlapped the
        # INJURIES panel and its last rows were cut in footage).
        panels.addWidget(self.panel_next, 0, 0)
        self.panel_stand = self._make_panel("DIVISION", click_screen="standings")
        # Head + header + 8 rows at 17px + margins; below this the
        # grid compresses rows into each other.
        self.panel_stand.setMinimumHeight(182)
        panels.addWidget(self.panel_stand, 0, 1)
        self.panel_lead = self._make_panel("TEAM LEADERS", click_screen="stats")
        panels.addWidget(self.panel_lead, 0, 2, Qt.AlignTop)
        self.panel_form = self._make_panel("RECENT FORM", click_screen="schedule")
        panels.addWidget(self.panel_form, 0, 3, Qt.AlignTop)
        # Batch D: the 7 HTML panels the native hub was missing
        # SCHEDULE panel merged away (lane B): Next Game + Opening
        # Stretch/Recent Form already carry the fixtures; a third
        # schedule list was pure duplication.  Widget kept (hidden)
        # so references/customize state stay stable.
        self.panel_sched = self._make_panel("SCHEDULE", click_screen="schedule")
        self.panel_sched._hub_auto_hidden = True
        panels.addWidget(self.panel_sched, 1, 0)
        self.panel_inj = self._make_panel(
            "INJURIES & MORALE", click_screen="morale")
        panels.addWidget(self.panel_inj, 1, 1)
        # Morale folds into the injuries panel (same destination);
        # widget kept hidden for reference stability.
        self.panel_morale = self._make_panel("MORALE", click_screen="morale")
        self.panel_morale._hub_auto_hidden = True
        panels.addWidget(self.panel_morale, 1, 2)
        self.panel_prosp = self._make_panel("TOP PROSPECTS", click_screen="development")
        panels.addWidget(self.panel_prosp, 1, 3)
        self.panel_mile = self._make_panel(
            "MILESTONES & ICONIC GAMES", click_screen="history")
        panels.addWidget(self.panel_mile, 2, 0)
        self.panel_iconic = self._make_panel("ICONIC GAMES", click_screen="history")
        self.panel_iconic._hub_auto_hidden = True
        panels.addWidget(self.panel_iconic, 2, 1)
        self.panel_inbox = self._make_panel("INBOX \u2014 RECENT", click_screen="inbox")
        panels.addWidget(self.panel_inbox, 2, 2)
        panels.setColumnStretch(0, 11)
        panels.setColumnStretch(1, 16)
        panels.setColumnStretch(2, 13)
        panels.setColumnStretch(3, 10)
        self._outer.addLayout(panels)
        self._decorate_panel_heads()

        self._outer.addStretch()


    def _build_ticker(self):
        """Build the scrolling ticker."""
        # ---- ticker (bottom, scrolling marquee) ----
        tick_wrap = QHBoxLayout()
        tick_wrap.setSpacing(0)
        tick_wrap.setContentsMargins(0, 0, 0, 0)
        tick_label = QLabel("PUCK DYNASTY WIRE")
        self._ticker_label = tick_label
        tick_label.setObjectName("hub-ticker-label")
        tick_wrap.addWidget(tick_label)
        self.ticker = QLabel("Loading scores\u2026")
        self.ticker.setObjectName("hub-ticker")
        self.ticker.setCursor(Qt.PointingHandCursor)
        self.ticker.mousePressEvent = left_click(
            lambda: self._main.show_screen("news"))
        tick_wrap.addWidget(self.ticker, 1)
        self._outer.addLayout(tick_wrap)


    def _build_footer(self):
        """Build the footer hints bar."""
        # ---- footer hints bar (mirrors web footer.hints) ----
        foot = QHBoxLayout()
        foot.setContentsMargins(0, 3, 0, 4)
        foot.setSpacing(18)
        hint1 = QLabel("<b>Click</b> a tile to open")
        hint1.setObjectName("hub-hint")
        hint1.setTextFormat(Qt.RichText)
        foot.addWidget(hint1)
        hint2 = QLabel("<b>Esc</b> back to hub")
        hint2.setObjectName("hub-hint")
        hint2.setTextFormat(Qt.RichText)
        foot.addWidget(hint2)
        foot.addStretch()
        self.customize_btn = QPushButton("Customize hub \u25be")
        self.customize_btn.setObjectName("hub-exit-btn")
        self.customize_btn.setToolTip(
            "Show or hide hub panels (remembered between sessions)")
        self.customize_btn.setCursor(Qt.PointingHandCursor)
        self.customize_btn.clicked.connect(self._open_customize_menu)
        foot.addWidget(self.customize_btn)
        self.exit_btn = QPushButton("\u23fb Exit")
        self.exit_btn.setObjectName("hub-exit-btn")
        self.exit_btn.setToolTip("Save and quit Puck Dynasty")
        self.exit_btn.setCursor(Qt.PointingHandCursor)
        self.exit_btn.clicked.connect(self._on_hub_exit)
        foot.addWidget(self.exit_btn)
        self._outer.addLayout(foot)

        # loading overlay ("LOADING FRANCHISE…" — mirrors web spinner)
        self._loading = QLabel("\u27f3 LOADING FRANCHISE\u2026")
        self._loading.setObjectName("hub-loading")
        self._loading.setAlignment(Qt.AlignCenter)
        self._loading.hide()
        # overlay is positioned over the page on refresh
        self._loading.setParent(self)

        # ticker scroll timer (runs only while hub is visible --
        # showEvent/hideEvent; it used to tick forever off-screen)
        self._ticker_timer = QTimer(self)
        self._ticker_timer.timeout.connect(self._scroll_ticker)

        self._apply_base_styles()

    # ---------- widget factories ----------
    def _apply_base_styles(self):
        self.setStyleSheet(f"""
            #hub-page {{ background: {TOKENS["bg"]}; }}
            #hub-eyebrow {{
                font-size: 12px; font-weight: 800; letter-spacing: 3px;
                color: {TOKENS["accent"]};
            }}
            #hub-team {{
                font-size: 26px; font-weight: 900; color: {TOKENS["text_strong"]};
            }}
            #hub-record {{
                font-size: 22px; font-weight: 800; color: {TOKENS["text_strong"]};
                letter-spacing: 1px;
            }}
            #hub-pill {{
                background: rgba(255,255,255,0.08);
                border: 1px solid rgba(255,255,255,0.14);
                border-radius: 12px; padding: 4px 12px;
                font-size: 12px; color: {TOKENS["text"]};
            }}
            #hub-rule {{ background: rgba(255,255,255,0.09); border: none; }}
            #hub-ready-pill {{
                background: rgba(6,12,26,0.32);
                border: 1px solid rgba(255,255,255,0.28);
                border-radius: 14px; padding: 5px 12px;
                font-size: 12px; font-weight: 600; color: {TOKENS["text_strong"]};
            }}
            #hub-hero-title {{
                font-size: 23px; font-weight: 900; color: {TOKENS["text_strong"]};
                letter-spacing: 1px; background: transparent;
            }}
            #hub-hero-arrow {{
                background: {TOKENS["text_strong"]}; color: #1c3f92;
                border-radius: 22px; min-width: 44px; min-height: 44px;
                max-width: 44px; max-height: 44px;
                font-size: 22px; font-weight: 800;
            }}
            #hub-hero-next {{ font-size: 14px; font-weight: 600; color: rgba(255,255,255,0.94); background: transparent; }}
            #hub-auto-btn {{
                background: rgba(10,16,30,0.55); color: {TOKENS["text"]};
                border: 1px solid rgba(255,255,255,0.35); border-radius: 8px;
                padding: 6px 14px; font-size: 13px; font-weight: 600;
            }}
            #hub-auto-btn:hover {{ border-color: {TOKENS["accent"]}; color: {TOKENS["text"]}; }}
            #hub-new-btn {{
                background: {TOKENS["text_strong"]}; color: #1c3f92; border: none;
                border-radius: 8px; padding: 8px 22px;
                font-size: 15px; font-weight: 800;
            }}
            #hub-new-btn:hover {{ background: {TOKENS["accent_pale"]}; }}
            #hub-first-tasks {{
                background: {TOKENS["panel"]};
                border: 1px solid rgba(245,158,11,0.55);
                border-left: 4px solid {TOKENS["warn2"]}; border-radius: 10px;
            }}
            #hub-first-tasks-head {{
                font-size: 13px; font-weight: 800; letter-spacing: 2px;
                color: {TOKENS["warn2"]}; background: transparent;
            }}
            #hub-task-label {{
                font-size: 13px; color: {TOKENS["text"]}; background: transparent;
            }}
            #hub-task-btn {{
                background: rgba(59,130,246,0.18); color: {TOKENS["accent_pale"]};
                border: 1px solid rgba(59,130,246,0.6); border-radius: 6px;
                padding: 4px 14px; font-size: 12px; font-weight: 700;
            }}
            #hub-task-btn:hover {{ background: rgba(59,130,246,0.35); }}
            #hub-auto-note {{
                font-size: 12px; color: {TOKENS["muted"]}; font-style: italic;
            }}
            #hub-hint {{ font-size: 12px; color: {TOKENS["muted2"]}; }}
            #hub-hint b {{ color: {TOKENS["text"]}; font-weight: 700; }}
            #hub-exit-btn {{
                background: transparent; border: 1px solid {TOKENS["border_strong"]};
                border-radius: 6px; padding: 4px 14px;
                font-size: 12px; font-weight: 600; color: {TOKENS["text_soft"]};
            }}
            #hub-exit-btn:hover {{ border-color: {TOKENS["danger"]}; color: {TOKENS["text_strong"]}; }}
            #hub-loading {{
                background: rgba(6,10,19,0.82);
                font-size: 18px; font-weight: 800; letter-spacing: 3px;
                color: {TOKENS["accent"]};
            }}
            #hub-more-label {{
                font-size: 12px; font-weight: 800; letter-spacing: 4px;
                color: rgba(255,255,255,0.38);
            }}
            #hub-badge {{
                background: {TOKENS["danger"]}; color: {TOKENS["text_strong"]}; border-radius: 13px;
                min-width: 26px; min-height: 26px; max-height: 26px;
                padding: 0 6px;
                font-size: 13px; font-weight: 800;
            }}
            #hub-strip-cell {{
                background: {TOKENS["panel_alt"]};
                border: 1px solid rgba(255,255,255,0.07);
                border-radius: 6px; padding: 2px 8px;
            }}
            #hub-strip-val {{ font-size: 15px; font-weight: 800; color: {TOKENS["text_strong"]}; }}
            #hub-strip-label {{
                font-size: 10px; font-weight: 700; letter-spacing: 1px;
                color: {TOKENS["accent"]};
            }}
            #hub-strip-sub {{ font-size: 10px; color: {TOKENS["faint"]}; }}
            #hub-panel {{
                background: {TOKENS["bg"]};
                border: 1px solid #1b2740; border-radius: 3px;
            }}
            #hub-panel-head {{
                font-size: 13px; font-weight: 700; letter-spacing: 2px;
                color: {TOKENS["text_strong"]};
                background: {TOKENS["panel"]}; padding: 8px 12px;
            }}
            #hub-shortcut {{
                background: transparent; border: none; border-radius: 6px;
                padding: 5px 4px; font-size: 12px; font-weight: 700;
                color: {TOKENS["muted"]};
            }}
            #hub-shortcut:hover {{ background: {TOKENS["panel"]}; color: {TOKENS["text_strong"]}; }}
            #hub-ticker-label {{
                background: #1e3a8a; color: {TOKENS["text_strong"]};
                font-size: 11px; font-weight: 800; letter-spacing: 2px;
                padding: 5px 14px;
            }}
            #hub-ticker {{
                background: {TOKENS["bg"]}; color: {TOKENS["text"]};
                font-size: 13px; font-weight: 600; letter-spacing: 0.6px;
                padding: 5px 12px;
            }}
        """)

    def _make_nav_tile(self, label, icon, screen, big=True, sub=""):
        frame = QFrame()
        frame.setObjectName("hub-nav-tile")
        frame.setCursor(Qt.PointingHandCursor)
        # Dense two-row tile: icon+label on one row, live sub below.
        # The old icon-row / stretch / label / sub stack left a tall
        # empty middle on every tile (footage).
        frame.setMinimumHeight(44 if big else 38)
        frame.setToolTip("Open %s" % label.title())
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(10, 4, 10, 4)
        lay.setSpacing(1)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        ic = QLabel(icon)
        ic.setAlignment(Qt.AlignCenter)
        _isz = 34 if big else 28
        ic.setFixedSize(_isz, _isz)
        ic.setStyleSheet(
            f"font-size: %dpx; color: {TOKENS['accent_light']};"
            f" background: {TOKENS['surface']};"
            f" border: 1px solid {TOKENS['border_strong']};"
            " border-radius: 7px;"
            % (17 if big else 14))
        top.addWidget(ic)
        lb = QLabel(label)
        lb.setStyleSheet(
            f"font-size: %dpx; font-weight: 900; color: {TOKENS["text_strong"]}; background: transparent;"
            % (16 if big else 12.5))
        lb.setMinimumWidth(0)
        top.addWidget(lb, 1)
        badge_holder = QVBoxLayout()
        badge_holder.setContentsMargins(0, 0, 0, 0)
        top.addLayout(badge_holder)
        lay.addLayout(top)
        # Always a sub label: big tiles get live info in refresh
        # (density -- no empty tile middles).
        sb = QLabel(sub)
        style_text(sb, None, 12, None, extra="color: rgba(255,255,255,0.55); background: transparent;")
        sb.setWordWrap(True)
        lay.addWidget(sb)
        frame._sub = sb
        # Tile labels/icon ate tile clicks; frame owns the click.
        for _lab in (ic, lb, sb):
            _lab.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        frame.setStyleSheet(
            f"#hub-nav-tile {{ background: {TOKENS["panel"]};"
            " border: 1px solid rgba(255,255,255,0.09);"
            " border-radius: 10px; }")
        frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        lb.setWordWrap(True)
        frame.mousePressEvent = left_click(
            lambda s=screen: self._tile_click(s))
        frame._badge_holder = badge_holder
        return frame

    def _make_strip_cell(self, label):
        cell = QFrame()
        cell.setObjectName("hub-strip-cell")
        lay = QVBoxLayout(cell)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setSpacing(1)
        val = QLabel("\u2014")
        val.setObjectName("hub-strip-val")
        val.setAlignment(Qt.AlignCenter)
        lab = QLabel(label)
        lab.setObjectName("hub-strip-label")
        lab.setAlignment(Qt.AlignCenter)
        sub = QLabel("")
        sub.setObjectName("hub-strip-sub")
        sub.setAlignment(Qt.AlignCenter)
        lay.addWidget(val)
        lay.addWidget(lab)
        lay.addWidget(sub)
        # Labels ate cell clicks (same as nav tiles); the cell owns
        # the click when a strip state routes somewhere (fantasy
        # draft pending).
        for _lab in (val, lab, sub):
            _lab.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        cell._val = val
        cell._lab = lab
        cell._sub = sub
        return cell

    def _make_panel(self, title, click_screen=None):
        panel = QFrame()
        panel.setObjectName("hub-panel")
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QLabel(title)
        head.setObjectName("hub-panel-head")
        if click_screen:
            head.setCursor(Qt.PointingHandCursor)
            style_text(head, "muted", 12, 800, extra="letter-spacing: 2px; padding: 6px 12px 0 12px; background: transparent; text-decoration: underline;")
            head.setToolTip(f"Open {click_screen.replace('_', ' ')}")
            head.mousePressEvent = left_click(
                lambda s=click_screen: self._main.show_screen(s))
        head.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        lay.addWidget(head)
        body_wrap = QWidget()
        body = QVBoxLayout(body_wrap)
        body.setContentsMargins(10, 3, 10, 3)
        body.setSpacing(2)
        lay.addWidget(body_wrap, 1)
        panel._body = body
        panel._head = head
        panel.setMinimumWidth(0)
        panel.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        return panel

    # ---------- customizable panels / one-screen layout ----------
    # (key, label, attr) in display priority order.  SCHEDULE is
    # gone (merged into Next/Opening), MORALE folds into INJURIES,
    # ICONIC folds into MILESTONES -- 8 panels = 2 rows at 1600px.
    _PANEL_DEFS = (
        ("next", "Next Game", "panel_next"),
        ("stand", "Division", "panel_stand"),
        ("lead", "Leaders / Ones to Watch", "panel_lead"),
        ("inj", "Injuries & Morale", "panel_inj"),
        ("inbox", "Inbox \u2014 Recent", "panel_inbox"),
        ("form", "Opening Stretch / Recent Form", "panel_form"),
        ("prosp", "Top Prospects", "panel_prosp"),
        ("mile", "Milestones & Iconic Games", "panel_mile"),
    )

    @staticmethod
    def _load_panel_prefs():
        try:
            raw = QSettings("Puck Dynasty", "Hub").value(
                "hidden_panels", None)
            if raw is None:
                # Calm default: 5 panels, rest opt-in (Customize).
                return {"form", "prosp", "mile"}
            return {k for k in str(raw or "").split(",") if k}
        except Exception:
            return set()

    def _save_panel_prefs(self):
        try:
            QSettings("Puck Dynasty", "Hub").setValue(
                "hidden_panels",
                ",".join(sorted(self._panel_user_hidden)))
        except Exception:
            _log.debug("suppressed in _save_panel_prefs",
                       exc_info=True)

    def _open_customize_menu(self):
        menu = QMenu(self)
        for key, label, _attr in self._PANEL_DEFS:
            act = menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(key not in self._panel_user_hidden)
            act.toggled.connect(
                lambda on, k=key: self._toggle_panel(k, on))
        menu.exec(self.customize_btn.mapToGlobal(
            self.customize_btn.rect().bottomLeft()))

    def _toggle_panel(self, key, visible):
        if visible:
            self._panel_user_hidden.discard(key)
        else:
            self._panel_user_hidden.add(key)
        self._save_panel_prefs()
        self._relayout_panels()

    def _relayout_panels(self):
        """Re-grid visible panels 4-wide in priority order.

        Auto-hidden panels (merged SCHEDULE/MORALE/ICONIC widgets,
        empty Milestones/Prospects) and user-hidden panels drop
        out and the rest close ranks, so the hub fits one screen
        at 1600x1000 instead of carrying a third panel row of
        empty boxes."""
        grid = getattr(self, "_panels_grid", None)
        if grid is None:
            return
        # Freshly-filled panel rows are hidden widgets until the
        # LayoutRequest event lands, and layouts ignore hidden
        # widgets -- minimums measured head-only and rows were
        # squeezed to 33px.  Flush layout requests first.
        try:
            QCoreApplication.processEvents(
                QEventLoop.ExcludeUserInputEvents)
        except Exception:
            pass
        visible = []
        for key, _label, attr in self._PANEL_DEFS:
            panel = getattr(self, attr, None)
            if panel is None:
                continue
            show = (key not in self._panel_user_hidden
                    and not getattr(panel, "_hub_auto_hidden", False))
            panel.setVisible(show and self._has_career)
            if show:
                visible.append(panel)
        for panel in (self.panel_sched, self.panel_morale,
                      self.panel_iconic):
            panel.hide()
        # Detach everything, then re-place (QGridLayout keeps
        # stale row heights for removed widgets otherwise).
        while grid.count():
            grid.takeAt(0)
        for i, panel in enumerate(visible):
            # Last panel spans the empty cell(s) beside it (max 2)
            # instead of leaving a dead hole in the grid.
            span = 1
            if i == len(visible) - 1 and i % 4 in (2, 3):
                span = 2 if i % 4 == 2 else 1
            grid.addWidget(panel, i // 4, i % 4, 1, span)
        for pn in visible:
            try:
                # Freshly-filled labels report head-only minimums
                # until polished; force it so row minimums are
                # real on the first relayout, not the second.
                pn.ensurePolished()
                for child in pn.findChildren(QWidget):
                    child.ensurePolished()
                pn._body.invalidate()
                pn._body.activate()
                pn.layout().invalidate()
                pn.layout().activate()
            except Exception:
                pass
        for r in range(3):
            row = visible[r * 4:(r + 1) * 4]
            # Rows stretch to fill a tall hub (no dead gap above
            # the ticker when everything fits one screen).
            grid.setRowStretch(r, 1 if row else 0)
            grid.setRowMinimumHeight(
                r, max((pn.minimumSizeHint().height()
                        for pn in row), default=0))
        grid.invalidate()
        self.updateGeometry()

    def showEvent(self, event):
        super().showEvent(event)
        try:
            if not self._ticker_timer.isActive():
                self._ticker_timer.start(120)
        except Exception:
            _log.debug("suppressed in showEvent", exc_info=True)

    def hideEvent(self, event):
        super().hideEvent(event)
        try:
            self._ticker_timer.stop()
        except Exception:
            _log.debug("suppressed in hideEvent", exc_info=True)

    def _clear_panel(self, panel):
        clear_layout(panel._body)

    # ---------- interactions ----------
    def _automation_state_text(self):
        """Current automation state for the hub status note."""
        try:
            auto = getattr(self._main, "_season_flow_automation", None)
            if auto is None:
                return ""
            active = bool(getattr(auto, "automation_active", False))
            mode = getattr(auto, "mode", None)
            mode_name = getattr(mode, "name", "") or str(mode or "")
            if active:
                return "Auto-advance on \u2014 %s" % (
                    mode_name.replace("_", " ").title() or "simming days")
            return ""
        except Exception:
            return ""

    def _refresh_auto_note(self):
        try:
            # _fill_ticker calls this after _refresh_hero_state;
            # without the blocker check it erased the
            # "Auto-advance unavailable" explanation.
            n = getattr(self, "_blocker_count", 0)
            if n:
                self.auto_note.setStyleSheet(
                    "font-size: 12px; font-weight: 700;"
                    " color: %s; background: transparent;"
                    % getattr(self, "_hero_fg", "#ffffff"))
                self.auto_note.setText(
                    "Clear the blocker above to advance")
            else:
                self.auto_note.setText(self._automation_state_text())
        except Exception:
            _log.debug("suppressed in _refresh_auto_note", exc_info=True)

    def _on_auto_advance(self):
        game = getattr(self._main, "game", None)
        # Belt-and-braces: even if a stale button is somehow clicked,
        # never start auto-advance over live Continue blockers.
        try:
            _label, blockers = game.get_continue_state()
            if MainWindow._dedupe_blockers(blockers):
                self._refresh_hero_state(game)
                return
        except Exception:
            pass
        if game and hasattr(game, "toggle_auto_advance"):
            try:
                game.toggle_auto_advance()
            except Exception as e:
                print("[hub] auto-advance failed: %s" % e)
        else:
            # No hub-level toggle on the game object: open the season-flow
            # screen, which owns the real automation controls.
            try:
                self._main.show_screen("season_flow")
                return
            except Exception as e:
                print("[hub] auto-advance not available: %s" % e)
        self._refresh_auto_note()

    def _on_hub_exit(self):
        """Save and quit (mirrors web footer Exit button)."""
        try:
            self._main.save_game()
        except Exception as e:
            print("[hub] save before exit failed: %s" % e)
        try:
            QApplication.instance().quit()
        except Exception:
            _log.debug("suppressed in _on_hub_exit", exc_info=True)

    def _scroll_ticker(self):
        if not self._ticker_items:
            return
        text = "   \u2022   ".join(self._ticker_items)
        if len(text) < 2:
            return
        window = 140
        if len(text) <= window:  # fits: static, never scrolls clipped
            self.ticker.setText(text.upper()); return
        self._ticker_pos = (self._ticker_pos + 1) % len(text)
        doubled = text + "   \u2022   " + text
        start = self._ticker_pos % len(text)
        self.ticker.setText(doubled[start:start + window].upper())

    # ---------- data helpers ----------
    def set_tile(self, key, value, sub=""):
        # Back-compat shim: old tile keys map to strip cells
        if key in self._strip:
            self._strip[key]._val.setText(str(value))
            self._strip[key]._sub.setText(str(sub))

    def _game_val(self, obj, *names, default=None):
        for n in names:
            if isinstance(obj, dict):
                v = obj.get(n, None)
            else:
                v = getattr(obj, n, None)
            if v is not None:
                return v
        return default

    @staticmethod
    def _team_name_of(t):
        """Normalize a schedule team ref (Team object or plain string) to a name."""
        if t is None:
            return ""
        if isinstance(t, str):
            return t
        return getattr(t, "team_name", "") or ""

    def _sched_memo(self, g):
        """Per-refresh parsed schedule entry, or None outside a
        refresh.  Next-game/form/ticker each re-parsed every
        schedule entry (7k+ _sched_is_game calls per refresh in
        profiling); entries cannot change mid-refresh."""
        memo = getattr(self, "_refresh_memo", None)
        if memo is None:
            return None
        cache = memo.setdefault("sched", {})
        hit = cache.get(id(g))
        if hit is None:
            if isinstance(g, (tuple, list)):
                date = g[0] if len(g) >= 1 else None
                home = g[1] if len(g) > 1 else None
                away = g[2] if len(g) > 2 else None
                is_game = len(g) >= 3 and g[1] != 'NHL_EVENT'
            else:
                date = self._game_val(g, "date")
                home = self._game_val(g, "home_team", "home",
                                      default=None)
                away = self._game_val(g, "away_team", "away",
                                      default=None)
                is_game = (
                    self._game_val(g, "event_type") != 'NHL_EVENT'
                    and not self._game_val(g, "playoff")
                    and (self._game_val(g, "league", default="NHL")
                         or "NHL") == "NHL")
            hit = (date, self._team_name_of(home),
                   self._team_name_of(away), is_game)
            cache[id(g)] = hit
        return hit

    def _sched_date(self, g):
        hit = self._sched_memo(g)
        if hit is not None:
            return hit[0]
        if isinstance(g, (tuple, list)) and len(g) >= 1:
            return g[0]
        return self._game_val(g, "date")

    def _sched_teams(self, g):
        hit = self._sched_memo(g)
        if hit is not None:
            return hit[1], hit[2]
        if isinstance(g, (tuple, list)):
            home = g[1] if len(g) > 1 else None
            away = g[2] if len(g) > 2 else None
        else:
            home = self._game_val(g, "home_team", "home", default=None)
            away = self._game_val(g, "away_team", "away", default=None)
        return self._team_name_of(home), self._team_name_of(away)

    def _sched_is_game(self, g):
        """True if this schedule entry is a real game (not an event marker)."""
        hit = self._sched_memo(g)
        if hit is not None:
            return hit[3]
        if isinstance(g, (tuple, list)):
            return len(g) >= 3 and g[1] != 'NHL_EVENT'
        if self._game_val(g, "event_type") == 'NHL_EVENT':
            return False
        if self._game_val(g, "playoff"):
            return False
        if (self._game_val(g, "league", default="NHL") or "NHL") != "NHL":
            return False
        return True

    @staticmethod
    def _norm_date(d):
        """Normalize a date/datetime to a plain date for comparisons."""
        try:
            return d.date() if hasattr(d, "date") else d
        except Exception:
            return d

    def _results_index_for(self, results):
        """(date, home, away) -> first result, cached across
        refreshes and rebuilt when the ledger grows.  The join
        used to linear-scan every result for every schedule entry
        checked -- quadratic on a mature save, behind the loading
        overlay.  First-match wins, exactly as the scan did."""
        key = (id(results), len(results))
        if self._results_index_key == key \
                and self._results_index is not None:
            return self._results_index
        index = {}
        for r in results:
            try:
                if not isinstance(r, dict):
                    continue
                k = (self._norm_date(r.get("date")),
                     self._team_name_of(r.get("home_team")),
                     self._team_name_of(r.get("away_team")))
                index.setdefault(k, r)
            except Exception:
                continue
        self._results_index = index
        self._results_index_key = key
        return index

    def _match_result(self, g, game=None, gm=None):
        """Authoritative result record for a schedule entry.

        Canonical join: the sim engine never sets a 'played' flag (or
        scores) on raw league.schedule entries, so completion and scores
        come from joining gm.game_results by date + matchup -- the same
        join _game_played_state uses in native_ui/screens/schedule.py.
        Returns the result dict, or None when the game is unplayed.
        """
        try:
            results = (getattr(game, "game_results", None)
                       or getattr(gm, "game_results", None)) or []
            if not results:
                return None
            home, away = self._sched_teams(g)
            key = (self._norm_date(self._sched_date(g)), home, away)
            return self._results_index_for(results).get(key)
        except Exception:
            _log.debug("suppressed in _match_result", exc_info=True)
        return None

    def _sched_played(self, g, game=None, gm=None):
        """Check if a schedule entry is completed.

        Canonical check: join against the result record by date + matchup
        (_match_result). The raw entry's 'played' flag is never set by the
        sim engine, so reading the flag alone leaves completed games in
        "upcoming". Watched games count as complete too: watch.py marks
        the entry 'watched' and records its result in game_results.
        """
        if bool(self._game_val(g, "played", default=False)):
            return True
        if bool(self._game_val(g, "watched", default=False)):
            return True
        return self._match_result(g, game, gm) is not None

    def _sched_scores(self, g, game=None, gm=None):
        """Return (home_score, away_score, overtime, shootout).

        Canonical: join against the authoritative result record so
        day-simmed games appear in hub Results with the scores and OT
        metadata the engine recorded. Falls back to scores stamped on the
        entry itself (watched_home_score/watched_away_score from the watch
        screen; entry 'overtime'/'went_to_ot'/'shootout' flags) when no
        result record exists. (None, None, False, False) if unplayed.
        """
        def _to_int(v):
            try:
                return int(v)
            except Exception:
                return None
        r = self._match_result(g, game, gm)
        if r is not None:
            hs = _to_int(r.get("home_score"))
            aws = _to_int(r.get("away_score"))
            if hs is not None and aws is not None:
                return (hs, aws, bool(r.get("overtime")),
                        bool(r.get("shootout")))
        hs = _to_int(self._game_val(g, "home_score", "watched_home_score",
                                    default=None))
        aws = _to_int(self._game_val(g, "away_score", "watched_away_score",
                                     default=None))
        if hs is None or aws is None:
            return None, None, False, False
        ot = bool(self._game_val(g, "overtime", "went_to_ot", default=False))
        so = bool(self._game_val(g, "shootout", default=False))
        return hs, aws, ot, so

    def _pstat(self, p, field, default=0):
        """Authoritative season stat for a player.

        The sim writes season totals to p.stats (PlayerStats); the direct
        Player attributes (p.goals etc.) are legacy and never updated.
        Falls back to the direct attribute for non-Player objects.
        """
        st = getattr(p, "stats", None)
        if st is not None:
            v = getattr(st, field, None)
            if v is not None:
                return v
        return getattr(p, field, default)

    def _team_recent_results(self, gm, team, n=10):
        """Last-n W/L/OTL results for team, oldest first.

        Prefers team.recent_results; derives from gm.game_results when the
        attribute was never populated (root cause of the empty STREAK tile).
        """
        # game_results is the truth: team.recent_results mixes
        # preseason + last season (never cleared, capped 30), so the
        # hub streak disagreed with the standings/form record.
        tname = getattr(team, "team_name", "") or ""
        results = getattr(gm, "game_results", None) or [] if tname else []
        regular, preseason = [], []
        for r in results:
            if not isinstance(r, dict):
                continue
            h = self._team_name_of(r.get("home_team"))
            a = self._team_name_of(r.get("away_team"))
            if tname not in (h, a):
                continue
            w = self._team_name_of(r.get("winner"))
            if w == tname:
                res = "W"
            elif r.get("overtime") or r.get("shootout"):
                res = "OTL"
            else:
                res = "L"
            (preseason if r.get("preseason") else regular).append(res)
        # Preseason results must not pad a regular-season streak/last-10
        # (lane D save: 4 preseason + 8 regular); in preseason itself
        # they are the only form there is.
        derived = (regular or preseason)[-n:]
        if derived:
            return derived
        recent = getattr(team, "recent_results", None) or []
        return [str(r) for r in recent[-n:]]

    @staticmethod
    def _streak_str(recent):
        """'W8'/'L3'/'OTL2' from oldest-first W/L/OTL (OTL its own
        streak, matching the form cells -- was folded into L).
        The pill/form header used to show only the last result ("W")."""
        if not recent:
            return "—"
        def _cat(r):
            u = str(r).upper()
            return "W" if u.startswith("W") else \
                "OTL" if u.startswith("O") else "L"
        last = _cat(recent[-1])
        n = 0
        for r in reversed(recent):
            if _cat(r) == last:
                n += 1
            else:
                break
        return "%s%d" % (last, n)

    # ---------- refresh ----------
    def _continue_blockers_memo(self, game):
        """Deduped Continue blockers, computed once per refresh.

        get_continue_state() is the expensive call on a mature save
        (cap/LTIR/floor compliance scans); one hub refresh used to
        run it four times (hero, inbox badge, inbox tile, inbox
        panel), each behind the frozen loading overlay.  Within a
        refresh the state cannot change, so every consumer shares
        one snapshot -- more consistent, not just faster."""
        memo = self._refresh_memo
        if memo is not None and "blockers" in memo:
            return memo["blockers"]
        try:
            _label, blockers = game.get_continue_state()
            blockers = MainWindow._dedupe_blockers(blockers)
        except Exception:
            # None, not []: a failed blocker check must never read
            # as "no blockers / Ready to play" downstream.
            blockers = None
        if memo is not None:
            memo["blockers"] = blockers
        return blockers

    def _external_blockers_memo(self, game):
        memo = self._refresh_memo
        if memo is not None and "external" in memo:
            return memo["external"]
        try:
            from native_ui.screens.inbox import _is_mail_blocker
            ext = [b for b in
                   (self._continue_blockers_memo(game) or [])
                   if not _is_mail_blocker(b)]
        except Exception:
            ext = _external_blockers(game)
        if memo is not None:
            memo["external"] = ext
        return ext

    def _tier_counts_memo(self, game, gm, team=None):
        memo = self._refresh_memo
        if memo is not None and "tier_counts" in memo:
            return memo["tier_counts"]
        try:
            import workflow_inbox as _wi
            today = getattr(gm, "current_date", None) or \
                getattr(game, "current_date", None)
            counts = _wi.tier_counts(
                _inbox_messages(game, gm, team), today)
        except Exception:
            counts = {"blocker": 0, "decision": 0, "fyi": 0,
                      "unread": 0, "due_soon": 0}
        if memo is not None:
            memo["tier_counts"] = counts
        return counts

    def refresh(self, game=None):
        """Rebuild every hub widget from current game state.

        Orchestrator: resolves shared state once, then delegates to
        per-domain helpers (theming, header, strip cells, next game,
        inbox badge, panels, ticker).

        Loading truth: the full-screen overlay shows only on the
        first career paint, with the real stage name, yielding to
        the event loop between stages so it paints and updates
        instead of freezing for the whole refresh.  Repeat
        refreshes keep the current (true) hub on screen and update
        it in place -- no loading dwell over content that already
        exists.  Expensive shared state (Continue blockers, inbox
        tiers, schedule parsing) is computed once per refresh via
        the memo, however many panels consume it.
        """
        if getattr(self, "_refreshing", False):
            return  # re-entrant call from a stage's processEvents
        resolved = self._refresh_resolve_game(game)
        if resolved is None:
            self._hub_painted = False
            self._refresh_precareer()
            return
        game, gm, team = resolved
        self._has_career = True
        self._set_career_sections_visible(True)
        first_paint = not self._hub_painted
        self._refreshing = True
        self._refresh_memo = {"sched": {}}
        state = {}
        try:
            team_name = getattr(team, "team_name", "") or ""
            state["team_name"] = team_name

            def _standings():
                primary, deep, soft, wash, glow = \
                    self._team_colors(team_name)
                state.update(primary=primary, wash=wash)
                div_rows, my_row = self._refresh_standings_rows(
                    game, team)
                state.update(div_rows=div_rows, my_row=my_row)
                self._refresh_apply_theming(primary, deep, soft)

            def _header_strip():
                wins, losses, otl = self._refresh_header(
                    game, gm, team, team_name, state["my_row"])
                state.update(wins=wins, losses=losses, otl=otl)
                if wins + losses + otl == 0:
                    # Preseason strip: roster strength / cap /
                    # prospects instead of dashes and zeroes.
                    self._refresh_strip_preseason(
                        game, gm, team, team_name)
                else:
                    self._refresh_strip_record_points(
                        team, team_name, wins, losses, otl,
                        state["div_rows"], state["my_row"])
                    self._refresh_strip_offense_defense(
                        game, gm, team, wins, losses, otl)
                    self._refresh_strip_special_teams(
                        gm, team, gp=wins + losses + otl)

            def _next_inbox_tiles():
                self._refresh_next_game(game, gm, team_name)
                self._refresh_inbox_badge(game, gm)
                self._refresh_tile_subs(game, gm, team)

            def _panels():
                self._refresh_hub_panels(
                    game, gm, team, team_name, state["div_rows"],
                    state["primary"], state["wash"])
                self._relayout_panels()

            def _hero_tasks_ticker():
                blockers = self._refresh_hero_state(game)
                self._refresh_first_tasks(
                    game, team,
                    state["wins"] + state["losses"] + state["otl"],
                    blockers)
                self._fill_ticker(game, gm)

            def _fit():
                # Density/fit: panel row labels must wrap/squeeze
                # instead of forcing the hub wider than the
                # viewport (right-edge clipping at 1280).
                for _panel in (self.panel_next, self.panel_stand,
                               self.panel_lead, self.panel_form,
                               self.panel_sched, self.panel_inj,
                               self.panel_morale, self.panel_prosp,
                               self.panel_mile, self.panel_iconic,
                               self.panel_inbox):
                    for _lab in _panel.findChildren(QLabel):
                        # Discs/chips keep their fixed geometry --
                        # zeroing their minimum squeezed initials
                        # discs into vertical ovals at 1600px.
                        if _lab.objectName() in ("hub-disc",
                                                 "hub-chip"):
                            _lab.setWordWrap(False)
                            continue
                        # Standings cells must NOT wrap (Atlantic
                        # rows doubled in height, 8th was cut).
                        if _lab.objectName() == "hub-stand-cell":
                            _lab.setWordWrap(False)
                        else:
                            _lab.setWordWrap(True)
                        _lab.setMinimumWidth(0)
                # Hub content is taller than minimumSizeHint
                # reports: claim the layout's real height so the
                # scroll area scrolls instead of squeezing panels.
                self._relayout_panels()
                try:
                    self.layout().activate()
                    hint_h = self.layout().minimumSize().height()
                    if hint_h > 0:
                        self.setMinimumHeight(hint_h)
                except Exception:
                    _log.debug("suppressed in refresh min-height",
                               exc_info=True)

            stages = [
                ("standings", _standings),
                ("club strip", _header_strip),
                ("next game and inbox", _next_inbox_tiles),
                ("panels", _panels),
                ("continue state", _hero_tasks_ticker),
                ("layout", _fit),
            ]
            for stage_name, stage_fn in stages:
                if first_paint:
                    self._refresh_show_loading(stage_name)
                stage_fn()
            self._hub_painted = True
        except Exception as e:
            print("[hub] refresh failed: %s" % e)
            try:  # a half-painted hub must not keep promising Ready
                self.ready_pill.setText(
                    "\u25cf Status unknown \u2014 tap Continue")
                self.hero_title.setText("CONTINUE \u2014 CHECK NEEDED")
            except Exception:
                pass
        finally:
            self._refresh_memo = None
            self._refreshing = False
            try:
                self._loading.hide()
            except Exception:
                _log.debug("suppressed in refresh", exc_info=True)


    def _refresh_hero_state(self, game):
        """Hero must not promise 'Ready to play' when Continue will
        bounce off blockers (blind lane 2026-12-25): show the count
        and first blocker title; clicking still opens the blocker
        cards with their actions."""
        blockers = self._continue_blockers_memo(game)
        if blockers is None:
            # Check failed: never leave a stale "Ready to play".
            self._blocker_count = 1
            try:
                self.ready_pill.setText(
                    "\u25cf Status check failed \u2014 tap Continue")
                self.hero_title.setText("CONTINUE \u2014 CHECK NEEDED")
                self.auto_btn.setEnabled(False)
                self.auto_btn.hide()
                self.auto_note.setText(
                    "Auto-advance unavailable \u2014 status unknown")
            except Exception:
                _log.debug("suppressed hero fail-closed", exc_info=True)
            return [{"id": "status_check_failed",
                     "title": "Status check failed", "detail": ""}]
        self._blocker_count = len(blockers)
        try:
            if blockers:
                first = str((blockers[0] or {}).get("title") or "")
                if len(first) > 30:
                    first = first[:29].rstrip() + "\u2026"
                # Calm: detail lives in the blocker card above;
                # hero only counts it (no triple repetition).
                self.ready_pill.setText(
                    "\u25cf %d blocker%s" % (
                        len(blockers),
                        "s" if len(blockers) != 1 else ""))
                self.hero_title.setText("CONTINUE")
                # Auto-advance cannot advance past a blocker; offering
                # it live promised a sim that would bounce.  Hide the
                # button and say why in its place.
                self.auto_btn.setEnabled(False)
                self.auto_btn.hide()
                # White/bold: muted grey vanished on team-colour
                # gradients (gold hero in screenshot).
                self.auto_note.setStyleSheet(
                    "font-size: 12px; font-weight: 700;"
                    " color: %s; background: transparent;"
                    % getattr(self, "_hero_fg", "#ffffff"))
                self.auto_note.setText(
                    "Clear the blocker above to advance")
            else:
                self.ready_pill.setText("\u25cf Ready to play")
                self.hero_title.setText("CONTINUE SEASON")
                self.auto_btn.setEnabled(True)
                self.auto_btn.show()
                self._refresh_auto_note()
        except Exception:
            _log.debug("suppressed in _refresh_hero_state", exc_info=True)
        return blockers

    @staticmethod
    def _is_fantasy_pending(*objs):
        """True when any of game/gm (or their game_manager) says a
        fantasy draft is still pending.  Pre-draft the roster is
        empty or about to be redistributed, so lines/practice/
        strength tiles must not present it as a real squad."""
        for obj in objs:
            for cand in (obj, getattr(obj, "game_manager", None)):
                if cand is not None and getattr(
                        cand, "pending_fantasy_draft", False):
                    return True
        return False

    @staticmethod
    def _strength_bar(value):
        """Text colour bar for a strength OVR (65-95 scale).

        Returns (blocks, colour): 10 blocks, filled by value, tier
        colour so the strip reads at a glance without a chart."""
        frac = max(0.0, min(1.0, (float(value) - 65.0) / 30.0))
        filled = max(1, int(round(frac * 10))) if value else 0
        blocks = "\u2588" * filled + "\u2591" * (10 - filled)
        if value >= 84:
            colour = TOKENS["good"]
        elif value >= 79:
            colour = TOKENS["accent"]
        elif value >= 74:
            colour = TOKENS["warn2"]
        else:
            colour = TOKENS["danger"]
        return blocks, colour

    def _tile_click(self, screen):
        # Fantasy-pending: Lines/Practice have no squad to act on;
        # route to the draft that creates one instead of opening
        # empty screens that imply a roster exists.
        if (getattr(self, "_fantasy_pending", False)
                and screen in ("lines", "practice_center")):
            screen = "fantasy_draft"
        if self._has_career or screen in ("setup", "save", "settings"):
            self._main.show_screen(screen)
            return
        # No career yet: tiles would open empty screens. Route to the
        # one place that fixes that, and say why.
        try:
            self._main.statusBar().showMessage(
                "Start or load a career first — pick your club here.",
                5000)
        except Exception:
            _log.debug("suppressed in _tile_click", exc_info=True)
        self._main.show_screen("setup")

    def _set_career_sections_visible(self, visible):
        """Pre-career: hide the empty tiles/strip/panels/ticker sea;
        the hero (New Career / Load) is the whole launch screen."""
        self.new_career_btn.setVisible(not visible)
        self.load_btn.setVisible(not visible)
        self.auto_btn.setVisible(visible)
        for _k, tile in getattr(self, "_nav_tiles", {}).items():
            tile.setVisible(visible and _k in
                            ("roster", "inbox", "schedule", "stats"))
        for btn in getattr(self, "_shortcut_btns", {}).values():
            btn.setVisible(visible)
        if getattr(self, "_more_label", None) is not None:
            self._more_label.setVisible(visible)
        for cell in getattr(self, "_strip", {}).values():
            cell.setVisible(visible)
        for _key, _label, attr in self._PANEL_DEFS:
            getattr(self, attr).setVisible(visible)
        for panel in (self.panel_sched, self.panel_morale,
                      self.panel_iconic):
            panel.hide()
        self.ticker.setVisible(visible)
        if getattr(self, "_ticker_label", None) is not None:
            self._ticker_label.setVisible(visible)
        if not visible:
            self.first_tasks.hide()

    def _refresh_precareer(self):
        """Launch state with no career: hero = New Career / Load."""
        self._has_career = False
        self.setMinimumHeight(0)
        try:
            self._loading.hide()
        except Exception:
            _log.debug("suppressed in _refresh_precareer", exc_info=True)
        self.eyebrow.setText("FRANCHISE")
        self.team_label.setText("PUCK DYNASTY")
        self.record_label.setText("—")
        self.date_pill.setText("No career loaded")
        self.streak_pill.setText("Start or load a career")
        self.ready_pill.setText("\u25cf No career loaded")
        self.hero_title.setText("START YOUR CAREER")
        self.hero_next.setText(
            "Pick your club and GM profile, or load a saved career.")
        self.auto_note.setText("")
        primary, deep, soft, _wash, _glow = self._team_colors("")
        self._refresh_apply_theming(primary, deep, soft)
        self._set_career_sections_visible(False)

    def _refresh_first_tasks(self, game, team, gp, blockers):
        """Blockers + onboarding rows; hidden when nothing to do."""
        # Lane D: one row per decision, not per duplicate stop.
        blockers = MainWindow._dedupe_blockers(blockers)
        rows = []  # (text, button_label, screen_or_None_for_continue)
        screen_map = getattr(self._main, "_BLOCKER_SCREEN_MAP", {})
        for b in (blockers or [])[:4]:
            if not isinstance(b, dict):
                continue
            title = str(b.get("title") or "Needs attention").strip()
            detail = str(b.get("detail") or "").strip()
            text = title + (f" — {detail}" if detail else "")
            target = (screen_map.get(b.get("action_id"))
                      or screen_map.get(b.get("id")))
            # Destination-labelled button ("Open Captains" /
            # "Choose Captains"), never a bare "Open"/"Review" --
            # captaincy/coach-meeting blockers carry an action tuple,
            # not action_label, so they used to render just "Open".
            try:
                from native_ui.screens.inbox import _blocker_destination
                dest_screen, label = _blocker_destination(b)
                target = target or dest_screen
            except Exception:
                label = str(b.get("action_label") or "Open")
            rows.append((text, label, target))
        # Lines completeness (native slot keys only; merged dict also
        # carries sim keys for the same players).
        try:
            lineup = getattr(team, "lineup", None) or {}
            # Distinct dressed players (native+sim keys duplicate the
            # same players; PP/PK reuse ES players).
            filled = len({id(v) for v in lineup.values() if v is not None})
        except Exception:
            filled = 0
        _pending = self._is_fantasy_pending(game, team)
        if filled < 18 and not _pending:
            rows.append((
                "Set your lines — Auto Best dresses your best "
                "lineup in one click, then Save Lines.",
                "Open Lines", "lines"))
        if gp == 0 and not _pending:
            # Lane J: career auto-saves at creation + on close, so the
            # old "save so this start is never lost" task is obsolete.
            if not blockers:
                rows.append((
                    "Play your first game — Continue advances to "
                    "opening night.",
                    "Continue", None))
        clear_layout(self._first_tasks_rows)
        if not rows:
            self.first_tasks.hide()
            return
        if blockers:
            # Rows can exceed blockers (e.g. the set-your-lines task);
            # the header must account for every bullet below it
            # (Item 10 footage: "2 blockers" over 3 bullets).
            extra = max(0, len(rows) - len(blockers))
            self.first_tasks_head.setText(
                "\u26a0 ACTION NEEDED \u2014 %d blocker%s before "
                "Continue can advance%s" % (
                    len(blockers), "s" if len(blockers) != 1 else "",
                    f" \u00b7 {extra} more task"
                    f"{'s' if extra != 1 else ''} below" if extra else ""))
        else:
            self.first_tasks_head.setText(
                "FIRST TASKS \u2014 START HERE" if gp == 0
                else "NEEDS ATTENTION")
        for text, label, target in rows[:5]:
            row = QHBoxLayout()
            row.setSpacing(10)
            lab = QLabel("\u2022  " + text)
            lab.setObjectName("hub-task-label")
            lab.setWordWrap(True)
            lab.setMinimumWidth(0)
            row.addWidget(lab, 1)
            btn = QPushButton(label)
            btn.setObjectName("hub-task-btn")
            btn.setCursor(Qt.PointingHandCursor)
            if target:
                btn.clicked.connect(
                    lambda _c=False, t=target: self._main.show_screen(t))
            else:
                btn.clicked.connect(
                    lambda _c=False: self._main.on_continue())
            row.addWidget(btn)
            self._first_tasks_rows.addLayout(row)
        self.first_tasks.show()

    def _refresh_resolve_game(self, game):
        """Resolve (game, gm, team). Returns None when nothing to show."""
        if game is None:
            game = getattr(self._main, "game", None)
        if game is None:
            return None
        gm = getattr(game, "game_manager", None) or game
        team = getattr(gm, "user_team", None) or getattr(game, "user_team", None)
        if not team:
            return None
        return game, gm, team

    def _refresh_show_loading(self, stage=""):
        """First-paint loading overlay with the real stage name.

        Shown only before the hub has ever painted; the event-loop
        yield between stages lets the label actually paint/update
        (a single processEvents at the start froze it for the
        whole refresh).  No percentage: stages are named, never
        quantified with a made-up fraction."""
        try:
            self._loading.setText(
                "\u27f3 LOADING FRANCHISE\u2026"
                + ((" " + stage) if stage else ""))
            self._loading.resize(self.size())
            self._loading.move(0, 0)
            self._loading.show()
            self._loading.raise_()
            QApplication.processEvents()
        except Exception:
            _log.debug("suppressed in _refresh_show_loading", exc_info=True)

    def _refresh_standings_rows(self, game, team):
        """Canonical (div_rows, my_row) for the hub from the engine's
        league.standings table (Points = 2*W + 1*OTL), built and sorted
        exactly like the standings screen (_rich_team_rows +
        _apply_standings_sort). Team attributes are only a fallback:
        Team.update_record tracks OT losses in `ot_losses` (there is
        no Team.otl), so the old `wins*2 + otl` math silently dropped
        every OTL point from the hub record/rank/points.
        """
        team_name = getattr(team, "team_name", "") or ""
        div_rows = []
        my_row = None
        try:
            from native_ui.screens.standings import (
                _apply_standings_sort, _rich_team_rows)
            _all_rows, _ = _rich_team_rows(game)
            my_row = next((r for r in _all_rows
                           if r["name"] == team_name), None)
            _division = getattr(team, "division", "") or ""
            div_rows = _apply_standings_sort(
                [r for r in _all_rows
                 if _division and r["division"] == _division],
                "Points")
        except Exception:
            div_rows = []
        return div_rows, my_row

    def _refresh_apply_theming(self, primary, deep, soft):
        """Apply team colors to eyebrow, hero, nav tiles, and strip."""
        # ---- team theming ----
        self.eyebrow.setStyleSheet(
            "font-size: 12px; font-weight: 800; letter-spacing: 3px; "
            "color: %s;" % primary)
        # Caleb 2026-12-29: solid club colour behind the hero
        # text box looks awful. Neutral panel, club colour as
        # border/accent only; text stays white.
        fg = "#ffffff"
        self._hero_fg = fg
        self.hero.setStyleSheet(
            "#hub-hero { background: %s; border: 1px solid %s;"
            " border-left: 4px solid %s; border-radius: 12px; }"
            % (TOKENS["panel_alt"], TOKENS["border"], primary))
        self.hero_title.setStyleSheet(
            "font-size: 23px; font-weight: 900; color: %s;"
            " letter-spacing: 1px; background: transparent;" % fg)
        self.hero_next.setStyleSheet(
            "font-size: 14px; font-weight: 700; color: %s;"
            " background: transparent;" % fg)
        self.ready_pill.setStyleSheet(
            "background: %s; color: %s; border: 1px solid %s;"
            " border-radius: 14px; padding: 5px 12px;"
            " font-size: 12px; font-weight: 700;"
            % ("rgba(255,255,255,0.08)", fg, primary))
        self.hero_arrow.setStyleSheet(
            "background: %s; color: %s; border-radius: 22px;"
            " min-width: 44px; min-height: 44px;"
            " max-width: 44px; max-height: 44px;"
            " font-size: 22px; font-weight: 800;"
            % (primary, self._contrast_text(primary)))
        for btn in (self.auto_btn, self.load_btn):
            btn.setStyleSheet(
                "background: transparent; color: %s;"
                " border: 1px solid %s; border-radius: 8px;"
                " padding: 6px 14px; font-size: 13px;"
                " font-weight: 700;" % (fg, primary))
        self.new_career_btn.setStyleSheet(
            "background: %s; color: %s; border: none;"
            " border-radius: 8px; padding: 8px 22px;"
            " font-size: 15px; font-weight: 800;" % (fg, primary))
        if not getattr(self, "_blocker_count", 0):
            self.auto_note.setStyleSheet(
                "font-size: 12px; font-weight: 600; color: %s;"
                " background: transparent;" % fg)
        for _key, tile in self._nav_tiles.items():
            tile.setStyleSheet(
                f"#hub-nav-tile {{ background: {TOKENS["panel"]};"
                " border: 1px solid rgba(255,255,255,0.09);"
                " border-top: 3px solid %s;"
                " border-radius: 10px; }" % soft)
        for _key, cell in self._strip.items():
            cell.setStyleSheet(
                f"#hub-strip-cell {{ background: {TOKENS["panel_alt"]};"
                " border: 1px solid rgba(255,255,255,0.07);"
                " border-top: 2px solid %s;"
                " border-radius: 6px; padding: 2px 8px; }" % soft)

    def _refresh_header(self, game, gm, team, team_name, my_row):
        """Header: team name, record, season eyebrow, date and streak
        pills. Returns (wins, losses, otl) for the strip helpers.
        """
        # ---- header ----
        self.team_label.setText(team_name.upper())
        if my_row is not None:
            # Canonical record from the engine's standings table.
            wins, losses, otl = my_row["w"], my_row["l"], my_row["otl"]
        else:
            wins = getattr(team, "wins", 0) or 0
            losses = getattr(team, "losses", 0) or 0
            otl = getattr(team, "otl", 0) or getattr(team, "ties", 0) or 0
        self.record_label.setText("%d-%d-%d" % (wins, losses, otl))
        self._phase_pill = ""

        try:
            date = getattr(game, "current_date", None) or getattr(gm, "current_date", None)
            datestr = str(date) if date else ""
            m = re.search(r"(19|20)\d{2}", datestr)
            if m:
                y = int(m.group(0))
                self.eyebrow.setText(
                    "FRANCHISE \u00b7 %d-%s SEASON" % (y, str(y + 1)[2:]))
            if date:
                try:
                    self.date_pill.setText(
                        "\u25f7 " + date.strftime("%B %d, %Y"))
                except Exception:
                    self.date_pill.setText("\u25f7 " + datestr)
                # Sep 15-22 gap explained: camp runs Sep 15 until
                # the preseason opener Sep 22 (engine schedule:
                # exhibitions Sep 22-Oct 5, opener Oct 8).
                if wins + losses + otl == 0 and hasattr(date, "month"):
                    if date.month == 9 and date.day < 22:
                        self.record_label.setText("TRAINING CAMP")
                        self._phase_pill = (
                            "Training camp \u2014 preseason "
                            "opener Sep 22")
                    elif (date.month == 9
                          or (date.month == 10 and date.day < 8)):
                        self.record_label.setText("PRESEASON")
                        self._phase_pill = (
                            "Preseason \u2014 regular season "
                            "opens Oct 8")
        except Exception:
            _log.debug("suppressed in _refresh_header", exc_info=True)

        try:
            recent = self._team_recent_results(gm, team, 82)
            if recent and not getattr(self, "_phase_pill", ""):
                self.streak_pill.setText(
                    "\u25b2 " + self._streak_str(recent))
            elif getattr(self, "_phase_pill", ""):
                self.streak_pill.setText(self._phase_pill)
            else:
                self.streak_pill.setText("\u25b2 \u2014")
        except Exception:
            _log.debug("suppressed in _refresh_header", exc_info=True)
        return wins, losses, otl

    def _refresh_strip_record_points(self, team, team_name, wins, losses,
                                     otl, div_rows, my_row):
        """Strip cells: record and points/division rank."""
        # ---- strip ----
        # Cells are reused across strip modes: clear any preseason
        # strength-bar colour / fantasy-pending click routing.
        self._fantasy_pending = False
        for _cell in self._strip.values():
            _cell.setCursor(Qt.ArrowCursor)
            _cell.setToolTip("")
            _cell.mousePressEvent = left_click(lambda: None)
            _cell._sub.setStyleSheet(
                "color: %s; background: transparent;"
                % TOKENS["faint"])
        gp = wins + losses + otl
        self._strip["record"]._lab.setText("RECORD")
        self._strip["points"]._lab.setText("POINTS")
        self._strip["record"]._val.setText("%d-%d-%d" % (wins, losses, otl))
        self._strip["record"]._sub.setText("%d GP" % gp)

        division = getattr(team, "division", "") or ""
        try:
            # Canonical division rank: div_rows are built and sorted by
            # the standings screen's own machinery (points desc, wins
            # desc, name asc). Points come straight from the engine's
            # standings table (2*W + 1*OTL) -- no local formula.
            rank = next((i + 1 for i, r in enumerate(div_rows)
                         if r["name"] == team_name), None)
            pts = my_row["pts"] if my_row is not None else wins * 2 + otl
            self._strip["points"]._val.setText(str(pts))
            if gp == 0:
                # 0 GP: everybody is tied at 0 — "1st in division"
                # is noise, not a rank.
                self._strip["points"]._sub.setText(
                    (division + " — season not started") if division
                    else "Season not started")
            elif rank:
                suffix = {1: "st", 2: "nd", 3: "rd"}.get(rank, "th")
                self._strip["points"]._sub.setText(
                    "%d%s in division" % (rank, suffix))
            else:
                self._strip["points"]._sub.setText(division or "")
        except Exception:
            _log.debug("suppressed in _refresh_strip_record_points", exc_info=True)

    def _refresh_strip_offense_defense(self, game, gm, team, wins, losses, otl):
        """Strip cells: goals for/against per game + league ranks."""
        self._strip["gf"]._lab.setText("GOALS / GM")
        self._strip["ga"]._lab.setText("AGAINST / GM")
        gp = wins + losses + otl
        try:
            gf = getattr(team, "goals_for", 0) or 0
            ga = getattr(team, "goals_against", 0) or 0
            if gp > 0:
                self._strip["gf"]._val.setText("%.1f" % (gf / gp))
                self._strip["ga"]._val.setText("%.1f" % (ga / gp))
            else:
                self._strip["gf"]._val.setText("\u2014")
                self._strip["ga"]._val.setText("\u2014")
                self._strip["gf"]._sub.setText("Offense \u00b7 no games yet")
                self._strip["ga"]._sub.setText("Defense \u00b7 no games yet")
                return
            # league ranks under offense/defense (mirrors web sublabels)
            try:
                _lg = getattr(game, "league", None) or getattr(gm, "league", None)
                _teams = list(getattr(_lg, "teams", []) or []) if _lg else []
                # NHL only: league.teams also holds the 32 AHL shells,
                # which ranked the user club against farm teams.
                try:
                    from native_ui.screens.standings import _is_nhl_team
                    _teams = [t for t in _teams if _is_nhl_team(
                        t, getattr(t, "team_name", "") or "")]
                except Exception:
                    _log.debug("suppressed in _refresh_strip_offense_defense", exc_info=True)

                def _rank_suffix(n):
                    if 10 <= n % 100 <= 20:
                        return "th"
                    return {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")

                if _teams:
                    # Rank by per-game rates (not raw totals) so teams
                    # with different games played are comparable.
                    def _gf_pg(t):
                        gp = getattr(t, "games_played", 0) or 0
                        gf = getattr(t, "goals_for", 0) or 0
                        return (gf / gp) if gp > 0 else 0.0

                    def _ga_pg(t):
                        gp = getattr(t, "games_played", 0) or 0
                        ga = getattr(t, "goals_against", 0) or 0
                        return (ga / gp) if gp > 0 else float("inf")

                    _by_off = sorted(_teams, key=_gf_pg, reverse=True)
                    _orank = next(
                        (i + 1 for i, t in enumerate(_by_off) if t is team),
                        None)
                    _by_def = sorted(_teams, key=_ga_pg)
                    _drank = next(
                        (i + 1 for i, t in enumerate(_by_def) if t is team),
                        None)
                    self._strip["gf"]._sub.setText(
                        "Offense: %d%s" % (_orank, _rank_suffix(_orank))
                        if _orank else "Offense")
                    self._strip["ga"]._sub.setText(
                        "Defense: %d%s" % (_drank, _rank_suffix(_drank))
                        if _drank else "Defense")
                else:
                    self._strip["gf"]._sub.setText("Offense")
                    self._strip["ga"]._sub.setText("Defense")
            except Exception:
                self._strip["gf"]._sub.setText("Offense")
                self._strip["ga"]._sub.setText("Defense")
        except Exception:
            _log.debug("suppressed in _refresh_strip_offense_defense", exc_info=True)

    def _refresh_strip_special_teams(self, gm, team, gp=None):
        """Strip cells: PP/PK percentages, last-10 streak, cap space."""
        self._strip["pp"]._lab.setText("POWER PLAY")
        self._strip["pk"]._lab.setText("PENALTY KILL")
        self._strip["streak"]._lab.setText("STREAK")
        self._strip["cap"]._lab.setText("CAP SPACE")
        try:
            _st = _special_teams_detail(gm, team)
            pp, pk = _st["pp_pct"], _st["pk_pct"]
            if gp == 0:
                pp = pk = None
            self._strip["pp"]._val.setText(
                ("%.1f%%" % pp) if pp is not None else "\u2014")
            self._strip["pk"]._val.setText(
                ("%.1f%%" % pk) if pk is not None else "\u2014")
            self._strip["pp"]._sub.setText(
                ("Drawn (Quick)" if _st["provenance"] == "drawn_raw"
                 else "Conversion (sequences)"
                 if _st["provenance"] == "sequences" else "Conversion")
                if gp != 0 else "No games yet")
            self._strip["pk"]._sub.setText(
                "Kill rate" if gp != 0 else "No games yet")
        except Exception:
            _log.debug("suppressed in _refresh_strip_special_teams", exc_info=True)

        try:
            recent = self._team_recent_results(gm, team, 10)
            if recent:
                last10 = recent[-10:]
                w = sum(1 for r in last10 if str(r).upper().startswith("W"))
                l = sum(1 for r in last10 if str(r).upper().startswith("L"))
                o = len(last10) - w - l
                self._strip["streak"]._val.setText(
                    ("%d-%d-%d" % (w, l, o)) if o else ("%d-%d" % (w, l)))
            else:
                self._strip["streak"]._val.setText("\u2014")
            self._strip["streak"]._sub.setText("Last 10")
        except Exception:
            _log.debug("suppressed in _refresh_strip_special_teams", exc_info=True)

        try:
            from salary_cap_system import cap_breakdown
            bd = cap_breakdown(team)
            space = bd.get("space", 0)
            self._strip["cap"]._val.setText("$%.2fM" % (space / 1e6))
            self._strip["cap"]._sub.setText("Salary cap")
        except Exception:
            _log.debug("suppressed in _refresh_strip_special_teams", exc_info=True)

    def _refresh_strip_preseason(self, game, gm, team, team_name):
        """0 GP strip: roster strength, unit ratings, prospects,
        young core, preseason opener and cap -- real numbers a GM
        acts on in camp, not eight dashes.

        Fantasy-pending: the roster is empty / about to be
        redistributed, so every roster-derived cell (strength,
        units, prospects, young core, cap) shows the truthful
        pending state and routes to the fantasy draft; only the
        next-game cell (schedule truth) stays live."""
        from native_ui.screens.base import _ovr
        pending = self._is_fantasy_pending(game, gm)
        self._fantasy_pending = pending
        roster = list(getattr(team, "roster", None) or [])

        def avg_top(players, n):
            vals = sorted((_ovr(p) for p in players), reverse=True)[:n]
            return (sum(vals) / len(vals)) if vals else 0.0

        def set_cell(key, label, val, sub, bar_value=None,
                     tooltip=""):
            cell = self._strip[key]
            cell._lab.setText(label)
            cell._val.setText(val)
            if bar_value:
                blocks, colour = self._strength_bar(bar_value)
                cell._sub.setText(blocks + " " + sub)
                cell._sub.setStyleSheet(
                    "color: %s; background: transparent;" % colour)
            else:
                cell._sub.setText(sub)
                cell._sub.setStyleSheet(
                    "color: %s; background: transparent;"
                    % TOKENS["faint"])
            gated = pending and key != "streak"
            cell.setCursor(Qt.PointingHandCursor if gated
                           else Qt.ArrowCursor)
            cell.setToolTip(
                "Fantasy draft pending \u2014 roster not drafted "
                "yet. Open the fantasy draft." if gated else tooltip)
            cell.mousePressEvent = left_click(
                (lambda: self._tile_click("fantasy_draft"))
                if gated else (lambda: None))

        fwd = [p for p in roster if self._pos_group(p) == "F"]
        dfn = [p for p in roster if self._pos_group(p) == "D"]
        gol = [p for p in roster if self._pos_group(p) == "G"]
        best = max(roster, key=_ovr, default=None)
        _pend = "Fantasy draft pending"
        _not_yet = "Roster not drafted yet"
        _str = avg_top(roster, 20) if roster else 0.0
        _fwd = avg_top(fwd, 12) if fwd else 0.0
        _dfn = avg_top(dfn, 6) if dfn else 0.0
        _gol = _ovr(max(gol, key=_ovr)) if gol else 0
        set_cell("record", "ROSTER STRENGTH",
                 "\u2014" if pending else
                 ("%.1f" % _str if roster else "\u2014"),
                 _pend if pending else (
                     "best %s %d" % (
                         (getattr(best, "full_name", "") or "")
                         .split()[-1], _ovr(best)) if best
                     else "Top-20 avg OVR"),
                 bar_value=None if pending else (_str or None),
                 tooltip="Top-20 avg OVR")
        set_cell("points", "FORWARDS",
                 "\u2014" if pending else
                 ("%.1f" % _fwd if fwd else "\u2014"),
                 _not_yet if pending else "%d rostered" % len(fwd),
                 bar_value=None if pending else (_fwd or None),
                 tooltip="Top-12 avg OVR")
        set_cell("gf", "DEFENSE",
                 "\u2014" if pending else
                 ("%.1f" % _dfn if dfn else "\u2014"),
                 _pend if pending else "%d rostered" % len(dfn),
                 bar_value=None if pending else (_dfn or None),
                 tooltip="Top-6 avg OVR")
        set_cell("ga", "GOALTENDING",
                 "\u2014" if pending else
                 (str(_gol) if gol else "\u2014"),
                 _not_yet if pending else "%d rostered" % len(gol),
                 bar_value=None if pending else (_gol or None),
                 tooltip="Starter OVR")
        pool = (list(getattr(team, "prospects", None) or [])
                + list(getattr(team, "ahl_roster", None) or []))
        top_prosp = ""
        if pool:
            try:
                from grade_ladder import grade_rank
                tp = max(pool, key=lambda p: (
                    grade_rank(getattr(p, "potential_grade", "")),
                    _ovr(p)))
                top_prosp = "Top: %s %s" % (
                    (getattr(tp, "full_name", "") or "").split()[-1],
                    getattr(tp, "potential_grade", "") or "")
            except Exception:
                top_prosp = ""
        set_cell("pp", "PROSPECTS",
                 "\u2014" if pending else str(len(pool)),
                 _pend if pending else (top_prosp or "In the system"))
        young = [p for p in roster
                 if (getattr(p, "age", 99) or 99) <= 24]
        set_cell("pk", "YOUNG CORE",
                 "\u2014" if pending else str(len(young)),
                 _not_yet if pending else (
                     "Age 24 & under" + (
                         " \u00b7 " + ", ".join(
                             (getattr(p, "full_name", "") or "")
                             .split()[-1]
                             for p in sorted(young, key=_ovr,
                                             reverse=True)[:2])
                         if young else "")))
        # Preseason opener: actual next exhibition if scheduled.
        opener_val, opener_sub = "Sep 22", "Preseason opener"
        try:
            league = (getattr(game, "league", None)
                      or getattr(gm, "league", None))
            today = (getattr(game, "current_date", None)
                     or getattr(gm, "current_date", None))
            upcoming = []
            for g in (getattr(league, "schedule", None) or []):
                if not self._sched_is_game(g):
                    continue
                home, away = self._sched_teams(g)
                if team_name not in (home, away):
                    continue
                gd = self._sched_date(g)
                if gd is None or (today is not None and gd < today):
                    continue
                if self._sched_played(g, game, gm):
                    continue
                upcoming.append((gd, home, away, g))
            upcoming.sort(key=lambda r: r[0])
            if upcoming:
                gd, home, away, g = upcoming[0]
                opp = away if home == team_name else home
                opener_val = gd.strftime("%b %d")
                opener_sub = "%s %s \u00b7 %s" % (
                    "vs" if home == team_name else "at",
                    _team_abbr(opp),
                    "preseason" if self._entry_is_preseason(g, gd)
                    else "season opener")
        except Exception:
            _log.debug("suppressed in strip preseason opener",
                       exc_info=True)
        set_cell("streak", "NEXT GAME", opener_val, opener_sub)
        if pending:
            set_cell("cap", "CAP SPACE", "\u2014", _pend)
        else:
            try:
                from salary_cap_system import cap_breakdown
                space = cap_breakdown(team).get("space", 0)
                set_cell("cap", "CAP SPACE",
                         "$%.2fM" % (space / 1e6), "Salary cap")
            except Exception:
                set_cell("cap", "CAP SPACE", "\u2014", "Salary cap")

    @staticmethod
    def _entry_is_preseason(g, gd=None):
        if isinstance(g, dict) and "preseason" in g:
            return bool(g.get("preseason"))
        return bool(gd is not None and getattr(gd, "month", None) == 9)

    def _refresh_next_game(self, game, gm, team_name):
        """Hero 'next game' line and the next-game side panel."""
        # ---- next game (date-driven) ----
        # A game dated today is "next" only if it hasn't been played yet;
        # the engine sims games when their date == current_date.
        next_txt = "Next: \u2014"
        next_game = None
        today = None
        try:
            league = getattr(game, "league", None) or getattr(gm, "league", None)
            sched = getattr(league, "schedule", None) or []
            today = getattr(game, "current_date", None) or getattr(gm, "current_date", None)
            upcoming = []
            for g in sched:
                try:
                    if not self._sched_is_game(g):
                        continue
                    gd = self._sched_date(g)
                    if gd is None:
                        continue
                    if today is not None and gd < today:
                        continue
                    if (today is not None and gd == today
                            and self._sched_played(g, game, gm)):
                        continue
                    home, away = self._sched_teams(g)
                    if team_name and team_name in (home, away):
                        upcoming.append((gd, g))
                except Exception:
                    continue
            upcoming.sort(key=lambda x: x[0])
            if upcoming:
                next_game = upcoming[0][1]
                home, away = self._sched_teams(next_game)
                if home == team_name:
                    next_txt = "Next: %s at %s" % (away, team_name)
                else:
                    next_txt = "Next: %s at %s" % (team_name, home)
                gd = upcoming[0][0]
                try:
                    next_txt += " \u00b7 " + gd.strftime("%a %b %d")
                except Exception:
                    pass
                if self._entry_is_preseason(next_game, gd):
                    next_txt += " (preseason)"
                    if (today is not None and gd > today
                            and getattr(today, "month", None) == 9
                            and today.day < 22):
                        next_txt = ("Training camp \u2014 " + next_txt)
        except Exception:
            _log.debug("suppressed in _refresh_next_game", exc_info=True)
        self.hero_next.setText(next_txt)
        if next_game is not None:
            self._fill_next_panel(next_game, team_name, today=today)
        else:
            self._clear_panel(self.panel_next)
            self.panel_next._body.addWidget(self._hub_empty_label(
                "No fixture on the calendar yet."))
            self.panel_next._body.addWidget(self._hub_empty_label(
                "Clear any blockers above, then Continue — the "
                "schedule fills in as the season approaches. "
                "Click NEXT GAME to open the schedule."))

    def _refresh_inbox_badge(self, game, gm):
        """Inbox tile badge: blockers shout, unread whispers (Item 7).

        A due decision that stops Continue shows as '⛔ N'; otherwise
        the badge is the plain unread count. FYI volume never looks
        like a blocker."""
        try:
            unread = _inbox_unread_count(game, gm)
            blockers = self._tier_counts_memo(game, gm)["blocker"]
            # + non-mail blockers (captains/coach meeting): the hub
            # ACTION NEEDED card counts them, so the badge must too.
            blockers += len(self._external_blockers_memo(game))
            # Plain red number (lane B): the badge itself is red,
            # so "! 2" / "INBOX (!2)" shouted twice.  Blockers
            # outrank unread; the tooltip carries the distinction.
            count = blockers if blockers > 0 else unread
            if count > 0:
                self.inbox_badge.setText(str(count))
                self.inbox_badge.setStyleSheet(
                    "background: %s; color: #ffffff;"
                    " border-radius: 13px; min-width: 26px;"
                    " min-height: 26px; max-height: 26px;"
                    " padding: 0 6px; font-size: 13px;"
                    " font-weight: 800;" % TOKENS["danger"])
                self.inbox_badge.setToolTip(
                    f"{blockers} blocker(s) stop Continue \u2014 "
                    f"open the inbox to clear them "
                    f"({unread} unread mail)" if blockers
                    else f"{unread} unread (no blockers)")
                self.inbox_badge.show()
            else:
                self.inbox_badge.hide()
            # Topbar INBOX carries the same plain count, red when
            # anything waits, visible off-hub.
            try:
                btn = self._main.topbar.inbox_btn
                btn.setText(f"INBOX {count}" if count else "INBOX")
                btn.setStyleSheet(
                    "color: %s; font-weight: 800;"
                    % TOKENS["danger"] if count else "")
            except Exception:
                pass
        except Exception:
            _log.debug("suppressed in _refresh_inbox_badge", exc_info=True)

    def _refresh_tile_subs(self, game, gm, team):
        """Live info under primary tile labels (density pass)."""
        # Stored for _tile_click routing (lines/practice -> draft).
        pending = self._is_fantasy_pending(game, gm)
        self._fantasy_pending = pending
        try:
            if pending:
                # Pre-draft roster/cap are about to be redistributed;
                # showing 24 players / $9.70M was misleading.
                self._nav_tiles["roster"]._sub.setText(
                    "Fantasy draft pending \u2014 roster redistributes")
                self._strip["cap"]._val.setText("\u2014")
                self._strip["cap"]._sub.setText("Fantasy draft pending")
            else:
                roster = list(getattr(team, "roster", None) or [])
                cap_txt = self._strip["cap"]._val.text()
                self._nav_tiles["roster"]._sub.setText(
                    "%d players \u00b7 %s cap space" % (len(roster), cap_txt))
        except Exception:
            _log.debug("suppressed in _refresh_tile_subs", exc_info=True)
        try:
            unread = _inbox_unread_count(game, gm, team)
            # Non-mail blockers first: tile must never say "All
            # caught up" over captains/coach-meeting blockers.
            ext = self._external_blockers_memo(game)
            _sub = "%d unread" % unread if unread else "All caught up"
            try:
                _tc = self._tier_counts_memo(game, gm, team)
                total_blockers = _tc["blocker"] + len(ext)
                if total_blockers:
                    names = ", ".join(
                        str(b.get("title") or "").strip()
                        for b in ext[:2] if b.get("title"))
                    _sub = (f"{total_blockers} blocker"
                            f"{'s' if total_blockers != 1 else ''} · "
                            f"stops Continue"
                            + (f" · {unread} unread" if unread else ""))
                    self._nav_tiles["inbox"].setToolTip(
                        "Open Inbox" + (f" — {names}" if names else ""))
                elif _tc["decision"]:
                    _sub = (f"{_tc['decision']} decision(s) pending"
                            + (f" · {unread} unread" if unread else ""))
            except Exception:
                if ext:
                    _sub = (f"{len(ext)} blocker"
                            f"{'s' if len(ext) != 1 else ''} · stops "
                            f"Continue"
                            + (f" · {unread} unread" if unread else ""))
            self._nav_tiles["inbox"]._sub.setText(_sub)
        except Exception:
            _log.debug("suppressed in _refresh_tile_subs", exc_info=True)
        try:
            self._nav_tiles["schedule"]._sub.setText(
                self.hero_next.text()
                .replace("Training camp \u2014 ", "")
                .replace("Next: ", "Next \u00b7 ", 1))
        except Exception:
            _log.debug("suppressed in _refresh_tile_subs", exc_info=True)
        try:
            gf = getattr(team, "goals_for", 0) or 0
            ga = getattr(team, "goals_against", 0) or 0
            self._nav_tiles["stats"]._sub.setText(
                "%d GF \u00b7 %d GA" % (gf, ga) if (gf or ga)
                else "Preseason \u2014 stats open Oct 8")
        except Exception:
            _log.debug("suppressed in _refresh_tile_subs", exc_info=True)
        # Secondary tiles: live subs where the data is already here,
        # so no tile is a label over static filler.
        try:
            lineup = getattr(team, "lineup", None) or {}
            dressed = len({id(v) for v in lineup.values()
                           if v is not None})
            # Fantasy-pending: no squad exists yet, so "N dressed"
            # / "set your lines" / "full squad available" all lie.
            # Truthful pending state; clicks route to the draft
            # (see _tile_click).
            _pend_sub = ("Fantasy draft pending \u2014 roster "
                         "not drafted yet")
            _pend_tip = (_pend_sub + ". Open the fantasy draft.")
            self._nav_tiles["lines"]._sub.setText(
                _pend_sub if pending else (
                    "%d dressed · line combinations" % dressed
                    if dressed
                    else "Line combinations — set your lines"))
            self._nav_tiles["lines"].setToolTip(
                _pend_tip if pending else "Open Lines")
            division = getattr(team, "division", "") or ""
            self._nav_tiles["standings"]._sub.setText(
                "%s Division · league table" % division
                if division else "League table")
            injured = sum(1 for p in (getattr(team, "roster", None)
                                      or [])
                          if getattr(p, "injury", None)
                          or getattr(p, "is_injured", False))
            self._nav_tiles["practice"]._sub.setText(
                _pend_sub if pending else (
                    "%d injured · drills & coach runs" % injured
                    if injured else "Full squad available · drills"))
            self._nav_tiles["practice"].setToolTip(
                _pend_tip if pending else "Open Practice")
            prospects = len(getattr(team, "prospects", None) or [])
            if prospects:
                self._nav_tiles["scouting"]._sub.setText(
                    "%d prospects tracked · assignments" % prospects)
            _subs = {
                "trades": "Trade center · deadline watch",
                "staff": "Coaches & management · roles",
                "tactics": "Systems & practice · whiteboard",
                "goals": "Player targets · season goals",
                "offseason": "Summer programs · development",
                "jerseys": "Jersey numbers · captains",
                "gmrels": "GM relationships · trust",
                "gmopts": "Front-office tools · options",
            }
            for _k, _v in _subs.items():
                if _k in self._nav_tiles:
                    self._nav_tiles[_k]._sub.setText(_v)
        except Exception:
            _log.debug("suppressed in _refresh_tile_subs", exc_info=True)

    def _refresh_hub_panels(self, game, gm, team, team_name, div_rows,
                            primary, wash):
        """All hub content panels (standings, leaders, form, schedule,
        injuries, morale, prospects, milestones, iconic, inbox)."""
        division = getattr(team, "division", "") or ""
        # ---- panels (2 rows; SCHEDULE merged into Next/Opening,
        # MORALE into Injuries, ICONIC into Milestones) ----
        self._fill_standings(div_rows, team_name, division, primary, wash)
        self._fill_leaders(team, gm)
        self._fill_form(team, gm, team_name)
        self._fill_availability(team)
        self._fill_prospects(team)
        self._fill_history(team)
        self._fill_inbox_recent(team)
        self._decorate_panel_heads(primary)

    def _fill_next_panel(self, g, team_name, today=None):
        panel = self.panel_next
        self._clear_panel(panel)
        home, away = self._sched_teams(g)
        is_home = (home == team_name)
        try:
            when = self._game_val(g, "date", default="")
            datestr = when.strftime("%a %b %d").upper()
        except Exception:
            datestr = str(self._game_val(g, "date", default="")).upper()
        date_l = QLabel(datestr or "")
        style_text(date_l, "muted", 12, None, extra="letter-spacing: 1px; background: transparent;")
        panel._body.addWidget(date_l)

        def _team_col(abbr, name):
            # Compact, shrinkable columns: club disc + abbr over the
            # wrapping full name, club-colour rule underneath.  No
            # portrait -- discs only in hub mini panels.
            _cc = self._hub_colours(name)
            col = QVBoxLayout()
            col.setSpacing(2)
            _top = QHBoxLayout()
            _top.setSpacing(6)
            _top.addWidget(self._hub_team_disc(name, size=30))
            a = QLabel(abbr)
            a.setMinimumWidth(0)
            a.setMinimumHeight(27)
            style_text(a, "text_strong", 22, 800,
                       extra="background: transparent;"
                             "border-bottom: 3px solid %s;"
                             % (_cc.get("primary")
                                or TOKENS["accent"]))
            _top.addWidget(a, 1)
            col.addLayout(_top)
            n = QLabel(name)
            n.setMinimumWidth(0)
            n.setMinimumHeight(15)
            n.setToolTip(name)
            style_text(n, "muted", 11, None, extra="background: transparent;")
            n.setWordWrap(True)
            col.addWidget(n)
            return col

        row = QHBoxLayout()
        row.setSpacing(6)
        my_abbr = _team_abbr(team_name)
        if is_home:
            opp_abbr = _team_abbr(away)
            row.addLayout(_team_col(opp_abbr, away))
            at = QLabel("@")
            style_text(at, "accent", 18, 700, extra="background: transparent;")
            row.addWidget(at)
            row.addLayout(_team_col(my_abbr, team_name))
        else:
            opp_abbr = _team_abbr(home)
            row.addLayout(_team_col(my_abbr, team_name))
            at = QLabel("@")
            style_text(at, "accent", 18, 700, extra="background: transparent;")
            row.addWidget(at)
            row.addLayout(_team_col(opp_abbr, home))
        panel._body.addLayout(row)
        opp = away if is_home else home
        venue = QLabel(("HOME · vs %s" % _team_abbr(opp)) if is_home
                       else ("AWAY · at %s" % _team_abbr(opp)))
        venue.setWordWrap(True)
        venue.setMinimumWidth(0)
        style_text(venue, "accent", 11, 700, extra=f"letter-spacing: 1px; border: 1px solid {TOKENS['accent']}; border-radius: 3px; padding: 2px 8px; background: transparent;")
        panel._body.addWidget(venue)
        _gd = self._sched_date(g)
        if (today is not None and _gd is not None and _gd > today
                and getattr(today, "month", None) == 9
                and today.day < 22
                and self._entry_is_preseason(g, _gd)):
            _mu_text = ("Training camp \u2014 preseason opener %s"
                        % _gd.strftime("%b %d"))
        elif self._entry_is_preseason(g, _gd):
            _mu_text = "%s at %s \u2014 preseason" % (
                _team_abbr(away), _team_abbr(home))
        else:
            _mu_text = "%s at %s \u2014 regular season" % (
                _team_abbr(away), _team_abbr(home))
        _mu = QLabel(_mu_text)
        style_text(_mu, "muted", 12, None,
                   extra="background: transparent;")
        _mu.setWordWrap(True)
        panel._body.addWidget(_mu)
        hint = QLabel("Click NEXT GAME for the full schedule ›")
        style_text(hint, "faint", 11, None,
                   extra="background: transparent;")
        hint.setWordWrap(True)
        panel._body.addWidget(hint)

    def _fill_standings(self, div_rows, team_name, division, primary, wash):
        """Division standings mini-panel from canonical standings rows.

        div_rows are the canonical row dicts from _rich_team_rows
        (native_ui/screens/standings.py), already sorted by the canonical
        sorter: points desc, wins desc, name asc. PTS/W/L/OTL come from the
        engine's standings table (Points = 2*W + 1*OTL).
        """
        panel = self.panel_stand
        panel._head.setText(
            ("%s DIVISION" % division.upper()) if division else "DIVISION STANDINGS")
        panel._head.setStyleSheet(
            "font-size: 13px; font-weight: 700; letter-spacing: 2px;"
            f" color: {TOKENS["text_strong"]}; background: {TOKENS["panel"]}; padding: 8px 12px;"
            " border-bottom: 2px solid %s;" % primary)
        self._clear_panel(panel)
        if not div_rows:
            panel.setMinimumHeight(0)
            self._compact_panel(panel, True)
            e = QLabel("No standings yet — Continue to start the season.")
            style_text(e, "faint", 12, None, extra="background: transparent;")
            panel._body.addWidget(e)
            return
        if all((r["w"] + r["l"] + r["otl"]) == 0 for r in div_rows):
            # Preseason all-zero: eight identical 0-0-0 rows are
            # noise.  Collapse to the club list + when it counts.
            panel.setMinimumHeight(0)
            self._compact_panel(panel, True)
            panel._head.setText(
                ("%s DIVISION \u2014 PRESEASON" % division.upper())
                if division else "DIVISION \u2014 PRESEASON")
            note = QLabel(
                "All %d clubs 0-0-0 \u00b7 preseason results "
                "don't count \u00b7 standings open Oct 8."
                % len(div_rows))
            style_text(note, "faint", 11.5, None,
                       extra="background: transparent;")
            note.setWordWrap(True)
            panel._body.addWidget(note)
            chips = QGridLayout()
            chips.setHorizontalSpacing(6)
            chips.setVerticalSpacing(3)
            chips.setContentsMargins(0, 2, 0, 0)
            for i, r in enumerate(div_rows[:8]):
                tn = r["name"] or "?"
                _cc = self._hub_colours(tn)
                me = (tn == team_name)
                lab = QLabel(_team_abbr(tn))
                lab.setObjectName("hub-stand-cell")
                lab.setWordWrap(False)
                lab.setAlignment(Qt.AlignCenter)
                lab.setToolTip(tn + (" (your club)" if me else ""))
                # Every club chip wears its own colours; yours gets
                # the star + heavier border.
                lab.setStyleSheet(
                    "font-size: 12px; font-weight: %d; color: %s;"
                    " background: %s; border: %dpx solid %s;"
                    " border-radius: 4px; padding: 3px 0;"
                    % (800 if me else 700,
                       TOKENS["text_strong"],
                       _cc.get("wash") or "transparent",
                       2 if me else 1,
                       _cc.get("primary")
                       or "rgba(255,255,255,0.10)"))
                chips.addWidget(lab, i // 4, i % 4)
            for _j in range(4):
                chips.setColumnStretch(_j, 1)
            panel._body.addLayout(chips)
            return
        panel.setMinimumHeight(196)
        self._compact_panel(panel, False)
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(1)
        grid.setContentsMargins(0, 0, 0, 0)
        # Team disc + abbr (full name in tooltip): the "BOS Boston
        # Bruins" cell wrapped to two lines at hub widths.  Zebra
        # rows, PTS heat (alpha by points vs division leader),
        # streak chip, gold rule under 3rd (division top-3 line).
        headers = ["#", "TEAM", "GP", "W", "L", "OTL", "PTS", "STRK"]
        for j, h in enumerate(headers):
            l = QLabel(h)
            l.setObjectName("hub-stand-cell")
            l.setWordWrap(False)
            l.setMinimumHeight(15)
            style_text(l, "faint", 11, 800, extra="letter-spacing: 1px; background: transparent;")
            l.setAlignment(Qt.AlignLeft if j == 1 else Qt.AlignRight)
            grid.addWidget(l, 0, j)
        _max_pts = max((r["pts"] for r in div_rows[:8]), default=0) or 1
        for i, r in enumerate(div_rows[:8]):
            w = r["w"]
            lv = r["l"]
            o = r["otl"]
            pts = r["pts"]
            tn = r["name"] or "?"
            abbr = _team_abbr(tn)
            me = (tn == team_name)
            _zebra = "#131d33" if i % 2 else "transparent"
            _row_bg = wash if me else _zebra
            _rule = ("border-bottom: 1px solid rgba(232,179,75,0.55);"
                     if i == 2 else "")
            vals = [str(i + 1), abbr, str(w + lv + o),
                    str(w), str(lv), str(o), str(pts)]
            for j, v in enumerate(vals):
                if j == 1:
                    cell = QWidget()
                    cell.setMinimumHeight(19)
                    cell.setToolTip(tn + (" (your club)" if me else ""))
                    cell.setStyleSheet(
                        "background:%s;%s" % (_row_bg, _rule))
                    _cl = QHBoxLayout(cell)
                    _cl.setContentsMargins(2, 0, 2, 0)
                    _cl.setSpacing(5)
                    _cl.addWidget(self._hub_team_disc(tn, size=18))
                    lab = QLabel(v)
                    lab.setObjectName("hub-stand-cell")
                    lab.setWordWrap(False)
                    lab.setMinimumWidth(0)
                    lab.setStyleSheet(
                        "font-size:12px;font-weight:800;color:%s;"
                        "background:transparent;"
                        % (TOKENS["text_strong"] if me
                           else TOKENS["text"]))
                    _cl.addWidget(lab, 1)
                    grid.addWidget(cell, i + 1, j)
                    continue
                lab = QLabel(v)
                lab.setObjectName("hub-stand-cell")
                lab.setWordWrap(False)
                lab.setMinimumWidth(0)
                # Minimum row height: without it the panels grid
                # squeezed 9 rows into the neighbouring panels'
                # height and rows overlapped (screenshot).
                lab.setMinimumHeight(19)
                _bg = _row_bg
                _fg = (TOKENS["text_strong"] if me
                       else TOKENS["text"])
                if j == 6:
                    # PTS heat: hotter green nearer the leader.
                    _bg = "rgba(34,197,94,%.2f)" % (
                        0.08 + 0.30 * (pts / _max_pts))
                    _fg = TOKENS["text_strong"]
                    lab.setToolTip(
                        "%d points (%d behind the division leader)"
                        % (pts, _max_pts - pts) if pts < _max_pts
                        else "%d points -- division leader" % pts)
                if j == 0 and i == 0:
                    _fg = TOKENS["gold"]
                st = ("font-size: 12px; color: %s; padding: 1px 4px;"
                      " background: %s; %s" % (_fg, _bg, _rule))
                if me or j in (1, 6):
                    st += " font-weight: 800;"
                lab.setStyleSheet(st)
                lab.setAlignment(Qt.AlignRight)
                grid.addWidget(lab, i + 1, j)
            _streak = str(r.get("streak") or "").strip().upper()
            if _streak and _streak != "-":
                _sbg, _sfg = (
                    ("#14532d", "#bbf7d0")
                    if _streak.startswith("W")
                    else ("#713f12", "#fde68a")
                    if _streak.startswith("OTL")
                    else ("#7f1d1d", "#fecaca"))
                _chip = self._hub_chip(_streak, _sbg, _sfg,
                                       "%s streak: %s" % (tn, _streak))
                _chip.setMinimumHeight(17)
                grid.addWidget(_chip, i + 1, 7)
            else:
                lab = QLabel("\u2014")
                lab.setMinimumHeight(19)
                lab.setAlignment(Qt.AlignRight)
                lab.setStyleSheet(
                    "font-size:12px;color:%s;background:%s;%s"
                    "padding:1px 4px;"
                    % (TOKENS["faint"], _row_bg, _rule))
                grid.addWidget(lab, i + 1, 7)
        for _j, _st in enumerate((0, 3, 1, 1, 1, 1, 2, 2)):
            grid.setColumnStretch(_j, _st)
        for _j, _w in enumerate((16, 62, 30, 22, 22, 34, 38, 46)):
            grid.setColumnMinimumWidth(_j, _w)
        panel._body.addLayout(grid)

    def _compact_panel(self, panel, compact, max_h=190):
        """Pre-season dead panels shrink to content (top-aligned in
        their grid cell) instead of stretching into tall empty boxes
        beside the 8-row division panel."""
        panel.setMaximumHeight(max_h if compact else 16777215)
        panel.setSizePolicy(QSizePolicy.Expanding,
                            QSizePolicy.Maximum if compact
                            else QSizePolicy.Preferred)

    @staticmethod
    def _ones_to_watch(players, ovr_fn, count=4):
        """Varied pre-season watch list, not just top-4 OVR skaters.

        Guarantees (when the roster allows): the best goalie is in,
        forward/defense/goalie groups are all represented, one
        young/breakout player (age <=24, plausible NHL rating or
        high potential grade) is in, and no OVR value appears 3+
        times if a near-rated alternative exists.  Greedy by
        adjusted score after the seeds.
        """
        group = HubPage._pos_group

        pool = sorted(players, key=ovr_fn, reverse=True)
        picked, groups, ovrs = [], {}, {}
        # Seed with the best of each group present (G first so the
        # goalie can never be squeezed out by skater OVRs).
        for g in ("G", "F", "D"):
            best = next((p for p in pool
                         if group(p) == g and p not in picked), None)
            if best is not None and len(picked) < count:
                picked.append(best)
                groups[g] = groups.get(g, 0) + 1
                ovrs[ovr_fn(best)] = ovrs.get(ovr_fn(best), 0) + 1
        # Breakout slot: best young player not already seeded.
        # Without this the list was four established veterans and
        # camp's actual storyline never showed.
        def _young(p):
            age = getattr(p, "age", None) or 99
            if age > 24:
                return False
            pot = str(getattr(p, "potential_grade", "") or "")
            return ovr_fn(p) >= 74 or pot.startswith(("A", "B+"))
        if len(picked) < count and not any(_young(p) for p in picked):
            cands = [p for p in pool if p not in picked and _young(p)]
            if cands:
                def _breakout_score(p):
                    pot = str(getattr(p, "potential_grade", "")
                              or "")
                    bonus = {"A": 4, "A-": 3, "B+": 2}.get(pot, 0)
                    return ovr_fn(p) + bonus - max(
                        0, (getattr(p, "age", 24) or 24) - 20) * 0.5
                nxt = max(cands, key=_breakout_score)
                picked.append(nxt)
                groups[group(nxt)] = groups.get(group(nxt), 0) + 1
                ovrs[ovr_fn(nxt)] = ovrs.get(ovr_fn(nxt), 0) + 1
        while len(picked) < count:
            rest = [p for p in pool if p not in picked]
            if not rest:
                break

            def score(p):
                s = float(ovr_fn(p))
                s -= 2.0 * groups.get(group(p), 0)
                # Third player at the same OVR is the footage defect
                # ("three 84s"); price it out unless nothing close.
                if ovrs.get(ovr_fn(p), 0) >= 2:
                    s -= 5.0
                elif ovrs.get(ovr_fn(p), 0) == 1:
                    s -= 1.0
                return s

            nxt = max(rest, key=score)
            picked.append(nxt)
            groups[group(nxt)] = groups.get(group(nxt), 0) + 1
            ovrs[ovr_fn(nxt)] = ovrs.get(ovr_fn(nxt), 0) + 1
        return sorted(picked, key=ovr_fn, reverse=True)

    def _fill_leaders(self, team, gm=None):
        panel = self.panel_lead
        self._clear_panel(panel)
        try:
            roster = [p for p in (getattr(team, "roster", None) or [])
                      if not getattr(p, "is_goalie", False)]
            if not roster:
                panel._head.setText("TEAM LEADERS")
                self._compact_panel(panel, True)
                panel._body.addWidget(self._hub_empty_label(
                    "No skaters rostered — call players up from "
                    "the AHL (Club > AHL Affiliate)."))
                return
            if max((self._pstat(p, "goals") + self._pstat(p, "assists")
                    for p in roster), default=0) == 0:
                # Pre-season: no points exist yet, so show who the
                # leaders are expected to be (top-rated skaters)
                # instead of a dead "no points yet" box.
                from native_ui.screens.base import _ovr, _pos
                # Lane B: last season's actual leaders (mixed F/D/G)
                # beat a rating guess when prior lines exist.
                try:
                    from native_ui.screens.team import preseason_leaders
                    _mode, _rows = preseason_leaders(team, count=4)
                except Exception:
                    _mode, _rows = "", []
                if _mode == "last_season" and _rows:
                    panel._head.setText("TEAM LEADERS · LAST SEASON")
                    self._compact_panel(panel, True)
                    note = QLabel("Last season's leaders.")
                    style_text(note, "faint", 11, None,
                               extra="background: transparent;")
                    note.setWordWrap(True)
                    panel._body.addWidget(note)
                    for _i, r in enumerate(_rows):
                        _p = r.get("player")
                        if _p is not None:
                            frame, row, tc = self._hub_player_frame(
                                _p, team, zebra=bool(_i % 2),
                                sub="Last season · %s GP" % r["gp"])
                            row.addWidget(self._hub_chip(
                                r["detail"],
                                tc.get("primary") or TOKENS["accent"],
                                tc.get("on_primary") or "#ffffff",
                                "Last season: %s in %s GP"
                                % (r["detail"], r["gp"])))
                            panel._body.addWidget(frame)
                        else:
                            panel._body.addLayout(self._hub_row(
                                "%s  %s" % (r["name"], r["pos"]),
                                "%s · %s GP" % (r["detail"], r["gp"])))
                    return
                panel._head.setText("ONES TO WATCH")
                self._compact_panel(panel, True)
                everyone = list(getattr(team, "roster", None) or [])
                try:
                    from native_ui.screens.base import (
                        ovr_pill as _ovr_pill,
                        tier_label as _tier_label)
                except Exception:
                    _ovr_pill = lambda _o: ("#263449", "#c7d0e0")
                    _tier_label = lambda _o: ""
                for _i, p in enumerate(
                        self._ones_to_watch(everyone, _ovr)):
                    age = getattr(p, "age", None)
                    frame, row, _tc = self._hub_player_frame(
                        p, team, zebra=bool(_i % 2),
                        sub=("Age %s" % age if age else ""))
                    if age and age <= 24:
                        row.addWidget(self._hub_chip(
                            "BREAKOUT", "#713f12", "#fde68a",
                            "Age %s -- breakout watch" % age))
                    _o = _ovr(p)
                    _bg, _fg = _ovr_pill(_o)
                    row.addWidget(self._hub_chip(
                        "%d %s" % (_o, _tier_label(_o)), _bg, _fg,
                        "Overall / tier (your own player -- exact)"))
                    panel._body.addWidget(frame)
                return
            panel._head.setText("TEAM LEADERS")
            self._compact_panel(panel, False)
            cols = QHBoxLayout()
            cols.setSpacing(10)
            for title, keyfn in [
                    ("POINTS", lambda p: self._pstat(p, "goals") + self._pstat(p, "assists")),
                    ("GOALS", lambda p: self._pstat(p, "goals")),
                    ("ASSISTS", lambda p: self._pstat(p, "assists"))]:
                col = QVBoxLayout()
                col.setSpacing(2)
                t = QLabel(title)
                _tc = self._hub_colours(team)
                style_text(t, "muted", 11, 800,
                           extra="letter-spacing: 1px; background: transparent;"
                                 "border-bottom: 2px solid %s; padding-bottom: 2px;"
                                 % (_tc.get("primary") or TOKENS["accent"]))
                col.addWidget(t)
                top3 = sorted(roster, key=keyfn, reverse=True)[:3]
                for i, p in enumerate(top3):
                    name = getattr(p, "full_name", "?") or "?"
                    # No p.position attr; primary_position is the enum.
                    try:
                        from native_ui.utils import _clean_position
                        pos = _clean_position(
                            getattr(p, "primary_position", ""))
                    except Exception:
                        pos = ""
                    val = keyfn(p)
                    # Mini people-row at column width: face, medal
                    # rank disc, name/pos block, value chip.  The
                    # leader's chip wears the club colour.
                    frame, row = self._hub_frame(
                        _tc.get("primary") if i == 0 else TOKENS["border_strong"],
                        min_h=34)
                    row.setSpacing(5)
                    row.addWidget(self._hub_initials_disc(p, _tc, size=22))
                    row.addLayout(self._hub_name_block(
                        name, "#%d \u00b7 %s" % (i + 1, pos),
                        name_limit=14, sub_limit=10), 1)
                    if i == 0:
                        row.addWidget(self._hub_chip(
                            str(val),
                            _tc.get("primary") or TOKENS["accent"],
                            _tc.get("on_primary") or "#ffffff",
                            "%s: %s" % (title.title(), val)))
                    else:
                        vl = QLabel(str(val))
                        style_text(vl, "text_strong", 14, 800,
                                   extra="background: transparent;")
                        row.addWidget(vl)
                    col.addWidget(frame)
                cols.addLayout(col, 1)
            panel._body.addLayout(cols)
        except Exception as e:
            print("[hub] leaders failed: %s" % e)

    def _fill_form(self, team, gm=None, team_name=""):
        panel = self.panel_form
        self._clear_panel(panel)
        try:
            gm = gm or getattr(self._main, "game", None)
            recent = self._team_recent_results(gm, team, 82)
            if recent:
                _streak = self._streak_str(recent)
                _srow = QHBoxLayout()
                _srow.setSpacing(6)
                streak_l = QLabel("STREAK")
                style_text(streak_l, "muted", 11, 800,
                           extra="letter-spacing: 2px; background: transparent;")
                _srow.addWidget(streak_l)
                _sbg, _sfg = (
                    ("#14532d", "#bbf7d0") if _streak.startswith("W")
                    else ("#713f12", "#fde68a")
                    if _streak.startswith("OTL")
                    else ("#7f1d1d", "#fecaca"))
                _srow.addWidget(self._hub_chip(_streak, _sbg, _sfg,
                                               "Current streak"))
                _srow.addStretch(1)
                panel._body.addLayout(_srow)
            if not recent:
                # Pre-season: form does not exist yet -- show the
                # opening stretch (first fixtures) compactly instead
                # of a dead "no games yet" box.
                panel._head.setText("OPENING STRETCH")
                self._compact_panel(panel, True)
                team_name = team_name or getattr(
                    team, "team_name", "") or ""
                league = (getattr(gm, "league", None)
                          or getattr(getattr(self._main, "game", None),
                                     "league", None))
                fixtures = []
                for g in (getattr(league, "schedule", None) or []):
                    try:
                        if not self._sched_is_game(g):
                            continue
                        home, away = self._sched_teams(g)
                        if team_name not in (home, away):
                            continue
                        if self._sched_played(g, gm=gm):
                            continue
                        gd = self._sched_date(g)
                        ds = (gd.strftime("%a %b %d")
                              if hasattr(gd, "strftime")
                              else str(gd or ""))
                        opp = away if home == team_name else home
                        fixtures.append((gd, ds,
                                         "vs" if home == team_name
                                         else "at", opp,
                                         self._entry_is_preseason(
                                             g, gd)))
                    except Exception:
                        continue
                fixtures.sort(key=lambda r: (r[0] is None, r[0]))
                if not fixtures:
                    panel._body.addWidget(self._hub_empty_label(
                        "No games yet — Continue to play your first."))
                    return
                today = getattr(gm, "current_date", None)
                first_gd = fixtures[0][0]
                if (today is not None and first_gd is not None
                        and first_gd > today
                        and getattr(today, "month", None) == 9
                        and today.day < 22):
                    camp = QLabel(
                        "Training camp \u2014 preseason opener %s"
                        % first_gd.strftime("%b %d"))
                    style_text(camp, "accent", 11.5, 700,
                               extra="background: transparent;")
                    camp.setWordWrap(True)
                    panel._body.addWidget(camp)
                # Fixtures as a timeline: date chip on the rail,
                # opponent disc + name, HOME/AWAY + PRE chips.
                for _i, (_gd, ds, where, opp, is_pre) in enumerate(
                        fixtures[:4]):
                    _oc = self._hub_colours(opp)
                    frame, row = self._hub_frame(
                        _oc.get("primary"), min_h=30,
                        zebra=bool(_i % 2))
                    row.addWidget(self._hub_chip(
                        ds or "TBD", TOKENS["surface"],
                        TOKENS["text_soft"],
                        "Fixture date"))
                    row.addWidget(self._hub_team_disc(opp))
                    row.addLayout(self._hub_name_block(
                        "%s %s" % (where, _team_abbr(opp)), opp,
                        name_limit=16, sub_limit=26), 1)
                    row.addWidget(self._hub_chip(
                        "HOME" if where == "vs" else "AWAY",
                        _oc.get("wash") or TOKENS["surface"],
                        TOKENS["text_soft"],
                        "Home game" if where == "vs" else "Away game"))
                    if is_pre:
                        row.addWidget(self._hub_chip(
                            "PRE", "#713f12", "#fde68a",
                            "Preseason -- result does not count"))
                    panel._body.addWidget(frame)
                return
            panel._head.setText("RECENT FORM")
            self._compact_panel(panel, False)
            # Form dots (oldest -> newest) + points-pace sparkline:
            # cumulative standings points over the same last 10
            # (W=2, OTL=1), so the shape is the real points haul.
            last10 = recent[-10:]
            row = QHBoxLayout()
            row.setSpacing(5)
            _pts = []
            _run = 0
            for r in last10:
                s = str(r).upper()
                if s.startswith("W"):
                    res, bg, gained = "W", TOKENS["good"], 2
                elif s.startswith("L"):
                    res, bg, gained = "L", TOKENS["danger"], 0
                else:
                    res, bg, gained = "OTL", TOKENS["warn2"], 1
                _run += gained
                _pts.append(_run)
                cell = QLabel(res)
                cell.setAlignment(Qt.AlignCenter)
                cell.setMinimumHeight(24)
                cell.setMaximumHeight(26)
                cell.setMinimumWidth(0)
                cell.setToolTip("%s (+%d pt%s)"
                                % (res, gained,
                                   "s" if gained != 1 else ""))
                cell.setStyleSheet(
                    f"font-size: 11px; font-weight: 800; color: {TOKENS["text_strong"]};"
                    " background: %s; border-radius: 12px; padding: 4px 2px;" % bg)
                row.addWidget(cell, 1)
            panel._body.addLayout(row)
            if len(_pts) >= 2:
                _blocks = "\u2581\u2582\u2583\u2584\u2585\u2586\u2587\u2588"
                _top = max(_pts) or 1
                _spark = "".join(
                    _blocks[min(7, int(round(
                        (p / _top) * 7)))] for p in _pts)
                _srow = QHBoxLayout()
                _srow.setSpacing(6)
                _sl = QLabel("PTS PACE \u00b7 LAST %d" % len(_pts))
                style_text(_sl, "muted", 10, 800,
                           extra="letter-spacing: 1px; background: transparent;")
                _srow.addWidget(_sl)
                _sv = QLabel(_spark)
                _sv.setToolTip(
                    "Cumulative points over the last %d games: %s"
                    % (len(_pts), " \u2192 ".join(str(p) for p in _pts)))
                style_text(_sv, TOKENS["accent_light"], 15, 800,
                           extra="background: transparent; letter-spacing: 2px;")
                _srow.addWidget(_sv)
                _srow.addWidget(self._hub_chip(
                    "%d PTS" % _run, TOKENS["surface"],
                    TOKENS["text_soft"],
                    "Points from the last %d games" % len(_pts)))
                _srow.addStretch(1)
                panel._body.addLayout(_srow)
        except Exception as e:
            print("[hub] form failed: %s" % e)

    # ---------- Batch D panels (HTML hub parity) ----------
    def _hub_empty_label(self, text):
        e = QLabel(text)
        e.setWordWrap(True)
        e.setMinimumWidth(0)
        style_text(e, "faint", 12, None, extra="padding: 3px 0; background: transparent;")
        return e

    def _hub_row(self, left_text, right_text, left_bold=False):
        row = QHBoxLayout()
        row.setSpacing(6)
        nm = QLabel(left_text)
        nm.setStyleSheet(
            f"font-size: 12.5px; %s color: {TOKENS["text"]}; background: transparent;"
            % ("font-weight: 700;" if left_bold else ""))
        vl = QLabel(right_text)
        style_text(vl, "muted", 12, None, extra="background: transparent;")
        vl.setAlignment(Qt.AlignRight)
        row.addWidget(nm, 1)
        row.addWidget(vl)
        return row

    # ---- hub mini people-rows (light roster-soul, not roster rows) --
    # Caleb: hub panels were plain text, but portraits are NOT for
    # mini panels -- initials disc / team accent / chips / bars here;
    # portraits stay on hero/main lists/card grids.  (base.avatar_icon
    # and base.team_icon both render portrait faces, so the hub draws
    # its own initials/abbr discs instead of reusing those two.)
    # ~34px rows, one sub-line: people, not eight roster tables.
    # Every helper is fail-soft to initials/slate, never a dead panel.
    @staticmethod
    def _hub_elide(text, limit):
        text = str(text or "")
        if len(text) <= limit:
            return text
        return text[:max(1, limit - 1)].rstrip() + "\u2026"

    @staticmethod
    def _hub_colours(team_or_name):
        name = (team_or_name if isinstance(team_or_name, str)
                else getattr(team_or_name, "team_name", "") or "")
        if name:
            try:
                from native_ui.team_colors import colors
                return colors(name)
            except Exception:
                _log.debug("suppressed in _hub_colours", exc_info=True)
        return {"primary": TOKENS["accent"], "on_primary": "#ffffff",
                "wash": "rgba(59,130,246,0.16)", "abbr": ""}

    def _hub_frame(self, accent=None, min_h=30, zebra=False):
        frame = QFrame()
        frame.setObjectName("hub-people-row")
        frame.setMinimumHeight(min_h)
        frame.setMinimumWidth(0)
        # Zebra: alternate row wash so dense panels scan as rows,
        # not one slab (Caleb: all table types, hub edition).
        frame.setStyleSheet(
            "QFrame#hub-people-row{background:%s;border:1px solid %s;"
            "border-left:3px solid %s;border-radius:6px;}"
            % ("#131d33" if zebra else TOKENS["panel_alt"],
               TOKENS["border"], accent or TOKENS["accent"]))
        row = QHBoxLayout(frame)
        row.setContentsMargins(6, 3, 6, 3)
        row.setSpacing(7)
        return frame, row

    def _hub_card(self, accent=None, zebra=False, min_h=76):
        """Card-grid cell (top prospects): same accent/zebra language
        as the mini rows, vertical layout, initials disc not portrait."""
        frame = QFrame()
        frame.setObjectName("hub-people-row")
        frame.setMinimumHeight(min_h)
        frame.setMinimumWidth(0)
        frame.setStyleSheet(
            "QFrame#hub-people-row{background:%s;border:1px solid %s;"
            "border-left:3px solid %s;border-radius:6px;}"
            % ("#131d33" if zebra else TOKENS["panel_alt"],
               TOKENS["border"], accent or TOKENS["accent"]))
        box = QVBoxLayout(frame)
        box.setContentsMargins(8, 5, 8, 5)
        box.setSpacing(3)
        return frame, box

    def _hub_return_timeline(self, games, colour):
        """Injury return timeline: remaining-games track on a
        0-40 game axis with 10-game ticks.  Only the remaining
        counter is known, so the fill is 'still to miss', the flag
        is the return end -- no invented start date/total length."""
        box = QVBoxLayout()
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(1)
        box.addWidget(self._hub_mini_bar(
            "OUT", min(games, 40) / 40.0, "%dg" % games,
            colour=colour,
            tip="%d game%s remaining injured (axis: 0-40 games)"
                % (games, "s" if games != 1 else ""),
            bar_w=50, val_w=30))
        ticks = QHBoxLayout()
        ticks.setContentsMargins(31, 0, 34, 0)
        ticks.setSpacing(0)
        for t in ("0", "10", "20", "30", "40"):
            lab = QLabel(t)
            style_text(lab, "faint", 8, None,
                       extra="background: transparent;")
            lab.setAlignment(Qt.AlignCenter)
            ticks.addWidget(lab, 1)
        box.addLayout(ticks)
        return box

    def _hub_disc(self, text, tc=None, size=26, tip=""):
        """Initials/abbr disc in club colour -- deliberately no
        portrait (Caleb: portraits only on hero/main lists/cards)."""
        tc = tc or {}
        lab = QLabel(str(text or "?"))
        lab.setObjectName("hub-disc")
        lab.setFixedSize(size, size)
        lab.setAlignment(Qt.AlignCenter)
        if tip:
            lab.setToolTip(tip)
        lab.setStyleSheet(
            "background:%s;color:%s;font-size:%dpx;font-weight:800;"
            "border-radius:%dpx;"
            % (tc.get("primary") or TOKENS["surface"],
               tc.get("on_primary") or "#ffffff",
               max(8, int(size * 0.38)), size // 2))
        return lab

    def _hub_initials_disc(self, player, tc=None, size=24):
        name = str(getattr(player, "full_name", "?") or "?")
        try:
            from native_ui.screens.base import initials
            text = initials(name)
        except Exception:
            parts = [w for w in name.split() if w]
            text = ((parts[0][0] + (parts[-1][0]
                     if len(parts) > 1 else "")).upper()
                    if parts else "?")
        return self._hub_disc(text, tc, size=size, tip=name)

    def _hub_team_disc(self, team_name, size=24):
        # Own disc, not base.team_icon: that routes through
        # avatar_icon and would paint a portrait face for a club.
        return self._hub_disc(
            _team_abbr(team_name), self._hub_colours(team_name),
            size=size, tip=str(team_name or ""))

    def _hub_chip(self, text, bg, fg, tip=""):
        try:
            from native_ui.screens.base import pill_label
            chip = pill_label(text, bg, fg, tip)
        except Exception:
            chip = QLabel(str(text))
            chip.setAlignment(Qt.AlignCenter)
            chip.setStyleSheet(
                "background:%s;color:%s;font-size:11px;font-weight:800;"
                "border-radius:8px;padding:2px 7px;" % (bg, fg))
            if tip:
                chip.setToolTip(tip)
        chip.setObjectName("hub-chip")
        chip.setMaximumHeight(22)
        chip.setMinimumWidth(0)
        return chip

    def _hub_pos_chip(self, player_or_pos):
        try:
            from native_ui.screens.base import pos_pill
            chip = pos_pill(player_or_pos)
        except Exception:
            chip = self._hub_chip(str(player_or_pos or "?"),
                                  "#263449", "#c7d0e0")
        chip.setObjectName("hub-chip")
        chip.setMaximumHeight(22)
        chip.setMinimumWidth(0)
        return chip

    def _hub_name_block(self, name, sub="", name_limit=24,
                        sub_limit=36, bold=True):
        box = QVBoxLayout()
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        nm = QLabel(self._hub_elide(name, name_limit))
        nm.setMinimumWidth(0)
        # Wrap on: an unwrapped label's minimumSizeHint is its full
        # text width, which forced the prospect card grid (and so
        # the whole hub) wider than a 1600px viewport.
        nm.setWordWrap(True)
        nm.setToolTip(str(name or ""))
        style_text(nm, "text_strong" if bold else "text", 12.5,
                   700 if bold else 600,
                   extra="background: transparent;")
        box.addWidget(nm)
        if sub:
            sb = QLabel(self._hub_elide(sub, sub_limit))
            sb.setMinimumWidth(0)
            sb.setWordWrap(True)
            sb.setToolTip(str(sub))
            style_text(sb, "muted", 11, None,
                       extra="background: transparent;")
            box.addWidget(sb)
        return box

    @staticmethod
    def _hub_tier_colour(value):
        # Bright bar hues matching base._tier_bar's tier ladder.
        try:
            v = float(value or 0)
        except (TypeError, ValueError):
            v = 0
        if v >= 90:
            return "#e8b34b"
        if v >= 85:
            return "#22c55e"
        if v >= 80:
            return "#06b6d4"
        if v >= 75:
            return "#3b82f6"
        if v >= 70:
            return "#8b5cf6"
        return "#64748b"

    def _hub_mini_bar(self, label, fraction, text, colour=None,
                      tip="", bar_w=46, val_w=40):
        """Label + slim bar + value.  fraction is 0..1 of the scale
        the caller names in tip (never an invented denominator)."""
        from PySide6.QtWidgets import QProgressBar
        wrap = QWidget()
        wrap.setMinimumWidth(0)
        if tip:
            wrap.setToolTip(tip)
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lab = QLabel(str(label))
        style_text(lab, "muted", 10, 800,
                   extra="background: transparent;")
        lab.setFixedWidth(27)
        lay.addWidget(lab)
        colour = colour or TOKENS["accent"]
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(max(0, min(100, int(round(
            float(fraction or 0) * 100)))))
        bar.setTextVisible(False)
        bar.setFixedSize(bar_w, 8)
        bar.setStyleSheet(
            "QProgressBar{background:%s;border:none;border-radius:4px;}"
            "QProgressBar::chunk{background:%s;border-radius:4px;}"
            % (TOKENS["surface"], colour))
        lay.addWidget(bar)
        val = QLabel(str(text))
        style_text(val, colour, 11, 800,
                   extra="background: transparent;")
        val.setMinimumWidth(val_w)
        lay.addWidget(val)
        return wrap

    def _hub_player_frame(self, player, team, sub="", accent=None,
                          min_h=30, show_pos=True, name_limit=24,
                          sub_limit=36, zebra=False):
        """(frame, row, team_colours): initials disc + pos pill + name/sub,
        caller appends the right-hand chips/bars then addWidget."""
        tc = self._hub_colours(team)
        frame, row = self._hub_frame(
            accent or tc.get("primary"), min_h=min_h, zebra=zebra)
        row.addWidget(self._hub_initials_disc(player, tc))
        if show_pos:
            row.addWidget(self._hub_pos_chip(player))
        row.addLayout(self._hub_name_block(
            getattr(player, "full_name", "?") or "?", sub,
            name_limit=name_limit, sub_limit=sub_limit), 1)
        return frame, row, tc

    _MORALE_CHIP = {
        "Superb": ("#14532d", "#bbf7d0"), "Good": ("#166534", "#dcfce7"),
        "Okay": ("#263449", "#c7d0e0"), "Poor": ("#713f12", "#fde68a"),
        "Abysmal": ("#7f1d1d", "#fecaca"),
    }

    def _hub_morale_block(self, avg, bands):
        """Morale as band chips (counts), word-first: the exact
        average lives in the tooltip -- at career start it is a
        seeded constant, not a measured difference (fog_display)."""
        box = QVBoxLayout()
        box.setContentsMargins(0, 2, 0, 0)
        box.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(6)
        lab = QLabel("MORALE")
        style_text(lab, "muted", 11, 800,
                   extra="letter-spacing: 1px; background: transparent;")
        top.addWidget(lab)
        word = self._morale_label(avg)
        bg, fg = self._MORALE_CHIP.get(word, ("#263449", "#c7d0e0"))
        top.addWidget(self._hub_chip(
            word, bg, fg,
            "Roster morale average %.0f" % avg))
        concerns = bands.get("Poor", 0) + bands.get("Abysmal", 0)
        if concerns:
            top.addWidget(self._hub_chip(
                "%d concern%s" % (concerns, "s" if concerns != 1 else ""),
                "#7f1d1d", "#fecaca",
                "Players at Poor/Abysmal morale"))
        top.addStretch(1)
        box.addLayout(top)
        chips = QGridLayout()
        chips.setHorizontalSpacing(5)
        chips.setVerticalSpacing(3)
        chips.setContentsMargins(0, 0, 0, 0)
        shown = [(b, bands[b]) for b in
                 ("Superb", "Good", "Okay", "Poor", "Abysmal")
                 if bands.get(b)]
        for i, (band, count) in enumerate(shown):
            bg, fg = self._MORALE_CHIP[band]
            chips.addWidget(self._hub_chip(
                "%s %d" % (band, count), bg, fg,
                "%d player%s at %s morale"
                % (count, "s" if count != 1 else "", band)),
                i // 3, i % 3)
        for _j in range(3):
            chips.setColumnStretch(_j, 1)
        box.addLayout(chips)
        return box

    _PANEL_ICONS = {
        "next": "\u25c9", "stand": "\u25a6", "lead": "\u2605",
        "form": "\u2197", "inj": "\u271a", "prosp": "\u25b2",
        "mile": "\u25c6", "inbox": "\u2709",
    }

    def _decorate_panel_heads(self, primary=None):
        """Panel headers: icon + team-colour rule on every hub panel
        (idempotent -- fills reset head text each refresh, so this
        runs after them and strips its own icon before re-adding)."""
        primary = primary or TOKENS["accent"]
        icons = set(self._PANEL_ICONS.values())
        for key, _label, attr in self._PANEL_DEFS:
            panel = getattr(self, attr, None)
            head = getattr(panel, "_head", None) if panel else None
            if head is None:
                continue
            text = head.text() or _label.upper()
            if len(text) > 2 and text[0] in icons and text[1] == " ":
                text = text[2:]
            head.setText("%s %s" % (self._PANEL_ICONS.get(key, "\u25c6"),
                                    text))
            head.setStyleSheet(
                "font-size: 12px; font-weight: 800; letter-spacing: 2px;"
                " color: %s; background: transparent; padding: 7px 12px 5px 12px;"
                " border-bottom: 1px solid rgba(255,255,255,0.10);"
                % TOKENS["text_soft"])

    def _fill_availability(self, team):
        """INJURIES & MORALE in one panel (same destination).

        Compact two-line form when the roster is healthy and
        morale has no concerns; full detail only when there is
        something to act on."""
        panel = self.panel_inj
        panel._head.setText("INJURIES & MORALE")
        self._clear_panel(panel)
        try:
            injured = []
            for p in (getattr(team, "roster", None) or []):
                try:
                    name = getattr(p, "full_name", "?") or "?"
                    ir = str(getattr(p, "ir_status", "None")
                             or "None")
                    if not (getattr(p, "is_injured", False)
                            or getattr(p, "injury", None)
                            or ir in ("IR", "LTIR")):
                        continue
                    # Real counter is games_remaining_injured; the
                    # old injury-object fields don't exist ("? out"),
                    # and IR/LTIR-only players were invisible.
                    games = int(getattr(
                        p, "games_remaining_injured", 0) or 0)
                    desc = str(getattr(p, "injury_type", "")
                               or "").strip()
                    if desc.lower() in ("", "none"):
                        inj = getattr(p, "injury", None)
                        desc = str(getattr(inj, "description", "")
                                   or getattr(inj, "injury_type", "")
                                   or "").strip()
                    tag = ir if ir in ("IR", "LTIR") else "INJ"
                    if desc.lower() in ("", "none"):
                        desc = ""
                    injured.append((p, name, desc, tag, games))
                except Exception:
                    continue
            roster = getattr(team, "roster", None) or []
            mors = [float(70 if getattr(p, "morale", None) is None
                          else p.morale) for p in roster]
            avg = (sum(mors) / len(mors)) if mors else None
            bands = {}
            for m in mors:
                b = self._morale_label(m)
                bands[b] = bands.get(b, 0) + 1
            concerns = bands.get("Poor", 0) + bands.get("Abysmal", 0)
            if not injured and not concerns:
                self._compact_panel(panel, True, max_h=150)
                _hrow = QHBoxLayout()
                _hrow.setSpacing(6)
                _hrow.addWidget(self._hub_chip(
                    "\u2713 HEALTHY", "#14532d", "#bbf7d0",
                    "No injuries on the roster"))
                _hl = QLabel("Full roster available \u00b7 no concerns")
                style_text(_hl, "muted", 12, None,
                           extra="background: transparent;")
                _hrow.addWidget(_hl)
                _hrow.addStretch(1)
                panel._body.addLayout(_hrow)
                if avg is not None:
                    panel._body.addLayout(
                        self._hub_morale_block(avg, bands))
                return
            self._compact_panel(panel, False)
            if injured:
                # Longest absence first: severity pill colour follows
                # the worse of IR status / games remaining, and the
                # OUT bar is games remaining on a 40-game scale
                # (capped, named in the tooltip -- not a return date).
                injured.sort(key=lambda t: (
                    {"LTIR": 2, "IR": 1}.get(t[3], 0), t[4]),
                    reverse=True)
                for _i, (p, name, desc, tag, games) in enumerate(
                        injured[:4]):
                    if tag == "LTIR" or games >= 30:
                        _bg, _fg, _sev = "#7f1d1d", "#fecaca", TOKENS["danger"]
                    elif tag == "IR" or games >= 10:
                        _bg, _fg, _sev = "#9a3412", "#fed7aa", TOKENS["warn2"]
                    else:
                        _bg, _fg, _sev = "#713f12", "#fde68a", TOKENS["warn"]
                    frame, row, _tc = self._hub_player_frame(
                        p, team, sub=desc or "Injured", accent=_sev,
                        zebra=bool(_i % 2))
                    if games > 0:
                        row.addLayout(self._hub_return_timeline(
                            games, _sev))
                    row.addWidget(self._hub_chip(
                        tag, _bg, _fg,
                        {"LTIR": "Long-term injured reserve",
                         "IR": "Injured reserve"}.get(
                             tag, "Injured -- not on IR")))
                    panel._body.addWidget(frame)
                if len(injured) > 4:
                    panel._body.addWidget(self._hub_empty_label(
                        "+%d more injured" % (len(injured) - 4)))
            else:
                panel._body.addWidget(self._hub_empty_label(
                    "\u2713 No injuries \u2014 full roster available."))
            if avg is not None:
                panel._body.addLayout(
                    self._hub_morale_block(avg, bands))
        except Exception as e:
            print("[hub] availability panel failed: %s" % e)

    @staticmethod
    def _morale_label(m):
        try:
            from career import morale_label as _ml
            return _ml(int(m))
        except Exception:
            _log.debug("suppressed in _morale_label", exc_info=True)
        m = int(m)
        if m >= 85:
            return "Superb"
        if m >= 65:
            return "Good"
        if m >= 45:
            return "Okay"
        if m >= 25:
            return "Poor"
        return "Abysmal"

    @staticmethod
    def _select_prospects(scored, count=5):
        """Top prospects with a position mix, not five goalies.

        scored is [(pot_rank, ovr, player)] best-first.  Seeds the
        best forward, defenseman and goalie, then fills by rank
        with at most one goalie total while skaters remain."""
        picked, goalies = [], 0
        for g in ("F", "D", "G"):
            best = next((t for t in scored
                         if HubPage._pos_group(t[2]) == g
                         and t not in picked), None)
            if best is not None and len(picked) < count:
                picked.append(best)
                goalies += 1 if g == "G" else 0
        for t in scored:
            if len(picked) >= count:
                break
            if t in picked:
                continue
            if HubPage._pos_group(t[2]) == "G" and goalies >= 1:
                continue
            picked.append(t)
            goalies += 1 if HubPage._pos_group(t[2]) == "G" else 0
        if len(picked) < min(count, len(scored)):
            for t in scored:  # only goalies left in the pool
                if len(picked) >= count:
                    break
                if t not in picked:
                    picked.append(t)
        return sorted(picked, key=lambda t: (t[0], t[1]),
                      reverse=True)

    def _fill_prospects(self, team):
        panel = self.panel_prosp
        self._clear_panel(panel)
        try:
            _ahl = list(getattr(team, "ahl_roster", None) or [])
            _ahl_ids = {id(x) for x in _ahl}
            pool = (list(getattr(team, "prospects", None) or [])
                    + _ahl)
            # Audit2 #6: ladder omitted D+ (ranked as C+).  One
            # ladder, from grade_ladder; unknown ranks below F.
            from grade_ladder import grade_rank as _grade_rank

            def _pot_rank(p):
                return _grade_rank(getattr(p, "potential_grade", ""))

            scored = []
            for p in pool:
                try:
                    ovr = float(p.overall_rating()) if hasattr(p, "overall_rating") else 0.0
                    scored.append((_pot_rank(p), ovr, p))
                except Exception:
                    continue
            scored.sort(key=lambda t: (t[0], t[1]), reverse=True)
            if not scored:
                panel._hub_auto_hidden = True
                panel._body.addWidget(self._hub_empty_label("No prospects tracked"))
                return
            panel._hub_auto_hidden = False
            scored = self._select_prospects(scored, count=5)
            try:
                from attribute_composites import talent_tier_for_player as _ttfp
            except Exception:
                _ttfp = None
            # Card grid (not a table): 3 cards over 2, second row
            # stretched to fill -- initials disc, pos/age chips,
            # OVR + scout POT-band bars.  POT is base.pot_text's
            # fog-safe band (never the sealed ceiling); OVR is exact
            # because these are our own prospects/AHL players.
            try:
                from native_ui.screens.base import pot_text as _pot_text
            except Exception:
                _pot_text = None
            _tc = self._hub_colours(team)
            grid = QGridLayout()
            grid.setHorizontalSpacing(6)
            grid.setVerticalSpacing(6)
            grid.setContentsMargins(0, 0, 0, 0)
            for i, (_rank, ovr, p) in enumerate(scored):
                age = getattr(p, "age", 0) or 0
                level = "AHL" if id(p) in _ahl_ids else "Prospect"
                tier = ""
                if _ttfp:
                    try:
                        tier = str(_ttfp(p) or "")
                    except Exception:
                        _log.debug("suppressed in _fill_prospects",
                                   exc_info=True)
                sub = " \u00b7 ".join(
                    x for x in ("Age %s" % age if age else "", level,
                                tier) if x)
                card, box = self._hub_card(
                    _tc.get("primary"), zebra=bool(i % 2))
                top = QHBoxLayout()
                top.setSpacing(6)
                top.addWidget(self._hub_initials_disc(p, _tc, size=26))
                top.addLayout(self._hub_name_block(
                    getattr(p, "full_name", "?") or "?", sub,
                    name_limit=17, sub_limit=22), 1)
                top.addWidget(self._hub_pos_chip(p))
                box.addLayout(top)
                box.addWidget(self._hub_mini_bar(
                    "OVR", max(0.0, (ovr - 40) / 60.0),
                    "%d" % int(round(ovr)),
                    colour=self._hub_tier_colour(ovr),
                    tip="Overall %d (your own player -- exact; "
                        "bar scaled 40-100)" % int(round(ovr)),
                    bar_w=40, val_w=30))
                _pot_label = str(
                    getattr(p, "potential_grade", "?") or "?")
                _pot_val = ovr
                _pot_tip = "Potential grade %s" % _pot_label
                if _pot_text is not None:
                    try:
                        _txt, _lean, _tip = _pot_text(p, team=team)
                        if _txt:
                            _pot_label, _pot_val, _pot_tip = (
                                _txt, float(_lean), _tip)
                    except Exception:
                        _log.debug("suppressed in _fill_prospects pot",
                                   exc_info=True)
                box.addWidget(self._hub_mini_bar(
                    "POT", max(0.0, (_pot_val - 40) / 60.0),
                    _pot_label,
                    colour=self._hub_tier_colour(_pot_val),
                    tip=_pot_tip + " (bar scaled 40-100)",
                    bar_w=40, val_w=56))
                if len(scored) == 5 and i >= 3:
                    grid.addWidget(card, 1, (i - 3) * 3, 1, 3)
                else:
                    grid.addWidget(card, i // 3, (i % 3) * 2, 1, 2)
            for _j in range(6):
                grid.setColumnStretch(_j, 1)
            panel._body.addLayout(grid)
        except Exception as e:
            print("[hub] prospects panel failed: %s" % e)

    def _fill_history(self, team):
        """MILESTONES & ICONIC GAMES in one panel (same League
        History destination).  Hidden entirely while both are
        empty -- two dead boxes were a third of the old hub."""
        panel = self.panel_mile
        panel._head.setText("MILESTONES & ICONIC GAMES")
        self._clear_panel(panel)
        try:
            hits = []
            for p in (getattr(team, "roster", None) or []):
                try:
                    if self._pos_group(p) == "G":
                        continue
                    name = getattr(p, "full_name", "?") or "?"
                    stats = getattr(p, "stats", None) or {}
                    if not isinstance(stats, dict):
                        stats = {"goals": getattr(stats, "goals", 0),
                                 "assists": getattr(stats,
                                                    "assists", 0)}
                    pts = (int(stats.get("goals", 0) or 0)
                           + int(stats.get("assists", 0) or 0))
                    for m in (25, 50, 75, 100):
                        if pts < m <= pts + 8:
                            hits.append((m - pts, p, name,
                                         "%d PTS from %d"
                                         % (m - pts, m),
                                         "PTS", pts, m))
                    cg = int(getattr(p, "career_games", 0) or 0)
                    for m in (500, 1000, 1500):
                        if cg < m <= cg + 10:
                            hits.append((m - cg, p, name,
                                         "%d GP from %d career"
                                         % (m - cg, m),
                                         "GP", cg, m))
                except Exception:
                    continue
            hits.sort(key=lambda h: h[0])
            entries = [e for e in
                       (getattr(team, "iconic_games", None) or [])
                       if isinstance(e, dict)]
            entries.sort(key=lambda e: (not bool(e.get("starred")),
                                        str(e.get("date", ""))))
            if not hits and not entries:
                panel._hub_auto_hidden = True
                return
            panel._hub_auto_hidden = False
            self._compact_panel(panel, False)
            _tc = self._hub_colours(team)
            for _i, (_d, p, name, text, unit, have, goal) in enumerate(
                    hits[:3]):
                frame, row, _c = self._hub_player_frame(
                    p, team, sub="\u25c6 " + text,
                    accent=TOKENS["gold"], zebra=bool(_i % 2))
                row.addWidget(self._hub_mini_bar(
                    unit, have / float(goal) if goal else 0,
                    "%d/%d" % (have, goal), colour=TOKENS["gold"],
                    tip="%s: %d of %d -- %s"
                        % (name, have, goal, text),
                    bar_w=44, val_w=52))
                panel._body.addWidget(frame)
            for _i, e in enumerate(entries[:3]):
                starred = bool(e.get("starred"))
                head = str(e.get("headline",
                                 "Unforgettable night") or "")
                sub = str(e.get("date", "") or "")
                if e.get("score"):
                    sub = (sub + " \u00b7 "
                           + str(e["score"])).strip(" \u00b7")
                frame, row = self._hub_frame(
                    TOKENS["gold"] if starred
                    else _tc.get("primary"),
                    min_h=30, zebra=bool(_i % 2))
                row.addWidget(self._hub_disc(
                    "\u2605" if starred else "\u25c6",
                    {"primary": TOKENS["gold"] if starred
                     else _tc.get("primary"),
                     "on_primary": "#1a1205" if starred else "#ffffff"},
                    tip="Starred iconic game" if starred
                        else "Iconic game"))
                row.addLayout(self._hub_name_block(
                    head, sub, name_limit=34, sub_limit=34), 1)
                row.addWidget(self._hub_chip(
                    "ICONIC", "#713f12", "#fde68a",
                    "Iconic game -- League History"))
                panel._body.addWidget(frame)
            more = max(0, len(hits) - 3) + max(0, len(entries) - 3)
            if more:
                panel._body.addWidget(self._hub_empty_label(
                    "+%d more in League History" % more))
        except Exception as e:
            print("[hub] history panel failed: %s" % e)

    def _fill_inbox_recent(self, team):
        panel = self.panel_inbox
        self._clear_panel(panel)
        try:
            inbox = getattr(team, "inbox", None)
            msgs = list(getattr(inbox, "messages", None) or []) if inbox else []
            # Non-mail blockers pin above mail here too -- an empty
            # mailbox with 2 blockers is not "quiet".
            ext = self._external_blockers_memo(
                getattr(self._main, "game", None))
            for _i, b in enumerate(ext[:3]):
                frame, row = self._hub_frame(
                    TOKENS["danger"], min_h=30, zebra=bool(_i % 2))
                row.addWidget(self._hub_disc(
                    "\u26d4", {"primary": "#7f1d1d",
                                "on_primary": "#fecaca"},
                    tip="Blocker -- stops Continue"))
                row.addLayout(self._hub_name_block(
                    str(b.get("title")
                        or "Needs attention").strip(),
                    "Stops Continue", name_limit=36,
                    sub_limit=36), 1)
                row.addWidget(self._hub_chip(
                    "BLOCKER", "#7f1d1d", "#fecaca",
                    "Clear this to Continue"))
                panel._body.addWidget(frame)
            if not msgs:
                if not ext:
                    panel._body.addWidget(self._hub_empty_label(
                        "Inbox is quiet — Continue; mail lands here."))
                return
            # Count ALL unread, not just the 5 shown; EmailMessage's
            # field is is_read (msg.read defaulted True -> never bold,
            # panel unread always 0).
            unread = sum(1 for m in msgs if not _msg_is_read(m))
            for _i, m in enumerate(msgs[:5]):
                try:
                    subject = getattr(m, "subject", "") or ""
                    sender = getattr(m, "sender", "") or ""
                    is_read = _msg_is_read(m)
                    if isinstance(m, dict):
                        subject = m.get("subject", "")
                        sender = m.get("sender", "")
                    # Messages may be dicts or objects; check both.
                    requires_response = (
                        m.get("requires_response", False) if isinstance(m, dict)
                        else getattr(m, "requires_response", False)
                    )
                    is_urgent = (
                        m.get("is_urgent", False) if isinstance(m, dict)
                        else getattr(m, "is_urgent", False)
                    )
                    # Severity chips replace the old \u25cf/\u25d0 glyph
                    # prefixes: urgent > reply > unread > read.
                    if is_urgent:
                        _sev, _chip = TOKENS["danger"], (
                            "URGENT", "#7f1d1d", "#fecaca")
                    elif requires_response:
                        _sev, _chip = TOKENS["warn2"], (
                            "REPLY", "#713f12", "#fde68a")
                    elif not is_read:
                        _sev, _chip = TOKENS["accent"], (
                            "NEW", "#164e7e", "#bfe3ff")
                    else:
                        _sev, _chip = TOKENS["border_strong"], None
                    frame, row = self._hub_frame(
                        _sev, min_h=30, zebra=bool(_i % 2))
                    row.addWidget(self._hub_disc(
                        "\u2709" if not is_read else "\u2713",
                        {"primary": _sev, "on_primary": "#ffffff"},
                        tip="Unread" if not is_read else "Read"))
                    row.addLayout(self._hub_name_block(
                        subject or "(no subject)", sender,
                        name_limit=38, sub_limit=38,
                        bold=not is_read), 1)
                    if _chip:
                        row.addWidget(self._hub_chip(
                            _chip[0], _chip[1], _chip[2],
                            {"URGENT": "Urgent message",
                             "REPLY": "Needs your reply",
                             "NEW": "Unread"}[_chip[0]]))
                    panel._body.addWidget(frame)
                except Exception:
                    continue
            if unread:
                _urow = QHBoxLayout()
                _urow.setSpacing(6)
                _urow.addWidget(self._hub_chip(
                    "%d UNREAD" % unread, "#164e7e", "#bfe3ff",
                    "Unread messages in the inbox"))
                _urow.addStretch(1)
                panel._body.addLayout(_urow)
        except Exception as e:
            print("[hub] inbox-recent panel failed: %s" % e)

    def _fill_ticker(self, game, gm):
        items = []
        try:
            news = getattr(game, "news_log", None) or getattr(gm, "news_log", None) or []
            seq = news if isinstance(news, list) else []
            today = getattr(game, "current_date", None) or \
                getattr(gm, "current_date", None)
            for n in seq[-60:]:
                # Stale wire: November headlines still scrolling in
                # December. Dated items older than 21 days (or from
                # the future) drop; undated legacy items keep only
                # if nothing dated survives (handled by fallback).
                nd = n.get("date") if isinstance(n, dict) else \
                    getattr(n, "date", None)
                if today is not None and nd is not None:
                    try:
                        age = (today - nd).days
                    except Exception:
                        age = None
                    if age is not None and not (0 <= age <= 21):
                        continue
                if isinstance(n, dict):
                    txt = n.get("story") or n.get("headline") or ""
                else:
                    txt = getattr(n, "headline", None) or getattr(n, "story", None) or str(n)
                txt = str(txt).strip()
                if txt and len(txt) > 8 and txt not in items:
                    items.append(txt)
            items = items[-15:]
        except Exception:
            _log.debug("suppressed in _fill_ticker", exc_info=True)
        if not items:
            try:
                league = getattr(game, "league", None) or getattr(gm, "league", None)
                sched = getattr(league, "schedule", None) or []
                today = getattr(game, "current_date", None) or getattr(gm, "current_date", None)
                played = []
                for g in sched:
                    try:
                        if not self._sched_is_game(g):
                            continue
                        gd = self._sched_date(g)
                        if gd is None:
                            continue
                        # date-driven: a game dated after today isn't played; a
                        # game on/before today is played iff it has a recorded
                        # result. The raw entry's 'played' flag is dead (the
                        # sim never sets it), so the canonical results join
                        # decides -- unplayed past games show no fake FINAL.
                        if today is not None and gd > today:
                            continue
                        if not self._sched_played(g, game, gm):
                            continue
                        played.append((gd, g))
                    except Exception:
                        continue
                played.sort(key=lambda x: x[0])
                for _, g in played[-15:]:
                    home, away = self._sched_teams(g)
                    hs, aws, _ot, _so = self._sched_scores(g, game, gm)
                    hs = 0 if hs is None else hs
                    aws = 0 if aws is None else aws
                    items.append("FINAL: %s %s - %s %s" % (away, aws, home, hs))
            except Exception:
                _log.debug("suppressed in _fill_ticker", exc_info=True)
        if not items:
            items = ["Welcome to Puck Dynasty"]
        self._ticker_items = items
        self._ticker_pos = 0
        _wire = ""
        for _it in items:  # whole items only, no mid-word cut
            _cand = (_wire + "   \u2022   " + _it) if _wire else _it
            if len(_cand) > 400:
                break
            _wire = _cand
        self.ticker.setText((_wire or items[0][:400]).upper())

        # hide loading indicator; refresh auto-advance status note
        try:
            self._loading.hide()
        except Exception:
            _log.debug("suppressed in _fill_ticker", exc_info=True)
        self._refresh_auto_note()

    def resizeEvent(self, event):
        try:
            if self._loading.isVisible():
                self._loading.resize(self.size())
        except Exception:
            _log.debug("suppressed in resizeEvent", exc_info=True)
        super().resizeEvent(event)


class _UiNotifyRequest:
    """One worker-thread -> UI-thread _ui_notify rendezvous.

    Created on the worker thread, delivered to the UI thread through
    MainWindow._ui_notify_signal (Qt.QueuedConnection), executed there,
    then answered back: the slot stores result/error and sets ``done``.
    Each request owns its event and boxes, so rapid successive (or
    concurrent) notifies can never cross answers.
    """
    __slots__ = ("kind", "args", "kwargs", "result", "error", "done")

    def __init__(self, kind, args, kwargs):
        self.kind = kind
        self.args = args
        self.kwargs = kwargs
        self.result = None
        self.error = None
        self.done = threading.Event()


# Backstop for _ui_notify_from_worker: the UI-thread slot always answers,
# so the worker's wait only ever ends by timeout when the UI thread itself
# can no longer process events (app teardown / hard UI stall). 300s is
# deliberately generous -- request/response modals (ask_game_mode, ...)
# legitimately wait on a human -- while still guaranteeing a stuck worker
# can never wedge the sim session forever. On timeout the notify resolves
# to None (the same safe default as an unhandled kind).
_UI_NOTIFY_TIMEOUT_S = 300.0


class MainWindow(QMainWindow):
    """Puck Dynasty native application window."""

    # Cross-thread _ui_notify marshal. Emitted on any worker thread;
    # Qt.QueuedConnection posts it to this window's (UI) thread event
    # loop -- including nested modal-dialog loops -- where the
    # _on_ui_notify_request slot runs the handler and answers the worker.
    _ui_notify_signal = Signal(object)

    def __init__(self, game=None):
        super().__init__()
        self.game = game  # HockeyManagerGUI or game manager instance
        # Priority 1 bug #4: route GameManager's _ui_notify hook into this
        # window's dispatcher. Base GameManager._ui_notify is `pass`; without
        # this bind every notification call site silently drops.
        if game is not None:
            try:
                game._ui_notify = self._ui_notify
            except Exception as e:
                print(f"[native] _ui_notify wiring failed: {e}")
            # Priority 1 bug #5: GameManager.show_screen bridge. Several
            # GameManager methods call self.show_screen(...) -- a method
            # that only exists on the Tk GUI (main.py). In native the
            # GameManager has no such method, so blocker actions built on
            # it (the pending-item "Go to it" _jump at
            # game_manager.py:3499, the team-talk presenter at :15076)
            # died on AttributeError behind try/except. Route those calls
            # to this window's show_screen instead. Only installed when
            # the game object has no show_screen of its own (a
            # HockeyManagerGUI keeps its Tk version).
            if not hasattr(game, "show_screen"):
                try:
                    _window = self

                    def _gm_show_screen(name, *args, **kwargs):
                        try:
                            _window.show_screen(name)
                        except Exception as e:
                            print(f"[native] game->show_screen({name!r}) "
                                  f"failed: {e}")

                    game.show_screen = _gm_show_screen
                except Exception as e:
                    print(f"[native] show_screen bridge failed: {e}")
        # Cross-thread marshal for the _ui_notify dispatcher below:
        # worker threads emit _ui_notify_signal; the slot is forced
        # onto the UI thread via Qt.QueuedConnection (AutoConnection
        # would resolve the same way by thread affinity, but explicit
        # is safer than implicit for a ship-blocker path).
        try:
            self._ui_notify_signal.connect(
                self._on_ui_notify_request, Qt.QueuedConnection)
            # Fail-fast wiring flag: if this connect ever fails, emitting
            # _ui_notify_signal would stall every worker-thread notify for
            # the full backstop timeout (_UI_NOTIFY_TIMEOUT_S). Record the
            # success here so _ui_notify_from_worker raises loudly instead
            # of stalling silently. (Direct dispatch is NOT a safe fallback
            # from a worker thread -- only the queued connection is.)
            self._ui_notify_wired = True
        except Exception as e:
            print(f"[native] _ui_notify signal wiring failed: {e}")
        self.setWindowTitle("Puck Dynasty")
        self.setMinimumSize(1024, 640)  # Lane C: was 1280x800 floor
        self._nav_history = [("main_menu", None)]  # boot root: approved menu, never empty hub
        # Lane J: close-save only when the career changed since the
        # last save (full save encode measured ~31s under load --
        # closing an untouched career must not hang on it).
        self._career_dirty = False
        self._nav_pos = 0
        self._nav_suppress = False

        # Top bar
        self.topbar = TopBar(self)
        self.addToolBar(Qt.TopToolBarArea, self._wrap_topbar())

        # Menu-bar directory: every registered screen reachable by click
        self._setup_menu_nav()

        # Central stacked widget for screens
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)

        # Hub page
        self.hub = HubPage(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.hub)
        scroll.setFrameShape(QFrame.NoFrame)
        self.stack.addWidget(scroll)

        # Screen registry: name -> widget
        self._screens = {"hub": scroll}
        self._screen_classes = {}
        self._register_all_screens()
        # Beta7 depth screens (lane 3): almanac / onboarding / player
        # editor+CSV / async MP. One registration hook; see
        # native_ui/depth_registration.py.
        try:
            from native_ui.depth_registration import register_depth_screens
            register_depth_screens(self)
        except Exception as e:
            print(f"[native] depth screens failed to register: {e}")

        # Continue latch: on_continue's own run_threaded worker has the
        # same X-close shape as season-flow's -- dialog X-closed ->
        # _on_done never fires -> worker finishes unattended. A second
        # on_continue press in that window would start an overlapping
        # simulate_day() on the same game object, so on_continue refuses
        # while this latch is set. Cleared by _on_done on the normal path
        # and by the abandon watchdog on the X-close path (same class as
        # season_flow FIX-D1).
        self._continue_worker_in_flight = False
        # Beta22 modal trap: Daily Results requested by the sim worker
        # (post_advance) is queued here and shown by
        # _refresh_after_continue AFTER the progress modal closes --
        # never exec'd as a second stacked modal over it.
        self._pending_daily_results = False
        # Lane J: close-save only when the career changed since the
        # last save (a full save encode measured ~31s under load --
        # closing an untouched career must not hang on it).
        self._career_dirty = False

        # Apply theme at the user's interface scale (a11y lane 4:
        # theme_qss existed but the unscaled sheet was always used).
        self._ui_scale = 1.0
        try:
            from native_ui.screens.settings import get_ui_scale
            self._ui_scale = get_ui_scale()
        except Exception as e:
            print(f"[native] ui scale read failed: {e}")
        self.setStyleSheet(theme_qss(self._ui_scale))

        # Keyboard shortcuts (Space, Ctrl+S, Esc, ?, 1-9)
        self._setup_keyboard_shortcuts()
        try:  # Lane C: name actions + modal clamp, app-level
            from PySide6.QtWidgets import QApplication as _QA
            from native_ui.widgets.name_actions import NameActionFilter
            self._name_filter = NameActionFilter(self, self)
            _QA.instance().installEventFilter(self._name_filter)
            self._dialog_clamp = _modal.install_dialog_clamp(_QA.instance())
        except Exception as e:
            print(f"[native] lane-c filters failed: {e}")
        # Remember window position/size (settings consumer; the toggle
        # persisted but nothing ever read it).
        try:
            from native_ui.screens.settings import get_setting
            if get_setting("ui_preferences",
                           "remember_window_positions", True):
                geo = QSettings("PuckDynasty", "PuckDynasty").value(
                    "main_window_geometry")
                if geo is not None:
                    self.restoreGeometry(geo)
        except Exception:
            _log.debug("suppressed in __init__", exc_info=True)
        # Cold-open state (beta11 lane F): without this the hub showed
        # its build-time defaults -- "CONTINUE SEASON / Ready to play /
        # 0-0-0" with every tile and Auto-advance live -- until run()
        # happened to call refresh(). A window must not lie about
        # having a career before anyone refreshes it.
        try:
            self._refresh_menu_gating()
            self.hub.refresh(self.game)
        except Exception:
            _log.debug("suppressed in __init__", exc_info=True)
        # Launch ALWAYS lands on the approved main menu (Continue
        # when a career is loaded). Root cause of hub-no-career
        # footage: stack defaulted to hub (first widget added) and
        # only run() routed to main_menu, so any direct MainWindow
        # construction / filming rig opened the empty hub banner.
        try:
            self.show_screen("main_menu")
        except Exception:
            _log.debug("suppressed main_menu launch", exc_info=True)

    def closeEvent(self, event):
        try:
            from native_ui.screens.settings import get_setting
            if get_setting("ui_preferences",
                           "remember_window_positions", True):
                QSettings("PuckDynasty", "PuckDynasty").setValue(
                    "main_window_geometry", self.saveGeometry())
        except Exception:
            _log.debug("suppressed in closeEvent", exc_info=True)
        # Lane J persist: closing the window used to lose a career
        # that was never explicitly saved ("No saves found" next
        # launch). Write/refresh the Continue save on close.
        try:
            game = getattr(self, "game", None)
            team = self._user_team()
            sm = getattr(game, "save_manager", None)
            if team is not None and sm is not None:
                fname = "Continue_%s.hm" % team.team_name.replace(" ", "_")
                cont_path = os.path.join(
                    getattr(sm, "save_directory", "saves"), fname)
                if not getattr(self, "_career_dirty", False) \
                        and os.path.exists(cont_path):
                    pass  # untouched since last save: close instantly
                elif sm.save_game(fname):
                    print(f"[native] Continue save written: {fname}")
                else:
                    print("[native] Continue save on close FAILED")
        except Exception as e:
            print(f"[native] Continue save on close failed: {e}")
        super().closeEvent(event)

    @staticmethod
    def _pyinstaller_screen_imports():
        """Static screen imports for PyInstaller's AST analysis ONLY.

        Never called: beta9 perf measured _register_all_screens
        importing all ~70 screen modules at startup (699ms of the
        1,018ms MainWindow construct). The registry below maps name
        -> (module, class) and _resolve_screen_class imports on
        first navigation. These import statements stay in the file
        so PyInstaller's module graph still bundles every screen
        module (it analyzes function bodies whether called or not).
        """
        from native_ui.screens.ahl import AhIScreen
        from native_ui.screens.analytics import AnalyticsScreen
        from native_ui.screens.awards_ceremony import AwardsCeremonyScreen
        from native_ui.screens.calendar import CalendarScreen
        from native_ui.screens.camp import CampScreen
        from native_ui.screens.captains import CaptainsScreen
        from native_ui.screens.coach_checkin import CoachCheckinScreen
        from native_ui.screens.compare import CompareScreen
        from native_ui.screens.contract_negotiation import ContractNegotiationScreen
        from native_ui.screens.contracts import ContractsScreen
        from native_ui.screens.deadline import DeadlineScreen
        from native_ui.screens.decision_journal import DecisionJournalScreen
        from native_ui.screens.development import DevelopmentScreen
        from native_ui.screens.draft import DraftScreen
        from native_ui.screens.draft_central import DraftCentralScreen
        from native_ui.screens.draft_recap import DraftRecapScreen
        from native_ui.screens.dressing_room import DressingRoomScreen
        from native_ui.screens.fa_frenzy import FaFrenzyScreen
        from native_ui.screens.fantasy_draft import FantasyDraftScreen
        from native_ui.screens.finances import FinancesScreen
        from native_ui.screens.free_agents import FreeAgentsScreen
        from native_ui.screens.gm_options import GMOptionsScreen
        from native_ui.screens.gm_relationships import GmRelationshipsScreen
        from native_ui.screens.history import HistoryScreen
        from native_ui.screens.inbox import InboxScreen
        from native_ui.screens.jersey_numbers import JerseyNumbersScreen
        from native_ui.screens.lines import LinesScreen
        from native_ui.screens.lottery import LotteryScreen
        from native_ui.screens.manager import ManagerScreen
        from native_ui.screens.media_center import MediaCenterScreen
        from native_ui.screens.morale import MoraleScreen
        from native_ui.screens.multiplayer import MultiplayerScreen
        from native_ui.screens.news import NewsScreen
        from native_ui.screens.offer_sheets import OfferSheetsScreen
        from native_ui.screens.offseason_programs import OffseasonProgramsScreen
        from native_ui.screens.player_profile import PlayerProfileScreen
        from native_ui.screens.playoffs import PlayoffsScreen
        from native_ui.screens.practice_center import PracticeCenterScreen
        from native_ui.screens.records import RecordsScreen
        from native_ui.screens.recall_picker import RecallPickerScreen
        from native_ui.screens.replay import ReplayScreen
        from native_ui.screens.roster import RosterScreen
        from native_ui.screens.save import SaveScreen
        from native_ui.screens.schedule import ScheduleScreen
        from native_ui.screens.scouting import ScoutingScreen
        from native_ui.screens.season_flow import SeasonFlowScreen
        from native_ui.screens.season_goals import SeasonGoalsScreen
        from native_ui.screens.season_meeting import SeasonMeetingScreen
        from native_ui.screens.season_summary import SeasonSummaryScreen
        from native_ui.screens.season_wrapped import SeasonWrappedScreen
        from native_ui.screens.settings import SettingsScreen
        from native_ui.screens.setup import SetupScreen
        from native_ui.screens.shortlist import ShortlistScreen
        from native_ui.screens.shot_chart_viewer import ShotChartViewerScreen
        from native_ui.screens.staff import StaffScreen
        from native_ui.screens.staff_detail import StaffDetailScreen
        from native_ui.screens.standings import StandingsScreen
        from native_ui.screens.stats import StatsScreen
        from native_ui.screens.tactics import TacticsScreen
        from native_ui.screens.team import TeamScreen
        from native_ui.screens.team_analytics import TeamAnalyticsScreen
        from native_ui.screens.trade_block import TradeBlockScreen
        from native_ui.screens.trades import TradesScreen
        from native_ui.screens.waivers import WaiversScreen
        from native_ui.screens.watch import WatchScreen
        from native_ui.screens.systems_clutch import SystemsClutchScreen
        from native_ui.screens.systems_circumstance import SystemsCircumstanceScreen
        from native_ui.screens.systems_discipline import SystemsDisciplineScreen
        from native_ui.screens.systems_rivalry import SystemsRivalryScreen
        from native_ui.screens.systems_deployment import SystemsDeploymentScreen
        from native_ui.screens.systems_condition import SystemsConditionScreen


    def _register_all_screens(self):
        """Register name -> (module, class) for lazy import+instantiate.

        Registration order matches the original single literal.
        """
        def _club_screens():
            """Club screen name -> class map."""
            return {
                "roster": ("native_ui.screens.roster", "RosterScreen"),
                "player": ("native_ui.screens.player_profile", "PlayerProfileScreen"),
                "lines": ("native_ui.screens.lines", "LinesScreen"),
                "setup": ("native_ui.screens.setup", "SetupScreen"),
                "main_menu": ("native_ui.screens.main_menu", "MainMenuScreen"),
                "multiplayer": ("native_ui.screens.multiplayer", "MultiplayerScreen"),
                "practice_center": ("native_ui.screens.practice_center", "PracticeCenterScreen"),
                "camp": ("native_ui.screens.camp", "CampScreen"),
                "captains": ("native_ui.screens.captains", "CaptainsScreen"),
                "staff": ("native_ui.screens.staff", "StaffScreen"),
                "staff_detail": ("native_ui.screens.staff_detail", "StaffDetailScreen"),
                "contracts": ("native_ui.screens.contracts", "ContractsScreen"),
                "morale": ("native_ui.screens.morale", "MoraleScreen"),
                "development": ("native_ui.screens.development", "DevelopmentScreen"),
                "tactics": ("native_ui.screens.tactics", "TacticsScreen"),
                "season_goals": ("native_ui.screens.season_goals", "SeasonGoalsScreen"),
                "offseason_programs": ("native_ui.screens.offseason_programs", "OffseasonProgramsScreen"),
                "jersey_numbers": ("native_ui.screens.jersey_numbers", "JerseyNumbersScreen"),
                "gm_options": ("native_ui.screens.gm_options", "GMOptionsScreen"),
                "gm_relationships": ("native_ui.screens.gm_relationships", "GmRelationshipsScreen"),
                "decision_journal": ("native_ui.screens.decision_journal", "DecisionJournalScreen"),
            }
        def _transactions_screens():
            """Transactions screen name -> class map."""
            return {
                "trades": ("native_ui.screens.trades", "TradesScreen"),
                "free_agents": ("native_ui.screens.free_agents", "FreeAgentsScreen"),
                "waivers": ("native_ui.screens.waivers", "WaiversScreen"),
                "offer_sheets": ("native_ui.screens.offer_sheets", "OfferSheetsScreen"),
                "trade_block": ("native_ui.screens.trade_block", "TradeBlockScreen"),
                "deadline": ("native_ui.screens.deadline", "DeadlineScreen"),
            }
        def _league_screens():
            """League screen name -> class map."""
            return {
                "standings": ("native_ui.screens.standings", "StandingsScreen"),
                "stats": ("native_ui.screens.stats", "StatsScreen"),
                "schedule": ("native_ui.screens.schedule", "ScheduleScreen"),
                "playoffs": ("native_ui.screens.playoffs", "PlayoffsScreen"),
                "draft": ("native_ui.screens.draft", "DraftScreen"),
                "draft_central": ("native_ui.screens.draft_central", "DraftCentralScreen"),
                "draft_recap": ("native_ui.screens.draft_recap", "DraftRecapScreen"),
                "lottery": ("native_ui.screens.lottery", "LotteryScreen"),
                "history": ("native_ui.screens.history", "HistoryScreen"),
                "season_summary": ("native_ui.screens.season_summary", "SeasonSummaryScreen"),
                "season_wrapped": ("native_ui.screens.season_wrapped", "SeasonWrappedScreen"),
                "awards_ceremony": ("native_ui.screens.awards_ceremony", "AwardsCeremonyScreen"),
                "ahl": ("native_ui.screens.ahl", "AhIScreen"),
                "calendar": ("native_ui.screens.calendar", "CalendarScreen"),
                "team": ("native_ui.screens.team", "TeamScreen"),
                "team_analytics": ("native_ui.screens.team_analytics", "TeamAnalyticsScreen"),
                "inbox": ("native_ui.screens.inbox", "InboxScreen"),
                "news": ("native_ui.screens.news", "NewsScreen"),
                "finances": ("native_ui.screens.finances", "FinancesScreen"),
                "settings": ("native_ui.screens.settings", "SettingsScreen"),
                "save": ("native_ui.screens.save", "SaveScreen"),
                "watch": ("native_ui.screens.watch", "WatchScreen"),
                "replay": ("native_ui.screens.replay", "ReplayScreen"),
                "recall_picker": ("native_ui.screens.recall_picker", "RecallPickerScreen"),
                "compare": ("native_ui.screens.compare", "CompareScreen"),
                "coach_checkin": ("native_ui.screens.coach_checkin", "CoachCheckinScreen"),
                "manager": ("native_ui.screens.manager", "ManagerScreen"),
                "fa_frenzy": ("native_ui.screens.fa_frenzy", "FaFrenzyScreen"),
                "fantasy_draft": ("native_ui.screens.fantasy_draft", "FantasyDraftScreen"),
                "scouting": ("native_ui.screens.scouting", "ScoutingScreen"),
                "season_flow": ("native_ui.screens.season_flow", "SeasonFlowScreen"),
                "season_meeting": ("native_ui.screens.season_meeting", "SeasonMeetingScreen"),
                "contract_negotiation": ("native_ui.screens.contract_negotiation", "ContractNegotiationScreen"),
                "dressing_room": ("native_ui.screens.dressing_room", "DressingRoomScreen"),
                "media_center": ("native_ui.screens.media_center", "MediaCenterScreen"),
                "records": ("native_ui.screens.records", "RecordsScreen"),
                "shortlist": ("native_ui.screens.shortlist", "ShortlistScreen"),
                "shot_chart_viewer": ("native_ui.screens.shot_chart_viewer", "ShotChartViewerScreen"),
                "analytics": ("native_ui.screens.analytics", "AnalyticsScreen"),
            }
        def _systems_screens():
            """Systems screen name -> class map."""
            return {
                "systems_clutch": ("native_ui.screens.systems_clutch", "SystemsClutchScreen"),
                "systems_circumstance": ("native_ui.screens.systems_circumstance", "SystemsCircumstanceScreen"),
                "systems_discipline": ("native_ui.screens.systems_discipline", "SystemsDisciplineScreen"),
                "systems_rivalry": ("native_ui.screens.systems_rivalry", "SystemsRivalryScreen"),
                "systems_deployment": ("native_ui.screens.systems_deployment", "SystemsDeploymentScreen"),
                "systems_condition": ("native_ui.screens.systems_condition", "SystemsConditionScreen"),
            }
        _registry = {}
        for _group in (_club_screens(), _transactions_screens(),
                       _league_screens(), _systems_screens()):
            _registry.update(_group)


        for name, cls in _registry.items():
            try:
                self._screen_classes[name] = cls
            except Exception as e:
                _nav_error(f"[nav] failed to register {name}: {e}")

    def register_screen(self, name, screen_class):
        """Register a screen class (or (module, class) lazy pair)."""
        self._screen_classes[name] = screen_class

    def _resolve_screen_class(self, name):
        """Import a lazily-registered screen class on first use."""
        entry = self._screen_classes.get(name)
        if isinstance(entry, tuple):
            import importlib
            cls = getattr(importlib.import_module(entry[0]), entry[1])
            self._screen_classes[name] = cls
            return cls
        return entry

    def _post_refresh(self, inner):
        """Fit tables + accessible names once, after refresh rebuild."""
        for meth in ("_fit_tables", "_name_controls"):
            fn = getattr(inner, meth, None)
            if callable(fn):
                try:
                    fn()
                except Exception:
                    _log.debug("suppressed in _post_refresh", exc_info=True)

    # --- Navigation ---
    # Centralized section<->screen mapping. show_section() maps section
    # names to screens; _SCREEN_TO_SECTION is the reverse for updating
    # the topbar when navigating directly via show_screen().
    # Canonical topbar sections (uppercase) map to their default screens.
    _SECTION_MAP = {
        "CLUB": "team",
        "FRONT OFFICE": "staff",
        "LEAGUE": "standings",
        "TRANSACTIONS": "trades",
        "FINANCES": "finances",
        "SYSTEMS": "systems_clutch",
    }
    # Lowercase aliases for convenient navigation (not topbar sections).
    _SCREEN_ALIASES = {
        "hub": "hub",
        "roster": "roster",
        "lines": "lines",
        "team": "team",
        "league": "standings",
        "transactions": "trades",
        "inbox": "inbox",
    }

    _SCREEN_SECTION = {
        "team": "CLUB", "roster": "CLUB", "player": "CLUB", "lines": "CLUB",
        "practice_center": "CLUB", "camp": "CLUB", "captains": "CLUB",
        "tactics": "CLUB", "morale": "CLUB", "development": "CLUB",
        "dressing_room": "CLUB", "coach_checkin": "CLUB", "ahl": "CLUB",
        "jersey_numbers": "CLUB", "offseason_programs": "CLUB",
        "staff": "FRONT OFFICE", "staff_detail": "FRONT OFFICE",
        "contracts": "FRONT OFFICE", "contract_negotiation": "FRONT OFFICE",
        "scouting": "FRONT OFFICE", "shortlist": "FRONT OFFICE",
        "recall_picker": "FRONT OFFICE", "decision_journal": "FRONT OFFICE",
        "standings": "LEAGUE", "stats": "LEAGUE", "schedule": "LEAGUE",
        "playoffs": "LEAGUE", "calendar": "LEAGUE", "history": "LEAGUE",
        "records": "LEAGUE", "season_summary": "LEAGUE",
        "season_wrapped": "LEAGUE",
        "awards_ceremony": "LEAGUE", "news": "LEAGUE",
        "media_center": "LEAGUE", "shot_chart_viewer": "LEAGUE",
        "draft": "LEAGUE", "draft_central": "LEAGUE",
        "draft_recap": "LEAGUE", "lottery": "LEAGUE", "watch": "LEAGUE",
        "replay": "LEAGUE", "team_analytics": "LEAGUE",
        "trades": "TRANSACTIONS", "trade_block": "TRANSACTIONS",
        "waivers": "TRANSACTIONS", "free_agents": "TRANSACTIONS",
        "offer_sheets": "TRANSACTIONS", "fa_frenzy": "TRANSACTIONS",
        "deadline": "TRANSACTIONS", "fantasy_draft": "TRANSACTIONS",
        "finances": "FINANCES", "analytics": "FINANCES",
        "gm_options": "FINANCES", "manager": "FINANCES",
        "gm_relationships": "FINANCES", "season_goals": "FINANCES",
        "season_meeting": "FINANCES", "compare": "FINANCES",
        "systems_clutch": "SYSTEMS", "systems_circumstance": "SYSTEMS",
        "systems_discipline": "SYSTEMS", "systems_rivalry": "SYSTEMS",
        "systems_deployment": "SYSTEMS", "systems_condition": "SYSTEMS",
        "season_flow": "SYSTEMS",
    }

    # Breadcrumb display names where title-casing the screen id lies
    # or reads badly (season_meeting is the coach meeting to the user).
    _SCREEN_LABELS = {
        "hub": "HUB", "main_menu": "MAIN MENU", "setup": "SETUP",
        "save": "SAVE / LOAD", "settings": "SETTINGS",
        "inbox": "INBOX", "season_meeting": "COACH MEETING",
        "captains": "CAPTAINS", "gm_options": "GM OPTIONS",
        "gm_relationships": "GM RELATIONS", "ahl": "AHL AFFILIATE",
        "recall_picker": "CALL-UPS", "player": "PLAYER",
        "team": "TEAM", "stats": "TEAM STATS",
        "practice_center": "PRACTICE", "season_goals": "SEASON GOALS",
        "offseason_programs": "OFFSEASON",
        "jersey_numbers": "JERSEY NUMBERS",
        "fantasy_draft": "FANTASY DRAFT", "draft": "ENTRY DRAFT",
        "draft_central": "DRAFT CENTRAL",
        "free_agents": "FREE AGENCY", "trade_block": "TRADE BLOCK",
        "season_flow": "SEASON FLOW", "coach_checkin": "COACH CHECK-IN",
    }

    @classmethod
    def _breadcrumb_for(cls, screen_name):
        """(section, screen label) for the topbar breadcrumb."""
        label = cls._SCREEN_LABELS.get(
            screen_name,
            str(screen_name or "hub").replace("_", " ").upper())
        section = cls._section_for_screen(screen_name)
        if section and label == section:
            section = None
        return section, label

    @classmethod
    def _section_for_screen(cls, screen_name):
        """Topbar section for a screen (Lane C: all screens, was 6)."""
        return cls._SCREEN_SECTION.get(screen_name)

    @classmethod
    def _resolve_screen_name(cls, name):
        """Resolve a section name or alias to a screen name."""
        if name in cls._SECTION_MAP:
            return cls._SECTION_MAP[name]
        if name in cls._SCREEN_ALIASES:
            return cls._SCREEN_ALIASES[name]
        # Assume it's already a screen name
        return name

    def show_screen(self, name, _context=None):
        """Navigate to a registered screen, instantiating on first use.

        Lane C: records back/forward history with player/team context.
        """
        name = self._resolve_screen_name(name)
        # Records is a redirect to Stats/Records tab. Pushing "records"
        # then redirecting to "stats" trapped Back: back landed on the
        # records entry, which re-redirected to stats (looked dead).
        # Route straight to stats with a records context; one entry.
        if name == "records":
            self.show_screen("stats", _context=("records", None))
            self._focus_records_tab()
            return
        # Pre-career guard (beta11 lane F): menus grey these out, but
        # topbar sections, number-key shortcuts and hub tiles reached
        # empty/broken screens with no club loaded. One guard at the
        # navigation choke point covers every route; the player lands
        # on the wizard that fixes it, with the reason in the status
        # bar. Back/forward restore is exempt (_nav_suppress) so
        # history never rewrites itself.
        if name == "hub" and not self._user_team():
            # Empty hub is not a landing place: boot/Continue/HOME
            # without a career belong on the approved main menu.
            name = "main_menu"
        if (name not in self._PRE_CAREER_SCREENS
                and not getattr(self, "_nav_suppress", False)
                and not self._user_team()):
            try:
                self.statusBar().showMessage(
                    "Start or load a career first — pick your club "
                    "in the Setup Wizard.", 5000)
            except Exception:
                _log.debug("suppressed in show_screen", exc_info=True)
            if name != "setup":
                self.show_screen("setup")
            return
        # Validate BEFORE touching history/topbar: unknown or
        # un-creatable screens used to be pushed to history with the
        # topbar switched while the old screen stayed up silently.
        if name not in self._screens and name not in self._screen_classes:
            _nav_error(f"[nav] unknown screen: {name}")
            try:
                self.statusBar().showMessage(
                    f"Screen '{name}' is not available in this build.", 5000)
            except Exception:
                _log.debug("suppressed in show_screen", exc_info=True)
            return
        if not getattr(self, "_nav_suppress", False):
            hist = getattr(self, "_nav_history", None)
            if hist is not None:
                cur = hist[self._nav_pos] if hist else None
                if cur != (name, _context):
                    del hist[self._nav_pos + 1:]
                    hist.append((name, _context))
                    if len(hist) > 100:
                        hist.pop(0)
                    self._nav_pos = len(hist) - 1
                self._sync_nav_buttons()
        # Keep the topbar selection in sync with direct navigation.
        # Always call set_active: _section_for_screen returns None for
        # section-less screens (hub, roster, inbox, lines), and
        # set_active(None) unchecks every button, so a section-less
        # screen never leaves a stale topbar selection behind.
        self._current_screen = name
        try:
            if hasattr(self, "topbar"):
                self.topbar.set_active(self._section_for_screen(name),
                                       screen=name)
                self.topbar.set_main_menu_mode(name == "main_menu")
                self.topbar.set_breadcrumb(*self._breadcrumb_for(name))
                # Career state may have changed since the last
                # refresh() (load/new career routes land here):
                # re-gate so INBOX/SAVE/GAME appear exactly when a
                # career exists, not whenever refresh() next runs.
                self.topbar.refresh_gating(bool(getattr(
                    getattr(self, "game", None), "user_team", None)))
        except Exception:
            _log.debug("suppressed in show_screen", exc_info=True)
        # Beta9 perf: _navigating suppresses BaseScreen.showEvent's
        # fit/name subtree walks; they run once after refresh below.
        # _defer_refresh_for (set by show_player/open_team/trade)
        # skips this refresh because the caller immediately calls
        # set_player/set_team/set_teams, which refreshes with the new
        # context -- the old flow rebuilt the screen twice per click.
        defer = getattr(self, "_defer_refresh_for", None) == name
        self._defer_refresh_for = None
        self._navigating = True
        try:
            if name in self._screens:
                self.stack.setCurrentWidget(self._screens[name])
                widget = self._screens[name]
                inner = widget.widget() if hasattr(widget, "widget") else widget
                if not defer and hasattr(inner, "refresh"):
                    try:
                        inner.refresh()
                    except Exception as e:
                        _nav_error(f"[nav] refresh {name} failed: {e}")
                if not defer:
                    self._post_refresh(inner)
                return
            # Lazy instantiate (importing the screen module on first use)
            cls = self._resolve_screen_class(name)
            if cls:
                try:
                    screen = cls(self.game, self)
                    scroll = QScrollArea()
                    scroll.setWidgetResizable(True)
                    scroll.setWidget(screen)
                    scroll.setFrameShape(QFrame.NoFrame)
                    self._screens[name] = scroll
                    self.stack.addWidget(scroll)
                    self.stack.setCurrentWidget(scroll)
                    if not defer and hasattr(screen, "refresh"):
                        screen.refresh()
                    if not defer:
                        self._post_refresh(screen)
                except Exception as e:
                    _nav_error(f"[nav] failed to create screen {name}: {e}")
                    try:
                        self.statusBar().showMessage(
                            f"Screen '{name}' failed to load.", 5000)
                    except Exception:
                        _log.debug("suppressed in show_screen", exc_info=True)
                    # Roll back: history/topbar must keep describing the
                    # screen actually on display.
                    if not getattr(self, "_nav_suppress", False):
                        hist = getattr(self, "_nav_history", None)
                        if hist and self._nav_pos == len(hist) - 1 \
                                and hist[self._nav_pos][0] == name:
                            hist.pop()
                            self._nav_pos = max(0, len(hist) - 1)
                        self._sync_nav_buttons()
                        cur = hist[self._nav_pos][0] if hist else "hub"
                        try:
                            self.topbar.set_active(
                                self._section_for_screen(cur),
                                screen=cur)
                            self.topbar.set_main_menu_mode(
                                cur == "main_menu")
                            self.topbar.set_breadcrumb(
                                *self._breadcrumb_for(cur))
                        except Exception:
                            _log.debug("suppressed in show_screen", exc_info=True)

        finally:
            self._navigating = False

    def show_player(self, player):
        """Open a player profile. Used by roster double-click, context menus."""
        self._defer_refresh_for = "player"
        self.show_screen("player", _context=("player", player))
        scroll = self._screens.get("player")
        if scroll and hasattr(scroll, "widget"):
            inner = scroll.widget()
            if hasattr(inner, "set_player"):
                inner.set_player(player)
                self._post_refresh(inner)

    def open_player(self, player):
        """Alias for show_player (some screens call this)."""
        self.show_player(player)

    def open_team(self, team_name):
        """Open a team overview page."""
        self._defer_refresh_for = "team"
        self.show_screen("team", _context=("team", team_name))
        scroll = self._screens.get("team")
        if scroll and hasattr(scroll, "widget"):
            inner = scroll.widget()
            if hasattr(inner, "set_team"):
                inner.set_team(team_name)
                self._post_refresh(inner)

    def _focus_records_tab(self):
        scroll = self._screens.get("stats")
        stats = scroll.widget() if scroll is not None \
            and hasattr(scroll, "widget") else None
        tabs = getattr(stats, "tabs", None)
        if tabs is not None:
            for i in range(tabs.count()):
                if "record" in tabs.tabText(i).lower():
                    tabs.setCurrentIndex(i)
                    break

    def open_trade_center(self, player=None, team_name=None):
        """Open Trade Center preselected to a player/team (name-menu
        "Open in Trade Center" used to just open the screen)."""
        self._defer_refresh_for = "trades"
        self.show_screen("trades")
        scroll = self._screens.get("trades")
        inner = scroll.widget() if scroll is not None \
            and hasattr(scroll, "widget") else None
        if inner is None or not hasattr(inner, "set_teams"):
            return
        try:
            pid = getattr(player, "id", None) if player is not None else None
            inner.set_teams(team_name or "", pid)
            self._post_refresh(inner)
        except Exception as e:
            print(f"[native] trade preselect failed: {e}")

    def open_setup_with_team(self, team_name):
        """Club-strip quick-start: setup wizard, that club already
        selected on Choose Team (menu chips used to be dead labels).
        show_screen first -- its refresh repopulates the team list --
        then preselect, so the refresh cannot reset the pick."""
        self.show_screen("setup")
        scroll = self._screens.get("setup")
        inner = scroll.widget() if scroll is not None \
            and hasattr(scroll, "widget") else None
        preselect = getattr(inner, "preselect_team", None)
        if callable(preselect):
            try:
                preselect(team_name)
            except Exception as e:
                print(f"[native] setup preselect failed: {e}")

    def invalidate_name_index(self):
        """Name index cache: invalidate() existed but was never called,
        so trades/signings/new careers resolved against a stale pool
        for up to 30s. Call after anything that moves players."""
        try:
            nf = getattr(self, "_name_filter", None)
            if nf is not None:
                nf.invalidate()
        except Exception:
            _log.debug("suppressed in invalidate_name_index", exc_info=True)

    # -- Lane C back/forward -------------------------------------------
    def _sync_nav_buttons(self):
        try:
            self.topbar.back_btn.setEnabled(self._nav_pos > 0)
            self.topbar.fwd_btn.setEnabled(
                self._nav_pos < len(self._nav_history) - 1)
        except Exception:
            _log.debug("suppressed in _sync_nav_buttons", exc_info=True)

    def _restore_nav(self, entry):
        name, context = entry
        self._nav_suppress = True
        try:
            # Beta9 perf: show_player/open_team navigate themselves;
            # the old flow showed+refreshed the screen, then showed+
            # refreshed it again with context (double rebuild on Back).
            if context and context[0] == "player":
                self.show_player(context[1])
            elif context and context[0] == "team":
                self.open_team(context[1])
            else:
                self.show_screen(name, _context=context)
                if context and context[0] == "records":
                    self._focus_records_tab()
        finally:
            self._nav_suppress = False
        self._sync_nav_buttons()

    def apply_ui_scale(self, scale):
        """Live-apply interface scale (Settings > Interface)."""
        try:
            self._ui_scale = max(0.8, min(2.0, float(scale)))
        except (TypeError, ValueError):
            self._ui_scale = 1.0
        self.setStyleSheet(theme_qss(self._ui_scale))
        # Re-show current screen so scale-aware fixed heights refresh.
        try:
            cur = self.stack.currentWidget()
            inner = cur.widget() if hasattr(cur, "widget") else cur
            hook = getattr(inner, "_apply_scale_heights", None)
            if callable(hook):
                hook()
        except Exception as e:
            print(f"[native] ui scale height refresh failed: {e}")

    def go_back(self):
        if getattr(self, "_nav_pos", 0) > 0:
            self._nav_pos -= 1
            self._restore_nav(self._nav_history[self._nav_pos])
            return True
        return False

    def go_forward(self):
        if self._nav_pos < len(self._nav_history) - 1:
            self._nav_pos += 1
            self._restore_nav(self._nav_history[self._nav_pos])
            return True
        return False

    def mousePressEvent(self, event):
        try:
            if event.button() == Qt.BackButton:
                self.go_back(); return
            if event.button() == Qt.ForwardButton:
                self.go_forward(); return
        except Exception:
            _log.debug("suppressed in mousePressEvent", exc_info=True)
        super().mousePressEvent(event)

    def _wrap_topbar(self):
        from PySide6.QtWidgets import QToolBar
        tb = QToolBar()
        tb.setMovable(False)
        tb.addWidget(self.topbar)
        tb.setStyleSheet("QToolBar { border: none; padding: 0; margin: 0; }")
        return tb

    def show_section(self, name):
        self.topbar.set_active(name)
        screen = self._resolve_screen_name(name)
        self.show_screen(screen)

    def show_inbox(self):
        self.show_screen("inbox")

    def _user_team(self):
        """The one user-team resolution: inner GM wins, wrapper mirror
        second. Guards used to read game.user_team only, so a Boston
        load into the GM with a stale Toronto wrapper mirror landed
        Continue/nav on Toronto (or bounced to setup)."""
        game = getattr(self, "game", None)
        gm = getattr(game, "game_manager", None) or game
        return (getattr(gm, "user_team", None)
                or getattr(game, "user_team", None))

    def go_home(self):
        """Executive HOME: hub with a career, approved menu without."""
        self.show_screen("hub" if self._user_team() else "main_menu")

    def save_game(self):
        try:
            if self.game and hasattr(self.game, "save_manager"):
                if self.game.save_manager.save_game():
                    self._career_dirty = False
        except Exception as e:
            print(f"[native] save failed: {e}")

    def on_tile_click(self, title):
        # Map hub tile titles to screens (titles are uppercase)
        tile_map = {
            "RECORD": "standings",
            "DIVISION": "standings",
            "STREAK": "schedule",
            "CAP SPACE": "finances",
            "NEXT GAME": "schedule",
            "TOP SCORER": "stats",
            "INJURIES": "roster",
            "MORALE": "morale",
        }
        screen = tile_map.get(title, "hub")
        self.show_screen(screen)

    def on_continue(self):
        """Direct Python call -- no HTTP round-trip.

        The day simulation runs in a worker thread via run_threaded so the
        UI stays responsive (progress dialog with cancel). _ui_notify calls
        from the worker are marshaled to the UI thread automatically.
        """
        if not self.game:
            return
        if self._user_team() is None:
            # Continue with no career: approved main menu (Continue
            # card / Load / New live there), never a setup redirect
            # that reads as the save load having failed.
            try:
                self.statusBar().showMessage(
                    "No career loaded — Continue, Load or New Game "
                    "from the main menu.", 5000)
            except Exception:
                pass
            self.show_screen("main_menu")
            return
        # Race guard: a season-flow quick advance / automation may still be
        # running its worker thread after its progress dialog was closed.
        # Starting a second simulate_day() worker on the same game object
        # would corrupt league state -- refuse instead of overlapping.
        # The season-flow screen is lazily instantiated, so absence from
        # _screens means no background sim is running.
        busy = False
        try:
            _sf_wrapper = getattr(self, "_screens", {}).get("season_flow")
            _sf_inner = (_sf_wrapper.widget()
                         if hasattr(_sf_wrapper, "widget") else None)
            busy = (_sf_inner is not None
                    and hasattr(_sf_inner, "is_background_sim_running")
                    and _sf_inner.is_background_sim_running())
        except Exception as e:
            print(f"[native] season-flow busy check failed: {e}")
        if busy:
            self._notify_info(
                "Simulation in progress",
                "Simulation in progress -- please wait for it to finish "
                "before continuing.")
            return
        # Own-worker guard: on_continue's progress dialog is window-modal,
        # so a second press is blocked while it is visible -- but X-closing
        # it leaves the worker running unattended (run_threaded's _poll
        # returns early and _on_done never fires) while the shortcut and
        # hero click become pressable again. Refuse until the first worker
        # reports done; the latch is cleared by _on_done on the normal path
        # and reclaimed by the abandon watchdog below on the X-close path.
        if self._continue_worker_in_flight:
            self._notify_info(
                "Simulation in progress",
                "Simulation in progress -- please wait for it to finish "
                "before continuing.")
            return
        try:
            label, blockers = self.game.get_continue_state()
            if blockers:
                self.show_blockers(blockers)
                return
            # Fallback save before the sim (standard pattern). NOTE: a single
            # day is not a heavy sim, so the ask_heavy_sim confirmation gate
            # is deliberately NOT applied here -- gating every Continue
            # click would contradict mainline UX and no-op under automation.
            try:
                from native_ui.dialogs.sim_progress import (
                    run_threaded, create_fallback_save)
            except Exception as e:
                print(f"[native] sim progress import failed: {e}")
                # Fall back to synchronous sim if the dialog is unavailable.
                if hasattr(self.game, "simulate_day"):
                    self.game.simulate_day()
                self._refresh_after_continue()
                return

            create_fallback_save(self.game, "continue")

            # Worker completion channel (mirrors season_flow FIX-D1): the
            # worker always reports done in a finally, even when _on_done
            # never fires because the user X-closed the progress dialog.
            _continue_done = [False]

            def _do_sim(cancel_event, progress):
                # Runs OFF the UI thread. Must not touch widgets.
                try:
                    if hasattr(self.game, "simulate_day"):
                        self.game.simulate_day()
                finally:
                    _continue_done[0] = True

            def _on_done(cancelled, error):
                # Runs ON the UI thread. Fires on the normal path only --
                # never after an X-close; then _poll_continue_abandon owns
                # the reclaim (silent, no dialogs).
                self._continue_worker_in_flight = False
                if error is not None:
                    print(f"[native] continue failed: {error}")
                    self._pending_daily_results = False
                elif cancelled:
                    self._pending_daily_results = False
                else:
                    self._refresh_after_continue()

            # For a single day the sim is usually fast; run_threaded handles
            # both fast and slow cases with a responsive progress dialog.
            self._continue_worker_in_flight = True
            try:
                _continue_dlg = run_threaded(
                    self, "Simulating day...", _do_sim,
                    on_done=_on_done, status="Simulating day...")
            except Exception:
                # Never leave the latch set on a synchronous start failure
                # (the outer except swallows it) -- that would brick Continue.
                self._continue_worker_in_flight = False
                raise
            # Abandon watchdog (same class as season_flow FIX-D1): if the
            # user X-closes the progress dialog, run_threaded's _poll
            # returns early and _on_done never fires. Reclaim the latch
            # once the worker reports done, with a silent refresh so the
            # UI reflects the day that was simulated unattended.
            def _poll_continue_abandon():
                try:
                    if not self._continue_worker_in_flight:
                        return
                    if (_continue_done[0]
                            and getattr(_continue_dlg, "_closed", False)):
                        # Worker finished but the dialog is gone without
                        # _on_done having fired -> abandoned: reclaim.
                        self._continue_worker_in_flight = False
                        try:
                            # Abandoned: silent reclaim, no dialogs --
                            # drop queued Daily Results with it.
                            self._refresh_after_continue(
                                show_daily=False)
                        except Exception:
                            _log.debug("suppressed in _poll_continue_abandon", exc_info=True)
                        return
                    QTimer.singleShot(100, _poll_continue_abandon)
                except Exception:
                    _log.debug("suppressed in _poll_continue_abandon", exc_info=True)
            QTimer.singleShot(100, _poll_continue_abandon)
        except Exception as e:
            print(f"[native] continue failed: {e}")

    def _refresh_after_continue(self, show_daily=True):
        """Refresh the current screen after a day sim completes.

        The stack holds QScrollArea wrappers (no refresh method), so
        the old check always fell through to refreshing the hub --
        whatever screen was actually showing stayed stale after
        Continue. Unwrap, refresh it, and refresh the hub too.
        """
        self._career_dirty = True  # lane J close-save gate
        self.invalidate_name_index()
        try:
            current = self.stack.currentWidget() \
                if hasattr(self, "stack") else None
            inner = current.widget() if current is not None \
                and hasattr(current, "widget") else current
            if inner is not None and hasattr(inner, "refresh"):
                if inner is getattr(self, "hub", None):
                    inner.refresh(self.game)
                else:
                    inner.refresh()
                    if hasattr(self, "hub"):
                        self.hub.refresh(self.game)
            elif hasattr(self, "hub"):
                self.hub.refresh(self.game)
        except Exception as e:
            print(f"[native] refresh after continue failed: {e}")
        # Queued Daily Results first (single modal, progress already
        # closed by run_threaded before _on_done): the user dismisses
        # results, THEN Wrapped/auto-continue may proceed. Auto-chain
        # firing before dismissal read in footage as the results
        # dialog's own button advancing another day.
        if show_daily:
            self._flush_pending_daily_results()
        else:
            self._pending_daily_results = False
        # Beta11 lane L: season-end Wrapped prompt (guarded,
        # dismissible, once per archived season).
        try:
            from native_ui.screens.season_wrapped import (
                maybe_prompt_season_wrapped)
            maybe_prompt_season_wrapped(self)
        except Exception as e:
            print(f"[native] season wrapped prompt failed: {e}")
        self._maybe_auto_continue()

    def _user_game_today(self):
        try:
            gm = getattr(self.game, "game_manager", None) or self.game
            team = getattr(gm, "user_team", None)
            tname = getattr(team, "team_name", "") or ""
            today = getattr(gm, "current_date", None)
            league = getattr(gm, "league", None)
            for g in getattr(league, "schedule", None) or []:
                if isinstance(g, (tuple, list)) and len(g) >= 3:
                    gd, home, away = g[0], g[1], g[2]
                    hn = home if isinstance(home, str) else getattr(
                        home, "team_name", "")
                    an = away if isinstance(away, str) else getattr(
                        away, "team_name", "")
                    if gd == today and tname in (hn, an):
                        return True
            return False
        except Exception:
            return True  # unknown: don't chain

    def _maybe_auto_continue(self):
        """Auto-continue through non-game days (settings consumer):
        chain Continue until the user's next game day or a blocker,
        capped so a broken schedule can't loop forever."""
        try:
            from native_ui.screens.settings import get_setting
            if not get_setting("simulation",
                               "auto_continue_non_game_days", False):
                self._auto_chain_left = 0
                return
            left = getattr(self, "_auto_chain_left", None)
            if left is None:
                left = self._auto_chain_left = 14
            if left <= 0 or self._user_game_today():
                self._auto_chain_left = 14
                self._auto_chain_active = False
                return
            _label, blockers = self.game.get_continue_state()
            if blockers:
                self._auto_chain_left = 14
                self.show_blockers(blockers)
                return
            self._auto_chain_left = left - 1
            self._auto_chain_active = True
            QTimer.singleShot(50, self.on_continue)
        except Exception as e:
            print(f"[native] auto-continue failed: {e}")

    # --- GameManager._ui_notify dispatch (Priority 1 bug #4) ---
    # GameManager routes every UI notification through _ui_notify(kind, ...).
    # The base implementation is `pass` and MainWindow never overrode it, so
    # all 37 call sites silently dropped their notifications (contract
    # results, post-advance landing, blockers, info/warning/error popups,
    # open_screen requests, ...). This override is the root-cause fix:
    # every kind is dispatched to the native UI instead of vanishing.
    #
    # Kinds that expect a return value: "ask_game_mode" ('quick'/'watch'),
    # "game_day_bundle" (bool, was-opened).
    #
    # Thread-safety: simulate_day() may run in a worker thread (via
    # run_threaded in on_continue). _ui_notify handlers show modals and
    # navigate screens, which MUST run on the UI thread. When called from
    # a worker, marshal to the UI thread and block for the result.
    def _ui_notify(self, kind, *args, **kwargs):
        """Dispatch a GameManager notification to the native UI."""
        try:
            from PySide6.QtCore import QThread
            from PySide6.QtWidgets import QApplication
            app = QApplication.instance()
            ui_thread = app.thread() if app is not None else None
            if (ui_thread is not None
                    and QThread.currentThread() != ui_thread):
                return self._ui_notify_from_worker(kind, *args, **kwargs)
        except Exception:
            _log.debug("suppressed in _ui_notify", exc_info=True)
        return self._ui_notify_on_ui_thread(kind, *args, **kwargs)

    def _ui_notify_from_worker(self, kind, *args, **kwargs):
        """Marshal a _ui_notify call from a worker thread to the UI thread.

        Root-cause fix for the ship-blocker deadlock: the previous code
        used ``QTimer.singleShot(0, cb)`` here, but that static creates
        its timer on the *calling* thread -- a worker thread with no Qt
        event loop -- so the callback never fired and the ``done.wait()``
        below blocked forever (any worker-thread ``simulate_day()`` hung
        on its first ``_set_continue_feedback`` notify).

        This emits ``_ui_notify_signal`` instead. Qt posts the emission
        to the UI thread's event loop (Qt.QueuedConnection -- nested
        modal-dialog loops deliver it too), the ``_on_ui_notify_request``
        slot runs the real handler there and answers through the
        request's event. The UI thread never blocks on the worker, so
        the UI stays responsive and no UI-side deadlock is possible;
        the worker blocks only on its own per-request event, with a
        generous backstop timeout (see _UI_NOTIFY_TIMEOUT_S).
        """
        # Fail-fast: if the signal wiring above ever failed (or was
        # skipped), this emission would go into the void and the worker
        # would stall for the full backstop timeout per notify. Raise
        # loudly instead of stalling silently.
        if not getattr(self, "_ui_notify_wired", False):
            raise RuntimeError("ui-notify signal not wired")
        request = _UiNotifyRequest(kind, args, kwargs)
        self._ui_notify_signal.emit(request)
        answered = request.done.wait(timeout=_UI_NOTIFY_TIMEOUT_S)
        if not answered:
            print(f"[native] _ui_notify {kind!r} timed out after "
                  f"{_UI_NOTIFY_TIMEOUT_S:.0f}s waiting for the UI thread")
            return None
        if request.error is not None:
            print(f"[native] _ui_notify {kind!r} failed: {request.error}")
            return None
        return request.result

    @Slot(object)
    def _on_ui_notify_request(self, request):
        """UI-thread slot: run the notify handler, answer the worker.

        Always sets ``request.done`` (finally) so the emitting worker
        can never wait forever, even if the handler raises.
        """
        try:
            request.result = self._ui_notify_on_ui_thread(
                request.kind, *request.args, **request.kwargs)
        except Exception as e:  # noqa: BLE001 -- reported to caller
            request.error = e
        finally:
            request.done.set()

    def _ui_notify_on_ui_thread(self, kind, *args, **kwargs):
        """Original _ui_notify dispatch logic. Must run on the UI thread."""
        try:
            handler = getattr(self, "_notify_" + str(kind), None)
            if handler is None:
                # Unknown kind: log, never raise (game logic must not crash
                # because the UI doesn't know a notification type).
                print(f"[native] unhandled _ui_notify kind: {kind!r}")
                return None
            return handler(*args, **kwargs)
        except Exception as e:
            print(f"[native] _ui_notify {kind!r} failed: {e}")
            return None

    # -- message popups --
    def _notify_info(self, *args):
        title, msg = self._notify_title_msg(args, "Puck Dynasty")
        _modal.information(self, title, msg)

    def _notify_warning(self, *args):
        title, msg = self._notify_title_msg(args, "Warning")
        _modal.warning(self, title, msg)

    def _notify_error(self, *args):
        title, msg = self._notify_title_msg(args, "Error")
        _modal.critical(self, title, msg)

    def _notify_achievement(self, *args):
        title, msg = self._notify_title_msg(args, "Achievement")
        _modal.information(self, "\U0001F3C6 " + title, msg)

    @staticmethod
    def _notify_title_msg(args, default_title):
        """Call sites pass (msg,) or (title, msg)."""
        if len(args) >= 2:
            return str(args[0]), str(args[1])
        if len(args) == 1:
            return default_title, str(args[0])
        return default_title, ""

    # -- contract feedback --
    # Call signature: (outcome, person, salary, years, asking_price,
    #                  extension, notify, clause_kind=..., clause_list_size=...)
    # notify: "popup" (legacy messagebox), "inbox" (FM24/EHM-style inbox
    # message; the game already created it via _inbox_contract_result),
    # "quiet" (no notification -- bulk callers send one digest themselves).
    def _notify_contract_result(self, outcome, person=None, salary=0,
                                years=1, asking_price=0, extension=False,
                                notify="popup", **kwargs):
        try:
            name = getattr(person, "full_name", None) or "The player"
            term = "extension" if extension else "contract"
            try:
                salary_s = f"${int(salary):,}"
            except Exception:
                salary_s = str(salary)
            if outcome == "accepted":
                title = "Signed: " + name
                msg = (f"{name} has agreed to terms: {salary_s} per year "
                       f"over {int(years)} year(s).\n\n"
                       f"The {term} is finalized and filed with the league "
                       f"office.")
            elif outcome == "rejected":
                title = "Offer rejected: " + name
                msg = (f"{name} has rejected your offer of {salary_s} per "
                       f"year outright and is not countering at this "
                       f"time.\n\nHis camp feels the number needs to be "
                       f"significantly higher before talks resume.")
            else:  # counter -- interactive, lives in the inbox
                try:
                    ask_s = f"${int(asking_price):,}"
                except Exception:
                    ask_s = str(asking_price)
                title = "Counter-offer: " + name
                msg = (f"{name}'s camp has rejected your offer of "
                       f"{salary_s} per year, but they will sign for "
                       f"{ask_s} per year over {int(years)} year(s).\n\n"
                       f"Respond in the inbox -- the offer waits for you.")
            # Make sure the inbox UI reflects the new message the game
            # just created (badge, recent panel, inbox screen refresh).
            try:
                self._refresh_inbox_ui()
            except Exception:
                _log.debug("suppressed in _notify_contract_result", exc_info=True)
            if notify == "quiet":
                return
            if notify == "inbox":
                _modal.information(
                    self, "\U0001F4E9 " + title,
                    msg + "\n\nA full message is waiting in your inbox.")
            else:  # "popup" (legacy) and anything else
                if outcome == "rejected":
                    _modal.warning(self, title, msg)
                else:
                    _modal.information(self, title, msg)
        except Exception as e:
            print(f"[native] contract_result notify failed: {e}")

    def _refresh_inbox_ui(self):
        """Refresh the hub inbox badge/panel and the inbox screen if open."""
        try:
            if hasattr(self, "hub") and self.hub:
                self.hub.refresh(self.game)
        except Exception:
            _log.debug("suppressed in _refresh_inbox_ui", exc_info=True)
        try:
            scroll = self._screens.get("inbox")
            inner = scroll.widget() if scroll and hasattr(scroll, "widget") \
                else None
            if inner is not None and hasattr(inner, "refresh"):
                inner.refresh()
        except Exception:
            _log.debug("suppressed in _refresh_inbox_ui", exc_info=True)

    # -- day advancement --
    def _notify_blockers(self, blockers):
        self.show_blockers(blockers or [])

    def _notify_post_advance(self):
        """Post-advance landing: show the daily results dialog.

        Called from the sim worker thread (marshalled to the UI
        thread) while on_continue's progress modal is still open.
        Exec'ing here stacked a second modal over the progress
        dialog (beta22 trap: dismissing results left progress eating
        clicks, Escape needed one press per layer). Queue instead;
        _refresh_after_continue flushes after progress closes. The
        worker is NOT blocked on the user's dismissal any more --
        post_advance's return value is unused by the engine. When no
        continue worker is in flight (synchronous advance paths),
        show immediately as before.
        """
        if getattr(self, "_continue_worker_in_flight", False):
            self._pending_daily_results = True
            return
        self._show_daily_results()

    def _flush_pending_daily_results(self):
        if getattr(self, "_pending_daily_results", False):
            self._pending_daily_results = False
            self._show_daily_results()

    def _show_daily_results(self):
        try:
            from native_ui.screens.settings import get_setting
            if not get_setting("simulation",
                               "always_show_daily_results", True):
                return
        except Exception:
            _log.debug("suppressed in _show_daily_results", exc_info=True)
        try:
            from .dialogs.daily_results import DailyResultsDialog
            dlg = DailyResultsDialog(self.game, self)
            _modal.exec_dialog(dlg, "daily_results")
        except Exception as e:
            print(f"[native] daily results failed: {e}")

    def _notify_continue_feedback(self, busy, status=""):
        """Update continue-button state: wait cursor + status on the hub."""
        try:
            from PySide6.QtWidgets import QApplication
            if busy:
                QApplication.setOverrideCursor(Qt.WaitCursor)
            else:
                QApplication.restoreOverrideCursor()
            if status:
                print(f"[native] continue: {status}")
        except Exception:
            _log.debug("suppressed in _notify_continue_feedback", exc_info=True)

    # -- navigation --
    def _notify_open_screen(self, *args, **kwargs):
        screen = kwargs.get("screen") or (args[0] if args else None)
        if screen:
            self.show_screen(str(screen))

    def _notify_open_fantasy_draft(self, *args, **kwargs):
        self.show_screen("fantasy_draft")

    def _notify_open_trade_window(self, *args, **kwargs):
        self.show_screen("trades")

    def _notify_open_free_agency_window(self, *args, **kwargs):
        self.show_screen("free_agents")

    # -- view refresh --
    def _notify_update_views(self, *args, **kwargs):
        try:
            self.refresh()
        except Exception as e:
            print(f"[native] update_views failed: {e}")

    def _notify_news_updated(self, *args, **kwargs):
        self._refresh_inbox_ui()

    def _notify_inbox_notification_updated(self, *args, **kwargs):
        self._refresh_inbox_ui()

    def _notify_scouting_reports_updated(self, *args, **kwargs):
        try:
            cur = self.stack.currentWidget() if hasattr(self, "stack") else None
            inner = cur.widget() if cur is not None and hasattr(cur, "widget") \
                else cur
            name = type(inner).__name__ if inner is not None else ""
            if "Scout" in name and hasattr(inner, "refresh"):
                inner.refresh()
        except Exception:
            _log.debug("suppressed in _notify_scouting_reports_updated", exc_info=True)

    # -- synchronous dialogs --
    def _notify_ask_game_mode(self, home_team=None, away_team=None):
        """Pre-game modal: Quick Sim or Watch Live? Returns 'quick'/'watch'."""
        from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel, QPushButton
        try:
            home = getattr(home_team, "team_name", None) or str(home_team or "")
            away = getattr(away_team, "team_name", None) or str(away_team or "")
            dlg = QDialog(self)
            dlg.setWindowTitle("Game options")
            dlg.setMinimumWidth(360)
            layout = QVBoxLayout(dlg)
            title = QLabel(f"{away} @ {home}" if home or away else "Game")
            title.setObjectName("dialog-title")
            title.setWordWrap(True)
            layout.addWidget(title)
            result = {"mode": "quick"}

            def _pick(mode):
                result["mode"] = mode
                dlg.accept()

            quick_btn = QPushButton("Quick Sim")
            quick_btn.setObjectName("primary-btn")
            quick_btn.clicked.connect(lambda: _pick("quick"))
            watch_btn = QPushButton("Watch Live")
            watch_btn.setObjectName("primary-btn")
            watch_btn.clicked.connect(lambda: _pick("watch"))
            layout.addWidget(quick_btn)
            layout.addWidget(watch_btn)
            _modal.exec_dialog(dlg, "ask_game_mode")
            return result["mode"]
        except Exception as e:
            print(f"[native] ask_game_mode failed: {e}")
            return "quick"

    def _notify_ask_playoffs_mode(self, *args, **kwargs):
        """Ask user: play through playoffs interactively or quick-sim?

        Returns True (interactive), False (quick-sim), or "defer" when a
        real user dismisses the dialog (X/Escape) without choosing --
        dismissing must never silently quick-sim the season away; the
        season-end flow re-asks on the next Continue. Under automation
        bypass (PUCK_DYNASTY_NO_MODAL=1) returns False so scripted UI
        drivers / headless bots can never defer-loop."""
        from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel, QPushButton
        try:
            dlg = QDialog(self)
            dlg.setWindowTitle("Playoff options")
            dlg.setMinimumWidth(360)
            layout = QVBoxLayout(dlg)
            title = QLabel("The playoffs are here!\n\nDo you want to play through the playoff games or quick-sim the whole bracket?")
            title.setObjectName("dialog-title")
            title.setWordWrap(True)
            layout.addWidget(title)
            # None = no choice made yet. The old code defaulted this to
            # False, which made an X/Escape dismissal indistinguishable
            # from an explicit "Quick Sim" pick -- the defer/re-ask path
            # could never trigger.
            result = {"interactive": None}

            def _pick(interactive):
                result["interactive"] = interactive
                dlg.accept()

            play_btn = QPushButton("Play Through")
            play_btn.setObjectName("primary-btn")
            play_btn.clicked.connect(lambda: _pick(True))
            quick_btn = QPushButton("Quick Sim")
            quick_btn.setObjectName("primary-btn")
            quick_btn.clicked.connect(lambda: _pick(False))
            layout.addWidget(play_btn)
            layout.addWidget(quick_btn)
            _modal.exec_dialog(dlg, "ask_playoffs_mode")
            # Automation bypass treats the dialog as dismissed without
            # blocking -- a scripted driver has no user to re-ask, so it
            # quick-sims instead of deferring (no defer-loop).
            if _modal.automation_bypass():
                return False
            if result["interactive"] is not None:
                return result["interactive"]
            # Real user dismissed the dialog without choosing: defer the
            # choice; end_of_season re-asks on the next Continue.
            return "defer"
        except Exception as e:
            print(f"[native] ask_playoffs_mode failed: {e}")
            return False

    # -- multiplayer / misc (single-player safe defaults) --
    def _notify_mp_refresh(self, *args, **kwargs):
        self._notify_update_views()

    def _notify_mp_host_ready_toggle(self, *args, **kwargs):
        self._notify_update_views()

    def _notify_mp_state_synced(self, *args, **kwargs):
        self._notify_update_views()

    def _notify_mp_draft_clock(self, *args, **kwargs):
        # Draft clock is owned by the MP draft screens; single-player no-op.
        pass

    def _notify_mp_promote_to_host(self, *args, **kwargs):
        self._notify_info("Multiplayer", "You have been promoted to host.")

    def _notify_mp_disconnected(self, *args, **kwargs):
        reason = str(args[0]) if args else ""
        self._notify_warning("Multiplayer disconnected", reason)

    def _notify_mp_trade_offer(self, *args, **kwargs):
        self._refresh_inbox_ui()
        self._notify_info("Trade offer", "A new trade offer is waiting.")

    def _notify_mp_ntc_request(self, *args, **kwargs):
        self._notify_info("No-trade request",
                          "A player has requested a trade decision.")

    def _notify_mp_snapshot_failed(self, *args, **kwargs):
        msg = str(args[0]) if args else "Could not save the MP snapshot."
        self._notify_error("Could not join", msg)

    def _notify_game_day_bundle(self, *args, **kwargs):
        # Headless default: not opened. Native opens game-day via the
        # schedule screen; the bundle dialog is MP-only.
        return False

    def _notify_team_talk(self, *args, **kwargs):
        # Fallback hook for the Tk team-talk path; Qt returns neutral 1.0
        # game-side, nothing to show.
        pass

    def _notify_prompts_enabled(self, *args, **kwargs):
        # Generic shim; UI just keeps responding to prompts.
        pass

    # Priority 1 bug #5: unified blocker-action -> native-screen map.
    # Covers both the new action_id format and the old tuple format
    # (keyed by blocker id). Previously only 5-6 ids were mapped and
    # roster_limit_23 / dress_minimum rendered dead buttons.
    _BLOCKER_SCREEN_MAP = {
        "fantasy_draft": "fantasy_draft",
        "entry_draft": "draft",
        "trade": "trades",
        "salary_cap": "trades",
        "free_agency": "free_agents",
        "salary_floor": "free_agents",
        "captaincy": "captains",
        "captaincy_choice": "captains",
        "season_meeting": "season_meeting",
        "roster_limit_23": "roster",
        "dress_minimum": "recall_picker",
        "inbox": "inbox",  # Item 7 due inbox decisions
        "lines": "lines",
        "injured_dressed": "lines",
    }

    @staticmethod
    def _dedupe_blockers(blockers):
        """Drop exact-duplicate Continue stops (lane D prompt 4).

        Same id+title+detail presented twice is one decision, not two.
        Distinct blockers that merely share an id (different detail)
        are kept. Presentation only -- gating is untouched.
        """
        seen, out = set(), []
        for b in blockers or []:
            if not isinstance(b, dict):
                continue
            key = (str(b.get("id")), str(b.get("title")),
                   str(b.get("detail")))
            if key in seen:
                continue
            seen.add(key)
            out.append(b)
        return out

    def show_blockers(self, blockers):
        """Blocker dialog: one card per blocker with its action buttons.

        Pure refactor of the previous monolithic body -- dialog assembly
        and each per-blocker-type renderer now live in focused helpers
        below. Behavior is identical.
        """
        blockers = self._dedupe_blockers(blockers)
        dlg, layout = self._blocker_make_dialog(blockers)
        for b in blockers:
            self._blocker_render_card(b, dlg, layout)
        close = QPushButton("Close")
        close.clicked.connect(dlg.accept)
        layout.addWidget(close)
        # Centralized modal helper honors PUCK_DYNASTY_NO_MODAL for
        # scripted UI drivers; real users get the blocking dialog.
        _modal.exec_dialog(dlg, "blockers")
        self._blocker_maybe_open_recall_picker()

    @staticmethod
    def _blocker_fire_action(cb):
        """Run a blocker callback guarded -- never let a Tk-era
        closure take down the dialog."""
        try:
            cb()
        except Exception as e:
            print(f"[native] blocker action failed: {e}")

    def _blocker_make_dialog(self, blockers):
        """Create the blocker dialog shell with its title label."""
        from PySide6.QtWidgets import QDialog
        dlg = QDialog(self)
        dlg.setWindowTitle("Can't advance yet")
        dlg.setMinimumWidth(600)
        layout = QVBoxLayout(dlg)
        title = QLabel(f"{len(blockers)} things need your attention")
        title.setObjectName("dialog-title")
        layout.addWidget(title)
        return dlg, layout

    def _blocker_render_card(self, b, dlg, layout):
        """Render one blocker card: title, detail, and action buttons."""
        card = QFrame()
        card.setObjectName("blocker-card")
        cl = QVBoxLayout(card)
        t = QLabel(b.get("title", "Blocker"))
        t.setObjectName("blocker-title")
        d = QLabel(b.get("detail", ""))
        d.setObjectName("blocker-detail")
        d.setWordWrap(True)
        cl.addWidget(t)
        cl.addWidget(d)
        self._blocker_render_primary_action(b, cl, dlg)
        self._blocker_render_secondary_action(b, cl, dlg)
        self._blocker_render_auto_action(b, cl, dlg)
        layout.addWidget(card)

    @staticmethod
    def _blocker_button_label(b):
        """Destination-labelled blocker button, never bare "Open"."""
        try:
            from native_ui.screens.inbox import _blocker_destination
            return _blocker_destination(b)[1]
        except Exception:
            return str(b.get("action_label") or "Open Hub")

    def _blocker_render_primary_action(self, b, cl, dlg):
        """Primary action button: new action_id format or legacy
        (label, callable) tuple format."""
        # Render action button if blocker provides one
        # New format: action_id + action_label (UI-agnostic)
        # Old format: action tuple (label, callable) - deprecated
        action_id = b.get("action_id")
        action_label = self._blocker_button_label(b)
        if action_id:
            try:
                # Map action IDs to native screens
                native_target = (self._BLOCKER_SCREEN_MAP.get(action_id)
                                 or self._BLOCKER_SCREEN_MAP.get(
                                     b.get("id", "")))
                if native_target:
                    btn = QPushButton(action_label)
                    btn.setObjectName("primary-btn")
                    _mid = b.get("message_id")
                    def _go(_=False, n=native_target, mid=_mid):
                        dlg.accept()
                        self.show_screen(n)
                        if n == "inbox" and mid:
                            # Land on the exact due decision, not the
                            # top of the inbox (Item 7).
                            scroll = self._screens.get("inbox")
                            inner = scroll.widget() if scroll is not None \
                                and hasattr(scroll, "widget") else None
                            opener = getattr(inner, "open_message_by_id",
                                             None)
                            if callable(opener):
                                opener(mid)
                    btn.clicked.connect(_go)
                    cl.addWidget(btn)
                else:
                    # Unknown action_id: LOUD, never a dead button.
                    # Rendering a button with zero `clicked` receivers
                    # is the exact failure mode that burned trust.
                    print(f"[native] show_blockers: unknown "
                          f"action_id {action_id!r} -- no button "
                          f"rendered")
            except Exception:
                _log.debug("suppressed in _blocker_render_primary_action", exc_info=True)
        elif not b.get("action") and (
                str(b.get("id", "")).startswith("compliance_check_failed")
                or b.get("id") == "season_integrity"):
            # Lane E: integrity/compliance stops have no in-game fix,
            # but the card must still be actionable -- preserve the
            # career for the bug report instead of a buttonless dead end.
            btn = QPushButton("Save Career (for Report)")
            btn.setObjectName("primary-btn")
            btn.clicked.connect(
                lambda _=False: (dlg.accept(), self.show_screen("save")))
            cl.addWidget(btn)
        elif not b.get("action") and self._BLOCKER_SCREEN_MAP.get(
                b.get("id", "")):
            # No action at all but a known blocker id (the dress
            # still-short card shipped buttonless): route by id so the
            # card always offers the fix, never a dead end.
            native_target = self._BLOCKER_SCREEN_MAP[b["id"]]
            btn = QPushButton(action_label)
            btn.setObjectName("primary-btn")
            btn.clicked.connect(
                lambda _=False, n=native_target: (
                    dlg.accept(), self.show_screen(n)))
            cl.addWidget(btn)
        else:
            # Fallback: old tuple format
            action = b.get("action")
            if action:
                try:
                    label, callback = action
                    if str(label).strip().lower() in (
                            "open", "review", "go to it"):
                        label = self._blocker_button_label(b)
                    btn = QPushButton(label)
                    btn.setObjectName("primary-btn")
                    blocker_id = b.get("id", "")
                    native_target = self._BLOCKER_SCREEN_MAP.get(
                        blocker_id)
                    if native_target:
                        # Known blocker id: navigate to the native
                        # screen (roster_limit_23 -> roster,
                        # dress_minimum -> recall_picker). The raw
                        # tuple callback is a Tk-era closure and is
                        # deliberately NOT used.
                        btn.clicked.connect(
                            lambda _=False, n=native_target: (
                                dlg.accept(), self.show_screen(n)))
                    else:
                        # Unknown blocker id (e.g. pending popup
                        # items' "Go to it"): fire the tuple callback
                        # guarded. The GameManager.show_screen bridge
                        # installed in __init__ lets Tk-era closures
                        # like the pending-item _jump resolve.
                        btn.clicked.connect(
                            lambda _=False, cb=callback: (
                                dlg.accept(),
                                self._blocker_fire_action(cb)))
                    cl.addWidget(btn)
                except Exception:
                    _log.debug("suppressed in _blocker_render_primary_action", exc_info=True)

    def _blocker_render_secondary_action(self, b, cl, dlg):
        """Secondary-action button (e.g. the IR quick-fix on the
        roster-limit blocker)."""
        # Render secondary_action button if present (e.g. the IR
        # quick-fix on the roster-limit blocker)
        secondary_action = b.get("secondary_action")
        if secondary_action:
            try:
                sec_label, sec_cb = secondary_action
                sec_btn = QPushButton(sec_label)
                sec_btn.setObjectName("secondary-btn")
                sec_btn.clicked.connect(
                    lambda _=False, cb=sec_cb: (
                        dlg.accept(), self._blocker_fire_action(cb)))
                cl.addWidget(sec_btn)
            except Exception:
                _log.debug("suppressed in _blocker_render_secondary_action", exc_info=True)

    def _blocker_render_auto_action(self, b, cl, dlg):
        """Auto-action button (e.g. Auto-pick Captains, Auto-shed
        salary). These callbacks are UI-agnostic game logic
        (roster_limits._auto_demote / _auto_recall, game_manager
        _auto_captains / _auto_fix_cap, coach_season_meeting._auto) --
        fire them directly via _blocker_fire_action so the button
        actually does what its label promises. The old captaincy
        special-case that only navigated to the captains screen is
        gone: the captaincy callback IS the real auto-pick (same code
        path the headless auto-resolve uses), so "Auto-pick Captains"
        picks.
        """
        auto_action = b.get("auto_action")
        if auto_action:
            try:
                auto_label, auto_cb = auto_action
                auto_btn = QPushButton(auto_label)
                auto_btn.setObjectName("primary-btn")
                # NOTE: clicked(bool) passes a `checked` positional, so
                # the slot must swallow it first. Connecting
                # `def f(cb=auto_cb)` directly made `cb` receive False,
                # and False() raised TypeError inside a swallowed
                # except -- dead buttons that only closed the dialog.
                auto_btn.clicked.connect(
                    lambda _=False, cb=auto_cb: (
                        dlg.accept(), self._blocker_fire_action(cb)))
                cl.addWidget(auto_btn)
            except Exception:
                _log.debug("suppressed in _blocker_render_auto_action", exc_info=True)

    def _blocker_maybe_open_recall_picker(self):
        """Offer the AHL recall picker when the club can't dress 18+2."""
        # If the club can't dress 18+2, offer the AHL recall picker.
        # maybe_open_recall_picker is a no-op when there's no shortfall.
        try:
            from .dialogs.recall_picker import maybe_open_recall_picker
            maybe_open_recall_picker(self.game, parent=self)
        except Exception as e:
            print(f"[native] recall picker failed: {e}")
    def refresh(self):
        self.invalidate_name_index()
        self._refresh_menu_gating()
        if self.game:
            # Hub renders its own pre-career launch state (New Career /
            # Load hero) when user_team is None; run() still routes a
            # fresh launch straight to the setup wizard.
            self.hub.refresh(self.game)
        else:
            # No game object: still the approved main menu at boot.
            self.show_screen("main_menu")

    # ------------------------------------------------------------------
    # Keyboard shortcuts
    # ------------------------------------------------------------------
    _TEXT_INPUT_CLASSES = (
        "QLineEdit", "QTextEdit", "QPlainTextEdit", "QComboBox",
        "QSpinBox", "QDoubleSpinBox", "QDateEdit", "QTimeEdit",
        "QDateTimeEdit",
    )

    def _typing_in_field(self):
        """True when focus is in a text input (shortcuts stay quiet)."""
        try:
            from PySide6.QtWidgets import QApplication
            w = QApplication.focusWidget()
            if w is None:
                return False
            return w.__class__.__name__ in self._TEXT_INPUT_CLASSES
        except Exception:
            return False

    def _modal_dialog_open(self):
        """True when a modal dialog is open (shortcuts stay quiet)."""
        try:
            from PySide6.QtWidgets import QApplication
            for w in QApplication.topLevelWidgets():
                if w.isModal() and w.isVisible() and w is not self:
                    return True
            return False
        except Exception:
            return False

    def _menu_nav_item(self, menu, label, navigate):
        """Add one navigation entry to a menu-bar menu.

        `navigate` is a zero-arg callable written at the call site with a
        literal show_screen("<key>") call, keeping the navigation graph
        statically greppable (every registered screen must be reachable).
        """
        act = QAction(label, self)
        act.triggered.connect(navigate)
        menu.addAction(act)
        if not hasattr(self, "_menu_actions"):
            self._menu_actions = []
        self._menu_actions.append(act)
        return act

    # Screens usable before a career exists; everything else grays
    # out with the reason (Dec23 grayed-menu parity) instead of
    # opening an empty/broken screen.
    # Must match actual menu labels exactly: the old set named items
    # that don't exist ("New Career"/"Load Game") and omitted
    # "Setup Wizard", graying it out pre-career -- exactly when a new
    # player needs it.
    _PRE_CAREER_LABELS = {"Main Menu", "New Game", "Load Game",
                          "Setup Wizard", "Settings",
                          "Multiplayer", "Save / Load",
                          # Onboarding is designed for pre-career
                          # (gated tasks); greying its only menu entry
                          # hid the guide from the players it is for.
                          "Getting Started"}

    # Screens reachable before a career exists (show_screen guard).
    _PRE_CAREER_SCREENS = {"hub", "main_menu", "setup", "save", "settings",
                           "multiplayer", "onboarding"}

    def _refresh_menu_gating(self):
        has_career = bool(self._user_team())
        try:
            self.topbar.refresh_gating(has_career)
        except Exception:
            _log.debug("suppressed in _refresh_menu_gating", exc_info=True)
        # Beta14 lane D: Season Wrapped only at end of season
        # (Caleb). Disabled preseason/in-season until a season has
        # completed + archived; past seasons then replay any time.
        wrapped_ok = False
        if has_career:
            try:
                from native_ui.screens.season_wrapped import \
                    wrapped_available
                wrapped_ok = wrapped_available(self.game)
            except Exception:
                wrapped_ok = False
        for act in getattr(self, "_menu_actions", []):
            label = act.text().replace("&", "")
            if label == "Season Wrapped" and has_career \
                    and not wrapped_ok:
                act.setEnabled(False)
                act.setStatusTip(
                    "Season Wrapped unlocks at the end of the "
                    "season — past seasons replay from the Almanac.")
            elif has_career or label in self._PRE_CAREER_LABELS:
                act.setEnabled(True)
                act.setStatusTip("")
            else:
                act.setEnabled(False)
                act.setStatusTip(
                    "Start or load a career first (Game > Setup Wizard).")

    def _setup_menu_nav(self):
        """Build the section directory menus (beta11 lane J).

        One nav system: these menus hang off the topbar split buttons
        (CLUB / FRONT OFFICE / LEAGUE / TRANSACTIONS / FINANCES /
        SYSTEMS / GAME) with labels identical to the buttons. The old
        separate menu-bar row duplicated the topbar with different
        names (Personnel vs Front Office) and is gone -- menuBar is
        hidden, every screen still one click + one menu pick away.
        Menu contents match _SCREEN_SECTION so the highlighted
        section always names the menu you came from.
        """
        try:
            self.menuBar().hide()
        except Exception:
            _log.debug("suppressed in _setup_menu_nav", exc_info=True)
        self._menu_actions = []
        self._nav_menus = {}
        # Menu styling comes from the theme QMenu rules (beta14
        # lane D: no per-menu QSS copy drifting from the theme).
        def _menu_for(section):
            menu = QMenu(section, self)
            menu.aboutToShow.connect(self._refresh_menu_gating)
            btn = (self.topbar.game_btn if section == "GAME"
                   else self.topbar._nav_buttons.get(section))
            if btn is not None:
                btn.setMenu(menu)
            self._nav_menus[section] = menu
            return menu

        mi = self._menu_nav_item
        club = _menu_for("CLUB")
        mi(club, "Team Overview", lambda _c=False: self.show_screen("team"))
        mi(club, "Roster", lambda _c=False: self.show_screen("roster"))
        mi(club, "Lines", lambda _c=False: self.show_screen("lines"))
        mi(club, "Practice Center",
           lambda _c=False: self.show_screen("practice_center"))
        mi(club, "Training Camp", lambda _c=False: self.show_screen("camp"))
        mi(club, "Offseason Programs",
           lambda _c=False: self.show_screen("offseason_programs"))
        mi(club, "Tactics", lambda _c=False: self.show_screen("tactics"))
        mi(club, "Morale", lambda _c=False: self.show_screen("morale"))
        mi(club, "Player Development",
           lambda _c=False: self.show_screen("development"))
        mi(club, "Dressing Room",
           lambda _c=False: self.show_screen("dressing_room"))
        mi(club, "Captains", lambda _c=False: self.show_screen("captains"))
        mi(club, "Coach Check-In",
           lambda _c=False: self.show_screen("coach_checkin"))
        mi(club, "AHL Affiliate", lambda _c=False: self.show_screen("ahl"))
        mi(club, "Jersey Numbers",
           lambda _c=False: self.show_screen("jersey_numbers"))

        office = _menu_for("FRONT OFFICE")
        mi(office, "Staff", lambda _c=False: self.show_screen("staff"))
        mi(office, "Staff Detail",
           lambda _c=False: self.show_screen("staff_detail"))
        mi(office, "Scouting", lambda _c=False: self.show_screen("scouting"))
        mi(office, "Player Shortlist",
           lambda _c=False: self.show_screen("shortlist"))
        mi(office, "Contracts", lambda _c=False: self.show_screen("contracts"))
        mi(office, "Contract Negotiation",
           lambda _c=False: self.show_screen("contract_negotiation"))
        mi(office, "Recall Picker",
           lambda _c=False: self.show_screen("recall_picker"))
        mi(office, "Decision Journal",
           lambda _c=False: self.show_screen("decision_journal"))

        league = _menu_for("LEAGUE")
        mi(league, "Standings", lambda _c=False: self.show_screen("standings"))
        mi(league, "Team Stats", lambda _c=False: self.show_screen("stats"))
        mi(league, "Schedule", lambda _c=False: self.show_screen("schedule"))
        mi(league, "Watch Live", lambda _c=False: self.show_screen("watch"))
        mi(league, "Replay Center",
           lambda _c=False: self.show_screen("replay"))
        mi(league, "Playoffs", lambda _c=False: self.show_screen("playoffs"))
        mi(league, "Calendar", lambda _c=False: self.show_screen("calendar"))
        mi(league, "Entry Draft", lambda _c=False: self.show_screen("draft"))
        mi(league, "Draft Central",
           lambda _c=False: self.show_screen("draft_central"))
        mi(league, "Draft Recap",
           lambda _c=False: self.show_screen("draft_recap"))
        mi(league, "Draft Lottery",
           lambda _c=False: self.show_screen("lottery"))
        mi(league, "League History",
           lambda _c=False: self.show_screen("history"))
        mi(league, "Records", lambda _c=False: self.show_screen("records"))
        mi(league, "Season Summary",
           lambda _c=False: self.show_screen("season_summary"))
        mi(league, "Season Wrapped",
           lambda _c=False: self.show_screen("season_wrapped"))
        mi(league, "Awards Ceremony",
           lambda _c=False: self.show_screen("awards_ceremony"))
        mi(league, "League News", lambda _c=False: self.show_screen("news"))
        mi(league, "Media Center",
           lambda _c=False: self.show_screen("media_center"))
        mi(league, "Shot Chart Viewer",
           lambda _c=False: self.show_screen("shot_chart_viewer"))

        trans = _menu_for("TRANSACTIONS")
        mi(trans, "Trade Center", lambda _c=False: self.show_screen("trades"))
        mi(trans, "Trade Block",
           lambda _c=False: self.show_screen("trade_block"))
        mi(trans, "Waivers", lambda _c=False: self.show_screen("waivers"))
        mi(trans, "Free Agents",
           lambda _c=False: self.show_screen("free_agents"))
        mi(trans, "Offer Sheets",
           lambda _c=False: self.show_screen("offer_sheets"))
        mi(trans, "FA Frenzy", lambda _c=False: self.show_screen("fa_frenzy"))
        mi(trans, "Trade Deadline",
           lambda _c=False: self.show_screen("deadline"))
        mi(trans, "Fantasy Draft",
           lambda _c=False: self.show_screen("fantasy_draft"))

        fin = _menu_for("FINANCES")
        mi(fin, "Finances", lambda _c=False: self.show_screen("finances"))
        mi(fin, "Analytics Hub",
           lambda _c=False: self.show_screen("analytics"))
        mi(fin, "Team Analytics",
           lambda _c=False: self.show_screen("team_analytics"))
        mi(fin, "GM Options Hub",
           lambda _c=False: self.show_screen("gm_options"))
        mi(fin, "Manager Dashboard",
           lambda _c=False: self.show_screen("manager"))
        mi(fin, "GM Relationships",
           lambda _c=False: self.show_screen("gm_relationships"))
        mi(fin, "Season Goals",
           lambda _c=False: self.show_screen("season_goals"))
        mi(fin, "Season Meeting",
           lambda _c=False: self.show_screen("season_meeting"))
        mi(fin, "Compare Players",
           lambda _c=False: self.show_screen("compare"))
        mi(fin, "Inbox", lambda _c=False: self.show_screen("inbox"))

        systems = _menu_for("SYSTEMS")
        mi(systems, "Clutch Systems",
           lambda _c=False: self.show_screen("systems_clutch"))
        mi(systems, "Circumstance Systems",
           lambda _c=False: self.show_screen("systems_circumstance"))
        mi(systems, "Discipline Systems",
           lambda _c=False: self.show_screen("systems_discipline"))
        mi(systems, "Rivalry Systems",
           lambda _c=False: self.show_screen("systems_rivalry"))
        mi(systems, "Deployment Systems",
           lambda _c=False: self.show_screen("systems_deployment"))
        mi(systems, "Condition Systems",
           lambda _c=False: self.show_screen("systems_condition"))

        game = _menu_for("GAME")
        mi(game, "Main Menu", lambda _c=False: self.show_screen("main_menu"))
        mi(game, "New Game", lambda _c=False: self.show_screen("setup"))
        mi(game, "Load Game", lambda _c=False: self.show_screen("save"))
        mi(game, "Setup Wizard", lambda _c=False: self.show_screen("setup"))
        mi(game, "Save / Load", lambda _c=False: self.show_screen("save"))
        mi(game, "Player Profile",
           lambda _c=False: self.show_screen("player"))
        mi(game, "Settings", lambda _c=False: self.show_screen("settings"))
        mi(game, "Multiplayer",
           lambda _c=False: self.show_screen("multiplayer"))
        game.addSeparator()
        sc = QAction("Keyboard Shortcuts", self)
        sc.triggered.connect(lambda _c=False: self.show_shortcuts_dialog())
        game.addAction(sc)
        self._menu_actions.append(sc)

    def _setup_keyboard_shortcuts(self):
        """Wire up app-wide keyboard shortcuts via QShortcut."""
        if getattr(self, "_shortcuts_bound", False):
            return
        self._shortcuts_bound = True

        def _bind(key_seq, handler):
            sc = QShortcut(QKeySequence(key_seq), self)
            sc.setContext(Qt.ShortcutContext.ApplicationShortcut)
            sc.activated.connect(handler)
            return sc

        # Space: Continue (advance day) — not while typing or in a dialog
        _bind("Space", self._shortcut_continue)
        # Ctrl+S: Quick save
        _bind("Ctrl+S", self._shortcut_save)
        # Esc: Back to hub
        _bind("Escape", self._shortcut_escape)
        _bind("Alt+Left", lambda: self.go_back())
        _bind("Alt+Right", lambda: self.go_forward())
        _bind("Backspace", self._shortcut_backspace)
        # ?: Shortcuts cheat-sheet
        _bind("?", self._shortcut_cheat_sheet)
        _bind("Shift+?", self._shortcut_cheat_sheet)

        # Main-menu letters (shown on the menu buttons): C/N/L/S/M.
        # ApplicationShortcut so they work wherever focus sits on
        # the menu, but the handler refuses off-menu -- plain S on
        # the roster must never yank the player into Settings.
        for key, screen in (("C", "hub"), ("N", "setup"),
                            ("L", "save"), ("S", "settings"),
                            ("M", "multiplayer")):
            _bind(key, lambda s=screen: self._shortcut_menu_key(s))

        # 1-9: Quick navigation
        nav_targets = {
            "1": "hub",
            "2": "roster",
            "3": "lines",
            "4": "team",
            "5": "inbox",
            "6": "standings",
            "7": "stats",
            "8": "trades",
            "9": "schedule",
        }
        for key, screen in nav_targets.items():
            _bind(key, lambda s=screen: self._shortcut_navigate(s))

    def _shortcut_continue(self):
        if self._typing_in_field() or self._modal_dialog_open():
            return
        # Keyboard-only completion: Space is an ApplicationShortcut, so
        # it used to advance the day even with a button focused --
        # a keyboard user could Tab to a button but never press it
        # with Space. If a pressable control has focus, Space presses
        # THAT (standard Qt behaviour); Continue only fires otherwise.
        try:
            from PySide6.QtWidgets import (QApplication, QAbstractButton)
            w = QApplication.focusWidget()
            if isinstance(w, QAbstractButton) and w.isEnabled():
                w.click()
                return
        except Exception:
            _log.debug("suppressed in _shortcut_continue", exc_info=True)
        self.on_continue()

    def _shortcut_save(self):
        self.save_game()

    def _shortcut_escape(self):
        if self._modal_dialog_open():
            return  # dialog handles Esc itself (top card only)
        # Esc cancels auto-advance FIRST (the overlay promises
        # "press ESC to stop" -- it used to navigate back instead,
        # leaving automation running behind you).
        try:
            sf = getattr(self, "_screens", {}).get("season_flow")
            inner = sf.widget() if sf is not None and hasattr(
                sf, "widget") else None
            if inner is not None and getattr(inner, "_running", False):
                inner._stop_automation("cancelled with ESC.")
                return
        except Exception:
            _log.debug("suppressed in _shortcut_escape auto", exc_info=True)
        if getattr(self, "_auto_chain_active", False):
            self._auto_chain_active = False
            self._auto_chain_left = 0
            try:
                self.statusBar().showMessage(
                    "Auto-continue cancelled.", 4000)
            except Exception:
                pass
            return
        if not self.go_back():  # history root: HOME, never empty hub
            self.go_home()

    def _shortcut_backspace(self):
        if self._typing_in_field() or self._modal_dialog_open():
            return
        self.go_back()

    def _shortcut_cheat_sheet(self):
        if self._typing_in_field() or self._modal_dialog_open():
            return
        try:
            from .dialogs.shortcuts import show_shortcuts
            show_shortcuts(self)
        except Exception as e:
            print(f"[native] shortcuts dialog failed: {e}")

    def _shortcut_navigate(self, screen):
        if self._typing_in_field() or self._modal_dialog_open():
            return
        self.show_screen(screen)

    def _shortcut_menu_key(self, screen):
        """C/N/L/S/M: main-menu only (labels on the menu buttons).
        C with no career is a no-op, matching the hidden Continue
        button -- it must not fall through to the setup wizard."""
        if self._typing_in_field() or self._modal_dialog_open():
            return
        if getattr(self, "_current_screen", None) != "main_menu":
            return
        if screen == "hub" and not getattr(
                getattr(self, "game", None), "user_team", None):
            return
        self.show_screen(screen)

    def show_shortcuts_dialog(self):
        """Public entry point for the shortcuts cheat-sheet."""
        self._shortcut_cheat_sheet()


def _nav_error(msg):
    """Surface navigation/registration failures visibly.

    The Windows build runs with console=False, so print() goes nowhere.
    Write to a log file next to the executable AND pop a message box for
    the critical setup path.
    """
    try:
        import os
        log_path = os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])),
                                "puck_dynasty_errors.log")
        with open(log_path, "a", encoding="utf-8") as f:
            import datetime
            f.write(f"{datetime.datetime.now().isoformat()} {msg}\n")
    except Exception:
        _log.debug("suppressed in _nav_error", exc_info=True)
    print(msg)


def run(game=None, app=None, splash=None):
    """Launch the native Puck Dynasty application.

    ``app``/``splash`` come from the launcher, which shows the splash
    before engine construction (lane J: no black-screen launch)."""
    if app is None:
        app = QApplication(sys.argv)
        app.setApplicationName("Puck Dynasty")
        app.setOrganizationName("Puck Dynasty")
    window = MainWindow(game=game)
    window.showMaximized()
    # Enforce the maximised size: showMaximized() is a request the
    # window manager may ignore (tester rig: window stayed 1066x666
    # on a 1600x1000 display, clicks missed). If the window came up
    # materially smaller than the available screen, size it ourselves.
    def _enforce_maximised():
        try:
            screen = window.screen() or app.primaryScreen()
            avail = screen.availableGeometry()
            if (window.width() < avail.width() * 0.92
                    or window.height() < avail.height() * 0.92):
                window.setGeometry(avail)
        except Exception as e:
            print(f"[native] maximise enforce failed: {e}")
    QTimer.singleShot(0, _enforce_maximised)
    QTimer.singleShot(400, _enforce_maximised)
    window.refresh()
    if splash is not None:
        try:
            splash.close()
            splash.deleteLater()
        except Exception:
            _log.debug("suppressed in run", exc_info=True)
    # Launch lands on the approved main menu always (Continue card
    # when a career is loaded), every entry path.
    try:
        window.show_screen("main_menu")
    except Exception as e:
        _nav_error(f"[nav] main menu failed on launch: {e}")
    cur = window.stack.currentWidget()
    if cur is not window._screens.get("main_menu"):
        detail = "registered screens: " + ", ".join(
            sorted(window._screen_classes.keys())[:8]) + "..."
        _nav_error(f"[nav] main menu not shown after launch. {detail}")
        _modal.critical(
            window, "Main menu unavailable",
            "The main menu could not be loaded.\n\n"
            "Please report this and attach puck_dynasty_errors.log "
            "from the install folder.")
    return app.exec()
