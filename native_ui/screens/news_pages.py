"""News: the tabs beside the wire. Storylines, the press, fines and the
fans, each with the people they are about."""
from types import SimpleNamespace

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QProgressBar,
    QVBoxLayout,
)

from native_ui.theme import TOKENS, style_text
from native_ui.widgets.conversation import tidy

from .base import (
    SortItem, avatar_icon, clear_layout, decorate_player_row,
    head_like_column, make_table, player_pos, team_icon, user_team,
)
from .systems_common import fit_rows

MOOD = {"Electric": "good", "Happy": "good", "Content": "text",
        "Restless": "warn", "Disgruntled": "warn", "Toxic": "danger"}
TEMPER = {"stirrer": ("Stirs things up", "warn"),
          "loyalist": ("On your side", "good"),
          "neutral": ("Plays it straight", "muted")}


def is_player(person):
    return hasattr(person, "stats")


def season_stat_line(p):
    """(big figure, words) of a man's season so far."""
    stats = getattr(p, "stats", None)

    def n(key):
        return int(getattr(stats, key, 0) or 0)
    games = n("games_played")
    if player_pos(p) == "G":
        pct = float(getattr(stats, "save_percentage", 0) or 0)
        if pct > 1:
            pct /= 100
        return (f"{pct:.3f}".lstrip("0") if games else "\u2014",
                f"{n('wins')} wins in {games} games")
    return (f"{n('goals') + n('assists')} pts",
            f"{n('goals')} goals, {n('assists')} assists in {games} games")


def heat_words(heat):
    return ("Everybody is talking about it" if heat >= 70 else
            "Getting loud" if heat >= 40 else "Simmering")


def level_words(value, high, middle, low):
    return high if value >= 70 else middle if value >= 45 else low


def _title(text):
    lab = QLabel(text)
    lab.setObjectName("section-header")
    return lab


def _line(text, tone="text_soft", size=13, weight=500):
    lab = QLabel(text)
    lab.setWordWrap(True)
    style_text(lab, tone, size, weight)
    return lab


def _grid(headers, widths, stretch):
    table = make_table(headers, widths, sortable=False)
    table._keep_stretch = True
    for c in stretch:
        table.horizontalHeader().setSectionResizeMode(c, QHeaderView.Stretch)
    return table


def _put(table, row, cells):
    """One row: plain text, a number, or (text, tone)."""
    for c, cell in enumerate(cells):
        text, tone = cell if isinstance(cell, tuple) else (cell, None)
        item = text if isinstance(text, SortItem) else SortItem(str(text))
        if tone:
            item.setForeground(QColor(TOKENS[tone]))
        table.setItem(row, c, item)


def _club_cell(name):
    item = SortItem(str(name or ""))
    icon = team_icon(name) if name else None
    if icon:
        item.setIcon(icon)
    return item


def _done(table):
    head_like_column(table)
    fit_rows(table)
    return table


class NewsPagesMixin:
    """Needs self.game, _open_team, _open_player and _person_named."""

    # -- storylines ------------------------------------------------------
    def _story_card(self, story):
        card = QFrame()
        card.setObjectName("tile")
        row = QHBoxLayout(card)
        row.setContentsMargins(12, 10, 14, 10)
        row.setSpacing(12)
        man = None
        for s in story.get("subjects") or []:
            man = man or self._person_named(s["name"])
        if man is None and story["kind"] == "hot_seat":
            man = self._person_named(story["title"].split(" on the ")[0])
        face = QLabel()
        icon = (avatar_icon(man, size=56) if man is not None
                else team_icon(story["team"], size=56))
        if icon:
            face.setPixmap(icon.pixmap(56, 56))
        row.addWidget(face, 0, Qt.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(3)
        words.addWidget(_line(" \u00b7 ".join(
            x for x in (story["kind_label"], story["team"]) if x),
            "muted", 12, 600))
        words.addWidget(_line(tidy(story["title"]), "text_strong", 15, 800))
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(int(story["heat"]))
        bar.setTextVisible(False)
        bar.setFixedHeight(8)
        words.addWidget(bar)
        words.addWidget(_line(heat_words(story["heat"]), "text_soft", 12))
        row.addLayout(words, 1)
        if man is not None and is_player(man):
            card.setCursor(Qt.PointingHandCursor)
            card.mouseReleaseEvent = lambda _e, m=man: self._open_player(m)
        elif story["team"]:
            card.setCursor(Qt.PointingHandCursor)
            card.mouseReleaseEvent = \
                lambda _e, t=story["team"]: self._open_team(t)
        return card

    def _fill_storylines(self, layout, narratives, beefs):
        from .rivalries_tab import heat_item, league_rows
        from .news import _league
        clear_layout(layout)
        layout.addWidget(_title("What the league is talking about"))
        if narratives:
            grid = QGridLayout()
            grid.setSpacing(10)
            for i, story in enumerate(narratives[:12]):
                grid.addWidget(self._story_card(story), i // 2, i % 2)
            for c in (0, 1):
                grid.setColumnStretch(c, 1)
            layout.addLayout(grid)
        else:
            layout.addWidget(_line(
                "Quiet for now. Long slumps, hot seats and heated games "
                "start the talk."))
        if beefs:
            layout.addWidget(_title("Coaches against the press"))
            table = _grid(["Coach", "Club", "Reporter", "How bad",
                           "Last heard"], [200, 210, 180, 150, 140], (0, 1))
            table.setRowCount(len(beefs))
            for i, b in enumerate(beefs):
                coach = SortItem(b["coach"])
                man = self._person_named(b["coach"])
                if man is not None:
                    coach.setIcon(avatar_icon(man))
                quiet = b["days_quiet"]
                _put(table, i, [
                    coach, _club_cell(b["team"]), b["reporter"],
                    (b["level_label"], "danger" if b["level"] >= 3
                     else "warn" if b["level"] == 2 else "text"),
                    f"{quiet} days ago" if quiet else "Just now"])
            layout.addWidget(_done(table))
        feuds = league_rows(_league(self.game), user_team(self.game))[:12]
        if feuds:
            layout.addWidget(_title("Bad blood"))
            table = _grid(["Club", "Against", "Heat"], [260, 260, 200],
                          (0, 1))
            table.setRowCount(len(feuds))
            for i, (a, b, heat) in enumerate(
                    (r[0], r[1], r[-1]) for r in feuds):
                _put(table, i, [_club_cell(a), _club_cell(b),
                                heat_item(heat)])
            table.cellClicked.connect(
                lambda r, c, t=table: self._open_team(t.item(r, c).text())
                if c < 2 else None)
            layout.addWidget(_done(table))
        layout.addStretch()

    # -- the press -------------------------------------------------------
    def _fill_press(self, layout, markets):
        clear_layout(layout)
        mine = str(getattr(user_team(self.game), "team_name", "") or "")
        ours = next((m for m in markets if m["market"] == mine), None)
        if ours:
            layout.addWidget(_title("Who covers your club"))
            row = QHBoxLayout()
            row.setSpacing(10)
            for r in ours["reporters"]:
                card = QFrame()
                card.setObjectName("tile")
                line = QHBoxLayout(card)
                line.setContentsMargins(12, 10, 14, 10)
                line.setSpacing(12)
                face = QLabel()
                face.setPixmap(avatar_icon(SimpleNamespace(
                    full_name=r["name"], id=r["name"]),
                    size=64, faces=False).pixmap(64, 64))
                line.addWidget(face, 0, Qt.AlignTop)
                words = QVBoxLayout()
                words.setSpacing(2)
                temper, tone = TEMPER.get(r["archetype"], TEMPER["neutral"])
                words.addWidget(_line(r["name"], "text_strong", 15, 800))
                words.addWidget(_line(temper, tone, 12, 700))
                words.addWidget(_line(r["archetype_blurb"]))
                words.addWidget(_line(
                    level_words(r["fan_approval"], "Loved by the fans",
                                "Well read by the fans",
                                "Not popular with the fans"), "muted", 12))
                line.addLayout(words, 1)
                row.addWidget(card, 1)
            layout.addLayout(row)
            layout.addWidget(_line(
                "The press here is "
                + level_words(ours["intensity"], "loud", "steady", "small")
                + ", " + level_words(ours["adversarial"], "hard on a coach",
                                     "fair", "friendly")
                + " and " + level_words(
                    ours["patience"], "patient with a rebuild.",
                    "willing to wait a while.", "quick to turn.")))
        if not markets:
            layout.addWidget(_line(
                "No reporters yet. They arrive with the first game."))
            layout.addStretch()
            return
        layout.addWidget(_title("The loudest places to play"))
        table = _grid(["Club", "How loud", "With the coach", "Patience",
                       "Reporters"], [230, 110, 140, 130, 380], (0, 4))
        table.setRowCount(len(markets))
        for i, m in enumerate(markets):
            _put(table, i, [
                _club_cell(m["market"]), m["intensity"],
                level_words(m["adversarial"], "Hard", "Fair", "Friendly"),
                level_words(m["patience"], "Patient", "Some", "None"),
                ", ".join(r["name"] for r in m["reporters"])])
            table.item(i, 1).setTextAlignment(Qt.AlignCenter)
        table.cellClicked.connect(
            lambda r, _c: self._open_team(markets[r]["market"]))
        layout.addWidget(_done(table))
        layout.addStretch()

    # -- fines -------------------------------------------------------------
    def _fill_fines(self, layout, fines, total):
        clear_layout(layout)
        if not fines:
            layout.addWidget(_title("Nobody has been fined this season"))
            layout.addWidget(_line(
                "A man who goes after the officials, or a club that skips "
                "the press, pays for it here."))
            layout.addWidget(_title("Your shortest fuses"))
            team = user_team(self.game)
            men = sorted(getattr(team, "roster", None) or [],
                         key=lambda p: -float(
                             getattr(p, "aggression", 0) or 0))[:12]
            table = _grid(["Player", "Pos", "Penalty minutes"],
                          [260, 70, 150], (0,))
            table.setRowCount(len(men))
            for i, p in enumerate(men):
                pim = getattr(getattr(p, "stats", None),
                              "penalty_minutes", None)
                _put(table, i, [str(getattr(p, "full_name", "?")),
                                player_pos(p), pim or 0])
                table.item(i, 2).setTextAlignment(Qt.AlignCenter)
                decorate_player_row(table, i, p, 0, pos_col=1)
            layout.addWidget(_done(table))
            layout.addStretch()
            return
        by_man = {}
        for f in fines:
            by_man[f["name"]] = by_man.get(f["name"], 0) + f["amount"]
        worst = max(by_man, key=by_man.get)
        layout.addWidget(_title(f"${total:,} in fines this season"))
        layout.addWidget(_line(
            f"{len(fines)} so far. {worst} has paid the most, "
            f"${by_man[worst]:,}."))
        table = _grid(["Who", "Club", "What for", "Date", "Fine"],
                      [220, 220, 260, 120, 100], (0, 1, 2))
        table.setRowCount(len(fines))
        for i, f in enumerate(fines):
            who = SortItem(f["name"])
            man = self._person_named(f["name"])
            if man is not None:
                who.setIcon(avatar_icon(man))
            reason = f["reason"]
            _put(table, i, [who, _club_cell(f["team"]),
                            reason[:1].upper() + reason[1:],
                            f["date_label"], f"${f['amount']:,}"])
            table.item(i, 4).setTextAlignment(Qt.AlignCenter)

        def go(r, c):
            man = self._person_named(fines[r]["name"])
            if c == 0 and man is not None and is_player(man):
                self._open_player(man)
            elif c == 1:
                self._open_team(fines[r]["team"])
        table.cellClicked.connect(go)
        layout.addWidget(_done(table))
        layout.addStretch()

    # -- the fans ----------------------------------------------------------
    def _fill_fans(self, layout, teams, men):
        from ..widgets.season_strip import StarCard
        clear_layout(layout)
        rows = (men or {}).get("rows") or []
        if rows:
            layout.addWidget(_title("The men your building loves"))
            row = QHBoxLayout()
            row.setSpacing(10)
            for r in rows[:3]:
                card = StarCard(r["player"], r["tier"], f"{r['score']:.0f}",
                                tidy((r["reasons"] or [""])[0]))
                card.clicked.connect(self._open_player)
                row.addWidget(card, 1)
            layout.addLayout(row)
            table = _grid(["Player", "Pos", "Love", "Standing", "Why"],
                          [230, 60, 70, 150, 360], (0, 4))
            rest = rows[3:12]
            table.setRowCount(len(rest))
            for i, r in enumerate(rest):
                _put(table, i, [r["name"], player_pos(r["player"]),
                                f"{r['score']:.0f}", r["tier"],
                                tidy(", ".join(r["reasons"][:2]))])
                table.item(i, 2).setTextAlignment(Qt.AlignCenter)
                decorate_player_row(table, i, r["player"], 0, pos_col=1)
            if rest:
                layout.addWidget(_done(table))
        if teams:
            layout.addWidget(_title("The mood in every building"))
            mine = str(getattr(user_team(self.game), "team_name", "") or "")
            table = _grid(["Club", "Mood", "Out of 100", "What moved it last"],
                          [240, 130, 100, 420], (0, 3))
            table.setRowCount(len(teams))
            for i, t in enumerate(teams):
                last = (t.get("drivers") or [None])[0]
                why = ""
                if last:
                    move = last.get("delta", 0) or 0
                    why = tidy(f"{last.get('reason', '')} ({move:+g})")
                _put(table, i, [
                    _club_cell(t["name"]),
                    (t["label"], MOOD.get(t["label"], "text")),
                    f"{t['sentiment']:.0f}", why[:1].upper() + why[1:]])
                table.item(i, 2).setTextAlignment(Qt.AlignCenter)
                if t["name"] == mine:
                    font = table.item(i, 0).font()
                    font.setBold(True)
                    table.item(i, 0).setFont(font)
            table.cellClicked.connect(
                lambda r, _c: self._open_team(teams[r]["name"]))
            layout.addWidget(_done(table))
        if not rows and not teams:
            layout.addWidget(_line("The fans have nothing to go on yet."))
        layout.addStretch()
