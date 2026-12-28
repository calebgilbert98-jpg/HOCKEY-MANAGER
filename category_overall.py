#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Category overalls, archetypes and role fit (visible, explainable).

Overall is not one opaque number: category ratings (skating, shooting,
passing, defence, physical, mental; goalie set separate) roll into a
position-weighted overall, the top categories name the archetype, and
role fit scores the player against lineup roles (top-six scorer,
shutdown D, PP QB, PK forward, enforcer...).  Physical category uses
the shared hitting model, so size shows up bounded, attributes first.
"""
from __future__ import annotations

def _a(p, name, default=70.0):
    try:
        v = getattr(p, name, None)
        if v is None and name.endswith("_positioning"):
            v = getattr(p, "positioning", None)
        return float(v) if v is not None else default
    except (TypeError, ValueError):
        return default

def _blend(p, members):
    return sum(_a(p, n) * w for n, w in members)

SKATER_CATEGORIES = {
    "skating": [("skating", .35), ("speed", .30), ("agility", .20), ("balance", .15)],
    "shooting": [("shooting_accuracy", .35), ("wristshot", .25), ("slapshot", .15),
                 ("one_timer", .15), ("composure", .10)],
    "passing": [("passing", .40), ("vision", .30), ("passing_creativity", .15),
                ("hockey_iq", .15)],
    "puck_skill": [("puck_handling", .40), ("deking", .25), ("flair", .15),
                   ("agility", .20)],
    "defence": [("defensive_awareness", .30), ("defensive_positioning", .30),
                ("pokecheck", .15), ("shot_blocking", .10), ("anticipation", .15)],
    "mental": [("hockey_iq", .30), ("determination", .20), ("composure", .20),
               ("leadership", .10), ("work_ethic", .20)],
}
GOALIE_CATEGORIES = {
    "reflexes": [("reflexes", .45), ("glove_hand", .25), ("stick_side", .15),
                 ("agility", .15)],
    "positioning": [("positioning", .50), ("anticipation", .30), ("vision", .20)],
    "rebound_control": [("rebound_control", .60), ("composure", .20), ("balance", .20)],
    "puck_play": [("puck_handling", .50), ("passing", .50)],
    "mental": [("composure", .35), ("determination", .25), ("pressure_player", .20),
               ("focus", .20)],
}
POSITION_WEIGHTS = {
    "C": {"skating": .16, "shooting": .16, "passing": .20, "puck_skill": .14,
          "defence": .16, "physical": .08, "mental": .10},
    "LW": {"skating": .17, "shooting": .20, "passing": .14, "puck_skill": .15,
           "defence": .13, "physical": .11, "mental": .10},
    "RW": {"skating": .17, "shooting": .20, "passing": .14, "puck_skill": .15,
           "defence": .13, "physical": .11, "mental": .10},
    "D": {"skating": .16, "shooting": .08, "passing": .16, "puck_skill": .10,
          "defence": .28, "physical": .12, "mental": .10},
    "G": {"reflexes": .30, "positioning": .30, "rebound_control": .18,
          "puck_play": .07, "mental": .15},
}
ROLES = {
    "Top-line scorer": {"shooting": .40, "puck_skill": .25, "skating": .20, "passing": .15},
    "Playmaking centre": {"passing": .40, "mental": .20, "skating": .15, "defence": .15, "puck_skill": .10},
    "Two-way forward": {"defence": .30, "passing": .20, "skating": .20, "mental": .15, "shooting": .15},
    "Power forward": {"physical": .35, "shooting": .30, "skating": .15, "puck_skill": .10, "mental": .10},
    "Checking-line forward": {"defence": .35, "physical": .30, "skating": .20, "mental": .15},
    "Enforcer": {"physical": .65, "mental": .20, "skating": .15},
    "PP quarterback": {"passing": .40, "shooting": .25, "puck_skill": .20, "mental": .15},
    "Shutdown defenceman": {"defence": .45, "physical": .25, "skating": .15, "mental": .15},
    "Puck-moving defenceman": {"passing": .35, "skating": .30, "puck_skill": .20, "defence": .15},
    "PK specialist": {"defence": .45, "skating": .25, "mental": .20, "physical": .10},
}
ARCHETYPE_RULES = [
    ("Sniper", lambda c: c["shooting"] >= 82 and c["shooting"] >= c["passing"] + 6),
    ("Playmaker", lambda c: c["passing"] >= 82 and c["passing"] >= c["shooting"] + 6),
    ("Power Forward", lambda c: c["physical"] >= 80 and c["shooting"] >= 72),
    ("Enforcer", lambda c: c["physical"] >= 84 and c["shooting"] < 65),
    ("Shutdown Defenceman", lambda c: c["defence"] >= 82 and c["physical"] >= 72),
    ("Puck-Moving Defenceman", lambda c: c["passing"] >= 80 and c["skating"] >= 78),
    ("Two-Way Forward", lambda c: c["defence"] >= 76 and c["shooting"] >= 72),
    ("Speedster", lambda c: c["skating"] >= 86),
    ("Grinder", lambda c: c["physical"] >= 74 and c["mental"] >= 74),
]

def _position(p):
    raw = str(getattr(getattr(p, "primary_position", None), "value",
                      getattr(p, "primary_position", "")) or "").upper()
    if "GOAL" in raw or raw == "G":
        return "G"
    if raw in ("D", "LD", "RD", "DEFENSE", "DEFENCE"):
        return "D"
    return raw if raw in POSITION_WEIGHTS else "C"

def category_ratings(player):
    pos = _position(player)
    table = GOALIE_CATEGORIES if pos == "G" else SKATER_CATEGORIES
    cats = {k: round(_blend(player, m), 1) for k, m in table.items()}
    if pos != "G":
        try:
            import hitting_model as hm
            cats["physical"] = round(min(99.0, hm.hitting_rating(player)), 1)
        except Exception:
            cats["physical"] = round(_blend(player, [("checking", .4),
                                        ("strength", .35), ("balance", .25)]), 1)
    return cats

def overall(player):
    pos = _position(player)
    cats = category_ratings(player)
    w = POSITION_WEIGHTS[pos]
    return round(sum(cats[k] * wt for k, wt in w.items()), 1)

def archetype(player):
    cats = category_ratings(player)
    if _position(player) == "G":
        best = max(cats, key=cats.get)
        return {"reflexes": "Reflex Goalie", "positioning": "Positional Goalie",
                "rebound_control": "Rebound-Control Goalie",
                "puck_play": "Puck-Playing Goalie",
                "mental": "Ice-Cold Goalie"}.get(best, "Goalie")
    for name, rule in ARCHETYPE_RULES:
        try:
            if rule(cats):
                return name
        except Exception:
            continue
    return "Balanced Skater"

def role_fit(player):
    """Ranked [(role, fit 0-100)] for skater roles (goalie: starter/backup)."""
    cats = category_ratings(player)
    if _position(player) == "G":
        ov = overall(player)
        return [("Starting goalie", round(ov, 1)),
                ("Backup goalie", round(min(99.0, ov + 6), 1))]
    ranked = [(role, round(sum(cats[k] * w for k, w in members.items()), 1))
              for role, members in ROLES.items()]
    return sorted(ranked, key=lambda r: -r[1])

def explain(player):
    cats = category_ratings(player)
    fits = role_fit(player)
    return {"position": _position(player), "overall": overall(player),
            "categories": cats, "archetype": archetype(player),
            "best_role": fits[0], "role_fit": fits,
            "label": f"{overall(player):.0f} OVR · {archetype(player)} · "
                     f"best fit {fits[0][0]} ({fits[0][1]:.0f})"}
