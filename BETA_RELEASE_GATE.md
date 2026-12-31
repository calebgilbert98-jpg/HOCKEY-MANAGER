# Puck Dynasty — Beta Release Gate Ledger

**Ledger version:** 1 · **Frozen:** 2026-12-30 AST · Shipped in-repo with v0.26.94 (candidate below is the v0.26.93 head it scored)
**Verdict today: HOLD. Not beta. Strong late-alpha / playtest build.**
**Estimate to close:** 10–20 dev-days + sim/calendar time (ChatGPT beta-gap report), assuming scope actually freezes.

Sources: [ChatGPT beta-gap report](puck-chatgpt-beta-gap-report.md) (9 ranked blockers) ·
[state-of-the-game audit](puck-dynasty-state-of-the-game-20261230.md) ·
[acceptance pack PD-22/PD-24](puck-acceptance-pack-20261230.md).

---

## 1. Candidate head (exact field — the only head this ledger scores)

| Field | Value |
|---|---|
| Candidate ID | `v0.26.93` |
| Branch | `native-ui` |
| Code commit | `f8c5fb62` |
| Workflow commit | `d893897` (after `31a3957`) |
| CI status | **FAILED — syntax error `main_window.py:4891`** |
| Release | **No v0.26.93 release exists** (no Setup asset, no update payload, no verified `update.json` hash) |
| Candidate validity | **INVALID as a beta candidate.** A head that fails CI syntax and produced no release cannot pass any gate. |
| Tree caveat | Local v93 zip is exact-head-*equivalent* to `f8c5fb62` per merge report (42/42 stage files hash-match); workflow commits are not in that tree; not byte-diffed against a GitHub archive ([acceptance pack §2](puck-acceptance-pack-20261230.md)). |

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

**0 PASS today is intentional**, not an oversight: the candidate head failed CI and has no
release, so nothing can have passed *on this head*. Prior-head evidence is cited as support.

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
| **G00 Candidate head integrity** | **BLOCKED** | Exact head named in §1; CI syntax/build green on that head; release assets exist for that head. All three, same head. | CI **FAILED** syntax `main_window.py:4891`; **no v93 release** (task handoff 2026-12-30; audit had CI #325 merely unverified — superseded). → New head after syntax fix + green CI run link + release asset list. [Audit Lane 5](puck-dynasty-state-of-the-game-20261230.md) | Lead dev (idris 2.0) |
| **G01 Scope freeze declared** | **BLOCKED** | Written freeze by Caleb/Chris: P0 gate fixes only; no new features/screens/widgets; PD-26 coach mode explicitly deferred (G32). Freeze date + head recorded here. | PD-24 is prep only, freeze **not declared**, 0/8 criteria met, ~38/100 readiness ([acceptance pack §3](puck-acceptance-pack-20261230.md)). → Signed freeze note in this ledger. | Caleb + Chris |
| **G02 Threshold & seed preregistration sealed** | UNPROVEN | This ledger's thresholds frozen (done, v1) **and** ≥4 held-out seed IDs sealed in a manifest before any tuning run; tuning seeds listed and excluded. | Thresholds frozen here; no sealed seed manifest exists yet; paired seeds 20261231/20270101 stopped mid-run ([audit Lane 2 §4](puck-dynasty-state-of-the-game-20261230.md)). → Seed manifest file linked here before first candidate run. | Lead dev; Caleb/Chris approve any threshold change |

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
| **G11 Art Ross total** | **WAIVED** | No threshold. Ross 119 is acceptable — real McDavid seasons run 130–153. Recorded every run for information only. | **Waived by Caleb** (recorded in acceptance pack PD-18 + task handoff). Scope: Ross *total alone* only — does **not** waive Rocket, D tails, PP, or top-10 concentration (G09/G10 still bind). [Acceptance PD-18](puck-acceptance-pack-20261230.md) | Caleb (waiver) |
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
| **G19 MP Toronto ruling + clean rounds** | **BLOCKED** | Caleb/Chris ruling recorded (compliance deadline / retroactive remedy / grandfathering); Edmonton round 4 **and** one further round complete on candidate head with **0 host-side repairs**; all clubs legal or under recorded ruling. | Toronto 24-man, −$1.946M cap, illegal-by-design, **ruling pending**, Edmonton round 4 held (league at Oct 30 in-game). → Ruling text + two clean round reports. [Acceptance PD-13](puck-acceptance-pack-20261230.md); [audit Lane 4 §2](puck-dynasty-state-of-the-game-20261230.md) | Caleb + Chris (ruling); Muckio/Muckster (rounds) |
| **G20 MP remote-club decisions end-to-end** | **BLOCKED** | One witnessed live round exercising **each** remote-club decision type (arbitration, RFA qualify, staff re-sign, buyout Keep/Buy, press/team-talk, AI trade offer, media fine): each generates host-side, executes **exactly once**, forged/spent/duplicate mutates nothing (**0 silent no-ops**). | One-shot guards shipped v93, but remote-club message *generation* never witnessed; **media-fine has no MP handler** (known dead path). → Witnessed round report per decision type. [Audit Lane 4 §7–§8](puck-dynasty-state-of-the-game-20261230.md) | Lead dev + Muckio/Muckster |
| **G21 Exploit residuals ruled & guarded** | **BLOCKED** | Each named residual — claim-and-bury re-waive, three-team dump-buyback/laundering, owner-meeting verb farming, fantasy undo limit, under_floor timing — has a recorded Caleb/Chris ruling **and** a guard test, or a named beta waiver (→ playtest label). **0 unruled known exploit classes.** | Major classes closed+guarded (pick dup, NTC reroll, waiver sweep, morale farms); the five residuals above are open decisions. → Decision-session record + guard tests in G23 suite. [Acceptance PD-21](puck-acceptance-pack-20261230.md); [audit Lane 6 §6](puck-dynasty-state-of-the-game-20261230.md) | Caleb + Chris (rulings); lead dev (guards) |
| **G22 Hard rules: no editing / no composites / visible-info** | UNPROVEN | On candidate head: no live attribute editor or live-league export path; composites displayed **nowhere** (incl. hand-edited settings, legacy saves); MP snapshots strip tokens/RNG; guard suite green. Pre-career CSV/pack authoring boundary stated in docs (G31). | Guard tests 14/14 at v92/v93 and editor deletion verified in code — supporting evidence only; candidate head failed CI, so no PASS here. **Lane D PD-25 (2026-12-31):** fog-redact prototype verified flag-OFF by default (env parsing, embedded-copy/private-container/integrity-drop extensions, 12 tests green); no fog decision made — Caleb/Chris ruling still owed, prototype known-limits (derived containers unscrubbed) stand. → Guard run on candidate head. [Audit Lane 4 §5](puck-dynasty-state-of-the-game-20261230.md) | Lead dev; Caleb owns rule scope |

### Phase 6 — Regression / packaging

| Gate | Status | Frozen threshold | Evidence now → required to PASS | Owner |
|---|---|---|---|---|
| **G23 Reproducible regression suite** | **BLOCKED** | One documented command reproduces the suite on a clean checkout of the candidate head: **0 failures**, 0 silently skipped required guards; `test_practice_once_per_game_day` fixed or quarantined with named owner + expiry; tactics no-dominant-combo (270) and exploit guards included. | CI runs a curated ~30 of ~209 test files; practice test is a carried pre-existing failure; candidate head doesn't even compile in CI (`main_window.py:4891`). **PD-28 (2026-12-30 overnight):** one command is now real — `python run_regression.py --full` runs the QA battery plus the full `tests/` suite (collection step in every tier; missing pytest fails loud, never skips); collection clean (see §8); 7 harness-missing modules quarantined loud with owner+expiry in `REGRESSION_QUARANTINE.md`, list guarded by `tests/test_pd28_regression_command.py`. Full-suite failures remain (pre-existing, §8), so this gate stays BLOCKED. **Lane D PD-28 (2026-12-31, v0.26.95 tree):** one-command run actually executed — `--quick` **2/7 PASS** (pytest-collect 1,904 collected, bundle+syntax); **14/20 steps name `qa_*.py` harnesses absent from the tree** (untracked in dev checkout, so a clean checkout cannot run them). Missing steps now FAIL loud with path named, pinned in `REGRESSION_QUARANTINE.md` + guard test; never skipped. Restore/track harnesses or retire steps by name before this gate can pass. → Clean-checkout suite report, 0 failures, on candidate head. [Audit Lane 5, CI](puck-dynasty-state-of-the-game-20261230.md) | Lead dev |
| **G24 CI green + release + update hash (exact head)** | **BLOCKED** | CI green on candidate head; release assets exist (Setup, update payload, `update.json`); **`update.json` SHA-256 verified against the actual payload asset**; Setup asset is launcher v2, not legacy Inno under a new name; Setup size measured and recorded. | CI **FAILED** (syntax), **no v93 release**, hash unverified, Setup identity/size unmeasured. **Lane D PD-29 (2026-12-31):** BUILD SHA stamp in both specs + MP HELLO/WELCOME build pin verified guarded (mismatch refused host+client before token); tree `BUILD` is `dev` (source), no release asset/hash verified here. → CI run link + asset list + hash verification record. [Acceptance PD-19](puck-acceptance-pack-20261230.md) | Lead dev / integrator |
| **G25 Real-PC install → update → rollback → uninstall** | UNPROVEN | On a real Windows PC (Caleb's or Chris's), filmed: clean install → Play → update → rollback → uninstall; **saves/settings preserved** across update and uninstall; shortcuts + HKCU uninstall entry correct; `PD_NO_UPDATE_CHECK` honoured by launcher too. | Windows apply code (shortcuts/uninstall) never executed on real hardware; prerequisite G24 blocked. → Film + checklist on candidate head. [Audit Lane 5](puck-dynasty-state-of-the-game-20261230.md) | Caleb or Chris (PC); lead dev (fixes) |
| **G26 Signing / SmartScreen decision** | **BLOCKED** | Either payload + Setup signed in CI, **or** Caleb's written acceptance of SmartScreen friction for beta with the ~US$10/mo Azure Trusted Signing decision recorded. Silence ≠ acceptance. | Unsigned (`codesign_identity=None`); no recorded decision. → Signed artifacts, or waiver text here (status becomes WAIVED). [Audit Lane 6 §6](puck-dynasty-state-of-the-game-20261230.md) | Caleb (decision/spend) |

### Phase 7 — Acceptance

| Gate | Status | Frozen threshold | Evidence now → required to PASS | Owner |
|---|---|---|---|---|
| **G27 Whiteboard final acceptance** | **BLOCKED** | Every PD item **final on Caleb + Chris acceptance** or waived by name; PD-14..17 definitions supplied (owner/status/head/proof — no blind accept); PD-08 AHL fail verdicted by Chris side. Whiteboard % does not count toward this gate. | **0 items final**; PD-14..17 definitions not recovered; PD-08 AHL fail open; PD-04/05/07 fresh v93 films await viewing; PD-02/06 proof_gate awaits Caleb sign-off. → Item-by-item accept/waive record. [Acceptance pack §1](puck-acceptance-pack-20261230.md) | Caleb + Chris; Muckster (board) |
| **G28 Caleb real-PC playtest** | UNPROVEN | Caleb on candidate head, his PC: install, new career (fantasy + standard), watch a game, advance ≥1 month, save/load, update. Verdict recorded **in his words** (smoothness/legibility/fun). Headless footage does not substitute. | Not done on v90–v93 heads. → Caleb's verdict linked here. [Audit Lane 6 §2](puck-dynasty-state-of-the-game-20261230.md) | Caleb |
| **G29 Chris retest & QA acceptance** | UNPROVEN | Chris retests candidate head; QA confirmations returned; Chris-queue items landed or **deferred past beta by Chris by name**. | Retest/QA owed; no acceptance recorded for v90–v93. → Chris's acceptance record. [Audit Lane 6 §1](puck-dynasty-state-of-the-game-20261230.md) | Chris (via Muckster/Muckio) |
| **G30 Frozen-head footage loop** | UNPROVEN | **≥3 film → self-review cycles** on the frozen candidate head; final cycle bad list **empty** or every bad item waived by name; first frame checked against approved menu/hub reference. | Loop process proven Dec 29, but never run on a frozen beta head; current-build Watch film owed. → 3 cycle reports + films in shared Space Media. [Acceptance PD-24](puck-acceptance-pack-20261230.md) | Lead dev |
| **G31 Docs & known-issues truth** | **BLOCKED** | **0 known false statements** in player-facing text: setup GM-difficulty label matches model; finances revenue-share % single-sourced; lottery odds doc = code; KNOWN_ISSUES rewritten for candidate head (stale beta8 text gone); SP-editing/MP trust boundary + pre-career authoring boundary stated. | Known drift on all five points above. **Lane D PD-30 (2026-12-31):** docs version stamps agree with VERSION 0.26.95 (guarded), archive/ out of both bundle specs + no live import (guarded), TESTER_PACKET pass8/9 marked historical; KNOWN_ISSUES still self-declares last full audit 0.26.48 — not rewritten, so this gate stays BLOCKED. → Doc diff + checklist sign-off. [Audit Lane 1 gaps](puck-dynasty-state-of-the-game-20261230.md) | Lead dev |
| **G32 Coach mode (PD-26)** | **WAIVED** | No threshold for beta. Major coach mode is **not beta-required** and sits **behind all blockers** — no work on it until G00–G31 pass or are waived. Existing live coaching hooks remain bound by G08. | Deferred by task direction 2026-12-30; consistent with ChatGPT report ("not required: coach mode major"). [ChatGPT report](puck-chatgpt-beta-gap-report.md) | Caleb (scope) |

---

## 6. Explicitly not beta-required (do not let these eat blocker time)

Coach mode major (PD-26, G32) · AHL depth beyond current background league (PD-08 *verdict* is
required in G27; AHL expansion is not) · architecture perfection / god-file splits · perfect
realism · presentation polish beyond approved screens · commercial infrastructure ·
code signing **only if** G26 is waived by Caleb in writing.
Source: [ChatGPT beta-gap report](puck-chatgpt-beta-gap-report.md).

## 7. Summary counts (ledger v1, candidate `v0.26.93` `f8c5fb62` + workflow `d893897`)

| Status | Count | Gates |
|---|---:|---|
| **BLOCKED** | **15** | G00, G01, G03, G06, G10, G12, G13, G19, G20, G21, G23, G24, G26, G27, G31 |
| **UNPROVEN** | **15** | G02, G04, G05, G07, G08, G14, G15, G16, G17, G18, G22, G25, G28, G29, G30 |
| **PASS** | **0** | — (candidate head failed CI, no release; nothing can pass on this head) |
| **WAIVED** | **3** | G09 D goal/point share bands only (Caleb 2026-12-31; top-D goals band met, not a PASS), G11 Ross total (Caleb), G32 coach mode PD-26 (deferred behind blockers) |
| **Total** | **33** | Beta requires: every beta-required gate PASS (G26 may instead be WAIVED by Caleb), G09-share/G11/G32 waived as recorded. Recount lane D 2026-12-31: §7 previously still counted G09 BLOCKED after its row was waived (16/15/0/2); corrected to 15/15/0/3. No gate flipped to PASS. |

**Beta declaration rule:** beta may be declared only when every beta-required gate is PASS on the
**same named candidate head** (G26 PASS or WAIVED), with evidence linked per gate. Any other
combination ships, if at all, labelled **playtest build**. The immediate unblock order is
G00 (syntax fix → new head → green CI) and G01 (freeze), then Phase 1 spatial correctness;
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
