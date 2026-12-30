"""Media Center screen: native Qt port.

Ports main.py media_center_window.MediaCenterView (held back from the
Sept 27 merge; web-ui only had references in news.py).

Sections:
  - Journalists: media_engine reporters with relationship descriptors
  - Press conferences: pending media events as interactive cards
    (Handle Interview / Skip / Auto-Handle) backed by the real MediaSystem
  - Narratives & beefs: league.media_narratives, coach_media_beefs
  - Fines ledger: league.media_fines (same source as the fines tab)

Interactive features (Team F):
  - Engagement slider: DISABLED / MINIMAL / STANDARD / FULL, session-only
    (MediaSystem.engagement_level is not serialized by save_load_system,
    so it resets to DISABLED on load).
  - InterviewView (QDialog): open a media event, see the questions, pick
    one of 6 response styles with a live answer preview, then give the
    interview or skip it. Resolution flows through the real
    MediaSystem.handle_media_response.

Game data used (all real):
  - media_system.MediaSystem on the game manager: pending events,
    engagement level, gm_reputation, journalist relationships, morale
  - media_engine: ensure_media_state, reporters_for, Reporter
  - league.media_narratives, league.coach_media_beefs, league.media_fines

Backend quirk this file works around (media_system.py is owned by another
team and intentionally not touched): MediaSystem.handle_media_response and
_apply_media_consequences are dict-shaped only (they do
``event['status'] = ...`` / ``event.get(...)``), but pending_events holds
MediaEvent dataclasses, so the backend call raises before applying any
consequences. _resolve_event catches that and applies the identical
consequence math via the normalized view, so responses genuinely move
gm_reputation, journalist relationships and morale. Flagged for the
media_system owner to fix at the source.
"""
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFrame, QGroupBox, QHBoxLayout, QLabel,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QRadioButton,
    QScrollArea, QSlider, QTabWidget, QTableWidget, QTableWidgetItem,
    QTextEdit, QVBoxLayout, QWidget,
)
import importlib  # R18: deferred Tk-module imports use importlib.import_module
                  # (invisible to PyInstaller's static analysis).
from PySide6.QtCore import Qt

from ..dialogs import modal as _modal
from .base import (BaseScreen, bar_panel, clear_layout, people_panel,
                   soul_hero, team_accent, user_team, _ovr)
from .stats import fit_table_weights
from native_ui.safe import safe_call
from native_ui.theme import style_text


def _resolve_gm(game):
    return safe_call(lambda: getattr(game, "game_manager", None), context="media_center/resolve_gm") or game


def _media_system(gm):
    """Resolve (or lazily create) the MediaSystem for this game manager."""
    ms = safe_call(lambda: getattr(gm, "media_system", None), context="media_center/resolve_media_system")
    if ms is not None:
        return ms
    try:
        import media_system as _msys
        ms = _msys.MediaSystem(gm)
        try:
            gm.media_system = ms
        except Exception:
            pass
        return ms
    except Exception:
        return None


def _engagement_levels():
    import media_system as _msys
    return [
        _msys.MediaEngagementLevel.DISABLED,
        _msys.MediaEngagementLevel.MINIMAL,
        _msys.MediaEngagementLevel.STANDARD,
        _msys.MediaEngagementLevel.FULL,
    ]


_ENGAGEMENT_DESCRIPTIONS = {
    "Disabled": "Media system disabled. Focus on pure hockey management!",
    "Minimal": "Minimal coverage. Major events only (trades, big signings).",
    "Standard": "Standard coverage. Pre/post-game interviews included.",
    "Full Immersion": "Full immersion. Complete storyline experience!",
}

# Response styles offered in the interview dialog, ported from mainline
# media_center_window.InterviewView.
_RESPONSE_STYLES = [
    ("professional", "Professional",
     "Balanced, diplomatic responses"),
    ("supportive", "Supportive",
     "Back your players and organization"),
    ("confident", "Confident",
     "Express strong confidence in team direction"),
    ("diplomatic", "Diplomatic",
     "Avoid controversy, redirect questions"),
    ("honest", "Brutally Honest",
     "Tell it like it is, consequences be damned"),
    ("dismissive", "Dismissive",
     "Short answers, show irritation"),
]

# Sample answers per style, ported from mainline InterviewView
# (what the preview pane shows before the user commits).
_SAMPLE_RESPONSES = {
    "professional": [
        "We're focused on continuing to improve as a team.",
        "I have confidence in our players and our system.",
        "We'll evaluate our options and make the best decisions for "
        "the organization.",
    ],
    "supportive": [
        "I couldn't be prouder of how our guys competed tonight.",
        "This group has tremendous character and we believe in them.",
        "Our players give everything they have every single night.",
    ],
    "confident": [
        "We know exactly where we're headed and we're excited about it.",
        "This team has what it takes to compete at the highest level.",
        "We're building something special here.",
    ],
    "diplomatic": [
        "That's something we'll discuss internally.",
        "Our focus remains on the next game and getting better each day.",
        "We prefer to keep those conversations private.",
    ],
    "honest": [
        "Look, we didn't execute tonight and that's on everyone.",
        "Some tough decisions need to be made if we want to win.",
        "The results speak for themselves - we need to be better.",
    ],
    "dismissive": [
        "Next question.",
        "We've addressed this already.",
        "I'm not getting into that.",
    ],
}

_IMPACT_MESSAGES = {
    "low": "Your response was noted by the media.",
    "medium": "Your response will be discussed in tomorrow's coverage.",
    "high": "Your response is making headlines across the hockey world.",
}


def _is_completed(event):
    """True when the backend already considers this event resolved."""
    if event is None:
        return True
    if isinstance(event, dict):
        return (event.get("status") == "completed"
                or bool(event.get("completed")))
    return bool(safe_call(lambda: getattr(event, "completed", False), False, context="media_center/event_completed"))


def _mark_completed(event, response_choice):
    """Force-complete an event on either backend shape."""
    if isinstance(event, dict):
        try:
            event["status"] = "completed"
            event["response"] = response_choice
        except Exception:
            pass
    else:
        try:
            event.completed = True
        except Exception:
            pass
        try:
            event.response = response_choice
        except Exception:
            pass


class InterviewView(QDialog):
    """Interactive interview for a media event (native port of mainline
    InterviewView).

    Shows the journalist context, the questions, six response styles with
    a live answer preview, and Give Interview / Skip / Cancel actions.
    """

    def __init__(self, screen, event, view=None, parent=None):
        super().__init__(parent)
        self._screen = screen
        self._event = event
        self._view = (view if view is not None
                      else screen._event_view(event))
        self.setWindowTitle("Media Interview")
        self.setMinimumWidth(560)
        self.setMinimumHeight(520)
        self._radios = []
        self._build()
        self._refresh_preview()
        self.set_response_style("professional")

    # -- public API (also used by tests) ---------------------------------
    def response_styles(self):
        return list(_RESPONSE_STYLES)

    def current_style(self):
        for value, _rb in self._radios:
            if _rb.isChecked():
                return value
        return "professional"

    def set_response_style(self, value):
        for v, rb in self._radios:
            rb.setChecked(v == value)
        self._refresh_preview()

    def preview_for(self, style):
        questions = self._view.get("questions") or []
        samples = _SAMPLE_RESPONSES.get(
            style, _SAMPLE_RESPONSES["professional"])
        if not questions:
            return (f"Response Style: {style.title()}\n\n"
                    f"{samples[0]}")
        lines = [f"Response Style: {style.title()}", "=" * 40, ""]
        for i, q in enumerate(questions, 1):
            lines.append(f"Q{i}: {q}")
            lines.append("")
            lines.append(f"A{i}: {samples[min(i - 1, len(samples) - 1)]}")
            lines.append("")
            lines.append("-" * 40)
            lines.append("")
        return "\n".join(lines)

    def current_preview_text(self):
        return self._preview.toPlainText()

    # -- construction -----------------------------------------------------
    def _build(self):
        layout = QVBoxLayout(self)
        view = self._view

        journalist = view.get("journalist")
        if journalist is not None:
            name = getattr(journalist, "name", "?")
            outlet = getattr(journalist, "outlet", "?")
            jtype = safe_call(
                lambda: journalist.type.value, "?",
                              context="media_center/dialog_journalist_type")
            header = QLabel(f"{name} ({outlet}) — {jtype}")
            style_text(header, None, 14, "bold")
            layout.addWidget(header)
            rel = safe_call(lambda: int(getattr(journalist, "relationship", 0)),
                        0,
                            context="media_center/dialog_journalist_relationship")
            rel_lbl = QLabel(f"Relationship: {rel:+d}")
            style_text(rel_lbl, "muted2")
            layout.addWidget(rel_lbl)

        ctx = self._screen._event_context(view)
        if ctx:
            ctx_lbl = QLabel(ctx)
            style_text(ctx_lbl, "muted2", None, None, italic=True)
            ctx_lbl.setWordWrap(True)
            layout.addWidget(ctx_lbl)

        q_lbl = QLabel("Interview Questions")
        style_text(q_lbl, None, None, "bold")
        layout.addWidget(q_lbl)
        self._questions = QTextEdit()
        self._questions.setReadOnly(True)
        questions = view.get("questions") or []
        self._questions.setPlainText(
            "\n\n".join(f"Q{i}: {q}" for i, q in enumerate(questions, 1))
            or "No questions available.")
        self._questions.setMaximumHeight(140)
        layout.addWidget(self._questions)

        style_box = QGroupBox("Choose Your Response Style")
        style_layout = QVBoxLayout(style_box)
        for value, label, desc in _RESPONSE_STYLES:
            row = QWidget()
            row_l = QHBoxLayout(row)
            row_l.setContentsMargins(0, 0, 0, 0)
            rb = QRadioButton(label)
            rb.setToolTip(desc)
            rb.toggled.connect(
                lambda checked, _rb=rb: self._on_radio_toggled(_rb,
                                                               checked))
            self._radios.append((value, rb))
            row_l.addWidget(rb)
            desc_lbl = QLabel(f"— {desc}")
            style_text(desc_lbl, "muted2", 11)
            row_l.addWidget(desc_lbl, 1)
            style_layout.addWidget(row)
        layout.addWidget(style_box)

        pv_lbl = QLabel("Answer Preview")
        style_text(pv_lbl, None, None, "bold")
        layout.addWidget(pv_lbl)
        self._preview = QTextEdit()
        self._preview.setReadOnly(True)
        self._preview.setMaximumHeight(150)
        layout.addWidget(self._preview)

        btn_row = QHBoxLayout()
        self._preview_btn = QPushButton("Preview Answers")
        self._preview_btn.clicked.connect(self._refresh_preview)
        btn_row.addWidget(self._preview_btn)
        btn_row.addStretch(1)
        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self._cancel_btn)
        if view.get("optional"):
            self._skip_btn = QPushButton("Skip Interview")
            self._skip_btn.clicked.connect(self._on_skip)
            btn_row.addWidget(self._skip_btn)
        else:
            self._skip_btn = None
        self._give_btn = QPushButton("Give Interview")
        self._give_btn.setDefault(True)
        self._give_btn.clicked.connect(self._on_give)
        btn_row.addWidget(self._give_btn)
        layout.addLayout(btn_row)

    def _on_radio_toggled(self, rb, checked):
        if checked:
            for _v, other in self._radios:
                if other is not rb and other.isChecked():
                    other.setChecked(False)
            self._refresh_preview()

    def _refresh_preview(self):
        self._preview.setPlainText(self.preview_for(self.current_style()))

    def _on_give(self):
        style = self.current_style()
        completed = self._screen._resolve_event(self._event, style)
        if completed:
            impact = self._view.get("impact_level", "low")
            _modal.information(
                self, "Interview Complete",
                "Interview completed successfully!\n\n"
                f"{_IMPACT_MESSAGES.get(impact, _IMPACT_MESSAGES['low'])}")
        else:
            _modal.information(
                self, "Interview Not Completed",
                "The interview could not be completed (no media system "
                "available or the event is no longer pending).")
        self.accept()

    def _on_skip(self):
        self._screen._skip_event(self._event)
        self.accept()


# Alias: the task names this feature InterviewView; InterviewDialog is the
# Qt-idiomatic name for the same modal window.
InterviewDialog = InterviewView



def journalist_row(r):
    """(name, outlet, style, specialty, relationship) from stored
    fields only. MediaSystem journalists carry type (Supportive/
    Neutral/Critical/Sensationalist), specialty and relationship on
    a -10..+10 scale; media_engine beat Reporters carry archetype
    (stirrer/loyalist/neutral), market and credibility/fan approval.
    Tour-2: the old code read style/bias (absent -> '—' for all)
    and judged -10..+10 relationships on a 0-100 scale (all
    'Hostile')."""
    name = str(getattr(r, "name", r))
    outlet = str(getattr(r, "outlet", None)
                 or getattr(r, "publication", None)
                 or getattr(r, "market", None) or "—")
    jtype = getattr(r, "type", None)
    style = (getattr(jtype, "value", None) or getattr(r, "style", None)
             or getattr(r, "bias", None)
             or (str(getattr(r, "archetype")).title()
                 if getattr(r, "archetype", None) else None) or "—")
    specialty = str(getattr(r, "specialty", None)
                    or getattr(r, "beat", None) or "—")
    rel = getattr(r, "relationship", getattr(r, "rapport", None))
    if rel is not None:
        relationship = MediaCenterScreen._relationship_descriptor(rel)
    elif getattr(r, "archetype", None):
        # Beat reporter: no stored relationship; label the standing
        # implied by the stored archetype + credibility, as such.
        arch = str(r.archetype).lower()
        word = {"loyalist": "Friendly", "neutral": "Neutral",
                "stirrer": "Adversarial"}.get(arch, "Neutral")
        cred = getattr(r, "credibility", None)
        relationship = word + (f" · cred {cred:.0f}"
                               if isinstance(cred, (int, float)) else "")
    else:
        relationship = "—"
    return name, outlet, str(style), specialty, relationship


class MediaCenterScreen(BaseScreen):
    title = "Media Center"

    def _build_body(self):
        self._hero_host = QWidget()
        self._hero_lay = QVBoxLayout(self._hero_host)
        self._hero_lay.setContentsMargins(0, 0, 0, 0)
        self._layout.addWidget(self._hero_host)
        # --- Engagement bar (always visible, above the tabs) ---
        eng_box = QGroupBox("Media Engagement")
        eng_layout = QVBoxLayout(eng_box)
        slider_row = QHBoxLayout()
        slider_row.addWidget(QLabel("Off"))
        self._engagement_slider = QSlider(Qt.Horizontal)
        self._engagement_slider.setRange(0, 3)
        self._engagement_slider.setTickPosition(QSlider.TicksBelow)
        self._engagement_slider.setTickInterval(1)
        self._engagement_slider.valueChanged.connect(
            self._on_engagement_slider)
        slider_row.addWidget(self._engagement_slider, 1)
        slider_row.addWidget(QLabel("Full"))
        eng_layout.addLayout(slider_row)
        tick_row = QHBoxLayout()
        for label in ("Disabled", "Minimal", "Standard", "Full"):
            lab = QLabel(label)
            style_text(lab, "muted2", 10)
            lab.setAlignment(Qt.AlignCenter)
            tick_row.addWidget(lab, 1)
        eng_layout.addLayout(tick_row)
        self._engagement_desc = QLabel("")
        style_text(self._engagement_desc, "muted2")
        self._engagement_desc.setWordWrap(True)
        eng_layout.addWidget(self._engagement_desc)
        opts_row = QHBoxLayout()
        self._auto_handle_check = QCheckBox("Auto-handle minor events")
        self._auto_handle_check.stateChanged.connect(
            self._on_auto_handle_change)
        opts_row.addWidget(self._auto_handle_check)
        opts_row.addStretch(1)
        self._skip_all_btn = QPushButton("Skip All Events")
        self._skip_all_btn.clicked.connect(self._skip_all_events)
        opts_row.addWidget(self._skip_all_btn)
        eng_layout.addLayout(opts_row)
        self._status_lbl = QLabel("")
        style_text(self._status_lbl, "muted2", 11)
        eng_layout.addWidget(self._status_lbl)
        self._layout.addWidget(eng_box)
        self._syncing_engagement = False

        self.tabs = QTabWidget()
        self._layout.addWidget(self.tabs, 1)

        # --- Tab 1: Journalists ---
        j_page = QWidget()
        j_layout = QVBoxLayout(j_page)
        j_note = QLabel(
            "The press corps covering your team. Relationships affect "
            "how stories are written.")
        style_text(j_note, "muted2", 12)
        j_note.setWordWrap(True)
        j_layout.addWidget(j_note)
        self._jour_host = QWidget()
        self._jour_lay = QVBoxLayout(self._jour_host)
        self._jour_lay.setContentsMargins(0, 0, 0, 0)
        j_layout.addWidget(self._jour_host)
        self._journalist_table = QTableWidget()
        self._journalist_table.setColumnCount(5)
        self._journalist_table.setHorizontalHeaderLabels(
            ["Journalist", "Outlet", "Style", "Specialty",
             "Relationship"])
        fit_table_weights(self._journalist_table,
                          [3.0, 2.2, 2.2, 2.2, 2.4])
        self._journalist_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._journalist_table.setSelectionBehavior(QTableWidget.SelectRows)
        _jour_row = QHBoxLayout(); _jour_row.setSpacing(8)
        _jour_row.addWidget(self._journalist_table, 2)
        self._jour_bottom_host = QWidget()
        self._jour_bottom_lay = QVBoxLayout(self._jour_bottom_host)
        self._jour_bottom_lay.setContentsMargins(0, 0, 0, 0)
        _jour_row.addWidget(self._jour_bottom_host, 1)
        j_layout.addLayout(_jour_row, 1)
        self.tabs.addTab(j_page, "Journalists")

        # --- Tab 2: Press Conferences ---
        pc_page = QWidget()
        pc_layout = QVBoxLayout(pc_page)
        self._events_scroll = QScrollArea()
        self._events_scroll.setWidgetResizable(True)
        self._events_container = QWidget()
        self._events_layout = QVBoxLayout(self._events_container)
        self._events_layout.setAlignment(Qt.AlignTop)
        self._events_scroll.setWidget(self._events_container)
        pc_layout.addWidget(self._events_scroll, 1)
        self.tabs.addTab(pc_page, "Press Conferences")
        self._event_cards = []

        # --- Tab 3: Narratives ---
        n_page = QWidget()
        n_layout = QVBoxLayout(n_page)
        self._narr_list = QListWidget()
        n_layout.addWidget(self._narr_list, 1)
        self._narr_host = QWidget()
        self._narr_lay = QVBoxLayout(self._narr_host)
        self._narr_lay.setContentsMargins(0, 0, 0, 0)
        n_layout.addWidget(self._narr_host, 1)
        self.tabs.addTab(n_page, "Narratives")

        # --- Tab 4: Fines ---
        f_page = QWidget()
        f_layout = QVBoxLayout(f_page)
        self._fines_table = QTableWidget()
        self._fines_table.setColumnCount(4)
        self._fines_table.setHorizontalHeaderLabels(
            ["Date", "Player/Staff", "Amount", "Reason"])
        fit_table_weights(self._fines_table, [1.4, 3.0, 1.4, 4.0])
        self._fines_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._fines_table.setSelectionBehavior(QTableWidget.SelectRows)
        f_layout.addWidget(self._fines_table, 1)
        self._fines_host = QWidget()
        self._fines_lay = QVBoxLayout(self._fines_host)
        self._fines_lay.setContentsMargins(0, 0, 0, 0)
        f_layout.addWidget(self._fines_host, 1)
        self.tabs.addTab(f_page, "Fines")

    # ------------------------------------------------------------------
    # Event helpers
    # ------------------------------------------------------------------
    def _event_view(self, event):
        """Return a uniform dict-like view of a pending media event.

        media_system.py is inconsistent internally: ``get_pending_media_events``
        yields ``MediaEvent`` dataclasses (attribute access), while
        ``handle_media_response`` treats events as dicts (item access), and
        ``_generate_post_game_media_event``-style events are plain dicts.
        Normalize here (media_system.py is intentionally not touched) so the
        UI never crashes on either shape.
        """
        if event is None:
            return {"type": "media_event", "journalist": None,
                    "questions": [], "optional": True,
                    "impact_level": "low", "details": {}}
        if isinstance(event, dict):
            return dict(event)
        ms = _media_system(_resolve_gm(self.game))
        details = safe_call(lambda: getattr(event, "details", None), None, context="media_center/event_details") or {}
        questions = []
        if ms is not None and hasattr(ms, "get_interview_questions"):
            try:
                questions = ms.get_interview_questions(event) or []
            except Exception:
                questions = []
        importance = safe_call(lambda: getattr(event, "importance", 5), 5, context="media_center/event_importance") or 5
        return {
            "type": safe_call(lambda: getattr(event, "type", "media_event"),
                          "media_event",
                              context="media_center/event_type"),
            "journalist": details.get("journalist"),
            "questions": questions,
            "optional": bool(
                safe_call(lambda: getattr(event, "auto_handled", False), False, context="media_center/event_auto_handled")),
            "impact_level": ("low" if importance < 4 else
                             "medium" if importance < 7 else "high"),
            "details": details,
        }

    @staticmethod
    def _event_context(view):
        """One-line context for an interview, ported from mainline."""
        event_type = view.get("type", "")
        if event_type == "post_game_interview":
            game_result = view.get("game_result", {}) or {}
            if game_result.get("won", False):
                return "Post-game interview following your team's victory"
            return "Post-game interview following your team's loss"
        if event_type == "trade_announcement":
            return "Press conference to discuss recent trade"
        if event_type == "contract_signing":
            player = view.get("player")
            if player:
                name = getattr(player, "full_name",
                               getattr(player, "name", "?"))
                return f"Media availability regarding {name}'s contract"
        return "Media availability"

    def _apply_media_consequences(self, view, response_choice, ms):
        """Apply response consequences via the normalized view.

        Mirrors MediaSystem._apply_media_consequences exactly; used when the
        backend's dict-shaped handler raises on MediaEvent dataclasses so
        the response still moves game state.
        """
        impact_level = view.get("impact_level", "low")

        # GM reputation
        reputation_change = 0
        if response_choice in ["professional", "thoughtful", "diplomatic"]:
            reputation_change = 1 if impact_level == "low" else 2
        elif response_choice in ["dismissive", "hostile", "controversial"]:
            reputation_change = -1 if impact_level == "low" else -3
        ms.gm_reputation = max(
            0, min(100, ms.gm_reputation + reputation_change))

        # Journalist relationship
        journalist = view.get("journalist")
        if journalist is not None:
            try:
                if response_choice in ["professional", "thoughtful"]:
                    journalist.relationship = min(
                        10, journalist.relationship + 1)
                elif response_choice in ["dismissive", "hostile"]:
                    journalist.relationship = max(
                        -10, journalist.relationship - 1)
            except Exception:
                pass

        # Team morale (only matters for medium/high impact stories)
        if impact_level in ["medium", "high"]:
            morale_change = 0
            if response_choice in ["supportive", "confident"]:
                morale_change = 5
            elif response_choice in ["uncertain", "critical"]:
                morale_change = -5
            if morale_change:
                team = safe_call(
                    lambda: getattr(ms.game_manager, "user_team", None),
                                 context="media_center/morale_team")
                for player in safe_call(
                        lambda: list(getattr(team, "roster", None) or []),
                        [],
                                        context="media_center/morale_roster") if team is not None else []:
                    if hasattr(player, "morale"):
                        try:
                            player.morale = max(
                                1, min(100, player.morale + morale_change))
                        except Exception:
                            pass

    def _run_press_cascade(self, event, response_choice, ms):
        """Dressing-room cascade the backend runs for dict events only."""
        try:
            _dr = importlib.import_module("dressing_room")
            team = safe_call(lambda: getattr(ms.game_manager, "user_team", None), context="media_center/user_team")
            if team is not None:
                _dr.cascade_on_press(team, event, response_choice)
        except Exception:
            pass

    def _resolve_event(self, event, response_choice):
        """Resolve a pending event with the given response style.

        Returns True when the event ended up completed. Safe to call on an
        already-completed event (no-op) or with no media system (False).
        """
        if event is None:
            return False
        ms = _media_system(_resolve_gm(self.game))
        if ms is None:
            return False
        if _is_completed(event):
            return False
        view = self._event_view(event)
        disabled = False
        try:
            import media_system as _msys
            disabled = (ms.engagement_level
                        is _msys.MediaEngagementLevel.DISABLED)
        except Exception:
            pass
        try:
            ms.handle_media_response(event, response_choice)
        except Exception:
            # Dict-shaped backend raises on MediaEvent dataclasses; the
            # fallback below completes the event and applies consequences.
            pass
        if not _is_completed(event):
            # Backend is dict-shaped only and raised on this MediaEvent
            # dataclass before doing anything. Apply the same consequences
            # via the normalized view so the response genuinely changes
            # game state, then force-complete the event.
            if response_choice != "skipped" and not disabled:
                self._apply_media_consequences(view, response_choice, ms)
                self._run_press_cascade(event, response_choice, ms)
            _mark_completed(event, response_choice)
        try:
            self.refresh()
        except Exception:
            pass
        return True

    def _skip_event(self, event):
        """Skip a specific event: resolved as skipped, no state changes."""
        return self._resolve_event(event, "skipped")

    def _auto_handle_event(self, event):
        """Auto-handle an event with a professional response."""
        if self._resolve_event(event, "professional"):
            _modal.information(self, "Event Handled",
                               "Interview handled with professional "
                               "responses.")

    def _handle_event(self, event, view=None):
        """Open the interactive interview dialog for an event."""
        if event is None or _is_completed(event):
            return
        dlg = InterviewView(self, event,
                            view if view is not None
                            else self._event_view(event),
                            parent=self)
        _modal.exec_dialog(dlg)
        try:
            self.refresh()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Engagement controls
    # ------------------------------------------------------------------
    def _on_engagement_slider(self, value):
        """Engagement slider moved: sync the new level to the MediaSystem
        (session-only; not serialized into saves)."""
        if self._syncing_engagement:
            return
        try:
            pos = max(0, min(3, int(value)))
        except (TypeError, ValueError):
            return
        ms = _media_system(_resolve_gm(self.game))
        if ms is None:
            return
        level = _engagement_levels()[pos]
        if ms.engagement_level is not level:
            ms.set_engagement_level(level)
        try:
            self._engagement_desc.setText(
                _ENGAGEMENT_DESCRIPTIONS.get(level.value, ""))
        except Exception:
            pass
        try:
            self.refresh()
        except Exception:
            pass

    def _on_auto_handle_change(self, _state=None):
        ms = _media_system(_resolve_gm(self.game))
        if ms is not None:
            try:
                ms.auto_handle_minor_events = bool(
                    self._auto_handle_check.isChecked())
            except Exception:
                pass

    def _skip_all_events(self):
        """Skip every pending event (auto-handled professionally)."""
        ms = _media_system(_resolve_gm(self.game))
        if ms is None:
            return
        pending = safe_call(lambda: list(ms.get_pending_media_events()), [], context="media_center/pending_events")
        if not pending:
            _modal.information(self, "No Events",
                               "There are no pending media events.")
            return
        ans = _modal.question(
            self, "Skip All Events",
            f"Skip all {len(pending)} pending media events?\n\n"
            "They will be auto-handled professionally.")
        if ans != QMessageBox.Yes:
            return
        # NOTE: backend skip_all_pending_events() calls the dict-shaped
        # handle_media_response, which raises on MediaEvent dataclasses
        # before marking them complete. Resolve each event through our own
        # path instead so nothing is left stuck pending.
        for event in list(pending):
            try:
                self._resolve_event(event, "professional")
            except Exception:
                continue
        _modal.information(self, "Events Skipped",
                           f"All {len(pending)} events handled "
                           "professionally.")

    # ------------------------------------------------------------------
    # Display
    # ------------------------------------------------------------------
    @staticmethod
    def _relationship_descriptor(rel):
        """Stored journalist relationship is -10..+10 (media_system);
        values beyond that are read on the legacy 0-100 scale."""
        try:
            r = float(rel)
        except (TypeError, ValueError):
            return str(rel or "—")
        if -10 <= r <= 10:
            word = ("Friendly" if r >= 3 else
                    "Hostile" if r <= -3 else "Neutral")
            return f"{word} ({r:+.0f})"
        if r >= 70:
            return "Friendly"
        if r >= 40:
            return "Neutral"
        return "Hostile"

    def _sync_engagement_controls(self, ms):
        self._syncing_engagement = True
        try:
            levels = _engagement_levels()
            try:
                pos = levels.index(ms.engagement_level)
            except ValueError:
                pos = 2
            self._engagement_slider.setValue(pos)
            level_value = safe_call(lambda: ms.engagement_level.value,
                                str(ms.engagement_level),
                                    context="media_center/engagement_level")
            self._engagement_desc.setText(
                _ENGAGEMENT_DESCRIPTIONS.get(level_value, ""))
            self._auto_handle_check.setChecked(
                bool(getattr(ms, "auto_handle_minor_events", True)))
            status = safe_call(lambda: ms.get_system_status(), {}, context="media_center/system_status") or {}
            self._status_lbl.setText(
                f"Level: {status.get('engagement_level', '?')} | "
                f"Pending: {status.get('pending_events', 0)} | "
                f"Reputation: {status.get('gm_reputation', '?')}/100")
        finally:
            self._syncing_engagement = False

    def _rebuild_event_cards(self, ms):
        for card in self._event_cards:
            try:
                card["frame"].hide()  # film-review: visible orphan becomes white top-level window
                card["frame"].setParent(None)
                card["frame"].deleteLater()
            except Exception:
                pass
        self._event_cards = []
        # Drop the placeholder empty-state label if present
        clear_layout(self._events_layout)

        pending = safe_call(lambda: list(ms.get_pending_media_events()), [], context="media_center/pending_events")
        if not pending:
            note = ("Media system disabled — no events will be generated."
                    if safe_call(lambda: ms.engagement_level.value, context="media_center/engagement_disabled_check") == "Disabled"
                    else "No pending media events.\nEvents will appear here "
                         "based on your engagement level and recent team "
                         "activities.")
            empty = QLabel(note)
            style_text(empty, "muted2", 13, 600)
            empty.setWordWrap(True)
            self._events_layout.addWidget(empty)
            row = QHBoxLayout(); row.setSpacing(8)
            row.addWidget(self._core_people(), 1)
            reporters = safe_call(lambda: list(ms.journalists or []),
                                  [], context="media_center/empty_press")
            bars = self._relationship_bars(reporters)
            if bars is not None:
                row.addWidget(bars, 1)
            self._events_layout.addLayout(row)
            return

        for event in pending[:50]:
            view = self._event_view(event)
            frame = QFrame()
            frame.setObjectName("panel")
            frame.setStyleSheet(
                "QFrame#panel { border-left: 5px solid %s; }"
                % team_accent(self.game))
            card_l = QVBoxLayout(frame)

            header_row = QHBoxLayout()
            event_type = str(view.get("type", "media_event")).replace(
                "_", " ").title()
            title = QLabel(event_type)
            style_text(title, "text_strong", 16, 800)
            header_row.addWidget(title)
            header_row.addStretch(1)
            if view.get("optional"):
                badge = QLabel("OPTIONAL")
                style_text(badge, "good", None, "bold")
            else:
                badge = QLabel("REQUIRED")
                style_text(badge, None, None, "bold", extra="color: #FF5722;")
            header_row.addWidget(badge)
            card_l.addLayout(header_row)

            journalist = view.get("journalist")
            if journalist is not None:
                jname = getattr(journalist, "name", "?")
                joutlet = getattr(journalist, "outlet", "?")
                jtype = safe_call(lambda: journalist.type.value, "", context="media_center/journalist_type")
                rel = safe_call(lambda: int(getattr(journalist,
                                                "relationship", 0)), 0,
                                context="media_center/journalist_relationship")
                j_lbl = QLabel(f"{jname} ({joutlet})"
                               + (f" — {jtype}" if jtype else ""))
                style_text(j_lbl, "warn")
                j_lbl.setWordWrap(True)
                card_l.addWidget(j_lbl)
                rel_lbl = QLabel(f"Relationship: {rel:+d}")
                style_text(rel_lbl, "muted2", 11)
                card_l.addWidget(rel_lbl)

            questions = view.get("questions") or []
            if questions:
                q_head = QLabel("Questions:")
                style_text(q_head, "muted2")
                card_l.addWidget(q_head)
                for i, q in enumerate(questions[:2], 1):
                    ql = QLabel(f"{i}. {q}")
                    ql.setWordWrap(True)
                    card_l.addWidget(ql)
                if len(questions) > 2:
                    more = QLabel(f"+ {len(questions) - 2} more questions...")
                    style_text(more, "muted2", 10)
                    card_l.addWidget(more)

            btn_row = QHBoxLayout()
            buttons = []
            handle_btn = QPushButton("Handle Interview")
            handle_btn.clicked.connect(
                lambda _checked=False, e=event, v=view:
                self._handle_event(e, v))
            btn_row.addWidget(handle_btn)
            buttons.append(handle_btn)
            if view.get("optional"):
                skip_btn = QPushButton("Skip Interview")
                skip_btn.clicked.connect(
                    lambda _checked=False, e=event: self._skip_event(e))
                btn_row.addWidget(skip_btn)
                buttons.append(skip_btn)
            auto_btn = QPushButton("Auto-Handle")
            auto_btn.clicked.connect(
                lambda _checked=False, e=event: self._auto_handle_event(e))
            btn_row.addWidget(auto_btn)
            buttons.append(auto_btn)
            btn_row.addStretch(1)
            card_l.addLayout(btn_row)

            self._events_layout.addWidget(frame)
            self._event_cards.append({"frame": frame, "event": event,
                                      "view": view, "buttons": buttons})

    def resizeEvent(self, event):
        super().resizeEvent(event)
        for t in self.findChildren(QTableWidget):
            ws = getattr(t, "_lane1_weights", None)
            if ws and t.isVisible():
                fit_table_weights(t, ws)

    # -- soul panels ---------------------------------------------------

    def _core_people(self, badge="IN THE SPOTLIGHT", n=6):
        team = user_team(self.game)
        roster = sorted(list(getattr(team, "roster", []) or []),
                        key=_ovr, reverse=True)
        from native_ui.team_colors import colors
        colours = colors(getattr(team, "team_name", "") if team else "")
        return people_panel(
            "Faces the press will chase",
            [(pl, badge) for pl in roster[:n]],
            team_accent(self.game), team_colours=colours, team=team,
            on_click=lambda pl: self.main_window.show_player(pl)
            if getattr(self, "main_window", None) else None,
            empty="No roster loaded.")

    def _relationship_bars(self, reporters):
        rows = []
        for r in reporters or []:
            rel = getattr(r, "relationship", getattr(r, "rapport", None))
            if isinstance(rel, (int, float)):
                rows.append((str(getattr(r, "name", "?")),
                             max(0.0, min(20.0, float(rel) + 10)), 20,
                             f"{rel:+.0f}"))
            elif isinstance(getattr(r, "credibility", None),
                            (int, float)):
                rows.append((str(getattr(r, "name", "?")),
                             float(r.credibility), 100,
                             f"cred {r.credibility:.0f}"))
        if not rows:
            return None
        return bar_panel("Press relationships (hostile → friendly)",
                         rows[:8], team_accent(self.game))

    def _refresh_soul(self, ms, reporters, narrs, beefs, fines):
        accent = team_accent(self.game)
        pending = 0
        rep = "—"
        level = "—"
        if ms is not None:
            pending = len(safe_call(
                lambda: list(ms.get_pending_media_events()), [],
                context="media_center/hero_pending") or [])
            rep = safe_call(lambda: ms.gm_reputation, "—",
                            context="media_center/hero_rep")
            level = safe_call(lambda: ms.engagement_level.value, "—",
                              context="media_center/hero_level")
        fines_total = 0
        for f in fines or []:
            amt = f.get("amount", 0) if isinstance(f, dict) \
                else getattr(f, "amount", 0)
            try:
                fines_total += int(amt)
            except (TypeError, ValueError):
                pass
        if str(level) == "Disabled":
            story = ("Media engagement is off — no press events will "
                     "be generated. Move the slider below to "
                     "Minimal, Standard or Full to face the "
                     "microphones.")
        elif pending:
            story = (f"{pending} press event(s) waiting on you — "
                     "how you answer moves reputation, relationships "
                     "and the room.")
        elif narrs or beefs:
            story = (f"No pressers pending, but {len(narrs)} "
                     f"storyline(s) and {len(beefs)} beef(s) are "
                     "simmering.")
        else:
            story = ("Quiet news cycle. The faces below are who the "
                     "press corps will chase when it heats up.")
        clear_layout(self._hero_lay)
        self._hero_lay.addWidget(soul_hero(
            "In front of the microphones", story,
            [("Pending events", pending), ("Engagement", level),
             ("GM reputation", f"{rep}/100" if rep != "—" else "—"),
             ("Journalists", len(reporters or [])),
             ("Fines total", f"${fines_total:,}")], accent))
        # Journalists: relationship bars above the table.
        clear_layout(self._jour_lay)
        bars = self._relationship_bars(reporters)
        if bars is not None:
            self._jour_lay.addWidget(bars)
        clear_layout(self._jour_bottom_lay)
        self._jour_bottom_lay.addWidget(self._core_people(n=6), 1)
        # Narratives: heat bars, or people when quiet.
        clear_layout(self._narr_lay)
        heat_rows = []
        for n in narrs or []:
            heat = getattr(n, "heat", None)
            title = getattr(n, "title",
                            getattr(n, "headline", str(n)))
            if isinstance(heat, (int, float)):
                heat_rows.append((str(title)[:48], float(heat), 100,
                                  f"{heat:.0f}"))
        if heat_rows:
            self._narr_lay.addWidget(bar_panel(
                "Storyline heat", heat_rows[:8], accent))
        else:
            row = QHBoxLayout(); row.setSpacing(8)
            row.addWidget(self._core_people(), 1)
            if bars is not None:
                row.addWidget(self._relationship_bars(reporters), 1)
            self._narr_lay.addLayout(row)
        # Fines: biggest-fine bars, or people when the ledger is clean.
        clear_layout(self._fines_lay)
        fine_rows = []
        for f in fines or []:
            if isinstance(f, dict):
                who, amt = f.get("player", f.get("name", "—")), \
                    f.get("amount", 0)
            else:
                who, amt = getattr(f, "player",
                                   getattr(f, "name", "—")), \
                    getattr(f, "amount", 0)
            try:
                fine_rows.append((str(who), int(amt), int(amt)))
            except (TypeError, ValueError):
                continue
        if fine_rows:
            top = max(a for _w, a, _x in fine_rows) or 1
            fine_rows.sort(key=lambda r: -r[1])
            self._fines_lay.addWidget(bar_panel(
                "Biggest fines",
                [(w, a, top, f"${a:,}") for w, a, _x in
                 fine_rows[:8]], accent))
        else:
            row = QHBoxLayout(); row.setSpacing(8)
            row.addWidget(self._core_people("STAYING OUT OF TROUBLE"), 1)
            if bars is not None:
                row.addWidget(self._relationship_bars(reporters), 1)
            self._fines_lay.addLayout(row)

    def refresh(self):
        gm = _resolve_gm(self.game)
        league = safe_call(lambda: gm.league, context="media_center/reporters_league")
        team = safe_call(lambda: gm.user_team, context="media_center/reporters_user_team")
        ms = _media_system(gm)

        # Ensure media state exists
        try:
            import media_engine as me
            if league is not None:
                me.ensure_media_state(league)
        except Exception:
            pass

        if ms is not None:
            self._sync_engagement_controls(ms)
            self._rebuild_event_cards(ms)
        else:
            self._status_lbl.setText("Media system unavailable.")

        # Journalists: MediaSystem press corps first (real outlet /
        # type / specialty / -10..+10 relationship); media_engine
        # beat reporters for this market as fallback. (The old code
        # called reporters_for(team) with the wrong signature, so it
        # always fell through and then misread the journalists.)
        reporters = []
        if ms is not None:
            reporters = safe_call(lambda: list(ms.journalists or []), [], context="media_center/reporters_fallback")
        if not reporters:
            try:
                import media_engine as me
                market = getattr(team, "team_name", "") if team else ""
                if market and league is not None:
                    reporters = me.reporters_for(market, league) or []
            except Exception:
                pass
        self._journalist_table.setRowCount(len(reporters))
        for i, r in enumerate(reporters):
            for col, txt in enumerate(journalist_row(r)):
                self._journalist_table.setItem(
                    i, col, QTableWidgetItem(txt))
        fit_table_weights(self._journalist_table,
                          [3.0, 2.2, 2.2, 2.2, 2.4])
        # Table sized to its rows; faces panel below fills the rest
        # (7 reporters stretched = void under the last row).
        self._journalist_table.setFixedHeight(
            32 * (len(reporters) + 1) + 10)

        # Narratives & beefs
        self._narr_list.clear()
        narrs = safe_call(lambda: list(
            getattr(league, "media_narratives", None) or []), [],
                          context="media_center/narratives") \
            if league is not None else []
        beefs = safe_call(lambda: list(
            getattr(league, "coach_media_beefs", None) or []), [],
                          context="media_center/beefs") \
            if league is not None else []
        for n in narrs:
            title = getattr(n, "title", getattr(n, "headline", str(n)))
            self._narr_list.addItem(f"📰 {title}")
        for b in beefs:
            self._narr_list.addItem(f"🥩 {b}")
        if not narrs and not beefs:
            self._narr_list.addItem("No active storylines.")

        # Fines ledger
        fines = safe_call(lambda: list(
            getattr(league, "media_fines", None) or []), [],
                          context="media_center/fines") \
            if league is not None else []
        self._fines_table.setRowCount(len(fines))
        for i, f in enumerate(fines):
            if isinstance(f, dict):
                date = str(f.get("date", "—"))
                who = str(f.get("player", f.get("name", "—")))
                amt = f.get("amount", 0)
                reason = str(f.get("reason", "—"))
            else:
                date = str(getattr(f, "date", "—"))
                who = str(getattr(f, "player", getattr(f, "name", "—")))
                amt = getattr(f, "amount", 0)
                reason = str(getattr(f, "reason", "—"))
            try:
                amt_s = f"${int(amt):,}"
            except (TypeError, ValueError):
                amt_s = str(amt)
            self._fines_table.setItem(i, 0, QTableWidgetItem(date))
            self._fines_table.setItem(i, 1, QTableWidgetItem(who))
            self._fines_table.setItem(i, 2, QTableWidgetItem(amt_s))
            self._fines_table.setItem(i, 3, QTableWidgetItem(reason))
        # Tab counts: sparse tabs say so up front, like News.
        pending_n = 0
        if ms is not None:
            pending_n = len(safe_call(
                lambda: list(ms.get_pending_media_events()), [],
                context="media_center/tab_counts") or [])
        for i, (label, count) in enumerate((
                ("Journalists", len(reporters)),
                ("Press Conferences", pending_n),
                ("Narratives", len(narrs) + len(beefs)),
                ("Fines", len(fines)))):
            self.tabs.setTabText(
                i, f"{label} ({count})" if count else label)
        try:
            self._refresh_soul(ms, reporters, narrs, beefs, fines)
        except Exception as e:
            print(f"[media_center] soul panels failed: {e}")
