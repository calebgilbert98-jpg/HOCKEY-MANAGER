"""Steam-style self-update for Puck Dynasty (no Qt imports: the apply
helper runs from a temp copy of the install before any UI exists).

Flow: check GitHub Releases -> find update.json manifest asset ->
download payload zip -> verify SHA-256 -> stage -> copy the whole
install (exe + _internal) to temp as helper -> helper waits for app
exit, rescues user data, backs up current install to
<install>/.rollback, swaps payload in, relaunches. `--rollback`
restores the backup the same way.

Careers/settings/logs live OUTSIDE the install dir when frozen
(%LOCALAPPDATA%\\PuckDynasty, see user_paths.py). Defence in depth
(lane K, 2026-12-30 -- the old code preserved only a top-level
``saves``, so ``_internal\\saves`` careers were moved into .rollback
by one update and deleted by the next):

1. Before any swap/rollback, user data is rescued (copied, never
   moved) from every legacy location -- install, _internal,
   .rollback, .rollback/_internal -- into user_data_dir(). If a
   rescue copy fails, the update aborts before touching the install.
2. The whole swap (backup moves included) runs inside one try; any
   failure restores the previous install exactly. The previous
   .rollback is only replaced after the new install is fully in
   place and verified, so a failed update never destroys the
   rollback either.
3. The helper is a full copy of the install (exe + _internal), not
   the exe alone -- a one-folder PyInstaller build cannot start
   without _internal beside it.
4. Waiting for the app to exit uses a real process wait on Windows
   (OpenProcess/WaitForSingleObject). os.kill(pid, 0) is NOT a
   liveness check there (signal 0 is a console Ctrl+C event).

The helper has no UI, so it leaves a small marker file in the install
dir saying how it went; the relaunched game reads (and deletes) it
and tells the player, in plain words, "done" or "didn't finish".
Nothing technical (hashes, paths, URLs) is ever shown to the player:
verification still happens here, error text stays plain.
"""
import hashlib, json, os, re, shutil, subprocess, sys, tempfile
import time, urllib.request, zipfile

try:
    import user_paths
except ImportError:  # dev tree without repo root on sys.path yet
    sys.path.insert(0, os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    import user_paths

REPO = "calebgilbert98-jpg/HOCKEY-MANAGER"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
PRESERVE = {*user_paths.USER_DATA_NAMES, ".rollback"}
MANIFEST = "update.json"
MARKER = ".update-result.json"  # helper -> relaunched game: done/failed
# User-data names that must never be taken from a payload or deleted
# from a nested location (e.g. _internal/saves in a legacy install).
_NESTED_PRESERVE = set(user_paths.USER_DATA_NAMES)


def parse_version(text):
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", str(text or ""))
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def current_version(root=None):
    for base in filter(None, [root, getattr(sys, "_MEIPASS", None),
                              os.path.dirname(os.path.abspath(__file__))]):
        for p in (os.path.join(base, "VERSION"),
                  os.path.join(base, "..", "VERSION")):
            try:
                return open(p).read().strip()
            except OSError:
                pass
    return "0.0.0"


def current_build(root=None):
    """{'version', 'commit'} stamped into the payload by
    packaging/make_update_manifest.py (BUILD.json), so a bug report
    names the exact build. {} for builds predating the stamp."""
    for base in filter(None, [root, getattr(sys, "_MEIPASS", None),
                              os.path.dirname(os.path.abspath(__file__))]):
        for p in (os.path.join(base, "BUILD.json"),
                  os.path.join(base, "..", "BUILD.json")):
            try:
                with open(p) as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    return data
            except (OSError, ValueError):
                pass
    # Plain BUILD stamp (CI writes the commit SHA; repo placeholder
    # is "dev") -- present in full/installer builds, not only in
    # update payloads.
    for base in filter(None, [root, getattr(sys, "_MEIPASS", None),
                              os.path.dirname(os.path.abspath(__file__))]):
        for p in (os.path.join(base, "BUILD"),
                  os.path.join(base, "..", "BUILD")):
            try:
                commit = open(p).read().strip()
                if commit:
                    return {"version": current_version(root),
                            "commit": commit}
            except OSError:
                pass
    return {}


def install_dir():
    return user_paths.install_dir()


def user_data_dir():
    return user_paths.user_data_dir()


def rescue_user_data(target):
    """Copy careers/settings/logs out of the install tree (every
    legacy location) into user_data_dir() before the install is
    touched. Raises if any rescue copy fails -- the caller must not
    proceed with a swap that could delete the only copy."""
    _copied, errors = user_paths.migrate_legacy_user_data(
        install=target, dest=user_data_dir())
    if errors:
        raise OSError(
            "Could not copy your careers to a safe place, so nothing "
            "was changed. (" + "; ".join(errors[:3]) + ")")
    return _copied


def check_for_update(current=None, opener=urllib.request.urlopen, timeout=10):
    """Return manifest dict if a newer release exists, else None."""
    current = current or current_version()
    req = urllib.request.Request(API, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "PuckDynasty-Updater"})
    with opener(req, timeout=timeout) as r:
        rel = json.load(r)
    version = ".".join(map(str, parse_version(rel.get("tag_name"))))
    if parse_version(version) <= parse_version(current):
        return None
    assets = {a["name"]: a for a in rel.get("assets", [])}
    manifest = {"version": version, "notes": rel.get("body") or "",
                "html_url": rel.get("html_url")}
    if MANIFEST in assets:
        # Made by the same workflow as the payload, so its hash guards
        # against a damaged download, not against a forged release.
        with opener(assets[MANIFEST]["browser_download_url"],
                    timeout=timeout) as r:
            extra = json.load(r)
        # PD-25: update.json may only supply hash/size/commit;
        # version and payload URL/name stay bound to the release
        # tag/assets, so a tampered manifest cannot redirect the
        # download or fake a newer version.
        if isinstance(extra, dict):
            for key in ("sha256", "size", "commit"):
                if extra.get(key):
                    manifest[key] = extra[key]
    payload = next((a for n, a in assets.items()
                    if n.endswith("-update.zip")), None)
    if payload is None:
        return None
    manifest.setdefault("payload_url", payload["browser_download_url"])
    manifest.setdefault("payload_name", payload["name"])
    digest = (payload.get("digest") or "").removeprefix("sha256:")
    if digest:
        # GitHub works this one out itself from the file it serves.
        if manifest.get("sha256", digest).lower() != digest.lower():
            raise ValueError("The update couldn't be verified, so "
                             "nothing was changed.")
        manifest["sha256"] = digest
    return manifest


def download(url, dest, progress=None, opener=urllib.request.urlopen):
    if not str(url or "").lower().startswith("https://"):
        raise ValueError("The update download address wasn't safe, "
                         "so nothing was changed.")
    req = urllib.request.Request(url, headers={"User-Agent": "PuckDynasty-Updater"})
    done = 0
    with opener(req, timeout=60) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        while chunk := r.read(1 << 20):
            f.write(chunk); done += len(chunk)
            if progress:
                progress(done, total)
    return dest


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


MAX_PAYLOAD_FILES = 20000
MAX_PAYLOAD_BYTES = 4 * 1024 * 1024 * 1024  # uncompressed ceiling


def stage_payload(zip_path, expected_sha=None):
    # SHA-256 is verified here, internally; the player only ever sees
    # the plain sentence, never the hash itself. A payload with no
    # hash to check against is refused outright (Claude sol. 2.4,
    # verified: every real caller passes the manifest/asset digest;
    # an unverifiable exe replacement must never install).
    if not expected_sha:
        raise ValueError("The update couldn't be verified, so "
                         "nothing was changed.")
    if sha256(zip_path) != expected_sha.lower():
        raise ValueError("The update didn't download correctly, so "
                         "nothing was changed.")
    stage = tempfile.mkdtemp(prefix="puckdynasty-update-")
    with zipfile.ZipFile(zip_path) as z:
        infos = z.infolist()
        if len(infos) > MAX_PAYLOAD_FILES or sum(
                i.file_size for i in infos) > MAX_PAYLOAD_BYTES:
            raise ValueError("That update file wasn't safe to "
                             "install, so nothing was changed.")
        for info in infos:  # zip-slip / symlink guard (PD-25)
            name = info.filename
            parts = name.replace("\\", "/").split("/")
            # Unix symlink entries (mode file-type 0o120000) must
            # not be materialised: the swap copy would follow them
            # out of the staging dir.
            is_symlink = (info.external_attr >> 16) & 0o170000 == 0o120000
            if (os.path.isabs(name) or ".." in parts or is_symlink
                    or (parts and ":" in parts[0])):
                raise ValueError("That update file wasn't safe to "
                                 "install, so nothing was changed.")
        z.extractall(stage)
    # Payload may wrap everything in one top folder (dist/PuckDynasty).
    entries = [e for e in os.listdir(stage) if e not in PRESERVE]
    if len(entries) == 1 and os.path.isdir(os.path.join(stage, entries[0])):
        stage = os.path.join(stage, entries[0])
    return stage


def _target_version(target):
    """VERSION inside target only -- current_version() falls back to
    the running bundle, which would bless a payload with no VERSION
    of its own."""
    try:
        return open(os.path.join(target, "VERSION")).read().strip()
    except OSError:
        return ""


def _remove(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.remove(path)


def _copy_payload_tree(src, dst):
    """Copy one payload entry in, never taking user-data names from
    the payload at any depth (a payload _internal/saves or
    _internal/settings.json must not clobber the player's)."""
    if os.path.isdir(src):
        shutil.copytree(
            src, dst,
            ignore=lambda _d, names: [n for n in names
                                      if n in _NESTED_PRESERVE])
    else:
        shutil.copy2(src, dst)


def _swap(stage, target):
    """Replace target contents with stage, preserving user data.
    Current install is backed up to target/.rollback.

    Atomicity contract: rescue first (abort untouched on failure);
    every move/copy inside one try; on any failure the previous
    install and the previous .rollback are restored exactly; the
    previous .rollback is deleted only after the new install is in
    place and verified."""
    if not os.path.isdir(stage):
        raise FileNotFoundError("The update files are missing, so "
                                "nothing was changed.")
    rescue_user_data(target)
    os.makedirs(target, exist_ok=True)
    rollback = os.path.join(target, ".rollback")
    stamp = f"{os.getpid()}-{int(time.time())}"
    new_backup = os.path.join(target, f".rollback-new-{stamp}")
    old_backup = os.path.join(target, f".rollback-old-{stamp}")
    moved_out = []   # names moved target -> new_backup
    copied_in = []   # names copied stage -> target
    rotated_old = False
    try:
        os.makedirs(new_backup)
        for name in sorted(os.listdir(target)):
            if name in PRESERVE or name in (os.path.basename(new_backup),
                                            os.path.basename(old_backup)):
                continue
            os.replace(os.path.join(target, name),
                        os.path.join(new_backup, name))
            moved_out.append(name)
        for name in sorted(os.listdir(stage)):
            if name in PRESERVE:
                continue
            # Noted first: a copy that stops halfway must be cleared too.
            copied_in.append(name)
            _copy_payload_tree(os.path.join(stage, name),
                               os.path.join(target, name))
        # Verify before committing: a payload that does not carry a
        # readable VERSION (and the exe, when the old install had
        # one) is not an install -- roll everything back.
        if parse_version(_target_version(target)) == (0, 0, 0):
            raise ValueError("The update didn't finish correctly, so "
                             "the previous version was kept.")
        if "PuckDynasty.exe" in moved_out and not os.path.isfile(
                os.path.join(target, "PuckDynasty.exe")):
            raise ValueError("The update didn't finish correctly, so "
                             "the previous version was kept.")
        # Commit: only now may the previous rollback be replaced.
        if os.path.isdir(rollback):
            os.replace(rollback, old_backup)
            rotated_old = True
        os.replace(new_backup, rollback)
        if rotated_old:
            shutil.rmtree(old_backup, ignore_errors=True)
    except Exception:
        # Restore the previous install exactly: drop whatever was
        # copied in, move the backup back, put the old rollback back.
        for name in copied_in:
            try:
                _remove(os.path.join(target, name))
            except OSError:
                pass
        for name in moved_out:
            src = os.path.join(new_backup, name)
            dst = os.path.join(target, name)
            try:
                if os.path.lexists(src) and not os.path.lexists(dst):
                    os.replace(src, dst)
            except OSError:
                pass
        if rotated_old and os.path.isdir(old_backup) \
                and not os.path.isdir(rollback):
            try:
                os.replace(old_backup, rollback)
            except OSError:
                pass
        # Something still in the backup is the only copy there is: it
        # stays until every part of the old install is back.
        if os.path.isdir(new_backup) and not os.listdir(new_backup):
            os.rmdir(new_backup)
        raise


def _restore_rollback(target):
    """Restore target/.rollback as the install, same contract as
    _swap: rescue first, all moves guarded, failure leaves the
    current install in place."""
    rollback = os.path.join(target, ".rollback")
    if not os.path.isdir(rollback):
        raise FileNotFoundError("No rollback backup available.")
    rescue_user_data(target)
    stamp = f"{os.getpid()}-{int(time.time())}"
    holding = os.path.join(target, f".rollback-holding-{stamp}")
    moved_out, moved_in = [], []
    try:
        os.makedirs(holding)
        for name in sorted(os.listdir(target)):
            if name in PRESERVE or name == os.path.basename(holding):
                continue
            os.replace(os.path.join(target, name),
                        os.path.join(holding, name))
            moved_out.append(name)
        for name in sorted(os.listdir(rollback)):
            if name in PRESERVE:
                continue
            os.replace(os.path.join(rollback, name),
                        os.path.join(target, name))
            moved_in.append(name)
        if parse_version(_target_version(target)) == (0, 0, 0):
            raise ValueError("The rollback backup is incomplete, so "
                             "nothing was changed.")
    except Exception:
        for name in moved_in:
            src = os.path.join(target, name)
            dst = os.path.join(rollback, name)
            try:
                if os.path.lexists(src) and not os.path.lexists(dst):
                    os.replace(src, dst)
            except OSError:
                pass
        for name in moved_out:
            src = os.path.join(holding, name)
            dst = os.path.join(target, name)
            try:
                if os.path.lexists(src) and not os.path.lexists(dst):
                    os.replace(src, dst)
            except OSError:
                pass
        if os.path.isdir(holding) and not os.listdir(holding):
            os.rmdir(holding)
        raise
    shutil.rmtree(holding, ignore_errors=True)
    shutil.rmtree(rollback, ignore_errors=True)


_TEMP_PREFIXES = ("puckdynasty-update-", "pd-helper-", "pd-download-",
                  "pd-launcher-")


def clean_update_temp(min_age=3600.0):
    """Delete folders earlier updates left in the temp directory: the
    download, the unpacked payload and the helper's copy of the game.
    The helper cannot delete itself while running, so the next launch
    does it. Anything touched in the last hour may belong to an update
    in progress and is left alone."""
    root = tempfile.gettempdir()
    removed = 0
    for name in os.listdir(root):
        path = os.path.join(root, name)
        if (not name.startswith(_TEMP_PREFIXES) or os.path.islink(path)
                or not os.path.isdir(path)):
            continue
        if time.time() - os.path.getmtime(path) < min_age:
            continue
        shutil.rmtree(path, ignore_errors=True)
        removed += not os.path.exists(path)
    return removed


def write_update_marker(target, status, version=None):
    """Best-effort note for the relaunched game: how the update went.
    Never raises -- a missing note must not break the update itself."""
    try:
        with open(os.path.join(target, MARKER), "w") as f:
            json.dump({"status": status, "version": version}, f)
    except OSError:
        pass


def take_update_marker(target=None):
    """Read and delete the helper's note. Returns {"status", "version"}
    or None when there is nothing to report."""
    path = os.path.join(target or install_dir(), MARKER)
    try:
        with open(path) as f:
            marker = json.load(f)
    except (OSError, ValueError):
        return None
    try:
        os.remove(path)
    except OSError:
        pass
    return marker if isinstance(marker, dict) else None


def _relaunch(target):
    exe = os.path.join(target, "PuckDynasty.exe")
    if os.path.exists(exe):
        try:
            subprocess.Popen([exe], cwd=target, close_fds=True)
        except OSError:
            pass  # marker already written; player can reopen manually


def _wait_for_exit(pid, timeout=60.0):
    """Wait until process ``pid`` exits (or timeout). Returns True if
    it exited. Windows: real process handle wait -- os.kill(pid, 0)
    there sends a console Ctrl+C event, it does not test liveness,
    and must never be used. POSIX: signal 0 is the liveness check."""
    if not pid:
        return True
    deadline = time.monotonic() + timeout
    if sys.platform == "win32":
        import ctypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.WaitForSingleObject.argtypes = (ctypes.c_void_p,
                                                 ctypes.c_uint32)
        kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
        SYNCHRONIZE = 0x00100000
        ERROR_INVALID_PARAMETER = 87    # no process has that number
        while not (handle := kernel32.OpenProcess(
                SYNCHRONIZE, False, int(pid))):
            if ctypes.get_last_error() == ERROR_INVALID_PARAMETER:
                return True
            # It is there but may not be waited on: keep looking.
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.2)
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                # WAIT_OBJECT_0 == 0: process exited.
                if kernel32.WaitForSingleObject(
                        handle, int(min(remaining, 1.0) * 1000)) == 0:
                    return True
        finally:
            kernel32.CloseHandle(handle)
    while True:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            pass  # exists, owned by someone else
        except OSError:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.2)


def apply_update(stage, target, wait_pid=None, relaunch=True):
    if wait_pid and not _wait_for_exit(wait_pid):
        # Game still running (locked files): do not swap under it.
        raise TimeoutError("The game is still running, so the update "
                           "was not applied and nothing was changed.")
    _swap(stage, target)
    write_update_marker(target, "done", current_version(target))
    if relaunch:
        _relaunch(target)


def launch_helper(stage, target):
    """Copy the whole install to temp (the install exe gets replaced)
    and apply from there. Frozen: exe + _internal -- the exe alone
    cannot start in a one-folder build. User data and the rollback
    are not copied (careers stay where they are; the helper rescues
    them before swapping). Dev: updater.py + user_paths.py."""
    helper_dir = tempfile.mkdtemp(prefix="pd-helper-")
    if getattr(sys, "frozen", False):
        src_dir = os.path.dirname(os.path.abspath(sys.executable))
        for name in os.listdir(src_dir):
            if name in PRESERVE:
                continue
            src = os.path.join(src_dir, name)
            dst = os.path.join(helper_dir, name)
            if os.path.isdir(src):
                shutil.copytree(
                    src, dst,
                    ignore=lambda _d, names: [n for n in names
                                              if n in _NESTED_PRESERVE])
            else:
                shutil.copy2(src, dst)
        helper = os.path.join(helper_dir, os.path.basename(sys.executable))
        cmd = [helper, "--apply-update", stage, target, str(os.getpid())]
    else:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        shutil.copy2(os.path.abspath(__file__),
                     os.path.join(helper_dir, "updater.py"))
        shutil.copy2(os.path.join(root, "user_paths.py"),
                     os.path.join(helper_dir, "user_paths.py"))
        cmd = [sys.executable, os.path.join(helper_dir, "updater.py"),
               "--apply-update", stage, target, str(os.getpid())]
    subprocess.Popen(cmd, close_fds=True, cwd=helper_dir)


def cli(argv):
    if len(argv) >= 4 and argv[1] == "--apply-update":
        stage, target = argv[2], argv[3]
        try:
            apply_update(stage, target,
                         wait_pid=int(argv[4]) if len(argv) > 4 else None)
        except Exception:
            # Never leave the player staring at a closed game: the old
            # version is still in place (_swap restores it), so note
            # the failure for the relaunched game to explain plainly
            # and offer a retry, then start the game back up.
            write_update_marker(target, "failed", current_version(target))
            _relaunch(target)
            return 1
        return 0
    if len(argv) >= 2 and argv[1] == "--rollback":
        _restore_rollback(argv[2] if len(argv) > 2 else install_dir())
        return 0
    return None


if __name__ == "__main__":
    raise SystemExit(cli(sys.argv) or 0)
