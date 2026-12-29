"""AI clubs never auto-populated lines (user-team-only hook).

Fixture: 32 clubs, empty lineups except pre-populated Boston;
Anaheim's best player is Phillips, 93 OVR healthy goalie -> G1.
ensure_all_teams_lines fills all 32, preserves Boston + GM law,
idempotent on second call.
"""
import os, sys
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from types import SimpleNamespace as NS
from game_classes import PlayerPosition as PP
from roster_limits import ensure_all_teams_lines, ensure_team_lines_populated

_n = [0]
def P(pos, ovr, name=None):
    _n[0] += 1
    return NS(id=_n[0], full_name=name or f"P{_n[0]}", primary_position=pos,
              is_injured=False, ir_status="None", season_ineligible=False,
              overall_rating=lambda o=ovr: float(o))

def team(name, goalie_ovr=85):
    ros = [P(PP.CENTER, 88 - i) for i in range(4)]
    ros += [P(PP.LEFT_WING, 86 - i) for i in range(4)]
    ros += [P(PP.RIGHT_WING, 86 - i) for i in range(4)]
    ros += [P(PP.LEFT_DEFENSE, 85 - i) for i in range(3)]
    ros += [P(PP.RIGHT_DEFENSE, 85 - i) for i in range(3)]
    ros += [P(PP.GOALIE, goalie_ovr), P(PP.GOALIE, goalie_ovr - 5)]
    return NS(team_name=name, league_name="National Hockey League",
              roster=ros, lineup={}, line_control="coach")

def test_all_32_filled_phillips_g1():
    teams = [team(f"Team{i:02d}") for i in range(32)]
    anaheim = teams[0]; anaheim.team_name = "Anaheim Ducks"
    phillips = P(PP.GOALIE, 93, "Phillips")
    anaheim.roster = [p for p in anaheim.roster
                      if p.primary_position != PP.GOALIE] + \
                     [phillips, P(PP.GOALIE, 82)]
    boston = teams[1]; boston.team_name = "Boston Bruins"
    ensure_team_lines_populated(boston)  # pre-populated
    boston_before = dict(boston.lineup)
    filled = ensure_all_teams_lines(teams)
    assert filled == 31, filled
    for t in teams:
        lu = t.lineup
        assert lu and any(v is not None for v in lu.values()), t.team_name
        dressed = [p for row in (lu.get("Forwards") or []) for p in row if p]
        assert len(dressed) == 12, (t.team_name, len(dressed))
        assert lu["Goalies"][0] is not None
    assert anaheim.lineup["Goalies"][0] is phillips
    assert anaheim.lineup.get("G1") is phillips
    # Boston preserved (same dressed goalie/forwards)
    assert boston.lineup["Goalies"][0] is boston_before["Goalies"][0]
    # Idempotent
    assert ensure_all_teams_lines(teams) == 0
    assert anaheim.lineup["Goalies"][0] is phillips

def test_gm_law_and_cleared_respected():
    t = team("GM Club"); t.line_control = "gm"
    ensure_team_lines_populated(t)
    # GM dresses the backup as starter on purpose: scrub must not upgrade
    backup = t.lineup["Goalies"][1]
    t.lineup["Goalies"] = [backup, t.lineup["Goalies"][0]]
    t.lineup["G1"], t.lineup["G2"] = t.lineup["Goalies"]
    ensure_team_lines_populated(t)
    assert t.lineup["Goalies"][0] is backup
    cleared = team("Cleared"); cleared._lines_cleared_by_gm = True
    assert ensure_team_lines_populated(cleared) is False
    assert not cleared.lineup

def test_coach_upgrade_scratch_draws_in():
    t = team("Coach Club", goalie_ovr=82)
    ensure_team_lines_populated(t)
    star = P(PP.GOALIE, 93, "Phillips")
    t.roster.append(star)
    ensure_team_lines_populated(t)
    assert t.lineup["Goalies"][0] is star

if __name__ == "__main__":
    test_all_32_filled_phillips_g1(); print("32 filled, Phillips G1 OK")
    test_gm_law_and_cleared_respected(); print("GM law OK")
    test_coach_upgrade_scratch_draws_in(); print("coach upgrade OK")
