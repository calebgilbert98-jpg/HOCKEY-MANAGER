# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Fights, payback and bad blood for the engines without a penalty desk
of their own: quick sim (bulk_event_model) and Watch
(spatial_hockey_engine).

The rules all live in physicality.py and are the same ones the full sim
plays by: who goes, who answers, who wins, what it costs, and what is
owed the next time two clubs meet. This module only keeps one game's
state in the shape those rules read, and holds every lasting effect until
``settle`` -- a game that is abandoned or never recorded leaves no trace.
"""

import random

import physicality as _ph
from composite_events import EventContext

#: Share of a quick or watched game's injuries that somebody caused. Those
#: engines roll the whole injury load at once; in full sim about two in
#: five come off a hit (0.17 of 0.41 a game, 2027-01-01).
HIT_SHARE = 0.4
#: A dirty hit hurts twice as often as a clean one (full sim's table).
DIRTY_INJURY_MULT = 2.0
REGULATION = 3600.0


class FightNight(EventContext):
    """One game's circumstances, temper included."""

    def __init__(self, home_team, away_team, rivalries=None,
                 is_playoff=False, series_game=0, rng=None, league=None,
                 live=True):
        super().__init__(home_team, away_team, rivalries, is_playoff)
        self.fight_rng = rng or random
        self.league = league
        #: False for an exhibition: nothing owed is paid, nothing is kept.
        self.live = live
        self.preseason = not live
        self.fights, self.story = [], []
        #: victim id -> (hitter, dirty): the injuries somebody caused.
        self.hurt = {}
        self._live_heat = 0.0
        self._fight_spark, self._fight_log, self._receipts = {}, [], []
        self._payback_live = None
        #: The brawl, if there was one, and {club name: goalie in net}.
        self.brawl, self.goalies, self._in_brawl = None, {}, False
        self._units, self._settled, self._ordered = {}, False, {}
        self._clubs = {p.id: t for t in (home_team, away_team)
                       for p in t.roster}
        from reputation_system import game_tension
        self.tension = game_tension(home_team, away_team, self.rivalries,
                                    is_playoff=is_playoff,
                                    series_game=series_game)
        try:        # the same building full sim plays in
            from arena_atmosphere import pregame_crowd
            self.crowd = pregame_crowd(
                home_team, away_team, is_playoff=is_playoff,
                series_game=max(1, series_game),
                rivalry_heat=_ph.rivalry_heat_between(
                    self.rivalries, home_team, away_team),
                fan_sentiment=getattr(home_team, "fan_sentiment", None))
        except Exception:
            self.crowd = None
        self._temper = _ph.personnel_fight_mult(home_team.roster,
                                                away_team.roster)
        self._orders(period=1)
        _ph.load_paybacks(self)

    # -- what physicality.py asks of a game --------------------------------
    def _live_tension(self):
        return min(100.0, self.tension + self._live_heat)

    def _get_on_ice(self, team):
        return self._units.get(team.team_name, ())

    def _get_player_team(self, player):
        return self._clubs.get(getattr(player, "id", None))

    def _find_head_coach(self, team):
        return getattr(team, "head_coach", None)

    def _log_event(self, text, kind="FIGHT"):
        self.story.append((_ph._elapsed(self), text))

    def _emit_pbp(self, *_args, **_kw):
        """The engine shows the fight itself (see ``tick``)."""

    def _maybe_brawl(self, trigger):
        """A fight can be the spark, by the rule full sim has."""
        if self.brawl is not None or self._in_brawl or not self.live:
            return
        from reputation_system import brawl_probability
        if self.fight_rng.random() < brawl_probability(
                self._live_tension(), is_playoff=self.is_playoff,
                ordered=any(self._ordered.values()),
                blowout=abs(self.home_score - self.away_score) >= 3,
                period=self.period):
            self._run_brawl(trigger)

    def _run_brawl(self, trigger):
        """Everybody out there finds somebody."""
        import line_brawl
        busy = {p.id for f in self.fights[-1:]
                for p in (f["player"], f["opponent"])}
        home, away = ([p for p in self._get_on_ice(t) if p.id not in busy
                       and "GOAL" not in str(p.primary_position).upper()]
                      for t in (self.home_team, self.away_team))
        pairs = line_brawl.pair_up(self, home, away)
        if self.brawl is not None or not pairs:
            return
        self._in_brawl = True
        for h, a in pairs:
            self._book_fight_pair(h, self.home_team, a, self.away_team)
        nets = [self.goalies.get(t.team_name)
                for t in (self.home_team, self.away_team)]
        goalies = None
        if line_brawl.goalies_go(self, *nets):
            winner = _ph.fight_outcome(nets[0], nets[1], self,
                                       self.home_team, self.away_team)[0]
            goalies = (nets[0], nets[1], winner)
        self._in_brawl = False
        self.brawl = {"trigger": trigger, "pairs": pairs,
                      "goalies": goalies, "period": self.period,
                      "men": home + away}
        _ph._heat(self, 10.0)
        self._log_event("LINE BRAWL! " + line_brawl.headline(
            self.home_team, self.away_team, pairs, goalies) + ".", "BRAWL")

    def _book_fight_pair(self, player, team, opponent, other_team):
        winner, loser, method = _ph.fight_outcome(
            player, opponent, self, team, other_team)
        heated = (self._live_tension() >= 65.0 or _ph.rivalry_heat_between(
            self.rivalries, self.home_team, self.away_team) >= 40.0)
        club = None if winner is None else (
            team if winner is player else other_team)
        if club is not None:
            _ph.apply_fight_spark(self, club, heated=heated)
        _ph._heat(self, 8.0 if heated else 6.0)
        self.fights.append({
            "player": player, "team": team, "opponent": opponent,
            "other_team": other_team, "winner": winner, "loser": loser,
            "winner_team": club, "method": method, "period": self.period,
            "clock": self.clock, "debt": self._payback_live})
        self._maybe_brawl("a fight")

    # -- the night ----------------------------------------------------------
    def _orders(self, period):
        """A coach who sends his men out doubles the odds, as in full sim."""
        from reputation_system import order_punishment
        diff = self.home_score - self.away_score
        for team, opponent, edge in (
                (self.home_team, self.away_team, diff),
                (self.away_team, self.home_team, -diff)):
            coach = self._find_head_coach(team)
            if coach is not None and not self._ordered.get(team.team_name):
                self._ordered[team.team_name] = order_punishment(
                    coach, team, {
                        "score_diff": edge, "period": period,
                        "is_playoff": self.is_playoff, "opponent": opponent,
                        "tension": self._live_tension()})["ordered"]

    def tick(self, seconds, home_unit, away_unit):
        """``seconds`` of hockey with these skaters out. Returns the
        fights that broke out. Nobody fights in overtime."""
        if self.period > 3 or not home_unit or not away_unit:
            return []
        before = len(self.fights)
        self._units = {self.home_team.team_name: home_unit,
                       self.away_team.team_name: away_unit}
        if self.period == 3 and "third" not in self._ordered:
            self._ordered["third"] = False
            self._orders(period=3)
        if self._live_heat:
            _ph.decay_heat(self, seconds)
        if self._receipts:
            _ph.tick_receipts(self)
        import bad_blood
        bad_blood.chirp(self, seconds, home_unit, away_unit)
        from reputation_system import fight_probability
        odds = fight_probability(
            self._live_tension(), is_playoff=self.is_playoff,
            ordered=any(self._ordered.values()),
            personnel_mult=self._temper)
        if self.fight_rng.random() < odds * seconds / REGULATION:
            sides = [(self.home_team, home_unit), (self.away_team, away_unit)]
            self.fight_rng.shuffle(sides)
            (team, men), (other, rest) = sides
            player = _ph.pick_fight_instigator(
                list(men), heat=self._live_heat,
                rivalry=_ph.rivalry_heat_between(
                    self.rivalries, self.home_team, self.away_team),
                sim=self)
            self._book_fight_pair(
                player, team, _ph.pick_willing_combatant(
                    list(rest), foe=player, sim=self), other)
        return self.fights[before:]

    def scored(self, scorer, team, foes):
        """A goal, for the engines that keep their own score."""
        import bad_blood
        opp = self.away_team if team is self.home_team else self.home_team
        return bad_blood.goal(self, scorer, team, opp, foes)

    def spark(self, team):
        """The lift a won fight gives his bench, on a goal chance."""
        return (_ph.fight_spark_mult(self, team) if self._fight_spark
                else 1.0)

    def injured_by(self, hitter, victim):
        """A man went down in a check. Was it the check, and was it
        clean? Opens a debt when his bench thinks it was meant."""
        rng = self.fight_rng
        if hitter is None or rng.random() >= HIT_SHARE:
            return
        from simulation import HitType
        dirty = rng.random() < DIRTY_INJURY_MULT * _ph.dirty_hit_chance(
            hitter, victim, self)
        self.hurt[victim.id] = (hitter, dirty)
        _ph.maybe_open_receipt(
            self, hitter, victim,
            HitType.BOARDING if dirty else HitType.BODY_CHECK,
            2 if rng.random() < 0.15 else 1)

    def remember(self, victim, games, injury):
        """The injury is booked: both clubs remember who did it."""
        hitter, dirty = self.hurt.get(victim.id, (None, False))
        if hitter is not None and self.live:
            _ph.remember_injury(
                self, hitter, victim, games,
                f"{hitter.full_name} injured {victim.full_name} ({injury}) "
                f"with a {'dirty' if dirty else 'body check'} hit")

    def wear(self):
        """What tonight takes out of everybody's legs (game_intensity)."""
        import game_intensity
        return game_intensity.wear(self)

    def pairs(self):
        """Who fought whom, by name."""
        return [(f["player"].full_name, f["opponent"].full_name)
                for f in self.fights]

    def settle(self):
        """The game counts: stats, injuries, fines, suspensions, and what
        the two clubs will remember. Once."""
        if self._settled or not self.live:
            return
        self._settled = True
        for fight in self.fights:
            self.period, self.clock = fight["period"], fight["clock"]
            a, team = fight["player"], fight["team"]
            b, other = fight["opponent"], fight["other_team"]
            for man in (a, b):
                man.stats.fights = int(
                    getattr(man.stats, "fights", 0) or 0) + 1
            _ph.store_fight(self, a, team, b, other, fight["winner"],
                            fight["method"])
            self._payback_live = fight["debt"]
            fight["cost"] = _ph.apply_fight_consequences(
                self, a, team, b, other, fight["winner"], fight["loser"],
                fight["method"], instigator=a)
            self._payback_live = None
        if self.brawl is not None:
            import line_brawl
            for man in self.brawl["men"]:       # misconducts all round
                line_brawl.book(man, 10)
            for man in (self.brawl["goalies"] or ())[:2]:
                line_brawl.book(man, 5, fight=True)
            line_brawl.remember(self, self.brawl["pairs"],
                                self.brawl["goalies"])
        _ph.settle_receipts(self)
