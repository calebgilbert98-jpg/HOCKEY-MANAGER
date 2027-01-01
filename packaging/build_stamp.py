# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""The BUILD file that goes into a bundle: the commit it was made from.

CI sets GITHUB_SHA; PD_BUILD_COMMIT overrides it for a local release build.
The stamp goes to a temporary folder, never over the checkout's own BUILD
("dev"). A malformed commit, or a GitHub build with none, stops the build:
a release must never ship saying "dev". Both specs use this.
"""
import os
import re
import tempfile


def build_file(root):
    """Path of the BUILD file to bundle from the checkout at ``root``."""
    commit = (os.environ.get("PD_BUILD_COMMIT")
              or os.environ.get("GITHUB_SHA") or "").strip().lower()
    if not commit:
        if os.environ.get("GITHUB_ACTIONS") == "true":
            raise RuntimeError(
                "PD-29: GitHub Actions build with no GITHUB_SHA -- refusing "
                "to ship a release bundle stamped 'dev'")
        return os.path.join(root, "BUILD")
    if not re.fullmatch(r"[0-9a-f]{7,64}", commit):
        raise RuntimeError(
            "PD-29: PD_BUILD_COMMIT/GITHUB_SHA is not a commit SHA: "
            f"{commit!r} -- refusing to stamp a bogus BUILD")
    path = os.path.join(tempfile.mkdtemp(prefix="pd_build_"), "BUILD")
    with open(path, "w", encoding="utf-8") as f:
        f.write(commit + "\n")
    print(f"### PD-29 BUILD stamp: {commit}")
    return path
