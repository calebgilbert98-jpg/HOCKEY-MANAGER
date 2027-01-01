"""Canonical user-data locations: careers/settings/logs live OUTSIDE
the install folder in a frozen build, so updates, reinstalls and
rollbacks can never delete them (lane K, 2026-12-30).

Why this module exists: GameSaveManager and the settings readers
anchored paths to ``dirname(__file__)``. In the one-folder PyInstaller
build that is ``<install>\\_internal``, so careers sat inside the
install tree; the updater preserved only a top-level ``saves``, the
first update moved ``_internal\\saves`` into ``.rollback`` and the
second update deleted ``.rollback`` -- careers gone. Every reader and
writer of saves/settings/logs must resolve through here.

Stdlib only, no Qt, no engine imports: the update helper (a temp copy
of the exe) and the launcher bootstrap import this too.

Locations:
- ``PD_USER_DATA`` env override (tests/tools).
- Frozen: ``%LOCALAPPDATA%\\PuckDynasty`` (home dir fallback).
- Dev tree: the repo root (this file's directory) -- unchanged
  behaviour for source runs, where saves/ already lives at the root.
"""
import json
import hashlib
import os
import shutil
import sys

# Names inside an install tree that are user data, never payload.
USER_DATA_NAMES = ("saves", "settings.json", "logs", "user_data")


def repo_root():
    return os.path.dirname(os.path.abspath(__file__))


def install_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return repo_root()


def user_data_dir():
    if os.environ.get("PD_USER_DATA"):
        return os.environ["PD_USER_DATA"]
    if getattr(sys, "frozen", False):
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "PuckDynasty")
    return repo_root()  # dev tree: keep today's behaviour


def saves_dir():
    return os.path.join(user_data_dir(), "saves")


def settings_path():
    return os.path.join(user_data_dir(), "settings.json")


def logs_dir():
    return os.path.join(user_data_dir(), "logs")


def legacy_user_data_roots(install):
    """Every place a pre-fix build may have left careers/settings,
    most-current first: the live ``_internal`` (where the frozen game
    actually wrote), the install top level (where the old migration
    looked), then the rollback copies of both (where the first buggy
    update stranded them)."""
    return [
        os.path.join(install, "_internal"),
        install,
        os.path.join(install, ".rollback", "_internal"),
        os.path.join(install, ".rollback"),
    ]


def _same_file(a, b):
    try:
        if os.path.getsize(a) != os.path.getsize(b):
            return False
        with open(a, "rb") as fa, open(b, "rb") as fb:
            while True:
                ca, cb = fa.read(1 << 20), fb.read(1 << 20)
                if ca != cb:
                    return False
                if not ca:
                    return True
    except OSError:
        return False


def _copy_never_overwrite(src, dst, copied, errors):
    """Copy one file; if dst exists with different bytes, keep both
    (dst wins the name, src lands beside it as ``*.recovered``).
    Returns True when src's bytes are safely present at/near dst."""
    try:
        if os.path.exists(dst):
            if _same_file(src, dst):
                return True
            base, ext = os.path.splitext(dst)
            dst = base + ".recovered" + ext
            n = 2
            while os.path.exists(dst) and not _same_file(src, dst):
                dst = f"{base}.recovered{n}{ext}"
                n += 1
            if os.path.exists(dst):
                return True
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        copied.append(dst)
        return True
    except OSError as e:
        errors.append(f"{src} -> {dst}: {e}")
        return False


def _digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _read_done(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return set(json.load(fh))
    except (OSError, ValueError, TypeError):
        return set()


def migrate_legacy_user_data(install=None, dest=None):
    """Rescue careers/settings/logs from every legacy location inside
    ``install`` into ``dest`` (default: user_data_dir()).

    Copy-only: sources are never moved or deleted, existing dest
    files are never overwritten (a differing duplicate is kept as
    ``*.recovered``). Safe to run on every launch and before every
    update/rollback. Returns (copied_paths, errors); callers that are
    about to replace the install MUST abort when errors is non-empty
    and a legacy career could not be rescued.
    """
    install = install or install_dir()
    dest = dest or user_data_dir()
    copied, errors = [], []
    dest_real = os.path.realpath(dest)
    done_file = os.path.join(dest, ".legacy_rescued.json")
    done = _read_done(done_file)
    before = len(done)

    def rescue(src, dst):
        # Once rescued, an old file stays rescued: the career has moved on
        # and must not get a stale ".recovered" twin at every launch.
        try:
            key = f"{os.path.realpath(src)}|{_digest(src)}"
        except OSError as e:
            errors.append(f"{src}: {e}")
            return
        if key not in done and _copy_never_overwrite(
                src, dst, copied, errors):
            done.add(key)

    for root in legacy_user_data_roots(install):
        if os.path.realpath(root) == dest_real:
            continue  # already home (dev tree / top-level == dest)
        for name in USER_DATA_NAMES:
            src = os.path.join(root, name)
            if os.path.isdir(src):
                for dirpath, _dirs, files in os.walk(src):
                    for f in files:
                        s = os.path.join(dirpath, f)
                        rel = os.path.relpath(s, root)
                        rescue(s, os.path.join(dest, rel))
            elif os.path.isfile(src):
                rescue(src, os.path.join(dest, name))
    if len(done) != before:
        try:
            with open(done_file, "w", encoding="utf-8") as fh:
                json.dump(sorted(done), fh)
        except OSError as e:
            print(f"[user_paths] rescue record not written: {e}")
    return copied, errors
