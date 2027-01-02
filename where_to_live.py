# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Where a man wants to live.

Chris, 2027-01-02: market and location should matter to free agents, and
ambition should come out. Some want the lights of a big market. Some want
the sun, no state tax and a good contract: they are already living their
dream. Some want to be left alone somewhere quiet. And a man who only
wants the Cup would play on the moon.

A taste is his own: it comes from his personality and it stays with him.
What it is worth against winning, money and ice time is his ambition.
"""
import random

#: How warm a winter is, by state or province (trade_engine's regions).
_SUN = {"FL": 1.0, "CA": .9, "NV": .8, "AZ": .95, "TX": .75, "GA": .7,
        "NC": .6, "TN": .55, "DC": .4, "MO": .35, "WA": .35, "BC": .35,
        "CO": .35, "UT": .35, "NJ": .3, "NY": .3, "PA": .25, "OH": .25,
        "MA": .2, "IL": .2, "MI": .15, "ON": .15, "QC": .1, "MN": .1,
        "AB": .05, "MB": 0.0}
_TAX = {"none": 1.0, "low": .6, "mid": .4, "high": .1}

#: How much of the decision a place is, by ambition.
CARE = {"cup": .05, "ice_time": .09, "money": .12, "stability": .14,
        "home": .10, "good_life": .30}
#: What the same contract is worth after tax, next to a middling state.
TAKE_HOME = {"none": 1.05, "low": 1.02, "mid": 1.0, "high": .97}


def _n(player, name, default=60.0) -> float:
    value = getattr(player, name, None)
    return float(default if value is None else value) / 100.0


def _clamp(value, low=0.0, high=1.0) -> float:
    return max(low, min(high, value))


def place(team) -> dict:
    """{"lights", "sun", "tax", "quiet"}, each 0-1, and the tax tier."""
    from club_finances import market_profile
    from trade_engine import _team_locale
    region, _country, tier = _team_locale(team)
    market = market_profile(team)["market"]
    lights = _clamp((market - .60) / .85)
    return {"lights": lights, "quiet": 1.0 - lights,
            "sun": _SUN.get(region, .35), "tax": _TAX.get(tier, .4),
            "tier": tier if region else "mid"}


def taste(player) -> dict:
    """{"lights", "good_life", "quiet"}: what he wants from a place,
    adding up to 1. The same answer every time he is asked."""
    from reputation_system import controversy_baseline
    dice = random.Random(f"taste-{getattr(player, 'id', '')}")
    drama = controversy_baseline(player) / 100.0
    show = (_n(player, "flair") + _n(player, "confidence")) / 2 + .5 * drama
    drive = _n(player, "determination", 70)
    wants = {
        "lights": max(.02, show - .50) * dice.uniform(.3, 1.7),
        "good_life": max(.02, 1.10 - drive) * dice.uniform(.3, 1.7),
        "quiet": max(.02, 1.00 - show) * dice.uniform(.3, 1.7)}
    if getattr(player, "ambition", "") == "good_life":
        wants["good_life"] = 3.0 * max(wants.values())
    # Most men have one real reason, not three.
    wants = {k: v ** 2 for k, v in wants.items()}
    total = sum(wants.values())
    return {k: v / total for k, v in wants.items()}


def pull(player, team) -> tuple:
    """(0-1, words): how much he'd like to live there. About a half for an
    ordinary place; the words are for a real yes or a real no."""
    here, wants = place(team), taste(player)
    good = .7 * here["sun"] + .3 * here["tax"]
    score = (wants["lights"] * here["lights"]
             + wants["good_life"] * good
             + wants["quiet"] * here["quiet"])
    score = _clamp(.5 + 1.15 * (score - .5))
    main = max(wants, key=wants.get)
    name = getattr(team, "team_name", "They")
    words = ""
    if score >= .68:
        words = {"lights": "he wants the lights of a big market",
                 "good_life": "he wants the sunshine and "
                 + ("no state tax" if here["tier"] == "none"
                    else "an easy life"),
                 "quiet": "he wants a quiet place where he can just play"
                 }[main]
    elif score <= .28:
        words = {"lights": f"{name} are too small a stage for him",
                 "good_life": "he doesn't fancy the winters there",
                 "quiet": "he doesn't want that much attention"}[main]
    return score, words


def care(player) -> float:
    """The share of his decision the place is, 0-0.35: by ambition, and a
    little by the man."""
    base = CARE.get(getattr(player, "ambition", ""), .11)
    dice = random.Random(f"place-{getattr(player, 'id', '')}")
    # A family that has settled somewhere, and money already made.
    age = int(getattr(player, "age", 27) or 27)
    return min(.35, base * dice.uniform(.7, 1.3)
               * (1.15 if age >= 30 else .8 if age <= 23 else 1.0))


def take_home(team) -> float:
    """What a dollar there is worth to him after tax."""
    return TAKE_HOME[place(team)["tier"]]


def ask_mult(player, team) -> float:
    """What he asks there next to an ordinary place: he takes a little
    less to live where he wants and a little more where he doesn't."""
    score, _words = pull(player, team)
    return max(.88, min(1.12, (1.0 - 1.1 * care(player) * (score - .5))
                        / (1.0 + .5 * (take_home(team) - 1.0))))


def list_mult(player, team) -> tuple:
    """(multiplier, words) on the chance this club is on his no-trade
    list: he names the places he doesn't want to live."""
    score, words = pull(player, team)
    mult = max(.45, min(1.8, 1.0 - 3.2 * min(.2, care(player) + .05)
                        * 2 * (score - .5)))
    return mult, words if abs(mult - 1.0) >= .12 else ""
