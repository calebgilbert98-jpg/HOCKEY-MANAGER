"""Beta13 laneB: GP ledger reconciliation + classification audit pins.

Soak GP captured ~1000/team vs 1512 dressed slots while dress-only
full-84 was NHL-band. Classification: direct-append roster joins
(recall/call-up/sign) never opened a stint anchor, EOS synthesize
sealed a zero delta; playoff fold credited full-roster playoff GP
that the reg stint snapshot subtracted; undrafted pool sat outside
the EOS loop; FA prune deleted pending stints unstamped.
"""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import game_classes as gc


def make_player(gp=0, g=0, a=0, playoff_gp=0):
    p = SimpleNamespace()
    p.stats = SimpleNamespace(
        games_played=gp, goals=g, assists=a, penalties_in_minutes=0,
        shots=0, wins=0, losses=0, saves=0, shots_against=0,
        goals_against=0, shutouts=0)
    p.playoff_stats = SimpleNamespace(
        games_played=playoff_gp, goals=0, assists=0,
        penalties_in_minutes=0, shots=0, wins=0, losses=0, saves=0,
        shots_against=0, goals_against=0, shutouts=0)
    p.stint_anchor = None
    p._stint_pending = []
    p.season_history = []
    return p


def test_reconcile_no_anchor_full_season():
    # Direct-append recall: 84 GP, no anchor, EOS synthesize seals 0.
    p = make_player(gp=84, g=30, a=40)
    gc.open_stint(p, "TOR")          # EOS synthesize at current stats
    sealed = gc.close_stint(p)
    assert sealed["gp"] == 0         # the bug, pinned
    rec = gc.reconcile_stints(p, "TOR")
    assert rec is not None and rec["gp"] == 84 and rec["g"] == 30
    assert sum(s["gp"] for s in p._stint_pending) == 84


def test_reconcile_partial_anchor_shortfall_only():
    # Anchor opened mid-season at 40 GP; season ends at 84.
    p = make_player(gp=40, g=10, a=10)
    gc.open_stint(p, "TOR")
    p.stats.games_played = 84
    p.stats.goals = 30
    gc.close_stint(p)
    assert p._stint_pending[0]["gp"] == 44
    # 40 GP before the anchor belong to an earlier stint already
    # sealed pending -- reconciliation must not double-count them.
    p._stint_pending.insert(0, {"team": "BOS", "gp": 40, "g": 10,
                                "a": 10, "pim": 0, "shots": 0, "w": 0,
                                "l": 0, "sv": 0, "sa": 0, "ga": 0,
                                "so": 0})
    assert gc.reconcile_stints(p, "TOR") is None
    assert sum(s["gp"] for s in p._stint_pending) == 84


def test_reconcile_excess_left_untouched():
    # Prior-season unstamped stint: pending sum above snapshot.
    p = make_player(gp=50)
    p._stint_pending = [{"team": "TOR", "gp": 120, "g": 0, "a": 0,
                         "pim": 0, "shots": 0, "w": 0, "l": 0, "sv": 0,
                         "sa": 0, "ga": 0, "so": 0}]
    assert gc.reconcile_stints(p, "TOR") is None
    assert p._stint_pending[0]["gp"] == 120


def test_reconcile_playoff_gp_not_in_reg_line():
    # Dressed playoff player: stats GP includes playoffs, snapshot
    # subtracts them; reconciliation targets the reg line only.
    p = make_player(gp=104, g=35, playoff_gp=20)
    rec = gc.reconcile_stints(p, "TOR")
    assert rec["gp"] == 84


def test_reconcile_no_team_no_stint():
    p = make_player(gp=10)
    assert gc.reconcile_stints(p) is None
    assert p._stint_pending == []


def test_playoff_fold_dressed_only():
    from playoff_system import PlayoffBracket
    dressed = make_player()
    dressed.id = 1
    dressed.playoff_stats = SimpleNamespace(
        games_played=0, goals=0, assists=0, saves=0, shots_against=0,
        goals_against=0, shutouts=0, wins=0, losses=0)
    scratch = make_player()
    scratch.id = 2
    scratch.playoff_stats = SimpleNamespace(
        games_played=0, goals=0, assists=0, saves=0, shots_against=0,
        goals_against=0, shutouts=0, wins=0, losses=0)
    sim = SimpleNamespace(
        game_stats={1: {"player": dressed, "g": 1, "a": 0},
                    2: {"player": scratch, "g": 0, "a": 0}},
        _gp_credited_ids={1},
        _selected_goalie=lambda t: None)
    bracket = PlayoffBracket.__new__(PlayoffBracket)
    bracket._fold_playoff_stats(sim, SimpleNamespace(),
                                SimpleNamespace(), True)
    assert dressed.playoff_stats.games_played == 1
    assert dressed.playoff_stats.goals == 1
    assert scratch.playoff_stats.games_played == 0


def test_recall_opens_stint_anchor():
    import roster_limits as rl
    p = make_player()
    p.id = 7
    p.primary_position = SimpleNamespace(name="CENTER", value="C")
    p.is_injured = False
    p.suspension_games_remaining = 0
    p.contract = SimpleNamespace(salary=800_000, two_way=True)
    p.overall_rating = lambda: 75.0
    team = SimpleNamespace(team_name="Toronto Maple Leafs",
                           roster=[], ahl_roster=[p], prospects=[])
    orig_cands = rl.recall_candidates
    orig_fits = rl._recall_fits_cap
    rl.recall_candidates = lambda t, sk, go: [p]
    rl._recall_fits_cap = lambda t, pl: True
    try:
        recalled = rl.recall_best_available(team, need_skaters=1)
    finally:
        rl.recall_candidates = orig_cands
        rl._recall_fits_cap = orig_fits
    assert recalled == [p]
    assert isinstance(p.stint_anchor, dict)
    assert p.stint_anchor["team"] == gc._team_abbr_safe(
        "Toronto Maple Leafs")


def test_archive_deleted_player_keeps_history():
    league = SimpleNamespace(retired_players=[])
    p = make_player(gp=84, g=20, a=30)
    p.id = 99
    p.full_name = "Gone Guy"
    p.team_name = "Toronto Maple Leafs"
    p.primary_position = SimpleNamespace(name="CENTER", value="C")
    snap = gc.archive_deleted_player(league, p, 2026)
    assert snap is not None
    assert league.retired_players[0]["season_history"][0]["gp"] == 84
    assert league.retired_players[0]["season_history"][0]["season"] == 2026
    # dedupe by id on repeat archive
    gc.archive_deleted_player(league, p, 2026)
    assert len(league.retired_players) == 1
