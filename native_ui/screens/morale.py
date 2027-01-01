"""Team Morale / Dressing Room (native Qt port).

Port of web_ui/screens/morale.py (itself migrated from Tkinter
MoraleView / morale_window.py).

Six tabs: Room | Social Groups | Cascades | Team Talk | Rivalries |
Coach Carousel. GM action buttons (Bag Skate, Speech, Practice, Back Room,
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
    QTableWidget, QTableWidgetItem, QAbstractItemView, QHeaderView, QFrame,
    QScrollArea, QComboBox, QSpinBox, QCheckBox, QDialog, QGroupBox,
    QButtonGroup,
)
import importlib  # R18: deferred Tk-module imports use importlib.import_module
                  # (invisible to PyInstaller's static analysis).
from PySide6.QtCore import Qt, QTimer
from native_ui.wording import sentence
from native_ui.skin import QColor

from .base import (BaseScreen, clear_layout, SortItem, make_table,
                   cross_link_row, decorate_player_row, pill_label,
                   designed_empty_state)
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


TIER_LABEL = {
    "landed": "Landed (+2)",
    "steady": "Steady (+1)",
    "flat": "Flat (0)",
    "backfired": "Backfired (\u22121)",
}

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

TALK_TONES = [
    ("calm", "Calm",
     "Steadies nerves. Best when tied or protecting a lead — and the tone losing streaks crave."),
    ("fired-up", "Fired Up",
     "Chases a deficit. Electric when trailing or in rivalry games; reads as panic when comfortably ahead."),
    ("cautious", "Cautious",
     "Protects a lead. Locks in structure — the intermission talk of a coach sitting on two goals."),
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
    request/rescind, result showing LISTENED/IGNORED (p=NN%)."""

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
        prob = out.get("probability")
        ptxt = f" (p={round(prob * 100)}%)" if prob is not None else ""
        word = "AGREED" if listened else "REFUSED"
        color = TOKENS["good"] if listened else TOKENS["danger"]
        self._result.setText(
            f"<b style='color:{color}'>{word}{ptxt}</b>: {out.get('text', '')}")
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
        prob = out.get("probability")
        ptxt = f" (p={round(prob * 100)}%)" if prob is not None else ""
        word = "LISTENED" if listened else "IGNORED"
        color = TOKENS["good"] if listened else TOKENS["danger"]
        text = safe_call(lambda: out.get("text", ""), "")
        self._result.setText(
            f"<b style='color:{color}'>{word}{ptxt}</b>: {text}")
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

class MoraleScreen(BaseScreen):
    """Dressing-room management: six tabs, GM actions, talk composer,
    rivalries, crisis banner, coach carousel with two-step fire."""

    title = "Morale"

    # ------------------------------------------------------------------
    # Build
    # ------------------------------------------------------------------
    def _build_body(self):
        self._layout.addLayout(cross_link_row(self, [
            ("Dressing Room (groups & talks)", "dressing_room"),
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
        self._cascades_tab = self._make_cascades_tab()
        self._talk_tab = self._make_talk_tab()
        self._rivalries_tab = self._make_rivalries_tab()
        self._coach_tab = self._make_coach_tab()

        self._tabs.addTab(self._room_tab, "Room")
        # The hub's INJURIES & MORALE panel lands here; the injuries
        # report itself used to be nowhere (a plain count in the room
        # summary). Second tab, count in the label.
        self._tabs.addTab(self._injuries_tab, "Injuries")
        self._tabs.addTab(self._groups_tab, "Social Groups")
        self._tabs.addTab(self._cascades_tab, "Cascades")
        self._tabs.addTab(self._talk_tab, "Team Talk")
        self._tabs.addTab(self._rivalries_tab, "Rivalries")
        self._tabs.addTab(self._coach_tab, "Coach Carousel")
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

    def _room_summary_text(self, team):
        """Real room state for sparse-tab footers: chemistry, morale
        spread, captain, coach. No invented numbers."""
        roster = list(getattr(team, "roster", None) or [])
        bits = []
        if _rs is not None and roster:
            chem = safe_call(lambda: _rs.team_chemistry(
                roster, {"team": team}), {}, ) or {}
            if chem.get("score") is not None:
                bits.append(f"<b>Chemistry</b> {chem['score']:.0f}/100"
                            f" ({chem.get('label', '')})")
        morales = [float(getattr(p, "morale")) for p in roster
                   if isinstance(getattr(p, "morale", None),
                                 (int, float))]
        if morales:
            bits.append(f"<b>Room morale</b> avg "
                        f"{sum(morales) / len(morales):.0f}, "
                        f"low {min(morales):.0f}, high "
                        f"{max(morales):.0f} across {len(morales)} "
                        f"players")
        caps = [str(getattr(p, "full_name", "?")) for p in roster
                if str(getattr(p, "captaincy", "") or "") == "C"]
        bits.append(f"<b>Captain</b> {caps[0] if caps else 'vacant — assign letters on the Captains screen'}")
        coach = self._head_coach(team)
        bits.append("<b>Head coach</b> " + (
            str(safe_call(lambda: getattr(coach, "full_name", "Coach"),
                          "Coach")) if coach is not None
            else "none on staff — hire from Staff"))
        hurt = [p for p in roster if safe_call(
            lambda p=p: bool(getattr(p, "is_injured", False)), False)]
        bits.append(f"<b>Unavailable</b> {len(hurt)} injured")
        return "<br>".join(bits)

    def _summary_panel(self, layout, title):
        frame = QFrame()
        frame.setObjectName("tile")
        v = QVBoxLayout(frame)
        head = QLabel(title)
        head.setObjectName("section-subheader")
        v.addWidget(head)
        body = QLabel("")
        body.setWordWrap(True)
        body.setAlignment(Qt.AlignTop)
        v.addWidget(body, 1)
        layout.addWidget(frame, 1)
        return body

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
    def _make_room_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setSpacing(12)

        self._headline = QLabel("Dressing room")
        self._headline.setObjectName("section-header")
        layout.addWidget(self._headline)

        top_row = QHBoxLayout()

        # Coach card + GM actions
        coach_frame = QFrame()
        coach_frame.setObjectName("tile")
        coach_layout = QVBoxLayout(coach_frame)
        self._coach_body = QLabel("")
        self._coach_body.setWordWrap(True)
        coach_layout.addWidget(self._coach_body)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        self._action_buttons = {}
        for action, label in (
                ("bag_skate", "Bag Skate"),
                ("speech", "Speech"),
                ("practice", "Practice"),
                ("back_room", "Back Room"),
                ("advise_coach", "Advise Coach"),
                ("line_control", "Lines: Coach")):
            btn = QPushButton(label)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(
                lambda _c, a=action: self._gm_action(a))
            actions.addWidget(btn)
            self._action_buttons[action] = btn
        actions.addStretch()
        coach_layout.addLayout(actions)
        top_row.addWidget(coach_frame, 1)

        # Watch list
        watch_frame = QFrame()
        watch_frame.setObjectName("tile")
        watch_layout = QVBoxLayout(watch_frame)
        watch_title = QLabel("Watch list")
        watch_title.setObjectName("section-subheader")
        watch_layout.addWidget(watch_title)
        self._watch_body = QLabel("")
        self._watch_body.setWordWrap(True)
        watch_layout.addWidget(self._watch_body)
        watch_layout.addStretch()
        top_row.addWidget(watch_frame, 1)
        layout.addLayout(top_row)

        # Receipts
        receipts_frame = QFrame()
        receipts_frame.setObjectName("tile")
        receipts_layout = QVBoxLayout(receipts_frame)
        receipts_title = QLabel("Recent room decisions")
        receipts_title.setObjectName("section-subheader")
        receipts_layout.addWidget(receipts_title)
        receipts_sub = QLabel(
            "Causal receipts: who approved it, who gained, who paid, which relationship shifted.")
        style_text(receipts_sub, "muted", 12)
        receipts_sub.setWordWrap(True)
        receipts_layout.addWidget(receipts_sub)
        self._receipts_body = QLabel("")
        self._receipts_body.setWordWrap(True)
        receipts_layout.addWidget(self._receipts_body)
        layout.addWidget(receipts_frame)

        # Player response table
        resp_frame = QFrame()
        resp_frame.setObjectName("tile")
        resp_layout = QVBoxLayout(resp_frame)
        resp_title = QLabel("Player response to coach")
        resp_title.setObjectName("section-subheader")
        resp_layout.addWidget(resp_title)
        self._response_table = make_table(
            ["Player", "Engagement", "Response", "Happiness", "Morale", "Tier"],
            [248, 140, 180, 130, 110, 110])
        # Columns fill the frame (fixed widths summed to ~918px and
        # left a dead void on the right at desktop widths); the
        # table itself stretches so the room tab fills its height
        # instead of ending in a bottom void.
        _hdr = self._response_table.horizontalHeader()
        for _c in range(6):
            _hdr.setSectionResizeMode(_c, QHeaderView.Stretch)
        self._response_table.setMinimumHeight(240)
        self._response_table.cellClicked.connect(
            self._on_response_name_click)
        resp_layout.addWidget(self._response_table, 1)
        layout.addWidget(resp_frame, 3)

        # Feed + hierarchy
        bottom_row = QHBoxLayout()
        feed_frame = QFrame()
        feed_frame.setObjectName("tile")
        feed_layout = QVBoxLayout(feed_frame)
        feed_title = QLabel("Dynamics feed")
        feed_title.setObjectName("section-subheader")
        feed_layout.addWidget(feed_title)
        self._feed_body = QLabel("")
        self._feed_body.setWordWrap(True)
        self._feed_body.setAlignment(Qt.AlignTop)
        feed_layout.addWidget(self._feed_body, 1)
        bottom_row.addWidget(feed_frame, 1)

        hier_frame = QFrame()
        hier_frame.setObjectName("tile")
        hier_layout = QVBoxLayout(hier_frame)
        hier_title = QLabel("Hierarchy")
        hier_title.setObjectName("section-subheader")
        hier_layout.addWidget(hier_title)
        self._hierarchy_body = QLabel("")
        self._hierarchy_body.setWordWrap(True)
        self._hierarchy_body.setAlignment(Qt.AlignTop)
        hier_layout.addWidget(self._hierarchy_body, 1)
        bottom_row.addWidget(hier_frame, 1)
        layout.addLayout(bottom_row, 2)

        scroll.setWidget(inner)
        return scroll

    def _load_room(self):
        _gm, team, league = self._resolve()
        if team is None:
            return
        try:
            roster = list(getattr(team, "roster", None) or [])
        except Exception:
            roster = []

        # Chemistry headline
        score, label = 0, ""
        if _rs is not None:
            try:
                chem = _rs.team_chemistry(roster, {"team": team})
                score = chem.get("score", 0)
                label = chem.get("label", "")
            except Exception:
                _logger.debug("suppressed exception", exc_info=True)
        else:
            vals = [safe_call(lambda: max(0, min(100, int(getattr(p, "morale", 0) or 0))), 0)
                    for p in roster]
            score = round(sum(vals) / len(vals)) if vals else 0
        self._headline.setText(
            f"Chemistry {score}/100  {label}")

        # Coach card
        coach = self._head_coach(team)
        if coach is not None and _rs is not None:
            try:
                _rs.ensure_reputation_fields(coach)
                style = _rs.coach_style(coach)
                name = safe_call(lambda: getattr(coach, "full_name", "Coach"), "Coach")
                trust = safe_call(lambda: int(getattr(coach, "gm_trust", 70)), 70)
                desc = safe_call(lambda: style.get("description", ""), "")
                self._coach_body.setText(
                    f"<b style='font-size:15px'>{name}</b><br>"
                    f"{safe_call(lambda: style.get('label', ''), '')}<br>"
                    f"<span style='color:{TOKENS['muted']}'>{desc}</span><br>"
                    f"GM trust: {trust}/100")
            except Exception:
                self._coach_body.setText("No head coach on staff.")
                coach = None
        else:
            self._coach_body.setText("No head coach on staff.")
            coach = None
        line_control = safe_call(lambda: getattr(team, "line_control", "coach"), "coach")
        if "line_control" in self._action_buttons:
            self._action_buttons["line_control"].setText(
                "Lines: YOU (GM)" if line_control == "gm" else "Lines: Coach")

        # Watch list
        items = []
        if _rs is not None and coach is not None:
            try:
                issues = _rs.detect_dynamics_issues(
                    team, {"team": team}, roster, coach)
                items = [(i.get("severity", "low"), i.get("text", ""))
                         for i in (issues or [])]
            except Exception:
                items = []
        icon = {"high": "\U0001F534", "medium": "\U0001F7E1",
                "low": "\U0001F7E2"}
        if items:
            self._watch_body.setText("\n".join(
                f"{icon.get(s, '•')} {t}" for s, t in items))
        else:
            self._watch_body.setText(
                "\U0001F7E2 No structural issues detected. The room is stable.")

        # Receipts (authority kind only)
        receipts = []
        if _dr is not None:
            try:
                dr = _dr.ensure_dressing_room_fields(team)
                for rec in reversed(list(dr.get("practice_receipts") or [])):
                    if not isinstance(rec, dict) or rec.get("kind") != "authority":
                        continue
                    receipts.append(rec)
                    if len(receipts) >= 5:
                        break
            except Exception:
                receipts = []
        if receipts:
            lines = []
            for r in receipts:
                head = (f"<b>{r.get('title', '')}</b> "
                        f"<span style='color:{TOKENS['muted']}'>{r.get('date', '')} · "
                        f"choice: {r.get('choice', '')}</span>")
                gained = r.get("gained") or []
                paid = r.get("paid") or []
                body = ""
                if gained:
                    body += f"<br><span style='color:{TOKENS['good']}'>Gained: " + ", ".join(
                        f"{g[0]} {'+' if g[1] > 0 else ''}{g[1]}" for g in gained) + "</span>"
                if paid:
                    body += f"<br><span style='color:{TOKENS['danger']}'>Paid: " + ", ".join(
                        f"{g[0]} {g[1]}" for g in paid) + "</span>"
                for x in (r.get("relationships") or []):
                    body += f"<br><span style='color:{TOKENS['muted']}'>• {x}</span>"
                lines.append(head + body)
            self._receipts_body.setText("<br><br>".join(lines))
        else:
            self._receipts_body.setText(
                "No room decisions on record yet this season.")

        # Player response table
        players = []
        if _rs is not None:
            try:
                ctx = {"team": team}
                hierarchy = _rs.team_hierarchy(roster)
                tier_of = {}
                for tier, ps in hierarchy.items():
                    for p in ps:
                        tier_of[id(p)] = tier
                ordered = sorted(
                    roster, key=lambda x: _rs.hierarchy_score(x), reverse=True)
                for p in ordered:
                    _rs.ensure_reputation_fields(p)
                    resp = (_rs.player_coach_response(p, coach, ctx)
                            if coach else {"label": "Neutral"})
                    try:
                        eng = _rs.engagement_style(p).get("label", "")
                    except Exception:
                        eng = ""
                    players.append({
                        "name": safe_call(lambda: getattr(p, "full_name", "?"), "?"),
                        "engagement": eng,
                        "response": resp.get("label", "Neutral"),
                        "happiness": safe_call(lambda: int(getattr(p, "happiness", 70) or 0), 70),
                        "morale": safe_call(lambda: max(0, min(100, int(getattr(p, "morale", 0) or 0))), 0),
                        "tier": tier_of.get(id(p), "-"),
                        "player": p,
                    })
            except Exception:
                _logger.debug("suppressed exception", exc_info=True)
        if not players:
            for p in roster:
                players.append({
                    "name": safe_call(lambda: getattr(p, "full_name", "?"), "?"),
                    "engagement": "", "response": "Neutral",
                    "happiness": 70,
                    "morale": safe_call(lambda: max(0, min(100, int(getattr(p, "morale", 0) or 0))), 0),
                    "tier": "-",
                    "player": p,
                })
        self._response_table.setSortingEnabled(False)
        self._response_table.setRowCount(len(players))
        for row, p in enumerate(players):
            resp = p["response"]
            color = (TOKENS["good"] if resp == "Bought in"
                     else TOKENS["warn"] if resp == "Tuning out"
                     else TOKENS["danger"] if resp == "Quit on coach" else TOKENS["muted"])
            name_item = SortItem(p["name"])
            name_item.setData(Qt.UserRole + 1, p.get("player"))
            name_item.setToolTip("Click for player profile")
            resp_item = QTableWidgetItem(resp)
            resp_item.setForeground(QColor(color))
            for col, item in (
                    (0, name_item),
                    (1, QTableWidgetItem(p["engagement"] or "—")),
                    (2, resp_item),
                    (3, SortItem(f"{p['happiness']}/100", p["happiness"])),
                    (4, SortItem(f"{p['morale']}/100", p["morale"])),
                    (5, QTableWidgetItem(str(p["tier"])))):
                self._response_table.setItem(row, col, item)
            decorate_player_row(self._response_table, row,
                                p.get("player"), 0)
        self._response_table.setSortingEnabled(True)

        # Dynamics feed
        feed = []
        if _rs is not None:
            try:
                feed = _rs.get_dynamics_feed(team, limit=25) or []
            except Exception:
                feed = []
        if feed:
            icons = {"up": "\u25b2", "down": "\u25bc"}
            self._feed_body.setText("\n".join(
                f"{icons.get(e.get('tone'), '•')} {e.get('date', '')} {e.get('text', '')}"
                for e in feed))
        else:
            self._feed_body.setText(
                "🏒 No dynamics yet this season.\n"
                "The room writes this feed itself — wins, "
                "scratches, speeches and slumps land here once "
                "games count. Next move: set lines, name your "
                "letters, then Continue.")

        # Hierarchy
        hier_lines = []
        if _rs is not None:
            try:
                hierarchy = _rs.team_hierarchy(roster)
                for tier, ps in hierarchy.items():
                    names = ", ".join(
                        safe_call(lambda: getattr(p, "full_name", "?"), "?")
                        for p in ps[:5])
                    hier_lines.append(f"<b>{tier}</b> ({len(ps)}): {names}")
            except Exception:
                _logger.debug("suppressed exception", exc_info=True)
        self._hierarchy_body.setText(
            "<br>".join(hier_lines) if hier_lines else "No hierarchy data.")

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
        team_name = str(getattr(team, "team_name", "") or "")
        if not hurt:
            card = QFrame()
            card.setObjectName("tile")
            cl = QHBoxLayout(card)
            cl.addWidget(pill_label("✓ All clear", "#14532d", "#bbf7d0"))
            ok = QLabel("Full roster available — no injuries. "
                        "Condition and fatigue live on the Condition "
                        "screen.")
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
            "Return dates are estimates from the club's upcoming "
            "fixtures — the medical timeline decides. Timeline bars "
            "show games served against the diagnosed total where "
            "that total was recorded.")
        style_text(note, "faint", 11, 600,
                   extra="background: transparent;")
        note.setWordWrap(True)
        body.addWidget(note)

    # ------------------------------------------------------------------
    # Social groups tab
    # ------------------------------------------------------------------
    def _make_groups_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setSpacing(12)

        atmo_frame = QFrame()
        atmo_frame.setObjectName("tile")
        atmo_layout = QVBoxLayout(atmo_frame)
        t = QLabel("Room atmosphere")
        t.setObjectName("section-subheader")
        atmo_layout.addWidget(t)
        self._atmosphere_body = QLabel("")
        self._atmosphere_body.setWordWrap(True)
        atmo_layout.addWidget(self._atmosphere_body)
        layout.addWidget(atmo_frame)

        self._clique_container = QVBoxLayout()
        self._clique_container.setSpacing(12)
        clique_wrap = QWidget()
        clique_wrap.setLayout(self._clique_container)
        layout.addWidget(clique_wrap)

        fl_frame = QFrame()
        fl_frame.setObjectName("tile")
        fl_layout = QVBoxLayout(fl_frame)
        ft = QLabel("Floaters")
        ft.setObjectName("section-subheader")
        fl_layout.addWidget(ft)
        sub = QLabel("No circle of their own — higher integration risk, lower cascade pull.")
        style_text(sub, "muted", 12)
        sub.setWordWrap(True)
        fl_layout.addWidget(sub)
        self._floaters_body = QLabel("")
        self._floaters_body.setWordWrap(True)
        fl_layout.addWidget(self._floaters_body)
        layout.addWidget(fl_frame)

        layout.addStretch()
        scroll.setWidget(inner)
        return scroll

    def _load_groups(self):
        _gm, team, league = self._resolve()
        if team is None:
            return
        if _dr is None:
            self._atmosphere_body.setText("No dressing-room data yet.")
            self._floaters_body.setText("")
            return
        try:
            atmo = _dr.room_atmosphere(team)
        except Exception:
            atmo = None
        if atmo:
            color = _bar_color(atmo.get("score", 70) or 70)
            self._atmosphere_body.setText(
                f"<b>{atmo.get('label', '')}</b> "
                f"<b style='color:{color}'>{atmo.get('score', '?')}/100</b><br>"
                f"Mood: {atmo.get('mood', '?')} · "
                f"Cohesion: {atmo.get('cohesion', '?')}<br>"
                f"<span style='color:{TOKENS['muted']}'>Mood is the room's mean morale; "
                f"cohesion is how much of the roster sits inside bonded groups.</span>")
        else:
            self._atmosphere_body.setText("No dressing-room data yet.")

        clear_layout(self._clique_container)
        cliques = []
        floaters = []
        try:
            cliques = _dr.form_cliques(team)
        except Exception:
            cliques = []
        try:
            floaters = _dr.floaters(team)
        except Exception:
            floaters = []
        roster = list(getattr(team, "roster", None) or [])
        by_id = {}
        for p in roster:
            try:
                by_id[_dr._pid(p)] = p
            except Exception:
                continue
        if cliques:
            for c in cliques:
                member_ids = c.get("member_ids", set()) or set()
                members = []
                for pid in member_ids:
                    p = by_id.get(pid)
                    if p is None:
                        continue
                    members.append(safe_call(
                        lambda: getattr(p, "full_name", "?"), "?"))
                members.sort()
                card = QFrame()
                card.setObjectName("tile")
                card_layout = QVBoxLayout(card)
                head = QLabel(
                    f"<b style='font-size:14px'>{c.get('name', '')}</b> "
                    f"<span style='color:{TOKENS['muted']}'>{c.get('kind', '')}</span>")
                head.setWordWrap(True)
                card_layout.addWidget(head)
                meta = (f"{c.get('size', len(members))} members · "
                        f"bond {round((c.get('bond', 0) or 0) * 100)}% · "
                        f"voice: <b>{c.get('leader', '—')}</b>")
                if c.get("mean_age") is not None:
                    meta += f" · avg age {c.get('mean_age')}"
                if c.get("nationality"):
                    meta += f" · {c.get('nationality')}"
                meta_lbl = QLabel(meta)
                meta_lbl.setWordWrap(True)
                style_text(meta_lbl, "muted", 12)
                card_layout.addWidget(meta_lbl)
                mood = c.get("mood", 70) or 70
                mood_lbl = QLabel(
                    f"Mood: <b style='color:{_bar_color(mood)}'>{mood}</b>")
                card_layout.addWidget(mood_lbl)
                mem_lbl = QLabel(", ".join(members) if members
                                 else "No members")
                mem_lbl.setWordWrap(True)
                card_layout.addWidget(mem_lbl)
                self._clique_container.addWidget(card)
        else:
            self._clique_container.addWidget(designed_empty_state(
                "🧢", "No circles formed yet",
                "The room is all floaters — cliques crystallise "
                "around lines, letters and road trips once the "
                "season rolls.",
                actions=(("Set lines ›",
                          lambda: self.navigate_to("lines")),),
                compact=True))
        if floaters:
            self._floaters_body.setText(
                ", ".join(f.get("name", "?") for f in floaters))
        else:
            self._floaters_body.setText(
                "Everyone belongs somewhere. Rare air.")

    # ------------------------------------------------------------------
    # Cascades tab
    # ------------------------------------------------------------------
    def _make_cascades_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setSpacing(12)

        row = QHBoxLayout()

        log_frame = QFrame()
        log_frame.setObjectName("tile")
        log_layout = QVBoxLayout(log_frame)
        lt = QLabel("Room log")
        lt.setObjectName("section-subheader")
        log_layout.addWidget(lt)
        sub = QLabel("Every arrival, departure, talk, and press moment — and how the room absorbed it.")
        style_text(sub, "muted", 12)
        sub.setWordWrap(True)
        log_layout.addWidget(sub)
        self._cascade_log = QLabel("")
        self._cascade_log.setWordWrap(True)
        self._cascade_log.setAlignment(Qt.AlignTop)
        log_layout.addWidget(self._cascade_log, 1)
        row.addWidget(log_frame, 1)

        arr_frame = QFrame()
        arr_frame.setObjectName("tile")
        arr_layout = QVBoxLayout(arr_frame)
        at = QLabel("Recent arrivals")
        at.setObjectName("section-subheader")
        arr_layout.addWidget(at)
        sub2 = QLabel("How settled each new face is. Integration grows with games played and having a circle.")
        style_text(sub2, "muted", 12)
        sub2.setWordWrap(True)
        arr_layout.addWidget(sub2)
        self._arrivals_body = QLabel("")
        self._arrivals_body.setWordWrap(True)
        self._arrivals_body.setAlignment(Qt.AlignTop)
        arr_layout.addWidget(self._arrivals_body, 1)
        row.addWidget(arr_frame, 1)

        layout.addLayout(row, 2)
        self._cascade_summary = self._summary_panel(
            layout, "ROOM STATE — WHAT THE LOG IS ACTING ON")
        scroll.setWidget(inner)
        return scroll

    def _load_cascades(self):
        _gm, team, league = self._resolve()
        if team is None:
            return
        self._cascade_summary.setText(self._room_summary_text(team))
        if _dr is None:
            self._cascade_log.setText(
                "No dressing-room data yet. Why: no room events "
                "have been recorded in this save. Next step: play "
                "games and make room decisions — arrivals, talks "
                "and press moments log here with their fallout.")
            self._arrivals_body.setText(
                "No arrivals to settle. New signings and call-ups "
                "appear here with an integration score.")
            return
        try:
            dr = _dr.ensure_dressing_room_fields(team)
            log = list(dr.get("mood_log", []) or [])[-25:]
        except Exception:
            log, dr = [], {}
        if log:
            self._cascade_log.setText(
                "\n".join(f"• {l}" for l in reversed(log)))
        else:
            self._cascade_log.setText(
                "Nothing has shaken the room yet this season. "
                "Arrivals, departures, talks and press moments "
                "land here as they happen — a quiet log is a "
                "stable room, not missing data.")
        roster = list(getattr(team, "roster", None) or [])
        by_id = {}
        for p in roster:
            try:
                by_id[_dr._pid(p)] = p
            except Exception:
                continue
        arrivals = []
        try:
            for pid, rec in (dr.get("arrivals", {}) or {}).items():
                p = by_id.get(pid)
                if p is None:
                    continue
                arrivals.append({
                    "name": safe_call(lambda: getattr(p, "full_name", "?"), "?"),
                    "integration": _dr.integration_of(team, p),
                })
            arrivals.sort(key=lambda a: a["integration"])
        except Exception:
            arrivals = []
        if arrivals:
            self._arrivals_body.setText("\n".join(
                f"<b>{a['name']}</b> — settled "
                f"<b style='color:{_bar_color(a['integration'])}'>"
                f"{a['integration']}%</b>" for a in arrivals))
        else:
            self._arrivals_body.setText(
                "No new faces this season. Sign, trade for or "
                "call up a player and his settling-in score "
                "tracks here until he has a circle.")

    # ------------------------------------------------------------------
    # Team talk tab
    # ------------------------------------------------------------------
    def _make_talk_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setSpacing(10)

        t = QLabel("Team talk")
        t.setObjectName("section-subheader")
        layout.addWidget(t)
        sub = QLabel(
            "Address the room before the game or between periods. Tone, speaker, "
            "and moment all matter — the wrong words at the wrong time backfire. "
            "Repeats in the same situation get tuned out.")
        style_text(sub, "muted", 12)
        sub.setWordWrap(True)
        layout.addWidget(sub)

        self._talk_pending = QLabel("")
        self._talk_pending.setWordWrap(True)
        layout.addWidget(self._talk_pending)

        for title, attr, options in (
                ("Situation", "_talk_situation",
                 [("pregame", "Pregame"), ("intermission", "Intermission")]),):
            h = QLabel(sentence(title))
            h.setObjectName("section-subheader")
            layout.addWidget(h)
            pills = _PillGroup(options, default=options[0][0])
            pills.connect(self._update_talk_preview)
            setattr(self, attr, pills)
            layout.addWidget(pills)
        self._talk_situation.set_value("pregame")
        # Score state is derived from game state, not user-editable.
        # (Pregame defaults to tied; intermission uses live score when
        # available.)
        self._talk_score_label = QLabel("")
        self._talk_score_label.setObjectName("tile")

        h = QLabel("Speaker")
        h.setObjectName("section-subheader")
        layout.addWidget(h)
        self._talk_speaker = _PillGroup(
            [("coach", "Head Coach"), ("captain", "Captain")],
            default="coach")
        self._talk_speaker.connect(self._update_talk_preview)
        layout.addWidget(self._talk_speaker)

        h = QLabel("Context (from game state)")
        h.setObjectName("section-subheader")
        layout.addWidget(h)
        layout.addWidget(QLabel(
            "Score, rivalry, and streak are read from the league — "
            "they can't be edited."))
        ctx_row = QHBoxLayout()
        self._talk_rival_label = QLabel("")
        self._talk_rival_label.setObjectName("tile")
        ctx_row.addWidget(self._talk_rival_label)
        self._talk_streak_label = QLabel("")
        self._talk_streak_label.setObjectName("tile")
        ctx_row.addWidget(self._talk_streak_label)
        ctx_row.addStretch()
        layout.addLayout(ctx_row)
        layout.addWidget(self._talk_score_label)

        h = QLabel("Tone")
        h.setObjectName("section-subheader")
        layout.addWidget(h)
        self._talk_tones = _PillGroup(
            [(k, label) for k, label, _b in TALK_TONES], default="calm")
        self._talk_tones.connect(self._update_talk_preview)
        layout.addWidget(self._talk_tones)
        self._tone_blurbs = {}
        for key, _lab, blurb in TALK_TONES:
            lbl = QLabel(f"• {blurb}")
            style_text(lbl, "muted", 11)
            lbl.setWordWrap(True)
            self._tone_blurbs[key] = lbl
            layout.addWidget(lbl)

        self._talk_preview = QLabel("")
        self._talk_preview.setWordWrap(True)
        self._talk_preview.setObjectName("tile")
        layout.addWidget(self._talk_preview)

        deliver = QPushButton("Deliver Talk")
        deliver.setObjectName("primary-btn")
        deliver.setCursor(Qt.PointingHandCursor)
        deliver.clicked.connect(self._deliver_talk)
        layout.addWidget(deliver)
        self._talk_summary = self._summary_panel(
            layout, "The room you are talking to")
        scroll.setWidget(inner)
        return scroll

    def _live_game_score(self, team):
        """Get the live score for the user's team from the active game sim.

        Returns (score_state, has_authoritative_score) where score_state is
        one of "leading"|"trailing"|"tied", or (None, False) if no live game
        with the user's team is in progress.

        The authoritative source is watch.py's _watch dict, which tracks the
        background GameSim thread. We do NOT fabricate a score when no live
        game exists.
        """
        try:
            import sys as _sys
            _watch_mod = _sys.modules.get("native_ui.screens.watch")
            _watch = getattr(_watch_mod, "_watch", None) if _watch_mod else None
        except Exception:
            _watch = None
        if _watch is None:
            return None, False
        try:
            thread = _watch.get("thread")
            sim = _watch.get("sim")
            # No live sim running.
            if sim is None:
                return None, False
            if thread is not None:
                try:
                    if not thread.is_alive():
                        return None, False
                except Exception:
                    _logger.debug("suppressed exception", exc_info=True)
            # Check if the user's team is in this game.
            my_name = getattr(team, "team_name", "")
            home_name = _watch.get("home_name", "")
            away_name = _watch.get("away_name", "")
            is_home = (my_name and my_name == home_name)
            is_away = (my_name and my_name == away_name)
            if not (is_home or is_away):
                return None, False
            # Get the live score from the sim.
            hs = int(getattr(sim, "home_score", 0) or 0)
            aws = int(getattr(sim, "away_score", 0) or 0)
            my_score = hs if is_home else aws
            opp_score = aws if is_home else hs
            if my_score > opp_score:
                return "leading", True
            elif my_score < opp_score:
                return "trailing", True
            else:
                return "tied", True
        except Exception:
            return None, False
        return None, False

    def _talk_derived_context(self):
        """Derive talk context from game state (not user input).

        Score state, rivalry, and streak are factual — the user must not
        be able to fabricate advantageous context for the tone/outcome
        calculation in give_talk().

        Score state is derived from the authoritative live game sim when
        available. If no live game is in progress, score_state is None
        (unavailable) — we do NOT fabricate a "tied" default for
        intermission talks.
        """
        _gm, team, league = self._resolve()
        ctx = {"score_state": None, "rival": False, "streak": 0,
               "score_authoritative": False}
        if team is None:
            return ctx
        # Streak: positive = winning streak, negative = losing streak.
        try:
            ws = int(getattr(team, "win_streak", 0) or 0)
            if ws > 0:
                ctx["streak"] = ws
            else:
                # Derive losing streak from recent_results (W/L/OTL).
                rr = list(getattr(team, "recent_results", None) or [])
                losing = 0
                for r in reversed(rr):
                    if r == "W":
                        break
                    losing += 1
                ctx["streak"] = -losing
            ctx["streak"] = max(-20, min(20, ctx["streak"]))
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        # Rivalry: is the next opponent a declared rival?
        try:
            if _rs is not None and league is not None:
                rivalries = safe_call(lambda: _rs._rivalry_store(league), []) or []
                # Find next scheduled opponent.
                opp = self._next_opponent(team, league)
                if opp is not None:
                    r = safe_call(lambda: _rs.rivalry_between(
                        rivalries, team, opp))
                    ctx["rival"] = bool(r)
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        # Score state: derived from the authoritative live game sim when
        # available. For pregame (no game in progress), the score is 0-0
        # which is genuinely "tied". For intermission, we need a live game;
        # if none exists, score_state stays None (unavailable) and we do
        # NOT fabricate a tie.
        try:
            situation = ""
            try:
                situation = self._talk_situation.value() or "pregame"
            except Exception:
                _logger.debug("suppressed exception", exc_info=True)
            live_state, authoritative = self._live_game_score(team)
            if authoritative and live_state:
                ctx["score_state"] = live_state
                ctx["score_authoritative"] = True
            elif situation == "pregame":
                # Pregame: no game has started, 0-0 is factual, not fabricated.
                ctx["score_state"] = "tied"
                ctx["score_authoritative"] = True
            # Else: intermission with no live game — score_state stays None
            # (unavailable). The UI will show this and block the talk.
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        return ctx

    def _next_opponent(self, team, league):
        """Find the next scheduled opponent for team."""
        try:
            gm = getattr(self.game, "game_manager", None) or self.game
            today = getattr(gm, "current_date", None)
            today_key = today.date() if hasattr(today, "date") else today
            my_name = getattr(team, "team_name", "")
            sched = list(getattr(league, "schedule", None) or [])
            best = None
            for item in sched:
                try:
                    if isinstance(item, dict):
                        gd = item.get("date")
                        gd = gd.date() if hasattr(gd, "date") else gd
                        if gd is None or (today_key and gd < today_key):
                            continue
                        hn = getattr(item.get("home_team"), "team_name",
                                     item.get("home_team"))
                        an = getattr(item.get("away_team"), "team_name",
                                     item.get("away_team"))
                        if hn == my_name:
                            opp = item.get("away_team")
                        elif an == my_name:
                            opp = item.get("home_team")
                        else:
                            continue
                        if best is None or gd < best[0]:
                            best = (gd, opp)
                except Exception:
                    continue
            return best[1] if best else None
        except Exception:
            return None

    def _talk_inputs(self):
        derived = self._talk_derived_context()
        return {
            "tone": self._talk_tones.value() or "calm",
            "situation": self._talk_situation.value() or "pregame",
            "score_state": derived["score_state"],
            "speaker": self._talk_speaker.value() or "coach",
            "rival": derived["rival"],
            "streak": derived["streak"],
        }

    @staticmethod
    def _talk_fit(tone, score_state, situation, rival, streak):
        """The engine's own read of the tone; 55 when it is not there."""
        if _dr is None:
            return 55
        return _dr.talk_fit(tone, score_state, situation, rival, streak)

    def _update_talk_preview(self):
        if _dr is None:
            self._talk_preview.setText("Talk engine unavailable.")
            return
        _gm, team, league = self._resolve()
        if team is None:
            return
        inp = self._talk_inputs()
        # Refresh the derived-context labels.
        try:
            ss = inp["score_state"]
            if ss is None:
                self._talk_score_label.setText(
                    "Score: <b>Unavailable</b> (no live game)")
            else:
                self._talk_score_label.setText(f"Score: <b>{ss.capitalize()}</b>")
            rv = "Yes — rivalry game" if inp["rival"] else "No rivalry"
            self._talk_rival_label.setText(f"Rivalry: <b>{rv}</b>")
            st = inp["streak"]
            if st > 0:
                st_txt = f"W{st}"
            elif st < 0:
                st_txt = f"L{-st}"
            else:
                st_txt = "—"
            self._talk_streak_label.setText(f"Streak: <b>{st_txt}</b>")
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        try:
            if inp["speaker"] == "captain":
                cap = _dr.captain_of(team)
                speaker_inf = _dr.influence_of(cap) if cap is not None else 50
                speaker_name = _dr._name(cap) if cap is not None else "the captain"
                cap_label = (f"Captain ({_dr._name(cap)})"
                             if cap is not None else "Captain")
            else:
                speaker_inf = _dr._coach_influence(team)
                speaker_name = "the coach"
                cap = None
                cap_label = "Captain"
            # keep captain pill label live
            for key, btn in self._talk_speaker._buttons.items():
                if key == "captain":
                    btn.setText(cap_label)
            fit = self._talk_fit(inp["tone"], inp["score_state"],
                                 inp["situation"], inp["rival"], inp["streak"])
            base = 0.55 * speaker_inf + 0.45 * fit
            lo, hi = base - 10, base + 10

            def tier(e):
                if e >= 78:
                    return "landed"
                if e >= 55:
                    return "steady"
                if e >= 35:
                    return "flat"
                return "backfired"

            order = ("landed", "steady", "flat", "backfired")
            likely = sorted({tier(lo), tier(hi), tier(base)},
                            key=order.index)
            dr = _dr.ensure_dressing_room_fields(team)
            key = ("intermission" if inp["situation"] == "intermission"
                   else "pregame")
            pending = dr.get(key)
            repeat = isinstance(pending, dict)

            colors = {"landed": TOKENS["good"], "steady": TOKENS["muted"],
                      "flat": TOKENS["warn"], "backfired": TOKENS["danger"]}
            chips = " ".join(
                f"<b style='color:{colors[t]}'>{TIER_LABEL[t]}</b>"
                for t in likely)
            html = (
                f"Tone fit: <b style='color:{_bar_color(int(fit))}'>"
                f"{int(fit)}/100</b> "
                f"<span style='color:{TOKENS['muted']}'>({speaker_name}, influence "
                f"{int(speaker_inf)})</span><br>"
                f"Effectiveness range: {round(lo, 1)}\u2013{round(hi, 1)}<br>"
                f"Likely outcome: {chips}")
            if repeat:
                html += (f"<br><span style='color:{TOKENS['warn']}'>\u26a0 The room has "
                         "already heard today's words for this situation — "
                         "delivering again replaces the pending talk but grants "
                         "no further lift.</span>")
            if inp["situation"] == "intermission" and inp["score_state"] is None:
                html += (f"<br><span style='color:{TOKENS['danger_light']}'>\u26a0 No live game "
                         "in progress — score unavailable. Start watching "
                         "a game for an intermission talk, or switch to "
                         "Pregame.</span>")
            self._talk_preview.setText(html)
        except Exception as e:
            self._talk_preview.setText(f"Preview unavailable: {e}")

    def _load_talk(self):
        _gm, team, league = self._resolve()
        if team is None:
            return
        self._talk_summary.setText(
            self._room_summary_text(team) +
            "<br><br>Tone lands against this room, not in a "
            "vacuum: a fragile room needs calm, a flat room "
            "needs fire, and the same speech twice in the same "
            "situation gets tuned out.")
        if _dr is None:
            return
        try:
            dr = _dr.ensure_dressing_room_fields(team)
            pend_lines = []
            for key, label in (("pregame", "Pregame"),
                               ("intermission", "Intermission")):
                rec = dr.get(key)
                if isinstance(rec, dict):
                    pend_lines.append(
                        f"<b>{label}:</b> {rec.get('speaker', '')} gave a "
                        f"<b>{rec.get('tone', '')}</b> talk — "
                        f"{rec.get('outcome', '')}. "
                        f"<span style='color:{TOKENS['muted']}'>{rec.get('note', '')}</span>")
            self._talk_pending.setText(
                "<br>".join(pend_lines) if pend_lines
                else "No talk pending — the room is waiting to hear something.")
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        self._update_talk_preview()

    def _deliver_talk(self):
        if _dr is None:
            return
        _gm, team, league = self._resolve()
        if team is None:
            return
        inp = self._talk_inputs()
        # Do NOT feed a fabricated score to give_talk(). If this is an
        # intermission talk with no live game, the score is unavailable —
        # block the talk rather than inventing a "tied" default.
        if inp["situation"] == "intermission" and inp["score_state"] is None:
            self._talk_preview.setText(
                "Cannot give an intermission talk: no live game in progress. "
                "Start watching a game first, or choose Pregame.")
            return
        # For pregame, None can't happen (defaults to tied=0-0), but guard
        # anyway to never pass None into give_talk.
        score_state = inp["score_state"] or "tied"
        try:
            out = _dr.give_talk(
                team, inp["tone"],
                {"situation": inp["situation"],
                 "score_state": score_state,
                 "rival": inp["rival"], "streak": inp["streak"]},
                inp["speaker"], day_key=self._date_str())
        except Exception as e:
            self._talk_preview.setText(f"Could not deliver talk: {e}")
            return
        outcome = ""
        if isinstance(out, dict):
            outcome = safe_call(lambda: out.get("outcome", ""), "") or ""
            lines = safe_call(lambda: out.get("lines", []), []) or []
            if lines:
                outcome = ("<br>".join(lines) + "<br>" + outcome
                           if outcome else "<br>".join(lines))
        self._talk_pending.setText(
            f"<b style='color:{TOKENS['good']}'>Delivered.</b> {outcome}"
            if outcome else f"<b style='color:{TOKENS['good']}'>Delivered.</b>")
        self.refresh()

    # ------------------------------------------------------------------
    # Rivalries tab
    # ------------------------------------------------------------------
    def _make_rivalries_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setSpacing(12)

        row = QHBoxLayout()

        blood_frame = QFrame()
        blood_frame.setObjectName("tile")
        blood_layout = QVBoxLayout(blood_frame)
        bt = QLabel("Bad blood on record")
        bt.setObjectName("section-subheader")
        blood_layout.addWidget(bt)
        self._rivalries_body = QLabel("")
        self._rivalries_body.setWordWrap(True)
        self._rivalries_body.setAlignment(Qt.AlignTop)
        blood_layout.addWidget(self._rivalries_body, 1)
        row.addWidget(blood_frame, 1)

        decl_frame = QFrame()
        decl_frame.setObjectName("tile")
        decl_layout = QVBoxLayout(decl_frame)
        dt = QLabel("Declare a rival")
        dt.setObjectName("section-subheader")
        decl_layout.addWidget(dt)
        dsub = QLabel(
            "Name your enemy. A declaration sets the heat to 70, makes those games "
            "genuinely hostile, and never fades until you renounce it. The league will hear about it.")
        style_text(dsub, "muted", 12)
        dsub.setWordWrap(True)
        decl_layout.addWidget(dsub)

        dh = QLabel("Team rival")
        dh.setObjectName("section-subheader")
        decl_layout.addWidget(dh)
        team_row = QHBoxLayout()
        self._rival_team_pick = QComboBox()
        self._rival_team_pick.setMinimumWidth(180)
        team_row.addWidget(self._rival_team_pick)
        decl_team_btn = QPushButton("Declare team rival")
        decl_team_btn.clicked.connect(
            lambda: self._declare_rivalry(
                "team", self._rival_team_pick.currentData()))
        team_row.addWidget(decl_team_btn)
        team_row.addStretch()
        decl_layout.addLayout(team_row)

        ch = QLabel("Personal beef")
        ch.setObjectName("section-subheader")
        decl_layout.addWidget(ch)
        csub = QLabel("A personal feud with an opposing head coach — declared through their team.")
        style_text(csub, "muted", 12)
        csub.setWordWrap(True)
        decl_layout.addWidget(csub)
        coach_row = QHBoxLayout()
        self._rival_coach_pick = QComboBox()
        self._rival_coach_pick.setMinimumWidth(180)
        coach_row.addWidget(self._rival_coach_pick)
        decl_coach_btn = QPushButton("Declare coach beef")
        decl_coach_btn.clicked.connect(
            lambda: self._declare_rivalry(
                "coach", self._rival_coach_pick.currentData()))
        coach_row.addWidget(decl_coach_btn)
        coach_row.addStretch()
        decl_layout.addLayout(coach_row)

        decl_layout.addWidget(QLabel("Declared rivalries"))
        self._declared_body = QLabel("")
        self._declared_body.setWordWrap(True)
        decl_layout.addWidget(self._declared_body)
        self._declared_buttons = QVBoxLayout()
        decl_layout.addLayout(self._declared_buttons)
        decl_layout.addStretch()
        row.addWidget(decl_frame, 1)

        layout.addLayout(row, 2)
        self._rivalry_summary = self._summary_panel(
            layout, "HEAT CHECK — HOW RIVALRIES WORK HERE")
        scroll.setWidget(inner)
        return scroll

    def _load_rivalries(self):
        _gm, team, league = self._resolve()
        if team is None or league is None:
            return
        my_name = safe_call(lambda: getattr(team, "team_name", ""), "")

        # Team pickers
        teams = []
        try:
            teams = sorted(
                str(getattr(t, "team_name", ""))
                for t in (getattr(league, "teams", []) or [])
                if getattr(t, "team_name", "")
                and getattr(t, "team_name", "") != my_name)
        except Exception:
            teams = []
        for combo in (self._rival_team_pick, self._rival_coach_pick):
            combo.blockSignals(True)
            combo.clear()
            for name in teams:
                combo.addItem(name, name)
            combo.blockSignals(False)

        self._rivalry_summary.setText(
            self._room_summary_text(team) +
            "<br><br>Heat builds from playoff series, dirty hits, "
            "poached players and declared beefs; declared heat "
            "starts at 70 and never fades until you renounce it. "
            "Hot rivalries make those games genuinely hostile — "
            "and make your room care more about winning them.")
        if _rs is None:
            self._rivalries_body.setText(
                "No bad blood on record. Yet. Declare a rival on "
                "the right, or let a playoff series do it for you.")
            return
        entries = []
        declared = []
        try:
            rivalries = list(getattr(league, "rivalries", []) or [])
            coach = self._head_coach(team)
            cname = (safe_call(lambda: getattr(coach, "full_name", ""), "")
                     if coach else "")
            # Coach beefs
            if coach is not None:
                for r in _rs.get_rivalries_for(rivalries, coach)[:3]:
                    other = (r["b_name"] if r["a_name"] == cname
                             else r["a_name"])
                    entries.append({
                        "category": "coach", "label": other,
                        "intensity": round(r.get("intensity", 0)),
                        "origin": str(r.get("origin", "")).replace("_", " "),
                        "solidified": bool(r.get("solidified")),
                    })
            # Team rivalries
            team_rs = [r for r in rivalries
                       if r.get("kind") == "team_team"
                       and (r.get("a", (None, ""))[1] == my_name
                            or r.get("b", (None, ""))[1] == my_name)]
            team_rs.sort(key=lambda r: -r.get("intensity", 0))
            for r in team_rs[:3]:
                other = (r["b_name"] if r.get("a", (None, ""))[1] == my_name
                         else r["a_name"])
                entries.append({
                    "category": "team", "label": other,
                    "intensity": round(r.get("intensity", 0)),
                    "origin": str(r.get("origin", "")).replace("_", " "),
                    "solidified": bool(r.get("solidified")),
                })
            # Loudest player beefs
            beefs = []
            for p in list(getattr(team, "roster", None) or []):
                try:
                    beefs += _rs.get_rivalries_for(rivalries, p)
                except Exception:
                    continue
            beefs.sort(key=lambda r: -r.get("intensity", 0))
            for r in beefs[:2]:
                entries.append({
                    "category": "player",
                    "label": f"{r['a_name']} vs {r['b_name']}",
                    "intensity": round(r.get("intensity", 0)),
                    "origin": str(r.get("origin", "")).replace("_", " "),
                    "solidified": bool(r.get("solidified")),
                })
            # GM-declared (renounceable)
            for r in _rs.declared_rivalries_for(rivalries, team):
                my_keys = {("team", my_name), ("gm", my_name)}
                other = (r["b_name"] if r.get("a") in my_keys
                         else r["a_name"])
                kind = ("team" if r.get("kind") == "team_team"
                        else "coach")
                declared.append({
                    "label": other, "kind": kind,
                    "intensity": round(r.get("intensity", 0)),
                })
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)

        icons = {"coach": "\U0001F525", "team": "🏒",
                 "player": "\U0001F94A"}
        if entries:
            self._rivalries_body.setText("<br>".join(
                f"{icons.get(x['category'], '•')} "
                f"{'🔒 ' if x['solidified'] else ''}"
                f"<b>{x['label']}</b> "
                f"<span style='color:{TOKENS['muted']}'>— heat {x['intensity']} "
                f"({x['origin'] or 'bad blood'})</span>"
                for x in entries))
        else:
            self._rivalries_body.setText("No bad blood on record. Yet.")

        clear_layout(self._declared_buttons)
        if declared:
            self._declared_body.setText("")
            for x in declared:
                row = QHBoxLayout()
                lbl = QLabel(
                    f"\U0001F4E2 Declared rival: <b>{x['label']}</b> "
                    f"<span style='color:{TOKENS['muted']}'>({x['intensity']})</span>")
                lbl.setWordWrap(True)
                row.addWidget(lbl, 1)
                rb = QPushButton("Renounce")
                rb.clicked.connect(
                    lambda _c, k=x["kind"], t=x["label"]:
                    self._renounce_rivalry(k, t))
                row.addWidget(rb)
                wrap = QWidget()
                wrap.setLayout(row)
                self._declared_buttons.addWidget(wrap)
        else:
            self._declared_body.setText("No declared rivalries.")

    def _declare_rivalry(self, kind, target):
        _gm, team, league = self._resolve()
        if team is None or league is None or not target or _rs is None:
            return
        # MP routing first (mainline parity with
        # morale_window.RivalryDialog._declare): on a multiplayer client
        # the declaration goes to the host -- no local mutation, the next
        # STATE_SYNC refreshes the screen.
        if self._mp_send("declare_rivalry",
                         {"target_team": target, "target_kind": kind}):
            return
        target_team = None
        for t in list(getattr(league, "teams", []) or []):
            try:
                if str(getattr(t, "team_name", "")) == str(target):
                    target_team = t
                    break
            except Exception:
                continue
        if target_team is None:
            self._declared_body.setText(f"Team not found: {target}")
            return
        try:
            rec, label = _rs.declare_rivalry_for_gm(
                league, team, target_team, target_kind=kind)
            self._declared_body.setText(
                f"<b style='color:{TOKENS['good']}'>Rivalry declared with {label}.</b> "
                f"The heat is at 70, those games turn hostile, and it never "
                f"fades until renounced. The league heard about it.")
        except ValueError as e:
            self._declared_body.setText(f"<b style='color:{TOKENS['danger']}'>{e}</b>")
        except Exception as e:
            self._declared_body.setText(
                f"<b style='color:{TOKENS['danger']}'>Could not declare: {e}</b>")
        QTimer.singleShot(1500, self._load_rivalries)

    def _renounce_rivalry(self, kind, target):
        _gm, team, league = self._resolve()
        if team is None or league is None or _rs is None:
            return
        # MP routing first (mainline parity with
        # morale_window.RivalryDialog._renounce): on a multiplayer client
        # the renouncement goes to the host -- no local mutation, the next
        # STATE_SYNC refreshes the screen.
        if self._mp_send("renounce_rivalry",
                         {"target_team": target, "target_kind": kind}):
            return
        target_team = None
        for t in list(getattr(league, "teams", []) or []):
            try:
                if str(getattr(t, "team_name", "")) == str(target):
                    target_team = t
                    break
            except Exception:
                continue
        if target_team is None:
            return
        try:
            ok = _rs.renounce_rivalry_for_gm(
                league, team, target_team, target_kind=kind)
            self._declared_body.setText(
                f"Rivalry with {target} renounced. The bad blood cools."
                if ok else f"No live declared rivalry with {target} to renounce.")
        except Exception as e:
            self._declared_body.setText(
                f"<b style='color:{TOKENS['danger']}'>Could not renounce: {e}</b>")
        QTimer.singleShot(1500, self._load_rivalries)

    # ------------------------------------------------------------------
    # Coach tab (carousel, hot seat, two-step fire)
    # ------------------------------------------------------------------
    def _make_coach_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setSpacing(12)

        row = QHBoxLayout()

        cur_frame = QFrame()
        cur_frame.setObjectName("tile")
        cur_layout = QVBoxLayout(cur_frame)
        ct = QLabel("Behind the bench")
        ct.setObjectName("section-subheader")
        cur_layout.addWidget(ct)
        self._carousel_current = QLabel("")
        self._carousel_current.setWordWrap(True)
        cur_layout.addWidget(self._carousel_current)
        self._hotseat_body = QLabel("")
        self._hotseat_body.setWordWrap(True)
        cur_layout.addWidget(self._hotseat_body)
        self._fire_btn = QPushButton("Fire Coach")
        self._fire_btn.setObjectName("danger-btn")
        self._fire_btn.setCursor(Qt.PointingHandCursor)
        self._fire_btn.clicked.connect(self._on_fire_clicked)
        self._fire_armed = False
        self._fire_timer = None
        cur_layout.addWidget(self._fire_btn)
        cur_layout.addStretch()
        row.addWidget(cur_frame, 1)

        list_frame = QFrame()
        list_frame.setObjectName("tile")
        list_layout = QVBoxLayout(list_frame)
        lt = QLabel("The carousel")
        lt.setObjectName("section-subheader")
        list_layout.addWidget(lt)
        lsub = QLabel(
            "Fired coaches carry their hot-seat reputation, tactical identity, "
            "player bonds and grudges into their next chair. Coordinators who "
            "earned interviews sit below.")
        style_text(lsub, "muted", 12)
        lsub.setWordWrap(True)
        list_layout.addWidget(lsub)
        self._carousel_list = QVBoxLayout()
        self._carousel_list.setSpacing(10)
        list_wrap = QWidget()
        list_wrap.setLayout(self._carousel_list)
        list_layout.addWidget(list_wrap)
        list_layout.addStretch()
        row.addWidget(list_frame, 1)

        layout.addLayout(row, 2)
        self._coach_summary = self._summary_panel(
            layout, "Bench context")
        scroll.setWidget(inner)
        return scroll

    def _load_coach(self):
        _gm, team, league = self._resolve()
        if team is None:
            return
        staff = list(getattr(team, "staff", None) or [])
        staff_lines = []
        for member in staff[:8]:
            staff_lines.append(
                f"{safe_call(lambda m=member: getattr(m, 'full_name', '?'), '?')}"
                f" — {_role_str(member) or 'staff'}")
        self._coach_summary.setText(
            self._room_summary_text(team)
            + ("<br><br><b>Staff:</b> " + " · ".join(staff_lines)
               if staff_lines else
               "<br><br>No staff on file beyond the bench — "
               "hire from the Staff screen.")
            + "<br><br>Firing is two-step on purpose: the room, "
              "the carousel and his next chair all remember how "
              "it happened.")
        if _dr is None:
            return
        try:
            coach = _dr._room_head_coach(team)
        except Exception:
            coach = None
        if coach is not None:
            try:
                style = _rs.coach_style(coach) if _rs else {}
            except Exception:
                style = {}
            try:
                axis = _dr.coach_demanding_axis(coach)
                ax = ("Demanding" if axis >= 0.7 else "Players' coach"
                      if axis <= 0.3 else "Balanced")
            except Exception:
                ax = ""
            name = safe_call(lambda: getattr(coach, "name", getattr(
                coach, "full_name", "Coach")), "Coach")
            gm_trust = safe_call(lambda: int(getattr(coach, "gm_trust", 70) or 70), 70)
            shelf = safe_call(lambda: int(getattr(coach, "shelf_weeks", 0) or 0), 0)
            self._carousel_current.setText(
                f"<b style='font-size:15px'>{name}</b><br>"
                f"{safe_call(lambda: style.get('label', ''), '')}"
                f"{f' ({ax})' if ax else ''}<br>"
                f"<span style='color:{TOKENS['muted']}'>GM trust: {gm_trust}/100"
                f"{f' · message age {shelf} wks' if shelf else ''}</span>")
        else:
            self._carousel_current.setText(
                "No head coach. The carousel is your friend — pick below.")

        # Hot seat: read-only. Never run coach_hot_seat_check() from a
        # read path -- it can apply trust drift (a write).
        try:
            hot = _dr.ensure_dressing_room_fields(team).get("coach_hot_seat")
        except Exception:
            hot = None
        if hot:
            html = (f"\U0001F525 <b>Hot seat:</b> trust {hot.get('trust', '?')}/100 "
                    f"vs board expectation "
                    f"\"{hot.get('expectation', '')}\" "
                    f"(pace {hot.get('pace', '')}, expected "
                    f"{hot.get('expected', '')}).")
            if hot.get("reprieve_p") is not None:
                try:
                    html += (f" Reprieve odds if he pleads his case: "
                             f"{round(hot['reprieve_p'] * 100)}%.")
                except Exception:
                    _logger.debug("suppressed exception", exc_info=True)
            if hot.get("pitch"):
                html += (f"<br><span style='color:{TOKENS['muted']}'>His pitch: "
                         f"\"{hot.get('pitch')}\"</span>")
            self._hotseat_body.setText(html)
        else:
            self._hotseat_body.setText("")

        clear_layout(self._carousel_list)
        candidates = []
        try:
            candidates = _dr.coaching_candidates(team)
        except Exception:
            candidates = []
        arch_icon = {"retread": "\u267B\uFE0F", "specialist": "\U0001F4CB",
                     "fresh blood": "\U0001F331"}
        if candidates:
            for i, c in enumerate(candidates):
                card = QFrame()
                card.setObjectName("tile")
                card_layout = QVBoxLayout(card)
                style_suffix = (f" · style: {c.get('style')}"
                                if c.get('style') else "")
                src = (" · in-house" if c.get('source') == 'promotion'
                       else " · carousel")
                head = QLabel(
                    f"{arch_icon.get(c.get('archetype'), '•')} "
                    f"<b>{c.get('name', '?')}</b> "
                    f"<span style='color:{TOKENS['muted']}'>{c.get('archetype', '')}"
                    f"{src}{style_suffix}</span>")
                head.setWordWrap(True)
                card_layout.addWidget(head)
                if c.get("note"):
                    note_lbl = QLabel(c.get("note"))
                    style_text(note_lbl, "muted", 11)
                    note_lbl.setWordWrap(True)
                    card_layout.addWidget(note_lbl)
                hire = QPushButton("Hire")
                hire.setCursor(Qt.PointingHandCursor)
                hire.clicked.connect(
                    lambda _c, idx=i: self._hire_candidate(idx))
                card_layout.addWidget(hire)
                self._carousel_list.addWidget(card)
        else:
            empty = QLabel(
                "No candidates on the carousel right now. Why: "
                "nobody has been fired and no coordinator has "
                "earned an interview yet. Next step: candidates "
                "appear as coaches lose jobs around the league.")
            style_text(empty, "muted")
            self._carousel_list.addWidget(empty)

    def _host_decides(self, label):
        """On a multiplayer client these run on the host's league: a local
        change would vanish on the next sync. True when that is so."""
        from mp_routes import is_mp_client
        if not is_mp_client(self.game):
            return False
        label.setText("The host's game runs this in a multiplayer league. "
                      "Ask the host to make the change for your club.")
        return True

    def _disarm_fire(self):
        self._fire_armed = False
        if self._fire_timer is not None:
            try:
                self._fire_timer.stop()
            except Exception:
                _logger.debug("suppressed exception", exc_info=True)
            self._fire_timer = None
        self._fire_btn.setText("Fire Coach")

    def _on_fire_clicked(self):
        if self._host_decides(self._carousel_current):
            return
        if not self._fire_armed:
            # First click arms the two-step confirm; auto-disarms after 4s.
            self._fire_armed = True
            self._fire_btn.setText("Confirm: fire the coach?")
            if self._fire_timer is not None:
                try:
                    self._fire_timer.stop()
                except Exception:
                    _logger.debug("suppressed exception", exc_info=True)
            self._fire_timer = QTimer(self)
            self._fire_timer.setSingleShot(True)
            self._fire_timer.timeout.connect(self._disarm_fire)
            self._fire_timer.start(4000)
            return
        self._disarm_fire()
        _gm, team, league = self._resolve()
        if team is None or _dr is None:
            return
        try:
            entry = _dr.fire_coach(
                team, reason="fired", date_str=self._date_str(),
                league=league)
        except Exception as e:
            self._carousel_current.setText(
                f"<b style='color:{TOKENS['danger']}'>Could not fire coach: {e}</b>")
            return
        if entry is None:
            self._carousel_current.setText(
                f"<b style='color:{TOKENS['danger']}'>No head coach to fire.</b>")
        else:
            self._carousel_current.setText(
                f"<b>{entry.get('name', 'The coach')} is out.</b> "
                f"The room absorbs the shock.")
        QTimer.singleShot(1200, self.refresh)

    def _hire_candidate(self, idx):
        if self._host_decides(self._carousel_current):
            return
        _gm, team, league = self._resolve()
        if team is None or _dr is None:
            return
        try:
            # Re-fetch on hire so the pick always matches the advertised list.
            cands = _dr.coaching_candidates(team)
            cand = cands[idx] if 0 <= idx < len(cands) else None
        except Exception:
            cand = None
        if cand is None:
            return
        try:
            lines = _dr.hire_coach(
                team, cand, date_str=self._date_str(),
                league=league)
        except Exception as e:
            self._carousel_current.setText(
                f"<b style='color:{TOKENS['danger']}'>Hire failed: {e}</b>")
            return
        text = " ".join(lines) if lines else f"{cand.get('name', '')} hired."
        self._carousel_current.setText(
            f"<b style='color:{TOKENS['good']}'>{text}</b>")
        QTimer.singleShot(1500, self.refresh)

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
            self._load_cascades()
        elif index == 4:
            self._load_talk()
        elif index == 5:
            self._load_rivalries()
        elif index == 6:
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
