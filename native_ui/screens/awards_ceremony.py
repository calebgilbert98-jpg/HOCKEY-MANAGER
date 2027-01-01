"""Awards Ceremony screen — standalone NHL Awards night stage.

Port of main branch ``awards_ceremony.open_awards_ceremony`` /
``AwardsCeremonyWindow`` (Tk) into a native Qt screen.

Full end-of-season awards night: each trophy is presented in ceremony
order with its three finalists, a dramatic winner reveal, and the voting
story (or statistical coronation) behind it. Winners match the official
season awards -- the ceremony is the presentation, not a second election.

Unlike the Ceremony tab inside Season Summary, this is a dedicated
full-screen stage experience: kicker, progress dots, trophy header,
finalist cards, reveal pacing, per-award stepping, and a "That's a wrap"
finale with the full winners table.
"""
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QScrollArea, QFrame,
    QPushButton, QTableWidget, QTableWidgetItem, QAbstractItemView,
    QHeaderView,
)
import importlib  # R18: deferred Tk-module imports use importlib.import_module
                  # (invisible to PyInstaller's static analysis).
from PySide6.QtCore import Qt

from .base import BaseScreen, clear_layout, team_accent
from .spice import (apply_table_spice, heatmap_panel, initials_disc,
                    kpi_card_grid, severity_pill, team_disc)
from native_ui.safe import safe_call
from native_ui.theme import TOKENS, style_text


def _gm(game):
    return safe_call(lambda: getattr(game, "game_manager", None), context="awards_ceremony/_gm") or game


def _league(game):
    return safe_call(lambda: _gm(game).league, context="awards_ceremony/_league")


def _season_label(league):
    y = safe_call(lambda: int(getattr(league, "season_year", 0) or 0), 0, context="awards_ceremony/_season_label")
    return f"{y}-{y + 1}" if y else ""


def _players(league):
    out = []
    for t in (safe_call(lambda: list(league.teams), [], context="awards_ceremony/_players") or []):
        out.extend(safe_call(lambda: list(t.roster), [], context="awards_ceremony/_players") or [])
    return out


def _roster_map(league):
    try:
        import awards_race as ar
        return ar.roster_team_map(
            safe_call(lambda: list(league.teams), [], context="awards_ceremony/_roster_map") or [])
    except Exception:
        return {}


def _calc_season_awards_impl(game, league):
    """Mirror of main.py _calculate_season_awards: awards_race rankings
    decide the trophies (no display-vs-reality split)."""
    import awards_race as ar
    players = _players(league)
    # The engine's own award book, which is what goes in the trophy cases.
    official = getattr(_gm(game), "_calculate_season_awards", None)
    if callable(official):
        return official(players)
    teams = safe_call(lambda: list(league.teams), [], context="awards_ceremony/_calc_season_awards_impl") or []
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
        return {"name": name, "team": team, "stats": "", "id": str(pid)}

    def _top(fn):
        try:
            r = fn()
            return _info(r[0]) if r else None
        except Exception:
            return None

    awards = {}
    awards["Hart Trophy (MVP)"] = _top(
        lambda: ar.hart_race(players, team_pct, roster_map=roster_map))
    awards["Ted Lindsay Award (Most Outstanding Player)"] = _top(
        lambda: ar.lindsay_race(players, team_pct, roster_map=roster_map))
    awards["Art Ross Trophy (Scoring Leader)"] = _top(
        lambda: ar.art_ross_race(players))
    awards['Maurice "Rocket" Richard Trophy'] = _top(
        lambda: ar.rocket_race(players))
    awards["Norris Trophy (Best Defenseman)"] = _top(
        lambda: ar.norris_race(players))
    awards["Selke Trophy (Defensive Forward)"] = _top(
        lambda: ar.selke_race(players))
    awards["Lady Byng Trophy (Sportsmanship)"] = _top(
        lambda: ar.byng_race(players))
    awards["Calder Trophy (Rookie of the Year)"] = _top(
        lambda: ar.calder_race(players, season_year=int(
            getattr(league, "season_year", 0) or 0)))
    goalies = [p for p in players if "GOALIE" in str(
        getattr(getattr(p, "primary_position", None), "name", ""))]
    awards["Vezina Trophy (Best Goalie)"] = _top(
        lambda: ar.vezina_race(goalies))
    awards["Jennings Trophy (Fewest GA)"] = _top(
        lambda: ar.jennings_race(teams))
    awards["Jack Adams (Best Coach)"] = _top(
        lambda: ar.adams_race(teams))
    return awards


def _ceremony_script(game, league):
    """Engine's full ceremony script via awards_ceremony.build_ceremony_data
    over a thin proxy (same pattern as the Season Summary Ceremony tab)."""
    try:
        ac = importlib.import_module("awards_ceremony")
    except Exception:
        return []
    gm = _gm(game)

    class _Proxy:
        pass

    p = _Proxy()
    p.league = league
    p.current_date = safe_call(lambda: getattr(gm, "current_date", None), context="awards_ceremony/_ceremony_script")
    p._playoff_bracket = safe_call(
        lambda: getattr(league, "playoff_bracket", None), context="awards_ceremony/_ceremony_script")

    def _calc(players):
        return _calc_season_awards_impl(game, league)

    p._calculate_season_awards = _calc
    try:
        script = ac.build_ceremony_data(p)
    except Exception:
        return []
    out = []
    for e in script or []:
        try:
            w = e.get("winner")
            if isinstance(w, str):
                winner = {"name": w, "team": e.get("winner_team", ""),
                          "stats": e.get("winner_stats", "")}
            elif w is not None:
                winner = {
                    "name": getattr(w, "full_name", getattr(w, "name", "?")),
                    "id": str(getattr(w, "id", "")),
                    "team": e.get("winner_team", ""),
                    "stats": e.get("winner_stats", ""),
                }
            else:
                continue
            finalists = []
            for f in e.get("finalists", []) or []:
                fp = f.get("player")
                finalists.append({
                    "name": f.get("name", "?"),
                    "id": str(getattr(fp, "id", "")) if fp is not None else "",
                    "team": f.get("team", ""),
                    "stats": f.get("stats", ""),
                })
            out.append({
                "trophy": e.get("trophy", ""),
                "flavor": e.get("flavor", ""),
                "winner": winner,
                "finalists": finalists,
                "electorate": e.get("electorate") or "",
                "vote_story": e.get("vote_story") or "",
            })
        except Exception:
            continue
    return out


def _electorate_story(entry) -> str:
    """Who decided this award / the story behind the vote."""
    if entry.get("vote_story"):
        return entry["vote_story"]
    electorate = entry.get("electorate")
    trophy = entry.get("trophy", "")
    if not electorate:
        if "Rocket" in trophy or "Richard" in trophy:
            return (f"No vote — the goals speak for themselves: "
                    f"{entry.get('winner', {}).get('stats', '')}.")
        if "Art Ross" in trophy:
            return ("No vote — the scoring title is decided on the ice: "
                    f"{entry.get('winner', {}).get('stats', '')}.")
        if "Jennings" in trophy:
            return "No vote — fewest goals against wins it outright."
        return ""
    if "Conn Smythe" in trophy:
        return ("Decided by the PHWA at the Final — "
                "the playoff story in one name.")
    if "Ted Lindsay" in trophy:
        return ("Voted on by his fellow players — "
                "the one the dressing room respects most.")
    return f"Voted on by the {electorate}."


class AwardsCeremonyScreen(BaseScreen):
    """The NHL Awards night stage: finalists, dramatic reveals, full results."""

    title = "Awards Ceremony"

    def _build_body(self):
        # Stage container
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setAlignment(Qt.AlignTop)
        layout.setSpacing(12)
        scroll.setWidget(inner)

        self._kicker = QLabel("")
        style_text(self._kicker, "muted", 12, None, extra="letter-spacing: 2px;")
        self._kicker.setAlignment(Qt.AlignCenter)
        layout.addWidget(self._kicker)

        self._progress = QLabel("")
        style_text(self._progress, "muted", 13)
        self._progress.setAlignment(Qt.AlignCenter)
        layout.addWidget(self._progress)

        self._dots = QLabel("")
        self._dots.setAlignment(Qt.AlignCenter)
        style_text(self._dots, None, 14)
        layout.addWidget(self._dots)

        self._trophy = QLabel("")
        self._trophy.setAlignment(Qt.AlignCenter)
        style_text(self._trophy, "gold", 24, 800)
        self._trophy.setWordWrap(True)
        layout.addWidget(self._trophy)

        self._flavor = QLabel("")
        self._flavor.setAlignment(Qt.AlignCenter)
        self._flavor.setWordWrap(True)
        style_text(self._flavor, "text_soft", 14, None, italic=True)
        layout.addWidget(self._flavor)

        self._body = QFrame()
        self._body_layout = QVBoxLayout(self._body)
        self._body_layout.setAlignment(Qt.AlignTop)
        layout.addWidget(self._body)

        ctl = QHBoxLayout()
        self._reveal_btn = QPushButton("Reveal Winner")
        self._reveal_btn.setObjectName("primary-btn")
        self._reveal_btn.clicked.connect(self._reveal)
        self._next_btn = QPushButton("Next Award")
        self._next_btn.clicked.connect(self._next)
        self._all_btn = QPushButton("Reveal All")
        self._all_btn.clicked.connect(self._reveal_all)
        ctl.addStretch()
        ctl.addWidget(self._reveal_btn)
        ctl.addWidget(self._next_btn)
        ctl.addWidget(self._all_btn)
        ctl.addStretch()
        layout.addLayout(ctl)

        self._layout.addWidget(scroll)

        # Staged-reveal state
        self._script = []
        self._idx = 0
        self._revealed = False
        self._season = ""
        self._script_key = None
        # Beta9 perf: no refresh here -- show_screen refreshes on
        # construct (ceremony script compute ran twice first visit).

    # -- data ---------------------------------------------------------
    def refresh(self):
        league = _league(self.game)
        if league is None:
            self._render_empty("No league data.")
            return
        self._season = _season_label(league)
        # No staged finalists before the season ends: an empty
        # "finalists are…" stage is a void, and inventing finalists
        # mid-season would be fake. Show the honest watch instead.
        teams_gp = sum(int(getattr(t, "wins", 0) or 0)
                       + int(getattr(t, "losses", 0) or 0)
                       + int(getattr(t, "ot_losses", 0) or 0)
                       for t in (getattr(league, "teams", None) or []))
        sched = [g for g in (getattr(league, "schedule", None) or [])
                 if isinstance(g, dict) and not g.get("preseason")
                 and not g.get("playoff")
                 and g.get("league", "NHL") == "NHL"]
        season_over = bool(sched) and all(
            g.get("home_score") is not None for g in sched)
        if not season_over:
            self._script = []
            self._render_watch(teams_gp)
            return
        # Beta9 perf: ceremony script recomputed every refresh
        # (~2s: every award race over every roster player). Cache
        # keyed on everything the races read that sim/trades change:
        # date, season, league GP/points totals, roster membership.
        # Player stats only move when games sim (GP/points move) --
        # same key, same script, exact render.
        gm = _gm(self.game)
        teams = safe_call(lambda: list(league.teams), [],
                          context="awards_ceremony/cache_key") or []
        key = (
            id(league),
            safe_call(lambda: int(getattr(league, "season_year", 0) or 0), 0,
                      context="awards_ceremony/cache_key"),
            str(safe_call(lambda: getattr(gm, "current_date", None),
                          context="awards_ceremony/cache_key")),
            sum(int(getattr(t, "games_played", 0) or 0) for t in teams),
            sum(int(getattr(t, "points", 0) or 0) for t in teams),
            hash(tuple(
                (getattr(t, "team_name", ""),
                 tuple(getattr(p, "id", None)
                       for p in (getattr(t, "roster", None) or [])))
                for t in teams)),
        )
        if key != getattr(self, "_script_key", None):
            self._script = _ceremony_script(self.game, league) or []
            self._script_key = key
        self._idx = 0
        self._revealed = False
        if not self._script:
            self._render_empty(
                "No awards to present yet — the ceremony follows the season.")
            return
        self._render_step()

    def _render_watch(self, teams_gp):
        """Pre-ceremony: trophies + your LS candidates + live race
        note. Real data, labelled, no fake finalists."""
        self._kicker.setText(
            f"NHL AWARDS {self._season}" if self._season
            else "NHL AWARDS")
        self._progress.setText(
            "Ceremony at season's end" if teams_gp else
            "Ceremony at season's end — no games played yet")
        self._dots.setText("")
        self._trophy.setText("The trophies on the table")
        self._flavor.setText(
            "Finalists are voted after the season. Until then, "
            "these are your club's candidates on last season's "
            "evidence (LS).")
        self._clear_body()
        from .base import empty_state_panels, last_season_line, user_team
        team = user_team(self.game)
        roster = list(getattr(team, "roster", None) or []) if team else []
        ls_rows = []
        for p in roster:
            ls = last_season_line(p)
            pos = str(getattr(getattr(p, "primary_position", None),
                              "value", "") or "")
            if ls and pos != "G":
                ls_rows.append((ls["pts"], p, ls, pos))
        ls_rows.sort(key=lambda x: -x[0])
        prod = [(f"{getattr(p, 'full_name', '?')} ({pos})",
                 f"LS {ls['g']}G {ls['a']}A · {pts} PTS")
                for pts, p, ls, pos in ls_rows[:6]] or \
            [("No prior season on file", "candidates emerge in-season")]
        trophies = [("Hart", "league MVP"), ("Art Ross", "most points"),
                    ("Rocket Richard", "most goals"),
                    ("Norris", "best defenceman"),
                    ("Vezina", "best goaltender"),
                    ("Calder", "best rookie"),
                    ("Jack Adams", "coach of the year")]
        self._body_layout.addWidget(kpi_card_grid(
            [(name, "🏆", desc, "gold") for name, desc in trophies],
            accent=team_accent(self.game), columns=4))
        if ls_rows:
            _max_pts = max(pts for pts, _p, _ls, _pos in ls_rows) or 1
            self._body_layout.addWidget(heatmap_panel(
                "Your candidates (last season)",
                [{"label": getattr(p, "full_name", "?"), "player": p,
                  "pos": pos if pos in ("C", "LW", "RW", "LD", "RD", "G")
                  else "",
                  "sub": f"LS {ls['g']}G {ls['a']}A",
                  "value": pts, "max": _max_pts,
                  "right": f"{pts} PTS",
                  "pill": "CANDIDATE" if i == 0 else "LS",
                  "pill_kind": "gold" if i == 0 else "info"}
                 for i, (pts, p, ls, pos) in enumerate(ls_rows[:6])],
                team_accent(self.game),
                team_name=getattr(team, "team_name", "") or ""))
        else:
            self._body_layout.addWidget(empty_state_panels(
                self.game, "", panels=[("Your candidates (LS)", prod)]))
        self._reveal_btn.setVisible(False)
        self._next_btn.setVisible(False)
        self._all_btn.setVisible(False)

    # -- rendering ----------------------------------------------------
    def _clear_body(self):
        clear_layout(self._body_layout)

    def _render_empty(self, text):
        self._kicker.setText("")
        self._progress.setText("")
        self._dots.setText("")
        self._trophy.setText("")
        self._flavor.setText("")
        self._clear_body()
        lbl = QLabel(text)
        style_text(lbl, "faint", 16)
        lbl.setAlignment(Qt.AlignCenter)
        self._body_layout.addWidget(lbl)
        from .base import empty_state_panels
        self._body_layout.addWidget(empty_state_panels(
            self.game, "The club chasing those trophies:"))
        self._reveal_btn.setVisible(False)
        self._next_btn.setVisible(False)
        self._all_btn.setVisible(False)

    def _render_step(self):
        script = self._script
        idx = self._idx
        if idx >= len(script):
            self._render_finale()
            return
        e = script[idx]
        self._kicker.setText(
            f"NHL AWARDS {self._season}" if self._season else "NHL AWARDS")
        self._progress.setText(f"Award {idx + 1} of {len(script)}")
        dots = []
        for i in range(len(script)):
            if i < idx:
                dots.append(f'<span style="color:{TOKENS["good"]}">●</span>')
            elif i == idx:
                dots.append(f'<span style="color:{TOKENS["gold"]}">●</span>')
            else:
                dots.append(f'<span style="color:{TOKENS["border_strong"]}">●</span>')
        self._dots.setText(" ".join(dots))
        self._trophy.setText(str(e.get("trophy", "")))
        self._flavor.setText(str(e.get("flavor", "")))

        self._clear_body()

        # Finalists (winner stays hidden until revealed)
        ftitle = QLabel("The finalists are…")
        style_text(ftitle, "text", 15, 700)
        ftitle.setAlignment(Qt.AlignCenter)
        self._body_layout.addWidget(ftitle)

        row = QHBoxLayout()
        row.setAlignment(Qt.AlignCenter)
        finals = e.get("finalists", []) or []
        if not finals:
            none_lbl = QLabel("Finalists to be announced.")
            style_text(none_lbl, "muted", 13)
            none_lbl.setAlignment(Qt.AlignCenter)
            self._body_layout.addWidget(none_lbl)
        for f in finals[:3]:
            card = QFrame()
            card.setObjectName("tile")
            try:
                from native_ui.team_colors import colors as _tc
                _accent = _tc(f.get("team", ""))["primary"]
            except Exception:
                _accent = TOKENS["gold"]
            card.setStyleSheet(
                f"QFrame#tile {{ border-top: 4px solid {_accent}; }}")
            cl = QVBoxLayout(card)
            cl.setAlignment(Qt.AlignCenter)
            _disc_row = QHBoxLayout()
            _disc_row.setAlignment(Qt.AlignCenter)
            _disc_row.addWidget(initials_disc(
                f.get("name", "?"), f.get("team", ""), 44))
            _td = team_disc(f.get("team", ""), 32)
            if _td is not None:
                _disc_row.addWidget(_td)
            cl.addLayout(_disc_row)
            _chip_row = QHBoxLayout()
            _chip_row.setAlignment(Qt.AlignCenter)
            _chip_row.addWidget(severity_pill("FINALIST", "gold"))
            cl.addLayout(_chip_row)
            nl = QLabel(str(f.get("name", "?")))
            style_text(nl, "text", 14, 700)
            nl.setAlignment(Qt.AlignCenter)
            nl.setWordWrap(True)
            cl.addWidget(nl)
            sub = QLabel(f"{f.get('team', '')} · {f.get('stats', '')}")
            style_text(sub, "muted", 13)
            sub.setAlignment(Qt.AlignCenter)
            sub.setWordWrap(True)
            cl.addWidget(sub)
            row.addWidget(card)
        row_wrap = QFrame()
        row_wrap.setLayout(row)
        self._body_layout.addWidget(row_wrap)

        if self._revealed:
            wtitle = QLabel("AND THE WINNER IS…")
            style_text(wtitle, "gold", 15, 800)
            wtitle.setAlignment(Qt.AlignCenter)
            self._body_layout.addWidget(wtitle)
            w = e.get("winner", {})
            wcard = QFrame()
            wcard.setObjectName("tile")
            wcl = QVBoxLayout(wcard)
            glyph = QLabel("🏆")
            style_text(glyph, None, 44)
            glyph.setAlignment(Qt.AlignCenter)
            wcl.addWidget(glyph)
            _wdisc = QHBoxLayout()
            _wdisc.setAlignment(Qt.AlignCenter)
            _wdisc.addWidget(initials_disc(
                w.get("name", "?"), w.get("team", ""), 52))
            _wtd = team_disc(w.get("team", ""), 36)
            if _wtd is not None:
                _wdisc.addWidget(_wtd)
            wcl.addLayout(_wdisc)
            _wchip = QHBoxLayout()
            _wchip.setAlignment(Qt.AlignCenter)
            _wchip.addWidget(severity_pill("WINNER", "gold"))
            wcl.addLayout(_wchip)
            wname = QLabel(str(w.get("name", "")))
            style_text(wname, "gold", 22, 800)
            wname.setAlignment(Qt.AlignCenter)
            wname.setWordWrap(True)
            wcl.addWidget(wname)
            wsub = QLabel(f"{w.get('team', '')} · {w.get('stats', '')}")
            style_text(wsub, "text_soft", 14)
            wsub.setAlignment(Qt.AlignCenter)
            wsub.setWordWrap(True)
            wcl.addWidget(wsub)
            story = _electorate_story(e)
            if story:
                vs = QLabel(story)
                vs.setWordWrap(True)
                vs.setAlignment(Qt.AlignCenter)
                style_text(vs, "muted", 13, None, italic=True)
                wcl.addWidget(vs)
            self._body_layout.addWidget(wcard)

        self._reveal_btn.setVisible(not self._revealed)
        self._next_btn.setVisible(True)
        self._all_btn.setVisible(True)
        self._next_btn.setText(
            "Finish" if idx + 1 >= len(script) else "Next Award →")

    def _render_finale(self):
        self._kicker.setText("")
        self._progress.setText("Ceremony complete")
        self._dots.setText("")
        self._trophy.setText("🏆 That's a wrap")
        self._flavor.setText(
            "All awards presented. See you next season.")
        self._clear_body()

        table = QTableWidget()
        table.setColumnCount(3)
        table.setHorizontalHeaderLabels(["Award", "Winner", "Team"])
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        apply_table_spice(table)
        table.setRowCount(len(self._script))
        for i, s in enumerate(self._script):
            w = s.get("winner", {})
            for col, txt in enumerate(
                    [str(s.get("trophy", "")), str(w.get("name", "")),
                     str(w.get("team", ""))]):
                _item = QTableWidgetItem(txt)
                if col == 2:
                    try:
                        from .spice import team_disc_icon as _ti
                        _ic = _ti(txt, 24)
                        if _ic is not None:
                            _item.setIcon(_ic)
                    except Exception:
                        pass
                table.setItem(i, col, _item)
        self._body_layout.addWidget(table)
        self._reveal_btn.setVisible(False)
        self._next_btn.setVisible(False)
        self._all_btn.setVisible(False)

    # -- controls -----------------------------------------------------
    def _reveal(self):
        self._revealed = True
        try:
            from native_ui.sound_hooks import play
            play("crowd")
        except Exception:
            pass
        self._render_step()

    def _next(self):
        self._idx += 1
        self._revealed = False
        self._render_step()

    def _reveal_all(self):
        if not self._script:
            return
        self._idx = len(self._script)
        self._render_finale()
