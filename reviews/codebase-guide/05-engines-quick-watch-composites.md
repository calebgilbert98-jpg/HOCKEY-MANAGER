# 05 Quick sim, Watch and the composite layer

This chapter covers the two non-GameSim engines and everything they share with GameSim. **Quick** is `bulk_event_model.py` (a coarse possession-episode event generator) driven from `game_manager._simulate_game_lightweight`, which turns team strength, stars, tactics, morale, condition, fatigue, parity and the scoring slider into two goal expectations. **Watch** is `spatial_hockey_engine.SpatialHockeySim` (0.1 s agent sim, steering from `positional_rules.py`) run on a background thread by `native_ui/screens/watch.py`. The **shared contract** is `engine_contract.py` (stat keys, manpower/standings rules, invariants) plus `definitions_ledger.py` (metric meanings). `parity_engine.py` is a cross-game form/compression multiplier used by all three live engines. The **composite layer** is `attribute_composites.py`, `mesh_system.py` and `scenario_composites.py`. Project rule (CLAUDE.md, 2026-12-31): every engine (Full, Quick, Watch) must use composites. Today GameSim uses mesh heavily and attribute/scenario composites lightly, Quick uses three mesh helpers, Watch uses none, and most of the layer is reachable only from the dead `quick_sim.AdvancedGameSim`. Lane B (Claude B, PD-61, branch `claude/b-composites-core`) owns every engine file in this chapter.

## Map

| Path | Lines | Role | Key classes / functions |
|---|---|---|---|
| `bulk_event_model.py` | 1269 | Quick engine: episodes -> events -> stats; replay/boxscore adapters | `simulate_bulk_game` 617, `_Side` 365, `_lineup_dress` 202, `dress` 140, `_eligible` 183, `_weights` 319, `_chemistry` 356, `compact_event_log` 1116, `replay_event_log` 1185, `replay_game_stats` 1240 |
| `game_manager.py` (quick region) | 15024-16990 | Expectation builder + result booking for Quick | `_simulate_game_full_batch` 15024, `_calculate_team_strength` 15076, `_calculate_star_player_effects` 15131, `_career_morale_modifier` 15233, `_select_starting_goalie` 15856, `_lightweight_league_context` 16373, `_apply_bulk_event_result` 16427, `_simulate_game_lightweight` 16622, `_lightweight_expectation_modifiers` 16788; deprecated `_generate_player_stats` 15253, `_lightweight_team_stats` 16239 |
| `game_manager.py` (routing) | 6453, 10319, 11399 | Who runs which engine | `_process_todays_games` 6453, `_simulate_games_batch` 10319, `_sim_game_guaranteed` 11399, `_league_sim_detail` 14526, `_update_standings_fast` 11497 |
| `spatial_hockey_engine.py` | 3647 | Watch engine (authoritative when watched) | `SpatialHockeySim` 133, `Agent` 115, `_build_units` 368, `_faceoff` 1121, `_carrier_decide` 1320, `_shoot` 1777, `_shot_probability` 1804, `_resolve_shot` 1870, `_goal` 2004, `_step_fixed` 2170, `_maybe_penalty` 2265, `_shootout` 3214, `run_paced` 3450, `run` 3496, `_flush_season_stats` 3524 |
| `positional_rules.py` | 1492 | Pure, deterministic shape/decision scores for spatial | `plan_team` 882, `carrier_options` 1210, `breakout_options` 1111, `faceoff_plan` 1391, `gap_target` 1073, `pinch_decision` 996, `goalie_target` 1332, `sense_profile` 212, `normalize_systems` 180, `TeamSystems` 148 |
| `native_ui/screens/watch.py` | 4614 | Qt Watch screen; starts/paces spatial, records result | `_ensure_live_sim` 644, `_finish_sim` 944, `_finish_sim_impl` 965, `_mark_schedule_watched` 866, `WatchScreen` 1435, coach handlers 2060-2115 |
| `engine_contract.py` | 791 | Stat keys, rules, event envelope, invariant report | `CANONICAL_STAT_KEYS` 101, `ALIASES` 123, `target_skaters` 243, `standings_delta` 339, `apply_standings_result` 362, `CANONICAL_EVENT_TYPES` 455, `sync_canonical_stats` 542, `validate_game` 658 |
| `definitions_ledger.py` | 907 | Metric definitions, loud schema, PP sequence tracker, dwell | `METRICS` 108, `REQUIRED_FIELDS` 233, `FORBIDDEN_FIELDS` 243, `compute_metrics` 316, `AdvantageSequenceTracker` 550, `DwellSegmentAccumulator` 605, `make_canonical_block` 666, `hazard_probability` 761 |
| `parity_engine.py` | 378 | Cross-game form + standings compression | `pregame_multiplier` 281, `record_result` 178, `new_season` 83, `_records` 80 (module global) |
| `attribute_composites.py` | 707 | 9 weighted composites + bounded amplifier; talent tiers | `_COMPOSITES` 52, `raw_composite` 270, `circumstance_shift` 380, `composite_amplifier` 509, `apply_amplifier` 540, `talent_tier` 610 |
| `mesh_system.py` | 2684 | Non-talent "mesh" texture, form ledger, shared shot/assist/grade decisions | see composite section |
| `scenario_composites.py` | 934 | 18 scenario battles, schemed-threat, one-timer gates, LiveHeat | `SCENARIOS` 61, `apply_scenario` 308, `schemed_factor_for_shooter` 534, `onetimer_talent_gate` 803 |

## How it works

### Which engine runs a game (routing)

| Game | Path | Engine |
|---|---|---|
| User's game, watched on Watch screen before Continue | `watch._ensure_live_sim` 644 -> `SpatialHockeySim.run_paced` 3450; day loop skips it (`game.get('watched')`, game_manager.py:6506) | spatial |
| User's game, not watched | `_process_todays_games` 6453 -> `GameSim(...)` 6687 (high_fidelity for user team) | GameSim (any league detail, preseason too) |
| User's game, mode 'watch' via legacy dialog | `_simulate_game_with_pbp_visual` 6587 (Tk; broken in native bundle, see traps) | GameSim + Tk viewer |
| Other NHL regular-season games, NHL detail `'full'` (default) | `_simulate_games_batch` 10319 -> `_sim_game_guaranteed` 11399 -> `_simulate_game_full_batch` 15024 | GameSim (coarse) |
| Other NHL games, NHL detail `'quick'`, or any preseason exhibition | `_sim_game_guaranteed` -> `_simulate_game_lightweight` 16622 | **bulk_event_model** |
| GameSim batch raised | tier 1 retry in `_sim_game_guaranteed` 11436-11441 | bulk_event_model |
| Bulk raised | `_slate_deterministic_result` 13461, then seeded coin flip | none |
| Playoffs | `playoff_system.py:1413` `GameSim(..., is_playoff=True)` | GameSim |
| AHL and every non-NHL league | filtered out of the day loop (game_manager.py:4687 `item.get('league','NHL') != 'NHL'`); AHL runs `ahl_league.simulate_ahl_scheduled_day` (game_manager.py:6415, Poisson) | not these engines |

So with default settings (`native_ui/screens/setup.py:662` `_SIM_DEFAULTS = {"NHL": "full", ...}`) bulk runs only preseason and fallbacks. It becomes "most of the schedule" only when the player sets NHL to Quick. The AHL "quick" setting does not route AHL games to bulk. `_league_sim_detail` (14526) reads `self.game_manager.sim_detail` (self-reference set at game_manager.py:342) and defaults user league to `'full'`, others `'quick'`. `sim_detail_levels.normalize_level` maps anything not `full`/`quick` to `quick`.

### Quick: expectation build (`GameManager._simulate_game_lightweight`, game_manager.py:16622)

1. `home_strength = _calculate_team_strength(home) + 0.035` (home edge), away without (16632-16633). Strength (15076): top 9 F x0.6, top 6 LD/RD x0.3, top 2 G x0.1 weighted overall, `0.5 + (avg-70)/40` clamped [0.5,1.0]; cached per team name in `_strength_cache`, cleared once per sim day (4850).
2. `reputation_system.situations_factor` once per team (16638-16643).
3. `_calculate_star_player_effects` (15131): tiered `offensive_boost` (top 3 F, cap 0.4), `defensive_reduction` (top 2 D + top G, goalie tiers to 0.60, weak goalie continuous floor -0.85), `clutch_factor` from `team_clutch.team_clutch_factor`.
4. `base_goals = scoring_balance.LIGHTWEIGHT_BASE_GOALS` (2.77, scoring_balance.py:342); `exp = base + (strength-0.75)*2.2` (16678-16679).
5. Talent gradient: `LIGHTWEIGHT_TALENT_K * (top15 avg - LIGHTWEIGHT_TALENT_CENTER)` (16683-16700).
6. Subtract opponent `defensive_reduction` (16703-16704); league recenter `lightweight_league_correction(_lightweight_league_context())` (16713-16721, NHL teams only, cached per date); clamp [1.0, 4.5] (16723-16724).
7. `_lightweight_expectation_modifiers` (16788): `tactics.matchup_modifiers` goals x pace, PP/PK nudge x0.15, away-rush x home-ice dampener; situations `xg_mult`; `_career_morale_modifier` (+/-3%); condition (downside only, <82 avg, cap -6%); `team_fatigue_factor x lightweight_fatigue_recenter`; scoring slider `resolve_scoring_rate`.
8. Clutch tilt +/-0.08 (16741-16750); parity `pregame_multiplier` both sides unless preseason (16757-16765).
9. `simulate_bulk_game(home, away, hexp, aexp, home_goalie=_select_starting_goalie(home), away_goalie=...)` (16766-16771). No `rng`, `pace_mult` or `ot_home_edge` is passed, so the global `random` stream is used.
10. `_apply_bulk_event_result` (16427) books stats; `parity_engine.record_result` unless preseason (16778-16785). Returns a 4-tuple `(winner, loser, scores, went_to_ot)`. There is no shootout flag in this tuple (see traps).

`_select_starting_goalie` (15856): designated G1/G2 via `position_training.canonical_lineup_slots`; `line_control == 'gm'` -> G1 always; else backup with p = 0.08 + 0.15*consecutive starts, +0.35/+0.15 for starter condition <55/<70; tracker `self._goalie_tracker` (transient).

### Quick: the event model (`bulk_event_model.simulate_bulk_game`, 617)

Setup, per side `_Side.__init__` (366):
- Dress: `_lineup_dress(team)` (202) when `team.lineup` has any canonical slot: LW/C/RW 1-4, D1-6, G1-2, holes filled from best eligible of the same group, then the other skater group; PP1/PP2 units from `PP{u}_{LW,C,RW,D1,D2}` (>=4 men), PK from `PK{u}_{F1,F2,D1,D2}` (>=3). Otherwise `dress(team)` (140): best 12F/6D/goalies by overall, AHL emergency fill, then cross-position fill. `_eligible` (183) uses `ir_system.dress_eligible` plus suspension/season_ineligible.
- Starter: caller's goalie if eligible and rostered, else first dressed goalie. `goalie_conversion_mult` (407): +2% per overall point below the best eligible goalie (cap 1.35), divided by the OOP factor if a skater is in net (cap 1.60).
- Lines `[fwds[0:3]...]`, pairs `[defs[0:2]...]`. Goal weights `gw` / assist weights `aw` from `scoring_balance.star_scoring_weight` (scoring_balance.py:147) x D_GOAL_WEIGHT 0.62 (goals) or 0.82 (assists) x `player_archetypes.get_tendency` ("shoot"^0.5 / "pass"^0.8) x OOP factor.
- Constructed PP units: top 4F + top D by gw+aw blend, next 4F + next D; PK: 2 non-PP1 forwards + 2 D by `defensive_awareness`. Designated units override. ST de-stack guard (446-503): nobody on both PP units or both PK units, max two ST units per player, backfill.
- `discipline` = mean skater discipline; `vol_scale = clamp((exp/2.6)^0.35, 0.75, 1.30)` (508); `base_conversion = exp/(29.5*vol_scale)/1.24` (509); `mean_shooting` gw-weighted (519).

Game loop:
- `_env = clamp(gauss(1,0.16), 0.55, 1.7)` scales both sides' conversion (639-641): a per-game scoring environment.
- Regulation (1007-1017): `faceoff(0.0)`, then episodes of `max(8, gauss(27/pace, 7))` s until 3600; penalties expire at episode start; `pp_sequence_for` resets when both sides are even; a period-start faceoff when an episode starts just past 1200/2400.
- `episode(t, dur, ot)` (687):
  1. Attacker: share `0.5 + 0.18*(exp_h-exp_a)/sum - 0.012*goal_diff`, clamped [0.38,0.62] (700-704).
  2. Strengths via `strength(idx)` (646) from penalty counts. `pulled`: t>3420, attacker trailing by 1-2 at EV; `en_target`: attacker leading by 1-2, defender at EV (707-710). Pulled side uses its PP unit (5 men, not 6).
  3. Units `atk.unit(rng, state)` (587): PP1 78% / PP2; PK1 65%; ES line weights .36/.27/.21/.16, pairs .40/.33/.27. TOI += dur for every unit member.
  4. Entry: controlled with p = 0.45+0.2*chem (`mesh_system.chemistry_input` via `_chemistry` 356).
  5. Hit (733): p 0.30/episode; hitter weighted by `checking` x OOP; victim random attacker; injury p = 0.011*(0.6+injury_proneness/80).
  6. Giveaway/takeaway 10% (750).
  7. Penalty (758): only when attacker is at EV; defending team only; p = 0.048 x clamp(1+(73.3-disc)*0.016, 0.45, 1.9); culprit weighted by (100-discipline); 85% 2 min, 10% 4 min, 5% 5 min (765); PPO counted once per advantage sequence; faceoff; episode ends.
  8. Attempt gate (785-812): base 0.832/0.955/0.30 (EV/PP/SH) x vol_scale x `scoring_balance.score_state_volume_mult(...)**0.38`, x1.18 pulled, x1.15 OT, cap 0.97. Failure: 35% stoppage faceoff.
  9. Shooter (817): gw^(0.62 PP / 0.88 else) x OOP. Touch chain (821): p 0.90+0.08*chem, decays x0.92, max 4, weights aw^1.2; assists = last two distinct non-shooter touches.
  10. Location: position-aware tables `_LOCATION_W_F/_D` (111-112); grade A (crease/low slot 55%), C (point/wings 60%), else B.
  11. Fate (849-891): `mesh_system.shot_fate(shooter, defenders=d_unit, grade, location, distance, block_level=2.2, miss_level=0.82)`, no `situation` passed. Blocked: 20% faceoff; missed: 35% faceoff.
  12. On net: SOG, xG `mesh_system.grade_xg_value`, matchup row (A/B by line pair).
  13. Conversion (903-937): `base_conversion x _GRADE_MULT{A 1.9, B 1.0, C .45}` x finishing `exp((shooting-mean)/150 F or 300 D)` clamped [.87,1.15] x shooter OOP x defending-unit OOP leak x `goalie_conversion_mult` (not on EN) x morale +/-3% x (0.92+0.16*chem) x PP 2.05 / pulled 1.25 / SH 0.70; EN: min(0.65, p*6); OT x1.25; cap 0.80.
  14. Save (938): goalie line save+SA unless EN; 35% faceoff. Goal (953): goal, assists, PP goal ends the earliest opposing minor (981-984), +/- on EV/SH/EN, goalie GA unless EN, faceoff, returns attacker index.
- OT (1018-1027): tied -> `penalties.clear()`, episodes of gauss(20,5) s from 3600 to 3900, first goal ends. No 3v3 personnel: ES lines as usual, only x1.15 volume / x1.25 conversion.
- Shootout (1028-1040): `share = 0.5 + 0.35*(exp diff)/sum + ot_home_edge`, clamp [.35,.65], +1 goal to the winner, `team_stats["shootout_win"] = True`, `goals_by_period["5"] = 1`, one `shootout_goal` event. No shooter or goalie is credited.
- Post (1041-1076): team totals, commentary enrichment `commentary_micro_events.enrich_event` + `feed_summary`, matchup table. Returns `{matchups, score, went_to_ot, shootout, events, commentary, sides, injuries}`.

### Quick: booking (`GameManager._apply_bulk_event_result`, 16427)

Per side: stash `team_stats`; if not preseason add goals, assists, shots, PPG, PPA, hits, takeaways, blocked_shots, penalties, PIM, +/-, GP to `p.stats`; hat-trick notable; `_check_player_records`; `condition_system.apply_postgame_wear` on derived TOI with real rest/travel; goalie saves/SA/GA/GP, minutes 60 or 65, `game_classes.record_goalie_decision(went_ot=...)`, shutout, `_update_goalie_stats`, `sync_player_stat_mirrors`. Stashes keyed `(home_name, away_name)`: `_lightweight_stats_by_game`, `_bulk_matchups_by_game`, `_bulk_commentary_by_game`, `_bulk_event_log_by_game` (`replay_event_log`), `_bulk_game_stats_by_game` (`replay_game_stats`), `_lightweight_toi_by_game`. Hit injuries: `injury_data.hit_injury_spec(randint(1,4), {"dirty": False, "big": True})` then `apply_injury`. Canonical block `definitions_ledger.make_canonical_block("lightweight", ...)` into `_last_lightweight_canonical_block` (16612). The batch recorder pops those stashes into `game_result` (10588-10633, `'generator': 'bulk'`).

### Watch: lifecycle (`native_ui/screens/watch.py`)

`_ensure_live_sim(game)` (644): refuses if a sim thread is alive; `_next_game`; refuses on Continue blockers (`game.get_continue_state()`) and on a fixture not dated today; `_playoff_context`, preseason flag; seed `rng_state.event_seed(gm.rng_seed, "watched-game", date, home, away, preseason, po, series_game)` (720); `SpatialHockeySim(home, away, seed, is_playoff, series_game, preseason)` (727); `_grudge_week_market` pregame (742); a listener pushes every event into a `queue.Queue` and `_watch["events"]` (cap 8000); thread `_run` calls `sim.run_paced(_pace)` (780), where `_pace` reads `_watch["pace_rate"]` / `pace_pause`; `finally` -> `_finish_sim` (944).

`_finish_sim_impl` (965): exactly-once guards (`sim._watched_result_recorded`, schedule entry already watched); refuses incomplete games; computes `went_ot/went_so` from notable events (1059-1063); calls `gm._process_single_game_result(today, home, away, winner, loser, (hs, aws), events, notable, sim, stats_from_events=False, preseason=...)` (1076), which records, books standings and re-derives OT/SO from `sim.period` / `sim._so_winner` (game_manager.py:9241-9251); then GP credit (1188), `_narrative_postgame(..., roll_incidents=False)` (1197), `headlines.drain_sim_headlines`, and `_mark_schedule_watched` plus an independent re-scan (1226). Every failure path leaves the entry unwatched so the day sim re-sims it.

Coach controls (GUI thread, 2060-2115): `sim.set_line(side, f_line=n)`, `set_forecheck(side, cur+delta)` (clamp 0.5-1.6), `call_timeout(side)`, `pull_goalie(side, not cur)`. `set_systems` and `swap_goalie` exist on the sim but have no button.

### Watch: the engine (`SpatialHockeySim`)

`__init__` (246): seed (or `random.getrandbits(63)` from the career stream), 7 independent RNG streams `agents/faceoff/decisions/shooting/penalties/puck/shootout` (261-266); `record_stats = not preseason`; parity multipliers unless preseason (276-285); systems `normalize_systems(tactics.team_tactics(team))`; `_build_units` (368); opening `_faceoff`.

`_build_units` (368): applies accepted `coach_role_requests` on a copy unless `line_control == 'gm'` (376-412); `eligible` (416); `slot(key)` maps flat `F1_LW`/`D1_L` keys through `canonical_lineup_slots` (443); `pick(p, pool)` (472) fills by role then any; G1 = starter (494), G2 = dressed backup agent (499); one canonical stat line per agent from `engine_contract.new_stat_line` (511). `_mk` (526) sets `oop_factor` via `position_training.performance_modifier` for designated players only, and caches sense attrs x OOP.

Step: `step(dt)` (2144) accumulates into fixed 0.1 s substeps. `_step_fixed` (2170): dwell sample, `t += dt; clock -= dt` (2184), zone/possession time, stoppage countdown (returns early), penalty expiry -> `_restore_strength` + `_observe_pp_sequences`, `_maybe_penalty`, `_refresh_plans` every 0.75 s (`_plan_side` 707 -> `positional_rules.plan_team` 734), carrier decision every 0.34-1.10 s by zone -> `_carrier_decide` (1320), `_move_puck` (2445), `_check_rules` (2813, offside/entries), `_move_agents`, `_line_changes` every 0.5 s (3134), metrics, `_end_period` when clock <= 0, `skate` snapshot every 0.2 s if listeners.

Decisions and outcomes:
- Carrier (1320): options from `positional_rules.breakout_options` (own third) or `carrier_options` (1210); these are pure geometry (distance, angle, lanes, pressure, support, system keys) and read no player skill. Weights `exp(score/7)` then many multipliers (shoot x5.6, prime x3.8, rebound/rush x1.8, PP `special_teams_shoot_mult` 613, PK clear-first, late-tied caution), sampled from the `decisions` stream (1562-1571).
- Shot (1777): aim error from `shooting`/`shot_accuracy` x OOP; a flight at 104 ft/s; blocks during flight are a geometric hazard: a defender within 3.4 ft at `hazard_probability(0.50, dt)` (2664), with no blocking attribute.
- `_resolve_shot` (1870): distance, angle, screens, pressure; `_shot_probability` (1804): `0.25*exp(-d/34)*(1-0.5*angle)` x parity x `0.82+(shooting*oop-70)*0.008` x screen/pressure x subadditive context (one-timer 1.4, rebound 1.44, rush 1.21, PP 1.65) x goalie `1-(goaltending*oop-70)*0.009` x positioning offset; EN floor 0.78/0.45; clamp [0.012, 0.82]. Off-net: deflection rescue 24% with an attacking screen (assist touch booked), else miss/over-glass. Save: freeze p `_freeze_probability` (1860, rebound_control) or a spill to the boards.
- `_goal` (2004): delayed-penalty wash/reduce, PP goal terminates one minor or stages a double, SH/EN flags, assists = last two distinct teammates in `_assist_chain`, +/- except PP goals, goalie GA, relief swap after 5 GA in P1-3 once (2097-2104), center faceoff.
- Forced turnover (2455-2497): within 4.6 ft, rate 0.24 adjusted by zone/job/forecheck/wall, `+(defense-puck_control)*0.012`; 35% of them also book a hit (2474). These are the only hits spatial produces.
- Penalties (`_maybe_penalty` 2265): hazard 0.0016/s (x0.8 playoffs), 65% against the non-carrier side, at most 2 per side, needs >3 skaters; culprit weight from `discipline` and `aggressiveness`; `_INFRACTIONS` (2260); double 35% of high-sticks, major 30% of boarding, misconduct 2%; delayed penalty 85% when the other side has the puck (extra attacker); `_apply_penalty` (2322) removes the culprit, `_special_units` (2414: PP = F line 1 or the accepted `pp1` role-request line + D1; PK = best `defense` F line 2-4 + D pair), PP sequences via `definitions_ledger.AdvantageSequenceTracker`.
- Line changes (3134): shift thresholds by line, safe-change rule, icing no-change; auto goalie pull for **both** sides at diff -1 under 100 s or -2 under 150 s (3156-3162).
- Periods (`_end_period` 3170): attack direction flips every period; playoff OT = repeating 20-min 5v5; regular season OT = 300 s, 3v3 (`_set_ot_units` 3164); then done.
- Completion: `is_complete` (3354) is state-based; `_finalize_if_complete` (3379) runs `_shootout` (3214) if tied in the regular season, then `_roll_watched_injuries` (3309, general roll at `injury_data.QUICK_ENGINE_GENERAL_RATE`, dressed players only, skipped when `record_stats` is False).
- `run_paced` (3450): advances `pace()` game-seconds per wall-second in batches of at most 400 steps; raises if incomplete; `engine_contract.sync_canonical_stats(self, "spatial")`; `_flush_season_stats` (3524) or restore the pre-game stat snapshot for preseason; `game_end` event; returns `(winner, loser, scores, game_log, notable_events)`. `run` (3496) is the headless equivalent through `run_game` (3402, max_t 4300 / 20000 playoffs).
- `_flush_season_stats` (3524): parity `record_result`; GP for agents with toi>0; GWG and goalie decision from `_goal_seq` / `_goal_goalies`; goalie saves/SA/GA/minutes/decision/shutout; skater goals/assists/shots/+/-/hits/blocks/takeaways/PPG/PPA/PIM/penalties plus extended fields (`time_on_ice`, `pp_toi`, `pk_toi`, FO W/L, giveaways, SHG, SHA, ENG, attempts, misses, GWG).

### positional_rules in one paragraph

All logic runs in an attack-relative frame `u = dir*x`. `plan_team` (882) classifies a phase (`classify_phase` 272: breakout / neutral_attack / oz_established / dz_coverage / neutral_defend / forecheck / loose, plus PP/PK shapes), builds spots per system (`_dz_spots` 506, `_forecheck_spots` 590, `_nz_defend_spots` 622, `_breakout_spots` 659, `_oz_spots` 685, `_pp_spots` 748, `_pk_spots` 774), chooses one loose-puck chaser by arrival time, assigns spots with role bonus and hysteresis (`_assign_spots` 443), adds D pinch reads (`pinch_decision` 996) and a goalie plan (`goalie_target` 1332). Spatial calls it with `apply_sense=False` and applies its own persistent sense offsets from `sense_profile` (212; hockey_iq, anticipation, positioning, work_rate, aggressiveness), resampled on phase change (`_plan_side` 748-757). `TeamSystems` keys are the `tactics.py` catalog ids (`forecheck_122`, `dz_box`, `one_three_one` ...).

### The shared contract

- `engine_contract` is the stat-key and rules contract. In this module **"bulk" means GameSim** (`ALIASES["bulk"]` maps GameSim's `g`/`faceoffs_won`...). `sync_canonical_stats(sim, engine)` (542) is called by spatial (3415, 3422, 3484) and GameSim (simulation.py:3194). `validate_game` (658) is called only by `contract_report` (spatial 3423, simulation.py:3229) and tests. bulk_event_model has no contract adapter.
- `definitions_ledger`: generator names `spatial` / `bulk` (= GameSim) / `lightweight` (= bulk_event_model). `REQUIRED_FIELDS["lightweight"]` is 5 fields, everything else is `FORBIDDEN` (233-247). `AdvantageSequenceTracker` is used by spatial and GameSim; bulk_event_model has its own `pp_sequence_for` logic (643, 773) and emits no `power_play_start` event.
- `parity_engine.pregame_multiplier(team, opp, playoffs)` (281): form +/-4%, skid coach adjustment up to +6.4% (needs `team.head_coach`), new-coach bounce +5% over 10 GP, leader pride up to +2%, target-on-back +2% vs top 5, trap-game -1.5% (table tiers need 15 GP), clamp [0.90, 1.12]. Channels: bulk multiplies goal expectation (16757-16764), spatial multiplies xG (1811), GameSim multiplies expected goal on shot quality (`_parity_factor` simulation.py:13382, used at 7535). `record_result` is called by bulk (16780), spatial (3529) and GameSim `run` (simulation.py:3172, which includes playoff games).

### The composite layer

**attribute_composites** (`_COMPOSITES` 52): 9 composites, each a weighted sum of real Player attributes (weights sum to 1, asserted at import): `chance_creation` (vision .30, passing .20 ...; rails .97-1.03), `finishing` (harmonic via `mesh_system.finishing_rating` 513; rails .94-1.06), `defensive_play`, `physicality` (returns `hitting_model.hitting_rating`), `faceoff`, `puck_retrieval`, `goalie_save` (.97-1.03), `skating` (x `hitting_model.skating_modifier`), `discipline` (inverted use). `raw_composite(p, key)` (270) gives 1-100. `circumstance_shift` (380) adds [-3,+3] points from energy (sim.player_fatigue / goaltender_fatigue / game_energy), morale, home ice, late close-game clutch, rivalry heat (`physicality.rivalry_heat_between`, fallback `sim._live_heat`). `composite_amplifier` (509): `1 + R*tanh((raw+shift-70)/20)` clamped to the rails. `apply_amplifier(prob, player, key, sim, team, energy, invert)` (540) is the one-line hook. The module also owns the talent tier table (`talent_tier` 610, `tier_index` 635, `tier_proxy_overall` 672) used widely by AI/UI.

**mesh_system**: `mesh_factor` (258; chemistry/system fit/morale/form with an alignment kicker, [0.90,1.22]), `mesh_chance_factor` (289, half coupling), `chemistry_input` (188), `finishing_rating` / `shooter_skill_composite` (513/537), `goalie_skill_composite` (552), `shooter_finish_mult` (308), assist model (`playmaking_score` 581, `relationship_mult` 598, `assist_weight` 613, `record_assist_pair` 640), form ledger `record_performance` (935; writes `mesh_form` and `recent_game_grades`, which `form_rating.py` reads), shot fate (`shot_fate` 1534 = `resolve_blocker` 1403 + `shot_block_prob` 1434 + `shot_miss_prob` 1494), chance grading (`roll_chance_grade` 1913, `CHANCE_GRADE_FINISH_MULT`, `CHANCE_GRADE_CLAMP`, `grade_xg_value` 1683), personal ceilings (`personal_grade_ceiling` 2237, `ceiling_scenario_mult` 2141, `goalie_clamp_factor` 2276), consistency (`roll_consistency_factors` 2339, `consistency_conversion_mult` 2351), rebounds (`rebound_chance` 2440, `netfront_finish_chance` 2404), coach instructions (`coach_instruction_effects` 2519, `coach_instruction_efficacy` 2563).

**scenario_composites**: `SCENARIOS` (61), 18 battles (offense composite weights vs defense composite weights, rails, story, tags); `scenario_rating` (261, mean of weighted `raw_composite` + shift over participants); `battle_amplifier` (286); `apply_scenario(prob, offense, defense, key, sim, off_team, def_team)` (308); schemed-against-superstars `apply_schemed_threat` (454) / `schemed_factor_for_shooter` (534, >=90 overall only, linemate relief); `combine_stacked_amplifiers` (638); `point_shot_talent_gate` (789); `onetimer_talent_gate` (803); `onetimer_archetype_factor` (835); `LiveHeat` / `add_live_heat` / `live_heat_value` (885-934).

**Who calls what (production files only; quick_sim.py lines >= 1042 are inside the dead `AdvancedGameSim`)**

| Function | GameSim (simulation.py) | Quick (bulk_event_model) | Watch (spatial) | Only dead AdvGS (quick_sim.py) | Elsewhere |
|---|---|---|---|---|---|
| `attribute_composites.apply_amplifier` | 6625 (`defensive_play`, blocker weight inside `shot_fate` situation) | - | - | 4250 (finishing, goalie_save), 5233 (defensive_play), 5507 (puck_retrieval), 5763 (discipline, inverted) | - |
| `raw_composite` | via finishing in mesh | - | - | - | line_chemistry.py:162, game_classes.py:2008, player_generator.py:821, scenario_composites |
| `get_composite_ratings` | - | - | - | - | scout_perception.py:382-414 (UI) |
| composites `chance_creation`, `physicality`, `faceoff`, `skating` as amplifiers | - | - | - | - | never used as amplifiers |
| `mesh.chemistry_input` | via mesh_factor | 359 | - | - | - |
| `mesh.shot_fate` | 6585 (`_resolve_shot_fate` 6568) | 851 | - | 4567, 5197 | - |
| `mesh.grade_xg_value` | - | 892 | - | 4840 | advanced_metrics.py:201, tactical_report.py:225, boxscore.py:426 |
| `mesh_factor` / `mesh_chance_factor` | 7560 / 7328, 7423, 10285 | - | - | 4376 / 2857 | - |
| `shooter_skill_composite`, `shooter_finish_mult` | 5142, 7513, 8011 / 7514 | - | - | 2754 | - |
| `goalie_skill_composite` | 12853 (`_calculate_save_probability` 12844) | - | - | 5148 | - |
| `roll_chance_grade`, `chance_grade_finish_mult` | 6870 / 12700, 12733 | - | - | 3759 / 3760 | - |
| `personal_grade_ceiling`, `ceiling_scenario_mult`, `goalie_clamp_factor` | 7816, 7817, 7837 | - | - | 3748, 4055-4079 | - |
| `roll_consistency_factors`, `consistency_conversion_mult` | 1285, 7785 | - | - | 1179, 4040 | - |
| `defensive_contest_mult`, `defense_point_shot_discount`, `archetype_finish_tilt` | 7755, 7702, 7703 | - | - | 4273, 4309-4310 | - |
| `netfront_finish_chance`, `rebound_chance` | 8119, 8075 | - | - | 4904, 5006 | - |
| assist model (`playmaking_score`, `relationship_mult`, `assist_weight`, `record_assist_pair`) | 7308-7330, 7421-7423 | - | - | 3653-3721 | game_manager.py:9836 (`assist_weight` in event-derived stats) |
| `record_performance` (form ledger) | 3148 | - | - | 3561, 3574 | - |
| `coach_instruction_effects` / `_efficacy` | 9041 / imported at 9042 but not used (fixed 0.7) | - | - | 1383-1384 | impact_system.py:342 |
| AdvGS-only mesh | - | - | - | `effective_goalie_skill` 4192, `recalibrated_shot_chance` 4204, `screen_goalie_mult` 4288, `netfront_spot_win` 5532, `tip_goal_chance` 5560, `select_setup_man` 3685, `situational_goalie_skill` 5137, `instruction_penalty_mult` 5745, `ai_coach_instruction_for` 1319; constants mesh_system.py:1356-1357 `ADVGS_BLOCK/MISS_LEVEL` | - |
| mesh with no caller anywhere | | | | | `primary_assist_score` 1187, `pass_lane_contest_mult` 1214, `recipient_openness_mult` 1237, `takeaway_prob` 1260, `hit_puck_win_prob` 1280, `is_goalie_position` 359 |
| `scenario.onetimer_talent_gate` / `onetimer_archetype_factor` | 6700-6701 (`_determine_shot_type`) | - | - | 4123-4124 | - |
| `apply_scenario` | - | - | - | 4004 (breakaway), 4233 (d_to_d_onetimer), 5438 (rush_chance), 5609 (netfront_scramble) | - |
| other 14 scenarios (`odd_man_rush`, `point_shot_traffic`, `cycle_grind`, `zone_entry`, `board_battle`, `pp_seam_play`, `pk_clear`, `pp_faceoff_setplay`, `late_push`, `protect_lead`, `ot_3v3_dash`, `empty_net_gamble`, `goalie_puckplay`, `draw_penalty`) | - | - | - | - | no caller |
| `schemed_factor_for_shooter`, `combine_stacked_amplifiers`, `point_shot_talent_gate`, `LiveHeat`/`add_live_heat` | - | - | - | 3868, 3983, 4245, 1082-1086/5784 | `live_heat_value` no caller |

Net: Watch uses no composite at all (spatial imports only `engine_contract`, `definitions_ledger`, `positional_rules`, `parity_engine`, `tactics`, `position_training`, `coach_role_requests`, `injury_data`, `commentary_micro_events`, `game_classes`). Quick uses `mesh.chemistry_input`, `mesh.shot_fate` (attribute-based blocker/miss) and `mesh.grade_xg_value` (analytics only).

### Engine comparison

| Decision | GameSim (Full) | bulk_event_model (Quick) | SpatialHockeySim (Watch) |
|---|---|---|---|
| Faceoff taker | random centre on ice (`_resolve_faceoff` 8315) | centre chosen from the first 4 designated/natural centres at .34/.28/.22/.16, not tied to the line on ice (655-686) | on-ice C, else first skater (1157-1160) |
| Faceoff odds | `_calculate_faceoff_skill` (8575): raw `faceoffs` x energy x familiarity + 0.3 x awareness by zone + PP 3 / PK 5, `_battle_margin(...,15,0.22)` (3912) | `0.5 + (fo_h*oop - fo_a*oop)*0.004`, clamp [.32,.68] (672-676) | `0.5 + (fo_h*oop - fo_a*oop)*0.006`, clamp [.35,.65] (1161-1162) |
| Faceoff composite | no (`faceoff` composite unused) | no | no |
| Shot volume | zone-tick state machine, tactics, score-state table | attempt gate per episode x vol_scale x score-state^0.38 (785-812) | carrier option sampling, geometric (1425-1571) |
| Block / miss | `mesh.shot_fate` with nearest-3 pool, system/DZ/pressure/tactics/tendency + `defensive_play` amplifier, GAMESIM levels 2.10/0.43 | `mesh.shot_fate`, whole defending unit, no situation, levels 2.2/0.82 | block = geometric hazard within 3.4 ft (2661-2683); miss = aim gauss from `shooting` (1796-1800) |
| Conversion | chance grade (`roll_chance_grade`), finishing composite (`shooter_finish_mult`), mesh_factor, contest, consistency, personal ceiling x goalie clamp, parity, `GAMESIM_LEVEL_ANCHOR` 0.93 | base_conversion from expectation x grade x shooting slope x OOP x goalie gap x morale x chemistry x PP/SH/EN/OT (903-937) | `_shot_probability` (1804): distance/angle, raw `shooting`, screens, pressure, context premiums, parity |
| Save | `_calculate_save_probability` (12844) on `goalie_skill_composite` | not a goalie roll: only the starter-vs-best-goalie gap (407-421) | raw `goaltending` slope 0.009 + positioning offset; `rebound_control` decides freeze vs spill |
| Penalties | background hazard `BACKGROUND_PENALTY_PROB` 0.0096/sub-tick (3565) x on-ice mean discipline (3586-3597), `_call_background_penalty` (8904): 55% defending team, culprit weight (100-disc); hit penalties from hitting_tendency/discipline (6316); `_book_penalty` 9397 | 0.048/episode x defending discipline, only at EV, only defending team, 2/4/5 min (758-784) | 0.0016/s hazard, 65% non-carrier, discipline + aggressiveness weight, named infractions, delayed calls, max 2 per side (2265-2310) |
| PP/PK units | `quick_sim.resolve_game_lineup` + line_chemistry/deployment_policy | designated `PP{u}_*`/`PK{u}_*` slots, else constructed; de-stack guard | ES F line 1 (or accepted pp1 request line) + D1; PK best defensive lines; designated ST slots ignored (2414-2444) |
| Regular-season OT | 300 s 3v3 sudden death (`_handle_overtime` 10643), `ot_drama.ot_matchup_tilt` | 300 s of 20 s episodes, 5-man units, x1.15 attempts x1.25 conversion, penalties cleared (1018-1027) | 300 s 3v3 (`_set_ot_units`), 4v3 on a penalty (566) |
| Playoff OT | repeating 20-min 5v5, golden goal after 10 OTs (10662-10682) | not supported (bulk never runs playoffs) | repeating 20-min 5v5 (3187-3201) |
| Shootout | `_handle_shootout` 10736: shuffled `team.roster` minus goalies (includes scratches), `player_traits.resolve_shootout_attempt` (shooting+deking, goaltending, traits) | no attempts; team coin with damped expectation tilt (1028-1040) | all dressed skaters sorted by `shooting`, `p = 0.32 + (shooting*oop - goaltending*oop)*0.006`, clamp [.15,.55], 3 rounds + unlimited sudden death (3214-3276) |
| Goalie pull | `goalie_pull.py` | automatic at 57:00 for 1-2 goal deficits (707) | automatic at -1 <100 s / -2 <150 s for both sides (3156-3162); user button |
| Injuries | hit injuries + general roll | hit-event hazard only (733-749), applied by caller | one general roll per team at finalize (3309) |
| Parity | shot quality, records incl. playoffs | goal expectation | xG, records unless preseason |
| Form ledger (`record_performance`) | yes (3148) | no | no |
| RNG | global `random` | global `random` (caller passes none) | 7 seeded streams per game |
| Scoring slider | level anchors | `resolve_scoring_rate` on expectation (16907) | not read |

## State

| Object / field | Defined in | Read by | Written by | Saved? |
|---|---|---|---|---|
| `team.roster`, `team.ahl_roster`, `team.lineup`, `team.line_control`, `team.team_name` | game_classes.Team | bulk `_Side`/`dress`, spatial `_build_units`, `_select_starting_goalie` | not by these engines (bulk and spatial work on copies) | yes |
| Player attributes (shooting, passing, offensive/defensive_awareness, checking, discipline, faceoffs, injury_proneness, morale, goaltending, rebound_control, skating, hockey_iq, anticipation, aggressiveness ...) | game_classes.Player | all three engines | never | yes |
| `p.coach_role_request` | coach_role_requests | spatial `_build_units` and `_special_units` | not here | yes |
| `p.stats.*` season line | game_classes.PlayerStats | UI, awards | bulk via `_apply_bulk_event_result`; spatial `_flush_season_stats` | yes |
| `p.mesh_form`, `p.recent_game_grades` | mesh_system.record_performance | form_rating, deployment_policy, trade_engine, mesh_factor | GameSim only | yes (save_load_system.py:752-754) |
| Injuries / condition | injury_data.apply_injury, condition_system | dress eligibility | bulk hit injuries and postgame wear; spatial general roll | yes |
| `team._parity_state` {form, streak, winless, coach_key, new_coach_games} | parity_engine._state | pregame_multiplier, team_clutch | record_result, League.generate_schedule reset (game_classes.py:5950-5960) | yes (save_load_system.py:2334, 5226) |
| `parity_engine._records` season table | parity_engine.py:80 | tiers | record_result | **no** (module global) |
| `game_result` dicts (event_log, game_stats, team_stats, matchup_rows, commentary, generator, overtime, shootout) | game_manager batch recorder 10588 / `_process_single_game_result` 9293 | replay, boxscore, standings backfill, tactical report | as listed | yes; event_log compacted by `bulk_event_model.compact_event_log` (save_load_system.py:2551-2618) |
| schedule entry `watched`, `watched_home_score/away_score` | watch.py `_mark_schedule_watched` | day loop skip (game_manager.py:6506) | watch | yes (save_load_system.py:2845) |
| `gm.sim_detail` | game_manager.py:202/620 | `_league_sim_detail` | setup / settings | yes (1442, load 3761 via `normalize_detail`) |
| `_strength_cache`, `_lw_league_ctx_cache`, `_goalie_tracker`, `_lightweight_*_by_game`, `_bulk_*_by_game`, `_last_lightweight_canonical_block` | GameManager | quick path | quick path | no |
| Live `SpatialHockeySim` and `_watch` dict | watch.py:530 | Watch screen | watch thread | no: a watched game in progress is lost on save/quit (entry stays unwatched, day sim re-sims) |

## Extension points

**Wire a composite into Quick or Watch (PD-61, the main open job).** Use `attribute_composites.apply_amplifier(prob, player, key, sim=..., team=team_name)` for a single actor or `scenario_composites.apply_scenario(prob, offense, defense, scenario, sim=..., off_team=, def_team=)` for a battle. Insertion points:
1. Bulk: faceoff `wh` (bulk_event_model.py:672-676, `faceoff`), hitter pick (735-738, `physicality`), penalty `pen_p` and culprit (758-764, `discipline`, inverted), shooter conversion `p_goal` (903-937, `finishing`, and a `goalie_save` term on the defending goalie), `shot_fate` call (851, pass a `situation={"composite": ...}` like simulation.py:6623-6642), entry control (722, `skating`/`chance_creation`), episode share (700, `puck_retrieval`). There is no sim object in bulk: `circumstance_shift` needs `sim` for home ice / score / clock, so pass a small shim (home_team, score or home_score/away_score, period, clock) or `sim=None` (energy 100, morale only).
2. Spatial: `_faceoff` 1161, `_shot_probability` 1812 (shooter) and 1841 (goalie), poke rate 2466 (`defensive_play` vs `puck_retrieval`), `_maybe_penalty` weight 2280-2283 (`discipline`), block hazard 2664 (`defensive_play`), `_shootout` 3238. Spatial has `home_team`, `home_score`, `period`, `clock`, so `sim=self` works; per-agent `fatigue` is 0..1, so pass `energy=100*(1-a.fatigue)`.
3. Keep rails: amplifiers must multiply existing probabilities, never replace them. Re-run the balance tests (`tests/test_bulk_event_model_onetruth.py`, `test_pd18_balance_20261230.py`, `test_scoring_retarget_20261229.py`, `test_struct4_laneB_conversion.py`) and do not loosen bands.
4. Add a wiring guard test (source or behaviour) so the hook cannot silently vanish again.

**Add a per-player stat to Quick.** `_Side.stats` template (bulk_event_model.py:523-528) and the ST-only template (530-545) -> increment in `episode` -> book in `_apply_bulk_event_result` (game_manager.py:16446-16465) -> `replay_game_stats` (1240) for the boxscore. For Watch: `engine_contract.CANONICAL_STAT_KEYS` (101) feeds `new_stat_line`; increment in spatial; add to `_flush_season_stats`'s extended field list (3629-3645). GameSim: `ALIASES["bulk"]` and `HISTORICAL_GAPS`. Then `validate_game` key-set check and `tests/test_promptpack_conformance.py`.

**Add an event type.** `engine_contract.CANONICAL_EVENT_TYPES` (455); bulk `_TYPE_MAP` (1094) and `_DESC_FREE_TYPES` (1110) if Replay must render it; commentary category table (commentary_micro_events.py); `watch._event_text` (1278) and `_HIGHLIGHT_TYPES` (watch.py:52).

**Add a Watch coach control.** Sim method beside `set_forecheck` (1227) that resets `_plan_t`; `WatchScreen` button and `_coach_*` handler using `_coach_ready()` (2046); runs on the GUI thread while the sim thread steps, so keep the write to one attribute assignment or add a lock.

**Add a penalty infraction.** Spatial `_INFRACTIONS` (2260), `engine_contract.INFRACTIONS` (433, vocabulary), GameSim lists (simulation.py:8926).

**Retune.** Bulk dials are module constants (bulk_event_model.py:47-116); spatial dials are class constants (spatial_hockey_engine.py:144-243); expectation anchors are in `scoring_balance.py` (342-352). Every dial comment carries its measurement history; add yours the same way and keep `SCORING_TARGET_GPG` (248) as the single anchor.

## Invariants and rules

- Composites rule (CLAUDE.md "Game rules"): never remove or bypass composites; disconnecting one needs Caleb's or Chris's yes by name in the PR. Lane B owns these files (LANES.md row B).
- Do not loosen a balance threshold or test to make it pass.
- Preseason and `record_stats=False` never touch season stats, parity or injuries in bulk/spatial (`preseason` checks in `_apply_bulk_event_result`, spatial 276, 3309, 3455-3462, 3527).
- Watched result is recorded exactly once, then flagged watched; failure leaves it unwatched (`tests/test_pd27_watched_exactly_once.py::test_watched_finish_applies_exactly_once_on_double_fire`, `::test_watched_finish_failure_applies_nothing_and_stays_retryable`, `::test_watched_incomplete_game_never_recorded`).
- Spatial DT invariance and isolated RNG streams (`tests/test_struct3_laneA_coarsening_dt.py::test_dt_chunking_exact_invariance`, `::test_rng_streams_isolated_and_replayable`); watched seeds come from `rng_state.event_seed` (`tests/test_rng_reroll_guards.py::test_watch_screen_passes_event_seed`, `::test_spatial_event_seed_burn_proof`).
- Shootout stops at clinch, unlimited sudden death, idempotent (`test_pd27_watched_exactly_once.py::test_shootout_*`, `::test_tied_period5_is_not_final`).
- Injured/IR/suspended/waiver players never dress (`tests/test_bulk_event_model_onetruth.py::test_injured_players_never_dress`, `::test_short_dress_emergency_recall_and_waivers_excluded`, `tests/test_watched_injuries.py::test_injured_and_ltir_do_not_dress`).
- Bulk stats reconcile with events, PP goal ends a minor, PPO is a sequence (`test_bulk_event_model_onetruth.py::test_stats_reconcile_with_events`, `::test_pp_goal_ends_minor_and_ppo_is_sequence`, `::test_production_bulk_uses_event_model_not_allocator`, `::test_distribution_parity_bands`).
- ST de-stack (`tests/test_pd18_balance_20261230.py::test_no_player_on_both_pp_or_both_pk_units`, `::test_max_two_st_units_and_units_backfilled`).
- Designated lines/G1/OOP honoured in bulk and spatial (`tests/test_oop_g1_canonical.py::test_bulk_dresses_designated_lines_and_g1`, `::test_spatial_native_oop_lineup_dresses_designated`, `::test_select_starting_goalie_respects_g1`).
- Contract: manpower table, period lengths, standings points/tiebreaks, identical canonical keys for spatial and GameSim, sync idempotent, AdvGS has no production caller (`tests/test_promptpack_conformance.py::test_manpower_table`, `::test_same_fixture_invariants_both_engines`, `::test_sync_is_idempotent`, `::test_dead_engine_has_no_production_caller`).
- Parity and score-state wired on every path (`tests/test_scoring_retarget_20261229.py::test_parity_and_score_state_wired_every_path`). There is no dedicated parity_engine or scenario_composites test file.
- CI gates include `tests/test_r16b_engine_smoke.py`.

## Known traps

1. **Vocabulary collision.** `engine_contract` and `definitions_ledger` call GameSim "bulk" and bulk_event_model "lightweight". `game_result['generator']` is `'bulk'` for bulk_event_model, `'full'` for GameSim, `'spatial'` for Watch and `'quick'` for AdvGS (game_manager.py:10622, 10637-10641). The code-map's "Quick = bulk = most games" holds only when NHL detail is Quick.
2. **Bulk shootouts are booked as OT wins.** `_simulate_game_lightweight` returns no SO flag; the day loop sets `_went_so` only from `full_sim` (game_manager.py:10440-10442, 10461-10463), so `_update_standings_fast(..., shootout=False)` books SO winners with ROW and `game_result['shootout']` is False (10610), although bulk played a shootout (`_result["shootout"]`, `team_stats["shootout_win"]`). The comment "the lightweight path has no shootout" (10457-10459) is stale. Fix: return and propagate `_result["shootout"]`.
3. **`_attr` 1-20 squash** (bulk_event_model.py:130-137): any attribute value in (0,20] is multiplied by 5. `injury_proneness` 15 reads 75 (confirmed by running it), so the most durable players get hurt most; same for low `discipline`, `checking`, `shooting`. Morale gets the same squash at 900-902.
4. **Bulk books fewer season stats than spatial.** `_apply_bulk_event_result` skips SHG, ENG, GWG, faceoff W/L, giveaways, TOI, shot attempts and misses (game_manager.py:16446-16465), which are computed in `_Side.stats` and booked by spatial's `_flush_season_stats`.
5. **Form never moves outside GameSim.** `mesh_system.record_performance` is called only at simulation.py:3148. Quick and Watch games add no `recent_game_grades`, so visible form (form_rating) and hidden `mesh_form` freeze for those games.
6. **Watch ignores composites, passing, morale and condition.** `passing` is never read (only in the `_overall` fallback, 97); carrier options are geometric; fatigue only slows skating (3022). The scoring slider is not read.
7. **Spatial clock runs during stoppages** (`clock -= dt` at 2184 before the `_stoppage_t` check at 2190); each faceoff burns 1.2 s.
8. **OT two-penalty manpower.** Spatial `_target_skaters` (566-575), `engine_contract.target_skaters` (243) and `definitions_ledger.penalty_skaters` (532) all give 3v4 for two penalties on one side in 3v3 OT; the NHL gives 5v3. The conformance test pins the wrong table.
9. **Spatial `_manpower` cache** keys on `len(self.penalties)` (577): one penalty expiring as another is assessed leaves a stale edge.
10. **Spatial `_build_units` `pick`** (472-478) returns `pool[0]` when the pool is exhausted, so a short roster dresses the same player twice (two agents sharing one pid and one stat line). Spatial has no AHL emergency recall (bulk does, 160-176).
11. **`_restore_strength`** (2125) `-_overall(p) or 0` raises TypeError if `_overall` returns None; the penalty-box spawn test (2130-2132) is always true.
12. **Designated PP/PK slots work in Quick only.** Spatial `_special_units` (2414-2444) uses ES lines; bulk honours `PP{u}_*`/`PK{u}_*` (300-314). Bulk never calls `quick_sim.resolve_game_lineup`, so play-hurt management, line_chemistry auditions and role requests do not apply in Quick; spatial applies role requests itself.
13. **Bulk penalty model**: penalties only at EV and only on the defending team (760), so no 5v3 and no penalty by a PP team; a 4-minute double minor is one 240 s penalty removed whole by one PP goal (765, 981-984); OT clears carried penalties (1020).
14. **Bulk OT is not 3v3** and has no opening faceoff; bulk has no playoff mode, so routing playoffs to it would produce shootouts.
15. **Spatial auto-pulls the user's goalie** (3156-3162 runs for both sides); the user can only put him back.
16. **Thread safety.** Watch coach handlers (watch.py:2060-2115) mutate the sim from the GUI thread while `run_paced` steps it on `puck-watch-sim`; `set_line` -> `_change` toggles `on_ice` mid-step. Seeded replays with coach input are not reproducible.
17. **Watch OT/SO flags for the narrative hook** come from notable events (watch.py:1059-1063); spatial appends no period-5 or "Shootout Goal" notable, so `_narrative_postgame` (1197) gets `shootout=False`, and `went_ot=False` for a shootout game. The canonical processor re-derives both correctly.
18. **Watched games get no persistent condition wear.** Wear runs in the batch recorder (game_manager.py:10561-10585) and in `_apply_bulk_event_result`; `_process_single_game_result` only snapshots TOI/fatigue (9335-9341). Verify before relying on it.
19. **Shootout formulas differ three ways** (table above); GameSim's pool includes scratched/injured roster players (simulation.py:10747-10750).
20. **parity_engine `_records` is module-global and unsaved**: after a load, tiers are off for 15 GP; GameSim records playoff games into the season table (simulation.py:3172); `_coach_key/_coach_quality/_coach_discipline` read `team.head_coach`, which is unset for generated staff, so coach effects read neutral and the new-coach bounce fires only after a `dressing_room` hire.
21. **Ledger mismatch**: `definitions_ledger.METRICS` marks `shot_attempts`, `pp_pct`, `entries`, `controlled_entry_share` as EMIT for lightweight, but `FORBIDDEN_FIELDS["lightweight"]` (243-247) forbids supplying those counts, so `compute_metrics("lightweight", block["counts"])` raises SchemaError (confirmed). No production caller today. Bulk also does not emit `power_play_start`, and its `injury`/`shootout_goal` events (and spatial's `injury`) are not in `CANONICAL_EVENT_TYPES`.
22. **Stale docs**: attribute_composites.py:27-29 and parity_engine.py:30-33 say "GameSim and AdvancedGameSim"; scenario_composites.py:13-14 calls itself live in both engines; quick_sim.py:1-10 says GameSim runs quick games. `_SHIFT_DAMPING` (attribute_composites.py:231) is unused. `circumstance_shift`'s `sim.time` branch treats P3 time > 3000 (last 10 min) as late, while the clock branch uses the last 5 min.
23. **GameSim coach-instruction efficacy is fixed 0.7**: `coach_instruction_efficacy` is imported at simulation.py:9042 but `_eff = 0.7` and `_coach = None` (9049-9054).
24. **Mesh clamps fight other modules**: `roll_chance_grade` clamps `six_on_five_tilt` to [0.85,1.50] and `ot_3v3_tilt` to [0.90,1.40] (mesh_system.py:2033-2037), below six_on_five's bases; the heater check can outweigh the heater boost (prior review, mesh 1796-1881).
25. **Latent scenario bugs** (AdvGS-only today, live once wired): linemate relief gates on `tier_proxy_overall` while the star gate uses true overall (scenario_composites.py:565-580); `_d_pair_quality` caches under `('None', pair)` when the team is unknown (719-770).
26. **Team strength ignores generic `DEFENSE` players** (game_manager.py:15102, 15148 list only LEFT/RIGHT_DEFENSE).
27. **Legacy Watch Live dialog**: `_simulate_game_with_pbp_visual` (game_manager.py:10124) opens the Tk `PBPVisualSim`, which cannot construct in the native bundle (tkinter excluded). The native Watch screen is the only working watched path.

## Where to look for X

- Which engine a game uses: `game_manager._sim_game_guaranteed` 11399; user game 6453/6687; NHL-only day filter 4687.
- Quick goal expectation: `_simulate_game_lightweight` 16622-16764; modifiers 16788-16968; anchors scoring_balance.py:342-352.
- Quick team strength / stars: game_manager.py:15076 / 15131.
- Quick starting goalie: game_manager.py:15856.
- Quick dress/lines/PP units: bulk_event_model.py:140, 202, 365-498.
- Quick scoring dials: bulk_event_model.py:47-116; conversion 903-937.
- Quick penalties: 758-784; hits/injuries 733-749; OT/shootout 1018-1040.
- Quick stat booking: game_manager.py:16427-16620.
- Replay/boxscore for Quick games: bulk_event_model.py:1185, 1240; compaction 1116.
- Watch start / seed / thread: watch.py:644-822.
- Watch result recording: watch.py:965-1235; canonical processor game_manager.py:8949.
- Watch coach buttons: watch.py:2035-2115; sim methods spatial 1211-1290.
- Spatial shot maths: 1804 (`_shot_probability`), 1870 (`_resolve_shot`), dials 144-166.
- Spatial faceoff: 1121-1193; penalties 2260-2350; PP units 2414; line changes 3134; periods/OT 3170; shootout 3214; season flush 3524.
- Spatial shape/decision scores: positional_rules.py:882 (`plan_team`), 1210 (`carrier_options`), 1111 (`breakout_options`).
- Stat key names / aliases: engine_contract.py:101-153; manpower rules 219-270; standings 300-412.
- Metric definitions / PP sequence counting: definitions_ledger.py:108-247, 550-603.
- Parity multiplier / reset: parity_engine.py:281 / game_classes.py:5950.
- Composite definitions and rails: attribute_composites.py:52-215; amplifier 509-556.
- Scenario catalog: scenario_composites.py:61-250; `apply_scenario` 308.
- Shared block/miss: mesh_system.py:1363 (situation keys), 1434, 1494, 1534; levels 1349-1357.
- Finishing / goalie skill composites: mesh_system.py:513, 537, 552.
- Form ledger: mesh_system.py:935; readers form_rating.py.
