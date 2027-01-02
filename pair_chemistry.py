# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Two men who know where the other one is.

Chris, 2027-01-02: chemistry has to work player to player. Before this a
line of sworn enemies and a line of brothers were 0.3% apart, and nothing
kept count of who had played with whom.

Some pairs just see the same game. That connection (``click``) has nothing
to do with whether they like each other: two men who can't share a table
can be magic on a line, and two best friends can be nothing much. Nobody
can look it up. It shows as they play together, which is how coaches find
out. Around it: time together, how they get on, family, and the national
team. What can be counted is kept on the men themselves
(``linemates`` {id: games}), so a pair that is split up and brought back
together two clubs later still has most of it. What their styles do for
each other stays in line_chemistry.
"""
import itertools
import random

FULL = 60.0                 # games together before they know it all
FORGET = 0.985              # what is left after a game apart
KEPT = 24                   # men he remembers playing with
#: The most a unit of perfect pairs, or of enemies, is worth on chances.
MOST = .06
#: What an ordinary NHL line has, so it changes who has it, not scoring.
USUAL = .145


def _before(a, b) -> float:
    """Two clubmates nobody has kept count for, in a new world or an old
    save: some of them had last season together."""
    club = getattr(a, "team_name", "")
    if not club or club != getattr(b, "team_name", None):
        return 0.0
    dice = random.Random("before-" + "-".join(sorted((
        str(getattr(a, "id", "")), str(getattr(b, "id", ""))))))
    return round(FULL * .6 * (.25 + .75 * dice.random()), 1)


def games_together(a, b) -> float:
    counts = getattr(a, "linemates", None)
    if counts is None:
        return _before(a, b)
    return float(counts.get(str(getattr(b, "id", "")), 0.0))


def click(a, b) -> float:
    """-1 to 1: do they see the same game? Fixed for the pair and hidden.
    Mostly it is there or it isn't; men who read the game well have it
    with more people."""
    dice = random.Random("click-" + "-".join(sorted((
        str(getattr(a, "id", "")), str(getattr(b, "id", ""))))))

    def reads(p):
        return sum(float(getattr(p, name, 68) or 68) for name in (
            "vision", "hockey_iq", "anticipation", "off_the_puck")) / 400.0
    sense = (reads(a) + reads(b)) / 2 - .70
    return max(-1.0, min(1.0, dice.gauss(0.0, .42) + 1.2 * sense))


def spark(a, b) -> float:
    """-1 to 1 for two men on the ice."""
    from hockey_families import are_family
    bond = float((getattr(a, "relationships", None) or {}).get(
        getattr(b, "id", None), 0) or 0)
    bond = max(-1.0, min(1.0, (bond + float((getattr(
        b, "relationships", None) or {}).get(
            getattr(a, "id", None), 0) or 0)) / 200.0))
    known = min(1.0, games_together(a, b) / FULL)
    magic = click(a, b)
    if bond < 0:                # they play through it if it's there
        bond *= 1.0 - .8 * max(0.0, magic)
    total = (.28 * bond + .26 * known
             + .55 * magic * (.3 + .7 * known))
    if are_family(a, b):
        total += .22            # since the driveway
    elif getattr(a, "nationality", "") == getattr(b, "nationality", None) \
            and a.nationality not in ("USA", "Canada", ""):
        total += .04            # one language on the bench
    return max(-1.0, min(1.0, total))


def unit_spark(unit) -> float:
    pairs = list(itertools.combinations([p for p in unit if p], 2))
    return sum(spark(a, b) for a, b in pairs) / len(pairs) if pairs \
        else USUAL


def unit_mult(unit) -> float:
    """What it does to the chances this unit makes, about 1."""
    return 1.0 + max(-MOST, min(MOST, .09 * (unit_spark(unit) - USUAL)))


def ego(player) -> float:
    """0-1: how much he needs it to be his team. Only a star has the
    standing to."""
    def n(name, default):
        value = getattr(player, name, None)
        return float(default if value is None else value) / 100.0
    try:
        size = (float(player.overall_rating()) - 80.0) / 8.0
    except Exception:
        return 0.0
    want = (.35 * n("confidence", 70) + .25 * n("selfishness", 45)
            + .20 * n("flair", 65) + .20 * n("base_controversy", 30)
            - .25 * (n("teamwork", 70) - .5))
    return max(0.0, min(1.0, size)) * max(0.0, min(1.0, (want - .44) / .22))


#: How much of his own glory he needs, by ambition. For a man who wants
#: the Cup, being the second star on a winner is enough.
GLORY = {"ice_time": 1.0, "money": .85, "home": .35, "cup": .25,
         "stability": .20, "good_life": .20}


def _unlike(a, b) -> float:
    """0-1: how different two men are in how they go about it."""
    names = ("work_ethic", "determination", "discipline", "flair",
             "leadership", "base_controversy")
    gaps = [abs(float(getattr(a, n, 60) or 0) - float(getattr(b, n, 60) or 0))
            for n in names]
    return max(0.0, min(1.0, (sum(gaps) / len(gaps) - 4.0) / 14.0))


def _seasons_together(a, b) -> int:
    def years(p):
        return {(row.get("season"), row.get("team"))
                for row in getattr(p, "season_history", None) or ()}
    return len(years(a) & years(b))


def two_egos(a, b) -> float:
    """How far two big egos at one club drift apart, in relationship
    points. It takes two who both need it to be their team, and who are
    different men; if one of them is happy as the 1B on a winner, there is
    no fight (Chris). Nothing in the first year. It grows with every
    season and every Cup, when there is credit to fight over, as with
    Shaq and Kobe. What they have on the ice is not touched by it."""
    both = ego(a) * ego(b) * _unlike(a, b)
    from star_pacts import plans_with
    if plans_with(a, b):
        both *= .2              # they chose each other
    for man in (a, b):
        both *= GLORY.get(getattr(man, "ambition", ""), .4)
    if both < .04:
        return 0.0
    seasons = _seasons_together(a, b)
    cups = min(int(getattr(a, "stanley_cups", 0) or 0),
               int(getattr(b, "stanley_cups", 0) or 0))
    return 110.0 * both ** .5 * min(1.0, .16 * seasons + .18 * (
        cups if seasons else 0))


def _rows(team):
    lineup = getattr(team, "lineup", None) or {}
    if not isinstance(lineup, dict):
        return
    for group in ("Forwards", "Defense"):
        for row in lineup.get(group) or ():
            men = [p for p in row if p is not None]
            if len(men) >= 2:
                yield men


def remember(team) -> None:
    """After a game: tonight's lines know each other a little better, and
    the men who were apart a little less."""
    tonight = {}
    for men in _rows(team):
        for p in men:
            tonight[id(p)] = (p, [q for q in men if q is not p])
    for p, mates in tonight.values():
        add(p, mates, 1.0)


#: Games a coach gives a line before he changes it again.
PATIENCE = 8
#: How close two men have to be for a coach to trade their lines.
NEAR = 5.0


def coach_tries(team) -> str:
    """After a game, a computer club's coach looks at his lines. Somebody on
    a tear gets a look higher up (line_chemistry's auditions), and a line
    that isn't working gets a new man. He goes by what he has seen: pairs
    who have hardly played together are a guess to him too. A person's
    lines are never touched. Returns what he did, for the tests."""
    lineup = getattr(team, "lineup", None)
    if (getattr(team, "is_user_team", False)
            or getattr(team, "is_human_managed", False)
            or not isinstance(lineup, dict)):
        return ""
    import line_chemistry as lc
    coach = lc._resolve_coach(team)
    lc.hot_hand_auditions(team, lineup, coach)
    lines = [row for row in (lineup.get("Forwards") or [])[:3]
             if len(row) == 3 and all(row)]
    waited = getattr(team, "_since_line_change", PATIENCE) + 1
    team._since_line_change = waited
    if len(lines) < 2 or waited < PATIENCE:
        return ""
    bends = lc._coach_adaptability(coach)
    if random.random() > .15 + .35 * bends:
        return ""
    eye = float(getattr(coach, "tactical_knowledge", 60) or 60) / 100.0

    def seen(unit):
        """What it looks like from the bench."""
        pairs = list(itertools.combinations(unit, 2))
        return sum(spark(a, b) * min(1.0, games_together(a, b) / 20.0)
                   for a, b in pairs) / len(pairs) \
            + random.gauss(0.0, .16 * (1.2 - eye))

    def works(unit):
        return seen(unit) + .25 * sum(map(lc._form01, unit)) / 3.0
    marks = [works(row) for row in lines]
    bad = min(range(len(lines)), key=marks.__getitem__)
    if marks[bad] > .08:
        return ""
    best = None
    for other in (bad - 1, bad + 1):
        if not 0 <= other < len(lines):
            continue
        for j in range(3):
            a, b = lines[bad][j], lines[other][j]
            if abs(a.overall_rating() - b.overall_rating()) > NEAR \
                    or a.primary_position != b.primary_position:
                continue
            mine, his = list(lines[bad]), list(lines[other])
            mine[j], his[j] = b, a
            gain = works(mine) + works(his) - marks[bad] - marks[other]
            if best is None or gain > best[0]:
                best = (gain, other, j)
    if best is None or best[0] <= -.05:
        return ""
    _gain, other, j = best
    lines[bad][j], lines[other][j] = lines[other][j], lines[bad][j]
    team._since_line_change = 0
    return f"{lines[bad][j].full_name} to line {bad + 1}"


def add(player, mates, games) -> None:
    counts = getattr(player, "linemates", None)
    if counts is None:
        counts = {str(q.id): _before(player, q) for q in mates}
    known = {who: round(n * FORGET, 2) for who, n in counts.items()}
    for q in mates:
        who = str(q.id)
        had = known.get(who, 0.0) / (FORGET if who in known else 1.0)
        known[who] = round(min(FULL, had + games), 2)
    player.linemates = dict(sorted(
        known.items(), key=lambda kv: -kv[1])[:KEPT])


def national_team(players) -> None:
    """A tournament together is worth a few weeks of a season."""
    for p in players:
        add(p, [q for q in players if q is not p][:KEPT], 8.0)


def words(unit) -> str:
    """The best or the worst pair on a unit, in words, or ""."""
    from hockey_families import are_family
    pairs = list(itertools.combinations([p for p in unit if p], 2))
    if not pairs:
        return ""

    def last(p):
        return getattr(p, "last_name", "") or getattr(p, "full_name", "?")
    def like(a, b):
        return float((getattr(a, "relationships", None) or {}).get(
            getattr(b, "id", None), 0) or 0)
    low = min(pairs, key=lambda ab: spark(*ab))
    a, b = max(pairs, key=lambda ab: spark(*ab))
    if like(a, b) <= -30 and spark(a, b) >= .3:
        return f"{last(a)} and {last(b)} can't stand each other, and " \
               "never miss each other on the ice."
    if spark(*low) <= -.15:
        return (f"{last(low[0])} and {last(low[1])} don't get on."
                if like(*low) <= -30 else
                f"{last(low[0])} and {last(low[1])} aren't on the same page.")
    if are_family(a, b):
        return f"{a.first_name} and {b.first_name} {last(b)} find each " \
               "other without looking."
    if spark(a, b) >= .55:
        return f"{last(a)} and {last(b)} have something special."
    if games_together(a, b) >= 40:
        return f"{last(a)} and {last(b)} have played a lot together."
    if spark(a, b) >= .4:
        return f"{last(a)} and {last(b)} click."
    if games_together(a, b) < 5 and spark(a, b) < .1:
        return "They are still getting to know each other."
    return ""
