"""Team Analytics: native Qt port.

Team-focused season analytics -- DISTINCT from the player-focused
Analytics Hub (native_ui/screens/analytics.py: shot maps, momentum
graphs, zone-entry maps, per-player xG, Ask the Analyst). This screen
works from season aggregates only:

  Overview tab   -- port of mainline windows.TeamAnalyticsView cards:
                    Offense, Defense, Special Teams, Goaltenders,
                    Scoring Mix, Discipline, Top Scorers
  League tab     -- team rank vs every league club on GF/GP, GA/GP,
                    shots, shooting %, PP%, PK%, SV% + league averages
  Division tab   -- user's division: GP, W-L-OTL, PTS, GF/GA per rival
  Lines tab      -- current 4 forward lines + 3 D pairs with combined
                    season production from member player.stats
  Trends tab     -- last 10 played games (record, GF/GA) + season pace

Data sources (all real, read directly off the game object):
  - game / game.game_manager -> gm.user_team (Team)
  - player.stats (PlayerStats: goals, assists, shots, PIM, goalie stats)
  - team.power_play_goals/_opportunities,
    team.penalty_kill_opportunities/_goals_against (with
    game_manager.team_stats[team_name] dict fallback, same as
    dashboard_home._special_teams_pct)
  - league.teams (Team: team_name, division, conference, goals_for,
    goals_against, wins, losses, ot_losses) for comparisons
  - team.lineup dict (Forwards: 4x3, Defense: 3x2) for line combos
  - league.schedule entries (home_team/away_team/home_score/
    away_score dicts) for last-10 trends

Every data read is _safe-wrapped: a fresh (0-game) season shows
placeholders, never tracebacks.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)
from native_ui.wording import sentence
from native_ui.skin import QColor

from .base import BaseScreen, clear_layout

from native_ui.safe import safe_call
from native_ui.theme import TOKENS, style_text


# ---------------------------------------------------------------------------
# safe data access
# ---------------------------------------------------------------------------


def _resolve_gm(game):
    # Plain instance attrs (GameManager.game_manager is a
    # self-reference, user_team/league plain fields): getattr with
    # a default cannot raise here, so no safe_call wrapper.
    return getattr(game, "game_manager", None) or game


def _user_team(game):
    gm = _resolve_gm(game)
    return getattr(gm, "user_team", None) or \
        getattr(game, "user_team", None)


def _league(game):
    gm = _resolve_gm(game)
    return getattr(gm, "league", None) or \
        getattr(game, "league", None)


def _league_teams(game):
    league = _league(game)
    return safe_call(lambda: list(league.teams), [], context="team_analytics/load_teams") or []


def _is_goalie(p):
    from position_utils import is_goalie as _shared_is_goalie
    return _shared_is_goalie(p)


def _pos_value(p):
    return safe_call(lambda: p.primary_position.value, "", context="team_analytics/get_position") or ""


def _special_teams_rows(gm):
    """{team name: [its team_stats, game by game]} over the season."""
    rows = {}
    for res in (getattr(gm, "game_results", None) or []):
        if not isinstance(res, dict) or res.get("preseason"):
            continue
        for name, stats in (res.get("team_stats") or {}).items():
            if isinstance(stats, dict):
                rows.setdefault(name, []).append(stats)
    return rows


def _team_special_teams(team, gm, by_team=None):
    """(ppg, ppo, pp_pct, pk_kills, pk_opp, pk_pct) or None-ish.

    Reads team attrs first, falls back to game_manager.team_stats dict
    (same pattern as mainline dashboard_home._special_teams_pct).
    Percentages are None when there were no opportunities.
    """
    name = safe_call(lambda: team.team_name, "", context="team_analytics/get_team_name") or ""
    # Audit2 #1: season PP/PK from per-game team_stats through the
    # definitions ledger (sequences vs drawn separated).  Team-attr /
    # gm.team_stats aggregates have unknown provenance and are only a
    # labelled fallback, never canonical PP%.
    try:
        from definitions_ledger import season_special_teams_aggregate
        _rows = (_special_teams_rows(gm) if by_team is None
                 else by_team).get(name)
        if _rows:
            _agg = season_special_teams_aggregate(_rows)
            _bucket = (_agg["canonical"] if _agg["provenance"] == "sequences"
                       else _agg["drawn_raw"])
            return {"ppg": _bucket["ppg"], "ppo": _bucket["ppo"],
                    "pp_pct": _agg["pp_pct"],
                    "pk_kills": _bucket["pko"] - _bucket["pkga"],
                    "pk_opp": _bucket["pko"], "pk_pct": _agg["pk_pct"],
                    "provenance": _agg["provenance"],
                    "pp_label": _agg["pp_label"], "mixed": _agg["mixed"]}
    except Exception as _ste:
        print(f"[team_analytics] ledger PP aggregate failed: {_ste}")
    ts = safe_call(lambda: dict(getattr(gm, "team_stats", {}) or {}).get(name, {}), context="team_analytics/get_team_stats") or {}

    ppg = safe_call(lambda: int(getattr(team, "power_play_goals", 0) or 0), 0, context="team_analytics/get_pp_goals")
    ppo = safe_call(lambda: int(getattr(team, "power_play_opportunities", 0) or 0), 0, context="team_analytics/get_pp_opportunities")
    if not ppo and ts:
        ppg = int(ts.get("power_play_goals", 0) or 0)
        ppo = int(ts.get("power_play_opportunities", 0) or 0)

    pkga = safe_call(lambda: int(getattr(team, "penalty_kill_goals_against", 0) or 0), 0, context="team_analytics/get_pk_goals_against")
    pko = safe_call(lambda: int(getattr(team, "penalty_kill_opportunities", 0) or 0), 0, context="team_analytics/get_pk_opportunities")
    if not pko and ts:
        pkga = int(ts.get("penalty_kill_goals_against", 0) or 0)
        pko = int(ts.get("penalty_kill_opportunities", 0) or 0)

    pp_pct = (ppg / ppo * 100.0) if ppo else None
    pk_pct = ((pko - pkga) / pko * 100.0) if pko else None
    return {"ppg": ppg, "ppo": ppo, "pp_pct": pp_pct,
            "pk_kills": pko - pkga, "pk_opp": pko, "pk_pct": pk_pct,
            "provenance": "unknown_aggregate",
            "pp_label": "PP% (aggregate, provenance unknown)",
            "mixed": False}


def _team_goalie_totals(team):
    """(games, sv_pct, gaa) from roster goalies' player.stats.

    Port of the mainline TeamAnalyticsView aggregation:
    GA = shots_against - saves.
    """
    goalies = [p for p in (safe_call(lambda: list(team.roster), [], context="team_analytics/load_roster") or [])
               if _is_goalie(p)]
    sa = sum(safe_call(lambda: int(p.stats.shots_against or 0), 0, context="team_analytics/get_shots_against") for p in goalies)
    sv = sum(safe_call(lambda: int(p.stats.saves or 0), 0, context="team_analytics/get_saves") for p in goalies)
    ga = sa - sv
    gp = max(1, max([safe_call(lambda: int(p.stats.games_played or 0), 0, context="team_analytics/get_games_played")
                     for p in goalies] or [0]))
    sv_pct = (sv / sa * 100.0) if sa else None
    if int(getattr(team, "games_played", 0) or 0) > 0:
        # The club's record, not whoever is on the roster today.
        gp = int(team.games_played)
        ga = int(getattr(team, "goals_against", 0) or 0)
    gaa = ga / gp
    return {"sa": sa, "sv": sv, "ga": ga, "gp": gp,
            "sv_pct": sv_pct, "gaa": gaa, "goalies": goalies}


def _skater_totals(team):
    """Aggregate skater stats (mainline TeamAnalyticsView formulas)."""
    roster = safe_call(lambda: list(team.roster), [], context="team_analytics/load_roster") or []
    skaters = [p for p in roster if not _is_goalie(p)]
    tgp_raw = max([safe_call(lambda: int(p.stats.games_played or 0), 0, context="team_analytics/get_games_played")
                   for p in roster] or [0])
    tgp = max(1, tgp_raw)
    gf = sum(safe_call(lambda: int(p.stats.goals or 0), 0, context="team_analytics/get_goals") for p in skaters)
    shots = sum(safe_call(lambda: int(p.stats.shots or 0), 0, context="team_analytics/get_shots") for p in skaters)
    pim = sum(safe_call(lambda: int(p.stats.penalties_in_minutes or 0), 0, context="team_analytics/get_pim")
              for p in roster)
    if int(getattr(team, "games_played", 0) or 0) > 0:
        tgp_raw = tgp = int(team.games_played)
        gf = int(getattr(team, "goals_for", 0) or 0)
    return {"skaters": skaters, "tgp": tgp, "tgp_raw": tgp_raw, "gf": gf,
            "shots": shots, "pim": pim}


def _ls_totals(team):
    """Last-season totals for the current roster (own club, labelled
    LS wherever shown) -- the honest preseason read instead of 0.00."""
    from .base import last_season_line
    roster = safe_call(lambda: list(team.roster), [],
                       context="team_analytics/ls_roster") or []
    gf = ga = gp = 0
    by_pos, scorers, goalies = {}, [], []
    for p in roster:
        ls = last_season_line(p)
        if not ls:
            continue
        if _is_goalie(p):
            goalies.append((p, ls))
            continue
        gf += ls["g"]; gp = max(gp, ls["gp"])
        pos = _pos_value(p)
        by_pos[pos] = by_pos.get(pos, 0) + ls["g"]
        scorers.append((ls["pts"], p, ls))
    scorers.sort(key=lambda x: -x[0])
    return {"gf": gf, "gp": gp, "by_pos": by_pos,
            "scorers": scorers, "goalies": goalies}


def _upcoming(game, team_name, n=5):
    league = _league(game)
    gm = _resolve_gm(game)
    today = str(safe_call(lambda: gm.current_date, "",
                          context="team_analytics/today") or "")[:10]
    out = []
    for g in safe_call(lambda: list(getattr(league, "schedule", None)
                                    or []), [],
                       context="team_analytics/schedule") or []:
        if not isinstance(g, dict) or g.get("home_score") is not None:
            continue
        home = _entry_team_name(g.get("home_team"))
        away = _entry_team_name(g.get("away_team"))
        if team_name not in (home, away):
            continue
        d = str(g.get("date", "") or "")[:10]
        if today and d and d < today:
            continue
        opp = away if home == team_name else home
        out.append((d, f"{'vs' if home == team_name else '@'} {opp}"
                    + (" (PRE)" if g.get("preseason") else "")))
    out.sort()
    return out[:n]


def _entry_team_name(val):
    """Schedule entries may store a name string or a Team object."""
    if val is None:
        return ""
    name = safe_call(lambda: val.team_name, None, context="team_analytics/get_team_name")
    if name:
        return str(name).strip()
    return str(val).strip()


def _played_games_for(game, team_name, limit=10):
    """Last `limit` played games involving team_name, oldest first.

    Reads league.schedule dict entries (home_team/away_team/
    home_score/away_score). Returns list of
    (opponent, gf, ga, result, ot) where result in W/L/OTL.
    """
    league = _league(game)
    sched = safe_call(lambda: list(getattr(league, "schedule", None) or []), [], context="team_analytics/load_schedule") or []
    mine = safe_call(lambda: str(team_name).strip().lower(), "", context="team_analytics/normalize_team_name") or ""
    out = []
    for item in sched:
        try:
            if not isinstance(item, dict):
                continue
            # Filtered by club below, so any league's own games count.
            if item.get("playoff") or item.get("preseason"):
                continue
            hs = item.get("home_score")
            aws = item.get("away_score")
            if hs is None or aws is None:
                continue
            home = _entry_team_name(item.get("home_team"))
            away = _entry_team_name(item.get("away_team"))
            if home.lower() == mine:
                opp, gf, ga = away, int(hs), int(aws)
            elif away.lower() == mine:
                opp, gf, ga = home, int(aws), int(hs)
            else:
                continue
            ot = bool(item.get("overtime") or item.get("shootout"))
            if gf > ga:
                res = "W"
            elif ot:
                res = "OTL"
            else:
                res = "L"
            out.append({"opp": opp or "?", "gf": gf, "ga": ga,
                        "result": res, "ot": ot})
        except Exception:
            continue
    return out[-limit:]


def _resolve_line_player(entry, by_id):
    """Lineup slots may hold player objects or ids (save-safe snapshots)."""
    if entry is None:
        return None
    pid = safe_call(lambda: getattr(entry, "id", None), None, context="team_analytics/get_entry_id")
    if pid is not None:
        return entry
    key = entry if isinstance(entry, (str, int)) else None
    return by_id.get(key) if key is not None else None


def _normalize_lines(lineup, by_id):
    """-> (forward_lines, d_pairs): 4x[player] and 3x[player].

    Handles every lineup shape the game produces:
      * {"Forwards": [[...] x4], "Defense": [[...] x3]}
        (game_classes.snapshot_team_lines; entries may be ids)
      * native slot map {LW1: p, C1: p, RW1: p, D1: p, ...}
        (native_ui LinesScreen save format)
      * sim slot map {F1_LW: p, D1_L: p, ...}
    PP/PK unit keys are ignored -- even-strength lines only.
    """
    import re
    fwd = [[] for _ in range(4)]
    dpr = [[] for _ in range(3)]

    def put(lst, idx, entry):
        if 0 <= idx < len(lst):
            p = _resolve_line_player(entry, by_id)
            if p is not None and p not in lst[idx]:
                lst[idx].append(p)

    if not isinstance(lineup, dict):
        return fwd, dpr

    fw = lineup.get("Forwards")
    dp = lineup.get("Defense")
    if isinstance(fw, (list, tuple)) or isinstance(dp, (list, tuple)):
        if isinstance(fw, (list, tuple)):
            for i, entries in enumerate(fw[:4]):
                for e in entries or []:
                    put(fwd, i, e)
        if isinstance(dp, (list, tuple)):
            for i, entries in enumerate(dp[:3]):
                for e in entries or []:
                    put(dpr, i, e)
        return fwd, dpr

    # slot map: native (LW1/C1/RW1/D1..D6) or sim (F1_LW/D1_L/...) keys
    for key, entry in lineup.items():
        k = str(key or "")
        if k.startswith(("PP", "PK")):
            continue
        m = re.match(r"^(LW|C|RW)(\d+)$", k)
        if m:
            put(fwd, int(m.group(2)) - 1, entry)
            continue
        m = re.match(r"^D(\d+)$", k)
        if m:
            put(dpr, (int(m.group(1)) - 1) // 2, entry)
            continue
        m = re.match(r"^F(\d+)_(LW|C|RW)$", k)
        if m:
            put(fwd, int(m.group(1)) - 1, entry)
            continue
        m = re.match(r"^D(\d+)_(L|R)$", k)
        if m:
            # D1_L -> D1, D1_R -> D2, ... (mirrors LinesScreen mapping)
            native = (int(m.group(1)) - 1) * 2 + (1 if m.group(2) == "L" else 2)
            put(dpr, (native - 1) // 2, entry)
    return fwd, dpr


# ---------------------------------------------------------------------------
# card / table builders
# ---------------------------------------------------------------------------

def _tile(parent_layout, title, row=None, col=None, rowspan=1, colspan=1):
    """One dark card; returns its inner QVBoxLayout.

    Works with QGridLayout (pass row/col) and QVBoxLayout/QHBoxLayout
    (omit them -- falls back to a plain addWidget).
    """
    frame = QFrame()
    frame.setObjectName("tile")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(4)
    lay.setAlignment(Qt.AlignTop)
    head = QLabel(sentence(title))
    style_text(head, "text_strong", 13, 700)
    lay.addWidget(head)
    if row is not None and col is not None:
        try:
            parent_layout.addWidget(frame, row, col, rowspan, colspan)
        except TypeError:
            parent_layout.addWidget(frame)
    else:
        parent_layout.addWidget(frame)
    return lay


def _big(lay, text):
    w = QLabel(text)
    w.setObjectName("tile-value")
    lay.addWidget(w)
    return w


def _sub(lay, text):
    w = QLabel(text)
    w.setObjectName("tile-sub")
    w.setWordWrap(True)
    lay.addWidget(w)
    return w


def _line(lay, text, dim=False):
    w = QLabel(text)
    w.setStyleSheet(f"color: {TOKENS['faint']}; font-size: 12px;" if dim
                    else f"color: {TOKENS['text']}; font-size: 12px;")
    w.setWordWrap(True)
    lay.addWidget(w)
    return w


def _make_table(cols, headers):
    t = QTableWidget(0, cols)
    t.setHorizontalHeaderLabels(headers)
    t.setAlternatingRowColors(True)
    t.setEditTriggers(QTableWidget.NoEditTriggers)
    t.setSelectionBehavior(QTableWidget.SelectRows)
    t.verticalHeader().setVisible(False)
    t.horizontalHeader().setStretchLastSection(True)
    return t


def _cell(text, bold=False, color=None):
    item = QTableWidgetItem(str(text))
    if bold:
        f = item.font()
        f.setBold(True)
        item.setFont(f)
    if color:
        item.setForeground(QColor(color))
    return item


# ---------------------------------------------------------------------------
# screen
# ---------------------------------------------------------------------------

class TeamAnalyticsScreen(BaseScreen):
    """Team-level season analytics (distinct from the player Analytics Hub)."""

    title = "Team Analytics"

    def _build_body(self):
        top = QHBoxLayout()
        self._team_lbl = QLabel("")
        self._team_lbl.setObjectName("section-header")
        top.addWidget(self._team_lbl)
        top.addStretch()
        refresh_btn = QPushButton("Refresh")
        refresh_btn.setObjectName("primary-btn")
        refresh_btn.clicked.connect(self.refresh)
        top.addWidget(refresh_btn)
        self._layout.addLayout(top)

        self.tabs = QTabWidget()
        self._tab_widgets = {}
        for key, label in (("overview", "Overview"),
                           ("league", "League Comparison"),
                           ("division", "Division"),
                           ("lines", "Line Combos"),
                           ("trends", "Trends")):
            page = QWidget()
            page.setLayout(QVBoxLayout())
            page.layout().setContentsMargins(4, 8, 4, 4)
            self.tabs.addTab(page, label)
            self._tab_widgets[key] = page
        self.tabs.currentChanged.connect(self._fill_open_tab)
        self._layout.addWidget(self.tabs, 1)

    # -- refresh --------------------------------------------------------
    def refresh(self):
        game = self.game
        team = _user_team(game)
        if team is None:
            self._team_lbl.setText("No team loaded")
            for key, page in self._tab_widgets.items():
                self._clear(page)
                _sub(page.layout(), "No user team is loaded yet.")
            return
        name = safe_call(lambda: team.team_name, "?", context="team_analytics/get_team_name") or "?"
        self._team_lbl.setText(sentence(str(name)))
        # Only the tab in front; the others when they are opened.
        self._stale = set(self._tab_widgets)
        self._fill_open_tab()

    def _fill_open_tab(self, _index=None):
        team = _user_team(self.game)
        key = next((k for k, page in self._tab_widgets.items()
                    if page is self.tabs.currentWidget()), None)
        if team is None or key not in getattr(self, "_stale", ()):
            return
        self._stale.discard(key)
        gm = _resolve_gm(self.game)
        if key == "overview":
            self._fill_overview(team, gm)
        elif key == "league":
            self._fill_league(team, gm, self.game)
        elif key == "division":
            self._fill_division(team, gm, self.game)
        elif key == "lines":
            self._fill_lines(team)
        elif key == "trends":
            self._fill_trends(team, self.game)

    @staticmethod
    def _clear(page):
        lay = page.layout()
        clear_layout(lay)

    # -- overview: mainline TeamAnalyticsView cards ---------------------
    def _fill_overview(self, team, gm):
        page = self._tab_widgets["overview"]
        self._clear(page)
        grid = QGridLayout()
        grid.setSpacing(10)
        page.layout().addLayout(grid, 1)
        for _r in range(3):
            grid.setRowStretch(_r, 1)
        for _c in range(3):
            grid.setColumnStretch(_c, 1)

        sk = _skater_totals(team)
        gt = _team_goalie_totals(team)
        st = _team_special_teams(team, gm)
        tgp = sk["tgp"]
        gf, shots, pim = sk["gf"], sk["shots"], sk["pim"]

        played = sk["tgp_raw"] > 0
        ls = _ls_totals(team) if not played else None
        # Offense: no games -> honest dash + labelled last-season read,
        # never a fabricated 0.00.
        lay = _tile(grid, "Offense", 0, 0)
        if played:
            _big(lay, f"{gf / tgp:.2f}")
            _line(lay, "goals per game", dim=True)
            _line(lay, f"{gf} goals in {sk['tgp_raw']} team games",
                  dim=True)
            if shots:
                _line(lay, f"{shots / tgp:.1f} shots/game — "
                           f"{gf / shots * 100:.1f}% shooting")
        else:
            _big(lay, "—")
            _line(lay, "no games yet this season", dim=True)
            if ls and ls["gf"]:
                _line(lay, f"LS: this roster scored {ls['gf']} goals "
                           f"last season")
            else:
                _line(lay, "no last-season scoring on file", dim=True)

        # Defense (same honesty rule)
        lay = _tile(grid, "Defense", 0, 1)
        if played:
            _big(lay, f"{gt['ga'] / tgp:.2f}")
            _line(lay, "goals against per game", dim=True)
            _line(lay, f"{gt['ga']} allowed in {sk['tgp_raw']} "
                       "team games", dim=True)
            if gt["sa"]:
                _line(lay, f"{gt['sa'] / tgp:.1f} shots against/game — "
                           f"{gt['sv'] / gt['sa'] * 100:.1f}% team save%")
        else:
            _big(lay, "—")
            _line(lay, "no games yet this season", dim=True)
            if ls and ls["goalies"]:
                for p, g_ls in ls["goalies"][:2]:
                    sv = (f"{g_ls['sv_pct']:.3f}".lstrip("0")
                          if g_ls.get("sv_pct") else "—")
                    _line(lay, f"LS {safe_call(lambda: p.full_name, '?', context='team_analytics/ls_goalie')}: "
                               f"{g_ls['w']}W · {sv} SV%")
            else:
                _line(lay, "no last-season goalie line on file",
                      dim=True)

        # Special teams
        lay = _tile(grid, "Special Teams", 0, 2)
        if st["pp_pct"] is None:
            _big(lay, "—")
            _line(lay, "no power plays yet", dim=True)
        else:
            _big(lay, f"{st['pp_pct']:.1f}%")
            _line(lay, st.get("pp_label", "power play"), dim=True)
            _line(lay, f"{st['ppg']} goals on {st['ppo']} chances", dim=True)
        if st["pk_pct"] is None:
            _line(lay, "PK: — (no kills yet)", dim=True)
        else:
            _line(lay, f"PK: {st['pk_pct']:.1f}% "
                       f"({st['pk_kills']}/{st['pk_opp']} kills)")

        # Goaltenders (mainline formula)
        lay = _tile(grid, "Goaltenders", 1, 0)
        goalies = sorted(gt["goalies"],
                         key=lambda p: safe_call(lambda: int(p.stats.games_played or 0), 0, context="team_analytics/get_games_played"),
                         reverse=True)
        if goalies:
            for g in goalies[:4]:
                gp = safe_call(lambda: int(g.stats.games_played or 0), 0, context="team_analytics/get_games_played")
                gsa = safe_call(lambda: int(g.stats.shots_against or 0), 0, context="team_analytics/get_shots_against")
                gsv = safe_call(lambda: int(g.stats.saves or 0), 0, context="team_analytics/get_saves")
                gga = gsa - gsv
                fname = safe_call(lambda: g.full_name, "?", context="team_analytics/get_player_name") or "?"
                if gp:
                    svp = f"{gsv / gsa * 100:.1f}%" if gsa else "—"
                    _line(lay, f"{fname}: {gp} GP, {svp} SV%, "
                               f"{gga / gp:.2f} GA/G")
                else:
                    _line(lay, f"{fname}: no games yet this season",
                          dim=True)
        else:
            _line(lay, "No goaltenders on roster", dim=True)

        # Scoring mix (mainline formula)
        lay = _tile(grid, "Scoring Mix", 1, 1)
        pos_goals = {}
        for p in sk["skaters"]:
            pos = _pos_value(p)
            pos_goals[pos] = pos_goals.get(pos, 0) + \
                safe_call(lambda: int(p.stats.goals or 0), 0, context="team_analytics/get_goals")
        if not played and ls and ls["by_pos"]:
            _line(lay, "last season's goals by position (LS)", dim=True)
            pos_goals = ls["by_pos"]
        total = max(1, sum(pos_goals.values()))
        for pos in ("C", "LW", "RW", "LD", "RD"):
            gls = pos_goals.get(pos, 0)
            bar = "■" * max(1, int(gls / total * 20)) if gls else "—"
            _line(lay, f"{pos:3s} {gls:3d} goals  {bar}")

        # Discipline (mainline formula)
        lay = _tile(grid, "Discipline", 1, 2)
        _big(lay, f"{pim / tgp:.1f}" if played else "—")
        _line(lay, "PIM per game" if played
              else "no games yet — nothing to discipline", dim=True)
        roster = safe_call(lambda: list(team.roster), [], context="team_analytics/load_roster") or []
        offenders = sorted(
            roster,
            key=lambda p: safe_call(lambda: int(p.stats.penalties_in_minutes or 0), 0, context="team_analytics/get_pim"),
            reverse=True)[:3]
        for p in offenders:
            pm = safe_call(lambda: int(p.stats.penalties_in_minutes or 0), 0, context="team_analytics/get_pim")
            if pm:
                fname = safe_call(lambda: p.full_name, "?", context="team_analytics/get_player_name") or "?"
                _line(lay, f"{fname}: {pm} PIM")

        # Top scorers (mainline formula)
        lay = _tile(grid, "Top Scorers", 2, 0, 1, 3)
        skaters = sorted(
            sk["skaters"],
            key=lambda p: safe_call(lambda: int(p.stats.points or 0), 0, context="team_analytics/get_points"),
            reverse=True)
        shown = 0
        for p in skaters[:5]:
            pts = safe_call(lambda: int(p.stats.points or 0), 0, context="team_analytics/get_points")
            if not pts:
                continue
            gp = max(1, safe_call(lambda: int(p.stats.games_played or 0), 0, context="team_analytics/get_games_played"))
            g = safe_call(lambda: int(p.stats.goals or 0), 0, context="team_analytics/get_goals")
            a = safe_call(lambda: int(p.stats.assists or 0), 0, context="team_analytics/get_assists")
            fname = safe_call(lambda: p.full_name, "?", context="team_analytics/get_player_name") or "?"
            _line(lay, f"{fname}: {g}G {a}A ({pts / gp:.2f} P/GP)")
            shown += 1
        if not shown and ls and ls["scorers"]:
            _line(lay, "Last season's leaders on this roster (LS):",
                  dim=True)
            for pts, p, p_ls in ls["scorers"][:5]:
                fname = safe_call(lambda: p.full_name, "?",
                                  context="team_analytics/ls_scorer")
                _line(lay, f"{fname}: {p_ls['g']}G {p_ls['a']}A "
                           f"({pts} pts in {p_ls['gp']} GP)")
        elif not shown:
            _line(lay, "No points recorded yet", dim=True)
        if not played:
            # Preseason: the tiles above are honest dashes + LS;
            # fill the rest of the screen with projected strength
            # and last season, labelled -- not a 60% void.
            try:
                from .base import empty_state_panels
                page.layout().addWidget(empty_state_panels(
                    self.game, "", context="analytics"), 1)
            except Exception:
                pass

    # -- league comparison ----------------------------------------------
    def _fill_league(self, team, gm, game):
        page = self._tab_widgets["league"]
        self._clear(page)
        teams = _league_teams(game)
        my_name = safe_call(lambda: team.team_name, "", context="team_analytics/get_team_name") or ""
        rows = []
        by_team = _special_teams_rows(gm)
        for t in teams:
            try:
                tname = safe_call(lambda: t.team_name, "", context="team_analytics/get_team_name") or ""
                gp = max(0, safe_call(lambda: int(getattr(t, "games_played", 0) or 0), 0, context="team_analytics/get_games_played"))
                if not gp:
                    continue
                gf = safe_call(lambda: int(getattr(t, "goals_for", 0) or 0), 0, context="team_analytics/get_goals_for")
                ga = safe_call(lambda: int(getattr(t, "goals_against", 0) or 0), 0, context="team_analytics/get_goals_against")
                st = _team_special_teams(t, gm, by_team)
                gt = _team_goalie_totals(t)
                sk = _skater_totals(t)
                rows.append({
                    "name": tname,
                    "gf_gp": gf / gp,
                    "ga_gp": ga / gp,
                    "pp": st["pp_pct"],
                    "pk": st["pk_pct"],
                    "sv": gt["sv_pct"],
                    "sh_pct": (gf / sk["shots"] * 100.0) if sk["shots"] else None,
                    "mine": tname == my_name,
                })
            except Exception:
                continue

        metrics = [
            ("gf_gp", "Goals For / Game", True),
            ("ga_gp", "Goals Against / Game", False),
            ("sh_pct", "Shooting %", True),
            ("sv", "Team Save %", True),
            ("pp", "Power Play %", True),
            ("pk", "Penalty Kill %", True),
        ]
        if not rows:
            _line(page.layout(), "No league games played yet — "
                                 "comparison unlocks once the season "
                                 "starts. Your first fixtures:", dim=True)
            for d, fx in _upcoming(game, my_name, 6):
                _line(page.layout(), f"{d}  {fx}" if d else fx)
            div = safe_call(lambda: team.division, "",
                            context="team_analytics/division") or ""
            rivals = [safe_call(lambda: t.team_name, "?",
                                context="team_analytics/rival")
                      for t in teams
                      if div and (safe_call(lambda: t.division, "",
                                            context="team_analytics/rival_div") or "") == div
                      and safe_call(lambda: t.team_name, "",
                                    context="team_analytics/rival_name") != my_name]
            if rivals:
                _line(page.layout(),
                      f"{div} Division rivals: " + ", ".join(rivals),
                      dim=True)
            page.layout().addStretch()
            return

        def avg(key):
            vals = [r[key] for r in rows if r[key] is not None]
            return sum(vals) / len(vals) if vals else None

        def rank(key, higher_better):
            me = next((r for r in rows if r["mine"]), None)
            if me is None or me[key] is None:
                return "—"
            contenders = [r for r in rows if r[key] is not None]
            better = sum(1 for r in contenders
                         if r is not me
                         and ((r[key] > me[key]) if higher_better
                              else (r[key] < me[key])))
            return f"{better + 1} of {len(contenders)}"

        mine = next((r for r in rows if r["mine"]), None)
        table = _make_table(4, ["Metric", "You", "League Avg", "Rank"])
        table.setRowCount(len(metrics))
        for i, (key, label, higher) in enumerate(metrics):
            mv = mine[key] if mine else None
            av = avg(key)
            table.setItem(i, 0, _cell(label, bold=True))
            table.setItem(i, 1, _cell(f"{mv:.2f}" if mv is not None else "—",
                                      bold=True, color=TOKENS["accent"]))
            table.setItem(i, 2, _cell(f"{av:.2f}" if av is not None else "—"))
            table.setItem(i, 3, _cell(rank(key, higher)))
        table.resizeColumnsToContents()
        page.layout().addWidget(QLabel("Your team vs the league "
                                       "(higher rank = better):"))
        page.layout().addWidget(table)
        page.layout().addStretch()

    # -- division --------------------------------------------------------
    def _fill_division(self, team, gm, game):
        page = self._tab_widgets["division"]
        self._clear(page)
        teams = _league_teams(game)
        my_div = safe_call(lambda: team.division, "", context="team_analytics/get_division") or ""
        my_name = safe_call(lambda: team.team_name, "", context="team_analytics/get_team_name") or ""
        rivals = [t for t in teams
                  if (safe_call(lambda: t.division, "", context="team_analytics/get_division") or "") == my_div] if my_div else []

        if not rivals:
            _line(page.layout(), "Division data unavailable.", dim=True)
            page.layout().addStretch()
            return

        def points(t):
            w = safe_call(lambda: int(getattr(t, "wins", 0) or 0), 0, context="team_analytics/get_wins")
            otl = safe_call(lambda: int(getattr(t, "ot_losses", 0) or 0), 0, context="team_analytics/get_ot_losses")
            return 2 * w + otl + getattr(t, "bonus_points", 0)

        rivals.sort(key=points, reverse=True)
        table = _make_table(8, ["Team", "GP", "W", "L", "OTL",
                                "PTS", "GF", "GA"])
        table.setRowCount(len(rivals))
        for i, t in enumerate(rivals):
            tname = safe_call(lambda: t.team_name, "?", context="team_analytics/get_team_name") or "?"
            w = safe_call(lambda: int(getattr(t, "wins", 0) or 0), 0, context="team_analytics/get_wins")
            l = safe_call(lambda: int(getattr(t, "losses", 0) or 0), 0, context="team_analytics/get_losses")
            otl = safe_call(lambda: int(getattr(t, "ot_losses", 0) or 0), 0, context="team_analytics/get_ot_losses")
            gf = safe_call(lambda: int(getattr(t, "goals_for", 0) or 0), 0, context="team_analytics/get_goals_for")
            ga = safe_call(lambda: int(getattr(t, "goals_against", 0) or 0), 0, context="team_analytics/get_goals_against")
            is_me = tname == my_name
            vals = [tname, w + l + otl, w, l, otl, points(t), gf, ga]
            for j, v in enumerate(vals):
                table.setItem(i, j, _cell(v, bold=is_me,
                                          color=TOKENS["accent"] if is_me else None))
        table.resizeColumnsToContents()
        page.layout().addWidget(QLabel(f"{my_div} Division standings:"))
        page.layout().addWidget(table)
        page.layout().addStretch()

    # -- line combos -----------------------------------------------------
    def _fill_lines(self, team):
        page = self._tab_widgets["lines"]
        self._clear(page)
        lineup = safe_call(lambda: getattr(team, "lineup", None), None, context="team_analytics/get_lineup")
        roster = safe_call(lambda: list(team.roster), [], context="team_analytics/load_roster") or []
        ahl = safe_call(lambda: list(team.ahl_roster), [], context="team_analytics/load_ahl_roster") or []
        by_id = {}
        for p in roster + ahl:
            pid = safe_call(lambda: getattr(p, "id", None), None, context="team_analytics/get_player_id")
            if pid is not None:
                by_id[pid] = p

        def line_card(lay, label, pls):
            g = sum(safe_call(lambda: int(p.stats.goals or 0), 0, context="team_analytics/get_goals") for p in pls)
            a = sum(safe_call(lambda: int(p.stats.assists or 0), 0, context="team_analytics/get_assists") for p in pls)
            if g + a:
                _big(lay, f"{g}G · {a}A · {g + a}P")
            else:
                from .base import last_season_line
                ls_pts = sum((last_season_line(p) or {}).get("pts", 0)
                             for p in pls)
                _big(lay, f"LS {ls_pts}P" if ls_pts else "—")
                _line(lay, "combined last-season points" if ls_pts
                      else "no production on file yet", dim=True)
            _line(lay, label, dim=True)
            for p in pls:
                fname = safe_call(lambda: p.full_name, "?", context="team_analytics/get_player_name") or "?"
                pos = _pos_value(p)
                pg = safe_call(lambda: int(p.stats.goals or 0), 0, context="team_analytics/get_goals")
                pa = safe_call(lambda: int(p.stats.assists or 0), 0, context="team_analytics/get_assists")
                _line(lay, f"{fname} ({pos}) — {pg}G {pa}A")

        grid = QGridLayout()
        grid.setSpacing(10)
        page.layout().addLayout(grid)
        page.layout().addStretch()

        fwd_lines, d_pairs = _normalize_lines(lineup, by_id)

        any_lines = any(fwd_lines) or any(d_pairs)
        if not any_lines:
            _line(page.layout(),
                  "Line combinations are not set — assign them on the "
                  "Lines screen to see per-line production.", dim=True)
            return

        for i, pls in enumerate(fwd_lines[:4]):
            if not pls:
                continue
            lay = _tile(grid, f"Line {i + 1}", 0, i)
            line_card(lay, "forwards", pls)
        for i, pls in enumerate(d_pairs[:3]):
            if not pls:
                continue
            lay = _tile(grid, f"Pair {i + 1}", 1, i)
            line_card(lay, "defense", pls)

    # -- trends ----------------------------------------------------------
    def _fill_trends(self, team, game):
        page = self._tab_widgets["trends"]
        self._clear(page)
        name = safe_call(lambda: team.team_name, "", context="team_analytics/get_team_name") or ""
        games = _played_games_for(game, name, 10)

        if not games:
            _line(page.layout(), "No games played yet this season — "
                                 "trends appear after the first game. "
                                 "Coming up:", dim=True)
            for d, fx in _upcoming(game, name, 8):
                _line(page.layout(), f"{d}  {fx}" if d else fx)
            page.layout().addStretch()
            return

        w = sum(1 for g in games if g["result"] == "W")
        l = sum(1 for g in games if g["result"] == "L")
        otl = sum(1 for g in games if g["result"] == "OTL")
        gf = sum(g["gf"] for g in games)
        ga = sum(g["ga"] for g in games)

        n = len(games)
        lay = _tile(page.layout(), "Last 10 Games")
        _big(lay, f"{w}-{l}-{otl}")
        _line(lay, f"W-L-OTL over the last {n}", dim=True)
        _line(lay, f"{gf} goals for, {ga} against "
                   f"({gf / n:.2f} / {ga / n:.2f} per game)")

        table = _make_table(4, ["Opponent", "Score", "Result", "Diff"])
        table.setRowCount(n)
        for i, g in enumerate(games):
            res, color = g["result"], {"W": TOKENS["good"], "L": TOKENS["danger"],
                                       "OTL": TOKENS["warn2"]}[g["result"]]
            table.setItem(i, 0, _cell(g["opp"]))
            table.setItem(i, 1, _cell(f"{g['gf']}–{g['ga']}"))
            table.setItem(i, 2, _cell(res, bold=True, color=color))
            table.setItem(i, 3, _cell(f"{g['gf'] - g['ga']:+d}"))
        table.resizeColumnsToContents()
        page.layout().addWidget(table)

        # season pace
        gw = safe_call(lambda: int(getattr(team, "wins", 0) or 0), 0, context="team_analytics/get_wins")
        gl = safe_call(lambda: int(getattr(team, "losses", 0) or 0), 0, context="team_analytics/get_losses")
        gotl = safe_call(lambda: int(getattr(team, "ot_losses", 0) or 0), 0, context="team_analytics/get_ot_losses")
        gp = gw + gl + gotl
        if gp:
            pts = 2 * gw + gotl
            league = getattr(_resolve_gm(self.game), "league", None)
            season_games = int(getattr(league, "season_games_count", 0)
                               or 84)
            pace = pts / gp * season_games
            pl = _tile(page.layout(), "Season Pace")
            _big(pl, f"{pace:.0f} pts")
            _line(pl, f"{pts} points in {gp} games — {season_games}-game pace", dim=True)
        page.layout().addStretch()
