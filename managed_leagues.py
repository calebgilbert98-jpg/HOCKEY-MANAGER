# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""The rules of every league a GM can run a club in, besides the NHL and AHL.

One place for what makes the SHL the SHL: its clubs, when it plays and how
often, what a win is worth, who its players are and how good they are. The
fixtures, points and clubs come from ``pipeline_leagues``, which also runs
these leagues in the background, so a league is the same whether or not
you manage in it.

A league here is keyed by its short code, which is also the
``league_name`` its Team objects carry.
"""
from __future__ import annotations

import functools
import random
from datetime import date, timedelta
from typing import Any, Dict, List, Tuple

import pipeline_leagues as plg

_NORTH_AMERICA = {"Canada": 6, "USA": 4}


def _spec(home: str, share: float, talent: int, imports: Dict[str, float],
          level: int = 1, playoffs=(10, 6, 3)) -> Dict[str, Any]:
    return {"home": home, "share": share, "talent": talent,
            "imports": imports, "level": level, "playoffs": playoffs}


# home, share of players from there, average ability of a regular on the
# game's scale (an NHL regular is about 73, an AHL one about 60), and where
# the others come from. ``playoffs`` is how many clubs get in, how many of
# them skip the first round, and how long a first-round series is; every
# later series is best of seven.
RULES: Dict[str, Dict[str, Any]] = {
    "SHL": _spec("Sweden", .72, 62, {"Finland": 9, "Canada": 7, "USA": 4,
                                     "Czech": 3, "Denmark": 2, "Norway": 2,
                                     "Latvia": 1}),
    "Liiga": _spec("Finland", .76, 60, {"Canada": 6, "USA": 4, "Sweden": 5,
                                        "Czech": 5, "Latvia": 1,
                                        "Slovakia": 2},
                   playoffs=(12, 4, 5)),
    "KHL": _spec("Russia", .80, 65, {"Belarus": 5, "Canada": 5, "USA": 3,
                                     "Kazakhstan": 4, "Finland": 1,
                                     "Sweden": 1, "Czech": 1},
                 playoffs=(16, 0, 7)),
    "NL": _spec("Switzerland", .70, 62, {"Canada": 7, "USA": 3, "Sweden": 7,
                                         "Finland": 7, "Czech": 3}),
    "DEL": _spec("Germany", .58, 59, {"Canada": 14, "USA": 9, "Sweden": 2,
                                      "Austria": 2, "Finland": 1}),
    "CZE": _spec("Czech", .82, 60, {"Slovakia": 8, "Canada": 3, "USA": 2,
                                    "Finland": 2, "Latvia": 1},
                 playoffs=(12, 4, 5)),
    "ECHL": _spec("Canada", .48, 52, {"USA": 46, "Sweden": 1, "Finland": 1,
                                      "Latvia": 1}, level=3,
                  playoffs=(16, 0, 7)),
}

# Players a club may carry. They dress 22 and keep their juniors close.
SQUAD_MAX = 28
CAREER_START = (9, 15)
# Past the cap system's MAX_CAP, which every cap check reads as "no cap".
NO_CAP = 999_999_999


def is_managed(league_name: str) -> bool:
    return league_name in RULES


def fixture_code(team) -> str:
    """The league code on the team's own games in ``league.schedule``."""
    code = getattr(team, "league_name", "") or ""
    return code if is_managed(code) else "NHL"


@functools.lru_cache(maxsize=1)
def _club_names() -> frozenset:
    return frozenset(name for key in RULES for name, _city in clubs(key))


def plays_in_one(player: Any) -> bool:
    """Is the player's club, or his last one, in a league besides the NHL
    and AHL that has its own rules here?"""
    return getattr(player, "team_name", "") in _club_names()


def has_cap(team) -> bool:
    return not is_managed(getattr(team, "league_name", "") or "")


def table_name(team) -> str:
    """The table the club is in: its division, or its whole league where
    there are none."""
    code = getattr(team, "league_name", "") or ""
    if is_managed(code):
        return code
    return getattr(team, "division", "") or ""


def playoff_places(team) -> int:
    """How many clubs of the team's league make its playoffs; 0 for the
    NHL and AHL, which have their own rules."""
    spec = RULES.get(getattr(team, "league_name", "") or "")
    return spec["playoffs"][0] if spec else 0


def money_tile(team) -> Tuple[str, str, str]:
    """(label, value, note) for the Home money tile: room under the cap,
    or the payroll in a league without one."""
    from salary_cap_system import cap_breakdown
    cap = cap_breakdown(team)
    if not has_cap(team):
        paid = NO_CAP - (cap.get("space") or 0)
        return "PAYROLL", f"${paid / 1e6:.1f}M", "No salary cap"
    return "CAP SPACE", f"${(cap.get('space') or 0) / 1e6:.2f}M", "Salary cap"


def is_played_daily(code: str) -> bool:
    """Whether the day loop plays this league's scheduled games. The AHL
    has its own (ahl_league)."""
    return code == "NHL" or is_managed(code)


def clubs(league_name: str) -> List[Tuple[str, str]]:
    """[(club name, city)], the real ones."""
    return [(c["full"], c["city"])
            for c in plg.LEAGUES[league_name]["clubs"]]


def nationality(league_name: str, rng=random) -> str:
    rule = RULES[league_name]
    if rng.random() < rule["share"]:
        return rule["home"]
    return rng.choices(list(rule["imports"]),
                       weights=list(rule["imports"].values()))[0]


def fixtures(league_name: str, club_names, season: int, seed: int = 0):
    """[(date, home, away)] for the league's real number of games."""
    games = [(date.fromisoformat(f["date"]), f["home"], f["away"])
             for f in plg.schedule(league_name, season, seed,
                                   list(club_names))]
    first, last = games[0][0], games[-1][0]
    opening = date(season, *CAREER_START)
    if first >= opening:
        return games
    # A career begins in mid-September: a league already playing by then
    # fits its season into what is left.
    squeeze = (last - opening) / (last - first)
    return [(last - timedelta(days=round((last - d).days * squeeze)), h, a)
            for d, h, a in games]


def is_real(league, code: str) -> bool:
    """Do the league's clubs exist in this career, with their own games?
    Then the background copy of the league stands aside."""
    return is_managed(code) and any(
        getattr(t, "league_name", "") == code
        for t in getattr(league, "teams", None) or ())


def season_view(league, code: str) -> Dict[str, Any]:
    """The league's table, games, series and players this season, as
    ``pipeline_leagues.tables_data`` and ``league_players`` give them."""
    from league_playoffs import ROUNDS, brackets
    teams = [t for t in league.teams if t.league_name == code]
    three = plg.LEAGUES[code]["points"] == "3pt"
    table = [dict(full=t.team_name, gp=t.games_played,
                  w=t.bonus_points if three else t.wins,
                  otw=t.wins - t.bonus_points if three else "—",
                  otl=t.ot_losses, l=t.losses, pts=t.points,
                  gf=getattr(t, "goals_for", 0),
                  ga=getattr(t, "goals_against", 0),
                  streak="", champion=False) for t in teams]
    for row in table:
        row["gd"] = row["gf"] - row["ga"]
    table.sort(key=lambda r: (-r["pts"], -r["w"], -r["gd"], r["full"]))
    for rank, row in enumerate(table, 1):
        row["rank"] = rank

    games = [g for g in league.schedule
             if isinstance(g, dict) and (
                 g.get("league") == code
                 or str(g.get("series_id", "")).startswith(f"{code}-"))]
    games.sort(key=lambda g: g["date"])

    def shown(g):
        played = g.get("played")
        return {"date": g["date"].isoformat(), "playoff": "series_id" in g,
                "home_name": g["home_team"].team_name,
                "away_name": g["away_team"].team_name,
                "score": f"{g.get('home_score')}-{g.get('away_score')}"
                         if played else ""}
    bracket = brackets(league).get(code)
    rounds, champion = [], None
    if bracket is not None and bracket.season_year == league.season_year:
        champion = getattr(bracket.stanley_cup_champion, "team_name", None)
        rounds = [{"name": bracket.round_labels[key], "series": [
            {"home_name": s.team1.team_name, "hw": s.team1_wins,
             "away_name": s.team2.team_name, "aw": s.team2_wins}
            for s in bracket.playoff_series.get(key) or ()]}
            for key in ROUNDS if bracket.playoff_series.get(key)]
    for row in table:
        row["champion"] = row["full"] == champion
    players = [{"player": p, "goalie": plg._is_goalie(p),
                "club": t.team_name, "nhl_team": "",
                "line": {"gp": p.games_played, "g": p.goals, "a": p.assists,
                         "pts": p.goals + p.assists, "w": p.wins,
                         "l": p.losses, "sv": p.saves,
                         "sa": p.shots_against, "so": p.shutouts}}
               for t in teams for p in t.roster]
    players.sort(key=lambda r: (-r["line"]["pts"], -r["line"]["gp"]))
    return {"standings": table, "players": players,
            "recent": [shown(g) for g in games if g.get("played")][:-21:-1],
            "upcoming": [shown(g) for g in games if not g.get("played")][:20],
            "bracket": {"rounds": rounds}}


def regulation_bonus(league_name: str) -> int:
    """What a win in regulation earns on top of the two points for a win:
    one in the leagues that play for three."""
    spec = plg.LEAGUES.get(league_name) if is_managed(league_name) else None
    return int(bool(spec) and spec["points"] == "3pt")


def restore_points(league) -> None:
    """After a load: the table keeps each club's points, the Team does not."""
    for team in getattr(league, "teams", None) or ():
        if regulation_bonus(getattr(team, "league_name", "")):
            row = league.standings.get(team.team_name) or {}
            team.bonus_points = int(row.get("RW", 0) or 0)
