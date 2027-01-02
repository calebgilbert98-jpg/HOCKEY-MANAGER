"""AHL league hub: standings, scores, Calder Cup bracket, team view,
prospects (read-only).

Port of web_ui/screens/ahl.py (which ported ahl_league_window.py and
ahl_stats_window.py "Who's Cooking"). Five tabs: Standings, Scores,
Calder Cup, Team, Prospects. The Team tab has a farm-club picker
defaulting to the user's affiliate.
"""
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QTabWidget,
    QTableWidget, QTableWidgetItem, QScrollArea, QFrame,
    QAbstractItemView, QGridLayout, QHeaderView, QProgressBar, QSizePolicy,
)
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont

from .base import (BaseScreen, clear_layout, SortItem, soul_hero,
                   people_panel, make_panel, left_click, portrait,
                   team_accent, user_team)
from .spice import team_disc
from .stats import fit_table_weights
from .tactics_boards import text, tile
from native_ui.safe import safe_call
from native_ui.theme import TOKENS, style_text


def _tier_colour(value):
    """Shared attribute ramp (palette.rating_color)."""
    from native_ui.palette import rating_color
    return rating_color(value or 0)


def _frac_colour(frac):
    """Ramp colours by share of the leader (points bars):
    gold/green/white/red, same as spice.frac_colour."""
    return ("#e8b34b" if frac >= 0.92 else "#22c55e" if frac >= 0.78
            else "#f1f5f9" if frac >= 0.42 else "#ef4444")


# Spice sweep: heatmap bars + standings discs + relative tier words.
# Farm avg OVR sits ~62-64 league-wide, so absolute tier colour
# painted every bar grey; colour/word are relative to the leader.
from .spice import frac_colour as _frac_colour2  # noqa: F401
from .spice import frac_word as _frac_word
from .spice import heatmap_panel as _coloured_bar_panel


def _gm(game):
    return safe_call(lambda: getattr(game, "game_manager", None), context="ahl/resolve_gm") or game


def _league(game):
    return safe_call(lambda: _gm(game).league, context="ahl/resolve_league")


def _ahl_teams(league):
    try:
        from ahl_league import ahl_team_list
        return ahl_team_list(league)
    except Exception:
        return []


def _tname(teams, idx):
    try:
        from ahl_league import _tname as _tn
        return _tn(teams, idx)
    except Exception:
        try:
            return teams[idx].team_name
        except Exception:
            return f"Team {idx}"


def _pname(p):
    return (getattr(p, "full_name", None) or getattr(p, "name", None)
            or "Unknown")


def _pos_str(p):
    from .base import player_pos
    return player_pos(p)


def _user_farm_idx(league, game):
    """Index of the user's farm club (desktop _user_farm_idx)."""
    try:
        gm = _gm(game)
        user = (safe_call(lambda: gm.user_team, context="ahl/farm_idx_user_team")
                or safe_call(lambda: getattr(game, "user_team", None), context="ahl/farm_idx_user_team"))
        uname = safe_call(lambda: user.team_name, "", context="ahl/farm_idx_team_name")
        teams = _ahl_teams(league)
        for i, t in enumerate(teams):
            if affiliate_name(t, league) == uname:
                return i
    except Exception:
        pass
    return None


# Standard AHL->NHL affiliations (mirror of database_generator's
# _AHL_AFFILIATES, inverted). Needed because saves strip the
# parent_team/affiliate_team object links (tour-2: NHL Affiliate
# empty for all 32 farm clubs, Providence included), so the screen
# resolves the affiliate by name against the live league instead.
AHL_AFFILIATES = {
    "Abbotsford Canucks": "Vancouver Canucks",
    "Bakersfield Condors": "Edmonton Oilers",
    "Belleville Senators": "Ottawa Senators",
    "Bridgeport Islanders": "New York Islanders",
    "Calgary Wranglers": "Calgary Flames",
    "Charlotte Checkers": "Florida Panthers",
    "Chicago Wolves": "Carolina Hurricanes",
    "Cleveland Monsters": "Columbus Blue Jackets",
    "Coachella Valley Firebirds": "Seattle Kraken",
    "Colorado Eagles": "Colorado Avalanche",
    "Grand Rapids Griffins": "Detroit Red Wings",
    "Hartford Wolf Pack": "New York Rangers",
    "Henderson Silver Knights": "Vegas Golden Knights",
    "Hershey Bears": "Washington Capitals",
    "Iowa Wild": "Minnesota Wild",
    "Laval Rocket": "Montreal Canadiens",
    "Lehigh Valley Phantoms": "Philadelphia Flyers",
    "Manitoba Moose": "Winnipeg Jets",
    "Milwaukee Admirals": "Nashville Predators",
    "Ontario Reign": "Los Angeles Kings",
    "Providence Bruins": "Boston Bruins",
    "Rochester Americans": "Buffalo Sabres",
    "Rockford IceHogs": "Chicago Blackhawks",
    "San Diego Gulls": "Anaheim Ducks",
    "San Jose Barracuda": "San Jose Sharks",
    "Springfield Thunderbirds": "St. Louis Blues",
    "Syracuse Crunch": "Tampa Bay Lightning",
    "Texas Stars": "Dallas Stars",
    "Toronto Marlies": "Toronto Maple Leafs",
    "Tucson Roadrunners": "Utah Hockey Club",
    "Utica Comets": "New Jersey Devils",
    "Wilkes-Barre/Scranton Penguins": "Pittsburgh Penguins",
}

_AFFILIATE_ALIASES = {
    "montreal canadiens": "montreal canadiens",
    "new york islanders": "new york islanders",
    "ny islanders": "new york islanders",
    "new york rangers": "new york rangers",
    "ny rangers": "new york rangers",
    "utah hockey club": "utah hockey club",
    "utah mammoth": "utah hockey club",
}


def _norm_name(name):
    import unicodedata
    txt = unicodedata.normalize("NFKD", str(name or ""))
    txt = "".join(c for c in txt if not unicodedata.combining(c))
    key = " ".join(txt.lower().replace(".", " ").split())
    return _AFFILIATE_ALIASES.get(key, key)


def _nhl_teams(league):
    farm_ids = {id(t) for t in _ahl_teams(league)}
    return [t for t in (getattr(league, "teams", None) or [])
            if id(t) not in farm_ids]


def affiliate_name(farm_team, league=None):
    """NHL affiliate display name for a farm club: live parent link
    first, then the standard affiliation map resolved to the actual
    league club name (Montreal/Utah/NY variants)."""
    parent = getattr(farm_team, "parent_team", None)
    pname = getattr(parent, "team_name", "") if parent else ""
    if pname:
        return pname
    farm_name = getattr(farm_team, "team_name", "") or ""
    canonical = AHL_AFFILIATES.get(farm_name, "")
    if not canonical:
        return ""
    if league is not None:
        want = _norm_name(canonical)
        for t in _nhl_teams(league):
            if _norm_name(getattr(t, "team_name", "")) == want:
                return t.team_name
    return canonical


def affiliate_team(farm_team, league):
    """Resolved NHL club object for a farm club, or None."""
    parent = getattr(farm_team, "parent_team", None)
    if parent is not None:
        return parent
    want = _norm_name(affiliate_name(farm_team, league))
    if not want or league is None:
        return None
    for t in _nhl_teams(league):
        if _norm_name(getattr(t, "team_name", "")) == want:
            return t
        aff = getattr(t, "affiliate_team", None)
        if aff is farm_team:
            return t
    return None


def _shown_ovr(p, team):
    """What the user may see: exact for his own club, scouts' belief for
    everybody else's players."""
    from scouting_profiles import displayed_overall
    return float(displayed_overall(p, team))


def _avg_ovr(players, top=None, team=None):
    vals = []
    for p in players or []:
        try:
            vals.append(_shown_ovr(p, team))
        except Exception:
            try:
                vals.append(float(getattr(p, "overall", 0) or 0))
            except Exception:
                continue
    vals = [v for v in vals if v > 0]
    if not vals:
        return 0.0
    vals.sort(reverse=True)
    if top:
        vals = vals[:top]
    return round(sum(vals) / len(vals), 1)


class AHLScreen(BaseScreen):
    """Five-tab AHL hub."""

    title = "AHL"

    def _build_body(self):
        self._loaded = {}
        self._tabs = QTabWidget()
        self._tabs.currentChanged.connect(self._on_tab_changed)

        self._standings_page = self._make_standings_page()
        self._scores_page = self._make_scores_page()
        self._calder_page = self._make_calder_page()
        self._team_page = self._make_team_page()
        self._prospects_page = self._make_prospects_page()

        self._tabs.addTab(self._standings_page, "Standings")
        self._tabs.addTab(self._scores_page, "Scores")
        self._tabs.addTab(self._calder_page, "Calder Cup")
        self._tabs.addTab(self._team_page, "Team")
        self._tabs.addTab(self._prospects_page, "Prospects")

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
        lbl = QLabel(text)
        lbl.setWordWrap(True)
        lbl.setAlignment(Qt.AlignCenter)
        style_text(lbl, "faint", 14)
        return lbl

    # -- soul helpers --
    def _accent(self):
        return team_accent(self.game)

    def _colours(self):
        try:
            from native_ui.team_colors import colors
            team = user_team(self.game)
            return colors(getattr(team, "team_name", "") or "")
        except Exception:
            return None

    def _open_player(self, player):
        try:
            self.main_window.show_player(player)
        except Exception:
            pass

    def _people(self, title, entries, empty="Nobody here yet."):
        return people_panel(title, entries, accent=self._accent(),
                            team_colours=self._colours(),
                            team=user_team(self.game),
                            on_click=self._open_player, empty=empty)

    def _hero_slot(self, layout):
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        layout.addWidget(host)
        return lay

    def _note_label(self):
        lbl = QLabel("")
        style_text(lbl, "muted", 13)
        lbl.setWordWrap(True)
        return lbl

    # --- Standings ------------------------------------------------------
    def _make_standings_page(self):
        scroll, _inner, layout = self._scroll_host()
        self._stand_hero = self._hero_slot(layout)
        self._stand_note = self._note_label()
        layout.addWidget(self._stand_note)
        self._stand_table = QTableWidget()
        self._stand_table.setColumnCount(11)
        self._stand_table.setHorizontalHeaderLabels(
            ["#", "Farm Club", "GP", "W", "L", "OTL", "PTS", "PT%",
             "GF", "GA", "NHL Affiliate"])
        self._stand_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._stand_table.setSelectionBehavior(
            QAbstractItemView.SelectRows)
        self._stand_table.setSortingEnabled(True)
        self._stand_table.verticalHeader().setVisible(False)
        self._stand_table.setAlternatingRowColors(True)
        self._stand_table.cellClicked.connect(self._on_stand_click)
        layout.addWidget(self._stand_table)
        return scroll

    def _on_stand_click(self, row, col):
        # NHL Affiliate column routes to that club's page (its index
        # differs between preseason and in-season layouts).
        hdr = self._stand_table.horizontalHeaderItem(col)
        if hdr is None or hdr.text() != "NHL Affiliate":
            return
        item = self._stand_table.item(row, col)
        name = item.text().strip() if item else ""
        if name and self.main_window:
            self.main_window.open_team(name)

    def _load_standings(self):
        league = _league(self.game)
        table = self._stand_table
        table.setSortingEnabled(False)
        table.setRowCount(0)
        rows = []
        try:
            from ahl_league import get_ahl_standings
            teams = _ahl_teams(league)
            for idx, rec in get_ahl_standings(league):
                try:
                    farm = teams[idx]
                    parent = affiliate_team(farm, league)
                    farm_roster = (getattr(parent, "ahl_roster", None)
                                   if parent is not None else None) or []
                    gp = int(rec.get("gp", 0) or 0)
                    pts = int(rec.get("pts", 0) or 0)
                    rows.append({
                        "name": _tname(teams, idx), "gp": gp,
                        "w": int(rec.get("w", 0) or 0),
                        "l": int(rec.get("l", 0) or 0),
                        "otl": int(rec.get("otl", 0) or 0), "pts": pts,
                        "ptpct": round(pts / (2 * gp), 3) if gp else 0.0,
                        "gf": int(rec.get("gf", 0) or 0),
                        "ga": int(rec.get("ga", 0) or 0),
                        "affiliate": affiliate_name(farm, league),
                        "farm_ovr": _avg_ovr(
                            farm_roster, team=user_team(self.game)),
                        "parent_ovr": _avg_ovr(
                            getattr(parent, "roster", None), top=20,
                            team=user_team(self.game))
                        if parent is not None else 0.0,
                        "prospects": len(farm_roster),
                    })
                except Exception:
                    continue
        except Exception:
            pass
        preseason = bool(rows) and all(r["gp"] == 0 for r in rows)
        if preseason:
            # No games yet: affiliate + strength instead of a wall
            # of zeros (tour-2), ranked by farm-club strength.
            rows.sort(key=lambda r: (-r["farm_ovr"], -r["parent_ovr"],
                                     r["name"]))
            headers = ["#", "Farm Club", "NHL Affiliate",
                       "Farm Strength", "Parent Strength", "Prospects"]
            weights = [0.45, 3.2, 3.2, 1.5, 1.6, 1.2]
            self._stand_note.setText(
                "Preseason — no AHL games played yet. Ranked by farm-"
                "club strength (average overall of the affiliate's "
                "AHL roster); parent strength is the NHL club's top 20.")
            cells_of = lambda i, r: [
                str(i + 1), r["name"], r["affiliate"],
                f"{r['farm_ovr']:.1f}" if r["farm_ovr"] else "—",
                f"{r['parent_ovr']:.1f}" if r["parent_ovr"] else "—",
                str(r["prospects"])]
        else:
            rows.sort(key=lambda r: (-r["pts"], -r["w"], r["name"]))
            headers = ["#", "Farm Club", "GP", "W", "L", "OTL", "PTS",
                       "PT%", "GF", "GA", "NHL Affiliate"]
            weights = [0.45, 3.2] + [0.85] * 8 + [3.0]
            self._stand_note.setText("")
            cells_of = lambda i, r: [
                str(i + 1), r["name"], str(r["gp"]), str(r["w"]),
                str(r["l"]), str(r["otl"]), str(r["pts"]),
                str(r["ptpct"]), str(r["gf"]), str(r["ga"]),
                r["affiliate"]]
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setRowCount(len(rows))
        _uf = _user_farm_idx(league, self.game)
        _uf_name = (_tname(_ahl_teams(league), _uf)
                    if _uf is not None else "")
        from .spice import team_disc_icon as _team_icon
        from PySide6.QtGui import QBrush as _QBrush
        from native_ui.skin import QColor as _QColor
        table.setIconSize(table.iconSize().__class__(24, 24))
        for i, r in enumerate(rows):
            for col, txt in enumerate(cells_of(i, r)):
                item = SortItem(txt)
                try:
                    item._sort_key = float(txt)
                    item.setData(Qt.UserRole, item._sort_key)
                except Exception:
                    pass
                if headers[col] in ("PTS", "Farm Strength"):
                    _f = QFont(); _f.setBold(True); item.setFont(_f)
                if headers[col] == "Farm Club":
                    _ic = _team_icon(r["affiliate"], 24)
                    if _ic is not None:
                        item.setIcon(_ic)
                    if r["name"] == _uf_name:
                        _f = QFont(); _f.setBold(True); item.setFont(_f)
                if headers[col] == "NHL Affiliate":
                    _ic = _team_icon(r["affiliate"], 24)
                    if _ic is not None:
                        item.setIcon(_ic)
                if headers[col] in ("Farm Strength", "Parent Strength"):
                    try:
                        _v = float(txt)
                        item.setForeground(_QColor(
                            _frac_colour((_v - 50.0) / 20.0)))
                    except Exception:
                        pass
                if r["name"] == _uf_name:
                    item.setBackground(_QBrush(_QColor(
                        TOKENS["selection"])))
                table.setItem(i, col, item)
        fit_table_weights(table, weights)
        table.setSortingEnabled(True)
        # soul hero + top-of-the-table bars above the full table
        clear_layout(self._stand_hero)
        if rows:
            leader = rows[0]
            uf = _user_farm_idx(league, self.game)
            teams_all = _ahl_teams(league)
            farm_name = (_tname(teams_all, uf)
                         if uf is not None else "")
            rank = next((i + 1 for i, r in enumerate(rows)
                         if r["name"] == farm_name), None)
            metric = "farm_ovr" if preseason else "pts"
            self._stand_hero.addWidget(soul_hero(
                "AHL Standings" if not preseason
                else "Farm Clubs — Preseason",
                f"{leader['name']} "
                + (f"has the strongest farm club on paper "
                   f"({leader['farm_ovr']:.1f} avg OVR)."
                   if preseason else
                   f"leads the AHL with {leader['pts']} points.")
                + (f" Your farm club, {farm_name}, sits #{rank}."
                   if rank else ""),
                [(leader["name"],
                  f"{leader['farm_ovr']:.1f}" if preseason
                  else f"{leader['pts']} PTS"),
                 ("Farm clubs", len(rows)),
                 ("Your farm", f"#{rank}" if rank else "—"),
                 ("Prospects tracked",
                  sum(r["prospects"] for r in rows))],
                self._accent()))
            top6 = rows[:6]
            # avg-OVR bars from 0 all look full (62-64); scale from
            # 50 and say so in the title. Points bars stay from 0.
            base = 50.0 if preseason else 0.0
            vmax = max((r[metric] - base for r in top6),
                       default=0) or 1
            def _stand_row(i, r):
                frac = (r[metric] - base) / vmax if vmax else 0
                return {"rank": i + 1, "label": r["name"],
                        "sub": r["affiliate"], "team": r["affiliate"],
                        "value": r[metric] - base, "max": vmax,
                        "right": (f"{r['farm_ovr']:.1f} OVR" if preseason
                                  else f"{r['pts']} PTS"),
                        "colour": _frac_colour(frac),
                        "pill": ("YOUR FARM" if r["name"] == farm_name
                                 else _frac_word(frac)),
                        "pill_kind": ("gold" if r["name"] == farm_name
                                      else "good" if frac >= 0.78 else
                                      "info" if frac >= 0.42
                                      else "neutral")}
            self._stand_hero.addWidget(_coloured_bar_panel(
                "Strongest farm clubs (avg OVR, bars from 50)"
                if preseason else "Top of the AHL",
                [_stand_row(i, r) for i, r in enumerate(top6)],
                self._accent(),
                note="Disc = NHL parent club; tier word is relative "
                     "to the leader (farm strength clusters tightly)."))
        if not rows:
            table.setRowCount(1)
            table.setSpan(0, 0, 1, len(headers))
            item = QTableWidgetItem("No AHL standings yet.")
            item.setTextAlignment(Qt.AlignCenter)
            table.setItem(0, 0, item)

    # --- Scores ---------------------------------------------------------
    def _make_scores_page(self):
        scroll, _inner, layout = self._scroll_host()
        self._scores_layout = layout
        return scroll

    def _game_card(self, away, home, away_goals=None, home_goals=None,
                   extra="", mine=""):
        """One farm game: both clubs, the winner in bold."""
        box = QFrame()
        box.setObjectName("tile")
        if mine in (away, home):
            box.setStyleSheet("QFrame#tile { border: 1px solid "
                              f"{self._accent()}; }}")
        grid = QGridLayout(box)
        grid.setContentsMargins(12, 8, 12, 8)
        grid.setVerticalSpacing(4)
        done = home_goals is not None
        for r, (club, goals, other) in enumerate((
                (away, away_goals, home_goals),
                (home, home_goals, away_goals))):
            won = done and goals > other
            disc = team_disc(self._parents.get(club, club), 22)
            if disc is not None:
                grid.addWidget(disc, r, 0)
            name = text(club, "text_strong" if won or not done else "muted",
                        13, 700 if won or club == mine else 400, wrap=False)
            name.setMinimumWidth(1)
            grid.addWidget(name, r, 1)
            if done:
                grid.addWidget(text(
                    str(goals), "text_strong" if won else "muted", 15,
                    700 if won else 400, wrap=False), r, 2)
        if extra:
            grid.addWidget(text(extra, "muted", 12, wrap=False), 2, 1, 1, 2)
        grid.setColumnStretch(1, 1)
        return box

    def _game_cards(self, layout, title, cards):
        layout.addWidget(text(title, "text_strong", 15, 700))
        grid = QGridLayout()
        grid.setSpacing(8)
        for i, card in enumerate(cards):
            grid.addWidget(card, i // 4, i % 4)
        for c in range(4):
            grid.setColumnStretch(c, 1)
        layout.addLayout(grid)

    def _load_scores(self):
        from ahl_league import get_ahl_recent_results, get_ahl_upcoming
        league = _league(self.game)
        layout = self._scores_layout
        self._clear_layout(layout)
        teams = _ahl_teams(league)
        self._parents = {t.team_name: affiliate_name(t, league)
                         for t in teams}
        mine = safe_call(lambda: _tname(
            teams, _user_farm_idx(league, self.game)), "",
            context="ahl/scores_mine") or ""
        today = safe_call(lambda: _gm(self.game).current_date,
                          context="ahl/scores_today")
        finals = [dict(r, h=_tname(teams, r["home"]),
                       a=_tname(teams, r["away"]))
                  for r in get_ahl_recent_results(league, n=200)]
        coming = list(get_ahl_upcoming(league, today, n=200))
        ours = [r for r in finals if mine in (r["h"], r["a"])][:10]

        def won(r):
            return (r["home_score"] > r["away_score"]) == (r["h"] == mine)
        wins = sum(won(r) for r in ours)
        ahead = next((g for g in coming if mine in (
            g.get("home_name"), g.get("away_name"))), None)
        if ours:
            r = ours[0]
            us, them = ((r["home_score"], r["away_score"])
                        if r["h"] == mine else
                        (r["away_score"], r["home_score"]))
            line = (f"{mine} {'beat' if us > them else 'lost to'} "
                    f"{r['a'] if r['h'] == mine else r['h']} "
                    f"{us}-{them} last time out.")
        else:
            line = (f"{mine or 'Your farm club'} "
                    "has not played yet this season.")
        layout.addWidget(soul_hero("AHL Scores", line, [
            (f"Last {len(ours)}" if ours else "Form",
             f"{wins}-{len(ours) - wins}" if ours else "—"),
            ("Goals a game", f"{sum(r['home_score'] + r['away_score'] for r in finals) / len(finals):.1f}"
             if finals else "—"),
            ("Your next game", ("vs " + ahead["away_name"]
                                if ahead["home_name"] == mine else
                                "@ " + ahead["home_name"])
             if ahead else "—")], self._accent()))

        def day(d):
            try:
                from datetime import date
                d = date.fromisoformat(str(d)[:10])
                return f"{d:%A, %B} {d.day}"
            except ValueError:
                return str(d)
        mine_first = lambda clubs: mine not in clubs
        for rows, cap, key, build in (
                (finals, "Results", ("a", "h"), lambda r: self._game_card(
                    r["a"], r["h"], r["away_score"], r["home_score"],
                    "Overtime" if r.get("ot") else "", mine)),
                (coming, "Coming up", ("away_name", "home_name"),
                 lambda g: self._game_card(
                     g["away_name"], g["home_name"], mine=mine))):
            dates = list(dict.fromkeys(str(r.get("date", ""))
                                       for r in rows))[:2]
            for d in dates:
                night = sorted((r for r in rows if str(r.get("date")) == d),
                               key=lambda r: mine_first([r[k] for k in key]))
                self._game_cards(layout, f"{cap}: {day(d)}",
                                 [build(r) for r in night[:16]])
        if not finals and not coming:
            layout.addWidget(self._empty(
                "The farm schedule comes out before opening night."))
        layout.addStretch(1)

    # --- Calder Cup -----------------------------------------------------
    def _make_calder_page(self):
        scroll, _inner, layout = self._scroll_host()
        self._calder_layout = layout
        return scroll

    def _projected_calder(self, layout, league, teams):
        """If the farm season ended tonight: eight first-round series."""
        from ahl_league import _bracket_pairings, get_ahl_standings
        rows = get_ahl_standings(league)
        if len(rows) < 16 or not rows[0][1].get("gp"):
            return
        mine = _user_farm_idx(league, self.game)
        seed = {idx: n for n, (idx, _r) in enumerate(rows, 1)}
        rec = dict(rows)
        layout.addWidget(text("If it started tonight", "text_strong",
                              15, 700))
        grid = QGridLayout()
        grid.setSpacing(8)
        for i, pair in enumerate(_bracket_pairings(
                [idx for idx, _r in rows[:16]])):
            box, lay = tile()
            if mine in pair:
                box.setStyleSheet("QFrame#tile { border: 1px solid "
                                  f"{self._accent()}; }}")
            for idx in pair:
                line = QHBoxLayout()
                disc = team_disc(affiliate_name(teams[idx], league), 26)
                if disc is not None:
                    line.addWidget(disc)
                name = text(_tname(teams, idx), "text_strong", 13,
                            700 if idx == mine else 400, wrap=False)
                name.setMinimumWidth(1)
                line.addWidget(name, 1)
                line.addWidget(text(
                    f"{rec[idx].get('pts', 0)} pts", "muted", 12,
                    wrap=False))
                line.addWidget(text(f"#{seed[idx]}", "gold", 12, 700,
                                    wrap=False))
                lay.addLayout(line)
            grid.addWidget(box, i // 4, i % 4)
        for c in range(4):
            grid.setColumnStretch(c, 1)
        layout.addLayout(grid)
        if mine in seed and seed[mine] > 16:
            gap = (rec[rows[15][0]].get("pts", 0)
                   - rec[mine].get("pts", 0))
            layout.addWidget(text(
                f"{_tname(teams, mine)} sit #{seed[mine]}, {gap} points "
                "off the last place.", "muted", 13))

    def _load_calder(self):
        league = _league(self.game)
        layout = self._calder_layout
        self._clear_layout(layout)
        teams = _ahl_teams(league)
        bracket = safe_call(lambda: getattr(league, "ahl_bracket", None), context="ahl/calder_bracket")
        champs = safe_call(lambda: list(getattr(league, "ahl_champions", None)
                                    or []), [],
                           context="ahl/calder_champions") or []
        made = False
        latest_champ = champs[-1] if champs else None
        layout.addWidget(soul_hero(
            "Calder Cup",
            ((f"Latest champions: {latest_champ.get('champion', '?')} "
              f"({latest_champ.get('season', '')}). ")
             if latest_champ else
             "The farm playoffs: top 16 by points, best-of-5 series. ")
            + ("The bracket is live below."
               if isinstance(bracket, dict) and bracket.get("rounds")
               else "It starts when the farm season ends."),
            [("Farm clubs", len(teams)),
             ("Champions on record", len(champs)),
             ("Field", "Top 16"), ("Series", "Best of 5")],
            self._accent()))
        if isinstance(bracket, dict) and bracket.get("rounds"):
            made = True
            season = str(bracket.get("season", "") or "")
            h = QLabel("Bracket" + (f" — {season}" if season else ""))
            h.setObjectName("section-subheader")
            layout.addWidget(h)
            round_names = ["First Round", "Second Round",
                           "Conference Finals", "Calder Cup Final"]
            for ri, rnd in enumerate(bracket["rounds"]):
                rn = (round_names[ri] if ri < len(round_names)
                      else f"Round {ri + 1}")
                series_rows = []
                for s in rnd:
                    try:
                        hn = _tname(teams, s["home"])
                        an = _tname(teams, s["away"])
                        w = (_tname(teams, s["winner"])
                             if s.get("winner") is not None else None)
                        gp = s.get("games", 0)
                        line = f"{an} vs {hn} — "
                        if w:
                            line += f"\U0001F3C6 {w} wins"
                            if gp:
                                line += f" in {gp}"
                        else:
                            line += "TBD"
                        series_rows.append(
                            (f"{an} vs {hn}",
                             line.split(" — ", 1)[-1]))
                        # Game scores + allocated player lines:
                        # who actually drove the series (old
                        # brackets lack both -- rows just absent).
                        scores = s.get("scores") or []
                        if scores:
                            series_rows.append((
                                "    Games",
                                " · ".join(
                                    f"{_tname(teams, sc[1])} {sc[3]}"
                                    f"–{sc[2]} {_tname(teams, sc[0])}"
                                    for sc in scores
                                    if isinstance(sc, (list, tuple))
                                    and len(sc) >= 4)))
                        for ld in (s.get("leaders") or [])[:3]:
                            series_rows.append((
                                f"    {ld.get('name', '?')} "
                                f"({_tname(teams, ld.get('team_idx'))})",
                                f"{ld.get('g', 0)}G {ld.get('a', 0)}A "
                                f"{ld.get('pts', 0)} PTS · "
                                f"{ld.get('gp', 0)} GP"))
                    except Exception:
                        continue
                layout.addWidget(make_panel(
                    rn, series_rows or [("No series yet", "")],
                    self._accent()))
            ci = bracket.get("champion_idx")
            if ci is not None:
                cl = QLabel(f"\U0001F3C6 {_tname(teams, ci)} — "
                            "Calder Cup Champions")
                style_text(cl, "gold", 17, 800)
                layout.addWidget(cl)
        if not (isinstance(bracket, dict) and bracket.get("rounds")):
            self._projected_calder(layout, league, teams)
        if champs:
            made = True
            h = QLabel("Past Champions")
            h.setObjectName("section-subheader")
            layout.addWidget(h)
            table = QTableWidget()
            table.setColumnCount(4)
            table.setHorizontalHeaderLabels(
                ["Season", "Champion", "", "Runner-Up"])
            table.setEditTriggers(QTableWidget.NoEditTriggers)
            table.setSelectionBehavior(QAbstractItemView.SelectRows)
            table.verticalHeader().setVisible(False)
            table.setAlternatingRowColors(True)
            hist = list(reversed(champs[-8:]))
            table.setRowCount(len(hist))
            for i, c in enumerate(hist):
                try:
                    cells = [c.get("season", ""),
                             "\U0001F3C6 " + c.get("champion", ""),
                             "def.", c.get("runner_up", "")]
                    for col, txt in enumerate(cells):
                        table.setItem(i, col,
                                      QTableWidgetItem(str(txt)))
                except Exception:
                    continue
            fit_table_weights(table, [1.2, 3.4, 1.0, 3.0])
            layout.addWidget(table)
        if made:
            pass  # format already in the hero tiles
        else:
            # No bracket yet: contenders on paper instead of a void.
            contenders = []
            for farm_team in teams:
                parent = affiliate_team(farm_team, league)
                roster = (getattr(parent, "ahl_roster", None)
                          or []) if parent is not None else []
                if roster:
                    contenders.append(
                        (getattr(farm_team, "team_name", "?"),
                         _avg_ovr(roster, team=user_team(self.game)),
                         affiliate_name(farm_team, league)))
            contenders.sort(key=lambda r: -r[1])
            if contenders:
                _cmax = max(contenders[0][1] - 50.0, 1.0)
                layout.addWidget(_coloured_bar_panel(
                    "Strongest farm rosters",
                    [{"rank": i + 1, "label": name, "sub": aff,
                      "team": aff, "value": ovr - 50.0, "max": _cmax,
                      "right": f"{ovr:.1f} OVR",
                      "colour": _frac_colour((ovr - 50.0) / _cmax),
                      "pill": _frac_word((ovr - 50.0) / _cmax),
                      "pill_kind": ("gold" if i == 0 else
                                    "good" if (ovr - 50.0) / _cmax >= 0.78
                                    else "info")}
                     for i, (name, ovr, aff) in enumerate(contenders[:8])],
                    self._accent()))

    # --- Team -----------------------------------------------------------
    def _make_team_page(self):
        scroll, _inner, layout = self._scroll_host()
        ctl = QHBoxLayout()
        ctl_lbl = QLabel("Farm Club")
        style_text(ctl_lbl, "muted", 13)
        ctl.addWidget(ctl_lbl)
        self._team_picker = QComboBox()
        self._team_picker.currentIndexChanged.connect(
            lambda _i: self._load_team_tab(init=False))
        ctl.addWidget(self._team_picker, 1)
        layout.addLayout(ctl)
        self._team_body = QWidget()
        self._team_body_layout = QVBoxLayout(self._team_body)
        self._team_body_layout.setAlignment(Qt.AlignTop)
        layout.addWidget(self._team_body)
        return scroll

    def _load_team_tab(self, init=True):
        league = _league(self.game)
        teams = _ahl_teams(league)
        picker = self._team_picker
        if init:
            picker.blockSignals(True)
            picker.clear()
            for i in range(len(teams)):
                picker.addItem(_tname(teams, i), i)
            uf = _user_farm_idx(league, self.game)
            idx = uf if uf is not None else 0
            if teams:
                picker.setCurrentIndex(
                    max(0, picker.findData(idx)))
            picker.blockSignals(False)
        idx = picker.currentData()
        if idx is None or not (0 <= idx < len(teams)):
            self._clear_layout(self._team_body_layout)
            self._team_body_layout.addWidget(
                self._empty("Select a farm club."))
            return
        self._clear_layout(self._team_body_layout)
        team = teams[idx]
        tname = _tname(teams, idx)
        rec = {}
        try:
            from ahl_league import get_ahl_standings
            rec = dict(get_ahl_standings(league)).get(idx, {}) or {}
        except Exception:
            pass
        r = rec
        aff = affiliate_name(team, league)
        self._team_hero_slot = self._hero_slot(self._team_body_layout)
        self._team_record = (
            f"{int(r.get('w', 0) or 0)}-{int(r.get('l', 0) or 0)}-"
            f"{int(r.get('otl', 0) or 0)}")
        self._team_pts = int(r.get('pts', 0) or 0)
        self._team_aff = aff
        self._team_name_now = tname

        # roster
        roster_rows = []
        roster_players_all = []
        try:
            from ahl_league import get_ahl_roster
            roster_players = get_ahl_roster(team) or []
            if not roster_players:
                # parent_team link stripped in saves: read the
                # resolved NHL affiliate's farm list instead.
                parent = affiliate_team(team, league)
                roster_players = (getattr(parent, "ahl_roster", None)
                                  if parent is not None else None) or []
            roster_players_all = list(roster_players)
            for p in roster_players:
                try:
                    led = getattr(p, "ahl_stats", None)
                    gp = g = a = 0
                    if led is not None:
                        gp = int(getattr(led, "games_played", 0) or 0)
                        g = int(getattr(led, "goals", 0) or 0)
                        a = int(getattr(led, "assists", 0) or 0)
                    roster_rows.append((
                        p, _pos_str(p), str(getattr(p, "age", "")),
                        str(safe_call(lambda: int(round(_shown_ovr(p, user_team(self.game)))), "", context="ahl/roster_overall")),
                        str(gp), str(g), str(a), str(g + a)))
                except Exception:
                    continue
        except Exception:
            pass
        # hero + top-of-the-farm people above the full roster table
        def _ovr_of(pl):
            try:
                return _shown_ovr(pl, user_team(self.game))
            except Exception:
                return float(getattr(pl, "overall", 0) or 0)
        top_farm = sorted(roster_players_all, key=_ovr_of,
                          reverse=True)[:6]
        def _pts_badge(pl):
            led = getattr(pl, "ahl_stats", None)
            if led is not None:
                gp = int(getattr(led, "games_played", 0) or 0)
                if gp:
                    pts = (int(getattr(led, "goals", 0) or 0)
                           + int(getattr(led, "assists", 0) or 0))
                    return f"{pts} PTS·{gp} GP"
            return f"age {getattr(pl, 'age', '?')}"
        self._team_hero_slot.addWidget(soul_hero(
            self._team_name_now,
            f"{self._team_record} — {self._team_pts} PTS"
            + (f" · NHL affiliate: {self._team_aff}"
               if self._team_aff else "")
            + ". The next call-ups are below.",
            [("Record", self._team_record), ("Points", self._team_pts),
             ("Roster", len(roster_players_all)),
             ("Farm strength",
              f"{_avg_ovr(roster_players_all, team=user_team(self.game)):.1f}"
              if roster_players_all else "—")], self._accent()))
        if top_farm:
            self._team_hero_slot.addWidget(self._people(
                "Top of the farm — next call-ups",
                [(pl, _pts_badge(pl)) for pl in top_farm]))
        rh = QLabel("Roster")
        rh.setObjectName("section-subheader")
        self._team_body_layout.addWidget(rh)
        rtable = QTableWidget()
        # Lane6: fill the column -- the AlignTop body layout left
        # tables at their ~660px sizeHint in a full-width column.
        rtable.setSizePolicy(QSizePolicy.Expanding,
                             QSizePolicy.Preferred)
        rtable.setColumnCount(8)
        rtable.setHorizontalHeaderLabels(
            ["Player", "Pos", "Age", "OVR", "GP", "G", "A", "PTS"])
        rtable.setEditTriggers(QTableWidget.NoEditTriggers)
        rtable.setSelectionBehavior(QAbstractItemView.SelectRows)
        rtable.setSortingEnabled(True)
        rtable.verticalHeader().setVisible(False)
        rtable.setAlternatingRowColors(True)
        fit_table_weights(rtable, [3.4, 0.7, 0.6, 0.7, 0.7, 0.7, 0.7, 0.8])
        rtable.setSortingEnabled(False)
        from .base import fill_people_table
        fill_people_table(rtable, roster_rows)
        rtable.setSortingEnabled(True)
        self._team_body_layout.addWidget(rtable)

        # schedule
        sh = QLabel("Upcoming Schedule")
        sh.setObjectName("section-subheader")
        self._team_body_layout.addWidget(sh)
        sched = []
        try:
            from ahl_league import get_ahl_team_schedule
            today = safe_call(lambda: _gm(self.game).current_date, context="ahl/team_tab_today")
            for g in get_ahl_team_schedule(league, idx, today, n=12):
                sched.append((
                    str(g.get("date", ""))[5:],
                    str(g.get("opponent", "")),
                    "vs" if g.get("home") else "@"))
        except Exception:
            pass
        stable = QTableWidget()
        stable.setSizePolicy(QSizePolicy.Expanding,
                             QSizePolicy.Preferred)
        stable.setColumnCount(3)
        stable.setHorizontalHeaderLabels(["Date", "Opponent", ""])
        stable.setEditTriggers(QTableWidget.NoEditTriggers)
        stable.setSelectionBehavior(QAbstractItemView.SelectRows)
        stable.verticalHeader().setVisible(False)
        stable.setAlternatingRowColors(True)
        fit_table_weights(stable, [1.2, 4.0, 1.0])
        stable.setRowCount(len(sched))
        for i, s_ in enumerate(sched):
            for col, txt in enumerate(s_):
                stable.setItem(i, col, QTableWidgetItem(txt))
        if not sched:
            stable.setRowCount(1)
            stable.setSpan(0, 0, 1, 3)
            item = QTableWidgetItem("Nothing scheduled.")
            item.setTextAlignment(Qt.AlignCenter)
            stable.setItem(0, 0, item)
        self._team_body_layout.addWidget(stable)
        # Lane6: the weighted fit ran before the scroll host gave
        # the tables their full width (columns summed to ~660px in
        # a 1,440px column on first frame); refit once layout has
        # settled, same weights.
        QTimer.singleShot(0, lambda: (
            fit_table_weights(rtable,
                              [3.4, 0.7, 0.6, 0.7, 0.7, 0.7, 0.7, 0.8]),
            fit_table_weights(stable, [1.2, 4.0, 1.0])))

    # --- Prospects ------------------------------------------------------
    def _make_prospects_page(self):
        scroll, _inner, layout = self._scroll_host()
        self._prospects_layout = layout
        return scroll

    def _load_prospects(self):
        import ahl_system as _ahl
        league = _league(self.game)
        layout = self._prospects_layout
        self._clear_layout(layout)
        # The NHL clubs hold the farm rosters; the farm clubs are shells.
        skaters = list(_ahl.top_skaters(league, limit=40))
        goalies = list(_ahl.top_goalies(league, limit=12))
        hot = list(_ahl.cooking(league, limit=5))
        club = user_team(self.game)
        kids = list(getattr(club, "ahl_roster", None) or [])

        def points(led):
            return led.goals + led.assists
        best = max((p for p in kids if getattr(p, "ahl_stats", None)
                    and points(p.ahl_stats)), default=None,
                   key=lambda p: points(p.ahl_stats))
        if hot:
            layout.addWidget(soul_hero(
                "AHL Prospects",
                f"{_pname(hot[0][0])} of {hot[0][1]} is the hottest hand on "
                "the farm.", [
                    ("Scoring leader", f"{_pname(skaters[0][0])}, "
                     f"{points(skaters[0][2])} points"),
                    ("Best in net", _pname(goalies[0][0])
                     if goalies else "—"),
                    ("Your best", f"{_pname(best)}, "
                     f"{points(best.ahl_stats)} points"
                     if best is not None else "—")], self._accent()))
            cards = QHBoxLayout()
            cards.setSpacing(10)
            for p, farm, led, ppg in hot:
                cards.addWidget(self._hot_card(p, farm, led, ppg,
                                               p in kids), 1)
            layout.addLayout(cards)
            self._prospect_section(
                layout, "Top scorers",
                ["#", "Player", "Team", "Pos", "Age", "GP", "G", "A",
                 "PTS", "PPG"],
                [(str(i), p, farm, _pos_str(p), str(p.age),
                  str(led.games_played), str(led.goals), str(led.assists),
                  str(points(led)),
                  f"{points(led) / max(1, led.games_played):.2f}")
                 for i, (p, farm, led) in enumerate(skaters, 1)])
            self._prospect_section(
                layout, "Top goalies",
                ["#", "Player", "Team", "GP", "W", "GAA", "SV%"],
                [(str(i), p, farm, str(led.games_played), str(led.wins),
                  f"{led.goals_against_avg or 0:.2f}",
                  f"{led.save_percentage or 0:.3f}")
                 for i, (p, farm, led) in enumerate(goalies, 1)])
            return
        pool = sorted(_ahl._farm_rows(league), reverse=True,
                      key=lambda r: _shown_ovr(r[1], club))
        from native_ui.team_colors import abbr
        layout.addWidget(soul_hero(
            "AHL Prospects",
            "The farm season has not started. These are the men to watch "
            "when it does.",
            [("Men on the farm", len(pool)), ("Yours", len(kids))],
            self._accent()))
        layout.addWidget(self._people(
            "Best on the farm", [(p, f"{abbr(farm)}·age {p.age}")
                                 for farm, p in pool[:12]]))
        layout.addStretch(1)

    def _hot_card(self, p, farm, led, ppg, ours):
        box, lay = tile()
        box.setCursor(Qt.PointingHandCursor)
        box.mousePressEvent = left_click(lambda q=p: self._open_player(q))
        face = QLabel()
        pic = portrait(p, 96, ring=self._accent() if ours else None)
        if pic is not None:
            face.setPixmap(pic)
        face.setAlignment(Qt.AlignCenter)
        lay.addWidget(face)
        for words, tone, px, weight in (
                (_pname(p), "text_strong", 14, 700),
                (f"{_pos_str(p)}, {p.age}, {farm}", "muted", 12, 400),
                (f"{led.goals + led.assists} points in "
                 f"{led.games_played}", "text_soft", 13, 400),
                (f"{ppg:.2f} a game", "good", 13, 700)):
            lab = text(words, tone, px, weight)
            lab.setAlignment(Qt.AlignCenter)
            lay.addWidget(lab)
        return box

    def _prospect_section(self, layout, title, headers, rows):
        h = QLabel(title)
        h.setObjectName("section-subheader")
        layout.addWidget(h)
        t = QTableWidget()
        t.setColumnCount(len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setSortingEnabled(True)
        t.verticalHeader().setVisible(False)
        t.setAlternatingRowColors(True)
        fit_table_weights(t, [0.45, 3.4] + [
            2.4 if h == "Team" else 0.9 for h in headers[2:]])
        t.setSortingEnabled(False)
        from .base import fill_people_table
        fill_people_table(t, rows)
        t.setSortingEnabled(True)
        layout.addWidget(t)

    # ------------------------------------------------------------------
    def _on_tab_changed(self, idx):
        name = ["standings", "scores", "calder", "team", "prospects"][idx]
        if name not in self._loaded:
            self._loaded[name] = True
            self._load_tab(name)

    def _load_tab(self, name):
        loaders = {
            "standings": self._load_standings,
            "scores": self._load_scores,
            "calder": self._load_calder,
            "team": lambda: self._load_team_tab(init=True),
            "prospects": self._load_prospects,
        }
        try:
            loaders[name]()
        except Exception as e:
            print(f"[ahl] {name} tab failed: {e}")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        for t in self.findChildren(QTableWidget):
            ws = getattr(t, "_lane1_weights", None)
            if ws and t.isVisible():
                fit_table_weights(t, ws)

    def refresh(self):
        idx = self._tabs.currentIndex()
        name = ["standings", "scores", "calder", "team", "prospects"][idx]
        # Every tab is stale now; the others reload when opened.
        self._loaded.clear()
        self._loaded[name] = True
        self._load_tab(name)
