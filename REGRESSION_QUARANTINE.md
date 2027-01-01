# Regression quarantine list (PD-28)

One-command regression: `python run_regression.py --full`
(QA battery + full `tests/` suite; `--quick`/`--core` include the
pytest collection step). Collection must be clean:
`python -m pytest tests --collect-only -q` → RC 0.

**Status 2027-01-01: no file is quarantined as a whole, but
26 single tests are** (section "Quarantined tests" below).
Every harness in the next table was restored from the dev checkout into the
tree, audited against current modules, and runs green headless
(offscreen). The `tests/_harness_guard.require_harness` calls stay
as a tripwire: if a harness is deleted again, its module skips
**loudly** at module level (visible via `-rs`), never silently,
and this list is guarded by
`tests/test_pd28_regression_command.py` — adding a guarded module
without listing it here (or listing one that no longer guards)
fails the suite.

**Owner:** lead dev · **Review/expiry:** 2027-01-31 — by then each
harness is restored, the test is rewritten harness-free, or the
quarantine is re-approved by name in this file. (Restored
2026-12-31; review now only re-checks the tripwire list.)

| Test module | Harness (restored 2026-12-31) |
|---|---|
| `tests/test_beta17_laneB.py` | `qa_beta17_laneB/harvest.py` |
| `tests/test_promptpack_laneA3.py` | `qa_promptpack_laneB/harness.py` |
| `tests/test_promptpack_laneA4.py` | `qa_promptpack_laneB/harness.py` |
| `tests/test_sim_truth_coherence.py` | `qa_sim_truth.py` (+ `qa_balance_proof.py`) |
| `tests/test_struct9_laneA_at_alone.py` | `qa_struct9_laneA/evaluate.py` |
| `tests/test_struct10_laneA_feedonly.py` | `qa_struct10_laneA/evaluate.py` |
| `tests/test_struct11_laneA_feedshoot.py` | `qa_struct11_laneA/evaluate.py` |

Runtime skips that are **not** quarantine (environment/data
dependent, visible via `-rs`): real-PySide6-required tests when Qt
is absent, `test_hub_widgets_data.py` Boston-save test when that
save is not present. On a lockfile install (PySide6 present) these
run, except the Boston-save one.

## Battery harnesses (PD-28 restore, 2026-12-31) — restored, FAIL not quarantine

Previously 14 of 20 battery steps named `qa_*.py` harnesses absent
from the tree (untracked in the dev checkout), so a clean checkout
failed those steps. All 13 distinct harnesses (14 steps; lane4 runs
twice) are now in the tree:

`qa_ops_feel_a11y.py`, `qa_invariant_checker.py`,
`qa_visualizer_engine.py`, `qa_visualizer_net_barrier.py`,
`qa_perf_regression.py`, `qa_beta_closure/qa_beta_closure.py`,
`qa_lane_c/qa_lane_c.py`,
`qa_beta_closure/qa_lane_b_save_mp_trust.py`,
`qa_lane4_spectator_wizard_a11y.py`,
`qa_beta_closure/qa_error_hunt.py`, `qa_invariant_cleanup.py`,
`qa_lane_c_sim_wiring.py`, `qa_mp_snapshot_trust.py`.

A missing harness is still a loud FAIL with the path named
(`run_regression.py --list` annotates `[MISSING: ...]`); steps are
never skipped and never count as passes — FAIL, not quarantine.
`tests/test_pd28_regression_command.py` pins the missing set
against this file: a newly missing harness fails that guard until
this list is updated — no silent drift either way. There is
currently no missing-harness table because the missing set is
empty.

Retired by name (not restored, not steps):
`qa_rink_geometry.py` — imports the Tk `rink_renderer`, which does
not exist in the native tree; native rink geometry is covered by
`qa_visualizer_engine.py` / `qa_visualizer_net_barrier.py`.
Soaks (`qa_soak_native_longrun.py`) and balance proofs
(`qa_balance_proof.py`, restored as a test harness above) stay out
of the battery tiers by design — hours-long / tuning questions,
run under their own supervision.

## Quarantined tests

`tests/quarantine.py` names 26 tests that cannot pass on any checkout,
because they read a QA harness, report or film that was never
committed. Each is reported as skipped with its reason; the file is the
list that counts. **Owner:** idris · **Review/expiry:** 2027-01-31:
commit the missing file, or remove the test.

| Test file | Tests |
|---|---|
| `test_fresh_fix2_laneD_planner_horizon` | 1 |
| `test_gate_lane_a_world` | 1 |
| `test_struct10_laneD_footage_packaging` | 6 |
| `test_struct11_laneD_footage_packaging` | 6 |
| `test_struct3_laneA_coarsening_dt` | 1 |
| `test_struct4_laneA_sub_events` | 1 |
| `test_struct5_laneA_regroup` | 2 |
| `test_struct6_laneC_perf_rss` | 1 |
| `test_struct7_laneC_perf_rss` | 1 |
| `test_struct8_laneC_perf_rss` | 1 |
| `test_struct8_laneD_packaging_blind` | 2 |
| `test_struct9_laneC_perf_rss` | 1 |
| `test_struct9_laneD_footage_packaging_blind` | 2 |
