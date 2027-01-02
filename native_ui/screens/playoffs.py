"""Playoffs screen: Stanley Cup playoff bracket.

Ported from web_ui/screens/playoffs.py + web_ui/static/js/playoffs.js.
Bracket renders champion / live / not-started modes; each series card
opens a series detail dialog (status, tale of the tape, games,
storylines, players to watch, road ahead). Before Round 1 the bracket
is a standings projection.
"""
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QWidget, QFrame, QTableWidget, QTableWidgetItem, QHeaderView,
)
import importlib  # R18: deferred Tk-module imports use importlib.import_module
                  # (invisible to PyInstaller's static analysis).
from PySide6.QtCore import Qt
from native_ui.wording import sentence

from .base import (BaseScreen, bar_panel, clear_layout, left_click, team_icon,
                   people_panel, player_pos, shown_ovr, soul_hero,
                   team_accent, user_team, _ovr)
from native_ui.safe import safe_call
import league_playoffs
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_text


# ----------------------------------------------------------------------
# Game-data helpers (ported from web_ui/screens/playoffs.py, Flask removed)
# ----------------------------------------------------------------------

ROUND_LABELS = {
    "wild_card": "Round 1",
    "division_semifinals": "Round 2",
    "division_finals": "Conference Finals",
    "conference_finals": "Conference Finals",
    "stanley_cup_final": "Stanley Cup Final",
}

ROUND_ORDER = ["wild_card", "division_semifinals", "division_finals",
               "conference_finals", "stanley_cup_final"]


def _resolve_gm(game):
    return getattr(game, "game_manager", None) or game


def _abbr(team):
    try:
        from native_ui.utils import to_web_team
        t = to_web_team(team)
        return safe_call(lambda: t.get("abbr") or t.get("name"), "?", context="playoffs/_abbr") or "?"
    except Exception:
        pass
    try:
        name = getattr(team, "team_name", str(team))
        return "".join(w[0] for w in str(name).split()[:2]).upper() or "?"
    except Exception:
        return "?"


def _series_to_web(s):
    """PlayoffSeries -> plain dict."""
    t1 = safe_call(lambda: s.team1, context="playoffs/_series_to_web")
    t2 = safe_call(lambda: s.team2, context="playoffs/_series_to_web")
    t1_wins = safe_call(lambda: int(s.team1_wins or 0), 0, context="playoffs/_series_to_web")
    t2_wins = safe_call(lambda: int(s.team2_wins or 0), 0, context="playoffs/_series_to_web")
    complete = safe_call(lambda: bool(s.is_complete), False, context="playoffs/_series_to_web")
    winner = safe_call(lambda: s.winner, context="playoffs/_series_to_web")
    winner_name = _abbr(winner) if winner else None
    return {
        "id": safe_call(lambda: str(getattr(s, "series_id", "") or ""), "", context="playoffs/_series_to_web"),
        "round": safe_call(lambda: getattr(s, "round_name", "") or "", context="playoffs/_series_to_web"),
        "team1": _abbr(t1),
        "team1_name": safe_call(lambda: getattr(t1, "team_name", "") or "", context="playoffs/_series_to_web"),
        "team2": _abbr(t2),
        "team2_name": safe_call(lambda: getattr(t2, "team_name", "") or "", context="playoffs/_series_to_web"),
        "team1_wins": t1_wins,
        "team2_wins": t2_wins,
        "score": f"{t1_wins}-{t2_wins}",
        "complete": complete,
        "to_win": safe_call(lambda: int(s.series_format) // 2 + 1, 4, context="playoffs/_series_to_web"),
        "winner": winner_name,
        "leader": winner_name or (_abbr(t1) if t1_wins > t2_wins
                                 else _abbr(t2) if t2_wins > t1_wins else None),
    }


def _bracket(game):
    gm = _resolve_gm(game)
    league = safe_call(lambda: getattr(gm, "league", None), context="playoffs/_bracket")
    if league is None:
        league = safe_call(lambda: getattr(game, "league", None), context="playoffs/_bracket")
    if _own_league(game):
        return safe_call(lambda: _current(gm, league), context="playoffs/_bracket")
    return safe_call(lambda: getattr(league, "playoff_bracket", None), context="playoffs/_bracket")


def _own_league(game):
    """The code of the user's league when it is not the NHL, else ''."""
    return safe_call(lambda: league_playoffs.own_code(_resolve_gm(game)), "",
                     context="playoffs/_own_league")


def _current(gm, league):
    bracket = league_playoffs.own_bracket(gm)
    return bracket if bracket is not None \
        and bracket.season_year == league.season_year else None


def _label(bracket, key):
    """What the bracket's own league calls this round."""
    names = getattr(bracket, "round_labels", ROUND_LABELS)
    return names.get(key, key.replace("_", " ").title())


def _trophy(game):
    code = _own_league(game)
    return (league_playoffs.ml.plg.LEAGUES[code]["trophy"] if code
            else "Stanley Cup")


def _bracket_payload(game):
    """Whole bracket -> plain dict. Never raises."""
    bracket = _bracket(game)
    if bracket is None:
        return {"started": False, "champion": None, "current_round": None,
                "rounds": [], "is_projection": True}
    series_map = safe_call(lambda: dict(getattr(bracket, "playoff_series", None)
                                    or {}), {}, context="playoffs/_bracket_payload")
    rounds = []
    for key in ROUND_ORDER:
        series_list = safe_call(lambda: list(series_map.get(key, []) or []), [], context="playoffs/_bracket_payload")
        rounds.append({
            "key": key,
            "label": _label(bracket, key),
            "series": [_series_to_web(s) for s in series_list],
        })
    started = any(r["series"] for r in rounds)
    current_key = safe_call(lambda: getattr(bracket, "current_round", ""), "", context="playoffs/_bracket_payload")
    champion = safe_call(lambda: getattr(bracket, "stanley_cup_champion", None), context="playoffs/_bracket_payload")
    return {
        "started": started,
        "champion": _abbr(champion) if champion else None,
        "champion_name": safe_call(lambda: getattr(champion, "team_name", ""), "", context="playoffs/_bracket_payload")
        if champion else "",
        "current_round": _label(bracket, current_key)
        if current_key else None,
        "rounds": rounds,
        "is_projection": not started,
    }


def _projected_bracket(ps, league, code=""):
    """Round 1 as the standings have it today, or None. The clubs keep
    the seed they had: the builder writes one on each of them."""
    teams = list(getattr(league, "teams", None) or [])
    seeds = [getattr(t, "standings_position", None) for t in teams]
    try:
        proj = (league_playoffs.LeagueBracket(league, code) if code
                else ps.PlayoffBracket(league))
        proj.build_projection()
        proj.is_projection = True
        proj.seeds = {getattr(t, "team_name", ""):
                      getattr(t, "standings_position", "") for t in teams}
        return proj
    except Exception:
        return None
    finally:
        for t, seed in zip(teams, seeds):
            try:
                t.standings_position = seed
            except Exception:
                pass


def _projection_payload(game):
    """Standings-based projection bracket (built on a copy, never the real one)."""
    try:
        ps = importlib.import_module("playoff_system")
    except Exception:
        return {"available": False, "rounds": []}
    gm = _resolve_gm(game)
    league = safe_call(lambda: getattr(gm, "league", None), context="playoffs/_projection_payload")
    if league is None:
        league = safe_call(lambda: getattr(game, "league", None), context="playoffs/_projection_payload")
    if league is None:
        return {"available": False, "rounds": []}
    proj = _projected_bracket(ps, league, _own_league(game))
    if proj is None:
        return {"available": False, "rounds": []}
    sm = safe_call(lambda: dict(getattr(proj, "playoff_series", None) or {}), {}, context="playoffs/_projection_payload")
    rounds = []
    for key in ROUND_ORDER:
        series_list = safe_call(lambda: list(sm.get(key, []) or []), [], context="playoffs/_projection_payload")
        rounds.append({
            "key": key,
            "label": _label(proj, key),
            "series": [_series_to_web(s) for s in series_list],
        })
    return {"available": any(r["series"] for r in rounds), "rounds": rounds}


def _series_index(game):
    """Map series id -> (series, bracket) for detail lookup."""
    idx = {}
    bracket = _bracket(game)
    if bracket is None:
        return idx
    sm = safe_call(lambda: dict(getattr(bracket, "playoff_series", None) or {}),
               {}, context="playoffs/_series_index") or {}
    for series_list in sm.values():
        for s in safe_call(lambda: list(series_list or []), [], context="playoffs/_series_index") or []:
            sid = safe_call(lambda: str(getattr(s, "series_id", "") or ""), context="playoffs/_series_index")
            if sid:
                idx[sid] = (s, bracket)
    return idx


def _series_detail(game, series_id):
    """Series detail dict: status, tape, games, storylines, watch, road ahead."""
    try:
        ps = importlib.import_module("playoff_system")
    except Exception:
        return {"found": False}
    found = _series_index(game).get(series_id)
    projected = False
    if found is None:
        # Maybe it's a projection series id.
        try:
            _gm = _resolve_gm(game)
            _league = safe_call(lambda: getattr(_gm, "league", None), context="playoffs/_series_detail") or safe_call(lambda: getattr(game, "league", None), context="playoffs/_series_detail")
            if _league is None:
                raise ValueError("no league")
            pbr = _projected_bracket(ps, _league, _own_league(game))
            sm = safe_call(lambda: dict(getattr(pbr, "playoff_series", None)
                                    or {}), {}, context="playoffs/_series_detail") or {}
            for series_list in sm.values():
                for s in safe_call(lambda: list(series_list or []), [], context="playoffs/_series_detail") or []:
                    if safe_call(lambda: str(getattr(s, "series_id", "")
                                         or ""), context="playoffs/_series_detail") == series_id:
                        found = (s, pbr)
                        break
                if found:
                    break
        except Exception:
            pass
    if found is None:
        return {"found": False}
    series, bracket = found
    projected = bool(safe_call(lambda: getattr(bracket, "is_projection", False),
                           False, context="playoffs/_series_detail"))
    try:
        t1 = safe_call(lambda: series.team1, context="playoffs/_series_detail")
        t2 = safe_call(lambda: series.team2, context="playoffs/_series_detail")
        status, _dec = ps.series_status_text(series)

        def _team_card(t):
            nm = safe_call(lambda: getattr(t, "team_name", "") or "", "", context="playoffs/_team_card")
            pos = (getattr(bracket, "seeds", None) or {}).get(nm)
            if pos is None:
                pos = safe_call(lambda: getattr(t, "standings_position", ""), "", context="playoffs/_team_card")
            return {
                "name": nm, "abbr": _abbr(t), "seed": pos,
                "record": {
                    "w": safe_call(lambda: int(getattr(t, "wins", 0) or 0), 0, context="playoffs/_team_card"),
                    "l": safe_call(lambda: int(getattr(t, "losses", 0) or 0), 0, context="playoffs/_team_card"),
                    "otl": safe_call(lambda: int(getattr(t, "ot_losses", 0)
                                             or getattr(t, "otl", 0) or 0), 0, context="playoffs/_team_card"),
                },
                "gf": safe_call(lambda: int(getattr(t, "goals_for", 0) or 0), 0, context="playoffs/_team_card"),
                "ga": safe_call(lambda: int(getattr(t, "goals_against", 0) or 0),
                            0, context="playoffs/_team_card"),
            }

        detail = {
            "found": True,
            "id": series_id,
            "projected": projected,
            "round": safe_call(lambda: getattr(series, "round_name", "") or "", context="playoffs/_series_detail"),
            "teams": [_team_card(t1), _team_card(t2)],
            "score": _series_to_web(series),
            "status": status or "Not started",
            "storylines": safe_call(
                lambda: list(ps._series_storylines(series)), [], context="playoffs/_series_detail") or [],
            "players_to_watch": [],
            "games": [],
            "road_ahead": None,
        }
        for g in safe_call(lambda: list(getattr(series, "game_results", None)
                                    or []), [], context="playoffs/_series_detail") or []:
            try:
                detail["games"].append({
                    "game": (g.get("game_number") or g.get("game")
                             or len(detail["games"]) + 1),
                    "team1_won": bool(g.get("team1_won")),
                    "score": str(g.get("score") or (
                        f"{g['t1_score']}-{g['t2_score']}"
                        if "t1_score" in g else "")),
                    "ot": bool(g.get("ot", False)),
                })
            except Exception:
                continue
        if not projected:
            for t in (t1, t2):
                for pts, name, g, a in ps._top_playoff_scorers(t, n=3):
                    detail["players_to_watch"].append({
                        "team": _abbr(t), "name": name,
                        "pts": pts, "g": g, "a": a,
                    })
        try:
            nxt_key, nxt = ps.series_target(bracket, series)
            if nxt_key:
                detail["road_ahead"] = {
                    "round": ROUND_LABELS.get(
                        nxt_key, nxt_key.replace("_", " ").title()),
                    "opponent": (_abbr(nxt.team1) + " vs " +
                                 _abbr(nxt.team2)) if nxt is not None
                                 else "TBD",
                }
        except Exception:
            pass
        return detail
    except Exception:
        return {"found": False}



# Real bracket flow (playoff_system): R1 -> R2 -> division_finals
# (the two conference finals) -> Cup. 'conference_finals' is legacy.
PATH_ORDER = ["wild_card", "division_semifinals", "division_finals",
              "stanley_cup_final"]


def _team_strength(team):
    """Roster strength for projection picks: top-18 skater OVR avg
    blended with the top goalie. 0 when unknown."""
    def ovr(pl):
        try:
            fn = getattr(pl, "overall_rating", None)
            if callable(fn) and fn():
                return int(fn())
        except Exception:
            pass
        try:
            return int(getattr(pl, "overall", 0) or 0)
        except Exception:
            return 0
    roster = safe_call(lambda: list(getattr(team, "roster", None) or []),
                       [], context="playoffs/_team_strength") or []
    skaters, goalies = [], []
    for pl in roster:
        pos = safe_call(lambda: getattr(pl, "primary_position", ""),
                        "", context="playoffs/_team_strength")
        raw = str(getattr(pos, "value", pos) or "").upper()
        (goalies if "GOALIE" in raw or raw == "G" else skaters).append(ovr(pl))
    if not skaters:
        return 0.0
    skaters.sort(reverse=True)
    top = skaters[:18]
    strength = sum(top) / len(top)
    if goalies:
        strength = 0.85 * strength + 0.15 * max(goalies)
    return strength


def projected_path(game, rounds, projected=True):
    """Later-round placeholder columns + projected finalists/Cup pick.

    rounds: payload rounds [{key,label,series:[dict]}]. Returns
    (placeholder_rounds, finalists, cup_pick) where each placeholder
    card is {a, b, pick} with a/b = 'Winner X / Y' slot labels and
    pick = projected winner abbr (projection mode only). Pairing
    follows the fixed bracket: consecutive series within a
    conference feed the next round (no reseeding)."""
    by_key = {r["key"]: r for r in rounds}
    gm = _resolve_gm(game)
    league = safe_call(lambda: getattr(gm, "league", None),
                       context="playoffs/projected_path")
    if league is None:
        league = safe_call(lambda: getattr(game, "league", None),
                           context="playoffs/projected_path")
    teams = {}
    for t in (safe_call(lambda: list(getattr(league, "teams", None)
                                     or []), [],
                        context="playoffs/projected_path") or []):
        name = safe_call(lambda: getattr(t, "team_name", ""), "",
                         context="playoffs/projected_path")
        if name:
            teams[name] = t
    strength = {name: _team_strength(t) for name, t in teams.items()}

    def slot_of(series):
        """One series -> slot {label, pick_abbr, pick_name, conf}."""
        if series.get("complete") and series.get("winner"):
            pick_abbr = series["winner"]
            pick_name = (series["team1_name"]
                         if pick_abbr == series["team1"]
                         else series["team2_name"])
        elif projected:
            s1 = strength.get(series["team1_name"], 0)
            s2 = strength.get(series["team2_name"], 0)
            if s1 >= s2:
                pick_abbr, pick_name = series["team1"], series["team1_name"]
            else:
                pick_abbr, pick_name = series["team2"], series["team2_name"]
        else:
            pick_abbr, pick_name = None, None
        team = teams.get(series["team1_name"])
        conf = safe_call(lambda: getattr(team, "conference", ""), "",
                         context="playoffs/projected_path") if team else ""
        return {"label": f"Winner {series['team1']} / {series['team2']}",
                "pick": pick_abbr, "pick_name": pick_name, "conf": conf or ""}

    placeholders, finalists, cup_pick = [], [], None
    slots = None
    for key in PATH_ORDER:
        series = (by_key.get(key) or {}).get("series") or []
        if series:
            slots = [slot_of(x) for x in series]
            if key == "division_finals":
                # Conference finalists = the four teams in the round.
                finalists = [x["team1_name"] for x in series] + \
                    [x["team2_name"] for x in series]
            if key == "stanley_cup_final" and slots:
                cup_pick = slots[0]["pick_name"]
            continue
        if not slots or len(slots) < 2:
            continue
        if key == "division_finals":
            finalists = [x["pick_name"] for x in slots if x["pick_name"]]
        # Pair consecutive slots within each conference (East, West,
        # then unknown), fixed bracket order.
        groups = {}
        for sl in slots:
            groups.setdefault(sl["conf"], []).append(sl)
        ordered = []
        for conf in ("Eastern", "Western"):
            ordered += groups.pop(conf, [])
        for conf in sorted(groups):
            ordered += groups[conf]
        # Re-pair per conference, not across the East/West seam.
        cards, next_slots = [], []
        conf_groups = {}
        for sl in ordered:
            conf_groups.setdefault(sl["conf"], []).append(sl)
        if key == "stanley_cup_final":
            seq = [ordered]  # East champion vs West champion
        else:
            seq = []
            for conf in ("Eastern", "Western"):
                if conf in conf_groups:
                    seq.append(conf_groups.pop(conf))
            seq += [conf_groups[c] for c in sorted(conf_groups)]
        for grp in seq:
            for i in range(0, len(grp) - 1, 2):
                a, b = grp[i], grp[i + 1]
                pick = pick_name = None
                if projected and a["pick_name"] and b["pick_name"]:
                    if strength.get(a["pick_name"], 0) >= \
                            strength.get(b["pick_name"], 0):
                        pick, pick_name = a["pick"], a["pick_name"]
                    else:
                        pick, pick_name = b["pick"], b["pick_name"]
                cards.append({"a": a["label"], "b": b["label"],
                              "pick": pick, "conf": a["conf"],
                              "picks": (a["pick"], b["pick"]),
                              "names": (a["pick_name"], b["pick_name"])})
                next_slots.append({
                    "label": (f"Winner {a['pick']} / {b['pick']}"
                              if a["pick"] and b["pick"] else
                              "Winner of previous round"),
                    "pick": pick, "pick_name": pick_name,
                    "conf": a["conf"]})
        if cards:
            placeholders.append({
                "key": key, "label": ROUND_LABELS.get(key, key),
                "cards": cards})
        slots = next_slots
        if key == "stanley_cup_final" and slots:
            cup_pick = slots[0]["pick_name"]
    return placeholders, finalists, cup_pick


# ----------------------------------------------------------------------
# Series detail dialog
# ----------------------------------------------------------------------

class SeriesDetailDialog(QDialog):
    """Series detail (desktop SeriesDetailPopup parity)."""

    def __init__(self, game, series_id, parent=None):
        super().__init__(parent)
        self.game = game
        self.series_id = series_id
        self.setWindowTitle("Series Detail")
        self.setMinimumSize(620, 520)

        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        self._title = QLabel("Series")
        self._title.setObjectName("dialog-title")
        layout.addWidget(self._title)
        self._sub = QLabel("")
        style_text(self._sub, "muted2", 12)
        layout.addWidget(self._sub)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        layout.addWidget(scroll, 1)
        inner = QWidget()
        self._body = QVBoxLayout(inner)
        self._body.setSpacing(8)
        self._body.setAlignment(Qt.AlignTop)
        scroll.setWidget(inner)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.setObjectName("primary-btn")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self._load()

    def _load(self):
        try:
            d = _series_detail(self.game, self.series_id)
        except Exception as e:
            print(f"[playoffs] series detail failed: {e}")
            d = {"found": False}
        if not d.get("found"):
            self._body.addWidget(self._empty("Series not found."))
            return
        t1, t2 = d["teams"]
        self._title.setText(f"{t1['name']} vs {t2['name']}")
        self._sub.setText(
            f"{d['round']}{' · projection' if d['projected'] else ''}")
        score = d["score"]
        self._body.addWidget(self._section_label(d["status"]))
        s_line = QLabel(f"{score['score']}"
                        + (" · final" if score["complete"] else ""))
        style_text(s_line, "text_strong", 20, 800)
        self._body.addWidget(s_line)

        # Tale of the tape
        tape = QFrame()
        tape.setObjectName("tile")
        tl = QHBoxLayout(tape)
        tl.setContentsMargins(14, 10, 14, 10)
        for t in (t1, t2):
            seed = f" #{t['seed']}" if t["seed"] else ""
            card = QLabel(
                f"<b>{t['abbr']}</b>{seed}<br>{t['name']}<br>"
                f"<span style='color:{TOKENS['muted2']}'>{t['record']['w']}-"
                f"{t['record']['l']}-{t['record']['otl']} · "
                f"{t['gf']} GF / {t['ga']} GA</span>")
            style_text(card, "text_strong", 13)
            card.setTextFormat(Qt.RichText)
            tl.addWidget(card)
            if t is t1:
                x = QLabel("VS")
                style_text(x, "muted2", 14, 800)
                tl.addWidget(x)
        self._body.addWidget(tape)
        self._body.addWidget(bar_panel(
            "Tale of the tape — goals",
            [(f"{t['abbr']} goals for", t["gf"],
              max(1, t1["gf"], t2["gf"]), str(t["gf"]))
             for t in (t1, t2)]
            + [(f"{t['abbr']} goals against", t["ga"],
                max(1, t1["ga"], t2["ga"]), str(t["ga"]))
               for t in (t1, t2)], team_accent(self.game)))
        if d["projected"]:
            note = QLabel("Tale of the tape (regular season). Projection "
                          "only — the real series starts at 0–0.")
            style_text(note, "muted2", 12)
            note.setWordWrap(True)
            self._body.addWidget(note)

        # Games
        if d["games"]:
            self._body.addWidget(self._section_label("Games"))
            tbl = QTableWidget(len(d["games"]), 3)
            tbl.setHorizontalHeaderLabels(["", "Result", "Score"])
            tbl.horizontalHeader().setSectionResizeMode(
                1, QHeaderView.Stretch)
            tbl.verticalHeader().setVisible(False)
            tbl.setEditTriggers(QTableWidget.NoEditTriggers)
            for i, g in enumerate(d["games"]):
                winner = t1["abbr"] if g["team1_won"] else t2["abbr"]
                tbl.setItem(i, 0, QTableWidgetItem(f"G{g['game']}"))
                tbl.setItem(i, 1, QTableWidgetItem(f"{winner} win"))
                tbl.setItem(i, 2, QTableWidgetItem(
                    g["score"] + (" (OT)" if g["ot"] else "")))
            self._body.addWidget(tbl)

        # Storylines
        if d["storylines"]:
            self._body.addWidget(self._section_label("Storylines"))
            for line in d["storylines"]:
                lbl = QLabel(f"•  {line}")
                lbl.setWordWrap(True)
                style_text(lbl, "text_strong", 13)
                self._body.addWidget(lbl)

        # Players to watch
        if d["players_to_watch"]:
            self._body.addWidget(
                self._section_label("Players to watch (playoff scoring)"))
            ptw = d["players_to_watch"]
            self._body.addWidget(bar_panel(
                "Playoff scoring race",
                [(f"{x['name']} ({x['team']})", x["pts"],
                  max(1, max(y["pts"] for y in ptw)),
                  f"{x['pts']} pts") for x in ptw],
                team_accent(self.game)))
            tbl = QTableWidget(len(ptw), 3)
            tbl.setHorizontalHeaderLabels(["Team", "Player", "Pts (G, A)"])
            tbl.horizontalHeader().setSectionResizeMode(
                1, QHeaderView.Stretch)
            tbl.verticalHeader().setVisible(False)
            tbl.setEditTriggers(QTableWidget.NoEditTriggers)
            for i, p in enumerate(ptw):
                tbl.setItem(i, 0, QTableWidgetItem(p["team"]))
                tbl.setItem(i, 1, QTableWidgetItem(p["name"]))
                tbl.setItem(i, 2, QTableWidgetItem(
                    f"{p['pts']} pts ({p['g']}G, {p['a']}A)"))
            self._body.addWidget(tbl)

        # Road ahead
        if d["road_ahead"]:
            self._body.addWidget(self._section_label("Road ahead"))
            ra = d["road_ahead"]
            lbl = QLabel(
                f"Winner advances to the <b>{ra['round']}</b>"
                + (f" vs <b>{ra['opponent']}</b>"
                   if ra.get("opponent") and ra["opponent"] != "TBD" else "."))
            lbl.setTextFormat(Qt.RichText)
            style_text(lbl, "muted2", 13)
            lbl.setWordWrap(True)
            self._body.addWidget(lbl)

    @staticmethod
    def _section_label(text):
        lbl = QLabel(text)
        lbl.setObjectName("section-header")
        return lbl

    @staticmethod
    def _empty(msg):
        lbl = QLabel(msg)
        lbl.setAlignment(Qt.AlignCenter)
        style_text(lbl, "faint", 14, None, extra="padding: 24px;")
        return lbl


# ----------------------------------------------------------------------
# Screen
# ----------------------------------------------------------------------

class PlayoffsScreen(BaseScreen):
    """Stanley Cup playoff bracket. title: PLAYOFFS."""

    title = "Playoffs"

    def _build_body(self):
        self._hero_host = QWidget()
        self._hero_lay = QVBoxLayout(self._hero_host)
        self._hero_lay.setContentsMargins(0, 0, 0, 0)
        self._layout.addWidget(self._hero_host)
        self._status = QLabel("Playoffs")
        style_text(self._status, "muted2", 14, 600)
        self._layout.addWidget(self._status)

        # Projection banner
        self._proj_banner = QFrame()
        self._proj_banner.setObjectName("tile")
        pb = QHBoxLayout(self._proj_banner)
        pb.setContentsMargins(14, 8, 14, 8)
        tag = QLabel("Projection")
        style_text(tag, "gold", 12, 800)
        txt = QLabel("Based on current standings — the real bracket locks in "
                     "when the regular season ends.")
        style_text(txt, "text_strong", 13)
        txt.setWordWrap(True)
        pb.addWidget(tag)
        pb.addWidget(txt, 1)
        self._proj_banner.hide()
        self._layout.addWidget(self._proj_banner)

        # Bracket scroll area (horizontal round columns)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        self._bracket_layout = QHBoxLayout(inner)
        self._bracket_layout.setSpacing(16)
        self._bracket_layout.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self._scroll.setWidget(inner)
        self._layout.addWidget(self._scroll, 1)

        # Empty state: filled in _render_empty with real people/bars
        # (your core + league strength), never a trophy and a void.
        self._empty_wrap = QWidget()
        self._empty_lay = QVBoxLayout(self._empty_wrap)
        self._empty_lay.setContentsMargins(0, 0, 0, 0)
        self._empty_wrap.hide()
        self._layout.addWidget(self._empty_wrap)
        # Bottom context row (projected seeds / rivals) so a
        # projection bracket never floats over a void.
        self._bottom_wrap = QWidget()
        self._bottom_lay = QVBoxLayout(self._bottom_wrap)
        self._bottom_lay.setContentsMargins(0, 0, 0, 0)
        self._bottom_wrap.hide()
        self._layout.addWidget(self._bottom_wrap)

    def _league_teams(self):
        gm = _resolve_gm(self.game)
        league = getattr(gm, "league", None) or getattr(
            self.game, "league", None)
        return list(getattr(league, "teams", []) or [])

    def _days_left(self):
        """Days until the last game of the regular season."""
        gm = _resolve_gm(self.game)
        today = getattr(gm, "current_date", None)
        days = [e["date"] for e in getattr(getattr(gm, "league", None),
                                           "schedule", None) or []
                if isinstance(e, dict) and hasattr(e.get("date"), "year")]
        if not days or today is None:
            return None
        return max(0, (max(days) - today).days) or None

    def _refresh_hero(self, data, rounds, cup_pick=None):
        accent = team_accent(self.game)
        team = user_team(self.game)
        tname = getattr(team, "team_name", "") if team else ""
        series = [s for r in rounds for s in r.get("series", [])]
        live = sum(1 for s in series if not s.get("complete"))
        done = sum(1 for s in series if s.get("complete"))
        mine = [s for s in series
                if tname in (s.get("team1_name"), s.get("team2_name"))]
        w = getattr(team, "wins", 0) or 0
        l = getattr(team, "losses", 0) or 0
        otl = getattr(team, "ot_losses", 0) or 0
        road = ("The road to the "
                + ("title" if _own_league(self.game) else "Cup"))
        if data.get("champion"):
            title = f"{data.get('champion_name') or data['champion']}"
            story = (f"{_trophy(self.game)} champions. "
                     "The bracket below is final.")
        elif mine:
            s = mine[-1]
            opp = (s["team2_name"] if s["team1_name"] == tname
                   else s["team1_name"])
            title = road
            at = f"{s['team1_wins']}-{s['team2_wins']}"
            if not w + l + otl:
                story = ("Nobody has played yet, so this is a guess from "
                         "the rosters.")
            elif data.get("is_projection"):
                story = (f"If the season ended today, you would play {opp}. "
                         "The bracket is set when the regular season ends.")
            elif s.get("complete"):
                won = s["winner"] == (s["team1"] if s["team1_name"] == tname
                                      else s["team2"])
                story = (f"You beat {opp}." if won else
                         f"{opp} knocked you out.")
            else:
                story = f"{s['team1_name']} against {s['team2_name']}: {at}."
        elif data.get("is_projection"):
            title = road
            story = ("If the season ended today. The bracket is set when "
                     "the regular season ends.")
        else:
            title = road
            story = f"{tname} are not in the playoffs this year." if tname \
                else "Every series in the playoffs."
        left = self._days_left() if data.get("is_projection") else None
        clear_layout(self._hero_lay)
        self._hero_lay.addWidget(soul_hero(
            title, story,
            ([("Until it starts", "Not long now" if left is None else
               f"{left} day{'s' if left != 1 else ''}")]
             if data.get("is_projection") else
             [("Round", data.get("current_round") or "Over"),
              ("Series going on", live), ("Series decided", done)]) + [
             ("Your record", f"{w}-{l}-{otl}"),
             ("Cup pick" if cup_pick else "Your strength",
              cup_pick or (f"{_team_strength(team):.1f}"
                           if team else "—"))], accent))

    def _render_empty(self, data):
        accent = team_accent(self.game)
        team = user_team(self.game)
        from native_ui.team_colors import colors
        colours = colors(getattr(team, "team_name", "") if team else "")
        roster = sorted(list(getattr(team, "roster", []) or []),
                        key=_ovr, reverse=True)
        ranked = sorted(self._league_teams(), key=_team_strength,
                        reverse=True)[:8]
        top = max((_team_strength(t) for t in ranked), default=1) or 1
        clear_layout(self._empty_lay)
        row = QHBoxLayout(); row.setSpacing(8)
        row.addWidget(people_panel(
            "Who carries you there",
            [(pl, "CORE") for pl in roster[:7]], accent,
            team_colours=colours, team=team,
            on_click=lambda pl: self.main_window.show_player(pl)
            if getattr(self, "main_window", None) else None,
            empty="No roster loaded yet."),
            1)
        if ranked:
            row.addWidget(bar_panel(
                "League strength (top-18 OVR + goalie)",
                [(getattr(t, "team_name", "?")
                  + (" ◀ you" if t is team else ""),
                  _team_strength(t), top,
                  f"{_team_strength(t):.1f}") for t in ranked],
                accent), 1)
        self._empty_lay.addLayout(row)
        self._refresh_hero(data, [])

    # -- data ---------------------------------------------------------

    def refresh(self):
        bracket = getattr(getattr(
            getattr(self.game, "game_manager", None) or self.game,
            "league", None), "playoff_bracket", None)
        if hasattr(bracket, "announce_waiting_hype"):
            bracket.announce_waiting_hype()
        try:
            data = _bracket_payload(self.game)
        except Exception as e:
            print(f"[playoffs] load failed: {e}")
            data = {"started": False, "champion": None, "current_round": None,
                    "rounds": [], "is_projection": False}
        self._render(data)

    # -- render --------------------------------------------------------

    def _clear_bracket(self):
        clear_layout(self._bracket_layout)

    def _render(self, data):
        self._clear_bracket()
        started = data["started"]
        is_projection = data.get("is_projection", False)
        rounds = data["rounds"]
        self._round_now = data.get("current_round")
        self._champion = data.get("champion_name") or data.get("champion")

        if data["champion"]:
            self._status.setText(
                f"{data.get('champion_name') or data['champion']} "
                f"win the {_trophy(self.game)}")
            if getattr(self, "_cup_sounded", None) != data["champion"]:
                self._cup_sounded = data["champion"]
                try:
                    from native_ui.sound_hooks import play
                    play("cup")
                except Exception:
                    pass
        elif data["current_round"]:
            self._status.setText(f"Now: {data['current_round']}")
        elif is_projection:
            self._status.setText("")
        else:
            self._status.setText("Playoffs")

        # The card on top says the round; this line is for the champions.
        self._status.setVisible(bool(data["champion"]))

        if not started and not is_projection:
            self._scroll.hide()
            self._bottom_wrap.hide()
            self._empty_wrap.show()
            self._proj_banner.hide()
            self._status.setText("Not yet started")
            self._render_empty(data)
            return

        if not started and is_projection:
            # Projection bracket from standings.
            try:
                proj = _projection_payload(self.game)
            except Exception as e:
                print(f"[playoffs] projection failed: {e}")
                proj = {"available": False, "rounds": []}
            if proj["available"]:
                rounds = proj["rounds"]
            else:
                self._scroll.hide()
                self._empty_wrap.show()
                self._proj_banner.hide()
                self._render_empty(data)
                return

        self._empty_wrap.hide()
        self._scroll.show()
        self._show_mine(rounds, is_projection)
        if not _own_league(self.game) and self._draw_tree(
                rounds, bool(is_projection)):
            return
        for rnd in rounds:
            if not rnd["series"]:
                continue
            col = self._round_col(rnd, data)
            self._bracket_layout.addWidget(col)
        # Later rounds not yet populated: fixed-bracket placeholders
        # (+ projected finalists/Cup pick in projection mode) so the
        # bracket reads as a full path, not one column and a void.
        try:
            # Other leagues pair best against worst each round, so the
            # later rounds aren't known until they are drawn.
            placeholders, finalists, cup_pick = (
                ([], [], None) if _own_league(self.game) else projected_path(
                    self.game, rounds, projected=bool(is_projection)))
        except Exception as e:
            print(f"[playoffs] projected path failed: {e}")
            placeholders, finalists, cup_pick = [], [], None
        for ph in placeholders:
            self._bracket_layout.addWidget(
                self._placeholder_col(ph, bool(is_projection)))
        if is_projection and (finalists or cup_pick):
            self._bracket_layout.addWidget(
                self._cup_pick_col(finalists, cup_pick))
        for i in range(self._bracket_layout.count()):
            self._bracket_layout.setStretch(i, 1)
        self._refresh_hero(data, rounds, cup_pick)

    def _draw_tree(self, rounds, projected):
        """The whole bracket in one picture; False when it is not the
        NHL's sixteen."""
        from .playoff_tree import ROUNDS, BracketTree
        confs = {getattr(t, "team_name", ""): str(getattr(t, "conference", "")
                                                  or "")
                 for t in self._league_teams()}
        first = next((r["series"] for r in rounds if r["key"] == ROUNDS[0]),
                     [])
        if len(first) != 8 or {confs.get(x["team1_name"])
                               for x in first} != {"Eastern", "Western"}:
            return False
        later, _four, pick = projected_path(self.game, rounds, projected)

        def played(x):
            return {"a": x["team1"], "b": x["team2"],
                    "a_name": x["team1_name"], "b_name": x["team2_name"],
                    "a_wins": "" if projected else x["team1_wins"],
                    "b_wins": "" if projected else x["team2_wins"],
                    "winner": x["winner"] if x["complete"] else None,
                    "tip": "Open the series",
                    "open": (lambda sid=x["id"]: self._open_series(sid))
                    if x.get("id") and not projected else None}

        def coming(c):
            a, b = c.get("picks") or (None, None)
            na, nb = c.get("names") or (None, None)
            return {"a": a or "Still to come", "b": b or "",
                    "a_name": na, "b_name": nb, "a_wins": None,
                    "b_wins": None, "winner": None}
        by = {r["key"]: r["series"] for r in rounds}
        to_come = {ph["key"]: ph["cards"] for ph in later}
        sides = {}
        for conf in ("Western", "Eastern"):
            sides[conf] = [
                [played(x) for x in by.get(key) or []
                 if confs.get(x["team1_name"]) == conf]
                or [coming(c) for c in to_come.get(key) or []
                    if c.get("conf") == conf] for key in ROUNDS]
        last = by.get("stanley_cup_final") or []
        final = (played(last[0]) if last else
                 coming(to_come["stanley_cup_final"][0])
                 if to_come.get("stanley_cup_final") else
                 {"a": "West", "b": "East", "a_wins": None})
        mine = user_team(self.game)
        note = None
        if last and last[0]["complete"]:
            pick = last[0]["team1_name"] if last[0]["winner"] \
                == last[0]["team1"] else last[0]["team2_name"]
            note = (pick, "Champions")
        elif pick and projected:
            note = (pick, "should win it, by the strength of the rosters")
        self._bracket_layout.addWidget(BracketTree(
            sides, final, getattr(mine, "team_name", ""),
            team_accent(self.game), note), 1)
        self._refresh_hero({"is_projection": projected,
                            "current_round": self._round_now,
                            "champion": self._champion,
                            "champion_name": self._champion},
                           rounds, pick if projected else None)
        return True

    def _open_series(self, sid):
        try:
            modal.exec_dialog(SeriesDetailDialog(self.game, sid, parent=self))
        except Exception as e:
            print(f"[playoffs] series detail failed: {e}")

    def _show_mine(self, rounds, projected):
        """Under the bracket: your series and the men who decide it."""
        from .history_book import man_row
        from .news_pages import season_stat_line
        from .tactics_boards import _opener, text, tile
        clear_layout(self._bottom_lay)
        me = user_team(self.game)
        name = getattr(me, "team_name", "")
        mine = [x for r in rounds for x in r["series"]
                if name and name in (x["team1_name"], x["team2_name"])]
        live = [x for r in rounds for x in r["series"] if not x["complete"]]
        if mine and mine[-1]["complete"] and live:
            mine = [x for x in mine if x in live]   # out, or waiting
        teams = {getattr(t, "team_name", ""): t for t in self._league_teams()}
        if mine:
            x = mine[-1]
            other = teams.get(x["team2_name"] if x["team1_name"] == name
                              else x["team1_name"])
            pair = [(me, "Your best men"), (other, "Watch out for")]
            title = ("If it started tonight, you would play "
                     f"{getattr(other, 'team_name', '?')}" if projected else
                     f"You and {getattr(other, 'team_name', '?')}")
        else:
            best = sorted((t for t in teams.values() if any(
                t.team_name in (x["team1_name"], x["team2_name"])
                for x in live)),
                key=_team_strength, reverse=True)[:2]
            pair = [(t, t.team_name) for t in best]
            title = "The two strongest rosters left"
        pair = [(t, w) for t, w in pair if t is not None]
        self._bottom_wrap.setVisible(bool(pair))
        if not pair:
            return
        box, lay = tile(title)
        row = QHBoxLayout()
        row.setSpacing(24)
        for club, words in pair:
            col = QVBoxLayout()
            col.addWidget(text(words, "muted", 12, 700))
            men = sorted((p for p in getattr(club, "roster", None) or []
                          if not getattr(p, "is_injured", False)),
                         key=_ovr, reverse=True)
            goalie = [p for p in men if player_pos(p) == "G"][:1]
            men = [p for p in men if player_pos(p) != "G"][:5] + goalie
            grid = QHBoxLayout()
            for half in (men[:3], men[3:]):
                c = QVBoxLayout()
                for p in half:
                    c.addWidget(man_row(
                        p, season_stat_line(p)[1].split(" in ")[0]
                        if getattr(getattr(p, "stats", None),
                                   "games_played", 0) else
                        f"{player_pos(p)}, {shown_ovr(p, me)} overall",
                        "text_soft", _opener(self), 44))
                c.addStretch(1)
                grid.addLayout(c, 1)
            col.addLayout(grid)
            row.addLayout(col, 1)
        lay.addLayout(row)
        self._bottom_lay.addWidget(box)

    def _placeholder_col(self, ph, projected):
        col = QFrame()
        cl = QVBoxLayout(col)
        cl.setSpacing(10)
        cl.setAlignment(Qt.AlignTop)
        title = QLabel(sentence(ph["label"])
                       + (" (projected)" if projected else " (to come)"))
        style_text(title, "muted2", 14, 800)
        title.setAlignment(Qt.AlignCenter)
        cl.addWidget(title)
        for card_data in ph["cards"]:
            card = QFrame()
            card.setObjectName("tile")
            card.setMinimumWidth(150)
            lay = QVBoxLayout(card)
            lay.setContentsMargins(10, 8, 10, 8)
            lay.setSpacing(6)
            for side in ("a", "b"):
                lbl = QLabel(card_data[side])
                style_text(lbl, "muted2", 13, 600)
                lbl.setWordWrap(True)
                lay.addWidget(lbl)
                if side == "a":
                    vs = QLabel("vs")
                    style_text(vs, "faint", 12, 700)
                    lay.addWidget(vs)
            if projected and card_data.get("pick"):
                pick = QLabel(f"Projected: {card_data['pick']}")
                style_text(pick, "gold", 12, 700)
                lay.addWidget(pick)
            cl.addWidget(card)
        cl.addStretch()
        return col

    def _cup_pick_col(self, finalists, cup_pick):
        col = QFrame()
        cl = QVBoxLayout(col)
        cl.setSpacing(10)
        cl.setAlignment(Qt.AlignTop)
        title = QLabel("Stanley Cup (projected)")
        style_text(title, "gold", 14, 800)
        title.setAlignment(Qt.AlignCenter)
        cl.addWidget(title)
        card = QFrame()
        card.setObjectName("tile")
        card.setMinimumWidth(150)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)
        trophy = QLabel("🏆")
        style_text(trophy, None, 32)
        trophy.setAlignment(Qt.AlignCenter)
        lay.addWidget(trophy)
        if finalists:
            fin = QLabel("Projected conference finalists:\n"
                         + "\n".join(f"• {n}" for n in finalists))
            style_text(fin, "text_strong", 13)
            fin.setWordWrap(True)
            lay.addWidget(fin)
        if cup_pick:
            pick = QLabel(f"Projected Cup pick:\n{cup_pick}")
            style_text(pick, "gold", 15, 800)
            pick.setWordWrap(True)
            lay.addWidget(pick)
        note = QLabel("A projection by roster strength, not a result.")
        style_text(note, "muted2", 12)
        note.setWordWrap(True)
        lay.addWidget(note)
        cl.addWidget(card)
        cl.addStretch()
        return col

    def _round_col(self, rnd, data):
        col = QFrame()
        cl = QVBoxLayout(col)
        cl.setSpacing(10)
        cl.setAlignment(Qt.AlignTop)
        is_current = data.get("current_round") == rnd["label"]
        title = QLabel(("● " if is_current else "") + sentence(rnd["label"]))
        title.setStyleSheet(
            "color: %s; font-size: 14px; font-weight: 800;" %
            (TOKENS["good"] if is_current else TOKENS["muted2"]))
        title.setAlignment(Qt.AlignCenter)
        cl.addWidget(title)
        for s in rnd["series"]:
            cl.addWidget(self._series_card(s))
        cl.addStretch()
        return col

    def _series_card(self, s):
        card = QFrame()
        card.setObjectName("tile")
        card.setMinimumWidth(150)
        team = user_team(self.game)
        tname = getattr(team, "team_name", "") if team else ""
        if tname and tname in (s.get("team1_name"), s.get("team2_name")):
            card.setStyleSheet(
                "QFrame#tile { border-left: 5px solid %s; }"
                % team_accent(self.game))
        card.setCursor(Qt.PointingHandCursor)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(10, 8, 10, 8)
        cl.setSpacing(6)

        t1w = s["complete"] and s["winner"] == s["team1"]
        t2w = s["complete"] and s["winner"] == s["team2"]
        lead1 = not s["complete"] and s["leader"] == s["team1"]
        lead2 = not s["complete"] and s["leader"] == s["team2"]

        cl.addLayout(self._series_row(
            s["team1"], s["team1_name"], s["team1_wins"],
            winner=t1w, leads=lead1, dim=s["complete"] and not t1w,
            to_win=s.get("to_win", 4)))
        cl.addLayout(self._series_row(
            s["team2"], s["team2_name"], s["team2_wins"],
            winner=t2w, leads=lead2, dim=s["complete"] and not t2w,
            to_win=s.get("to_win", 4)))
        if s["complete"] and s["winner"]:
            note = QLabel(f"{s['winner']} wins {s['to_win']}-"
                          f"{min(s['team1_wins'], s['team2_wins'])}")
            style_text(note, "gold", 12, 700)
            note.setWordWrap(True)
            cl.addWidget(note)

        if s.get("id"):
            card.setToolTip("Open series detail")
            sid = s["id"]

            def _open(sid=sid):
                try:
                    modal.exec_dialog(SeriesDetailDialog(self.game, sid, parent=self))
                except Exception as e:
                    print(f"[playoffs] series detail failed: {e}")

            card.mousePressEvent = left_click(_open)
        return card

    @staticmethod
    def _series_row(abbr, full_name, wins, winner=False, leads=False,
                    dim=False, to_win=4):
        row = QHBoxLayout()
        row.setSpacing(8)
        mark = team_icon(full_name, 24)
        if mark is not None:
            disc = QLabel()
            disc.setPixmap(mark.pixmap(24, 24))
            row.addWidget(disc)
        name = QLabel(full_name or abbr)
        name.setToolTip(full_name)
        name.setStyleSheet(
            "color: %s; font-size: 13px; font-weight: %s;" %
            (TOKENS["faint"] if dim else TOKENS["text_strong"], "800" if winner else "600"))
        row.addWidget(name)
        row.addStretch()
        badge = QLabel("★" if winner else ("leads" if leads else ""))
        badge.setStyleSheet(
            "color: %s; font-size: 12px; font-weight: 700;" %
            (TOKENS["gold"] if winner else TOKENS["good"]))
        row.addWidget(badge)
        pips = QLabel("●" * int(wins or 0) + "○" * max(0, to_win - int(wins or 0)))
        style_text(pips, "gold" if winner else "muted2", 11, 700)
        row.addWidget(pips)
        w = QLabel(str(wins))
        style_text(w, "text_strong", 16, 800)
        row.addWidget(w)
        return row
