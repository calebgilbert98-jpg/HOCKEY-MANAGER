"""Morale's Rivalries tab: who you can't stand, who can't stand you, and
naming an enemy yourself."""
import importlib
import logging

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
    QPushButton, QVBoxLayout, QWidget,
)

from native_ui.skin import QColor
from native_ui.theme import TOKENS, style_text
from .base import (
    SortItem, clear_layout, head_like_column, make_table, team_icon,
)
from .systems_common import fit_rows, heat_band, tone_color

try:
    _rs = importlib.import_module("reputation_system")
except Exception:
    _rs = None

_log = logging.getLogger(__name__)

KINDS = {"team_team": "Clubs", "gm_coach": "You and their coach",
         "coach_coach": "Coaches", "gm_gm": "General managers",
         "gm_respect": "Respect", "fan_player": "Fans"}

HOW_IT_WORKS = (
    "Playoff series, dirty hits and players who changed sides all add heat, "
    "and it cools by itself. Naming a rival starts the heat at 70 and keeps "
    "it there until you take it back. Hot games have more hits, more "
    "penalties and more fights.")


def own_league_clubs(league, team):
    """The other clubs of the team's own league: no farm clubs, no other
    countries."""
    code = getattr(team, "league_name", "") or "NHL"
    return sorted(
        (t for t in getattr(league, "teams", None) or []
         if t is not team and getattr(t, "team_name", "")
         and (getattr(t, "league_name", "") or "NHL") == code),
        key=lambda t: t.team_name)


def other_side(rec, names):
    """(name, club name or None) of the one who isn't ours."""
    sides = [(rec.get("a_name"), rec.get("a")),
             (rec.get("b_name"), rec.get("b"))]
    for name, key in sides:
        mine = name in names or (
            isinstance(key, (tuple, list)) and key[-1] in names)
        if not mine:
            return str(name or "?")
    return str(sides[1][0] or "?")


def feud_rows(league, team):
    """Every live feud of the club, its coach and its players, hottest
    first: (who, what kind, how it began, heat)."""
    if _rs is None:
        return []
    store = list(getattr(league, "rivalries", None) or [])
    my = getattr(team, "team_name", "")
    coach = next((s for s in getattr(team, "staff", None) or []
                  if "HEAD_COACH" in str(getattr(
                      getattr(s, "role", None), "name", ""))), None)
    ours = {my} | {str(getattr(p, "full_name", ""))
                   for p in getattr(team, "roster", None) or []}
    if coach is not None:
        ours.add(str(getattr(coach, "full_name", "")))
    seen, rows = set(), []
    for who in [team, coach, *(getattr(team, "roster", None) or [])]:
        if who is None:
            continue
        try:
            found = _rs.get_rivalries_for(store, who)
        except Exception:
            _log.debug("rivalries of %r", who, exc_info=True)
            continue
        for r in found:
            if id(r) in seen:
                continue
            seen.add(id(r))
            other = other_side(r, ours)
            kind = KINDS.get(r.get("kind"), "")
            if not kind:
                mine = r.get("a_name") if r.get("b_name") == other \
                    else r.get("b_name")
                kind = str(mine or "Players")
            rows.append((other, kind,
                         str(r.get("origin") or "bad blood")
                         .replace("_", " ").capitalize(),
                         int(round(float(r.get("intensity", 0) or 0)))))
    return sorted(rows, key=lambda r: -r[3])


def league_rows(league, team):
    """The hottest feuds between two other clubs of the same league."""
    names = {t.team_name for t in own_league_clubs(league, team)}
    rows = [(r.get("a_name"), r.get("b_name"),
             str(r.get("origin") or "bad blood")
             .replace("_", " ").capitalize(),
             int(round(float(r.get("intensity", 0) or 0))))
            for r in getattr(league, "rivalries", None) or []
            if isinstance(r, dict) and r.get("kind") == "team_team"
            and r.get("a_name") in names and r.get("b_name") in names]
    return sorted(rows, key=lambda r: -r[3])


def heat_item(heat):
    item = SortItem(f"{heat}  {heat_band(heat)[0].capitalize()}", heat)
    item.setForeground(QColor(tone_color(heat_band(heat)[1])))
    return item


def season_line(game, my, other):
    """(this season's games against them, next meeting), in words."""
    from engine_contract import regular_season_results
    gm = getattr(game, "game_manager", None) or game

    def name(v):
        return getattr(v, "team_name", v)
    won = lost = 0
    try:
        for r in regular_season_results(gm):
            if {name(r.get("home_team")), name(r.get("away_team"))} \
                    == {my, other}:
                won += name(r.get("winner")) == my
                lost += name(r.get("winner")) != my
    except Exception:
        _log.debug("season line", exc_info=True)
    today = str(getattr(gm, "current_date", "") or "")[:10]
    nxt = ""
    for g in getattr(getattr(gm, "league", None), "schedule", None) or []:
        if not isinstance(g, dict) or g.get("played"):
            continue
        if {name(g.get("home_team")), name(g.get("away_team"))} \
                == {my, other} and str(g.get("date"))[:10] >= today:
            day = g["date"]
            nxt = f"{day:%b} {day.day}" if hasattr(day, "day") \
                else str(day)[:10]
            break
    return (f"{won}-{lost}" if won + lost else "Not yet", nxt or "None left")


class RivalriesTabMixin:
    """The Rivalries tab of MoraleScreen."""

    def _make_rivalries_tab(self):
        page = QWidget()
        body = QHBoxLayout(page)
        body.setContentsMargins(0, 8, 0, 0)
        body.setSpacing(12)

        left = QVBoxLayout()
        left.setSpacing(8)
        self._feud_title = QLabel("")
        self._feud_title.setObjectName("section-subheader")
        left.addWidget(self._feud_title)
        self._feud_table = self._feud_grid(
            ["Who", "Between", "How it began", "This season", "Next game",
             "Heat"], [200, 150, 140, 90, 86, 110])
        left.addWidget(self._feud_table)
        title = QLabel("Around the league")
        title.setObjectName("section-subheader")
        left.addWidget(title)
        self._league_feuds = self._feud_grid(
            ["Club", "Against", "How it began", "Heat"],
            [200, 200, 140, 110])
        left.addWidget(self._league_feuds, 1)
        body.addLayout(left, 1)

        side = QVBoxLayout()
        side.setSpacing(10)
        card = QFrame()
        card.setObjectName("tile")
        col = QVBoxLayout(card)
        col.setContentsMargins(14, 10, 14, 12)
        head = QLabel("Name your enemy")
        head.setObjectName("section-subheader")
        col.addWidget(head)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        self._rival_team_pick = QComboBox()
        self._rival_coach_pick = QComboBox()
        for row, (label, pick, kind, word) in enumerate((
                ("A club", self._rival_team_pick, "team", "Name them"),
                ("A coach", self._rival_coach_pick, "coach", "Name him"))):
            what = QLabel(label)
            style_text(what, "muted", 12)
            btn = QPushButton(word)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(
                lambda _c=False, k=kind, p=pick:
                self._declare_rivalry(k, p.currentData()))
            grid.addWidget(what, row, 0)
            grid.addWidget(pick, row, 1)
            grid.addWidget(btn, row, 2)
        grid.setColumnStretch(1, 1)
        col.addLayout(grid)
        self._declared_body = QLabel("")
        self._declared_body.setWordWrap(True)
        style_text(self._declared_body, "text_soft", 13)
        col.addWidget(self._declared_body)
        self._declared_buttons = QVBoxLayout()
        col.addLayout(self._declared_buttons)
        side.addWidget(card)

        card = QFrame()
        card.setObjectName("tile")
        col = QVBoxLayout(card)
        col.setContentsMargins(14, 10, 14, 12)
        head = QLabel("How heat works")
        head.setObjectName("section-subheader")
        col.addWidget(head)
        words = QLabel(HOW_IT_WORKS)
        words.setWordWrap(True)
        style_text(words, "text_soft", 13)
        col.addWidget(words)
        side.addWidget(card)
        side.addStretch()
        holder = QWidget()
        holder.setLayout(side)
        side.setContentsMargins(0, 0, 0, 0)
        holder.setFixedWidth(370)
        body.addWidget(holder)
        return page

    @staticmethod
    def _feud_grid(headers, widths):
        table = make_table(headers, widths, sortable=False)
        head = table.horizontalHeader()
        for c, width in enumerate(widths):
            head.setSectionResizeMode(c, QHeaderView.Interactive)
            head.resizeSection(c, width)
        head.setSectionResizeMode(0, QHeaderView.Stretch)
        table._keep_stretch = True
        return table

    def _load_rivalries(self):
        _gm, team, league = self._resolve()
        if team is None or league is None:
            return
        my = getattr(team, "team_name", "") or ""
        others = own_league_clubs(league, team)
        clubs = {t.team_name for t in others}
        for combo, coach in ((self._rival_team_pick, False),
                             (self._rival_coach_pick, True)):
            kept = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            for t in others:
                boss = self._head_coach(t) if coach else None
                if coach and boss is None:
                    continue
                combo.addItem(
                    f"{getattr(boss, 'full_name', '?')}, {t.team_name}"
                    if coach else t.team_name, t.team_name)
            combo.setCurrentIndex(max(0, combo.findData(kept)))
            combo.blockSignals(False)

        rows = feud_rows(league, team)[:8]
        self._feud_title.setText(
            "Your bad blood" if rows else
            "No bad blood yet. A playoff series usually sees to that.")
        table = self._feud_table
        table.setVisible(bool(rows))
        table.setRowCount(len(rows))
        for i, (who, kind, origin, heat) in enumerate(rows):
            met, nxt = season_line(self.game, my, who) if who in clubs \
                else ("", "")
            self._fill_feud(table, i, (who, kind, origin, met, nxt), heat,
                            clubs, (0,))
        head_like_column(table)
        fit_rows(table)

        rows = league_rows(league, team)[:20]
        table = self._league_feuds
        table.setRowCount(len(rows))
        for i, (a, b, origin, heat) in enumerate(rows):
            self._fill_feud(table, i, (a, b, origin), heat, clubs, (0, 1))
        head_like_column(table)
        self._load_declared(team, league, others)

    @staticmethod
    def _fill_feud(table, i, words, heat, clubs, crests):
        for c, text in enumerate(words):
            item = SortItem(str(text))
            if c in crests and text in clubs:
                item.setIcon(team_icon(text))
            table.setItem(i, c, item)
        table.setItem(i, len(words), heat_item(heat))

    def _load_declared(self, team, league, others):
        clear_layout(self._declared_buttons)
        my = getattr(team, "team_name", "")
        declared = []
        try:
            declared = _rs.declared_rivalries_for(
                list(getattr(league, "rivalries", None) or []), team)
        except Exception:
            _log.debug("declared rivalries", exc_info=True)
        self._declared_body.setText(
            "You keep these alive:" if declared
            else "You haven't named anyone.")
        for r in declared:
            other = other_side(r, {my})
            kind = "team" if r.get("kind") == "team_team" else "coach"
            # A feud with a coach is taken back through his club.
            club = other if kind == "team" else next(
                (t.team_name for t in others if getattr(
                    self._head_coach(t), "full_name", None) == other), "")
            row = QHBoxLayout()
            lab = QLabel(other)
            style_text(lab, "text_strong", 13, 700)
            row.addWidget(lab, 1)
            btn = QPushButton("Take it back")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setEnabled(bool(club))
            btn.clicked.connect(lambda _c=False, k=kind, t=club:
                                self._renounce_rivalry(k, t))
            row.addWidget(btn)
            wrap = QWidget()
            row.setContentsMargins(0, 0, 0, 0)
            wrap.setLayout(row)
            self._declared_buttons.addWidget(wrap)

    def _say_declared(self, text, tone="text"):
        self._declared_body.setText(text)
        style_text(self._declared_body, TOKENS.get(tone, tone), 13, 700)

    def _rival_club(self, league, target):
        return next((t for t in getattr(league, "teams", None) or []
                     if str(getattr(t, "team_name", "")) == str(target)),
                    None)

    def _declare_rivalry(self, kind, target):
        _gm, team, league = self._resolve()
        if team is None or league is None or not target or _rs is None:
            return
        # A friend's game: the host makes the change.
        if self._mp_send("declare_rivalry",
                         {"target_team": target, "target_kind": kind}):
            return
        club = self._rival_club(league, target)
        if club is None:
            self._say_declared(f"Can't find {target}.", "danger")
            return
        try:
            _rec, label = _rs.declare_rivalry_for_gm(
                league, team, club, target_kind=kind)
            self._say_declared(
                f"{label} is your rival now. The league heard about it.",
                "good")
        except ValueError as e:
            text = str(e)
            self._say_declared(text[:1].upper() + text[1:] + ".", "danger")
        except Exception:
            _log.exception("declare rivalry")
            self._say_declared("That didn't go through.", "danger")
        QTimer.singleShot(1500, self._load_rivalries)

    def _renounce_rivalry(self, kind, target):
        _gm, team, league = self._resolve()
        if team is None or league is None or _rs is None:
            return
        if self._mp_send("renounce_rivalry",
                         {"target_team": target, "target_kind": kind}):
            return
        club = self._rival_club(league, target)
        if club is None:
            return
        try:
            done = _rs.renounce_rivalry_for_gm(
                league, team, club, target_kind=kind)
            self._say_declared("You let it go. It will cool from here."
                               if done else "That one is already over.")
        except Exception:
            _log.exception("renounce rivalry")
            self._say_declared("That didn't go through.", "danger")
        QTimer.singleShot(1500, self._load_rivalries)
