# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Star-surname filter for generated players.

P-5 (playtest 2026-09-28): the fictional name pools contain real NHL star
surnames, so generated free agents / prospects showed up as "Mikko Rantanen",
"Klaus Draisaitl", "Artturi Granlund" -- real surnames attached to invented
first names. In a league that also carries the real players, that breaks the
fiction and confuses.

Fix: a curated blocklist of instantly-recognizable real-player surnames.
Generation re-rolls while the pick is blocked (bounded -- always terminates).
Real players are untouched; only fictional generation goes through this.

The bar for the list is "would a casual fan recognize the surname and assume
it's the real guy". Common surnames shared with a star (Smith, Johnson) (and Price, Stone,
Hughes, Roy) stay legal -- the pools need their flavor, and "Lars Johnson" confuses nobody.
"""

import random
import unicodedata


def _fold(s):
    """Lowercase ASCII fold for comparison (handles accents/umlauts)."""
    try:
        return unicodedata.normalize("NFKD", str(s)).encode(
            "ascii", "ignore").decode("ascii").lower()
    except Exception:
        return str(s).lower()


# Recognizable real-NHL surnames, folded. Generated players may not use these.
BLOCKED_SURNAMES = frozenset(_fold(n) for n in [
    # The three reported collisions
    "Rantanen", "Draisaitl", "Granlund",
    # Current superstars
    "McDavid", "MacKinnon", "Kucherov", "Matthews", "Crosby", "Ovechkin",
    "Malkin", "Stamkos", "Tavares", "Marner", "Nylander", "Pastrnak",
    "Marchand", "Barkov", "Laine", "Aho", "Eichel",
    "Gaudreau", "Tkachuk", "Kaprizov", "Toews", "Kopitar", "Bedard",
    "Celebrini", "Michkov", "Suzuki", "Caufield", "Reinhart", "Verhaeghe",
    # Star defensemen
    "Makar", "Josi", "Karlsson", "Heiskanen", "Dahlin",
    "Ekblad", "Pietrangelo", "Hedman", "Letang", "Chara",
    "Doughty", "Subban", "Seider",
    # Star goalies
    "Vasilevskiy", "Hellebuyck", "Saros", "Sorokin", "Shesterkin",
    "Oettinger", "Bobrovsky", "Lundqvist", "Rask", "Rinne",
    "Fleury", "Brodeur", "Hasek",
    # All-time icons
    "Gretzky", "Lemieux", "Orr", "Messier", "Yzerman", "Sakic",
    "Forsberg", "Jagr", "Selanne", "Bure", "Fedorov", "Modano",
    "Lindros", "Trottier", "Bossy", "Lafleur", "Beliveau", "Plante",
    "Sawchuk", "Chelios", "Lidstrom", "Pronger", "Niedermayer",
    # Real head coaches with a name of their own
    "Boudreau", "Bowness", "Brind'Amour", "Carlyle", "Hakstol", "Hitchcock",
    "Laviolette", "McLellan", "Quenneville", "Sutter", "Therrien",
    "Tippett", "Tortorella", "Trotz", "Vigneault", "Babcock",
])


def is_blocked_surname(surname):
    """True if a generated player may not use this surname."""
    try:
        return _fold(surname) in BLOCKED_SURNAMES
    except Exception:
        return False


def pick_surname(pool, tries=12, rng=random):
    """Pick a surname from pool, re-rolling blocked star names.

    Bounded: after `tries` blocked picks it accepts the last candidate
    rather than looping forever on a pathological pool. Never raises.
    """
    try:
        pool = list(pool or [])
        if not pool:
            return ""
        cand = rng.choice(pool)
        for _ in range(tries):
            if not is_blocked_surname(cand):
                return cand
            cand = rng.choice(pool)
        return cand
    except Exception:
        try:
            return rng.choice(list(pool or ["Player"]))
        except Exception:
            return "Player"
