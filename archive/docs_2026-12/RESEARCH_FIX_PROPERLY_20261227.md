# Research: fixing Puck Dynasty properly — 2026-12-27
Caleb: "Do the required research on substack or whatever to make sure you fix it properly."
Clean-room: principles only, no copied code/assets/text from EHM/FM/OOTP. [P]=proven practice, [I]=inference for this codebase.

## Diagnosis restated (FRESH_AUDIT_20261227)
4+ result generators, incommensurable definitions, coupled metrics tuned sequentially, getattr/except silent defaults (~7,227 handlers), fog leaks, prime erosion, planner money-blind, RSS retention, human gates starved. Gate bundles structure+tuning+human → can only fail until structure fixed.

## Principles from research
1. **One match truth, many views [P].** FM: one match engine, commentary/2D/3D are views of it; time-slices 1/6–1/8s, decisions per second doubled in FM17 [1][2]. Substack FM critique: mismatch when graphical engine ≠ simulation 1:1 [3]. Adopt: spatial engine is truth when watched; bulk must be a *coarsening of same event model*, not separate Poisson/table allocation. Reject: allocated assists/entries that no engine emitted.
2. **Detail level is a contract [P/I].** FM/EHM/OOTP let player trade depth for speed (leagues playable vs view-only, scouting on/off, rating scales display-only) [4][5]. OOTP manual: scales change representation, not skill; scouts off = true values shown [4]. Adopt: Full/Quick differ in *resolution*, same definitions/ledger; label incommensurable metrics unavailable, never plausible zeros. Reject option soup (OOTP caution).
3. **Fixed timestep, rates not per-step probabilities [P].** Gaffer: decouple sim/render, accumulator, clamp spiral [6]. Audit DT-locking (halve DT → attempts +16) is textbook variable-step bug. Adopt: hazard rates λ·dt, fixed DT, interpolation for rendering, seeded independent RNG streams per subsystem [7]. Test DT invariance.
4. **Event ledger as source of truth [P].** Deterministic sim: integer clock, seeded streams, ordered events, state hash, replay from append-only inputs [7][8]. Adopt: every goal/shot/entry/stoppage/penalty is an event; stats/commentary/UI are projections. Snapshot+replay for debugging/calibration. Reject stats mutated in place by multiple generators.
5. **Fog = perception projection [P].** OOTP: displayed = scout assessment, true ratings hidden, potential error larger for youth [4][5]. EHM community research: scout reading fixed per scout-player pair, stars relative to own club, only human clubs store reports [9] (unofficial, labelled). Indie dev blog: potential/access/display split, independent blurred reports [10]. Adopt: per-perceiver belief store, salary/trade/AI consume belief only, label-swap + isolation tests. Reject global grade mutation, bands bracketing truth by construction.
6. **Coupled calibration is multivariate [P/I].** Balance practice: hypothesis+primary metric pre-registered, one lever/bundle per experiment, common random numbers paired seeds, held-out seed set, distributions not means, sensitivity sweeps [11][12]. Substack AI-games: every engine change re-run all sports vs real scoring/shutout/blowout distributions [13]; deterministic seeded replay byte-for-byte before experiments [14]. Adopt: Jacobian/sensitivity map FO/NZ/entries/shots/PP/A-G, tune bundles, confirm held-out. Reject sequential single-metric chasing at small n.
7. **Fail loud at boundaries [P].** Silent defaults make failure indistinguishable from success; validate at perimeter, trust core, catch only recoverable errors, test bad inputs fail [15][16]. Adopt: schema ledger raises, logging, except/pass budget in touched paths, degraded badge. Reject getattr-discovered schema.
8. **Long-save AI needs horizon plans [P/I].** FM decay documented: top squads age 26.3→28.8 over 9y, AI under-buys youth [17][18]. Community framework: 1/3/5-year plans, every signing fits a need in a plan, contract/sale decisions from plan [19]. Adopt: rolling multi-year fog-only planner, full-money horizon, hoarding costs, age-curve cohorts. Reject current-ability-only greedy AI.
9. **Memory: classify before fixing [P].** tracemalloc vs RSS slopes separate leak/retention/allocator; snapshot diff + objgraph backrefs find owner; bound caches LRU/TTL, weakrefs [20][21]. Adopt that workflow; plateau = slope seasons 6–10, not absolute RSS.
10. **Human evidence is a gate, not garnish [P/I].** AI-games Substack: human taste + agent critics + playing feedback each round [13]. Adopt blind first-session, Caleb PC, Chris look, merged footage before tuning sign-off.

## Concrete sequence for this codebase
0. Freeze breadth/tuning. Definitions ledger + loud schema (done pass1, extend).
1. One generator family: spatial event model canonical; bulk = aggregated same events (episode-level), lightweight = labelled allocated fallback only where canonical unavailable; delete/quarantine dead engines from bundle.
2. Fixed DT + hazard rates + seeded streams + event ledger projections; DT-invariance + replay-hash tests.
3. Fog migration complete: per-perceiver consumption everywhere (UI/trade/RFA/scarcity/AI), grade ladder, draft board.
4. Development/generation cohorts: no prime erosion, peak-vs-cap, young-star supply; 10y top-6.
5. Planner horizon + full money + hoarding costs; retention caps + tracemalloc/RSS classification.
6. Bundle/dead-code truth, autosave wiring.
7. Human blind + footage. 8. Multivariate calibration last, paired+held-out.

## Evidence test per step
1 conformance same fixture/population n≥128 all generators, definition unit tests. 2 DT halved/doubled distributions unchanged, replay hash identical. 3 label-swap 0 flips, private-scout isolation, salary partial-r. 4 cohort peaks, 10-class generation, top-6 decay 10y. 5 planner A/B paired 10y, RSS slope 6–10. 6 hygiene closure, unreachable shipped=0. 7 blind protocol tasks/time/errors. 8 pre-registered primary+guardrails, sensitivity Jacobian, held-out seeds.

## Pitfalls
Tuning before definitions; allocated stats masquerading emergent; small-n chasing noise; evidence substitution (tests≠footage≠human); option soup; copying EHM/FM internals (clean-room only); planner truth-reads; cache caps without owner proof; declaring plateau from absolute RSS.

## Sources
[1] https://www.avforums.com/threads/interview-football-manager-2006.305448/
[2] https://www.fmscout.com/a-football-manager-2017-features-video-announcement.html
[3] https://thegameenjoyer.substack.com/p/love-found-and-lost-football-manager
[4] https://manuals.ootpdevelopments.com/index.php?man=ootp24&page=ratings_overview
[5] https://douglassun.substack.com/p/review-out-of-the-park-baseball-25
[6] https://github.com/raduacg/game-mechanics-optimizations/blob/HEAD/06_fixed_timestep.md
[7] https://builder.aws.com/content/3M6esQYCXV83J3LL8Ht6ZLbozi6
[8] https://velobot-wiki.pages.dev/article/software/deterministic-replay-event-sourcing-trading-systems-playbook/
[9] https://xeck29x.github.io/pivot-pipeline/ehm-scouting.html
[10] https://blog.ronbronson.dev/3mn7c3uzctk2a
[11] https://www.skillsdirectory.com/skills/getty-simulation-balancing
[12] https://skills.cat/skills/abyssalvoid-bit/world-sim/game-balance
[13] https://ianbott.substack.com/p/i-used-ai-to-build-seven-video-games
[14] https://mizzouandtequila.substack.com/p/growing-up-on-norm-stewart-obsessing
[15] https://shep4.com/blog/2026/10/programming-principles-fail-fast-fail-loud/
[16] https://blog.creativeclicks.art/the-art-of-writing-defensive-code.html
[17] https://fullerfm.com/2022/05/02/fm22-the-age-old-problem/
[18] https://afmoldtimer.home.blog/2026/08/05/football-manager-2026-just-how-bad-is-the-ai-at-buying-for-the-future-and-am-i-chelsea/
[19] https://community.sports-interactive.com/forums/topic/91889-framework-to-improve-ai-squad-building-and-long-term-games/
[20] https://ai.szolotov.com/plugins/languages/python-memory-growth/
[21] https://www.bestdivision.com/how-to-handle-memory-leaks-in-python
