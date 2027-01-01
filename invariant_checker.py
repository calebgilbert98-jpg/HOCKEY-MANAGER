#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Daily dress / cap / roster invariant checker for playtests and soaks.

One read-only pass over every NHL club, mirroring the game's own day
gates so a soak flags exactly what would block (or silently corrupt) a
day advance:

  dress   18 skaters + 2 goalies available (roster_limits.can_dress_lineup
          semantics: under contract, not injured, not Dec-1 ineligible,
          not on IR/LTIR). A shortfall is split into "recallable cover
          exists in the AHL" vs "uncoverable" -- the second is the
          dress_minimum softlock shape.
  roster  23-man active roster max, 50-SPC limit (roster_limits counts:
          fillers / waiver-wire / IR-LTIR excluded from the 23 as the
          game counts them), duplicate player objects/ids within a club,
          across clubs, and vs the free-agent pool, lineup slots pointing
          at players not on the NHL roster or dressing the same player
          twice, emergency-filler sanity (overall cap, unneeded fillers).
  cap     Day-gate math, identical to main._cap_compliance_blocker:
          compliance_charge - emergency_filler_charge <= cap + LTIR
          relief. Raw total over the cap but compliant via wire/LTIR/
          filler relief is a warning, not an error. Salary floor
          (salary_cap_system.SALARY_CAP_FLOOR vs cap_breakdown total,
          mirroring main._floor_compliance_blocker).

Never raises and never mutates: every sub-check is guarded, a broken
subsystem degrades to a ``checker_error`` violation instead of crashing
the soak. Pure stdlib + the game's own rule modules.

Playtest / soak use (call once per in-game day, after daily maintenance):

    from invariant_checker import check_league, InvariantTracker
    tracker = InvariantTracker()
    ...
    result = check_league(league, on_date=current_date)
    delta = tracker.record(result)          # new / resolved / persistent
    for v in delta["new"]:
        log(f"INVARIANT {v['severity']} {v['team']} {v['code']}: {v['detail']}")
    # end of run:
    print(tracker.summary())

QA use: ``assert_league_ok(league)`` raises AssertionError listing every
error-severity violation. ``phase="preseason"`` / ``"offseason"``
downgrades dress + floor to warnings (clubs legitimately sit short /
under the floor then); in preseason a
roster above 23 is a warning too (training camp); pass ``severities={"cap_over": "warn"}`` to
override any code's severity.

CLI:
    python3 invariant_checker.py --selftest     # synthetic clubs, no game gen
    python3 invariant_checker.py --generate Small --seed 20261223
"""
from __future__ import annotations

import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ERROR, WARN = "error", "warn"

# Default severity per violation code. Phase/severities= may override.
_DEFAULT_SEVERITY = {
    "dress_short_uncoverable": ERROR,
    "dress_short_recallable": WARN,
    "active_roster_over": ERROR,
    "spc_over": WARN,  # advisory by design (Chris 2026-10-02); AI trim enforces 50
    "cap_over": ERROR,
    "cap_over_raw_relief": WARN,
    "under_floor": ERROR,
    "duplicate_player": ERROR,
    "lineup_not_on_roster": WARN,
    "lineup_duplicate": WARN,
    "lineup_unavailable": WARN,
    "filler_overall_over_cap": ERROR,
    "filler_unneeded": WARN,
    "filler_off_nhl_roster": WARN,
    "contract_negative_years": ERROR,
    "contract_salary_nonpositive": WARN,
    "contract_salary_over_max": WARN,
    "checker_error": ERROR,
    # Sprint2 long-run bounds (ahl_league.prune_long_run enforces at
    # rollover; in-season growth past soft cap warns, hard cap errors)
    "ahl_over_soft": WARN,
    "ahl_over_hard": ERROR,
    "prospects_over": WARN,
    "fa_pool_over": WARN,
    "draft_pool_stale": WARN,
    "draft_pool_over": WARN,
    "undrafted_pool_over": WARN,
    "draft_reentries_over": WARN,
    "stale_champion_bracket": ERROR,
}
# Codes that are only hard rules once games count.
_PHASE_SOFT = {"dress_short_uncoverable", "under_floor"}


def _name(p):
    return (getattr(p, "full_name", None)
            or f"{getattr(p, 'first_name', '?')} {getattr(p, 'last_name', '?')}")


def _team_name(team):
    return str(getattr(team, "team_name", None)
               or getattr(team, "name", None) or "?")


def _pid(p):
    pid = getattr(p, "id", None)
    return pid if pid is not None else id(p)


class _Collector:
    def __init__(self, phase, severities):
        self.phase = phase
        self.overrides = dict(severities or {})
        self.violations = []

    def add(self, code, team, detail, **values):
        sev = self.overrides.get(code, _DEFAULT_SEVERITY.get(code, ERROR))
        if (code in _PHASE_SOFT and code not in self.overrides
                and self.phase in ("preseason", "offseason")):
            sev = WARN
        if (code == "active_roster_over" and code not in self.overrides
                and self.phase == "preseason"):
            sev = WARN      # camp: clubs carry extra men until October
        self.violations.append({
            "code": code, "severity": sev, "team": team,
            "detail": detail, "values": values,
        })


def _check_team(team, col, on_date=None):
    """All per-club checks; returns the summary dict for soak logging."""
    import roster_limits as rl

    tname = _team_name(team)
    roster = list(getattr(team, "roster", None) or [])
    ahl = list(getattr(team, "ahl_roster", None) or [])
    prospects = list(getattr(team, "prospects", None) or [])
    summary = {"team": tname, "roster": len(roster), "ahl": len(ahl),
               "prospects": len(prospects)}
    try:
        from ahl_league import AHL_ROSTER_MAX, AHL_ROSTER_HARD_MAX, PROSPECTS_MAX
    except Exception:
        AHL_ROSTER_MAX, AHL_ROSTER_HARD_MAX, PROSPECTS_MAX = 28, 34, 40
    if len(ahl) > AHL_ROSTER_HARD_MAX:
        col.add("ahl_over_hard", tname,
                f"{len(ahl)} AHL players (hard max {AHL_ROSTER_HARD_MAX})",
                ahl=len(ahl), limit=AHL_ROSTER_HARD_MAX)
    elif len(ahl) > AHL_ROSTER_MAX:
        col.add("ahl_over_soft", tname,
                f"{len(ahl)} AHL players (rollover max {AHL_ROSTER_MAX})",
                ahl=len(ahl), limit=AHL_ROSTER_MAX)
    if len(prospects) > PROSPECTS_MAX:
        col.add("prospects_over", tname,
                f"{len(prospects)} prospects (max {PROSPECTS_MAX})",
                prospects=len(prospects), limit=PROSPECTS_MAX)

    # --- dress -------------------------------------------------------
    try:
        sk, go = rl.dressable_skaters(team), rl.dressable_goalies(team)
        need_sk, need_go = rl.lineup_shortfall(team)
        summary.update(dressable_skaters=sk, dressable_goalies=go,
                       short_skaters=need_sk, short_goalies=need_go)
        if need_sk or need_go:
            cands = rl.recall_candidates(team, need_sk, need_go)
            cov_sk = sum(1 for p in cands if not rl._is_goalie(p))
            cov_go = sum(1 for p in cands if rl._is_goalie(p))
            # A recall also needs a 23-man slot: free slots plus slots a
            # surplus dressed goalie/skater could vacate by demotion.
            slots = max(0, rl.ACTIVE_ROSTER_MAX
                        - rl.active_roster_count(team))
            slots_sk = slots + max(0, go - rl.DRESSED_GOALIES_MIN)
            slots_go = slots + max(0, sk - rl.DRESSED_SKATERS_MIN)
            coverable = (cov_sk >= need_sk and cov_go >= need_go
                         and slots_sk >= need_sk and slots_go >= need_go)
            # Prefer the game's own gate authority when present:
            # recall_coverage also prices cap headroom and IR-stash slots.
            coverage = getattr(rl, "recall_coverage", None)
            if callable(coverage):
                try:
                    coverable = bool(coverage(team, need_sk, need_go)[0])
                except Exception:
                    pass
            summary.update(recallable_skaters=cov_sk,
                           recallable_goalies=cov_go,
                           roster_slots=slots)
            col.add(
                "dress_short_recallable" if coverable
                else "dress_short_uncoverable", tname,
                f"can dress {sk} skaters + {go} goalies "
                f"(need {rl.DRESSED_SKATERS_MIN}+{rl.DRESSED_GOALIES_MIN}); "
                f"short {need_sk} skater(s), {need_go} goalie(s); "
                f"AHL recallable cover {cov_sk} skater(s), {cov_go} "
                f"goalie(s); free 23-man slots {slots}",
                dressable_skaters=sk, dressable_goalies=go,
                short_skaters=need_sk, short_goalies=need_go,
                recallable_skaters=cov_sk, recallable_goalies=cov_go,
                roster_slots=slots)
    except Exception as e:  # never crash the soak
        col.add("checker_error", tname, f"dress check raised: {e!r}")

    # --- roster limits ----------------------------------------------
    try:
        active, spc = rl.active_roster_count(team), rl.spc_count(team)
        summary.update(active_roster=active, spc=spc)
        if active > rl.ACTIVE_ROSTER_MAX:
            col.add("active_roster_over", tname,
                    f"{active} active roster players "
                    f"(max {rl.ACTIVE_ROSTER_MAX})",
                    active_roster=active, limit=rl.ACTIVE_ROSTER_MAX)
        if spc > rl.SPC_LIMIT:
            col.add("spc_over", tname,
                    f"{spc} standard player contracts (max {rl.SPC_LIMIT})",
                    spc=spc, limit=rl.SPC_LIMIT)
    except Exception as e:
        col.add("checker_error", tname, f"roster-limit check raised: {e!r}")

    # --- duplicates within the club ----------------------------------
    try:
        seen = {}
        for bucket, players in (("roster", roster), ("ahl_roster", ahl),
                                ("prospects", prospects)):
            for p in players:
                key = _pid(p)
                if key in seen:
                    col.add("duplicate_player", tname,
                            f"{_name(p)} (id {key}) in both "
                            f"{seen[key]} and {bucket}",
                            player=_name(p), player_id=key,
                            buckets=[seen[key], bucket])
                else:
                    seen[key] = bucket
    except Exception as e:
        col.add("checker_error", tname, f"duplicate check raised: {e!r}")

    # --- lineup sanity ------------------------------------------------
    # Real shape is nested {'Forwards': [[LW,C,RW]x4], 'Defense':
    # [[L,R]x3], 'Goalies': [G,G], 'PP1': {...}} PLUS flat F1_LW.. keys
    # mirroring the nested EV slots. The old check iterated top-level
    # values as players, flagging the Forwards list itself ("? ?") for
    # every club all season. Check nested EV/goalie slots (flat only
    # when nested absent), PP/PK within-unit, duplicates within EV or
    # within a special unit (EV+PP overlap is legal).
    try:
        lineup = getattr(team, "lineup", None) or {}
        roster_ids = {_pid(p) for p in roster}
        ev_slots = []
        for i, line in enumerate(lineup.get("Forwards") or []):
            for j, p in enumerate(line or []):
                ev_slots.append((f"F{i+1}_{('LW','C','RW')[j] if j < 3 else j}", p))
        for i, pair in enumerate(lineup.get("Defense") or []):
            for j, p in enumerate(pair or []):
                ev_slots.append((f"D{i+1}_{('L','R')[j] if j < 2 else j}", p))
        for i, p in enumerate(lineup.get("Goalies") or []):
            ev_slots.append((f"G{i+1}", p))
        if not ev_slots:  # flat-only lineup (editor/legacy)
            import re as _re
            for slot, p in dict(lineup).items():
                if _re.match(r"^[FD]\d+_[LRCW]+$|^G\d+$", str(slot)):
                    ev_slots.append((slot, p))
        unit_groups = [("EV", ev_slots)]
        for unit_key in ("PP1", "PP2", "PK1", "PK2"):
            unit = lineup.get(unit_key)
            if isinstance(unit, dict):
                slots = []
                for grp in ("Forwards", "Defense"):
                    for j, p in enumerate(unit.get(grp) or []):
                        slots.append((f"{unit_key}.{grp}[{j}]", p))
                unit_groups.append((unit_key, slots))
        for _unit_name, slots in unit_groups:
            slot_of = {}
            for slot, p in slots:
                if p is None or not hasattr(p, "id"):
                    continue
                if _pid(p) in slot_of:
                    col.add("lineup_duplicate", tname,
                            f"{_name(p)} dressed in both "
                            f"{slot_of[_pid(p)]} and {slot}",
                            player=_name(p), slots=[slot_of[_pid(p)], slot])
                slot_of.setdefault(_pid(p), slot)
                if _pid(p) not in roster_ids:
                    col.add("lineup_not_on_roster", tname,
                            f"lineup slot {slot} holds {_name(p)}, "
                            f"who is not on the NHL roster",
                            player=_name(p), slot=slot)
                elif not rl.is_available(p) or (
                        getattr(p, "suspension_games_remaining", 0) or 0):
                    col.add("lineup_unavailable", tname,
                            f"lineup slot {slot} holds unavailable {_name(p)} "
                            f"(injured={bool(getattr(p, 'is_injured', False))}, "
                            f"ir_status={getattr(p, 'ir_status', None)}, "
                            f"season_ineligible="
                            f"{bool(getattr(p, 'season_ineligible', False))})",
                            player=_name(p), slot=slot)
    except Exception as e:
        col.add("checker_error", tname, f"lineup check raised: {e!r}")

    # --- emergency fillers -------------------------------------------
    try:
        fillers = [p for p in roster if rl.is_emergency_filler(p)]
        summary["emergency_fillers"] = len(fillers)
        for p in fillers:
            try:
                ovr = int(p.overall_rating() or 0)
            except Exception:
                ovr = 0
            if ovr > rl.EMERGENCY_OVERALL_CAP:
                col.add("filler_overall_over_cap", tname,
                        f"emergency filler {_name(p)} is {ovr} overall "
                        f"(cap {rl.EMERGENCY_OVERALL_CAP})",
                        player=_name(p), overall=ovr)
        for bucket, players in (("ahl_roster", ahl), ("prospects", prospects)):
            for p in players:
                if rl.is_emergency_filler(p):
                    col.add("filler_off_nhl_roster", tname,
                            f"emergency filler {_name(p)} sits in {bucket}",
                            player=_name(p), bucket=bucket)
        if fillers and rl.can_dress_lineup(team):
            # Would the club still dress 18+2 with the fillers gone?
            sk = summary.get("dressable_skaters", 0) - sum(
                1 for p in fillers if rl.is_available(p)
                and not rl._is_goalie(p))
            go = summary.get("dressable_goalies", 0) - sum(
                1 for p in fillers if rl.is_available(p)
                and rl._is_goalie(p))
            if (sk >= rl.DRESSED_SKATERS_MIN
                    and go >= rl.DRESSED_GOALIES_MIN):
                col.add("filler_unneeded", tname,
                        f"{len(fillers)} emergency filler(s) rostered but "
                        f"the club dresses {sk}+{go} without them",
                        fillers=len(fillers))
    except Exception as e:
        col.add("checker_error", tname, f"filler check raised: {e!r}")

    # --- contract sanity ----------------------------------------------
    try:
        cap = int(getattr(team, "salary_cap", 0) or 0)
        for p in roster + ahl:
            c = getattr(p, "contract", None)
            if c is None:
                continue
            years = int(getattr(c, "years_remaining", 0) or 0)
            salary = int(getattr(c, "salary", 0) or 0)
            if years < 0:
                col.add("contract_negative_years", tname,
                        f"{_name(p)} contract years_remaining={years}",
                        player=_name(p), years_remaining=years)
            elif years > 0 and salary <= 0:
                col.add("contract_salary_nonpositive", tname,
                        f"{_name(p)} under contract ({years}y) at "
                        f"salary ${salary:,}",
                        player=_name(p), salary=salary)
            elif cap and salary > int(cap * 0.20):
                col.add("contract_salary_over_max", tname,
                        f"{_name(p)} salary ${salary:,} exceeds 20% of "
                        f"the ${cap:,} cap",
                        player=_name(p), salary=salary, cap=cap)
    except Exception as e:
        col.add("checker_error", tname, f"contract check raised: {e!r}")

    # --- cap + floor (day-gate math) ----------------------------------
    try:
        from salary_cap_system import cap_breakdown, compliance_charge
        bd = cap_breakdown(team, current_date=on_date)
        filler_charge = int(rl.emergency_filler_charge(team) or 0)
        ltir = 0
        try:
            import ir_system
            ltir = int(ir_system.ltir_relief(team) or 0)
        except Exception:
            pass
        gate_charge = int(compliance_charge(team) or 0) - filler_charge
        # Applicable ceiling mirrors the day gate: cap+10% in the
        # Jul 1-Sep 30 summer window, hard cap after, + LTIR relief
        # either way. Ignoring summer flagged every September camp
        # payroll as a cap_over ERROR (2026-12-29 audit).
        summer = bool(bd.get("summer_window"))
        ceiling = int(bd.get("summer_ceiling", bd["cap"])) + ltir
        # Cause split for raw-over: the year playtest blamed LTIR for
        # 18-27 raw-over clubs while median LTIR relief was $0 -- the
        # gap was waiver-wire expected-buried discount (raw counts
        # wire men full, gate counts buried) plus filler exemption.
        wire_discount = max(0, int(bd["total"]) - filler_charge
                            - gate_charge)
        summary.update(cap=int(bd["cap"]), cap_total=int(bd["total"]),
                       cap_space=int(bd["space"]),
                       compliance_charge=gate_charge,
                       ltir_relief=ltir, filler_charge=filler_charge,
                       wire_discount=wire_discount,
                       floor=int(bd.get("floor", 0)),
                       floor_space=int(bd.get("floor_space", 0)))
        if gate_charge > ceiling:
            col.add("cap_over", tname,
                    f"day-gate cap charge ${gate_charge:,} is "
                    f"${gate_charge - ceiling:,} over the effective "
                    f"ceiling ${ceiling:,} (cap ${int(bd['cap']):,} + "
                    f"LTIR relief ${ltir:,}; raw total "
                    f"${int(bd['total']):,}, filler charge excluded "
                    f"${filler_charge:,}, wire discount "
                    f"${wire_discount:,})",
                    gate_charge=gate_charge, ceiling=ceiling,
                    over_by=gate_charge - ceiling,
                    ltir_relief=ltir, wire_discount=wire_discount)
        elif bd.get("over_cap") and not summer:
            col.add("cap_over_raw_relief", tname,
                    f"raw cap total ${int(bd['total']):,} is over the "
                    f"${int(bd['cap']):,} cap but day-gate compliant "
                    f"(gate charge ${gate_charge:,}, LTIR relief "
                    f"${ltir:,}, wire discount ${wire_discount:,}, "
                    f"filler charge ${filler_charge:,})",
                    cap_total=int(bd["total"]), gate_charge=gate_charge,
                    ltir_relief=ltir, wire_discount=wire_discount,
                    filler_charge=filler_charge)
        if bd.get("under_floor"):
            col.add("under_floor", tname,
                    f"payroll ${int(bd['total']):,} is "
                    f"${int(bd['floor']) - int(bd['total']):,} under the "
                    f"${int(bd['floor']):,} salary floor",
                    cap_total=int(bd["total"]), floor=int(bd["floor"]),
                    under_by=int(bd["floor"]) - int(bd["total"]))
    except Exception as e:
        col.add("checker_error", tname, f"cap check raised: {e!r}")

    return summary


def _nhl_teams(league):
    teams = list(getattr(league, "teams", None) or [])
    nhl = [t for t in teams
           if str(getattr(t, "league_name", "") or "")
           in ("", "National Hockey League")]
    # Custom/expansion leagues may label clubs differently; if the NHL
    # filter would drop everything, check what there is.
    return nhl or teams


def check_league(league, on_date=None, phase="regular", teams=None,
                 severities=None, check_free_agents=True):
    """Check every NHL club. Returns a JSON-able result dict:

    {ok, date, phase, teams_checked, errors, warnings,
     violations: [{code, severity, team, detail, values}],
     summaries:  [{team, dressable_skaters, ..., cap_space, ...}]}
    """
    col = _Collector(phase, severities)
    clubs = list(teams) if teams is not None else _nhl_teams(league)
    summaries = []
    owner = {}  # player id -> (team, bucket), for cross-club duplicates
    for team in clubs:
        summaries.append(_check_team(team, col, on_date=on_date))
        tname = _team_name(team)
        for bucket in ("roster", "ahl_roster", "prospects"):
            for p in list(getattr(team, bucket, None) or []):
                key = _pid(p)
                prev = owner.get(key)
                if prev and prev[0] != tname:
                    col.add("duplicate_player", tname,
                            f"{_name(p)} (id {key}) also belongs to "
                            f"{prev[0]} ({prev[1]})",
                            player=_name(p), player_id=key,
                            other_team=prev[0])
                elif prev is None:
                    owner[key] = (tname, bucket)
    if check_free_agents:
        for pool_name in ("free_agents", "draft_prospects",
                          "undrafted_pool", "draft_reentries"):
            for p in list(getattr(league, pool_name, None) or []):
                key = _pid(p)
                if key in owner:
                    col.add("duplicate_player", owner[key][0],
                            f"{_name(p)} (id {key}) is on {owner[key][0]} "
                            f"({owner[key][1]}) and in {pool_name}",
                            player=_name(p), player_id=key,
                            other_team=pool_name)
                else:
                    # Register pool members too: FA-vs-FA and
                    # draft-vs-FA duplicates were invisible before.
                    owner[key] = (pool_name, pool_name)
    # League-level long-run bounds + champion-repeat guard: a decided
    # bracket surviving into a new season_year re-crowns its champion.
    try:
        fa = list(getattr(league, "free_agents", None) or [])
        if len(fa) > 1200:
            col.add("fa_pool_over", "league",
                    f"{len(fa)} free agents (max 1200)", fa=len(fa))
        sy = int(getattr(league, "season_year", 0) or 0)
        py = getattr(league, "draft_prospects_year", None)
        if getattr(league, "draft_prospects", None) and py and int(py) < sy:
            col.add("draft_pool_stale", "league",
                    f"draft pool year {py} < season {sy}",
                    pool_year=int(py), season_year=sy)
        dp = list(getattr(league, "draft_prospects", None) or [])
        if len(dp) > 700:  # initial DB class 450, generated 224;
            # >700 means classes are accumulating, not replacing
            col.add("draft_pool_over", "league",
                    f"{len(dp)} draft prospects (initial 450, gen 224)",
                    draft_pool=len(dp))
        und = list(getattr(league, "undrafted_pool", None) or [])
        if len(und) > 200:  # prune_long_run caps at 160 at rollover
            col.add("undrafted_pool_over", "league",
                    f"{len(und)} undrafted (rollover cap 160)",
                    undrafted=len(und))
        re_ = list(getattr(league, "draft_reentries", None) or [])
        if len(re_) > 200:
            col.add("draft_reentries_over", "league",
                    f"{len(re_)} draft re-entries (bound 200)",
                    draft_reentries=len(re_))
        bracket = getattr(league, "playoff_bracket", None)
        champ = getattr(bracket, "stanley_cup_champion", None)
        cleared = getattr(league, "_last_cleared_bracket_year", None)
        # Calendar rule, not just post-clear bookkeeping: a decided
        # bracket still standing in Sep+ is last season's champion
        # (the repeat-crown shape). The old check only fired after a
        # clear had already happened, i.e. never for a failed prune.
        _month = getattr(on_date, "month", None)
        if champ is not None and (
                (_month is not None and _month >= 9)
                or (cleared is not None and int(cleared) >= sy - 1)):
            col.add("stale_champion_bracket", "league",
                    "decided bracket survived rollover", season_year=sy)
    except Exception as e:
        col.add("checker_error", "league", f"long-run check raised: {e!r}")
    errors = sum(1 for v in col.violations if v["severity"] == ERROR)
    return {
        "ok": errors == 0,
        "date": str(on_date) if on_date is not None else None,
        "phase": phase,
        "teams_checked": len(clubs),
        "errors": errors,
        "warnings": len(col.violations) - errors,
        "violations": col.violations,
        "summaries": summaries,
    }


def check_team(team, on_date=None, phase="regular", severities=None):
    """Single-club convenience wrapper around check_league's per-team pass."""
    col = _Collector(phase, severities)
    summary = _check_team(team, col, on_date=on_date)
    errors = sum(1 for v in col.violations if v["severity"] == ERROR)
    return {"ok": errors == 0,
            "date": str(on_date) if on_date is not None else None,
            "phase": phase, "teams_checked": 1, "errors": errors,
            "warnings": len(col.violations) - errors,
            "violations": col.violations, "summaries": [summary]}


def format_report(result, include_warnings=True):
    lines = [f"invariants {result.get('date') or ''} "
             f"phase={result.get('phase')} "
             f"teams={result.get('teams_checked')} "
             f"errors={result.get('errors')} "
             f"warnings={result.get('warnings')}"]
    for v in result.get("violations", []):
        if v["severity"] == WARN and not include_warnings:
            continue
        lines.append(f"  {v['severity'].upper():5s} {v['team']} "
                     f"[{v['code']}] {v['detail']}")
    return "\n".join(lines)


def assert_league_ok(league, **kwargs):
    """QA gate: raise AssertionError listing every error violation."""
    result = check_league(league, **kwargs)
    if not result["ok"]:
        raise AssertionError(format_report(result, include_warnings=False))
    return result


class InvariantTracker:
    """Soak-side dedupe: a violation that persists for 90 days is one
    finding with a day count, not 90 log lines."""

    def __init__(self):
        self._active = {}       # key -> {violation, first_seen, days}
        self._resolved = []
        self.days = 0
        self.max_errors = 0

    @staticmethod
    def _key(v):
        return (v["team"], v["code"],
                str(v["values"].get("player_id")
                    or v["values"].get("player") or ""))

    def record(self, result):
        """Feed one day's check_league result; returns
        {new: [...], resolved: [...], persistent: [...]} violations."""
        self.days += 1
        self.max_errors = max(self.max_errors, result.get("errors", 0))
        today = {}
        for v in result.get("violations", []):
            today.setdefault(self._key(v), v)
        new, persistent = [], []
        for key, v in today.items():
            if key in self._active:
                self._active[key]["days"] += 1
                self._active[key]["violation"] = v
                persistent.append(v)
            else:
                self._active[key] = {"violation": v,
                                     "first_seen": result.get("date"),
                                     "days": 1}
                new.append(v)
        resolved = []
        for key in [k for k in self._active if k not in today]:
            entry = self._active.pop(key)
            entry["resolved_on"] = result.get("date")
            self._resolved.append(entry)
            resolved.append(entry["violation"])
        return {"new": new, "resolved": resolved, "persistent": persistent}

    def summary(self):
        by_code = Counter()
        for entry in list(self._active.values()) + self._resolved:
            by_code[entry["violation"]["code"]] += 1
        lines = [f"invariant tracker: {self.days} day(s) checked, "
                 f"max errors/day {self.max_errors}, "
                 f"{len(self._active)} active, "
                 f"{len(self._resolved)} resolved"]
        for code, n in sorted(by_code.items()):
            lines.append(f"  {code}: {n} distinct finding(s)")
        for entry in sorted(self._active.values(),
                            key=lambda e: -e["days"]):
            v = entry["violation"]
            lines.append(f"  ACTIVE {entry['days']}d since "
                         f"{entry['first_seen']} {v['severity']} "
                         f"{v['team']} [{v['code']}] {v['detail']}")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI / selftest
# ---------------------------------------------------------------------------
def _selftest():
    from types import SimpleNamespace as NS

    def player(pid, pos, salary=4_000_000, **kw):
        p = NS(id=pid, full_name=f"P{pid}",
               primary_position=NS(value=pos),
               contract=NS(salary=salary, years_remaining=2, two_way=False),
               is_injured=False, ir_status="None", season_ineligible=False,
               emergency_filler=False, on_waivers=False)
        for k, v in kw.items():
            setattr(p, k, v)
        p.overall_rating = lambda: getattr(p, "_ovr", 80)
        return p

    def club(name, skaters=20, goalies=2, salary=4_000_000, start=0):
        roster = [player(start + i, "C", salary) for i in range(skaters)]
        roster += [player(start + 100 + i, "G", salary)
                   for i in range(goalies)]
        return NS(team_name=name, league_name="National Hockey League",
                  roster=roster, ahl_roster=[], prospects=[], lineup={},
                  salary_cap=104_000_000)

    healthy = club("Healthy", start=0)          # 22 x $4M = $88M: in band
    short = club("Short", skaters=16, start=1000)   # dress short, no cover
    rich = club("Rich", salary=6_000_000, start=2000)  # $132M: over cap
    poor = club("Poor", salary=2_000_000, start=3000)  # $44M: under floor
    league = NS(teams=[healthy, short, rich, poor], free_agents=[])
    result = check_league(league, on_date="2026-10-15")
    print(format_report(result))
    codes = {(v["team"], v["code"]) for v in result["violations"]}
    assert ("Short", "dress_short_uncoverable") in codes, codes
    assert ("Rich", "cap_over") in codes, codes
    assert ("Poor", "under_floor") in codes, codes
    assert not [v for v in result["violations"] if v["team"] == "Healthy"]
    assert not result["ok"] and result["errors"] >= 3
    # Preseason softens dress/floor, cap stays hard.
    pre = check_league(league, phase="preseason")
    sev = {(v["team"], v["code"]): v["severity"] for v in pre["violations"]}
    assert sev[("Short", "dress_short_uncoverable")] == WARN
    assert sev[("Poor", "under_floor")] == WARN
    assert sev[("Rich", "cap_over")] == ERROR
    # Tracker dedupes a persistent finding.
    tracker = InvariantTracker()
    d1 = tracker.record(result)
    d2 = tracker.record(check_league(league, on_date="2026-10-16"))
    assert len(d1["new"]) == len(result["violations"]) and not d2["new"]
    assert len(d2["persistent"]) == len(result["violations"])
    print(tracker.summary())
    print("SELFTEST PASS")
    return 0


def _generate(size, seed):
    import random
    random.seed(seed)
    from database_generator import generate_database
    league = generate_database(size)
    result = check_league(league, on_date="day-one", phase="preseason")
    print(format_report(result))
    worst = sorted(result["summaries"],
                   key=lambda s: s.get("cap_space", 0))[:3]
    for s in worst:
        print(f"  tightest: {s['team']} cap_space "
              f"${s.get('cap_space', 0) / 1e6:.2f}M dress "
              f"{s.get('dressable_skaters')}+{s.get('dressable_goalies')} "
              f"active {s.get('active_roster')} spc {s.get('spc')}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--generate", metavar="SIZE",
                    help="generate a league (e.g. Small) and check day one")
    ap.add_argument("--seed", type=int, default=20261223)
    args = ap.parse_args()
    if args.generate:
        raise SystemExit(_generate(args.generate, args.seed))
    raise SystemExit(_selftest())
