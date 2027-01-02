# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Fallouts inside a club: one dispute, moving through stages (PD-51).

A player who keeps getting the worse of something (ice time, his coach, a
contract, a promise, losing) builds up heat against his GM or his coach.
Heat moves the dispute through STAGES, one at a time and never faster than
MIN_DAYS. Most cool off before anyone outside hears about it. What kind of
man he is decides the rest: how long he waits, whether he talks to the
press, and whether he forgives.

Every trade request in the league comes out of here. `player.fallout`
holds the whole state, so it is saved with him.
"""
import importlib
import random
from datetime import date

STAGES = ("tension", "private meeting", "leak", "public split",
          "trade request")
TENSION, MEETING, LEAK, PUBLIC, REQUEST = range(5)
#: Heat needed to reach each stage.
NEEDS = (22, 42, 62, 78, 88)
MIN_DAYS = 12       # a dispute stays at least this long where it is
OVER = 10           # below this it is forgotten
NHL = "National Hockey League"

#: cause -> (who he blames, the weekly push, what it is about)
CAUSES = {
    "scratched": ("coach", 9.0, "sitting out while he is healthy"),
    "net": ("coach", 9.0, "losing the net"),
    "role": ("coach", 4.0, "his spot in the lineup"),
    "coach": ("coach", 6.0, "how the coach runs the team"),
    "skate": ("coach", 4.0, "the bag skates"),
    "promise": ("gm", 10.0, "a promise you didn't keep"),
    "contract": ("gm", 5.0, "his contract"),
    "letter": ("gm", 8.0, "losing the captaincy"),
    "losing": ("gm", 2.5, "all the losing"),
    "cup": ("gm", 4.5, "wanting a real shot at the Cup"),
    "unhappy": ("gm", 3.5, "how things are going for him here"),
}


def _num(obj, name, default):
    value = getattr(obj, name, None)
    return float(default if value is None else value)


def _name(man):
    return getattr(man, "full_name", None) or "He"


def _day(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _call(module, name, *args, **kw):
    """A reading from another system, or None where it has none."""
    try:
        return getattr(importlib.import_module(module), name)(*args, **kw)
    except Exception:
        return None


# --- what kind of man he is -------------------------------------------------

def tendencies(player) -> dict:
    """How he handles trouble, 0 to 1 each. Hidden: the page shows what he
    does, never these."""
    temper = _num(player, "controversy", 20) / 100
    loyal = _num(player, "loyalty", 50) / 100
    leads = _num(player, "leadership", 50) / 100
    kind = _call("manager_career", "get_player_personality", player) or ""
    own = random.Random(f"{getattr(player, 'id', 0)}:fallout")
    patience = (0.5 - 0.5 * temper + 0.25 * loyal + 0.15 * leads
                + {"Laid-back": .15, "Loyal": .1, "Professional": .1,
                   "Volatile": -.2, "Ambitious": -.05}.get(kind, 0)
                + own.gauss(0, 0.08))
    press = (0.10 + 0.9 * temper - 0.25 * leads
             + {"Volatile": .2, "Professional": -.2,
                "Loyal": -.1}.get(kind, 0) + own.gauss(0, 0.10))
    forgives = (0.45 + 0.3 * loyal - 0.4 * temper
                + {"Laid-back": .15, "Volatile": -.1}.get(kind, 0)
                + own.gauss(0, 0.08))
    return {k: max(0.02, min(0.98, v)) for k, v in (
        ("patience", patience), ("press", press), ("forgives", forgives))}


# --- what is bothering him --------------------------------------------------

def _sat_out(player, team_games) -> float:
    """Healthy weeks out of the lineup, counted as they happen."""
    played = int(_num(getattr(player, "stats", None), "games_played", 0))
    seen = getattr(player, "fallout_seen", None) or {}
    weeks = float(seen.get("out", 0))
    ours = team_games - seen.get("team", team_games)
    his = played - seen.get("his", played)
    if ours < 0 or his < 0:             # a new season or a new club
        weeks = 0.0
    elif getattr(player, "is_injured", False):
        pass
    elif ours >= 2 and his == 0:
        weeks += 1
    elif his:
        weeks = max(0.0, weeks - 1)
    player.fallout_seen = {"team": team_games, "his": played, "out": weeks}
    return weeks


def _rank(team):
    """{id(player): (group, place)}, best first within his position."""
    groups = {}
    for p in getattr(team, "roster", None) or ():
        pos = str(getattr(getattr(p, "primary_position", ""), "name", None)
                  or getattr(p, "primary_position", "") or "")
        groups.setdefault("G" if pos.startswith("G") else
                          "D" if pos in ("D", "LD", "RD", "DEFENSE",
                                         "DEFENCE") else "F", []).append(p)
    places = {}
    for group, men in groups.items():
        men.sort(key=lambda p: -float(_call(
            "trade_market", "_overall", p) or p.overall_rating()))
        for n, p in enumerate(men, 1):
            places[id(p)] = (group, n)
    return places


REGULARS = {"F": 12, "D": 6, "G": 1}
CORE = {"F": 6, "D": 3, "G": 1}


def _club(app, team, today) -> dict:
    """What is the same for everyone on the club this week."""
    rs = importlib.import_module("reputation_system")
    dr = importlib.import_module("dressing_room")
    coach = dr._room_head_coach(team)
    games = sum(int(_num(team, n, 0)) for n in
                ("wins", "losses", "ot_losses", "ties"))
    skates = (getattr(team, "dressing_room", None)
              or {}).get("bag_skate_dates") or ()
    return {"coach": coach, "games": games,
            "pct": (_num(team, "wins", 0) / games) if games else 0.5,
            "units": rs._units(getattr(team, "lineup", None)),
            "places": _rank(team),
            "led": rs.leader_strength(getattr(team, "roster", None) or []),
            "skates": sum(0 <= (today - d).days < 14
                          for d in map(_day, skates) if d),
            "stance": _call("trade_storylines", "stance", app,
                            getattr(team, "team_name", "")) or "neutral",
            "context": {"win_pct": (_num(team, "wins", 0) / games)
                        if games else 0.5}}


def complaints(player, club, today) -> dict:
    """{cause: how strongly, 0 to about 1.5}."""
    out = {}
    group, place = club["places"].get(id(player), ("F", 99))
    weeks = _sat_out(player, club["games"])
    if place <= REGULARS[group] and weeks >= 2:
        out["net" if group == "G" else "scratched"] = min(1.5, weeks / 3)
    unit = club["units"].get(id(player), "")
    if place <= CORE[group] and group != "G" and unit[1:].isdigit() \
            and int(unit[1:]) >= (3 if group == "D" else 4):
        out["role"] = 1.0
    happy = _num(player, "happiness", 70)
    if club["coach"] is not None:
        label = (_call("reputation_system", "player_coach_response", player,
                       club["coach"], club["context"]) or {}).get("label")
        level = {"Tuning out": .5, "Quit on coach": 1.2}.get(label, 0)
        if level:
            out["coach"] = level
        if club["skates"]:
            out["skate"] = min(1.0, club["skates"] / 2)
    made = _day(getattr(player, "promise_date", None))
    if getattr(player, "promise_made", "") and made \
            and (today - made).days > 35:
        out["promise"] = 1.0
    talks = getattr(player, "extension_talks", None) or {}
    if int(talks.get("refused") or 0) >= 2:
        out["contract"] = 1.0
    elif place <= CORE[group] and today.month in (1, 2, 3) \
            and not _num(getattr(player, "contract", None),
                         "pending_extension_years", 0) \
            and _num(getattr(player, "contract", None),
                     "years_remaining", 9) <= 1:
        out["contract"] = 0.35
    if _num(player, "_gm_grudge", 0) > 0:
        out["letter"] = _num(player, "_gm_grudge", 0) / 85
    if club["games"] >= 20 and club["pct"] < 0.40 \
            and place <= REGULARS[group]:
        out["losing"] = min(1.5, (0.40 - club["pct"]) * 8)
    if club["games"] >= 20 and club["stance"] == "seller" \
            and place <= CORE[group] \
            and getattr(player, "ambition", "") in ("cup", "stanley_cup"):
        out["cup"] = 1.0
    if happy < 45:
        out["unhappy"] = (45 - happy) / 30
    return out


# --- the dispute ------------------------------------------------------------

def _state(player, team):
    """His open dispute with this club, or None."""
    now = getattr(player, "fallout", None) or None
    if now and now.get("club") != getattr(team, "team_name", ""):
        return None                     # left behind at his old club
    return now


def stage_of(player, team):
    now = _state(player, team)
    return None if now is None else now.get("stage")


def words(player, team) -> str:
    """One line for the Room page, or ""."""
    now = _state(player, team)
    if now is None or now.get("stage") is None:
        return ""
    who = "the coach" if now["with"] == "coach" else "you"
    about = CAUSES[now["why"]][2]
    return (f"Tension with {who} over {about}",
            f"Asked for a private talk about {about}",
            f"His problem with {who} has leaked: {about}",
            f"In a public split with {who} over {about}",
            f"Wants out over {about}")[now["stage"]]


def push(player, team, heat, why="unhappy", today=None):
    """Something outside the weekly look (a headline, a rebuff) adds heat."""
    now = _state(player, team)
    if now is None:
        now = {"club": getattr(team, "team_name", ""), "why": why,
               "with": CAUSES[why][0], "heat": 0.0, "stage": None,
               "moved": str(today)[:10] if today else ""}
    now["heat"] = max(0.0, min(100.0, now["heat"] + heat))
    player.fallout = now
    return now


def calm(player, points):
    """A word that landed (or didn't: points below zero)."""
    now = getattr(player, "fallout", None)
    if now:
        now["heat"] = max(0.0, min(100.0, now["heat"] - points))


def _weigh(player, team, club, today):
    """One week of this player's dispute. Returns the stage he reached this
    week, "over" when it ended, or None."""
    now = _state(player, team)
    if now is None and getattr(player, "fallout", None):
        player.fallout = None
    if getattr(player, "transfer_requested", False):
        if now is None or now["stage"] != REQUEST:
            now = push(player, team, 0, today=today)
            now.update(stage=REQUEST, heat=max(90.0, now["heat"]),
                       moved=today.isoformat())
    elif now is not None and now["stage"] == REQUEST:
        player.fallout = None           # taken back, or he signed
        return "over"
    what = complaints(player, club, today)
    if now is None and not what:
        return None
    how = tendencies(player)
    rise = 0.0
    if what:
        top = max(what, key=lambda c: what[c] * CAUSES[c][1])
        rise = sum(what[c] * CAUSES[c][1] for c in what)
        rise *= 1.35 - how["patience"]
        if now is None:
            now = push(player, team, 0, top, today)
        elif now["stage"] is None:
            now["why"], now["with"] = top, CAUSES[top][0]
    # What settles it: time, a well-led room and winning.
    settle = (1.2 + 4.0 * how["forgives"] + 2.0 * club["led"]
              + 6.0 * max(0.0, club["pct"] - 0.5))
    if now["why"] in what:
        settle *= 0.5                   # it is still going on
    now["heat"] = max(0.0, min(100.0, now["heat"] + rise - settle
                               + random.gauss(0, 2.0)))
    heat, stage = now["heat"], now["stage"]
    if heat < OVER:
        told = stage is not None
        if stage == REQUEST:
            player.transfer_requested = False
        if told or not what:
            player.fallout = None
        return "over" if told else None
    last = _day(now.get("moved"))
    if stage is not None and last and (today - last).days < MIN_DAYS:
        return None
    up = 0 if stage is None else stage + 1
    if up > REQUEST or heat < NEEDS[up]:
        return None
    if up >= LEAK:
        # Most men keep it in the building. It takes the type, and a star
        # is a story where a depth player isn't.
        star = club["places"].get(id(player), ("F", 99))
        chance = how["press"] * (0.5 if star[1] <= CORE[star[0]] else 0.25)
        if up == REQUEST:
            chance = 0.15 + 0.5 * (1 - how["forgives"])
        if random.random() >= chance:
            return None
    now["stage"], now["moved"] = up, today.isoformat()
    return up


# --- what it does and who hears about it ------------------------------------

def _tell(app, team, player, stage, subject, text):
    """A letter to the GM of this club, when a person runs it."""
    from game_classes import EmailMessage

    import headlines
    for club in headlines.human_teams(app):
        if club is team:
            club.inbox.add_message(EmailMessage(
                sender=_name(player), sender_type="Player", subject=subject,
                content=text, category="Contracts",
                date_sent=getattr(app, "current_date", None),
                is_important=stage >= LEAK,
                related_player_id=str(getattr(player, "id", ""))))


def _reached(app, team, player, stage, club, today):
    import fan_sentiment

    import headlines
    import reputation_system as rs
    now, name = player.fallout, _name(player)
    about = CAUSES[now["why"]][2]
    coach = club["coach"]
    other = _name(coach) if now["with"] == "coach" and coach is not None \
        else f"the {getattr(team, 'team_name', 'club')} front office"
    league = getattr(app, "league", None)
    if stage == TENSION:
        player.morale = max(1, _num(player, "morale", 70) - 2)
        return
    if stage == MEETING:
        _tell(app, team, player, stage, "Can we talk in private?",
              f"{name} wants a word. It is about {about}.\n\n"
              "Nobody outside the room knows. Hold a private chat with him "
              "on the Squad tab of your Manager page before it grows.")
        return
    if stage == REQUEST:
        player.transfer_requested = True
        headlines._headline_trade_request(app, today, player, team)
        return
    loud = stage == PUBLIC
    line = (f"{name} and {other} are at odds in public over {about}."
            if loud else
            f"Word is out that {name} isn't happy. It is about {about}.")
    what = rs.player_news_reaction(
        team, player, "benched" if now["why"] in ("scratched", "net", "role")
        else "trade_rumor", list(getattr(team, "roster", None) or []), league)
    fan_sentiment.nudge_fan_sentiment(
        team, what["fan_delta"] / (3 if loud else 8), line, today)
    if loud and now["with"] == "coach" and coach is not None \
            and league is not None:
        rs.record_coach_player_beef(rs._rivalry_store(league), coach, player,
                                    f"a public split over {about}")
    if hasattr(app, "add_news"):
        app.add_news(("\U0001f4e3 " if loud else "RUMOR: ") + line)
    _tell(app, team, player, stage,
          f"{name} has gone public" if loud else f"{name}'s problem is out",
          f"{line}\n\n" + (
              "The room and the fans have taken notice. If nothing changes, "
              "the next step is asking for a trade." if loud else
              "It can still be settled. Talk to him, or fix what is "
              "bothering him."))


def weekly(app) -> dict:
    """One look at every NHL club. Returns {stage or "over": how many}."""
    counts = {}
    today = getattr(app, "current_date", None)
    if not isinstance(today, date):
        return counts
    for team in list(getattr(getattr(app, "league", None),
                             "teams", None) or ()):
        if getattr(team, "league_name", "") != NHL \
                or not getattr(team, "roster", None):
            continue
        club = _club(app, team, today)
        for player in list(team.roster):
            stage = _weigh(player, team, club, today)
            if stage is None:
                continue
            counts[stage] = counts.get(stage, 0) + 1
            if stage != "over":
                _reached(app, team, player, stage, club, today)
    return counts
