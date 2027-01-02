"""Next game: both clubs side by side, and what each brings to it.

Hockey terms only: no composite ratings, weights or engine modifiers
(Caleb, 2026-12-30). The close-game reads show which way each thing
pulls, never by how much.
"""
import logging
from datetime import date

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QSizePolicy,
    QVBoxLayout, QWidget,
)

from native_ui import skin
from native_ui.palette import semantic
from native_ui.skin import QColor
from native_ui.theme import TOKENS, style_text
from native_ui.widgets.matchup import Matchup
from .base import (
    BaseScreen, SortItem, decorate_player_row, head_like_column, make_table,
    player_pos,
)
from .systems_common import (
    add_scroll_content, clear_layout, explainer_label, fit_rows, gm_of, heat_band,
    league_of, no_game_label, player_name, section_title, systems_nav_bar,
    today_of, tone_color, user_team,
)

_log = logging.getLogger(__name__)

#: What decides a close game: (key, name, when it helps, neither, hurts).
CLOSE_GAME = (
    ("talent", "Stars", "Your best can win one on their own",
     "As good as most at the top", "Not enough men who decide games"),
    ("temperament", "Nerve", "Your key men want the puck late",
     "Steady enough", "Some of your key men get tight"),
    ("traits", "Been there", "Men who have done it before",
     "Nobody with a name for it yet", "Nobody with a name for it yet"),
    ("morale", "The room", "They play for each other",
     "Getting along", "They don't pull together"),
    ("situation", "Hunger", "Something to play for",
     "Nothing unusual", "Too much on their minds"),
    ("trend", "Form", "Winning lately",
     "Up and down", "Losing lately"),
    ("heat", "Bad blood", "Your big-game men rise to this one",
     "No history worth the name", "No history worth the name"),
)


def pull(term):
    """Which way one of the close-game reads leans."""
    try:
        t = float(term)
    except (TypeError, ValueError):
        return "neutral"
    return "up" if t > 0.0005 else "down" if t < -0.0005 else "neutral"


def _stat(p, field):
    return int(getattr(getattr(p, "stats", None), field, 0) or 0)


def _day(value):
    """A date from a date, a datetime or an ISO string."""
    try:
        if hasattr(value, "date"):
            return value.date()
        return value if isinstance(value, date) \
            else date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


class CompareBars(QWidget):
    """Two clubs, one line a stat: the better side's bar is lit."""

    ROW = 34

    def __init__(self):
        super().__init__()
        self.rows = []
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def show_rows(self, rows):
        """rows: (label, left value, right value, format, more is better)."""
        self.rows = rows
        self.setFixedHeight(max(1, len(rows)) * self.ROW)
        self.setAccessibleName("; ".join(
            f"{r[0]}: {r[3].format(r[1])} and {r[3].format(r[2])}"
            for r in rows))
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        mid, number, gap = self.width() / 2, 52, 66
        span = max(20.0, mid - number - gap)
        for i, (label, left, right, form, more) in enumerate(self.rows):
            y = i * self.ROW
            total = (left + right) or 1
            for value, other, is_left in ((left, right, True),
                                          (right, left, False)):
                ahead = value != other and (value > other) == more
                width = max(4.0, span * min(1.0, 1.3 * value / total))
                x = mid - gap - width if is_left else mid + gap
                p.setPen(Qt.NoPen)
                p.setBrush(skin.QColor(TOKENS["border"]))
                p.drawRoundedRect(QRectF(
                    mid - gap - span if is_left else mid + gap,
                    y + 13, span, 8), 4, 4)
                p.setBrush(skin.plain(semantic("good")) if ahead
                           else skin.QColor(TOKENS["muted"]))
                p.drawRoundedRect(QRectF(x, y + 13, width, 8), 4, 4)
                self._words(p, QRectF(0 if is_left else self.width() - number,
                                      y, number, self.ROW),
                            form.format(value), 14, ahead,
                            Qt.AlignLeft if is_left else Qt.AlignRight)
            self._words(p, QRectF(mid - gap, y, gap * 2, self.ROW), label,
                        12, False, Qt.AlignHCenter)
        p.end()

    @staticmethod
    def _words(p, box, text, size, strong, align):
        font = QFont(p.font())
        font.setPixelSize(size)
        font.setWeight(QFont.Bold if strong else QFont.Medium)
        p.setFont(font)
        p.setPen(skin.QColor(TOKENS["text_strong" if strong else "text_soft"]))
        p.drawText(box, align | Qt.AlignVCenter, text)


class SystemsCircumstanceScreen(BaseScreen):
    title = "Next game"

    def _build_body(self):
        self._layout.addLayout(systems_nav_bar(self))
        self._content = add_scroll_content(self)
        self._body = QVBoxLayout()
        self._body.setSpacing(12)
        self._content.addLayout(self._body)
        self._content.addStretch()
        self.refresh()

    # -- what is known ----------------------------------------------------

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
                if today is not None and d is not None and d < today:
                    continue
                if best is None or (d is not None and d < best[0]):
                    best = (d, h, a)
            except Exception:
                continue
        return best

    def _results(self, *names):
        """This season's results that involve every one of `names`."""
        from engine_contract import regular_season_results
        out = []
        for r in regular_season_results(gm_of(self.game)):
            clubs = {getattr(r.get(k), "team_name", r.get(k))
                     for k in ("home_team", "away_team")}
            if clubs.issuperset(names):
                out.append(r)
        return out

    def _numbers(self, name):
        """A club's season so far, a game at a time; None before game one."""
        from definitions_ledger import season_special_teams_aggregate
        rows, scored, allowed = [], 0, 0
        results = self._results(name)
        for r in results:
            home = getattr(r.get("home_team"), "team_name",
                           r.get("home_team")) == name
            mine, theirs = (int(r.get(k, 0) or 0)
                            for k in ("home_score", "away_score"))
            if not home:
                mine, theirs = theirs, mine
            scored += mine
            allowed += theirs
            stats = (r.get("team_stats") or {}).get(name)
            if isinstance(stats, dict):
                rows.append(stats)
        if not results:
            return None
        special = season_special_teams_aggregate(rows)
        shots = [int(r.get("shots_on_goal", 0) or 0) for r in rows]
        return {"gf": scored / len(results), "ga": allowed / len(results),
                "shots": sum(shots) / len(shots) if shots else 0.0,
                "pp": special.get("pp_pct") or 0.0,
                "pk": special.get("pk_pct") or 0.0}

    def _rest(self, name, game_day):
        """Full days off before the game, or None with nothing played."""
        days = [d for d in (_day(r.get("date")) for r in self._results(name))
                if d is not None and d < game_day]
        return (game_day - max(days)).days - 1 if days else None

    # -- the page ---------------------------------------------------------

    def refresh(self):
        body = getattr(self, "_body", None)
        if body is None:
            return
        clear_layout(body)
        team, league = user_team(self.game), league_of(self.game)
        if team is None or league is None:
            body.addWidget(no_game_label())
            return
        nxt = self._next_game(league, team, today_of(self.game))
        if nxt is None:
            body.addWidget(explainer_label(
                "No game on the schedule. The two clubs are compared here "
                "once there is one."))
            heat = None
        else:
            heat = self._show_game(body, team, league, nxt)
        body.addWidget(self._close_game_card(team, heat))

    def _show_game(self, body, team, league, nxt):
        day, home, away = nxt
        hn, an = getattr(home, "team_name", home), \
            getattr(away, "team_name", away)
        my = team.team_name
        clubs = {getattr(t, "team_name", ""): t
                 for t in getattr(league, "teams", None) or []}
        other_name = an if hn == my else hn
        when = _day(day)

        side = getattr(getattr(self.main_window, "hub", None),
                       "_matchup_side", None)
        if callable(side):
            try:
                top = Matchup()
                top.show_game(
                    side(gm_of(self.game), league, an),
                    side(gm_of(self.game), league, hn),
                    f"{when:%a %b} {when.day}" if when else "",
                    "Home" if hn == my else "On the road")
                body.addWidget(top)
            except Exception:
                _log.exception("next game: matchup")

        try:
            import physicality as phys
            heat = float(phys.rivalry_heat_between(
                getattr(league, "rivalries", None), home, away) or 0.0)
        except Exception:
            heat = 0.0

        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(self._compare_card(an, hn), 3)
        row.addWidget(self._facts_card(my, other_name, hn == my, when, heat),
                      2)
        body.addLayout(row)

        row = QHBoxLayout()
        row.setSpacing(12)
        for name in (an, hn):
            row.addWidget(self._men_card(
                clubs.get(name) or (home if name == hn else away), name), 1)
        body.addLayout(row)
        return heat

    @staticmethod
    def _card(title):
        frame = QFrame()
        frame.setObjectName("tile")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(14, 10, 14, 12)
        lay.setSpacing(6)
        lay.addWidget(section_title(title))
        return frame, lay

    def _compare_card(self, left, right):
        frame, lay = self._card("The season so far")
        a, b = self._numbers(left), self._numbers(right)
        if a is None or b is None:
            lay.addWidget(explainer_label(
                "Both clubs need a game played before they can be compared."))
        else:
            bars = CompareBars()
            bars.show_rows([
                ("Goals a game", a["gf"], b["gf"], "{:.2f}", True),
                ("Goals against", a["ga"], b["ga"], "{:.2f}", False),
                ("Shots a game", a["shots"], b["shots"], "{:.1f}", True),
                ("Power play", a["pp"], b["pp"], "{:.0f}%", True),
                ("Penalty kill", a["pk"], b["pk"], "{:.0f}%", True)])
            lay.addWidget(bars)
        lay.addStretch()
        return frame

    def _facts_card(self, my, other, at_home, when, heat):
        frame, lay = self._card("Going in")
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(9)
        grid.setColumnStretch(1, 1)
        band, tone = heat_band(heat)
        facts = [("Bad blood", band.capitalize() if heat else "None",
                  tone_color(tone))]
        if when is not None:
            mine, theirs = self._rest(my, when), self._rest(other, when)

            def words(n):
                return ("First game" if n is None else
                        "Back-to-back" if n <= 0 else
                        f"{n} day{'s' if n != 1 else ''} off")
            fresher = (mine or 0) - (theirs or 0) \
                if None not in (mine, theirs) else 0
            facts += [
                ("Your rest", words(mine), semantic("good") if fresher > 0
                 else semantic("bad") if fresher < 0 else TOKENS["text"]),
                ("Their rest", words(theirs), TOKENS["text"])]
        met = self._results(my, other)
        if met:
            last = met[-1]
            home = getattr(last.get("home_team"), "team_name",
                           last.get("home_team")) == my
            score = [int(last.get(k, 0) or 0)
                     for k in ("home_score", "away_score")]
            score = score if home else score[::-1]
            won = sum(getattr(r.get("winner"), "team_name",
                              r.get("winner")) == my for r in met)
            facts += [("This season", f"{won} won, {len(met) - won} lost",
                       TOKENS["text"]),
                      ("Last time", f"{'Won' if score[0] > score[1] else 'Lost'}"
                       f" {score[0]}-{score[1]}", TOKENS["text"])]
        else:
            facts.append(("This season", "First meeting", TOKENS["text"]))
        facts.append(("Last change", "You" if at_home else "Them",
                      TOKENS["text"]))
        for i, (label, value, colour) in enumerate(facts):
            left, right = QLabel(label), QLabel(value)
            style_text(left, "muted", 13)
            style_text(right, colour, 14, 700)
            right.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            grid.addWidget(left, i, 0)
            grid.addWidget(right, i, 1)
        lay.addLayout(grid)
        lay.addStretch()
        return frame

    def _men_card(self, team, name):
        frame, lay = self._card(name)
        roster = list(getattr(team, "roster", None) or [])
        skaters = [p for p in roster if player_pos(p) != "G"]
        men = sorted(skaters, key=lambda p: (
            -_stat(p, "goals") - _stat(p, "assists"), -_stat(p, "goals")))[:6]
        table = make_table(["Player", "Pos", "GP", "G", "A", "Pts"],
                           [210, 50, 44, 40, 40, 44], sortable=False)
        table._keep_stretch = True
        head = table.horizontalHeader()
        head.setSectionResizeMode(0, QHeaderView.Stretch)
        table.setRowCount(len(men))
        for i, p in enumerate(men):
            g, a = _stat(p, "goals"), _stat(p, "assists")
            cell = SortItem(player_name(p))
            cell.setData(Qt.UserRole + 1, p)
            table.setItem(i, 0, cell)
            for c, v in enumerate((player_pos(p), _stat(p, "games_played"),
                                   g, a, g + a), 1):
                item = SortItem(str(v), v)
                item.setTextAlignment(Qt.AlignCenter)
                if c == 5:
                    item.setForeground(QColor(TOKENS["text_strong"]))
                table.setItem(i, c, item)
            decorate_player_row(table, i, p, 0, pos_col=1)
        head_like_column(table)
        table.cellClicked.connect(
            lambda r, c, t=table: self._open(t.item(r, 0)) if c == 0 else None)
        fit_rows(table)
        lay.addWidget(table)
        out = sum(1 for p in roster
                  if _int(p, "games_remaining_injured") > 0
                  or _int(p, "suspension_games_remaining") > 0)
        lay.addWidget(explainer_label(
            f"{out} out hurt or suspended." if out
            else "Nobody hurt or suspended."))
        return frame

    def _open(self, item):
        player = item.data(Qt.UserRole + 1) if item else None
        if player is not None and self.main_window:
            self.main_window.show_player(player)

    def _close_game_card(self, team, heat):
        try:
            import team_clutch
            reads = team_clutch.clutch_breakdown(team, matchup_heat=heat)
        except Exception:
            _log.exception("next game: close-game reads")
            reads = {}
        total = float(reads.get("total", 1.0) or 1.0)
        word, tone = (("You should have the edge late", "good")
                      if total >= 1.02 else
                      ("This could slip away late", "bad")
                      if total <= 0.98 else ("A coin flip late", "warn"))
        frame, lay = self._card("If it's close in the third")
        verdict = QLabel(word)
        style_text(verdict, semantic(tone), 16, 700)
        lay.addWidget(verdict)
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(10)
        for i, (key, name, up, same, down) in enumerate(CLOSE_GAME):
            lean = pull(reads.get(key, 0.0))
            cell = QHBoxLayout()
            cell.setSpacing(8)
            mark = QLabel({"up": "▲", "down": "▼",
                           "neutral": "–"}[lean])
            style_text(mark, {"up": semantic("good"),
                              "down": semantic("bad")}.get(
                                  lean, TOKENS["muted"]), 14, 700)
            mark.setFixedWidth(16)
            words = QVBoxLayout()
            words.setSpacing(0)
            top, sub = QLabel(name), QLabel(
                {"up": up, "down": down, "neutral": same}[lean])
            style_text(top, "text_strong", 13, 700)
            style_text(sub, "text_soft", 12)
            sub.setWordWrap(True)
            words.addWidget(top)
            words.addWidget(sub)
            cell.addWidget(mark, 0, Qt.AlignTop)
            cell.addLayout(words, 1)
            grid.addLayout(cell, i // 4, i % 4)
        for c in range(4):
            grid.setColumnStretch(c, 1)
        lay.addLayout(grid)
        return frame


def _int(obj, name):
    try:
        return int(getattr(obj, name, 0) or 0)
    except (TypeError, ValueError):
        return 0
