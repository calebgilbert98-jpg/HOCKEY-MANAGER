"""League History: champions, awards, career leaders, Hall of Fame,
advanced stats, season reviews, franchise records (read-only).

Port of web_ui/screens/history.py (which itself ported main.py
LeagueHistoryView ~30206-30653). All data comes from the engine's
LeagueHistory object and helpers -- no HTTP, no serialization.
"""
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QTabWidget,
    QTableWidget, QTableWidgetItem, QScrollArea, QFrame, QPushButton,
    QAbstractItemView, QHeaderView,
)
from PySide6.QtCore import Qt

from .base import (BaseScreen, clear_layout, soul_hero, SortItem,
                   team_accent)
from native_ui.safe import safe_call
from native_ui.theme import style_text


_HISTORY_CATS = ["points", "goals", "assists", "wins", "shutouts", "save_pct"]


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
    out = []
    league = _league(game)
    for t in (safe_call(lambda: list(league.teams), [], context="history/players_teams") or []):
        out.extend(safe_call(lambda: list(t.roster), [], context="history/players_roster") or [])
    return out


class HistoryScreen(BaseScreen):
    """Seven-tab read-only league history viewer."""

    title = "History"

    def _build_body(self):
        self._loaded = {}
        self._tabs = QTabWidget()
        self._tabs.currentChanged.connect(self._on_tab_changed)

        self._champions_page = self._make_champions_page()
        self._awards_page = self._make_awards_page()
        self._leaders_page = self._make_leaders_page()
        self._hof_page = self._make_hof_page()
        self._advanced_page = self._make_advanced_page()
        self._reviews_page = self._make_reviews_page()
        self._records_page = self._make_records_page()

        self._tabs.addTab(self._champions_page, "Champions")
        self._tabs.addTab(self._awards_page, "Awards")
        self._tabs.addTab(self._leaders_page, "Leaders")
        self._tabs.addTab(self._hof_page, "Hall of Fame")
        self._tabs.addTab(self._advanced_page, "Advanced")
        self._tabs.addTab(self._reviews_page, "Reviews")
        self._tabs.addTab(self._records_page, "Records")

        self._hero = QVBoxLayout()
        self._hero.setContentsMargins(0, 0, 0, 0)
        self._layout.addLayout(self._hero)
        self._layout.addWidget(self._tabs, 1)

    # ------------------------------------------------------------------
    # tab scaffolding
    # ------------------------------------------------------------------
    def _scroll_host(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setAlignment(Qt.AlignTop)
        layout.setSpacing(10)
        scroll.setWidget(inner)
        return scroll, inner, layout

    def _empty_label(self, text):
        from .base import (empty_state_panels, last_season_line,
                           user_team)
        team = user_team(self.game)
        roster = list(getattr(team, "roster", None) or []) if team else []
        ls_rows = []
        for p in roster:
            ls = last_season_line(p)
            pos = str(getattr(getattr(p, "primary_position", None),
                              "value", "") or "")
            if ls and pos != "G":
                ls_rows.append((ls["pts"], p, ls, pos))
        ls_rows.sort(key=lambda x: -x[0])
        prod = [(p, f"{pos} · {ls['gp']} GP · {ls['g']}G {ls['a']}A"
                     f" · {pts} PTS")
                for pts, p, ls, pos in ls_rows[:6]] or \
            [("No prior season on file", "history starts now")]
        div = getattr(team, "division", "") or ""
        league = _league(self.game)
        rivals = [t for t in (getattr(league, "teams", None) or [])
                  if div and getattr(t, "division", "") == div
                  and t is not team]
        panels = [("Last season's leaders (LS)", prod),
                  (f"{div} Division" if div else "Division",
                   [(getattr(r, "team_name", "?"), "0-0-0" if not any(
                       getattr(t, "wins", 0) or getattr(t, "losses", 0)
                       for t in (getattr(league, "teams", None) or []))
                     else "", r) for r in rivals[:7]]
                   or [("No division on file", "")])]
        return empty_state_panels(self.game, text, panels=panels)

    # --- champions ------------------------------------------------------
    def _make_champions_page(self):
        scroll, _inner, layout = self._scroll_host()
        self._champions_layout = layout
        return scroll

    def _load_champions(self):
        hist = _hist(self.game)
        seasons = (hist.champions_list() if hist is not None else []) or []
        layout = self._champions_layout
        self._clear_layout(layout)
        if not seasons:
            layout.addWidget(self._empty_label(
                "No history yet\n\n"
                "This is a fresh league. Past champions and franchise "
                "records will appear here once the first season is in the books."))
            return
        for s in seasons:
            try:
                card = QFrame()
                card.setObjectName("tile")
                cl = QVBoxLayout(card)
                year = QLabel(str(s.get("year", "")))
                style_text(year, "gold", 16, 700)
                champ = QLabel("\U0001F3C6 " + str(s.get("champion", "") or ""))
                style_text(champ, "text", 18, 700)
                cl.addWidget(year)
                cl.addWidget(champ)
                detail = []
                if s.get("runner_up"):
                    d = "def. " + str(s["runner_up"])
                    if s.get("series_score"):
                        d += " " + str(s["series_score"])
                    detail.append(d)
                if s.get("conn_smythe"):
                    detail.append("Conn Smythe: " + str(s["conn_smythe"]))
                if s.get("presidents_trophy"):
                    detail.append(
                        "Presidents' Trophy: " + str(s["presidents_trophy"]))
                for d in detail:
                    dl = QLabel(d)
                    style_text(dl, "muted", 13)
                    cl.addWidget(dl)
                layout.addWidget(card)
            except Exception:
                continue

    # --- awards ---------------------------------------------------------
    def _make_awards_page(self):
        scroll, _inner, layout = self._scroll_host()
        ctl = QHBoxLayout()
        ctl_lbl = QLabel("Season")
        style_text(ctl_lbl, "muted", 13)
        ctl.addWidget(ctl_lbl)
        self._awards_year = QComboBox()
        self._awards_year.currentIndexChanged.connect(
            lambda _i: self._load_awards())
        ctl.addWidget(self._awards_year)
        ctl.addStretch()
        layout.addLayout(ctl)
        self._awards_layout = layout
        self._awards_year.setProperty("_init", False)
        return scroll

    def _load_awards(self):
        hist = _hist(self.game)
        combo = self._awards_year
        years = []
        if hist is not None:
            seasons = safe_call(lambda: list(getattr(hist, "seasons", None) or []),
                            [],
                                context="history/awards_seasons") or []
            years = sorted({s.get("year") for s in seasons
                            if isinstance(s, dict) and s.get("year")},
                           reverse=True)
        if not self._awards_year.property("_init"):
            combo.blockSignals(True)
            combo.clear()
            for y in years:
                combo.addItem(str(y), y)
            self._awards_year.setProperty("_init", True)
            combo.blockSignals(False)
            if not years:
                self._clear_from(self._awards_layout, 1)
                self._awards_layout.addWidget(self._empty_label(
                    "No awards recorded yet."))
                return
        self._clear_from(self._awards_layout, 1)
        if hist is None or not years:
            self._awards_layout.addWidget(self._empty_label(
                "No awards recorded yet."))
            return
        year = combo.currentData() if combo.count() else years[0]
        season = safe_call(lambda: hist.get_season(year), {}, context="history/awards_season") or {}
        awards = dict(season.get("awards", {}) or {})
        if season.get("conn_smythe"):
            awards = dict(awards)
            awards["Conn Smythe"] = season["conn_smythe"]
        if season.get("champion"):
            awards = dict(awards)
            awards.setdefault("Stanley Cup", season["champion"])
        if not awards:
            self._awards_layout.addWidget(self._empty_label(
                "No awards recorded for this season."))
            return
        for name, winner in awards.items():
            row = QFrame()
            row.setObjectName("tile")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(14, 10, 14, 10)
            nl = QLabel(str(name))
            style_text(nl, None, 14, 700)
            wl = QLabel(str(winner))
            style_text(wl, "gold", 14)
            wl.setAlignment(Qt.AlignRight)
            rl.addWidget(nl, 1)
            rl.addWidget(wl, 1)
            self._awards_layout.addWidget(row)
        if season.get("runner_up"):
            note = QLabel("Final: " + str(season.get("series_score") or ""))
            style_text(note, "muted", 13)
            self._awards_layout.addWidget(note)

    # --- career leaders -------------------------------------------------
    def _make_leaders_page(self):
        scroll, _inner, layout = self._scroll_host()
        ctl = QHBoxLayout()
        ctl_lbl = QLabel("Category")
        style_text(ctl_lbl, "muted", 13)
        ctl.addWidget(ctl_lbl)
        self._leaders_cats = QComboBox()
        for c in _HISTORY_CATS:
            self._leaders_cats.addItem(
                "SV%" if c == "save_pct" else c.upper(), c)
        self._leaders_cats.currentIndexChanged.connect(
            lambda _i: self._load_leaders())
        ctl.addWidget(self._leaders_cats)
        ctl.addStretch()
        layout.addLayout(ctl)
        self._leaders_table = QTableWidget()
        self._leaders_table.setColumnCount(5)
        self._leaders_table.setHorizontalHeaderLabels(
            ["#", "Player", "Team", "GP", "Value"])
        self._leaders_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._leaders_table.setSelectionBehavior(
            QAbstractItemView.SelectRows)
        self._leaders_table.setSortingEnabled(True)
        self._leaders_table.verticalHeader().setVisible(False)
        hdr = self._leaders_table.horizontalHeader()
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        self._leaders_table.setAlternatingRowColors(True)
        from .base import people_table_style
        people_table_style(self._leaders_table)
        self._leaders_layout = layout
        self._leaders_note = QLabel("")
        style_text(self._leaders_note, "muted", 13)
        self._leaders_note.setWordWrap(True)
        layout.addWidget(self._leaders_note)
        layout.addWidget(self._leaders_table)
        return scroll

    def _load_leaders(self):
        cat = self._leaders_cats.currentData() or "points"
        table = self._leaders_table
        table.setRowCount(0)
        leaders = []
        try:
            from league_history import LeagueHistory
            players = _league_players(self.game)
            leaders = LeagueHistory.career_leaders(
                players, cat, limit=25) or []
        except Exception:
            leaders = []
        # Zero-value rows are not leaders -- a fresh league's book is
        # empty, not a wall of 0s.
        leaders = [ld for ld in leaders
                   if float(ld.get("value", 0) or 0) > 0]
        self._leaders_note.setText(
            "" if leaders else
            "No career totals on file yet — the book opens with "
            "the first games. Last season's leaders are on the "
            "Champions tab panels.")
        table.setRowCount(len(leaders))
        for i, ld in enumerate(leaders, 0):
            try:
                v = ld["value"]
                vstr = (f"{v:.3f}" if cat == "save_pct"
                        else str(int(v)))
                row = [
                    str(i + 1),
                    str(ld.get("name", "?")),
                    str(ld.get("team") or ""),
                    str(int(ld.get("games", 0) or 0)),
                    vstr,
                ]
                for col, txt in enumerate(row):
                    item = SortItem(txt)
                    if col in (0, 3):
                        try:
                            item._sort_key = int(txt); item.setData(Qt.UserRole, item._sort_key)
                        except Exception:
                            pass
                    table.setItem(i, col, item)
            except Exception:
                continue
        table.setHorizontalHeaderItem(
            4, QTableWidgetItem("SV%" if cat == "save_pct" else cat.upper()))

    # --- Hall of Fame ---------------------------------------------------
    def _make_hof_page(self):
        scroll, _inner, layout = self._scroll_host()
        self._hof_bar = QLabel("")
        style_text(self._hof_bar, "muted", 13)
        self._hof_bar.setWordWrap(True)
        layout.addWidget(self._hof_bar)
        self._hof_layout = layout
        return scroll

    def _load_hof(self):
        hist = _hist(self.game)
        inds = safe_call(lambda: list(getattr(hist, "hall_of_fame", None)
                                  or []), [],
                         context="history/hof_inductees") or []
        inds = sorted(inds,
                      key=lambda x: x.get("year_inducted", 0), reverse=True)
        self._hof_bar.setText(
            "1000+ points / 500+ goals (skaters) \u2022 300+ wins "
            "(goalies) \u2022 icon-level reputation")
        self._clear_from(self._hof_layout, 1)
        if not inds:
            self._hof_layout.addWidget(self._empty_label(
                "No Hall of Famers yet.\n"
                "Players are inducted at retirement when they clear the bar."))
            return
        for ind in inds:
            try:
                pos = str(ind.get("position", "") or "")
                if "GOALIE" in pos.upper():
                    line = (f"{ind.get('games', 0)} GP, "
                            f"{ind.get('wins', 0)} W, "
                            f"{ind.get('shutouts', 0)} SO")
                else:
                    line = (f"{ind.get('games', 0)} GP, "
                            f"{ind.get('goals', 0)} G, "
                            f"{ind.get('assists', 0)} A, "
                            f"{ind.get('points', 0)} Pts")
                card = QFrame()
                card.setObjectName("tile")
                cl = QVBoxLayout(card)
                name = QLabel(f"{ind.get('name', '?')} ({pos})")
                style_text(name, "gold", 15, 700)
                year = QLabel(f"Inducted {ind.get('year_inducted', '?')}")
                style_text(year, "muted", 13)
                stat = QLabel(line)
                style_text(stat, "text_soft", 13)
                cl.addWidget(name)
                cl.addWidget(year)
                cl.addWidget(stat)
                if ind.get("cups"):
                    cups = QLabel(
                        f"\U0001F3C6 {ind.get('cups')}\u00d7 Stanley Cup")
                    style_text(cups, "text", 13)
                    cl.addWidget(cups)
                if ind.get("awards"):
                    aw = QLabel(" · ".join(
                        str(a) for a in ind["awards"]))
                    aw.setWordWrap(True)
                    style_text(aw, "muted", 12)
                    cl.addWidget(aw)
                self._hof_layout.addWidget(card)
            except Exception:
                continue

    # --- advanced stats -------------------------------------------------
    def _make_advanced_page(self):
        scroll, _inner, layout = self._scroll_host()
        hdr = QLabel("Team Advanced Metrics — 5v5 process")
        hdr.setObjectName("section-header")
        layout.addWidget(hdr)
        self._adv_note = QLabel("")
        style_text(self._adv_note, "muted", 13)
        layout.addWidget(self._adv_note)
        self._adv_table = QTableWidget()
        self._adv_table.setColumnCount(9)
        self._adv_table.setHorizontalHeaderLabels(
            ["Team", "CF%", "FF%", "xGF%", "GF%", "PDO", "PP%", "PK%", "SRS"])
        self._adv_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._adv_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._adv_table.setSortingEnabled(True)
        self._adv_table.verticalHeader().setVisible(False)
        self._adv_table.setAlternatingRowColors(True)
        self._adv_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.Stretch)
        layout.addWidget(self._adv_table)
        lh = QLabel("League Leaders — Advanced")
        lh.setObjectName("section-header")
        layout.addWidget(lh)
        self._adv_leaders_layout = QVBoxLayout()
        layout.addLayout(self._adv_leaders_layout)
        gh = QLabel("Glossary")
        gh.setObjectName("section-header")
        layout.addWidget(gh)
        self._adv_gloss_layout = QVBoxLayout()
        layout.addLayout(self._adv_gloss_layout)
        return scroll

    def _load_advanced(self):
        try:
            from advanced_metrics import (team_advanced,
                                          league_leaders_advanced, GLOSSARY)
        except Exception:
            self._adv_note.setText("Advanced metrics module unavailable.")
            return
        league = _league(self.game)
        teams = safe_call(lambda: list(league.teams), [], context="history/advanced_teams") or []
        league_gp = sum(int(getattr(t, "games_played", 0) or 0)
                        or (int(getattr(t, "wins", 0) or 0)
                            + int(getattr(t, "losses", 0) or 0)
                            + int(getattr(t, "ot_losses", 0) or 0))
                        for t in teams)
        if not league_gp:
            # Modeled-from-attributes numbers before a puck drops are
            # fog leakage dressed as stats. Honest empty + glossary.
            self._adv_table.setRowCount(0)
            self._adv_note.setText(
                "No games played yet — advanced metrics need real "
                "5v5 minutes. Nothing is modeled from hidden "
                "attributes to fill this table.")
            self._clear_layout(self._adv_leaders_layout)
            self._adv_leaders_layout.addWidget(self._empty_label(
                "Advanced leaders appear once the season is under way."))
            self._clear_layout(self._adv_gloss_layout)
            try:
                gloss = dict(GLOSSARY or {})
            except Exception:
                gloss = {}
            for k, v in gloss.items():
                row = QFrame(); row.setObjectName("tile")
                rl = QVBoxLayout(row)
                term = QLabel(str(k)); style_text(term, "gold", 13, 700)
                defin = QLabel(str(v)); defin.setWordWrap(True)
                style_text(defin, "muted", 13)
                rl.addWidget(term); rl.addWidget(defin)
                self._adv_gloss_layout.addWidget(row)
            return
        rows = []
        for t in teams:
            try:
                m = team_advanced(t)
                rows.append((
                    safe_call(lambda: t.team_name, "?", context="history/advanced_team_name"),
                    round(float(getattr(m, "cf_pct", 0) or 0), 1),
                    round(float(getattr(m, "ff_pct", 0) or 0), 1),
                    round(float(getattr(m, "xgf_pct", 0) or 0), 1),
                    round(float(getattr(m, "gf_pct", 0) or 0), 1),
                    round(float(getattr(m, "pdo", 0) or 0), 3),
                    round(float(getattr(m, "pp_pct", 0) or 0), 1),
                    round(float(getattr(m, "pk_pct", 0) or 0), 1),
                    round(float(getattr(m, "srs", 0) or 0), 2),
                ))
            except Exception:
                continue
        self._adv_table.setSortingEnabled(False)
        self._adv_table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            for col, val in enumerate(r):
                item = SortItem(str(val))
                if col > 0:
                    try:
                        item._sort_key = float(val)
                        item.setData(Qt.UserRole, item._sort_key)
                    except Exception:
                        pass
                self._adv_table.setItem(i, col, item)
        self._adv_table.setSortingEnabled(True)
        self._adv_note.setText(
            "Modeled estimates from attributes and production "
            "— not tracking data.")
        # advanced leaders
        self._clear_layout(self._adv_leaders_layout)
        players = _league_players(self.game)
        cats = [("ixG", "ixg"), ("xGF%", "xgf_pct"), ("Corsi%", "cf_pct"),
                ("PDO", "pdo"), ("P/60", "p_per60"),
                ("Game Score", "game_score"), ("GSAx", "gsax")]
        for label, cat in cats:
            try:
                rows_l = []
                for r in league_leaders_advanced(players, cat, limit=5) or []:
                    v = r["value"]
                    vs = (f"{v:.3f}" if cat == "pdo"
                          else f"{v:.1f}" if isinstance(v, float)
                          else str(v))
                    rows_l.append((str(r.get("name", "?")), vs))
                card = QFrame()
                card.setObjectName("tile")
                cl = QVBoxLayout(card)
                h = QLabel(label)
                style_text(h, None, 14, 700)
                h.setToolTip(str(GLOSSARY.get(label, "")))
                cl.addWidget(h)
                for j, (nm, vs) in enumerate(rows_l):
                    rl = QLabel(f"{j + 1}. {nm} ({vs})")
                    style_text(rl, "text_soft", 13)
                    cl.addWidget(rl)
                if not rows_l:
                    cl.addWidget(self._empty_label("—"))
                self._adv_leaders_layout.addWidget(card)
            except Exception:
                continue
        # glossary
        self._clear_layout(self._adv_gloss_layout)
        try:
            gloss = dict(GLOSSARY or {})
        except Exception:
            gloss = {}
        for k, v in gloss.items():
            row = QFrame()
            row.setObjectName("tile")
            rl = QVBoxLayout(row)
            term = QLabel(str(k))
            style_text(term, "gold", 13, 700)
            defin = QLabel(str(v))
            defin.setWordWrap(True)
            style_text(defin, "muted", 13)
            rl.addWidget(term)
            rl.addWidget(defin)
            self._adv_gloss_layout.addWidget(row)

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
        self._recaps_btn = QPushButton("📋 Draft Recaps")
        self._recaps_btn.setObjectName("primary-btn")
        self._recaps_btn.clicked.connect(
            lambda: self.navigate_to("draft_recap"))
        ctl.addWidget(self._recaps_btn)
        layout.addLayout(ctl)
        self._review_card = QLabel("")
        self._review_card.setWordWrap(True)
        style_text(self._review_card, "text_soft", 14)
        layout.addWidget(self._review_card)
        self._reviews_page_inner = layout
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
        ycombo.blockSignals(True)
        ycombo.clear()
        for lab, y in zip(labels, years):
            ycombo.addItem(lab, y)
        ycombo.blockSignals(False)
        year = ycombo.currentData()
        lines = []
        if year is not None:
            lines = list(archive.get(year, {}).get("lines", []) or [])
        self._review_card.setText(
            "\n".join(str(l) for l in lines) or
            "No season reviews archived for this club yet. "
            "They appear here at the end of each season.")
        host = getattr(self, "_reviews_empty_host", None)
        if host is None:
            host = QVBoxLayout()
            self._reviews_empty_host = host
            self._reviews_page_inner.addLayout(host)
        clear_layout(host)
        if not lines:
            host.addWidget(self._empty_label(
                "While the first review is being written:"))

    # --- franchise records ----------------------------------------------
    def _make_records_page(self):
        scroll, _inner, layout = self._scroll_host()
        self._records_layout = layout
        return scroll

    def _load_records(self):
        hist = _hist(self.game)
        fr = safe_call(lambda: getattr(hist, "franchise_records", None), context="history/records_store")
        layout = self._records_layout
        self._clear_layout(layout)
        cards = [
            ("Skater — Career", "career_records"),
            ("Skater — Season", "season_records"),
            ("Goalie — Career", "goalie_career_records"),
            ("Goalie — Season", "goalie_season_records"),
            ("Team — Season", "team_season_records"),
            ("Streaks", "streaks"),
        ]
        any_data = False
        for label, attr in cards:
            try:
                store = safe_call(lambda: getattr(fr, attr, None), None, context="history/records_attr") \
                    if fr is not None else None
                d = dict(store or {})
                franchises = len(d)
                records = sum(len(v or {}) for v in d.values())
                any_data = any_data or franchises > 0
                card = QFrame()
                card.setObjectName("tile")
                cl = QVBoxLayout(card)
                l = QLabel(label)
                style_text(l, None, 14, 700)
                cl.addWidget(l)
                if records:
                    shown = 0
                    for franchise, recs in list(d.items())[:3]:
                        if not isinstance(recs, dict):
                            continue
                        for cat, rec in list(recs.items())[:3]:
                            if shown >= 6:
                                break
                            holder = (rec.get("holder")
                                      or rec.get("player")
                                      or rec.get("name") or "") \
                                if isinstance(rec, dict) else ""
                            val = (rec.get("value")
                                   if isinstance(rec, dict) else rec)
                            rl = QLabel(
                                f"{franchise} · {cat}: "
                                + (f"{holder} " if holder else "")
                                + f"{val}")
                            style_text(rl, "text_soft", 13)
                            rl.setWordWrap(True)
                            cl.addWidget(rl)
                            shown += 1
                    f = QLabel(f"{records} records · "
                               f"{franchises} franchises")
                    style_text(f, "muted", 13)
                    cl.addWidget(f)
                else:
                    n = QLabel("—")
                    style_text(n, "gold", 28, 700)
                    f = QLabel("no records set yet")
                    style_text(f, "muted", 13)
                    cl.addWidget(n)
                    cl.addWidget(f)
                layout.addWidget(card)
            except Exception:
                continue
        if not any_data:
            layout.addWidget(self._empty_label(
                "No franchise records yet."))

    # ------------------------------------------------------------------
    # tab plumbing
    # ------------------------------------------------------------------
    def _on_tab_changed(self, idx):
        name = ["champions", "awards", "leaders", "hof", "advanced",
                "reviews", "records"][idx]
        if name not in self._loaded:
            self._loaded[name] = True
            self._load_tab(name)

    def _load_tab(self, name):
        loaders = {
            "champions": self._load_champions,
            "awards": self._load_awards,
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

    @staticmethod
    def _clear_layout(layout):
        clear_layout(layout)

    def _clear_from(self, layout, start):
        # keep the first `start` items (controls row), clear the rest
        items = []
        while layout.count():
            items.append(layout.takeAt(0))
        kept = items[:start]
        for i in items[start:]:
            w = i.widget()
            if w is not None:
                w.hide()  # film-review: visible orphan becomes white top-level window
                w.setParent(None)
                w.deleteLater()
            sub = i.layout()
            if sub is not None:
                HistoryScreen._clear_layout(sub)
        for i in kept:
            layout.addItem(i)

    def refresh(self):
        clear_layout(self._hero)
        hist = _hist(self.game)
        seasons = []
        try:
            seasons = (hist.champions_list()
                       if hist is not None else []) or []
        except Exception:
            seasons = []
        hof = list(getattr(hist, "hall_of_fame", None) or []) \
            if hist else []
        latest = seasons[-1] if seasons else {}
        self._hero.addWidget(soul_hero(
            "League History",
            "Champions, awards, career leaders and the Hall of Fame "
            "— read-only, from the career's own record. A fresh "
            "league starts writing history in season one.",
            [("Champions on file", len(seasons)),
             ("Latest champion", latest.get("champion") or "—"),
             ("Hall of Fame", len(hof)),
             ("Tabs", "Champions · Awards · Leaders · HoF")],
            team_accent(self.game)))
        # invalidate loaded state for the current tab so nav-returns refresh
        idx = self._tabs.currentIndex()
        name = ["champions", "awards", "leaders", "hof", "advanced",
                "reviews", "records"][idx]
        self._loaded.pop(name, None)
        self._loaded[name] = True
        self._load_tab(name)
