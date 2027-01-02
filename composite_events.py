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
from line_chemistry import (pk_denial_factor, pp_look_shares,
                            pp_zone_sustenance, unit_efficiency)
from scenario_composites import (apply_scenario, combine_stacked_amplifiers,
                                 point_shot_talent_gate,
                                 game_rating, schemed_factor_for_shooter)

LATE_CLOCK = 300.0
#: Player feud intensity (0-100) that spills into the play.
FEUD_ON_ICE = 25.0


class EventContext:
    """Circumstance for engines that do not carry it themselves."""

    def __init__(self, home_team, away_team, rivalries=None,
                 is_playoff=False):
        self.home_team, self.away_team = home_team, away_team
        self.home_score = self.away_score = 0
        self.period, self.clock = 1, 1200.0
        self.is_playoff = is_playoff
        self.rivalries = rivalries if rivalries is not None else []
        self.player_fatigue, self.goaltender_fatigue = {}, {}
        #: player id -> how well he plays the slot he dressed in (1.0 =
        #: his own position).
        self.slot_factor = {}

    def composite_familiarity(self, player) -> float:
        return self.slot_factor.get(player.id, 1.0)


def composite(player, key, ctx, team, invert=False) -> float:
    """One player's composite as a factor (1.0 = average)."""
    return composite_amplifier(
        player, key, invert=invert, raw=game_rating(player, key, ctx),
        circumstance=circumstance_shift(player, key, sim=ctx, team=team))


def battle(name, offense, defense, ctx, off_team, def_team,
           roles=None) -> float:
    """One scenario battle as a factor for the ``offense`` side."""
    counts = ctx.__dict__.setdefault("battle_counts", {})
    counts[name] = counts.get(name, 0) + 1
    return apply_scenario(1.0, offense, defense, name, sim=ctx,
                          off_team=off_team, def_team=def_team, roles=roles)


def feud_between(ctx, one, other) -> bool:
    """These two have real history: enough that it changes a shift."""
    if one is None or other is None:
        return False
    pairs = getattr(ctx, "_composite_feuds", None)
    if pairs is None:
        pairs = {frozenset((str(r["a"][1]), str(r["b"][1])))
                 for r in getattr(ctx, "rivalries", None) or ()
                 if r.get("kind") == "player_player"
                 and float(r.get("intensity", 0)) >= FEUD_ON_ICE}
        ctx._composite_feuds = pairs
    return bool(pairs) and frozenset((str(one.id), str(other.id))) in pairs


def margin(factor, noise) -> float:
    """``factor`` on a coin-flip chance, in points of a roll whose two
    sides each add a uniform +/-noise."""
    return (factor - 1.0) * (noise + 0.5)


def is_late(ctx) -> bool:
    return ctx.period >= 4 or (ctx.period == 3 and ctx.clock < LATE_CLOCK)


def _trailing(ctx, team) -> bool:
    diff = ctx.home_score - ctx.away_score
    return diff < 0 if team is ctx.home_team else diff > 0


def shot_scenario(kind, *, strength="ev", empty_net=False,
                  three_on_three=False, late_trailing=False, strike=False,
                  set_play=False, from_point=False):
    """Which battle decides this shot. Exactly one per shot, never
    stacked, most specific first.

    kind: breakaway | rebound | netfront | odd_man | rush | one_timer |
        point | shot
    strength: ev | pp | pp2 (two-man advantage) | sh
    strike: the puck was won off a forced turnover moments ago
    set_play: straight off a won draw in the attacking zone
    from_point: a one-timer teed up between the defencemen"""
    if empty_net:
        return "empty_net_gamble"
    if kind == "breakaway":
        return "breakaway"
    if kind == "rebound":
        return "rebound_chance"
    if kind == "netfront":
        return "netfront_scramble"
    if three_on_three:
        return "ot_3v3_dash"
    if strength == "sh":
        return "shorthanded_break"
    if kind == "odd_man":
        return "odd_man_rush"
    if strike:
        return "turnover_strike"
    if set_play:
        return "set_play_shot"
    if strength == "pp2":
        return "five_on_three"
    if kind == "one_timer" and from_point:
        return "d_to_d_onetimer"
    if kind == "point":
        return "point_shot_traffic"
    if strength == "pp":
        return "pp_seam_play"
    if kind == "one_timer":
        return "cross_ice_feed"
    if kind == "rush":
        return "rush_chance"
    return "late_push" if late_trailing else "settled_look"


def _traffic(shooter, attackers):
    """The forward who takes the goalie's eyes away on this shot."""
    men = [p for p in attackers or () if p is not shooter
           and "DEFENSE" not in getattr(p.primary_position, "name", "")]
    return max(men, key=lambda p: sum(
        getattr(p, a, 70) for a in ("strength", "balance", "screen_shots")),
        default=None)


def shot_factor(ctx, shooter, goalie, defenders, off_team, def_team,
                kind="shot", strength="ev", empty_net=False,
                three_on_three=False, attackers=None, location="",
                passer=None, strike=False, set_play=False):
    """(factor on the goal chance, scenario name).

    ``defenders`` are the skaters contesting the shot, nearest first.
    The passer supplies the playmaking when there was one, and the
    biggest body in front supplies the screen, so a goal belongs to the
    five men on the ice and not only to the shooter.
    Apply it AFTER an engine's own goal-chance cap: applied before, the
    cap swallows it."""
    if passer is shooter:
        passer = None
    is_d = [p is not None and "DEFENSE" in getattr(
        p.primary_position, "name", "") for p in (shooter, passer)]
    name = shot_scenario(
        kind, strength=strength, empty_net=empty_net,
        three_on_three=three_on_three, strike=strike, set_play=set_play,
        late_trailing=is_late(ctx) and _trailing(ctx, off_team),
        from_point=all(is_d))
    # On the rush the gap defender and the first man back both count.
    near = list(defenders[:2 if kind in ("rush", "odd_man") else 1])
    guard = near if empty_net or goalie is None else [goalie] + near
    roles = {}
    if passer is not None:
        roles["chance_creation"] = [passer]
    if kind in ("netfront", "rebound", "point"):
        screen = _traffic(shooter, attackers)
        if screen is not None:
            roles["physicality"] = [screen]
    factor = battle(name, [shooter], guard, ctx, off_team, def_team, roles)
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
    return battle("pk_clear" if shorthanded else "breakout_pressure",
                  [clearer], [forechecker], ctx, def_team, off_team)


def cycle_factor(ctx, attackers, defenders, off_team, def_team) -> float:
    return battle("cycle_grind", attackers, defenders, ctx, off_team,
                  def_team)


def puck_battle_factor(ctx, mine, theirs, my_team, their_team) -> float:
    return battle("board_battle", [mine], [theirs], ctx, my_team,
                  their_team)


#: League averages of the unit ratings on the units coaches really send
#: out (quick and full sim, 32 clubs), so an average unit is 1.0.
UNIT_PAR = {"ev": 1.015, "pp": 1.065, "sh": 1.060}
SUSTENANCE_PAR, DENIAL_PAR = 1.27, 0.98


def unit_factor(ctx, attackers, defenders, off_team, def_team,
                strength="ev") -> float:
    """How well the men on the ice fit together: a playmaker with a
    finisher, a power play with a point man and a net front, killers who
    block, clear and win draws. Worked out once per unit per game."""
    memo = ctx.__dict__.setdefault("_composite_units", {})
    pp = strength in ("pp", "pp2")
    key = (frozenset(p.id for p in attackers), strength,
           frozenset(p.id for p in defenders or ()))
    if key not in memo:
        side = "pp" if pp else strength
        value = unit_efficiency(
            attackers, {"sh": "pk"}.get(side, side), sim=ctx,
            team=off_team) / UNIT_PAR[side]
        if side == "ev" and defenders:
            # Against the men facing them, so a weaker league's lines are
            # not marked down for playing in a weaker league.
            value *= UNIT_PAR["ev"] / unit_efficiency(
                defenders, "ev", sim=ctx, team=def_team)
        if not pp:          # the power play counts its own (power_play)
            from pair_chemistry import unit_mult
            value *= unit_mult(attackers)
            if side == "ev" and defenders:
                value /= unit_mult(defenders)
        if pp:
            # Holding the zone, and what the box takes away.
            value *= (pp_zone_sustenance(attackers, sim=ctx, team=off_team)
                      / SUSTENANCE_PAR) ** 0.5
            value *= pk_denial_factor(defenders, sim=ctx,
                                      team=def_team) / DENIAL_PAR
        memo[key] = value
    return memo[key]


def look_share(ctx, unit, player, team) -> float:
    """Power play: whose stick the puck finds (averages 1.0 on a unit)."""
    memo = ctx.__dict__.setdefault("_composite_looks", {})
    key = frozenset(p.id for p in unit)
    if key not in memo:
        memo[key] = pp_look_shares(unit, sim=ctx, team=team)
    return memo[key].get(player.id, 1.0)


def volume_factor(ctx, attackers, defenders, off_team, def_team,
                  strength="ev") -> float:
    """Chances created, not finished: playmaking against the men
    defending it (so a weaker league still scores like a league), and
    how well the unit fits together. Late and trailing it is a push
    against a team protecting its lead."""
    if not attackers:
        return 1.0
    factor = sum(composite(p, "chance_creation", ctx, off_team)
                 for p in attackers) / len(attackers)
    if defenders:
        factor *= sum(composite(p, "defensive_play", ctx, def_team,
                                invert=True)
                      for p in defenders) / len(defenders)
    factor *= unit_factor(ctx, attackers, defenders, off_team, def_team,
                          strength)
    if is_late(ctx) and _trailing(ctx, off_team) and defenders:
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


def hit_factor(ctx, hitter, victim, team, victim_team) -> float:
    """Landing a check. Between two men with history it is payback."""
    import game_intensity
    night = game_intensity.hits(ctx, team)
    if victim is None:
        return night * composite(hitter, "physicality", ctx, team)
    name = ("settle_the_score" if feud_between(ctx, hitter, victim)
            else "open_ice_hit")
    return night * battle(name, [hitter], [victim], ctx, team, victim_team)


def fight_factor(ctx, fighter, other, team, other_team) -> float:
    """Gloves off: toughness against toughness, on tonight's legs."""
    return battle("drop_the_gloves", [fighter], [other], ctx, team,
                  other_team)


def block_factor(ctx, blocker, shooter, def_team, off_team) -> float:
    return battle("shot_block", [blocker], [shooter], ctx, def_team,
                  off_team)


def rebound_control_factor(ctx, goalie, crasher, def_team, off_team) -> float:
    """The goalie killing the play before the man at the net gets it."""
    if goalie is None or crasher is None:
        return 1.0
    return battle("rebound_control", [goalie], [crasher], ctx, def_team,
                  off_team)


def shootout_factor(ctx, shooter, goalie, off_team, def_team) -> float:
    return battle("shootout_duel", [shooter], [goalie], ctx, off_team,
                  def_team)


def penalty_factor(ctx, offender, victim, team, victim_team) -> float:
    """How likely this man is to be the one called."""
    factor = composite(offender, "discipline", ctx, team, invert=True)
    if victim is not None:
        factor = battle("draw_penalty", [victim], [offender], ctx,
                        victim_team, team)
    import game_intensity
    return factor * game_intensity.penalties(ctx, offender)


def goalie_puck_factor(ctx, goalie, forechecker, def_team, off_team) -> float:
    return battle("goalie_puckplay", [goalie], [forechecker], ctx, def_team,
                  off_team)
