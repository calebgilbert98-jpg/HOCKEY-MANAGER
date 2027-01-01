"""Almanac: the league's permanent record, browsable season by season.

Audit finding (PREPC 2026-12-25): history core present+wired, but the
archived season payload (standings snapshot + leaders, written by
GameManager._record_season_to_history -> LeagueHistory.record_season)
had no surface, the History Records tab showed only counts, and there
was no career page. This screen surfaces exactly that production data:

- Season: champion/final/Presidents'/Conn Smythe, every award, final
  32-club standings, top scorers / goal scorers / goalies.
- Champions roll: every completed season in one table.
- Record Book: actual franchise record holders (seeded real NHL
  history on a fresh career, then simmed seasons fold in at season end).
- Career: search any player (active or Hall of Fame) for season-by-
  season lines, career totals, awards and Cups.

Read-only. Data: league_history.LeagueHistory (saved in the career).
"""
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QTabWidget,
    QPushButton, QLineEdit, QListWidget, QListWidgetItem, QSplitter,
)
from PySide6.QtCore import Qt, QTimer

from ..safe import safe_call
from .base import (BaseScreen, _gm, clear_layout, make_tiles,
                   make_section_header, soul_hero, team_accent)
from .depth_common import (history_of, all_players, pos_label, make_table,
                           fill_table, user_team_of)

_RECORD_STORES = [
    ("Skater — Career", "career_records"),
    ("Skater — Single Season", "season_records"),
    ("Goalie — Career", "goalie_career_records"),
    ("Goalie — Single Season", "goalie_season_records"),
    ("Team — Single Season", "team_season_records"),
]
_CAT_LABEL = {
    "games": "Games", "goals": "Goals", "assists": "Assists",
    "points": "Points", "pim": "Penalty minutes", "shots": "Shots",
    "wins": "Wins", "shutouts": "Shutouts", "saves": "Saves",
    "save_pct": "Save %", "goals_for": "Goals for",
    "goals_against": "Fewest goals against",
    "goal_differential": "Goal differential",
}


def _fmt_val(cat, v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return str(v)
    if cat == "save_pct":
        return f"{v:.3f}".lstrip("0")
    return f"{int(v):,}" if v == int(v) else f"{v:.1f}"


class AlmanacScreen(BaseScreen):
    title = "Almanac"

    def _build_body(self):
        self._hero = QVBoxLayout()
        self._hero.setContentsMargins(0, 0, 0, 0)
        self._layout.addLayout(self._hero)
        self._tabs = QTabWidget()
        self._tabs.setToolTip(
            "Season pages, champions roll, franchise record book and "
            "player career pages — all from the career's saved history.")
        self._build_season_tab()
        self._build_roll_tab()
        self._build_records_tab()
        self._build_career_tab()
        self._layout.addWidget(self._tabs, 1)
        # Beta9 perf: show_screen refreshes on construct.

    # -- Season ---------------------------------------------------------
    def _build_season_tab(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(7)
        ctl = QHBoxLayout()
        ctl.setSpacing(8)
        season_lab = QLabel("Season")
        season_lab.setObjectName("caption")
        ctl.addWidget(season_lab)
        self.season_combo = QComboBox()
        self.season_combo.setToolTip(
            "Completed seasons archived at season end. The current "
            "season joins the almanac when the Cup is decided.")
        self.season_combo.currentIndexChanged.connect(
            lambda _i: self._load_season())
        ctl.addWidget(self.season_combo)
        # Beta11 lane L: replay this season's Wrapped cards.
        # Beta14 lane D gating: enabled only for a completed,
        # archived season the user's club actually played -- never
        # for the season in progress (see _sync_wrapped_btn).
        self.wrapped_btn = QPushButton("▶ Season Wrapped")
        self.wrapped_btn.setEnabled(False)
        self.wrapped_btn.clicked.connect(self._open_wrapped)
        ctl.addWidget(self.wrapped_btn)
        self.season_note = QLabel("")
        self.season_note.setWordWrap(True)
        ctl.addWidget(self.season_note, 1)
        lay.addLayout(ctl)
        self.season_tiles_host = QVBoxLayout()
        lay.addLayout(self.season_tiles_host)
        cols = QHBoxLayout()
        left = QVBoxLayout()
        left.setSpacing(6)
        left.addWidget(make_section_header("Awards", "caption"))
        self.awards_table = make_table(
            ["Award", "Winner"], stretch_col=1,
            tooltip="Award winners archived for this season.")
        left.addWidget(self.awards_table, 1)
        left.addWidget(make_section_header("Top scorers", "caption"))
        self.scorers_table = make_table(
            ["Player", "Team", "GP", "G", "A", "PTS"], stretch_col=0)
        self.scorers_table.cellDoubleClicked.connect(
            lambda r, _c: self._career_from_table(self.scorers_table, r))
        left.addWidget(self.scorers_table, 1)
        right = QVBoxLayout()
        right.setSpacing(6)
        right.addWidget(make_section_header("Final standings",
                                            "caption"))
        self.standings_table = make_table(
            ["#", "Team", "W", "L", "OTL", "PTS"], stretch_col=1)
        right.addWidget(self.standings_table, 1)
        right.addWidget(make_section_header("Top goalies", "caption"))
        self.goalies_table = make_table(
            ["Player", "Team", "GP", "SV%", "GAA", "W", "SO"],
            stretch_col=0)
        right.addWidget(self.goalies_table, 1)
        cols.addLayout(left, 1)
        cols.addLayout(right, 1)
        self.season_tables = QWidget()
        cols.setContentsMargins(0, 0, 0, 0)
        self.season_tables.setLayout(cols)
        lay.addWidget(self.season_tables, 1)
        self.season_gap = QWidget()
        lay.addWidget(self.season_gap, 1)
        self._tabs.addTab(page, "Season")

    def _sync_wrapped_btn(self):
        """Wrapped replay only for past completed seasons."""
        year = self.season_combo.currentData()
        ok = False
        if year is not None:
            try:
                from native_ui.screens.season_wrapped import \
                    is_wrapped_year
                ok = is_wrapped_year(self.game, year)
            except Exception:
                ok = False
        self.wrapped_btn.setEnabled(ok)
        self.wrapped_btn.setToolTip(
            "Replay the shareable end-of-season card sequence for "
            "the selected season." if ok else
            "Season Wrapped unlocks at the end of the season — "
            "pick a completed season to replay its cards.")
        return ok

    def _open_wrapped(self):
        if not self._sync_wrapped_btn():
            return
        year = self.season_combo.currentData()
        mw = getattr(self, "main_window", None)
        if mw is None or not hasattr(mw, "show_screen"):
            return
        mw.show_screen("season_wrapped")
        try:
            scroll = mw._screens.get("season_wrapped")
            inner = scroll.widget() if hasattr(scroll, "widget") \
                else scroll
            if inner is not None and hasattr(inner, "set_year") \
                    and year is not None:
                inner.set_year(year)
        except Exception as e:
            print(f"[almanac] wrapped replay failed: {e}")

    def _seasons(self):
        hist = history_of(self.game)
        seasons = list(getattr(hist, "seasons", None) or []) if hist else []
        return hist, sorted(
            [s for s in seasons if isinstance(s, dict)],
            key=lambda s: s.get("year") or 0, reverse=True)

    def _load_season(self):
        self._sync_wrapped_btn()
        _hist, seasons = self._seasons()
        year = self.season_combo.currentData()
        season = next((s for s in seasons if s.get("year") == year), None)
        self.season_tables.setVisible(season is not None)
        self.season_gap.setVisible(season is None)
        # clear tiles
        clear_layout(self.season_tiles_host)
        if season is None:
            self.season_note.setText(
                "No completed seasons yet. Champions, awards, final "
                "standings and leaders are archived automatically at "
                "season end — the Record Book and Career tabs already "
                "have data today.")
            for t in (self.awards_table, self.scorers_table,
                      self.standings_table, self.goalies_table):
                fill_table(t, [])
            return
        self.season_note.setText(
            "Double-click a scorer to open his career page.")
        final = ""
        if season.get("runner_up"):
            final = f"def. {season['runner_up']}"
            if season.get("series_score"):
                final += f" {season['series_score']}"
        leaders = season.get("leaders") or {}
        self.season_tiles_host.addLayout(make_tiles([
            ("Stanley Cup", season.get("champion") or "—"),
            ("Final", final or "—"),
            ("Presidents' Trophy", season.get("presidents_trophy") or "—"),
            ("Conn Smythe", season.get("conn_smythe") or "—"),
            ("Goals / game", leaders.get("goals_per_game", "—")),
            ("League SV%", leaders.get("avg_save_pct", "—")),
        ]))
        awards = dict(season.get("awards") or {})
        fill_table(self.awards_table,
                   [[k, v] for k, v in sorted(awards.items())])
        fill_table(self.scorers_table, [
            [r.get("name", "?"), r.get("team", ""), r.get("GP", ""),
             r.get("G", ""), r.get("A", ""), r.get("PTS", "")]
            for r in leaders.get("top_scorers") or []])
        fill_table(self.standings_table, [
            [r.get("rank", i + 1), r.get("team", ""), r.get("w", ""),
             r.get("l", ""), r.get("otl", ""), r.get("pts", "")]
            for i, r in enumerate(season.get("standings") or [])])
        fill_table(self.goalies_table, [
            [r.get("name", "?"), r.get("team", ""), r.get("GP", ""),
             r.get("SV%", ""), r.get("GAA", ""), r.get("W", ""),
             r.get("SO", "")]
            for r in leaders.get("top_goalies") or []])

    # -- Champions roll ---------------------------------------------------
    def _build_roll_tab(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(7)
        self.roll_table = make_table(
            ["Season", "Champion", "Runner-up", "Final",
             "Presidents' Trophy", "Conn Smythe", "Art Ross"],
            stretch_col=1,
            tooltip="Every completed season in this career.")
        self.roll_table.cellDoubleClicked.connect(self._roll_open)
        lay.addWidget(self.roll_table, 1)
        lay.addWidget(QLabel(
            "Double-click a season to open its full almanac page."))
        self._tabs.addTab(page, "Champions Roll")

    def _roll_open(self, row, _col):
        item = self.roll_table.item(row, 0)
        if item is None:
            return
        idx = self.season_combo.findData(item.data(Qt.UserRole))
        if idx >= 0:
            self.season_combo.setCurrentIndex(idx)
            self._tabs.setCurrentIndex(0)

    def _load_roll(self):
        _hist, seasons = self._seasons()
        rows = []
        for s in seasons:
            awards = s.get("awards") or {}
            ross = next((v for k, v in awards.items()
                         if "ross" in str(k).lower()), "")
            rows.append([s.get("year", ""), s.get("champion") or "—",
                         s.get("runner_up") or "—",
                         s.get("series_score") or "—",
                         s.get("presidents_trophy") or "—",
                         s.get("conn_smythe") or "—", ross])
        fill_table(self.roll_table, rows)
        for i, s in enumerate(seasons):
            item = self.roll_table.item(i, 0)
            if item:
                item.setData(Qt.UserRole, s.get("year"))

    # -- Record book ------------------------------------------------------
    def _build_records_tab(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(7)
        ctl = QHBoxLayout()
        ctl.setSpacing(8)
        fr_lab = QLabel("Franchise")
        fr_lab.setObjectName("caption")
        ctl.addWidget(fr_lab)
        self.records_team = QComboBox()
        self.records_team.setToolTip(
            "Franchise record holders. Seeded with real NHL history; "
            "your simmed seasons break records from there.")
        self.records_team.currentIndexChanged.connect(
            lambda _i: self._load_records())
        ctl.addWidget(self.records_team)
        self.records_note = QLabel("")
        ctl.addWidget(self.records_note, 1)
        lay.addLayout(ctl)
        self.records_table = make_table(
            ["Record", "Holder", "Value", "Season"], stretch_col=1)
        lay.addWidget(self.records_table, 1)
        self._tabs.addTab(page, "Record Book")

    def _load_records(self):
        hist = history_of(self.game)
        fr = getattr(hist, "franchise_records", None) if hist else None
        team = self.records_team.currentData() or ""
        rows = []
        if fr is not None and team:
            for label, attr in _RECORD_STORES:
                store = (getattr(fr, attr, None) or {}).get(team) or {}
                for cat, rec in store.items():
                    if not isinstance(rec, dict):
                        continue
                    rows.append([
                        f"{label} — {_CAT_LABEL.get(cat, cat)}",
                        rec.get("player", team),
                        _fmt_val(cat, rec.get("value")),
                        rec.get("season") or "—"])
            streak = (getattr(fr, "streaks", None) or {}).get(team) or {}
            for kind, rec in streak.items():
                if isinstance(rec, dict):
                    rows.append([f"Streak — longest {kind} streak", team,
                                 rec.get("length", ""),
                                 rec.get("season") or "—"])
        book = getattr(getattr(_gm(self.game), "league", None),
                       "history_engine", None) or {}
        for mark in reversed(book.get("landmarks") or []):
            rows.append([f"Milestone — {mark['kind'].replace('_', ' ')}",
                         mark["subject"], mark.get("detail") or "—",
                         str(mark.get("season") or "—")])
        from accolades import ACCOLADE_LABELS
        for award in sorted(book.get("award_history") or {}):
            import history_engine
            for top in history_engine.most_award_wins(book, award)[:1]:
                if top["wins"] > 1:
                    rows.append([
                        "Most wins — " + ACCOLADE_LABELS.get(award, award),
                        top["winner"], top["wins"],
                        str(top["seasons"][-1])])
        fill_table(self.records_table, rows)
        self.records_note.setText(
            f"{len(rows)} records on file for {team}." if rows else
            "No records on file for this franchise yet.")

    # -- Career -----------------------------------------------------------
    def _build_career_tab(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(7)
        ctl = QHBoxLayout()
        self.career_search = QLineEdit()
        self.career_search.setPlaceholderText(
            "Search any player — active or Hall of Fame…")
        self.career_search.setToolTip(
            "Type part of a name, then click a result for his "
            "season-by-season career page.")
        self._search_wait = QTimer(self)
        self._search_wait.setSingleShot(True)
        self._search_wait.setInterval(150)
        self._search_wait.timeout.connect(self._load_career_results)
        self.career_search.textChanged.connect(
            lambda _t: self._search_wait.start())
        ctl.addWidget(self.career_search, 1)
        lay.addLayout(ctl)
        split = QSplitter(Qt.Horizontal)
        self.career_results = QListWidget()
        self.career_results.currentItemChanged.connect(
            lambda cur, _prev: self._show_career(cur))
        split.addWidget(self.career_results)
        right = QWidget()
        rlay = QVBoxLayout(right)
        self.career_head = QLabel("Pick a player.")
        self.career_head.setWordWrap(True)
        rlay.addWidget(self.career_head)
        self.career_table = make_table(
            ["Season", "Team", "GP", "G", "A", "PTS", "W", "SO"],
            stretch_col=1)
        rlay.addWidget(self.career_table, 1)
        split.addWidget(right)
        split.setStretchFactor(1, 2)
        lay.addWidget(split, 1)
        self._tabs.addTab(page, "Career")

    _pool_cache = None

    def _career_pool(self):
        pool = []
        for p, team in all_players(self.game):
            pool.append((getattr(p, "full_name", "?"), team, p, None))
        hist = history_of(self.game)
        for h in list(getattr(hist, "hall_of_fame", None) or []) if hist \
                else []:
            if isinstance(h, dict):
                pool.append((h.get("name", "?"), "Hall of Fame", None, h))
        return pool

    def _load_career_results(self):
        q = self.career_search.text().strip().lower()
        self.career_results.clear()
        # Typing on reads the list again only when the screen does.
        pool = self._pool_cache if q else None
        if pool is None:
            pool = self._pool_cache = self._career_pool()
        if q:
            pool = [r for r in pool if q in str(r[0]).lower()]
            pool.sort(key=lambda r: (str(r[0]).lower() != q,
                                     not str(r[0]).lower().startswith(q)))
        else:
            # Default: your club's best, so the tab is never a blank shell.
            team = user_team_of(self.game)
            mine = [r for r in pool
                    if team is not None
                    and r[1] == getattr(team, "team_name", "")]
            pool = mine or pool[:40]
        for name, team, player, hof in pool[:120]:
            item = QListWidgetItem(f"{name}  ·  {team}")
            item.setData(Qt.UserRole, (name, team))
            item._player = player
            item._hof = hof
            self.career_results.addItem(item)
        if self.career_results.count():
            self.career_results.setCurrentRow(0)

    def _career_from_table(self, table, row):
        item = table.item(row, 0)
        if item:
            self._tabs.setCurrentIndex(3)
            self.career_search.setText(item.text())

    def _show_career(self, item):
        if item is None:
            return
        player = getattr(item, "_player", None)
        hof = getattr(item, "_hof", None)
        if hof is not None:
            self.career_head.setText(
                f"{hof.get('name', '?')} — Hall of Fame, inducted "
                f"{hof.get('year_inducted', '?')} · "
                f"{hof.get('games', 0)} GP, {hof.get('goals', 0)} G, "
                f"{hof.get('assists', 0)} A, {hof.get('points', 0)} PTS"
                + (f" · {hof.get('cups')}× Stanley Cup"
                   if hof.get("cups") else "")
                + (" · " + ", ".join(str(a) for a in hof.get("awards") or [])
                   if hof.get("awards") else ""))
            fill_table(self.career_table, [])
            return
        if player is None:
            return
        try:
            from league_history import career_totals
            totals = career_totals(player)
        except Exception:
            totals = {}
        from league_history import awards_of
        awards = safe_call(lambda: awards_of(player), [],
                           context="almanac/awards") or []
        cups = getattr(player, "stanley_cups", 0) or 0
        self.career_head.setText(
            f"{getattr(player, 'full_name', '?')} ({pos_label(player)}) · "
            f"Career: {int(totals.get('games_played', 0))} GP, "
            f"{int(totals.get('goals', 0))} G, "
            f"{int(totals.get('assists', 0))} A, "
            f"{int(totals.get('points', 0))} PTS"
            + (f", {int(totals.get('wins', 0))} W" if totals.get("wins")
               else "")
            + (f" · {cups}× Stanley Cup" if cups else "")
            + (" · " + ", ".join(str(a) for a in awards) if awards else ""))
        rows = []
        for s in getattr(player, "season_history", None) or []:
            if not isinstance(s, dict):
                continue
            rows.append([s.get("season", ""), s.get("team", ""),
                         s.get("gp", ""), s.get("g", ""), s.get("a", ""),
                         (s.get("g", 0) or 0) + (s.get("a", 0) or 0),
                         s.get("w", ""), s.get("so", "")])
        st = getattr(player, "stats", None)
        if st is not None and (getattr(st, "games_played", 0) or 0):
            rows.append(["Current", getattr(player, "team_name", ""),
                         getattr(st, "games_played", 0),
                         getattr(st, "goals", 0),
                         getattr(st, "assists", 0),
                         (getattr(st, "goals", 0) or 0)
                         + (getattr(st, "assists", 0) or 0),
                         getattr(st, "wins", 0) or "",
                         getattr(st, "shutouts", 0) or ""])
        fill_table(self.career_table, rows)
        if not rows:
            self.career_head.setText(
                self.career_head.text()
                + "  No season lines yet — they archive each season end.")

    def refresh(self):
        _hist, seasons = self._seasons()
        cur = self.season_combo.currentData()
        self.season_combo.blockSignals(True)
        self.season_combo.clear()
        for s in seasons:
            y = s.get("year")
            self.season_combo.addItem(
                f"{y}–{str(y + 1)[-2:]}" if isinstance(y, int) else str(y),
                y)
        if cur is not None:
            idx = self.season_combo.findData(cur)
            if idx >= 0:
                self.season_combo.setCurrentIndex(idx)
        self.season_combo.blockSignals(False)
        # Record-book franchises: seeded book + current NHL clubs.
        hist = history_of(self.game)
        fr = getattr(hist, "franchise_records", None) if hist else None
        names = set()
        if fr is not None:
            for _label, attr in _RECORD_STORES:
                names.update((getattr(fr, attr, None) or {}).keys())
        cur_team = self.records_team.currentData()
        self.records_team.blockSignals(True)
        self.records_team.clear()
        for n in sorted(names):
            self.records_team.addItem(n, n)
        team = user_team_of(self.game)
        want = cur_team or getattr(team, "team_name", None)
        if want:
            idx = self.records_team.findData(want)
            if idx >= 0:
                self.records_team.setCurrentIndex(idx)
        self.records_team.blockSignals(False)
        clear_layout(self._hero)
        _latest = seasons[0] if seasons else {}
        _hof = list(getattr(hist, "hall_of_fame", None) or []) \
            if hist else []
        self._hero.addWidget(soul_hero(
            "Almanac — the permanent record",
            "Every completed season, champion, award and franchise "
            "record in this career. The current season joins when "
            "the Cup is decided; the Record Book and Career tabs "
            "already have data today.",
            [("Seasons archived", len(seasons)),
             ("Latest champion", _latest.get("champion") or "—"),
             ("Record-book franchises", len(names)),
             ("Hall of Fame", len(_hof))],
            team_accent(self.game)))
        self._load_season()
        self._load_roll()
        self._load_records()
        self._pool_cache = None
        self._load_career_results()
