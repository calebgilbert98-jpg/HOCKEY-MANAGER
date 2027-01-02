"""Morale's Team Talk tab: say one thing to a room that hears it twenty ways.

What each man likes is on the page before you speak, and afterwards so is
how he took it. The rules live in dressing_room (talk_taste, give_talk).
"""
import importlib
import logging as _logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup, QHBoxLayout, QHeaderView, QLabel, QPushButton,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from native_ui.safe import safe_call
from native_ui.skin import QColor
from native_ui.theme import TOKENS, style_text
from .base import SortItem, decorate_player_row, head_like_column, make_table
from .fog_display import morale_tip

try:
    import reputation_system as _rs
except Exception:
    _rs = None
try:
    _dr = importlib.import_module("dressing_room")
except Exception:
    _dr = None

_logger = _logging.getLogger(__name__)

TALK_TONES = [
    ("calm", "Keep it calm", "Settle them down and trust the plan. Good on "
     "a losing run, or with a lead."),
    ("fired-up", "Fire them up", "Demand more. Good when behind or against "
     "a rival. Looks like panic with a lead."),
    ("cautious", "Protect the house", "Simple, careful hockey. Good for "
     "holding a lead, poor for chasing one."),
]


def reaction(change):
    """(word, colour) for what a talk did to one man's mood."""
    if change >= 3:
        return "Bought in", "good"
    if change >= 1:
        return "Listened", "text_soft"
    if change == 0:
        return "Shrugged", "muted"
    return "Tuned it out", "danger"


class TalkTabMixin:
    """The Team Talk tab of MoraleScreen."""

    def _make_talk_tab(self):
        page = QWidget()
        body = QHBoxLayout(page)
        body.setContentsMargins(0, 8, 0, 0)
        body.setSpacing(12)

        side = QWidget()
        side.setFixedWidth(330)
        col = QVBoxLayout(side)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(10)
        when = self._side_card(col, "The moment")
        self._talk_moment = self._side_text(when)
        who = self._side_card(col, "Who speaks")
        self._talk_speaker = self._choices(
            who, [("coach", "Head coach"), ("captain", "Captain")])
        what = self._side_card(col, "What he says")
        self._talk_tones = self._choices(
            what, [(k, label) for k, label, _b in TALK_TONES])
        self._talk_blurb = self._side_text(what)
        self._talk_btn = QPushButton("Give the talk")
        self._talk_btn.setObjectName("primary-btn")
        self._talk_btn.setCursor(Qt.PointingHandCursor)
        self._talk_btn.clicked.connect(self._deliver_talk)
        col.addWidget(self._talk_btn)
        col.addStretch()

        right = QVBoxLayout()
        right.setSpacing(6)
        self._talk_result = QLabel("")
        self._talk_result.setWordWrap(True)
        self._talk_result.setContentsMargins(8, 0, 0, 2)
        style_text(self._talk_result, "text_strong", 14, 700)
        right.addWidget(self._talk_result)
        self._talk_table = make_table(
            ["Player", "Pos", "Morale", "What to know about him",
             "Last talk"], [230, 52, 76, 320, 110])
        head = self._talk_table.horizontalHeader()
        for c, width in ((0, 230), (1, 52), (2, 76), (4, 110)):
            head.setSectionResizeMode(c, QHeaderView.Interactive)
            head.resizeSection(c, width)
        head.setSectionResizeMode(3, QHeaderView.Stretch)
        self._talk_table._keep_stretch = True
        self._talk_table.cellClicked.connect(
            lambda row, c: self._open_row_player(self._talk_table, row, c))
        right.addWidget(self._talk_table, 1)
        body.addLayout(right, 1)
        body.addWidget(side)
        return page

    def _choices(self, lay, options):
        """Full-width pick-one buttons; the group's .value() is the key."""
        group = QButtonGroup(self)
        group.setExclusive(True)
        for i, (key, label) in enumerate(options):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setChecked(i == 0)
            btn.setObjectName("chip-btn")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setProperty("key", key)
            lay.addWidget(btn)
            group.addButton(btn)
        group.value = lambda: group.checkedButton().property("key")
        group.buttonClicked.connect(lambda _b: self._load_talk())
        return group

    def _open_row_player(self, table, row, col):
        item = table.item(row, 0) if col == 0 else None
        player = item.data(Qt.UserRole + 1) if item else None
        if player is not None and self.main_window:
            self.main_window.show_player(player)

    # -- the moment ----------------------------------------------------------
    def _live_game_score(self, team):
        """Get the live score for the user's team from the active game sim.

        Returns (score_state, has_authoritative_score) where score_state is
        one of "leading"|"trailing"|"tied", or (None, False) if no live game
        with the user's team is in progress.

        The authoritative source is watch.py's _watch dict, which tracks the
        background GameSim thread. We do NOT fabricate a score when no live
        game exists.
        """
        try:
            import sys as _sys
            _watch_mod = _sys.modules.get("native_ui.screens.watch")
            _watch = getattr(_watch_mod, "_watch", None) if _watch_mod else None
        except Exception:
            _watch = None
        if _watch is None:
            return None, False
        try:
            thread = _watch.get("thread")
            sim = _watch.get("sim")
            # No live sim running.
            if sim is None:
                return None, False
            if thread is not None:
                try:
                    if not thread.is_alive():
                        return None, False
                except Exception:
                    _logger.debug("suppressed exception", exc_info=True)
            # Check if the user's team is in this game.
            my_name = getattr(team, "team_name", "")
            home_name = _watch.get("home_name", "")
            away_name = _watch.get("away_name", "")
            is_home = (my_name and my_name == home_name)
            is_away = (my_name and my_name == away_name)
            if not (is_home or is_away):
                return None, False
            # Get the live score from the sim.
            hs = int(getattr(sim, "home_score", 0) or 0)
            aws = int(getattr(sim, "away_score", 0) or 0)
            my_score = hs if is_home else aws
            opp_score = aws if is_home else hs
            if my_score > opp_score:
                return "leading", True
            elif my_score < opp_score:
                return "trailing", True
            else:
                return "tied", True
        except Exception:
            return None, False
        return None, False

    def _talk_derived_context(self):
        """Derive talk context from game state (not user input).

        Score state, rivalry, and streak are factual — the user must not
        be able to fabricate advantageous context for the tone/outcome
        calculation in give_talk().

        With a game under way the talk is between periods, at its real
        score. With none it is the one before the next game, at 0-0.
        """
        _gm, team, league = self._resolve()
        ctx = {"score_state": None, "rival": False, "streak": 0,
               "score_authoritative": False}
        if team is None:
            return ctx
        # Streak: positive = winning streak, negative = losing streak.
        try:
            ws = int(getattr(team, "win_streak", 0) or 0)
            if ws > 0:
                ctx["streak"] = ws
            else:
                # Derive losing streak from recent_results (W/L/OTL).
                rr = list(getattr(team, "recent_results", None) or [])
                losing = 0
                for r in reversed(rr):
                    if r == "W":
                        break
                    losing += 1
                ctx["streak"] = -losing
            ctx["streak"] = max(-20, min(20, ctx["streak"]))
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        # Rivalry: is the next opponent a declared rival?
        try:
            if _rs is not None and league is not None:
                rivalries = safe_call(lambda: _rs._rivalry_store(league), []) or []
                # Find next scheduled opponent.
                opp = self._next_opponent(team, league)
                if opp is not None:
                    r = safe_call(lambda: _rs.rivalry_between(
                        rivalries, team, opp))
                    ctx["rival"] = bool(r)
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        try:
            live_state, authoritative = self._live_game_score(team)
            if authoritative and live_state:
                ctx["score_state"] = live_state
                ctx["score_authoritative"] = True
            else:
                # No game under way, so this is before the next one: 0-0.
                ctx["score_state"] = "tied"
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        return ctx

    def _next_opponent(self, team, league):
        """Find the next scheduled opponent for team."""
        try:
            gm = getattr(self.game, "game_manager", None) or self.game
            today = getattr(gm, "current_date", None)
            today_key = today.date() if hasattr(today, "date") else today
            my_name = getattr(team, "team_name", "")
            sched = list(getattr(league, "schedule", None) or [])
            best = None
            for item in sched:
                try:
                    if isinstance(item, dict):
                        gd = item.get("date")
                        gd = gd.date() if hasattr(gd, "date") else gd
                        if gd is None or (today_key and gd < today_key):
                            continue
                        hn = getattr(item.get("home_team"), "team_name",
                                     item.get("home_team"))
                        an = getattr(item.get("away_team"), "team_name",
                                     item.get("away_team"))
                        if hn == my_name:
                            opp = item.get("away_team")
                        elif an == my_name:
                            opp = item.get("home_team")
                        else:
                            continue
                        if best is None or gd < best[0]:
                            best = (gd, opp)
                except Exception:
                    continue
            return best[1] if best else None
        except Exception:
            return None

    def _talk_inputs(self):
        now = self._talk_derived_context()
        return {
            "tone": self._talk_tones.value(),
            "speaker": self._talk_speaker.value(),
            "situation": ("intermission" if now["score_authoritative"]
                          else "pregame"),
            "score_state": now["score_state"] or "tied",
            "rival": now["rival"], "streak": now["streak"]}

    def _moment_text(self, team, league, inp):
        opp = self._next_opponent(team, league)
        name = getattr(opp, "team_name", opp)
        if inp["situation"] == "intermission":
            bits = [f"<b>Between periods.</b> You are "
                    f"{'tied' if inp['score_state'] == 'tied' else inp['score_state']}."]
        elif name:
            bits = [f"<b>Before you play {name}.</b>"]
        else:
            return "<b>No game coming up.</b>"
        if inp["rival"]:
            bits.append("They are a rival.")
        run = inp["streak"]
        if abs(run) >= 2:
            bits.append(f"You have {'won' if run > 0 else 'lost'} "
                        f"{abs(run)} straight.")
        return " ".join(bits)

    # -- loading and speaking ------------------------------------------------
    def _talk_given(self, team, situation):
        """The talk already given for this game, or None."""
        rec = _dr.ensure_dressing_room_fields(team).get(situation)
        if not isinstance(rec, dict) or "heard" not in rec:
            return None
        day = rec.get("day_key")
        return rec if day in (None, self._date_str()) else None

    def _load_talk(self):
        _gm, team, league = self._resolve()
        if team is None or _dr is None:
            return
        inp = self._talk_inputs()
        self._talk_moment.setText(self._moment_text(team, league, inp))
        self._talk_blurb.setText(next(
            b for k, _l, b in TALK_TONES if k == inp["tone"]))
        coach = self._head_coach(team)
        cap = _dr.captain_of(team)
        for btn in self._talk_speaker.buttons():
            man = coach if btn.property("key") == "coach" else cap
            word = "Head coach" if man is coach else "Captain"
            btn.setText(f"{word}: {getattr(man, 'full_name', '?')}"
                        if man is not None else f"No {word.lower()}")
            btn.setEnabled(man is not None)
        given = self._talk_given(team, inp["situation"])
        last = given or _dr.ensure_dressing_room_fields(team).get("last_talk")
        heard = (last or {}).get("heard") or {}
        game_on = bool(self._next_opponent(team, league)
                       or inp["situation"] == "intermission")
        self._talk_btn.setEnabled(given is None and game_on)
        self._talk_btn.setText("Talk given" if given else "Give the talk")
        if given:
            self._talk_result.setText(self._talk_verdict(given))
        else:
            self._talk_result.setText(
                "Who are you trying to reach? Nobody hears it the same way.")
        self._fill_talk_table(team, inp["speaker"], heard)

    @staticmethod
    def _talk_verdict(rec):
        words = [reaction(v)[0] for v in (rec.get("heard") or {}).values()]
        parts = [f"{words.count(w)} {w.lower()}" for w in
                 ("Bought in", "Listened", "Shrugged", "Tuned it out")
                 if w in words]
        return f"{rec.get('note', '')}  {' · '.join(parts)}".strip()

    def _fill_talk_table(self, team, speaker, heard):
        t = self._talk_table
        t.setSortingEnabled(False)
        men = _dr.hierarchy(team)
        t.setRowCount(len(men))
        for i, row in enumerate(men):
            p = row["player"]
            name = SortItem(str(getattr(p, "full_name", "?")))
            name.setData(Qt.UserRole + 1, p)
            pos = getattr(getattr(p, "primary_position", None), "value",
                          getattr(p, "position", ""))
            level = int(row["morale"])
            mood = SortItem(f"{level}/100", level)
            from .room_tab import mood_colour
            mood.setForeground(QColor(mood_colour(level)))
            mood.setToolTip(morale_tip(level))
            _pull, words = _dr.talk_taste(team, p, speaker)
            know = QTableWidgetItem(words)
            if "stopped listening" in words or "Low on" in words:
                know.setForeground(QColor(TOKENS["warn"]))
            change = heard.get(str(row["id"]))
            word, tone = reaction(change) if change is not None else ("", "")
            took = SortItem(word, -99 if change is None else change)
            if tone:
                took.setForeground(QColor(TOKENS[tone]))
            for c, item in enumerate((
                    name, QTableWidgetItem(str(getattr(pos, "value", pos))),
                    mood, know, took)):
                t.setItem(i, c, item)
            decorate_player_row(t, i, p, 0, pos_col=1)
        head_like_column(t)
        t.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
        t.setSortingEnabled(True)

    def _deliver_talk(self):
        _gm, team, _league = self._resolve()
        if team is None or _dr is None:
            return
        inp = self._talk_inputs()
        # In an online league the host gives it; this copy is read-only.
        if self._mp_send("team_talk", {
                k: inp[k] for k in ("tone", "speaker", "situation",
                                    "score_state")}):
            self._talk_btn.setEnabled(False)
            self._talk_result.setText("Sent to the host. The room hears it "
                                      "when the host's game catches up.")
            return
        try:
            _dr.give_talk(team, inp["tone"],
                          {k: inp[k] for k in ("situation", "score_state",
                                               "rival", "streak")},
                          inp["speaker"], day_key=self._date_str())
        except Exception as e:
            _logger.exception("team talk failed")
            self._talk_result.setText(f"The talk couldn't be given: {e}")
            return
        self._load_talk()
