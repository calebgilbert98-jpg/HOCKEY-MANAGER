"""Morale's Room tab: who is unhappy and why, what needs you, the coach.

Laid out like Roster: a club band on top, one list of players, and a
column of things to act on. The reasons come from native_ui.room_mood.
"""
import importlib
import logging as _logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QProgressBar,
    QPushButton, QScrollArea, QTableWidgetItem, QVBoxLayout, QWidget,
)

from native_ui import room_mood
from native_ui.safe import safe_call
from native_ui.skin import QColor
from native_ui.theme import TOKENS, style_text
from native_ui.wording import sentence
from .base import SortItem, clear_layout, decorate_player_row, make_table
from .fog_display import morale_tip, morale_word

try:
    import reputation_system as _rs
except Exception:
    _rs = None
try:
    _dr = importlib.import_module("dressing_room")
except Exception:
    _dr = None

_logger = _logging.getLogger(__name__)

_COACH_WORD = {"Bought in": ("Bought in", "good"),
               "Neutral": ("On board", "muted"),
               "Tuning out": ("Tuning out", "warn"),
               "Quit on coach": ("Quit on him", "danger")}
_STANDING = {"Team Leaders": "Leader", "Core Group": "Core",
             "Squad Players": "Squad", "Fringe": "Fringe"}
_STANDING_ORDER = {"Leader": 3, "Core": 2, "Squad": 1, "Fringe": 0}


def mood_colour(v):
    return TOKENS["good"] if v >= 60 else (
        TOKENS["warn"] if v >= 40 else TOKENS["danger"])


class RoomTabMixin:
    """The Room tab of MoraleScreen."""

    def _make_room_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(8)
        self._band_host = QVBoxLayout()
        layout.addLayout(self._band_host)

        body = QHBoxLayout()
        body.setSpacing(12)
        layout.addLayout(body, 1)

        left = QVBoxLayout()
        left.setSpacing(6)
        bar = QHBoxLayout()
        bar.setSpacing(12)
        from .morale import _PillGroup
        self._room_filter = _PillGroup(
            [("all", "Everyone"), ("needs", "Needs you"),
             ("leaders", "Leaders")], "all")
        self._room_filter.connect(self._filter_room)
        bar.addWidget(self._room_filter)
        self._room_count = QLabel("")
        style_text(self._room_count, "muted", 12)
        bar.addStretch()
        bar.addWidget(self._room_count)
        left.addLayout(bar)
        self._response_table = make_table(
            ["Player", "Pos", "Standing", "Morale", "What's on his mind",
             "Coach"], [200, 52, 76, 76, 320, 104])
        head = self._response_table.horizontalHeader()
        head.setSectionResizeMode(4, QHeaderView.Stretch)
        for c, width in ((0, 200), (1, 52), (2, 76), (3, 76), (5, 104)):
            head.setSectionResizeMode(c, QHeaderView.Interactive)
            head.resizeSection(c, width)
        # The reason is the point of this table: it keeps the spare width.
        self._response_table._keep_stretch = True
        self._response_table.cellClicked.connect(
            self._on_response_name_click)
        left.addWidget(self._response_table, 1)
        body.addLayout(left, 1)

        side = QScrollArea()
        side.setWidgetResizable(True)
        side.setFixedWidth(330)
        side.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        col = QVBoxLayout(inner)
        col.setContentsMargins(0, 0, 4, 0)
        col.setSpacing(10)
        side.setWidget(inner)
        body.addWidget(side)

        self._needs_lay = self._side_card(col, "Needs you")
        coach = self._side_card(col, "Head coach")
        self._coach_body = self._side_text(coach)
        grid = QGridLayout()
        grid.setSpacing(6)
        self._action_buttons = {}
        for i, (action, label, tip) in enumerate((
                ("speech", "Speech", "Have the coach lift the room"),
                ("practice", "Good practice", "Run a practice they enjoy"),
                ("bag_skate", "Bag skate",
                 "Punish a poor effort. Some will resent it"),
                ("back_room", "Back the room",
                 "Stand up for your players in public"),
                ("advise_coach", "Advise coach",
                 "Suggest who to play more or less"),
                ("line_control", "Lines: coach",
                 "Who sets the lines: the coach or you"))):
            btn = QPushButton(label)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _c, a=action: self._gm_action(a))
            grid.addWidget(btn, i // 2, i % 2)
            self._action_buttons[action] = btn
            btn.setProperty("plain", (label, tip))
        coach.addLayout(grid)
        self._feed_body = self._side_text(self._side_card(col, "Lately"))
        self._receipts_body = self._side_text(
            self._side_card(col, "Your decisions"))
        col.addStretch()
        return page

    @staticmethod
    def _side_card(col, title):
        frame = QFrame()
        frame.setObjectName("tile")
        v = QVBoxLayout(frame)
        v.setContentsMargins(12, 10, 12, 12)
        v.setSpacing(6)
        head = QLabel(title)
        head.setObjectName("section-subheader")
        v.addWidget(head)
        col.addWidget(frame)
        return v

    @staticmethod
    def _side_text(lay):
        lab = QLabel("")
        lab.setWordWrap(True)
        lab.setTextFormat(Qt.RichText)
        lab.setAlignment(Qt.AlignTop)
        style_text(lab, "text_soft", 13)
        lay.addWidget(lab)
        return lab

    # -- loading -----------------------------------------------------------
    def _load_room(self):
        gm, team, _league = self._resolve()
        if team is None:
            return
        roster = list(getattr(team, "roster", None) or [])
        coach = self._head_coach(team)
        if coach is not None and _rs is not None:
            safe_call(lambda: _rs.ensure_reputation_fields(coach))
        people = self._room_people(team, roster, coach)
        self._room_people_now = people
        self._load_band(team, roster, coach, people)
        self._load_needs(team, roster, coach, people)
        self._load_coach_card(team, coach)
        self._load_feed(team)
        self._load_receipts(team)
        self._filter_room()

    def _room_people(self, team, roster, coach):
        """One dict per player, the ones who need you first."""
        games = sum(int(room_mood._num(team, k))
                    for k in ("wins", "losses", "ot_losses"))
        tier_of = {}
        if _rs is not None:
            for tier, ps in (safe_call(
                    lambda: _rs.team_hierarchy(roster), {}) or {}).items():
                for p in ps:
                    tier_of[id(p)] = _STANDING.get(tier, tier)
        people = []
        for p in roster:
            resp = {}
            if coach is not None and _rs is not None:
                safe_call(lambda p=p: _rs.ensure_reputation_fields(p))
                resp = safe_call(lambda p=p: _rs.player_coach_response(
                    p, coach, {"team": team}), {}) or {}
            why = safe_call(lambda p=p, r=resp: room_mood.reasons(
                p, team, games, r), []) or []
            people.append({
                "player": p, "why": why,
                "morale": max(0, min(100, int(
                    room_mood._num(p, "morale", 70)))),
                "needs": room_mood.needs_you(p, why),
                "mind": room_mood.mind_line(p, why),
                "coach": resp.get("label", "Neutral"),
                "style": resp.get("engagement", ""),
                "standing": tier_of.get(id(p), "Squad")})
        people.sort(key=lambda r: (not r["needs"], r["morale"],
                                   -_STANDING_ORDER.get(r["standing"], 0)))
        return people

    def _filter_room(self):
        want = self._room_filter.value()
        every = getattr(self, "_room_people_now", [])
        rows = [r for r in every
                if want == "all" or (want == "needs" and r["needs"])
                or (want == "leaders" and r["standing"] == "Leader")]
        low = sum(r["needs"] for r in every)
        self._room_count.setText(
            f"{len(rows)} shown · {low} need{'s' if low == 1 else ''} you"
            if low else f"{len(rows)} shown · nobody needs you")
        t = self._response_table
        t.setSortingEnabled(False)
        t.clearSpans()
        t.setRowCount(0)
        if not rows:
            t.setRowCount(1)
            t.setItem(0, 0, QTableWidgetItem(
                "Nobody needs you right now." if want == "needs"
                else "Nobody here yet."))
            t.setSpan(0, 0, 1, t.columnCount())
            return
        t.setRowCount(len(rows))
        for i, r in enumerate(rows):
            p = r["player"]
            name = SortItem(str(getattr(p, "full_name", "?")))
            name.setData(Qt.UserRole + 1, p)
            pos = getattr(getattr(p, "primary_position", None), "value",
                          getattr(p, "position", ""))
            mood = SortItem(f"{r['morale']}/100", r["morale"])
            mood.setForeground(QColor(mood_colour(r["morale"])))
            mood.setToolTip(morale_tip(r["morale"]))
            mind = QTableWidgetItem(r["mind"])
            mind.setToolTip("\n".join(
                ("– " if w < 0 else "+ ") + text for w, text in r["why"])
                or "Nothing is pulling his mood either way.")
            if r["needs"]:
                mind.setForeground(QColor(TOKENS["warn"]))
            word, tone = _COACH_WORD.get(r["coach"], (r["coach"], "muted"))
            with_coach = QTableWidgetItem(word)
            with_coach.setForeground(QColor(TOKENS[tone]))
            if r["style"]:
                with_coach.setToolTip(f"What he wants from a coach: "
                                      f"{sentence(r['style'])}")
            for c, item in enumerate((
                    name, QTableWidgetItem(str(getattr(pos, "value", pos))),
                    SortItem(r["standing"],
                             _STANDING_ORDER.get(r["standing"], 0)),
                    mood, mind, with_coach)):
                t.setItem(i, c, item)
            decorate_player_row(t, i, p, 0, pos_col=1)
        # Starts with who needs you; a click on a heading sorts.
        t.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
        t.setSortingEnabled(True)

    # -- band ---------------------------------------------------------------
    def _load_band(self, team, roster, coach, people):
        from native_ui.team_colors import colors
        from .roster import _IdentityBand
        clear_layout(self._band_host)
        avg = (sum(r["morale"] for r in people) / len(people)
               if people else 70)
        chem = {}
        if _rs is not None and roster:
            chem = safe_call(lambda: _rs.team_chemistry(
                roster, {"team": team}), {}) or {}
        c = colors(getattr(team, "team_name", "") or "")
        band = _IdentityBand()
        h = QHBoxLayout(band)
        h.setContentsMargins(12, 8, 14, 10)
        h.setSpacing(14)
        crest = QLabel(str(c.get("abbr", "")))
        crest.setAlignment(Qt.AlignCenter)
        crest.setFixedSize(46, 46)
        crest.setStyleSheet(
            f"background:{TOKENS['panel_alt']}; color:{c['primary']};"
            f"border:2px solid {c['primary']}; border-radius:23px;"
            "font-size:14px; font-weight:900;")
        h.addWidget(crest, 0, Qt.AlignVCenter)
        mid = QVBoxLayout()
        mid.setSpacing(2)
        self._headline = QLabel(f"The room is {morale_word(avg).lower()}")
        style_text(self._headline, "text_strong", 18, 900,
                   extra="background:transparent;")
        mid.addWidget(self._headline)
        cap = next((p for p in roster
                    if str(getattr(p, "captaincy", "") or "") == "C"), None)
        hurt = sum(bool(getattr(p, "is_injured", False)) for p in roster)
        bits = [f"Captain {getattr(cap, 'full_name', '?')}" if cap
                else "No captain named"]
        low = sum(r["morale"] < 40 for r in people)
        bits.append(f"{low} unhappy" if low else "Nobody unhappy")
        if hurt:
            bits.append(f"{hurt} injured")
        last = list(getattr(team, "recent_results", None) or [])[-10:]
        if len(last) >= 5:
            bits.append("Last %d: %d-%d-%d" % (
                len(last), last.count("W"), last.count("L"),
                last.count("OTL")))
        sub = QLabel("   ·   ".join(bits))
        style_text(sub, "text_soft", 12, 600,
                   extra="background:transparent;")
        sub.setWordWrap(True)
        mid.addWidget(sub)
        h.addLayout(mid, 1)
        bars = QGridLayout()
        bars.setHorizontalSpacing(8)
        bars.setVerticalSpacing(4)
        trust = room_mood._num(coach, "gm_trust", 70) if coach else None
        for row, (label, value, tip) in enumerate((
                ("Morale", avg, "The average player's morale"),
                ("Chemistry", chem.get("score"),
                 f"How well the room fits together: "
                 f"{str(chem.get('label', '')).lower()}"),
                ("Coach trusts you", trust,
                 "How much your head coach trusts you"))):
            if value is None:
                continue
            lab = QLabel(label)
            style_text(lab, "text_soft", 12, 700,
                       extra="background:transparent;")
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(int(value))
            bar.setTextVisible(False)
            bar.setFixedSize(118, 9)
            bar.setStyleSheet(
                f"QProgressBar {{ background:{TOKENS['bg']};"
                "border:none; border-radius:4px; }"
                f"QProgressBar::chunk {{ background:{mood_colour(value)};"
                "border-radius:4px; }")
            num = QLabel(f"{value:.0f}")
            style_text(num, "text_strong", 13, 900,
                       extra="background:transparent;")
            for w in (lab, bar, num):
                w.setToolTip(tip)
            bars.addWidget(lab, row, 0)
            bars.addWidget(bar, row, 1)
            bars.addWidget(num, row, 2)
        h.addLayout(bars)
        self._band_host.addWidget(band)

    # -- side cards ----------------------------------------------------------
    def _load_needs(self, team, roster, coach, people):
        lay = self._needs_lay
        while lay.count() > 1:      # the heading stays
            w = lay.takeAt(1).widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        issues = []
        if _rs is not None and coach is not None:
            issues = safe_call(lambda: _rs.detect_dynamics_issues(
                team, {"team": team}, roster, coach), []) or []
        for issue in issues:
            lab = self._side_text(lay)
            lab.setText(str(issue.get("text", "")))
            tone = {"high": "danger", "medium": "warn"}.get(
                issue.get("severity"), "text_soft")
            style_text(lab, tone, 13, 600)
        needy = [r for r in people if r["needs"]][:5]
        for r in needy:
            p = r["player"]
            btn = QPushButton(f"{getattr(p, 'full_name', '?')}  ·  "
                              f"{r['morale']}/100")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip("Open his page")
            btn.clicked.connect(
                lambda _c=False, _p=p: self.main_window
                and self.main_window.show_player(_p))
            lay.addWidget(btn)
            why = self._side_text(lay)
            why.setText(r["mind"])
            style_text(why, "muted", 12)
        if not issues and not needy:
            self._side_text(lay).setText(
                "Nothing right now. The room is steady.")

    def _load_coach_card(self, team, coach):
        for a, kind in (("speech", "speech"), ("practice", "practice"),
                        ("bag_skate", "bag_skate"),
                        ("back_room", "gm_backing"),
                        ("advise_coach", "gm_advice")):
            btn = self._action_buttons[a]
            label, tip = btn.property("plain")
            days = (safe_call(lambda k=kind: _rs.action_wait(team, k), 0)
                    or 0) if _rs is not None else 0
            # Advice still opens: that page also shows who is featured.
            btn.setEnabled((coach is not None or a == "back_room")
                           and (not days or a == "advise_coach"))
            btn.setText(f"{label} · {days}d" if days else label)
            btn.setToolTip(f"{tip}. You can do this again in {days} "
                           f"day{'' if days == 1 else 's'}" if days else tip)
        gm_lines = getattr(team, "line_control", "coach") == "gm"
        self._action_buttons["line_control"].setText(
            "Lines: you" if gm_lines else "Lines: coach")
        if coach is None:
            self._coach_body.setText("You have no head coach.")
            return
        style = (safe_call(lambda: _rs.coach_style(coach), {}) or {}
                 if _rs is not None else {})
        self._coach_body.setText(
            f"<b>{getattr(coach, 'full_name', 'Coach')}</b>"
            f" · {sentence(style.get('label', ''))}<br>"
            f"<span style='color:{TOKENS['muted']}'>"
            f"{style.get('description', '')}</span>")

    def _load_feed(self, team):
        feed = (safe_call(lambda: _rs.get_dynamics_feed(team, limit=25), [])
                or [] if _rs is not None else [])
        # Rest days are the schedule, not the mood of the room.
        feed = [e for e in feed
                if not str(e.get("text", "")).startswith("Load management")]
        tone = {"up": TOKENS["good"], "down": TOKENS["danger"]}
        self._feed_body.setText("<br><br>".join(
            f"<span style='color:{tone.get(e.get('tone'), TOKENS['muted'])}'>"
            f"{_short_date(e.get('date'))}</span>  {e.get('text', '')}"
            for e in feed[:6])
            or "Quiet so far. Wins, slumps, scratches and speeches show "
               "up here.")

    def _load_receipts(self, team):
        recs = []
        if _dr is not None:
            store = safe_call(
                lambda: _dr.ensure_dressing_room_fields(team), {}) or {}
            recs = [r for r in reversed(list(
                        store.get("practice_receipts") or []))
                    if isinstance(r, dict) and r.get("kind") == "authority"]
        out = []
        for r in recs[:4]:
            text = (f"<b>{r.get('title', '')}</b> "
                    f"<span style='color:{TOKENS['muted']}'>"
                    f"{_short_date(r.get('date'))}</span>")
            for key, word, colour in (("gained", "Gained", "good"),
                                      ("paid", "Cost", "danger")):
                if r.get(key):
                    text += (f"<br><span style='color:{TOKENS[colour]}'>"
                             f"{word}: " + ", ".join(
                                 f"{g[0]} {'+' if g[1] > 0 else ''}{g[1]}"
                                 for g in r[key]) + "</span>")
            for x in r.get("relationships") or []:
                text += f"<br>{x}"
            out.append(text)
        self._receipts_body.setText(
            "<br><br>".join(out)
            or "None yet this season. What you do here, and what it cost "
               "you, is kept on this list.")


def _short_date(value):
    import datetime
    try:
        d = datetime.date.fromisoformat(str(value)[:10])
        return f"{d:%b} {d.day}"
    except ValueError:
        return str(value or "")
