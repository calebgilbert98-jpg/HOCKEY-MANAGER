"""Steam-style self-update for Puck Dynasty (no Qt imports: the apply
helper runs from a temp copy of the exe before any UI exists).

Flow: check GitHub Releases -> find update.json manifest asset ->
download payload zip -> verify SHA-256 -> stage -> copy exe to temp
as helper -> helper waits for app exit, backs up current install to
<install>/.rollback, swaps payload in (preserving saves/settings/
logs), relaunches. `--rollback` restores the backup the same way.
User data lives outside the install dir when frozen
(%LOCALAPPDATA%\\PuckDynasty) so updates never touch careers.

The helper has no UI, so it leaves a small marker file in the install
dir saying how it went; the relaunched game reads (and deletes) it
and tells the player, in plain words, "done" or "didn't finish".
Nothing technical (hashes, paths, URLs) is ever shown to the player:
verification still happens here, error text stays plain.
"""
import hashlib, json, os, re, shutil, subprocess, sys, tempfile
import time, urllib.request, zipfile

REPO = "calebgilbert98-jpg/HOCKEY-MANAGER"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
PRESERVE = {"saves", "settings.json", "logs", ".rollback", "user_data"}
MANIFEST = "update.json"
MARKER = ".update-result.json"  # helper -> relaunched game: done/failed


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


def install_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def user_data_dir():
    if os.environ.get("PD_USER_DATA"):
        return os.environ["PD_USER_DATA"]
    if getattr(sys, "frozen", False):
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "PuckDynasty")
    return install_dir()  # dev tree: keep today's behaviour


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
    if MANIFEST in assets:  # preferred: signed-by-hash manifest
        with opener(assets[MANIFEST]["browser_download_url"],
                    timeout=timeout) as r:
            manifest.update(json.load(r))
    payload = next((a for n, a in assets.items()
                    if n.endswith("-update.zip")), None)
    if payload is None:
        return None
    manifest.setdefault("payload_url", payload["browser_download_url"])
    manifest.setdefault("payload_name", payload["name"])
    digest = (payload.get("digest") or "").removeprefix("sha256:")
    if digest:
        manifest.setdefault("sha256", digest)
    return manifest


def download(url, dest, progress=None, opener=urllib.request.urlopen):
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


def stage_payload(zip_path, expected_sha=None):
    # SHA-256 is verified here, internally; the player only ever sees
    # the plain sentence, never the hash itself.
    if expected_sha and sha256(zip_path) != expected_sha.lower():
        raise ValueError("The update didn't download correctly, so "
                         "nothing was changed.")
    stage = tempfile.mkdtemp(prefix="puckdynasty-update-")
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():  # zip-slip guard
            if os.path.isabs(name) or ".." in name.split("/"):
                raise ValueError("That update file wasn't safe to "
                                 "install, so nothing was changed.")
        z.extractall(stage)
    # Payload may wrap everything in one top folder (dist/PuckDynasty).
    entries = [e for e in os.listdir(stage) if e not in PRESERVE]
    if len(entries) == 1 and os.path.isdir(os.path.join(stage, entries[0])):
        stage = os.path.join(stage, entries[0])
    return stage


def _swap(stage, target):
    """Replace target contents with stage, preserving user data.
    Current install is backed up to target/.rollback first."""
    rollback = os.path.join(target, ".rollback")
    if os.path.isdir(rollback):
        shutil.rmtree(rollback)
    os.makedirs(rollback)
    for name in os.listdir(target):
        if name in PRESERVE:
            continue
        src = os.path.join(target, name)
        shutil.move(src, os.path.join(rollback, name))
    try:
        for name in os.listdir(stage):
            if name in PRESERVE:
                continue
            src, dst = os.path.join(stage, name), os.path.join(target, name)
            (shutil.copytree if os.path.isdir(src) else shutil.copy2)(src, dst)
    except Exception:
        _restore_rollback(target)  # never leave a half-swapped install
        raise


def _restore_rollback(target):
    rollback = os.path.join(target, ".rollback")
    if not os.path.isdir(rollback):
        raise FileNotFoundError("No rollback backup available.")
    for name in os.listdir(target):
        if name in PRESERVE:
            continue
        p = os.path.join(target, name)
        shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
    for name in os.listdir(rollback):
        shutil.move(os.path.join(rollback, name), os.path.join(target, name))
    shutil.rmtree(rollback, ignore_errors=True)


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


def apply_update(stage, target, wait_pid=None, relaunch=True):
    if wait_pid:
        for _ in range(300):  # up to ~60s for the app to exit
            try:
                os.kill(wait_pid, 0)
            except OSError:
                break
            time.sleep(0.2)
    _swap(stage, target)
    write_update_marker(target, "done", current_version(target))
    if relaunch:
        _relaunch(target)


def launch_helper(stage, target):
    """Copy ourselves to temp (install exe gets replaced) and apply."""
    helper = os.path.join(tempfile.mkdtemp(prefix="pd-helper-"),
                          "PuckDynastyUpdater.exe" if getattr(sys, "frozen", False)
                          else "updater.py")
    shutil.copy2(sys.executable if getattr(sys, "frozen", False)
                 else os.path.abspath(__file__), helper)
    cmd = [helper, "--apply-update", stage, target, str(os.getpid())]
    if not getattr(sys, "frozen", False):
        cmd.insert(0, sys.executable)
    subprocess.Popen(cmd, close_fds=True)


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
