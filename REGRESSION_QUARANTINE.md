# Regression quarantine list (PD-28)

One-command regression: `python run_regression.py --full`
(QA battery + full `tests/` suite; `--quick`/`--core` include the
pytest collection step). Collection must be clean:
`python -m pytest tests --collect-only -q` → RC 0.

Modules below skip **loudly** at module level via
`tests/_harness_guard.require_harness` because their `qa_*` harness
is not in this tree. They are not deleted, not silently ignored
(`-rs` lists them), and re-enable automatically when the harness is
restored. This list is guarded by
`tests/test_pd28_regression_command.py`: adding a quarantined
module without listing it here (or listing one that no longer
quarantines) fails the suite.

**Owner:** lead dev · **Review/expiry:** 2027-01-31 — by then each
harness is restored, the test is rewritten harness-free, or the
quarantine is re-approved by name in this file.

| Test module | Missing harness |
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

## Missing battery harnesses (PD-28, lane D 2026-12-31) — FAIL, not quarantine

`python run_regression.py --quick` on the v0.26.95 tree: **2/7 PASS**
(pytest-collect, 1,904 tests collected; bundle+syntax). The other
5 quick steps — and 14 of 20 steps overall — name `qa_*.py`
harnesses that are **not in this tree** (untracked in the dev
checkout, so a clean checkout cannot run them). These steps FAIL
loudly with the missing path named (`run_regression.py --list`
annotates `[MISSING: ...]`); they are never skipped and never
count as passes. Restoring/tracking the harnesses (or retiring
the steps by name) is required before G23 can pass — the
one command exists, a green clean-checkout run does not.

**Owner:** lead dev · **Review/expiry:** 2027-01-31 (same as above).

| Step | Missing harness |
|---|---|
| `ops-feel-a11y` | `qa_ops_feel_a11y.py` |
| `invariant` | `qa_invariant_checker.py` |
| `visualizer-engine` | `qa_visualizer_engine.py` |
| `viz-net-barrier` | `qa_visualizer_net_barrier.py` |
| `perf-regression` | `qa_perf_regression.py` |
| `beta-closure` | `qa_beta_closure/qa_beta_closure.py` |
| `lane-c-ui` | `qa_lane_c/qa_lane_c.py` |
| `save-mp-trust` | `qa_beta_closure/qa_lane_b_save_mp_trust.py` |
| `lane4-a11y-nowizard` | `qa_lane4_spectator_wizard_a11y.py` |
| `lane4-full-wizard` | `qa_lane4_spectator_wizard_a11y.py` |
| `error-hunt` | `qa_beta_closure/qa_error_hunt.py` |
| `invariant-cleanup` | `qa_invariant_cleanup.py` |
| `sim-wiring` | `qa_lane_c_sim_wiring.py` |
| `mp-snapshot-trust` | `qa_mp_snapshot_trust.py` |

This table is pinned by `tests/test_pd28_regression_command.py`:
a harness restored to the tree, or a newly missing one, fails
that guard until this list is updated — no silent drift either way.
