#!/usr/bin/env python3
"""One-command regression battery (ops lane, 2026-12-24).

    python3 run_regression.py            # core battery (default)
    python3 run_regression.py --quick    # fast gate (~minutes)
    python3 run_regression.py --full     # core + wizard/error-hunt/MP
    python3 run_regression.py --list     # show steps, run nothing
    python3 run_regression.py --only beta-closure,invariant

Every step is an existing QA script run as a subprocess with a
timeout; exit code is the verdict (all QA scripts here exit non-zero
on failure). Summary table at the end; a step that times out or
crashes is a FAIL, never a skip. Soaks are deliberately NOT in any
tier: they run for hours under their own supervision
(qa_soak_native_longrun.py) and this battery must stay runnable
before every package. Balance/factor proofs likewise stay in their
own lane (qa_balance_proof.py) -- they answer tuning questions, not
"did we break the build".

PD-28: --quick/--core include a pytest collection step (collection
errors fail the battery, never pass silently) and --full runs the
whole tests/ suite as its last step. If pytest is missing from the
chosen interpreter those steps FAIL loudly -- install the lockfile
(requirements-lock.txt pins pytest) instead of skipping them.
Guarded modules (harness tripwire, loud module-level skip if a
harness is deleted) are listed in REGRESSION_QUARANTINE.md.
PD-28 restore (2026-12-31): all battery + quarantine harnesses
are in the tree; --quick and core run green on a clean checkout.
"""
import argparse
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))


def _python():
    """Interpreter with PySide6: $PUCK_PYTHON, else the workspace
    venv (../.pdvenv), else this interpreter. System python3 on the
    dev VM has no PySide6 -- without this the battery fails every
    Qt step for an environment reason, not a code reason."""
    cand = [os.environ.get("PUCK_PYTHON"),
            os.path.join(os.path.dirname(ROOT), ".pdvenv", "bin",
                         "python"),
            os.path.join(ROOT, ".venv", "bin", "python"),
            sys.executable]
    for c in cand:
        if c and os.path.exists(c):
            return c
    return sys.executable


PY = _python()

# (name, argv, timeout_s, tiers)
STEPS = [
    ("ops-feel-a11y", [PY, "qa_ops_feel_a11y.py"], 600, "quick core full"),
    ("invariant", [PY, "qa_invariant_checker.py"], 600, "quick core full"),
    ("visualizer-engine", [PY, "qa_visualizer_engine.py"], 600,
     "quick core full"),
    # qa_rink_geometry.py excluded: it imports the Tk rink_renderer,
    # which does not exist in the native tree (cannot pass here).
    ("viz-net-barrier", [PY, "qa_visualizer_net_barrier.py"], 900,
     "quick core full"),
    ("perf-regression", [PY, "qa_perf_regression.py"], 600,
     "quick core full"),
    ("pytest-collect", [PY, "-m", "pytest", "tests",
                        "--collect-only", "-q", "-p", "no:cacheprovider"],
     600, "quick core full"),
    ("bundle+syntax", [PY, "run_regression.py", "--direct-tests",
                       "tests/test_r18_bundle_hygiene.py",
                       "tests/test_r19_syntax_gate.py"], 900,
     "quick core full"),
    ("beta-closure", [PY, "qa_beta_closure/qa_beta_closure.py"], 1800,
     "core full"),
    ("lane-c-ui", [PY, "qa_lane_c/qa_lane_c.py"], 1200, "core full"),
    ("save-mp-trust", [PY, "qa_beta_closure/qa_lane_b_save_mp_trust.py"],
     1200, "core full"),
    ("lane4-a11y-nowizard",
     [PY, "qa_lane4_spectator_wizard_a11y.py", "--skip-wizard"], 1200,
     "core full"),
    ("rivalry-hype", [PY, "tests/test_r8f_rivalry_hype.py"], 600,
     "core full"),
    ("story-arcs", [PY, "tests/test_r10_story_arcs.py"], 600, "core full"),
    ("media-memory", [PY, "tests/test_r14_crossref_memory.py"], 600,
     "core full"),
    ("lane4-full-wizard", [PY, "qa_lane4_spectator_wizard_a11y.py"],
     1800, "full"),
    ("error-hunt", [PY, "qa_beta_closure/qa_error_hunt.py"], 1800, "full"),
    ("invariant-cleanup", [PY, "qa_invariant_cleanup.py"], 1200, "full"),
    ("sim-wiring", [PY, "qa_lane_c_sim_wiring.py"], 1200, "full"),
    ("mp-snapshot-trust", [PY, "qa_mp_snapshot_trust.py"], 1200, "full"),
    ("pytest-suite", [PY, "-m", "pytest", "tests", "-q", "-rs",
                      "-p", "no:cacheprovider"], 7200, "full"),
]


def missing_step_script(argv):
    """Repo-relative script a step needs, or None.

    Lane D (PD-28, v0.26.95 tree) found 14 of 20 steps naming
    qa_*.py harnesses absent from the tree; the PD-28 restore
    lane (2026-12-31) restored all of them. Missing is still a
    loud FAIL with the path named -- never a skip, never a pass.
    The known-missing set (currently empty) is pinned in
    REGRESSION_QUARANTINE.md and
    tests/test_pd28_regression_command.py.
    """
    if len(argv) > 1 and argv[1].endswith(".py"):
        path = os.path.join(ROOT, argv[1])
        if not os.path.exists(path):
            return argv[1]
    return None


def direct_tests(paths):
    """Run pytest-style test_* functions by direct import (no pytest)."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path.insert(0, ROOT)
    import importlib.util
    try:
        import pytest  # noqa: F401
    except ImportError:
        # r18 imports pytest but uses no pytest API; stub it so the
        # direct harness works in the pytest-less VM venv.
        import types
        sys.modules.setdefault("pytest", types.ModuleType("pytest"))
    failed = []
    for path in paths:
        spec = importlib.util.spec_from_file_location(
            "direct_" + os.path.basename(path)[:-3],
            os.path.join(ROOT, path))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for name in sorted(dir(mod)):
            if name.startswith("test_"):
                try:
                    getattr(mod, name)()
                    print(f"PASS {path}::{name}")
                except Exception as e:
                    failed.append(f"{path}::{name}: {e!r}")
                    print(f"FAIL {path}::{name}: {e!r}")
    print(f"direct-tests: {len(failed)} failures")
    return 1 if failed else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--only", default="",
                    help="comma-separated step names")
    ap.add_argument("--direct-tests", nargs="+", metavar="PATH",
                    help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.direct_tests:
        return direct_tests(args.direct_tests)

    tier = "quick" if args.quick else "full" if args.full else "core"
    only = {s.strip() for s in args.only.split(",") if s.strip()}
    steps = [(n, a, t) for n, a, t, tiers in STEPS
             if tier in tiers.split() and (not only or n in only)]
    if only and len(steps) != len(only):
        print(f"unknown step(s): {only - {n for n, _, _ in steps}}")
        return 2
    if args.list:
        for n, a, t in steps:
            miss = missing_step_script(a)
            suffix = f"  [MISSING: {miss}]" if miss else ""
            print(f"{n:24s} timeout={t}s  {' '.join(a[1:])}{suffix}")
        return 0

    env = dict(os.environ, QT_QPA_PLATFORM="offscreen",
               PUCK_DYNASTY_NO_MODAL="1")
    results = []
    for name, argv, timeout in steps:
        print(f"\n=== {name}: {' '.join(argv[1:])} ===", flush=True)
        miss = missing_step_script(argv)
        if miss:
            detail = (f"MISSING harness {miss} (not in tree; "
                      "see REGRESSION_QUARANTINE.md)")
            results.append((name, False, 0.0, detail))
            print(f"--- {name}: FAIL ({detail})", flush=True)
            continue
        t0 = time.time()
        try:
            r = subprocess.run(argv, cwd=ROOT, env=env, timeout=timeout)
            ok = r.returncode == 0
            detail = f"exit {r.returncode}"
        except subprocess.TimeoutExpired:
            ok, detail = False, f"TIMEOUT after {timeout}s"
        dt = time.time() - t0
        results.append((name, ok, dt, detail))
        print(f"--- {name}: {'PASS' if ok else 'FAIL'} "
              f"({detail}, {dt:.0f}s)", flush=True)

    print(f"\n{'=' * 60}\nREGRESSION BATTERY ({tier}): "
          f"{sum(ok for _, ok, _, _ in results)}/{len(results)} PASS")
    for name, ok, dt, detail in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name:24s} {dt:6.0f}s  "
              f"{detail}")
    return 0 if all(ok for _, ok, _, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
