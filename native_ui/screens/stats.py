"""Stats Center screen: NHL leaders, AHL, franchise records, NHL records,
xG analytics.

Native port of web_ui/templates/stats.html +
web_ui/screens/stats.py + web_ui/static/js/stats.js. Calls the game object
DIRECTLY -- no Flask/HTTP, no JSON.

Top tabs (5) x leader sub-tabs (7) x NHL-record sub-tabs (6).
All data is real: league rosters, ahl_system/ahl_league, league_history,
record_manager, advanced_metrics, awards_race.
"""

from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
    QHeaderView, QMessageBox, QPushButton, QScrollArea, QSpinBox,
    QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)
from PySide6.QtCore import QEvent, QObject, Qt, QTimer

from .base import (BaseScreen, SortItem, clear_layout, soul_hero,
                   people_panel, team_accent, user_team)
from .spice import (apply_table_spice, frac_colour, frac_word,
                    heatmap_panel, sparkline_panel)

from native_ui.safe import safe_call
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_text


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _resolve_gm(game):
    return safe_call(lambda: getattr(game, "game_manager", None), context="stats/get_game_manager") or game


def _league(game):
    return safe_call(lambda: _resolve_gm(game).league, context="stats/load_league")


_CLEAN_POS_CACHE = {}
_CLEAN_POS_FN = None


def _clean_position(pos):
    # Beta9 perf: this imported native_ui.utils on every call and
    # was called ~20k times per scoring refresh (filter + row build
    # for ~4,750 players). Position values are a tiny closed set.
    global _CLEAN_POS_FN
    raw = getattr(pos, "value", pos)
    key = str(raw or "?")
    hit = _CLEAN_POS_CACHE.get(key)
    if hit is not None:
        return hit
    if _CLEAN_POS_FN is None:
        try:
            from native_ui.utils import _clean_position as _cp
            _CLEAN_POS_FN = _cp
        except Exception:
            _CLEAN_POS_FN = False
    if _CLEAN_POS_FN:
        try:
            out = _CLEAN_POS_FN(pos)
        except Exception:
            out = key.strip()
    else:
        out = key.strip()
    if len(_CLEAN_POS_CACHE) > 64:
        _CLEAN_POS_CACHE.clear()
    _CLEAN_POS_CACHE[key] = out
    return out


_GOALIE_CACHE = {}


def _is_goalie(p):
    # Beta10 perf: called ~9k times per advanced refresh; position is
    # a tiny closed set, cache by its string form.
    try:
        pos = getattr(p, "primary_position", None)
        pname = getattr(pos, "name", None) or getattr(pos, "value", None) \
            or str(pos)
        key = str(pname)
        hit = _GOALIE_CACHE.get(key)
        if hit is None:
            from position_utils import is_goalie as _shared_is_goalie
            hit = _shared_is_goalie(p)
            if len(_GOALIE_CACHE) > 64:
                _GOALIE_CACHE.clear()
            _GOALIE_CACHE[key] = hit
        return hit
    except Exception:
        return False


def _ovr_key(p):
    """Overall for cache keys, so a changed rating refreshes the tables."""
    try:
        return int(float(p.overall_rating()) * 1000)
    except Exception:
        return 0


def _pstat(p, field, default=0):
    """Authoritative season stat for a player.

    The sim writes season totals to p.stats (PlayerStats); the direct
    Player attributes (p.goals etc.) are legacy and never updated by the
    sim (see awards_race.py). Falls back to the direct attribute so
    non-Player objects and old saves still work.
    """
    st = getattr(p, "stats", None)
    if st is not None:
        v = getattr(st, field, None)
        if v is not None:
            return v
    return getattr(p, field, default)


def _pos_group(p):
    pos = _clean_position(getattr(p, "primary_position", ""))
    if pos.upper() == "G":
        return "G"
    if pos.upper() in ("LD", "RD", "D"):
        return "D"
    return "F"


def _leader_players(game):
    """All league (player, team_name) pairs."""
    league = _league(game)
    if league is None:
        return [], {}
    teams = safe_call(lambda: list(league.teams), [], context="stats/load_teams") or []
    pairs, team_map = [], {}
    for t in teams:
        try:
            tname = safe_call(lambda: t.team_name, "", context="stats/get_team_name")
            if tname:
                team_map[tname] = t
            for p in safe_call(lambda: list(t.roster), [], context="stats/load_roster") or []:
                pairs.append((p, tname))
        except Exception:
            continue
    return pairs, team_map


def _state_fingerprint(game):
    """Cheap exact-enough key for everything Stats renders.

    Beta10: retained-tab refresh rebuilt the visible tab from
    scratch (~200-600ms mid-season, 1.0-1.4s under beta9 lane
    contention) even when nothing had changed. One pass over league
    rosters (~5-10ms) sums every stat the screen displays, hashes
    (player, team) membership so trades invalidate, and folds in
    date, team records, champions/recent-record/shot-archive counts
    and the user club. Any displayed change moves the key; the only
    stale window is a same-key attribute edit that moves neither
    stats nor the overall sum (beta9 cache precedent)."""
    gm = _resolve_gm(game)
    league = _league(game)
    teams = []
    gp = gl = ast = sh = pm = pim = wn = so = sa = sv = gaa = ovr = 0
    member = 0
    if league is not None:
        for t in safe_call(lambda: list(league.teams), [],
                           context="stats/fp_teams") or []:
            tname = getattr(t, "team_name", "") or ""
            teams.append((tname, getattr(t, "wins", 0) or 0,
                          getattr(t, "losses", 0) or 0,
                          getattr(t, "ot_losses", 0) or 0,
                          getattr(t, "points", 0) or 0))
            th = hash(tname)
            for pl in getattr(t, "roster", None) or []:
                # Masked: an unmasked accumulator becomes a bignum
                # and the multiply goes quadratic (~90ms measured).
                member = ((member * 1000003) ^ (id(pl) + th)) \
                    & 0xFFFFFFFFFFFFFFFF
                st = getattr(pl, "stats", None)
                if st is not None:
                    gp += getattr(st, "games_played", 0) or 0
                    gl += getattr(st, "goals", 0) or 0
                    ast += getattr(st, "assists", 0) or 0
                    sh += getattr(st, "shots", 0) or 0
                    pm += getattr(st, "plus_minus", 0) or 0
                    pim += getattr(st, "penalties_in_minutes", 0) or 0
                    wn += getattr(st, "wins", 0) or 0
                    so += getattr(st, "shutouts", 0) or 0
                    sa += getattr(st, "shots_against", 0) or 0
                    sv += int((getattr(st, "save_percentage", 0)
                               or 0) * 1000)
                    gaa += int((getattr(st, "goals_against_avg", 0)
                                or 0) * 100)
                ovr += _ovr_key(pl)
    hist = getattr(gm, "league_history", None) or getattr(
        game, "league_history", None)
    champs = 0
    try:
        champs = len(hist.champions_list()) if hist is not None else 0
    except Exception:
        pass
    rm = getattr(gm, "record_manager", None)
    recent = len(getattr(rm, "recent_records", None) or [])
    store = getattr(gm, "shot_chart_store", None)
    shots = len(getattr(store, "games", None) or [])
    user = getattr(gm, "user_team", None)
    return (str(getattr(gm, "current_date", "")), tuple(teams),
            (gp, gl, ast, sh, pm, pim, wn, so, sa, sv, gaa, ovr),
            member, champs, recent, shots,
            getattr(user, "team_name", "") if user else "")


def _apply_leader_filters(pairs, pos="All", min_gp=0, team="All"):
    out = []
    for p, tname in pairs:
        try:
            if team != "All" and tname != team:
                continue
            if pos != "All" and _pos_group(p) != pos:
                continue
            if min_gp:
                gp = int(_pstat(p, "games_played") or 0)
                if gp < min_gp:
                    continue
            out.append((p, tname))
        except Exception:
            continue
    return out


def _leader_row(p, tname, extra=None, _gp=None, _goalie=None):
    # Beta10 perf: direct getattr instead of 3 safe_call lambdas per
    # row (~14k calls / advanced refresh); same fallbacks.
    try:
        pos = _clean_position(getattr(p, "primary_position", ""))
    except Exception:
        pos = "?"
    gp = _gp if _gp is not None else int(_pstat(p, "games_played") or 0)
    g = int(_pstat(p, "goals") or 0)
    a = int(_pstat(p, "assists") or 0)
    row = {
        "player": p,
        "id": str(getattr(p, "id", id(p))),
        "name": getattr(p, "full_name", "?") or "?",
        "team": tname, "pos": pos, "gp": gp, "g": g, "a": a,
        "pts": g + a,
        "ppg": round((g + a) / gp, 2) if gp else 0.0,
        "pm": int(_pstat(p, "plus_minus") or 0),
        "pim": int(_pstat(p, "penalty_minutes") or 0),
        "sog": int(_pstat(p, "shots") or getattr(p, "shots_on_goal", 0) or 0),
        "age": int(getattr(p, "age", 0) or 0),
        "is_goalie": _is_goalie(p) if _goalie is None else _goalie,
    }
    if row["is_goalie"]:
        row["w"] = int(_pstat(p, "wins") or 0)
        row["l"] = int(_pstat(p, "losses") or 0)
        row["sv_pct"] = round(float(_pstat(p, "save_percentage") or 0), 3)
        row["gaa"] = round(float(_pstat(p, "goals_against_avg") or 0), 2)
        row["so"] = int(_pstat(p, "shutouts") or 0)
        row["sa"] = int(_pstat(p, "shots_against") or 0)
    if extra:
        row.update(extra)
    return row


def _pill_row(values, current, on_change):
    box = QWidget()
    h = QHBoxLayout(box)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(6)
    group = QButtonGroup(box)
    group.setExclusive(True)
    for v in values:
        v, word = v if isinstance(v, tuple) else (v, v)
        b = QPushButton(word)
        b.setCheckable(True)
        b.setChecked(v == current)
        b.setObjectName("chip-btn")
        b.clicked.connect(lambda checked, _v=v: on_change(_v))
        group.addButton(b)
        h.addWidget(b)
    h.addStretch()
    return box


_MILESTONE_WATCH_SKATERS = [
    ('career_goals', 'goals', 'Goals', (100, 200, 300, 400, 500, 600, 700), 12),
    ('career_assists', 'assists', 'Assists', (200, 300, 400, 500, 600, 800, 1000), 12),
    ('career_points', 'points', 'Points', (500, 750, 1000, 1250, 1500), 18),
    ('career_games', 'games_played', 'Games Played', (500, 1000, 1500), 25),
]
_MILESTONE_WATCH_GOALIES = [
    ('career_wins', 'wins', 'Wins', (100, 200, 300), 8),
    ('career_shutouts', 'shutouts', 'Shutouts', (25, 50, 75, 100), 4),
    ('career_games_goalie', 'games_played', 'Games Played', (300, 500), 20),
]

_RECORD_LABELS = {
    "goals": "Goals", "assists": "Assists", "points": "Points",
    "games": "Games Played", "wins": "Wins", "shutouts": "Shutouts",
    "saves": "Saves", "save_pct": "Save %",
    "points_season": "Points", "wins_season": "Wins",
    "championships": "Stanley Cups",
}
_TEAM_RECORD_LABELS = {
    "wins": "Most Wins", "points": "Most Points", "goals_for": "Most Goals For",
    "goals_against": "Fewest Goals Against",
}

AWARDS = ["hart", "ted_lindsay", "art_ross", "rocket", "norris", "selke",
          "byng", "calder", "vezina", "jennings", "adams"]


_AWARD_SHORT = {
    "hart": "Hart", "ted_lindsay": "Ted Lindsay", "art_ross": "Art Ross",
    "rocket": "Rocket Richard", "norris": "Norris", "vezina": "Vezina",
    "calder": "Calder", "selke": "Selke", "byng": "Lady Byng",
    "adams": "Jack Adams", "jennings": "Jennings"}


def fit_table_weights(table, weights):
    """Fill the table viewport exactly, split by `weights`.

    Tour-2 lane 1: stretch-last-section made Value ~1300px while
    Holder truncated, and BaseScreen._fit_tables caps left other
    tables squeezed into the left half. Explicit weights + the
    _keep_stretch flag (which _fit_tables respects) keep Category/
    Holder/Player readable, numeric columns right-sized, and the
    table full-width. Re-applied deferred (layout settled) and on
    screen resize via StatsScreen.resizeEvent."""
    weights = [float(w) for w in weights]
    table._keep_stretch = True
    table._lane1_weights = weights
    hdr = table.horizontalHeader()
    hdr.setStretchLastSection(False)
    table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    for c in range(min(len(weights), table.columnCount())):
        hdr.setSectionResizeMode(c, QHeaderView.Interactive)

    def _apply(t=table, ws=weights):
        try:
            vp = t.viewport().width()
            if vp < 200 or t.columnCount() != len(ws):
                return
            total = sum(ws) or 1.0
            least = max(36, t.horizontalHeader().minimumSectionSize())
            widths = [max(least, int(vp * w / total)) for w in ws]
            # Columns held at the least width take it from the widest,
            # so the last one is never cut off at the right edge.
            widths[widths.index(max(widths))] += vp - sum(widths)
            for c, w in enumerate(widths):
                t.setColumnWidth(c, w)
        except RuntimeError:
            pass  # table rebuilt/deleted before the deferred fit

    _apply()
    QTimer.singleShot(0, _apply)
    # Layout can settle after the deferred fit (team screen's scroll
    # host first sizes tables to ~640px, then expands to full width
    # with no screen resize) -- refit on the table's own resizes.
    if getattr(table, "_lane1_fitter", None) is None:
        fitter = _TableFitter(table)
        table._lane1_fitter = fitter
        table.installEventFilter(fitter)
    return table


class _TableFitter(QObject):
    """Refits a weighted table whenever its own width changes."""

    def __init__(self, table):
        super().__init__(table)
        self._table = table
        self._last_w = 0

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize:
            w = self._table.viewport().width()
            if abs(w - self._last_w) >= 4:
                self._last_w = w
                ws = getattr(self._table, "_lane1_weights", None)
                if ws:
                    # Deferred: column changes during a resize event
                    # can recurse into layout.
                    QTimer.singleShot(
                        0, lambda: fit_table_weights(self._table, ws))
        return False


def _prior_line(p):
    """Last-season stat dict or None (prior_season_stats seeded at
    generation, else newest season_history summed across stints --
    same contract as team.py's preseason leaders)."""
    st = getattr(p, "prior_season_stats", None)
    if st is not None and int(getattr(st, "games_played", 0) or 0) > 0:
        sv = int(getattr(st, "saves", 0) or 0)
        sa = int(getattr(st, "shots_against", 0) or 0)
        return {"gp": int(st.games_played),
                "g": int(getattr(st, "goals", 0) or 0),
                "a": int(getattr(st, "assists", 0) or 0),
                "pm": int(getattr(st, "plus_minus", 0) or 0),
                "pim": int(getattr(st, "penalties_in_minutes", 0)
                           or getattr(st, "penalty_minutes", 0) or 0),
                "w": int(getattr(st, "wins", 0) or 0),
                "sv_pct": round(float(getattr(st, "save_percentage", 0)
                                      or (sv / sa if sa else 0)), 3),
                "gaa": round(float(getattr(st, "goals_against_avg", 0)
                                   or 0), 2),
                "so": int(getattr(st, "shutouts", 0) or 0)}
    hist = [h for h in (getattr(p, "season_history", None) or [])
            if isinstance(h, dict) and h.get("season") is not None]
    if not hist:
        return None
    newest = max(h["season"] for h in hist)
    rows = [h for h in hist if h["season"] == newest]
    gp = sum(int(h.get("gp", 0) or 0) for h in rows)
    if gp <= 0:
        return None
    sv = sum(int(h.get("sv", 0) or 0) for h in rows)
    sa = sum(int(h.get("sa", 0) or 0) for h in rows)
    return {"gp": gp,
            "g": sum(int(h.get("g", 0) or 0) for h in rows),
            "a": sum(int(h.get("a", 0) or 0) for h in rows),
            "pm": sum(int(h.get("pm", 0) or 0) for h in rows),
            "pim": sum(int(h.get("pim", 0) or 0) for h in rows),
            "w": sum(int(h.get("w", 0) or 0) for h in rows),
            "sv_pct": round(sv / sa, 3) if sa else 0.0,
            "gaa": 0.0,
            "so": sum(int(h.get("so", 0) or 0) for h in rows)}


def last_season_leaders(pairs):
    """(scorers, goal_leaders, goalies) leader-row dicts from
    last-season lines -- the preseason NHL Leaders content instead
    of three empty GP/G/A tables. Goalies need a real workload
    (>=10 GP, SV% recorded) so a 1-game cameo can't top the list."""
    skaters, goalies = [], []
    for p, tname in pairs:
        ln = _prior_line(p)
        if not ln:
            continue
        row = {"player": p,
               "name": getattr(p, "full_name", "?") or "?",
               "team": tname,
               "pos": _clean_position(getattr(p, "primary_position", "")),
               "pts": ln["g"] + ln["a"], **ln}
        (goalies if _is_goalie(p) else skaters).append(row)
    scorers = sorted(skaters, key=lambda r: (-r["pts"], -r["g"],
                                             -r["a"], r["name"]))[:10]
    goals = sorted(skaters, key=lambda r: (-r["g"], -r["a"],
                                           -r["pts"], r["name"]))[:5]
    goalie_leaders = sorted(
        [r for r in goalies if r["gp"] >= 10 and r["sv_pct"] > 0],
        key=lambda r: (-r["sv_pct"], r["gaa"], r["name"]))[:5]
    return scorers, goals, goalie_leaders


# ---------------------------------------------------------------------------
# screen
# ---------------------------------------------------------------------------

class StatsScreen(BaseScreen):
    title = "Stats"

    def __init__(self, game, main_window, parent=None):
        self.fpos = "All"
        self.fmin_gp = 0
        self.fteam = "All"
        self.ltab = "scoring"
        self.award = "hart"
        self.rtab = "season"
        super().__init__(game, main_window, parent)

    def _build_body(self):
        self.tabs = QTabWidget()
        self._layout.addWidget(self.tabs)

        self._nhl_page = QWidget()
        self.tabs.addTab(self._nhl_page, "NHL Leaders")
        self._build_nhl(self._nhl_page)

        self._ahl_page = QWidget()
        self.tabs.addTab(self._ahl_page, "AHL")
        self._build_ahl(self._ahl_page)

        self._records_page = QWidget()
        self.tabs.addTab(self._records_page, "Records")
        self._build_records(self._records_page)

        self._nhlrec_page = QWidget()
        self.tabs.addTab(self._nhlrec_page, "NHL Records")
        self._build_nhl_records(self._nhlrec_page)

        self._xg_page = QWidget()
        self.tabs.addTab(self._xg_page, "xG Analytics")
        self._build_xg(self._xg_page)
        # Every club's own book is on the History page; this page keeps the
        # league's. Shot quality is on Analytics, unless this career has
        # old shot charts on file to look back at.
        self.tabs.setTabVisible(2, False)

        # Beta9 perf: refresh() used to rebuild all 5 tabs (3030
        # widgets, ~2.1-4.5s) and every tab click re-ran it. Now
        # refresh marks tabs dirty and renders only the visible one;
        # switching renders that tab fresh (same visible content).
        self._dirty_tabs = set(range(5))
        self._fp = None
        self._rendered_key = {}
        self._metrics_cache = {}
        self._payload_cache = {}
        self._combo_names = None
        self.tabs.currentChanged.connect(self._on_tab_changed)

    # -- shared widget builders ------------------------------------------------

    def _make_table(self, headers):
        t = QTableWidget()
        t.setColumnCount(len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        t.setSelectionBehavior(QTableWidget.SelectRows)
        t.verticalHeader().setVisible(False)
        t.horizontalHeader().setStretchLastSection(False)
        # Keep headers readable when the table is empty. Column widths
        # are set explicitly per fill via fit_table_weights (tour-2:
        # stretch-last gave Value the whole slack, Holder truncated).
        t.horizontalHeader().setMinimumSectionSize(70)
        t.horizontalHeader().setToolTip("Click a column header to sort.")
        from .base import people_table_style
        people_table_style(t)
        t.cellClicked.connect(self._on_cell_clicked)
        t._row_players = {}  # row -> player object for click navigation
        # Beta10: headers sort (numeric-aware via SortItem). Sorting
        # stays OFF while a fill populates (rows would scramble as
        # cells land); every fill enables it when done.
        return t

    def _on_cell_clicked(self, row, _col):
        table = self.sender()
        # Player rides on the name item so header sorting (which
        # reorders rows) can never open the wrong profile; the
        # row map is only a fallback for unsorted manual tables.
        p = None
        for c in range(table.columnCount()):
            item = table.item(row, c)
            if item is not None:
                p = item.data(Qt.UserRole + 7)
                if p is not None:
                    break
        if p is None:
            p = (getattr(table, "_row_players", {}) or {}).get(row)
        if p is None:
            return
        try:
            self.main_window.show_player(p)
        except Exception:
            try:
                self.navigate_to("player")
            except Exception:
                modal.information(
                    self, "Player",
                    "The player screen is not available in this build yet.")

    def _card(self, title, table):
        """GroupBox card with a section title."""
        box = QGroupBox(title)
        v = QVBoxLayout(box)
        v.addWidget(table)
        return box

    def _section_label(self, text):
        lbl = QLabel(text)
        lbl.setObjectName("section-header")
        return lbl

    def _empty(self, text="No data yet."):
        from .base import empty_state_panels
        return empty_state_panels(self.game, text, context="stats")

    # -- soul helpers (hero/people/bars, neutral + club accent) --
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

    def _soul_scroll(self, pg):
        """Scrollable host so hero/people sit above full tables
        instead of crushing them into slivers."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        scroll.setWidget(host)
        pg.layout().addWidget(scroll)
        return lay

    @staticmethod
    def _table_min(table, rows, cap=12):
        table.setMinimumHeight(44 + max(1, min(rows, cap)) * 28)
        return table

    def _on_tab_changed(self, idx):
        if idx in getattr(self, "_dirty_tabs", set()):
            self._render_tab(idx)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        for t in self.findChildren(QTableWidget):
            ws = getattr(t, "_lane1_weights", None)
            if ws and t.isVisible():
                fit_table_weights(t, ws)

    def _subkey(self, idx):
        if idx == 0:
            return (self.ltab, self.fpos, self.fmin_gp, self.fteam,
                    self.award)
        if idx == 3:
            return (self.rtab,)
        return ()

    def _page_id(self, idx):
        if idx == 0:
            return (0, self.ltab)
        if idx == 3:
            return (3, self.rtab)
        return (idx,)

    def _render_tab(self, idx):
        # Beta10 retained-tab skip: if this page already shows
        # exactly this state+subtab+filters, the retained widgets
        # ARE the correct content -- rebuilding was the whole cost.
        self._fp = _state_fingerprint(self.game)
        key = (self._fp, self._subkey(idx))
        if self._rendered_key.get(self._page_id(idx)) == key:
            self._dirty_tabs.discard(idx)
            return
        render = (self._render_nhl, self._render_ahl,
                  self._render_records, self._render_nhl_records,
                  self._render_xg)[idx]
        render()
        self._rendered_key[self._page_id(idx)] = key
        self._dirty_tabs.discard(idx)

    # -- tab 1: NHL leaders ----------------------------------------------------

    def _build_nhl(self, page):
        layout = QVBoxLayout(page)

        # global filters
        frow = QHBoxLayout()
        frow.addWidget(QLabel("Pos"))
        frow.addWidget(_pill_row(["All", "F", "D", "G"], self.fpos,
                                 self._on_fpos))
        frow.addWidget(QLabel("Min GP"))
        self._min_gp_spin = QSpinBox()
        self._min_gp_spin.setRange(0, 200)
        self._min_gp_spin.setValue(self.fmin_gp)
        self._min_gp_spin.setFixedWidth(64)
        self._min_gp_spin.setToolTip(
            "Only show players with at least this many games played.")
        self._min_gp_spin.valueChanged.connect(self._on_min_gp)
        frow.addWidget(self._min_gp_spin)
        frow.addWidget(QLabel("Team"))
        self._team_combo = QComboBox()
        self._team_combo.setToolTip("Only show players from this team.")
        self._team_combo.currentTextChanged.connect(self._on_fteam)
        frow.addWidget(self._team_combo)
        frow.addStretch()
        layout.addLayout(frow)

        self._leader_tabs = QTabWidget()
        layout.addWidget(self._leader_tabs)

        self._sub_pages = {}
        for key, label in [("scoring", "Scoring"), ("advanced", "Advanced"),
                           ("goaltending", "Goaltending"),
                           ("breakout", "Breakout"), ("rookies", "Rookies"),
                           ("awards", "Award Races"),
                           ("milestones", "Milestones")]:
            pg = QWidget()
            pg.setLayout(QVBoxLayout())
            self._leader_tabs.addTab(pg, label)
            self._sub_pages[key] = pg
        self._leader_tabs.currentChanged.connect(self._on_leader_tab)

    _LEADER_KEYS = ["scoring", "advanced", "goaltending", "breakout",
                    "rookies", "awards", "milestones"]
    _NHLREC_KEYS = ["season", "career", "team", "special", "chase",
                    "achievements"]

    def _on_leader_tab(self, idx):
        if not 0 <= idx < len(self._LEADER_KEYS):
            return
        self.ltab = self._LEADER_KEYS[idx]
        # Keep the widget and the model in lockstep even when this
        # is driven programmatically: a desynced ltab/currentIndex
        # pair is how a tab click could land on a page that was
        # never rendered (retained-key skip) and look dead.
        if self._leader_tabs.currentIndex() != idx:
            self._leader_tabs.blockSignals(True)
            self._leader_tabs.setCurrentIndex(idx)
            self._leader_tabs.blockSignals(False)
        self._render_nhl()
        self._dirty_tabs.discard(0)

    def _on_fpos(self, v):
        self.fpos = v
        self._render_nhl()

    def _on_min_gp(self, v):
        self.fmin_gp = int(v)
        self._render_nhl()

    def _on_fteam(self, v):
        self.fteam = v if v != "All teams" else "All"
        self._render_nhl()

    def _populate_team_combo(self, pairs=None):
        if pairs is None:
            pairs = _leader_players(self.game)[0]
        names = sorted({tname for _p, tname in pairs if tname})
        if names == getattr(self, "_combo_names", None) and \
                self._team_combo.count() == len(names) + 1:
            return
        self._combo_names = names
        self._team_combo.blockSignals(True)
        self._team_combo.clear()
        self._team_combo.addItem("All teams")
        for n in names:
            self._team_combo.addItem(n)
        idx = self._team_combo.findText(
            "All teams" if self.fteam == "All" else self.fteam)
        self._team_combo.setCurrentIndex(max(0, idx))
        self._team_combo.blockSignals(False)

    def _render_nhl(self):
        # Beta10: unchanged state+subtab+filters -> retained page is
        # already correct (filter-pill re-clicks, tab revisits).
        self._fp = _state_fingerprint(self.game)
        key = (self._fp, self._subkey(0))
        if self._rendered_key.get(self._page_id(0)) == key and \
                getattr(self, "_leader_pairs", None) is not None and \
                self._sub_pages[self.ltab].layout().count() > 0:
            return
        # One league-roster scan per render: combo + filtered pairs
        # previously each rescanned all 32 rosters. Reuse the pairs
        # when the fingerprint is unchanged (filter changes).
        if getattr(self, "_pairs_fp", None) == self._fp and \
                getattr(self, "_leader_pairs", None) is not None:
            pairs = self._leader_pairs
        else:
            pairs, _team_map = _leader_players(self.game)
            self._leader_pairs = pairs
            self._pairs_fp = self._fp
        self._populate_team_combo(pairs)
        render = {"scoring": self._render_scoring,
                  "advanced": self._render_advanced,
                  "goaltending": self._render_goaltending,
                  "breakout": self._render_breakout,
                  "rookies": self._render_rookies,
                  "awards": self._render_awards,
                  "milestones": self._render_milestones}[self.ltab]
        pg = self._sub_pages[self.ltab]
        clear_layout(pg.layout())
        try:
            render(pg)
        except Exception:
            pg.layout().addWidget(self._empty("Could not load leaders."))
        self._rendered_key[self._page_id(0)] = key

    def _filtered_pairs(self):
        pairs = getattr(self, "_leader_pairs", None)
        if pairs is None:
            pairs, _ = _leader_players(self.game)
        return _apply_leader_filters(pairs, self.fpos, self.fmin_gp,
                                    self.fteam)

    def _fill_player_table(self, table, rows, cols, rank_col=True):
        """Fill a QTableWidget from leader-row dicts.

        cols: list of (key, header, fmt) where fmt(row)->str.
        """
        headers = (["#"] if rank_col else []) + ["Player"] + \
            [h for _, h, _ in cols]
        table.setSortingEnabled(False)
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setRowCount(len(rows))
        table._row_players = {}
        for i, r in enumerate(rows):
            off = 1 if rank_col else 0
            if rank_col:
                table.setItem(i, 0, SortItem(str(i + 1), i + 1))
            name_item = QTableWidgetItem(
                f"{r['name']}  ·  {r.get('pos', '')}  ·  {r.get('team', '')}")
            if r.get("player") is not None:
                name_item.setData(Qt.UserRole + 7, r["player"])
            table.setItem(i, off, name_item)
            if r.get("player") is not None:
                from .base import decorate_player_row
                decorate_player_row(table, i, r["player"], off, None, None)
            table._row_players[i] = r.get("player")
            for j, (key, _h, fmt) in enumerate(cols):
                try:
                    txt = fmt(r)
                except Exception:
                    txt = ""
                raw = r.get(key)
                item = SortItem(txt, raw) if isinstance(
                    raw, (int, float)) else QTableWidgetItem(txt)
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                table.setItem(i, off + 1 + j, item)
        fit_table_weights(
            table, ([0.45] if rank_col else []) + [4.2]
            + [1.0] * len(cols))
        table.setSortingEnabled(True)

    def _metrics(self, kind, p, compute):
        """advanced_metrics result cached per player+stat line.

        Filter-pill changes re-rank the same 4,256 skaters; the
        metrics only move when the player's stat line/age/overall
        moves, so key on exactly that."""
        st = getattr(p, "stats", None)
        key = (kind, id(p),
               getattr(st, "games_played", 0), getattr(st, "goals", 0),
               getattr(st, "assists", 0), getattr(st, "shots", 0),
               getattr(st, "shots_against", 0), getattr(st, "saves", 0),
               getattr(st, "goals_against", 0), getattr(st, "wins", 0),
               getattr(p, "age", 0), _ovr_key(p))
        hit = self._metrics_cache.get(key)
        if hit is None:
            hit = compute()
            if len(self._metrics_cache) > 30000:
                self._metrics_cache.clear()
            self._metrics_cache[key] = hit
        return hit

    def _render_scoring(self, pg):
        # Beta10: rank lightweight tuples and build full leader rows
        # only for the 10+5+5 shown (was ~4,600 row dicts/render).
        # Sort keys identical to before, incl. name tie-break.
        pairs = self._filtered_pairs()
        skaters, goalies = [], []
        for p, t in pairs:
            gp = int(_pstat(p, "games_played") or 0)
            if _is_goalie(p):
                goalies.append((p, t, gp,
                                round(float(_pstat(p, "save_percentage")
                                            or 0), 3),
                                round(float(_pstat(p, "goals_against_avg")
                                            or 0), 2),
                                getattr(p, "full_name", "?") or "?"))
            elif gp > 0:
                g = int(_pstat(p, "goals") or 0)
                a = int(_pstat(p, "assists") or 0)
                skaters.append((p, t, gp, g, a,
                                getattr(p, "full_name", "?") or "?"))
        scorers = [_leader_row(p, t, _gp=gp, _goalie=False)
                   for p, t, gp, g, a, _n in sorted(
                       skaters,
                       key=lambda r: (-(r[3] + r[4]), -r[3], -r[4],
                                      r[5]))[:10]]
        goals = [_leader_row(p, t, _gp=gp, _goalie=False)
                 for p, t, gp, g, a, _n in sorted(
                     skaters,
                     key=lambda r: (-r[3], -r[4], -(r[3] + r[4]),
                                    r[5]))[:5]]
        max_gp = max([g[2] for g in goalies] or [0])
        min_gp = max(3, int(max_gp * 0.15))
        goalie_leaders = [_leader_row(p, t, _gp=gp, _goalie=True)
                          for p, t, gp, _sv, _gaa, _n in sorted(
                              [g for g in goalies
                               if g[2] >= min_gp and g[3] > 0],
                              key=lambda r: (-r[3], r[4], r[5]))[:5]]

        # Preseason: no current-season games at all -> last season's
        # leaders, labelled, instead of three empty tables (tour-2).
        preseason = (not skaters and not goalie_leaders and not any(
            int(_pstat(p, "games_played") or 0) > 0 for p, _t in pairs))
        if preseason:
            scorers, goals, goalie_leaders = last_season_leaders(pairs)
        skater_cols = [("gp", "GP", lambda r: str(r["gp"])),
                       ("g", "G", lambda r: str(r["g"])),
                       ("a", "A", lambda r: str(r["a"])),
                       ("pts", "PTS", lambda r: str(r["pts"])),
                       ("pm", "+/-", lambda r: ("+" if r["pm"] > 0 else "")
                        + str(r["pm"])),
                       ("pim", "PIM", lambda r: str(r["pim"]))]
        t1 = self._make_table([])
        self._fill_player_table(t1, scorers, skater_cols)
        t2 = self._make_table([])
        self._fill_player_table(t2, goals, skater_cols)
        t3 = self._make_table([])
        self._fill_player_table(t3, goalie_leaders,
                               [("gp", "GP", lambda r: str(r["gp"])),
                                ("sv_pct", "SV%",
                                 lambda r: f"{r['sv_pct']:.3f}"),
                                ("gaa", "GAA", lambda r: f"{r['gaa']:.2f}"),
                                ("so", "SO", lambda r: str(r["so"]))])
        suffix = " — Last Season" if preseason else ""
        lay = self._soul_scroll(pg)
        from native_ui.team_colors import abbr as _abbr
        top = scorers[0] if scorers else None
        story = ("Preseason — no games played yet, so this is last "
                 "season's race. " if preseason else "")
        if top:
            story += (f"{top['name']} ({_abbr(top['team'])}) leads the "
                      f"scoring race with {top['pts']} points")
            if goals:
                story += (f"; {goals[0]['name']} tops the goal list "
                          f"at {goals[0]['g']}")
            story += "."
        lay.addWidget(soul_hero(
            "NHL Leaders" + suffix, story or "No last-season ledger on this save — on-paper best below.",
            [("Points leader", top["pts"] if top else "—"),
             ("Goals leader", goals[0]["g"] if goals else "—"),
             ("Best SV%", f"{goalie_leaders[0]['sv_pct']:.3f}"
              if goalie_leaders else "—"),
             ("Season", "Last" if preseason else "Current")],
            self._accent()))
        # stacked full-width: half-width people-rows h-scroll
        prow = QVBoxLayout(); prow.setSpacing(10)
        prow.addWidget(self._people(
            "The scoring race — top 5",
            [(r["player"], f"{r['pts']} PTS·{_abbr(r['team'])}")
             for r in scorers[:5] if r.get("player") is not None],
            "No scorers yet."))
        if preseason and not scorers and not goalie_leaders:
            # Save has no prior-season ledgers: on-paper best instead
            # of empty hero/tables (labelled, never fake stats).
            from .base import _ovr as _bovr, player_pos as _bpos
            ranked = sorted(pairs, key=lambda pt: -_bovr(pt[0]))
            prow.addWidget(self._people(
                "On paper — best in the league (no last-season ledger on this save)",
                [(pl, f"{_bovr(pl)} OVR·{_abbr(tn)}")
                 for pl, tn in ranked[:5]],
                "No players loaded."))
            prow.addWidget(self._people(
                "On paper — top goalies",
                [(pl, f"{_bovr(pl)} OVR·{_abbr(tn)}")
                 for pl, tn in ranked if _bpos(pl) == "G"][:3],
                "No goalies loaded."))
        prow.addWidget(self._people(
            "Between the pipes — top 3",
            [(r["player"], f"{r['sv_pct']:.3f} SV%·{_abbr(r['team'])}")
             for r in goalie_leaders[:3] if r.get("player") is not None],
            "No qualified goalies yet."))
        lay.addLayout(prow)
        lay.addWidget(self._card(
            f"Scoring Leaders · Top 10{suffix}",
            self._table_min(t1, len(scorers))))
        lay.addWidget(self._card(
            f"Goal Leaders · Top 5{suffix}",
            self._table_min(t2, len(goals))))
        lay.addWidget(self._card(
            f"Save % Leaders{suffix}" if preseason else
            f"Save % Leaders · Min {min_gp} GP",
            self._table_min(t3, len(goalie_leaders))))
        lay.addStretch()

    def _render_advanced(self, pg):
        try:
            import advanced_metrics as am
        except Exception:
            pg.layout().addWidget(self._empty("Advanced metrics unavailable."))
            return
        # Beta10: cached metrics, rank tuples, rows only for shown.
        skaters, goalies = [], []
        for p, tname in self._filtered_pairs():
            try:
                if _is_goalie(p):
                    def _gk(p=p):
                        m = am.goalie_advanced(p)
                        return {
                            "gsax": round(float(getattr(m, "gsax", 0)
                                                or 0), 1),
                            "hdsv": round(float(
                                getattr(m, "hd_sv_pct", 0)
                                or getattr(m, "hdsv_pct", 0) or 0), 3)}
                    extra = self._metrics("gadv", p, _gk)
                    goalies.append((extra["gsax"],
                                    round(float(_pstat(
                                        p, "save_percentage") or 0), 3),
                                    p, tname, extra))
                else:
                    def _sk(p=p):
                        m = am.skater_advanced(p)
                        return {
                            "ixg": round(float(getattr(m, "ixg", 0) or 0), 1),
                            "cf_pct": round(float(getattr(m, "cf_pct", 0) or 0), 1),
                            "xgf_pct": round(float(getattr(m, "xgf_pct", 0) or 0), 1),
                            "pdo": round(float(getattr(m, "pdo", 0) or 0), 1),
                            "p_per60": round(float(getattr(m, "p_per60", 0) or 0), 2),
                            "game_score": round(float(getattr(m, "game_score", 0) or 0), 2),
                            "sh_pct": round(float(getattr(m, "sh_pct", 0) or 0), 1)}
                    extra = self._metrics("sadv", p, _sk)
                    pts = int(_pstat(p, "goals") or 0) + \
                        int(_pstat(p, "assists") or 0)
                    skaters.append((extra["game_score"], pts, p, tname,
                                    extra))
            except Exception:
                continue
        skaters.sort(key=lambda r: (-r[0], -r[1]))
        goalies.sort(key=lambda r: (-r[0], -r[1]))
        t1 = self._make_table([])
        self._fill_player_table(
            t1, [_leader_row(p, tn, dict(extra))
                 for _s, _pts, p, tn, extra in skaters[:100]],
                               [("gp", "GP", lambda r: str(r["gp"])),
                                ("ixg", "ixG", lambda r: f"{r['ixg']:.1f}"),
                                ("cf_pct", "CF%", lambda r: f"{r['cf_pct']:.1f}"),
                                ("xgf_pct", "xGF%",
                                 lambda r: f"{r['xgf_pct']:.1f}"),
                                ("pdo", "PDO", lambda r: f"{r['pdo']:.1f}"),
                                ("p_per60", "P/60",
                                 lambda r: f"{r['p_per60']:.2f}"),
                                ("game_score", "GSc",
                                 lambda r: f"{r['game_score']:.2f}"),
                                ("sh_pct", "SH%",
                                 lambda r: f"{r['sh_pct']:.1f}")])
        t2 = self._make_table([])
        self._fill_player_table(
            t2, [_leader_row(p, tn, dict(extra))
                 for _s, _sv, p, tn, extra in goalies[:50]],
                               [("gp", "GP", lambda r: str(r["gp"])),
                                ("gsax", "GSAx", lambda r: f"{r['gsax']:.1f}"),
                                ("hdsv", "HDSV%",
                                 lambda r: f"{r['hdsv']:.3f}"),
                                ("sv_pct", "SV%",
                                 lambda r: f"{r['sv_pct']:.3f}"),
                                ("gaa", "GAA", lambda r: f"{r['gaa']:.2f}")])
        pg.layout().addWidget(self._card(
            "Advanced Stats · ixG / CF% / xGF% / PDO / P/60 / Game Score / SH%",
            t1))
        pg.layout().addWidget(self._card(
            "Goalie Advanced · GSAx / high-danger SV%", t2))

    def _render_goaltending(self, pg):
        try:
            import advanced_metrics as am
        except Exception:
            am = None
        # A leftover skater Pos filter (F/D) must not empty this
        # tab: goaltending is goalies by definition, so the Pos
        # pill does not apply here (Team / Min GP still do).  An
        # empty table under a highlighted Goaltending tab read as
        # "the tab does not switch".
        pairs = getattr(self, "_leader_pairs", None)
        if pairs is None:
            pairs, _ = _leader_players(self.game)
        pairs = _apply_leader_filters(pairs, "All", self.fmin_gp,
                                      self.fteam)
        # Same floor as the Overview's save % leaders: one good night
        # must not top the table. The Min GP box can only raise it.
        max_gp = max((int(_pstat(p, "games_played") or 0)
                      for p, _t in pairs if _is_goalie(p)), default=0)
        min_gp = max(3, int(max_gp * 0.15)) if max_gp >= 10 else 0
        ranked = []
        for p, tname in pairs:
            if not _is_goalie(p):
                continue
            if int(_pstat(p, "games_played") or 0) < min_gp:
                continue
            gsax = 0.0
            if am is not None:
                try:
                    gsax = self._metrics(
                        "gsax", p,
                        lambda p=p: round(float(getattr(
                            am.goalie_advanced(p), "gsax", 0) or 0), 1))
                except Exception:
                    gsax = 0.0
            ranked.append((round(float(_pstat(p, "save_percentage")
                                        or 0), 3),
                           round(float(_pstat(p, "goals_against_avg")
                                       or 0), 2),
                           p, tname, gsax))
        ranked.sort(key=lambda r: (-r[0], r[1]))
        rows = []
        for _sv, _gaa, p, tname, gsax in ranked[:50]:
            r = _leader_row(p, tname)
            if am is not None:
                r["gsax"] = gsax
            rows.append(r)
        # Preseason: nobody has a current-season line yet.  Show
        # last season's qualified goalies, labelled, instead of a
        # 50-row table of zeroes (same contract as Scoring).
        suffix = ""
        if rows and not any(r["gp"] > 0 for r in rows):
            _sc, _gl, last_goalies = last_season_leaders(pairs)
            if last_goalies:
                rows = [dict(r, gsax=None) for r in last_goalies]
                suffix = " — Last Season"
        if not rows:
            pg.layout().addWidget(self._empty(
                "No goalies match the current filters "
                "(Team: %s · Min GP: %s). Clear the Team filter or "
                "lower Min GP to see goaltending leaders."
                % (self.fteam, self.fmin_gp)))
            return
        t = self._make_table([])
        self._fill_player_table(t, rows,
                               [("gp", "GP", lambda r: str(r["gp"])),
                                ("w", "W", lambda r: str(r["w"])),
                                ("sv_pct", "SV%",
                                 lambda r: f"{r['sv_pct']:.3f}"),
                                ("gaa", "GAA", lambda r: f"{r['gaa']:.2f}"),
                                ("gsax", "GSAx",
                                 lambda r: "—" if r.get("gsax") is None
                                 else f"{r['gsax']:.1f}"),
                                ("so", "SO", lambda r: str(r["so"])),
                                ("sa", "SA", lambda r: str(r["sa"]))])
        pg.layout().addWidget(self._card(
            "Goaltending Leaders · Traditional + GSAx" + suffix, t))

    def _render_breakout(self, pg):
        try:
            import advanced_metrics as am
        except Exception:
            pg.layout().addWidget(self._empty("Advanced metrics unavailable."))
            return
        out = []
        for p, tname in self._filtered_pairs():
            try:
                if _is_goalie(p):
                    continue
                age = int(getattr(p, "age", 99) or 99)
                if age > 26:
                    continue
                m = self._metrics("sadv_obj", p,
                                  lambda p=p: am.skater_advanced(p))
                goals = int(_pstat(p, "goals") or 0)
                xgf_pct = float(getattr(m, "xgf_pct", 50) or 50)
                ixg = float(getattr(m, "ixg", 0) or 0)
                pdo = float(getattr(m, "pdo", 100) or 100)
                p60 = float(getattr(m, "p_per60", 0) or 0)
                score = ((xgf_pct - 50) * 2.0 + max(0, ixg - goals) * 1.5
                         + max(0, 100.0 - pdo) * 2.0
                         + max(0, 25 - age) * 1.2 + p60 * 3.0)
                signals = []
                if xgf_pct >= 55:
                    signals.append("Elite on-ice impact")
                if ixg - goals >= 3:
                    signals.append("Goals due (ixG > G)")
                if pdo < 98:
                    signals.append("Unlucky shooting/luck")
                if p60 >= 2.0:
                    signals.append("Top-line scoring rate")
                r = _leader_row(p, tname, {
                    "breakout_score": round(score, 1),
                    "xgf_pct": round(xgf_pct, 1),
                    "ixg_vs_g": round(ixg - goals, 1),
                    "pdo": round(pdo, 1),
                    "p_per60": round(p60, 2),
                    "signal": "; ".join(signals) or "Watch list"})
                out.append(r)
            except Exception:
                continue
        out.sort(key=lambda r: -r["breakout_score"])
        t = self._make_table([])
        self._fill_player_table(t, out[:50],
                               [("age", "Age", lambda r: str(r["age"])),
                                ("gp", "GP", lambda r: str(r["gp"])),
                                ("pts", "PTS", lambda r: str(r["pts"])),
                                ("xgf_pct", "xGF%",
                                 lambda r: f"{r['xgf_pct']:.1f}"),
                                ("ixg_vs_g", "ixG-G",
                                 lambda r: f"{r['ixg_vs_g']:+.1f}"),
                                ("pdo", "PDO", lambda r: f"{r['pdo']:.1f}"),
                                ("p_per60", "P/60",
                                 lambda r: f"{r['p_per60']:.2f}"),
                                ("signal", "Signal",
                                 lambda r: str(r["signal"]))])
        pg.layout().addWidget(self._card(
            "Breakout Players · Age ≤ 26 · elite process + regression signals",
            t))

    def _render_rookies(self, pg):
        try:
            import awards_race as ar
        except Exception:
            pg.layout().addWidget(self._empty("Awards module unavailable."))
            return
        pairs = getattr(self, "_leader_pairs", None) or \
            _leader_players(self.game)[0]
        players = [p for p, _ in pairs]
        d = safe_call(lambda: _resolve_gm(self.game).current_date, context="stats/get_current_date")
        syr = ar.calder_season_year(d) if d is not None else None

        def _row(r, goalie=False):
            p = r["player"]
            tname = (getattr(getattr(p, "team", None), "team_name", "")
                     or safe_call(lambda: getattr(p, "team_name", ""), "",
                                  context="stats/get_team_name"))
            base = _leader_row(p, tname)
            if goalie:
                base["sv_pct"] = round(float(r.get("sv_pct", 0) or 0), 3)
                base["gaa"] = round(float(r.get("gaa", 0) or 0), 2)
                base["w"] = int(r.get("wins", 0) or 0)
            else:
                base["g"] = int(r.get("goals", 0) or 0)
                base["a"] = int(r.get("assists", 0) or 0)
                base["pts"] = int(r.get("points", 0) or 0)
                base["gp"] = int(r.get("gp", 0) or 0)
            return base

        sk = [_row(r) for r in ar.rookie_skaters(players, season_year=syr)[:25]]
        gl = [_row(r, goalie=True)
              for r in ar.rookie_goalies(players, season_year=syr)[:15]]
        t1 = self._make_table([])
        self._fill_player_table(t1, sk,
                               [("gp", "GP", lambda r: str(r["gp"])),
                                ("g", "G", lambda r: str(r["g"])),
                                ("a", "A", lambda r: str(r["a"])),
                                ("pts", "P", lambda r: str(r["pts"]))])
        t2 = self._make_table([])
        self._fill_player_table(t2, gl,
                               [("gp", "GP", lambda r: str(r["gp"])),
                                ("w", "W", lambda r: str(r["w"])),
                                ("sv_pct", "SV%",
                                 lambda r: f"{r['sv_pct']:.3f}"),
                                ("gaa", "GAA", lambda r: f"{r['gaa']:.2f}")])
        pg.layout().addWidget(self._card("Rookie Scoring · Calder eligible", t1))
        pg.layout().addWidget(self._card("Rookie Goaltending", t2))

    def _render_awards(self, pg):
        try:
            import awards_race as ar
        except Exception:
            pg.layout().addWidget(self._empty("Awards module unavailable."))
            return
        defs = [(n, d, k) for n, d, k in ar.AWARD_DEFINITIONS]
        keys = [k for _, _, k in defs]
        award = self.award if self.award in keys else (keys[0] if keys else "hart")
        name = next((n for n, _, k in defs if k == award), award)
        desc = next((d for _, d, k in defs if k == award), "")

        pills = _pill_row([(k, _AWARD_SHORT.get(k, k)) for k in keys], award,
                          lambda v: (setattr(self, "award", v),
                                     self._render_nhl()))
        pg.layout().addWidget(pills)

        pairs = getattr(self, "_leader_pairs", None)
        if pairs is None:
            pairs, team_map = _leader_players(self.game)
        else:
            team_map = {}
            league = _league(self.game)
            for t in (safe_call(lambda: list(league.teams), [],
                                context="stats/load_teams") or []
                      if league is not None else []):
                if getattr(t, "team_name", ""):
                    team_map[t.team_name] = t
        players = [p for p, _ in pairs]
        roster_map = ar.roster_team_map(list(team_map.values()))
        team_pct = {}
        for tname, t in team_map.items():
            gp = getattr(t, "games_played", 0) or 0
            pts = getattr(t, "points", 0) or 0
            team_pct[tname] = (pts / (2 * gp)) if gp else 0.5
        d = safe_call(lambda: _resolve_gm(self.game).current_date, context="stats/get_current_date")

        race = []
        try:
            if award == "hart":
                race = ar.hart_race(players, team_pct, roster_map=roster_map)
            elif award == "ted_lindsay":
                race = ar.lindsay_race(players, team_pct, roster_map=roster_map)
            elif award == "art_ross":
                race = ar.art_ross_race(players)
            elif award == "rocket":
                race = ar.rocket_race(players)
            elif award == "norris":
                race = ar.norris_race(players)
            elif award == "selke":
                race = ar.selke_race(players)
            elif award == "byng":
                race = ar.byng_race(players)
            elif award == "calder":
                syr = ar.calder_season_year(d) if d is not None else None
                race = ar.calder_race(players, season_year=syr)
            elif award == "vezina":
                race = ar.vezina_race([p for p in players if _is_goalie(p)])
            elif award == "jennings":
                race = ar.jennings_race(list(team_map.values()))
            elif award == "adams":
                race = ar.adams_race(list(team_map.values()))
        except Exception:
            race = []

        rows = []
        for i, r in enumerate(race[:15], 1):
            p = r.get("player")
            tname = ""
            if p is not None:
                pid = int(getattr(p, "id", -1) or -1)
                tname = roster_map.get(pid, "") or \
                    safe_call(lambda: getattr(p, "team_name", ""), "", context="stats/get_team_name")
            nm = (r.get("name")
                  or (safe_call(lambda: getattr(p, "full_name", "?"), "?", context="stats/get_full_name")
                      if p is not None else "?"))
            rows.append({"player": p, "rank": i, "name": nm, "team": tname,
                         "score": round(float(r.get("score", 0) or 0), 1),
                         "detail": str(r.get("detail", "")
                                       or r.get("note", "") or "")})

        t = self._make_table([])
        t.setColumnCount(5)
        t.setHorizontalHeaderLabels(["#", "Candidate", "Team", "Score", "Case"])
        t.setRowCount(len(rows))
        t._row_players = {}
        for i, r in enumerate(rows):
            t.setItem(i, 0, SortItem(str(r["rank"]), r["rank"]))
            nm_item = QTableWidgetItem(r["name"])
            if r["player"] is not None:
                nm_item.setData(Qt.UserRole + 7, r["player"])
            t.setItem(i, 1, nm_item)
            if r.get("player") is not None:
                from .base import decorate_player_row
                decorate_player_row(t, i, r["player"], 1, None, None)
            t.setItem(i, 2, QTableWidgetItem(r["team"]))
            sc = SortItem(str(r["score"]), r["score"])
            sc.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            t.setItem(i, 3, sc)
            t.setItem(i, 4, QTableWidgetItem(r["detail"]))
            if r["player"] is not None:
                t._row_players[i] = r["player"]
        fit_table_weights(t, [0.45, 3.0, 2.4, 1.0, 4.0])
        t.setSortingEnabled(True)
        lay = self._soul_scroll(pg)
        lead = rows[0] if rows else None
        gap = (round(rows[0]["score"] - rows[1]["score"], 1)
               if len(rows) > 1 else "—")
        lay.addWidget(soul_hero(
            f"{name} Race",
            (f"{desc} " if desc else "")
            + (f"{lead['name']} leads the race"
               + (f" for {lead['team']}." if lead["team"] else ".")
               if lead else "No candidates yet."),
            [("Leader score", lead["score"] if lead else "—"),
             ("Gap to 2nd", gap), ("Candidates", len(rows))],
            self._accent()))
        entries = [(r["player"], f"#{r['rank']}·{r['score']}")
                   for r in rows[:5] if r.get("player") is not None]
        if entries:
            lay.addWidget(self._people(
                f"{name} frontrunners", entries))
        elif rows:  # team awards (Jennings/Adams): bars, not people
            _mx = max((x["score"] for x in rows), default=1) or 1
            lay.addWidget(heatmap_panel(
                f"{name} frontrunners",
                [{"rank": i + 1, "label": r["name"], "team": r["name"],
                  "value": r["score"], "max": _mx,
                  "right": str(r["score"]),
                  "colour": frac_colour(r["score"] / _mx),
                  "pill": frac_word(r["score"] / _mx),
                  "pill_kind": "gold" if i == 0 else "info"}
                 for i, r in enumerate(rows[:6])],
                self._accent()))
        lay.addWidget(self._card(f"{name} · Top 15 candidates",
                                 self._table_min(t, len(rows))))
        lay.addStretch()

    def _render_milestones(self, pg):
        pairs = getattr(self, "_leader_pairs", None) or \
            _leader_players(self.game)[0]
        watch = []
        for p, tname in pairs:
            try:
                is_g = _is_goalie(p)
                defs = _MILESTONE_WATCH_GOALIES if is_g \
                    else _MILESTONE_WATCH_SKATERS
                pos = _clean_position(getattr(p, "primary_position", ""))
                for career_attr, season_attr, label, marks, within in defs:
                    current = getattr(p, career_attr, 0) or 0
                    if current <= 0:
                        continue
                    upcoming = [m for m in marks if m > current]
                    if not upcoming:
                        continue
                    target = upcoming[0]
                    needed = target - current
                    if needed <= within or needed <= target // 4:
                        watch.append({
                            "near": needed <= within,
                            "player": p,
                            "name": safe_call(lambda: getattr(p, "full_name", "?"), "?", context="stats/get_full_name"),
                            "team": tname, "pos": pos,
                            "milestone": f"{target} {label}",
                            "current": int(current), "needed": int(needed),
                            "season": int(getattr(p, season_attr, 0) or 0)})
            except Exception:
                continue
        watch.sort(key=lambda w: (not w["near"],
                                  w["needed"] / max(1, w["current"])))
        near = sum(1 for w in watch if w["near"])
        t = self._make_table([])
        t.setColumnCount(5)
        t.setHorizontalHeaderLabels(["Player", "Milestone", "Current",
                                     "Needed", "This Season"])
        rows = watch[:40]
        t.setRowCount(len(rows))
        t._row_players = {}
        for i, r in enumerate(rows):
            nm_item = QTableWidgetItem(
                f"{r['name']}  ·  {r['pos']}  ·  {r['team']}")
            if r.get("player") is not None:
                nm_item.setData(Qt.UserRole + 7, r["player"])
            t.setItem(i, 0, nm_item)
            if r.get("player") is not None:
                from .base import decorate_player_row
                decorate_player_row(t, i, r["player"], 0, None, None)
            t.setItem(i, 1, QTableWidgetItem(r["milestone"]))
            for j, k in enumerate(("current", "needed", "season"), start=2):
                it = SortItem(str(r[k]), r[k])
                it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                t.setItem(i, j, it)
            if r.get("player") is not None:
                t._row_players[i] = r["player"]
        fit_table_weights(t, [4.2, 2.0, 1.2, 1.2, 1.4])
        t.setSortingEnabled(True)
        lay = self._soul_scroll(pg)
        closest = rows[0] if rows else None
        lay.addWidget(soul_hero(
            "Milestone Watch",
            (f"{closest['name']} is {closest['needed']} away from "
             f"{closest['milestone']} — the closest mark in the league."
             if near else
             "No mark is due this week. These men get there first."
             if rows else
             "No career has come near a mark yet."),
            [("Closing in", near),
             ("Closest", f"{closest['needed']} to go" if closest else "—"),
             ("Shown", len(rows))], self._accent()))
        if rows:
            lay.addWidget(heatmap_panel(
                "Closest to the mark",
                [{"label": r["name"], "player": r.get("player"),
                  "team": r["team"], "pos": r["pos"],
                  "sub": r["milestone"], "value": r["current"],
                  "max": r["current"] + r["needed"],
                  "right": f"{r['needed']} to go",
                  "colour": frac_colour(
                      r["current"] / (r["current"] + r["needed"])),
                  "pill": ("IMMINENT" if r["needed"] <= 3 else
                           "CLOSING" if r["needed"] <= 10 else "WATCH"),
                  "pill_kind": ("gold" if r["needed"] <= 3 else
                                "warn" if r["needed"] <= 10
                                else "info")}
                 for r in rows[:6]],
                self._accent()))
        if rows:
            lay.addWidget(self._card(
                "Milestone Watch · players closing in on career marks",
                self._table_min(t, len(rows))))
        lay.addStretch()

    # -- tab 2: AHL ------------------------------------------------------------

    def _build_ahl(self, page):
        layout = QVBoxLayout(page)
        row = QHBoxLayout()
        self._ahl_skaters_table = self._make_table([])
        self._ahl_goalies_table = self._make_table([])
        row.addWidget(self._card("AHL Scoring · Top 25",
                                 self._ahl_skaters_table))
        row.addWidget(self._card("AHL Goalies · Top 15 · Min 5 GP",
                                 self._ahl_goalies_table))
        layout.addLayout(row)
        self._ahl_standings_table = self._make_table([])
        layout.addWidget(self._card("AHL Standings", self._ahl_standings_table))

    def _render_ahl(self):
        try:
            from ahl_system import top_skaters, top_goalies
            from ahl_league import get_ahl_standings, ahl_team_list
        except Exception:
            for t in (self._ahl_skaters_table, self._ahl_goalies_table,
                      self._ahl_standings_table):
                t.setRowCount(0)
            return
        league = _league(self.game)
        if league is None:
            return

        def _row(p, team_name, ledger, goalie=False):
            def _n(a, d=0):
                try:
                    return float(getattr(ledger, a, d) or 0)
                except Exception:
                    return d
            pos = safe_call(lambda: _clean_position(
                getattr(p, "primary_position", "")), "?",
                context="stats/get_position")
            gp = int(_n("games_played"))
            base = {"player": p, "name": safe_call(
                lambda: getattr(p, "full_name", "?"), "?",
                context="stats/get_full_name") or "?",
                "team": team_name, "pos": pos, "gp": gp}
            if goalie:
                sv = _n("saves"); sa = _n("shots_against")
                base.update({"w": int(_n("wins")),
                             "sv_pct": round(sv / sa, 3) if sa else 0.0,
                             "gaa": round(_n("goals_against_avg"), 2),
                             "so": int(_n("shutouts"))})
            else:
                g = int(_n("goals")); a = int(_n("assists"))
                base.update({"g": g, "a": a, "pts": g + a,
                             "pim": int(_n("penalty_minutes"))})
            return base

        skaters, goalies, standings = [], [], []
        try:
            for p, tname, ledger in top_skaters(league, limit=25):
                skaters.append(_row(p, tname, ledger))
        except Exception:
            pass
        try:
            for p, tname, ledger in top_goalies(league, limit=15, min_gp=5):
                goalies.append(_row(p, tname, ledger, goalie=True))
        except Exception:
            pass
        try:
            teams = ahl_team_list(league)
            for idx, rec in get_ahl_standings(league):
                tname = ""
                try:
                    tname = teams[idx].team_name if 0 <= idx < len(teams) else ""
                except Exception:
                    pass
                standings.append({
                    "team": tname,
                    "gp": int(rec.get("gp", 0) or 0),
                    "w": int(rec.get("w", 0) or 0),
                    "l": int(rec.get("l", 0) or 0),
                    "otl": int(rec.get("otl", 0) or 0),
                    "pts": int(rec.get("pts", 0) or 0),
                    "gf": int(rec.get("gf", 0) or 0),
                    "ga": int(rec.get("ga", 0) or 0)})
        except Exception:
            pass

        self._fill_player_table(self._ahl_skaters_table, skaters,
                               [("gp", "GP", lambda r: str(r["gp"])),
                                ("g", "G", lambda r: str(r["g"])),
                                ("a", "A", lambda r: str(r["a"])),
                                ("pts", "PTS", lambda r: str(r["pts"])),
                                ("pim", "PIM", lambda r: str(r["pim"]))])
        self._fill_player_table(self._ahl_goalies_table, goalies,
                               [("gp", "GP", lambda r: str(r["gp"])),
                                ("w", "W", lambda r: str(r["w"])),
                                ("sv_pct", "SV%",
                                 lambda r: f"{r['sv_pct']:.3f}"),
                                ("gaa", "GAA", lambda r: f"{r['gaa']:.2f}"),
                                ("so", "SO", lambda r: str(r["so"]))])
        t = self._ahl_standings_table
        t.setSortingEnabled(False)
        t.setColumnCount(9)
        t.setHorizontalHeaderLabels(["#", "Team", "GP", "W", "L", "OTL",
                                     "PTS", "GF", "GA"])
        t.setRowCount(len(standings))
        t._row_players = {}
        for i, r in enumerate(standings):
            vals = [str(i + 1), r["team"], str(r["gp"]), str(r["w"]),
                    str(r["l"]), str(r["otl"]), str(r["pts"]), str(r["gf"]),
                    str(r["ga"])]
            for c, val in enumerate(vals):
                t.setItem(i, c, SortItem(val, int(val))
                          if c != 1 else QTableWidgetItem(val))
        fit_table_weights(t, [0.45, 3.4] + [1.0] * 7)
        t.setSortingEnabled(True)

    # -- tab 3: franchise records ------------------------------------------------

    def _build_records(self, page):
        layout = QVBoxLayout(page)
        self._records_scroll = QScrollArea()
        self._records_scroll.setWidgetResizable(True)
        self._records_host = QWidget()
        self._records_layout = QVBoxLayout(self._records_host)
        self._records_scroll.setWidget(self._records_host)
        layout.addWidget(self._records_scroll)

    def _records_payload(self):
        fp = getattr(self, "_fp", None)
        hit = self._payload_cache.get("records")
        if hit is not None and hit[0] == fp and fp is not None:
            return hit[1]
        payload = self._records_payload_uncached()
        self._payload_cache["records"] = (fp, payload)
        return payload

    def _records_payload_uncached(self):
        live = self.game
        hist = safe_call(lambda: getattr(live, "league_history", None), context="stats/get_league_history")
        if hist is None:
            hist = safe_call(lambda: getattr(_resolve_gm(live), "league_history", None), context="stats/get_league_history")
        if hist is None:
            return {"teams": [], "champions": [], "empty": True}
        fr = safe_call(lambda: hist.franchise_records, context="stats/get_franchise_records")
        if fr is None:
            return {"teams": [], "champions": [], "empty": True}

        def _fmt_rec(rec):
            if not isinstance(rec, dict):
                return None
            v = rec.get("value", 0)
            try:
                v = round(float(v), 3) if float(v) != int(float(v)) \
                    else int(float(v))
            except Exception:
                pass
            return {"player": rec.get("player", "?"),
                    "player_id": rec.get("player_id"),
                    "value": v, "season": rec.get("season", "")}

        teams = []
        try:
            stores = [("career_records", "Skater — Career"),
                      ("season_records", "Skater — Single Season"),
                      ("goalie_career_records", "Goalie — Career"),
                      ("goalie_season_records", "Goalie — Single Season")]
            all_teams = set()
            for attr, _ in stores:
                all_teams |= set(safe_call(lambda: getattr(fr, attr, {}).keys(), [],
                                       context="stats/get_record_teams") or [])
            all_teams |= set(safe_call(lambda: getattr(
                fr, "team_season_records", {}).keys(), [],
                context="stats/get_record_teams") or [])
            for tname in sorted(all_teams):
                groups = []
                for attr, label in stores:
                    store = safe_call(lambda: getattr(fr, attr, {}).get(tname, {}), {},
                                  context="stats/get_record_store") or {}
                    cats = []
                    for cat, rec in store.items():
                        r = _fmt_rec(rec)
                        if r:
                            r["category"] = _RECORD_LABELS.get(
                                cat, cat.replace("_", " ").title())
                            cats.append(r)
                    if cats:
                        groups.append({"label": label, "records": cats})
                tstore = safe_call(lambda: getattr(
                    fr, "team_season_records", {}).get(tname, {}), {},
                    context="stats/get_team_record_store") or {}
                tcats = []
                for cat, rec in tstore.items():
                    r = _fmt_rec(rec)
                    if r:
                        r["category"] = _TEAM_RECORD_LABELS.get(
                            cat, cat.replace("_", " ").title())
                        tcats.append(r)
                if tcats:
                    groups.append({"label": "Team — Single Season",
                                   "records": tcats})
                if groups:
                    teams.append({"team": tname, "groups": groups})
        except Exception:
            pass

        champions = []
        try:
            for s in hist.champions_list():
                champions.append({"year": s.get("year"),
                                  "champion": s.get("champion"),
                                  "runner_up": s.get("runner_up"),
                                  "series": s.get("series_score"),
                                  "smythe": s.get("conn_smythe")})
        except Exception:
            pass
        return {"teams": teams, "champions": champions,
                "empty": not teams and not champions}

    def _render_records(self):
        clear_layout(self._records_layout)
        data = self._records_payload()
        champs = data["champions"]
        latest = champs[-1] if champs else None
        self._records_layout.addWidget(soul_hero(
            "Franchise Records",
            (f"Latest champions: {latest['champion']} "
             f"({latest['year']}). Your club's record book is first; "
             "every other franchise follows."
             if latest else
             "No completed seasons yet — the record book is written "
             "as seasons finish. Your club's book is first."),
            [("Cups on record", len(champs)),
             ("Record books", len(data["teams"])),
             ("Latest champion", latest["champion"] if latest else "—")],
            self._accent()))
        if champs:
            from collections import Counter
            cups = Counter(str(c["champion"]) for c in champs
                           if c.get("champion"))
            top_cups = cups.most_common(6)
            if top_cups:
                self._records_layout.addWidget(heatmap_panel(
                    "Stanley Cups by club",
                    [{"rank": i + 1, "label": name, "team": name,
                      "value": n, "max": top_cups[0][1],
                      "right": f"{n} Cup" + ("s" if n != 1 else ""),
                      "colour": frac_colour(n / top_cups[0][1]),
                      "pill": "DYNASTY" if i == 0 else frac_word(
                          n / top_cups[0][1]),
                      "pill_kind": "gold" if i == 0 else "info"}
                     for i, (name, n) in enumerate(top_cups)],
                    self._accent()))
        elif data["teams"]:
            counts = sorted(
                ((tm["team"], sum(len(g["records"])
                                   for g in tm["groups"]))
                 for tm in data["teams"]), key=lambda x: -x[1])[:6]
            if counts and counts[0][1] > counts[-1][1]:
                self._records_layout.addWidget(heatmap_panel(
                    "Records on file by club",
                    [{"rank": i + 1, "label": name, "team": name,
                      "value": n, "max": counts[0][1],
                      "right": f"{n} records",
                      "colour": frac_colour(n / counts[0][1]),
                      "pill": frac_word(n / counts[0][1]),
                      "pill_kind": "gold" if i == 0 else "info"}
                     for i, (name, n) in enumerate(counts)],
                    self._accent()))

        # champions card
        champ_box = QGroupBox("Stanley Cup Champions")
        cv = QVBoxLayout(champ_box)
        ct = self._make_table(["Season", "Champion", "Runner-up", "Series",
                               "Conn Smythe"])
        ct.setRowCount(len(data["champions"]))
        for i, r in enumerate(data["champions"]):
            vals = [str(r["year"] or ""), str(r["champion"] or "—"),
                    str(r["runner_up"] or "—"), str(r["series"] or "—"),
                    str(r["smythe"] or "—")]
            for c, val in enumerate(vals):
                ct.setItem(i, c, QTableWidgetItem(val))
        fit_table_weights(ct, [1.1, 3.0, 3.0, 1.2, 2.6])
        ct.setSortingEnabled(True)
        cv.addWidget(ct if data["champions"] else self._empty(
            "No completed seasons on record yet."))
        self._records_layout.addWidget(champ_box)

        if not data["teams"]:
            self._records_layout.addWidget(self._empty(
                "The record book is empty — records are written as seasons "
                "complete."))
        _user = user_team(self.game)
        _uname = getattr(_user, "team_name", "") if _user else ""
        for tm in sorted(data["teams"],
                         key=lambda tm: tm["team"] != _uname):
            box = QGroupBox(f"{tm['team']} · Franchise records"
                            + (" · your club"
                               if tm["team"] == _uname else ""))
            bv = QVBoxLayout(box)
            for g in tm["groups"]:
                bv.addWidget(QLabel(f"<b>{g['label']}</b>"))
                t = self._make_table(["Category", "Holder", "Value"])
                t.setRowCount(len(g["records"]))
                for i, r in enumerate(g["records"]):
                    cat = r["category"] + \
                        (f"  ({r['season']})" if r.get("season") else "")
                    t.setItem(i, 0, QTableWidgetItem(cat))
                    t.setItem(i, 1, QTableWidgetItem(str(r["player"])))
                    val = SortItem(str(r["value"]), r["value"]) \
                        if isinstance(r["value"], (int, float)) \
                        else QTableWidgetItem(str(r["value"]))
                    val.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    t.setItem(i, 2, val)
                fit_table_weights(t, [4.5, 4.5, 1.1])
                t.setSortingEnabled(True)
                bv.addWidget(t)
            self._records_layout.addWidget(box)
        self._records_layout.addStretch()

    # -- tab 4: NHL records -------------------------------------------------------

    def _build_nhl_records(self, page):
        layout = QVBoxLayout(page)
        self._nhlrec_tabs = QTabWidget()
        layout.addWidget(self._nhlrec_tabs)
        self._nhlrec_pages = {}
        for key, label in [("season", "One season"),
                           ("career", "Career"),
                           ("team", "Clubs and streaks"),
                           ("special", "Special"),
                           ("chase", "On the chase"),
                           ("achievements", "Broken this career")]:
            pg = QWidget()
            pg.setLayout(QVBoxLayout())
            self._nhlrec_tabs.addTab(pg, label)
            self._nhlrec_pages[key] = pg
        self._nhlrec_tabs.currentChanged.connect(self._on_nhlrec_tab)

    def _on_nhlrec_tab(self, idx):
        if not 0 <= idx < len(self._NHLREC_KEYS):
            return
        self.rtab = self._NHLREC_KEYS[idx]
        if self._nhlrec_tabs.currentIndex() != idx:
            self._nhlrec_tabs.blockSignals(True)
            self._nhlrec_tabs.setCurrentIndex(idx)
            self._nhlrec_tabs.blockSignals(False)
        self._render_nhl_records()
        self._dirty_tabs.discard(3)

    def _nhl_records_payload(self):
        # Chase scan over all rosters was recomputed per subtab.
        fp = getattr(self, "_fp", None)
        hit = self._payload_cache.get("nhlrec")
        if hit is not None and hit[0] == fp and fp is not None:
            return hit[1]
        payload = self._nhl_records_payload_uncached()
        self._payload_cache["nhlrec"] = (fp, payload)
        return payload

    def _nhl_records_payload_uncached(self):
        gm = _resolve_gm(self.game)
        rm = safe_call(lambda: getattr(gm, "record_manager", None), context="stats/get_record_manager")
        nhl = safe_call(lambda: getattr(rm, "nhl_records", None), context="stats/get_nhl_records")
        records = safe_call(lambda: dict(getattr(nhl, "records", None) or {}), {},
                        context="stats/get_nhl_record_dict") or {}
        if not records:
            return {"empty": True, "season": [], "career": [], "team": [],
                    "special": [], "chase": [], "achievements": [], "total": 0}

        def _entry(e):
            try:
                return {"player": getattr(e, "player_name", "?"),
                        "value": getattr(e, "value", 0),
                        "season": getattr(e, "season", ""),
                        "team": getattr(e, "team", ""),
                        "games": getattr(e, "games_played", None),
                        "info": getattr(e, "additional_info", "") or ""}
            except Exception:
                return None

        def _label(key):
            return key.replace("single_season_", "").replace("career_", "") \
                .replace("team_", "").replace("_", " ").title()

        season, career, team_recs, special = [], [], [], []
        for key, rec in records.items():
            try:
                main = (getattr(rec, "single_season", None)
                        or getattr(rec, "all_time", None) or rec)
                row = {"key": key, "label": _label(key),
                       "record": _entry(main)}
                rookie = getattr(rec, "rookie_record", None)
                if rookie is not None:
                    row["rookie_record"] = _entry(rookie)
                if key.startswith("single_season_"):
                    season.append(row)
                elif key.startswith("career_"):
                    career.append(row)
                elif key.startswith("team_"):
                    team_recs.append(row)
                else:
                    special.append(row)
            except Exception:
                continue

        # Record chase: players >= 25% toward a season record.
        chase = []
        try:
            pairs = getattr(self, "_leader_pairs", None) or \
                _leader_players(self.game)[0]
            chase_cats = [
                ("single_season_goals", "Goals",
                 lambda p: int(_pstat(p, "goals") or 0)),
                ("single_season_assists", "Assists",
                 lambda p: int(_pstat(p, "assists") or 0)),
                ("single_season_points", "Points",
                 lambda p: (int(_pstat(p, "goals") or 0)
                            + int(_pstat(p, "assists") or 0))),
                ("single_season_wins", "Wins",
                 lambda p: int(_pstat(p, "wins") or 0)),
                ("single_season_shutouts", "Shutouts",
                 lambda p: int(_pstat(p, "shutouts") or 0)),
            ]
            for key, label, fn in chase_cats:
                rec = records.get(key)
                entry = (getattr(rec, "single_season", None)
                         or getattr(rec, "all_time", None) or rec)
                target = getattr(entry, "value", 0) or 0
                if not target:
                    continue
                for p, tname in pairs:
                    try:
                        cur = fn(p)
                        if cur <= 0:
                            continue
                        pct = cur / target * 100
                        if pct >= 25.0:
                            chase.append({
                                "player": p,
                                "name": safe_call(lambda: getattr(
                                    p, "full_name", "?"), "?",
                                    context="stats/get_full_name"),
                                "team": tname,
                                "pos": _clean_position(
                                    getattr(p, "primary_position", "")),
                                "record": label, "current": cur,
                                "target": target, "needed": target - cur,
                                "pct": round(pct, 1)})
                    except Exception:
                        continue
            chase.sort(key=lambda c: -c["pct"])
            chase = chase[:20]
        except Exception:
            pass

        achievements = []
        try:
            for r in safe_call(lambda: rm.get_recent_records(20), [], context="stats/get_recent_records") or []:
                if isinstance(r, dict):
                    achievements.append({
                        "date": str(r.get("date", "") or ""),
                        "player": str(r.get("player",
                                            r.get("player_name", "")) or ""),
                        "record": str(r.get("record",
                                            r.get("record_type", "")) or ""),
                        "value": r.get("value", ""),
                        "previous": r.get("previous", "")})
        except Exception:
            pass
        return {"empty": False, "season": season, "career": career,
                "team": team_recs, "special": special, "chase": chase,
                "achievements": achievements,
                "total": len(season) + len(career) + len(team_recs)
                + len(special)}

    def _nearest(self, key):
        """(player, his number, games left or None) closest to an NHL
        record held by one man."""
        from league_history import career_totals
        from .history_book import this_season
        in_net = key.endswith(("wins", "shutouts", "saves"))
        career = key.startswith("career_")
        cat = key.replace("single_season_", "").replace("career_", "")
        if cat not in ("goals", "assists", "points", "wins", "shutouts",
                       "saves", "games", "shots"):
            return None, 0, None
        best, top, club = None, 0, None
        for p, _name, t in self._nhl_men():
            if cat != "games" and \
                    (_clean_position(p.primary_position) == "G") != in_net:
                continue
            v = int(career_totals(p).get(
                "games_played" if cat == "games" else cat, 0) or 0) \
                if career else this_season(p, cat)
            if v > top:
                best, top, club = p, v, t
        if career or club is None:
            return best, top, None
        length = int(getattr(_resolve_gm(self.game).league,
                             "season_games_count", 0) or 82)
        return best, top, max(0, length - int(club.games_played or 0))

    def _nhl_men(self):
        league = getattr(_resolve_gm(self.game), "league", None)
        return [(p, t.team_name, t)
                for t in getattr(league, "teams", None) or []
                for p in getattr(t, "roster", None) or []]

    def _record_cards(self, pg, data):
        """One card a record: who holds it, and who is after it."""
        from .history_book import record_card
        rows = list(data.get(self.rtab, []))
        if self.rtab == "team":
            rows += data.get("special", [])
        names = {"gaa": "Goals against average", "pim": "Penalty minutes",
                 "games_goalie": "Games in net",
                 "save_percentage": "Save percentage",
                 "plus_minus": "Plus-minus"}
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        host = QWidget()
        grid = QGridLayout(host)
        grid.setContentsMargins(0, 0, 4, 0)
        grid.setSpacing(10)
        area.setWidget(host)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        for i, r in enumerate(rows):
            e, key = r["record"], r["key"]
            bare = key.replace("single_season_", "").replace(
                "career_", "").replace("team_", "")
            label = names.get(bare) or bare.replace("_", " ").capitalize()
            notes = []
            rookie = r.get("rookie_record")
            if rookie:
                notes.append(f"Rookie: {rookie['player']}, "
                             f"{rookie['value']:,} ({rookie['season']})")
            if r in data.get("special", ()) and e.get("info"):
                notes.append(e["info"])
            man, now, left = self._nearest(key)
            if self.rtab == "team":
                near = self._nearest_club(key)
                if near:
                    notes.append(near)
            when = f"{e['team']}, {e['season']}"
            grid.addWidget(record_card(
                label, {"value": e["value"], "player": e["player"],
                        "season": when}, man, now, left,
                self._open_player, nobody="", notes=notes), i // 3, i % 3)
        grid.setRowStretch(len(rows) // 3 + 1, 1)
        pg.layout().addWidget(area if rows else self._empty(
            "Nothing in this book yet. It fills as seasons are played."), 1)

    def _nearest_club(self, key):
        league = getattr(_resolve_gm(self.game), "league", None)
        what = {"team_most_wins": "wins", "team_most_goals": "goals_for",
                "team_most_points": "points"}.get(key)
        clubs = [t for t in getattr(league, "teams", None) or []
                 if int(getattr(t, "wins", 0) or 0)]
        if not what or not clubs:
            return ""

        def n(t):
            if what == "points":
                return 2 * int(t.wins or 0) + int(t.ot_losses or 0)
            return int(getattr(t, what, 0) or 0)
        best = max(clubs, key=n)
        return f"Closest now: {best.team_name}, {n(best)}"

    def _render_nhl_records(self):
        self._fp = _state_fingerprint(self.game)
        key = (self._fp, self._subkey(3))
        if self._rendered_key.get(self._page_id(3)) == key and \
                self._nhlrec_pages[self.rtab].layout().count() > 0:
            return
        data = self._nhl_records_payload()
        pg = self._nhlrec_pages[self.rtab]
        clear_layout(pg.layout())

        _titles = {"season": "Season Records", "career": "Career Records",
                   "team": "Team Records", "special": "Special Records",
                   "chase": "Record Chase",
                   "achievements": "Achievements"}
        _rows_now = data.get(self.rtab, [])
        if self.rtab == "chase":
            _story = (f"{_rows_now[0]['name']} is "
                      f"{_rows_now[0]['pct']}% of the way to the "
                      f"{_rows_now[0]['record']} record."
                      if _rows_now else
                      "Nobody is 25% of the way to a season record yet.")
        elif self.rtab == "achievements":
            _story = (f"{len(_rows_now)} records broken this career."
                      if _rows_now else
                      "No records broken yet this career.")
        else:
            _story = {
                "season": "The marks, and who is closest to them tonight.",
                "career": "A lifetime's work, and the active man nearest.",
                "team": "The best any club has managed.",
            }.get(self.rtab, "The ones people still talk about.")
        head = QLabel(_titles.get(self.rtab, "NHL Records"))
        style_text(head, "text_strong", 17, 800)
        said = QLabel(_story)
        style_text(said, "text_soft", 13)
        pg.layout().addWidget(head)
        pg.layout().addWidget(said)
        if self.rtab == "chase" and _rows_now:
            pg.layout().addWidget(heatmap_panel(
                "Closest to history",
                [{"label": r["name"], "sub": r["record"],
                  "player": r.get("player"), "team": r.get("team", ""),
                  "value": r["pct"], "max": 100,
                  "right": f"{r['current']}/{r['target']} · {r['pct']}%",
                  "colour": frac_colour(r["pct"] / 100.0),
                  "pill": ("ON THE BRINK" if r["pct"] >= 90 else
                           "CHASING" if r["pct"] >= 60 else "DISTANT"),
                  "pill_kind": ("gold" if r["pct"] >= 90 else
                                "warn" if r["pct"] >= 60 else "info")}
                 for r in _rows_now[:6]], self._accent()))
        if self.rtab == "chase":
            t = self._make_table([])
            t.setColumnCount(7)
            t.setHorizontalHeaderLabels(["#", "Player", "Record", "Current",
                                         "Target", "Needed", "Progress"])
            rows = data["chase"]
            t.setRowCount(len(rows))
            t._row_players = {}
            for i, r in enumerate(rows):
                t.setItem(i, 0, SortItem(str(i + 1), i + 1))
                nm_item = QTableWidgetItem(
                    f"{r['name']}  ·  {r['pos']}  ·  {r['team']}")
                if r.get("player") is not None:
                    nm_item.setData(Qt.UserRole + 7, r["player"])
                t.setItem(i, 1, nm_item)
                if r.get("player") is not None:
                    from .base import decorate_player_row
                    decorate_player_row(t, i, r["player"], 1, None, None)
                t.setItem(i, 2, QTableWidgetItem(r["record"]))
                for j, k in enumerate(("current", "target", "needed"),
                                      start=3):
                    it = SortItem(str(r[k]), r[k])
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    t.setItem(i, j, it)
                t.setItem(i, 6, SortItem(f"{r['pct']}%", r["pct"]))
                if r.get("player") is not None:
                    t._row_players[i] = r["player"]
            fit_table_weights(t, [0.45, 4.2, 1.8, 1.1, 1.1, 1.1, 1.3])
            t.setSortingEnabled(True)
            pg.layout().addWidget(self._card(
                "Record Chase · 25%+ progress toward a record", t))
        elif self.rtab == "achievements":
            t = self._make_table([])
            t.setColumnCount(5)
            t.setHorizontalHeaderLabels(["Date", "Player", "Record",
                                         "New Value", "Previous"])
            rows = data["achievements"]
            t.setRowCount(len(rows))
            t._row_players = {}
            for i, r in enumerate(rows):
                vals = [r["date"], r["player"], r["record"],
                        str(r["value"]), str(r["previous"])]
                for c, val in enumerate(vals):
                    t.setItem(i, c, QTableWidgetItem(val))
            fit_table_weights(t, [1.4, 3.2, 3.0, 1.4, 1.6])
            t.setSortingEnabled(True)
            pg.layout().addWidget(self._card(
                "Achievements · records broken this career", t))
        else:
            self._record_cards(pg, data)

        self._rendered_key[self._page_id(3)] = key

    # -- tab 5: xG analytics ----------------------------------------------------

    def _build_xg(self, page):
        layout = QVBoxLayout(page)
        self._xg_scroll = QScrollArea()
        self._xg_scroll.setWidgetResizable(True)
        self._xg_host = QWidget()
        self._xg_layout = QVBoxLayout(self._xg_host)
        self._xg_scroll.setWidget(self._xg_host)
        layout.addWidget(self._xg_scroll)

    @staticmethod
    def _zone_from_coords(x, y, attacking_right=True):
        x, y = float(x or 0), float(y or 0)
        dist = ((100 - x) ** 2 + y ** 2) ** 0.5 if attacking_right \
            else ((x) ** 2 + y ** 2) ** 0.5
        ax = 100 - x if attacking_right else x
        if dist <= 12:
            return "crease"
        if abs(y) <= 15 and ax <= 30:
            return "low_slot"
        if abs(y) <= 30 and ax <= 55:
            return "high_slot"
        if ax <= 70 and abs(y) > 15:
            return "right_circle" if y < 0 else "left_circle"
        if ax <= 100:
            return "point"
        if ax <= 130:
            return "right_wing" if y < 0 else "left_wing"
        return "behind_net"

    def _render_xg(self):
        clear_layout(self._xg_layout)
        gm = _resolve_gm(self.game)
        store = safe_call(lambda: getattr(gm, "shot_chart_store", None), context="stats/get_shot_chart_store")
        games = safe_call(lambda: list(getattr(store, "games", []) or []), [], context="stats/load_shot_chart_games") or []
        if not games:
            self._xg_layout.addWidget(self._empty(
                "No tracked games yet — watch a game to generate analytics."))
            return
        g = games[-1]
        home = g.get("home", "Home"); away = g.get("away", "Away")
        shots = g.get("shots", []) or []
        try:
            import analytics as _an
            xg_fn = _an.shot_xg
        except Exception:
            xg_fn = None
        total_xg, n_goals = 0.0, 0
        zone_counts, zone_xg = {}, {}
        for s in shots:
            try:
                side = str(s.get("side", "")).lower()
                zone = self._zone_from_coords(s.get("x"), s.get("y"),
                                              attacking_right=side in
                                              ("right", "r", "away"))
                xg = xg_fn(zone) if xg_fn else 0.0
                total_xg += xg
                zone_counts[zone] = zone_counts.get(zone, 0) + 1
                zone_xg[zone] = round(zone_xg.get(zone, 0.0) + xg, 2)
                if str(s.get("result", "")).lower() == "goal":
                    n_goals += 1
            except Exception:
                continue

        self._xg_layout.addWidget(soul_hero(
            "Expected Goals",
            f"Archived game · {away} @ {home}"
            f"{' · ' + str(g.get('date')) if g.get('date') else ''}. "
            "Archived shot charts predate team attribution, so xG is "
            "game-wide — watch a game live for the per-team split.",
            [("xG", f"{total_xg:.2f}"), ("Shots", len(shots)),
             ("Goals", n_goals),
             ("xG / shot", f"{total_xg / len(shots):.2f}"
              if shots else "—")], self._accent()))
        gid = g.get("game_id")
        if gid:
            chart_btn = QPushButton("View shot chart")
            chart_btn.setObjectName("primary-btn")
            chart_btn.clicked.connect(
                lambda _=False, _gid=gid: self._open_shot_chart(_gid))
            self._xg_layout.addWidget(chart_btn)
        zt = self._make_table(["Zone", "Shots", "xG"])
        rows = sorted(zone_counts.items(), key=lambda kv: -kv[1])
        zt.setRowCount(len(rows))
        zt._row_players = {}
        for i, (z, c) in enumerate(rows):
            zt.setItem(i, 0, QTableWidgetItem(z.replace("_", " ")))
            zt.setItem(i, 1, SortItem(str(c), c))
            zt.setItem(i, 2, SortItem(f"{zone_xg.get(z, 0.0):.2f}",
                                       zone_xg.get(z, 0.0)))
        fit_table_weights(zt, [3.0, 1.4, 1.4])
        zt.setSortingEnabled(True)
        if rows:
            self._xg_layout.addWidget(heatmap_panel(
                "Where the shots came from",
                [{"label": z.replace("_", " ").title(), "value": c,
                  "max": rows[0][1],
                  "right": f"{c} shots · {zone_xg.get(z, 0.0):.2f} xG",
                  "colour": frac_colour(c / rows[0][1]),
                  "pill": ("HOT ZONE" if i == 0 else
                           frac_word(c / rows[0][1])),
                  "pill_kind": "bad" if i == 0 else "info"}
                 for i, (z, c) in enumerate(rows)], self._accent()))
        self._xg_layout.addWidget(self._card("Shot Quality by Zone", zt))
        self._xg_layout.addStretch()

    def _open_shot_chart(self, game_id):
        """Open the registered shot chart viewer for an archived game.

        Wires the stats xG tab to the shot_chart_viewer screen with the
        real game context (Team H fix: set_view had zero callers).
        """
        self.navigate_to("shot_chart_viewer")
        try:
            scroll = getattr(self.main_window, "_screens", {}).get(
                "shot_chart_viewer")
            inner = scroll.widget() if scroll is not None \
                and hasattr(scroll, "widget") else None
            if inner is not None and hasattr(inner, "set_view"):
                inner.set_view(game_id=game_id)
        except Exception:
            pass

    # -- refresh -----------------------------------------------------------------

    def refresh(self):
        # The visible sub-tab is the truth: re-sync the model keys
        # from the widgets so a refresh can never render (and mark
        # rendered) a different sub-page than the one on screen.
        try:
            self.ltab = self._LEADER_KEYS[
                self._leader_tabs.currentIndex()]
        except Exception:
            pass
        try:
            self.rtab = self._NHLREC_KEYS[
                self._nhlrec_tabs.currentIndex()]
        except Exception:
            pass
        self._dirty_tabs = set(range(5))
        store = getattr(_resolve_gm(self.game), "shot_chart_store", None)
        self.tabs.setTabVisible(4, bool(getattr(store, "games", None)))
        # The clubs' page shows the special ones too.
        self._nhlrec_tabs.setTabVisible(
            self._NHLREC_KEYS.index("special"), False)
        self._nhlrec_tabs.setTabVisible(
            self._NHLREC_KEYS.index("achievements"),
            bool(self._nhl_records_payload()["achievements"]))
        self._render_tab(self.tabs.currentIndex())
