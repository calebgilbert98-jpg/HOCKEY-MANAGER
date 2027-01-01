"""Run each test file in its own process and compare with the known list.

    python tests/run_all.py [--out DIR] [--jobs N]

Files are isolated because several install fake Qt modules or change
global state. Exit 1 on any failure not in tests/known_failures.txt.
A known failure that now passes is reported so it can be removed.
"""
import argparse
import concurrent.futures as cf
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
# Seconds for the files that boot whole leagues; 900 for the rest.
TIMEOUT = {"test_r16b_engine_smoke.py": 2400}
RESULT = re.compile(r"^(?:FAILED|ERROR) (\S+)", re.M)


def run(name, out):
    # Unbuffered: an abort at exit would otherwise lose pytest's summary.
    env = dict(os.environ, COLUMNS="300", QT_QPA_PLATFORM="offscreen",
               PYTHONUNBUFFERED="1")
    cmd = [sys.executable, "-m", "pytest", f"tests/{name}", "-q",
           "-rfEs", "--tb=short", "-p", "no:cacheprovider"]
    try:
        p = subprocess.run(cmd, cwd=ROOT, env=env, text=True,
                           timeout=TIMEOUT.get(name, 900),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           encoding="utf-8", errors="replace")
        text, code = p.stdout, p.returncode
    except subprocess.TimeoutExpired as e:
        text, code = f"TIMEOUT\n{e.stdout or ''}", -1
    if out:
        with open(os.path.join(out, name[:-3] + ".log"), "w",
                  encoding="utf-8") as f:
            f.write(text)
    bad = set(RESULT.findall(text))
    if code == 5:
        # No pytest tests inside: an older script that checks itself when
        # run. Counting it as a pass hid whether it still works.
        p = subprocess.run([sys.executable, f"tests/{name}"], cwd=ROOT,
                           env=dict(env, PYTHONPATH=ROOT), text=True,
                           timeout=900, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, encoding="utf-8",
                           errors="replace")
        ok = p.returncode == 0
        return (set() if ok else {f"tests/{name}"}, int(ok), name,
                [] if ok else p.stdout.splitlines()[-12:], 0)
    # Qt objects can abort the interpreter while it shuts down, after
    # pytest has printed a clean summary. That is not a test failure.
    clean = re.search(r"^\d+ passed(?!.*(failed|error))", text, re.M)
    if code not in (0, 5) and not bad and not (code < 0 and clean):
        bad = {f"tests/{name}"}
    passed = re.findall(r"(\d+) passed", text[-400:])
    why = [ln[:240] for ln in text.splitlines() if ln.startswith("E  ")]
    if bad and not why:
        why = [ln[:240] for ln in text.splitlines()[-12:]]
    skips = re.findall(r"(\d+) skipped", text[-400:])
    return (bad, int(passed[-1]) if passed else 0, name, why[:25],
            int(skips[-1]) if skips else 0)


def test_files():
    return sorted(n for n in os.listdir(HERE)
                  if n.startswith("test_") and n.endswith(".py"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 2)
    a = ap.parse_args()
    if a.out:
        os.makedirs(a.out, exist_ok=True)
    names = test_files()
    failed, passed, skipped, details = set(), 0, 0, []
    with cf.ThreadPoolExecutor(a.jobs) as ex:
        for bad, ok, name, why, skip in ex.map(lambda n: run(n, a.out), names):
            failed |= bad
            passed += ok
            skipped += skip
            details.append((name, bad, why))
    with open(os.path.join(HERE, "known_failures.txt")) as f:
        known = {ln.split("#")[0].strip() for ln in f} - {""}
    new, fixed = sorted(failed - known), sorted(known - failed)
    print(f"{passed} passed, {len(failed)} failed "
          f"({len(failed & known)} known) in {len(names)} files, "
          f"{skipped} skipped")
    for title, rows in (("NEW FAILURES", new),
                        ("known failures that now pass", fixed)):
        if rows:
            print(f"\n{title}:")
            print("\n".join("  " + r for r in rows))
    for name, bad, why in details:
        if bad:
            print(f"\n--- {name}" + ("" if bad - known else " (known)"))
            print("\n".join(why))
    return 1 if new else 0


if __name__ == "__main__":
    sys.exit(main())
