# 03 Day loop and season calendar

One call, `GameManager.simulate_day()` (game_manager.py:4349), advances the game by one calendar day: it checks blockers, runs daily upkeep, sims every NHL game scheduled today with one of three engines, books results, runs dozens of daily, weekly and monthly systems, moves `current_date` forward one day, then runs post-advance hooks and the autosave. Every UI path (Continue, Skip Week/Month, Season Flow automation, Sim to Date, the setup-wizard fast-forward, the MP ready gate, Schedule Quick Sim) ends up in this one function. The season calendar is not a table. It is spread across date checks inside this loop (game_manager.py), schedule generation (`League.generate_schedule`, game_classes.py:5907), the playoff bracket (playoff_system.py), the offseason jump (`_start_offseason`, game_manager.py:10726) and the rollover (`League.end_of_season`, game_classes.py:8506). There is no `schedule_engine.py`; schedule generation lives in game_classes.py, with `nhl_schedule_rules.py` as the validator and repairer.

`GameManager` holds `self.game_manager = self` (game_manager.py:342), so `self.game_manager.X` is `self.X` everywhere in this chapter. The method bodies were moved from the Tk `HockeyManagerGUI`, so many use `self.dashboard`, `self.after_idle` and `self.refresh_next_day_button`. On GameManager these are no-op shims (game_manager.py:2978-2998).

## Map

| Path | Lines | Role | Key classes / functions |
|---|---|---|---|
| game_manager.py | 18014 | Day loop, offseason, playoffs entry, blockers | `simulate_day` 4349, `_simulate_day_impl` 4513, `_process_daily_maintenance` 6059, `_process_todays_games` 6453, `_simulate_games_batch` 10319, `_sim_game_guaranteed` 11399, `_process_single_game_result` 8949, `_simulate_playoff_day` 6917, `end_of_season` 7325, `_handle_season_end_reentry` 7217, `_start_offseason` 10726, `_guarantee_offseason_tentpoles` 13959, `_check_for_event_day` 8011, `get_continue_state` 3622, `_league_sim_detail` 14526 |
| sim_detail_levels.py | 185 | Per-league detail level values | `LEVELS`, `normalize_level`, `normalize_detail`, `prospect_detail_for` |
| playoff_system.py | 3812 | Bracket, series, date-driven playoff schedule | `PlayoffSeries` 122, `PlayoffBracket` 238, `generate_playoff_bracket` 437, `advance_to_next_round` 861, `try_play_scheduled_game` 1277, `simulate_playoff_game` 1380, `PlayoffView` 1772 (Tk, dead in native) |
| game_classes.py (League) | 5570-10500 | Schedule build, rollover | `generate_schedule` 5907, `_generate_authentic_nhl_schedule` 6032, `_derive_trade_deadline` 6069, `_generate_preseason_schedule` 6100, `_place_preseason_fixtures` 6231, `_schedule_games_chronologically` 6345, `_create_authentic_nhl_calendar` 7222, `_add_nhl_special_events` 7636, template cache 5782-5905, `end_of_season` 8506, `Player.age_one_year` 1775 |
| nhl_schedule_rules.py | 472 | Validate and repair the NHL slate | `validate_schedule` 122, `enforce_schedule` 233, constants 34-60 |
| transaction_windows.py | 176 | Calendar gates for moves | `check_window` 129, `buyout_window`, `ufa_signing_open`, `offer_sheet_window`, `holiday_freeze_active`, `waivers_open` |
| workflow_inbox.py | 1438 | Inbox decision deadlines, the only inbox Continue stop | `DECISION_WINDOWS` 47, `deadline_for` 95, `classify` 137, `stamp_message` 174, `continue_blockers` 317 |
| trade_deadline_manager.py | ~1445 | Derived deadline date, 30-minute deadline clock | `trade_deadline_date` 20, `TradeDeadlineManager.is_deadline_day` 184, `_clock_store` 201, `get_deadline_manager` 1425 (process singleton) |
| buyout_window.py | 479 | June 15-30 buyout window | `process_buyout_window` 296, `_queue_user_buyout_message` 416, `execute_buyout` 91 |
| event_day_hubs.py | ~1050 | Draft/FA day detection, event mail text | `is_draft_day` 47, `is_free_agency_day` 53, `EVENT_MAIL` 78 |
| draft_lottery.py | 728 | Lottery date | `LOTTERY_DAY_MONTH/DAY` 72-73 (May 8) |
| native_ui/main_window.py | 8651 | Continue button, worker thread, `_ui_notify` bridge | `on_continue` 7035, `_ui_notify` 7295, `_ui_notify_from_worker` 7309, `_notify_continue_feedback` 7518, `_notify_ask_playoffs_mode` 7605, `_notify_post_advance` 7479, `show_blockers` 7745 |
| native_ui/screens/season_flow.py | 1429 | Skip week/month, automation | `bulk_simming` 70, `run_bulk_advance` 113, `_install_worker_notify_guard` 200, `_automation_tick` 810, `_start_day_worker` 861, `_advance_days` 1109 |
| native_ui/sim_to_date.py | 824 | Sim to a date, Ask me / Assistant GM modes | `run_sim_to_date` 316, `resolve_blockers_as_assistant` 230, `run_sim_to_date_flow` 629 |
| automated_season_flow.py | 786 | Milestone list used by Season Flow | `AutomatedSeasonFlow`, milestones 268-373, `_automation_loop` 508 (Tk loop) |
| new_game_config.py | | Wizard fast-forward to the chosen start date | `fast_forward_to_start_date` 223 |
| game_manager_mp.py | | MP host advance | `_mp_fire_authorized_advance` 1464 |
| save_load_system.py | | Autosave per game day | `autosave_game_day` 6015 |

## How it works

### 1. Callers of `simulate_day`

| Caller | File:line | Thread | Flags set | Blocker check before |
|---|---|---|---|---|
| Continue button / Space / hub card | `MainWindow.on_continue` native_ui/main_window.py:7035, sim at 7107/7122 | worker (`run_threaded`) | none | yes, `get_continue_state` at 7092 |
| Auto-continue non-game days (setting) | main_window.py:7255-7277, chains `on_continue` up to 14 times | same | none | yes |
| Skip Week / Month / next game / milestone | `SeasonFlowScreen._advance_days` season_flow.py:1109 -> `run_bulk_advance` 113 | worker | `_bulk_simming` | yes, before every day (137) |
| Season Flow automation | `_automation_tick` 810 -> `_start_day_worker` 861 (sim at 889) | daemon thread | `_bulk_simming` | yes, per tick (844) |
| Sim to Date (Calendar screen, Season Flow) | `run_sim_to_date` sim_to_date.py:316 (sim at 364) | worker | `_bulk_simming` | yes, per day (349) |
| Schedule screen "Quick Sim" | native_ui/screens/schedule.py:1343 | **UI thread, synchronous** | none | no (see Known traps) |
| Wizard start-date fast-forward | new_game_config.py:223 (sim at 282) | caller's | `_headless_sim`, `_wizard_caretaker`, all detail forced to quick | no, relies on headless auto-resolve |
| MP host ready gate | `_mp_fire_authorized_advance` game_manager_mp.py:1464 | host main | `_mp_advance_authorized` | inside simulate_day |
| Tk automation loop (dead in native) | automated_season_flow.py:519 | Tk | `_bulk_simming` | no |

Worker threads reach the UI through `_ui_notify`. `MainWindow._ui_notify` (main_window.py:7295) marshals worker calls to the UI thread through a Qt signal and blocks the worker on a per-request event (timeout `_UI_NOTIFY_TIMEOUT_S = 300` at 5993). Season Flow and Sim to Date install `_install_worker_notify_guard` (season_flow.py:200), which answers worker-thread notifies with headless defaults instead: `game_day_bundle` -> False, `ask_game_mode` -> "quick", `ask_playoffs_mode` -> False, anything else -> None (so `open_screen`, `info`, `blockers`, `continue_feedback` do nothing during bulk runs).

### 2. `simulate_day` wrapper (game_manager.py:4349-4511)

```
simulate_day
  _advance_thread_id = this thread (save/load from another thread refuses)
  result = _simulate_day_impl()          # may return early (see 3)
  _deal_due_draft_class()                 # 13579, every call, even on early return
  revolutionary_systems.ensure_state + pipeline_advance_day(league, date)  # idempotent per date, MP-client no-op (pipeline_live.py:1893)
  LeagueHistory ensure
  invariant_checker.check_league(phase by month: 6-8 offseason, 9 preseason, else regular)
    if error codes in {under_floor, dress_short_uncoverable, ahl_over_hard, active_roster_over, duplicate_player, cap_over}:
        ai_manager.daily_compliance(NHL teams) (user club included only while bulk: sets team._bulk_ai_run)
        re-check
    if offseason and repair codes {dress_short_*, filler_unneeded, lineup_not_on_roster, fa_pool_over}:
        ai_manager.offseason_roster_repair(...)  # no market signings
        re-check
    _last_invariant_result = result; print every error
  autosave: if date moved forward and not _bulk_simming -> save_manager.autosave_game_day(date) (save_load_system.py:6015)
```

The post-hooks run after every call, including blocker returns, deadline ticks and MP ready-vote conversions.

### 3. `_simulate_day_impl` in order (game_manager.py:4513-5250)

Early returns, each logged through `_sim_early_return` (4336):

| # | Line | Condition | Effect |
|---|---|---|---|
| E1 | 4519 | `mp_host` and not `_mp_advance_authorized` | converts the press into a host ready vote (`_mp_toggle_host_ready`) |
| E2 | 4524 | `mp_client` and no host | toast "Only the host advances days" |
| E3 | 4533-4556 | `get_continue_state()` returns blockers (after `_headless_auto_resolve_blockers` 3000 when `_headless_sim`) | rescinds a host ready vote, `_show_continue_blockers` -> `_ui_notify("blockers")` |
| E4 | 4562 | `dashboard.continue_btn._enabled is False` | Tk double-click guard; never true in native |
| E5 | 4573 | `_maybe_run_deadline_clock_tick()` True (5759) | deadline day: one 30-minute tick, date held |
| E6 | 4597 | `_playoffs_in_progress()` (7175) | `_simulate_playoff_day()` (6917) and return |
| E7 | 4605 | `_check_season_complete()` (5728): every NHL club's W+L+OTL >= `league.season_games_count` (84, old saves 82) | `end_of_season()` |
| E8 | 4623 | `current_date > _season_last_game_date + 7 days` (cached max schedule date) | `end_of_season()` safety net |
| E9 | 4719 | `_maybe_open_game_day_bundle()` True | waits for the Watch/Quick pick. Native: always False (3048) |
| E10 | 4862 | `_abort_day_sim` set by `_career_team_talk` returning None (load during a parked team talk) | bail before post-game work |

The normal path, everything inside `try ... finally` (finally 5239 restores the Continue state):

1. `_set_continue_feedback(True, "Starting simulation...")` 4565.
2. `_continue_after_bundle` consumed 4587. If set, daily maintenance is skipped.
3. `_process_daily_maintenance()` 4632, with **today's** date (see 4).
4. Find today's games 4636-4708: cache `_schedule_cache["games_<iso>"]` (cleared on the 1st of each month and at rollover; at most 7 keys). Otherwise a linear scan of `league.schedule`: tuples `(date, home, away)` become dicts; `(date, 'NHL_EVENT', meta)` tuples are skipped; dicts with `league != 'NHL'` (AHL) or `playoff` are skipped; the scan breaks at the first entry dated after today (assumes a sorted schedule) and at 16 games.
5. `_all_preseason` = every game has `preseason` 4714.
6. Opening-night captaincy 4728-4822, once per `(season_year, phase)` via `_captaincy_checked_phase`: `_opening_night_captaincy_check(team, user_team)` for every team (AI clubs auto-named), preseason reminder news, `immortality.seed_retired_numbers` + `finalize_team_numbers` for NHL clubs.
7. Staff renewals lapse on the first game day of the season 4827-4843 (`staff_renewals.resolve_pending_renewals` 201, once per season via `_renewals_resolved_year`).
8. If games: clear `_strength_cache`, `_milestone_pregame` 5881 (non-preseason), `_rivalry_pregame` 6840, `_process_todays_games` 6453 (see 5).
9. Injuries and suspensions 4872-4889: `teams_played` built from today's games; `_process_injury_recovery(teams_played or None)` 2360 and `_process_suspension_service` 2496. None means every team ticks.
10. AI 4891-4950: `ai_manager.daily_compliance(nhl_teams)` (ai_team_management.py:503, skips `is_human_managed`), `process_daily_decisions` (1149, runs every `decision_frequency` days), `trade_market.process_market`, a second `daily_compliance`, `drain_pending_news` into `news_log`.
11. `_milestone_postgame()` 4953.
12. **`self.current_date += timedelta(days=1)`** 4954. `league.current_date` is NOT updated here.
13. Post-advance hooks, all with the **new** date:
    - Monday and `offseason_programs.is_offseason` (months 6-8): `run_offseason_week` 4960-4970.
    - Sep 1: `coach_season_meeting.on_training_camp` 4979 (arms the user's meeting, which then blocks via `season_meeting_blocker`).
    - `coach_checkins.on_day_advanced` 4991 (quarter check-ins after games ~20/40/60).
    - `rfa_system.process_offer_sheet_deadlines` 5002 (expired 7-day sheets resolve as declines).
    - `immortality.ceremonies_due` / `retire_overdue_ceremonies` 5013.
    - `_maybe_send_cup_recap` 5028.
    - All-Star: `all_star_game_date` (the `all_star_game` NHL_EVENT date). On ASG-5 rosters are announced; on ASG day skills winners and the 3v3 game are posted as news 5036-5076.
    - `trade_engine.project_pick_slots`, `trade_negotiation.process_due_negotiations`, `inbox.prune_expired`, `media_engine.media_daily_tick`, `pipeline_advance_day` (also called again by the wrapper; idempotent), LeagueHistory ensure, `daily_news.generate_daily_news` 5139.
    - New date is the 1st (5144): `_post_draft_season_beat` (Jan-Jun beats plus a flush of `league.rights_news`, `prospect_awards_news`, `rivalry_review_news`, `staff_breakthrough_news`, `elc_slide_news`), clear both caches, `_process_monthly_development` 2532, `reputation_system.room_implications_monthly_tick`, `headlines.monthly_trade_request_check`, `trade_market.ambition_agitation_tick`, `stars.monthly_awards_tick` (awards the previous month; skips months 5-9).
14. `game_manager.current_date = current_date` (self-assignment), dashboard refresh (no-op), `_post_advance_landing` 5205 unless `_auto_advance` (native queues the Daily Results dialog, main_window.py:7479), `update_all_views`, `_trim_history_logs` 7052 (caps: `RESULTS_HISTORY_CAP 1600`, `RESULTS_DETAIL_KEEP 256`, `NEWS_HISTORY_CAP 1000`; calls `_monthly_retention_prune`).
15. MP host only, successful path only: `announce_day`, `notify_checkpoint`, `broadcast_state_async` 5224-5237.

### 4. `_process_daily_maintenance` (game_manager.py:6059-6451), today's date

| Cadence | Line | Call |
|---|---|---|
| daily | 6066 | `club_finances.monthly_tick` (accrues once per club-month for months 9-6; not only on the 1st) |
| daily | 6072 / 6077 | `offseason_programs.daily_offseason_tick`, `season_goals.daily_season_goals_tick` |
| daily | 6088 | `ufa_consideration.tick_ufa_considerations` (July bidding windows resolve) |
| daily | 6103 | `roster_limits.user_roster_compliance(user_team)` (fillers for the user's club) |
| daily | 6113-6135 | AI safety net: AI club under 18 on the NHL roster pulls AHL players up raw |
| daily | 6142 | narrative ledger clock; season change -> `advance_season` |
| daily | 6173 | practice fatigue `recover_fatigue(days=1)` |
| daily | 6183 | `roster_limits.daily_roster_tick` (Dec 1 RFA ineligibility, filler release, lineup scrub) |
| daily | 6190 | `_check_for_event_day` 8011 (draft June 23-25, lottery May 8, international windows, event mail) |
| Monday | 6194 | `process_trade_block_offers` |
| 1st | 6198-6270 | `_dispatch_scout_value_tips`, scout ledger grading, analytics philosophy, scout synthesis (user club), steal/sell watches; Jan and Jul: `ai_scout_staff_review` |
| 15th | 6272 | `analytics_scouting.publish_analytics_storylines` |
| day % 3 == 0 | 6286 | `process_scouting_assignments`, regional and pro scouting |
| daily | 6310-6323 | adopt stray `on_waivers` players into `waiver_list`, tick `waiver_days` |
| Mon, Thu | 6326 | `process_waivers` |
| daily | 6334 | `training_camp.run_camp_day` (acts Sep 12-30) |
| Monday | 6345-6360 | `waiver_logic.process_ai_waivers`; camp cuts on the first Monday Oct 1-7 (`league._waiver_camp_year`) |
| Monday | 6367 | `_generate_weekly_email_summary` |
| Sunday | 6371-6377 | `_run_phase2_maintenance`, `_process_player_development` (dead, see traps), `_process_training_programs`, `_process_room_politics_weekly` |
| daily | 6380 | `_process_career_daily` 8686: first-run board email; Monday weekly update; first Monday of the month board review; matchday scout report |
| Oct 1 - Apr 20, no live bracket | 6384-6428 | AHL: `ahl_league.simulate_ahl_scheduled_day` when a Phase 2 schedule is active, else `ahl_system.simulate_ahl_day` + `simulate_ahl_standings_day` |
| daily | 6433 / 6441 / 6448 | `enforce_long_run_bounds`, `maybe_run_calder_cup` (backstop), `maybe_fire_ahl_narratives` |

### 5. Today's games and which engine sims each

`_process_todays_games` (6453) splits games into the user club's and the rest (by `team_name`, then by object).

User games (6495-6810):
- Skip entries with `watched` (already simmed in the viewer).
- Mode: a same-day `_game_day_resolution` (bundle answer) wins; `web` resolutions always quick. Else `_bulk_simming` -> quick; else `_get_user_game_mode()` 8469: 'watch', 'ask' (`_ask_game_mode_dialog` -> `_ui_notify("ask_game_mode")`, default 'quick') or quick. Preseason is always quick.
- Outdoor game billing: `outdoor_games.outdoor_info_for(game)`.
- Watch: `_simulate_game_with_pbp_visual` 10124 (GameSim in the viewer), `_narrative_postgame(roll_incidents=False)`.
- Quick: team talk `_career_team_talk` 7887 (None -> `_abort_day_sim`), Adaptive Rivals `adapt_for_opponent`, grudge card + `_grudge_week_market`, then `simulation.GameSim(..., high_fidelity = user game and not bulk and not headless, preseason=...)`, `_suppress_skate` when not high fidelity, talk boost, bundle instruction, `immortality.consume_ceremony`, `sim_engine.run()`, `_credit_nhl_games_played`, `_narrative_postgame(roll_incidents=True)`, `revert_adaptation` + `tactics.record_tactical_intel`.
- Both: `_process_single_game_result(..., stats_from_events=False, preseason=...)` 8949, `headlines.drain_sim_headlines`, `record_outdoor_result`, `media_engine.cover_game` + `route_events`, `_career_after_user_game` 7779 (board, morale, presser).

Other games: `_simulate_games_batch` (10319) -> `_sim_game_guaranteed(home, away, game, date, is_preseason)` (11399):

| Tier | Condition | Engine |
|---|---|---|
| 0 full | `_league_sim_detail(game['league']) == 'full'` and not preseason | `_simulate_game_full_batch` 15024 (simulation.GameSim, coarse ticks) |
| 0/1 light | otherwise, or a full failure | `_simulate_game_lightweight` 16622 (strength maths, no events) |
| 2 | light failed | `_slate_deterministic_result` 13461 (seeded from date and names) |
| 3 | deterministic failed | seeded coin flip |

`_league_sim_detail(key)` (14526) reads `gm.sim_detail[key]`; missing -> 'full' when `key == gm.user_league`, else 'quick'. Keys are short codes ('NHL', 'AHL'): NHL schedule entries carry `'league': 'NHL'`. Defaults: `{"NHL": "full", "AHL": "quick"}` (new_game_config.py:84), saved in the career (save_load_system.py:1442, restored through `normalize_detail` at 3761). `sim_detail_levels.normalize_level` maps anything but 'full'/'quick' (including old 'scores') to 'quick'; prospect leagues use enhanced/view_only/background and are read by pipeline_leagues, not by this loop. AHL games never reach this loop (filtered in step 4). Playoff games always use GameSim via `PlayoffBracket.simulate_playoff_game`.

After each batch game: `_credit_nhl_games_played`, `_update_standings_fast`, outdoor result, `media_engine.cover_game`, `tactics.tick_tactics_familiarity`. Then in a second loop: `club_finances.record_home_gate`, `drain_sim_headlines` (full sims), `_narrative_postgame`, condition wear (`condition_system.apply_postgame_wear_for_game`, GameSim only), a minimal `game_result` dict -> `_record_game_result` 11213, three stars, `_grudge_week_grade`, user news.

`_process_single_game_result` (8949): forces `stats_from_events=False` for preseason or any GameSim; snapshots state (`_snapshot_game_result_state` 9034); `_apply_game_result_body` 9220 (OT/SO flags, `_book_standings` 11486 unless preseason, Team record sync, `game_result` with lines/TOI/tactical report, `_record_game_result`, stars, media, `_apply_stats_from_events` 9723, post-game emails); `club_finances.record_home_gate`. On exception: `_rollback_game_result_snapshots` 9405 and re-raise. `_record_game_result` (11213) attaches the why-report, appends to `game_results`, stamps the schedule entry (`played`, scores, OT/SO), records league memory (blowouts, revenge), publishes spectator PBP in MP.

### 6. Blockers: `get_continue_state` (game_manager.py:3622-4022)

Order of checks; the first group returns early when any blocker exists (3915):
`fantasy_draft` (gm.pending_fantasy_draft) -> `entry_draft` (parked `EntryDraftSession` with unmade user picks) -> `_cap_compliance_blocker` -> `_ltir_compliance_blocker` -> `_floor_compliance_blocker` -> `roster_limits.roster_limit_blockers` -> `injured_dressed` (auto-scrub) -> `captaincy_choice` (regular-season opening night) -> `coach_season_meeting.season_meeting_blocker` -> `workflow_inbox.continue_blockers` (skipped when `_headless_sim`). Then, only if none: `season_integrity` (armed by `_handle_slate_shortfall`) and the popup_system pending-items registry (`BLOCKS_ADVANCE`, `PAUSES_DAY`). Every returned list passes `assistant_gm_delegate.attach_auto_actions`. A crashing check adds `compliance_check_failed_<name>` (fail closed), except the captaincy and meeting checks. With no blockers the label is "Deadline Day", "+30m (clock)", "Game Day" or "Next Day".

Inbox deadlines (workflow_inbox.py): only a message whose `action_type` is in `DECISION_WINDOWS` (47) or `SOFT_TYPES` is a decision. Deadline = `action_data` match/trade deadline, else a sane `response_deadline`, else `game_date_sent + window` (`deadline_for` 95). `classify` (137): due today or overdue by at most 30 days (`STALE_OVERDUE_DAYS`) -> blocker; `game_day` and `postmatch_presser` never block. `stamp_message` (174) fills the dates at send time from `send_email_to_user/team`. Windows: trade offer/counter 14, contract counter 7, offer-sheet match 7, trade alternative 3, arbitration walk-away 2, RFA qualifying 7, buyout window 15, staff renewal 14, media fine 7.

### 7. Deadline day clock

`trade_deadline_date(league)` (trade_deadline_manager.py:20) = last NHL regular-season game date minus `TRADE_DEADLINE_LEAD_DAYS = 40`; fallback March 8. `League._derive_trade_deadline` (game_classes.py:6069) stores `league.trade_deadline_date` and repoints the `trade_deadline` NHL_EVENT. `_maybe_run_deadline_clock_tick` (5759): on deadline day `start_clock` (9:00) and `_check_for_event_day` (so the 9 AM mail goes out), then each call `advance_clock` +30 min, `process_due_negotiations`, `_deadline_tick_activity` (0-3 AI-AI deals, `trade_market.process_deadline_tick`). At 15:00 (`expired`) `_close_trade_deadline` (8096: `mgr.deadline_passed`, email, `decay_gm_respect`) and the day continues normally. Headless drains all ticks in one call (max 24). UI and bulk paths need one call per tick, so run_bulk_advance and run_sim_to_date loop on calendar days with slack (+40 / +60). The clock dict persists as `gm.deadline_clock` (save_load_system.py:1469, 3634). After the deadline, trades are frozen until the Cup by `trade_engine._trade_freeze_active` (1778).

### 8. End of the regular season and the playoffs

```
_simulate_day_impl -> _check_season_complete True
  end_of_season (7325)
    _audit_season_slate (12034) -> shortfall? _handle_slate_shortfall (12101): headless/bulk raise SeasonIntegrityError, GUI arms 'season_integrity' blocker; return
    _season_end_handled_year == season_year? -> _handle_season_end_reentry (7217); return
    _conduct_vezina_vote, _update_player_reputations, decay_gm_respect, _show_season_summary (not bulk)
    bulk -> open_playoffs_window() (7445; only _ui_notify open_screen; generates nothing)
    headless -> _quick_sim_playoffs_to_offseason (12514)
    GUI -> popup_system.ask_card; native has no PopupManager, so _ask_playoffs_mode_dialog -> _ui_notify("ask_playoffs_mode")
         True  -> _playoffs_mode_answer (17975) -> _ensure_playoff_bracket (12409) + open_playoffs_window
         False -> _quick_sim_playoffs_to_offseason -> _simulate_playoffs_headless (12456) -> _start_offseason if a champion
         "defer" -> _playoffs_mode_deferred_year; the next Continue re-asks via re-entry
```

The date does not move on the end_of_season day. Re-entry (`_handle_season_end_reentry` 7217): complete -> `_start_offseason`; headless -> `_simulate_playoffs_headless`; bulk -> headless bracket sim, then `_start_offseason`; GUI -> re-present the parked card, re-ask a deferred choice, or `open_playoffs_window`.

Bracket (playoff_system.py): `generate_playoff_bracket` (437) seeds ('divisional' or 'conference' format), stamps `season_year`, and schedules round 1 from `_last_regular_season_date() + PLAYOFF_REST_DAYS (2)` (fallback Apr 16). Each series gets 7 potential dates `PLAYOFF_GAME_SPACING = 2` days apart (`_schedule_series` 308), published to `league.schedule` as dicts with `playoff: True`, `series_id`, `series_game` (`_publish_series_to_schedule` 320). Venues 2-2-1-1-1 (`HOME_GAMES` {1,2,5,7}). Unplayed games are pruned when a series ends. `advance_to_next_round` (861) starts the next round 2 days after the last completed series.

Date-driven playoff day: `_playoffs_in_progress` (7175) is true when `league.playoff_bracket` is real, uncrowned and holds series. `_simulate_playoff_day` (6917) calls `bracket.try_play_scheduled_game(series_id, series_game)` for each playoff entry dated today (exactly once; a lagging series catches up on a later entry), ticks injuries for everyone only on a true off-day (played teams tick inside `simulate_playoff_game` via `tick_recovery_for_game` 1354), advances the round when every series is complete, then either crowns (`_maybe_send_cup_recap`, `_start_offseason`, return) or does `current_date += 1` and `league_digest.deliver_digest`. It runs no daily maintenance, no AI, no monthly block, no MP broadcast. The bracket controls on the native playoffs screen can sim games directly; the daily path skips those.

### 9. Offseason: `_start_offseason` (game_manager.py:10726-11128)

Order, with the date it stamps:

| Step | Line | What |
|---|---|---|
| 1 | 10732 | `_validate_season_continuity` (detection only) |
| 2 | 10738 | `_maybe_send_cup_recap` |
| 3 | 10743 | `_update_offseason_reputations` (no try) |
| 4 | 10755 | `season_goals.evaluate_season_goals` |
| 5 | 10767 | `_ai_offseason_captaincy_changes` |
| 6 | 10775 | `_record_season_to_history` (before stats are wiped) |
| 7 | 10787 | `_offseason_board_review` 14545 (board review + `deliver_season_review`) |
| 8 | 10794 | `_offseason_immortality` (retirements, HOF, numbers) |
| 9 | 10805 | `tactics.offseason_copycat` |
| 10 | 10824 | date -> **June 15 (season_year+1)**; `buyout_window.process_buyout_window` (AI buyouts; user card `buyout_window`) |
| 11 | 10847 | `_guarantee_offseason_tentpoles` 13959: if not held, date -> **May 8**, `_hold_draft_lottery` 13507; if not held or conducted, date -> **June 24**, `_hold_entry_draft` 13612, `_auto_conduct_entry_draft` 16075 |
| 12 | 10854 | `staff_poaching.offseason_staff_poach` |
| 13 | 10862 | **`league.end_of_season()`** (rollover, below) |
| 14 | 10888 | `staff_renewals.queue_user_renewal_message` for every human club |
| 15 | 10897-10990 | flush rights, prospect awards, rivalry, staff, staff market, breakthrough and ELC slide news |
| 16 | 11000-11011 | `player_decision.seed_league_decision_fields`, `rfa_system.process_rfa_offseason` 852 (qualifying offers, AI sheets, arbitration; user card `rfa_qualifying`) |
| 17 | 11024-11040 | `league.generate_schedule()` again + `outdoor_games.schedule_outdoor_games`; clears `_season_last_game_date`, `_schedule_cache`, `_strength_cache` |
| 18 | 11044 | `_deal_due_draft_class(rollover=True)` (next June's class) |
| 19 | 11057 | `euro_free_agents.run_euro_free_agency` once per `league._euro_fa_year` |
| 20 | 11069 | `draft_stories.steal_retrospective` |
| 21 | 11079 | `get_deadline_manager(...).reset_for_new_season()` |
| 22 | 11102 | `ai_manager.rollover_roster_fill(..., date(season_year, 7, 1))` (931; no market signings) |
| 23 | 11118 | date -> **July 1**, info notify, `update_all_views` |

`League.end_of_season` (game_classes.py:8506-9290), in order: prune dead free agents (age/ovr rules, archived); prospect offseason dev (`prospect_development.process_prospect_offseason` for non-NHL players under 27 with fewer than 15 GP) or NHL performance potential; potential bands; `Player.age_one_year` (1775) at 8658; ELC slide; stat resets; staff aging and contracts (`_age_staff_list` 8922); prospect accolades; `season_year += 1` at 9038; owner cash reset; draft picks pruned; iconic games pruned; reputation decay; pick value anchor; `salary_cap_system.advance_cap_year`; `club_finances.rollover_league`; seeded dead cap expiry; `initialize_all_draft_picks` 9204; `waiver_logic.snapshot_final_standings` 9210 and `final_table_snapshot` 9220; `initialize_standings` 9238 (zeroes standings, so read the snapshot after this); `reset_season_record` per team; **`generate_schedule`** 9247; AHL standings reset; `_rollover_draft_rights` 9263; `snapshot_preseason_predictions` 9275.

### 10. Schedule generation (`League.generate_schedule`, game_classes.py:5907)

1. Apply a queued expansion (`expansion_live.apply_pending_expansion`).
2. `season_games_count` = existing value or 84.
3. `parity_engine.new_season()` and reset every team's `_parity_state`.
4. Template fast path: `_load_schedule_template(season_year, seed)` from `saves/schedule_cache/template_<year>_<sha1>.json.gz` (key: `SCHEDULE_CACHE_VERSION = 7`, year, seed, games count, every team name and league). JSON only, shape-checked. `_apply_schedule_template` rebuilds dicts and NHL_EVENT tuples, checks every NHL club has exactly `season_games_count` regular games, then `_derive_trade_deadline`.
5. Otherwise: save the global `random` state, `random.seed(rotation_seed = season_year)`, clear the schedule, group teams by `league_name`; NHL -> `_generate_authentic_nhl_schedule` (6032) + `_generate_preseason_schedule` (6100); other leagues -> `_generate_other_league_schedule` (8009). Sort by date, `_verify_complete_schedule_integrity`, `_save_schedule_template`, restore the random state.

NHL regular season: `_create_all_nhl_matchups` (6286; 32 clubs x 84 games: 28 divisional + 24 conference + 32 cross) or `expansion_live.build_matchups` for other shapes; `_schedule_games_chronologically` (6345) from **Oct 8** to **Apr 25** (season_year+1), skipping Dec 24-26 and Jan 1 while plenty remain, the break tuples from `_create_authentic_nhl_calendar` (7222): Thanksgiving Nov 24, Christmas Dec 24-25 (7238), All-Star Feb 5-11, Olympic Feb 10-24 when `(season_year+1) % 4 == 2`; max `max(16, n/2)` games per day, at most 14 back-to-backs per club; `_force_schedule_remaining` for leftovers; then `nhl_schedule_rules.enforce_schedule` (6737). `_add_nhl_special_events` (7636) appends NHL_EVENT tuples: skills Feb 7, All-Star Game Feb 8, trade deadline (placeholder Mar 8, then derived), entry draft Jun 27, free agency Jul 1. These tuples are calendar display only; nothing fires from them except `all_star_game_date`.

Preseason: 4 games per club (2H/2A, 1-3 allowed), rounds by division, conference, then league-wide (circle method); `_place_preseason_fixtures` (6231) puts them **Sep 22 - Oct 5**, overflow to Oct 7, at most 8 per day, one per club per day; entries carry `preseason: True`.

`nhl_schedule_rules` (never raises, never deletes games): hard rules (game count, no 3 days in a row, no doubleheaders, season window Oct 1 - Apr 30, daily load) are repaired by moving games (`_repair_streak`, `_repair_doubleheader`) or logged; soft rules (back-to-backs 11-16, home band 40-44) are only printed.

Callers: new career (game_manager.py:549, 1374), rollover (game_classes.py:9247 and game_manager.py:11024), expansion (expansion_live.py:1025), database_generator.py:910.

### 11. Transaction windows (transaction_windows.py)

| Action | Rule | Gate |
|---|---|---|
| buyout | Jun 15-30 | `buyout_window` |
| sign_ufa | not in June | `ufa_signing_open` |
| offer_sheet | Jul 1 - Dec 1 | `offer_sheet_window` (arbitration exclusion lives in rfa_system) |
| trade | not Dec 20-27; not after the deadline until the Cup | `holiday_freeze_active` + `trade_engine._trade_freeze_active` |
| extension | `years_remaining <= 1` | `extension_eligible` |
| waiver_claim / waiver_place | not in June | `waivers_open` |

All fail open on an unparseable date. Callers pass the game date; `check_window(action, d, ctx)` returns `(allowed, reason)`. The buyout card is the window authorization: deciding it after July 1 does not re-check the date (buyout_window.py:14-16).

### 12. Season calendar as dated events

"Maint" = runs in `_process_daily_maintenance` with today's date. "Post" = runs after `current_date += 1`, so it fires at the end of the previous day's sim with the new date. Year S = `league.season_year` before rollover.

| Date | What | Function | File:line |
|---|---|---|---|
| New career | start date Sep 1 of the wall-clock year; schedule built | `START_DATE`, `generate_schedule` | game_manager.py:57, 549/1374 |
| Jul 1 (S) | offseason landing; FA mail Jul 1-7; UFA bidding Jul 1-14 (decision day Jul 15 - Aug 31) | `_start_offseason` step 23, `_notify_event_day`, `tick_ufa_considerations`, `market_first_blocks` | game_manager.py:11118, 14466; ufa_consideration.py:195; exploit_rulings_pd21.py:163 |
| Jul-Aug Mondays | summer programs week (also June) | Post `run_offseason_week` | game_manager.py:4960 |
| Jul 1 | Jan/Jul scout staff review (on the 1st) | Maint | game_manager.py:6262 |
| Sep 1 | pre-season coach meeting armed (user), AI resolved | Post `on_training_camp` | game_manager.py:4979 |
| Sep 12-30 | training camp, scrimmages every 3rd day from the 15th, report at close | Maint `run_camp_day` | training_camp.py:25, 384 |
| Sep 22 - Oct 7 | preseason games (quick, no standings, no stats) | schedule + `_process_todays_games` | game_classes.py:6231 |
| first preseason game day | captaincy reminder, AI captains, numbers, staff renewals lapse | Impl steps 6-7 | game_manager.py:4728, 4827 |
| Oct 1-7, Monday | AI camp cuts | Maint `process_ai_waivers(camp_cuts=True)` | game_manager.py:6349 |
| Oct 1 - Apr 20 | AHL daily ledger/schedule | Maint | game_manager.py:6384 |
| Oct 8 | regular season opens; captaincy picker blocks the user | schedule + `captaincy_choice` blocker | game_classes.py:6360, game_manager.py:3876 |
| Nov 1 | waiver priority switches from last season's final table | `waiver_logic` `NOVEMBER_CUTOFF_*` | waiver_logic.py:550 |
| Nov 24 | no games (Thanksgiving break tuple) | schedule | game_classes.py:7234 |
| Dec 1 | offer sheets close; unsigned qualified RFAs ineligible | `offer_sheet_window`, `apply_dec1_ineligibility` | transaction_windows.py:79, roster_limits.py:2001 |
| Dec 20-27 | holiday trade freeze | `holiday_freeze_active` | transaction_windows.py:88 |
| Dec 24-26 | no games (while more than 200 remain) | schedule | game_classes.py:6406 |
| every 1st | monthly block (Post) + scout tips (Maint) | see 3 step 13, 4 | game_manager.py:5144, 6198 |
| Jan-Jun 1st | draft build-up beat | `_post_draft_season_beat` | game_manager.py:5948 |
| ASG - 5 (Feb 3) | All-Star rosters announced | Post | game_manager.py:5042 |
| Feb 5-11 | All-Star break, no games | schedule | game_classes.py:7242 |
| Feb 7 / Feb 8 | skills / All-Star Game (news only) | Post `skills_winners`, `play_all_star_game` | game_manager.py:5048 |
| Feb 9 / Feb 22 (Olympic years) | rosters / medals; NHL dark Feb 10-24 | Maint `_daily_international_window` (catch-up) | game_manager.py:14427, international.py:37-39 |
| last game - 40 days (about early March) | deadline day, 9:00-15:00 clock | `_maybe_run_deadline_clock_tick` | game_manager.py:5759 |
| Apr 1 - Jun 14 | expiring-contract reminder mail | `_notify_event_day` `ufa_reminder` | game_manager.py:14481 |
| last game (<= Apr 25) | regular season ends | schedule | game_classes.py:6361 |
| next Continue | end_of_season, awards, playoffs choice; date held | `end_of_season` | game_manager.py:7325 |
| last game + 2 | playoffs round 1; games every 2 days; rounds 2 days apart | `generate_playoff_bracket`, `_simulate_playoff_day` | playoff_system.py:437; game_manager.py:6917 |
| May 8 | lottery (only if the date is reached in maintenance, which never happens during playoffs; otherwise the tentpole backstop) | `_check_for_event_day` / `_guarantee_offseason_tentpoles` | game_manager.py:8068, 14000 |
| May 12 | World Championship (catch-up; fires on the first maintenance day after, in July) | `_daily_international_window` | game_manager.py:14456 |
| Cup night | recap, then `_start_offseason` | `_simulate_playoff_day` | game_manager.py:7010 |
| Jun 15 (stamped) | buyout window (AI executes, user card due Jun 30) | `process_buyout_window` | game_manager.py:10824 |
| Jun 23-25 (Jun 24 stamped) | entry draft (date path, or tentpole) | `_hold_entry_draft`, `_auto_conduct_entry_draft` | game_manager.py:8054, 14019 |
| rollover | aging, `season_year += 1`, cap year, standings reset, new schedule | `League.end_of_season` | game_classes.py:8506 |

## State

| Field | Owner (defined) | Written by | Saved? |
|---|---|---|---|
| `current_date` | GameManager (game_manager.py:214) | impl 4954, playoff day 7021, `_set_current_date` 13443 | yes |
| `league.current_date` | ad hoc on League | only `_set_current_date` (offseason jumps) | no; stale (see traps) |
| `league.schedule` | League | generate_schedule, playoff publish/prune, `_record_game_result` stamps | yes, `_serialize_schedule` 2769 (dicts with played/score/playoff fields; NHL_EVENT tuples as `nhl_event` rows) |
| `league.standings` | League | `_book_standings`, `_update_standings_fast`, `initialize_standings` | yes |
| `league.season_games_count` | League | generate_schedule | yes |
| `league.trade_deadline_date` | League | `_derive_trade_deadline` | no (re-derived from the schedule) |
| `league.playoff_bracket` | League | `_ensure_playoff_bracket`, bracket sims | yes, `_serialize_playoff_bracket` 4679 |
| `league.draft_held_years`, `lottery_held_years`, `draft_conducted_years`, `entry_draft_session`, `event_day_prompted`, `cup_recap_sent`, `intl_announced`, `intl_held`, `all_star_rosters`, `_waiver_camp_year`, `_euro_fa_year` | League | event and tentpole code | yes |
| `gm.deadline_clock` | GameManager | deadline manager `_save_clock` | yes (1469/3634) |
| `gm.sim_detail`, `gm.user_league` | GameManager (202-203) | wizard, settings | yes (1442/3761) |
| `game_results`, `news_log` | GameManager | `_record_game_result`, add_news | yes (trimmed) |
| `_season_end_handled_year`, `_playoffs_mode_deferred_year`, `_season_integrity_shortfall` | GameManager | end_of_season flow | no |
| `_season_last_game_date`, `_schedule_cache`, `_strength_cache` | GameManager (250-252) | impl | no |
| `_captaincy_checked_phase`, `_renewals_resolved_year`, `_draft_beats_posted`, `_retention_prune_stamp`, `_milestone_watches`, `_memory_pregame_seen`, `_memory_result_seen` | GameManager | impl | no |
| `_bulk_simming`, `_headless_sim`, `_auto_advance`, `_abort_day_sim`, `_continue_after_bundle`, `_game_day_resolution`, `_advance_thread_id`, `_mp_advance_authorized` | GameManager | callers | no (transient flags) |
| `TradeDeadlineManager.deadline_passed`, `_clock` | process singleton | deadline code | clock via `deadline_clock`; `deadline_passed` no |
| `save_manager.last_autosave_game_date` | GameSaveManager | `autosave_game_day` | persisted in autosave settings |

GameManager is reused across loads in one session (save_load_system.py:3711 comment "gm is reused"), so none of the unsaved GameManager fields above are reset by a load.

## Extension points

**Add a daily system.** Decide which date it should see. Today's date: add a guarded `try/except` block in `_process_daily_maintenance` (6059). It is skipped on playoff days, on deadline clock ticks, on the end_of_season day, and after a resumed game-day bundle. New date: add it after 4954 in `_simulate_day_impl`. If it must also run during the playoffs, add it to `_simulate_playoff_day` (6917) too, or to the `simulate_day` wrapper (runs on every call, early returns included, so it must be idempotent per date and must no-op on MP clients).

**Add a weekly or monthly system.** Weekly: gate on `current_date.weekday()` in maintenance (Monday block 6194/6345/6367, Sunday 6371). Monthly: the Post block at 5144 (new date is the 1st) or the Maint block at 6198. Remember May and June 1st fall in the playoffs (no maintenance, no monthly block); add a catch-up or a call from `_start_offseason` if the system needs those months.

**Add a dated tentpole event (e.g. a new award night).**
1. Date check in `_check_for_event_day` (8011) with a per-year guard list on the league (`league.<x>_held_years`), so it survives save/load.
2. If the date can fall in the playoffs or in June 15-30, it is never reached by the daily loop: add a backstop in `_start_offseason` / `_guarantee_offseason_tentpoles` (13959), before `league.end_of_season()` if it reads standings or stats.
3. Optional: an NHL_EVENT tuple in `_add_nhl_special_events` (7636) for the calendar display. Bump `SCHEDULE_CACHE_VERSION` (game_classes.py:5779) whenever generated entries change, or cached templates keep serving the old slate.
4. Event mail: add to `event_day_hubs.EVENT_MAIL` and `_notify_event_day` (14466).
5. Add the guard list to the save if it is not a plain League attribute that the league serializer already keeps (check `_serialize_league` 1821).

**Add a new inbox decision that stops Continue.** Give the message an `action_type`, add the type and its window (days) to `workflow_inbox.DECISION_WINDOWS` (47), add the inbox buttons in native_ui/screens/inbox.py (handler map near 2397), an Assistant GM default in assistant_gm_delegate.py (map near 107 and 400) and a sim_to_date decision (sim_to_date.py:129). Without the delegate default, Sim to Date in Assistant mode stops on it.

**Add a Continue blocker.** Append a dict (`id`, `title`, `detail`, optional `action`/`action_id`, `auto_action` (label, callable returning False when it cannot help)) in `get_continue_state` before 3915. Give it an `auto_action` or an assistant_gm_delegate entry, or headless sims, the wizard fast-forward and Assistant mode stop on it forever. Wrap it with `_fail_closed`.

**Add a transaction window.** Add constants and a predicate in transaction_windows.py, a branch in `check_window`, a label in `window_opens`, and call `check_window` at every chokepoint (user UI, AI, MP handler).

**Change which engine sims a league.** Values live in `gm.sim_detail` (keys 'NHL', 'AHL', prospect codes). Add a value to `sim_detail_levels.LEVELS` and `VALUES`, then a branch in `_sim_game_guaranteed` (11399). Every engine must use the composites (project rule).

**Add a new advance path.** Call `get_continue_state()` first and surface blockers; wrap bulk runs in `season_flow.bulk_simming(game)`; run off the UI thread with `run_threaded` and `_install_worker_notify_guard`; count calendar days, not calls (deadline ticks hold the date); add a stall counter; refuse to overlap another worker (`is_background_sim_running`, `_continue_worker_in_flight`, `_sim_to_date_running`).

## Invariants and rules

- One day = one `current_date` increment, only from `_simulate_day_impl` 4954, `_simulate_playoff_day` 7021 or the `_set_current_date` jumps. Early returns must not move the date (E1-E10).
- `league.end_of_season()` zeroes standings and season stats. Anything points- or stats-based (awards, history archive, board review, goals, buyouts, draft order) runs before it in `_start_offseason`, or reads `league.final_table_snapshot` (ORDERING CONTRACT, game_classes.py:8508-8513).
- The Cup is never skipped: `_start_offseason` is only called once `_playoffs_complete()` (quick-sim path 12535, re-entry 7225).
- A short slate halts the season (`_audit_season_slate` + `season_integrity` blocker). Never drop a scheduled game: `_sim_game_guaranteed` always returns a result.
- Preseason games never touch standings, season stats, career GP, lore, board or milestones (`preseason` flag through every tier).
- Playoff games are simmed only through the bracket, exactly once (`try_play_scheduled_game` guard, `playoff` entries skipped by the regular scan).
- Schedule generation must not disturb the career RNG stream (random state saved and restored, game_classes.py:5984, 6030).
- AI systems skip every `game_classes.is_human_managed` club (game_classes.py:4794); the user club is AI-run only while bulk simming (`_bulk_ai_run`).
- Project rules (origin/coordination CLAUDE.md): `game_manager.py`, `game_classes.py` and `save_load_system.py` are shared files, one open PR each; composites are required in every engine; do not loosen tests.
- Guard tests: tests/test_playoff_bracket_recovery.py (`test_scheduled_path_ticks_exactly_once`, `test_playoff_day_with_todays_entries_does_not_retick`, `test_playoff_off_day_ticks_everyone`), tests/test_playoff_bracket_advance.py (`test_both_formats_seed_advance_and_crown`, `test_year2_regeneration_is_fresh`), tests/test_sim_to_date.py (all 11), tests/test_season_flow_bypass.py, tests/test_workflow_inbox.py (`test_due_today_and_overdue_block`, `test_stale_overdue_demotes_no_deadlock`, `test_game_day_and_presser_never_block`), tests/test_r8b_trade_deadline.py (`test_deadline_derived_from_real_schedule`, `test_deadline_fallback_march_8`), tests/test_rollover_lines_roster_fill.py, tests/test_rollover_repair.py, tests/test_jul1_fa_preemption.py (`test_rollover_defers_floor_and_signs_nobody`), tests/test_parked_draft_class.py, tests/test_r16b_engine_smoke.py::test_sim_day_determinism_fixed_seed_identical_standings_digest (CI gate). There is no test for `_start_offseason` date order, the monthly block during playoffs, `transaction_windows` as a whole, or `nhl_schedule_rules`.

## Known traps

Confirmed from the code at df58b438 unless marked otherwise.

1. **Wait cursor stack leak (new).** `_notify_continue_feedback` (main_window.py:7518-7526) calls `QApplication.setOverrideCursor` on every busy=True notify and `restoreOverrideCursor` once per busy=False. A normal day sends six busy=True (4565, 4631, 4845, 4872, 4891, 5195) and one False (5243). Qt keeps override cursors on a stack, so each Continue leaves five wait cursors pushed. Fix: call `setOverrideCursor` only when not already busy (track a flag), or `changeOverrideCursor` for status updates. Not run (no PySide6).
2. **Transient day-loop state survives a load (new).** GameManager is reused, and `_schedule_cache`, `_season_last_game_date`, `_season_end_handled_year`, `_captaincy_checked_phase`, `_renewals_resolved_year` are never reset by `load_game`. Effects: loading a save at a date whose games are cached (for example the "continue" fallback save of today) sims today's games with the old league's Team objects (4640); loading a later-season save after playing an earlier one keeps the old `_season_last_game_date`, so the first Continue hits E8 (4623), `end_of_season` audits a half-played season and arms the `season_integrity` halt; loading an earlier same-season save after the season end was handled sends end_of_season straight to re-entry (no Vezina vote, no reputations), whose GUI branch only calls `open_playoffs_window` without generating a bracket (likely soft-lock; verify). Fix: reset these fields in the load path, or key them by league identity. Related: prior review gm_flow1 #25.
3. **Calendar runs backwards in the offseason.** Cup night -> Jun 15 (10824) -> May 8 (14000) -> Jun 24 (14019) -> Jul 1 (11118); `_set_current_date` has no monotonic guard (prior review gm_flow1 #31). June 16-30 and the draft days are never simmed day by day; `_check_for_event_day`'s June 23-25 branch only runs on a save loaded in that window.
4. **Playoff days skip all maintenance and the monthly block.** `_simulate_playoff_day` (6917) runs none of `_process_daily_maintenance` or lines 4954-5212. Consequences found: `club_finances.monthly_tick` never accrues May or June (no catch-up; only caller is 6066); April's Player/Rookie of the Month (awarded on May 1 by `stars.monthly_awards_tick`) is never given; `_process_monthly_development` skips May 1 and June 1; the May 8 lottery relies on the tentpole backstop; Worlds (May 12) fires late in July through the catch-up. No MP announce/checkpoint either (gm_flow1 #9).
5. **`league.current_date` is stale.** Only `_set_current_date` writes it, so from the first rollover on it stays at July 1 for the whole season. Readers: `ahl_system.simulate_ahl_standings_day` (ahl_system.py:992) uses it as its season-window gate, so the fallback AHL standings day returns every day in season 2+; `buyout_window.execute_buyout` (179) stamps the re-sign ban from it (in-season AI buyouts get a ban ending the next July 1); `roster_limits` 1600/1627 and fan sentiment (game_manager.py:17774) use it as a fallback. Use `gm.current_date`, or update `league.current_date` at 4954 and 7021.
6. **Buyout card is already overdue when the user first sees the day.** The message is sent on Jun 15 with a 15-day window (due Jun 30), but the next playable day is Jul 1, so `classify` makes it a blocker at once. It is also sent with no candidates (`requires_response=False` but `action_type="buyout_window"` still counts as a decision, workflow_inbox.py:82), so an empty card also stops Continue until it is actioned in the inbox (or the Assistant GM keeps everyone).
7. **Post-hooks run on early returns and on MP clients.** The wrapper's pipeline tick, invariant compliance and offseason repair, and `_deal_due_draft_class` run even when E1-E10 fire (gm_flow1 #22). The pipeline tick itself no-ops on clients; `daily_compliance` / `offseason_roster_repair` do not check.
8. **`_process_player_development` is dead.** `development_engine` is never assigned (game_manager.py:8739), so the Sunday development tick does nothing (gm_flow1 #6). Monthly development (`_process_monthly_development`, `_dev_engine`) is the live one.
9. **16-game daily cap vs expansion.** The today's-games scan stops at 16 (4648), but the scheduler allows `max(16, n // 2)` per day (game_classes.py:6371, rules 6742): 17 with 34 clubs. A 17-game day would drop one game and trip the slate halt at season end. Risk, not observed.
10. **Sorted-schedule assumption.** The scan breaks at the first later date (4660, 4679). `_publish_series_to_schedule` re-sorts, but any code that appends to `league.schedule` without sorting can hide today's games (gm_flow1 #70). Datetime vs date mixes raise TypeError, which the loop catches and skips.
11. **Schedule is generated twice at rollover.** `League.end_of_season` (game_classes.py:9247) and `_start_offseason` (11024) both call `generate_schedule`; each runs `apply_pending_expansion` and `parity_engine.new_season()`. The second is cheap only when the template cache hits. Outdoor games are stamped only after the second.
12. **Schedule Quick Sim bypasses the Continue guards.** native_ui/screens/schedule.py:1352-1359 calls `game.simulate_day()` on the UI thread: no `get_continue_state` pre-check (simulate_day still refuses and shows blockers), no fallback save, no `_continue_worker_in_flight` or Season Flow busy check, so it can overlap a running worker.
13. **Bulk runs never autosave.** The wrapper skips `autosave_game_day` while `_bulk_simming` (4504), and Skip Week/Month, automation and Sim to Date all set it. Only the fallback save at the start protects a long run.
14. **`_process_todays_games` game-day bundle is dead in native.** `GameManager._maybe_open_game_day_bundle` (3048) always returns False and `_notify_game_day_bundle` returns False. A `game_day` message from an old save resolved in the inbox still sets `_continue_after_bundle` (inbox.py:2722), which makes the next day skip daily maintenance entirely.
15. **`end_of_season` bulk first entry does nothing.** With `_bulk_simming` it calls `open_playoffs_window()` (7445), which is only a notify (and None under the worker guard). The bracket is generated and simmed on the next call through the re-entry bulk branch (7252). One wasted call, harmless, but do not rely on the first entry.
16. **Interactive "Yes" depends on `_ensure_playoff_bracket`.** The native playoffs screen never generates a bracket (native_ui/screens/playoffs.py builds projections only). Any path that opens the screen without `_playoffs_mode_answer` (re-entry GUI branch 7321) shows an empty bracket.
17. **Deadline manager is a process singleton** (`get_deadline_manager` ignores its argument after the first call). It works because GameManager is reused; `deadline_passed` is in memory only, so a save loaded after 3 PM on deadline day reads the clock dict instead. Its `deadline_date()` fallback `date(self.DEADLINE_MONTH, self.DEADLINE_DAY)` (148) is missing the year and would raise.
18. **`try_play_scheduled_game` has a dead `return False`** at playoff_system.py:1322 (orphaned by an edit; it sits in the `if` block after a return). There is no guard against an entry ahead of the series' next game: catch-up plays the true next game on any later entry.
19. **Wall-clock defaults.** `START_DATE = date(datetime.now().year, 9, 1)` (game_manager.py:57) and `League.season_year` default `datetime.now().year` (game_classes.py:5573): a new career's year depends on the PC clock.
20. **`daily_compliance` runs on Jul 1** (4904) despite the wrapper comment that it must not. Jul 1-14 FA protection relies on `exploit_rulings_pd21.market_first_blocks` inside the roster_limits signing passes.
21. **Injury ticks on league off-days** (`teams_played or None`, 4888): every team ticks on in-season days with no NHL games (gm_flow1 #23).
22. **AI recall safety net** sorts AHL players by a missing `overall` attribute and appends them raw (6122-6132; gm_flow1 #24).
23. **Result rollback after GameSim flushed stats** (gm_flow1 #29): a re-raise from `_process_single_game_result` aborts the day after season stats were already written.
24. **Three season-end dates**: generator Apr 25 (game_classes.py:6361), rules `SEASON_END` Apr 30 (nhl_schedule_rules.py:56), automated_season_flow milestone Apr 15 and league_rule_sheets Apr 16 (gm_flow1 #93). Season Flow milestones are built once and never rebuilt for later seasons (gm_flow1 #17).
25. **`offseason_programs.is_offseason` includes June** (offseason_programs.py:87), so the Monday summer-program tick at 4960 can run in June too, although the comment says July and August.

## Where to look for X

- Day advance entry: game_manager.py:4349 (`simulate_day`), body 4513.
- Why a day did not advance: `_sim_early_return` prints `[simulate_day] early-return: <reason>` (4336); blockers: `get_continue_state` 3622.
- Today's games list: game_manager.py:4636-4708.
- Engine choice for AI games: `_sim_game_guaranteed` 11399, `_league_sim_detail` 14526; defaults new_game_config.py:84.
- User game quick sim: game_manager.py:6687 (`GameSim(...)`); watch: `_simulate_game_with_pbp_visual` 10124.
- Standings booking: `_book_standings` 11486 (user), `_update_standings_fast` 11497 (batch).
- Stamping a schedule entry as played: `_record_game_result` 11213.
- Season complete test: `_check_season_complete` 5728.
- Season-end flow and playoffs choice: `end_of_season` 7325, `_playoffs_mode_answer` 17975, native dialog main_window.py:7605.
- Bracket generation and dates: playoff_system.py:437, 308, 320; round advance 861.
- Playoff day: `_simulate_playoff_day` 6917.
- Offseason order: `_start_offseason` 10726; rollover `League.end_of_season` game_classes.py:8506; aging `Player.age_one_year` game_classes.py:1775.
- Lottery / draft: `_check_for_event_day` 8011, `_hold_draft_lottery` 13507, `_hold_entry_draft` 13612, `_guarantee_offseason_tentpoles` 13959, `_deal_due_draft_class` 13579.
- Buyout window: buyout_window.py:296; gate transaction_windows.py:129.
- RFA/arbitration offseason: rfa_system.py:852; offer sheet clock `process_offer_sheet_deadlines` rfa_system.py:2573.
- Trade deadline date and clock: trade_deadline_manager.py:20, game_manager.py:5759, close 8096.
- Schedule generator: game_classes.py:5907; matchups 6286; dates 6345; breaks 7222; events 7636; preseason 6100/6231; template cache 5782-5905 (`SCHEDULE_CACHE_VERSION` 5779).
- Schedule rule constants: nhl_schedule_rules.py:34-60.
- Inbox decision deadlines: workflow_inbox.py:47 (windows), 95, 137, 317.
- Monthly systems: game_manager.py:5144-5190; weekly: 6194, 6345-6377.
- Autosave: save_load_system.py:6015, hook game_manager.py:4495-4509.
- Continue button: main_window.py:7035; worker notify bridge 7295-7372; Daily Results queue 7479.
- Skip Week/Month: season_flow.py:1109 -> 113; automation 810/861; worker notify guard 200.
- Sim to Date: sim_to_date.py:316 (core), 230 (Assistant GM), 629 (controller); entry native_ui/screens/calendar.py:1015.
- Wizard fast-forward: new_game_config.py:223.
- MP host advance: game_manager_mp.py:1464; MP end-of-day broadcast game_manager.py:5224.
