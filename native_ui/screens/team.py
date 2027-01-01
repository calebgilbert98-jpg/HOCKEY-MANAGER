"""Team overview: quick at-a-glance page for any league team (read-only).

Port of web_ui/screens/team.py. Header: team name, record,
division/conference rank, streak. Sections: team leaders
(points/goals/assists), recent form, cap space, roster list.

This was the web UI's "TEAM NOT FOUND" page -- the bug was a lookup
issue in the HTTP layer. The native port looks up the team object
directly from the game, with tolerant name matching and a user-team
fallback, so a 404 can never happen.
"""
import re

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTabWidget, QTableWidget,
    QTableWidgetItem, QScrollArea, QFrame, QAbstractItemView, QHeaderView,
)
from PySide6.QtCore import Qt

from .base import BaseScreen, clear_layout, make_table, decorate_player_row
from .stats import fit_table_weights
from ..widgets.player_table import PlayerTable
from native_ui.safe import safe_call
from native_ui.theme import TOKENS, style_text


def _gm(game):
    return safe_call(lambda: getattr(game, "game_manager", None), context="team/resolve_gm") or game


def _league(game):
    return safe_call(lambda: _gm(game).league, context="team/resolve_league")


def _user_team(game):
    return (safe_call(lambda: _gm(game).user_team, context="team/resolve_user_team")
            or safe_call(lambda: getattr(game, "user_team", None), context="team/resolve_user_team"))


def _norm_team_key(s):
    """Normalize a team name/abbr for tolerant matching."""
    s = str(s or "").strip().lower()
    s = re.sub(r"\s+", " ", s)
    return re.sub(r"[^a-z0-9 ]", "", s).strip()


def _team_abbrs(t):
    out = []
    for attr in ("abbr", "abbreviation", "team_abbr", "short_name"):
        v = safe_call(lambda: getattr(t, attr, ""), "", context="team/abbr_attr") or ""
        if v and str(v).strip():
            out.append(str(v).strip())
    return out


def find_team(game, name):
    """Find a Team object by name with tolerant matching.

    Match order (first hit wins): exact team_name, normalized team_name,
    abbreviation (exact, case-insensitive), normalized abbreviation.
    Last resort: the user's team (never None -> never "not found").
    """
    league = _league(game)
    teams = safe_call(lambda: list(getattr(league, "teams", []) or []),
                  [],
                      context="team/find_teams") or []
    user_team = _user_team(game)
    if user_team is not None and all(t is not user_team for t in teams):
        teams = [user_team] + teams
    if not teams:
        return user_team
    raw = str(name or "")
    want = raw.strip().lower()
    want_norm = _norm_team_key(raw)
    # 1. exact team_name
    for t in teams:
        tn = safe_call(lambda: str(getattr(t, "team_name", "")).strip().lower(),
                   "",
                       context="team/find_team_name")
        if tn == want:
            return t
    # 2. normalized team_name
    if want_norm:
        for t in teams:
            if _norm_team_key(safe_call(lambda: getattr(t, "team_name", ""),
                                    "",
                                        context="team/find_norm_name")) == want_norm:
                return t
    # 3. abbreviation, exact (case-insensitive)
    if want:
        for t in teams:
            for ab in _team_abbrs(t):
                if ab.strip().lower() == want:
                    return t
    # 4. normalized abbreviation
    if want_norm:
        for t in teams:
            for ab in _team_abbrs(t):
                if _norm_team_key(ab) == want_norm:
                    return t
    # 5. last resort: user's team
    return user_team


def _pstat(p, field):
    """Authoritative season stat: sim writes p.stats; legacy direct
    attrs (p.goals etc.) stay 0 all season (lane D: leaders all 0
    after 8 GP). Same contract as stats.py/main_window._pstat."""
    st = getattr(p, "stats", None)
    if st is not None:
        v = getattr(st, field, None)
        if v is not None:
            return int(v or 0)
    return int(getattr(p, field, 0) or 0)


def _clean_pos(p):
    try:
        from native_ui.utils import _clean_position
        return _clean_position(getattr(p, "primary_position", ""))
    except Exception:
        pos = getattr(p, "primary_position", "")
        return str(getattr(pos, "value", pos) or "?")


def leaders_for_team(t):
    """Top-5 skaters by points: (name, pos, gp, g, a) as strings."""
    roster = safe_call(lambda: list(getattr(t, "roster", []) or []), [],
                       context="team/leaders_roster") or []
    # str(PlayerPosition.GOALIE) is "PlayerPosition.GOALIE", so the old
    # `not in ("G", "GOALIE")` filter never excluded goalies.
    skaters = [p for p in roster if _clean_pos(p) != "G"]
    out = []
    for p in sorted(skaters,
                    key=lambda p: (-(_pstat(p, "goals")
                                     + _pstat(p, "assists")),
                                   -_pstat(p, "goals")))[:5]:
        out.append((
            safe_call(lambda: getattr(p, "full_name", "?"), "?",
                      context="team/leaders_name"),
            _clean_pos(p),
            str(_pstat(p, "games_played")),
            str(_pstat(p, "goals")), str(_pstat(p, "assists")),
        ))
    return out


def _prior_line(p):
    """Last-season line {gp,g,a,w,sv,sa} or None.

    prior_season_stats (seeded at generation) first, else the newest
    season_history season summed across stints (post-rollover)."""
    st = getattr(p, "prior_season_stats", None)
    if st is not None and int(getattr(st, "games_played", 0) or 0) > 0:
        return {"gp": int(st.games_played), "g": int(getattr(st, "goals", 0) or 0),
                "a": int(getattr(st, "assists", 0) or 0),
                "w": int(getattr(st, "wins", 0) or 0),
                "sv": int(getattr(st, "saves", 0) or 0),
                "sa": int(getattr(st, "shots_against", 0) or 0)}
    hist = [h for h in (getattr(p, "season_history", None) or [])
            if isinstance(h, dict) and h.get("season") is not None]
    if not hist:
        return None
    newest = max(h["season"] for h in hist)
    rows = [h for h in hist if h["season"] == newest]
    gp = sum(int(h.get("gp", 0) or 0) for h in rows)
    if gp <= 0:
        return None
    return {"gp": gp,
            "g": sum(int(h.get("g", 0) or 0) for h in rows),
            "a": sum(int(h.get("a", 0) or 0) for h in rows),
            "w": sum(int(h.get("w", 0) or 0) for h in rows),
            "sv": sum(int(h.get("sv", 0) or 0) for h in rows),
            "sa": sum(int(h.get("sa", 0) or 0) for h in rows)}


def _pos_group_of(p):
    pos = _clean_pos(p)
    return "G" if pos == "G" else "D" if pos in ("LD", "RD", "D") else "F"


def preseason_leaders(t, count=5):
    """(mode, rows) for a club with no current-season points.

    mode "last_season" when prior lines exist, else "ones_to_watch"
    (by rating). Either way the list is position-mixed -- best F,
    best D and the goalie are seeded in, never five skaters at 0 PTS
    under a "Team Leaders" heading (the lying-UI defect).
    Row: {player,name,pos,gp,g,a,detail} (gp/g/a '' when n/a)."""
    roster = safe_call(lambda: list(getattr(t, "roster", []) or []), [],
                       context="team/preseason_roster") or []
    if not roster:
        return "ones_to_watch", []
    prior = {id(p): _prior_line(p) for p in roster}
    if any(prior.values()):
        def pts(p):
            ln = prior[id(p)]
            return (ln["g"] + ln["a"]) if ln else -1
        def goalie_key(p):
            ln = prior[id(p)] or {}
            return (ln.get("w", 0),
                    ln["sv"] / ln["sa"] if ln.get("sa") else 0.0)
        picked = []
        for group, key in (("F", pts), ("D", pts), ("G", goalie_key)):
            cands = [p for p in roster if _pos_group_of(p) == group
                     and prior[id(p)] and p not in picked]
            if cands:
                picked.append(max(cands, key=key))
        rest = sorted((p for p in roster if p not in picked
                       and prior[id(p)] and _pos_group_of(p) != "G"),
                      key=pts, reverse=True)
        picked = (picked + rest)[:count]
        rows = []
        for p in picked:
            ln = prior[id(p)]
            if _pos_group_of(p) == "G":
                svp = ln["sv"] / ln["sa"] if ln["sa"] else 0.0
                detail = f"{ln['w']} W · {svp:.3f} SV%"
                rows.append({"player": p, "name": getattr(p, "full_name", "?"),
                             "pos": _clean_pos(p), "gp": str(ln["gp"]),
                             "g": "—", "a": "—", "detail": detail})
            else:
                rows.append({"player": p, "name": getattr(p, "full_name", "?"),
                             "pos": _clean_pos(p), "gp": str(ln["gp"]),
                             "g": str(ln["g"]), "a": str(ln["a"]),
                             "detail": f"{ln['g'] + ln['a']} PTS"})
        return "last_season", rows
    # No prior lines at all: ones to watch by rating, still mixed.
    try:
        from .base import _ovr
    except Exception:
        _ovr = lambda p: int(getattr(p, "overall", 0) or 0)
    pool = sorted(roster, key=_ovr, reverse=True)
    picked = []
    for group in ("G", "F", "D"):
        best = next((p for p in pool if _pos_group_of(p) == group
                     and p not in picked), None)
        if best is not None:
            picked.append(best)
    young = [p for p in pool if p not in picked
             and int(getattr(p, "age", 99) or 99) <= 24]
    if young and len(picked) < count:
        picked.append(young[0])
    for p in pool:
        if len(picked) >= count:
            break
        if p not in picked:
            picked.append(p)
    rows = [{"player": p, "name": getattr(p, "full_name", "?"),
             "pos": _clean_pos(p), "gp": "—", "g": "—", "a": "—",
             "detail": f"{_ovr(p)} OVR"
                       + (" · breakout" if int(getattr(p, "age", 99) or 99) <= 24 else "")}
            for p in picked[:count]]
    return "ones_to_watch", rows


def leaders_panel(t):
    """(title, rows) -- current leaders once points exist, honest
    preseason fallback (last season / ones to watch) before that."""
    roster = safe_call(lambda: list(getattr(t, "roster", []) or []), [],
                       context="team/leaders_panel_roster") or []
    skaters = [p for p in roster if _clean_pos(p) != "G"]
    if skaters and max(_pstat(p, "goals") + _pstat(p, "assists")
                       for p in skaters) > 0:
        rows = [{"player": p, "name": getattr(p, "full_name", "?"),
                 "pos": _clean_pos(p),
                 "gp": str(_pstat(p, "games_played")),
                 "g": str(_pstat(p, "goals")),
                 "a": str(_pstat(p, "assists")),
                 "detail": f"{_pstat(p, 'goals') + _pstat(p, 'assists')} PTS"}
                for p in sorted(skaters,
                                key=lambda p: -(_pstat(p, "goals")
                                                + _pstat(p, "assists")))[:5]]
        return "Team Leaders", rows
    mode, rows = preseason_leaders(t)
    title = ("Team Leaders — Last Season" if mode == "last_season"
             else "Ones to Watch")
    return title, rows


def _result_name(v):
    return str(getattr(v, "team_name", v) or "")


def results_for_team(game, name, regular_only=True):
    """Chronological [(res, mine, theirs, opp, vs)] from gm.game_results.

    league.schedule entries carry no home_score (0 played dicts in the
    lane D in-season save), so the old schedule scan always found
    nothing: streak "—", no Recent Form. game_results is the ledger
    the hub already derives form from; overtime/shootout flags give
    real OTL instead of the old 1-goal-loss guess.
    """
    gm = _gm(game)
    regular, preseason = [], []
    for r in getattr(gm, "game_results", None) or []:
        if not isinstance(r, dict):
            continue
        hn, an = _result_name(r.get("home_team")), _result_name(r.get("away_team"))
        if name not in (hn, an):
            continue
        hs, aws = r.get("home_score"), r.get("away_score")
        if hs is None or aws is None:
            continue
        mine, theirs = (hs, aws) if hn == name else (aws, hs)
        winner = _result_name(r.get("winner"))
        if winner:
            won = winner == name
        else:
            won = mine > theirs
        res = ("W" if won else
               "OTL" if (r.get("overtime") or r.get("shootout")) else "L")
        entry = (res, mine, theirs,
                 an if hn == name else hn,
                 "vs" if hn == name else "@")
        (preseason if r.get("preseason") else regular).append(entry)
    if regular_only:
        return regular
    # Recent Form in preseason: show preseason until regular games exist,
    # never mix preseason into a regular-season form/streak.
    return regular or preseason


def streak_str(results):
    """'W8'/'L3' from chronological results; OTL counts as a loss."""
    if not results:
        return "—"
    last = "W" if results[-1][0] == "W" else "L"
    n = 0
    for res, *_ in reversed(results):
        if ("W" if res == "W" else "L") == last:
            n += 1
        else:
            break
    return f"{last}{n}"


def _fmt_money(n):
    try:
        n = int(n or 0)
    except Exception:
        return "$0"
    if n < 0:
        return "-" + _fmt_money(-n)
    if n >= 1_000_000:
        return f"${n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"${round(n / 1_000)}K"
    return f"${n:,}"


class TeamScreen(BaseScreen):
    """Read-only overview of a single team."""

    title = "Team"

    def _build_body(self):
        self._team = None
        self._fallback_note = QLabel("")
        style_text(self._fallback_note, "gold", 12, None, italic=True)
        self._fallback_note.setWordWrap(True)
        self._fallback_note.setVisible(False)
        self._layout.addWidget(self._fallback_note)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        self._host = QWidget()
        self._host_layout = QVBoxLayout(self._host)
        self._host_layout.setAlignment(Qt.AlignTop)
        self._host_layout.setSpacing(12)
        scroll.setWidget(self._host)
        self._layout.addWidget(scroll, 1)

    # ------------------------------------------------------------------
    def set_team(self, team_name):
        """Select which team this screen shows. Never leaves the screen
        empty: falls back to the user's team, then the first league team."""
        league = _league(self.game)
        t = find_team(self.game, team_name)
        note = ""
        if t is None:
            teams = safe_call(lambda: list(getattr(league, "teams", []) or []),
                          [],
                              context="team/load_teams") or []
            t = teams[0] if teams else None
        else:
            tn = safe_call(lambda: getattr(t, "team_name", ""), "", context="team/load_team_name")
            if str(team_name or "").strip().lower() not in (
                    str(tn).strip().lower(),):
                # name matched tolerantly or fell back to user team
                ut = _user_team(self.game)
                if t is ut and team_name:
                    note = (f'Could not match "{team_name}" exactly — '
                            "showing your team instead.")
        self._team = t
        self._fallback_note.setText(note)
        self._fallback_note.setVisible(bool(note))
        self._render()

    def _current_team(self):
        if self._team is not None:
            return self._team
        t = _user_team(self.game)
        if t is None:
            league = _league(self.game)
            teams = safe_call(lambda: list(getattr(league, "teams", []) or []),
                          [],
                              context="team/ensure_teams") or []
            t = teams[0] if teams else None
        self._team = t
        return t

    # ------------------------------------------------------------------
    def refresh(self):
        self._render()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        for t in self.findChildren(QTableWidget):
            ws = getattr(t, "_lane1_weights", None)
            if ws and t.isVisible():
                fit_table_weights(t, ws)

    def _clear_host(self):
        layout = self._host_layout
        clear_layout(layout)

    @staticmethod
    def _clear_inner(layout):
        clear_layout(layout)

    def _render(self):
        self._clear_host()
        t = self._current_team()
        if t is None:
            lbl = QLabel("No team data available yet.")
            lbl.setAlignment(Qt.AlignCenter)
            style_text(lbl, "faint", 14)
            self._host_layout.addWidget(lbl)
            return
        user_team = _user_team(self.game)
        is_user = t is user_team
        league = _league(self.game)

        name = safe_call(lambda: getattr(t, "team_name", "?"), "?", context="team/header_name")
        w = safe_call(lambda: int(getattr(t, "wins", 0) or 0), 0, context="team/header_wins")
        l = safe_call(lambda: int(getattr(t, "losses", 0) or 0), 0, context="team/header_losses")
        # ot_losses is the canonical field (identity band/standings);
        # reading otl/overtime_losses made this header disagree.
        otl = safe_call(lambda: int(getattr(t, "ot_losses", 0)
                                or getattr(t, "otl", 0)
                                or getattr(t, "overtime_losses", 0) or 0), 0,
                        context="team/header_otl")
        pts = w * 2 + otl + getattr(t, "bonus_points", 0)
        gp = w + l + otl

        # ---- header ----
        header = QFrame()
        header.setObjectName("tile")
        hl = QVBoxLayout(header)
        title = QLabel(f"{name}" + ("  ⭐ YOUR TEAM" if is_user else ""))
        title.setObjectName("section-subheader")
        hl.addWidget(title)
        record = QLabel(f"{w}-{l}-{otl}  ·  {pts} PTS  ·  {gp} GP")
        style_text(record, "text", 22, 800)
        hl.addWidget(record)
        meta = []
        division = safe_call(lambda: getattr(t, "division", ""), "", context="team/division")
        conference = safe_call(lambda: getattr(t, "conference", ""), "", context="team/conference")
        div_rank = self._division_rank(t, name)
        from managed_leagues import has_cap, is_managed
        code = getattr(t, "league_name", "") or ""
        if is_managed(code):                # one table, no conferences
            meta.append(code + (f" — #{div_rank}" if div_rank else ""))
            division = conference = ""
        if division:
            meta.append(f"Division: {division}"
                        + (f" ({div_rank} of {div_rank[1]})"
                           if isinstance(div_rank, tuple) else
                           (f" — #{div_rank}" if div_rank else "")))
        if conference:
            meta.append(f"Conference: {conference}")
        streak = self._streak(t, league, name)
        if streak:
            meta.append(f"Streak: {streak}")
        cap = self._cap_space(t)
        if cap is not None and has_cap(t):
            meta.append(f"Cap space: {cap}")
        if meta:
            ml = QLabel("   ·   ".join(meta))
            style_text(ml, "muted", 13)
            ml.setWordWrap(True)
            hl.addWidget(ml)
        self._host_layout.addWidget(header)

        # ---- leaders (preseason: last-season / ones-to-watch) ----
        leaders_title, leaders = leaders_panel(t)
        if leaders:
            card = QFrame()
            card.setObjectName("tile")
            cl = QVBoxLayout(card)
            h = QLabel(leaders_title)
            h.setObjectName("section-subheader")
            cl.addWidget(h)
            table = make_table(
                ["Player", "Pos", "GP", "G", "A", "Detail"],
                [248, 56, 52, 48, 48, 160], sortable=False)
            table.setMinimumHeight(32 * (len(leaders) + 1) + 8)
            table.setRowCount(len(leaders))
            for i, r in enumerate(leaders):
                for col, txt in enumerate(
                        [r["name"], r["pos"], r["gp"], r["g"], r["a"],
                         r["detail"]]):
                    item = QTableWidgetItem(str(txt))
                    if col == 5:
                        from PySide6.QtGui import QFont
                        _f = item.font()
                        _f.setBold(True)
                        item.setFont(_f)
                    table.setItem(i, col, item)
                decorate_player_row(table, i, r.get("player"), 0, 1)
            # Fill the card width (tour-2: squeezed into left ~40%).
            fit_table_weights(table, [3.6, 0.55, 0.5, 0.5, 0.5, 2.2])
            cl.addWidget(table)
            self._host_layout.addWidget(card)

        # ---- recent form ----
        form = self._recent_form(t, league, name)
        if form:
            card = QFrame()
            card.setObjectName("tile")
            cl = QVBoxLayout(card)
            h = QLabel("Recent Form")
            h.setObjectName("section-subheader")
            cl.addWidget(h)
            for res, score, opp, vs in form:
                from native_ui.palette import semantic as _sem
                color = {"W": _sem("good"), "OTL": TOKENS["gold"],
                         "L": _sem("bad")}.get(res, TOKENS["muted"])
                row = QHBoxLayout()
                tag = QLabel(res)
                style_text(tag, color, 13, 800)
                row.addWidget(tag)
                detail = QLabel(f"{score}  {vs} {opp}")
                style_text(detail, "text_soft", 13)
                row.addWidget(detail, 1)
                cl.addLayout(row)
            self._host_layout.addWidget(card)

        # ---- roster ----
        roster = safe_call(lambda: list(getattr(t, "roster", []) or []), [], context="team/roster") or []
        if roster:
            card = QFrame()
            card.setObjectName("tile")
            cl = QVBoxLayout(card)
            h = QLabel(f"Roster ({len(roster)} players)")
            h.setObjectName("section-subheader")
            cl.addWidget(h)
            pt = PlayerTable()
            pt.set_main_window(self.main_window)
            pt.set_players(roster)
            pt.player_clicked.connect(self._on_player_clicked)
            # 360 fixed clipped the bottom row mid-cell; size to
            # whole rows and let the page scroll instead.
            pt.setMinimumHeight(min(32 * (len(roster) + 1) + 8, 640))
            # Fill width with full names (tour-2: roster squeezed
            # into left ~40%, names/POT/MORALE truncated). Weights
            # match PlayerTable.COLUMNS order.
            # 10 weights for PlayerTable's 10 columns: 9 weights made
            # fit_table_weights bail, leaving the right ~35% void.
            fit_table_weights(pt, [3.2, 0.7, 2.0, 0.6, 0.8, 1.1,
                                   0.9, 1.1, 1.1, 1.0])
            cl.addWidget(pt)
            self._host_layout.addWidget(card)

    def _on_player_clicked(self, player):
        try:
            self.main_window.open_player(player)
        except Exception:
            pass

    # ------------------------------------------------------------------
    def _division_rank(self, t, name):
        league = _league(self.game)
        division = safe_call(lambda: getattr(t, "division", ""), "", context="team/rank_division")
        standings = safe_call(lambda: getattr(league, "standings", None)
                              or [], [],
                              context="team/rank_standings") or []
        if not standings or not division:
            return None
        if isinstance(standings, dict):
            rows = []
            for club in getattr(league, "teams", None) or []:
                rec = standings.get(getattr(club, "team_name", ""))
                if rec and getattr(club, "division", "") == division \
                        and (getattr(club, "league_level", 1) or 1) == 1:
                    rows.append((rec.get("Points", 0), rec.get("RW", 0),
                                 club.team_name))
            rows.sort(key=lambda r: (-r[0], -r[1], r[2]))
            return next((i for i, r in enumerate(rows, 1)
                         if r[2] == name), None)
        div_teams = []
        for s in standings:
            try:
                st = s.get("team") if isinstance(s, dict) else s
                if safe_call(lambda: getattr(st, "division", ""), "", context="team/rank_entry_division") \
                        == division:
                    sw = safe_call(lambda: int(getattr(st, "wins", 0) or 0), 0, context="team/rank_entry_wins")
                    so = safe_call(lambda: int(
                        getattr(st, "ot_losses", 0)
                        or getattr(st, "otl", 0)
                        or getattr(st, "overtime_losses", 0) or 0), 0,
                                   context="team/rank_entry_otl")
                    div_teams.append(
                        (safe_call(lambda: getattr(st, "team_name", ""), "", context="team/rank_entry_name"),
                         sw * 2 + so))
            except Exception:
                continue
        div_teams.sort(key=lambda x: -x[1])
        for i, (tn, _pts) in enumerate(div_teams):
            if tn == name:
                return i + 1
        return None

    def _streak(self, t, league, name):
        return streak_str(results_for_team(self.game, name))

    def _team_leaders(self, t):
        return leaders_for_team(t)

    def _recent_form(self, t, league, name):
        form = results_for_team(self.game, name, regular_only=False)[-5:]
        return [(res, f"{mine}-{theirs}", opp, vs)
                for res, mine, theirs, opp, vs in reversed(form)]

    def _cap_space(self, t):
        try:
            from salary_cap_system import cap_breakdown
            bd = cap_breakdown(t)
            space = bd.get("space", 0)
            return _fmt_money(space)
        except Exception:
            pass
        cs = safe_call(lambda: getattr(t, "cap_space", None), context="team/cap_space")
        return _fmt_money(cs) if cs is not None else None
