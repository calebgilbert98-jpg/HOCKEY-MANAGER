# 04 Full sim engine (GameSim)

`simulation.GameSim` (simulation.py, 14,652 lines) is the "full" event engine. It runs every user game that is not watched, every batch game in a league whose sim detail is `'full'` (regular season only), every playoff game (`playoff_system.py:1413`), the native "Simulate Game" missed-game path, and the fallback when the legacy Tk visualizer dies. Watch uses `spatial_hockey_engine.SpatialHockeySim`; Quick uses `bulk_event_model.py`; `quick_sim.AdvancedGameSim` is dead (no production caller). `engine_contract` calls this engine `'bulk'`, which is confusing: in that module "bulk" means GameSim, not `bulk_event_model`. One game is a loop of 6-16 s coarse ticks (1 s ticks in high-fidelity mode). Each event tick resolves `ZONE_SUB_EVENTS = 3` zone sub-events. A zone dispatcher (NZ / OZ / DZ handlers) moves possession through battles built on `_battle_margin`. OZ ticks roll a shot gate. A shot runs location, type, quality, shared A/B/C grade, shared block/miss fate, the xG stack, the goalie save model, a personal grade clamp and the scoring-rate slider, then goal, save or rebound. Season stats are written live and flushed at the final whistle inside `run()`.

## Map

| Path | Lines | Role | Key names |
|---|---|---|---|
| simulation.py 1-47 | | imports (player_archetypes, player_traits, position_training, definitions_ledger) | `_hit_magnitude` |
| simulation.py 49-360 | | enums (ShotType, ShotLocation, Zone, ZoneEntryType, SpecialSituation, HitType/HitResult, SaveType, ReboundControl, GameMomentum, TacticalSystem...) | `PerformanceMetric` defined twice (341 and 14629) |
| simulation.py 370-424 | | infractions table and draw | `INFRACTIONS`, `_draw_infraction` |
| simulation.py 425-595 | | scoring constants, scoring-rate resolution | `_GAMESIM_XG_BASE_MULT`, `GAMESIM_SS_EXP`, `_GAMESIM_CONTEST_MULT`, `_GAMESIM_OZ_SHOT_GATE`, `resolve_engine_scoring_rate` |
| simulation.py 597-681 | | stat dict that auto-registers players; PP/PK de-stack | `_AutoRegisterGameStats`, `st_destack_excluded_ids` |
| simulation.py 683-1005 | | class-level tuning levers, regroup episodes, sub-event hazards, OOP factor | `_sub_hazard`, `_start_regroup_episode`, `_familiarity_factor`, `_eff` |
| simulation.py 1006-1868 | | `GameSim.__init__` | |
| simulation.py 1869-2792 | | Stage 6-10 "chemistry/ML" scaffolding (inert; see Known traps) | `_initialize_stage*_systems` |
| simulation.py 2793-3368 | | `run`, final sync, telemetry, dressing room, AI intermission, `simulate_game` | |
| simulation.py 3369-3565 | | period/tick loop | `_simulate_period`, `BACKGROUND_PENALTY_PROB` |
| simulation.py 3567-5109 | | zone dispatch, NZ/DZ/entries, fatigue, line changes, turnovers, icing, offside, clears, cycle, breakout, loose puck | `_resolve_zone_based_event`, `_battle_margin`, `_update_fatigue`, `_should_change_lines` |
| simulation.py 5110-6029 | | cached archetype/tendency/trait/tactics lookups; positional model (rink coords) | `_tactics`, `_ppos_*`, `_shape_positions`, `_emit_skate`, `_faceoff_formation` |
| simulation.py 6030-6265 | | passing | `_attempt_pass`, `_pass_candidates` |
| simulation.py 6323-7381 | | shot creation: location, fate, type, quality, grade, shooter choice, blocked/missed, touch ledger, assists | `_resolve_scoring_chance`, `_roll_chance_grade`, `_award_assists` |
| simulation.py 7382-8314 | | shot on goal, rebounds, possession after shots, saves | `_resolve_shot_on_goal`, `_resolve_rebound_chance`, `_apply_shot_outcome`, `_handle_save` |
| simulation.py 8315-8903 | | faceoffs, manpower situation, formations, situation modifiers | `_resolve_faceoff`, `_get_current_situation`, `_apply_situation_modifiers` |
| simulation.py 8904-9584 | | penalties, coach instructions, punishment orders, fights, brawls, penalty shot, penalty clock | `_resolve_penalty`, `_book_penalty`, `_update_penalties` |
| simulation.py 9585-10050 | | goals, shot stats, analytics logs | `_handle_goal`, `_handle_goal_stat_capture`, `_update_shot_stats`, `_persist_analytics` |
| simulation.py 10051-10642 | | keep-in, OZ play (the shot gate) | `_attempt_keep_in`, `_resolve_offensive_zone_play` |
| simulation.py 10643-10869 | | OT, marathon golden goal, shootout | `_handle_overtime`, `_handle_shootout` |
| simulation.py 10870-11430 | | notables, default lineup, on-ice selection | `_lineup_player`, `_get_on_ice`, `_on_ice_cache_lookup`, `_select_starting_lines` |
| simulation.py 11431-11813 | | goalie pull, empty net, PBP emit | `_pull_eligible`, `_maybe_empty_net_goal`, `_emit_pbp` |
| simulation.py 12046-12693 | | hits, injuries, turnovers | `_maybe_throw_hit`, `_attempt_hit`, `_apply_hit_injury` |
| simulation.py 12694-13201 | | xG base, save probability, rebound control, goalie stats | `_calculate_expected_goal_value`, `_calculate_save_probability`, `_record_goaltender_stats` |
| simulation.py 13294-13403 | | live tactics/manpower/parity xG factors | `_team_tactics_xg_factor`, `_man_advantage_xg_factor`, `_parity_factor` |
| simulation.py 13202-14652 | | Stage 6-9 helpers (mostly dead), Stage 9 AI (runs, near inert), module `simulate_game()` | |
| quick_sim.py 387-760 | 5,834 total | live lineup helpers used by GameSim | `resolve_game_lineup` (549), `flatten_lineup` (412), `user_controlled_lines` (387), `_apply_coach_role_requests` (675), `apply_play_hurt_management` (738) |
| line_chemistry.py 1636-1858 | 1,858 | hot-hand auditions applied in lineup resolution | `hot_hand_auditions` (1636), `_pp2_hot_swap` (1817) |
| six_on_five.py | 376 | 6v5 and 3v3 personnel tilts | `six_on_five_volume` (262), `ot_open_ice_tilt` (343) |
| tactics.py | 2,009 | installed systems, multipliers, intermission AI | `resolve_team_tactics` (1470), `team_tactics` (1010), `set_team_system` (1093), `ai_intermission_adjustment` (1219), `maybe_install_coach_systems` (1165), `SHOT_LIFT` (1464) |
| engine_contract.py | 791 | canonical stat keys, GWG, PIM diff, validation | `sync_canonical_stats` (542), `snapshot_penalty_baseline` (603), `record_goal` (620), `validate_game` (658) |
| attribute_composites.py | 707 | composite ratings and bounded amplifiers | `apply_amplifier` (540) |
| mesh_system.py | 2,684 | shared "one decision" layer: grades, fate, skill composites, clamps | see composites table |
| scenario_composites.py | 934 | scenario battles (almost all unused here) | `onetimer_talent_gate`, `onetimer_archetype_factor` |

Helpers GameSim calls each game (their own chapters own them): `shift_engine` (shift states, changes, ST unit rotation), `deployment_policy` (via shift_engine: line weights, TOI governor), `condition_system` (energy pool), `possession_model.after_shot`, `goalie_pull`, `momentum.observe`, `matchups`, `impact_system`, `parity_engine`, `ot_drama`, `team_clutch`, `scoring_balance`, `goalie_personality`, `injury_data`, `reputation_system`, `dressing_room`, `controversy_system`, `hitting_model`, `arena_atmosphere`, `commentary_micro_events`, `telemetry`.

## How it works

### Entry points and consumers

| Caller | Construct | Runs | Then |
|---|---|---|---|
| `GameManager._process_todays_games` (game_manager.py:6453), user game, not watched | `GameSim(home, away, atmosphere=_pregame_atmosphere(...), league=self.league, high_fidelity=<user game and not bulk/headless>, preseason=is_preseason)` at :6687 | `sim_engine.run()` :6736 | `_narrative_postgame(..., roll_incidents=True)` :6760, `_process_single_game_result(..., stats_from_events=False)` :6795, `headlines.drain_sim_headlines`, media, `_career_after_user_game` |
| batch, league detail `'full'`, not preseason (game_manager.py:11419) | `_simulate_game_full_batch` :15024, `GameSim(home, away, atmosphere, crowd_hype)` :15039, no `league` | `run()` with a `_sniff` PBP listener | returns `(winner, loser, scores, went_to_ot, sim)`; incidents `roll_incidents=_sim_cls != "GameSim"` :10549 |
| playoffs | `playoff_system.py:1413` `GameSim(..., is_playoff=True, series_game, rivalries=league.rivalries, atmosphere, crowd_hype)` | `simulate_game()` (dict) | reads `home_score`/`away_score`, `pending_headlines` |
| native missed game | `native_ui/screens/schedule.py:530` `GameSim(home, away, preseason=...)` | `run()` | `_record_missed_result` (545), `roll_incidents=True` (569) |
| Tk visual fallback | game_manager.py:10257 `GameSim(home, away)` | `simulate_game()` | |
| tools | balance_validate.py:104, validate_sim.py:62, validate_season.py:112, pbp_visual_sim.py:6022 | | |

`run()` returns the tuple `(winner, loser, (home_score, away_score), game_log, notable_events)` (simulation.py:3221). `simulate_game()` (3351) wraps it as `{'home_score','away_score','winner','loser','game_log','notable_events','micro_events'}`. The module-level `simulate_game(home, away)` (14589) returns the tuple. Post-game consumers read attributes straight off the sim. `_process_single_game_result` (game_manager.py:8949) reads `period`, `went_to_overtime`, `went_to_shootout`, `_so_winner`, `_season_stats_flushed`, `_fights_total`, `game_stats`, `team_stats`, `event_log` and `stats` (GameSim has no `stats`; `getattr(..., {})` hides that). It builds the stored `game_result` dict (:9293) with `generator: "full"`.

### Construction: `GameSim.__init__` (simulation.py:1006)

Arguments: `home_team, away_team, is_playoff=False, rivalries=None, series_game=1, crowd_hype=0.0, atmosphere=None, league=None, high_fidelity=False, scoring_rate=None, preseason=False, record_stats=None`. `record_stats` defaults to `not preseason` (1015).

1. Dressing rooms: `DressingRoom(team)` per side (1033).
2. Suspension scrub: `narrative_incidents._scrub_suspended_from_lineup` (1044). This mutates `team.lineup`.
3. `self.rivalries = rivalries or []` (1056). Only the playoff caller passes rivalries.
4. Tactics: `tactics.ensure_team_tactics` and `maybe_install_coach_systems` for both teams (1060-1065). This can rewrite `team.tactics` (see traps).
5. Crowd: `arena_atmosphere.crowd_effects` gives `_crowd_home_mult`/`_crowd_away_mult` (1079-1088).
6. Tension: `reputation_system.game_tension_breakdown` gives `_tension_base`; head coaches come from `team.get_staff_by_role(HEAD_COACH)` (9000).
7. Score, clock and log fields. `_init_situations()` (9160) sets the pregame xG edge per side. `_evaluate_punishment_orders()` (1153) may script an opening brawl. `consume_homecomings` runs (1158).
8. Scoring rate (1195): `resolve_engine_scoring_rate(explicit, league)`, in the order explicit arg, then `league.scoring_rate`, then `scoring_balance._active_scoring_rate`, then settings.json (`get_scoring_multiplier`, mtime-cached).
9. Penalty lists, telemetry counters.
10. **Lineup resolution (1232-1237):** `team.lineup = quick_sim.resolve_game_lineup(team, {"playoffs": is_playoff})`, or `_ensure_default_lineup` if that raises. The resolved dict is written back onto the team (and saved).
11. Zone/possession state, `_init_canonical_instrumentation` (4586), energy mirror dicts, `_shift_states = {}`.
12. Per-game random rolls: `_game_effort[pid] = uniform(...)` by `work_rate` band (1270-1279); `mesh_system.roll_consistency_factors` (1286).
13. `game_stats = _AutoRegisterGameStats()` (1354), keyed by player id, one template row per rostered player (about 140 keys, most Stage 6-10 junk). A missing id auto-creates a row with `'player': None`.
14. `engine_contract.snapshot_penalty_baseline(self)` (1524): a pre-game PIM/penalty snapshot for the per-game diff.
15. `condition_system.reset_game_fatigue(player)` for every roster player (1539); `player_fatigue[pid] = 100`.
16. Goalie state: fatigue 100, positioning, `goalie_personality.new_game_state()`, `goalie_turnovers_left = roll_turnovers(g)`.
17. `team_stats` keyed by **team_name** (1563), then the Stage 6-10 inits (1855-1868; Stage 9 is initialized twice, 1864 and 2269).

### Lineup resolution: `quick_sim.resolve_game_lineup` (quick_sim.py:549)

Precedence:
1. Suspension scrub again.
2. `user_controlled_lines(team)` (387): `team.line_control == 'gm'` plus a stored lineup means the GM's lines are law.
3. Else the stored `team.lineup`.
4. Empty: `best_lines(team)` (59), then `line_chemistry.hot_hand_auditions`, then `_apply_coach_role_requests`, then `apply_play_hurt_management`.
5. Stored but missing `Forwards`/`Defense`/`Goalies`: rebuild nested from `position_training.canonical_lineup_slots`, and fill any still-missing group from `best_lines`.
6. `roster_limits.scrub_team_lineup` (roster_limits.py:2203) replaces invalid slots (injured, off roster, waivers, expired contract, duplicates) with undressed cover and flattens.
7. Coach paths only: `hot_hand_auditions` (line_chemistry.py:1636: unapply, resolve, new auditions, re-apply, then `_pp2_hot_swap`), then `_apply_coach_role_requests` (AI GM requests unless `is_user_team`, then `flatten_lineup`).
8. `apply_play_hurt_management` (738): load management or the `playing_hurt` tag.

Three lineup spellings exist: nested (`Forwards` [[LW,C,RW]x4], `Defense` [[L,R]x3+], `Goalies`, `PP1`/`PP2` {Forwards,Defense}, `PK1`/`PK2`), sim-flat (`F1_LW`, `D1_L`, `G1`, `PP1_F_LW`, `PP1_D_L`...) and native editor keys (`LW1`, `D1..D8`, `PP1_LW`, `PK1_F1`...). `flatten_lineup` (412) makes nested win. `GameSim._lineup_player(team, "F2_C")` (11032) converts the flat key to canonical (`C2`, `D3` for `D2_L`) and reads `position_training.canonical_slot_player`. It then enforces `_dressable`: on roster, not `is_injured`, not suspended, not `season_ineligible`, not `on_waivers`, not IR/LTIR. It also checks `injury_games_remaining`, a field Player does not have (the real one is `games_remaining_injured`). The line_chemistry module's other functions (unit_efficiency, pk_denial_factor, pp_zone_sustenance, pp_look_shares) are called only from dead AdvGS. GameSim's own Stage 6 `self.line_chemistry` is computed but never read by gameplay.

### On-ice selection: `_get_on_ice(team)` (11084)

- The cache key covers period, 15 s and 60 s clock buckets, penalties, score, 4v4 flag, frozen line, pulled goalies, shift unit and `id(team.lineup)` (`_on_ice_cache_lookup` 11277). It does not cover injuries.
- Skater count: regular-season OT (period 4, not playoff) is `3 + min(2, max(0, edge))`, or 4 after an OT penalty expires until the next whistle. Otherwise it is `max(3, 5 - own manpower penalties)`, plus 1 if the team's goalie is pulled.
- Line choice: `shift_engine.get_shift_state(sim, team)` gives `f_line`/`d_pair`; icing uses the frozen line; a home team with `tactic_line_matching == 'Aggressive'` plays top six when down 2+ and bottom six when up 2+.
- Special teams outside reg OT: `PP{n}`/`PK{n}` come from `shift_engine.special_unit_for`, with `st_destack_excluded_ids` (631). Units are read via `canonical_lineup_slots`.
- Fill order: unit players, then `F{line}_LW/C/RW`, then `D{pair}_L/R`, then best-available `overall_rating()` from the roster (excludes penalized, goalies, injured, suspended, ineligible, IR; not waivers), then `_selected_goalie` = G1 or `team.get_starting_goalie()` (unless pulled).
- `_select_starting_lines` (11393) stores `home_on_ice`/`away_on_ice`, hands the puck to a same-position skater if the carrier left the ice, and re-shapes positions.

### Game loop: `run()` (2793) → `_simulate_period()` (3369)

```
run: prime shift directions -> (record_stats False: snapshot every roster PlayerStats.__dict__, plus_minus, penalty_minutes)
  -> reset per-game state -> ot_drama.ot_context (only if league given) -> opening brawl?
  -> dressing_room.apply_pregame_talks / apply_practice_edge
  -> for p in 1..3: [p==3: intermission talk, _reevaluate_punishment_orders, shutout_bid PBP]
        _simulate_period(); [p in 1,2: _ai_tactics_intermission()]
  -> tied: _handle_overtime() (2900); still tied and not playoff: _handle_shootout() (2905)
  -> _check_for_notable_performances -> general injuries (injury_data.roll_general_injury, 2919)
  -> GP credit (dressed F*/D* flat keys + goalies who faced a shot) -> flush shots, PPG/PPA
  -> flush plus/minus + sync_player_stat_mirrors -> hits/blocks flush + roll_defensive_game_stats takeaways (dressed only)
  -> goalie saves/SA/GA/minutes -> goalie W/L (record_goalie_decision) -> _return_all_goalies -> game_end PBP
  -> mesh_system.record_performance (form streaks) -> parity_engine.record_result
  -> _sync_final_team_stats -> _emit_telemetry (telemetry.log_game + _persist_analytics)
  -> engine_contract.sync_canonical_stats(self,'bulk') (3194)
  -> restore snapshot if record_stats False, else _season_stats_flushed = True
```

Per tick in `_simulate_period` (3381-3547):
1. `time_elapsed` is 1 in high fidelity, else `randint(6,16)` (3388). The clock is decremented with no clip at 0.
2. A sudden-death OT score change breaks the loop.
3. HF only: an event accumulator fires an event every `randint(6,16)` seconds (3426-3432). Non-event ticks resolve nothing.
4. Event ticks: `controversy_system.period_controversy_tick` (3439).
5. Every tick: `_update_fatigue(dt)` (3444: drain on-ice, bench recovery toward `_energy_ceiling`, TOI to `player_toi`, `player_toi_seconds`, `game_stats['time_on_ice']`) and `_update_penalties(dt)` (3445).
6. Event ticks: `_analyze_situational_context()` (Stage 9 AI, 3449); `clock % 300 == 0` runs `_update_ml_predictions`.
7. Sub-event loop, `_k = ZONE_SUB_EVENTS` (3469). For each sub: `_sample_canonical_dwell(dt/k)`, then `_resolve_zone_based_event()`, then the delayed-penalty check (the offending team touches the puck or `cap_seconds` passes, then `_whistle_penalty`), then on a possession flip `_maybe_empty_net_goal`.
8. `_maybe_pull_goalies()` (3513), then `_should_change_lines()` (event ticks) or `_unit_mismatch()`, then `_select_starting_lines()`, then `_check_unit_sizes()` (records `unit_violations`).
9. `_spread_tick_timestamps` (stamps and flushes buffered PBP, sets `_pbp_buffering` False); `_emit_skate(force=True)`.

A delayed penalty still pending at the period end is whistled (3550-3553).

### Zone dispatch: `_resolve_zone_based_event` (3567)

- No possession: `_resolve_loose_puck_battle` (5032).
- Background penalty roll: `BACKGROUND_PENALTY_PROB 0.0096 * BACKGROUND_PENALTY_MULT 1.12 * clamp(1 + (73.3 - on-ice mean discipline) * 0.016, 0.45, 1.9)`, sub-hazarded. On a hit it calls `_call_background_penalty` (8904): the defending team 55% of the time, the culprit weighted by `(100 - discipline) * 0.2`.
- NZ: if a regroup episode is in phase `"regroup"`, `_resolve_regroup_sub_event` (902). Else `_resolve_neutral_zone_play` (3686): trap branch (dead), hit chance 0.35, regroup pass 0.35, `_determine_zone_entry_type` (3792), then the carry, dump, pass or chip handler.
- OZ: `_resolve_offensive_zone_play` (10147). A `"ZONE_EXIT"` with possession kept starts a regroup episode (`REGROUP_EPISODES`).
- DZ (possession team in its own end): `_resolve_defensive_zone_play`, then `_attempt_breakout` (4896).

Zone is possession-relative. `current_zone` is the zone from the attacking (possession) team's view; `_refresh_zone_state` (4407) recomputes it from `puck_pos[0]` with blue lines at x=75/125. Home attacks +x (net x=189), away attacks -x (net x=11), rink 200x85. Shots need the shooter at x>=124 (home) or x<=76 (away), else the shooter is re-drawn (6331-6359).

Battles use `_battle_margin(att, def, noise, damp, intercept, bonus)` (3912): `intercept + bonus + (att - def) * damp + U(-n,n) - U(-n,n)`. Margin > 0 means the attacker wins.

| Gate | Site | noise / damp / intercept |
|---|---|---|
| controlled carry | 3938 (skating+deking+puck_handling vs checking+DA+anticipation, energy both sides; +16 per extra man; score-state bonus) | 10 / 0.22 / `CARRY_ENTRY_INTERCEPT -2.0` + regroup bonus |
| dump recovery | 4023 | 12 / 0.10 / -1.6 |
| cycle | 4765 | 16 / 0.16 / 1.2; weak loss (>= -4) starts a regroup |
| zone clear | 4840 | 12 / 0.16 / -1.7; weak win (<= 4) regroups the attackers |
| breakout | 4896 | 12 / 0.16 / -0.6 |
| faceoff | 8389 | 15 / 0.22 / 0.1 (>10 clean win) |
| rebound scramble | 8104 | 10 / 0.14 / -0.7 |

Passes (`_attempt_pass` 6030): completion chance is `54 + passing * OOP * 0.30 + min(dd,10) * 1.2 - pressure_bite`, plus 14 if `safe`, clamped [10, 95/98]. A failed pass gives an interception (`_resolve_turnover`) or a turnover. Every touch is booked in `_touch_ledger` for emergent assists.

### OZ play and the shot gate: `_resolve_offensive_zone_play` (10147)

1. A PK team with the puck clears 65% of the time.
2. The situation is flipped to the attacker's view; `_select_formation` comes from `tactics.team_tactics` pp/pk.
3. Base mix: `shot = _GAMESIM_OZ_SHOT_GATE 0.279`, turnover 0.2, cycle 0.2, maintain 0.3.
4. Tactics: turnover × defender `pressure` (clamp 0.05-0.5); attacker `rush` shifts cycle mass to shots.
5. `_apply_situation_modifiers` (8772). PP: `PP_VOLUME_MODIFIER 1.75 * oppmix * pp_shots`. PK: 0.6 × (0.7 + 0.3 × sh_threat × pp_sh_risk). 4v4 1.15, 3v3 1.25, 4v3 2.6, 3v4 0.5.
6. Score state: `scoring_balance.score_state_volume_mult(period, clock, diff) ** GAMESIM_SS_EXP`.
7. Tactics: `sqrt(att.pace * def.pace) * att.shot_vol * tactics.SHOT_LIFT (1.38)`; on the PP, × `(2 - def.pk)`.
8. `mesh_system.mesh_chance_factor` (10290) and `shift_engine.shift_fatigue_mult` (10302).
9. Setup passes: 0-3 on the PP, 0-1 on the PK, else by `_team_tactical_system` (legacy `tactic_even_strength`), adjusted by carrier tendencies and thinned by 1/k. Each pass can end in a turnover or a 0.12 hit. If the puck left the zone, `_attempt_keep_in` (10051) decides; a failed keep-in returns `"ZONE_EXIT"`.
10. Carrier IQ: near the net × (1 + iq × 1.2), else × (1 - iq × 0.8); × `shoot_bias ** 0.45 / 0.985`; × `_instruction_effect('shot_volume_mult')`; × `team_boost`. Clamp [0.2, 0.95] (10471); the comment says 0.92.
11. After the clamp: home × 1.025 / away × 0.992 (10477). 6v5 (attacker's goalie pulled): `× 2.2 × six_on_five_volume / 1.55` (10496).
12. Proportional split of the remainder, then `_sub_hazard(min(0.98, shot × OZ_SHOT_GATE_MULT × PP_SHOT_GATE_MULT(0.613 on PP)))`, turnover × `OZ_TURNOVER_MULT 1.7`.
13. Roll (10553). Shot: shooter = `_weighted_skater_choice(..., "shoot")` (`player_archetypes.shooter_choice_weight`, recent shooters × 0.35). A teamwork >= 65 carrier may dish first, then `_resolve_scoring_chance`. Turnover: `_attempt_zone_clear`. Cycle: `_resolve_offensive_cycle`. Maintain: `_maintain_offensive_possession`. The `_follow_up` second look is off (`FOLLOWUP_SHOT_PROB 0.0`).

### Shot resolution chain

`_resolve_scoring_chance` (6323):
- `_determine_shot_location` (6442): base weights, then D/C position, legacy `tactic_offense`, the PP system from `tactics.team_tactics().pp`, `player_archetypes.shot_location_tilt`.
- The shooter is placed at the spot; `_calculate_shot_distance`.
- `_determine_shot_type` (6656): PP one-timer 30%; EV forward one-timer `clamp((one_timer-60)/200, 0, 0.2) × scenario_composites.onetimer_talent_gate × onetimer_archetype_factor`; reg OT 18%; else weighted.
- Nearest defender distance is the pressure. `_calculate_shot_quality` (6737) gives a high/medium/low bucket (display and traffic only).
- `_roll_chance_grade` (6864): `mesh_system.roll_chance_grade(loc, contest, shooter, defenders, goalie, situation, game_ctx)`. Contest is `clamp(1 - d/50) × _GAMESIM_CONTEST_MULT 0.52 × PP_CONTEST_MULT 0.26` (5v3: 0.14). The screen is position-derived. `game_ctx` carries rivalry heat, morale, clutch, crowd edge, `d_fatigue` (always 50), team D weakness, `ot_3v3_tilt` (`six_on_five.ot_open_ice_tilt`). Returns A/B/C; default B.
- `_resolve_shot_fate` (6568): `mesh_system.shot_fate(shooter, nearest-3 defenders, grade, location, distance, situation={sys, dz, pressure, tactics blocks, tendency, composite}, block_level=GAMESIM_BLOCK_LEVEL 2.10, miss_level=0.43)`. Blocked: `_handle_blocked_shot`. Missed: `_handle_missed_shot`. Both then go through `possession_model.after_shot` and `_apply_shot_outcome`.
- Breakaway penalty shot (dead, see traps), then `_resolve_shot_on_goal`.

`_resolve_shot_on_goal` (7382), in order:
1. The grade maps quality A→high, B→medium, C→low. `empty_net = defending team pulled` (7402).
2. Thread pass (not rebound or tip): passer weighted by `mesh_system.playmaking_score × relationship_mult × mesh_chance_factor`; `thread = 0.08 + 0.14 × pms/100`. A hit re-draws the shooter (`shooter_choice_weight × relationship`).
3. Touch-book the shooter. Goalie puck-handling turnover budget: while `goalie_turnovers_left > 0` the shot becomes grade A REBOUND (7492).
4. `xG = _calculate_expected_goal_value` (12694): `base_xg[loc] × type_mod × max(0.3, 1.2 - d/50) × mesh.chance_grade_finish_mult(grade) × _GAMESIM_XG_BASE_MULT 2.15`, capped 0.95.
5. Multipliers, each capped 0.95:
   - `mesh.shooter_finish_mult(shooter_skill_composite(tool))`
   - `_team_tactics_xg_factor` (att.attack × def.defense × shot_qual / SHOT_LIFT_DILUTION × PP pp × (2 - pk), clamp 0.75-1.35)
   - `_parity_factor`
   - `_man_advantage_xg_factor` (PP 2.2 or 3.0 at edge >= 2, PK 0.7, reg OT 1.9)
   - `_situation_xg_factor`
   - `mesh.mesh_factor`
   - crowd mult
   - OOP shooter and defending unit (the defending side capped 1.25)
6. `expected_goals[team] += xG`. `impact_system.classify_shot_impact`. `shot` PBP.
7. Save model `_calculate_save_probability` (12844):
   - `mesh.goalie_skill_composite`, `skill_diff = (g - 69.3) × GOALIE_PARITY_K 0.5`
   - `xg_mult = clamp(0.70 × BASE_SAVE_TUNE 1.01 × (1 - diff × 0.02), 0.49, 0.91)`, `save = 1 - xG × xg_mult`
   - minus fatigue; plus position, style, trait mults; minus shooter finishing × 0.0015/pt; playoff/OT traits
   - `goalie_personality.save_prob_mult` (with `career_games`, a nonexistent field) and `goalie_mesh_factor` (reads `team.head_coach`)
   - clamp [0.02, 0.995]
8. `_update_shot_stats` books SOG here (7658), before the outcome.
9. Save-prob adjustments, in order: pass bonus (passer.passing × 0.3 / 200); goalie OOP; morale ±3%; poise (dead); `mesh.defense_point_shot_discount × archetype_finish_tilt`; OT drama tilt (`_ot_tilt`, sudden death only); `team_clutch.team_clutch_factor` (clutch moments, cached); `mesh.defensive_contest_mult`; impact `save_prob_mult`; `mesh.consistency_conversion_mult` (not on an EN shot).
10. Personal clamp (not on an EN shot; 7814-7845): `mesh.personal_grade_ceiling(shooter, grade, shot_tool, scenario_mult=ceiling_scenario_mult(shooter, linemates) × PP_SCENARIO_LIFT 1.5 on PP (cap 1.5))`, both bounds × `goalie_clamp_factor(goalie)`, goal prob clamped into [lo, hi].
11. Slider: `goal_p × scoring_multiplier × scoring_balance.GAMESIM_LEVEL_ANCHOR 0.93` (7846-7856), cap 0.98. The honest xG replaces the pre-goalie xG in the shot log and the team ledger (7863-7874).
12. `random() > save_prob` (7876) means a goal. First `controversy_system.review_goal_scoring_play` (a `"disallowed"` verdict gives a faceoff and no stats). Then `_record_goaltender_stats(goalie,'goal')`, grade goal, `_award_assists`, `_handle_goal`, and a `GOAL_ADVANCED` event_log row.
13. Miss (save): an EN shot becomes `_handle_missed_shot` and returns. Otherwise `_determine_rebound_control` (13016) plus `goalie_personality.rebound_shift`, then `_record_goaltender_stats('save')`. A weak or dangerous rebound goes to `_resolve_rebound_chance` (8079: `mesh.netfront_finish_chance × anchor × slider`, with no personal clamp); else `_handle_save` (impact tier, then `possession_model.after_shot('save')`, then freeze, defense, loose or retain). Goalie fatigue follows, then a `SAVE_ADVANCED` row.

Assists (`_award_assists` 7284): `EMERGENT_ASSISTS_V2 = True` credits the last two distinct non-shooter same-team touches (`_award_assists_emergent` 7294). There is no randomness; the thread passer is not credited unless he is in the ledger. `mesh.record_assist_pair` feeds `assist_pairs`.

Goal (`_handle_goal` 9585):
- A delayed minor is washed out; a major or reduced double is deferred.
- `_return_all_goalies()`, then `_handle_goal_stat_capture` (9768): team GF/GA, by-period, by-strength, `shooter.stats.goals += 1` live, `game_stats['g']`, `engine_contract.record_goal`, plus/minus for non-PP goals, EN count, goalie tilt.
- PP/SH buckets, `assist.stats.assists += 1` live, score, crowd update, `momentum.observe("goal")`, `matchups.record_goal`, goal PBP.
- PP goal: the oldest terminating minor ends, or a double minor stages to 120 s.
- `_observe_pp_sequences`, `_select_starting_lines`, `_resolve_faceoff("goal")`, then the deferred penalty.

### Faceoffs (`_resolve_faceoff` 8315)

- A penalty whistle returns pulled goalies. The regroup episode ends. A pending delayed penalty is booked (unless the reason is penalty). The icing freeze is cleared (unless icing). The OT 4v4 ends.
- Zone: a forced team's DZ, else a coin flip between OZ and DZ when `current_zone` is OZ or DZ, else NZ.
- `_faceoff_stoppage_line_changes` (8477): `shift_engine.stoppage_change`, away declares, home matches when Aggressive.
- Centers are random among on-ice Cs. `_calculate_faceoff_skill`: faceoffs × energy × OOP + OA or DA × 0.3, +3 on PP, +5 on PK, + timeout boost.
- Margin → winner. Stats, zone starts, dot via `_faceoff_location` (8534: center for goal/period/penalty shot; offending EZ for icing/penalty/over-glass/intentional offside; nearest NZ dot for offside).
- Formation, `goalie_pull.maybe_timeout_before_draw`, `_maybe_pull_goalie_for_draw`. The winner gets the puck and `_refresh_zone_state(winner)`.

### Penalties and special teams

- `_resolve_penalty` (8939): infraction from `_draw_infraction(fight_mult, scrum_mult, play_mult, double_p, major_p)`. If the offending team lacks the puck (and it is not a fight), a delayed penalty: `_delayed_penalty` plus `_pull_goalie(opponent, delayed=True)`. Else `_whistle_penalty` (8984) gives `_book_penalty` plus a forced faceoff.
- `_book_penalty` (9397): a fight goes to `_book_fight_pair` (coincidental, no manpower loss). Otherwise the entry `{'player','time','minutes','infraction','manpower_loss':True,'terminates_on_goal': minutes in (2,4)}`; PIM is written live to `player.stats.penalties_in_minutes`; a non-fight major adds heat +4 and `_maybe_brawl("major")`; a minor has a 4% chance of an extra 10 PIM "misconduct" (no box entry).
- `_update_penalties` (9522): PP/PK time is credited from the home-centric situation. Clocks tick; manpower penalties beyond 2 are frozen (chosen by longest remaining time). Reg OT expiry sets `_ot_4v4_until_whistle`. Misconduct bench. `_observe_pp_sequences` runs for the canonical PP opportunities (definitions_ledger `AdvantageSequenceTracker`).
- `_get_current_situation` (8675) is home-centric, with base 4 in reg OT (when `_ot_sudden_death` and not playoff), else 6. `_is_team_on_power_play` and `_is_team_on_penalty_kill` (8852, 8870) are team-centric wrappers. `SIX_ON_FIVE`/`FIVE_ON_SIX` are never returned.

### Overtime, shootout, goalie pull

- `_handle_overtime` (10643): `_ot_sudden_death = True`, `_ot_tilt = ot_drama.ot_matchup_tilt(_drama_ctx, coaches)`. Playoffs: 20-minute 5v5 periods until a goal; after 10 scoreless OTs, `_resolve_marathon_golden_goal` (10700: roster strength coin, top shooter among `roster[:18]`, G1 charged). Regular season: period 4, clock 300, one `_simulate_period`.
- `_handle_shootout` (10736): pools are `team.roster` minus goalies, shuffled; 3 rounds, then up to 15 sudden-death rounds, then a coin flip. Attempts use `player_traits.resolve_shootout_attempt` (10845). The winner +1 goes to score, `goals_for` and period '5'; no player goal.
- Pull: `_pull_eligible` (11431): period 3, trailing by 1 with clock <= d1 or by 2 with clock <= d2 (`goalie_pull.pull_windows` from coach style and momentum risk), not on the PK. `_maybe_pull_goalies` needs OZ possession. `_maybe_pull_goalie_for_draw` handles OZ draws and NZ draws after a timeout. Goalies return on any goal, a penalty whistle and the final whistle. `_maybe_empty_net_goal` (11609): on a possession flip with the opponent's goalie pulled, p = 0.30 deep / 0.10 NZ / 0.03, giving an instant EN goal with no shot booked.

### Fatigue and condition

There is one pool: `player.game_energy` (condition_system). `self.player_fatigue` is a mirror; write through `_set_energy` (4090).
- Drain: `condition_system.energy_drain_per_s(p, on_pk, on_pp, zone_mult)`, with zone mult 1.3 outside the NZ; in the OZ, attackers get × 1.55/1.3 and defenders × 1.15/1.3. Rates are cached per (pid, pk, pp, zm).
- Bench recovery: `bench_recovery_per_s` toward `_energy_ceiling` (set at `reset_game_fatigue`).
- Performance: `_energy_mult` = `condition_system.energy_performance_mult`.
- Intermissions: `apply_intermission_recovery` at every period start (10989). An icing freeze costs -8 energy.
- Shift age: `shift_engine.shift_fatigue_mult` on the OZ gate.
- Line changes: `_should_change_lines` (4270): `shift_engine.should_change_on_fly` (F at 28 s or more, D at 34 s or more, puck safe), hard cap 50 s, 90 s legacy safety net.

### Tactics and coaching (tactics.py)

`GameSim._tactics(team)` (5147) caches `tactics.resolve_team_tactics(team)`. Keys read by GameSim:

| Key | Where |
|---|---|
| `pace` | OZ gate (geometric mean of both sides) |
| `shot_vol` | OZ gate |
| `pressure` | OZ turnover mass, hit turnovers, keep-in |
| `rush` | OZ cycle→shot shift |
| `pk` | opponent's OZ gate on the PP and the xG factor |
| `pp` | xG factor |
| `attack` / `defense` / `shot_qual` | `_team_tactics_xg_factor` |
| `blocks` | shot fate |
| `sh_threat` / `pp_sh_risk` | PK volume |
| `physical` | hit chance |
| `discipline` | hit penalty weight |

Legacy team attributes are still read directly: `tactic_forecheck` (clears, breakouts, icing pressure), `tactic_offense` (shot map, shapes), `tactic_dz_coverage` (fate), `tactic_line_matching`, `tactic_even_strength` (setup count via `_team_tactical_system`). `tactic_pp` is only a fallback.

Coach intervention during the game:
- `maybe_install_coach_systems` at construction.
- `_ai_tactics_intermission` after P1 and P2 (3320): `ai_intermission_adjustment(team, diff)`. Down 2 or more: `oz_rush`, then `forecheck_212_swarm`. Up 3 or more with a Tactician or Drill Sergeant: `nz_trap_131`, then `dz_box`. It applies `set_team_system(..., mid_game=True)`, which lowers familiarity by 12 (floor 35). Once per team per game.
- Goalie pull and timeouts (`goalie_pull`).
- `shift_engine` deployment (`deployment_policy`).
- Instructions: `set_coach_instruction` (from the game-day bundle, game_manager.py:6725) feeds `_instruction_effect` (9035) at a fixed 0.7 efficacy and the impact classifiers.
- `set_team_talk_boost` gives `team_boost` on the OZ gate.
- Dressing-room talks nudge the momentum enum only.

### Momentum, crowd, injuries

- Readable momentum: `momentum.observe(sim, kind, team)` on goals, high/medium danger chances, controlled entries, big hits, big saves and fights. It is read by `goalie_pull` risk and the visualizer; it never touches conversion. `self.momentum` (the `GameMomentum` enum) is changed by dressing-room talks and the Stage 9 AI, and feeds Stage 9 context.
- Crowd: `_crowd_home/away_mult` on xG, updated per goal via `arena_atmosphere.live_crowd_update`.
- Injuries:
  - Hit path: `_resolve_hit_result` INJURY_CAUSED (scaled by `injury_data.HIT_INJURY_PROB_SCALE`) calls `_apply_hit_injury` (12431: `is_injured`, `games_remaining_injured` 1-10, rivalry incident) and then also `_apply_game_injury` (12113, legacy `injury_status`/`injury_days`).
  - Post-game: `injury_data.roll_general_injury(team)` plus `apply_injury` for each team (2916-2933).

### Stat recording summary

| Ledger | Written | Read by |
|---|---|---|
| `game_stats[pid]` (per game, about 140 keys; legacy names `g`, `a`, `faceoffs_won`, `power_play_time`, `time_on_ice`...) | live at event sites; canonical keys added by `sync_canonical_stats` (goals, assists, toi, pp_toi, penalty_minutes diff, game_winning_goals...) | `game_result['game_stats']`, box scores, `narrative_incidents.log_player_moments`, tactical_report |
| `team_stats[team_name]` | live + `_sync_final_team_stats` (xG, FO%, possession, canonical dwell) | `game_result['team_stats']` (unless the fallback builder wins), telemetry |
| `player.stats` (season `PlayerStats`) | live: goals, assists, PIM, penalties. At the whistle: GP, shots, PPG/PPA, plus_minus, hits, blocks, takeaways (rolled), goalie saves/SA/GA/minutes/W/L | standings, awards, UI |
| `event_log` | `GOAL_ADVANCED`/`SAVE_ADVANCED` rows | game viewer |
| `game_log` | `_log_event` text lines | returned as `events` |
| `shot_log`, `zone_entry_log` | analytics; `_persist_analytics` keeps 10 games on the team | analytics hub |
| PBP stream | `_emit_pbp` to `pbp_listeners` (buffered per tick); every non-skate event also goes to `commentary_micro_events` ledger (`micro_event_ledger`) | visualizer, `_sniff`, commentary |

`_season_stats_flushed = True` tells the caller to pass `stats_from_events=False`; otherwise GP and other stats double count.

## Composites: where they are and are not used

| Module / function | Used by GameSim? | Site |
|---|---|---|
| `attribute_composites.apply_amplifier(1.0, blocker, "defensive_play")` | yes, the only call | simulation.py:6626, passed as `situation["composite"]` into `mesh_system.shot_fate` and multiplied into `shot_block_prob` (mesh_system.py:1469-1477) |
| other attribute composites (finishing, chance_creation, physicality, faceoff, puck_retrieval, goalie_save, skating, discipline) | no | faceoffs use raw `faceoffs`, penalties raw `discipline`, hits `hitting_model`, goalie `mesh.goalie_skill_composite` |
| `attribute_composites.tier_proxy_overall`/`talent_tier` | indirect only | mesh_system.py:1807 (`_chance_matchup_tilt` inside `roll_chance_grade`), deployment_policy.py:411-437, 911 (via shift_engine) |
| mesh: `roll_chance_grade` (1913), `chance_grade_finish_mult` (2084), `shot_fate` (1534), `shooter_skill_composite` (537) + `shooter_finish_mult` (308), `goalie_skill_composite` (552), `GOALIE_PARITY_K` (102), `personal_grade_ceiling` (2237), `ceiling_scenario_mult` (2141), `goalie_clamp_factor` (2276), `consistency_conversion_mult` (2351), `roll_consistency_factors` (2339), `mesh_factor` (258), `mesh_chance_factor` (289), `playmaking_score` (581), `relationship_mult` (598), `assist_weight` (613, allocated-assist path only, off), `record_assist_pair` (640), `defense_point_shot_discount` (131), `archetype_finish_tilt` (157), `defensive_contest_mult` (1048), `netfront_finish_chance` (2404), `coach_instruction_effects` (2519), `record_performance` (935) | yes (live) | sites listed in "Shot resolution chain" |
| mesh: `coach_instruction_efficacy` | imported, never applied (the coach is hard-coded None, 9051) | 9041-9055 |
| mesh: `defensive_positioning` | only in dead `_attempt_defensive_play` | 12589 |
| mesh: `situational_goalie_skill`, `screen_goalie_mult`, `tip_goal_chance`, `netfront_spot_win`, `takeaway_prob`, `pass_lane_contest_mult`, `recipient_openness_mult`, `primary_assist_score`, `hit_puck_win_prob`, `select_setup_man`, `ai_coach_instruction_for`, `instruction_penalty_mult` | no (AdvGS only) | |
| `scenario_composites.onetimer_talent_gate`, `onetimer_archetype_factor` | yes | 6699-6702 |
| `scenario_composites.apply_scenario`, `scenario_rating`, `battle_amplifier`, `apply_schemed_threat`, `schemed_factor_for_shooter`, `combine_stacked_amplifiers`, `LiveHeat` | no | |
| `six_on_five.six_on_five_volume` | yes | 10493 |
| `six_on_five.ot_open_ice_tilt` | yes | 7010 (grade roll `ot_3v3_tilt`) |
| `six_on_five.apply_6v5_mix`, `scramble_tilt`/`grade_tilt_ctx` (`six_on_five_tilt`), `oz_possession_retention`, `oz_sustenance_shift` | no | |

Project rule (CLAUDE.md): composites are the core of every engine, and disconnecting one needs a yes from Caleb or Chris in the PR. Lane B owns simulation.py (LANES.md, PD-61 `claude/b-composites-core`).

## Tuning constants that matter

| Constant | Value | Where / effect |
|---|---|---|
| `_GAMESIM_OZ_SHOT_GATE` | 0.279 | simulation.py:523, base OZ shot chance |
| `_GAMESIM_XG_BASE_MULT` | 2.15 | :469, xG base (mostly absorbed by the clamp) |
| `_GAMESIM_CONTEST_MULT` | 0.52 | :517, grade contest |
| `GAMESIM_SS_EXP` | 0.35 | :485, score-state exponent (OZ gate and entry bonus); comments around it are stale |
| `BACKGROUND_PENALTY_PROB` / `_MULT` | 0.0096 / 1.12 | :3565 / :715 |
| `ZONE_SUB_EVENTS` | 3 | :710 |
| `OZ_SHOT_GATE_MULT`, `OZ_TURNOVER_MULT`, `FOLLOWUP_SHOT_PROB`, `REBOUND_TRIGGER_MULT` | 1.0, 1.7, 0.0, 1.0 | :711-714 |
| `PP_SHOT_GATE_MULT` | 0.613 | :726, PP-only volume |
| `PP_VOLUME_MODIFIER` | 1.75 | :769 |
| `CARRY_ENTRY_INTERCEPT` | -2.0 | :696 |
| `REGROUP_*` | episodes True, margins 4.0, depth 3, bonus 4.0, weights 2.0/0.35, phases 2 | :737-745 |
| `EMERGENT_ASSISTS_V2` | True | :752 |
| `OVER_GLASS_ENABLED`, `TAGUP_P_RUSH`/`TAGUP_P_REGROUP` | True, 0.35/0.65 | :768-771 |
| `PP_RETAIN_SHIFT`, `ICING_PRESSURE_COEF`, `PASS_DEFLECT_OG_P`, `NZ_TRANSIT_CHAIN`, `PP_OPPMIX_V2` | all 0 (legacy-exact arms) | :781-808 |
| `_PP_OPPMIX_PARAMS[0]` | PP xG 2.2 / 3.0 at edge >= 2, double 0.30, major 0.35 | :809 |
| `scoring_balance.GAMESIM_LEVEL_ANCHOR` | 0.93 | scoring_balance.py:297, final goal-prob scale (GameSim only) |
| `scoring_balance.PP_CONTEST_MULT` / `_5V3` / `PP_SCENARIO_LIFT` / `BASE_SAVE_TUNE` | 0.26 / 0.14 / 1.50 / 1.01 | scoring_balance.py:106-112, 53 |
| `mesh_system.GAMESIM_BLOCK_LEVEL` / `GAMESIM_MISS_LEVEL` | 2.10 / 0.43 | mesh_system.py:1349-1350 |
| `mesh_system.GOALIE_PARITY_K` | 0.5 | mesh_system.py:102 |
| `tactics.SHOT_LIFT` / `SHOT_VOL_DAMPEN` / `SHOT_QUAL_TRADEOFF` | 1.38 / 0.35 / 0.35 | tactics.py:1464-1467 |
| `six_on_five.VOLUME_BASE` / min / max | 1.85 / 1.50 / 2.20 | six_on_five.py:58-61 |
| `six_on_five.OT_TILT_BASE` / min / max | 1.50 / 0.90 / 1.75 | six_on_five.py:337-339 (mesh then clamps 0.90-1.40) |
| `LEAGUE_AVG_GOALIE_SKILL` | 69.3 | simulation.py:12864 |
| hit base chances | NZ 0.35, breakout 0.30, dump 0.40, cycle 0.25, setup 0.12, regroup 0.35; × 0.57 | 12057 |
| `_SCORING_MULTIPLIERS` | 1.00/1.09/1.30 | :437, legacy settings fallback only |

Calibration is pinned by tests; do not move a pinned constant without re-running the season-form protocol described in tests/test_gamesim_pp_sog_guard.py.

## State

GameSim instance state is transient (never saved; only its outputs are). Key per-game fields: `home_score/away_score/period/clock/_period_length`, `possession_team/possession_player/current_zone/puck_pos/player_positions`, `home_penalties/away_penalties/_delayed_penalty/_misconduct_bench`, `goalie_pulled` (team names), `_shift_states`, `player_fatigue/player_toi/player_toi_seconds`, `game_stats/team_stats/expected_goals`, `_touch_ledger`, `_regroup_episode`, `_canonical_*`, `_live_heat/_tension_base`, `_crowd_*`, `_ot_sudden_death/_ot_tilt`, `went_to_overtime/went_to_shootout` (set in `run`), `_season_stats_flushed`, `unit_violations`, `pending_headlines`, `assist_pairs`, `micro_event_ledger`, many caches (`_tactics_cache_sim`, `_on_ice_cache`, `_fatigue_rate_cache`...).

Persistent objects GameSim mutates (all saved through `_serialize_team`/`_serialize_player`, which dump `player.__dict__` scalars):

| Object.field | Class / def | Written by |
|---|---|---|
| `Team.lineup` | game_classes.Team (4814); saved `_serialize_lineup` (save_load_system.py:2220) | `__init__` 1235 (resolved dict replaces it), suspension scrub, scrub, auditions, `_pp2_hot_swap`, play-hurt |
| `Team._lc_auditions`, `_lc_lineup_notes` | line_chemistry; saved 2240 | hot_hand_auditions |
| `Team.tactics`, `tactics_familiarity`, `tactics_installed_by`, `_tactics_cache` | tactics.py; saved 2313-2321 | ensure/install/intermission |
| `Staff.tactics_prefs` | tactics.ensure_coach_tactics | resolve_team_tactics (a read with side effects) |
| `Team._parity_state` | parity_engine; saved 2334 | record_result |
| `Player.stats` (PlayerStats 316), `plus_minus`, `penalty_minutes` | game_classes | live + flush (restored when record_stats False) |
| `Player.game_energy`, `_energy_ceiling`, `playing_hurt` | condition_system / quick_sim | every tick / lineup |
| `Player.is_injured`, `injury_type`, `games_remaining_injured`, `last_injury`, `injured_today`, plus legacy `injury_status`, `injury_days` | | hit injuries and general roll (not restored in preseason) |
| mesh form fields (`mesh_form`, streaks) | mesh_system.record_performance | end of game (not gated on preseason) |
| rivalry records (list passed in) | reputation_system | fights, injuries, homecomings; a throwaway `[]` in regular season |
| `telemetry/games.jsonl` beside telemetry.py | telemetry.get_log_path | every game (`_emit_telemetry`) |

## Extension points

**New per-player game stat**
1. Add the key to the template in `__init__` (simulation.py:1355-1460). The template comes from the first player's row, so a key added there reaches auto-registered rows too.
2. Increment at the event site: `self.game_stats[p.id]['k'] += 1`. Use `.get(k, 0) + 1` if the row may predate the key.
3. If it is a season stat, add the field to `game_classes.PlayerStats` (316) and flush it in `run()` next to the shots/PP flush (2995-3020). If you write it live, do not also flush it. The preseason restore covers `stats.__dict__` automatically.
4. If it is canonical, add it to `engine_contract.CANONICAL_STAT_KEYS` (101), `ALIASES['bulk']` if the name differs, and the spatial engine. `tests/test_promptpack_conformance.py::test_same_fixture_identical_stat_keys` will fail until both engines emit it.
5. Team version: add it to both `team_stats` dicts (1563+, duplicated literal) and, if derived, to `_sync_final_team_stats` (3231).

**New conversion modifier (finishing / save)**
Insert it in `_resolve_shot_on_goal` before the personal clamp (7814), as `goal_p = (1 - save_p) * m; save_p = 1 - min(0.98, goal_p)`. Anything after the clamp bypasses the protected envelope; only the slider sits there. For a shared decision, put the function in mesh_system and call it from the engines (Watch and Quick too; composites rule).

**New shot-volume modifier**
Add it in `_resolve_offensive_zone_play` before the clamp at 10471 (texture clamp binds) or after it (survives the clamp, like home edge and 6v5). Remember `_sub_hazard` rescales at k=3.

**Wire a composite into a decision**
Use `attribute_composites.apply_amplifier(prob, player, key, sim=self, team=<team or name>)`. It reads energy from the sim, morale, home ice, clutch and rivalry heat, and stays within bounded rails. Candidates not wired: faceoff (`_calculate_faceoff_skill` 8575), discipline (penalty culprit 8914, background rate 3586-3598), physicality (`_attempt_hit` 12136), puck_retrieval (dump/loose battles 4023/5032), chance_creation (setup passer 7419), finishing (the finish mult is mesh's own composite). Do the same in spatial and bulk, and get a Caleb or Chris yes for any change that disconnects one.

**New PBP event**
Call `self._emit_pbp("type", **payload)` (11667). The envelope adds period, clock, elapsed, t and scores. For commentary, add the type to `commentary_micro_events`. For canonical events, add it to `engine_contract.CANONICAL_EVENT_TYPES` (455). Listener presence changes the RNG stream (see traps).

**New tactic effect**
Add the factor to the catalogs in tactics.py, expose it in `resolve_team_tactics` (1470, `out` dict and cache key if it reads new inputs), read it via `self._tactics(team).get("key", 1.0)`, and mirror it in `bulk_event_model` and spatial.

**New A/B lever**
Declare it as a class attribute (paired-seed monkeypatching relies on that). Default it to the legacy-exact value with zero extra RNG. Add a guard test pinning the default, as the tests/test_struct*_ files do.

**New post-game consumer**
Read from the sim after `run()`: flags `went_to_overtime` and `went_to_shootout`, not `notable_events` periods. Use `game_stats` canonical keys after the sync.

## Invariants and rules

- One call to `run()` per instance. It resets some per-game state, but `__init__` does the lineup, energy and stats setup.
- Season stats are flushed by GameSim. Callers must pass `stats_from_events=False` (game_manager.py:6795-6797), or GP doubles (38 became 79, noted at :6787-6790).
- With `record_stats=False` or `preseason=True`, the season sheets are restored after the contract sync (3200-3212); `_season_stats_flushed` is then False.
- Skater counts must match `expected_skaters` every tick. `unit_violations` must stay empty (`_check_unit_sizes`), and `engine_contract.validate_game` checks it.
- Score equals the sum of player goals, +1 for the shootout winner (validate_game). GWG comes from `_contract_goal_seq`; no GWG in a shootout.
- `team_stats` GA is booked once, in `_handle_goal_stat_capture`. Never also in `_record_goaltender_stats` (the double count was fixed there).
- The personal grade clamp is the last calibrated step; the scoring slider is applied once, after it.
- All gameplay randomness uses the global `random` module. Seeded determinism holds only for an identical listener set, fidelity and lever set.
- Rules: composites rule (above); never loosen a balance threshold or test; lane B owns simulation.py, quick_sim.py, engine_contract.py, parity_engine.py; game_manager.py is shared (one PR at a time); AI systems must not act on human-managed clubs (`game_classes.is_human_managed`, 4794). GameSim never checks this.

Guard tests:
- `tests/test_r16b_engine_smoke.py::test_sim_day_determinism_fixed_seed_identical_standings_digest` (CI gate)
- `tests/test_gamesim_pp_sog_guard.py::test_pp_volume_lever_calibrated`, `::test_anchor_compensates_ev_not_pp`, `::test_levers_are_gamesim_only_consumers`
- `tests/test_scoring_retarget_20261229.py::test_one_modern_anchor`, `::test_parity_and_score_state_wired_every_path`
- `tests/test_struct4_laneA_sub_events.py::test_shipped_bundle_defaults_are_sub_event`, `::test_sub_hazard_identity_and_scaling`
- `tests/test_struct5_laneA_regroup.py::test_regroup_off_exact_replay`, `::test_regroup_episode_depth_cap_and_stale_drop`
- `tests/test_struct6_laneA_bulk_assists.py::test_emergent_default_shipped`, `::test_no_random_in_emergent_path`
- `tests/test_struct7_laneB_pp_parity.py::test_defaults_pin_verdict`, `::test_delayed_minor_washed_major_assessed`
- `tests/test_laneC_v102_pp_destack.py::test_constructed_units_exclusive`
- `tests/test_oop_g1_canonical.py::test_gamesim_factor_and_lineup_player`
- `tests/test_promptpack_conformance.py::test_same_fixture_invariants_both_engines`, `::test_sync_is_idempotent`, `::test_bulk_manpower_direction_matches_contract`
- `tests/test_shot_quality_reaches_save_model.py`
- `tests/test_beta13_laneB_possession_gates.py` (constants typed into the test, so it does not track the gate sites)
- `tests/test_live_work_guard.py` (KNOWN_UNDEFINED allow-lists dead code)

## Known traps

Confirmed by running probes against this commit (scratch scripts in /tmp/guide_04, no repo writes):

1. **An on-net shot at an empty net is resolved against the pulled goalie.** `_resolve_shot_on_goal` computes `save_probability` from the goalie as usual (7658+) and only skips the clamp and consistency steps. It scores about 7% of the time (probe: 27 of 400). On a goal it calls `_record_goaltender_stats(goalie,'goal')` without `empty_net=True` (7898), so the pulled goalie is charged SA and GA. `_handle_goal` is called without `empty_net` (7905), so the goal books as `ev`/`pp`, no `empty_net_goals`, and `GOAL_ADVANCED.strength` is never 'EN', because the goalies are returned before 7911. Only `_maybe_empty_net_goal` produces real EN goals, with no shot booked (engines2 #12).
2. **`ShotType.BREAKAWAY` is never generated** (`_determine_shot_type` 6656 has no breakaway), so the penalty-shot path (6431-6437, `_resolve_penalty_shot` 9482) and the grade's "breakaway" location (6872) are dead. `penalty_shots_called` is always 0 (probe: 0 in 40 games).
3. **Attaching a PBP listener changes results for the same seed.** `_emit_skate` returns early without listeners, but with listeners it calls `_ppos_place` (global random jitter, 5270). Probe: seed 501 scored 1-6 without a listener and 2-0 with a no-op listener. The full-batch path always attaches `_sniff` (game_manager.py:15065). `_suppress_skate` is set at game_manager.py:6717, 10259 and 15045 but never read by simulation.py, so the claimed perf saving does not happen.
4. **`sim_engine.stats` does not exist on GameSim.** game_manager.py:6779 raises inside a try, so `tactics.record_tactical_intel` is never filed for non-watched user games. `_calculate_player_ratings(getattr(sim_engine,'stats',{}))` (:9288) gets `{}`.
5. **OT/SO flags derived from `notable_events` are always False for GameSim** (no event carries 'period'): game_manager.py:6751-6756 (narrative stories, iconic games), :6818 (media `cover_game`, `_career_after_user_game`), native_ui/screens/schedule.py:535-541. Standings are fine because `_process_single_game_result` reads `went_to_overtime`/`went_to_shootout` (:9240-9249). Use the engine flags.
6. **Post-game incidents are rolled on top of GameSim's live fights** on the user-game path (game_manager.py:6760 `roll_incidents=True`) and the native missed-game path (schedule.py:569). The batch path gets it right (:10549). `narrative_incidents.process_postgame`'s docstring says to roll for quick-sim only.
7. **Regular-season GameSim gets `rivalries=[]`** (only playoff_system passes `league.rivalries`). Rivalry heat in the grade roll (6975) is 0, homecomings never fire, and `record_game_incident`/`record_major_injury` from hits and fights write into a list that is discarded. Regular-season fights and injuries in GameSim never build feuds.
8. **3v3 OT dresses the current forward line only (3 F, 0 D)**, because `_get_on_ice` fills F slots before D (11220-11238; skater count 11120). Probe: OT unit `[LW, LW, C, G]`. An OT PP gives 4 skaters (the 4th is a D).
9. **The 6v5 volume is about 2.63x, not the 2.2x the comment claims.** 10496 divides by 1.55, but `six_on_five.VOLUME_BASE` is now 1.85 (range 2.13-3.12x), and it is applied after the 0.95 clamp. mesh also clamps `six_on_five_tilt` and `ot_3v3_tilt` tighter than the module ranges (engines2 #5).
10. **Faceoff zone after goals and period starts is random OZ/DZ.** `current_zone` is not reset before `_resolve_faceoff` (8351-8356), so `faceoffs_*_zone`, `zone_starts_*` and the stoppage-change zone are booked in an end zone for a center-ice draw. `_refresh_zone_state` later fixes `current_zone` from the dot.
11. **Dead fields that look live:**
    - `poise` is not a Player attribute, so the clutch edge (7686-7692) is always 0.
    - `shift_clock` is never set, so `d_fatigue` is always 50 (6952-6958).
    - `injury_games_remaining` in `_lineup_player` (11050) is not a Player field (the real one is `games_remaining_injured`).
    - `team.head_coach`/`coach` in `_tactics` (5161) and the goalie mesh (12984) are unset for generated staff.
    - `goaltender.stats.career_games` (12961, 12989) is not a PlayerStats field, so it reads 0 (other1 #7).
    - `victim.overall` in `_apply_hit_injury` (the star check) does not exist; `season_ending` (games >= 20) is unreachable (max 10).
    - `_fights_total` is never set by GameSim itself, only by `_narrative_postgame`.
12. **The clock is not clipped at 0** (3388-3390). The last tick of each period credits up to 15 s of TOI, penalty time and fatigue past the horn.
13. **Stage 6-10 scaffolding** (1869-2792, 13202-14532) is mostly dead: no callers for `_update_momentum`, `_calculate_player_war`, `_apply_chemistry_bonus`, `get_state`, `give_team_talk`, `get_advanced_*_stats`, `_apply_defensive_system` (so the NZ trap and shell branches are dead, 3700, 6603). Stage 9 `_analyze_situational_context` runs every event tick but only ever changes the `GameMomentum` enum: GOALIE_PULL and SPECIAL_TEAMS_ADJUSTMENT are unhandled, and the timeout (which restores energy) never wins on priority. `_apply_coaching_adjustments` would raise TypeError (13272). Unreachable code follows a `return` at 6285-6321.
14. **Prior findings re-checked and still true:**
    - intermission AI permanently rewrites `team.tactics` (tactics.py:1107)
    - no `is_human_managed` gate anywhere in simulation.py (tactics install, intermission, goalie pull, Stage 9)
    - shootout pool is the whole roster including scratched and injured (10749); marathon golden goal uses `roster[:18]`
    - an EN miss books SOG, then an extra attempt and miss (7658 + 7937-7944)
    - the goalie turnover budget is spent on the first shots on goal with no probability gate (7492)
    - preseason and `record_stats=False` still roll injuries (`if True:` 2916), feed mesh form and parity
    - the 3-skater freeze holds the longest-remaining penalties, not the latest (9556)
    - one INJURY_CAUSED hit runs both injury writers (12113 legacy + 12431)
    - a minor plus misconduct adds 10 PIM but no box entry (9440)
    - `_is_on_penalty_kill` (player) and the `_update_fatigue` PK flags use raw box counts, not manpower
    - the resolved lineup is written back to `team.lineup` (1235) with auditions, `_pp2_hot_swap` (line_chemistry.py:1817-1856 double-dresses a cold forward) and play-hurt changes
    - `PerformanceMetric` is defined twice; `_initialize_stage9_systems` is called twice
15. **The full-batch path passes no `league`**, so `_drama_ctx` is None (the OT tilt is 0, `ot_drama` levers are off), `team_clutch` runs with `league=None`, and the scoring rate falls back to the active mirror or settings. The user-game path passes `league` but not `crowd_hype`.
16. **Telemetry writes `telemetry/games.jsonl` next to telemetry.py** (the install dir) on every GameSim game, with no bound, and runs two `git` subprocesses per game (`_sim_version`, telemetry.py:70-156). In a scratch run, stub `telemetry.log_game`, or you will write into the worktree.
17. **Test fixture trap:** `tests/test_promptpack_conformance.py::_mk_team` players have `years_remaining=0` contracts. `roster_limits._lineup_available` treats them as expired, so `scrub_team_lineup` empties every slot and GameSim dresses from the best-available fill every tick. Conformance tests never exercise real lines; use `balance_validate.build_league()` teams for line-sensitive probes.
18. **Known docstring and comment drift:**
    - OZ clamp: the comment says 0.85 and 0.92, the code uses 0.95
    - `GAMESIM_SS_EXP` comments
    - `_handle_goal` docstring: it says EN goals are charged to the goalie; they are not
    - `_attempt_keep_in`: the comment says +0.14, the code uses +0.18; `px` is undefined if the pincher lookup fails (10073-10095)
    - the `quick_sim` header still describes GameSim as running "watched and quick-simmed games alike"

## Where to look for X

- Change base shot volume: simulation.py:523 (`_GAMESIM_OZ_SHOT_GATE`), the gate at 10218-10553, the clamp at 10471.
- Change PP volume or conversion: `PP_SHOT_GATE_MULT` :726, `PP_VOLUME_MODIFIER` :769, `_PP_OPPMIX_PARAMS` :809, `scoring_balance.PP_CONTEST_MULT` / `PP_SCENARIO_LIFT`.
- Change league scoring level: `scoring_balance.GAMESIM_LEVEL_ANCHOR` (scoring_balance.py:297), applied at simulation.py:7846-7856.
- Change goalie strength: `_calculate_save_probability` 12844; parity K in mesh_system.py:102.
- Change how shots are graded: `_roll_chance_grade` 6864 and `mesh_system.roll_chance_grade` 1913.
- Change block or miss rates: `_resolve_shot_fate` 6568 and mesh_system.py:1349-1350, 1434.
- Change shooter selection: `_weighted_skater_choice` 7088, `player_archetypes.shooter_choice_weight`.
- Change assists: `_award_assists_emergent` 7294, touch booking `_touch_book` 7262.
- Change penalties: rates 3565/3576-3598; infractions 370; booking 9397; clock 9522; PP goal termination 9735-9757.
- Change faceoffs: `_resolve_faceoff` 8315, skill 8575, dots 8534.
- Change line changes or deployment: `_should_change_lines` 4270, shift_engine.py:208/303/509, deployment_policy.
- Change who dresses: `quick_sim.resolve_game_lineup` 549, `_lineup_player` 11032, `_get_on_ice` 11084.
- Change fatigue: `_update_fatigue` 4121, condition_system.py:653-700.
- Change OT / shootout: 10643 / 10736; 3v3 unit composition 11110-11238.
- Change goalie pull: `_pull_eligible` 11431, goalie_pull.py:87; EN goals 11609.
- Change in-game coaching: `_ai_tactics_intermission` 3320, tactics.py:1219.
- Change the tactics multipliers: tactics.py:1470.
- Change hits and injuries: 12046-12510, injury_data.py.
- Change stats flushed to season: `run()` 2935-3140; canonical keys engine_contract.py:101/542.
- Change the stored result: game_manager.py:9293 (`_process_single_game_result`).
- Change the PBP feed: `_emit_pbp` 11667, buffer 11726, timestamps 11746.
- Change regroup, sub-events and structural levers: simulation.py:690-1005 and the tests/test_struct*_ guards.
