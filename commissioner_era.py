# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Commissioner / era mode settings for Puck Dynasty (self-contained).

Pure stdlib, no I/O, no imports from the rest of the game: this module is
the settings + validation layer a commissioner-mode UI / new-game wizard /
save file can sit on top of. Nothing here mutates its inputs; structure
helpers return new structures.

What it covers
--------------
* ``CommissionerSettings`` -- one dataclass-ish settings object (rules,
  roster, cap, schedule, expansion, relocation, era, league structure)
  with ``validate()`` returning clear, human-readable errors,
  ``to_dict()`` / ``from_dict()`` for saves/settings files, and named
  ``PRESETS``.
* Scoring eras -- ``ERA_PRESETS`` (dead-puck .. high-flying). An era is a
  multiplier that FEEDS the existing scoring slider: slider range in
  scoring_balance.py is 0.70-1.40 with 1.00 = calibrated NHL level, so
  every era multiplier lives inside that range and
  ``effective_scoring_rate()`` clamps the product back into it. Apply the
  result exactly once, the same place the slider is applied -- never as
  a second pass.
* Expansion -- protection schemes (7-3-1, 8-1, ...), protection-list
  validation (slots, no-movement clauses, exempt young pros, exposure
  minimums), auto-protection by value, the exposed pool, a greedy
  expansion draft (one player per existing team, position minimums
  repaired by least-loss swaps), and adding a team to a structure.
* Relocation -- rename/move a team with duplicate and balance checks.
* Custom league structure -- conferences/divisions/teams dict with
  balance validation (conference and division sizes) and a schedule
  feasibility check (play-everyone minimum, meetings cap, calendar
  capacity, total-games parity) plus a suggested divisional /
  conference / non-conference split of the games-per-team total.

League structure shape (teams may also be bare id strings on input;
``normalize_structure`` expands them)::

    {"conferences": [
        {"name": "East", "divisions": [
            {"name": "Atlantic", "teams": [
                {"id": "BOS", "city": "Boston", "name": "Bruins"}, ...]},
            ...]},
        ...]}

Player shape for expansion logic (dicts; only ``id`` and ``position``
are required)::

    {"id": "p1", "position": "F"|"D"|"G"|"LW"|"C"|"RW"|"LD"|"RD",
     "value": 85.0,            # any comparable number; higher = better
     "pro_years": 5,           # <= 2 => exempt from the draft
     "nmc": False,             # no-movement clause => must be protected
     "games_last_season": 70, "games_last_two_seasons": 130,
     "contract_years_remaining": 2}
"""

import copy
from dataclasses import dataclass, field, fields

__all__ = [
    "ValidationResult", "CommissionerSettings", "ProtectionRules",
    "ERA_PRESETS", "PRESETS", "OT_FORMATS", "PLAYOFF_FORMATS",
    "PROTECTION_SCHEMES", "SCORING_RATE_MIN", "SCORING_RATE_MAX",
    "clamp_scoring_rate", "era_multiplier", "get_preset",
    "normalize_structure", "structure_teams", "make_balanced_structure",
    "validate_structure", "validate_schedule_feasibility",
    "suggested_schedule_split", "add_expansion_team", "relocate_team",
    "position_group", "is_exempt", "validate_protection_list",
    "auto_protect", "expansion_pool", "run_expansion_draft",
]

# Scoring slider bounds (scoring_balance.py: 70%-140%, 100% = NHL level).
SCORING_RATE_MIN = 0.70
SCORING_RATE_MAX = 1.40

MIN_TEAMS = 4
MAX_TEAMS = 40


def clamp_scoring_rate(rate):
    """Clamp a multiplier into the scoring slider's supported range."""
    return max(SCORING_RATE_MIN, min(SCORING_RATE_MAX, float(rate)))


# --------------------------------------------------------------------------
# Validation result
# --------------------------------------------------------------------------

@dataclass
class ValidationResult:
    """Errors block use; warnings are legal-but-odd choices."""
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.errors

    def __bool__(self):
        return self.ok

    def merge(self, other, prefix=""):
        self.errors.extend(prefix + e for e in other.errors)
        self.warnings.extend(prefix + w for w in other.warnings)
        return self

    def raise_if_invalid(self):
        if self.errors:
            raise ValueError("Invalid commissioner settings:\n- "
                             + "\n- ".join(self.errors))
        return self


# --------------------------------------------------------------------------
# Scoring eras
# --------------------------------------------------------------------------

# Multiplier = where the scoring slider sits for that era (1.00 = modern
# calibrated NHL level). Ordered low -> high; QA asserts the ordering.
ERA_PRESETS = {
    "dead_puck": {
        "label": "Dead-Puck Era",
        "multiplier": 0.80,
        "description": "Late-90s clutch-and-grab: ~2.1 GPG/team, "
                       "goalies and systems rule.",
    },
    "defensive": {
        "label": "Defensive Era",
        "multiplier": 0.90,
        "description": "Structured, low-event hockey below modern scoring.",
    },
    "modern": {
        "label": "Modern NHL",
        "multiplier": 1.00,
        "description": "Calibrated baseline (~3.0 GPG/team, modern NHL).",
    },
    "open_ice": {
        "label": "Open-Ice Era",
        "multiplier": 1.12,
        "description": "Skill and speed up, scoring clearly above modern.",
    },
    "high_flying": {
        "label": "High-Flying '80s",
        "multiplier": 1.25,
        "description": "Run-and-gun: stars feast, goalies suffer.",
    },
    "custom": {
        "label": "Custom",
        "multiplier": None,  # uses CommissionerSettings.custom_scoring_multiplier
        "description": "Commissioner sets the multiplier directly.",
    },
}


def era_multiplier(era, custom=None):
    """Multiplier for an era name; 'custom' needs the custom value."""
    if era not in ERA_PRESETS:
        raise ValueError("Unknown era %r (choose from: %s)"
                         % (era, ", ".join(sorted(ERA_PRESETS))))
    mult = ERA_PRESETS[era]["multiplier"]
    if mult is None:
        if custom is None:
            raise ValueError("Era 'custom' needs custom_scoring_multiplier")
        mult = float(custom)
    return clamp_scoring_rate(mult)


# --------------------------------------------------------------------------
# Rule vocabularies
# --------------------------------------------------------------------------

OT_FORMATS = {
    "none": "No overtime (ties stand)",
    "5v5_5": "5-on-5, 5 minutes",
    "4v4_5": "4-on-4, 5 minutes",
    "3v3_5": "3-on-3, 5 minutes",
    "3v3_10": "3-on-3, 10 minutes",
    "5v5_20": "5-on-5, 20 minutes",
}

PLAYOFF_FORMATS = {
    "none": "No playoffs (regular-season champion)",
    "top_bracket": "Top N overall, single bracket",
    "conference_bracket": "Top N/2 per conference, conference brackets",
    "divisional_bracket": "Top teams per division, divisional brackets",
    "play_in": "Play-in round feeding the main bracket",
}

SERIES_LENGTHS = (1, 3, 5, 7)


# --------------------------------------------------------------------------
# League structure
# --------------------------------------------------------------------------

def normalize_structure(structure):
    """Deep-copy a structure, expanding bare team-id strings to dicts."""
    if not isinstance(structure, dict):
        raise ValueError("League structure must be a dict with "
                         "'conferences', got %r" % type(structure).__name__)
    out = {"conferences": []}
    for conf in structure.get("conferences") or []:
        conf = conf or {}
        new_conf = {"name": conf.get("name", ""), "divisions": []}
        for div in conf.get("divisions") or []:
            div = div or {}
            teams = []
            for team in div.get("teams") or []:
                if isinstance(team, str):
                    team = {"id": team, "city": "", "name": team}
                else:
                    team = dict(team or {})
                    team.setdefault("city", "")
                    team.setdefault("name", team.get("id", ""))
                teams.append(team)
            new_conf["divisions"].append(
                {"name": div.get("name", ""), "teams": teams})
        out["conferences"].append(new_conf)
    return out


def structure_teams(structure):
    """Flat [(conference, division, team_dict), ...] for a structure."""
    rows = []
    for conf in normalize_structure(structure)["conferences"]:
        for div in conf["divisions"]:
            for team in div["teams"]:
                rows.append((conf["name"], div["name"], team))
    return rows


def make_balanced_structure(num_teams, conferences=2,
                            divisions_per_conference=2, prefix="T"):
    """Evenly split ``num_teams`` placeholder teams (T01, T02, ...).

    Remainder teams go one each to the earliest divisions, so sizes
    differ by at most one -- always passes balance validation.
    """
    if conferences < 1 or divisions_per_conference < 1:
        raise ValueError("Need at least 1 conference and 1 division each")
    n_div = conferences * divisions_per_conference
    if num_teams < n_div:
        raise ValueError("%d teams cannot fill %d divisions"
                         % (num_teams, n_div))
    sizes = [num_teams // n_div + (1 if i < num_teams % n_div else 0)
             for i in range(n_div)]
    conf_names = ["East", "West", "Central", "Pacific"]
    div_names = ["Atlantic", "Metropolitan", "Central", "Pacific",
                 "North", "South", "Northeast", "Southwest"]
    structure = {"conferences": []}
    team_no = div_no = 0
    for c in range(conferences):
        conf = {"name": conf_names[c] if c < len(conf_names)
                else "Conference %d" % (c + 1), "divisions": []}
        for _ in range(divisions_per_conference):
            teams = []
            for _ in range(sizes[div_no]):
                team_no += 1
                tid = "%s%02d" % (prefix, team_no)
                teams.append({"id": tid, "city": "City %d" % team_no,
                              "name": "Team %s" % tid})
            conf["divisions"].append({
                "name": div_names[div_no] if div_no < len(div_names)
                        else "Division %d" % (div_no + 1),
                "teams": teams})
            div_no += 1
        structure["conferences"].append(conf)
    return structure


def validate_structure(structure, allow_imbalance=False):
    """Balance/shape validation for a custom league structure.

    Imbalance (conference sizes differing by >1, division sizes within a
    conference differing by >1) is an error unless ``allow_imbalance``
    downgrades it to a warning -- a commissioner may want it, but never
    by accident.
    """
    result = ValidationResult()
    try:
        structure = normalize_structure(structure)
    except ValueError as exc:
        result.errors.append(str(exc))
        return result
    confs = structure["conferences"]
    if not confs:
        result.errors.append("League structure has no conferences")
        return result
    if len(confs) > 4:
        result.errors.append("Too many conferences: %d (max 4)" % len(confs))

    def imbalance(msg):
        (result.warnings if allow_imbalance else result.errors).append(msg)

    seen_conf, seen_div, seen_ids, seen_names = set(), set(), set(), set()
    conf_sizes, all_div_sizes = [], []
    total = 0
    for conf in confs:
        cname = (conf["name"] or "").strip()
        if not cname:
            result.errors.append("A conference has no name")
        elif cname.lower() in seen_conf:
            result.errors.append("Duplicate conference name %r" % cname)
        seen_conf.add(cname.lower())
        if not conf["divisions"]:
            result.errors.append("Conference %r has no divisions" % cname)
        div_sizes = []
        for div in conf["divisions"]:
            dname = (div["name"] or "").strip()
            if not dname:
                result.errors.append(
                    "A division in conference %r has no name" % cname)
            elif dname.lower() in seen_div:
                result.errors.append("Duplicate division name %r" % dname)
            seen_div.add(dname.lower())
            if len(div["teams"]) < 2:
                result.errors.append(
                    "Division %r has %d team(s); a division needs at "
                    "least 2" % (dname, len(div["teams"])))
            div_sizes.append(len(div["teams"]))
            all_div_sizes.append(len(div["teams"]))
            for team in div["teams"]:
                total += 1
                tid = str(team.get("id") or "").strip()
                if not tid:
                    result.errors.append(
                        "A team in division %r has no id" % dname)
                elif tid.upper() in seen_ids:
                    result.errors.append("Duplicate team id %r" % tid)
                seen_ids.add(tid.upper())
                full = ("%s %s" % (team.get("city", ""),
                                   team.get("name", ""))).strip().lower()
                if full and full in seen_names:
                    result.errors.append("Duplicate team name %r" % full)
                seen_names.add(full)
        conf_sizes.append(sum(div_sizes))
        if div_sizes and max(div_sizes) - min(div_sizes) > 1:
            imbalance("Divisions in conference %r are unbalanced: sizes "
                      "%s differ by more than 1" % (cname, div_sizes))
    if len(conf_sizes) > 1 and max(conf_sizes) - min(conf_sizes) > 1:
        imbalance("Conferences are unbalanced: sizes %s differ by more "
                  "than 1" % conf_sizes)
    if all_div_sizes and max(all_div_sizes) - min(all_div_sizes) > 2:
        imbalance("Division sizes league-wide are unbalanced: %s"
                  % all_div_sizes)
    if total < MIN_TEAMS:
        result.errors.append("League has %d teams; minimum is %d"
                             % (total, MIN_TEAMS))
    if total > MAX_TEAMS:
        result.errors.append("League has %d teams; maximum is %d"
                             % (total, MAX_TEAMS))
    if total % 2 == 1:
        result.warnings.append(
            "Odd team count (%d): one team sits out every round and "
            "home/away splits cannot be perfectly even" % total)
    return result


def validate_schedule_feasibility(structure, games_per_team,
                                  season_weeks=26, max_games_per_week=4,
                                  require_play_everyone=True,
                                  max_meetings_per_opponent=6):
    """Can a sane schedule exist for this structure + games total?

    Checks the hard constraints only (not a full fixture generator):
    play-everyone minimum, per-opponent meetings ceiling, calendar
    capacity, and total team-games parity (every game has two teams).
    """
    result = ValidationResult()
    rows = structure_teams(structure)
    teams = len(rows)
    if teams < 2:
        result.errors.append("Schedule needs at least 2 teams, got %d"
                             % teams)
        return result
    if games_per_team < 1:
        result.errors.append("games_per_team must be positive, got %r"
                             % (games_per_team,))
        return result
    if require_play_everyone and games_per_team < teams - 1:
        result.errors.append(
            "%d games per team cannot cover playing all %d opponents "
            "at least once (need at least %d)"
            % (games_per_team, teams - 1, teams - 1))
    ceiling = (teams - 1) * max_meetings_per_opponent
    if games_per_team > ceiling:
        result.errors.append(
            "%d games per team means averaging over %d meetings with "
            "every opponent (max feasible here is %d)"
            % (games_per_team, max_meetings_per_opponent, ceiling))
    if (teams * games_per_team) % 2 != 0:
        result.errors.append(
            "%d teams x %d games = %d team-games, which is odd; every "
            "game accounts for 2 team-games, so this total is "
            "impossible" % (teams, games_per_team, teams * games_per_team))
    capacity = season_weeks * max_games_per_week
    if games_per_team > capacity:
        result.errors.append(
            "%d games do not fit in %d weeks at %d games/week "
            "(capacity %d)" % (games_per_team, season_weeks,
                               max_games_per_week, capacity))
    if games_per_team % 2 == 1:
        result.warnings.append(
            "Odd games-per-team (%d): home/away split will be %d/%d"
            % (games_per_team, games_per_team // 2 + 1,
               games_per_team // 2))
    return result


def suggested_schedule_split(structure, games_per_team):
    """Split games_per_team into divisional/conference/other buckets.

    Representative-team averages (exact for balanced structures): one
    game against everyone first, the remainder weighted toward division
    rivals (3:2:1). Buckets always sum to ``games_per_team``.
    """
    structure = normalize_structure(structure)
    conf_sizes, div_sizes = [], []
    for conf in structure["conferences"]:
        conf_sizes.append(sum(len(d["teams"]) for d in conf["divisions"]))
        div_sizes.extend(len(d["teams"]) for d in conf["divisions"])
    total = sum(conf_sizes)
    if total < 2:
        raise ValueError("Need at least 2 teams for a schedule split")
    avg_div_opp = max(0.0, sum(div_sizes) / len(div_sizes) - 1)
    avg_conf_opp = max(0.0, sum(conf_sizes) / len(conf_sizes) - 1
                       - avg_div_opp)
    avg_other_opp = max(0.0, total - 1 - avg_div_opp - avg_conf_opp)
    buckets = {"divisional": avg_div_opp, "conference": avg_conf_opp,
               "non_conference": avg_other_opp}
    weights = {"divisional": 3.0, "conference": 2.0, "non_conference": 1.0}
    remaining = games_per_team - (total - 1)
    if remaining < 0:  # fewer games than opponents: scale the base down
        scale = games_per_team / float(total - 1)
        raw = {k: v * scale for k, v in buckets.items()}
    else:
        raw = dict(buckets)
        denom = sum(weights[k] * buckets[k] for k in buckets) or 1.0
        for k in buckets:
            if buckets[k] > 0:
                raw[k] += remaining * weights[k] * buckets[k] / denom
    split = {k: int(round(v)) for k, v in raw.items()}
    # Fix rounding drift on the largest bucket so the sum is exact.
    drift = games_per_team - sum(split.values())
    largest = max(split, key=lambda k: split[k])
    split[largest] += drift
    return split


def _find_division(structure, conference, division):
    for conf in structure["conferences"]:
        if conf["name"].lower() == str(conference).lower():
            for div in conf["divisions"]:
                if div["name"].lower() == str(division).lower():
                    return conf, div
    return None, None


def add_expansion_team(structure, team, conference, division,
                       max_teams=MAX_TEAMS, allow_imbalance=False):
    """Add an expansion team. Returns (new_structure|None, result).

    Rejected (None + errors) on duplicate id/name, unknown
    conference/division, exceeding ``max_teams``, or a resulting
    imbalance -- expand into the smallest division, or pass
    ``allow_imbalance=True`` to accept it knowingly.
    """
    structure = normalize_structure(structure)
    result = ValidationResult()
    if isinstance(team, str):
        team = {"id": team, "city": "", "name": team}
    team = dict(team or {})
    if not str(team.get("id") or "").strip():
        result.errors.append("Expansion team needs an id")
        return None, result
    team.setdefault("city", "")
    team.setdefault("name", team["id"])
    conf, div = _find_division(structure, conference, division)
    if div is None:
        result.errors.append("No division %r in conference %r"
                             % (division, conference))
        return None, result
    if len(structure_teams(structure)) + 1 > max_teams:
        result.errors.append(
            "Expansion to %d teams exceeds the league maximum of %d"
            % (len(structure_teams(structure)) + 1, max_teams))
        return None, result
    div["teams"].append(team)
    result.merge(validate_structure(structure,
                                    allow_imbalance=allow_imbalance))
    if not result.ok:
        return None, result
    return structure, result


def relocate_team(structure, team_id, new_city, new_name=None,
                  new_id=None, to_conference=None, to_division=None,
                  allow_imbalance=False):
    """Relocate/rename a team. Returns (new_structure|None, result).

    Identity (id) is kept unless ``new_id`` is given, so history and
    rosters can follow the franchise. Moving divisions is optional and
    balance-checked like expansion.
    """
    structure = normalize_structure(structure)
    result = ValidationResult()
    if not str(new_city or "").strip():
        result.errors.append("Relocation needs a new city")
        return None, result
    found = None
    for conf in structure["conferences"]:
        for div in conf["divisions"]:
            for team in div["teams"]:
                if str(team.get("id", "")).upper() == str(team_id).upper():
                    found = (conf, div, team)
    if found is None:
        result.errors.append("No team with id %r to relocate" % (team_id,))
        return None, result
    conf, div, team = found
    team["city"] = new_city
    if new_name:
        team["name"] = new_name
    if new_id:
        team["id"] = new_id
    if to_division or to_conference:
        dest_conf, dest_div = _find_division(
            structure, to_conference or conf["name"],
            to_division or div["name"])
        if dest_div is None:
            result.errors.append("No division %r in conference %r"
                                 % (to_division, to_conference))
            return None, result
        if dest_div is not div:
            div["teams"].remove(team)
            dest_div["teams"].append(team)
    result.merge(validate_structure(structure,
                                    allow_imbalance=allow_imbalance))
    if not result.ok:
        return None, result
    return structure, result


# --------------------------------------------------------------------------
# Expansion draft protection
# --------------------------------------------------------------------------

_POSITION_GROUPS = {"F": "F", "LW": "F", "C": "F", "RW": "F", "W": "F",
                    "D": "D", "LD": "D", "RD": "D", "G": "G"}


def position_group(position):
    group = _POSITION_GROUPS.get(str(position or "").strip().upper())
    if group is None:
        raise ValueError("Unknown position %r (use F/D/G or LW/C/RW/LD/RD)"
                         % (position,))
    return group


@dataclass
class ProtectionRules:
    """One scheme: either split slots (forwards/defence) or pooled
    skater slots (the 8-1 scheme), plus goalie slots. ``skaters=None``
    means split slots; otherwise forwards/defence are ignored."""
    forwards: int = 7
    defence: int = 3
    goalies: int = 1
    skaters: object = None       # int for pooled schemes like 8-1
    exempt_pro_years: int = 2    # first/second-year pros are exempt
    min_exposed_forwards: int = 2   # meeting the games threshold
    min_exposed_defence: int = 1
    min_exposed_goalies: int = 1    # under contract / RFA
    exposure_games_last_season: int = 40
    exposure_games_last_two: int = 70

    def validate(self):
        result = ValidationResult()
        for name in ("forwards", "defence", "goalies"):
            if getattr(self, name) < 0:
                result.errors.append("Protection slots for %s cannot be "
                                     "negative" % name)
        if self.skaters is not None and self.skaters < 1:
            result.errors.append("Pooled skater protection slots must "
                                 "be at least 1")
        if self.goalies < 1:
            result.errors.append("Teams must be able to protect at "
                                 "least 1 goalie")
        total = self.total_slots()
        if total < 3 or total > 20:
            result.errors.append("Total protection slots %d outside "
                                 "sane range 3-20" % total)
        if not 0 <= self.exempt_pro_years <= 4:
            result.errors.append("exempt_pro_years %r outside 0-4"
                                 % (self.exempt_pro_years,))
        return result

    def total_slots(self):
        if self.skaters is not None:
            return self.skaters + self.goalies
        return self.forwards + self.defence + self.goalies

    def slot_limit(self, group):
        if group == "G":
            return self.goalies
        if self.skaters is not None:
            return self.skaters  # pooled F+D, checked jointly
        return self.forwards if group == "F" else self.defence

    def to_dict(self):
        return {k: getattr(self, k) for k in (
            "forwards", "defence", "goalies", "skaters",
            "exempt_pro_years", "min_exposed_forwards",
            "min_exposed_defence", "min_exposed_goalies",
            "exposure_games_last_season", "exposure_games_last_two")}

    @classmethod
    def from_dict(cls, data):
        data = dict(data or {})
        known = set(cls().to_dict())
        unknown = sorted(set(data) - known)
        if unknown:
            raise ValueError("Unknown protection-rule keys: %s"
                             % ", ".join(unknown))
        return cls(**data)


PROTECTION_SCHEMES = {
    "7-3-1": ProtectionRules(forwards=7, defence=3, goalies=1),
    "8-1": ProtectionRules(skaters=8, goalies=1),
    "5-3-1": ProtectionRules(forwards=5, defence=3, goalies=1),
    "9-5-2": ProtectionRules(forwards=9, defence=5, goalies=2),
}


def _rules(scheme_or_rules):
    if isinstance(scheme_or_rules, ProtectionRules):
        return scheme_or_rules
    try:
        return PROTECTION_SCHEMES[scheme_or_rules]
    except (KeyError, TypeError):
        raise ValueError("Unknown protection scheme %r (choose from: %s)"
                         % (scheme_or_rules,
                            ", ".join(sorted(PROTECTION_SCHEMES))))


def is_exempt(player, rules="7-3-1"):
    """First/second-year pros (and unsigned prospects) are exempt."""
    rules = _rules(rules)
    return int(player.get("pro_years", 99)) <= rules.exempt_pro_years


def _meets_exposure_games(player, rules):
    return (int(player.get("games_last_season", 0))
            >= rules.exposure_games_last_season
            or int(player.get("games_last_two_seasons", 0))
            >= rules.exposure_games_last_two)


def validate_protection_list(roster, protected_ids, scheme="7-3-1"):
    """Check one team's protection list against the scheme.

    Errors: unknown/duplicate ids, protecting an exempt player (wastes
    a slot), leaving a no-movement-clause player exposed, exceeding a
    slot limit, or failing the exposure minimums (enough real NHL
    skaters and a contracted goalie must be left available).
    Under-protecting is legal but warned about.
    """
    rules = _rules(scheme)
    result = rules.validate()
    by_id = {}
    for player in roster:
        pid = player.get("id")
        if pid in by_id:
            result.errors.append("Duplicate player id %r on roster" % (pid,))
        by_id[pid] = player
    protected = list(protected_ids or [])
    if len(set(protected)) != len(protected):
        result.errors.append("Protection list contains duplicate ids")
    counts = {"F": 0, "D": 0, "G": 0}
    for pid in protected:
        player = by_id.get(pid)
        if player is None:
            result.errors.append("Protected player %r is not on the "
                                 "roster" % (pid,))
            continue
        if is_exempt(player, rules):
            result.errors.append(
                "Player %r is exempt (<=%d pro years) and cannot "
                "consume a protection slot" % (pid, rules.exempt_pro_years))
            continue
        counts[position_group(player.get("position"))] += 1
    if rules.skaters is not None:
        if counts["F"] + counts["D"] > rules.skaters:
            result.errors.append(
                "Protected %d skaters; scheme allows %d"
                % (counts["F"] + counts["D"], rules.skaters))
    else:
        if counts["F"] > rules.forwards:
            result.errors.append("Protected %d forwards; scheme allows %d"
                                 % (counts["F"], rules.forwards))
        if counts["D"] > rules.defence:
            result.errors.append("Protected %d defencemen; scheme "
                                 "allows %d" % (counts["D"], rules.defence))
    if counts["G"] > rules.goalies:
        result.errors.append("Protected %d goalies; scheme allows %d"
                             % (counts["G"], rules.goalies))
    protected_set = set(protected)
    exposed = [p for p in roster
               if p.get("id") not in protected_set
               and not is_exempt(p, rules)]
    for player in roster:
        if player.get("nmc") and not is_exempt(player, rules) \
                and player.get("id") not in protected_set:
            result.errors.append(
                "Player %r has a no-movement clause and must be "
                "protected (or waive it)" % (player.get("id"),))
    exp_f = sum(1 for p in exposed
                if position_group(p.get("position")) == "F"
                and _meets_exposure_games(p, rules))
    exp_d = sum(1 for p in exposed
                if position_group(p.get("position")) == "D"
                and _meets_exposure_games(p, rules))
    exp_g = sum(1 for p in exposed
                if position_group(p.get("position")) == "G"
                and int(p.get("contract_years_remaining", 0)) >= 1)
    if exp_f < rules.min_exposed_forwards:
        result.errors.append(
            "Only %d exposed forward(s) meet the %d/%d-game exposure "
            "threshold; %d required" % (exp_f,
                                        rules.exposure_games_last_season,
                                        rules.exposure_games_last_two,
                                        rules.min_exposed_forwards))
    if exp_d < rules.min_exposed_defence:
        result.errors.append(
            "Only %d exposed defenceman/men meet the exposure "
            "threshold; %d required" % (exp_d, rules.min_exposed_defence))
    if exp_g < rules.min_exposed_goalies:
        result.errors.append(
            "Only %d exposed goalie(s) under contract; %d required"
            % (exp_g, rules.min_exposed_goalies))
    used = sum(counts.values())
    if used < rules.total_slots():
        result.warnings.append(
            "Using %d of %d protection slots; the rest are wasted"
            % (used, rules.total_slots()))
    return result


def auto_protect(roster, scheme="7-3-1"):
    """Pick a protection list by value (NMCs first, exempt skipped).

    Returns (protected_ids, result). Errors if NMCs alone exceed a
    slot limit -- that team needs waivers/trades, not a list.
    """
    rules = _rules(scheme)
    result = rules.validate()
    eligible = [p for p in roster if not is_exempt(p, rules)]
    eligible.sort(key=lambda p: (-bool(p.get("nmc")),
                                 -float(p.get("value", 0)),
                                 str(p.get("id"))))
    if rules.skaters is not None:
        buckets = {"S": rules.skaters, "G": rules.goalies}
        key = lambda p: "G" if position_group(p["position"]) == "G" else "S"
    else:
        buckets = {"F": rules.forwards, "D": rules.defence,
                   "G": rules.goalies}
        key = lambda p: position_group(p["position"])
    protected, used = [], dict.fromkeys(buckets, 0)
    for player in eligible:
        bucket = key(player)
        if used[bucket] < buckets[bucket]:
            protected.append(player["id"])
            used[bucket] += 1
        elif player.get("nmc"):
            result.errors.append(
                "No-movement-clause player %r does not fit the "
                "protection slots" % (player.get("id"),))

    # Exposure repair: greedy-by-value can protect every qualifying
    # veteran and leave only exempt kids exposed, which is illegal
    # (Vegas rules require real NHLers available). Swap the cheapest
    # protected qualifier out for the best non-qualifier in the same
    # bucket, or waste the slot when no swap candidate exists. If the
    # roster simply has no qualifiers to expose, validation reports
    # it honestly -- auto-protect cannot invent veterans.
    def _qualifies(player):
        group = position_group(player["position"])
        if group == "G":
            return int(player.get("contract_years_remaining", 0)) >= 1
        return _meets_exposure_games(player, rules)

    minimums = {"F": rules.min_exposed_forwards,
                "D": rules.min_exposed_defence,
                "G": rules.min_exposed_goalies}
    by_id = {p["id"]: p for p in eligible}
    for _ in range(24):
        protected_set = set(protected)
        exposed = [p for p in eligible if p["id"] not in protected_set]
        deficient = [g for g in ("F", "D", "G")
                     if sum(1 for p in exposed
                            if position_group(p["position"]) == g
                            and _qualifies(p)) < minimums[g]]
        if not deficient:
            break
        group = deficient[0]
        candidates = [by_id[pid] for pid in protected
                      if position_group(by_id[pid]["position"]) == group
                      and _qualifies(by_id[pid])
                      and not by_id[pid].get("nmc")]
        if not candidates:
            break
        out_player = min(candidates,
                         key=lambda p: float(p.get("value", 0)))
        swaps = [p for p in exposed
                 if key(p) == key(out_player) and not _qualifies(p)]
        protected.remove(out_player["id"])
        if swaps:
            in_player = max(swaps, key=lambda p: float(p.get("value", 0)))
            protected.append(in_player["id"])
    return protected, result


def expansion_pool(rosters_by_team, protections_by_team, scheme="7-3-1"):
    """Exposed, draft-eligible players: {team_id: [player, ...]}.

    Validates every protection list first; raises ValueError listing
    all problems rather than drafting from an illegal pool.
    """
    rules = _rules(scheme)
    problems = []
    pool = {}
    for team_id, roster in rosters_by_team.items():
        protected = protections_by_team.get(team_id)
        if protected is None:
            problems.append("%s: no protection list submitted" % team_id)
            continue
        check = validate_protection_list(roster, protected, rules)
        problems.extend("%s: %s" % (team_id, e) for e in check.errors)
        protected_set = set(protected)
        pool[team_id] = [p for p in roster
                         if p.get("id") not in protected_set
                         and not is_exempt(p, rules)]
    if problems:
        raise ValueError("Illegal expansion pool:\n- "
                         + "\n- ".join(problems))
    return pool


def run_expansion_draft(pool, num_expansion_teams=1,
                        min_forwards=14, min_defence=9, min_goalies=3):
    """Greedy expansion draft from an ``expansion_pool`` dict.

    Each expansion team takes exactly one player from each existing
    team (so with 2 expansion teams a club can lose 2 players, one to
    each). Picks start as best-available per team, then least-loss
    swaps repair the position minimums (Vegas rules: 14F/9D/3G).
    Minimums scale down if the pool is smaller than they assume.
    Returns [{"team": ..., "player": ...}, ...] per expansion team,
    in a list of lists. Deterministic for equal values (id order).
    """
    if num_expansion_teams < 1:
        raise ValueError("num_expansion_teams must be at least 1")
    available = {team: sorted(players,
                              key=lambda p: (-float(p.get("value", 0)),
                                             str(p.get("id"))))
                 for team, players in pool.items()}
    drafts = []
    for _ in range(num_expansion_teams):
        picks = {}  # existing team -> player
        for team, players in available.items():
            if players:
                picks[team] = players[0]
        scale = min(1.0, len(picks) / 30.0) if picks else 0.0
        minimums = {"F": int(min_forwards * scale),
                    "D": int(min_defence * scale),
                    "G": int(min_goalies * scale)}

        def counts():
            c = {"F": 0, "D": 0, "G": 0}
            for p in picks.values():
                c[position_group(p["position"])] += 1
            return c

        for group in ("G", "D", "F"):
            while counts()[group] < minimums[group]:
                best = None  # (value loss, team, replacement)
                current = counts()
                for team, picked in picks.items():
                    picked_group = position_group(picked["position"])
                    if picked_group == group:
                        continue
                    if current[picked_group] <= minimums[picked_group]:
                        continue  # swapping would break another minimum
                    for cand in available[team]:
                        if position_group(cand["position"]) == group:
                            loss = (float(picked.get("value", 0))
                                    - float(cand.get("value", 0)))
                            if best is None or loss < best[0]:
                                best = (loss, team, cand)
                            break
                if best is None:
                    break  # pool cannot satisfy the minimum; take what exists
                picks[best[1]] = best[2]
        draft = [{"team": team, "player": picks[team]}
                 for team in sorted(picks)]
        drafts.append(draft)
        for team, player in picks.items():
            available[team] = [p for p in available[team]
                               if p.get("id") != player.get("id")]
    return drafts


# --------------------------------------------------------------------------
# Commissioner settings
# --------------------------------------------------------------------------

def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


@dataclass
class CommissionerSettings:
    """All commissioner/era knobs for one league. Defaults = modern NHL."""
    # Era / scoring
    era: str = "modern"
    custom_scoring_multiplier: object = None  # float, era == "custom" only
    # Rules
    ot_format: str = "3v3_5"
    shootout: bool = True
    loser_point: bool = True
    playoff_format: str = "divisional_bracket"
    playoff_teams: int = 16
    playoff_series_best_of: int = 7
    # Roster / cap
    roster_size: int = 23
    dressed_skaters: int = 18
    dressed_goalies: int = 2
    cap_enabled: bool = True
    salary_cap_millions: object = 104.0   # the live default, when cap_enabled
    cap_floor_ratio: float = 0.75        # floor = ratio * cap
    # Schedule
    games_per_team: int = 82
    season_weeks: int = 26
    max_games_per_week: int = 4
    # Small leagues meet constantly (Original Six: 14x per opponent);
    # big leagues rarely pass 4-6. Schedule feasibility ceiling.
    max_meetings_per_opponent: int = 6
    # Commissioner powers
    expansion_enabled: bool = True
    max_teams: int = MAX_TEAMS
    protection_scheme: str = "7-3-1"
    relocation_enabled: bool = True
    allow_imbalance: bool = False
    # Structure (dict as documented, or None = not yet designed)
    league_structure: object = None

    # -- derived values --------------------------------------------------
    def scoring_multiplier(self):
        """Era multiplier feeding the scoring slider (clamped to range)."""
        return era_multiplier(self.era, self.custom_scoring_multiplier)

    def effective_scoring_rate(self, user_slider=1.0):
        """Era x user slider, clamped to the slider's 0.70-1.40 range.

        This is the single number to hand the sim engines in place of
        the plain slider value.
        """
        return clamp_scoring_rate(self.scoring_multiplier()
                                  * float(user_slider))

    @property
    def cap_floor_millions(self):
        if not self.cap_enabled or self.salary_cap_millions is None:
            return None
        return round(float(self.salary_cap_millions)
                     * float(self.cap_floor_ratio), 3)

    def team_count(self):
        if not self.league_structure:
            return None
        return len(structure_teams(self.league_structure))

    # -- validation ------------------------------------------------------
    def validate(self):
        r = ValidationResult()
        # Era
        if self.era not in ERA_PRESETS:
            r.errors.append("Unknown era %r (choose from: %s)"
                            % (self.era, ", ".join(sorted(ERA_PRESETS))))
        elif self.era == "custom":
            if self.custom_scoring_multiplier is None:
                r.errors.append("Era 'custom' requires "
                                "custom_scoring_multiplier")
            elif not (SCORING_RATE_MIN
                      <= float(self.custom_scoring_multiplier)
                      <= SCORING_RATE_MAX):
                r.errors.append(
                    "custom_scoring_multiplier %s outside scoring "
                    "slider range %.2f-%.2f"
                    % (self.custom_scoring_multiplier,
                       SCORING_RATE_MIN, SCORING_RATE_MAX))
        elif self.custom_scoring_multiplier is not None:
            r.warnings.append("custom_scoring_multiplier is set but era "
                              "is %r; it will be ignored" % self.era)
        # Rules
        if self.ot_format not in OT_FORMATS:
            r.errors.append("Unknown ot_format %r (choose from: %s)"
                            % (self.ot_format,
                               ", ".join(sorted(OT_FORMATS))))
        if self.shootout and self.ot_format == "none":
            r.errors.append("Shootout requires an overtime format "
                            "(ot_format is 'none')")
        if self.loser_point and self.ot_format == "none" \
                and not self.shootout:
            r.errors.append("Loser point requires overtime or a "
                            "shootout; with ties standing there is no "
                            "overtime loser")
        if self.playoff_format not in PLAYOFF_FORMATS:
            r.errors.append("Unknown playoff_format %r (choose from: %s)"
                            % (self.playoff_format,
                               ", ".join(sorted(PLAYOFF_FORMATS))))
        if self.playoff_series_best_of not in SERIES_LENGTHS:
            r.errors.append("playoff_series_best_of must be one of %s, "
                            "got %r" % (SERIES_LENGTHS,
                                        self.playoff_series_best_of))
        # Roster
        if not 18 <= self.roster_size <= 30:
            r.errors.append("roster_size %r outside 18-30"
                            % (self.roster_size,))
        if not 15 <= self.dressed_skaters <= 22:
            r.errors.append("dressed_skaters %r outside 15-22"
                            % (self.dressed_skaters,))
        if not 1 <= self.dressed_goalies <= 3:
            r.errors.append("dressed_goalies %r outside 1-3"
                            % (self.dressed_goalies,))
        dressed = self.dressed_skaters + self.dressed_goalies
        if dressed > self.roster_size:
            r.errors.append("Dressed players (%d skaters + %d goalies) "
                            "exceed roster_size %d"
                            % (self.dressed_skaters, self.dressed_goalies,
                               self.roster_size))
        elif self.roster_size - dressed > 8:
            r.warnings.append("%d healthy scratches is a lot; check "
                              "roster_size vs dressed counts"
                              % (self.roster_size - dressed))
        # Cap
        if self.cap_enabled:
            if self.salary_cap_millions is None:
                r.errors.append("Cap is enabled but "
                                "salary_cap_millions is not set")
            elif not 20.0 <= float(self.salary_cap_millions) <= 300.0:
                r.errors.append("salary_cap_millions %s outside "
                                "20-300" % (self.salary_cap_millions,))
            if not 0.5 <= float(self.cap_floor_ratio) <= 0.95:
                r.errors.append("cap_floor_ratio %s outside 0.50-0.95 "
                                "(floor must sit below the cap)"
                                % (self.cap_floor_ratio,))
        elif self.salary_cap_millions is not None:
            r.warnings.append("Cap is disabled; salary_cap_millions "
                              "will be ignored")
        # Schedule
        if not 10 <= self.games_per_team <= 100:
            r.errors.append("games_per_team %r outside 10-100"
                            % (self.games_per_team,))
        if not 10 <= self.season_weeks <= 40:
            r.errors.append("season_weeks %r outside 10-40"
                            % (self.season_weeks,))
        if not 1 <= self.max_games_per_week <= 7:
            r.errors.append("max_games_per_week %r outside 1-7"
                            % (self.max_games_per_week,))
        if not 1 <= self.max_meetings_per_opponent <= 20:
            r.errors.append("max_meetings_per_opponent %r outside 1-20"
                            % (self.max_meetings_per_opponent,))
        # Commissioner powers
        if not MIN_TEAMS <= self.max_teams <= MAX_TEAMS:
            r.errors.append("max_teams %r outside %d-%d"
                            % (self.max_teams, MIN_TEAMS, MAX_TEAMS))
        if self.expansion_enabled:
            if self.protection_scheme not in PROTECTION_SCHEMES:
                r.errors.append(
                    "Unknown protection_scheme %r (choose from: %s)"
                    % (self.protection_scheme,
                       ", ".join(sorted(PROTECTION_SCHEMES))))
            else:
                r.merge(PROTECTION_SCHEMES[self.protection_scheme]
                        .validate(), prefix="Protection scheme: ")
        # Structure-dependent checks
        if self.league_structure:
            r.merge(validate_structure(
                self.league_structure,
                allow_imbalance=self.allow_imbalance),
                prefix="League structure: ")
            teams = self.team_count()
            if teams is not None:
                if teams > self.max_teams:
                    r.errors.append("League has %d teams but max_teams "
                                    "is %d" % (teams, self.max_teams))
                r.merge(validate_schedule_feasibility(
                    self.league_structure, self.games_per_team,
                    self.season_weeks, self.max_games_per_week,
                    max_meetings_per_opponent
                    =self.max_meetings_per_opponent),
                    prefix="Schedule: ")
                r.merge(self._validate_playoffs(teams),
                        prefix="Playoffs: ")
        else:
            r.merge(self._validate_playoffs(None), prefix="Playoffs: ")
        return r

    def _validate_playoffs(self, teams):
        r = ValidationResult()
        fmt, n = self.playoff_format, self.playoff_teams
        if fmt == "none":
            if n != 0:
                r.errors.append("playoff_format 'none' needs "
                                "playoff_teams 0, got %d" % n)
            return r
        if n < 2:
            r.errors.append("playoff_teams %d is too few for format %r"
                            % (n, fmt))
            return r
        if teams is not None and n > teams:
            r.errors.append("%d playoff teams but the league only has "
                            "%d teams" % (n, teams))
        structure = (normalize_structure(self.league_structure)
                     if self.league_structure else None)
        n_conf = len(structure["conferences"]) if structure else None
        n_div = (sum(len(c["divisions"]) for c in structure["conferences"])
                 if structure else None)

        def power_of_two(x):
            return x >= 2 and (x & (x - 1)) == 0

        if fmt == "top_bracket" and not power_of_two(n):
            r.errors.append("top_bracket needs a power-of-two field "
                            "(4/8/16/32), got %d" % n)
        elif fmt == "conference_bracket":
            if n_conf is not None and n_conf < 2:
                r.errors.append("conference_bracket needs at least 2 "
                                "conferences, structure has %d" % n_conf)
            elif n_conf and (n % n_conf or not power_of_two(n // n_conf)):
                r.errors.append(
                    "conference_bracket needs a power-of-two field per "
                    "conference; %d teams over %d conferences does not "
                    "split evenly" % (n, n_conf))
            elif not n_conf and (n % 2 or not power_of_two(n // 2)):
                r.errors.append("conference_bracket needs twice a "
                                "power of two (8/16/32), got %d" % n)
        elif fmt == "divisional_bracket":
            if n_div is not None and n_div < 2:
                r.errors.append("divisional_bracket needs at least 2 "
                                "divisions, structure has %d" % n_div)
            elif n_div and (n % n_div or not power_of_two(n // n_div)):
                r.errors.append(
                    "divisional_bracket needs a power-of-two field per "
                    "division; %d teams over %d divisions does not "
                    "split evenly" % (n, n_div))
        elif fmt == "play_in":
            if n < 6 or n % 2:
                r.errors.append("play_in needs an even field of at "
                                "least 6 (bracket + play-in teams), "
                                "got %d" % n)
        return r

    def is_valid(self):
        return self.validate().ok

    # -- serialization ---------------------------------------------------
    _FIELDS = ("era", "custom_scoring_multiplier", "ot_format",
               "shootout", "loser_point", "playoff_format",
               "playoff_teams", "playoff_series_best_of", "roster_size",
               "dressed_skaters", "dressed_goalies", "cap_enabled",
               "salary_cap_millions", "cap_floor_ratio",
               "games_per_team", "season_weeks", "max_games_per_week",
               "max_meetings_per_opponent",
               "expansion_enabled", "max_teams", "protection_scheme",
               "relocation_enabled", "allow_imbalance", "league_structure")

    def to_dict(self):
        data = {k: copy.deepcopy(getattr(self, k)) for k in self._FIELDS}
        data["version"] = 1
        return data

    @classmethod
    def from_dict(cls, data, validate=True):
        """Build from a saved dict. Missing keys take modern defaults
        (old saves), unknown keys are an error (typos must not silently
        change league rules)."""
        if not isinstance(data, dict):
            raise ValueError("Commissioner settings must be a dict, got "
                             "%r" % type(data).__name__)
        data = dict(data)
        data.pop("version", None)
        unknown = sorted(set(data) - set(cls._FIELDS))
        if unknown:
            raise ValueError("Unknown commissioner setting keys: %s"
                             % ", ".join(unknown))
        for key, default in ((f.name, f.default) for f in fields(cls)
                             if f.name in data):
            value = data[key]
            if key in ("custom_scoring_multiplier", "salary_cap_millions"):
                ok = value is None or _is_number(value)
            elif isinstance(default, bool) or isinstance(default, str):
                ok = isinstance(value, type(default))
            elif default is not None:
                ok = _is_number(value)
            else:
                ok = True
            if not ok:
                raise ValueError("Commissioner setting %s cannot be %r"
                                 % (key, value))
        settings = cls(**{k: copy.deepcopy(v) for k, v in data.items()})
        if validate:
            settings.validate().raise_if_invalid()
        return settings


# --------------------------------------------------------------------------
# Commissioner presets
# --------------------------------------------------------------------------

def _preset(**overrides):
    settings = CommissionerSettings(**overrides)
    return settings


PRESETS = {
    "modern_nhl": _preset(
        league_structure=make_balanced_structure(32, 2, 2)),
    "dead_puck_era": _preset(
        era="dead_puck", ot_format="4v4_5", shootout=False,
        playoff_format="conference_bracket", playoff_teams=16,
        salary_cap_millions=None, cap_enabled=False,
        league_structure=make_balanced_structure(28, 2, 2)),
    "high_flying_80s": _preset(
        era="high_flying", ot_format="5v5_5", shootout=False,
        loser_point=False, playoff_format="divisional_bracket",
        playoff_teams=16, cap_enabled=False,
        salary_cap_millions=None, roster_size=24,
        league_structure=make_balanced_structure(24, 2, 2)),
    "original_six": _preset(
        era="defensive", ot_format="none", shootout=False,
        loser_point=False, playoff_format="top_bracket",
        playoff_teams=4, playoff_series_best_of=7,
        cap_enabled=False, salary_cap_millions=None,
        roster_size=20, dressed_skaters=16, dressed_goalies=2,
        games_per_team=70, max_meetings_per_opponent=14,
        expansion_enabled=False,
        league_structure=make_balanced_structure(6, 1, 1)),
    "no_cap_wild_west": _preset(
        cap_enabled=False, salary_cap_millions=None,
        protection_scheme="5-3-1",
        league_structure=make_balanced_structure(32, 2, 2)),
    "small_league": _preset(
        playoff_format="conference_bracket", playoff_teams=8,
        games_per_team=56, season_weeks=20,
        league_structure=make_balanced_structure(16, 2, 2)),
}


def get_preset(name):
    """A fresh copy of a preset (presets themselves are never mutated)."""
    if name not in PRESETS:
        raise ValueError("Unknown preset %r (choose from: %s)"
                         % (name, ", ".join(sorted(PRESETS))))
    return CommissionerSettings.from_dict(PRESETS[name].to_dict())
