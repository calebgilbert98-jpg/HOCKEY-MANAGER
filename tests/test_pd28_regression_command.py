"""PD-28 guards: one-command regression + quarantine list truth.

- run_regression.py really runs pytest collection in every tier
  and the full suite in --full (its docstring claimed this before
  PD-28; no such step existed).
- REGRESSION_QUARANTINE.md lists exactly the modules that
  quarantine via _harness_guard.require_harness -- no silent
  additions, no stale entries.
- README names the one command.
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _read(rel):
    with open(os.path.join(ROOT, rel), errors="ignore") as fh:
        return fh.read()


def test_run_regression_has_pytest_steps():
    import run_regression as rr
    steps = {name: (argv, tiers) for name, argv, _t, tiers in rr.STEPS}
    assert "pytest-collect" in steps
    argv, tiers = steps["pytest-collect"]
    assert "--collect-only" in argv
    assert set(tiers.split()) == {"quick", "core", "full"}
    assert "pytest-suite" in steps
    argv, tiers = steps["pytest-suite"]
    assert argv[1:4] == ["-m", "pytest", "tests"]
    assert "-rs" in argv  # skips/quarantine stay visible
    assert tiers.split() == ["full"]


def test_quarantine_list_matches_guard_users():
    users = set()
    tests_dir = os.path.join(ROOT, "tests")
    for name in os.listdir(tests_dir):
        if name.startswith("test_") and name.endswith(".py"):
            if "require_harness(" in _read(os.path.join("tests", name)):
                users.add(name)
    listed = set(re.findall(r"tests/(test_\w+\.py)",
                            _read("REGRESSION_QUARANTINE.md")))
    assert users == listed, (users ^ listed)
    doc = _read("REGRESSION_QUARANTINE.md")
    assert "Owner" in doc and "2027-01-31" in doc


def test_missing_battery_harnesses_pinned_and_loud():
    # Lane D PD-28: steps naming qa_*.py harnesses absent from the
    # tree must be exactly the set documented as FAIL (not skip)
    # in REGRESSION_QUARANTINE.md. Restoring a harness or losing
    # another one breaks this guard until the doc is updated.
    import run_regression as rr
    missing = {name: rr.missing_step_script(argv)
               for name, argv, _t, _tiers in rr.STEPS
               if rr.missing_step_script(argv)}
    doc = _read("REGRESSION_QUARANTINE.md")
    documented = dict(re.findall(
        r"\| `([\w-]+)` \| `(qa_[^`]+)` \|", doc))
    assert missing == documented, (missing, documented)
    assert "FAIL, not quarantine" in doc


def test_readme_names_one_command():
    readme = _read("README.md")
    assert "python run_regression.py --full" in readme
    assert "REGRESSION_QUARANTINE.md" in readme
