"""Coach check-in: a sit-down with the head coach after each quarter.

What each answer does to his trust comes from coach_checkins; the words are
here. Every line is something he says, so it reads as a conversation.
"""
import html
import logging
import random as _random

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QHeaderView, QLabel, QPushButton, QVBoxLayout,
    QWidget,
)

from native_ui.safe import safe_call
from native_ui.skin import QColor
from native_ui.theme import TOKENS, style_text
from native_ui.widgets.conversation import ChatLog, PersonHead, reply_button
from .base import (
    BaseScreen, SortItem, clear_layout, decorate_player_row,
    head_like_column, make_table,
)

_log = logging.getLogger(__name__)


def _ckm():
    try:
        import coach_checkins as _m
        return _m
    except Exception:
        return None


_COACH_LINES = {
    "ahead_credit": [
        "The players bought in early. That's the whole story. I'll tell them you noticed.",
        "Thanks. I'd give the room the credit, but I'll take a good run any year."],
    "ahead_honest": [
        "Good pace. I'm already worried about the next ten games, if I'm honest.",
        "We're ahead of it. Nobody's handing out trophies yet, so we keep going."],
    "ahead_demand": [
        "We're winning and you want answers? Check the standings.",
        "I'd have thought the record spoke for itself."],
    "track_credit": [
        "Right where we said we'd be. Nobody's panicking in there.",
        "It isn't always pretty, but it's going the right way."],
    "track_honest": [
        "We're on pace, but the margins are thin. Two bad weeks and this is a different talk.",
        "About where I had us. There's another gear. We haven't found it every night."],
    "track_demand": [
        "We're on pace and I'm getting grilled?",
        "We're doing what you asked for. I'm not sure what else you want to hear."],
    "behind_credit": [
        "I appreciate the patience. We'll get there.",
        "That helps. I've got a couple of fixes in already. Give them two weeks."],
    "behind_honest": [
        "No argument. I can name you the nights that cost us.",
        "We're behind, and that's on me. Here's how we close it."],
    "behind_demand": [
        "Fair. We'll answer it on the ice.",
        "I hear you. I don't love it, but I hear you."],
    "behind_deflect": [
        "The system works. I need people who can finish.",
        "Look at who I've got out there. It isn't the plan that's short."],
    "far_credit": [
        "I don't deserve that right now, but thank you. It's slipping on us.",
        "You're being kind. We both know how far off this is."],
    "far_honest": [
        "It's ugly. I'm not going to pretend it isn't.",
        "This isn't what either of us signed up for."],
    "far_demand": [
        "You're right to ask.",
        "I know what seat I'm sitting in. I know it's warm."],
    "far_demand_bristle": [
        "You want answers? I've got a system and a room. What I need is time.",
        "I've never had to explain myself like this, and I don't enjoy it."],
    "room_support": [
        "That means something, coming from you. I'll take it into the room tomorrow.",
        "Thanks. Some of them needed to hear you're still behind us."],
    "room_direct": [
        "The standard doesn't move. I'll handle it.",
        "Good. I'd rather you say it straight. Leave it with me."],
    "room_demand": [
        "Understood.",
        "I'll do what I can. You don't fix a room by ordering it fixed."],
    "room_defiant": [
        "This is my room. Nobody tells me how to run it.",
        "With respect, you stay upstairs and let me deal with my players."],
    "room_praise": [
        "They've earned that. I'll pass it on.",
        "It's the older guys. They took the kids in from day one."],
    "room_skip": [
        "Suits me. Nothing to fix in there.",
        "Good room. Next."],
    "rookies_honored": [
        "They're earning every shift. This is how you build something.",
        "I like these kids. They listen, and then they go out and do it."],
    "rookies_noted": [
        "The plan's working. I'll keep them going.",
        "Noted. Their ice time says it better than I can."],
    "rookies_accept": [
        "They aren't ready for more. Rush them and it costs us two years.",
        "I want them playing too. I'd rather they played when they can win the shift."],
    "rookies_press": [
        "I play who earns it.",
        "I'll think about it. I won't promise you."],
    "tactics_stay": [
        "Good. Changing it now would be for the sake of changing it.",
        "It works, and they believe in it. Let's leave it alone."],
    "tactics_fine": [
        "Nothing to fix, so nothing much to say.",
        "I like it when this part is short."],
    "tactics_tweak": [
        "I've got two or three small changes in mind. We'll sharpen the details.",
        "The breakout, mostly. We start on it tomorrow."],
    "tactics_overhaul": [
        "Tear it up in the middle of a season and you lose the room.",
        "You hired me for a system. Let me coach it."],
}

# GM framing options per beat: (framing_key, button label, GM line).
_BEAT_FRAMINGS = {
    "expectations": [
        ("credit", "Share the credit",
         "The pace is the story. I wanted you to hear it from me: this is working."),
        ("honest", "Straight accounting",
         "Let's be honest about where we are."),
        ("demand", "Demand answers",
         "I need answers. This isn't what we agreed on."),
    ],
    "room_messy": [
        ("support", "I've got your back",
         "The room's struggling. I've got your back -- tell me what you need."),
        ("direct", "The standard isn't moving",
         "The room's a mess and the standard isn't moving. I need it fixed."),
        ("demand", "Fix it, now",
         "Fix the room. Now. Whatever it takes."),
    ],
    "room_healthy": [
        ("praise", "Credit the room",
         "The room's in a good place. That's on you and the leaders -- credit where it's due."),
        ("skip", "Keep it brief",
         "The room looks fine. Let's not spend long here."),
    ],
    "rookies_honored": [
        ("credit", "Credit the development",
         "The kids are playing and producing. That's exactly what we talked about."),
        ("accept", "Just noting it",
         "The rookie plan's on track. Noted."),
    ],
    "rookies_not_honored": [
        ("accept", "Hear him out",
         "Talk me through the rookie usage. I want to understand your read."),
        ("press", "Press him",
         "We agreed on a rookie plan and the ice time doesn't show it."),
    ],
    "tactics_working": [
        ("stay", "Stay the course",
         "The system's delivering. Stay the course."),
        ("tweak", "Keep it light",
         "No need to overthink it -- the approach is fine."),
    ],
    "tactics_not_working": [
        ("tweak", "Tweak it",
         "It's not delivering. What are you adjusting?"),
        ("overhaul", "Overhaul it",
         "This isn't working. I want a real overhaul, not tweaks."),
    ],
}

_BEAT_TITLES = {
    "expectations": "The season so far",
    "room": "The room",
    "rookies": "The kids",
    "tactics": "Tactics",
}
BEAT_ORDER = ["expectations", "room", "rookies", "tactics"]

_BEAT_DELTA_FNS = {
    "expectations": "checkin_expectation_delta",
    "room": "checkin_room_delta",
    "rookies": "checkin_rookie_delta",
    "tactics": "checkin_tactics_delta",
}


def _coach_name(coach):
    if coach is None:
        return "your head coach"
    for attr in ("full_name", "name"):
        try:
            v = getattr(coach, attr, "")
            if v:
                return str(v)
        except Exception:
            continue
    try:
        return (f"{getattr(coach, 'first_name', '')} "
                f"{getattr(coach, 'last_name', '')}").strip() \
            or "your head coach"
    except Exception:
        return "your head coach"


def checkin_line(tone, coach, seed=None):
    """What he says back, by how he took it."""
    pool = _COACH_LINES.get(tone) or _COACH_LINES["track_honest"]
    rng = _random.Random(seed) if seed is not None else _random
    return rng.choice(pool)


def _framing_key_for(beat, situation):
    """Which _BEAT_FRAMINGS table a beat uses (desktop CheckinView parity)."""
    if beat == "room":
        return "room_messy" if situation.get("messy") else "room_healthy"
    if beat == "rookies":
        return ("rookies_honored" if situation.get("honored")
                else "rookies_not_honored")
    if beat == "tactics":
        return ("tactics_working" if situation.get("working")
                else "tactics_not_working")
    return "expectations"


def gm_line_for(beat, framing, situation=None):
    """The GM's spoken line for a framing choice on a beat."""
    key = _framing_key_for(beat, situation or {})
    for f, _label, gl in _BEAT_FRAMINGS.get(key, []):
        if f == framing:
            return gl
    return framing


def _framing_options(beat, situation):
    """Options for a beat given the situational read (desktop parity)."""
    key = _framing_key_for(beat, situation)
    return [{"key": f, "label": label, "line": line}
            for f, label, line in _BEAT_FRAMINGS[key]]


class CoachCheckinScreen(BaseScreen):
    """Multi-beat quarterly conversation with the head coach."""

    title = "Coach Check-In"

    def __init__(self, game, main_window, parent=None):
        self._state = None
        self._busy = False
        self._beat_rows = {}
        super().__init__(game, main_window, parent)

    # ------------------------------------------------------------------
    # game access
    # ------------------------------------------------------------------
    def _gm(self):
        return getattr(self.game, "game_manager", None) or self.game

    def _team(self):
        gm = self._gm()
        return (safe_call(lambda: gm.user_team, context="coach_checkin/resolve_team")
                or safe_call(lambda: getattr(self.game, "user_team", None), context="coach_checkin/resolve_team"))

    def _head_coach(self, team, m):
        try:
            fn = getattr(m, "get_head_coach", None)
            if callable(fn):
                coach = fn(team)
                if coach is not None:
                    return coach
        except Exception:
            pass
        try:
            return (getattr(team, "staff", None) or [None])[0]
        except Exception:
            return None

    def _draft(self, team, m):
        """Resume-or-fresh draft, keyed to the pending quarter."""
        try:
            pending_q = None
            try:
                pending_q = m.get_pending_quarter(team)
            except Exception:
                pass
            d = getattr(team, "checkin_draft", None)
            if isinstance(d, dict) and d.get("quarter") == pending_q \
                    and pending_q is not None:
                return d
            gp = safe_call(lambda: m.team_games_played(team), 0, context="coach_checkin/head_coach_games")
            d = {"quarter": pending_q, "game": gp, "stage": "opening",
                 "chosen": [], "topics": [], "deltas": {}, "notes": [],
                 "done": False}
            try:
                team.checkin_draft = d
            except Exception:
                pass
            return d
        except Exception:
            return {"quarter": None, "game": 0, "stage": "opening",
                    "chosen": [], "topics": [], "deltas": {}, "notes": [],
                    "done": False}

    # ------------------------------------------------------------------
    # state (port of web _checkin_state)
    # ------------------------------------------------------------------
    def _load_state(self):
        team = self._team()
        m = _ckm()
        state = {"pending": False, "quarter": None,
                 "quarter_label": "Quarterly",
                 "coach_name": "your head coach", "coach_trust": 70,
                 "game": 0, "mandate": "", "beats": {}, "transcript": [],
                 "done_beats": [], "all_done": False, "message": ""}
        if team is None or m is None:
            state["message"] = ("No team loaded." if team is None
                                else "Check-in system unavailable.")
            return state
        try:
            state["pending"] = bool(m.is_checkin_pending(team))
        except Exception:
            pass
        # Fill the room's real state either way -- the not-due screen
        # shows coach/trust/mandate/progress, not generic filler.
        coach = self._head_coach(team, m)
        state["coach_name"] = _coach_name(coach)
        state["coach_trust"] = safe_call(
            lambda: round(float(getattr(coach, "gm_trust", 70) or 70)),
            70, context="coach_checkin/coach_trust_idle")
        state["game"] = safe_call(lambda: m.team_games_played(team), 0,
                                  context="coach_checkin/games_idle")
        mandate = safe_call(lambda: m.get_active_mandate(team), {},
                            context="coach_checkin/mandate_idle") or {}
        state["mandate"] = str(mandate.get("expectation", "") or "")
        state["history"] = list(mandate.get("checkins", None) or
                                mandate.get("history", None) or [])
        if not state["pending"]:
            if state["mandate"] and state["game"]:
                state["beats"] = self._read_topics(team, m)
            nxt = next((g for g in (20, 40, 60)
                        if state["game"] < g), None)
            state["message"] = (
                "No check-in is due right now."
                + (f" The next one comes around game {nxt}, after "
                   f"{nxt - state['game']} more." if nxt else
                   " You've had all three this season."))
            return state
        q = safe_call(lambda: m.get_pending_quarter(team), context="coach_checkin/pending_quarter")
        state["quarter"] = q
        state["quarter_label"] = safe_call(lambda: m.quarter_label(q),
                                       "Quarterly",
                                           context="coach_checkin/quarter_label")
        coach = self._head_coach(team, m)
        state["coach_name"] = _coach_name(coach)
        state["coach_trust"] = safe_call(
            lambda: round(float(getattr(coach, "gm_trust", 70) or 70)), 70,
                                         context="coach_checkin/coach_trust")
        state["game"] = safe_call(lambda: m.team_games_played(team), 0, context="coach_checkin/state_games_played")
        mandate = safe_call(lambda: m.get_active_mandate(team), {}, context="coach_checkin/active_mandate") or {}
        state["mandate"] = str(mandate.get("expectation", "playoffs"))

        state["beats"] = self._read_topics(team, m)

        # Resumable transcript (desktop replayed the in-progress draft).
        try:
            draft = getattr(team, "checkin_draft", None)
            if isinstance(draft, dict) and draft.get("quarter") == q:
                state["transcript"] = [
                    {"beat": r.get("beat"), "gm_line": r.get("gm_line"),
                     "coach_line": r.get("coach_line"),
                     "delta": r.get("delta")}
                    for r in draft.get("chosen", [])
                ]
                done_beats = [r.get("beat")
                              for r in draft.get("chosen", [])]
                state["done_beats"] = done_beats
                state["all_done"] = all(
                    b in done_beats for b in BEAT_ORDER)
        except Exception:
            pass
        return state

    @staticmethod
    def _read_topics(team, m):
        """Where the four things you talk about stand today."""
        beats = {}
        # Situational inputs (desktop CheckinView._load_context, same calls).
        try:
            band = m.pace_band(team)[0]
        except Exception:
            band = "track"
        try:
            room = m.room_state(team) or {}
        except Exception:
            room = {"messy": False, "avg_morale": 70,
                    "atmosphere_label": "Steady"}
        try:
            honored, _share, stance = m.rookie_stance_honored(team)
        except Exception:
            honored, stance = True, ""
        try:
            working = m.tactics_working(team)[0]
        except Exception:
            working = True

        beats["expectations"] = {
            "title": _BEAT_TITLES["expectations"],
            "intro": {"ahead": "We're ahead of what we agreed on.",
                      "track": "We're about where we said we'd be.",
                      "behind": "We're behind what we agreed on.",
                      "far": "We're a long way off what we agreed on.",
                      }.get(band, "") + " What did you want to say about it?",
            "options": _framing_options("expectations", {}),
        }
        messy = bool(room.get("messy"))
        intro = ("You've heard about the room. It isn't good in there."
                 if messy else "The room's in a good place, I'd say.")
        trouble = room.get("dispute")
        if trouble:
            intro = (f"We have to talk about {trouble['name']}. " + (
                f"He's unhappy with me, over {trouble['about']}."
                if trouble["with"] == "coach" else
                f"It's you he's unhappy with, over {trouble['about']}."
                if "you" not in trouble["about"] else
                f"It's about {trouble['about']}."))
        beats["room"] = {
            "title": _BEAT_TITLES["room"],
            "intro": intro,
            "mandatory": messy,
            "options": _framing_options("room", {"messy": messy}),
        }
        plan = {"heavy": "You wanted the kids playing big minutes.",
                "earned": "We said the kids play when they earn it.",
                "sheltered": "We said we'd shelter the kids.",
                "none": "We said the kids stay in the minors this year.",
                }.get(stance, "About the kids.")
        intro = plan + (" That's what we're doing." if honored else
                        " It hasn't worked out that way.")
        beats["rookies"] = {
            "title": _BEAT_TITLES["rookies"],
            "intro": intro,
            "options": _framing_options("rookies", {"honored": honored}),
        }
        intro = ("The system's working. The players like it." if working else
                 "The system isn't giving us enough. I know it.")
        beats["tactics"] = {
            "title": _BEAT_TITLES["tactics"],
            "intro": intro,
            "options": _framing_options("tactics", {"working": working}),
        }
        return beats

    # ------------------------------------------------------------------
    # layout
    # ------------------------------------------------------------------
    def _build_body(self):
        self._head = PersonHead()
        self._layout.addWidget(self._head)
        body = QHBoxLayout()
        body.setSpacing(12)
        self._layout.addLayout(body, 1)

        talk = QWidget()
        col = QVBoxLayout(talk)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        self._chat = ChatLog()
        col.addWidget(self._chat, 1)
        self._beat_layout = QVBoxLayout()
        self._beat_layout.setSpacing(6)
        col.addLayout(self._beat_layout)
        self._result = QLabel("")
        self._result.setWordWrap(True)
        self._result.hide()
        col.addWidget(self._result)
        body.addWidget(talk, 1)
        self._talk = talk
        # Nothing due: what you agreed and when you next sit down.
        self._idle_page = QWidget()
        idle = QVBoxLayout(self._idle_page)
        idle.setContentsMargins(0, 0, 0, 0)
        idle.setSpacing(10)
        self._idle = self._card(idle, "Your next sit-down")
        tiles = QHBoxLayout()
        tiles.setSpacing(10)
        self._topic_tiles = {
            b: self._card(tiles, _BEAT_TITLES[b]) for b in BEAT_ORDER}
        idle.addLayout(tiles)
        self._with_him = QLabel("")
        style_text(self._with_him, "text_strong", 14, 700)
        idle.addWidget(self._with_him)
        self._men = make_table(
            ["Player", "Pos", "Morale", "With the coach",
             "What he wants from a coach"], [230, 52, 76, 120, 260])
        head = self._men.horizontalHeader()
        for c, width in ((0, 230), (1, 52), (2, 76), (3, 120)):
            head.setSectionResizeMode(c, QHeaderView.Interactive)
            head.resizeSection(c, width)
        head.setSectionResizeMode(4, QHeaderView.Stretch)
        self._men._keep_stretch = True
        self._men.cellClicked.connect(self._open_man)
        idle.addWidget(self._men, 1)
        links = QHBoxLayout()
        for label, page in (("See the room", "morale"),
                            ("Season meeting", "season_meeting"),
                            ("Your staff", "staff")):
            btn = QPushButton(label)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(
                lambda _c=False, p=page: self.main_window.show_screen(p))
            links.addWidget(btn)
        links.addStretch()
        idle.addLayout(links)
        body.addWidget(self._idle_page, 1)

        side = QWidget()
        side.setFixedWidth(330)
        rail = QVBoxLayout(side)
        rail.setContentsMargins(0, 0, 0, 0)
        rail.setSpacing(10)
        self._topics = self._card(rail, "You and the coach")
        self._deal = self._card(rail, "What you agreed for the season")
        self._past = self._card(rail, "Past check-ins")
        rail.addStretch()
        body.addWidget(side)

    @staticmethod
    def _card(col, title):
        frame = QFrame()
        frame.setObjectName("tile")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(12, 10, 12, 12)
        head = QLabel(title)
        head.setObjectName("section-subheader")
        lay.addWidget(head)
        text = QLabel("")
        text.setWordWrap(True)
        text.setTextFormat(Qt.RichText)
        style_text(text, "text_soft", 13)
        lay.addWidget(text)
        lay.addStretch()
        col.addWidget(frame)
        return text

    # ------------------------------------------------------------------
    # rendering
    # ------------------------------------------------------------------
    def refresh(self):
        self._state = self._load_state()
        self._busy = False
        self._render()

    def _render(self):
        from . import season_meeting_helpers as meeting
        s = self._state
        team, m = self._team(), _ckm()
        coach = self._head_coach(team, m) if team is not None else None
        chips = (safe_call(lambda: meeting._personality_chips(coach), [])
                 or []) if coach is not None else []
        self._head.show_person(
            coach, "  \u00b7  ".join(f"{k}: {v}" for k, v in chips),
            s["coach_trust"] if coach is not None else None)
        mandate = (safe_call(lambda: m.get_active_mandate(team), {})
                   if m is not None and team is not None else {}) or {}
        deal = meeting.mandate_summary_lines(
            mandate, meeting._identity_presets()) if s["mandate"] else []
        self._deal.setText("<br>".join(html.escape(x) for x in deal)
                           or "Nothing yet. You settle it in the season "
                              "meeting before camp.")
        past = [h for h in s.get("history") or [] if isinstance(h, dict)]
        self._past.setText("<br>".join(
            f"<b>{m.quarter_label(h.get('quarter'))}</b>: " + ", ".join(
                _BEAT_TITLES.get(t, str(t)).lower()
                for t in h.get("topics") or []) for h in past[-3:])
            or "None yet this season.")
        pending = s["pending"]
        self._talk.setVisible(pending)
        self._idle_page.setVisible(not pending)
        self._result.hide()
        if not pending:
            self._idle.setText(s["message"])
            self._fill_idle(s, team, coach)
            self._topics.setText(
                f"{s['game']} games played.<br>" + (
                    "You have sat down with him "
                    f"{len(past)} time{'s' if len(past) != 1 else ''} since "
                    "the season started." if past else
                    "You haven't sat down since the season started."))
            return
        deltas = {r.get("beat"): r.get("delta") or 0
                  for r in s["transcript"]}
        good, bad = TOKENS["good"], TOKENS["danger"]
        rows = []
        for b in BEAT_ORDER:
            mark = ""
            if b in deltas:
                d = deltas[b]
                mark = (f" <span style='color:{good if d > 0 else bad}'>"
                        f"{d:+d} trust</span>" if d else " done")
            rows.append(f"{'<b>' if b in deltas else ''}{_BEAT_TITLES[b]}"
                        f"{'</b>' if b in deltas else ''}{mark}")
        self._topics.setText(
            "<br>".join(rows) + f"<br><br><span style='color:"
            f"{TOKENS['muted']}'>You can leave any time. He'll pick it up "
            "where you stopped.</span>")
        self._render_talk(s)

    def _fill_idle(self, s, team, coach):
        """Between talks: where each topic stands and who is with him."""
        before = {"expectations": "The season hasn't started.",
                  "room": "He'll tell you how they get on.",
                  "rookies": "He'll tell you how the kids are doing.",
                  "tactics": "You'll both know more once you have played."}
        for b, lab in self._topic_tiles.items():
            spec = s["beats"].get(b)
            lab.setText(before[b] if spec is None else
                        spec["intro"].replace(
                            " What did you want to say about it?", ""))
        from .room_tab import _COACH_WORD, mood_colour
        men = []
        try:
            import reputation_system as rs
            for p in list(getattr(team, "roster", None) or []):
                r = rs.player_coach_response(p, coach, {"team": team}) \
                    if coach is not None else {}
                men.append((p, r.get("label", "Neutral"),
                            r.get("engagement", "")))
        except Exception:
            _log.exception("coach check-in: players")
        order = ["Quit on coach", "Tuning out", "Bought in", "Neutral"]
        men.sort(key=lambda r: (
            order.index(r[1]) if r[1] in order else 9,
            getattr(r[0], "morale", 70) or 70))
        lost = sum(r[1] in order[:2] for r in men)
        won = sum(r[1] == "Bought in" for r in men)
        self._with_him.setText(
            "How the players take to him"
            + (f": {won} bought in, {lost} tuning him out" if men else ""))
        t = self._men
        t.setSortingEnabled(False)
        t.setRowCount(len(men))
        for i, (p, label, wants) in enumerate(men):
            name = SortItem(str(getattr(p, "full_name", "?")))
            name.setData(Qt.UserRole + 1, p)
            pos = getattr(getattr(p, "primary_position", None), "value",
                          getattr(p, "position", ""))
            level = int(getattr(p, "morale", 70) or 70)
            mood = SortItem(f"{level}/100", level)
            mood.setForeground(QColor(mood_colour(level)))
            word, tone = _COACH_WORD.get(label, (label, "muted"))
            stance = SortItem(word, order.index(label)
                              if label in order else 9)
            stance.setForeground(QColor(TOKENS[tone]))
            for c, item in enumerate((
                    name, SortItem(str(getattr(pos, "value", pos))), mood,
                    stance, SortItem(str(wants).capitalize()))):
                t.setItem(i, c, item)
            decorate_player_row(t, i, p, 0, pos_col=1)
        head_like_column(t)
        t.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
        t.setSortingEnabled(True)

    def _open_man(self, row, col):
        item = self._men.item(row, 0) if col == 0 else None
        player = item.data(Qt.UserRole + 1) if item else None
        if player is not None and self.main_window:
            self.main_window.show_player(player)

    def _render_talk(self, s):
        self._chat.start_over()
        self._chat.note(f"{s['quarter_label']} check-in, "
                        f"{s['game']} games in")
        for r in s["transcript"]:
            self._chat.he_says(s["beats"][r["beat"]]["intro"])
            self._chat.you_say(r.get("gm_line", ""))
            self._chat.he_says(r.get("coach_line", ""), r.get("delta"))
        clear_layout(self._beat_layout)
        beat = next((b for b in BEAT_ORDER if b not in s["done_beats"]),
                    None)
        if beat is None:
            total = sum(int(r.get("delta") or 0) for r in s["transcript"])
            self._chat.he_says("That's everything from me. Good talk."
                               if total >= 0 else
                               "If that's all, I've got a practice to run.")
            btn = QPushButton("Shake hands")
            btn.setObjectName("primary-btn")
            btn.clicked.connect(self._on_wrap_up)
            self._beat_layout.addWidget(btn)
            return
        spec = s["beats"][beat]
        self._chat.he_says(spec["intro"])
        for opt in spec["options"]:
            self._beat_layout.addWidget(reply_button(
                opt["label"], opt["line"],
                lambda f=opt["key"], b=beat: self._say(b, f)))

    def _show_result(self, ok, text):
        self._result.setText(text or "")
        style_text(self._result, "good" if ok else "danger", 13, 600)
        self._result.show()

    # ------------------------------------------------------------------
    # answer flow: option -> (QTimer) -> result -> next beat
    # ------------------------------------------------------------------
    def _say(self, beat, framing):
        if self._busy or beat not in _BEAT_DELTA_FNS:
            return
        self._busy = True
        # He thinks for a moment; one answer at a time.
        for i in range(self._beat_layout.count()):
            w = self._beat_layout.itemAt(i).widget()
            if w is not None:
                w.setEnabled(False)

        m = _ckm()
        team = self._team()
        sit = {}
        if m is not None and team is not None:
            if beat == "room":
                sit["messy"] = bool(
                    safe_call(lambda: (m.room_state(team) or {}).get("messy"),
                          False,
                              context="coach_checkin/room_messy"))
            elif beat == "rookies":
                sit["honored"] = bool(
                    safe_call(lambda: m.rookie_stance_honored(team)[0], True, context="coach_checkin/rookie_stance"))
            elif beat == "tactics":
                sit["working"] = bool(
                    safe_call(lambda: m.tactics_working(team)[0], True, context="coach_checkin/tactics_working"))
        gm_line = gm_line_for(beat, framing, sit)
        self._chat.you_say(gm_line)
        QTimer.singleShot(350,
                          lambda: self._resolve_beat(beat, framing, gm_line))

    def _resolve_beat(self, beat, framing, gm_line):
        m = _ckm()
        team = self._team()
        try:
            if m is None or team is None:
                raise RuntimeError("Check-in system unavailable.")
            fn_name = _BEAT_DELTA_FNS[beat]
            fn = getattr(m, fn_name, None)
            if not callable(fn):
                raise RuntimeError(f"Unknown beat: {beat}")
            coach = self._head_coach(team, m)
            if coach is None:
                raise RuntimeError("No head coach found.")

            delta, tone, note = fn(team, coach, framing)
            try:
                from mp_routes import is_mp_client
                cur = float(getattr(coach, "gm_trust", 70) or 70)
                if not is_mp_client(self.game):
                    coach.gm_trust = max(0.0, min(100.0, cur + delta))
            except Exception:
                pass

            draft = self._draft(team, m)
            coach_line = checkin_line(tone, coach,
                                      seed=len(draft.get("chosen", [])))
            rec = {"beat": beat, "framing": framing, "delta": delta,
                   "tone": tone, "note": note, "gm_line": gm_line,
                   "coach_line": coach_line}
            try:
                draft["chosen"].append(rec)
                draft["deltas"][beat] = delta
                if beat not in draft["topics"]:
                    draft["topics"].append(beat)
                if note and note not in draft["notes"]:
                    draft["notes"].append(note)
                team.checkin_draft = draft
            except Exception:
                pass

            failed = ""
        except Exception as exc:
            failed = f"That didn't go through: {exc}"
        self.refresh()
        if failed:
            self._show_result(False, failed)

    # ------------------------------------------------------------------
    # wrap-up
    # ------------------------------------------------------------------
    def _on_wrap_up(self):
        if self._busy:
            return
        self._busy = True
        done = False, ""
        m = _ckm()
        team = self._team()
        try:
            if m is None or team is None:
                raise RuntimeError("Check-in system unavailable.")
            draft = self._draft(team, m)
            mandate = safe_call(lambda: m.get_active_mandate(team), {}, context="coach_checkin/submit_mandate") or {}
            fields = {
                "season": mandate.get("season"),
                "quarter": draft.get("quarter"),
                "topics": list(draft.get("topics", [])),
                "deltas": dict(draft.get("deltas", {})),
                "notes": list(draft.get("notes", [])),
            }
            for rec in draft.get("chosen", []):
                b, f = rec.get("beat"), rec.get("framing")
                if b == "expectations":
                    fields["expectation_framing"] = f
                elif b == "room":
                    fields["room_framing"] = f
                elif b == "rookies":
                    fields["rookie_framing"] = f
                elif b == "tactics":
                    fields["tactics_framing"] = f
            if self._mp_route("coach_checkin", {"fields": fields}):
                team.checkin_draft = None
                done = True, "Sent to the host, who keeps the record."
                return
            entry = m.complete_checkin(team, fields, apply_trust=True,
                                       per_beat_applied=True)
            if entry is None:
                raise RuntimeError("Check-in could not be saved -- no active "
                                   "season mandate. Nothing was recorded.")
            try:
                if hasattr(team, "checkin_draft"):
                    delattr(team, "checkin_draft")
            except Exception:
                pass
            total = sum(int(v) for v in draft.get("deltas", {}).values()
                        if isinstance(v, (int, float)))
            done = True, ("You're done. He trusts you more than when you "
                          "sat down." if total > 0 else
                          "You're done. He trusts you less than when you "
                          "sat down." if total < 0 else
                          "You're done. Nothing has changed between you.")
        except Exception as exc:
            done = False, str(exc)
        finally:
            self.refresh()
            if done[0] and not self._state["pending"]:
                self._idle.setText(f"{done[1]}<br><br>{self._state['message']}")
            else:
                self._talk.show()
                self._show_result(*done)
