"""v92 rollover warnings regression (seed29 16 / seed30 47 vs prior 0/4).

Roots pinned here:
  1. _dressable_counts counted waiver-wire bodies as dressable while
     is_available/_lineup_available/active-count exclude them, so
     ensure_legal under-summoned and clubs went dress-short when the
     wire cleared.
  2. ai_roster_compliance demote-to-23 skipped its dress guard on
     already-short clubs, demoting dressable skaters and summoning
     fillers for real NHLers; injured bodies counting active were
     never IR-stashed first.
  3. No final repair after sequential per-club rollover processing
     or post-rollover pipeline moves (callups superseding fillers,
     merit demotions stranding slots), and the FA pool was not
     re-bounded after July releases (fa_pool_over 1,461).
Salary floor stays deferred to Jul 2 by design (test_jul1_fa_preemption).
"""
import os
import sys
from datetime import date
from types import SimpleNamespace as NS

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_rollover_lines_roster_fill import P, team, skaters, dressed
from game_classes import PlayerPosition as PP
import roster_limits as rl


def _league(teams, fas=None):
    return NS(teams=teams, free_agents=fas or [], season_year=2027,
              waiver_list=[])


def test_wire_players_are_not_dressable():
    ros = skaters(8, 4) + [P(PP.GOALIE, 85), P(PP.GOALIE, 80)]
    wire = [P(PP.CENTER, 78, name=f"Wire{i}") for i in range(6)]
    for p in wire:
        p.on_waivers = True
    t = team("WireClub", ros + wire)
    assert rl.dressable_skaters(t) == 12
    assert not rl.can_dress_lineup(t)
    assert rl.lineup_shortfall(t) == (6, 0)


def test_short_club_ir_stash_recalls_instead_of_demote_and_filler():
    ros = skaters(10, 6, ovr=80) + [P(PP.GOALIE, 85), P(PP.GOALIE, 80)]
    for i in range(7):
        p = P(PP.CENTER, 78, name=f"Inj{i}")
        p.is_injured = True
        p.games_remaining_injured = 10
        p.injury_type = "knee"
        ros.append(p)
    ahl = [P(PP.CENTER, 72, 900_000, name=f"Farm{i}") for i in range(10)]
    t = team("ShortClub", ros, ahl=ahl)
    assert rl.dressable_skaters(t) == 16
    assert rl.active_roster_count(t) == 25
    done = rl.ai_roster_compliance(
        t, _league([t]), allow_fa_signings=False)
    assert done["demoted"] == 0, done
    assert rl.can_dress_lineup(t)
    assert rl.active_roster_count(t) <= 23
    assert not [p for p in t.roster if rl.is_emergency_filler(p)]


def test_offseason_repair_releases_fillers_and_scrubs_stale():
    from ai_team_management import AITeamManager
    ros = skaters(10, 4) + [P(PP.GOALIE, 84), P(PP.GOALIE, 80)]
    t = team("FillerClub", ros, ahl=[])
    lg = _league([t])
    rl.ai_roster_compliance(t, lg, allow_fa_signings=False)
    rl.ensure_team_lines_populated(t)
    assert sum(1 for p in t.roster if rl.is_emergency_filler(p)) == 4
    # Pipeline-style damage after the rollover scrub: callups up,
    # one dressed body demoted to the AHL.
    for i in range(4):
        t.roster.append(P(PP.CENTER, 76, 900_000, name=f"Call{i}"))
    victim = [p for p in dressed(t)
              if not rl.is_emergency_filler(p)][0]
    t.roster.remove(victim)
    t.ahl_roster.append(victim)
    assert [p for p in dressed(t) if p not in t.roster]
    mgr = AITeamManager.__new__(AITeamManager)
    mgr.team_strategies = {}
    mgr._league_ref = lg
    mgr._cap_system = None
    summary = mgr.offseason_roster_repair([t], lg, date(2027, 7, 1))
    assert summary["still_short"] == [], summary
    assert rl.can_dress_lineup(t)
    # 21 dressable with 4 fillers -> exactly the unneeded 3 released.
    assert sum(1 for p in t.roster if rl.is_emergency_filler(p)) == 1
    assert all(p in t.roster for p in dressed(t))


def test_rollover_prunes_fa_pool_to_bound():
    from ai_team_management import AITeamManager
    ai = team("AI Club", skaters(12, 6, salary=4_000_000)
              + [P(PP.GOALIE, 85, 4_000_000),
                 P(PP.GOALIE, 80, 4_000_000)])
    fas = [P(PP.CENTER, 70, 900_000, years=0, age=30, name=f"FA{i}")
           for i in range(1300)]
    lg = _league([ai], fas)
    mgr = AITeamManager.__new__(AITeamManager)
    mgr.team_strategies = {}
    mgr._league_ref = lg
    mgr._cap_system = None
    summary = mgr.rollover_roster_fill(
        [ai], lg.free_agents, date(2027, 7, 1), league=lg)
    assert summary["still_short"] == [], summary
    assert summary["fa_pruned"] == 100, summary
    assert len(lg.free_agents) == 1200


if __name__ == "__main__":
    for _name, _fn in sorted(list(globals().items())):
        if _name.startswith("test_") and callable(_fn):
            _fn()
            print(_name, "OK")
