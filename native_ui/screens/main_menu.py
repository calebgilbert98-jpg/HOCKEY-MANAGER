"""True landing / main menu: Continue, New, Load, Settings, Multiplayer.

Broadcast-night identity, all code-drawn (no copied assets): a rink
hero (ice, blue/red lines, faceoff circles painted in Qt), a 32-club
team-colour strip from native_ui.team_colors, a career card when a
career is loaded, and feature highlights. The redundant identity band
("MAIN MENU") and the topbar SAVE/GAME duplicates are hidden on this
screen only (see TopBar.set_main_menu_mode).
"""
import os

from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from .base import BaseScreen, user_team
from native_ui.theme import TOKENS, style_text

# Canonical 32 (matches native_ui.team_colors._ABBR / setup grid).
_TEAMS = [
    "Anaheim Ducks", "Boston Bruins", "Buffalo Sabres", "Calgary Flames",
    "Carolina Hurricanes", "Chicago Blackhawks", "Colorado Avalanche",
    "Columbus Blue Jackets", "Dallas Stars", "Detroit Red Wings",
    "Edmonton Oilers", "Florida Panthers", "Los Angeles Kings",
    "Minnesota Wild", "Montreal Canadiens", "Nashville Predators",
    "New Jersey Devils", "New York Islanders", "New York Rangers",
    "Ottawa Senators", "Philadelphia Flyers", "Pittsburgh Penguins",
    "San Jose Sharks", "Seattle Kraken", "St. Louis Blues",
    "Tampa Bay Lightning", "Toronto Maple Leafs", "Utah Hockey Club",
    "Vancouver Canucks", "Vegas Golden Knights", "Washington Capitals",
    "Winnipeg Jets",
]

_FEATURES = [
    ("◆", "Fantasy draft",
     "Redistribute every player in the league and build from scratch."),
    ("◎", "Watched games",
     "Spatial on-ice simulation — coach shifts live, not just box scores."),
    ("▲", "GM difficulty",
     "Easy to Elite: fog of war, trade pressure and owner patience scale."),
]


def _version():
    """VERSION file at the repo/install root; '' if unreadable."""
    here = os.path.dirname(os.path.abspath(__file__))
    for base in (os.path.join(here, "..", ".."),
                 os.path.join(here, ".."), os.getcwd()):
        try:
            with open(os.path.join(base, "VERSION"),
                      encoding="utf-8") as fh:
                v = fh.read().strip()
            if v:
                return v
        except OSError:
            continue
    return ""


class RinkHero(QFrame):
    """Night-ice rink painted in Qt: boards, lines, circles, creases.

    Dark ice (not white) so the hero text stays broadcast-readable;
    markings are pale/translucent like arena light on fresh ice.
    """

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        grad = QLinearGradient(r.left(), 0, r.right(), 0)
        grad.setColorAt(0.0, QColor("#0b1830"))
        grad.setColorAt(0.5, QColor("#14305c"))
        grad.setColorAt(1.0, QColor("#0b1830"))
        p.setBrush(grad)
        p.setPen(QPen(QColor(TOKENS["border_strong"]), 1))
        p.drawRoundedRect(r, 14, 14)
        # Boards: inner rounded rect, clipped markings inside it.
        ice = r.adjusted(14, 14, -14, -14)
        p.save()
        path_clip = QRectF(ice)
        p.setClipRect(path_clip)
        w, h = ice.width(), ice.height()
        cx, cy = ice.center().x(), ice.center().y()
        # Centre red line + blue lines + goal lines.
        def vline(frac, color, width):
            x = ice.left() + w * frac
            p.setPen(QPen(color, width))
            p.drawLine(QPointF(x, ice.top()), QPointF(x, ice.bottom()))
        vline(0.5, QColor(220, 60, 70, 150), 5)
        vline(0.36, QColor(70, 130, 240, 170), 12)
        vline(0.64, QColor(70, 130, 240, 170), 12)
        vline(0.07, QColor(220, 60, 70, 110), 2)
        vline(0.93, QColor(220, 60, 70, 110), 2)
        # Faceoff circles: centre + four dots, with hash marks.
        def circle(x, y, rad, color, width=2):
            p.setPen(QPen(color, width))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(x, y), rad, rad)
            p.setBrush(color)
            p.drawEllipse(QPointF(x, y), 3.5, 3.5)
        rad = min(h * 0.20, w * 0.058)
        circle(cx, cy, rad * 0.85, QColor(120, 170, 255, 170))
        for fx in (0.20, 0.80):
            for fy in (0.28, 0.72):
                x, y = ice.left() + w * fx, ice.top() + h * fy
                circle(x, y, rad, QColor(230, 90, 100, 140))
                p.setPen(QPen(QColor(230, 90, 100, 120), 2))
                for s in (-1, 1):
                    p.drawLine(QPointF(x + s * rad * 0.55, y - rad - 7),
                               QPointF(x + s * rad * 0.55, y - rad + 3))
                    p.drawLine(QPointF(x + s * rad * 0.55, y + rad - 3),
                               QPointF(x + s * rad * 0.55, y + rad + 7))
        # Goal creases.
        for fx, flip in ((0.07, 1), (0.93, -1)):
            x = ice.left() + w * fx
            p.setPen(QPen(QColor(120, 170, 255, 150), 2))
            p.setBrush(QColor(70, 130, 240, 60))
            p.drawChord(QRectF(x - 26, cy - 26, 52, 52),
                        90 * 16 if flip > 0 else 270 * 16, 180 * 16)
        # Skate scratches: deterministic, very faint.
        p.setPen(QPen(QColor(255, 255, 255, 16), 1))
        for i in range(26):
            x = ice.left() + (i * 197 % max(1, int(w)))
            y = ice.top() + (i * 89 % max(1, int(h)))
            p.drawLine(QPointF(x, y), QPointF(x + 46, y + (i % 5 - 2) * 4))
        p.restore()
        # Board line over the markings.
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(180, 205, 240, 90), 2))
        p.drawRoundedRect(ice, 26, 26)
        p.end()


class MainMenuScreen(BaseScreen):
    title = "Main Menu"

    def _build_header(self):
        # Hero below replaces the identity band (no redundant
        # "MAIN MENU" bar over a screen that IS the menu).
        pass

    # ------------------------------------------------------------- build
    def _build_body(self):
        self._layout.setContentsMargins(18, 10, 18, 10)
        self._layout.setSpacing(10)
        self.setStyleSheet("""
            QPushButton#menu-primary, QPushButton#menu-btn {
                text-align: left; border-radius: 9px;
                padding: 10px 18px; font-size: 16px; font-weight: 800;
                letter-spacing: 1px; }
            QPushButton#menu-primary {
                background: %s; color: #ffffff; border: 1px solid %s; }
            QPushButton#menu-primary:hover { background: %s; }
            QPushButton#menu-btn {
                background: %s; color: %s;
                border: 1px solid %s; border-left: 5px solid %s; }
            QPushButton#menu-btn:hover {
                background: %s; color: #ffffff;
                border-left-color: %s; }
            QFrame#menu-card {
                background: %s; border: 1px solid %s;
                border-radius: 12px; }
        """ % (TOKENS["accent_dark"], TOKENS["accent"],
               TOKENS["accent"], TOKENS["panel"], TOKENS["text"],
               TOKENS["border_strong"], TOKENS["border_strong"],
               TOKENS["panel_alt"], TOKENS["gold"],
               TOKENS["panel"], TOKENS["border"]))
        self._layout.addWidget(self._team_strip())
        self._layout.addWidget(self._hero(), 3)
        mid = QHBoxLayout()
        mid.setSpacing(12)
        mid.addLayout(self._menu_column(), 5)
        mid.addWidget(self._side_card(), 6)
        self._layout.addLayout(mid, 2)
        self._layout.addLayout(self._footer())
        self.refresh()

    def _team_strip(self):
        """32 club-colour chips: the league, at a glance -- and a
        quick-start. Clicking a chip opens the setup wizard with
        that club already selected (they were dead labels)."""
        from native_ui.team_colors import colors
        strip = QHBoxLayout()
        strip.setSpacing(3)
        strip.setContentsMargins(0, 0, 0, 0)
        wrap = QWidget()
        wrap.setLayout(strip)
        self._club_chips = {}
        for name in _TEAMS:
            c = colors(name)
            chip = QPushButton(c["abbr"])
            chip.setObjectName("club-chip")
            chip.setToolTip(f"Start a career as the {name}")
            chip.setAccessibleName(f"Start a career as the {name}")
            chip.setCursor(Qt.PointingHandCursor)
            chip.setMinimumHeight(24)
            chip.setMinimumWidth(0)
            chip.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            chip.setStyleSheet(
                "QPushButton#club-chip {"
                f"background:{c['primary']}; color:{c['on_primary']};"
                "font-size:10px; font-weight:800; letter-spacing:1px;"
                "border:none;"
                f"border-bottom:3px solid {c['secondary']};"
                "border-radius:4px; padding:3px 0; }"
                "QPushButton#club-chip:hover {"
                f"border:2px solid {c['secondary']};"
                "border-bottom:3px solid #ffffff; padding:1px 0; }"
                "QPushButton#club-chip:focus {"
                "border:2px solid #ffffff; padding:1px 0; }")
            chip.clicked.connect(
                lambda _c=False, n=name: self._quick_start_club(n))
            strip.addWidget(chip, 1)
            self._club_chips[name] = chip
        return wrap

    def _quick_start_club(self, name):
        opener = getattr(self.main_window, "open_setup_with_team", None)
        if callable(opener):
            opener(name)
        else:  # bare test doubles: at least land on setup
            self.main_window.show_screen("setup")

    def _hero(self):
        hero = RinkHero()
        hero.setMinimumHeight(215)
        lay = QVBoxLayout(hero)
        lay.setContentsMargins(36, 22, 36, 20)
        lay.setSpacing(4)
        kicker = QLabel("FRANCHISE MODE  ·  OFFLINE  ·  32 CLUBS  ·  "
                        "ONE CUP")
        style_text(kicker, "accent_light", 12, 800,
                   extra="letter-spacing:4px; background:transparent;")
        kicker.setAlignment(Qt.AlignCenter)
        lay.addWidget(kicker)
        title = QLabel("PUCK DYNASTY")
        style_text(title, "text_strong", 58, 900,
                   extra="letter-spacing:3px; background:transparent;")
        title.setAlignment(Qt.AlignCenter)
        lay.addWidget(title)
        tag = QLabel("Build a dynasty — one shift, one trade, "
                     "one Cup run at a time.")
        style_text(tag, "accent_pale", 15, None,
                   extra="background:transparent;")
        tag.setAlignment(Qt.AlignCenter)
        lay.addWidget(tag)
        lay.addStretch(1)
        pills = QHBoxLayout()
        pills.setSpacing(8)
        pills.addStretch(1)
        for mark, name, _desc in _FEATURES:
            pill = QLabel(f"{mark}  {name.upper()}")
            style_text(pill, "text_strong", 11, 800,
                       extra="letter-spacing:2px; padding:5px 14px;"
                             "border:1px solid rgba(255,255,255,0.35);"
                             "border-radius:12px;"
                             "background:rgba(6,12,26,0.45);")
            pills.addWidget(pill)
        pills.addStretch(1)
        lay.addLayout(pills)
        return hero

    def _menu_column(self):
        col = QVBoxLayout()
        col.setSpacing(8)
        self._buttons = {}
        # Key hints are real: C/N/L/S/M are wired in
        # MainWindow._shortcut_menu_key (main-menu scope only).
        for label, screen, sub, key in [
                ("Continue", "hub", "", "C"),
                ("New Game", "setup", "Pick your club", "N"),
                ("Load Game", "save", "Resume a saved career", "L"),
                ("Settings", "settings", "Simulation, interface, audio",
                 "S"),
                ("Multiplayer", "multiplayer", "Host or join a league",
                 "M")]:
            btn = QPushButton(f"▸  {label.upper()}"
                              + (f"   ·   {sub}" if sub else "")
                              + f"      [{key}]")
            btn.setObjectName("menu-btn")
            btn.setMinimumHeight(50)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setAccessibleName(label)
            btn.setToolTip(f"{label}  (press {key})")
            btn.clicked.connect(
                lambda _c=False, s=screen:
                self.main_window.show_screen(s))
            col.addWidget(btn, 1)
            self._buttons[label] = btn
        return col

    def _side_card(self):
        card = QFrame()
        card.setObjectName("menu-card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(8)
        self._card_kicker = QLabel("")
        style_text(self._card_kicker, "accent", 11, 800,
                   extra="letter-spacing:3px; background:transparent;")
        lay.addWidget(self._card_kicker)
        self._card_title = QLabel("")
        style_text(self._card_title, "text_strong", 26, 900,
                   extra="background:transparent;")
        self._card_title.setWordWrap(True)
        lay.addWidget(self._card_title)
        self._card_body = QLabel("")
        style_text(self._card_body, "muted", 13,
                   extra="background:transparent;")
        self._card_body.setWordWrap(True)
        lay.addWidget(self._card_body)
        # Continue card action (career only; filled in refresh).
        self._card_continue = QPushButton("")
        self._card_continue.setObjectName("menu-continue-card")
        self._card_continue.setMinimumHeight(48)
        self._card_continue.setCursor(Qt.PointingHandCursor)
        self._card_continue.setAccessibleName("Continue career")
        self._card_continue.clicked.connect(
            lambda _c=False: self.main_window.show_screen("hub"))
        self._card_continue.hide()
        lay.addWidget(self._card_continue)
        lay.addStretch(1)
        self._card_rows = QVBoxLayout()
        self._card_rows.setSpacing(6)
        lay.addLayout(self._card_rows)
        return card

    def _footer(self):
        foot = QHBoxLayout()
        v = _version()
        ver = QLabel(f"Version {v}" if v else "")
        style_text(ver, "faint", 12)
        foot.addWidget(ver)
        foot.addStretch(1)
        keys = QLabel("Keys:  C Continue  ·  N New  ·  L Load  ·  "
                      "S Settings  ·  M Multiplayer  ·  ? Shortcuts")
        style_text(keys, "faint", 12)
        foot.addWidget(keys)
        foot.addStretch(1)
        note = QLabel("Runs fully offline — your franchise lives "
                      "on this machine.")
        style_text(note, "faint", 12)
        foot.addWidget(note)
        # Launcher surface (updates / patch notes / community).
        # Footer-only addition: approved hero + strip untouched.
        launcher = QPushButton("⟳  Updates & Community")
        launcher.setObjectName("menu-launcher-btn")
        launcher.setCursor(Qt.PointingHandCursor)
        launcher.setAccessibleName("Updates and Community")
        launcher.setToolTip("Update status, patch notes and "
                            "community pages")
        launcher.setStyleSheet(
            "QPushButton#menu-launcher-btn { background:#1d3f7d;"
            "color:#b9d4fa; border:1px solid #3d7bff;"
            "border-radius:8px; padding:6px 14px; font-size:13px;"
            "font-weight:800; }"
            "QPushButton#menu-launcher-btn:hover {"
            "background:#3d7bff; color:#ffffff; }")
        launcher.clicked.connect(
            lambda _c=False: self.main_window.show_screen("launcher"))
        self._launcher_btn = launcher
        foot.addWidget(launcher)
        return foot

    # ----------------------------------------------------------- refresh
    def refresh(self):
        team = user_team(self.game)
        has_career = team is not None
        if "Continue" in self._buttons:
            self._buttons["Continue"].setVisible(has_career)
        # Primary emphasis follows the obvious next step.
        for label, btn in self._buttons.items():
            primary = label == ("Continue" if has_career else "New Game")
            name = "menu-primary" if primary else "menu-btn"
            if btn.objectName() != name:
                btn.setObjectName(name)
                btn.style().unpolish(btn)
                btn.style().polish(btn)
        from .base import clear_layout
        clear_layout(self._card_rows)
        if has_career:
            self._fill_career_card(team)
        else:
            self._fill_new_card()

    def _fill_career_card(self, team):
        from native_ui.team_colors import colors
        name = getattr(team, "team_name", "") or "Your club"
        c = colors(name)
        w = getattr(team, "wins", 0) or 0
        l = getattr(team, "losses", 0) or 0
        otl = getattr(team, "ot_losses", 0) or 0
        gm = getattr(self.game, "game_manager", None) or self.game
        date = (getattr(gm, "current_date", None)
                or getattr(self.game, "current_date", None))
        self._card_kicker.setText("CAREER IN PROGRESS")
        self._card_title.setText(
            f"<span style='background:#111a2c;"
            f"color:{c['primary']}'>&nbsp;{c['abbr']}&nbsp;</span>"
            f"&nbsp; {name}")
        bits = [f"Record {w}-{l}-{otl}"]
        if date:
            bits.append(date.strftime("%b %d, %Y")
                        if hasattr(date, "strftime")
                        else str(date)[:10])
        div = getattr(team, "division", "") or ""
        if div:
            bits.append(f"{div} Division")
        self._card_body.setText("  ·  ".join(bits)
                                + "\nThe room is waiting. Continue "
                                  "picks up exactly where you left off.")
        # Continue button mirrors the menu column's, with the summary.
        self._buttons["Continue"].setText(
            f"▸  CONTINUE   ·   {c['abbr']}  {w}-{l}-{otl}      [C]")
        # The card itself is the Continue card: team-colour button
        # carrying team / record / date, one click back in.
        date_txt = (date.strftime("%b %d, %Y")
                    if date is not None and hasattr(date, "strftime")
                    else str(date)[:10] if date else "")
        self._card_continue.setText(
            f"▸  CONTINUE — {name}  ·  {w}-{l}-{otl}"
            + (f"  ·  {date_txt}" if date_txt else "") + "   [C]")
        self._card_continue.setStyleSheet(
            f"background:#111a2c; color:#ffffff;"
            f"border:1px solid {c['primary']};"
            f"border-left:4px solid {c['primary']}; border-radius:9px;"
            "padding:12px 16px; font-size:15px; font-weight:800;"
            "text-align:left;")
        self._card_continue.setVisible(True)
        self._add_feature_rows()

    def _fill_new_card(self):
        self._card_continue.hide()
        self._card_kicker.setText("NO CAREER LOADED")
        self._card_title.setText("Your dynasty starts here")
        self._card_body.setText(
            "Take over any of the 32 clubs from opening night — "
            "or load a career / join a multiplayer league.")
        self._add_feature_rows()

    def _add_feature_rows(self):
        for mark, name, desc in _FEATURES:
            row = QHBoxLayout()
            row.setSpacing(10)
            m = QLabel(mark)
            style_text(m, "gold", 16, 800,
                       extra="background:transparent;")
            m.setFixedWidth(24)
            m.setAlignment(Qt.AlignCenter)
            row.addWidget(m)
            txt = QLabel(f"<b>{name}</b> — {desc}")
            style_text(txt, "text_soft", 13,
                       extra="background:transparent;")
            txt.setWordWrap(True)
            row.addWidget(txt, 1)
            self._card_rows.addLayout(row)
