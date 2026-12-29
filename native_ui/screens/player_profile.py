"""Player profile screen: 7 tabs (Overview / Health / Analytics /
Personality / Scout / Dynamics / History).

Native port of web_ui player (templates/player.html + screens/player.py +
static/js/player.js), which was itself a 1:1 port of the Tkinter
modern_profile.py. Calls the game object directly -- no Flask/HTTP.

The Overview tab is complete (stats, contract, composites, attribute
bars). Other tabs pull real game data with defensive fallbacks.
"""
import hashlib
import os

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTabWidget,
    QFrame, QGridLayout, QScrollArea, QTableWidget, QTableWidgetItem,
    QHeaderView, QMessageBox, QInputDialog, QSizePolicy,
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPixmap

from .base import BaseScreen, clear_layout, make_home_button
from native_ui.safe import safe_call
from ..widgets.attribute_bar import AttributeBar
from .roster import _jersey_validation, _clean_position, _fmt_money
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_text, style_pill


# ---------------------------------------------------------------------------
# attribute field lists (verbatim from web_ui/screens/player.py)
# ---------------------------------------------------------------------------

_SKATER_TECHNICAL = [
    ("Shooting", "shooting"), ("Shot Accuracy", "shooting_accuracy"),
    ("Shot Power", "shooting_power"), ("Wrist Shot", "wristshot"),
    ("Slap Shot", "slapshot"), ("One Timer", "one_timer"),
    ("Backhand", "backhand"), ("Deflections", "deflections"),
    ("Passing", "passing"), ("Pass Accuracy", "passing_accuracy"),
    ("Passing Creativity", "passing_creativity"),
    ("Puck Handling", "puck_handling"), ("Stickhandling", "stickhandling"),
    ("Deking", "deking"), ("Off. Positioning", "offensive_positioning"),
    ("Faceoffs", "faceoffs"), ("Faceoff Wins", "faceoff_wins"),
    ("First Pass", "first_pass"),
    ("Breakout Passes", "breakout_passes"),
    ("Puck Protection", "puck_protection"), ("Loose Puck", "loose_puck"),
    ("Pokecheck", "pokecheck"),
]
_SKATER_MENTAL = [
    ("Vision", "vision"), ("Hockey IQ", "hockey_iq"),
    ("Anticipation", "anticipation"), ("Decisions", "decision_making"),
    # Audit2 #8: "Off. Awareness" displayed off_the_puck while
    # offensive_awareness (overall/sim input) showed nowhere.
    ("Off. Awareness", "offensive_awareness"),
    ("Off The Puck", "off_the_puck"),
    ("Def. Awareness", "defensive_awareness"),
    ("Consistency", "consistency"),
    ("Important Matches", "important_matches"),
    ("Leadership", "leadership"),
    ("Creativity", "creativity"), ("Determination", "determination"),
    ("Composure", "composure"), ("Confidence", "confidence"),
    ("Focus", "focus"), ("Pressure Player", "pressure_player"),
    ("Teamwork", "teamwork"), ("Discipline", "discipline"),
    ("Flair", "flair"), ("Work Ethic", "work_ethic"),
    ("Coachability", "coachability"), ("Adaptability", "adaptability"),
]
_SKATER_PHYSICAL = [
    ("Skating", "skating"), ("Acceleration", "acceleration"),
    ("Speed", "speed"), ("Agility", "agility"),
    ("Balance", "balance"), ("Strength", "strength"),
    ("Stamina", "stamina"), ("Endurance", "endurance"),
    ("Durability", "durability"), ("Injury Proneness", "injury_proneness"),
    ("Aggression", "aggressiveness"), ("Checking", "checking"),
    ("Bodycheck", "bodycheck"), ("Shot Blocking", "shot_blocking"),
    ("Forechecking", "forechecking"), ("Screening", "screen_shots"),
    ("Work Rate", "work_rate"), ("Shoot Tendency", "shoot_pass_tendency"),
    ("Hitting Tendency", "hitting_tendency"),
]
_GOALIE_TECHNICAL = [
    ("Goaltending", "goaltending"), ("Positioning", "positioning"),
    ("Reflexes", "reflexes"), ("Glove Hand", "glove_hand"),
    ("Stick Side", "stick_side"), ("Rebound Ctrl", "rebound_control"),
    ("Breakaway Skill", "breakaway_skill"),
    ("Puck Handling", "puck_handling"), ("Passing", "passing"),
]
_GOALIE_MENTAL = [
    ("Anticipation", "anticipation"), ("Decisions", "decision_making"),
    ("Vision", "vision"), ("Focus", "focus"),
    ("Determination", "determination"), ("Composure", "composure"),
    ("Confidence", "confidence"), ("Teamwork", "teamwork"),
    ("Discipline", "discipline"), ("Work Ethic", "work_ethic"),
    ("Adaptability", "adaptability"),
]
_GOALIE_PHYSICAL = [
    ("Skating", "skating"), ("Acceleration", "acceleration"),
    ("Speed", "speed"), ("Agility", "agility"),
    ("Balance", "balance"), ("Strength", "strength"),
    ("Stamina", "stamina"), ("Endurance", "endurance"),
    ("Durability", "durability"), ("Injury Proneness", "injury_proneness"),
    ("Aggression", "aggressiveness"),
]

_SKATER_COMPOSITES = [
    ("chance_creation", "Chance Creation"), ("finishing", "Finishing"),
    ("skating", "Skating"), ("defensive_play", "Defensive Play"),
    ("physicality", "Physicality"), ("faceoff", "Faceoffs"),
    ("puck_retrieval", "Puck Retrieval"), ("discipline", "Discipline"),
]
_GOALIE_COMPOSITES = [
    ("goalie_save", "Goaltending"), ("skating", "Skating"),
    ("puck_retrieval", "Puck Retrieval"), ("discipline", "Discipline"),
]


def composites_visible(game):
    """New-save 'Composite ratings' toggle (Chris queue: composites
    showing while OFF -- setup stored show_composite_ratings but no
    native consumer read it). Visibility only; sim always uses them.
    Default True for old saves / no setting (legacy parity)."""
    try:
        for obj in (game, getattr(game, "game_manager", None)):
            if obj is None:
                continue
            ss = getattr(obj, "startup_settings", None)
            if isinstance(ss, dict) and "show_composite_ratings" in ss:
                return bool(ss["show_composite_ratings"])
            if hasattr(obj, "show_composite_ratings"):
                return bool(obj.show_composite_ratings)
    except Exception:
        pass
    return True

# Audit2 #8: shown attributes absent from the generator quality-
# scaling lists (database_generator._R3_QUALITY_ATTRS + flavour) are
# constructor dice (50-90 regardless of quality).  Scaling them is a
# distribution/tuning change (frozen); until then the card marks
# them flavour (\u25e6) instead of presenting them as scaled skill.
# Exact per-group census; guard test recomputes it from
# database_generator and fails on drift.  Phantom puck_control sits
# in the flavour scaling list but is not a Player field and is shown
# nowhere here (generator-side removal is a dev-lane file, named open).
_UNSCALED_FLAVOUR_ATTRS = {
    "skater": frozenset((
        "acceleration", "adaptability", "agility", "breakout_passes",
        "coachability", "confidence", "consistency", "creativity",
        "decision_making", "deflections", "durability", "first_pass",
        "focus", "forechecking", "hitting_tendency",
        "important_matches", "injury_proneness",
        "offensive_positioning", "puck_handling",
        "shoot_pass_tendency", "speed", "work_ethic", "work_rate")),
    "goalie": frozenset((
        "acceleration", "adaptability", "aggressiveness", "agility",
        "anticipation", "balance", "decision_making", "determination",
        "durability", "endurance", "injury_proneness", "passing",
        "skating", "speed", "strength", "vision", "work_ethic")),
}

_REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _to100(v):
    # Failure renders 50 but is counted by safe_call and surfaced by
    # the topbar degraded badge (audit2 #7) -- no longer silent.
    return safe_call(lambda: __import__("game_classes").to_100_scale(v),
                 50, context='player_profile/_to100') or 50


def _is_goalie(p):
    from position_utils import is_goalie as _shared_is_goalie
    return _shared_is_goalie(p)


_PORTRAIT_FILES = None


def _portrait_path(player_id):
    """md5(player id) -> portrait file in assets/web_portraits/.

    (R17 2026-10-16: moved from web_ui/static/img/portraits/ when the dead
    web_ui tree was archived; assets/ is bundled by puck_dynasty_native.spec
    so portraits now work in the shipped build too.)"""
    global _PORTRAIT_FILES
    try:
        d = os.path.join(_REPO_ROOT, "assets", "web_portraits")
        # Beta9 perf: listdir+sort of the portrait dir on every
        # profile open; the bundled asset set is static per install.
        if _PORTRAIT_FILES is None:
            _PORTRAIT_FILES = sorted(
                f for f in os.listdir(d)
                if f.lower().endswith((".webp", ".png", ".jpg", ".jpeg")))
        files = _PORTRAIT_FILES
        if not files:
            return None
        h = hashlib.md5(str(player_id).encode("utf-8")).hexdigest()
        return os.path.join(d, files[int(h, 16) % len(files)])
    except Exception:
        return None


def _league_of(team, p):
    try:
        if team is not None:
            for attr, label in (("roster", "NHL"),
                                ("ahl_roster", "AHL")):
                lst = getattr(team, attr, None) or []
                if any(q is p for q in lst):
                    return label
        tn = str(getattr(p, "team_name", "") or "")
        if tn.lower() == "europe":
            return "Europe"
        rt = str(getattr(p, "rights_type", "") or "").upper()
        if rt in ("CHL", "NCAA", "EUROPE"):
            return {"CHL": "CHL", "NCAA": "NCAA",
                    "EUROPE": "Europe"}.get(rt, rt)
        jl = str(getattr(p, "junior_league", "") or "").strip()
        if jl:
            return jl
        if not tn or tn.lower() == "free agent":
            return "Free Agent"
        return tn
    except Exception:
        return ""


def _contract_type_label(p):
    try:
        c = getattr(p, "contract", None)
        labels = []
        if c is not None and getattr(c, "entry_level", False):
            labels.append("ELC")
        if c is not None and getattr(c, "two_way", False):
            labels.append("2-way")
        if c is not None and getattr(c, "no_movement_clause", False):
            labels.append("NMC")
        elif c is not None and getattr(c, "no_trade_clause", False):
            labels.append("NTC")
        elif c is not None and int(getattr(c, "modified_ntc_teams", 0) or 0) > 0:
            labels.append("M-NTC")
        try:
            import rfa_system as _rs
            if _rs.is_ufa(p):
                labels.append("UFA")
            elif _rs.is_rfa(p):
                labels.append("RFA")
        except Exception:
            pass
        return " / ".join(labels)
    except Exception:
        return ""


def _history_season_label(season):
    try:
        y = int(season)
        return f"{y}-{str(y + 1)[-2:]}"
    except Exception:
        return str(season)


class _PillLabel(QLabel):
    def __init__(self, text, fg=TOKENS["muted"], parent=None):
        super().__init__(text, parent)
        style_pill(self, fg, size=12, padding="2px 8px", radius=10,
                   border="border_strong")


class PlayerProfileScreen(BaseScreen):
    """Player detail with 7 tabs."""

    title = "Player"

    def __init__(self, game, main_window, parent=None):
        self.player = None
        super().__init__(game, main_window, parent)

    def set_player(self, player):
        self.player = player
        self.refresh()

    # -- layout ---------------------------------------------------------------

    def _build_header(self):
        # Player name header below replaces the generic screen title
        # (saves a full row toward the no-scroll fit).
        pass

    def _build_body(self):
        # Dense EHM-style card: tight margins so ALL attributes fit
        # one screen at 1280x800 without scrolling (2026-12-24).
        self._layout.setContentsMargins(14, 6, 14, 6)
        self._layout.setSpacing(4)
        # header
        header = QFrame()
        header.setObjectName("tile")
        self._header_frame = header
        hl = QHBoxLayout(header)
        hl.setContentsMargins(16, 8, 16, 8)
        hl.setSpacing(16)
        self._portrait = QLabel("?")
        self._portrait.setFixedSize(84, 84)
        self._portrait.setAlignment(Qt.AlignCenter)
        style_text(self._portrait, "muted", 30, 800, extra=f"background: {TOKENS['surface']}; border-radius: 12px;")
        hl.addWidget(self._portrait)
        info = QVBoxLayout()
        info.setSpacing(5)
        self._name = QLabel("--")
        style_text(self._name, "text_strong", 30, 800, extra="background: transparent;")
        info.addWidget(self._name)
        self._pills = QHBoxLayout()
        self._pills.setSpacing(6)
        self._pills.addStretch()
        info.addLayout(self._pills)
        self._strip = QLabel("")
        style_text(self._strip, "text_soft", 14, 600, extra="background: transparent;")
        self._strip.setWordWrap(True)
        info.addWidget(self._strip)
        self._rights_strip = QLabel("")
        style_text(self._rights_strip, "muted", 12, None, extra="background: transparent;")
        self._rights_strip.setWordWrap(True)
        info.addWidget(self._rights_strip)
        hl.addLayout(info, 1)
        # Hero tiles: OVR / POT / tier-role, big enough to read across
        # the room (filled in _fill_header; belief values, fog-safe).
        self._hero_tiles = QHBoxLayout()
        self._hero_tiles.setSpacing(10)
        hl.addLayout(self._hero_tiles)
        # Custom header suppresses the identity band, so carry the
        # shared ⌂ HOME button here (career-gated by BaseScreen).
        self._home_btn = make_home_button(self)
        hl.addWidget(self._home_btn, 0, Qt.AlignTop)
        self._layout.addWidget(header)

        # Action row: the card itself had NO actions (only a jersey
        # pill) -- every move required leaving to find a right-click
        # menu elsewhere. Same routes as the context menu.
        self._actions_row = QHBoxLayout()
        self._actions_row.setSpacing(6)
        self._layout.addLayout(self._actions_row)

        # tabs
        self._tab_defs = ["overview", "health", "analytics", "personality",
                          "scout", "dynamics", "history"]
        self._tab_labels = ["Overview", "Health", "Analytics", "Personality",
                            "Scout Report", "Dynamics", "History"]
        self._tabs = QTabWidget()
        self._scrolls = {}
        for key, label in zip(self._tab_defs, self._tab_labels):
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            self._tabs.addTab(scroll, label)
            self._scrolls[key] = scroll
        self._layout.addWidget(self._tabs, 1)
        # Beta9 perf: refresh() built all 7 tabs (and, with no player
        # selected, 7 empty-state panel sets each rescanning every
        # league roster). Now refresh builds the visible tab only;
        # switching builds that tab fresh. Header always fills.
        self._dirty_tabs = set(self._tab_defs)
        self._empty_data = None
        self._tabs.currentChanged.connect(self._on_tab_changed)

    # -- context ---------------------------------------------------------------

    def _resolve_gm(self):
        return safe_call(lambda: getattr(self.game, "game_manager", None), context='player_profile/_resolve_gm') or self.game

    def _user_team(self):
        gm = self._resolve_gm()
        return (safe_call(lambda: gm.user_team, context='player_profile/_user_team')
                or safe_call(lambda: getattr(self.game, "user_team", None), context='player_profile/_user_team'))

    def _find_team(self, p):
        gm = self._resolve_gm()
        league = (safe_call(lambda: getattr(gm, "league", None), context='player_profile/_find_team')
                  or safe_call(lambda: getattr(self.game, "league", None), context='player_profile/_find_team'))
        teams = safe_call(lambda: list(getattr(league, "teams", []) or []), [], context='player_profile/_find_team') or []
        user_team = self._user_team()
        if user_team is not None and all(t is not user_team for t in teams):
            teams = [user_team] + teams
        for team in teams:
            for attr in ("roster", "ahl_roster", "prospects"):
                for q in (safe_call(lambda: list(getattr(team, attr, []) or []),
                                [], context='player_profile/_find_team') or []):
                    if q is p:
                        return team
        return user_team

    # -- refresh ----------------------------------------------------------------

    def _on_tab_changed(self, idx):
        key = self._tab_defs[idx]
        if key in getattr(self, "_dirty_tabs", set()):
            self._empty_data = None
            self._build_tab(key)

    def _build_tab(self, key):
        p = self.player
        inner = QWidget()
        lay = QVBoxLayout(inner)
        if p is None:
            lay.setContentsMargins(8, 4, 8, 4)
            from .base import empty_state_panels, empty_state_data
            if getattr(self, "_empty_data", None) is None:
                self._empty_data = empty_state_data(self.game)
            lay.addWidget(empty_state_panels(
                self.game,
                "Select a player from the roster, free agents or "
                "scouting to view their profile. Club at a glance:",
                _data=self._empty_data))
        else:
            lay.setContentsMargins(14, 6, 14, 6)
            lay.setSpacing(6)
            builders = {
                "overview": self._tab_overview,
                "health": self._tab_health,
                "analytics": self._tab_analytics,
                "personality": self._tab_personality,
                "scout": self._tab_scout,
                "dynamics": self._tab_dynamics,
                "history": self._tab_history,
            }
            try:
                builders[key](p, self._find_team(p), lay)
            except Exception as e:
                lay.addWidget(QLabel(f"Could not load this tab: {e}"))
        lay.addStretch()
        # QScrollArea.setWidget takes ownership and deletes the
        # previous widget (same disposal as the old refresh loop).
        self._scrolls[key].setWidget(inner)
        self._dirty_tabs.discard(key)

    def refresh(self):
        p = self.player
        self._dirty_tabs = set(self._tab_defs)
        self._empty_data = None
        if p is None:
            if hasattr(self, "_actions_row"):
                clear_layout(self._actions_row)
            self._name.setText("No player selected")
            self._set_portrait_fallback("?")
        else:
            self._fill_header(p, self._find_team(p))
        self._build_tab(self._tab_defs[self._tabs.currentIndex()])

    # -- small widget helpers ----------------------------------------------------

    def _section_title(self, text):
        lab = QLabel(text.upper())
        style_text(lab, "text_strong", 14, 800, extra="letter-spacing: 1px; background: transparent;")
        return lab

    def _kv(self, k, v):
        lab = QLabel()
        style_text(lab, None, 13, None, extra="background: transparent;")
        lab.setText(f"<span style='color:{TOKENS["muted"]}'>{k}:</span> "
                    f"<b style='color:{TOKENS["text_strong"]}'>{v}</b>")
        lab.setWordWrap(True)
        return lab

    def _note(self, text):
        lab = QLabel(text)
        style_text(lab, "faint", 12)
        lab.setWordWrap(True)
        return lab

    def _stat_cards(self, lay, items):
        grid = QGridLayout()
        grid.setSpacing(10)
        for i, (label, value) in enumerate(items):
            card = QFrame()
            card.setObjectName("tile")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(16, 8, 16, 8)
            cl.setSpacing(0)
            lv = QLabel(str(value))
            style_text(lv, "text_strong", 28, 800, extra="background: transparent;")
            kv = QLabel(str(label))
            style_text(kv, "muted", 12, 700)
            cl.addWidget(lv)
            cl.addWidget(kv)
            grid.addWidget(card, 0, i)
        lay.addLayout(grid)

    # -- shared soul helpers for the non-overview tabs -------------------
    # Hero tiles + tile panels that stretch to the bottom of the tab
    # (matching the redesigned player card) instead of a column of
    # text pinned to the top with a void underneath. Panels carry a
    # footer note pinned to their bottom edge, so even a genuinely
    # sparse tab reads as a designed card, not an unfinished screen.

    def _is_own(self, p):
        try:
            from scouting_profiles import is_own_player
            return bool(is_own_player(p, self._user_team()))
        except Exception:
            team = self._user_team()
            if team is None:
                return False
            for attr in ("roster", "ahl_roster", "prospects"):
                if any(q is p for q in (getattr(team, attr, None) or [])):
                    return True
            return False

    def _panel(self, title, sub=""):
        frame = QFrame()
        frame.setObjectName("tile")
        v = QVBoxLayout(frame)
        v.setContentsMargins(16, 10, 16, 12)
        v.setSpacing(13)
        v.addWidget(self._section_title(title))
        if sub:
            note = QLabel(sub)
            style_text(note, "muted", 12, None,
                       extra="background: transparent;")
            note.setWordWrap(True)
            v.addWidget(note)
        return frame, v

    @staticmethod
    def _finish_panel(v, footer=""):
        v.addStretch(1)
        if footer:
            note = QLabel(footer)
            style_text(note, "faint", 11, None,
                       extra="background: transparent;")
            note.setWordWrap(True)
            v.addWidget(note)

    def _hero_row(self, lay, items):
        """items: [(value, label, colour)] big-number tiles, card style."""
        row = QHBoxLayout()
        row.setSpacing(10)
        for value, label, colour in items:
            tile = QFrame()
            tile.setObjectName("tile")
            tv = QVBoxLayout(tile)
            tv.setContentsMargins(14, 8, 14, 8)
            tv.setSpacing(0)
            val = QLabel(str(value))
            style_text(val, colour, 30, 800,
                       extra="background: transparent;")
            val.setAlignment(Qt.AlignCenter)
            tv.addWidget(val)
            lab = QLabel(str(label).upper())
            style_text(lab, "muted", 11, 700,
                       extra="background: transparent; letter-spacing: 1px;")
            lab.setAlignment(Qt.AlignCenter)
            lab.setWordWrap(True)
            tv.addWidget(lab)
            row.addWidget(tile, 1)
        lay.addLayout(row)

    @staticmethod
    def _cols(lay, panels):
        """panels: [(frame, weight)] side by side, filling tab height."""
        row = QHBoxLayout()
        row.setSpacing(12)
        for frame, weight in panels:
            row.addWidget(frame, weight)
        lay.addLayout(row, 1)

    def _read_strip(self, lay, title, text):
        """Full-width verdict strip pinning the tab's bottom edge."""
        frame = QFrame()
        frame.setObjectName("tile")
        tv = QHBoxLayout(frame)
        tv.setContentsMargins(16, 10, 16, 10)
        tv.setSpacing(18)
        head = QLabel(title.upper())
        style_text(head, "accent_light", 13, 800,
                   extra="background: transparent; letter-spacing: 1px;")
        tv.addWidget(head)
        body = QLabel(text)
        style_text(body, "text_soft", 13, 600,
                   extra="background: transparent;")
        body.setWordWrap(True)
        tv.addWidget(body, 1)
        lay.addWidget(frame)

    def _empty_state(self, v, why, next_step):
        lab = QLabel(why)
        style_text(lab, "text_soft", 13, None,
                   extra="background: transparent;")
        lab.setWordWrap(True)
        v.addWidget(lab)
        nxt = QLabel(f"Next step: {next_step}")
        style_text(nxt, "accent_light", 12, 700,
                   extra="background: transparent;")
        nxt.setWordWrap(True)
        v.addWidget(nxt)

    def _person_row(self, p, right=""):
        from .base import avatar_icon, pos_pill
        row = QHBoxLayout()
        row.setSpacing(8)
        face = QLabel()
        face.setPixmap(avatar_icon(p, size=30).pixmap(30, 30))
        row.addWidget(face)
        try:
            row.addWidget(pos_pill(p))
        except Exception:
            pass
        name = QLabel(str(safe_call(
            lambda: getattr(p, "full_name", "?"), "?",
            context="player_profile/person_row")))
        style_text(name, "text_strong", 13, 700,
                   extra="background: transparent;")
        row.addWidget(name, 1)
        if right:
            r = QLabel(str(right))
            style_text(r, "muted", 12, 600,
                       extra="background: transparent;")
            r.setWordWrap(True)
            row.addWidget(r)
        wrap = QWidget()
        wrap.setLayout(row)
        return wrap

    def _belief_bar(self, p, label, field):
        """AttributeBar from scout belief (exact for own players)."""
        val = safe_call(
            lambda: __import__("scouting_profiles").displayed_attribute(
                p, field, self._user_team()),
            None, context="player_profile/belief_bar")
        if val is None:
            return None
        return AttributeBar(label, _to100(val), card=True)

    def _kv_rows(self, v, rows):
        for k, val in rows:
            if val is None or val == "":
                continue
            v.addWidget(self._kv(k, val))

    # -- header -------------------------------------------------------------------

    def _set_portrait_fallback(self, initials):
        self._portrait.setPixmap(QPixmap())
        self._portrait.setText(initials)

    def _fill_header(self, p, team):  # Lane C: was _build_header, clashing with BaseScreen.__init__ call -> screen never constructed
        pid = str(safe_call(lambda: getattr(p, "id", ""), "", context='player_profile/_build_header'))
        try:
            name = f"{p.first_name} {p.last_name}"
        except Exception:
            name = str(safe_call(lambda: getattr(p, "full_name", "Unknown Player"),
                             "Unknown Player", context='player_profile/_build_header'))
        self._name.setText(name)

        # portrait
        path = _portrait_path(pid)
        pix = QPixmap(path) if path else QPixmap()
        if not pix.isNull():
            self._portrait.setPixmap(
                pix.scaled(184, 184, Qt.KeepAspectRatioByExpanding,
                           Qt.SmoothTransformation))
            self._portrait.setText("")
        else:
            initials = safe_call(
                lambda: f"{p.first_name[0]}{p.last_name[0]}".upper(), "?", context='player_profile/_build_header')
            self._set_portrait_fallback(initials)

        # team-colour identity (density pass)
        try:
            from native_ui.team_colors import colors as _tc
            _tname = (getattr(team, "team_name", "") or
                      getattr(p, "team_name", "") or "")
            _c = _tc(_tname)
            # Neutral panel, club colour as accent rule only -- a
            # solid gold/navy slab behind the name reads awful
            # (Caleb 2026-12-29, same call as the hub hero).
            self._header_frame.setStyleSheet(
                f"QFrame#tile {{ border: 1px solid {TOKENS['border']};"
                f" border-left: 6px solid {_c['primary']};"
                f" background: {TOKENS['panel_alt']};"
                f" border-radius: 12px; }}")
            style_text(self._portrait, "text_strong", 30, 800, extra=f"background:{TOKENS['surface']}; border:2px solid {_c['primary']}; border-radius:12px;")
            self._team_chip = (_tname, _c)
        except Exception as e:
            print(f"[profile] team identity failed: {e}")
            self._team_chip = None
        # pills
        clear_layout(self._pills, keep_stretch=True)
        if getattr(self, "_team_chip", None) and self._team_chip[0]:
            _tn, _c = self._team_chip
            _chip = QLabel(f"{_c['abbr']}  {_tn}")
            style_text(_chip, _c['on_primary'], 12, 800, extra=f"background:{_c['primary']}; border-radius:4px; border:1px solid {_c['secondary']}; padding:2px 9px;")
            self._pills.insertWidget(0, _chip)

        def add_pill(text, fg=TOKENS["muted"]):
            self._pills.insertWidget(self._pills.count() - 1,
                                     _PillLabel(text, fg))

        pos = _clean_position(safe_call(lambda: getattr(p, "primary_position",
                                                    ""), "", context='player_profile/_build_header'))
        add_pill(pos)
        arch = safe_call(lambda: getattr(p, "archetype", None), context='player_profile/_build_header')
        if arch:
            add_pill(str(arch))
        add_pill(f"Age {safe_call(lambda: getattr(p, 'age', '?'), '?', context='player_profile/_build_header')}")
        tier = None
        try:
            from attribute_composites import talent_tier, \
                talent_tier_color
            # Tier from the user club's scout belief, not true OVR.
            from scouting_profiles import belief_overall_fail_closed
            tier = safe_call(
                lambda: talent_tier(belief_overall_fail_closed(
                    p, team=self._user_team())),
                context='player_profile/_build_header')
            if tier:
                add_pill(str(tier),
                         safe_call(lambda: talent_tier_color(tier), TOKENS["muted"], context='player_profile/_build_header'))
        except Exception:
            pass
        try:
            import condition_ui as _cu
            cond = safe_call(lambda: _cu.get_condition(p), None, context='player_profile/_build_header')
            if cond is not None:
                add_pill(f"{cond} {_cu.condition_label(cond)}",
                         safe_call(lambda: _cu.condition_color(cond), TOKENS["good_light"], context='player_profile/_build_header'))
            inj = safe_call(lambda: _cu.injury_status(p), context='player_profile/_build_header')
            if inj:
                add_pill(inj, TOKENS["danger"])
        except Exception:
            pass
        form = safe_call(lambda: float(getattr(p, "mesh_form", 0) or 0), 0.0, context='player_profile/_build_header')
        if abs(form) > 1.0:
            form = form / 100.0
        if form >= 0.5:
            add_pill("\U0001F525 Hot hand", TOKENS["orange"])
        elif form <= -0.5:
            add_pill("\u2744 Cold", TOKENS["accent_light"])

        jersey = safe_call(lambda: int(getattr(p, "jersey_number", 0) or 0), 0, context='player_profile/_build_header')
        user_team = self._user_team()
        editable = safe_call(lambda: any(
            p is q
            for attr in ("roster", "ahl_roster")
            for q in (getattr(user_team, attr, None) or [])), False, context='player_profile/_build_header')
        if jersey:
            if editable:
                btn = QPushButton(f"#{jersey}")
                btn.setCursor(Qt.PointingHandCursor)
                btn.setToolTip("Click to change jersey number")
                style_text(btn, "accent_light", 12, 700, extra=f"border: 1px solid {TOKENS['accent']}; border-radius: 10px; padding: 2px 8px;")
                btn.clicked.connect(lambda: self._edit_jersey(p, user_team))
                self._pills.insertWidget(self._pills.count() - 1, btn)
            else:
                add_pill(f"#{jersey}")

        # strips
        team_name = (safe_call(lambda: getattr(team, "team_name", None), context='player_profile/_build_header')
                     or str(safe_call(lambda: getattr(p, "team_name", ""),
                                  "", context='player_profile/_build_header') or "Free Agent"))
        contract = safe_call(lambda: getattr(p, "contract", None), context='player_profile/_build_header')
        salary = (safe_call(lambda: getattr(p, "salary", None), context='player_profile/_build_header')
                  or safe_call(lambda: getattr(contract, "salary", None), context='player_profile/_build_header'))
        years = (safe_call(lambda: getattr(p, "contract_years", None), context='player_profile/_build_header')
                 or safe_call(lambda: getattr(contract, "years_remaining", None), context='player_profile/_build_header'))
        strip = [team_name]
        if salary:
            strip.append(f"${int(salary):,} / yr")
        if years is not None:
            strip.append(f"{years} yr{'s' if years != 1 else ''} left")
        ct = _contract_type_label(p)
        if ct:
            strip.append(ct)
        self._strip.setText("   \u2022   ".join(strip))

        rights_bits = []
        lg = _league_of(team, p)
        if lg:
            rights_bits.append(f"League: {lg}")
        rt_team = str(safe_call(lambda: getattr(p, "rights_team", ""),
                            "", context='player_profile/_build_header') or "").strip()
        if rt_team:
            rt_type = str(safe_call(lambda: getattr(p, "rights_type", ""),
                                "", context='player_profile/_build_header') or "").strip()
            rt_exp = safe_call(lambda: getattr(p, "rights_expiry_year", 0), 0, context='player_profile/_build_header') or 0
            r = f"Rights: {rt_team}"
            if rt_type:
                r += f" ({rt_type})"
            if rt_exp:
                r += f" thru {rt_exp}"
            rights_bits.append(r)
        self._rights_strip.setText("   \u2022   ".join(rights_bits))
        self._fill_hero_tiles(p)
        self._fill_actions(p, team)

    def _fill_actions(self, p, team):
        clear_layout(self._actions_row)
        mw = self.main_window
        own = team is not None and team is self._user_team()
        from native_ui.widgets.context_menu import EntityContextMenu as ECM
        actions = [
            ("Compare", lambda: ECM._open_compare(mw, p)),
            ("Propose Trade",
             lambda: ECM._open_trade_proposal(mw, player=p)),
            ("Add to Shortlist", lambda: ECM._add_to_shortlist(mw, p)),
            ("Scout Player", lambda: ECM._scout_player(mw, p)),
            ("Physio Report", lambda: ECM._physio_report(mw, p)),
        ]
        if own:
            actions += [
                ("Sign Extension", lambda: ECM._open_contracts(mw, p)),
                ("Add to Trade Block",
                 lambda: ECM._add_trade_block(mw, self.game, p)),
                ("Edit Lines", lambda: mw.show_screen("lines")),
            ]
        else:
            actions.append(
                ("Contract", lambda: ECM._open_contracts(mw, p)))
        for label, fn in actions:
            btn = QPushButton(label)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumHeight(32)
            btn.clicked.connect(lambda _c=False, f=fn: f())
            self._actions_row.addWidget(btn)
        self._actions_row.addStretch()

    def _hero_tile(self, value, label, color):
        tile = QFrame()
        tile.setObjectName("tile")
        tile.setFixedSize(104, 84)
        tile.setStyleSheet(
            f"QFrame#tile {{ background: {TOKENS['surface']};"
            f" border: 1px solid {TOKENS['border_strong']};"
            f" border-top: 4px solid {color}; border-radius: 10px; }}")
        v = QVBoxLayout(tile)
        v.setContentsMargins(6, 6, 6, 6)
        v.setSpacing(0)
        num = QLabel(str(value))
        num.setAlignment(Qt.AlignCenter)
        style_text(num, color, 34, 800, extra="background: transparent;")
        cap = QLabel(label)
        cap.setAlignment(Qt.AlignCenter)
        style_text(cap, "muted", 11, 800,
                   extra="letter-spacing: 1px; background: transparent;")
        v.addWidget(num)
        v.addWidget(cap)
        return tile

    def _fill_hero_tiles(self, p):
        clear_layout(self._hero_tiles)
        from native_ui.widgets.attribute_bar import card_tier_color
        ut = self._user_team()
        ovr = None
        try:
            from scouting_profiles import belief_overall_fail_closed
            ovr = belief_overall_fail_closed(p, team=ut)
        except Exception:
            ovr = None
        if ovr:
            ovr_i = int(round(float(ovr)))
            self._hero_tiles.addWidget(
                self._hero_tile(ovr_i, "OVR", card_tier_color(ovr_i)))
        pot = ""
        try:
            from scouting_profiles import perceived_potential_grade
            pot = perceived_potential_grade(p, team=ut) or ""
        except Exception:
            pot = ""
        if pot:
            self._hero_tiles.addWidget(
                self._hero_tile(pot, "POTENTIAL", TOKENS["gold"]))
        # Role tile: archetype + tier word (belief tier, as the pill).
        arch = str(safe_call(lambda: getattr(p, "archetype", "") or "",
                             "", context='player_profile/hero') or "")
        tier = ""
        try:
            from attribute_composites import talent_tier
            if ovr:
                tier = str(talent_tier(ovr) or "")
        except Exception:
            tier = ""
        role = arch or tier
        if role:
            tile = self._hero_tile(role, tier.upper() if arch and tier
                                   else "ROLE", TOKENS["accent_light"])
            tile.setFixedWidth(150)
            # Archetype words are long; shrink the value font to fit.
            num = tile.findChildren(QLabel)[0]
            style_text(num, TOKENS["accent_light"],
                       20 if len(role) > 9 else 24, 800,
                       extra="background: transparent;")
            num.setWordWrap(True)
            self._hero_tiles.addWidget(tile)

    def _edit_jersey(self, p, user_team):
        cur = safe_call(lambda: int(getattr(p, "jersey_number", 0) or 0), 0, context='player_profile/_edit_jersey')
        name = safe_call(lambda: getattr(p, "full_name", "?"), "?", context='player_profile/_edit_jersey')
        n, ok = modal.get_int(
            self, "Jersey Number",
            f"Number for {name} (current #{cur}).\n"
            f"Retired numbers stay retired; goalie numbers stay with "
            f"goalies; duplicates blocked.",
            cur, 1, 98)
        if not ok or n == cur:
            return
        valid, reason = _jersey_validation(user_team, p, n)
        if not valid:
            modal.warning(self, "Jersey Number", reason)
            return
        try:
            p.jersey_number = n
        except Exception as e:
            modal.warning(self, "Jersey Number",
                                f"Could not set number: {e}")
            return
        self.refresh()

    # -- overview ------------------------------------------------------------------

    def _tab_overview(self, p, team, lay):
        goalie = _is_goalie(p)
        # season stats cards
        st = safe_call(lambda: getattr(p, "stats", None), context='player_profile/_tab_overview')
        if goalie:
            items = [
                ("GP", safe_call(lambda: getattr(st, "games_played", 0), 0, context='player_profile/_tab_overview')),
                ("W", safe_call(lambda: getattr(st, "wins", 0), 0, context='player_profile/_tab_overview')),
                ("SV%", safe_call(lambda: f"{getattr(st, 'save_percentage', 0):.3f}",
                              ".000", context='player_profile/_tab_overview')),
                ("GAA", safe_call(lambda: f"{getattr(st, 'goals_against_average', 0):.2f}",
                              "0.00", context='player_profile/_tab_overview')),
            ]
        else:
            g = safe_call(lambda: getattr(st, "goals", 0), 0, context='player_profile/_tab_overview')
            a = safe_call(lambda: getattr(st, "assists", 0), 0, context='player_profile/_tab_overview')
            items = [
                ("GP", safe_call(lambda: getattr(st, "games_played", 0), 0, context='player_profile/_tab_overview')),
                ("G", g), ("A", a), ("PTS", g + a),
            ]
        # Top row: season stats left, contract right -- one band,
        # no full-width void cards, attributes start higher.
        top = QHBoxLayout()
        top.setSpacing(12)
        left = QVBoxLayout()
        left.setSpacing(4)
        left.addWidget(self._section_title("Season Stats"))
        self._stat_cards(left, items)
        top.addLayout(left, 5)
        self._ov_top = top
        lay.addLayout(top)

        # per-team splits
        try:
            import game_classes as _gc
            splits = safe_call(lambda: list(_gc.current_season_splits(p)),
                           [], context='player_profile/_tab_overview') or []
            splits = [s for s in splits
                      if isinstance(s, dict) and int(s.get("gp", 0) or 0) > 0]
            if len({s.get("team") for s in splits if s.get("team")}) > 1:
                lay.addWidget(self._section_title("Per-Team Splits"))
                for s in splits:
                    lay.addWidget(self._kv(
                        str(s.get("team", "?")),
                        f"{s.get('gp', 0)} GP  {s.get('g', 0)} G  "
                        f"{s.get('a', 0)} A  "
                        f"{int(s.get('g', 0) or 0) + int(s.get('a', 0) or 0)} PTS"))
        except Exception:
            pass

        # contract card (right half of the top band)
        rows = []
        team_name = (safe_call(lambda: getattr(team, "team_name", None), context='player_profile/_tab_overview')
                     or str(safe_call(lambda: getattr(p, "team_name", ""),
                                  "", context='player_profile/_tab_overview') or "Free Agent"))
        rows.append(("Club", team_name))
        lg = _league_of(team, p)
        if lg:
            rows.append(("League", lg))
        c = safe_call(lambda: getattr(p, "contract", None), context='player_profile/_tab_overview')
        if c is not None:
            sal = safe_call(lambda: getattr(c, "salary", 0), 0, context='player_profile/_tab_overview') or 0
            if sal:
                rows.append(("Salary", _fmt_money(sal)))
            yrs = safe_call(lambda: getattr(c, "years_remaining", None), context='player_profile/_tab_overview')
            if yrs is not None:
                rows.append(("Term", f"{yrs} yr{'s' if yrs != 1 else ''} left"))
            ct = _contract_type_label(p)
            if ct:
                rows.append(("Type", ct))
            sb = safe_call(lambda: getattr(c, "signing_bonus", 0), 0, context='player_profile/_tab_overview') or 0
            if sb:
                rows.append(("Signing bonus", _fmt_money(sb)))
            if safe_call(lambda: getattr(c, "two_way", False), False, context='player_profile/_tab_overview'):
                ahl = safe_call(lambda: getattr(c, "ahl_salary", 0), 0, context='player_profile/_tab_overview') or 0
                rows.append(("AHL salary", _fmt_money(ahl) if ahl else "--"))
            clauses = []
            if safe_call(lambda: getattr(c, "no_movement_clause", False), False, context='player_profile/_tab_overview'):
                clauses.append("NMC")
            if safe_call(lambda: getattr(c, "no_trade_clause", False), False, context='player_profile/_tab_overview'):
                clauses.append("NTC")
            mntc = safe_call(lambda: int(getattr(c, "modified_ntc_teams", 0) or 0),
                         0, context='player_profile/_tab_overview')
            if mntc:
                clauses.append(f"M-NTC ({mntc} teams)")
            if clauses:
                rows.append(("Clauses", ", ".join(clauses)))
        rt_team = str(safe_call(lambda: getattr(p, "rights_team", ""),
                            "", context='player_profile/_tab_overview') or "").strip()
        if rt_team:
            rt_type = str(safe_call(lambda: getattr(p, "rights_type", ""),
                                "", context='player_profile/_tab_overview') or "").strip()
            rt_exp = safe_call(lambda: getattr(p, "rights_expiry_year", 0), 0, context='player_profile/_tab_overview') or 0
            r = rt_team
            if rt_type:
                r += f" ({rt_type})"
            if rt_exp:
                r += f" -- thru {rt_exp}"
            rows.append(("Rights", r))
        dy = safe_call(lambda: getattr(p, "draft_year", None), context='player_profile/_tab_overview')
        dp = str(safe_call(lambda: getattr(p, "draft_position", ""),
                       "", context='player_profile/_tab_overview') or "").strip()
        if dy or dp:
            rows.append(("Drafted", f"{dy or '?'} {dp}".strip()))
        if not rows:
            rows.append(("Contract", "No contract on file"))
        panel = QFrame()
        panel.setObjectName("tile")
        pv = QVBoxLayout(panel)
        pv.setContentsMargins(16, 8, 16, 10)
        pv.setSpacing(3)
        pv.addWidget(self._section_title("Contract"))
        cgrid = QGridLayout()
        cgrid.setHorizontalSpacing(22)
        cgrid.setVerticalSpacing(2)
        for i, (k, v) in enumerate(rows):
            cgrid.addWidget(self._kv(k, v), i // 3, i % 3)
        pv.addLayout(cgrid)
        pv.addStretch()
        self._ov_top.addWidget(panel, 4)

        # Composite ratings as the user club perceives them (pass-2
        # lane C): own players exact; others through the scout's
        # perceived attributes, so the relative shape is belief shape.
        # The old scalar shift of true composites preserved exact true
        # gaps. No scout/failure -> no bars (fail closed, never truth).
        _ut = self._user_team()
        _show_comp = composites_visible(self.game)
        _belief_delta = 0.0
        try:
            from scouting_profiles import belief_confidence as _bconf
            _belief_delta = 0.0 if _bconf(p, _ut) >= 0.999 else 1.0
        except Exception:
            _belief_delta = 1.0
        try:
            import scout_perception as _spc
            comp = (_spc.perceived_composites_for_team(p, _ut)
                    if _show_comp else {})
            labels = _GOALIE_COMPOSITES if goalie else _SKATER_COMPOSITES
            bars = []
            for key, label in labels:
                if key in comp:
                    bars.append((label, _to100(comp[key])))
            if bars:
                panel = QFrame()
                panel.setObjectName("tile")
                pv = QVBoxLayout(panel)
                pv.setContentsMargins(16, 8, 16, 8)
                pv.setSpacing(2)
                pv.addWidget(self._section_title(
                    "Composite Ratings  \u00b7  bar scale 40\u2013100"))
                bgrid = QGridLayout()
                bgrid.setHorizontalSpacing(36)
                bgrid.setVerticalSpacing(2)
                for i, (label, val) in enumerate(bars):
                    bgrid.addWidget(AttributeBar(label, val, card=True),
                                    i // 4, i % 4)
                for c in range(4):
                    bgrid.setColumnStretch(c, 1)
                pv.addLayout(bgrid)
                lay.addWidget(panel)
        except Exception:
            pass

        # attribute groups: three dense columns side by side
        # (Technical | Mental | Physical), thin bars -- every
        # attribute visible at once, no scrolling (EHM card).
        lay.addWidget(self._section_title(
            ("Attributes" if _belief_delta == 0.0
             else "Attributes (scout belief)")
            + "  \u00b7  bar scale 40\u2013100"))
        groups = [("Technical", _GOALIE_TECHNICAL if goalie else _SKATER_TECHNICAL),
                  ("Mental", _GOALIE_MENTAL if goalie else _SKATER_MENTAL),
                  ("Physical", _GOALIE_PHYSICAL if goalie else _SKATER_PHYSICAL)]
        from native_ui.widgets.attribute_bar import card_tier_color
        cols = QHBoxLayout()
        cols.setSpacing(12)
        _all_vals = []
        for gname, attrs in groups:
            vals = []
            for label, field in attrs:
                # Lane E: displayed_attribute = JPA belief for
                # non-own players, exact for own (fog of war).
                val = safe_call(
                    lambda f=field: __import__(
                        "scouting_profiles").displayed_attribute(
                            p, f, _ut),
                    None, context='player_profile/_tab_overview')
                if val is None:
                    continue
                _flavour = field in _UNSCALED_FLAVOUR_ATTRS[
                    "goalie" if goalie else "skater"]
                vals.append((label + (" \u25e6" if _flavour else ""),
                             _to100(val)))
            _all_vals.extend(vals)
            panel = QFrame()
            panel.setObjectName("tile")
            col = QVBoxLayout(panel)
            col.setContentsMargins(16, 8, 16, 8)
            col.setSpacing(1)
            head = QHBoxLayout()
            sub = QLabel(gname.upper())
            style_text(sub, "accent_light", 15, 800, extra="letter-spacing: 1px; background: transparent;")
            head.addWidget(sub)
            head.addStretch()
            if vals:
                avg = round(sum(v for _, v in vals) / len(vals))
                avg_lab = QLabel(f"avg {avg}")
                style_text(avg_lab, card_tier_color(avg), 16, 800,
                           extra="background: transparent;")
                head.addWidget(avg_lab)
            col.addLayout(head)
            for label, v100 in vals:
                col.addWidget(AttributeBar(label, v100, card=True))
            col.addStretch()
            if vals:
                hi = max(vals, key=lambda kv: kv[1])
                lo = min(vals, key=lambda kv: kv[1])
                foot = QLabel(f"Top {hi[0]} {hi[1]}   \u00b7   "
                              f"Low {lo[0]} {lo[1]}")
                style_text(foot, "muted", 12, 700,
                           extra="background: transparent;")
                col.addWidget(foot)
            cols.addWidget(panel, 1)
        lay.addLayout(cols, 1)
        if _all_vals:
            ranked = sorted(_all_vals, key=lambda kv: kv[1],
                            reverse=True)
            top = "   ".join(f"{n} {v}" for n, v in ranked[:5])
            bot = "   ".join(f"{n} {v}" for n, v in ranked[-5:][::-1])
            tile = QFrame()
            tile.setObjectName("tile")
            tv = QHBoxLayout(tile)
            tv.setContentsMargins(16, 6, 16, 6)
            tv.setSpacing(28)
            for title, body, color in (
                    ("STRENGTHS", top, TOKENS["good_light"]),
                    ("WATCH", bot, TOKENS["danger_light"])):
                lab = QLabel(f"<span style='color:{color}'><b>{title}</b></span>"
                             f"  <b>{body}</b>")
                style_text(lab, "text_strong", 14, 700,
                           extra="background: transparent;")
                tv.addWidget(lab, 1)
            lay.addWidget(tile)
        _note = QLabel("\u25e6 flavour attribute: not quality-scaled "
                       "by generation; treat as personality, not skill.")
        style_text(_note, "faint", 10, None,
                   extra="background: transparent;")
        lay.addWidget(_note)

    # -- health --------------------------------------------------------------------

    def _tab_health(self, p, team, lay):
        own = self._is_own(p)
        try:
            import condition_ui as _cu
        except Exception:
            _cu = None
        cond = safe_call(lambda: _cu.get_condition(p), None,
                         context='player_profile/_tab_health') if _cu else None
        energy = safe_call(lambda: float(getattr(p, "game_energy")),
                           None, context='player_profile/_tab_health')
        injured = bool(safe_call(lambda: getattr(p, "is_injured", False),
                                 False, context='player_profile/_tab_health'))
        status = safe_call(lambda: _cu.injury_status(p),
                           context='player_profile/_tab_health') if _cu else None
        try:
            from scouting_profiles import displayed_attribute as _dattr
            prone = int(round(_dattr(p, "injury_proneness",
                                     self._user_team())))
        except Exception:
            prone = 50
        dur = max(0, min(100, 100 - prone))
        dlab = ("Durable" if prone <= 25 else
                "Average" if prone <= 55 else "Fragile")
        missed = safe_call(lambda: int(getattr(p, "career_games_missed", 0)
                                       or 0), 0,
                           context='player_profile/_tab_health')
        self._hero_row(lay, [
            ("INJURED" if injured else "HEALTHY", "Status",
             TOKENS["danger"] if injured else TOKENS["good"]),
            (f"{cond:.0f}" if own and cond is not None else "—",
             "Condition" if own else "Condition (club-internal)",
             TOKENS["accent_light"]),
            (f"{energy:.0f}" if own and energy is not None else "—",
             "Game energy" if own else "Energy (club-internal)",
             TOKENS["accent_light"]),
            (dlab, "Durability read", TOKENS["warn2"]),
            (str(missed), "Career games missed", TOKENS["text_strong"]),
        ])
        # Medical panel
        med, mv = self._panel(
            "Medical Status",
            "Exact condition and energy are club-internal; other clubs "
            "only see availability." if not own else
            "Wear-and-tear across the schedule, plus tonight's energy.")
        if injured:
            lab = QLabel(f"\U0001F691 {status or 'Injured'}")
            style_text(lab, "danger", 15, 800,
                       extra="background: transparent;")
            mv.addWidget(lab)
            itype = str(safe_call(lambda: getattr(p, "injury_type", "Injured"),
                                  "Injured",
                                  context='player_profile/_tab_health')
                        or "Injured").strip() or "Injured"
            n = safe_call(lambda: int(getattr(
                p, "games_remaining_injured", 0) or 0), 0,
                context='player_profile/_tab_health')
            rows = [("Injury", itype), ("Games remaining", str(n))]
            last_inj = safe_call(lambda: str(getattr(p, "last_injury", "")
                                             or ""), "",
                                 context='player_profile/_tab_health')
            if last_inj and last_inj != "None":
                rows.append(("Region", last_inj))
            ir = str(safe_call(lambda: getattr(p, "ir_status", "") or "",
                               "", context='player_profile/_tab_health'))
            if ir and ir != "None":
                rows.append(("Reserve list", ir))
                placed = str(safe_call(
                    lambda: getattr(p, "ir_placed_date", "") or "", "",
                    context='player_profile/_tab_health'))
                if placed:
                    rows.append(("Placed on IR", placed))
            self._kv_rows(mv, rows)
            if "concussion" in itype.lower():
                warn = QLabel("\u26a0 Concussion protocol — no return "
                              "until cleared, whatever the games count says.")
                style_text(warn, "warn2", 12, 700,
                           extra="background: transparent;")
                warn.setWordWrap(True)
                mv.addWidget(warn)
        else:
            lab = QLabel("\u2705 Healthy — available for selection")
            style_text(lab, "good", 15, 800,
                       extra="background: transparent;")
            mv.addWidget(lab)
        susp = safe_call(lambda: int(getattr(
            p, "suspension_games_remaining", 0) or 0), 0,
            context='player_profile/_tab_health')
        if susp:
            reason = str(safe_call(
                lambda: getattr(p, "suspension_reason", "") or "", "",
                context='player_profile/_tab_health'))
            self._kv_rows(mv, [("Suspended",
                                f"{susp} game(s)" +
                                (f" — {reason}" if reason else ""))])
        if own and cond is not None:
            mv.addWidget(AttributeBar("Condition", int(round(cond)),
                                      card=True))
            if _cu is not None:
                self._kv_rows(mv, [("Condition read",
                                    safe_call(lambda: _cu.condition_label(
                                        cond), "",
                                        context='player_profile/_tab_health'))])
        if own and energy is not None:
            mv.addWidget(AttributeBar("Game energy", int(round(energy)),
                                      card=True))
        if not own:
            self._empty_state(
                mv, "His club's exact condition and energy numbers "
                    "aren't scouted — you see whether he dresses, not "
                    "how worn down he is.",
                "watch his ice time and whether he sits back-to-backs; "
                "that is the public tell.")
        self._finish_panel(mv, "Condition rebuilds with rest days and "
                               "drops with heavy minutes; energy is the "
                               "per-game pool.")
        # Durability panel (belief bars)
        durp, dv = self._panel(
            "Durability & Body",
            "Scout belief for other clubs; exact for your own players.")
        dv.addWidget(AttributeBar("Durability", dur, card=True))
        for label, field in (("Stamina", "stamina"),
                             ("Endurance", "endurance"),
                             ("Strength", "strength"),
                             ("Balance", "balance"),
                             ("Agility", "agility"),
                             ("Speed", "speed"),
                             ("Checking", "checking")):
            bar = self._belief_bar(p, label, field)
            if bar is not None:
                dv.addWidget(bar)
        self._kv_rows(dv, [
            ("Height", safe_call(lambda: getattr(p, "height", ""), "",
                                 context='player_profile/_tab_health')),
            ("Weight", (f"{p.weight} lb" if safe_call(
                lambda: getattr(p, "weight", None), None,
                context='player_profile/_tab_health') else "")),
            ("Age", str(safe_call(lambda: getattr(p, "age", "?"), "?",
                                  context='player_profile/_tab_health'))),
        ])
        self._finish_panel(dv, "Durability is the inverse of the scouted "
                               "injury-proneness read — a tendency, "
                               "not a promise.")
        # History / availability panel
        hist, hv = self._panel("Injury History & Availability")
        last_inj = safe_call(lambda: str(getattr(p, "last_injury", "") or ""),
                             "", context='player_profile/_tab_health')
        inj_type = safe_call(lambda: str(getattr(p, "injury_type", "") or ""),
                             "", context='player_profile/_tab_health')
        if last_inj and last_inj != "None":
            bits = inj_type if inj_type and inj_type != "None" else "Injury"
            self._kv_rows(hv, [("Last injury", f"{bits} ({last_inj})")])
        elif not injured:
            self._empty_state(
                hv, "No recorded injuries on file for this player.",
                "nothing to manage — recheck here after any game he "
                "leaves early.")
        rows = [("Career games missed", str(missed)),
                ("Days missed", str(safe_call(
                    lambda: int(getattr(p, "days_missed", 0) or 0), 0,
                    context='player_profile/_tab_health')))]
        if hasattr(p, "career_concussions"):
            rows.append(("Career concussions",
                         str(int(getattr(p, "career_concussions", 0) or 0))))
        st = safe_call(lambda: getattr(p, "stats", None),
                       context='player_profile/_tab_health')
        gp = safe_call(lambda: int(getattr(st, "games_played", 0) or 0), 0,
                       context='player_profile/_tab_health')
        rows.append(("Games played this season", str(gp)))
        rows.append(("Squad status", str(safe_call(
            lambda: getattr(p, "squad_status", "") or "", "",
            context='player_profile/_tab_health'))))
        self._kv_rows(hv, rows)
        # Teammates on the shelf (public availability)
        roster = safe_call(lambda: list(getattr(team, "roster", []) or []),
                           [], context='player_profile/_tab_health') or []
        hurt = [q for q in roster if q is not p and safe_call(
            lambda q=q: bool(getattr(q, "is_injured", False)), False,
            context='player_profile/_tab_health')]
        if hurt:
            hv.addWidget(self._section_title("Also on the shelf"))
            for q in hurt[:6]:
                n = safe_call(lambda q=q: int(getattr(
                    q, "games_remaining_injured", 0) or 0), 0,
                    context='player_profile/_tab_health')
                hv.addWidget(self._person_row(
                    q, f"{n} game(s) out" if n else "out"))
        hist_seasons = safe_call(
            lambda: list(getattr(p, "season_history", []) or []), [],
            context='player_profile/_tab_health') or []
        avail = [h for h in hist_seasons if isinstance(h, dict)
                 and int(h.get("gp", 0) or 0) > 0]
        if avail:
            hv.addWidget(self._section_title("Availability by Season"))
            for h in avail[-5:]:
                hv.addWidget(AttributeBar(
                    _history_season_label(h.get("season")),
                    min(100, int(round(int(h.get("gp", 0) or 0)
                                       / 82 * 100))), card=True))
            hv.addWidget(self._note(
                "Bar is share of an 82-game season dressed."))
        self._finish_panel(hv, "Games missed is career-to-date; it is "
                               "the honest price of his availability.")
        self._cols(lay, [(med, 1), (durp, 1), (hist, 1)])
        self._read_strip(
            lay, "Medical read",
            (f"Out now — {status or 'injured'}. Plan the lineup "
             f"without him until the games-remaining count clears."
             if injured else
             "Available for selection. "
             + (f"Condition {cond:.0f} and energy {energy:.0f} — "
                f"watch both on back-to-backs. "
                if own and cond is not None and energy is not None
                else "Exact wear is club-internal. "))
            + f"Durability read is {dlab.lower()} with {missed} "
              f"career games missed — that history is the price "
              f"tag on his availability.")

    # -- analytics -------------------------------------------------------------------

    def _basic_analytics(self, p, goalie):
        gp = safe_call(lambda: int(getattr(p, "games_played", 0) or 0), 0, context='player_profile/_basic_analytics') or 1
        if goalie:
            w = safe_call(lambda: int(getattr(p, "wins", 0) or 0), 0, context='player_profile/_basic_analytics')
            sv = safe_call(lambda: float(getattr(p, "save_pct", 0) or 0), 0, context='player_profile/_basic_analytics')
            gaa = safe_call(lambda: float(getattr(p, "gaa", 0) or 0), 0, context='player_profile/_basic_analytics')
            return [("Goaltending -- Basic",
                     [("Wins", str(w), ""), ("Save %", f"{sv:.3f}", ""),
                      ("GAA", f"{gaa:.2f}", "")])]
        g = safe_call(lambda: int(getattr(p, "goals", 0) or 0), 0, context='player_profile/_basic_analytics')
        a = safe_call(lambda: int(getattr(p, "assists", 0) or 0), 0, context='player_profile/_basic_analytics')
        sog = safe_call(lambda: int(getattr(p, "shots", 0) or 0), 0, context='player_profile/_basic_analytics')
        return [("Offense -- Basic",
                 [("Goals / game", f"{g / gp:.2f}", ""),
                  ("Points / game", f"{(g + a) / gp:.2f}", ""),
                  ("Shooting %", f"{(g / sog * 100) if sog else 0:.1f}%", ""),
                  ("Shots", str(sog), "")])]

    def _tab_analytics(self, p, team, lay):
        goalie = _is_goalie(p)
        sections = None
        lens_info = ""
        try:
            import advanced_metrics as am
            import dataclasses as _dc
            lens = None
            user_team = self._user_team() or team
            date_str = str(safe_call(lambda: getattr(self.game,
                                                 "current_date", ""), "", context='player_profile/_tab_analytics'))
            try:
                if user_team is not None:
                    lens = (am.display_goalie_metrics(p, user_team, date_str)
                            if goalie
                            else am.display_skater_metrics(p, user_team,
                                                           date_str))
            except Exception:
                lens = None

            def _val(field, fallback):
                try:
                    if lens is not None and field in lens.values:
                        return lens.values[field]
                except Exception:
                    pass
                return fallback

            def _with_ci(field, text, pct100=False):
                try:
                    if lens is not None and field in lens.ci:
                        ci = lens.ci[field]
                        if text.rstrip().endswith("%"):
                            return (f"{text} ±{ci:.1f} pts" if pct100
                                    else f"{text} ±{ci * 100:.1f} pts")
                        return f"{text} ±{ci:.1f}"
                except Exception:
                    pass
                return text

            def _gloss(key):
                return safe_call(lambda: am.GLOSSARY.get(key, ""), "", context='player_profile/_gloss')

            if lens is not None:
                lens_info = (f"{safe_call(lambda: lens.tier, '', context='player_profile/_tab_analytics')}  "
                             f"as of {safe_call(lambda: lens.as_of, '', context='player_profile/_tab_analytics')}")
            if goalie:
                m = _dc.asdict(am.goalie_advanced(p))
                sections = [
                    ("Goaltending -- Above Expected", [
                        ("GSAx", _with_ci("gsax",
                                          f"{_val('gsax', m['gsax']):+.1f}"),
                         _gloss("GSAx")),
                        ("GSAA", f"{_val('gsaa', m['gsaa']):+.1f}",
                         _gloss("GSAA")),
                        ("High-danger SV%",
                         _with_ci("hdsv_pct",
                                   f"{_val('hdsv_pct', m['hdsv_pct']):.3f}"),
                         _gloss("HDSV%")),
                        ("Quality-start %",
                         _with_ci("qs_pct",
                                   f"{_val('qs_pct', m['qs_pct']):.1%}"),
                         _gloss("QS%")),
                    ]),
                    ("Workload", [
                        ("Save %", f"{_val('sv_pct', m['sv_pct']):.3f}", ""),
                        ("GAA", f"{_val('gaa', m['gaa']):.2f}", ""),
                        ("Shots against / 60",
                         f"{_val('sa_per60', m['sa_per60']):.1f}", ""),
                    ]),
                ]
            else:
                m = _dc.asdict(am.skater_advanced(p))
                sections = [
                    ("Offense -- Finishing & Creation", [
                        ("Shooting %",
                         f"{_val('sh_pct', m['sh_pct']):.1f}%",
                         _gloss("SH%")),
                        ("Individual xG",
                         _with_ci("ixg", f"{_val('ixg', m['ixg']):.1f}"),
                         _gloss("ixG")),
                        ("Goals / 60",
                         f"{_val('g_per60', m['g_per60']):.2f}", ""),
                        ("Points / 60",
                         f"{_val('p_per60', m['p_per60']):.2f}",
                         _gloss("P/60")),
                        ("Game Score",
                         f"{_val('game_score', m['game_score']):.1f}",
                         _gloss("Game Score")),
                    ]),
                    ("Possession -- Driving Play", [
                        ("Corsi %",
                         _with_ci("cf_pct",
                                   f"{_val('cf_pct', m['cf_pct']):.1f}%", True),
                         _gloss("CF%")),
                        ("Fenwick %",
                         _with_ci("ff_pct",
                                   f"{_val('ff_pct', m['ff_pct']):.1f}%", True),
                         _gloss("FF%")),
                        ("Expected-goal share",
                         _with_ci("xgf_pct",
                                   f"{_val('xgf_pct', m['xgf_pct']):.1f}%",
                                   True),
                         _gloss("xGF%")),
                        ("Offensive-zone starts",
                         _with_ci("oz_pct",
                                   f"{_val('oz_pct', m['oz_pct']):.1f}%", True),
                         _gloss("OZ%")),
                    ]),
                    ("Defense & Luck", [
                        ("PDO",
                         _with_ci("pdo", f"{_val('pdo', m['pdo']):.3f}"),
                         _gloss("PDO")),
                        ("Hits", str(int(_val("hits", m["hits"]))), ""),
                        ("Blocked shots",
                         str(int(_val("blocks", m["blocks"]))), ""),
                    ]),
                ]
        except Exception:
            sections = None
        if not sections:
            sections = self._basic_analytics(p, goalie)
        st = safe_call(lambda: getattr(p, "stats", None),
                       context='player_profile/_tab_analytics')
        gp = safe_call(lambda: int(getattr(st, "games_played", 0) or 0), 0,
                       context='player_profile/_tab_analytics')
        grades = [float(g) for g in (safe_call(
            lambda: list(getattr(p, "recent_game_grades", []) or []), [],
            context='player_profile/_tab_analytics') or [])
            if isinstance(g, (int, float))]
        if goalie:
            hero = [(str(gp), "Games", TOKENS["text_strong"]),
                    (str(safe_call(lambda: int(getattr(st, "wins", 0) or 0),
                                   0, context='player_profile/_tab_analytics')),
                     "Wins", TOKENS["good"]),
                    (f"{safe_call(lambda: float(getattr(st, 'save_percentage', 0) or 0), 0, context='player_profile/_tab_analytics'):.3f}",
                     "Save %", TOKENS["accent_light"]),
                    (f"{safe_call(lambda: float(getattr(st, 'goals_against_avg', getattr(st, 'goals_against_average', 0)) or 0), 0, context='player_profile/_tab_analytics'):.2f}",
                     "GAA", TOKENS["warn2"])]
        else:
            g = safe_call(lambda: int(getattr(st, "goals", 0) or 0), 0,
                          context='player_profile/_tab_analytics')
            a = safe_call(lambda: int(getattr(st, "assists", 0) or 0), 0,
                          context='player_profile/_tab_analytics')
            hero = [(str(gp), "Games", TOKENS["text_strong"]),
                    (str(g), "Goals", TOKENS["good"]),
                    (str(a), "Assists", TOKENS["accent_light"]),
                    (str(g + a), "Points", TOKENS["warn2"])]
        hero.append((f"{sum(grades[-10:]) / len(grades[-10:]):.0f}"
                     if grades else "—",
                     "Form (last 10 grades)", TOKENS["accent_light"]))
        self._hero_row(lay, hero)
        if lens_info:
            lay.addWidget(self._note(
                f"Analytics lens: {lens_info}. ± is the honest "
                f"uncertainty from your department's tier — a thin "
                f"department sees a blurrier player."))
        panels = []
        for title, rows in sections:
            frame, v = self._panel(title.replace("--", "—"))
            for k, val, gloss in rows:
                mrow = QHBoxLayout()
                klab = QLabel(str(k))
                style_text(klab, "muted", 13, None,
                           extra="background: transparent;")
                mrow.addWidget(klab, 1)
                vlab = QLabel(str(val))
                style_text(vlab, "text_strong", 16, 800,
                           extra="background: transparent;")
                mrow.addWidget(vlab)
                v.addLayout(mrow)
                if gloss:
                    gl = QLabel(str(gloss))
                    style_text(gl, "faint", 11, None,
                               extra="background: transparent;")
                    gl.setWordWrap(True)
                    v.addWidget(gl)
            self._finish_panel(v)
            panels.append((frame, 1))
        # Form & counting panel fills the last column / bottom.
        form, fv = self._panel("Form & Season Line")
        if grades:
            fv.addWidget(AttributeBar(
                "Last 5", int(round(sum(grades[-5:]) / len(grades[-5:]))),
                card=True))
            fv.addWidget(AttributeBar(
                "Last 10",
                int(round(sum(grades[-10:]) / len(grades[-10:]))),
                card=True))
            self._kv_rows(fv, [("Recent grades",
                                " · ".join(f"{g:.0f}" for g in grades[-10:]))])
        else:
            self._empty_state(
                fv, "No graded games yet this season — form needs "
                    "actual shifts to grade.",
                "check back after he dresses; grades land every game "
                "he plays.")
        mesh = safe_call(lambda: float(getattr(p, "mesh_form", 0) or 0), 0,
                         context='player_profile/_tab_analytics')
        rows = []
        if mesh:
            rows.append(("Heat", f"{mesh:+.2f} "
                                 f"({'hot' if mesh > 0 else 'cold'})"))
        streak = safe_call(lambda: int(getattr(
            p, "current_point_streak", 0) or 0), 0,
            context='player_profile/_tab_analytics')
        if streak:
            rows.append(("Point streak", f"{streak} game(s)"))
        if not goalie:
            rows += [
                ("Plus/minus", f"{safe_call(lambda: int(getattr(st, 'plus_minus', 0) or 0), 0, context='player_profile/_tab_analytics'):+d}"),
                ("Shots", str(safe_call(lambda: int(getattr(st, 'shots', 0) or 0), 0, context='player_profile/_tab_analytics'))),
                ("Hits", str(safe_call(lambda: int(getattr(st, 'hits', 0) or 0), 0, context='player_profile/_tab_analytics'))),
                ("Blocked shots", str(safe_call(lambda: int(getattr(st, 'blocked_shots', 0) or 0), 0, context='player_profile/_tab_analytics'))),
                ("PIM", str(safe_call(lambda: int(getattr(st, 'penalties_in_minutes', 0) or 0), 0, context='player_profile/_tab_analytics'))),
            ]
            toi = str(safe_call(lambda: getattr(p, "avg_toi", "") or "", "",
                                context='player_profile/_tab_analytics'))
            if toi and toi != "0:00":
                rows.append(("Avg ice time", toi))
        else:
            rows += [
                ("Shutouts", str(safe_call(lambda: int(getattr(st, 'shutouts', 0) or 0), 0, context='player_profile/_tab_analytics'))),
                ("Shots against", str(safe_call(lambda: int(getattr(st, 'shots_against', 0) or 0), 0, context='player_profile/_tab_analytics'))),
                ("Saves", str(safe_call(lambda: int(getattr(st, 'saves', 0) or 0), 0, context='player_profile/_tab_analytics'))),
            ]
        self._kv_rows(fv, rows)
        # Shot tracking (real tracked games only)
        shots = []
        try:
            pid = getattr(p, "id", None)
            pname = safe_call(lambda: getattr(p, "full_name", ""), "",
                              context='player_profile/_tab_analytics') or ""
            games = list(safe_call(lambda: getattr(
                team, "analytics_games", None) or [], [],
                context='player_profile/_tab_analytics') or [])
            for rec in games:
                if not isinstance(rec, dict):
                    continue
                for s in (rec.get("shots") or []):
                    if isinstance(s, dict) and (
                            (pid is not None and s.get("shooter_id") == pid)
                            or (pname and s.get("shooter") == pname)):
                        shots.append(s)
            if shots:
                n_goals = sum(1 for s in shots if str(
                    s.get("outcome", "")).lower() == "goal")
                tot_xg = sum(float(s.get("xg", 0) or 0) for s in shots)
                fv.addWidget(self._section_title("Shot Tracking"))
                self._kv_rows(fv, [
                    ("Tracked shots", f"{len(shots)} in last "
                                      f"{len(games)} tracked games"),
                    ("Tracked goals / xG", f"{n_goals} / {tot_xg:.1f}")])
            else:
                fv.addWidget(self._note(
                    "No shot-tracking rows for him yet — tracking only "
                    "covers watched/simmed games with shot records. "
                    "Watch a game to start his map."))
        except Exception:
            pass
        self._finish_panel(fv, "Form is graded performance, not rating: "
                               "a depth player can be in great form.")
        panels.append((form, 1))
        self._cols(lay, panels)
        self._read_strip(
            lay, "Analytics read",
            f"{gp} games this season"
            + (f", form {sum(grades[-10:]) / len(grades[-10:]):.0f} "
               f"over his last {len(grades[-10:])} graded games. "
               if grades else
               ", no graded form yet — small samples lie. ")
            + "Modeled shares (Corsi/xG/PDO) are estimates with the "
              "± shown; counting stats are observed. Trust the "
              "direction, not the decimal.")

    # -- personality ------------------------------------------------------------------

    def _tab_personality(self, p, team, lay):
        own = self._is_own(p)
        try:
            import reputation_system as rs
            rs.ensure_reputation_fields(p)
        except Exception:
            rs = None
        try:
            import player_decision as _pd
            _pd.ensure_decision_fields(p)
        except Exception:
            pass
        att = safe_call(lambda: rs.describe_attitude(p), None,
                        context='player_profile/_tab_personality') if rs else None
        ff = (safe_call(lambda: rs.fan_favourite_score(p, team), {},
                        context='player_profile/_tab_personality') or {}
              if rs else {})
        amb_labels = {"cup": "Stanley Cup", "money": "Money",
                      "ice_time": "Ice Time", "stability": "Stability",
                      "home": "Hometown"}
        amb = amb_labels.get(safe_call(
            lambda: getattr(p, "ambition", ""), "",
            context='player_profile/_tab_personality') or "", "")
        self._hero_row(lay, [
            (att or "—", "Attitude", TOKENS["accent_light"]),
            (str(ff.get("tier") or "—"), "Fan favourite",
             TOKENS["warn2"]),
            (amb or "—", "Ambition", TOKENS["good"]),
            (str(safe_call(lambda: getattr(p, "squad_status", "") or "—",
                           "—", context='player_profile/_tab_personality')),
             "Squad status", TOKENS["text_strong"]),
        ])
        # State panel: exact internal state is own-club only.
        state, sv = self._panel(
            "State of Mind",
            "Your room, your numbers." if own else
            "Internal state isn't scouted — this is the public read.")
        if own:
            for label, field in (("Morale", "morale"),
                                 ("Happiness", "happiness"),
                                 ("Loyalty", "loyalty")):
                val = safe_call(lambda f=field: getattr(p, f, None), None,
                                context='player_profile/_tab_personality')
                if val is not None:
                    sv.addWidget(AttributeBar(label, _to100(val),
                                              card=True))
            concern = safe_call(lambda: int(getattr(
                p, "playing_time_concern", 0) or 0), 0,
                context='player_profile/_tab_personality')
            rows = [("Ice-time concern", f"{concern}/100")]
            if safe_call(lambda: bool(getattr(p, "transfer_requested",
                                              False)), False,
                         context='player_profile/_tab_personality'):
                rows.append(("Transfer", "HAS ASKED OUT"))
            promise = str(safe_call(lambda: getattr(p, "promise_made", "")
                                    or "", "",
                                    context='player_profile/_tab_personality'))
            if promise:
                rows.append(("Promise made", promise.replace("_", " ")))
            chat = str(safe_call(lambda: getattr(p, "last_chat", "") or "",
                                 "",
                                 context='player_profile/_tab_personality'))
            if chat:
                rows.append(("Last private chat", chat))
            self._kv_rows(sv, rows)
        else:
            self._empty_state(
                sv, "Morale, happiness and loyalty live inside his "
                    "club. Your scouts see the attitude and reputation "
                    "on the right — not his private state.",
                "if you acquire him, this panel fills in on day one; "
                "until then, price the uncertainty in.")
        self._finish_panel(sv, "Morale moves with results, role and ice "
                               "time; loyalty is how hard he is to pry "
                               "loose.")
        # Character panel (belief bars)
        char, cv = self._panel(
            "Character",
            "Scout belief for other clubs; exact for your own.")
        for label, field in (("Leadership", "leadership"),
                             ("Determination", "determination"),
                             ("Teamwork", "teamwork"),
                             ("Discipline", "discipline"),
                             ("Composure", "composure"),
                             ("Work Ethic", "work_ethic"),
                             ("Coachability", "coachability"),
                             ("Adaptability", "adaptability"),
                             ("Consistency", "consistency"),
                             ("Big Games", "important_matches"),
                             ("Confidence", "confidence"),
                             ("Focus", "focus")):
            bar = self._belief_bar(p, label, field)
            if bar is not None:
                cv.addWidget(bar)
        traits = [str(t).replace("_", " ").title() for t in (safe_call(
            lambda: list(getattr(p, "traits", []) or []), [],
            context='player_profile/_tab_personality') or [])]
        if traits:
            self._kv_rows(cv, [("Traits", " · ".join(traits))])
        self._finish_panel(cv, "Character is what the room feels on a "
                               "losing streak, not what the card says "
                               "in October.")
        # Public profile panel
        pub, pv = self._panel("Public Profile")
        if rs is not None:
            summ = safe_call(lambda: rs.reputation_summary(p), {},
                             context='player_profile/_tab_personality') or {}
            self._kv_rows(pv, [
                ("Reputation", f"{summ.get('reputation', '—')}/100 · "
                               f"{summ.get('reputation_tier', '')}"),
                ("Controversy", f"{summ.get('controversy', '—')}/100 · "
                                f"{summ.get('controversy_tier', '')}"),
                ("Media heat", f"{summ.get('media_heat', '—')}/100"),
                ("Social group", str(summ.get("social_group", "") or "")),
            ])
            for _lab, _key in (("Reputation", "reputation"),
                               ("Controversy", "controversy"),
                               ("Media heat", "media_heat")):
                _v = summ.get(_key)
                if isinstance(_v, (int, float)):
                    pv.addWidget(AttributeBar(
                        _lab, max(0, min(100, int(round(_v)))),
                        card=True))
            impact = summ.get("locker_room_impact")
            if isinstance(impact, (int, float)):
                pv.addWidget(AttributeBar(
                    "Room impact", max(0, min(100, int(round(
                        50 + impact * 50)))), card=True))
        reasons = safe_call(lambda: list(ff.get("reasons", []) or []), [],
                            context='player_profile/_tab_personality') or []
        if reasons:
            pv.addWidget(self._section_title("Why Fans Care"))
            for r in reasons[:5]:
                pv.addWidget(self._kv("•", str(r)))
        else:
            self._empty_state(
                pv, "Fans haven't attached to him yet — no production, "
                    "tenure or moment on file to love.",
                "goals, a Cup run or simply staying put builds it; "
                "this fills in as reasons land.")
        clutch = [str(t).replace("_", " ").title() for t in (safe_call(
            lambda: list(getattr(p, "clutch_tags", []) or []), [],
            context='player_profile/_tab_personality') or [])]
        if clutch:
            self._kv_rows(pv, [("Clutch tags", " · ".join(clutch))])
        self._finish_panel(pv, "Reputation is a ratchet: it climbs with "
                               "winning and barely comes back down.")
        self._cols(lay, [(state, 1), (char, 1), (pub, 1)])
        self._read_strip(
            lay, "Personality read",
            f"{att or 'Attitude unread'}"
            + (f", playing for {amb.lower()}" if amb else "")
            + f", fans see a {str(ff.get('tier') or 'unknown').lower()}. "
            + ("His state numbers are yours to manage — ice time, "
               "role and honest chats move them."
               if own else
               "His private state stays in his room; you are "
               "pricing the public version of him."))

    # -- scout -------------------------------------------------------------------------

    def _tab_scout(self, p, team, lay):
        own = self._is_own(p)
        # Readiness is an internal call-up tool (true-overall based):
        # own organisation only, never a leak on other clubs' players.
        score = base = None
        deltas = []
        if own:
            try:
                import prospect_development as pd
                base = pd.callup_readiness(p)
                score, deltas = pd.situational_readiness(
                    p, self._user_team())
            except Exception:
                score = base = None
        pot_text = ""
        try:
            from .fog_display import pot_band
            pot_text = pot_band(p, self._user_team())[0]
        except Exception:
            pot_text = str(safe_call(
                lambda: getattr(p, "potential_grade", "") or "—", "—",
                context='player_profile/_tab_scout'))
        scout = report = None
        try:
            import scout_perception as _sp
            scout, report = _sp.resolve_tab_scout(self._user_team(), p)
        except Exception:
            _sp = None
        viewings = safe_call(lambda: int(getattr(report, "viewings", 0)
                                         or 0), 0,
                             context='player_profile/_tab_scout') if report else 0
        self._hero_row(lay, [
            (f"{score:.0f}" if score is not None else "—",
             "NHL readiness" if own else "Readiness (own club only)",
             TOKENS["good"]),
            (pot_text or "—", "Potential band", TOKENS["warn2"]),
            (str(viewings), "Scout viewings", TOKENS["accent_light"]),
            (str(safe_call(lambda: getattr(report, "accuracy", "—")
                           if report else "—", "—",
                           context='player_profile/_tab_scout')),
             "Report accuracy", TOKENS["text_strong"]),
        ])
        # Readiness panel
        read, rv = self._panel("NHL Readiness")
        if own and score is not None:
            rv.addWidget(AttributeBar("Readiness", int(round(score)),
                                      card=True))
            self._kv_rows(rv, [("Base talent score", f"{base:.0f}")])
            for label, d in deltas:
                sign = "+" if d > 0 else ""
                self._kv_rows(rv, [(str(label), f"{sign}{d:.1f}")])
            if not deltas:
                rv.addWidget(self._note(
                    "No situational adjustments right now — no injury "
                    "hole, coach or audition effect moving the number."))
        elif own:
            self._empty_state(
                rv, "Readiness couldn't be computed for this player.",
                "check he is on your roster/AHL/prospect list, then "
                "reopen the card.")
        else:
            self._empty_state(
                rv, "Readiness is your club's internal call-up grade — "
                    "it isn't computed on other clubs' players, and "
                    "theirs isn't visible to you.",
                "judge him on the belief composites and potential "
                "band here; acquire him and readiness appears.")
        fam = safe_call(lambda: dict(getattr(
            p, "position_familiarity", {}) or {}), {},
            context='player_profile/_tab_scout') or {}
        if fam:
            rv.addWidget(self._section_title("Position Familiarity"))
            for pos, val in sorted(fam.items(), key=lambda kv: -kv[1]):
                rv.addWidget(AttributeBar(str(pos), int(round(val)),
                                          card=True))
        prog = safe_call(lambda: getattr(p, "offseason_program", None),
                         None, context='player_profile/_tab_scout')
        if isinstance(prog, dict) and prog:
            self._kv_rows(rv, [("Offseason program",
                                f"{prog.get('focus', '')} · "
                                f"{prog.get('intensity', '')}".strip(" ·"))])
        goal = safe_call(lambda: getattr(p, "season_goal", None), None,
                         context='player_profile/_tab_scout')
        if isinstance(goal, dict) and goal:
            self._kv_rows(rv, [("Season goal",
                                f"{goal.get('type', '')} "
                                f"{goal.get('target', '')}".strip())])
        self._finish_panel(rv, "68 overall is replacement level; 88 is "
                               "plug-and-play. Situation moves the rest.")
        # Report panel
        rep, pv = self._panel("Scout Report")
        if _sp is None:
            self._empty_state(pv, "Scouting module unavailable.",
                              "reopen the card; if it persists the "
                              "save's scouting data is damaged.")
        elif scout is None:
            self._empty_state(
                pv, "No scout has viewed this player yet, so there is "
                    "no filed report — only the public belief on the "
                    "right.",
                "assign a scout from the Scouting screen and file "
                "viewings; accuracy and notes land here.")
        else:
            try:
                import analytics_scouting as _as
                record = safe_call(lambda: _as.scout_record_line(scout),
                                   "no graded calls yet",
                                   context='player_profile/_tab_scout') \
                    or "no graded calls yet"
            except Exception:
                record = "no graded calls yet"
            self._kv_rows(pv, [
                ("Scout", safe_call(lambda: _sp.scout_display_name(scout),
                                    "?", context='player_profile/_tab_scout')),
                ("Record", record),
                ("Accuracy / viewings",
                 f"{safe_call(lambda: getattr(report, 'accuracy', 'F'), 'F', context='player_profile/_tab_scout') if report else 'F'}"
                 f"  •  {viewings}"),
            ])
            try:
                import scouting as _sc
                pot = safe_call(lambda: _sc.report_potential_display(
                    report, p), "?", context='player_profile/_tab_scout')
            except Exception:
                pot = "?"
            self._kv_rows(pv, [("Potential (report)", str(pot))])
            strengths, weaknesses = safe_call(
                lambda: _sp.perceived_strengths_weaknesses(p, scout, report),
                ([], []), context='player_profile/_tab_scout')
            if strengths:
                pv.addWidget(self._section_title("Strengths"))
                for s in strengths:
                    pv.addWidget(self._kv("•", str(s)))
            if weaknesses:
                pv.addWidget(self._section_title("Weaknesses"))
                for w in weaknesses:
                    pv.addWidget(self._kv("•", str(w)))
            notes = ""
            if report and safe_call(lambda: getattr(report, "notes", ""),
                                    "", context='player_profile/_tab_scout'):
                notes = str(report.notes)[:600]
            if notes:
                pv.addWidget(self._section_title("Scout Notes"))
                pv.addWidget(self._note(notes))
        self._finish_panel(pv, "A report is one scout's filed opinion — "
                               "the synthesis board weighs them all.")
        # Belief composites panel (fog-safe; hidden when the
        # composite-ratings toggle is OFF, same as Overview)
        if composites_visible(self.game):
            comp_panel, cv = self._panel(
                "Perceived Composites",
                "How your club sees him — belief, not sealed truth."
                if not own else "Your own player: exact composites.")
            bars = []
            try:
                import scout_perception as _spc
                comp = _spc.perceived_composites_for_team(
                    p, self._user_team()) or {}
                labels = (_GOALIE_COMPOSITES if _is_goalie(p)
                          else _SKATER_COMPOSITES)
                for key, label in labels:
                    if key in comp:
                        bars.append((label, _to100(comp[key])))
            except Exception:
                bars = []
            if bars:
                for label, val in bars:
                    cv.addWidget(AttributeBar(label, val, card=True))
                ranked = sorted(bars, key=lambda kv: kv[1], reverse=True)
                self._kv_rows(cv, [
                    ("Best tool", f"{ranked[0][0]} {ranked[0][1]}"),
                    ("Weakest tool", f"{ranked[-1][0]} {ranked[-1][1]}")])
            else:
                self._empty_state(
                    cv, "No composite belief could be formed — your "
                        "department has nothing on him.",
                    "file a viewing from Scouting; composites appear "
                    "with the first report.")
            self._finish_panel(cv, "Bar scale 40–100, same as the Overview "
                                   "card, so shapes compare at a glance.")
            self._cols(lay, [(read, 1), (rep, 1), (comp_panel, 1)])
        else:
            self._cols(lay, [(read, 1), (rep, 1)])
        self._read_strip(
            lay, "Scout read",
            (f"Readiness {score:.0f} against a {base:.0f} base. "
             if score is not None and base is not None else
             "No internal readiness grade on another club's player. ")
            + f"Potential band {pot_text or '—'}"
            + (f" from {viewings} viewing(s) on file."
               if viewings else
               " with no viewings on file — that band is public "
               "consensus, not your staff's word. Assign a scout "
               "before you pay for the ceiling."))

    # -- dynamics ------------------------------------------------------------------------

    def _tab_dynamics(self, p, team, lay):
        own = self._is_own(p)
        try:
            import reputation_system as rs
            rs.ensure_reputation_fields(p)
        except Exception:
            rs = None
        roster = safe_call(lambda: list(getattr(team, "roster", []) or []),
                           [], context='player_profile/_tab_dynamics') or []
        tiers = {}
        my_tier = ""
        if rs is not None and roster:
            tiers = safe_call(lambda: rs.team_hierarchy(roster), {},
                              context='player_profile/_tab_dynamics') or {}
            for tname, ps in tiers.items():
                try:
                    if p in ps:
                        my_tier = tname
                        break
                except Exception:
                    continue
        coach = None
        try:
            for s in (getattr(team, "staff", []) or []):
                if str(getattr(getattr(s, "role", None), "name", "")) == \
                        "HEAD_COACH":
                    coach = s
                    break
        except Exception:
            pass
        fit = ""
        if coach is not None and rs is not None:
            resp = safe_call(lambda: rs.player_coach_response(p, coach),
                             None, context='player_profile/_tab_dynamics')
            fit = (resp.get("response", "Neutral")
                   if isinstance(resp, dict) else str(resp)) \
                if resp is not None else "Neutral"
        risk = safe_call(lambda: rs.trade_request_risk(p), None,
                         context='player_profile/_tab_dynamics') \
            if rs is not None else None
        chem = None
        if rs is not None and roster:
            chem = safe_call(lambda: rs.team_chemistry(
                roster, {"team": team}).get("score"), None,
                context='player_profile/_tab_dynamics')
        self._hero_row(lay, [
            (my_tier or "—", "Room tier", TOKENS["accent_light"]),
            (fit or "—", "Coach fit", TOKENS["good"]),
            ((f"{risk:.0%}" if isinstance(risk, (int, float)) else "—"),
             "Trade-request risk",
             TOKENS["danger"] if isinstance(risk, (int, float))
             and risk >= 0.5 else TOKENS["warn2"]),
            ((f"{chem:.0f}/100" if isinstance(chem, (int, float))
              else "—"), "Team chemistry", TOKENS["text_strong"]),
        ])
        # Hierarchy panel (people rows)
        hier, hv = self._panel("Dressing Room Hierarchy")
        if not own:
            self._empty_state(
                hv, "Another club's room hierarchy is internal — you "
                    "see his public reputation, not where he sits in "
                    "their room.",
                "his attitude and controversy on the Personality "
                "tab are the public tell.")
        elif tiers:
            for tname, ps in tiers.items():
                if not ps:
                    continue
                hv.addWidget(self._section_title(
                    f"{tname} ({len(ps)})"))
                shown = ps[:5]
                if p in ps and p not in shown:
                    shown = shown[:4] + [p]
                for q in shown:
                    hv.addWidget(self._person_row(
                        q, "← him" if q is p else ""))
                if len(ps) > len(shown):
                    hv.addWidget(self._note(
                        f"+ {len(ps) - len(shown)} more in this tier"))
        else:
            self._empty_state(
                hv, "No hierarchy yet — the room hasn't sorted "
                    "itself out.",
                "it forms from leadership, tenure and reputation "
                "as games are played.")
        self._finish_panel(hv, "Tiers come from leadership, tenure and "
                               "reputation — not age alone.")
        # Relationships panel
        rel, rv = self._panel("Friends & Rivals")
        friends = safe_call(lambda: rs.get_friends(p, roster), [],
                            context='player_profile/_tab_dynamics') \
            if rs is not None and own else []
        if friends:
            rv.addWidget(self._section_title("Friends"))
            for f in friends:
                pl = f.get("player") if isinstance(f, dict) else None
                if pl is not None:
                    rv.addWidget(self._person_row(pl))
        league = (safe_call(lambda: getattr(self._resolve_gm(), "league",
                                            None),
                            context='player_profile/_tab_dynamics')
                  or safe_call(lambda: getattr(self.game, "league", None),
                               context='player_profile/_tab_dynamics'))
        rivals = safe_call(lambda: rs.get_rivals(p, roster, league), [],
                           context='player_profile/_tab_dynamics') \
            if rs is not None else []
        if rivals:
            rv.addWidget(self._section_title("Rivals"))
            for d in rivals:
                if isinstance(d, dict):
                    rv.addWidget(self._kv(
                        "•", f"{d.get('name', '?')} "
                             f"({d.get('origin', '?')})"))
        rels = safe_call(lambda: dict(getattr(p, "relationships", {})
                                      or {}), {},
                         context='player_profile/_tab_dynamics') or {}
        if own and rels and roster:
            by_id = {str(getattr(q, "id", "")): q for q in roster}
            named = [(by_id[str(k)], v) for k, v in rels.items()
                     if str(k) in by_id]
            named.sort(key=lambda kv: -abs(kv[1]))
            if named:
                rv.addWidget(self._section_title("Closest Bonds"))
                for q, v in named[:6]:
                    rv.addWidget(self._person_row(
                        q, f"{v:+.0f}" if isinstance(v, (int, float))
                        else str(v)))
        if not friends and not rivals and not (own and rels):
            self._empty_state(
                rv, "No friends or rivals on record yet — bonds form "
                    "from shared lines, wins and history.",
                "keep him with the same linemates; chemistry and "
                "bonds build from shared ice.")
        self._finish_panel(rv, "Friends steady a room; rivals heat up "
                               "the games that matter.")
        # Coach & room panel
        room, mv = self._panel("Coach & Room")
        if coach is not None:
            self._kv_rows(mv, [
                ("Head coach", str(safe_call(
                    lambda: getattr(coach, "full_name", "Coach"), "Coach",
                    context='player_profile/_tab_dynamics'))),
                ("Coach fit", fit or "Neutral")])
            if rs is not None:
                style = safe_call(lambda: rs.coach_style(coach), {},
                                  context='player_profile/_tab_dynamics') or {}
                if style.get("label"):
                    self._kv_rows(mv, [("Coach style",
                                        str(style["label"]))])
        else:
            self._empty_state(
                mv, "No head coach on staff, so there is no coach "
                    "relationship to read.",
                "hire from the Staff screen; fit and bonds appear "
                "here.")
        if isinstance(risk, (int, float)):
            mv.addWidget(AttributeBar(
                "Trade-request risk", int(round(risk * 100)), card=True))
            if risk >= 0.5:
                lab = QLabel("Trade risk: HIGH — act before it goes "
                             "public.")
                style_text(lab, "danger", 12, 800,
                           extra="background: transparent;")
                lab.setWordWrap(True)
                mv.addWidget(lab)
            elif risk >= 0.3:
                lab = QLabel("Trade risk: elevated — watch ice time "
                             "and promises.")
                style_text(lab, "warn2", 12, 800,
                           extra="background: transparent;")
                lab.setWordWrap(True)
                mv.addWidget(lab)
        bonds_src = safe_call(lambda: getattr(p, "coach_bonds", None),
                              None, context='player_profile/_tab_dynamics')
        bonds = []
        if isinstance(bonds_src, dict):
            bonds = [str(s) for s in list(bonds_src.values())[:3]]
        elif isinstance(bonds_src, (list, tuple)):
            bonds = [str(s) for s in list(bonds_src)[:3]]
        if bonds:
            mv.addWidget(self._section_title("Coach Bonds"))
            for b in bonds:
                mv.addWidget(self._note(b))
        # Feed lines mentioning him (own room only)
        if own and rs is not None:
            feed = safe_call(lambda: rs.get_dynamics_feed(team, 30), [],
                             context='player_profile/_tab_dynamics') or []
            name = str(safe_call(lambda: getattr(p, "full_name", ""), "",
                                 context='player_profile/_tab_dynamics'))
            last = name.split()[-1] if name else ""
            hits = []
            for entry in feed:
                text = (entry.get("text", "") if isinstance(entry, dict)
                        else str(entry))
                if last and last in text:
                    hits.append(text)
            if hits:
                mv.addWidget(self._section_title("In the Room Feed"))
                for h in hits[:5]:
                    mv.addWidget(self._kv("•", h))
        group = safe_call(lambda: rs.player_social_group(p), "",
                          context='player_profile/_tab_dynamics') \
            if rs is not None else ""
        if group:
            self._kv_rows(mv, [("Social group", str(group))])
        self._finish_panel(mv, "Coach fit is personality against "
                               "personality — the same player thrives "
                               "for one coach and sulks for another.")
        self._cols(lay, [(hier, 1), (rel, 1), (room, 1)])
        self._read_strip(
            lay, "Room read",
            f"{my_tier or 'Tier unread'} in the room, coach fit "
            f"{(fit or 'neutral').lower()}, trade-request risk "
            + (f"{risk:.0%}. " if isinstance(risk, (int, float))
               else "unread. ")
            + ("Manage the risk with role and honesty before it "
               "becomes a headline."
               if isinstance(risk, (int, float)) and risk >= 0.3
               else "Nothing here needs managing today — keep the "
                    "bonds fed with shared ice."))

    # -- history --------------------------------------------------------------------------

    def _tab_history(self, p, team, lay):
        goalie = _is_goalie(p)
        try:
            import game_classes as _gc
        except Exception:
            _gc = None
        by_season = {}
        for s in (safe_call(lambda: getattr(p, "season_history", None),
                        [], context='player_profile/_tab_history') or []):
            if isinstance(s, dict):
                by_season.setdefault(s.get("season"), []).append(s)
        seasons = sorted((s for s in by_season if s is not None),
                         reverse=True)
        live = []
        if _gc is not None:
            live = [s for s in (safe_call(lambda: list(
                _gc.current_season_splits(p)), [],
                context='player_profile/_tab_history') or [])
                if isinstance(s, dict) and int(s.get("gp", 0) or 0) > 0]
        all_stints = []
        for s in seasons:
            all_stints.extend(by_season.get(s, []))
        tgp = sum(int(s.get("gp", 0) or 0) for s in all_stints)
        tg = sum(int(s.get("g", 0) or 0) for s in all_stints)
        ta = sum(int(s.get("a", 0) or 0) for s in all_stints)
        phist = [pl for pl in (safe_call(
            lambda: getattr(p, "playoff_history", None), [],
            context='player_profile/_tab_history') or [])
            if isinstance(pl, dict) and int(pl.get("gp", 0) or 0) > 0]
        pgp = sum(int(pl.get("gp", 0) or 0) for pl in phist)
        self._hero_row(lay, [
            (str(tgp), "Career games (recorded seasons)",
             TOKENS["text_strong"]),
            ((str(tg + ta) if not goalie else
              str(sum(int(s.get("w", 0) or 0) for s in all_stints))),
             "Career points" if not goalie else "Career wins",
             TOKENS["good"]),
            (str(len(seasons)), "Seasons on record",
             TOKENS["accent_light"]),
            (str(pgp), "Playoff games", TOKENS["warn2"]),
        ])

        def stint_line(st):
            t = st.get("team", "???")
            gp = int(st.get("gp", 0) or 0)
            if goalie:
                w = int(st.get("w", 0) or 0)
                l = int(st.get("l", 0) or 0)
                sa = int(st.get("sa", 0) or 0)
                sv = int(st.get("sv", 0) or 0)
                return f"{t}: {gp} GP  {w}-{l}  " \
                       f"{(sv / sa if sa else 0.0):.3f} SV%"
            g = int(st.get("g", 0) or 0)
            a = int(st.get("a", 0) or 0)
            return f"{t}: {gp} GP  {g} G  {a} A  {g + a} PTS"

        def season_tot(stints):
            if len(stints) <= 1 or goalie:
                return None
            tg_ = sum(int(s.get("g", 0) or 0) for s in stints)
            ta_ = sum(int(s.get("a", 0) or 0) for s in stints)
            tgp_ = sum(int(s.get("gp", 0) or 0) for s in stints)
            return f"TOT  {tgp_} GP  {tg_} G  {ta_} A  {tg_ + ta_} PTS"

        # Season-by-season panel
        seas, sv_ = self._panel("Season History")
        if seasons or live:
            if live:
                lab = QLabel("Current season")
                style_text(lab, "accent_light", 13, 800,
                           extra="background: transparent;")
                sv_.addWidget(lab)
                for st in live:
                    sv_.addWidget(self._kv("", stint_line(st)))
                tot = season_tot(live)
                if tot:
                    sv_.addWidget(self._note(tot))
            for s in seasons:
                stints = by_season.get(s, [])
                lab = QLabel(_history_season_label(s))
                style_text(lab, "text_soft", 13, 800,
                           extra="background: transparent; margin-top: 6px;")
                sv_.addWidget(lab)
                for st in stints:
                    sv_.addWidget(self._kv("", stint_line(st)))
                tot = season_tot(stints)
                if tot:
                    sv_.addWidget(self._note(tot))
        else:
            self._empty_state(
                sv_, "No completed seasons on record — he hasn't "
                     "finished an NHL season in this save yet.",
                "seasons seal here at year end; the current season "
                "appears once he dresses.")
        farm = [f for f in (safe_call(
            lambda: getattr(p, "farm_history", None), [],
            context='player_profile/_tab_history') or [])
            if isinstance(f, dict)]
        if farm:
            sv_.addWidget(self._section_title("Farm / Junior"))
            for f in farm[-5:]:
                bits = " · ".join(str(f[k]) for k in
                                  ("season", "league", "team")
                                  if f.get(k))
                line = bits or "Farm season"
                if f.get("gp"):
                    line += f": {f['gp']} GP"
                if f.get("g") is not None and f.get("a") is not None:
                    line += f"  {f['g']} G  {f['a']} A"
                sv_.addWidget(self._kv("", line))
        self._finish_panel(sv_, "Stints split by club when he moves "
                                "mid-season; TOT is the full year.")
        # Career panel
        car, cv = self._panel("Career")
        if all_stints:
            if goalie:
                tw = sum(int(s.get("w", 0) or 0) for s in all_stints)
                tl = sum(int(s.get("l", 0) or 0) for s in all_stints)
                tsv = sum(int(s.get("sv", 0) or 0) for s in all_stints)
                tsa = sum(int(s.get("sa", 0) or 0) for s in all_stints)
                tso = sum(int(s.get("so", 0) or 0) for s in all_stints)
                self._kv_rows(cv, [
                    ("Recorded career",
                     f"{tgp} GP  {tw}-{tl}  "
                     f"{(tsv / tsa if tsa else 0.0):.3f} SV%  {tso} SO"),
                    ("Win rate", f"{tw / tgp:.1%}" if tgp else "—")])
            else:
                tpim = sum(int(s.get("pim", 0) or 0) for s in all_stints)
                self._kv_rows(cv, [
                    ("Recorded career",
                     f"{tgp} GP  {tg} G  {ta} A  {tg + ta} PTS  {tpim} PIM"),
                    ("Points / game",
                     f"{(tg + ta) / tgp:.2f}" if tgp else "—"),
                    ("Goals / game", f"{tg / tgp:.2f}" if tgp else "—")])
            best = max(all_stints, key=lambda s: int(s.get("g", 0) or 0)
                       + int(s.get("a", 0) or 0)) if not goalie else None
            if best is not None:
                self._kv_rows(cv, [("Best recorded stint",
                                    stint_line(best))])
        else:
            self._empty_state(
                cv, "No career totals yet — nothing has been sealed "
                    "into history.",
                "totals build from completed seasons; check the "
                "Overview for this year's line.")
        rows = []
        dy = safe_call(lambda: getattr(p, "draft_year", None), None,
                       context='player_profile/_tab_history')
        dp = str(safe_call(lambda: getattr(p, "draft_position", "") or "",
                           "", context='player_profile/_tab_history')).strip()
        if dy or dp:
            rows.append(("Drafted", f"{dy or '?'} {dp}".strip()))
        debut = str(safe_call(lambda: getattr(p, "pro_debut", "") or "",
                              "", context='player_profile/_tab_history'))
        if debut:
            rows.append(("Pro debut", debut))
        tenure = str(safe_call(lambda: getattr(p, "team_tenure", "") or "",
                               "", context='player_profile/_tab_history'))
        if tenure:
            rows.append(("With this club", tenure))
        teams_n = safe_call(lambda: int(getattr(p, "teams_count", 0) or 0),
                            0, context='player_profile/_tab_history')
        if teams_n:
            rows.append(("Clubs played for", str(teams_n)))
        hat = safe_call(lambda: int(getattr(p, "hat_tricks_career", 0)
                                    or 0), 0,
                        context='player_profile/_tab_history')
        if hat:
            rows.append(("Career hat tricks", str(hat)))
        longest = safe_call(lambda: int(getattr(
            p, "longest_point_streak", 0) or 0), 0,
            context='player_profile/_tab_history')
        if longest:
            rows.append(("Longest point streak", f"{longest} games"))
        self._kv_rows(cv, rows)
        self._finish_panel(cv, "Recorded seasons only — pre-save "
                               "career years aren't invented here.")
        # Playoffs & moments panel
        cur = safe_call(lambda: getattr(p, "playoff_stats", None),
                        context='player_profile/_tab_history')
        if cur is not None and safe_call(
                lambda: int(getattr(cur, "games_played", 0) or 0), 0,
                context='player_profile/_tab_history') > 0:
            phist = phist + [{
                "season": "Current",
                "gp": safe_call(lambda: int(getattr(cur, "games_played", 0) or 0), 0, context='player_profile/_tab_history'),
                "g": safe_call(lambda: int(getattr(cur, "goals", 0) or 0), 0, context='player_profile/_tab_history'),
                "a": safe_call(lambda: int(getattr(cur, "assists", 0) or 0), 0, context='player_profile/_tab_history'),
                "w": safe_call(lambda: int(getattr(cur, "wins", 0) or 0), 0, context='player_profile/_tab_history'),
                "l": safe_call(lambda: int(getattr(cur, "losses", 0) or 0), 0, context='player_profile/_tab_history'),
                "sv": safe_call(lambda: int(getattr(cur, "saves", 0) or 0), 0, context='player_profile/_tab_history'),
                "sa": safe_call(lambda: int(getattr(cur, "shots_against", 0) or 0), 0, context='player_profile/_tab_history'),
            }]
        play, pv = self._panel("Playoffs & Moments")
        if phist:
            for pl in sorted(phist, key=lambda x: (
                    0 if x.get("season") == "Current" else 1,
                    -(x["season"] if isinstance(x.get("season"), int)
                      else 0))):
                lbl = ("Current playoffs (in progress)"
                       if pl.get("season") == "Current"
                       else _history_season_label(pl.get("season")))
                gp = int(pl.get("gp", 0) or 0)
                if goalie:
                    w = int(pl.get("w", 0) or 0)
                    l = int(pl.get("l", 0) or 0)
                    svv = int(pl.get("sv", 0) or 0)
                    sa = int(pl.get("sa", 0) or 0)
                    pv.addWidget(self._kv(
                        lbl, f"{gp} GP  {w}-{l}  "
                             f"{(svv / sa if sa else 0.0):.3f} SV%"))
                else:
                    g = int(pl.get("g", 0) or 0)
                    a = int(pl.get("a", 0) or 0)
                    pv.addWidget(self._kv(
                        lbl, f"{gp} GP  {g} G  {a} A  {g + a} PTS"))
        else:
            self._empty_state(
                pv, "No playoff hockey on record yet.",
                "make the dance and dress him — playoff lines seal "
                "here every spring.")
        stars = safe_call(lambda: int(getattr(p, "playoff_stars", 0) or 0),
                          0, context='player_profile/_tab_history')
        g7 = safe_call(lambda: int(getattr(p, "game7_stars", 0) or 0), 0,
                       context='player_profile/_tab_history')
        if stars or g7:
            self._kv_rows(pv, [("Playoff three-stars", str(stars)),
                               ("Game 7 three-stars", str(g7))])
        accolades = [a for a in (safe_call(
            lambda: list(getattr(p, "career_accolades", []) or []), [],
            context='player_profile/_tab_history') or [])]
        if accolades:
            pv.addWidget(self._section_title("Trophy Case"))
            for a in accolades[:8]:
                if isinstance(a, dict):
                    pv.addWidget(self._kv(
                        str(a.get("year", "") or "•"),
                        str(a.get("award", "")).replace("_", " ").title()))
                else:
                    pv.addWidget(self._kv("•", str(a)))
        moments = [m for m in (safe_call(
            lambda: list(getattr(p, "career_moments", []) or []), [],
            context='player_profile/_tab_history') or [])]
        if moments:
            pv.addWidget(self._section_title("Signature Moments"))
            for m in moments[-6:]:
                if isinstance(m, dict):
                    text = str(m.get("text") or m.get("label") or "")
                    when = str(m.get("date") or m.get("season") or "")
                    pv.addWidget(self._kv(when or "•", text))
                else:
                    pv.addWidget(self._kv("•", str(m)))
        self._finish_panel(pv, "Moments are the nights people remember; "
                               "the trophy case is forever.")
        self._cols(lay, [(seas, 1), (car, 1), (play, 1)])
        self._read_strip(
            lay, "Career read",
            (f"{tgp} recorded games and {tg + ta} points across "
             f"{len(seasons)} season(s), {pgp} playoff games. "
             if not goalie and tgp else
             f"{tgp} recorded games across {len(seasons)} "
             f"season(s), {pgp} playoff games. " if tgp else
             "No sealed seasons yet — his story in this save is "
             "still being written. ")
            + "History here is only what the save recorded; "
              "nothing is backfilled or invented.")
