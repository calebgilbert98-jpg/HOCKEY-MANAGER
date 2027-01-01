# 11 Media, narrative, morale, staff and manager career

Everything that turns results into story and consequence: headlines and the news feed, the press (media_engine, the old MediaSystem, pressers), the narrative ledger and post-game incidents, fans and the arena crowd, club money, the board and the GM's career, GM stature/respect/feuds, the dressing room and morale, captaincy, coaches (season meeting, quarterly check-ins, role requests, records, practice), staff morale/renewals/poaching, season goals, the season-review card, awards/accolades/milestones, mid-career expansion and relocation, and the Assistant GM delegate. All root-level modules, no Qt. Almost all of it is driven from `GameManager._simulate_day_impl` (game_manager.py:4513), `_process_daily_maintenance` (6059), the user/batch game paths (`_process_todays_games` 6453, `_simulate_games_batch` 10319), and the offseason chain (`end_of_season` 7325, `_start_offseason` 10726). The recurring design flaw: many systems decide "human or AI" with `is_user_team`/`team is user_team` instead of `game_classes.is_human_managed` (game_classes.py:4794), so remote MP clubs are treated as AI; and the whole manager-career layer (board, pressers, profile) exists only for the host's local `user_team`.

## Map

| Path | Lines | Role | Key classes / functions |
|---|---|---|---|
| headlines.py | 1338 | Rare-event headlines: builders -> inbox copies for every human + one news line | `make_headline` 40, `human_teams` 1009, `deliver` 1050, `deliver_chemistry` 1097, `deliver_spec` 1138, `drain_sim_headlines` 1151, `drain_bracket_headlines` 1168, `monthly_trade_request_check` 1189, `announce_rivalry_declaration` 979 |
| daily_news.py | 5527 | 3-8 routine feed stories/day from 19 generator buckets | `generate_daily_news` 5405, `_generate` 5418, `_GENERATORS` 5378, `BUCKET_WINDOWS` 5275, `_window_allows` 5351, `_recent_ok` 349, `_mark_recent` 389, R14 premise memory 491-900 |
| media_engine.py | 2288 | Press ecosystem: 32 market profiles, reporters, post-game scrum, narratives, fines, coach-reporter beefs | `MARKET_PROFILES` 42, `Reporter` 110, `Narrative` 125, `CoachMediaBeef` 143, `ensure_media_state` 156, `cover_game` 1183, `_cover_game_inner` 1211, `_run_interview` 1296, `_run_outburst` 1404, `_run_coach_availability` 1557, `_maybe_spawn_narrative` 1652, `gm_public_backing` 1873, `media_daily_tick` 2008, `resolve_fine_appeal` 2035, `route_events` 2217 |
| media_system.py | 699 | Legacy "MediaSystem" (engagement levels, journalists, storylines, interview events) | `MediaSystem` 196, `process_game_result` 259, `handle_media_response` 446, `process_trade` 566, `process_signing` 599, `run_press_cascade` 142 |
| media_rumors.py | 1017 | Read-only rumor engine for the deadline center (module-global cache) | see ch. on trades |
| narrative_incidents.py | 1170 | Post-game incident dice for quick engines, game stories, DoPS consequences | `process_postgame` 629, `record_stories` 368, `apply_incident_consequences` 888, `apply_live_dops_reviews` 1136, `_scrub_suspended_from_lineup` 720 |
| narrative_ledger.py | 877 | One normalized, indexed, capped event store (rivalry memory, arcs) | `NarrativeLedger` 454, `get_ledger` 86, `active_ledger` 82, `interpret` 121, `matchup_narrative` 231, `record_playoff_series_memory` 339 |
| story_arcs.py, league_digest.py, fan_narratives.py | 810/141/635 | R10 arcs; end-of-day "Around the League" digest; fan/board narrative headlines, season memory | `fan_narratives.maybe_fire_fan_narrative` 375, `maybe_fire_board_narrative` 554, `apply_season_memory` 255, `fanbase_crowd_layer` 230 |
| drama_events.py | 125 | Quick-sim late-game drama log (goalie pull, ENG, late equalizer, OT) | `init_drama_events` 27, `record_*` 72-125 |
| controversy_system.py | 710 | In-game controversy: instigators, coach's challenge, uncalled incidents | `review_goal_scoring_play` 346, `period_controversy_tick` 671 |
| fan_sentiment.py | 309 | Persistent 0-100 fan mood, lazy daily drift | `get_fan_sentiment` 94, `nudge_fan_sentiment` 114, `tick_fan_sentiment` 138 |
| arena_atmosphere.py | 402 | Crowd energy/mood pre-game and live; finishing multipliers | `pregame_crowd` 41, `live_crowd_update` 235, `crowd_effects` 283 |
| club_finances.py | 778 | Club money: gate, media, payroll, board budgets, ticket pricing | `ensure_finances` 358, `board_budgets` 304, `record_home_gate` 513, `monthly_tick` 580, `rollover_league` 742 |
| manager_career.py | 3056 | Board & job security, happiness chats, press banks, team talks, scout report, training, CareerState | `EXPECTATIONS` 25, `OwnerProfile` 49, `MONTHLY_BANDS` 133, `BoardSystem` 152, `update_player_happiness` 956, `build_prematch_presser` 2062, `build_postmatch_presser` 2531, `apply_team_talk` 2668, `generate_opposition_report` 2786, `ManagerProfile` 2960, `CareerState` 3013 |
| reputation_system.py | 7812 | Player/staff reputation + controversy, rivalry store, GM stature/heat/respect, coach advice, fan favourites | `_rivalry_store` 3302, `add_rivalry` 3308, `rivalry_between` 3345, `decay_rivalries` 3356, `gm_persona` 3395, `declare_rivalry` 3460, `gm_stature` 6522, `gm_gm_heat` 6565, `gm_gm_respect` 6595, `_bump_gm_respect` 6620, `seed_gm_respect` 6652, `decay_gm_respect` 6941, `gm_board_drift` 7224, `room_implications_monthly_tick` 1325, `is_fan_favourite` 4105 |
| people_systems.py, trade_reaction.py | 868/321 | board_pressure index; fans/room/board take on a trade | `trade_reaction._move` 219 |
| dressing_room.py | 4921 | Room as social system: hierarchy, cliques, cascades, team talks, weekly practice, captaincy crises, coach carousel/fire/hire, hot seat | `ensure_dressing_room_fields` 92, `is_user_team` 116, `cascade_on_arrival` 746, `cascade_on_trade` 1534, `cascade_on_press` 1665, `give_talk` 1775, `COACH_CAROUSEL` 3634, `detect_captaincy_crisis` 3395, `resolve_captaincy_crisis` 3463, `fire_coach` 3726, `hire_coach` 3858, `user_room_politics_tick` 3973, `ai_room_politics_tick` 4858, `coach_hot_seat_check` 4811, `ai_coach_evaluation` 4709; legacy Tk `DressingRoomView` 2006-2880 (dead in native) |
| staff_morale.py | 301 | Monthly deterministic staff morale drift | `morale_target` 135, `staff_morale_tick` 220, `morale_factor` 267, `head_coach_morale_factor` 276 |
| assistant_coaches.py | 336 | Assistant effectiveness/drift, development deltas | `assistants_monthly_tick` 189, `assistant_development_deltas` 100, `on_assistant_hired` 294 |
| captaincy_change.py | 618 | Voluntary letter changes with cooldown + deposition fallout; AI torch-passing; GM grudges | `letter_change_error` 407, `apply_letter_change` 439, `ai_consider_captaincy_change` 537, `apply_deposition` 248, `decay_gm_grudge` 214, `clear_the_air` 587 |
| captaincy_growth.py | 457 | Offseason leadership growth from the C/A | `apply_captaincy_growth` 241, `apply_mentorship_growth` 136, `cup_captain_rep_bonus` 349, `stamp_legendary_captain` 423 |
| game_manager_captaincy.py | 449 | `CaptaincyMixin`: opening-night 1C+2A enforcement, picker validation | `_opening_night_captaincy_check` 315, `_ensure_captaincy` 84, `_require_captaincy_choice` 339, `_validate_captaincy_pick` 216, `_persist_captaincy_pick` 276 |
| coach_season_meeting.py | 1306 | Pre-season mandate (model, blocker, AI resolution) | `arm_season_meeting` 349, `store_mandate` 875, `apply_mandate_downstream` 848, `season_meeting_blocker` 965, `on_training_camp` 1058, `on_fantasy_draft_complete` 1077, `on_new_save` 1096, `on_coach_hired` 1127, `resolve_ai_season_meeting` 1251, `_is_user_team` 257 |
| coach_checkins.py | 869 | Quarterly (GP 20/40/60) check-ins, non-blocking | `CHECKIN_QUARTERS` 70, `arm_checkin` 296, `maybe_arm_checkins` 380, `_maintain_team` 412, `complete_checkin` 715, `resolve_ai_checkin` 821, `on_day_advanced` 861 |
| coach_role_requests.py | 350 | GM asks coach for a player role; applied to lineup pre-game | `request_role` 89, `apply_role_requests` 204, `ai_gm_role_requests` 320 |
| coach_records.py | 190 | Staff season-record history | `playoff_result_for_team` 61, `record_staff_season` 106, `find_coach` 153 |
| coach_practice.py | 729 | Who teaches which drill, coaching multipliers | `session_coach` 225, `coach_drill_rating` 298, `practice_breakdown` 602 |
| staff_renewals.py / staff_poaching.py | 248/245 | Expired staff -> offer -> pool; offseason poach pass | `queue_user_renewal_message` 78, `apply_renewal_decision` 136, `resolve_pending_renewals` 201; `offseason_staff_poach` 127 |
| game_classes.py (staff) | - | `StaffRole` 231, `Staff` 3455 (gm_trust 70, ambition, control_need, career_reputation, career_record, morale...), `tick_staff_contracts` 3089, `_release_expired_staff` 3020, `_is_user_team` 3053, `_stash_renewal_offer` 3066 | |
| season_goals.py | 614 | Per-player season targets, September auto-set, payoff | `set_season_goal` 120, `daily_season_goals_tick` 480, `auto_set_ai_goals` 411, `evaluate_season_goals` 258, `evaluate_league_season_goals` 524 (no caller), `apply_season_goal_action` 587 |
| season_review.py | 1434 | Year-end review card for every NHL club | `build_review` 1122, `deliver_season_review` 1388, `_archive_review` 1349 |
| accolades.py / awards_race.py / awards_ceremony.py / stars.py | 297/862/699/601 | Trophy case, award races, ceremony data, 3 stars + monthly awards | `bank_accolade` 117; `hart_race` 301 ... `adams_race` 605, `gm_vezina_ballot` 753; `build_ceremony_data` 143; `monthly_awards_tick` 533 |
| milestones.py | 409 | Career/season milestone watches and hits | `scan_watches` 61, `check_hits` 310, `record_milestone_hit` 342 |
| expansion_live.py | 1263 | Mid-career expansion + relocation on the live league | `run_expansion` 1109, `queue_expansion` 1060, `apply_pending_expansion` 1094, `execute_expansion` 887, `relocate_live` 1130, `migrate_expansion_state` 1218 |
| assistant_gm_delegate.py | 779 | "Delegate to Assistant GM" on every Continue blocker | `plan_for` 158, `run_delegate` 699, `resolve_inbox_decision` 362, `_snapshot` ~488, `_make_undo` ~614 |
| game_manager_inbox.py | 466 | Presser/team-talk answer application (one-shot) | `_career_apply_press_answers` 153, `_presser_route_mp` 206, `_answer_bundle_team_talk` 352, `_answer_postmatch_presser` 427 |
| Screens (native_ui/screens) | | news.py 1443, media_center.py 1181, morale.py 2733, dressing_room.py 224, manager.py 2266, staff.py 2186, staff_detail.py 1186, season_meeting.py 971 (+season_meeting_helpers.py 940), coach_checkin.py 879, captains.py 400, season_goals.py 449, gm_relationships.py 361, club_finances_tab.py 470, awards_ceremony.py 615, season_summary.py 781, gm_options.py 700 (expansion/relocation) | |

## How it works

### 1. Calendar: every hook in my scope, in run order

`simulate_day` (4349) wraps `_simulate_day_impl` (4513). Order inside one advance:

| Step | Line | Call | Who it touches | Human skip? |
|---|---|---|---|---|
| daily maintenance | 4632 -> 6059 | `_process_daily_maintenance` | | |
|  | 6066 | `club_finances.monthly_tick(league, date)` (Sep-Jun, idempotent per club-month) | all top-flight clubs | AI re-pricing skips `is_user_team`/`is_human_managed` attr (club_finances.py:665) |
|  | 6077 | `season_goals.daily_season_goals_tick` (September only) | AI clubs auto-set goals; humans get one prompt | yes, `is_human_managed` (season_goals.py:394) |
|  | 6141-6158 | narrative ledger clock: `get_ledger(self)`, `advance_season` on new season else `set_clock(season, days since Oct 1)` | ledger | n/a |
|  | 6374-6377 (Sunday) | `_process_room_politics_weekly` 8867 -> `dressing_room.user_room_politics_tick` (human) or `ai_room_politics_tick` (AI) | every club | yes: `dr.is_user_team` OR `is_human_managed` (8885-8893) |
|  | 6380 | `_process_career_daily` 8686: first run seeds board; Mon `_career_weekly_update` 14145; first Monday `_career_board_review` 16163; `_career_matchday_pre` 14045 (scout report) | local `user_team` only | host user only |
| captaincy phase check | 4731-4770 | `_opening_night_captaincy_check(team, user_team)` once per (season, phase) | all clubs | only `team is user_team` is asked; every other club (MP clients too) gets `_ensure_captaincy` auto-repair |
| staff renewals lapse | 4828-4842 | `staff_renewals.resolve_pending_renewals` once per `season_year` (`_renewals_resolved_year`, transient, not saved) | pending offers | n/a |
| pregame | 4854, 4858 | `_milestone_pregame` 5881, `_rivalry_pregame` 6840 (user games only) | | |
| games | 4861 -> 6453 | user games one by one (6496...), others `_simulate_games_batch` 10319 | | MP client games go through the batch path |
| postgame (after date++) | 4953 | `_milestone_postgame` 5867 -> `milestones.record_milestone_hit` -> headline | | |
|  | 4979 | Sep 1: `coach_season_meeting.on_training_camp` | all | `_is_user_team` (no MP) |
|  | 4991 | `coach_checkins.on_day_advanced` -> `maybe_arm_checkins` | all | `t is ut` (no MP) |
|  | 5098 | `self.user_team.inbox.prune_expired(date)` | local user inbox only | MP client inboxes never pruned on host |
|  | 5105 | `media_engine.media_daily_tick(league)` | narratives -10 heat/day, beefs quiet, reporter drift | n/a |
|  | 5139 | `daily_news.generate_daily_news(self, date)` | feed | n/a |
| 1st of month | 5158 | `_process_monthly_development` 2532: `assistant_coaches.assistants_monthly_tick` 2554, `staff_morale.staff_morale_tick` 2571 (ctx board_confidence only for user_team) | all clubs | mechanic, no decision |
|  | 5166 | `reputation_system.room_implications_monthly_tick(self)` (stamps `team._room_trade_risk_mult`) | all | n/a |
|  | 5173 | `headlines.monthly_trade_request_check(self)` | NHL clubs | no skip (player behaviour) |
|  | 5180, 5188 | `trade_market.ambition_agitation_tick`, `stars.monthly_awards_tick` | | |

Offseason (`end_of_season` 7325 -> playoffs -> `_start_offseason` 10726):

| Line | Call | Notes |
|---|---|---|
| 7350 | `_conduct_vezina_vote` 12176 (`awards_race.gm_vezina_ballot`, human ballot via `awards_ceremony.collect_human_vezina_ballot`) | |
| 7358 | `_update_player_reputations` 12268 -> `_calculate_season_awards` 13759, `rs.update_player_reputation`, `accolades.bank_accolade` | guard `_reputation_updated_for_season` (transient) |
| 7366 | `rs.decay_gm_respect(league)` (also at the trade deadline, 8121) | |
| 10743 | `_update_offseason_reputations` 17079: `trade_reaction.review_trades`, fan `apply_season_memory`, coach records, staff rep, controversy decay, `captaincy_growth` via `_offseason_player_reputations` 17273 | must precede `league.end_of_season()` |
| 10750 | `season_goals.evaluate_season_goals(all roster+ahl players)` + one news line | |
| 10767 | `_ai_offseason_captaincy_changes` 16041 | skips only `team is user_team` |
| 10787 | `_offseason_board_review` 14545 -> `BoardSystem.season_review` + `season_review.deliver_season_review` | |
| 10853 | `staff_poaching.offseason_staff_poach(league, user_team)` | skips `is_user_controlled` (never set) |
| 10862 | `league.end_of_season()` (game_classes.py:8506): `tick_staff_contracts` 8948, `ai_staff_market_pass` 8964 (poaches again), `decay_rivalries` 9087, `review_rivalries` 9089, `club_finances.rollover_league` 9137 | wipes per-season stats |
| 10871-10890 | `staff_renewals.queue_user_renewal_message` for each `is_human_managed` club | remote clubs get no offers (see traps) |

### 2. Headlines (headlines.py)

- Build: `make_headline(kind, game_date, **kw)` (40) maps kind -> builder, sets `news_ttl_days=7`, `game_date_sent`, `date_sent`. Unknown kind -> None.
- `deliver(app, msg, involved=())` (1050): daily cap `DAILY_HEADLINE_CAP=4` via transient `app._headline_daily` (996). Always `app.add_news(msg.subject)` first (even if no inbox later accepts it). Then for each team in `human_teams(app)`: `copy.deepcopy(msg)`, new uuid id, `is_milestone=is_important=True` when the team's name is in `involved`, `team.inbox.add_message`. Returns False if no copy landed (cap not consumed). It does NOT call `workflow_inbox.stamp_message` (send_email_to_team does).
- `human_teams(app)` (1009): `app.user_team` + teams whose name/abbreviation/name/id matches `app.mp_host.claimed_teams()` (net_host.py:504: connected, handshaken peers only).
- `deliver_chemistry` (1097): line_chemistry -> only the owning human club gets the inbox copy. `deliver_spec(app, {"kind":..., "involved":..., **kw})` (1138) is the usual entry. `drain_sim_headlines` (1151) drains `sim.pending_headlines` (simulation.py:1150, appended 9296: brawls); `drain_bracket_headlines` (1168) drains `bracket._pending_headlines` (playoff_system).
- Expiry: `EmailInbox.prune_expired` (game_classes.py:4461) drops messages with ttl/sent whose age > 7 unless `is_saved` or `is_milestone`.

Headline kinds -> producers (non-archive):

| kind | builder | producer |
|---|---|---|
| line_brawl | 117 | simulation.py:9296 (pending_headlines) |
| line_brawl_quick | 89 | narrative_incidents.py:923 |
| statement_goal | 143 | (only commentary/physicality references; no `deliver_spec` producer found) |
| trade_request | 169 | `_headline_trade_request` 1287 (monthly check) |
| star_injury | 240 | none live (only archived web_ui) |
| blockbuster_trade | 260 | none |
| coaching_change | 277 | dressing_room.py:4367 |
| rivalry_declared | 311 | `announce_rivalry_declaration` 979 (player_context_menu, staff.py:2081, MP 13016) |
| controversial_call | 347 | controversy_system.py:699 |
| media_fine / media_beef / narrative_shutdown | 387/448/472 | media_engine.route_events 2226; narrative_incidents.py:1042 (fines) |
| suspension | 422 | narrative_incidents.py:869 |
| grudge_callback | 666 | game_manager.py:6651 (user games), 10371 (batch, weight >= 60) |
| game_story | 500 | `_narrative_postgame` 8658 (only when `deliver_headlines`) ; league_digest |
| outdoor_pregame / special_event | 798/533 | `_deliver_outdoor_pregame` 8183; outdoor_games.py:388; game_manager 14616 |
| playoff_series_preview | 699 | playoff_system.py:1183 |
| milestone_hit | 952 | milestones.py:351/407 |
| lottery_results / international_results | 822/841 | game_manager 13526, 14412; draft_lottery; expansion_live 1185 |
| line_chemistry / scenario_moment | 886/859 | line_chemistry/mesh/pbp_visual_sim |
| league_digest | 555 | league_digest.py:102 |
| rivalry_pregame | 569 | `_rivalry_pregame` 6907 |
| ahl_story | 640 | ahl_narratives.py:257 |
| trade_speculation | 191 | trade_engine.py:4572 |
| fan_narrative / board_narrative | 582/607 | fan_narratives.py:439/587 |
| ufa_decision | 626 | ufa_consideration.py:754 |

Non-headline use of `deliver`: `_alert_coach_hot_seat` (game_manager.py:8919) wraps a plain EmailMessage in `deliver`.

`monthly_trade_request_check` (1189): for each NHL team (in league order), decay `_gm_grudge` via `captaincy_change.decay_gm_grudge/apply_gm_grudge_effects`, roll `trade_request_risk` (>= 0.45) with chance `(risk-0.35)*0.5*team._room_trade_risk_mult`, set `player.transfer_requested=True`, headline notable players (OVR >= 74 or rep >= 55), fan backlash if `is_fan_favourite`. Breaks out at `TRADE_REQUEST_MONTHLY_CAP=2`.

### 3. News feed (daily_news + add_news)

- `GameManager.add_news` (3339) appends `{'date','story'}` to `news_log` and mirrors to `game_manager.news_stories` (saved, MP-synced); capped at `NEWS_LOG_CAP=500` (3358).
- `daily_news._generate` (5418): RNG `Random(stable_seed(str(date), "daily_news"))` at 5420 (date only, not career seed). `story_arcs.process_day` first; target `randint(3,8)` in season / `(2,5)` offseason; shuffle + weight sort `_GENERATORS` (19 buckets, 5378-5399); each bucket gated by `BUCKET_WINDOWS` via `_window_allows` (R12: import-time `_r12_check_registry` raises on mismatch). Relaxed pass with `RELAXED_WINDOW_DAYS=3` if short. Post-render guard `_story_has_unknown_entity`; `_r14_commit_surfaced` promotes premises; `story_arcs.deliver_followups`. Variety memory `app._daily_news_recent` (transient).

### 4. Media engine (media_engine.py)

State on League (built by `ensure_media_state` 156): `reporters` (3 per `MARKET_PROFILES` club, crc32-seeded names, credibility/fan_approval), `media_narratives` (Narrative), `coach_media_beefs`, `media_fines` (dicts), `media_recent_faces`.

`cover_game(league, home, away, winner, loser, scores, went_ot, game_date, rng=random, tonight_recorded)` (1183) -> `_cover_game_inner` (1211), wrapped in try/except returning partial events. Callers: user path game_manager.py:6822 (skipped preseason) and batch path 10480 (no preseason gate). Steps, home club only:
1. Skip with prob `1 - intensity/110`. Playoff context `_playoff_context` 900; elimination/G7 closes rooms 40%.
2. Interview: `_pick_interviewee` 862 -> `_pick_reporter` 659 -> `_run_interview` 1296 (quote event, R13 gates `_presser_gate_ctx` 416 / `_presser_question_eligible` 558, rare `_run_outburst` 1404 -> fine $2,500/$5,000 appended to `league.media_fines`).
3. `_run_coach_availability` 1557 (stonewall fines, beefs).
4. Regular season: `_maybe_spawn_narrative` 1652 (loser), `_maybe_spawn_context_narrative` 1709 (winner).
5. `_room_leadership_moment` 1832 (intermission rally, morale bumps).
6. Regular season: "front office speaks" `_gm_backing` 1993 -> `gm_public_backing(..., user_triggered=False)` 1873: +3 coach gm_trust, room happiness/morale bumps, narrative heat -20/-15. No human check.

`route_events(app, events, date)` (2217): fine/beef/shutdown -> `headlines.deliver_spec` (`media_fine`/`media_beef`/`narrative_shutdown`; fine on a club in `human_teams` gets `appealable=True` -> `action_type="media_fine_response"`); quote/outburst_room/narrative_*/defense/shield/backing/rally -> `app.add_news(_news_line(ev))`; `narrative_spawn` also `_open_arc_for_narrative` 2149 (story_arcs).

`media_daily_tick` (2008): narrative heat -10/day (`_tick_narrative` 2026; spawned at 45), beefs dropped after 7 quiet days, reporters drift 2%/day to 50.

`resolve_fine_appeal(app, action_data, choice)` (2035): appeal = 25% halve (min $1,000); accept; updates ledger record; stamps `responded/outcome`. Called from native inbox `_fine_respond` (native_ui/screens/inbox.py:2968), delegate (assistant_gm_delegate.py:417), sim_to_date.

### 5. Legacy MediaSystem (media_system.py)

`GameManager.media_system = MediaSystem(self)` (game_manager.py:1359), level from settings (1196). `process_game_result` (called 9362 with the user game_result) -> `media_events` dicts (never read by any screen). `process_signing` (5726) / `process_trade` -> `pending_events` (MediaEvent) read by native media_center.py. `handle_media_response` (446) -> `_apply_media_consequences` (gm_reputation, journalist relationship) + `run_press_cascade` (142) -> `dressing_room.cascade_on_press` 1665 (the only morale payment). Only `storylines` are saved (`_serialize_media_storylines` save_load_system.py:2633).

### 6. Pressers and team talks (manager_career + game_manager_inbox)

- Post-match: `_career_after_user_game` (game_manager.py:7779), user games only, non-preseason: `board.record_result`, `profile.record_result(is_playoff=False)`, +/-5 morale, +/-3 happiness to the whole roster, sack check, then if `_career_prompts_allowed` (7881: not bulk, prompts on, not sacked) `manager_career.build_postmatch_presser` (2531) -> `send_email_to_user` with `action_type="postmatch_presser"` (SOFT, never blocks).
- Pre-match presser: `build_prematch_presser` (2062) is only called by the Manager screen (native_ui/screens/manager.py:1499). The game-day bundle (`action_type="game_day"`) has an inbox renderer (inbox.py:2394) but no producer in native: `GameManager._maybe_open_game_day_bundle` (3048) returns False and native `_notify_game_day_bundle` (main_window.py:7690) returns False.
- Answers: `_career_apply_press_answers` (game_manager_inbox.py:153): roster morale capped +-3 per presser in total, board via `apply_press_board_effect` (monthly cap), fans `nudge_fan_sentiment(total_fan*2.5)`, `career.press_history`. MP clients route via `_presser_route_mp` (206) -> `press_conference` action.
- Team talk: `_career_team_talk` (7887, pre-game in the user quick-sim branch 6618) and `_answer_bundle_team_talk` (inbox 352, one-shot `talk_chosen`) -> `manager_career.apply_team_talk` (2668). Separate mechanic: `dressing_room.give_talk(team, tone, context, speaker)` (1775), used by MP `team_talk` (game_manager_mp.py:3754) and morale.py; AI/auto talks via `consume_pregame_boost` (quick_sim.py:1507) / `apply_pregame_talks` (simulation.py:3307).

### 7. Narrative incidents and the ledger

`_narrative_postgame` (game_manager.py:8599), called from the Watch path (6604, `roll_incidents=False`), quick user path (6757) and batch (10545, `roll_incidents` when engine is not GameSim, `deliver_headlines` only if `user_team` plays):
`narrative_incidents.process_postgame` (629) -> `_roll_incidents` (quick engines: fights/brawls via `rs.fight_probability/brawl_probability/game_tension`, written with `rs.record_game_incident` into `league.rivalries` + ledger), `record_stories` 368, `log_player_moments`, `iconic_games.detect_and_record` -> `apply_incident_consequences` (888: rivalry heat, suspension/fine headlines, DoPS, room morale, `rs.note_scandal`) -> `apply_live_dops_reviews` (1136) -> stories to headlines (user games) or `league_digest.collect_game_stories`.

Ledger: `get_ledger(app)` (86) lazily attaches `app.narrative_ledger` and sets the module global `_ACTIVE_LEDGER`. `NarrativeLedger.record` (481) indexes by pair/player/kind, `MAX_EVENTS` cap -> `_prune_overflow`; `advance_season` (816) archives low-weight events; `callback_candidate` (579) feeds `grudge_callback`; arcs (`open_arc` 620 ...) feed story_arcs. Saved as `narrative_ledger` (save_load_system.py:1486, restored 3676 + `_restore_canonical_ledger` 1751 which calls `set_active_ledger`).

### 8. Fans, crowd, money

- `fan_sentiment`: stored `team.fan_sentiment` (default 60) + `fan_sentiment_date`; `get_fan_sentiment` drifts lazily 1.5/day toward `sentiment_baseline` (79). Writers: `nudge_fan_sentiment` (pressers, trades trade_reaction.py:221, club pricing club_finances.py:653, MP 2323, headlines fan backlash); `tick_fan_sentiment` weekly for the local user only (game_manager.py:14176). `fan_narratives.maybe_fire_fan_narrative/board_narrative` weekly, user only (14183/14192).
- Crowd: `_pregame_atmosphere` (module function game_manager.py:17741, used 6689 and 15033) gathers rivalry heat, fan sentiment (`league.current_date`, set only in `_set_current_date` 13453), favourites, simmering hate -> `arena_atmosphere.pregame_crowd` (41). Live: `live_crowd_update` (235) on goals in both sims; `crowd_effects` (283) -> (home_mult, away_mult), base 1.020/0.985. `fan_narratives.fanbase_crowd_layer` applied in quick_sim only (1415/1488).
- `club_finances`: one dict `team.club_finances` (`ensure_finances` 358). Home gates booked idempotently by `record_home_gate` (513) from game_manager 8988 (user), 10521 (batch), playoff_system 1543. `monthly_tick` (580): revenue/expenses, revenue-sharing pool, cash, `team.board_confidence` +-, pricing sentiment, AI re-price. `board_budgets` (304) reads `team.board_confidence` and writes `player_budget`/`staff_budget` (`apply_board_budgets` 349) at rollover (`rollover_club` 688 via game_classes.py:9137).

### 9. Board and manager career (manager_career.py)

`self.career = CareerState` (restored save_load_system.py:3814; created game_manager.py:17641; headless SimpleNamespace 293). Contains `board: BoardSystem`, `profile: ManagerProfile`, `training: TrainingSystem`, `press_history`, `prompts_enabled`, `career_start_date`.
- Seed: `_process_career_daily` first run -> `auto_expectation(strength)` (>=72 win_cup, >=62 contend, >=52 playoffs, else rebuild), `on_hired` (owner archetype random, patience factor), welcome email.
- `_apply_delta(delta, today_iso, channel)` (308): monthly negative cap -12 (reset when `today_iso[:7]` changes; `big_event` bypasses), 1.5x positives under 25, then `_check_sack` (447: threshold from `EXPECTATIONS[...]["min_confidence_for_sack"]` 15/10/5/0; `can_be_sacked` False or year-one non-disaster floors at threshold+1).
- `record_result` (343): streak (OTL resets to 0), media_heat, crisis deltas (8-loss streak -10, <= -12 disaster, 8-win +5, disastrous start -12), `last_crisis` text.
- `monthly_review(points_pct)` (532) via `_career_board_review` (game_manager.py:16163, first Monday): bands `MONTHLY_BANDS` (133), media heat sting, `consequence_terms()` morale tick, `rs.gm_board_drift` (+-2/mo toward GM stature), "walls closing in" email under 40, sack.
- `request_patience` (579): Manager screen (manager_hub legacy, native manager.py) and MP `owner_meeting` (game_manager_mp.py:1992; host club only runs the board roll, clients get morale +2 with a 120-day cooldown via `exploit_rulings_pd21`).
- `season_review(made, rounds, cup)` (634) via `_offseason_board_review` (14545, `_user_playoff_result`): met +15 / missed -20 (dampened), cup >= +20, `season_number += 1`, patience factor +-, counters reset.
- Other inputs: `record_trade` (trade_reaction.py:225), `record_big_event` (reputation_system.py:7144-7168 via `note_star_signing/departure/scandal`), `apply_press_board_effect`, `apply_media_event` (no production caller found outside the board itself).
- Sack: `_career_handle_sack` (16222) once (`sack_announced`), news + `_ui_notify("warning")`, `prompts_enabled=False`. No game-over beyond that.

Two separate "board confidence" values exist: the user's `career.board.confidence` (int, BoardSystem) and `Team.board_confidence` (float, game_classes.py:5030) used by AI trade reactions, club finances and board budgets for every club including the user's.

### 10. GM stature, respect, feuds (reputation_system.py)

All relationship records live in one list, `league.rivalries` (`_rivalry_store` 3302; saved save_load_system.py:1874, restored 4139). Record: `{a, b, a_name, b_name, kind, intensity, origin, story, date, grudge, career_cost, [user_declared, declared_floor, faced]}`; keys from `_ekey` (("team", name), ("gm", team_name) via `gm_persona` 3395, players by id).
- Kinds: team_team, fan_player, gm_gm (personal heat), gm_respect (pairwise respect, default 50), coach, etc. `add_rivalry` (3308) max-merges; `_bump_gm_respect` (6620) accumulates.
- Seeding on new career: `_seed_regional_rivalries` (game_manager.py:1292) -> `seed_regional_rivalries` 3805 + `seed_gm_respect` 6652 (stable_seed per pair, 25-85).
- `gm_stature(team)` (6522) = GM staff `career_reputation` (seeded) + tenure (<=5). Consumers: trade greed `gm_trade_greed_mult` 7010, FA `gm_fa_accept_delta` 7055, ask `gm_ask_premium` 7083, staff `gm_staff_accept_delta` 7096, board `gm_board_drift` 7224, screens gm_relationships.py / manager.py.
- Writers: trade_reaction (`record_gm_dealing` 6824, `record_fleece` 7175), offer sheets (`record_offer_sheet` 6310), `record_trade_outcome` 7185, scout tip payoffs. Decay: `decay_gm_respect` (6941) at deadline (8121) and season end (7366); `decay_rivalries` (3356, skips gm_respect) in `League.end_of_season` 9087.
- Declared rivalries: `declare_rivalry` 3460 / `renounce_rivalry` 3528 (`MAX_DECLARED_RIVALRIES=2`, `DECLARE_COOLDOWN_DAYS=30`, 3415); GM versions `declare_rivalry_for_gm` 3744; MP `declare_rivalry`/`renounce_rivalry` -> `_apply_rivalry_action` (game_manager.py:13009) + headline.

### 11. Dressing room, morale, room politics

- State `team.dressing_room` dict (`ensure_dressing_room_fields` 92: mood_log, practice_plan, captaincy_crisis, coach_hot_seat_surfaced, arrivals, ...; also backfills the AHL front office via `rs.ensure_ahl_front_office`). `team.dynamics_log` via `rs.record_team_event` 1874 (capped 100, saved).
- Player fields used: `morale`, `happiness`, `playing_time_concern`, `transfer_requested`, `controversy`, `reputation`, `influence`, `_gm_grudge`.
- Cascades: `cascade_on_arrival` (746; signings/trades/claims from ai_team_management, ufa_consideration, game_manager 2944/3199/5697, rfa, MP 814), `cascade_on_trade` (1534, trade_engine 4670), `cascade_on_press` (1665), `auto_press_response` (1725, trade_engine 4757 for AI).
- Weekly (Sunday): `user_room_politics_tick` (3973): runs the stored practice plan once per week (`_practice_already_ran` 3113 -> `run_weekly_practice` 3142), flags `captaincy_crisis`, returns `coach_hot_seat_check` (4811) -> `_alert_coach_hot_seat` (game_manager.py:8919, one per episode via `coach_hot_seat_surfaced`). `ai_room_politics_tick` (4858): `auto_weekly_practice` 3335, `auto_resolve_crisis` 3610, fill empty chair `_ai_hire_from_interviews` 4378, `ai_coach_evaluation` 4709 (may fire the coach).
- User actions (native morale.py): `resolve_captaincy_crisis` (3463), `fire_coach` (3726: coach to `COACH_CAROUSEL` and `league.free_agent_staff`, `rs.record_firing`), `coaching_candidates` 3805, `hire_coach` (3858 -> `coach_season_meeting.on_coach_hired(team)` with no gm), rs `apply_bag_skate/inspiring_speech/great_practice` (1965-2129), `advise_coach` 2275, `set_line_control` 2459. MP: `_apply_morale_action` (game_manager.py:12619) covers advise_coach, unfeature_player, team_event (incl. `gm_backing` user_triggered), set_line_control.
- Happiness: `manager_career.update_player_happiness` weekly for user_team (14153), `check_squad_concerns` (14236), `chat_with_player` (manager.py:2260).

### 12. Staff morale and assistants

`staff_morale_tick(team, win_pct, ctx)` (220): monthly, deterministic, morale closes `TICK_PULL=0.35` of the gap to `morale_target` (135); float kept in `staff._morale_float`; crossing `CRISIS_LINE=30`/`SPARK_LINE=75` emits news (user club only). Consumers: `morale_factor` (267, 0.90-1.10) in coach_practice.coach_drill_rating 347; `head_coach_morale_factor` (276) in parity_engine 142. `assistants_monthly_tick` (assistant_coaches.py:189) drifts `assistant_effect`; `assistant_development_deltas` feeds prospect_development 1130; `on_assistant_hired` from free_agents screen 727.

### 13. Captaincy

- Opening night: see calendar. `_ensure_captaincy` (game_manager_captaincy.py:84) auto-picks by leadership/tenure, never goalie (`_cap_letter_is_goalie` 172), keeps a valid captain. User: preseason -> `_captaincy_choice_pending` reminder; regular -> `_require_captaincy_choice` (339) blocker. Fantasy draft defers via `_fantasy_draft_captaincy_deferred` (saved, save_load_system.py:1428).
- Voluntary change: picker -> `_validate_captaincy_pick` (216) -> `captaincy_change.letter_change_error` (407) -> `_persist_captaincy_pick` (276) -> `apply_letter_change` (439): cooldown `LETTER_CHANGE_COOLDOWN_DAYS=30` (stamp `team._captaincy_last_change`, saved 2371), deposition `assess_deposition` 113 -> `roll_tier` 180 -> `apply_deposition` 248 (morale/happiness/grudge/trade request), alternates -3 morale, tenure reset. MP: `_mp_set_captaincy` (game_manager_mp.py:2917).
- AI torch-passing: `ai_consider_captaincy_change` (537) rare (35% after strict gaps), skips the Cup champion.
- Growth: `_offseason_player_reputations` (game_manager.py:17273) -> `apply_captaincy_growth` 241, `apply_mentorship_growth` 136, `cup_captain_rep_bonus` 349, `stamp_legendary_captain` 423. Grudge repair `clear_the_air` (587) has only the legacy Tk caller.

### 14. Coaches

- Season meeting: triggers `on_training_camp` (Sep 1, 4979), `on_fantasy_draft_complete` (native fantasy_draft.py:525), `on_new_save` (game_manager.py:1158 settings apply, 2249 `set_user_team`), `on_coach_hired` (2160 staff signing, dressing_room 3962). User club: `arm_season_meeting` (349) sets `team.season_meeting_pending` + context; `season_meeting_blocker` (965, appended in game_manager.py:3893) blocks Continue until the native season_meeting.py screen calls `store_mandate` (875). AI: `_maybe_resolve_ai` -> `resolve_ai_season_meeting` (1251). `store_mandate` writes `team.season_mandate`, moves coach `gm_trust` (seal delta or full `compute_meeting_trust_delta` 793), and `apply_mandate_downstream` (848): `team.line_control`, `tactics.set_tactics_control`, `tactics.apply_identity_preset`. Delegate: `assistant_gm_delegate` season_meeting auto action (undoable).
- Check-ins: `maybe_arm_checkins` (380) daily; expire all in postseason; per club `_maintain_team` (412): needs `season_mandate.meeting_done`; user arms the latest crossed quarter (`arm_checkin` 296, non-blocking), AI resolves every crossed quarter (`resolve_ai_checkin` 821 -> `complete_checkin` 715 -> gm_trust delta, history in `mandate["checkins"]`). UI: native coach_checkin.py:857 -> `complete_checkin(per_beat_applied=True)`. MP: `coach_checkin` action -> `_mp_coach_checkin` (game_manager_mp.py:905).
- Role requests: user `request_role` (89) from morale.py:305 (no MP action); pre-game `quick_sim._apply_coach_role_requests` (quick_sim.py:675): AI clubs (`not team.is_user_team`) `ai_gm_role_requests` (320) then `apply_role_requests` (204) for everyone; spatial engine 382 applies too.
- Records: `_update_offseason_reputations` -> `coach_records.playoff_result_for_team` (61) + `record_staff_season` (106) -> `staff.career_record`; `accolades.bank_accolade(staff, "jack_adams"/"stanley_cup")`.

### 15. Staff contracts, renewals, poaching

`League.end_of_season` -> `tick_staff_contracts` (game_classes.py:3089): decrement `contract_years`; expired user staff (`_is_user_team` 3053: league.user_team or is_user_team flag) held in `league.staff_renewal_offers` (`_stash_renewal_offer` 3066); AI decides via `ai_renew_staff_decision`; head-coach vacancy promotes an assistant. Then `_start_offseason` queues `queue_user_renewal_message` (staff_renewals.py:78, `action_type="staff_renewal"`, 14-day window) per human club; answers `apply_staff_renewal_decision` (game_manager.py:3562) -> `staff_renewals.apply_renewal_decision` (136); MP `staff_renew` (game_manager_mp.py:3533). Undecided offers walk at the next season's first advance (`resolve_pending_renewals` 201). Poaching: `offseason_staff_poach` (127) before `end_of_season`, and again inside it through `staff_market.ai_staff_market_pass`.

### 16. Season goals, review, awards, milestones

- Goals: stored on the player (`set_season_goal` 120: one goal type per team, `player.season_goal`), September AI auto-set / human prompt (`daily_season_goals_tick` 480), payoff `evaluate_season_goals` (258; hit: +4 to two attributes, +5 potential, +10 morale; miss -5 morale; idempotent via `player.season_goal_history`). MP `set_season_goal` -> `apply_season_goal_action` (587). Human per-club goal report `evaluate_league_season_goals` (524) has no caller.
- Season review: `deliver_season_review(app)` (1388) builds a card for every NHL club (`build_review` 1122: header, story, standouts, rookies, awards, prospects, discipline, mandate, stars, leadership, transactions, media/fans/owner/room scores, rivalries, injuries, storylines, milestones, history), archives to `team.season_reviews` (`_archive_review` 1349), emails only the local user (`_email_review` 1371), `_record_season_stories` into the ledger.
- Awards: `_calculate_season_awards` (game_manager.py:13759) from `awards_race.*_race`; banked by `_update_player_reputations`; stored `league.season_awards_history`; ceremony screen reads `awards_ceremony.build_ceremony_data` (143). Monthly awards `stars.monthly_awards_tick` (533). Three stars `stars.record_game_stars` (263).
- Milestones: `_milestone_pregame` (5881) -> `scan_watches` (61), `watch_teams_tonight` (crowd flag `_milestone_watch_teams`), chase copy; `_milestone_postgame` (5867) -> `check_hits` (310) -> `record_milestone_hit` (342: ledger + `milestone_hit` headline). Idempotency `league._milestone_celebrated` (saved 2071).

### 17. Expansion and relocation (expansion_live.py)

Commissioner UI only (native gm_options.py:444 `run_expansion(..., mode="auto")`, 481 `relocate_live`); no MP action. `run_expansion` (1109): season underway -> `queue_expansion` (1060) into `revolutionary_state["expansion"]["pending"]`; else `execute_expansion` (887: protection lists `build_protection_lists` 544 auto by value, overrides only if passed, expansion draft, new club with staff/cap/picks/AHL shell, schedule rebuild). Queued plans apply at `League.generate_schedule` (game_classes.py:5907-5930) via `apply_pending_expansion` (1094). `relocate_live` (1130) renames in place and rewrites standings, player team stamps, draft picks, trade blocks, lottery rows and expansion history. Load: `migrate_expansion_state` (1218, save_load_system.py:4663).

### 18. Assistant GM delegate

`plan_for(game, blocker)` (158) -> published plan/availability; `run_delegate(game, blocker)` (699): snapshot, run `blocker["auto_action"]` or `_synthesized_auto` (fantasy/entry draft completion, salary floor, dress minimum, `resolve_inbox_decision` 362 with fixed defaults: decline trades, qualify RFAs, keep buyouts, renew staff 2 years, accept fines, ...), diff, re-check `game.get_continue_state()`, news line, optional undo (`UNDOABLE_IDS`). Auto actions attached by `attach_auto_actions` (219) from game_manager.py:3923/3996. Called from native main_window.py:7955-8040 and sim_to_date.py:236-259, locally (no MP routing).

## State

| Where | Field | Written by | Saved? |
|---|---|---|---|
| GameManager | `career` (CareerState: board, profile, training, press_history, prompts_enabled, career_start_date, sack_announced) | section 9 | yes `career_data` (save_load_system.py:1509-1530, restore 3802-3814) |
| GameManager | `news_log`, `news_stories` | add_news, direct appends | news_stories yes; capped 500 |
| GameManager | `narrative_ledger` | get_ledger | yes (1486) |
| GameManager | `_headline_daily`, `_daily_news_recent`, `_milestone_watches`, `_milestone_watch_teams`, `_captaincy_checked_phase`, `_renewals_resolved_year`, `_reputation_updated_for_season`, `_season_review_board` | | no (transient) |
| GameManager | `media_system` (storylines, pending_events, media_events, gm_reputation, journalists) | section 5 | storylines only (2633/2715) |
| League | `reporters` | ensure_media_state | no (rebuilt deterministically; credibility/approval reset) |
| League | `media_narratives`, `coach_media_beefs`, `media_fines`, `media_recent_faces` | media_engine | yes (2093-2098, 2017; restore 4219-4240, 4390) |
| League | `rivalries` (all rivalry/respect/heat/fan-hate records) | reputation_system | yes (1874 / 4139) |
| League | `awards_processed_seasons` | nothing live (accolades.mark_season_awards_processed has no caller) | yes |
| League | `_milestone_celebrated`, `_milestone_carryover_noted`, `season_awards_history` | milestones / awards | first two yes (2071-2076) |
| League | `staff_renewal_offers` (list of {team, staff} object refs) | tick_staff_contracts | no |
| League | `free_agent_staff` | fire_coach, releases | yes (2042) |
| module | `dressing_room.COACH_CAROUSEL` | fire_coach, carousel | yes (`_serialize_coach_carousel` 2915 / restore 2929) |
| module | `narrative_ledger._ACTIVE_LEDGER` | get_ledger / restore | pointer |
| League | `revolutionary_state["expansion"]` (pending, history, relocations) | expansion_live | yes (`revolutionary_state`) |
| Team | `fan_sentiment`, `fan_sentiment_date`, `fan_sentiment_trail`, `club_finances`, `board_confidence`, `player_budget`, `staff_budget`, `bonus_spent`, `owner_meeting_cooldown_until`, `team_talk_log` | sections 8/9 | yes (2143-2176) |
| Team | `dressing_room`, `dynamics_log`, `iconic_games`, `line_control`, `season_mandate`, `season_meeting_pending/context`, `checkin_pending/quarter/context`, `board_expectation`, `_captaincy_last_change`, `_season_goals_prompt_year/_auto_year`, `is_user_team`, `is_human_managed`, `win_streak` | | yes (2232-2375) |
| Team | `season_reviews`, `fan_goodwill_seasons`, `fan_losing_streak`, `media_games_covered`, media moment clocks, `_recent_drama`, `_room_trade_risk_mult`, `checkin_draft`, `head_coach` (ad hoc), `staff_contract_news` | | no (not in the `_serialize_team` whitelist) |
| Player | `morale`, `happiness`, `captaincy`, `captain_tenure_years`, `alternate_tenure_years`, `_gm_grudge`, `transfer_requested`, `season_goal`, `season_goal_history`, reputation/controversy + histories, `career_accolades` | many | yes (`_serialize_player` dumps `__dict__`) |
| Staff | `gm_trust`, `morale`, `_morale_float`, `assistant_effect`, `career_reputation`, `reputation_history`, `career_record`, `career_accolades`, `contract_years`, `years_with_team` | many | yes (`_serialize_staff` dumps `__dict__`) |

## Extension points

New headline kind:
1. Builder `_x_headline(game_date, **kw) -> EmailMessage` in headlines.py; register in `make_headline` builders (40-77).
2. Producer calls `headlines.deliver_spec(app, {"kind": "x", "involved": (team_name,...), ...})`; pass team names in `involved` so those clubs get a milestone copy.
3. If the headline carries a decision: set `action_type`/`action_data` in the builder, add the window to `workflow_inbox.DECISION_WINDOWS`, a renderer in native inbox.py (dispatch dict near 2394), an MP action in `multiplayer/protocol.py SUPPORTED_ACTIONS` + host handler, and a default in `assistant_gm_delegate.resolve_inbox_decision`. Remember `deliver` copies to every human inbox.

New daily news bucket:
1. Generator `fn(app, game_date, rng) -> [str]` in daily_news.py using `_recent_ok/_mark_recent`.
2. Add to `_GENERATORS` (5378) and to `BUCKET_WINDOWS` (import raises on mismatch, `_r12_check_registry` 5336).
3. Tests: tests/test_r12_date_aware_gates.py pattern.

New media_engine event:
1. Emit `{"kind": "...", ...}` into `events` inside `_cover_game_inner` or a `_run_*` helper.
2. Route it in `route_events` (2217) and render in `_news_line` (2263).

New board input:
1. Add a method on `BoardSystem` that calls `_apply_delta(delta, today_iso, channel=...)` (use `big_event` only for discrete events that should bypass the monthly cap); always pass today's ISO date.
2. If it needs persistence, add the field to `__init__`, `to_dict` (679) and `from_dict` (714).
3. Call it from the game_manager flow; guard for the headless SimpleNamespace career (game_manager.py:293).

New presser question: add to the banks in manager_career.py (`_situational_postmatch` 2324, prematch/postmatch banks 1799-2581) with `when` gates `_presser_when_ok` (2008) and effects `morale_effect/board_effect/fan_effect`; tests/test_v93_presser_hub_respect.py and test_r13_presser_expansion.py.

New coach-room or morale action (user + MP):
1. Logic in reputation_system / dressing_room taking `(team, coach, roster)`.
2. Native button in morale.py.
3. MP: add to `SUPPORTED_ACTIONS` (protocol.py:217), handle in `_apply_morale_action` (game_manager.py:12619) or a new `_mp_*` handler, validate ownership and one-shot.

New per-team persistent field: add a Team dataclass field (game_classes.py ~4814-5060), add it to `_serialize_team` (save_load_system.py:2125) and `_restore_team` (4984). Without both it silently resets on load.

New coach-meeting/check-in beat: add the delta function next to `trust_*_delta` (coach_season_meeting.py 542-790) or `checkin_*_delta` (coach_checkins.py 575-683), include it in `compute_meeting_trust_delta` / `compute_checkin_trust_delta` (AI parity), and the native screen (season_meeting_helpers.py / coach_checkin.py).

## Invariants and rules

- AI systems must skip every human-managed club: use `game_classes.is_human_managed(team)`. `dressing_room.is_user_team` (116) and `coach_season_meeting._is_user_team` (257) only know the local user. Note `is_human_managed` returns False while `team._bulk_ai_run` is set (bulk/auto-advance day).
- MP host is authoritative: every client decision here must be an action in `multiplayer/protocol.py SUPPORTED_ACTIONS`, validated and applied once on the host (press_conference, team_talk, set_captaincy, coach_checkin, staff_renew, set_season_goal, owner_meeting, advise_coach, team_event, declare_rivalry...). Inbox decisions are one-shot on persisted `action_done`/`decided` (tests/test_inbox_oneshot_guards.py).
- No player or staff attribute editing by the user. Season-goal payoffs and captaincy growth are game mechanics, not editing (tests/test_no_attribute_editing_no_composites.py).
- Morale caps: a whole presser moves roster morale at most +-3 (tests/test_v93_presser_hub_respect.py::test_postmatch_six_questions_cap_at_plus3, ::test_bundle_presser_total_cap); media answers pay morale only through `cascade_on_press` (tests/test_signing_media_single_pay.py).
- Board: monthly negative cap -12 per month except `big_event`; sack threshold follows expectation; year-one honeymoon (tests/test_floor_board_deadlock.py covers the spending gate).
- Verb farming: MP owner meeting 120-day cooldown (tests/test_laneD_v97_verb_farm.py); declared rivalry cap/cooldown (tests/test_rivalry_captaincy_swap_guard.py).
- Delegate reports and undo (tests/test_assistant_gm_delegate.py); coach role requests (tests/test_coach_role_requests.py); club finances economics/save (tests/test_club_finances.py); story arcs / reporter attribution / date gates / premise memory (tests/test_r10_story_arcs.py, test_r11_reporter_attribution.py, test_r12_date_aware_gates.py, test_r14_crossref_memory.py); daily news buckets (tests/test_r8*_*.py); trade reactions (tests/test_trade_reactions.py); captaincy handlers stay on GameManager and game_manager.py stays under the size ratchet (tests/test_item10_delete_debt.py).
- Untested: headline fan-out (`human_teams`/`deliver`), media_engine.cover_game effects, BoardSystem monthly/season flow, season meeting and check-in AI/human split, staff renewals in MP.
- Headlines must stay rare: `DAILY_HEADLINE_CAP=4`; routine volume goes to daily_news (feed only).
- Everything in the "before `league.end_of_season()`" group must keep running before 10862; it reads stats the wipe destroys.

## Known traps

Human/AI split (rule violations):
- media_engine.py:1284-1291, 1993: `_gm_backing` speaks for the home club with no human check: posts a GM quote, +3 coach gm_trust, room morale/happiness, for the local user and MP clients alike.
- coach_checkins.py:405 passes `t is ut`; coach_season_meeting.py:257 `_is_user_team` ignores `is_human_managed`; captaincy `_ai_offseason_captaincy_changes` skips only `team is user_team` (game_manager.py:16058); quick_sim.py:682 role requests skip only `is_user_team`; opening-night `_opening_night_captaincy_check` auto-repairs letters for every club that is not the local user (game_manager_captaincy.py:325-337). MP clients get AI mandates, AI check-ins, AI torch-passing, AI role requests and auto-named captains.
- staff_poaching.py:139,155 skip `is_user_controlled`, which nothing sets; game_classes.py:3053 `_is_user_team` makes remote clubs' expiring staff AI-decided, so the MP renewal message for them has no offers.
- headlines.human_teams (1009) only sees connected clients (`claimed_teams` = handshake_done peers). A disconnected human club misses every headline and its fines are not appealable.
- `deliver` gives every human inbox a copy. So `_alert_coach_hot_seat` (game_manager.py:8919) sends "Hot seat: X" about one club to all humans; and an appealable `media_fine_response` for one club lands in every human inbox, where `workflow_inbox` (57: 7-day window, sent+window fallback) can turn it into a Continue blocker for a different club's fine. By code reading; not reproduced.
- The hot-seat alert consumes the daily headline cap; if the cap is full the alert is dropped but `coach_hot_seat_surfaced` was already set (game_manager.py:8905-8907), so it never re-fires that episode.
- No MP routes exist for: season meeting `store_mandate`, fine appeal, captaincy crisis resolution, `request_role`, `set_expectation`, expansion/relocation, delegate. On a client these run on local state and diverge from the host.
- Career layer is host-only: MP clients have no BoardSystem, no post-match presser, no monthly review (`_mp_owner_meeting` says so).

Silent no-ops / wrong reads (verified or re-checked at these lines):
- media_engine.py:227-236 `_captain_of` reads `p.role`; players carry `captaincy == "C"`, so it always returns None (captain interviews, rally speaker, leadership narratives off).
- coach_records.py:92 reads `s.name`; series use `round_name`. Every non-champion is "Missed playoffs", so playoff rounds won feed 0 into reputation/captaincy growth.
- headlines.py:1267-1272 `_team_win_pct` (and assistant_coaches.py:178-184, reputation_system.py:1401) read `team.otl`; Team has `ot_losses`.
- native_ui/screens/dressing_room.py:125 calls `_dr.give_talk(game, team, tone)`; the signature is `give_talk(team, tone, context, ...)` (dressing_room.py:1775). The exception is swallowed.
- game_manager.py:17781 `_pregame_atmosphere` calls `is_fan_favourite(home_team, _p)` with the arguments reversed (signature `is_fan_favourite(player, team)` 4105). Verified: it returns False and writes player reputation fields (`reputation`, `controversy`, `controversy_history`, ...) onto the Team object. Fan-favourite crowd buzz never fires.
- game_manager.py:17113-17131: fan season memory builds playoff teams from `bracket.rounds` (PlayoffBracket has `playoff_series`/`ROUND_ORDER`, no `rounds`) and names from `_t.name` (Team has no `name`; verified `getattr(team,'name',None)` is None). Every club gets `fan_losing_streak += 1` every season and Cup goodwill is never set; both fields are also unsaved.
- fan_sentiment.py:184-285 `expectation_adjusted_baseline`, `signing_tier_for`, `nudge_for_signing`, `nudge_for_coaching_change` have no callers.
- `team.head_coach` does not exist except where `hire_coach` sets it ad hoc: `staff_morale.head_coach_morale_factor` returns 1.0, monthly development gets `coach=None` (game_manager.py:2585), controversy decay gets no coach (17285). Use `reputation_system._head_coach_of(team)`.
- `league.current_date` is set only in `_set_current_date` (game_manager.py:13453); `_pregame_atmosphere` reads fan sentiment with it, so drift is skipped when it is stale/None.
- media_system: `game_result` passed at 9362 lacks won/goals keys (every question takes the loss branch); `media_events` is never read and grows with full result dicts (9122-9128); `_generate_signing_media_event` calls a 2-arg helper with 3 args; `MediaEvent.deadline/auto_handled` unused; `gm_reputation`, journalists and `pending_events` are not saved.
- `ManagerProfile.titles_won/playoff_appearances/seasons_managed` are never incremented; `profile.record_result` always gets `is_playoff=False` (game_manager.py:7793). Playoff games never reach `board.record_result`.
- `BoardSystem.season_review` calls `_apply_delta(delta, "")` (manager_career.py:652): with no date the month key is not reset, so if the last month already hit -12 the season-end -20 is absorbed. Crisis deltas call `_dampen_negative(-10, "")` so the patience window is ignored.
- `set_expectation` (manager_career.py:232) is callable any time from the Manager screen (native manager.py:482), no lock, no MP route: switching to "rebuild" makes the season review always "met" and drops the sack line to 0.
- Two board confidences (`career.board.confidence` vs `Team.board_confidence`); club finances budgets for the user's club read the Team float, not the career board. The Team field comment points at a `board_confidence.py` that does not exist (game_classes.py:5028). `Team.board_expectation` ("bubble_team") is never written in live code, so `resolve_ai_season_meeting`'s board bend never triggers.
- arena_atmosphere.py:283-318 docstring says both multipliers clamp to [0.97, 1.03]; code clamps home to [0.97, 1.05], away to [0.96, 1.03].
- fan_narratives.fanbase_crowd_layer only in quick_sim (1415/1488), not GameSim/Watch.
- daily_news RNG is seeded by date only (daily_news.py:5420), identical across careers; one-shot story keys are marked before the target cap drops stories, and `_daily_news_recent` is not saved.
- Batch path `cover_game` (game_manager.py:10478) has no preseason gate; only the home club is ever covered; reporters exist only for the 32 `MARKET_PROFILES` names (expansion, relocated and universe-pack clubs get none).
- Narratives start at heat 45 and lose 10/day (media_engine.py:2027), so most die in ~4 days.
- `reporter` is only bound inside `if interviewee is not None` (media_engine.py:1251-1262) but used by the `_run_coach_availability` call at 1264; a NameError there is swallowed by `cover_game` and drops the rest of the coverage.
- Season meeting `store_mandate` with a "YYYY-YY" label falls back to the wall-clock year (`_calendar_year` coach_season_meeting.py:182, used at 898); `arm_checkin` also falls back to `date.today().year` (308).
- coach_checkins `_maintain_team`: a superseded quarter is not recorded, so the pending quarter can flip between quarters day to day.
- coach_role_requests.py:~296-304 scratch cover can pick a goalie to dress at forward.
- captaincy_change `clear_the_air` (587) only reachable from the dead Tk view; `assess_deposition` ignores `talked`. dressing_room `resolve_captaincy_crisis` (3463) writes `captaincy` directly, bypassing `apply_letter_change` cooldown/tenure rules.
- `fire_coach` adds to both `COACH_CAROUSEL` and `league.free_agent_staff`; `hire_coach` removes only from the carousel (double availability).
- `monthly_trade_request_check` breaks the team loop at the cap (headlines.py:1209), so later teams skip grudge decay and the `_room_trade_risk_mult` reset; earlier teams in list order get requests first.
- `headlines._headline_trade_request` (1317-1338): the fan-backlash block and `deliver` are dedented out of `if msg is not None` (harmless: `deliver` rejects non-EmailMessage).
- `deliver` bypasses `workflow_inbox.stamp_message`; headline decisions rely on `game_date_sent` from `make_headline` for their deadline.
- `prune_expired` runs only on `self.user_team.inbox` (game_manager.py:5098); other human inboxes on the host never expire headlines.
- staff: `league.staff_renewal_offers` holds object refs and is not saved; a save/load between rollover and the first advance loses every pending renewal (staff stay employed at 0 years). `resolve_pending_renewals` closes cards only in `league.user_team`'s inbox (staff_renewals.py:231). Poaching runs twice per offseason (10853 and inside `end_of_season` 8964).
- season_goals `evaluate_league_season_goals` (human inbox reports) has no caller; the live call passes no `season_year` (10755).
- accolades `apply_major_award_bump`, `season_awards_processed`, `mark_season_awards_processed` have no callers; `awards_processed_seasons` is saved but never written. The real once-per-season guard is the transient `_reputation_updated_for_season`.
- Unsaved Team fields that look persistent: `season_reviews` (League History > Season Reviews empties after load), `fan_goodwill_seasons`, `fan_losing_streak`.
- Relocation (`relocate_live`) does not rename `league.rivalries` keys/names, narrative-ledger team names, media narratives/fines, reporters' market, `MARKET_PROFILES`/club_finances market lookups, `season_reviews` or decision-journal entries. Expansion UI passes no protection overrides, so the human club's protection list is auto-picked by value.
- assistant_gm_delegate undo (`_snapshot`/`_make_undo`) does not restore team_name, contract_years, league waiver entries or newly created players; delegates run locally on an MP client.
- The legacy Tk views (`dressing_room.DressingRoomView` 2006-2880, manager_hub_window.py, coach_meeting_window.py) are bundled but dead in native; their direct `captaincy`/`squad_status` writes bypass every rule.

## Where to look for X

- Change headline delivery / who gets inbox copies: headlines.py:1009 (`human_teams`), 1050 (`deliver`).
- Change headline copy for a kind: builder table in headlines.py:46-77.
- Daily headline cap / TTL: headlines.py:30-33; expiry game_classes.py:4461.
- Trade requests from unhappy players: headlines.py:1189; risk model reputation_system.py:736.
- Routine news volume or a bucket: daily_news.py:5378 (`_GENERATORS`), windows `BUCKET_WINDOWS` 5275, entry 5418.
- Post-game press: media_engine.py:1211 (`_cover_game_inner`); routing 2217; decay 2008; market profiles 42.
- Fine appeal: media_engine.py:2035; inbox UI native_ui/screens/inbox.py:2968; window workflow_inbox.py:57.
- Post-match presser content: manager_career.py:2531; answer effects game_manager_inbox.py:153; sending game_manager.py:7813-7877.
- Pre-match presser: manager_career.py:2062 (Manager screen native_ui/screens/manager.py:1499).
- Team talk effects: manager_career.py:2668 (inbox/manager), dressing_room.py:1775 (give_talk, MP/morale screen).
- Board confidence, sack rules: manager_career.py:152-680; monthly review caller game_manager.py:16163; season review 14545; sack 16222.
- GM stature/respect/heat: reputation_system.py:6490-7250; screens native_ui/screens/gm_relationships.py, manager.py:1089-1291.
- Rivalries (store, decay, declare): reputation_system.py:3302-3550; seeding game_manager.py:1292; offseason game_classes.py:9087.
- Room morale cascades: dressing_room.py:746 (arrival), 1534 (trade), 1665 (press); weekly politics game_manager.py:8867.
- Coach hot seat / AI firing: dressing_room.py:4811, 4709; alert game_manager.py:8919.
- Coach fire/hire and carousel: dressing_room.py:3634-3966; save 2915/2929.
- Staff morale: staff_morale.py:135/220; caller game_manager.py:2571.
- Assistants: assistant_coaches.py:189; caller game_manager.py:2554.
- Season meeting blocker: coach_season_meeting.py:965; appended game_manager.py:3893; store 875; AI 1251.
- Quarterly check-ins: coach_checkins.py:380-452, 715, 821; UI native_ui/screens/coach_checkin.py:857; MP game_manager_mp.py:905.
- Role requests: coach_role_requests.py:89/204/320; pre-game quick_sim.py:675.
- Captains (opening night, picker, cooldown): game_manager_captaincy.py:315/216/276; captaincy_change.py:407/439; AI 537; MP game_manager_mp.py:2917.
- Leadership growth: captaincy_growth.py:241/136; caller game_manager.py:17340-17401.
- Fan sentiment: fan_sentiment.py:94-148; weekly tick game_manager.py:14176; crowd 17741 and arena_atmosphere.py:41/283.
- Club money / ticket prices / board budgets: club_finances.py:304, 425, 513, 580, 688.
- Staff renewals: game_classes.py:3089 (tick), staff_renewals.py:78/136/201, queue game_manager.py:10871, MP game_manager_mp.py:3533.
- Poaching: staff_poaching.py:127; caller game_manager.py:10853; second pass game_classes.py:8964.
- Season goals: season_goals.py:120/480/258; payoff caller game_manager.py:10750.
- Season review card: season_review.py:1122/1388; caller game_manager.py:14578.
- Awards: game_manager.py:13759 (calculate), 12268 (bank), 12176 (Vezina vote); races awards_race.py; ceremony awards_ceremony.py:143.
- Milestones: milestones.py:61/310/342; hooks game_manager.py:5867/5881.
- Coach career records: coach_records.py:61/106; caller game_manager.py:17160-17240.
- Expansion / relocation: expansion_live.py:1109/1130; UI native_ui/screens/gm_options.py:430-500; rollover hook game_classes.py:5907-5930.
- Delegate: assistant_gm_delegate.py:158/362/699; UI native_ui/main_window.py:7950-8040.
- Narrative incidents and stories: game_manager.py:8599; narrative_incidents.py:629/888; ledger narrative_ledger.py:454.
- Save keys for this chapter: save_load_system.py 1486 (ledger), 1509 (career), 1874 (rivalries), 2017/2093-2098 (media), 2143-2176 (fans/finances), 2232-2375 (team room/mandate/check-in), 2915 (carousel).
