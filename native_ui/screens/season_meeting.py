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
import importlib  # R18: deferred Tk-module imports use importlib.import_module
from PySide6.QtCore import Qt

from .base import BaseScreen, clear_layout
from native_ui.safe import safe_call
from native_ui.theme import TOKENS, style_text


class SeasonMeetingScreen(BaseScreen):
    """Qt port of the Tkinter SeasonMeetingView."""

    title = "Season Meeting"

    STAGES = ["opening", "expectations", "rookies", "tactics",
              "lines", "tactics_own", "deployer", "closing", "done"]

    def __init__(self, game, main_window, parent=None):
        self._transcript_layout = None
        self._transcript_inner = None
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
        "rookies": "Rookies", "tactics": "Tactical identity",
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
        header = QLabel("SEASON MEETING")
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

        sub = QLabel("Sit down with your head coach and agree on the season.")
        style_text(sub, "muted", 13)
        sub.setWordWrap(True)
        col.addWidget(sub)
        # Coach ambition / style / tendency / youth / mood chips
        # (Tk header parity; _personality_chips had no native
        # consumer, so the meeting hid who you were negotiating with).
        self._chips_lbl = QLabel("")
        self._chips_lbl.setWordWrap(True)
        style_text(self._chips_lbl, "accent_light", 12, 700)
        col.addWidget(self._chips_lbl)
        self._render_chips()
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
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setMinimumHeight(110)
        self._transcript_scroll = scroll
        self._transcript_inner = QWidget()
        self._transcript_layout = QVBoxLayout(self._transcript_inner)
        self._transcript_layout.setContentsMargins(2, 4, 8, 4)
        self._transcript_layout.setSpacing(8)
        # Stretch FIRST: conversation anchors to the bottom of its
        # area, just above the prompt (chat-style), instead of a
        # few lines at the top and a void under them.
        self._transcript_layout.addStretch()
        scroll.setWidget(self._transcript_inner)
        col.addWidget(scroll, 1)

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
        title = QLabel("CLUB CONTEXT")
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
            head = QLabel(str(panel_title).upper())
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
                    f" border-left: 3px solid {hue};"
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
            _get_head_coach = importlib.import_module("native_ui.screens.season_meeting_helpers")._get_head_coach
            _coach_name = importlib.import_module("native_ui.screens.season_meeting_helpers")._coach_name
            _board_expectation = importlib.import_module("native_ui.screens.season_meeting_helpers")._board_expectation
            _meeting_reason = importlib.import_module("native_ui.screens.season_meeting_helpers")._meeting_reason
            _opening_line = importlib.import_module("native_ui.screens.season_meeting_helpers")._opening_line
            coach_assessment = importlib.import_module("native_ui.screens.season_meeting_helpers").coach_assessment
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
        lbl = getattr(self, "_chips_lbl", None)
        if lbl is None:
            return
        try:
            chips = importlib.import_module(
                "native_ui.screens.season_meeting_helpers"
            )._personality_chips(self.coach) if self.coach else []
        except Exception:
            chips = []
        lbl.setText("   ·   ".join(f"{k}: {v}" for k, v in chips))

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
        if not self._transcript_layout:
            return
        # Clear, then re-add the top stretch (bottom-anchored).
        clear_layout(self._transcript_layout)
        self._transcript_layout.addStretch()

        coach_name = safe_call(lambda: self._coach_name(), "Coach", context="season_meeting/_render_transcript")
        for entry in self.draft.get("log", []):
            speaker = entry.get("speaker", "")
            text = entry.get("text", "")
            if speaker == "coach":
                prefix, color = f"{coach_name}:", TOKENS["accent_light"]
            elif speaker == "gm":
                prefix, color = "You:", TOKENS["gold"]
            else:
                prefix, color = "", TOKENS["muted"]

            lbl = QLabel()
            if prefix:
                lbl.setText(f'<b style="color:{color};">{prefix}</b> {text}')
            else:
                lbl.setText(f'<i style="color:{color};">{text}</i>')
            lbl.setTextFormat(Qt.RichText)
            lbl.setWordWrap(True)
            lbl.setMaximumWidth(1024)
            style_text(lbl, "text", 14, None, extra="padding: 4px 0;")
            self._transcript_layout.addWidget(lbl)
        # Latest line in view as the meeting grows.
        scroll = getattr(self, "_transcript_scroll", None)
        if scroll is not None:
            from PySide6.QtCore import QTimer
            bar = scroll.verticalScrollBar()
            QTimer.singleShot(0, lambda: bar.setValue(bar.maximum()))

    def _coach_name(self):
        try:
            _coach_name = importlib.import_module("native_ui.screens.season_meeting_helpers")._coach_name
            _get_head_coach = importlib.import_module("native_ui.screens.season_meeting_helpers")._get_head_coach
            coach = _get_head_coach(self.team)
            return _coach_name(coach) or "Coach"
        except Exception:
            return "Coach"

    def _render_stage(self):
        stage = self.draft.get("stage", "opening")
        step = getattr(self, "_step_lbl", None)
        if step is not None:
            beats = [s for s in self.STAGES if s != "done"]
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
        names = {
            "expectation": "Expectation", "rookie_stance": "Rookies",
            "tactical_approach": "Identity",
            "lines_owner": "Lineup card",
            "tactics_owner": "Systems",
        }
        bits = []
        assessed = self.draft.get("coach_assessment")
        if assessed:
            bits.append(f"Coach's read: {str(assessed).replace('_', ' ')}")
        for key, label in names.items():
            if ch.get(key):
                bits.append(
                    f"{label}: {str(ch[key]).replace('_', ' ')}")
        lbl.setText("   ·   ".join(bits))
        lbl.setVisible(bool(bits))

    def _clear_options(self):
        if not self._options_layout:
            return
        clear_layout(self._options_layout)

    def _option_button(self, label, callback):
        btn = QPushButton(label)
        btn.setObjectName("primary-btn")
        btn.setMinimumHeight(42)
        style_text(btn, None, None, None, extra="text-align: left; padding: 10px 14px;")
        # clicked(checked) must not reach the callback: stage
        # lambdas capture their key as a default arg
        # (lambda r=rung: ...), and the signal's False overwrote
        # it -- every meeting choice recorded False ("Season
        # expectation: False" on the closing screen, filmed
        # 2026-12-29).
        btn.clicked.connect(lambda _checked=False, cb=callback: cb())
        self._options_layout.addWidget(btn)
        return btn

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
            "Set the season expectation. The menu is built from your "
            "roster's strength and the board's mandate.")
        self._clear_options()
        try:
            _EXPECT_LABELS = importlib.import_module("native_ui.screens.season_meeting_helpers")._EXPECT_LABELS
            expectation_options = importlib.import_module("native_ui.screens.season_meeting_helpers").expectation_options
            # (beta11 lane F: a dead `from coach_season_meeting import
            # coach_assessment` here raised ImportError -- that name
            # lives in season_meeting_helpers -- and killed the whole
            # expectations stage. Removed; it was never used.)
            # expected_pace may not exist; use default
            pace = {}
            try:
                expected_pace = importlib.import_module("native_ui.screens.season_meeting_helpers").expected_pace
                pace = expected_pace()
            except ImportError:
                pass
            for rung in expectation_options(self.team, self._board_exp):
                label, desc = _EXPECT_LABELS.get(rung, (rung, ""))
                p = pace.get(rung, 0.55) if pace else 0.55
                self._option_button(
                    f"{label} -- {desc}  (~{p:.3f} pace)",
                    lambda r=rung: self._choose("expectations", r))
        except Exception as e:
            self._set_prompt(f"Error loading expectations: {e}")

    def _stage_rookies(self):
        self._set_prompt("Set the rookie playing-time stance.")
        self._clear_options()
        try:
            _ROOKIE_LABELS = importlib.import_module("native_ui.screens.season_meeting_helpers")._ROOKIE_LABELS
            for key in ("heavy", "earned", "sheltered", "none"):
                label, desc = _ROOKIE_LABELS.get(key, (key, ""))
                self._option_button(
                    f"{label} -- {desc}",
                    lambda k=key: self._choose("rookies", k))
        except Exception as e:
            self._set_prompt(f"Error loading rookie options: {e}")

    def _stage_tactics(self):
        self._set_prompt(
            "Pick the tactical identity. The coach reacts to how well it "
            "fits the way he coaches.")
        self._clear_options()
        try:
            _identity_presets = importlib.import_module("native_ui.screens.season_meeting_helpers")._identity_presets
            for key, preset in _identity_presets().items():
                name = preset.get("name", key)
                tagline = preset.get("tagline", "")
                label = f"{name} -- {tagline}" if tagline else name
                self._option_button(
                    label, lambda k=key: self._choose("tactics", k))
        except Exception as e:
            self._set_prompt(f"Error loading tactics: {e}")

    def _stage_lines(self):
        self._set_prompt("Who owns the lineup card?")
        self._clear_options()
        self._option_button("I set the lines -- you deploy them.",
                            lambda: self._choose("lines", "gm"))
        self._option_button("The bench is yours.",
                            lambda: self._choose("lines", "coach"))

    def _stage_tactics_own(self):
        self._set_prompt("Who owns the systems?")
        self._clear_options()
        self._option_button("I set the tactical direction.",
                            lambda: self._choose("tactics_own", "gm"))
        self._option_button("Your systems, your call.",
                            lambda: self._choose("tactics_own", "coach"))

    def _stage_deployer(self):
        self._set_prompt(
            "He's deploying your vision this year. Address it directly -- "
            "this beat is mandatory.")
        self._clear_options()
        try:
            _DEPLOYER_OPTIONS = importlib.import_module("native_ui.screens.season_meeting_helpers")._DEPLOYER_OPTIONS
            for key, label, full in _DEPLOYER_OPTIONS:
                self._option_button(
                    f'{label}: "{full}"',
                    lambda k=key: self._choose("deployer", k))
        except Exception as e:
            self._set_prompt(f"Error loading options: {e}")

    def _stage_closing(self):
        try:
            build_mandate = importlib.import_module("native_ui.screens.season_meeting_helpers").build_mandate
            mandate_summary_lines = importlib.import_module("native_ui.screens.season_meeting_helpers").mandate_summary_lines
            _identity_presets = importlib.import_module("native_ui.screens.season_meeting_helpers")._identity_presets
            _closing_line = importlib.import_module("native_ui.screens.season_meeting_helpers")._closing_line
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
            "The agreement, as it stands. Seal it and the season begins.")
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
        style_text(sum_lbl, "muted", 12)
        self._options_layout.addWidget(sum_lbl)
        self._option_button("Seal the agreement.",
                            lambda: self._seal(mandate))

    def _render_done(self):
        self._set_prompt("Meeting complete -- sealed agreement:")
        self._clear_options()
        try:
            mandate_summary_lines = importlib.import_module("native_ui.screens.season_meeting_helpers").mandate_summary_lines
            _identity_presets = importlib.import_module("native_ui.screens.season_meeting_helpers")._identity_presets
            mandate = getattr(self.team, "season_mandate", None) or {}
            presets = _identity_presets()
            summary = "\n".join(
                "• " + ln
                for ln in mandate_summary_lines(mandate, presets))
        except Exception:
            summary = "No mandate on file."

        sum_lbl = QLabel(summary or "No mandate on file.")
        sum_lbl.setWordWrap(True)
        style_text(sum_lbl, "muted", 12)
        self._options_layout.addWidget(sum_lbl)
        self._option_button("Back to the hub.",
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
                _sp = importlib.import_module("native_ui.screens.season_meeting_helpers")._stage_prompt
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
            helpers = importlib.import_module(
                "native_ui.screens.season_meeting_helpers")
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
            "lines": "I'll set the lines -- you deploy them."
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
            _expectation_reaction = importlib.import_module("native_ui.screens.season_meeting_helpers")._expectation_reaction
            _rookie_reaction = importlib.import_module("native_ui.screens.season_meeting_helpers")._rookie_reaction
            _tactics_reaction = importlib.import_module("native_ui.screens.season_meeting_helpers")._tactics_reaction
            _lines_reaction = importlib.import_module("native_ui.screens.season_meeting_helpers")._lines_reaction
            _tactics_owner_reaction = importlib.import_module("native_ui.screens.season_meeting_helpers")._tactics_owner_reaction
            _deployer_reaction = importlib.import_module("native_ui.screens.season_meeting_helpers")._deployer_reaction
            apply_trust_delta = importlib.import_module("native_ui.screens.season_meeting_helpers").apply_trust_delta
            # coach_assessment lives in helpers, NOT coach_season_meeting:
            # importing it from the engine module raised ImportError on
            # every click and the silent return made every meeting
            # option a dead button -- the blocker could only be cleared
            # by auto-resolve (beta11 lane F, S1).
            coach_assessment = importlib.import_module("native_ui.screens.season_meeting_helpers").coach_assessment
        except ImportError as e:
            self._set_prompt(f"Meeting system unavailable: {e}")
            return

        gm_line = self._gm_line(stage, key)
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
            self._log("sys", note)
        if misaligned:
            self.draft["misaligned"] = True
        self._persist()

        if nxt:
            self._advance_to(nxt)

    def _seal(self, mandate):
        try:
            _finalize_meeting = importlib.import_module("native_ui.screens.season_meeting_helpers")._finalize_meeting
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
                "Sealing failed -- the meeting is still open. "
                "Try sealing again.")
            return
        self.draft = {"stage": "done",
                      "log": self.draft.get("log", []),
                      "choices": {}, "notes": []}
        self.draft["log"].append(
            {"speaker": "sys", "text": "Agreement sealed.",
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
