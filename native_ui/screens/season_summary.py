"""Season Summary + Awards Ceremony hub (read-only).

Port of web_ui/screens/season_end.py (which ported main.py
_show_season_summary ~19203 and awards_ceremony.py ~255).

Four tabs: Awards, Leaders, Team, Ceremony. The ceremony is a
client-side staged reveal over the engine's real ceremony script
(finalists, winners, voting stories) -- reveal pacing, per-award
stepping with a hidden winner, progress dots, and a "That's a wrap"
finale.
"""
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTabWidget, QGridLayout,
    QTableWidgetItem, QScrollArea, QFrame, QPushButton, QHeaderView,
)
import logging
from PySide6.QtCore import Qt
from native_ui.skin import QColor

from .base import (
    BaseScreen, avatar_icon, clear_layout, head_like_column, make_table,
)
from .systems_common import fit_rows
from native_ui.safe import safe_call
from native_ui.theme import TOKENS, style_text
from native_ui.widgets.season_strip import SeasonStrip, StarCard, games_of

_log = logging.getLogger(__name__)


def _gm(game):
    return safe_call(lambda: getattr(game, "game_manager", None), context="season_summary/resolve_gm") or game


def _league(game):
    return safe_call(lambda: _gm(game).league, context="season_summary/resolve_league")


def _season_label(league):
    y = safe_call(lambda: int(getattr(league, "season_year", 0) or 0), 0, context="season_summary/season_label_year")
    return f"{y}-{y + 1}" if y else ""


def _season_over(league, team=None):
    """True when the regular season is complete in the team's league."""
    from managed_leagues import fixture_code
    code = fixture_code(team)
    try:
        sched = safe_call(lambda: list(getattr(league, "schedule", None)
                                   or []), [],
                          context="season_summary/season_over_schedule") or []
        if sched:
            # Scores are the truth; a "played" flag is not stamped on
            # every schedule shape.
            pending = [g for g in sched if isinstance(g, dict)
                       and not g.get("preseason")
                       and not g.get("playoff")
                       and g.get("league", "NHL") == code
                       and g.get("home_score") is None]
            played = [g for g in sched if isinstance(g, dict)
                      and g.get("league", "NHL") == code
                      and g.get("home_score") is not None]
            if played or pending:
                return bool(played) and not pending
        bracket = safe_call(lambda: getattr(league, "playoff_bracket", None), context="season_summary/season_over_bracket")
        champ = safe_call(lambda: getattr(bracket, "stanley_cup_champion", None), context="season_summary/season_over_champion")
        return champ is not None
    except Exception:
        return False


def _players(league):
    out = []
    for t in (safe_call(lambda: list(league.teams), [], context="season_summary/players_teams") or []):
        out.extend(safe_call(lambda: list(t.roster), [], context="season_summary/players_roster") or [])
    return out


def _roster_map(league):
    try:
        import awards_race as ar
        return ar.roster_team_map(
            safe_call(lambda: list(league.teams), [], context="season_summary/roster_map_teams") or [])
    except Exception:
        return {}


def _calc_season_awards_impl(game, league):
    """Web mirror of main.py _calculate_season_awards: the same
    awards_race rankings decide the trophies (no display-vs-reality
    split)."""
    import awards_race as ar
    players = _players(league)
    # The engine's own award book, which is what goes in the trophy cases.
    official = getattr(_gm(game), "_calculate_season_awards", None)
    if callable(official):
        return official(players)
    teams = safe_call(lambda: list(league.teams), [], context="season_summary/awards_teams") or []
    team_pct = {}
    for t in teams:
        gp = getattr(t, "games_played", 0) or 0
        pts = getattr(t, "points", 0) or 0
        team_pct[getattr(t, "team_name", "")] = (pts / (2 * gp)) if gp else 0.5
    roster_map = _roster_map(league)

    def _info(entry):
        if not entry:
            return None
        p = entry.get("player")
        if p is None:
            return {"name": entry.get("team") or entry.get("coach") or "?",
                    "team": entry.get("team", "?"), "stats": "", "id": ""}
        name = getattr(p, "full_name", getattr(p, "name", "?"))
        try:
            pid = int(getattr(p, "id", -1) or -1)
        except Exception:
            pid = -1
        team = (roster_map.get(pid) or getattr(p, "team_name", "Unknown")
                or "Unknown")
        g = int(getattr(p, "goals", 0) or 0)
        a = int(getattr(p, "assists", 0) or 0)
        gp = int(getattr(p, "games_played", 0) or 0)
        return {"name": name, "team": team,
                "stats": f"{g}G {a}A, {g + a} pts in {gp} GP",
                "id": str(getattr(p, "id", ""))}

    def _top(race_fn):
        try:
            r = race_fn()
            return _info(r[0]) if r else None
        except Exception:
            return None

    d = safe_call(lambda: getattr(_gm(game), "current_date", None), context="season_summary/awards_current_date")

    awards = {}
    awards["Hart Trophy (MVP)"] = _top(
        lambda: ar.hart_race(players, team_pct, roster_map=roster_map))
    awards["Ted Lindsay Award (Most Outstanding Player)"] = _top(
        lambda: ar.lindsay_race(players, team_pct, roster_map=roster_map))
    awards["Art Ross Trophy (Scoring Leader)"] = _top(
        lambda: ar.art_ross_race(players))
    awards['Maurice "Rocket" Richard Trophy'] = _top(
        lambda: ar.rocket_race(players))
    goalies = [p for p in players
               if "GOALIE" in str(getattr(
                   getattr(p, "primary_position", None), "name", "")).upper()]
    awards["Vezina Trophy (Best Goalie)"] = _top(
        lambda: ar.vezina_race(goalies))
    awards["Norris Trophy (Best Defenseman)"] = _top(
        lambda: ar.norris_race(players))
    awards["Selke Trophy (Defensive Forward)"] = _top(
        lambda: ar.selke_race(players))
    awards["Lady Byng Trophy (Sportsmanship)"] = _top(
        lambda: ar.byng_race(players))
    syr = ar.calder_season_year(d) if d is not None else None
    awards["Calder Trophy (Rookie of the Year)"] = _top(
        lambda: ar.calder_race(players, season_year=syr))
    awards["Jennings Trophy (Fewest GA)"] = _top(
        lambda: ar.jennings_race(teams))
    awards["Jack Adams (Best Coach)"] = _top(
        lambda: ar.adams_race(teams))
    return awards


_SHORT = {"Points": "Pts", "Goals": "G", "Assists": "A"}


class SeasonSummaryScreen(BaseScreen):
    """Season awards, leaders, team review, and the staged awards ceremony."""

    title = "Season"

    def _build_body(self):
        self._subtitle = QLabel("")
        style_text(self._subtitle, "muted", 13)
        top = QHBoxLayout()
        top.addWidget(self._subtitle, 1)
        self._ceremony_btn = QPushButton("Watch the ceremony")
        self._ceremony_btn.setCursor(Qt.PointingHandCursor)
        self._ceremony_btn.clicked.connect(
            lambda: self.main_window.show_screen("awards_ceremony"))
        self._ceremony_btn.hide()
        top.addWidget(self._ceremony_btn)
        self._layout.addLayout(top)

        self._loaded = {}
        self._figures = None
        self._tabs = QTabWidget()
        self._tabs.currentChanged.connect(self._on_tab_changed)

        self._awards_page = self._make_awards_page()
        self._leaders_page = self._make_leaders_page()
        self._team_page = self._make_team_page()

        self._tabs.addTab(self._team_page, "Your season")
        self._tabs.addTab(self._awards_page, "Awards")
        self._tabs.addTab(self._leaders_page, "Leaders")

        self._layout.addWidget(self._tabs, 1)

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

    @staticmethod
    def _clear_layout(layout):
        clear_layout(layout)

    def _empty(self, text):
        from .award_races import before_the_season
        return before_the_season(self.game, text)

    # ------------------------------------------------------------------
    # summary data (loaded once per refresh)
    # ------------------------------------------------------------------
    def _summary(self):
        """This screen's figures, worked out once a refresh."""
        if self._figures is None:
            self._figures = self._work_out()
        return self._figures

    def _work_out(self):
        league = _league(self.game)
        if league is None:
            return None
        season = _season_label(league)
        from .base import user_team
        over = _season_over(league, user_team(self.game))
        awards = {}
        recorded = (getattr(league, "season_awards_history", None) or {}
                    ).get(str(getattr(league, "season_year", 0)))
        if recorded:
            # What the league handed out, not a second vote.
            awards = {k: dict(v, stats=v.get("stats", ""), id=v.get("id", ""))
                      for k, v in recorded.items()}
        elif over:
            try:
                awards = _calc_season_awards_impl(self.game, league) or {}
            except Exception:
                awards = {}
        from .award_races import league_clubs
        clubs = league_clubs(league, user_team(self.game))
        club_of = {id(p): t.team_name for t in clubs
                   for p in getattr(t, "roster", None) or []}
        players = [p for t in clubs for p in getattr(t, "roster", None) or []]

        def _stat(p, name):
            st = getattr(p, "stats", None)
            v = getattr(st, name, None) if st is not None else None
            if v is None:
                v = getattr(p, name, 0)
            return v or 0

        leaders = {}
        for key, stat in (("Points", None), ("Goals", "goals"),
                          ("Assists", "assists")):
            def val(p, stat=stat):
                if stat:
                    return int(_stat(p, stat))
                return int(_stat(p, "goals")) + int(_stat(p, "assists"))
            scored = [p for p in players if val(p) > 0]
            top = sorted(scored, key=val, reverse=True)[:10]
            leaders[key] = [
                (getattr(p, "full_name", "?"),
                 club_of.get(id(p), ""), str(val(p)), p) for p in top]
        try:
            most = max((int(_stat(p, "games_played"))
                        for p in players), default=0)
            enough = max(1, most // 4)
            goalies = [p for p in players
                       if "GOALIE" in str(getattr(
                           getattr(p, "primary_position", None),
                           "name", "")).upper()
                       and int(_stat(p, "games_played")) >= enough
                       and float(_stat(p, "save_percentage")) > 0]
            topg = sorted(goalies,
                          key=lambda p: float(
                              _stat(p, "save_percentage")),
                          reverse=True)[:10]
            leaders["Save %"] = [
                (getattr(p, "full_name", "?"), club_of.get(id(p), ""),
                 f"{float(_stat(p, 'save_percentage')):.3f}".lstrip("0"), p)
                for p in topg]
        except Exception:
            pass
        leaders = {k: v for k, v in leaders.items() if v}

        team_info = None
        try:
            ut = (safe_call(lambda: _gm(self.game).user_team, context="season_summary/summary_user_team")
                  or safe_call(lambda: getattr(self.game, "user_team", None), context="season_summary/summary_user_team"))
            if ut is not None:
                w = int(getattr(ut, "wins", 0) or 0)
                l = int(getattr(ut, "losses", 0) or 0)
                otl = int(getattr(ut, "ot_losses", 0)
                          or getattr(ut, "otl", 0) or 0)
                pts = int(getattr(ut, "points", 0) or 0)
                table = safe_call(lambda: dict(league.standings), {}, context="season_summary/summary_standings") or {}
                from engine_contract import standings_sort_key
                ordered = sorted(
                    table.items(), reverse=True,
                    key=lambda kv: standings_sort_key(kv[1]))
                own = {t.team_name for t in clubs}
                names = [k for k, _ in ordered if k in own]
                pos = (names.index(ut.team_name) + 1
                       if ut.team_name in names else None)
                roster = safe_call(lambda: list(ut.roster), [],
                                   context="season_summary/roster") or []
                skaters = [p for p in roster
                           if "GOALIE" not in str(getattr(
                               getattr(p, "primary_position", None),
                               "name", "")).upper()]
                tscorers = sorted(
                    [p for p in skaters
                     if int(_stat(p, "goals")) + int(_stat(p, "assists")) > 0],
                    key=lambda p: int(_stat(p, "goals"))
                    + int(_stat(p, "assists")), reverse=True)[:5]
                scorer_rows = [
                    (getattr(p, "full_name", "?"),
                     f"{int(_stat(p, 'goals'))}G "
                     f"{int(_stat(p, 'assists'))}A = "
                     f"{int(_stat(p, 'goals')) + int(_stat(p, 'assists'))} pts")
                    for p in tscorers]
                scorers_label = "Top scorers"
                if not scorer_rows:
                    from .base import last_season_line
                    ls_rows = []
                    for p in skaters:
                        ls = last_season_line(p)
                        if ls:
                            ls_rows.append((ls["pts"], p, ls))
                    ls_rows.sort(key=lambda x: -x[0])
                    scorer_rows = [
                        (getattr(p, "full_name", "?"),
                         f"LS {ls['g']}G {ls['a']}A = {pts_} pts")
                        for pts_, p, ls in ls_rows[:5]]
                    scorers_label = ("Last season's leaders (LS) — "
                                     "no points yet this season")
                team_info = {
                    "name": ut.team_name,
                    "record": f"{w}-{l}-{otl} ({pts} pts)",
                    # A preseason "position" off an all-zero table is
                    # alphabetical noise, not a standing.
                    "position": pos if (w + l + otl) else None,
                    "of_teams": len(names),
                    "top_scorers": scorer_rows,
                    "scorers_label": scorers_label,
                }
        except Exception:
            pass

        return {"season": season, "season_over": over, "awards": awards,
                "leaders": leaders, "team": team_info}

    # --- Awards tab -----------------------------------------------------
    def _make_awards_page(self):
        _scroll, _inner, layout = self._scroll_host()
        self._awards_layout = layout
        return _scroll

    def _load_awards(self):
        d = self._summary()
        self._clear_layout(self._awards_layout)
        aw = (d.get("awards") if d else {}) or {}
        if not aw:
            from .award_races import AwardRaces, standings_of_races
            from .base import user_team
            team = user_team(self.game)
            races = standings_of_races(
                _league(self.game), team,
                getattr(_gm(self.game), "current_date", None))
            if races:
                view = AwardRaces(self._open_player)
                view.show_races(races, getattr(team, "team_name", ""))
                self._awards_layout.addWidget(view)
            else:
                self._awards_layout.addWidget(self._empty(
                    "The races start with the first game."))
            return
        grid = QGridLayout()
        grid.setSpacing(10)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        self._awards_layout.addLayout(grid)
        for i, (name, w) in enumerate(aw.items()):
            card = QFrame()
            card.setObjectName("tile")
            cl = QVBoxLayout(card)
            nl = QLabel(str(name))
            style_text(nl, "gold", 14, 700)
            cl.addWidget(nl)
            if w:
                wl = QLabel(str(w.get("name", "")))
                style_text(wl, "text", 16, 700)
                cl.addWidget(wl)
                if w.get("team"):
                    tl = QLabel(str(w["team"]))
                    style_text(tl, "muted", 13)
                    cl.addWidget(tl)
                if w.get("stats"):
                    sl = QLabel(str(w["stats"]))
                    style_text(sl, "muted", 13)
                    cl.addWidget(sl)
            else:
                tl = QLabel("Not awarded")
                style_text(tl, "muted", 13)
                cl.addWidget(tl)
            cl.addStretch()
            grid.addWidget(card, i // 3, i % 3)

    # --- Leaders tab ----------------------------------------------------
    def _make_leaders_page(self):
        _scroll, _inner, layout = self._scroll_host()
        self._leaders_layout = layout
        return _scroll

    def _load_leaders(self):
        d = self._summary()
        self._clear_layout(self._leaders_layout)
        lg = (d.get("leaders") if d else {}) or {}
        if not lg:
            self._leaders_layout.addWidget(self._empty("No leaders yet."))
            return
        grid = QGridLayout()
        grid.setSpacing(10)
        for c in range(2):
            grid.setColumnStretch(c, 1)
        self._leaders_layout.addLayout(grid)
        from .base import team_icon
        for k, (key, rows) in enumerate(lg.items()):
            card = QFrame()
            card.setObjectName("tile")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(12, 8, 12, 10)
            h = QLabel(str(key))
            style_text(h, "text_strong", 15, 700)
            cl.addWidget(h)
            table = make_table(["", "Player", "Club", _SHORT.get(key, key)],
                               [34, 200, 190, 60], sortable=False)
            table._keep_stretch = True
            table.horizontalHeader().setSectionResizeMode(
                1, QHeaderView.Stretch)
            table.setRowCount(len(rows))
            for i, (name, team, value, player) in enumerate(rows):
                who = QTableWidgetItem(str(name))
                who.setIcon(avatar_icon(player))
                who.setData(Qt.UserRole + 1, player)
                club = QTableWidgetItem(str(team))
                icon = team_icon(team) if team else None
                if icon is not None:
                    club.setIcon(icon)
                rank, val = QTableWidgetItem(str(i + 1)), \
                    QTableWidgetItem(str(value))
                for item in (rank, val):
                    item.setTextAlignment(Qt.AlignCenter)
                val.setForeground(QColor(TOKENS["gold"]))
                for c, item in enumerate((rank, who, club, val)):
                    table.setItem(i, c, item)
            head_like_column(table)
            fit_rows(table)
            table.cellClicked.connect(
                lambda r, c, t=table: self._open_player(
                    t.item(r, 1).data(Qt.UserRole + 1)) if c == 1 else None)
            cl.addWidget(table)
            grid.addWidget(card, k // 2, k % 2)

    def _open_player(self, player):
        if player is not None and self.main_window:
            self.main_window.show_player(player)

    # --- Team tab -------------------------------------------------------
    def _make_team_page(self):
        _scroll, _inner, layout = self._scroll_host()
        self._team_layout = layout
        return _scroll

    def _load_team(self):
        d = self._summary()
        self._clear_layout(self._team_layout)
        t = d.get("team") if d else None
        if not t:
            self._team_layout.addWidget(self._empty("No team data."))
            return
        from .base import user_team
        team = user_team(self.game)
        tiles = QHBoxLayout()
        tiles.setSpacing(10)
        for label, value in self._team_tiles(team, t):
            card = QFrame()
            card.setObjectName("tile")
            cl = QVBoxLayout(card)
            cl.setSpacing(0)
            val, lab = QLabel(value), QLabel(label)
            style_text(val, "text_strong", 20, 800)
            style_text(lab, "muted", 12)
            cl.addWidget(val)
            cl.addWidget(lab)
            tiles.addWidget(card, 1)
        self._team_layout.addLayout(tiles)
        if not any(int(getattr(getattr(p, "stats", None), "games_played", 0)
                       or 0) for p in getattr(team, "roster", None) or []):
            sh = QLabel("Last season's leaders")
            style_text(sh, "text_strong", 15, 700)
            self._team_layout.addWidget(sh)
            for name, line in t.get("top_scorers", []):
                rl = QLabel(f"{name}  {line.replace('LS ', '')}")
                style_text(rl, "text_soft", 13)
                self._team_layout.addWidget(rl)
            return
        stars = QHBoxLayout()
        stars.setSpacing(10)
        for player, title, figure, line in self._stars(team):
            card = StarCard(player, title, figure, line)
            card.clicked.connect(self._open_player)
            stars.addWidget(card, 1)
        self._team_layout.insertLayout(0, stars)
        self._team_layout.insertWidget(1, self._story(team))
        self._team_layout.addWidget(self._team_table(team))

    def _story(self, team):
        """Every game of the season as one picture."""
        from engine_contract import regular_season_results
        gm = _gm(self.game)
        games = games_of(team.team_name, regular_season_results(gm))
        left = sum(
            1 for g in getattr(_league(self.game), "schedule", None) or []
            if isinstance(g, dict) and not g.get("preseason")
            and not g.get("playoff") and team.team_name in (
                getattr(g.get("home_team"), "team_name", g.get("home_team")),
                getattr(g.get("away_team"), "team_name", g.get("away_team"))))
        frame = QFrame()
        frame.setObjectName("tile")
        cl = QVBoxLayout(frame)
        cl.setContentsMargins(14, 10, 14, 8)
        top = QHBoxLayout()
        head, last = QLabel("Game by game"), QLabel(self._run_words(games))
        style_text(head, "text_strong", 15, 700)
        style_text(last, "text_soft", 13)
        top.addWidget(head)
        top.addStretch()
        top.addWidget(last)
        cl.addLayout(top)
        strip = SeasonStrip()
        strip.show_games(games, max(left, len(games)) or 82)
        cl.addWidget(strip)
        return frame

    @staticmethod
    def _run_words(games):
        """The best run and the latest one, in words."""
        if not games:
            return ""
        best = run = 0
        for g in games:
            run = run + 1 if g[2] == "W" else 0
            best = max(best, run)
        kind, now = games[-1][2] == "W", 0
        for g in reversed(games):
            if (g[2] == "W") != kind:
                break
            now += 1
        latest = (f"Won the last {now}" if kind else
                  f"{now} without a win") if now > 1 else \
            ("Won the last one" if kind else "Lost the last one")
        return f"{latest}. Longest winning run: {best}."

    @staticmethod
    def _stars(team):
        """(player, what he leads in, figure, line) for the top row."""
        from .base import player_pos

        def n(p, k):
            return int(getattr(getattr(p, "stats", None), k, 0) or 0)
        men = [p for p in getattr(team, "roster", None) or []
               if player_pos(p) != "G" and n(p, "games_played")]
        out = []
        if men:
            p = max(men, key=lambda p: (n(p, "goals") + n(p, "assists"),
                                        n(p, "goals")))
            out.append((p, "Leading scorer",
                        str(n(p, "goals") + n(p, "assists")),
                        f"{n(p, 'goals')} goals, {n(p, 'assists')} assists"))
            p = max(men, key=lambda p: (n(p, "goals"), -n(p, "games_played")))
            out.append((p, "Most goals", str(n(p, "goals")),
                        f"{n(p, 'shots')} shots in "
                        f"{n(p, 'games_played')} games"))
            backs = [p for p in men if player_pos(p) in ("LD", "RD", "D")]
            if backs:
                p = max(backs, key=lambda p: n(p, "goals") + n(p, "assists"))
                out.append((p, "Top defenceman",
                            str(n(p, "goals") + n(p, "assists")),
                            f"{n(p, 'plus_minus'):+d} on the ice"))
        nets = [p for p in getattr(team, "roster", None) or []
                if player_pos(p) == "G" and n(p, "games_played")]
        if nets:
            p = max(nets, key=lambda p: n(p, "games_played"))
            pct = float(getattr(p.stats, "save_percentage", 0) or 0)
            out.append((p, "In goal", f"{pct:.3f}".lstrip("0"),
                        f"{n(p, 'games_played')} games"))
        return out

    def _team_tiles(self, team, t):
        """(label, value) across the top of the Team tab."""
        from native_ui.main_window import _special_teams_pct
        gf, ga = (int(getattr(team, k, 0) or 0)
                  for k in ("goals_for", "goals_against"))
        games = sum(int(getattr(team, k, 0) or 0)
                    for k in ("wins", "losses", "ot_losses"))
        pp = pk = None
        try:
            pp, pk = _special_teams_pct(_gm(self.game), team)
        except Exception:
            _log.exception("season summary: special teams")

        def each(n):
            return f"{n / games:.2f}" if games else "None yet"

        def pct(v):
            return f"{v:.1f}%" if v is not None else "None yet"
        place = (f"{t['position']} of {t['of_teams']}"
                 if t.get("position") else "Not started")
        return [("Record", str(t["record"])), ("In the league", place),
                ("Goals a game", each(gf)), ("Against a game", each(ga)),
                ("Power play", pct(pp)), ("Penalty kill", pct(pk))]

    def _team_table(self, team):
        """Every man's season, points first."""
        from .base import SortItem, decorate_player_row, player_pos
        men = [p for p in getattr(team, "roster", None) or []
               if player_pos(p) != "G"]

        def n(p, k):
            return int(getattr(getattr(p, "stats", None), k, 0) or 0)
        men.sort(key=lambda p: (-n(p, "goals") - n(p, "assists"),
                                -n(p, "goals")))
        table = make_table(
            ["Player", "Pos", "GP", "G", "A", "Pts", "+/-", "PIM", "Shots"],
            [220, 56, 52, 52, 52, 56, 56, 56, 64])
        table._keep_stretch = True
        table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.Stretch)
        table.setSortingEnabled(False)
        table.setRowCount(len(men))
        for i, p in enumerate(men):
            g, a = n(p, "goals"), n(p, "assists")
            who = SortItem(str(getattr(p, "full_name", "?")))
            who.setData(Qt.UserRole + 1, p)
            table.setItem(i, 0, who)
            pm = n(p, "plus_minus")
            for c, (text, key) in enumerate((
                    (player_pos(p), None), (n(p, "games_played"),) * 2,
                    (g, g), (a, a), (g + a, g + a), (f"{pm:+d}", pm),
                    (n(p, "penalty_minutes"),) * 2, (n(p, "shots"),) * 2), 1):
                item = SortItem(str(text), key)
                item.setTextAlignment(Qt.AlignCenter)
                table.setItem(i, c, item)
            decorate_player_row(table, i, p, 0, pos_col=1)
        head_like_column(table)
        table.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
        table.setSortingEnabled(True)
        fit_rows(table)
        table.cellClicked.connect(
            lambda r, c: self._open_player(
                table.item(r, 0).data(Qt.UserRole + 1)) if c == 0 else None)
        return table

    # ------------------------------------------------------------------
    def _on_tab_changed(self, idx):
        name = ["team", "awards", "leaders"][idx]
        if name not in self._loaded:
            self._loaded[name] = True
            self._load_tab(name)

    def _load_tab(self, name):
        loaders = {
            "awards": self._load_awards,
            "leaders": self._load_leaders,
            "team": self._load_team,
        }
        try:
            loaders[name]()
        except Exception as e:
            print(f"[season-summary] {name} tab failed: {e}")

    def refresh(self):
        self._figures = None
        idx = self._tabs.currentIndex()
        name = ["team", "awards", "leaders"][idx]
        d = self._summary()
        if d is not None:
            season = d.get("season", "")
            over = d.get("season_over")
            self._subtitle.setText(
                (f"{season} · " if season else "") +
                ("The season is over" if over
                 else "Season in progress. Awards are voted on after it"))
            self._ceremony_btn.setVisible(bool(over))
        self._loaded.pop(name, None)
        self._loaded[name] = True
        self._load_tab(name)
