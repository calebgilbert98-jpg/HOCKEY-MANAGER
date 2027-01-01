#!/usr/bin/env python3
"""SIM TRUTH lane regression: cross-engine stat coherence.

Guards the 2026-12-24 fixes:
- watched team GA counted once (was 2x score), team xG/FO% synced
  (was dead code, always 0), player PPG flushed, penalties counted,
  logged xG is the final goal probability (was 2.27x goals).
- quick team_stats SOG/hits/GF/GA filled, player PPG recorded,
  shots_on_goal separate from attempts.
- bulk player shots sum to team SOG (was SOG+goals), SH/EN/SO
  allocation exists, faceoff ledger mirrors.
- quick rebound/deflection goals book into team ledger (gbp/gbs/PPG),
  blocker credited, faceoff ledger wired, went_to_overtime flag
  (period>3 was always true); watched SO goal booked (GF/period 5),
  season hits/blocks flush actuals not a re-roll.

Run directly (no pytest in env): python3 tests/test_sim_truth_coherence.py
Small n by design -- distribution proof lives in qa_sim_truth.py.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from _harness_guard import require_harness
require_harness(os.path.join(ROOT, "qa_sim_truth.py"), "qa_sim_truth.py")
require_harness(os.path.join(ROOT, "qa_balance_proof.py"),
                "qa_balance_proof.py")
import qa_sim_truth as ST
import qa_balance_proof as Q


def main():
    ST.init_all()
    pairs = Q.pairs_for(8)
    recs = {}
    for eng, n in (("bulk", 8), ("quick", 4), ("watched", 2)):
        recs[eng] = [ST.play_one((eng, i, pairs[i][0], pairs[i][1], None))
                     for i in range(n)]
    fails = []

    def chk(name, cond):
        print(("PASS " if cond else "FAIL ") + name)
        if not cond:
            fails.append(name)

    for eng, rs in recs.items():
        chk(f"{eng}: no errors", all(not r.get("error") for r in rs))
        for r in rs:
            for side, name in enumerate((r["home"], r["away"])):
                opp = r["away"] if side == 0 else r["home"]
                ts, ots = r["ts"][name], r["ts"][opp]
                rows = r["players"][name]
                sk = [x for x in rows if x["pos"] != "GOALIE"]
                chk(f"{eng} ts has goals_against", ts.get("goals_against") is not None)
                chk(f"{eng} ts GA == opp score",
                    ts["goals_against"] == r["score"][1 - side])
                chk(f"{eng} ts has goals_for", ts.get("goals_for") is not None)
                chk(f"{eng} ts GF == score",
                    ts["goals_for"] == r["score"][side])
                chk(f"{eng} goals_by_period sums to score",
                    sum((ts.get("goals_by_period") or {}).values())
                    == r["score"][side])
                chk(f"{eng} ts has faceoffs_won", ts.get("faceoffs_won") is not None)
                chk(f"{eng} faceoffs mirror",
                    ts["faceoffs_won"] == (ots.get("faceoffs_lost") or 0))
                if eng == "quick":
                    chk("quick player SOG == team SOG",
                        sum(x["shots"] for x in sk
                            if x["pos"] != "GOALIE")
                        == (ts.get("shots_on_goal") or 0))
                    chk("quick player PPG == team PPG",
                        sum(x["ppg"] for x in sk)
                        == (ts.get("power_play_goals") or 0))
                    chk("quick faceoffs recorded",
                        (ts.get("faceoffs_won") or 0)
                        + (ts.get("faceoffs_lost") or 0) > 0)
                if r.get("so"):
                    chk(f"{eng} SO implies OT", bool(r.get("ot")))
                chk(f"{eng} PPG == opp PKGA",
                    (ts.get("power_play_goals") or 0)
                    == (ots.get("penalty_kill_goals_against") or 0))
                if eng in ("bulk", "watched"):
                    chk(f"{eng} player PPG == team PPG",
                        sum(x["ppg"] for x in sk)
                        == (ts.get("power_play_goals") or 0))
                    chk(f"{eng} player shots == team SOG",
                        sum(x["shots"] for x in sk)
                        == (ts.get("shots_on_goal") or 0))
                if eng == "quick":
                    chk("quick team SOG > 0", (ts.get("shots_on_goal") or 0) > 0)
                    chk("quick team hits > 0", (ts.get("hits") or 0) > 0)
                if eng == "watched":
                    chk("watched team xG synced > 0",
                        (ts.get("expected_goals_for") or 0) > 0)
                    chk("watched faceoffs recorded",
                        (ts.get("faceoffs_won") or 0)
                        + (ts.get("faceoffs_lost") or 0) > 0)
                    # Own penalties pair with OPPONENT power plays: a
                    # team can earn PPOs (opp penalized) while taking
                    # zero penalties itself (beta11 integration: Tampa
                    # PPO 1 / pen 0 with Montreal pen 1 was coherent;
                    # the old assertion paired the wrong sides).
                    chk("watched penalties counted",
                        sum(x["pen"] for x in rows) > 0
                        or (ots.get("power_play_opportunities") or 0) == 0)
                if eng == "bulk":
                    chk("bulk faceoffs mirror",
                        (ts.get("faceoffs_won") or 0)
                        == (ots.get("faceoffs_lost") or 0))
    # watched xG honesty: mean logged xG near goal rate, not 2x+
    shots = [s for r in recs["watched"] for s in r.get("shots") or []]
    if shots:
        mean_xg = sum(s["xg"] for s in shots) / len(shots)
        goal_rate = sum(s["outcome"] == "goal" for s in shots) / len(shots)
        chk(f"watched xG calibrated-ish (mean_xg {mean_xg:.3f} vs "
            f"goal_rate {goal_rate:.3f})",
            mean_xg < max(0.12, goal_rate * 2.0))
    print(f"\n{len(fails)} failures")
    return 1 if fails else 0


def test_sim_truth_coherence():
    # PD-28: pytest wrapper -- without it this module collected
    # zero tests and silently ran nothing in the full suite.
    assert main() == 0


if __name__ == "__main__":
    raise SystemExit(main())
