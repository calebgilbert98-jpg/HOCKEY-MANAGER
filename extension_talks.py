"""How a player hears an extension offer from his own club.

The engine compared the money with his price and nothing else: a man who
hated it here and had asked to leave signed for the same as a happy one,
and you could offer a little more each time until you found his lowest
yes. Now his mood is in the price and his agent hears only a few offers.
"""
from datetime import date

OFFERS = 3          # refused offers his agent will hear
REST_DAYS = 21      # then the talks stop for this long
SOUR = 55           # below this he charges for staying
MOST_EXTRA = 0.25


def _mood(player) -> float:
    value = getattr(player, "happiness", 70)
    return 70.0 if value is None else float(value)


def premium(player) -> float:
    """What his mood adds to his price: 1.0 for a content man."""
    return 1.0 + MOST_EXTRA * max(0.0, min(1.0, (SOUR - _mood(player)) / 40))


def _day(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _state(player, today) -> dict:
    """{"refused": n, "last": iso}, or a clean one once he has rested."""
    talks = getattr(player, "extension_talks", None) or {}
    last, now = _day(talks.get("last")), _day(today)
    if last is None or now is None or not 0 <= (now - last).days < REST_DAYS:
        return {"refused": 0, "last": None}
    return talks


def refusal(player, today) -> str:
    """Why he won't talk today, or "" when he will."""
    name = getattr(player, "full_name", "He")
    if getattr(player, "transfer_requested", False) and _mood(player) < 50:
        return (f"{name} has asked to leave and won't talk about staying. "
                "Win him back first.")
    talks = _state(player, today)
    if talks["refused"] >= OFFERS:
        days = REST_DAYS - (_day(today) - _day(talks["last"])).days
        return (f"{name}'s agent has heard {OFFERS} offers he didn't like "
                f"and stopped listening. Try again in {days} "
                f"day{'' if days == 1 else 's'}.")
    return ""


def _heard(player, today, club) -> dict:
    """What this club's offers have got from him lately."""
    row = (getattr(player, "offers_heard", None) or {}).get(club) or {}
    last, now = _day(row.get("last")), _day(today)
    if last is None or now is None or not 0 <= (now - last).days < REST_DAYS:
        return {"refused": 0, "last": None}
    return row


def agent_closed(player, today, club="") -> str:
    """The same limit for another club's player or a free agent, counted
    for each club that asks: one club's low offers don't shut out others."""
    heard = _heard(player, today, club)
    if heard["refused"] < OFFERS:
        return ""
    days = REST_DAYS - (_day(today) - _day(heard["last"])).days
    return (f"{getattr(player, 'full_name', 'He')}'s agent has turned down "
            f"{OFFERS} offers from you and stopped listening. Try again in "
            f"{days} day{'' if days == 1 else 's'}, or sign his counter-offer "
            "if he made one.")


def note_refusal(player, today, club="") -> None:
    """One more offer from this club that he didn't take."""
    heard = dict(getattr(player, "offers_heard", None) or {})
    heard[club] = {"refused": _heard(player, today, club)["refused"] + 1,
                   "last": str(today)[:10]}
    player.offers_heard = heard


def offers_left(player, today) -> int:
    return max(0, OFFERS - _state(player, today)["refused"])


def decide(player, salary, years, today) -> bool:
    """His answer. A no is remembered."""
    if refusal(player, today):
        return False
    if player.negotiate_contract(salary / premium(player), years):
        player.extension_talks = None
        player.transfer_requested = False
        player.fallout = None
        return True
    player.extension_talks = {
        "refused": _state(player, today)["refused"] + 1,
        "last": str(today)[:10]}
    return False
