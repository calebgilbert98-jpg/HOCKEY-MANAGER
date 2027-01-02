# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Long-career self-repair: load-time verify/repair with a repair log.

A 30-season save accumulates small corruptions no single system owns:
career points that no longer equal goals+assists, a player listed on
two clubs, an injured flag with no injury, a stale cached contract
count, a retired player still dressing. Each is harmless alone and
poisonous together (records, cap math and milestone chases all read
these numbers). This pass runs once at load, fixes only what is
provably wrong from the save's own data, and logs every change.

Rules of the house:
  * Safe: never raises (each check is isolated), never invents a
    player, a contract term or a stat line. Where the truth is not
    derivable (a 51st contract, an absurd age, two different objects
    sharing an id) it warns and leaves the save alone -- roster/cap
    gates elsewhere own those decisions.
  * Idempotent: a second run over the repaired state reports zero
    repairs. Totals only ever move toward internal consistency
    (career >= season history, points == goals+assists), so the pass
    converges instead of oscillating.
  * Logged: every repair is {code, subject, field, before, after,
    detail}; the report is appended (capped) to ``league.repair_log``
    and kept on the game manager as ``last_repair_report`` so the UI
    can show "we fixed N things" instead of silently mutating a save.
  * Dry-run: ``dry_run=True`` computes the same report without
    mutating anything (used by tests and diagnostics).
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

MAX_LOG_ENTRIES = 200
LEAGUE_MIN_SALARY = 750_000
SPC_LIMIT = 50
ACTIVE_ROSTER_MAX = 23

_CAREER_ATTRS = ("career_games", "career_goals", "career_assists",
                 "career_points", "career_penalty_minutes", "career_shots",
                 "career_wins", "career_losses", "career_shutouts",
                 "career_saves", "career_goals_against",
                 "career_shots_against", "career_games_goalie")
_SEASON_ATTRS = ("games_played", "goals", "assists", "points",
                 "penalty_minutes", "shots", "wins", "losses", "shutouts",
                 "saves", "goals_against", "shots_against")
# season_history stint key -> career attr
_HISTORY_KEYS = {"gp": "career_games", "g": "career_goals",
                 "a": "career_assists", "pim": "career_penalty_minutes",
                 "shots": "career_shots", "w": "career_wins",
                 "l": "career_losses", "sv": "career_saves",
                 "sa": "career_shots_against",
                 "ga": "career_goals_against", "so": "career_shutouts"}
_HISTORY_ROW_KEY_ORDER = ("season", "team", "gp", "g", "a", "pim",
                          "shots", "w", "l", "sv", "sa", "ga", "so")
_HISTORY_ROW_KEYS = frozenset(_HISTORY_ROW_KEY_ORDER)
_VALID_IR = ("None", "IR", "LTIR")
_VALID_CAPTAINCY = (None, "", "C", "A")


def _is_bad_number(value: Any) -> bool:
    if type(value) is int:
        return False
    if isinstance(value, bool) or value is None:
        return True
    try:
        v = float(value)
    except (TypeError, ValueError):
        return True
    return math.isnan(v) or math.isinf(v)


def _num(value: Any, default: float = 0) -> float:
    # Fast path: the overwhelmingly common case in a healthy save.
    if type(value) is int:
        return value
    if _is_bad_number(value):
        return default
    return float(value)


def _name(player: Any) -> str:
    return str(getattr(player, "full_name", None)
               or getattr(player, "name", None)
               or f"player {getattr(player, 'id', '?')}")


class _Repairer:
    def __init__(self, league: Any, dry_run: bool = False):
        self.league = league
        self.dry_run = dry_run
        self.repairs: List[Dict[str, Any]] = []
        self.warnings: List[Dict[str, Any]] = []

    # -- plumbing ------------------------------------------------------
    def fix(self, obj: Any, field: str, after: Any, code: str,
            subject: str, detail: str = "") -> bool:
        before = getattr(obj, field, None)
        if before == after and type(before) is type(after):
            return False
        self.repairs.append({
            "code": code, "subject": subject, "field": field,
            "before": _plain(before), "after": _plain(after),
            "detail": detail})
        if not self.dry_run:
            try:
                setattr(obj, field, after)
            except Exception:
                return False
        return True

    def fix_dict(self, row: Dict[str, Any], field: str, after: Any,
                 code: str, subject: str, detail: str = "") -> bool:
        before = row.get(field)
        if before == after:
            return False
        self.repairs.append({
            "code": code, "subject": subject, "field": field,
            "before": _plain(before), "after": _plain(after),
            "detail": detail})
        if not self.dry_run:
            row[field] = after
        return True

    def warn(self, code: str, subject: str, detail: str) -> None:
        self.warnings.append({"code": code, "subject": subject,
                              "detail": detail})

    def remove_from(self, lst: list, item: Any, code: str,
                    subject: str, detail: str) -> None:
        self.repairs.append({
            "code": code, "subject": subject, "field": "membership",
            "before": "listed", "after": "removed", "detail": detail})
        if not self.dry_run:
            try:
                lst.remove(item)
            except ValueError:
                pass


def _plain(value: Any) -> Any:
    if value is None or isinstance(value, (int, float, str, bool)):
        if isinstance(value, float) and (math.isnan(value)
                                         or math.isinf(value)):
            return str(value)
        return value
    return str(value)


# ---------------------------------------------------------------------------
# Player totals
# ---------------------------------------------------------------------------

def _repair_new_york(r: _Repairer, p: Any) -> None:
    """Both New York clubs used to be written as "NY " in a player's season
    lines. His present club settles which one it was; where it can't, the
    line stays and reads as "New York"."""
    from playoff_system import team_abbr
    club = team_abbr(getattr(p, "team_name", "") or "")
    if club not in ("NYI", "NYR"):
        return
    rows = list(getattr(p, "season_history", None) or [])
    rows += getattr(p, "_stint_pending", None) or []
    rows.append(getattr(p, "stint_anchor", None))
    for row in rows:
        if isinstance(row, dict) and row.get("team") == "NY ":
            r.fix_dict(row, "team", club, "club_code", _name(p))


def _repair_player_totals(r: _Repairer, p: Any) -> None:
    subject = _name(p)
    # 1. Non-numeric / negative counting stats -> 0. plus_minus may be
    #    negative legitimately and is deliberately excluded.
    for attr in _CAREER_ATTRS + _SEASON_ATTRS:
        if not hasattr(p, attr):
            continue
        value = getattr(p, attr)
        if _is_bad_number(value):
            r.fix(p, attr, 0, "total_not_a_number", subject,
                  f"{attr} was {value!r}")
        elif float(value) < 0:
            r.fix(p, attr, 0, "total_negative", subject,
                  f"{attr} was {value}")
        elif not isinstance(value, int):
            r.fix(p, attr, int(value), "total_not_int", subject,
                  f"{attr} was {value!r}")
    # 2. Career must cover the finalized season-history stints and the
    #    current season (add_game_stats increments both together).
    history = getattr(p, "season_history", None)
    if isinstance(history, list):
        sums: Dict[str, int] = {}
        seen_rows = set()
        deduped = []
        for row in history:
            if not isinstance(row, dict):
                continue
            # Fast fingerprint on the known stint keys; fall back to
            # the full row only when it carries unknown keys.
            if set(row) <= _HISTORY_ROW_KEYS:
                fingerprint = tuple(row.get(k) for k in
                                    _HISTORY_ROW_KEY_ORDER)
            else:
                fingerprint = tuple(sorted(
                    (str(k), _plain(v)) for k, v in row.items()))
            if fingerprint in seen_rows:
                r.repairs.append({
                    "code": "season_history_duplicate", "subject": subject,
                    "field": "season_history", "before": "duplicate stint",
                    "after": "removed",
                    "detail": f"season {row.get('season')} "
                              f"{row.get('team', '')} listed twice"})
                continue
            seen_rows.add(fingerprint)
            deduped.append(row)
            for key, career_attr in _HISTORY_KEYS.items():
                sums[career_attr] = sums.get(career_attr, 0) \
                    + int(_num(row.get(key)))
        if len(deduped) != len(history) and not r.dry_run:
            p.season_history = deduped
        for career_attr, total in sums.items():
            if hasattr(p, career_attr) \
                    and int(_num(getattr(p, career_attr))) < total:
                r.fix(p, career_attr, total, "career_below_history",
                      subject,
                      f"season history sums to {total}")
    season_to_career = {"games_played": "career_games", "goals": "career_goals",
                        "assists": "career_assists", "wins": "career_wins",
                        "losses": "career_losses",
                        "shutouts": "career_shutouts",
                        "saves": "career_saves",
                        "shots_against": "career_shots_against",
                        "goals_against": "career_goals_against"}
    for season_attr, career_attr in season_to_career.items():
        if hasattr(p, season_attr) and hasattr(p, career_attr):
            season_val = int(_num(getattr(p, season_attr)))
            if int(_num(getattr(p, career_attr))) < season_val:
                r.fix(p, career_attr, season_val, "career_below_season",
                      subject, f"current season already has {season_val}")
    # 3. Points identities (after any raises above).
    for points_attr, goals_attr, assists_attr in (
            ("career_points", "career_goals", "career_assists"),
            ("points", "goals", "assists")):
        if all(hasattr(p, a) for a in (points_attr, goals_attr, assists_attr)):
            expected = int(_num(getattr(p, goals_attr))) \
                + int(_num(getattr(p, assists_attr)))
            # In dry-run the raises above were not applied; recompute
            # from the repaired view so the report still converges.
            if r.dry_run:
                expected = max(expected, _dry_value(r, p, goals_attr)
                               + _dry_value(r, p, assists_attr))
            if int(_num(getattr(p, points_attr))) != expected \
                    and not (r.dry_run and _dry_value(r, p, points_attr)
                             == expected):
                r.fix(p, points_attr, expected, "points_identity", subject,
                      f"{goals_attr}+{assists_attr} = {expected}")
    # 4. Goalie bounds: saves cannot exceed shots faced; shutouts and
    #    decisions cannot exceed games.
    for saves_attr, sa_attr in (("saves", "shots_against"),
                                ("career_saves", "career_shots_against")):
        if hasattr(p, saves_attr) and hasattr(p, sa_attr):
            saves = int(_num(getattr(p, saves_attr)))
            faced = int(_num(getattr(p, sa_attr)))
            if faced > 0 and saves > faced:
                r.fix(p, saves_attr, faced, "saves_above_shots", subject,
                      f"{saves} saves on {faced} shots")
    if hasattr(p, "shutouts") and hasattr(p, "games_played"):
        if int(_num(p.shutouts)) > int(_num(p.games_played)) \
                and int(_num(p.games_played)) > 0:
            r.fix(p, "shutouts", int(_num(p.games_played)),
                  "shutouts_above_games", subject)
    # 5. Duplicate accolades (banking is idempotent; dupes are damage).
    accolades = getattr(p, "career_accolades", None)
    if isinstance(accolades, list):
        seen, deduped = set(), []
        for entry in accolades:
            if isinstance(entry, dict):
                key = (str(entry.get("award")), str(entry.get("year")))
                if key in seen:
                    r.repairs.append({
                        "code": "accolade_duplicate", "subject": subject,
                        "field": "career_accolades",
                        "before": f"{key[0]} {key[1]} x2",
                        "after": "single entry", "detail": ""})
                    continue
                seen.add(key)
            deduped.append(entry)
        if len(deduped) != len(accolades) and not r.dry_run:
            p.career_accolades = deduped


def _dry_value(r: _Repairer, obj: Any, field: str) -> int:
    """Value a field will hold after the dry-run repairs logged so far."""
    value = int(_num(getattr(obj, field, 0)))
    for repair in r.repairs:
        if repair["field"] == field \
                and repair["subject"] == _name(obj) \
                and isinstance(repair["after"], int):
            value = repair["after"]
    return value


# ---------------------------------------------------------------------------
# Player statuses
# ---------------------------------------------------------------------------

def _repair_player_status(r: _Repairer, p: Any) -> None:
    subject = _name(p)
    # Injury / IR coherence. LTIR-without-injury is legitimate (healed
    # but blocked from activation), so only the plain flag is forced.
    games_out = int(_num(getattr(p, "games_remaining_injured", 0)))
    if games_out < 0:
        r.fix(p, "games_remaining_injured", 0, "injury_games_negative",
              subject)
        games_out = 0
    # Normalize IR first: an invalid IR value must not shield a stale
    # injured flag until the next load (one-pass convergence).
    ir = getattr(p, "ir_status", "None")
    if ir not in _VALID_IR:
        r.fix(p, "ir_status", "None", "ir_status_invalid", subject,
              f"was {ir!r}")
        ir = "None"
    injured = bool(getattr(p, "is_injured", False))
    if games_out > 0 and not injured:
        r.fix(p, "is_injured", True, "injured_flag_missing", subject,
              f"{games_out} games remaining on the injury")
    elif injured and games_out == 0 and str(ir or "None") == "None":
        r.fix(p, "is_injured", False, "injured_flag_stale", subject,
              "no games remaining and not on IR")
    # Suspension coherence.
    susp = int(_num(getattr(p, "suspension_games_remaining", 0)))
    if susp < 0:
        r.fix(p, "suspension_games_remaining", 0,
              "suspension_negative", subject)
        susp = 0
    if getattr(p, "suspended_today", False) and susp == 0:
        r.fix(p, "suspended_today", False, "suspended_flag_stale", subject)
    # Waivers.
    if int(_num(getattr(p, "waiver_days", 0))) < 0:
        r.fix(p, "waiver_days", 0, "waiver_days_negative", subject)
    # Signed players cannot be Dec-1 ineligible.
    contract = getattr(p, "contract", None)
    years = int(_num(getattr(contract, "years_remaining", 0))) \
        if contract is not None else 0
    if getattr(p, "season_ineligible", False) and years > 0:
        r.fix(p, "season_ineligible", False, "ineligible_but_signed",
              subject, f"under contract for {years} more year(s)")
    # Captaincy vocabulary (duplicates handled per-team below).
    if getattr(p, "captaincy", None) not in _VALID_CAPTAINCY:
        r.fix(p, "captaincy", None, "captaincy_invalid", subject,
              f"was {getattr(p, 'captaincy', None)!r}")
    # Age: warn only -- the truth is not derivable.
    age = _num(getattr(p, "age", 0))
    if age and not (14 <= age <= 60):
        r.warn("age_implausible", subject, f"age {age:g} on an active list")


def _repair_contract(r: _Repairer, p: Any, on_team: bool) -> None:
    subject = _name(p)
    contract = getattr(p, "contract", None)
    if contract is None:
        if on_team:
            r.repairs.append({
                "code": "contract_missing", "subject": subject,
                "field": "contract", "before": None,
                "after": "unsigned (0 years)",
                "detail": "roster player had no contract object"})
            if not r.dry_run:
                try:
                    from game_classes import Contract
                    p.contract = Contract(salary=0, years_remaining=0)
                except Exception:
                    from types import SimpleNamespace
                    p.contract = SimpleNamespace(salary=0,
                                                 years_remaining=0)
        return
    years = getattr(contract, "years_remaining", 0)
    if _is_bad_number(years) or float(years) < 0:
        r.fix(contract, "years_remaining", 0, "contract_years_invalid",
              subject, f"was {years!r}")
        years = 0
    elif not isinstance(years, int):
        r.fix(contract, "years_remaining", int(years),
              "contract_years_not_int", subject)
        years = int(years)
    if years > 12:
        r.warn("contract_years_implausible", subject,
               f"{years} years remaining (left as-is)")
    salary = getattr(contract, "salary", 0)
    if _is_bad_number(salary) or float(salary) < 0:
        r.fix(contract, "salary",
              LEAGUE_MIN_SALARY if years > 0 else 0,
              "contract_salary_invalid", subject, f"was {salary!r}")
    elif years > 0 and float(salary) == 0:
        r.fix(contract, "salary", LEAGUE_MIN_SALARY,
              "contract_salary_zero", subject,
              "signed player on a $0 salary; league minimum applied")


# ---------------------------------------------------------------------------
# Team-level: membership, captains, numbers, counts, standings
# ---------------------------------------------------------------------------

def _all_team_lists(team: Any):
    for attr in ("roster", "ahl_roster", "prospects"):
        lst = getattr(team, attr, None)
        if isinstance(lst, list):
            yield attr, lst


def _repair_membership(r: _Repairer, league: Any) -> Dict[int, Any]:
    """One body, one list. Returns {id(player): player} for survivors.

    Priority: NHL roster > AHL > prospects, earlier club wins. A
    retired snapshot's player still listed anywhere is removed (he
    retired; the snapshot is his record). Free agents who are also on
    a club are removed from the free-agent list (the club wins).
    """
    retired_ids = set()
    for snap in getattr(league, "retired_players", None) or []:
        if isinstance(snap, dict) and snap.get("player_id") is not None:
            retired_ids.add(snap["player_id"])
    seen_objects: Dict[int, str] = {}
    seen_ids: Dict[Any, Any] = {}
    survivors: Dict[int, Any] = {}
    teams = list(getattr(league, "teams", None) or [])
    for priority_attr in ("roster", "ahl_roster", "prospects"):
        for team in teams:
            team_name = str(getattr(team, "team_name", "") or "?")
            lst = getattr(team, priority_attr, None)
            if not isinstance(lst, list):
                continue
            for p in list(lst):
                subject = _name(p)
                if getattr(p, "id", None) in retired_ids:
                    r.remove_from(lst, p, "retired_still_listed", subject,
                                  f"retired, but listed on {team_name} "
                                  f"{priority_attr}")
                    continue
                if id(p) in seen_objects:
                    r.remove_from(lst, p, "duplicate_listing", subject,
                                  f"already listed at "
                                  f"{seen_objects[id(p)]}; duplicate on "
                                  f"{team_name} {priority_attr} removed")
                    continue
                seen_objects[id(p)] = f"{team_name} {priority_attr}"
                survivors[id(p)] = p
                pid = getattr(p, "id", None)
                if pid is not None:
                    if pid in seen_ids and seen_ids[pid] is not p:
                        r.warn("duplicate_player_id", subject,
                               f"id {pid} also held by "
                               f"{_name(seen_ids[pid])}; not merged "
                               f"(truth not derivable)")
                    else:
                        seen_ids[pid] = p
    for attr in ("free_agents", "draft_prospects"):
        lst = getattr(league, attr, None)
        if not isinstance(lst, list):
            continue
        for p in list(lst):
            if id(p) in seen_objects:
                r.remove_from(lst, p, "listed_and_free_agent", _name(p),
                              f"on {seen_objects[id(p)]} and in "
                              f"league.{attr}; club listing wins")
            elif getattr(p, "id", None) in seen_ids:
                # Another copy of a man some club has (a save can hold two).
                r.remove_from(lst, p, "listed_and_free_agent", _name(p),
                              f"a second copy of him is in league.{attr}; "
                              f"club listing wins")
            elif getattr(p, "id", None) in retired_ids:
                r.remove_from(lst, p, "retired_still_listed", _name(p),
                              f"retired, but in league.{attr}")
            else:
                survivors.setdefault(id(p), p)
    return survivors


def _repair_team(r: _Repairer, team: Any, league: Any) -> Dict[str, int]:
    team_name = str(getattr(team, "team_name", "") or "?")
    roster = list(getattr(team, "roster", None) or [])
    # Captains: at most one C, at most three A's (NHL dress rule is
    # 1C+2A or 3A; three A's with a C is damage). Keep roster order.
    captains = [p for p in roster if getattr(p, "captaincy", None) == "C"]
    for extra in captains[1:]:
        r.fix(extra, "captaincy", None, "duplicate_captain", _name(extra),
              f"{team_name} already has a captain "
              f"({_name(captains[0])})")
    alternates = [p for p in roster if getattr(p, "captaincy", None) == "A"]
    max_a = 2 if captains else 3
    for extra in alternates[max_a:]:
        r.fix(extra, "captaincy", None, "too_many_alternates",
              _name(extra), f"{team_name} dresses at most {max_a} A's")
    # Jersey numbers: unique on the roster, never a retired number.
    retired_nums = set()
    for row in getattr(team, "retired_numbers", None) or []:
        if isinstance(row, dict):
            retired_nums.add(int(_num(row.get("number"), -1)))
    worn: Dict[int, Any] = {}
    for p in roster:
        number = getattr(p, "jersey_number", None)
        if _is_bad_number(number) or not (1 <= int(_num(number)) <= 99):
            new_number = _free_number(worn, retired_nums)
            r.fix(p, "jersey_number", new_number, "jersey_invalid",
                  _name(p), f"was {number!r}")
            number = new_number
        if number is None:
            continue
        number = int(number)
        if number in retired_nums:
            new_number = _free_number(worn, retired_nums)
            r.fix(p, "jersey_number", new_number, "jersey_retired_number",
                  _name(p),
                  f"#{number} is retired by {team_name}")
            number = new_number
        if number is not None and number in worn:
            new_number = _free_number(worn, retired_nums)
            r.fix(p, "jersey_number", new_number, "jersey_duplicate",
                  _name(p),
                  f"#{number} already worn by {_name(worn[number])}")
            number = new_number
        if number is not None:
            worn[number] = p
    # Team season totals: GP = W+L+OTL(+ties in tie eras).
    wins = int(_num(getattr(team, "wins", 0)))
    losses = int(_num(getattr(team, "losses", 0)))
    otl = int(_num(getattr(team, "ot_losses", 0)))
    ties = int(_num(getattr(team, "ties", 0)))
    for attr in ("wins", "losses", "ot_losses", "ties", "goals_for",
                 "goals_against"):
        if hasattr(team, attr) and _num(getattr(team, attr)) < 0:
            r.fix(team, attr, 0, "team_total_negative", team_name,
                  f"{attr} was {getattr(team, attr)}")
    expected_gp = max(0, wins) + max(0, losses) + max(0, otl) + max(0, ties)
    if hasattr(team, "games_played") \
            and int(_num(team.games_played)) != expected_gp \
            and expected_gp > 0:
        r.fix(team, "games_played", expected_gp, "team_gp_identity",
              team_name, f"W{wins}+L{losses}+OTL{otl}+T{ties}")
    # Contract counts: recompute; repair any cached copy that drifted.
    counts = contract_counts(team)
    for attr, key in (("contract_count", "spc"),
                      ("spc_count_cached", "spc"),
                      ("active_roster_count_cached", "active")):
        if hasattr(team, attr) \
                and int(_num(getattr(team, attr), -1)) != counts[key]:
            r.fix(team, attr, counts[key], "contract_count_stale",
                  team_name, f"cached {getattr(team, attr)}, "
                             f"actual {counts[key]}")
    # NHL contract limits apply to NHL clubs only. AHL shells in
    # league.teams carry an ~83-man pool by design, so warning on
    # them made every pristine fresh save reload with 64 warnings
    # (32 AHL x SPC+active, lane D). Old saves with no league_name
    # are NHL clubs and still warn.
    _league_name = str(getattr(team, "league_name", "") or "")
    if _league_name in ("", "National Hockey League"):
        if counts["spc"] > SPC_LIMIT:
            r.warn("over_spc_limit", team_name,
                   f"{counts['spc']} standard contracts (limit "
                   f"{SPC_LIMIT}; advisory, nobody released by repair)")
        from roster_limits import camp_rosters_open
        if counts["active"] > ACTIVE_ROSTER_MAX and not camp_rosters_open(
                getattr(league, "current_date", None)):
            r.warn("over_active_roster", team_name,
                   f"{counts['active']} active contracts (max "
                   f"{ACTIVE_ROSTER_MAX}; demotion is a GM decision)")
    return counts


def _free_number(worn: Dict[int, Any], retired: set) -> Optional[int]:
    """The first number nobody has, or None when every one is taken."""
    for candidate in range(2, 99):
        if candidate not in worn and candidate not in retired:
            return candidate
    return None


def contract_counts(team: Any) -> Dict[str, int]:
    """{spc, active} by the roster_limits definitions, de-duplicated."""
    try:
        from roster_limits import active_roster_count, spc_count
        return {"spc": int(spc_count(team)),
                "active": int(active_roster_count(team))}
    except Exception:
        def _signed(p):
            c = getattr(p, "contract", None)
            return c is not None and int(_num(
                getattr(c, "years_remaining", 0))) > 0 \
                and not getattr(p, "emergency_filler", False)
        org, seen = [], set()
        for _attr, lst in _all_team_lists(team):
            for p in lst:
                if id(p) not in seen:
                    seen.add(id(p))
                    org.append(p)
        roster = list(getattr(team, "roster", None) or [])
        return {"spc": sum(1 for p in org if _signed(p)),
                "active": sum(1 for p in roster if _signed(p)
                              and not getattr(p, "on_waivers", False))}


def _repair_standings(r: _Repairer, league: Any) -> None:
    standings = getattr(league, "standings", None)
    if not isinstance(standings, dict):
        return
    from managed_leagues import regulation_bonus, restore_points
    restore_points(league)
    clubs = {str(getattr(t, "team_name", "")): t for t in
             getattr(league, "teams", None) or []}
    team_names = set(clubs)
    for name, row in list(standings.items()):
        if not isinstance(row, dict):
            continue
        if team_names and name not in team_names:
            r.warn("standings_unknown_team", str(name),
                   "standings row for a club not in the league "
                   "(left as-is; expansion/relocation history)")
            continue
        wins = int(_num(row.get("W")))
        otl = int(_num(row.get("OTL")))
        bonus = int(_num(row.get("RW"))) * regulation_bonus(
            getattr(clubs.get(name), "league_name", ""))
        expected_points = 2 * wins + otl + bonus
        if "Points" in row and int(_num(row.get("Points"))) != expected_points:
            r.fix_dict(row, "Points", expected_points,
                       "standings_points_identity", str(name),
                       f"2*{wins}W + {otl}OTL + {bonus}")
        if "GP" in row:
            expected_gp = wins + int(_num(row.get("L"))) + otl
            if int(_num(row.get("GP"))) != expected_gp and expected_gp > 0:
                r.fix_dict(row, "GP", expected_gp, "standings_gp_identity",
                           str(name))


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def verify_and_repair(league: Any, game_manager: Any = None,
                      dry_run: bool = False) -> Dict[str, Any]:
    """Verify a loaded league and repair provable corruption.

    Returns the report {repairs, warnings, counts_by_team, dry_run,
    season_year}. Appends to league.repair_log (capped) and sets
    game_manager.last_repair_report when given. Never raises.
    """
    r = _Repairer(league, dry_run=dry_run)
    counts_by_team: Dict[str, Dict[str, int]] = {}
    try:
        survivors = _repair_membership(r, league)
    except Exception as exc:  # pragma: no cover - isolation guard
        r.warn("repair_check_failed", "membership", str(exc))
        survivors = {}
    teams = list(getattr(league, "teams", None) or [])
    if not dry_run:
        # Careers made before the world had a past: everyone's began the
        # year before yours did.
        try:
            from career_past import seed_league
            seed_league(league)
        except Exception as exc:  # pragma: no cover
            r.warn("repair_check_failed", "career past", str(exc))
    on_team_ids = set()
    for team in teams:
        for _attr, lst in _all_team_lists(team):
            for p in lst:
                on_team_ids.add(id(p))
    for p in list(survivors.values()):
        for check in (_repair_new_york, _repair_player_totals):
            try:
                check(r, p)
            except Exception as exc:  # pragma: no cover
                r.warn("repair_check_failed", _name(p), str(exc))
        try:
            _repair_player_status(r, p)
            _repair_contract(r, p, on_team=id(p) in on_team_ids)
        except Exception as exc:  # pragma: no cover
            r.warn("repair_check_failed", _name(p), str(exc))
    for team in teams:
        try:
            counts = _repair_team(r, team, league)
            counts_by_team[str(getattr(team, "team_name", "?"))] = counts
        except Exception as exc:  # pragma: no cover
            r.warn("repair_check_failed",
                   str(getattr(team, "team_name", "?")), str(exc))
    if not dry_run:
        # Careers made before traits were dealt: nobody had one.
        from player_traits import anyone_has_traits, refresh_league
        if not anyone_has_traits(league):
            refresh_league(league)
    try:
        _repair_standings(r, league)
    except Exception as exc:  # pragma: no cover
        r.warn("repair_check_failed", "standings", str(exc))

    report = {
        "season_year": getattr(league, "season_year", None),
        "dry_run": bool(dry_run),
        "repairs": r.repairs,
        "warnings": r.warnings,
        "repair_count": len(r.repairs),
        "warning_count": len(r.warnings),
        "counts_by_team": counts_by_team,
    }
    if not dry_run:
        try:
            log = getattr(league, "repair_log", None)
            if not isinstance(log, list):
                log = []
                league.repair_log = log
            # Idempotency guard for the log itself: an identical
            # clean report is not appended again and again per load.
            if r.repairs or not log or log[-1].get("repairs"):
                log.append({
                    "season_year": report["season_year"],
                    # Lane B RSS: cap stored detail per entry (one
                    # S10 entry held 9,597 repairs / 3.3MB); counts
                    # stay exact, returned report is unchanged.
                    "repairs": r.repairs[:100],
                    "repair_count": len(r.repairs),
                    "warnings": r.warnings[:100],
                    "warning_count": len(r.warnings),
                })
                del log[:-MAX_LOG_ENTRIES]
        except Exception:
            pass
        if game_manager is not None:
            try:
                game_manager.last_repair_report = report
            except Exception:
                pass
    return report


def repair_summary(report: Dict[str, Any]) -> str:
    """One-line human summary for load dialogs / news."""
    n = report.get("repair_count", 0)
    w = report.get("warning_count", 0)
    if n == 0 and w == 0:
        return "Save verified: no repairs needed."
    parts = []
    if n:
        parts.append(f"{n} repair(s) applied")
    if w:
        parts.append(f"{w} warning(s) left for the GM")
    return "Save self-repair: " + ", ".join(parts) + "."
