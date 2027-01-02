# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Stars who plan to play together.

Chris, 2027-01-02: James, Wade and Bosh. Men who won with the national
team, or have been friends since junior, whose contracts run out, talk.
It takes friendship, good timing, and stars who can share a room: each has
his own light, and nobody has to be second. They take a little less to do
it, and the club that gets one of them has the inside track on the rest.

Kept on the player: ``old_friends`` {id: {"name", "from"}} and ``pact``
{"mates": [ids], "names": [...], "year": season}.
"""
import random

STAR = 83.0             # the lead man; his mates may be a little under
CLOSE_ENOUGH = 55       # a friendship, -100..100
TALK = .30              # pairs that could, and really do, in a year
LIFELONG = 60           # what an old friendship never falls below


def _ovr(player) -> float:
    try:
        return float(player.overall_rating())
    except Exception:
        return 0.0


def _bond(a, b) -> float:
    return min(float((getattr(p, "relationships", None) or {}).get(q.id, 0))
               for p, q in ((a, b), (b, a)))


def befriend(a, b, where="junior", bond=75) -> None:
    for p, q in ((a, b), (b, a)):
        friends = dict(getattr(p, "old_friends", None) or {})
        friends[str(q.id)] = {"name": q.full_name, "from": where}
        p.old_friends = friends
        if not isinstance(getattr(p, "relationships", None), dict):
            p.relationships = {}
        p.relationships[q.id] = max(p.relationships.get(q.id, 0), bond)


def _pair_up(men, share, rng) -> int:
    """Some of them grew up in the game together."""
    made = 0
    men = list(men)
    rng.shuffle(men)
    for p in men:
        if getattr(p, "old_friends", None) or rng.random() >= share:
            continue
        mate = next((q for q in men if q is not p
                     and not getattr(q, "old_friends", None)
                     and q.nationality == p.nationality
                     and abs(int(q.age) - int(p.age)) <= 1
                     and getattr(q, "junior_league", "")
                     == getattr(p, "junior_league", "")
                     and q.id not in (getattr(p, "family_ids", None) or ())),
                    None)
        if mate is not None:
            befriend(p, mate, bond=rng.randint(62, 85))
            made += 1
    return made


def old_friends(league, rng=None) -> int:
    """A new world: friends from junior on different clubs by now."""
    return _pair_up([p for t in getattr(league, "teams", None) or ()
                     if getattr(t, "league_name", "")
                     == "National Hockey League"
                     for p in t.roster], .12, rng or random)


def class_friends(league, rng=None) -> int:
    """A new draft class has its own."""
    return _pair_up(getattr(league, "draft_prospects", None) or (), .10,
                    rng or random)


def can_share(a, b) -> bool:
    """Room for both lights: no two men who each need it to be his."""
    from pair_chemistry import GLORY, ego
    need = [ego(p) * GLORY.get(getattr(p, "ambition", ""), .4)
            for p in (a, b)]
    return min(need) < .35


def _nearly_free(player) -> bool:
    contract = getattr(player, "contract", None)
    return (int(getattr(player, "age", 0) or 0) >= 26
            and int(getattr(contract, "years_remaining", 9) or 0) <= 1)


def plot(league, rng=None) -> list:
    """Once a season, in the winter: who is talking. Returns [(men,
    words)] for the rumour mill; at most three men."""
    year = int(getattr(league, "season_year", 0) or 0)
    if getattr(league, "_pacts_year", None) == year:
        return []
    league._pacts_year = year
    # The league forgets that when it is loaded, the players don't. The dice
    # are the season's own, so a winter with no plans stays one too.
    if any((getattr(p, "pact", None) or {}).get("year") == year
           for t in getattr(league, "teams", None) or () for p in t.roster):
        return []
    rng = rng or random.Random(
        f"pacts-{getattr(league, 'career_id', '')}-{year}")
    stars = [p for t in getattr(league, "teams", None) or ()
             if getattr(t, "league_name", "") == "National Hockey League"
             for p in t.roster if _ovr(p) >= STAR - 3]
    told, taken = [], set()
    for lead in sorted((p for p in stars if _ovr(p) >= STAR
                        and _nearly_free(p)), key=_ovr, reverse=True):
        if lead.id in taken:
            continue
        mates = sorted((
            q for q in stars if q is not lead and q.id not in taken
            and q.team_name != lead.team_name
            and _bond(lead, q) >= CLOSE_ENOUGH and can_share(lead, q)),
            key=lambda q: -_bond(lead, q))
        group = [lead]
        for q in mates:
            if len(group) == 3:
                break
            # One of them may already be where the others want to go.
            settled = sum(not _nearly_free(p) for p in group)
            if (_nearly_free(q) or not settled) and all(
                    can_share(p, q) for p in group) \
                    and rng.random() < TALK * (1.0 if len(group) == 1
                                               else .6):
                group.append(q)
        if len(group) < 2:
            continue
        for p in group:
            taken.add(p.id)
            p.pact = {"mates": [q.id for q in group if q is not p],
                      "names": [q.full_name for q in group if q is not p],
                      "year": year}
        names = [p.full_name for p in group]
        told.append((group, " and ".join(
            [", ".join(names[:-1]), names[-1]])
            + f", {_since(lead, group[1])}, have talked about playing "
              "together one day."))
    return told


def _since(a, b) -> str:
    row = (getattr(a, "old_friends", None) or {}).get(str(b.id))
    if row and row.get("from") == "junior":
        return "friends since junior"
    if a.nationality == b.nationality:
        return "close since the national team"
    return "good friends"


def plans_with(a, b, year=None) -> bool:
    pact = getattr(a, "pact", None) or {}
    return b.id in pact.get("mates", ()) and (
        year is None or year - int(pact.get("year", 0)) <= 1)


def pull(player, team, league=None) -> tuple:
    """(0-1, words): the plan, for this club. All of it where a friend
    already is, some where there is room for everybody."""
    pact = getattr(player, "pact", None)
    if not pact:
        return 0.0, ""
    year = getattr(league, "season_year", None)
    if year is not None and int(year) - int(pact.get("year", 0)) > 1:
        return 0.0, ""
    here = [p for p in getattr(team, "roster", None) or ()
            if p.id in pact["mates"]]
    if here:
        return 1.0, f"he and {here[0].full_name} planned this"
    try:
        from salary_cap_system import cap_headroom
        room = cap_headroom(team) / float(
            getattr(team, "salary_cap", 0) or 104_000_000)
    except Exception:
        return 0.0, ""
    if room >= .12 * (1 + len(pact["mates"])):
        return .35, f"there is room for him and {pact['names'][0]}"
    return 0.0, ""
