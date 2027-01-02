# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Pests, showmen, hot heads, and the men who can't stand them.

Chris, 2027-01-02: confidence and personality decide who chirps, who rubs
a goal in and who loses his temper over it. A celebration only gets a
club hot when there is a reason: the man who hurt their star scores in a
comeback in their building. How hot depends on the men who have to watch
it, and what is left over is there the next time the clubs meet.

One set of rules for the three engines. They hand over goals (``goal``)
and dead time (``chirp``); everything here acts through what they already
share: the heat of the night (fights), a man's composites (penalties and
play), and the record two clubs keep of each other. Nothing lasting is
written before ``settle``.
"""
import physicality as _ph

#: Below this nobody takes a celebration personally.
INSULT = .30
#: Looks at a chirp per period, and how long a man stews over one.
STEW = 480.0
#: Heat one goal can add, on the 0-40 scale a fight adds 6-8 to.
GOAL_HEAT = 9.0


def _n(player, name, default=60.0) -> float:
    value = getattr(player, name, None)
    return float(default if value is None else value) / 100.0


def _clamp(value, low=0.0, high=1.0) -> float:
    return max(low, min(high, value))


def _name(player) -> str:
    return getattr(player, "full_name", None) or "A player"


def _drama(player) -> float:
    from reputation_system import controversy_baseline
    return controversy_baseline(player) / 100.0


# --- who he is --------------------------------------------------------------

def pest(player) -> float:
    """0-1: how much he lives under other people's skin. It takes the
    character for it, and the confidence to keep doing it."""
    from controversy_system import instigation_tendency
    nerve = 1.0 + 1.3 * (_n(player, "confidence") - .70) \
        + .4 * (_n(player, "flair") - .70)
    return _clamp(instigation_tendency(player) * nerve)


def showman(player) -> float:
    """0-1: how big he goes when he scores."""
    raw = (.34 * _n(player, "flair") + .30 * _n(player, "confidence")
           + .24 * _drama(player) + .12 * _n(player, "selfishness", 45))
    return _clamp((raw - .42) / .32)


def hot_head(player) -> float:
    """0-1: how easily he loses it. Near 0 is calm and collected."""
    raw = (.34 * (1 - _n(player, "composure")) + .22 * (
        1 - _n(player, "discipline")) + .14 * (1 - _n(player, "focus"))
        + .20 * _n(player, "aggressiveness", 50) + .10 * _drama(player))
    return _clamp((raw - .20) / .40)


def old_school(player) -> float:
    """0-1: the opposite man, who can't stand that act and remembers it."""
    raw = (.30 * _n(player, "teamwork") + .25 * _n(player, "leadership")
           + .25 * _n(player, "discipline") + .20 * (1 - _drama(player)))
    return _clamp((raw - .68) / .20)


# --- under his skin ---------------------------------------------------------

def rattle(sim, victim, by, amount) -> None:
    """He is thinking about that man now, and not about the game."""
    skins = sim.__dict__.setdefault("_under_skin", {})
    until, was, _ = skins.get(victim.id, (0.0, 0.0, None))
    now = _ph._elapsed(sim)
    left = was if until > now else 0.0
    skins[victim.id] = (now + STEW, _clamp(left + amount), by)


def rattled(sim, player, by=None) -> float:
    """0-1: how much somebody is under his skin right now (``by``: this
    man in particular)."""
    skins = getattr(sim, "_under_skin", None)
    if not skins:
        return 0.0
    until, amount, who = skins.get(getattr(player, "id", None),
                                   (0.0, 0.0, None))
    if not amount or until <= _ph._elapsed(sim):
        return 0.0
    if by is not None and getattr(who, "id", None) != by.id:
        return 0.0
    return amount


def skin_shift(sim, player, kind) -> float:
    """Composite points it costs him: careless penalties first, then his
    game. He also hits harder."""
    amount = rattled(sim, player)
    return amount * {"discipline": -1.6, "offense": -.5, "defense": -.5,
                     "physical": .4}.get(kind, 0.0)


# --- chirping ---------------------------------------------------------------

def _club_heat(sim) -> float:
    return _ph.rivalry_heat_between(getattr(sim, "rivalries", None),
                                    sim.home_team, sim.away_team) / 100.0


def takes_bait(sim, target, by) -> float:
    """The chance a chirp lands. The night makes everyone easier to
    reach, a calm man hardly."""
    from composite_events import feud_between
    temper = hot_head(target)
    odds = .06 + .72 * temper
    odds *= 1.0 + .4 * _club_heat(sim) + .012 * float(
        getattr(sim, "_live_heat", 0.0) or 0.0)
    if feud_between(sim, by, target):
        odds *= 1.4
    return _clamp(odds, 0.02, .95)


def pick_target(sim, men, by):
    """Whoever is worth getting to: a star, or a man known to bite."""
    from composite_events import feud_between
    men = [p for p in men if not _ph_goalie(p)]
    if not men:
        return None
    weights = [(.3 + max(0.0, _ph._overall(p) - 60) / 40)
               * (.5 + hot_head(p)) * (2.5 if feud_between(sim, by, p) else 1)
               for p in men]
    return _ph._dice(sim).choices(men, weights=weights, k=1)[0]


def _ph_goalie(player) -> bool:
    return "GOAL" in str(getattr(player, "primary_position", "")).upper()


def chirp(sim, seconds, home_unit, away_unit) -> None:
    """Dead time between whistles, for the engines without a whistle desk
    (full sim has its own in controversy_system)."""
    rng = _ph._dice(sim)
    sides = [(home_unit, away_unit), (away_unit, home_unit)]
    for men, foes in sides:
        if not men or not foes:
            continue
        by = rng.choice(list(men))
        odds = .9 * pest(by) * (1.0 + .6 * _club_heat(sim)
                                + (.2 if sim.is_playoff else 0.0))
        if rng.random() >= odds * seconds / 1200.0:
            continue
        target = pick_target(sim, foes, by)
        if target is None:
            continue
        if rng.random() < takes_bait(sim, target, by):
            rattle(sim, target, by, .45 + .35 * hot_head(target))
            _ph._heat(sim, 1.5)
            sim._log_event(f"{_name(by)} is in {_name(target)}'s "
                           "ear, and it's working.", "HIT")


# --- the goal ---------------------------------------------------------------

def _grievance(sim, scorer, opp):
    """(0-2, words): why this man, of all men, scoring on them stings."""
    score, why = 0.0, ""
    owed = [d for d in getattr(sim, "_receipts", None) or ()
            if d.get("hitter") is scorer]
    hurt = next((d.get("victim") for d in owed if d.get("victim")), None)
    hurt_name = getattr(hurt, "full_name", "")
    feud = _ph._club_feud(getattr(sim, "rivalries", None),
                          sim.home_team, sim.away_team) or {}
    for debt in feud.get("paybacks") or ():
        if debt.get("hitter_id") == str(scorer.id):
            owed, hurt_name = [debt], hurt_name or debt.get("victim", "")
            hurt = hurt or next((p for p in opp.roster if str(p.id)
                                 == debt.get("victim_id")), None)
    if owed:
        score += 1.0 + (.3 if hurt is not None
                        and _ph._overall(hurt) >= 85 else 0.0)
        why = f"the man who hurt {hurt_name or 'their teammate'}"
    personal = 0.0
    mine = ("player", str(scorer.id))
    theirs = {("player", str(p.id)) for p in opp.roster}
    for r in getattr(sim, "rivalries", None) or ():
        if r.get("kind") == "player_player":
            pair = [tuple(map(str, r["a"])), tuple(map(str, r["b"]))]
            if mine in pair and (set(pair) - {mine}) & theirs:
                personal = max(personal, float(r.get("intensity", 0)) / 100)
    if personal and not owed:
        why = "a man with history in this matchup"
    # Two clubs that hate each other: anybody will do, a little.
    return score + .7 * personal + .45 * _club_heat(sim), why


def _moment(sim, team) -> tuple:
    """(0-1.5, words): what the goal did to the game. ``goal`` is asked
    after the score has changed."""
    home = team is sim.home_team
    mine = sim.home_score if home else sim.away_score
    other = sim.away_score if home else sim.home_score
    down = sim.__dict__.setdefault("_worst_deficit", {})
    before = mine - 1 - other
    for name, diff in ((team.team_name, before), (
            (sim.away_team if home else sim.home_team).team_name, -before)):
        down[name] = min(down.get(name, 0), diff)
    size, words = 0.0, []
    if down[team.team_name] <= -2 and mine >= other:
        size += .55
        words.append("in the comeback")
    period = int(getattr(sim, "period", 1) or 1)
    if period >= 4:
        size += .6
        words.append("in overtime")
    elif period == 3 and abs(mine - other) <= 1:
        size += .35
        words.append("late")
    if not home:
        size += .2
        words.append("in their building")
    if getattr(sim, "is_playoff", False):
        size += .2
    return size, " ".join(words), before >= 3


def goal(sim, scorer, team, opp, foes) -> dict:
    """He scored. Does he let them know, and can they live with it?
    Returns what happened; ``foes`` are the men on the ice against him."""
    out = {"big": False, "insult": 0.0, "heat": 0.0}
    if scorer is None or getattr(sim, "preseason", False):
        return out
    size, words, rout = _moment(sim, team)
    grief, why = _grievance(sim, scorer, opp)
    rng = _ph._dice(sim)
    if rng.random() >= _clamp(.03 + showman(scorer) * (
            .18 + .30 * size + .22 * min(1.0, grief)), high=.9):
        return out
    out["big"] = True
    # Joy is not an insult. It takes a grievance, or running it up.
    insult = grief * (.45 + size) + (.35 if rout else 0.0)
    talks = rng.random() < pest(scorer) * (1.0 + min(1.0, grief))
    if talks:
        insult = insult * 1.4 + .15
    out["insult"], out["talks"] = insult, talks
    if insult < INSULT:
        sim._log_event(f"{_name(scorer)} enjoys that one.", "GOAL")
        return out
    men = [p for p in foes or () if not _ph_goalie(p)] or [
        p for p in opp.roster if not _ph_goalie(p)][:5]
    tempers = [hot_head(p) for p in men]
    # One steady leader out there keeps the rest on the bench.
    steady = max((_n(p, "leadership") * (1 - t)
                  for p, t in zip(men, tempers)), default=0.0)
    boil = sum(tempers) / len(tempers) * (1.15 - .45 * steady)
    sting = min(1.5, insult)
    out["heat"] = GOAL_HEAT * sting * (.25 + boil)
    _ph._heat(sim, out["heat"])
    for man, temper in zip(men, tempers):
        if rng.random() < temper * sting:
            rattle(sim, man, scorer, .35 + .4 * temper)
    # The one who will still be thinking about it next month.
    hurt_by = max(men, key=lambda p: max(hot_head(p), .8 * old_school(p)))
    act = ("stares down their bench and lets them hear it" if talks
           else "celebrates right in front of their bench")
    sim._log_event(
        f"{_name(scorer)} {act}. "
        + (f"{_name(hurt_by)} wants a word." if boil > .3
           else f"The {opp.team_name} don't bite."), "GOAL")
    sim.__dict__.setdefault("_needle", []).append({
        "scorer": scorer, "team": team, "opp": opp, "talks": talks,
        "insult": insult, "boil": boil, "by": hurt_by,
        "words": words, "why": why})
    return out


# --- what is left over ------------------------------------------------------

def settle(sim) -> None:
    """The game counts. They remember the worst of it, if he had the last
    laugh, and a calm room lets a small one go. Once."""
    needle, sim._needle = getattr(sim, "_needle", None) or [], []
    rivalries = getattr(sim, "rivalries", None)
    if not needle or rivalries is None or getattr(sim, "preseason", False):
        return
    from reputation_system import (add_rivalry, feed_grudge,
                                   record_game_incident)
    for team in (sim.home_team, sim.away_team):
        home = team is sim.home_team
        won = (sim.home_score > sim.away_score) == home
        mine = [n for n in needle if n["team"] is team]
        if not mine or not won:
            continue            # the scoreboard answered for them
        worst = max(mine, key=lambda n: n["insult"])
        # A calm room lets it go, unless one of them can't stand the act.
        stays = min(1.5, worst["insult"]) * (
            .2 + worst["boil"] + .3 * old_school(worst["by"]))
        if stays < .45:
            continue
        scorer, by = worst["scorer"], worst["by"]
        kind = "taunt" if stays >= .9 or (
            worst["talks"] and stays >= .7) else "celebration"
        who = _name(scorer) + (f", {worst['why']}," if worst["why"]
                                  else "")
        text = " ".join(filter(None, (
            who, "scored", worst["words"]))) + (
            " and let the " if worst["talks"] else
            " and celebrated in front of the ") + worst["opp"].team_name + (
            " hear about it" if worst["talks"] else " bench")
        record_game_incident(rivalries, team, worst["opp"], kind, text)
        feud = _ph._club_feud(rivalries, team, worst["opp"])
        if feud and feud.get("incidents"):
            feud["incidents"][-1]["untold"] = True
        feed_grudge(rivalries, team, worst["opp"], grudge=1)
        temper = max(hot_head(by), .8 * old_school(by))
        if temper * min(1.5, stays) >= .35:
            add_rivalry(rivalries, scorer, by, "player_player",
                        int(18 + 22 * min(1.0, temper * stays)),
                        "heavy_hits",
                        f"{_name(by)} hasn't forgotten how "
                        f"{_name(scorer)} celebrated.", grudge=40)


def untold(rivalries, home, away) -> list:
    """Tonight's story for the news, told once."""
    feud = _ph._club_feud(rivalries, home, away) or {}
    return [inc["detail"] + "." for inc in feud.get("incidents") or ()
            if inc.pop("untold", False)]
