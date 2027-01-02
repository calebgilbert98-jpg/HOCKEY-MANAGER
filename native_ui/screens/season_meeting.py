"""Season Meeting screen (native Qt).

Pre-season conversation with the head coach to agree on expectations,
rookie stance, tactics, and line ownership. Produces a stored season
mandate via coach_season_meeting.store_mandate.

Mirrors the Tk SeasonMeetingView stage-for-stage; conversation
helpers live in season_meeting_helpers (pure Python, bundled) --
never import coach_meeting_window here (CTk, excluded packaged).
opening -> expectations -> rookies -> tactics -> lines -> tactics_own
-> deployer -> closing -> done.
"""

import random

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QFrame, QSizePolicy,
)
from PySide6.QtCore import Qt

from . import season_meeting_helpers as _helpers
from .base import BaseScreen, clear_layout
from native_ui.wording import sentence
from native_ui.safe import safe_call
from native_ui.widgets.conversation import (
    ChatLog, PersonHead, reply_button,
)
from native_ui.theme import TOKENS, style_text


class SeasonMeetingScreen(BaseScreen):
    """Qt port of the Tkinter SeasonMeetingView."""

    title = "Season Meeting"

    #: "room" only when there is something to talk about (room_talk).
    STAGES = ["opening", "expectations", "rookies", "room", "tactics",
              "lines", "tactics_own", "deployer", "closing", "done"]

    def __init__(self, game, main_window, parent=None):
        self._prompt_label = None
        self._options_layout = None
        self._options_inner = None
        # The same meeting asks the same things when a save is reloaded.
        _lg = getattr(getattr(game, "game_manager", None) or game,
                      "league", None)
        self._rng = random.Random(
            f"{getattr(_lg, 'career_id', '')}:"
            f"{getattr(_lg, 'season_year', '')}:season-meeting")
        self.draft = {}
        self.team = None
        self.coach = None
        self._board_exp = None
        super().__init__(game, main_window, parent)

    # ------------------------------------------------------------------
    # game access
    # ------------------------------------------------------------------
    def _gm(self):
        return getattr(self.game, "game_manager", None) or self.game

    def _user_team(self):
        gm = self._gm()
        return (safe_call(lambda: getattr(gm, "user_team", None), context="season_meeting/_user_team")
                or safe_call(lambda: getattr(self.game, "user_team", None), context="season_meeting/_user_team"))

    # ------------------------------------------------------------------
    # layout
    # ------------------------------------------------------------------
    # Below this screen width the context rail folds away on its own
    # so the meeting (and its input) keeps the whole width.
    _RAIL_AUTO_COLLAPSE_W = 1050
    _STAGE_LABELS = {
        "opening": "Opening", "expectations": "Expectations",
        "rookies": "Rookies", "room": "The room",
        "tactics": "Tactical identity",
        "lines": "Lineup card", "tactics_own": "Systems",
        "deployer": "Roles", "closing": "The agreement",
        "done": "Sealed",
    }

    def _build_body(self):
        self.team = self._user_team()
        self._load_draft()
        self._rail_user_set = False
        self._rail_collapsed = False

        # Meeting-first layout (Caleb 2026-12-29: the old stack put
        # the watch-list / room-state / division-rivals tables
        # full-width above the conversation, ~410px of tables, and
        # the prompt + option buttons fell off the bottom of a
        # laptop screen). Now: the meeting is the large centre
        # column; club context is a narrow, collapsible side rail
        # with compact one-line rows in its own scroll area. The
        # transcript is the only flexible-height element, so the
        # prompt and every option button are always fully on
        # screen -- input is never the thing that gets clipped.
        body = QHBoxLayout()
        body.setSpacing(10)
        self._layout.addLayout(body, 1)

        centre = QFrame()
        centre.setObjectName("panel")
        try:
            from .base import team_accent
            accent = team_accent(self.game)
        except Exception:
            accent = TOKENS["accent"]
        centre.setStyleSheet(
            f"QFrame#panel {{ border-top: 3px solid {accent}; }}")
        centre.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        col = QVBoxLayout(centre)
        col.setContentsMargins(16, 12, 16, 14)
        col.setSpacing(8)
        body.addWidget(centre, 1)
        self._centre = centre

        # Header row: title + stage step + context-rail toggle.
        head_row = QHBoxLayout()
        head_row.setSpacing(10)
        header = QLabel("Season meeting")
        style_text(header, "gold", 20, 800, extra="letter-spacing: 2px;")
        head_row.addWidget(header)
        self._step_lbl = QLabel("")
        style_text(self._step_lbl, "muted", 12, 700)
        head_row.addWidget(self._step_lbl, 0, Qt.AlignVCenter)
        head_row.addStretch()
        self._context_toggle = QPushButton("Club context ▸")
        self._context_toggle.setObjectName("chip-btn")
        self._context_toggle.setToolTip(
            "Show or hide the watch list, room state and division "
            "rivals beside the meeting.")
        self._context_toggle.clicked.connect(
            lambda: self._set_rail_collapsed(
                not self._rail_collapsed, user=True))
        head_row.addWidget(self._context_toggle, 0, Qt.AlignVCenter)
        col.addLayout(head_row)

        # Who you are talking to: face, manner, how much he trusts you.
        self._head = PersonHead()
        col.addWidget(self._head)
        # Agreement-so-far strip: fills the early meeting (few
        # transcript lines) with the decisions already made instead
        # of void, and keeps them visible at every later beat.
        self._summary_lbl = QLabel("")
        self._summary_lbl.setWordWrap(True)
        self._summary_lbl.setMaximumWidth(1024)
        style_text(self._summary_lbl, "muted", 12, 600,
                   extra="padding: 2px 0;")
        col.addWidget(self._summary_lbl)

        # Transcript (scrollable, flexible): grows with the window
        # and shrinks first when height is tight.
        self._chat = ChatLog()
        col.addWidget(self._chat, 1)

        # Prompt + options: plain layout, no height cap and no
        # scroll area -- at most four options, always fully shown.
        self._prompt_label = QLabel("")
        self._prompt_label.setWordWrap(True)
        self._prompt_label.setMaximumWidth(1024)
        style_text(self._prompt_label, "text", 14, 700,
                   extra="padding: 6px 0 2px 0;")
        col.addWidget(self._prompt_label)

        self._options_inner = QWidget()
        self._options_layout = QVBoxLayout(self._options_inner)
        self._options_layout.setContentsMargins(0, 0, 0, 0)
        self._options_layout.setSpacing(6)
        # Input stays a readable measure, not a 1,240px blue bar.
        self._options_inner.setMaximumWidth(1024)
        self._options_inner.setSizePolicy(
            QSizePolicy.Expanding, QSizePolicy.Preferred)
        col.addWidget(self._options_inner)
        self._gap = QWidget()
        self._gap.setObjectName("bare")
        self._gap.hide()
        col.addWidget(self._gap, 1)

        # Side rail: watch list / room state / division rivals,
        # smaller and secondary. Its own scroll area means a long
        # watch list can never push the meeting's input off screen.
        self._rail = self._build_context_rail(accent)
        body.addWidget(self._rail, 0)
        self._set_rail_collapsed(False)

        # Initialize
        self._init_meeting()

    def _build_context_rail(self, accent):
        """Compact club-context rail from the same real data the
        old full-width tables used (base.context_panels), rendered
        as one-line rows instead of 58px people-rows."""
        rail = QFrame()
        rail.setObjectName("panel")
        rail.setFixedWidth(300)
        outer = QVBoxLayout(rail)
        outer.setContentsMargins(12, 10, 8, 10)
        outer.setSpacing(6)
        title = QLabel("Club context")
        title.setObjectName("panel-title")
        outer.addWidget(title)
        note = QLabel("The club you're setting expectations for.")
        note.setWordWrap(True)
        style_text(note, "muted", 12)
        outer.addWidget(note)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 2, 6, 2)
        lay.setSpacing(6)
        try:
            from .base import context_panels
            spec = context_panels(self.game)
        except Exception:
            spec = []
        # Constant pops of colour per panel (Caleb 2026-12-29:
        # team-colour rail read lifeless for blue clubs; watch-list
        # names must stay clickable). Gold/teal/violet regardless
        # of club; player rows are real buttons to the player card.
        hues = [TOKENS["gold"], TOKENS["teal"], TOKENS["violet"],
                TOKENS["orange"]]
        for i, (panel_title, rows) in enumerate(spec):
            hue = hues[i % len(hues)]
            head = QLabel(sentence(panel_title))
            head.setObjectName("panel-title")
            style_text(head, hue, 11, 800,
                       extra="letter-spacing: 1.5px;")
            lay.addWidget(head)
            for row in rows or [("—", "")]:
                if isinstance(row, (tuple, list)):
                    left, right = (list(row) + [""])[:2]
                else:
                    left, right = row, ""
                player = left if hasattr(left, "full_name") else None
                frame = QFrame()
                frame.setObjectName("rail-row")
                frame.setStyleSheet(
                    f"QFrame#rail-row {{ background: {TOKENS['panel_alt']};"
                    f" border-radius: 4px; }}")
                h = QHBoxLayout(frame)
                h.setContentsMargins(8, 4, 8, 4)
                h.setSpacing(8)
                if player is not None:
                    try:
                        from .base import player_pos, _ovr
                        pos, ovr = player_pos(player), _ovr(player)
                    except Exception:
                        pos, ovr = "", 0
                    if pos:
                        chip = QLabel(pos)
                        chip.setAlignment(Qt.AlignCenter)
                        chip.setFixedWidth(30)
                        style_text(chip, "black", 10, 800, extra=(
                            f"background: {hue}; border-radius: 3px;"
                            " padding: 1px 0;"))
                        h.addWidget(chip)
                    btn = QPushButton(str(player.full_name))
                    btn.setObjectName("watch-player-btn")
                    btn.setFlat(True)
                    btn.setCursor(Qt.PointingHandCursor)
                    btn.setToolTip(f"Open {player.full_name}'s card")
                    btn.setStyleSheet(
                        "QPushButton#watch-player-btn { background:"
                        " transparent; border: none; text-align: left;"
                        f" color: {TOKENS['text_strong']};"
                        " font-size: 13px; font-weight: 700;"
                        " padding: 2px 0; }"
                        "QPushButton#watch-player-btn:hover {"
                        f" color: {hue}; text-decoration: underline; }}")
                    btn.clicked.connect(
                        lambda _c=False, p=player: self._open_player(p))
                    name_col = QVBoxLayout()
                    name_col.setContentsMargins(0, 0, 0, 0)
                    name_col.setSpacing(2)
                    name_col.addWidget(btn)
                    if ovr:
                        ramp_bar = (TOKENS["gold"] if ovr >= 85 else
                                    TOKENS["good"] if ovr >= 75 else
                                    TOKENS["text_strong"] if ovr >= 60
                                    else TOKENS["danger"])
                        bar = QFrame()
                        bar.setObjectName("watch-ovr-bar")
                        bar.setFixedHeight(4)
                        bar.setFixedWidth(max(24, min(120, ovr)))
                        bar.setStyleSheet(
                            f"background: {ramp_bar};"
                            " border-radius: 2px;")
                        name_col.addWidget(bar)
                    h.addLayout(name_col, 1)
                    if ovr:
                        # Caleb bar ramp: red bad, white ok,
                        # green good, gold great.
                        ramp = (TOKENS["gold"] if ovr >= 85 else
                                TOKENS["good"] if ovr >= 75 else
                                TOKENS["text_strong"] if ovr >= 60 else
                                TOKENS["danger"])
                        ol = QLabel(str(ovr))
                        style_text(ol, ramp, 13, 800)
                        h.addWidget(ol)
                else:
                    ll = QLabel(str(left))
                    ll.setObjectName("panel-row")
                    ll.setWordWrap(True)
                    ll.setMinimumWidth(0)
                    h.addWidget(ll, 1)
                if str(right) != "":
                    rl = QLabel(str(right))
                    rl.setObjectName("panel-row-b")
                    rl.setWordWrap(True)
                    rl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    style_text(rl, hue, 12, 700)
                    h.addWidget(rl)
                lay.addWidget(frame)
        lay.addStretch()
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)
        return rail

    def _open_player(self, player):
        for name in ("show_player", "open_player"):
            fn = getattr(self.main_window, name, None)
            if callable(fn):
                fn(player)
                return

    def _set_rail_collapsed(self, collapsed, user=False):
        if user:
            self._rail_user_set = True
        self._rail_collapsed = bool(collapsed)
        rail = getattr(self, "_rail", None)
        if rail is not None:
            rail.setVisible(not self._rail_collapsed)
        toggle = getattr(self, "_context_toggle", None)
        if toggle is not None:
            toggle.setText("Club context ▸" if self._rail_collapsed
                           else "Club context ▾")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Narrow window: fold the rail away (unless the GM has
        # explicitly toggled it) so the meeting keeps full width.
        if not getattr(self, "_rail_user_set", False):
            want = event.size().width() < self._RAIL_AUTO_COLLAPSE_W
            if want != getattr(self, "_rail_collapsed", False):
                self._set_rail_collapsed(want)

    def _init_meeting(self):
        """Set up team/coach and start or resume the conversation."""
        try:
            _get_head_coach = _helpers._get_head_coach
            _board_expectation = _helpers._board_expectation
            _meeting_reason = _helpers._meeting_reason
            _opening_line = _helpers._opening_line
            coach_assessment = _helpers.coach_assessment
            from coach_season_meeting import is_meeting_pending
        except ImportError:
            self._show_degraded("Meeting system unavailable.")
            return

        if self.team is None:
            self._show_degraded("No team loaded.")
            return

        self.coach = safe_call(lambda: _get_head_coach(self.team), context="season_meeting/_init_meeting")
        if self.coach is None:
            self._show_degraded("No head coach found.")
            return

        self._board_exp = safe_call(lambda: _board_expectation(self._gm()), context="season_meeting/_init_meeting")
        self._render_chips()

        # Coach assessment
        if "coach_assessment" not in self.draft:
            self.draft["coach_assessment"] = safe_call(
                lambda: coach_assessment(self.team, self.coach), "", context="season_meeting/_init_meeting")
            self._persist()

        # Check if already done
        if not self.draft.get("opened"):
            if not safe_call(lambda: is_meeting_pending(self.team), True, context="season_meeting/_init_meeting"):
                mandate = getattr(self.team, "season_mandate", None)
                if isinstance(mandate, dict) and mandate.get("meeting_done"):
                    self.draft["opened"] = True
                    self.draft["stage"] = "done"
                    self._persist()
                    self._render_all()
                    return
            self._log("coach", safe_call(
                lambda: _opening_line(
                    self.coach, self._rng,
                    reason=safe_call(lambda: _meeting_reason(self.team), "", context="season_meeting/_init_meeting")),
                "Let's talk about the season.", context="season_meeting/_init_meeting"))
            self.draft["opened"] = True
            self.draft["stage"] = "opening"
            self._persist()

        self._render_all()

    def _render_chips(self):
        """The coach on top of the page: manner and trust."""
        try:
            chips = _helpers._personality_chips(self.coach) if self.coach else []
        except Exception:
            chips = []
        self._head.show_person(
            self.coach, "  ·  ".join(f"{k}: {v}" for k, v in chips),
            _helpers._num(getattr(self.coach, "gm_trust", 70), 70.0)
            if self.coach is not None else None)

    def _show_degraded(self, msg):
        if self._prompt_label:
            self._prompt_label.setText(msg)

    # ------------------------------------------------------------------
    # draft persistence
    # ------------------------------------------------------------------
    def _load_draft(self):
        d = getattr(self.team, "season_meeting_draft", None) \
            if self.team else None
        if not isinstance(d, dict):
            d = {}
        self.draft = d
        self.draft.setdefault("stage", "opening")
        self.draft.setdefault("log", [])
        self.draft.setdefault("choices", {})
        self.draft.setdefault("notes", [])
        self._persist()

    def _persist(self):
        try:
            if self.team is not None:
                self.team.season_meeting_draft = self.draft
        except Exception:
            pass

    def _log(self, speaker, text, trust_delta=None):
        self.draft["log"].append(
            {"speaker": speaker, "text": text, "trust": trust_delta})
        self._persist()

    # ------------------------------------------------------------------
    # rendering
    # ------------------------------------------------------------------
    def _render_all(self):
        self._render_transcript()
        self._render_stage()

    def _render_transcript(self):
        self._chat.start_over()
        for entry in self.draft.get("log", []):
            speaker, text = entry.get("speaker", ""), entry.get("text", "")
            if speaker == "coach":
                self._chat.he_says(text, entry.get("trust"))
            elif speaker == "gm":
                self._chat.you_say(text)
            else:
                self._chat.note(text)
        # No words on file: the agreement stands on top, no empty box.
        said = bool(self.draft.get("log"))
        self._chat.setVisible(said)
        self._gap.setVisible(not said)

    def _coach_name(self):
        try:
            _coach_name = _helpers._coach_name
            _get_head_coach = _helpers._get_head_coach
            coach = _get_head_coach(self.team)
            return _coach_name(coach) or "Coach"
        except Exception:
            return "Coach"

    def _render_stage(self):
        stage = self.draft.get("stage", "opening")
        self._render_chips()            # his trust moves as you talk
        step = getattr(self, "_step_lbl", None)
        if step is not None:
            beats = [s for s in self.STAGES if s != "done" and (
                s != "room" or stage == "room" or self._trouble()
                or self.draft.get("room_done"))]
            if stage in beats:
                step.setText(
                    f"Step {beats.index(stage) + 1} of {len(beats)}"
                    f" · {self._STAGE_LABELS.get(stage, stage)}")
            else:
                step.setText(self._STAGE_LABELS.get(stage, ""))
        self._render_summary()
        if stage == "done":
            self._render_done()
            return
        render = getattr(self, f"_stage_{stage}", None)
        if callable(render):
            render()
        else:
            # Unknown stage: fail forward to closing
            self._advance_to("closing")

    def _render_summary(self):
        lbl = getattr(self, "_summary_lbl", None)
        if lbl is None:
            return
        ch = self.draft.get("choices", {}) or {}
        bits = []
        if ch:
            try:
                bits = _helpers.mandate_summary_lines(
                    dict(ch, coach_assessment=self.draft.get(
                        "coach_assessment")), _helpers._identity_presets())
            except Exception:
                bits = []
        lbl.setText("Agreed so far:  " + "   ·   ".join(bits))
        lbl.setVisible(bool(bits))

    def _clear_options(self):
        if not self._options_layout:
            return
        clear_layout(self._options_layout)

    def _option_button(self, label, callback, line=""):
        btn = reply_button(label, line, callback)
        self._options_layout.addWidget(btn)
        return btn

    def _ask_him(self, stage, question):
        """Ask what he thinks before you decide. Once a topic."""
        if stage in self.draft.setdefault("asked", []):
            return          # he has already told you
        self._option_button(
            "What do you think?", lambda: self._asked(stage, question))

    def _asked(self, stage, question):
        if stage != self.draft.get("stage") or stage in self.draft["asked"]:
            return
        from mp_routes import HOST_ONLY_TEXT, is_mp_client
        if is_mp_client(self.game):
            self._set_prompt(HOST_ONLY_TEXT)
            return
        self.draft["asked"].append(stage)
        self._log("gm", question)
        self._log("coach", _helpers.coach_opinion(
            self.team, self.coach, stage,
            self.draft.get("coach_assessment")))
        self._render_all()

    def _set_prompt(self, text):
        if self._prompt_label:
            self._prompt_label.setText(text)

    # ------------------------------------------------------------------
    # stages
    # ------------------------------------------------------------------
    def _stage_opening(self):
        self._set_prompt("The meeting is yours to run.")
        self._clear_options()
        self._option_button("Sit down and talk.",
                            lambda: self._choose("opening", "begin"))

    def _stage_expectations(self):
        self._set_prompt(
            "What do you expect from this season?")
        self._clear_options()
        try:
            _EXPECT_LABELS = _helpers._EXPECT_LABELS
            expectation_options = _helpers.expectation_options
            # (beta11 lane F: a dead `from coach_season_meeting import
            # coach_assessment` here raised ImportError -- that name
            # lives in season_meeting_helpers -- and killed the whole
            # expectations stage. Removed; it was never used.)
            for rung in expectation_options(self.team, self._board_exp):
                label, desc = _EXPECT_LABELS.get(rung, (rung, ""))
                self._option_button(
                    label, lambda r=rung: self._choose("expectations", r),
                    desc)
            self._ask_him("expectations", "Where do you see us?")
        except Exception as e:
            self._set_prompt(f"Error loading expectations: {e}")

    def _stage_rookies(self):
        self._set_prompt("How much do the kids play?")
        self._clear_options()
        try:
            _ROOKIE_LABELS = _helpers._ROOKIE_LABELS
            for key in ("heavy", "earned", "sheltered", "none"):
                label, desc = _ROOKIE_LABELS.get(key, (key, ""))
                self._option_button(
                    label, lambda k=key: self._choose("rookies", k), desc)
            self._ask_him("rookies", "What would you do with the kids?")
        except Exception as e:
            self._set_prompt(f"Error loading rookie options: {e}")

    def _trouble(self):
        import room_talk
        return safe_call(lambda: room_talk.topic(self.team), None,
                         context="season_meeting/room")

    def _stage_room(self):
        import room_talk
        self._set_prompt("He's bringing you a problem in the room.")
        self._clear_options()
        if not self.draft.get("room_raised"):
            self.draft["room_raised"] = True
            self._log("coach", room_talk.raises(self.team, self.coach))
            self._persist()
            self._render_transcript()
        for key, label, line in room_talk.options(self.team):
            self._option_button(
                label, lambda k=key: self._choose("room", k), line)

    def _stage_tactics(self):
        self._set_prompt(
            "How should this team play?")
        self._clear_options()
        try:
            _identity_presets = _helpers._identity_presets
            for key, preset in _identity_presets().items():
                name = preset.get("name", key)
                tagline = preset.get("tagline", "")
                self._option_button(
                    name, lambda k=key: self._choose("tactics", k), tagline)
            self._ask_him("tactics", "How would you want to play?")
        except Exception as e:
            self._set_prompt(f"Error loading tactics: {e}")

    def _stage_lines(self):
        self._set_prompt("Who sets the lines?")
        self._clear_options()
        self._option_button("I set the lines. You run the bench.",
                            lambda: self._choose("lines", "gm"))
        self._option_button("The bench is yours.",
                            lambda: self._choose("lines", "coach"))

    def _stage_tactics_own(self):
        self._set_prompt("Who decides the tactics?")
        self._clear_options()
        self._option_button("I set the tactical direction.",
                            lambda: self._choose("tactics_own", "gm"))
        self._option_button("Your systems, your call.",
                            lambda: self._choose("tactics_own", "coach"))

    def _stage_deployer(self):
        self._set_prompt(
            "You've taken both from him. What do you say?")
        self._clear_options()
        try:
            _DEPLOYER_OPTIONS = _helpers._DEPLOYER_OPTIONS
            for key, label, full in _DEPLOYER_OPTIONS:
                self._option_button(
                    label, lambda k=key: self._choose("deployer", k), full)
        except Exception as e:
            self._set_prompt(f"Error loading options: {e}")

    def _stage_closing(self):
        try:
            build_mandate = _helpers.build_mandate
            mandate_summary_lines = _helpers.mandate_summary_lines
            _identity_presets = _helpers._identity_presets
            _closing_line = _helpers._closing_line
            # _season_label never existed in helpers and build_mandate
            # does not live in coach_season_meeting; both imports
            # killed the closing stage (beta11 lane F). Season label
            # is derived locally instead.
        except ImportError:
            self._set_prompt("Error loading mandate builder.")
            return

        def _season_label(gm):
            year = getattr(gm, "season_year", None)
            if not year:
                date = getattr(gm, "current_date", None)
                year = getattr(date, "year", None)
            return f"{year}-{str(year + 1)[-2:]}" if year else ""

        mandate = safe_call(
            lambda: build_mandate(
                self.team, self.draft,
                safe_call(lambda: _season_label(self._gm()), "", context="season_meeting/_stage_closing")), context="season_meeting/_stage_closing")
        if not self.draft.get("closing_logged"):
            self._log("coach", safe_call(
                lambda: _closing_line(
                    self.coach,
                    not self.draft.get("misaligned", False), self._rng),
                "Let's get to work.", context="season_meeting/_stage_closing"))
            self.draft["closing_logged"] = True
            self._persist()
            self._render_transcript()

        self._set_prompt(
            "This is what you've agreed.")
        self._clear_options()

        try:
            presets = _identity_presets()
            summary = "\n".join(
                "• " + ln
                for ln in mandate_summary_lines(mandate or {}, presets))
        except Exception:
            summary = "Agreement details unavailable."

        sum_lbl = QLabel(summary or "No mandate details.")
        sum_lbl.setWordWrap(True)
        style_text(sum_lbl, "text", 14)
        self._options_layout.addWidget(sum_lbl)
        self._option_button("Shake on it",
                            lambda: self._seal(mandate))

    def _render_done(self):
        self._set_prompt("What you agreed for the season")
        self._clear_options()
        try:
            mandate_summary_lines = _helpers.mandate_summary_lines
            _identity_presets = _helpers._identity_presets
            mandate = getattr(self.team, "season_mandate", None) or {}
            presets = _identity_presets()
            summary = "\n".join(
                "• " + ln
                for ln in mandate_summary_lines(mandate, presets))
        except Exception:
            summary = "No mandate on file."

        sum_lbl = QLabel(summary or "No mandate on file.")
        sum_lbl.setWordWrap(True)
        style_text(sum_lbl, "text", 14)
        self._options_layout.addWidget(sum_lbl)
        self._option_button("Back to Home",
                            lambda: self._navigate("hub"))

    def _navigate(self, name):
        fn = getattr(self.main_window, "show_screen", None)
        if callable(fn):
            try:
                fn(name)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # choices
    # ------------------------------------------------------------------
    def _advance_to(self, stage):
        self.draft["stage"] = stage
        try:
            # R18: getattr missing -> ImportError (not AttributeError), so the
            # surrounding `except ImportError` keeps its exact old behavior
            # (_stage_prompt was never a module-level name; this always
            # fell through).
            try:
                _sp = _helpers._stage_prompt
            except AttributeError as _e:
                raise ImportError(str(_e))
            prompt = _sp(stage)
            if prompt:
                self._log("sys", prompt)
        except ImportError:
            pass
        self._persist()
        self._render_all()

    def _gm_line(self, stage, key):
        # Human dialogue, never raw choice keys: the transcript read
        # "Here's what I expect: win_cup." / "We'll play:
        # chaos_pressure." (PD-10 meeting dialogue film proof).
        try:
            helpers = _helpers
            exp = helpers._EXPECT_LABELS.get(key, (key, ""))[0]
            rook = helpers._ROOKIE_LABELS.get(key, (key, ""))[0]
            preset = helpers._identity_presets().get(key) or {}
            ident = preset.get("name", key)
            deployer = {k: full for k, _label, full
                        in helpers._DEPLOYER_OPTIONS}.get(key, "")
        except Exception:
            exp = rook = ident = str(key)
            deployer = ""
        lines = {
            "opening": "Let's talk about the season.",
            "expectations": f"Here's what I expect: {exp.lower()}.",
            "rookies": f"On rookies: {rook.lower()}.",
            "tactics": f"We'll play {ident}.",
            "lines": "I'll set the lines. You run the bench."
                     if key == "gm" else "The bench is yours.",
            "tactics_own": "I'll set the tactical direction."
                           if key == "gm" else "Your systems, your call.",
            "deployer": deployer or "Let's be clear about roles.",
        }
        return lines.get(stage, "")

    def _choose(self, stage, key):
        """GM picks -> coach reacts -> next beat."""
        if stage != self.draft.get("stage"):
            return  # stale click
        from mp_routes import HOST_ONLY_TEXT, is_mp_client
        if is_mp_client(self.game):
            self._set_prompt(HOST_ONLY_TEXT)
            return

        try:
            _expectation_reaction = _helpers._expectation_reaction
            _rookie_reaction = _helpers._rookie_reaction
            _tactics_reaction = _helpers._tactics_reaction
            _lines_reaction = _helpers._lines_reaction
            _tactics_owner_reaction = _helpers._tactics_owner_reaction
            _deployer_reaction = _helpers._deployer_reaction
            apply_trust_delta = _helpers.apply_trust_delta
            # coach_assessment lives in helpers, NOT coach_season_meeting:
            # importing it from the engine module raised ImportError on
            # every click and the silent return made every meeting
            # option a dead button -- the blocker could only be cleared
            # by auto-resolve (beta11 lane F, S1).
            coach_assessment = _helpers.coach_assessment
        except ImportError as e:
            self._set_prompt(f"Meeting system unavailable: {e}")
            return

        import room_talk
        said = {k: label for k, label, _l in room_talk.options(self.team)} \
            if stage == "room" else {}
        gm_line = said.get(key) or self._gm_line(stage, key)
        if gm_line:
            self._log("gm", gm_line)

        text, delta, note, misaligned = "", 0, "", False
        nxt = None

        if stage == "opening":
            nxt = "expectations"
        elif stage == "expectations":
            assessed = self.draft.get("coach_assessment") or safe_call(
                lambda: coach_assessment(self.team, self.coach), "", context="season_meeting/_choose")
            self.draft["coach_assessment"] = assessed
            self.draft["choices"]["expectation"] = key
            text, delta, note, misaligned = safe_call(
                lambda: _expectation_reaction(
                    self.team, self.coach, key, assessed, self._rng),
                ("", 0, "", False), context="season_meeting/_choose")
            nxt = "rookies"
        elif stage == "rookies":
            self.draft["choices"]["rookie_stance"] = key
            exp = self.draft["choices"].get("expectation", "playoffs")
            text, delta, note = safe_call(
                lambda: _rookie_reaction(
                    self.team, self.coach, key, exp, self._rng)[:3],
                ("", 0, ""), context="season_meeting/_choose")
            nxt = "room" if self._trouble() else "tactics"
        elif stage == "room":
            self.draft["room_done"] = True
            text, delta, note = safe_call(
                lambda: room_talk.settle(
                    self.team, self.coach, key,
                    getattr(self._gm(), "current_date", None), trust=False),
                ("", 0, ""), context="season_meeting/_choose")
            nxt = "tactics"
        elif stage == "tactics":
            self.draft["choices"]["tactical_approach"] = key
            text, delta, note = safe_call(
                lambda: _tactics_reaction(
                    self.team, self.coach, key, self._rng)[:3],
                ("", 0, ""), context="season_meeting/_choose")
            nxt = "lines"
        elif stage == "lines":
            self.draft["choices"]["lines_owner"] = key
            text, delta, note = safe_call(
                lambda: _lines_reaction(
                    self.team, self.coach, key, self._rng)[:3],
                ("", 0, ""), context="season_meeting/_choose")
            nxt = "tactics_own"
        elif stage == "tactics_own":
            self.draft["choices"]["tactics_owner"] = key
            text, delta, note = safe_call(
                lambda: _tactics_owner_reaction(
                    self.team, self.coach, key, self._rng)[:3],
                ("", 0, ""), context="season_meeting/_choose")
            ch = self.draft["choices"]
            if ch.get("lines_owner") == "gm" and ch.get("tactics_owner") == "gm":
                nxt = "deployer"
            else:
                nxt = "closing"
        elif stage == "deployer":
            self.draft["deployer_choice"] = key
            res = safe_call(
                lambda: _deployer_reaction(
                    self.team, self.coach, key, self._rng),
                ("", 0, "", "", False), context="season_meeting/_choose")
            text, delta, note, deployer_note, misaligned = res
            self.draft["deployer_note"] = deployer_note
            nxt = "closing"

        if delta:
            apply_trust_delta(self.coach, delta)
        if text:
            self._log("coach", text,
                      trust_delta=delta if delta else None)
        if note:
            self.draft["notes"].append(note)
        if misaligned:
            self.draft["misaligned"] = True
        self._persist()

        if nxt:
            self._advance_to(nxt)

    def _seal(self, mandate):
        try:
            _finalize_meeting = _helpers._finalize_meeting
            ok = safe_call(lambda: _finalize_meeting(self.team, mandate), False, context="season_meeting/_seal")
        except ImportError:
            ok = False
            # Fallback: store mandate directly
            try:
                from coach_season_meeting import store_mandate
                ok = bool(safe_call(lambda: store_mandate(
                    self.team, mandate or {}), False, context="season_meeting/_seal"))
            except ImportError:
                pass

        if not ok:
            # Never mark done on a failed seal: the pending blocker
            # is still armed and the GM must be able to retry.
            self._set_prompt(
                "Sealing failed. The meeting is still open. "
                "Try shaking on it again.")
            return
        self.draft = {"stage": "done",
                      "log": self.draft.get("log", []),
                      "choices": {}, "notes": []}
        self.draft["log"].append(
            {"speaker": "sys", "text": "You shook on it.",
             "trust": None})
        try:
            if hasattr(self.team, "season_meeting_draft"):
                delattr(self.team, "season_meeting_draft")
        except Exception:
            pass
        # Do NOT _persist() the done draft: it survived in the save
        # and refresh() reloaded stage=done forever, so next
        # season's re-armed meeting could never be held in the UI.
        self._render_all()

    def refresh(self):
        # Re-render on return; draft persists on team, so reload it in
        # case it was edited elsewhere while this screen was parked.
        try:
            self.team = self._user_team()
            try:
                from coach_season_meeting import is_meeting_pending
                sealed = (self.draft.get("stage") == "done"
                          and not is_meeting_pending(self.team))
            except Exception:
                sealed = False
            if sealed:
                # Just sealed: show the agreement. Loading a new draft here
                # would reopen the talk and pay its trust effects again.
                self._render_all()
                return
            self._load_draft()
            # Re-arm: a pending meeting with a stale/done draft (new
            # season, new coach) starts fresh instead of showing the
            # old sealed agreement while advance stays blocked.
            try:
                from coach_season_meeting import is_meeting_pending
                pending = bool(is_meeting_pending(self.team))
            except Exception:
                pending = False
            if pending and (self.draft.get("stage") == "done"
                            or not self.draft.get("opened")):
                self.draft = {}
                self._persist()
                self._init_meeting()
                return
            if self.coach is None:
                self._init_meeting()
                return
            self._render_chips()
            self._render_all()
        except Exception:
            pass
