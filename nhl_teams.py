# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Canonical NHL team list for Puck Dynasty.

Extracted from the launcher's team data. Used as a fallback when a full
league structure isn't available (e.g. main.py's basic league bootstrap).

A club goes by more than one name ("New York Rangers", "NY Rangers"). Tables
keyed by club are read through :func:`for_club`, so every name finds its row.
"""
import re
import unicodedata
from functools import lru_cache

NHL_TEAMS = [
    # Eastern Conference - Metropolitan
    "Carolina Hurricanes",
    "Columbus Blue Jackets",
    "New Jersey Devils",
    "NY Islanders",
    "NY Rangers",
    "Philadelphia Flyers",
    "Pittsburgh Penguins",
    "Washington Capitals",
    # Eastern Conference - Atlantic
    "Boston Bruins",
    "Buffalo Sabres",
    "Detroit Red Wings",
    "Florida Panthers",
    "Montreal Canadiens",
    "Ottawa Senators",
    "Tampa Bay Lightning",
    "Toronto Maple Leafs",
    # Western Conference - Central
    "Chicago Blackhawks",
    "Colorado Avalanche",
    "Dallas Stars",
    "Minnesota Wild",
    "Nashville Predators",
    "St. Louis Blues",
    "Utah Hockey Club",
    "Winnipeg Jets",
    # Western Conference - Pacific
    "Anaheim Ducks",
    "Calgary Flames",
    "Edmonton Oilers",
    "Los Angeles Kings",
    "San Jose Sharks",
    "Seattle Kraken",
    "Vancouver Canucks",
    "Vegas Golden Knights",
]

ALIASES = {
    "new york islanders": "NY Islanders",
    "new york rangers": "NY Rangers",
    "utah mammoth": "Utah Hockey Club",
    "arizona coyotes": "Utah Hockey Club",
    "saint louis blues": "St. Louis Blues",
}


def normal(name):
    """A club name without accents, dots or capitals."""
    s = unicodedata.normalize("NFKD", str(name or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z ]", "", s.lower()).strip()


@lru_cache(maxsize=1024)
def _key(name):
    plain = normal(name)
    return normal(ALIASES.get(plain, plain))


def same_club(a, b):
    return a == b or (bool(_key(a)) and _key(a) == _key(b))


def for_club(table, name, default=None):
    """``table``'s entry for a club, whichever of its names either uses."""
    if name in table:
        return table[name]
    wanted = _key(name)
    if not wanted:
        return default
    return next((v for k, v in table.items() if _key(k) == wanted), default)
