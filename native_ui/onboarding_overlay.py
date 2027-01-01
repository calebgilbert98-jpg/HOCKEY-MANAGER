"""First-career welcome overlay (polish lane 8).

The Getting Started checklist (screens/onboarding.py) existed but a
brand-new GM was never *shown* it: nothing greeted the first career,
so the first hub landing was a wall of tiles plus blocker rows.

This module adds a one-time, dismissible welcome card over the hub:

- Shown only on the hub, only with a live career, only before the
  club has played a game -- and only once per install. The approved
  main menu is never covered, and the hub paints first (the caller
  defers one event-loop turn), so neither approved first frame
  regresses.
- Seen-state lives in QSettings (per-user, same store as window
  geometry and the checklist ticks). It is NEVER written into the
  game/save object, so it cannot ride a save or an async-MP
  STATE_SYNC to another human's machine (MP-safe), and it is
  suppressed outright in an async-MP league, where a modal-ish card
  over a shared-turn hub is the wrong greeting.
- Veterans never see it: a club with games played, a previously
  dismissed guide, or any ticked checklist task all count as
  "already knows the ropes". "Remind me later" / Esc defers for the
  session only; "Got it" (or opening the guide) persists seen.
- Non-modal: it is a plain child widget of the screen stack, not a
  QDialog, so it cannot trap the sim worker, stack under a blocker
  dialog, or block Continue once dismissed/deferred.
"""
from PySide6.QtCore import Qt, QSettings, QEvent, Signal
from PySide6.QtWidgets import (
    QWidget, QFrame, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
)

# Bump only if the card's content changes enough to re-greet people
# who saw an older version. Seen-state stores the version seen.
OVERLAY_VERSION = 1
_SEEN_KEY = "onboarding/overlay_seen_version"

_STEPS = [
    ("1", "Meet the room",
     "Roster shows every contract and age; Lines dresses four "
     "forward lines, three pairs and your starter."),
    ("2", "Clear the blockers",
     "Captains and the season meeting gate opening night. The hub's "
     "FIRST TASKS card names each one and takes you straight to it."),
    ("3", "Check your inbox",
     "Board expectations and league mail land there. Red items "
     "usually need a decision from you."),
    ("4", "Drop the puck",
     "Continue advances one day. If it is ever blocked, it says "
     "exactly why -- it is never a dead end."),
]


def _settings(settings=None):
    return settings if settings is not None else QSettings(
        "PuckDynasty", "PuckDynasty")


def _as_bool(value):
    # QSettings backends differ: IniFormat round-trips bools as the
    # strings "true"/"false", and bool("false") is True. Parse, don't
    # truthiness-test (same trap screens/onboarding.py had).
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes")
    return bool(value)


def overlay_state(settings=None):
    """Persisted seen-state. Read-only; creates nothing."""
    s = _settings(settings)
    try:
        seen_version = int(s.value(_SEEN_KEY, 0) or 0)
    except (TypeError, ValueError):
        seen_version = 0
    done = s.value("onboarding/done", []) or []
    if isinstance(done, str):
        done = [done]
    return {
        "seen_version": seen_version,
        "guide_dismissed": _as_bool(
            s.value("onboarding/dismissed", False)),
        "tasks_done": list(done),
    }


def mark_overlay_seen(settings=None):
    s = _settings(settings)
    s.setValue(_SEEN_KEY, OVERLAY_VERSION)
    s.sync()


def reset_overlay_seen(settings=None):
    """Forget seen-state (Getting Started > Replay welcome)."""
    s = _settings(settings)
    s.remove(_SEEN_KEY)
    s.sync()


def _gm_of(game):
    return getattr(game, "game_manager", None) or game


def user_team_of(game):
    gm = _gm_of(game)
    return getattr(gm, "user_team", None) or getattr(
        game, "user_team", None)


def games_played(team):
    if team is None:
        return 0
    return sum(int(getattr(team, k, 0) or 0)
               for k in ("wins", "losses", "ot_losses"))


def is_mp_game(game):
    """True when this career is an async-multiplayer league.

    Read-only by design: never creates a session or state dict
    (get_or_create_session / ensure_state would mutate a shared
    league just to decide whether to show a greeting).
    """
    gm = _gm_of(game)
    for obj in (gm, game):
        if obj is None:
            continue
        if getattr(obj, "_async_mp_session", None) is not None:
            return True
        if _as_bool(getattr(obj, "multiplayer", False)):
            return True
        # A live LAN game, as host or as a joined client.
        if (getattr(obj, "mp_host", None) is not None
                or getattr(obj, "mp_client", None) is not None):
            return True
    league = getattr(gm, "league", None) or getattr(game, "league", None)
    state = getattr(league, "revolutionary_state", None)
    if isinstance(state, dict):
        mp = state.get("async_mp")
        if isinstance(mp, dict) and mp:
            return True
    return False


def should_show_overlay(game, settings=None, session_deferred=False):
    """(show, reason). Reason is for tests/logs, never shown to user."""
    if session_deferred:
        return False, "deferred-this-session"
    team = user_team_of(game)
    if team is None:
        return False, "no-career"
    if is_mp_game(game):
        return False, "multiplayer"
    if games_played(team) > 0:
        return False, "veteran-career"
    state = overlay_state(settings)
    if state["seen_version"] >= OVERLAY_VERSION:
        return False, "already-seen"
    if state["guide_dismissed"]:
        return False, "guide-dismissed"
    if state["tasks_done"]:
        return False, "guide-already-used"
    return True, "first-career"


class OnboardingOverlay(QWidget):
    """Navy welcome card dimming the hub behind it. Non-modal."""

    dismissed = Signal()       # "Got it" -- persist seen
    deferred = Signal()        # "Remind me later" / Esc -- session only
    open_guide = Signal()      # "Show me around" -- persist + guide

    def __init__(self, parent=None, team_name=""):
        super().__init__(parent)
        self.setObjectName("onboarding-overlay")
        self.setFocusPolicy(Qt.StrongFocus)
        self.setStyleSheet(
            "#onboarding-overlay { background: rgba(5, 9, 18, 185); }"
            "#onboarding-card { background: #0d1b33;"
            " border: 1px solid #1d3f7d; border-radius: 12px; }"
            "#onboarding-eyebrow { color: #e8b34b; font-size: 12px;"
            " font-weight: 700; letter-spacing: 2px;"
            " background: transparent; }"
            "#onboarding-title { color: #ffffff; font-size: 26px;"
            " font-weight: 800; background: transparent; }"
            "#onboarding-sub { color: #b9c4d6; font-size: 14px;"
            " background: transparent; }"
            "#onboarding-step-num { color: #0d1b33; background: #e8b34b;"
            " border-radius: 11px; font-weight: 800; font-size: 13px; }"
            "#onboarding-step-title { color: #ffffff; font-size: 15px;"
            " font-weight: 700; background: transparent; }"
            "#onboarding-step-body { color: #b9c4d6; font-size: 13px;"
            " background: transparent; }"
            "#onboarding-later { background: transparent;"
            " color: #8d9bb3; border: 1px solid #1d3f7d;"
            " border-radius: 6px; padding: 8px 14px; }"
            "#onboarding-later:hover { color: #ffffff;"
            " border-color: #3d7bff; }"
            "#onboarding-guide { background: #1d3f7d; color: #ffffff;"
            " border: 1px solid #3d7bff; border-radius: 6px;"
            " padding: 8px 14px; font-weight: 700; }"
            "#onboarding-guide:hover { background: #274f9e; }"
            "#onboarding-gotit { background: #e8b34b; color: #0d1b33;"
            " border: none; border-radius: 6px; padding: 8px 18px;"
            " font-weight: 800; }"
            "#onboarding-gotit:hover { background: #f2c464; }")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.addStretch(1)
        card_row = QHBoxLayout()
        card_row.addStretch(1)
        card = QFrame()
        card.setObjectName("onboarding-card")
        card.setMaximumWidth(640)
        card.setMinimumWidth(420)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(12)
        eyebrow = QLabel("Welcome to the front office")
        eyebrow.setObjectName("onboarding-eyebrow")
        lay.addWidget(eyebrow)
        self.title = QLabel("Your first shift starts now")
        self.title.setObjectName("onboarding-title")
        self.title.setWordWrap(True)
        lay.addWidget(self.title)
        self.sub = QLabel()
        self.sub.setObjectName("onboarding-sub")
        self.sub.setWordWrap(True)
        lay.addWidget(self.sub)
        self.set_team_name(team_name)
        for num, step_title, body in _STEPS:
            row = QHBoxLayout()
            row.setSpacing(12)
            badge = QLabel(num)
            badge.setObjectName("onboarding-step-num")
            badge.setAlignment(Qt.AlignCenter)
            badge.setFixedSize(22, 22)
            row.addWidget(badge, 0, Qt.AlignTop)
            col = QVBoxLayout()
            col.setSpacing(2)
            t = QLabel(step_title)
            t.setObjectName("onboarding-step-title")
            col.addWidget(t)
            b = QLabel(body)
            b.setObjectName("onboarding-step-body")
            b.setWordWrap(True)
            col.addWidget(b)
            row.addLayout(col, 1)
            lay.addLayout(row)
        btns = QHBoxLayout()
        btns.setSpacing(10)
        self.later_btn = QPushButton("Remind me later")
        self.later_btn.setObjectName("onboarding-later")
        self.later_btn.setToolTip(
            "Hide this for now. It will greet you once more next "
            "launch, or find the guide any time under "
            "Game > Getting Started.")
        self.later_btn.clicked.connect(self.deferred.emit)
        btns.addWidget(self.later_btn)
        btns.addStretch(1)
        self.guide_btn = QPushButton("Show me around")
        self.guide_btn.setObjectName("onboarding-guide")
        self.guide_btn.setToolTip(
            "Open the Getting Started checklist, in order.")
        self.guide_btn.clicked.connect(self.open_guide.emit)
        btns.addWidget(self.guide_btn)
        self.gotit_btn = QPushButton("Got it — to the hub")
        self.gotit_btn.setObjectName("onboarding-gotit")
        self.gotit_btn.setToolTip(
            "Dismiss for good. The guide stays under "
            "Game > Getting Started.")
        self.gotit_btn.setDefault(True)
        self.gotit_btn.clicked.connect(self.dismissed.emit)
        btns.addWidget(self.gotit_btn)
        lay.addLayout(btns)
        card_row.addWidget(card, 2)
        card_row.addStretch(1)
        outer.addLayout(card_row)
        outer.addStretch(1)
        if parent is not None:
            parent.installEventFilter(self)
            self.setGeometry(parent.rect())

    def set_team_name(self, team_name):
        name = str(team_name or "").strip()
        self.sub.setText(
            f"The {name} are yours. Four things stand between you "
            "and opening night — the hub behind this card tracks "
            "every one of them." if name else
            "Your club is yours. Four things stand between you and "
            "opening night — the hub behind this card tracks every "
            "one of them.")

    def eventFilter(self, obj, event):
        if obj is self.parent() and event.type() == QEvent.Resize:
            self.setGeometry(obj.rect())
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.deferred.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self.parent() is not None:
            self.setGeometry(self.parent().rect())
        self.raise_()
        self.gotit_btn.setFocus()
