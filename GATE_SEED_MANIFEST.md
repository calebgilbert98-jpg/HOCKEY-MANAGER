# Gate seed manifest (G02 preregistration) — sealed 2026-12-31 AST, lane C

Status: **sealed manifest, G02 not yet PASS** (see "Open item" below).
No push. This file lives in the isolated `puck-v100-laneC` copy
(VERSION 0.26.99 tree copied from `puck-v97-merge`); it is a docs-only
patch. The gate ledger candidate is still v0.26.97 `91d1955e`; any
evidence run on the v99 tree is supporting evidence only and does not
flip a v97 gate row. If v99 (or later) becomes the candidate head,
G00's PASS is void until exact-head CI + release assets are recorded
for that head, per BETA_RELEASE_GATE.md §1.

## Held-out gate seeds (≥4, frozen before any tuning run on them)

| Slot | Seed ID | First permitted use |
|---|---:|---|
| H1 | 910001 | Candidate-head gate run (G09/G10/G12 balance seasons) |
| H2 | 910002 | Candidate-head gate run |
| H3 | 910003 | Candidate-head gate run |
| H4 | 910004 | Candidate-head gate run |
| H5 (reserve) | 910005 | Replacement only if an H1–H4 seed is burned |

Rules:
- These IDs must not be used for tuning, debugging, balance
  iteration, or exploratory runs. First use is the recorded
  candidate-head gate run.
- A seed that is run for any other purpose is burned: record it here,
  promote the reserve, and seal a new reserve in a new manifest
  version before further gate runs.
- Unused check at sealing (2026-12-31): `grep -rn "910001|910002|
  910003|910004|880001|770001"` over `puck-v97-merge` `*.py/*.md/
  *.json` returned no hits. (910005 checked the same way at sealing;
  see gate report for the exact command/output.)
- Seal = SHA-256 of this file recorded in
  `~/workspace/puck-v100-gate-report.md`. Any edit changes the hash
  and requires a new manifest version note here.

## Tuning / exploratory seeds — listed and excluded from gate use

Known-used, never held-out:
- PD-20 soak: 20261, 20262, 20263 (longevity/perf, v93-pinned harness).
- Paired confirm seeds named in gate ledger: 20261231, 20270101
  (stopped mid-run).
- Doc-named seeds in tree `*.md`: 1212, 2323, 4545, 20261224,
  20261225, 20261228, 20261229.
- Lane-C 2026-12-31 probe seeds (spatial/shootout/determinism probes
  in the v100 gate report): scripted-shootout seeds 0–499, full-game
  probe seeds and replay seeds as listed in that report. All burned
  for gate purposes by construction.

## Open item — why G02 is not PASS yet

The PD-18 four-seed balance run's seed IDs are not recorded in the
gate ledger, so the tuning-exclusion list above cannot yet be proven
exhaustive. G02 flips only when (a) PD-18 (and any other tuning-run)
seed IDs are recovered and added to the exclusion list, or the
integrator records that they cannot collide with 910001–910005, and
(b) this manifest is merged/linked from the gate ledger on the exact
candidate head. Thresholds themselves remain frozen as ledger v1;
no threshold change is proposed here (Caleb/Chris own those).
