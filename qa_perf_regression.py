#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Regression checks for the Dec24 perf/long-run lane:
form_cliques cache equivalence, filler reclaim/drop, result-detail
strip, scout-eye cache. Synthetic, fast, no sim. It checks that the
caches stay correct; it does not time anything."""
import os, random, sys, types
ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT); os.chdir(ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

fails = []
def check(name, cond):
    print(("PASS" if cond else "FAIL"), name)
    if not cond:
        fails.append(name)

import dressing_room as dr

def mkplayer(pid, nat, age, morale=70, captaincy="", tenure="2 years",
             birthplace="Toronto, ON", rels=None):
    p = types.SimpleNamespace(
        id=pid, full_name=f"P{pid}", nationality=nat, age=age,
        morale=morale, captaincy=captaincy, team_tenure=tenure,
        birthplace=birthplace, relationships=rels or {},
        teamwork=60, selfishness=40, aggressiveness=50, composure=60,
        base_controversy=20, ambition="", drafted_year=2020,
        draft_position="Round 2, Pick 5", leadership=60, reputation=40,
        primary_position=types.SimpleNamespace(value="C"))
    return p

rng = random.Random(3)
nats = ["Canada", "Sweden", "USA", "Finland"]
roster = [mkplayer(i, rng.choice(nats), rng.randint(19, 36),
                   morale=rng.randint(40, 95),
                   captaincy="C" if i == 0 else "",
                   rels={rng.randint(0, 22): rng.randint(-50, 90)})
          for i in range(23)]
team = types.SimpleNamespace(team_name="Test", roster=roster,
                             ahl_roster=[], staff=[])
c1 = dr.form_cliques(team)
c2 = dr.form_cliques(team)  # cache hit
check("clique cache stable", c1 == c2 and len(c1) >= 1)
# affinity equivalence: feature math == affinity()
ok = True
for i in range(23):
    for j in range(i + 1, 23):
        fa, fb = dr._affinity_features(roster[i]), dr._affinity_features(roster[j])
        rel = dr._relationship_score(roster[i], roster[j]) * 18
        if dr._affinity_from_features(fa, fb, rel) != dr.affinity(roster[i], roster[j]):
            ok = False
check("affinity feature math identical", ok)
# morale change: mood updates, grouping unchanged (join bar same band)
roster[0].morale = 30
c3 = dr.form_cliques(team)
check("clique mood live after morale change",
      bool(c3) and [c.get("mood") for c in c3] != [c.get("mood") for c in c1])
check("clique grouping unchanged by morale",
      [c["member_ids"] for c in c3] == [c["member_ids"] for c in c1])
# roster change invalidates
team.roster = roster[:-3]
c4 = dr.form_cliques(team)
check("clique regroups on roster change",
      bool(c4) and all(max(c["member_ids"]) < 20 for c in c4))

# --- filler reclaim / drop ---
import roster_limits as rl
from game_classes import PlayerPosition
short_team = types.SimpleNamespace(
    team_name="Short", roster=[], ahl_roster=[], prospects=[],
    staff=[], is_user_team=False)
# 16 skaters + 2 goalies dressed, 2 fillers stashed in farm
for i in range(16):
    p = mkplayer(100 + i, "Canada", 27)
    p.contract = types.SimpleNamespace(years_remaining=2, salary=900000)
    p.is_injured = False; p.season_ineligible = False; p.ir_status = "None"
    short_team.roster.append(p)
for i in range(2):
    p = mkplayer(200 + i, "Canada", 27)
    p.primary_position = types.SimpleNamespace(value="G")
    p.contract = types.SimpleNamespace(years_remaining=2, salary=900000)
    p.is_injured = False; p.season_ineligible = False; p.ir_status = "None"
    short_team.roster.append(p)
fillers = [rl.make_emergency_filler(PlayerPosition.CENTER, rng)
           for _ in range(2)]
short_team.ahl_roster.extend(fillers)
check("short before reclaim", not rl.can_dress_lineup(short_team))
rep = rl.ensure_legal_lineup(short_team, league=None)
check("fillers reclaimed, none minted",
      rl.can_dress_lineup(short_team)
      and len(rep.get("reclaimed_fillers") or []) == 2
      and not rep.get("summoned"))
# healthy club: farm fillers dropped by release_unneeded_fillers
short_team.ahl_roster.append(
    rl.make_emergency_filler(PlayerPosition.CENTER, rng))
n = rl.release_unneeded_fillers(short_team)
check("farm filler dropped when healthy",
      n >= 1 and not any(getattr(p, "emergency_filler", False)
                         for p in short_team.ahl_roster))

# --- result detail strip (save serializer helper) ---
from save_load_system import GameSaveManager
mgr = GameSaveManager.__new__(GameSaveManager)
results = [{"home_team": "A", "away_team": "B", "home_score": 3,
            "game_stats": {"1": {"g": 1}}, "event_log": [1, 2, 3]}
           for _ in range(300)]
mgr.game_manager = types.SimpleNamespace(game_results=results)
out = mgr._serialize_game_results()
check("save strip: old detail gone, recent kept, live untouched",
      "game_stats" not in out[0] and "game_stats" in out[-1]
      and "game_stats" in results[0] and len(out) == 300
      and out[0]["home_score"] == 3)

# --- scout eye cache ---
import scouting_profiles as sp
staff = [types.SimpleNamespace(
    role=types.SimpleNamespace(name="HEAD_SCOUT"),
    judging_player_ability=80, id="s1", full_name="Scout One")]
steam = types.SimpleNamespace(team_name="S", staff=staff, roster=[],
                              ahl_roster=[], prospects=[])
# sid is the stable scout identity (name|role|club), not the uuid
# staff id -- uuids differ per process and seeded belief noise
# from them broke advance determinism (qa_beta8_perf).
check("team_scout value",
      sp.team_scout(steam) == (16, "Scout One|HEAD_SCOUT|S"))
staff[0].judging_player_ability = 40
check("team_scout cache invalidates on JPA change",
      sp.team_scout(steam) == (8, "Scout One|HEAD_SCOUT|S"))
p = mkplayer(999, "Canada", 25)
check("is_own_player false/true",
      not sp.is_own_player(p, steam)
      and (steam.roster.append(p) or sp.is_own_player(p, steam)))

print("FAILURES:", fails if fails else "none")
sys.exit(1 if fails else 0)
