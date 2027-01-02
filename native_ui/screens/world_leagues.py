# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""World Leagues: the table, results, playoffs, players and champions of
every league that runs alongside the user's own.

Read-only but for the detail picker, which is the same setting as
Settings > Simulation. Data: pipeline_leagues.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QTabWidget,
                               QVBoxLayout, QWidget)

from mp_routes import is_mp_client

from ..theme import style_text
from .base import BaseScreen, _gm, clear_layout, player_pos, soul_hero
from .depth_common import fill_table, make_table


class WorldLeaguesScreen(BaseScreen):
    title = "World Leagues"

    def _build_body(self):
        from world_leagues import GROUPS
        self._hero = QVBoxLayout()
        self._hero.setContentsMargins(0, 0, 0, 0)
        self._layout.addLayout(self._hero)
        bar = QHBoxLayout()
        self.league_combo = QComboBox()
        self.league_combo.setMaxVisibleItems(24)
        for heading, codes in GROUPS:
            self.league_combo.addItem(heading.upper())
            self.league_combo.model().item(
                self.league_combo.count() - 1).setEnabled(False)
            for code in codes:
                self.league_combo.addItem(code, code)
        self.league_combo.setCurrentIndex(self.league_combo.findData("OHL"))
        self.league_combo.currentIndexChanged.connect(
            lambda _i: self.refresh())
        bar.addWidget(QLabel("League"))
        bar.addWidget(self.league_combo, 2)
        self.detail_combo = QComboBox()
        from sim_detail_levels import PROSPECT_LEVELS, prospect_picker_label
        for value, _label, _what, _speed in PROSPECT_LEVELS:
            self.detail_combo.addItem(prospect_picker_label(value), value)
        self.detail_combo.activated.connect(lambda _i: self._set_detail())
        bar.addWidget(QLabel("Detail"))
        bar.addWidget(self.detail_combo, 2)
        bar.addStretch(1)
        self._layout.addLayout(bar)

        self._tabs = QTabWidget()
        self.table = make_table(
            ["#", "Club", "GP", "W", "OTW", "OTL", "L", "PTS", "GF", "GA",
             "+/-", "Streak"])
        self._add_tab("Table", self.table)
        self.skaters = make_table(
            ["Player", "Pos", "Age", "Club", "NHL rights", "GP", "G", "A",
             "PTS"])
        self.goalies = make_table(
            ["Player", "Age", "Club", "NHL rights", "GP", "W", "L", "SV%",
             "SO"])
        for table in (self.skaters, self.goalies):
            table.cellDoubleClicked.connect(
                lambda row, _c, t=table: self._open_player(t, row))
        self._add_tab("Skaters", self.skaters)
        self._add_tab("Goalies", self.goalies)
        self.games = make_table(["Date", "Home", "Score", "Away", ""])
        self.games_note = self._add_tab("Results and Fixtures", self.games)
        self.playoffs = make_table(["Round", "Home", "Series", "Away"])
        self.playoffs_note = self._add_tab("Playoffs", self.playoffs)
        self.honours = make_table(["Season", "Honour", "Winner", "Club"])
        self.honours_note = self._add_tab("Champions and Awards",
                                          self.honours)
        self._layout.addWidget(self._tabs, 1)

    def _add_tab(self, label, table):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(10, 8, 10, 8)
        note = QLabel("")
        note.setWordWrap(True)
        style_text(note, "muted", 13)
        note.hide()
        lay.addWidget(note)
        lay.addWidget(table, 1)
        self._tabs.addTab(page, label)
        return note

    # -- data -------------------------------------------------------------
    def _league(self):
        return getattr(_gm(self.game), "league", None)

    def code(self):
        return self.league_combo.currentData() or "OHL"

    def refresh(self):
        import managed_leagues
        import pipeline_leagues as plg
        from world_leagues import country_of
        league = self._league()
        if league is None:
            return
        code = self.code()
        for i in range(self.league_combo.count()):
            value = self.league_combo.itemData(i)
            if value:
                name = plg.league_name(league, value)
                self.league_combo.setItemText(i, name)
        data = plg.tables_data(league, code, app=_gm(self.game))[
            "leagues"][code]
        detail = data["detail"]
        real = managed_leagues.is_real(league, code)
        if real:
            view = managed_leagues.season_view(league, code)
            data, detail = {**data, **view}, "enhanced"
        self.detail_combo.setCurrentIndex(self.detail_combo.findData(detail))
        host = not is_mp_client(self.game)
        self.detail_combo.setEnabled(host and not real)
        self.detail_combo.setToolTip(
            "This league's clubs are in your career and play every game. "
            "Set its detail on the Settings page." if real else
            "" if host else "The host of this league sets its detail.")
        standings = data["standings"]
        leader = standings[0] if standings and standings[0]["gp"] else None
        champion = next((r["full"] for r in standings
                         if r["champion"]), None)
        spec = plg.LEAGUES[code]
        players = data["players"] if real \
            else plg.league_players(league, code)
        clear_layout(self._hero)
        self._hero.addWidget(soul_hero(
            data["name"],
            f"{country_of(code)}. {len(spec['clubs'])} clubs, "
            f"{spec['games']} games, playing for the {data['trophy']}.",
            [("Champions" if champion else "Leaders",
              champion or (leader["full"] if leader else "Not started")),
             ("Players followed", len(players)),
             ("With NHL rights held",
              sum(1 for r in players if r["nhl_team"]))]))
        fill_table(self.table, [
            [r["rank"], r["full"], r["gp"], r["w"], r["otw"], r["otl"],
             r["l"], r["pts"], r["gf"], r["ga"], f"{r['gd']:+d}",
             r["streak"] or "—"] for r in standings])
        self._fill_players(players)
        self._fill_games(data, detail)
        self._fill_playoffs(data, detail, champion)
        rows = [h for h in plg.champions_history(league, 5000)
                if h["league"] == code]
        fill_table(self.honours, [
            [f"{h['season']}-{(h['season'] + 1) % 100:02d}", h["label"],
             h.get("player") or h["club_name"], h["club_name"]]
            for h in rows])
        self._say(self.honours_note, "" if rows else
                  "The first champions go here when this season ends.")

    def _fill_players(self, players):
        def who(row):
            p = row["player"]
            return (p, getattr(p, "age", ""), row["club"],
                    row["nhl_team"] or "—")
        skaters, goalies = [], []
        for row in players:
            p, age, club, rights = who(row)
            line = row["line"]
            gp = int(line.get("gp", 0) or 0)
            if row["goalie"]:
                shots = int(line.get("sa", 0) or 0)
                pct = f"{line.get('sv', 0) / shots:.3f}".lstrip("0") \
                    if shots else "—"
                goalies.append([p, age, club, rights, gp, line.get("w", 0),
                                line.get("l", 0), pct, line.get("so", 0)])
            else:
                skaters.append([p, player_pos(p), age, club, rights, gp,
                                line.get("g", 0), line.get("a", 0),
                                line.get("pts", 0)])
        goalies.sort(key=lambda r: (-int(r[5] or 0), -int(r[4] or 0)))
        fill_table(self.skaters, skaters[:200])
        fill_table(self.goalies, goalies[:60])

    def _fill_games(self, data, detail):
        rows = [[g["date"], g["home_name"], "", g["away_name"], "To play"]
                for g in reversed(data["upcoming"])]
        rows += [[g["date"], g["home_name"], g["score"], g["away_name"],
                  "Playoffs" if g["playoff"] else ""]
                 for g in data["recent"]]
        fill_table(self.games, rows)
        self._say(self.games_note, self._needs_enhanced(detail))

    def _fill_playoffs(self, data, detail, champion):
        bracket = data["bracket"] or {}
        rows = [[rnd["name"], s["home_name"], f"{s['hw']}-{s['aw']}",
                 s["away_name"]]
                for rnd in reversed(bracket.get("rounds") or [])
                for s in rnd["series"]]
        fill_table(self.playoffs, rows)
        note = self._needs_enhanced(detail)
        if note and champion:
            note = f"{champion} won the {data['trophy']}. {note}"
        elif not note and not rows:
            note = "The playoffs start when the regular season ends."
        self._say(self.playoffs_note, note)

    @staticmethod
    def _needs_enhanced(detail):
        return "" if detail == "enhanced" else (
            "This league isn't played game by game. Set its detail to "
            "Enhanced to get results, fixtures and a playoff bracket.")

    @staticmethod
    def _say(label, text):
        label.setText(text)
        label.setVisible(bool(text))

    # -- actions ----------------------------------------------------------
    def _set_detail(self):
        gm = _gm(self.game)
        value = self.detail_combo.currentData()
        if value and not is_mp_client(self.game):
            gm.sim_detail = {**(getattr(gm, "sim_detail", None) or {}),
                             self.code(): value}
        self.refresh()

    def _open_player(self, table, row):
        item = table.item(row, 0)
        player = item.data(Qt.UserRole + 9) if item else None
        if player is not None:
            self.main_window.show_player(player)
