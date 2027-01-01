"""Player profile screen: 7 tabs (Overview / Health / Analytics /
Personality / Scout / Dynamics / History).

Native port of web_ui player (templates/player.html + screens/player.py +
static/js/player.js), which was itself a 1:1 port of the Tkinter
modern_profile.py. Calls the game object directly -- no Flask/HTTP.

The Overview tab is complete (stats, contract, attribute
bars). Other tabs pull real game data with defensive fallbacks.
"""
import hashlib
import os

import logging

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTabWidget,
    QFrame, QGridLayout, QScrollArea,
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap

from .base import BaseScreen, clear_layout, make_home_button
from native_ui.wording import sentence
from native_ui.safe import safe_call
from ..widgets.attribute_bar import AttributeBar
from .roster import _clean_position, _fmt_money
from native_ui.theme import TOKENS, style_text, style_pill
from native_ui.profile_common import (  # noqa: F401
    _history_season_label, _is_goalie, _to100)
from native_ui.profile_tabs_person import PersonTabs
from native_ui.profile_tabs_play import PlayTabs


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

_log = logging.getLogger(__name__)


def composites_visible(game=None):
    """Display-only composite gate (Caleb, 2026-12-31).

    Default hidden. The sole opt-in is Settings > Interface >
    "Show composite ratings on player cards", persisted in
    settings.json (ui_preferences.show_composite_ratings). Legacy
    per-career flags (game.show_composite_ratings /
    startup_settings) are NOT consulted: they were forced off
    under the 2026-12-30 ruling and must not override the user's
    display preference either way. Nothing in sim/AI/scouting
    reads this gate or the setting -- display only (guard test:
    tests/test_composites_toggle_display_only.py).
    """
    try:
        from native_ui.screens.settings import \
            get_show_composite_ratings
        return get_show_composite_ratings() is True
    except Exception:
        return False  # fail hidden, never fail shown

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
            _log.warning("profile: part left out", exc_info=True)
        return " / ".join(labels)
    except Exception:
        return ""


class _PillLabel(QLabel):
    def __init__(self, text, fg=TOKENS["muted"], parent=None):
        super().__init__(text, parent)
        style_pill(self, fg, size=12, padding="2px 8px", radius=10,
                   border="border_strong")


class PlayerProfileScreen(PlayTabs, PersonTabs, BaseScreen):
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
        return None     # a free agent, or playing elsewhere

    # -- refresh ----------------------------------------------------------------

    def _on_tab_changed(self, idx):
        key = self._tab_defs[idx]
        if key in getattr(self, "_dirty_tabs", set()):
            self._build_tab(key)

    def _build_tab(self, key):
        p = self.player
        inner = QWidget()
        lay = QVBoxLayout(inner)
        if p is None:
            lay.setContentsMargins(8, 4, 8, 4)
            from .base import empty_state_panels
            lay.addWidget(empty_state_panels(
                self.game,
                "Select a player from the roster, free agents or "
                "scouting to view their profile. Club at a glance:"))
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
        if p is None:
            if hasattr(self, "_actions_row"):
                clear_layout(self._actions_row)
            clear_layout(self._pills, keep_stretch=True)
            clear_layout(self._hero_tiles, keep_stretch=True)
            self._name.setText("No player selected")
            self._set_portrait_fallback("?")
        else:
            self._fill_header(p, self._find_team(p))
        self._build_tab(self._tab_defs[self._tabs.currentIndex()])

    # -- small widget helpers ----------------------------------------------------

    def _section_title(self, text):
        lab = QLabel(sentence(text))
        style_text(lab, "text_strong", 14, 800, extra="letter-spacing: 1px; background: transparent;")
        return lab

    def _kv(self, k, v):
        lab = QLabel()
        style_text(lab, None, 13, None, extra="background: transparent;")
        lab.setText(f"<span style='color:{TOKENS['muted']}'>{k}:</span> "
                    f"<b style='color:{TOKENS['text_strong']}'>{v}</b>")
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
            lab = QLabel(sentence(label))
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
        head = QLabel(sentence(title))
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
            _log.warning("profile: part left out", exc_info=True)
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
            from attribute_composites import talent_tier_at, \
                talent_tier_color
            # Tier from the user club's scout belief, not true OVR.
            from scouting_profiles import belief_overall_fail_closed
            tier = safe_call(
                lambda: talent_tier_at(
                    p, belief_overall_fail_closed(
                        p, team=self._user_team())),
                context='player_profile/_build_header')
            if tier:
                add_pill(tier, talent_tier_color(tier))
        except Exception:
            _log.warning("profile: part left out", exc_info=True)
        try:
            import condition_ui as _cu
            # How fresh a man is, his own club knows.
            cond = safe_call(
                lambda: _cu.get_condition(p) if self._is_own(p) else None,
                None, context='player_profile/_build_header')
            if cond is not None:
                add_pill(f"{cond} {_cu.condition_label(cond)}",
                         safe_call(lambda: _cu.condition_color(cond), TOKENS["good_light"], context='player_profile/_build_header'))
            inj = safe_call(lambda: _cu.injury_status(p), context='player_profile/_build_header')
            if inj:
                add_pill(inj, TOKENS["danger"])
        except Exception:
            _log.warning("profile: part left out", exc_info=True)
        # PD-14: header form pill is the visible last-5 average,
        # not hidden mesh_form.
        from form_rating import form_average as _fa, form_band as _fb
        _favg_h = _fa(p)
        if _favg_h is not None and _fb(_favg_h) == "hot":
            add_pill(f"\U0001F525 Form {_favg_h:.1f} \u2605",
                     TOKENS["orange"])
        elif _favg_h is not None and _fb(_favg_h) == "cold":
            add_pill(f"\u2744 Form {_favg_h:.1f} \u2605",
                     TOKENS["accent_light"])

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
            from attribute_composites import talent_tier_at
            if ovr:
                tier = talent_tier_at(p, ovr)
        except Exception:
            tier = ""
        role = arch or tier
        if role:
            tile = self._hero_tile(role, tier.upper() if arch and tier
                                   else "ROLE", TOKENS["text_strong"])
            tile.setFixedWidth(150)
            # Archetype words are long; shrink the value font to fit.
            num = tile.findChildren(QLabel)[0]
            style_text(num, TOKENS["text_strong"],
                       20 if len(role) > 9 else 24, 800,
                       extra="background: transparent;")
            num.setWordWrap(True)
            self._hero_tiles.addWidget(tile)

    def _edit_jersey(self, p, user_team):
        from native_ui.screens.roster import change_jersey
        if change_jersey(self, self._resolve_gm(), user_team, p):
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
            _log.warning("profile: part left out", exc_info=True)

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

        # Composite panel (opt-in, default hidden) is added
        # after the attribute columns below.
        _ut = self._user_team()
        _belief_delta = 0.0
        try:
            from scouting_profiles import belief_confidence as _bconf
            _belief_delta = 0.0 if _bconf(p, _ut) >= 0.999 else 1.0
        except Exception:
            _belief_delta = 1.0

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
            sub = QLabel(sentence(gname))
            style_text(sub, "accent_light", 15, 800, extra="letter-spacing: 1px; background: transparent;")
            head.addWidget(sub)
            head.addStretch()
            # PD-15 (Caleb): NO attribute category average in the
            # header -- a category average is a composite rating.
            # Attributes below stand on their own; nothing here is
            # averaged, ranked by, or sortable as a group score.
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
                foot.setWordWrap(True)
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
                    ("Strengths", top, TOKENS["good_light"]),
                    ("Watch", bot, TOKENS["danger_light"])):
                lab = QLabel(f"<span style='color:{color}'><b>{title}</b></span>"
                             f"  <b>{body}</b>")
                style_text(lab, "text_strong", 13, 700,
                           extra="background: transparent;")
                lab.setWordWrap(True)
                tv.addWidget(lab, 1)
            lay.addWidget(tile)
        _note = QLabel("\u25e6 flavour attribute: not quality-scaled "
                       "by generation; treat as personality, not skill.")
        style_text(_note, "faint", 10, None,
                   extra="background: transparent;")
        lay.addWidget(_note)
        if composites_visible():
            lay.addWidget(self._composite_panel(p))

    def _composite_panel(self, p):
        """Opt-in composite bars, scout-belief values only.

        perceived_composites_for_team is fog-safe: exact for own
        players, the user club's scout read for others, {} (fail
        closed) with no scout read -- never true attributes.
        Display only: nothing here feeds sim/AI/scouting, and the
        values are not sortable/comparable anywhere.
        """
        panel = QFrame()
        panel.setObjectName("tile")
        v = QVBoxLayout(panel)
        v.setContentsMargins(16, 8, 16, 10)
        v.setSpacing(2)
        v.addWidget(self._section_title(
            "Composite Ratings (display only)"))
        vals = {}
        try:
            from scout_perception import \
                perceived_composites_for_team, composite_label
            vals = perceived_composites_for_team(
                p, self._user_team()) or {}
        except Exception:
            vals = {}
            composite_label = lambda k: k.replace("_", " ").title()
        if not vals:
            lab = QLabel("No scout read on this player, so no "
                         "composites are shown (fog of war).")
            style_text(lab, "muted", 12, None,
                       extra="background: transparent;")
            lab.setWordWrap(True)
            v.addWidget(lab)
            return panel
        grid = QGridLayout()
        grid.setHorizontalSpacing(28)
        grid.setVerticalSpacing(1)
        items = sorted(vals.items(), key=lambda kv: -float(kv[1]))
        half = (len(items) + 1) // 2
        for i, (key, val) in enumerate(items):
            bar = AttributeBar(composite_label(key),
                               _to100(float(val)), card=True)
            grid.addWidget(bar, i % half, i // half)
        v.addLayout(grid)
        note = QLabel("Scout-belief blends of the attributes above. "
                      "Display only -- toggling this in Settings > "
                      "Interface changes nothing in the sim, AI, "
                      "or scouting.")
        style_text(note, "faint", 10, None,
                   extra="background: transparent;")
        note.setWordWrap(True)
        v.addWidget(note)
        return panel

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
            season = int(getattr(getattr(self._resolve_gm(), "league", None),
                                 "season_games_count", 0) or 84)
            hv.addWidget(self._section_title("Availability by Season"))
            for h in avail[-5:]:
                hv.addWidget(AttributeBar(
                    _history_season_label(h.get("season")),
                    min(100, int(round(int(h.get("gp", 0) or 0)
                                       / season * 100))), card=True))
            hv.addWidget(self._note(
                f"Bar is share of a {season}-game season dressed."))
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
