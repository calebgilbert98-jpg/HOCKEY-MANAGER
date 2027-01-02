"""Season Wrapped: Spotify-Wrapped-style end-of-season card sequence.

Caleb (beta11): "Can we add a spotify wrapped type feature at the end
of the season". Eight shareable cards per season (beta13: trimmed
from 14, honest-low added), built ONLY from real career data. Every
card carries a `values` dict (the exact source numbers, for tests)
and a short player-facing footer -- internal field/store names must
never reach a card, the screen, or an exported PNG (beta14 lane D).
Missing data is labelled on the card -- never invented.

Gating (Caleb, beta14): "wrapped should only be available at end of
season". There is no live/in-progress preview. A season is Wrapped-
eligible only once it is completed AND archived (the season-end
archive runs after the Cup is decided) with a real standings line
for the user's club -- so preseason/in-season there is nothing to
open (menu entry disabled, screen locked, Almanac button disabled)
and a 0-0-0 cover card can never be built. Past completed seasons
replay any time from the League menu or the Almanac Season tab.

Build: a completed season reconstructed from the permanent record
(standings/awards/champion, player season lines for this club --
league-wide scan, so a player traded away mid-season still counts
for his stint here -- score rows, trade log, draft recap). The
built snapshot is persisted back into the season record dict
(`record["wrapped"]`), which saves verbatim, so replay survives
save/load and later rollovers even after score rows trim.

Season-end trigger: maybe_prompt_season_wrapped(main_window) is
called from MainWindow._refresh_after_continue. Guarded, dismissible,
once per season (record["wrapped_seen"]).

Export: PNG per card + full strip, rendered offscreen with QPainter
(deterministic, not a widget grab) into ~/Pictures/Puck Dynasty/
Season Wrapped (fallback ~/Documents/...). Share = the file path,
shown on screen with a Copy Path button. No network, no fake share.
"""
import os
import re
from datetime import date, datetime

from PySide6.QtCore import Qt, QTimer, QPropertyAnimation, QEasingCurve
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPixmap
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
    QDialog, QApplication,
)

from .base import BaseScreen
from .depth_common import gm_of, league_of, user_team_of, history_of, \
    nhl_teams, pos_label
from native_ui.brand import NAME, pixmap as brand_pixmap
from native_ui.team_colors import colors as team_colors, abbr as tc_abbr
from native_ui.theme import TOKENS, style_text
from nhl_schedule_rules import SEASON_END


# ----------------------------------------------------------------------
# small helpers
# ----------------------------------------------------------------------

def _int(v, default=0):
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return default


def _date_of(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None


def _team_name(t):
    if isinstance(t, str):
        return t
    return getattr(t, "team_name", "") or ""


def _stint_abbr(team_name):
    """Abbr as written into player.season_history stints."""
    try:
        from playoff_system import team_abbr
        return team_abbr(team_name)
    except Exception:
        return tc_abbr(team_name)


def season_label(year):
    return f"{year}–{str(year + 1)[-2:]}" if year else "—"


def _ordinal(n):
    n = int(n)
    if 10 <= n % 100 <= 20:
        suf = "th"
    else:
        suf = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"


def _pctile(value, population, higher_better=True):
    """% of the league strictly below `value` (0-100). None if n<2."""
    pop = [p for p in population if p is not None]
    if len(pop) < 2:
        return None
    if higher_better:
        below = sum(1 for p in pop if p < value)
    else:
        below = sum(1 for p in pop if p > value)
    return round(100.0 * below / (len(pop) - 1))


def _rank(value, population, higher_better=True):
    pop = [p for p in population if p is not None]
    if not pop:
        return None
    if higher_better:
        return 1 + sum(1 for p in pop if p > value)
    return 1 + sum(1 for p in pop if p < value)


def _card(cid, kicker, headline, big, lines, source, values, sub=""):
    return {"id": cid, "kicker": kicker, "headline": headline,
            "big": big, "sub": sub, "lines": [str(x) for x in lines],
            "source": source, "values": values}


# ----------------------------------------------------------------------
# source collectors (plain data out; each names its fields)
# ----------------------------------------------------------------------

def _archived_record(game, year):
    hist = history_of(game)
    for s in (getattr(hist, "seasons", None) or []) if hist else []:
        if isinstance(s, dict) and s.get("year") == year:
            return s
    return None


def available_years(game):
    """(archived years desc, current season year or None).

    Raw archive listing -- NOT the Wrapped gate. Use
    completed_wrapped_years() for anything player-facing."""
    hist = history_of(game)
    years = sorted({s.get("year") for s in
                    (getattr(hist, "seasons", None) or [])
                    if isinstance(s, dict) and s.get("year")},
                   reverse=True) if hist else []
    league = league_of(game)
    cur = _int(getattr(league, "season_year", 0)) or None
    return years, cur


# Internal names that must never appear in player-facing Wrapped text
# (card lines/footers, screen note, exported PNG). Old stored
# snapshots carrying them are rebuilt instead of replayed.
_LEAK_TOKENS = ("gm.", "league.", "player.", "career.", "team.",
                "LeagueHistory", "game_results", "season_history",
                "trade_history", "draft_recap_history",
                "overall_rating", "fan_sentiment", "board_confidence",
                "playoff_stats", "batch sim", "on file",
                "traced to its source", "results_on_file")


def _has_leak(text):
    s = str(text or "")
    return any(tok in s for tok in _LEAK_TOKENS)


def _gm_club(game, year):
    """The club the GM ran in ``year``: the one on record, else today's."""
    team = user_team_of(game)
    mark = (_archived_record(game, year) or {}).get("gm_season") or {}
    club = mark.get("club")
    if not club or club == _team_name(team):
        return team
    return next((t for t in nhl_teams(game) if _team_name(t) == club), team)


def _record_user_row(game, record):
    """User club's archived standings row, or None."""
    my = _team_name(_gm_club(game, (record or {}).get("year")))
    for r in (record or {}).get("standings") or []:
        if isinstance(r, dict) and r.get("team") == my:
            return r
    return None


def completed_wrapped_years(game):
    """Years Wrapped may show, newest first: completed + archived
    seasons where the user's club actually played (W+L+OTL > 0).

    This is THE gate -- menu, screen, Almanac and prompt all read
    it. The current season is never in it, however far along it is,
    because it has no archived record until season end."""
    hist = history_of(game)
    years = []
    for s in (getattr(hist, "seasons", None) or []) if hist else []:
        if not isinstance(s, dict) or not s.get("year"):
            continue
        row = _record_user_row(game, s)
        if row is None:
            continue
        if _int(row.get("w")) + _int(row.get("l")) \
                + _int(row.get("otl")) <= 0:
            continue  # never a 0-0-0 Wrapped
        years.append(s["year"])
    return sorted(set(years), reverse=True)


def wrapped_available(game):
    """True once at least one season has ended (replay unlocked)."""
    try:
        return bool(completed_wrapped_years(game))
    except Exception:
        return False


def is_wrapped_year(game, year):
    return year in completed_wrapped_years(game)


def _standings(game, year, record):
    """[{team,w,l,otl,pts,rank}] archived snapshot or live team fields."""
    if record and record.get("standings"):
        rows = [dict(r) for r in record["standings"]
                if isinstance(r, dict) and r.get("team")]
        for r in rows:
            r["pts"] = _int(r.get("pts"),
                            2 * _int(r.get("w")) + _int(r.get("otl")))
        rows.sort(key=lambda r: -r["pts"])
        for i, r in enumerate(rows, 1):
            r.setdefault("rank", i)
        return rows, "Final regular-season standings"
    rows = []
    for t in nhl_teams(game):
        w, l = _int(getattr(t, "wins", 0)), _int(getattr(t, "losses", 0))
        otl = _int(getattr(t, "ot_losses", 0))
        rows.append({"team": _team_name(t), "w": w, "l": l, "otl": otl,
                     "pts": 2 * w + otl
                     + getattr(t, "bonus_points", 0)})
    rows.sort(key=lambda r: -r["pts"])
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return rows, "Final regular-season standings"


def _results(game, year):
    """User-club + league score rows for the season window.

    Window: Sep 1 (year) .. Apr 30 (year+1), preseason excluded --
    the regular season. Playoff scores live in the bracket, not
    here, so cards built from this say 'regular season'.
    """
    gm = gm_of(game)
    team = _gm_club(game, year)
    my = _team_name(team)
    lo, hi = date(year, 9, 1), date(year + 1, *SEASON_END)
    mine, league_rows = [], []
    for r in (getattr(gm, "game_results", None) or []):
        if not isinstance(r, dict) or r.get("preseason"):
            continue
        d = _date_of(r.get("date"))
        if d is None or not (lo <= d <= hi):
            continue
        home, away = _team_name(r.get("home_team")), \
            _team_name(r.get("away_team"))
        hs, aws = r.get("home_score"), r.get("away_score")
        if not home or not away or hs is None or aws is None:
            continue
        row = {"date": d.isoformat(), "home": home, "away": away,
               "home_score": _int(hs), "away_score": _int(aws),
               "overtime": bool(r.get("overtime")),
               "shootout": bool(r.get("shootout")),
               "_raw": r}
        league_rows.append(row)
        if my in (home, away):
            us = row["home_score"] if home == my else row["away_score"]
            them = row["away_score"] if home == my else row["home_score"]
            opp = away if home == my else home
            if us > them:
                outcome = "W"
            elif row["overtime"] or row["shootout"]:
                outcome = "OTL"
            else:
                outcome = "L"
            mine.append(dict(row, opp=opp, gf=us, ga=them,
                             outcome=outcome, home_game=(home == my)))
    mine.sort(key=lambda r: r["date"])
    return mine, league_rows


def _player_lines(game, year, record):
    """Per-player regular-season lines for THIS club.

    Live: roster player.stats minus playoff_stats. Archived:
    season_history stints (season==year, team==club abbr) summed per
    player across the whole league + free agents, so departed
    players keep their stint. Returns (lines, source) where a line
    is {name,pos,gp,g,a,pts,w,l,sv,sa,ga,so,prior_pts,prior_gp}.
    """
    team = _gm_club(game, year)
    league = league_of(game)
    cur_year = _int(getattr(league, "season_year", 0))
    lines = {}
    if record is None and year == cur_year:
        for p in (getattr(team, "roster", None) or []):
            st, ps = getattr(p, "stats", None), \
                getattr(p, "playoff_stats", None)
            if st is None:
                continue

            def reg(f, _st=st, _ps=ps):
                return max(0, _int(getattr(_st, f, 0))
                           - _int(getattr(_ps, f, 0)))
            gp = reg("games_played")
            if gp <= 0:
                continue
            prior = _prior_line(p, year)
            lines[id(p)] = {
                "name": getattr(p, "full_name", "?"),
                "pos": pos_label(p), "gp": gp, "g": reg("goals"),
                "a": reg("assists"), "pts": reg("goals") + reg("assists"),
                "w": reg("wins"), "l": reg("losses"),
                "sv": reg("saves"), "sa": reg("shots_against"),
                "ga": reg("goals_against"), "so": reg("shutouts"),
                "prior_pts": prior[0], "prior_gp": prior[1],
                "goalie": pos_label(p) == "G"}
        return list(lines.values()), \
            "Your club's regular-season player totals"
    ab = _stint_abbr(_team_name(team))
    pool = []
    for t in nhl_teams(game):
        for bucket in ("roster", "ahl_roster", "prospects"):
            pool.extend(getattr(t, bucket, None) or [])
    pool.extend(getattr(league, "free_agents", None) or [])
    seen_ids = set()
    for p in pool:
        pid = getattr(p, "id", None)
        if pid is not None:
            if pid in seen_ids:
                continue
            seen_ids.add(pid)
        stints = [s for s in (getattr(p, "season_history", None) or [])
                  if isinstance(s, dict) and s.get("season") == year
                  and s.get("team") == ab]
        if not stints:
            continue
        gp = sum(_int(s.get("gp")) for s in stints)
        if gp <= 0:
            continue
        prior = _prior_line(p, year)
        g = sum(_int(s.get("g")) for s in stints)
        a = sum(_int(s.get("a")) for s in stints)
        lines[id(p)] = {
            "name": getattr(p, "full_name", "?"), "pos": pos_label(p),
            "gp": gp, "g": g, "a": a, "pts": g + a,
            "w": sum(_int(s.get("w")) for s in stints),
            "l": sum(_int(s.get("l")) for s in stints),
            "sv": sum(_int(s.get("sv")) for s in stints),
            "sa": sum(_int(s.get("sa")) for s in stints),
            "ga": sum(_int(s.get("ga")) for s in stints),
            "so": sum(_int(s.get("so")) for s in stints),
            "prior_pts": prior[0], "prior_gp": prior[1],
            "goalie": pos_label(p) == "G"}
    return list(lines.values()), \
        f"Your club's {season_label(year)} player totals"


def _prior_line(player, year):
    """(pts, gp) summed over all clubs in year-1 stints; (None,0) if none."""
    stints = [s for s in (getattr(player, "season_history", None) or [])
              if isinstance(s, dict) and s.get("season") == year - 1]
    if not stints:
        return None, 0
    return (sum(_int(s.get("g")) + _int(s.get("a")) for s in stints),
            sum(_int(s.get("gp")) for s in stints))


def _trades(game, year):
    """Completed user-club trades in Sep 1..May 31 window, valued by
    today's overall_rating of the named players (the log stores
    labels only -- picks and unresolvable names are unvalued and
    counted, never guessed)."""
    gm = gm_of(game)
    my = _team_name(_gm_club(game, year))
    lo, hi = date(year, 9, 1), date(year + 1, 5, 31)
    by_name = {}
    league = league_of(game)
    for t in nhl_teams(game):
        for bucket in ("roster", "ahl_roster", "prospects"):
            for p in (getattr(t, bucket, None) or []):
                by_name[getattr(p, "full_name", "")] = p
    for p in (getattr(league, "free_agents", None) or []):
        by_name.setdefault(getattr(p, "full_name", ""), p)

    def value(labels):
        total, unvalued = 0, 0
        for lab in labels or []:
            name = re.sub(r"\s*\[.*\]\s*$", "", str(lab)).strip()
            name = re.sub(r"\s*\(.*\)\s*$", "", name).strip()
            p = by_name.get(name)
            if p is None:
                unvalued += 1
                continue
            try:
                total += int(round(float(p.overall_rating())))
            except Exception:
                unvalued += 1
        return total, unvalued

    out = []
    for r in (getattr(gm, "trade_history", None) or []):
        ta = getattr(r, "team_a", "") if not isinstance(r, dict) \
            else r.get("team_a", "")
        tb = getattr(r, "team_b", "") if not isinstance(r, dict) \
            else r.get("team_b", "")
        if my not in (ta, tb):
            continue
        d = _date_of(getattr(r, "date", "") if not isinstance(r, dict)
                     else r.get("date", ""))
        if d is None or not (lo <= d <= hi):
            continue
        a_gave = getattr(r, "a_gave", []) if not isinstance(r, dict) \
            else r.get("a_gave", [])
        b_gave = getattr(r, "b_gave", []) if not isinstance(r, dict) \
            else r.get("b_gave", [])
        summary = getattr(r, "summary", "") if not isinstance(r, dict) \
            else r.get("summary", "")
        if str(summary).startswith("BLOCKED"):
            continue
        sent, received = (a_gave, b_gave) if ta == my else (b_gave, a_gave)
        partner = tb if ta == my else ta
        v_in, u_in = value(received)
        v_out, u_out = value(sent)
        out.append({"date": d.isoformat(), "partner": partner,
                    "sent": [str(x) for x in sent or []],
                    "received": [str(x) for x in received or []],
                    "value_in": v_in, "value_out": v_out,
                    "net": v_in - v_out, "unvalued": u_in + u_out})
    out.sort(key=lambda t: t["date"])
    return out


def _draft(game, year):
    """This club's picks from the entry draft that fed this season
    (June of `year`); falls back to the latest recap on file at or
    before year+1, labelled by its actual year."""
    league = league_of(game)
    my = _team_name(_gm_club(game, year))
    hist = getattr(league, "draft_recap_history", None) or {}
    for key in (str(year), str(year + 1)):
        rec = hist.get(key)
        if isinstance(rec, dict) and rec.get("picks"):
            mine = [p for p in rec["picks"]
                    if isinstance(p, dict) and p.get("team_name") == my]
            if mine:
                return {"year": _int(rec.get("year"), int(key)),
                        "picks": mine,
                        "grades": rec.get("grades") or []}
    return None


def _board_fan(game, year):
    mark = (_archived_record(game, year) or {}).get("gm_season")
    if mark:
        return mark.get("board"), mark.get("expectation"), mark.get("fans")
    gm = gm_of(game)
    team = user_team_of(game)
    board = getattr(getattr(gm, "career", None), "board", None)
    conf = getattr(board, "confidence", None)
    if conf is None:
        conf = getattr(team, "board_confidence", None)
    expectation = getattr(board, "expectation", None) or \
        getattr(team, "board_expectation", None)
    fan = None
    try:
        from fan_sentiment import get_fan_sentiment
        if team is not None and hasattr(team, "fan_sentiment"):
            fan = round(float(get_fan_sentiment(
                team, getattr(gm, "current_date", None))), 1)
    except Exception:
        fan = None
    return (None if conf is None else round(float(conf), 1),
            expectation, fan)


# ----------------------------------------------------------------------
# builder
# ----------------------------------------------------------------------

def build_wrapped(game, year=None):
    """Snapshot dict for a COMPLETED season, else None.

    Beta14 gating: preseason/in-season (and any year without an
    archived record + a real user-club standings line) returns None
    -- no live preview, no 0-0-0 card. Pure read of career state
    except history_of() may attach an empty history on a fresh
    career (same as Almanac)."""
    if user_team_of(game) is None:
        return None
    league = league_of(game)
    completed = completed_wrapped_years(game)
    if year is None:
        year = completed[0] if completed else None
    if not year or year not in completed:
        return None
    team = _gm_club(game, year)
    my = _team_name(team)
    record = _archived_record(game, year)
    mode = "archived"
    standings, standings_src = _standings(game, year, record)
    mine_row = next((r for r in standings if r["team"] == my), None)
    results, league_results = _results(game, year)
    lines, lines_src = _player_lines(game, year, record)
    skaters = [l for l in lines if not l["goalie"]]
    goalies = [l for l in lines if l["goalie"]]
    trades = _trades(game, year)
    draft = _draft(game, year)
    conf, expectation, fan = _board_fan(game, year)
    division = getattr(team, "division", "") or ""
    div_teams = {_team_name(t) for t in nhl_teams(game)
                 if division and getattr(t, "division", "") == division}

    # League GF/GA from score rows (only when coverage is real).
    gf_by, ga_by, gp_by = {}, {}, {}
    for r in league_results:
        for name, gf, ga in ((r["home"], r["home_score"], r["away_score"]),
                             (r["away"], r["away_score"], r["home_score"])):
            gf_by[name] = gf_by.get(name, 0) + gf
            ga_by[name] = ga_by.get(name, 0) + ga
            gp_by[name] = gp_by.get(name, 0) + 1
    my_gf = sum(r["gf"] for r in results) if results else None
    my_ga = sum(r["ga"] for r in results) if results else None
    pts_pop = [r["pts"] for r in standings]
    cards = []
    label = season_label(year)
    complete = True  # gated above: archived, completed season only

    # 1 -- cover ------------------------------------------------------
    rec_str = (f"{mine_row['w']}-{mine_row['l']}-{mine_row['otl']}"
               if mine_row else "—")
    cards.append(_card(
        "cover", f"{my} · {label}", "Your season, wrapped.", rec_str,
        [f"{mine_row['pts']} points" if mine_row else "—",
         "Season complete",
         f"{len(results)} regular-season games"],
        "Final regular-season record.",
        {"w": mine_row["w"] if mine_row else None,
         "l": mine_row["l"] if mine_row else None,
         "otl": mine_row["otl"] if mine_row else None,
         "pts": mine_row["pts"] if mine_row else None,
         "results": len(results), "complete": True},
        sub=my))

    # Beta13 lane C (Chris bounce adopted): 14 cards -> 8. Redundant
    # cards merged, every merged value kept in `values` (traced):
    # record+percentile, scorer+goalie, biggest-win+rival+streaks,
    # trades+draft, identity+champion/awards+board/fan. New card:
    # honest_low (worst defeat + longest losing run), so the sequence
    # is not highlight-reel only. Card count is stable at 8: missing
    # data gets a labelled placeholder card, never an invented one.

    # percentile inputs (shared by record + identity)
    if mine_row and len(standings) >= 2:
        gf_pop = [gf_by[t] / gp_by[t] for t in gf_by if gp_by.get(t)]
        ga_pop = [ga_by[t] / gp_by[t] for t in ga_by if gp_by.get(t)]
        my_gf_g = (my_gf / len(results)) if results and my_gf is not None \
            else None
        my_ga_g = (my_ga / len(results)) if results and my_ga is not None \
            else None
        vals = {
            "points_percentile": _pctile(mine_row["pts"], pts_pop),
            "points_rank": mine_row["rank"], "teams": len(standings),
            "gf_per_game": round(my_gf_g, 2) if my_gf_g else None,
            "gf_percentile": (_pctile(my_gf_g, gf_pop)
                              if my_gf_g is not None else None),
            "gf_rank": (_rank(my_gf_g, gf_pop)
                        if my_gf_g is not None else None),
            "ga_per_game": round(my_ga_g, 2) if my_ga_g else None,
            "ga_percentile": (_pctile(my_ga_g, ga_pop,
                                      higher_better=False)
                              if my_ga_g is not None else None),
            "ga_rank": (_rank(my_ga_g, ga_pop, higher_better=False)
                        if my_ga_g is not None else None),
            "league_teams_with_results": len(gf_pop)}
    else:
        vals = {}

    # 2 -- record / points / percentile --------------------------------
    if mine_row:
        div_rows = [r for r in standings if r["team"] in div_teams]
        div_rank = (1 + sum(1 for r in div_rows
                            if r["pts"] > mine_row["pts"])
                    if div_rows else None)
        pct = vals.get("points_percentile")
        body = [f"{_ordinal(mine_row['rank'])} of {len(standings)} "
                f"in the league"
                + (f" · {_ordinal(div_rank)} in the {division} Division"
                   if div_rank and division else "")]
        if my_gf is not None:
            body.append(f"{my_gf} goals for · {my_ga} against "
                        f"({my_gf - my_ga:+d})")
        if vals.get("gf_percentile") is not None:
            body.append(f"Scoring {vals['gf_per_game']:.2f} GF/game "
                        f"({vals['gf_percentile']}th %ile) · defending "
                        f"{vals['ga_per_game']:.2f} GA/game "
                        f"({vals['ga_percentile']}th %ile)")
        elif pct is not None:
            body.append(f"Better than {pct}% of the league on points")
        cards.append(_card(
            "record", "The record", "How it finished",
            f"{mine_row['pts']} pts", body,
            "Final standings and regular-season results. "
            "Percentile = % of clubs below you.",
            {"w": mine_row["w"], "l": mine_row["l"],
             "otl": mine_row["otl"], "pts": mine_row["pts"],
             "rank": mine_row["rank"], "teams": len(standings),
             "division": division, "division_rank": div_rank,
             "gf": my_gf, "ga": my_ga, **vals},
            sub=rec_str))
    else:
        cards.append(_card(
            "record", "The record", "No final standings", "—",
            ["Your club has no final standings line for this season."],
            "Final regular-season standings.",
            {"pts": None, "rank": None}, sub=rec_str))

    # 3 -- stars: top scorer + goalie wall ------------------------------
    wall = max(goalies, key=lambda l: (l["gp"], l["w"])) if goalies else None
    wall_vals = {}
    wall_line = None
    if wall:
        sv = wall["sv"] / wall["sa"] if wall["sa"] else None
        gaa = wall["ga"] / wall["gp"] if wall["gp"] else None
        wall_line = (f"The wall: {wall['name']} — {wall['w']} W, "
                     + (f"{sv:.3f}".lstrip("0") + " SV%, "
                        if sv is not None else "")
                     + (f"{gaa:.2f} GAA, " if gaa is not None else "")
                     + f"{wall['so']} shutout"
                     + ("s" if wall["so"] != 1 else ""))
        wall_vals = {"goalie": wall["name"], "goalie_gp": wall["gp"],
                     "goalie_w": wall["w"], "goalie_l": wall["l"],
                     "goalie_sv": wall["sv"], "goalie_sa": wall["sa"],
                     "goalie_ga": wall["ga"], "goalie_so": wall["so"],
                     "save_pct": round(sv, 3) if sv is not None else None,
                     "gaa": round(gaa, 2) if gaa is not None else None}
    if skaters:
        by_pts = max(skaters, key=lambda l: (l["pts"], l["g"]))
        by_g = max(skaters, key=lambda l: (l["g"], l["pts"]))
        by_a = max(skaters, key=lambda l: (l["a"], l["pts"]))
        body = [f"Goals: {by_g['name']} — {by_g['g']} · "
                f"Assists: {by_a['name']} — {by_a['a']}",
                f"{by_pts['g']}G {by_pts['a']}A in {by_pts['gp']} GP"]
        if wall_line:
            body.append(wall_line)
        cards.append(_card(
            "top_scorer", "Top of the scoresheet", by_pts["name"],
            f"{by_pts['pts']} pts", body,
            f"Club skaters + most-used goalie. {lines_src}.",
            {"scorer": by_pts["name"], "pts": by_pts["pts"],
             "g": by_pts["g"], "a": by_pts["a"], "gp": by_pts["gp"],
             "goals_leader": by_g["name"], "goals": by_g["g"],
             "assists_leader": by_a["name"], "assists": by_a["a"],
             **wall_vals},
            sub=f"{by_pts['pos']} · {my}"))
    elif wall:
        cards.append(_card(
            "top_scorer", "Top of the scoresheet", wall["name"],
            f"{wall['w']} W", [wall_line,
                               "No skater totals for your club this season."],
            f"Most-used club goalie. {lines_src}.",
            {"scorer": None, "pts": None, **wall_vals}, sub=my))
    else:
        cards.append(_card(
            "top_scorer", "Top of the scoresheet", "No lines yet", "—",
            ["No player totals for your club this season."],
            f"{lines_src}.",
            {"scorer": None, "pts": None}, sub=my))

    # 4 -- breakout (YoY) ---------------------------------------------
    cands = [l for l in skaters if l["prior_pts"] is not None
             and l["prior_gp"] >= 10 and l["gp"] >= 20]
    if cands:
        best = max(cands, key=lambda l: l["pts"] - l["prior_pts"])
        delta = best["pts"] - best["prior_pts"]
        cards.append(_card(
            "breakout", "Breakout", best["name"],
            f"{delta:+d} pts",
            [f"{best['prior_pts']} pts in {best['prior_gp']} GP "
             f"({season_label(year - 1)})",
             f"{best['pts']} pts in {best['gp']} GP ({label})",
             "Biggest year-over-year jump on the club"],
            "Season totals vs last season (min 10 games then, "
            "20 now).",
            {"player": best["name"], "pts": best["pts"],
             "gp": best["gp"], "prior_pts": best["prior_pts"],
             "prior_gp": best["prior_gp"], "delta": delta}))
    else:
        cards.append(_card(
            "breakout", "Breakout", "No baseline yet", "—",
            ["No club skater has a prior-season line, so there "
             "is no honest year-over-year jump to crown.",
             "Next season, this card gets teeth."],
            "Season totals vs last season.",
            {"player": None, "delta": None}))

    # shared result sequences (highs + honest low)
    seq = [r["outcome"] for r in results]
    longest_w = _longest_run(seq, {"W"})
    longest_l = _longest_run(seq, {"L"})
    longest_p = _longest_run(seq, {"W", "OTL"})
    tail, tail_n = (seq[-1], 0) if seq else (None, 0)
    for o in reversed(seq):
        if o == tail:
            tail_n += 1
        else:
            break

    # 5 -- highs: biggest win + rival + streaks -------------------------
    wins = [r for r in results if r["outcome"] == "W"]
    rival_vals, rival_line = {}, None
    if results:
        by_opp = {}
        for r in results:
            o = by_opp.setdefault(r["opp"],
                                  {"gp": 0, "w": 0, "l": 0, "otl": 0,
                                   "gf": 0, "ga": 0})
            o["gp"] += 1
            o[r["outcome"].lower()] += 1
            o["gf"] += r["gf"]
            o["ga"] += r["ga"]
        rival_name, rival = max(
            by_opp.items(),
            key=lambda kv: (kv[1]["gp"], kv[1]["w"] + kv[1]["l"]))
        div = [r for r in results if r["opp"] in div_teams]
        div_rec = None
        if div and division:
            dw = sum(1 for r in div if r["outcome"] == "W")
            dl = sum(1 for r in div if r["outcome"] == "L")
            dotl = sum(1 for r in div if r["outcome"] == "OTL")
            div_rec = {"w": dw, "l": dl, "otl": dotl, "gp": len(div)}
        rival_line = (f"Rival {rival_name}: "
                      f"{rival['w']}-{rival['l']}-{rival['otl']} in "
                      f"{rival['gp']} meetings"
                      + (f" · {division} Division "
                         f"{div_rec['w']}-{div_rec['l']}-{div_rec['otl']}"
                         if div_rec else ""))
        rival_vals = {"rival": rival_name, "rival_gp": rival["gp"],
                      "rival_w": rival["w"], "rival_l": rival["l"],
                      "rival_otl": rival["otl"], "rival_gf": rival["gf"],
                      "rival_ga": rival["ga"], "division": division,
                      "division_record": div_rec}
    streak_vals = {"longest_win": longest_w, "longest_loss": longest_l,
                   "longest_point": longest_p,
                   "final_streak": f"{tail}{tail_n}" if tail else None,
                   "games": len(seq)}
    if wins:
        big = max(wins, key=lambda r: (r["gf"] - r["ga"], r["gf"]))
        margin = big["gf"] - big["ga"]
        comeback = _best_comeback(results)
        body = [f"{big['date']} · {'home' if big['home_game'] else 'away'}"
                f" vs {big['opp']}"]
        if comeback:
            body.append(
                f"Biggest comeback: down "
                f"{comeback['deficit']} vs {comeback['opp']} "
                f"({comeback['date']}), won "
                f"{comeback['gf']}-{comeback['ga']}")
        else:
            body.append("Ranked by margin — the biggest rout of "
                        "the season.")
        body.append(f"Longest win streak W{longest_w} · longest "
                    f"point streak {longest_p}")
        if rival_line:
            body.append(rival_line)
        cards.append(_card(
            "biggest_win", "The highs", f"vs {big['opp']}",
            f"{big['gf']}-{big['ga']}", body,
            "Regular-season results.",
            {"opp": big["opp"], "gf": big["gf"], "ga": big["ga"],
             "margin": margin, "date": big["date"],
             "comeback": comeback, **rival_vals, **streak_vals}))
    else:
        cards.append(_card(
            "biggest_win", "The highs", "Still waiting", "0 wins",
            [f"{len(results)} games, none of them wins.",
             "This card will not invent one."]
            + ([rival_line] if rival_line else []),
            "Regular-season results.",
            {"opp": None, "margin": None, **rival_vals, **streak_vals}))

    # 6 -- honest low: worst defeat + longest losing run ----------------
    losses = [r for r in results if r["outcome"] == "L"]
    shutout_losses = sum(1 for r in losses if r["gf"] == 0)
    one_goal_losses = sum(1 for r in losses if r["ga"] - r["gf"] == 1)
    if losses:
        worst = min(losses, key=lambda r: (r["gf"] - r["ga"], r["gf"]))
        body = [f"{worst['date']} · "
                f"{'home' if worst['home_game'] else 'away'} "
                f"vs {worst['opp']} — beaten by "
                f"{worst['ga'] - worst['gf']}",
                f"Longest losing streak: L{longest_l} · "
                f"{len(losses)} regulation losses in {len(results)} games",
                f"{shutout_losses} shutout loss"
                f"{'es' if shutout_losses != 1 else ''} · "
                f"{one_goal_losses} one-goal loss"
                f"{'es' if one_goal_losses != 1 else ''}"]
        if tail == "L" and tail_n >= 2:
            body.append(f"Finished on L{tail_n}.")
        cards.append(_card(
            "honest_low", "The honest low", f"vs {worst['opp']}",
            f"{worst['gf']}-{worst['ga']}", body,
            "Regular-season results.",
            {"worst_opp": worst["opp"], "worst_gf": worst["gf"],
             "worst_ga": worst["ga"],
             "worst_margin": worst["ga"] - worst["gf"],
             "worst_date": worst["date"],
             "longest_loss": longest_l, "losses": len(losses),
             "games": len(results),
             "shutout_losses": shutout_losses,
             "one_goal_losses": one_goal_losses,
             "final_streak": streak_vals["final_streak"]}))
    elif results:
        cards.append(_card(
            "honest_low", "The honest low", "No regulation loss", "0 L",
            [f"{len(results)} games and not one regulation "
             f"defeat. The low card stays honest: there isn't one."],
            "Regular-season results.",
            {"worst_opp": None, "worst_gf": None, "worst_ga": None,
             "worst_margin": None, "worst_date": None,
             "longest_loss": 0, "losses": 0, "games": len(results),
             "shutout_losses": 0, "one_goal_losses": 0,
             "final_streak": streak_vals["final_streak"]}))
    else:
        cards.append(_card(
            "honest_low", "The honest low", "No results", "—",
            ["No regular-season results for this season, so no "
             "low can be named honestly."],
            "Regular-season results.",
            {"worst_opp": None, "worst_gf": None, "worst_ga": None,
             "worst_margin": None, "worst_date": None,
             "longest_loss": 0, "losses": 0, "games": 0,
             "shutout_losses": 0, "one_goal_losses": 0,
             "final_streak": None}))

    # 7 -- front office: trades + draft ---------------------------------
    if not trades:
        trade_vals = {"count": 0, "best": None, "worst": None,
                      "net_total": 0, "unvalued_assets": 0}
        trade_lines = ["Trade desk: you stood pat — 0 completed "
                       "trades. Best deal: none. Worst: also none."]
        trade_big = "0 trades"
    else:
        ranked = sorted(trades, key=lambda t: t["net"], reverse=True)
        best_t, worst_t = ranked[0], ranked[-1]
        unvalued = sum(t["unvalued"] for t in trades)
        trade_lines = [
            f"Best deal: {best_t['date']} with {best_t['partner']} "
            f"({best_t['net']:+d}) — in: "
            f"{', '.join(best_t['received']) or '—'}; out: "
            f"{', '.join(best_t['sent']) or '—'}"]
        if worst_t is not best_t:
            trade_lines.append(
                f"Worst deal: {worst_t['date']} with "
                f"{worst_t['partner']} ({worst_t['net']:+d}) — in: "
                f"{', '.join(worst_t['received']) or '—'}; out: "
                f"{', '.join(worst_t['sent']) or '—'}")
        trade_lines.append(
            "Deals valued by the players' current ratings, in "
            "minus out."
            + (f" {unvalued} asset(s) not valued (picks and "
               f"departed players)." if unvalued else ""))
        trade_vals = {"count": len(trades), "best": best_t,
                      "worst": worst_t,
                      "net_total": sum(t["net"] for t in trades),
                      "unvalued_assets": unvalued}
        trade_big = f"{trade_vals['net_total']:+d} net"
    if draft and draft["picks"]:
        picks = sorted(draft["picks"],
                       key=lambda p: _int(p.get("overall_pick"), 999))
        top = picks[0]
        valued = [p for p in picks if p.get("value_ratio") is not None]
        steal = max(valued, key=lambda p: p["value_ratio"]) \
            if valued else None
        grade = next((g[1] for g in draft["grades"]
                      if isinstance(g, (list, tuple)) and len(g) > 1
                      and g[0] == my), None)
        draft_lines = [
            f"{draft['year']} draft: #{_int(top.get('overall_pick'))} "
            f"{top.get('player_name', '?')} "
            f"(round {_int(top.get('round'))}, "
            f"{top.get('position', '?')}"
            + (f", age {top['age']}" if top.get("age") else "") + ")"
            + (f" · grade {grade}" if grade else "")
            + f" · {len(picks)} pick(s)"]
        if steal and steal is not top:
            draft_lines.append(
                f"Best value vs slot: {steal['player_name']} "
                f"(#{_int(steal.get('overall_pick'))}, "
                f"{steal['value_ratio']:.2f}× slot value)")
        draft_vals = {"draft_year": draft["year"], "picks": len(picks),
                      "top_pick": top.get("player_name"),
                      "top_overall": _int(top.get("overall_pick")),
                      "top_round": _int(top.get("round")),
                      "best_value": (steal or {}).get("player_name"),
                      "best_value_ratio": (steal or {}).get("value_ratio"),
                      "grade": grade}
    else:
        draft_lines = ["Draft: no entry-draft picks to show for "
                       "this season."]
        draft_vals = {"draft_year": None, "picks": 0, "top_pick": None,
                      "top_overall": None, "top_round": None,
                      "best_value": None, "best_value_ratio": None,
                      "grade": None}
    cards.append(_card(
        "front_office", "Front office",
        f"{trade_vals['count']} deal"
        f"{'s' if trade_vals['count'] != 1 else ''}"
        + (f" · #{draft_vals['top_overall']} pick"
           if draft_vals["top_overall"] else ""),
        trade_big, trade_lines + draft_lines,
        "Completed trades and entry-draft picks.",
        {**trade_vals, **draft_vals}))

    # 8 -- verdict: identity + champion/awards + board/fan --------------
    arch, why, arch_vals = _archetype(vals, results, len(trades), mine_row)
    verdict_lines = list(why)
    champ_vals = {}
    if record is not None:
        awards = record.get("awards") or {}
        my_names = {l["name"] for l in lines}
        mine_awards = {k: v for k, v in awards.items() if v in my_names}
        champ_line = f"Cup: {record.get('champion') or 'not recorded'}"
        if record.get("runner_up"):
            champ_line += (f" (def. {record['runner_up']}"
                           + (f" {record['series_score']}"
                              if record.get("series_score") else "")
                           + ")")
        if record.get("presidents_trophy"):
            champ_line += (f" · Presidents' Trophy: "
                           f"{record['presidents_trophy']}")
        verdict_lines.append(champ_line)
        if mine_awards:
            verdict_lines.extend(f"{k}: {v} (yours)"
                                 for k, v in sorted(mine_awards.items()))
        elif awards:
            ross = next((f"{k}: {v}" for k, v in awards.items()
                         if "ross" in str(k).lower()), None)
            verdict_lines.append(
                ross or f"{len(awards)} awards archived — none won "
                        f"by your club")
        champ_vals = {"champion": record.get("champion"),
                      "runner_up": record.get("runner_up"),
                      "series_score": record.get("series_score"),
                      "presidents_trophy": record.get("presidents_trophy"),
                      "awards": dict(awards),
                      "club_awards": mine_awards}
    else:
        bracket = getattr(league, "playoff_bracket", None)
        champ = getattr(bracket, "stanley_cup_champion", None)
        champ_name = _team_name(champ) if champ else None
        verdict_lines.append(
            f"Cup: {champ_name}" if champ_name else
            "Cup winner not recorded for this season.")
        champ_vals = {"champion": champ_name, "awards": {},
                      "club_awards": {}}
    board_vals = {"board_confidence": conf, "expectation": expectation,
                  "fan_sentiment": fan, "grade": None}
    if conf is not None or fan is not None:
        def grade_of(v):
            return ("A" if v >= 85 else "B" if v >= 70 else
                    "C" if v >= 55 else "D" if v >= 40 else "F")
        headline_v = conf if conf is not None else fan
        board_vals["grade"] = grade_of(headline_v)
        bits = []
        if conf is not None:
            bits.append(f"Board {conf:g}/100"
                        + (f" ({str(expectation).replace('_', ' ')})"
                           if expectation else ""))
        if fan is not None:
            mood = ("Buzzing" if fan >= 75 else "Content" if fan >= 60
                    else "Restless" if fan >= 45 else "Furious")
            bits.append(f"Fans {fan:g}/100 — {mood}")
        verdict_lines.append(
            " · ".join(bits)
            + f" · grade {board_vals['grade']} "
              f"(A ≥85 · B ≥70 · C ≥55 · D ≥40 · F <40)")
    cards.append(_card(
        "identity", f"{label} identity · the verdict", arch, "★",
        verdict_lines,
        "Season identity from the numbers above; champion, "
        "awards, board and fan verdicts for the season.",
        {**arch_vals, **champ_vals, **board_vals}, sub=my))

    return {"year": year, "season_label": label, "team": my,
            "abbr": _stint_abbr(my), "mode": mode,
            "complete": bool(complete), "cards": cards,
            "built_from": {"standings": standings_src,
                           "player_lines": lines_src,
                           "results": len(results),
                           "league_results": len(league_results)}}


def _longest_run(seq, kinds):
    best = cur = 0
    for o in seq:
        cur = cur + 1 if o in kinds else 0
        best = max(best, cur)
    return best


def _best_comeback(results):
    """Max deficit overcome, ONLY where a retained event_log proves
    it. Event entries are dicts; goal events carry team/score info
    in varying shapes across engines, so accept only entries with
    explicit running scores. Returns None when unprovable."""
    best = None
    for r in results:
        if r["outcome"] != "W":
            continue
        raw = r.get("_raw") or {}
        events = raw.get("event_log") or raw.get("events") or []
        deficit = 0
        for e in events:
            if not isinstance(e, dict):
                continue
            hs, aws = e.get("home_score"), e.get("away_score")
            if hs is None or aws is None:
                continue
            mine = hs if r["home_game"] else aws
            theirs = aws if r["home_game"] else hs
            deficit = max(deficit, _int(theirs) - _int(mine))
        if deficit > 0 and (best is None
                            or deficit > best["deficit"]):
            best = {"deficit": deficit, "opp": r["opp"],
                    "date": r["date"], "gf": r["gf"], "ga": r["ga"]}
    return best


def _archetype(vals, results, n_trades, mine_row):
    """(name, why_lines, values). Ordered rules; first match wins."""
    pts_p = vals.get("points_percentile")
    gf_p = vals.get("gf_percentile")
    ga_p = vals.get("ga_percentile")
    seq = [r["outcome"] for r in results]
    lw = _longest_run(seq, {"W"})
    ll = _longest_run(seq, {"L"})
    one_goal = (sum(1 for r in results
                    if abs(r["gf"] - r["ga"]) == 1) / len(results)
                if results else None)
    v = {"points_percentile": pts_p, "gf_percentile": gf_p,
         "ga_percentile": ga_p, "longest_win": lw, "longest_loss": ll,
         "one_goal_share": round(one_goal, 3)
         if one_goal is not None else None, "trades": n_trades}
    why = []
    if pts_p is not None:
        why.append(f"Points percentile: {pts_p}")
    if gf_p is not None:
        why.append(f"Scoring percentile: {gf_p} · "
                   f"defending percentile: {ga_p}")
    if one_goal is not None:
        why.append(f"{one_goal:.0%} of games decided by one goal · "
                   f"best run W{lw}, worst L{ll}")
    if pts_p is None:
        return "Finding Itself", why + [
            "Not enough league data yet to name the identity."], v
    if pts_p >= 90 and (gf_p or 0) >= 75 and (ga_p or 0) >= 75:
        name = "The Juggernaut"
    elif (gf_p or 0) >= 75 and ga_p is not None and ga_p <= 40:
        name = "Glass Cannon"
    elif (ga_p or 0) >= 75 and gf_p is not None and gf_p <= 50:
        name = "The Wall"
    elif one_goal is not None and one_goal >= 0.45:
        name = "Cardiac Kids"
    elif lw >= 7 and ll >= 6:
        name = "Streaky Chaos"
    elif pts_p <= 25:
        name = "Rebuild in Progress"
    elif (gf_p or 0) >= 60 and (ga_p or 0) >= 60:
        name = "Balanced Contender"
    elif pts_p >= 60:
        name = "Quietly Dangerous"
    elif pts_p <= 40:
        name = "Finding Itself"
    else:
        name = "Middle of the Pack"
    if n_trades:
        why.append(f"{n_trades} trade(s) reshaped the roster")
    return name, why, v


def _snapshot_usable(snap):
    """Stored snapshot safe to replay: real cards, no 0-0-0 cover,
    no internal source text (pre-beta14 snapshots leaked field
    names onto cards -- those are rebuilt, never replayed)."""
    if not isinstance(snap, dict) or not snap.get("cards"):
        return False
    for card in snap["cards"]:
        if not isinstance(card, dict):
            return False
        if str(card.get("big", "")).strip() == "0-0-0":
            return False
        if _has_leak(card.get("source")) or _has_leak(card.get("big")):
            return False
        if any(_has_leak(line) for line in card.get("lines") or []):
            return False
    return True


def ensure_snapshot(game, year=None):
    """Snapshot for a completed season, else None (gated).

    Stored snapshot if usable, else build + persist into the
    archived season record (plain dict -> survives save/load)."""
    completed = completed_wrapped_years(game)
    if year is None:
        year = completed[0] if completed else None
    if not year or year not in completed:
        return None
    record = _archived_record(game, year)
    if record is not None and _snapshot_usable(record.get("wrapped")):
        return record["wrapped"]
    snap = build_wrapped(game, year)
    if snap is not None and record is not None:
        record["wrapped"] = snap
    return snap


def maybe_prompt_season_wrapped(main_window):
    """Season-end trigger: once per archived season, dismissible.

    Guarded: any failure is printed, never raised into Continue.
    Marks wrapped_seen on open AND on dismiss (once means once;
    replay lives in the menu/Almanac)."""
    try:
        game = getattr(main_window, "game", None)
        if game is None or user_team_of(game) is None:
            return False
        completed = completed_wrapped_years(game)
        if not completed:
            return False
        year = completed[0]
        record = _archived_record(game, year)
        if record is None or record.get("wrapped_seen"):
            return False
        if getattr(main_window, "_wrapped_prompt_open", False):
            return False
        snap = ensure_snapshot(game, year)
        if not snap or not snap.get("cards"):
            return False
        main_window._wrapped_prompt_open = True
        dlg = QDialog(main_window)
        dlg.setWindowTitle("Season Wrapped")
        lay = QVBoxLayout(dlg)
        head = QLabel(f"{snap['team']} — {snap['season_label']} "
                      f"Season Wrapped is ready.")
        head.setWordWrap(True)
        style_text(head, "text_strong", 15, 800)
        lay.addWidget(head)
        sub = QLabel(f"{len(snap['cards'])} cards from your real "
                     f"season. Replay any time from League → "
                     f"Season Wrapped, or the Almanac.")
        sub.setWordWrap(True)
        style_text(sub, "muted", 12)
        lay.addWidget(sub)
        row = QHBoxLayout()
        open_btn = QPushButton("Open Wrapped")
        open_btn.setObjectName("primary-btn")
        open_btn.setToolTip("Play the card sequence now.")
        later_btn = QPushButton("Later")
        later_btn.setToolTip("Dismiss — find it later in the League "
                             "menu or Almanac.")
        row.addWidget(open_btn)
        row.addWidget(later_btn)
        lay.addLayout(row)

        def _open():
            dlg.accept()
            main_window.show_screen("season_wrapped")

        def _done(_r=None):
            main_window._wrapped_prompt_open = False
        open_btn.clicked.connect(_open)
        later_btn.clicked.connect(dlg.reject)
        dlg.finished.connect(_done)
        dlg.open()  # non-modal: never blocks Continue
        # Beta13: mark seen only once the dialog is actually up --
        # a construction/open failure must not eat the one prompt.
        record["wrapped_seen"] = True
        return True
    except Exception as e:
        print(f"[season_wrapped] prompt failed: {e}")
        return False


# ----------------------------------------------------------------------
# card rendering / export (QPainter, deterministic)
# ----------------------------------------------------------------------

CARD_W, CARD_H = 1080, 1350  # 4:5 share card


def _font(px, weight=400):
    f = QFont("Segoe UI")
    f.setPixelSize(int(px))
    f.setWeight(QFont.Weight(weight))
    return f


def _wrap_height(painter, text, font, width):
    painter.setFont(font)
    fm = QFontMetrics(font)
    rect = fm.boundingRect(0, 0, int(width), 10000,
                           Qt.TextWordWrap, str(text))
    return rect.height()


def render_card(snapshot, card, width=CARD_W, height=CARD_H):
    """One card as a QPixmap in team colours. Pure paint: the same
    code feeds the on-screen canvas and the PNG export."""
    c = team_colors(snapshot.get("team", ""))
    pm = QPixmap(int(width), int(height))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = width / CARD_W
    # background: deep team colour -> near-black diagonal bands
    p.fillRect(pm.rect(), QColor(c["deep"]))
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(c["primary"]))
    p.drawRect(0, 0, width, int(150 * s))
    p.setBrush(QColor(c["secondary"]))
    p.drawRect(0, int(150 * s), width, int(14 * s))
    # giant watermark abbr
    p.setPen(QColor(255, 255, 255, 26))
    p.setFont(_font(430 * s, 900))
    p.drawText(pm.rect().adjusted(0, int(430 * s), 0, 0),
               Qt.AlignHCenter | Qt.AlignTop, snapshot.get("abbr", ""))
    # header
    p.setPen(QColor(c["on_primary"]))
    p.setFont(_font(44 * s, 900))
    p.drawText(int(56 * s), int(52 * s), int(width - 112 * s),
               int(56 * s), Qt.AlignLeft | Qt.AlignVCenter,
               f"{snapshot.get('abbr', '')}  SEASON WRAPPED")
    p.setFont(_font(36 * s, 700))
    p.drawText(int(56 * s), int(52 * s), int(width - 112 * s),
               int(56 * s), Qt.AlignRight | Qt.AlignVCenter,
               snapshot.get("season_label", ""))
    x, w = int(72 * s), int(width - 144 * s)
    y = int(228 * s)
    # kicker
    p.setPen(QColor(c["secondary"]))
    p.setFont(_font(38 * s, 800))
    p.drawText(x, y, w, int(50 * s), Qt.AlignLeft,
               str(card.get("kicker", "")).upper())
    y += int(66 * s)
    # headline (shrink to fit two lines)
    headline = str(card.get("headline", ""))
    size = 92
    while size > 44 and _wrap_height(p, headline, _font(size * s, 900),
                                     w) > 230 * s:
        size -= 8
    p.setPen(QColor("#ffffff"))
    p.setFont(_font(size * s, 900))
    hh = _wrap_height(p, headline, _font(size * s, 900), w)
    p.drawText(x, y, w, hh + int(10 * s), Qt.TextWordWrap, headline)
    y += hh + int(26 * s)
    if card.get("sub"):
        p.setPen(QColor(c["secondary"]))
        p.setFont(_font(40 * s, 700))
        p.drawText(x, y, w, int(52 * s), Qt.AlignLeft,
                   str(card["sub"]))
        y += int(66 * s)
    # big number
    big = str(card.get("big", ""))
    size = 188
    while size > 70:
        p.setFont(_font(size * s, 900))
        if QFontMetrics(p.font()).horizontalAdvance(big) <= w:
            break
        size -= 14
    p.setPen(QColor("#ffffff"))
    p.setFont(_font(size * s, 900))
    bh = int(size * 1.18 * s)
    p.drawText(x, y, w, bh, Qt.AlignLeft | Qt.AlignVCenter, big)
    y += bh + int(34 * s)
    # accent rule
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(c["secondary"]))
    p.drawRect(x, y, int(180 * s), int(10 * s))
    y += int(44 * s)
    # body lines
    for line in card.get("lines") or []:
        lh = _wrap_height(p, line, _font(42 * s, 500), w)
        if y + lh > height - int(165 * s):
            break
        p.setPen(QColor("#e8edf5"))
        p.setFont(_font(42 * s, 500))
        p.drawText(x, y, w, lh + int(6 * s), Qt.TextWordWrap,
                   str(line))
        y += lh + int(24 * s)
    # footer: provenance + brand
    p.setPen(QColor(255, 255, 255, 165))
    p.setFont(_font(27 * s, 400))
    src = str(card.get("source", ""))
    if _has_leak(src):
        src = "Regular-season results and final standings."
    sh = _wrap_height(p, src, _font(27 * s, 400), w)
    p.drawText(x, height - int(64 * s) - sh, w, sh + int(6 * s),
               Qt.TextWordWrap, src)
    p.setPen(QColor(255, 255, 255, 200))
    p.setFont(_font(30 * s, 800))
    p.drawPixmap(x, height - int(56 * s), brand_pixmap(NAME, 32 * s))
    cards = snapshot.get("cards") or []
    if card in cards:
        p.drawText(x, height - int(58 * s), w, int(40 * s),
                   Qt.AlignRight,
                   f"{cards.index(card) + 1} / {len(cards)}")
    p.end()
    return pm


def export_dir():
    for base in ("Pictures", "Documents"):
        path = os.path.join(os.path.expanduser("~"), base,
                            "Puck Dynasty", "Season Wrapped")
        try:
            os.makedirs(path, exist_ok=True)
            return path
        except OSError:
            continue
    path = os.path.join(os.path.expanduser("~"),
                        "PuckDynastySeasonWrapped")
    os.makedirs(path, exist_ok=True)
    return path


def _slug(text):
    return re.sub(r"[^A-Za-z0-9]+", "_", str(text)).strip("_") or "card"


def export_card_png(snapshot, index, directory=None):
    directory = directory or export_dir()
    os.makedirs(directory, exist_ok=True)
    card = snapshot["cards"][index]
    name = (f"{_slug(snapshot['team'])}_{snapshot['year']}_wrapped_"
            f"{index + 1:02d}_{_slug(card['id'])}.png")
    path = os.path.join(directory, name)
    if not render_card(snapshot, card).save(path, "PNG"):
        raise OSError(f"could not write {path}")
    return path


def export_strip_png(snapshot, directory=None):
    directory = directory or export_dir()
    os.makedirs(directory, exist_ok=True)
    cards = snapshot["cards"]
    cw, ch, gap = 540, 675, 24
    strip = QPixmap(len(cards) * cw + (len(cards) + 1) * gap,
                    ch + 2 * gap)
    strip.fill(QColor("#0a0e17"))
    p = QPainter(strip)
    for i, card in enumerate(cards):
        pm = render_card(snapshot, card, cw, ch)
        p.drawPixmap(gap + i * (cw + gap), gap, pm)
    p.end()
    name = (f"{_slug(snapshot['team'])}_{snapshot['year']}_wrapped_"
            f"strip.png")
    path = os.path.join(directory, name)
    if not strip.save(path, "PNG"):
        raise OSError(f"could not write {path}")
    return path


# ----------------------------------------------------------------------
# screen
# ----------------------------------------------------------------------

class _CardCanvas(QWidget):
    """Paints the current card pixmap, squashing horizontally during
    the flip animation (flip: -1..1, |flip| = visible width share)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pm = None
        self._flip = 1.0
        self.setMinimumSize(360, 450)

    def set_pixmap(self, pm):
        self._pm = pm
        self.update()

    def get_flip(self):
        return self._flip

    def set_flip(self, v):
        self._flip = float(v)
        self.update()

    from PySide6.QtCore import Property
    flip = Property(float, get_flip, set_flip)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        if self._pm is None:
            p.setPen(QColor(TOKENS["muted"]))
            p.setFont(_font(18, 600))
            p.drawText(self.rect(), Qt.AlignCenter,
                       "Season Wrapped unlocks at the end of "
                       "the season.")
            p.end()
            return
        # fit 4:5 inside the canvas
        h = self.height()
        w = int(h * 0.8)
        if w > self.width():
            w = self.width()
            h = int(w / 0.8)
        fw = max(2, int(w * abs(self._flip)))
        x = (self.width() - fw) // 2
        y = (self.height() - h) // 2
        p.drawPixmap(x, y, fw, h, self._pm)
        p.end()


class SeasonWrappedScreen(BaseScreen):
    title = "Season Wrapped"

    def _build_body(self):
        self._snapshot = None
        self._index = 0
        self._playing = True
        self._anim = None
        self._pending_index = None

        top = QHBoxLayout()
        top.setSpacing(8)
        season_lab = QLabel("Season")
        season_lab.setObjectName("caption")
        top.addWidget(season_lab)
        self.season_combo = QComboBox()
        self.season_combo.setToolTip(
            "Completed seasons only — Wrapped unlocks at the end "
            "of the season, then replays here and in the Almanac.")
        self.season_combo.currentIndexChanged.connect(
            lambda _i: self._load_selected())
        top.addWidget(self.season_combo)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        style_text(self.note, "muted", 12)
        top.addWidget(self.note, 1)
        self._layout.addLayout(top)

        self.canvas = _CardCanvas()
        self._layout.addWidget(self.canvas, 1)
        self._locked_host = QVBoxLayout()
        self._layout.addLayout(self._locked_host)

        self.dots_row = QHBoxLayout()
        self.dots_row.setAlignment(Qt.AlignCenter)
        self._layout.addLayout(self.dots_row)

        controls = QHBoxLayout()
        controls.setAlignment(Qt.AlignCenter)
        self.prev_btn = QPushButton("◀ Prev")
        self.prev_btn.setToolTip("Previous card (Left arrow).")
        self.prev_btn.clicked.connect(lambda: self._step(-1))
        self.play_btn = QPushButton("❚❚ Pause")
        self.play_btn.setToolTip(
            "Pause or resume auto-advance (Space).")
        self.play_btn.clicked.connect(self._toggle_play)
        self.next_btn = QPushButton("Next ▶")
        self.next_btn.setToolTip("Next card (Right arrow).")
        self.next_btn.clicked.connect(lambda: self._step(1))
        self.export_btn = QPushButton("Export card PNG")
        self.export_btn.setObjectName("primary-btn")
        self.export_btn.setToolTip(
            "Save this card as a PNG in your Pictures folder.")
        self.export_btn.clicked.connect(self._export_card)
        self.strip_btn = QPushButton("Export full strip")
        self.strip_btn.setToolTip(
            "Save every card side by side as one PNG.")
        self.strip_btn.clicked.connect(self._export_strip)
        for b in (self.prev_btn, self.play_btn, self.next_btn,
                  self.export_btn, self.strip_btn):
            controls.addWidget(b)
        self._layout.addLayout(controls)

        share = QHBoxLayout()
        self.share_label = QLabel(
            "Share = export a PNG, then send the file. "
            "The saved path will appear here.")
        self.share_label.setWordWrap(True)
        style_text(self.share_label, "muted", 12)
        share.addWidget(self.share_label, 1)
        self.copy_btn = QPushButton("Copy path")
        self.copy_btn.setToolTip("Copy the last exported file path.")
        self.copy_btn.setEnabled(False)
        self.copy_btn.clicked.connect(self._copy_path)
        share.addWidget(self.copy_btn)
        self._layout.addLayout(share)
        self._last_export = ""

        self._timer = QTimer(self)
        self._timer.setInterval(4500)
        self._timer.timeout.connect(lambda: self._step(1, auto=True))
        self.setFocusPolicy(Qt.StrongFocus)

    # -- data ---------------------------------------------------------
    def refresh(self):
        # Beta14 gating: completed seasons only, newest first. No
        # in-progress entry, no preview -- preseason/in-season the
        # screen is locked until a season has actually ended.
        years = completed_wrapped_years(self.game)
        current = self.season_combo.currentData()
        self.season_combo.blockSignals(True)
        self.season_combo.clear()
        for y in years:
            self.season_combo.addItem(season_label(y), y)
        pick = current if current in years else (
            years[0] if years else None)
        if pick in years:
            self.season_combo.setCurrentIndex(years.index(pick))
        self.season_combo.blockSignals(False)
        self.season_combo.setEnabled(bool(years))
        if years:
            self._load_selected()
        else:
            self._snapshot = None
            self._timer.stop()
            self.canvas.set_pixmap(None)
            self.canvas.hide()
            self.note.setText(
                "Season Wrapped unlocks at the end of the season. "
                "Finish the season and your cards will be here — "
                "past seasons replay from the Almanac.")
            self._render_locked()
            self._sync_controls()

    def _render_locked(self):
        """Locked != void: the season so far + what the cards will
        be built from. No preview cards, no invented numbers."""
        from .base import (clear_layout, empty_state_panels,
                           last_season_line, user_team)
        clear_layout(self._locked_host)
        team = user_team(self.game)
        roster = list(getattr(team, "roster", None) or []) if team else []
        w = int(getattr(team, "wins", 0) or 0)
        l = int(getattr(team, "losses", 0) or 0)
        otl = int(getattr(team, "ot_losses", 0) or 0)
        gp = w + l + otl

        def _pts(p):
            st = getattr(p, "stats", None)
            return int(getattr(st, "goals", 0) or 0) + \
                int(getattr(st, "assists", 0) or 0)
        scorers = sorted([p for p in roster if _pts(p) > 0],
                         key=_pts, reverse=True)[:5]
        if scorers:
            story_rows = [(getattr(p, "full_name", "?"),
                           f"{_pts(p)} pts so far") for p in scorers]
            story_title = "Writing the story so far"
        else:
            ls_rows = []
            for p in roster:
                ls = last_season_line(p)
                pos = str(getattr(getattr(p, "primary_position", None),
                                  "value", "") or "")
                if ls and pos != "G":
                    ls_rows.append((ls["pts"], p, ls))
            ls_rows.sort(key=lambda x: -x[0])
            story_rows = [(getattr(p, "full_name", "?"),
                           f"LS {ls['g']}G {ls['a']}A · {pts} PTS")
                          for pts, p, ls in ls_rows[:8]] or \
                [("No prior season on file", "story starts game one")]
            story_title = "Last season's headliners (LS)"
        letters = [p for p in roster
                   if str(getattr(p, "captaincy", "") or "")
                   in ("C", "A")]
        hurt = [p for p in roster if getattr(p, "is_injured", False)]
        club_rows = [
            ("Club", getattr(team, "team_name", "—") or "—"),
            ("Record", f"{w}-{l}-{otl}" if gp else "no games yet"),
            ("Games played", str(gp)),
            ("Points", str(2 * w + otl + getattr(team, "bonus_points", 0))
             if gp else "—"),
            ("Letters", ", ".join(
                f"{getattr(p, 'full_name', '?')} ({p.captaincy})"
                for p in letters) or "none named yet"),
            ("Unavailable", ", ".join(
                getattr(p, "full_name", "?") for p in hurt[:3])
             or "everyone healthy"),
            ("Cards at season's end",
             "record · top scorer · breakout · best/worst night · "
             "trade desk"),
            ("Unlock", "finish the season — cards build from the "
                       "archived record, never a preview"),
        ]
        self._locked_host.addWidget(empty_state_panels(
            self.game,
            "Your Wrapped is being written by the season itself:",
            panels=[("The season so far", club_rows),
                    (story_title, story_rows)]))

    def set_year(self, year):
        """Almanac replay hook: jump to a completed season's Wrapped.

        A year that is not completed/archived is refused -- the
        screen stays on (or returns to) its locked/completed state."""
        if not is_wrapped_year(self.game, year):
            self.refresh()
            return
        idx = self.season_combo.findData(year)
        if idx >= 0:
            if self.season_combo.currentIndex() == idx:
                self._load_selected()
            else:
                self.season_combo.setCurrentIndex(idx)
        else:
            self.refresh()
            idx = self.season_combo.findData(year)
            if idx >= 0:
                self.season_combo.setCurrentIndex(idx)

    def _reset_share_if_changed(self):
        """Screenshot/export leakage guard: an exported path from a
        previous season/career must not present as this season's
        share (Copy Path would copy the wrong file). Same
        team+season keeps the path across navigation."""
        snap = self._snapshot or {}
        key = (snap.get("team"), snap.get("year"))
        if key != getattr(self, "_share_key", None):
            self._share_key = key
            self._last_export = ""
            self.copy_btn.setEnabled(False)
            self.share_label.setText(
                "Share = export a PNG, then send the file. "
                "The saved path will appear here.")

    def _load_selected(self):
        year = self.season_combo.currentData()
        if year is None or not is_wrapped_year(self.game, year):
            self._snapshot = None
            self.canvas.set_pixmap(None)
            self._sync_controls()
            return
        self.canvas.show()
        from .base import clear_layout as _cl
        _cl(self._locked_host)
        self._snapshot = ensure_snapshot(self.game, year)
        self._reset_share_if_changed()
        self._index = 0
        if self._snapshot:
            self.note.setText(
                f"{self._snapshot['team']} · "
                f"{self._snapshot['season_label']} · completed "
                f"season · {len(self._snapshot['cards'])} cards")
        self._show_card(animate=False)
        self._restart_timer()

    # -- playback -------------------------------------------------------
    def _show_card(self, animate=True):
        snap = self._snapshot
        if not snap or not snap.get("cards"):
            self.canvas.set_pixmap(None)
            self._sync_controls()
            return
        self._index = max(0, min(self._index, len(snap["cards"]) - 1))
        pm = render_card(snap, snap["cards"][self._index])
        if animate:
            self._flip_to(pm)
        else:
            # Cancel any in-flight flip: its finished/tick handlers
            # hold the previous card's pixmap and would swap it back
            # in over the new season's card (screenshot leakage).
            if self._anim is not None:
                self._anim.stop()
                self._anim = None
            self.canvas.set_flip(1.0)
            self.canvas.set_pixmap(pm)
        self._sync_controls()

    def _flip_to(self, pm):
        if self._anim is not None:
            self._anim.stop()
        anim = QPropertyAnimation(self.canvas, b"flip", self)
        from native_ui import skin
        anim.setDuration({"slow": 700, "off": 1}.get(
            skin.active()["motion"], 340))
        anim.setEasingCurve(QEasingCurve.InOutQuad)
        anim.setKeyValueAt(0.0, 1.0)
        anim.setKeyValueAt(0.5, 0.02)
        anim.setKeyValueAt(1.0, 1.0)
        swapped = [False]

        def _tick(v):
            if v <= 0.05 and not swapped[0]:
                swapped[0] = True
                self.canvas.set_pixmap(pm)
        anim.valueChanged.connect(_tick)
        anim.finished.connect(lambda: self.canvas.set_pixmap(pm))
        self._anim = anim
        anim.start()

    def _step(self, delta, auto=False):
        snap = self._snapshot
        if not snap or not snap.get("cards"):
            return
        n = len(snap["cards"])
        if auto and self._index >= n - 1:
            self._playing = False
            self._timer.stop()
            self._sync_controls()
            return
        self._index = (self._index + delta) % n
        self._show_card(animate=True)
        if not auto:
            self._restart_timer()

    def _toggle_play(self):
        self._playing = not self._playing
        if self._playing and self._snapshot and \
                self._index >= len(self._snapshot["cards"]) - 1:
            self._index = 0
            self._show_card(animate=True)
        self._restart_timer()
        self._sync_controls()

    def _restart_timer(self):
        if self._playing and self._snapshot:
            self._timer.start()
        else:
            self._timer.stop()

    def _sync_controls(self):
        snap = self._snapshot
        has = bool(snap and snap.get("cards"))
        for b in (self.prev_btn, self.next_btn, self.play_btn,
                  self.export_btn, self.strip_btn):
            b.setEnabled(has)
        self.play_btn.setText("❚❚ Pause" if self._playing
                              else "▶ Play")
        # progress dots
        while self.dots_row.count():
            item = self.dots_row.takeAt(0)
            w = item.widget() if item is not None else None
            if w is not None:
                w.hide()  # film-review: visible orphan becomes white top-level window
                w.setParent(None)
                w.deleteLater()
        if has:
            c = team_colors(snap["team"])
            for i, card in enumerate(snap["cards"]):
                dot = QPushButton("●")
                dot.setFlat(True)
                dot.setFixedSize(30, 30)
                dot.setToolTip(card.get("kicker", f"Card {i + 1}"))
                style_text(dot, c["secondary"] if i == self._index
                           else "faint", 20 if i == self._index else 13,
                           800,
                           extra="background:transparent;border:none;")
                dot.clicked.connect(
                    lambda _c=False, i=i: self._jump(i))
                self.dots_row.addWidget(dot)

    def _jump(self, index):
        self._index = index
        self._show_card(animate=True)
        self._restart_timer()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Right:
            self._step(1)
        elif event.key() == Qt.Key_Left:
            self._step(-1)
        elif event.key() in (Qt.Key_Space, Qt.Key_P):
            self._toggle_play()
        else:
            super().keyPressEvent(event)

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self._restart_timer()

    # -- export / share ---------------------------------------------------
    def _export_card(self):
        if not self._snapshot:
            return
        try:
            path = export_card_png(self._snapshot, self._index)
        except Exception as e:
            self.share_label.setText(f"Export failed: {e}")
            return
        self._last_export = path
        self.copy_btn.setEnabled(True)
        self.share_label.setText(f"Saved card PNG: {path}")

    def _export_strip(self):
        if not self._snapshot:
            return
        try:
            path = export_strip_png(self._snapshot)
        except Exception as e:
            self.share_label.setText(f"Export failed: {e}")
            return
        self._last_export = path
        self.copy_btn.setEnabled(True)
        self.share_label.setText(f"Saved full strip PNG: {path}")

    def _copy_path(self):
        if self._last_export:
            QApplication.clipboard().setText(self._last_export)
            self.share_label.setText(
                f"Copied to clipboard: {self._last_export}")
