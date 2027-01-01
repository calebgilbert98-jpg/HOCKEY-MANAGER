# AUDIT EVIDENCE PACK — Puck Dynasty native (2026-12-25)

> **Historical.** Several rerun commands below name QA scripts that were
> never committed, so they no longer run. The scoring bands (2.35-2.85
> goals per team) predate the 3.02 target set on 2026-12-29; current bands
> are in `balance_validate.py`.

Response to the Chris audit team. The audit's verdict stands: **0 of
six areas pass as reported.** This pack does not dispute it. It
compiles, per area, the baseline band / seeds / n / distribution /
effect size / build identity that exists, labels carried and stale
evidence as such, and marks FAIL/OPEN wherever proof is missing.
No tuning was done in this lane; the prescription (measurement
harness + reconciled ledger + EHM bands + packaged native rerun
before more tuning) is the ranked plan at the end.

## Snapshot identity (compile time)

| Item | Value |
|---|---|
| Compiled | 2026-12-25 ~04:03 UTC |
| Tree | `~/workspace/HOCKEY-MANAGER-native-ui`, VERSION 0.26.43 |
| Git HEAD | `21f6fcaf1bf6fcb685b2e750e954f389155e5922`, **332 dirty files** — HEAD does not identify the measured tree |
| Beta3 package | `~/workspace/puck-dynasty-native-beta3-20261224.zip`, 44,854,024 bytes, mtime 2026-12-25 02:40 UTC |
| Beta3 SHA-256 | `1f2148c49992018137446cfd3b9f6a8b5e6885a68e5861c593bc85426619900e` (prefix `1f2148c4`, verified this lane) |
| Ledger snapshot | `NUMBERS_LEDGER.md` 42,922 bytes, mtime 2026-12-25 03:14 UTC, SHA-256 `615f526878eecbc7d5aed2a59808757235e731e6a0c3164095c63e1efefa82cf` — other lanes append to the ledger; this pack cites the snapshot above, later appends are not reflected |
| Harness | `qa_audit_harness.py` (new, this lane), output `qa_output/audit_harness.json` |
| GitHub | none; nothing pushed |

**Staleness warning that governs the whole pack:** the beta3 zip
(02:40 UTC) predates the generation-deflation, archetype-wiring and
gate lanes that landed in the tree afterwards (ledger sections
03:14 UTC, qa scripts to ~04:00 UTC). Almost every number below was
measured on a tree that is neither git HEAD nor the beta3 package.
Until the measurements are rerun on one packaged build, they are
evidence about *a* tree, not proof about *the* build. Area 6 is
therefore OPEN and gates the other five.

## Beta4 update (2026-12-25, integration pass)

VERSION 0.26.44. Beta4 package
`~/workspace/puck-dynasty-native-beta4-20261225.zip` -- SHA-256
stamped post-package at the end of this file in the tree copy
(a zip cannot contain its own hash; the in-zip copy of this
pack predates the stamp). Ledger at packaging: 83763 bytes,
SHA-256 `4b5d493d06132931390b55930dabf2d257a7e6b842efae0710c4d080fc1dcd11`.
Closure: BETA_CLOSURE_20261225.md (Q-gate A-F summary).

What changed since the snapshot above: question gates A-F +
blind/exploit + perf/data/onboarding + ops/feel/a11y landed
with paired/distribution evidence in the ledger; generation
deflation + re-anchor, archetype/differentiation wiring,
sim-truth coherence fixes, economy/exploit fixes, fresh-career
softlock fix. Beta4 integration reruns: core regression 13/13
after 2 harness fixes (ops 38/38, viz 51/51 CPU-timed; first
run 11/13, both fails root-caused in closure), gate harnesses
PASS as listed in closure (lane-E OOM-killed day 23/24 after
23 PASS/0 FAIL; full PASS earlier same day), save-audit now
51/51 (Area 1 atomic-write red reconciled by lane F), audit
harness soak snapshot 28/50 champion seasons, GPG in-band
8/24 mixed code.

Areas verdict unchanged in kind: 1 FAIL/OPEN (packaged-native
season-boundary rerun owed), 2 FAIL/OPEN (fresh-code 50/50
soak owed), 3/4 OPEN (evidence compiled, parity levels FAIL/
OPEN), 5 OPEN (ledger frozen per package from beta4; EHM
column still absent), 6 OPEN until beta4 zip rerun on clean
machine / Caleb PC. No area claimed PASS.

## Beta5 update (2026-12-25, soak-final integration)

VERSION 0.26.45. Beta5 package
`~/workspace/puck-dynasty-native-beta5-20261225.zip` -- SHA-256
stamped post-package at the end of this file in the tree copy.
Closure: BETA_CLOSURE_20261225.md (beta5). Core regression
rerun this pass: **13/13 PASS first run**.

Soak: **50/50 champion seasons complete** (5 seeds x 10y, all
final 2036-07-01; SOAK_50_50_20261225.md). This closes the
completion half of Area 2, not the purity half: seeds resumed
across code versions (mixed code), detail=quick lightweight
engine, user club Toronto in every seed. No new softlocks in
final resumes; October invariant errors 0 every seed from Oct
2032; dup ids 0 at every October snapshot; AHL max/team <=34
from Oct 2033; prospects max/team <=40 from Oct 2032; final
July-1 census invariant errors 0, warnings 121-160. Champions
24 distinct/50, repeats 5/45. Late-run lightweight GPG/team
2.76-2.79 (2032-35), SV% ~.911, PP 18.5-20.0%, OT ~19-21%.
Historical pooled invariant new errors 553, concentrated in
pre-fix years. Untested: 2036-07-02 advance past July-1 trough.

Area verdicts after beta5: 1 FAIL/OPEN (packaged-native
season-boundary rerun owed), 2 FAIL/OPEN narrowed (50/50 done,
fresh single-version soak owed), 3/4 OPEN (parity levels
FAIL/OPEN), 5 OPEN (EHM column still absent -- no measured EHM
baseline exists; NHL/s3 bands only), 6 OPEN until beta5 zip
rerun on clean machine / Caleb PC. No area claimed PASS.
Remaining non-proof items are taste/design calls (parity
targets, Art Ross, salary-as-signal, ironman, IA) and Caleb-PC
proof (install/DPI/visualizer feel/human battery/screen reader).

## One-command rerun

```
cd ~/workspace/HOCKEY-MANAGER-native-ui
python3 qa_audit_harness.py            # fast aggregate, ~3 s uncontended
python3 qa_audit_harness.py --live     # + live generation gates, save suites
python3 qa_audit_harness.py --strict   # exit 1 while any area FAIL/OPEN (currently exits 1)
```

The harness stamps build/package/ledger identity, reads the soak
checkpoints, `qa_balance_output/*.json` and
`qa_output/archetype_diff.json`, computes distributions and effect
sizes, and writes `qa_output/audit_harness.json`. Heavy reruns are
listed per area below with exact commands.

## Baseline bands (and the EHM gap)

Bands are `balance_validate.BANDS` — NHL/s3-anchored, **not EHM
measurements**. There is no measured EHM distribution baseline
anywhere in this tree; EHM comparison is qualitative only
(potential-band shape, visualizer form). The audit is right that
"EHM bands" do not exist yet as numbers. OPEN.

| Metric | Band | Anchor |
|---|---|---|
| GPG/team | 2.35–2.85 | s3 target 2.58 (NHL ~3.0–3.2) |
| SV% | .885–.920 | NHL ~.900 |
| Art Ross pts | 90–160 | NHL ~110–135 |
| 100-pt players | 0–20 | NHL ~5–12 |
| 1st / last / cutoff-16 pts | 95–135 / 42–85 / 80–108 | NHL ~108–122 / 55–68 / 90–98 |
| OT rate | .12–.35 | NHL ~.22–.26; parity gate 22% ±4pp, engine gap ≤3pp |
| PP% / SOG/team | 19–22 / 29–31 | NHL ~21 / ~29–30 (lane bands) |
| Generation 95+ / 90+ / 85+ (NHL rosters) | ≤8 / ≤12 / 30–60 | qa_generation_distribution baselines |
| Draft class cap85+ / cap80+ (of 336) | ≤12 / ≤30 | same |

---

## Area 1 — Save / season boundary: FAIL/OPEN (top audit item)

Evidence that exists, with provenance:

- **Checkpoints 30/30, season-boundary save/load match ×3**
  (2027/2028/2029-07-01), 3-year Toronto gate complete, champions
  Vancouver/Dallas/Florida — `~/workspace/pd-playtest-fixlane/FIXLANE_REPORT.md`
  (2026-12-24). **CARRIED**: measured in the playtest-fixlane
  snapshot tree, not in native-ui and not in the beta3 package.
  Restarts/OOM/resume are logged in that report; invariant errors
  were still live in that gate (ahl_over_hard 109d,
  duplicate_player 111d, active_roster_over 11d, under_floor 15d,
  cap_over 3d; dress_short_uncoverable improved 596/676 → 26/860
  error-days, still live transient).
- Save/MP trust suite `qa_beta_closure/qa_lane_b_save_mp_trust.py`:
  **45/45 PASS rerun this lane** (current tree, 2026-12-25).
- **Current-tree reds found this lane (not in the ledger):**
  - `qa_save_audit.py`: **48 passed, 2 failed** — "atomic write
    failure raises" and "failed atomic write leaves previous file
    intact". The PDSS encoder now sanitizes a lambda to None
    instead of raising, so the fail-loud contract the test asserts
    no longer holds. Either the encoder must fail loud or the test
    must be rewritten to the new contract — unreconciled = FAIL.
  - `qa_sp_checkpoints.py`: 1 FAIL (same atomic-save contract),
    then **crashes** in `wiring_checks` —
    `FileNotFoundError: enhanced_launcher.py` (module does not
    exist in native tree; the suite was carried without updating
    its wiring assertions). The checkpoint suite therefore does
    not complete on the current tree.
- Soak saves: monthly checkpoint saves succeed across all five
  seeds (latest per seed 10.7–13.1 MB, `ok: True`), but save wall
  time under 5-process contention is 40–106 s — no clean-machine
  save-time distribution exists.

Verdict: the strongest save evidence is carried from another tree;
two current-tree suites fail/crash on an unreconciled contract.
FAIL/OPEN until: atomic-write contract decided + suites green,
season-boundary ×3 rerun in native on the packaged build.

Rerun:
```
python3 qa_save_audit.py
python3 qa_sp_checkpoints.py
python3 qa_beta_closure/qa_lane_b_save_mp_trust.py
python3 qa_audit_harness.py --live
```

## Area 2 — Roster legality + long-run soak: FAIL/OPEN (top audit item)

### Soak actuals at snapshot: 26/50 champion seasons

Harness `qa_soak_native_longrun.py`, seeds 101/202/303/404/505,
detail=quick (lightweight engine, **not** GameSim), checkpoints
`qa_output/soak_native_seed{101,202,303,404,505}c.json`.

| Seed | Champions | Final date | Days | Errors / stuck |
|---|---|---|---|---|
| 101 | 6 | 2032-09-01 | 4,651 | date stuck 2030-07-01 ×31 (salary_floor blocker, since fixed); stuck_events 36 |
| 202 | 5 | 2031-10-01 | 3,830 | date stuck 2029-07-01 ×31; stuck 36 |
| 303 | 4 | 2031-02-01 | 2,915 | none; stuck 4 |
| 404 | 7 | 2033-08-01 | 7,510 | date stuck 2031-07-01 ×31; stuck 38 |
| 505 | 4 | 2031-01-01 | 2,915 | none; stuck 4 |

26/50 is not 50/50, and the running processes loaded code at
different resume times, so the pooled seasons **mix code versions**
(pre/post S2 bounds, pool promotion, lightweight recenter). They
cannot be pooled as one distribution — which is visible in the
numbers:

Full regular seasons (games ≥1300), n=22 seed-seasons,
`season_agg` true aggregates (not the biased leaders table):

- GPG/team: mean **2.237**, sd 0.287, min 1.835, p50 2.281,
  max 2.845; **in band (2.35–2.85) only 6/22**.
- SV%: mean .9267, sd .0092, range .9084–.9392 (band top .920 —
  most seasons above).
- PP%: mean 19.88, sd 1.06, range 18.3–22.0. OT%: mean 25.3,
  sd 2.6, range 21.1–29.7.
- Per-seed trajectory is decline-then-jump, e.g. seed404
  2.123 → 1.927 → 1.854 → 1.835 → **2.650**; seed101
  2.424 → 2.282 → 2.096 → 1.892 → **2.683**. The jump is the
  resume/recenter code change, not organic recovery. The audit's
  "long-run reds in ~40% of soaks" understates this snapshot:
  16/22 full seasons are below the GPG band, on mixed code.

### Roster legality census (latest monthly census per seed)

Raw `roster_min/max` is `len(roster)` including IR/fillers; the
legal count is `roster_limits` active count (23-man max,
IR/filler-exempt; 50-SPC advisory only, `DESIGN_roster_limits.md`).
Legality therefore reads off invariant codes, not raw length —
raw max 29–30 in-season is not by itself a 23-man violation, and
nobody should quote it as one in either direction.

| Seed (date) | roster raw min–max | user roster | AHL min/med/max | user AHL | prospects max/total | SPC max/med | dup ids | inv errors | inv warnings |
|---|---|---|---|---|---|---|---|---|---|
| 101 (2032-09-01) | 20–24 | 22 | 1/21/31 | 1 | 40/827 | 46/40 | 0 | **1 (cap_over)** | 36 |
| 202 (2031-10-01) | 20–29 | 29 | 3/16/23 | 3 | 38/875 | 49/37 | 0 | 0 | 17 |
| 303 (2031-02-01) | 20–29 | 29 | 12/19/31 | 12 | 40/734 | 50/38 | 0 | 0 | 19 |
| 404 (2033-08-01) | 20–24 | 22 | 0/22/32 | 0 | 34/760 | 48/38 | 0 | 0 | 32 |
| 505 (2031-01-01) | 20–30 | 30 | 8/18/29 | 8 | 40/806 | 49/39 | 0 | 0 | 22 |

Invariant error-code totals summed over all monthly censuses in
the five checkpoints: ahl_over_hard 38, duplicate_player 41,
cap_over 19, dress_short_uncoverable 5, under_floor 1 (census-
snapshot counts, not error-days). Latest-census warnings are
dominated by lineup_unavailable / lineup_not_on_roster /
cap_over_raw_relief / ahl_over_soft. AHL tails remain bad
(min 0–3 on three seeds; user AHL 0–1 on 101/404), prospects sit
at the 40 cap on three seeds, total players 3,513–3,670, RSS peak
1.50–1.70 GB/process.

Verdict: legality is *mostly* enforced at census snapshots on
current code (4/5 seeds zero invariant errors, dup ids 0), but
cap_over still fires, AHL/user-farm tails are unhealthy, and none
of it is a fresh-code 50/50 soak. FAIL/OPEN.

Rerun / resume:
```
python3 qa_soak_native_longrun.py --seed N --years 10 --out qa_output/soak_native_seedNc.json --resume
python3 qa_invariant_checker.py
python3 qa_invariant_cleanup.py
python3 qa_s2_longrun.py
```

## Area 3 — Generation / archetype: OPEN (was unauditable as reported)

The audit was right about the original reporting. The ledger now
states baselines, seeds, n and distributions; effect sizes below
are computed by the harness from those counts.

### Generation before/after (ledger, qa_generation_distribution.py)

Before (FAIL): fresh NHL rosters seeds 101/202/303 (3×736):
95+ 7–8, 90+ 34–41 (all forwards; D 0, G 0), 85+ 216–223,
median 77–78, max 98. Draft class Normal 336, seeds 1–10:
true-cap 90+ mean 1.7, cap85+ 28.9, cap80+ 74.4.

After (same harness): fresh seeds 101–505 (5×736): 95+ 0–1,
90+ 7–9 (F4–6/D2/G0–1), 85+ 35–40, 80+ 208–224, median 73–74,
p90 83–84, max 93–97. Draft Normal seeds 1–20 (20×336):
cap90+ mean 1.0 sd0.8, cap85+ 7.5 sd2.2, cap80+ 25.6 sd4.4.
Euro FA seeds 1–40: 85+ 0, 80+ 2, max 84.

| Pool | Before | After | Δ | Ratio |
|---|---|---|---|---|
| NHL 95+ | 7–8 | 0–1 | −7.0 | 0.07 |
| NHL 90+ | 34–41 | 7–9 | −29.5 | 0.21 |
| NHL 85+ | 216–223 | 35–40 | −182 | 0.17 |
| Draft cap85+ mean | 28.9 | 7.5 | −21.4 | 0.26 |
| Draft cap80+ mean | 74.4 | 25.6 | −48.8 | 0.34 |

Live spot-check this lane: `draft --seeds 1..20 --check` PASS,
`fresh --seeds 101 --check` PASS (current tree).

Open knock-on (ledger, not hidden): sim/trade/AI thresholds
calibrated to the old curve (talent centre ~81.8, star tiers
90/92) now sit ~5 ovr high relative to generated ratings. Scoring
anchors and star deployment need a re-anchor on fresh-code
leagues before any beta number is quoted; fresh multi-year soak
owed. No EHM generation baseline exists.

### Archetype paired effect sizes (qa_archetype_differentiation.py)

Paired identical-attributes trials, only the archetype label
swapped; decision n=4,000/arch, seed 42; raw
`qa_output/archetype_diff.json`. Cohen's h computed by harness.

| Contrast | A | B | Δpp | Cohen h |
|---|---|---|---|---|
| Shooter share Sniper vs Playmaker | .251 | .183 | +6.8 | 0.165 |
| Quick SHOT% Sniper vs Playmaker | 52.1 | 34.8 | +17.3 | 0.351 |
| Quick PASS% Playmaker vs Sniper | 51.6 | 34.0 | +17.6 | 0.358 |
| Crease shot% Power Forward vs Sniper | 17.9 | 6.2 | +11.7 | 0.370 |
| Dump-in% Grinder vs Playmaker | 38.2 | 19.7 | +18.5 | 0.413 |
| Hit-choice share PF vs Sniper | .321 | .149 | +17.2 | 0.412 |
| Block-choice share DFD vs OFD | .251 | .132 | +11.9 | 0.306 |

Also ledger-measured: mean shot distance PF 22.5 vs Playmaker
27.1 ft; xG-proxy/shot .488 vs .407; goalie rebound shift
Athletic +.132 vs Butterfly +.054; visualizer net-front presence
1.0 (PF/Grinder/Enforcer) vs 0 (Sniper), pinch depth OFD x45.1
vs DFD 26.3, goalie depth Athletic 4.07 vs Butterfly 2.81 ft.
Paired games are small-n directional only (GameSim n=6/arch:
attempts Sniper 6.0 vs Playmaker 4.8 vs Enforcer 3.3; quick
n=12/arch). League-level scoring impact unmeasured until
fresh-code soak. OPEN.

Rerun:
```
python3 qa_generation_distribution.py fresh --seeds 101,202,303,404,505 --check
python3 qa_generation_distribution.py draft --seeds 1..20 --check
python3 qa_generation_distribution.py euro --seeds 1..40 --check
python3 qa_archetype_differentiation.py --mode all --n 8
```

## Area 4 — Parity / scoring distribution: FAIL/OPEN (parity flipped, distribution-free — both addressed, neither closed)

All tables: seed 20261224, generated Small league, native tree,
raw JSON in `qa_balance_output/`. All predate generation
deflation + archetype wiring, so levels will move on rerun.

### OT parity (paired, n=600/engine)

AdvGS OT 22.83% (137/600, SE 1.71pp), GPG/team 3.390 sd2.18;
GameSim OT 21.17% (127/600, SE 1.67pp), GPG/team 3.141 sd1.75;
gap **1.66pp PASS** (≤3pp, both within 22±4). Margin/total
distributions in `qa_balance_output/ot.json`. Note the level gap
hiding inside the OT pass: AdvGS scores +0.25 GPG/team over
GameSim on identical matchups.

### Factor parity (paired CRN, n=384/cell, lightweight vs AdvGS)

| Cell | gap_home | gap_away | tol | verdict |
|---|---|---|---|---|
| talent+8 | 0.119 | 0.010 | 0.25 | PASS |
| weak_goalie | 0.198 | 0.094 | 0.10 | **FAIL** (home) |
| elite_goalie | 0.010 | 0.047 | 0.10 | PASS |
| toxic | 0.068 | 0.011 | 0.10 | PASS |
| trap | 0.089 | 0.148 | 0.25 | PASS |
| rush | 0.104 | 0.047 | 0.25 | PASS |

5/6 cells pass. Weak-goalie follow-up: lightweight n=1024
d_home +1.590 (SE .044) vs GameSim n=192 +0.807 (SE .191) →
tuned (slope 0.029→0.017) → lightweight +0.986 (SE .036), gap vs
GameSim 0.179 (SE_gap ~.19, PASS-ish), vs legacy AdvGS 0.407
**FAIL** (accepted in ledger on the grounds AdvGS is not the
production engine — an auditor is entitled to reject that
acceptance; it is recorded, not resolved).

### Levels by engine (the "flipped" parity)

| Path | n | GPG/team | SV% | PP% | OT% | SOG/team |
|---|---|---|---|---|---|---|
| Lightweight fresh | 480 tm-g | 2.82 | — | — | — | — |
| Lightweight season (production form) | 8×1312 g | 2.623 (2.573–2.666) | .9130 | 21.55 | 23.5 | — |
| GameSim fresh (slider 100%) | 128 g/rate | 3.320 sd1.87 | — | 21.5 | 24.2 | 33.9 |
| GameSim partial season, anchor 0.76, pooled iter3+confirm | 4×164 g | 2.644 | .917 | 20.3 | 22.3 | 30.7 |
| GameSim watched (high-fidelity) | 2×64 g | 2.520 | .923 | 19.8 | 19.5 | 31.2 |
| AdvGS fresh | 600 g | 3.390 | — | — | 22.83 | — |
| Soak lightweight long-run (mixed code) | 22 seasons | 2.237 sd0.287 | .9267 | 19.88 | 25.3 | ~30.4 |

Watched games score ~0.12–0.27 GPG/team below bulk on the same
engine; fresh-roster levels sit ~0.2–0.7 above season levels
depending on engine. Which number a player experiences depends
on path (watched/bulk/quick/soak) — that spread is the parity
problem, and no single "GPG" claim survives it. Art Ross
concentration: lightweight season 129.9 (123–140) PASS band;
GameSim leader pace ~160–168 at every anchor/iteration vs band
top 160 / NHL 110–135 — concentration, not level, unresolved.
Slider: monotonic 70→140% = 2.477→4.344 GPG/team (ratio 1.754,
n=128/rate), but 100% fresh level FAILs the season band and
season-level slider response is unproven. Leakage (n=713, seed
20261224): displayed-vs-true r .635/.803/.897/.969 by JPA band,
AI-value partial r −.06…−.11 (no positive leakage), salary
partial r .51–.66 (public talent channel; design call open).

Rerun:
```
python3 qa_balance_proof.py factor --n 384
python3 qa_balance_proof.py ot --n 600
python3 qa_balance_proof.py slider --n 128
python3 qa_balance_proof.py season --seasons 8
python3 qa_balance_proof.py leakage
python3 qa_event_season.py --seasons 2 --workers 2 --tag rerun
python3 qa_lightweight_recenter.py
```

## Area 5 — Reconciled ledger: OPEN

`NUMBERS_LEDGER.md` is the closest thing to a reconciled ledger
(metric/path/tree/n/distribution/date; carried numbers labelled).
Gaps an auditor will still find: (a) it is a moving file appended
by concurrent lanes — this pack snapshots it at the SHA above;
(b) superseded sections remain in-file and must be read with
their supersession notes; (c) the two current-tree save-suite
reds in Area 1 are not in it; (d) no EHM baseline column exists
because no EHM baseline was measured; (e) Caleb-PC numbers:
none, anywhere. OPEN until the ledger is frozen per package and
each row names the package SHA it was measured on.

## Area 6 — Packaged native rerun: OPEN

Beta3 zip SHA-256 `1f2148c4…9900e` (full above) packages a tree
from before the generation/archetype/gate lanes. No audit
measurement has been rerun from the packaged build, on a clean
machine, or on Caleb's PC (install/DPI/smoothness/human battery:
none measured, headless VM only). Per the audit prescription,
this rerun comes **before** more tuning. OPEN.

---

## Ranked: addressed vs open

Addressed by this pack / harness (evidence compiled, not areas passed):

1. Measurement harness exists: `qa_audit_harness.py`, one command,
   seeds/n/distributions/effect sizes, `--strict` exit code,
   build+package+ledger identity stamped.
2. Generation and archetype are now auditable as reported:
   baselines, seeds, n, before/after counts, paired effect sizes
   (Cohen h 0.17–0.41) in one place.
3. Parity tables compiled with the level spread across
   watched/bulk/quick/soak paths stated, weak-goalie FAIL kept
   visible instead of averaged away.
4. Soak actuals stated as a distribution (26/50, GPG in-band
   6/22, mixed-code warning) and roster legality census with the
   raw-vs-legal count distinction.
5. Ledger snapshot pinned by SHA-256 + date; beta3 package SHA
   verified (`1f2148c4…`).

Open, ranked (audit order):

1. **Save/season-boundary on packaged native** — reconcile atomic-
   write contract (qa_save_audit 48/50, qa_sp_checkpoints crash),
   rerun checkpoints + boundary ×3 in native, not carried.
2. **Roster legality + fresh-code long-run** — 50/50 soak on one
   code version (generation+archetype+pool+recenter), cap_over and
   AHL-tail census to zero/healthy, GPG distribution in band.
3. **Packaged native rerun** — freeze tree, package, rerun harness
   + heavy suites from the package; record SHA in ledger rows.
4. **EHM baseline bands** — measure or explicitly drop the EHM
   claim; NHL/s3 bands are what exist today.
5. **Parity rerun post-deflation** — factor/OT/slider/season/
   leakage + watched-vs-bulk on fresh-code leagues; Art Ross
   concentration and salary-channel design calls.
6. **Generation/archetype knock-ons** — re-anchor thresholds
   calibrated to the old rating curve; league-level archetype
   scoring impact from the fresh soak.
7. **Caleb-PC proof** — install, DPI 125/150/200%, visualizer
   smoothness, human click battery. Headless numbers are not a
   substitute.

No area is claimed PASS. `--strict` will keep exiting 1 until
they are.

## Beta4 package stamp (post-package, tree copy only)

puck-dynasty-native-beta4-20261225.zip: 839 files, 41580402 bytes,
SHA-256 `1e3d4a98cfe8716c901c4c67e87c1bbb93d32b6a96db47e47c9fe4c34bf7c994`,
testzip None, VERSION 0.26.44. Excludes archive/, qa_output/,
saves/, __pycache__, .git, logs/ (+ telemetry/screenshot bulk).

## Beta5 package stamp (post-package, tree copy only)

puck-dynasty-native-beta5-20261225.zip: 865 files, 44096835 bytes,
SHA-256 `a39690cb52fd08be4c50c5aacfd8832c7b9b0562fc58899000d451b62520e7d3`,
testzip None, VERSION 0.26.45. Excludes archive/, qa_output/,
saves/, __pycache__, .git, logs/ (+ telemetry/screenshot bulk).


## Beta10 update (2026-12-26, ranked-list integration)

VERSION 0.26.50. Closure: BETA10_RANKED_20261226.md;
evidence qa_beta10_laneA-D/REPORT.md. Chris's Muse parallel
held lanes incorporated: beta9 not re-grade-ready on prior
pack; minimum viable pack + universal manifest defined;
blind onboarding protocol ready unrun; EHM baseline feasible
as distributions under frozen config, pilot first (standard
~35-75h manual); salary perceived-value R2 .50-.70 + AI prior
<=10-20% decaying, ironman bounded +4-8 GP/82 w/ catastrophic
floor. Decisions flagged, none taken.

New evidence: stats refresh CPU ->8-13ms content-identical;
watched/bulk paired n=256/path 2.824/2.695 GPG/team after HF
mechanism fixes (residual +0.13 ~1se OPEN); Art Ross discrepancy
decomposed + lightweight assist bug fixed; soak 12 seed-seasons
beta9 snapshot 0 error-days/3,768 census days, warnings persist,
5-10y OPEN; salary priced off truth partial r .35-.74;
ironman full-84 1.99/team; roster pipeline tests 30/30.
No area claimed PASS; measured EHM column still absent.

## Beta11 update (2026-12-26, lane E: EHM pilot + audit pack)

Docs only; no game code, no GitHub, nothing sent (parent sends).
Evidence: qa_beta11_laneE/REPORT.md. Chris's held-lane definition
of the minimum viable pack / universal manifest is not in this
tree (BETA10_RANKED item 8 summarizes it in one line); the
definition below is a reconstruction from this pack's six areas,
labelled as such, for Chris's Muse to correct — not a quote of
the verdict. The verdict itself stands: beta9 was not
re-grade-ready on the prior pack, and nothing in beta10/beta11
docs changes any area verdict. **No area is claimed PASS.**

### Minimum viable pack (reconstructed definition)

The smallest pack an auditor can re-grade from without trusting
prose: (1) package identity stamp (below); (2) one verdict table
— six areas, PASS/FAIL/OPEN, one line of why each; (3) universal
manifest (below) with one row per claim; (4) raw-artifact index:
every manifest row points at a file in the package (lane REPORT,
JSON, log) with its SHA-256; (5) rerun commands per area, exact,
copy-pasteable; (6) known FAIL/OPEN list, including taste calls
and Caleb-PC proof, stated before the evidence, not after it.
Anything not in the manifest is not claimed.

### Universal manifest (reconstructed schema)

One row per measured claim, all fields mandatory, blank = OPEN:

| Field | Meaning |
|---|---|
| claim_id / area | stable id; one of the six areas |
| metric | exact definition incl. path (watched/bulk/quick/soak) |
| build | VERSION + package zip SHA-256 it was measured on |
| tree state | clean/dirty + snapshot id if not the package |
| config | league, sliders, detail level, human club |
| seeds / n | every seed; n in seasons/games/players as fits |
| command | exact rerun command |
| raw artifact | path in package + SHA-256 |
| baseline | band + anchor type: NHL-proxy / EHM-measured / none |
| distribution | mean, sd, range (quantiles where n allows) |
| effect size | vs baseline or paired contrast, with SE |
| verdict | PASS / FAIL / OPEN for this claim only |
| supersedes | claim_id this replaces, if any |
| date | measurement date |

### Manifest checklist status (beta11, honest)

| Requirement | Status |
|---|---|
| Package identity stamp per beta | PARTIAL — beta3/4/5 stamped in-pack; beta10 stamped below (this lane); beta6-9 stamps live in ledger/closure docs, not consolidated here |
| Six-area verdict table | PRESENT in prose (Areas 1-6 + beta updates); not yet a single table |
| Universal manifest as one artifact | **OPEN** — evidence spread across NUMBERS_LEDGER.md, lane REPORTs, pack prose; no single manifest file/rows with all fields |
| Raw-artifact index with hashes | **OPEN** — artifacts named, hashes mostly absent (ledger + beta3 zip excepted) |
| Rerun commands per area | PARTIAL — Areas 1/3/4 and harness listed; soak/parity heavy reruns scattered |
| Known FAIL/OPEN up front | PARTIAL — ranked open list exists mid-pack; not front-loaded |
| Measured-EHM baseline column | **FAIL/OPEN** — no EHM outcome data exists; workspace zip is config/docs only, database.db not sent; NHL/s3 bands are proxy, not EHM. Pilot protocol ready (qa_beta11_laneE/REPORT.md §2: 3 careers x 3 seasons, frozen config, aggregates-only CSV, gate to 50-season standard); not run, not blocking |
| Packaged-build rerun | **OPEN** — no measurement rerun from a packaged zip on a clean machine |
| Caleb-PC proof | **OPEN** — install/DPI/smoothness/human battery: none measured |

### Beta10 package stamp (measured beta11 lane E)

puck-dynasty-native-beta10-20261226.zip: 796 files, 44024133
bytes, SHA-256
`7e35811652646b5a1a4b47e6a1ba4025ac0b037897526961349c2d94000a7ff8`,
testzip None. VERSION inside zip not re-verified this lane;
tree VERSION 0.26.50. In-zip copy of this pack predates this
section and the stamp.

Area verdicts unchanged: 1 FAIL/OPEN, 2 FAIL/OPEN, 3 OPEN,
4 FAIL/OPEN, 5 OPEN (EHM column absent, manifest not universal),
6 OPEN. No area claimed PASS; `--strict` still exits 1.

### Beta11 package stamp (integration, post-package)

puck-dynasty-native-beta11-20261226.zip: 1025 files, 61976713
bytes, SHA-256
`5334170ab6a4a95c3cf25c477fbd730b4e8a3b686615acfdda3d2c320038b14a`,
testzip None, VERSION 0.26.51 verified inside zip. Closure:
BETA11_CLOSURE_20261226.md (taste calls, tester-defect status,
honest fails). Measured-EHM column remains FAIL/OPEN; no area
claimed PASS. In-zip copy of this pack predates this stamp.
