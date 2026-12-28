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

from .base import BaseScreen, clear_layout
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
        otl = safe_call(lambda: int(getattr(t, "otl", 0)
                                or getattr(t, "overtime_losses", 0) or 0), 0,
                        context="team/header_otl")
        pts = w * 2 + otl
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
        if cap is not None:
            meta.append(f"Cap space: {cap}")
        if meta:
            ml = QLabel("   ·   ".join(meta))
            style_text(ml, "muted", 13)
            ml.setWordWrap(True)
            hl.addWidget(ml)
        self._host_layout.addWidget(header)

        # ---- leaders ----
        leaders = self._team_leaders(t)
        if leaders:
            card = QFrame()
            card.setObjectName("tile")
            cl = QVBoxLayout(card)
            h = QLabel("Team Leaders")
            h.setObjectName("section-subheader")
            cl.addWidget(h)
            table = QTableWidget()
            table.setColumnCount(6)
            table.setHorizontalHeaderLabels(
                ["Player", "Pos", "GP", "G", "A", "PTS"])
            table.setEditTriggers(QTableWidget.NoEditTriggers)
            table.setSelectionBehavior(QAbstractItemView.SelectRows)
            table.verticalHeader().setVisible(False)
            table.setAlternatingRowColors(True)
            hdr = table.horizontalHeader()
            hdr.setSectionResizeMode(0, QHeaderView.Stretch)
            table.setRowCount(len(leaders))
            for i, (nm, pos, gp_, g_, a_) in enumerate(leaders):
                pts = int(g_ or 0) + int(a_ or 0)
                for col, txt in enumerate(
                        [nm, pos, gp_, g_, a_, str(pts)]):
                    item = QTableWidgetItem(str(txt))
                    if col == 5:
                        from PySide6.QtGui import QFont
                        _f = item.font()
                        _f.setBold(True)
                        item.setFont(_f)
                    table.setItem(i, col, item)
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
            pt.setMaximumHeight(360)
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
        standings = safe_call(lambda: list(getattr(league, "standings", [])
                                       or []), [],
                              context="team/rank_standings") or []
        if not standings or not division:
            return None
        div_teams = []
        for s in standings:
            try:
                st = s.get("team") if isinstance(s, dict) else s
                if safe_call(lambda: getattr(st, "division", ""), "", context="team/rank_entry_division") \
                        == division:
                    sw = safe_call(lambda: int(getattr(st, "wins", 0) or 0), 0, context="team/rank_entry_wins")
                    so = safe_call(lambda: int(
                        getattr(st, "otl", 0)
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
