"""Tests that cannot pass on any checkout of this repo, with the reason.

Quarantined is not fixed: each is reported as skipped with its reason,
and pytest prints the count. Remove an entry when its cause is gone.
Never add a test here because the game fails it.
"""
_HARNESS = ("needs a QA harness, report or film that was never committed "
            "({}). Owner: idris; restore it or delete the test by 2027-01-31")
_CI = ("asserts that CI runs this one suite; CI runs two suites in total. "
       "The gap itself stays red in test_struct3_laneD_architecture::"
       "TestCiRunsGuards. Owner: Claude A, by 2027-01-31")

QUARANTINE = {}


def _add(path, reason, *names):
    for name in names:
        QUARANTINE[f"tests/{path}.py::{name}"] = reason


_add("test_fresh_fix2_laneD_planner_horizon",
     _HARNESS.format("qa_fresh_fix2_laneD/soak.py"),
     "test_soak_harness_census_contract")
_add("test_gate_lane_a_world", _HARNESS.format("qa_bust_cohort.py"),
     "test_elite_development_reaches_near_cap")
_conf = _HARNESS.format("qa_fresh_fix2_laneA/conformance_harness.py")
_add("test_struct3_laneA_coarsening_dt", _conf,
     "test_bulk_short_run_entry_floor")
_add("test_struct4_laneA_sub_events", _conf,
     "test_bulk_sub_event_entries_floor_and_dwell_conservation")
_add("test_struct5_laneA_regroup", _conf, "test_regroup_off_exact_replay",
     "test_shipped_regroup_fixture_floors_and_reconciliation")
_rss = _HARNESS.format("qa_struct6_laneC/rss_slope6.py")
_add("test_struct6_laneC_perf_rss", _rss,
     "test_rss_slope_script_resumable_workspace_checkpoints")
for _n in (7, 8, 9):
    _add(f"test_struct{_n}_laneC_perf_rss", _rss,
         "test_rss_arm_resumability_contract")
_add("test_struct8_laneD_packaging_blind",
     _HARNESS.format("qa_struct8_laneD/"),
     "TestVersionConsistencyPass8::test_all_four_version_sources_agree",
     "TestManifestExclusions::"
     "test_census_excludes_runtime_and_includes_required")
_add("test_struct9_laneD_footage_packaging_blind",
     _HARNESS.format("qa_struct9_laneD/"),
     "TestBeta29PackagingPrep::test_all_four_version_sources_agree",
     "TestBeta29PackagingPrep::"
     "test_census_excludes_runtime_and_includes_required")
_add("test_struct10_laneD_footage_packaging",
     _HARNESS.format("qa_struct10_laneD/"),
     "TestPreregAndReportHonesty::test_footage_artifacts_present",
     "TestPreregAndReportHonesty::test_prereg_predates_and_freezes_criteria",
     "TestPreregAndReportHonesty::test_report_names_pass_and_defects",
     "TestBeta30PackagingPrep::test_all_four_version_sources_agree",
     "TestBeta30PackagingPrep::test_closure_equals_allowlist_and_exclusions",
     "TestBeta30PackagingPrep::test_manifest_script_refuses_zip")
_add("test_struct11_laneD_footage_packaging",
     _HARNESS.format("qa_struct11_laneD/"),
     "TestPreregReportHonesty::test_footage_artifacts_present",
     "TestPreregReportHonesty::test_prereg_frozen_criteria",
     "TestPreregReportHonesty::test_report_names_results_and_defects",
     "TestBeta31PackagingPrep::test_closure_equals_allowlist_and_exclusions",
     "TestBeta31PackagingPrep::test_manifest_refuses_zip_and_bump_spec",
     "TestBeta31PackagingPrep::test_versions_agree_pre_bump")
_add("test_struct4_laneD_architecture", _CI,
     "TestHumanBlindPrep::test_ci_runs_struct4_suite")
_add("test_struct5_laneC_progress_truth", _CI,
     "TestProgressSourceCensus::test_ci_runs_this_suite")
_add("test_struct5_laneD_architecture", _CI,
     "TestHumanBlindPrep::test_ci_runs_struct5_suite")
_add("test_struct6_laneD_architecture", _CI,
     "TestHumanBlindPrep::test_ci_runs_struct6_suite")
_add("test_struct7_laneD_packaging_blind", _CI,
     "TestHumanBlindPrepPass7::test_ci_runs_struct7_laneD_suite")
_add("test_struct8_laneD_packaging_blind", _CI,
     "TestHumanBlindPrepPass8::test_ci_runs_struct8_laneD_suite")
_add("test_struct9_laneD_footage_packaging_blind", _CI,
     "TestHumanBlindPrepPass9::test_ci_runs_struct9_laneD_suite")
_add("test_struct10_laneD_footage_packaging", _CI,
     "TestPriorUIFixMarkersStillPresent::test_ci_runs_struct10_laneD_suite")
_add("test_struct11_laneD_footage_packaging", _CI,
     "TestBeta31PackagingPrep::test_ci_runs_struct11_laneD_suite_once")
