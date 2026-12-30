"""Fantasy draft beta hunt: undo reroll, cap/quota bypass, true-OVR leak.

Guards:
1. Undo cannot reroll AI picks: rewound AI picks replay identically,
   at most UNDO_LIMIT information-revealing undos per draft, free
   misclick undo before AI picks land, journal round-trips the state.
2. User picks enforce the same hard cap/quota legality as the AI
   pool filter (quota ceiling; top-23 core payroll + minimum reserve
   vs cap, incl. late-drafted stars), with a no-legal-player escape
   so the draft can never soft-lock. Assistant/auto-pick stay legal.
3. Pool/status/card show scout-belief OVR (centre = sort key,
   ovr_text = fog range), never sealed true overall; pending quotas
   come from the manager formula (sum to 40, not hardcoded 44).
"""
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from fantasy_draft import (DraftConfiguration, FantasyDraftManager,
                           quotas_for_rounds)
from game_classes import Player, PlayerPosition as Pos, Team

MIX = ([Pos.CENTER] * 9 + [Pos.LEFT_WING] * 9 + [Pos.RIGHT_WING] * 8
       + [Pos.LEFT_DEFENSE] * 7 + [Pos.RIGHT_DEFENSE] * 7
       + [Pos.GOALIE] * 4)


def _mk(i, pos, ovr, salary=1_000_000, age=26):
    p = Player(f"P{i}", "X", age, pos)
    p.id = f"p{i}"
    p.overall = ovr
    p.overall_rating = lambda v=ovr: v
    p.contract.salary = salary
    p.contract.years_remaining = 3
    return p


def _build(nteams=4, rounds=40, salary_fn=None):
    teams = [Team(f"Team {i}", "City", "Div", "Conf")
             for i in range(nteams)]
    players, i = [], 0
    for _ in range(nteams):
        for pos in MIX:
            ovr = 92 - (i % 25)
            sal = salary_fn(i, pos) if salary_fn else 1_000_000
            players.append(_mk(i, pos, ovr, sal))
            i += 1
    mgr = FantasyDraftManager(teams, players,
                              DraftConfiguration(rounds=rounds))
    mgr.draft_started = True
    mgr.user_team = teams[0]
    mgr.draft_order = list(teams)  # user picks first, then snake
    mgr.setup_draft_picks()
    return mgr, teams


def _game(mgr, teams):
    gm = NS(league=NS(teams=teams, fantasy_draft_manager=mgr),
            user_team=teams[0], pending_fantasy_draft=True,
            startup_settings={})
    return NS(game_manager=gm, user_team=teams[0], league=gm.league)


def _seq(mgr):
    return [(pk.overall_pick, pk.player.id if pk.player else None)
            for pk in mgr.draft_picks[:mgr.current_pick]]


def _fdmod():
    try:
        import PySide6  # noqa: F401
    except Exception:
        try:
            import pytest
            pytest.skip("real PySide6 required")
        except ImportError:
            raise RuntimeError("real PySide6 required")
    import native_ui.screens.fantasy_draft as fdmod
    return fdmod


# ---------------------------------------------------------------- undo
def test_undo_replays_ai_picks_deterministically_and_is_limited():
    fdmod = _fdmod()
    mgr, teams = _build()
    game = _game(mgr, teams)
    avail = sorted(mgr.get_available_players(),
                   key=lambda p: -p.overall_rating())
    assert fdmod.make_fantasy_pick(game, avail[0].id) == ""
    assert fdmod.advance_fantasy_draft(game) == ""
    first = _seq(mgr)
    assert len(first) > 1  # AI picks landed after the user pick
    for _ in range(mgr.UNDO_LIMIT):
        assert fdmod.undo_last_user_pick(game) == ""
        assert fdmod.make_fantasy_pick(game, avail[0].id) == ""
        assert fdmod.advance_fantasy_draft(game) == ""
        assert _seq(mgr) == first, "undo rerolled AI outcomes"
    err = fdmod.undo_last_user_pick(game)
    assert "Undo limit" in err
    assert _seq(mgr) == first  # refused undo changed nothing


def test_undo_before_ai_picks_is_free_and_journal_roundtrips():
    fdmod = _fdmod()
    mgr, teams = _build()
    game = _game(mgr, teams)
    avail = mgr.get_available_players()
    for _ in range(6):  # misclick undo, no AI pick in between
        assert fdmod.make_fantasy_pick(game, avail[0].id) == ""
        assert fdmod.undo_last_user_pick(game) == ""
    assert mgr.undo_count == 0
    assert fdmod.make_fantasy_pick(game, avail[0].id) == ""
    assert fdmod.advance_fantasy_draft(game) == ""
    assert fdmod.undo_last_user_pick(game) == ""
    assert mgr.undo_count == 1 and mgr._undo_replay
    st = mgr.to_state_dict(lambda p: {"id": p.id})
    assert st["undo_count"] == 1
    assert st["undo_replay"] == {str(k): v
                                  for k, v in mgr._undo_replay.items()}


def test_undo_snipe_voids_replay_for_that_slot_only():
    fdmod = _fdmod()
    mgr, teams = _build()
    game = _game(mgr, teams)
    avail = sorted(mgr.get_available_players(),
                   key=lambda p: -p.overall_rating())
    assert fdmod.make_fantasy_pick(game, avail[0].id) == ""
    assert fdmod.advance_fantasy_draft(game) == ""
    first = dict(_seq(mgr))
    ai_target = first[2]  # pick #2 was an AI club's
    assert fdmod.undo_last_user_pick(game) == ""
    # User snipes the player AI was about to take: legal, bounded.
    assert fdmod.make_fantasy_pick(game, ai_target) == ""
    assert fdmod.advance_fantasy_draft(game) == ""
    now = dict(_seq(mgr))
    assert now[1] == ai_target and now[2] != ai_target


# ------------------------------------------------------------ cap/quota
def test_user_pick_cap_blocked_with_reason():
    fdmod = _fdmod()
    mgr, teams = _build(
        salary_fn=lambda i, pos: 20_000_000
        if mgr_group(pos) == "F" else 1_000_000)
    game = _game(mgr, teams)
    blocked = ""
    guard = 0
    while not blocked and guard < 200:
        guard += 1
        cur = mgr.get_current_pick()
        assert cur is not None
        if cur.team.team_name == teams[0].team_name:
            fwd = next(p for p in mgr.get_available_players()
                       if mgr._pos_group(p) == "F")
            blocked = fdmod.make_fantasy_pick(game, fwd.id)
            if not blocked:
                assert fdmod.advance_fantasy_draft(game) == ""
        else:
            assert fdmod.advance_fantasy_draft(game, step=True) == ""
    assert blocked.startswith("Cap:"), blocked
    mine = mgr._team_drafted_players(teams[0])
    assert sum(mgr._aav(p) for p in mine) <= 104_000_000


def mgr_group(pos):
    return "G" if pos == Pos.GOALIE else \
        "D" if pos in (Pos.LEFT_DEFENSE, Pos.RIGHT_DEFENSE) else "F"


def test_user_pick_quota_blocked_and_ai_never_exceeds_quota():
    fdmod = _fdmod()
    mgr, teams = _build()
    game = _game(mgr, teams)
    # Draft forwards only until the F quota ceiling blocks.
    blocked, guard = "", 0
    while not blocked and guard < 400:
        guard += 1
        cur = mgr.get_current_pick()
        assert cur is not None, "draft stalled before quota block"
        if cur.team.team_name == teams[0].team_name:
            fwd = next(p for p in mgr.get_available_players()
                       if mgr._pos_group(p) == "F")
            blocked = fdmod.make_fantasy_pick(game, fwd.id)
            if not blocked:
                assert fdmod.advance_fantasy_draft(game) == ""
        else:
            assert fdmod.advance_fantasy_draft(game, step=True) == ""
    assert "quota full" in blocked, blocked
    counts = {g: 0 for g in "FDG"}
    for p in mgr._team_drafted_players(teams[0]):
        counts[mgr._pos_group(p)] += 1
    assert counts["F"] == mgr._quotas()["F"]
    # Finish the draft AI-only: every club lands exactly on quota.
    assert fdmod.advance_fantasy_draft(game, whole=True) == ""
    for t in teams:
        c = {g: 0 for g in "FDG"}
        for p in mgr._team_drafted_players(t):
            c[mgr._pos_group(p)] += 1
        assert c == mgr._quotas(), (t.team_name, c)


def test_late_star_counts_against_cap_depth_buries():
    mgr, teams = _build()
    team = teams[0]
    # Cheap core: 23 drafted at $4M, OVR 80 (top-23 = $92M).
    core = [_mk(900 + i, Pos.CENTER, 80, 4_000_000) for i in range(23)]
    for i, p in enumerate(core):
        mgr.draft_picks[i].team = team
        mgr.draft_picks[i].player = p
    mgr.current_pick = 23
    # F quota is also full (23 F drafted), so use D pieces to
    # isolate the cap rule: star cracks top 23, depth buries.
    depth_d = _mk(992, Pos.LEFT_DEFENSE, 60, 20_000_000)
    star_d = _mk(993, Pos.LEFT_DEFENSE, 95, 20_000_000)
    ok, why = mgr.pick_legality(team, star_d, [star_d, depth_d])
    assert not ok and why.startswith("Cap:"), why
    ok, why = mgr.pick_legality(team, depth_d, [star_d, depth_d])
    assert ok, why


def test_no_legal_player_escape_never_softlocks():
    # Every remaining player breaches the cap: pick must be allowed.
    mgr, teams = _build(salary_fn=lambda i, pos: 20_000_000)
    team = teams[0]
    for i in range(4):
        p = _mk(900 + i, Pos.CENTER, 85, 20_000_000)
        mgr.draft_picks[i].team = team
        mgr.draft_picks[i].player = p
    mgr.current_pick = 4
    cand = mgr.get_available_players()[0]
    ok, _why = mgr.pick_legality(team, cand)
    assert ok
    assert mgr.legal_pool(team)  # falls back, never empty
    assert mgr.make_ai_pick(team) is not None


def test_nothing_legal_escape_is_least_breach_only():
    # Core already at the cap: even the cheapest pick breaches, but
    # that must not unlock drafting stars under the escape hatch.
    mgr, teams = _build()
    team = teams[0]
    for i in range(22):
        p = _mk(900 + i, Pos.CENTER, 80, 4_700_000)
        mgr.draft_picks[i].team = team
        mgr.draft_picks[i].player = p
    mgr.current_pick = 22
    cheap = _mk(990, Pos.LEFT_DEFENSE, 70, 3_000_000)
    star = _mk(991, Pos.LEFT_DEFENSE, 95, 20_000_000)
    ok, _why = mgr.pick_legality(team, cheap, [cheap, star])
    assert ok
    ok, why = mgr.pick_legality(team, star, [cheap, star])
    assert not ok and "least-breach" in why, why
    assert mgr.legal_pool(team, [cheap, star]) == [cheap]


def test_assistant_and_autopick_stay_legal():
    fdmod = _fdmod()
    mgr, teams = _build(
        salary_fn=lambda i, pos: 20_000_000
        if mgr_group(pos) == "F" else 1_000_000)
    game = _game(mgr, teams)
    # Fill user cap with 4 pricey forwards via direct slots, then
    # assistant must not recommend another $20M forward.
    for i in range(4):
        p = _mk(900 + i, Pos.CENTER, 85, 20_000_000)
        mgr.draft_picks[i].team = teams[0]
        mgr.draft_picks[i].player = p
    mgr.current_pick = 4
    mgr.draft_picks[4].team = teams[0]
    recs = mgr.assistant_recommendations(teams[0], 5)
    assert recs
    for _score, pl, _why in recs:
        ok, why = mgr.pick_legality(teams[0], pl)
        assert ok, (pl.full_name, why)
    # Queue an illegal target on top of a legal one: auto-pick skips.
    illegal = next(p for p in mgr.get_available_players()
                   if mgr._pos_group(p) == "F")
    legal = next(p for p in mgr.get_available_players()
                 if mgr._pos_group(p) == "G")
    assert mgr.queue_add(illegal.id) and mgr.queue_add(legal.id)
    assert fdmod.auto_pick_user(game) == ""
    assert mgr.draft_picks[4].player.id == legal.id


# ------------------------------------------------------------------ fog
def test_pool_status_and_card_show_belief_not_true_ovr():
    fdmod = _fdmod()
    from scouting_profiles import belief_overall_fail_closed
    mgr, teams = _build()
    game = _game(mgr, teams)
    st = fdmod.get_fantasy_status(game)
    avail = st["available"]
    assert avail and st["undo_limit"] == mgr.UNDO_LIMIT
    by_id = {str(p.id): p for p in mgr.all_players}
    for d in avail[:60]:
        p = by_id[d["id"]]
        assert d["overall"] == int(round(
            belief_overall_fail_closed(p, team=teams[0]))), d
        assert "–" in d["ovr_text"], d  # fog range, not exact
    # Sorted by belief centre, descending.
    centres = [d["overall"] for d in avail]
    assert centres == sorted(centres, reverse=True)
    card = fdmod.player_card_data(game, avail[0]["id"])
    assert card["overall"] == avail[0]["overall"]
    assert "–" in card["ovr_text"]


def test_pending_quotas_sum_to_rounds():
    assert sum(quotas_for_rounds(40).values()) == 40
    fdmod = _fdmod()
    assert fdmod._quotas40() == quotas_for_rounds(40)


if __name__ == "__main__":
    test_undo_replays_ai_picks_deterministically_and_is_limited()
    test_undo_before_ai_picks_is_free_and_journal_roundtrips()
    test_undo_snipe_voids_replay_for_that_slot_only()
    test_user_pick_cap_blocked_with_reason()
    test_user_pick_quota_blocked_and_ai_never_exceeds_quota()
    test_late_star_counts_against_cap_depth_buries()
    test_no_legal_player_escape_never_softlocks()
    test_nothing_legal_escape_is_least_breach_only()
    test_assistant_and_autopick_stay_legal()
    test_pool_status_and_card_show_belief_not_true_ovr()
    test_pending_quotas_sum_to_rounds()
    print("fantasy undo/cap/fog PASS")
