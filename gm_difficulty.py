# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""GM difficulty: one startup setting, whole game.

Easy/Normal/Hard/Elite scales AI GM *competence* only: evaluation
noise, pick temperature, negotiation toughness, contract overpay.
Personalities still come from the in-game GM staff (ai_gm_identity);
difficulty never leaks fog, never cheats the cap, never rubber-bands
results. Normal is the identity (all multipliers 1.0 / no extra
noise) so existing balance and old saves are unchanged.
"""
from dataclasses import dataclass

LEVELS = ("Easy", "Normal", "Hard", "Elite")


@dataclass(frozen=True)
class GMParams:
    level: str
    temp_scale: float      # draft pick temperature (higher = sloppier)
    noise: float           # evaluation noise half-width (fraction)
    toughness: float       # trade accept threshold multiplier
    overpay: float         # contract offer multiplier vs ask
    claim_bar: float       # waiver/FA target score multiplier needed


_PARAMS = {
    "Easy":   GMParams("Easy",   1.80, 0.06, 0.92, 1.06, 0.85),
    "Normal": GMParams("Normal", 1.00, 0.00, 1.00, 1.00, 1.00),
    "Hard":   GMParams("Hard",   0.55, 0.00, 1.05, 0.97, 1.10),
    "Elite":  GMParams("Elite",  0.30, 0.00, 1.09, 0.94, 1.20),
}


def normalize(level) -> str:
    s = str(level or "Normal").strip().title()
    return s if s in _PARAMS else "Normal"


def params(level=None) -> GMParams:
    return _PARAMS[normalize(level)]


def resolve(obj=None, default="Normal") -> str:
    """Find difficulty from team/league/game/manager/startup dict.

    Old saves have none of these -> Normal.
    """
    seen = set()
    queue = [obj]
    while queue:
        o = queue.pop(0)
        if o is None or id(o) in seen:
            continue
        seen.add(id(o))
        if isinstance(o, str):
            return normalize(o)
        if isinstance(o, dict):
            if o.get("gm_difficulty"):
                return normalize(o["gm_difficulty"])
            continue
        v = getattr(o, "gm_difficulty", None)
        if v:
            return normalize(v)
        ss = getattr(o, "startup_settings", None)
        if isinstance(ss, dict) and ss.get("gm_difficulty"):
            return normalize(ss["gm_difficulty"])
        for attr in ("league", "_league_ref", "game_manager", "game",
                     "_game_manager", "app"):
            nxt = getattr(o, attr, None)
            if nxt is not None and nxt is not o:
                queue.append(nxt)
    return normalize(default)


def for_obj(obj=None) -> GMParams:
    return params(resolve(obj))


def stamp(league, level) -> str:
    """Stamp difficulty onto league + every team (decision paths have
    a team even when they have no league/app reference)."""
    lvl = normalize(level)
    try:
        league.gm_difficulty = lvl
    except Exception:
        pass
    for t in getattr(league, "teams", []) or []:
        try:
            t.gm_difficulty = lvl
        except Exception:
            pass
    return lvl
