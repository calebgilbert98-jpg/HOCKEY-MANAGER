#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Attribute composites (TRACK 2): logical per-event attribute combinations.

Modeled on the net-front battle combination in mesh_system.py (forward vs
defense+goalie, grade-A/B/C grader): one documented composite per game event,
each a weighted sum of member attributes with weights summing to 1.0 and a
rationale comment. The "finishing" composite is the exception: it aggregates
harmonically via mesh_system.finishing_rating (the ONE shared finishing
decision, per Muck 2026-10-01) -- raw_composite delegates there.

FORM/HEAT/STREAK STATEMENT (for the B1 talent-hierarchy composition check):
    NO composite input reads player form (mesh_form), heater state
    (_player_heat), streaks, confidence runs, or any per-player time-varying
    performance state. The only time-varying inputs are game CIRCUMSTANCE:
    fatigue/energy, morale (1-100 season mood), score state + clock, home ice,
    and rivalry heat. Heater-reward lives in deployment_policy scores and the
    leverage system -- NOT in this module. There is deliberately no
    double-reward of hot players here.

DESIGN CONTRACT (per Muck's directives):
  * STRICTLY ADDITIVE, never a retune: every composite ships as a small
    bounded amplifier (chemistry precedent: capped amplifier). The formula
    is prob *= composite_amplifier(...), with the clamp INSIDE this module.
    Rails are per-composite; scoring-adjacent events (finishing, goalie_save,
    chance_creation) carry tighter rails than the rest.
  * ONE DECISION, TWO FIDELITIES: this module is the single shared copy.
    GameSim (simulation.py), Watch (spatial_hockey_engine.py) and the quick
    sim (bulk_event_model.py, through game_value) all read it. There is no
    second copy of any composite.
  * NO NET-BATTLE OR SCORING WEIGHTS TOUCHED: mesh_system composites,
    grade weights, and scoring constants are not imported-and-retuned;
    amplifiers multiply on top of the existing decisions only.
  * "Realistic possibilities under the right circumstances": a 65-overall
    with maxed circumstance rises measurably but stays well below an 85's
    average case -- talent gradient holds. No 0%/100% mappings anywhere;
    the amplifier is a logistic (tanh) mapping with hard clamped rails.
    Every formula documents its input range and output range.
"""

import math

# ---------------------------------------------------------------------------
# Composite definitions.
#
# members: [(attribute_name, weight)] -- weights sum to 1.0 (asserted at
#          import). All attribute names are verified real Player fields in
#          game_classes.py; do not add invented ones.
# rationale: why THIS combination for THIS event.
# rails: (lo, hi) hard clamp on the amplifier output.
# ---------------------------------------------------------------------------

_COMPOSITES = {
    "chance_creation": {
        # Playmaking / chance creation: vision finds the lane, passing
        # delivers it, creativity + offensive awareness time it, hockey IQ
        # reads the developing play, flair unlocks the unexpected seam,
        # skating separation buys the time to make the play.
        "members": [
            ("vision", 0.30),
            ("passing", 0.20),
            ("passing_creativity", 0.15),
            ("offensive_awareness", 0.15),
            ("hockey_iq", 0.10),
            ("flair", 0.05),
            ("skating", 0.05),
        ],
        "rails": (0.97, 1.03),  # scoring-adjacent (chance volume): tight
    },
    "finishing": {
        # Finishing (2026-10-01 rebuild, per Muck): the diverse scoring
        # toolkit -- NOT just a shot. The release itself (_shot_tool: the
        # per-attempt wristshot/slapshot/one_timer/backhand, defaulting to
        # the shooter's best tool for the stable rating) leads, because
        # the release is what beats goalies; shooting_accuracy places it
        # (corners, not crests); composure keeps the hands under pressure
        # and pressure_player steadies the clutch release; hockey_iq reads
        # the goalie and picks the spot while anticipation reacts to the
        # developing chance; offensive_positioning puts him in the right
        # spot and off_the_puck finds the seam / loses coverage;
        # deflections is the tipping hand-eye; balance shoots in stride
        # through contact and strength wins the net-front spot to shoot
        # from; determination wins the second effort around the crease and
        # aggressiveness attacks the net instead of the perimeter.
        # Aggregated HARMONICALLY by mesh_system.finishing_rating (the
        # synergy gate) -- raw_composite delegates there, so this table
        # documents the members while the rating itself is the ONE shared
        # finishing decision (see mesh_system.FINISHING_MEMBERS; a QA
        # cross-check asserts the two tables stay in sync).
        "members": [
            ("_shot_tool", 0.22),
            ("shooting_accuracy", 0.16),
            ("composure", 0.10),
            ("hockey_iq", 0.08),
            ("offensive_positioning", 0.08),
            ("off_the_puck", 0.08),
            ("anticipation", 0.06),
            ("pressure_player", 0.05),
            ("deflections", 0.05),
            ("balance", 0.04),
            ("strength", 0.04),
            ("determination", 0.02),
            ("aggressiveness", 0.02),
        ],
        "rails": (0.94, 1.06),  # scoring-sensitive; widened 2026-10-01
                                # (Muck: finishing must matter more)
        "aggregation": "harmonic",  # resolved by mesh_system.finishing_rating
    },
    "defensive_play": {
        # Takeaways / blocks: defensive awareness reads the play,
        # defensive positioning closes lanes and gaps, shot_blocking is
        # the willingness+technique to eat it, pokecheck takes the puck,
        # anticipation times the stick, strength pins the carrier after.
        "members": [
            ("defensive_awareness", 0.25),
            ("defensive_positioning", 0.25),
            ("shot_blocking", 0.15),
            ("pokecheck", 0.15),
            ("anticipation", 0.10),
            ("strength", 0.10),
        ],
        "rails": (0.94, 1.06),
    },
    "physicality": {
        # Hits: checking is the technique, bodycheck the heavy tool,
        # strength and balance drive through contact, aggressiveness
        # commits to the hit, determination finishes it. NOTE:
        # hitting_tendency is the FREQUENCY GATE (who throws hits), not a
        # skill input -- it decides selection, not success.
        "members": [
            ("checking", 0.25),
            ("bodycheck", 0.20),
            ("strength", 0.20),
            ("balance", 0.15),
            ("aggressiveness", 0.10),
            ("determination", 0.10),
        ],
        "rails": (0.94, 1.06),
    },
    "faceoff": {
        # Faceoffs: faceoffs is the core draw skill, strength wins the
        # tie-up, composure steadies the big draws, faceoff_wins is the
        # technique-counterpoint attribute, awareness reads the opponent's
        # set (offensive zone = attack the draw, defensive zone = tie up).
        "members": [
            ("faceoffs", 0.45),
            ("strength", 0.20),
            ("composure", 0.15),
            ("faceoff_wins", 0.10),
            ("defensive_awareness", 0.05),
            ("offensive_awareness", 0.05),
        ],
        "rails": (0.94, 1.06),
    },
    "puck_retrieval": {
        # Board battles / loose pucks: strength and balance win the
        # scrum, loose_puck is the first-to-the-puck nose, work_rate keeps
        # the feet moving, determination wins the second effort,
        # forechecking is the hunt instinct.
        "members": [
            ("strength", 0.25),
            ("balance", 0.20),
            ("loose_puck", 0.20),
            ("work_rate", 0.15),
            ("determination", 0.10),
            ("forechecking", 0.10),
        ],
        "rails": (0.94, 1.06),
    },
    "goalie_save": {
        # Save composite (broad save toolkit; the mesh_system
        # goalie_skill_composite is the separate shared conversion
        # decision and is NOT retuned here): positioning covers the net,
        # reflexes win the desperation saves, rebound_control kills second
        # chances, composure steadies traffic, glove_hand and stick_side
        # are the per-side tools, breakaway_skill the 1v1 toolkit.
        # puck_handling is a distribution skill (excluded); goaltending is
        # the generic bucket mesh_system owns (excluded).
        "members": [
            ("positioning", 0.30),
            ("reflexes", 0.25),
            ("rebound_control", 0.15),
            ("composure", 0.10),
            ("glove_hand", 0.10),
            ("stick_side", 0.05),
            ("breakaway_skill", 0.05),
        ],
        "rails": (0.97, 1.03),  # scoring-sensitive: tight
    },
    "skating": {
        # Mobility: speed is the top gear, acceleration the first three
        # strides, agility the edges in traffic, balance keeps him upright
        # at pace, stamina lets him skate it shift after shift.
        "members": [
            ("speed", 0.30),
            ("acceleration", 0.25),
            ("agility", 0.20),
            ("balance", 0.15),
            ("stamina", 0.10),
        ],
        "rails": (0.95, 1.05),  # some scoring adjacency: mid-tight
    },
    "discipline": {
        # Penalty avoidance: discipline is the core foul-avoidance trait,
        # composure keeps the head when provoked, decision_making picks
        # the clean play over the lazy hook. Applied INVERTED: a high
        # discipline composite REDUCES penalty probability.
        "members": [
            ("discipline", 0.60),
            ("composure", 0.25),
            ("decision_making", 0.15),
        ],
        "rails": (0.96, 1.04),  # PP volume adjacency: tight, inverted
    },
}

# Weight-integrity gate: every composite's weights must sum to 1.0.
for _k, _d in _COMPOSITES.items():
    _s = sum(_w for _, _w in _d["members"])
    assert abs(_s - 1.0) < 1e-9, f"composite {_k} weights sum to {_s}"

# Amplifier mapping constants.
#   edge = raw_composite (1-100) - BASELINE
#   amp  = 1 + R * tanh(edge / SPREAD), hard-clamped to the composite's rails
# Input range:  edge in [-69, +30]  (raw 1..100 minus baseline 70)
# Output range: [1 - R, 1 + R]      (tanh is bounded; clamp is the hard rail)
# SPREAD = 20 keeps the mapping near-linear over the realistic edge band
# (edges of +/-20 sit at tanh(+/-1) ~ +/-0.76, so typical NHL talent gaps
# differentiate without saturating; extremes compress to the rails).
BASELINE = 70.0   # league-average composite rating anchor (attrs are 50-90 at creation)
_SPREAD = 20.0

#: League average of each composite among the men who dress (12 F, 6 D
#: and the starter for all 32 clubs, three generated leagues). Battles
#: measure players against par, so two average sides are exactly even.
#: Re-measure after changing a recipe.
PAR = {
    "chance_creation": 77.7, "finishing": 73.4, "defensive_play": 74.1,
    "physicality": 72.1, "faceoff": 75.0, "puck_retrieval": 76.0,
    "skating": 72.2, "discipline": 66.6, "goalie_save": 78.8,
}
_SHIFT_DAMPING = 0.887661  # softens stacked circumstance adjustments

# Circumstance shift bounds: the total circumstance shift applied to the raw
# rating before the tanh mapping is clamped to [-3.0, +3.0] composite points.
_CIRC_MIN, _CIRC_MAX = -3.0, 3.0

# Composite -> circumstance event kind.
_EVENT_KIND = {
    "chance_creation": "offense",
    "finishing": "offense",
    "skating": "offense",
    "defensive_play": "defense",
    "goalie_save": "goalie",
    "physicality": "physical",
    "discipline": "discipline",
    "faceoff": "neutral",
    "puck_retrieval": "neutral",
}


def _attr(player, name):
    """Read one attribute defensively; 1-100 floats.

    offensive/defensive_positioning fall back to the legacy single
    `positioning` for old saves (None = unset), mirroring mesh_system's
    offensive_positioning()/defensive_positioning() helpers.
    """
    try:
        v = getattr(player, name, None)
        if v is None:
            if name in ("offensive_positioning", "defensive_positioning"):
                v = getattr(player, "positioning", 70.0)
            else:
                v = 70.0
        return max(1.0, min(100.0, float(v)))
    except Exception:
        return 70.0


#: Attributes that support a composite without defining it, as
#: (attribute, weight, league mean). They count by how far a player sits
#: from the mean, so they separate players without moving the league.
#: Every on-ice attribute belongs in a recipe above or in this table;
#: tests/test_composites_drive_every_engine.py checks that.
_SUPPORT = {
    "chance_creation": (("creativity", 0.06, 70), ("stickhandling", 0.05, 75),
                        ("deking", 0.04, 66), ("passing_accuracy", 0.05, 76),
                        ("puck_control", 0.04, 77), ("teamwork", 0.03, 70)),
    "finishing": (("shooting_power", 0.05, 73), ("screen_shots", 0.04, 71),
                  ("deking", 0.03, 66)),
    "defensive_play": (("breakout_passes", 0.04, 69),
                       ("first_pass", 0.04, 70), ("focus", 0.04, 70),
                       ("teamwork", 0.03, 70)),
    "faceoff": (("focus", 0.05, 70),),
    "puck_retrieval": (("puck_protection", 0.08, 76),
                       ("work_ethic", 0.06, 70), ("puck_handling", 0.04, 70)),
    "discipline": (("focus", 0.06, 70), ("coachability", 0.04, 69)),
}


def _support(player, key) -> float:
    """What the supporting attributes add to or take off a composite."""
    return sum((float(getattr(player, attr, mean)) - mean) * weight
               for attr, weight, mean in _SUPPORT.get(key, ()))


def raw_composite(player, key):
    """Weighted-sum rating for one composite, 1-100. No circumstance.

    The "finishing" composite aggregates harmonically and delegates to
    mesh_system.finishing_rating -- the ONE shared finishing decision --
    so the composite rating and the conversion path can never disagree
    (2026-10-01, per Muck). All other composites are arithmetic.
    """
    if key not in _COMPOSITES:
        raise KeyError(f"unknown composite: {key}")
    if _COMPOSITES[key].get("aggregation") == "harmonic":
        from mesh_system import finishing_rating as _fr
        return max(1.0, min(100.0, _fr(player) + _support(player, key)))
    raw = sum(_attr(player, attr) * w
              for attr, w in _COMPOSITES[key]["members"])
    raw = max(1.0, min(100.0, raw + _support(player, key)))
    # Body physics (2026-12-23): physicality IS the shared hitting
    # rating (attributes x bounded size modifier); excess mass taxes
    # the skating composite. Attributes stay primary in both.
    try:
        import hitting_model as _hm
        if key == "physicality":
            return min(100.0, _hm.hitting_rating(player))
        if key == "skating":
            return raw * _hm.skating_modifier(player)
    except Exception:
        pass
    return raw


def get_composite_ratings(player):
    """Return {composite_name: 0-100 rating} for a player.

    Stable, simple API: pure attribute ratings (no circumstance, no
    form/heat/streak state, no sim needed). Used by the player-card UI
    layer and by the B1 talent-hierarchy composition check. Keys are the
    _COMPOSITES names; values are rounded to 1 decimal.
    """
    return {key: round(max(0.0, min(100.0, raw_composite(player, key))), 1)
            for key in _COMPOSITES}


# What a player brings to a game played without him on the ice shift by
# shift: the quick sim's expected goals. Weights per composite, then the
# line (slope, intercept) that puts the result on the overall scale, measured
# over three generated leagues (correlation with overall .95 to .98).
_GAME_VALUE = {
    "forward": ({"finishing": .30, "chance_creation": .30,
                 "defensive_play": .15, "puck_retrieval": .10,
                 "skating": .10, "physicality": .05}, 1.01, 0.56),
    "defense": ({"defensive_play": .40, "chance_creation": .20,
                 "skating": .15, "puck_retrieval": .10,
                 "physicality": .10, "finishing": .05}, 0.925, 5.23),
    "goalie": ({"goalie_save": 1.0}, 1.09, -7.57),
}


def game_value(player) -> float:
    """A player's worth to one game, from his composites; overall scale."""
    pos = getattr(getattr(player, "primary_position", None), "name", "")
    weights, slope, base = _GAME_VALUE[
        "goalie" if pos == "GOALIE" else
        "defense" if "DEFENSE" in pos else "forward"]
    return base + slope * sum(raw_composite(player, key) * weight
                              for key, weight in weights.items())


# ---------------------------------------------------------------------------
# Composite floor helper (Muck 2026-10-02)
# ---------------------------------------------------------------------------
# Real attribute names backing each composite for floor-bumping. Finishing
# uses the explicit 16-attribute bump list (the _shot_tool pseudo-member
# resolves to the shooter's best release at rating time, so for bumping we
# raise all four shot tools' weakest instead).
FINISHING_BUMP_ATTRS = [
    "shooting_accuracy", "composure", "hockey_iq",
    "offensive_positioning", "off_the_puck", "anticipation",
    "pressure_player", "deflections", "balance", "strength",
    "determination", "aggressiveness",
    "wristshot", "slapshot", "one_timer", "backhand",
]


def composite_bump_attrs(key) -> list:
    """Real attribute names to bump when raising a composite. Never raises."""
    try:
        if key == "finishing":
            return list(FINISHING_BUMP_ATTRS)
        members = _COMPOSITES.get(key, {}).get("members", [])
        attrs = [a for a, _w in members if not a.startswith("_")]
        return attrs or ["hockey_iq"]
    except Exception:
        return ["hockey_iq"]


def bump_composite_to_floor(player, key, floor, max_iter=25, step=4) -> bool:
    """Raise player's composite rating to `floor` by bumping its weakest
    member attributes (+step each, capped at 96).

    Never touches composite formulas (protected levers) -- only attribute
    inputs. Never raises; returns True if the floor was reached.
    """
    try:
        attrs = composite_bump_attrs(key)
        if not attrs:
            return True
        for _ in range(max_iter):
            try:
                cur = float(raw_composite(player, key))
            except Exception:
                return False
            if cur >= floor:
                return True
            lowest, lowest_val = None, 999.0
            for attr in attrs:
                try:
                    v = float(getattr(player, attr, 50))
                except Exception:
                    continue
                if v < min(lowest_val, 96.0):
                    lowest_val, lowest = v, attr
            if lowest is None:
                return False
            try:
                setattr(player, lowest,
                        min(96, getattr(player, lowest, 50) + step))
            except Exception:
                return False
        try:
            return float(raw_composite(player, key)) >= floor
        except Exception:
            return False
    except Exception:
        return False


#: A game that can decide a playoff place, next to a playoff game.
RACE_NERVE = 0.5


def _playoff_race(player, sim) -> float:
    """His club's stake tonight, 0 to 1 (arena_atmosphere)."""
    name = getattr(player, "team_name", "")
    for side in ("home_team", "away_team"):
        team = getattr(sim, side, None)
        if name and getattr(team, "team_name", None) == name:
            return float(getattr(team, "playoff_race", 0.0) or 0.0)
    return 0.0


# --- big moments (Chris, 2027-01-02) ----------------------------------------
# How big the night is, times how big the moment is, times how this man
# handles it. One rule for every engine.

#: What a man's nerve is made of.
NERVE = (("pressure_player", .28), ("composure", .26),
         ("important_matches", .20), ("focus", .12), ("confidence", .14))
#: The usual NHL regular, so big moments move who scores, not how much.
USUAL_NERVE = 68.6
#: Composite points between a steady man and an ordinary one at a moment
#: of size 1.
MOMENT = 1.1


def night_size(player, sim) -> float:
    """How much is at stake tonight: a league game 0.45, the playoff race
    up to 0.75, a playoff game 0.8 and more every game of the series, an
    elimination game 1.2, a Game 7 1.4, and a little more in the Final."""
    if not getattr(sim, "is_playoff", False):
        return 0.45 + 0.30 * _playoff_race(player, sim)
    series = getattr(sim, "series_stakes", None) or {}
    game = int(series.get("game", 0)
               or getattr(sim, "series_game", 1) or 1)
    size = 0.8 + 0.05 * (max(1, min(7, game)) - 1)
    if series.get("elimination"):
        size = 1.2
    if series.get("game7"):
        size = 1.4
    return size + (0.1 if series.get("final") else 0.0)


def moment_size(sim) -> float:
    """How big this very moment is, 0 to 1.6: the last ten minutes of a
    close game growing to 1 at the horn, overtime 1, and more with every
    overtime after it."""
    try:
        period = int(getattr(sim, "period", 1) or 1)
        if period >= 4:
            return min(1.6, 1.0 + 0.2 * (period - 4))
        if period < 3:
            return 0.0
        if hasattr(sim, "clock"):
            left = float(getattr(sim, "clock", 1200.0))
        else:
            left = 3600.0 - float(getattr(sim, "time", 0.0) or 0.0)
        if left >= 600.0:
            return 0.0
        score = getattr(sim, "score", None)
        home = getattr(sim, "home_team", None)
        away = getattr(sim, "away_team", None)
        if isinstance(score, dict) and home is not None and away is not None:
            gap = (float(score.get(getattr(home, "team_name", ""), 0) or 0)
                   - float(score.get(getattr(away, "team_name", ""), 0) or 0))
        else:
            gap = (float(getattr(sim, "home_score", 0) or 0)
                   - float(getattr(sim, "away_score", 0) or 0))
        close = {0: 1.0, 1: 1.0, 2: 0.4}.get(int(abs(gap)), 0.0)
        return close * (1.0 - max(0.0, left) / 600.0)
    except (TypeError, ValueError):
        return 0.0


def nerve_of(player, deep=False) -> float:
    """-1 to 1: how he handles a big moment. A consistent man sinks less.
    Deep into overtime it is his focus that goes, or doesn't."""
    total = sum(weight * float(getattr(player, name, 70) or 70)
                for name, weight in NERVE)
    if deep:
        total = .75 * total + .25 * float(getattr(player, "focus", 70) or 70)
    nerve = max(-1.0, min(1.0, (total - USUAL_NERVE) / 18.0))
    if nerve < 0:
        steady = float(getattr(player, "consistency", 70) or 70)
        nerve *= 1.0 - .4 * max(0.0, min(1.0, (steady - 50.0) / 45.0))
    return nerve


def _moment_shift(player, kind, sim) -> float:
    size = moment_size(sim)
    if not size or kind == "physical":
        return 0.0
    memo = getattr(sim, "_moment_nerve", None)
    if memo is None:
        memo = sim._moment_nerve = {}
    deep = int(getattr(sim, "period", 1) or 1) >= 5
    key = (getattr(player, "id", None), deep)
    known = memo.get(key)
    if known is None:
        known = memo[key] = nerve_of(player, deep) * night_size(player, sim)
    return MOMENT * size * known * (0.5 if kind == "discipline" else 1.0)


def standing_shift(player, kind, sim) -> float:
    """The part of a player's circumstance that is settled before the
    game: condition, a recent injury, playoff nerve, personal feuds.
    In composite points.

    Deliberately small next to the composites themselves (Chris,
    2026-12-31): these colour a battle, they do not decide it."""
    shift = 0.0
    # Back-to-backs, travel and a long season all wear on condition.
    from condition_system import get_condition
    shift -= 1.2 * max(0.0, 90.0 - get_condition(player)) / 40.0
    # First games back from an injury: timing comes back over eight.
    back = getattr(player, "games_since_return", None)
    if back is not None and back < 8:
        shift -= 1.0 * (1.0 - back / 8.0)
    # A confident player, and one who settles anywhere, on the road.
    shift += 0.3 * (float(getattr(player, "confidence", 70)) - 70.0) / 30.0
    if getattr(player, "team_name", "") != getattr(
            getattr(sim, "home_team", None), "team_name", None):
        shift += 0.3 * (float(getattr(player, "adaptability", 70))
                        - 70.0) / 30.0
    # Game 1 asks it once; Game 7 nearly twice.
    stakes = night_size(player, sim) / 0.8 if getattr(
        sim, "is_playoff", False) else RACE_NERVE * _playoff_race(player, sim)
    if stakes:
        # Some players grow in the spring and some shrink. A race for the
        # last places asks the same question, more quietly.
        nerve = (float(getattr(player, "composure", 70) or 70)
                 + float(getattr(player, "pressure_player", 70) or 70)
                 + float(getattr(player, "important_matches", 70) or 70)
                 ) / 3.0
        shift += stakes * 0.8 * max(-1.0, min(1.0, (nerve - 70.0) / 20.0))
    if kind in ("offense", "defense"):
        from arena_atmosphere import crowd_shift
        shift += crowd_shift(player, sim)
    if kind in ("physical", "discipline"):
        beef = _personal_feud(player, sim)
        shift += beef * (0.8 if kind == "physical" else -0.8)
    return shift


def _personal_feud(player, sim) -> float:
    """0-1: how badly he wants a piece of someone dressed tonight."""
    rivalries = getattr(sim, "rivalries", None)
    if not rivalries:
        return 0.0
    mine = ("player", str(getattr(player, "id", "")))
    foes = getattr(sim, "_composite_dressed", None)
    if foes is None:
        foes = {str(p.id) for t in (sim.home_team, sim.away_team)
                for p in t.roster}
        sim._composite_dressed = foes
    feuds = getattr(sim, "_composite_grudges", None)
    if feuds is None:
        # The league keeps hundreds of feuds; sorted out once a game.
        feuds = sim._composite_grudges = [
            (tuple(map(str, r["a"])), tuple(map(str, r["b"])),
             float(r.get("intensity", 0)))
            for r in rivalries if r.get("kind") == "player_player"]
    worst = 0.0
    for a, b, heat in feuds:
        if mine in (a, b) and (b if mine == a else a)[1] in foes:
            worst = max(worst, heat)
    return min(1.0, worst / 100.0)


_GOALIE = None


def _goalie_position():
    """PlayerPosition.GOALIE, imported late: game_classes imports us."""
    global _GOALIE
    if _GOALIE is None:
        from game_classes import PlayerPosition
        _GOALIE = PlayerPosition.GOALIE
    return _GOALIE


def _settled_shift(player, kind, sim, team):
    """The part of circumstance_shift that one game doesn't move: mood,
    condition, nerve, feuds and home ice. Worked out once per player,
    kind and side, and again if his morale changes mid-game."""
    try:
        mood = float(getattr(player, "morale", 70.0))
    except Exception:
        mood = 70.0
    memo = who = None
    if sim is not None:
        memo = getattr(sim, "_composite_standing", None)
        if memo is None:
            memo = sim._composite_standing = {}
        side = team if team is not None else getattr(player, "team_name", "")
        if not isinstance(side, str):
            side = getattr(side, "team_name", "")
        who = (getattr(player, "id", None), kind, side)
        known = memo.get(who)
        if known is not None and known[0] == mood:
            return known[1]
    shift = max(-1.0, min(1.0, (max(1.0, min(100.0, mood)) - 70.0) / 30.0))
    if sim is not None:
        shift += standing_shift(player, kind, sim)
        home = getattr(sim, "home_team", None)
        if home is not None and side \
                and side == getattr(home, "team_name", home):
            shift += 0.4
        memo[who] = (mood, shift)
    return shift


def circumstance_shift(player, key, sim=None, team=None, energy=None):
    """Bounded circumstance shift in composite points. Range: [-3.0, +3.0].

    Inputs (all game circumstance, none of them form/heat/streak):
      condition, playoff nerve, personal feuds: see standing_shift
      energy  0-100: -(2.0 * (1 - energy/100)); full energy = 0, gassed = -2.0
      morale  1-100: +1.0 * clamp((morale - 70) / 30, -1, 1); range [-1.0, +1.0]
      home ice:      +0.4 when the player's team is at home
      clutch: close game (diff <= 1) and late (P3 < 300s left, or OT):
                offense composites +0.75 when trailing,
                defense composites +0.50 when leading (protecting the lead)
      rivalry heat 0-100: physical +0.6 * heat/100 (emotion fuels hits),
                discipline -0.6 * heat/100 (hot heads take bad penalties)
    The sum is hard-clamped to [-3.0, +3.0].
    """
    kind = _EVENT_KIND.get(key, "neutral")
    shift = 0.0
    try:
        # --- fatigue/energy ---
        if energy is None:
            energy = 100.0
            if sim is not None:
                pid = getattr(player, "id", None)
                is_goalie = (getattr(player, "primary_position", None)
                             is _goalie_position())
                _fmap = (getattr(sim, "goaltender_fatigue", None)
                         if is_goalie else getattr(sim, "player_fatigue", None))
                if isinstance(_fmap, dict) and pid is not None:
                    energy = _fmap.get(pid, 100.0)
                else:
                    energy = getattr(player, "game_energy", 100.0)
        try:
            e = max(0.0, min(100.0, float(energy)))
        except Exception:
            e = 100.0
        shift += -2.0 * (1.0 - e / 100.0)

        # --- morale, condition, nerve, feuds, home ice ---
        shift += _settled_shift(player, kind, sim, team)

        if sim is not None:
            # --- the moment, and the man ---
            shift += _moment_shift(player, kind, sim)
            if getattr(sim, "_under_skin", None):
                from bad_blood import skin_shift
                shift += skin_shift(sim, player, kind)
            # --- score state + clock (attack and defence only) ---
            try:
                # late game? GameSim: clock counts down from 1200. QuickSim:
                # time counts up 0..3600, late = time > 3000.
                _late = False
                if kind not in ("offense", "defense"):
                    pass
                elif hasattr(sim, "clock"):
                    try:
                        _per = int(getattr(sim, "period", 1) or 1)
                        _clk = float(getattr(sim, "clock", 1200) or 1200)
                        _late = (_per >= 4) or (_per == 3 and _clk < 300)
                    except Exception:
                        _late = False
                elif hasattr(sim, "time"):
                    try:
                        _per = int(getattr(sim, "period", 1) or 1)
                        _t = float(getattr(sim, "time", 0) or 0)
                        _late = (_per >= 4) or (_per == 3 and _t > 3000)
                    except Exception:
                        _late = False
                # The score only matters late: most calls stop here.
                _diff = 9.0
                if _late:
                    _hs, _as = 0.0, 0.0
                    _score = getattr(sim, "score", None)
                    _home = getattr(sim, "home_team", None)
                    _away = getattr(sim, "away_team", None)
                    if isinstance(_score, dict) and _home is not None and _away is not None:
                        _hs = float(_score.get(getattr(_home, "team_name", ""), 0) or 0)
                        _as = float(_score.get(getattr(_away, "team_name", ""), 0) or 0)
                    else:
                        _hs = float(getattr(sim, "home_score", 0) or 0)
                        _as = float(getattr(sim, "away_score", 0) or 0)
                    _diff = _hs - _as
                if _late and abs(_diff) <= 1:
                    _home = getattr(sim, "home_team", None)
                    _hname = getattr(_home, "team_name", _home) if _home else None
                    _pteam = team if team is not None else getattr(player, "team_name", "")
                    _pteam = getattr(_pteam, "team_name", _pteam)
                    _mine = (_hname is not None and _pteam == _hname)
                    _trailing = (_diff < 0 and _mine) or (_diff > 0 and not _mine)
                    _leading = (_diff > 0 and _mine) or (_diff < 0 and not _mine)
                    if kind == "offense" and _trailing:
                        shift += 0.75  # desperation: trailing late
                    elif kind == "defense" and _leading:
                        shift += 0.50  # protecting the lead
            except Exception:
                pass

            # --- rivalry heat (physical emotion channel) ---
            if kind in ("physical", "discipline"):
                # Club feud heat is settled before puck drop; what boils
                # over tonight (fights, chippy penalties) adds to it.
                _heat = getattr(sim, "_composite_heat", None)
                if _heat is None:
                    import physicality as _phys
                    _home = getattr(sim, "home_team", None)
                    _away = getattr(sim, "away_team", None)
                    _heat = float(_phys.rivalry_heat_between(
                        getattr(sim, "rivalries", None),
                        getattr(_home, "team_name", _home or ""),
                        getattr(_away, "team_name", _away or "")) or 0.0)
                    sim._composite_heat = _heat
                _heat += float(getattr(sim, "_live_heat", 0.0) or 0.0)
                _heat = max(0.0, min(100.0, _heat)) / 100.0
                if kind == "physical":
                    shift += 0.6 * _heat
                else:  # discipline: hot heads take bad penalties
                    shift -= 0.6 * _heat
    except Exception:
        pass
    return max(_CIRC_MIN, min(_CIRC_MAX, shift))


def composite_amplifier(player, key, circumstance=None, invert=False,
                        raw=None):
    """Bounded amplifier for one composite. Output range: the composite's
    rails (e.g. [0.94, 1.06], [0.97, 1.03] for scoring-adjacent events).

    circumstance: optional shift in composite points (use
        circumstance_shift(...)); added to the raw rating before the tanh
        mapping, so circumstance moves the needle a few points -- never
        overriding the talent edge.
    invert: for the discipline composite on penalty probability -- a high
        discipline rating REDUCES the chance, so the amplifier is reflected
        around 1.0 (amp -> 2 - amp) before the rail clamp.
    Mapping: amp = 1 + R * tanh((raw + shift - BASELINE) / SPREAD),
    R = half the rail width; the baseline is the league PAR. Logistic, hard-clamped; no 0%/100% mappings.
    """
    if key not in _COMPOSITES:
        return 1.0
    lo, hi = _COMPOSITES[key]["rails"]
    try:
        if raw is None:
            raw = raw_composite(player, key)
        if circumstance:
            raw += max(_CIRC_MIN, min(_CIRC_MAX, float(circumstance)))
        edge = raw - PAR.get(key, BASELINE)
        r = (hi - lo) / 2.0
        amp = 1.0 + r * math.tanh(edge / _SPREAD)
        if invert:
            amp = 2.0 - amp
        return max(lo, min(hi, amp))
    except Exception:
        return 1.0


def apply_amplifier(prob, player, key, sim=None, team=None, energy=None,
                    invert=False):
    """One-line hook helper: prob *= composite_amplifier(...).

    Builds circumstance from the sim defensively (any failure -> 1.0, the
    base probability is never disturbed). Call sites look like:
        prob = apply_amplifier(prob, player, "finishing", sim=self,
                               team=attacking_team)
    """
    try:
        shift = circumstance_shift(player, key, sim=sim, team=team,
                                   energy=energy)
        return prob * composite_amplifier(player, key, circumstance=shift,
                                          invert=invert)
    except Exception:
        return prob


#: Stable composite key list (UI / QA introspection).
COMPOSITE_KEYS = tuple(_COMPOSITES.keys())


# ---------------------------------------------------------------------------
# TALENT TIERS: what an overall rating means, in hockey words (Caleb,
# 2026-12-31). One table for every screen and for the AI -- do not copy
# these ranges anywhere else, call talent_tier() instead.
#
# Cutoffs follow the roles players really hold. Fresh league, average by
# line: forwards 84 / 79 / 71 / 66, defence pairs 82 / 76 / 68, goalies
# 79 / 70; the AHL median is 64 and its best are 67-70. The table before
# this one called everyone from 54 to 75 "Decent".
#
# ``index`` is the AI's coarse ordinal. 0-3 keep the cutoffs every AI
# threshold was written against (88 / 84 / 80 / 76); Generational and
# Superstar share 0 so "index <= 1" still means 84 and up.
# ``rep`` is the number AI value math uses for the whole band (Muck
# 2026-10-01: the AI must not act on 1-point gaps the human can't see).
# ---------------------------------------------------------------------------

#: floor, index, rep, colour, forward / defence / goalie label.
_GOLD, _GREEN, _WHITE, _GREY = "#e8b34b", "#22c55e", "#f1f5f9", "#94a3b8"
_TIER_TABLE = (
    (95, 0, 96, _GOLD, "Generational", "Generational", "Generational"),
    (88, 0, 90, _GOLD, "Superstar", "Superstar", "Superstar"),
    (84, 1, 86, _GOLD, "Elite", "Elite", "Elite"),
    (80, 2, 82, _GREEN, "NHL 1st line", "NHL top pair", "NHL No. 1"),
    (76, 3, 78, _GREEN, "NHL top 6", "NHL top 4", "NHL starter"),
    (70, 4, 72, _WHITE, "NHL middle 6", "NHL 3rd pair", "NHL tandem"),
    (66, 5, 67, _WHITE, "NHL bottom 6", "NHL depth D", "NHL backup"),
    (62, 6, 64, _GREY, "AHL top 6", "AHL top 4", "AHL starter"),
    (56, 7, 59, _GREY, "AHL bottom 6", "AHL 3rd pair", "AHL backup"),
    (48, 8, 52, _GREY, "ECHL", "ECHL", "ECHL"),
    (0, 9, 44, _GREY, "Junior", "Junior", "Junior"),
)

#: Tier label -> index (0 = top) and accent colour (dark-theme safe).
_TIER_INDEX = {name: row[1] for row in _TIER_TABLE for name in row[4:]}
TALENT_TIER_COLORS = {name: row[3] for row in _TIER_TABLE
                      for name in row[4:]}


def _tier_row(overall):
    """Table row for a rating. Unreadable input reads as the bottom."""
    try:
        ovr = int(overall)
    except (TypeError, ValueError):
        return _TIER_TABLE[-1]
    return next((r for r in _TIER_TABLE if ovr >= r[0]), _TIER_TABLE[-1])


#: A player flagged generational keeps the name from here up; anyone else
#: is a Superstar until 95.
GENERATIONAL_LABEL_FLOOR = 92


def talent_tier(overall, position=None, generational=False) -> str:
    """Tier label for a rating. ``position`` (enum, "LD", "G", ...) picks
    the defence or goalie wording; without it the forward wording is used.
    ``generational`` is the public flag from the draft or a new league.
    """
    if generational and _tier_row(overall)[0] < 95 \
            and int(overall) >= GENERATIONAL_LABEL_FLOOR:
        return _TIER_TABLE[0][4]
    text = str(getattr(position, "value", position) or "").upper()
    if text in ("D", "LD", "RD") or "DEFEN" in text:
        column = 5
    elif text == "G" or "GOALIE" in text:
        column = 6
    else:
        column = 4
    return _tier_row(overall)[column]


def talent_tier_color(tier: str) -> str:
    """Accent color for a tier label (dark-theme safe)."""
    return TALENT_TIER_COLORS.get(tier, _WHITE)


def talent_tier_for_player(player) -> str:
    """Tier label for a player object (calls player.overall_rating())."""
    return talent_tier_at(player, player.overall_rating())


def talent_tier_at(player, overall) -> str:
    """Tier label for a player at a rating someone believes he has."""
    return talent_tier(overall, getattr(player, "primary_position", None),
                       bool(getattr(player, "generational", False)))


def tier_index(tier: str) -> int:
    """AI ordinal of a tier label (0 = best). Unknown -> bottom."""
    return _TIER_INDEX.get(tier, _TIER_TABLE[-1][1])


def is_talent_tier(text) -> bool:
    return text in _TIER_INDEX


def tier_change_arrow(old_overall, new_overall) -> str:
    """Tier-change indicator for development/progression UI.

    Returns "▲" if the tier improved, "▼" if it dropped, "–" if the tier is
    unchanged (even when the underlying number moved within the band).
    """
    old_i = _TIER_TABLE.index(_tier_row(old_overall))
    new_i = _TIER_TABLE.index(_tier_row(new_overall))
    if new_i < old_i:
        return "\u25b2"   # tier up
    if new_i > old_i:
        return "\u25bc"   # tier down
    return "\u2013"       # same tier


# ---------------------------------------------------------------------------
# AI tier parity (Muck 2026-10-01 ~00:59 EDT): "AI sees tiers too, equal
# playing field for everyone." Overalls are a dead number -- the tier is the
# shared quick gauge for human AND AI. The AI must not make decisions on
# 1-point overall differences the human can't even see.
#
# Two rules:
#   1. Comparisons / sorting / thresholds on talent -> tier_index() (coarse).
#   2. Valuation math that needs a NUMBER (trade value, salary curves) ->
#      tier_proxy_overall() (tier representative, no false precision).
# The attribute-vs-attribute engine core never used overalls and is untouched.
# ---------------------------------------------------------------------------

def tier_proxy_overall(overall) -> int:
    """Quantized overall for AI value math: the tier's representative number.

    Trade valuation, salary curves, and other AI math that needs a number
    go through here instead of the raw overall -- no 1-point decisions the
    human can't see.
    """
    return _tier_row(overall)[2]


def match_gauge_overall(overall) -> int:
    """Coarse overall for the match engine (chemistry, matchups, goalie
    edge). Scoring was tuned with everyone below 76 read as 66, so games
    keep that reading and the labels can change freely.
    """
    ovr = int(overall)
    return 66 if ovr < 76 else 91 if ovr >= 88 else tier_proxy_overall(ovr)


def ai_perceived_tier(player, perceiver_team=None) -> str:
    """The talent tier an AI GM perceives for a player (fog-of-war parity).

    Own-team players: the true tier. Everyone else: the tier of the
    perceiver's scout-belief overall -- the SAME belief the human's UI
    applies via scouting_profiles.displayed_overall. No perceiver means
    the generic league book, NOT truth: a missing perceiver must never
    become a sealed-value leak. The AI never peeks at a true numeric
    overall the human can't see.
    """
    return talent_tier_at(player,
                          _perceived_overall(player, perceiver_team))


def _perceived_overall(player, perceiver_team):
    try:
        from scouting_profiles import displayed_overall as _do
        return _do(player, perceiver_team)
    except Exception:
        return player.overall_rating()


def ai_perceived_proxy_ovr(player, perceiver_team=None) -> int:
    """Quantized numeric overall the AI may use for a player: the tier
    representative of what it perceives (fogged for other teams' players)."""
    return tier_proxy_overall(_perceived_overall(player, perceiver_team))
