# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Possession model: one decision for what happens to the puck after a shot.

Thesis: single-game shot totals must vary like real hockey (team std ~6,
not ~13). The old model retained attacking O-zone possession after ~90% of
saves -- every stop chained into another chance, so a few marathon sieges
decided the shot count. Real hockey breaks possessions constantly: goalies
cover pucks, defenders clear rebounds, pucks go loose.

This module is the single decision both engines share ("one decision, two
fidelities"):
  - GameSim (simulation.py) calls after_shot() on every save/miss/block and
    applies all four outcomes -- its possession chains are where the
    variance lived.
  - AdvancedGameSim (quick_sim.py) resolves each shot independently with no
    rebound chains; that independence IS the low-variance fidelity, so it
    needs no call. Its measured single-game SOG std (~7.5) already sits
    near the real ~6.

Outcomes:
  FREEZE  -- goalie covers: faceoff (existing path).
  OUT_OF_PLAY -- puck over glass / out of play (pass7 laneB spec a,
             qa_struct6_laneB REPORT patch spec 1): whistle,
             defending-team end-zone faceoff. Miss/block rows only;
             spatial census 5.88 over-glass + 0.97 out-of-play/game
             was the bulk FO-gap stoppage class.
  DEFENSE -- defending team gains clean possession (clears/breakouts next).
  LOOSE   -- puck loose: both teams battle (existing _resolve_loose_puck_battle).
  RETAIN  -- attacking team keeps O-zone possession (the old default).

Base tables are calibrated so possessions break up like real hockey while
second chances stay alive -- roughly one in three saves still extends the
attack. The per-tick OZ shot rate (simulation.py shot_chance) is tuned
against these tables so the league mean stays ~29 SOG/team/game and scoring
stays in the 2.70-3.60 band: more, shorter possessions, same total volume.

Personality channels (additive, never overridden):
  freeze_mult   -- goalie_personality save_effects: calm technicians cover
                   more pucks; battlers play everything.
  rebound_shift -- goalie_personality.rebound_shift: scramblers kick pucks
                   back into play (freeze -> retain), technicians swallow
                   them (retain -> freeze).
"""

import random

FREEZE = "freeze"
OUT_OF_PLAY = "out_of_play"
DEFENSE = "defense"
LOOSE = "loose"
RETAIN = "retain"

OUTCOMES = (FREEZE, OUT_OF_PLAY, DEFENSE, LOOSE, RETAIN)

# Shipped-default pin (pass7 verdict sets this; GameSim.
# OVER_GLASS_ENABLED must match -- struct7 guard pins consistency).
# False = legacy rows exactly (paired-baseline arm / revert).
OVER_GLASS_ENABLED = True  # pass7 deftag ship (disclosed deviation)

# Base outcome mix per shot result. Rows sum to 1.0.
# save: the old code froze ~9% and retained ~91% -- every stop chained into
#   another chance, which is what blew single-game variance to std ~13.
#   Real hockey: the goalie covers or the defense clears most stops, but
#   net-front second chances are still common -- ~40% of saves extend the
#   attack (expected chain ~1.7 shots, not ~10). Faceoffs run ~25-30/game
#   here vs ~60 in the real NHL, so there is realism headroom on the
#   whistle without distorting game flow.
# miss:  rim-arounds are usually retrieved or go loose; rarely a whistle.
# block: blocks spray pucks loose; the shooter almost never keeps it clean.
_BASE = {
    "save":  {FREEZE: 0.28, OUT_OF_PLAY: 0.00, DEFENSE: 0.20,
              LOOSE: 0.12, RETAIN: 0.40},
    "miss":  {FREEZE: 0.04, OUT_OF_PLAY: 0.00, DEFENSE: 0.24,
              LOOSE: 0.37, RETAIN: 0.35},
    "block": {FREEZE: 0.00, OUT_OF_PLAY: 0.00, DEFENSE: 0.28,
              LOOSE: 0.47, RETAIN: 0.25},
}
# Pass7 spec rows: miss OUT_OF_PLAY .24 taken from loose/retain
# (.12 each), block .15 from loose/retain; rows sum to 1.0.
# Prototype was miss.25/block.15 conditional post-handler; these
# rows approximate it and neighbours are re-measured on landing.
_BASE_OVER_GLASS = {
    "save":  dict(_BASE["save"]),
    "miss":  {FREEZE: 0.04, OUT_OF_PLAY: 0.24, DEFENSE: 0.24,
              LOOSE: 0.25, RETAIN: 0.23},
    "block": {FREEZE: 0.00, OUT_OF_PLAY: 0.15, DEFENSE: 0.28,
              LOOSE: 0.37, RETAIN: 0.20},
}


def _apply_retain_shift(p, retain_shift):
    """Extra-man retrieval (pass8 laneB, qa_struct8_laneB/PREREG).

    The base tables are manpower-blind: a 5v4 attack retrieves
    rim-arounds/block spray at the same rate as 5v5, though the
    PK box cannot chase. Positive retain_shift moves that much
    probability mass from DEFENSE+LOOSE (proportional) to
    RETAIN; negative (shorthanded attack) moves RETAIN mass to
    DEFENSE+LOOSE proportional. FREEZE/OUT_OF_PLAY (whistles)
    untouched. 0.0 = legacy tables exactly, no RNG change.
    Mass conserved; bounded by available source mass."""
    try:
        s = max(-0.4, min(0.4, float(retain_shift)))
    except (TypeError, ValueError):
        return p
    if not s:
        return p
    if s > 0:
        src = p[DEFENSE] + p[LOOSE]
        move = min(s, src)
        if src > 0 and move > 0:
            p[DEFENSE] -= move * p[DEFENSE] / src
            p[LOOSE] -= move * p[LOOSE] / src
            p[RETAIN] += move
    else:
        move = min(-s, p[RETAIN])
        dst = p[DEFENSE] + p[LOOSE]
        if move > 0:
            p[RETAIN] -= move
            if dst > 0:
                p[DEFENSE] += move * p[DEFENSE] / dst
                p[LOOSE] += move * p[LOOSE] / dst
            else:
                p[LOOSE] += move
    return p


def after_shot(result, quality=0.4, freeze_mult=1.0, rebound_shift=0.0,
               rng=None, over_glass=None, retain_shift=0.0):
    """Decide the puck's fate after a resolved shot.

    result: "save" | "miss" | "block".
    quality: 0..1 shot danger -- dangerous looks get covered more often.
    freeze_mult: goalie-personality multiplier on the freeze channel.
    rebound_shift: goalie-personality delta; positive moves probability
        from freeze to retain (scrambler kicking out rebounds), negative
        the reverse (technician swallowing pucks).
    retain_shift: manpower retrieval delta (see _apply_retain_shift);
        positive on the power play, negative shorthanded, 0 legacy.
    Returns one of FREEZE / OUT_OF_PLAY / DEFENSE / LOOSE / RETAIN.
    """
    r = rng.random if rng else random.random
    _og = OVER_GLASS_ENABLED if over_glass is None else over_glass
    _tables = _BASE_OVER_GLASS if _og else _BASE
    table = _tables.get(result, _tables["save"])
    p = dict(table)

    try:
        q = max(0.0, min(1.0, float(quality)))
    except (TypeError, ValueError):
        q = 0.4
    # Dangerous looks get covered: freeze scales ~0.7x-1.3x across quality.
    p[FREEZE] *= 0.7 + 0.6 * q
    try:
        p[FREEZE] *= max(0.2, min(3.0, float(freeze_mult)))
    except (TypeError, ValueError):
        pass
    # Temperament: scramblers feed second chances, technicians end them.
    try:
        s = max(-0.25, min(0.25, float(rebound_shift)))
    except (TypeError, ValueError):
        s = 0.0
    if s:
        move = min(s, p[FREEZE]) if s > 0 else -min(-s, p[RETAIN])
        p[FREEZE] -= move
        p[RETAIN] += move
    p = _apply_retain_shift(p, retain_shift)

    total = sum(p.values())
    if total <= 0:
        return RETAIN
    roll = r() * total
    for outcome in OUTCOMES:
        roll -= p[outcome]
        if roll <= 0:
            return outcome
    return RETAIN


def retain_probability(result="save", quality=0.4, freeze_mult=1.0,
                       rebound_shift=0.0, over_glass=None,
                       retain_shift=0.0):
    """Expected P(RETAIN) -- for tuning/diagnostics without sampling."""
    _og = OVER_GLASS_ENABLED if over_glass is None else over_glass
    _tables = _BASE_OVER_GLASS if _og else _BASE
    table = dict(_tables.get(result, _tables["save"]))
    try:
        q = max(0.0, min(1.0, float(quality)))
    except (TypeError, ValueError):
        q = 0.4
    table[FREEZE] *= (0.7 + 0.6 * q)
    try:
        table[FREEZE] *= max(0.2, min(3.0, float(freeze_mult)))
    except (TypeError, ValueError):
        pass
    try:
        s = max(-0.25, min(0.25, float(rebound_shift)))
    except (TypeError, ValueError):
        s = 0.0
    if s:
        move = min(s, table[FREEZE]) if s > 0 else -min(-s, table[RETAIN])
        table[FREEZE] -= move
        table[RETAIN] += move
    table = _apply_retain_shift(table, retain_shift)
    total = sum(table.values())
    return table[RETAIN] / total if total > 0 else 0.0
