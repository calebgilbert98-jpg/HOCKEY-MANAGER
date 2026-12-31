"""Beta17 laneB: harvest accounting (VmRSS slope, error-days, dress
distinct in-season vs trough) on a synthetic soak JSON. Direct-run:
python3 tests/test_beta17_laneB.py  (also pytest-collectable)."""
import json, os, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "qa_beta17_laneB"))
from _harness_guard import require_harness
require_harness(os.path.join(ROOT, "qa_beta17_laneB", "harvest.py"),
                "qa_beta17_laneB/harvest.py")
import harvest  # noqa: E402

def test_ols_slope():
    r = harvest.ols([0, 1, 2, 3], [100, 130, 160, 190])
    assert r["slope"] == 30.0 and r["n"] == 4, r
    assert harvest.ols([0, 1], [1, 2]) is None

def test_month_index():
    assert harvest.month_index("2027-01-15") - harvest.month_index("2026-12-01") == 1

def test_summarize_synthetic():
    d = {
        "seed": 1, "team": "T", "final_date": "2027-07-01",
        "error_days": {"cap_over": 2, "dress_short_uncoverable": 1},
        "dress_finding_days": {"dress_short_uncoverable": 3},
        "error_findings": [
            {"date": "2027-02-01", "season": 2026, "code": "cap_over",
             "team": "A", "detail": "x"},
            {"date": "2027-02-02", "season": 2026, "code": "cap_over",
             "team": "A", "detail": "x"}],
        "dress_findings_distinct": [
            {"season": 2026, "code": "dress_short_uncoverable", "team": "A",
             "severity": "error", "first_date": "2026-11-05", "detail": "17"},
            {"season": 2026, "code": "dress_short_uncoverable", "team": "B",
             "severity": "warn", "first_date": "2027-07-01", "detail": "9"}],
        "invariant_daily": [
            ["2027-02-01", 1, 5, {"cap_over": 1}, None],
            ["2027-02-02", 1, 7, {"cap_over": 1}, None]],
        "vmrss_monthly": [
            {"tag": "m", "date": f"2026-{m:02d}-01", "season": 2026,
             "wall_s": m, "vmrss_mb": 100 + 30 * (m - 9),
             "rss_peak_mb": 200, "segment": 1} for m in (9, 10, 11, 12)],
        "census": [
            {"date": "2026-09-01", "dup_ids": 0,
             "containers": {"gm.game_results": 0, "total_players": 3000},
             "gc_objects_total": 100, "gc_top_types": [["list", 50]]},
            {"date": "2027-07-01", "dup_ids": 0,
             "containers": {"gm.game_results": 1300, "total_players": 3100},
             "gc_objects_total": 160, "gc_top_types": [["list", 90]]}],
        "saves": [{"ok": True}, {"ok": True}],
    }
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "soak_seed1.json")
        json.dump(d, open(p, "w"))
        s = harvest.summarize(p)
    assert s["error_days_crosscheck"] == {"cap_over": 2}, s
    assert s["warning_max_day"] == 7
    assert len(s["dress_distinct_inseason"]) == 1
    assert s["dress_distinct_inseason"][0]["team"] == "A"
    assert s["dress_distinct_offseason_n"] == 1
    seg = s["vmrss_longest_segment"]
    assert seg["slope_mb_per_month"]["slope"] == 30.0, seg
    assert s["containers_growth"]["gm.game_results"] == 1300
    assert s["gc_top_growth"][0] == (40, "list", 50, 90)

if __name__ == "__main__":
    test_ols_slope(); test_month_index(); test_summarize_synthetic()
    print("test_beta17_laneB: 3/3 pass")
