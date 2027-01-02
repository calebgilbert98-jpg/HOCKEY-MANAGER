# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Arena atmosphere: the crowd as a real, two-sided factor.

Design (Muck, 2026-09-28): the crowd must fit into the engine's scaling of all
factors -- it can be positive OR negative depending on team and circumstances.
Big games matter, home advantage matters, but a nervous or toxic building
tightens grips just like real life.

Two channels, both cheap:
  1. energy 0-100  -- how loud/engaged the building is. Feeds the existing
     tension/intensity channel (a loud barn raises everyone's pulse).
  2. mood -100..+100 (home perspective) -- is the building behind the home
     team (+) or nervous/toxic (-)? Scales finishing asymmetrically:
     a jacked crowd lifts the home side; a booing one drags it; a loud
     hostile barn rattles *young* visitors while veterans shrug.

Crowd is live: goals swing energy and mood during the game, so a 3rd-period
comeback bid in a playoff barn actually feels different from a flat Tuesday
in October.

Integration points:
  - pregame_crowd(...)        -> called once per game, pre-sim.
  - live_crowd_update(state, ...) -> called on goals in both sims.
  - crowd_effects(...)        -> (home_mult, away_mult) finishing multipliers,
                                 home in [0.97, 1.05], away in
                                 [0.96, 1.03]. Feed through the
                                 existing team_boost channel in the quick sim,
                                 and as ctx fields in the deep sim.
Everything is defensive: missing teams/ledger/rosters degrade to a quiet
neutral building, never raise.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# The playoff race (Chris, 2026-12-31): late games near the line matter more
# ---------------------------------------------------------------------------

SEASON = 82
RACE_GAMES = 20     # it starts to count with this many left, slowly
RACE_GAP = 8.0      # points from the line where a club is out of it, or safe


def mark_playoff_race(league: Any) -> None:
    """Stamp each NHL club's stake in the race, 0 to 1, for the games about
    to be played. How late it is, times how near the line the club sits."""
    clubs = [t for t in getattr(league, "teams", None) or ()
             if getattr(t, "league_name", "") == "National Hockey League"]
    conferences: Dict[Any, List[Any]] = {}
    for team in clubs:
        conferences.setdefault(getattr(team, "conference", ""),
                               []).append(team)
    for teams in conferences.values():
        teams.sort(key=lambda t: -float(getattr(t, "points", 0) or 0))
        for place, team in enumerate(teams):
            team.playoff_race = 0.0
            left = SEASON - int(getattr(team, "games_played", 0) or 0)
            if len(teams) < 9 or not 0 < left <= RACE_GAMES:
                continue
            # The men in look over their shoulder, the others look up.
            line = teams[8] if place < 8 else teams[7]
            gap = abs(float(getattr(team, "points", 0) or 0)
                      - float(getattr(line, "points", 0) or 0))
            if gap > 2 * left:
                continue                # settled
            late = min(1.0, (RACE_GAMES + 1 - left) / 15.0)
            team.playoff_race = round(
                late * max(0.0, 1.0 - gap / RACE_GAP), 3)


# ---------------------------------------------------------------------------
# Pregame crowd
# ---------------------------------------------------------------------------

def _town(team: Any) -> float:
    from where_to_live import ORDINARY_TOWN, hockey_town
    try:
        return hockey_town(team)
    except Exception:
        return ORDINARY_TOWN


def _going(team: Any) -> float:
    """-0.5 to 0.5: how the season is going, once there is one."""
    try:
        games = int(getattr(team, "games_played", 0) or 0)
        if games < 8:
            return 0.0
        points = (2.0 * float(getattr(team, "wins", 0) or 0)
                  + float(getattr(team, "ot_losses", 0) or 0))
        # A .560 club is an ordinary one: the overtime point.
        return max(-0.5, min(0.5, points / (2.0 * games) - 0.56))
    except Exception:
        return 0.0


def crowd_shift(player: Any, sim: Any) -> float:
    """Composite points the building gives or costs one man. His own crowd
    lifts him while it is behind him. When it turns, and in somebody
    else's loud barn, it depends on his nerve: some tighten up, and some
    enjoy it. About nothing for an ordinary man in an ordinary place."""
    crowd = getattr(sim, "crowd", None)
    if not crowd:
        return 0.0
    from attribute_composites import nerve_of
    loud = max(0.0, min(1.0, crowd["energy"] / 100.0))
    mood = max(-1.0, min(1.0, crowd["mood"] / 100.0))
    weight = 0.5 + 0.8 * crowd.get("town", 0.65)
    at_home = getattr(player, "team_name", "") == getattr(
        getattr(sim, "home_team", None), "team_name", None)
    if at_home and mood >= 0.0:
        return 0.35 * loud * mood * weight
    nerve = nerve_of(player)
    if at_home:
        return 1.2 * loud * -mood * weight * (nerve - 0.25)
    return 1.1 * loud * max(0.0, mood) * weight * (nerve - 0.1)


def pregame_crowd(home_team: Any, away_team: Any, ledger: Any = None,
                  is_playoff: bool = False, series_game: int = 1,
                  elimination_game: bool = False,
                  milestone_home: bool = False,
                  ceremony: bool = False,
                  outdoor: bool = False,
                  rivalry_heat: float = 0.0,
                  fan_sentiment: Optional[float] = None,
                  fan_fav_names: Optional[List[str]] = None,
                  hated_returnee_names: Optional[List[str]] = None) -> Dict[str, Any]:
    """Compute the crowd state at puck drop.

    energy: 0-100 loudness/engagement.
    mood:   -100..+100 from the HOME team's perspective (+ = behind them).
    drivers: short human labels for presentation ("Playoff Game 5", ...).
    big_game: True when the night genuinely matters (drives hype headlines).

    rivalry_heat: 0-100 bad blood between the clubs (reputation system).
    Grudge games are louder before puck drop -- this is the atmosphere
    half of the rivalry loop (the engine half reads heat for hits/fights).

    fan_sentiment: 0-100 persistent fanbase mood (fan_sentiment module).
    A happy fanbase is louder and more behind its team; a disgruntled one
    makes the building nervous. None = skip (legacy callers unaffected).

    fan_fav_names: home-team fan favourites dressing tonight -- the
    building buzzes for its heroes.

    hated_returnee_names: away players the home fans haven't forgiven
    (simmering fan hate, reputation system) -- a hostile buzz.
    """
    drivers: List[str] = []
    energy = 38.0
    mood = 30.0          # a home crowd starts wanting to cheer
    big_game = False

    home_name = _team_name(home_team)
    away_name = _team_name(away_team)

    # --- memory: the ledger knows this matchup's story ---------------------
    mem_weight = 0.0
    if ledger is not None and home_name and away_name:
        try:
            mem_weight = float(ledger.memory_weight(home_name, away_name) or 0.0)
        except Exception:
            mem_weight = 0.0
    if mem_weight >= 70.0:
        energy += 12.0
        mood += 8.0
        drivers.append("Bad blood in this building")
        big_game = True
    elif mem_weight >= 40.0:
        energy += 6.0
        mood += 4.0
        drivers.append("History between these two")

    # --- rivalry heat: the grudge-match boost --------------------------------
    # The ledger path above reads narrative memory; this reads the rivalry
    # system's intensity (playoff wars, declared hate, regional bad blood).
    # They stack on energy but share one driver label.
    try:
        _rh = float(rivalry_heat or 0.0)
    except Exception:
        _rh = 0.0
    if _rh >= 65.0:
        energy += 10.0
        mood += 6.0
        if "Bad blood in this building" not in drivers:
            drivers.append("Bad blood in this building")
        big_game = True
    elif _rh >= 35.0:
        energy += 5.0
        mood += 3.0
        drivers.append("Heated rivalry")

    # --- playoff ramp ------------------------------------------------------
    if is_playoff:
        big_game = True
        energy += 10.0
        mood += 12.0
        drivers.append(f"Playoff Game {max(1, series_game)}")
        energy += min(10.0, max(0, series_game - 1) * 1.5)   # deeper = louder
        if elimination_game:
            energy += 8.0
            mood += 8.0
            drivers.append("Elimination game")
        if series_game >= 7:
            energy += 6.0
            mood += 6.0
            drivers.append("Game 7")

    # --- the playoff race: about half a playoff night at most ---------------
    race = float(getattr(home_team, "playoff_race", 0.0) or 0.0)
    if race > 0.0 and not is_playoff:
        energy += 6.0 * race
        mood += 6.0 * race
        if race >= 0.5:
            drivers.append("Playoff race")
            big_game = True

    # --- special nights ----------------------------------------------------
    if milestone_home:
        energy += 6.0
        mood += 10.0
        drivers.append("Milestone night")
    if ceremony:
        energy += 8.0
        mood += 10.0
        drivers.append("Pregame ceremony")

    # --- outdoor games: the loudest night of the regular season --------------
    if outdoor:
        energy += 10.0
        mood += 6.0
        drivers.append("Outdoor game")
        big_game = True

    # --- home-team form: a losing skid makes the building nervous -----------
    skid = _home_skid(home_team)
    if skid >= 4:
        mood -= 18.0
        drivers.append("Restless after %d straight losses" % skid)
    elif skid == 3:
        mood -= 8.0

    # --- home win streak: the building believes (D34 mirror of the skid) -----
    streak = _home_streak(home_team)
    if streak >= 4:
        energy += 8.0
        mood += 10.0
        drivers.append("Winners of %d straight" % streak)
    elif streak == 3:
        energy += 4.0
        mood += 5.0

    # --- what kind of town it is ---------------------------------------------
    # A mecca is loud on any Tuesday and lets its own men hear it when they
    # lose. A fair-weather market turns up, and turns loud, for winners.
    town, going = _town(home_team), _going(home_team)
    energy += (town - 0.65) * 24.0 + (1.0 - town) * going * 34.0
    if going < 0.0:
        mood += going * town * 70.0
        if town >= 0.8 and going <= -0.12:
            drivers.append("A demanding crowd")
        elif town <= 0.5 and going <= -0.12:
            drivers.append("A quiet, fair-weather crowd")
    elif going >= 0.12 and town <= 0.5:
        drivers.append("The winners are in fashion")

    # --- persistent fan sentiment: the slow stock beneath the night (D34) ----
    # A fanbase that loves its team is louder and more forgiving; one that
    # has turned makes the building nervous. 60 = content baseline.
    if fan_sentiment is not None:
        try:
            _fs = float(fan_sentiment)
            mood += (_fs - 60.0) * 0.45
            energy += (_fs - 60.0) * 0.25
            if _fs >= 80.0:
                drivers.append("The faithful are buzzing")
            elif _fs <= 35.0:
                drivers.append("A restless, edgy building")
        except Exception:
            pass

    # --- fan favourites: the building buzzes for its heroes (D34) ------------
    try:
        _favs = [str(n) for n in (fan_fav_names or []) if n][:3]
    except Exception:
        _favs = []
    if _favs:
        energy += 4.0 + 2.0 * min(3, len(_favs))
        mood += 4.0
        drivers.append("Buzzing for %s" % _favs[0] +
                       (" (+%d more)" % (len(_favs) - 1) if len(_favs) > 1 else ""))

    # --- simmering hate: still not forgiven in this barn (D39) ----------------
    # Smaller than the first homecoming (reputation_system): the story has
    # cooled but the booing still lifts the building's edge.
    try:
        _hated = [str(n) for n in (hated_returnee_names or []) if n][:3]
    except Exception:
        _hated = []
    if _hated:
        energy += 6.0
        mood += 3.0
        drivers.append("Still not forgiven: %s" % _hated[0] +
                       (" (+%d more)" % (len(_hated) - 1) if len(_hated) > 1 else ""))

    # Club finances (Item 4): pricing decides how full the building
    # is, and a full building is a loud one. A priced-out barn
    # (fill ~0.65) loses ~7 energy; a sellout gains ~3.
    try:
        import club_finances as _cf_atm
        _fill = _cf_atm.expected_fill(home_team, away_team,
                                      playoff=is_playoff)
        energy += (_fill - 0.90) * 30.0
        if _fill >= 0.99:
            drivers.append("Sellout crowd")
        elif _fill <= 0.68:
            drivers.append("Plenty of empty seats")
    except Exception:
        pass

    energy = max(8.0, min(97.0, energy))
    mood = max(-90.0, min(95.0, mood))
    return {
        "energy": energy,
        "mood": mood,          # home perspective
        "town": town,          # how much the place lives its hockey
        "drivers": drivers,
        "big_game": big_game,
    }


# ---------------------------------------------------------------------------
# Live crowd: call on every goal (both sims)
# ---------------------------------------------------------------------------

def live_crowd_update(state: Dict[str, Any], scorer_is_home: bool,
                      home_score: int, away_score: int,
                      period: int = 1,
                      scorer_is_fan_favourite: bool = False) -> None:
    """Mutate a pregame_crowd dict in place after a goal.

    Real-life shape: home goals erupt the building (bigger when they cut into
    a deficit -- the comeback lift), away goals quiet it and make it nervous,
    especially when the visitors take a late lead.

    scorer_is_fan_favourite: a goal from a fan favourite gets the extra
    roar -- the building's hero scores.
    """
    try:
        energy = float(state.get("energy", 50.0))
        mood = float(state.get("mood", 30.0))
    except Exception:
        return

    if scorer_is_home:
        was_down = home_score < away_score + 1  # scored while trailing/tied
        deficit_before = (away_score - home_score) + 1
        energy += 7.0
        mood += 10.0
        if scorer_is_fan_favourite:
            # the building's hero scores: the extra roar
            energy += 4.0
            mood += 5.0
        if was_down and deficit_before >= 2:
            # cutting into a multi-goal deficit: the building erupts
            energy += 5.0
            mood += 8.0
    else:
        energy -= 3.0
        mood -= 8.0
        if period >= 3 and away_score == home_score + 1:
            # the go-ahead goal: visitors take a late lead: nervous building
            mood -= 14.0
            energy += 4.0     # nervous noise is still noise

    state["energy"] = max(5.0, min(100.0, energy))
    state["mood"] = max(-95.0, min(100.0, mood))


# ---------------------------------------------------------------------------
# On-ice effects
# ---------------------------------------------------------------------------

def crowd_effects(energy: float, mood: float,
                  away_avg_age: Optional[float] = None) -> Tuple[float, float]:
    """(home_mult, away_mult): finishing multipliers from the crowd.

    home_mult: 1 + 0.02 * (energy/100) * (mood/100).
        Loud + behind you  -> up to +2%.  Loud + toxic/nervous -> down to -2%.
    away_mult: hostile barns rattle YOUNG visitors; veterans shrug.
        1 - 0.02 * hostile * youth, where hostile = energy * max(0,mood) / 1e4
        and youth = 1 for avg age <= 26, 0 for >= 28.5, linear between.
    On top of a base edge of 1.020 / 0.985. Clamped to [0.97, 1.05] home
    and [0.96, 1.03] away -- the crowd is a factor, never the game.
    """
    try:
        e = max(0.0, min(100.0, float(energy))) / 100.0
        m = max(-1.0, min(1.0, float(mood) / 100.0))
    except Exception:
        return (1.0, 1.0)

    # Base home-ice edge (followup 2026-12-24): crowd-only diff was
    # ~0.45% (+0.01 goals); GameSim season home/away goals were equal
    # and AdvGS -0.07, vs lightweight +0.13. Shared base 1.020/0.985
    # (~+0.09 goal diff) under the crowd swing, both engines.
    home_mult = 1.020 + 0.02 * e * m

    hostile = e * max(0.0, m)
    youth = 0.5
    try:
        if away_avg_age is not None:
            a = float(away_avg_age)
            youth = max(0.0, min(1.0, (28.5 - a) / 2.5))
    except Exception:
        pass
    away_mult = 0.985 - 0.02 * hostile * youth

    home_mult = max(0.97, min(1.05, home_mult))
    away_mult = max(0.96, min(1.03, away_mult))
    return (home_mult, away_mult)


def crowd_hype_for_tension(energy: float, mood: float) -> float:
    """Map crowd state onto the 0-100 hype scale the tension engine takes.

    Loud buildings raise everyone's pulse regardless of mood -- even a
    nervous barn is intense. Baseline ~50 for a normal night.
    """
    try:
        e = max(0.0, min(100.0, float(energy)))
        m = abs(max(-100.0, min(100.0, float(mood))))
    except Exception:
        return 50.0
    return max(0.0, min(100.0, 30.0 + 0.55 * e + 0.15 * m))


# ---------------------------------------------------------------------------
# Helpers (all defensive)
# ---------------------------------------------------------------------------

def _team_name(team: Any) -> str:
    try:
        return str(getattr(team, "team_name", "") or "")
    except Exception:
        return ""


def _home_skid(home_team: Any) -> int:
    """Consecutive losses heading into tonight, 0 when unknown."""
    try:
        results = getattr(home_team, "recent_results", None)
        if not results:
            return 0
        skid = 0
        for r in reversed(results):  # newest result is last
            r = str(r).upper()
            if r.startswith(("L", "OTL", "SOL")) or "LOSS" in r:
                skid += 1
            else:
                break
        return skid
    except Exception:
        return 0


def _home_streak(home_team: Any) -> int:
    """Consecutive wins heading into tonight, 0 when unknown (D34)."""
    try:
        results = getattr(home_team, "recent_results", None)
        if not results:
            return 0
        streak = 0
        for r in reversed(results):  # newest result is last
            r = str(r).upper()
            if r.startswith("W") or "WIN" in r:
                streak += 1
            else:
                break
        return streak
    except Exception:
        return 0


def roster_avg_age(team: Any) -> Optional[float]:
    """Average roster age; None when the roster isn't readable."""
    try:
        roster = getattr(team, "roster", None) or []
        ages = [float(getattr(p, "age", 0) or 0) for p in roster]
        ages = [a for a in ages if 16.0 < a < 50.0]
        if not ages:
            return None
        return sum(ages) / len(ages)
    except Exception:
        return None


def actor_crowd_mood(home_team: Any, actor_team: Any, home_mood: float) -> float:
    """Mood from the actor's team's perspective (+ = crowd behind them)."""
    try:
        if _team_name(actor_team) and _team_name(actor_team) == _team_name(home_team):
            return float(home_mood)
        return -float(home_mood)
    except Exception:
        return 0.0
