"""Tactics screen — native Qt port of the web tactics page.

Five tabs: Systems, Identity, Analyst, Coach, Practice.

Calls the game object directly (no Flask/HTTP). The web UI translated
writes into command-queue ops; here we call the same underlying
``tactics`` module functions directly:

- install a whiteboard module : ``tactics.set_team_system(team, cat, key)``
- identity preset              : ``tactics.apply_identity_preset(team, preset)``
- whiteboard ownership         : via ``reputation_system.take_over_tactics`` /
                                 ``reputation_system.hand_back_tactics`` so
                                 coach-personality reactions, trust deltas,
                                 room events, morale shifts and news fire
                                 (mainline parity -- never flip control raw)
- staged changes               : ``self._pending`` (category -> system key),
                                 mirroring mainline tactics_window; clicks stage
                                 while the coach owns the whiteboard and apply
                                 immediately when the GM does
- coach enforce                : ``rs.enforce_tactics(team, pending, ctx)`` --
                                 a ONE-TIME overrule of the staged changes;
                                 control NEVER flips (mainline parity)
- coach takeover               : ``rs.take_over_tactics(team, ctx)`` --
                                 PERMANENT GM control of the whiteboard
- coach handback               : ``rs.hand_back_tactics(team)`` --
                                 control flips back and trust is repaired;
                                 SYSTEMS STAY as the GM left them (mainline
                                 parity -- install_coach_systems is the hire
                                 path only)
- preferred tactics            : ``tactics.save_preferred_tactics`` /
                                 ``tactics.get_preferred_tactics``
- legacy slider pills         : ``_apply_legacy_tactic_change`` -- the
                                 GM-owned whiteboard writes directly via
                                 setattr; coach-owned stages into
                                 ``self._pending_legacy``; fail-closed when
                                 the reputation service is down
- weekly practice plan         : ``team.dressing_room["practice_plan"]``
"""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QGroupBox, QTabWidget, QCheckBox, QGridLayout, QTableWidget,
    QTableWidgetItem, QHeaderView, QProgressBar, QAbstractItemView,
    QMessageBox, QLayout,
)
import importlib  # R18: deferred Tk-module imports use importlib.import_module
                  # (invisible to PyInstaller's static analysis).
from PySide6.QtCore import Qt, QTimer, QEvent
from native_ui.wording import sentence
from native_ui.skin import QColor

import time

from .base import BaseScreen, clear_layout, FlowLayout
from native_ui.safe import safe_call
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_text

try:
    import tactics as _tx
except Exception:
    _tx = None

try:
    import reputation_system as _rs
except Exception:
    _rs = None


# ---------------------------------------------------------------- helpers

def _staff_role_str(s):
    """Staff role as a display string, enum-aware."""
    try:
        return _humanize(str(getattr(getattr(s, "role", None), "value",
                                     getattr(s, "role", "") or "")))
    except Exception:
        return ""


_ACRONYMS = {"pp": "PP", "pk": "PK", "nhl": "NHL", "ahl": "AHL",
             "gm": "GM", "oz": "O-Zone", "dz": "D-Zone",
             "nz": "Neutral Zone"}


def _system_name(category, key):
    """What the whiteboard calls an installed system."""
    import tactics as _tx
    return _humanize(_tx.CATALOGS.get(category, {}).get(key, {})
                     .get("name", key))


def _humanize(value):
    """Display label for a raw engine key/value: never show snake_case.

    Single snake_case / SCREAMING tokens become Title Case words
    (``neutral_zone`` -> "Neutral Zone", ``HEAD_COACH`` -> "Head
    Coach"); sentences keep their casing, underscores just become
    spaces. Already-human text passes through unchanged."""
    text = str(value or "").strip()
    if "_" not in text:
        return text
    if " " in text:
        return text.replace("_", " ")
    return " ".join(_ACRONYMS.get(part.lower(), part.capitalize())
                    for part in text.split("_") if part)


def _fit_pct(fit):
    """Fit fraction -> display percent, capped at 100.

    Engine fits run past 1.0 (player_system_fit 0.6..1.2,
    team_system_fit 0.92..1.08); a roster cannot fit a system
    108%, so the display caps at 100."""
    try:
        return int(round(max(0.0, min(1.0, float(fit))) * 100))
    except Exception:
        return 0


def _display_familiarity(raw, games_played):
    """(display value, capped?) for tactics familiarity.

    The engine seeds familiarity at 85 before a puck drops, which
    reads as a room that already knows the system cold. Derive the
    shown value from games actually played instead: a preseason
    room starts at 60 and the ceiling rises 4/game (the engine's
    own per-game tick), so the raw value only shows once the team
    has earned it. Drops below the ceiling (system changes) always
    show through."""
    try:
        raw = float(raw)
    except Exception:
        raw = 60.0
    gp = max(0, int(games_played or 0))
    ceiling = 60.0 + 4.0 * gp
    shown = max(0.0, min(100.0, min(raw, ceiling)))
    return shown, shown < raw - 0.5


# ---------------------------------------------------------------- constants

CATEGORY_LABELS = {
    "forecheck": "Forecheck",
    "neutral_zone": "Neutral Zone",
    "dzone": "D-Zone Coverage",
    "ozone": "O-Zone Attack",
    "breakout": "Breakout",
    "pp": "Power Play",
    "pk": "Penalty Kill",
}

CATEGORY_HINTS = {
    "forecheck": "Pressure scheme in the offensive zone — how you hunt the puck",
    "neutral_zone": "The 80-foot battleground — how you defend and exit the middle",
    "dzone": "Protecting the house — coverage shape in your own end",
    "ozone": "How you generate chances at 5v5",
    "breakout": "How you exit your own zone with the puck",
    "pp": "Man-advantage formation — where PP shots come from",
    "pk": "Short-handed shape — how you take away time and space",
}

# Legacy aggression sliders (Tkinter TacticsView parity). They still feed
# the sim: tactic_even_strength/power_play/penalty_kill fold into
# resolve_team_tactics(), tactic_line_matching drives home-ice deployment,
# tactic_forecheck/tactic_offense are read by the shot engine.
TACTIC_GROUPS = [
    ("Even Strength", "tactic_even_strength", "Balanced",
     ["Very Defensive", "Defensive", "Balanced", "Offensive", "Very Offensive"],
     "5v5 play style"),
    ("Power Play", "tactic_power_play", "Offensive",
     ["Conservative", "Balanced", "Offensive", "Very Offensive"],
     "Man-advantage approach"),
    ("Penalty Kill", "tactic_penalty_kill", "Defensive",
     ["Very Defensive", "Defensive", "Balanced", "Aggressive"],
     "Short-handed defense"),
    ("Line Matching", "tactic_line_matching", "Standard",
     ["Conservative", "Standard", "Aggressive"],
     "Home-ice line deployment vs score state"),
    ("Forecheck", "tactic_forecheck", "2-1-2",
     ["2-1-2", "1-2-2", "1-4"],
     "Pressure scheme when the other team has the puck"),
    ("Offensive Zone", "tactic_offense", "Spread",
     ["Overload", "Umbrella", "Spread", "Crash the Net"],
     "5v5 attacking shape — where your shots come from"),
]

_ES_ATTACK = {'Very Defensive': 0.94, 'Defensive': 0.97, 'Balanced': 1.0,
              'Offensive': 1.04, 'Very Offensive': 1.08}
# Mirrors tactics.resolve_team_tactics: ratio-neutral (defense mirrors
# attack; the slider trades event level/pace, not free goal ratio).
_ES_DEFENSE = {'Very Defensive': 0.94, 'Defensive': 0.97, 'Balanced': 1.0,
               'Offensive': 1.04, 'Very Offensive': 1.08}
_PP_MULT = {'Conservative': 0.96, 'Balanced': 1.0, 'Offensive': 1.05,
            'Very Offensive': 1.10}
_PK_DIV = {'Very Defensive': 1.10, 'Defensive': 1.05, 'Balanced': 1.0,
           'Aggressive': 0.96}

# Engine-multiplier badges: (key, label, invert). invert=True means a
# *lower* multiplier is better (chances allowed, PK suppression).
ENGINE_BADGES = [
    ("attack", "Attack", False),
    ("defense", "Chances allowed", True),
    ("pace", "Pace", False),
    ("shot_vol", "Shot volume", False),
    ("shot_qual", "Shot quality", False),
    ("pp", "PP", False),
    ("pk", "PK suppression", True),
    ("pressure", "Pressure", False),
]

GOOD = TOKENS["good"]
WARN = TOKENS["warn"]
BAD = TOKENS["danger"]
DIM = TOKENS["muted"]

# Fallback practice labels if dressing_room can't be imported (it pulls in
# customtkinter at module scope, which may be absent in some environments).
_PRACTICE_FOCI_FALLBACK = {
    "special_teams": "Special Teams",
    "conditioning": "Conditioning",
    "systems": "Systems",
    "skills": "Skills",
    "recovery": "Recovery",
}
_PRACTICE_INT_FALLBACK = {
    "light": "Light",
    "moderate": "Moderate",
    "hard": "Hard",
    "brutal": "Brutal",
}


class TacticsScreen(BaseScreen):
    title = "Tactics"

    # ------------------------------------------------------------ framework

    def __init__(self, game, main_window, parent=None):
        self._gm = None
        self._team = None
        self._practice_focus = "systems"
        self._practice_intensity = "moderate"
        self._foci_labels = dict(_PRACTICE_FOCI_FALLBACK)
        self._int_labels = dict(_PRACTICE_INT_FALLBACK)
        # Staged tactical changes (category -> new system key), mirroring
        # mainline tactics_window._pending. Clicks stage while the coach owns
        # the whiteboard; Suggest / Enforce / Take Over consume them.
        self._pending = {}
        # Staged legacy game-management slider changes (attr -> value). The
        # legacy pills carry plain team attributes (tactic_even_strength,
        # ...), not whiteboard catalog keys, so they can't ride in
        # self._pending -- the reputation engine applies that map via
        # tactics.set_team_system, which is a no-op for unknown categories.
        # They stage in this parallel map, consumed at the same commit
        # points (Suggest accept / Enforce / Take Over).
        self._pending_legacy = {}
        # Response lines that survive tab rebuilds (mainline _response_text).
        self._coach_msg = ""
        self._systems_msg = ""
        self._legacy_msg = ""
        # Human-readable group titles for the legacy staging message.
        self._legacy_labels = {attr: title
                               for title, attr, _d, _v, _h in TACTIC_GROUPS}
        # T2: double-click-guard timestamps live ON THE PILL
        # (pill._last_dblclick), set at creation. Qt still emits clicked()
        # on release after a handled double-click -- the pill records when
        # its own dblclick was handled so _on_module_pill_clicked can
        # ignore that trailing click. A single global timestamp swallowed
        # single clicks on NEIGHBORING pills within 300ms of any handled
        # double-click, so it was replaced with the per-pill version.
        # T6: identity of the team _pending was staged for -- pending is
        # cleared whenever the resolved team changes (career switches).
        self._pending_team_marker = None
        super().__init__(game, main_window, parent)

    def _resolve_team(self):
        gm = getattr(self.game, "game_manager", None) or self.game
        self._gm = gm
        self._team = (getattr(gm, "user_team", None)
                      or getattr(self.game, "user_team", None))
        # T6: staged changes belong to one team. If the resolved team
        # changed (career switch in the same session), drop the pending
        # map rather than letting another career's stages leak onto it.
        team = self._team
        # By name: a multiplayer sync swaps in a new object for the same club.
        marker = (getattr(team, "team_name", None)
                  if team is not None else None)
        if marker != self._pending_team_marker:
            self._pending.clear()
            # T6: legacy stages belong to the same team -- drop them too.
            self._pending_legacy.clear()
            self._legacy_msg = ""
            self._pending_team_marker = marker
        return self._team

    def _head_coach(self, team):
        for s in safe_call(lambda: list(getattr(team, "staff", [])), [],
                           context="tactics/head_coach") or []:
            if "head coach" in _staff_role_str(s).lower():
                return s
        return None

    def _team_context(self):
        """Record/team-shape context for the personality engine.

        Mirrors mainline tactics_window._team_context(): drives the
        control_need reactions in take_over_tactics / enforce_tactics
        (e.g. overruling an authoritarian on a winning team stings more).
        """
        ctx = {"win_pct": 0.5, "losing_streak": 0}
        try:
            gm = getattr(self.game, "game_manager", None) or self.game
            league = getattr(gm, "league", None) or getattr(self.game, "league", None)
            st = (getattr(league, "standings", {}) or {}).get(
                getattr(self._team, "team_name", ""), {})
            w = st.get("W", st.get("Wins", 0))
            l = st.get("L", st.get("Losses", 0))
            otl = st.get("OTL", 0)
            ctx["win_pct"] = w / max(1, w + l + otl)
            ctx["losing_streak"] = self._losing_streak(gm)
        except Exception:
            pass
        return ctx

    def _losing_streak(self, gm):
        """Games lost in a row, overtime included, from the results."""
        name = getattr(self._team, "team_name", "")
        lost = 0
        for game in reversed(getattr(gm, "game_results", None) or []):
            home, away = (getattr(game.get(side), "team_name",
                                  game.get(side))
                          for side in ("home_team", "away_team"))
            if name not in (home, away):
                continue
            ours, theirs = game.get("home_score", 0), game.get("away_score", 0)
            if name == away:
                ours, theirs = theirs, ours
            if ours >= theirs:
                break
            lost += 1
        return lost

    def _push_tactics_news(self, text):
        """Post a tactics headline to the news feed (mainline parity)."""
        if not text:
            return
        try:
            add_news = getattr(self.main_window, "add_news", None) \
                or getattr(self.game, "add_news", None)
            if callable(add_news):
                add_news(f"Tactics: {text}")
        except Exception:
            pass

    def _skaters(self, team):
        roster = safe_call(lambda: list(team.roster), [],
                           context="tactics/skaters") or []
        from tactics import _is_goalie_pos
        return [p for p in roster if not _is_goalie_pos(p)]

    def _games_played(self, team):
        """Games this team has actually played (0 in preseason)."""
        # Standings first: W+L+OTL is the team's real GP.
        try:
            gm = getattr(self.game, "game_manager", None) or self.game
            league = getattr(gm, "league", None) \
                or getattr(self.game, "league", None)
            st = (getattr(league, "standings", {}) or {}).get(
                getattr(team, "team_name", ""), {}) or {}
            gp = sum(int(st.get(k, 0) or 0)
                     for k in ("W", "Wins", "L", "Losses", "OTL"))
            # "Wins"/"Losses" duplicate W/L in some shapes; only
            # count the long keys when the short ones are absent.
            if st.get("W") is not None or st.get("L") is not None:
                gp = (int(st.get("W", 0) or 0)
                      + int(st.get("L", 0) or 0)
                      + int(st.get("OTL", 0) or 0))
            if gp:
                return gp
        except Exception:
            pass
        try:
            gp = sum(int(getattr(team, a, 0) or 0)
                     for a in ("wins", "losses", "ot_losses"))
            if gp:
                return gp
        except Exception:
            pass
        try:
            return max([int(getattr(getattr(p, "stats", None),
                                    "games_played", 0) or 0)
                        for p in (getattr(team, "roster", None) or [])]
                       or [0])
        except Exception:
            return 0

    def _build_body(self):
        intro = QLabel(
            "Seven whiteboard modules drive the engine — pick each "
            "phase's system, or install a whole identity in one click.")
        style_text(intro, "text_soft", 13)
        intro.setWordWrap(True)
        self._layout.addWidget(intro)

        self._tabs = QTabWidget()
        self._tab_widgets = {}
        for key, label in (("systems", "Systems"), ("identity", "Identity"),
                           ("why", "Post-Game Why"),
                           ("analyst", "Analyst"), ("coach", "Coach"),
                           ("practice", "Practice")):
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.NoFrame)
            body = QWidget()
            lay = QVBoxLayout(body)
            # SetMinimumSize: body's minimum tracks content, so the
            # scroll area sizes it past the viewport on the FIRST
            # layout pass. Without it the first frame squeezed all
            # 13 module/game-management cards into the viewport as
            # thin empty lines (hub cycle1) until a second event
            # turn delivered the LayoutRequest resize.
            lay.setSizeConstraint(QLayout.SetMinimumSize)
            lay.setSpacing(14)
            lay.setContentsMargins(4, 4, 4, 4)
            scroll.setWidget(body)
            self._tab_widgets[key] = (scroll, body, lay)
            self._tabs.addTab(scroll, label)
        # Beta9 perf: refresh() rebuilt all 5 tabs and every tab
        # click re-ran it. Now refresh marks tabs dirty + builds the
        # visible one; switching builds that tab fresh from current
        # state (staged/applied changes included, as before).
        self._tab_keys = ["systems", "identity", "why", "analyst",
                          "coach", "practice"]
        self._dirty_tabs = set(self._tab_keys)
        self._tabs.currentChanged.connect(self._on_tab_changed)
        self._layout.addWidget(self._tabs, 1)

    def _on_tab_changed(self, idx):
        key = self._tab_keys[idx]
        if key in getattr(self, "_dirty_tabs", set()):
            if self._resolve_team() is None or _tx is None:
                return
            self._refresh_practice_labels()
            self._build_tab(key)

    def _build_tab(self, key):
        builders = {
            "systems": self._rebuild_systems_tab,
            "identity": self._rebuild_identity_tab,
            "why": self._rebuild_why_tab,
            "analyst": self._rebuild_analyst_tab,
            "coach": self._rebuild_coach_tab,
            "practice": self._rebuild_practice_tab,
        }
        _scroll, _body, lay = self._tab_widgets[key]
        self._clear_layout(lay)
        try:
            builders[key](lay)
        except Exception:
            lay.addWidget(QLabel("Couldn't load this tab."))
        if key == "systems":
            lay.addStretch(1)
        self._dirty_tabs.discard(key)

    def _rebuild_why_tab(self, lay):
        team = self._team
        gp = self._games_played(team) if team is not None else 0
        fam_raw = safe_call(
            lambda: float(getattr(team, "tactics_familiarity", 85)), 85,
            context="tactics/familiarity")
        fam, _capped = _display_familiarity(fam_raw, gp)
        active = safe_call(lambda: _tx.matching_identity(team),
                           context="tactics/matching_identity")
        preset = "Custom mix"
        try:
            if active:
                preset = _humanize(
                    _tx.IDENTITY_PRESETS.get(active, {}).get(
                        "name", active))
        except Exception:
            pass
        strip = QLabel(
            f"<b>Identity:</b> {preset} &nbsp;·&nbsp; "
            f"<b>Familiarity:</b> {fam:.0f}/100 &nbsp;·&nbsp; "
            f"<b>Games played:</b> {gp}"
            + (" &nbsp;·&nbsp; Preseason: the why report needs a "
               "played game — sim or watch one and it fills in."
               if gp == 0 else ""))
        style_text(strip, "text_soft", 13, 600)
        strip.setWordWrap(True)
        strip.setObjectName("tile")
        lay.addWidget(strip)
        from native_ui.screens.tactical_report_tab import TacticalReportTab
        tab = TacticalReportTab(self.game, self.main_window)
        self._why_tab = tab
        lay.addWidget(tab, 1)
        tab.refresh()

    def refresh(self):
        team = self._resolve_team()
        if team is None or _tx is None:
            return
        # Practice tab labels refresh (cheap; keep import guarded)
        self._refresh_practice_labels()
        self._dirty_tabs = set(self._tab_keys)
        self._build_tab(self._tab_keys[self._tabs.currentIndex()])

    @staticmethod
    def _clear_layout(lay):
        clear_layout(lay)

    @staticmethod
    def _section(title, lay):
        head = QLabel(sentence(title))
        head.setObjectName("section-header")
        lay.addWidget(head)

    # ---------------------------------------------------------------- pill

    def _make_pill(self, text, active=False):
        # "&&" escapes the Qt mnemonic: a bare "&" in a system name
        # ("Cycle & Point-Shot") rendered as an underscore.
        btn = QPushButton(str(text).replace("&", "&&"))
        btn.setCursor(Qt.PointingHandCursor)
        btn.setCheckable(True)
        btn.setChecked(active)
        self._style_pill(btn)
        return btn

    @staticmethod
    def _style_pill(btn):
        btn.setObjectName("chip-btn")  # shared theme pill style

    # ------------------------------------------------------------- systems

    def _rebuild_systems_tab(self, lay):
        team = self._team
        try:
            tk = _tx.ensure_team_tactics(team)
        except Exception:
            tk = {}

        # ---- status bar
        bar = QHBoxLayout()
        bar.setSpacing(16)
        active = safe_call(lambda: _tx.matching_identity(team),
                           context="tactics/matching_identity")
        preset_name = "Custom mix"
        try:
            if active:
                preset_name = _humanize(
                    _tx.IDENTITY_PRESETS.get(active, {}).get(
                        "name", active))
        except Exception:
            pass
        fam_raw = safe_call(
            lambda: float(getattr(team, "tactics_familiarity", 85)), 85,
            context="tactics/familiarity")
        gp = self._games_played(team)
        fam, fam_capped = _display_familiarity(fam_raw, gp)
        control = safe_call(lambda: _tx.get_tactics_control(team), "coach",
                            context="tactics/get_control")
        roster_fit = safe_call(lambda: _tx.team_system_fit(team),
                               context="tactics/system_fit")
        self._status_chip(bar, "Identity", preset_name)
        fam_col = GOOD if fam >= 70 else WARN if fam >= 50 else BAD
        fam_note = ("Preseason — builds with games" if gp == 0
                    else f"{gp} GP — still building" if fam_capped
                    else "")
        fam_lab = QLabel(
            f"<span style='color:{DIM};font-size:11px;'>Familiarity</span><br>"
            f"<b style='color:{fam_col};font-size:15px;'>{fam:.0f}/100</b>"
            + (f"<br><span style='color:{DIM};font-size:11px;'>"
               f"{fam_note}</span>" if fam_note else ""))
        fam_bar = QProgressBar()
        fam_bar.setRange(0, 100)
        fam_bar.setValue(int(fam))
        fam_bar.setTextVisible(False)
        fam_bar.setFixedSize(90, 6)
        fam_bar.setStyleSheet(
            f"QProgressBar {{ background: {TOKENS['panel_alt']}; border-radius: 4px; "
            f"height: 6px; }} "
            f"QProgressBar::chunk {{ background: {fam_col}; "
            f"border-radius: 3px; }}")
        fam_box = QVBoxLayout()
        fam_box.addWidget(fam_lab)
        fam_box.addWidget(fam_bar)
        bar.addLayout(fam_box)
        self._status_chip(bar, "Whiteboard",
                          "You (GM)" if control == "gm" else "Coach")
        self._status_chip(bar, "Roster fit",
                          f"{_fit_pct(roster_fit)}%"
                          if roster_fit is not None else "—")
        bar.addStretch(1)
        lay.addLayout(bar)

        # ---- module cards
        self._section("Whiteboard Modules", lay)
        hint = QLabel(
            "Click to install · double-click for the scout report. "
            "Coach owns the board? Clicks stage — Suggest, Enforce, "
            "or Take Over on the Coach tab.")
        style_text(hint, "text_soft", 12.5)
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self._systems_out = QLabel(self._systems_msg)
        style_text(self._systems_out, WARN, 12)
        self._systems_out.setWordWrap(True)
        self._systems_out.setVisible(bool(self._systems_msg))
        lay.addWidget(self._systems_out)

        for cat, _label, _attr in _tx.ALL_CATEGORIES:
            catalog = _tx.CATALOGS.get(cat, {})
            current = tk.get(cat) if isinstance(tk, dict) else None
            card = QGroupBox(CATEGORY_LABELS.get(cat, _humanize(cat)))
            card_lay = QVBoxLayout(card)
            hint_lab = QLabel(CATEGORY_HINTS.get(cat, ""))
            style_text(hint_lab, "muted", 12)
            hint_lab.setWordWrap(True)
            card_lay.addWidget(hint_lab)

            cur = catalog.get(current, {})
            cur_name = _humanize(cur.get("name", current or "—"))
            cur_trade = safe_call(lambda: _tx.system_tradeoffs(cat, current), "",
                                  context="tactics/system_tradeoffs")
            running = QLabel(
                f"Running: <b>{cur_name}</b>"
                + (f" <span style='color:{WARN};'>"
                   f"({_humanize(cur_trade)})</span>"
                   if cur_trade else ""))
            style_text(running, "text_soft", 12.5)
            running.setWordWrap(True)
            card_lay.addWidget(running)

            pill_row = FlowLayout(spacing=6)
            pills_wrap = QWidget()
            pills_wrap.setLayout(pill_row)

            # Inspector detail (blurb / tradeoffs / fit / exemplars)
            # Collapsed by default: seven always-open scout reports
            # were a wall of text. Double-click a pill to open one.
            detail = QLabel(
                self._system_detail_text(cat, current, current,
                                         catalog, team))
            style_text(detail, "text_soft", 12.5)
            detail.setWordWrap(True)
            detail.setVisible(False)

            for skey, s in catalog.items():
                pill = self._make_pill(_humanize(s.get("name", skey)),
                                       # A staged change shows as the
                                       # selected one (mainline parity).
                                       active=(skey == self._pending.get(
                                           cat, current)))
                pill.setProperty("sys_key", skey)
                pill.setToolTip(_humanize(s.get("blurb", "")))
                pill.installEventFilter(self)
                # single-click installs; dblclick opens the inspector
                # instead (disambiguated with a short timer).
                pill._pending = None
                # T2: per-pill double-click-guard timestamp (see __init__).
                pill._last_dblclick = 0.0
                pill._cat = cat
                pill._detail = detail
                pill.clicked.connect(self._on_module_pill_clicked)
                pill_row.addWidget(pill)
            card_lay.addWidget(pills_wrap)
            card_lay.addWidget(detail)
            lay.addWidget(card)

        # ---- legacy game-management sliders
        self._section("Game Management", lay)
        sub = QLabel(
            "Aggression sliders and home-ice deployment — they still "
            "fold into the engine.")
        style_text(sub, "text_soft", 12.5)
        lay.addWidget(sub)
        self._legacy_out = QLabel(self._legacy_msg)
        style_text(self._legacy_out, WARN, 12)
        self._legacy_out.setWordWrap(True)
        self._legacy_out.setVisible(bool(self._legacy_msg))
        lay.addWidget(self._legacy_out)
        for title, attr, default, values, hint_text in TACTIC_GROUPS:
            box = QGroupBox(title)
            box_lay = QVBoxLayout(box)
            desc = QLabel(hint_text)
            style_text(desc, "muted", 12)
            box_lay.addWidget(desc)
            row = FlowLayout(spacing=6)
            current = safe_call(lambda: getattr(team, attr, default), default,
                                context="tactics/legacy_attr")
            if not safe_call(lambda: hasattr(team, attr), False,
                             context="tactics/legacy_attr"):
                safe_call(lambda: setattr(team, attr, current),
                          context="tactics/legacy_attr")
            for v in values:
                pill = self._make_pill(
                    _humanize(v),
                    # A staged change shows as the selected one (mainline
                    # parity), same as the whiteboard module pills.
                    active=(v == self._pending_legacy.get(attr, current)))
                pill.setProperty("tactic_attr", attr)
                pill.setProperty("tactic_value", v)
                pill.setProperty("tactic_default", default)
                pill.clicked.connect(self._on_legacy_pill_clicked)
                row.addWidget(pill)
            wrap = QWidget()
            wrap.setLayout(row)
            box_lay.addWidget(wrap)
            lay.addWidget(box)

        # ---- expected impact
        self._section("Expected Impact", lay)
        engine = safe_call(lambda: _tx.resolve_team_tactics(team), {},
                           context="tactics/resolve") or {}
        eng_lab = QLabel("Engine multipliers from the seven modules:")
        style_text(eng_lab, "text_soft", 12.5)
        lay.addWidget(eng_lab)
        badges = FlowLayout(spacing=6)
        shown = False
        for key, label, invert in ENGINE_BADGES:
            v = engine.get(key)
            if v is None or not isinstance(v, (int, float)):
                continue
            shown = True
            pct = round((v - 1.0) * 100)
            good = (pct < 0) if invert else (pct > 0)
            col = GOOD if good else BAD if pct != 0 else DIM
            sign = "+" if pct >= 0 else ""
            b = QLabel(f"<b style='color:{col};'>{label} {sign}{pct}%</b>")
            style_text(b, None, 12, None, extra=f"background:{TOKENS['panel_alt']}; border:1px solid {TOKENS['border_strong']}; border-radius:10px; padding:5px 10px;")
            badges.addWidget(b)
        if not shown:
            badges.addWidget(QLabel("—"))
        lay.addLayout(badges)

        id_lines = safe_call(lambda: _tx.describe_team_tactics(team), [],
                           context="tactics/describe") or []
        id_lab = QLabel("Identity: " + (
            " · ".join(_humanize(x) for x in id_lines)
            if id_lines else "—"))
        style_text(id_lab, "text_soft", 12.5)
        id_lab.setWordWrap(True)
        lay.addWidget(id_lab)

        for line in self._impact_lines(team):
            il = QLabel(_humanize(line))
            style_text(il, "text_soft", 12.5)
            il.setWordWrap(True)
            lay.addWidget(il)

    def _system_detail_text(self, cat, skey, current, catalog, team):
        s = catalog.get(skey, {})
        blurb = _humanize(s.get("blurb", ""))
        # First sentence only — the full blurb lives in the tooltip.
        if ". " in blurb:
            blurb = blurb.split(". ")[0] + "."
        if len(blurb) > 160:
            blurb = blurb[:157].rstrip() + "…"
        trade = _humanize(safe_call(
            lambda: _tx.system_tradeoffs(cat, skey), "",
            context="tactics/system_tradeoffs"))
        ex = s.get("exemplars", []) or []
        fit_txt = ""
        try:
            skaters = self._skaters(team)
            if skaters:
                fit = (sum(_tx.player_system_fit(p, skey, cat)
                           for p in skaters) / len(skaters))
                if skey == current:
                    fit_txt = f"Roster fit {_fit_pct(fit)}%"
                else:
                    cur_fit = (sum(_tx.player_system_fit(p, current, cat)
                                   for p in skaters) / len(skaters)) \
                        if current else fit
                    d = _fit_pct(fit) - _fit_pct(cur_fit)
                    fit_txt = (f"Roster fit {_fit_pct(fit)}% "
                               f"({d:+d} vs current)")
        except Exception:
            pass
        head = f"<b>{_humanize(s.get('name', skey))}</b>"
        if fit_txt:
            head += f" · <b>{fit_txt}</b>"
        lines = [head]
        if blurb:
            lines.append(blurb)
        if trade:
            lines.append(
                f"<span style='color:{WARN};'>{trade}</span>")
        if ex:
            lines.append("Run by: " + ", ".join(
                _humanize(x) for x in ex))
        return "<br>".join(lines)

    def _status_chip(self, lay, label, value):
        lab = QLabel(
            f"<span style='color:{DIM};font-size:11px;'>"
            f"{label}</span><br>"
            f"<b style='font-size:15px;'>{value}</b>")
        lay.addWidget(lab, 0, Qt.AlignTop)

    def _impact_lines(self, team):
        es = safe_call(lambda: getattr(team, 'tactic_even_strength', 'Balanced'), 'Balanced',
                       context="tactics/legacy_attr")
        pp = safe_call(lambda: getattr(team, 'tactic_power_play', 'Offensive'), 'Offensive',
                       context="tactics/legacy_attr")
        pk = safe_call(lambda: getattr(team, 'tactic_penalty_kill', 'Defensive'), 'Defensive',
                       context="tactics/legacy_attr")
        lm = safe_call(lambda: getattr(team, 'tactic_line_matching', 'Standard'), 'Standard',
                       context="tactics/legacy_attr")
        fc = safe_call(lambda: getattr(team, 'tactic_forecheck', '2-1-2'), '2-1-2',
                       context="tactics/legacy_attr")
        off = safe_call(lambda: getattr(team, 'tactic_offense', 'Spread'), 'Spread',
                        context="tactics/legacy_attr")
        atk = (_ES_ATTACK.get(es, 1.0) - 1.0) * 100
        allowed = (_ES_DEFENSE.get(es, 1.0) - 1.0) * 100
        pp_mult = _PP_MULT.get(pp, 1.05)
        pk_effect = (1.0 / _PK_DIV.get(pk, 1.05) - 1.0) * 100
        return [
            f"Even strength: chance quality {atk:+.0f}%, chances allowed {allowed:+.0f}%",
            f"Power play ({pp}): chance quality {(pp_mult - 1.0) * 100:+.0f}% (before opponent's PK)",
            f"Penalty kill ({pk}): opponent chances {pk_effect:+.0f}% when shorthanded",
            f"Line matching ({lm}): " + (
                "top lines sheltered when leading, leaned on when trailing" if lm == "Aggressive"
                else "standard rotation" if lm == "Standard"
                else "even ice time regardless of score"),
            f"Forecheck ({fc}): " + (
                "heavy pressure on breakouts, more risk" if fc == "2-1-2"
                else "balanced pressure through the neutral zone" if fc == "1-2-2"
                else "concede the zone, protect the middle"),
            f"Offensive zone ({off}): " + (
                "numbers to the strong side, slot chances" if off == "Overload"
                else "point shots through traffic" if off == "Umbrella"
                else "balanced looks from everywhere" if off == "Spread"
                else "net-front chaos, tips and rebounds"),
        ]

    # -- module pill interactions -----------------------------------

    def eventFilter(self, obj, event):
        # Disambiguate single vs double click on module pills:
        # single click installs, double click opens the inline inspector.
        if event.type() == QEvent.MouseButtonDblClick:
            t = getattr(obj, "_pending", None)
            if t is not None and t.isActive():
                t.stop()
            # T2: Qt still emits clicked() on release after the double
            # click -- record the timestamp ON THE PILL so
            # _on_module_pill_clicked ignores only that pill's trailing
            # click instead of starting a new timer nothing cancels (which
            # would install the system anyway). A global timestamp here
            # swallowed single clicks on neighboring pills too.
            obj._last_dblclick = time.monotonic()
            self._show_inspector(obj)
            return True
        return super().eventFilter(obj, event)

    def _on_module_pill_clicked(self):
        pill = self.sender()
        if pill is None:
            return
        # T2: ignore the clicked() that trails a handled double-click.
        # The guard is per-pill: only this pill's own double-click
        # suppresses its trailing click, so fast clicks on neighboring
        # pills still go through.
        if time.monotonic() - getattr(pill, "_last_dblclick", 0.0) < 0.3:
            return
        old = getattr(pill, "_pending", None)
        if old is not None and old.isActive():
            old.stop()
        t = QTimer(self)
        t.setSingleShot(True)
        t.timeout.connect(lambda: self._install_module(pill))
        pill._pending = t
        t.start(250)

    def _show_inspector(self, pill):
        try:
            cat = pill._cat
            skey = pill.property("sys_key")
            team = self._team
            catalog = _tx.CATALOGS.get(cat, {})
            current = safe_call(lambda: _tx.team_tactics(team).get(cat),
                                context="tactics/team_tactics")
            pill._detail.setText(
                self._system_detail_text(cat, skey, current, catalog, team))
            pill._detail.setVisible(True)
        except Exception:
            pass

    def _apply_system_change(self, cat, skey, operation):
        """Apply a whiteboard system change through the canonical ownership flow.

        - GM owns the whiteboard -> apply directly via ``tactics.set_team_system``.
        - Coach owns it -> STAGE the change in ``self._pending`` (mainline
          tactics_window parity); it flows through Suggest / Enforce /
          Take Over from the Coach tab. Control never flips here.
        - Reputation service unavailable while the coach owns the whiteboard ->
          block the mutation and show an actionable error instead of silently
          bypassing coach consequences.
        """
        team = self._team
        if _tx is None:
            modal.warning(
                self, "Tactics",
                "The tactics engine is unavailable. No changes were made.")
            return False
        control = safe_call(
            lambda: _tx.get_tactics_control(team), "coach",
            context="tactics/get_control")
        if control == "gm":
            if self._mp_send_or_warn("Tactics", "set_tactics", {
                    "tactics": {"modules": {cat: skey}}}):
                return True
            _tx.set_team_system(team, cat, skey)
            self._pending.pop(cat, None)
            return True
        # Coach owns the whiteboard: stage, don't suggest immediately.
        if _rs is None:
            modal.warning(
                self, "Tactics",
                "The coach owns the whiteboard, but the reputation service "
                "is unavailable, so the change cannot be proposed to the "
                "coach. No changes were made. Restart the application and "
                "try again.")
            return False
        try:
            current = (safe_call(lambda: _tx.team_tactics(team), {},
                                 context="tactics/team_tactics") or {}).get(cat)
        except Exception:
            current = None
        if skey == current:
            self._pending.pop(cat, None)
            self._systems_msg = ""
            self.refresh()
            return True
        self._pending[cat] = skey
        try:
            sname = _humanize(_tx.CATALOGS.get(cat, {}).get(skey, {})
                              .get("name", skey))
        except Exception:
            sname = _humanize(skey)
        self._systems_msg = (
            f"Staged: {CATEGORY_LABELS.get(cat, _humanize(cat))} "
            f"→ {sname}. "
            "Go to the Coach tab to Suggest, Enforce, or Take Over.")
        self.refresh()
        return False

    def _install_module(self, pill):
        try:
            cat = pill._cat
            skey = pill.property("sys_key")
            self._apply_system_change(cat, skey, "install_module")
        except Exception:
            pass
        self.refresh()

    def _apply_legacy_tactic_change(self, attr, value, default, operation):
        """Apply a legacy game-management slider change through the canonical
        ownership flow (mirrors _apply_system_change).

        - GM owns the whiteboard -> apply directly via setattr.
        - Coach owns it -> STAGE the change in ``self._pending_legacy``
          (attr -> value); it flows through Suggest / Enforce / Take Over
          from the Coach tab. Control never flips here.
        - Reputation service unavailable while the coach owns the
          whiteboard -> block the mutation and show an actionable error
          instead of silently bypassing coach consequences (fail closed).
        """
        team = self._team
        if team is None:
            modal.warning(
                self, "Tactics",
                "No team is loaded. No changes were made.")
            return False
        if _tx is None:
            modal.warning(
                self, "Tactics",
                "The tactics engine is unavailable. No changes were made.")
            return False
        control = safe_call(
            lambda: _tx.get_tactics_control(team), "coach",
            context="tactics/get_control")
        if self._mp_host_only("Tactics"):
            return False
        if control == "gm":
            try:
                setattr(team, attr, value)
            except Exception:
                pass
            self._pending_legacy.pop(attr, None)
            self._legacy_msg = ""
            return True
        # Coach owns the whiteboard: stage, never write directly.
        if _rs is None:
            self._warn_rs_unavailable("legacy game-management change")
            return False
        current = safe_call(lambda: getattr(team, attr, default), default,
                            context="tactics/legacy_attr")
        if value == current:
            self._pending_legacy.pop(attr, None)
            self._legacy_msg = ""
            self.refresh()
            return True
        self._pending_legacy[attr] = value
        label = self._legacy_labels.get(attr, attr)
        self._legacy_msg = (
            f"Staged: {label} → {_humanize(value)}. "
            "Go to the Coach tab to Suggest, Enforce, or Take Over.")
        self.refresh()
        return False

    def _apply_staged_legacy(self):
        """Commit staged legacy game-management changes via setattr.

        Called at the same commit points that consume ``self._pending``
        (Suggest accept / Enforce / Take Over). Returns the count applied.
        """
        team = self._team
        staged = list(self._pending_legacy.items())
        self._pending_legacy.clear()
        self._legacy_msg = ""
        if team is None:
            return 0
        n = 0
        for attr, value in staged:
            try:
                setattr(team, attr, value)
                n += 1
            except Exception:
                pass
        return n

    def _on_legacy_pill_clicked(self):
        pill = self.sender()
        if pill is None:
            return
        try:
            attr = pill.property("tactic_attr")
            value = pill.property("tactic_value")
            default = pill.property("tactic_default")
            if attr and attr.startswith("tactic_"):
                self._apply_legacy_tactic_change(attr, value, default,
                                                 "legacy_pill")
        except Exception:
            pass
        self.refresh()

    # ------------------------------------------------------------ identity

    def _rebuild_identity_tab(self, lay):
        team = self._team
        sub = QLabel(
            "One click installs all seven modules. Familiarity dips, "
            "then rebuilds as the room learns it.")
        style_text(sub, "text_soft", 12.5)
        sub.setWordWrap(True)
        lay.addWidget(sub)
        active = safe_call(lambda: _tx.matching_identity(team),
                           context="tactics/matching_identity")
        # Two VBox columns, not QGridLayout: grid rows collapse
        # inside this scroll area's SetMinimumSize layout.
        _cols = [QVBoxLayout(), QVBoxLayout()]
        for _col in _cols:
            _col.setSpacing(12)
        for _idx, (key, p) in enumerate(_tx.IDENTITY_PRESETS.items()):
            box = QGroupBox(_humanize(p.get("name", key)).replace("&", "&&"))
            bl = QVBoxLayout(box)
            head_row = QHBoxLayout()
            tag = QLabel(_humanize(p.get("tagline", "")))
            style_text(tag, "muted", 12, None, italic=True)
            head_row.addWidget(tag)
            head_row.addStretch(1)
            if active == key:
                badge = QLabel("Installed")
                style_text(badge, GOOD, 11, "bold", extra=f"border:1px solid {GOOD}; border-radius:8px; padding:2px 8px;")
                head_row.addWidget(badge)
            bl.addLayout(head_row)
            _blurb = _humanize(p.get("blurb", ""))
            if ". " in _blurb:
                _blurb = _blurb.split(". ")[0] + "."
            blurb = QLabel(_blurb)
            blurb.setToolTip(_humanize(p.get("blurb", "")))
            style_text(blurb, "text_soft", 12.5)
            blurb.setWordWrap(True)
            bl.addWidget(blurb)
            mods = p.get("modules", {})
            grid = QGridLayout()
            for i, (c, s) in enumerate(mods.items()):
                sname = _humanize(
                    _tx.CATALOGS.get(c, {}).get(s, {}).get("name", s))
                cell = QLabel(
                    f"<span style='color:{DIM};'>"
                    f"{CATEGORY_LABELS.get(c, _humanize(c))}</span>"
                    f"<br><b>{sname}</b>")
                style_text(cell, None, 12)
                grid.addWidget(cell, i // 4, i % 4)
            bl.addLayout(grid)
            ex = p.get("exemplars", []) or []
            if ex:
                ex_lab = QLabel("Exemplars: " + ", ".join(
                    _humanize(x) for x in ex))
                style_text(ex_lab, "muted", 11.5)
                ex_lab.setWordWrap(True)
                bl.addWidget(ex_lab)
            btn = QPushButton("Current Identity" if active == key
                              else "Install Identity")
            if active == key:
                btn.setEnabled(False)
            else:
                btn.setObjectName("primary-btn")
                btn.setCursor(Qt.PointingHandCursor)
                btn.setProperty("preset_key", key)
                btn.clicked.connect(self._on_install_preset)
            bl.addWidget(btn)
            _cols[_idx % 2].addWidget(box)
        _row = QHBoxLayout()
        _row.setSpacing(12)
        for _col in _cols:
            _col.addStretch(1)
            _row.addLayout(_col, 1)
        lay.addLayout(_row)
        gp = self._games_played(team)
        fam_raw = safe_call(
            lambda: float(getattr(team, "tactics_familiarity", 85)), 85,
            context="tactics/familiarity")
        fam, _capped = _display_familiarity(fam_raw, gp)
        fit = safe_call(lambda: _tx.team_system_fit(team),
                        context="tactics/system_fit")
        current = "Custom mix"
        try:
            if active:
                current = _humanize(_tx.IDENTITY_PRESETS.get(
                    active, {}).get("name", active))
        except Exception:
            pass
        strip = QLabel(
            f"<b>Running now:</b> {current} &nbsp;·&nbsp; "
            f"<b>Familiarity</b> {fam:.0f}/100"
            + (f" &nbsp;·&nbsp; <b>Roster fit</b> {_fit_pct(fit)}%"
               if fit is not None else "")
            + "<br>Installing a new identity dips familiarity, then "
              "it rebuilds as the room learns it. Mid-season, that "
              "dip is real games played muted — install in "
              "preseason or accept the learning curve. If the "
              "coach owns the whiteboard, installs stage for "
              "Suggest / Enforce / Take Over on the Coach tab.")
        style_text(strip, "text_soft", 13)
        strip.setWordWrap(True)
        strip.setObjectName("tile")
        lay.addWidget(strip)
        lay.addStretch(1)

    def _on_install_preset(self):
        btn = self.sender()
        if btn is None:
            return
        try:
            preset = btn.property("preset_key")
            meta = _tx.IDENTITY_PRESETS.get(preset, {})
            modules = meta.get("modules", {})
            control = safe_call(lambda: _tx.get_tactics_control(self._team),
                                "coach", context="tactics/get_control")
            if control == "gm":
                # The GM owns the whiteboard: install immediately.
                if self._mp_send_or_warn("Tactics", "set_tactics", {
                        "tactics": {"modules": dict(modules)}}):
                    return
                _tx.apply_identity_preset(self._team, preset)
                self._pending.clear()
            else:
                # Coach owns it: stage every differing module as pending
                # (mainline parity) -- Suggest / Enforce / Take Over consume
                # them from the Coach tab.
                try:
                    current = (safe_call(
                        lambda: _tx.team_tactics(self._team), {},
                        context="tactics/team_tactics") or {})
                except Exception:
                    current = {}
                n = 0
                for cat, key in modules.items():
                    catalog = _tx.CATALOGS.get(cat, {})
                    if key in catalog and current.get(cat) != key:
                        self._pending[cat] = key
                        n += 1
                name = _humanize(meta.get("name", preset))
                self._coach_msg = (
                    f"{name} staged ({n} modules) -- suggest it to the coach "
                    "or enforce it from the Coach tab." if n else
                    f"{name} already installed.")
        except Exception:
            pass
        self.refresh()

    # ------------------------------------------------------------ analyst

    def _rebuild_analyst_tab(self, lay):
        team = self._team
        coach = self._head_coach(team)
        sub = QLabel(
            "Suggestions from your roster, your coach, and film.")
        style_text(sub, "text_soft", 12.5)
        sub.setWordWrap(True)
        lay.addWidget(sub)

        cards = []
        fit_rows = []
        skaters = self._skaters(team)

        # 1. Roster-fit suggestions
        try:
            tk = _tx.team_tactics(team)
            for cat, _label, _attr in _tx.ALL_CATEGORIES:
                catalog = _tx.CATALOGS.get(cat, {})
                if not catalog or not skaters:
                    continue
                cur = tk.get(cat)
                fits = {}
                for skey in catalog:
                    try:
                        fits[skey] = (sum(_tx.player_system_fit(p, skey, cat)
                                          for p in skaters) / len(skaters))
                    except Exception:
                        fits[skey] = 1.0
                best = max(fits, key=lambda k: fits[k])
                fit_rows.append((
                    CATEGORY_LABELS.get(cat, _humanize(cat)),
                    _humanize(catalog.get(cur, {}).get("name", cur or "—")),
                    fits.get(cur, 1.0),
                    _humanize(catalog[best].get("name", best)),
                    fits[best]))
                if best != cur and fits[best] - fits.get(cur, 1.0) >= 0.04:
                    sys = catalog[best]
                    cards.append({
                        "kind": "roster",
                        "title": ("Personnel fit: "
                                  f"{_humanize(sys.get('name', best))}"),
                        "text": (f"Skaters grade {_fit_pct(fits[best])}% "
                                 f"in {_humanize(sys.get('name', best))} "
                                 f"vs {_fit_pct(fits.get(cur, 1.0))}% in "
                                 f"the current "
                                 f"{CATEGORY_LABELS.get(cat, _humanize(cat))} "
                                 f"system."),
                        "action_label": "Install it",
                        "action": ("system", cat, best),
                    })
                if len([c for c in cards if c["kind"] == "roster"]) >= 3:
                    break
        except Exception:
            pass

        # 2. Coach fit
        try:
            if coach is not None:
                prefs = _tx.ensure_coach_tactics(coach, team)
                mine = _tx.team_tactics(team)
                style = "Balanced"
                if _rs is not None:
                    style = _humanize(safe_call(
                        lambda: _rs.coach_style(coach).get("label", "Balanced"),
                        "Balanced", context="tactics/coach_style"))
                mism = []
                for cat, _label, _attr in _tx.ALL_CATEGORIES:
                    want = prefs.get(cat)
                    if want and want != mine.get(cat):
                        cat_dict = _tx.CATALOGS.get(cat, {})
                        mism.append(
                            f"{CATEGORY_LABELS.get(cat, _humanize(cat))}: "
                            f"prefers {_humanize(cat_dict.get(want, {}).get('name', want))}")
                fit = _tx.coach_tactics_fit(coach, team)
                cname = str(safe_call(lambda: getattr(coach, "full_name",
                                                 "Coach"), "Coach",
                                      context="tactics/coach_name"))
                if mism:
                    cards.append({
                        "kind": "coach",
                        "title": f"{cname} ({style}) disagrees with the whiteboard",
                        "text": (f"Coach-system fit {_fit_pct(fit)}% · "
                                 f"{len(mism)} of 7 modules differ: "
                                 + "; ".join(mism[:4])
                                 + (f" (+{len(mism) - 4} more)"
                                    if len(mism) > 4 else "")
                                 + "."),
                        "action_label": "Let the coach install those systems",
                        "action": ("hand_back_whiteboard",),
                    })
        except Exception:
            pass

        # 3. The next opponent: whose systems are answered
        try:
            from .systems_circumstance import SystemsCircumstanceScreen
            upcoming = SystemsCircumstanceScreen._next_game(
                self._gm.league, team, getattr(self._gm, "current_date", None))
            rival = next((c for c in (upcoming or ())[1:]
                          if getattr(c, "team_name", "")
                          not in ("", team.team_name)), None)
            if rival is not None:
                def _say(held):
                    return "; ".join(
                        f"{_system_name(own_cat, own)} against "
                        f"{_system_name(cat, theirs)}: {why}"
                        for cat, theirs, own_cat, own, why in held[:3])
                ours = _tx.answers_held(team, rival)
                theirs = _tx.answers_held(rival, team)
                lead = len(ours) - len(theirs)
                cards.append({
                    "kind": "opponent",
                    "title": (f"Next, {rival.team_name}: "
                              + ("you hold more answers" if lead > 0 else
                                 "they hold more answers" if lead < 0 else
                                 "even on paper")),
                    "text": ((f"You answer them with {_say(ours)}. "
                              if ours else
                              "None of your systems answers theirs. ")
                             + (f"They answer you with {_say(theirs)}. "
                                if theirs else
                                "Nothing of theirs answers yours. ")
                             + "Each answer is a small edge, and only as "
                               "good as the room knows the system."),
                    "action_label": None,
                    "action": None,
                })
        except Exception:
            pass

        # 3b. Opponent intel
        try:
            league = safe_call(lambda: self._gm.league,
                             context="tactics/league_teams")
            teams = safe_call(lambda: list(league.teams), [],
                              context="tactics/league_teams") or []
            hits = []
            for ai in teams:
                if ai is team:
                    continue
                if not getattr(ai, "tactical_intel", None):
                    continue
                for cat, sys_key, heat in _tx.damaging_user_systems(ai, team):
                    aname = safe_call(lambda: getattr(ai, "team_name", "?"), "?",
                                      context="tactics/league_teams")
                    sname = _humanize(_tx.CATALOGS.get(cat, {}).get(
                        sys_key, {}).get("name", sys_key))
                    hits.append((heat, aname,
                                 CATEGORY_LABELS.get(cat, _humanize(cat)),
                                 sname))
            hits.sort(reverse=True)
            for heat, aname, clabel, sname in hits[:2]:
                cards.append({
                    "kind": "opponent",
                    "title": f"Intel: your {clabel.lower()} is torching {aname}",
                    "text": (f"Your {sname} is at {heat:.1f}x the damage "
                             f"threshold against them. They've seen it "
                             f"on film — expect an answer soon."),
                    "action_label": None,
                    "action": None,
                })
            if not hits and teams:
                cards.append({
                    "kind": "opponent",
                    "title": "No damaging trends on film yet",
                    "text": ("Rivals need two meetings against a system "
                             "before it shows up here. Nothing is "
                             "consistently hurting anyone yet."),
                    "action_label": None,
                    "action": None,
                })
        except Exception:
            pass

        # 4. Familiarity (derived from games played, like the header)
        try:
            fam_raw = float(safe_call(
                lambda: getattr(team, "tactics_familiarity", 85), 85,
                context="tactics/familiarity"))
            gp = self._games_played(team)
            fam, _capped = _display_familiarity(fam_raw, gp)
            if fam < 70:
                cards.append({
                    "kind": "familiarity",
                    "title": (f"Room still learning ({fam:.0f}/100)"
                              + (" — preseason" if gp == 0 else "")),
                    "text": ("Edges play muted until the reads are "
                             "automatic. Familiarity ticks up every "
                             "game — avoid more changes until it "
                             "settles."),
                    "action_label": None,
                    "action": None,
                })
        except Exception:
            pass

        # Roster-fit board: every phase, current vs best fit --
        # the analyst's working, not just the conclusions.
        if fit_rows:
            self._section("Roster Fit by Phase", lay)
            fit_table = QTableWidget()
            fit_table.setColumnCount(5)
            fit_table.setHorizontalHeaderLabels(
                ["Phase", "Running", "Fit", "Best fit for this roster",
                 "Fit"])
            fit_table.setRowCount(len(fit_rows))
            fit_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            fit_table.verticalHeader().setVisible(False)
            fit_table.verticalHeader().setDefaultSectionSize(30)
            for i, (phase, cur_name, cur_fit, best_name, best_fit) \
                    in enumerate(fit_rows):
                vals = [phase, cur_name, f"{_fit_pct(cur_fit)}%",
                        best_name, f"{_fit_pct(best_fit)}%"]
                for j, val in enumerate(vals):
                    item = QTableWidgetItem(str(val))
                    if j in (2, 4):
                        item.setTextAlignment(Qt.AlignCenter)
                    if j == 4 and best_fit - cur_fit >= 0.04:
                        item.setForeground(QColor(TOKENS["good"]))
                    fit_table.setItem(i, j, item)
            fit_table.horizontalHeader().setSectionResizeMode(
                QHeaderView.Stretch)
            from .base import scaled as _scaled
            fit_table.setFixedHeight(
                _scaled(38) + _scaled(30) * len(fit_rows))
            lay.addWidget(fit_table)
            note = QLabel(
                "Fit is how this roster's skaters grade in each "
                "system. A green best-fit means switching buys "
                "4+ points of fit — the cards below say whether "
                "the analyst thinks it is worth it.")
            style_text(note, "muted", 12)
            note.setWordWrap(True)
            lay.addWidget(note)
        if not cards:
            empty = QLabel(
                "No analyst notes right now — roster fit, coach fit "
                "and film all look sound. Next step: none needed; "
                "notes appear when a system stops fitting the "
                "roster or a rival starts torching you.")
            style_text(empty, "text_soft", 13)
            empty.setWordWrap(True)
            lay.addWidget(empty)
        _card_cols = [QVBoxLayout(), QVBoxLayout()]
        for _col in _card_cols:
            _col.setSpacing(12)
        for _ci, card in enumerate(cards):
            box = QGroupBox()
            box.setProperty("untitled", "true")
            bl = QVBoxLayout(box)
            kind_lab = QLabel(sentence(_humanize(card["kind"])))
            style_text(kind_lab, "muted", 11)
            bl.addWidget(kind_lab)
            title_lab = QLabel(f"<b style='font-size:14px;'>{card['title']}</b>")
            title_lab.setWordWrap(True)
            bl.addWidget(title_lab)
            text_lab = QLabel(_humanize(card["text"]))
            style_text(text_lab, "text_soft", 12.5)
            text_lab.setWordWrap(True)
            bl.addWidget(text_lab)
            if card.get("action"):
                btn = QPushButton(card["action_label"])
                btn.setCursor(Qt.PointingHandCursor)
                btn.setProperty("intel_action", card["action"])
                btn.clicked.connect(self._on_intel_action)
                bl.addWidget(btn)
            _card_cols[_ci % 2].addWidget(box)
        _crow = QHBoxLayout()
        _crow.setSpacing(12)
        for _col in _card_cols:
            _col.addStretch(1)
            _crow.addLayout(_col, 1)
        lay.addLayout(_crow)
        lay.addStretch(1)

    def _on_intel_action(self):
        btn = self.sender()
        if btn is None:
            return
        action = btn.property("intel_action")
        if not action:
            return
        try:
            if action[0] == "system":
                cat, skey = action[1], action[2]
                self._apply_system_change(cat, skey, "intel_action")
            elif action[0] == "hand_back_whiteboard":
                self._hand_back_whiteboard()
        except Exception:
            pass
        self.refresh()

    # -------------------------------------------------------------- coach

    def _rebuild_coach_tab(self, lay):
        team = self._team
        coach = self._head_coach(team)
        if coach is None:
            lay.addWidget(QLabel("No head coach on staff."))
            lay.addStretch(1)
            return
        try:
            style = ("Balanced" if _rs is None else _humanize(safe_call(
                lambda: _rs.coach_style(coach).get("label", "Balanced"),
                "Balanced", context="tactics/coach_style")))
        except Exception:
            style = "Balanced"
        prefs = safe_call(lambda: _tx.ensure_coach_tactics(coach, team), {},
                        context="tactics/coach_prefs") or {}
        mine = safe_call(lambda: _tx.team_tactics(team), {},
                         context="tactics/team_tactics") or {}
        fit = safe_call(lambda: _tx.coach_tactics_fit(coach, team),
                        context="tactics/coach_fit")
        control = safe_call(lambda: _tx.get_tactics_control(team), "coach",
                            context="tactics/get_control")
        cname = str(safe_call(lambda: getattr(coach, "full_name", "Coach"),
                         "Coach", context="tactics/coach_name"))

        # Whiteboard control
        self._section("Whiteboard Control", lay)
        info = QLabel(
            f"<b>{cname}</b> · {style} · coach-system fit "
            f"{_fit_pct(fit)}%." if fit is not None else f"<b>{cname}</b> · {style}.")
        style_text(info, "text_soft", 13)
        info.setWordWrap(True)
        lay.addWidget(info)
        ctl = QLabel(
            "He owns the whiteboard — he may adjust systems between periods."
            if control == "coach"
            else "You own the whiteboard — he coaches the systems you install.")
        style_text(ctl, "text_soft", 12.5)
        ctl.setWordWrap(True)
        lay.addWidget(ctl)
        ctl_row = QHBoxLayout()
        wb_coach = QPushButton("Coach Controls")
        wb_gm = QPushButton("I Control")
        if control == "coach":
            wb_coach.setObjectName("primary-btn")
        else:
            wb_gm.setObjectName("primary-btn")
        for b, who in ((wb_coach, "coach"), (wb_gm, "gm")):
            b.setCursor(Qt.PointingHandCursor)
            b.setProperty("control_who", who)
            b.clicked.connect(self._on_set_control)
            ctl_row.addWidget(b)
        ctl_row.addStretch(1)
        lay.addLayout(ctl_row)

        # His systems vs yours
        self._section("His Systems vs Yours", lay)
        sub = QLabel("His preferred systems vs the whiteboard now.")
        style_text(sub, "text_soft", 12.5)
        sub.setWordWrap(True)
        lay.addWidget(sub)
        table = QTableWidget()
        table.setColumnCount(4)
        table.setHorizontalHeaderLabels(
            ["Phase", "Coach wants", "Currently running", ""])
        rows = []
        for cat, _label, _attr in _tx.ALL_CATEGORIES:
            want = prefs.get(cat)
            cur = mine.get(cat)
            cat_dict = _tx.CATALOGS.get(cat, {})
            rows.append({
                "category": CATEGORY_LABELS.get(cat, _humanize(cat)),
                "coach_wants": (_humanize(
                    cat_dict.get(want, {}).get("name", want))
                    if want else "—"),
                "coach_wants_key": want,
                "current": (_humanize(
                    cat_dict.get(cur, {}).get("name", cur))
                    if cur else "—"),
                "match": bool(want and want == cur),
            })
        table.setRowCount(len(rows))
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        for i, r in enumerate(rows):
            for j, key in (0, "category"), (1, "coach_wants"), (2, "current"):
                table.setItem(i, j, QTableWidgetItem(str(r[key])))
            tag = QTableWidgetItem("Aligned" if r["match"] else "Differs")
            tag.setForeground(QColor(
                TOKENS["good"] if r["match"] else TOKENS["warn"]))
            table.setItem(i, 3, tag)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        from .base import scaled
        table.setFixedHeight(min(scaled(34) + scaled(30) * len(rows),
                                 scaled(280)))
        lay.addWidget(table)

        # Coach actions
        self._section("Coach Actions", lay)
        act_sub = QLabel(
            "Stage systems on the Systems tab, then:<br>"
            "• <b>Suggest</b> — ask the coach to adopt them<br>"
            "• <b>Enforce</b> — overrule the coach once, who keeps the board<br>"
            "• <b>Take Over</b> — seize the board permanently<br>"
            "• <b>Hand Back</b> — return it; your systems stay up")
        style_text(act_sub, "text_soft", 12.5)
        act_sub.setWordWrap(True)
        lay.addWidget(act_sub)
        act_row = QHBoxLayout()
        suggest_btn = QPushButton("Suggest to Coach")
        enforce_btn = QPushButton("Enforce My Systems")
        takeover_btn = QPushButton("Take Over Whiteboard")
        handback_btn = QPushButton("Hand Back Whiteboard")
        suggest_btn.setObjectName("primary-btn")
        for b in (suggest_btn, enforce_btn, takeover_btn, handback_btn):
            b.setCursor(Qt.PointingHandCursor)
            act_row.addWidget(b)
        act_row.addStretch(1)
        lay.addLayout(act_row)

        pref_row = QHBoxLayout()
        save_pref_btn = QPushButton("Save as Preferred")
        load_pref_btn = QPushButton("Load Preferred")
        for b in (save_pref_btn, load_pref_btn):
            b.setCursor(Qt.PointingHandCursor)
            pref_row.addWidget(b)
        pref_row.addStretch(1)
        lay.addLayout(pref_row)

        self._coach_suggest_out = QLabel(self._coach_msg)
        style_text(self._coach_suggest_out, "text_soft", 12.5)
        self._coach_suggest_out.setWordWrap(True)
        lay.addWidget(self._coach_suggest_out)

        def _show_recommendation():
            mism = [r for r in rows if not r["match"]]
            last = cname.split(" ")[-1]
            if mism:
                parts = "; ".join(
                    f"{r['category']} to <b>{r['coach_wants']}</b>"
                    for r in mism)
                self._coach_msg = (
                    f"<b>{last}'s recommendation ({style}):</b> switch {parts}. "
                    f"Or hand over the whiteboard and let {last} install it all.")
            else:
                self._coach_msg = (
                    f"{last} is happy — all seven modules already match his "
                    f"{style} preferences.")
            self.refresh()

        def _suggest():
            if self._mp_host_only("Tactics"):
                return
            # T7: fail closed with an actionable warning, not a shrug.
            if _rs is None:
                self._warn_rs_unavailable("suggestion")
                return
            if not self._pending and not self._pending_legacy:
                _show_recommendation()
                return
            # T3: when the GM owns the whiteboard there is no coach to
            # suggest to -- clicks apply immediately, so pending should be
            # empty; refuse rather than running a coach-overrule path.
            if safe_call(lambda: _tx.get_tactics_control(team), "coach",
                         context="tactics/get_control") == "gm":
                self._coach_msg = (
                    "You already own the whiteboard -- your changes apply "
                    "immediately, so there is nothing to suggest.")
                self.refresh()
                return
            if not self._pending:
                # Legacy-only stages: the coach's preview/summary engine is
                # keyed on whiteboard categories, so Suggest can't float
                # game-management sliders past him -- Enforce or Take Over
                # applies them instead.
                self._coach_msg = (
                    "Only game-management tweaks are staged — the coach "
                    "discusses whiteboard systems over Suggest, not "
                    "game-management sliders. Use Enforce or Take Over to "
                    "put the staged tweaks in.")
                self.refresh()
                return
            res = {}
            try:
                res = _rs.suggest_tactics_to_coach(
                    team, dict(self._pending),
                    self._team_context()) or {}
            except Exception:
                res = {}
            if not res:
                self._warn_rs_unavailable("suggestion")
                return
            if res.get("applied"):
                self._pending.clear()
                # Staged legacy sliders ride along with the accepted
                # package: the coach bought in, so commit them too.
                n_legacy = self._apply_staged_legacy()
                text = res.get("text", "")
                if n_legacy:
                    text += (f" ({n_legacy} game-management tweak"
                             f"{'s' if n_legacy != 1 else ''} applied too.)")
                if text:
                    self._push_tactics_news(text)
                self._coach_msg = text
            else:
                self._coach_msg = res.get("text", "")
            self.refresh()

        def _enforce():
            if self._mp_host_only("Tactics"):
                return
            # ONE-TIME overrule (mainline parity): rs.enforce_tactics applies
            # the staged changes for the next game and dings trust/morale --
            # it NEVER flips whiteboard control. The permanent flip is the
            # separate Take Over path below; take_over_tactics must not be
            # called from here.
            # T7: fail closed with an actionable warning, not a shrug.
            if _rs is None:
                self._warn_rs_unavailable("enforcement")
                return
            if not self._pending and not self._pending_legacy:
                self._coach_msg = ("Nothing staged — pick systems or "
                                   "game-management tweaks on the Systems "
                                   "tab first.")
                self.refresh()
                return
            # T3: when the GM owns the whiteboard there was no overrule --
            # running enforce_tactics would apply the staged changes AND
            # ding trust/morale "over the coach's objections" unjustifiably.
            if safe_call(lambda: _tx.get_tactics_control(team), "coach",
                         context="tactics/get_control") == "gm":
                self._coach_msg = (
                    "You already own the whiteboard -- there is no coach "
                    "to overrule.")
                self.refresh()
                return
            ans = modal.question(
                self, "Enforce Tactics",
                "Overrule your head coach and enforce these systems?\n"
                "It works -- and will not be forgotten.",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ans != QMessageBox.Yes:
                return
            if not self._pending:
                # Only game-management sliders: the same overruling, at the
                # same price.
                n = self._apply_staged_legacy()
                res = _rs.enforce_tactics(
                    team, {}, self._team_context(),
                    summary=f"{n} game-management tweak"
                            f"{'s' if n != 1 else ''}") or {}
                self._coach_msg = res.get("text") or (
                    f"Enforced {n} game-management tweak"
                    f"{'s' if n != 1 else ''}.")
                self._push_tactics_news(self._coach_msg)
                self.refresh()
                return
            res = {}
            try:
                res = _rs.enforce_tactics(
                    team, dict(self._pending),
                    self._team_context()) or {}
            except Exception:
                res = {}
            if not res:
                self._warn_rs_unavailable("enforcement")
                return
            if res.get("applied"):
                self._pending.clear()
                # Staged legacy sliders ride along with the enforced
                # package: commit them too.
                n_legacy = self._apply_staged_legacy()
                text = res.get("text", "")
                if n_legacy:
                    text += (f" ({n_legacy} game-management tweak"
                             f"{'s' if n_legacy != 1 else ''} applied too.)")
                if text:
                    self._push_tactics_news(text)
                self._coach_msg = text
            else:
                self._coach_msg = res.get("text", "")
            self.refresh()

        def _takeover():
            # PERMANENT path (mainline parity): the GM takes the whiteboard.
            # Routes through the shared confirmed-takeover flow (same
            # permanence disclosure as the "I Control" button) -- this is
            # the explicit, confirmed seizure path.
            self._confirmed_takeover()

        def _save_pref():
            try:
                _tx.save_preferred_tactics(team)
                self._coach_msg = ("Preferred tactics saved -- one click "
                                   "gets you back to your hockey.")
            except Exception as e:
                self._coach_msg = f"Could not save: {e}"
            self.refresh()

        def _load_pref():
            try:
                pref = _tx.get_preferred_tactics(team)
            except Exception:
                pref = None
            if not pref:
                self._coach_msg = "No preferred tactics saved yet."
                self.refresh()
                return
            try:
                current = (safe_call(lambda: _tx.team_tactics(team), {},
                                     context="tactics/team_tactics") or {})
            except Exception:
                current = {}
            self._pending = {c: k for c, k in pref.items()
                             if current.get(c) != k}
            if safe_call(lambda: _tx.get_tactics_control(team), "coach",
                         context="tactics/get_control") == "gm":
                if self._pending and self._mp_send_or_warn("Tactics", "set_tactics", {
                        "tactics": {"modules": dict(self._pending)}}):
                    self._pending.clear()
                    return
                try:
                    for cat, key in list(self._pending.items()):
                        _tx.set_team_system(team, cat, key)
                    self._pending.clear()
                except Exception:
                    pass
                self._coach_msg = "Preferred tactics installed."
            else:
                self._coach_msg = ("Preferred tactics staged -- suggest them "
                                   "to your coach, enforce them, or take "
                                   "over.")
            self.refresh()

        suggest_btn.clicked.connect(_suggest)
        enforce_btn.clicked.connect(_enforce)
        takeover_btn.clicked.connect(_takeover)
        handback_btn.clicked.connect(self._hand_back_refresh)
        save_pref_btn.clicked.connect(_save_pref)
        load_pref_btn.clicked.connect(_load_pref)
        # Staged changes + coach context fill the tab's foot with
        # the state the buttons above act on.
        self._section("Staged Changes & Coach Context", lay)
        staged = []
        for cat, key in (self._pending or {}).items():
            staged.append(
                f"{CATEGORY_LABELS.get(cat, _humanize(cat))} → "
                f"{_humanize(_tx.CATALOGS.get(cat, {}).get(key, {}).get('name', key))}")
        for attr, val in (self._pending_legacy or {}).items():
            staged.append(
                f"{self._legacy_labels.get(attr, attr)} → "
                f"{_humanize(val)}")
        trust = safe_call(lambda: int(getattr(coach, "gm_trust", 70)),
                          70, context="tactics/coach_trust")
        tenure = safe_call(lambda: getattr(coach, "years_with_team", None),
                           None, context="tactics/coach_tenure")
        ctx = QLabel(
            ("<b>Staged:</b> " + "; ".join(staged) +
             ". Suggest, Enforce or Take Over to consume them."
             if staged else
             "<b>Staged:</b> nothing. Click systems on the Systems "
             "tab while he owns the board and they stage here.")
            + f"<br><b>GM trust:</b> {trust}/100"
            + (f" &nbsp;·&nbsp; <b>Years with club:</b> {tenure}"
               if tenure is not None else "")
            + f" &nbsp;·&nbsp; <b>Style:</b> {style}"
            + (f" &nbsp;·&nbsp; <b>Coach-system fit:</b> "
               f"{_fit_pct(fit)}%" if fit is not None else ""))
        style_text(ctx, "text_soft", 13)
        ctx.setWordWrap(True)
        ctx.setObjectName("tile")
        lay.addWidget(ctx)
        lay.addStretch(1)

    def _warn_rs_unavailable(self, action):
        """Fail-closed warning when the reputation service can't be reached.

        Same actionable pattern as _apply_system_change: no raw control
        flip, no silent shrug -- the mutation is blocked and the user is
        told what to do.
        """
        modal.warning(
            self, "Tactics",
            f"The reputation service is unavailable, so the {action} "
            "cannot be made with the coach's personality consequences "
            "applied. No changes were made. Restart the application and "
            "try again.")

    def _confirmed_takeover(self):
        """PERMANENT whiteboard seizure with permanence disclosure (mainline).

        Shared by the Coach tab's "Take Over Whiteboard" button and the
        "I Control" control button -- take_over_tactics is permanent and
        personality-reactive, so BOTH routes go through the same confirm
        dialog. Applies and clears staged changes on success (pending is
        yours once you own the board). Fail-closed when the reputation
        service is unavailable: no raw control flip.
        Returns True if the takeover ran, False on cancel/unavailable.
        """
        if self._mp_host_only("Tactics"):
            return False
        team = self._team
        # T4: _rs is None -> block with an actionable warning, never a
        # consequence-free raw flip that pretends the full path ran.
        if _rs is None:
            self._warn_rs_unavailable("takeover")
            return False
        ans = modal.question(
            self, "Take Over Whiteboard",
            "Take permanent control of tactics from your head coach?\n"
            "The reaction depends on the coach's personality.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ans != QMessageBox.Yes:
            return False
        res = {}
        try:
            res = _rs.take_over_tactics(team, self._team_context()) or {}
        except Exception:
            res = {}
        if not res:
            # Engine call failed mid-path -- fail closed, never flip raw.
            self._warn_rs_unavailable("takeover")
            return False
        if res.get("changed"):
            # Pending changes are yours now -- apply them (mainline).
            try:
                for cat, key in list(self._pending.items()):
                    _tx.set_team_system(team, cat, key)
                self._pending.clear()
                # Staged legacy game-management tweaks are yours now too.
                self._apply_staged_legacy()
            except Exception:
                pass
            text = res.get("text", "")
            if text:
                self._push_tactics_news(text)
        self._coach_msg = res.get(
            "text",
            "Whiteboard is yours. He will coach your systems and stop "
            "adjusting mid-game.")
        self.refresh()
        return True

    def _hand_back_whiteboard(self):
        if self._mp_host_only("Tactics"):
            return
        team = self._team
        # Personality-safe handback: trust repair, morale shift and room
        # event fire inside (mainline parity). hand_back_tactics flips
        # control to "coach" internally; the engine docstring says
        # "Systems stay; trust is repaired" and the QA suite pins handback
        # as control-flip + trust repair only -- install_coach_systems is
        # the head-coach-hire path, never a handback side effect (it also
        # silently resets familiarity to 55). T5.
        if _rs is None:
            self._warn_rs_unavailable("handback")
            return
        res = {}
        try:
            res = _rs.hand_back_tactics(team) or {}
        except Exception:
            res = {}
        if not res:
            self._warn_rs_unavailable("handback")
            return
        if res.get("changed"):
            self._push_tactics_news(res.get("text", ""))

    def _hand_back_refresh(self):
        self._hand_back_whiteboard()
        self.refresh()

    def _on_set_control(self):
        btn = self.sender()
        if btn is None:
            return
        who = btn.property("control_who")
        who = who if who in ("coach", "gm") else "coach"
        # Route through the personality engine so trust/morale/room-event
        # consequences fire (mainline parity); never flip control raw.
        # T1/T4: the "I Control" (gm) branch is a PERMANENT,
        # personality-reactive takeover, so it runs through the SAME
        # confirmed seizure flow as "Take Over Whiteboard" (same
        # permanence disclosure dialog) instead of calling
        # take_over_tactics unconfirmed. The "coach" branch is the same
        # handback the "Hand Back Whiteboard" button runs.
        if _rs is None:
            self._warn_rs_unavailable("whiteboard change")
            return
        if who == "gm":
            self._confirmed_takeover()
        else:
            self._hand_back_whiteboard()
        self.refresh()

    # ------------------------------------------------------------ practice

    def _refresh_practice_labels(self):
        # dressing_room pulls in customtkinter at module scope; guard it.
        try:
            _dr = importlib.import_module("dressing_room")
            self._foci_labels = {
                k: _humanize(v.get("label", k))
                for k, v in _dr.PRACTICE_FOCI.items()}
            self._int_labels = {
                k: _humanize(v.get("label", k))
                for k, v in _dr.PRACTICE_INTENSITIES.items()}
        except Exception:
            self._foci_labels = dict(_PRACTICE_FOCI_FALLBACK)
            self._int_labels = dict(_PRACTICE_INT_FALLBACK)

    def _practice_plan(self):
        plan = safe_call(lambda: (getattr(self._team, "dressing_room", None)
                                  or {}).get("practice_plan"),
                         context="tactics/practice_plan") or {}
        return plan

    def _rebuild_practice_tab(self, lay):
        plan = self._practice_plan()
        self._practice_focus = plan.get("focus", "systems")
        self._practice_intensity = plan.get("intensity", "moderate")
        bag = bool(plan.get("bag_skate", False))

        self._section("Weekly Practice Planner", lay)
        sub = QLabel("Repeats every Sunday until you change it.")
        style_text(sub, "text_soft", 12.5)
        sub.setWordWrap(True)
        lay.addWidget(sub)

        focus_head = QLabel("Focus")
        focus_head.setObjectName("section-header")
        lay.addWidget(focus_head)
        focus_row = FlowLayout(spacing=6)
        self._focus_pills = []
        for key, label in self._foci_labels.items():
            pill = self._make_pill(_humanize(label), active=(key == self._practice_focus))
            pill.setProperty("focus_key", key)
            pill.clicked.connect(self._on_focus_pill)
            self._focus_pills.append(pill)
            focus_row.addWidget(pill)
        lay.addLayout(focus_row)

        int_head = QLabel("Intensity")
        int_head.setObjectName("section-header")
        lay.addWidget(int_head)
        int_row = FlowLayout(spacing=6)
        self._int_pills = []
        for key, label in self._int_labels.items():
            pill = self._make_pill(_humanize(label), active=(key == self._practice_intensity))
            pill.setProperty("intensity_key", key)
            pill.clicked.connect(self._on_intensity_pill)
            self._int_pills.append(pill)
            int_row.addWidget(pill)
        lay.addLayout(int_row)

        self._bag_check = QCheckBox("Bag skate (punishment skate)")
        self._bag_check.setChecked(bag)
        lay.addWidget(self._bag_check)
        bag_note = QLabel(
            "+2% compete edge for one game. Repeated use erodes "
            "trust — every skate is logged.")
        style_text(bag_note, "text_soft", 12)
        bag_note.setWordWrap(True)
        lay.addWidget(bag_note)

        save = QPushButton("Set Weekly Practice Plan")
        save.setObjectName("primary-btn")
        save.setCursor(Qt.PointingHandCursor)
        save.clicked.connect(self._on_save_practice)
        lay.addWidget(save)
        self._practice_out = QLabel("")
        style_text(self._practice_out, "text_soft", 12.5)
        self._practice_out.setWordWrap(True)
        lay.addWidget(self._practice_out)
        # Room context the plan acts on: condition, injuries,
        # familiarity -- real roster state, not decoration.
        self._section("Room Context", lay)
        team = self._team
        roster = safe_call(lambda: list(getattr(team, "roster", [])
                                        or []), [],
                           context="tactics/practice_context") or []
        conds = [float(getattr(p, "condition")) for p in roster
                 if isinstance(getattr(p, "condition", None),
                               (int, float))]
        hurt = [p for p in roster
                if safe_call(lambda p=p: bool(getattr(
                    p, "is_injured", False)), False,
                    context="tactics/practice_context")]
        gp = self._games_played(team) if team is not None else 0
        fam_raw = safe_call(
            lambda: float(getattr(team, "tactics_familiarity", 85)), 85,
            context="tactics/familiarity")
        fam, _capped = _display_familiarity(fam_raw, gp)
        tiles = QHBoxLayout()
        tiles.setSpacing(10)
        for value, label in (
                (f"{sum(conds) / len(conds):.0f}" if conds else "—",
                 "Avg condition"),
                (str(len(hurt)), "Injured"),
                (f"{fam:.0f}/100", "System familiarity"),
                (_humanize(self._foci_labels.get(
                    self._practice_focus, self._practice_focus)),
                 "Current focus"),
                (_humanize(self._int_labels.get(
                    self._practice_intensity,
                    self._practice_intensity)), "Current intensity")):
            tile = QGroupBox()
            tile.setProperty("untitled", "true")
            tv = QVBoxLayout(tile)
            val = QLabel(str(value))
            style_text(val, "text_strong", 24, 800)
            val.setAlignment(Qt.AlignCenter)
            tv.addWidget(val)
            lab = QLabel(sentence(label))
            style_text(lab, "muted", 10, 700)
            lab.setAlignment(Qt.AlignCenter)
            tv.addWidget(lab)
            tiles.addWidget(tile, 1)
        lay.addLayout(tiles)
        if hurt:
            names = ", ".join(str(safe_call(
                lambda p=p: getattr(p, "full_name", "?"), "?",
                context="tactics/practice_context")) for p in hurt[:6])
            warn = QLabel(
                f"On the shelf: {names}. Heavy intensity with a "
                f"thin room trades tomorrow's legs for today's "
                f"lesson — light focus protects condition.")
            style_text(warn, "warn2", 12.5, 600)
            warn.setWordWrap(True)
            lay.addWidget(warn)
        else:
            ok = QLabel(
                "Full room available. Intensity is a real trade: "
                "harder weeks build the system faster and wear "
                "condition down; the bag skate is logged every "
                "time and trust remembers.")
            style_text(ok, "text_soft", 12.5)
            ok.setWordWrap(True)
            lay.addWidget(ok)
        lay.addStretch(1)

    def _on_focus_pill(self):
        pill = self.sender()
        self._practice_focus = pill.property("focus_key")
        for p in self._focus_pills:
            p.setChecked(p is pill)

    def _on_intensity_pill(self):
        pill = self.sender()
        self._practice_intensity = pill.property("intensity_key")
        for p in self._int_pills:
            p.setChecked(p is pill)

    def _on_save_practice(self):
        plan = {"focus": self._practice_focus,
                "intensity": self._practice_intensity,
                "bag_skate": bool(self._bag_check.isChecked())}
        if self._mp_route(
                "set_weekly_practice", dict(plan),
                on_sent=lambda: self._practice_out.setText(
                    "Practice plan sent to the host.")):
            return
        try:
            from dressing_room import set_practice_plan
            set_practice_plan(self._team, **plan)
            fl = _humanize(self._foci_labels.get(
                self._practice_focus, self._practice_focus))
            il = _humanize(self._int_labels.get(
                self._practice_intensity, self._practice_intensity))
            self._practice_out.setText(
                f"Practice plan set: {fl} focus, {il} intensity"
                + (" — bag skate on." if plan["bag_skate"] else "."))
        except Exception:
            self._practice_out.setText("Couldn't save the practice plan.")
