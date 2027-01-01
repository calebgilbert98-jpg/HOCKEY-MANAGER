#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Shared hitting / body-physics model (Caleb design, 2026-12-23).

NOT NHL Legacy's model.  There, effective size (height+weight scaled by a
harsh BMI factor with a cliff) dominates and a 300 lb hitter is penalized
back to ordinary.  Here attributes/stats do most of the work (~80-85% of
the outcome) and size is a smaller, bounded modifier:

  * Attribute composite (checking/bodycheck/strength/aggression/balance/
    defensive positioning) is the primary term.
  * Size modifier is bounded [0.90, 1.15], built from height and mass
    with diminishing (log) returns and NO BMI cliff: at equal 99 hitting
    attributes, 6'5"/300 lb (x1.077) clearly out-modifies 5'9"/185 lb
    (x0.965), yet a small elite hitter still beats a big mediocre one
    because the composite gap dwarfs the size gap.
  * Excess mass is paid for separately -- skating, stamina, agility and
    injury load -- it never erases the hitting advantage.
  * Target resistance is mostly balance/strength/awareness/agility with
    a smaller bounded size term; a braced target resists more.

One decision, every fidelity: GameSim, quick/AdvGS synthetic stats,
impact tiers, mesh puck-win probability and the visualizer magnitude
all read this module.  Never raises; old saves / missing fields default
to a 6'1", 200 lb, 70-attribute skater.
"""
from __future__ import annotations

import math
import re

REF_HEIGHT_IN = 73.0          # 6'1"
REF_WEIGHT_LB = 200.0
SIZE_MOD_MIN, SIZE_MOD_MAX = 0.90, 1.15
RESIST_SIZE_MIN, RESIST_SIZE_MAX = 0.94, 1.08

# Attribute composite: weights sum to 1.  Checking/bodycheck are the
# technique, strength drives through, aggression commits, balance and
# defensive positioning keep the hitter upright and on angle.
HIT_MEMBERS = (
    ("checking", 0.30),
    ("bodycheck", 0.25),
    ("strength", 0.20),
    ("aggressiveness", 0.10),
    ("balance", 0.075),
    ("defensive_positioning", 0.075),
)
RESIST_MEMBERS = (
    ("balance", 0.35),
    ("strength", 0.35),
    ("anticipation", 0.15),
    ("agility", 0.15),
)


def _attr(p, name, default=70.0):
    try:
        v = getattr(p, name, None)
        if v is None and name == "defensive_positioning":
            v = getattr(p, "positioning", None)
        return float(v) if v is not None else default
    except (TypeError, ValueError):
        return default


def height_inches(player) -> float:
    """Parse height from str (6'5\"), inches, cm, or feet float."""
    raw = getattr(player, "height", None)
    try:
        if isinstance(raw, str):
            m = re.match(r"\s*(\d+)\s*'\s*(\d+(?:\.\d+)?)?", raw)
            if m:
                return int(m.group(1)) * 12 + float(m.group(2) or 0)
            raw = float(raw)
        v = float(raw)
    except (TypeError, ValueError):
        return REF_HEIGHT_IN
    if v > 120:                 # centimetres
        return v / 2.54
    if v < 9:                   # feet
        v *= 12.0
    if v < 60:                  # missing or broken data, not a tiny player
        return REF_HEIGHT_IN
    return v


def weight_lb(player) -> float:
    try:
        v = float(getattr(player, "weight", REF_WEIGHT_LB) or REF_WEIGHT_LB)
    except (TypeError, ValueError):
        return REF_WEIGHT_LB
    if 40 < v < 130:            # kilograms
        v *= 2.20462
    return min(420.0, max(110.0, v))


def size_modifier(player) -> float:
    """Bounded [0.90, 1.15] hitting size modifier, diminishing returns.

    Mass term is logarithmic (each doubling adds the same, so 300 lb is
    better than 240 but not 25% better); height term is linear and
    small.  No BMI term at all -- mass never turns against the hitter.
    6'5"/300 -> 1.077; 6'1"/200 -> 1.000; 5'9"/185 -> 0.965.
    """
    h = height_inches(player)
    w = weight_lb(player)
    mod = 1.0 + 0.006 * (h - REF_HEIGHT_IN) \
        + 0.09 * math.log2(w / REF_WEIGHT_LB)
    return max(SIZE_MOD_MIN, min(SIZE_MOD_MAX, mod))


def resistance_size_modifier(player) -> float:
    """Smaller bounded size term for absorbing a hit [0.94, 1.08]."""
    mod = 1.0 + (size_modifier(player) - 1.0) * 0.55
    return max(RESIST_SIZE_MIN, min(RESIST_SIZE_MAX, mod))


def hitting_composite(player) -> float:
    """Attribute-only hitting rating (the ~80-85% term)."""
    return sum(_attr(player, name) * w for name, w in HIT_MEMBERS)


def hitting_rating(player) -> float:
    """Composite x bounded size modifier.  This is the headline number."""
    return hitting_composite(player) * size_modifier(player)


def resistance_rating(player, braced=False) -> float:
    base = sum(_attr(player, name) * w for name, w in RESIST_MEMBERS)
    rating = base * resistance_size_modifier(player)
    return rating * (1.12 if braced else 1.0)


def hit_magnitude(hitter, target, closing=1.0, braced=False) -> float:
    """Relative hit magnitude; 1.0 = average hitter on average target.

    Attributes dominate: magnitude scales with hitting_rating^1.15
    against resistance^0.55, so a 30-point composite gap moves the
    outcome far more than the full size-modifier range can.
    """
    hr = max(20.0, hitting_rating(hitter))
    rr = max(20.0, resistance_rating(target, braced=braced))
    mag = (hr / 70.0) ** 1.15 / (rr / 70.0) ** 0.55
    return max(0.25, min(2.6, mag * max(0.4, min(1.4, closing))))


def hit_win_probability(hitter, target, braced=False) -> float:
    """P(hitter wins puck / separates target), logistic on rating edge."""
    edge = hitting_rating(hitter) - resistance_rating(target, braced=braced)
    return max(0.05, min(0.95, 1.0 / (1.0 + math.exp(-edge / 16.0))))


def big_hit_probability(hitter, target, base=0.16, braced=False) -> float:
    """P(big-hit tier) scaled by magnitude around a league base rate."""
    mag = hit_magnitude(hitter, target, braced=braced)
    return max(0.01, min(0.65, base * mag ** 1.6))


def injury_risk_multiplier(hitter, target, braced=False) -> float:
    mag = hit_magnitude(hitter, target, braced=braced)
    return max(0.35, min(3.2, mag ** 2.0))


# --- Excess-mass costs: paid in skating/stamina/agility/injury load,
# never by erasing the hitting modifier.  Smooth, no cliff: costs start
# gradually past ~225 lb (or a very dense frame) and cap out. -----------
def excess_mass(player) -> float:
    """0..1 excess-mass load."""
    w = weight_lb(player)
    h = height_inches(player)
    bmi = 703.0 * w / max(1.0, h * h)
    load = max(0.0, (w - 225.0) / 110.0) + max(0.0, (bmi - 29.0) / 14.0)
    return max(0.0, min(1.0, load))


def skating_modifier(player) -> float:
    return 1.0 - 0.10 * excess_mass(player)


def stamina_modifier(player) -> float:
    return 1.0 - 0.14 * excess_mass(player)


def agility_modifier(player) -> float:
    return 1.0 - 0.12 * excess_mass(player)


def injury_load_modifier(player) -> float:
    """Own-body injury load from carrying excess mass (>= 1)."""
    return 1.0 + 0.35 * excess_mass(player)


def balance_modifier(player) -> float:
    """Mass helps balance/board play a little, bounded."""
    return max(0.96, min(1.06, 1.0 + (size_modifier(player) - 1.0) * 0.5))


def explain(player) -> dict:
    """Plain-language breakdown for the player card / Assistant GM."""
    comp = hitting_composite(player)
    mod = size_modifier(player)
    return {
        "hitting_composite": round(comp, 1),
        "size_modifier": round(mod, 3),
        "hitting_rating": round(comp * mod, 1),
        "height_in": round(height_inches(player), 1),
        "weight_lb": round(weight_lb(player), 0),
        "excess_mass": round(excess_mass(player), 3),
        "skating_modifier": round(skating_modifier(player), 3),
        "stamina_modifier": round(stamina_modifier(player), 3),
        "label": f"Hitting {comp * mod:.0f} "
                 f"(attributes {comp:.0f} x size {mod:.2f})",
    }
