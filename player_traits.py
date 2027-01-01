# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Player traits system for Puck Dynasty.

Traits represent exceptional abilities that make players perform better at
specific skills. A "Big Hitter" throws harder, more frequent checks. A
"Speedster" creates more breakaways. Traits are earned from attributes
(usually 86+ on the native 1-100 scale for the headline attribute and
70-78 for supporting ones; mental traits such as Clutch sit in the 70s) and provide concrete simulation bonuses.

Traits are stored as a list of trait IDs on player.traits.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


@dataclass
class Trait:
    """A single player trait definition."""
    id: str
    name: str
    description: str
    category: str  # 'offense', 'defense', 'physical', 'skating', 'mental', 'goalie'
    # Attribute requirements: [(attr_name, min_value), ...] — all must be met
    requirements: List[Tuple[str, int]]
    # Sim effects: {effect_key: bonus_value}. Documented per-effect in GameSim.
    sim_effects: Dict[str, float] = field(default_factory=dict)
    # Positions this trait applies to (None = all skaters)
    positions: List[str] = None


# ---------------------------------------------------------------------------
# Skater traits
# ---------------------------------------------------------------------------

SKATER_TRAITS = [
    Trait(
        id="big_hitter",
        name="Big Hitter",
        description="Devastating body checks that separate opponents from the puck.",
        category="physical",
        requirements=[("checking", 86), ("strength", 74), ("aggressiveness", 70)],
        sim_effects={
            "hit_frequency_mult": 1.10,   # throws ~10% more hits
            "hit_force_mult": 1.12,       # hits ~12% more effective
            "intimidation": 0.05,         # opponents slightly more likely to rush plays
            "big_hit_injury_bonus": 0.03, # +3% injury chance when landing a big hit
        },
    ),
    Trait(
        id="speedster",
        name="Speedster",
        description="Blazing speed that creates breakaways and beats defenders wide.",
        category="skating",
        requirements=[("speed", 86), ("acceleration", 74)],
        sim_effects={
            "breakaway_chance_mult": 1.12,
            "zone_entry_mult": 1.08,
            "backcheck_mult": 1.08,
        },
    ),
    Trait(
        id="sniper",
        name="Sniper",
        description="Elite release and accuracy; shoots more and scores more.",
        category="offense",
        requirements=[("shooting", 86), ("shooting_accuracy", 78)],
        sim_effects={
            "shot_quality_mult": 1.08,
            "shot_frequency_mult": 1.10,
            "one_timer_mult": 1.08,
        },
    ),
    Trait(
        id="playmaker",
        name="Playmaker",
        description="Sees plays before they develop; threads passes through traffic.",
        category="offense",
        requirements=[("passing", 86), ("passing_creativity", 74)],
        sim_effects={
            "pass_success_mult": 1.08,
            "assist_chance_mult": 1.10,
            "giveaway_reduction": 0.10,
        },
    ),
    Trait(
        id="dangler",
        name="Dangler",
        description="Sick hands — beats defenders one-on-one with dekes.",
        category="offense",
        requirements=[("deking", 86), ("agility", 74)],
        sim_effects={
            "deke_success_mult": 1.12,
            "controlled_entry_mult": 1.08,
        },
    ),
    Trait(
        id="grinder",
        name="Grinder",
        description="Relentless on the forecheck; wins puck battles along the boards.",
        category="physical",
        requirements=[("forechecking", 86), ("determination", 74), ("balance", 70)],
        sim_effects={
            "puck_battle_mult": 1.10,
            "forecheck_pressure_mult": 1.12,
            "turnover_forcing_mult": 1.08,
        },
    ),
    Trait(
        id="shot_blocker",
        name="Shot Blocker",
        description="Fearlessly gets in shooting lanes.",
        category="defense",
        requirements=[("shot_blocking", 86)],
        sim_effects={
            "block_chance_mult": 1.15,
        },
    ),
    Trait(
        id="shutdown",
        name="Shutdown Defender",
        description="Erases opponents defensively with positioning and stick work.",
        category="defense",
        requirements=[("defensive_awareness", 86), ("pokecheck", 74)],
        sim_effects={
            "defensive_stops_mult": 1.05,
            "takeaway_mult": 1.12,
        },
    ),
    Trait(
        id="two_way",
        name="Two-Way",
        description="Impacts the game at both ends of the ice.",
        category="defense",
        requirements=[("defensive_awareness", 86), ("offensive_awareness", 74)],
        sim_effects={
            "transition_mult": 1.06,
            "defensive_stops_mult": 1.05,
            "shot_quality_mult": 1.04,
        },
    ),
    Trait(
        id="enforcer",
        name="Enforcer",
        description="Polices the ice; teammates play bigger with him around.",
        category="physical",
        requirements=[("strength", 86), ("aggressiveness", 78)],
        sim_effects={
            "fight_win_mult": 1.15,
            "team_toughness_aura": 0.05,   # teammates get +5% hit effectiveness
            "intimidation": 0.08,
        },
    ),
    Trait(
        id="clutch",
        name="Clutch",
        description="Elevates when the game is on the line.",
        category="mental",
        requirements=[("pressure_player", 73), ("composure", 71)],
        sim_effects={
            "overtime_mult": 1.08,
            "shootout_mult": 1.10,
            "late_game_mult": 1.06,   # last 5 minutes, tied or down 1
        },
    ),
    Trait(
        id="iron_man",
        name="Iron Man",
        description="Rarely injured; recovers quickly when hurt.",
        category="physical",
        requirements=[("durability", 86)],
        sim_effects={
            "injury_chance_mult": 0.75,
            "injury_duration_mult": 0.85,
        },
    ),
    Trait(
        id="one_timer_specialist",
        name="One-Timer Specialist",
        description="Lethal on set-up one-timers, especially on the power play.",
        category="offense",
        requirements=[("one_timer", 86), ("shooting_power", 74)],
        sim_effects={
            "one_timer_mult": 1.12,
            "pp_shot_quality_mult": 1.08,
        },
    ),
]

# ---------------------------------------------------------------------------
# Goalie traits
# ---------------------------------------------------------------------------

GOALIE_TRAITS = [
    Trait(
        id="wall",
        name="Wall",
        description="Nearly impossible to beat cleanly; squares to every shot.",
        category="goalie",
        requirements=[("positioning", 86)],  # about one NHL goalie in six
        sim_effects={
            "save_chance_mult": 1.04,
        },
    ),
    Trait(
        id="puck_handler",
        name="Puck Handler",
        description="Acts as a third defenseman; starts breakouts with crisp passes.",
        category="goalie",
        requirements=[("puck_handling", 74)],  # p85 of generated goalies
        sim_effects={
            "breakout_pass_mult": 1.12,
            "dump_in_negation": 0.10,
        },
    ),
    Trait(
        id="big_game_goalie",
        name="Big-Game Goalie",
        description="Stands tallest when the stakes are highest.",
        category="goalie",
        requirements=[("pressure_player", 86), ("composure", 74)],
        sim_effects={
            "overtime_mult": 1.06,
            "shootout_mult": 1.08,
            "playoff_mult": 1.05,
        },
    ),
    Trait(
        id="battler",
        name="Battler",
        description="Feeds on chaos and bounces back after getting scored on -- but can unravel when shelled.",
        category="goalie",
        requirements=[("determination", 71), ("aggressiveness", 68)],  # the battlers
        sim_effects={
            # Core behavior lives in goalie_personality.py (bounce-back,
            # traffic bonus, tilt risk); this flat kicker is the trait's
            # always-on edge in the old save-prob path.
            "save_chance_mult": 1.015,
        },
    ),
    Trait(
        id="technician",
        name="Technician",
        description="Positional mastery; never beats himself on the soft ones.",
        category="goalie",
        requirements=[("positioning", 81), ("anticipation", 79)],  # the technicians
        sim_effects={
            # Core behavior lives in goalie_personality.py (soft-goal
            # suppression); this flat kicker is the always-on edge.
            "save_chance_mult": 1.015,
        },
    ),
]

ALL_TRAITS = {t.id: t for t in SKATER_TRAITS + GOALIE_TRAITS}


def infer_traits(player) -> List[str]:
    """Infer trait IDs from a player's attributes.

    Returns a list of trait IDs the player qualifies for. A player can have
    multiple traits, but we cap at 3 to keep them special. A trait he already
    has survives a small slip, so it doesn't come and go month by month.
    """
    held = getattr(player, "traits", None) or []
    from game_classes import PlayerPosition

    is_goalie = player.primary_position == PlayerPosition.GOALIE
    pool = GOALIE_TRAITS if is_goalie else SKATER_TRAITS

    qualified = []
    for trait in pool:
        meets_all = True
        for attr_name, min_val in trait.requirements:
            slack = 3 if trait.id in held else 0
            if getattr(player, attr_name, 0) < min_val - slack:
                meets_all = False
                break
        if meets_all:
            qualified.append(trait.id)

    # Cap at 3 traits, preferring the ones with the highest attribute margins
    if len(qualified) > 3:
        def margin(tid):
            trait = ALL_TRAITS[tid]
            return sum(getattr(player, attr, 0) - min_v
                       for attr, min_v in trait.requirements)
        qualified.sort(key=margin, reverse=True)
        qualified = qualified[:3]

    return qualified




def refresh_league(league) -> Dict[str, List[str]]:
    """Traits follow the attributes, for everyone in the game's world: run
    at creation, on loading a save that has none, and every month. Returns
    {player id: [traits he has just earned]}."""
    pools = [getattr(league, name, None) or []
             for name in ("free_agents", "draft_prospects")]
    for team in getattr(league, "teams", None) or []:
        pools += [getattr(team, name, None) or []
                  for name in ("roster", "ahl_roster", "prospects")]
    earned = {}
    for player in {id(p): p for pool in pools for p in pool}.values():
        before = getattr(player, "traits", None) or []
        player.traits = infer_traits(player)
        new = [t for t in player.traits if t not in before]
        if new:
            earned[str(getattr(player, "id", ""))] = new
    return earned


def anyone_has_traits(league) -> bool:
    return any(getattr(p, "traits", None)
               for team in getattr(league, "teams", None) or []
               for p in getattr(team, "roster", None) or [])


def get_player_traits(player) -> List[Trait]:
    """Get full trait definitions for a player's trait IDs."""
    trait_ids = getattr(player, "traits", []) or []
    return [ALL_TRAITS[tid] for tid in trait_ids if tid in ALL_TRAITS]


def has_trait(player, trait_id: str) -> bool:
    """Check if a player has a specific trait."""
    return trait_id in (getattr(player, "traits", []) or [])


def get_sim_bonus(player, effect_key: str,
                  default: Optional[float] = None) -> float:
    """Get the combined multiplier for a sim effect from all player traits.

    Multiplicative effects (ending in _mult) multiply together.
    Additive effects (like intimidation) sum together.
    Without a ``default``, no effect is 1.0 for a multiplier and 0.0 for
    an additive bonus.
    """
    if default is None:
        default = 1.0 if effect_key.endswith("_mult") else 0.0
    traits = get_player_traits(player)
    if not traits:
        return default

    if effect_key.endswith("_mult"):
        result = 1.0
        for trait in traits:
            if effect_key in trait.sim_effects:
                result *= trait.sim_effects[effect_key]
        return result
    else:
        # Additive
        result = 0.0
        for trait in traits:
            result += trait.sim_effects.get(effect_key, 0.0)
        return result if result != 0.0 else default


def finish_mult(shooter, goalie, shot_type="", power_play=False,
                overtime=False, late=False, playoff=False) -> float:
    """What both men's traits do to one shot's chance of going in. Used by
    the quick engines; GameSim applies the same effects as the play builds."""
    b = get_sim_bonus
    m = b(shooter, "shot_quality_mult")
    if shot_type in ("one-timer", "slap shot"):
        m *= b(shooter, "one_timer_mult")
    if power_play:
        m *= b(shooter, "pp_shot_quality_mult")
    if overtime:
        m *= b(shooter, "overtime_mult")
    elif late:
        m *= b(shooter, "late_game_mult")
    if goalie is not None:
        m /= b(goalie, "save_chance_mult")
        if overtime:
            m /= b(goalie, "overtime_mult")
        if playoff:
            m /= b(goalie, "playoff_mult")
    return m


# ---------------------------------------------------------------------------
# Shootout attempt resolution -- ONE decision, two fidelities.
# Both engines (GameSim and AdvancedGameSim) resolve every shootout attempt
# through this function so shootout conversion is a single shared number.
# League-average conversion is about 32% (NHL-like); elite shooters convert
# more, elite goalies stop more. Never 0% or 100%.
# ---------------------------------------------------------------------------

SHOOTOUT_BASE = 0.32      # when finishing and goalie-save are equal
SHOOTOUT_GAP = 0.006     # per composite point between them


def shootout_goal_chance(shooter, goalie) -> float:
    """Chance this shooter beats this goalie, before the caller's limits."""
    from attribute_composites import raw_composite
    _bonus = get_sim_bonus
    # The same finishing and goalie-save composites as every other shot.
    gap = (raw_composite(shooter, "finishing")
           - raw_composite(goalie, "goalie_save"))
    p_goal = SHOOTOUT_BASE + gap * SHOOTOUT_GAP
    # Traits: clutch shooters elevate, danglers deke better; wall goalies
    # and big-game goalies stop more.
    p_goal *= _bonus(shooter, "shootout_mult")
    p_goal *= _bonus(shooter, "deke_success_mult")
    p_goal /= _bonus(goalie, "save_chance_mult")
    p_goal /= _bonus(goalie, "shootout_mult")
    return p_goal


def resolve_shootout_attempt(shooter, goalie, edge: float = 0.0) -> bool:
    """True if the shooter scores. Pure probability -- no logging.

    edge: small probability nudge in [-1, 1] applied to the outcome
    (positive favors the shooter). Default 0.0 = today's behavior exactly:
    no extra RNG is drawn and the comparison is untouched.
    """
    import random as _rng
    p_goal = shootout_goal_chance(shooter, goalie)
    _base = _rng.random() < max(0.12, min(0.60, p_goal))
    if edge:
        # Probabilistic nudge: with probability |edge| the edge decides the
        # attempt outright; otherwise the normal resolution stands.
        if _rng.random() < abs(edge):
            return edge > 0
    return _base
