# Puck Dynasty — Beta Release Gate Ledger

**Ledger version:** 5 (2027-01-01, wording only, see §15; every other threshold stays frozen as in ledger v1, 2026-12-30) · **Live head:** v0.26.114 (`67a0012`, published 2027-01-01).
§15 holds the current state. §1, §2's count and §7-§14 are the record for the heads they name (v0.26.97 to v0.26.102) and are kept as history.
**Verdict today: HOLD. Not beta. Strong late-alpha / playtest build.**
**Estimate to close:** 10–20 dev-days + sim/calendar time (ChatGPT beta-gap report), assuming scope actually freezes.

Sources: [ChatGPT beta-gap report](puck-chatgpt-beta-gap-report.md) (9 ranked blockers) ·
[state-of-the-game audit](puck-dynasty-state-of-the-game-20261230.md) ·
[acceptance pack PD-22/PD-24](puck-acceptance-pack-20261230.md).

---

## 1. Candidate head (exact field — the only head this ledger scores)

| Field | Value |
|---|---|
| Candidate ID | `v0.26.97` |
| Branch | `native-ui` |
| Code commit | `91d1955e7878b3f15a94a62bd699fc66829e9f96` (verified 2026-12-31 via GitHub `list_commits` on `native-ui`: "v0.26.97 PD-28 qa harnesses restored + PD-25 fog prep + gate ledger v96", 2026-12-31T15:54:27Z) |
| Workflow commit | Workflow lineage at head: CI workpath fix `b4a5a0f8` + full-release gating `86c488c7`/`658e42d4` (ancestors of `91d1955e`, per `list_commits`); exact last-workflow-touch commit not separately proven — owed for G24 row completeness, not a G00 leg |
| CI status | **CI run 334 PASS** on v0.26.97 (parent handoff 2026-12-31). CI run URL not yet linked here — link it in the G00/G24 rows when supplied; the run number + head commit are recorded. |
| Release | **v0.26.97 release is Latest** (parent handoff 2026-12-31, incl. hash). Workflow-defined assets: `Puck-Dynasty-Setup-v0.26.97.exe`, `PuckDynasty-v0.26.97-update.zip`, `update.json`, `PuckDynasty-Native-v0.26.97-Windows.zip` (`.github/workflows/build-native.yml` Create release step). Actual asset sizes, Setup identity, and the `update.json` SHA-256 value vs payload are **not recorded in-row** — owed, see G24. |
| Candidate validity | **Valid candidate head for gate runs** (supersedes v0.26.96 `c54d4d31`). Valid candidate ≠ beta: verdict remains HOLD, 1 PASS (G00 only, see §7). Head change voids any prior-head PASS claim; all v95/v96 evidence is supporting only. |
| Tree caveat | This ledger revision was prepared in `~/workspace/puck-v97-merge` (`VERSION`/`native_ui/VERSION` 0.26.97, `BUILD` `dev` — source tree, not the release payload). Not byte-diffed against a GitHub archive of `91d1955e`; v95 acceptance/PD-02/PD-35 films are supporting evidence only and flip no gate. |

**Head-change rule:** any code/workflow fix — including fixing `main_window.py:4891` — creates a
**new candidate head**. Update this table with the new exact commit(s) before any gate run.
Evidence gathered on a different head is supporting evidence only; it never flips a gate to PASS.
A PASS earned on a head is voided by any later change to that head's code, workflow, or packaging;
the affected gate plus G23 (regression) must rerun on the new head.

## 2. Status vocabulary (only these four)

| Status | Meaning |
|---|---|
| **BLOCKED** | Known defect, out-of-band result, missing decision/definition, or failed prerequisite. Work or a ruling is required before this gate can even be attempted. |
| **UNPROVEN** | Built/plausible, no known failure, but no qualifying evidence on the candidate head. |
| **PASS** | Frozen threshold met on the exact candidate head, with evidence linked in the gate row. **No evidence, no PASS** — no exceptions, no "passed on the previous head." |
| **WAIVED** | Named person, named scope, recorded in the row. Waiving any beta-required gate relabels the build **playtest, not beta**. The three current waivers (G09 D-share bands, G11 Ross, G32 coach mode) are scope decisions by Caleb, not beta waivers. |

**Whiteboard % is not acceptance.** PD percentages (~83% PD-01..13, ~55% after PD-18..24 were
added, 0 items final) measure claimed/landed/filmed progress. Only Caleb + Chris final acceptance
moves G27. Proof_gate 100% (Chris QA on PD-02/06) is not whiteboard final either
([acceptance pack](puck-acceptance-pack-20261230.md)).

**1 PASS today is intentional**, not an oversight: G00's three legs (exact head
`91d1955e` verified, CI 334 PASS, v0.26.97 release Latest) are met on the same head.
G24 does **not** flip: its extra legs (`update.json` SHA-256 value verified against the
actual payload asset, Setup = launcher v2 identity, measured Setup size) are not
recorded in-row, and the workflow builds Setup via Inno Setup
(`packaging/installer.iss`) — identity vs the launcher-v2 leg is unproven, not assumed.
Every other gate still lacks qualifying evidence *on this head*; prior-head evidence
is support only.

## 3. Preregistration rules (thresholds frozen before runs)

1. Every numeric threshold below is **frozen as of ledger v1 (2026-12-30)**, before any candidate run.
   Bands are never loosened post-hoc. Changing a threshold requires a named Caleb/Chris decision,
   a new ledger version, and rerunning **all** affected seeds/gates from scratch.
2. Balance/parity validation uses **≥4 fresh held-out seeds**, sealed in a seed manifest before
   tuning begins, never tuning seeds. No seed shopping: a failed seed counts; a seed may be
   rerun only for a documented infrastructure failure (crash of the harness/host, not the game),
   with the failure logged.
3. Every PASS evidence bundle names: candidate head commit(s), date, seed manifest ID (where
   applicable), raw output/report path, and film path for anything player-visible.
4. Automated pass ≠ legibility, fun, or real-PC smoothness. G28/G29/G30 exist because of that.

## 4. Sequence

```
freeze (G00–G02) → spatial correctness (G03–G05) → watched authority (G06–G08)
→ D tails / balance / parity (G09–G13) → soak (G14–G16)
→ MP / persistence (G17–G22) → regression / packaging (G23–G26) → acceptance (G27–G32)
```

Gates pass in this order. Exploratory runs may happen out of order (e.g. a soak started early to
save calendar time), but they are **not gate evidence** if any earlier-phase fix changes the head
afterwards — the gate run restarts on the final head. Coach mode (PD-26, G32) sits **behind all
blockers** and is not beta-required.

ChatGPT blocker mapping: 1 spatial → G03–G05 · 2 watched authority/exactly-once → G06–G08 ·
3 D tails → G09/G13 · 4 distribution/parity → G12 + G24–G26 · 5 soak → G14–G16 ·
6 save/transaction → G17–G18 · 7 MP exploits/rulings → G19–G21 ·
8 regression/packaging → G23–G25 · 9 acceptance/docs → G27–G31. Freeze (G00–G02) precedes all.

---

## 5. Gates

### Phase 0 — Freeze

| Gate | Status | Frozen threshold | Evidence now → required to PASS | Owner |
|---|---|---|---|---|
| **G00 Candidate head integrity** | **PASS** | Exact head named in §1; CI syntax/build green on that head; release assets exist for that head. All three, same head. | **PASS 2026-12-31:** exact head v0.26.97 `91d1955e7878b3f15a94a62bd699fc66829e9f96` verified on `native-ui` via GitHub `list_commits`; **CI run 334 PASS** and **v0.26.97 release Latest** (parent handoff 2026-12-31). All three legs, same head. Residual bookkeeping (does not void PASS): link CI 334 run URL + enumerated asset sizes when supplied. Any later code/workflow/packaging change creates a new head and voids this PASS per §1. [Audit Lane 5](puck-dynasty-state-of-the-game-20261230.md) | Lead dev (idris 2.0) |
| **G01 Scope freeze declared** | **BLOCKED** | Written freeze by Caleb/Chris: P0 gate fixes only; no new features/screens/widgets; PD-26 coach mode explicitly deferred (G32). Freeze date + head recorded here. | PD-24 is prep only, freeze **not declared**, 0/8 criteria met, ~38/100 readiness ([acceptance pack §3](puck-acceptance-pack-20261230.md)). → Signed freeze note in this ledger. | Caleb or Chris |
| **G02 Threshold & seed preregistration sealed** | UNPROVEN | This ledger's thresholds frozen (done, v1) **and** ≥4 held-out seed IDs sealed in a manifest before any tuning run; tuning seeds listed and excluded. | Thresholds frozen here; a manifest now exists but the gate has not been re-scored; paired seeds 20261231/20270101 stopped mid-run ([audit Lane 2 §4](puck-dynasty-state-of-the-game-20261230.md)). → Seed manifest: [GATE_SEED_MANIFEST.md](GATE_SEED_MANIFEST.md) (five held-out seeds, none used yet). | Lead dev; Caleb/Chris approve any threshold change |

### Phase 1 — Spatial correctness

| Gate | Status | Frozen threshold | Evidence now → required to PASS | Owner |
|---|---|---|---|---|
| **G03 Spatial game completion incl. OT/shootout** | **BLOCKED** | ≥500 headless spatial games on candidate head: **0 truncated, 0 unfinished, 0 missing/duplicate results**; every OT/shootout game completes all rounds to a decided winner with shooter/goalie credit. | ChatGPT blocker #1: spatial completion has a **truncated shootout** defect (0.5–1d). Bulk SO is separately a coin flip with no shooter credit ([audit Lane 2 §1](puck-dynasty-state-of-the-game-20261230.md)). **PD-27 (2026-12-30 overnight, tree v0.26.94-dev, not a candidate head):** lane-I truncated-tied fix verified guarded (`test_laneI_chatgpt_findings.py`); three further shootout defects found by probe and fixed+guarded in `tests/test_pd27_watched_exactly_once.py` — attempts taken after early clinch (20/200 probed shootouts), sudden-death truncated at round 20 awarding a tied SO to away, non-idempotent shootout/tied period-5 final. **Lane D PD-27 probe (2026-12-31, v0.26.95 tree):** 500/500 scripted-tied shootouts decided, max round 12, shooter+goalie on every attempt event; guards green. → Still required: 500-game completion report on the candidate head, 0 truncations. | Lead dev |
| **G04 Spatial rules & manpower invariants** | UNPROVEN | Same ≥500-game run: 0 invariant violations — 3v3 OT, 4v3 on penalty carryover, offside/icing enforced, legal manpower every tick, injured/on-waivers players never dressed. | Code implements 3v3 + 4v3 (`spatial_hockey_engine.py:569` per audit); no candidate-head invariant run exists. → Invariant report from G03 run. [Audit Lane 2 §1](puck-dynasty-state-of-the-game-20261230.md) | Lead dev |
| **G05 Spatial determinism / replay** | UNPROVEN | ≥50 spatial games replayed from seed: **50/50 identical results** (score, scorers, shots); reload mid-game rerolls nothing. | RNG reload fixes reported (event-seeded, reload-identical spatial) on prior heads; not proven on candidate head. → Replay report. [Audit Lane 4 §4](puck-dynasty-state-of-the-game-20261230.md) | Lead dev |

### Phase 2 — Watched authority

| Gate | Status | Frozen threshold | Evidence now → required to PASS | Owner |
|---|---|---|---|---|
| **G06 Watched result applied exactly once** | **BLOCKED** | ≥100 watched/headless-watched games: standings, stats, injuries, suspensions each applied **exactly once** — 0 double-applies, 0 lost results across save/load/replay around game end. | ChatGPT blocker #2 (watched authority + exactly-once, 1–2d); prerequisite G03 is blocked, and no end-to-end exactly-once proof exists. MP inbox one-shot guards are the model, not the proof. **PD-27:** `_finish_sim` had no exactly-once guard (double-fire/replay re-recorded, re-credited GP, re-fired narrative); now serialized + in-process recorded-token + already-watched schedule-entry no-op, failed record stays retryable and applies nothing — guarded in `tests/test_pd27_watched_exactly_once.py` (double-fire, already-watched fresh-sim replay, failure-then-retry, incomplete-never-recorded). Unit-level only. → Still required: ≥100-game exactly-once report incl. real save/load straddling final horn, on candidate head. [Audit Lane 4 §3](puck-dynasty-state-of-the-game-20261230.md) | Lead dev |
| **G07 Watched stats derive from spatial state only** | UNPROVEN | In G06 run: box score, commentary, shot chart all reconcile to the spatial ledger (goals = scorer credits, shots = attempts on net, TOI sums legal); **0 stats from a second generator**. | Design is spatial-authoritative when watched, one clock/ledger; current-build live Watch film still owed (newest is beta11-era). → Reconciliation report + current-head Watch film. [Audit Lane 3, Watch](puck-dynasty-state-of-the-game-20261230.md) | Lead dev |
| **G08 Live coaching interventions safe** | UNPROVEN | Line match, forecheck change, timeout, goalie pull each: applies once, survives save/load, cannot be farmed for morale/attribute gain; 0 stuck states in ≥20 intervention games. Existing hooks only — major coach mode is G32, not required. | Hooks exist in watched engine; no candidate-head intervention proof. → Intervention test report. [Audit Lane 2 §1](puck-dynasty-state-of-the-game-20261230.md) | Lead dev |

### Phase 3 — D tails / balance / parity

All balance gates: ≥4 fresh held-out seeds (G02 manifest), full 1,344-game regular seasons,
**every seed** inside band unless a mean/no-seed pair is stated. Ross excluded per G11 waiver.

| Gate | Status | Frozen threshold | Evidence now → required to PASS | Owner |
|---|---|---|---|---|
| **G09 D tails** | **WAIVED (share bands)** | Per seed: D goal share **16.0–20.0%** (mean ≤19.5%); top D goals **mean ≤32, no seed >35**; D point share **25–31%**. | PD-18 candidate shipped v0.26.95: top-D goals 26/33/33/26 across 4 seeds (was 41/42), Ross/Rocket/GPG/PP/OT in band 4/4; D goal/point share bands missed on seed variance — **share bands WAIVED by Caleb 2026-12-31** (explicit ruling). Top-D goals band met. [Audit Lane 2 §4](puck-dynasty-state-of-the-game-20261230.md); [acceptance PD-18](puck-acceptance-pack-20261230.md) | Lead dev; Caleb/Chris own band changes |
| **G10 Leader & aggregate balance (held-out)** | **BLOCKED** | Per seed: GPG/team **2.95–3.10**; PP **19.5–22.0%**; SV% **.898–.908**; OT **20–24%**; Rocket **mean 50–62, no seed >65**; last-place points **≥60**. | PP hot both confirm seeds (21.6/22.3%); Rocket 66 one seed, 71/77 on held-flatten seeds; GPG 3.134 hot seed. Aggregates near, maxima out. → ≥4-seed report, all metrics in band same runs as G09. [Audit Lane 6 §2](puck-dynasty-state-of-the-game-20261230.md) | Lead dev |
| **G11 Art Ross total** | **WAIVED** | No threshold. Ross 119 is acceptable — real McDavid seasons run 130–153. Recorded every run for information only. | **Waived by Caleb** (recorded in acceptance pack PD-18 + task handoff). Scope: Ross *total alone* only — does **not** waive Rocket, D tails, PP, or top-10 concentration (G09/G10 still bind). [Acceptance PD-18](puck-acceptance-pack-20261230.md) | Caleb or Chris (waiver) |
| **G12 Cross-engine parity** | **BLOCKED** | Same rosters/seeds, one season each bulk vs GameSim vs spatial-headless sample: ΔGPG ≤**0.15**, ΔPP ≤**2.0 pts**, ΔSV ≤**.005**, ΔOT ≤**3 pts**, ΔD-goal-share ≤**2 pts**; bulk OT is 3v3 with penalty carryover; bulk SO credits shooter/goalie; overlapping penalties/5-on-3 possible in bulk. | Known divergences: bulk OT is 5v5, bulk SO one coin flip, bulk penalties never overlap, pace/PP tactics barely wired into bulk; parity is calibration, never measured end-to-end. → Parity season report inside deltas. [Audit Lane 2 §1](puck-dynasty-state-of-the-game-20261230.md) | Lead dev |
| **G13 Deployment double-designation guard** | **BLOCKED** | Constructed/AI units: **0 players on both PP1+PP2 or PK1+PK2**; constructed PP2/PK2 excludes PP1/PK1 members; human-designated overlap is share-accounted so no skater exceeds **100% of PP episodes** by designation; guard test in regression suite. | Diagnosed root cause of leader inflation (star on PP1+PP2+PK = 100% of PP); guard not shipped; flatten patch held after missing (Ross 119/119, Rocket 71/77). → Guard + test + G09/G10 seed evidence. [Audit Lane 2 §4/§6](puck-dynasty-state-of-the-game-20261230.md) | Lead dev |

### Phase 4 — Soak

| Gate | Status | Frozen threshold | Evidence now → required to PASS | Owner |
|---|---|---|---|---|
| **G14 10-year soaks** | UNPROVEN | **≥3 independent 10-year soaks** on candidate head: **0 invariant errors, 0 dup_ids**, no softlock/dead-end in any season, all 30 seasons complete. | 10y standard **never run**; 3y/827-day soak clean but predates Dec retune and drifted hot (GPG 3.16→3.27, PP 23.0→24.2%). → 3 soak reports on candidate head. [Acceptance PD-20](puck-acceptance-pack-20261230.md); [audit Lane 2 §5](puck-dynasty-state-of-the-game-20261230.md) | Lead dev (machine time) |
| **G15 Long-run census & year-10 shape** | UNPROVEN | Jul 1 census all 30 soak-years: cap/roster legal or by-design warnings only (**0 filler/lineup/fa_pool active warnings**); year-10 squads inspected (age profile, prospect minutes, cap trajectory) and signed off as plausible. | Rollover warnings down to by-design set in confirm years; year-10 shape never inspected. → Census tables + year-10 inspection note. [Audit Lane 6 §2](puck-dynasty-state-of-the-game-20261230.md) | Lead dev; Caleb/Chris inspect |
| **G16 Performance budgets (quiet host)** | UNPROVEN | Quiet-host candidate head: median sim day ≤**3.0 s**, p90 ≤**8 s**, rollover day ≤**120 s**, save load ≤**30 s**, RSS peak ≤**2.0 GB**, year-10 save ≤**35 MB**. Contention disclosed; contended numbers don't count. | Quiet numbers unproven (0.864 s/day, ~60 s rollover appear in no cited report); contended: 3.20 s/day mean, rollover 170–290 s, save +~2.5 MB/yr, RSS ~1.4 GB. → Quiet-host measurement report vs these budgets. [Acceptance PD-23](puck-acceptance-pack-20261230.md) | Lead dev |

### Phase 5 — MP / persistence

| Gate | Status | Frozen threshold | Evidence now → required to PASS | Owner |
|---|---|---|---|---|
| **G17 Save transaction atomicity** | UNPROVEN | ≥100 fault injections (kill/crash during save, during day-advance, during MP snapshot apply): **0 corrupt saves, 0 half-applied transactions**; every interruption recovers to last committed state. | Fingerprint/PDSS refuse corrupt saves, but atomicity under interruption is unproven (ChatGPT blocker #6, save/transaction 1–3d). → Fault-injection report. [Audit Lane 5, save format](puck-dynasty-state-of-the-game-20261230.md) | Lead dev |
| **G18 Save integrity & migration** | UNPROVEN | Fingerprint v4 binds attributes/contracts/picks/RNG (tamper → refused, **0 silent loads** in ≥20 tamper cases); v3 saves load + re-stamp v4; pre-fix dup-pick saves repair loudly to unique pick inventory (**0 duplicate pick IDs** after load). | Mechanism verified in code on prior heads (dup-pick fix 3,218→3,136 picks); no candidate-head tamper/migration run. → Tamper + migration fixture report. [Audit Lane 4 §4](puck-dynasty-state-of-the-game-20261230.md) | Lead dev |
| **G19 MP Toronto ruling + clean rounds** | **BLOCKED** | Caleb/Chris ruling recorded (compliance deadline / retroactive remedy / grandfathering); Edmonton round 4 **and** one further round complete on candidate head with **0 host-side repairs**; all clubs legal or under recorded ruling. | Toronto 24-man, −$1.946M cap, illegal-by-design, **ruling pending**, Edmonton round 4 held (league at Oct 30 in-game). → Ruling text + two clean round reports. [Acceptance PD-13](puck-acceptance-pack-20261230.md); [audit Lane 4 §2](puck-dynasty-state-of-the-game-20261230.md) | Caleb or Chris (ruling); Muckio/Muckster (rounds) |
| **G20 MP remote-club decisions end-to-end** | **BLOCKED** | One witnessed live round exercising **each** remote-club decision type (arbitration, RFA qualify, staff re-sign, buyout Keep/Buy, press/team-talk, AI trade offer, media fine): each generates host-side, executes **exactly once**, forged/spent/duplicate mutates nothing (**0 silent no-ops**). | One-shot guards shipped v93, but remote-club message *generation* never witnessed; **media-fine has no MP handler** (known dead path). → Witnessed round report per decision type. [Audit Lane 4 §7–§8](puck-dynasty-state-of-the-game-20261230.md) | Lead dev + Muckio/Muckster |
| **G21 Exploit residuals ruled & guarded** | **BLOCKED** | Each named residual — claim-and-bury re-waive, three-team dump-buyback/laundering, owner-meeting verb farming, fantasy undo limit, under_floor timing — has a recorded Caleb/Chris ruling **and** a guard test, or a named beta waiver (→ playtest label). **0 unruled known exploit classes.** | Major classes closed+guarded (pick dup, NTC reroll, waiver sweep, morale farms); the five residuals above are open decisions. → Decision-session record + guard tests in G23 suite. [Acceptance PD-21](puck-acceptance-pack-20261230.md); [audit Lane 6 §6](puck-dynasty-state-of-the-game-20261230.md) | Caleb or Chris (rulings); lead dev (guards) |
| **G22 Hard rules: no editing / composite ratings hidden unless asked for / visible-info** | UNPROVEN | On candidate head: no live attribute editor or live-league export path; composites **hidden by default** (fresh install, reset, hand-edited/legacy settings cannot force-show), opt-in display-only player-card panel with fog-safe scout-belief values, the **setting itself** is read by no engine: composites drive the sim whether the ratings are shown or hidden (ledger v5 wording, Chris and Caleb 2026-12-31, §15), category averages banned in both states; MP snapshots strip tokens/RNG; guard suite green. Pre-career CSV/pack authoring boundary stated in docs (G31). | Guard tests 14/14 at v92/v93 and editor deletion verified in code — supporting evidence only; no guard run recorded on candidate `91d1955e`, so no PASS here (CI 334 curated subset ≠ this guard suite). **Lane D PD-25 (2026-12-31):** fog-redact prototype verified flag-OFF by default (env parsing, embedded-copy/private-container/integrity-drop extensions, 12 tests green); no fog decision made — Caleb/Chris ruling still owed, prototype known-limits (derived containers unscrubbed) stand. → Guard run on candidate head. **PD-34 conflict (2026-12-31):** Chris's retest flagged composite ratings missing; Caleb's standing rule is **no composites / no category averages**, so their absence in v96/v97 is intentional, not a defect. Ruling owed by Caleb; Chris is not being asked to approve/waive. Adding composites without a Caleb rule change would fail this gate. **Resolved 2026-12-31 (ledger v4, §14):** Caleb approved show/hide toggle, default hidden, display only; implemented v0.26.102 lane A with guard `test_composites_toggle_display_only` (default hidden, persistence/reset, legacy flags ignored, no-consumer walk, fog-safe panel). G22 stays UNPROVEN: guard run on the exact v102 candidate head + MP token/RNG strip evidence still owed; no PASS claimed on lane/integrator evidence. [Audit Lane 4 §5](puck-dynasty-state-of-the-game-20261230.md) | Lead dev; Caleb or Chris owns rule scope |

### Phase 6 — Regression / packaging

| Gate | Status | Frozen threshold | Evidence now → required to PASS | Owner |
|---|---|---|---|---|
| **G23 Reproducible regression suite** | **BLOCKED** | One documented command reproduces the suite on a clean checkout of the candidate head: **0 failures**, 0 silently skipped required guards; `test_practice_once_per_game_day` fixed or quarantined with named owner + expiry; tactics no-dominant-combo (270) and exploit guards included. | CI runs a curated ~30 of ~209 test files; practice test is a carried pre-existing failure; candidate head doesn't even compile in CI (`main_window.py:4891`). **PD-28 (2026-12-30 overnight):** one command is now real — `python run_regression.py --full` runs the QA battery plus the full `tests/` suite (collection step in every tier; missing pytest fails loud, never skips); collection clean (see §8); 7 harness-missing modules quarantined loud with owner+expiry in `REGRESSION_QUARANTINE.md`, list guarded by `tests/test_pd28_regression_command.py`. Full-suite failures remain (pre-existing, §8), so this gate stays BLOCKED. **Lane D PD-28 (2026-12-31, v0.26.95 tree):** one-command run actually executed — `--quick` **2/7 PASS** (pytest-collect 1,904 collected, bundle+syntax); **14/20 steps name `qa_*.py` harnesses absent from the tree** (untracked in dev checkout, so a clean checkout cannot run them). Missing steps now FAIL loud with path named, pinned in `REGRESSION_QUARANTINE.md` + guard test; never skipped. Restore/track harnesses or retire steps by name before this gate can pass. **v0.26.96 CI green does not flip this gate:** CI runs a curated subset, not the clean-checkout full suite this threshold requires.  **v0.26.97 PD-28 (shipped in candidate `91d1955e`):** all 13 missing qa harnesses restored/tracked, quarantine empty, `--quick` 7/7 + core 14/14 green clean tree; CI 334 PASS is the curated CI subset, not this gate. G23 stays BLOCKED until `--full` (1,915 tests) is 0-failure on candidate head — 2 pre-existing test_item10_delete_debt fails named, `--full` not run end-to-end. → Clean-checkout suite report, 0 failures, on candidate head. [Audit Lane 5, CI](puck-dynasty-state-of-the-game-20261230.md) | Lead dev |
| **G24 CI green + release + update hash (exact head)** | UNPROVEN | CI green on candidate head; release assets exist (Setup, update payload, `update.json`); **`update.json` SHA-256 verified against the actual payload asset**; Setup asset is launcher v2, not legacy Inno under a new name; Setup size measured and recorded. | CI 334 PASS + v0.26.97 release Latest on `91d1955e` (parent handoff 2026-12-31, incl. hash) — CI/release legs met; workflow asset names recorded in §1. **Still owed before PASS:** CI 334 run URL, actual asset list with sizes, `update.json` SHA-256 **value** verified against the actual payload asset (handoff says hash, no value in-row), Setup = launcher v2 identity (workflow builds Setup via Inno Setup `packaging/installer.iss` — unproven against this leg) + measured Setup size. Chris packet asks for the downloaded file's `Get-FileHash` to help close the hash leg. **Lane D PD-29 (2026-12-31):** BUILD SHA stamp in both specs + MP HELLO/WELCOME build pin verified guarded (mismatch refused host+client before token); tree `BUILD` is `dev` (source), no release asset/hash verified here. → CI run link + asset list + hash verification record. [Acceptance PD-19](puck-acceptance-pack-20261230.md) | Lead dev / integrator |
| **G25 Real-PC install → update → rollback → uninstall** | UNPROVEN | On a real Windows PC (Caleb's or Chris's), filmed: clean install → Play → update → rollback → uninstall; **saves/settings preserved** across update and uninstall; shortcuts + HKCU uninstall entry correct; `PD_NO_UPDATE_CHECK` honoured by launcher too. | Windows apply code (shortcuts/uninstall) never executed on real hardware; G24 now unblocked but hash/asset evidence still owed. Chris packet (`puck-v97-chris-packet.md`, retargeted to v97) covers update-from-v92/v96 + saves-preserved on his PC; rollback leg is an optional separate ask and uninstall is not being asked of Chris, so this gate cannot PASS on the packet alone. → Film + checklist on candidate head. [Audit Lane 5](puck-dynasty-state-of-the-game-20261230.md) | Caleb or Chris (PC); lead dev (fixes) |
| **G26 Signing / SmartScreen decision** | **BLOCKED** | Either payload + Setup signed in CI, **or** Caleb's written acceptance of SmartScreen friction for beta with the ~US$10/mo Azure Trusted Signing decision recorded. Silence ≠ acceptance. | Unsigned (`codesign_identity=None`); no recorded decision. → Signed artifacts, or waiver text here (status becomes WAIVED). [Audit Lane 6 §6](puck-dynasty-state-of-the-game-20261230.md) | Caleb or Chris (decision/spend) |

### Phase 7 — Acceptance

| Gate | Status | Frozen threshold | Evidence now → required to PASS | Owner |
|---|---|---|---|---|
| **G27 Whiteboard final acceptance** | **BLOCKED** | Every PD item **final on Caleb + Chris acceptance** or waived by name; PD-14..17 definitions supplied (owner/status/head/proof — no blind accept); PD-08 AHL fail verdicted by Chris side. Whiteboard % does not count toward this gate. | **0 items final**; PD-14..17 definitions not recovered; PD-08 AHL fail open; PD-02/06 proof_gate awaits Caleb sign-off. Viewing material now exists — 7/7 acceptance films PASS on v95 head `b9c3d77d` plus PD-02/PD-35 films (§10) — but films are not final acceptance, and PD-34 composites awaits a Caleb ruling (G22), so this gate stays BLOCKED. → Item-by-item accept/waive record. [Acceptance pack §1](puck-acceptance-pack-20261230.md) | Caleb or Chris; Muckster (board) |
| **G28 Caleb real-PC playtest** | UNPROVEN | Caleb on candidate head, his PC: install, new career (fantasy + standard), watch a game, advance ≥1 month, save/load, update. Verdict recorded **in his words** (smoothness/legibility/fun). Headless footage does not substitute. | Not done on v90–v93 heads. → Caleb's verdict linked here. [Audit Lane 6 §2](puck-dynasty-state-of-the-game-20261230.md) | Caleb or Chris |
| **G29 Chris retest & QA acceptance** | UNPROVEN | Chris retests candidate head; QA confirmations returned; Chris-queue items landed or **deferred past beta by Chris by name**. | Retest/QA owed; no acceptance recorded for v90–v97. Packet retargeted to v0.26.97 `91d1955e` 2026-12-31 (`~/workspace/puck-v97-chris-packet.md`: build-stamp check, update from v92/v96, PD-02, PD-35, PD-34 conflict note, report template) — packet issued ≠ retest done. → Chris's acceptance record. [Audit Lane 6 §1](puck-dynasty-state-of-the-game-20261230.md) | Chris (via Muckster/Muckio) |
| **G30 Frozen-head footage loop** | UNPROVEN | **≥3 film → self-review cycles** on the frozen candidate head; final cycle bad list **empty** or every bad item waived by name; first frame checked against approved menu/hub reference. | Loop process proven Dec 29, but never run on a frozen beta head; current-build Watch film owed. The 7/7 v95 acceptance films + PD-02/PD-35 films (§10) are one supporting cycle on a non-candidate head, not 3 cycles on frozen v97. → 3 cycle reports + films in shared Space Media. [Acceptance PD-24](puck-acceptance-pack-20261230.md) | Lead dev |
| **G31 Docs & known-issues truth** | **BLOCKED** | **0 known false statements** in player-facing text: setup GM-difficulty label matches model; finances revenue-share % single-sourced; lottery odds doc = code; KNOWN_ISSUES rewritten for candidate head (stale beta8 text gone); SP-editing/MP trust boundary + pre-career authoring boundary stated. | Known drift on all five points above. **Lane D PD-30 (2026-12-31):** docs version stamps agree with VERSION 0.26.95 (guarded), archive/ out of both bundle specs + no live import (guarded), TESTER_PACKET pass8/9 marked historical; KNOWN_ISSUES still self-declares last full audit 0.26.48 — not rewritten, so this gate stays BLOCKED. **2026-12-31 (`puck-v97-gate` copy):** KNOWN_ISSUES audit-stamp disclosure updated to name shipped v0.26.96 as unaudited (tree `VERSION` still 0.26.95, so its version line stays 0.26.95 until merge re-stamps it); disclosure honesty ≠ rewrite, gate unchanged. → Doc diff + checklist sign-off. [Audit Lane 1 gaps](puck-dynasty-state-of-the-game-20261230.md) | Lead dev |
| **G32 Coach mode (PD-26)** | **WAIVED** | No threshold for beta. Major coach mode is **not beta-required** and sits **behind all blockers** — no work on it until G00–G31 pass or are waived. Existing live coaching hooks remain bound by G08. | Deferred by task direction 2026-12-30; consistent with ChatGPT report ("not required: coach mode major"). [ChatGPT report](puck-chatgpt-beta-gap-report.md) | Caleb or Chris (scope) |

---

## 6. Explicitly not beta-required (do not let these eat blocker time)

Coach mode major (PD-26, G32) · AHL depth beyond current background league (PD-08 *verdict* is
required in G27; AHL expansion is not) · architecture perfection / god-file splits · perfect
realism · presentation polish beyond approved screens · commercial infrastructure ·
code signing **only if** G26 is waived by Caleb in writing.
Source: [ChatGPT beta-gap report](puck-chatgpt-beta-gap-report.md).

## 7. Summary counts (ledger v3, candidate `v0.26.97` `91d1955e`, CI 334 PASS, release Latest)

| Status | Count | Gates |
|---|---:|---|
| **BLOCKED** | **13** | G01, G03, G06, G10, G12, G13, G19, G20, G21, G23, G26, G27, G31 |
| **UNPROVEN** | **16** | G02, G04, G05, G07, G08, G14, G15, G16, G17, G18, G22, G24, G25, G28, G29, G30 |
| **PASS** | **1** | G00 (exact head `91d1955e` + CI 334 PASS + v0.26.97 release Latest, same head). G24 held UNPROVEN: hash value/Setup identity/size not in-row. |
| **WAIVED** | **3** | G09 D goal/point share bands only (Caleb 2026-12-31; top-D goals band met, not a PASS), G11 Ross total (Caleb), G32 coach mode PD-26 (deferred behind blockers) |
| **Total** | **33** | Beta requires: every beta-required gate PASS (G26 may instead be WAIVED by Caleb), G09-share/G11/G32 waived as recorded. Recount history: lane D 2026-12-31 corrected 16/15/0/2 → 15/15/0/3 (G09 waiver). Ledger v2 2026-12-31: candidate v93→v96 `c54d4d31`, G00 + G24 BLOCKED → UNPROVEN on the live-release evidence only → **13/17/0/3**. Ledger v3 2026-12-31: candidate v96→v97 `91d1955e`, CI 334 PASS, release Latest → G00 UNPROVEN→**PASS** only → **13/16/1/3**. Thresholds unchanged; no other flip is evidence-proven on this head. |

**Beta declaration rule:** beta may be declared only when every beta-required gate is PASS on the
**same named candidate head** (G26 PASS or WAIVED), with evidence linked per gate. Any other
combination ships, if at all, labelled **playtest build**. The immediate unblock order is
G24 evidence completion (CI 334 URL + asset sizes + `update.json` hash value vs payload + Setup identity/size) and G01 (freeze), then Phase 1 spatial correctness;
G14 soaks are the calendar long pole and should start as exploratory runs the day the head
stabilizes, restarting as gate evidence on the final head.

## 8. PD-27/PD-28 evidence update (2026-12-30 overnight)

Tree: `puck-night-pd2728`, VERSION `0.26.94` (dev), based on
`puck-polish-merge`. **Not a candidate head** — §1 unchanged, no
gate flips to PASS, summary counts in §7 unchanged (16 BLOCKED /
15 UNPROVEN / 0 PASS / 2 WAIVED). This section is supporting
evidence for G03, G06, G23 only.

- **G03 support:** lane-I truncated-game guards verified present
  and passing; PD-27 shootout clinch/sudden-death/idempotency
  defects fixed and guarded (details in G03 row). The ≥500-game
  completion run on a candidate head is still owed.
- **G06 support:** watched exactly-once unit guards added and
  passing (details in G06 row). The ≥100-game end-to-end proof
  with real save/load straddling the horn is still owed.
- **G23 support:** `run_regression.py --full` is the one command
  (QA battery + full pytest suite, `-rs` so quarantine/skips stay
  visible); `--quick`/`--core` fail on collection errors.
  Quarantine: 7 modules, owner lead dev, review 2027-01-31
  (`REGRESSION_QUARANTINE.md`). Full-suite result and failure
  list: see the PD-27/28 overnight report
  (`puck-night-pd2728-report.md` in the workspace, not shipped);
  failures are pre-existing on the polish-merge base, so G23
  remains BLOCKED until a clean-checkout run is green.

## 9. Lane D gate burn-down evidence (2026-12-31, v0.26.95 tree)

Tree: `puck-laneD-gate` (isolated copy of `puck-polish-merge`
v0.26.95, `BUILD` = `dev`). **Not a candidate head** — §1
unchanged, no gate flips to PASS. Counts after recount:
**15 BLOCKED / 15 UNPROVEN / 0 PASS / 3 WAIVED** (G09 share
bands moved BLOCKED → WAIVED per Caleb's 2026-12-31 ruling
already recorded in its row; §7 had not caught up).

- **PD-25 fog (G22 support):** prototype stays flag-OFF; no fog
  decision made (Caleb/Chris). Extended tests 7 → 12 (env-flag
  parsing default-off, embedded player copies, fantasy
  strategies, scout_watches/region assignments, host-view
  scouting_reports, integrity drop + redacted-row stamp,
  sealed resets/morale bands, malformed fail-closed). Known
  limits in `multiplayer/fog_redact.py` stand (derived
  containers unscrubbed; promoted client would sim from belief).
- **PD-27 watched/shootout (G03/G06 support):** guards green;
  500/500 probed shootouts decided (max round 12,
  shooter+goalie credit present). 500-game completion and
  ≥100-game exactly-once with real save/load still owed on a
  candidate head.
- **PD-28 regression (G23):** one command exists and was run:
  `--quick` 2/7 PASS (pytest-collect 1,904 tests, bundle+syntax).
  14/20 steps name `qa_*.py` harnesses absent from the tree —
  now loud named FAILs, pinned in `REGRESSION_QUARANTINE.md`.
  G23 stays BLOCKED until harnesses are tracked/restored or
  steps retired by name, then a clean-checkout run is green.
- **PD-29 BUILD SHA / MP pin (G24 support):** spec BUILD stamp
  (fail-loud in CI without SHA) and HELLO/WELCOME build pin
  (mismatch refused host+client before rejoin token) verified
  guarded. No release asset or `update.json` hash verified in
  this lane; G24 stays BLOCKED.
- **PD-30 archive/docs (G31 support):** archive/ out of both
  bundle specs, no live module imports archive, docs version
  stamps agree with VERSION 0.26.95 — all guarded and green.
  TESTER_PACKET pass8/9 marked historical. KNOWN_ISSUES last
  full audit still 0.26.48 (self-declared); G31 stays BLOCKED.
- Targeted suite: PD-25/27/28/29/30 guards green (see lane D
  report for exact count). No composites touched, no push.

## 10. v0.26.96 candidate update + film list (2026-12-31)

Candidate moved v0.26.93 `f8c5fb62` (CI failed, no release, invalid) →
**v0.26.96 `c54d4d31`** + CI workflow workpath fix, live released.
Flips made on that evidence alone: **G00, G24 BLOCKED → UNPROVEN**.
Nothing flipped to PASS. Counts: **13 BLOCKED / 17 UNPROVEN / 0 PASS /
3 WAIVED** (was 15/15/0/3). Thresholds, waivers, and every other gate
status unchanged; v95 films/tests remain supporting evidence only.

Still owed before the distribution legs can PASS, in order:

1. **G00/G24 evidence links:** green CI run URL for `c54d4d31`, exact
   workflow-fix commit, release asset list (names + sizes).
2. **G24 hash verify:** `update.json` SHA-256 checked against the actual
   payload asset; Setup confirmed launcher v2 (not legacy Inno renamed)
   with measured size.
3. **G25 real-PC leg:** install/update/rollback/uninstall filmed on a
   real Windows PC, saves/settings preserved. Chris packet covers
   update-from-v92 + preservation only (rollback optional, uninstall
   not asked) — full G25 still owed after his retest.
4. **G29 Chris retest** on v96 (packet: `~/workspace/puck-v97-chris-retest.md`),
   plus G28 Caleb playtest. PD-34 composites ruling owed by Caleb (G22);
   Chris is not asked to approve it.

### Films for shared Space Media (supporting evidence, not gate PASS)

Acceptance set: 7/7 PASS, real operation offscreen, v0.26.95 head
`b9c3d77d` (`~/workspace/puck-acceptance-films/manifest.json`,
`verdict.json`, `all_pass: true`). PD-02/PD-35: lane B films on the
v0.26.95 tree (exact head not recorded in `puck-laneB-chris/REPORT.md`),
captioned PNG frames alongside each MP4. Upload these 9 MP4s to Space
Media; none was filmed on candidate `91d1955e` (v97) or `c54d4d31` (v96).

| Film | Path | Bytes | SHA-256 | Head |
|---|---|---:|---|---|
| PD-01 zip/manifest | `~/workspace/puck-acceptance-films/pd01_zip_manifest.mp4` | 117,509 | `ae76b911e759babc35d52db952e464cd10a5e21f33d1d9bb65382d0d95a46a59` | v95 b9c3d77d |
| PD-04 entry draft | `~/workspace/puck-acceptance-films/pd04_entry_draft.mp4` | 1,196,073 | `d92b13dea9347fb8216de322a9d2eeac6d47487044dd7c859483b2911043c154` | v95 b9c3d77d |
| PD-05 NHL14 list | `~/workspace/puck-acceptance-films/pd05_nhl14_list.mp4` | 740,465 | `8434ba43afe049ba5e2707aca3780338da3e0c2d9ddab339623b0edda76fcc36` | v95 b9c3d77d |
| PD-07 compare | `~/workspace/puck-acceptance-films/pd07_compare.mp4` | 738,524 | `786029cf7743069e27b203b78b6e638d97da00d3a24aff62a035e2459d0c6ec5` | v95 b9c3d77d |
| PD-14 form last-5 | `~/workspace/puck-acceptance-films/pd14_form_last5.mp4` | 584,198 | `be1c9da0cb648d3f3c6ada0d5b40cddfaa2685990dda040f32c7d5191d37968c` | v95 b9c3d77d |
| PD-15 category averages gone | `~/workspace/puck-acceptance-films/pd15_category_averages_gone.mp4` | 452,650 | `d9f908ea2d1e4bf0d3bf1cb920d9afe5498423c5d8d4bad6d5cde748992df766` | v95 b9c3d77d |
| PD-16 crash bundle | `~/workspace/puck-acceptance-films/pd16_crash_bundle.mp4` | 322,189 | `810e77460ca7026e599114be8402e06750cab8a8a973a3c905bcf2ec71e2dc60` | v95 b9c3d77d |
| PD-02 fantasy checkbox | `~/workspace/puck-laneB-chris/film/pd02_fantasy_checkbox.mp4` | 161,466 | `1c4f14bf33e8d0fc042a612b06f4eb0659f2dc2cd574eae9044c5661e96756ae` | v95 tree (head not recorded) |
| PD-35 draft lag | `~/workspace/puck-laneB-chris/film/pd35_draft_lag.mp4` | 301,152 | `c614ed249b65eea4ce4c36d2c24a0703ad2fff12bd819188bafa3849e9a2f19b` | v95 tree (head not recorded) |

## 11. v0.26.97 candidate update + films ready for Space Media (2026-12-31, lane B)

Candidate moved v0.26.96 `c54d4d31` → **v0.26.97 `91d1955e`**
(PD-28 harnesses + PD-25 fog prep + gate ledger v96), **CI 334 PASS,
release Latest** (parent handoff). Flip made on that evidence alone:
**G00 UNPROVEN → PASS**. **G24 held UNPROVEN** (hash value, Setup
launcher-v2 identity, Setup size not in-row; workflow Setup is Inno).
No other row flips: G23 `--full` still not 0-failure, films are v95
supporting evidence, G27/G28/G29 acceptance still owed, G01 freeze
still undeclared. Counts: **13 BLOCKED / 16 UNPROVEN / 1 PASS / 3 WAIVED**.

Films ready to upload to shared Space Media (9 MP4s, hashes re-verified
2026-12-31 against §10 table — all match; none filmed on v97):
7 acceptance films in `~/workspace/puck-acceptance-films/`
(pd01, pd04, pd05, pd07, pd14, pd15, pd16; v95 `b9c3d77d`, 7/7 PASS,
`manifest.json`/`verdict.json` `all_pass: true`) + PD-02/PD-35 in
`~/workspace/puck-laneB-chris/film/` (v95 tree, captioned PNG frames
alongside). Upload itself not done in this lane (no push instruction);
parent/Space owner uploads, then G30 still needs 3 cycles on frozen head.

Chris packet: `~/workspace/puck-v97-chris-packet.md` (v97 retarget of
the v96 retest packet; PD-34 note unchanged, not a retest item).


## 12. v0.26.100 candidate update + v0.26.101 head (2026-12-31)
Candidate v0.26.97 `91d1955e` -> v0.26.100 `41dc3a437a7cdb80a612fe916b2a10c7420157fd`, CI 337 PASS, release `native-v0.26.100` Latest, Setup 30.3 MB SHA-256 `cefebabf3ea6a3fdcce40c621d0e41338584367392f2e9662252978abeb82fc5`, update.zip SHA-256 `c2072df4125b1cce695b09c317797f122ae03e4d68170ffca7afbc4b6f6fdf0d`. G00 voided by v98/v99 heads then re-earned PASS on v100; G24 held UNPROVEN (update.json value-vs-payload + Setup launcher-v2 identity owed); counts on v100 **13 BLOCKED / 16 UNPROVEN / 1 PASS / 3 WAIVED**. **v0.26.101 head voids G00 again** until its exact-head CI green + release Latest are recorded here: pending counts **13/16/0/3**. No composites implemented (PD-34 Caleb ruling pending). Chris packet/films: `puck-v101-chris-packet.md`, `puck-v101-films-manifest.md` (parent upload/send).


## 13. Beta freeze prep checklist + v102 lane A note (2026-12-31)

**No gate flips in this section. No PASS is claimed here.** Counts
remain as last recorded for the v0.26.101 head (G00 voided pending
exact-head CI + release record): **13 BLOCKED / 16 UNPROVEN /
0 PASS / 3 WAIVED**. This section is prep so a freeze can be
declared cleanly; it is not the freeze (G01 stays BLOCKED until
Caleb + Chris declare it in writing).

### Composites ruling implemented locally (v102 lane A, not a candidate head)

Caleb approved 2026-12-31: composite ratings show/hide toggle,
**default hidden/off, display only**. Implemented in an isolated
lane-A tree on top of v0.26.101 (not pushed, not a candidate head):
Settings > Interface toggle persisted in `settings.json`
(`ui_preferences.show_composite_ratings`, default `False`), player
profile panel gated on it, fog-safe scout-belief values
(`perceived_composites_for_team`, fail-closed), guard test
`tests/test_composites_toggle_display_only.py` proving default
hidden, persistence, and no consumer outside display (sim/AI/
scouting modules named clean). No attribute editing; category
averages stay banned.

**Ledger consequence (integrator action, not done here):** G22's
frozen threshold still says composites displayed "nowhere". That
text is now stale against Caleb's ruling. Per §3, changing it
needs a named Caleb/Chris decision recorded as a new ledger
version (suggested G22 wording: "composites hidden by default;
opt-in display-only panel; no sim/AI/scouting consumer; guard
suite green") and G22 stays UNPROVEN until that guard run is
recorded on the exact candidate head. Do not silently edit the
threshold or flip G22 on lane-A evidence.

### Freeze checklist (all boxes unchecked = not frozen)

Freeze declaration:
- [ ] Caleb + Chris written scope freeze recorded here (G01):
      P0 gate fixes only, no new features/screens/widgets,
      PD-26 coach mode deferred (G32), freeze date + head named.
- [ ] Candidate head frozen and named in §1: exact commit,
      branch, VERSION/BUILD stamp; any later code/workflow/
      packaging change creates a new head and voids PASSes.
- [ ] Threshold/seed preregistration sealed (G02): held-out seed
      manifest linked, tuning seeds excluded, no post-hoc bands.

Evidence on the frozen head (each row linked in its gate row):
- [ ] CI green + release assets + `update.json` SHA-256 verified
      against the actual payload; Setup identity/size recorded
      (G00/G24).
- [ ] Spatial completion + invariants + determinism reports
      (G03-G05); watched exactly-once + reconciliation + coaching
      intervention reports (G06-G08).
- [ ] Balance/parity on held-out seeds (G09-G13, waivers as
      recorded); soak + census + quiet-host perf (G14-G16).
- [ ] Save atomicity/integrity fault-injection + migration
      reports (G17-G18).
- [ ] MP rulings recorded + clean rounds + remote-decision
      witness + exploit residuals ruled/guarded (G19-G21).
- [ ] Hard-rules guard suite green on candidate head (G22, with
      the composites threshold revision above recorded first).
- [ ] One-command regression `--full` 0 failures on clean
      checkout of candidate head (G23); quarantine empty or
      owner+expiry named.
- [ ] Real-PC install -> update -> rollback -> uninstall filmed,
      saves/settings preserved (G25); signing/SmartScreen
      decision recorded (G26).

Acceptance + docs:
- [ ] Whiteboard items final on Caleb + Chris acceptance or
      waived by name (G27); Caleb real-PC verdict in his words
      (G28); Chris retest/QA acceptance (G29).
- [ ] >=3 film -> self-review cycles on the frozen head, final
      bad list empty or waived by name, first frame vs approved
      menu/hub reference (G30).
- [ ] KNOWN_ISSUES rewritten for candidate head (not just
      re-stamped), player-facing text drift fixed, trust/authoring
      boundaries stated (G31).
- [ ] CHANGELOG entry for the frozen head; version stamps agree
      (VERSION, native_ui/VERSION, docs); tester packet current.
- [ ] Beta declaration only when every beta-required gate is
      PASS on the same named head (G26 PASS or WAIVED), per §7.
      Anything else ships labelled playtest, not beta.

## 14. Ledger v4 + v0.26.102 integrator update (2026-12-31)

**Threshold change (the only one in ledger v4):** G22 composites
wording revised per §3 preregistration rule 1 -- named decision:
**Caleb, 2026-12-31**: composite ratings show/hide toggle,
**default hidden/off, display only** (supersedes his 2026-12-30
"never displayed" rule and ledger-v1 G22 "displayed nowhere").
New G22 threshold is in the G22 row above. Per §3, affected
evidence reruns from scratch on the candidate head: G22 guard
suite must run green on the exact v102 head before any PASS;
lane-A/integrator local runs are supporting evidence only.
No other threshold, waiver, or gate status changed in ledger v4.
Prospect EHM view-only/enhanced detail (lane E) was likewise
Caleb-approved 2026-12-31; it changes no gate threshold.

**Head/counts:** v0.26.101 head `16a59e60` was pending exact-head
CI/release record (counts **13 BLOCKED / 16 UNPROVEN / 0 PASS /
3 WAIVED**, G00 void -- §12/§13). **v0.26.102 is a new head and
voids G00 again** until its exact commit, green CI, and release
Latest are recorded here (parent verify post-push; this ledger
ships inside the v102 tree so it cannot name its own commit).
Counts carried unchanged: **13/16/0/3** (+ G00 void/pending =
33 gates; G00 is the 33rd, counted in none of the four buckets
while void, per §12 convention). **No gate flipped to PASS in
v102** -- lane evidence below is supporting only:

- G22 support: composites guard suite green locally (lane A +
  integrator merged run); exact-head run owed.
- G03/G06 support: 500/500 shootouts, 100/100 spatial games,
  exactly-once double-fire/replay held (lane C); >=500 spatial
  games + real save/load straddle still owed. G10/G12 remain
  BLOCKED (balance tails / parity deltas out of band, lane C).
  G13 guard shipped (PP/PK de-stack 32/32 -> 0/32 overlap);
  gate not self-certified.
- G14/G15 support: soak +421 seed-days, 0 errors (lane D);
  save/RSS growth continues, 10-year soaks still owed.
  G19: MP round-4 dry-run on copy only, canonical SHA
  unchanged; Edmonton submission + Toronto ruling still owed.
  Fog-redact adversarial holes closed, flag OFF; trusted-vs-
  redact ruling still Caleb's (no G22 flip).
- G23 support: QA battery 19/19 non-pytest steps PASS; full
  per-file suite catalogued -- **79 pre-existing red tests in
  50 files remain**, each verified red with identical counts on
  pristine v0.26.101 (lane B). G23 stays BLOCKED until 0
  failures on a clean checkout of the candidate head.
- Struct census 359 -> 360 (lane E `prospect_world` in spec
  allowlist; struct5 stale 340 assert corrected to 360,
  closure == allowlist exact).

**Verdict unchanged: HOLD. Late-alpha / playtest, not beta.**
Blockers proceed without Caleb/Chris live input where possible;
G01 freeze, G25 real-PC, G26 signing, G27-G29 acceptance remain
human-gated.

## 15. Ledger v5: where things stand at v0.26.114 (2027-01-01)

**Wording change, no threshold loosened.** G22 said no engine may use
composites. Chris and Caleb ruled on 2026-12-31 that composites are the
core of every engine and that the setting only shows or hides the
ratings. G22 now says that. `tests/test_composites_drive_every_engine.py`
guards the engines and `tests/test_composites_toggle_display_only.py`
guards the setting.

**Who signs.** A yes from Caleb or from Chris counts wherever a gate asks
for one of them or for both (Caleb, 2026-12-31).

**Status of the rows that had gone stale.** No gate moves to PASS here:

- **G00:** v0.26.114 is the live head. Release run 53157798662 passed every
  job on `67a0012`, the tag points at that commit, and the published
  `update.json` carries the same commit and the payload's SHA-256.
- **G02:** the seed manifest exists (`GATE_SEED_MANIFEST.md`, sealed
  2026-12-31). The gate has not been run on it.
- **G13:** the guard shipped in v0.26.102. Seed evidence is still owed.
- **G23:** CI runs every file in `tests/` on each `claude/**` push, on pull
  requests into `native-ui`, and again before a release. The run on
  `67a0012` was green with an empty `tests/known_failures.txt`.
  26 tests are skipped by name (`REGRESSION_QUARANTINE.md`), and that is
  what still keeps this gate from passing.
- **G25:** the packaged game passed its self-test on a clean Windows
  machine in the release run. Nobody has yet installed, updated and
  uninstalled it by hand.

**Evidence not in this repo.** The documents linked as
`puck-chatgpt-beta-gap-report.md`, `puck-dynasty-state-of-the-game-20261230.md`
and `puck-acceptance-pack-20261230.md`, and the films and files under
`~/workspace/`, were never committed. Read every row that rests only on
them as **unverifiable** until someone adds them under `docs/evidence/`.

**Verdict unchanged: HOLD. Late alpha, a playtest build, not beta.**
