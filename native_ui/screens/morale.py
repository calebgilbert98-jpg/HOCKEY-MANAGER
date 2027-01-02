"""Team Morale / Dressing Room (native Qt port).

Port of web_ui/screens/morale.py (itself migrated from Tkinter
MoraleView / morale_window.py).

Tabs: Room | Injuries | Groups | Team Talk | Rivalries | Coach hiring
(room_tab, groups_tab and talk_tab hold three of them). GM action buttons (Bag Skate, Speech, Practice, Back Room,
Advise Coach, Line Control) call the game logic directly -- no HTTP, no
command queue.

Data sources (all called on self.game, wrapped in try/except):
  reputation_system: team_chemistry, team_hierarchy, hierarchy_score,
      player_coach_response, engagement_style, detect_dynamics_issues,
      get_dynamics_feed, coach_style, apply_bag_skate,
      apply_inspiring_speech, apply_great_practice, advise_coach,
      unfeature_player, ADVICE_TYPES, get_rivalries_for,
      declared_rivalries_for, declare_rivalry_for_gm,
      renounce_rivalry_for_gm
  dressing_room:     form_cliques, floaters, room_atmosphere,
      ensure_dressing_room_fields, integration_of, captain_of,
      influence_of, give_talk, TONE_FIT, _coach_influence, _name,
      _room_head_coach, coach_demanding_axis, coaching_candidates,
      fire_coach, hire_coach, detect_captaincy_crisis,
      resolve_captaincy_crisis
  media_engine:      gm_public_backing
"""
import logging as _logging
_logger = _logging.getLogger(__name__)
from PySide6.QtWidgets import (
    QTabWidget, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QHeaderView, QFrame,
    QScrollArea, QComboBox, QDialog, QGroupBox,
    QButtonGroup,
)
import importlib  # R18: deferred Tk-module imports use importlib.import_module
                  # (invisible to PyInstaller's static analysis).
from PySide6.QtCore import Qt, QTimer
from native_ui.wording import sentence
from native_ui.skin import QColor

from .base import (BaseScreen, clear_layout, SortItem, make_table,
                   cross_link_row, decorate_player_row, pill_label,
                   head_like_column, player_pos)
from .coach_hiring_tab import CoachHiringTabMixin
from .groups_tab import GroupsTabMixin
from .rivalries_tab import RivalriesTabMixin
from .systems_common import fit_rows
from .room_tab import RoomTabMixin
from .talk_tab import TalkTabMixin
from native_ui.safe import safe_call
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_text

try:
    import reputation_system as _rs
except Exception:
    _rs = None

try:
    _dr = importlib.import_module("dressing_room")
except Exception:
    _dr = None

try:
    import media_engine as _me
except Exception:
    _me = None


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------

def _role_str(s):
    """Staff role as display string, enum-aware (mirrors web_ui.bridge)."""
    try:
        return str(getattr(getattr(s, "role", None), "value",
                           getattr(s, "role", "") or ""))
    except Exception:
        return ""


def _bar_color(v):
    if v >= 65:
        return TOKENS["good"]
    if v >= 50:
        return TOKENS["warn"]
    return TOKENS["danger"]


CRISIS_CHOICES = [
    ("keep", "Back him publicly",
     "The C stays. The room steadies, barely — he is on notice, not exonerated."),
    ("challenge", "Challenge him privately",
     "Behind closed doors. He responds (leadership +3) or resents it (trade-request risk up)."),
    ("strip", "Strip the C",
     "The C comes off. Loyalists grieve, the rest exhale. No successor named."),
    ("reassign", "Reassign the C",
     "Hand the C to a named successor. Legitimacy decides whether the room buys it."),
]

class _PillGroup(QWidget):
    """Exclusive toggle-pills row (tone pills, situation pills, score pills)."""

    def __init__(self, options, default=None, parent=None):
        """options: list of (key, label)."""
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons = {}
        for key, label in options:
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setObjectName("chip-btn")
            layout.addWidget(btn)
            self._group.addButton(btn)
            self._buttons[key] = btn
            if key == (default if default is not None
                       else options[0][0]):
                btn.setChecked(True)
        layout.addStretch()

    def value(self):
        for key, btn in self._buttons.items():
            if btn.isChecked():
                return key
        return None

    def set_value(self, key):
        if key in self._buttons:
            self._buttons[key].setChecked(True)

    def connect(self, fn):
        self._group.buttonClicked.connect(lambda _b: fn())


# ----------------------------------------------------------------------
# Advise Coach dialog (port of morale_window.AdviseCoachPopup)
# ----------------------------------------------------------------------

class AdviseCoachDialog(QDialog):
    """Advise the coach: advice-type buttons, feature-player picker,
    request/rescind, result showing whether he listened."""

    def __init__(self, game, team, coach, roster, parent=None):
        super().__init__(parent)
        self._game = game
        self._team = team
        self._coach = coach
        self._roster = list(roster or [])
        self.setWindowTitle("Advise the Coach")
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)

        sub = QLabel(
            f"{safe_call(lambda: getattr(coach, 'full_name', 'Coach'), 'Coach')} "
            f"· GM trust {safe_call(lambda: int(getattr(coach, 'gm_trust', 70) or 70), 70)}/100 "
            "— whether he listens depends on personality; brash coaches take advice as an insult.")
        sub.setWordWrap(True)
        style_text(sub, "muted", 12)
        layout.addWidget(sub)

        self._type_buttons = []
        types_box = QGroupBox("Advice")
        types_layout = QVBoxLayout(types_box)
        row = QHBoxLayout()
        row.setSpacing(6)
        advice_types = []
        if _rs is not None:
            try:
                advice_types = list(_rs.ADVICE_TYPES.items())
            except Exception:
                advice_types = []
        n = 0
        for key, label in advice_types:
            if key == "feature_player":
                continue
            btn = QPushButton(str(label))
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _c, k=key: self._send_advice(k))
            row.addWidget(btn)
            self._type_buttons.append(btn)
            n += 1
            if n % 3 == 0:
                types_layout.addLayout(row)
                row = QHBoxLayout()
                row.setSpacing(6)
        if n % 3:
            row.addStretch()
            types_layout.addLayout(row)
        layout.addWidget(types_box)

        feat_box = QGroupBox("Feature a player — more ice time, bigger role")
        feat_layout = QHBoxLayout(feat_box)
        self._feature_pick = QComboBox()
        self._feature_pick.setMinimumWidth(200)
        for p in self._roster:
            pid = safe_call(lambda: str(getattr(p, "id", "")), "")
            name = safe_call(lambda: getattr(p, "full_name", "?"), "?")
            self._feature_pick.addItem(name, pid)
        feat_layout.addWidget(self._feature_pick)
        req = QPushButton("Request")
        req.clicked.connect(lambda: self._send_advice(
            "feature_player", self._feature_pick.currentData()))
        feat_layout.addWidget(req)
        rescind = QPushButton("Rescind")
        rescind.clicked.connect(lambda: self._send_advice(
            "feature_player", self._feature_pick.currentData(), unfeature=True))
        feat_layout.addWidget(rescind)
        feat_layout.addStretch()
        layout.addWidget(feat_box)

        featured = ""
        for p in self._roster:
            try:
                if getattr(p, "usage_featured", False):
                    featured = safe_call(
                        lambda: getattr(p, "full_name", "?"), "?")
                    break
            except Exception:
                continue
        if featured:
            f_lbl = QLabel(f"Currently featured: {featured}. Rescind to hand usage back to the coach.")
            style_text(f_lbl, "muted", 12)
            layout.addWidget(f_lbl)

        # GM -> coach specific role request (top-six, PP1, PK, ...)
        role_box = QGroupBox("Request a role — top-six, PP time, PK, scratch")
        role_layout = QHBoxLayout(role_box)
        self._role_pick = QComboBox()
        self._role_pick.setMinimumWidth(170)
        for p in self._roster:
            pid = safe_call(lambda: str(getattr(p, "id", "")), "")
            name = safe_call(lambda: getattr(p, "full_name", "?"), "?")
            self._role_pick.addItem(name, pid)
        role_layout.addWidget(self._role_pick)
        self._role_type = QComboBox()
        try:
            from coach_role_requests import ROLES as _ROLES
            for _k, _v in _ROLES.items():
                self._role_type.addItem(_v, _k)
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        role_layout.addWidget(self._role_type)
        role_req = QPushButton("Ask Coach")
        role_req.clicked.connect(self._send_role_request)
        role_layout.addWidget(role_req)
        role_clear = QPushButton("Clear")
        role_clear.clicked.connect(self._clear_role_request)
        role_layout.addWidget(role_clear)
        role_layout.addStretch()
        layout.addWidget(role_box)
        active = []
        for p in self._roster:
            req = getattr(p, "coach_role_request", None)
            if isinstance(req, dict) and req.get("status") == "accepted":
                active.append(f"{getattr(p, 'full_name', '?')}: "
                              f"{req.get('role')}")
        if active:
            a_lbl = QLabel("Accepted role requests: " + "; ".join(active))
            a_lbl.setWordWrap(True)
            style_text(a_lbl, "muted", 12)
            layout.addWidget(a_lbl)

        self._result = QLabel("")
        self._result.setWordWrap(True)
        style_text(self._result, None, 13)
        layout.addWidget(self._result)

        close_row = QHBoxLayout()
        close_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        close_row.addWidget(close_btn)
        layout.addLayout(close_row)

    def _role_target(self):
        pid = self._role_pick.currentData()
        for p in self._roster:
            if str(getattr(p, "id", "")) == str(pid):
                return p
        return None

    def _send_role_request(self):
        target = self._role_target()
        if target is None or self._coach is None:
            self._result.setText("No player or no head coach.")
            return
        from mp_routes import is_mp_client
        if is_mp_client(self._game):
            self._result.setText(
                "The host's game runs this in a multiplayer league.")
            return
        try:
            from coach_role_requests import request_role
            _gm = getattr(self._game, "game_manager", None) or self._game
            out = request_role(
                self._coach, self._team, target,
                self._role_type.currentData(),
                journal_anchor=getattr(_gm, "league", None),
                date_str=str(getattr(_gm, "current_date", "") or ""))
        except Exception as e:
            self._result.setText(f"Request lost in the noise: {e}")
            return
        listened = bool(out.get("listened"))
        if out.get("too_soon"):
            self._result.setText(out["text"])
            return
        word = "He agreed" if listened else "He refused"
        color = TOKENS["good"] if listened else TOKENS["danger"]
        self._result.setText(
            f"<b style='color:{color}'>{word}</b>: {out.get('text', '')}")
        parent_screen = self.parent()
        if hasattr(parent_screen, "refresh"):
            QTimer.singleShot(800, parent_screen.refresh)

    def _clear_role_request(self):
        target = self._role_target()
        if target is None:
            return
        from coach_role_requests import clear_role_request
        out = clear_role_request(target)
        self._result.setText(out.get("text", ""))

    def _mp_send(self, action, params):
        """Route to the MP host when this machine is a client; True = routed.

        Mainline parity (morale_window.AdviceDialog._mp_send): an MP client
        must not mutate local advice/feature state -- the host applies
        advise_coach / unfeature_player and the next STATE_SYNC refreshes
        this screen. A send failure is
        shown; mp_client None (host / single-player) stays local.
        """
        try:
            client = getattr(self._game, "mp_client", None)
            if client is None:
                return False
            params = dict(params or {})
            params.setdefault(
                "team_id", getattr(self._team, "team_name", ""))
            client.send_action(action, params)
            self._result.setText(
                "Sent to the host \u2014 the room will react after the "
                "next sync.")
            return True
        except Exception as e:
            # Never fall back to a local change the next sync would erase.
            modal.warning(self, "Multiplayer",
                          f"That could not be sent to the host: {e}")
            return True

    def _send_advice(self, advice, player_id="", unfeature=False):
        if _rs is None or self._coach is None:
            self._result.setText("No head coach on staff.")
            return
        self._result.setText("Advising\u2026")
        target = None
        if player_id:
            for p in self._roster:
                try:
                    if str(getattr(p, "id", "")) == str(player_id):
                        target = p
                        break
                except Exception:
                    continue
        # MP routing first (mainline parity with
        # morale_window.AdviceDialog._request_feature/_rescind_feature/
        # _give_advice): on a multiplayer client the advice goes to the
        # host -- no local mutation, the next STATE_SYNC refreshes the
        # screen. team_id is set by _mp_send.
        if unfeature:
            if self._mp_send("unfeature_player",
                             {"player_id": str(player_id)}):
                return
        elif advice == "feature_player":
            if self._mp_send("advise_coach",
                             {"advice_type": "feature_player",
                              "target_player_id": str(player_id)}):
                return
        elif self._mp_send("advise_coach", {"advice_type": advice}):
            return
        try:
            if unfeature and target is not None:
                out = _rs.unfeature_player(self._coach, target, self._team)
            else:
                out = _rs.advise_coach(
                    self._coach, advice, self._team, self._roster,
                    target_player=target)
        except Exception as e:
            self._result.setText(f"Advice lost in the noise: {e}")
            return
        if out is None:
            self._result.setText("No coach or no advice given.")
            return
        listened = bool(out.get("listened", out.get("ok", False)))
        if out.get("too_soon"):
            self._result.setText(out["text"])
            return
        word = "He listened" if listened else "He ignored it"
        color = TOKENS["good"] if listened else TOKENS["danger"]
        text = safe_call(lambda: out.get("text", ""), "")
        self._result.setText(
            f"<b style='color:{color}'>{word}</b>: {text}")
        parent_screen = self.parent()
        if hasattr(parent_screen, "refresh"):
            QTimer.singleShot(800, parent_screen.refresh)


# ----------------------------------------------------------------------
# Line Control dialog (port of morale_window.LineControlPopup)
# ----------------------------------------------------------------------

class LineControlDialog(QDialog):
    """Discuss (amicable) vs seize (nuclear) the lineup pen.

    Qt port of morale_window.LineControlPopup. The GM sits the coach down:
    the dialog shows the coach's likely response to an amicable discussion
    BEFORE the GM commits (via reputation_system.preview_line_control_discussion),
    then routes both choices through the same shared engine --
    reputation_system.set_line_control(..., approach=...) -- that mainline
    uses. No consequence logic is duplicated here: trust deltas, happiness
    penalties, team-event feed entries, and coach-line re-installation all
    live in the shared module.
    """

    def __init__(self, game, team, coach, roster, ctx, parent=None):
        super().__init__(parent)
        self._game = game
        self._team = team
        self._coach = coach
        self._roster = list(roster or [])
        self._ctx = dict(ctx or {})
        self.setWindowTitle("Line Control")
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)

        cname = safe_call(lambda: getattr(coach, "full_name", "Coach"), "Coach")
        title = QLabel(f"The lineup pen: {cname}")
        title.setObjectName("section-subheader")
        layout.addWidget(title)

        sub = QLabel(
            f"{safe_call(lambda: _rs.control_label(coach), '')} \u00b7 GM trust "
            f"{safe_call(lambda: int(getattr(coach, 'gm_trust', 70) or 70), 70)}/100")
        style_text(sub, "muted", 12)
        sub.setWordWrap(True)
        layout.addWidget(sub)

        preview = safe_call(
            lambda: _rs.preview_line_control_discussion(coach, self._ctx), None)
        if not isinstance(preview, dict):
            preview = {"text": "No read on the coach.", "tone": "wary"}
        plbl = QLabel(f"Discuss: \"{preview.get('text', '')}\"")
        plbl.setWordWrap(True)
        style_text(plbl, None, 13)
        layout.addWidget(plbl)

        tone = str(preview.get("tone", "wary"))
        tone_color = TOKENS["good"] if tone in ("welcomes", "accepts") else TOKENS["danger"]
        tone_lbl = QLabel(f"Likely response: {sentence(tone)}")
        tone_lbl.setWordWrap(True)
        style_text(tone_lbl, tone_color, 13, "bold")
        layout.addWidget(tone_lbl)

        discuss_btn = QPushButton("Discuss: \"let me try something\"")
        discuss_btn.setCursor(Qt.PointingHandCursor)
        discuss_btn.clicked.connect(lambda _c: self._take("discuss"))
        layout.addWidget(discuss_btn)

        seize_btn = QPushButton("Seize control (nuclear option)")
        seize_btn.setCursor(Qt.PointingHandCursor)
        seize_btn.clicked.connect(lambda _c: self._take("seize"))
        layout.addWidget(seize_btn)

        self._result = QLabel("")
        self._result.setWordWrap(True)
        style_text(self._result, None, 13)
        layout.addWidget(self._result)

        close_row = QHBoxLayout()
        close_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        close_row.addWidget(close_btn)
        layout.addLayout(close_row)

    def _mp_send(self, action, params):
        """Route to the MP host when this machine is a client; True = routed.

        Mainline parity (morale_window.LineControlPopup._mp_send): an MP
        client must not mutate local line-control state -- the host applies
        set_line_control and the next STATE_SYNC refreshes this screen.
        A send failure is shown; mp_client None (host / single-player)
        stays local.
        """
        try:
            client = getattr(self._game, "mp_client", None)
            if client is None:
                return False
            params = dict(params or {})
            params.setdefault(
                "team_id", getattr(self._team, "team_name", ""))
            client.send_action(action, params)
            self._result.setText(
                "Sent to the host \u2014 the room will react after the "
                "next sync.")
            return True
        except Exception as e:
            # Never fall back to a local change the next sync would erase.
            modal.warning(self, "Multiplayer",
                          f"That could not be sent to the host: {e}")
            return True

    def _take(self, approach):
        """Apply the choice through the shared engine (mainline parity)."""
        # MP routing first (mainline parity with
        # morale_window.LineControlPopup._discuss/_seize): on a multiplayer
        # client the action goes to the host -- no local mutation, the next
        # STATE_SYNC refreshes the screen.
        if self._mp_send("set_line_control",
                         {"holder": "gm", "approach": approach}):
            return
        if _rs is None or self._coach is None:
            self._result.setText("Line-control engine unavailable.")
            return
        try:
            out = _rs.set_line_control(
                self._team, "gm", self._ctx, self._roster,
                coach=self._coach, approach=approach)
        except Exception as e:
            self._result.setText(f"Line control change failed: {e}")
            return
        color = TOKENS["good"] if approach == "discuss" else TOKENS["danger"]
        word = "DISCUSSED" if approach == "discuss" else "SEIZED"
        self._result.setText(
            f"<b style='color:{color}'>{word}</b>: {(out or {}).get('text', '')}")
        parent_screen = self.parent()
        if hasattr(parent_screen, "refresh"):
            QTimer.singleShot(800, parent_screen.refresh)


# ----------------------------------------------------------------------
# Morale screen
# ----------------------------------------------------------------------

class MoraleScreen(RoomTabMixin, GroupsTabMixin, TalkTabMixin,
                   RivalriesTabMixin, CoachHiringTabMixin, BaseScreen):
    """The dressing room: its mood, groups, talks, injuries, rivalries
    and the coach."""

    title = "Morale"

    # ------------------------------------------------------------------
    # Build
    # ------------------------------------------------------------------
    def _build_body(self):
        self._layout.addLayout(cross_link_row(self, [
            ("Captains", "captains"),
            ("Coach check-in", "coach_checkin"),
            ("Condition", "systems_condition")]))
        self._crisis_frame = QFrame()
        self._crisis_frame.setObjectName("tile")
        self._crisis_frame.setStyleSheet(
            f"#tile {{ border: 2px solid {TOKENS['danger']}; }}")
        self._crisis_frame.hide()
        crisis_layout = QVBoxLayout(self._crisis_frame)
        self._crisis_head = QLabel("")
        self._crisis_head.setWordWrap(True)
        crisis_layout.addWidget(self._crisis_head)
        self._crisis_choices = QHBoxLayout()
        crisis_layout.addLayout(self._crisis_choices)
        self._crisis_successor_row = QWidget()
        suc_layout = QHBoxLayout(self._crisis_successor_row)
        suc_layout.setContentsMargins(0, 0, 0, 0)
        suc_layout.addWidget(QLabel("Successor:"))
        self._crisis_successor_pick = QComboBox()
        suc_layout.addWidget(self._crisis_successor_pick)
        suc_confirm = QPushButton("Confirm reassign")
        suc_confirm.clicked.connect(self._resolve_crisis_reassign)
        suc_layout.addWidget(suc_confirm)
        suc_layout.addStretch()
        self._crisis_successor_row.hide()
        crisis_layout.addWidget(self._crisis_successor_row)
        # Somebody who has turned on management: one talk a month.
        self._air_row = QWidget()
        air_layout = QHBoxLayout(self._air_row)
        air_layout.setContentsMargins(0, 0, 0, 0)
        self._air_label = QLabel("")
        self._air_label.setWordWrap(True)
        air_layout.addWidget(self._air_label, 1)
        self._air_btn = QPushButton("Clear the air")
        self._air_btn.clicked.connect(self._clear_the_air)
        air_layout.addWidget(self._air_btn)
        self._air_row.hide()
        self._crisis_result = QLabel("")
        self._crisis_result.setWordWrap(True)
        crisis_layout.addWidget(self._crisis_result)
        self._layout.addWidget(self._crisis_frame)
        self._layout.addWidget(self._air_row)

        self._tabs = QTabWidget()
        self._tabs.setTabPosition(QTabWidget.North)

        self._room_tab = self._make_room_tab()
        self._injuries_tab = self._make_injuries_tab()
        self._groups_tab = self._make_groups_tab()
        self._talk_tab = self._make_talk_tab()
        self._rivalries_tab = self._make_rivalries_tab()
        self._coach_tab = self._make_coach_tab()

        self._tabs.addTab(self._room_tab, "Room")
        # The hub's INJURIES & MORALE panel lands here; the injuries
        # report itself used to be nowhere (a plain count in the room
        # summary). Second tab, count in the label.
        self._tabs.addTab(self._injuries_tab, "Injuries")
        self._tabs.addTab(self._groups_tab, "Groups")
        self._tabs.addTab(self._talk_tab, "Team Talk")
        self._tabs.addTab(self._rivalries_tab, "Rivalries")
        self._tabs.addTab(self._coach_tab, "Coach hiring")
        self._tabs.currentChanged.connect(self._on_tab_changed)
        self._layout.addWidget(self._tabs, 1)

        self._loaded = set()
        self.refresh()

    # ------------------------------------------------------------------
    # Game access
    # ------------------------------------------------------------------
    def _resolve(self):
        """Return (gm, team, league), tolerant of app vs gm objects."""
        try:
            gm = getattr(self.game, "game_manager", None) or self.game
            team = (getattr(gm, "user_team", None)
                    or getattr(self.game, "user_team", None))
            league = (getattr(gm, "league", None)
                      or getattr(self.game, "league", None))
            return gm, team, league
        except Exception:
            return None, None, None

    def _date_str(self):
        return safe_call(lambda: self.game.current_date.isoformat(), "")

    @staticmethod
    def _head_coach(team):
        try:
            for s in list(getattr(team, "staff", []) or []):
                if "head coach" in _role_str(s).lower():
                    return s
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        return None

    def _team_context(self):
        """Mirror mainline morale_window._team_context.

        Builds the win_pct / room_leadership / losing_streak context that
        reputation_system.set_line_control needs to decide consequences
        (e.g. seizing the lines on a WINNING team enrages strong
        personalities; on a losing team the room understands).
        """
        ctx = {"win_pct": 0.5, "room_leadership": 50, "losing_streak": 0}
        try:
            gm, team, league = self._resolve()
            if team is None:
                return ctx
            st = {}
            if league is not None:
                st = (safe_call(lambda: dict(league.standings).get(
                    getattr(team, "team_name", ""), {}), {}) or {})
            w = st.get("W", st.get("Wins", 0)) or 0
            l = st.get("L", st.get("Losses", 0)) or 0
            otl = st.get("OTL", 0) or 0
            ctx["win_pct"] = w / max(1, w + l + otl)
            ctx["losing_streak"] = int(
                st.get("losing_streak", st.get("streak", 0)) or 0)
            if _rs is not None:
                roster = list(getattr(team, "roster", None) or [])
                leaders = (safe_call(lambda: _rs.team_hierarchy(roster).get(
                    "Team Leaders", []), []) or [])
                if leaders:
                    ctx["room_leadership"] = sum(
                        getattr(p, "leadership", 50) or 50
                        for p in leaders) / len(leaders)
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        return ctx

    def _mp_send(self, action, params):
        """Route a GM action to the multiplayer host when this is a client.

        Mainline parity (morale_window.MoraleView._mp_send): returns True
        when routed -- the caller must NOT mutate local state, the host
        applies it and the next STATE_SYNC refreshes this screen. The host
        is always local (mp_client is None) and keeps working exactly as
        before. A send failure is shown, never applied locally.
        """
        try:
            client = getattr(self.game, "mp_client", None)
            if client is None:
                return False
            params = dict(params or {})
            team = getattr(self.game, "user_team", None)
            params.setdefault("team_id",
                              getattr(team, "team_name", "") if team else "")
            client.send_action(action, params)
            return True
        except Exception as e:
            # Never fall back to a local change the next sync would erase.
            modal.warning(self, "Multiplayer",
                          f"That could not be sent to the host: {e}")
            return True

    def _apply_line_control(self, team, coach, roster, target,
                            approach="seize"):
        """Route line-control changes through reputation_system.set_line_control.

        Mainline parity (morale_window._open_line_control_popup /
        LineControlPopup): the engine computes the full consequence chain --
        happiness shifts (strong personalities furious on a winning-team
        seize), gm_trust deltas on discussed takeovers, team-event feed
        entries, and coach line re-installation on give-back. The previous
        native code flipped team.line_control directly, which skipped the
        entire chain: no morale consequences, no happiness shifts, no feed
        entry.

        approach="seize" matches the direct-takeover semantics (mainline's
        nuclear option); approach="discuss" routes the amicable conversation
        (mainline's "let me try something"): trust deltas and happiness
        penalties are decided by the coach's personality via
        preview_line_control_discussion. Giving the pen back (gm -> coach)
        is always amicable per mainline.
        Returns the engine's outcome text for display, or "" / None on
        failure.
        """
        if _rs is None:
            return None
        try:
            out = _rs.set_line_control(
                team, target, self._team_context(), roster,
                coach=coach, approach=approach)
            return (out or {}).get("text", "")
        except Exception as e:
            return f"Line control change failed: {e}"

    # ------------------------------------------------------------------
    # Room tab
    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # Injuries tab (the injuries report)
    # ------------------------------------------------------------------
    def _make_injuries_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setSpacing(8)
        head = QLabel("Injuries")
        head.setObjectName("section-subheader")
        layout.addWidget(head)
        self._injuries_summary = QHBoxLayout()
        self._injuries_summary.setSpacing(6)
        layout.addLayout(self._injuries_summary)
        self._injuries_body = QVBoxLayout()
        self._injuries_body.setSpacing(6)
        layout.addLayout(self._injuries_body)
        self._worn_title = QLabel("Who needs watching")
        self._worn_title.setObjectName("section-subheader")
        layout.addWidget(self._worn_title)
        self._worn_table = make_table(
            ["Player", "Pos", "Age", "Condition", "Energy",
             "Chance of getting hurt", "Hurt before"],
            [230, 56, 52, 86, 76, 170, 110])
        head = self._worn_table.horizontalHeader()
        for c, width in ((1, 56), (2, 52), (3, 86), (4, 76), (5, 170),
                         (6, 110)):
            head.setSectionResizeMode(c, QHeaderView.Interactive)
            head.resizeSection(c, width)
        head.setSectionResizeMode(0, QHeaderView.Stretch)
        self._worn_table._keep_stretch = True
        self._worn_table.cellClicked.connect(
            lambda r, c: self._open_injured_player(
                self._worn_table.item(r, 0).data(Qt.UserRole + 1))
            if c == 0 else None)
        layout.addWidget(self._worn_table)
        layout.addStretch()
        scroll.setWidget(inner)
        return scroll

    @staticmethod
    def _injured_players(team):
        """Unavailable roster players, longest absence first. Same
        detection as the hub panel: flag, injury object, or IR/LTIR
        (IR-only players used to be invisible)."""
        hurt = []
        for p in list(getattr(team, "roster", None) or []):
            try:
                ir = str(getattr(p, "ir_status", "None") or "None")
                if not (getattr(p, "is_injured", False)
                        or getattr(p, "injury", None)
                        or ir in ("IR", "LTIR")):
                    continue
                rem = int(getattr(p, "games_remaining_injured", 0) or 0)
                hurt.append((rem, p))
            except Exception:
                continue
        hurt.sort(key=lambda t: -t[0])
        return hurt

    def _update_injuries_tab_label(self):
        tabs = getattr(self, "_tabs", None)
        if tabs is None or tabs.count() < 2:
            return
        _gm, team, _league = self._resolve()
        n = len(self._injured_players(team)) if team is not None else 0
        tabs.setTabText(1, "Injuries (%d)" % n if n else "Injuries")

    def _open_injured_player(self, player):
        if self.main_window is not None:
            try:
                self.main_window.show_player(player)
            except Exception:
                _logger.debug("suppressed exception", exc_info=True)

    def _load_worn(self, team, out):
        """The healthy men, most likely to get hurt first."""
        import condition_system as cs
        rows = []
        for p in list(getattr(team, "roster", None) or []):
            if p in out:
                continue
            try:
                rows.append((float(cs.fatigue_injury_risk_mult(p)),
                             float(cs.get_condition(p)),
                             float(cs.get_game_energy(p)), p))
            except Exception:
                _logger.debug("condition of %r", p, exc_info=True)
        rows.sort(key=lambda r: (-r[0], r[1]))
        t = self._worn_table
        for w in (t, self._worn_title):
            w.setVisible(bool(rows))
        t.setSortingEnabled(False)
        t.setRowCount(len(rows))
        for i, (risk, cond, energy, p) in enumerate(rows):
            name = SortItem(str(getattr(p, "full_name", "?")))
            name.setData(Qt.UserRole + 1, p)
            extra = round((risk - 1) * 100)
            word = ("Normal" if extra < 5 else f"{extra}% higher")
            before = len(getattr(p, "injury_history", None) or [])
            cells = [name, SortItem(player_pos(p)),
                     SortItem(str(getattr(p, "age", "")),
                              getattr(p, "age", 0) or 0),
                     SortItem(f"{cond:.0f}", cond),
                     SortItem(f"{energy:.0f}", energy),
                     SortItem(word, risk),
                     SortItem("Never" if not before else
                              "Once" if before == 1 else
                              f"{before} times", before)]
            if extra >= 10:
                cells[5].setForeground(QColor(
                    TOKENS["danger" if extra >= 25 else "warn2"]))
            for c, item in enumerate(cells):
                if c:
                    item.setTextAlignment(Qt.AlignCenter)
                t.setItem(i, c, item)
            decorate_player_row(t, i, p, 0, pos_col=1)
        head_like_column(t)
        t.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
        t.setSortingEnabled(True)
        fit_rows(t)

    def _load_injuries(self):
        body = getattr(self, "_injuries_body", None)
        if body is None:
            return
        clear_layout(body)
        clear_layout(self._injuries_summary)
        gm, team, league = self._resolve()
        if team is None:
            body.addWidget(QLabel("No team loaded."))
            return
        from .availability_rows import (availability_row, injury_progress,
                                        severity_for, upcoming_team_dates)
        hurt = self._injured_players(team)
        self._load_worn(team, [p for _rem, p in hurt])
        team_name = str(getattr(team, "team_name", "") or "")
        if not hurt:
            card = QFrame()
            card.setObjectName("tile")
            cl = QHBoxLayout(card)
            cl.addWidget(pill_label("✓ All clear", "#14532d", "#bbf7d0"))
            ok = QLabel("Nobody is hurt.")
            style_text(ok, "text", 13, 600,
                       extra="background: transparent;")
            ok.setWordWrap(True)
            cl.addWidget(ok, 1)
            body.addWidget(card)
            return
        # Summary strip: severity counts + total games still to miss.
        counts = {}
        for rem, p in hurt:
            label, bg, fg = severity_for(
                rem, str(getattr(p, "ir_status", "") or ""))
            counts.setdefault(label, [0, bg, fg])[0] += 1
        for label, (n, bg, fg) in counts.items():
            self._injuries_summary.addWidget(
                pill_label("%s × %d" % (label, n), bg, fg))
        total_out = sum(rem for rem, _p in hurt)
        self._injuries_summary.addWidget(pill_label(
            "%d game%s still to miss" % (total_out,
                                         "s" if total_out != 1 else ""),
            TOKENS["surface_alt"], TOKENS["muted_blue"]))
        self._injuries_summary.addStretch(1)

        today = (getattr(gm, "current_date", None)
                 or getattr(self.game, "current_date", None))
        upcoming = upcoming_team_dates(league, team_name, today)
        for rem, p in hurt:
            itype = str(getattr(p, "injury_type", "") or "").strip()
            if itype.lower() in ("", "none"):
                inj = getattr(p, "injury", None)
                itype = str(getattr(inj, "description", "")
                            or getattr(inj, "injury_type", "")
                            or "").strip() or "Undisclosed injury"
            ir = str(getattr(p, "ir_status", "") or "")
            detail_bits = []
            placed = str(getattr(p, "ir_placed_date", "") or "")[:10]
            if ir in ("IR", "LTIR") and placed:
                detail_bits.append("on %s since %s" % (ir, placed))
            served, total, _rem = injury_progress(p)
            extra = []
            if getattr(p, "in_concussion_protocol", False) \
                    or "concussion" in itype.lower():
                extra.append(("Concussion protocol", "#4c1d95",
                              "#ddd6fe"))
            body.addWidget(availability_row(
                p, team_name=team_name, headline=itype,
                detail=" · ".join(detail_bits), remaining=rem,
                ir_status=ir, upcoming_dates=upcoming,
                served=served, total=total, extra_pills=extra,
                on_name=self._open_injured_player))
        note = QLabel(
            "Return dates are the doctors' best guess.")
        style_text(note, "faint", 11, 600,
                   extra="background: transparent;")
        note.setWordWrap(True)
        body.addWidget(note)

    # ------------------------------------------------------------------
    # Crisis banner
    # ------------------------------------------------------------------
    def _grudge(self):
        """The man on the club most set against management, or None."""
        import captaincy_change as cc
        _gm, team, _league = self._resolve()
        men = [p for p in getattr(team, "roster", None) or ()
               if cc.gm_grudge(p) > 0]
        return max(men, key=cc.gm_grudge) if men else None

    def _load_grudge(self):
        import captaincy_change as cc
        man = self._grudge()
        self._air_row.setVisible(man is not None)
        if man is None:
            return
        due = cc.clear_the_air_due(man, self._date_str())
        self._air_label.setText(
            f"{getattr(man, 'full_name', 'A player')} holds a grudge "
            "against management." + (
                "" if due else " You have already tried this month."))
        self._air_btn.setEnabled(due)

    def _clear_the_air(self):
        import captaincy_change as cc
        man = self._grudge()
        _gm, team, league = self._resolve()
        if man is None or self._host_decides(self._air_label):
            return
        out = cc.clear_the_air(man, team, league, today=self._date_str())
        self._air_btn.setEnabled(False)
        self._air_label.setText(" ".join(out.get("lines") or ()))

    def _load_crisis(self):
        self._load_grudge()
        _gm, team, league = self._resolve()
        if team is None or _dr is None:
            self._crisis_frame.hide()
            return
        detail = {}
        try:
            dr = _dr.ensure_dressing_room_fields(team)
            if dr.get("captaincy_crisis"):
                detail = dict(dr.get("captaincy_crisis_detail") or {})
        except Exception:
            detail = {}
        if not detail:
            try:
                crisis = _dr.detect_captaincy_crisis(team, league)
                if crisis is not None:
                    detail = {
                        "captain_name": crisis.get("captain_name", ""),
                        "challenger_names": crisis.get("challenger_names") or [],
                        "severity": crisis.get("severity", 1),
                    }
            except Exception:
                _logger.debug("suppressed exception", exc_info=True)
        if not detail:
            self._crisis_frame.hide()
            return

        # Named successors: challengers first, else highest influence.
        successors = []
        try:
            roster = list(getattr(team, "roster", None) or [])
            names = [n for n in (detail.get("challenger_names") or []) if n]
            by_name = {}
            for p in roster:
                try:
                    by_name[_dr._name(p)] = p
                except Exception:
                    continue
            matched = [by_name[n] for n in names if n in by_name]
            if not matched:
                cap = _dr.captain_of(team)
                ranked = sorted(
                    (p for p in roster if p is not cap),
                    key=lambda p: _dr.influence_of(p), reverse=True)
                matched = ranked[:3]
            for p in matched[:4]:
                successors.append((
                    safe_call(lambda: str(getattr(p, "id", "")), ""),
                    safe_call(lambda: _dr._name(p), "?")))
        except Exception:
            successors = []

        sev = "\U0001F534" * max(1, int(detail.get("severity", 1) or 1))
        challengers = ", ".join(detail.get("challenger_names") or []) or "none named"
        self._crisis_head.setText(
            f"{sev} <b>Captaincy crisis:</b> {detail.get('captain_name', '')} "
            f"is losing the room. Challengers: {challengers}. "
            f"No decision fixes this instantly — choose the politics you can live with.")
        clear_layout(self._crisis_choices)
        for key, label, blurb in CRISIS_CHOICES:
            btn = QPushButton(f"{label}\n{blurb}")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(
                lambda _c, k=key: self._on_crisis_choice(k))
            self._crisis_choices.addWidget(btn)
        self._crisis_successor_pick.clear()
        for pid, name in successors:
            self._crisis_successor_pick.addItem(name, pid)
        self._crisis_successor_row.hide()
        self._crisis_result.setText("")
        self._crisis_frame.show()

    def _on_crisis_choice(self, choice):
        if choice == "reassign":
            # Never silently auto-strip the C: show the successor picker.
            self._crisis_successor_row.show()
            return
        self._resolve_crisis(choice, "")

    def _resolve_crisis_reassign(self):
        pid = self._crisis_successor_pick.currentData()
        if not pid:
            self._crisis_result.setText(
                "Reassign needs a named successor.")
            return
        self._resolve_crisis("reassign", str(pid))

    def _resolve_crisis(self, choice, new_captain_id):
        if self._host_decides(self._crisis_result):
            return
        _gm, team, league = self._resolve()
        if team is None or _dr is None:
            return
        new_c = None
        if new_captain_id:
            for p in list(getattr(team, "roster", None) or []):
                try:
                    if str(getattr(p, "id", "")) == str(new_captain_id):
                        new_c = p
                        break
                except Exception:
                    continue
        if choice == "reassign" and new_c is None:
            self._crisis_result.setText(
                "Reassign needs a named successor — no auto-strip.")
            return
        try:
            lines = _dr.resolve_captaincy_crisis(
                team, choice, new_captain=new_c,
                date_str=self._date_str())
        except Exception as e:
            self._crisis_result.setText(f"Could not resolve crisis: {e}")
            return
        self._crisis_result.setText(
            "<br>".join(lines) if lines else "The room reacts after the next beat.")
        QTimer.singleShot(1500, self.refresh)

    # ------------------------------------------------------------------
    # GM actions
    # ------------------------------------------------------------------
    def _gm_action(self, action):
        _gm, team, league = self._resolve()
        if team is None or _rs is None:
            return
        coach = self._head_coach(team)
        roster = list(getattr(team, "roster", None) or [])
        if action == "advise_coach":
            dlg = AdviseCoachDialog(
                self.game, team, coach, roster, parent=self)
            modal.exec_dialog(dlg)
            return
        if action == "line_control":
            cur = safe_call(lambda: getattr(team, "line_control", "coach"), "coach")
            if cur == "gm":
                # Giving the pen back is always amicable (mainline parity:
                # morale_window._open_line_control_popup skips the dialog).
                # MP client: route to the host, no local mutation, no local
                # refresh -- the host applies it and the next STATE_SYNC
                # refreshes the screen (mainline parity: morale_window.py:335).
                if self._mp_send("set_line_control", {"holder": "coach"}):
                    return
                outcome = self._apply_line_control(team, coach, roster, "coach")
                if outcome and getattr(self, "_coach_body", None) is not None:
                    try:
                        self._coach_body.setText(outcome)
                    except Exception:
                        _logger.debug("suppressed exception", exc_info=True)
                self.refresh()
                return
            if coach is None:
                self._coach_body.setText(
                    "No head coach on staff \u2014 the lines conversation needs a coach.")
                return
            # Mainline parity: open the Discuss-vs-Seize dialog instead of a
            # bare seize. The preview and both outcomes run through the
            # shared reputation_system engine.
            dlg = LineControlDialog(
                self.game, team, coach, roster, self._team_context(),
                parent=self)
            modal.exec_dialog(dlg)
            self.refresh()
            return
        if action == "back_room":
            # MP routing first (mainline parity with
            # morale_window.MoraleView._do_back_room): on a multiplayer
            # client the team event goes to the host -- no local mutation,
            # the next STATE_SYNC refreshes the screen.
            if self._mp_send("team_event", {"event": "gm_backing"}):
                return
            if _me is not None:
                try:
                    _me.gm_public_backing(league, team, "room",
                                          user_triggered=True)
                except Exception as e:
                    self._coach_body.setText(
                        f"<b style='color:{TOKENS['danger']}'>Back-room move failed: {e}</b>")
                    return
            self.refresh()
            return
        if coach is None:
            self._coach_body.setText(
                "No head coach on staff — this action needs a coach.")
            return
        # MP routing first (mainline parity with
        # morale_window.MoraleView._do_bag_skate/_do_speech/_do_practice):
        # on a multiplayer client the team event goes to the host -- no
        # local mutation, the next STATE_SYNC refreshes the screen.
        if action == "bag_skate":
            if self._mp_send("team_event", {"event": "bag_skate"}):
                return
        elif action == "speech":
            if self._mp_send("team_event", {"event": "inspiring_speech"}):
                return
        elif action == "practice":
            if self._mp_send("team_event", {"event": "great_practice"}):
                return
        else:
            return
        try:
            if action == "bag_skate":
                _rs.apply_bag_skate(team, coach, roster)
            elif action == "speech":
                _rs.apply_inspiring_speech(team, coach, roster)
            elif action == "practice":
                _rs.apply_great_practice(team, coach, roster)
            else:
                return
        except Exception as e:
            self._coach_body.setText(
                f"<b style='color:{TOKENS['danger']}'>Action failed: {e}</b>")
            return
        self.refresh()

    # ------------------------------------------------------------------
    # Tab switching + refresh
    # ------------------------------------------------------------------
    def _on_tab_changed(self, index):
        self._load_tab(index)

    def _load_tab(self, index):
        if index == 0:
            self._load_room()
        elif index == 1:
            self._load_injuries()
        elif index == 2:
            self._load_groups()
        elif index == 3:
            self._load_talk()
        elif index == 4:
            self._load_rivalries()
        elif index == 5:
            self._load_coach()

    def _on_response_name_click(self, row, col):
        if col != 0:
            return
        item = self._response_table.item(row, 0)
        player = item.data(Qt.UserRole + 1) if item else None
        if player is not None and self.main_window:
            self.main_window.show_player(player)

    def refresh(self):
        self._load_crisis()
        self._update_injuries_tab_label()
        self._load_tab(self._tabs.currentIndex())
