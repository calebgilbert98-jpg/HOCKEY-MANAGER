"""Launcher content: patch notes, community destinations, update state.

Pure logic, no Qt, no network. Everything shown on the Updates &
Community screen comes from here so it can be tested headlessly:

- Patch notes are parsed from the CHANGELOG.md bundled with the game
  (puck_dynasty_native.spec ships it), so they read fine offline.
- Community destinations are real URLs derived from the updater's
  repo constant -- the same repo the in-app updater already checks.
  Nothing is invented: no player counts, no fake news, no posts.
- Update state classification is a pure function of (current
  version, manifest-or-None, error-or-None); the screen only renders
  it and the existing updater does the actual work.
"""
import os
import re
import sys

from native_ui import updater

REPO = updater.REPO

# Player-facing trust copy (one source: launcher window + docs tests).
# Honest about signing: no certificate has been bought, so Windows
# SmartScreen warns on first run. Never claim otherwise.
SMARTSCREEN_TITLE = "Windows may warn you the first time — that's expected"
SMARTSCREEN_GUIDANCE = (
    "Puck Dynasty is not code-signed yet, so Windows SmartScreen may "
    "say \"Windows protected your PC\" / \"unknown publisher\" the "
    "first time you run the Setup download. That warning means "
    "Windows doesn't recognise the publisher yet — it is not a virus "
    "detection. Only continue if you downloaded it from the official "
    "Puck Dynasty releases page: click \"More info\", check the app "
    "name is Puck Dynasty, then click \"Run anyway\". If the name or "
    "source looks wrong, click \"Don't run\" and re-download from "
    "the releases page.")
VERIFY_GUIDANCE = (
    "Want to check the download yourself? Each release publishes "
    "update.json with the SHA-256 hash of the update file, and the "
    "launcher refuses any download whose hash doesn't match — "
    "nothing is installed from a file that fails the check.")
UPDATE_ROLLBACK_GUIDANCE = (
    "Updates keep your saved careers and settings: they live outside "
    "the game folder. Before an update swaps anything in, the "
    "current version is backed up, so if the update doesn't finish, "
    "your previous version is restored automatically and you can "
    "just press Try Again. To go back to the previous version "
    "yourself, run PuckDynasty.exe --rollback from the install "
    "folder.")
REPO_URL = f"https://github.com/{REPO}"
RELEASES_URL = f"{REPO_URL}/releases"
ISSUES_URL = f"{REPO_URL}/issues"

# Real destinations only. "bundled" cards stay inside the game and
# work offline; "web" cards open the browser.
COMMUNITY_CARDS = [
    {
        "key": "releases",
        "title": "Releases & downloads",
        "body": "Every Puck Dynasty build, newest first, with the "
                "installer and update payload for each version.",
        "url": RELEASES_URL,
        "kind": "web",
    },
    {
        "key": "issues",
        "title": "Report a bug / feedback",
        "body": "Found a bug or have an idea? Open an issue on the "
                "project tracker so it lands in the fix queue.",
        "url": ISSUES_URL,
        "kind": "web",
    },
    {
        "key": "patch_notes",
        "title": "Patch notes",
        "body": "What changed in every version, bundled with the "
                "game -- readable offline, no account needed.",
        "url": None,
        "kind": "bundled",
    },
    {
        "key": "repo",
        "title": "Project home",
        "body": "Source, docs and development history for "
                "Puck Dynasty.",
        "url": REPO_URL,
        "kind": "web",
    },
]

_HEADING = re.compile(
    r"^##\s+\[(?P<version>[^\]]+)\]\s*(?:-\s*(?P<rest>.*))?$")


def parse_changelog(text):
    """Parse CHANGELOG.md into entries, newest first as written.

    Each entry: {version, date, note, body, unreleased}. Headings
    like ``## [0.26.92] - 2026-12-30`` and ``## [Unreleased] -
    2026-12-29 (next batch, local)`` are both handled; the trailing
    parenthetical lands in ``note``. Body text is kept verbatim
    (stripped of surrounding blank lines)."""
    entries = []
    current = None
    for line in str(text or "").splitlines():
        m = _HEADING.match(line.strip())
        if m:
            if current is not None:
                current["body"] = "\n".join(current.pop("_lines")).strip()
                entries.append(current)
            version = m.group("version").strip()
            rest = (m.group("rest") or "").strip()
            date, note = "", rest
            dm = re.match(r"(\d{4}-\d{2}-\d{2})\s*(.*)$", rest)
            if dm:
                date, note = dm.group(1), dm.group(2).strip()
            current = {
                "version": version,
                "date": date,
                "note": note.strip("()"),
                "unreleased": version.lower() == "unreleased",
                "_lines": [],
            }
        elif current is not None:
            current["_lines"].append(line.rstrip())
    if current is not None:
        current["body"] = "\n".join(current.pop("_lines")).strip()
        entries.append(current)
    return entries


def changelog_path(root=None):
    """First existing bundled CHANGELOG.md, or None."""
    here = os.path.dirname(os.path.abspath(__file__))
    bases = [root, getattr(sys, "_MEIPASS", None),
             os.path.join(here, ".."), here, os.getcwd()]
    for base in filter(None, bases):
        p = os.path.join(base, "CHANGELOG.md")
        if os.path.isfile(p):
            return p
    return None


def player_notes(text):
    """{version: notes} from packaging/whats_new.txt: each release's
    bullets, under its "0.26.114 (2027-01-01)" line."""
    notes, version = {}, None
    for line in str(text or "").splitlines():
        head = re.match(r"(\d+\.\d+\.\d+) +\(", line)
        if head:
            version = head.group(1)
            notes[version] = []
        elif line.startswith("What's new"):
            version = None
        elif version and line.strip():
            notes[version].append(line.rstrip())
    return {v: "\n".join(lines) for v, lines in notes.items() if lines}


def load_patch_notes(root=None):
    """Parsed entries from the bundled changelog ([] if missing). A
    release with notes written for players shows those; the changelog's
    own text is for developers."""
    path = changelog_path(root)
    if not path:
        return []
    try:
        with open(path, encoding="utf-8") as fh:
            entries = parse_changelog(fh.read())
    except OSError:
        return []
    try:
        with open(os.path.join(os.path.dirname(path), "packaging",
                               "whats_new.txt"), encoding="utf-8") as fh:
            notes = player_notes(fh.read())
    except OSError:
        notes = {}
    for entry in entries:
        entry["body"] = notes.get(entry["version"], entry["body"])
    return entries


def latest_release(entries):
    """Newest non-Unreleased entry, or None."""
    for e in entries or []:
        if not e.get("unreleased"):
            return e
    return None


def entry_for_version(entries, version):
    for e in entries or []:
        if e.get("version") == str(version or "").strip():
            return e
    return None


def whats_new_text(entries, version, limit=3):
    """Plain-text 'What's new' for the installer / launcher card.

    The entry for ``version`` first (falling back to the latest
    release), then the next older releases up to ``limit`` total.
    Honest by construction: it is the bundled changelog, reflowed."""
    entries = [e for e in (entries or []) if not e.get("unreleased")]
    if not entries:
        return ("What's new\n\nPatch notes for this version are in "
                "CHANGELOG.md, included with the game.\n")
    start = 0
    for i, e in enumerate(entries):
        if e["version"] == str(version or "").strip():
            start = i
            break
    picked = entries[start:start + max(1, limit)]
    out = [f"What's new in Puck Dynasty {picked[0]['version']}", ""]
    for e in picked:
        head = e["version"] + (f"  ({e['date']})" if e["date"] else "")
        out.append(head)
        out.append("-" * len(head))
        out.append(e["body"] or "(no notes recorded)")
        out.append("")
    out.append("Your saved careers and settings are kept through "
               "updates and reinstalls.")
    out.append("Full history: CHANGELOG.md (included with the game) "
               f"or {RELEASES_URL}")
    return "\n".join(out) + "\n"


def classify_update_state(current, manifest=None, error=None,
                          checked=False):
    """Pure update-state rendering data for the launcher panel.

    States: not_checked / checking is the screen's business;
    here: update_ready, up_to_date, check_failed. A failed check
    never claims up-to-date -- offline is stated plainly."""
    current = str(current or updater.current_version())
    if error is not None:
        return {
            "state": "check_failed",
            "headline": "Couldn't check for updates",
            "detail": "No connection to the update server. The game "
                      "works fully offline -- try again when you're "
                      "back online.",
            "current": current, "new_version": None,
            "can_update": False,
        }
    if manifest:
        new = str(manifest.get("version") or "")
        if updater.parse_version(new) > updater.parse_version(current):
            return {
                "state": "update_ready",
                "headline": f"Update ready: {new}",
                "detail": f"You're on {current}. The download is "
                          "checked before anything is installed, "
                          "your saved careers and settings are "
                          "kept, and your current version is backed "
                          "up first — if the update doesn't finish, "
                          "it is restored automatically.",
                "current": current, "new_version": new,
                "can_update": True,
            }
    if checked:
        return {
            "state": "up_to_date",
            "headline": "You're up to date",
            "detail": f"Puck Dynasty {current} is the latest version.",
            "current": current, "new_version": None,
            "can_update": False,
        }
    return {
        "state": "not_checked",
        "headline": f"Puck Dynasty {current}",
        "detail": "Check for updates, read the patch notes, or "
                  "visit the community pages below.",
        "current": current, "new_version": None,
        "can_update": False,
    }
