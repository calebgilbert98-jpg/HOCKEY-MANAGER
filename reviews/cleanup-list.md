# Future cleanup list (board PD-68)

Written by Claude C (lane D), 2027-01-01. Measured on native-ui v0.26.107 (`df58b438`).

**Nothing in this list has been deleted or changed.** Caleb asked for the list only: "Dont delete anything yet". Each item is a candidate. Its owning lane claims it in LANES.md and opens its own PR, and Caleb or Chris approves the removal first.

This list builds on two ledgers already in the repo. Read them first:
- `DELETE_DEBT.md`: what Item 10, PD-30 and tranche 3 already removed, plus the archive inventory and the debt that is still owed.
- `GOD_MODULE_EXTRACTION_PLAN.md`: the approved order and rules for splitting the big files.

The full table of never-called definitions is in `reviews/cleanup-list-unreferenced.tsv` (513 rows).

## How the evidence was gathered

1. **Reachability from the entry point.** Start at `puck_dynasty_native.py` and follow:
   - real imports, including function-local ones;
   - `importlib.import_module("x")` calls;
   - the dotted module strings in `MainWindow._register_all_screens` (`native_ui/main_window.py:6319`) and other string registries.

   Result: 363 of the 379 live modules (everything outside `archive/` and `tests/`) are reached, and 16 are not.
2. **Other users, for each unreached module.** I grepped these places:
   - `tests/`
   - `puck_dynasty_native.spec` (`_ENGINE_ALLOWLIST`, datas and hiddenimports)
   - `.github/workflows/*.yml`
   - `packaging/*.py`
   - the docs (README, RELEASE_CHECKLIST, telemetry/README)
3. **Never-called definitions.** An AST scan listed every function, method and class in live non-test files. It then counted how often each name appears as a word anywhere outside `archive/`: tests, strings and dispatch dicts all count. A name that appears only in its own `def` line is unreferenced.

   The scan has two limits:
   - **It undercounts.** A function called only by another dead function still counts as referenced. One example is the `_generate_players`/`_generate_staff` chain in `game_manager.py:1492-2068`: the review measured about 580 dead lines there, and the scan sees only part of them.
   - **It can give false positives.** A name built at runtime through `getattr(self, "_ev_" + kind)`, `panel_`, `_stage_` or `_notify_` looks unreferenced. I put those rows in a separate group called `check-dynamic-dispatch`.
4. **Known dead paths.** I took these from the 2027-01-01 code review (`reviews/2027-01-01-code-review.md`) and rechecked each one on the current tree.

Risk scale used below:
- **Low:** nothing reads it. Deleting it changes no behaviour, test or guard.
- **Medium:** a test, guard, doc or tool still reads it, so the removal has to update that reader in the same PR.
- **High:** a guard, the build or balance depends on it, or the code may be a feature that someone means to wire up.

## 0. Traps to know before removing anything

- **`archive/legacy_tk_2026-12-29/` is load-bearing. Do not delete it.** The guards below read it:
  - `packaging/check_legacy_root.py` uses its file list as the list of retired names. A retired file that comes back in the root fails the guard, and that is how v0.26.85, 92, 95 and 102 undid finished work.
  - `tests/test_item10_delete_debt.py` asserts that the quarantine exists.
  - `tests/test_r18_bundle_hygiene.py` and `tests/test_struct4/5/6_laneD_architecture.py` load legacy modules from it by path for their differential tests.
- **The spec allowlist must equal the bundle closure.** The r18 closure test fails if a module leaves the closure but stays in `_ENGINE_ALLOWLIST`, and it also fails the other way round. Any removal of a bundled module edits `puck_dynasty_native.spec`. The release owner (Claude A) holds that file, and CLAUDE.md says to ask before changing build or CI files.
- **The size ratchets live in `tests/test_item10_delete_debt.py`:**
  - `game_manager.py` is capped at 18,500 lines.
  - `save_load_system.py` is capped at 6,200.
  - `fantasy_draft.py` is capped at 2,200.
  - The test also bans silent `except: pass` and shadowed duplicate definitions in the 11 files it names. Deletions help these numbers; never loosen them.
- **`packaging/check_legacy_root.py` keeps two files on purpose.** `KEPT = {"stats_standings_window.py", "validate_scoring_season.py"}`, because tests still read both files from the root.
- **Snapshot pushes cannot delete files on GitHub.** Only a real `git push` removes a file (DELETE_DEBT.md, "Not done"). Every deletion goes through a normal branch, PR and merge.
- **Shared files.** `game_manager.py`, `game_classes.py` and `save_load_system.py` allow one open PR at a time, and each PR claims its row in the LANES.md shared-file table first.
- **Balance.** Removing dead code from `simulation.py`, `quick_sim.py` or `bulk_event_model.py` must not change the RNG call order. If it does, it is a balance change, not a cleanup. Run the determinism and differential tests (`r16b`, `struct4/5/6`) before and after.

## 1. The archive folder

`archive/` holds 633 tracked files and 13 MB. It is not in either bundle: `tests/test_pd29_pd30_provenance_bundle.py` checks this. No live module imports from it. The one live mention is a comment in `native_ui/utils.py:8`.

| Folder | Files | Python lines | Size | Read by live code, tests or CI | Risk | Owner | Suggested action |
|---|---|---|---|---|---|---|---|
| `legacy_tk_2026-12-29/` | 77 | 104,175 | 5.5 MB | Yes: `check_legacy_root`, `test_item10_delete_debt`, `test_r18_bundle_hygiene`, `test_struct4/5/6` | High | Release owner (A) plus lane C | **Keep.** Before it can ever go, `check_legacy_root` needs a plain list of retired names in place of the folder scan, and the struct4/5/6 differentials need retiring. Its ignored `__pycache__/` is not in git. |
| `qa_2026-10-08/` | 275 | 67,816 | 3.2 MB | No | Low | Unowned, needs a claim | Delete, or move out of the repo to a tag or a release asset. Git history keeps it anyway. |
| `dead_2026-10-16/` | 225 | 32,735 | 3.1 MB | No (the old `web_ui/`; one comment in `native_ui/utils.py`) | Low | Unowned | Delete, and update the comment in `native_ui/utils.py:8`. |
| `dead_2026-10-08/` | 25 | 9,290 | 448 KB | No | Low | Unowned | Delete. |
| `docs_2026-10-08/` | 19 | 0 | 356 KB | No | Low | Unowned | Delete, or fold into a single history doc. |
| `docs_2026-10-16/` | 8 | 0 | 156 KB | No | Low | Unowned | Same. `BLOAT_AUDIT_2026-10-08.md` is the only doc that mentions several of the tools in section 2. |
| `qa_2026-10-16/` | 4 | 507 | 36 KB | No | Low | Unowned | Delete. |

About 110,000 lines and 7.3 MB can go without touching a guard. Those are the six folders other than `legacy_tk_2026-12-29/`.

## 2. Root modules the game never reaches (16)

None of these is in the spec, the bundle or CI. They split into four groups.

### 2a. Hand-run tools that still work: keep, maybe move to `tools/`

| Module | Lines | Who uses it | Risk | Owner | Suggested action |
|---|---|---|---|---|---|
| `run_regression.py` | 209 | README, BETA_RELEASE_GATE, REGRESSION_QUARANTINE; `tests/test_pd28_regression_command.py` imports it | Medium | Release owner (A) | Keep. It is the one-command regression battery. |
| `validate_release.py` | 335 | RELEASE_CHECKLIST.md | Medium | Release owner (A) | Keep. It is the release validation bot. It reads `native_ui.widgets`, which is why that package shows as reached only from here. |
| `balance_validate.py` | 222 | `tests/test_scoring_retarget_20261229.py` imports it; NUMBERS_LEDGER | Medium | B | Keep. |
| `analyze_telemetry.py` | 138 | `telemetry/README.md` | Low | Unowned | Keep as a tool, or move to `tools/`. |
| `bench_load_times.py` | 124 | Archived BLOAT_AUDIT only | Low | C (save size) | Keep or move to `tools/`. It is the only save round-trip timer. |
| `validate_season.py` | 217 | `balance_validate.py`, MULTIPLAYER_MERGE_GUIDE | Low | B | Keep or move. |
| `validate_sim.py` | 161 | Archived BLOAT_AUDIT only | Low | B | Check it still runs, then move or delete. |
| `verify_scarcity_live.py` | 258 | Archived BLOAT_AUDIT only (Chris's scarcity check) | Low | Unowned | Move to `tools/`, or delete once Chris confirms the check is settled. |
| `verify_roster_limits_live.py` | 150 | Archived BLOAT_AUDIT only | Low | Unowned | Same. |

A move to `tools/` still needs care:
- Any test that imports the module by its root name has to change in the same PR.
- `check_push_base.py` and `check_legacy_root.py` have to be checked, because both scan the root.

### 2b. Kept only so tests can read them

| Module | Lines | Why it stays | Risk | Owner | Suggested action |
|---|---|---|---|---|---|
| `stats_standings_window.py` | 4,834 | Legacy Tk view. `tests/test_live_work_guard.py:46` reads `_analytics_tab` from it as text, and `check_legacy_root` KEPT lists it. | Medium | Unowned (UI) | Retarget that one live-work check at the native analytics screen, then archive the file. It is the largest dead file in the root. |
| `validate_scoring_season.py` | 140 | `tests/test_promptpack_conformance.py:320` lists it; KEPT. It runs `quick_sim.AdvancedGameSim`, which is dead (see 4a). | Medium | B | Goes with AdvancedGameSim. |
| `playtest_driver.py` | 171 | `tests/test_promptpack_conformance.py:320` lists it. It imports `AdvancedGameSim`. | Medium | B | Goes with AdvancedGameSim. |

### 2c. Prototypes and one-off probes

| Module | Lines | Who uses it | Risk | Owner | Suggested action |
|---|---|---|---|---|---|
| `coach_pd26.py` | 871 | "PD-26 coach mode PREP prototype, NOT wired into the game". Used by `tests/test_pd26_coach_prep.py`, `tests/test_laneD_v97_verb_farm.py` and PD26_COACH_PREP.md. | High (a planned feature) | Unowned (coach mode) | **Keep** until someone decides on PD-26 coach mode. It is design work, not dead code. |
| `r10_acceptance_probe.py` | 471 | NATIVE_MERGE_PLAN.md only | Low | Unowned | Delete. It is a one-off probe for three R10 review findings that are already closed. |

### 2d. True dead code

| Module | Lines | Evidence | Risk | Owner | Suggested action |
|---|---|---|---|---|---|
| `visual_identity_system.py` | 479 | No importer anywhere. The struct5/6 test docstrings note that it "left the closure" in PD-46. Its only importer, `atmospheric_dashboard.py`, is in the archive. | Low | Unowned | Delete, or archive into `legacy_tk_2026-12-29/` so `check_legacy_root` keeps it out. Check that no struct test asserts its presence. |

The 16th unreached entry is `native_ui/widgets/__init__.py`, a 1-line package file. It is not a candidate.

## 3. Tk-era modules still bundled (dead in the native game)

The bundle hard-excludes `tkinter` and `customtkinter`, which `tests/test_r18_bundle_hygiene.py` gates. These modules import with stub bases, so the build passes, but their views can never open in the shipped game. DELETE_DEBT.md already counts "14 Tk-importing modules remain in the native closure". This table says what reaches each one.

| Module | Lines | In spec | What still reaches it | Risk | Owner | Suggested action |
|---|---|---|---|---|---|---|
| `fantasy_draft_view.py` | 5,079 | yes | A lazy re-export in `fantasy_draft.py:2087-2104`; `save_load_view.py` header | Medium | A (draft) | Drop the re-export, remove the module from the spec and archive it. The native draft uses `native_ui/screens/draft*.py`. |
| `pbp_visual_sim.py` | 6,057 | yes | One importer. Its Tk visualizer path never runs in native. | High (shared sim helpers may live in it) | B | Split out any helper that is still live, then archive the Tk part. |
| `coach_meeting_window.py` | 1,609 | yes | `coach_season_meeting.py:1049` `open_season_meeting_window` through `importlib`. The native screen (`native_ui/screens/season_meeting.py:9`) says never to import it. | Medium | Unowned | Remove the `_open` action in `season_meeting_blocker` (review finding: dead in native), then archive. The helpers already live in `native_ui/screens/season_meeting_helpers.py`. |
| `manager_hub_window.py` | 967 | yes | `game_manager.py:14674` `_present_team_talk_screen`, reached only from the Tk branch at `game_manager.py:7968-7990`, which runs only when `tkinter` imports. | Medium | Unowned (shared `game_manager.py`) | Delete the Tk branch and `_present_team_talk_screen` in one claimed `game_manager.py` PR, then drop the module from the spec. Its `_set_captaincy` also skips the cooldown (review finding). |
| `enhanced_practice_system.py` | 2,556 | yes | 9 importers. The engine side is live; the Tk view and `process_scheduled_practices` (`:669`, no callers) are not. | High | Unowned | **Decide first.** The native "Start schedule" button depends on scheduled practices that never run (review finding, High). Wire it or remove the button, then cut the Tk view. |
| `draft_day_trades.py` | 1,453 | yes | 3 importers. `_incoming_call_dialog` (153 lines) and `_user_counter_flow` (107 lines) have no callers. | Medium | A | Remove the two Tk dialogs. |
| `draft_lottery.py` | 728 | yes | The live lottery maths plus `LotteryRevealView` (`:447-728`), which is dead Tk. Native uses `native_ui/screens/lottery.py`. | Low | A | Remove the view. |
| `dressing_room.py` | 4,921 | yes | The live morale system plus `DressingRoomView` (`:2006`), the only caller of `captaincy_change.clear_the_air` (`:2232`). | High | Unowned | **Decide first.** Either wire `clear_the_air` into the native dressing-room screen or drop it, then cut the Tk view. |
| `player_context_menu.py`, `player_browser.py`, `scouting_window_helpers.py` | 588 and up | yes | Tk menus and views. Dead defs include `_create_comparison_window_legacy` and `show_prospect_report`. | Medium | E (B) and G (B) own the related screens | Check each native screen has the feature, then remove. |
| `ui_theme_system.py`, `branding.py`, `modern_ui.py`, `modern_widgets.py`, `ctk_theme.py`, `day_sim_loading.py`, `progress_window.py`, `sim_progress.py` | 238–702 each, about 3,400 in all | yes | One importer each (`ctk_theme` has 7). Pure Tk themes and widgets. | Medium | Unowned (UI) | Remove in one UI PR once no closure importer remains. `ModernUITheme.apply_to_style` alone is 242 dead lines. |

## 4. Dead code inside live files

Every item here is in a file the game loads. Line numbers are on v0.26.107.

### 4a. Dead engines and whole dead subsystems

| Item | Where | Evidence | Risk | Owner | Suggested action |
|---|---|---|---|---|---|
| `AdvancedGameSim` | `quick_sim.py:1042-5834` (4,793 of the file's 5,834 lines) | `definitions_ledger.py:85` lists it as "dead". The live game imports only helpers from `quick_sim` (`best_lines`, `flatten_lineup`, `resolve_game_lineup`, `roll_game_injury`). Its only users are the tools `qa_balance_proof.py`, `qa_sim_truth.py`, `playtest_driver.py`, `validate_scoring_season.py` and 3 tests. | High (balance docs and mesh comments still describe it as the Quick engine) | B | The biggest single cut. Move the four live helpers to their own module first, and keep `quick_sim` as a re-export. Then archive `AdvancedGameSim` with its tools, tests and `coordinate_simulation.py`. Update `scoring_balance.py`, `parity_engine.py` and `mesh_system.py`, whose docstrings still call it live. |
| `coordinate_simulation.py` | whole file, 516 lines | Reached only from `quick_sim.py:1150`, inside `AdvancedGameSim`. Listed dead in `definitions_ledger.py:85`. | Low once AdvGS goes | B | Archive with AdvancedGameSim. |
| `performance_optimizations.FastGameSimulation` | `performance_optimizations.py` (304 lines) | Listed dead in `definitions_ledger.py:85`. | Low | B | Check what else in the file is live, then remove. |
| Physicality engine layer | `physicality.py`, 17 never-called functions, 622 lines: `apply_fight_consequences` (148), `check_statement_goal` (77), `maybe_open_receipt`, `store_fight`, `tick_receipts`, `choose_hit_type` and more | No engine imports it. Only `rivalry_heat_between` is used (`attribute_composites.py:487`, `native_ui/screens/systems_circumstance.py:81`). | **High: do not delete** | B | Lane B's next item is PD-62, fights and payback, which is likely to wire this layer up. Listed so nobody removes it by mistake. |
| `cap_ecosystem.py` rulebook | whole file, 946 lines | Only the era field is read (`gm_options.py:539`, `revolutionary_systems.py:216`). Its buyout, retention, LTIR, offer-sheet and arbitration maths is a second copy nobody calls (review #75). | Medium | Unowned | Keep the era data; delete the rest, or make it call `salary_cap_system` and `rfa_system`. |
| `trade_brain.py` valuation | whole file, 1,461 lines | Only `classify_asset` and the GrudgeLedger writes are live (review #76). | Medium | Unowned (trades) | Cut the parallel valuation once `trade_engine` is confirmed as the only one. |
| `position_specific_attributes.py` | whole file, 332 lines | `game_manager.py:1451-1457` imports `Player` from it, but it defines only `PlayerV2`. The ImportError fires on every GameManager init, so the flag is always False. It also has duplicate fields at 49-52 and 71-75. | Low | Unowned (shared `game_manager.py` for the import) | Delete the module and the import together. |
| GameManager weekly development | `game_manager.py:6375` call, `:8737` `_process_player_development` | `development_engine` is never assigned anywhere, so the method returns at its first line. The monthly engine does the real work. | Low | Unowned (shared `game_manager.py`) | Delete the method and the Sunday call, or point the call at the monthly engine on purpose. |
| GameManager generators and staff | `game_manager.py:1492-2068` (`_generate_players`, `_generate_staff`, `_distribute_staff` (94), `_get_staff_breakdown` and more), about 580 lines | No callers; uses undefined names (review #95). | Low | Unowned (shared `game_manager.py`) | Delete. This also buys room under the 18,500 ratchet. |
| GameManager fantasy-draft and Tk leftovers | `game_manager.py:725-1113`, `14274-14405`, `14506-14524`, `16367`, `17636-17904`; `automated_season_flow.py:508-543`; Tk probes at `5835`, `7257`, `7979`, `11967`, `12388` | Only tests call the fantasy draft. The deprecated lightweight stats use an undefined `result`, `qol_confirm` uses undefined names, the RUSH K=0 block never runs, and `_automation_loop` and the `winfo_exists` probes are Tk-only (review #96). | Medium (tests call the fantasy draft) | A (draft) plus the shared-file claim | Confirm whether the fantasy draft is still a planned mode. If it is not, remove it and its tests in one PR. |
| `checkpoint_manager` probes | `game_manager.py:5229`, `game_manager_mp.py:186`, `fantasy_draft_view.py:406`, `:901` | The module is archived and nothing sets the attribute, so each `getattr(..., 'checkpoint_manager', None)` branch is dead. | Low | D (me) for `game_manager_mp.py`; shared for `game_manager.py` | Remove the branches. |
| `DayAdvanceController` | `automated_season_flow.py:74`, 121 lines | No references. | Low | Unowned | Delete. |

### 4b. Dead helpers and methods (the biggest groups)

| File | Never-called defs | Lines | Notable items | Risk | Owner |
|---|---|---|---|---|---|
| `game_classes.py` | 39 | 1,150 | An old schedule generator inside `League`: `_simple_schedule_nhl_games` (168), `_verify_schedule_integrity` (147), `_distribute_nhl_games_realistically` (119), `_find_optimal_game_date` (80), `_verify_nhl_schedule_integrity` (73), `_report_nhl_schedule_compliance`, `_create_authentic_nhl_matchup_pattern`, `_find_best_game_date`, `_update_team_tracking_after_game`. Also `Team.validate_staff_structure`, `Staff.get_role_department` and `PlayerPosition.attribute_weights`. | Medium (shared file; check the live scheduler does not reach them by string) | Unowned (shared) |
| `simulation.py` | 27 | 1,054 | The Stage 6-10 "ML" and chemistry scaffolding at `13200-14650` (review #61): `_update_win_probability`, `_update_chemistry_through_play`, `_apply_chemistry_bonus`, `_analyze_clutch_performance`, `_calculate_expected_goals`, `_calculate_player_war`, `_update_momentum` and more. `_apply_coaching_adjustments` (`:13260`) would raise TypeError if anything ever called it. Also `get_advanced_player_stats` (102) and `get_advanced_team_stats` (88). | High (RNG order; B is editing `simulation.py` for PD-61) | B |
| `reputation_system.py` | 17 | 449 | `player_news_reaction`, `coach_news_reaction`, `apply_international_tournament`, `rectify_coach_player_beef`, `apply_mistreat_player`, `evolve_relationships`, `trade_value_modifier`, `relationship_chemistry` | Medium (some may be intended hooks for lane H) | E and H (B) |
| `trade_deadline_manager.py` | 3 | 198 | `get_breaking_news` (97), `generate_trade_activity` (68), `process_deadline_trade` | Low | Unowned |
| `roster_limits.py` | 2 | 112 | `ai_crease_maintenance` (`:3136`, 106 lines). No callers, and it lacks the human-club guard (review #49). | Low | Unowned |
| `fan_sentiment.py` | 3 | 81 | `expectation_adjusted_baseline`, `signing_tier_for`, `nudge_for_signing`, `nudge_for_coaching_change`. No callers, and their keys do not match the board's. | Medium (**decide first**: they look like an unwired feature) | Unowned |
| `trade_market.py` | 7 | 84 | Small helpers | Low | Unowned |
| `ot_drama.py` | | | `late_six_on_five` and `GameManager._late_six_on_five_news` (`game_manager.py:15767`) have no callers, and `ot_mult` is computed but never used (review #47). | Low | B |
| `deployment_policy.py` | | | `_pd_policy_guard`, `_PP_EXPONENT`, `_power_shares` (review #39) | Low | B |
| `scenario_composites.py` | | | `LiveHeat`, `add_live_heat`, `live_heat_value` are exported but never called (`:885-934`). | **High: B's PD-61 work is live in this file** | B |
| `media_system.py` | | | `_generate_trade_media_event` and `generate_daily_storylines` have no callers. `_generate_signing_media_event` calls `_generate_signing_questions` with 3 arguments where it takes 2 (review #65). | Medium | Unowned |
| `multiplayer/async_bridge.py` | | | `note_disconnect` (`:254-259`) has no production caller (review #44). | **Decide first: wire it from `manager_left`** | D (me) |
| `league_digest.py`, `media_rumors.py` | | | `clear_digest` and `invalidate_cache` have no callers. The rumor cache survives a load of another save (review #42). | Medium (**wire, don't delete**) | Unowned |
| `manager_career.py` | | | `record_title` has no callers, so the ManagerProfile counters never move (review #16). | **Decide first: this is a bug, not dead code** | Unowned |

The rest of the 513 rows are in `reviews/cleanup-list-unreferenced.tsv`, with these columns:
- lines
- file
- line
- name
- kind
- group

The `group` column is one of:
- `live-module`: 370 rows, 6,833 lines.
- `tk-era-module`: 53 rows, 2,347 lines.
- `in-unreached-module`: 23 rows, 847 lines.
- `check-dynamic-dispatch`: 57 rows, 848 lines. These may be false positives.
- `tooling`: 10 rows, 21 lines.

### 4c. Unreachable code and duplicate definitions

| Item | Where | Evidence | Risk | Owner | Suggested action |
|---|---|---|---|---|---|
| Duplicate `PerformanceMetric` enum | `simulation.py:341` and `:14629` | The second class replaces the first when the module loads. The only use (`:2432`) names members of the second one, so the first enum, with `GOALS_ABOVE_EXPECTED`, `WAR` and the rest, is unreachable. | Low | B | Delete the first definition. This is the only shadowed duplicate left in live code. The other two matches are the aliased `reputation_system.contract_loyalty` (kept on purpose, DELETE_DEBT.md) and a test stub in `qtstub/`. |
| Orphaned code after `return` | `simulation.py:6285-6321` in `_is_on_power_play` | A "next event" body with no header (review #28; DELETE_DEBT.md lists it as left alone on purpose). | Medium (B's file, RNG) | B | Delete, after the determinism tests pass. |
| Defensive-system switch that never changes | `simulation.py:3700`, `:6603` | `_apply_defensive_system` has no callers, so the trap and shell branches never run (review #29). | **Decide first: an unwired tactic** | B | Wire it to tactics, or remove it. |
| Leftover `return False` | `playoff_system.py:1314-1322` | Unreachable after a return, plus a half-deleted comment (review #35). | Low | Unowned | Delete. |
| Unreachable branch | `coach_practice.py` `system_practice_fit` | Balanced-and-not-drills inside a `ptype in drills` check (review #65). | Low | Unowned | Delete or fix. |
| Dead second loop | `training_camp.py:80-105` | The first loop already adds every prospect, so the second never adds one. The real bug is that unsigned juniors of any age attend camp (review #27). | Medium (**fix, don't just delete**) | A | Fix the invitee rule, and the dead loop goes with it. |
| `staff_retirement_news` written, never read | `game_classes.py:8993-8996` | The box is filled and nothing reads it. | Low | Unowned (shared) | Show it in the news, or stop writing it. |
| `nhl_records.reset_season_stats` | `nhl_records.py:392` | No caller. `daily_news.py:4685` and `:4794` comments rely on its absence. | Medium (wiring it changes season stats) | Unowned | Leave it until someone decides; listed so nobody wires it by accident. |
| `game_day` inbox action | `workflow_inbox.py:58`, `:64`; `native_ui/screens/inbox.py:2394`; `game_classes.py:4278` | Handled in three places, but only tests create a message with `action_type="game_day"`. | Low | G (B) owns `screens/inbox.py` | Remove the handlers, or add the producer it was meant to have. |

## 5. Root documents

The repo root has 76 `.md` files. Code, tests or CI read 19 of them: CHANGELOG, README, QUICKSTART, KNOWN_ISSUES, TESTER_PACKET, REGRESSION_GUARDS, REGRESSION_QUARANTINE, SAVE_COMPATIBILITY, BETA_CHECKLIST, CRASH_REPORTING, ROSTER_SOURCE_OPTIONS, GOD_MODULE_EXTRACTION_PLAN, DELETE_DEBT, NUMBERS_LEDGER, CLUB_FINANCES, COMMENTARY, FRESH_AUDIT_20261227, UNIVERSE_PACKS and deadcap_2026_27_reference.

**Keep those 19 where they are.** The other 57 are not read by anything. Most are dated closure and audit notes:
- `BETA7`–`BETA30_*` and the other `BETA_*` notes
- `*_AUDIT_*`, `SOAK_*` and `PERF_*`
- the `LANE_*_20261224` files
- `D41_*` and `PD26_COACH_PREP`
- NATIVE_MERGE_PLAN, STATE_OF_THE_GAME and RELEASE_CHECKLIST

| Item | Risk | Owner | Suggested action |
|---|---|---|---|
| 57 unread root docs | Low for the build. Some are evidence Caleb or Chris may want; RELEASE_CHECKLIST and BETA_RELEASE_GATE are process docs. | Needs a call from Caleb or Chris | Move the dated ones (name ends in a date) to `docs/history/` and keep the process docs. Do not delete. |
| `.github/copilot-instructions.md` | Medium: it sends any AI helper the wrong way | Release owner (A) | All 406 lines describe the retired Tk app (`main.py`, `HockeyManagerGUI`, `windows.py`; review #17). Rewrite it from `CLAUDE.md` and the codebase guide, or delete it. |

## 6. Stale tests

| Item | Evidence | Risk | Owner | Suggested action |
|---|---|---|---|---|
| struct3–struct11 lane D structure tests (10 files) | DELETE_DEBT.md: they assert pass-era closure sizes and quarantine lists and are stale. Some load archive modules. | Medium | Release owner (A) | Keep the checks that still guard something (bundle hygiene, the Tk guard). Fold or retire the pass-era snapshots. |
| `mp_adversarial/test_transport_chaos.py` | Fails at import because a pairing code is now required. Known, untouched. | Low | D (me) | Update it to pair first, or retire it. I can take this as lane D work once Caleb or Chris says yes. |
| `test_item10_delete_debt.py` weak asserts | `x in (True, False)` is true for any bool. `_except_pass_count` counts only bare-pass bodies. The duplicate-function test is a subset of the shadowed-defs test (review #55). | Low | Release owner (A) | Tighten. |

## 7. Split candidates (the biggest files)

Follow `GOD_MODULE_EXTRACTION_PLAN.md`: a verbatim move plus a re-export, one extraction per push, a differential test, and a spec allowlist update. Items 1 and 2 of its order are done: `fantasy_draft_view.py` and `save_load_view.py`.

| File | Lines | Ratchet | Plan item | Natural seams | Dead code to remove first (above) | Owner | Risk |
|---|---|---|---|---|---|---|---|
| `game_manager.py` | 18,014 | 18,500 | 6 (mixin carve-outs) | The offseason and calendar cluster; trade and contract application; result application; media and news hooks. The `_mp_*`, captaincy and inbox mixins show the pattern. | About 580 generator lines, about 800 fantasy-draft and Tk lines, `_process_player_development`, the team-talk Tk branch | Shared, one PR at a time | Medium |
| `simulation.py` | 14,652 | none | 7 (engines last) | The Stage 6-10 scaffolding (`13200-14650`) and the `1869-2792` ML block are mostly dead, so remove them rather than move them. Then split into penalties, special teams, events and stats. | About 2,500 inert lines (review #61) | B | High (RNG order is balance) |
| `game_classes.py` | 10,566 | none | 5 (Player and Team out, League stays) | `Player`, `Team`, `Staff` and `League` classes. The old schedule generator (about 850 lines) goes first. | 39 dead defs, 1,150 lines | Shared | High (save format: player and staff save their whole `__dict__`, so a moved class changes pickled paths) |
| `native_ui/main_window.py` | 8,651 | none | 3 (HubPage split) | `HubPage` (about 5,000 lines) into `native_ui/screens/hub.py` | — | E (B) | Medium |
| `reputation_system.py` | 7,812 | none | 4 | Stature, feuds, press and news reactions. It has 58 importers, so keep a re-export. | 17 dead defs | E and H (B) | Medium |
| `save_load_system.py` | 6,175 | 6,200 | done (view out) | The whitelist serializers versus the envelope and migration code. The 78 core `except: pass` sites need triage first (DELETE_DEBT.md). | — | C (A) | High (save compatibility) |
| `quick_sim.py` | 5,834 | none | 7 | Not a split: keep the four helpers, archive `AdvancedGameSim` (4a). | 4,793 lines | B | High |
| `pbp_visual_sim.py` | 6,057 | none | — | The Tk visualizer path versus the shared helpers | Tk path | B | Medium |
| `daily_news.py`, `trade_engine.py` | 5,527 and 5,006 | none | 4 | News generators by topic; valuation versus negotiation versus execution | — | Unowned | Medium |

## 8. Suggested order, once Caleb or Chris says go

1. **Free and safe:**
   - the six archive folders other than `legacy_tk_2026-12-29/`;
   - `r10_acceptance_probe.py` and `visual_identity_system.py`;
   - the duplicate `PerformanceMetric`;
   - the `checkpoint_manager` and `position_specific_attributes` dead imports;
   - `DayAdvanceController`, `ai_crease_maintenance` and the `playoff_system` leftover.

   These are Low risk and touch no guard.
2. **Tk views in the bundle:** the draft views (A), then the `game_manager.py` Tk branches and `manager_hub_window.py` (shared claim), then the theme and widget modules. Each removal updates the spec and the r18 allowlist.
3. **Lane B's engine work:** `AdvancedGameSim`, `coordinate_simulation.py` and the `simulation.py` scaffolding, after PD-61 merges, with the determinism and differential tests on both sides.
4. **Decisions for Caleb or Chris before any code goes.** These are features that look unwired rather than dead:
   - the physicality layer (PD-62);
   - scheduled practices and the "Start schedule" button;
   - `clear_the_air`;
   - the fan-sentiment nudges;
   - `note_disconnect`;
   - the `record_title` counters;
   - the defensive-system switch;
   - coach mode PD-26 (`coach_pd26.py`);
   - whether the fantasy draft stays.
5. **Splits,** in the plan's order, once the dead code inside each file is gone.

