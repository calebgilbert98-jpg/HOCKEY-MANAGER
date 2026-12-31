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
