"""Goalie stats + record lane: GAA/SV% from GA/minutes/shots, W-L-OTL
sums to decisions, healthy clear #1 reclaims net. Audit: GAA 0.00,
record drops OTL, goalies never reclaim after injury return."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from game_classes import (PlayerStats, record_goalie_decision,
                          sync_player_stat_mirrors)


def test_gaa_sv_from_minutes_and_shots():
    st = PlayerStats(saves=270, shots_against=300, goals_against=30,
                     wins=7, losses=2, ot_losses=1, minutes_played=600.0,
                     games_played=10)
    st._update_goalie_stats()
    assert abs(st.save_percentage - 0.900) < 1e-9
    assert abs(st.goals_against_avg - 3.00) < 1e-9
    assert abs(st.goals_against_average - 3.00) < 1e-9  # profile spelling
    # Relief minutes: 3 GA in 30 min = 6.00 GAA, not 3.00/game.
    st2 = PlayerStats(saves=12, shots_against=15, goals_against=3,
                      minutes_played=30.0, games_played=1)
    st2._update_goalie_stats()
    assert abs(st2.goals_against_avg - 6.00) < 1e-9


def test_record_sums_decisions_with_otl():
    st = PlayerStats()
    assert record_goalie_decision(st, True) == "W"
    assert record_goalie_decision(st, False) == "L"
    assert record_goalie_decision(st, False, went_ot=True) == "OTL"
    assert record_goalie_decision(st, False, went_ot=True,
                                  is_playoff=True) == "L"
    assert (st.wins, st.losses, st.ot_losses) == (1, 2, 1)
    assert st.wins + st.losses + st.ot_losses == 4


def test_flat_mirrors_for_views():
    class Pl: pass
    p = Pl(); p.stats = PlayerStats(
        saves=27, shots_against=30, goals_against=3, wins=1,
        minutes_played=60.0)
    p.stats._update_goalie_stats(); sync_player_stat_mirrors(p)
    assert p.goals_against_avg == 3.0 and p.wins == 1
    assert abs(p.save_percentage - 0.9) < 1e-9


def test_healthy_number_one_reclaims_watched_net():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from test_watched_injuries import T
    from spatial_hockey_engine import SpatialHockeySim
    h, a = T("Home", 0), T("Away", 100)
    starter, standin = h.lineup["G1"], h.lineup["G2"]
    starter.overall = 90; standin.overall = 80
    # Stand-in held G1 slot during injury; starter healthy again.
    h.lineup["G1"], h.lineup["G2"] = standin, starter
    sim = SpatialHockeySim(h, a, seed=1, record_stats=False)
    assert sim.goalies["home"].pid == starter.id
    assert sim.backup_goalies["home"].pid == standin.id
    # Close tandem: user's G1 slot stands.
    starter.overall = 82
    sim2 = SpatialHockeySim(h, a, seed=1, record_stats=False)
    assert sim2.goalies["home"].pid == standin.id
