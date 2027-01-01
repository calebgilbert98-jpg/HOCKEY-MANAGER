"""Systems: Rivalry Dashboard (read-only).

Your team's rivalries ranked by intensity (with the story behind
each) plus the league's hottest team feuds. Reads the live rivalry
store (league.rivalries) via reputation_system.
"""
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QFrame, QVBoxLayout,
                               QScrollArea, QWidget)

from .base import BaseScreen, team_icon
from .systems_common import (user_team, league_of, tone_color, heat_band,
                             explainer_label, section_title, no_game_label,
                             clear_layout)
from .systems_common import systems_nav_bar
from native_ui.theme import style_text
from native_ui.wording import sentence


class SystemsRivalryScreen(BaseScreen):
    """Rivalry Dashboard -- bad blood, your team and league-wide."""

    title = "Rivalry"

    _KIND_LABELS = {
        "team_team": "Team feud",
        "gm_coach": "You vs their coach",
        "coach_coach": "Coaches' feud",
        "gm_gm": "GM feud",
        "gm_respect": "Mutual respect",
        "fan_player": "Fan storyline",
    }

    @staticmethod
    def _store(league):
        import logging
        _logger = logging.getLogger(__name__)
        try:
            import reputation_system  # noqa: F401 (see below)
            # Read only: looking at the list must not start one.
            return getattr(league, "rivalries", None) or []
        except Exception:
            # Import/setup failure here would silently read the raw
            # league.rivalries attribute instead -- log the traceback so a
            # missing reputation_system is diagnosable (e.g. a PyInstaller
            # bundling miss).
            _logger.exception(
                "Could not load the rivalry store via reputation_system; "
                "falling back to league.rivalries")
            return list(getattr(league, "rivalries", None) or [])

    def _build_body(self):
        self._layout.addLayout(systems_nav_bar(self))
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        inner = QWidget()
        self._content = QVBoxLayout(inner)
        self._content.setSpacing(12)
        scroll.setWidget(inner)
        self._layout.addWidget(scroll)
        self.refresh()

    def _rec_card(self, r):
        """One rivalry record as a card; None if it can't be parsed."""
        import logging
        _logger = logging.getLogger(__name__)
        try:
            a = str(r.get("a_name", "?"))
            b = str(r.get("b_name", "?"))
            intensity = int(float(r.get("intensity", 0) or 0))
            grudge = int(float(r.get("grudge", 0) or 0))
            kind = self._KIND_LABELS.get(r.get("kind"), str(r.get("kind", "")))
            origin = str(r.get("origin", "") or "")
            story = str(r.get("story", "") or "").strip()[:280]
            date = str(r.get("date", "") or "")
        except Exception as exc:
            # A record the screen can't parse would just vanish -- log it
            # so malformed rivalry data is visible instead of silently
            # dropping cards.
            _logger.warning(
                "Could not parse rivalry record of type %s; card "
                "skipped: %s", type(r).__name__, exc)
            return None
        band, tone = heat_band(intensity)

        card = QFrame()
        card.setObjectName("tile")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(12, 9, 12, 9)
        cl.setSpacing(3)
        head = QHBoxLayout()
        head.setSpacing(8)
        for name, lead in ((a, ""), (b, "vs")):
            if lead:
                vs = QLabel(lead)
                style_text(vs, "faint", 12)
                head.addWidget(vs)
            if r.get("kind") == "team_team":
                disc = QLabel()
                disc.setPixmap(team_icon(name, 26).pixmap(26, 26))
                head.addWidget(disc)
            who = QLabel(name)
            style_text(who, "text_strong", 14, 700)
            head.addWidget(who)
        head.addStretch()
        band_lbl = QLabel(f"{band}  \u00b7  Intensity {intensity}")
        style_text(band_lbl, tone_color(tone), 13, 700)
        head.addWidget(band_lbl)
        cl.addLayout(head)
        meta_bits = [x for x in (kind, sentence(origin.replace("_", " ")),
                                 date and f"since {date}") if x]
        if grudge:
            meta_bits.append(f"Grudge {grudge}")
        if meta_bits:
            meta = QLabel("  \u00b7  ".join(meta_bits))
            style_text(meta, "muted", 12)
            cl.addWidget(meta)
        # The stock opening line only repeats the two names above it.
        if story and not story.endswith("bad blood started here."):
            story_lbl = QLabel(story)
            style_text(story_lbl, "text_soft", 13)
            story_lbl.setWordWrap(True)
            cl.addWidget(story_lbl)
        return card

    def refresh(self):
        import logging
        _logger = logging.getLogger(__name__)
        content = getattr(self, "_content", None)
        if content is None:
            return
        clear_layout(content)
        team = user_team(self.game)
        league = league_of(self.game)
        if team is None or league is None:
            content.addWidget(no_game_label())
            content.addStretch()
            return

        store = self._store(league)
        try:
            import reputation_system as rs
            mine = rs.get_rivalries_for(store, team)
        except Exception as exc:
            # A failed lookup would silently render "No rivalries yet" --
            # log it with the team name so a real lookup failure isn't
            # mistaken for an empty store.
            _logger.warning(
                "get_rivalries_for failed for team %r; showing no "
                "rivalries: %s", getattr(team, "team_name", ""), exc)
            mine = []
        my_name = getattr(team, "team_name", "")
        try:
            recs = [r for r in store
                    if isinstance(r, dict) and r.get("kind") == "team_team"
                    and my_name not in (r.get("a_name"), r.get("b_name"))]
            recs.sort(key=lambda r: -float(r.get("intensity", 0) or 0))
            hottest = recs[:8]
        except Exception as exc:
            # A failed ranking would silently render "The league is quiet
            # right now" -- log it so a real computation failure isn't
            # mistaken for a quiet league.
            _logger.warning(
                "Hottest-feuds computation failed for team %r; showing "
                "empty league section: %s", my_name, exc)
            hottest = []

        # --- Your rivalries ---
        content.addWidget(section_title("Your rivalries"))
        mine_cards = [c for c in (self._rec_card(r)
                                  for r in (mine or [])[:12]) if c]
        if not mine_cards:
            content.addWidget(explainer_label(
                "No rivalries yet. Playoff heartbreak and dirty hits "
                "have a way of starting them."))
        for c in mine_cards:
            content.addWidget(c)

        # --- Around the league: hottest feuds ---
        content.addWidget(section_title("Around the league \u2014 hottest feuds"))
        content.addWidget(explainer_label(
            "Team-vs-team heat elsewhere. These games run hotter: more "
            "incidents, edgier physicality."))
        hot_cards = [c for c in (self._rec_card(r) for r in hottest) if c]
        if not hot_cards:
            content.addWidget(explainer_label(
                "The league is quiet right now."))
        for c in hot_cards:
            content.addWidget(c)

        content.addStretch()
