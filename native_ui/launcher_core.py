"""Launcher core: install/update state machine + install engine.

Pure logic, no Qt. The Battle.net-style launcher window
(native_ui/launcher_app.py) renders this; everything that can be
tested headlessly lives here:

- State machine: not_installed -> installing -> installed
  (-> update_ready -> updating -> installed), error from any
  working state, retry back to the pre-error resting state.
- First-install manifest fetch (latest release regardless of the
  bootstrap's own version -- updater.check_for_update only answers
  "newer than me", which is the wrong question on first run).
- Download with progress/speed/pause/cancel, SHA-256 verification
  via updater.stage_payload (hash mismatch = refusal, nothing
  installed), payload install preserving user data, rollback via
  updater._swap backup when replacing an existing install.
- Shortcut + uninstall-entry *plans* (pure data, tested here);
  applying them is Windows-only and guarded.
"""
import json
import os
import shutil
import sys
import threading
import time
import urllib.request

import user_paths
from native_ui import updater

APP_NAME = "Puck Dynasty"
EXE_NAME = "PuckDynasty.exe"
INSTALL_MARKER = ".puck-dynasty-install.json"
UNINSTALL_KEY = (r"Software\Microsoft\Windows\CurrentVersion"
                 r"\Uninstall\PuckDynasty")

STATES = ("not_installed", "installing", "installed",
           "update_ready", "updating", "error")

_TRANSITIONS = {
    "not_installed": {"installing", "installed", "error"},
    "installing": {"installed", "not_installed", "error"},
    "installed": {"update_ready", "installing", "updating",
                  "not_installed", "error"},
    "update_ready": {"updating", "installed", "error"},
    "updating": {"installed", "update_ready", "error"},
    "error": {"not_installed", "installed", "update_ready",
              "installing", "updating"},
}


class LauncherState:
    """Validated launcher state; illegal jumps raise, never lie."""

    def __init__(self, initial="not_installed"):
        if initial not in STATES:
            raise ValueError(f"unknown launcher state {initial!r}")
        self.state = initial
        self.error = None
        self._resting = initial if initial != "error" else "installed"

    def go(self, nxt, error=None):
        if nxt not in STATES:
            raise ValueError(f"unknown launcher state {nxt!r}")
        if nxt != self.state and nxt not in _TRANSITIONS[self.state]:
            raise ValueError(
                f"illegal launcher transition {self.state} -> {nxt}")
        if nxt in ("not_installed", "installed", "update_ready"):
            self._resting = nxt
        self.state = nxt
        self.error = error if nxt == "error" else None
        return self.state

    def fail(self, message):
        return self.go("error", error=str(message))

    def retry_state(self):
        """Where Retry returns to: the last resting state."""
        return self._resting


class InstallCancelled(Exception):
    pass


class DownloadControl:
    """Pause/resume/cancel flags shared UI <-> worker thread."""

    def __init__(self):
        self._pause = threading.Event()
        self._cancel = threading.Event()

    def pause(self):
        self._pause.set()

    def resume(self):
        self._pause.clear()

    def cancel(self):
        self._cancel.set()
        self._pause.clear()

    @property
    def paused(self):
        return self._pause.is_set()

    @property
    def cancelled(self):
        return self._cancel.is_set()

    def checkpoint(self):
        while self._pause.is_set() and not self._cancel.is_set():
            time.sleep(0.05)
        if self._cancel.is_set():
            raise InstallCancelled("cancelled by player")


def default_install_dir(env=None):
    env = env if env is not None else os.environ
    base = env.get("LOCALAPPDATA")
    if base:
        return os.path.join(base, "Programs", "PuckDynasty")
    # Careers live in ~/PuckDynasty here, so the program gets a folder of
    # its own inside it.
    return os.path.join(os.path.expanduser("~"), "PuckDynasty", "Programs")


def refuse_data_dir(target):
    """Raise when the program folder is, or holds, the careers folder."""
    place = os.path.normcase(os.path.realpath(target))
    data = os.path.normcase(os.path.realpath(updater.user_data_dir()))
    if data == place or data.startswith(place.rstrip(os.sep) + os.sep):
        raise OSError(
            "That folder holds your saved careers. Choose another folder "
            "for the game.")


def detect_install(target):
    """{version, exe} if a real install lives at target, else None."""
    exe = os.path.join(target, EXE_NAME)
    if not os.path.isfile(exe):
        return None
    # Read target/VERSION directly: updater.current_version falls
    # back to the running bundle, which would call a partial
    # folder "installed" at the bootstrap's own version.
    try:
        with open(os.path.join(target, "VERSION")) as f:
            version = f.read().strip()
    except OSError:
        return None
    if updater.parse_version(version) == (0, 0, 0):
        return None
    return {"version": version, "exe": exe, "dir": target}


def fetch_latest_manifest(opener=urllib.request.urlopen, timeout=15):
    """Latest release manifest for first install / repair.

    Same assets the updater consumes (update.json + *-update.zip),
    but returned even when the version equals the bootstrap's --
    on first run there is nothing installed to compare against.
    Raises on network/parse failure; caller renders offline."""
    req = urllib.request.Request(updater.API, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "PuckDynasty-Launcher"})
    with opener(req, timeout=timeout) as r:
        rel = json.load(r)
    version = ".".join(map(str, updater.parse_version(
        rel.get("tag_name"))))
    assets = {a["name"]: a for a in rel.get("assets", [])}
    manifest = {"version": version, "notes": rel.get("body") or "",
                "html_url": rel.get("html_url")}
    if updater.MANIFEST in assets:
        with opener(assets[updater.MANIFEST]["browser_download_url"],
                    timeout=timeout) as r:
            extra = json.load(r)
        # PD-25: update.json may only supply hash/size/commit;
        # version, payload URL and payload name stay bound to the
        # release tag/assets.
        if isinstance(extra, dict):
            for key in ("sha256", "size", "commit"):
                if extra.get(key):
                    manifest[key] = extra[key]
    payload = next((a for n, a in assets.items()
                    if n.endswith("-update.zip")), None)
    if payload is None:
        raise ValueError("latest release has no update payload")
    manifest.setdefault("payload_url", payload["browser_download_url"])
    manifest.setdefault("payload_name", payload["name"])
    manifest.setdefault("size", payload.get("size"))
    digest = (payload.get("digest") or "").removeprefix("sha256:")
    if digest:
        # GitHub works this one out itself from the file it serves.
        if manifest.get("sha256", digest).lower() != digest.lower():
            raise ValueError("The download couldn't be verified, so "
                             "nothing was changed.")
        manifest["sha256"] = digest
    return manifest


def plan_shortcuts(target, desktop=None, start_menu=None):
    """Shortcut plan: launcher is the front door, game is Play."""
    exe = os.path.join(target, EXE_NAME)
    plan = []
    if desktop:
        plan.append({
            "path": os.path.join(desktop, "Puck Dynasty.lnk"),
            "target": exe, "args": "--launcher",
            "working_dir": target, "icon": exe,
            "description": "Puck Dynasty Hockey Manager"})
    if start_menu:
        folder = os.path.join(start_menu, "Puck Dynasty")
        plan.append({
            "path": os.path.join(folder, "Puck Dynasty.lnk"),
            "target": exe, "args": "--launcher",
            "working_dir": target, "icon": exe,
            "description": "Puck Dynasty Hockey Manager"})
        plan.append({
            "path": os.path.join(folder, "Puck Dynasty (game).lnk"),
            "target": exe, "args": "--game",
            "working_dir": target, "icon": exe,
            "description": "Launch straight into the game"})
    return plan


def plan_uninstall_entry(target, version, size_bytes=None):
    exe = os.path.join(target, EXE_NAME)
    entry = {
        "key": UNINSTALL_KEY,
        "DisplayName": APP_NAME,
        "DisplayVersion": str(version),
        "Publisher": APP_NAME,
        "InstallLocation": target,
        "DisplayIcon": exe,
        "UninstallString": f'"{exe}" --uninstall',
        "NoModify": 1,
        "NoRepair": 1,
    }
    if size_bytes:
        entry["EstimatedSize"] = int(size_bytes) // 1024  # KB, DWORD
    return entry


def plan_install(target, manifest, desktop=None, start_menu=None):
    return {
        "target": target,
        "version": str(manifest.get("version") or ""),
        "payload_url": manifest.get("payload_url"),
        "payload_name": manifest.get("payload_name"),
        "sha256": manifest.get("sha256"),
        "size": manifest.get("size"),
        "shortcuts": plan_shortcuts(target, desktop, start_menu),
        "uninstall": plan_uninstall_entry(
            target, manifest.get("version"), manifest.get("size")),
        "user_data_dir": updater.user_data_dir(),
        "preserves_user_data": True,
    }


def download_payload(url, dest, progress=None, control=None,
                     opener=urllib.request.urlopen):
    """Download to dest.part then rename; progress(done,total,speed).

    Pause truly suspends reading; cancel removes the partial file.
    A network failure KEEPS the partial file and the next attempt
    resumes it with a Range request (GitHub release assets honour
    Range; a server that ignores it answers 200 and we restart
    cleanly). Nothing is installed from a partial download, ever:
    the SHA-256 check in install_payload gates the result."""
    if not str(url or "").lower().startswith("https://"):
        raise ValueError("download address is not https; refused")
    control = control or DownloadControl()
    part = dest + ".part"
    resume_at = os.path.getsize(part) if os.path.isfile(part) else 0
    headers = {"User-Agent": "PuckDynasty-Launcher"}
    if resume_at:
        headers["Range"] = "bytes=%d-" % resume_at
    req = urllib.request.Request(url, headers=headers)
    done, started = 0, time.monotonic()
    try:
        with opener(req, timeout=60) as r:
            status = getattr(r, "status", 200) or 200
            if resume_at and status == 206:
                done = resume_at
                mode = "ab"
                total = done + int(r.headers.get("Content-Length") or 0)
            else:
                mode = "wb"
                total = int(r.headers.get("Content-Length") or 0)
            f = open(part, mode)
            try:
                _download_body(r, f, control, progress, done, total,
                               started)
            finally:
                f.close()
        os.replace(part, dest)
        return dest
    except InstallCancelled:
        try:
            os.remove(part)
        except OSError:
            pass
        raise
    # Any other failure keeps dest.part for Range resume.


def _download_body(r, f, control, progress, done, total, started):
    last_t, last_done = None, done
    while True:
        control.checkpoint()
        chunk = r.read(1 << 18)
        if not chunk:
            break
        f.write(chunk)
        done += len(chunk)
        now = time.monotonic()
        if progress and (last_t is None or now - last_t >= 0.15):
            span = now - (last_t or started)
            speed = ((done - last_done) / span) if span > 0 else 0
            progress(done, total, speed)
            last_t, last_done = now, done
    if progress:
        progress(done, total or done, 0)


def _copy_tree_progress(stage, target, progress=None, control=None):
    control = control or DownloadControl()
    files = []
    for root, _dirs, names in os.walk(stage):
        for name in names:
            src = os.path.join(root, name)
            files.append((src, os.path.relpath(src, stage),
                          os.path.getsize(src)))
    total = sum(s for _s, _r, s in files) or 1
    done = 0
    for src, rel, size in files:
        control.checkpoint()
        if rel.split(os.sep)[0] in updater.PRESERVE:
            continue
        dst = os.path.join(target, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        done += size
        if progress:
            progress(done, total, 0)
    return done


def install_payload(zip_path, target, expected_sha=None,
                    progress=None, control=None):
    """Verify + install payload zip into target. Returns version.

    Hash mismatch raises before anything in target is touched
    (updater.stage_payload). Replacing an existing install goes
    through updater._swap so .rollback holds the previous version;
    a fresh install copies with progress. User data lives outside
    target (%LOCALAPPDATA%\\PuckDynasty) and PRESERVE names inside
    target are never overwritten."""
    refuse_data_dir(target)
    stage = updater.stage_payload(zip_path, expected_sha)
    installed = sorted(set(os.listdir(stage)) - updater.PRESERVE)
    # Lane K: rescue careers/settings from every legacy location
    # inside target before copying over it, even on the fresh-copy
    # path (a folder with careers but no VERSION/exe pair reads as
    # "not installed" and was copied over in place).
    if os.path.isdir(target):
        updater.rescue_user_data(target)
    existing = detect_install(target)
    if existing:
        updater._swap(stage, target)
        if progress:
            progress(1, 1, 0)
    else:
        os.makedirs(target, exist_ok=True)
        _copy_tree_progress(stage, target, progress, control)
    version = updater.current_version(target)
    marker = {"version": version, "installed_by": "launcher",
              "installed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
              "names": installed}
    try:
        with open(os.path.join(target, INSTALL_MARKER), "w") as f:
            json.dump(marker, f)
    except OSError:
        pass
    return version


# Top-level names every build has put in the program folder.
_PROGRAM_NAMES = (EXE_NAME, "_internal", "VERSION", "BUILD", "BUILD.json",
                  "README.md", "LICENSE", ".rollback", updater.MARKER,
                  INSTALL_MARKER)


def program_paths(target):
    """What in ``target`` belongs to the game: the names the installer
    wrote down and the ones every build has. Careers, settings and
    anything else a person keeps in that folder are not on the list."""
    names = set(_PROGRAM_NAMES)
    try:
        with open(os.path.join(target, INSTALL_MARKER),
                  encoding="utf-8") as f:
            names.update(str(n) for n in json.load(f).get("names") or ()
                         if os.path.basename(str(n)) == str(n))
    except (OSError, ValueError, AttributeError):
        pass
    names -= set(user_paths.USER_DATA_NAMES) | {"", ".", ".."}
    return sorted(os.path.join(target, n) for n in names
                  if os.path.lexists(os.path.join(target, n)))


def uninstall(target, shortcuts=(), wait_for_pid=None):
    """Remove the game from ``target``. Careers and settings stay: any
    still in the program folder are copied out first, and a folder that
    holds the careers is refused. Returns the paths that go.

    On Windows a running program cannot delete itself, so a small script
    does it once this process has closed."""
    if not detect_install(target):
        raise OSError("No installed game was found in that folder.")
    refuse_data_dir(target)
    updater.rescue_user_data(target)
    paths = program_paths(target)
    for shortcut in shortcuts:
        try:
            os.remove(shortcut["path"])
        except OSError:
            pass
    if sys.platform == "win32" and wait_for_pid:
        _delete_after_exit_windows(paths, target, wait_for_pid)
    else:
        for path in paths:
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path, ignore_errors=True)
            else:
                os.remove(path)
        try:
            os.rmdir(target)  # only when nothing of the player's is left
        except OSError:
            pass
    remove_uninstall_entry_windows(target)
    return paths


def _delete_after_exit_windows(paths, target, pid):
    import subprocess
    import tempfile

    def _q(v):
        return "'" + str(v).replace("'", "''") + "'"
    lines = [f"Wait-Process -Id {int(pid)} -Timeout 60 "
             "-ErrorAction SilentlyContinue", "Start-Sleep -Seconds 1"]
    lines += [f"Remove-Item -LiteralPath {_q(p)} -Recurse -Force "
              "-ErrorAction SilentlyContinue" for p in paths]
    lines.append(f"if (-not (Get-ChildItem -LiteralPath {_q(target)} -Force "
                 "-ErrorAction SilentlyContinue)) { Remove-Item -LiteralPath "
                 f"{_q(target)} -Force -ErrorAction SilentlyContinue }}")
    fd, script = tempfile.mkstemp(prefix="pd_uninstall_", suffix=".ps1")
    with os.fdopen(fd, "w", encoding="utf-8-sig") as f:
        f.write("\n".join(lines) + "\n")
    subprocess.Popen(
        ["powershell", "-NoProfile", "-NonInteractive",
         "-ExecutionPolicy", "Bypass", "-File", script],
        cwd=tempfile.gettempdir(),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def remove_uninstall_entry_windows(target):
    if sys.platform != "win32":
        return False
    import winreg
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER,
                         plan_uninstall_entry(target, "")["key"])
    except OSError:
        return False
    return True


def uninstall_plan(target, remove_user_data=False):
    """What --uninstall removes. Careers/settings survive unless
    the player explicitly opts in (same promise as Inno v1)."""
    return {
        "remove_dir": target,
        "remove_paths": program_paths(target),
        "remove_shortcuts": True,
        "remove_uninstall_entry": True,
        "remove_user_data": bool(remove_user_data),
        "user_data_dir": updater.user_data_dir(),
    }


# ---- Windows-only application of plans (guarded, untested here) ----

def apply_shortcuts_windows(plan):
    """Create .lnk files via PowerShell WScript.Shell COM."""
    if sys.platform != "win32":
        return False
    import subprocess
    for sc in plan:
        os.makedirs(os.path.dirname(sc["path"]), exist_ok=True)
        def _q(v):  # PowerShell single-quoted literal (PD-25)
            return "'" + str(v).replace("'", "''") + "'"
        script = (
            "$s=(New-Object -ComObject WScript.Shell)"
            f".CreateShortcut({_q(sc['path'])});"
            f"$s.TargetPath={_q(sc['target'])};"
            f"$s.Arguments={_q(sc['args'])};"
            f"$s.WorkingDirectory={_q(sc['working_dir'])};"
            f"$s.IconLocation={_q(sc['icon'])};"
            f"$s.Description={_q(sc['description'])};$s.Save()")
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive",
             "-Command", script], check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return True


def apply_uninstall_entry_windows(entry):
    if sys.platform != "win32":
        return False
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                          entry["key"]) as key:
        for name, value in entry.items():
            if name == "key":
                continue
            kind = (winreg.REG_DWORD if isinstance(value, int)
                    else winreg.REG_SZ)
            winreg.SetValueEx(key, name, 0, kind, value)
    return True
