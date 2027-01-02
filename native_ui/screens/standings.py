"""Standings screen: league standings with 4 tabs (overview, team analytics,
division analysis, divisions grid).

Native port of web_ui/templates/standings.html +
web_ui/screens/standings.py + web_ui/static/js/standings.js. Calls the game
object DIRECTLY -- no Flask/HTTP, no JSON.

Game attributes used (all real, same as the web bridge read):
  - game / game.game_manager -> gm.league
  - league.standings (dict: team name -> {W, L, OTL, RW, ROW, Points})
  - league.teams (list of Team: team_name, conference, division,
    goals_for, goals_against, is_user_team, power_play_pct,
    penalty_kill_pct, team_gaa, team_save_pct)
  - gm.game_results (streak derived here; Team has no streak attr)
  - league.user_team
"""

from engine_contract import regular_season_results
from native_ui.safe import safe_call
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QPushButton, QScrollArea, QTableWidget, QTableWidgetItem,
    QTabWidget, QVBoxLayout, QWidget, QHeaderView,
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from native_ui.skin import QColor

from .base import BaseScreen, clear_layout, team_icon
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_text
from native_ui.palette import semantic
from native_ui.team_colors import abbr, colors, readable_on_dark
from native_ui.widgets.race_lines import (
    RaceLines, head_to_head, played, races)
from managed_leagues import playoff_places, regulation_bonus


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _resolve_gm(game):
    return safe_call(lambda: getattr(game, "game_manager", None), context="standings/get_game_manager") or game


def _league(game):
    gm = _resolve_gm(game)
    return safe_call(lambda: gm.league, context="standings/load_league")


# Canonical NHL alignment (mirrors nhl_teams.py / database_generator.py).
# league.teams holds NHL + AHL shells (64) after generation; the standings
# screen is the NHL table, so AHL clubs are filtered out here -- the one
# place every standings tab (and the hub division panel) reads rows from.
_NHL_DIVISIONS = ("Atlantic", "Metropolitan", "Central", "Pacific")
_NHL_ALIGNMENT = {}
for _div, _conf, _names in (
    ("Atlantic", "Eastern", ("Boston Bruins", "Buffalo Sabres",
     "Detroit Red Wings", "Florida Panthers", "Montreal Canadiens",
     "Montr\u00e9al Canadiens", "Ottawa Senators", "Tampa Bay Lightning",
     "Toronto Maple Leafs")),
    ("Metropolitan", "Eastern", ("Carolina Hurricanes",
     "Columbus Blue Jackets", "New Jersey Devils", "New York Islanders",
     "NY Islanders", "New York Rangers", "NY Rangers",
     "Philadelphia Flyers", "Pittsburgh Penguins", "Washington Capitals")),
    ("Central", "Western", ("Chicago Blackhawks", "Colorado Avalanche",
     "Dallas Stars", "Minnesota Wild", "Nashville Predators",
     "St. Louis Blues", "Utah Hockey Club", "Utah Mammoth",
     "Winnipeg Jets")),
    ("Pacific", "Western", ("Anaheim Ducks", "Calgary Flames",
     "Edmonton Oilers", "Los Angeles Kings", "San Jose Sharks",
     "Seattle Kraken", "Vancouver Canucks", "Vegas Golden Knights")),
):
    for _n in _names:
        _NHL_ALIGNMENT[_n] = (_div, _conf)


def _is_nhl_team(t, name=""):
    """True for NHL clubs; False for AHL shells in league.teams.

    AHL shells carry league_level 2 / league_name 'American Hockey
    League' (ahl_league._is_ahl_shell) and a parent_team. Expansion or
    renamed NHL clubs (unknown name, real division) still pass.
    """
    try:
        if int(getattr(t, "league_level", 1) or 1) == 2:
            return False
    except Exception:
        pass
    if "american" in str(getattr(t, "league_name", "") or "").lower():
        return False
    if name in _NHL_ALIGNMENT:
        return True
    div = str(getattr(t, "division", "") or "")
    if div in _NHL_DIVISIONS:
        return True
    # No NHL division and not a known NHL club: a farm shell (or other
    # non-NHL team) -- it belongs on the AHL screen, not here.
    return getattr(t, "parent_team", None) is None and bool(div)



def _streaks_by_team(game):
    """{team_name: 'W8'/'L3'} derived from gm.game_results (regular
    season only; OTL counts as a loss). Team objects have no `streak`
    attribute at all (0/64 truthy in the lane D in-season save), so
    reading t.streak rendered "—" for every club all season."""
    gm = _resolve_gm(game)
    seq = {}
    for r in regular_season_results(gm):
        hn = str(getattr(r.get("home_team"), "team_name",
                         r.get("home_team")) or "")
        an = str(getattr(r.get("away_team"), "team_name",
                         r.get("away_team")) or "")
        wn = str(getattr(r.get("winner"), "team_name",
                         r.get("winner")) or "")
        if not hn or not an:
            continue
        if not wn:  # fall back to the score
            hs, aws = r.get("home_score"), r.get("away_score")
            if hs is None or aws is None or hs == aws:
                continue
            wn = hn if hs > aws else an
        for tm in (hn, an):
            seq.setdefault(tm, []).append("W" if wn == tm else "L")
    out = {}
    for tm, results in seq.items():
        last, n = results[-1], 0
        for res in reversed(results):
            if res == last:
                n += 1
            else:
                break
        out[tm] = f"{last}{n}"
    return out


def _rich_team_rows(game):
    """One row per team: W/L/OTL/PTS, GF/GA/diff, PT%, streak, conf/div.
    Mirrors the web bridge's _rich_team_rows."""
    league = _league(game)
    if league is None:
        return [], None
    table = safe_call(lambda: dict(league.standings), {}, context="standings/load_standings") or {}
    teams = safe_call(lambda: list(league.teams), [], context="standings/load_teams") or []
    _ut = getattr(game, "user_team", None) or getattr(league, "user_team", None)
    user_team_name = getattr(_ut, "team_name", None)
    # A GM outside the NHL reads his own league's table.
    from managed_leagues import is_managed
    own_league = getattr(_ut, "league_name", "")
    if not is_managed(own_league):
        own_league = ""
    streaks = _streaks_by_team(game)
    # RW/ROW for rows written before they were tracked: derive from
    # retained game_results OT/SO flags (engine_contract).
    derived = {}
    try:
        import engine_contract as _ec
        gm = _resolve_gm(game)
        derived = _ec.rw_row_from_results(
            getattr(gm, "game_results", None))
    except Exception:
        derived = {}

    rows = []
    for t in teams:
        try:
            name = safe_call(lambda: t.team_name, "", context="standings/load_team_name")
            if not name or not (
                    t.league_name == own_league if own_league
                    else _is_nhl_team(t, name)):
                continue
            row = safe_call(lambda: table.get(name), {}, context="standings/get_table_get_name") or {}
            w = safe_call(lambda: int(row.get("W", 0) or 0), 0, context="standings/get_W")
            l = safe_call(lambda: int(row.get("L", 0) or 0), 0, context="standings/get_L")
            otl = safe_call(lambda: int(row.get("OTL", 0) or 0), 0, context="standings/get_OTL")
            pts = safe_call(lambda: int(row.get("Points", 0) or 0), 0, context="standings/get_Points")
            _der = derived.get(name, {})
            rw = int(row["RW"]) if row.get("RW") is not None else \
                min(int(_der.get("RW", 0) or 0), w)
            row_ = int(row["ROW"]) if row.get("ROW") is not None else \
                min(max(int(_der.get("ROW", 0) or 0), rw), w)
            gf = safe_call(lambda: int(getattr(t, "goals_for", 0) or 0), 0, context="standings/get_goals_for")
            ga = safe_call(lambda: int(getattr(t, "goals_against", 0) or 0), 0, context="standings/get_goals_against")
            gp = w + l + otl
            _roster = safe_call(lambda: list(getattr(t, "roster", None) or []),
                                [], context="standings/load_roster") or []
            _ovrs = []
            for _p in _roster:
                try:
                    _ovrs.append(int(_p.overall_rating() or 0))
                except Exception:
                    pass
            _ovrs.sort(reverse=True)
            _proj = round(sum(_ovrs[:18]) / max(1, len(_ovrs[:18])), 1) \
                if _ovrs else 0.0
            rows.append({
                "name": name, "proj": _proj,
                # Real division/conference: team attrs first, canonical
                # alignment as fallback (never DIV=UNKN for an NHL club).
                "division": (safe_call(lambda: t.division, "", context="standings/load_division")
                             or _NHL_ALIGNMENT.get(name, ("", ""))[0]),
                "conf": (safe_call(lambda: t.conference, "", context="standings/load_conference")
                         or _NHL_ALIGNMENT.get(name, ("", ""))[1]),
                "gp": gp, "w": w, "l": l, "otl": otl, "pts": pts,
                "rw": rw, "row": row_,
                "gf": gf, "ga": ga, "diff": gf - ga,
                "pt_pct": round(pts / (gp * (2 + regulation_bonus(
                    getattr(t, "league_name", "")))), 3) if gp else 0.0,
                "streak": streaks.get(name) or safe_call(
                    lambda: getattr(t, "streak", "") or "", "",
                    context="standings/get_streak"),
                "is_user": (safe_call(lambda: bool(t.is_user_team), False, context="standings/load_is_user_team")
                            or name == user_team_name),
            })
            if is_managed(getattr(t, "league_name", "")):
                rows[-1]["division"] = rows[-1]["conf"] = ""   # one table
        except Exception:
            continue
    return rows, user_team_name


_STANDINGS_VIEWS = [
    "League Overview", "Eastern Conference", "Western Conference",
    "Wild Card Race", "Division Leaders", "Playoff Picture",
]


def _division_code(division):
    """Short DIV cell: NHL divisions keep their familiar truncation;
    fictional divisions use word initials (North Aurora -> NA) so
    North Aurora / North Boreal never both read NORT."""
    if division in _NHL_DIVISIONS:
        return division[:4].upper()
    initials = "".join(w[0] for w in division.split() if w)
    return (initials or division[:4]).upper()


def _conferences(rows):
    """Conference names present in the league, Eastern/Western first.
    Universe-pack leagues carry their own conferences (Aurora/Boreal…)."""
    seen = []
    for r in rows:
        conf = r.get("conf") or ""
        if conf and conf not in seen:
            seen.append(conf)
    seen.sort(key=lambda c: (0 if c == "Eastern" else
                             1 if c == "Western" else 2, c))
    return seen


def _one_table(rows):
    """A league without conferences or divisions."""
    return bool(rows) and not any(r["conf"] or r["division"] for r in rows)


def _standings_views(rows):
    if _one_table(rows):
        return ["League Overview"]
    return (["League Overview"]
            + [f"{c} Conference" for c in _conferences(rows)]
            + ["Wild Card Race", "Division Leaders", "Playoff Picture"])


def _sched_team_name(t):
    """A schedule entry's club as the standings name (Team or str)."""
    if t is None:
        return ""
    name = getattr(t, "team_name", None)
    return str(name if name is not None else t)


def _playoff_total(game):
    """Playoff field size: pack rules for universe leagues, else 16."""
    try:
        league = _league(game)
        pack = getattr(league, "universe_pack", None) or {}
        total = int((pack.get("rules") or {}).get("playoff_teams") or 16)
        return max(2, total)
    except Exception:
        return 16


def _nhl_key(r):
    """NHL tiebreak: PTS -> RW -> ROW -> W -> DIFF -> GF."""
    return (-r["pts"], -r.get("rw", 0), -r.get("row", 0), -r["w"],
            -r.get("diff", 0), -r.get("gf", 0), r["name"])


def _playoff_format(game):
    """How the bracket qualifies teams, so the standings views agree
    with it (Caleb's ruling, 2027-01-01): 'pack' (universe-pack field,
    straight conference ranking), 'conference' (classic top 8), or
    'divisional' (current NHL: top 3 per division + wild cards)."""
    try:
        league = _league(game)
        pack = getattr(league, "universe_pack", None)
        if isinstance(pack, dict) and (pack.get("rules") or {}).get(
                "playoff_teams"):
            return "pack"
        fmt = getattr(league, "playoff_format", "divisional")
        return fmt if fmt in ("divisional", "conference") else "divisional"
    except Exception:
        return "divisional"


def _playoff_berths(ordered, playoff_total=16, fmt="divisional"):
    """{conf: (berths, wild_pool)} mirroring playoff_system's rules.

    ``ordered`` is already ranked best-first. berths: [(row, label)] for
    every team in, in rank order (label "ATLA1" for a division berth,
    "WC1" for a wild card, "E3" for a straight conference seed).
    wild_pool: the conference's teams outside the division berths, in
    rank order (the wild card race), for the divisional format."""
    confs = _conferences(ordered)
    per_conf = max(1, playoff_total // max(1, len(confs)))
    out = {}
    for conf in confs:
        conf_rows = [r for r in ordered if r["conf"] == conf]
        if fmt != "divisional":
            out[conf] = ([(r, f"{conf[:1].upper()}{i + 1}")
                          for i, r in enumerate(conf_rows[:per_conf])], [])
            continue
        # playoff_system: the first two divisions by name get 3 berths.
        divs = sorted({r["division"] or "Unknown" for r in conf_rows})[:2]
        div_berth = {}
        for d in divs:
            for i, r in enumerate([x for x in conf_rows
                                   if (x["division"] or "Unknown") == d][:3]):
                div_berth[r["name"]] = f"{_division_code(d)}{i + 1}"
        pool = [r for r in conf_rows if r["name"] not in div_berth]
        n_wild = max(0, per_conf - len(div_berth))
        wild = {r["name"]: f"WC{i + 1}" for i, r in enumerate(pool[:n_wild])}
        berths = [(r, div_berth.get(r["name"]) or wild[r["name"]])
                  for r in conf_rows
                  if r["name"] in div_berth or r["name"] in wild]
        out[conf] = (berths, pool)
    return out


def _standings_view_teams(rows, view, playoff_total=16, fmt="divisional"):
    # Preseason: no points exist yet, so every view (overview,
    # conference, wild card, playoff picture) is the projected
    # order by roster strength -- labelled as such on screen,
    # never an alphabetical 0-0-0 table dressed as a race.
    if rows and all(r.get("gp", 0) == 0 for r in rows):
        by_points = sorted(rows, key=lambda r: (-r.get("proj", 0),
                                                r["name"]))
    else:
        by_points = sorted(rows, key=_nhl_key)
    confs = _conferences(rows)
    per_conf = max(1, playoff_total // max(1, len(confs)))
    if view.endswith(" Conference"):
        conf = view[:-len(" Conference")]
        return [r for r in by_points if r["conf"] == conf]
    if view == "Wild Card Race":
        # The bracket's rule: every team outside the division berths,
        # with the wild-card holders marked in the # column.
        out = []
        for conf, (berths, pool) in _playoff_berths(
                by_points, playoff_total, fmt).items():
            if fmt != "divisional":
                pool = [r for r in by_points if r["conf"] == conf][
                    max(0, per_conf - 2):per_conf + 4]
            held = {r["name"]: lab for r, lab in berths}
            for r in pool:
                r = dict(r)
                r["berth"] = held.get(r["name"], "")
                out.append(r)
        return out
    if view == "Division Leaders":
        seen = {}
        for r in by_points:
            div = r["division"] or "Unknown"
            if div not in seen:
                seen[div] = r
        return [seen[d] for d in sorted(seen)]
    if view == "Playoff Picture":
        # Exactly the teams the bracket would take today (Caleb's ruling:
        # division top 3 + wild cards, not top-N by conference).
        out = []
        for _conf, (berths, _pool) in _playoff_berths(
                by_points, playoff_total, fmt).items():
            for r, lab in berths:
                r = dict(r)
                r["berth"] = lab
                out.append(r)
        return out
    return by_points  # League Overview


def _apply_standings_sort(rows, sort):
    if rows and all(r.get("gp", 0) == 0 for r in rows):
        return sorted(rows, key=lambda r: (-r.get("proj", 0), r["name"]))
    if sort == "Wins":
        return sorted(rows, key=lambda r: (-r["w"], -r["pts"], r["name"]))
    if sort == "Goal Differential":
        return sorted(rows, key=lambda r: (-r["diff"], -r["pts"], r["name"]))
    return sorted(rows, key=_nhl_key)


def _team_analytics_rows(game, category):
    """Category table for the Team Analytics tab."""
    rows, user_team = _rich_team_rows(game)
    league = _league(game)
    teams_by_name = {}
    if league is not None:
        for t in (safe_call(lambda: list(league.teams), [], context="standings/load_teams") or []):
            n = safe_call(lambda: t.team_name, "", context="standings/load_team_name")
            if n:
                teams_by_name[n] = t

    # PP/PK/GAA/SV%: team objects carry no such attrs (old code read
    # power_play_pct etc. -> permanent 0.0). Derive from recorded
    # game_results team_stats; preseason/no-data stays 0.0 factual.
    # Audit2 #1: PP/PK via definitions_ledger -- canonical advantage
    # sequences separated from lightweight drawn opportunities, never
    # summed.  pp_provenance rides each row so drawn (Quick) rates are
    # labelled, not passed off as canonical PP%.
    agg = {}
    try:
        from definitions_ledger import season_special_teams_aggregate
        gm = _resolve_gm(game)
        rows_by_team = {}
        for res in regular_season_results(gm):
            for tname, ts in (res.get("team_stats") or {}).items():
                if not isinstance(ts, dict):
                    continue
                rows_by_team.setdefault(tname, []).append(ts)
                a = agg.setdefault(tname, {})
                a["saves"] = a.get("saves", 0) + int(ts.get("saves", 0) or 0)
        # Own loop name: rebinding `rows` here replaced the standings
        # rows below with one team's team_stats dicts (KeyError, empty tab).
        for tname, ts_rows in rows_by_team.items():
            agg.setdefault(tname, {})["special_teams"] = \
                season_special_teams_aggregate(ts_rows)
    except Exception as _ae:
        print(f"[standings] team_stats aggregate failed: {_ae}")
    out = []
    for r in rows:
        t = teams_by_name.get(r["name"])
        gp = max(1, r["gp"])
        a = agg.get(r["name"], {})
        _st = a.get("special_teams") or {}
        pp = _st.get("pp_pct") or 0.0
        pk = _st.get("pk_pct") or 0.0
        gaa_team = r["ga"] / gp if r["gp"] else 0.0
        saves = a.get("saves", 0)
        svp_team = (saves / (saves + r["ga"])) if (saves + r["ga"]) else 0.0
        gf, ga = r["gf"], r["ga"]
        out.append({
            "name": r["name"], "division": r["division"], "conf": r["conf"],
            "gp": r["gp"], "w": r["w"], "l": r["l"], "otl": r["otl"],
            "pts": r["pts"], "is_user": r["is_user"],
            "gf": gf, "ga": ga, "diff": r["diff"],
            "gf_gp": round(gf / gp, 2),
            "ga_gp": round(ga / gp, 2),
            "pp_pct": round(pp, 1), "pk_pct": round(pk, 1),
            "pp_provenance": _st.get("provenance", "no_data"),
            "pp_label": _st.get("pp_label", "PP% (no data)"),
            "team_gaa": round(gaa_team, 2),
            "team_sv_pct": round(svp_team, 3),
            "goal_share": round(gf / (gf + ga) * 100, 1) if (gf + ga) else 0.0,
            "pythag_pts": round(
                ((gf ** 2) / ((gf ** 2) + (ga ** 2)) if (gf or ga) else 0.5)
                * 2 * r["gp"], 1),
        })

    avgs = {}
    if out:
        for k in ("gf_gp", "ga_gp", "pp_pct", "pk_pct", "goal_share"):
            avgs[k] = round(sum(r[k] for r in out) / len(out), 2)

    if category == "Offensive Stats":
        out.sort(key=lambda r: (-r["gf_gp"], -r["gf"]))
    elif category == "Defensive Stats":
        out.sort(key=lambda r: (r["ga_gp"], r["ga"]))
    elif category == "Goaltending":
        out.sort(key=lambda r: (-r["team_sv_pct"], r["team_gaa"]))
    elif category == "Advanced Analytics":
        out.sort(key=lambda r: (-r["goal_share"], -r["diff"]))
    else:
        out.sort(key=lambda r: (-r["pts"], -r["w"]))
    return out, avgs, user_team


_TA_CATS = ["Overall Performance", "Offensive Stats", "Defensive Stats",
            "Goaltending", "Advanced Analytics"]
_TA_FILTERS = ["All Teams", "Eastern Conference", "Western Conference",
               "Division Rivals", "Playoff Teams"]
_TA_MODES = ["League Rankings", "vs League Average"]
_TA_COLS = {
    "Overall Performance": [("pts", "PTS"), ("w", "W"), ("diff", "+/-"),
                            ("goal_share", "Goal Share%")],
    "Offensive Stats": [("gf_gp", "GF/GP"), ("gf", "GF"), ("pp_pct", "PP%"),
                        ("goal_share", "Goal Share%")],
    "Defensive Stats": [("ga_gp", "GA/GP"), ("ga", "GA"), ("pk_pct", "PK%"),
                        ("diff", "+/-")],
    "Goaltending": [("team_sv_pct", "SV%"), ("team_gaa", "Team GAA"),
                    ("ga", "GA"), ("pk_pct", "PK%")],
    "Advanced Analytics": [("goal_share", "Goal Share%"), ("pythag_pts", "xPts"),
                           ("diff", "+/-"), ("pt_pct", "PT%")],
}
#: Figures where a small number is the good one.
_LESS_IS_BETTER = {"ga", "ga_gp", "team_gaa"}

_DIV_TYPES = ["Standings", "Head-to-Head", "Strength of Schedule",
              "Division vs League"]


def _fmt_num(v):
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else f"{v:.2f}"
    return str(v)


# ---------------------------------------------------------------------------
# screen
# ---------------------------------------------------------------------------


def _team_cell(name, is_user=False):
    """Club mark and name. The user's club gets a lit row (_wash_row)."""
    item = QTableWidgetItem(name)
    icon = team_icon(name, 24)
    if icon is not None:
        item.setIcon(icon)
    item.setData(Qt.UserRole, name)
    item.setForeground(QColor(TOKENS["text_strong"]))
    f = QFont(); f.setBold(True); item.setFont(f)
    return item


def _wash_row(t, row, name):
    bg = QColor(TOKENS["selection"])
    for c in range(t.columnCount()):
        it = t.item(row, c)
        if it is not None:
            it.setBackground(bg)


def _tint(item, share):
    """Shade a figure by where it stands among the clubs: 1 best, 0 worst."""
    tone = QColor(semantic("good" if share >= 0.5 else "bad"))
    tone.setAlpha(int(64 * abs(share - 0.5) * 2))
    item.setBackground(tone)


def _spread_columns(t):
    """Fill table width evenly (was: team col stretched, giant blank
    middle, numbers huddled at the right edge)."""
    for c in range(t.columnCount()):
        t.horizontalHeader().setSectionResizeMode(
            c, QHeaderView.Fixed if c in (0, 1) else QHeaderView.Stretch)
    if t.columnCount() > 1:
        t.setColumnWidth(0, 38)
        t.setColumnWidth(1, 238)

class StandingsScreen(BaseScreen):
    title = "Standings"

    def __init__(self, game, main_window, parent=None):
        # state (mirrors standings.js standState)
        self.view = "League Overview"
        self.sort = "Points"
        self.advanced = True
        self.ta_cat = "Overall Performance"
        self.ta_mode = "League Rankings"
        self.ta_filter = "All Teams"
        self.div = "All Divisions"
        self.div_type = "Standings"
        super().__init__(game, main_window, parent)

    def _build_body(self):
        self.tabs = QTabWidget()
        self._layout.addWidget(self.tabs)

        # --- tab 0: overview ---
        self._overview = QWidget()
        self.tabs.addTab(self._overview, "Standings")
        self._build_overview(self._overview)

        # --- tab 1: team analytics ---
        self._analytics = QWidget()
        self.tabs.addTab(self._analytics, "Team Analytics")
        self._build_analytics(self._analytics)

        # --- tab 2: division analysis ---
        self._division = QWidget()
        self.tabs.addTab(self._division, "Division Analysis")
        self._build_division(self._division)

        # --- tab 3: divisions grid ---
        self._grid = QWidget()
        self.tabs.addTab(self._grid, "Divisions")
        self._build_grid(self._grid)

        # Beta9 perf: refresh() rendered all 4 tabs and every tab
        # click re-ran it. Render visible tab only; dirty tabs build
        # fresh on switch (same visible content).
        self._dirty_tabs = set(range(4))
        self.tabs.currentChanged.connect(self._on_tab_changed)

    # -- shared pill row -----------------------------------------------------

    def _pill_row(self, values, current, on_change):
        """Horizontal row of checkable pill buttons."""
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        group = QButtonGroup(box)
        group.setExclusive(True)
        for v in values:
            b = QPushButton(v)
            from PySide6.QtWidgets import QSizePolicy as _QSP
            b.setSizePolicy(_QSP.Minimum, _QSP.Fixed)
            b.setCheckable(True)
            b.setChecked(v == current)
            b.setObjectName("chip-btn")
            b.clicked.connect(lambda checked, _v=v: on_change(_v))
            group.addButton(b)
            h.addWidget(b)
        h.addStretch()
        return box

    def _make_table(self, headers):
        t = QTableWidget()
        t.setColumnCount(len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        t.setSelectionBehavior(QTableWidget.SelectRows)
        t.verticalHeader().setVisible(False)
        # Density: team column stretches to fill width (was fixed
        # 320px leaving right 40% empty), compact 22px rows.
        t.horizontalHeader().setStretchLastSection(False)
        t.setAlternatingRowColors(True)
        t.verticalHeader().setDefaultSectionSize(22)
        # Table font/header density: shared theme style.
        return t

    def _open_team(self, name):
        try:
            self.main_window.open_team(name)
        except Exception:
            try:
                self.navigate_to("team")
            except Exception:
                modal.information(
                    self, "Team",
                    "The team screen is not available in this build yet.")

    # -- overview tab --------------------------------------------------------

    def _build_overview(self, page):
        layout = QVBoxLayout(page)

        ctl = QHBoxLayout()
        ctl.addWidget(QLabel("View"))
        self._view_pills = QWidget()
        self._view_pills.setLayout(QHBoxLayout())
        self._view_pills.layout().setContentsMargins(0, 0, 0, 0)
        ctl.addWidget(self._view_pills)
        ctl.addStretch()
        layout.addLayout(ctl)  # Lane C: two rows, pills clipped at 1280
        ctl = QHBoxLayout()
        ctl.addWidget(QLabel("Sort"))
        ctl.addWidget(self._pill_row(["Points", "Wins", "Goal Differential"],
                                     self.sort, self._on_sort))
        self._adv_check = QCheckBox("Advanced metrics")
        self._adv_check.setChecked(self.advanced)
        self._adv_check.toggled.connect(self._on_advanced)
        ctl.addWidget(self._adv_check)
        ctl.addStretch()
        layout.addLayout(ctl)

        self._pre_note = QLabel("")
        self._pre_note.setWordWrap(True)
        layout.addWidget(self._pre_note)
        self._overview_table = self._make_table([])
        self._overview_table.cellClicked.connect(
            lambda r, c: c == 1 and self._on_table_team_click(
                self._overview_table, r))  # Lane C: name column only
        layout.addWidget(self._overview_table)

    def _rebuild_view_pills(self, rows=None):
        lay = self._view_pills.layout()
        clear_layout(lay)
        views = _standings_views(rows) if rows else _STANDINGS_VIEWS
        if self.view not in views:
            self.view = "League Overview"
        pillbox = self._pill_row(views, self.view, self._on_view)
        inner = pillbox.layout()
        while inner.count():
            _item = inner.takeAt(0)
            _w = _item.widget() if _item else None
            if _w:
                lay.addWidget(_w)
        pillbox.hide()  # film-review: visible orphan becomes white top-level window
        pillbox.setParent(None)
        pillbox.deleteLater()

    def _on_view(self, v):
        self.view = v
        self._render_overview()

    def _on_sort(self, v):
        self.sort = v
        self._render_overview()

    def _on_advanced(self, on):
        self.advanced = bool(on)
        self._render_overview()

    def _render_overview(self):
        try:
            all_rows, user_team = _rich_team_rows(self.game)
        except Exception:
            all_rows = []
        self._rebuild_view_pills(all_rows)
        for tab in (2, 3):                  # the division pages
            self.tabs.setTabVisible(tab, not _one_table(all_rows))
        playoff_total = _playoff_total(self.game)
        try:
            rows = _standings_view_teams(all_rows, self.view, playoff_total,
                                         _playoff_format(self.game))
            # A playoff view is a race inside each conference: sort there,
            # never the two together.
            confs = (list(dict.fromkeys(r["conf"] for r in rows))
                     if self.view in ("Wild Card Race", "Playoff Picture")
                     else [None])
            rows = [r for conf in confs for r in _apply_standings_sort(
                [r for r in rows if conf is None or r["conf"] == conf],
                self.sort)]
        except Exception:
            rows = []
        # Both conferences share one table, so a single cut line can't
        # be right; the # column shows each team's berth instead
        # (ATLA1, WC2, ...) in the playoff views.
        cutoff = None
        if _one_table(all_rows) and self.sort == "Points":
            cutoff = playoff_places(getattr(_resolve_gm(self.game),
                                            "user_team", None)) or None

        # Preseason truth: exhibitions never book standings, so an
        # all-zero table in September is correct -- say so instead of
        # presenting an alphabetical table as a race.
        preseason = bool(all_rows) and all(r["gp"] == 0 for r in all_rows)
        try:
            self._pre_note.setText(
                "Preseason — projected order by roster strength "
                "(top-18 OVR). Exhibitions don't count; the real "
                "standings start 0-0-0 on opening night."
                if preseason else "")
        except Exception:
            pass
        if preseason:
            headers = ["#", "Team", "PROJ OVR", "DIV", "CONF",
                       "GP", "W", "L", "OTL", "PTS"]
        else:
            headers = ["#", "Team", "GP", "W", "L", "OTL"]
            if self.advanced:
                headers += ["RW", "ROW", "GF", "GA", "DIFF", "PT%"]
                headers += ["STREAK"] if _one_table(rows) \
                    else ["DIV", "STREAK"]
            headers += ["PTS"]
        t = self._overview_table
        t.clear()
        t.setColumnCount(len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.setRowCount(len(rows) + (1 if cutoff is not None else 0))

        ridx = 0
        for i, r in enumerate(rows):
            if cutoff is not None and i == cutoff:
                item = QTableWidgetItem("— playoff cut line —")
                item.setTextAlignment(Qt.AlignCenter)
                t.setItem(ridx, 0, item)
                t.setSpan(ridx, 0, 1, len(headers))
                ridx += 1
            if preseason:
                cells = [str(i + 1), r["name"],
                         f"{r.get('proj', 0):.1f}",
                         _division_code(r.get("division") or ""),
                         str(r.get("conf") or "—"),
                         "—", "—", "—", "—", "—"]
            else:
                cells = [r.get("berth") or str(i + 1), r["name"],
                         str(r["gp"]), str(r["w"]), str(r["l"]),
                         str(r["otl"])]
            if self.advanced and not preseason:
                diff = r["diff"]
                cells += [str(r.get("rw", 0)), str(r.get("row", 0)),
                          str(r["gf"]), str(r["ga"]),
                          ("+" if diff >= 0 else "") + str(diff),
                          f"{r['pt_pct'] * 100:.1f}"]
                if "DIV" in headers:
                    cells.append(_division_code(r.get("division") or ""))
                cells.append(str(r.get("streak") or "—"))
            if not preseason:
                cells.append(str(r["pts"]))
            for c, val in enumerate(cells):
                if c == 1:
                    item = _team_cell(r["name"], r.get("is_user"))
                else:
                    item = QTableWidgetItem(val)
                    item.setData(Qt.UserRole, r["name"])
                    item.setTextAlignment(Qt.AlignCenter)
                    if c == len(cells) - 1:  # PTS
                        f = QFont(); f.setBold(True); item.setFont(f)
                t.setItem(ridx, c, item)
            if r.get("is_user"):
                _wash_row(t, ridx, r["name"])
            ridx += 1
        t.setRowCount(ridx)
        t.resizeColumnsToContents()
        _spread_columns(t)
        if hasattr(self, "_dirty_tabs"):
            self._dirty_tabs.discard(0)

    def _on_table_team_click(self, table, row):
        item = table.item(row, 1)
        if item is None:
            item = table.item(row, 0)
        if item is None:
            return
        name = item.data(Qt.UserRole)
        if name:
            self._open_team(name)

    # -- analytics tab -------------------------------------------------------

    def _build_analytics(self, page):
        layout = QVBoxLayout(page)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("Category"))
        row1.addWidget(self._pill_row(_TA_CATS, self.ta_cat, self._on_ta_cat))
        row1.addWidget(QLabel("Mode"))
        row1.addWidget(self._pill_row(_TA_MODES, self.ta_mode, self._on_ta_mode))
        row1.addStretch()
        layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Teams"))
        self._ta_filter_pills = QWidget()
        self._ta_filter_pills.setLayout(QHBoxLayout())
        self._ta_filter_pills.layout().setContentsMargins(0, 0, 0, 0)
        row2.addWidget(self._ta_filter_pills)
        row2.addStretch()
        layout.addLayout(row2)

        self._ta_table = self._make_table([])
        self._ta_table.cellClicked.connect(
            lambda r, c: c == 1 and self._on_table_team_click(
                self._ta_table, r))
        layout.addWidget(self._ta_table)

    def _on_ta_cat(self, v):
        self.ta_cat = v
        self._render_analytics()

    def _on_ta_mode(self, v):
        self.ta_mode = v
        self._render_analytics()

    def _on_ta_filter(self, v):
        self.ta_filter = v
        self._render_analytics()

    def _rebuild_ta_filter_pills(self, rows):
        filters = (["All Teams"]
                   + [f"{c} Conference" for c in _conferences(rows)]
                   + ([] if _one_table(rows) else ["Division Rivals"])
                   + ["Playoff Teams"])
        if self.ta_filter not in filters:
            self.ta_filter = "All Teams"
        lay = self._ta_filter_pills.layout()
        clear_layout(lay)
        pillbox = self._pill_row(filters, self.ta_filter,
                                 self._on_ta_filter)
        inner = pillbox.layout()
        while inner.count():
            _item = inner.takeAt(0)
            _w = _item.widget() if _item else None
            if _w:
                lay.addWidget(_w)
        pillbox.hide()  # film-review: visible orphan becomes white top-level window
        pillbox.setParent(None)
        pillbox.deleteLater()

    def _render_analytics(self):
        try:
            rows, avgs, user_team = _team_analytics_rows(self.game, self.ta_cat)
        except Exception:
            rows, avgs, user_team = [], {}, None
        self._rebuild_ta_filter_pills(rows)
        if self.ta_filter.endswith(" Conference"):
            conf = self.ta_filter[:-len(" Conference")]
            rows = [r for r in rows if r["conf"] == conf]
        elif self.ta_filter == "Division Rivals" and user_team:
            udiv = next((r["division"] for r in rows
                         if r["name"] == user_team), "")
            rows = [r for r in rows if r["division"] == udiv]
        elif self.ta_filter == "Playoff Teams" and _one_table(rows):
            rows = sorted(rows, key=_nhl_key)[:playoff_places(getattr(
                _resolve_gm(self.game), "user_team", None)) or None]
        elif self.ta_filter == "Playoff Teams":
            keep = set()
            for _conf, (berths, _pool) in _playoff_berths(
                    sorted(rows, key=_nhl_key), _playoff_total(self.game),
                    _playoff_format(self.game)).items():
                keep.update(r["name"] for r, _lab in berths)
            rows = [r for r in rows if r["name"] in keep]

        cols = _TA_COLS.get(self.ta_cat, _TA_COLS["Overall Performance"])
        vs_avg = self.ta_mode == "vs League Average"
        headers = ["#", "Team"] + [label for _, label in cols]
        t = self._ta_table
        t.clear()
        t.setColumnCount(len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.setRowCount(len(rows))
        # Each column is shaded from the best club to the worst, so a page
        # of figures can be read at a glance.
        order = {}
        for key, _label in cols:
            vals = sorted({r.get(key) for r in rows
                           if isinstance(r.get(key), (int, float))},
                          reverse=key in _LESS_IS_BETTER)
            order[key] = {v: n / (len(vals) - 1) if len(vals) > 1 else 0.5
                          for n, v in enumerate(vals)}
        for i, r in enumerate(rows):
            head = [QTableWidgetItem(str(i + 1))]
            name_item = _team_cell(r["name"], r.get("is_user"))
            name_item.setData(Qt.UserRole, r["name"])
            head.append(name_item)
            for c, item in enumerate(head):
                t.setItem(i, c, item)
            if r.get("is_user"):
                _wash_row(t, i, r["name"])
            for j, (key, _label) in enumerate(cols):
                v = r.get(key)
                if vs_avg and avgs.get(key) is not None and isinstance(v, (int, float)):
                    delta = v - avgs[key]
                    txt = ("+" if delta >= 0 else "") + \
                        f"{delta:.{0 if key == 'diff' else 2}f}"
                elif key == "diff" and isinstance(v, (int, float)):
                    txt = ("+" if v >= 0 else "") + str(int(v))
                elif key == "team_sv_pct" and isinstance(v, (int, float)):
                    txt = f"{v:.3f}"
                else:
                    txt = _fmt_num(v)
                item = QTableWidgetItem(txt)
                item.setData(Qt.UserRole, r["name"])
                item.setTextAlignment(Qt.AlignCenter)
                if v in order[key] and not r.get("is_user"):
                    _tint(item, order[key][v])
                t.setItem(i, 2 + j, item)
        t.resizeColumnsToContents()
        _spread_columns(t)

    # -- division analysis tab -------------------------------------------------

    def _build_division(self, page):
        layout = QVBoxLayout(page)

        row = QHBoxLayout()
        row.addWidget(QLabel("Division"))
        self._div_pill_host = QWidget()
        self._div_pill_host.setLayout(QHBoxLayout())
        self._div_pill_host.layout().setContentsMargins(0, 0, 0, 0)
        row.addWidget(self._div_pill_host)
        row.addWidget(QLabel("Analysis"))
        row.addWidget(self._pill_row(_DIV_TYPES, self.div_type,
                                     self._on_div_type))
        row.addStretch()
        layout.addLayout(row)

        self._div_note = QLabel("")
        self._div_note.setWordWrap(True)
        layout.addWidget(self._div_note)

        self._div_extra = QTableWidget()
        self._div_extra.setVisible(False)
        layout.addWidget(self._div_extra)

        self._div_table = self._make_table([])
        self._div_table.cellClicked.connect(
            lambda r, c: c == 1 and self._on_table_team_click(
                self._div_table, r))
        layout.addWidget(self._div_table)

    def _on_div_type(self, v):
        self.div_type = v
        self._render_division()

    def _rebuild_div_pills(self, divisions):
        lay = self._div_pill_host.layout()
        clear_layout(lay)
        if self.div not in ["All Divisions"] + divisions:
            self.div = "All Divisions"
        pillbox = self._pill_row(["All Divisions"] + divisions, self.div,
                                 lambda v: (setattr(self, "div", v),
                                            self._render_division()))
        inner = pillbox.layout()
        while inner.count():
            _item = inner.takeAt(0)
            _w = _item.widget() if _item else None
            if _w:
                lay.addWidget(_w)
        pillbox.hide()  # film-review: visible orphan becomes white top-level window
        pillbox.setParent(None)
        pillbox.deleteLater()

    def _render_division(self):
        try:
            rows, user_team = _rich_team_rows(self.game)
        except Exception:
            rows, user_team = [], None
        divisions = sorted({r["division"] for r in rows if r["division"]})
        self._rebuild_div_pills(divisions)
        div_rows = [r for r in rows
                    if self.div == "All Divisions" or r["division"] == self.div]
        div_rows.sort(key=_nhl_key)

        # extra panels for the special analysis types
        self._div_extra.setVisible(False)
        note = ""
        if self.div_type == "Division vs League":
            divs = {}
            for r in rows:
                d = divs.setdefault(r["division"] or "Unknown",
                                    {"teams": 0, "pts": 0, "gf": 0, "ga": 0})
                d["teams"] += 1
                d["pts"] += r["pts"]; d["gf"] += r["gf"]; d["ga"] += r["ga"]
            t = self._div_extra
            t.clear()
            t.setColumnCount(6)
            t.setHorizontalHeaderLabels(
                ["Division", "Teams", "Avg Pts", "Avg GF", "Avg GA",
                 "Goal Share%"])
            comp = sorted(divs.items())
            t.setRowCount(len(comp))
            for i, (dname, v) in enumerate(comp):
                gs = (round(v["gf"] / (v["gf"] + v["ga"]) * 100, 1)
                      if (v["gf"] + v["ga"]) else 0.0)
                vals = [dname, str(v["teams"]),
                        f"{v['pts'] / v['teams']:.1f}",
                        f"{v['gf'] / v['teams']:.1f}",
                        f"{v['ga'] / v['teams']:.1f}", f"{gs:.1f}"]
                for c, val in enumerate(vals):
                    item = QTableWidgetItem(val)
                    t.setItem(i, c, item)
            t.resizeColumnsToContents()
        if self.div_type == "Division vs League":
            t.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
            t.setVisible(True)
        elif self.div_type == "Strength of Schedule":
            sos = self._strength_of_schedule(rows, user_team)
            t = self._div_extra
            t.clear()
            t.setColumnCount(3)
            t.setHorizontalHeaderLabels(["Team", "Games Left", "Opp PT%"])
            t.setRowCount(len(sos))
            for i, s in enumerate(sos):
                name_item = QTableWidgetItem(s["name"])
                name_item.setData(Qt.UserRole, s["name"])
                gl_item = QTableWidgetItem(str(s["games_left"]))
                pct_item = QTableWidgetItem(f"{s['opp_pt_pct'] * 100:.1f}")
                pct_item.setData(Qt.UserRole, s["name"])
                if s["name"] == user_team:
                    name_item.setForeground(QColor(TOKENS["accent"]))
                t.setItem(i, 0, name_item)
                t.setItem(i, 1, gl_item)
                t.setItem(i, 2, pct_item)
            if not getattr(t, "_lane_c_wired", False):
                t._lane_c_wired = True
                t.cellClicked.connect(
                    lambda r, c: c == 0 and self._on_table_team_click(
                        self._div_extra, r))
            t.resizeColumnsToContents()
            t.setVisible(True)
        self._div_note.setText(note)
        if self.div_type == "Head-to-Head":
            self._render_head_to_head(rows, user_team)
            return

        headers = ["#", "Team", "GP", "W", "L", "OTL", "DIFF", "PTS"]
        t = self._div_table
        t.verticalHeader().setDefaultSectionSize(22)
        t.clear()
        t.setColumnCount(len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.setRowCount(len(div_rows))
        for i, r in enumerate(div_rows):
            diff = r["diff"]
            vals = [str(i + 1), r["name"], str(r["gp"]), str(r["w"]),
                    str(r["l"]), str(r["otl"]),
                    ("+" if diff >= 0 else "") + str(diff), str(r["pts"])]
            for c, val in enumerate(vals):
                item = _team_cell(r["name"], r.get("is_user")) if c == 1 \
                    else QTableWidgetItem(val)
                item.setData(Qt.UserRole, r["name"])
                if c > 1:
                    item.setTextAlignment(Qt.AlignCenter)
                t.setItem(i, c, item)
            if r.get("is_user"):
                _wash_row(t, i, r["name"])
        t.resizeColumnsToContents()
        _spread_columns(t)

    def _render_head_to_head(self, rows, user_team):
        """Everyone in the division against everyone else."""
        div = self.div
        if div == "All Divisions":
            div = next((r["division"] for r in rows
                        if r["name"] == user_team), "") or \
                (rows[0]["division"] if rows else "")
        clubs = [r["name"] for r in sorted(rows, key=_nhl_key)
                 if r["division"] == div]
        rec = head_to_head(played(getattr(
            _league(self.game), "schedule", None)), set(clubs))

        def text(row):
            return "-".join(str(n) for n in (row if row[2] else row[:2]))
        self._div_note.setText(
            f"{div}: read across for a club's record against the one on "
            "top.")
        t = self._div_table
        t.clear()
        t.setColumnCount(3 + len(clubs))
        t.setHorizontalHeaderLabels(
            ["#", "Team"] + [abbr(c) for c in clubs] + ["Division"])
        t.setRowCount(len(clubs))
        t.verticalHeader().setDefaultSectionSize(44)
        for i, club in enumerate(clubs):
            cells = [QTableWidgetItem(str(i + 1)),
                     _team_cell(club, club == user_team)]
            total = [0, 0, 0]
            for other in clubs:
                row = rec.get((club, other))
                item = QTableWidgetItem(text(row) if row else "")
                if row:
                    total = [x + y for x, y in zip(total, row)]
                    _tint(item, (row[0] + row[2] / 2) / sum(row))
                    item.setToolTip(f"{club} against {other}: {text(row)}")
                elif other != club:
                    item.setToolTip("They haven't met yet.")
                cells.append(item)
            cells.append(QTableWidgetItem(text(total)))
            for c, item in enumerate(cells):
                item.setData(Qt.UserRole, club)
                if c > 1:
                    item.setTextAlignment(Qt.AlignCenter)
                t.setItem(i, c, item)
        t.resizeColumnsToContents()
        _spread_columns(t)

    def _strength_of_schedule(self, rows, user_team):
        league = _league(self.game)
        sched = safe_call(lambda: list(getattr(league, "schedule", None) or []),
                      [], context="standings/load_schedule") or []
        pct = {r["name"]: r["pt_pct"] for r in rows}
        rem = {}
        for g in sched:
            try:
                if not isinstance(g, dict):
                    continue
                if (g.get("played") or g.get("preseason")
                        or g.get("playoff")):
                    continue
                # Schedule dicts hold Team objects; str(Team) is
                # "Team(Boston Bruins)", which matched no standings row.
                home = _sched_team_name(g.get("home_team"))
                away = _sched_team_name(g.get("away_team"))
                for me, opp in ((home, away), (away, home)):
                    if me:
                        rem.setdefault(me, []).append(pct.get(opp, 0.5))
            except Exception:
                continue
        return [{"name": r["name"], "division": r["division"],
                 "games_left": len(rem.get(r["name"], [])),
                 "opp_pt_pct": round(
                     sum(rem.get(r["name"], [])) /
                     max(1, len(rem.get(r["name"], []))), 3)}
                for r in rows
                if self.div == "All Divisions"
                or r["division"] == self.div]

    # -- divisions grid tab ----------------------------------------------------

    def _build_grid(self, page):
        layout = QVBoxLayout(page)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        self._grid_host = QWidget()
        self._grid_layout = QGridLayout(self._grid_host)
        scroll.setWidget(self._grid_host)
        layout.addWidget(scroll)

    def _render_grid(self):
        clear_layout(self._grid_layout)
        try:
            rows, user = _rich_team_rows(self.game)
        except Exception:
            rows = []
        grid = {}
        for r in sorted(rows, key=_nhl_key):
            grid.setdefault(r["division"] or "Unknown", []).append(r)
        if not grid:
            self._grid_layout.addWidget(QLabel("No divisions yet."), 0, 0)
            return
        names = ([d for d in _NHL_DIVISIONS if d in grid]
                 + [d for d in sorted(grid) if d not in _NHL_DIVISIONS])
        most = max(1, max(r["pts"] for r in rows))
        for n, dname in enumerate(names):
            self._grid_layout.addWidget(
                self._division_card(dname, grid[dname], most),
                n // 2, n % 2)
        for c in range(2):
            self._grid_layout.setColumnStretch(c, 1)
        home = next((r["division"] for r in rows if r["name"] == user),
                    names[0])
        below = (len(names) + 1) // 2
        race = self._race_card(home, grid.get(home) or [], user)
        if race is not None:
            self._grid_layout.addWidget(race, below, 0, 1, 2)
        self._grid_layout.setRowStretch(below if race else below + 1, 1)

    def _race_card(self, dname, rows, user):
        """How your division got to where it is, night by night."""
        lines = races(played(getattr(_league(self.game), "schedule", None)),
                      [r["name"] for r in rows])
        if max((len(v) for v in lines.values()), default=0) < 3:
            return None
        box = QFrame()
        box.setObjectName("tile")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(14, 10, 14, 10)
        head = QLabel(f"How the {dname} race went" if dname in _NHL_DIVISIONS
                      else "How the race went")
        style_text(head, "text_strong", 15, 700)
        lay.addWidget(head)
        say = QLabel("Points above one a game. Climbing means winning.")
        style_text(say, "muted", 12)
        lay.addWidget(say)
        chart = RaceLines()
        chart.show_race([
            (r["name"], abbr(r["name"]),
             QColor(TOKENS["gold"]) if r["name"] == user else QColor(
                 readable_on_dark(colors(r["name"])["primary"])),
             lines[r["name"]], r["name"] == user) for r in rows])
        lay.addWidget(chart, 1)
        return box

    def _division_card(self, dname, rows, most):
        """A division as its race: badge, record, and points as a bar."""
        from .history_book import bar
        box = QFrame()
        box.setObjectName("tile")
        lay = QGridLayout(box)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setHorizontalSpacing(10)
        lay.setVerticalSpacing(4)
        lay.setColumnStretch(4, 1)
        head = QLabel(dname)
        style_text(head, "text_strong", 15, 700)
        lay.addWidget(head, 0, 0, 1, 3)
        gap = rows[0]["pts"] - rows[1]["pts"] if len(rows) > 1 else 0
        lead = QLabel("" if not rows[0]["pts"] else "Level at the top"
                      if not gap else f"{rows[0]['name']} lead by {gap}")
        style_text(lead, "muted", 12)
        lay.addWidget(lead, 0, 3, 1, 3, Qt.AlignRight)
        spots = 3 if dname in _NHL_DIVISIONS else 0
        for i, r in enumerate(rows, 1):
            mine = bool(r.get("is_user"))
            place = QLabel(str(i))
            style_text(place, "accent" if i <= spots else "muted", 12, 700)
            badge = QLabel()
            icon = team_icon(r["name"], 22)
            if icon is not None:
                badge.setPixmap(icon.pixmap(22, 22))
            name = QPushButton(r["name"])
            name.setObjectName("link-btn")
            name.setCursor(Qt.PointingHandCursor)
            name.clicked.connect(
                lambda _=False, t=r["name"]: self._open_club(t))
            rec = QLabel(f"{r['w']}-{r['l']}-{r['otl']}")
            style_text(rec, "text_soft", 12)
            pts = QLabel(str(r["pts"]))
            style_text(pts, "text_strong", 14, 700)
            pts.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            for c, w in enumerate((
                    place, badge, name, rec,
                    bar(r["pts"] / most, "gold" if mine else "accent"
                        if i <= spots else "muted"), pts)):
                lay.addWidget(w, i, c)
        return box

    def _open_club(self, name):
        show = getattr(self.main_window, "open_team", None)
        if callable(show):
            show(name)

    # -- refresh ----------------------------------------------------------------

    def _on_tab_changed(self, idx):
        if idx in getattr(self, "_dirty_tabs", set()):
            self._render_tab(idx)

    def _render_tab(self, idx):
        (self._render_overview, self._render_analytics,
         self._render_division, self._render_grid)[idx]()
        self._dirty_tabs.discard(idx)

    def refresh(self):
        self._dirty_tabs = set(range(4))
        self._render_tab(self.tabs.currentIndex())
