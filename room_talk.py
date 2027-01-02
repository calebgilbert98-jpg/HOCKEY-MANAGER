# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""What is wrong in the room, at the season meeting and with the owner.

PD-58 (Chris, 2026-12-31): meetings have to know about the feuds and the
disputes, and change them. The coach brings up the worst one by name. What
the two of you agree is done there and then, and if you said you'd sort it
out yourself, he looks at it again six weeks later.

One set of rules: an AI general manager answers from his own head coach's
strengths, a person picks. The promise is kept with the player's dispute
(``player.fallout["told_coach"]``), so it is saved with him.
"""
import itertools
from datetime import date, timedelta

CHECK_AFTER = 42        # days
FEUD = -45


def _name(man) -> str:
    return getattr(man, "full_name", None) or "He"


def _last(man) -> str:
    return getattr(man, "last_name", "") or _name(man)


def _num(man, name, default=60.0) -> float:
    value = getattr(man, name, None)
    return float(default if value is None else value)


def topic(team):
    """The worst thing in the room, or None: {"kind": "dispute" | "feud",
    "men": [...], "with", "about"}."""
    import fallouts
    for player in fallouts.open_ones(team):
        now = player.fallout
        return {"kind": "dispute", "men": [player], "with": now["with"],
                "about": fallouts.CAUSES[now["why"]][2]}
    worst = None
    men = sorted(getattr(team, "roster", None) or (),
                 key=lambda p: -p.overall_rating())[:14]
    for a, b in itertools.combinations(men, 2):
        value = min(float((getattr(p, "relationships", None) or {}).get(
            getattr(q, "id", None), 0)) for p, q in ((a, b), (b, a)))
        if value <= FEUD and (worst is None or value < worst[0]):
            worst = (value, a, b)
    if worst:
        return {"kind": "feud", "men": [worst[1], worst[2]],
                "with": None, "about": "each other"}
    return None


def raises(team, coach) -> str:
    """How the coach brings it up."""
    now = topic(team)
    if now is None:
        return ""
    if now["kind"] == "feud":
        a, b = now["men"]
        return (f"There's something we have to talk about. {_last(a)} and "
                f"{_last(b)} can't be in the same room. The others see it.")
    man = now["men"][0]
    if now["with"] == "coach":
        return (f"I'd rather you hear it from me. {_last(man)} has a problem "
                f"with me. It's about {now['about']}.")
    return (f"{_last(man)} isn't happy with the club. It's about "
            f"{now['about']}. I can keep him playing. I can't fix that.")


def options(team) -> list:
    """[(key, what you say, what it means)]."""
    now = topic(team)
    if now is None:
        return []
    if now["kind"] == "feud":
        return [("sit", "Sit them down together.",
                 "It can clear the air or blow up. It depends on them."),
                ("coach", "You know them. You handle it.",
                 "It rides on how he is with people."),
                ("leave", "They're professionals. Leave it.",
                 "Nothing changes, and he'd hoped for more.")]
    return [("mine", "I'll sort it out with him.",
             "He'll look at it again in six weeks."),
            ("coach", "You talk to him.",
             "It rides on how he is with people."),
            ("leave", "He'll get over it.",
             "He might not.")]


def _trust(coach, points) -> int:
    if coach is not None:
        coach.gm_trust = max(0.0, min(100.0, _num(
            coach, "gm_trust", 70) + points))
    return points


def settle(team, coach, key, today=None, trust=True) -> tuple:
    """Do it. Returns (what he says, trust points, a note to keep)."""
    import fallouts
    from reputation_system import nudge_relationship
    now = topic(team)
    if now is None or key not in [o[0] for o in options(team)]:
        return "", 0, ""
    man = now["men"][0]
    people = (_num(coach, "man_management") - 60.0) / 40.0
    points, note = 0, ""
    if now["kind"] == "feud":
        a, b = now["men"]
        pair = f"{_last(a)} and {_last(b)}"
        if key == "sit":
            cool = sum(_num(p, n, 65) for p in (a, b) for n in (
                "composure", "teamwork", "discipline")) / 6.0
            better = int(round((cool - 58.0) * 1.3))
            better = max(-15, min(35, better))
            nudge_relationship(a, b, better, "sat down together")
            points = 1 if better > 0 else -1
            text = ("I'll set it up. Those two can talk like grown men."
                    if better > 0 else
                    "I'll set it up. Don't expect them to shake hands.")
        elif key == "coach":
            nudge_relationship(a, b, int(round(10 + 18 * people)),
                               "the coach stepped in")
            points, text = 2, "Leave it with me."
        else:
            points, text = -2, "All right. I hope you're right about them."
        note = f"{pair}: " + {
            "sit": "sit them down together", "coach": "the coach handles it",
            "leave": "left alone"}[key]
    else:
        if key == "mine":
            fallouts.calm(man, 4)
            day = today or date.today()
            man.fallout["told_coach"] = {
                "coach": str(getattr(coach, "id", "")),
                "heat": float(man.fallout["heat"]),
                "check": (day + timedelta(days=CHECK_AFTER)).isoformat()}
            points = 2
            text = (f"Good. I'll ask you about {_last(man)} again "
                    "in a few weeks.")
        elif key == "coach":
            own = now["with"] == "coach"
            fallouts.calm(man, (6 if own else 3) + 12 * people)
            points = 1 if own else -1
            text = ("I'll talk to him. I should have done it sooner." if own
                    else "I'll try. It isn't me he's waiting to hear from.")
        else:
            fallouts.calm(man, -5)
            points = -3
            text = "I don't think this goes away by itself."
        note = f"{_last(man)}: " + {
            "mine": "you sort it out with him",
            "coach": "the coach talks to him",
            "leave": "left alone"}[key]
    if trust:
        _trust(coach, points)
    return text, points, note


def ai_settle(team, coach, today=None) -> str:
    """An AI general manager. He hands it to a coach who is good with
    people, and otherwise does it himself."""
    now = topic(team)
    if now is None:
        return ""
    people = _num(coach, "man_management")
    key = "coach" if people >= 72 or (
        now["with"] == "coach" and people >= 60) else (
            "sit" if now["kind"] == "feud" else "mine")
    settle(team, coach, key, today)
    return key


def look_again(app, team, coach, player, held, over, today) -> str:
    """Six weeks on, or as soon as it has blown over: did you do what you
    said? He tells you, and his trust in you moves. Returns his words."""
    now = getattr(player, "fallout", None) or {}
    if not over and str(today)[:10] < held["check"]:
        return ""
    now.pop("told_coach", None)
    if coach is None or str(getattr(coach, "id", "")) != held["coach"]:
        return ""                       # he wasn't the man you told
    still = not over and float(now.get("heat", 0)) >= held["heat"] - 6
    _trust(coach, -5 if still else 4)
    name = _name(player)
    words = (f"You said you'd sort it out with {name}. He's no better than "
             "he was when we talked." if still else
             f"Whatever you said to {name}, it worked. Thank you.")
    _letter(app, team, coach, f"About {_last(player)}", words, today)
    return words


def _letter(app, team, coach, subject, words, today) -> None:
    import headlines
    from game_classes import EmailMessage
    for club in headlines.human_teams(app):
        if club is team:
            club.inbox.add_message(EmailMessage(
                sender=_name(coach), sender_type="Coach", subject=subject,
                content=words, category="Team", date_sent=today))


# --- the owner --------------------------------------------------------------

def owner_asks(team) -> tuple:
    """(how much harder he is to win over, 0-0.25, what he says): a row
    that got into the papers comes up when you ask him for time."""
    import fallouts
    public = fallouts.open_ones(team, stage=fallouts.PUBLIC)
    if not public:
        return 0.0, ""
    names = " and ".join(_last(p) for p in public[:2])
    return min(.25, .10 * len(public)), (
        f" He wanted to know why he has to read about {names} in the paper.")
