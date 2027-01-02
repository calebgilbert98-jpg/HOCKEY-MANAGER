# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Hockey families: the Staals, the Hugheses, the Tkachuks.

Chris, 2027-01-02. Brothers used to be any two men who happened to get the
same rare surname, born in different cities and fourteen years apart. A
family here shares a home, and something of its character and its dreams.
They are loyal to each other for good, and it goes on: a younger brother
comes up in the draft, and so does the son of a man who retired.

Kept on the player: ``family_ids`` [ids], which older code already reads,
``kin`` {id: {"name", "is"}} and ``family_club``, his father's club.
"""
import random

CLOSE = 90                  # how brothers feel about each other, -100..100
MOST_YEARS = 7              # between two brothers
NEW_FAMILIES = (14, 20)      # added to a new world, mostly North American
SHARED = ("determination", "leadership", "flair", "aggressiveness",
          "work_ethic", "confidence", "competitiveness", "discipline",
          "composure", "loyalty")
#: Of a draft class of 224. About what real drafts have: a handful of
#: NHL names each year, twins once in a few years.
BROTHERS_A_CLASS, SONS_A_CLASS = 3.0, 3.0
TWINS = .02                 # of prospects with a name, a twin in the class
#: A father of an eighteen-year-old. Twenty years after your first season
#: its players are about this age.
FATHER_AGE = (39, 60)


def _pools(league):
    for team in getattr(league, "teams", None) or ():
        for name in ("roster", "ahl_roster", "prospects"):
            yield from getattr(team, name, None) or ()
    yield from getattr(league, "free_agents", None) or ()
    yield from getattr(league, "draft_prospects", None) or ()


def _name(man) -> str:
    return f"{getattr(man, 'first_name', '')} {getattr(man, 'last_name', '')}"


def _age(man) -> int:
    return int(getattr(man, "age", 25) or 25)


def takes_after(younger, older, rng, share=.45) -> None:
    """Something of the same character, and often the same dream."""
    for name in SHARED:
        mine, his = getattr(younger, name, None), getattr(older, name, None)
        if isinstance(mine, (int, float)) and isinstance(his, (int, float)):
            value = mine + share * rng.uniform(.5, 1.3) * (his - mine)
            setattr(younger, name, int(max(1, min(99, round(value)))))
    mine, his = (getattr(p, "base_controversy", None)
                 for p in (younger, older))
    if isinstance(mine, int) and isinstance(his, int):
        younger.base_controversy = int(mine + share * (his - mine))
    dream = getattr(older, "ambition", "")
    from player_decision import AMBITIONS
    if dream in AMBITIONS and rng.random() < .5:
        younger.ambition = dream


def _tie(a, b, a_is, b_is) -> None:
    """a_is: what a is to b."""
    for man, other, what in ((a, b, b_is), (b, a, a_is)):
        ids = list(getattr(man, "family_ids", None) or [])
        if other.id not in ids:
            man.family_ids = ids + [other.id]
        kin = dict(getattr(man, "kin", None) or {})
        kin[str(other.id)] = {"name": _name(other).strip(), "is": what}
        man.kin = kin
        bonds = getattr(man, "relationships", None)
        if not isinstance(bonds, dict):
            bonds = man.relationships = {}
        bonds[other.id] = max(bonds.get(other.id, 0), CLOSE)


def make_brothers(men, rng) -> None:
    """These men are brothers from one home, the oldest first."""
    men = sorted(men, key=lambda p: -_age(p))
    first = men[0]
    for man in men[1:]:
        man.last_name = first.last_name
        man.nationality = first.nationality
        man.birthplace = getattr(first, "birthplace", "")
        takes_after(man, first, rng)
    for i, a in enumerate(men):
        for b in men[i + 1:]:
            what = "twin brother" if _age(a) == _age(b) else "brother"
            _tie(a, b, what, what)


def _stranger(man, ids) -> None:
    man.family_ids = [i for i in getattr(
        man, "family_ids", None) or [] if i not in ids]
    for i in ids:
        (getattr(man, "relationships", None) or {}).pop(i, None)


def found(league, rng=None) -> int:
    """A new world: make sense of the shared surnames and add families.
    Returns how many brothers there are."""
    rng = rng or random
    men = {p.id: p for p in _pools(league)}
    done = set()
    for man in list(men.values()):
        ids = [i for i in getattr(man, "family_ids", None) or ()
               if i not in done]
        if not ids or man.id in done:
            if ids != list(getattr(man, "family_ids", None) or ()) \
                    and man.id not in done:
                _stranger(man, [i for i in man.family_ids if i in done])
            continue
        group = [men[i] for i in [man.id] + ids if i in men]
        group.sort(key=lambda p: -_age(p))
        home = [p for p in group if getattr(p, "nationality", "")
                == getattr(group[0], "nationality", "")
                and _age(group[0]) - _age(p) <= MOST_YEARS]
        everybody = {p.id for p in group}
        for p in group:
            _stranger(p, everybody)     # it only was the name
        # Twins are rare, and not every shared name is a family.
        twins = len({_age(p) for p in home}) < len(home)
        if 2 <= len(home) <= 3 and rng.random() < (.10 if twins else .5):
            make_brothers(home, rng)
            done |= {p.id for p in home}
        done |= everybody
    names = {_name(p) for p in men.values()}
    signed = {p.id for team in getattr(league, "teams", None) or ()
              for name in ("roster", "ahl_roster", "prospects")
              for p in getattr(team, name, None) or ()}
    free = [p for p in men.values() if p.id not in done
            and (p.id in signed or rng.random() < .25)
            and not getattr(p, "family_ids", None)
            and not getattr(p, "is_real", False)]
    rng.shuffle(free)
    for _ in range(rng.randint(*NEW_FAMILIES)):
        abroad = rng.random() < .25
        heads = [p for p in free if (p.nationality not in (
            "USA", "Canada")) == abroad and 20 <= _age(p) <= 36]
        if not heads:
            continue
        head, size = heads[0], 3 if rng.random() < .22 else 2
        group = [head]
        for p in free:
            if len(group) == size:
                break
            if (p is not head and p.nationality == head.nationality
                    and 0 <= _age(head) - _age(p) <= MOST_YEARS
                    and f"{p.first_name} {head.last_name}" not in names
                    and all(q.first_name != p.first_name for q in group)
                    and all(_age(q) != _age(p) or rng.random() < .15
                            for q in group)):
                group.append(p)
        if len(group) < 2:
            continue
        names -= {_name(p) for p in group}
        make_brothers(group, rng)
        names |= {_name(p) for p in group}
        taken = {p.id for p in group}
        free = [p for p in free if p.id not in taken]
    return sum(bool(getattr(p, "family_ids", None)) for p in men.values())


# --- the next generation ----------------------------------------------------

def _fathers(league):
    """[(weight, id, name, nationality, birthplace, club, man, job)]:
    retired players, and the coaches, scouts and managers of today, old
    enough to have a son of eighteen. A boy who grows up around a rink has
    a better chance than most, a long career's boy the best."""
    low, high = FATHER_AGE
    out = []
    for snap in getattr(league, "retired_players", None) or ():
        year = int(getattr(league, "season_year", 0) or 0)
        age = int(snap.get("age", 38)) + max(
            0, year - int(snap.get("retired_year", year) or year))
        if low <= age <= high and snap.get("name") \
                and snap.get("nationality"):
            out.append((1 + min(4.0, float(snap.get("games", 0)) / 300.0),
                        snap.get("player_id"), snap["name"],
                        snap["nationality"], snap.get("birthplace", ""),
                        snap.get("legend_club") or snap.get("team_name", ""),
                        None, "player"))
    for team in getattr(league, "teams", None) or ():
        for man in getattr(team, "staff", None) or ():
            if not low <= _age(man) <= high:
                continue
            job = str(getattr(getattr(man, "role", None), "value", ""))
            played = getattr(man, "played_for", None) or {}
            weight = 3.0 if played else 1.0 if job in (
                "Head Coach", "General Manager") else .25
            out.append((weight, man.id, _name(man), man.nationality,
                        getattr(man, "birthplace", ""),
                        next(iter(played), ""), man,
                        "player" if played else job.lower()))
    return out


def into_the_class(league, rng=None) -> list:
    """A new draft class: somebody's little brother and somebody's boy.
    Returns [(player, words)] for the news."""
    rng = rng or random
    kids = [p for p in getattr(league, "draft_prospects", None) or ()
            if not getattr(p, "family_ids", None)
            and not getattr(p, "draft_reentry", False)]
    if not kids:
        return []
    names = {_name(p) for p in _pools(league)}
    scale = len(kids) / 224.0

    def count(rate):
        want = rate * scale * rng.uniform(.3, 1.7)
        return int(want) + (rng.random() < want % 1)

    def kid_for(nation, surname):
        for p in rng.sample(kids, len(kids)):
            if p.nationality == nation and \
                    f"{p.first_name} {surname}" not in names:
                kids.remove(p)
                names.add(f"{p.first_name} {surname}")
                return p
        return None

    told = []
    older = [p for team in getattr(league, "teams", None) or ()
             for name in ("roster", "prospects")
             for p in getattr(team, name, None) or ()
             if 19 <= _age(p) <= 18 + MOST_YEARS
             and len(getattr(p, "family_ids", None) or ()) < 2]
    for big in rng.sample(older, min(len(older), count(BROTHERS_A_CLASS))):
        kid = kid_for(big.nationality, big.last_name)
        if kid is None:
            continue
        had = [p for p in older if p.id in (big.family_ids or ())]
        make_brothers([big, kid], rng)
        for other in had:
            _tie(other, kid, "brother", "brother")
        told.append((kid, f"{_name(kid)}, {_name(big)}'s younger brother"))
    fathers = _fathers(league)
    for _ in range(min(len(fathers), count(SONS_A_CLASS))):
        pick = rng.choices(fathers, weights=[f[0] for f in fathers])[0]
        fathers.remove(pick)
        _size, who, name, nation, home, club, man, job = pick
        surname = name.split(" ", 1)[-1]
        kid = kid_for(nation, surname)
        if kid is None:
            continue
        kid.last_name = surname
        kid.birthplace = home or getattr(kid, "birthplace", "")
        kid.family_ids = [who]
        kid.kin = {str(who): {"name": name, "is": "father"}}
        kid.family_club = club
        if man is not None:
            takes_after(kid, man, rng, .35)
            _tie(man, kid, "father", "son")
        told.append((kid, f"{_name(kid)}, son of {name}"
                     + (f", who played for the {club}" if club else
                        f", {'an' if job[0] in 'aeiou' else 'a'} {job}"
                        if job != "player" else "")))
    if kids and rng.random() < TWINS * 8 * scale:       # the Sedins
        one = rng.choice(kids)
        kids.remove(one)
        other = kid_for(one.nationality, one.last_name)
        if other is not None:
            other.age = one.age
            make_brothers([one, other], rng)
            told.append((one, f"{_name(one)} and his twin, {_name(other)}"))
    return told


def class_news(app, league) -> None:
    """A new draft class, and who in it has a name."""
    tell = getattr(app, "add_news", None)
    for _kid, words in into_the_class(league):
        if callable(tell):
            tell(f"In this year's draft class: {words}.")
    import star_pacts
    star_pacts.class_friends(league)


# --- what it is worth -------------------------------------------------------

def kin_at(player, team) -> tuple:
    """(0-1, words): family at that club, on the ice or behind it, or a
    father who played there."""
    kin = getattr(player, "kin", None) or {}
    if not kin:
        return 0.0, ""
    for group in ("roster", "ahl_roster", "staff"):
        for man in getattr(team, group, None) or ():
            row = kin.get(str(getattr(man, "id", "")))
            if row and man is not player:
                return 1.0, f"his {row['is']} {row['name']} is there"
    if getattr(player, "family_club", "") and \
            player.family_club == getattr(team, "team_name", None):
        return .5, "his father played there"
    return 0.0, ""


def are_family(a, b) -> bool:
    return getattr(b, "id", None) in (getattr(a, "family_ids", None) or ())


def family_lines(player, league=None) -> list:
    """["Brother: Brady Tkachuk, Ottawa Senators"] for his page."""
    kin = getattr(player, "kin", None) or {}
    where = {str(p.id): getattr(p, "team_name", "") or ""
             for p in _pools(league)} if league is not None and kin else {}
    out = []
    for who, row in kin.items():
        club = where.get(who, "")
        out.append(f"{row['is'].capitalize()}: {row['name']}"
                   + (f", {club}" if club else ""))
    return out
