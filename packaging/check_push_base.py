#!/usr/bin/env python3
"""Refuse a push that would silently undo someone else's live work.

Whole-file snapshot pushes from a tree that never received recent
commits put old files back over new ones without any conflict. That
wiped v0.26.83-87 work in v0.26.85, 92, 95 and 102.

Run from an up-to-date clone, before every push:

    git fetch origin native-ui
    python packaging/check_push_base.py --tree /path/to/tree/you/will/push

For each file that differs from live, it lists recent live lines that
your tree would remove, with the commit that added them. Exit 1 if any
file loses --min-lines or more from one commit. If a removal is
intended, name the file with --allow.
"""
import argparse
import os
import subprocess
import sys


def git(*args):
    r = subprocess.run(["git", *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode:
        raise SystemExit(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def lines(text):
    return {x.strip() for x in text.splitlines() if len(x.strip()) > 20}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tree", required=True)
    ap.add_argument("--live", default="origin/native-ui")
    ap.add_argument("--commits", type=int, default=60)
    ap.add_argument("--min-lines", type=int, default=5)
    ap.add_argument("--allow", action="append", default=[],
                    help="file whose removals are intended (repeatable)")
    a = ap.parse_args(argv)
    if git("rev-parse", "--is-shallow-repository").strip() == "true":
        print("note: shallow clone; only the fetched history is checked")

    lost = []
    files = [f for f in git("ls-tree", "-r", "--name-only",
                            a.live).splitlines()
             if f.endswith((".py", ".yml", ".spec"))
             and not f.startswith("archive/")]
    for f in files:
        live = git("show", f"{a.live}:{f}")
        mine = read(os.path.join(a.tree, *f.split("/")))
        if mine is None:
            lost.append((f, "-", "file is missing from your tree", 0))
            continue
        gone = lines(live) - lines(mine)
        if len(gone) < a.min_lines or f in a.allow:
            continue
        log = git("log", f"-{a.commits}", "--format=%h%x09%s",
                  a.live, "--", f).splitlines()
        for entry in log:
            sha, _, subject = entry.partition("\t")
            diff = git("show", "--format=", "--unified=0", sha, "--", f)
            added = {x[1:].strip() for x in diff.splitlines()
                     if x.startswith("+") and not x.startswith("+++")}
            n = len(gone & added)
            if n >= a.min_lines and not diff.startswith(
                    f"diff --git a/{f} b/{f}\nnew file"):
                lost.append((f, sha, subject[:60], n))
    lost = [x for x in lost if x[0] not in a.allow]
    if not lost:
        print("OK: nothing recent on live would be undone.")
        return 0
    print(f"STOP: this tree would undo live work in "
          f"{len({x[0] for x in lost})} file(s):")
    worst = {}
    for row in lost:  # one line per file: the commit it hurts most
        if row[0] not in worst or row[3] > worst[row[0]][3]:
            worst[row[0]] = row
    for f, sha, subject, n in worst.values():
        print(f"  {f}  {f'-{n} lines from {sha}  ' if n else ''}{subject}")
    print("Merge live into your tree first, or pass --allow FILE for "
          "removals you mean.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
