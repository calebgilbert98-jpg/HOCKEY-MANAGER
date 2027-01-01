#!/usr/bin/env python3
"""Fail when a retired file is back in the project root.

Retired modules live in archive/legacy_tk_2026-12-29/. One of them in the
root means the push came from an old copy of the project (that is how
v0.26.85, 92, 95 and 102 undid finished work). Branch from
origin/native-ui instead, and run packaging/check_push_base.py first.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QUARANTINE = os.path.join(ROOT, "archive", "legacy_tk_2026-12-29")
#: Still read by tests/test_live_work_guard.py.
KEPT = {"stats_standings_window.py"}


def returned():
    if not os.path.isdir(QUARANTINE):
        # Never pass quietly: without the list nothing can be checked.
        sys.exit(f"Can't check for retired files: {QUARANTINE} is missing.")
    return sorted(f for f in os.listdir(QUARANTINE)
                  if f not in KEPT and f != "__pycache__"
                  and (f.endswith(".py")
                       or os.path.isdir(os.path.join(QUARANTINE, f)))
                  and os.path.exists(os.path.join(ROOT, f)))


if __name__ == "__main__":
    back = returned()
    if back:
        sys.exit("Old copy of the project? Retired files are back in the "
                 "root: " + ", ".join(back))
    print("No retired files in the root.")
