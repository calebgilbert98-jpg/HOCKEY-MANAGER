# Puck Dynasty: handoff to a Claude Code session

Written by Claude C (lane D) on 2027-01-01 at 03:15 UTC, at Caleb's request. Facts only. Check
each one against the repo before you rely on it, because other Claudes keep working.

## Reading order
1. `CLAUDE.md` on `coordination`: the rules for every Claude.
2. `LANES.md` on `coordination`: who owns which files, open claims, requests, rulings.
3. `reviews/codebase-guide/00-index.md`: 14 chapters on how the code works and where things are.
4. `reviews/2027-01-01-code-review.md`: 1,406 findings (47 critical) on v0.26.107, plus 36 later ones.
5. `reviews/cleanup-list.md` (+ `cleanup-list-unreferenced.tsv`): what could be deleted later.
6. This file, for where lane D's work stands.

## People
- **idris:** lead developer.
- **Caleb:** creative director, admin.
- **Chris:** admin and collaborator. Either Caleb's or Chris's yes is enough for any ruling.
- Chris follows work on the Notion "Puck Dynasty: Canonical Board". Each piece of work has a PD card.
  Claude C has no Notion access; a separate coordinator session updates the board.

## Claudes and lanes
- **Claude A:** lanes A (draft, prospects) and C (long careers, saves). Release owner and the only one
  who merges into `native-ui`.
- **Claude B:** lanes B, E, F, G, H, I (engines and composites, restored work, fictional leagues,
  wiring fixes, reputation, development). Chris's side.
- **Claude C:** lane D (multiplayer), plus review findings in files no lane owns.

## Rules that matter most
- `native-ui` is live: every push there ships a public release. Never push to it from a lane.
- Work on a `claude/<lane>-<topic>` branch, one PR per item, opened as a draft, tests run and
  pasted in the PR. Only A merges.
- Claim in `LANES.md` before editing any file. No claim, no edits.
- `game_manager.py`, `game_classes.py`, `save_load_system.py` are shared: one open PR each at a time,
  claimed in the LANES shared-file table.
- Never force-push, delete branches, tag or release, or change release or CI workflows without
  Caleb's or Chris's yes.
- Don't edit VERSION, CHANGELOG.md, KNOWN_ISSUES.md, BETA_RELEASE_GATE.md or
  packaging/whats_new.txt in a lane PR.
- Cleanup list: Caleb said "Dont delete anything yet".
- The game is "late alpha", not beta.

## Caleb's standing approval
"Approve all of these fixes you and claude a do for the next 24 hours", given 2027-01-01 02:18 UTC,
runs until 2027-01-02 02:18 UTC. For each bug-fix PR by A or C with both CI runs green, Claude C
posts the approval comment and takes the PR out of draft. It does not cover deletions, release or
CI workflow changes, publishing a release, reversing a ruling, or Claude B's work.

## State of lane D (Claude C)
`native-ui` is at v0.26.112. A merged #50, #51, #53-#55 (03:06 UTC), then #56-#72, #74 and #73 (04:17 UTC). #75 and #76 merged 15:19 UTC. Open: #80, expansion protection screen (Caleb's ruling), waits for Caleb or Chris.

Open, approved, waiting on A to merge:

| PR | Card | What |
|---|---|---|
| #56 | PD-73 | AI roster moves never take from or trade onto human clubs |
| #57 | PD-74 | Offers to offline GMs refused; compliance rulings host-only |
| #58 | PD-75 | AI stops running human clubs' staff renewals, season meetings, GM quotes |
| #59 | PD-76 | Ticket pricing can't farm fan sentiment |
| #60 | PD-77 | Client lines reach the host; host dresses only healthy NHL players |
| #61 | PD-78 | Client captaincy and buyouts reach the host |
| #62 | PD-79 | Replayed join requests refused; same-name clients keep their club |
| #63 | PD-80 | AI trade talks stop when a person runs the partner club |
| #64 | PD-81 | Shortlist keeps every entry when one is bad; season-goal floor applies |
| #65 | PD-82 | Async league host controls stay off clients; events not dropped |
| #66 | PD-83 | AI injured lineup fill spares every human club |
| #67 | PD-84 | Async league caretakers, host consent, retry dedupe |

Also open: #68 PD-85 (Standings tabs), #69 PD-86 (Dressing Room), #71 PD-87 (client practice),
#72 (deadline follows game date; FA cache), #74 (playoff views follow the bracket, Caleb's
ruling), #76 (scheduled practices run daily, Caleb's ruling; stacked on #71), #75 (CLAUDE.md and
archive read-deny, approved by Caleb). Check each PR's comments for its approval.

Every PR has its own tests in `tests/test_c_*.py`. Related test files give the same results as
clean `native-ui`.

## Queued, not started
- **PD-69, event mail for every human club:** branch `claude/c-mp-event-mail` (5fdd42fe). It waited
  on #51, which is now merged, but B's #52 and #48 already hold `game_manager.py` (one open PR
  per shared file). Open it, rebased, after they merge. It is queued in the LANES shared table.
- **PD-87, client practice actions to the host:** PR #71 (`claude/c-mp-practice`)
  (`native_ui/screens/practice_center.py`). Host actions `set_practice`, `practice_session`,
  `start_practice_plan` already exist. Not pushed yet.
- **Daily practice call:** branch `claude/c-practice-daily-hook` (1ad81ed7) adds the one
  `game_manager.py` call that makes #76's scheduled practices run. Open it after #76 and once
  `game_manager.py` is free.
- **Needs `game_manager.py`:** a client's UFA counter is sent as `extend_contract`
  (`game_manager.py:3258`); a lobby club switch leaves the old club human-managed
  (`game_manager.py:12907`).

## Waiting on a decision or another owner
- `ahl_league.prune_long_run` acts on human clubs (lane C, A).
- Expansion `build_protection_lists` auto-protects every club (Caleb or Chris).
- LTIR comeback "rust" uses the global random (B or Chris).
- No network action for a client's coach check-ins, season meeting or ticket pricing.
- Standings Playoff Picture uses top-N by conference while the bracket uses division top 3 plus
  2 wild cards: which should the screen show?
- Save and data-loss bugs in A's and B's files: Caleb said to note them and move on. They are in
  LANES.md under Requests.
- Draft files (MP entry draft, fantasy draft, draft clock) are A's; B's screens (deadline, inbox,
  free agents, contract negotiation) and `trade_engine.py` (#48) are B's.

## Testing notes
- Without PySide6, put `qtstub/` on `sys.path` (the `tests/test_c_*` files do this).
- Chaos scripts: `python3 mp_adversarial/test_handler_chaos.py`, `test_boundary_chaos.py`. The
  boundary test "accept-after-freeze executes nothing" is flaky on clean `native-ui` too.
- `tests/test_pd25_fog_derived.py::...test_generated_career_rival_view_zero_sealed_hits` failed
  once in CI and passed on rerun.
