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


# ---------------------------------------------------------------------------
# The career's own rules: the setup wizard's other switches.
# ---------------------------------------------------------------------------
# One career runs per process, so the engines read one live copy. It is set
# when a career starts and again when one is loaded (older saves: defaults).

@dataclass(frozen=True)
class CareerRules:
    injuries: bool = True         # "Injuries": off means nobody gets hurt
    morale: bool = True           # "Morale system": off holds it level
    difficulty: str = "Normal"    # Rookie / Normal / Veteran / Legend
    trade_difficulty: str = "Realistic"

    @property
    def injury_rate(self) -> float:
        """Share of the league injury rate that applies."""
        return 1.0 if self.injuries else 0.0

    @property
    def trade_ask(self) -> float:
        """How much more (or less) AI GMs want from a human GM."""
        return (1.0
                + {"Rookie": -0.04, "Veteran": 0.03,
                   "Legend": 0.06}.get(self.difficulty, 0.0)
                + {"Easy": -0.05, "Hard": 0.05,
                   "Very Hard": 0.10}.get(self.trade_difficulty, 0.0))

    @property
    def board_blame(self) -> float:
        """How hard the board takes a bad result."""
        return {"Rookie": 0.75, "Veteran": 1.15,
                "Legend": 1.35}.get(self.difficulty, 1.0)


#: Where morale has no effect in any engine.
NEUTRAL_MORALE = 70

_career_rules = CareerRules()


def career_rules() -> CareerRules:
    return _career_rules


def set_career_rules(values=None) -> CareerRules:
    """Make `values` (wizard or save, unknown keys ignored) the live rules."""
    global _career_rules
    fields = CareerRules.__dataclass_fields__
    _career_rules = CareerRules(
        **{k: v for k, v in dict(values or {}).items() if k in fields})
    return _career_rules


def career_rules_dict() -> dict:
    return {k: getattr(_career_rules, k)
            for k in CareerRules.__dataclass_fields__}


def hold_morale_level(league) -> None:
    """Morale system off: nobody's mood moves, so nothing reads one."""
    if _career_rules.morale:
        return
    for team in getattr(league, "teams", None) or []:
        for bucket in ("roster", "ahl_roster", "prospects"):
            for player in getattr(team, bucket, None) or []:
                player.morale = NEUTRAL_MORALE
