"""Fantasy draft pool-exhaustion dead-end regression.

Pool smaller than rounds x teams (e.g. 32 x 40 = 1,280 picks vs a
1,120-player pool) used to strand the draft forever: make_ai_pick
returned None, native advance/sim-rest broke out of their loops and
returned "" (success), is_draft_complete() stayed False, pending
stayed True, and every button re-rendered the same on-the-clock
state with 0 players in the pool. No completion, no error, no exit.

Contract (guard layer; pool top-up is the primary design now --
see test_fantasy_pool_topup.py. These scenarios disable top-up
to prove the guard still completes instead of dead-ending when
top-up is off or generation fails):
- Draft slots are capped at the unique pool size, so total_picks /
  the board never promise picks nobody can fill; the shortfall is
  recorded (planned_picks / pool_shortfall) and surfaced by
  audit_fantasy_draft (which the completion inbox already prints).
- is_draft_complete() is also True when the pool empties mid-draft
  (pool shrank after construction, duplicate-id collapse, restored
  journal), so every existing completion path fires.
- A restored pre-fix journal (full pick list, empty pool) truncates
  to the players that actually exist and reads complete.
- Pool >= picks is unchanged: full rounds, leftovers stay available.

Run: QT_QPA_PLATFORM=offscreen python3 tests/test_fantasy_pool_exhaustion.py
Native-screen scenarios need real PySide6; they skip under pytest
when it is unavailable, backend scenarios always run.
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PUCK_DYNASTY_NO_MODAL", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))


def _teams(n=4):
    from game_classes import Team
    return [Team(f"Team {i}", "City", "Div", "Conf") for i in range(n)]


def _players(n, prefix):
    from game_classes import Player, PlayerPosition as Pos
    cycle = [Pos.CENTER, Pos.LEFT_WING, Pos.RIGHT_WING,
             Pos.LEFT_DEFENSE, Pos.RIGHT_DEFENSE, Pos.GOALIE]
    out = []
    for i in range(n):
        p = Player(f"{prefix}{i}", "Pool", 20 + i % 15, cycle[i % len(cycle)])
        p.id = f"{prefix}-{i}"
        out.append(p)
    return out


def _mgr(teams, players, rounds=10):
    from fantasy_draft import DraftConfiguration, FantasyDraftManager
    mgr = FantasyDraftManager(teams, players,
                              DraftConfiguration(rounds=rounds, top_up_pool=False))
    mgr.draft_started = True
    mgr.user_team = teams[0]
    return mgr


def _drive_ai(mgr, guard=500):
    """The advance/sim-rest loop shape every caller uses."""
    n = 0
    while not mgr.is_draft_complete() and n < guard:
        cur = mgr.get_current_pick()
        if cur is None:
            break
        pick = mgr.make_ai_pick(cur.team)
        if pick is None or not mgr.make_pick(pick):
            break
        mgr.assign_drafted_player(cur.team, pick)
        n += 1
    return n


def _state(mgr):
    return (f"current={mgr.current_pick} total={len(mgr.draft_picks)} "
            f"avail={len(mgr.get_available_players())} "
            f"complete={mgr.is_draft_complete()}")


def test_small_pool_completes_instead_of_dead_ending():
    teams, pool = _teams(), _players(5, "small")
    mgr = _mgr(teams, pool, rounds=10)  # planned 40 picks, pool 5
    print("small pool at start:", _state(mgr))
    made = _drive_ai(mgr)
    print(f"small pool after drive: made={made}", _state(mgr))
    assert made == 5, made
    assert mgr.is_draft_complete(), _state(mgr)
    assert mgr.current_pick == 5
    assert len(mgr.draft_picks) == 5, len(mgr.draft_picks)
    assert mgr.get_current_pick() is None
    assert mgr.make_ai_pick(teams[0]) is None  # empty, but complete
    assert mgr.planned_picks == 40
    assert mgr.pool_shortfall == 35
    assert mgr.pool_exhausted() is True
    from fantasy_draft import audit_fantasy_draft

    class _League:
        pass
    league = _League()
    league.teams = teams
    issues = audit_fantasy_draft(mgr, league)
    print("small pool audit:", issues)
    assert any("pool" in i.lower() for i in issues), issues


def test_duplicate_pool_entries_do_not_inflate_slots():
    teams = _teams()
    pool = _players(5, "dup")
    mgr = _mgr(teams, pool + list(pool), rounds=10)  # 10 entries, 5 ids
    print("duplicate pool:", _state(mgr))
    assert len(mgr.all_players) == 5, len(mgr.all_players)
    assert len(mgr.get_available_players()) == 5
    assert len(mgr.draft_picks) == 5, len(mgr.draft_picks)
    assert _drive_ai(mgr) == 5
    assert mgr.is_draft_complete(), _state(mgr)


def test_pool_shrinking_mid_draft_still_completes():
    teams, pool = _teams(), _players(40, "shrink")
    mgr = _mgr(teams, pool, rounds=10)  # exactly enough at construction
    assert len(mgr.draft_picks) == 40 and mgr.pool_shortfall == 0
    assert _drive_ai(mgr, guard=3) == 3
    # Pool collapses after construction (duplicate-id merge, external
    # removal): nobody left to draft with 37 slots still open.
    mgr.all_players = [pk.player for pk in mgr.draft_picks if pk.player]
    print("shrunk pool:", _state(mgr))
    assert mgr.get_available_players() == []
    assert mgr.pool_exhausted() is True
    assert mgr.is_draft_complete(), _state(mgr)
    assert mgr.get_current_pick() is None
    assert _drive_ai(mgr) == 0  # terminates, never spins


def test_empty_pool_backend_is_complete_not_stuck():
    teams = _teams()
    mgr = _mgr(teams, [], rounds=10)
    print("empty pool:", _state(mgr))
    assert len(mgr.draft_picks) == 0
    assert mgr.is_draft_complete()
    assert mgr.get_current_pick() is None
    assert mgr.make_ai_pick(teams[0]) is None


def test_normal_pool_unchanged():
    teams, pool = _teams(), _players(50, "normal")
    mgr = _mgr(teams, pool, rounds=10)  # 40 picks, 50 players
    assert len(mgr.draft_picks) == 40
    assert mgr.planned_picks == 40 and mgr.pool_shortfall == 0
    assert not mgr.is_draft_complete()
    assert _drive_ai(mgr) == 40
    assert mgr.is_draft_complete()
    assert len(mgr.get_available_players()) == 10  # leftovers are FAs
    assert mgr.pool_exhausted() is False


def test_restored_exhausted_journal_reads_complete():
    from fantasy_draft import FantasyDraftManager
    teams, pool = _teams(), _players(5, "journal")
    mgr = _mgr(teams, pool, rounds=10)
    _drive_ai(mgr)
    state = mgr.to_state_dict(lambda p: {"id": p.id})
    # Simulate a pre-fix journal: no shortfall fields, pick owners for
    # the full planned 40 slots, empty undrafted pool.
    state.pop("planned_picks", None)
    state.pop("pool_shortfall", None)
    names = [t.team_name for t in teams]
    state["pick_owners"] = [names[i % len(names)] for i in range(40)]
    by_id = {p.id: p for p in pool}

    class _League:
        pass
    league = _League()
    league.teams = teams
    restored = FantasyDraftManager.from_state_dict(
        state, league, lambda d: by_id[d["id"]])
    print("restored journal:", _state(restored))
    assert restored.is_draft_complete(), _state(restored)
    assert len(restored.draft_picks) == 5, len(restored.draft_picks)
    assert restored.current_pick == 5
    assert restored.get_current_pick() is None
    assert restored.pool_shortfall == 35


def _native_game(teams, mgr):
    class _League:
        pass

    class _GM:
        pass
    league = _League()
    league.teams = teams
    league.fantasy_draft_manager = mgr
    gm = _GM()
    gm.league = league
    gm.user_team = teams[0]
    gm.pending_fantasy_draft = True
    gm._web_fantasy_completed = None
    gm.startup_settings = {}
    gm.checkpoint_manager = None
    return gm, league


def _native_mod():
    try:
        import native_ui.screens.fantasy_draft as fdmod
    except Exception:
        try:
            import pytest
            pytest.skip("real PySide6 required")
        except ImportError:
            print("SKIP native scenarios: real PySide6 required")
            return None
    return fdmod


def test_native_sim_rest_completes_and_clears_pending():
    fdmod = _native_mod()
    if fdmod is None:
        return
    teams, pool = _teams(), _players(5, "native")
    mgr = _mgr(teams, pool, rounds=10)
    gm, league = _native_game(teams, mgr)
    err = fdmod.advance_fantasy_draft(gm, whole=True)
    print(f"native sim-rest: err={err!r} pending={gm.pending_fantasy_draft} "
          f"{_state(mgr)} completed={gm._web_fantasy_completed}")
    assert err == "", err
    assert mgr.is_draft_complete(), _state(mgr)
    assert gm.pending_fantasy_draft is False
    assert gm._web_fantasy_completed is not None
    assert league.fantasy_draft_manager is None
    st = fdmod.get_fantasy_status(gm)
    print("native status after sim-rest:", st)
    assert st.get("completed") is True


def test_native_user_pick_of_last_player_completes():
    fdmod = _native_mod()
    if fdmod is None:
        return
    teams, pool = _teams(), _players(1, "lastpick")
    mgr = _mgr(teams, pool, rounds=10)
    mgr.user_team = mgr.get_current_pick().team
    gm, league = _native_game(teams, mgr)
    gm.user_team = mgr.user_team
    err = fdmod.make_fantasy_pick(gm, pool[0].id)
    print(f"native last user pick: err={err!r} "
          f"pending={gm.pending_fantasy_draft} {_state(mgr)}")
    assert err == "", err
    assert mgr.is_draft_complete(), _state(mgr)
    assert gm.pending_fantasy_draft is False


def test_native_advance_to_user_pick_on_exhaustion_completes():
    # Pool empties on an AI pick before the user's next turn:
    # sim-to-my-pick must finish the draft, not return "" stuck.
    fdmod = _native_mod()
    if fdmod is None:
        return
    teams, pool = _teams(), _players(2, "touser")
    mgr = _mgr(teams, pool, rounds=10)
    # User is last in the order, so both pool players go to AI clubs.
    mgr.user_team = mgr.draft_order[-1]
    gm, league = _native_game(teams, mgr)
    gm.user_team = mgr.user_team
    err = fdmod.advance_fantasy_draft(gm)  # sim to my pick
    print(f"native sim-to-user exhaustion: err={err!r} "
          f"pending={gm.pending_fantasy_draft} {_state(mgr)}")
    assert err == "", err
    assert mgr.is_draft_complete(), _state(mgr)
    assert gm.pending_fantasy_draft is False


if __name__ == "__main__":
    test_small_pool_completes_instead_of_dead_ending()
    test_duplicate_pool_entries_do_not_inflate_slots()
    test_pool_shrinking_mid_draft_still_completes()
    test_empty_pool_backend_is_complete_not_stuck()
    test_normal_pool_unchanged()
    test_restored_exhausted_journal_reads_complete()
    test_native_sim_rest_completes_and_clears_pending()
    test_native_user_pick_of_last_player_completes()
    test_native_advance_to_user_pick_on_exhaustion_completes()
    print("fantasy pool exhaustion OK")
