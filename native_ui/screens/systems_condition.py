"""Systems: Roster Condition (read-only).

The whole roster's condition on one surface, worst first. Every
number is an exact engine read (condition_system); nothing is
re-derived or invented.
"""
from PySide6.QtWidgets import (QLabel, QFrame, QVBoxLayout, QHBoxLayout,
                               QTableWidget, QTableWidgetItem, QHeaderView)

from .base import BaseScreen, make_table, decorate_player_row, pill_label
from .systems_common import (user_team, league_of, today_of, tone_color,
                             explainer_label, section_title, no_game_label,
                             clear_layout, pos_short, player_name,
                             systems_nav_bar, add_scroll_content)
from native_ui.theme import style_text


class SystemsConditionScreen(BaseScreen):
    """Roster Condition -- fatigue watch for the whole roster."""

    title = "Condition"

    #: Tier tones (desktop used teal for GOOD; deep-blue family per UI rules).
    _TIER_TONES = {"FRESH": "green", "GOOD": "blue",
                   "WORN": "gold", "GASSED": "red"}
    _TIER_RANK = {"GASSED": 0, "WORN": 1, "GOOD": 2, "FRESH": 3}

    def _build_body(self):
        self._layout.addLayout(systems_nav_bar(self))
        self._content = add_scroll_content(self)
        self.refresh()

    def refresh(self):
        content = getattr(self, "_content", None)
        if content is None:
            return
        clear_layout(content)
        team = user_team(self.game)
        league = league_of(self.game)
        if team is None:
            content.addWidget(no_game_label())
            content.addStretch()
            return
        try:
            import condition_system as cs
        except Exception:
            content.addWidget(explainer_label(
                "Engine unavailable -- condition data can't be read."))
            content.addStretch()
            return

        rows = []
        for p in list(getattr(team, "roster", None) or []):
            try:
                cond = cs.get_condition(p)
                tier = str(cs.condition_tier(p))
                energy = cs.get_game_energy(p)
                risk = cs.fatigue_injury_risk_mult(p)
                last_toi = float(getattr(p, "_w3_last_toi_min", 0.0) or 0.0)
                rows.append({"player": p, "name": player_name(p), "pos": pos_short(p),
                             "cond": round(float(cond), 0), "tier": tier,
                             "tone": self._TIER_TONES.get(tier, "blue"),
                             "energy": round(float(energy), 0),
                             "risk": round(float(risk), 2),
                             "last_toi": round(last_toi, 0)})
            except Exception:
                continue
        # Worst first: gassed/worn at the top so the rest call is obvious.
        rows.sort(key=lambda r: (self._TIER_RANK.get(r["tier"], 4),
                                 r["cond"]))

        # --- Room at a glance ---
        content.addWidget(section_title("Room at a glance"))
        counts = {}
        for r in rows:
            counts[r["tier"]] = counts.get(r["tier"], 0) + 1
        gassed = [r["name"] for r in rows if r["tier"] == "GASSED"][:5]
        rest = None
        try:
            rest = cs.rest_days_after(
                getattr(league, "schedule", None), team, today_of(self.game))
        except Exception:
            pass
        gcard = QFrame()
        gcard.setObjectName("tile")
        gl = QVBoxLayout(gcard)
        bits = []
        for tier in ("FRESH", "GOOD", "WORN", "GASSED"):
            n = counts.get(tier, 0)
            if n:
                bits.append((tier, n, self._TIER_TONES[tier]))
        crow = QHBoxLayout()
        _tier_pill = {"FRESH": ("#14532d", "#bbf7d0"),
                      "GOOD": ("#263449", "#f1f5f9"),
                      "WORN": ("#713f12", "#fde68a"),
                      "GASSED": ("#7f1d1d", "#fecaca")}
        for tier, n, tone in bits:
            bg, fg = _tier_pill.get(tier, ("#263449", "#c7d0e0"))
            crow.addWidget(pill_label(f"{tier} × {n}", bg, fg))
        crow.addStretch()
        gl.addLayout(crow)
        if rest is not None:
            rl = QLabel(f"Rest days after next game window: {rest}")
            rl.setObjectName("tile-sub")
            gl.addWidget(rl)
        if gassed:
            gl_lbl = QLabel("Needs a rest: " + ", ".join(gassed))
            style_text(gl_lbl, tone_color('red'), 13, 600)
            gl_lbl.setWordWrap(True)
            gl.addWidget(gl_lbl)
        content.addWidget(gcard)

        # --- Condition table ---
        content.addWidget(section_title("Player condition"))
        content.addWidget(explainer_label(
            "Condition is wear over the season (0-100). Energy is what he "
            "has left for the next game. Risk is his chance of getting "
            "hurt next to a fresh player's (1.00)."))

        # P8 clipping film: 734px of columns in a 1600px window --
        # table hugged the left 40% and names truncated. Wider
        # PLAYER column + a real minimum width; _fit_tables then
        # distributes the remaining slack.
        table = make_table(
            ["PLAYER", "POS", "COND", "TIER", "ENERGY", "RISK", "LAST TOI"],
            [420, 72, 96, 140, 110, 96, 120], sortable=False)
        table.setMinimumWidth(1054)
        from PySide6.QtCore import Qt as _Qt
        _tier_pill = {"FRESH": ("#14532d", "#bbf7d0"),
                      "GOOD": ("#263449", "#f1f5f9"),
                      "WORN": ("#713f12", "#fde68a"),
                      "GASSED": ("#7f1d1d", "#fecaca")}
        try:
            from native_ui.team_colors import colors as _tc
            team_colours = _tc(getattr(team, "team_name", "") or "")
        except Exception:
            team_colours = None
        table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            tier_item = QTableWidgetItem(r["tier"])
            bg, fg = _tier_pill.get(r["tier"], ("#263449", "#c7d0e0"))
            tier_item.setData(_Qt.UserRole + 2, bg)
            tier_item.setData(_Qt.UserRole + 3, fg)
            tier_item.setTextAlignment(_Qt.AlignCenter)
            risk_item = QTableWidgetItem(f"{r['risk']:.2f}")
            if r["risk"] >= 1.25:
                risk_item.setData(_Qt.UserRole + 2, "#7f1d1d")
                risk_item.setData(_Qt.UserRole + 3, "#fecaca")
            elif r["risk"] >= 1.10:
                risk_item.setData(_Qt.UserRole + 2, "#713f12")
                risk_item.setData(_Qt.UserRole + 3, "#fde68a")
            risk_item.setTextAlignment(_Qt.AlignCenter)
            vals = [r["name"], r["pos"], f"{r['cond']:.0f}", None,
                    f"{r['energy']:.0f}", None,
                    f"{r['last_toi']:.0f}"]
            for j, v in enumerate(vals):
                if j == 3:
                    table.setItem(i, j, tier_item)
                elif j == 5:
                    table.setItem(i, j, risk_item)
                else:
                    table.setItem(i, j, QTableWidgetItem(v))
            # Portrait + jersey # + pos pill. This used to pass
            # player=None, so the identity half never rendered.
            decorate_player_row(table, i, r["player"], 0, 1,
                                team_colours=team_colours)
        table.setMinimumHeight(min(440, 30 + 26 * max(len(rows), 1)))
        content.addWidget(table)
        content.addStretch()
