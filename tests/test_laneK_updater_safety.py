"""Lane K guard: updates/rollback can never delete careers.

Reproduces the v0.26.93 data-loss (careers in _internal/saves moved
to .rollback by one update, deleted by the next), the partial-swap
split install, the exe-only helper, and pins the fixes. Standalone
(no pytest/PySide6 needed): python tests/test_laneK_updater_safety.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

import pytest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from native_ui import updater
import user_paths

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def _put_back(tmp_path, monkeypatch):
    """Each test's own user data and temp folder, gone again afterwards."""
    monkeypatch.setenv("PD_USER_DATA", str(tmp_path / "user"))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))


def _mk(root, version):
    os.makedirs(os.path.join(root, "_internal"), exist_ok=True)
    with open(os.path.join(root, "PuckDynasty.exe"), "w") as f:
        f.write("exe-" + version)
    with open(os.path.join(root, "VERSION"), "w") as f:
        f.write(version)
    with open(os.path.join(root, "_internal", "lib.txt"), "w") as f:
        f.write(version)


def _read(path):
    with open(path) as f:
        return f.read()


def _fresh_userdata(tmp):
    ud = os.path.join(tmp, "userdata")
    os.environ["PD_USER_DATA"] = ud
    return ud


def test_two_updates_and_rollback_careers_survive():
    tmp = tempfile.mkdtemp()
    ud = _fresh_userdata(tmp)
    install = os.path.join(tmp, "PuckDynasty")
    _mk(install, "0.26.93")
    # Careers where the frozen game actually wrote them + top level.
    os.makedirs(os.path.join(install, "_internal", "saves"))
    with open(os.path.join(install, "_internal", "saves",
                           "career.hm"), "w") as f:
        f.write("CAREER-INTERNAL")
    with open(os.path.join(install, "_internal", "settings.json"),
              "w") as f:
        f.write('{"fog":true}')
    os.makedirs(os.path.join(install, "saves"))
    with open(os.path.join(install, "saves", "top.hm"), "w") as f:
        f.write("CAREER-TOP")

    for ver in ("0.26.94", "0.26.95"):
        stage = os.path.join(tmp, "stage" + ver)
        _mk(stage, ver)
        updater.apply_update(stage, install, relaunch=False)
        assert _read(os.path.join(install, "VERSION")) == ver
        # Careers survive in user data after EVERY update.
        assert _read(os.path.join(ud, "saves", "career.hm")) == \
            "CAREER-INTERNAL", ver
        assert _read(os.path.join(ud, "saves", "top.hm")) == \
            "CAREER-TOP", ver
        assert json.load(open(os.path.join(
            ud, "settings.json")))["fog"] is True
        # Rollback retained: previous version, not deleted.
        prev = "0.26.93" if ver == "0.26.94" else "0.26.94"
        assert _read(os.path.join(install, ".rollback",
                                  "VERSION")) == prev

    # Rollback restores previous version; careers still survive.
    updater.cli(["x", "--rollback", install])
    assert _read(os.path.join(install, "VERSION")) == "0.26.94"
    assert _read(os.path.join(ud, "saves", "career.hm")) == \
        "CAREER-INTERNAL"
    assert _read(os.path.join(install, "saves", "top.hm")) == \
        "CAREER-TOP"


def test_locked_file_mid_backup_restores_install_and_rollback():
    tmp = tempfile.mkdtemp()
    ud = _fresh_userdata(tmp)
    install = os.path.join(tmp, "inst")
    stage = os.path.join(tmp, "stage")
    _mk(install, "0.26.93")
    _mk(stage, "0.26.94")
    os.makedirs(os.path.join(install, "_internal", "saves"))
    with open(os.path.join(install, "_internal", "saves",
                           "career.hm"), "w") as f:
        f.write("CAREER")
    # Pre-existing rollback from an earlier update must survive a
    # failed update too.
    _mk(os.path.join(install, ".rollback"), "0.26.92")

    real_replace = os.replace
    calls = [0]

    def flaky(src, dst):
        calls[0] += 1
        if calls[0] == 2:
            raise PermissionError("locked file (simulated)")
        return real_replace(src, dst)

    updater.os.replace = flaky
    try:
        try:
            updater._swap(stage, install)
            raise AssertionError("swap should have raised")
        except PermissionError:
            pass
    finally:
        updater.os.replace = real_replace
    # Install restored exactly -- no split between install/.rollback.
    assert _read(os.path.join(install, "VERSION")) == "0.26.93"
    assert _read(os.path.join(install, "PuckDynasty.exe")) == \
        "exe-0.26.93"
    assert _read(os.path.join(install, "_internal", "lib.txt")) == \
        "0.26.93"
    assert _read(os.path.join(install, ".rollback", "VERSION")) == \
        "0.26.92"
    assert _read(os.path.join(ud, "saves", "career.hm")) == "CAREER"
    leftovers = [n for n in os.listdir(install)
                 if n.startswith(".rollback-")]
    assert leftovers == [], leftovers


def test_copy_failure_and_bad_payload_restore():
    tmp = tempfile.mkdtemp()
    _fresh_userdata(tmp)
    install = os.path.join(tmp, "inst")
    _mk(install, "0.26.93")
    # Payload with no VERSION: refused, old install intact.
    stage = os.path.join(tmp, "stage")
    os.makedirs(os.path.join(stage, "_internal"))
    with open(os.path.join(stage, "PuckDynasty.exe"), "w") as f:
        f.write("exe-new")
    try:
        updater._swap(stage, install)
        raise AssertionError("bad payload should have raised")
    except ValueError:
        pass
    assert _read(os.path.join(install, "VERSION")) == "0.26.93"
    assert _read(os.path.join(install, "_internal", "lib.txt")) == \
        "0.26.93"


def test_payload_user_data_never_clobbers():
    tmp = tempfile.mkdtemp()
    ud = _fresh_userdata(tmp)
    install = os.path.join(tmp, "inst")
    stage = os.path.join(tmp, "stage")
    _mk(install, "0.26.93")
    _mk(stage, "0.26.94")
    os.makedirs(os.path.join(install, "saves"))
    with open(os.path.join(install, "saves", "career.hm"), "w") as f:
        f.write("MINE")
    # Hostile/stale payload carrying its own saves/settings.
    os.makedirs(os.path.join(stage, "_internal", "saves"))
    with open(os.path.join(stage, "_internal", "saves",
                           "career.hm"), "w") as f:
        f.write("PAYLOAD")
    with open(os.path.join(stage, "_internal", "settings.json"),
              "w") as f:
        f.write('{"fog":false}')
    # The same again at the top level of the payload.
    os.makedirs(os.path.join(stage, "saves"))
    with open(os.path.join(stage, "saves", "career.hm"), "w") as f:
        f.write("PAYLOAD")
    updater.apply_update(stage, install, relaunch=False)
    assert _read(os.path.join(install, "saves", "career.hm")) == "MINE"
    assert _read(os.path.join(ud, "saves", "career.hm")) == "MINE"
    assert not os.path.exists(os.path.join(
        install, "_internal", "saves", "career.hm"))


def test_rescue_failure_aborts_before_touching_install():
    tmp = tempfile.mkdtemp()
    blocker = os.path.join(tmp, "userdata-is-a-file")
    with open(blocker, "w") as f:
        f.write("x")
    os.environ["PD_USER_DATA"] = blocker
    install = os.path.join(tmp, "inst")
    stage = os.path.join(tmp, "stage")
    _mk(install, "0.26.93")
    _mk(stage, "0.26.94")
    os.makedirs(os.path.join(install, "_internal", "saves"))
    with open(os.path.join(install, "_internal", "saves",
                           "career.hm"), "w") as f:
        f.write("CAREER")
    try:
        updater._swap(stage, install)
        raise AssertionError("rescue failure should abort the swap")
    except OSError:
        pass
    assert _read(os.path.join(install, "VERSION")) == "0.26.93"
    assert _read(os.path.join(install, "_internal", "saves",
                              "career.hm")) == "CAREER"


def test_migration_never_overwrites_conflicting_career():
    tmp = tempfile.mkdtemp()
    ud = _fresh_userdata(tmp)
    install = os.path.join(tmp, "inst")
    _mk(install, "0.26.93")
    os.makedirs(os.path.join(ud, "saves"))
    with open(os.path.join(ud, "saves", "career.hm"), "w") as f:
        f.write("CURRENT")
    os.makedirs(os.path.join(install, ".rollback", "_internal",
                             "saves"))
    with open(os.path.join(install, ".rollback", "_internal",
                           "saves", "career.hm"), "w") as f:
        f.write("STRANDED-OLDER")
    copied, errors = user_paths.migrate_legacy_user_data(
        install=install, dest=ud)
    assert errors == []
    assert _read(os.path.join(ud, "saves", "career.hm")) == "CURRENT"
    assert _read(os.path.join(ud, "saves",
                              "career.recovered.hm")) == \
        "STRANDED-OLDER"


def test_helper_copies_full_install_not_exe_only():
    tmp = tempfile.mkdtemp()
    _fresh_userdata(tmp)
    install = os.path.join(tmp, "inst")
    _mk(install, "0.26.93")
    os.makedirs(os.path.join(install, "saves"))
    with open(os.path.join(install, "saves", "career.hm"), "w") as f:
        f.write("CAREER")
    _mk(os.path.join(install, ".rollback"), "0.26.92")
    captured = {}
    real_popen = updater.subprocess.Popen

    def fake_popen(cmd, **kw):
        captured["cmd"] = cmd
        captured["cwd"] = kw.get("cwd")

    updater.subprocess.Popen = fake_popen
    had_frozen = hasattr(sys, "frozen")
    old_exe = sys.executable
    try:
        sys.frozen = True
        sys.executable = os.path.join(install, "PuckDynasty.exe")
        updater.launch_helper(os.path.join(tmp, "stage"), install)
    finally:
        updater.subprocess.Popen = real_popen
        if not had_frozen:
            del sys.frozen
        sys.executable = old_exe
    helper_dir = captured["cwd"]
    # One-folder build needs _internal beside the exe to start.
    assert os.path.isfile(os.path.join(helper_dir, "PuckDynasty.exe"))
    assert os.path.isfile(os.path.join(helper_dir, "_internal",
                                       "lib.txt"))
    # Careers/rollback are not dragged into the helper copy.
    assert not os.path.exists(os.path.join(helper_dir, "saves"))
    assert not os.path.exists(os.path.join(helper_dir, ".rollback"))
    assert captured["cmd"][1] == "--apply-update"


def test_wait_for_exit_never_kills_pid0_on_windows_path():
    # Live process (us): times out, does not signal.
    assert updater._wait_for_exit(os.getpid(), timeout=0.3) is False
    # Dead pid: returns True.
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    assert updater._wait_for_exit(proc.pid, timeout=5) is True
    # On Windows it waits on the process handle and never calls os.kill
    # (signal 0 there is a Ctrl+C to the whole console).
    import ctypes

    class _Call:
        def __init__(self, answers):
            self.answers = list(answers)
            self.calls = 0

        def __call__(self, *args):
            self.calls += 1
            return self.answers.pop(0) if len(self.answers) > 1 \
                else self.answers[0]

    def no_kill(*args):
        raise AssertionError("os.kill on the Windows path")
    real = (sys.platform, os.kill, getattr(ctypes, "WinDLL", None))
    try:
        for waits, want in (([258, 0], True), ([258], False)):
            kernel = type("K", (), {})()
            kernel.OpenProcess = _Call([77])
            kernel.WaitForSingleObject = _Call(waits)
            kernel.CloseHandle = _Call([1])
            ctypes.WinDLL = lambda *a, **k: kernel
            sys.platform, os.kill = "win32", no_kill
            assert updater._wait_for_exit(4321, timeout=0.05) is want
            assert kernel.CloseHandle.calls == 1
    finally:
        sys.platform, os.kill = real[:2]
        if real[2] is None:
            del ctypes.WinDLL
        else:
            ctypes.WinDLL = real[2]
    # apply_update refuses to swap under a running game.
    tmp = tempfile.mkdtemp()
    _fresh_userdata(tmp)
    install = os.path.join(tmp, "inst")
    stage = os.path.join(tmp, "stage")
    _mk(install, "0.26.93")
    _mk(stage, "0.26.94")
    # Shorten the wait for the test via a wrapper.
    real_wait = updater._wait_for_exit
    updater._wait_for_exit = lambda pid, timeout=60.0: \
        real_wait(pid, timeout=0.3)
    try:
        try:
            updater.apply_update(stage, install,
                                 wait_pid=os.getpid(), relaunch=False)
            raise AssertionError("should refuse while game running")
        except TimeoutError:
            pass
    finally:
        updater._wait_for_exit = real_wait
    assert _read(os.path.join(install, "VERSION")) == "0.26.93"


def test_saves_and_settings_resolve_to_user_data():
    tmp = tempfile.mkdtemp()
    ud = _fresh_userdata(tmp)
    assert user_paths.saves_dir() == os.path.join(ud, "saves")
    assert user_paths.settings_path() == os.path.join(
        ud, "settings.json")
    import settings_store
    os.makedirs(ud, exist_ok=True)
    with open(os.path.join(ud, "settings.json"), "w") as f:
        json.dump({"simulation": {"scoring_rate": 1.25}}, f)
    loaded = settings_store.load_settings()
    assert loaded["simulation"]["scoring_rate"] == 1.25


def test_manifest_stamps_commit_and_refuses_version_mismatch():
    tmp = tempfile.mkdtemp()
    dist = os.path.join(tmp, "dist")
    ver = open(os.path.join(ROOT, "VERSION")).read().strip()
    _mk(os.path.join(dist, "PuckDynasty"), ver)
    env = dict(os.environ, PD_BUILD_COMMIT="abc123deadbeef")
    out = subprocess.run(
        [sys.executable,
         os.path.join(ROOT, "packaging", "make_update_manifest.py"),
         ver, dist],
        cwd=ROOT, env=env, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    manifest = json.load(open(os.path.join(dist, "update.json")))
    assert manifest["commit"] == "abc123deadbeef"
    assert manifest["version"] == ver
    with zipfile.ZipFile(os.path.join(
            dist, f"PuckDynasty-v{ver}-update.zip")) as z:
        stamp = json.loads(z.read("BUILD.json"))
        assert stamp == {"version": ver,
                         "commit": "abc123deadbeef"}
        assert z.read("VERSION").decode().strip() == ver
        assert z.read("BUILD").decode().strip() == "abc123deadbeef"
    # Version mismatch vs repo VERSION: refuse, no payload shipped.
    out = subprocess.run(
        [sys.executable,
         os.path.join(ROOT, "packaging", "make_update_manifest.py"),
         "9.9.9", dist],
        cwd=ROOT, env=env, capture_output=True, text=True)
    assert out.returncode != 0
    assert "version mismatch" in (out.stdout + out.stderr)


def test_missing_hash_refused():
    tmp = tempfile.mkdtemp()
    _fresh_userdata(tmp)
    payload = os.path.join(tmp, "p.zip")
    with zipfile.ZipFile(payload, "w") as z:
        z.writestr("VERSION", "0.26.94")
    for bad in (None, ""):
        try:
            updater.stage_payload(payload, bad)
            raise AssertionError("missing hash must be refused")
        except ValueError:
            pass


def test_crash_report_names_build():
    tmp = tempfile.mkdtemp()
    ud = _fresh_userdata(tmp)
    import crash_report
    path = crash_report.write_crash_report(
        ValueError("boom"), context="laneK guard")
    assert path and os.path.isfile(path)
    text = _read(path)
    ver = open(os.path.join(ROOT, "VERSION")).read().strip()
    assert f"Version: {ver}" in text
    assert "Build: dev" in text  # repo BUILD placeholder
    # Logs land in user data, not beside the module (_internal).
    assert os.path.realpath(path).startswith(os.path.realpath(ud))


def main():
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    for name, fn in tests:
        fn()
        print(f"  ok {name}")
    print(f"test_laneK_updater_safety: PASS ({len(tests)} tests)")


if __name__ == "__main__":
    main()
