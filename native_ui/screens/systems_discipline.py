"""Systems: Discipline List (read-only).

The league-wide DoPS ledger: who's suspended right now (games
remaining) and each club's season suspension history. Reads
Player.suspension_games_remaining and the controversy_history
suspension events (the same source the year-end Discipline Report
reads).
"""
from PySide6.QtWidgets import (QLabel, QFrame, QVBoxLayout, QHBoxLayout)

from PySide6.QtCore import Qt

from .availability_rows import availability_row
from .base import BaseScreen, avatar_icon, pill_label
from .systems_common import (league_of, tone_color, explainer_label,
                             section_title, no_game_label, clear_layout,
                             player_name, systems_nav_bar,
                             add_scroll_content)
from native_ui.theme import style_text


class SystemsDisciplineScreen(BaseScreen):
    """Discipline List -- the league DoPS ledger."""

    title = "Discipline"

    def _open_player(self, player):
        try:
            self.main_window.show_player(player)
        except Exception:
            pass

    def _build_body(self):
        self._layout.addLayout(systems_nav_bar(self))
        self._content = add_scroll_content(self)
        self.refresh()

    def refresh(self):
        content = getattr(self, "_content", None)
        if content is None:
            return
        clear_layout(content)
        league = league_of(self.game)
        if league is None:
            content.addWidget(no_game_label())
            content.addStretch()
            return

        active, history = [], {}
        # A rap sheet is this season's; it follows the man to a new club.
        opened = f"{int(getattr(league, 'season_year', 0) or 0)}-07-01"
        for team in list(getattr(league, "teams", None) or []):
            tname = str(getattr(team, "team_name", "?"))
            for p in list(getattr(team, "roster", None) or []):
                try:
                    rem = int(getattr(p, "suspension_games_remaining",
                                      0) or 0)
                except (TypeError, ValueError):
                    rem = 0
                if rem > 0:
                    active.append({"name": player_name(p), "team": tname,
                                   "games": rem, "player": p,
                                   "reason": str(getattr(
                                       p, "suspension_reason", "")
                                       or "").strip()})
                susp_evs = []
                for e in (getattr(p, "controversy_history", None) or []):
                    if not isinstance(e, dict):
                        continue
                    if str(e.get("type", "") or "").lower() == "suspension" \
                            and str(e.get("date", "") or "")[:10] >= opened:
                        susp_evs.append(e)
                if susp_evs:
                    latest = susp_evs[-1]
                    history.setdefault(tname, []).append({
                        "name": player_name(p), "player": p,
                        "count": len(susp_evs),
                        "desc": str(latest.get("description", "") or ""
                                    ).strip()[:90],
                        "date": str(latest.get("date", "") or ""),
                    })
        active.sort(key=lambda a: -a["games"])

        # --- Serving suspensions right now ---
        content.addWidget(section_title("Serving suspensions right now"))
        if not active:
            content.addWidget(explainer_label(
                "No one is suspended right now."))
        for a in active:
            ban = ("Major ban" if a["games"] >= 14 else
                   "Long ban" if a["games"] >= 4 else "Short ban")
            content.addWidget(availability_row(
                a["player"], team_name=a["team"],
                headline=a["reason"] or "Suspended",
                detail=a["team"], remaining=a["games"],
                severity_text=ban, on_name=self._open_player))

        # --- Season rap sheet ---
        content.addWidget(section_title("Season rap sheet"))
        content.addWidget(explainer_label(
            "Suspension events by club, repeat offenders flagged."))
        hist = [{"team": t,
                 "entries": sorted(v, key=lambda e: -e["count"])[:6]}
                for t, v in sorted(history.items())]
        if not hist:
            content.addWidget(explainer_label(
                "No suspension events recorded this season."))
            if not active:
                from .base import empty_state_panels
                content.addWidget(empty_state_panels(
                    self.game, "Clean sheet league-wide.",
                    context="discipline"), 1)
        for h in hist:
            from native_ui.team_colors import colors as _tc
            tc = _tc(h["team"])
            card = QFrame()
            card.setObjectName("tile")
            card.setStyleSheet(
                "QFrame#tile{border-left:4px solid %s;}" % tc["primary"])
            cl = QVBoxLayout(card)
            ct = QLabel(h["team"])
            ct.setObjectName("tile-title")
            cl.addWidget(ct)
            for e in h["entries"]:
                line_row = QHBoxLayout()
                line_row.setSpacing(8)
                face = QLabel()
                face.setPixmap(avatar_icon(e["player"], tc, 26)
                               .pixmap(26, 26))
                line_row.addWidget(face, 0, Qt.AlignVCenter)
                line = QLabel(e["name"])
                style_text(line, "text", 13, 700,
                           extra="background: transparent;")
                line_row.addWidget(line)
                if e["count"] > 1:
                    line_row.addWidget(pill_label(
                        "repeat \u00d7%d" % e["count"],
                        "#713f12", "#fde68a"))
                line_row.addStretch(1)
                cl.addLayout(line_row)
                detail = f"{e['desc']}" + (
                    f"  \u00b7  {e['date']}" if e["date"] else "")
                dl = QLabel(detail)
                dl.setObjectName("tile-sub")
                dl.setWordWrap(True)
                cl.addWidget(dl)
            content.addWidget(card)

        content.addStretch()
