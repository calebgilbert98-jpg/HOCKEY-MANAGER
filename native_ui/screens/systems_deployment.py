"""Systems: who gets the ice (read-only).

Read-only over deployment_policy: the coach's deployment policy in
effect (style, concentration, soft-cap triggers), per-line deployment
shares for a neutral (0-0, 1st period) game state, honored GM advice,
and the cap exceptions. Numbers come straight from
deployment_policy.deployment_weights; nothing here simulates.
"""
from PySide6.QtWidgets import (QGridLayout, QLabel, QFrame, QVBoxLayout,
                               QHBoxLayout, QScrollArea, QWidget)

from .base import BaseScreen
from .history_book import bar, man_row
from .systems_common import user_team, no_game_label, clear_layout
from .tactics_boards import text, tile
from .systems_common import systems_nav_bar
from .base import portrait


class SystemsDeploymentScreen(BaseScreen):
    """Ice-Time Deployment -- the coach's ice plan at a neutral state."""

    title = "Deployment"

    #: Neutral game state: the coach's BASE policy, before score/clock tilt it.
    _NEUTRAL_STATE = {
        "score_diff": 0, "period": 1, "clock": 1200.0,
        "is_playoff": False, "must_win": False, "bench_short": False,
        "ot_marathon": False, "is_home": True,
    }

    _GROUPS = [
        ("F", "First line|Second line|Third line|Fourth line"),
        ("D", "First pair|Second pair|Third pair"),
        ("PP", "First power play|Second power play"),
        ("PK", "First penalty kill|Second penalty kill"),
    ]

    _CONC_LABELS = [
        (0.70, "rides his top men hard"),
        (0.55, "leans on his top men"),
        (0.38, "gives his best a little more"),
        (0.00, "rolls four lines and three pairs"),
    ]

    @classmethod
    def _concentration_label(cls, c):
        for cutoff, label in cls._CONC_LABELS:
            if c >= cutoff:
                return label
        return "gives his best a little more"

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

    def refresh(self):
        content = getattr(self, "_content", None)
        if content is None:
            return
        clear_layout(content)
        team = user_team(self.game)
        if team is None:
            content.addWidget(no_game_label())
            content.addStretch()
            return

        coach, coach_name, style_label = None, "Your coach", "Balanced"
        style_key = "balanced"
        family = "balanced"
        try:
            import deployment_policy as dp
        except Exception:
            dp = None
        if dp is not None:
            try:
                coach = dp._head_coach_for(team)
                if coach is not None:
                    first = getattr(coach, "first_name", "") or ""
                    last = getattr(coach, "last_name", "") or ""
                    coach_name = f"{first} {last}".strip() or "Your coach"
                    try:
                        import reputation_system as rs
                        cs = rs.coach_style(coach) or {}
                        style_key = cs.get("key", "balanced")
                        style_label = cs.get("label", "Balanced")
                    except Exception:
                        pass
                try:
                    import tactics as tx
                    family = tx.team_family(team) or "balanced"
                except Exception:
                    pass
            except Exception:
                pass
        if family not in ("pressure", "structure", "balanced"):
            family = "balanced"

        w = {}
        if dp is not None:
            try:
                w = dp.deployment_weights(team, {"key": style_key}, family,
                                          dict(self._NEUTRAL_STATE)) or {}
            except Exception:
                w = {}
        meta = w.get("meta") or {}
        conc = float(meta.get("concentration") or 0.4)

        # --- the man who decides ---
        top = QFrame()
        top.setObjectName("tile")
        tl = QHBoxLayout(top)
        tl.setContentsMargins(16, 12, 16, 12)
        tl.setSpacing(16)
        pic = portrait(coach, 92) if coach is not None else None
        if pic is not None:
            face = QLabel()
            face.setPixmap(pic)
            tl.addWidget(face)
        words = QVBoxLayout()
        words.setSpacing(4)
        words.addWidget(text(
            f"{coach_name} {self._concentration_label(conc)}",
            "text_strong", 19, 700))
        words.addWidget(text(
            f"{style_label} coach, {family} hockey. This is his plan at "
            "0-0: behind, he shortens his bench; a tired man gives some "
            "of his ice away.", "muted", 13))
        words.addWidget(bar(conc, "gold" if conc >= 0.55 else "accent"))
        ends = QHBoxLayout()
        ends.addWidget(text("Everyone plays", "muted", 11, wrap=False))
        ends.addStretch()
        ends.addWidget(text("The stars play", "muted", 11, wrap=False))
        words.addLayout(ends)
        tl.addLayout(words, 3)
        asked = QVBoxLayout()
        asked.addWidget(text("What you asked of him", "text_strong", 14, 700))
        advice = self._advice(dp, team)
        for line in advice or ["Nothing yet. Ask on the Morale page's "
                               "Coach tab."]:
            asked.addWidget(text(line, "text_soft" if advice else "muted",
                                 12))
        asked.addStretch()
        tl.addLayout(asked, 2)
        content.addWidget(top)

        # --- every unit with its men ---
        from condition_system import get_condition
        grid = QGridLayout()
        grid.setSpacing(12)
        for gkey, names in self._GROUPS:
            names, shares = names.split("|"), w.get(gkey) or []
            even = 1.0 / len(names)
            small = gkey in ("PP", "PK")
            for i, name in enumerate(names):
                share = float(shares[i]) if i < len(shares) else 0.0
                men = self._men(dp, team, gkey, i + 1)
                box, bl = tile(name)
                line = QHBoxLayout()
                line.addWidget(text(f"{share * 100:.0f}% of the ice",
                                    "good" if share > even + 0.02 else
                                    "muted" if share < even - 0.02 else
                                    "text_soft", 13, 600, wrap=False))
                line.addStretch()
                bl.addLayout(line)
                bl.addWidget(bar(min(1.0, share / 0.45 if not small
                                     else share),
                                 "good" if share > even else "accent"))
                for p in men:
                    last = float(getattr(p, "_w3_last_toi_min", 0) or 0)
                    bl.addWidget(man_row(
                        p, f"{last:.0f} min last game" if last else
                        f"Condition {get_condition(p):.0f}", "text_soft",
                        self._open, 34))
                if not men:
                    bl.addWidget(text("Nobody here", "muted", 12))
                bl.addStretch()
                if gkey == "F":
                    grid.addWidget(box, 0, i * 3, 1, 3)
                elif gkey == "D":
                    grid.addWidget(box, 1, i * 4, 1, 4)
                else:
                    grid.addWidget(box, 2, (i + 2 * (gkey == "PK")) * 3,
                                   1, 3)
        content.addLayout(grid)
        content.addStretch()

    def _open(self, player):
        show = getattr(self.main_window, "show_player", None)
        if callable(show):
            show(player)

    @staticmethod
    def _men(dp, team, kind, unit):
        try:
            return dp._unit_players(getattr(team, "lineup", None) or {},
                                    kind, unit)
        except Exception:
            return []

    @staticmethod
    def _advice(dp, team):
        try:
            got = dp._honored_advice(team) or {}
            names = {v: k for k, v in dp._ADVICE_LABELS.items()}
            out = sorted(str(names.get(k, k)).replace("_", " ").capitalize()
                         for k in got.get("keys", ()))
            by_id = {p.id: p.full_name for p in team.roster}
            return out + [f"More ice for {by_id[i]}"
                          for i in got.get("featured_ids", ()) if i in by_id]
        except Exception:
            return []
