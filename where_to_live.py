# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Where a man wants to live.

Chris, 2027-01-02: market and location should matter to free agents, and
ambition should come out. Some want the lights of a big market. Some want
the sun, no state tax and a good contract: they are already living their
dream. Some want a hockey town, where the whole city lives the game, and
some want to be left alone somewhere quiet. Many want to be near home, and
for some the flag matters. And a man who only wants the Cup would play on
the moon.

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

#: How much a town lives its hockey, 0-1, by region and by club where the
#: region says too little. High is loud and demanding in any weather; low
#: turns up for winners.
_HOCKEY = {"QC": 1.0, "ON": .90, "AB": .90, "MB": .90, "BC": .85,
           "MN": .85, "MA": .82, "MI": .82, "NY": .72, "PA": .78,
           "IL": .68, "MO": .65, "CO": .65, "NJ": .58, "DC": .60,
           "WA": .60, "NV": .58, "OH": .52, "TN": .55, "TX": .48,
           "NC": .50, "UT": .52, "FL": .42, "CA": .38, "AZ": .35}
_HOCKEY_CLUB = {"Toronto Maple Leafs": .98, "Ottawa Senators": .78,
                "Buffalo Sabres": .84, "New York Rangers": .76,
                "New York Islanders": .66, "Philadelphia Flyers": .85,
                "Pittsburgh Penguins": .75, "Anaheim Ducks": .32,
                "Tampa Bay Lightning": .48, "Florida Panthers": .40}
ORDINARY_TOWN = .65

#: How much of the decision a place is, by ambition.
CARE = {"cup": .05, "ice_time": .09, "money": .12, "stability": .14,
        "home": .10, "good_life": .30,
        # coaches and staff have their own
        "stanley_cup": .05, "climb": .08, "developer": .10,
        "hometown": .14, "lifer": .18}
#: What the same contract is worth after tax, next to a middling state.
TAKE_HOME = {"none": 1.05, "low": 1.02, "mid": 1.0, "high": .97}


def _n(player, name, default=60.0) -> float:
    value = getattr(player, name, None)
    return float(default if value is None else value) / 100.0


def _clamp(value, low=0.0, high=1.0) -> float:
    return max(low, min(high, value))


def hockey_town(team) -> float:
    """0-1: Montreal is a mecca, Anaheim a fair-weather market."""
    from trade_engine import _team_locale, for_club
    try:
        name = getattr(team, "team_name", "") or ""
        region = _team_locale(team)[0]
        return float(for_club(_HOCKEY_CLUB, name, 0) or _HOCKEY.get(
            region, ORDINARY_TOWN))
    except Exception:
        return ORDINARY_TOWN


def place(team) -> dict:
    """{"lights", "sun", "tax", "town", "quiet"}, each 0-1, and the tax
    tier."""
    from club_finances import market_profile
    from trade_engine import _team_locale
    region, _country, tier = _team_locale(team)
    market = market_profile(team)["market"]
    lights = _clamp((market - .60) / .85)
    town = hockey_town(team)
    return {"lights": lights, "town": _clamp((town - .30) / .65),
            # Nobody knows him at the grocery store.
            "quiet": _clamp(1.25 - .45 * lights - .85 * town),
            "sun": _SUN.get(region, .35), "tax": _TAX.get(tier, .4),
            "tier": tier if region else "mid"}


def taste(player) -> dict:
    """{"lights", "good_life", "town", "quiet"}: what he wants from a
    place, adding up to 1. The same answer every time he is asked."""
    from reputation_system import controversy_baseline
    dice = random.Random(f"taste-{getattr(player, 'id', '')}")
    drama = controversy_baseline(player) / 100.0
    show = (_n(player, "flair") + _n(player, "confidence")) / 2 + .5 * drama
    drive = _n(player, "determination", 70)
    wants = {
        "lights": max(.02, show - .52) * dice.uniform(.3, 1.7),
        "good_life": max(.02, 1.08 - drive) * dice.uniform(.3, 1.7),
        # He wants the pressure, and can carry it.
        "town": max(.02, (drive + _n(player, "pressure_player", 70)) / 2
                    - .38) * dice.uniform(.3, 1.7),
        "quiet": max(.02, 1.18 - show) * dice.uniform(.3, 1.7)}
    if getattr(player, "ambition", "") == "good_life":
        wants["good_life"] = 3.0 * max(wants.values())
    # Most men have one real reason, not three.
    wants = {k: v ** 2 for k, v in wants.items()}
    total = sum(wants.values())
    return {k: v / total for k, v in wants.items()}


def allegiance(player) -> float:
    """0-1: how much he wants to play in his own country. Most men don't
    think about it much; for a few it is close to everything."""
    dice = random.Random(f"flag-{getattr(player, 'id', '')}")
    return dice.random() ** 2.2


def _home(player, team) -> tuple:
    """(-0.2 to 0.45, words): his own state or province, and his flag."""
    from trade_engine import _birth_locale, _team_locale
    region, country = _birth_locale(player)
    there, flag, _tier = _team_locale(team)
    if not country or not flag:
        return 0.0, ""
    flag_counts = allegiance(player)
    if region and region == there:
        return .22 + .20 * flag_counts, "it's close to home"
    if country not in ("USA", "Canada"):
        return 0.0, ""          # no club of his own over here
    if country == flag:
        return .16 * flag_counts, (
            f"he wants to play in {'the States' if flag == 'USA' else flag}"
            if flag_counts >= .6 else "")
    return -.24 * flag_counts, (
        f"he'd rather play in {'the States' if country == 'USA' else country}"
        if flag_counts >= .6 else "")


def spotlight(team) -> float:
    """What a loss or a headline weighs there, next to an ordinary town:
    about 1.25 in Montreal, 0.77 in Anaheim."""
    return 1.0 + .7 * (hockey_town(team) - ORDINARY_TOWN)


def _too_hot(player, team) -> float:
    """0-0.4: why a hockey town is the wrong place for some: every word
    is news there, and not everybody can carry a losing streak."""
    from reputation_system import controversy_baseline
    heat = max(0.0, hockey_town(team) - ORDINARY_TOWN) / .35
    drama = max(controversy_baseline(player),
                float(getattr(player, "controversy", 0) or 0)) / 100.0
    steady = (_n(player, "composure", 65) + _n(player, "pressure_player", 70)
              ) / 2
    return heat * (.30 * _clamp((drama - .45) / .45)
                   + .18 * _clamp((.60 - steady) / .25))


def coach_pull(coach, team) -> tuple:
    """(-1 to 1, words): what the place does for a coach's or a staff
    member's answer, for as much as he cares."""
    score, words = pull(coach, team)
    return max(-1.0, min(1.0, 11.0 * care(coach) * (score - .5))), words


def pull(player, team) -> tuple:
    """(0-1, words): how much he'd like to live there. About a half for an
    ordinary place; the words are for a real yes or a real no."""
    here, wants = place(team), taste(player)
    good = .7 * here["sun"] + .3 * here["tax"]
    score = (wants["lights"] * here["lights"]
             + wants["good_life"] * good
             + wants["town"] * here["town"]
             + wants["quiet"] * here["quiet"])
    home, home_words = _home(player, team)
    hot = _too_hot(player, team)
    score = _clamp(.5 + 1.15 * (score - .48) + home - hot)
    main = max(wants, key=wants.get)
    name = getattr(team, "team_name", "They")
    words = home_words
    if hot >= .12 and score < .5:
        words = f"he doesn't want to live under the microscope in {getattr(team, 'city', '') or 'that town'}"
    elif words and abs(home) >= .14:
        pass
    elif score >= .68:
        words = {"lights": "he wants the lights of a big market",
                 "good_life": "he wants the sunshine and "
                 + ("no state tax" if here["tier"] == "none"
                    else "an easy life"),
                 "town": "he wants to play where hockey is everything",
                 "quiet": "he wants a quiet place where he can just play"
                 }[main]
    elif score <= .28:
        words = {"lights": f"{name} are too small a stage for him",
                 "good_life": "he doesn't fancy the winters there",
                 "town": "he wants a real hockey town",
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
    from star_pacts import pull as plan
    score, _words = pull(player, team)
    mult = max(.88, min(1.12, (1.0 - 1.1 * care(player) * (score - .5))
                        / (1.0 + .5 * (take_home(team) - 1.0))))
    return mult * (1.0 - .10 * plan(player, team)[0])


def list_mult(player, team) -> tuple:
    """(multiplier, words) on the chance this club is on his no-trade
    list: he names the places he doesn't want to live."""
    score, words = pull(player, team)
    mult = max(.45, min(1.8, 1.0 - 3.2 * min(.2, care(player) + .05)
                        * 2 * (score - .5)))
    return mult, words if abs(mult - 1.0) >= .12 else ""
