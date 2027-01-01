"""Onboarding: guided first-30-minutes checklist + blocker explainer.

Audit finding (lane B): blind first-30 FAIL — no welcome/first tasks,
empty lines, disabled buttons with no reason. Beta6 added a hub
first-tasks card; this is the full guided surface behind it:

- Tasks derived from real career state (career started, lines dressed,
  games played) plus manual check-offs, each with a plain-English
  "why" and a Go button that lands on the right screen.
- "Why can't I advance?" — the live get_continue_state() blockers in
  plain language, with the same resolution dialog the hub uses.
- Dismissible and persisted (QSettings, same store as window geometry):
  ticking a task or hiding the guide survives restarts.
"""
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QCheckBox,
    QProgressBar, QFrame, QScrollArea,
)
from PySide6.QtCore import Qt, QSettings

from .base import BaseScreen, clear_layout
from .depth_common import gm_of, user_team_of
from native_ui.theme import style_text


def _settings():
    return QSettings("PuckDynasty", "PuckDynasty")


def _done_key(game):
    """Ticks belong to the career they were made in."""
    from trade_market import league_shortlist_key
    league = getattr(gm_of(game), "league", None) if game else None
    return "onboarding/done" if league is None else \
        f"onboarding/done-{league_shortlist_key(league)}"


def onboarding_state(game=None):
    s = _settings()
    done = s.value(_done_key(game), []) or []
    if isinstance(done, str):
        done = [done]
    # IniFormat round-trips bools as "true"/"false" strings and
    # bool("false") is True -- parse via the overlay's helper so a
    # shown-again guide does not read as dismissed forever.
    from native_ui.onboarding_overlay import _as_bool
    return {"done": list(done),
            "dismissed": _as_bool(s.value("onboarding/dismissed", False))}


def set_task_done(task_id, done, game=None):
    state = onboarding_state(game)
    ids = set(state["done"])
    ids.add(task_id) if done else ids.discard(task_id)
    _settings().setValue(_done_key(game), sorted(ids))
    _settings().sync()


def set_dismissed(dismissed):
    _settings().setValue("onboarding/dismissed", bool(dismissed))
    _settings().sync()


# id, title, why, screen, auto-done key
_TASKS = [
    ("career", "Start your career",
     "Pick your club in the Setup Wizard. Everything else unlocks "
     "once a career exists.", "setup", "has_team"),
    ("roster", "Meet your roster",
     "Sort by overall, check ages and contracts. Double-click a name "
     "for the full profile; right-click for actions.", "roster", None),
    ("lines", "Check your lines",
     "Lines are auto-dressed at career start, but they're your call: "
     "four forward lines, three pairs, a starting goalie. Empty slots "
     "mean the coach improvises. Tick this once you've looked "
     "them over.", "lines", None),
    ("captains", "Name your captains",
     "The league requires a captain and two alternates before opening "
     "night — this is the most common early blocker.", "captains",
     "captains_done"),
    ("meeting", "Hold the season meeting",
     "Set expectations with the room before the season. Skipping it "
     "blocks Continue until it's done.", "season_meeting",
     "meeting_done"),
    ("inbox", "Read your inbox",
     "Board expectations, scout reports and league mail land here. "
     "Red items usually need a decision.", "inbox", None),
    ("save", "Save your career",
     "Save early, save often — before big trades and deadline day "
     "especially.", "save", None),
    ("advance", "Advance your first day",
     "Continue on the hub sims one day. If it's blocked, the panel "
     "below says exactly why and how to clear it.", "hub", "played"),
    ("almanac", "Browse the Almanac",
     "Franchise records, past champions and career pages — the "
     "league's permanent record, seeded with real NHL history.",
     "almanac", None),
]

_TIPS = [
    "Blocked Continue? It is never a dead end: the blocker dialog "
    "names the task and offers Auto-pick / Open for each one.",
    "Right-click any player name anywhere for trade, waive, extend "
    "and profile actions. Double-click opens the profile.",
    "Greyed-out menu items explain themselves on hover — usually "
    "'start a career first' or a phase gate (draft, deadline).",
    "The '?' button (top bar) lists keyboard shortcuts; Space "
    "advances the day when nothing blocks it.",
    "Your AHL affiliate is a real roster: call-ups, send-downs and "
    "prospect development live under Club > AHL Affiliate.",
]


_SCREEN_NAMES = {"setup": "Setup Wizard", "roster": "Roster",
                 "lines": "Lines", "captains": "Captains",
                 "season_meeting": "Season Meeting", "inbox": "Inbox",
                 "save": "Save", "hub": "Hub", "almanac": "Almanac"}

# task id -> continue-blocker id that proves it is still undone
_BLOCKER_FOR = {"captains": "captaincy_choice",
                "meeting": "season_meeting"}


class OnboardingScreen(BaseScreen):
    title = "Getting Started"

    def _build_body(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setAlignment(Qt.AlignTop)
        self.intro = QLabel(
            "Your first 30 minutes, in order. Tasks tick themselves "
            "off when the game can see they're done; tick the rest "
            "yourself. Hide the guide any time — it stays under "
            "Game > Getting Started.")
        self.intro.setWordWrap(True)
        lay.addWidget(self.intro)
        prow = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setToolTip("First-tasks completion.")
        # The count beside the bar: on it, white words met a white fill.
        from .spice import style_gauge
        from native_ui.theme import TOKENS
        style_gauge(self.progress, TOKENS["accent"])
        self._count = QLabel("")
        style_text(self._count, "muted", 12)
        prow.addWidget(self._count)
        prow.addWidget(self.progress, 1)
        self.dismiss_btn = QPushButton("Hide guide")
        self.dismiss_btn.setToolTip(
            "Dismiss the guide. Your ticks are kept; reopen it from "
            "Game > Getting Started.")
        self.dismiss_btn.clicked.connect(self._toggle_dismissed)
        prow.addWidget(self.dismiss_btn)
        self.replay_btn = QPushButton("Replay welcome")
        self.replay_btn.setToolTip(
            "See the first-career welcome card again, over the hub. "
            "Dismissing it there re-marks it seen.")
        self.replay_btn.clicked.connect(self._replay_welcome)
        prow.addWidget(self.replay_btn)
        lay.addLayout(prow)
        self.tasks_host = QVBoxLayout()
        lay.addLayout(self.tasks_host)
        head = QLabel("Why can't I advance?")
        head.setObjectName("section-header")
        lay.addWidget(head)
        self.blockers_host = QVBoxLayout()
        lay.addLayout(self.blockers_host)
        head2 = QLabel("Good to know")
        head2.setObjectName("section-header")
        lay.addWidget(head2)
        for tip in _TIPS:
            lab = QLabel("•  " + tip)
            lab.setWordWrap(True)
            lay.addWidget(lab)
        scroll.setWidget(inner)
        self._layout.addWidget(scroll, 1)
        self.refresh()

    def _blockers(self):
        """(label, [blocker dicts]) -- read once per refresh."""
        try:
            label, blockers = gm_of(self.game).get_continue_state()
            return label, [b for b in blockers if isinstance(b, dict)]
        except Exception:
            return "", []

    def _auto_done(self, blockers):
        team = user_team_of(self.game)
        gp = 0
        if team is not None:
            gp = ((getattr(team, "wins", 0) or 0)
                  + (getattr(team, "losses", 0) or 0)
                  + (getattr(team, "ot_losses", 0) or 0))
        ids = {b.get("id") for b in blockers}
        # Captains and the meeting tick themselves from what the club
        # has: no blocker can also mean it isn't asked for yet.
        from coach_checkins import _mandate
        captain = any(getattr(p, "captaincy", None) == "C"
                      for p in getattr(team, "roster", None) or [])
        return {"has_team": team is not None,
                "captains_done": captain
                and "captaincy_choice" not in ids,
                "meeting_done": bool(team and _mandate(team))
                and "season_meeting" not in ids,
                "played": gp > 0}

    def _replay_welcome(self):
        # Explicit replay ignores seen/veteran gates but stays
        # hub-only (main window routes there first, card after).
        show = getattr(self.main_window, "show_onboarding_overlay", None)
        if callable(show):
            show(force=True)

    def _toggle_dismissed(self):
        set_dismissed(not onboarding_state()["dismissed"])
        self.refresh()

    def refresh(self):
        state = onboarding_state(self.game)
        self.dismiss_btn.setText(
            "Show guide again" if state["dismissed"] else "Hide guide")
        label, blockers = self._blockers()
        self._blocker_cache = (label, blockers)
        auto = self._auto_done(blockers)
        has_team = auto["has_team"]
        blocker_ids = {b.get("id") for b in blockers}
        clear_layout(self.tasks_host)
        done_count = 0
        next_marked = False
        for task_id, title, why, screen, auto_key in _TASKS:
            is_auto = bool(auto_key and auto.get(auto_key))
            is_done = is_auto or task_id in state["done"]
            done_count += 1 if is_done else 0
            is_next = not is_done and not next_marked
            next_marked = next_marked or is_next
            blocking = _BLOCKER_FOR.get(task_id) in blocker_ids
            row = QFrame()
            row.setObjectName("tile")
            rl = QHBoxLayout(row)
            box = QCheckBox(("▶ Next: " if is_next else "") + title)
            style_text(box, None, None, None, extra="background: transparent;")
            box.setChecked(is_done)
            # Pre-career, only the career task is actionable: ticking
            # later tasks before a club exists would carry false
            # progress into the career.
            box.setEnabled(not is_auto
                           and (has_team or task_id == "career"))
            box.setToolTip(
                "Done — the game can see this is complete."
                if is_auto else
                "Start a career first — this unlocks with your club."
                if not has_team and task_id != "career" else
                "Tick when you've done this. Saved between sessions.")
            box.toggled.connect(
                lambda checked, tid=task_id: (
                    set_task_done(tid, checked, self.game), self.refresh()))
            rl.addWidget(box)
            why_lab = QLabel(
                why + ("  ● Blocking Continue right now — clear this "
                       "to advance." if blocking else ""))
            why_lab.setWordWrap(True)
            style_text(why_lab, None, None, None, extra="background: transparent;")
            why_lab.setToolTip(why)
            rl.addWidget(why_lab, 1)
            go = QPushButton("Go")
            go.setObjectName("primary-btn")
            if task_id == "career" and has_team:
                # Setup with a live career reads as "start over";
                # do not send a new GM there by accident.
                go.setText("Started ✓")
                go.setEnabled(False)
                go.setToolTip(
                    "Your career is already started — no need to "
                    "go back to the Setup Wizard.")
            elif not has_team and task_id != "career":
                go.setEnabled(False)
                go.setToolTip("Start a career first (Setup Wizard).")
            else:
                go.setToolTip(
                    f"Open {_SCREEN_NAMES.get(screen, screen)}.")
                go.clicked.connect(
                    lambda _c=False, s=screen:
                    self.main_window.show_screen(s))
            rl.addWidget(go)
            if state["dismissed"] and is_done:
                row.hide()
            self.tasks_host.addWidget(row)
        self.progress.setMaximum(len(_TASKS))
        self.progress.setValue(done_count)
        self._count.setText(
            f"{done_count} of {len(_TASKS)} first tasks done")
        self.intro.setText(
            "Guide hidden — finished tasks are tucked away. "
            "“Show guide again” brings everything back."
            if state["dismissed"] else
            "Your first 30 minutes, in order. Tasks tick themselves "
            "off when the game can see they're done; tick the rest "
            "yourself. Hide the guide any time — it stays under "
            "Game > Getting Started.")
        self._refresh_blockers()

    def _refresh_blockers(self):
        clear_layout(self.blockers_host)
        label, blockers = getattr(self, "_blocker_cache", ("", []))
        if not blockers:
            lab = QLabel(
                f"Nothing is blocking you — Continue (“{label}”) will "
                "advance the day." if user_team_of(self.game) else
                "Start a career first (Setup Wizard); blockers, if "
                "any, will be explained here.")
            lab.setWordWrap(True)
            self.blockers_host.addWidget(lab)
            return
        for b in blockers:
            if not isinstance(b, dict):
                continue
            row = QFrame()
            row.setObjectName("tile")
            rl = QHBoxLayout(row)
            text = QLabel(
                f"<b>{b.get('title', 'Blocked')}</b><br>"
                f"{b.get('detail', '')}")
            text.setWordWrap(True)
            rl.addWidget(text, 1)
            # Blocker dicts carry action=(label, fn), not
            # action_label -- every button used to read "Resolve…"
            # even though each blocker has its own named action.
            action = b.get("action")
            btn_label = (b.get("action_label")
                         or (action[0] if isinstance(action, (tuple, list))
                             and action else None)
                         or "Resolve…")
            btn = QPushButton(btn_label)
            btn.setObjectName("primary-btn")
            btn.setToolTip(
                "Opens the same resolution dialog as the hub, with "
                "Auto-pick / Open choices for every blocker.")
            btn.clicked.connect(
                lambda _c=False, bl=blockers:
                self.main_window.show_blockers(bl))
            rl.addWidget(btn)
            self.blockers_host.addWidget(row)
