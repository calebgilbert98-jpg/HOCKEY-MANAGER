# 10 Native UI

The native UI is the whole player-facing game: a PySide6 desktop shell (`native_ui/main_window.py`) that hosts a hub dashboard plus ~77 lazily-built screens (`native_ui/screens/*.py`), shared dialogs (`native_ui/dialogs/`), shared widgets (`native_ui/widgets/`), a theme (`theme.py`, `palette.py`, `hub_theme.py`, `team_colors.py`), the self-updater (`updater.py`, `update_dialog.py`), the installer/launcher front door (`launcher_app.py`, `launcher_core.py`, `launcher_content.py`) and the sim-to-date controller (`sim_to_date.py`). There is no HTTP, no serialization between UI and engine: every screen holds `self.game`, which is the one live `GameManager` (`game_manager.py:142`, built in `puck_dynasty_native.py:main` at line 276), and calls it directly. Data flow is pull-based: screens rebuild from engine state in `refresh()`; the engine talks back only through `GameManager._ui_notify(kind, ...)`, which MainWindow overrides. Commit df58b438, v0.26.107. ~122k lines in `native_ui/`.

## Map

| Path | Lines | Role | Key classes / functions |
|---|---|---|---|
| `puck_dynasty_native.py` (repo root) | 329 | Entry script: argv modes, user-data chdir, splash, GameManager, update check | `main` 262, `_make_splash` 175, `_import_run` 168; modes `--apply-update/--rollback` 23, `--selftest` 29, `--launcher/--setup/--uninstall` 46 |
| `native_ui/main_window.py` | 8651 | Window shell, TopBar, HubPage, navigation, Continue, `_ui_notify` dispatch, blockers dialog, delegation, menus, shortcuts, close-save | `TopBar` 472, `HubPage` 835, `_UiNotifyRequest` 5966, `MainWindow` 5996, `run` 8602 |
| `native_ui/hub_widgets_data.py` | 1848 | Data builders for optional hub panels | used by `HubPage._fill_extra_panels` 4700 |
| `native_ui/hub_theme.py` | 772 | Hub colour themes, presets, encode/decode share codes, QSettings store | `default_theme` 325, `preset_theme` 496, `ensure_contrast` 516, `encode_theme` 618 |
| `native_ui/screens/base.py` | 2257 | `BaseScreen` + every shared widget/helper | `BaseScreen` 1981, `_mp_route` 2233, `make_panel` 1396, `people_dict` 1120, `SortItem` 169, `clear_layout` 106 |
| `native_ui/screens/*.py` | ~108k | 77 registered screens + 12 helper modules | see Screen table |
| `native_ui/depth_registration.py` | 46 | Registers almanac / onboarding / player_editor / async_mp + their menu entries | `_DEPTH` 11, `register_depth_screens` 23 |
| `native_ui/dialogs/modal.py` | 233 | All modal calls + automation bypass + dialog clamp | `automation_bypass` 71, `exec_dialog` 117, `confirm` 161, `_suspend_progress_dialogs` 33, `DialogClampFilter` 181 |
| `native_ui/dialogs/sim_progress.py` | 523 | Progress dialog, threaded runner, fallback save, heavy-sim gate, toast overlay | `SimProgressDialog` 52, `run_threaded` 223, `create_fallback_save` 305, `ask_heavy_sim` 350, `DaySimLoadingOverlay` 374 |
| `native_ui/dialogs/daily_results.py` | 150 | Post-Continue results | `DailyResultsDialog` 14, `_get_todays_games` 103 |
| `native_ui/dialogs/boxscore.py` | 1076 | Box score dialog | `_find_game_result` 106, `_box_player_stats` 269 |
| `native_ui/dialogs/recall_picker.py` | 155 | Modal recall picker after blockers | `maybe_open_recall_picker` 136 |
| `native_ui/dialogs/shortcuts.py` | 88 | Shortcut cheat sheet | `show_shortcuts` 85 |
| `native_ui/widgets/player_table.py` | 263 | Reusable sortable player table | `PlayerTable` 19 (`player_clicked` signal 22) |
| `native_ui/widgets/context_menu.py` | 1171 | Right-click menus for player/team/staff | `EntityContextMenu.player_menu` 138, `team_menu` 214, `staff_menu` 225, `enable_context_menu` 1152 |
| `native_ui/widgets/name_actions.py` | 284 | App-level event filter: right-click/double-click any name in any table/list | `NameActionFilter` 35, `_NO_DBLCLICK_SCREENS` 27 |
| `native_ui/widgets/attribute_bar.py`, `scoring_slider.py`, `visualizer_qt.py` | 158/104/627 | Attribute bars, scoring slider, Watch rink painter | |
| `native_ui/theme.py` | 574 | Tokens, type/spacing scale, global QSS | `TOKENS` 16, `TYPE` 52, `style_text` 116, `THEME_QSS` 159, `theme_qss` 537 |
| `native_ui/palette.py` | 113 | Semantic colours, colourblind mode, rating ramp | `colour_vision_mode` 59, `semantic` 90, `rating_color` 103 |
| `native_ui/team_colors.py` | 169 | Club colours/abbr | `colors` 100, `abbr` 64 |
| `native_ui/safe.py` / `degraded.py` | 102 / 99 | `safe_call` + degraded counter behind the TopBar badge | `safe_call` 66, `report_degraded` 39, `install_degraded_handler` 87 |
| `native_ui/user_errors.py` | 112 | Player-facing error text | `log_and_friendly` 94, `clean_engine_message` 102 |
| `native_ui/sim_to_date.py` | 824 | Sim to a date (prompt / Assistant GM modes) | `run_sim_to_date` 316, `resolve_blockers_as_assistant` 230, `run_sim_to_date_flow` 629 |
| `native_ui/updater.py` | 559 | GitHub-release self-update, helper swap, rollback (no Qt) | `check_for_update` 130, `stage_payload` 195, `_swap` 263, `launch_helper` 503, `cli` 537 |
| `native_ui/update_dialog.py` | 397 | In-game update prompt/progress | `UpdateDialog` 94, `UpdateFlow` 257, `schedule_update_check` 347 |
| `native_ui/launcher_app.py` / `launcher_core.py` / `launcher_content.py` | 857 / 418 / 249 | Installer / Play / Update front door (separate process mode) | `LauncherWindow` 158, `run_launcher` 845; `download_payload` 243, `install_payload` 332; `parse_changelog` 95 |
| `native_ui/onboarding_overlay.py` | 306 | First-career welcome card over the hub | `should_show_overlay` 140 |
| `native_ui/crash_dialog.py` | 156 | Crash report dialog | `show_crash_dialog` 144 |
| `native_ui/watch_ledger.py`, `sound_hooks.py`, `app_icon.py`, `utils.py` | 229/84/76/113 | Watch stat reconcile, sound cues, icon, misc | |
| `mp_routes.py` (repo root) | 94 | Engine-side MP routing helper (not used by screens directly) | `_mp_route(app, action, params, on_sent)` 43 |
| `qtstub/PySide6/` | 1249 | Fake PySide6 for headless screen-logic tests | `QtWidgets.py`, `QtCore.py`, `QtGui.py` |

## How it works

### Boot
1. `puck_dynasty_native.py` top level: self-update helper modes exit early (line 23, `native_ui.updater.cli`), `--selftest` (29), crash hooks (39), launcher modes (46: `--launcher/--setup/--uninstall` or a frozen `*setup*` exe -> `launcher_app.run_launcher`). Frozen build: `os.chdir(updater.user_data_dir())` (`%LOCALAPPDATA%\PuckDynasty`) after `user_paths.migrate_legacy_user_data` (66-73). Dev: chdir to repo.
2. `main()` (262): QApplication + splash, `GameManager()` (276) (on failure: crash report + QMessageBox + exit 1), `schedule_update_check(app)` (322), then `main_window.run(game, app, splash)` (8602).
3. `run`: `MainWindow(game)`, `showMaximized`, `_enforce_maximised` at 0 ms and 400 ms, `window.refresh()`, close splash, `show_screen("main_menu")`; if the stack is not on main_menu -> `_nav_error` + critical dialog (8636-8650).
4. `MainWindow.__init__` (6005), in order: `game._ui_notify = self._ui_notify` (6013); installs `game.show_screen` bridge if the GM has none (6037; GameManager has none, so always installed); connects `_ui_notify_signal` with `Qt.QueuedConnection` and sets `_ui_notify_wired` (6046); `_nav_history = [("main_menu", None)]` (6059); TopBar + toolbar; `_setup_menu_nav` (menus hang off TopBar buttons, menuBar hidden); `QStackedWidget`; `HubPage` inside a QScrollArea registered as `"hub"`; `_register_all_screens` (6094); `register_depth_screens` (6100); `_continue_worker_in_flight=False`, `_pending_daily_results=False`, `_career_dirty=False`; `setStyleSheet(theme_qss(get_ui_scale()))` (6131); `_setup_keyboard_shortcuts`; app-level `NameActionFilter` (6138) and `install_dialog_clamp` (6140); restore geometry from `QSettings("PuckDynasty","PuckDynasty")["main_window_geometry"]` if `ui_preferences.remember_window_positions` (6152); `_refresh_menu_gating` + `hub.refresh(game)`; `show_screen("main_menu")` (6171).

### Screen registry and lazy construction
- `_register_all_screens` (6319) fills `self._screen_classes[name] = (module_path, class_name)` from four dicts (club, transactions, league, systems). `register_depth_screens` adds 4 more and writes `_SCREEN_SECTION` + menu actions.
- `_resolve_screen_class` (6429) imports on first use and caches the class. `_pyinstaller_screen_imports` (6235) is never called; it exists so PyInstaller's AST sees every screen import (the spec also filesystem-scans `native_ui/screens` and `native_ui/widgets`, `puck_dynasty_native.spec:451`).
- Every screen is built as `cls(self.game, self)` (6686), wrapped in a `QScrollArea` (`setWidgetResizable(True)`), stored in `self._screens[name]` and kept forever (never destroyed; state and timers persist for the session).
- To get the screen object: `self._screens[name].widget()` (everything in `_screens` is a QScrollArea wrapper).

### Navigation: `MainWindow.show_screen(name, _context=None)` (6552)
1. `_resolve_screen_name` (6543): section names (`_SECTION_MAP` 6454: CLUB->team, FRONT OFFICE->staff, LEAGUE->standings, TRANSACTIONS->trades, FINANCES->finances, SYSTEMS->systems_clutch) and aliases (`_SCREEN_ALIASES` 6463).
2. Crash breadcrumb `crash_report.record_action("screen:<name>")` + `set_state_metadata` (no entity data).
3. Redirects: `"records"` -> `show_screen("stats", ("records", None))` + `_focus_records_tab` (6576); `"team_analytics"` -> `analytics` + `_focus_team_analytics_tab` -> `AnalyticsScreen.show_team_page` (6584). Redirectors never enter history.
4. Pre-career guard: `"hub"` without a user team becomes `"main_menu"` (6596); any name not in `_PRE_CAREER_SCREENS` (8241: hub, main_menu, setup, save, settings, multiplayer, onboarding) without a career -> status-bar message + `show_screen("setup")`. Skipped while `_nav_suppress` (Back/Forward restore).
5. Unknown name -> `_nav_error` + status bar, nothing changes.
6. History: unless `_nav_suppress`, truncate forward entries, append `(name, _context)` if different from current, cap 100; `_sync_nav_buttons`.
7. TopBar: `set_active(_section_for_screen(name))`, `set_main_menu_mode`, `set_breadcrumb(*_breadcrumb_for(name))` (labels `_SCREEN_LABELS` 6508), `refresh_gating`.
8. `self._navigating = True` (suppresses `BaseScreen.showEvent` fit/name walks), then either `setCurrentWidget` + `inner.refresh()` + `_post_refresh(inner)` (calls `_fit_tables`, `_name_controls`) or lazy-create + refresh. `refresh()` runs on EVERY navigation, cached or not. `_defer_refresh_for` (set by `show_player` 6729, `open_team` 6744, `open_trade_center` 6774) skips it because the caller immediately calls `set_player` / `set_team` / `set_teams(team, pid)`.
9. Construction failure rolls history/topbar back (6696-6718).
- Back/forward: `go_back` 6863 / `go_forward` 6870 -> `_restore_nav` 6827 (player/team contexts replay through `show_player`/`open_team`). Mouse back/forward buttons (6877), Alt+Left/Right, Backspace, Esc.
- Entity navigation helpers every screen should use: `show_player(player)` / `open_player`, `open_team(team_name)`, `open_trade_center(player, team_name)`, `open_setup_with_team(name)`, `go_home()` (6913: hub with career else main_menu), `show_inbox()`.
- `_user_team()` (6903) is the one user-team resolver: `game.game_manager.user_team` then `game.user_team` (GameManager sets `self.game_manager = self`, `game_manager.py:342`).

### TopBar (472) and menus
- Buttons: back/fwd, home, section split buttons (`_nav_buttons[section]`), GAME button, INBOX (`show_inbox`), SAVE (`show_screen("save")`), shortcuts, degraded badge (`refresh_degraded` 700, polled by a 2 s `QTimer` 612 reading `native_ui.degraded`).
- `refresh_gating(has_career)` 785 hides INBOX/SAVE/GAME and section row pre-career, on the main menu, and while `set_loading(True)`.
- `_setup_menu_nav` (8277): one `QMenu` per section, attached with `btn.setMenu`; each entry is `_menu_nav_item(menu, label, lambda: self.show_screen("<literal>"))` (8210). The literal string matters: `tests/test_struct3_laneD_architecture.py::TestScreenRegistryCensus::test_every_registered_screen_reachable` greps `show_screen("x")` to prove every registered screen is reachable.
- `_refresh_menu_gating` (8244) runs on every `aboutToShow`: actions disabled pre-career unless label in `_PRE_CAREER_LABELS` (8232); "Season Wrapped" disabled until `season_wrapped.wrapped_available(game)`.

### Keyboard (`_setup_keyboard_shortcuts` 8440, all `ApplicationShortcut`)
| Key | Handler | Notes |
|---|---|---|
| Space | `_shortcut_continue` 8489 | Quiet if typing (`_typing_in_field` 8188 by class name) or any visible modal (`_modal_dialog_open` 8199). If a focused enabled button inside the current screen, clicks it instead. Else `on_continue`. |
| Ctrl+S | `save_game` 6990 | |
| Esc | `_shortcut_escape` 8519 | Stops season_flow automation first, then auto-continue chain, else `go_back`/`go_home` |
| Alt+Left/Right, Backspace | back/forward | |
| ? / Shift+? | cheat sheet | |
| C N L S M | `_shortcut_menu_key` 8565 | Only when `_current_screen == "main_menu"` |
| 1-9 | `_shortcut_navigate` | hub, roster, lines, team, inbox, standings, stats, trades, schedule |

### The hub (`HubPage`, 835-5960)
- Built once in `__init__` 932 (`_build_header/_build_hero/_build_first_tasks/_build_tiles/_build_strip/_build_panels/_build_ticker/_build_footer`). Hero click (1059) -> `main_window.on_continue()` if a career exists. Auto button (1115) -> `_on_auto_advance` 3172 (refuses with live blockers; GameManager has no `toggle_auto_advance`, so it always opens `season_flow`). Exit (1363) -> `_on_hub_exit` 3198 (save, confirm on failure, `QApplication.quit()`).
- `HubPage.refresh(game)` 3559 (note: takes `game`, unlike `BaseScreen.refresh()`): re-entrancy guard `_refreshing`; pre-career branch `_refresh_precareer`; stages standings -> header/strip -> next game/inbox/tile subs -> panels -> hero/first tasks/ticker -> layout fit. First paint shows `_refresh_show_loading(stage)` which calls `processEvents` (timers can fire mid-refresh). Per-refresh memo `_refresh_memo` caches `get_continue_state`, schedule parsing, inbox tiers (`_continue_blockers_memo` 3504, `_tier_counts_memo` 3542).
- `_refresh_hero_state` 3705 shows blocker count; `_refresh_first_tasks` 3830 offers Auto Best lines (`_delegate_auto_lines` 405, writes `team.lineup` directly), Continue, and per-blocker delegate buttons (3935 -> `delegate_blocker`).
- Tiles -> `_tile_click` 3764 (pending fantasy draft reroutes lines/practice to `fantasy_draft`). Customisation (paint, drag order, presets) persists in QSettings via `hub_theme` and `_save_widget_prefs` 2165.

### Continue: `MainWindow.on_continue` (7035) call chain
```
hero click / Space / auto-chain
 -> on_continue
    no career -> main_menu
    season_flow.is_background_sim_running() (only if that screen was ever built) -> info, return
    _continue_worker_in_flight -> info, return
    label, blockers = game.get_continue_state()          (game_manager.py:3622)
    blockers -> show_blockers(blockers) ; return
    create_fallback_save(game, "continue")               (sim_progress.py:305; full compressed save to saves/fallback/ on the UI thread, EVERY Continue)
    _continue_worker_in_flight = True
    run_threaded(self, "Simulating day...", _do_sim, on_done=_on_done)   (sim_progress.py:223)
       worker thread: game.simulate_day()                (game_manager.py:4349)  -> engine _ui_notify(...) -> _ui_notify_from_worker
       UI poll every 100 ms drains queue -> dlg.close() -> _on_done(cancelled, error)
    _poll_continue_abandon every 100 ms: if dialog X-closed and worker done -> clear latch, _refresh_after_continue(show_daily=False)
 _on_done: clear latch; error -> warning; cancelled -> drop pending results (NO refresh); else _refresh_after_continue()
 _refresh_after_continue (7187): _career_dirty=True; invalidate_name_index; refresh current screen (unwrapped) + hub;
     _flush_pending_daily_results -> DailyResultsDialog; maybe_prompt_season_wrapped(self); _maybe_auto_continue()
 _maybe_auto_continue (7252): settings simulation.auto_continue_non_game_days; stops on user game day (_user_game_today 7232), blockers, or 14-day cap; else QTimer.singleShot(50, on_continue)
```
- Cancel on the Continue dialog only sets `cancel_event`; `_do_sim` ignores it.
- `_notify_post_advance` (7479): while the Continue worker is in flight, only sets `_pending_daily_results` (no stacked modal); otherwise shows `DailyResultsDialog` immediately (gated by `simulation.always_show_daily_results`).

### Blockers (`show_blockers` 7745)
- Input: list of dicts from `get_continue_state()`: `id`, `title`, `detail`, optional `action_id`/`action_label`, legacy `action=(label, callable)`, `secondary_action=(label, callable)`, `message_id`, `auto_action`.
- `_dedupe_blockers` 7726 (by id+title+detail). Per card `_blocker_render_card` 7805: primary button via `_BLOCKER_SCREEN_MAP` 7708 (action_id or id -> screen; inbox blockers call `InboxScreen.open_message_by_id(mid)`); compliance/integrity blockers get "Save Career (for Report)"; legacy tuple callbacks fire guarded (`_blocker_fire_action`); unknown action_id logs and renders no button. Button label from `inbox._blocker_destination`.
- Delegate: every card gets `assistant_gm_delegate.plan_for(game, b)` button (disabled with reason when unavailable); `delegate_blocker` 7985 (confirm if `plan["confirm"]`, `run_delegate`, `_after_delegate` refresh, report with Undo) and `delegate_all_blockers` 8004 ("Delegate all N").
- After the dialog: `_blocker_maybe_open_recall_picker` 8158 -> `dialogs.recall_picker.maybe_open_recall_picker` (no-op unless the club can't dress 18+2).

### Engine -> UI: `_ui_notify`
- Engine calls `self._ui_notify(kind, *args)`; base is `pass` (`game_manager.py:2962`). MainWindow replaces the bound attribute (6013).
- `MainWindow._ui_notify` 7295: if not on the Qt UI thread -> `_ui_notify_from_worker` 7309: raise if `_ui_notify_wired` missing; create `_UiNotifyRequest` (5966, own `threading.Event`), `_ui_notify_signal.emit(request)`, block up to `_UI_NOTIFY_TIMEOUT_S = 300.0` (5993); timeout/error -> `None`. The UI-thread slot `_on_ui_notify_request` 7347 always sets `done`. Nested modal loops deliver queued signals, so worker notifies work while a modal is open.
- `_ui_notify_on_ui_thread` 7361 dispatches to `self._notify_<kind>`; unknown kind prints and returns None.
- Handlers (all on MainWindow): `info/warning/error/achievement` (7376-7391; `(msg,)` or `(title,msg)`), `contract_result` 7407 (`notify` = popup|inbox|quiet), `blockers` 7476, `post_advance` 7479, `continue_feedback` 7518 (override cursor), `open_screen` 7532, `open_fantasy_draft`, `open_trade_window`, `open_free_agency_window`, `update_views` 7547 (`self.refresh()` = hub only), `news_updated`, `inbox_notification_updated` (`_refresh_inbox_ui` 7459), `scouting_reports_updated` 7559, `ask_game_mode` 7571 (returns `"quick"|"watch"`), `ask_playoffs_mode` 7605 (True / False / `"defer"` on dismiss; False under automation), `mp_refresh/mp_host_ready_toggle/mp_state_synced` (-> update_views), `mp_draft_clock` (no-op), `mp_promote_to_host`, `mp_disconnected`, `mp_trade_offer`, `mp_ntc_request`, `mp_snapshot_failed`, `game_day_bundle` (returns False), `team_talk`, `prompts_enabled` (no-ops).
- The attribute is a hook stack (LIFO): GameManager base -> MainWindow dispatcher -> `MultiplayerScreen._install_notify_hook` overlay (`multiplayer.py:487`, queues worker-thread notifies through its own `_mp_notify_signal` 186) -> `season_flow._install_worker_notify_guard` (`season_flow.py:200`) while a season-flow or sim-to-date worker runs. The guard answers worker-thread notifies itself: `game_day_bundle`->False, `ask_game_mode`->"quick", `ask_playoffs_mode`->False, everything else->None (dropped). Its docstring still says the MainWindow marshal deadlocks; that was fixed, but the guard stays.

### Close and save
- `closeEvent` 6175: save geometry; if a career is loaded write `Continue_<Team_Name>.hm` via `save_manager.save_game(fname)` unless `_career_dirty` is False AND the file exists; failure -> confirm "Close anyway". `_career_dirty` is set only in `_refresh_after_continue` (7195) and `settings.py:877`; cleared by `save_game` (7004).
- `save_game` 6990 (Ctrl+S) -> `save_manager.save_game()` default name; warns with `_last_save_error`.
- Hub Exit -> `save_game` then `QApplication.quit()`.

### BaseScreen contract (`screens/base.py:1981`)
- `__init__(game, main_window, parent=None)`: stores `self.game`, `self.main_window`; `self._layout` (QVBoxLayout, `SCREEN_MARGINS` (14,8,14,8), `SCREEN_SPACING` 7); `_build_header()` (identity band: team colour bar, HOME button via `make_home_button`, `title.upper()`, record/date context, club chip); `_build_body()` (override; default = `empty_state_panels`); 1 s `_home_poll` QTimer (2008) toggling HOME visibility while visible.
- `refresh()` (2229): no-op base; override to rebuild from engine. Called by `show_screen` on every visit, by `_refresh_after_continue` for the current screen, by `_refresh_inbox_ui` for inbox.
- `showEvent` 2116: `_refresh_identity`; `_fit_tables` + `_name_controls` unless `main_window._navigating`; optional `_apply_scale_heights` hook (also called by `apply_ui_scale` 6846).
- `resizeEvent` 2135 refits when width changes >= 8 px. `_fit_tables` 2179 rewrites column widths unless table has `_keep_stretch` / `_density_fitted` or >=2 stretch columns.
- `_mp_route(action, params, team=None)` 2233: returns False when `mp_client` is None or `mp_host` is set; fills `team_id` with the user team name; `client.send_action(action, params)`; returns True; RAISES on send failure (caller must catch and show). Differs from `mp_routes._mp_route` (root, line 43): that one takes `app`, handles spectator (`_mp_spectator`), catches send errors (shows a Tk messagebox that does not exist in the bundle, so silent) and returns True, supports `on_sent`, and does not check `mp_host`.
- `navigate_to(name)` 2255 -> `main_window.show_screen`.
- Module helpers screens reuse: `_gm(game)` 1353, `user_team(game)` 1357, `_ovr(p)` 1362 (exact 100-scale OVR, not fog-safe), `left_click(fn)` 91 (left-button-only mousePress handler), `clear_layout(layout)` 106 (detach + deleteLater recursively; use it, never bare deleteLater loops), `dispose_widget` 136, `clear_tab_pages` 156, `SortItem(text, sort_key)` 169, `scaled(px)` 207, `make_section_header` 219, `make_caption` 232, `make_button(text, kind)` 245 (kinds primary/chip/danger/link/secondary -> objectNames), `designed_empty_state` 275, `make_home_button` 380, `apply_table_density` 413, `player_pos` 449, `distribute_column_widths` 494, `apply_table_layout` 595, `PillDelegate` 618 (reads `Qt.UserRole+2/+3` bg/fg), `decorate_player_row` 651, `make_table` 685, `team_accent` 702, `ovr_pill` 733, `avatar_icon` 775, `pos_pill` 856, `form_text` 897, `morale_text` 920, `health_text` 937, `pot_text(p, team)` 951, `player_row_widget` 960, `draft_people_row` 1044, `people_dict` 1120, `add_people_item` 1158, `team_icon` 1192, `fill_people_table` 1238, `section_header_row` 1311, `cross_link_row` 1330, `make_panel(title, rows)` 1396 (rows `(left,right[,target])`; player/team targets clickable via `_open_panel_target` 1381), `make_tiles` 1455, `soul_hero` 1484, `people_panel` 1497, `bar_panel` 1522, `empty_state_panels` 1940 / `context_panels` 1922.

### How a screen binds to the engine
- Read: directly from `self.game` (GameManager): `league.teams`, `league.schedule` (dict NHL games, tuple events), `game_results`, `user_team`, `current_date`, `all_players`, `free_agents`, `inbox`, plus engine module functions imported inside the screen (often lazily inside methods, often wrapped in `safe_call(lambda: ..., default, context="screen/what")`).
- Write: call GameManager methods or engine module functions, or (too often) assign fields on `Team` / `Player` directly. There is no undo, no dirty flag, no lock.
- Refresh: after a write, screens call `self.refresh()` themselves and sometimes `main_window.refresh()` (hub) or `main_window.invalidate_name_index()` (after player moves; the name index otherwise lives 30 s, `name_actions.py:96`).
- Signals: the engine never emits Qt signals. Qt signals are only UI-internal (`PlayerTable.player_clicked`, `CalendarScreen.day_clicked`, contracts/free_agents negotiation signals, launcher/update worker signals, the two `_notify` marshal signals).

### Threading
| Work | Thread | Start site | Guard |
|---|---|---|---|
| Continue day sim | worker (`run_threaded`) | `main_window.py:7150` | `_continue_worker_in_flight` latch, modal progress dialog, abandon watchdog |
| Season Flow automation day | worker thread "season-flow-day" | `season_flow.py:894` | `_day_worker_in_flight`, `_sim_in_progress`, non-modal overlay, notify guard, `bulk_simming` |
| Season Flow Skip N days | worker (`run_threaded` -> `run_bulk_advance` 113) | `season_flow.py:1251` | `_quick_dlg`, notify guard |
| Sim to date | worker (`run_threaded` -> `run_sim_to_date`) | `sim_to_date.py:757` | `main_window._sim_to_date_running`, notify guard, watchdog 767 |
| Watch game + `_finish_sim` (records result) | daemon "puck-watch-sim" | `watch.py:818` | `_watch_lock` for the module `_watch` dict only |
| Save / load from Save screen | worker, UI pumps `processEvents` | `save.py:619` `_busy` | only the clicked button disabled |
| New-career generation / first save | worker, UI pumps `processEvents` | `setup.py:234` `_run_off_ui_thread` | full-screen overlay |
| MP host snapshot (`state_provider_blob`) | net_host thread | `multiplayer.py:599` provider | engine `snapshot_busy` |
| MP event handling (`_handle_host_event`/`_handle_client_event`) | UI thread, 250 ms pump | `multiplayer.py:333`, `_pump_mp_events` 884 | none |
| Async MP pump | UI thread 1.5 s timer | `async_mp.py:285` | none |
| Update check / download / launcher install | daemon threads, results via Qt signals | `update_dialog.py:304/319/395`, `launcher_app.py:640/672`, `screens/launcher.py:262` | network/disk only |

Rules:
- Worker code touches only engine objects, never widgets. Results return by `queue.Queue` polled with `QTimer.singleShot` on the UI thread (run_threaded pattern), by Qt signal with QueuedConnection, or by `_ui_notify` (which blocks the worker until the UI answers).
- `QTimer.singleShot` from a worker thread never fires (no event loop there). Never use it off the UI thread.
- Widgets, modals, `show_screen`, `refresh()` run on the UI thread only.
- No lock protects the league. Anything that pumps events (`processEvents` in `_busy`, `_run_off_ui_thread`, `SimProgressDialog.update`, `HubPage._refresh_show_loading`, `_relayout_panels`) lets shortcuts, timers and the MP pump run against state a worker is changing.
- Only one day sim at a time: `on_continue` checks its own latch and `season_flow.is_background_sim_running()` (which also covers `_sim_to_date_running`, but only if the season_flow screen exists). Nothing checks Watch's thread, Save's `_busy`, or Schedule's synchronous Quick Sim.

### Dialogs and automation bypass
- Every modal goes through `native_ui/dialogs/modal.py` (only raw calls left: `crash_dialog.py:152`, `main_window.py:3013` customize dialog, `app.exec()`). `PUCK_DYNASTY_NO_MODAL=1` -> `automation_bypass()` True: information/warning/critical return Ok, `question` returns No, `exec_dialog` returns Rejected, `get_*` return cancelled, and `run_threaded` runs the worker synchronously (`sim_progress.py:244`).
- `_suspend_progress_dialogs` (33) hides a visible modal `SimProgressDialog` while another modal execs, then restores it if the worker is still running.
- `DialogClampFilter` (181) is installed app-wide: every QDialog Show/Resize is clamped to 92% of the screen, long labels get word wrap.
- `SimProgressDialog` (52): indeterminate until a real `update(fraction)`; `update()` pumps `processEvents` for synchronous callers; `_closed` flag used by watchdogs.

### Player tables and context menus
- `PlayerTable` (19): columns name/pos/archetype/age/OVR/POT/form/morale/health/cap; OVR = `scouting_profiles.belief_overall_fail_closed(p, team=_perceiver())` (225), POT = `pot_text(p, team=...)`; player object stored on column 0 item at `Qt.UserRole + 1`; double-click emits `player_clicked(player)`; right-click builds `EntityContextMenu.player_menu` with `is_user_team` if in roster/ahl_roster. `set_main_window(mw)` is required for both the context menu and the perceiver. `self._players` is in insertion order, not display order; use the `UserRole+1` item.
- `EntityContextMenu.player_menu` (138): View Profile, Scout Player, Physio Report, Add to Shortlist, Compare, Recently viewed, Assign Training Focus (runs `PracticeEngine.execute_practice` immediately, shown for every player), View Development History, Propose Trade, Analyze Trade Value; user-team only: Edit Lines, Add to Trade Block, Sign Extension, IR/LTIR place or activate, Place on Waivers. None of these route MP.
- `NameActionFilter` (name_actions.py:35), app-wide: for any QTableWidget/QListWidget without `Qt.CustomContextMenu`, right-click/double-click resolves the row to a player or team (UserRole payloads, exact text, longest contained name) and offers View Profile / View Team / Open in Trade Center / Trade Block. Double-click opening is skipped on screens in `_NO_DBLCLICK_SCREENS` (27). Index rebuilt every 30 s or on `invalidate()`.

### Theme
- `TOKENS` (theme.py:16) is the colour vocabulary; `TYPE` caption 11 / small 12 / body 13 / subtitle 15 / title 17 / display 24; `SPACE`, `RADIUS`, `TABLE_ROW_H=22`.
- `style_text(widget, tone, size, weight, italic, extra)` (116) is the label styling call; semantic tones `good/danger/warn` resolve through `palette.semantic` (colourblind-aware); memoised and skips identical re-sets.
- Global QSS `THEME_QSS` (159) keyed by objectName: `primary-btn`, `chip-btn`, `danger-btn`, `link-btn`, `section-header`, `section-subheader`, `muted-note`, `panel-title`, `panel-row`, `identity-band`, `identity-context`, `blocker-card/title/detail`, `dialog-title`, `nav-btn`, `tile-*`. `theme_qss(scale)` (537) scales font-size and padding, swaps semantic red/green in colourblind mode; applied by MainWindow at boot and by `apply_ui_scale`.
- `palette.colour_vision_mode()` reads `settings.json ui_preferences.colour_vision` with mtime cache; `rating_color(v)`: <60 bad, 60-74 ok (white), 75-84 good, 85+ gold.
- Club colours: `team_colors.colors(name)` -> `{primary, secondary, abbr, ...}`. Hub themes: `hub_theme.py` + `HubPage._apply_hub_theme` 1427.

### Updater (in-game) and launcher (separate process)
- In game: `schedule_update_check(app, 4000)` (update_dialog.py:347; skipped if `PD_NO_UPDATE_CHECK`). Reads and deletes the helper's marker `.update-result.json` (`updater.take_update_marker`) to show "done"/"failed" first; else a daemon thread runs `updater.check_for_update()` (GitHub `releases/latest` of `calebgilbert98-jpg/HOCKEY-MANAGER`; version from tag; `update.json` may only add sha256/size/commit; payload = asset ending `-update.zip`). `UpdateFlow` (257): download + verify + `stage_payload` on a thread, then `updater.launch_helper(stage, install_dir())` copies the install (minus `PRESERVE`) to a temp dir and runs `<helper exe> --apply-update <stage> <target> <pid>`, then `QApplication.quit()` after 900 ms (MainWindow.closeEvent still runs, so close-save happens).
- Helper (`updater.cli` 537 -> `apply_update` 492): waits for the game PID, `_swap` (263) with rescue of user data and `.rollback`, writes the marker, relaunches; failure writes a "failed" marker and relaunches the old version. `--rollback` restores `.rollback`.
- Launcher app: `LauncherWindow` (launcher_app.py:158) state machine `launcher_core.LauncherState` (not_installed / installing / installed / update_ready / updating / error); install = `download_payload` (resumable, pausable `DownloadControl`) -> `install_payload` (sha check) -> shortcuts + uninstall registry entry; Play = `Popen([exe, "--game"])`. `screens/launcher.py` ("Updates & Community" screen inside the game) shows patch notes (`launcher_content.parse_changelog` of `CHANGELOG.md`) and an update check.

### Sim to date (`sim_to_date.py`)
- Entry: `CalendarScreen._open_sim_to_date` (calendar.py:1013) and Season Flow buttons (season_flow.py:545). `open_sim_to_date` 604 -> picker dialog -> `run_sim_to_date_flow(parent, game, main_window, target, mode)` 629.
- Flow: refuse if `_sim_to_date_running` or season_flow busy; set `_sim_to_date_running`; fallback save; `_segment` 707 installs the notify guard and `run_threaded(_worker)`; `_worker` runs `run_sim_to_date` 316: `with bulk_simming(game)`, loop up to days+60: stop at target/cancel; `get_continue_state` blockers -> prompt mode returns `paused_blockers`, assistant mode `resolve_blockers_as_assistant` 230 (auto_action / secondary_action callbacks, `_assistant_inbox_decision` 129 through `apply_*_decision` routes); `game.simulate_day()`; stall detection (48 days without date change).
- `_after_segment` 798: prompt mode -> `main_window.show_blockers(paused)`; if cleared and target not reached -> next segment; else `_finish` 672: clear running flag, store `_sim_to_date_pending = (target, mode, decisions)` for Resume, refresh hub + season_flow, summary dialog.

## Screen table

MP column: **RO** read-only; **BS** writes routed with `BaseScreen._mp_route`; **SA** screen calls `mp_client.send_action` itself; **ENG** the GameManager method it calls routes internally via `mp_routes._mp_route` (`call_up_to_nhl` game_manager.py:2892, `accept_contract_counter` 3250, `apply_arbitration_walkaway_decision` 3370, `apply_buyout_decision` 3410, `apply_offer_sheet_match_decision` 3477, `apply_offer_sheet_trade_alt_decision` 3507, `apply_rfa_qualifying_decision` 3535, `apply_staff_renewal_decision` 3562, inbox pressers/team talk `game_manager_inbox.py:206/352`); **NO** writes are local only (on an MP client they change a snapshot the next STATE_SYNC overwrites). No screen calls `mp_routes._mp_route` directly.

| Screen key | File | Lines | Shows | Reads (main engine calls) | Writes | MP |
|---|---|---|---|---|---|---|
| main_menu | main_menu.py | 459 | Landing: Continue card, New/Load/Settings/MP, club chips | `gm.user_team`, `current_date` | navigation only (`open_setup_with_team`) | RO |
| setup | setup.py | 2612 | New-career wizard, universe packs, options, MP tab, generation overlay | `new_game_config.preview_team_names`, `universe_packs`, `sim_detail_levels` | `gm.setup_new_game`, `set_user_team`, `apply_startup_settings`, `apply_all_game_settings`, `apply_pack_to_game`, `new_game_config.fast_forward_to_start_date`, `roster_limits.ensure_all_teams_lines`, `gm.gm_name/gm_profile`, first save `{Team}_career.hm` off-thread | pre-career; creates MP host/client |
| launcher | launcher.py | 282 | Updates & Community: patch notes, update check | `launcher_content`, `updater.check_for_update` (thread) | none | RO |
| multiplayer | multiplayer.py | 1250 | LAN host/join, lobby, pairing code, ready, host rulings, draft/trade/NTC answer dialogs | `host_rulings.audit_league_compliance` | `game.mp_host/mp_client`, `_mp_host_ready`, `game._ui_notify` hook, `host_rulings.record_ruling`, `gm._mp_answer_*`, `_mp_promote_to_host`, `start_interactive_fantasy_draft` | owns MP, pumps events 250 ms |
| roster | roster.py | 2146 | NHL / AHL / Prospects / Depth Chart / Salary Cap | `roster_limits`, `form_rating`, `cap_breakdown`, `waiver_logic.is_waiver_eligible`, `ir_system` | bulk `team.remove_player/add_player` (AHL, junior, call up), `player.jersey_number`, `playing_where`, `ahl_system.stamp_ahl_assignment`, waivers `_place_on_waivers`, `ensure_team_lines_populated` | NO |
| player | player_profile.py | 2526 | 7-tab player profile | `belief_overall_fail_closed`, `displayed_attribute`, `advanced_metrics`, `reputation_system`, `condition_ui`, `prospect_development`, `rfa_system` | `p.jersey_number` | NO |
| lines | lines.py | 2374 | 9-tab lines editor | `ir_system`, `position_training.get_familiarity`, `roster_limits`, `lineup_source` | `team.lineup`, `_lines_cleared_by_gm`; `refresh` runs `ensure_all_teams_lines` for every club (2060) | NO (`set_lines` exists) |
| practice_center | practice_center.py | 539 | Drills, Coach Runs Practice, schedule | `coach_practice.practice_breakdown`, `condition_ui` | `practice_engine.execute_practice`, `auto_resolve.auto_run_practice`, `add_news` | NO |
| camp | camp.py | 776 | Training camp timeline, ratings, scrimmages | `training_camp.get_camp_table`, `is_camp_day` | none | RO |
| captains | captains.py | 401 | C/A pickers + candidates | roster leadership | `p.captaincy`, `gm._persist_captaincy_pick` (354), `gm._captaincy_choice_pending`, `team._captaincy_auto_assigned` | NO (`set_captaincy` exists) |
| staff | staff.py | 2187 | Coaches & management; negotiate, release, reassign, rival | `assistant_coaches`, `reputation_system.gm_persona` | `Staff.negotiate_contract`, `staff.salary/contract_years/role`, `process_staff_severance`, `headlines.deliver`, `reputation_system.declare_rivalry` | NO |
| staff_detail | staff_detail.py | 1187 | One staff member profile | `coach_records`, `accolades`, `analytics_scouting`, `staff_market_ask` | `staff.negotiate_contract` | NO |
| contracts | contracts.py | 2240 | Contracts by cap hit, extensions, negotiation modal, clauses, ELC, auto-negotiate | `salary_cap_system`, `trade_engine.clause_*`, `transaction_windows.check_window`, `get_live_cap` | `gm.handle_contract_offer`, `handle_elc_offer`, `accept_contract_counter`, `send_email_to_user`, staged `player.offered_*`, `game._web_negotiations` | ENG for counter accept; rest NO |
| morale | morale.py | 2734 | Dressing room 6 tabs, GM actions, talk, rivalries, coach carousel | `reputation_system.*`, `media_engine.gm_public_backing`, `coach_role_requests` | `reputation_system.advise_coach/unfeature_player/set_line_control/apply_bag_skate/...`, `declare/renounce_rivalry_for_gm`, `coach_role_requests.request_role`, `dressing_room.fire_coach/hire_coach/give_talk` | SA (`_mp_send`: advise_coach, unfeature_player, set_line_control, declare/renounce_rivalry, team_event); falls to local on send failure; hire/fire/talk/role NO |
| development | development.py | 1747 | Programs, per-player practice, positional training, offseason | `development_authority.ledger_summary`, `form_rating.game_ratings`, `position_training` | `gm.training_programs`, `practice_engine`, `position_training.train_position`, `player.position_training_target`, `offseason_programs.assign/clear` | BS for `set_offseason_program` only (1191, 1223) |
| tactics | tactics.py | 2081 | Systems/modules, identity presets, take-over, practice plan | `tactics.*`, `reputation_system.coach_style` | `tactics.set_team_system`, `apply_identity_preset`, `save_preferred_tactics`, `reputation_system.take_over/hand_back/enforce/suggest_tactics`, `team.dressing_room` | NO (`set_tactics` exists) |
| season_goals | season_goals.py | 450 | Preseason per-player goals | `season_goals.get_season_goal/goal_progress` | `season_goals.set_season_goal/clear_season_goal` | BS (214, 429) |
| offseason_programs | offseason_programs.py | 263 | Summer focuses | `offseason_programs.get/is_offseason` | `assign_offseason_program` (no `on_date`), `clear_offseason_program` | BS (219, 247) |
| jersey_numbers | jersey_numbers.py | 253 | Reassign numbers | `immortality.retired_numbers/number_selectable` | `p.jersey_number`, `jersey_number_since` | NO |
| gm_options | gm_options.py | 701 | Commissioner/era, expansion, relocation, exec tools | `revolutionary_systems.commissioner_settings`, `expansion_live.nhl_teams` | `apply_commissioner`, `save_cap`, era fields, `expansion_live.run_expansion/relocate_live`, `handle_contract_offer`, `inbox.add_message` | commissioner refused on clients (422); rest NO |
| gm_relationships | gm_relationships.py | 362 | 31 rival GMs | `reputation_system._team_gm_staff` | none | RO |
| decision_journal | decision_journal.py | 575 | Decision log + audit + homegrown | `decision_journal.entries/audit_entry/homegrown` | `ensure_backfill` | NO (benign) |
| trades | trades.py | 2739 | Trade builder, open negotiations | `trade_engine`, `trade_negotiation.get_negotiation/asset_summary`, `cap_space`, `check_window` | `trade_negotiation.send_offer/send_counter/accept/decline_negotiation`, `apply_retention_dry_run` | SA `propose_trade` for human partners only (2313) |
| free_agents | free_agents.py | 1976 | FA players, staff market, market overview | `market_value`, `salary_cap_system` pricing, `staff_market`, belief OVR | contracts offer path -> `handle_contract_offer`; `gm.sign_free_agent_staff`; `assistant_coaches.on_assistant_hired`; `tactics.install_coach_systems` | NO |
| waivers | waivers.py | 815 | Wire, claim priority, your waivable players | `waiver_logic.*`, `exploit_rulings_pd21` | `player.user_claim_pending`, `_place_on_waivers` (343: `on_waivers`, `waiver_days`, roster lists), `stamp_ahl_assignment`, `add_news` | SA `claim_waivers` only (269) |
| offer_sheets | offer_sheets.py | 873 | Present offer sheet to rival RFA | `rfa_system`, `player_decision.contract_appeal`, `cap_breakdown` | `rfa_system.execute_offer_sheet`, `apply_offer_sheet_matched` | NO |
| trade_block | trade_block.py | 1533 | Your block, AI interest, others' blocks, shop | `trade_market.get_market/_find_bidders`, `calculate_player_value` | `team.trade_block`, `trade_market.add_target/_sync_user_block`, `trade_engine.shop_player/accept_best_shop_offer`, `gm.process_trade_block_offers`, `_gm._shop_cache` | NO |
| deadline | deadline.py | 1537 | Deadline center, clock, stance, market, rumors | `get_deadline_manager`, `media_rumors`, `trade_market.get_trade_blocks/refresh_trade_blocks` | `trade_negotiation.send_offer`, `user.trade_block`, `list_piece`, `league._web_deadline_stance`, `mgr.start_clock/advance_clock` | NO |
| standings | standings.py | 1092 | Standings, team analytics, playoff picture, SOS | `league.teams`, `game_results`, `season_special_teams_aggregate`, `engine_contract.rw_row_from_results` | none | RO |
| stats | stats.py | 2205 | Leaders, AHL, franchise/NHL records, record chase | `advanced_metrics`, `awards_race`, `ahl_system.top_*` | none | RO |
| schedule | schedule.py | 1384 | Season schedule with actions | `league.schedule`, `game_results`, `headlines` | Quick: `game.simulate_day()` on the UI thread (1352); Sim missed game `_sim_missed_game` 394 (`GameSim` + record); `add_news` | NO |
| playoffs | playoffs.py | 1014 | Bracket | `gm.playoff_bracket` | `is_projection` flag on a bracket copy | RO |
| draft | draft.py | 3915 | Entry draft war room, clock, trade calls | `draft_night`, `draft_day_trades`, `draft_stories`, `scouting.consensus_range` | picks (`record_pick`, `team.prospects`), `trade_engine.execute_trade`, `gm.trade_history`, `league.draft_day_deals`, `game._native_ddt_*`, `entry_draft_queue_ids` | NO |
| draft_central | draft_central.py | 590 | Draft day hub | `gm.user_team`, `current_date` | none | RO |
| draft_recap | draft_recap.py | 470 | Round-by-round recaps | `draft_recap.get/list_draft_recaps` | none | RO |
| lottery | lottery.py | 357 | Staged lottery reveal | `gm.lottery_results`, `_pending_lottery_reveal` | none | RO |
| history | history.py | 768 | Champions, awards, leaders, HOF, reviews | `LeagueHistory.career_leaders`, `advanced_metrics` | none | RO |
| season_summary | season_summary.py | 782 | Awards, leaders, team review | `awards_race.*_race` | none | RO |
| season_wrapped | season_wrapped.py | 1809 | End-of-season cards | season archives, `fan_sentiment`, `playoff_system.team_abbr` | `main_window._wrapped_prompt_open` | RO |
| awards_ceremony | awards_ceremony.py | 616 | Awards night reveal | `awards_race` (recomputed) | none | RO |
| ahl | ahl.py | 1108 | AHL hub 5 tabs (class `AhIScreen`) | `ahl_league.get_ahl_*`, `ahl_system` | none | RO |
| calendar | calendar.py | 1235 | Month grid, day panel, Sim to Date | `league.schedule`, `immortality.ceremony_schedule_for`, `trade_deadline_date` | via `sim_to_date` | NO |
| team | team.py | 629 | Any club overview | `league.teams`, standings, `cap_breakdown` | none | RO |
| team_analytics | team_analytics.py | 898 | Redirected to Analytics Team tab | special-teams aggregate | none | RO |
| inbox | inbox.py | 3084 | Inbox, views, reader, decision buttons | `workflow_inbox.*`, `get_continue_state`, `assistant_gm_delegate.plan_for` | `gm.apply_*_decision`, `_answer_bundle_*`, `_answer/_auto_postmatch_presser`, `accept_contract_counter`, `trade_negotiation.accept/decline_negotiation`, `media_engine.resolve_fine_appeal`, message flags, `inbox.delete_message`, `_persist_views` | ENG for decisions/pressers; trade accept/decline and flags NO |
| news | news.py | 1444 | Wire, journalists, narratives, fines, fan buzz | `media_engine`, `fan_sentiment`, `fan_narratives`, `reputation_system.fan_favourite_score` | none | RO |
| finances | finances.py (+ club_finances_tab.py 471) | 1478 | Cap dashboard, projections, buyout calc, Club Finances tab | `cap_breakdown`, `salary_floor_for_team`, `buyout_schedule`, `club_finances.*` | `buyout_window.execute_buyout` (1400), `handle_contract_offer`, `club_finances.set_pricing` | NO |
| settings | settings.py | 1042 | Schema-driven settings | `settings.json` via `settings_store` | `settings.json`, `gm.sim_detail` (873), `main_window._career_dirty` | local prefs |
| save | save.py | 1047 | Save/load, quick slots, autosave config, import/export | `cached_save_metadata` | `save_manager.save_game/load_game` off-thread (`_busy` 619), `set_autosave_config` | n/a |
| watch | watch.py | 4615 | Live game viewer (Qt rink) | `SpatialHockeySim`, `tactics`, `momentum.read_momentum` | sim on thread + `_finish_sim` records the result; `tactics.set_team_system`, reputation take-over/suggest | NO |
| replay | replay.py | 1580 | Completed-game replay + box score | `game_results`, `schedule` | none | RO |
| recall_picker | recall_picker.py | 419 | Cover a dressed-lineup shortfall from the farm | `roster_limits.recall_candidates/lineup_shortfall` | `gm.call_up_to_nhl`, `ensure_dressed_lineup_auto` | ENG |
| compare | compare.py | 1176 | Compare 2-4 players | `displayed_overall`, `form_rating` | none | RO |
| coach_checkin | coach_checkin.py | 880 | Quarterly coach conversation | `coach_checkins` | `coach.gm_trust`, `team.checkin_draft`, `complete_checkin` | NO (`coach_checkin` action exists) |
| manager | manager.py | 2267 | GM hub: board, goals, analytics, relations, press | `manager_career`, `reputation_system`, `season_goals.goal_progress` | `board.set_expectation` (482), `apply_press_board_effect`, `p.morale`, `fan_sentiment.nudge_fan_sentiment`, `chat_with_player` | NO |
| fa_frenzy | fa_frenzy.py | 326 | FA frenzy hub | `free_agents._frenzy_data` | deep-links `FreeAgentsScreen.set_offer_player` | NO (via FA) |
| fantasy_draft | fantasy_draft.py | 3553 | Fantasy snake draft | `league.fantasy_draft_manager` | `mgr.make_pick/make_ai_pick/undo_last_user_pick/queue_*`, `assign_drafted_player`, `normalize_post_draft_rosters`, `enforce_salary_floor`, captaincy fields, `inbox.add_message`, `on_fantasy_draft_complete` | NO |
| scouting | scouting.py (+ scout_synthesis_tab.py 512) | 2151 | Assignments, profiles, reports, consensus | `scouting_profiles`, `trade_market.get_unified_targets`, `scout_synthesis` | `game.scouting_assignments`, `scouting.set_scout_region`, custom profiles, `refresh_scout_suggestions` | NO |
| season_flow | season_flow.py | 1430 | Auto-advance control panel, Skip N days | `automated_season_flow` | `simulate_day` (worker), `run_bulk_advance`, `_bulk_simming`, notify guard, automation settings | NO |
| season_meeting | season_meeting.py (+ helpers 941) | 972 | Preseason coach meeting | `coach_season_meeting.is_meeting_pending` | `store_mandate`, `apply_trust_delta`, `team.season_mandate/season_meeting_pending` | NO |
| contract_negotiation | contract_negotiation.py | 871 | Dedicated negotiation | `cap_breakdown`, `elc_max_annual_comp`, `get_live_cap` | `handle_contract_offer`, `handle_elc_offer`, `negotiate_contract`, `offered_*` | NO |
| dressing_room | dressing_room.py | 225 | Team talk, groups, feed | `dressing_room` (wrong names) | `give_talk` (wrong signature) | NO |
| media_center | media_center.py | 1182 | Press events, journalists | `media_engine`, `media_system.MediaSystem` | `gm.media_system`, `run_press_cascade`, `handle_media_response`, `event.completed/response`, `journalist.relationship` | NO |
| records | records.py | 51 | Dead: `show_screen` redirects to stats | — | — | — |
| shortlist | shortlist.py | 433 | Shortlist | `trade_market.league_shortlist_key` | `mgr.add_player`, `save_shortlist` | NO |
| shot_chart_viewer | shot_chart_viewer.py | 457 | Shot charts | `shot_charts.ShotChartStore` | creates `game.shot_chart_store` | RO |
| analytics | analytics.py (+ tactical_report_tab.py 329) | 1183 | Player hub + Team tab | `definitions_ledger.entry_breakdown`, `game_results` | none | RO |
| systems_clutch / _circumstance / _discipline / _rivalry / _deployment / _condition | systems_*.py (+ systems_common.py 160) | 186/100/147/172/242/170 | Read-only explainers | `team_clutch`, `physicality`, `reputation_system`, `deployment_policy`, `condition_system` | none | RO |
| almanac | almanac.py (+ depth_common.py 158) | 529 | Season-by-season record | `league_history.career_totals` | may create `gm.league_history` | RO |
| onboarding | onboarding.py | 331 | Getting started checklist | `get_continue_state` | none | RO |
| player_editor | player_editor.py | 236 | CSV roster import (new career only) | `csv_roster_importer.validate_csv_files` | `import_league_from_csv`, `attach_imported_league` | pre-career |
| async_mp | async_mp.py | 527 | Async MP league rounds | `revolutionary_systems.async_mp_state` | `save_async_mp_state`, `AsyncHostSession`, `apply_resolution` (raw list moves), installs `game._handle_*_event` | NO |

Helper modules (not registered, listed in `SCREEN_HELPERS`, `tests/test_struct3_laneD_architecture.py:85`): base, depth_common, fog_display, season_meeting_helpers, systems_common, spice, club_finances_tab, universe_packs, scout_synthesis_tab, availability_rows, lineup_source, tactical_report_tab.

## State

| Object / field | Defined | Written by | Saved? |
|---|---|---|---|
| `MainWindow._screens`, `_screen_classes`, `_nav_history`, `_nav_pos`, `_current_screen` | main_window.py | navigation | transient |
| `MainWindow._career_dirty` | 6068/6121 | `_refresh_after_continue`, settings.py:877, cleared by `save_game` | transient (gates close-save) |
| `_continue_worker_in_flight`, `_pending_daily_results`, `_auto_chain_left/_active` | main_window.py | Continue | transient |
| `_sim_to_date_running`, `_sim_to_date_pending` | set by sim_to_date.py:662 | sim_to_date | transient (Resume lost on restart) |
| `_season_flow_automation` | season_flow.py:577 | SeasonFlowScreen | transient |
| `game._ui_notify`, `game.show_screen` | MainWindow.__init__ | hooks | instance attrs on GM, not serialized |
| `game._bulk_simming`, `_sf_notify_guard_*` | season_flow.py | guards | transient |
| `game.mp_host`, `mp_client`, `_mp_host_ready` | multiplayer.py:646/702 | MP screen | transient |
| `game._native_ddt_*`, `_native_draft_counter`, `game._web_negotiations`, `league._web_deadline_stance`, `_gm._shop_cache` | screens | screens | check `save_load_system._serialize_*` before relying on them; treat as transient |
| `team.lineup`, `trade_block`, `captaincy`, `checkin_draft`, `season_mandate`, player `jersey_number`, `offered_*`, `position_training_target`, `user_claim_pending` | game_classes | screens directly | saved only if `_serialize_team` / player serializer whitelists them |
| Window geometry, hub theme/layout, onboarding seen | `QSettings("PuckDynasty", ...)` | main_window, hub_theme, onboarding_overlay | QSettings (registry), never in the save |
| UI prefs (scale, colour vision, auto-continue, daily results, window memory) | `settings.json` (`user_paths.settings_path()`) | settings.py `set_setting` 426 | file |
| Fallback saves | `saves/fallback/fallback_<ctx>_<stamp>.hm` | `create_fallback_save` | file |
| Continue save | `saves/Continue_<Team_Name>.hm` | closeEvent | file |

## Extension points

### Add a new screen (recipe)
1. Create `native_ui/screens/<name>.py`: `class FooScreen(BaseScreen)`, `title = "Foo"`; build widgets in `_build_body(self)` (call nothing heavy there; `refresh()` will run right after construction); implement `refresh(self)` to clear and rebuild from `self.game` using `clear_layout`; resolve the club with `user_team(self.game)` and gm with `_gm(self.game)`.
2. Reads that involve other clubs' players: use `scouting_profiles.belief_overall_fail_closed(p, team=user_team(game))` / `displayed_attribute`, never `_ovr`, `overall_rating()` or `potential`. Pass `ovr_override` to `people_dict` / `make_panel` rows.
3. Writes: for each state change, first `if self._mp_route("<action>", params): show "sent to host"; return` inside `try/except` (BaseScreen._mp_route raises on send failure). The action must be in `multiplayer/protocol.py:SUPPORTED_ACTIONS` (219) and handled by `GameManager._apply_management_action` -> `_mp_*` in `game_manager_mp.py` (chapter on MP). Check human ownership with `game_classes.is_human_managed(team)`, not `is_user_team`.
4. After a write: `self.refresh()`, `self.main_window.invalidate_name_index()` if players moved, set `self.main_window._career_dirty = True` (otherwise closing may not save it).
5. Register: add `"foo": ("native_ui.screens.foo", "FooScreen")` to the right group dict in `MainWindow._register_all_screens` (main_window.py:6319), add the static import to `_pyinstaller_screen_imports` (6235), add to `_SCREEN_SECTION` (6473) and optionally `_SCREEN_LABELS` (6508).
6. Reachability: add `mi(<menu>, "Foo", lambda _c=False: self.show_screen("foo"))` in `_setup_menu_nav` (8277). Alternative: one row in `depth_registration._DEPTH` (registers class, section and menu item in one place).
7. Pre-career screens: add the name to `_PRE_CAREER_SCREENS` (8241) and its menu label to `_PRE_CAREER_LABELS` (8232).
8. If double-click means something on your tables, add the key to `widgets/name_actions._NO_DBLCLICK_SCREENS`, or set `Qt.CustomContextMenu` to own the menu.
9. New engine modules imported by the screen must be in `puck_dynasty_native.spec` (engine allowlist; `tests/test_r18_bundle_hygiene.py` and `test_struct3_laneD_architecture.py::test_closure_equals_allowlist` check it). A helper module not registered as a screen must be added to `SCREEN_HELPERS`.
10. Tests: `tests/test_struct3_laneD_architecture.py` (registry + reachability) must pass; add a behaviour test (real Qt offscreen, `QT_QPA_PLATFORM=offscreen` set in `tests/conftest.py`, or qtstub for pure logic).

### Add a new `_ui_notify` kind
Engine: `self._ui_notify("my_kind", ...)`. UI: add `def _notify_my_kind(self, *args, **kwargs)` on MainWindow. If it returns a value the engine waits for, it must also be answered by `season_flow._install_worker_notify_guard._guard` (season_flow.py:229) for background sims, and by `PUCK_DYNASTY_NO_MODAL` paths. Never show a modal from the handler while the Continue worker is in flight unless you accept the stacked-modal behaviour (see `_notify_post_advance` queueing).

### Add a new blocker action
Engine blocker dict gets `action_id`; add `action_id -> screen` to `_BLOCKER_SCREEN_MAP` (7708) and a destination label in `inbox._blocker_destination`. For delegation, extend `assistant_gm_delegate.plan_for/run_delegate` and keep `sim_to_date.resolve_blockers_as_assistant` in step.

### Add a setting read by the UI
Add the field to settings.py's schema, read with `settings.get_setting(tab, key, default)` (415). If `settings_store.default_settings` does not know the key, add it there or to the raw overlay in `_read_settings` (228), and make `set_setting` preserve it.

### Add a modal
Use `native_ui.dialogs.modal` (`information/warning/critical/question/confirm/exec_dialog/get_*`). Long work: `run_threaded(parent, title, worker, on_done)` with a worker that touches no widgets, plus an X-close watchdog if `on_done` must run.

## Invariants and rules
- One live `GameManager` for the process; screens never cache `league` or `team` across refreshes (load replaces them).
- Only the UI thread touches widgets; only one day-advance at a time (`_continue_worker_in_flight`, `is_background_sim_running`).
- Every modal through `modal.py` so automation bypass works; question defaults to No.
- Every registered screen reachable through a literal `show_screen("name")`: `tests/test_struct3_laneD_architecture.py::TestScreenRegistryCensus::test_every_registered_screen_reachable`, `::test_every_screen_module_registered_or_helper`.
- Launch always lands on main_menu; HOME button hidden pre-career: `tests/test_lane_a_lying_state_boot.py::test_boot_approved_menu_every_entry_and_home`, `::test_home_and_continue_use_inner_gm_team`, `tests/test_home_nav.py::test_home_button_career_gated`, `::test_no_home_button_on_main_menu_or_setup`.
- TopBar chrome hidden pre-career / over loading: `tests/test_menu_loading_lane_a.py::test_topbar_chrome_hidden_until_career_loaded`, `::test_topbar_chrome_hidden_over_loading_screen`, `::test_menu_shortcut_keys_wired_and_menu_scoped`.
- Progress dialog never claims a percent it doesn't have: `tests/test_struct5_laneC_progress_truth.py::TestModalTruth::*`.
- Season flow X-close recovery and bypass: `tests/test_season_flow_bypass.py::test_normal_path_xclose_still_guarded_then_recovers`, `::test_bypass_double_advance_no_stale_marker` (needs real Qt; skips under qtstub).
- Sim to date: `tests/test_sim_to_date.py::test_prompt_mode_pauses_on_decision_and_does_not_sim_past`, `::test_assistant_unresolvable_blocker_stops_honestly`, `::test_controller_undecided_prompt_parks_pending_then_resume`.
- Onboarding overlay: `tests/test_onboarding_overlay.py::*`. Hub customisation/themes: `tests/test_hub_customize.py`, `tests/test_hub_themes_widgets_ui.py`.
- Project rules that bite here (`origin/coordination:CLAUDE.md`): no player/staff attribute editing (player_editor is CSV import for a new career only); never push `native-ui`; `main_window.py` and lane E screens (analytics, base, free_agents, gm_options, history, jersey_numbers, media_center, offer_sheets, offseason_programs, recall_picker, shortlist, spice, systems_condition, team_analytics) are listed under lane E (Claude B, done), `draft*.py` screens lane A, `watch.py` lane B, `deadline/contract_negotiation/scouting/inbox.py` + `updater.py/update_dialog.py` lane G; claim in LANES.md before editing; updates never touch saves; a new top-level module must go in the spec; fog-redact flag stays off.

## Known traps

### Shell and threading
1. **Close can lose progress.** `closeEvent` skips the save when `_career_dirty` is False and `Continue_*.hm` exists (main_window.py:6195). Only a completed single Continue (7195) and one settings path (settings.py:877) set it. Trades, signings, lines, season_flow/sim-to-date multi-day sims, draft picks: all lost on X. Set `_career_dirty = True` after any write you add.
2. **Continue Cancel lies.** `_do_sim` ignores `cancel_event` (7118-7124); `_on_done(cancelled=True)` skips `_refresh_after_continue` (7139-7140), so the day is simmed, the hub is stale and `_career_dirty` stays False.
3. **`create_fallback_save` runs a full compressed save on the UI thread before every Continue** (7111; sim_progress.py:305). Cost grows with career length.
4. **Auto-continue skips user games.** `_user_game_today` (7232) only reads tuple schedule entries; NHL games are dicts, so it never sees the user's game and chains up to 14 days. Use the engine's `_career_user_game_today`.
5. **DailyResultsDialog filters on `gm.current_date`** (daily_results.py:103-127) after `simulate_day` already advanced the date, so it normally shows no games.
6. **Concurrent sims.** Schedule Quick Sim calls `game.simulate_day()` synchronously on the UI thread (schedule.py:1352), bypassing the latch, fallback save and blockers. Nothing blocks Continue while the Watch thread runs (`watch.py:818`); the fixture can be recorded twice. Save/Load `_busy` (save.py:619) pumps events while pickling/restoring on a worker, so Space (Continue), the MP pump and timers run mid-save.
7. **Season-flow/sim-to-date notify guard drops notifies** (season_flow.py:229): every kind except four returns None on the worker, so contract results, info/warning popups, open_screen, post_advance and blockers from a background sim never reach the UI, and playoffs mode is answered False (quick-sim) without asking.
8. **`is_background_sim_running` is only consulted if the season_flow screen exists** (main_window.py:7062-7069). A sim-to-date started from Calendar is not visible to `on_continue` after its modal is X-closed.
9. **Post-load hook is dead.** save.py:746 and setup.py:1683/2071 call `on_game_loaded`, which nothing defines. After a load, back-history contexts still hold the old league's Player objects (`_nav_history` entries replay `show_player(old_player)`), and cached screens keep whatever they stored outside `refresh()`.
10. **`processEvents` inside hub refresh** (`_refresh_show_loading` 3954, `_relayout_panels` 3036) lets MP/sim timers run re-entrantly; the `_refreshing` flag only blocks re-entrant hub refreshes.
11. **Onboarding overlay** is a child of `self.stack`, not the current screen, so Space with focus on its "Got it" button falls through to `on_continue` (`_shortcut_continue` 8489 checks `cur.isAncestorOf(w)`).
12. **`_notify_update_views` and `mp_state_synced` only refresh the hub** (`MainWindow.refresh` 8167), not the visible screen, so an MP client looking at Roster sees stale data after a STATE_SYNC until it navigates.
13. `HubPage._morale_label` imports `career` (main_window.py:5589), a module that does not exist; always falls to except.
14. `_nav_error` docstring says it pops a message box; it writes `puck_dynasty_errors.log` next to `sys.argv[0]` (may be unwritable in Program Files-like dirs).
15. ~77 screens each own a 1 s `_home_poll` QTimer (base.py:2008); screens are never destroyed, so their timers (deadline clock, trades 30 s neg timer, async_mp 1.5 s pump, draft pace timers) keep running after you leave them unless the screen stops them in `hideEvent`.

### MP routing
16. Most state-changing screens do not route (table above). On a client they mutate the snapshot and the next STATE_SYNC reverts it while the UI says "done": lines (lines.py:1935 writes `team.lineup`), captains (354), contracts/negotiation, free agents + staff hire, waivers placement, roster bulk moves (which also skip the cap gate `call_up_to_nhl` enforces), trade block + shop, deadline, tactics, coach check-in, season meeting, buyouts (finances.py:1400), offer sheets, scouting assignments, practice, development (except offseason programs), trades with AI partners and negotiation answers (trades.py:2206-2261, 2511-2581), inbox trade accept/decline (inbox.py:2441), context-menu actions, hub Auto Best lines and Assistant GM delegation.
17. `BaseScreen._mp_route` raises on send failure; `morale._mp_send` (morale.py:335-356, 499-512, 730-746) swallows failure and falls through to the local write. `mp_routes._mp_route` returns True on failure (action consumed) but its error popup uses Tk `popup_system`, absent in the bundle, so the user sees nothing.
18. Host-side AI acts for remote humans in several screens: draft sim/pace (`do_sim_pick` no `is_human_managed`), fantasy draft `_run_ai`, draft pick trades (AI accepts for a human partner), trade_block "Shop to All Clubs", offer sheet match decided by `ai_match_decision` for a human original club (offer_sheets.py:336), `LinesScreen.refresh` auto-building every club's lines (lines.py:2060).
19. The multiplayer screen's Host Tools compliance rulings box is visible and active in single player and on clients (multiplayer.py:292, `_on_ruling` 1213).

### Fog
20. `people_dict` / `make_panel` default to exact `_ovr(player)` (base.py:1133) for any player; pass `ovr_override` with the belief value. Leaks seen in compare (578), contract_negotiation picker, AHL Team tab (`ahl.py:826`), draft_recap (sealed OVR + potential), camp "Prospects to watch" sort by sealed `potential` (camp.py:96), manager opposition report (manager.py:1879), base `_projected_rows`/`_lottery_rows` (exact team strength, AHL shells included).
21. `PlayerTable._perceiver()` returns None until `set_main_window` is called; then own players show league-book belief instead of truth. Own-club check covers roster + ahl_roster, not prospects.

### Screen bugs confirmed at this commit
22. `stats.py:2000`: Record Chase `if r.get("player")` block is dedented out of the loop; only the last row is filled, and zero rows raise UnboundLocalError.
23. `standings.py:344`: `for tname, rows in rows_by_team.items()` rebinds `rows`, then `for r in rows` (350) iterates team-stat dicts and `r["name"]` raises, emptying Team Analytics. SOS tab keys by `str(Team)` (1007-1011), never matches.
24. `dressing_room.py:125`: `_dr.give_talk(game, team, tone)` vs `dressing_room.give_talk(team, tone, context, ...)` (dressing_room.py:1775); the except hides it and the screen reports success. Groups/feed tabs call functions that don't exist.
25. `trade_block.py:581`: `_AddPlayersDialog` uses `self.game` but only has `self._game`; "Add Players" raises. Simulate Offers runs `gm.process_trade_block_offers` over `gm.trade_block` while the screen writes `team.trade_block`.
26. `settings.py:426-447`: `set_setting` rebuilds the file from `loader()` (settings_store.load_settings), which drops keys its defaults don't know; saving any setting erases `ui_scale`, `colour_vision`, `scoring_rate`, sound keys (confirmed: `load_settings` on `{"ui_preferences":{"ui_scale":1.5,...}}` returns no ui_scale). `_read_settings` (228) overlays them on read only.
27. `practice_center.py:246-253`: selects `_table._players[row]` on a sortable PlayerTable; after sorting, actions hit the wrong player.
28. `offseason_programs.py:232`: `assign_offseason_program` without `on_date` falls back to `date.today()`; development.py passes the game date.
29. `setup.py:2146, 2475`: the first save is always `{Team}_career.hm` (overwrites an earlier career with the same club). The Setup MP tab doesn't work (no pairing code shown or entered).
30. `contract_negotiation.py:539-543`: NTC/NMC sent uppercase, engine expects lowercase (`trade_engine.CLAUSE_KINDS`); counter handling expects a dict verdict the engine never returns (594-600).
31. `inbox.py:2202`: Delete removes an unresolved decision card with no confirmation.
32. `replay.py:1174-1204`: `_pump_anim` never calls `_refresh_anim_feed` during Play.
33. `launcher_app.py:813`: `_uninstall` only sets status text, but the registry UninstallString points at `--uninstall`.
34. `updater.py:293-338`: `_swap` records `copied_in` only after a copy succeeds, so a half-copied entry is not restored on failure.
35. `watch.py`: Watch runs `SpatialHockeySim`, which does not use composites (project rule breach, lane B PD-61); coach controls stay live when the user's club isn't in the watched game (`_my_tac_team`/`_coach_side` around 2035).
36. `records.py` is dead (redirected at main_window.py:6576); `team_analytics` likewise lands on Analytics.
37. `_notify_ask_game_mode` defaults to "quick" on any exception and on automation; `ask_playoffs_mode` returns `"defer"` on dismiss, which the engine must handle on next Continue.

### qtstub traps
38. `qtstub/PySide6` has no `QApplication`, `QThread.currentThread`, or real event loop; `QTimer.singleShot` is a no-op and `QTimer.start` never fires; `QWidget.width()` is always 640. `main_window.py` cannot be imported under it. Only `tests/test_native_team_h.py` uses it (it inserts `qtstub` on `sys.path` for the whole pytest process, so `test_season_flow_bypass.py` and `test_sim_to_date.py` detect the stub and skip their real-Qt parts). Logic that depends on deferred calls, threads or real geometry is untested under the stub; use real PySide6 offscreen (CI `tests.yml` sets `QT_QPA_PLATFORM=offscreen`).

## Where to look for X
- Change what Continue does: `MainWindow.on_continue` main_window.py:7035; post-day refresh 7187; auto-chain 7252.
- Change the blocker dialog or a blocker's button target: `show_blockers` 7745, `_BLOCKER_SCREEN_MAP` 7708, `_blocker_render_primary_action` 7831.
- Handle a new engine notification: add `_notify_<kind>` near 7376-7700; worker marshal 7309; guard for background sims season_flow.py:200.
- Register / route a screen: `_register_all_screens` 6319, `_SCREEN_SECTION` 6473, `_SCREEN_LABELS` 6508, menus `_setup_menu_nav` 8277, depth screens depth_registration.py:11.
- Pre-career gating: `_PRE_CAREER_SCREENS` 8241, `_PRE_CAREER_LABELS` 8232, `show_screen` guard 6596-6611, `TopBar.refresh_gating` 785.
- Shortcuts: `_setup_keyboard_shortcuts` 8440, Space 8489, Esc 8519.
- Close-save / Ctrl+S: `closeEvent` 6175, `save_game` 6990.
- Hub content: `HubPage.refresh` 3559, hero 3705, first tasks 3830, panels 4685/4700 + hub_widgets_data.py, ticker 5873, tiles 3764.
- Base screen header/HOME/fit/accessibility: base.py:2012 / 2051 / 2179 / 2145.
- Fog-safe OVR for a player row: `scouting_profiles.belief_overall_fail_closed`; `PlayerTable._overall` player_table.py:225; `people_dict(ovr_override=...)` base.py:1120.
- Right-click menus: widgets/context_menu.py:138; app-wide name menus widgets/name_actions.py:222.
- Modal behaviour / automation: dialogs/modal.py:71-175; progress dialog + threaded runner dialogs/sim_progress.py:52 / 223.
- Colours and styles: theme.py:16 (TOKENS), 116 (`style_text`), 159 (QSS), 537 (`theme_qss`); palette.py:90 / 103; team_colors.py:100.
- UI scale: settings.get_ui_scale settings.py:398; `MainWindow.apply_ui_scale` 6846; `base.scaled` 207.
- Settings read/write: settings.py:415 `get_setting`, 426 `set_setting`, 228 `_read_settings`.
- In-game update check: update_dialog.py:347; updater.py:130 (check), 263 (swap), 503 (helper), 537 (CLI).
- Installer/launcher: launcher_app.py:158 / 675; launcher_core.py:243 / 332.
- Sim to date: sim_to_date.py:316 (loop), 230 (assistant), 629 (controller); calendar.py:1013; season_flow.py:545.
- Season flow automation and Skip days: season_flow.py:706 (`_start_automation`), 861 (`_start_day_worker`), 1109 (`_advance_days`), 113 (`run_bulk_advance`).
- MP event pump and notify overlay: multiplayer.py:884 / 487; host snapshot provider 599.
- Watch thread and result recording: watch.py:770-822 (`_run`, `_finish_sim`).
- Save/load UI: save.py:619 (`_busy`), 664 (save), 715 (load).
- New career generation: setup.py:234 (`_run_off_ui_thread`), `CareerProgressOverlay` 270.
- Headless test stub: qtstub/PySide6/QtWidgets.py, QtCore.py; example tests/test_native_team_h.py.
