# Fresh-eyes audit — 2026-12-27 (beta20 tree, v0.26.60)
Investigation only. Prior closures not trusted; lane evidence in qa_fresh_laneA–D/REPORT.md.

## Architecture as-found
Launcher puck_dynasty_native.py → GameManager (20,816 LOC, one 20,365-line class) + native_ui.MainWindow (4,462) with ~74 lazily string-registered screens calling engine modules directly; no service layer. Prod 376 py / 431,816 LOC; median module 596, 108 files >1k, top10 = 28.3%. QA sediment 4,711 py / 3.82M LOC (87% of Python), tree ~2.6GB, 1,134 git-tracked. 109-module import SCC; getattr ×18,049; ~7,227 swallow-and-continue handlers. 79 prod modules / 76,271 LOC unreachable (Tk tree: main.py 28,261, windows.py 18,102). 138 exact-duplicate function groups ~6,720 LOC. 105 prod files mention tkinter vs 96 PySide6.

Four+ NHL result generators feed one ledger: spatial watched, bulk GameSim coarse+high-fidelity, lightweight Poisson in game_manager, playoff bulk; plus AHL/pipeline Poisson, fallbacks, dead-but-maintained AdvancedGameSim/CoordinateSimEngine/FastGameSimulation.

## Genuinely good
engine_contract canonical stats/rules/invariants; PDSS data-only save (atomic, rollback, fingerprint; truncation/bitflip rejected live); lazy screen registration + fail-fast collection; launcher fail-loud/crash dialog; scout_perception newer path; planner/generation perceived-only patterns; rules depth (cap/LTIR/buyout/retention present); 458 files byte-compile, 74/79 screens import headless.

## Bad / broken / cosmetic / dead
- Native autosave dead UI: settings+confirmation in save.py, autosave() only called Tk main.py:20575, not persisted, real-time not game-days.
- Silent-default culture: 751 except/pass + 1,682 safe_call native_ui, no logging handler — failures render plausible zeros.
- Attribute lies: profile Off.Awareness shows off_the_puck, offensive_awareness nowhere; unscaled constructor-dice bars; phantom puck_control; bare Player() crushes C faceoffs/G goaltending 30–45; 20-scale leaks euro_free_agents:247, fantasy_draft:6096.
- Cosmetic registry: revolutionary_systems.FEATURES lists player_agency/development_uncertainty integrated; imported by nothing. advanced_stats_analytics, rink_geometry, bulk_ai_club dead.
- Lottery not NHL (25.5% top, bottom-11, no 10-spot cap) despite comment; shootout pool includes scratched; buyout flat-salary/no-bonus; LTIR simplified.
- Save edges: fingerprint misses attribute/contract tamper, garbage version fail-open, string attribute_scale TypeError, no .bak rotation. Decode 6.79s real save.
- Spec allowlist drift: 68 root modules absent incl. live engine_contract/spatial/positional/planner/fog/detail; bundle-hygiene test asserts exact closure — verify first, likely red/ignored or closure hole.

## Fog / AI / development (trial-proven)
- Native AI draft sim-pick inverted: draft.py:428-436 sorts draft_ranking ascending, no board/needs, round=1 → worst ~12 candidates (spot-verified in code).
- Grade-label bug class: trade_engine POTENTIAL_BONUS bare A/B/C/D/F only (verified :29) → A+ = F premium (797 vs A 1019 identical player); extension/planner/signing tables missing +/- grades. Elite pipeline undervalued.
- Private scouting mutates global displayed grade → rivals' cards/trade/planner improve. Scout bands bracket truth by construction (A exact 900/900); ceiling/floor are true-OVR transforms. Old path never migrated to scout_perception.
- UI leaks: FA frenzy true-OVR sort/tiers, contract comparables exact OVR, profile composites exact shape. AI truth reads RFA/scarcity/waivers; fail-open fallbacks return truth ×6. Fog layer logs post-hoc only.
- Monthly development erodes prime ~1 OVR/yr (potential redrawn monthly, 10%/mo −1 above): attrs85/cap87 loses 0.98/yr. Direct top-6 decay.
- Generation: cap≥85 ~15.2/class, OVR≥70 0/class; fresh league OVR≥85 only 45 NHL-wide, no young stars; realized peaks 1.5–3 below caps, B pipeline borderline top-6.
- Planner cap horizon ignores buried/dead/retained/bonus, assumes 3% growth; ask curve potential-blind; FA-status prior −2.7 OVR.

## Engines / calibration
No single truth: spatial reads no scoring anchor/slider, bulk targets 2.60 GPG, lightweight 2.12, AHL λ3.05, spatial unanchored geometry (probe 4.19 GPG synthetic vs bulk 3.17 Small-DB — incommensurable populations). Tactics numeric multipliers bulk vs categorical shapes spatial; familiarity/coach absent spatial; spatial skips injury/suspension scrub.
Clamp saturation bulk vs no anchor spatial. Coupled stoppage/possession economy: FO/NZ/entries/shots/PP/A-G share episode length + stoppage generators — no neutral lever.
Incommensurable measurement: zone time, entries, assists (table-allocated 1.55/1.66 bulk vs emergent 1.03 spatial), PP%, offside definitions differ per engine; harness xG/penalties don't measure engine ledgers.
DT-locking: per-step probabilities; DT 0.1→0.05 attempts +16 both seeds. Perf change = calibration change.
Silent fallbacks, stale manpower cache, restore-strength spawn bug.

## Why gate keeps failing — Chris's Muse claims verified/challenged
1. Breadth before truth: CONFIRMED. 431k LOC prod, 75 screens, feature registry cosmetic, dead systems listed integrated, autosave UI before wiring.
2. Two-engine drift: CONFIRMED, understated — 4+ generators, definitions differ, not just parameters.
3. Coupled metrics tuned sequentially → oscillation: CONFIRMED mechanism (shared possession/stoppage economy, clamp saturation, DT locking, incommensurable metrics, small-n chasing 0.05–0.15 effects).
4. Evidence substitution: CONFIRMED pattern in code culture — silent defaults render zeros, harness measures non-ledger quantities, registry claims integration; existence/wiring ≠ behaviour.
5. Human gates starved: PLAUSIBLE/consistent — Caleb PC/Chris blind still open while passes multiply; not code-provable, process fact.
6. Definitions drift: CONFIRMED (zone/entries/assists/PP/offside per engine; grade labels +/- undefined; attribute names mis-mapped).
7. Planner/memory architecture: CONFIRMED partially — planner horizon ignores money types, grade tables broken, retention mostly bounded but save encode/decode under lock dominant, scarcity cache unbounded; RSS plateau is retention+allocator, not one leak.
Root pattern: schema runtime-discovered via getattr/except → wired-but-inert; each pass fixes named symptom, silent defaults hide next; tuning coupled system with incommensurable yardsticks guarantees oscillation; gate bundles structural + tuning + human items so it can only fail until structure fixed.

## Ranked fix order + evidence tests
1. Freeze breadth. One-truth contract enforced: single definitions ledger for zone/entries/assists/PP/offside/FO; dwell decomposition by phase; conformance same fixture all generators. Test: definition unit tests + paired distributions same population/n≥128.
2. Kill silent defaults in touched paths: logging handler, fail-loud in dev, grep budget except/pass. Test: injected fault surfaces, no plausible zero.
3. Fog migration: retire old scout bands/global grade, per-perceiver belief only; fix grade-label tables everywhere; draft pick inversion. Test: label-swap identical player, private-scout isolation, draft candidate quality distribution.
4. Development/generation: stop monthly prime erosion, cohort peaks vs caps, young-star supply. Test: 10-class + cohort trials, top-6 decay 10y.
5. Planner/retention: full money horizon, hoarding costs, cache caps, save lock/encode profile. Test: 10y paired, RSS seasons 6–10 plateau, save timing.
6. Dead-code/bundle truth: allowlist closure test green, remove/quarantine Tk tree + dead engines from package. Test: bundle hygiene + unreachable census = 0 shipped.
7. Human blind: Caleb PC + Chris first look, real-cursor footage merged tree. Only then tuning calibration in bands with frozen definitions.
