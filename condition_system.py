# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Condition / fatigue / wear-and-tear system -- W3 (fatigue worker).

The canonical per-player condition model for Puck Dynasty. Three fatigue
models used to not talk to each other (GameSim per-game energy was
attribute-blind, quick_sim wired stamina/endurance/durability, and the
lines-editor "condition" was a hardcoded 100%). This module is the one
decision both fidelities share:

* ``fatigue_resistance`` -- the stamina/endurance/durability blend both
  engines scale accumulation/recovery/performance off.
* ONE in-game pool + curve (unified 2026-12-23): ``game_energy`` on the
  player is the only per-game energy state. GameSim drains/recovers it
  per tick, AdvGS per 45s shift -- same drain decision
  (``energy_drain_per_s``), same bench recovery
  (``bench_recovery_per_s``), same intermission recovery
  (``apply_intermission_recovery``), same performance curve
  (``energy_performance_mult``). GameSim's ``player_fatigue`` dict is a
  write-through mirror of this pool for legacy readers, never a second
  pool.
* ``get_condition`` -- persistent 0-100 season condition (wear-and-tear),
  stored on Player.condition (additive field; old saves use the
  getattr-default 100.0).
* ``apply_postgame_wear`` -- post-game wear accumulation + rest recovery.
  Heavy-minutes games (>~35 min for skaters) apply escalating wear: the
  59-minute-game consequences live here, not in deployment caps.
* ``fatigue_injury_risk_mult`` -- tired/worn players get hurt MORE
  (multiplier >= 1 when gassed or worn). Consumed by GameSim's injury
  decisions (hit-result injury weight, severity) and available to W4/W5's
  event code as the risk multiplier they apply.
* ``is_gassed`` / ``condition_tier`` / thresholds -- consumed by W2's
  deployment weights (defensive import on their side; no hard dependency).

Attribute-scale notes (do not "fix" without re-calibrating consumers):
* stamina / endurance / durability are native 50-90 (1-100 clamps).
  Defaults here are 70 (mid-native), NOT quick_sim's legacy getattr
  default of 10.
* injury_proneness is Player.injury_proneness: 1-100, HIGHER = more prone,
  gauss(45, 20). This is the opposite of player_development_system.py:61's
  separate 5-15 lower=more-prone field on a different class -- never conflate.
* work_rate scale drift (50-85 generated vs 5-20 in test helpers) is left
  alone; this module does not consume work_rate.

Condition bands align with W6's condition_ui.py:
    90-100 Fresh | 70-89 Good | 50-69 Worn | 0-49 Gassed
"""

# ---------------------------------------------------------------------------
# Thresholds / tuning constants (W2 consumes these; keep names stable)
# ---------------------------------------------------------------------------

#: In-game energy below this -> gassed (matches impact_system's <35 gassed
#: hitter tier).
GASSED_ENERGY = 35.0
#: Persistent condition below this -> gassed (matches W6's Gassed band).
GASSED_CONDITION = 50.0
#: Persistent condition below this -> worn (matches W6's Good floor).
WORN_CONDITION = 70.0

#: Skater TOI (minutes) beyond which wear escalates steeply.
HEAVY_TOI_SKATER_MIN = 35.0
#: Goalie TOI (minutes) beyond which wear escalates (regulation is 60).
HEAVY_TOI_GOALIE_MIN = 65.0

#: Condition points lost for a normal-workload game at intensity 1.0.
WEAR_PER_GAME = 2.0
RECOVERY_DAMPING = 0.138388  # softens back-to-back recovery swings
#: Condition points recovered per full rest day (scaled by stamina blend).
RECOVERY_PER_DAY = 2.5
#: In-game energy restored at each intermission (scaled by stamina blend).
INTERMISSION_RECOVERY = 12.0
#: In-game energy restored by a timeout (scaled by stamina blend).
TIMEOUT_RECOVERY = 8.0

#: Condition floor -- wear never drops a player below this in one season's
#: accumulation (bodies break, but nobody hits 0 from TOI alone).
CONDITION_FLOOR = 25.0


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _clamp_attr(value, default=70.0):
    """Clamp a 1-100 native attribute; default = mid-native 70."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return float(default)
    if v != v:  # NaN
        return float(default)
    return max(1.0, min(100.0, v))


def _is_goalie(player):
    from position_utils import is_goalie as _shared_is_goalie
    return _shared_is_goalie(player)


# ---------------------------------------------------------------------------
# Canonical per-player state
# ---------------------------------------------------------------------------

def get_condition(player):
    """Persistent season condition 0-100. Additive field on Player; old
    saves without it read 100.0. Never raises."""
    try:
        v = float(getattr(player, "condition", 100.0))
    except (TypeError, ValueError):
        return 100.0
    if v != v:
        return 100.0
    return max(0.0, min(100.0, v))


def _set_condition(player, value):
    try:
        player.condition = max(CONDITION_FLOOR, min(100.0, float(value)))
    except Exception:
        pass
    return get_condition(player)


#: Condition of a player back from years out. Starts him at about 84 of
#: 100 energy; normal rest and conditioning bring him back.
LONG_LAYOFF_CONDITION = 55.0


def return_from_long_layoff(player):
    """A comeback after a very long absence starts out of game shape.
    Only ever lowers condition; attributes are untouched. Never raises."""
    return _set_condition(player,
                          min(get_condition(player), LONG_LAYOFF_CONDITION))


def seed_day_one_condition(players) -> int:
    """Day-one variance (P9): nobody arrives at camp at a flat 100.

    Every untouched player (condition still at the 100 default, no
    games played) seeds to 90..100 from a deterministic name hash,
    shaded down for veterans -- a 34-year-old's summer is not a
    20-year-old's. The floor stays inside the FRESH band (>=90), so
    this differentiates the Condition screen and early wear curves
    without gassing anyone before opening night. Idempotent: a
    player already below 100 (seeded, worn, or from a lived save)
    is never touched. Returns how many were seeded."""
    import hashlib
    n = 0
    for player in players or []:
        try:
            if get_condition(player) < 100.0:
                continue
            if int(getattr(player, "games_played", 0) or 0) > 0:
                continue
            name = str(getattr(player, "full_name", "") or
                       getattr(player, "name", "") or id(player))
            seed = int(hashlib.md5(
                ("condition|" + name).encode("utf-8")).hexdigest()[:8],
                16) % 1000
            value = 93.0 + (seed % 71) / 10.0        # 93.0..100.0
            age = float(getattr(player, "age", 25) or 25)
            if age >= 33:
                value -= 2.5
            elif age >= 30:
                value -= 1.2
            _set_condition(player, max(90.0, min(100.0, value)))
            n += 1
        except Exception:
            continue
    return n


def get_game_energy(player):
    """Transient per-game energy pool 0-100 (what GameSim drains each tick).
    Additive attr ``game_energy``; defaults to 100. Never raises."""
    try:
        v = float(getattr(player, "game_energy", 100.0))
    except (TypeError, ValueError):
        return 100.0
    if v != v:
        return 100.0
    return max(0.0, min(100.0, v))


def sync_game_energy(player, energy):
    """Write the canonical per-game energy pool (called by the sims as they
    drain/recover energy). Never raises."""
    try:
        player.game_energy = max(0.0, min(100.0, float(energy)))
    except Exception:
        pass


def reset_game_fatigue(player):
    """Reset the per-game energy pool at puck drop. Called once per game
    per player (GameSim first tick; quick_sim at game start).

    Persistent condition seeds the pool (differentiation gate
    2026-12-24: rest moved condition, but condition only banded
    deployment -- a worn player started every game at a full 100 energy,
    so rest/travel never touched play). Downside-only so the calibrated
    fresh/equilibrium (~82-100) start is unchanged: below 85 condition
    the pool starts short. Beta10 laneB: cap -12 -> -28, slope
    0.35 -> 0.55. A whole roster at condition 35 (gassed band) seeded
    at 88 energy and factor arms measured ~0.00 GPG in both event
    engines vs -0.15 bulk -- worn bodies were nearly fresh. Now
    cond 35 -> 72, cond 60 -> 86, equilibrium 82 -> 98.4 (was 99.0),
    so the calibrated fresh start is still untouched.
    """
    cond = get_condition(player)
    _start = 100.0 - min(28.0, max(0.0, 85.0 - cond) * 0.55)
    sync_game_energy(player, _start)
    # Beta11 laneB: the seeded start is also the in-game CEILING.
    # Bench recovery (0.22/s, ~+33 over a normal sit) and
    # intermission +12 both capped at 100, so a condition-35 roster
    # seeded at 72 was back to full energy inside the first period
    # and fatigue factor arms measured ~0.00/wrong-sign in both
    # event engines vs -0.22 bulk. A worn body recovers toward its
    # worn ceiling, not to fresh. Fresh/equilibrium ceilings are
    # 100/98.4, so the calibrated start is untouched.
    try:
        player._energy_ceiling = _start
    except Exception:
        pass


def energy_ceiling(player):
    """In-game energy cap set by reset_game_fatigue (100 if unset)."""
    try:
        v = float(getattr(player, "_energy_ceiling", 100.0))
    except (TypeError, ValueError):
        return 100.0
    if v != v:
        return 100.0
    return max(0.0, min(100.0, v))


# ---------------------------------------------------------------------------
# The shared attribute decision: stamina / endurance / durability blend
# ---------------------------------------------------------------------------

def fatigue_resistance(player):
    """The one fatigue decision both fidelities share.

    Mirrors quick_sim._calculate_fatigue_factor's resistance term:
    (endurance + stamina + durability) / 3 on the native 1-100 scale.
    Never raises.
    """
    e = _clamp_attr(getattr(player, "endurance", 70.0))
    s = _clamp_attr(getattr(player, "stamina", 70.0))
    d = _clamp_attr(getattr(player, "durability", 70.0))
    return (e + s + d) / 3.0


def fatigue_accumulation_mult(player):
    """Multiplier on fatigue accumulation: >1 for low-stamina players (tire
    faster), <1 for iron lungs. Neutral (1.0) at resistance 70, so league-
    average behavior is unchanged -- only differentiation is added.
    Range ~[0.78, 2.33] across plausible inputs. Never raises."""
    try:
        return 70.0 / max(30.0, fatigue_resistance(player))
    except Exception:
        return 1.0


def fatigue_recovery_mult(player):
    """Multiplier on fatigue recovery (timeouts, intermissions, rest days):
    high-stamina players bounce back faster. Neutral at 70, clamped
    [0.5, 1.6]. Never raises."""
    try:
        return max(0.5, min(1.6, fatigue_resistance(player) / 70.0))
    except Exception:
        return 1.0


def injury_proneness_mult(player):
    """Victim-side injury multiplier from Player.injury_proneness (1-100,
    HIGHER = more prone; native ~gauss(45, 20)). 45 -> 1.0, 90 -> 1.5,
    10 -> ~0.6, clamped [0.5, 1.6]. Never raises.

    WARNING: player_development_system.py:61 defines a SEPARATE
    injury_proneness (5-15, lower = more prone) on a different class.
    This function only reads Player.injury_proneness -- do not conflate.
    """
    try:
        p = _clamp_attr(getattr(player, "injury_proneness", 45.0), default=45.0)
    except Exception:
        p = 45.0
    return max(0.5, min(1.6, 0.5 + p / 90.0))


# ---------------------------------------------------------------------------
# Injury-risk multiplier (the sign fix)
# ---------------------------------------------------------------------------

def fatigue_injury_risk_mult(player):
    """Multiplier on injury probability for this player RIGHT NOW.

    Tired/worn players get hurt MORE (>= 1.0 whenever gassed or worn):
      * drained in-game energy -> up to 2.0x at 0 energy
      * worn persistent condition (<80) -> up to ~1.8x at the floor
      * acute soreness from a heavy-minutes last game -> up to 2.0x

    Fresh players return exactly 1.0 (no behavior change when nobody is
    tired). This is the multiplier W4/W5's event code consumes; GameSim's
    hit-result injury weight and severity already apply it. Never raises.
    """
    try:
        energy = get_game_energy(player)
        cond = get_condition(player)
        mult = 1.0 + (100.0 - energy) / 100.0
        mult *= 1.0 + max(0.0, 80.0 - cond) / 100.0 * 1.5
        # Acute: heavy-minutes last game leaves soreness into the next one.
        last_toi = float(getattr(player, "_w3_last_toi_min", 0.0) or 0.0)
        heavy = HEAVY_TOI_GOALIE_MIN if _is_goalie(player) else HEAVY_TOI_SKATER_MIN
        if last_toi > heavy:
            mult *= 1.0 + min(1.0, (last_toi - heavy) / 20.0)
        return round(mult, 3)
    except Exception:
        return 1.0


# ---------------------------------------------------------------------------
# Post-game wear-and-tear
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Travel burden (differentiation gate 2026-12-24: no travel model existed;
# rest days were the whole schedule effect). City coordinates for the 32
# NHL clubs (arena city); burden is condition points, rest-scaled.
# ---------------------------------------------------------------------------
_CITY_XY = {
    "anaheim": (33.84, -117.88), "boston": (42.37, -71.06),
    "buffalo": (42.87, -78.88), "calgary": (51.04, -114.05),
    "raleigh": (35.80, -78.72), "chicago": (41.88, -87.67),
    "denver": (39.75, -105.01), "columbus": (39.97, -83.01),
    "dallas": (32.79, -96.81), "detroit": (42.34, -83.05),
    "edmonton": (53.55, -113.50), "sunrise": (26.16, -80.33),
    "los angeles": (34.04, -118.27), "st. paul": (44.94, -93.10),
    "saint paul": (44.94, -93.10), "montreal": (45.50, -73.57),
    "nashville": (36.16, -86.78), "newark": (40.73, -74.17),
    "elmont": (40.71, -73.59), "new york": (40.75, -73.99),
    "ottawa": (45.30, -75.93), "philadelphia": (39.90, -75.17),
    "pittsburgh": (40.44, -79.99), "san jose": (37.33, -121.90),
    "seattle": (47.62, -122.35), "st. louis": (38.63, -90.20),
    "saint louis": (38.63, -90.20), "tampa": (27.94, -82.45),
    "toronto": (43.64, -79.38), "salt lake city": (40.77, -111.90),
    "vancouver": (49.28, -123.11), "las vegas": (36.10, -115.18),
    "washington": (38.90, -77.02), "winnipeg": (49.89, -97.14),
}
_TEAM_CITY = {
    "anaheim ducks": "anaheim", "boston bruins": "boston",
    "buffalo sabres": "buffalo", "calgary flames": "calgary",
    "carolina hurricanes": "raleigh", "chicago blackhawks": "chicago",
    "colorado avalanche": "denver", "columbus blue jackets": "columbus",
    "dallas stars": "dallas", "detroit red wings": "detroit",
    "edmonton oilers": "edmonton", "florida panthers": "sunrise",
    "los angeles kings": "los angeles", "minnesota wild": "st. paul",
    "montreal canadiens": "montreal", "nashville predators": "nashville",
    "new jersey devils": "newark", "new york islanders": "elmont",
    "new york rangers": "new york", "ottawa senators": "ottawa",
    "philadelphia flyers": "philadelphia",
    "pittsburgh penguins": "pittsburgh", "san jose sharks": "san jose",
    "seattle kraken": "seattle", "st. louis blues": "st. louis",
    "tampa bay lightning": "tampa", "toronto maple leafs": "toronto",
    "utah mammoth": "salt lake city", "vancouver canucks": "vancouver",
    "vegas golden knights": "las vegas",
    "washington capitals": "washington", "winnipeg jets": "winnipeg",
}


def _city_xy(place):
    """(lat, lon) for a city name, team name, or Team; None if unknown."""
    try:
        name = getattr(place, "team_name", None) or place
        key = str(name or "").strip().lower()
        if key in _TEAM_CITY:
            return _CITY_XY[_TEAM_CITY[key]]
        if key in _CITY_XY:
            return _CITY_XY[key]
        city = str(getattr(place, "city", "") or "").strip().lower()
        return _CITY_XY.get(city)
    except Exception:
        return None


def travel_distance_km(from_place, to_place):
    """Great-circle km between two clubs/cities; 0.0 if unknown/same."""
    import math
    a, b = _city_xy(from_place), _city_xy(to_place)
    if a is None or b is None or a == b:
        return 0.0
    lat1, lon1 = math.radians(a[0]), math.radians(a[1])
    lat2, lon2 = math.radians(b[0]), math.radians(b[1])
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2)
         * math.sin((lon2 - lon1) / 2) ** 2)
    return 6371.0 * 2 * math.asin(min(1.0, math.sqrt(h)))


def travel_burden(from_place, to_place, days_rest=0):
    """Condition points lost to the trip to the next game.

    Short hops (<400 km) are free; cross-country on a back-to-back
    costs ~1.6 condition (about a normal game's wear); rest days
    absorb most of it. Never raises.
    """
    try:
        km = travel_distance_km(from_place, to_place)
        if km <= 400.0:
            return 0.0
        rest = max(0, int(days_rest))
        rest_factor = {0: 1.0, 1: 0.55, 2: 0.25}.get(rest, 0.10)
        return round(min(1.0, (km - 400.0) / 2200.0) * 1.6 * rest_factor, 3)
    except Exception:
        return 0.0


def next_game_travel(schedule, team, game_date, from_place):
    """(rest_days, travel_burden) to the team's next scheduled game.

    The next game's arena is its home club's city. Falls back to
    (rest_days_after(...), 0.0) when the schedule is unreadable.
    """
    rest = rest_days_after(schedule, team, game_date)
    try:
        def _as_date(d):
            if d is None or isinstance(d, str):
                return None
            if callable(getattr(d, "date", None)):
                d = d.date()
            return d if hasattr(d, "year") else None
        gdate = _as_date(game_date)
        team_name = getattr(team, "team_name", team)
        best = None
        for item in schedule or []:
            if isinstance(item, dict):
                d, h, a = item.get("date"), item.get("home_team"), item.get("away_team")
            elif isinstance(item, (tuple, list)) and len(item) >= 3:
                d, h, a = item[0], item[1], item[2]
            else:
                continue
            d = _as_date(d)
            if d is None or gdate is None or d <= gdate:
                continue
            hn = getattr(h, "team_name", h)
            an = getattr(a, "team_name", a)
            if team_name != hn and team_name != an:
                continue
            if best is None or d < best[0]:
                best = (d, h)
        if best is None:
            return rest, 0.0
        return rest, travel_burden(from_place, best[1], rest)
    except Exception:
        return rest, 0.0


def apply_postgame_wear(player, toi_seconds, game_intensity=1.0, days_rest=2,
                        travel=0.0):
    """Season wear-and-tear: one game's TOI costs condition; rest days heal.

    * Wear accrues with TOI relative to a normal workload (20 min skaters,
      60 min goalies) at ``game_intensity``. Durability absorbs wear.
    * Beyond ~35 min (skaters) / ~65 min (goalies) the curve steepens
      ((over/10)^1.5): a 59-minute night costs ~25+ condition -- bodies break.
    * Recovery: ``days_rest`` x RECOVERY_PER_DAY, scaled by the
      stamina/endurance/durability blend (iron lungs bounce back faster).
    * Records ``_w3_last_toi_min`` so fatigue_injury_risk_mult can price
      acute soreness from the last game.

    Skaters who barely played (<=30s, healthy scratches) take no wear but
    still bank rest recovery. Returns the new condition. Never raises.
    """
    try:
        toi_min = max(0.0, float(toi_seconds or 0.0)) / 60.0
    except (TypeError, ValueError):
        toi_min = 0.0
    try:
        intensity = max(0.5, min(1.5, float(game_intensity)))
    except (TypeError, ValueError):
        intensity = 1.0
    try:
        rest = max(0, int(days_rest))
    except (TypeError, ValueError):
        rest = 2

    goalie = _is_goalie(player)
    normal_min = 60.0 if goalie else 20.0
    heavy_min = HEAVY_TOI_GOALIE_MIN if goalie else HEAVY_TOI_SKATER_MIN

    if toi_min > 0.5:
        wear = WEAR_PER_GAME * (toi_min / normal_min) * intensity
        if toi_min > heavy_min:
            over = toi_min - heavy_min
            wear *= 1.0 + (over / 10.0) ** 1.5
        # Durability absorbs wear (high durability -> less damage taken).
        try:
            dur = _clamp_attr(getattr(player, "durability", 70.0))
            wear *= max(0.7, min(1.3, 70.0 / max(30.0, dur)))
        except Exception:
            pass
        cond = get_condition(player) - wear
    else:
        cond = get_condition(player)

    # Rest-day recovery, faster for high-stamina players, scaled by
    # the condition deficit (2026-12-24): flat recovery (2.5/day x
    # ~1.3 rest days = 3.25) always beat normal wear (~2.0), so
    # condition was pinned at 100 all season on every path -- a dead
    # field. Deficit scaling equilibrates a normal-workload skater
    # near ~82 (Good band); worn players recover faster, fresh
    # players top up slowly, heavy-TOI spikes still bite.
    _deficit = max(0.15, min(1.5, (100.0 - cond) / 30.0))
    cond += rest * RECOVERY_PER_DAY * fatigue_recovery_mult(player) * _deficit
    # Travel to the next arena (already rest-scaled by travel_burden).
    try:
        cond -= max(0.0, min(2.0, float(travel or 0.0)))
    except (TypeError, ValueError):
        pass

    try:
        player._w3_last_toi_min = toi_min
    except Exception:
        pass
    return _set_condition(player, cond)


def rest_days_after(schedule, team, game_date):
    """Days of rest between ``game_date`` and the team's NEXT scheduled game.

    Reads the ACTUAL schedule date gaps (caleb's EHM-style schedule
    guarantees back-to-backs; do not derive density here). Back-to-back ->
    0. Handles dict entries {'date', 'home_team', 'away_team'} and legacy
    (date, home, away) tuples; teams matched by team_name. Returns 3 when no
    future game is found (end of season), 2 when the schedule is unreadable.
    Never raises.
    """
    def _as_date(d):
        # datetime -> date; date passes through; anything else -> None.
        try:
            if d is None or isinstance(d, str):
                return None
            if callable(getattr(d, "date", None)):
                d = d.date()
            return d if hasattr(d, "year") else None
        except Exception:
            return None

    try:
        gdate = _as_date(game_date)
        team_name = getattr(team, "team_name", team)
        best = None
        for item in schedule or []:
            try:
                if isinstance(item, dict):
                    d, h, a = item.get("date"), item.get("home_team"), item.get("away_team")
                elif isinstance(item, (tuple, list)) and len(item) >= 3:
                    d, h, a = item[0], item[1], item[2]
                else:
                    continue
                d = _as_date(d)
                if d is None or gdate is None or d <= gdate:
                    continue
                hn = getattr(h, "team_name", h)
                an = getattr(a, "team_name", a)
                if team_name != hn and team_name != an:
                    continue
                if best is None or d < best:
                    best = d
            except Exception:
                continue
        if best is None:
            return 3
        return max(0, (best - gdate).days - 1)
    except Exception:
        return 2


def apply_postgame_wear_for_game(home_team, away_team, game_date, schedule,
                                 toi_by_id=None, intensity=1.0):
    """Batch helper: apply post-game wear to both clubs' skaters/goalies.

    ``toi_by_id`` maps player.id -> TOI seconds (GameSim records
    player_toi_seconds per game). Players missing from the map are treated
    as scratches (no wear, rest recovery only). Rest days come from the real
    schedule via rest_days_after. Returns {player_id: new_condition}.
    Never raises.
    """
    out = {}
    try:
        for team in (home_team, away_team):
            # Rest + travel to the next arena (this game's arena is the
            # home club's city for both teams).
            try:
                rest, travel = next_game_travel(
                    schedule, team, game_date, home_team)
            except Exception:
                rest, travel = 2, 0.0
            for p in getattr(team, "roster", []) or []:
                try:
                    pid = getattr(p, "id", None)
                    toi = (toi_by_id or {}).get(pid, 0.0) if pid is not None else 0.0
                    out[pid] = apply_postgame_wear(p, toi, intensity, rest,
                                                   travel=travel)
                except Exception:
                    continue
    except Exception:
        pass
    return out


# ---------------------------------------------------------------------------
# Deployment API for W2 (defensive import on their side; no hard dependency)
# ---------------------------------------------------------------------------

def is_gassed(player):
    """True when the player should be pulled / sheltered: in-game energy
    below GASSED_ENERGY (35) or persistent condition below GASSED_CONDITION
    (50, W6's Gassed band). Never raises."""
    try:
        return get_game_energy(player) < GASSED_ENERGY or \
            get_condition(player) < GASSED_CONDITION
    except Exception:
        return False


def is_worn(player):
    """True when the player is carrying wear but not gassed: condition below
    WORN_CONDITION (70, W6's Good floor) while not gassed. Never raises."""
    try:
        c = get_condition(player)
        return c < WORN_CONDITION and c >= GASSED_CONDITION
    except Exception:
        return False


def condition_tier(player):
    """'FRESH' / 'GOOD' / 'WORN' / 'GASSED' -- band labels aligned with W6's
    condition_ui.py floors (90 / 70 / 50). Never raises."""
    try:
        c = get_condition(player)
    except Exception:
        return "GOOD"
    if c >= 90:
        return "FRESH"
    if c >= 70:
        return "GOOD"
    if c >= 50:
        return "WORN"
    return "GASSED"


# ---------------------------------------------------------------------------
# Wave A (2026-10-01, Muck D17/D18/D23/D24): deployment-facing condition reads
# ---------------------------------------------------------------------------

#: D23 -- per-tick bench recovery: energy points restored per second of game
#: time for benched skaters, scaled by fatigue_recovery_mult. A hard ES
#: shift costs ~25 energy (0.55/s x ~45s); a normal 2-3 minute bench sit
#: (~150s) at 0.22/s restores ~33 -- rotation players stay sustainable
#: across three periods, double-shifters and heavy-PK men still gas.
#: The old _update_fatigue docstring promised bench recovery; only
#: intermissions delivered. Never raises.
BENCH_RECOVERY_PER_S = 0.22


#: Base in-game energy drain per second of ice time -- the same base rate
#: GameSim's per-tick loop uses (simulation._update_fatigue). AdvGS calls
#: shift_energy_drain() once per 45s shift instead of per tick: same
#: decision, speed-optimized approximation.
SHIFT_DRAIN_PER_S = 0.55


def energy_drain_per_s(player, on_pk=False, on_pp=False, zone_mult=1.0):
    """THE shared in-game energy drain decision (both engines).

    Base rate x special-teams term (PK 1.7x -- the most taxing hockey
    there is; PP 0.7x -- perimeter work) x stamina term
    (1.3 - stamina/100) x zone term. GameSim calls this per tick with
    its live zone factor (1.3 outside the neutral zone); AdvGS calls it
    per 45s shift with zone folded to neutral (mixed-zone shift, no
    per-shift zone state). Same decision, two fidelities.
    Returns energy points per second (>= 0). Never raises.
    """
    try:
        rate = SHIFT_DRAIN_PER_S
        if on_pk:
            rate *= 1.7
        elif on_pp:
            rate *= 0.7
        try:
            stamina = float(getattr(player, "stamina", 70) or 70)
        except (TypeError, ValueError):
            stamina = 70.0
        rate *= (1.3 - stamina / 100.0)
        rate *= max(0.0, float(zone_mult or 1.0))
        return max(0.0, rate)
    except Exception:
        return 0.0


def shift_energy_drain(player, shift_seconds, on_pk=False, on_pp=False):
    """Per-shift energy cost (AdvGS fidelity of energy_drain_per_s).
    Returns energy points (>= 0). Never raises."""
    try:
        return energy_drain_per_s(player, on_pk=on_pk, on_pp=on_pp) \
            * max(0.0, float(shift_seconds or 0.0))
    except Exception:
        return 0.0


def bench_recovery_per_s(player):
    """THE shared bench-recovery decision: energy points per second of
    bench time, scaled by the stamina blend. Both engines apply it to
    benched skaters (GameSim per tick, AdvGS per shift). Never raises."""
    try:
        return BENCH_RECOVERY_PER_S * fatigue_recovery_mult(player)
    except Exception:
        return BENCH_RECOVERY_PER_S


def apply_intermission_recovery(player):
    """THE shared intermission decision: +INTERMISSION_RECOVERY x the
    stamina-blend recovery mult, capped at 100. Writes the canonical
    pool and returns the new energy. Never raises."""
    try:
        new = min(energy_ceiling(player), get_game_energy(player)
                  + INTERMISSION_RECOVERY * fatigue_recovery_mult(player))
        sync_game_energy(player, new)
        return new
    except Exception:
        return get_game_energy(player)


def energy_performance_mult(player, energy=None):
    """THE shared fatigue performance curve (both engines).

    1.0 fresh, falling linearly with drained energy to a 0.5 floor at
    empty for a league-average (resistance 70) skater; iron lungs
    (resistance 90) bottom out ~0.61, low-stamina skaters (50) hit the
    floor sooner. This is GameSim's old 0.5+0.5*energy/100 shape with
    AdvGS's resistance differentiation folded in -- replacing AdvGS's
    old 1-min(0.6, drained/resistance) curve, which at typical drained
    levels (~28) taxed shot volume to ~0.60 where GameSim's curve read
    ~0.86 for the same legs. One pool, one curve. Never raises.
    """
    try:
        e = get_game_energy(player) if energy is None else \
            max(0.0, min(100.0, float(energy)))
        resistance = max(30.0, fatigue_resistance(player))
        return max(0.5, 1.0 - 0.5 * ((100.0 - e) / 100.0)
                   * (70.0 / resistance))
    except Exception:
        return 1.0


def condition_deployment_mult(player):
    """D17 -- persistent-condition factor on deployment quantity.

    A physical fact, not a vibe: applied OUTSIDE the vibe clamp in
    _player_deployment_score. Gassed (<50): 0.85; worn (<70): 0.94;
    fresh (>=90): 1.03; good: 1.00. Playing hurt (D24 tag) costs another
    x0.90 -- the wear shows in his minutes, exactly as Muck ordered.
    Never raises.
    """
    try:
        c = get_condition(player)
        if c < GASSED_CONDITION:
            m = 0.85
        elif c < WORN_CONDITION:
            m = 0.94
        elif c >= 90.0:
            m = 1.03
        else:
            m = 1.00
        if getattr(player, "playing_hurt", False):
            m *= 0.90
        return m
    except Exception:
        return 1.0
