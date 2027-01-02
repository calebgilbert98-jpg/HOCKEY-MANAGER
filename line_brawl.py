# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""The night it all goes off: a line brawl, for every engine.

How often is not decided here. That is reputation_system.brawl_probability,
on the same tension meter as the fights: about one a season in the whole
league, nearly always a boiling rivalry, a blowout, or the third period.
This is who and what: men look for the man they have something against, a
friend goes in for a friend, and once in a very long while the two goalies
meet at centre ice (Chris, 2027-01-02: the Battle of Alberta).
"""


def _overlap(sim, one, other) -> float:
    """How much these two want each other: an old feud, or a man still
    under his skin tonight."""
    from bad_blood import rattled
    from composite_events import feud_between
    want = 0.0
    if feud_between(sim, one, other):
        want += 6.0
    want += 3.0 * (rattled(sim, one, by=other) + rattled(sim, other, by=one))
    return want


def pair_up(sim, home_men, away_men) -> list:
    """[(home man, away man)], the ones who want it most first. Two to
    five pairs, and never more than are out there."""
    import physicality as ph
    rng = ph._dice(sim)
    home, away = list(home_men), list(away_men)
    most = min(len(home), len(away))
    if most < 2:
        return []
    wanted = min(most, rng.choices((2, 3, 4, 5), weights=(3, 4, 2, 2))[0])
    pairs = []
    while len(pairs) < wanted:
        options = [(h, a) for h in home for a in away]
        weights = [(.1 + ph._instigation(h)) * (.1 + ph._instigation(a))
                   + _overlap(sim, h, a) for h, a in options]
        h, a = rng.choices(options, weights=weights)[0]
        home.remove(h)
        away.remove(a)
        pairs.append((h, a))
    return pairs


def goalies_go(sim, one, other) -> bool:
    """Do the goalies come out? Both have to be that kind of man, and it
    takes real hate between the clubs. About one brawl in ten; between two
    calm men never, between two wild ones in a feud about one in three."""
    if one is None or other is None:
        return False
    import physicality as ph
    from bad_blood import hot_head
    fire = (hot_head(one) * hot_head(other)) ** .5
    hate = .4 + .6 * ph.rivalry_heat_between(
        getattr(sim, "rivalries", None), sim.home_team, sim.away_team) / 100.
    return ph._dice(sim).random() < .55 * max(0.0, fire - .15) * hate


def headline(home, away, pairs, goalies) -> str:
    def last(p):
        return getattr(p, "last_name", "") or p.full_name
    words = ", ".join(f"{last(h)} and {last(a)}" for h, a in pairs)
    text = (f"Line brawl between the {home.team_name} and the "
            f"{away.team_name}: {words}")
    if goalies:
        text += (f". And then the goalies: {last(goalies[0])} and "
                 f"{last(goalies[1])} met at centre ice")
    return text


def remember(sim, pairs, goalies) -> None:
    """Both clubs, and every pair of men in it."""
    from reputation_system import add_rivalry, record_game_incident
    rivalries = getattr(sim, "rivalries", None)
    if rivalries is None:
        return
    text = headline(sim.home_team, sim.away_team, pairs, goalies)
    record_game_incident(rivalries, sim.home_team, sim.away_team, "brawl",
                         text)
    import physicality as ph
    feud = ph._club_feud(rivalries, sim.home_team, sim.away_team)
    if feud and feud.get("incidents"):
        feud["incidents"][-1]["untold"] = True
    for h, a in pairs + ([tuple(goalies[:2])] if goalies else []):
        add_rivalry(rivalries, h, a, "player_player", 35, "brawl_game",
                    f"{h.full_name} and {a.full_name} fought in the brawl.")


def book(man, minutes, fight=False) -> None:
    """Penalty minutes on his record. For the goalies, and misconducts:
    nobody plays a man short for these."""
    stats = getattr(man, "stats", None)
    if stats is None:
        return
    stats.penalties_in_minutes = int(getattr(
        stats, "penalties_in_minutes", 0) or 0) + minutes
    if fight:
        stats.fights = int(getattr(stats, "fights", 0) or 0) + 1
