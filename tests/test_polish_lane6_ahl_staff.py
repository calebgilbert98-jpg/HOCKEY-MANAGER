"""Polish lane6 CONTENT: AHL thin farms / PD-08 slate / staff org rows.

Measured before (v0.26.94):
- Wizard Small (2,000 players, NHL+AHL = 31/team): farm 5 (3F/2D/0G);
  Small with every league (17/team): farm 2. Every other fresh path
  dealt the dressable 20 (12F/6D/2G).
- Classic population (800-player pool / 32 orgs): farm min 3 /
  mean 6.4 / max 8, 0/32 dressable.
- Nothing maintained the farm after generation: expiries/call-ups
  only drained it (observed 5-13).
- Staff org chart: GM and head coach each alone in a ~1,442px
  full-width frame (~85% empty) at 1500px wide.

Runnable directly: python tests/test_polish_lane6_ahl_staff.py
"""
import contextlib
import io
import os
import random
import sys
from collections import Counter
from datetime import date
from types import SimpleNamespace as NS

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from game_classes import PlayerPosition as PP

_F = (PP.CENTER, PP.LEFT_WING, PP.RIGHT_WING)
_D = (PP.LEFT_DEFENSE, PP.RIGHT_DEFENSE)


def _slate(team):
    c = Counter(p.primary_position for p in team.ahl_roster)
    return (sum(c[p] for p in _F), sum(c[p] for p in _D), c[PP.GOALIE])


def test_wizard_small_org_floor_dressable_farm():
    """players_per_team must never shrink an NHL org below
    23 NHL + 20 farm (12F/6D/2G) + 6 prospects."""
    from database_generator import DatabaseGenerator
    from game_classes import Team
    from new_game_config import build_database_config
    for ppt in (31, 17, 8):  # small NHL+AHL, small all-leagues, worse
        random.seed(11)
        cfg = build_database_config(
            {"database_size": "small", "leagues": ["NHL", "AHL"]})
        gen = DatabaseGenerator(cfg)
        team = Team("Boston Bruins", "Boston", "Atlantic", "Eastern")
        team.league_name = "National Hockey League"
        team.league_level = 1
        with contextlib.redirect_stdout(io.StringIO()):
            gen._generate_team_roster(team, ppt)
        assert len(team.roster) == 23, (ppt, len(team.roster))
        assert _slate(team) == (12, 6, 2), (ppt, _slate(team))
        assert len(team.prospects) == 6, (ppt, len(team.prospects))


def test_classic_population_dressable_farms():
    from database_manager import DatabaseManager
    from game_classes import Team
    random.seed(20261229)
    dm = DatabaseManager()
    with contextlib.redirect_stdout(io.StringIO()):
        database = dm.initialize_database()
        teams = [Team(f"Team {i}", f"City {i}", "Atlantic", "Eastern")
                 for i in range(32)]
        for t in teams:
            t.league_name = "National Hockey League"
        dm.populate_nhl_teams(teams, database["nhl_players"])
    for t in teams:
        f, d, g = _slate(t)
        assert f >= 12 and d >= 6 and g >= 2, (t.team_name, f, d, g)
        assert len(t.ahl_roster) >= 20, (t.team_name,
                                         len(t.ahl_roster))
        # Farm deals are minor-league deals, not NHL money.
        for p in t.ahl_roster:
            assert p.contract.years_remaining > 0
        org_g = sum(1 for b in ("roster", "ahl_roster", "prospects")
                    for p in getattr(t, b)
                    if p.primary_position == PP.GOALIE)
        assert org_g >= 5, (t.team_name, org_g)


_n = [5000]


def _p(pos, ovr=65, salary=900_000, years=2, age=26):
    _n[0] += 1
    return NS(
        id=_n[0], full_name=f"P{_n[0]}", primary_position=pos, age=age,
        team_name="", is_injured=False, ir_status="None",
        emergency_filler=False, on_waivers=False, retired=False,
        contract=NS(salary=salary, years_remaining=years, two_way=False,
                    signing_bonus=0, ahl_salary=0),
        overall_rating=lambda o=ovr: float(o))


class _FakeTeam(NS):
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


def _mgr(league):
    from ai_team_management import AITeamManager
    mgr = AITeamManager.__new__(AITeamManager)
    mgr.team_strategies = {}
    mgr._league_ref = league
    mgr._cap_system = None
    mgr._player_ask = lambda p, overall=None, league=None: 900_000
    return mgr


def test_ai_farm_depth_refills_thin_farm_bounded():
    farm = ([_p(PP.CENTER) for _ in range(3)]
            + [_p(PP.LEFT_DEFENSE) for _ in range(2)]
            + [_p(PP.GOALIE)])
    team = _FakeTeam(team_name="AI Club",
                     league_name="National Hockey League",
                     roster=[], ahl_roster=list(farm), prospects=[],
                     is_user_team=False, is_human_managed=False)
    fas = ([_p(PP.CENTER, years=0) for _ in range(6)]
           + [_p(PP.LEFT_WING, years=0) for _ in range(6)]
           + [_p(PP.LEFT_DEFENSE, years=0) for _ in range(6)]
           + [_p(PP.GOALIE, years=0) for _ in range(3)])
    league = NS(teams=[team], free_agents=list(fas), season_year=2027,
                waiver_list=[], ufa_considerations={})
    mgr = _mgr(league)
    # Duck-typed fakes have no scout-belief inputs (perceived reads
    # attribute defaults, not the fake overall); pin the belief.
    import roster_limits as _rl
    _orig_perc = _rl.perceived_overall
    _rl.perceived_overall = lambda p, team=None: 65.0
    try:
        _run_farm_refill(mgr, team, league, farm)
    finally:
        _rl.perceived_overall = _orig_perc


def _run_farm_refill(mgr, team, league, farm):
    made = mgr._ensure_farm_depth(team, league.free_agents,
                                  date(2027, 10, 1))
    assert made == 2, made  # bounded per day
    # Goalie hole filled first, on a two-way depth deal.
    assert _slate(team)[2] == 2, _slate(team)
    signed = [p for p in team.ahl_roster if p not in farm]
    assert len(signed) == 2
    for p in signed:
        assert p.contract.two_way and p.contract.years_remaining == 1
        assert p.contract.salary <= 1_250_000
        assert p not in league.free_agents
    # Repeated days converge on the dressable slate, then stop.
    for _ in range(10):
        if mgr._ensure_farm_depth(team, league.free_agents,
                                  date(2027, 10, 2)) == 0:
            break
    assert _slate(team) == (12, 6, 2), _slate(team)


def test_ai_farm_depth_leaves_healthy_farm_alone():
    farm = ([_p(PP.CENTER) for _ in range(12)]
            + [_p(PP.LEFT_DEFENSE) for _ in range(6)]
            + [_p(PP.GOALIE) for _ in range(2)])
    team = _FakeTeam(team_name="AI Club",
                     league_name="National Hockey League",
                     roster=[], ahl_roster=list(farm), prospects=[],
                     is_user_team=False, is_human_managed=False)
    league = NS(teams=[team], free_agents=[_p(PP.CENTER, years=0)],
                season_year=2027, waiver_list=[],
                ufa_considerations={})
    assert _mgr(league)._ensure_farm_depth(
        team, league.free_agents, date(2027, 10, 1)) == 0
    assert len(league.free_agents) == 1
    # A 19-man farm (one forward call-up: 11F/6D/2G) tops back up.
    import roster_limits as _rl
    _orig_perc = _rl.perceived_overall
    _rl.perceived_overall = lambda p, team=None: 65.0
    try:
        team.ahl_roster = farm[1:]
        assert _mgr(league)._ensure_farm_depth(
            team, league.free_agents, date(2027, 10, 1)) == 1
        assert _slate(team) == (12, 6, 2)
    finally:
        _rl.perceived_overall = _orig_perc


def test_staff_org_chart_rows_sized_to_headcount():
    from PySide6.QtWidgets import QApplication, QFrame, QLabel
    app = QApplication.instance() or QApplication([])
    from game_classes import Staff, StaffRole
    from native_ui.screens.staff import StaffScreen
    random.seed(5)
    roles = ([StaffRole.GENERAL_MANAGER,
              StaffRole.ASSISTANT_GENERAL_MANAGER,
              StaffRole.ASSISTANT_GENERAL_MANAGER,
              StaffRole.HEAD_COACH]
             + [StaffRole.ASSISTANT_COACH] * 6
             + [StaffRole.GOALIE_COACH, StaffRole.POWER_PLAY_COACH,
                StaffRole.PENALTY_KILL_COACH, StaffRole.SKATING_COACH,
                StaffRole.SKILLS_COACH, StaffRole.STRENGTH_COACH,
                StaffRole.VIDEO_COACH]
             + [StaffRole.HEAD_SCOUT] + [StaffRole.AMATEUR_SCOUT] * 3
             + [StaffRole.TEAM_DOCTOR, StaffRole.PHYSIOTHERAPIST]
             + [StaffRole.ANALYTICS_DIRECTOR, StaffRole.STATISTICIAN,
                StaffRole.MEDIA_RELATIONS])
    team = NS(team_name="Test Club", staff=[])
    for i, role in enumerate(roles):
        s = Staff(f"First{i}", f"Last{i}", role, age=45)
        team.staff.append(s)
    game = NS(game_manager=NS(user_team=team), user_team=team)
    scr = StaffScreen(game, None)
    scr.resize(1500, 950)
    scr.refresh()
    scr.show()
    app.processEvents()
    try:
        assert scr._tabs.currentIndex() == 0  # Org Chart default
        frames = [w for w in scr.findChildren(QFrame)
                  if w.objectName() == "tile" and w.isVisible()]
        assert frames
        # No single-person frame spans the full width any more:
        # the narrowest frames (GM/HC chairs) are row shares.
        widths = sorted(f.width() for f in frames)
        assert widths[0] < scr.width() * 0.45, widths
        # Every staffer is on the chart exactly once.
        names = [w.text() for w in scr.findChildren(QLabel)
                 if "First" in w.text()]
        assert len(names) == len(roles), (len(names), len(roles))
        # Support departments share one row (same y for >=3 frames).
        ys = Counter(f.y() for f in frames)
        assert max(ys.values()) >= 3, ys
    finally:
        scr.close()
        scr.deleteLater()
        app.processEvents()


def main():
    test_wizard_small_org_floor_dressable_farm()
    test_classic_population_dressable_farms()
    test_ai_farm_depth_refills_thin_farm_bounded()
    test_ai_farm_depth_leaves_healthy_farm_alone()
    test_staff_org_chart_rows_sized_to_headcount()
    print("test_polish_lane6_ahl_staff: PASS")


if __name__ == "__main__":
    main()
