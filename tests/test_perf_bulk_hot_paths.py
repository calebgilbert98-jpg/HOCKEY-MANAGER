"""Bulk-sim hot-path perf fixes (2026-12-29):

1. is_own_player / team_scout cache validation is O(1) list
   fingerprints instead of hash(tuple(map(id, ...))) over the whole
   org on every belief read (316k calls/14 days). Membership changes
   via append/remove/pop/slice-reassign must still invalidate.
2. User-team games in bulk/headless sims run coarse ticks, not
   1-second high-fidelity spatial (nobody is watching; spatial stays
   authoritative when watched/interactive).
3. process_waivers caches cap_headroom + merit worst/relief per club
   within the call, cleared when a claim executes or a player clears.
"""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scouting_profiles as sp


def _player(pid):
    return SimpleNamespace(id=pid, full_name=f"P{pid}")


def _team(n=23):
    return SimpleNamespace(
        team_name="Test Club",
        roster=[_player(i) for i in range(n)],
        ahl_roster=[_player(100 + i) for i in range(20)],
        prospects=[_player(200 + i) for i in range(10)],
        staff=[],
    )


def test_is_own_player_membership_and_invalidation():
    team = _team()
    assert sp.is_own_player(team.roster[5], team)
    assert sp.is_own_player(team.ahl_roster[3], team)
    assert sp.is_own_player(team.prospects[2], team)
    assert not sp.is_own_player(_player(999), team)
    # append invalidates
    new = _player(999)
    team.roster.append(new)
    assert sp.is_own_player(new, team)
    # remove invalidates
    gone = team.roster[5]
    team.roster.remove(gone)
    assert not sp.is_own_player(gone, team)
    # pop invalidates
    popped = team.ahl_roster.pop()
    assert not sp.is_own_player(popped, team)
    # slice-reassign (waivers screen shape) invalidates
    kept = team.roster[3:]
    dropped = team.roster[0]
    team.roster[:] = kept
    assert not sp.is_own_player(dropped, team)
    assert sp.is_own_player(kept[0], team)
    # same-length remove+append (trade shape) invalidates
    out_p, in_p = team.roster[4], _player(555)
    team.roster.remove(out_p)
    team.roster.append(in_p)
    assert not sp.is_own_player(out_p, team)
    assert sp.is_own_player(in_p, team)


def test_is_own_player_empty_and_none():
    team = SimpleNamespace(team_name="X", roster=[], ahl_roster=[],
                           prospects=[], staff=[])
    assert not sp.is_own_player(_player(1), team)
    assert not sp.is_own_player(_player(1), None)
    assert not sp.is_own_player(None, team)


def test_team_scout_cache_invalidation():
    def scout(jpa, role="HEAD_SCOUT"):
        return SimpleNamespace(
            judging_player_ability=jpa,
            role=SimpleNamespace(name=role), full_name="Scout",
            id=f"s{jpa}")

    team = _team()
    team.staff = [scout(50)]
    jpa1, _ = sp.team_scout(team)
    # JPA edit moves the sum -> re-read
    team.staff[0].judging_player_ability = 100
    jpa2, _ = sp.team_scout(team)
    assert jpa2 > jpa1
    # hire (append) invalidates
    team.staff.append(scout(20, role="SCOUT"))
    jpa3, _ = sp.team_scout(team)
    assert jpa3 == jpa2  # head scout still the eye
    # fire the head scout (remove) -> eye falls to the scout
    team.staff.remove(team.staff[0])
    jpa4, _ = sp.team_scout(team)
    assert jpa4 < jpa3


def test_bulk_user_game_not_high_fidelity_source():
    # The HF gate is inline in _process_todays_games; pin the contract
    # that bulk/headless disables 1-second ticks for user games.
    src = open(os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "game_manager.py")).read()
    gate = src[src.index("high_fidelity=bool("):]
    gate = gate[:gate.index("preseason=is_preseason")]
    assert "_bulk_simming" in gate
    assert "_headless_sim" in gate
    assert "is_user_team" in gate


def test_waivers_headroom_cache_cleared_on_claim_source():
    src = open(os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "game_manager.py")).read()
    body = src[src.index("def process_waivers"):]
    body = body[:body.index("\n    def ", 10)]
    assert "_headroom_cache.clear()" in body
    assert "_merit_cache.clear()" in body


def test_mean_affinity_feature_path_identical():
    import random
    import dressing_room as dr

    def mk(pid, nat, age):
        return SimpleNamespace(
            id=pid, full_name=f"P{pid}", nationality=nat, age=age,
            morale=70, captaincy="", team_tenure="2 years",
            birthplace="Toronto, ON", relationships={},
            teamwork=60, selfishness=40, aggressiveness=50,
            composure=60, base_controversy=20, ambition="",
            drafted_year=2020, draft_position="Round 2, Pick 5",
            leadership=60, reputation=40,
            primary_position=SimpleNamespace(value="C"))

    rng = random.Random(11)
    nats = ["Canada", "Sweden", "USA", "Finland"]
    players = [mk(i, rng.choice(nats), rng.randint(19, 36))
               for i in range(15)]
    for p in players:
        expected = (sum(dr.affinity(p, m) for m in players if m is not p)
                    / (len(players) - 1))
        assert dr._mean_affinity_to(p, players) == expected
