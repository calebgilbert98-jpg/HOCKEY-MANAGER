# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Where composites meet the ice: one set of decisions, every engine.

HARD RULE (Chris and Caleb, 2026-12-31): composites are the core of the
game engine. Full sim (simulation.GameSim), quick sim (bulk_event_model)
and Watch (spatial_hockey_engine) must all resolve these events through
this module. Never remove it, bypass it, or add an engine without it.
tests/test_composites_drive_every_engine.py fails if one is disconnected.
The "View composites" option only shows or hides ratings on screen.

Attributes -> composites (attribute_composites) -> scenario battles
(scenario_composites) -> the factor returned here. Every factor is
bounded by its own rails and is 1.0 for an even battle, so talent and
circumstance move results without moving the league's scoring level.

``ctx`` is what circumstance reads: home_team, home_score, away_score,
period, clock (seconds left), rivalries, and energy per player id
(player_fatigue / goaltender_fatigue, 100 = fresh). GameSim is its own
ctx; the other engines keep an EventContext up to date.
"""

from attribute_composites import (circumstance_shift, composite_amplifier)
from scenario_composites import (apply_scenario, combine_stacked_amplifiers,
                                 point_shot_talent_gate,
                                 schemed_factor_for_shooter)

LATE_CLOCK = 300.0


class EventContext:
    """Circumstance for engines that do not carry it themselves."""

    def __init__(self, home_team, away_team, rivalries=None):
        self.home_team, self.away_team = home_team, away_team
        self.home_score = self.away_score = 0
        self.period, self.clock = 1, 1200.0
        self.rivalries = rivalries if rivalries is not None else []
        self.player_fatigue, self.goaltender_fatigue = {}, {}


def composite(player, key, ctx, team, invert=False) -> float:
    """One player's composite as a factor (1.0 = average)."""
    return composite_amplifier(
        player, key, invert=invert,
        circumstance=circumstance_shift(player, key, sim=ctx, team=team))


def battle(name, offense, defense, ctx, off_team, def_team) -> float:
    """One scenario battle as a factor for the ``offense`` side."""
    return apply_scenario(1.0, offense, defense, name, sim=ctx,
                          off_team=off_team, def_team=def_team)


def margin(factor, noise) -> float:
    """``factor`` on a coin-flip chance, in points of a roll whose two
    sides each add a uniform +/-noise."""
    return (factor - 1.0) * (noise + 0.5)


def is_late(ctx) -> bool:
    return ctx.period >= 4 or (ctx.period == 3 and ctx.clock < LATE_CLOCK)


def _trailing(ctx, team) -> bool:
    diff = ctx.home_score - ctx.away_score
    return diff < 0 if team is ctx.home_team else diff > 0


def shot_scenario(kind, *, pp=False, empty_net=False, three_on_three=False,
                  late_trailing=False):
    """Which battle decides this shot. One per shot, never stacked.

    kind: breakaway | odd_man | rush | netfront | one_timer | point | shot
    Returns None for an ordinary look, which is finishing vs the save."""
    if empty_net:
        return "empty_net_gamble"
    if kind == "breakaway":
        return "breakaway"
    if three_on_three:
        return "ot_3v3_dash"
    if kind == "netfront":
        return "netfront_scramble"
    if kind == "point":
        return "point_shot_traffic"
    if pp:
        return "pp_seam_play"
    if kind == "one_timer":
        return "d_to_d_onetimer"
    if kind == "odd_man":
        return "odd_man_rush"
    if kind == "rush":
        return "rush_chance"
    return "late_push" if late_trailing else None


def shot_factor(ctx, shooter, goalie, defenders, off_team, def_team,
                kind="shot", pp=False, empty_net=False,
                three_on_three=False, attackers=None, location=""):
    """(factor on the goal chance, scenario name or None).

    ``defenders`` are the skaters contesting the shot, nearest first.
    Apply it AFTER an engine's own goal-chance cap: applied before, the
    cap swallows it."""
    name = shot_scenario(
        kind, pp=pp, empty_net=empty_net, three_on_three=three_on_three,
        late_trailing=is_late(ctx) and _trailing(ctx, off_team))
    near = list(defenders[:1])
    if name is None:
        factor = composite(shooter, "finishing", ctx, off_team)
        if goalie is not None:
            factor *= composite(goalie, "goalie_save", ctx, def_team,
                                invert=True)
    else:
        guard = near if empty_net or goalie is None else [goalie] + near
        factor = battle(name, [shooter], guard, ctx, off_team, def_team)
        if name == "d_to_d_onetimer":
            factor *= point_shot_talent_gate(shooter)
    if attackers and not empty_net:
        # The whole defence shades a superstar; linemates get the relief.
        factor = combine_stacked_amplifiers(
            factor, schemed_factor_for_shooter(
                shooter, attackers, defenders, location, sim=ctx,
                off_team=off_team, def_team=def_team))
    return factor, name


def entry_factor(ctx, carrier, defender, off_team, def_team) -> float:
    return battle("zone_entry", [carrier], [defender], ctx, off_team,
                  def_team)


def clear_factor(ctx, clearer, forechecker, def_team, off_team,
                 shorthanded) -> float:
    """Getting the puck out. Shorthanded it is the penalty-kill clear."""
    if forechecker is None:
        return 1.0
    return battle("pk_clear" if shorthanded else "board_battle", [clearer],
                  [forechecker], ctx, def_team, off_team)


def cycle_factor(ctx, attackers, defenders, off_team, def_team) -> float:
    return battle("cycle_grind", attackers, defenders, ctx, off_team,
                  def_team)


def puck_battle_factor(ctx, mine, theirs, my_team, their_team) -> float:
    return battle("board_battle", [mine], [theirs], ctx, my_team,
                  their_team)


def volume_factor(ctx, attackers, defenders, off_team, def_team) -> float:
    """Chances created, not finished: playmaking against the shell. Late
    and trailing it is a push against a team protecting its lead."""
    factor = 1.0
    if attackers:
        factor = sum(composite(p, "chance_creation", ctx, off_team)
                     for p in attackers) / len(attackers)
    if is_late(ctx) and _trailing(ctx, off_team) and attackers and defenders:
        factor /= battle("protect_lead", defenders, attackers, ctx,
                         def_team, off_team)
    return factor


def faceoff_factor(ctx, mine, theirs, my_team, their_team,
                   set_play=False) -> float:
    """``set_play``: an offensive-zone draw, where the winner shoots."""
    if set_play:
        return battle("pp_faceoff_setplay", [mine], [theirs], ctx, my_team,
                      their_team)
    return (composite(mine, "faceoff", ctx, my_team)
            / composite(theirs, "faceoff", ctx, their_team))


def hit_factor(ctx, hitter, team) -> float:
    return composite(hitter, "physicality", ctx, team)


def penalty_factor(ctx, offender, victim, team, victim_team) -> float:
    """How likely this man is to be the one called."""
    factor = composite(offender, "discipline", ctx, team, invert=True)
    if victim is not None:
        factor = battle("draw_penalty", [victim], [offender], ctx,
                        victim_team, team)
    return factor


def goalie_puck_factor(ctx, goalie, forechecker, def_team, off_team) -> float:
    return battle("goalie_puckplay", [goalie], [forechecker], ctx, def_team,
                  off_team)
