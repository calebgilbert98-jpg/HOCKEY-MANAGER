"""How the club is doing: where it stands in the league on the numbers
that matter, whether it is getting better, who does the work, and what
each line and pair has given you.

Your own players, shot maps and the analyst are on the Analytics page's
first tab; standings are on the Standings page. Everything here comes
from the season's own totals.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QTabWidget,
    QVBoxLayout, QWidget,
)
from native_ui.widgets.league_dots import LeagueDots, ordinal, standing
from native_ui.widgets.rolling_goals import RollingGoals

from .base import (
    BaseScreen, avatar_icon, bar_panel, clear_layout, last_season_line,
    left_click,
)

from native_ui.safe import safe_call
from native_ui.theme import style_text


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
# the numbers
# ---------------------------------------------------------------------------

def _pct(v):
    return f"{v:.1f}%"


def _per_night(v):
    return f"{v:.2f}"


def _whole(v):
    return f"{v:.1f}"


# (key, what it is called, high is good, how it is written, how it is
#  said in a sentence)
MEASURES = [
    ("gf", "Goals a night", True, _per_night, "scoring"),
    ("ga", "Goals against", False, _per_night, "keeping goals out"),
    ("sf", "Shots a night", True, _whole, "getting shots"),
    ("sa", "Shots against", False, _whole, "holding down shots"),
    ("sh", "Shooting", True, _pct, "finishing"),
    ("sv", "Saves", True, _pct, "stopping the puck"),
    ("pp", "Power play", True, _pct, "the power play"),
    ("pk", "Penalty kill", True, _pct, "killing penalties"),
]


def league_numbers(teams, gm):
    """{measure: {club: number}} for every club that has played."""
    out = {m[0]: {} for m in MEASURES}
    by_team = _special_teams_rows(gm)
    for t in teams:
        gp = int(getattr(t, "games_played", 0) or 0)
        if not gp:
            continue
        gt, sk = _team_goalie_totals(t), _skater_totals(t)
        st = _team_special_teams(t, gm, by_team)
        for key, v in (
                ("gf", sk["gf"] / gp), ("ga", gt["ga"] / gp),
                ("sf", sk["shots"] / gp if sk["shots"] else None),
                ("sa", gt["sa"] / gp if gt["sa"] else None),
                ("sh", sk["gf"] / sk["shots"] * 100
                 if sk["shots"] else None),
                ("sv", gt["sv_pct"]), ("pp", st["pp_pct"]),
                ("pk", st["pk_pct"])):
            if v is not None:
                out[key][t.team_name] = v
    return out


def best_and_worst(numbers, mine):
    """A sentence: what the club does best and worst in the league."""
    placed = sorted(
        (standing(numbers[key], mine, good), say, len(numbers[key]))
        for key, _label, good, _text, say in MEASURES
        if numbers[key].get(mine) is not None)
    if len(placed) < 2 or placed[0][2] < 4:
        return ""
    best, worst = placed[0], placed[-1]
    return (f"Best at {best[1]}, {ordinal(best[0])} of {best[2]}. "
            f"Worst at {worst[1]}, {ordinal(worst[0])}.")


def _n(p, key):
    return int(getattr(getattr(p, "stats", None), key, 0) or 0)


# ---------------------------------------------------------------------------
# screen
# ---------------------------------------------------------------------------

class TeamAnalyticsScreen(BaseScreen):
    """The club's season in numbers (your players' are on Analytics)."""

    title = "Team Analytics"

    def _build_body(self):
        self._team_lbl = QLabel("")
        style_text(self._team_lbl, "text_strong", 20, 800)
        self._say_lbl = QLabel("")
        self._say_lbl.setWordWrap(True)
        style_text(self._say_lbl, "text_soft", 13)
        self._layout.addWidget(self._team_lbl)
        self._layout.addWidget(self._say_lbl)
        self.tabs = QTabWidget()
        self._tab_widgets = {}
        for key, label in (("season", "The season"),
                           ("lines", "Lines and pairs")):
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setFrameShape(QFrame.NoFrame)
            page = QWidget()
            lay = QVBoxLayout(page)
            lay.setContentsMargins(0, 8, 4, 0)
            lay.setSpacing(10)
            area.setWidget(page)
            self.tabs.addTab(area, label)
            self._tab_widgets[key] = page
        self.tabs.currentChanged.connect(self._fill_open_tab)
        self._layout.addWidget(self.tabs, 1)

    def refresh(self):
        team = _user_team(self.game)
        if team is None:
            self._team_lbl.setText("No club loaded")
            self._say_lbl.setText("")
            return
        self._team_lbl.setText(self._headline(team))
        # Only the tab in front; the other when it is opened.
        self._stale = set(self._tab_widgets)
        self._fill_open_tab()

    def _headline(self, team):
        w, l, otl = (int(getattr(team, k, 0) or 0)
                     for k in ("wins", "losses", "ot_losses"))
        gp = w + l + otl
        if not gp:
            return team.team_name
        pts = 2 * w + otl + int(getattr(team, "bonus_points", 0) or 0)
        length = int(getattr(_league(self.game), "season_games_count", 0)
                     or 82)
        if gp >= length:
            return f"{team.team_name}: {w}-{l}-{otl}, {pts} points"
        return (f"{team.team_name}: {w}-{l}-{otl}, on pace for "
                f"{pts / gp * length:.0f} points")

    def _fill_open_tab(self, _index=None):
        team = _user_team(self.game)
        key = ("season", "lines")[max(0, self.tabs.currentIndex())]
        if team is None or key not in getattr(self, "_stale", ()):
            return
        self._stale.discard(key)
        lay = self._tab_widgets[key].layout()
        clear_layout(lay)
        if key == "season":
            self._fill_season(team, lay)
        else:
            self._fill_lines(team, lay)

    # -- pieces ----------------------------------------------------------
    @staticmethod
    def _card(title, note=""):
        card = QFrame()
        card.setObjectName("tile")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(6)
        top = QHBoxLayout()
        head = QLabel(title)
        style_text(head, "text_strong", 15, 700)
        top.addWidget(head)
        top.addStretch()
        if note:
            says = QLabel(note)
            style_text(says, "muted", 12)
            top.addWidget(says)
        lay.addLayout(top)
        return card, lay

    def _man(self, p, line, figure, size=40):
        """A face, his name, what he has done. Click for his page."""
        holder = QWidget()
        holder.setCursor(Qt.PointingHandCursor)
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 1, 0, 1)
        row.setSpacing(10)
        face = QLabel()
        face.setPixmap(avatar_icon(p, size=size).pixmap(size, size))
        row.addWidget(face)
        words = QVBoxLayout()
        words.setSpacing(0)
        for text, tone, px, weight in (
                (str(getattr(p, "full_name", "?")), "text_strong", 13, 700),
                (line, "muted", 12, 500)):
            lab = QLabel(text)
            style_text(lab, tone, px, weight)
            words.addWidget(lab)
        row.addLayout(words, 1)
        big = QLabel(figure)
        style_text(big, "text_strong", 17, 800)
        row.addWidget(big)
        holder.mouseReleaseEvent = left_click(
            lambda p=p: self._open_man(p))
        return holder

    def _open_man(self, p):
        show = getattr(self.main_window, "show_player", None)
        if callable(show):
            show(p)

    # -- the season ------------------------------------------------------
    def _fill_season(self, team, lay):
        if not int(getattr(team, "games_played", 0) or 0):
            from .award_races import before_the_season
            last = [ls for ls in map(last_season_line, team.roster) if ls]
            goals = sum(ls.get("g", 0) or 0 for ls in last)
            self._say_lbl.setText("")
            lay.addWidget(before_the_season(
                self.game, "No games played yet."
                + (f" The men on this roster scored {goals} goals last "
                   "season." if goals else "")), 1)
            return
        gm = _resolve_gm(self.game)
        mine = team.team_name
        teams = [t for t in _league_teams(self.game)]
        numbers = league_numbers(teams, gm)
        self._say_lbl.setText(best_and_worst(numbers, mine))
        top = QHBoxLayout()
        top.setSpacing(10)
        card, cl = self._card(
            "Where you stand", "Every dot is a club. Hover for whose.")
        dots = LeagueDots()
        dots.show_rows([(label, numbers[key], good, text)
                        for key, label, good, text, _say in MEASURES], mine)
        cl.addWidget(dots)
        cl.addStretch()
        top.addWidget(card, 3)
        side = QVBoxLayout()
        side.setSpacing(10)
        games = [(g["gf"], g["ga"])
                 for g in _played_games_for(self.game, mine, 200)]
        if games:
            card, cl = self._card("Goals, ten games at a time")
            graph = RollingGoals()
            graph.show_games(games)
            cl.addWidget(graph, 1)
            side.addWidget(card, 1)
        side.addWidget(self._by_position(team))
        top.addLayout(side, 2)
        lay.addLayout(top)
        lay.addLayout(self._who(team))
        lay.addStretch()

    def _by_position(self, team):
        goals = {}
        for p in team.roster:
            if not _is_goalie(p):
                pos = _pos_value(p)
                goals[pos] = goals.get(pos, 0) + _n(p, "goals")
        total = max(1, sum(goals.values()))
        top = max(goals.values(), default=1) or 1
        rows = [(word, goals.get(pos, 0), top,
                 f"{goals.get(pos, 0)}  ({goals.get(pos, 0) / total:.0%})")
                for pos, word in (("C", "Centres"), ("LW", "Left wings"),
                                  ("RW", "Right wings"),
                                  ("LD", "Left defence"),
                                  ("RD", "Right defence"))]
        return bar_panel("Where the goals come from", rows)

    def _who(self, team):
        """Three columns of men: the scorers, the goalies, the box."""
        row = QHBoxLayout()
        row.setSpacing(10)
        men = [p for p in team.roster if not _is_goalie(p)]
        total = max(1, sum(_n(p, "goals") for p in men))
        scorers = sorted(men, key=lambda p: (
            -_n(p, "goals") - _n(p, "assists"), -_n(p, "goals")))[:5]
        nets = sorted((p for p in team.roster
                       if _is_goalie(p) and _n(p, "games_played")),
                      key=lambda p: -_n(p, "games_played"))[:3]
        sinners = [p for p in sorted(
            team.roster, key=lambda p: -_n(p, "penalties_in_minutes"))[:5]
            if _n(p, "penalties_in_minutes")]
        played = max(1, int(team.games_played))
        pim = sum(_n(p, "penalties_in_minutes") for p in team.roster)
        for title, note, rows in (
                ("Who scores", "points", [
                    (p, f"{_n(p, 'goals')} goals, {_n(p, 'assists')} "
                     f"assists, {_n(p, 'goals') / total:.0%} of the goals",
                     str(_n(p, "goals") + _n(p, "assists")))
                    for p in scorers
                    if _n(p, "goals") + _n(p, "assists")]),
                ("Who stops them", "save percentage", [
                    (p, f"{_n(p, 'games_played')} of {played} games, "
                     f"{_n(p, 'wins')} wins, "
                     f"{(_n(p, 'shots_against') - _n(p, 'saves')) / max(1, _n(p, 'games_played')):.2f} against",
                     f"{_n(p, 'saves') / max(1, _n(p, 'shots_against')):.3f}"
                     .lstrip("0"))
                    for p in nets]),
                ("Who is in the box",
                 f"minutes, {pim / played:.1f} a night as a team", [
                     (p, f"{_n(p, 'games_played')} games",
                      str(_n(p, "penalties_in_minutes")))
                     for p in sinners])):
            card, cl = self._card(title, note)
            for r in rows:
                cl.addWidget(self._man(*r))
            if not rows:
                none = QLabel("Nobody yet.")
                style_text(none, "muted", 12)
                cl.addWidget(none)
            cl.addStretch()
            row.addWidget(card, 1)
        return row

    # -- lines and pairs -------------------------------------------------
    def _fill_lines(self, team, lay):
        men = list(team.roster) + list(getattr(team, "ahl_roster", None)
                                       or [])
        lines, pairs = _normalize_lines(
            getattr(team, "lineup", None),
            {p.id: p for p in men if getattr(p, "id", None) is not None})
        units = ([(f"Line {i + 1}", u) for i, u in enumerate(lines) if u]
                 + [(f"Pair {i + 1}", u) for i, u in enumerate(pairs) if u])
        if not units:
            from .base import empty_state_panels
            lay.addWidget(empty_state_panels(
                self.game, "No lines are set. Set them on the Lines page "
                "and each one's season shows here."), 1)
            return
        goals = sum(_n(p, "goals") for p in men)
        say = QLabel(
            "What the men on each unit have scored this season, whoever "
            "they played with." if goals else
            "Nobody has scored yet this season. Last season's points are "
            "shown.")
        style_text(say, "muted", 12)
        lay.addWidget(say)
        grid = QGridLayout()
        grid.setSpacing(10)
        at = {"Line": [], "Pair": []}
        for title, unit in units:
            at[title[:4]].append(self._unit(title, unit, goals))
        for i, card in enumerate(at["Line"]):
            grid.addWidget(card, i // 2, i % 2 * 3, 1, 3)
        for i, card in enumerate(at["Pair"]):
            grid.addWidget(card, 2, i * 2, 1, 2)
        for c in range(6):
            grid.setColumnStretch(c, 1)
        lay.addLayout(grid)
        lay.addStretch()

    def _unit(self, title, unit, goals):
        def line(p):
            if goals:
                return _n(p, "goals"), _n(p, "assists")
            ls = last_season_line(p) or {}
            return int(ls.get("g", 0) or 0), int(ls.get("a", 0) or 0)
        got = [line(p) for p in unit]
        g, a = (sum(x[k] for x in got) for k in (0, 1))
        card, cl = self._card(title, f"{g} goals, {a} assists")
        for p, (pg, pa) in zip(unit, got):
            cl.addWidget(self._man(
                p, f"{_pos_value(p)}, {pg} goals, {pa} assists",
                str(pg + pa), size=52))
        cl.addStretch()
        return card
