"""Waiver-wire players never dress (residual after Jul 1 rollover fix).

Census after rollover_roster_fill landed: 46 waiver-wire players
still dressed league-wide. Root: roster_limits._lineup_available /
_injured_fillable never checked on_waivers, unlike is_available and
ir_system.dress_eligible -- so scrub kept a player waived during
rollover compliance/floor demotions in his slot, the coach-upgrade
pool could promote a wire scratch into the lines, and several
line-builders (backend fallback, quick_sim.best_lines, coach role
requests, play-hurt load management, native auto-populate trigger)
had the same hole. On the wire he is in transit to the AHL; he
cannot dress, and no builder may pick him even as the last body
(empty slot is honest).

Pinned here as a census across every dressing path, plus a
multi-club rollover census: waiver-dressed slots == 0 everywhere.
"""
import os
import sys
from datetime import date
from types import SimpleNamespace as NS

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from game_classes import PlayerPosition as PP
import roster_limits as rl

_n = [0]


def P(pos, ovr=80, salary=1_000_000, years=2, age=27, name=None):
    _n[0] += 1
    return NS(
        id=_n[0], full_name=name or f"P{_n[0]}", primary_position=pos,
        age=age, team_name="", last_team_name="",
        is_injured=False, ir_status="None", season_ineligible=False,
        suspension_games_remaining=0, emergency_filler=False,
        on_waivers=False, waiver_days=0, retired=False,
        qo_extended=False, career_games=200, career_games_goalie=100,
        asking_salary=salary, condition=100.0, games_since_return=999,
        contract=NS(salary=salary, years_remaining=years, two_way=False,
                    signing_bonus=0, performance_bonus=0,
                    no_trade_clause=False, no_movement_clause=False,
                    entry_level=False, ahl_salary=0),
        overall_rating=lambda o=ovr: float(o))


class FakeTeam(NS):
    def add_player(self, player, roster_type="roster", force=False):
        lst = {"roster": self.roster, "ahl": self.ahl_roster,
               "ahl_roster": self.ahl_roster,
               "prospects": self.prospects}[roster_type]
        for other in (self.roster, self.ahl_roster, self.prospects):
            while player in other:
                other.remove(player)
        lst.append(player)
        player.team_name = self.team_name
        return True

    def remove_player(self, player):
        for lst in (self.roster, self.ahl_roster, self.prospects):
            while player in lst:
                lst.remove(player)
        player.team_name = "Free Agent"


def team(name, roster, ahl=None, cap=104_000_000, floor=60_000_000,
         human=False):
    return FakeTeam(
        team_name=name, league_name="National Hockey League",
        roster=list(roster), ahl_roster=list(ahl or []), prospects=[],
        lineup={}, line_control="coach", salary_cap=cap,
        salary_floor=floor, is_user_team=human, is_human_managed=False,
        retained_salary=[], buyout_cap_hits={})


def skaters(n_f=12, n_d=6, salary=4_000_000, ovr=82):
    ros = [P(PP.CENTER, ovr, salary) for _ in range(n_f // 3)]
    ros += [P(PP.LEFT_WING, ovr, salary) for _ in range(n_f // 3)]
    ros += [P(PP.RIGHT_WING, ovr, salary)
            for _ in range(n_f - 2 * (n_f // 3))]
    ros += [P(PP.LEFT_DEFENSE, ovr, salary) for _ in range(n_d // 2)]
    ros += [P(PP.RIGHT_DEFENSE, ovr, salary)
            for _ in range(n_d - n_d // 2)]
    return ros


def full_roster():
    return skaters() + [P(PP.GOALIE, 85, 5_000_000),
                        P(PP.GOALIE, 80, 2_000_000)]


def wire_player(pos=PP.CENTER, ovr=90, name="Wire Man", **kw):
    p = P(pos, ovr, name=name, **kw)
    p.on_waivers = True
    p.waiver_days = 2
    return p


def dressed(t):
    lu = t.lineup or {}
    out = []
    for row in lu.get("Forwards") or []:
        out += [p for p in row if p]
    for row in lu.get("Defense") or []:
        out += [p for p in row if p]
    out += [p for p in (lu.get("Goalies") or []) if p]
    for u in ("PP1", "PP2", "PK1", "PK2"):
        unit = lu.get(u)
        if isinstance(unit, dict):
            out += [p for p in (unit.get("Forwards") or []) if p]
            out += [p for p in (unit.get("Defense") or []) if p]
    return out


def wire_dressed(t):
    return [p for p in dressed(t) if getattr(p, "on_waivers", False)]


def test_scrub_drops_wire_dresses_signed_scratch():
    ros = full_roster()
    wire = wire_player(name="Wire Star")
    scratch = P(PP.CENTER, 78, 1_000_000, name="Signed Scratch")
    ros += [wire, scratch]
    t = team("AI Club", ros)
    rl.ensure_team_lines_populated(t)
    # Stale shape: wire star dressed at 1C + PP1.
    t.lineup["Forwards"][0][1] = wire
    t.lineup["F1_C"] = wire
    if isinstance(t.lineup.get("PP1"), dict):
        t.lineup["PP1"]["Forwards"][1] = wire
    _lu, fixed = rl.scrub_team_lineup(t)
    assert fixed >= 1
    assert wire_dressed(t) == []
    assert all(rl.is_available(p) for p in dressed(t))
    _lu2, fixed2 = rl.scrub_team_lineup(t)
    assert fixed2 == 0, fixed2  # idempotent


def test_coach_upgrade_never_promotes_wire_scratch():
    ros = skaters(ovr=80) + [P(PP.GOALIE, 85), P(PP.GOALIE, 80)]
    ros.append(wire_player(ovr=95, name="Wire Scratch"))
    t = team("Coach", ros)
    rl.ensure_team_lines_populated(t)
    assert wire_dressed(t) == []


def test_injured_wire_man_is_not_tier2_fill():
    # Only cover for F12 is injured AND on the wire: slot stays
    # empty rather than dressing a man in transit to the AHL.
    ros = skaters(11, 6) + [P(PP.GOALIE, 85), P(PP.GOALIE, 80)]
    wire = wire_player(name="Hurt Wire")
    wire.is_injured = True
    ros.append(wire)
    t = team("Tier2", ros)
    t.lineup = {"Forwards": [[ros[0], ros[4], ros[8]]],
                "Defense": [], "Goalies": [ros[-2], ros[-1]]}
    rl.scrub_team_lineup(t)
    assert wire_dressed(t) == []
    # 11 healthy F + 6 D + 2 G dress (an emergency D may cover F12,
    # leaving a D slot empty) -- the wire man is not the 20th body.
    assert len(dressed(t)) == 19


def test_ensure_fallback_builder_skips_wire(monkeypatch=None):
    import native_ui.screens.lines as lines_mod
    orig = lines_mod.auto_populate_team_lines
    lines_mod.auto_populate_team_lines = lambda _t: False
    try:
        ros = skaters(11, 6) + [P(PP.GOALIE, 85), P(PP.GOALIE, 80)]
        ros.append(wire_player(ovr=95, name="Wire Only F12"))
        t = team("Fallback", ros)
        t.lineup = {}
        rl.ensure_team_lines_populated(t)
        assert wire_dressed(t) == []
    finally:
        lines_mod.auto_populate_team_lines = orig


def test_native_builders_skip_wire():
    import native_ui.screens.lines as lines_mod
    ros = full_roster()
    wire = wire_player(ovr=95, name="Wire Native")
    ros.append(wire)
    slot_map = lines_mod.build_auto_lineup(ros)
    assert not [p for p in slot_map.values()
                if p is not None and getattr(p, "on_waivers", False)]
    # Existing lineup dressing a healthy wire man: auto-populate's
    # hard-ineligible override must trigger and refill his slot.
    t = team("AutoPop", ros)
    slot_map["C1"] = wire
    t.lineup = dict(slot_map)
    assert lines_mod.auto_populate_team_lines(t)
    flat = [p for p in t.lineup.values()
            if p is not None and not isinstance(p, (list, dict))]
    assert not [p for p in flat if getattr(p, "on_waivers", False)]


def test_best_lines_skips_wire():
    from quick_sim import best_lines
    ros = skaters() + [wire_player(PP.GOALIE, 95, name="Wire Goalie"),
                       P(PP.GOALIE, 80)]
    ros.append(wire_player(ovr=95, name="Wire BL"))
    t = team("BestLines", ros)
    lu = best_lines(t)
    flat = []
    for row in lu.get("Forwards") or []:
        flat += [p for p in row if p]
    for row in lu.get("Defense") or []:
        flat += [p for p in row if p]
    flat += [p for p in lu.get("Goalies") or [] if p]
    for u in ("PP1", "PP2", "PK1", "PK2"):
        unit = lu.get(u)
        if isinstance(unit, dict):
            flat += [p for p in unit.get("Forwards") or [] if p]
            flat += [p for p in unit.get("Defense") or [] if p]
    assert not [p for p in flat if getattr(p, "on_waivers", False)]


def test_coach_role_request_skips_wire():
    from coach_role_requests import apply_role_requests
    ros = full_roster()
    wire = wire_player(name="Wire Role")
    wire.coach_role_request = {"status": "accepted", "role": "top6"}
    ros.append(wire)
    t = team("Role", ros)
    rl.ensure_team_lines_populated(t)
    lu = apply_role_requests(t, t.lineup)
    flat = [p for row in lu.get("Forwards") or [] for p in row if p]
    assert not [p for p in flat if getattr(p, "on_waivers", False)]


def test_play_hurt_load_management_skips_wire_scratch():
    from quick_sim import apply_play_hurt_management
    ros = full_roster()
    wire = wire_player(name="Wire Fresh")
    ros.append(wire)
    t = team("LoadMgmt", ros)
    rl.ensure_team_lines_populated(t)
    # Gas the dressed 1C; the only fresh scratch is on the wire.
    t.lineup["Forwards"][0][1].condition = 40.0
    lu = apply_play_hurt_management(t, t.lineup, {})
    flat = [p for row in lu.get("Forwards") or [] for p in row if p]
    assert not [p for p in flat if getattr(p, "on_waivers", False)]


def test_rollover_census_no_wire_dressed():
    """Multi-club Jul 1 census: wire men dressed pre-rollover, zero
    dressed after rollover_roster_fill, every club still dressable."""
    from ai_team_management import AITeamManager
    clubs = []
    for i in range(4):
        ros = full_roster()
        wf = wire_player(name=f"Wire F{i}")
        wd = wire_player(PP.LEFT_DEFENSE, 88, name=f"Wire D{i}")
        ros += [wf, wd]
        t = team(f"Club {i}", ros)
        rl.ensure_team_lines_populated(t)
        # Pre-rollover stale shape (the 46): wire men in EV slots.
        t.lineup["Forwards"][0][1] = wf
        t.lineup["Defense"][0][0] = wd
        clubs.append(t)
    assert sum(len(wire_dressed(t)) for t in clubs) >= 8
    league = NS(teams=clubs, free_agents=[], season_year=2027,
                waiver_list=[])
    mgr = AITeamManager.__new__(AITeamManager)
    mgr.team_strategies = {}
    mgr._league_ref = league
    summary = mgr.rollover_roster_fill(
        clubs, league.free_agents, date(2027, 7, 1), league=league)
    census = sum(len(wire_dressed(t)) for t in clubs)
    assert census == 0, (census, summary)
    for t in clubs:
        assert rl.can_dress_lineup(t), t.team_name
        assert all(rl.is_available(p) for p in dressed(t))


if __name__ == "__main__":
    test_scrub_drops_wire_dresses_signed_scratch()
    print("scrub OK")
    test_coach_upgrade_never_promotes_wire_scratch()
    print("coach upgrade OK")
    test_injured_wire_man_is_not_tier2_fill()
    print("tier2 OK")
    test_ensure_fallback_builder_skips_wire()
    print("fallback OK")
    test_native_builders_skip_wire()
    print("native OK")
    test_best_lines_skips_wire()
    print("best_lines OK")
    test_coach_role_request_skips_wire()
    print("role request OK")
    test_play_hurt_load_management_skips_wire_scratch()
    print("play-hurt OK")
    test_rollover_census_no_wire_dressed()
    print("rollover census OK")
