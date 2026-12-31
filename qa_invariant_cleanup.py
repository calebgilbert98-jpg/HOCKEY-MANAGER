#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Invariant/nonfatal cleanup regression (Dec24 lane).

Covers root causes behind gate-playtest error-days:
 duplicate_player (add_player copy-append), ahl_over_hard (enforcement
 timing + filler inflow), active_roster_over (IR/filler demote picks),
 under_floor (raw-len fullness), db_manager AttributeError,
 career training SimpleNamespace.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.chdir(os.path.dirname(os.path.abspath(__file__)))

fails = []
def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        fails.append(name)

from game_classes import Team, Player, PlayerPosition, Contract

def mk(name, pos=PlayerPosition.CENTER, sal=1_000_000, ovr=70):
    p = Player(name, "Test", age=25, primary_position=pos)
    p.contract = Contract(salary=sal, years_remaining=2)
    for a in ("skating", "shooting", "passing", "checking", "defense",
              "hockey_iq"):
        if hasattr(p, a):
            setattr(p, a, ovr)
    return p

def team(name="Test Club"):
    t = Team(name, "Eastern", "Atlantic", "Test")
    t.roster, t.ahl_roster, t.prospects = [], [], []
    return t

# 1. add_player is a move, never a copy
t = team(); p = mk("Dup")
t.add_player(p, "ahl"); t.add_player(p, "ahl")
check("add same bucket twice = one copy", t.ahl_roster.count(p) == 1)
t.add_player(p, "roster")
check("add other bucket moves", p in t.roster and p not in t.ahl_roster)
t.ahl_roster.append(p); t.ahl_roster.append(p)  # pre-existing dup
t.remove_player(p)
check("remove_player drops all copies",
      p not in t.roster and p not in t.ahl_roster)
t.add_player(p, "ahl"); t.ahl_roster.append(p)
t.add_player(p, "ahl")
check("add heals pre-existing same-bucket dup",
      t.ahl_roster.count(p) == 1)

# 2. pipeline _move_lists removes all copies
from pipeline_live import _move_lists
t2 = team(); q = mk("Pipe")
t2.ahl_roster += [q, q]; t2.prospects.append(q)
_move_lists(t2, q, "roster")
check("_move_lists single copy in dest only",
      t2.roster.count(q) == 1 and q not in t2.ahl_roster
      and q not in t2.prospects)

# 3. AHL hard-cap enforcement: >34 trims to 34, dup/filler healed
from types import SimpleNamespace as NS
import ahl_system
t3 = team("Farm Club")
t3.ahl_roster = [mk(f"F{i}", ovr=60 + i % 20) for i in range(38)]
dup = t3.ahl_roster[0]; t3.ahl_roster.append(dup)
filler = mk("Fill", ovr=58); filler.emergency_filler = True
t3.ahl_roster.append(filler)
league = NS(teams=[t3], free_agents=[], season_year=2026,
            draft_prospects=[], undrafted_pool=[])
ahl_system.enforce_long_run_bounds(league)
ids = [p.id for p in t3.ahl_roster]
check("ahl hard trim to <=34", len(t3.ahl_roster) <= 34,
      f"n={len(t3.ahl_roster)}")
check("ahl dup healed", len(set(ids)) == len(ids))
check("ahl filler dropped",
      not any(getattr(p, "emergency_filler", False)
              for p in t3.ahl_roster))

# 4. active_roster_over: compliance demotes active bodies, not IR/filler
import roster_limits as rl
t4 = team("Fat Club")
for i in range(18):
    t4.roster.append(mk(f"S{i}", sal=2_000_000))
for i in range(2):
    t4.roster.append(mk(f"G{i}", PlayerPosition.GOALIE, sal=2_000_000))
for i in range(5):  # active extras -> 25 active
    t4.roster.append(mk(f"X{i}", sal=800_000))
ir = mk("IRGuy", sal=700_000); ir.ir_status = "IR"; ir.is_injured = True
t4.roster.append(ir)
fil = mk("Fil", sal=775_000, ovr=58); fil.emergency_filler = True
t4.roster.append(fil)
check("setup active=25", rl.active_roster_count(t4) == 25,
      str(rl.active_roster_count(t4)))
done = rl.ai_roster_compliance(t4, league=NS(teams=[t4],
                                             free_agents=[]))
check("ai compliance back to 23 active",
      rl.active_roster_count(t4) <= 23,
      f"active={rl.active_roster_count(t4)} done={done}")
check("IR guy not demoted", ir in t4.roster)
check("filler not in farm", fil not in t4.ahl_roster)

# 5. _trim_roster_to_best_23 ignores IR/filler raw length
from ai_team_management import AITeamManager, _counts_active
mgr = AITeamManager.__new__(AITeamManager)
t5 = team("Trim Club")
for i in range(23):
    t5.roster.append(mk(f"A{i}"))
for i in range(3):
    x = mk(f"IR{i}", ovr=50); x.ir_status = "LTIR"; x.is_injured = True
    t5.roster.append(x)
f5 = mk("F5", ovr=55); f5.emergency_filler = True; t5.roster.append(f5)
n = mgr._trim_roster_to_best_23(t5, None)
check("trim no-op when active=23 raw=27", n == 0 and f5 in t5.roster,
      f"n={n}")
t5.roster.append(mk("Extra", ovr=60))
n = mgr._trim_roster_to_best_23(t5, None)
check("trim demotes 1 active, filler stays",
      n == 1 and f5 in t5.roster and f5 not in t5.ahl_roster)

# 6. under_floor: raw roster 26 (4 IR) but active 22 -> sign, don't bail
from salary_cap_system import cap_breakdown
t6 = team("Poor Club")
t6.salary_cap = 104_000_000
for i in range(16):
    t6.roster.append(mk(f"P{i}", sal=4_200_000))
for i in range(2):
    t6.roster.append(mk(f"PG{i}", PlayerPosition.GOALIE,
                        sal=4_200_000))                    # $75.6M active
for i in range(8):
    x = mk(f"PIR{i}", sal=100_000); x.ir_status = "IR"
    x.is_injured = True; t6.roster.append(x)               # raw 26
fa = mk("FloorFA", sal=900_000)
for a in ("skating", "shooting", "passing", "checking", "defense",
          "hockey_iq"):
    if hasattr(fa, a):
        setattr(fa, a, 85)
_fas = [fa] + [mk(f"FloorFA{i}", sal=900_000) for i in range(6)]
lg6 = NS(teams=[t6], free_agents=_fas, season_year=2026, rivalries=[])
mgr._league_ref = lg6; mgr.team_strategies = {}
bd = cap_breakdown(t6)
check("setup under floor", bool(bd.get("under_floor")),
      f"total={bd['total']/1e6:.1f}M floor={bd['floor']/1e6:.1f}M")
from datetime import date as _date
made = mgr._enforce_salary_floor(t6, lg6.free_agents, _date(2026,10,15))
bd2 = cap_breakdown(t6)
check("floor signing made despite raw 26",
      made >= 1 and not bd2.get("under_floor"),
      f"made={made} total={bd2['total']/1e6:.1f}M")


# 6b. tiny shortfall, full roster, FA ask <= worst salary (Seattle trap)
t7 = team("Tiny Club"); t7.salary_cap = 104_000_000
for i in range(21):
    t7.roster.append(mk(f"T{i}", sal=3_650_000))
for i in range(2):
    t7.roster.append(mk(f"TG{i}", PlayerPosition.GOALIE, sal=650_000))
# total 77.95M, floor 78M, active 23, worst 650k
fa7 = mk("TinyFA", sal=800_000, ovr=60)
lg7 = NS(teams=[t7], free_agents=[fa7], season_year=2026, rivalries=[])
mgr._league_ref = lg7
bd = cap_breakdown(t7)
check("setup tiny under floor", bool(bd.get("under_floor")),
      f"total={bd['total']/1e6:.2f}M")
made = mgr._enforce_salary_floor(t7, lg7.free_agents, _date(2026, 11, 15))
bd2 = cap_breakdown(t7)
check("tiny shortfall fixed by overpay signing",
      made >= 1 and not bd2.get("under_floor"),
      f"made={made} total={bd2['total']/1e6:.2f}M")

# 7. db_manager optimize_performance exists on aliased class
from database_manager import DatabaseManager
dbm = DatabaseManager.__new__(DatabaseManager)
dbm.all_players, dbm.free_agents, dbm.draft_eligibles = {}, [], []
r = dbm.optimize_performance()
check("db_manager.optimize_performance", isinstance(r, dict))
check("db_manager.get_performance_report",
      "DatabaseManager" in dbm.get_performance_report())

# 8. career shim training plain-data (headless GameManager init)
try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from game_manager import GameManager
    gm = GameManager()
    fx = gm.career.training.weekly_effects()
    check("career.training.weekly_effects neutral",
          fx["development_mult"] == 1.0 and fx["notes"] == [])
    check("career shim attrs", gm.career.press_history == []
          and gm.career.sack_announced is False)
    check("gm.db_manager attr path", hasattr(gm, "db_manager"))
except Exception as e:
    check("career shim (GameManager init)", False, repr(e))

print(f"\n{len(fails)} FAILURES" if fails else "\nALL PASS")
raise SystemExit(1 if fails else 0)
