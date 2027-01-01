# 01 Architecture, module map and startup

Puck Dynasty is one Python 3.11 process: a PySide6 window (`native_ui/`) calling a UI-agnostic engine (`GameManager` in `game_manager.py` plus ~250 root modules) directly, no HTTP, no Tk. One entry script (`puck_dynasty_native.py`) serves five roles by argv/exe name: update helper, selftest, launcher/installer, game. This chapter covers the repo layout, the boot sequence from the PyInstaller entry to the first screen, `GameManager`'s shape and attributes, the import graph, user data paths and settings, logging and crash handling, and a map of every live module. Worktree: `/home/claude/review`, branch native-ui, commit df58b438, v0.26.107. Graph numbers below come from an AST scan of the tree (static imports + literal `importlib.import_module`/`__import__`), run for this chapter.

## Map

### Repo layout
| Path | Size | What it is | Live? |
|---|---|---|---|
| `*.py` (root) | ~287k lines, 256 modules | Engine, data model, sims, saves, plus QA/validate tools | 230 reachable from the entry (incl. itself); 26 tools/dead (list at end) |
| `native_ui/` | ~119k lines | PySide6 UI: `main_window.py` (8,651), `screens/` (89 files), `dialogs/` (6), `widgets/` (6), launcher/updater | Live |
| `multiplayer/` | ~7k lines | Host/client transport, protocol, snapshots, fog, spectator | Live (via `native_ui/screens/multiplayer.py`, `setup.py`) |
| `tests/` | 276 .py | pytest suite; `run_all.py`, `known_failures.txt` (5 lines), `quarantine.py`, `conftest.py` | CI only |
| `mp_adversarial/` | 6 files | MP chaos tests + fake app fixtures | Tests |
| `qtstub/PySide6/` | 4 files | Minimal fake PySide6 for headless widget-tree tests | Tests (tests check `"qtstub" in PySide6.__file__`) |
| `packaging/` | 5 .py + `installer.iss`, `version_info.txt`, `whats_new.txt` | CI helpers (update manifest, push-base guard, legacy-root guard) | CI |
| `archive/` | 633 files, ~214k py lines | `legacy_tk_2026-12-29/` (Tk `main.py`, GAME_VIEWER, settings_window, windows...), `dead_2026-10-08/`, `dead_2026-10-16/` (web_ui, native_ui_v2), `qa_*`, `docs_*` | DEAD. Never imported; spec excludes the Tk names. Useful as history of how features were wired |
| `qa_*/`, `playthrough_harness_A/B/`, `ux_mockups/`, `universe_pack_samples/`, `docs/`, `telemetry/` | | Footage drivers, harnesses, mockups, shipped fictional pack (bundled), guides | Only `universe_pack_samples` ships |
| `*.md` at root (~60) | | Audit/closure notes, CHANGELOG, KNOWN_ISSUES, BETA_RELEASE_GATE, TESTER_PACKET | Some bundled as datas |
| `VERSION`, `native_ui/VERSION` | `0.26.107` | Version (read by crash_report, updater, launcher) | |
| `BUILD` | `dev` | Commit stamp; the spec overwrites it from `$PD_BUILD_COMMIT`/`$GITHUB_SHA` at build time | |
| `settings.json`, `launcher_settings.json` | tracked | Dev-tree settings file (see Settings); launcher_settings.json has no reader | |
| `puck_dynasty_native.spec` / `puck_dynasty_setup.spec` | 629 / ~210 lines | Game bundle (`PuckDynasty`, one-folder, console=False) / bootstrap `PuckDynastySetup.exe` (launcher-only, engine excluded) | Build |
| `.github/workflows/tests.yml`, `build-native.yml` | | Full suite on `claude/**` push + PRs to native-ui (ubuntu, offscreen Qt); build+release on native-ui push | CI |
| `Launch_Puck_Dynasty.bat`, `Puck Dynasty.bat`, `build_windows.bat` | | Dev launchers (pip install then `python puck_dynasty_native.py`), local build | Dev |

### Files in scope
| Path | Lines | Role | Key names |
|---|---|---|---|
| `puck_dynasty_native.py` | 329 | Entry; everything above `main()` runs at import time | `_configure_logging` :87, `_make_splash` :175, `main` :262 |
| `native_ui/launcher_app.py` | 857 | Battle.net-style launcher window | `LauncherWindow` :158, `run_launcher` :845 |
| `native_ui/launcher_core.py` | 418 | Install state machine + install engine (no Qt) | `LauncherState` :51, `detect_install` :125, `install_payload` :332 |
| `native_ui/launcher_content.py` | 249 | Patch notes/community cards/update-state text | `parse_changelog` :95, `classify_update_state` :201 |
| `native_ui/updater.py` | 559 | Self-update: check, download, stage, helper swap, rollback (no Qt) | `cli` :537, `launch_helper` :503, `_swap` :263 |
| `native_ui/update_dialog.py` | 397 | In-game update prompt | `schedule_update_check` :347 |
| `native_ui/main_window.py` | 8651 | `MainWindow`, `TopBar`, `HubPage`, nav, Continue, ui-notify marshal | `MainWindow` :5996, `show_screen` :6552, `on_continue` :7035, `run` :8602 |
| `native_ui/depth_registration.py` | 46 | Registers almanac/onboarding/player_editor/async_mp screens | `register_depth_screens` :23 |
| `native_ui/screens/main_menu.py` | 458 | Boot landing: Continue/New/Load/Settings/Multiplayer | `_menu_column` :265, `refresh` :368 |
| `native_ui/screens/base.py` | 2257 | `BaseScreen(game, main_window)` contract | `__init__` :1987 |
| `game_manager.py` | 18014 | `GameManager` | class :142, `__init__` :167 |
| `game_manager_mp.py` / `_captaincy.py` / `_inbox.py` | 3926 / 449 / 466 | Mixins | `MultiplayerMixin` :41, `CaptaincyMixin` :20, `InboxMixin` :25 |
| `user_paths.py` | 145 | Data dirs + legacy rescue | `user_data_dir` :40, `migrate_legacy_user_data` :115 |
| `settings_store.py` | 102 | settings.json defaults/merge | `default_settings` :18, `load_settings` :84 |
| `native_ui/screens/settings.py` | 1041 | Settings screen + the only settings writer | `_read_settings` :228, `set_setting` :426, `reset_to_defaults` :285 |
| `crash_report.py` | 365 | Crash capture | `install_crash_hooks` :311, `write_crash_report` :209, `log_dir` :143 |
| `native_ui/crash_dialog.py` | 156 | Crash modal | `build_crash_dialog` :21, `show_crash_dialog` :144 |
| `native_ui/degraded.py` / `native_ui/safe.py` | 99 / 102 | DATA INCOMPLETE counter / `safe_call` | `DegradedLogHandler` :66, `safe_call` :66 |
| `selftest.py` | 176 | `--selftest` | `run_selftest` :38 |

## How it works

### 1. Entry routing (`puck_dynasty_native.py`, all at import time)
Order matters; each branch `sys.exit`s:
1. :19-20 `_APP_DIR = dirname(__file__)` put on `sys.path[0]` (frozen: `<install>\_internal`).
2. :23-25 `--apply-update` / `--rollback` -> `native_ui.updater.cli(argv)` :537. Runs from a temp copy of the install (`launch_helper` :503). No UI, no logging config, no crash hooks.
3. :29-31 `--selftest` -> `selftest.run_selftest()` :38 (sets `PD_USER_DATA` to a temp dir :56-57, writes `<real logs>/selftest.log`).
4. :39-43 `crash_report.install_crash_hooks()` (no dialog yet).
5. :44-50 Launcher: `--launcher`, `--setup`, `--uninstall`, or a frozen exe whose basename contains "setup" (and argv1 != `--game`) -> `native_ui.launcher_app.run_launcher(argv)` :845. Runs BEFORE logging config and BEFORE the data-dir migration/chdir, so launcher runs have no log file.
6. :51-79 Frozen only: `user_data_dir()` -> `makedirs`; `user_paths.migrate_legacy_user_data(install=dirname(sys.executable), dest=data)` (copy-only rescue from `_internal`, install top, `.rollback/_internal`, `.rollback`); `os.chdir(data)`. Dev: `os.chdir(_APP_DIR)`. Whole block in a bare `except: pass`.
7. :147 `_configure_logging()` :87 (see Logging).
8. :161-165 `install_crash_hooks(on_crash=_show_crash_dialog)` (idempotent: second call only sets `_on_crash`).
9. `main()` :262 (only under `__main__`):
   - `QApplication` + `apply_app_identity` (`native_ui/app_icon.py:64`) + `_make_splash` :175 (frameless 560x320, indeterminate bar, stage label).
   - :275-276 `from game_manager import GameManager; game = GameManager()`. On exception: traceback, `write_crash_report(e, context="game init")`, `QMessageBox.critical`, `sys.exit(1)` (:279-307).
   - :311 `_import_run()` -> `native_ui.main_window.run`; ImportError -> "PySide6 is required" on stdout, exit 1.
   - :320-323 `native_ui.update_dialog.schedule_update_check(app)` (4 s later; skipped if `PD_NO_UPDATE_CHECK`; cleans temp, reads `.update-result.json` marker, else background check).
   - :325 `sys.exit(run(game=game, app=app, splash=splash))`.

`--game` has no branch of its own: it just avoids the launcher branch (launcher's Play runs `PuckDynasty.exe --game`, `launcher_app.py:605-619`).

### 2. Launcher (`launcher_app.LauncherWindow`)
- `__init__` :159: `target = launcher_core.default_install_dir()` (`%LOCALAPPDATA%\Programs\PuckDynasty`, :117); `detect_install(target)` :125 needs `PuckDynasty.exe` + a parseable `target/VERSION`; state `installed` or `not_installed` (`LauncherState`, transitions `_TRANSITIONS` :39); loads patch notes; `QTimer.singleShot(400, _check_updates)`.
- `_check_updates` :621 thread: installed -> `updater.check_for_update(version)`; else `launcher_core.fetch_latest_manifest()` :143. Signals back via `_Signals` :86.
- Primary button `_primary_clicked` :594: installed -> `_play` :605 (`subprocess.Popen([exe, "--game"], cwd=target)` then close); not_installed/update_ready -> `_start_install` :664 -> `_install_worker` :675: download to new tempdir, `install_payload` :332 (`updater.stage_payload` SHA check, `updater.rescue_user_data`, `_swap` for existing install or `_copy_tree_progress` fresh, write `.puck-dynasty-install.json`), shortcuts via PowerShell (`apply_shortcuts_windows` :382), HKCU uninstall key (`apply_uninstall_entry_windows` :406).
- Settings menu :783: check updates, patch notes, open folder, Repair (`_repair` :804 = reinstall), Uninstall (`_uninstall` :813 = status text only).

### 3. Window construction (`native_ui/main_window.py`)
`run(game, app, splash)` :8602 -> `MainWindow(game)` :6005:
1. :6013 `game._ui_notify = self._ui_notify` (instance attribute shadows `GameManager._ui_notify` :2962, which is `pass`).
2. :6020-6039 if `game` has no `show_screen`, installs `game.show_screen = _gm_show_screen` (engine code calls `self.show_screen(name)`).
3. :6046 `_ui_notify_signal.connect(_on_ui_notify_request, Qt.QueuedConnection)`; sets `_ui_notify_wired`.
4. :6059 `_nav_history = [("main_menu", None)]`; `_career_dirty = False` (set twice, :6068 and :6121; reset to False after a manual save at :7004).
5. :6073 `TopBar(self)` (starts 2 s `_degraded_timer`, :608-615, installs `DegradedLogHandler` idempotently); :6077 `_setup_menu_nav()` :8277; :6084 `HubPage(self)` in a `QScrollArea`, `_screens = {"hub": scroll}`.
6. :6094 `_register_all_screens()` :6319: name -> `(module, class)` tuples in 4 groups (club, transactions, league, systems), 73 names. Lazy: `_resolve_screen_class` :6429 imports on first navigation. `_pyinstaller_screen_imports` :6235 is never called; it only exists so PyInstaller's AST sees the imports (the spec also scans `native_ui/screens/*.py` and `widgets/*.py` into hiddenimports, spec :449-473).
7. :6100 `register_depth_screens(self)` adds `almanac`, `onboarding`, `player_editor`, `async_mp` (+ menu actions, mutates the class-level `_SCREEN_SECTION` dict).
8. :6125-6131 `get_ui_scale()` from settings -> `setStyleSheet(theme_qss(scale))`; :6134 shortcuts (Space continue, Ctrl+S, Esc, ?, 1-9, C/N/L/S/M on main menu); :6136-6141 app-wide `NameActionFilter` + `DialogClampFilter`; :6143-6154 restore geometry from `QSettings("PuckDynasty","PuckDynasty")` if `remember_window_positions`.
9. :6160-6162 `_refresh_menu_gating()`, `hub.refresh(game)`; :6171 `show_screen("main_menu")`.
Back in `run`: `showMaximized`, two `_enforce_maximised` timers (0 ms, 400 ms), `window.refresh()` :8167 (hub refresh again), close splash, `show_screen("main_menu")` again, verify main menu is current else `_nav_error` + critical dialog, `app.exec()`.

Boot state: `GameManager()` holds a `League("EHM Clone Hockey League")` with 32 empty template NHL teams (`League.__post_init__` -> `setup_nhl_teams`, `game_classes.py:5691`), `user_team = None`. Nothing auto-loads the last career: `main_menu.refresh` :368 hides Continue when there is no `user_team`. The player must pick New Game (`setup`) or Load Game (`save`).

### 4. Navigation and the screen contract
`MainWindow.show_screen(name, _context)` :6552:
1. `_resolve_screen_name` :6543 (section names `CLUB`/`FRONT OFFICE`/`LEAGUE`/`TRANSACTIONS`/`FINANCES`/`SYSTEMS` -> default screen via `_SECTION_MAP`; aliases).
2. Breadcrumb `crash_report.record_action("screen:<name>")` + `set_state_metadata(screen, career_date, user_team)` :6560-6571.
3. Redirects: `records` -> `stats` + records tab; `team_analytics` -> `analytics` tab.
4. Pre-career guard :6595-6612: `hub` with no team -> `main_menu`; anything not in `_PRE_CAREER_SCREENS` (:8241: hub, main_menu, setup, save, settings, multiplayer, onboarding) -> `setup` with status-bar message.
5. Unknown name -> status message, no history push.
6. History push (cap 100), topbar `set_active`/`set_breadcrumb`/`refresh_gating`.
7. Existing screen: `setCurrentWidget`, `inner.refresh()`, `_post_refresh` (`_fit_tables`, `_name_controls`). New: `cls(self.game, self)` wrapped in a `QScrollArea`, `refresh()`. Creation failure rolls back history.
Screens subclass `BaseScreen(game, main_window)` (`screens/base.py:1987`): `self.game` is the `GameManager`, `self.main_window` the window; `_build_body()` at construction, `refresh()` on every show. `MainWindow._user_team()` :6903 resolves `game.game_manager.user_team` first (GameManager sets `self.game_manager = self`, `game_manager.py:342`).

### 5. The main loop entry: Continue
`MainWindow.on_continue` :7035 (Space / hero button):
no team -> main menu; season-flow background sim running -> refuse; `_continue_worker_in_flight` latch -> refuse; `game.get_continue_state()` (`game_manager.py:3622`) -> `(label, blockers)`; blockers -> `show_blockers` :7745; else `create_fallback_save(game, "continue")` (`dialogs/sim_progress.py:305`) then `run_threaded(self, "Simulating day...", _do_sim, on_done)` (:223) whose worker calls `GameManager.simulate_day()` (`game_manager.py:4349` -> `_simulate_day_impl` :4513 -> day chapters). `_on_done` -> `_refresh_after_continue` :7187 (sets `_career_dirty = True` :7195). Abandon watchdog `_poll_continue_abandon` reclaims the latch if the dialog was X-closed.

Engine -> UI calls: engine code calls `self._ui_notify(kind, *args)`. `MainWindow._ui_notify` :7295 -> on UI thread `_ui_notify_on_ui_thread` :7361 dispatches to `self._notify_<kind>`; from a worker thread `_ui_notify_from_worker` :7309 emits `_ui_notify_signal` with a `_UiNotifyRequest` and blocks on `request.done` up to `_UI_NOTIFY_TIMEOUT_S = 300` s. All 30 literal kinds the engine emits have a `_notify_*` handler (checked: warning, error, info, contract_result, ask_game_mode, ask_playoffs_mode, blockers, post_advance, open_screen, update_views, mp_*, game_day_bundle, team_talk, continue_feedback, achievement, ...). Unknown kinds print and return None.

### 6. Close
`MainWindow.closeEvent` :6175: save geometry; if a user team exists, `Continue_<Team_Name>.hm` in `save_manager.save_directory`: skip if `not _career_dirty` and the file exists, else `sm.save_game(fname)`; on failure ask "Close anyway?" (skipped under `PUCK_DYNASTY_NO_MODAL=1`).

## GameManager

`class GameManager(MultiplayerMixin, CaptaincyMixin, InboxMixin)` (`game_manager.py:142`). MRO = GameManager, MultiplayerMixin, CaptaincyMixin, InboxMixin, object. Checked: no method name is defined in more than one of the four classes (no shadowing). GameManager has 236 `def`s in 18,014 lines; mixins 96 + 13 + 17. Class constants :149-163: `RESULTS_HISTORY_CAP=1600`, `RESULTS_DETAIL_KEEP=256`, `RESULTS_TRIM_BATCH=500`, `NEWS_HISTORY_CAP=1000`, `NEWS_TRIM_BATCH=200`, `PRACTICE_HISTORY_KEEP=60`, `CLOSED_LISTINGS_KEEP=200`. Module constants: `SALARY_CAP = 104_000_000` :55, `START_DATE = date(datetime.now().year, 9, 1)` :57.

Import-time dependencies (module top): `game_classes`, the three mixin modules, `player_development_system`, `quick_sim.roll_game_injury`, `database_manager.initialize_game_database`, `media_system.MediaSystem`, `manager_career` (last three guarded). Loading it pulls 21 first-party modules (measured). Everything else (137 static + 18 dynamic targets) is imported inside methods. `save_load_system` is loaded by `importlib` in `__init__` :346-351.

### `__init__` (:167-351) main attributes
| Attr (line) | Default | Meaning / who sets it later |
|---|---|---|
| `league` :168 | `League(name)`, 32 template teams | replaced in `apply_startup_settings` (:514 `generator.generate_comprehensive_database`; :598 falls back to a bare `League("NHL")` on generation failure), by MP snapshots (:12785) and on load |
| `scoring_rate` :170 | from raw settings.json via `scoring_balance.resolve_scoring_rate`, also `league.scoring_rate`, `set_active_scoring_rate` | |
| `user_team` :189 | None | `set_user_team` :2225, load |
| `startup_settings` :190 | None | wizard dict (`apply_startup_settings` :438) |
| `rng_seed` :194 | None | `rng_state.seed_global` in `apply_startup_settings` |
| `fog_of_war`, `sim_detail`, `user_league`, `gm_name` :201-204 | True, {}, 'NHL', 'General Manager' | wizard |
| `training_programs` :210 | {} | mirrored into `enhanced_practice_system.ACTIVE_TRAINING_PROGRAMS` |
| `current_date` :214 | `START_DATE` | `_set_current_date` :13443, day loop |
| `news_log` :216, `waiver_list` :219, `trade_block` :220, `game_results` :223 | lists | day loop; `_results_by_date`/`_results_by_matchup` indexes rebuilt by `_rebuild_result_index` :10091 |
| `_record_manager` :231 / `_ai_manager` :234 | None | lazy properties `record_manager` :431 (`nhl_records.RecordManager`), `ai_manager` :392 (`ai_team_management.AITeamManager`, gets cap system, `_ai_last_decision_date`, strategies) |
| `database_manager`, `db_manager` :242-243 | None | set only by `setup_new_game` :1341; None after a load |
| `mp_host`, `mp_client` :261-262 + `_mp_*` flags :264-275 | None/False | MP chapter |
| `pending_fantasy_draft` :277 | False | |
| `open_windows` :280, `dashboard` :340 | {}, None | Tk-era shims |
| `career` :293 | `SimpleNamespace` shim (board/profile/training with no-op methods, `prompts_enabled=False`) | replaced by `CareerState.from_dict` only on load (`save_load_system.py:3814`) |
| `game_manager` :342 | self | so `gm.game_manager.X` works on both wrapper and GM |
| `save_manager` :346 | `GameSaveManager(self)`, `save_directory = user_paths.saves_dir()` | |
Set later (not in `__init__`): `gm_difficulty` :632, `injury_frequency` :698, `games_per_season` :716, the `*_enabled` flags and `trade_difficulty_modifier` etc. in `apply_all_game_settings` :1127-1206, `media_system` :1360, `league_history` :4385 (ensured in `simulate_day`), `shot_chart_store` :10185, `user_settings` :13052 (cache of `get_settings`).

### Method map (line ranges, use `grep -n "    def " game_manager.py` for the rest)
| Area | Lines | Entry points |
|---|---|---|
| New career | 438-1500 | `apply_startup_settings` :438, `_apply_startup_wizard_options_and_seeding` :614, `apply_game_difficulty` :693, `configure_season_length` :712, `conduct_fantasy_draft` :725, `apply_all_game_settings` :1127, `setup_new_game` :1341, `_generate_players` :1492, `_distribute_staff` :1846 |
| Pools/staff | 1941-2270 | `free_agents` property :1942 (+setter :1966, canonical = `league.free_agents`), `sign_free_agent_staff` :2070, `set_user_team` :2225 |
| Daily helpers | 2268-2890 | injuries :2360, suspensions :2496, monthly development :2532, contract validation :2637 |
| UI shims | 2962-3060 | `_ui_notify` :2962, `update_all_views` :2980, `_show_continue_blockers` :2996, `_headless_auto_resolve_blockers` :3000 |
| Inbox decisions | 3237-3620 | `apply_*_decision` :3370-3562 |
| Continue gate | 3622 | `get_continue_state` |
| Mail | 4291, 4314 | `send_email_to_user` (host club only), `send_email_to_team(team, msg)` |
| Day loop | 4349-5250 | `simulate_day` :4349 (wrapper: thread stamp `_advance_thread_id`, draft class deal, `revolutionary_systems.pipeline_advance_day`, `invariant_checker.check_league`, autosave), `_simulate_day_impl` :4513 |
| Contracts | 5252-5730 | `handle_contract_offer` :5314, `_finalize_contract_signing` :5595 |
| Daily/games | 6059-7060 | `_process_daily_maintenance` :6059, `_process_todays_games` :6453, `_simulate_playoff_day` :6917 |
| Season end | 7175-7460, 10726 | `end_of_season` :7325, `_start_offseason` :10726 |
| Results | 8949-9999, 11213-11530 | `_process_single_game_result` :8949 (snapshot/apply/rollback :9034/:9220/:9405), `_record_game_result` :11213 |
| Batch sims | 10124-10730, 15024, 16427-16790 | `_simulate_games_batch` :10319, `_simulate_game_full_batch` :15024, `_apply_bulk_event_result` :16427, `_simulate_game_lightweight` :16622, `_league_sim_detail` :14526 |
| Waivers/scouting | 11526, 11971 | `process_waivers`, `process_scouting_assignments` |
| Playoffs | 12385-12560 | `_ensure_playoff_bracket` :12409, `_simulate_playoffs_headless` :12456 |
| MP/actions | 12562-13040 | `_apply_management_action` :12572, `_apply_multiplayer_action` :12692, `_apply_multiplayer_snapshot` :12758, `_handle_client_event` :12814, `_handle_host_event` :12865 |
| Settings | 13044 | `get_settings` (lazy `settings_store.load_settings`, cached in `user_settings`) |
| Draft | 13507-13760 | `_hold_draft_lottery`, `_deal_next_draft_class`, `_hold_entry_draft` :13612 |
| Dead at bottom | 17636, 17651 | `career()` method (shadowed by the instance attribute), `prompts_enabled()` shim |
Module-level after the class: `launch_game_viewer_with_sim` :17662, `qol_confirm` :17811, `_continue_blockers_answer` :17920, `_playoffs_mode_answer` :17975 (headless blocker/dialog answer API from the web era), `release_allocator_memory` :107, `SeasonIntegrityError` :134, `_human_game` :80, `REPORT_DETAIL_KEYS` :77.

Mixins: `MultiplayerMixin` (`game_manager_mp.py:41`): every `_mp_<action>` host handler, offer routing, waiver/consent flows, draft clocks, `_mp_swapped_user_team` :3906. `CaptaincyMixin` (`game_manager_captaincy.py:20`): `_assign_captaincy` :21, `_ensure_captaincy` :84, `_require_captaincy_choice` :339, `_opening_night_captaincy_check` :315. `InboxMixin` (`game_manager_inbox.py:25`): `_inbox_identity` :42, `_claim_inbox_card` :102, presser/team-talk/instruction answers :229-427. Both small mixins log on `"puck_dynasty.game_manager"`; MP logs on `"puck_dynasty.mp"`.

## Import graph (hubs)
395 first-party modules outside tests/archive/qa dirs. Closure of `puck_dynasty_native` = 357 modules (static + literal dynamic), 364 counting string-literal registry names.

Most-imported (in-degree): `game_classes` 107, `native_ui.theme` 94, `native_ui.screens.base` 88, `reputation_system` 58, `native_ui.dialogs.modal` 52, `native_ui.safe` 52, `position_utils` 46, `salary_cap_system` 45, `scouting_profiles` 40, `attribute_composites` 38, `native_ui.team_colors` 32, `trade_engine` 29, `roster_limits` 24, `popup_system` 23, `dressing_room` 21, `tactics` 20.
Biggest importers (out-degree): `game_manager` 137 (+18 dynamic), `native_ui.main_window` 96, `simulation` 35, `game_manager_mp` 35, `save_load_system` 34, `game_classes` 32, `quick_sim` 32, `ai_team_management` 31, `trade_engine` 28.
Who imports the hubs: `game_manager` <- only `puck_dynasty_native`, `save_load_system` (deferred: `REPORT_DETAIL_KEYS`, `_human_game`, `release_allocator_memory`), `selftest`, `universe_packs` (deferred), QA tools. `native_ui.main_window` <- entry, selftest, one QA tool. Screens import engine modules directly (e.g. `save_load_system` <- `screens/save.py`, `setup.py`, `staff.py`; `multiplayer.net_host` <- `screens/multiplayer.py`, `setup.py`; `spatial_hockey_engine` <- `screens/watch.py`). `game_classes` imports `salary_cap_system` at module top (line 13). Cycles exist (game_manager <-> save_load_system) but are all deferred imports.
Dynamic-only targets of `game_manager`: `awards_ceremony ctk_theme day_sim_loading draft_day_trades draft_lottery dressing_room enhanced_practice_system event_day_hubs fantasy_draft manager_hub_window modern_ui pbp_visual_sim player_context_menu playoff_system popup_system progress_window save_load_system settings_store`. R18 rule: Tk-ish targets must be loaded by `importlib.import_module("x")`, never a static import, so PyInstaller does not pull tkinter back.

Tk-dual modules in the live closure (they `try: import tkinter` and fall back to `_TkStubModule` stub bases): awards_ceremony, branding, coach_meeting_window, ctk_theme, day_sim_loading, draft_day_trades, draft_lottery, dressing_room, enhanced_practice_system, event_day_hubs, fantasy_draft_view, manager_hub_window, modern_ui, modern_widgets, pbp_visual_sim, player_browser, player_context_menu, playoff_system, popup_system, progress_window, save_load_view, scouting_window_helpers, shortlist_system, sim_progress, team_identity_system, ui_scale, ui_theme_system (plus dead stats_standings_window, visual_identity_system). Their engine halves work; their widget classes are never instantiated by native. In a dev run with tkinter installed they import the real Tk.

## State: user paths, settings, logs

### On-disk locations
| What | Path | Resolved by |
|---|---|---|
| User data root | `PD_USER_DATA` if set; frozen `%LOCALAPPDATA%\PuckDynasty` (home fallback); dev = repo root | `user_paths.user_data_dir` :40 (read at call time) |
| Saves | `<data>/saves/*.hm`, `Continue_<Team>.hm`, `autosave_settings.json` | `user_paths.saves_dir` :49, `GameSaveManager.__init__` (`save_load_system.py:1172`) |
| Settings | `<data>/settings.json` | `user_paths.settings_path` :53 |
| Logs | `<data>/logs/puck_dynasty.log` (+.1-.3), `crash_*.txt`, `faulthandler.log`, `selftest.log`, `puck_dynasty_crash_bundle_*.zip` | `user_paths.logs_dir` :57, `crash_report.log_dir` :143 |
| Nav errors | `dirname(sys.argv[0])/puck_dynasty_errors.log` (install dir when frozen) | `main_window._nav_error` :8583 |
| CWD-relative | `saves/schedule_cache` (`game_classes.py:5780`), `saves/shortlist*.json` (`shortlist_system.py:100,110`), `saves/checkpoints/client_last_sync.hm` (`game_manager_mp.py:2380`) | correct only because of the entry's `chdir` |
| `__file__`-relative | `telemetry/games.jsonl` (`telemetry.py:64`) = `_internal/telemetry` when frozen | |
| Home | `~/.puck-dynasty/` (MP GM token `net_client.py:99`, `player_views.json`) | |
| Registry (QSettings) | `("PuckDynasty","PuckDynasty")`: window geometry, inbox prefs, onboarding; `("Puck Dynasty","Hub")`: hub theme/widgets | `main_window.py:6149,6180`, `hub_theme.py`, `onboarding_overlay.py:55` |
| Install dir | `.puck-dynasty-install.json`, `.update-result.json`, `.rollback/` | launcher_core :362, updater :417 |
`USER_DATA_NAMES = ("saves","settings.json","logs","user_data")` (`user_paths.py:27`); `updater.PRESERVE` adds `.rollback` (`updater.py:51`).

### settings.json
- Readers: `settings_store.load_settings` :84 (defaults merged; `_merge_settings` :74 keeps only keys present in `default_settings()`); `GameManager.get_settings` :13044 (cached forever in `user_settings`); `GameManager.__init__` :174-179 reads the raw file for scoring; raw-file readers with their own caches: `simulation.py:529/550` (scoring level/rate, mtime cache), `native_ui/palette.py:60` (colour_vision), `ui_scale.py:270`, `native_ui/sound_hooks.py:28`, `pbp_visual_sim.py:362`.
- Writers: only `native_ui/screens/settings.py` (`set_setting` :426, `reset_to_defaults` :285) and `pbp_visual_sim._save_detail_pref`.
- Keys the screen manages but `default_settings()` lacks: `ui_preferences.ui_scale`, `colour_vision`, `auto_fit_ui`. `_read_settings` :228 overlays them from the raw file so reads look right; writes do not (trap 1).
- The tracked repo `settings.json` has Tk-era values that differ from `default_settings()` (e.g. `show_user_team_only: false`, `max_games_display: "25"`). It is the live settings file for every dev/test run and is not bundled, so a frozen first run gets pure defaults.
- Save files carry `settings` = `_get_current_settings()` (`save_load_system.py:2938`), which reads `gm.settings`/`gm.ui_settings`; GameManager has neither, so it is always `{}`. Wizard rules persisted in saves: `league_rules` (`gm_difficulty`, `fog_of_war`, `salary_cap_enabled`), `sim_detail`, `user_league`, `rng_seed/rng_state`, `career_data`. Not saved: `startup_settings`, `injury_frequency`, `games_per_season`, `trades_enabled`, `morale_system_enabled`, the other `apply_all_game_settings` flags (and nothing reads those flags anyway).

### Logging
`_configure_logging` (`puck_dynasty_native.py:87`): root level INFO (DEBUG if `PD_DEBUG` in 1/true/yes/on); `StreamHandler(stderr)`; `RotatingFileHandler(<logs>/puck_dynasty.log, 2 MB x 3, utf-8)` or `PD_LOG_FILE`; fallback to stderr-only on error; `install_degraded_handler(root)`; marks root `_pd_configured`.
- Logger names: mostly `__name__` (62 modules); `"puck_dynasty.game_manager"` (game_manager + captaincy + inbox mixins), `"puck_dynasty.mp"`, `"story_arcs"`.
- Engine swallow convention: `except Exception: _log.debug("suppressed exception", exc_info=True)`. At the default INFO level these never reach the log file and are not counted by the degraded badge.
- `print()` is everywhere (206 in game_manager, 103 in save_load_system, 46 in main_window). The shipped exe is windowed (`console=False`, spec :612), so stdout output is lost. Only `logging` reaches the file.
- `game_classes.debug_print` prints only with `PUCK_DYNASTY_DEBUG=1` (a different variable from `PD_DEBUG`).
- `native_ui.safe.safe_call(fn, default, context=)` :66: exception -> `report_degraded(context)` + `_logger.exception` (+ re-raise if `PD_DEBUG`); `None` result -> `default`. `DegradedLogHandler` :66 counts every ERROR+ record from any logger except `native_ui.safe`/`native_ui.degraded`; `TopBar.refresh_degraded` :700 polls every 2 s and shows "DATA INCOMPLETE (n)".

### Crash handling
`crash_report.install_crash_hooks(on_crash)` :311: wraps `sys.excepthook` (writes a report, calls `on_crash(path)`, then the previous hook), `threading.excepthook` (report only, no dialog), `sys.unraisablehook` (report only), `faulthandler.enable(<logs>/faulthandler.log, all_threads=True)`. `write_crash_report(exc, context)` :209 -> `<log_dir>/crash_<stamp>_<pid>.txt` with version (`VERSION`), build (`BUILD`/`BUILD.json`), breadcrumbs (`record_action` ring of 50, fed by `show_screen`), state metadata (screen, career date, team), redacted traceback and last 100 log lines. `export_report_bundle` :264 zips the last 5 reports + faulthandler tail + log tail + manifest. `register_state_provider` is never called by live code. The on-crash callback is `native_ui.crash_dialog.show_crash_dialog` :144 (modal: Export bundle / Open logs folder / Copy path / Close; only if a QApplication exists). Launch failure of `GameManager()` has its own report + critical box (`puck_dynasty_native.py:277-307`).

### Environment variables
`PD_USER_DATA` (data root), `PD_LOG_FILE`, `PD_DEBUG` (log level + safe_call re-raise), `PD_CRASH_DIR` (crash dir override), `PD_NO_UPDATE_CHECK`, `PUCK_DYNASTY_NO_MODAL=1` (`dialogs/modal.py:73` automation bypass: modals auto-answer), `PUCK_DYNASTY_DEBUG` (debug_print), `PUCK_MP_JOIN_SECRET`, `PUCK_MP_LEGACY_SNAPSHOT` (ignored), `PUCK_AI_PLANNER=0` (planner kill switch), `PUCK_TRADE_NO_PRUNE`, `PUCK_TRADE_NO_STAGGER`, `QT_QPA_PLATFORM=offscreen` (tests/tools), `PD_BUILD_COMMIT`/`GITHUB_SHA` (spec).

## Extension points

**New top-level (root) module used by the game**
1. Write it Tk-free and Qt-free if it is engine code.
2. Import it where used (deferred import inside the method is the house style in `game_manager.py`). If it must be dynamic, use `importlib.import_module("name")` with a literal.
3. Add it to `_ENGINE_ALLOWLIST` in `puck_dynasty_native.spec` (:70-447). CLAUDE.md: "A new top-level module must be added to `puck_dynasty_native.spec`."
4. Bump the hard-coded closure count 360 in `tests/test_struct5_laneD_architecture.py:189` and `tests/test_struct6_laneD_architecture.py:193` (and their header census comments). `tests/test_r18_bundle_hygiene.py::test_allowlist_matches_static_and_dynamic_closure` must stay green.
5. If it imports a red-list module (`ctk_theme`, `modern_ui`, `modern_widgets`, `coordinate_simulation`, `pbp_visual_sim`), update `RED_LIST_IMPORTERS` in `tests/test_struct6_laneD_architecture.py:87` (better: don't).
6. It must import with tkinter blocked (`test_r18...::test_dynamic_targets_import_with_tk_blocked`, `test_no_closure_module_unguardedly_imports_excluded_libs`).

**New screen**
1. `native_ui/screens/<name>.py`, class subclassing `BaseScreen` (`__init__(game, main_window)`, `_build_body`, `refresh`).
2. Register `"name": ("native_ui.screens.<name>", "Class")` in the right group of `_register_all_screens` (`main_window.py:6319`), or via `register_screen` (the depth pattern, `depth_registration.py`).
3. Add `_SCREEN_SECTION` (:6473) and, if the breadcrumb should not be the title-cased id, `_SCREEN_LABELS` (:6508). Add to `_PRE_CAREER_SCREENS` (:8241) only if it must work with no career.
4. Menu entry in `_setup_menu_nav` (:8277) (and `_menu_actions` for career gating).
5. Optional: static import in `_pyinstaller_screen_imports` (:6235). The spec's directory scan picks the file up anyway.
6. On an MP client, every write must go through `mp_routes._mp_route(self.game, action, params)` and stop if it returns True.

**New GameManager attribute that must survive save/load**
Set a default in `GameManager.__init__` (:167), then add it to `_create_save_data_impl` (`save_load_system.py:1296`, the dict at :1376) and the matching restore in `load_game` (:3208). Team fields go through `_serialize_team` (:2125) whitelist. Without that it is transient.

**New engine -> UI notification**
Call `self._ui_notify("kind", ...)` in the engine; add `MainWindow._notify_<kind>` (main_window.py, near :7376-7700). Return values travel back to the worker thread (e.g. `ask_game_mode` returns 'quick'/'watch').

**New setting**
Add the default in `settings_store.default_settings` (:18) (otherwise the merge drops it on every write), the field in `native_ui/screens/settings.py` `_FIELDS` and `_validate` (:359), and read it via `GameManager.get_settings()` (cached: changes during a session are not seen unless `user_settings` is refreshed) or `settings.get_setting(tab, key)`.

**New argv mode**: add before the launcher branch in `puck_dynasty_native.py` (:23-50), keep it engine-free if it must run in `PuckDynastySetup.exe` (that spec excludes `game_manager`, `native_ui.main_window`, screens, dialogs).

## Invariants and rules
- Saves/settings/logs resolve through `user_paths` only; updates never touch `%LOCALAPPDATA%\PuckDynasty` (CLAUDE.md). Guards: `tests/test_laneK_updater_safety.py::test_saves_and_settings_resolve_to_user_data`, `::test_two_updates_and_rollback_careers_survive`, `::test_rescue_failure_aborts_before_touching_install`, `::test_migration_never_overwrites_conflicting_career`.
- `game_manager.py` <= 18,500 lines: `tests/test_item10_delete_debt.py::test_game_manager_size_ratchet` (:290). Currently 18,014. Also `test_no_except_pass_in_extracted_module`, `test_no_shadowed_duplicate_defs_pd30`, `test_mp_handlers_on_game_manager`, `test_captaincy_handlers_on_game_manager`, `test_inbox_handlers_on_game_manager`. Growing GameManager means extracting a mixin, not loosening the ratchet.
- Methods over 200 lines must not grow in number: `tests/test_r21_method_lengths.py`.
- No tkinter/customtkinter in the bundle; Tk-dual modules guard imports: `tests/test_r18_bundle_hygiene.py` (CI gate), `tests/test_struct6_laneD_architecture.py`.
- Engine stays UI-agnostic: `GameManager` must construct with no display (selftest and most tests do this).
- Launch always lands on `main_menu`, never an empty hub: `tests/test_lane_a_lying_state_boot.py::test_boot_approved_menu_every_entry_and_home`, `tests/test_menu_loading_lane_a.py::test_menu_no_career_no_continue_card`.
- Crash capture: `tests/test_crash_capture.py`, `tests/test_polish_lane5_feedback.py::test_crash_dialog_*`.
- Shared files (`game_manager.py`, `game_classes.py`, `save_load_system.py`): one open PR at a time, claimed in LANES.md. Never push to native-ui. No attribute editing. Composites must be used by every engine.
- CI gates named in CLAUDE.md: `tests/test_r16b_engine_smoke.py`, `tests/test_r18_bundle_hygiene.py`, `python tests/test_r20_lockfile_current.py`.

## Known traps
1. **Any settings write erases `ui_scale`, `colour_vision` and `auto_fit_ui`.** `set_setting` (`screens/settings.py:434`) loads through `settings_store.load_settings`, which drops keys not in `default_settings()` (verified with a temp file), edits one key, and writes the whole dict back (:446). Changing colour vision resets interface scale on disk and vice versa. Fix in `settings_store.default_settings` (add the keys), not in the screen. (Also in prior review other2 #3.)
2. **Fresh careers run on the `career` SimpleNamespace shim; loaded careers run on a real `CareerState`.** `__init__` :293 sets the shim; `GameManager.career()` :17636 (which would create `CareerState` and apply `gm_can_be_sacked`) is shadowed by the instance attribute and never runs. Saving writes shim fields with `_career_shim: True` (`save_load_system.py:1518-1533`); loading calls `CareerState.from_dict` (:3814), giving a real `BoardSystem` with `can_be_sacked=True`. So the "Board can sack the GM" setting is never applied, and board behaviour changes after the first save/load. Verified by round-trip in a scratch dir.
3. **Close-save skips most changes.** `closeEvent` :6195 skips writing when `not _career_dirty` and a Continue file exists; `_career_dirty` is set only at :7195 (`_refresh_after_continue`) and `screens/settings.py:877`. Trades, signings, line edits, season-flow sims and loading another save do not set it. (Prior review ui1 #1, Critical.)
4. **Career year = machine clock year.** `START_DATE = date(datetime.now().year, 9, 1)` (:57) and `League.season_year` defaults to `datetime.now().year` (`game_classes.py:5573`); the wizard never sets either. From 1 Jan 2027 new careers start in September 2027 while `SALARY_CAP`, `real_cap_data`, `real_ntc_data` describe 2026-27. This sandbox's clock already reads 2027: `GameManager().current_date` gave 2027-09-01.
5. **No auto-resume at boot.** The Continue button is hidden until a career is loaded in memory (`main_menu.py:369-372`); `Continue_*.hm` is only written on close, never read automatically.
6. **Uninstall does nothing.** Windows "Uninstall" runs `PuckDynasty.exe --uninstall` (`launcher_core.py:218`) -> `run_launcher`, which ignores argv; `_uninstall` :813 sets a label; `uninstall_plan` :368 has no caller.
7. **The crash dialog says "has to close" for exceptions that do not close anything.** `sys.excepthook` fires for unhandled exceptions in Qt slots; PySide6's default is to keep running after the hook (not run here, no PySide6). The player sees "Puck Dynasty crashed" and the app stays up. Thread exceptions write a report silently.
8. **Entry script side effects at import.** Importing `puck_dynasty_native` chdirs, configures logging and installs hooks (everything above `main()` is module level). Tests should not import it.
9. **Launcher and update-helper runs have no log file** (they exit before `_configure_logging`).
10. **Debug-level swallows are invisible.** `_log.debug("suppressed exception")` is the norm; at INFO nothing is logged and the badge does not count it. Use `PD_DEBUG=1` when chasing a silent failure; it also makes `safe_call` raise.
11. **`print()` is lost in the exe.** Diagnostics via `print` (most of game_manager, save_load_system, `settings_store.load_settings` :101 errors) never reach the log. Use `logging`.
12. **`_nav_error` logs beside the exe** (`main_window.py:8591-8593`), outside `logs/` and outside the crash bundle, and the error box tells testers to attach it "from the install folder".
13. **`PD_USER_DATA` does not move CWD-relative files in a dev run.** Dev chdir goes to the repo root (`puck_dynasty_native.py:77`), so schedule cache, shortlists and MP checkpoints stay in the repo while saves go to `PD_USER_DATA`. Tests never set `PD_USER_DATA` (`tests/conftest.py`), so test runs write the tracked `settings.json`, `saves/`, `logs/`.
14. **`get_settings()` caches forever** (`user_settings`, :13052). A setting changed in the Settings screen mid-session is not seen by engine code that reads `get_settings()` (draft class quality, sackability, sim options) until restart; raw-file readers with mtime caches (scoring, palette) do see it.
15. **`database_manager` is None after any load** (set only in `setup_new_game`). Use `league.free_agents` / the `free_agents` property, not `database_manager`.
16. **Wizard options stored and never read**: `injury_frequency`, `games_per_season`, `trades_enabled`, `morale_system_enabled`, `media_pressure_enabled`, etc. (`game_manager.py:693-722`, `:1127-1206`); grep finds no reader outside the setters.
17. **Saved `settings` block is always empty** (`_get_current_settings`, `save_load_system.py:2938`, reads attributes GameManager does not have).
18. **`_ENGINE_ALLOWLIST` misses `multiplayer.acting_host`, `fog_redact`, `spectator`.** Harmless today (PyInstaller follows the static relative imports in `net_host.py`), but the "exact closure" test does not cover package submodules (prior review build #5).
19. **Tk in dev runs.** `apply_startup_settings` uses `progress_window.DatabaseGenerationProgress` (Tk). Native setup replaces it with a Qt shim in `sys.modules` (`screens/setup.py:40-60`, `_install_qt_progress_shim` :93); any other caller in a dev tree with tkinter and a display opens a real Tk window.
20. **Two debug variables** (`PD_DEBUG` vs `PUCK_DYNASTY_DEBUG`) and two QSettings organisations (`"PuckDynasty"` vs `"Puck Dynasty"`). Pick the one the surrounding code already uses.
21. **Legacy rescue runs on every frozen launch** and never deletes sources, so a deleted career that still exists in an old install location comes back, as `*.recovered.hm` on conflict (prior review other2 #5).
22. **Rules drift**: CLAUDE.md says "CI does not run on pull requests", but `.github/workflows/tests.yml` runs on `pull_request: [native-ui]` and on every `claude/**` push.
23. **New-world generation failure degrades silently in the GUI.** If `generate_comprehensive_database` raises, `apply_startup_settings` (`game_manager.py:563-611`) raises only when `_headless_sim`; otherwise it prints a "FALLING BACK TO LEGACY UNGATED DATABASE GENERATOR" banner (stdout, invisible in the exe), keeps the 32-team template league and calls `setup_new_game()` (:612), which the native wizard then calls again (`screens/setup.py` after `set_user_team`). The career starts on the ungated legacy pool with no user-visible warning and no ERROR log.

## Where to look for X
- Argv modes / boot order -> `puck_dynasty_native.py:23-50`, `main` :262
- Splash text -> `puck_dynasty_native.py:_make_splash` :175, `_splash_stage` :253
- GameManager construction failure handling -> `puck_dynasty_native.py:277-307`
- Frozen data dir, legacy rescue -> `puck_dynasty_native.py:51-79`, `user_paths.py:115`
- Launcher states/buttons -> `launcher_app.py:_render_state` :544, `_primary_clicked` :594; install engine -> `launcher_core.py:install_payload` :332
- In-game update prompt -> `update_dialog.py:schedule_update_check` :347; swap/rollback -> `updater.py:_swap` :263, `_restore_rollback` :342
- Window build -> `main_window.py:MainWindow.__init__` :6005; first screen -> `run` :8602
- Screen registry -> `main_window.py:_register_all_screens` :6319; lazy import -> `_resolve_screen_class` :6429
- Navigation rules, pre-career guard -> `show_screen` :6552, `_PRE_CAREER_SCREENS` :8241
- Sections/breadcrumbs -> `_SECTION_MAP` :6454, `_SCREEN_SECTION` :6473, `_SCREEN_LABELS` :6508
- Keyboard shortcuts -> `_setup_keyboard_shortcuts` :8440
- Continue button -> `on_continue` :7035, `_refresh_after_continue` :7187; worker wrapper -> `dialogs/sim_progress.py:run_threaded` :223
- Engine -> UI messages -> `_ui_notify` :7295, `_ui_notify_from_worker` :7309, handlers `_notify_*` :7376-7720
- Blocker cards -> `show_blockers` :7745, `delegate_blocker` :7985
- Close/save on exit -> `closeEvent` :6175
- Main menu buttons -> `screens/main_menu.py:_menu_column` :265
- GameManager fields/defaults -> `game_manager.py:167-351`
- New career flow -> `screens/setup.py:_do_new_career` :2351 -> `apply_startup_settings` :438 -> `apply_all_game_settings` :1127 -> `set_user_team` :2225 -> `setup_new_game` :1341 -> `new_game_config.fast_forward_to_start_date`
- Day advance -> `game_manager.py:simulate_day` :4349, `_simulate_day_impl` :4513
- Mixin method -> `game_manager_mp.py` (`_mp_*`), `game_manager_captaincy.py`, `game_manager_inbox.py`
- Settings defaults -> `settings_store.py:18`; settings writes -> `screens/settings.py:set_setting` :426; engine read -> `game_manager.py:get_settings` :13044
- Data paths -> `user_paths.py:40-58`
- Logging setup -> `puck_dynasty_native.py:_configure_logging` :87
- Silent UI fallbacks -> `native_ui/safe.py:safe_call` :66; badge -> `main_window.py:TopBar.refresh_degraded` :700, `native_ui/degraded.py`
- Crash report contents -> `crash_report.py:write_crash_report` :209; dialog -> `native_ui/crash_dialog.py:21`
- Bundle contents/allowlist -> `puck_dynasty_native.spec:70-447` (allowlist), `:488-511` (datas), `:541-598` (excludes)
- Selftest steps -> `selftest.py:38`
- Modal automation bypass -> `native_ui/dialogs/modal.py:71`
- User-facing error text -> `native_ui/user_errors.py:friendly_error` :48, `log_and_friendly` :94

## Module map (every non-test, non-archive module)
Format: `module` (lines) role. Roles come from docstrings and the code read for this chapter; later chapters cover each area in depth.

### native_ui (non-screen)
`native_ui/__init__` (7); `main_window` (8651) window, TopBar, HubPage, nav, Continue, notify marshal; `launcher_app` (857) launcher window; `launcher_core` (418) install state machine; `launcher_content` (249) patch notes/update text; `updater` (559) self-update + `--apply-update`/`--rollback` CLI; `update_dialog` (397) in-game update prompt; `app_icon` (76) app name/icon; `crash_dialog` (156); `degraded` (99) DATA INCOMPLETE registry; `safe` (102) `safe_call`; `depth_registration` (46) 4 extra screens; `hub_theme` (772) hub theme engine, no Qt; `hub_widgets_data` (1848) pure data for hub panels; `onboarding_overlay` (306) first-career welcome; `palette` (113) colourblind-safe colours (reads settings.json); `theme` (574) QSS + TOKENS (94 importers); `team_colors` (169) team colours; `sound_hooks` (84) UI sound cues; `sim_to_date` (824) sim-to-date picker; `user_errors` (112) friendly error text; `utils` (113) serialization helpers; `watch_ledger` (229) Watch event projection.
`dialogs/`: `modal` (233) central modals + `PUCK_DYNASTY_NO_MODAL` bypass + dialog clamp; `sim_progress` (523) `run_threaded`, `create_fallback_save`, day-sim overlay; `boxscore` (1076); `daily_results` (150); `recall_picker` (155); `shortcuts` (88).
`widgets/`: `context_menu` (1171) player/team/staff context menu; `name_actions` (284) app-wide name-click filter; `player_table` (263); `attribute_bar` (158); `scoring_slider` (104); `visualizer_qt` (627) Qt adapter over visualizer_engine.

### native_ui/screens (89 files; registry name = file name unless noted)
Screens: ahl (1107, registry class `AhIScreen`), almanac (528), analytics (1182, also hosts team_analytics), async_mp (526), awards_ceremony (615), calendar (1234), camp (775), captains (400), coach_checkin (879), compare (1175), contract_negotiation (870), contracts (2239), deadline (1536), decision_journal (574), development (1746), draft (3914), draft_central (589), draft_recap (469), dressing_room (224), fa_frenzy (325), fantasy_draft (3552), finances (1477), free_agents (1975), gm_options (700), gm_relationships (361), history (767), inbox (3083), jersey_numbers (252), launcher (281, in-game "Updates & Community", not the launcher), lines (2373), lottery (356), main_menu (458), manager (2266), media_center (1181), morale (2733), multiplayer (1249), news (1443), offer_sheets (872), offseason_programs (262), onboarding (330), player_editor (235, CSV import), player_profile (2525, registry `player`), playoffs (1013), practice_center (538), recall_picker (418), records (50, redirects to stats), replay (1579), roster (2145), save (1046), schedule (1383), scouting (2150), season_flow (1429), season_goals (449), season_meeting (971), season_summary (781), season_wrapped (1808), settings (1041), setup (2611), shortlist (432), shot_chart_viewer (456), staff (2186), staff_detail (1186), standings (1091), stats (2204), systems_circumstance (99), systems_clutch (185), systems_condition (169), systems_deployment (241), systems_discipline (146), systems_rivalry (171), tactics (2080), team (628), team_analytics (897), trade_block (1532), trades (2738), universe_packs (422), waivers (814), watch (4614).
Helpers (not registered): base (2257) `BaseScreen`; availability_rows (261); club_finances_tab (470); depth_common (157); fog_display (384); lineup_source (174); scout_synthesis_tab (511); season_meeting_helpers (940); spice (669); systems_common (159); tactical_report_tab (328).

### Root modules and multiplayer
**Boot, paths, settings, crash, telemetry**

`puck_dynasty_native` (329) Entry script: argv routing, frozen data-dir migration + chdir, logging, crash hooks, splash, GameManager(), run(); `selftest` (176) `--selftest`: boot engine, small career, 3 sim days, save/reload, offscreen MainWindow; logs to logs/selftest.log; `user_paths` (145) Canonical data dirs (PD_USER_DATA / %LOCALAPPDATA%\PuckDynasty / repo root) + legacy-data rescue; `settings_store` (102) settings.json defaults + merge loader (drops unknown keys); `crash_report` (365) sys/thread/unraisable hooks, faulthandler, crash_*.txt, bundle zip, breadcrumb ring; `telemetry` (183) Beta telemetry JSONL writer (dirname(__file__)/telemetry, i.e. install dir when frozen); `analyze_telemetry` (138) TOOL: compare telemetry JSONL to NHL benchmarks; `rng_state` (195) Career RNG: seed_global/new_career_seed; global stream persisted in saves

**GameManager and core model (hubs)**

`game_manager` (18014) GameManager (line 142): state owner + day loop + offseason + result application; most imports are function-local; `game_manager_mp` (3926) MultiplayerMixin: 96 `_mp_*` host/client handlers (Item 10 extract) + `_player_needs_waivers`; `game_manager_captaincy` (449) CaptaincyMixin: 13 captaincy/mandatory-choice methods; `game_manager_inbox` (466) InboxMixin: 17 one-shot inbox/presser/team-talk handlers; `game_classes` (10566) Data model: Player, Team, League, Staff, Contract, EmailMessage/EmailInbox, DraftPick, is_human_managed, staff lifecycle; `save_load_system` (6175) GameSaveManager: PDSS save envelope, _serialize_*/_restore_*, autosave, load repair; `save_repair` (706) Load-time verify/repair with repair log; `save_realism` (356) New-save realism (camp-start state); `save_load_view` (1338) Tk save/load view (moved out of save_load_system; Tk-only, not used by native); `database_manager` (752) Player index/DB wrapper set by setup_new_game (None after load); `database_generator` (3384) New-world generator (DatabaseGenerator, DATABASE_CONFIGURATIONS); `new_game_config` (322) Wizard config logic (no UI) + fast_forward_to_start_date; `league_structure_validator` (400) Is a generated world legal before a career starts; `league_rule_sheets` (346) Per-league editable rule sheets; `commissioner_era` (1246) Commissioner/era mode settings; `gm_difficulty` (92) One startup GM difficulty setting; `nhl_teams` (45) Canonical NHL team list; `nhl_schedule_rules` (472) Schedule rules enforcer; `transaction_windows` (176) NHL transaction calendar rulebook; `world_event_scheduler` (358) Dated world events; `revolutionary_systems` (484) Hub state for pipeline/history systems; `pipeline_advance_day` called from simulate_day; `ehm_world` (168) Persisted home for four EHM-lesson systems

**Sim engines and hockey model**

`simulation` (14652) GameSim: full event sim (14.7k lines); `quick_sim` (5834) Quick engine + roll_game_injury; imported at game_manager import time; `bulk_event_model` (1269) Quick/bulk ONE-TRUTH model used for unwatched games; `spatial_hockey_engine` (3647) SpatialHockeySim for Watch; `engine_contract` (791) Shared stat/rules/invariant contract for bulk + spatial; `attribute_composites` (707) Attribute -> composite combos (rule: every engine uses them); `mesh_system` (2684) Perfect-mesh non-talent scoring texture; `scenario_composites` (934) Composite scenario battle layer; `scoring_balance` (624) Scoring-rate knobs; resolve_scoring_rate(settings) used in GameManager.__init__; `definitions_ledger` (907) One definitions truth for result generators; `shift_engine` (776) Shift engine; `possession_model` (206) Post-shot puck decision; `impact_system` (678) TIRED/NORMAL/BIG impact tiers; `hitting_model` (211) Shared hitting physics; `physicality` (1497) Officiating/dirty hits (no live caller per prior review); `deployment_policy` (2034) Coach ice-time deployment; `_head_coach_for`; `line_chemistry` (1858) Linemate chemistry/line efficiency; `tactics` (2009) Team tactics/systems; `positional_rules` (1492) Positional hockey sense (Watch); `matchups` (251) Last-change line matching; `condition_system` (769) Fatigue/wear; `condition_ui` (124) Condition display helpers; `injury_data` (700) Injury tables/decisions; `team_clutch` (263) Per-team clutch factor; `team_fatigue` (73) Team in-game fatigue (lightweight sim); `parity_engine` (378) Competitive compression; `momentum` (251) Readable momentum; `ot_drama` (296) OT levers; `goalie_pull` (233) Goalie pull decision; `six_on_five` (376) 6-on-5 attack model; `clutch` (122) Playoff clutch reputation; `form_rating` (93) Form rating (PD-14); `sim_detail_levels` (185) World detail level list (full/quick); `arena_atmosphere` (402) Crowd factor; `drama_events` (125) Drama-event bookkeeping; `narrative_incidents` (1170) Post-game incidents + game stories; `commentary_micro_events` (1860) Event-grain commentary (Item 8); `coordinate_simulation` (516) Coordinate/danger-zone sim (imported by quick_sim; red-list); `pbp_visual_sim` (6057) Tk visual PBP sim (red-list; native 'Watch Live' path broken without Tk per prior review); `pbp_sound` (243) Procedural crowd sounds; `visualizer_engine` (5635) Presentation-only motion/replay engine; `shot_charts` (127) Persistent shot charts; `performance_optimizations` (304) Perf helper classes (legacy engine, reachable); `player_traits` (362) Player traits (shootout conversion lives here)

**Players, generation, development**

`player_generator` (1222) Player generation; `draft_generator` (1782) Draft class generation; age_on_sept15; `generation_diversity` (253) Generation diversity (PD-08); `potential_bands` (1108) Potential bands/career roll; `player_archetypes` (756) Archetypes source of truth; `category_overall` (146) Category overalls/role fit; `goalie_personality` (556) Goalie personalities; `position_specific_attributes` (332) Position-specific attrs (legacy); `position_training` (571) Positional familiarity/training; `position_utils` (33) Position-shape helpers (46 importers); `grade_ladder` (135) Potential-grade labels; `player_development_system` (718) PlayerDevelopmentEngine (imported at GM import); `prospect_development` (1201) Prospect growth/farm production; `star_development` (160) Star counts feed development; `development_authority` (240) Single development authority (Item 9); `enhanced_practice_system` (2556) Practice-based development (ACTIVE_TRAINING_PROGRAMS mirror); `coach_practice` (729) Coaching-aware practice; `training_camp` (416) Training camp; `offseason_programs` (506) Summer programs; `universe_packs` (1162) Fictional universe packs (Item 3); `csv_roster_importer` (783) CSV roster import (new career); `name_safety` (86) Star-surname filter; `people_systems` (868) People/memory systems; `player_views` (577) FM-style list views (~/.puck-dynasty); `player_decision` (611) UFA/RFA offer weighing; `market_value` (133) Belief-priced value curves

**Rosters, contracts, cap, compliance, inbox gating**

`salary_cap_system` (2485) SalaryCapSystem (imported by game_classes at import); `cap_ecosystem` (946) Cap ecosystem mechanics; `real_cap_data` (269) 2026-27 dead-cap data; `real_ntc_data` (412) 2026-27 NTC/NMC data; `buyout_math` (38) Buyout math; `buyout_window` (479) June 15-30 buyout window; `ir_system` (728) IR/LTIR; `roster_limits` (3241) Roster limits, dressed minimums, ensure_all_teams_lines, compliance; `waiver_logic` (703) AI waivers, is_waiver_eligible; `waiver_system` (162) Waiver placement fallback; `rfa_system` (2952) RFA/offer sheets/arbitration; `ufa_consideration` (936) UFA consideration period; `euro_free_agents` (514) Undrafted Euro FAs; `host_rulings` (133) League compliance for human ruling; `invariant_checker` (714) Daily dress/cap/roster invariants (run in simulate_day); `exploit_rulings_pd21` (264) PD-21 exploit rulings; `club_finances` (778) Club finances engine; `auto_resolve` (1254) Blocker auto-resolution; `assistant_gm_delegate` (779) Delegate blocker to AGM; `assistant_gm_explain` (494) AGM ranked recommendations; `workflow_inbox` (1438) Decisions that stop Continue; `popup_system` (2201) Tk-dual popups; pending-item day gates (dynamic import)

**Trades**

`trade_engine` (5006) Valuation, AI negotiation, execution; `trade_market` (3973) AI trade market/listings; `trade_brain` (1461) GM personalities/asset classes; `trade_negotiation` (1097) Real-time negotiation; `trade_deadline_manager` (1428) Deadline day backend; `trade_reaction` (321) Fan/room/board reaction; `trade_storylines` (339) Storyline context; `async_trade_assets` (604) Async MP trade assets; `draft_day_trades` (1453) Draft-day deals (Tk-dual); `media_rumors` (1017) Deadline rumor engine

**AI GMs**

`ai_team_management` (4801) AITeamManager (lazy `GameManager.ai_manager`); `ai_squad_planner` (615) Rolling squad planner (PUCK_AI_PLANNER); `ai_extension_planning` (661) AI extension planning; `ai_gm_identity` (620) AI GM identity/job security; `adaptive_rivals` (274) Rivals answer the user; `adaptive_personalities` (103) Adaptive GM/coach personalities; `team_draft_boards` (527) Per-team draft boards; `fog_integrity` (113) One perceived truth, human + AI

**Draft, prospects, farm**

`draft_engine` (80) Shared draft logic; `draft_lottery` (728) Lottery (Tk-dual); `draft_night` (1782) Ticker/valuation/grades; `draft_recap` (401) Recaps; `draft_stories` (714) Prospect storylines; `fantasy_draft` (2111) FantasyDraftManager (dynamic import); `fantasy_draft_view` (5079) Tk fantasy view (Tk-only); `player_browser` (588) Tk player browser; `prospect_world` (986) League pyramid producing prospects; `prospect_accolades` (820) Junior/college accolades; `pipeline_world` (627) Routes/rights clocks/loans; `pipeline_leagues` (2187) Junior/college/Euro standings; `pipeline_live` (2091) Daily/weekly farm loop; `ahl_league` (1394) AHL background league; `ahl_system` (1084) AHL stat ledger; `ahl_narratives` (278) AHL narratives

**Scouting and analytics**

`scouting` (373) Fog of war, regions, draft board; `scouting_profiles` (1142) Scouting archetype profiles; `scout_perception` (509) Scout POV; `scout_synthesis` (722) Consensus board (Item 5); `scout_tiering` (223) FA tiering; `analytics_scouting` (1894) Right-guy-wrong-situation; `scouting_window_helpers` (973) Scouting window helpers; `shortlist_system` (1033) Shortlists (cwd-relative saves/); `advanced_metrics` (813) Advanced metrics; `analytics` (142) Analytics hub data; `tactical_report` (837) Post-game why report (Item 6)

**Career, people, staff, room**

`manager_career` (3056) CareerState/BoardSystem/TrainingSystem (FM career); `reputation_system` (7812) Reputation (7.8k; 58 importers); `dressing_room` (4921) Morale social system (Tk-dual); `staff_market` (499) Staff hiring gate; `staff_morale` (301) Staff morale; `staff_poaching` (245) Staff poaching; `staff_renewals` (248) Staff renewals; `assistant_coaches` (336) Assistant coach effects; `coach_checkins` (869) Quarterly check-ins; `coach_season_meeting` (1306) Pre-season meeting model; `coach_meeting_window` (1609) Tk meeting UI (bundled, unusable in native); `coach_role_requests` (350) GM->coach role requests; `coach_records` (190) Coach records; `captaincy_change` (618) Deposing captains; `captaincy_growth` (457) Leadership growth; `controversy_system` (710) Controversial plays; `season_goals` (614) Player season goals; `season_intensity` (249) League tension gauge; `decision_journal` (900) Decision journal + audit; `fan_sentiment` (309) Fan sentiment 0-100; `fan_narratives` (635) Fan narratives; `manager_hub_window` (967) Tk manager hub (bundled, unreachable)

**News, media, history, events**

`daily_news` (5527) Daily news engine (5.5k); `headlines` (1338) Headlines; `deliver` copies to every human inbox; `media_engine` (2288) Press ecosystem; `media_system` (699) MediaSystem (imported at GM import); `story_arcs` (810) Multi-day arcs; `narrative_ledger` (877) Normalized event record; `league_memory` (1056) Team-to-team memory; `league_history` (594) LeagueHistory archive; `history_engine` (1277) Long memory; `immortality` (1208) History that argues; `iconic_games` (440) Iconic games; `accolades` (297) Trophy case; `awards_race` (862) Award races; `awards_ceremony` (699) Awards hub (Tk-dual); `stars` (601) Three stars/monthly awards; `milestones` (409) Milestone watches; `nhl_records` (600) RecordManager (lazy); `franchise_records_seed` (473) Real franchise records; `league_digest` (141) Around the League; `season_review` (1434) Season review card; `playoff_system` (3812) Playoffs (Tk-dual, dynamic import); `event_day_hubs` (1098) Draft/deadline/FA event days (Tk-dual); `automated_season_flow` (786) Season automation; `expansion_live` (1263) Expansion/relocation; `international` (983) International windows; `outdoor_games` (401) Winter Classic/Stadium Series; `all_star` (498) All-Star Game

**Tk-dual UI leftovers still in the closure**

`branding` (275) Tk-dual branding helpers; `ctk_theme` (497) Tk theme (red-list); `modern_ui` (443) Tk widgets (red-list, game_manager); `modern_widgets` (702) Tk widgets (red-list); `day_sim_loading` (246) Tk day-sim overlay; `progress_window` (238) Tk DatabaseGenerationProgress (native shims it from setup); `sim_progress` (277) Tk sim progress; `ui_theme_system` (494) Tk theme system; `ui_scale` (292) Text-size tiers (reads settings.json); `team_identity_system` (540) Team visual identity; `player_context_menu` (1915) Universal player context menu (Tk-dual)

**Multiplayer**

`mp_routes` (94) `_mp_route(app, action, params)`: client-side routing choke point; `async_mp_league` (1079) Async MP rules core; `multiplayer` (68) Package init: join-secret helpers (PUCK_MP_JOIN_SECRET); `multiplayer.net_host` (2157) Host server, lobby, STATE_SYNC; `multiplayer.net_client` (1126) Client connection; token in ~/.puck-dynasty; `multiplayer.protocol` (744) Wire protocol, SUPPORTED_ACTIONS; `multiplayer.snapshot` (1074) Data-only signed snapshots; `multiplayer.fog_redact` (902) Per-viewer fog (flag off); `multiplayer.acting_host` (474) Survive host death; `multiplayer.async_bridge` (490) Envelopes <-> AsyncMPLeague; `multiplayer.spectator` (197) Spectator PBP stream

**DEAD in the game (not reachable from the entry, even via string literals)**

`stats_standings_window` (4834) Tk stats window, 4.8k lines, no importer; `visual_identity_system` (479) Tk, no importer; `coach_pd26` (871) PD-26 prototype, says NOT wired; `balance_validate` (222) TOOL; `bench_load_times` (124) TOOL; `playtest_driver` (171) TOOL: 5-season headless playtest; `run_regression` (209) TOOL: regression battery; `r10_acceptance_probe` (471) TOOL; `validate_release` (335) TOOL: release bot; `validate_scoring_season` (140) TOOL; `validate_season` (217) TOOL; `validate_sim` (161) TOOL; `verify_roster_limits_live` (150) TOOL; `verify_scarcity_live` (258) TOOL; `qa_balance_proof` (519) QA; `qa_invariant_checker` (210) QA; `qa_invariant_cleanup` (195) QA; `qa_lane4_spectator_wizard_a11y` (401) QA; `qa_lane_c_sim_wiring` (226) QA; `qa_mp_snapshot_trust` (641) QA; `qa_ops_feel_a11y` (303) QA; `qa_perf_regression` (132) QA; `qa_sim_truth` (882) QA; `qa_visualizer_engine` (396) QA; `qa_visualizer_net_barrier` (209) QA; `packaging.check_legacy_root` (30) CI: retired file back in root; `packaging.check_push_base` (99) CI: refuse push undoing live work; `packaging.make_update_manifest` (79) CI: update.zip + update.json; `packaging.make_whats_new` (32) CI; `packaging.make_wizard_images` (89) CI (Inno art, retired)
