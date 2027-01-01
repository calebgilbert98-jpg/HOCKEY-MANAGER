"""The adversarial multiplayer suite, run as part of the normal tests.

Each script plays a hostile or unlucky client against the real host and
handlers, and exits non-zero when one of its checks fails.
"""
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.mark.parametrize("name", ["transport", "handler", "boundary"])
def test_chaos(name, tmp_path):
    env = dict(os.environ, PD_USER_DATA=str(tmp_path),
               QT_QPA_PLATFORM="offscreen")
    run = subprocess.run(
        [sys.executable, "-m", f"mp_adversarial.test_{name}_chaos"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=240)
    assert run.returncode == 0, (run.stdout + run.stderr)[-3000:]
    assert "0 failed" in run.stdout
