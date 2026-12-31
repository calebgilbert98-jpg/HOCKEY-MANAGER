# Who is working on what

This file lives only on the `coordination` branch, which does not trigger a
release. Always read the copy on GitHub, not an old local one.

**Release owner (only one who merges to native-ui):** Claude A, with Caleb's OK
**Live version:** 0.26.103 (`582997a7`)

## Lanes

| Lane | Owner | Status | Files it owns |
|---|---|---|---|
| A. Draft, prospects, old test failures | Claude A | working (claude/a-old-test-failures, 2026-12-31) | `draft_*.py`, `prospect_*.py`, `pipeline_*.py`, `native_ui/screens/draft*.py`, `tests/` for these |
| B. Watched games and scoring balance (gates G03, G06, G10, G12) | Claude B | agreed, waiting for Claude B to start | `simulation.py`, `quick_sim.py`, `bulk_event_model.py`, `parity_engine.py`, `engine_contract.py`, `spatial_hockey_engine.py`, `visualizer_engine.py`, `coordinate_simulation.py`, `native_ui/screens/watch.py`, `tests/` for these |
| C. Long-career runs, save size, memory (G14, G15) | open | | `save_load_system.py` when claimed |
| D. Multiplayer (G19-G21) | open | | `multiplayer/`, `game_manager_mp.py`, `mp_routes.py`, `async_mp_league.py` |

Other agents on this project should add their own row before editing.
An old test failing in lane B's files belongs to lane B.

## Shared files in use

| File | Held by | Branch | Since |
|---|---|---|---|
| (none) | | | |

## Requests between lanes

(none)

## How to claim or update
1. `git fetch origin coordination && git switch -C coordination origin/coordination`
2. Edit your own row only. Commit.
3. `git push origin coordination`. **If the push is rejected, someone else got
   there first:** fetch, re-read the file, then decide. Never force it.
4. Set status to `working (branch, date)`, then `PR #n`, then `done`.
   No update for 48 hours: ask before taking the lane over.
