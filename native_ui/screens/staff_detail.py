"""Staff detail screen: profile for one coach/staff member, in the
player-card design (tile header, hero tiles, Overview-first tabs).

Overview carries stat cards, the contract panel and read-only
attribute panels on the player-card bar scale/ramp. Detail tabs
(role-conditional): Standing, Personality, Record, Track Record,
Analytics.

The Negotiate button opens the extension-negotiation modal: year term as
pill buttons (1-5, not a slider), salary line edit with a debounced live
acceptance-chance preview, Offer/Close buttons. Applies directly via
staff.negotiate_contract -- no HTTP round-trip.
"""
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTabWidget,
    QFrame, QGridLayout, QDialog, QLineEdit, QButtonGroup,
    QTableWidget, QTableWidgetItem, QHeaderView,
    QScrollArea,
)
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor

from .base import BaseScreen, clear_layout, clear_tab_pages
from native_ui.theme import TOKENS, style_text
from .staff import (
    _safe, _staff_name, _staff_role_value, _staff_role_name,
    _fmt_money,
)
from ..widgets.attribute_bar import AttributeBar
from native_ui.dialogs import modal


# ----------------------------------------------------------------------
# Detail-tab builders (web_ui/screens/staff_detail.py _staff_tabs parity)
# ----------------------------------------------------------------------

# Card-width labels (full names clipped at panel width); the bar
# tooltip carries the short label + value, group footer the same.
_ATTR_LABELS = {
    "coaching_forwards": "Coaching Fwds",
    "coaching_defensemen": "Coaching Def",
    "coaching_goalies": "Coaching Goalies",
    "attacking_coaching": "Attacking",
    "defensive_coaching": "Defensive",
    "technical_coaching": "Technical",
    "mental_coaching": "Mental",
    "tactical_knowledge": "Tactical",
    "game_preparation": "Game Prep",
    "match_preparation": "Match Prep",
    "working_with_youngsters": "Youngsters",
    "player_development": "Development",
    "judging_player_ability": "Judging Ability",
    "judging_player_potential": "Judging Potential",
    "man_management": "Man Mgmt",
    "level_of_discipline": "Discipline Level",
    "media_handling": "Media",
}

_STAFF_ATTR_GROUPS = [
    ("Coaching", ["coaching_forwards", "coaching_defensemen",
                  "coaching_goalies", "attacking_coaching",
                  "defensive_coaching", "technical_coaching",
                  "mental_coaching"]),
    ("Tactical", ["tactical_knowledge", "game_preparation",
                  "match_preparation"]),
    ("Development", ["working_with_youngsters", "player_development",
                     "judging_player_ability", "judging_player_potential"]),
    ("Management", ["man_management", "motivating", "discipline",
                    "level_of_discipline", "media_handling"]),
    ("Personality", ["leadership", "determination", "adaptability"]),
]


def _staff_tabs(s):
    """Attribute/standing/personality/role-conditional tabs. Never raises."""
    tabs = {}
    # -- Attributes --
    attr_groups = []
    for label, attrs in _STAFF_ATTR_GROUPS:
        items = []
        for a in attrs:
            v = _safe(lambda: getattr(s, a, None))
            if isinstance(v, (int, float)) and v > 0:
                # Native staff attributes are 1-100 (generation
                # floors at 25). A value <=20 can only be a legacy
                # EHM-style 1-20 entry (the old edit dialog invited
                # exactly that); display it on the 1-100 scale.
                if v <= 20:
                    v = v * 5
                items.append({
                    "name": _ATTR_LABELS.get(
                        a, a.replace("_", " ").title()),
                    "value": int(v)})
        if items:
            attr_groups.append({"label": label, "items": items})
    tabs["attributes"] = attr_groups
    # -- Standing --
    standing = []
    try:
        import reputation_system as _rs
        st = _rs.room_status(s)
        if isinstance(st, dict):
            level = st.get("level", "Secure")
            risk = float(st.get("risk", 0.0) or 0.0)
            standing.append({"text": "Room standing: %s (%.0f%% "
                                     "losing-the-room risk)"
                                     % (level, risk * 100),
                             "kind": "warn" if risk >= 0.45 else "info"})
    except Exception:
        pass
    try:
        if _staff_role_name(s) == "HEAD_COACH":
            standing.append({
                "text": "GM trust: %d/100" % int(
                    getattr(s, "gm_trust", 70) or 70),
                "kind": "info"})
    except Exception:
        pass
    try:
        eff = getattr(s, "assistant_effect", None)
        if eff:
            standing.append({"text": "Assistant effectiveness: %.0f"
                                     % float(eff), "kind": "ok"})
    except Exception:
        pass
    try:
        cn = getattr(s, "control_need", None)
        if cn is not None:
            standing.append({"text": "Control need: %.0f/100" % float(cn),
                             "kind": "info"})
    except Exception:
        pass
    tabs["standing"] = standing or [{"text": "No standing data recorded.",
                                     "kind": "info"}]
    # -- Personality --
    personality = {"style": "", "style_description": "", "lines": []}
    try:
        import reputation_system as _rs
        style = _rs.coach_style(s)
        personality["style"] = _safe(lambda: style.get("label", ""), "")
        personality["style_description"] = _safe(
            lambda: style.get("description", ""), "")
    except Exception:
        pass
    ambition_text = {
        "stanley_cup": "Burning to win the Stanley Cup.",
        "climb": "Climbing -- wants a bigger chair.",
        "developer": "Lives to develop young players.",
        "hometown": "Dreams of coaching his hometown team.",
        "lifer": "A lifer -- happy wherever the game takes him.",
    }.get(str(getattr(s, "ambition", "") or ""), "")
    if ambition_text:
        personality["lines"].append("Ambition: " + ambition_text)
    fav = _safe(lambda: getattr(s, "favorite_team", None))
    if fav:
        personality["lines"].append("Boyhood team: " + str(fav))
    try:
        cn = float(getattr(s, "control_need", 50))
        personality["lines"].append(
            "Runs the room his way -- needs full control." if cn >= 75
            else "Comfortable sharing the room with his staff." if cn >= 45
            else "Collaborative -- delegates freely to assistants.")
    except Exception:
        pass
    try:
        mot = float(getattr(s, "motivating", 50))
        disc = float(getattr(s, "discipline", 50))
        if mot >= 75 and disc >= 75:
            personality["lines"].append(
                "Demanding and inspiring in equal measure.")
        elif mot >= 75 and disc < 60:
            personality["lines"].append("An arm-around-the-shoulder motivator.")
        elif disc >= 75 and mot < 60:
            personality["lines"].append("A demanding disciplinarian.")
        elif mot < 45 and disc < 45:
            personality["lines"].append(
                "Hands-off -- lets the leaders run the room.")
    except Exception:
        pass
    tabs["personality"] = personality
    # -- role-conditional tabs --
    try:
        from game_classes import StaffRole as _SR
        role = getattr(s, "role", None)
        scout_roles = {_SR.HEAD_SCOUT, _SR.PROFESSIONAL_SCOUT,
                       _SR.AMATEUR_SCOUT, _SR.EUROPEAN_SCOUT}
        is_scout = role in scout_roles
        is_director = role == _SR.ANALYTICS_DIRECTOR
        try:
            import coach_records as _crw
            is_coach = _crw.is_coaching_role(s)
        except Exception:
            is_coach = False
    except Exception:
        is_scout = is_director = is_coach = False
    if is_coach:
        tabs["record"] = _coaching_record_tab(s)
    if is_scout:
        tabs["track_record"] = _track_record_tab(s)
    if is_director:
        tabs["analytics"] = _analytics_tab(s)
    return tabs


def _coaching_record_tab(s):
    """Record page: year-by-year W-L-OTL, playoff results, honours."""
    out = {"totals": "", "honours": [], "seasons": []}
    try:
        import coach_records as _cr
        record = list(getattr(s, "career_record", None) or [])
        t = _cr.career_totals(record)
        out["totals"] = ("%d-%d-%d (%.3f) over %d seasons · %d Stanley Cups "
                         "· %d Jack Adams" % (
                             t["w"], t["l"], t["otl"], t["win_pct"],
                             t["seasons"], t["cups"], t["adams"]))
        for e in reversed(record):
            if not isinstance(e, dict):
                continue
            out["seasons"].append({
                "season": str(e.get("season", "?")),
                "team": str(e.get("team", "?"))[:26],
                "role": str(e.get("role", "?"))[:18],
                "wl": "%s-%s-%s" % (e.get("w", 0), e.get("l", 0),
                                    e.get("otl", 0)),
                "playoffs": str(e.get("playoff", "?"))[:28],
                "cup": e.get("playoff") == "Won Stanley Cup",
                "adams": bool(e.get("jack_adams")),
            })
    except Exception:
        pass
    try:
        import accolades as _acc
        for label, years in _acc.group_accolades(s) or []:
            out["honours"].append("%s Winner: %s" % (label, ", ".join(years)))
    except Exception:
        pass
    return out


def _track_record_tab(s):
    """Track Record page: graded calls, hit rate, recent reads."""
    out = {"record_line": "", "history": []}
    try:
        import analytics_scouting as _as
        _as.ensure_analytics_fields(s)
        out["record_line"] = str(_as.scout_record_line(s) or "")
        hist = list(reversed(list(getattr(s, "tip_history", []) or [])))[-8:]
        for h in hist:
            try:
                res = h.get("result", "?")
                out["history"].append({
                    "mark": ("hit" if res == "hit" else "miss"
                             if res == "miss" else "pending"),
                    "player": h.get("player_name", h.get("player", "?")),
                    "kind": h.get("kind", ""),
                    "date": h.get("date", ""),
                })
            except Exception:
                continue
    except Exception:
        pass
    return out


def _analytics_tab(s):
    """Analytics page: what the director's department does for the club."""
    out = {"quality": 0, "tier": "", "club_quality": None,
           "refresh_days": None, "note": ""}
    try:
        import analytics_scouting as _as
        import advanced_metrics as _am
        personal = _as.analytics_director_quality(s)
        tier = _as.department_tier_label(personal)
        out.update(quality=int(personal), tier=str(tier))
        out["refresh_days"] = int(_am.department_refresh_days(personal))
        out["note"] = ("A better department sharpens the picture, never the "
                       "players: tighter confidence intervals on modeled "
                       "metrics, fresher model snapshots, less visible "
                       "noise. Box-score facts stay exact at every tier.")
    except Exception:
        pass
    return out


def _staff_offer_chance(game, s, salary):
    """Acceptance-chance estimate (desktop StaffContractView parity)."""
    try:
        from game_classes import staff_market_ask, to_100_scale
        import reputation_system as _rs
        gm = getattr(game, "game_manager", None) or game
        team = getattr(gm, "user_team", None) or \
            getattr(game, "user_team", None)
        ask = staff_market_ask(s)
        salary_mult = salary / max(1, ask)
        try:
            rating = to_100_scale(getattr(s, "overall_rating", 60) or 60)
        except Exception:
            rating = 60
        prestige = _safe(lambda: getattr(team, "prestige", 50), 50)
        base = (0.45 + (salary_mult - 1.0) * 1.4
                + (prestige - 50) / 400 - (rating - 60) / 600)
        try:
            base += _rs.gm_staff_accept_delta(team) if team else 0
        except Exception:
            pass
        return max(0.05, min(0.98, base))
    except Exception:
        return 0.5


def _negotiation_preview(game, s):
    """Demands + budget preview data (api_staff_negotiate_preview parity)."""
    gm = getattr(game, "game_manager", None) or game
    team = getattr(gm, "user_team", None) or getattr(game, "user_team", None)
    salary = int(_safe(lambda: getattr(s, "salary", 0), 0) or 0)
    rep = float(_safe(lambda: getattr(s, "reputation", 10), 10) or 10)
    ask_min = int(salary * (0.8 + rep / 10 * 0.1))
    ask_max = int(salary * (1.2 + rep / 10 * 0.2))
    try:
        from game_classes import staff_market_ask
        market_ask = int(staff_market_ask(s))
    except Exception:
        market_ask = ask_min
    budget = None
    if team is not None:
        budget = _safe(lambda: team.staff_budget_remaining(), None)
    return {
        "current_salary": salary,
        "current_years": int(
            _safe(lambda: getattr(s, "contract_years", 0), 0) or 0),
        "ask_min": ask_min, "ask_max": ask_max, "market_ask": market_ask,
        "budget_remaining": budget,
    }


# ----------------------------------------------------------------------
# Screen
# ----------------------------------------------------------------------

class StaffDetailScreen(BaseScreen):
    """Profile for one staff member -- same card design as the
    player profile (Caleb 2026-12-29): tile header with initials
    portrait, pills, strip and OVR hero tiles; action row; tabs
    with Overview first (stat cards + contract panel + attribute
    panels on the player-card 40-100 bar scale, red/white/green/
    gold ramp). Attributes are read-only: there is no commissioner
    mode, so no edit dialog (the old one mislabelled native 1-100
    values as a 1-20 scale)."""

    title = "Staff"

    def __init__(self, game, main_window, parent=None):
        self._staff = None
        self._tabs = None
        super().__init__(game, main_window, parent)

    def set_staff(self, staff):
        """Set the staff member to display and reload."""
        self._staff = staff
        self.refresh()

    # --- build (player_profile._build_body parity) -------------------
    def _build_header(self):
        # Staff name header below replaces the generic screen title.
        pass

    def _build_body(self):
        self._layout.setContentsMargins(14, 6, 14, 6)
        self._layout.setSpacing(4)
        header = QFrame()
        header.setObjectName("tile")
        self._header_frame = header
        hl = QHBoxLayout(header)
        hl.setContentsMargins(16, 8, 16, 8)
        hl.setSpacing(16)
        self._portrait = QLabel("?")
        self._portrait.setFixedSize(84, 84)
        self._portrait.setAlignment(Qt.AlignCenter)
        style_text(self._portrait, "muted", 30, 800,
                   extra=f"background: {TOKENS['surface']};"
                         " border-radius: 12px;")
        hl.addWidget(self._portrait)
        info = QVBoxLayout()
        info.setSpacing(5)
        self._name_lbl = QLabel("--")
        style_text(self._name_lbl, "text_strong", 30, 800,
                   extra="background: transparent;")
        info.addWidget(self._name_lbl)
        self._pills = QHBoxLayout()
        self._pills.setSpacing(6)
        self._pills.addStretch()
        info.addLayout(self._pills)
        self._role_lbl = QLabel("")
        style_text(self._role_lbl, "text_soft", 14, 600,
                   extra="background: transparent;")
        self._role_lbl.setWordWrap(True)
        info.addWidget(self._role_lbl)
        self._strip2 = QLabel("")
        style_text(self._strip2, "muted", 12, None,
                   extra="background: transparent;")
        self._strip2.setWordWrap(True)
        info.addWidget(self._strip2)
        hl.addLayout(info, 1)
        self._hero_tiles = QHBoxLayout()
        self._hero_tiles.setSpacing(10)
        hl.addLayout(self._hero_tiles)
        from .base import make_home_button
        self._home_btn = make_home_button(self)
        hl.addWidget(self._home_btn, 0, Qt.AlignTop)
        self._layout.addWidget(header)

        # Action row, like the player card's.
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self._neg_btn = QPushButton("Negotiate Contract")
        self._neg_btn.setObjectName("primary-btn")
        self._neg_btn.setCursor(Qt.PointingHandCursor)
        self._neg_btn.setMinimumHeight(32)
        self._neg_btn.clicked.connect(self._show_negotiate)
        btn_row.addWidget(self._neg_btn)
        btn_row.addStretch()
        self._layout.addLayout(btn_row)

        self._tabs = QTabWidget()
        self._tabs.setObjectName("sd-tabs")
        self._layout.addWidget(self._tabs, 1)

    # --- small widget helpers (player card parity) --------------------
    def _section_title(self, text):
        lab = QLabel(text.upper())
        style_text(lab, "text_strong", 14, 800,
                   extra="letter-spacing: 1px; background: transparent;")
        return lab

    def _kv(self, k, v):
        lab = QLabel()
        style_text(lab, None, 13, None, extra="background: transparent;")
        lab.setText(f"<span style='color:{TOKENS['muted']}'>{k}:</span> "
                    f"<b style='color:{TOKENS['text_strong']}'>{v}</b>")
        lab.setWordWrap(True)
        return lab

    def _card(self):
        card = QFrame()
        card.setObjectName("tile")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 8, 16, 10)
        lay.setSpacing(6)
        return card, lay

    def _hero_tile(self, value, label, color, width=104):
        tile = QFrame()
        tile.setObjectName("tile")
        tile.setFixedSize(width, 84)
        tile.setStyleSheet(
            f"QFrame#tile {{ background: {TOKENS['surface']};"
            f" border: 1px solid {TOKENS['border_strong']};"
            f" border-top: 4px solid {color}; border-radius: 10px; }}")
        v = QVBoxLayout(tile)
        v.setContentsMargins(6, 6, 6, 6)
        v.setSpacing(0)
        num = QLabel(str(value))
        num.setAlignment(Qt.AlignCenter)
        num.setWordWrap(True)
        style_text(num, color, 34 if len(str(value)) <= 3 else 20, 800,
                   extra="background: transparent;")
        cap = QLabel(label)
        cap.setAlignment(Qt.AlignCenter)
        style_text(cap, "muted", 11, 800,
                   extra="letter-spacing: 1px; background: transparent;")
        v.addWidget(num)
        v.addWidget(cap)
        return tile

    def _hero_row(self, lay, items):
        row = QHBoxLayout()
        row.setSpacing(10)
        for value, label, colour in items:
            tile = QFrame()
            tile.setObjectName("tile")
            tv = QVBoxLayout(tile)
            tv.setContentsMargins(14, 8, 14, 8)
            tv.setSpacing(0)
            val = QLabel(str(value))
            style_text(val, colour, 30, 800,
                       extra="background: transparent;")
            val.setAlignment(Qt.AlignCenter)
            tv.addWidget(val)
            lab = QLabel(str(label).upper())
            style_text(lab, "muted", 11, 700,
                       extra="background: transparent;"
                             " letter-spacing: 1px;")
            lab.setAlignment(Qt.AlignCenter)
            lab.setWordWrap(True)
            tv.addWidget(lab)
            row.addWidget(tile, 1)
        lay.addLayout(row)

    def _stat_cards(self, lay, items):
        grid = QGridLayout()
        grid.setSpacing(10)
        for i, (label, value) in enumerate(items):
            card = QFrame()
            card.setObjectName("tile")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(16, 8, 16, 8)
            cl.setSpacing(0)
            lv = QLabel(str(value))
            style_text(lv, "text_strong", 28, 800,
                       extra="background: transparent;")
            kv = QLabel(str(label))
            style_text(kv, "muted", 12, 700)
            cl.addWidget(lv)
            cl.addWidget(kv)
            grid.addWidget(card, 0, i)
        lay.addLayout(grid)

    # --- refresh ------------------------------------------------------
    def refresh(self):
        s = self._staff
        if s is None:
            # Density: never a blank page; default to the head coach
            # (or first staff member) of the user's club.
            try:
                from .base import user_team
                team = user_team(self.game)
                pool = list(getattr(team, "staff", []) or []) if team else []

                def _is_hc(x):
                    role = getattr(x, "role", "")
                    role = getattr(role, "value", str(role)).lower()
                    return "head" in role and "coach" in role
                s = next((x for x in pool if _is_hc(x)),
                         pool[0] if pool else None)
                self._staff = s
            except Exception as e:
                print(f"[staff_detail] default staff failed: {e}")
            if s is None:
                self._name_lbl.setText("No staff on the team")
                self._role_lbl.setText(
                    "Hire staff from the Staff screen to see profiles here.")
                return
        self._fill_header(s)
        self._render_tabs(s)

    def _fill_header(self, s):
        from native_ui.palette import rating_color
        name = _staff_name(s)
        self._name_lbl.setText(name)
        parts = [p for p in name.replace(".", " ").split() if p]
        initials = "".join(p[0] for p in parts[:2]).upper() or "?"
        self._portrait.setText(initials)

        # Team-colour identity: neutral panel, club colour accent
        # rule only (same call as the player card).
        try:
            from .base import user_team
            from native_ui.team_colors import colors as _tc
            team = user_team(self.game)
            _tname = getattr(team, "team_name", "") or ""
            _c = _tc(_tname)
            self._header_frame.setStyleSheet(
                f"QFrame#tile {{ border: 1px solid {TOKENS['border']};"
                f" border-left: 6px solid {_c['primary']};"
                f" background: {TOKENS['panel_alt']};"
                f" border-radius: 12px; }}")
            style_text(self._portrait, "text_strong", 30, 800,
                       extra=f"background:{TOKENS['surface']};"
                             f" border:2px solid {_c['primary']};"
                             " border-radius:12px;")
            self._team_chip = (_tname, _c)
        except Exception as e:
            print(f"[staff_detail] team identity failed: {e}")
            self._team_chip = None

        clear_layout(self._pills, keep_stretch=True)

        def add_pill(text, fg=None):
            if not text:
                return
            pill = QLabel(str(text))
            style_text(pill, fg or TOKENS["muted"], 12, 700,
                       extra=f"background:{TOKENS['surface']};"
                             f" border:1px solid {TOKENS['border']};"
                             " border-radius:10px; padding:2px 9px;")
            self._pills.insertWidget(self._pills.count() - 1, pill)

        if getattr(self, "_team_chip", None) and self._team_chip[0]:
            _tn, _c = self._team_chip
            chip = QLabel(f"{_c['abbr']}  {_tn}")
            style_text(chip, _c['on_primary'], 12, 800,
                       extra=f"background:{_c['primary']};"
                             " border-radius:4px;"
                             f" border:1px solid {_c['secondary']};"
                             " padding:2px 9px;")
            self._pills.insertWidget(0, chip)
        add_pill(_staff_role_value(s), TOKENS["text_strong"])
        dept = _safe(lambda: getattr(s, "department", ""), "") or ""
        if dept and dept.lower() not in _staff_role_value(s).lower():
            add_pill(dept)
        age = _safe(lambda: getattr(s, "age", 0), 0) or 0
        if age:
            add_pill(f"Age {age}")
        nat = _safe(lambda: getattr(s, "nationality", ""), "") or ""
        if nat:
            add_pill(nat)
        spec = _safe(lambda: getattr(s, "specialty", ""), "") or ""
        if spec:
            add_pill(spec)

        salary = _safe(lambda: getattr(s, "salary", 0), 0) or 0
        cy = _safe(lambda: getattr(s, "contract_years", 0), 0) or 0
        strip = [_staff_role_value(s)]
        if salary:
            strip.append(f"{_fmt_money(salary)} / yr")
        if cy:
            strip.append(f"{cy} yr{'s' if cy != 1 else ''} left")
        self._role_lbl.setText("   \u2022   ".join(strip))
        exp = _safe(lambda: getattr(s, "experience", 0), 0) or 0
        ywt = _safe(lambda: getattr(s, "years_with_team", 0), 0) or 0
        bits = []
        if exp:
            bits.append(f"{exp} yrs experience")
        if ywt:
            bits.append(f"{ywt} yrs with team")
        morale = _safe(lambda: getattr(s, "morale", 0), 0) or 0
        if morale:
            bits.append(f"Morale {morale}")
        self._strip2.setText("   \u2022   ".join(bits))

        clear_layout(self._hero_tiles)
        rating = _safe(lambda: getattr(s, "overall_rating", 0), 0) or 0
        if rating:
            self._hero_tiles.addWidget(
                self._hero_tile(int(rating), "OVR",
                                rating_color(rating)))
        rep = _safe(lambda: getattr(s, "reputation", 0), 0) or 0
        if rep:
            self._hero_tiles.addWidget(
                self._hero_tile(int(rep), "REPUTATION",
                                rating_color(rep)))
        self._hero_tiles.addWidget(
            self._hero_tile(_staff_role_value(s), "ROLE",
                            TOKENS["text_strong"], width=150))

    def _render_tabs(self, s):
        clear_tab_pages(self._tabs)  # clear() leaks pages (+124/refresh)
        tabs = _staff_tabs(s)
        # Overview first, like the player card; attributes live there.
        order = ["overview", "standing", "personality", "record",
                 "track_record", "analytics"]
        labels = {"overview": "Overview", "standing": "Standing",
                  "personality": "Personality", "record": "Record",
                  "track_record": "Track Record",
                  "analytics": "Analytics"}
        for k in order:
            if k != "overview" and k not in tabs:
                continue
            page = self._render_tab_page(k, tabs.get(k), s, tabs)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            self._tabs.addTab(scroll, labels[k])

    def _render_overview(self, s, tabs, lay):
        from native_ui.palette import rating_color
        # Top band: stat cards left, contract panel right (player
        # overview parity).
        top = QHBoxLayout()
        top.setSpacing(12)
        left = QVBoxLayout()
        left.setSpacing(4)
        left.addWidget(self._section_title("Staff Stats"))
        self._stat_cards(left, [
            ("EXP", f"{_safe(lambda: getattr(s, 'experience', 0), 0)}y"),
            ("AGE", _safe(lambda: getattr(s, "age", 0), 0) or "—"),
            ("MORALE", _safe(lambda: getattr(s, "morale", 0), 0) or "—"),
            ("WITH TEAM",
             f"{_safe(lambda: getattr(s, 'years_with_team', 0), 0)}y"),
        ])
        top.addLayout(left, 5)
        panel, pv = self._card()
        pv.addWidget(self._section_title("Contract"))
        cy = _safe(lambda: getattr(s, "contract_years", 0), 0) or 0
        rows = [
            ("Role", _staff_role_value(s)),
            ("Salary", _fmt_money(_safe(
                lambda: getattr(s, "salary", 0), 0))),
            ("Term", f"{cy} yr{'s' if cy != 1 else ''} left"
             if cy else "—"),
            ("Years with team", _safe(
                lambda: getattr(s, "years_with_team", 0), 0) or "—"),
            ("Nationality", _safe(
                lambda: getattr(s, "nationality", ""), "") or "—"),
            ("Specialty", _safe(
                lambda: getattr(s, "specialty", ""), "") or "—"),
            ("Reputation", _safe(
                lambda: getattr(s, "reputation", ""), "") or "—"),
        ]
        cgrid = QGridLayout()
        cgrid.setHorizontalSpacing(22)
        cgrid.setVerticalSpacing(2)
        for i, (k, v) in enumerate(rows):
            cgrid.addWidget(self._kv(k, v), i // 3, i % 3)
        pv.addLayout(cgrid)
        pv.addStretch()
        top.addWidget(panel, 4)
        lay.addLayout(top)

        # Attribute groups: dense panels, card bars (40-100 fill,
        # red/white/green/gold), group avg + top/low footer -- the
        # player overview attribute grid, staff edition. Read-only.
        lay.addWidget(self._section_title(
            "Attributes  \u00b7  bar scale 40\u2013100"))
        data = tabs.get("attributes") or []
        if not data:
            lay.addWidget(QLabel("No attribute data."))
            return
        grid = QGridLayout()
        grid.setSpacing(12)
        all_vals = []
        for gi, group in enumerate(data):
            card, cl = self._card()
            cl.setSpacing(1)
            head = QHBoxLayout()
            sub = QLabel(group["label"].upper())
            style_text(sub, "text_strong", 15, 800,
                       extra="letter-spacing: 1px;"
                             " background: transparent;")
            head.addWidget(sub)
            head.addStretch()
            vals = [(it["name"], it["value"]) for it in group["items"]]
            all_vals.extend(vals)
            if vals:
                avg = round(sum(v for _, v in vals) / len(vals))
                avg_lab = QLabel(f"avg {avg}")
                style_text(avg_lab, rating_color(avg), 16, 800,
                           extra="background: transparent;")
                head.addWidget(avg_lab)
            cl.addLayout(head)
            for name_, value in vals:
                cl.addWidget(AttributeBar(name_, value, card=True))
            cl.addStretch()
            if vals:
                hi = max(vals, key=lambda kv: kv[1])
                lo = min(vals, key=lambda kv: kv[1])
                foot = QLabel(f"Top {hi[0]} {hi[1]}   \u00b7   "
                              f"Low {lo[0]} {lo[1]}")
                style_text(foot, "muted", 12, 700,
                           extra="background: transparent;")
                cl.addWidget(foot)
            grid.addWidget(card, gi // 3, gi % 3)
        if len(data) == 5:
            # Sixth cell: room standing, instead of a void panel.
            card, cl = self._card()
            cl.setSpacing(1)
            sub_h = QLabel("ROOM STANDING")
            style_text(sub_h, "text_strong", 15, 800,
                       extra="letter-spacing: 1px;"
                             " background: transparent;")
            cl.addWidget(sub_h)
            colors = {"ok": TOKENS["good"],
                      "warn": TOKENS["danger_light"],
                      "info": TOKENS["muted2"]}
            for line in tabs.get("standing") or []:
                lbl = QLabel(f"•  {line['text']}")
                style_text(lbl, colors.get(line.get('kind'),
                                           TOKENS["muted2"]), 13)
                lbl.setWordWrap(True)
                cl.addWidget(lbl)
            cl.addStretch()
            grid.addWidget(card, 1, 2)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        lay.addLayout(grid, 1)
        if all_vals:
            ranked = sorted(all_vals, key=lambda kv: kv[1],
                            reverse=True)
            top5 = "   ".join(f"{n} {v}" for n, v in ranked[:5])
            bot5 = "   ".join(f"{n} {v}" for n, v in ranked[-5:][::-1])
            tile, tv = self._card()
            row = QHBoxLayout()
            row.setSpacing(28)
            for title, body, color in (
                    ("STRENGTHS", top5, TOKENS["good"]),
                    ("WATCH", bot5, TOKENS["danger_light"])):
                lab = QLabel(
                    f"<span style='color:{color}'><b>{title}</b></span>"
                    f"  <b>{body}</b>")
                style_text(lab, "text_strong", 14, 700,
                           extra="background: transparent;")
                lab.setWordWrap(True)
                row.addWidget(lab, 1)
            tv.addLayout(row)
            lay.addWidget(tile)

    def _render_tab_page(self, key, data, s=None, tabs=None):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(14, 6, 14, 6)
        lay.setSpacing(6)
        lay.setAlignment(Qt.AlignTop)
        if key == "overview":
            self._render_overview(s, tabs or {}, lay)
        elif key == "standing":
            card, cl = self._card()
            cl.addWidget(self._section_title("Standing"))
            colors = {"ok": TOKENS["good"],
                      "warn": TOKENS["danger_light"],
                      "info": TOKENS["muted2"]}
            for line in data:
                lbl = QLabel(f"•  {line['text']}")
                style_text(lbl, colors.get(line.get('kind'),
                                           TOKENS["muted2"]), 13)
                lbl.setWordWrap(True)
                cl.addWidget(lbl)
            cl.addStretch()
            lay.addWidget(card, 1)
        elif key == "personality":
            card, cl = self._card()
            cl.addWidget(self._section_title("Personality"))
            if data.get("style"):
                st = QLabel(data["style"])
                style_text(st, "text_strong", 16, 800)
                cl.addWidget(st)
            if data.get("style_description"):
                sd = QLabel(data["style_description"])
                style_text(sd, "muted2", 13)
                sd.setWordWrap(True)
                cl.addWidget(sd)
            for line in data.get("lines", []):
                ll = QLabel(f"•  {line}")
                style_text(ll, "muted2", 13)
                ll.setWordWrap(True)
                cl.addWidget(ll)
            cl.addStretch()
            lay.addWidget(card, 1)
        elif key == "record":
            # Stats page in player-card language: hero tiles first,
            # then honours + season table.
            seasons = data.get("seasons", [])
            w = l = otl = cups = 0
            for se in seasons:
                try:
                    a, b, c = (int(x) for x in se["wl"].split("-"))
                    w, l, otl = w + a, l + b, otl + c
                except Exception:
                    pass
                cups += 1 if se.get("cup") else 0
            gp = w + l + otl
            pct = f"{(w + 0.5 * otl) / gp:.3f}" if gp else "—"
            self._hero_row(lay, [
                (f"{w}-{l}-{otl}" if gp else "—", "Career W-L-OTL",
                 TOKENS["text_strong"]),
                (pct, "Points %", TOKENS["text_strong"]),
                (len(seasons), "Seasons", TOKENS["text_strong"]),
                (cups, "Stanley Cups", TOKENS["gold"]),
            ])
            card, cl = self._card()
            cl.addWidget(self._section_title("Career Totals"))
            totals = data.get("totals") or (
                "No completed seasons on record yet — the first entry "
                "lands at season rollover.")
            tl = QLabel(totals)
            tl.setWordWrap(True)
            style_text(tl, "text_soft", 13)
            cl.addWidget(tl)
            lay.addWidget(card)

            card2, cl2 = self._card()
            cl2.addWidget(self._section_title("Honours"))
            honours = data.get("honours", [])
            if honours:
                for hon in honours:
                    cl2.addWidget(QLabel(f"🏆  {hon}"))
            else:
                dim = QLabel("No honours banked yet.")
                style_text(dim, "muted2")
                cl2.addWidget(dim)
            lay.addWidget(card2)

            if seasons:
                card3, cl3 = self._card()
                cl3.addWidget(self._section_title("Season by Season"))
                table = QTableWidget()
                table.setColumnCount(6)
                table.setHorizontalHeaderLabels(
                    ["Season", "Team", "Role", "W-L-OTL", "Playoffs", ""])
                table.setRowCount(len(seasons))
                table.verticalHeader().setVisible(False)
                table.setEditTriggers(QTableWidget.NoEditTriggers)
                table.setAlternatingRowColors(True)
                table.horizontalHeader().setSectionResizeMode(
                    QHeaderView.Stretch)
                gold = QColor("#3d3410")
                for r, se in enumerate(seasons):
                    vals = [se["season"], se["team"], se["role"],
                            se["wl"], se["playoffs"],
                            ("🏆" if se["cup"] else "")
                            + (" 🎖" if se["adams"] else "")]
                    for c, val in enumerate(vals):
                        item = QTableWidgetItem(str(val))
                        if se["cup"] or se["adams"]:
                            item.setBackground(gold)
                            item.setForeground(QColor(TOKENS["gold"]))
                        table.setItem(r, c, item)
                cl3.addWidget(table)
                lay.addWidget(card3, 1)
        elif key == "track_record":
            card, cl = self._card()
            cl.addWidget(self._section_title("Scout Track Record"))
            rl = QLabel(data.get("record_line") or
                        "No graded calls yet — a blank ledger.")
            rl.setWordWrap(True)
            style_text(rl, None, 13, 700)
            cl.addWidget(rl)
            note = QLabel(
                "Every read this scout files is graded against what "
                "happens next. A validated breakout banks the club; a "
                "miss plants doubt — and clubs fire scouts under 40% "
                "on 10+ graded calls.")
            note.setWordWrap(True)
            style_text(note, "muted2", 12)
            cl.addWidget(note)
            lay.addWidget(card)
            history = data.get("history", [])
            if history:
                card2, cl2 = self._card()
                cl2.addWidget(self._section_title("Recent Reads"))
                mark_styles = {"hit": ("✓", TOKENS["good"]),
                               "miss": ("✗", TOKENS["danger_light"]),
                               "pending": ("·", TOKENS["muted2"])}
                for hst in history:
                    mark, color = mark_styles.get(
                        hst["mark"], ("·", TOKENS["muted2"]))
                    row = QLabel(
                        f"<span style='color:{color}; font-weight:800; "
                        f"font-size:16px;'>{mark}</span>  "
                        f"{hst['player']} — "
                        f"<span style='color:{TOKENS['muted2']}'>"
                        f"{hst['kind']} read, {hst['date']}</span>")
                    cl2.addWidget(row)
                cl2.addStretch()
                lay.addWidget(card2, 1)
        elif key == "analytics":
            from native_ui.palette import rating_color
            quality = data.get('quality', 0) or 0
            self._hero_row(lay, [
                (f"{quality}/100", "Department Quality",
                 rating_color(quality)),
                (data.get('tier', '') or "—", "Tier", TOKENS["gold"]),
                (data.get('refresh_days') or "—", "Model Refresh (days)",
                 TOKENS["text_strong"]),
            ])
            card, cl = self._card()
            cl.addWidget(self._section_title("Analytics Department"))
            cl.addWidget(AttributeBar("Quality", quality, card=True))
            cq = data.get("club_quality")
            rd = data.get("refresh_days")
            if cq is not None:
                ql = QLabel(
                    f"Club department quality: <b>{cq}/100</b> — models "
                    f"rebuild every {rd} days.")
            else:
                ql = QLabel(
                    f"Would run your department at "
                    f"<b>{quality}/100</b> — models rebuild "
                    f"every {rd} days.")
            style_text(ql, "text_soft", 13)
            cl.addWidget(ql)
            note = QLabel(data.get("note", ""))
            note.setWordWrap(True)
            style_text(note, "muted2", 12)
            cl.addWidget(note)
            cl.addStretch()
            lay.addWidget(card, 1)
        lay.addStretch()
        return page

    # --- negotiation ---------------------------------------------------------
    def _show_negotiate(self):
        if self._staff is None:
            return
        dlg = NegotiateDialog(self, self.game, self._staff)
        modal.exec_dialog(dlg)
        self.refresh()


# ----------------------------------------------------------------------
# Negotiation modal
# ----------------------------------------------------------------------

class NegotiateDialog(QDialog):
    """Extension negotiation: year pills + salary field + live chance.

    Year term is pill buttons (1-5, default 2) -- deliberately not a slider
    (web staff_detail parity). The acceptance-chance preview recomputes on
    salary text change, debounced 350ms via QTimer.
    """

    def __init__(self, parent, game, staff):
        super().__init__(parent)
        self.game = game
        self.staff = staff
        self.years = 2

        name = _staff_name(staff)
        self.setWindowTitle(f"Negotiate — {name}")
        self.setMinimumWidth(520)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        title = QLabel(f"Negotiate — {name}")
        title.setObjectName("dialog-title")
        lay.addWidget(title)

        self._ask_lbl = QLabel("")
        style_text(self._ask_lbl, "muted2", 13)
        self._ask_lbl.setWordWrap(True)
        lay.addWidget(self._ask_lbl)
        self._budget_lbl = QLabel("")
        style_text(self._budget_lbl, "muted2", 12)
        self._budget_lbl.setWordWrap(True)
        lay.addWidget(self._budget_lbl)

        # Contract length: pill buttons 1-5
        lay.addWidget(QLabel("Contract length"))
        pill_row = QHBoxLayout()
        pill_row.setSpacing(8)
        self._pill_group = QButtonGroup(self)
        self._pill_group.setExclusive(True)
        self._pills = {}
        for v in range(1, 6):
            btn = QPushButton(str(v))
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFixedWidth(56)
            btn.clicked.connect(
                lambda _=False, val=v: self._set_years(val))
            self._pill_group.addButton(btn)
            self._pills[v] = btn
            pill_row.addWidget(btn)
        pill_row.addStretch()
        lay.addLayout(pill_row)
        self._set_years(2)

        # Salary offer
        lay.addWidget(QLabel("Salary offer ($ / year)"))
        self._salary = QLineEdit()
        self._salary.setPlaceholderText("e.g. 1,250,000")
        self._salary.textChanged.connect(self._on_salary_changed)
        lay.addWidget(self._salary)

        self._chance_lbl = QLabel("")
        style_text(self._chance_lbl, None, 14)
        lay.addWidget(self._chance_lbl)
        self._result_lbl = QLabel("")
        style_text(self._result_lbl, None, 13)
        self._result_lbl.setWordWrap(True)
        lay.addWidget(self._result_lbl)

        row = QHBoxLayout()
        self._offer_btn = QPushButton("Make Offer")
        self._offer_btn.setObjectName("primary-btn")
        self._offer_btn.setCursor(Qt.PointingHandCursor)
        self._offer_btn.clicked.connect(self._make_offer)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.reject)
        row.addWidget(self._offer_btn)
        row.addStretch()
        row.addWidget(close_btn)
        lay.addLayout(row)

        # Debounce timer for the live chance preview
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(350)
        self._debounce.timeout.connect(self._update_chance)

        self._load_preview()

    # --- preview data ----------------------------------------------------
    def _load_preview(self):
        try:
            p = _negotiation_preview(self.game, self.staff)
        except Exception as e:
            self._ask_lbl.setText(f"Could not load demands: {e}")
            return
        self._ask_lbl.setText(
            f"Current: {_fmt_money(p['current_salary'])}/yr x "
            f"{p['current_years']}y. Asking window: "
            f"{_fmt_money(p['ask_min'])}–{_fmt_money(p['ask_max'])}/yr "
            f"(market ask {_fmt_money(p['market_ask'])}/yr). "
            f"Demands + your offer + his temperament decide the roll.")
        if p["budget_remaining"] is not None:
            self._budget_lbl.setText(
                f"Club staff budget available: "
                f"{_fmt_money(p['budget_remaining'])}/yr.")
        if not self._salary.text().strip():
            self._salary.setText(f"{p['market_ask']:,}")
        self._update_chance()

    # --- pills -----------------------------------------------------------
    def _set_years(self, v):
        self.years = v
        for val, btn in self._pills.items():
            btn.setChecked(val == v)
            btn.setObjectName("chip-btn")  # shared theme pill style

    # --- live chance preview ----------------------------------------------
    def _parse_offer(self):
        raw = self._salary.text() or ""
        digits = "".join(ch for ch in raw if ch.isdigit())
        try:
            v = int(digits)
        except ValueError:
            return 0
        return v if v > 0 else 0

    def _on_salary_changed(self):
        self._debounce.stop()
        self._debounce.start()

    def _update_chance(self):
        offer = self._parse_offer()
        if not offer:
            self._chance_lbl.setText("Enter an offer amount.")
            return
        chance = _staff_offer_chance(self.game, self.staff, offer)
        color = (TOKENS["good"] if chance >= 0.75 else
                 TOKENS["warn"] if chance >= 0.45 else TOKENS["danger"])
        self._chance_lbl.setText(
            f"Estimated acceptance chance: "
            f"<span style='color:{color}; font-weight:800;'>"
            f"{round(chance * 100)}%</span>")

    # --- offer ------------------------------------------------------------
    def _make_offer(self):
        offer = self._parse_offer()
        if not offer:
            self._result_lbl.setText("Enter an offer amount.")
            return
        if not (1 <= self.years <= 5):
            self._result_lbl.setText("Pick 1–5 years.")
            return
        self._offer_btn.setEnabled(False)
        self._result_lbl.setText("Making offer…")
        name = _staff_name(self.staff)
        try:
            accepted = bool(self.staff.negotiate_contract(offer, self.years))
            if accepted:
                # Apply the new terms (negotiate_staff_contract op parity)
                try:
                    self.staff.salary = offer
                    self.staff.contract_years = self.years
                except Exception:
                    pass
                # Inbox confirmation (web op parity)
                try:
                    from game_classes import EmailMessage
                    from datetime import date as _date
                    send = getattr(self.game, "send_email_to_user", None)
                    if callable(send):
                        send(EmailMessage(
                            sender="System", sender_type="System",
                            date_sent=_date.today(),
                            category="Contracts", priority=2,
                            subject=f"Staff re-signed: {name}",
                            content=(f"Contract renegotiated with {name} "
                                     f"(${offer:,}/yr x {self.years}y).")))
                except Exception:
                    pass
                self._result_lbl.setText(
                    f"<span style='color:{TOKENS['good']}; font-weight:700;'>"
                    f"{name} signed: ${offer:,}/yr x {self.years} "
                    f"year{'s' if self.years != 1 else ''}.</span>"
                    f"<br><span style='color:{TOKENS['muted2']}'>Confirmed in your "
                    f"inbox.</span>")
            else:
                self._result_lbl.setText(
                    f"<span style='color:{TOKENS['danger_light']}; font-weight:700;'>"
                    f"{name} turned the offer down. He wants more -- or "
                    f"is testing you.</span>")
        except Exception as e:
            self._result_lbl.setText(
                f"<span style='color:{TOKENS['danger_light']};'>Offer failed: {e}</span>")
        finally:
            self._offer_btn.setEnabled(True)
