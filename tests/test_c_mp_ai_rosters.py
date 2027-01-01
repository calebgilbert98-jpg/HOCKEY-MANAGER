"""Lane D (Claude C, 2027-01-01, board PD-73): AI roster moves never take
from, or trade onto, a human club.

1. roster_limits.ensure_legal_lineup step 6 (emergency loan) picked the
   best surplus farm player from any other club, human farms included,
   with no GM asked.
2. expansion_live._flip_surplus_for_cap traded the expansion club's
   surplus to "any NHL club with cap room", human clubs included, and
   its cheap-body swap pulled a player off the buyer's farm."""
import os
import random
import sys
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "mp_adversarial"))

import roster_limits  # noqa: E402
import expansion_live  # noqa: E402
from fakeapp import make_player, make_team  # noqa: E402
from game_classes import PlayerPosition  # noqa: E402


def _farm(team, n, tag):
    team.ahl_roster = []
    for i in range(n):
        p = make_player(f"{tag}{i}", last=f"{tag}Farm",
                        pos=PlayerPosition.GOALIE if i < 3 else None,
                        salary=800_000)
        p.team_name = team.team_name
        team.ahl_roster.append(p)
    return team.ahl_roster


def test_emergency_loan_never_comes_off_a_human_farm(monkeypatch):
    short = make_team("Short", n_players=0)
    human = make_team("Human", n_players=20)
    human.is_human_managed = True
    ai = make_team("Ai", n_players=20)
    human_farm = list(_farm(human, 24, "H"))
    _farm(ai, 24, "A")
    # Make the human farm the better pool, so the old code picked it.
    monkeypatch.setattr(
        roster_limits, "perceived_overall",
        lambda p, team=None: 99 if "HFarm" in p.last_name else 50)
    monkeypatch.setattr(roster_limits, "summon_emergency_fillers",
                        lambda team, rng=None: [])
    league = NS(teams=[short, human, ai], free_agents=[],
                waiver_list=[], season_year=2026)
    report = roster_limits.ensure_legal_lineup(
        short, league=league, rng=random.Random(1),
        allow_fa_signings=False)
    assert report["loans"], "an AI farm should still lend"
    assert human.ahl_roster == human_farm
    assert not [p for p in short.roster if "HFarm" in p.last_name]


def _expansion_league(monkeypatch):
    import salary_cap_system as scs
    exp = make_team("Exp", n_players=22)
    surplus = _farm(exp, 3, "S")
    for q in surplus:
        q.contract.salary = 3_000_000
    human = make_team("Human", n_players=20)
    human.is_human_managed = True
    ai = make_team("Ai", n_players=20)
    _farm(human, 20, "H")
    _farm(ai, 20, "A")
    room = {"Human": 90_000_000, "Ai": 30_000_000}

    def charge(t):
        if t is exp:
            return sum(int(q.contract.salary) for q in
                       list(t.roster) + list(t.ahl_roster))
        return 95_000_000 - room.get(t.team_name, 0)
    monkeypatch.setattr(scs, "total_cap_charge", charge)
    monkeypatch.setattr(expansion_live, "nhl_teams",
                        lambda league: [exp, human, ai])
    league = NS(teams=[exp, human, ai], season_year=2026)
    cap = charge(exp) - 1_000_000       # one surplus flip fixes it
    for t in (exp, human, ai):
        t.salary_cap = 95_000_000
    return league, exp, human, ai, cap


def test_expansion_flip_never_sends_a_player_to_a_human_club(monkeypatch):
    league, exp, human, ai, cap = _expansion_league(monkeypatch)
    human_before = (list(human.roster), list(human.ahl_roster))
    trades = expansion_live._flip_surplus_for_cap(league, exp, cap)
    assert trades, "the AI club should still take the surplus"
    assert all(t["to"] == "Ai" for t in trades)
    assert (list(human.roster), list(human.ahl_roster)) == human_before


def test_human_club_helper():
    assert expansion_live._human_club(NS(is_user_team=True))
    assert expansion_live._human_club(NS(is_human_managed=True))
    assert not expansion_live._human_club(NS())
