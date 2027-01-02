# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Rumours about people, and what they say back.

Chris, 2027-01-02: the media has rumours that may or may not be true, and
the players can respond. A rumour here starts from something real, or from
nothing at all, and nobody is told which. It is a reporter's story and
carries his name. What the player says back is his own words, and he means
them: he only denies what isn't so. If it is so, a blunt man admits it, a
careful one won't go into it, and a hot head snaps. But a careful man won't
go into an invented one either, so no answer is not an answer.

What it does is small and it is real: a false story about a hot-headed man
in a hockey town costs more than a true one about a calm man in a quiet
one. (media_rumors.py is the trade deadline page's own wire.)
"""
import random

#: Stories a month around the league, and the share with nothing in them.
A_MONTH, INVENTED = 5, .45
KEPT = 40


def _n(man, name, default=60.0) -> float:
    value = getattr(man, name, None)
    return float(default if value is None else value) / 100.0


def _stars(league):
    out = []
    for team in getattr(league, "teams", None) or ():
        if getattr(team, "league_name", "") != "National Hockey League":
            continue
        men = sorted(team.roster, key=lambda p: -p.overall_rating())[:8]
        out += [(p, team) for p in men]
    return out


# --- what there is to talk about --------------------------------------------

def true_stories(league) -> list:
    """[(weight, kind, player, team, words)] from what is really so."""
    from where_to_live import pull as place_pull
    out = []
    names = {}
    for p, team in _stars(league):
        names[p.id] = p
    for p, team in _stars(league):
        pact = getattr(p, "pact", None)
        if pact and int(getattr(league, "season_year", 0) or 0) - int(
                pact.get("year", 0)) <= 1:
            out.append((6, "plan", p, team, _plan(p, pact["names"][0])))
        if getattr(p, "transfer_requested", False) or float(getattr(
                p, "happiness", 70) or 70) < 38:
            out.append((4, "out", p, team, _out(p, team)))
        for other, value in (getattr(p, "relationships", None)
                             or {}).items():
            q = names.get(other)
            if value <= -45 and q is not None \
                    and q.team_name == p.team_name:
                out.append((2, "feud", p, team, _feud(p, q)))
                break
        if int(getattr(p.contract, "years_remaining", 9) or 0) <= 1:
            best = max((t for t in league.teams if t is not team
                        and getattr(t, "league_name", "")
                        == "National Hockey League"),
                       key=lambda t: place_pull(p, t)[0], default=None)
            if best is not None and place_pull(p, best)[0] > .7:
                out.append((1, "wish", p, team, _wish(p, best)))
    return out


def coverage(team) -> float:
    """How much is written about a club: many cameras in Toronto, one man
    with a notebook in Anaheim (media_engine's markets)."""
    from media_engine import market_of
    return (market_of(team.team_name)["intensity"] / 60.0) ** 2


def _in_the_news(stars, rng):
    return rng.choices(stars, weights=[coverage(t) for _p, t in stars])[0]


def invented(league, rng):
    """One with nothing in it, about somebody it could be true of."""
    stars = _stars(league)
    if len(stars) < 3:
        return None
    p, team = _in_the_news(stars, rng)
    kind = rng.choice(("plan", "out", "feud", "wish"))
    if kind == "feud":
        mates = [q for q, t in stars if t is team and q is not p]
        if not mates:
            return None
        words = _feud(p, rng.choice(mates))
    elif kind == "plan":
        q = rng.choice([q for q, t in stars if t is not team])
        words = _plan(p, q.full_name)
    elif kind == "wish":
        words = _wish(p, rng.choice([t for _q, t in stars if t is not team]))
    else:
        words = _out(p, team)
    return 1, kind, p, team, words


def _plan(p, name):
    return (f"{p.full_name} and {name} are said to have talked about "
            "playing together.")


def _out(p, team):
    return f"{p.full_name} is said to want out of {_town(team)}."


def _feud(p, q):
    return (f"Word is {p.full_name} and {q.full_name} can't stand each "
            "other.")


def _wish(p, team):
    return f"{p.full_name} is said to have his heart set on {_town(team)}."


def _town(team):
    return getattr(team, "city", "") or team.team_name


# --- what he says -----------------------------------------------------------

def answer(player, true, rng) -> str:
    """"admits" | "denies" | "laughs" | "silent" | "angry"."""
    from bad_blood import hot_head
    temper = hot_head(player)
    smooth = (_n(player, "composure") + _n(player, "adaptability")
              + _n(player, "discipline")) / 3
    blunt = (_n(player, "confidence") + _n(player, "flair")) / 2
    weights = {
        "admits": (.9 * blunt * (1.2 - smooth) + .25 * temper) if true
        else 0.0,
        "denies": 0.0 if true else .7 * smooth + .2,
        "laughs": 0.0 if true else .6 * blunt * (1.0 - temper),
        "silent": .8 * (1.1 - blunt) + (.9 if true else .35) * smooth,
        "angry": 1.1 * temper * (.8 if true else 1.2),
    }
    return rng.choices(list(weights), weights=list(weights.values()))[0]


_SAYS = {
    "admits": {
        "plan": '"We\'re friends. Of course we\'ve talked about it."',
        "out": '"I\'ve told them how I feel. That\'s all I\'ll say."',
        "feud": '"We\'re not going for dinner. We\'re here to play hockey."',
        "wish": '"Who wouldn\'t want to live there?"'},
    "denies": {
        "plan": '"We\'re friends, that\'s all. I\'m happy here."',
        "out": '"That\'s news to me. I want to be here."',
        "feud": '"There\'s nothing to it. He\'s a good teammate."',
        "wish": '"I\'m only thinking about this team."'},
    "laughs": {k: '"I read that too. Who comes up with this stuff?"'
               for k in ("plan", "out", "feud", "wish")},
    "silent": {k: "\"I'm not going to get into that.\""
               for k in ("plan", "out", "feud", "wish")},
    "angry": {k: "\"You want to talk about hockey? No? Then we're done.\""
              for k in ("plan", "out", "feud", "wish")},
}


def _cost(story, team) -> None:
    """What the day did. Small, more where hockey is everything."""
    from fan_sentiment import nudge_fan_sentiment
    from where_to_live import spotlight
    _w, kind, p, _team, _words = story["story"]
    loud, says = spotlight(team) ** 2, story["says"]
    mood = {"angry": -3.0, "silent": -.5, "denies": -.5, "laughs": .5,
            "admits": 0.0}[says]
    if not story["true"] and says == "angry":
        mood -= 1.5             # it isn't even so
    p.morale = int(max(1, min(99, round(float(getattr(
        p, "morale", 70) or 70) + mood * loud))))
    if kind in ("out", "plan", "wish"):
        fans = {"admits": -2.5, "silent": -1.0, "angry": -.5,
                "denies": 0.0, "laughs": .2}[says]
        nudge_fan_sentiment(team, fans, f"talk about {p.full_name}")


def monthly(league, rng=None) -> list:
    """The month's stories. Returns [{"text", "player", "team"}]; whether
    one is true stays in here."""
    rng = rng or random
    real = true_stories(league)
    told, seen = [], set()
    recent = list(getattr(league, "rumours_told", None) or [])
    for _ in range(A_MONTH):
        true = bool(real) and rng.random() >= INVENTED
        pick = (rng.choices(real, weights=[
            r[0] * coverage(r[3]) for r in real])[0] if true
                else invented(league, rng))
        if pick is None or pick[2].id in seen or pick[4] in recent:
            continue
        _w, kind, p, team, words = pick
        seen.add(p.id)
        says = answer(p, true, rng)
        story = {"story": pick, "true": true, "says": says}
        _cost(story, team)
        recent.append(words)
        from media_engine import _pick_reporter
        writer = _pick_reporter(team.team_name, league, rng)
        by = f"{writer.name}, who covers {_town(team)}" if writer \
            else "a reporter"
        told.append({"player": p, "team": team, "says": says, "true": true,
                     "text": f"Rumour, from {by}: {words} Asked about it, "
                     f"{p.last_name} said: {_SAYS[says][kind]}"})
    league.rumours_told = recent[-KEPT:]
    return told
