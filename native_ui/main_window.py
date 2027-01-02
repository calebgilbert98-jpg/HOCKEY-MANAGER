"""Puck Dynasty native main window (PySide6).

Steam-style native application shell. Hosts the hub dashboard and all
game screens as Qt widgets. No browser, no HTTP -- direct Python calls
into the game logic.
"""
import copy
import json
import logging
import sys
import os
import re
import threading

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QStackedWidget, QScrollArea, QFrame, QGridLayout,
    QSizePolicy, QComboBox, QToolButton, QMenu, QDialog,
    QListWidget, QListWidgetItem, QColorDialog, QLineEdit, QCheckBox,
    QInputDialog,
)
from PySide6.QtCore import (
    Qt, QTimer, Signal, Slot, QSettings, QCoreApplication,
    QEvent)
from PySide6.QtGui import QAction, QFont, QShortcut, QKeySequence
from native_ui.skin import QColor
from native_ui import icons
from native_ui.widgets.shell import (JumpBox, NavPush, NavTool,
                                     PageTitle, SideBar)
from native_ui.widgets.matchup import Matchup, Side
from native_ui.wording import sentence

from .theme import THEME_QSS, theme_qss, TOKENS, style_text
from native_ui import hub_theme as _hub_theme
from native_ui import skin
from native_ui.brand import LOGO, NAME, BrandMark, pixmap as brand_pixmap
from native_ui.palette import semantic
from native_ui.screens.spice import team_disc_icon
from native_ui.dialogs import modal as _modal
from native_ui.screens.base import (clear_layout, left_click,
                                    designed_empty_state)

_log = logging.getLogger(__name__)


class _HubOrderList(QListWidget):
    """Customize side-list with manual drag-reorder.

    Qt's InternalMove QDrag is modal and unreliable under
    synthetic/offscreen input (verified 2026-12-29: press-move-
    release left order unchanged), so reorder by tracking the
    mouse row directly. Works identically on a real PC, gives
    live feedback as the row moves, and Alt+Up/Down reorders
    from the keyboard. Emits rowsMoved via the model signal
    contract the dialog already listens to (``reordered``)."""

    reordered = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._drag_row = None
        self.setDragDropMode(QListWidget.NoDragDrop)
        self.setSelectionMode(QListWidget.SingleSelection)
        self.setCursor(Qt.OpenHandCursor)
        self.setToolTip("Drag to reorder · Alt+↑/↓ moves selected")

    def _row_at(self, y):
        if self.count() == 0:
            return None
        row = self.row(self.itemAt(max(1, self.viewport().width() // 2), y))
        if row < 0:
            row = 0 if y < 0 else self.count() - 1
        return row

    def _move(self, src, dst):
        if src is None or dst is None or src == dst:
            return False
        item = self.takeItem(src)
        self.insertItem(dst, item)
        self.setCurrentRow(dst)
        self.reordered.emit()
        return True

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_row = self._row_at(event.position().y())
            if self._drag_row is not None:
                self.setCurrentRow(self._drag_row)
                self.setCursor(Qt.ClosedHandCursor)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        # _drag_row is only set by a left press and cleared on
        # release; don't also require buttons() (synthetic drag
        # drivers don't report held buttons on move).
        if self._drag_row is not None:
            dst = self._row_at(event.position().y())
            if self._move(self._drag_row, dst):
                self._drag_row = dst
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_row = None
        self.setCursor(Qt.OpenHandCursor)
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.modifiers() & Qt.AltModifier and event.key() in (
                Qt.Key_Up, Qt.Key_Down):
            row = self.currentRow()
            dst = row + (-1 if event.key() == Qt.Key_Up else 1)
            if 0 <= row < self.count() and 0 <= dst < self.count():
                self._move(row, dst)
            event.accept()
            return
        super().keyPressEvent(event)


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


# Hub palette (Caleb 2026-12-29, full-hub photo): team colour is an
# accent only -- top bar, franchise eyebrow/rule, Continue hero.
# Every other hub widget carries a CONSTANT pop colour below, the
# same for every club, on neutral graphite surfaces.  Before this,
# tiles/strip/panels all derived from the club primary over
# blue-tinted panels, so a blue club (Leafs/Lightning, primaries
# #003E7E/#002868) rendered as one lifeless blue wash and the
# eyebrow/hero border were near-invisible on the dark page.
HUB_SURFACE = {
    # Caleb 2026-12-29 (customize film): "Too grey."  Deep ink
    # surfaces with real blue/warm depth underneath the category
    # tints -- not neutral graphite, not a team-colour wash.
    "bg": "#0c1018",
    "panel": "#171d29",
    "panel_alt": "#1f2736",
    "head": "#263144",
    "border": "rgba(190,205,230,0.40)",
}
HUB_POP = {
    # Caleb 2026-12-29 (hub film): a bit more colourful than all-silver,
    # but ONE muted family -- ice tiles / blue family (royal panels, slate strip) -- assigned by
    # widget category, never a different bright hue per widget.
    # Caleb: blue better, no yellow/silver -- deep navy tiles, blue panels.
    "navy": "#1d3f7d", "gold": "#7fb0ff", "ice": "#1d3f7d", "orange": "#fb923c", "coral": "#f87171",
    "red": "#ef4444", "green": "#22c55e", "lime": "#a3e635",
    "teal": "#2dd4bf", "sky": "#38bdf8", "violet": "#a78bfa",
    "pink": "#f472b6",
    "royal": "#3d7bff", "slate": "#648fd1",
}
# One constant hue per nav tile (icon chip + top border).
HUB_TILE_HUES = {
    "ROSTER": "ice", "INBOX": "ice", "SCHEDULE": "ice",
    "TEAM STATS": "ice", "LINES": "ice", "TRADES": "ice",
    "SCOUTING": "ice", "STAFF": "ice", "TACTICS": "ice",
    "STANDINGS": "ice", "PRACTICE": "ice",
    "SEASON GOALS": "ice", "OFFSEASON": "ice",
    "JERSEYS": "ice", "GM RELATIONS": "ice",
    "GM OPTIONS": "ice",
}
# One constant hue per stat-strip cell (label + top border).
HUB_STRIP_HUES = {
    "record": "slate", "points": "slate", "gf": "slate",
    "ga": "slate", "pp": "slate", "pk": "slate",
    "streak": "slate", "cap": "slate",
}
# Widget header boxes use the same deep navy blue as the
# Roster/Inbox/Schedule/Standings nav tiles (Caleb 2026-12-29);
# panel bodies stay royal blue.
HUB_HEADER_HUE = "navy"
# Header TEXT stays bright #b9d4fa so NEXT GAME / ATLANTIC
# DIVISION etc read clearly on the deep navy header box.
HUB_HEADER_TEXT = "#b9d4fa"
# One constant hue per hub panel body/border.
HUB_PANEL_HUES = {
    "NEXT GAME": "royal", "DIVISION": "royal",
    "TEAM LEADERS": "royal", "RECENT FORM": "royal",
    "SCHEDULE": "royal", "INJURIES & MORALE": "royal",
    "MORALE": "royal", "TOP PROSPECTS": "royal",
    "MILESTONES & ICONIC GAMES": "royal", "ICONIC GAMES": "royal",
    "INBOX \u2014 RECENT": "royal",
}

# Bare-bones hub (Caleb 2026-12-29): Christmas-tree pops gone.
# Neutral surfaces, distinct silver borders, gold/team accent only
# in header/hero.  Player adds/removes/rearranges created widgets.
HUB_WIDGET_GROUPS = {
    "tiles": (("roster","Roster"),("inbox","Inbox"),("schedule","Schedule"),
        ("stats","Team Stats"),("lines","Lines"),("trades","Trades"),
        ("scouting","Scouting"),("staff","Staff"),("tactics","Tactics"),
        ("standings","Standings"),("practice","Practice"),
        ("goals","Season Goals"),("offseason","Offseason"),
        ("jerseys","Jerseys"),("gmrels","GM Relations"),("gmopts","GM Options")),
    "strip": (("record","Record"),("points","Points"),("gf","Goals / Game"),
        ("ga","Against / Game"),("pp","Power Play"),("pk","Penalty Kill"),
        ("streak","Streak"),("cap","Cap Space")),
    "panels": (("next","Next Game"),("stand","Division"),
        ("lead","Leaders / Ones to Watch"),("form","Opening Stretch / Recent Form"),
        ("inj","Injuries & Morale"),("prosp","Top Prospects"),
        ("mile","Milestones & Iconic Games"),("inbox","Inbox — Recent"),
        # Phase 2 opt-in panels (Caleb 2026-12-30): real-data
        # builders in native_ui/hub_widgets_data.py, grouped in
        # Customize under Front Office / Team / League / Yours.
        # Bare-bones default below is unchanged.
        ("cap_expiring","Cap & Expiring Contracts"),
        ("trade_watch","Trade Watch"),
        ("draft_picks","Draft Picks Owned"),
        ("key_dates","Key Dates"),
        ("goalie_tandem","Goalie Tandem"),
        ("special_teams","Special Teams"),
        ("injury_timeline","Injury Return Timeline"),
        ("line_performance","Line Performance"),
        ("morale_chemistry","Morale & Chemistry"),
        ("league_leaders","League Leaders"),
        ("playoff_race","Playoff Race"),
        ("around_league","Around the League"),
        ("rival_watch","Rival Watch"),
        ("pinned_players","Pinned Players"),
        ("prospect_watch","Prospect Watch"),
        ("milestone_watch","Milestone Watch"),
        ("trophy_case","Trophy Case"),
        ("headlines","Headlines")),
}
HUB_DEFAULT_VISIBLE = {
    "tiles": (),            # the sidebar does this; add them in Customize
    "strip": ("record","points","streak","cap"),
    "panels": ("next","stand","lead","inbox"),
}
# Joins them when the window has room (HubPage._spare_panels).
HUB_SECOND_ROW = ("form", "inj", "prosp", "mile")
# How a theme lays Home out until the player arranges it: what shows, in
# order, what joins in a tall window, and which widgets are wide.
HUB_LAYOUTS = {
    "matchup": {**HUB_DEFAULT_VISIBLE, "spare": HUB_SECOND_ROW},
    "office": {
        "tiles": ("roster", "lines", "tactics", "trades"),
        "strip": ("record", "points", "streak", "cap"),
        "panels": ("next", "inbox", "stand"),
        "wide": {"inbox": 2},
        "spare": ("lead", "inj", "trade_watch", "key_dates")},
    "scores": {
        "tiles": (),
        "strip": ("record", "points", "gf", "ga", "pp", "pk"),
        "panels": ("around_league", "next", "stand"),
        "wide": {"around_league": 2},
        "spare": ("league_leaders", "playoff_race", "lead", "form")},
    "stories": {
        "tiles": (),
        "strip": ("record", "points", "streak"),
        "panels": ("headlines", "next", "stand"),
        "wide": {"headlines": 2},
        "spare": ("mile", "lead", "around_league", "prosp")},
    "numbers": {
        "tiles": (),
        "strip": ("record", "points", "gf", "ga", "pp", "pk", "streak",
                  "cap"),
        "panels": ("line_performance", "special_teams", "goalie_tandem",
                   "stand"),
        "spare": ("next", "lead", "league_leaders", "form")},
    "simple": {
        "tiles": (),
        "strip": ("record", "points", "streak"),
        "panels": ("next", "stand", "inbox"),
        "wide": {"inbox": 2},
        "spare": ()},
}


def _hub_arrangement(name):
    """(visible, order, sizes) of one of HUB_LAYOUTS."""
    plan = HUB_LAYOUTS.get(name) or HUB_LAYOUTS["matchup"]
    visible, order, sizes = {}, {}, {}
    for group, defs in HUB_WIDGET_GROUPS.items():
        visible[group] = set(plan[group])
        first = plan[group] + (plan["spare"] if group == "panels" else ())
        if name == "matchup":
            first = ()          # the catalogue's own order
        order[group] = [*first, *(k for k, _l in defs if k not in first)]
        sizes[group] = (dict(plan.get("wide", {}))
                        if group == "panels" else {})
    return visible, order, sizes

# Phase 2 panel catalogue: key -> (Customize category, header,
# click screen, description).  Builders live in hub_widgets_data.
HUB_EXTRA_PANELS = {
    "cap_expiring": ("Front Office", "CAP & EXPIRING", "contracts",
                     "Cap space and contracts running out"),
    "trade_watch": ("Front Office", "TRADE WATCH", "trades",
                    "Offers, deadline and trade block"),
    "draft_picks": ("Front Office", "DRAFT PICKS OWNED", "draft",
                    "Picks your club holds, by year"),
    "key_dates": ("Front Office", "KEY DATES", "calendar",
                  "Countdown to deadline, draft, free agency"),
    "goalie_tandem": ("Team", "GOALIE TANDEM", "stats",
                      "Your goalies' form and workload"),
    "special_teams": ("Team", "SPECIAL TEAMS", "stats",
                      "Power play and penalty kill trend"),
    "injury_timeline": ("Team", "INJURY RETURNS", "morale",
                        "Who is out and when they are back"),
    "line_performance": ("Team", "LINE PERFORMANCE", "lines",
                         "Best and worst units by results"),
    "morale_chemistry": ("Team", "MORALE & CHEMISTRY", "morale",
                         "Dressing-room mood at a glance"),
    "league_leaders": ("League", "LEAGUE LEADERS", "stats",
                       "Scoring and goaltending leaders"),
    "playoff_race": ("League", "PLAYOFF RACE", "standings",
                     "Wildcard cut line and chasers"),
    "around_league": ("League", "AROUND THE LEAGUE", "schedule",
                      "Latest results across the league"),
    "rival_watch": ("League", "RIVAL WATCH", "standings",
                    "Track a rival club you choose"),
    "pinned_players": ("Yours", "PINNED PLAYERS", "roster",
                       "Players you pin, always on the hub"),
    "prospect_watch": ("Yours", "PROSPECT WATCH", "development",
                       "Prospects pushing for a call-up"),
    "milestone_watch": ("Yours", "MILESTONE WATCH", "history",
                        "Round numbers within reach"),
    "trophy_case": ("Yours", "TROPHY CASE", "history",
                    "Franchise honours and banners"),
    "headlines": ("Yours", "HEADLINES", "news",
                  "Latest stories from around the league"),
}


def _hub_rgba(hexstr, alpha):
    m = re.match(r"^#([0-9a-fA-F]{6})$", str(hexstr or "").strip())
    if not m:
        return hexstr
    n = int(m.group(1), 16)
    return "rgba(%d,%d,%d,%s)" % ((n >> 16) & 255, (n >> 8) & 255,
                                  n & 255, alpha)


# Portraits and club marks beside the rows of a Home widget.
_ROW_ICON = 24


class _NoteLabel(QLabel):
    """Takes no room while it has nothing to say."""

    def setText(self, text):
        super().setText(text)
        self.setVisible(bool(text))


class _Heading(QLabel):
    """A heading in ordinary letters, however the caller typed it."""

    def __init__(self, text=""):
        super().__init__(sentence(text))

    def setText(self, text):
        super().setText(sentence(text))


class _HubElideLabel(QLabel):
    """Single-line hub-row label that elides with … to its
    allotted width instead of squeezing its neighbour.

    A plain QLabel's minimumSizeHint is its full text, so in a
    narrow hub panel the layout stole width from the right-hand
    stat label and the tail of the line ('41 GP' on Felix
    Schulz's Team Leaders row) spilled onto a second line.  The
    name/subject side gives way; the stat side stays whole.
    ElideMiddle keeps both ends (name start and the trailing
    position/tag) readable; full text stays in the tooltip."""

    def __init__(self, text="", parent=None, elide=Qt.ElideMiddle):
        super().__init__(parent)
        self._full = str(text or "")
        self._elide = elide
        self._face = None       # a picture beside it that may give way
        self.setWordWrap(False)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        if self._full:
            self.setToolTip(self._full)
        self._apply()

    def set_full_text(self, text):
        self._full = str(text or "")
        self.setToolTip(self._full)
        self._apply()

    def full_text(self):
        return self._full

    def _apply(self):
        # Contents rect, not widget width: padding/margins eat into
        # the text area and eliding to the full width clipped the
        # last glyphs.
        w = self.contentsRect().width()
        need = self.fontMetrics().horizontalAdvance(self._full)
        if self._face is not None and w > 0:
            # A whole name beats a face: the picture goes when the name
            # fits only without it, and stays when that wouldn't help.
            takes = self._face.width() + 6
            bare = w if self._face.isHidden() else w + takes
            drop = bare - takes < need <= bare
            if drop != self._face.isHidden():
                self._face.setVisible(not drop)
        if w <= 0 or need <= w:
            super().setText(self._full)
            return
        # "Felix Schulz  G" in a tight row is "F. Schulz  G", not
        # "Felix…lz  G". Two spaces before the position mark a player.
        person = re.match(r"([^\W\d_])[^\W\d_]+ (\S.*?  [A-Z]{1,2}\b.*)",
                          self._full)
        short = f"{person[1]}. {person[2]}" if person else self._full
        if self.fontMetrics().horizontalAdvance(short) <= w:
            super().setText(short)
            return
        super().setText(self.fontMetrics().elidedText(
            short, self._elide, w))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply()

    def changeEvent(self, event):
        super().changeEvent(event)
        # Stylesheet font-size lands after construction (style_text);
        # without this the label kept text elided for the old font
        # until the next resize.
        if event.type() in (QEvent.StyleChange, QEvent.FontChange):
            self._apply()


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
        _log.debug("suppressed exception", exc_info=True)
    return sum(1 for m in msgs if not _msg_is_read(m))


def _delegate_auto_lines(team):
    """Set-lines delegate: Auto Best all lines/units, saved to
    team.lineup (same builder the Lines screen uses)."""
    from auto_lineup import build_auto_lineup
    players = list(getattr(team, "roster", None) or [])
    fresh = build_auto_lineup(players)
    if not fresh:
        return False
    lineup = getattr(team, "lineup", None)
    if not isinstance(lineup, dict):
        team.lineup = {}
        lineup = team.lineup
    lineup.update(fresh)
    try:
        team._lines_cleared_by_gm = False
    except Exception:
        _log.debug("suppressed exception", exc_info=True)
    return True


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
        self.sidebar = None     # set by attach()
        self._page = None
        self._on_main_menu = True
        self._loading = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.setSpacing(8)

        # Brand: the official PD logo
        brand_box = QHBoxLayout()
        brand_box.setSpacing(10)
        brand = BrandMark(LOGO, 38, look="app")
        self._brand = brand
        # Approved menu identity: static HOCKEY MANAGER sub-brand.
        # (Breadcrumb-under-brand replaced it and read as a redundant
        # "HUB" on the hub / broke the approved main menu.)
        brand_sub = QLabel("HOCKEY MANAGER")
        brand_sub.setObjectName("brand-sub")
        brand_sub.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Preferred)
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
        self.home_btn = NavPush("HOME")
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
        # Team colour lives here (top bar) + the hub hero/header
        # only; constant gold until a career club is known.
        self.set_team_accent(HUB_POP["gold"])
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
            btn = NavTool()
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
        self._end = layout.count()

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
        self.inbox_btn = NavPush("INBOX")
        self.inbox_btn.setObjectName("nav-btn")
        self.inbox_btn.setCheckable(True)
        self.inbox_btn.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Preferred)
        self.inbox_btn.setCursor(Qt.PointingHandCursor)
        self.inbox_btn.clicked.connect(self._main.show_inbox)
        layout.addWidget(self.inbox_btn)

        self.save_btn = NavPush("SAVE")
        self.save_btn.setObjectName("nav-btn")
        self.save_btn.setCheckable(True)
        self.save_btn.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Preferred)
        self.save_btn.setCursor(Qt.PointingHandCursor)
        self.save_btn.clicked.connect(lambda: self._main.show_screen("save"))
        layout.addWidget(self.save_btn)

        # GAME menu: setup/load/settings/multiplayer/shortcuts live
        # here (formerly a second menu row + two more topbar buttons).
        self.game_btn = NavTool()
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
        # "?" opens it too; it must not be where a page's focus starts.
        self.shortcuts_btn.setFocusPolicy(Qt.NoFocus)
        self.shortcuts_btn.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        self.shortcuts_btn.setCursor(Qt.PointingHandCursor)
        self.shortcuts_btn.setToolTip("Keyboard shortcuts (?)")
        self.shortcuts_btn.setAccessibleName("Keyboard shortcuts")
        self.shortcuts_btn.clicked.connect(
            lambda: self._main.show_shortcuts_dialog())
        layout.addWidget(self.shortcuts_btn)
        self._apply_nav_labels(self.width())
        self._apply_chrome_visibility()

    def attach(self, sidebar):
        """The sidebar has taken the navigation buttons. What is left is
        the page's own header: where you are, search, the day, Continue."""
        self.sidebar = sidebar
        layout = self.layout()
        for btn, name in ((self.back_btn, "back"), (self.fwd_btn, "forward"),
                          (self.shortcuts_btn, "help")):
            btn.setText("")
            btn.setFixedWidth(32)
            btn._glyph = name
        self.page_title = PageTitle()
        self.jump = JumpBox(self._main)
        self.jump.setFixedWidth(300)
        self.day_label = QLabel("")
        self.day_label.setObjectName("day-label")
        self.continue_btn = QPushButton("Continue")
        self.continue_btn.setObjectName("go-btn")
        self.continue_btn.setToolTip("Play on to the next day (Space)")
        self.continue_btn.setCursor(Qt.PointingHandCursor)
        self.continue_btn.clicked.connect(
            lambda _c=False: self._main.on_continue())
        at = layout.indexOf(self.fwd_btn) + 1
        layout.insertSpacing(at, 8)
        layout.insertWidget(at + 1, self.page_title)
        end = layout.indexOf(self.degraded_badge)
        layout.insertWidget(end, self.jump)
        layout.insertSpacing(end + 1, 10)
        layout.insertWidget(layout.indexOf(self.shortcuts_btn),
                            self.day_label)
        layout.addWidget(self.continue_btn)
        self._dress_header()
        self._apply_chrome_visibility()

    def _dress_header(self):
        """Glyphs and colours that come from the look being drawn."""
        if self.sidebar is None:
            return
        for btn in (self.back_btn, self.fwd_btn, self.shortcuts_btn):
            btn.setIcon(icons.icon(btn._glyph, skin.QColor(TOKENS["muted"])))
        self.continue_btn.setIcon(
            icons.icon("play", skin.plain(skin.on_button()), 14))

    def refresh_context(self):
        """Record and date, always current, on every page."""
        if self.sidebar is None:
            return
        game = getattr(self._main, "game", None)
        gm = getattr(game, "game_manager", None) or game
        team = getattr(gm, "user_team", None) or getattr(
            game, "user_team", None)
        day = getattr(gm, "current_date", None) or getattr(
            game, "current_date", None)
        bits = []
        if team is not None:
            bits.append("%s-%s-%s" % tuple(
                getattr(team, k, 0) or 0
                for k in ("wins", "losses", "ot_losses")))
        if hasattr(day, "strftime"):
            bits.append(day.strftime("%a %b ") + "%d, %d" % (day.day,
                                                             day.year))
        self.day_label.setText("   ".join(bits))

    def set_page(self, name, title):
        """The page on screen. The main menu and the new-career wizard
        fill the window; Home has the day and Continue on the page."""
        self._page = name
        if self.sidebar is None:
            return
        self.page_title.setText(title)
        self._apply_chrome_visibility()
        self.refresh_context()

    def set_team_accent(self, accent):
        """Top-bar team accent: bottom rule, sub-brand, checked-nav
        underline.  The one place club colour runs app-wide; hub
        widgets below it use the constant HUB_POP palette."""
        if getattr(self, "_team_accent", None) == accent:
            return
        self._team_accent = accent
        with skin.app_look():
            self.setStyleSheet(
                "QWidget#topbar { background-color: %s;"
                " border-bottom: 1px solid %s; }"
                "QLabel#brand-sub { color: %s; }"
                "QPushButton#nav-btn:checked { color: #ffffff;"
                " background-color: %s;"
                " border-bottom: 3px solid %s; }"
                "QToolButton#nav-btn { background: transparent; border: none;"
                f" color: {TOKENS['muted']}; font-size: 13px; font-weight: 700;"
                " letter-spacing: 1px; padding: 7px 34px 7px 10px; }"
                "QToolButton#nav-btn:hover { color: #ffffff;"
                " background-color: %s; }"
                "QToolButton#nav-btn:checked { color: #ffffff;"
                " background-color: %s;"
                " border-bottom: 3px solid %s; }"
                "QToolButton#nav-btn:disabled { color: #55617a; }"
                # Pass9 footage: the 18px dropdown arrow was the only route
                # to LEAGUE > Watch Live and was missed on first pass.
                # Wider, visibly separated arrow target.
                "QToolButton#nav-btn::menu-button { border: none;"
                " border-left: 1px solid rgba(255,255,255,0.16);"
                " width: 26px; }"
                % (HUB_SURFACE["panel"],
                   TOKENS["border"] if self.sidebar is not None else accent,
                   accent,
                   HUB_SURFACE["head"], accent,
                   HUB_SURFACE["head"], HUB_SURFACE["head"], accent))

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
        # HOME differs from the section chrome: with a career it is
        # reachable from every screen incl. the main menu; without
        # one (or over loading) it promises a hub that does not
        # exist. It was omitted here, so it showed pre-career.
        self.home_btn.setVisible(
            bool(self._has_career and not self._loading))
        if self.sidebar is None:
            return
        whole = self._page in ("main_menu", "setup")
        side = show and not whole
        # A tool bar shows its widget itself: hide the bar, not the widget.
        holder = getattr(self.sidebar, "holder", None)
        if holder is not None:
            holder.setVisible(side)
        self._brand.setVisible(not side)
        self._brand_sub.setVisible(not side)
        for part in (self.jump, self.day_label, self.back_btn, self.fwd_btn):
            part.setVisible(side)
        self.page_title.setVisible(not whole and not self._loading)
        self.continue_btn.setVisible(side and self._page != "hub")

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
        self.refresh_context()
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
        if self.sidebar is not None:
            self.sidebar.fit(w)
            self.jump.setFixedWidth(200 if w < 1280 else 300)
            self.layout().setContentsMargins(14, 7, 14, 7)
            super().resizeEvent(event)
            return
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

    @classmethod
    def _team_accent(cls, primary):
        """Club primary lifted until it reads as an accent on the
        dark hub.  Leafs/Lightning primaries are near-black blue
        (#003E7E/#002868): used raw, the eyebrow and hero border
        vanished.  HSL lightness lift keeps the club hue vivid
        (mix-to-white greys it, RGB scaling turns it cyan);
        bright primaries (Bruins gold) pass through."""
        c = cls._hex_rgb(primary)
        if not c:
            return HUB_POP["gold"]
        import colorsys
        h, light, sat = colorsys.rgb_to_hls(
            c[0] / 255.0, c[1] / 255.0, c[2] / 255.0)
        if light >= 0.42:
            return primary
        # Achromatic primaries (black) stay grey, not tinted.
        r, g, b = colorsys.hls_to_rgb(
            h, 0.42, max(sat, 0.55) if sat >= 0.08 else 0.0)
        return "#%02x%02x%02x" % (round(r * 255), round(g * 255),
                                  round(b * 255))

    def _team_colors(self, team_name):
        """Return (primary, deep, soft, wash, glow) from real team data."""
        primary = HUB_POP["gold"]
        secondary = None
        try:
            from team_identity_system import NHLTeamIdentity
            ident = NHLTeamIdentity()
            tc = ident.get_team_colors(team_name or '')
            if tc and self._hex_rgb(getattr(tc, 'primary', '')):
                primary = tc.primary
            if tc and self._hex_rgb(getattr(tc, 'secondary', '')):
                secondary = tc.secondary
        except Exception:
            _log.debug("suppressed in _team_colors", exc_info=True)
        # Remembered for the My Team hub preset.
        self._hub_team_primary = primary
        self._hub_team_secondary = secondary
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
        # QWidget subclass: without this the #hub-page background
        # (theme background role) never paints and the dark app
        # backdrop shows through light themes.
        self.setAttribute(Qt.WA_StyledBackground, True)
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
        self._outer.setContentsMargins(16, 10, 16, 0)
        self._outer.setSpacing(0)
        self._has_career = False

        self._hero_fg = "#ffffff"
        self._hub_visible, self._hub_order = self._load_widget_prefs()
        self._hub_sizes = self._load_widget_sizes()
        self._hub_own = self._load_own_layout()
        self._hub_given = copy.deepcopy(self._arranged())
        self._hub_edit = False
        self._hub_drag = None
        # Hub colour autonomy (Phase 1): theme + per-widget paint
        # overrides + widget config live in QSettings (global,
        # MP-safe -- never in the save file).  Untouched = Dynasty
        # Navy default, pixel-faithful to the approved hub.
        self._hub_theme = _hub_theme.default_theme()
        self._hub_theme_preset = "dynasty_navy"
        self._hub_paint = {}
        self._hub_widget_config = {}
        self._hub_ctx = None
        self._hub_team_primary = None
        self._hub_team_secondary = None
        try:
            _st = QSettings("Puck Dynasty", "Hub")
            self._hub_theme = _hub_theme.load_current_theme(_st)
            self._hub_theme_preset = str(
                _st.value("hub_theme/preset", "dynasty_navy")
                or "dynasty_navy")
            _raw = _st.value("hub_theme/paint_overrides", "")
            if _raw:
                _parsed = json.loads(str(_raw))
                if isinstance(_parsed, dict):
                    self._hub_paint = {
                        str(k): {str(a): str(b) for a, b in v.items()
                                 if _hub_theme.normalize_hex(str(b))}
                        for k, v in _parsed.items()
                        if isinstance(v, dict)}
            _raw_cfg = _st.value("hub_theme/widget_config", "")
            if _raw_cfg:
                _parsed_cfg = json.loads(str(_raw_cfg))
                if isinstance(_parsed_cfg, dict):
                    self._hub_widget_config = _parsed_cfg
        except Exception:
            _log.debug("suppressed hub theme load", exc_info=True)
        self._panel_user_hidden = {
            k for k, _l in HUB_WIDGET_GROUPS["panels"]
            if k not in self._hub_visible["panels"]}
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
        # The window's header says all this; only a hub shown without one
        # (the pre-career page, tests) draws it here.
        self._head_box = QWidget()
        self._head_box.setStyleSheet("background: transparent;")
        fhead = QHBoxLayout(self._head_box)
        fhead.setContentsMargins(0, 0, 0, 0)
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
        self._outer.addWidget(self._head_box)

        # thin rule
        rule = QFrame()
        self._hub_rule = rule
        if getattr(self._main, "sidebar", None) is not None:
            self._head_box.hide()
            rule.hide()
        rule.setObjectName("hub-rule")
        rule.setFixedHeight(1)
        self._outer.addWidget(rule)
        self._outer.addSpacing(3)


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
        # Left: what is next and whether anything is in the way.
        # Right: the button that plays it.
        hero_l = QVBoxLayout(self.hero)
        hero_l.setContentsMargins(20, 12, 16, 12)
        hero_l.setSpacing(6)
        hero_top = QHBoxLayout()
        hero_top.setSpacing(12)
        hero_mid = QVBoxLayout()
        hero_mid.setSpacing(3)
        self.hero_next = QLabel("Next: \u2014")
        self.hero_next.setObjectName("hub-hero-next")
        self.hero_next.setWordWrap(True)
        self.hero_next.setMinimumWidth(0)
        hero_mid.addWidget(self.hero_next)
        # With a game ahead the two clubs say it better than the line.
        self.matchup = Matchup()
        hero_mid.addWidget(self.matchup)
        state = QHBoxLayout()
        state.setSpacing(12)
        self.ready_pill = QLabel("\u25cf Ready to play")
        self.ready_pill.setObjectName("hub-ready-pill")
        self.ready_pill.setWordWrap(False)
        self.ready_pill.setMaximumWidth(460)
        state.addWidget(self.ready_pill)
        # auto-advance status note (mirrors web th-auto-note)
        self.auto_note = _NoteLabel("")
        self.auto_note.setAttribute(
            Qt.WA_TransparentForMouseEvents, True)
        self.auto_note.setObjectName("hub-auto-note")
        state.addWidget(self.auto_note)
        state.addStretch()
        hero_mid.addLayout(state)
        hero_top.addLayout(hero_mid, 1)
        hero_top.addSpacing(14)
        self.auto_btn = QPushButton("Auto-advance")
        self.auto_btn.setObjectName("hub-auto-btn")
        self.auto_btn.setCursor(Qt.PointingHandCursor)
        self.auto_btn.clicked.connect(self._on_auto_advance)
        hero_top.addWidget(self.auto_btn)
        self.hero_go = QFrame()
        self.hero_go.setObjectName("hub-hero-go")
        self.hero_go.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        go = QHBoxLayout(self.hero_go)
        go.setContentsMargins(18, 9, 14, 9)
        go.setSpacing(10)
        hero_title = _Heading("CONTINUE SEASON")
        hero_title.setObjectName("hub-hero-title")
        self.hero_title = hero_title
        go.addWidget(hero_title)
        self.hero_arrow = QLabel("\u2192")
        self.hero_arrow.setObjectName("hub-hero-arrow")
        self.hero_arrow.setAlignment(Qt.AlignCenter)
        go.addWidget(self.hero_arrow)
        hero_top.addWidget(self.hero_go, 0, Qt.AlignVCenter)
        # Child labels ate the hero click (only bare frame area
        # continued); make every hero label click-transparent.
        for _lab in (self.ready_pill, hero_title, self.hero_arrow,
                     self.hero_next):
            _lab.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        # New career and load get a line of their own; once a career is
        # running that line is empty and takes no room.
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
        hero_foot.addStretch()
        hero_l.addLayout(hero_top)
        hero_l.addLayout(hero_foot)
        self._outer.addWidget(self.hero)
        self._outer.addSpacing(8)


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
        self.first_tasks_head = _Heading("FIRST TASKS — START HERE")
        self.first_tasks_head.setObjectName("hub-first-tasks-head")
        lay.addWidget(self.first_tasks_head)
        self._first_tasks_rows = QVBoxLayout()
        self._first_tasks_rows.setSpacing(4)
        lay.addLayout(self._first_tasks_rows)
        self.first_tasks.hide()
        self._outer.addWidget(self.first_tasks)
        self._outer.addSpacing(3)

    def _build_tiles(self):
        """Build primary and secondary navigation tiles."""
        # ---- primary tiles: ROSTER / INBOX / SCHEDULE / TEAM STATS ----
        tile_grid = QGridLayout()
        self._tile_grid = tile_grid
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
            tile = self._make_nav_tile(label, icon, screen, big=True, key=key)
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
        self._outer.addSpacing(3)

        # Lane J density: no "MORE" label row -- it cost the Atlantic
        # panel its 8th row when the blockers card is up.
        self._more_label = None

        # ---- secondary tiles (same grid; customize relayouts) ----
        more_grid = tile_grid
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
                                       sub=sub, key=key)
            more_grid.addWidget(tile, 1, i % 4)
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
                                       sub=sub, key=key)
            more_grid.addWidget(tile, 2, i % 4)
            self._nav_tiles[key] = tile
        self._relayout_tiles()


    def _build_strip(self):
        """Build the 8-block stat strip."""
        # ---- stat strip (8 blocks) ----
        strip = QHBoxLayout()
        self._strip_layout = strip
        strip.setSpacing(10)
        self._strip = {}
        strip_defs = [
            ("record", "RECORD"), ("points", "POINTS"),
            ("gf", "GOALS / GM"), ("ga", "AGAINST / GM"),
            ("pp", "POWER PLAY"), ("pk", "PENALTY KILL"),
            ("streak", "STREAK"), ("cap", "CAP SPACE"),
        ]
        for key, label in strip_defs:
            cell = self._make_strip_cell(label, key)
            strip.addWidget(cell, 1)
            self._strip[key] = cell
        self._outer.addLayout(strip)
        self._outer.addSpacing(3)
        self._relayout_strip()


    def _build_panels(self):
        """Build the panels grid."""
        # ---- panels grid (4 columns, matching HTML .th-panels) ----
        panels = QGridLayout()
        panels.setSpacing(10)
        self._panels_grid = panels
        self.panel_next = self._make_panel("NEXT GAMES", click_screen="schedule", key="next")
        self.panel_next.setMinimumHeight(116)
        # No AlignTop here: aligned widgets overflow their grid cell
        # when taller than the row (Atlantic panel overlapped the
        # INJURIES panel and its last rows were cut in footage).
        panels.addWidget(self.panel_next, 0, 0)
        self.panel_stand = self._make_panel("DIVISION", click_screen="standings", key="stand")
        # Head + header + 8 rows at 17px + margins; below this the
        # grid compresses rows into each other.
        self.panel_stand.setMinimumHeight(170)
        panels.addWidget(self.panel_stand, 0, 1)
        self.panel_lead = self._make_panel("TEAM LEADERS", click_screen="stats", key="lead")
        panels.addWidget(self.panel_lead, 0, 2, Qt.AlignTop)
        self.panel_form = self._make_panel("RECENT FORM", click_screen="schedule", key="form")
        panels.addWidget(self.panel_form, 0, 3, Qt.AlignTop)
        # Batch D: the 7 HTML panels the native hub was missing
        # SCHEDULE panel merged away (lane B): Next Game + Opening
        # Stretch/Recent Form already carry the fixtures; a third
        # schedule list was pure duplication.  Widget kept (hidden)
        # so references/customize state stay stable.
        self.panel_sched = self._make_panel("SCHEDULE", click_screen="schedule", key="sched")
        self.panel_sched._hub_auto_hidden = True
        panels.addWidget(self.panel_sched, 1, 0)
        self.panel_inj = self._make_panel(
            "INJURIES & MORALE", click_screen="morale", key="inj")
        panels.addWidget(self.panel_inj, 1, 1)
        # Morale folds into the injuries panel (same destination);
        # widget kept hidden for reference stability.
        self.panel_morale = self._make_panel("MORALE", click_screen="morale", key="morale")
        self.panel_morale._hub_auto_hidden = True
        panels.addWidget(self.panel_morale, 1, 2)
        self.panel_prosp = self._make_panel("TOP PROSPECTS", click_screen="development", key="prosp")
        panels.addWidget(self.panel_prosp, 1, 3)
        self.panel_mile = self._make_panel(
            "MILESTONES & ICONIC GAMES", click_screen="history",
            key="mile")
        panels.addWidget(self.panel_mile, 2, 0)
        self.panel_iconic = self._make_panel("ICONIC GAMES", click_screen="history", key="iconic")
        self.panel_iconic._hub_auto_hidden = True
        panels.addWidget(self.panel_iconic, 2, 1)
        self.panel_inbox = self._make_panel("INBOX \u2014 RECENT", click_screen="inbox", key="inbox")
        panels.addWidget(self.panel_inbox, 2, 2)
        # Phase 2 opt-in panels: created hidden, shown only when
        # the player adds them in Customize (default unchanged).
        self._extra_panels = {}
        for _k, (_cat, _head, _screen, _desc) in \
                HUB_EXTRA_PANELS.items():
            _panel = self._make_panel(_head, click_screen=_screen,
                                      key=_k)
            _panel.hide()
            setattr(self, "panel_" + _k, _panel)
            self._extra_panels[_k] = _panel
            panels.addWidget(_panel, 3, 0)
        panels.setColumnStretch(0, 11)
        panels.setColumnStretch(1, 16)
        panels.setColumnStretch(2, 13)
        panels.setColumnMinimumWidth(2, 290)    # leaders' names whole at 1024
        panels.setColumnStretch(3, 10)
        # Panels take the spare height (row stretch in
        # _relayout_panels distributes it): a bare addStretch here
        # left the preseason hub's bottom third as dead navy sea
        # above the ticker (polish lane 3).
        self._outer.addLayout(panels, 1)


    def _build_ticker(self):
        """Build the scrolling ticker."""
        # ---- ticker (bottom, scrolling marquee) ----
        tick_wrap = QHBoxLayout()
        tick_wrap.setSpacing(0)
        tick_wrap.setContentsMargins(0, 0, 0, 0)
        tick_label = QLabel("Scores")
        self._ticker_label = tick_label
        tick_label.setObjectName("hub-ticker-label")
        tick_wrap.addWidget(tick_label)
        from native_ui.widgets.ticker import Ticker
        self.ticker = Ticker("Loading scores\u2026")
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
        foot.setContentsMargins(0, 2, 0, 2)
        foot.setSpacing(18)
        foot.addStretch()
        self.edit_layout_btn = QPushButton("Edit Layout")
        self.edit_layout_btn.setObjectName("hub-exit-btn")
        self.edit_layout_btn.setCheckable(True)
        self.edit_layout_btn.setToolTip(
            "Drag widgets to move them; drag a corner to expand")
        self.edit_layout_btn.setCursor(Qt.PointingHandCursor)
        self.edit_layout_btn.toggled.connect(self._set_hub_edit)
        foot.addWidget(self.edit_layout_btn)
        self.customize_btn = QPushButton("Customize Home Screen")
        self.customize_btn.setObjectName("hub-exit-btn")
        self.customize_btn.setToolTip(
            "Choose which widgets appear on your home screen")
        self.customize_btn.setCursor(Qt.PointingHandCursor)
        self.customize_btn.clicked.connect(self._open_customize_menu)
        foot.addWidget(self.customize_btn)
        self.exit_btn = QPushButton("Exit")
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

        self._apply_base_styles()

    # ---------- hub theme (Phase 1 colour autonomy) ----------
    def _roles(self):
        return self._hub_theme["roles"]

    def _extras(self):
        return self._hub_theme["extras"]

    def _tok(self, name):
        """Theme-aware text token for hub fills.  Default theme
        extras carry the exact TOKENS values, so the approved
        hub renders identically; light themes get dark text."""
        if self is None or not hasattr(self, "_hub_theme"):
            return TOKENS.get(name, TOKENS["muted"])
        ex = self._extras()
        mapping = {
            "text": ex.get("text"), "text_strong": ex.get("text_strong"),
            "text_soft": ex.get("text"), "muted": ex.get("muted"),
            "muted2": ex.get("muted"), "faint": ex.get("faint"),
        }
        return mapping.get(name) or TOKENS.get(name, TOKENS["muted"])

    def _is_default_theme(self):
        return self._roles() == _hub_theme.default_theme()["roles"]

    def _paint_override(self, group, key):
        return self._hub_paint.get("%s:%s" % (group, key), {})

    def _save_paint(self):
        try:
            st = QSettings("Puck Dynasty", "Hub")
            st.setValue("hub_theme/paint_overrides",
                        json.dumps(self._hub_paint))
            st.sync()
        except Exception:
            _log.debug("suppressed paint save", exc_info=True)

    def _save_widget_config(self):
        try:
            st = QSettings("Puck Dynasty", "Hub")
            st.setValue("hub_theme/widget_config",
                        json.dumps(self._hub_widget_config))
            st.sync()
        except Exception:
            _log.debug("suppressed widget config save", exc_info=True)

    def _apply_hub_theme(self, theme, preset=None, save=False):
        """Apply a theme to the live hub (preview or commit).
        Per-widget paint overrides are NOT stomped."""
        theme, warnings = _hub_theme.ensure_contrast(theme)
        _prev_text = self._extras().get("text", "#ffffff")
        self._hub_theme = theme
        if preset is not None:
            self._hub_theme_preset = preset
        skin.enter("hub", not self._is_default_theme())
        self._apply_base_styles()
        self._restyle_hub_widgets()
        if getattr(self, "_hub_team_primary", None):
            try:
                self._refresh_apply_theming(
                    self._hub_team_primary, None, None)
            except Exception:
                _log.debug("suppressed hero retheme", exc_info=True)
        # Panel rows carry inline text colours from fill time;
        # if the old text would be unreadable on the new theme
        # (dark<->light flip), refill from live data.
        if (getattr(self, "_hub_ctx", None)
                and not getattr(self, "_refreshing", False)
                and _hub_theme.contrast_ratio(
                    _prev_text, theme["extras"]["surface"]) < 4.5):
            try:
                self.refresh(self._hub_ctx[0])
            except Exception:
                _log.debug("suppressed theme refill", exc_info=True)
        if save:
            try:
                st = QSettings("Puck Dynasty", "Hub")
                _hub_theme.save_current_theme(st, theme)
                st.setValue("hub_theme/preset",
                            self._hub_theme_preset)
                st.sync()
            except Exception:
                _log.debug("suppressed theme save", exc_info=True)
        return warnings

    def _restyle_hub_widgets(self):
        for key, tile in getattr(self, "_nav_tiles", {}).items():
            self._style_nav_tile(tile, key)
        for key, cell in getattr(self, "_strip", {}).items():
            self._style_strip_cell(cell, key)
        for key, _label, attr in self._PANEL_DEFS:
            panel = getattr(self, attr, None)
            if panel is not None:
                self._style_panel(panel, key)
        for panel in (getattr(self, "panel_sched", None),
                      getattr(self, "panel_morale", None),
                      getattr(self, "panel_iconic", None)):
            if panel is not None:
                self._style_panel(panel, getattr(
                    panel, "_hub_key", "next"))

    def _border_for(self, hue):
        # Default theme: legacy hue border exactly.  Custom
        # themes: accent role visibly drives borders.
        if self._is_default_theme():
            return hue
        return _hub_theme.mix(hue, self._roles()["accent"], 0.35)

    def _tint(self, hue, alpha, over=None):
        """Gradient stop colour: legacy rgba on the default theme
        (pixel-faithful), opaque mix on custom themes so light
        themes don't blend into the dark app backdrop."""
        if self._is_default_theme():
            return _hub_rgba(hue, alpha)
        base = over or self._roles()["background"]
        return _hub_theme.mix(base, hue, alpha)

    def _follows_app(self):
        """Home wears the app's look: its own colours are untouched, and
        the app isn't in the navy these hues were drawn for. A widget
        painted by hand keeps its paint (`_painted`)."""
        return (self._is_default_theme()
                and skin.active()["palette"] != "navy")

    @staticmethod
    def _painted(paint, house, share=1.0):
        """The paint a widget was given, mixed into the look's panel, or
        the house colour when it has none."""
        if not paint:
            return house
        return skin.drawn(_hub_theme.mix(skin.tone("panel"), paint, share))

    def _style_nav_tile(self, frame, key):
        roles = self._roles()
        ov = self._paint_override("tiles", key)
        if self._follows_app():
            body = ov.get("body")
            ink = skin.drawn(_hub_theme.best_text_on(body)) if body else None
            icon = ov.get("header")
            frame._hue = roles["tiles"]
            big = getattr(frame, "_big", True)
            frame.setStyleSheet(
                "#hub-nav-tile { background: %s; border: 1px solid %s;"
                " border-radius: 6px; }"
                % (self._painted(body, TOKENS["panel_alt"]),
                   TOKENS["border"]))
            for part, css in (
                    ("_label", "font-size: %dpx; font-weight: 800; color: %s;"
                     % (15 if big else 12.5, ink or TOKENS["text_strong"])),
                    ("_sub", "font-size: 12px; color: %s;"
                     % (ink or TOKENS["muted"])),
                    ("_icon", "font-size: %dpx; color: %s; border: none;"
                     % (17 if big else 14, skin.drawn(icon) if icon
                        else ink or TOKENS["accent"]))):
                if getattr(frame, part, None) is not None:
                    getattr(frame, part).setStyleSheet(
                        css + " background: transparent;")
            return
        hue = ov.get("body") or roles["tiles"]
        frame._hue = hue
        frame.setStyleSheet(
            "#hub-nav-tile { background: qlineargradient("
            "x1:0, y1:0, x2:1, y2:1, stop:0 %s, stop:1 %s);"
            " border: 2px solid %s;"
            " border-radius: 10px; }"
            % (self._tint(hue, 0.88), self._tint(hue, 0.52),
               _hub_rgba(self._border_for(hue), 0.95)))
        fg = _hub_theme.best_text_on(hue)
        if getattr(frame, "_label", None) is not None:
            big = getattr(frame, "_big", True)
            frame._label.setStyleSheet(
                "font-size: %dpx; font-weight: 900; color: %s;"
                " background: transparent;"
                % (16 if big else 12.5, fg))
        if getattr(frame, "_sub", None) is not None:
            sub_fg = ("rgba(255,255,255,0.74)" if fg == "#ffffff"
                      else "rgba(17,17,17,0.72)")
            style_text(frame._sub, None, 12, None,
                       extra="color: %s; background: transparent;"
                       % sub_fg)
        if getattr(frame, "_icon", None) is not None:
            big = getattr(frame, "_big", True)
            chip = ov.get("header") or hue
            if self._is_default_theme() and not ov:
                ic_fg, ic_border = "#a9c6ff", "rgba(169,198,255,0.75)"
            else:
                ic_fg = _hub_theme.best_text_on(chip)
                ic_border = _hub_rgba(
                    self._border_for(chip), 0.85)
            frame._icon.setStyleSheet(
                "font-size: %dpx; color: %s;"
                " background: %s;"
                " border: 1px solid %s;"
                " border-radius: 7px;"
                % (17 if big else 14, ic_fg,
                   _hub_rgba(chip, 0.55), ic_border))

    def _style_strip_cell(self, cell, key):
        roles = self._roles()
        ov = self._paint_override("strip", key)
        hue = ov.get("body") or roles["strip"]
        cell._hue = hue
        if self._follows_app():
            if getattr(cell, "_lab", None) is not None:
                cell._lab.setStyleSheet(
                    "font-size: 12px; color: %s;"
                    " background: transparent;"
                    % (skin.drawn(ov["header"]) if ov.get("header")
                       else TOKENS["muted"]))
            cell.setStyleSheet(
                "#hub-strip-cell { background: %s; border: none;"
                " border-radius: 10px; padding: 4px 10px; }"
                % self._painted(ov.get("body"), TOKENS["panel"], 0.3))
            return
        if getattr(cell, "_lab", None) is not None:
            lab_fg = ov.get("header") or hue
            # Label sits on the tinted cell; keep it readable.
            if _hub_theme.contrast_ratio(
                    lab_fg, self._extras()["surface"]) < 3.0:
                lab_fg = self._extras()["text"]
            cell._lab.setStyleSheet(
                "font-size: 10px; font-weight: 800;"
                " letter-spacing: 1px;"
                " color: %s; background: transparent;" % lab_fg)
        cell.setStyleSheet(
            "#hub-strip-cell { background: qlineargradient("
            "x1:0, y1:0, x2:0, y2:1, stop:0 %s, stop:1 %s);"
            " border: 2px solid %s;"
            " border-radius: 6px; padding: 4px 10px; }"
            % (self._tint(hue, 0.36, self._extras()["surface"]),
               self._tint(hue, 0.15, self._extras()["surface"]),
               _hub_rgba(self._border_for(hue), 0.80)))

    def _style_panel_head(self, panel, key=None):
        roles = self._roles()
        ov = self._paint_override("panels", key) if key else {}
        head_hue = ov.get("header") or roles["headers"]
        panel._head_hue = head_hue
        if self._follows_app():
            bar = ov.get("header")
            panel._head.setStyleSheet(
                "#hub-panel-head { font-size: 14px; font-weight: 800;"
                " color: %s; background: %s; padding: 9px 14px 5px 14px; }"
                % (skin.drawn(_hub_theme.best_text_on(bar)) if bar
                   else TOKENS["text_strong"],
                   skin.drawn(bar) if bar else "transparent"))
            return
        head_fg = (_hub_theme.best_text_on(head_hue) if ov.get("header")
                   else roles["header_text"])
        panel._head.setStyleSheet(
            "font-size: 13px; font-weight: 800; letter-spacing: 2px;"
            " color: %s; background: %s; padding: 6px 12px;"
            " border-bottom: 2px solid %s;"
            % (head_fg,
               self._tint(head_hue, 0.88, self._extras()["surface"]),
               _hub_rgba(self._border_for(head_hue), 0.95)))

    def _style_panel(self, panel, key):
        roles = self._roles()
        ov = self._paint_override("panels", key)
        hue = ov.get("body") or roles["panel"]
        panel._hue = hue
        panel._hub_key = key
        self._style_panel_head(panel, key)
        if self._follows_app():
            panel.setStyleSheet(
                "#hub-panel { background: %s; border: none;"
                " border-radius: 10px; }"
                % self._painted(ov.get("body"), TOKENS["panel"], 0.2))
            return
        panel.setStyleSheet(
            "#hub-panel { background: qlineargradient("
            "x1:0, y1:0, x2:0, y2:1, stop:0 %s, stop:1 %s);"
            " border: 2px solid %s; border-radius: 6px; }"
            % (self._tint(hue, 0.20, self._extras()["surface"]),
               self._extras()["surface"],
               _hub_rgba(self._border_for(hue), 0.64)))

    # ---------- widget factories ----------
    def _apply_base_styles(self):
        _r = self._roles(); _x = self._extras()
        _accent = _r["accent"]
        _on_accent = _hub_theme.best_text_on(_accent)
        # Default theme: _on_accent is white, legacy used #16181d
        # on the light-blue accent; keep that exact pairing.
        if self._is_default_theme():
            _on_accent = "#16181d"
        _light_bg = _hub_theme.best_text_on(
            _r["background"]) == "#111111"
        _pill_bg = ("rgba(0,0,0,0.06)" if _light_bg
                    else "rgba(255,255,255,0.08)")
        _pill_border = ("rgba(0,0,0,0.18)" if _light_bg
                        else "rgba(255,255,255,0.14)")
        self.setStyleSheet(f"""
            #hub-page {{ background: {_r["background"]}; }}
            #hub-eyebrow {{
                font-size: 12px; font-weight: 800; letter-spacing: 3px;
                color: {_accent};
            }}
            #hub-team {{
                font-size: 26px; font-weight: 900; color: {_x["text_strong"]};
            }}
            #hub-record {{
                font-size: 22px; font-weight: 800; color: {_x["text_strong"]};
                letter-spacing: 1px;
            }}
            #hub-pill {{
                background: {_pill_bg};
                border: 1px solid {_pill_border};
                border-radius: 12px; padding: 4px 12px;
                font-size: 12px; color: {_x["text"]};
            }}
            #hub-rule {{ background: {_accent}; border: none; }}
            #hub-ready-pill {{
                background: rgba(6,12,26,0.32);
                border: 1px solid rgba(255,255,255,0.28);
                border-radius: 12px; padding: 5px 12px;
                font-size: 12px; font-weight: 600; color: {_x["text_strong"]};
            }}
            #hub-hero-title {{
                font-size: 23px; font-weight: 900; color: {_x["text_strong"]};
                letter-spacing: 1px; background: transparent;
            }}
            #hub-hero-arrow {{
                background: {_accent}; color: {_on_accent};
                border-radius: 22px; min-width: 44px; min-height: 44px;
                max-width: 44px; max-height: 44px;
                font-size: 22px; font-weight: 800;
            }}
            #hub-hero-next {{ font-size: 14px; font-weight: 600; color: rgba(255,255,255,0.94); background: transparent; }}
            #hub-auto-btn {{
                background: rgba(10,16,30,0.55); color: {_x["text"]};
                border: 1px solid rgba(255,255,255,0.35); border-radius: 8px;
                padding: 6px 14px; font-size: 13px; font-weight: 600;
            }}
            #hub-auto-btn:hover {{ border-color: {_accent}; color: {_x["text"]}; }}
            #hub-new-btn {{
                background: {_accent}; color: {_on_accent}; border: none;
                border-radius: 8px; padding: 8px 22px;
                font-size: 15px; font-weight: 800;
            }}
            #hub-new-btn:hover {{ background: {_hub_theme.shade(_accent, 0.18)}; }}
            #hub-first-tasks {{
                background: {_x["surface"]};
                border: 1px solid rgba(245,158,11,0.55);
                border-left: 4px solid {TOKENS["warn2"]}; border-radius: 10px;
            }}
            #hub-first-tasks-head {{
                font-size: 13px; font-weight: 800; letter-spacing: 2px;
                color: {TOKENS["warn2"]}; background: transparent;
            }}
            #hub-task-label {{
                font-size: 13px; color: {_x["text"]}; background: transparent;
            }}
            #hub-task-btn {{
                background: rgba(127,176,255,0.16); color: #a9c8ff;
                border: 1px solid rgba(127,176,255,0.65); border-radius: 6px;
                padding: 4px 14px; font-size: 12px; font-weight: 700;
            }}
            #hub-task-btn:hover {{ background: rgba(127,176,255,0.32); }}
            #hub-auto-note {{
                font-size: 12px; color: {_x["muted"]}; font-style: italic;
            }}
            #hub-hint {{ font-size: 12px; color: {_x["muted"]}; }}
            #hub-hint b {{ color: {_x["text"]}; font-weight: 700; }}
            #hub-exit-btn {{
                background: transparent; border: 1px solid transparent;
                border-radius: 6px; padding: 4px 10px;
                font-size: 12px; font-weight: 600; color: {_x["muted"]};
            }}
            #hub-exit-btn:hover {{ border-color: {TOKENS["border_strong"]}; color: {_x["text_strong"]}; }}
            #hub-loading {{
                background: rgba(6,10,19,0.82);
                font-size: 18px; font-weight: 800; letter-spacing: 3px;
                color: {_accent};
            }}
            #hub-more-label {{
                font-size: 12px; font-weight: 800; letter-spacing: 4px;
                color: rgba(255,255,255,0.38);
            }}
            #hub-badge {{
                background: {TOKENS["danger"]}; color: #ffffff; border-radius: 13px;
                min-width: 26px; min-height: 26px; max-height: 26px;
                padding: 0 6px;
                font-size: 13px; font-weight: 800;
            }}
            #hub-strip-cell {{
                background: {_x["surface_alt"]};
                border: 2px solid {_x["border"]};
                border-radius: 4px; padding: 4px 10px;
            }}
            #hub-strip-val {{ font-size: 18px; font-weight: 800; color: {_x["text_strong"]}; }}
            #hub-strip-label {{
                font-size: 10px; font-weight: 700; letter-spacing: 1px;
                color: {_accent};
            }}
            #hub-strip-sub {{ font-size: 10px; color: {_x["faint"]}; }}
            #hub-panel {{
                background: {_x["surface"]};
                border: 2px solid {_x["border"]}; border-radius: 6px;
            }}
            #hub-panel-head {{
                font-size: 13px; font-weight: 700; letter-spacing: 2px;
                color: {_x["text_strong"]};
                background: {_x["head_surface"]}; padding: 8px 12px;
            }}
            #hub-ticker-label {{
                background: transparent; color: {_x["muted"]};
                font-size: 12px; font-weight: 700;
                padding: 5px 10px 5px 2px;
            }}
            #hub-ticker {{
                background: {_r["background"]}; color: {_x["text"]};
                font-size: 13px; font-weight: 600; letter-spacing: 0.6px;
                padding: 5px 12px;
            }}
        """)

    def _make_nav_tile(self, label, icon, screen, big=True, sub="", key=None):
        frame = QFrame()
        frame.setObjectName("hub-nav-tile")
        frame.setCursor(Qt.PointingHandCursor)
        # Dense two-row tile: icon+label on one row, live sub below.
        # The old icon-row / stretch / label / sub stack left a tall
        # empty middle on every tile (footage).
        frame.setMinimumHeight(40 if big else 34)
        frame.setToolTip("Open %s" % label.title())
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(10, 2, 10, 2)
        lay.setSpacing(1)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        ic = QLabel(icon)
        ic.setAlignment(Qt.AlignCenter)
        _isz = 34 if big else 28
        ic.setFixedSize(_isz, _isz)
        top.addWidget(ic)
        lb = QLabel(label)
        lb.setMinimumWidth(0)
        top.addWidget(lb, 1)
        badge_holder = QVBoxLayout()
        badge_holder.setContentsMargins(0, 0, 0, 0)
        top.addLayout(badge_holder)
        lay.addLayout(top)
        # Always a sub label: big tiles get live info in refresh
        # (density -- no empty tile middles).
        sb = QLabel(sub)
        sb.setWordWrap(True)
        lay.addWidget(sb)
        frame._sub = sb
        frame._icon = ic
        frame._label = lb
        frame._big = big
        frame._hub_key = key or label.lower()
        # Tile labels/icon ate tile clicks; frame owns the click.
        for _lab in (ic, lb, sb):
            _lab.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._style_nav_tile(frame, frame._hub_key)
        frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        lb.setWordWrap(True)
        frame.mousePressEvent = left_click(
            lambda s=screen: self._tile_click(s))
        frame._badge_holder = badge_holder
        return frame

    def _make_strip_cell(self, label, key=""):
        cell = QFrame()
        cell.setObjectName("hub-strip-cell")
        lay = QVBoxLayout(cell)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setSpacing(1)
        val = QLabel("\u2014")
        val.setObjectName("hub-strip-val")
        val.setAlignment(Qt.AlignCenter)
        lab = _Heading(label)
        lab.setObjectName("hub-strip-label")
        lab.setAlignment(Qt.AlignCenter)
        sub = QLabel("")
        sub.setObjectName("hub-strip-sub")
        sub.setAlignment(Qt.AlignCenter)
        lay.addWidget(val)
        lay.addWidget(lab)
        lay.addWidget(sub)
        cell._val = val
        cell._lab = lab
        cell._sub = sub
        cell._hub_key = key
        self._style_strip_cell(cell, key)
        return cell

    def _make_panel(self, title, click_screen=None, key=None):
        panel = QFrame()
        panel.setObjectName("hub-panel")
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = _Heading(title)
        head.setObjectName("hub-panel-head")
        panel._head = head
        panel._hub_key = key or title.lower()
        if click_screen:
            head.setCursor(Qt.PointingHandCursor)
            head.setToolTip(f"Open {click_screen.replace('_', ' ')}")
            head.mousePressEvent = left_click(
                lambda s=click_screen: self._main.show_screen(s))
        lay.addWidget(head)
        body_wrap = QWidget()
        # Transparent so the panel gradient/surface shows; the
        # app stylesheet otherwise paints it dark on light themes.
        body_wrap.setStyleSheet("background: transparent;")
        body = QVBoxLayout(body_wrap)
        body.setContentsMargins(14, 2, 14, 8)
        body.setSpacing(3)
        lay.addWidget(body_wrap, 1)
        panel._body = body
        self._style_panel(panel, panel._hub_key)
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
        ("form", "Opening Stretch / Recent Form", "panel_form"),
        ("inj", "Injuries & Morale", "panel_inj"),
        ("prosp", "Top Prospects", "panel_prosp"),
        ("mile", "Milestones & Iconic Games", "panel_mile"),
        ("inbox", "Inbox \u2014 Recent", "panel_inbox"),
    ) + tuple(
        (k, dict(HUB_WIDGET_GROUPS["panels"])[k], "panel_" + k)
        for k in HUB_EXTRA_PANELS)

    @staticmethod
    def _load_widget_prefs():
        visible, order = {}, {}
        try:
            st = QSettings("Puck Dynasty", "Hub")
            for group, defs in HUB_WIDGET_GROUPS.items():
                keys = [k for k, _l in defs]
                raw_v = st.value("visible_" + group, None)
                visible[group] = (set(HUB_DEFAULT_VISIBLE[group])
                    if raw_v is None else
                    {k for k in str(raw_v).split(",") if k in keys})
                raw_o = [k for k in str(st.value(
                    "order_" + group, "") or "").split(",") if k in keys]
                order[group] = raw_o + [k for k in keys if k not in raw_o]
        except Exception:
            for group, defs in HUB_WIDGET_GROUPS.items():
                visible[group] = set(HUB_DEFAULT_VISIBLE[group])
                order[group] = [k for k, _l in defs]
        return visible, order

    @staticmethod
    def _load_widget_sizes():
        sizes = {g: {} for g in HUB_WIDGET_GROUPS}
        try:
            st = QSettings("Puck Dynasty", "Hub")
            for group, defs in HUB_WIDGET_GROUPS.items():
                for k, _l in defs:
                    v = int(st.value("size_%s_%s" % (group, k), 1) or 1)
                    if v > 1:
                        sizes[group][k] = max(1, min(3, v))
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return sizes

    def _hub_size(self, group, key):
        return max(1, min(3, int(getattr(self, "_hub_sizes", {})
                                 .get(group, {}).get(key, 1))))

    def _hub_widgets(self):
        out = []
        for k, w in getattr(self, "_nav_tiles", {}).items():
            out.append(("tiles", k, w))
        for k, w in getattr(self, "_strip", {}).items():
            out.append(("strip", k, w))
        for k, _l, attr in self._PANEL_DEFS:
            w = getattr(self, attr, None)
            if w is not None:
                out.append(("panels", k, w))
        return out

    def _set_hub_edit(self, on):
        if on and not self._hub_edit:
            self._adopt_spare()
        elif not on and self._hub_edit:
            self._release_spare()
        self._hub_edit = bool(on)
        for group, key, w in self._hub_widgets():
            w.setProperty("hub_group", group)
            w.setProperty("hub_key", key)
            w.removeEventFilter(self)
            if on:
                w.installEventFilter(self)
                w.setCursor(Qt.OpenHandCursor)
                w.setToolTip(
                    "Drag to move \u00b7 drag corner to expand "
                    "\u00b7 \U0001f58c paint")
                if w.isVisible():
                    self._ensure_paint_button(group, key, w).show()
            else:
                w.setCursor(Qt.PointingHandCursor)
                btn = getattr(w, "_paint_btn", None)
                if btn is not None:
                    btn.hide()
                    w._grip.hide()
        if hasattr(self, "edit_layout_btn"):
            self.edit_layout_btn.setText(
                "Done Editing" if on else "Edit Layout")

    # ---------- per-widget paint (Phase 2) ----------
    def _ensure_paint_button(self, group, key, widget):
        btn = getattr(widget, "_paint_btn", None)
        if btn is None:
            btn = QPushButton("🖌", widget)
            btn.setObjectName("hub-paint-btn")
            btn.setFixedSize(28, 28)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip("Paint this widget")
            btn.setStyleSheet(
                "background: rgba(10,16,30,0.78); color: #ffffff;"
                " border: 1px solid rgba(255,255,255,0.55);"
                " border-radius: 14px; font-size: 13px; padding: 0px;")
            btn.clicked.connect(
                lambda _c=False, g=group, k=key:
                self._open_paint_dialog(g, k))
            widget._paint_btn = btn
        btn.move(max(0, widget.width() - 32), 4)
        btn.raise_()
        # The corner that resizes was there but nothing showed it.
        grip = getattr(widget, "_grip", None)
        if grip is None:
            grip = widget._grip = QLabel("\u25e2", widget)
            grip.setFixedSize(20, 20)
            grip.setAlignment(Qt.AlignCenter)
            grip.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            grip.setStyleSheet("background: transparent; font-size: 16px;"
                               f" color: {TOKENS['accent']};")
        grip.move(max(0, widget.width() - 21), max(0, widget.height() - 21))
        grip.raise_()
        grip.show()
        return btn

    def _position_paint_buttons(self):
        if not getattr(self, "_hub_edit", False):
            return
        for group, key, w in self._hub_widgets():
            if w.isVisible():
                self._ensure_paint_button(group, key, w).show()

    def _set_widget_paint(self, group, key, part, hex_value):
        """Set/clear one widget's paint override and persist.
        part is "body" or "header"; hex None clears that part.
        Theme changes never stomp these overrides."""
        ident = "%s:%s" % (group, key)
        ov = dict(self._hub_paint.get(ident, {}))
        if hex_value is None:
            ov.pop(part, None)
        else:
            norm = _hub_theme.normalize_hex(hex_value)
            if not norm:
                return False
            ov[part] = norm
        if ov:
            self._hub_paint[ident] = ov
        else:
            self._hub_paint.pop(ident, None)
        self._save_paint()
        # Restyle just that widget.
        for g, k, w in self._hub_widgets():
            if g == group and k == key:
                if g == "tiles":
                    self._style_nav_tile(w, k)
                elif g == "strip":
                    self._style_strip_cell(w, k)
                else:
                    self._style_panel(w, k)
                break
        return True

    def _open_paint_dialog(self, group, key):
        """Non-modal paint picker for one widget: Body/Header
        toggle, palette swatches, hex entry, reset.  Applies
        and persists immediately."""
        labels = dict(HUB_WIDGET_GROUPS[group])
        dlg = QDialog(self)
        dlg.setObjectName("hub-paint-dialog")
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        dlg.setWindowTitle("Paint — %s" % labels.get(key, key))
        dlg.setMinimumWidth(360)
        roles, extras = self._roles(), self._extras()
        dlg.setStyleSheet(
            "#hub-paint-dialog { background: %s; }"
            "QLabel { color: %s; background: transparent; }"
            "QPushButton { padding: 7px 14px; border-radius: 7px;"
            " border: 1px solid %s; background: %s; color: %s;"
            " font-weight: 700; }"
            "QPushButton:checked { border-color: %s;"
            " background: %s; }"
            "QLineEdit { background: %s; color: %s;"
            " border: 1px solid %s; border-radius: 6px;"
            " padding: 6px 8px; }"
            % (roles["background"], extras["text"],
               extras["border"], extras["surface_alt"],
               extras["text"], roles["accent"],
               _hub_rgba(roles["accent"], 0.22),
               extras["surface"], extras["text"],
               extras["border"]))
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        head = QLabel("Paint %s" % labels.get(key, key))
        head.setStyleSheet(
            "font-size: 16px; font-weight: 900;")
        lay.addWidget(head)
        part_row = QHBoxLayout()
        part_btns = {}
        state = {"part": "body"}
        for part, label in (("body", "Body"), ("header", "Header")):
            b = QPushButton(label)
            b.setCheckable(True)
            b.setChecked(part == "body")
            b.setProperty("paint_part", part)
            def _pick(_c=False, p=part):
                state["part"] = p
                for pp, bb in part_btns.items():
                    bb.setChecked(pp == p)
            b.clicked.connect(_pick)
            part_btns[part] = b
            part_row.addWidget(b)
        lay.addLayout(part_row)
        palette = [
            roles["tiles"], roles["panel"], roles["headers"],
            roles["strip"], roles["accent"], "#b91c1c", "#ea580c",
            "#eab308", "#16a34a", "#0d9488", "#2563eb", "#7c3aed",
            "#db2777", "#111827", "#f8fafc", "#78350f",
        ]
        grid = QGridLayout()
        grid.setSpacing(6)
        swatches = []
        for i, colour in enumerate(dict.fromkeys(palette)):
            sw = QPushButton("")
            sw.setFixedSize(40, 32)
            sw.setCursor(Qt.PointingHandCursor)
            sw.setToolTip(colour)
            sw.setProperty("paint_colour", colour)
            sw.setStyleSheet(
                "background: %s; border: 1px solid %s;"
                " border-radius: 6px; padding: 0;"
                % (colour, extras["border"]))
            sw.clicked.connect(
                lambda _c=False, c=colour:
                self._set_widget_paint(group, key,
                                       state["part"], c))
            grid.addWidget(sw, i // 8, i % 8)
            swatches.append(sw)
        lay.addLayout(grid)
        hex_row = QHBoxLayout()
        hex_edit = QLineEdit()
        hex_edit.setPlaceholderText("#rrggbb")
        hex_row.addWidget(hex_edit, 1)
        apply_btn = QPushButton("Apply hex")
        def _apply_hex():
            if not self._set_widget_paint(
                    group, key, state["part"], hex_edit.text()):
                hex_edit.setText("")
                hex_edit.setPlaceholderText(
                    "Not a colour — use #rrggbb")
        apply_btn.clicked.connect(_apply_hex)
        hex_edit.returnPressed.connect(_apply_hex)
        hex_row.addWidget(apply_btn)
        lay.addLayout(hex_row)
        foot = QHBoxLayout()
        reset_btn = QPushButton("Reset paint")
        def _reset():
            self._set_widget_paint(group, key, "body", None)
            self._set_widget_paint(group, key, "header", None)
        reset_btn.clicked.connect(_reset)
        foot.addWidget(reset_btn)
        foot.addStretch()
        done_btn = QPushButton("Done")
        done_btn.clicked.connect(dlg.accept)
        foot.addWidget(done_btn)
        lay.addLayout(foot)
        dlg._part_btns = part_btns
        dlg._swatches = swatches
        dlg._hex_edit = hex_edit
        dlg._paint_state = state
        self._paint_dialog = dlg

        def _gone(*_):
            if self._paint_dialog is dlg:
                self._paint_dialog = None
        dlg.finished.connect(_gone)
        dlg.show()
        return dlg


    def _hub_move_widget(self, group, key, target_key):
        order = self._hub_order[group]
        if key not in order or target_key not in order or key == target_key:
            return False
        order.remove(key)
        order.insert(order.index(target_key), key)
        self._apply_widget_prefs()
        return True

    def _hub_resize_widget(self, group, key, size):
        size = max(1, min(3, int(size)))
        if size == 1:
            self._hub_sizes[group].pop(key, None)
        else:
            self._hub_sizes[group][key] = size
        self._apply_widget_prefs()
        return size

    def _hub_reset_layout(self):
        self._hub_visible, self._hub_order, self._hub_sizes = (
            _hub_arrangement(self._theme_layout()))
        self._apply_widget_prefs()

    @staticmethod
    def _theme_layout():
        """The Home layout of the look Home wears."""
        return (skin.page_look("hub") or skin.app())["home"]

    def _arranged(self):
        return self._hub_visible, self._hub_order, self._hub_sizes

    def _load_own_layout(self):
        """Did the player arrange Home? Then no theme moves a thing."""
        try:
            raw = QSettings("Puck Dynasty", "Hub").value("own_layout", None)
        except Exception:
            raw = None
        if raw is not None:
            return str(raw) == "yes"
        # Saved before themes had layouts.
        return self._arranged() != _hub_arrangement("matchup")

    def _follow_theme_layout(self):
        """Home as the theme lays it out, unless it is the player's own
        or being edited. True when something moved."""
        if (self._hub_own or self._hub_edit or self._adopted
                or self._arranged() != self._hub_given):
            return False
        plan = _hub_arrangement(self._theme_layout())
        if plan == self._arranged():
            return False
        self._hub_visible, self._hub_order, self._hub_sizes = plan
        self._hub_given = copy.deepcopy(plan)
        self._relayout_tiles(); self._relayout_strip()
        self._relayout_panels()
        self._claim_height()
        return True

    def eventFilter(self, obj, event):
        if obj is getattr(self, "_scroll", None):
            if event.type() == QEvent.Resize:
                self.set_view_height(event.size().height())
            return False
        if not getattr(self, "_hub_edit", False):
            return super().eventFilter(obj, event)
        group = obj.property("hub_group"); key = obj.property("hub_key")
        if not group or not key:
            return super().eventFilter(obj, event)
        t = event.type()
        if t == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            pos = event.position().toPoint()
            corner = (pos.x() >= obj.width() - 22
                      and pos.y() >= obj.height() - 22)
            self._hub_drag = {"group": group, "key": key,
                              "resize": corner, "start": pos,
                              "size": self._hub_size(group, key),
                              "widget": obj}
            obj.setCursor(Qt.SizeFDiagCursor if corner
                          else Qt.ClosedHandCursor)
            return True
        if t == QEvent.MouseMove and self._hub_drag:
            d = self._hub_drag
            if d["resize"]:
                dx = event.position().toPoint().x() - d["start"].x()
                step = 1 if dx > 70 else (-1 if dx < -70 else 0)
                if step:
                    self._hub_resize_widget(
                        d["group"], d["key"], d["size"] + step)
                    d["size"] = self._hub_size(d["group"], d["key"])
                    d["start"] = event.position().toPoint()
            return True
        if t == QEvent.MouseButtonRelease and self._hub_drag:
            d = self._hub_drag; self._hub_drag = None
            obj.setCursor(Qt.OpenHandCursor)
            if not d["resize"]:
                gp = event.globalPosition().toPoint()
                for g2, k2, w2 in self._hub_widgets():
                    if g2 == d["group"] and k2 != d["key"] and w2.isVisible():
                        tl = w2.mapToGlobal(w2.rect().topLeft())
                        br = w2.mapToGlobal(w2.rect().bottomRight())
                        if tl.x() <= gp.x() <= br.x() and tl.y() <= gp.y() <= br.y():
                            self._hub_move_widget(g2, d["key"], k2)
                            break
            return True
        return super().eventFilter(obj, event)

    def _save_widget_prefs(self):
        if not self._adopted:
            self._hub_own = (self._arranged()
                             != _hub_arrangement(self._theme_layout()))
            if not self._hub_own:
                self._hub_given = copy.deepcopy(self._arranged())
        try:
            st = QSettings("Puck Dynasty", "Hub")
            st.setValue("own_layout", "yes" if self._hub_own else "no")
            for group in HUB_WIDGET_GROUPS:
                st.setValue("visible_" + group, ",".join(
                    k for k in self._hub_order[group]
                    if k in self._hub_visible[group]))
                st.setValue("order_" + group,
                            ",".join(self._hub_order[group]))
                for k, _l in HUB_WIDGET_GROUPS[group]:
                    st.setValue("size_%s_%s" % (group, k),
                                self._hub_size(group, k))
            st.sync()
        except Exception:
            _log.debug("suppressed in _save_widget_prefs", exc_info=True)
        self._panel_user_hidden = {
            k for k, _l in HUB_WIDGET_GROUPS["panels"]
            if k not in self._hub_visible["panels"]}

    # Back-compat names used elsewhere/tests.
    def _save_panel_prefs(self):
        self._save_widget_prefs()

    def _apply_widget_prefs(self):
        self._save_widget_prefs()
        self._relayout_tiles(); self._relayout_strip()
        self._relayout_panels()
        self._claim_height()
        self._position_paint_buttons()

    def _claim_height(self):
        """Ask for the height the widgets really need. The default hub
        fits one screen; a hub with more widgets scrolls instead of
        squeezing them, and shrinks back when they are removed."""
        self.layout().invalidate()
        self.layout().activate()
        self.setMinimumHeight(self.layout().minimumSize().height())

    def _relayout_tiles(self):
        grid = getattr(self, "_tile_grid", None)
        if grid is None or not hasattr(self, "_nav_tiles"):
            return
        while grid.count():
            grid.takeAt(0)
        vis = [k for k in self._hub_order["tiles"]
               if k in self._hub_visible["tiles"] and k in self._nav_tiles]
        for k, tile in self._nav_tiles.items():
            tile.setVisible(k in vis and getattr(self, "_has_career", False)
                            if hasattr(self, "_has_career") else k in vis)
        cols = 6 if len(vis) > 8 else 4
        row = col = 0
        for k in vis:
            span = min(self._hub_size("tiles", k), cols)
            if col + span > cols:
                row += 1; col = 0
            grid.addWidget(self._nav_tiles[k], row, col, 1, span)
            col += span
            if col >= cols:
                row += 1; col = 0
        for c in range(6):
            grid.setColumnStretch(c, 1 if c < cols else 0)
        grid.invalidate()

    def _relayout_strip(self):
        lay = getattr(self, "_strip_layout", None)
        if lay is None or not hasattr(self, "_strip"):
            return
        while lay.count():
            lay.takeAt(0)
        vis = [k for k in self._hub_order["strip"]
               if k in self._hub_visible["strip"] and k in self._strip]
        for k, cell in self._strip.items():
            cell.setVisible(k in vis)
        for k in vis:
            lay.addWidget(self._strip[k], self._hub_size("strip", k))
        lay.invalidate()

    # Widget catalogue for Customize Home Screen: category, glyph,
    # one-line description and size tag per widget.
    _WIDGET_META = {
        "tiles": ("Navigation", "ice", {
            "roster": ("👥", "Your squad, contracts and depth", "Tile"),
            "inbox": ("✉", "Messages and decisions waiting", "Tile"),
            "schedule": ("📅", "Fixtures and results", "Tile"),
            "stats": ("📊", "Team and player statistics", "Tile"),
            "lines": ("🧩", "Line combinations", "Tile"),
            "trades": ("⇄", "Trade centre and deadline watch", "Tile"),
            "scouting": ("🔍", "Scouts and assignments", "Tile"),
            "staff": ("📋", "Coaches and management", "Tile"),
            "tactics": ("♟", "Systems and practice", "Tile"),
            "standings": ("🏆", "League table", "Tile"),
            "practice": ("🏒", "Drills and coach runs", "Tile"),
            "goals": ("🎯", "Player targets", "Tile"),
            "offseason": ("☀", "Summer programs", "Tile"),
            "jerseys": ("👕", "Jersey numbers and captains", "Tile"),
            "gmrels": ("🤝", "GM relationships and trust", "Tile"),
            "gmopts": ("⚙", "Front-office tools", "Tile"),
        }),
        "strip": ("Team Snapshot", "slate", {
            "record": ("▦", "Wins, losses and overtime", "Stat"),
            "points": ("▦", "Standings points", "Stat"),
            "gf": ("▦", "Goals scored per game", "Stat"),
            "ga": ("▦", "Goals conceded per game", "Stat"),
            "pp": ("▦", "Power-play percentage", "Stat"),
            "pk": ("▦", "Penalty-kill percentage", "Stat"),
            "streak": ("▦", "Current winning/losing run", "Stat"),
            "cap": ("▦", "Salary-cap space remaining", "Stat"),
        }),
        "panels": ("Panels", "royal", {
            "next": ("▤", "Next fixture, venue and form", "Panel"),
            "stand": ("▤", "Your division table", "Panel"),
            "lead": ("▤", "Team leaders / ones to watch", "Panel"),
            "form": ("▤", "Opening stretch and recent form", "Panel"),
            "inj": ("▤", "Injuries and dressing-room morale", "Panel"),
            "prosp": ("▤", "Top prospects coming through", "Panel"),
            "mile": ("▤", "Milestones and iconic games", "Panel"),
            "inbox": ("▤", "Latest inbox items", "Panel"),
        }),
    }

    # Phase 2 panel cards in Customize (grouped by category rail).
    for _k, (_cat, _head, _screen, _desc) in HUB_EXTRA_PANELS.items():
        _WIDGET_META["panels"][2][_k] = ("▤", _desc, "Panel")

    def _build_colours_page(self, state):
        """Colours page inside Customize: presets, role pickers,
        harmony, undo/reset, named themes, export/import codes.
        Edits preview live on the hub behind the dialog; Done
        commits, Cancel reverts (state snapshot in dialog)."""
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(10)
        ui = {}
        state["ui"] = ui

        head = QLabel("Hub colours")
        head.setObjectName("cust-card-name")
        lay.addWidget(head)
        sub = QLabel(
            "Preview applies live. Done keeps it, Cancel puts it "
            "back. Attribute bars stay red / white / green / gold "
            "— those mean something and are never themed.")
        sub.setObjectName("cust-card-desc")
        sub.setWordWrap(True)
        lay.addWidget(sub)

        # Preset buttons with swatch strips.
        preset_grid = QGridLayout()
        preset_grid.setSpacing(8)
        ui["preset_btns"] = {}
        for i, key in enumerate(_hub_theme.PRESET_ORDER):
            btn = QPushButton("Match the app" if key == "dynasty_navy"
                              else _hub_theme.PRESET_LABELS[key])
            btn.setObjectName("cust-preset")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setProperty("preset_key", key)
            btn.clicked.connect(
                lambda _c=False, k=key: state["apply_preset"](k))
            preset_grid.addWidget(btn, i // 3, i % 3)
            ui["preset_btns"][key] = btn
        lay.addLayout(preset_grid)

        # Mini preview mock (tile / panel / strip).
        mock = QFrame()
        mock.setObjectName("cust-card")
        mock_lay = QHBoxLayout(mock)
        mock_lay.setContentsMargins(12, 10, 12, 10)
        mock_lay.setSpacing(10)
        ui["mock"] = mock
        ui["mock_tile"] = QLabel("ROSTER")
        ui["mock_tile"].setAlignment(Qt.AlignCenter)
        ui["mock_tile"].setMinimumHeight(52)
        mock_lay.addWidget(ui["mock_tile"], 1)
        panel_mock = QVBoxLayout()
        panel_mock.setSpacing(0)
        ui["mock_head"] = QLabel("NEXT GAME")
        ui["mock_head"].setAlignment(Qt.AlignCenter)
        ui["mock_body"] = QLabel("Panel preview")
        ui["mock_body"].setAlignment(Qt.AlignCenter)
        ui["mock_body"].setMinimumHeight(34)
        panel_mock.addWidget(ui["mock_head"])
        panel_mock.addWidget(ui["mock_body"])
        mock_lay.addLayout(panel_mock, 1)
        ui["mock_strip"] = QLabel("POINTS")
        ui["mock_strip"].setAlignment(Qt.AlignCenter)
        ui["mock_strip"].setMinimumHeight(52)
        mock_lay.addWidget(ui["mock_strip"], 1)
        lay.addWidget(mock)

        # Role pickers: swatch (colour dialog) + hex entry.
        role_grid = QGridLayout()
        role_grid.setSpacing(8)
        ui["swatches"] = {}
        ui["hex_edits"] = {}
        for i, role in enumerate(_hub_theme.ROLES):
            lab = QLabel(_hub_theme.ROLE_LABELS[role])
            lab.setObjectName("cust-card-name")
            sw = QPushButton("")
            sw.setFixedSize(52, 28)
            sw.setCursor(Qt.PointingHandCursor)
            sw.setToolTip("Pick %s colour" % _hub_theme.ROLE_LABELS[role])
            sw.setProperty("role", role)
            sw.clicked.connect(
                lambda _c=False, r=role: state["pick_role"](r))
            hex_edit = QLineEdit()
            hex_edit.setFixedSize(96, 30)
            hex_edit.setProperty("role", role)
            hex_edit.editingFinished.connect(
                lambda r=role, e=hex_edit: state["set_role_hex"](
                    r, e.text()))
            role_grid.addWidget(lab, i, 0)
            role_grid.addWidget(sw, i, 1)
            role_grid.addWidget(hex_edit, i, 2)
            ui["swatches"][role] = sw
            ui["hex_edits"][role] = hex_edit
        role_grid.setColumnStretch(3, 1)
        lay.addLayout(role_grid)

        # Harmony / undo / reset.
        tools = QHBoxLayout()
        tools.setSpacing(8)
        harmony = QCheckBox("Keep in harmony")
        harmony.setChecked(state["harmony"])
        harmony.setToolTip(
            "Linked shades follow your pick; off = full manual")
        harmony.toggled.connect(
            lambda on: state.__setitem__("harmony", bool(on)))
        ui["harmony"] = harmony
        tools.addWidget(harmony)
        undo_btn = QPushButton("Undo")
        undo_btn.setObjectName("cust-preset")
        undo_btn.clicked.connect(lambda: state["undo"]())
        ui["undo"] = undo_btn
        tools.addWidget(undo_btn)
        reset_btn = QPushButton("Reset theme")
        reset_btn.setObjectName("cust-preset")
        reset_btn.setToolTip("Back to Dynasty Navy")
        reset_btn.clicked.connect(lambda: state["reset"]())
        tools.addWidget(reset_btn)
        clear_paint = QPushButton("Clear widget paint")
        clear_paint.setObjectName("cust-preset")
        clear_paint.setToolTip(
            "Remove per-widget paint overrides (Edit Layout "
            "paintbrush sets them)")
        clear_paint.clicked.connect(lambda: state["clear_paint"]())
        tools.addWidget(clear_paint)
        tools.addStretch()
        lay.addLayout(tools)

        warn = QLabel("")
        warn.setObjectName("cust-card-desc")
        warn.setWordWrap(True)
        ui["warn"] = warn
        lay.addWidget(warn)

        # Named themes.
        named_row = QHBoxLayout()
        named_row.setSpacing(8)
        named_lab = QLabel("Saved")
        named_lab.setObjectName("cust-card-name")
        named_row.addWidget(named_lab)
        combo = QComboBox()
        combo.setMinimumWidth(100)
        ui["named_combo"] = combo
        named_row.addWidget(combo, 1)
        load_btn = QPushButton("Load")
        load_btn.setObjectName("cust-preset")
        load_btn.clicked.connect(lambda: state["load_named"]())
        named_row.addWidget(load_btn)
        save_btn = QPushButton("Save as…")
        save_btn.setObjectName("cust-preset")
        save_btn.clicked.connect(lambda: state["save_named"]())
        named_row.addWidget(save_btn)
        del_btn = QPushButton("Delete")
        del_btn.setObjectName("cust-preset")
        del_btn.clicked.connect(lambda: state["delete_named"]())
        named_row.addWidget(del_btn)
        lay.addLayout(named_row)

        # Export / import theme codes.
        export_row = QHBoxLayout()
        export_row.setSpacing(8)
        export_lab = QLabel("Theme code")
        export_lab.setObjectName("cust-card-name")
        export_row.addWidget(export_lab)
        code_edit = QLineEdit()
        code_edit.setPlaceholderText(
            "Export fills this in; paste a code here to import")
        ui["code_edit"] = code_edit
        export_row.addWidget(code_edit, 1)
        export_btn = QPushButton("Export")
        export_btn.setObjectName("cust-preset")
        export_btn.clicked.connect(lambda: state["export_code"]())
        export_row.addWidget(export_btn)
        import_btn = QPushButton("Import")
        import_btn.setObjectName("cust-preset")
        import_btn.clicked.connect(lambda: state["import_code"]())
        export_row.addWidget(import_btn)
        lay.addLayout(export_row)

        def refresh_ui():
            theme = state["working"]
            roles, extras = theme["roles"], theme["extras"]
            for key, btn in ui["preset_btns"].items():
                btn.setChecked(state["preset"] == key)
            for role in _hub_theme.ROLES:
                ui["swatches"][role].setStyleSheet(
                    "background: %s; border: 1px solid %s;"
                    " border-radius: 6px;"
                    % (roles[role], extras["border"]))
                edit = ui["hex_edits"][role]
                if not edit.hasFocus():
                    edit.setText(roles[role])
            ui["mock"].setStyleSheet(
                "background: %s; border: 1px solid %s;"
                " border-radius: 10px;"
                % (roles["background"], extras["border"]))
            ui["mock_tile"].setStyleSheet(
                "background: %s; color: %s; font-weight: 900;"
                " border: 2px solid %s; border-radius: 8px;"
                % (roles["tiles"],
                   _hub_theme.best_text_on(roles["tiles"]),
                   roles["accent"]))
            ui["mock_head"].setStyleSheet(
                "background: %s; color: %s; font-weight: 800;"
                " letter-spacing: 2px; padding: 5px;"
                % (roles["headers"], roles["header_text"]))
            ui["mock_body"].setStyleSheet(
                "background: %s; color: %s;"
                % (extras["surface"], extras["text"]))
            ui["mock_strip"].setStyleSheet(
                "background: %s; color: %s; font-weight: 800;"
                " border: 2px solid %s; border-radius: 8px;"
                % (_hub_rgba(roles["strip"], 0.35), extras["text"],
                   roles["strip"]))
            ui["undo"].setEnabled(bool(state["undo_stack"]))
            warnings = state.get("warnings") or []
            ui["warn"].setText(
                "⚠ " + " ".join(warnings) if warnings else "")
            # Named themes combo (preserve selection).
            try:
                names = _hub_theme.list_named_themes(
                    QSettings("Puck Dynasty", "Hub"))
            except Exception:
                names = []
            current = combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(names)
            if current in names:
                combo.setCurrentText(current)
            combo.blockSignals(False)

        state["refresh_ui"] = refresh_ui
        refresh_ui()
        return page

    def _customize_qss(self, theme):
        roles, extras = theme["roles"], theme["extras"]
        hue = roles["accent"]
        is_def = roles == _hub_theme.default_theme()["roles"]
        on_hue = ("#16181d" if is_def
                  else _hub_theme.best_text_on(hue))
        return (
            "#customize-home { background: %s; }"
            "QLabel { color: %s; background: transparent; }"
            "#cust-title { font-size: 22px; font-weight: 900; }"
            "#cust-sub { font-size: 13px; color: %s; }"
            "#cust-cat { text-align: left; padding: 10px 14px;"
            " border: 1px solid %s;"
            " border-radius: 8px; background: %s;"
            " color: %s; font-size: 14px; font-weight: 700; }"
            "#cust-cat:checked { border-color: %s; background: %s; }"
            "#cust-card { background: %s;"
            " border: 1px solid %s;"
            " border-radius: 10px; }"
            "#cust-card-name { font-size: 15px; font-weight: 800; }"
            "#cust-card-desc { font-size: 12px; color: %s; }"
            "#cust-size { font-size: 10px; font-weight: 800;"
            " letter-spacing: 1px; color: %s; }"
            "#cust-toggle { padding: 6px 16px; border-radius: 14px;"
            " border: 1px solid %s; background: transparent;"
            " color: %s; font-weight: 800; }"
            "#cust-toggle:checked { background: %s; color: %s; }"
            "#cust-preset { padding: 8px 18px; border-radius: 8px;"
            " border: 1px solid %s;"
            " background: %s; color: %s; font-weight: 700; }"
            "#cust-preset:checked { border-color: %s;"
            " background: %s; }"
            "#cust-done { padding: 8px 26px; border-radius: 8px;"
            " border: none; background: %s; color: %s;"
            " font-weight: 900; }"
            "QListWidget { background: %s; color: %s;"
            " border: 1px solid %s;"
            " border-radius: 10px; padding: 6px; font-size: 13px; }"
            "QLineEdit, QComboBox { background: %s; color: %s;"
            " border: 1px solid %s; border-radius: 6px;"
            " padding: 6px 8px; }"
            "QCheckBox { color: %s; font-weight: 700; }"
            % (roles["background"], extras["text"], extras["muted"],
               extras["border"], extras["surface"], extras["text"],
               hue, _hub_rgba(hue, 0.16),
               extras["surface"], extras["border"], extras["muted"],
               hue, hue, hue, hue, on_hue,
               extras["border"], extras["surface_alt"],
               extras["text"], hue, _hub_rgba(hue, 0.20),
               hue, on_hue,
               extras["surface"], extras["text"], extras["border"],
               extras["surface"], extras["text"], extras["border"],
               extras["text"]))

    def _build_customize_dialog(self):
        """Professional Customize Home Screen (Caleb 2026-12-29,
        colours + grouped widgets 2026-12-30): category rail
        (Navigation / Team Snapshot / Panels / Front Office /
        Team / League / Yours / Colours), widget cards with
        Add/Added, reorder column, presets.  Colour edits
        preview live; Done commits theme + layout, Cancel
        reverts both to the snapshot taken on open."""
        dlg = QDialog(self)
        dlg.setObjectName("customize-home")
        dlg.setWindowTitle("Customize Home Screen")
        dlg.setMinimumSize(1140, 700)
        roles, extras = self._roles(), self._extras()
        hue = roles["accent"]
        dlg.setStyleSheet(self._customize_qss(self._hub_theme))

        # ---- theme working state (preview / commit / revert) ----
        state = {
            "working": _hub_theme.clone_theme(self._hub_theme),
            "preset": self._hub_theme_preset,
            "harmony": True,
            "undo_stack": [],
            "warnings": [],
            "snapshot_theme": _hub_theme.clone_theme(self._hub_theme),
            "snapshot_preset": self._hub_theme_preset,
            "snapshot_visible": copy.deepcopy(self._hub_visible),
            "snapshot_order": copy.deepcopy(self._hub_order),
            "snapshot_widgets": copy.deepcopy(self._hub_widget_config),
            "snapshot_sizes": copy.deepcopy(self._hub_sizes),
            "snapshot_paint": copy.deepcopy(self._hub_paint),
        }

        def preview(theme, preset, push_undo=True):
            if push_undo:
                state["undo_stack"].append(
                    (_hub_theme.clone_theme(state["working"]),
                     state["preset"]))
            warnings = self._apply_hub_theme(theme, preset=preset)
            dlg.setStyleSheet(
                self._customize_qss(self._hub_theme))
            state["working"] = _hub_theme.clone_theme(self._hub_theme)
            state["preset"] = preset
            state["warnings"] = warnings
            if state.get("refresh_ui"):
                state["refresh_ui"]()

        def apply_preset(key):
            theme = _hub_theme.preset_theme(
                key, primary=self._hub_team_primary,
                secondary=self._hub_team_secondary)
            preview(theme, key)

        def set_role(role, hex_value):
            norm = _hub_theme.normalize_hex(hex_value)
            if not norm:
                state["warnings"] = [
                    "“%s” is not a colour — use #rrggbb."
                    % hex_value]
                if state.get("refresh_ui"):
                    state["refresh_ui"]()
                return False
            theme = _hub_theme.clone_theme(state["working"])
            theme["roles"][role] = norm
            theme["name"] = "Custom"
            if state["harmony"]:
                theme = _hub_theme.harmonize(theme, role)
            preview(theme, "custom")
            return True

        def pick_role(role):
            current = QColor(state["working"]["roles"][role])
            chosen = QColorDialog.getColor(
                current, dlg,
                "Pick %s colour" % _hub_theme.ROLE_LABELS[role])
            if chosen.isValid():
                set_role(role, chosen.name())

        def undo():
            if not state["undo_stack"]:
                return
            theme, preset = state["undo_stack"].pop()
            preview(theme, preset, push_undo=False)

        def reset_theme():
            preview(_hub_theme.default_theme(), "dynasty_navy")

        def clear_paint():
            self._hub_paint = {}
            self._restyle_hub_widgets()
            state["warnings"] = [
                "Widget paint cleared — Done keeps it, "
                "Cancel brings it back."]
            if state.get("refresh_ui"):
                state["refresh_ui"]()

        def _settings():
            return QSettings("Puck Dynasty", "Hub")

        def save_named():
            from native_ui.dialogs import modal as _input
            name, ok = _input.get_text(
                dlg, "Save theme", "Theme name:")
            if ok and name.strip():
                _hub_theme.save_named_theme(
                    _settings(), name.strip(), state["working"])
                state["warnings"] = [
                    "Saved theme “%s”." % name.strip()]
                if state.get("refresh_ui"):
                    state["refresh_ui"]()
                    state["ui"]["named_combo"].setCurrentText(
                        name.strip())

        def load_named():
            combo = state.get("ui", {}).get("named_combo")
            name = combo.currentText() if combo else ""
            if not name:
                return
            theme = _hub_theme.load_named_theme(_settings(), name)
            if theme is None:
                state["warnings"] = [
                    "Saved theme “%s” could not be read." % name]
                if state.get("refresh_ui"):
                    state["refresh_ui"]()
                return
            preview(theme, "custom")

        def delete_named():
            combo = state.get("ui", {}).get("named_combo")
            name = combo.currentText() if combo else ""
            if name and _hub_theme.delete_named_theme(
                    _settings(), name):
                state["warnings"] = ["Deleted theme “%s”." % name]
                if state.get("refresh_ui"):
                    state["refresh_ui"]()

        def export_code():
            code = _hub_theme.encode_theme(state["working"])
            edit = state.get("ui", {}).get("code_edit")
            if edit is not None:
                edit.setText(code)
                edit.selectAll()
            try:
                QApplication.clipboard().setText(code)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            state["warnings"] = [
                "Theme code copied — share it anywhere."]
            if state.get("refresh_ui"):
                state["refresh_ui"]()
                # refresh_ui does not touch the code field.

        def import_code():
            edit = state.get("ui", {}).get("code_edit")
            code = edit.text().strip() if edit else ""
            try:
                theme = _hub_theme.decode_theme(code)
            except ValueError as exc:
                state["warnings"] = [str(exc)]
                if state.get("refresh_ui"):
                    state["refresh_ui"]()
                return
            preview(theme, "custom")

        state.update({
            "preview": preview, "apply_preset": apply_preset,
            "set_role_hex": set_role, "pick_role": pick_role,
            "undo": undo, "reset": reset_theme,
            "clear_paint": clear_paint, "save_named": save_named,
            "load_named": load_named, "delete_named": delete_named,
            "export_code": export_code, "import_code": import_code,
        })
        dlg._theme_state = state

        root = QVBoxLayout(dlg)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(12)
        title = QLabel("Customize Home Screen")
        title.setObjectName("cust-title"); root.addWidget(title)
        sub = QLabel("Choose what appears on your home screen, "
                     "and paint it your colours. Done keeps your "
                     "changes; Cancel puts everything back.")
        sub.setObjectName("cust-sub"); root.addWidget(sub)

        body = QHBoxLayout(); body.setSpacing(16); root.addLayout(body, 1)
        # Category rail: widget groups + Phase 2 categories +
        # Colours.  Extra panels live in the "panels" group for
        # order/visibility; the rail just filters the cards.
        _extra_by_cat = {}
        for _k, (_cat, _h, _s, _d) in HUB_EXTRA_PANELS.items():
            _extra_by_cat.setdefault(_cat, []).append(_k)
        _orig_panels = [k for k, _l in HUB_WIDGET_GROUPS["panels"]
                        if k not in HUB_EXTRA_PANELS]
        categories = [
            ("tiles", "Navigation", "tiles", None),
            ("strip", "Team Snapshot", "strip", None),
            ("panels", "Panels", "panels", _orig_panels),
            ("front_office", "Front Office", "panels",
             _extra_by_cat.get("Front Office", [])),
            ("team_panels", "Team", "panels",
             _extra_by_cat.get("Team", [])),
            ("league", "League", "panels",
             _extra_by_cat.get("League", [])),
            ("yours", "Yours", "panels",
             _extra_by_cat.get("Yours", [])),
            ("colours", "🎨 Colours", None, None),
        ]
        rail = QVBoxLayout(); rail.setSpacing(8)
        cat_btns = {}
        for cat_key, name, _group, _keys in categories:
            b = QPushButton(name); b.setObjectName("cust-cat")
            b.setCheckable(True); b.setCursor(Qt.PointingHandCursor)
            rail.addWidget(b); cat_btns[cat_key] = b
        rail.addStretch(); body.addLayout(rail)
        # Widget cards / colours page (scrollable)
        scroll = QScrollArea(); scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        cards_host = QWidget(); cards_lay = QVBoxLayout(cards_host)
        cards_lay.setSpacing(10); cards_lay.addStretch()
        scroll.setWidget(cards_host); body.addWidget(scroll, 3)
        # On your home screen (reorder)
        side = QVBoxLayout(); side.setSpacing(8)
        side_head = QLabel("ON YOUR HOME SCREEN")
        side_head.setObjectName("cust-size"); side.addWidget(side_head)
        side_note = QLabel("Drag ⠿ to reorder within each section "
                           "(or Alt+↑/↓).")
        side_note.setObjectName("cust-card-desc"); side.addWidget(side_note)
        order_lists = {}
        for group in ("tiles", "strip", "panels"):
            lab = QLabel(self._WIDGET_META[group][0])
            lab.setObjectName("cust-card-name"); side.addWidget(lab)
            lw = _HubOrderList()
            lw.setSpacing(2)
            side.addWidget(lw, 1); order_lists[group] = lw
        body.addLayout(side, 2)

        toggles = {}

        def refresh_side():
            for group, lw in order_lists.items():
                lw.blockSignals(True); lw.clear()
                labels = dict(HUB_WIDGET_GROUPS[group])
                for k in self._hub_order[group]:
                    if k in self._hub_visible[group]:
                        it = QListWidgetItem("⠿  " + labels[k])
                        it.setData(Qt.UserRole, k); lw.addItem(it)
                lw.blockSignals(False)

        def refresh_toggles():
            for (group, key), btn in toggles.items():
                on = key in self._hub_visible[group]
                btn.blockSignals(True); btn.setChecked(on)
                btn.setText("✓ Added" if on else "+ Add")
                btn.blockSignals(False)

        def _config_row(key):
            """Inline config for configurable widgets."""
            if key not in ("rival_watch", "pinned_players"):
                return None
            row = QHBoxLayout()
            row.setSpacing(6)
            edit = QLineEdit()
            if key == "rival_watch":
                edit.setPlaceholderText("Rival team name")
                edit.setText(str(self._hub_widget_config.get(
                    "rival_name", "") or ""))
            else:
                edit.setPlaceholderText(
                    "Pinned players, comma separated")
                edit.setText(", ".join(
                    self._hub_widget_config.get("pinned_names")
                    or []))
            edit.setProperty("config_key", key)
            row.addWidget(edit, 1)
            set_btn = QPushButton("Set")
            set_btn.setObjectName("cust-preset")

            def _set(_c=False, k=key, e=edit):
                if k == "rival_watch":
                    self._hub_widget_config["rival_name"] = \
                        e.text().strip()
                else:
                    self._hub_widget_config["pinned_names"] = [
                        n.strip() for n in e.text().split(",")
                        if n.strip()]
                self._save_widget_config()
                if self._hub_ctx:
                    self._fill_extra_panels(*self._hub_ctx)
                    self._relayout_panels()
            set_btn.clicked.connect(_set)
            row.addWidget(set_btn)
            return row

        def show_category(cat_key):
            for g, b in cat_btns.items():
                b.setChecked(g == cat_key)
            while cards_lay.count() > 1:
                item = cards_lay.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            toggles.clear()
            cards_host.setMinimumHeight(0)
            if cat_key == "colours":
                page = self._build_colours_page(state)
                page.setMinimumHeight(page.sizeHint().height())
                cards_lay.insertWidget(0, page)
                cards_host.setMinimumHeight(
                    cards_host.sizeHint().height())
                return
            _ck, _name, group, filter_keys = next(
                c for c in categories if c[0] == cat_key)
            _gname, hue_key, meta = self._WIDGET_META[group]
            card_hue = {"tiles": roles["tiles"],
                        "strip": roles["strip"],
                        "panels": roles["panel"]}[group]
            for key, label in HUB_WIDGET_GROUPS[group]:
                if filter_keys is not None and key not in filter_keys:
                    continue
                glyph, desc, size = meta.get(
                    key, ("▤", "", "Widget"))
                card = QFrame(); card.setObjectName("cust-card")
                cl = QHBoxLayout(card)
                cl.setContentsMargins(14, 10, 14, 10); cl.setSpacing(12)
                prev = QFrame(); prev.setFixedSize(74, 52)
                prev.setStyleSheet(
                    "background: %s; border: 1px solid %s;"
                    " border-radius: 8px;"
                    % (_hub_rgba(card_hue, 0.28),
                       _hub_rgba(card_hue, 0.85)))
                pl = QVBoxLayout(prev)
                pl.setContentsMargins(8, 6, 8, 6); pl.setSpacing(4)
                g = QLabel(glyph); g.setAlignment(Qt.AlignCenter)
                g.setStyleSheet("font-size: 18px; color: %s;" % card_hue)
                pl.addWidget(g)
                for wpx in (52, 36):
                    bar = QFrame(); bar.setFixedSize(wpx, 5)
                    bar.setStyleSheet(
                        "background: %s;"
                        " border-radius: 2px; border: none;"
                        % _hub_rgba(extras["text"], 0.28)
                        if _hub_theme.normalize_hex(extras["text"])
                        else "rgba(255,255,255,0.28)")
                    pl.addWidget(bar)
                cl.addWidget(prev)
                texts = QVBoxLayout(); texts.setSpacing(2)
                nm = QLabel(label); nm.setObjectName("cust-card-name")
                ds = QLabel(desc); ds.setObjectName("cust-card-desc")
                ds.setWordWrap(True)
                sz = QLabel(size.upper()); sz.setObjectName("cust-size")
                texts.addWidget(nm); texts.addWidget(ds)
                texts.addWidget(sz)
                cfg = _config_row(key)
                if cfg is not None:
                    texts.addLayout(cfg)
                cl.addLayout(texts, 1)
                btn = QPushButton("+ Add"); btn.setObjectName("cust-toggle")
                btn.setCheckable(True); btn.setCursor(Qt.PointingHandCursor)
                def _toggle(on, g=group, k=key):
                    (self._hub_visible[g].add if on
                     else self._hub_visible[g].discard)(k)
                    self._apply_widget_prefs()
                    if g == "panels" and self._hub_ctx:
                        self._fill_extra_panels(*self._hub_ctx)
                        self._relayout_panels()
                    refresh_side(); refresh_toggles()
                btn.toggled.connect(_toggle)
                toggles[(group, key)] = btn
                cl.addWidget(btn)
                cards_lay.insertWidget(cards_lay.count() - 1, card)
            refresh_toggles()

        for cat_key, b in cat_btns.items():
            b.clicked.connect(
                lambda _c=False, g=cat_key: show_category(g))
        for group, lw in order_lists.items():
            def _moved(*_a, g=group, w=lw):
                shown = [w.item(i).data(Qt.UserRole)
                         for i in range(w.count())]
                rest = [k for k in self._hub_order[g] if k not in shown]
                self._hub_order[g] = shown + rest
                self._apply_widget_prefs()
            lw.reordered.connect(_moved)

        foot = QHBoxLayout(); root.addLayout(foot)
        def preset(visible_map):
            for g in HUB_WIDGET_GROUPS:
                self._hub_visible[g] = set(visible_map[g])
            self._apply_widget_prefs()
            if self._hub_ctx:
                self._fill_extra_panels(*self._hub_ctx)
                self._relayout_panels()
            refresh_side(); refresh_toggles()
        bare = QPushButton("Bare bones"); bare.setObjectName("cust-preset")
        bare.clicked.connect(lambda: preset(HUB_DEFAULT_VISIBLE))
        essentials = QPushButton("Essentials")
        essentials.setObjectName("cust-preset")
        essentials.clicked.connect(lambda: preset({
            "tiles": ("roster", "inbox", "schedule", "stats",
                      "lines", "standings"),
            "strip": ("record", "points", "streak", "cap"),
            "panels": ("next", "stand", "lead", "form", "inj", "inbox")}))
        show_all = QPushButton("Show all"); show_all.setObjectName("cust-preset")
        show_all.clicked.connect(lambda: preset({
            g: [k for k, _l in d]
            for g, d in HUB_WIDGET_GROUPS.items()}))
        reset = QPushButton("Reset layout")
        reset.setObjectName("cust-preset")
        reset.clicked.connect(lambda: (self._hub_reset_layout(),
                                       refresh_side(), refresh_toggles()))
        foot.addWidget(reset)
        for b in (bare, essentials, show_all):
            b.setCursor(Qt.PointingHandCursor); foot.addWidget(b)
        foot.addStretch()

        def _done():
            self._apply_hub_theme(state["working"],
                                  preset=state["preset"],
                                  save=True)
            self._save_paint()
            dlg.accept()

        def _cancel():
            self._hub_visible = copy.deepcopy(
                state["snapshot_visible"])
            self._hub_order = copy.deepcopy(state["snapshot_order"])
            self._hub_sizes = copy.deepcopy(state["snapshot_sizes"])
            self._hub_paint = copy.deepcopy(state["snapshot_paint"])
            if self._hub_widget_config != state["snapshot_widgets"]:
                self._hub_widget_config = state["snapshot_widgets"]
                self._save_widget_config()
                if self._hub_ctx:
                    self._fill_extra_panels(*self._hub_ctx)
            self._apply_widget_prefs()
            self._apply_hub_theme(state["snapshot_theme"],
                                  preset=state["snapshot_preset"])
            dlg.reject()

        cancel = QPushButton("Cancel"); cancel.setObjectName("cust-preset")
        cancel.setToolTip("Put colours and layout back how they were")
        cancel.clicked.connect(_cancel)
        foot.addWidget(cancel)
        done = QPushButton("Done"); done.setObjectName("cust-done")
        done.clicked.connect(_done)
        foot.addWidget(done)
        dlg._cat_btns = cat_btns
        dlg._order_lists = order_lists
        dlg._toggles = toggles
        dlg._show_category = show_category
        show_category("tiles"); refresh_side()
        return dlg


    def _open_customize_menu(self):
        self._adopt_spare()
        self._build_customize_dialog().exec()
        self._release_spare()
        self._save_widget_prefs()

    def _toggle_panel(self, key, visible):
        (self._hub_visible["panels"].add if visible else
         self._hub_visible["panels"].discard)(key)
        self._apply_widget_prefs()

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
            # By hand: running the whole event loop here let timers fire
            # in the middle of a refresh.
            for panel in self.findChildren(QFrame):
                for row in panel.findChildren(
                        QWidget, options=Qt.FindDirectChildrenOnly):
                    if not row.testAttribute(Qt.WA_WState_ExplicitShowHide):
                        row.show()
            QCoreApplication.sendPostedEvents(None, QEvent.LayoutRequest)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        visible = []
        _defs = {k: (l, a) for k, l, a in self._PANEL_DEFS}
        for key in self._hub_order["panels"]:
            _label, attr = _defs[key]
            panel = getattr(self, attr, None)
            if panel is None:
                continue
            show = ((key in self._hub_visible["panels"]
                     or key in self._spare_panels())
                    and not getattr(panel, "_hub_auto_hidden", False))
            panel.setVisible(show and self._has_career)
            if show:
                panel.setProperty("hub_key", key)
                visible.append(panel)
        for panel in (self.panel_sched, self.panel_morale,
                      self.panel_iconic):
            panel.hide()
        # Detach everything, then re-place (QGridLayout keeps
        # stale row heights for removed widgets otherwise).
        while grid.count():
            grid.takeAt(0)
        row = col = 0
        row_height = {}
        for i, panel in enumerate(visible):
            span = min(self._hub_size(
                "panels", panel.property("hub_key")), 4)
            if span == 1 and i == len(visible) - 1 and col == 2:
                span = 2
            if col + span > 4:
                # The one before takes the room left over, or a widget
                # made wider left a hole in the row above it.
                last = row_height[row][-1]
                at = grid.getItemPosition(grid.indexOf(last))
                grid.addWidget(last, row, at[1], 1, 4 - at[1])
                row += 1; col = 0
            grid.addWidget(panel, row, col, 1, span)
            row_height.setdefault(row, []).append(panel)
            col += span
            if col >= 4:
                row += 1; col = 0
        for pn in visible:
            # Distribute short panel content over the stretched
            # panel height (preseason panels are one row tall at
            # 1600x1000): stretches between rows spread them
            # evenly instead of a void under the last row.
            # Signature-guarded so relayouts don't stack spacers;
            # _clear_panel wipes them on refill.
            try:
                body = pn._body
                sig = tuple(id(body.itemAt(i).widget()
                               or body.itemAt(i).layout())
                            for i in range(body.count())
                            if body.itemAt(i).spacerItem() is None)
                if self._follows_app():
                    # Rows sit together at the top, like every list.
                    body.setSpacing(12 if self._roomy(950)
                                    else 7 if self._roomy(780) else 3)
                    if sig and body.itemAt(
                            body.count() - 1).spacerItem() is None:
                        body.addStretch(1)
                elif (getattr(pn, "_hub_dist_sig", None) != sig
                        and 2 <= len(sig) <= 14):
                    pn._hub_dist_sig = sig
                    for i in range(body.count() - 1, 0, -1):
                        if body.itemAt(i).spacerItem() is None:
                            body.insertStretch(i, 1)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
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
                _log.debug("suppressed exception", exc_info=True)
        for r in range(max(grid.rowCount(), len(row_height))):
            row = row_height.get(r, [])
            # Rows stretch to fill a tall hub (no dead gap above
            # the ticker when everything fits one screen).
            grid.setRowStretch(r, 1 if row else 0)
            grid.setRowMinimumHeight(
                r, max((pn.minimumSizeHint().height()
                        for pn in row), default=0))
        grid.invalidate()
        self.updateGeometry()

    _has_form = False

    def _spare_panels(self):
        """More widgets while Home is as it came and the window is tall
        enough for a second row of them. Any choice in Customize or Edit
        Layout is the player's own and is left exactly as made."""
        plan = HUB_LAYOUTS[self._theme_layout()]
        if (self._hub_edit or self._hub_visible["panels"]
                != set(plan["panels"])
                or getattr(self, "_view_height", 0)
                < 780):
            return ()
        # Before the first game there is no form, only the same fixtures
        # Next Games lists.
        return tuple(k for k in plan["spare"]
                     if k != "form" or self._has_form)

    _adopted = None

    def _layout_now(self):
        return copy.deepcopy((self._hub_visible, self._hub_order,
                              self._hub_sizes, self._hub_paint))

    def _adopt_spare(self):
        """Editing starts from what is on screen: the second row becomes
        part of the layout, to move, size and paint like the rest."""
        extra = self._spare_panels()
        if extra:
            self._hub_visible["panels"] = (
                set(self._hub_visible["panels"]) | set(extra))
            self._adopted = (extra, self._layout_now())

    def _release_spare(self):
        """Nothing was changed: Home goes back to fitting the window."""
        adopted, self._adopted = self._adopted, None
        if adopted and self._layout_now() == adopted[1]:
            self._hub_visible["panels"] = (
                set(self._hub_visible["panels"]) - set(adopted[0]))
            self._relayout_panels()

    def _roomy(self, height):
        return getattr(self, "_view_height", 0) >= height

    def set_view_height(self, height):
        """How much of Home can be seen at once (from its scroll area)."""
        before = self._spare_panels()
        self._view_height = height
        if self._spare_panels() != before and self._has_career:
            if self._hub_ctx:
                self._fill_extra_panels(*self._hub_ctx)
            self._relayout_panels()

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
                    "Auto-advance unavailable \u2014 clear the %d "
                    "blocker%s above first" % (
                        n, "s" if n != 1 else ""))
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
            _log.debug("suppressed exception", exc_info=True)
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
        """Save and quit (mirrors web footer Exit button).

        A failed save used to quit anyway, silently losing the
        session. Now save_game reports + warns, and quitting past
        a failed save needs an explicit yes.
        """
        saved = True
        try:
            saved = bool(self._main.save_game())
        except Exception as e:
            _log.exception("save before exit failed")
            print("[hub] save before exit failed: %s" % e)
            saved = False
        if not saved:
            from native_ui.dialogs import modal as _m
            if not _m.confirm(
                    self, "Save failed",
                    "Your career could not be saved (see the "
                    "message just shown). Quit anyway and lose "
                    "progress since your last save?"):
                return
        try:
            QApplication.instance().quit()
        except Exception:
            _log.debug("suppressed in _on_hub_exit", exc_info=True)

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
                         or "NHL") == self._fixture_code)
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
        return ((self._game_val(g, "league", default="NHL") or "NHL")
                == self._fixture_code)

    #: The code on the games of the user's own league, read each refresh.
    _fixture_code = "NHL"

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

        Scores are not on the raw league.schedule entries: they come from
        joining gm.game_results by date + matchup, the same join
        _game_played_state uses in native_ui/screens/schedule.py.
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

        The engine stamps finished entries 'played' and watch.py marks its
        own 'watched'. Entries from before the stamp existed are found by
        joining the result record by date + matchup (_match_result).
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
        if resolved is not None:
            from managed_leagues import fixture_code
            self._fixture_code = fixture_code(resolved[2])
        if resolved is None:
            self._hub_painted = False
            self._refresh_precareer()
            return
        game, gm, team = resolved
        self._hub_ctx = (game, gm, team)
        self._has_career = True
        self._follow_theme_layout()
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
                for _panel in [getattr(self, _a)
                               for _k, _l, _a in self._PANEL_DEFS] + [
                               self.panel_sched, self.panel_morale,
                               self.panel_iconic]:
                    for _lab in _panel.findChildren(QLabel):
                        if isinstance(_lab, _HubElideLabel):
                            # Elide rows manage their own width;
                            # resetting min-width/word-wrap here
                            # crushed the stat side to ~30px.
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
                self._claim_height()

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
                _log.debug("suppressed exception", exc_info=True)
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
                self.ready_pill.setText(
                    "\u25cf %d thing%s need%s attention%s" % (
                        len(blockers), "s" if len(blockers) != 1 else "",
                        "" if len(blockers) != 1 else "s",
                        (": " + first) if first else ""))
                self.hero_title.setText("CONTINUE \u2014 ACTION NEEDED")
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
                    "Auto-advance unavailable \u2014 clear the %d "
                    "blocker%s above first" % (
                        len(blockers),
                        "s" if len(blockers) != 1 else ""))
            else:
                self.ready_pill.setText("\u25cf Ready to play")
                self.hero_title.setText("CONTINUE SEASON")
                self.auto_btn.setEnabled(True)
                self.auto_btn.show()
                self._refresh_auto_note()
        except Exception:
            _log.debug("suppressed in _refresh_hero_state", exc_info=True)
        return blockers

    def _tile_click(self, screen):
        if (getattr(self, "_pending_fantasy", False)
                and screen in ("lines", "practice_center")):
            # Pre-draft those screens describe a roster that is
            # about to be redistributed; the draft is the truth.
            self._main.show_screen("fantasy_draft")
            return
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
            tile.setVisible(visible and _k in self._hub_visible["tiles"])
        if getattr(self, "_more_label", None) is not None:
            self._more_label.setVisible(visible)
        for _k, cell in getattr(self, "_strip", {}).items():
            cell.setVisible(visible and _k in self._hub_visible["strip"])
        for _key, _label, attr in self._PANEL_DEFS:
            getattr(self, attr).setVisible(
                visible and _key in self._hub_visible["panels"])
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
        self.team_label.setPixmap(brand_pixmap(
            NAME, 30, self.team_label.devicePixelRatioF()))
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
            rows.append((text, label, target, b))
        # Lines completeness (native slot keys only; merged dict also
        # carries sim keys for the same players).
        try:
            lineup = getattr(team, "lineup", None) or {}
            # Distinct dressed players (native+sim keys duplicate the
            # same players; PP/PK reuse ES players).
            filled = len({id(v) for v in lineup.values() if v is not None})
        except Exception:
            filled = 0
        if filled < 18:
            rows.append((
                "Set your lines — Auto Best dresses your best "
                "lineup in one click, then Save Lines.",
                "Open Lines", "lines",
                {"id": "set_lines", "title": "Set your lines",
                 "detail": "Dress the best lineup (Auto Best).",
                 "auto_action": ("Auto Best lines",
                                 lambda _t=team: _delegate_auto_lines(_t))}))
        if gp == 0:
            # Lane J: career auto-saves at creation + on close, so the
            # old "save so this start is never lost" task is obsolete.
            if not blockers:
                rows.append((
                    "Play your first game — Continue advances to "
                    "opening night.",
                    "Continue", None, None))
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
        for text, label, target, blocker in rows[:5]:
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
            # Delegate to Assistant GM on every hub blocker/item row --
            # same engine/report/undo as the blocker dialog. Disabled
            # with the reason when no safe delegate exists.
            if blocker is not None:
                try:
                    import assistant_gm_delegate as _agd
                    _plan = _agd.plan_for(self._main.game, blocker)
                except Exception:
                    _plan = None
                if _plan is not None:
                    dbtn = QPushButton("Delegate to Assistant GM")
                    dbtn.setObjectName("hub-task-btn")
                    dbtn.setCursor(Qt.PointingHandCursor)
                    dbtn.setToolTip(_plan["plan"])
                    if _plan["available"]:
                        dbtn.clicked.connect(
                            lambda _c=False, bb=blocker:
                            self._main.delegate_blocker(bb))
                    else:
                        dbtn.setEnabled(False)
                    row.addWidget(dbtn)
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

        Shown only before the hub has ever painted; repainted at each
        stage without running the event loop (a timer firing mid-refresh
        could start another one).  No percentage: stages are named, never
        quantified with a made-up fraction."""
        try:
            self._loading.setText(
                "\u27f3 LOADING FRANCHISE\u2026"
                + ((" " + stage) if stage else ""))
            self._loading.resize(self.size())
            self._loading.move(0, 0)
            self._loading.show()
            self._loading.raise_()
            self._loading.repaint()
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
            from managed_leagues import is_managed
            from native_ui.screens.standings import (
                _apply_standings_sort, _rich_team_rows)
            _all_rows, _ = _rich_team_rows(game)
            my_row = next((r for r in _all_rows
                           if r["name"] == team_name), None)
            _division = getattr(team, "division", "") or ""
            div_rows = _apply_standings_sort(
                [r for r in _all_rows
                 if (_division and r["division"] == _division)
                 or is_managed(getattr(team, "league_name", ""))],
                "Points")
        except Exception:
            div_rows = []
        return div_rows, my_row

    def _refresh_apply_theming(self, primary, deep, soft):
        """Team colour as accent only: top bar, franchise
        eyebrow/rule, Continue hero.  Tiles, strip and panels keep
        their constant HUB_POP hues (set at build) for every club
        -- deriving them from the club primary is what washed a
        blue club's whole hub blue (Caleb 2026-12-29)."""
        # Default Dynasty Navy: team colour is the accent (top
        # bar, eyebrow/rule, hero) exactly as approved.  Any
        # custom/preset theme: the player's accent role wins on
        # the hub; the top bar keeps the club colour.
        team_accent = self._team_accent(primary)
        accent = (team_accent if self._hub_theme_preset
                  == "dynasty_navy" and self._is_default_theme()
                  else self._roles()["accent"])
        self._team_accent_hex = team_accent
        topbar = getattr(self._main, "topbar", None)
        if topbar is not None and hasattr(topbar, "set_team_accent"):
            topbar.set_team_accent(team_accent)
        skin.set_club(team_accent)
        self.eyebrow.setStyleSheet(
            "font-size: 12px; font-weight: 800; letter-spacing: 3px; "
            "color: %s; background: transparent;" % accent)
        self._hub_rule.setStyleSheet(
            "background: %s; border: none;" % accent)
        # Caleb 2026-12-29: solid club colour behind the hero
        # text box looks awful. Neutral panel, club colour as
        # border/accent only; text stays white.
        fg = self._extras()["text_strong"]
        self._hero_fg = fg
        # One colour for everything that can be pressed. The club's own is
        # for the club: its name and its mark.
        house = self._follows_app()
        go = TOKENS["accent_dark"] if house else accent
        on_go = skin.drawn(skin.on_button()) if house else self._contrast_text(accent)
        self.hero.setStyleSheet(
            "#hub-hero { background: %s; border: 1px solid %s;"
            " border-radius: 10px; }"
            % (TOKENS["panel"] if house else self._extras()["surface_alt"],
               TOKENS["panel"] if house else self._extras()["border"]))
        self.hero_go.setStyleSheet(
            "#hub-hero-go { background: %s; border-radius: 9px; }" % go)
        self.hero_title.setStyleSheet(
            "font-size: 15px; font-weight: 800; color: %s;"
            " background: transparent;" % on_go)
        self.hero_arrow.setStyleSheet(
            "font-size: 18px; font-weight: 800; color: %s;"
            " background: transparent; min-width: 0px; min-height: 0px;"
            % on_go)
        self.hero_next.setStyleSheet(
            "font-size: 18px; font-weight: 700; color: %s;"
            " background: transparent;" % fg)
        self.ready_pill.setStyleSheet(
            "font-size: 13px; font-weight: 700; color: %s;"
            " background: transparent; border: none; padding: 0px;"
            % (TOKENS["warn2"] if getattr(self, "_blocker_count", 0)
               else TOKENS["good_light"]))
        for btn in (self.auto_btn, self.load_btn):
            btn.setStyleSheet(
                "background: transparent; color: %s;"
                " border: 1px solid %s; border-radius: 8px;"
                " padding: 8px 14px; font-size: 13px;"
                " font-weight: 700;"
                % (fg, TOKENS["border_strong"] if house else accent))
        self.new_career_btn.setStyleSheet(
            "background: %s; color: %s; border: none;"
            " border-radius: 8px; padding: 8px 22px;"
            " font-size: 15px; font-weight: 800;"
            % (go, on_go))
        self.auto_note.setStyleSheet(
            "font-size: 12px; font-weight: %d; color: %s;"
            " background: transparent;"
            % (700 if getattr(self, "_blocker_count", 0) else 600,
               fg))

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
                if wins + losses + otl == 0 and hasattr(date, "month") \
                        and self._fixture_code == "NHL":
                    from training_camp import CAMP_END
                    if date.month == 9 and date.day < 22:
                        self.record_label.setText("TRAINING CAMP")
                        self._phase_pill = (
                            "Training camp to Sep %d \u2014 preseason "
                            "opener Sep 22" % CAMP_END[1])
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
        gp = wins + losses + otl
        self._strip["record"]._lab.setText("RECORD")
        self._strip["points"]._lab.setText("POINTS")
        self._strip["record"]._val.setText("%d-%d-%d" % (wins, losses, otl))
        self._strip["record"]._sub.setText("%d GP" % gp)

        from managed_leagues import is_managed, table_name
        division = table_name(team)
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
                    "%d%s in %s" % (rank, suffix, "the league"
                                    if is_managed(team.league_name)
                                    else "division"))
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
            from managed_leagues import money_tile
            label, value, note = money_tile(team)
            self._strip["cap"]._lab.setText(label)
            self._strip["cap"]._val.setText(value)
            self._strip["cap"]._sub.setText(note)
        except Exception:
            _log.debug("suppressed in _refresh_strip_special_teams", exc_info=True)

    @staticmethod
    def _strength_bar(value):
        """10-cell text bar + tier colour for a 0-100 strength.

        Scale anchors: 68 -> 3 filled, 81 -> 6, 92 -> 9, in the same
        colours as every other rating bar (palette.rating_color); empty cells are light shade so the bar
        length is constant and comparable across strip cells."""
        try:
            v = float(value or 0)
        except Exception:
            v = 0.0
        filled = max(0, min(10, int(round((v - 55.0) / 4.2))))
        bar = "\u2588" * filled + "\u2591" * (10 - filled)
        from native_ui.palette import rating_color
        return bar, rating_color(v)

    def _refresh_strip_preseason(self, game, gm, team, team_name):
        """0 GP strip: roster strength, unit ratings, prospects,
        young core, preseason opener and cap -- real numbers a GM
        acts on in camp, not eight dashes."""
        from native_ui.screens.base import _ovr
        roster = list(getattr(team, "roster", None) or [])

        def avg_top(players, n):
            vals = sorted((_ovr(p) for p in players), reverse=True)[:n]
            return (sum(vals) / len(vals)) if vals else 0.0

        def set_cell(key, label, val, sub, strength=None):
            cell = self._strip[key]
            cell._lab.setText(label)
            cell._val.setText(val)
            if strength is not None:
                bar, colour = self._strength_bar(strength)
                sub = "%s %s" % (bar, sub) if sub else bar
                cell._sub.setStyleSheet("color: %s;" % colour)
            else:
                cell._sub.setStyleSheet("")
            cell._sub.setText(sub)

        # Fantasy-pending gate: the roster is about to be
        # redistributed, so roster-derived strip numbers would lie.
        # Dash them, route clicks to the draft, keep NEXT GAME live.
        pending = bool(getattr(gm, "pending_fantasy_draft", False)
                       or getattr(game, "pending_fantasy_draft",
                                  False))
        self._pending_fantasy = pending
        for _k, _cell in self._strip.items():
            if pending and _k != "streak":
                _cell.setCursor(Qt.PointingHandCursor)
                _cell.setToolTip("Open the fantasy draft")
                _cell.mousePressEvent = left_click(
                    lambda: self._main.show_screen("fantasy_draft"))
            else:
                _cell.setCursor(Qt.ArrowCursor)
                _cell.setToolTip("")
                _cell.mousePressEvent = lambda event: None
        if pending:
            for _k, _lab in (("record", "ROSTER STRENGTH"),
                             ("points", "FORWARDS"),
                             ("gf", "DEFENSE"), ("ga", "GOALTENDING"),
                             ("pp", "PROSPECTS"), ("pk", "YOUNG CORE"),
                             ("cap", "CAP SPACE")):
                set_cell(_k, _lab, "\u2014",
                         "Fantasy draft pending \u2014 "
                         "roster not drafted yet")
        else:
            fwd = [p for p in roster if self._pos_group(p) == "F"]
            dfn = [p for p in roster if self._pos_group(p) == "D"]
            gol = [p for p in roster if self._pos_group(p) == "G"]
            best = max(roster, key=_ovr, default=None)
            set_cell("record", "ROSTER STRENGTH",
                     "%.1f" % avg_top(roster, 20) if roster else "\u2014",
                     "Top-20 avg OVR" + (
                         " \u00b7 best %s %d" % (
                             (getattr(best, "full_name", "") or "")
                             .split()[-1], _ovr(best)) if best else ""),
                     strength=avg_top(roster, 20) if roster else None)
            set_cell("points", "FORWARDS",
                     "%.1f" % avg_top(fwd, 12) if fwd else "\u2014",
                     "Top-12 avg \u00b7 %d rostered" % len(fwd),
                 strength=avg_top(fwd, 12) if fwd else None)
            set_cell("gf", "DEFENSE",
                     "%.1f" % avg_top(dfn, 6) if dfn else "\u2014",
                     "Top-6 avg \u00b7 %d rostered" % len(dfn),
                 strength=avg_top(dfn, 6) if dfn else None)
            set_cell("ga", "GOALTENDING",
                     str(_ovr(max(gol, key=_ovr))) if gol else "\u2014",
                     "Starter OVR \u00b7 %d rostered" % len(gol),
                 strength=(_ovr(max(gol, key=_ovr))
                           if gol else None))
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
            set_cell("pp", "PROSPECTS", str(len(pool)),
                     top_prosp or "In the system")
            young = [p for p in roster
                     if (getattr(p, "age", 99) or 99) <= 24]
            set_cell("pk", "YOUNG CORE", str(len(young)),
                     "Age 24 & under" + (
                         " \u00b7 " + ", ".join(
                             (getattr(p, "full_name", "") or "")
                             .split()[-1]
                             for p in sorted(young, key=_ovr,
                                             reverse=True)[:2])
                         if young else ""))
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
            return
        try:
            from managed_leagues import money_tile
            set_cell("cap", *money_tile(team))
        except Exception:
            set_cell("cap", "CAP SPACE", "\u2014", "Salary cap")

    @staticmethod
    def _entry_is_preseason(g, gd=None):
        if isinstance(g, dict) and "preseason" in g:
            return bool(g.get("preseason"))
        if isinstance(g, dict) and g.get("league", "NHL") != "NHL":
            return False                # those seasons start in September
        return bool(gd is not None and getattr(gd, "month", None) == 9)

    def _skater_points(self, p):
        return self._pstat(p, "goals") + self._pstat(p, "assists")

    def _matchup_side(self, gm, league, name):
        """A club as the matchup draws it: record, form, leading man."""
        from native_ui.screens.base import avatar_icon, _ovr
        from native_ui.team_colors import colors
        from native_ui.utils import hub_short_name
        tint = colors(name)
        team = next((t for t in (getattr(league, "teams", None) or [])
                     if getattr(t, "team_name", "") == name), None)
        wins, losses, otl = (
            int(getattr(team, k, 0) or 0)
            for k in ("wins", "losses", "ot_losses"))
        record = "%d-%d-%d" % (wins, losses, otl)
        if wins + losses + otl:
            record += "  \u00b7  %d pts" % (
                2 * wins + otl + getattr(team, "bonus_points", 0))
        skaters = [p for p in (getattr(team, "roster", None) or [])
                   if not getattr(p, "is_goalie", False)]
        star = None
        if skaters:
            best = max(skaters, key=self._skater_points)
            points = self._skater_points(best)
            if not points:
                best = max(skaters, key=_ovr)
            star = (avatar_icon(best, tint, 100).pixmap(100, 100),
                    hub_short_name(getattr(best, "full_name", "?"), 9),
                    "%d pts" % points if points else "%d OVR" % _ovr(best))
        return Side(name, _team_abbr(name), tint, record,
                    self._team_recent_results(gm, team, 5) if team else (),
                    star)

    def _fill_matchup(self, next_game, game, gm, team_name):
        shown = False
        try:
            if next_game is not None and self._follows_app():
                home, away = self._sched_teams(next_game)
                day = self._sched_date(next_game)
                league = (getattr(game, "league", None)
                          or getattr(gm, "league", None))
                self.matchup.show_game(
                    self._matchup_side(gm, league, away),
                    self._matchup_side(gm, league, home),
                    day.strftime("%a %b ") + str(day.day),
                    "Preseason" if self._entry_is_preseason(next_game, day)
                    else "Home" if home == team_name else "On the road")
                shown = True
        except Exception:
            _log.warning("the matchup could not be drawn", exc_info=True)
        self.matchup.setVisible(shown)
        self.hero_next.setVisible(not shown)

    def _refresh_next_game(self, game, gm, team_name):
        """Hero 'next game' line and the next-game side panel."""
        # ---- next game (date-driven) ----
        # A game dated today is "next" only if it hasn't been played yet;
        # the engine sims games when their date == current_date.
        next_txt = "Next: \u2014"
        self._next_short = ""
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
                self._next_short = ("vs " + away if home == team_name
                                    else "at " + home)
                try:
                    next_txt += " \u00b7 " + gd.strftime("%a %b %d")
                    self._next_short += gd.strftime(" \u00b7 %a %b %d")
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                if self._entry_is_preseason(next_game, gd):
                    next_txt += " (preseason)"
                    if (today is not None and gd > today
                            and getattr(today, "month", None) == 9
                            and today.day < 22):
                        next_txt = ("Training camp \u2014 " + next_txt)
        except Exception:
            _log.debug("suppressed in _refresh_next_game", exc_info=True)
        self.hero_next.setText(next_txt)
        self._fill_matchup(next_game, game, gm, team_name)
        if next_game is not None:
            self._fill_next_panel(next_game, team_name, today=today)
        else:
            self._clear_panel(self.panel_next)
            self.panel_next._body.addWidget(self._hub_empty_state(
                "📅", "No fixture circled yet",
                "Clear any blockers above, then Continue — the "
                "schedule fills in as the season approaches.",
                screen="schedule",
                action_label="Open schedule ›"))
            self.panel_next._body.addStretch()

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
                _log.debug("suppressed exception", exc_info=True)
        except Exception:
            _log.debug("suppressed in _refresh_inbox_badge", exc_info=True)

    def _refresh_tile_subs(self, game, gm, team):
        """Live info under primary tile labels (density pass)."""
        try:
            if getattr(gm, "pending_fantasy_draft", False):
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
            # The hero beside it names both clubs; here that wrapped.
            self._nav_tiles["schedule"]._sub.setText(
                getattr(self, "_next_short", "") or "No game ahead")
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
            pending = bool(
                getattr(gm, "pending_fantasy_draft", False)
                or getattr(game, "pending_fantasy_draft", False))
            self._pending_fantasy = pending
            lineup = getattr(team, "lineup", None) or {}
            dressed = len({id(v) for v in lineup.values()
                           if v is not None})
            if pending:
                self._nav_tiles["lines"]._sub.setText(
                    "Fantasy draft pending — "
                    "roster not drafted yet")
                self._nav_tiles["lines"].setToolTip(
                    "Open the fantasy draft")
            else:
                self._nav_tiles["lines"]._sub.setText(
                    "%d dressed · line combinations" % dressed
                    if dressed else
                    "Line combinations — set your lines")
                self._nav_tiles["lines"].setToolTip("Open Lines")
            from managed_leagues import is_managed, table_name
            division = table_name(team)
            self._nav_tiles["standings"]._sub.setText(
                "%s Division · league table" % division
                if division and not is_managed(division) else "League table")
            injured = sum(1 for p in (getattr(team, "roster", None)
                                      or [])
                          if getattr(p, "injury", None)
                          or getattr(p, "is_injured", False))
            if pending:
                self._nav_tiles["practice"]._sub.setText(
                    "Fantasy draft pending — "
                    "roster not drafted yet")
                self._nav_tiles["practice"].setToolTip(
                    "Open the fantasy draft")
            else:
                self._nav_tiles["practice"]._sub.setText(
                    "%d injured · drills & coach runs" % injured
                    if injured else "Full squad available · drills")
                self._nav_tiles["practice"].setToolTip(
                    "Open Practice")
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
        from managed_leagues import table_name
        division = table_name(team)
        # ---- panels (2 rows; SCHEDULE merged into Next/Opening,
        # MORALE into Injuries, ICONIC into Milestones) ----
        self._fill_standings(div_rows, team_name, division, primary, wash)
        self._fill_leaders(team, gm)
        self._fill_form(team, gm, team_name)
        self._fill_availability(team)
        self._fill_prospects(team)
        self._fill_history(team)
        self._fill_inbox_recent(team)
        self._fill_extra_panels(game, gm, team)
    def _fill_extra_panels(self, game, gm, team):
        """Phase 2 opt-in panels: real-data builders from
        hub_widgets_data, filled only when visible.  Row count
        adapts to span (S/M/L = span 1/2/3).  Player/team rows
        are clickable; empty states are honest, never faked."""
        shown = set(self._hub_visible["panels"]) | set(self._spare_panels())
        visible = [k for k in HUB_EXTRA_PANELS if k in shown]
        if not visible:
            return
        try:
            from native_ui import hub_widgets_data as _hwd
        except Exception:
            _log.debug("suppressed hub_widgets_data import",
                       exc_info=True)
            return
        for key in visible:
            panel = getattr(self, "panel_" + key, None)
            if panel is None:
                continue
            _cat, head, _screen, _desc = HUB_EXTRA_PANELS[key]
            span = self._hub_size("panels", key)
            limit = {1: 5, 2: 8, 3: 12}.get(span, 5)
            if not self._hub_own:       # a theme's Home fits the window
                limit = min(limit, 5 if not self._roomy(780) else 6)
            builder = _hwd.WIDGET_BUILDERS.get(key)
            self._clear_panel(panel)
            if builder is None:
                panel._head.setText(head)
                panel._body.addWidget(self._hub_empty_state(
                    "🧊", "Widget on ice",
                    "This widget is not available yet — pick "
                    "another in Customize Home Screen.",
                    screen=_screen, action_label="Open ›"))
                continue
            try:
                data = builder(
                    game, gm, team, limit=limit,
                    rival_name=self._hub_widget_config.get(
                        "rival_name"),
                    pinned_names=self._hub_widget_config.get(
                        "pinned_names"))
            except TypeError:
                try:
                    data = builder(game, gm, team, limit=limit)
                except Exception:
                    _log.debug("suppressed extra panel %s", key,
                               exc_info=True)
                    data = None
            except Exception:
                _log.debug("suppressed extra panel %s", key,
                           exc_info=True)
                data = None
            if not isinstance(data, dict):
                panel._head.setText(head)
                panel._body.addWidget(self._hub_empty_state(
                    "🏒", "Nothing here yet",
                    "Nothing to show yet — Continue to play on "
                    "and this panel fills in.",
                    screen=_screen, action_label="Open ›"))
                continue
            panel._head.setText(
                str(data.get("title") or head).upper())
            self._style_panel_head(panel, key)
            rows = data.get("rows") or []
            if not rows:
                _icon, _head2, _act = self._HUB_EMPTY_META.get(
                    key, ("🏒", "Nothing here yet", "Open ›"))
                panel._body.addWidget(self._hub_empty_state(
                    _icon, _head2,
                    str(data.get("empty")
                        or "Nothing to show yet — Continue to "
                           "play on."),
                    screen=_screen, action_label=_act + " ›"))
            for row in rows[:limit]:
                if not isinstance(row, dict):
                    continue
                left = str(row.get("left") or "")
                right = str(row.get("right") or "")
                layout = self._hub_row(
                    left, right,
                    left_bold=bool(row.get("bold")))
                # Clickable names: player card / team page /
                # destination screen, like the rest of the hub.
                player = row.get("player")
                team_name = row.get("team")
                screen = row.get("screen")
                if player is not None or team_name or screen:
                    nm = layout.itemAt(0).widget()
                    nm.setCursor(Qt.PointingHandCursor)
                    if player is not None:
                        nm.setToolTip("Open %s" % left)
                        nm.mousePressEvent = left_click(
                            lambda p=player:
                            self._main.show_player(p))
                    elif team_name:
                        nm.setToolTip("Open %s" % team_name)
                        nm.mousePressEvent = left_click(
                            lambda t=team_name:
                            self._main.open_team(t))
                    else:
                        nm.mousePressEvent = left_click(
                            lambda s=screen:
                            self._main.show_screen(s))
                panel._body.addLayout(layout)
                sub = str(row.get("sub") or "").strip()
                if sub:
                    sub_lab = QLabel(sub)
                    sub_lab.setWordWrap(True)
                    sub_lab.setMinimumWidth(0)
                    style_text(
                        sub_lab, self._tok("faint"), 11, None,
                        extra="padding-left: 2px;"
                              " background: transparent;")
                    panel._body.addWidget(sub_lab)
            note = str(data.get("note") or "").strip()
            if note:
                note_lab = QLabel(note)
                note_lab.setWordWrap(True)
                note_lab.setMinimumWidth(0)
                style_text(note_lab, self._tok("faint"), 11, None,
                           extra="background: transparent;")
                panel._body.addWidget(note_lab)


    def _fill_next_panel(self, g, team_name, today=None):
        """The games ahead. The next one leads the page already, so it
        is the first line here and not a second billboard."""
        panel = self.panel_next
        self._clear_panel(panel)
        # Opening stretch fills the panel middle in preseason
        # (real fixtures, exhibitions labelled) instead of void.
        try:
            _game = getattr(self._main, "game", None)
            _league = getattr(_game, "league", None)
            _today = getattr(_game, "current_date", None)
            _fx = []
            for _g in (getattr(_league, "schedule", None) or []):
                if not self._sched_is_game(_g):
                    continue
                _gd = self._sched_date(_g)
                if _gd is None or (_today and _gd < _today):
                    continue
                _home, _away = self._sched_teams(_g)
                if team_name not in (_home, _away):
                    continue
                _fx.append((_gd, _home, _away,
                            self._entry_is_preseason(_g, _gd)))
            _fx.sort(key=lambda r: r[0])
            if (_fx and self._fixture_code == "NHL"
                    and _today and _today.month == 9 and _today.day < 22
                    and _fx[0][0] > _today):
                _camp = QLabel("Training camp until %s %d" % (
                    _fx[0][0].strftime("%b"), _fx[0][0].day))
                style_text(_camp, self._tok("muted"), 12, None,
                           extra="background: transparent;")
                panel._body.addWidget(_camp)
            if _fx:
                for _gd, _home, _away, _pre in _fx[:7]:
                    _opp = _away if _home == team_name else _home
                    panel._body.addLayout(self._hub_row(
                        "%s %s" % (
                            "vs" if _home == team_name else "at", _opp),
                        ("Pre · " if _pre else "")
                        + _gd.strftime("%b ") + str(_gd.day),
                        icon=team_disc_icon(_opp, _ROW_ICON)))
        except Exception:
            _log.debug("suppressed opening stretch", exc_info=True)
        panel._body.addStretch()

    def _fill_standings(self, div_rows, team_name, division, primary, wash):
        """Division standings mini-panel from canonical standings rows.

        div_rows are the canonical row dicts from _rich_team_rows
        (native_ui/screens/standings.py), already sorted by the canonical
        sorter: points desc, wins desc, name asc. PTS/W/L/OTL come from the
        engine's standings table (Points = 2*W + 1*OTL).
        """
        from managed_leagues import is_managed
        panel = self.panel_stand
        panel._head.setText(
            "%s %s" % (division.upper(), "TABLE" if is_managed(division)
                       else "DIVISION")
            if division else "DIVISION STANDINGS")
        self._style_panel_head(panel, "stand")
        self._clear_panel(panel)
        if not div_rows:
            panel.setMinimumHeight(0)
            self._compact_panel(panel, False)
            panel._body.addWidget(self._hub_empty_state(
                "🏒", "Standings haven't opened",
                "Continue to start the season — every club starts "
                "0-0-0 and the table sorts itself from game one.",
                screen="standings",
                action_label="Open standings ›"))
            panel._body.addStretch()
            return
        if all((r["w"] + r["l"] + r["otl"]) == 0 for r in div_rows):
            # Preseason all-zero: eight identical 0-0-0 rows are
            # noise.  Collapse to the club list + when it counts.
            panel.setMinimumHeight(0)
            self._compact_panel(panel, False)
            panel._head.setText(
                ("%s DIVISION \u2014 PRESEASON" % division.upper())
                if division else "DIVISION \u2014 PRESEASON")
            note = QLabel(
                "All %d clubs 0-0-0 \u00b7 preseason results "
                "don't count \u00b7 standings open Oct 8."
                % len(div_rows))
            style_text(note, self._tok("faint"), 11.5, None,
                       extra="background: transparent;")
            note.setWordWrap(True)
            panel._body.addWidget(note)
            # Full club rows (not chips alone): the panel now
            # stretches to hub height and chips left a void.
            for r in div_rows[:8]:
                tn = r["name"] or "?"
                me = (tn == team_name)
                row = self._hub_row(
                    "%s  %s%s" % (_team_abbr(tn), tn,
                                  "  ◀ you" if me else ""),
                    "0-0-0 · 0 PTS",
                    left_bold=me,
                    right_color=HUB_POP["gold"] if me else None)
                panel._body.addLayout(row)
            self._hub_panel_footer(
                panel,
                "🏒 Exhibitions don't count — first points land "
                "opening night. Tap for the full table ›",
                screen="standings")
            return
        panel.setMinimumHeight(182)
        self._compact_panel(panel, False)
        grid = QGridLayout()
        grid.setHorizontalSpacing(0)
        grid.setVerticalSpacing(1)
        grid.setContentsMargins(0, 0, 0, 0)
        # Abbreviation-only team column (full name in tooltip): the
        # "BOS  Boston Bruins" cell wrapped to two lines at hub
        # widths, inflating every row and cutting the 8th Atlantic
        # row off the panel bottom.  GP added with the freed width.
        headers = ["#", "", "TEAM", "GP", "W", "L", "OTL", "PTS"]
        for j, h in enumerate(headers):
            l = QLabel(h)
            l.setObjectName("hub-stand-cell")
            l.setWordWrap(False)
            l.setMinimumHeight(15)
            style_text(l, self._tok("faint"), 11, None, extra="letter-spacing: 1px; background: transparent;")
            l.setAlignment(Qt.AlignLeft if j == 2 else Qt.AlignRight)
            grid.addWidget(l, 0, j)
        for i, r in enumerate(div_rows[:8]):
            w = r["w"]
            lv = r["l"]
            o = r["otl"]
            pts = r["pts"]
            tn = r["name"] or "?"
            abbr = _team_abbr(tn)
            me = (tn == team_name)
            vals = [str(i + 1), "", abbr, str(w + lv + o),
                    str(w), str(lv), str(o), str(pts)]
            for j, v in enumerate(vals):
                lab = QLabel(v)
                lab.setObjectName("hub-stand-cell")
                lab.setWordWrap(False)
                lab.setMinimumWidth(0)
                # Minimum row height: without it the panels grid
                # squeezed 9 rows into the neighbouring panels'
                # height and rows overlapped (screenshot).
                lab.setMinimumHeight(15)
                if j == 1:
                    lab.setPixmap(team_disc_icon(tn, 20).pixmap(20, 20))
                if j in (1, 2):
                    lab.setToolTip(tn)
                st = f"font-size: 12px; color: {self._tok('text')}; padding: 1px 4px;" \
                     " background: transparent;"
                if me:
                    st = ("font-size: 12px; color: %s;"
                          " padding: 1px 4px; background: %s;"
                          " border-radius: 0px; font-weight: 700;"
                          % (HUB_POP["gold"] if j in (2, 7)
                             else self._tok("text_strong"),
                             _hub_rgba(HUB_POP["gold"], 0.16)))
                if j in (2, 7):
                    st += " font-weight: 800;"
                lab.setStyleSheet(st)
                lab.setAlignment((Qt.AlignLeft if j == 2 else Qt.AlignRight)
                                 | Qt.AlignVCenter)
                grid.addWidget(lab, i + 1, j)
        for _j in (0, 2, 3, 4, 5, 6, 7):
            grid.setColumnStretch(_j, 1)
        for _r in range(9):
            grid.setRowStretch(_r, 1)
        for _j, _w in enumerate((16, 30, 44, 30, 22, 22, 34, 36)):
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
                self._compact_panel(panel, False)
                panel._body.addWidget(self._hub_empty_state(
                    "🧢", "No skaters dressed",
                    "Call players up from the AHL (Club > AHL "
                    "Affiliate) and the leaders board has names "
                    "to chase.",
                    screen="ahl", action_label="Open AHL ›"))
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
                    _mode, _rows = preseason_leaders(team, count=6)
                except Exception:
                    _mode, _rows = "", []
                if _mode == "last_season" and _rows:
                    panel._head.setText("TEAM LEADERS · LAST SEASON")
                    self._compact_panel(panel, False)
                    note = QLabel("Last season's leaders — this "
                                  "season's board opens after game one.")
                    style_text(note, self._tok("faint"), 11, None,
                               extra="background: transparent;")
                    note.setWordWrap(True)
                    panel._body.addWidget(note)
                    for r in _rows:
                        panel._body.addLayout(self._hub_row(
                            "%s  %s" % (r["name"], r["pos"]),
                            "%s · %s GP" % (r["detail"], r["gp"]),
                            right_color=HUB_POP["gold"]))
                    self._hub_panel_footer(
                        panel,
                        "🏆 This season's race opens after game "
                        "one — set lines to pick your horses ›",
                        screen="lines")
                    return
                panel._head.setText("ONES TO WATCH")
                self._compact_panel(panel, False)
                note = QLabel("Best F, D and G plus a breakout "
                              "watch — leaders board opens after "
                              "game one.")
                style_text(note, self._tok("faint"), 11, None,
                           extra="background: transparent;")
                note.setWordWrap(True)
                panel._body.addWidget(note)
                everyone = list(getattr(team, "roster", None) or [])
                for p in self._ones_to_watch(everyone, _ovr, count=6):
                    age = getattr(p, "age", None)
                    panel._body.addLayout(self._hub_row(
                        "%s  %s" % (
                            getattr(p, "full_name", "?") or "?",
                            _pos(p)),
                        "%d OVR%s%s" % (
                            _ovr(p),
                            " · age %s" % age if age else "",
                            " · breakout"
                            if age and age <= 24 else ""),
                        right_color=HUB_POP["violet"]))
                self._hub_panel_footer(
                    panel,
                    "🏆 Leaders board opens after game one — "
                    "set lines to pick your horses ›",
                    screen="lines")
                return
            panel._head.setText("TEAM LEADERS")
            self._compact_panel(panel, False)
            cols = QHBoxLayout()
            # Tighter gaps: three sub-columns in one panel leave
            # the name column only ~50px at 1280px hub width.
            cols.setSpacing(6)
            for title, _hue, keyfn in [
                    ("POINTS", HUB_POP["gold"], lambda p: self._pstat(p, "goals") + self._pstat(p, "assists")),
                    ("GOALS", HUB_POP["coral"], lambda p: self._pstat(p, "goals")),
                    ("ASSISTS", HUB_POP["teal"], lambda p: self._pstat(p, "assists"))]:
                col = QVBoxLayout()
                col.setSpacing(
                    10 if self._roomy(950) else
                    6 if self._roomy(780) else 2)
                t = QLabel(sentence(title))
                style_text(t, self._tok("muted"), 12, 700, extra="background: transparent;")
                col.addWidget(t)
                _n = 6 + max(0, self._hub_size("panels", "lead") - 1)
                top3 = sorted(roster, key=keyfn, reverse=True)[:_n]
                if self._follows_app():
                    col.addLayout(self._leader_card(top3[0], keyfn(top3[0])))
                    top3 = top3[1:]
                for i, p in enumerate(top3, _n - len(top3)):
                    name = getattr(p, "full_name", "?") or "?"
                    # No p.position attr; primary_position is the enum.
                    try:
                        from native_ui.utils import _clean_position
                        pos = _clean_position(
                            getattr(p, "primary_position", ""))
                    except Exception:
                        pos = ""
                    val = keyfn(p)
                    row = QHBoxLayout()
                    row.setSpacing(4)
                    rk = QLabel(str(i + 1))
                    rk.setWordWrap(False)
                    rk.setSizePolicy(QSizePolicy.Fixed,
                                     QSizePolicy.Preferred)
                    style_text(rk, self._tok("faint"), 11, None, extra="background: transparent;")
                    # Name elides inside its third of the panel;
                    # rank/value keep their full width, no wrap
                    # (same squeeze that spilled '41 GP' in the
                    # last-season leaders rows).  No separate pos
                    # label: at one hub column wide (~385px at
                    # 1600) each third is ~118px and rank+pos+value
                    # left the name ~44px -- "Felix S..." -- so pos
                    # rides in the tooltip and the name shortens to
                    # initial+surname, which fits whole.
                    from native_ui.utils import hub_short_name
                    nm = _HubElideLabel(hub_short_name(name, 9),
                                        elide=Qt.ElideRight)
                    nm.setToolTip("%s · %s" % (name, pos) if pos
                                  else name)
                    style_text(nm, self._tok("text"), 12.5, None, extra="background: transparent;")
                    vl = QLabel(str(val))
                    vl.setWordWrap(False)
                    vl.setSizePolicy(QSizePolicy.Fixed,
                                     QSizePolicy.Preferred)
                    style_text(vl, self._tok("text_strong"), 13, 800, extra="background: transparent;")
                    row.addWidget(rk)
                    row.addWidget(nm, 1)
                    row.addWidget(vl)
                    col.addLayout(row)
                col.addStretch()
                cols.addLayout(col, 1)
            panel._body.addLayout(cols)
        except Exception as e:
            print("[hub] leaders failed: %s" % e)

    def _leader_card(self, player, value):
        """The man in front: his face, the number, his name."""
        from native_ui.screens.base import avatar_icon
        from native_ui.team_colors import colors
        from native_ui.utils import hub_short_name
        name = getattr(player, "full_name", "?") or "?"
        tint = colors(getattr(self._user_team(), "team_name", "") or "")
        box = QVBoxLayout()
        box.setContentsMargins(0, 2, 0, 6)
        box.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(8)
        face = QLabel()
        face.setPixmap(avatar_icon(player, tint, 44).pixmap(44, 44))
        face.setFixedSize(44, 44)
        face.setStyleSheet("background: transparent;")
        top.addWidget(face)
        number = QLabel(str(value))
        style_text(number, self._tok("text_strong"), 22, 900,
                   extra="background: transparent;")
        number.setFixedHeight(30)
        top.addWidget(number, 0, Qt.AlignVCenter)
        top.addStretch()
        box.addLayout(top)
        who = _HubElideLabel(hub_short_name(name, 9), elide=Qt.ElideRight)
        who.setToolTip(name)
        style_text(who, self._tok("text_strong"), 13, 700,
                   extra="background: transparent;")
        box.addWidget(who)
        return box

    def _fill_form(self, team, gm=None, team_name=""):
        panel = self.panel_form
        self._clear_panel(panel)
        try:
            gm = gm or getattr(self._main, "game", None)
            recent = self._team_recent_results(gm, team, 82)
            self._has_form = bool(recent)
            if recent:
                streak_l = QLabel("Streak   " + self._streak_str(recent))
                style_text(streak_l, self._tok("muted"), 12, None, extra="letter-spacing: 2px; background: transparent;")
                panel._body.addWidget(streak_l)
            if not recent:
                # Pre-season: form does not exist yet -- show the
                # opening stretch (first fixtures) compactly instead
                # of a dead "no games yet" box.
                panel._head.setText("OPENING STRETCH")
                self._compact_panel(panel, False)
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
                                         else "at", _team_abbr(opp),
                                         self._entry_is_preseason(
                                             g, gd)))
                    except Exception:
                        continue
                fixtures.sort(key=lambda r: (r[0] is None, r[0]))
                if not fixtures:
                    panel._body.addWidget(self._hub_empty_state(
                        "📅", "Opening stretch is blank",
                        "No games yet — Continue to play your "
                        "first and form starts tracking here.",
                        screen="schedule",
                        action_label="Open schedule ›"))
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
                    style_text(camp, HUB_POP["orange"], 11.5, 700,
                               extra="background: transparent;")
                    camp.setWordWrap(True)
                    panel._body.addWidget(camp)
                for _gd, ds, where, opp, is_pre in fixtures[:5]:
                    panel._body.addLayout(self._hub_row(
                        ds, "%s %s%s" % (
                            where, opp,
                            " \u00b7 PRE" if is_pre else "")))
                return
            panel._head.setText("RECENT FORM")
            self._compact_panel(panel, False)
            row = QHBoxLayout()
            row.setSpacing(6)
            for r in recent[-10:]:
                s = str(r).upper()
                if s.startswith("W"):
                    res, bg = "W", TOKENS["good"]
                elif s.startswith("L"):
                    res, bg = "L", TOKENS["danger"]
                else:
                    res, bg = "OT", TOKENS["warn2"]
                cell = QLabel(res)
                cell.setAlignment(Qt.AlignCenter)
                cell.setStyleSheet(
                    "font-size: 13px; font-weight: 800; color: #ffffff;"
                    " background: %s; border-radius: 4px; padding: 6px 2px;" % bg)
                cell.setMinimumWidth(0)
                cell.setFixedHeight(28)
                row.addWidget(cell, 1)
            panel._body.addLayout(row)
            from native_ui.screens.team import results_for_team
            for res, mine, theirs, opp, where in reversed(results_for_team(
                    gm, getattr(team, "team_name", ""),
                    regular_only=False)[-5:]):
                panel._body.addLayout(self._hub_row(
                    "%s %s" % ("vs" if where == "vs" else "at", opp),
                    "%s %d-%d" % ("OT" if res == "OTL" else res, mine,
                                  theirs),
                    right_color=semantic("good") if res == "W" else
                    semantic("bad") if res == "L" else TOKENS["warn2"],
                    icon=team_disc_icon(opp, _ROW_ICON)))
            panel._body.addStretch()
        except Exception as e:
            print("[hub] form failed: %s" % e)

    # ---------- Batch D panels (HTML hub parity) ----------
    # key -> (icon, headline, next-action label) for opt-in widgets
    # with no rows yet: designed empty state, never a grey line in a
    # blank navy box (polish lane 3). Body copy stays the builder's
    # honest ``empty`` text; destination is the widget's own screen.
    _HUB_EMPTY_META = {
        "cap_expiring": ("💰", "Books are clean", "Open contracts"),
        "trade_watch": ("🔁", "Phones are quiet", "Open trades"),
        "draft_picks": ("🎯", "No picks on the board", "Open draft"),
        "key_dates": ("📅", "Calendar is clear", "Open calendar"),
        "goalie_tandem": ("🥅", "No goalies dressed", "Open stats"),
        "special_teams": ("⚡", "Units untested", "Open stats"),
        "injury_timeline": ("🩹", "Training room is empty",
                            "Open morale"),
        "line_performance": ("🏒", "Lines haven't skated yet",
                             "Set your lines"),
        "morale_chemistry": ("🧢", "Room is unread", "Open morale"),
        "league_leaders": ("🏆", "Scoring race hasn't opened",
                           "Open leaders"),
        "playoff_race": ("🎟️", "Race opens opening night",
                         "Open standings"),
        "around_league": ("📰", "No scores around the league yet",
                          "Open schedule"),
        "rival_watch": ("⚔️", "No rival circled", "Open standings"),
        "pinned_players": ("📌", "Nobody pinned yet", "Open roster"),
        "prospect_watch": ("🌱", "Pipeline is quiet",
                           "Open development"),
        "milestone_watch": ("🎖️", "No round numbers in reach",
                            "Open history"),
        "trophy_case": ("🏆", "Case is waiting for silverware",
                        "Open history"),
        "headlines": ("🗞️", "Wire is warming up", "Open news"),
    }

    def _hub_empty_state(self, icon, title, body, screen=None,
                         action_label=None):
        """Designed empty state for a hub panel (icon/headline/body/
        next action), replacing lone faint labels in blank boxes."""
        actions = ()
        if screen:
            actions = ((action_label or "Open ›",
                        lambda s=screen: self._main.show_screen(s)),)
        card = designed_empty_state(icon, title, body, actions,
                                    compact=True)
        card.setProperty("hub_empty_state", True)
        card.setSizePolicy(QSizePolicy.Expanding,
                           QSizePolicy.Expanding)
        return card

    def _hub_panel_footer(self, panel, text, screen=None):
        """Next-action footer pinned to a short panel's bottom, so a
        preseason panel reads as designed instead of half-blank."""
        panel._body.addStretch()
        foot = QLabel(text)
        foot.setWordWrap(True)
        foot.setMinimumWidth(0)
        foot.setProperty("hub_panel_footer", True)
        style_text(foot, HUB_POP["gold"], 11.5, 700,
                   extra="background: transparent;"
                         " border-top: 1px solid"
                         " rgba(232,179,75,0.35);"
                         " padding-top: 6px;")
        if screen:
            foot.setCursor(Qt.PointingHandCursor)
            foot.mousePressEvent = left_click(
                lambda s=screen: self._main.show_screen(s))
        panel._body.addWidget(foot)

    def _hub_action_row(self, panel, label, right, screen):
        """Clickable next-step row filling a short panel honestly."""
        row = self._hub_row(label, right)
        nm = row.itemAt(0).widget()
        nm.setCursor(Qt.PointingHandCursor)
        nm.mousePressEvent = left_click(
            lambda s=screen: self._main.show_screen(s))
        panel._body.addLayout(row)

    def _hub_empty_label(self, text):
        e = QLabel(text)
        e.setWordWrap(True)
        e.setMinimumWidth(0)
        style_text(e, self._tok("faint"), 12, None, extra="padding: 3px 0; background: transparent;")
        return e

    def _hub_row(self, left_text, right_text, left_bold=False,
                 right_color=None, right_max=190, icon=None):
        """One-line name | stat row for every hub panel (leaders,
        ones-to-watch, opening stretch, injuries/morale,
        prospects, milestones, inbox).  Left elides, right is
        fixed at its full text width and never wraps: a squeezed
        stat label is what spilled '41 GP' onto a second line in
        the Team Leaders panel."""
        row = QHBoxLayout()
        row.setSpacing(6)
        nm = _HubElideLabel(left_text, elide=Qt.ElideRight if icon
                            is not None else Qt.ElideMiddle)
        nm.setToolTip(left_text)
        nm.setStyleSheet(
            f"font-size: 12.5px; %s color: {HubPage._tok(self, 'text')}; background: transparent;"
            % ("font-weight: 700;" if left_bold else ""))
        vl = _HubElideLabel(right_text, elide=Qt.ElideRight)
        style_text(vl, right_color or "muted", 12,
                   700 if right_color else None,
                   extra="background: transparent;")
        vl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        # Full stat width guaranteed (longest leaders line,
        # '18 W · 0.907 SV% · 41 GP', measures ~165-175px in the
        # bold 12px stylesheet font -- the old 175px cap clipped
        # it on wider fonts); the 190px cap only bites freak-long
        # right sides (injury descriptions) so they elide instead
        # of crushing the name to nothing.  Polish first: an
        # unpolished label's sizeHint ignores the stylesheet font
        # and under-measures, eliding values that would have fit.
        # Fixed width from real text metrics (hub-themes lane):
        # QSizePolicy.Ignored (from _HubElideLabel) let the layout
        # crush the stat side despite minimum width.  Polish
        # first so metrics use the stylesheet font (v93 lane);
        # 190px cap only bites freak-long right sides.
        vl.ensurePolished()
        _cap = min(vl.fontMetrics().horizontalAdvance(
            right_text) + 6, right_max)
        vl.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        vl.setFixedWidth(max(_cap, 24))
        if icon is not None:
            pic = QLabel()
            pic.setPixmap(icon.pixmap(_ROW_ICON, _ROW_ICON))
            pic.setFixedSize(_ROW_ICON, _ROW_ICON)
            pic.setStyleSheet("background: transparent;")
            row.addWidget(pic)
            nm._face = pic
        row.addWidget(nm, 1)
        row.addWidget(vl)
        return row

    def _face(self, player):
        """The player's portrait, ringed in the club's colour."""
        from native_ui.screens.base import avatar_icon
        from native_ui.team_colors import colors
        return avatar_icon(player, colors(getattr(
            self._user_team(), "team_name", "") or ""), _ROW_ICON)

    def _user_team(self):
        game = getattr(self._main, "game", None)
        return getattr(game, "user_team", None)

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
                    bits = [b for b in (desc if desc.lower()
                                        not in ("", "none") else "",
                                        tag) if b]
                    if games > 0:
                        bits.append("%d game%s out" % (
                            games, "s" if games != 1 else ""))
                    injured.append((name, " \u00b7 ".join(bits)))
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
                self._compact_panel(panel, False)
                panel._body.addWidget(self._hub_empty_label(
                    "\u2713 Full roster available \u2014 no injuries."))
                if avg is not None:
                    panel._body.addLayout(self._hub_row(
                        "Morale", "%.0f \u00b7 %s \u00b7 no concerns"
                        % (avg, self._morale_label(avg))))
                self._hub_panel_footer(
                    panel,
                    "🩹 Clean bill of health — tap for the room ›",
                    screen="morale")
                return
            self._compact_panel(panel, False)
            if injured:
                for name, desc in injured[:4]:
                    who = next((p for p in (team.roster or []) if getattr(
                        p, "full_name", None) == name), None)
                    panel._body.addLayout(self._hub_row(
                        name, desc, right_max=110,
                        icon=self._face(who) if who else None))
                if len(injured) > 4:
                    panel._body.addWidget(self._hub_empty_label(
                        "+%d more injured" % (len(injured) - 4)))
            else:
                panel._body.addWidget(self._hub_empty_label(
                    "\u2713 No injuries \u2014 full roster available."))
            if avg is not None:
                panel._body.addLayout(self._hub_row(
                    "Morale avg", "%.1f \u00b7 %s"
                    % (avg, self._morale_label(avg))))
                for b in ("Superb", "Good", "Okay", "Poor",
                          "Abysmal"):
                    if bands.get(b):
                        panel._body.addLayout(self._hub_row(
                            b, "%d players" % bands[b]))
        except Exception as e:
            print("[hub] availability panel failed: %s" % e)

    @staticmethod
    def _morale_label(m):
        from manager_career import morale_label
        return morale_label(int(m))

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
            pool = (list(getattr(team, "prospects", None) or [])
                    + list(getattr(team, "ahl_roster", None) or []))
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
                # Designed empty state instead of vanishing: a panel
                # the GM switched on must not silently disappear.
                panel._hub_auto_hidden = False
                panel._body.addWidget(self._hub_empty_state(
                    "🌱", "Pipeline is quiet",
                    "No prospects tracked yet — draft, sign or "
                    "call up a kid and he lands here.",
                    screen="development",
                    action_label="Open development ›"))
                return
            panel._hub_auto_hidden = False
            scored = self._select_prospects(scored, count=5)
            try:
                from attribute_composites import talent_tier_for_player as _ttfp
            except Exception:
                _ttfp = None
            for _, _, p in scored:
                name = getattr(p, "full_name", "?") or "?"
                # primary_position is the PlayerPosition enum: raw
                # str() leaks "PlayerPosition.GOALIE" (hub cycle 1).
                # Same clean-abbr helper the leaders panel uses.
                try:
                    from native_ui.utils import _clean_position
                    pos = _clean_position(
                        getattr(p, "primary_position", ""))
                except Exception:
                    pos = "?"
                age = getattr(p, "age", 0) or 0
                pot = getattr(p, "potential_grade", "?") or "?"
                left = "%s  %s \u00b7 %s" % (name, pos, age)
                right = pot
                if _ttfp:
                    try:
                        tier = _ttfp(p)
                        if tier:
                            right = "%s \u00b7 %s" % (pot, tier)
                    except Exception:
                        _log.debug("suppressed in _fill_prospects", exc_info=True)
                panel._body.addLayout(self._hub_row(
                    left, right, right_color=self._tok("muted"),
                    icon=self._face(p)))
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
                            hits.append((m - pts, name,
                                         "%d PTS from %d"
                                         % (m - pts, m), p))
                    cg = int(getattr(p, "career_games", 0) or 0)
                    for m in (500, 1000, 1500):
                        if cg < m <= cg + 10:
                            hits.append((m - cg, name,
                                         "%d GP from %d career"
                                         % (m - cg, m), p))
                except Exception:
                    continue
            hits.sort(key=lambda h: h[0])
            entries = [e for e in
                       (getattr(team, "iconic_games", None) or [])
                       if isinstance(e, dict)]
            entries.sort(key=lambda e: (not bool(e.get("starred")),
                                        str(e.get("date", ""))))
            if not hits and not entries:
                panel._hub_auto_hidden = False
                panel._body.addWidget(self._hub_empty_state(
                    "🎖️", "History starts now",
                    "No milestones in reach and no iconic games "
                    "banked yet — round numbers and famous "
                    "nights land here as the season rolls.",
                    screen="history",
                    action_label="Open history ›"))
                return
            panel._hub_auto_hidden = False
            self._compact_panel(panel, False)
            for _, name, text, p in hits[:3]:
                panel._body.addLayout(
                    self._hub_row(name, text, icon=self._face(p),
                                  right_color=HUB_POP["gold"]))
            for e in entries[:3]:
                star = "\u2b50 " if e.get("starred") else ""
                head = star + str(e.get("headline",
                                        "Unforgettable night") or "")
                sub = str(e.get("date", "") or "")
                if e.get("score"):
                    sub = (sub + " \u00b7 "
                           + str(e["score"])).strip(" \u00b7")
                panel._body.addLayout(self._hub_row(head, sub))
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
            for b in ext[:3]:
                panel._body.addLayout(self._hub_row(
                    "\u26d4 " + str(b.get("title")
                                   or "Needs attention").strip(),
                    "BLOCKER", left_bold=True,
                    right_color=HUB_POP["red"]))
            if not msgs:
                if not ext:
                    panel._body.addWidget(self._hub_empty_state(
                        "✉️", "Inbox is quiet",
                        "Continue and mail lands here — offers, "
                        "reports and pressers, badged by urgency.",
                        screen="inbox",
                        action_label="Open inbox ›"))
                else:
                    _head = QLabel("While camp rolls")
                    style_text(_head, self._tok("faint"), 11, 800,
                               extra="letter-spacing: 1px;"
                                     " background: transparent;"
                                     " padding-top: 6px;")
                    panel._body.addWidget(_head)
                    self._hub_action_row(panel, "Set your lines",
                                         "Lines ›", "lines")
                    self._hub_action_row(
                        panel, "Check the schedule",
                        "Schedule ›", "schedule")
                    self._hub_action_row(panel, "Review the roster",
                                         "Roster ›", "roster")
                    self._hub_panel_footer(
                        panel,
                        "⛔ Clear the blockers above and the "
                        "season can start ›",
                        screen="inbox")
                return
            # Count ALL unread, not just the 5 shown; EmailMessage's
            # field is is_read (msg.read defaulted True -> never bold,
            # panel unread always 0).
            unread = sum(1 for m in msgs if not _msg_is_read(m))
            most = 8 if (self._hub_size("panels", "inbox") > 1
                         and not self._spare_panels()) else 5
            for m in msgs[:most]:
                try:
                    subject = getattr(m, "subject", "") or ""
                    sender = getattr(m, "sender", "") or ""
                    is_read = _msg_is_read(m)
                    if isinstance(m, dict):
                        subject = m.get("subject", "")
                        sender = m.get("sender", "")
                    prefix = ""
                    # Messages may be dicts or objects; check both.
                    requires_response = (
                        m.get("requires_response", False) if isinstance(m, dict)
                        else getattr(m, "requires_response", False)
                    )
                    is_urgent = (
                        m.get("is_urgent", False) if isinstance(m, dict)
                        else getattr(m, "is_urgent", False)
                    )
                    if requires_response:
                        prefix += "\u25cf "
                    if is_urgent:
                        prefix += "\u25d0 "
                    # Mail opens with a pictogram; a list of them is noise.
                    left = prefix + re.sub(r"^[^\w\s(\"'$]+\s+", "", subject)
                    # Headline on its own line, or the sender's name
                    # leaves it no room ("OT thri…lo Sabres").
                    line = _HubElideLabel(left, elide=Qt.ElideRight)
                    style_text(line, self._tok("text"), 12.5,
                               None if is_read else 700,
                               extra="background: transparent;")
                    by = QLabel(str(sender))
                    style_text(by, self._tok("faint"), 11, None,
                               extra="background: transparent;")
                    by.setMinimumHeight(17)
                    panel._body.addWidget(line)
                    panel._body.addWidget(by)
                except Exception:
                    continue
            if unread:
                panel._body.addWidget(
                    self._hub_empty_label("%d unread" % unread))
            panel._body.addStretch()
            if len(ext) + len(msgs) < 5:
                _head = QLabel("While camp rolls")
                style_text(_head, self._tok("faint"), 11, 800,
                           extra="letter-spacing: 1px;"
                                 " background: transparent;"
                                 " padding-top: 6px;")
                panel._body.addWidget(_head)
                self._hub_action_row(panel, "Set your lines",
                                     "Lines ›", "lines")
                self._hub_action_row(panel, "Check the schedule",
                                     "Schedule ›", "schedule")
                self._hub_action_row(panel, "Review the roster",
                                     "Roster ›", "roster")
                self._hub_panel_footer(
                    panel,
                    "✉️ Offers, reports and pressers land here "
                    "as days pass ›",
                    screen="inbox")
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
                        # result (_sched_played), so an unplayed past game
                        # shows no fake FINAL.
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
            items = ["Welcome to the league"]
        self.ticker.setText("   \u2022   ".join(items).upper())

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
        # First-career welcome overlay (lane 8): session deferral
        # only; persisted seen-state lives in QSettings, never in
        # the save/MP state. See native_ui/onboarding_overlay.py.
        self._onboarding_overlay = None
        self._onboarding_deferred = False
        self._nav_pos = 0
        self._nav_suppress = False

        # Top bar
        self.topbar = TopBar(self)
        self.addToolBar(Qt.TopToolBarArea, self._wrap_topbar())

        # Menu-bar directory: every registered screen reachable by click
        self._setup_menu_nav()

        # The sidebar takes the top bar's buttons in.
        self.sidebar = SideBar(self, self.topbar)
        self.topbar.attach(self.sidebar)
        self.sidebar.holder = self._wrap_bar(self.sidebar)
        self.place_menu()

        # Central stacked widget for screens
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)

        # Hub page
        self.hub = HubPage(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.hub)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.installEventFilter(self.hub)
        self.hub._scroll = scroll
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

        # Apply theme at the user's interface scale (a11y lane 4:
        # theme_qss existed but the unscaled sheet was always used).
        self._ui_scale = 1.0
        try:
            from native_ui.screens.settings import get_ui_scale
            self._ui_scale = get_ui_scale()
        except Exception as e:
            print(f"[native] ui scale read failed: {e}")
        with skin.app_look():
            self.setStyleSheet(theme_qss(self._ui_scale))

        # Keyboard shortcuts (Space, Ctrl+S, Esc, ?, 1-9)
        self._setup_keyboard_shortcuts()
        try:  # Lane C: name actions + modal clamp, app-level
            from PySide6.QtWidgets import QApplication as _QA
            from native_ui.widgets.name_actions import NameActionFilter
            self._name_filter = NameActionFilter(self, self)
            _QA.instance().installEventFilter(self._name_filter)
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
        if getattr(self, "_continue_worker_in_flight", False):
            # Saving (or leaving) halfway through a day would lose it.
            event.ignore()
            self._notify_info("Simulation in progress",
                              "The day is still being played. Close the game "
                              "once it finishes.")
            return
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
                fname = sm.career_file_name(
                    "Continue_" + team.team_name.replace(" ", "_"))
                # Always save. Trades, signings, lines and most other
                # screens never raised the old "changed" flag, so closing
                # with X could throw them away.
                if sm.save_game(fname):
                    print(f"[native] Continue save written: {fname}")
                else:
                    _close_save_err = (
                        getattr(sm, "_last_save_error", "")
                        or "the Continue save could not be written")
                    print("[native] Continue save on close FAILED: "
                          + _close_save_err)
                    _log.error("Continue save on close failed: %s",
                               _close_save_err)
                    if not _modal.automation_bypass() and \
                            not _modal.confirm(
                                self, "Save failed",
                                "Your career could not be saved "
                                "before closing:\n"
                                + _close_save_err
                                + "\n\nClose anyway and lose "
                                "progress since your last save?"):
                        event.ignore()
                        return
        except Exception as e:
            _log.exception("Continue save on close failed")
            print(f"[native] Continue save on close failed: {e}")
            if not _modal.automation_bypass():
                from native_ui.user_errors import log_and_friendly
                if not _modal.confirm(
                        self, "Save failed",
                        log_and_friendly(
                            e, "Your career could not be saved "
                            "before closing", "main/close-save")
                        + "\n\nClose anyway and lose progress "
                        "since your last save?"):
                    event.ignore()
                    return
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
        from native_ui.screens.ahl import AHLScreen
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
                "launcher": ("native_ui.screens.launcher", "LauncherScreen"),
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
                "ahl": ("native_ui.screens.ahl", "AHLScreen"),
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
        "launcher": "UPDATES & COMMUNITY",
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

    def _page_title(self, name):
        if name == "hub":
            return getattr(self._user_team(), "team_name", "") or "Home"
        title = self._breadcrumb_for(name)[1]
        if name == "looks":
            return "Themes"
        if name.startswith("systems_"):     # "Systems rivalry"
            title = name[len("systems_"):]
        return sentence(title)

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
        # Crash-capture breadcrumb: screen name only, never context
        # objects (player/team data stays out of crash reports).
        try:
            from crash_report import record_action, set_state_metadata
            record_action(f"screen:{name}")
            game = getattr(self, "game", None)
            set_state_metadata({
                "screen": name,
                "career_date": str(getattr(game, "current_date", "")),
                "user_team": getattr(
                    getattr(game, "user_team", None), "team_name", ""),
            })
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Records is a redirect to Stats/Records tab. Pushing "records"
        # then redirecting to "stats" trapped Back: back landed on the
        # records entry, which re-redirected to stats (looked dead).
        # Route straight to stats with a records context; one entry.
        if name == "records":
            self.show_screen("stats", _context=("records", None))
            self._focus_records_tab()
            return
        # Twin-screen merge (P7): Team Analytics is the Team tab of
        # the one Analytics screen now. Same one-history-entry
        # discipline as Records above -- Back must not land on a
        # redirector.
        if name == "team_analytics":
            self.show_screen("analytics",
                             _context=("team_analytics", None))
            self._focus_team_analytics_tab()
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
        skin.enter(name, name == "hub" and getattr(
            self, "hub", None) is not None
            and not self.hub._is_default_theme())
        if name != "hub":
            # The welcome card belongs to the hub only; keyboard
            # nav must never carry it over another screen.
            self._hide_onboarding_overlay()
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
                with skin.app_look():
                    self.topbar.set_page(name, self._page_title(name))
                    self.sidebar.go_to(self._section_for_screen(name), name)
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
                self._dress(self._screens[name], name)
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
                if name == "hub":
                    self._schedule_onboarding_overlay()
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
                    self._dress(scroll, name, built=True)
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

    def _focus_team_analytics_tab(self):
        scroll = self._screens.get("analytics")
        inner = scroll.widget() if scroll is not None \
            and hasattr(scroll, "widget") else None
        show = getattr(inner, "show_team_page", None)
        if callable(show):
            show()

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

    def _dress(self, page, name, built=False):
        """Put a page in the look it should wear, if it isn't already."""
        wears = skin.signature()
        if getattr(page, "_wears", None) == wears:
            return
        own = skin.page_look(name) is not None or (
            name == "hub" and not self.hub._is_default_theme())
        if own or skin.house_sheet(page):
            page.setStyleSheet(theme_qss(self._ui_scale) if own else "")
        if not built:
            skin.redraw(page, itself=False)
            if name == "hub":
                self.hub._restyle_hub_widgets()
        page._wears = wears

    def apply_look(self):
        """A look was chosen: redraw the app and the page on screen.
        Other pages change when they are next opened."""
        self.place_menu()
        with skin.app_look():
            self.setStyleSheet(theme_qss(self._ui_scale))
            skin.redraw(self.topbar)
            skin.redraw(self.sidebar)
            self.topbar._dress_header()
        page = self.stack.currentWidget()
        name = self._current_screen
        if page is not None and name in self._screens:
            self._dress(page, name)
            inner = page.widget() if hasattr(page, "widget") else page
            if hasattr(inner, "refresh"):
                inner.refresh()
                self._post_refresh(inner)

    def apply_ui_scale(self, scale):
        """Live-apply interface scale (Settings > Interface)."""
        try:
            self._ui_scale = max(0.8, min(2.0, float(scale)))
        except (TypeError, ValueError):
            self._ui_scale = 1.0
        with skin.app_look():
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
        return self._wrap_bar(self.topbar)

    @staticmethod
    def _wrap_bar(widget):
        from PySide6.QtWidgets import QToolBar
        tb = QToolBar()
        tb.setMovable(False)
        tb.setContextMenuPolicy(Qt.PreventContextMenu)
        tb.addWidget(widget)
        tb.setStyleSheet("QToolBar { border: none; padding: 0; margin: 0; }")
        return tb

    def place_menu(self):
        """The menu where the app's look wants it: left, right or top."""
        place = skin.app()["menu"]
        if place == getattr(self, "_menu_place", None):
            return
        self._menu_place = place
        bar = self.sidebar.holder
        shown = bar.isVisibleTo(self)
        self.removeToolBar(bar)
        self.sidebar.set_place(place)
        if place == "top":
            self.addToolBarBreak(Qt.TopToolBarArea)
            self.addToolBar(Qt.TopToolBarArea, bar)
        else:
            self.addToolBar(Qt.RightToolBarArea if place == "right"
                            else Qt.LeftToolBarArea, bar)
        self.sidebar.fit(self.width())
        bar.setVisible(shown)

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

    # -- first-career welcome overlay (lane 8) --
    def _schedule_onboarding_overlay(self):
        """Defer one event-loop turn so the approved hub paints its
        first frame uncovered; the card then fades over a live hub,
        never over the main menu and never instead of the hub."""
        QTimer.singleShot(0, self._maybe_show_onboarding_overlay)

    def _maybe_show_onboarding_overlay(self):
        if getattr(self, "_current_screen", None) != "hub":
            return
        try:
            from native_ui.onboarding_overlay import should_show_overlay
            show, _reason = should_show_overlay(
                self.game,
                session_deferred=getattr(
                    self, "_onboarding_deferred", False))
        except Exception:
            _log.debug("suppressed onboarding check", exc_info=True)
            return
        if show:
            self.show_onboarding_overlay()

    def show_onboarding_overlay(self, force=False):
        """Show the welcome card over the hub. force=True is the
        Getting Started replay path (ignores seen/veteran gates,
        still hub-only so it cannot cover the approved menu)."""
        if getattr(self, "_current_screen", None) != "hub":
            # force routes via the hub -- but only with a career:
            # pre-career "hub" resolves to the main menu, and
            # retrying from there would loop forever.
            if force and self._user_team():
                self.show_screen("hub")
                QTimer.singleShot(
                    0, lambda: self.show_onboarding_overlay(force=True))
            return None
        overlay = getattr(self, "_onboarding_overlay", None)
        if overlay is None:
            from native_ui.onboarding_overlay import OnboardingOverlay
            overlay = OnboardingOverlay(self.stack)
            overlay.dismissed.connect(self._onboarding_dismissed)
            overlay.deferred.connect(self._onboarding_defer)
            overlay.open_guide.connect(self._onboarding_open_guide)
            self._onboarding_overlay = overlay
        team = self._user_team()
        overlay.set_team_name(
            getattr(team, "team_name", "") if team else "")
        overlay.show()
        overlay.raise_()
        return overlay

    def _hide_onboarding_overlay(self):
        overlay = getattr(self, "_onboarding_overlay", None)
        if overlay is not None:
            if overlay.isVisible():
                # Or Qt hands the keys to the first button on the hub, and
                # Space opens the inbox instead of playing the day.
                self.setFocus()
            overlay.hide()

    def _onboarding_dismissed(self):
        try:
            from native_ui.onboarding_overlay import mark_overlay_seen
            mark_overlay_seen()
        except Exception:
            _log.debug("suppressed onboarding seen", exc_info=True)
        self._hide_onboarding_overlay()

    def _onboarding_defer(self):
        # Session only: no persisted write, so the next launch
        # greets once more; navigating within this session does not.
        self._onboarding_deferred = True
        self._hide_onboarding_overlay()

    def _onboarding_open_guide(self):
        self._onboarding_dismissed()
        self.show_screen("onboarding")

    def save_game(self):
        """Ctrl+S / topbar save. Returns True only on a real write;
        failure is warned with the engine's reason, never a silent
        print in a windowed build."""
        from native_ui.user_errors import (clean_engine_message,
                                           log_and_friendly)
        sm = getattr(getattr(self, "game", None), "save_manager", None)
        if sm is None:
            _modal.warning(self, "Save",
                           "Save system unavailable — no career "
                           "is loaded yet.")
            return False
        try:
            if sm.save_game():
                return True
            _modal.warning(
                self, "Save failed",
                clean_engine_message(
                    getattr(sm, "_last_save_error", ""),
                    "Save failed") or
                "Save failed — your previous save was not "
                "overwritten. Check disk space and that the saves "
                "folder isn't read-only, then try again.")
            return False
        except Exception as e:
            _modal.warning(self, "Save failed", log_and_friendly(
                e, "Save failed", "main/save"))
            return False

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

    def on_continue(self, watch=True):
        """Direct Python call -- no HTTP round-trip.

        ``watch=False`` plays your own game without offering to show it.
        The day simulation runs in a worker thread via run_threaded so the
        UI stays responsive (progress dialog with cancel). _ui_notify calls
        from the worker are marshaled to the UI thread automatically.
        """
        if not self.game or getattr(
                getattr(self.game, "game_manager", None) or self.game,
                "state_busy", False):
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
                _log.debug("suppressed exception", exc_info=True)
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
            if watch and self._watch_todays_game():
                return
            # Fallback save before the sim (standard pattern). NOTE: a single
            # day is not a heavy sim, so the ask_heavy_sim confirmation gate
            # is deliberately NOT applied here -- gating every Continue
            # click would contradict mainline UX and no-op under automation.
            try:
                from native_ui.dialogs.sim_progress import (
                    run_threaded, create_daily_fallback_save)
            except Exception as e:
                print(f"[native] sim progress import failed: {e}")
                # Fall back to synchronous sim if the dialog is unavailable.
                if hasattr(self.game, "simulate_day"):
                    self.game.simulate_day()
                self._refresh_after_continue()
                return

            # Worker completion channel (mirrors season_flow FIX-D1): the
            # worker always reports done in a finally, even when _on_done
            # never fires because the user X-closed the progress dialog.
            _continue_done = [False]

            def _do_sim(cancel_event, progress):
                # Runs OFF the UI thread. Must not touch widgets.
                try:
                    create_daily_fallback_save(self.game)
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
                    from native_ui.user_errors import log_and_friendly
                    _modal.warning(
                        self, "Continue failed",
                        log_and_friendly(
                            error, "The day could not be simulated",
                            "main/continue")
                        + "\n\nYour career is still on the date "
                        "shown; nothing was advanced.")
                    self._pending_daily_results = False
                else:
                    self._refresh_after_continue()

            # For a single day the sim is usually fast; run_threaded handles
            # both fast and slow cases with a responsive progress dialog.
            self._continue_worker_in_flight = True
            try:
                _continue_dlg = run_threaded(
                    self, "Simulating day...", _do_sim,
                    on_done=_on_done, status="Simulating day...",
                    cancelable=False)    # a day is played whole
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
        self.invalidate_name_index()
        self.topbar.refresh_context()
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

    def _watch_todays_game(self):
        """Game day, and the GM would rather see it: open it on the Watch
        screen, which plays and records it. True when it was opened."""
        from mp_routes import is_mp_client
        from native_ui.screens.settings import get_watch_mode
        gm = getattr(self.game, "game_manager", None) or self.game
        answered = getattr(gm, "_game_day_resolution", None) or {}
        mode = get_watch_mode()
        if (mode == "quick" or is_mp_client(gm)
                or answered.get("date") == gm.current_date):
            return False
        game = next((g for g in gm.league.schedule or []
                     if isinstance(g, dict) and g.get("date") == gm.current_date
                     and gm.user_team in (g.get("home_team"),
                                          g.get("away_team"))), None)
        if game is None or game.get("preseason") or game.get("watched"):
            return False
        if mode == "ask" and self._notify_ask_game_mode(
                game["home_team"], game["away_team"]) != "watch":
            return False
        self.show_screen("watch")
        return True

    def _user_game_today(self):
        try:
            gm = getattr(self.game, "game_manager", None) or self.game
            return gm._career_user_game_today() is not None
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
            # The engine reports several steps per day and "done" once.
            if busy:
                if QApplication.overrideCursor() is None:
                    QApplication.setOverrideCursor(Qt.WaitCursor)
            else:
                while QApplication.overrideCursor() is not None:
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
        """Offers normally reach the Multiplayer screen first; this answers
        one that arrives while that screen isn't listening."""
        payload = args[0] if args else {}
        gm = getattr(self.game, "game_manager", None) or self.game
        if payload.get("offer_id") not in (
                getattr(gm, "_mp_pending_offers", None) or {}):
            return   # answered there already, or on a client
        from .screens.multiplayer import MultiplayerScreen
        from .dialogs import modal
        from PySide6.QtWidgets import QMessageBox
        reply = modal.question(
            self, "Trade Offer",
            f"{payload.get('from_manager', '?')} "
            f"({payload.get('from_team', '?')}) offers a trade:\n\n"
            f"{MultiplayerScreen._offer_text(payload.get('offer') or {})}"
            f"\n\nAccept?", QMessageBox.Yes | QMessageBox.No)
        gm._mp_answer_trade_offer(
            payload["offer_id"],
            "accept" if reply == QMessageBox.Yes else "reject")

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
        "watch": "watch",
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
        # Delegate All: one click hands every delegatable blocker to
        # the Assistant GM, with one combined report (and Undo All).
        try:
            import assistant_gm_delegate as _agd
            _delegatable = [b for b in blockers
                            if _agd.plan_for(self.game, b)["available"]]
        except Exception:
            _delegatable = []
        if len(_delegatable) > 1:
            all_btn = QPushButton(
                f"Delegate all {len(_delegatable)} to Assistant GM")
            all_btn.setObjectName("primary-btn")
            all_btn.setToolTip(
                "The Assistant GM resolves each blocker with its "
                "sensible default, then reports exactly what was done. "
                "Undo is offered where feasible.")
            all_btn.clicked.connect(
                lambda _=False: (dlg.accept(),
                                 self.delegate_all_blockers()))
            layout.addWidget(all_btn)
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
        title = QLabel("1 thing needs your attention" if len(blockers) == 1
                       else f"{len(blockers)} things need your attention")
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
        """Delegate to Assistant GM button -- on EVERY blocker card.

        Runs the blocker's auto_action (or the safe synthesized one
        from assistant_gm_delegate) through run_delegate, which
        reports exactly what was done and offers Undo where feasible.
        Blockers with no safe delegate render the button DISABLED with
        the reason on the card -- never hidden, never faked.
        """
        try:
            import assistant_gm_delegate as _agd
            plan = _agd.plan_for(self.game, b)
        except Exception:
            _log.debug("suppressed in _blocker_render_auto_action",
                       exc_info=True)
            return
        btn = QPushButton(plan["label"])
        btn.setObjectName("secondary-btn")
        btn.setToolTip(plan["plan"])
        if plan["available"]:
            btn.clicked.connect(
                lambda _=False, bb=b: (
                    dlg.accept(), self.delegate_blocker(bb)))
        else:
            btn.setEnabled(False)
            reason = QLabel(plan["reason"])
            reason.setObjectName("blocker-detail")
            reason.setWordWrap(True)
            cl.addWidget(btn)
            cl.addWidget(reason)
            return
        cl.addWidget(btn)

    # -- Delegate to Assistant GM (shared by dialog, hub, inbox) -----
    def delegate_blocker(self, b, parent=None):
        """Confirm (when irreversible), run, report, offer Undo."""
        import assistant_gm_delegate as _agd
        plan = _agd.plan_for(self.game, b)
        if not plan["available"]:
            self._delegate_report_dialog(
                str(b.get("title") or "Blocker"), [plan["reason"]],
                None, "Nothing ran, so there is nothing to undo.",
                parent=parent)
            return None
        if plan["confirm"] and not self._delegate_confirm(b, plan, parent):
            return None
        result = _agd.run_delegate(self.game, b)
        self._after_delegate()
        self._delegate_report_dialog(
            f"Assistant GM: {result['title']}", result["lines"],
            result["undo"], result["undo_note"], parent=parent)
        return result

    def delegate_all_blockers(self, parent=None):
        """Delegate every delegatable blocker, fresh state each round
        (one resolution can clear or reveal another), bounded, with a
        single combined report and Undo All."""
        import assistant_gm_delegate as _agd
        # Confirm once up front if anything irreversible is in the set.
        try:
            _lbl, fresh = self.game.get_continue_state()
        except Exception:
            fresh = []
        plans = [(b, _agd.plan_for(self.game, b)) for b in (fresh or [])]
        confirm_plans = [pl for _b, pl in plans
                         if pl["available"] and pl["confirm"]]
        if confirm_plans:
            fake = {"title": "Delegate all to Assistant GM"}
            plan = {"plan": "\n".join(
                f"- {pl['plan']}" for pl in confirm_plans)}
            if not self._delegate_confirm(fake, plan, parent):
                return None
        attempted, reports, undos = set(), [], []
        for _round in range(12):
            try:
                _lbl, fresh = self.game.get_continue_state()
            except Exception:
                break
            nxt = None
            for b in self._dedupe_blockers(fresh or []):
                bid = str(b.get("id") or "")
                if bid in attempted:
                    continue
                if _agd.plan_for(self.game, b)["available"]:
                    nxt = b
                    break
            if nxt is None:
                break
            attempted.add(str(nxt.get("id") or ""))
            result = _agd.run_delegate(self.game, nxt)
            reports.append(result)
            if result["undo"] is not None:
                undos.append(result["undo"])
        self._after_delegate()
        if not reports:
            self._delegate_report_dialog(
                "Assistant GM", ["Nothing delegatable is standing."],
                None, "", parent=parent)
            return reports
        lines = []
        for r in reports:
            lines.append(f"== {r['title']} ==")
            lines.extend(r["lines"])
        try:
            _lbl, fresh = self.game.get_continue_state()
            standing = [str((b or {}).get("title") or "?")
                        for b in (fresh or [])]
        except Exception:
            standing = []
        lines.append("Still standing: "
                     + ("; ".join(standing) if standing
                        else "nothing -- Continue can advance."))
        def _undo_all(_undos=list(reversed(undos))):
            notes = []
            for u in _undos:
                try:
                    _ok, ns = u()
                    notes.extend(ns)
                except Exception as e:
                    notes.append(f"Undo failed: {e}")
            return True, notes
        self._delegate_report_dialog(
            "Assistant GM: delegate all", lines,
            _undo_all if undos else None,
            ("Undo All restores the club to before the delegate ran "
             "(blockers will show again). Drafts/inbox decisions in "
             "the batch cannot be undone." if undos else
             "Nothing in this batch can be undone."),
            parent=parent, undo_label="Undo All")
        return reports

    def _delegate_confirm(self, b, plan, parent=None):
        from PySide6.QtWidgets import QMessageBox
        box = QMessageBox(parent or self)
        box.setWindowTitle("Delegate to Assistant GM")
        box.setText(str(b.get("title") or "Blocker"))
        box.setInformativeText(
            plan["plan"] + "\n\nThe Assistant GM will report exactly "
            "what was done. Continue?")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)
        return _modal.exec_dialog(box, "delegate_confirm") == QMessageBox.Yes

    def _delegate_report_dialog(self, title, lines, undo, undo_note,
                                parent=None, undo_label="Undo"):
        """The report is the point: what was done, in plain language,
        with Undo right there when feasible. Never a silent close."""
        from PySide6.QtWidgets import QDialog, QScrollArea, QWidget
        dlg = QDialog(parent or self)
        dlg.setWindowTitle(title)
        dlg.setMinimumWidth(560)
        layout = QVBoxLayout(dlg)
        head = QLabel(title)
        head.setObjectName("dialog-title")
        layout.addWidget(head)
        body = QLabel("\n".join(f"• {ln}" if not ln.startswith("==")
                                 else ln for ln in (lines or []))
                      or "Nothing was done.")
        body.setObjectName("blocker-detail")
        body.setWordWrap(True)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        holder = QWidget()
        hl = QVBoxLayout(holder)
        hl.addWidget(body)
        hl.addStretch()
        scroll.setWidget(holder)
        layout.addWidget(scroll, 1)
        if undo_note:
            note = QLabel(undo_note)
            note.setObjectName("blocker-detail")
            note.setWordWrap(True)
            layout.addWidget(note)
        row = QHBoxLayout()
        if undo is not None:
            undo_btn = QPushButton(undo_label)
            undo_btn.setObjectName("secondary-btn")
            def _do_undo(_=False, u=undo, d=dlg):
                try:
                    _ok, notes = u()
                except Exception as e:
                    _ok, notes = False, [f"Undo failed: {e}"]
                d.accept()
                self._after_delegate()
                self._delegate_report_dialog(
                    "Assistant GM: undone", notes, None, "",
                    parent=parent)
            undo_btn.clicked.connect(_do_undo)
            row.addWidget(undo_btn)
        close = QPushButton("Close")
        close.setObjectName("primary-btn")
        close.clicked.connect(dlg.accept)
        row.addWidget(close)
        layout.addLayout(row)
        _modal.exec_dialog(dlg, "delegate_report")
        return dlg

    def _after_delegate(self):
        try:
            self._refresh_memo = {"sched": {}}
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        try:
            self.refresh()
        except Exception:
            _log.debug("suppressed in _after_delegate", exc_info=True)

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
        # The screen it opens, so the sidebar can mark the page you are on.
        act.setData(next((c for c in navigate.__code__.co_consts
                          if isinstance(c, str)), None))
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
                           "multiplayer", "onboarding", "looks"}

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
        mi(fin, "Analytics (Player + Team)",
           lambda _c=False: self.show_screen("analytics"))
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
        mi(game, "Theme for This Page",
           lambda _c=False: self.show_page_look())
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
        _bind("Ctrl+K", self._shortcut_search)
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

    def _welcome_card(self):
        """The first-day card, while it is up: it gets the keys first."""
        card = getattr(self, "_onboarding_overlay", None)
        try:
            return card if card is not None and card.isVisible() else None
        except RuntimeError:        # already deleted by Qt
            return None

    def _shortcut_continue(self):
        if self._typing_in_field() or self._modal_dialog_open():
            return
        card = self._welcome_card()
        if card is not None:
            from PySide6.QtWidgets import QAbstractButton, QApplication
            button = QApplication.focusWidget()
            if isinstance(button, QAbstractButton) \
                    and card.isAncestorOf(button):
                button.click()
            return
        # Keyboard-only completion: Space is an ApplicationShortcut, so
        # it used to advance the day even with a button focused --
        # a keyboard user could Tab to a button but never press it
        # with Space. If a pressable control IN THE CURRENT SCREEN
        # has focus, Space presses THAT (standard Qt behaviour);
        # Continue fires otherwise. PD-11 film: after clearing the
        # captains/meeting blockers, focus sat on the topbar back
        # arrow (chrome, not screen content), so Space navigated
        # BACK to the meeting instead of advancing the day. Chrome
        # and hidden/stale-screen buttons must never capture Space.
        try:
            from PySide6.QtWidgets import (QApplication, QAbstractButton)
            w = QApplication.focusWidget()
            cur = self.stack.currentWidget() if hasattr(
                self, "stack") else None
            if (isinstance(w, QAbstractButton) and w.isEnabled()
                    and w.isVisible() and cur is not None
                    and cur.isAncestorOf(w)):
                w.click()
                return
        except Exception:
            _log.debug("suppressed in _shortcut_continue", exc_info=True)
        self.on_continue()

    def _shortcut_search(self):
        if self.topbar.jump.isVisible() and not self._modal_dialog_open():
            self.topbar.jump.setFocus()
            self.topbar.jump.selectAll()

    def _shortcut_save(self):
        self.save_game()

    def _shortcut_escape(self):
        if self._modal_dialog_open():
            return  # dialog handles Esc itself (top card only)
        card = self._welcome_card()
        if card is not None:
            card.deferred.emit()
            return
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
                _log.debug("suppressed exception", exc_info=True)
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

    def show_page_look(self):
        """Themes, open on the page the player is looking at."""
        page = self._current_screen
        self.show_screen("looks")
        from native_ui.screens.looks import editing
        editing(self, page)

    def show_shortcuts_dialog(self):
        """Public entry point for the shortcuts cheat-sheet."""
        self._shortcut_cheat_sheet()


def _nav_error(msg):
    """Record a navigation/registration failure.

    The Windows build runs with console=False, so print() goes nowhere.
    Writes to logs/puck_dynasty_errors.log in the player's data folder;
    callers show the dialog where one is needed.
    """
    try:
        import user_paths
        os.makedirs(user_paths.logs_dir(), exist_ok=True)
        log_path = os.path.join(user_paths.logs_dir(),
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
    from native_ui.app_icon import apply_app_identity
    apply_app_identity(app)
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
    if splash is not None:
        splash.raise_()         # the title stays up over the new window
        splash.activateWindow()
    window.refresh()
    # Launch lands on the approved main menu always (Continue card
    # when a career is loaded), every entry path.
    try:
        window.show_screen("main_menu")
    except Exception as e:
        _nav_error(f"[nav] main menu failed on launch: {e}")
    if splash is not None:
        try:
            splash.wait()
            splash.close()
            splash.deleteLater()
            window.activateWindow()
        except Exception:
            _log.debug("suppressed in run", exc_info=True)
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
