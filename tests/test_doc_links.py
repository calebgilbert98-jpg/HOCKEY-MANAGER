"""The documents testers and workers are told to follow name real files.

Only current instructions are checked. Dated reports and the archive
describe the tree as it was, so they may name files that are gone.
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CURRENT = ("README.md", "QUICKSTART.md", "TESTER_PACKET.md",
           "KNOWN_ISSUES.md", "SAVE_COMPATIBILITY.md", "CRASH_REPORTING.md",
           "BETA_CHECKLIST.md", "CLAUDE.md")
# Named on purpose though not in the repository.
ELSEWHERE = {
    "update.json",  # written by each release
    # on the coordination branch
    "LANES.md", "HANDOFF.md", "reviews/HANDOFF.md",
    "reviews/codebase-guide/00-index.md",
}
_NAME = re.compile(r"(?<![\w/.\-])((?:[\w\-]+/)*[\w\-]+"
                   r"\.(?:py|md|txt|spec|yml|json|iss|nsi))\b")


def missing_in(text, here=ROOT):
    return sorted(
        name for name in set(_NAME.findall(text)) - ELSEWHERE
        if not os.path.exists(os.path.join(ROOT, name))
        and not os.path.exists(os.path.join(here, name)))


def test_current_documents_name_files_that_exist():
    broken = {}
    for doc in CURRENT:
        with open(os.path.join(ROOT, doc), encoding="utf-8") as fh:
            gone = missing_in(fh.read())
        if gone:
            broken[doc] = gone
    assert not broken, broken


def test_the_guard_notices_a_missing_file():
    assert missing_in("see `docs/NO_SUCH_GUIDE.md` and README.md") == [
        "docs/NO_SUCH_GUIDE.md"]
