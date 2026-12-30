"""Systems: Circumstance (read-only, qualitative).

Tonight's context in hockey terms only: next fixture, home/away and
rivalry heat band. No composite ratings and no engine shift
decomposition are shown (Caleb, 2026-12-30) -- the old screen exposed
per-composite numeric modifiers, which is both a composite-rating
leak and immersion-breaking debug output.
"""
from PySide6.QtWidgets import QFrame, QVBoxLayout, QLabel

from .base import BaseScreen
from .systems_common import (user_team, league_of, today_of, tone_color,
                             heat_band, explainer_label, no_game_label,
                             clear_layout, systems_nav_bar,
                             add_scroll_content)
from native_ui.theme import style_text


class SystemsCircumstanceScreen(BaseScreen):
    title = "Circumstance"

    def _build_body(self):
        self._layout.addLayout(systems_nav_bar(self))
        self._content = add_scroll_content(self)
        self._body = QVBoxLayout()
        self._body.setSpacing(12)
        self._content.addLayout(self._body)
        self._content.addStretch()
        self.refresh()

    @staticmethod
    def _next_game(league, team, today):
        my = getattr(team, "team_name", "")
        best = None
        for item in list(getattr(league, "schedule", None) or []):
            try:
                if isinstance(item, dict):
                    d = item.get("date")
                    h, a = item.get("home_team"), item.get("away_team")
                elif isinstance(item, (tuple, list)) and len(item) >= 3:
                    d, h, a = item[0], item[1], item[2]
                else:
                    continue
                hn = getattr(h, "team_name", h)
                an = getattr(a, "team_name", a)
                if my not in (hn, an):
                    continue
                if today is not None and d is not None and d <= today:
                    continue
                if best is None or (d is not None and d < best[0]):
                    best = (d, h, a)
            except Exception:
                continue
        return best

    def refresh(self):
        body = getattr(self, "_body", None)
        if body is None:
            return
        clear_layout(body)
        team, league = user_team(self.game), league_of(self.game)
        if team is None or league is None:
            body.addWidget(no_game_label())
            return
        body.addWidget(explainer_label(
            "Rest, morale, home ice and rivalry all shape tonight -- "
            "your staff read the room, not a spreadsheet."))
        nxt = self._next_game(league, team, today_of(self.game))
        if nxt is None:
            body.addWidget(explainer_label(
                "Offseason / no fixture found. Circumstance applies "
                "once there's a next game."))
            return
        d, h, a = nxt
        hn, an = getattr(h, "team_name", h), getattr(a, "team_name", a)
        my = getattr(team, "team_name", "")
        body.addWidget(explainer_label(
            f"Next game: {an} @ {hn} ({d}). You are "
            f"{'home' if hn == my else 'away'}."))
        try:
            import physicality as phys
            heat = float(phys.rivalry_heat_between(
                getattr(league, "rivalries", None), h, a) or 0.0)
        except Exception:
            heat = 0.0
        band, tone = heat_band(heat)
        opp_name = an if hn == my else hn
        frame = QFrame()
        frame.setObjectName("tile")
        lay = QVBoxLayout(frame)
        title = QLabel("Opponent read")
        title.setObjectName("tile-title")
        read = QLabel(f"{opp_name} \u2014 {band}")
        style_text(read, tone_color(tone), 14, 700)
        sub = QLabel("Qualitative only \u2014 their room is their business.")
        sub.setObjectName("tile-sub")
        for w in (title, read, sub):
            lay.addWidget(w)
        body.addWidget(frame)
