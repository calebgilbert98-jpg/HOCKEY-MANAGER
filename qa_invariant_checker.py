#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""QA for invariant_checker.py (daily dress/cap/roster checker).

Synthetic clubs per violation code (dress recallable vs uncoverable,
23-man, 50-SPC, cap day-gate math incl. LTIR/filler relief, floor,
duplicates within/across/free-agent pool, lineup sanity, filler sanity,
contract sanity), phase/severity overrides, tracker dedupe/resolution,
never-raises on junk input, and a generated Small league day-one pass
(errors must be 0; dress_short_recallable warnings are reported, they
are the known 17+3 day-one shape).

Run: python3 qa_invariant_checker.py   (exit 0 = all pass)
"""
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from invariant_checker import (InvariantTracker, assert_league_ok,
                               check_league, check_team, format_report)

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else 'FAIL'} {name}"
          + (f" -- {detail}" if detail and not cond else ""))


def player(pid, pos="C", salary=4_000_000, **kw):
    p = NS(id=pid, full_name=f"P{pid}", primary_position=NS(value=pos),
           contract=NS(salary=salary, years_remaining=2, two_way=False),
           is_injured=False, ir_status="None", season_ineligible=False,
           emergency_filler=False, on_waivers=False)
    for k, v in kw.items():
        setattr(p, k, v)
    p.overall_rating = lambda: getattr(p, "_ovr", 80)
    return p


def club(name, skaters=20, goalies=2, salary=4_000_000, start=0, **kw):
    roster = [player(start + i, "C", salary) for i in range(skaters)]
    roster += [player(start + 100 + i, "G", salary) for i in range(goalies)]
    team = NS(team_name=name, league_name="National Hockey League",
              roster=roster, ahl_roster=[], prospects=[], lineup={},
              salary_cap=104_000_000)
    for k, v in kw.items():
        setattr(team, k, v)
    return team


def codes(result, team=None):
    return {v["code"] for v in result["violations"]
            if team is None or v["team"] == team}


print("== healthy / dress ==")
healthy = club("Healthy", start=0)  # 22 x $4M = $88M, dresses 20+2
r = check_team(healthy)
check("healthy club ok, no violations", r["ok"] and not r["violations"],
      format_report(r))
check("summary carries dress/cap numbers",
      r["summaries"][0]["dressable_skaters"] == 20
      and r["summaries"][0]["cap_space"] == 16_000_000)

short = club("Short", skaters=16, salary=4_500_000, start=1000)
r = check_team(short)
check("short + no AHL cover = dress_short_uncoverable error",
      "dress_short_uncoverable" in codes(r) and not r["ok"])

short_cov = club("ShortCov", skaters=16, salary=4_500_000, start=2000)
short_cov.ahl_roster = [player(2900 + i, "C", 1_000_000) for i in range(3)]
r = check_team(short_cov)
check("short + recallable cover = warning only",
      codes(r) == {"dress_short_recallable"} and r["ok"], format_report(r))

# 17 skaters + 3 goalies, 3 injured on IR (slots free): the
# generated-league day-one shape, coverable by one recall.
swap = club("Swap", skaters=17, goalies=3, salary=4_400_000, start=3000)
swap.roster += [player(3200 + i, "C", 4_400_000, is_injured=True,
                       ir_status="IR")
                for i in range(3)]  # dressable 17+3, active 20
swap.ahl_roster = [player(3900, "C", 1_000_000)]
r = check_team(swap)
check("17+3 with IR slots coverable by recall",
      "dress_short_recallable" in codes(r), format_report(r))

print("== roster limits ==")
fat = club("Fat", skaters=22, goalies=2, salary=3_800_000, start=4000)
check("24 active = active_roster_over",
      "active_roster_over" in codes(check_team(fat)))
check("24 active is fine in camp, not once the season starts",
      check_team(fat, phase="preseason")["ok"]
      and not check_team(fat, phase="regular")["ok"])
spc = club("Spc", start=5000)
spc.ahl_roster = [player(5900 + i, "C", 800_000) for i in range(30)]
check("52 SPC = spc_over", "spc_over" in codes(check_team(spc)))

print("== cap / floor day-gate math ==")
rich = club("Rich", salary=6_000_000, start=6000)
check("over cap = cap_over error",
      "cap_over" in codes(check_team(rich)))
poor = club("Poor", salary=2_000_000, start=7000)
check("under floor = under_floor error",
      "under_floor" in codes(check_team(poor)))

# Raw over, but LTIR relief covers it: warning, not error. One $10M
# skater on LTIR (relief $10M, cannot dress), rest $4.6M x 21 = $96.6M;
# raw total $106.6M > $104M cap, gate charge $106.6M <= $114M ceiling.
ltir = club("Ltirs", skaters=20, salary=4_600_000, start=8000)
ltir.roster[0].contract.salary = 10_000_000
ltir.roster[0].ir_status = "LTIR"
ltir.roster[0].is_injured = True
r = check_team(ltir)
check("LTIR relief: cap_over_raw_relief warn, no cap_over",
      "cap_over_raw_relief" in codes(r) and "cap_over" not in codes(r)
      and r["ok"], format_report(r))

# Emergency filler charge is cap-exempt at the gate.
fill = club("Fill", skaters=19, salary=4_900_000, start=9000)  # $102.9M
fill.roster.append(player(9900, "C", 775_000, emergency_filler=True,
                          _ovr=60))
fill.roster[0].contract.salary = 6_000_000  # raw $104.675M, gate $103.9M
r = check_team(fill)
check("filler charge excluded from gate (no cap_over)",
      "cap_over" not in codes(r), format_report(r))
check("unneeded filler flagged (dresses 19+2 without it)",
      "filler_unneeded" in codes(r))
fill.roster[-1]._ovr = 90
check("filler over overall cap flagged",
      "filler_overall_over_cap" in codes(check_team(fill)))

print("== duplicates / lineup / contracts ==")
dup = club("Dup", start=10000)
dup.ahl_roster = [dup.roster[0]]
check("same player NHL+AHL = duplicate_player",
      "duplicate_player" in codes(check_team(dup)))
a, b = club("A", start=11000), club("B", start=12000)
b.roster[0] = a.roster[0]
league = NS(teams=[a, b], free_agents=[a.roster[1]])
r = check_league(league)
check("cross-club + free-agent duplicates flagged",
      sum(1 for v in r["violations"]
          if v["code"] == "duplicate_player") >= 2, format_report(r))

lu = club("Lineup", start=13000)
lu.lineup = {"F1_C": lu.roster[0], "F1_LW": lu.roster[0],
             "F2_C": player(13999), "G1": lu.roster[-1]}
lu.roster[0].is_injured = True
r = check_team(lu)
check("lineup duplicate / not-on-roster / unavailable flagged",
      {"lineup_duplicate", "lineup_not_on_roster",
       "lineup_unavailable"} <= codes(r), format_report(r))

bad = club("Bad", start=14000)
bad.roster[0].contract.years_remaining = -1
bad.roster[1].contract.salary = 0
bad.roster[2].contract.salary = 25_000_000
r = check_team(bad)
check("contract sanity codes",
      {"contract_negative_years", "contract_salary_nonpositive",
       "contract_salary_over_max"} <= codes(r), format_report(r))

print("== phase / severity / junk ==")
r = check_team(short, phase="offseason")
check("offseason downgrades dress to warn",
      all(v["severity"] == "warn" for v in r["violations"]
          if v["code"] == "dress_short_uncoverable"))
r = check_team(rich, severities={"cap_over": "warn"})
check("severity override honoured", r["ok"] and r["warnings"] >= 1)
r = check_league(NS(teams=[None, NS()], free_agents=None))
check("junk teams never raise", isinstance(r["violations"], list))
try:
    assert_league_ok(NS(teams=[rich], free_agents=[]))
    check("assert_league_ok raises on error", False)
except AssertionError as e:
    check("assert_league_ok raises on error", "cap_over" in str(e))
check("assert_league_ok passes healthy",
      assert_league_ok(NS(teams=[healthy], free_agents=[]))["ok"])

print("== tracker ==")
tracker = InvariantTracker()
league = NS(teams=[club("Short", skaters=16, salary=4_500_000,
                        start=1000)], free_agents=[])
d1 = tracker.record(check_league(league, on_date="2026-10-15"))
d2 = tracker.record(check_league(league, on_date="2026-10-16"))
league.teams[0].roster += [player(1500 + i, "C", 4_500_000)
                           for i in range(2)]
d3 = tracker.record(check_league(league, on_date="2026-10-17"))
check("tracker new/persistent/resolved",
      len(d1["new"]) == 1 and not d2["new"]
      and len(d2["persistent"]) == 1 and len(d3["resolved"]) == 1,
      tracker.summary())
check("tracker summary counts days", "3 day(s)" in tracker.summary())

print("== generated league day one ==")
import random
random.seed(20261223)
from database_generator import generate_database
league = generate_database("Small")
r = check_league(league, on_date="day-one", phase="preseason")
print(format_report(r))
check("generated league: 32 NHL clubs checked", r["teams_checked"] == 32)
check("generated league day-one: 0 errors", r["errors"] == 0,
      format_report(r, include_warnings=False))
check("no duplicate players in generated league",
      "duplicate_player" not in codes(r))

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
