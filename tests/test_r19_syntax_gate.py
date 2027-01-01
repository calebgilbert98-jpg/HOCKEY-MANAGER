"""R19: the CI Python 3.11 syntax gate must cover multiplayer/.

The gate in .github/workflows/build-native.yml ("Check Python 3.11 syntax
compatibility") exists because 3.12-only syntax (PEP 701 f-strings) compiles
fine in dev but makes PyInstaller's modulegraph silently drop the module from
the bundle on the 3.11 CI runner (v0.26.38-v0.26.41 incident). multiplayer/
modules are bundled via deferred imports, so they must be in the gate's scan
set -- otherwise a 3.12-only f-string there reproduces the silent drop.
"""
import glob
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "packaging"))


def test_the_build_runs_the_gate():
    with open(os.path.join(REPO_ROOT, ".github/workflows",
                           "build-native.yml"), encoding="utf-8") as f:
        assert "python packaging/check_syntax.py" in f.read()


def test_gate_globs_reach_multiplayer_modules():
    """The gate's own patterns must include the bundled multiplayer
    modules (net_client.py is the acceptance probe target)."""
    import check_syntax
    scanned = {path.replace(os.sep, "/") for pattern in check_syntax.PATTERNS
               for path in glob.glob(pattern, root_dir=REPO_ROOT,
                                     recursive=True)}
    for mod in ("multiplayer/net_client.py", "multiplayer/net_host.py",
                "multiplayer/protocol.py", "multiplayer/__init__.py"):
        assert mod in scanned, f"{mod} not reached by the syntax gate globs"


def test_acceptance_probe_is_312_only_syntax():
    """The R19 acceptance probe f"{x["y"]}" must be syntax that a 3.12+
    interpreter accepts (so it is exactly the class of construct the 3.11
    gate exists to catch). The gate itself runs on the real 3.11 runner in
    CI, where this is a SyntaxError."""
    probe = 'x = {"y": 1}\nprint(f"{x["y"]}")\n'
    if sys.version_info >= (3, 12):
        compile(probe, "<r19-probe>", "exec")  # must not raise on 3.12+
    else:
        try:
            compile(probe, "<r19-probe>", "exec")
        except SyntaxError:
            pass  # expected on 3.11: the gate catches it
        else:
            raise AssertionError("probe unexpectedly valid on <3.12")
