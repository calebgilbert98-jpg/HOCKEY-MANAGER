"""Stop a release that should not go out (build-native.yml).

Only native-ui may release, and a version tag may not be reused for a
different commit: testers on that version would never be offered the new
build. Re-running a failed release of the same commit is fine.
"""
import os
import subprocess
import sys


def problem(ref, version, sha, tag_sha):
    """Why this release must stop, or "" when it may go on."""
    if ref != "refs/heads/native-ui":
        return f"releases are built from native-ui only, not {ref}"
    if not version:
        return "VERSION is empty"
    if tag_sha and tag_sha != sha:
        return (f"native-v{version} was already released from {tag_sha[:8]}; "
                "bump VERSION")
    return ""


def released_commit(repo, version):
    """Commit the version's tag points at, or "" when there is no tag."""
    out = subprocess.run(
        ["gh", "api", f"repos/{repo}/commits/native-v{version}",
         "--jq", ".sha"], capture_output=True, text=True)
    if out.returncode == 0:
        return out.stdout.strip()
    if "422" in out.stderr or "404" in out.stderr:
        return ""
    raise SystemExit(f"::error::could not read the release tags: {out.stderr}")


def main():
    with open("VERSION", encoding="utf-8") as f:
        version = f.read().strip()
    ref = os.environ["REF"]
    tag_sha = (released_commit(os.environ["REPO"], version)
               if ref == "refs/heads/native-ui" else "")
    why = problem(ref, version, os.environ["SHA"], tag_sha)
    if why:
        print(f"::error::{why}")
        return 1
    print(f"OK: releasing {version} from native-ui")
    return 0


if __name__ == "__main__":
    sys.exit(main())
