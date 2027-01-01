# Beta gate redefined — Caleb authorized 2026-12-28

> Superseded by `BETA_RELEASE_GATE.md` (ledger v1, 2026-12-30), which brought
> the human gates G25, G28 and G29 back. Kept as the record of this decision.

Caleb: "Get rid of the human requirements. Make the gate pass just good enough without human intervention"

## Old gate (superseded blockers)
Automated bands/parity/fog/soak/footage + Caleb PC test + Chris blind first look + human footage verdict + measured EHM manual baseline. Human items starved indefinitely; gate could only fail.

## New gate (automated evidence only)
Removed as blockers: Caleb PC, Chris blind, human footage verdict, EHM manual baseline. (Still welcome later, not blocking.)
Retained, pre-registered good-enough bands, multivariate per-set neighbours, held-out seeds, ship-nothing on missed bars:
- Spatial/bulk distributions in/near NHL bands per set (GPG, SOG, entries, ctrl, NZ, FO, PP, offside, icing, A/G) — good-enough = documented bands in lane preregs, not silent goalpost moves; any band change vs old gate named in closure.
- Engine parity per-set within prereg tolerances.
- Fog label-swap/isolation, grade monotonic, draft, planner/dev cohort guards green in tests/CI.
- Save/load, bundle closure, autosave, degraded-surface guards green.
- RSS slope measured (plateau or bounded growth disclosed), advance CPU fingerprint-identical.
- Automated real-cursor footage captured + defects named (tester automated, no human verdict required).
- Package local zip testzip OK, version census consistent, telemetry/saves excluded. No push/upload without Caleb.
Gate verdict reported under new gate, with old-gate blockers listed as non-blocking residuals honestly.

## Chris's Muse guard
Automated gate can prove parity/fog/soak/RSS/footage metrics; cannot prove legibility/fun/PC smoothness. Verdict named "automated pass" (not beta-ready human-proven), residual risks registry in closure: legibility, fun, Caleb-PC smoothness, Chris blind, EHM baseline — non-blocking, disclosed.
