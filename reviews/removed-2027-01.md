# Removed or moved, January 2027

The 58 cleanup rows of `quick-fix-queue.md`, approved by Caleb on 2027-01-01. Everything can be
restored: `git checkout fcff77f0cfe06f67ba195ff852695565bcc3dd13 -- <path>` brings back a file as it was before the first batch.

| Row | What | Where it went |
|---|---|---|
| 377 | `playthrough_harness_B/` | deleted, stale copy of harness A |
| 422 | `validate_scoring_season.py` | deleted, copy in `archive/legacy_tk_2026-12-29/` |
| 575 | `fix_launcher_notebook_issues.ipynb` | deleted |
| 887 | `playtest_driver.py` | deleted |
| 892 | 36 guides from `docs/` | `archive/docs_2026-09/`, listed in `docs/HISTORY.md`; `FEEDBACK_TRIAGE.md` stays, testers use it |
| 1036 | `r10_acceptance_probe.py` | deleted |
| 1050 | `installer.nsi` | deleted; `packaging/installer.iss` is the installer |
| 1072 | `r10_acceptance_results.json`, `qa_pd091011/verdict.json` | deleted; `PD26_PILOT_20261230.json` moved to `archive/docs_2026-12/` |
| 1074 | `settings.json`, `launcher_settings.json` | untracked; defaults are in `settings_store.py` |
| 1078 | dated reports in the root | `archive/docs_2026-12/`; `BETA_RELEASE_GATE.md` stays, testers use it |
| 1198 | `qa_ui_repairs/` | deleted, copies in `archive/legacy_tk_2026-12-29/` |
