"""Pass11 laneA multivariate verdict (bars written before outcomes).
Usage: evaluate.py [screen|confirm|heldout|all] [ARM]
(default all; ARM from selected.txt, which screen writes)
The evaluator, and what it needs, is in qa_struct_eval.py."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from qa_struct_eval import (DELTAS, KEYS, LEVELS, evaluate,  # noqa: E402,F401
                            levels, load, paired, verdict)

SETS = (("confirm", 61000, 64), ("heldout", 62000, 64))
ARM = "FS100"
SCREEN_ARMS = ("FS45", "FS70", "FS100")


def screen():
    base = load(HERE, "baseline", 60000, 24); bm = levels(base)
    print("== screen n=24 seeds 60000-60023 baseline AGpool=%.3f "
          "GPG=%.3f SOG=%.2f att=%.2f NZ=%.3f PPpool=%.3f off=%.2f =="
          % (bm["AGpool"], bm["GPG"], bm["SOG"], bm["att"], bm["NZ"],
             bm["PPpool"], bm["off"]))
    rows = []
    for arm in SCREEN_ARMS:
        cand = load(HERE, arm, 60000, 24); m = levels(cand); d = {}
        for k, metric in KEYS:
            d[k], _, _ = paired(cand, base, metric)
        d["PPpool"] = m["PPpool"] - bm["PPpool"]
        score = d["AG"] + 0.03 * d["att"]
        elig = (d["AG"] >= 0.10 and d["att"] >= -3.0 and d["SOG"] >= -2.0
                and abs(d["NZ"]) <= .012 and abs(d["PPpool"]) <= .07
                and abs(d["off"]) <= .9)
        rows.append((arm, score, elig, d, m))
        print("%-6s AGpool=%.3f dAG=%+.3f dGPG=%+.3f dSOG=%+.2f datt=%+.2f "
              "dent=%+.2f dctrl=%+.3f dNZ=%+.3f dFO=%+.2f dPP=%+.3f "
              "doff=%+.2f S=%+.3f eligible=%s levels GPG=%.3f SOG=%.2f "
              "att=%.2f NZ=%.3f PP=%.3f off=%.2f" % (
                  arm, m["AGpool"], d["AG"], d["GPG"], d["SOG"], d["att"],
                  d["ent"], d["ctrl"], d["NZ"], d["FO"], d["PPpool"],
                  d["off"], score, elig, m["GPG"], m["SOG"], m["att"],
                  m["NZ"], m["PPpool"], m["off"]))
    pool = [r for r in rows if r[2]]
    if not pool:
        print("SELECTED nothing: no arm is eligible")
        sys.exit(1)
    best = max(r[1] for r in pool)
    sel = next(r[0] for r in pool if r[1] >= best - 0.005)
    print("SELECTED %s (prereg rule; eligible=%s)" % (
        sel, [r[0] for r in rows if r[2]]))
    with open(os.path.join(HERE, "selected.txt"), "w") as fh:
        fh.write(sel + "\n")
    return sel


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if len(sys.argv) > 2:
        ARM = sys.argv[2]
    elif os.path.exists(os.path.join(HERE, "selected.txt")):
        with open(os.path.join(HERE, "selected.txt")) as fh:
            ARM = fh.read().strip()
    if mode == "screen":
        screen()
        sys.exit(0)
    sys.exit(evaluate(HERE, ARM, SETS, mode))
