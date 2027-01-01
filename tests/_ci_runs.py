"""Does CI run a given test file before a release?"""
import importlib.util
import os
import re

_HERE = os.path.dirname(os.path.abspath(__file__))
_FLOWS = os.path.join(os.path.dirname(_HERE), ".github", "workflows")


def _flow(name):
    with open(os.path.join(_FLOWS, name), encoding="utf-8") as fh:
        return fh.read()


def ci_runs(test_file):
    """True when the release waits for a suite that holds this file."""
    build, suite = _flow("build-native.yml"), _flow("tests.yml")
    if not ("uses: ./.github/workflows/tests.yml" in build
            and re.search(r"needs: \[[^\]]*full-suite[^\]]*\]", build)
            and "python tests/run_all.py" in suite):
        return False
    spec = importlib.util.spec_from_file_location(
        "_run_all_for_ci", os.path.join(_HERE, "run_all.py"))
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    return os.path.basename(test_file) in runner.test_files()
