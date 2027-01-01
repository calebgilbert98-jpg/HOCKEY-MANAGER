# Claude A handoff (release owner, lanes A and C), 2026-12-31 23:15 Halifax

Caleb is moving this work to Claude Code. Read CLAUDE.md, LANES.md, then this.

## Branches
| Branch | State |
|---|---|
| `native-ui` `8d840ed8` | 0.26.110. Full suite: 2116 passed, 0 failed. Check the release finished (LANES.md has the result). |
| `claude/a-severity-1` `32276860` | One commit ahead of live: bought-out players reach free agency, AI clubs respect the one-year ban, full inbox never drops an open decision, mail ages by the career date. Full suite green: 2120 passed, 0 failed. Next step: bump to 0.26.111, add CHANGELOG and whats_new, release. |
| `claude/a-medium-wip` `2c113d8` | On top of the above. NOT finished, see below. |

Release = bump the version files, run the full suite on a `claude/**` branch, then fast-forward push to `native-ui`.

## Finish on claude/a-medium-wip
`tests/run_all.py` now runs the ten test files that hold no pytest tests as scripts. They had been counted as passes. Two fail:
- `test_beta10_sim_parity.py`: "on-ice cache key includes shift unit" reads the source of `_get_on_ice`, but the key moved to `_on_ice_cache_lookup` (simulation.py:11277). Check the key still holds the shift unit, then point the test there. Lane B file.
- `test_is_goalie_sweep.py`: `scouting_profiles._is_goalie_player` keeps its own logic. Delegate to `position_utils.is_goalie`, rerun, repeat for any others.
- Four more need real Qt (goalies_tab_position, player_card_bars, staff_attribute_bars, staff_detail_card). Only CI can tell.
The trade-up, old-save migration, 33-club and junior-award changes have no new tests yet.

## Next, by severity
1. Merge `claude/b-composites-core` (#52). Compare goals per game before and after (`handoff/gpg.py`); the old average was 3.05 to 3.17 per team.
2. Claude C's #56, #57, #58 once they leave draft.
3. Fantasy draft in multiplayer still has the AI pick for remote GMs. The entry draft fix (`remote_pick_tick` in native_ui/screens/draft.py) is the pattern.
4. Shared: disconnect hands a club to the AI; Apply Pricing and board-expectation exploits; Quick shootouts booked as overtime wins.
5. Medium, lanes A and C: sealed ratings in pipeline_live AI moves, draft_central timer and `_next_pick_id`, `grade_cap` order, `preseason_stories` and `rights_news` not saved, 256 MiB save limit unchecked on write.

## Not proven
- The June draft in 0.26.110 was not reached in a long run; it has unit tests only. Two season runs were stopped early (about 1 March 2027 and November 2026) with no errors. Run `handoff/soak.py TREE SEED 2027-09-20 LOG` through the draft.
- The remote draft clock has not been tried between two real computers.
- Closing the window now always saves, about 5 seconds on a full-size league.

## Held on purpose
- Long-term player growth, including defence breakouts: Caleb said not to balance it yet.
- Branch protection on `native-ui`: offered, never approved.
