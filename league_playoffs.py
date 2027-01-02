# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Playoffs for the leagues besides the NHL and AHL that a GM can run a
club in (see ``managed_leagues``).

Each league has a ``LeagueBracket``: the NHL's own bracket, so the games,
the calendar, the crowds and the playoff statistics are the same, with the
league's field, byes and series lengths. Its games are played day by day
while the NHL is still in its regular season. ``league.managed_brackets``
holds one for each league, by code.
"""
from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import managed_leagues as ml
from playoff_system import PlayoffBracket, PlayoffSeries

ROUNDS = PlayoffBracket.ROUND_ORDER


class LeagueBracket(PlayoffBracket):
    """One league's playoffs. ``eastern_teams`` is the whole field, best
    seed first; the best seeds may sit out the first round."""

    def __init__(self, league, code: str):
        super().__init__(league)
        self.code = code
        self.field, self.byes, self.first_format = \
            ml.RULES[code]["playoffs"]
        self.trophy = ml.plg.LEAGUES[code]["trophy"]
        self.round_labels = {
            "wild_card": "Play-in" if self.field == 10 else "First round",
            "division_semifinals": "Quarterfinals",
            "division_finals": "Semifinals",
            "stanley_cup_final": "Final"}
        self.current_round = ROUNDS[0]

    # -- who plays -----------------------------------------------------
    def clubs(self) -> List[Any]:
        return [t for t in self.league.teams if t.league_name == self.code]

    def _get_playoff_qualified_teams(self):
        return sorted(self.clubs(),
                      key=self._standings_sort_key)[:self.field], []

    def _assign_conference_seeds(self):
        for i, team in enumerate(self.eastern_teams, 1):
            team.standings_position = i

    def _last_regular_season_date(self) -> Optional[date]:
        return max((g["date"] for g in self.league.schedule
                    if isinstance(g, dict) and g.get("league") == self.code
                    and not g.get("playoff")), default=None)

    def _next_series_id(self):
        self._series_seq = getattr(self, "_series_seq", 0) + 1
        return f"{self.code}-{self.league.season_year}-{self._series_seq:02d}"

    # -- rounds --------------------------------------------------------
    def round_plan_keys(self):
        return list(ROUNDS)

    def series_length(self, round_key: str) -> int:
        return self.first_format if round_key == ROUNDS[0] else 7

    def _pair(self, teams, round_key, start_date, schedule_games=True):
        """Best seed left against the worst one left, and so on."""
        teams = sorted(teams, key=lambda t: t.standings_position)
        for i in range(len(teams) // 2):
            series = PlayoffSeries(self.round_labels[round_key],
                                   teams[i], teams[-1 - i],
                                   series_format=self.series_length(round_key))
            series.bracket_side = str(i + 1)
            self.playoff_series[round_key].append(series)
            if schedule_games:
                self._schedule_new_series(series, round_key, start_date)

    def _create_wild_card_round(self, schedule_games=True, start_date=None):
        self._pair(self.eastern_teams[self.byes:], ROUNDS[0], start_date,
                   schedule_games)

    def _announce_round_hype(self, round_key):
        """The NHL's preview stories name the Stanley Cup."""

    def advance_to_next_round(self, round_name: str) -> bool:
        series = self.playoff_series.get(round_name) or []
        if not series or not all(s.is_complete for s in series):
            return False
        if round_name != self.current_round:
            return True                     # already done
        if round_name == ROUNDS[-1]:
            self.stanley_cup_champion = series[0].winner
            self.current_round = "complete"
            return True
        through = [s.winner for s in series]
        if round_name == ROUNDS[0]:
            through += self.eastern_teams[:self.byes]
        following = ROUNDS[ROUNDS.index(round_name) + 1]
        ends = [s.end_date for s in series if s.end_date]
        self._pair(through, following,
                   max(ends) + timedelta(days=self.PLAYOFF_REST_DAYS)
                   if ends else None)
        self.current_round = following
        return True

    def play_out(self) -> None:
        """Decide whatever is left, now."""
        while self.stanley_cup_champion is None:
            for series in self.playoff_series[self.current_round]:
                while not series.is_complete:
                    self.simulate_playoff_game(series)
            if not self.advance_to_next_round(self.current_round):
                return


# -- the league's brackets ---------------------------------------------
def brackets(league) -> Dict[str, LeagueBracket]:
    found = getattr(league, "managed_brackets", None)
    if found is None:
        found = league.managed_brackets = {}
    return found


def own_code(gm) -> str:
    """The code of the league the user's club plays in, if it is one of
    these, else ''."""
    code = getattr(getattr(gm, "user_team", None), "league_name", "")
    return code if ml.is_managed(code) else ""


def own_bracket(gm) -> Optional[LeagueBracket]:
    return brackets(gm.league).get(own_code(gm))


def _codes(league) -> List[str]:
    return sorted({t.league_name for t in league.teams
                   if ml.is_managed(t.league_name)})


def _start(gm, code: str) -> Optional[LeagueBracket]:
    """This season's bracket, drawn up once the league has played out."""
    league = gm.league
    bracket = brackets(league).get(code)
    if bracket is not None and bracket.season_year == league.season_year:
        bracket.app = gm
        return bracket
    bracket = LeagueBracket(league, code)
    last = bracket._last_regular_season_date()
    if last is None or last >= gm.current_date \
            or not any(t.games_played for t in bracket.clubs()):
        return None
    bracket.app = gm
    bracket.generate_playoff_bracket()
    brackets(league)[code] = bracket
    return bracket


def _crowned(gm, bracket: LeagueBracket) -> None:
    champion = bracket.stanley_cup_champion
    name = champion.team_name
    title = f"{name} win the {bracket.trophy}"
    final = bracket.playoff_series[ROUNDS[-1]][0]
    loser = final.team2 if final.winner is final.team1 else final.team1
    wins = sorted((final.team1_wins, final.team2_wins), reverse=True)
    text = (f"{title}: they beat {loser.team_name} "
            f"{wins[0]}-{wins[1]} in the final.")
    gm.add_news(text)
    ml.plg.record_champion(gm.league, bracket.code, name, loser.team_name,
                           gm.current_date)
    if own_code(gm) == bracket.code:
        from game_classes import EmailMessage
        mine = champion is gm.user_team
        gm.send_email_to_user(EmailMessage(
            sender=ml.plg.LEAGUES[bracket.code]["name"],
            sender_type="League",
            subject=f"Champions! {title}" if mine else title,
            content=(text + ("\n\nYour club are champions."
                             if mine else "")),
            date_sent=gm.current_date, category="League",
            is_important=True, is_milestone=mine))


def play_day(gm) -> None:
    """Today's playoff games in every league here, and the next round once
    one is over."""
    for code in _codes(gm.league):
        bracket = _start(gm, code)
        if bracket is None or bracket.stanley_cup_champion is not None:
            continue
        live = {s.series_id for s in
                bracket.playoff_series[bracket.current_round]}
        for game in [g for g in gm.league.schedule
                     if isinstance(g, dict) and g.get("series_id") in live
                     and g["date"] == gm.current_date]:
            bracket.try_play_scheduled_game(game["series_id"],
                                            game["series_game"])
        bracket.advance_to_next_round(bracket.current_round)
        if bracket.stanley_cup_champion is not None:
            _crowned(gm, bracket)


def holds_season(gm) -> bool:
    """The user's own playoffs are still on: the year does not end yet."""
    code = own_code(gm)
    if not code:
        return False
    bracket = brackets(gm.league).get(code)
    if bracket is not None and bracket.season_year == gm.league.season_year:
        return bracket.stanley_cup_champion is None
    last = LeagueBracket(gm.league, code)._last_regular_season_date()
    return last is not None and gm.current_date <= last + timedelta(days=1)


def finish(gm) -> None:
    """The year is over: leagues still at it play their playoffs out."""
    for code in _codes(gm.league):
        bracket = _start(gm, code)
        if bracket is not None and bracket.stanley_cup_champion is None:
            bracket.play_out()
            if bracket.stanley_cup_champion is not None:
                _crowned(gm, bracket)


# -- saving --------------------------------------------------------------
def dump(saver, league) -> Dict[str, Any]:
    return {code: saver._serialize_playoff_bracket(SimpleNamespace(
                playoff_bracket=b, season_year=b.season_year))
            for code, b in brackets(league).items()}


def restore(saver, league, data) -> None:
    league.managed_brackets = {}
    for code, saved in (data or {}).items():
        if not saved or not ml.is_managed(code):
            continue
        plain = SimpleNamespace(teams=league.teams)
        saver._restore_playoff_bracket(plain, saved)
        if plain.playoff_bracket is None:
            continue
        bracket = LeagueBracket(league, code)
        for name in ("eastern_teams", "playoff_series", "current_round",
                     "stanley_cup_champion", "_series_seq"):
            setattr(bracket, name, getattr(plain.playoff_bracket, name))
        bracket.season_year = saved.get("season_year")
        for key, rounds in bracket.playoff_series.items():
            for series in rounds:
                series.series_format = bracket.series_length(key)
        league.managed_brackets[code] = bracket
