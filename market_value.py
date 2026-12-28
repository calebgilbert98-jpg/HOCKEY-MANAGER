# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Belief-priced player value curves (tkinter-free engine module).

Audit2 ranked #4: this module (and game_manager.calculate_player_value,
whose live UI consumers now route here -- game_manager itself is owned
by another lane) priced players off the SEALED true overall and a
bare-letter grade table, so an A+ prospect priced exactly like a C-
(A+ fell through to the 1.0 default) and sealed-truth flips moved
money.  Both curves now read only perceiver belief:

* overall = scouting_profiles.belief_overall_fail_closed(player, team)
  (own roster exact by design; everyone else the perceiving club's
  scout belief; failure degrades to the card-visible prior, never to
  ``player.overall_rating()``);
* potential grade = perceived_potential_grade(player, team) (private
  belief, else public consensus; ``true_potential_grade`` never read),
  priced through grade_ladder so all twelve rungs are monotonic.

Curve shapes/anchors unchanged from the pre-audit curves (no tuning).
With no perceiver (team=None) the eye is generic market belief, not truth.
"""
import logging

_logger = logging.getLogger(__name__)

_MARKET_POTENTIAL_ANCHORS = {"A": 1.5, "B": 1.3, "C": 1.1,
                             "D": 1.0, "F": 0.9}
_TRADE_POTENTIAL_ANCHORS = {"A": 1.5, "B": 1.3, "C": 1.1,
                            "D": 0.9, "F": 0.7}


def _belief_overall(player, team=None):
    try:
        from scouting_profiles import belief_overall_fail_closed
        return float(belief_overall_fail_closed(player, team=team))
    except Exception:
        _logger.exception("belief overall failed for %s; neutral prior",
                          getattr(player, "full_name", "?"))
        return 70.0


def _belief_grade(player, team=None, perceiver_key=None):
    try:
        from scouting_profiles import perceived_potential_grade
        return perceived_potential_grade(
            player, team=team, perceiver_key=perceiver_key)
    except Exception:
        _logger.exception("perceived grade failed for %s; unknown",
                          getattr(player, "full_name", "?"))
        return ""


def _potential_modifier(player, team, perceiver_key, anchors):
    from grade_ladder import grade_value
    return float(grade_value(
        _belief_grade(player, team, perceiver_key), anchors, 1.0))


def _pos_name(player):
    pos = getattr(player, "primary_position", None)
    return getattr(pos, "value", str(pos))


def estimate_market_value(player, team=None, perceiver_key=None):
    """Standard market-value curve, belief-priced (audit2 #4)."""
    ovr = _belief_overall(player, team)
    base_value = max(750000, (ovr - 60) * 250000)
    age = getattr(player, "age", 27)
    age_modifier = 1.0
    if 23 <= age <= 29:
        age_modifier = 1.2
    elif age >= 30:
        age_modifier = max(0.5, 1.0 - ((age - 30) * 0.05))
    pos_name = _pos_name(player)
    position_modifier = 1.15 if pos_name == "C" else (
        1.1 if pos_name in ("LD", "RD") else 1.0)
    potential_modifier = 1.0
    if age <= 25:
        potential_modifier = _potential_modifier(
            player, team, perceiver_key, _MARKET_POTENTIAL_ANCHORS)
    try:
        performance_bonus = (player.stats.goals * 50000
                             + player.stats.assists * 30000)
    except Exception:
        performance_bonus = 0
    return max(750000, int(base_value * age_modifier
                           * position_modifier * potential_modifier)
               + performance_bonus)


def calculate_player_value(player, team=None, perceiver_key=None,
                           live_cap=None):
    """Trade value, belief-priced (audit2 #4).

    Same curve shape as old game_manager.calculate_player_value but
    every talent input is the perceiving club's belief.  ``live_cap``
    drives the cap-relative contract factor; without it that factor
    is neutral (stated, not silently assumed)."""
    ovr = _belief_overall(player, team)
    base_value = ovr * 100000
    potential_multiplier = _potential_modifier(
        player, team, perceiver_key, _TRADE_POTENTIAL_ANCHORS)
    age = getattr(player, "age", 27)
    age_factor = max(0.5, 1.2 - (age - 22) * 0.03)
    contract = getattr(player, "contract", None)
    years = getattr(contract, "years_remaining", 0) or 0
    contract_factor = 1.0
    if years > 0:
        if live_cap:
            pct = (getattr(contract, "salary", 0) or 0) / live_cap
            if pct < 0.05:
                contract_factor = 1.3
            elif pct < 0.1:
                contract_factor = 1.2
            elif pct > 0.15:
                contract_factor = 0.8
        if ovr >= 85 and years >= 3:
            contract_factor *= 1.2
        elif ovr < 75 and years >= 3:
            contract_factor *= 0.8
    else:
        contract_factor = 0.7
    pos_name = _pos_name(player)
    position_factor = 1.3 if pos_name == "G" else (
        1.15 if pos_name == "C" else 1.0)
    production_factor = 1.0
    try:
        if player.stats.goals > 20 or player.stats.points > 50:
            production_factor = 1.25
    except Exception:
        pass
    return int(base_value * potential_multiplier * age_factor
               * contract_factor * position_factor * production_factor)
