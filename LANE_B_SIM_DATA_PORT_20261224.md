# Lane B — Dec 23–24 sim/data port onto native (PySide6) — 2026-12-24

Target `~/workspace/HOCKEY-MANAGER-native-ui`, source `~/workspace/HOCKEY-MANAGER-fix`.
No UI files edited by this lane (native_ui/* changes in tree are another lane's).
No GitHub push, no package. Status key: PORTED / ALREADY (native had it) /
SUPERSEDED (native ahead, kept) / BLOCKED (UI/release lane or unproven gate).

## Scoring / parity / factor
- PORTED GameSim personal clamp final step, D29/E4, volume/grade-mix retune,
  PP entry/setup, score-state volume, tie-late OT lift (`simulation.py`,
  `scoring_balance.py`, `mesh_system.py` shot_fate live both engines).
- PORTED AdvGS level+shape parity, shared fatigue pool/curve, consistency
  wiring, block path reads defensive_positioning (`quick_sim.py`,
  `condition_system.py` energy model).
- PORTED scoring-rate slider sim side: `scoring_balance` normalize/resolve/
  apply, league.scoring_rate stamped in `game_manager.__init__` from
  settings.json, engines resolve explicit>league>active>settings. Slider
  widgets = BLOCKED (UI lane).
- PORTED Dec24 followup: frozen-lineup root fix — GameSim resolves via
  shared `resolve_game_lineup`, `roster_limits.scrub_team_lineup`,
  nested/ST/fill validation; hits dressed-only + coefficient alignment;
  tick cadence 6–16s, `GAMESIM_LEVEL_ANCHOR` 1.03; goalie gradient
  compression shared; team-defense GA feedback compressed; home-ice
  1.020/0.985 (`arena_atmosphere.py`); clutch 0.08→0.35.
- PORTED lightweight engine Dec calibration from main.py into
  `game_manager._simulate_game_lightweight` + `_lightweight_team_stats`,
  `_calculate_team_strength`, `_calculate_star_player_effects`,
  `_generate_player_stats` (weak-goalie continuous curve, deployment
  36/29/20/15, detail retention).
- PORTED deployment_policy, attribute_composites, balance_validate,
  advanced_metrics, impact_system.
- SUPERSEDED native positional familiarity (`_familiarity_factor/_eff/
  _slot_to_position`) re-inserted into GameSim, applied at faceoff skill;
  shooting application BLOCKED (no team arg in `_calculate_shooter_skill`).
- SUPERSEDED native overall_rating weights (sum 1.0) and A+ cap 99 restored
  in `game_classes.py` over source 1.1-sum weights / A+ cap 90.
- Gate: qa_scoring_balance 15/15, qa_advgs_parity 31/31, qa_line_control
  32/32. Factor/OT full gates BLOCKED on time (see Evidence).

## Champion / AHL / draft / save trust
- PORTED champion-repeat root fix: stale decided bracket cleared at
  rollover (`ahl_league.prune_long_run` in ahl_season_rollover) + save
  migration drop + bracket season_year serialization.
- PORTED AHL bloat bounds: prune_long_run (expired UFA release, shell
  merge, AI farm 28, human 34, FA cap 1200, draft pool clear, undrafted
  cap 160), monthly in-season trim 32 (`ahl_system.py`), draft undrafted
  to parent farm (`draft_night.py`).
- PORTED save trust schema 3: integrity fingerprint, validate_save_data
  pre-restore, migrate_save_data, atomic writes, pool-exact FA
  serialize/restore, lineup serialize/restore, player-id reseed
  (`save_load_system.py`). Pickle untrusted-load remains BLOCKED design
  call (named in source Sprint2, not fixed there either).
- PORTED checkpoint_manager SP async checkpoints, crash-session recovery,
  serialize-once; memory_optimization + RESULTS_DETAIL_KEEP=64 heavy-detail
  strip in game_manager._trim_history_logs.
- PORTED invariant_checker.py (new) incl. ahl/fa/draft/stale-bracket checks,
  lineup flatten fix, spc_over severity.
- PORTED draft_lottery expansion rules/projected names, draft_day_trades,
  nhl_schedule_rules, playoff_system, fantasy_draft logic (Tk imports in
  draft_lottery/draft_day_trades converted to importlib R18 pattern).
- Gate: qa_sprint2_longrun 76/76 (AHL 608→896 after synthetic 10y, FA 1200),
  qa_invariant_checker 27/27, qa_save_audit 50/50.

## Hitting / potential / development
- PORTED hitting_model.py (attribute-led, size bounded modifier, excess
  mass cost) + simulation hit magnitude; qa_hitting_model PASS
  (5'9/185 rating 77.3 vs 6'5/300 86.1 at comp 80).
- PORTED potential_bands.py (EHM bands, prime-growth weighted roll, scout
  belief no sealed leak) + game_classes band ceiling read;
  qa_potential_bands ALL PASS (belief r=0.881, scout width narrows).
  Note: potential_bands grade_cap A+ = 90 vs native A+ cap 99 in
  _potential_cap fallback — band-seeded A+ ceiling divergence BLOCKED/
  needs design call.
- PORTED development_uncertainty.py, prospect_development bust-proof fix
  + B-goalie viability, player_development_system, player_generator
  positioning split, enhanced_practice_system, injury_data, euro_free_agents.
- Gate: qa_prospect_development 81/81, qa_bust_cohort ran (B goalie good
  org 17% ≥80, bad 0%; A+ skater melt fixed by cap restore).

## Trade / scout / cap
- PORTED franchise pricing wiring, trade_brain.py, shop_player/
  accept_best_shop_offer (2 clicks), salary-leakage separation
  (contract_cap_cost_points, salary_band, perceived ovr/potential),
  scout belief banding (`scouting_profiles.py`, scout_tiering),
  trade_negotiation precheck, draft_day_trades, trade_deadline_center,
  rfa_system July holdouts, waiver_logic, salary_cap_system,
  ai_team_management daily_compliance + second compliance pass wired in
  game_manager after AI decisions and after trade market.
- SUPERSEDED native trade hooks re-added and re-wired: dress-minimum guard
  (goalie hard block, skater farm-cover), anti-flip ledger, post-trade AI
  recall, salary-matching + retention bids (Bid.retention threaded through
  market execute), contract-term premium curve, trade-request discount,
  age curve ≤23 (source had 22–23 hole), LTIR relief in _cap_ok_after,
  build_bid allow_retention. Native tests r7 12/12, dress-minimum 14/14.
- SUPERSEDED native salary curve: base_ask_dollars smooth curve restored,
  AI estimate delegates to it (r5 7/7). Native RFA offer-sheet bands scaled
  by cap restored. Native would_break_dress_minimum pending-activation
  counting restored (r6 12/12).
- Gate: qa_trade_shop_salary 13/13, qa_scout_ai_fixes 23/23.
  Native r4 absolute calibration test SUPERSEDED by Dec scout-belief
  pricing (different-player fixtures now price on belief noise);
  same-player evidence: 6yr 3495, 1yr RFA 2056, ratio 0.588,
  term curve monotonic [2056,2056,2302,2672,2981,3248,3495,3598,3700].

## Systems modules (new in source, ported)
adaptive_personalities, assistant_gm_explain, async_mp_league,
async_trade_assets, bulk_ai_club, cap_ecosystem, category_overall,
commentary_micro_events, commissioner_era, crash_report, ehm_world,
expansion_live, history_engine, league_memory, league_rule_sheets,
league_structure_validator, people_systems, pipeline_leagues,
pipeline_live, pipeline_world, player_agency, revolutionary_systems,
save_repair, world_event_scheduler, multiplayer/{snapshot,async_bridge,
acting_host,protocol,net_client,net_host} (MP snapshot trust, join secret,
acting host, async assets/waivers).
- PORTED offseason_programs + season_goals full wiring: daily ticks in
  game_manager._process_daily_maintenance (date-gated, failures logged).
- PORTED accolades award integrity (pure Art Ross/Rocket, idempotent major
  bump, stored Conn Smythe), awards_race, awards_ceremony.
  Native r8c star-boost template tests SUPERSEDED (race now pure points).
- PORTED fan_narratives (inbox routing; native _safe_name preserved),
  fan_sentiment, media_rumors, controversy_system, dressing_room,
  reputation_system, coach_practice, ai_extension_planning,
  staff_poaching/renewals, automated_season_flow DayAdvanceController,
  performance_optimizations, trade_storylines.
- SUPERSEDED native-ahead kept with Dec delta merged only:
  media_engine (presser R11–R14 kept; crc32 seed ported),
  manager_career (presser kept; BoardSystem patience_memory/media_heat/
  pressure/apply_media_event ported), auto_resolve (cap-fix/paper
  transactions kept; source overall fix already present),
  ir_system (LTIR relief/planner kept; IR→LTIR upgrade ported),
  database_generator (quality dial/scaling kept; _enforce_nhl_cap_compliance
  ported), player_faces (portrait pool kept; memo LRU ported).

## Already in native / not Dec work
- Clutch, physicality, scout_perception, scouting, tactics, possession,
  shift_engine etc. identical between trees — ALREADY.
- Pre-Dec divergence files not touched Dec23–24 (analytics_hub,
  team_identity_system, etc.) — not ported, no silent claim.

## Blocked (UI / release / visual lanes, explicitly not dropped)
- Broadcast rink visualizer (rink_geometry/renderer/visualizer_engine/
  rink_visualizer, net barrier, smoothness) — visual lane.
- CTk Manager Hub/Tactics/Trade Block, modal/DPI, RowList, popup_system,
  dashboard_home, windows.py, main.py GUI wiring (shop GUI click, presser
  Auto UI, scoring slider widgets, Season Flow pills, replay scrubber UI),
  settings/new-game/launcher slider rows — UI lane.
- Installer/NSIS, bats, QUICKSTART/BETA docs, launcher crash relaunch —
  release lane (crash_report.py module itself ported, unwired).
- async_mp_ui, expansion_wizard, pipeline_leagues_window,
  press_conference_page, enhanced_launcher — UI lane.
- Caleb PC visual/DPI, Trade Block live, clean Windows VM — owed, as source.

## Evidence (this lane, headless VM, no pytest installed)
- GameManager imports, 32 teams, scoring_rate 1.0 stamped.
- qa_scoring_balance 15/15; qa_hitting_model PASS; qa_potential_bands ALL;
  qa_sprint2_longrun 76/76; qa_invariant_checker 27/27;
  qa_trade_shop_salary 13/13; qa_scout_ai_fixes 23/23; qa_save_audit 50/50;
  qa_line_control 32/32; qa_prospect_development 81/81; qa_advgs_parity 31/31.
- Native tests manual runner: r3 6/6, r5 7/7, r6 12/12, r7 12/12,
  dress-minimum 14/14, most r8/r10–r21 pass; r4/r8c/trade-value absolute
  expectations superseded as noted; pytest-only files (r11/r16b/r18/
  season_flow) could not import without pytest — r18 closure analyzer run
  manually: closure 245, Tk offenders {} after importlib conversion,
  spec allowlist updated to match.
- qa_ot_parity / qa_factor_parity: repointed from main.HockeyManagerGUI to
  game_manager.GameManager; full runs exceed VM time budget (OT 900-pair
  timed out at 300s pre-DressingRoom-fix; factor n=64 ran: 8/14 green, weak-goalie gap 1.344 and toxic/trap/rush
  red at small n (gap-se ~0.3-0.4) — FAIL/noisy, not claimed pass.
  Source evidence: OT gap 2.3pp, factor 10/14 at n=384.
- EHM pass/fail: PASS hitting attribute-led, potential bands/belief,
  champion entropy mechanism, AHL bounds, save integrity, scout belief,
  term/control pricing, dress/LTIR compliance. FAIL/OPEN standings spread
  (140/38 source soak), Art Ross 108 star concentration, GPG 2.715 marginal,
  PP% ~18.5 low-ish, OT 17.6% low in full soak, 5×10y soak owed,
  pickle trust, A+ band ceiling divergence.
