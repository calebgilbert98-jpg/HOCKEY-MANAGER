# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Realistic generation diversity (PD-08, 2026-12-29).

Database generation dealt every attribute from one centre, so the
classifier could only find low-threshold Two-Way forwards and physical
Enforcers, while personality/ambition were never dealt at all. This
module deals an intended playing identity first -- at modern-NHL
proportions (skill present, enforcers rare) -- shapes attributes
around it zero-sum-ish (signature up, off-signature down, overall
centre preserved), then deals the existing personality blend and
ambition. Identity is dealt once; old saves keep theirs.

Residual pass (2026-12-29): player_generator still overwrote the
dealt identity with classify_player's absolute thresholds (Two-Way
63-75% of forwards, Enforcer 6-8% vs 1% dealt, Grinder ~2%), the
entry board dealt archetype independent of potential grade (an A-
Enforcer/Grinder could rank #1-4, goalies swept the top 3), and
established-pool batches dealt goalies at the 6% draft share
(~3/org classic path). Dealt identity now wins on every path,
entry archetype is grade-correlated, and the consensus ranking
carries a position/archetype prior.
"""
from __future__ import annotations
import random

# Modern NHL proportions, not uniform dice. A 23-man roster carries
# maybe one true enforcer-type; skill archetypes are the top six.
ARCHETYPE_WEIGHTS = {
    "F": {"Sniper": 16, "Playmaker": 16, "Power Forward": 12,
          "Two-Way Forward": 24, "Grinder": 20, "Skilled Finesse": 6,
          "Enforcer": 2, "Depth Forward": 4},
    "D": {"Offensive Defenseman": 17, "Defensive Defenseman": 20,
          "Two-Way Defenseman": 28, "Physical Defenseman": 12,
          "Puck-Moving Defenseman": 23},
    "G": {"Butterfly Goalie": 44, "Hybrid Goalie": 30,
          "Athletic Goalie": 15, "Puck-Handling Goalie": 11},
}

# signature attrs lifted, off-signature damped. Offsets are relative
# so a 62-OVR grinder and an 88-OVR grinder keep their talent gap --
# archetype is shape, not a rating bonus.
_PROFILES = {
    "Sniper": (["shooting", "shooting_accuracy", "wristshot", "one_timer",
                "offensive_awareness", "off_the_puck", "deking"],
               ["checking", "bodycheck", "shot_blocking", "defensive_awareness"]),
    "Playmaker": (["passing", "passing_accuracy", "passing_creativity",
                   "vision", "hockey_iq", "puck_control", "offensive_awareness"],
                  ["checking", "bodycheck", "shooting_power"]),
    "Power Forward": (["strength", "checking", "shooting", "balance",
                       "puck_protection", "bodycheck", "deflections"],
                      ["deking", "passing_creativity", "skating"]),
    "Two-Way Forward": (["defensive_awareness", "checking", "skating",
                         "discipline", "teamwork", "anticipation", "pokecheck"],
                        ["flair", "deking", "shooting_power"]),
    "Grinder": (["determination", "checking", "stamina", "strength",
                 "work_rate", "bodycheck", "loose_puck", "endurance"],
                ["deking", "passing_creativity", "flair", "vision"]),
    "Enforcer": (["strength", "aggressiveness", "checking", "durability",
                  "bodycheck", "balance"],
                 ["deking", "passing", "vision", "shooting_accuracy",
                  "offensive_awareness", "hockey_iq"]),
    "Depth Forward": (["teamwork", "work_rate", "stamina"],
                      ["flair", "deking", "shooting"]),
    "Skilled Finesse": (["deking", "puck_control", "flair", "skating",
                         "vision", "stickhandling"],
                        ["checking", "bodycheck", "strength",
                         "shot_blocking"]),
    "Offensive Defenseman": (["skating", "passing", "offensive_awareness",
                              "shooting", "vision", "puck_control", "deking"],
                             ["shot_blocking", "bodycheck", "strength"]),
    "Defensive Defenseman": (["checking", "strength", "defensive_awareness",
                              "shot_blocking", "discipline", "pokecheck", "balance"],
                             ["deking", "offensive_awareness", "shooting"]),
    "Two-Way Defenseman": (["defensive_awareness", "skating", "passing",
                            "checking", "hockey_iq", "anticipation"],
                           ["flair", "bodycheck"]),
    "Physical Defenseman": (["strength", "checking", "aggressiveness",
                             "shot_blocking", "bodycheck", "durability"],
                            ["deking", "passing_creativity", "vision"]),
    "Puck-Moving Defenseman": (["passing", "vision", "skating", "hockey_iq",
                                "puck_control", "passing_accuracy", "agility"],
                               ["bodycheck", "strength", "shot_blocking"]),
    "Butterfly Goalie": (["goaltending", "positioning", "rebound_control",
                          "focus", "anticipation"],
                         ["puck_handling", "breakaway_skill"]),
    "Hybrid Goalie": (["goaltending", "reflexes", "positioning", "composure",
                       "anticipation"],
                      ["puck_handling"]),
    "Athletic Goalie": (["reflexes", "agility", "breakaway_skill", "glove_hand",
                         "skating"],
                        ["positioning", "rebound_control", "puck_handling"]),
    "Puck-Handling Goalie": (["puck_handling", "passing", "vision", "composure",
                              "goaltending"],
                             ["reflexes", "breakaway_skill"]),
}

_TENDENCIES = {
    "Sniper": (72, 38), "Playmaker": (38, 34), "Power Forward": (58, 74),
    "Two-Way Forward": (48, 52), "Grinder": (42, 78), "Enforcer": (34, 92),
    "Depth Forward": (44, 55), "Skilled Finesse": (52, 30),
}


def _group(player) -> str:
    code = getattr(getattr(player, "primary_position", None), "value", "")
    return "G" if code == "G" else "D" if code in ("LD", "RD", "D") else "F"


def roll_intended_archetype(player) -> str:
    weights = ARCHETYPE_WEIGHTS[_group(player)]
    return random.choices(list(weights), weights=list(weights.values()))[0]


def shape_archetype(player, intended: str) -> None:
    """Shape the attributes around the intended identity. His overall
    stays where it was: an archetype is not a better or a worse player."""
    before = player.overall_rating()
    _shape(player, intended)
    for _ in range(4):
        gap = before - player.overall_rating()
        if not gap:
            break
        for attr in player._ovr_attributes():
            v = getattr(player, attr, None)
            if isinstance(v, (int, float)):
                setattr(player, attr, max(1, min(97, v + gap)))


def _shape(player, intended: str) -> None:
    sig, weak = _PROFILES.get(intended, ([], []))
    # Individual intensity: some snipers are pure, some are balanced --
    # never clones of one template.
    lift = random.uniform(4.0, 8.0)
    damp = random.uniform(7.0, 11.0)
    for attr in sig:
        v = getattr(player, attr, None)
        if isinstance(v, (int, float)):
            setattr(player, attr, max(1, min(97, int(round(
                v + lift + random.gauss(0, 2.5))))))
    for attr in weak:
        v = getattr(player, attr, None)
        if isinstance(v, (int, float)):
            setattr(player, attr, max(1, min(97, int(round(
                v - damp + random.gauss(0, 2.5))))))
    # Classifier spillover guard: physical-but-not-enforcer types keep
    # aggressiveness below enforcer territory; grinders get the motor
    # attributes their fit profile actually reads.
    try:
        if intended == "Grinder":
            for attr in ("determination", "stamina", "checking", "work_rate"):
                v = getattr(player, attr, None)
                if isinstance(v, (int, float)):
                    setattr(player, attr, max(1, min(97, int(v + random.uniform(6, 12)))))
            player.aggressiveness = min(int(getattr(player, "aggressiveness", 60) or 60),
                                        random.randint(62, 78))
        elif intended in ("Power Forward", "Physical Defenseman"):
            player.aggressiveness = min(int(getattr(player, "aggressiveness", 60) or 60),
                                        random.randint(66, 80))
        elif intended != "Enforcer":
            player.aggressiveness = min(int(getattr(player, "aggressiveness", 60) or 60),
                                        random.randint(58, 76))
    except Exception:
        pass
    if intended in _TENDENCIES:
        shoot, hit = _TENDENCIES[intended]
        player.shooting_tendency = max(5, min(98, int(random.gauss(shoot, 9))))
        player.hitting_tendency = max(5, min(98, int(random.gauss(hit, 9))))


# PD-09 top-end skew: the blend mix was already diverse (professional
# ~52% overall AND ~51% of the top 100), but the public personality
# LABEL collapsed -- deal_generation_blend capped every non-drama
# blend (82% of players) at controversy <=39 and the trait estimator
# landed most of them in 20-39, so "Even-keeled" was 56-68% of the
# top 100, Model+Even 76-85%, and "Volatile" (>=80) never occurred.
# The label is what the fantasy board shows, so a fresh deal now
# re-spreads base_controversy across the full label range, centred
# per blend (professionals still mostly Model/Even, showmen and
# volatiles carry the Emotional/Fiery/Volatile tail) with wide
# individual variance -- realistic proportions, never uniform, and
# blend ordering preserved. Only a FRESH deal is spread; a locked
# base_controversy (old save / already dealt) is never touched.
# blend -> (centre, sd, lo, hi)
_CONTROVERSY_SPREAD = {
    "professional": (23, 14, 2, 52),
    "quiet": (15, 12, 1, 44),
    "saint_hothead": (30, 16, 4, 64),
    "tough_sell": (28, 16, 3, 68),
    "showman": (55, 18, 24, 92),
    "volatile": (68, 18, 34, 98),
}


def deal_personality(player, tilt=None):
    """Deal the personality blend once, with the PD-09 label spread.

    Single entry point for every generation path (database, draft
    prospects, player_generator, established/fantasy pool seeding)
    so no path keeps the collapsed Even-keeled distribution.
    Idempotent: locked identity passes through untouched.
    """
    was_locked = isinstance(getattr(player, "base_controversy", None), int)
    try:
        import reputation_system as _rs
        _rs.deal_generation_blend(player, tilt=tilt)
    except Exception:
        return getattr(player, "base_controversy", None)
    if was_locked:
        return player.base_controversy
    spread = _CONTROVERSY_SPREAD.get(
        str(getattr(player, "personality_blend", "") or ""))
    if spread is None or not isinstance(
            getattr(player, "base_controversy", None), int):
        return getattr(player, "base_controversy", None)
    centre, sd, lo, hi = spread
    value = max(lo, min(hi, int(round(random.gauss(centre, sd)))))
    # Wildcard twists stay legible in the public label too.
    twist = str(getattr(player, "personality_twist", "") or "")
    if twist == "public_edge":
        value = max(value, 40)
    elif twist == "soft_center":
        value = min(value, 64)
    player.base_controversy = value
    player.controversy = value
    return value


def deal_generation_identity(player, intended: str = "") -> str:
    """Deal archetype shape + personality blend + ambition, once.

    Returns the classified archetype (truth from final attributes).
    Safe on old saves: a locked base_controversy / valid ambition is
    never re-dealt.
    """
    intended = intended or roll_intended_archetype(player)
    # Personality blend leans off the intended archetype name.
    try:
        player.archetype = intended
    except Exception:
        pass
    deal_personality(player)
    shape_archetype(player, intended)
    # Happiness/morale/chemistry spread: morale is hash-seeded in
    # __post_init__; happiness was flat 70 and chemistry a narrow
    # 10-20 roll. Deal plausible day-one variance correlated with
    # personality (volatile rooms run hotter/colder), bounded.
    try:
        cont = float(getattr(player, "controversy", 20) or 20)
        player.happiness = max(35, min(95, int(random.gauss(
            72 - max(0.0, cont - 40) * 0.25, 10))))
        player.team_chemistry = max(5, min(30, int(random.gauss(17, 4))))
        player.line_chemistry = max(5, min(30, int(random.gauss(16, 5))))
    except Exception:
        pass
    # Stored archetype is the dealt identity (as draft generation
    # does); classify_player's absolute thresholds systematically
    # misread fringe grinders/skill as Two-Way/Enforcer, so it is a
    # diagnostic, not the identity source. get_archetype() respects
    # the stored value.
    player.intended_archetype = intended
    player.archetype = intended
    try:
        from player_decision import ensure_decision_fields
        ensure_decision_fields(player, random)
    except Exception:
        pass
    return getattr(player, "archetype", intended)
