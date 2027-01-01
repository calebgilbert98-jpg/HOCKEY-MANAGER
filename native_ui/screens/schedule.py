"""Schedule screen: full season schedule (fixtures & results).

Ported from web_ui/screens/schedule.py (/api/schedule_full) +
web_ui/static/js/schedule.js. Two tabs (My Team / League), month filter,
sortable columns, per-game actions computed in code:

- played          -> Box Score dialog
- today's user game -> Watch + Quick
- past, unplayed  -> Simulate (confirm-gated, records the result)
- future          -> dash
"""
from datetime import date, datetime

from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QPushButton, QComboBox, QTableWidget,
    QTableWidgetItem, QHeaderView, QMessageBox, QWidget, QLineEdit,
    QVBoxLayout, QFrame, QSizePolicy,
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from native_ui.skin import QColor

from .base import (BaseScreen, dispose_widget, make_tiles,
                   empty_state_panels, designed_empty_state,
                   team_icon)
from native_ui.theme import TOKENS, style_text
from native_ui.team_colors import colors as _team_colors
from ..dialogs.boxscore import BoxscoreDialog
from ..dialogs.daily_results import DailyResultsDialog
from native_ui.safe import safe_call
from native_ui.dialogs import modal


# ----------------------------------------------------------------------
# Game-data helpers (ported from web_ui/screens/schedule.py, Flask removed)
# ----------------------------------------------------------------------

def _resolve_gm(game):
    return getattr(game, "game_manager", None) or game


def _team_name(t):
    if isinstance(t, str):
        return t
    return safe_call(lambda: getattr(t, "team_name", str(t)), "?",
                       context="schedule/team_name") or "?"


def _abbr(name):
    try:
        from native_ui.utils import TEAM_ABBR
        hit = TEAM_ABBR.get(name)
        if hit:
            return hit
    except Exception:
        pass
    try:
        return "".join(w[0] for w in str(name).split()[:2]).upper() or "?"
    except Exception:
        return "?"


def _iso(d):
    try:
        if isinstance(d, datetime):
            return d.date().isoformat()
        if isinstance(d, date):
            return d.isoformat()
        s = str(d or "")[:10]
        return date.fromisoformat(s).isoformat()
    except Exception:
        return None


def _date_key(value):
    try:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if isinstance(value, str):
            return datetime.strptime(value, "%Y-%m-%d").date()
    except (ValueError, AttributeError, TypeError):
        pass
    return None


def _results_by_date(game):
    try:
        idx = getattr(game, "_results_by_date_index", None)
        if callable(idx):
            return idx() or {}
    except Exception:
        pass
    by_date = {}
    results = safe_call(lambda: list(getattr(game, "game_results", None) or []),
                        [], context="schedule/results_by_date") or []
    for r in results:
        try:
            k = _date_key(r.get("date"))
            if k is not None:
                by_date.setdefault(k, []).append(r)
        except Exception:
            continue
    return by_date


def _match_result(results, home_name, away_name):
    for r in results or []:
        try:
            if _team_name(r.get("home_team")) == home_name and \
                    _team_name(r.get("away_team")) == away_name:
                return r
        except Exception:
            continue
    return None


def _entry_preseason(entry, game_date=None):
    """Actual preseason flag for a schedule entry (S1 fix).

    Dict entries carry it; tuple entries may carry it in a trailing
    dict; otherwise infer like GameManager does (September games are
    preseason exhibitions). Hardcoding False here flushed watched /
    quick-simmed preseason stats into season lines."""
    try:
        if isinstance(entry, dict):
            if "preseason" in entry:
                return bool(entry.get("preseason"))
            if entry.get("league", "NHL") != "NHL":
                return False            # those seasons start in September
            game_date = game_date or entry.get("date")
        elif isinstance(entry, tuple):
            for extra in entry[3:]:
                if isinstance(extra, dict) and "preseason" in extra:
                    return bool(extra["preseason"])
            game_date = game_date or (entry[0] if entry else None)
        key = _date_key(game_date)
        return bool(key is not None and key.month == 9)
    except Exception:
        return False


def _schedule_entries(game):
    """Normalized schedule entries (tuple or dict formats)."""
    gm = _resolve_gm(game)
    league = safe_call(lambda: getattr(gm, "league", None),
                       context="schedule/schedule_entries") or \
        safe_call(lambda: getattr(game, "league", None),
                  context="schedule/schedule_entries")
    sched = safe_call(lambda: list(getattr(league, "schedule", None) or []), [],
                      context="schedule/schedule_entries") or []
    from managed_leagues import fixture_code
    code = fixture_code(getattr(gm, "user_team", None))
    for item in sched:
        try:
            if isinstance(item, tuple) and len(item) >= 3:
                if len(item) >= 2 and item[1] == "NHL_EVENT":
                    continue
                yield {"date": item[0], "home_team": item[1],
                       "away_team": item[2], "event_type": "GAME",
                       "preseason": _entry_preseason(item)}
            elif isinstance(item, dict):
                if item.get("event_type") == "NHL_EVENT":
                    continue
                if item.get("league", "NHL") != code:
                    continue
                yield item
        except Exception:
            continue


def _game_played_state(entry, game, by_date):
    """(played, home_score, away_score, overtime, shootout)."""
    try:
        hs = entry.get("home_score")
        aws = entry.get("away_score")
        if hs is not None and aws is not None:
            return (True, int(hs), int(aws), bool(entry.get("overtime")),
                    bool(entry.get("shootout")))
    except Exception:
        pass
    try:
        key = _date_key(entry.get("date"))
        home = _team_name(entry.get("home_team"))
        away = _team_name(entry.get("away_team"))
        r = _match_result((by_date or {}).get(key, []), home, away)
        if r is not None:
            return (True, int(r.get("home_score", 0) or 0),
                    int(r.get("away_score", 0) or 0),
                    bool(r.get("overtime")), bool(r.get("shootout")))
    except Exception:
        pass
    return False, None, None, False, False


def _load_games(game):
    """Full season schedule: past + future, with scores. Never raises."""
    gm = _resolve_gm(game)
    user_team = safe_call(lambda: getattr(gm, "user_team", None),
                          context="schedule/load_games") or \
        safe_call(lambda: getattr(game, "user_team", None),
                  context="schedule/load_games")
    my_name = safe_call(lambda: getattr(user_team, "team_name", ""), "",
                        context="schedule/load_games") or ""
    today = safe_call(lambda: getattr(gm, "current_date", None),
                      context="schedule/load_games") or \
        safe_call(lambda: getattr(game, "current_date", None),
                  context="schedule/load_games")
    today_key = _date_key(today)
    by_date = _results_by_date(game)

    games, months = [], []
    seen_months = set()
    # Beta9 perf: 1,344 entries x (date parse + 3 strftime + team
    # name/abbr lookups) per refresh. ~177 distinct dates and 32
    # teams: memoise the formatting/lookups within the pass (exact
    # same strings), and resolve played state from the already-
    # computed key/home/away instead of re-deriving them.
    _fmt_cache = {}
    _name_cache = {}
    _abbr_cache = {}

    def _fmt(key):
        hit = _fmt_cache.get(key)
        if hit is None:
            hit = (key.isoformat(), key.strftime("%a %b %d"),
                   key.strftime("%Y-%m"), key.strftime("%B %Y"))
            _fmt_cache[key] = hit
        return hit

    def _name(t):
        k = t if isinstance(t, str) else id(t)
        hit = _name_cache.get(k)
        if hit is None:
            hit = _name_cache[k] = _team_name(t)
        return hit

    def _abbr_c(name):
        hit = _abbr_cache.get(name)
        if hit is None:
            hit = _abbr_cache[name] = _abbr(name)
        return hit

    for entry in _schedule_entries(game):
        try:
            gd = entry.get("date")
            key = _date_key(gd)
            home = _name(entry.get("home_team"))
            away = _name(entry.get("away_team"))
            if not home or not away or home == "?" or away == "?":
                continue
            # _game_played_state inlined with precomputed key/names
            hs0, aws0 = entry.get("home_score"), entry.get("away_score")
            played = None
            if hs0 is not None and aws0 is not None:
                try:
                    played, hs, aws, ot, so = (
                        True, int(hs0), int(aws0),
                        bool(entry.get("overtime")),
                        bool(entry.get("shootout")))
                except (TypeError, ValueError):
                    played = None
            if played is None:
                r = _match_result(by_date.get(key, []), home, away) \
                    if key is not None else None
                if r is not None:
                    played = True
                    hs = int(r.get("home_score", 0) or 0)
                    aws = int(r.get("away_score", 0) or 0)
                    ot = bool(r.get("overtime"))
                    so = bool(r.get("shootout"))
                else:
                    played, hs, aws, ot, so = False, None, None, False, False
            if key is not None:
                iso, date_label, month_key, month_label = _fmt(key)
                if month_label not in seen_months:
                    seen_months.add(month_label)
                    months.append({"label": month_label, "key": month_key})
            else:
                iso, date_label, month_key, month_label = \
                    _iso(gd), str(gd or ""), "", ""
            is_today = key is not None and today_key is not None and key == today_key
            is_past = key is not None and today_key is not None and key < today_key
            games.append({
                "date_iso": iso,
                "date_label": date_label,
                "month": month_key,
                "month_label": month_label,
                "home": home,
                "away": away,
                "home_abbr": _abbr_c(home),
                "away_abbr": _abbr_c(away),
                "played": played,
                "home_score": hs,
                "away_score": aws,
                "status": "Final" if played else ("Today" if is_today else "Scheduled"),
                "overtime": ot,
                "shootout": so,
                # _entry_preseason, not raw get: September dict entries
                # without the stamp are still exhibitions (the raw
                # read labelled them regular-season games).
                "preseason": _entry_preseason(entry, key),
                "playoff": bool(entry.get("playoff")),
                "is_user": my_name in (home, away),
                "is_today": is_today,
                "is_past": is_past,
            })
        except Exception:
            continue
    games.sort(key=lambda g: (g["date_iso"] is None, g["date_iso"] or ""))
    _enrich_games(game, games, my_name, today_key)
    return {"user_team": my_name, "months": months, "games": games,
            "today": today_key.isoformat() if today_key else ""}


def _enrich_games(game, games, my_name, today_key):
    """Lane H: records/pts/streak per club, rest days (B2B), result
    from the user club's perspective, human status text. Mutates the
    sorted game dicts in place; never raises."""
    info = {}
    try:
        gm = _resolve_gm(game)
        league = safe_call(lambda: getattr(gm, "league", None),
                           context="schedule/enrich") or \
            safe_call(lambda: getattr(game, "league", None),
                      context="schedule/enrich")
        for t in safe_call(lambda: list(getattr(league, "teams", None)
                                        or []), [],
                           context="schedule/enrich") or []:
            try:
                w = int(getattr(t, "wins", 0) or 0)
                l = int(getattr(t, "losses", 0) or 0)
                otl = int(getattr(t, "ot_losses", 0)
                          or getattr(t, "otl", 0) or 0)
                info[_team_name(t)] = {
                    "rec": f"{w}-{l}-{otl}", "pts": 2 * w + otl
                    + getattr(t, "bonus_points", 0),
                    "gp": w + l + otl,
                    "streak": str(getattr(t, "streak", "") or ""),
                    "division": str(getattr(t, "division", "") or ""),
                }
            except Exception:
                continue
    except Exception:
        pass
    last = {}
    for g in games:
        try:
            key = _date_key(g.get("date_iso"))
            for side in ("home", "away"):
                ti = info.get(g[side], {})
                g[f"{side}_rec"] = ti.get("rec", "")
                g[f"{side}_pts"] = ti.get("pts", 0)
                g[f"{side}_streak"] = ti.get("streak", "")
                g[f"{side}_division"] = ti.get("division", "")
                prev = last.get(g[side])
                g[f"{side}_rest"] = ((key - prev).days - 1
                                     if key and prev else None)
            if key:
                last[g["home"]] = key
                last[g["away"]] = key
            g["days_until"] = ((key - today_key).days
                               if key and today_key else None)
            # result: W/L/OTL for the user club, winner abbr otherwise
            g["result"] = ""
            if g["played"]:
                hs, aws = g["home_score"], g["away_score"]
                winner = g["home"] if hs > aws else g["away"]
                if g["is_user"]:
                    if winner == my_name:
                        g["result"] = "W"
                    elif (g["overtime"] or g["shootout"]) \
                            and not g["playoff"]:
                        g["result"] = "OTL"
                    else:
                        g["result"] = "L"
                else:
                    g["result"] = _abbr(winner)
            # human status (was "Scheduled · Pre" x25, tester defect 12)
            du = g["days_until"]
            if g["played"]:
                g["status_text"] = "Final" + (" · Pre" if g["preseason"]
                                              else " · Playoffs"
                                              if g["playoff"] else "")
            elif du is not None and du < 0:
                g["status_text"] = "Missed"
            elif du == 0:
                g["status_text"] = "Today"
            elif g["preseason"]:
                g["status_text"] = "Preseason"
            elif du == 1:
                g["status_text"] = "Tomorrow"
            elif du is not None:
                g["status_text"] = f"In {du}d"
            else:
                g["status_text"] = "Upcoming"
        except Exception:
            continue


def _sim_missed_game(game, date_iso, home_name, away_name):
    """Play one of your own past games that never was. Returns "" or what
    went wrong. The schedule is stamped as soon as the game is over, so an
    error later on can never let it be played twice."""
    resolved = _validate_missed_game(game, date_iso, home_name, away_name)
    if resolved is None:
        return "Only games before today can be played from here."
    gm, league, gdate = resolved
    if getattr(getattr(gm, "user_team", None), "team_name", None) not in (
            home_name, away_name):
        return "That game belongs to two other clubs."
    found = _find_missed_entry(game, league, gdate, home_name, away_name)
    if found is None:
        return "That game has already been played."
    entry, home_team, away_team = found
    preseason = _entry_preseason(entry, gdate)
    sim, winner, loser, scores, events, notable, went_ot, went_so = \
        _run_missed_sim(gm, gdate, home_team, away_team,
                        preseason=preseason)
    if isinstance(entry, dict):
        entry["home_score"], entry["away_score"] = scores
    _record_missed_result(game, gm, gdate, home_team, away_team, sim,
                          winner, loser, scores, events, notable,
                          went_ot, went_so, preseason=preseason)
    _finalize_missed_game(game, gm, gdate, entry, sim,
                          home_name, away_name, scores)
    return ""


def _validate_missed_game(game, date_iso, home_name, away_name):
    """Resolve gm/league/dates and enforce the past-date rule.
    
    Extracted phase of _sim_missed_game. Returns (gm, league, gdate),
    or None when this is not a simmable missed game.
    """
    gm = _resolve_gm(game)
    league = safe_call(lambda: getattr(gm, "league", None),
                       context="schedule/sim_missed_game") or \
        safe_call(lambda: getattr(game, "league", None),
                  context="schedule/sim_missed_game")
    if league is None or not date_iso or not home_name or not away_name:
        return None
    try:
        gdate = date.fromisoformat(str(date_iso)[:10])
    except Exception:
        return None
    today = safe_call(lambda: getattr(gm, "current_date", None),
                      context="schedule/sim_missed_game") or \
        safe_call(lambda: getattr(game, "current_date", None),
                  context="schedule/sim_missed_game")
    try:
        today_key = today.date() if hasattr(today, "date") else today
    except Exception:
        today_key = today
    # Today/future games belong to the season sim.
    if not isinstance(gdate, date) or not isinstance(today_key, date):
        return None
    if gdate >= today_key:
        return None
    return gm, league, gdate


def _find_missed_entry(game, league, gdate, home_name, away_name):
    """Locate the unplayed schedule entry and resolve the team objects.
    
    Extracted phase of _sim_missed_game. Returns (entry, home_team,
    away_team), or None when there is nothing simmable.
    """
    # Find the scheduled entry and make sure it was never played.
    sched = safe_call(lambda: list(getattr(league, "schedule", None) or []),
                  [], context="schedule/sim_missed_game") or []
    entry = None
    for item in sched:
        try:
            if isinstance(item, tuple):
                if len(item) >= 3 and item[1] != "NHL_EVENT" and \
                        _team_name(item[1]) == home_name and \
                        _team_name(item[2]) == away_name:
                    gd = item[0].date() if hasattr(item[0], "date") \
                        else item[0]
                    if gd == gdate:
                        entry = item
                        break
            elif isinstance(item, dict):
                if _team_name(item.get("home_team")) == home_name and \
                        _team_name(item.get("away_team")) == away_name:
                    gd = item.get("date")
                    gd = gd.date() if hasattr(gd, "date") else gd
                    if gd == gdate and item.get("home_score") is None:
                        entry = item
                        break
        except Exception:
            continue
    if entry is None:
        return None
    # Never double-record.
    try:
        idx = getattr(game, "_results_by_date_index", None)
        existing = list(idx().get(gdate, [])) if callable(idx) else []
        for r in existing:
            if _team_name(r.get("home_team")) == home_name and \
                    _team_name(r.get("away_team")) == away_name:
                return None
    except Exception:
        pass
    teams = safe_call(lambda: list(getattr(league, "teams", None) or []),
                      [], context="schedule/sim_missed_game") or []
    home_team = next((t for t in teams
                      if _team_name(t) == home_name), None)
    away_team = next((t for t in teams
                      if _team_name(t) == away_name), None)
    if home_team is None or away_team is None:
        return None
    return entry, home_team, away_team


def _run_missed_sim(gm, gdate, home_team, away_team, preseason=False):
    """Run the grudge-week pre-game hook and the GameSim.
    
    Extracted phase of _sim_missed_game. Returns (sim, winner, loser,
    scores, events, notable, went_ot, went_so); scores is the
    (home_score, away_score) tuple.
    """
    # Grudge-week presentation (canonical day-sim order: pre-game).
    # Never raises; no-ops when the matchup has no feud history.
    try:
        _gmkt = getattr(gm, "_grudge_week_market", None)
        if callable(_gmkt):
            _gmkt(gdate, home_team, away_team)
    except Exception:
        pass
    # NOT a watched game: this is the headless "Simulate Game"
    # missed-game path, so bulk GameSim (day-sim parity) is correct
    # here. Watched games route to SpatialHockeySim via watch.py
    # (lane I entry-point audit).
    from simulation import GameSim
    sim = GameSim(home_team, away_team, preseason=bool(preseason),
                  rivalries=getattr(getattr(gm, "league", None),
                                    "rivalries", None))
    if hasattr(gm, "_pick_goalies"):
        gm._pick_goalies(sim)
    winner, loser, scores, events, notable = sim.run()
    home_score = int(scores[0] or 0)
    away_score = int(scores[1] or 0)
    notable = list(notable or [])
    from game_manager import engine_ot_flags
    went_ot, went_so = engine_ot_flags(sim, notable)
    return (sim, winner, loser, (home_score, away_score), events, notable,
            went_ot, went_so)


def _record_missed_result(game, gm, gdate, home_team, away_team, sim, winner, loser, scores, events, notable, went_ot, went_so, preseason=False):
    """GP credit + narrative hooks, then the canonical result call (extracted phase)."""
    home_score, away_score = scores
    # Career NHL GP credit -- the day-sim path credits every rostered
    # player on both clubs for each completed game (waiver exemption
    # input). GameSim.run() already flushed player season stats
    # (goals/assists/shots/saves/...) so nothing else is derived.
    try:
        _credit = getattr(gm, "_credit_nhl_games_played", None)
        if callable(_credit):
            _credit(home_team, away_team, preseason=bool(preseason))
    except Exception:
        pass
    # Narrative post-game hook (canonical day-sim order): the quick-sim
    # path rolls fights/brawls through the shared incident module, records
    # the night's stories, and feeds the fight count back onto the sim so
    # the grudge-week grader below sees real numbers. Headlines only for
    # the user's games. Never raises; never touches scoring or stats.
    try:
        _npg = getattr(gm, "_narrative_postgame", None)
        if callable(_npg):
            _user_team = getattr(gm, "user_team", None)
            _npg(sim, home_team, away_team, (home_score, away_score),
                 went_ot=went_ot, shootout=went_so,
                 # GameSim plays its fights live; a second roll doubled them.
                 roll_incidents=False,
                 deliver_headlines=bool(
                     _user_team is not None
                     and _user_team in (home_team, away_team)),
                 game_date=gdate)
    except Exception:
        pass
    # Canonical result processing: takes the already-simmed game and
    # builds the full result dict with every side effect -- standings
    # (W/L/OTL/points + team records), grudge-week report card, player
    # ratings, lines/TOI/fatigue snapshots, game-record storage, three
    # stars, media engine, news log + post-game emails. Exactly-once:
    # GameSim.run() already flushed player season stats itself, so the
    # event-based stat pass is skipped (stats_from_events=False) to
    # avoid double counting. This replaces the hand-built result dict
    # (which left player_ratings empty) and the manually replicated
    # standings/stars/record calls that used to live here.
    _proc = getattr(gm, "_process_single_game_result", None)
    if callable(_proc):
        _proc(gdate, home_team, away_team, winner, loser,
              (home_score, away_score), events, notable, sim,
              stats_from_events=False, preseason=bool(preseason))
    else:
        # Fallback: the game manager predates the canonical API. Record
        # the raw sim output so the game is never dropped.
        safe_call(
            lambda: getattr(game, "game_results", None).append({
                "date": gdate, "home_team": home_team,
                "away_team": away_team, "home_score": home_score,
                "away_score": away_score, "winner": winner,
                "notable_events": notable,
            }),
            context="schedule/sim_missed_game")


def _finalize_missed_game(game, gm, gdate, entry, sim, home_name, away_name, scores):
    """Headline drain, schedule-entry stamp, and news log.
    
    Extracted phase of _sim_missed_game.
    """
    home_score, away_score = scores
    # Lore: deliver any headlines the sim collected (line brawls, ...),
    # the same call the day-sim makes right after result processing.
    try:
        import headlines as _hl_mod
        _drain = getattr(_hl_mod, "drain_sim_headlines", None)
        if callable(_drain):
            _drain(gm, sim)
    except Exception:
        pass
    # Stamp the schedule entry so the page shows Final.
    try:
        if isinstance(entry, dict):
            entry["home_score"] = home_score
            entry["away_score"] = away_score
    except Exception:
        pass
    try:
        game.add_news(f"{away_name} {away_score} @ {home_score} {home_name} "
                      f"(simmed {gdate.strftime('%b %d')}).")
    except Exception:
        pass



# ----------------------------------------------------------------------
# Screen
# ----------------------------------------------------------------------

class _SortItem(QTableWidgetItem):
    """Table item that sorts on a UserRole key instead of display text."""

    def __init__(self, text, sort_key):
        super().__init__(text)
        self.setData(Qt.UserRole, sort_key)

    def __lt__(self, other):
        try:
            return self.data(Qt.UserRole) < other.data(Qt.UserRole)
        except Exception:
            return self.text() < other.text()


class ScheduleScreen(BaseScreen):
    """Full season schedule with per-game actions. title: SCHEDULE.

    Lane H redesign (Caleb + tester defect 12): was 5 sparse columns,
    abbreviations only, "Scheduled · Pre" repeated, dash actions, and a
    matchup column 60% empty. Now: summary tiles (record/form/next/
    splits), full team names in club colours with records, rest/B2B,
    streaks, W/L/OTL result, human status, and a real action on every
    user game (Box Score / Watch+Quick / Simulate / Lines)."""

    title = "Schedule"
    _COLS = ["Date", "Away", "Home", "Rest", "Form", "Score",
             "Result", "Status", "Action"]
    _FILTERS = [("all", "All"), ("results", "Results"),
                ("upcoming", "Upcoming"), ("home", "Home"),
                ("away", "Away")]

    def _build_body(self):
        try:
            from .settings import get_setting
            self._tab = "mine" if get_setting(
                "game_results", "show_user_team_only", True) else "league"
        except Exception:
            self._tab = "mine"   # 'mine' | 'league'
        self._month = "all"
        self._team_query = ""
        self._view_filter = "all"
        self._data = {"user_team": "", "months": [], "games": []}
        self._scroll_to_today = True

        # Summary tiles (record / form / next / splits / workload)
        self._tiles_wrap = QWidget()
        self._tiles_wrap.setMinimumWidth(0)
        self._tiles_wrap.setSizePolicy(QSizePolicy.Ignored,
                                       QSizePolicy.Preferred)
        self._tiles_layout = QVBoxLayout(self._tiles_wrap)
        self._tiles_layout.setContentsMargins(0, 0, 0, 0)
        self._layout.addWidget(self._tiles_wrap)

        # Controls row
        controls = QHBoxLayout()
        controls.setSpacing(6)
        self._tab_mine = QPushButton("My Team")
        self._tab_league = QPushButton("League")
        for btn, tab in ((self._tab_mine, "mine"),
                         (self._tab_league, "league")):
            btn.setCheckable(True)
            btn.setChecked(self._tab == tab)
            btn.setObjectName("primary-btn" if self._tab == tab else "")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, t=tab: self._set_tab(t))
            controls.addWidget(btn)
        controls.addSpacing(10)
        self._filter_btns = {}
        for key, label in self._FILTERS:
            b = QPushButton(label)
            b.setCheckable(True)
            b.setChecked(key == "all")
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(f"Show {label.lower()} games")
            b.clicked.connect(
                lambda _=False, k=key: self._set_filter(k))
            self._filter_btns[key] = b
            controls.addWidget(b)
        controls.addSpacing(10)
        controls.addWidget(QLabel("Month:"))
        self._month_combo = QComboBox()
        self._month_combo.addItem("All", "all")
        self._month_combo.currentIndexChanged.connect(
            self._on_month_changed)
        controls.addWidget(self._month_combo)
        controls.addWidget(QLabel("Team:"))
        self._team_search = QLineEdit()
        self._team_search.setPlaceholderText("Search team…")
        self._team_search.setClearButtonEnabled(True)
        self._team_search.setMinimumWidth(90)
        self._team_search.textChanged.connect(self._on_team_search)
        controls.addWidget(self._team_search)
        controls.addStretch()
        self._count_label = QLabel("")
        self._count_label.setMinimumWidth(0)
        self._count_label.setSizePolicy(QSizePolicy.Ignored,
                                        QSizePolicy.Preferred)
        style_text(self._count_label, TOKENS['muted2'], 12)
        controls.addWidget(self._count_label)
        self._layout.addLayout(controls)

        # Table: dense, club-coloured, numeric sort keys everywhere
        self._table = QTableWidget(0, len(self._COLS))
        self._table.setHorizontalHeaderLabels(self._COLS)
        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.Stretch)
        for col, w in ((0, 92), (3, 70), (4, 80), (5, 78), (6, 54),
                       (7, 86), (8, 150)):
            self._table.setColumnWidth(col, w)
        self._table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionBehavior(QTableWidget.SelectRows)
        self._table.verticalHeader().setVisible(False)
        # 25px rows: in-cell Watch/Box Score buttons need the
        # extra height over the shared 22px table density.
        self._table.verticalHeader().setDefaultSectionSize(25)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.setSortingEnabled(True)
        hdr.setMinimumSectionSize(30)
        self._table.setMinimumWidth(0)
        self._table.setSizePolicy(QSizePolicy.Ignored,
                                  QSizePolicy.Expanding)
        # Table font/header density: shared theme style.
        self._user_sorted = False
        hdr.sortIndicatorChanged.connect(self._on_user_sort)
        self._table.cellClicked.connect(self._on_cell_clicked)
        self._layout.addWidget(self._table, 1)

        self._empty = designed_empty_state(
            "📅", "No games match this filter",
            "Loosen the month/team filter above — the full "
            "slate, preseason exhibitions included, is one "
            "click back to All.",
            compact=True)
        self._empty.hide()
        self._layout.addWidget(self._empty)
        self._empty_panels = QWidget()
        self._empty_panels.hide()
        self._layout.addWidget(self._empty_panels)

        self._footer = QLabel("")
        self._footer.setWordWrap(True)
        style_text(self._footer, TOKENS['muted2'], 12)
        self._layout.addWidget(self._footer)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Narrow window: drop Form/Rest before anything can h-scroll.
        try:
            w = self.width()
            self._table.setColumnHidden(4, w < 980)
            self._table.setColumnHidden(3, w < 860)
        except Exception:
            pass

    # -- data ---------------------------------------------------------

    def refresh(self):
        try:
            self._data = _load_games(self.game)
        except Exception as e:
            print(f"[schedule] load failed: {e}")
            self._data = {"user_team": "", "months": [], "games": []}
        self._scroll_to_today = True
        self._rebuild_months()
        self._render_summary()
        self._render()

    def _rebuild_months(self):
        self._month_combo.blockSignals(True)
        cur = self._month
        self._month_combo.clear()
        self._month_combo.addItem("All", "all")
        for m in self._data["months"]:
            self._month_combo.addItem(m["label"], m["key"])
        idx = self._month_combo.findData(cur)
        self._month_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._month = self._month_combo.currentData()
        self._month_combo.blockSignals(False)

    def _filtered(self):
        rows = list(self._data["games"])
        my = self._data.get("user_team", "")
        if self._tab == "mine":
            rows = [g for g in rows if g["is_user"]]
        if self._month != "all":
            rows = [g for g in rows if g["month"] == self._month]
        f = self._view_filter
        if f == "results":
            rows = [g for g in rows if g["played"]]
        elif f == "upcoming":
            rows = [g for g in rows if not g["played"]]
        elif f == "home":
            rows = [g for g in rows if g["home"] == my]
        elif f == "away":
            rows = [g for g in rows if g["away"] == my]
        q = (self._team_query or "").strip().lower()
        if q:
            rows = [g for g in rows
                    if q in g["home"].lower() or q in g["away"].lower()]
        return rows

    def _on_team_search(self, text):
        self._team_query = text or ""
        self._render()

    def _set_filter(self, key):
        self._view_filter = key
        for k, b in self._filter_btns.items():
            b.setChecked(k == key)
        self._render()

    # -- summary --------------------------------------------------------

    def _render_summary(self):
        games = [g for g in self._data["games"] if g["is_user"]]
        my = self._data.get("user_team", "")
        accent = _team_colors(my)["primary"] if my else TOKENS["accent"]
        played = [g for g in games if g["played"]
                  and not g["preseason"] and not g["playoff"]]
        w = sum(1 for g in played if g["result"] == "W")
        l = sum(1 for g in played if g["result"] == "L")
        otl = sum(1 for g in played if g["result"] == "OTL")
        team = getattr(_resolve_gm(self.game), "user_team", None)
        pts = 2 * w + otl + (getattr(team, "bonus_points", 0) or 0)
        last10 = played[-10:]
        l10 = (f"{sum(1 for g in last10 if g['result'] == 'W')}-"
               f"{sum(1 for g in last10 if g['result'] == 'L')}-"
               f"{sum(1 for g in last10 if g['result'] == 'OTL')}")
        streak = ""
        for g in reversed(played):
            if not streak:
                streak = g["result"]
                n = 1
            elif g["result"] == streak:
                n += 1
            else:
                break
        streak_txt = f"{streak}{n}" if played else "—"
        nxt = next((g for g in games if not g["played"]
                    and (g.get("days_until") is None
                         or g["days_until"] >= 0)), None)
        if nxt:
            opp = nxt["away"] if nxt["home"] == my else nxt["home"]
            ha = "vs" if nxt["home"] == my else "@"
            next_txt = f"{ha} {_abbr(opp)} {nxt['date_label'][4:]}"
            rest = (nxt.get("home_rest") if nxt["home"] == my
                    else nxt.get("away_rest"))
            next_sub = ("B2B" if rest == 0 else
                        f"{rest}d rest" if rest is not None else "")
        else:
            next_txt, next_sub = "—", ""
        home = [g for g in played if g["home"] == my]
        away = [g for g in played if g["away"] == my]
        def split(rows):
            return (f"{sum(1 for g in rows if g['result'] == 'W')}-"
                    f"{sum(1 for g in rows if g['result'] == 'L')}-"
                    f"{sum(1 for g in rows if g['result'] == 'OTL')}")
        upcoming = [g for g in games if not g["played"]
                    and (g.get("days_until") or 0) >= 0]
        b2b = sum(1 for g in upcoming
                  if (g.get("home_rest") if g["home"] == my
                      else g.get("away_rest")) == 0)
        gf = sum(g["home_score"] if g["home"] == my else g["away_score"]
                 for g in played)
        ga = sum(g["away_score"] if g["home"] == my else g["home_score"]
                 for g in played)
        tiles = [
            (f"Record · {pts} pts", f"{w}-{l}-{otl}"),
            (f"Last 10 · streak {streak_txt}", l10 if played else "—"),
            (f"Next game{(' · ' + next_sub) if next_sub else ''}",
             next_txt),
            ("Home / Away", f"{split(home)} / {split(away)}"),
            (f"Goals {gf}-{ga} · {b2b} B2B left",
             f"{gf - ga:+d}" if played else "—"),
        ]
        while self._tiles_layout.count():
            item = self._tiles_layout.takeAt(0)
            if item.layout():
                from .base import clear_layout
                clear_layout(item.layout())
            elif item.widget():
                dispose_widget(item.widget())
        self._tiles_layout.addLayout(make_tiles(tiles, accent))
        for card in self._tiles_wrap.findChildren(QFrame):
            card.setMinimumWidth(0)
            card.setSizePolicy(QSizePolicy.Ignored,
                               QSizePolicy.Preferred)
        for lab in self._tiles_wrap.findChildren(QLabel):
            lab.setMinimumWidth(0)
            lab.setSizePolicy(QSizePolicy.Ignored,
                              QSizePolicy.Preferred)

    # -- render --------------------------------------------------------

    def _set_tab(self, tab):
        self._tab = tab
        self._tab_mine.setChecked(tab == "mine")
        self._tab_league.setChecked(tab == "league")
        self._tab_mine.setObjectName("primary-btn" if tab == "mine" else "")
        self._tab_league.setObjectName(
            "primary-btn" if tab == "league" else "")
        for b in (self._tab_mine, self._tab_league):
            b.style().unpolish(b)
            b.style().polish(b)
        self._scroll_to_today = True
        self._render()

    def _on_month_changed(self):
        self._month = self._month_combo.currentData() or "all"
        self._render()

    def _team_item(self, g, side, my):
        name = g[side]
        rec = g.get(f"{side}_rec", "")
        txt = name
        if rec and rec != "0-0-0":
            txt += f"  ({rec})"
        item = _SortItem(txt, name.lower())
        item.setData(Qt.UserRole + 1, name)  # name-actions resolution
        icon = team_icon(name, 24)
        if icon is not None:
            item.setIcon(icon)
        item.setForeground(QColor(TOKENS["text_strong"]))
        item.setToolTip(
            f"{name} · {rec or '0-0-0'} · {g.get(f'{side}_pts', 0)} pts"
            + (f" · {g[f'{side}_division']}"
               if g.get(f"{side}_division") else "")
            + "\nClick: open team · Right-click: menu")
        played = g["played"]
        if played:
            won = (g["home_score"] > g["away_score"]) == (side == "home")
            f = QFont()
            f.setBold(won or name == my)
            item.setFont(f)
            if not won:
                item.setForeground(QColor(TOKENS["muted2"]))
        elif name == my:
            f = QFont(); f.setBold(True); item.setFont(f)
            item.setForeground(QColor(TOKENS["text_strong"]))
        return item

    def _render(self):
        rows = self._filtered()
        try:
            from .settings import get_setting
            _max = str(get_setting(
                "game_results", "max_games_display", "All"))
            if _max.isdigit() and self._tab == "league":
                rows = rows[:int(_max)]
        except Exception:
            pass
        played = sum(1 for g in rows if g["played"])
        label = f"{len(rows)} games · {played} played"
        if self._tab == "mine" and self._data["user_team"]:
            label += f" · {self._data['user_team']}"
        self._count_label.setText(label)
        self._empty.setVisible(not rows)
        if not rows and self._empty_panels.layout() is None:
            lay = QVBoxLayout(self._empty_panels)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.addWidget(empty_state_panels(self.game))
        self._empty_panels.setVisible(not rows)
        self._render_footer(rows)

        my = self._data.get("user_team", "")
        my_soft = QColor(_team_colors(my)["soft"]) if my else None
        table = self._table
        hdr = table.horizontalHeader()
        if getattr(self, "_user_sorted", False):
            sort_col, sort_order = (hdr.sortIndicatorSection(),
                                    hdr.sortIndicatorOrder())
        else:
            sort_col, sort_order = 0, Qt.AscendingOrder
        table.setSortingEnabled(False)
        table.setRowCount(len(rows))
        for i, g in enumerate(rows):
            d_item = _SortItem(g["date_label"], g["date_iso"] or "")
            d_item.setData(Qt.UserRole + 2, g)
            d_item.setToolTip(g["date_iso"] or "")
            if g["is_today"]:
                f = QFont(); f.setBold(True); d_item.setFont(f)
                d_item.setForeground(QColor(TOKENS["gold2"]))
            elif g["played"]:
                d_item.setForeground(QColor(TOKENS["muted2"]))
            table.setItem(i, 0, d_item)
            table.setItem(i, 1, self._team_item(g, "away", my))
            table.setItem(i, 2, self._team_item(g, "home", my))
            # Rest (away–home; B2B flagged)
            ar, hr = g.get("away_rest"), g.get("home_rest")
            def _rest_txt(r):
                return "—" if r is None else ("B2B" if r == 0 else f"{r}d")
            rest_item = _SortItem(
                f"{_rest_txt(ar)} – {_rest_txt(hr)}",
                min([r for r in (ar, hr) if r is not None], default=99))
            rest_item.setTextAlignment(Qt.AlignCenter)
            rest_item.setToolTip("Rest days before this game "
                                 "(away – home); B2B = back-to-back")
            if ar == 0 or hr == 0:
                rest_item.setForeground(QColor(TOKENS["warn2"]))
                f = QFont(); f.setBold(True); rest_item.setFont(f)
            table.setItem(i, 3, rest_item)
            # Form (streaks away / home)
            form_txt = " / ".join(
                s or "—" for s in (g.get("away_streak"),
                                   g.get("home_streak")))
            form_item = _SortItem(form_txt, form_txt)
            form_item.setTextAlignment(Qt.AlignCenter)
            form_item.setForeground(QColor(TOKENS["muted"]))
            table.setItem(i, 4, form_item)
            # Score
            if g["played"]:
                score_txt = f"{g['away_score']} – {g['home_score']}"
                if g["shootout"]:
                    score_txt += " SO"
                elif g["overtime"]:
                    score_txt += " OT"
                s_item = _SortItem(score_txt,
                                   g["away_score"] + g["home_score"])
                f = QFont(); f.setBold(True); s_item.setFont(f)
            else:
                s_item = _SortItem("vs", -1)
                s_item.setForeground(QColor(TOKENS["faint"]))
            s_item.setTextAlignment(Qt.AlignCenter)
            table.setItem(i, 5, s_item)
            # Result
            res = g.get("result", "")
            r_item = _SortItem(res or "—",
                               {"W": 0, "OTL": 1, "L": 2}.get(res, 3))
            r_item.setTextAlignment(Qt.AlignCenter)
            if res == "W":
                r_item.setForeground(QColor(TOKENS["good"]))
                f = QFont(); f.setBold(True); r_item.setFont(f)
            elif res == "L":
                r_item.setForeground(QColor(TOKENS["danger_light"]))
            elif res == "OTL":
                r_item.setForeground(QColor(TOKENS["gold2"]))
            else:
                r_item.setForeground(QColor(TOKENS["muted"]))
            table.setItem(i, 6, r_item)
            # Status
            st_txt = g.get("status_text") or g["status"]
            st_item = _SortItem(
                st_txt,
                (0 if g["played"] else 1 if g["is_today"] else 2,
                 g["date_iso"] or ""))
            st_item.setTextAlignment(Qt.AlignCenter)
            if g["played"]:
                st_item.setForeground(QColor(TOKENS["muted2"]))
            elif g["is_today"]:
                st_item.setForeground(QColor(TOKENS["gold2"]))
                f = QFont(); f.setBold(True); st_item.setFont(f)
            elif st_txt == "Missed":
                st_item.setForeground(QColor(TOKENS["danger_light"]))
            table.setItem(i, 7, st_item)
            self._set_action_cell(i, g)
            # Row wash: today strongest, user games in league view
            if g["is_today"] and g["is_user"]:
                bg = QColor(TOKENS["selection"])
            elif g["is_user"] and self._tab == "league" and my_soft:
                bg = my_soft
            else:
                bg = None
            if bg is not None:
                for c in range(table.columnCount()):
                    it = table.item(i, c)
                    if it is not None:
                        it.setBackground(bg)
        table.setSortingEnabled(True)
        self._rendering = True
        try:
            table.sortByColumn(sort_col, sort_order)
        finally:
            self._rendering = False
        self._rebuild_action_cells()
        if self._scroll_to_today and not self._user_sorted:
            self._scroll_to_today = False
            for r in range(table.rowCount()):
                it = table.item(r, 0)
                g = it.data(Qt.UserRole + 2) if it else None
                if g and not g["played"] and \
                        (g.get("days_until") is None
                         or g["days_until"] >= 0):
                    table.scrollTo(table.model().index(
                        max(0, r - 3), 0))
                    break

    def _render_footer(self, rows):
        my = self._data.get("user_team", "")
        upcoming = [g for g in self._data["games"]
                    if g["is_user"] and not g["played"]
                    and (g.get("days_until") or 0) >= 0][:5]
        if not upcoming or not my:
            self._footer.setText(
                "Click a team name to open that club · right-click for "
                "menu · Box Score on played games.")
            return
        bits = []
        for g in upcoming:
            opp = g["away"] if g["home"] == my else g["home"]
            ha = "vs" if g["home"] == my else "@"
            pts = g.get("away_pts" if g["home"] == my else "home_pts", 0)
            bits.append(f"{ha} {_abbr(opp)} ({pts} pts)")
        self._footer.setText(
            "Next 5: " + "  ·  ".join(bits)
            + "   |   Click a team name to open that club · "
              "right-click for menu.")

    def _on_cell_clicked(self, row, col):
        """Name click (EHM): Away/Home cell opens that club. Back via
        the main-window back button / Alt+Left."""
        if col not in (1, 2):
            return
        item = self._table.item(row, col)
        name = item.data(Qt.UserRole + 1) if item else None
        if not name:
            return
        try:
            self.main_window.open_team(name)
        except Exception:
            try:
                self.navigate_to("team")
            except Exception:
                pass

    def _on_user_sort(self, *_args):
        if not getattr(self, "_rendering", False):
            self._user_sorted = True
        self._rebuild_action_cells()

    def _rebuild_action_cells(self, *_args):
        """Cell widgets don't follow sorted rows: rebind Action from
        the game dict stored on each row's date item (else Watch/Box
        Score ends up on the wrong game after a header sort)."""
        from PySide6.QtCore import QTimer
        def rebuild():
            table = self._table
            for r in range(table.rowCount()):
                item = table.item(r, 0)
                g = item.data(Qt.UserRole + 2) if item else None
                if g is not None:
                    self._set_action_cell(r, g)
        QTimer.singleShot(0, rebuild)

    @staticmethod
    def _action_key(g):
        return (g.get("date_iso"), g.get("home"), g.get("away"),
                bool(g.get("played")), bool(g.get("is_today")),
                bool(g.get("is_past")), bool(g.get("is_user")),
                g.get("days_until"))

    @staticmethod
    def _action_kind(g):
        if g["played"] and g["date_iso"]:
            return "box"
        if g["is_today"] and g["is_user"] and not g["played"]:
            return "watch"
        if not g["played"] and g["is_past"] and g["date_iso"] \
                and g["is_user"] and not g.get("playoff"):
            return "sim"
        if g["is_user"] and not g["played"]:
            return "lines"  # future user game: prep, not a dash
        return "when"

    def _bind_action_cell(self, wrap, g):
        buttons = getattr(wrap, "_action_buttons", [])
        if getattr(wrap, "_action_key", None) is not None:
            for btn in buttons:
                try:
                    btn.clicked.disconnect()
                except (RuntimeError, TypeError):
                    pass
        wrap._action_key = self._action_key(g)
        kind = wrap._action_kind
        if kind == "box" and buttons:
            buttons[0].clicked.connect(
                lambda _=False, gg=g: self._open_boxscore(gg))
        elif kind == "watch" and len(buttons) >= 2:
            buttons[0].clicked.connect(
                lambda _=False, gg=g: self._watch_game(gg))
            buttons[1].clicked.connect(
                lambda _=False, gg=g: self._quick_sim(gg))
        elif kind == "sim" and buttons:
            buttons[0].clicked.connect(
                lambda _=False, gg=g: self._sim_game(gg))
        elif kind == "lines" and buttons:
            buttons[0].clicked.connect(
                lambda _=False: self.navigate_to("lines"))
            if len(buttons) > 1:
                opp = (g["away"] if g["home"] ==
                       self._data.get("user_team") else g["home"])
                buttons[1].clicked.connect(
                    lambda _=False, o=opp: self._open_team(o))

    def _set_action_cell(self, r, g):
        table = self._table
        old = table.cellWidget(r, 8)
        if old is not None and \
                getattr(old, "_action_key", None) == self._action_key(g):
            return
        if old is not None and \
                getattr(old, "_action_kind", None) == self._action_kind(g):
            self._bind_action_cell(old, g)
            return
        wrap = self._make_action_cell(g)
        if old is not None:
            # Qt owns/deletes the replaced cell widget.
            table.removeCellWidget(r, 8)
        table.setCellWidget(r, 8, wrap)

    def _open_team(self, name):
        try:
            self.main_window.open_team(name)
        except Exception:
            self.navigate_to("team")

    def _make_action_cell(self, g):
        wrap = QWidget()
        wrap._action_kind = self._action_kind(g)
        wrap._action_buttons = []
        layout = QHBoxLayout(wrap)
        layout.setContentsMargins(3, 1, 3, 1)
        layout.setSpacing(4)

        def btn(text, primary=False, tip=""):
            b = QPushButton(text)
            if primary:
                b.setObjectName("primary-btn")
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet(
                "QPushButton { padding: 2px 8px; font-size: 11.5px; }"
                "QPushButton#primary-btn { padding: 2px 10px;"
                " font-size: 11.5px; }")
            if tip:
                b.setToolTip(tip)
            layout.addWidget(b)
            wrap._action_buttons.append(b)
            return b

        kind = wrap._action_kind
        if kind == "box":
            btn("Box Score", tip="Open the box score for this game")
        elif kind == "watch":
            btn("Watch", primary=True, tip="Watch today's game live")
            btn("Quick", tip="Quick-sim today (advances the day)")
        elif kind == "sim":
            btn("Simulate", tip="This game was never played — "
                                "simulate it now and record the result")
        elif kind == "lines":
            du = g.get("days_until")
            when = ("tomorrow" if du == 1 else
                    f"in {du}d" if du else "upcoming")
            btn("Lines", tip=f"Set your lines for this game ({when})")
            btn("Scout", tip="Open the opponent's team page")
        else:
            du = g.get("days_until")
            txt = ("tomorrow" if du == 1 else
                   f"in {du}d" if du is not None and du > 1 else
                   "today" if du == 0 else "—")
            lbl = QLabel(txt)
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setToolTip("League game — sims when you advance the day")
            style_text(lbl, TOKENS['muted2'], 11.5)
            layout.addWidget(lbl)
        self._bind_action_cell(wrap, g)
        return wrap

    # -- actions -------------------------------------------------------

    def _open_boxscore(self, g):
        try:
            dlg = BoxscoreDialog(self.game, parent=self)
            dlg.set_game(g["date_iso"], g["home"], g["away"])
            modal.exec_dialog(dlg)
        except Exception as e:
            modal.warning(self, "Box Score",
                                f"Could not open the box score: {e}")

    def _watch_game(self, g):
        try:
            # Pin this specific game so the watch screen sims it
            # instead of auto-picking the next game.
            from .watch import set_target_entry
            # Watch consumes the shared entry schema (date/home_team/away_team)
            # while the schedule screen row uses date_iso/home/away -- adapt.
            set_target_entry({
                "date": g.get("date_iso"),
                "date_iso": g.get("date_iso"),
                "home_team": g.get("home"),
                "away_team": g.get("away"),
                "home": g.get("home"),
                "away": g.get("away"),
            })
            self.navigate_to("watch")
            # Auto-start the sim for the pinned game.
            mw = self.main_window
            scroll = mw._screens.get("watch") if mw else None
            inner = scroll.widget() if scroll and hasattr(
                scroll, "widget") else None
            if inner is not None and hasattr(inner, "_start"):
                inner._start()
        except Exception as e:
            modal.warning(
                self, "Watch",
                f"Could not open the Watch screen: {e}")

    def _quick_sim(self, g):
        resp = modal.question(
            self, "Quick Sim",
            f"Quick-sim today's game ({g['away']} @ {g['home']})? "
            f"This advances the day.",
            QMessageBox.Yes | QMessageBox.No)
        if resp != QMessageBox.Yes:
            return
        # The main window plays the day: worker thread, fallback save,
        # blockers and the results dialog are all there.
        self.main_window.on_continue(watch=False)

    def _sim_game(self, g):
        if self._mp_host_only("Simulate Game"):
            return
        resp = modal.question(
            self, "Simulate Game",
            f"Simulate {g['away']} @ {g['home']} ({g['date_iso']})? "
            f"This records the result in your season.",
            QMessageBox.Yes | QMessageBox.No)
        if resp != QMessageBox.Yes:
            return
        try:
            problem = _sim_missed_game(
                self.game, g["date_iso"], g["home"], g["away"])
            self.refresh()
            if problem:
                modal.information(self, "Simulate Game", problem)
                return
            dlg = BoxscoreDialog(self.game, parent=self)
            dlg.set_game(g["date_iso"], g["home"], g["away"])
            modal.exec_dialog(dlg)
        except Exception as e:
            modal.warning(self, "Simulate",
                                f"Simulate failed: {e}")
