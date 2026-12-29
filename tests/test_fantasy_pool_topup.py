"""Fantasy pool top-up: generated fillers instead of shortened draft.

Confirmed design: pool < rounds x teams generates labelled depth
fillers (canonical PlayerGenerator, AHL/junior tiers, quota-aware
positions) so the draft runs its full rounds. Normal pool untouched.
Guard layer (top_up_pool=False) covered by pool-exhaustion tests.
Run: python3 tests/test_fantasy_pool_topup.py
"""
import os, sys
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

def _teams(n=4):
    from game_classes import Team
    return [Team(f"Team {i}", "City", "Div", "Conf") for i in range(n)]

def _players(n, prefix):
    from game_classes import Player, PlayerPosition as Pos
    cycle = [Pos.CENTER, Pos.LEFT_WING, Pos.RIGHT_WING,
             Pos.LEFT_DEFENSE, Pos.RIGHT_DEFENSE, Pos.GOALIE]
    out = []
    for i in range(n):
        p = Player(f"{prefix}{i}", "Pool", 20 + i % 15, cycle[i % 6])
        p.id = f"{prefix}-{i}"; out.append(p)
    return out

def _mgr(teams, players, rounds=10):
    from fantasy_draft import DraftConfiguration, FantasyDraftManager
    mgr = FantasyDraftManager(teams, players, DraftConfiguration(rounds=rounds))
    mgr.draft_started = True; mgr.user_team = teams[0]
    return mgr

def _drive(mgr, guard=2000):
    n = 0
    while not mgr.is_draft_complete() and n < guard:
        cur = mgr.get_current_pick()
        if cur is None: break
        pick = mgr.make_ai_pick(cur.team)
        if pick is None or not mgr.make_pick(pick): break
        mgr.assign_drafted_player(cur.team, pick); n += 1
    return n

def test_small_pool_tops_up_to_full_rounds():
    teams, pool = _teams(), _players(5, "small")
    mgr = _mgr(teams, pool, rounds=10)
    assert mgr.pool_topup == 35 and mgr.pool_shortfall == 0
    assert len(mgr.draft_picks) == 40 and len(mgr.all_players) == 40
    fillers = [p for p in mgr.all_players if getattr(p, "generated_filler", False)]
    assert len(fillers) == 35
    assert all(p.former_team == "Generated (pool top-up)" for p in fillers)
    assert len({p.id for p in mgr.all_players}) == 40
    assert _drive(mgr) == 40 and mgr.is_draft_complete()
    from fantasy_draft import audit_fantasy_draft
    class L: pass
    league = L(); league.teams = teams
    assert any("topped up" in i for i in audit_fantasy_draft(mgr, league))

def test_empty_pool_tops_up():
    mgr = _mgr(_teams(), [], rounds=10)
    assert mgr.pool_topup == 40 and len(mgr.draft_picks) == 40
    assert _drive(mgr) == 40 and mgr.is_draft_complete()

def test_normal_pool_no_fillers():
    mgr = _mgr(_teams(), _players(50, "normal"), rounds=10)
    assert mgr.pool_topup == 0 and len(mgr.all_players) == 50
    assert not any(getattr(p, "generated_filler", False) for p in mgr.all_players)

def test_32_team_40_round_shortfall():
    teams, pool = _teams(32), _players(1120, "big")
    mgr = _mgr(teams, pool, rounds=40)
    assert mgr.planned_picks == 1280 and mgr.pool_topup == 160
    assert len(mgr.draft_picks) == 1280 and mgr.pool_shortfall == 0
    from collections import Counter
    counts = Counter(mgr._pos_group(p) for p in mgr.all_players)
    assert counts["G"] >= 128 and counts["D"] >= 416, counts

def test_journal_carries_topup_count():
    teams, pool = _teams(), _players(5, "journal")
    mgr = _mgr(teams, pool, rounds=10)
    state = mgr.to_state_dict(lambda p: {"id": p.id})
    assert state["pool_topup"] == 35

if __name__ == "__main__":
    test_small_pool_tops_up_to_full_rounds()
    test_empty_pool_tops_up()
    test_normal_pool_no_fillers()
    test_32_team_40_round_shortfall()
    test_journal_carries_topup_count()
    print("fantasy pool topup OK")
