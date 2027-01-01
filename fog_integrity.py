# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Fog integrity: one perceived truth for human and AI (prompt pack 3).

An AI decision may only be *logged* with fields a human GM could see
on the player's card through the deciding club's own scouts:
identity, age, position, displayed potential grade, contract money/
term (public), public counting stats, and the perceiver's scout
belief overall (exact for own players -- the human's own card is
exact too). Sealed fields (true overall/attributes, true potential
grade, hidden personality internals) never enter the decision log.

stamp_decision() attaches that visible snapshot to an AIDecision and
strips any sealed-truth keys out of offer_details, so decision
history is auditable against the card: if a logged field could not
have been read off the card, it does not belong in the log.
"""

from __future__ import annotations

# Keys that must never appear in a logged AI decision: each names a
# sealed-truth read no human card shows for another club's player.
SEALED_KEYS = frozenset({
    "true_overall", "true_ovr", "overall_rating", "sealed_overall",
    "true_potential_grade", "true_potential", "hidden_potential",
    "true_attributes", "sealed_attributes", "potential_cap",
    "peak_rating", "true_ceiling",
})

# The complete whitelist of card fields a decision log may carry.
VISIBLE_CARD_FIELDS = (
    "player_id", "player_name", "age", "position", "team_name",
    "potential_grade", "belief_overall", "salary", "contract_years",
    "games_played", "points",
)


def visible_card(player, perceiver_team=None) -> dict:
    """Card-visible snapshot of `player` through the perceiver's eye.

    belief_overall is the perceiver's scout belief (exact for own
    players, fog-off exact -- the same read the human UI shows via
    scouting_profiles.displayed_overall). Never raises.
    """
    if player is None:
        return {}
    card = {}
    try:
        card["player_id"] = str(getattr(player, "id", "") or "")
        card["player_name"] = str(
            getattr(player, "full_name", "") or "")
        card["age"] = int(getattr(player, "age", 0) or 0)
        pos = getattr(player, "primary_position", "")
        card["position"] = str(
            getattr(pos, "value", pos) or "")
        card["team_name"] = str(getattr(player, "team_name", "") or "")
        # Displayed grade only -- never true_potential_grade.
        card["potential_grade"] = str(
            getattr(player, "potential_grade", "") or "")
        try:
            from scouting_profiles import belief_overall
            card["belief_overall"] = round(
                float(belief_overall(player, team=perceiver_team)), 2)
        except Exception:
            card["belief_overall"] = None
        contract = getattr(player, "contract", None)
        card["salary"] = int(getattr(contract, "salary", 0) or 0)
        card["contract_years"] = int(
            getattr(contract, "years_remaining", 0) or 0)
        card["games_played"] = int(
            getattr(player, "games_played", 0) or 0)
        card["points"] = int(getattr(player, "points", 0) or 0)
    except Exception:
        pass
    return {k: card[k] for k in VISIBLE_CARD_FIELDS if k in card}


def _sealed_paths(value, path=""):
    """(container, key, path) of every sealed key, however deep it sits."""
    if isinstance(value, dict):
        for key in list(value):
            here = f"{path}.{key}" if path else str(key)
            if str(key).lower() in SEALED_KEYS:
                yield value, key, here
            else:
                yield from _sealed_paths(value[key], here)
    elif isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            yield from _sealed_paths(item, f"{path}[{i}]")


def stamp_decision(decision, perceiver_team=None):
    """Attach the visible-card snapshot to an AI decision and strip
    sealed keys from its logged offer details. Returns the decision.
    Never raises: logging must not break the sim."""
    try:
        details = getattr(decision, "offer_details", None)
        for holder, key, _path in list(_sealed_paths(details)):
            del holder[key]
        decision.visible_fields = visible_card(
            getattr(decision, "target_player", None), perceiver_team)
    except Exception:
        pass
    return decision


def audit_decision_log(decisions) -> list:
    """Violations in a decision log: sealed keys in offer_details or
    non-whitelisted keys in visible_fields. [] = fog-clean log."""
    violations = []
    for d in decisions or []:
        details = getattr(d, "offer_details", None) or {}
        for _holder, _key, path in _sealed_paths(details):
            violations.append(
                f"{getattr(d, 'decision_type', '?')}: "
                f"sealed key {path!r} in offer_details")
        visible = getattr(d, "visible_fields", None) or {}
        if isinstance(visible, dict):
            for key in visible:
                if key not in VISIBLE_CARD_FIELDS:
                    violations.append(
                        f"{getattr(d, 'decision_type', '?')}: "
                        f"non-card field {key!r} in visible_fields")
    return violations
