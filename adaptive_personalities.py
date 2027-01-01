#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Adaptive GM/coach personalities (feature 6).

GMs react to their season: losing streaks + job pressure push a panic
GM to overpay for help now; a hoarder accumulates picks and refuses to
spend them; a patient rebuilder sells.  Coaches adapt tactics
mid-series against scouted opponent tendencies (PP setup, breakout,
forecheck, line matching) with bounded adjustments -- adaptation is an
edge, not a cheat code.  Tendency scouting improves with games watched.
"""
from __future__ import annotations

GM_ARCHETYPES = {
    "panic": {"panic_sensitivity": 1.6, "pick_hoarding": 0.2, "risk": 0.8},
    "hoarder": {"panic_sensitivity": 0.3, "pick_hoarding": 1.0, "risk": 0.25},
    "win_now": {"panic_sensitivity": 0.9, "pick_hoarding": 0.1, "risk": 0.75},
    "patient_rebuilder": {"panic_sensitivity": 0.15, "pick_hoarding": 0.85, "risk": 0.35},
    "balanced": {"panic_sensitivity": 0.6, "pick_hoarding": 0.45, "risk": 0.5},
    "riverboat": {"panic_sensitivity": 0.8, "pick_hoarding": 0.15, "risk": 1.0},
}

def gm_pressure(archetype, win_pct, expected_win_pct=0.55, losing_streak=0,
                years_without_playoffs=0, owner_patience=0.5):
    """0..1 job/standings pressure."""
    p = GM_ARCHETYPES.get(archetype, GM_ARCHETYPES["balanced"])
    shortfall = max(0.0, expected_win_pct - win_pct)
    raw = (shortfall * 2.2 + min(0.35, losing_streak * 0.05)
           + min(0.3, years_without_playoffs * 0.08)) \
        * p["panic_sensitivity"] * (1.3 - owner_patience)
    return round(max(0.0, min(1.0, raw)), 3)

def gm_trade_posture(archetype, win_pct, contention=0.5, losing_streak=0,
                     years_without_playoffs=0, owner_patience=0.5,
                     picks_owned=7):
    """How this GM behaves at the deadline right now, with reasons."""
    p = GM_ARCHETYPES.get(archetype, GM_ARCHETYPES["balanced"])
    pressure = gm_pressure(archetype, win_pct, losing_streak=losing_streak,
                           years_without_playoffs=years_without_playoffs,
                           owner_patience=owner_patience)
    overpay = 1.0 + pressure * 0.35 * (0.5 + p["risk"])      # panic premium
    pick_value_mult = 0.7 + p["pick_hoarding"] * 0.9 \
        + max(0, picks_owned - 7) * -0.03                    # surplus picks cheaper
    if contention >= 0.65 or pressure >= 0.55:
        stance = "buyer"
    elif contention <= 0.35 and pressure < 0.4:
        stance = "seller"
    else:
        stance = "hold"
    reasons = []
    if pressure >= 0.55:
        reasons.append(f"pressure {pressure:.2f}: will overpay x{overpay:.2f} for help now")
    if p["pick_hoarding"] >= 0.8:
        reasons.append("hoards picks: draft capital priced at a premium")
    if stance == "seller":
        reasons.append("out of contention: veterans available for futures")
    return {"stance": stance, "pressure": pressure,
            "overpay_multiplier": round(overpay, 3),
            "pick_value_multiplier": round(max(0.5, pick_value_mult), 3),
            "risk": p["risk"], "reasons": reasons}

# --- Coach adaptation -------------------------------------------------------
TENDENCIES = ("pp_umbrella", "pp_overload", "stretch_breakout", "rim_breakout",
              "heavy_forecheck", "trap", "hard_match", "goalie_pull_early")
COUNTERS = {
    "pp_umbrella": {"pk_aggression": +0.10, "pk_box_compact": +0.08},
    "pp_overload": {"pk_pressure_strong_side": +0.10},
    "stretch_breakout": {"forecheck_depth": -0.10, "d_gap": +0.08},
    "rim_breakout": {"forecheck_pin": +0.10},
    "heavy_forecheck": {"breakout_support": +0.10, "d_to_d_rate": +0.08},
    "trap": {"controlled_entries": +0.10, "dump_and_chase": -0.06},
    "hard_match": {"line_shuffling": +0.10, "double_shift_stars": +0.06},
    "goalie_pull_early": {"empty_net_pressure": +0.08},
}

def scout_tendencies(observed, games_watched, scout_skill=70.0):
    """Believed tendencies: observation shrunk toward 0.5 by sample/skill."""
    games_watched = max(0.0, float(games_watched or 0))
    confidence = min(0.95, (games_watched / (games_watched + 4.0))
                     * (0.6 + scout_skill / 250.0))
    believed = {}
    for t in TENDENCIES:
        obs = float((observed or {}).get(t, 0.5))
        believed[t] = round(0.5 + (obs - 0.5) * confidence, 3)
    return {"believed": believed, "confidence": round(confidence, 3)}

def coach_adaptation(believed, coach_adaptability=70.0, series_game=1):
    """Bounded tactic adjustments vs scouted tendencies.

    Adjustment strength grows through a series (more film, more
    desperation) and with coach adaptability; every knob capped +-0.15.
    """
    strength = min(1.0, 0.35 + 0.16 * max(0, series_game - 1)) \
        * (0.5 + coach_adaptability / 200.0)
    adj = {}
    for tendency, counters in COUNTERS.items():
        belief = float((believed or {}).get(tendency, 0.5))
        lean = max(0.0, belief - 0.55) / 0.45        # only act on real leans
        for knob, delta in counters.items():
            adj[knob] = adj.get(knob, 0.0) + delta * lean * strength
    adj = {k: round(max(-0.15, min(0.15, v)), 4)
           for k, v in adj.items() if abs(v) > 0.002}
    return {"adjustments": adj, "strength": round(strength, 3),
            "edge_estimate": round(min(0.06, sum(abs(v) for v in adj.values()) * 0.12), 4)}
