"""Shared draft engine: NHL14 fantasy-draft tool logic in Python.

Reference: ~/workspace/fantasy-draft-server lib/cpu.js (Caleb: swap
Puck's fantasy draft for that system 1-for-1, reuse for rookie
drafts, ported to Python native -- not HTML). This module is the
shared scoring/selection core; fantasy_draft.FantasyDraftManager
(org redistribution, snake, quotas, cap/floor) and
draft_night.ai_select_prospect (entry draft, scout boards/fog)
both consume it with their own pool/order/rules config.
"""
import math
import random

# Potential realisation by age (tool table).
REALISATION = {18: 0.75, 19: 0.72, 20: 0.68, 21: 0.64, 22: 0.60,
               23: 0.55, 24: 0.48, 25: 0.40, 26: 0.32, 27: 0.24,
               28: 0.17, 29: 0.11, 30: 0.07}


def realisation(age):
    return REALISATION.get(int(age), 0.75 if age < 18 else 0.04)


def market_value(ovr, potential, age, pos_group="F", youth_w=0.5,
                 potential_weight=0.35):
    """Tool market value in overall points.

    potential_weight: tool uses 0.58 on a true potential field;
    Puck's grade-cap proxy is coarser, fantasy passes 0.35.
    """
    real = realisation(age)
    peak = ovr + max(0.0, potential - ovr) * real
    market = (ovr + potential_weight * (peak - ovr)
              + max(0.0, potential - 88) * real * 0.5)
    if age <= 23:
        market += (24 - age) * 0.18 * (0.5 + youth_w)
    if age > 32:
        market -= min(3.5, (age - 32) * 0.4 + 0.9)
    elif age > 29:
        market -= (age - 29) * 0.3
    if pos_group == "G":
        market -= 2.2
    elif pos_group == "D":
        market += 0.3
    return market


def quota_need(counts, quotas, picks_made, target, group):
    """Tool quota-pace need term (incl. over-quota penalties)."""
    progress = picks_made / max(1, target)
    pace_def = quotas[group] * (picks_made + 1) / max(1, target) - counts[group]
    need = 0.0
    if pace_def > 0:
        need = min(pace_def, 2) * (1.2 + 4.5 * progress ** 1.5)
        if group == "G":
            need *= 1.35
            if counts["G"] == 0 and picks_made >= 4:
                need += 1.0
    over = counts[group] - quotas[group]
    if over >= 0 and picks_made >= quotas[group]:
        need -= (14 + 6 * over) if group == "G" else (2.5 + 2.5 * over)
    return need


def weighted_top_choice(scored, progress=0.0, rng=None, top_n=5,
                        within=3.0, temp_scale=1.0):
    """Weighted-random among top ``top_n`` within ``within`` points
    of best (tool: exp((score-best)/T), T grows with progress).
    ``scored``: iterable of (score, player). Returns player or None."""
    import heapq
    top = heapq.nlargest(top_n, ((s, i, p) for i, (s, p)
                                 in enumerate(scored)))
    if not top:
        return None
    best = top[0][0]
    cands = [(s, p) for s, _i, p in top if s >= best - within]
    temp = (0.85 + 0.75 * progress) * max(0.05, float(temp_scale))
    weights = [math.exp((s - best) / temp) for s, _p in cands]
    choose = (rng if rng is not None else random).choices
    return choose([p for _s, p in cands], weights=weights, k=1)[0]
