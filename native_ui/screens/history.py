"""League History: every club's records and who is chasing them, past
seasons, career leaders, the Hall of Fame, the advanced numbers and the
season reviews. Read only."""
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QTabWidget,
    QTableWidgetItem, QScrollArea, QFrame, QPushButton, QGridLayout,
    QHeaderView,
)
from PySide6.QtCore import Qt

from .base import (BaseScreen, SortItem, avatar_icon, clear_layout,
                   head_like_column, make_table, player_pos, team_icon)
from .history_book import RecordBook, bar, hall_bar, man_row
from .systems_common import fit_rows
from native_ui.safe import safe_call
from native_ui.theme import style_text


_HISTORY_CATS = {"points": "Points", "goals": "Goals", "assists": "Assists",
                 "wins": "Wins", "shutouts": "Shutouts",
                 "save_pct": "Save percentage"}
TABS = ["records", "seasons", "leaders", "hof", "advanced", "reviews"]


def _gm(game):
    return safe_call(lambda: getattr(game, "game_manager", None), context="history/resolve_gm") or game


def _league(game):
    gm = _gm(game)
    return (safe_call(lambda: gm.league, context="history/resolve_league")
            or safe_call(lambda: getattr(game, "league", None), context="history/resolve_league"))


def _hist(game):
    """LeagueHistory with the same defensive fallbacks as the web bridge."""
    h = safe_call(lambda: getattr(_gm(game), "league_history", None), context="history/resolve_history")
    if h is None:
        h = safe_call(lambda: getattr(game, "league_history", None), context="history/resolve_history")
    if h is None:
        league = _league(game)
        h = safe_call(lambda: getattr(league, "history", None), context="history/resolve_history") if league else None
    return h


def _league_players(game):
    """Everyone still playing who may have an NHL career on file: a man in
    the AHL or without a club keeps his place in the book."""
    league = _league(game)
    pools = [getattr(league, "free_agents", None) or []]
    for t in getattr(league, "teams", None) or []:
        pools += [getattr(t, "roster", None) or [],
                  getattr(t, "ahl_roster", None) or []]
    return list({id(p): p for pool in pools for p in pool}.values())


def _fill_width(table, name_col):
    table._keep_stretch = True
    head = table.horizontalHeader()
    for c in range(table.columnCount()):
        head.setSectionResizeMode(c, QHeaderView.Stretch if c == name_col
                                  else QHeaderView.Interactive)


def _strength(team):
    best = sorted((p.overall_rating() for p in team.roster), reverse=True)
    return sum(best[:18])


class HistoryScreen(BaseScreen):
    title = "History"

    def _build_body(self):
        self._loaded = {}
        head = QLabel("League History")
        style_text(head, "text_strong", 20, 800)
        self._say = QLabel("")
        self._say.setWordWrap(True)
        style_text(self._say, "text_soft", 13)
        self._layout.addWidget(head)
        self._layout.addWidget(self._say)
        self._tabs = QTabWidget()
        for make, label in (
                (self._make_records_page, "Club records"),
                (self._make_seasons_page, "Past seasons"),
                (self._make_leaders_page, "Career leaders"),
                (self._make_hof_page, "Hall of Fame"),
                (self._make_advanced_page, "Advanced"),
                (self._make_reviews_page, "Season reviews")):
            self._tabs.addTab(make(), label)
        self._tabs.currentChanged.connect(self._on_tab_changed)
        self._layout.addWidget(self._tabs, 1)

    def _scroll_host(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(0, 8, 4, 0)
        layout.setSpacing(10)
        scroll.setWidget(inner)
        return scroll, inner, layout

    def _open_man(self, p):
        show = getattr(self.main_window, "show_player", None)
        if callable(show) and p is not None:
            show(p)

    def _clubs(self):
        """The clubs of your own league."""
        teams = list(getattr(_league(self.game), "teams", None) or [])
        mine = getattr(getattr(_gm(self.game), "user_team", None),
                       "league_name", None)
        return [t for t in teams
                if getattr(t, "league_name", None) == mine] or teams

    def _seasons(self):
        hist = _hist(self.game)
        return (safe_call(hist.champions_list, [],
                          context="history/seasons")
                if hist is not None else []) or []

    # --- club records ---------------------------------------------------
    def _make_records_page(self):
        scroll, _inner, layout = self._scroll_host()
        row = QHBoxLayout()
        self._records_team = QComboBox()
        self._records_team.setMinimumWidth(240)
        self._records_team.currentIndexChanged.connect(
            lambda _i: self._load_records(init=False))
        self._records_say = QLabel("")
        style_text(self._records_say, "text_soft", 13)
        row.addWidget(self._records_team)
        row.addSpacing(8)
        row.addWidget(self._records_say, 1)
        layout.addLayout(row)
        self._book = RecordBook(self._open_man)
        layout.addWidget(self._book)
        layout.addStretch()
        return scroll

    def _load_records(self, init=True):
        combo = self._records_team
        clubs = {t.team_name: t for t in self._clubs()}
        if init and combo.count() != len(clubs):
            mine = getattr(getattr(_gm(self.game), "user_team", None),
                           "team_name", "")
            combo.blockSignals(True)
            combo.clear()
            for n in sorted(clubs):
                combo.addItem(team_icon(n, 20), n, n)
            combo.setCurrentIndex(max(0, combo.findData(mine)))
            combo.blockSignals(False)
        team = clubs.get(combo.currentData())
        book = getattr(_hist(self.game), "franchise_records", None)
        if team is None or book is None:
            self._records_say.setText("No record book on file.")
            return
        length = int(getattr(_league(self.game), "season_games_count", 0)
                     or 82)
        gp = int(getattr(team, "games_played", 0) or 0)
        broken = self._book.show_club(book, team, max(0, length - gp))
        self._records_say.setText(
            f"{broken} record{'s' * (broken != 1)} already broken. The "
            "book is rewritten when the season ends." if broken else
            "Who set them, and who on the roster is closest now.")

    # --- past seasons ---------------------------------------------------
    def _make_seasons_page(self):
        scroll, _inner, layout = self._scroll_host()
        self._seasons_layout = layout
        return scroll

    def _load_seasons(self):
        layout = self._seasons_layout
        clear_layout(layout)
        seasons = self._seasons()
        if not seasons:
            self._first_season(layout)
            return
        by_name = {}
        for p in _league_players(self.game):
            by_name.setdefault(str(getattr(p, "full_name", "")), p)
        for s in sorted(seasons, key=lambda s: -int(s.get("year", 0) or 0)):
            layout.addWidget(self._season_card(s, by_name))
        layout.addStretch()

    def _season_card(self, s, by_name):
        card = QFrame()
        card.setObjectName("tile")
        row = QHBoxLayout(card)
        row.setContentsMargins(16, 12, 16, 12)
        row.setSpacing(16)
        champ = str(s.get("champion") or "")
        badge = QLabel()
        badge.setPixmap(team_icon(champ, 72).pixmap(72, 72))
        row.addWidget(badge, 0, Qt.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(2)
        beat = ""
        if s.get("runner_up"):
            beat = (f"Beat {s['runner_up']} {s.get('series_score') or ''}"
                    ).strip()
        top = (f"Best record: {s['presidents_trophy']}"
               if s.get("presidents_trophy") else "")
        for text, tone, px, weight in (
                (str(s.get("year", "")), "gold", 14, 800),
                (champ or "No champion", "text_strong", 19, 800),
                (beat, "text_soft", 13, 500), (top, "muted", 12, 500)):
            if text:
                lab = QLabel(text)
                style_text(lab, tone, px, weight)
                words.addWidget(lab)
        words.addStretch()
        row.addLayout(words, 2)
        awards = dict(s.get("awards") or {})
        if s.get("conn_smythe"):
            awards = {"Playoff MVP": s["conn_smythe"], **awards}
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(4)
        for i, (trophy, who) in enumerate(awards.items()):
            man = by_name.get(str(who))
            cell = (man_row(man, str(trophy), "gold", self._open_man, 32)
                    if man is not None else self._plain_award(trophy, who))
            grid.addWidget(cell, i // 3, i % 3)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        row.addLayout(grid, 5)
        return card

    @staticmethod
    def _plain_award(trophy, who):
        holder = QWidget()
        lay = QVBoxLayout(holder)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(0)
        for text, tone, weight in ((str(who), "text_strong", 700),
                                   (str(trophy), "gold", 600)):
            lab = QLabel(text)
            style_text(lab, tone, 13 if weight == 700 else 12, weight)
            lay.addWidget(lab)
        return holder

    def _first_season(self, layout):
        """Nothing is finished yet: last season's best, and who could put
        the first name on the list."""
        from native_ui.widgets.season_strip import StarCard
        from .base import last_season_line
        rows = [(p, ls) for t in self._clubs() for p in t.roster
                if (ls := last_season_line(p))]
        men = [r for r in rows if player_pos(r[0]) != "G"]
        nets = [r for r in rows if player_pos(r[0]) == "G"]
        if men:
            head = QLabel("The best of last season")
            style_text(head, "text_strong", 15, 700)
            layout.addWidget(head)
            line = QHBoxLayout()
            line.setSpacing(10)
            p, ls = max(men, key=lambda r: r[1]["pts"])
            stars = [(p, "Most points", str(ls["pts"]),
                      f"{ls['g']} goals, {ls['a']} assists")]
            p, ls = max(men, key=lambda r: r[1]["g"])
            stars.append((p, "Most goals", str(ls["g"]),
                          f"in {ls['gp']} games"))
            backs = [r for r in men if player_pos(r[0]).endswith("D")]
            if backs:
                p, ls = max(backs, key=lambda r: r[1]["pts"])
                stars.append((p, "Top defenceman", str(ls["pts"]),
                              f"{ls['g']} goals, {ls['a']} assists"))
            if nets:
                p, ls = max(nets, key=lambda r: r[1].get("w", 0) or 0)
                stars.append((p, "Most wins in net", str(ls.get("w", 0)),
                              f"in {ls['gp']} games"))
            for star in stars:
                card = StarCard(*star)
                card.clicked.connect(self._open_man)
                line.addWidget(card, 1)
            layout.addLayout(line)
        head = QLabel("Who could win the first title")
        style_text(head, "text_strong", 15, 700)
        layout.addWidget(head)
        grid = QGridLayout()
        grid.setSpacing(10)
        clubs = sorted(self._clubs(), key=lambda t: (
            -2 * int(t.wins or 0) - int(getattr(t, "ot_losses", 0) or 0),
            -_strength(t)))[:8]
        for i, t in enumerate(clubs):
            best = max(t.roster, key=lambda p: p.overall_rating(),
                       default=None)
            card = QFrame()
            card.setObjectName("tile")
            cl = QHBoxLayout(card)
            cl.setContentsMargins(14, 8, 14, 8)
            cl.setSpacing(12)
            badge = QLabel()
            badge.setPixmap(team_icon(t.team_name, 44).pixmap(44, 44))
            cl.addWidget(badge)
            words = QVBoxLayout()
            words.setSpacing(0)
            name = QLabel(t.team_name)
            style_text(name, "text_strong", 14, 800)
            words.addWidget(name)
            played = int(t.wins or 0) + int(t.losses or 0) + int(
                getattr(t, "ot_losses", 0) or 0)
            rec = QLabel(f"{t.wins}-{t.losses}-{t.ot_losses}" if played
                         else "Nobody has played yet")
            style_text(rec, "muted", 12)
            words.addWidget(rec)
            cl.addLayout(words, 1)
            if best is not None:
                cl.addWidget(man_row(best, "Their best man", "muted",
                                     self._open_man, 36), 1)
            grid.addWidget(card, i // 2, i % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)
        layout.addStretch()

    # --- career leaders -------------------------------------------------
    def _make_leaders_page(self):
        scroll, _inner, layout = self._scroll_host()
        ctl = QHBoxLayout()
        self._leaders_cats = QComboBox()
        for key, label in _HISTORY_CATS.items():
            self._leaders_cats.addItem(label, key)
        self._leaders_cats.setMinimumWidth(200)
        self._leaders_cats.currentIndexChanged.connect(
            lambda _i: self._load_leaders())
        ctl.addWidget(self._leaders_cats)
        self._leaders_note = QLabel("")
        style_text(self._leaders_note, "muted", 13)
        ctl.addSpacing(8)
        ctl.addWidget(self._leaders_note, 1)
        layout.addLayout(ctl)
        self._podium = QHBoxLayout()
        self._podium.setSpacing(10)
        layout.addLayout(self._podium)
        self._leaders_table = make_table(
            ["#", "Player", "Club", "Games", "Points"],
            [50, 300, 260, 100, 130], sortable=True)
        _fill_width(self._leaders_table, 1)
        self._leaders_table.cellClicked.connect(self._leader_clicked)
        layout.addWidget(self._leaders_table)
        layout.addStretch()
        return scroll

    def _leader_clicked(self, row, _col):
        item = self._leaders_table.item(row, 1)
        if item is not None:
            self._open_man(getattr(self, "_leader_men", {}).get(
                item.data(Qt.UserRole + 5)))

    def _load_leaders(self):
        from league_history import LeagueHistory
        from native_ui.widgets.season_strip import StarCard
        cat = self._leaders_cats.currentData() or "points"
        table = self._leaders_table
        players = _league_players(self.game)
        leaders = safe_call(
            lambda: LeagueHistory.career_leaders(
                players, cat, limit=25, retired=getattr(
                    _league(self.game), "retired_players", None)),
            [], context="history/leaders") or []
        # Nobody leads with nothing: a new league's book is empty.
        leaders = [ld for ld in leaders if float(ld.get("value", 0) or 0)]
        self._leaders_note.setText(
            "Everything on file, retired men included." if leaders else
            "No career totals on file yet. The book opens with the first "
            "games." if cat != "save_pct" else
            "A goalie needs 200 games to be listed here.")
        men = {}
        for p in players:
            men.setdefault((str(getattr(p, "full_name", "")),
                            str(getattr(p, "team_name", "") or "")), p)
        clear_layout(self._podium)
        table.setSortingEnabled(False)  # filling a sorted table moves rows
        table.setRowCount(len(leaders))
        table.setVisible(bool(leaders))
        self._leader_men = {}
        for i, ld in enumerate(leaders):
            v, club = ld["value"], str(ld.get("team") or "")
            text = f"{v:.3f}" if cat == "save_pct" else f"{int(v):,}"
            games = int(ld.get("games", 0) or 0)
            p = men.get((str(ld.get("name", "")), club))
            self._leader_men[i] = p
            if i < 3 and p is not None:
                card = StarCard(p, ("The leader", "Second", "Third")[i],
                                text, f"{club}, {games} games")
                card.clicked.connect(self._open_man)
                self._podium.addWidget(card, 1)
            for col, (txt, key) in enumerate((
                    (str(i + 1), i + 1), (str(ld.get("name", "?")), None),
                    (club or "Retired", None), (str(games), games),
                    (text, float(v)))):
                item = SortItem(txt)
                if key is not None:
                    item._sort_key = key
                    item.setData(Qt.UserRole, key)
                if col in (0, 3, 4):
                    item.setTextAlignment(Qt.AlignCenter)
                if col == 1:
                    item.setData(Qt.UserRole + 5, i)
                    if p is not None:
                        item.setIcon(avatar_icon(p))
                if col == 2 and club:
                    item.setIcon(team_icon(club, 20))
                table.setItem(i, col, item)
        table.setHorizontalHeaderItem(
            4, QTableWidgetItem(_HISTORY_CATS[cat]))
        head_like_column(table)
        fit_rows(table)
        table.setSortingEnabled(True)

    # --- Hall of Fame ---------------------------------------------------
    def _make_hof_page(self):
        scroll, _inner, layout = self._scroll_host()
        self._hof_layout = layout
        return scroll

    def _load_hof(self):
        layout = self._hof_layout
        clear_layout(layout)
        inds = sorted(
            getattr(_hist(self.game), "hall_of_fame", None) or [],
            key=lambda x: -int(x.get("year_inducted", 0) or 0))
        say = QLabel(
            "A great career goes in on the day he retires: "
            "1,000 points, 500 goals or 1,200 games for a skater, 300 "
            "wins or 600 games for a goalie, or a name that outgrew the "
            "game."
            + ("" if inds else " Nobody is in yet."))
        say.setWordWrap(True)
        style_text(say, "text_soft", 13)
        layout.addWidget(say)
        grid = QGridLayout()
        grid.setSpacing(10)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        for i, ind in enumerate(inds):
            grid.addWidget(self._plaque(ind), i // 3, i % 3)
        layout.addLayout(grid)
        near = sorted(((hall_bar(p), p) for p in
                       _league_players(self.game)), key=lambda r: -r[0][0])
        skaters, nets = ([r for r in near if r[0][0] > 0
                          and (player_pos(r[1]) == "G") == net][:6]
                         for net in (False, True))
        road = skaters + nets
        if road:
            head = QLabel("On the road to it")
            style_text(head, "text_strong", 15, 700)
            layout.addWidget(head)
            grid = QGridLayout()
            grid.setSpacing(10)
            for i, ((share, words), p) in enumerate(road):
                card = QFrame()
                card.setObjectName("tile")
                cl = QVBoxLayout(card)
                cl.setContentsMargins(14, 8, 14, 12)
                age = int(getattr(p, "age", 0) or 0)
                cl.addWidget(man_row(
                    p, f"{words}, aged {age}", "text_soft",
                    self._open_man, 52))
                cl.addWidget(bar(share, "gold"))
                grid.addWidget(card, i // 3, i % 3)
                grid.setColumnStretch(i % 3, 1)
            layout.addLayout(grid)
        layout.addStretch()

    def _plaque(self, ind):
        pos = str(ind.get("position", "") or "")
        net = "GOALIE" in pos.upper()
        card = QFrame()
        card.setObjectName("tile")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 10, 14, 10)
        cl.setSpacing(2)
        figures = ((f"{ind.get('wins', 0)} wins, {ind.get('shutouts', 0)} "
                    "shutouts") if net else
                   (f"{ind.get('goals', 0)} goals, {ind.get('assists', 0)} "
                    f"assists, {ind.get('points', 0)} points"))
        cups = int(ind.get("cups") or 0)
        for text, tone, px, weight in (
                (str(ind.get("name", "?")), "gold", 17, 800),
                (f"{pos.replace('_', ' ').capitalize()}, inducted "
                 f"{ind.get('year_inducted', '?')}", "muted", 12, 500),
                (f"{figures} in {ind.get('games', 0)} games", "text_strong",
                 13, 600),
                (", ".join(ind.get("teams") or []), "text_soft", 12, 500),
                (f"{cups} championship{'s' * (cups != 1)}" if cups else "",
                 "gold", 12, 700),
                (", ".join(map(str, ind.get("awards") or [])), "text_soft",
                 12, 500)):
            if text:
                lab = QLabel(text)
                lab.setWordWrap(True)
                style_text(lab, tone, px, weight)
                cl.addWidget(lab)
        cl.addStretch()
        return card

    # --- advanced stats -------------------------------------------------
    def _make_advanced_page(self):
        scroll, _inner, layout = self._scroll_host()
        self._adv_note = QLabel("")
        self._adv_note.setWordWrap(True)
        style_text(self._adv_note, "muted", 13)
        layout.addWidget(self._adv_note)
        self._adv_leaders_layout = QGridLayout()
        self._adv_leaders_layout.setSpacing(10)
        for c in range(4):
            self._adv_leaders_layout.setColumnStretch(c, 1)
        layout.addLayout(self._adv_leaders_layout)
        heads = ["CF%", "FF%", "xGF%", "GF%", "PDO", "PP%", "PK%", "SRS"]
        self._adv_table = make_table(
            ["Club"] + heads, [260] + [95] * len(heads), sortable=True)
        _fill_width(self._adv_table, 0)
        from advanced_metrics import GLOSSARY
        for i, key in enumerate(heads, 1):
            tip = GLOSSARY.get(key)
            if tip:
                self._adv_table.horizontalHeaderItem(i).setToolTip(tip)
        layout.addWidget(self._adv_table)
        layout.addStretch()
        return scroll

    def _load_advanced(self):
        from advanced_metrics import (
            GLOSSARY, league_leaders_advanced, team_advanced)
        teams = self._clubs()
        table = self._adv_table
        clear_layout(self._adv_leaders_layout)
        on = any(int(getattr(t, "wins", 0) or 0)
                 + int(getattr(t, "losses", 0) or 0) for t in teams)
        table.setVisible(on)
        if not on:
            # Estimates before a game is played would only show what the
            # scouts are not supposed to know.
            table.setRowCount(0)
            self._adv_note.setText(
                "No games played yet. These numbers need real minutes, so "
                "here is what each of them will tell you.")
            words = [(k, v) for k, v in GLOSSARY.items()
                     if not k.startswith("_")]
            for i, (k, v) in enumerate(words):
                card = QFrame()
                card.setObjectName("tile")
                cl = QVBoxLayout(card)
                term, what = QLabel(k), QLabel(v)
                style_text(term, "gold", 14, 800)
                style_text(what, "text_soft", 12)
                what.setWordWrap(True)
                cl.addWidget(term)
                cl.addWidget(what)
                cl.addStretch()
                self._adv_leaders_layout.addWidget(card, i // 4, i % 4)
            return
        self._adv_note.setText(
            "Estimates from ice time and production, not from tracking. "
            "Hover a heading for what it means.")
        players = [p for t in teams for p in t.roster]
        cats = [("Expected goals", "ixG", "ixg"),
                ("Share of the chances", "xGF%", "xgf_pct"),
                ("Share of the shots", "CF%", "cf_pct"),
                ("Points an hour", "P/60", "p_per60"),
                ("Luck", "PDO", "pdo"),
                ("Game score", "Game Score", "game_score"),
                ("Goals saved over expected", "GSAx", "gsax")]
        at = 0
        for label, key, cat in cats:
            rows = league_leaders_advanced(players, cat, limit=4)
            if not rows:
                continue
            card = QFrame()
            card.setObjectName("tile")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(14, 8, 14, 10)
            cl.setSpacing(3)
            head = QLabel(label)
            style_text(head, "gold", 14, 800)
            head.setToolTip(GLOSSARY.get(key, ""))
            cl.addWidget(head)
            for r in rows:
                v = r["value"]
                cl.addWidget(man_row(
                    r["player"], f"{v:.3f}" if cat == "pdo" else
                    f"{v:.1f}", "text_soft", self._open_man, 32))
            cl.addStretch()
            self._adv_leaders_layout.addWidget(card, at // 4, at % 4)
            at += 1
        from .team_analytics import league_numbers
        real = league_numbers(teams, _gm(self.game))
        mine = getattr(getattr(_gm(self.game), "user_team", None),
                       "team_name", "")
        table.setSortingEnabled(False)
        table.setRowCount(len(teams))
        models = [team_advanced(t) for t in teams]
        # Shares of one rink: the league has to average fifty.
        level = {k: 50 - sum(getattr(m, k) for m in models) / len(models)
                 for k in ("cf_pct", "ff_pct", "xgf_pct")}
        for i, (t, m) in enumerate(zip(teams, models)):
            vals = [f"{getattr(m, k) + level.get(k, 0):.1f}"
                    for k in ("cf_pct", "ff_pct", "xgf_pct", "gf_pct")]
            vals.append(f"{m.pdo:.3f}")
            for k in ("pp", "pk"):
                v = real[k].get(t.team_name)
                vals.append("" if v is None else f"{v:.1f}")
            vals.append(f"{m.srs:+.2f}")
            name = SortItem(t.team_name)
            name.setIcon(team_icon(t.team_name, 20))
            table.setItem(i, 0, name)
            for c, v in enumerate(vals, 1):
                item = SortItem(v)
                item._sort_key = float(v or -1)
                item.setData(Qt.UserRole, item._sort_key)
                item.setTextAlignment(Qt.AlignCenter)
                table.setItem(i, c, item)
            if t.team_name == mine:
                for c in range(table.columnCount()):
                    font = table.item(i, c).font()
                    font.setBold(True)
                    table.item(i, c).setFont(font)
        head_like_column(table)
        fit_rows(table)
        table.setSortingEnabled(True)
        table.sortByColumn(3, Qt.DescendingOrder)

    # --- season reviews -------------------------------------------------
    def _make_reviews_page(self):
        scroll, _inner, layout = self._scroll_host()
        ctl = QHBoxLayout()
        club_lbl = QLabel("Club")
        style_text(club_lbl, "muted", 13)
        ctl.addWidget(club_lbl)
        self._reviews_team = QComboBox()
        self._reviews_team.currentIndexChanged.connect(
            lambda _i: self._load_reviews(init=False))
        ctl.addWidget(self._reviews_team)
        yr_lbl = QLabel("Season")
        style_text(yr_lbl, "muted", 13)
        ctl.addWidget(yr_lbl)
        self._reviews_year = QComboBox()
        self._reviews_year.currentIndexChanged.connect(
            lambda _i: self._load_reviews(init=False))
        ctl.addWidget(self._reviews_year)
        ctl.addStretch()
        self._recaps_btn = QPushButton("Draft recaps")
        self._recaps_btn.clicked.connect(
            lambda: self.navigate_to("draft_recap"))
        ctl.addWidget(self._recaps_btn)
        layout.addLayout(ctl)
        self._review_card = QLabel("")
        self._review_card.setWordWrap(True)
        style_text(self._review_card, "text_soft", 14)
        card = QFrame()
        card.setObjectName("tile")
        inside = QVBoxLayout(card)
        inside.setContentsMargins(18, 14, 18, 14)
        inside.addWidget(self._review_card)
        layout.addWidget(card)
        layout.addStretch()
        return scroll

    def _reviews_teams(self):
        league = _league(self.game)
        clubs = [t for t in (safe_call(lambda: list(league.teams), [], context="history/reviews_teams") or [])
                 if getattr(t, "league_name", "") == "National Hockey League"]
        names = sorted({safe_call(lambda: t.team_name, "?", context="history/reviews_team_name") for t in clubs})
        user = safe_call(lambda: getattr(_gm(self.game), "user_team", None), context="history/reviews_user_team")
        user_name = safe_call(lambda: getattr(user, "team_name", ""), "", context="history/reviews_user_name")
        return clubs, names, user_name

    def _load_reviews(self, init=True):
        clubs, names, user_name = self._reviews_teams()
        tcombo, ycombo = self._reviews_team, self._reviews_year
        if init:
            tcombo.blockSignals(True)
            tcombo.clear()
            for n in names:
                tcombo.addItem(n, n)
            default = (user_name if user_name in names
                       else (names[0] if names else ""))
            if default:
                tcombo.setCurrentIndex(tcombo.findText(default))
            tcombo.blockSignals(False)
        team = tcombo.currentData() or ""
        club = next((t for t in clubs
                     if safe_call(lambda: t.team_name, "", context="history/reviews_match_team") == team), None)
        archive = dict(getattr(club, "season_reviews", None) or {}) \
            if club is not None else {}
        years = sorted(archive.keys(), reverse=True)
        labels = [f"{archive[y].get('label', y)} ({y})" for y in years]
        chosen = ycombo.currentData()
        ycombo.blockSignals(True)
        ycombo.clear()
        for lab, y in zip(labels, years):
            ycombo.addItem(lab, y)
        if chosen in years:
            ycombo.setCurrentIndex(years.index(chosen))
        ycombo.blockSignals(False)
        year = ycombo.currentData()
        lines = []
        if year is not None:
            lines = list(archive.get(year, {}).get("lines", []) or [])
        self._review_card.setText(
            "\n".join(str(l) for l in lines))
        if not lines:
            self._review_card.setText(
                "No review on file for this club yet. One is written when "
                "a season ends: how it went, who carried it, what to fix.")

    def _on_tab_changed(self, idx):
        name = TABS[idx]
        if name not in self._loaded:
            self._loaded[name] = True
            self._load_tab(name)

    def _load_tab(self, name):
        loaders = {
            "seasons": self._load_seasons,
            "leaders": self._load_leaders,
            "hof": self._load_hof,
            "advanced": self._load_advanced,
            "reviews": lambda: self._load_reviews(init=True),
            "records": self._load_records,
        }
        try:
            loaders[name]()
        except Exception as e:
            print(f"[history] {name} tab failed: {e}")

    def refresh(self):
        seasons = self._seasons()
        hall = getattr(_hist(self.game), "hall_of_fame", None) or []
        latest = max(seasons, key=lambda s: int(s.get("year", 0) or 0),
                     default={})
        self._say.setText(
            f"{len(seasons)} season{'s' * (len(seasons) != 1)} in the "
            f"books. Latest champion: {latest.get('champion') or 'nobody'}. "
            f"{len(hall)} in the Hall of Fame." if seasons else
            "Your first season is being written. Until it ends, these are "
            "the marks to beat.")
        # Reviews have nothing to read before a season has ended.
        self._tabs.setTabVisible(TABS.index("reviews"), any(
            getattr(t, "season_reviews", None) for t in self._clubs()))
        # The tab in front now; the others when they are next opened.
        self._loaded.clear()
        self._on_tab_changed(max(0, self._tabs.currentIndex()))
