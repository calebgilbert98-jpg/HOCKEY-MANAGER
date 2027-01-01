"""Every club a person runs has its scouts working for it."""
import random
from types import SimpleNamespace as NS

import pytest

import scouting
from game_classes import StaffRole, Team


def _scout(number):
    return NS(id=number, role=StaffRole.PROFESSIONAL_SCOUT, experience=10,
              judging_player_ability=90, judging_player_potential=90,
              man_management=50,
              full_name=f"Scout {number}")


@pytest.fixture
def host():
    from game_manager import GameManager
    from player_generator import PlayerGenerator
    random.seed(6)
    teams = []
    for i, name in enumerate(("Host", "Remote", "Computer"), 1):
        team = Team(name, "City", "Atlantic", "Eastern")
        team.staff = [_scout(i)]
        team.is_human_managed = name == "Remote"
        teams.append(team)
    make = PlayerGenerator()
    for i in range(8):
        p = make.create_player(skill_tier="NHL_DEPTH", age_category="PRIME",
                               team_name="Computer")
        p.id = 100 + i
        teams[2].ahl_roster.append(p)
    gm = GameManager.__new__(GameManager)
    gm.user_team = teams[0]
    gm.league = NS(teams=teams, free_agents=[], draft_prospects=[],
                   draft_reentries=[])
    gm.scouting_assignments = {}
    gm.scout_region_assignments = {}
    gm.news = []
    return gm, teams


def test_remote_scouts_file_for_their_own_club(host):
    gm, (own, remote, computer) = host
    for _ in range(60):
        scouting.process_pro_scouting(gm)
    assert own.scouting_reports and remote.scouting_reports
    assert not computer.scouting_reports
    assert {r.scout.id for r in remote.scouting_reports.values()} == {2}


def test_two_clubs_may_watch_the_same_player(host):
    gm, (own, remote, _) = host
    for team, scout in ((own, 1), (remote, 2)):
        ok, text = gm._mp_assign_scout(
            {"scout_id": str(scout), "player_id": "103"}, team, None)
        assert ok, text
    assert list(gm.scouting_assignments.values())[0].id == 1
    assert list(scouting.assignments_for(gm, remote).values())[0].id == 2
    assert not gm._mp_assign_scout(
        {"scout_id": "1", "player_id": "104"}, remote, None)[0]
    for _ in range(40):
        gm.process_scouting_assignments()
    assert 103 in remote.scouting_reports
    gm._mp_assign_scout({"player_id": "103", "cancel": True}, own, None)
    assert not gm.scouting_assignments


def test_the_host_checks_the_region(host):
    gm, (_, remote, _) = host
    assert not gm._mp_assign_scout(
        {"scout_id": "2", "region": "Atlantis"}, remote, None)[0]
    region = scouting.ALL_SCOUT_REGIONS[0]
    assert gm._mp_assign_scout(
        {"scout_id": "2", "region": region}, remote, None)[0]
    assert gm.scout_region_assignments[2] == region
