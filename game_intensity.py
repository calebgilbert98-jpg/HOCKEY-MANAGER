# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""How intense tonight is, and what that does on the ice.

Chris, 2027-01-02. The tension meter was real but it only decided fights:
a boiling rivalry night had the hits and the penalties of a Tuesday in
October, and the "physical intensity" full games carried never moved off
1.0. This is one reading for every engine, out of what is already there:
the bad blood between the clubs, what the game is worth, the building, and
what has happened since puck drop.

People answer it differently. Everybody finishes his checks. The hot heads
take the penalties. And the home side feeds on its own crowd.
"""

#: An ordinary league night, so a season keeps its hits and its penalties.
USUAL = .165


def _clamp(value, low=0.0, high=1.0) -> float:
    return max(low, min(high, value))


def _crowd(sim):
    """(loud, behind them): -1..1 each, 0 for an ordinary building."""
    crowd = getattr(sim, "crowd", None)
    if not crowd:
        return 0.0, 0.0
    return (_clamp((crowd["energy"] - 42.0) / 45.0, -1.0),
            _clamp(crowd["mood"] / 100.0, -1.0))


def bad_blood(sim) -> float:
    """0-1: what these two clubs have against each other tonight."""
    base = getattr(sim, "_tension_base", None)
    if base is None:
        base = getattr(sim, "tension", 10.0)
    if getattr(sim, "is_playoff", False):
        # The meter counts the playoffs as tension. Here they are stakes.
        base = float(base) - 15.0 - 2.0 * float(
            getattr(sim, "series_game", 0) or 0)
    return _clamp(float(base) / 100.0)


def _settled(sim) -> float:
    from attribute_composites import night_size
    known = getattr(sim, "_intensity_base", None)
    if known is None:
        stakes = 0.45
        for team in (sim.home_team, sim.away_team):
            man = next(iter(getattr(team, "roster", None) or ()), None)
            if man is not None:
                stakes = max(stakes, night_size(man, sim))
        loud, _mood = _crowd(sim)
        known = sim._intensity_base = (
            .12 + .45 * bad_blood(sim) + .10 * loud
            + .28 * (stakes - .45) / .95)
    return known


def level(sim) -> float:
    """0-1, right now."""
    from attribute_composites import moment_size
    heat = float(getattr(sim, "_live_heat", 0.0) or 0.0) / 100.0
    return _clamp(_settled(sim) + .55 * heat + .10 * moment_size(sim))


def hits(sim, team) -> float:
    """On the chance of a check: about 0.9 on a flat night, 1.3 at the
    top. A loud building that is behind them adds a little for the home
    side."""
    factor = 1.0 + .75 * (level(sim) - USUAL)
    if team is not None and team is getattr(sim, "home_team", None):
        loud, mood = _crowd(sim)
        factor += .05 * max(0.0, loud) * mood
    return max(.88, min(1.38, factor))


def penalties(sim, offender) -> float:
    """On who gets called: bad blood and heat, not the stakes. In May a
    man keeps his stick down. A hot head far more than a calm man."""
    from bad_blood import hot_head
    heat = float(getattr(sim, "_live_heat", 0.0) or 0.0) / 100.0
    hot = bad_blood(sim) - .08 + 1.2 * heat
    try:
        temper = hot_head(offender)
    except Exception:
        temper = .4
    return max(.92, min(1.40, 1.0 + .55 * hot * (.35 + 1.5 * temper)))


def whistles(sim) -> float:
    """On how many calls there are, from the same bad blood and heat."""
    heat = float(getattr(sim, "_live_heat", 0.0) or 0.0) / 100.0
    return max(.96, min(1.30, 1.0 + .40 * (
        bad_blood(sim) - .08 + 1.2 * heat)))


def wear(sim) -> float:
    """What the night takes out of their legs, next to an ordinary one."""
    try:
        return max(.92, min(1.30, 1.0 + .5 * (level(sim) - USUAL)))
    except Exception:
        return 1.0


def mood(value) -> str:
    """The word for the meter."""
    return ("Boiling" if value >= .60 else "Chippy" if value >= .42
            else "Heating up" if value >= .28 else "Calm")
