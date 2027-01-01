"""Quick-fix queue, batch 11: the generated world."""
import collections
import contextlib
import io
import random

import pytest

import database_generator as dg
from draft_generator import age_on_sept15, is_draft_eligible


@pytest.fixture(scope="module")
def league():
    random.seed(9)
    with contextlib.redirect_stdout(io.StringIO()):
        return dg.DatabaseGenerator(
            dg.DATABASE_CONFIGURATIONS["Small"]
        ).generate_comprehensive_database()


def test_birthdays_agree_with_ages(league):
    people = [p for t in league.teams for p in t.roster] + \
        list(league.free_agents)
    wrong = [p for p in people if age_on_sept15(p.birth_date, 2026) != p.age]
    assert len(people) > 1000 and not wrong


def test_prospects_are_eligible_in_their_draft_year(league):
    board = [p for p in league.draft_prospects
             if getattr(p, "draft_year", None)]
    wrong = [p for p in board if not is_draft_eligible(
        p.birth_date, p.nationality, p.draft_year)]
    assert board and not wrong
    assert min(p.draft_year for p in board) == 2027


def test_clubs_have_their_own_analytics_and_full_staffs(league):
    clubs = [t for t in league.teams
             if t.league_name == "National Hockey League"]
    assert len({t.analytics_quality for t in clubs}) > 8
    club = clubs[0]
    from game_classes import StaffRole
    nhl = [s for s in club.staff if s.role == StaffRole.ASSISTANT_COACH
           and s.assignment != "ahl"]
    for s in nhl:
        club.staff.remove(s)
    assert dg.verify_all_teams_staffed(league)
    dg.backfill_team_staff(league)
    assert not dg.verify_all_teams_staffed(league)


def test_no_staff_named_after_a_real_coach(league):
    import name_safety
    pool = list(league.free_agent_staff) + [
        s for t in league.teams for s in t.staff]
    assert not [s for s in pool if name_safety.is_blocked_surname(s.last_name)]


def test_club_names_are_unique_and_have_cities():
    gen = dg.DatabaseGenerator(dg.DATABASE_CONFIGURATIONS["Massive"])
    clubs = [t for info in dg.LEAGUE_STRUCTURES["Massive"]
             for t in gen._generate_league_teams(info)]
    names = collections.Counter(t.team_name for t in clubs)
    assert names.most_common(1)[0][1] == 1
    assert not [n for n in names if n.startswith("City ")
                or n[-1].isdigit()]
    city = {t.team_name: t.city for t in clubs}
    assert city["St. Louis Blues"] == "St. Louis"
    assert city["Toronto Maple Leafs"] == "Toronto"
    assert city["Hartford Wolf Pack"] == "Hartford"


# -- the fantasy draft --

def _fantasy(pool=400, rounds=40):
    import fantasy_draft as fd
    from player_generator import PlayerGenerator
    from game_classes import Team
    random.seed(4)
    gen = PlayerGenerator()
    teams = [Team(f"Club {i}", "City", "Atlantic", "Eastern")
             for i in range(10)]
    players = [gen.create_player(skill_tier="AHL_VETERAN",
                                 age_category="PRIME", position=pos,
                                 team_name="Available")
               for _, pos in zip(range(pool), _positions())]
    return fd.FantasyDraftManager(
        teams, players, fd.DraftConfiguration(rounds=rounds,
                                              top_up_pool=False))


def _positions():
    from game_classes import PlayerPosition as P
    while True:
        yield from (P.CENTER, P.LEFT_WING, P.RIGHT_WING, P.LEFT_DEFENSE,
                    P.RIGHT_DEFENSE, P.GOALIE, P.CENTER, P.LEFT_DEFENSE)


def test_a_short_pool_sets_the_quotas():
    mgr = _fantasy(pool=250)
    assert mgr.effective_rounds() == 25
    assert sum(mgr._quotas().values()) == 25
    for rounds in range(1, 41):
        import fantasy_draft as fd
        quotas = fd.quotas_for_rounds(rounds)
        assert sum(quotas.values()) == rounds and min(quotas.values()) >= 0


def test_ai_clubs_draft_on_their_scouts_read(monkeypatch):
    import scouting_profiles
    mgr = _fantasy(pool=250)
    asked = set()
    real = scouting_profiles.belief_overall_fail_closed
    monkeypatch.setattr(
        scouting_profiles, "belief_overall_fail_closed",
        lambda p, team=None, **k: (asked.add(team.team_name),
                                   real(p, team=team, **k))[1])
    for _ in range(3):
        club = mgr.get_current_pick().team
        assert mgr.make_pick(mgr.make_ai_pick(club))
        assert club.team_name in asked


def test_a_multiplayer_client_cannot_start_the_draft(monkeypatch):
    import mp_routes
    from native_ui.screens import fantasy_draft as screen
    monkeypatch.setattr(mp_routes, "is_mp_client", lambda app: True)
    assert "host" in screen.begin_fantasy_draft(object())
