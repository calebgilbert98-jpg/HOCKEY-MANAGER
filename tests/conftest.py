"""pytest configuration for the Puck Dynasty test suite (R16a).

Centralises what every test file used to do ad hoc with its own
``sys.path.insert``: the repo root (the checkout these tests live in) goes on
``sys.path`` so ``import daily_news`` etc. resolve against this tree rather
than a hardcoded home-directory path, and Qt is forced offscreen so headless
CI never tries to open a display.
"""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def pytest_collection_modifyitems(config, items):
    """Skip quarantined tests loudly, each with its written reason."""
    import pytest
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from quarantine import QUARANTINE
    for item in items:
        reason = QUARANTINE.get(item.nodeid)
        if reason:
            item.add_marker(pytest.mark.skip(reason="QUARANTINED: " + reason))


def pytest_terminal_summary(terminalreporter):
    held = [r for r in terminalreporter.stats.get("skipped", ())
            if "QUARANTINED: " in str(r.longrepr)]
    if held:
        terminalreporter.write_line(
            f"{len(held)} quarantined test(s), not passing: "
            "see tests/quarantine.py")
