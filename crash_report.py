# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Local crash capture: one bundle a beta tester can attach.

No telemetry, nothing leaves the machine. A crash report contains:
version, Python, platform, traceback, the last-actions ring buffer
(screen/action names only), whitelisted state metadata (career date,
user team name, screen -- never save contents, attributes, or player
data), and a redacted tail of the app log. Home-directory paths and
the OS username are redacted everywhere, including tracebacks.

Hooks installed by install_crash_hooks(): sys.excepthook,
threading.excepthook, sys.unraisablehook, and faulthandler (native
segfaults land in logs/faulthandler.log, which the bundle includes).
"""
import collections
import logging
import faulthandler
import getpass
import json
import os
import platform
import re
import sys
import threading
import time
import traceback
import zipfile
from datetime import datetime

_RING_MAX = 50
_log = logging.getLogger(__name__)
_ring = collections.deque(maxlen=_RING_MAX)
_ring_lock = threading.Lock()
_started = time.monotonic()
_state_provider = None
_state_meta = {}
_hooks_installed = False
_on_crash = None
_faulthandler_file = None


def record_action(action):
    """Append one breadcrumb (screen/action name) to the ring buffer.

    Cheap and never raises: safe to call from navigation hot paths.
    Callers pass names only ("screen:roster"), never user data.
    """
    try:
        text = _redact(str(action))[:120]
        with _ring_lock:
            _ring.append((round(time.monotonic() - _started, 1), text))
    except Exception:
        pass


def recent_actions():
    with _ring_lock:
        return list(_ring)


def set_state_metadata(meta):
    """Whitelisted scalar metadata shown in reports (date, team, ...)."""
    global _state_meta
    try:
        _state_meta = {str(k)[:40]: _redact(str(v))[:80]
                       for k, v in dict(meta).items()
                       if isinstance(v, (str, int, float, bool))}
    except Exception:
        pass


def register_state_provider(fn):
    """fn() -> dict of scalar metadata, sampled at crash time."""
    global _state_provider
    _state_provider = fn


def _redact(text):
    try:
        home = os.path.expanduser("~")
        if home and home != "~":
            text = text.replace(home, "<home>")
            text = text.replace(home.replace("\\", "/"), "<home>")
        try:
            user = getpass.getuser()
        except Exception:
            user = ""
        if user:
            text = re.sub(r"(?i)([\\/]Users[\\/])" + re.escape(user),
                          r"\1<user>", text)
            text = re.sub(r"(/home/)" + re.escape(user), r"\1<user>", text)
        return text
    except Exception:
        return text


def _version():
    roots = [os.path.dirname(os.path.abspath(__file__)),
             getattr(sys, "_MEIPASS", ""),
             os.path.dirname(os.path.abspath(sys.executable or "")),
             os.getcwd()]
    for root in roots:
        if not root:
            continue
        for rel in ("VERSION", os.path.join("native_ui", "VERSION")):
            try:
                v = open(os.path.join(root, rel)).read().strip()
                if v:
                    return v
            except Exception:
                continue
    return "unknown"

def _build():
    """Commit SHA stamped by CI (BUILD file / BUILD.json), so a
    beta report names the exact build. "dev" for source runs."""
    roots = [os.path.dirname(os.path.abspath(__file__)),
             getattr(sys, "_MEIPASS", ""),
             os.path.dirname(os.path.abspath(sys.executable or "")),
             os.getcwd()]
    for root in roots:
        if not root:
            continue
        for rel in ("BUILD", os.path.join("..", "BUILD")):
            try:
                v = open(os.path.join(root, rel)).read().strip()
                if v:
                    return v
            except Exception:
                continue
        try:
            import json
            with open(os.path.join(root, "BUILD.json")) as f:
                v = str(json.load(f).get("commit") or "").strip()
            if v:
                return v
        except Exception:
            continue
    return "unknown"



def log_dir():
    """Writable logs directory, packaged-safe.

    Frozen onefile builds extract to a temp _MEIPASS that vanishes on
    exit, so reports must NOT go beside this module when frozen:
    use %LOCALAPPDATA%\\PuckDynasty\\logs (Windows) or
    ~/.local/share/PuckDynasty/logs, falling back to ./logs.
    PD_CRASH_DIR overrides (tests, support).
    """
    override = os.environ.get("PD_CRASH_DIR")
    candidates = []
    if override:
        candidates.append(override)
    # Lane K: canonical logs live in user_data_dir() (outside the
    # install folder when frozen; updates replace _internal).
    try:
        import user_paths
        candidates.append(user_paths.logs_dir())
    except Exception:
        pass
    if getattr(sys, "frozen", False):
        if sys.platform.startswith("win"):
            base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
            candidates.append(os.path.join(base, "PuckDynasty", "logs"))
        else:
            candidates.append(os.path.join(
                os.path.expanduser("~"), ".local", "share",
                "PuckDynasty", "logs"))
        candidates.append(os.path.join(
            os.path.dirname(os.path.abspath(sys.executable or "")), "logs"))
    else:
        candidates.append(os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "logs"))
    candidates.append(os.path.join(os.getcwd(), "logs"))
    for cand in candidates:
        try:
            os.makedirs(cand, exist_ok=True)
            probe = os.path.join(cand, ".write_probe")
            with open(probe, "w") as f:
                f.write("")
            os.remove(probe)
            return cand
        except Exception:
            continue
    return candidates[-1]


def _log_tail(max_lines=100):
    seen = []
    for root in (log_dir(),
                 os.path.join(os.path.dirname(
                     os.path.abspath(__file__)), "logs"),
                 os.path.join(os.getcwd(), "logs")):
        path = os.path.join(root, "puck_dynasty.log")
        if path in seen or not os.path.isfile(path):
            continue
        seen.append(path)
        try:
            with open(path, "rb") as f:
                f.seek(max(0, os.path.getsize(path) - 400 * max_lines))
                lines = f.read().decode("utf-8", "replace").splitlines()
            lines = lines[-max_lines:]
            return [_redact(l.rstrip("\n")) for l in lines]
        except Exception:
            continue
    return []


def write_crash_report(exc=None, context=""):
    """Write logs/crash_<timestamp>_<pid>.txt; return path or None."""
    try:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        path = os.path.join(log_dir(),
                            f"crash_{stamp}_{os.getpid()}.txt")
        meta = dict(_state_meta)
        if _state_provider is not None:
            try:
                provided = _state_provider() or {}
                meta.update({str(k)[:40]: _redact(str(v))[:80]
                             for k, v in dict(provided).items()
                             if isinstance(v, (str, int, float, bool))})
            except Exception:
                pass
        lines = [
            "Puck Dynasty crash report",
            f"Version: {_version()}",
            f"Build: {_build()}",
            f"When: {datetime.now().isoformat(timespec='seconds')}",
            f"Context: {context or 'unspecified'}",
            f"UptimeSeconds: {round(time.monotonic() - _started, 1)}",
            f"Python: {sys.version.split()[0]} "
            f"({os.path.basename(sys.executable or 'python')})",
            f"Platform: {platform.platform()}",
            f"Frozen: {bool(getattr(sys, 'frozen', False))}",
        ]
        if meta:
            lines.append("State: " + json.dumps(meta, sort_keys=True))
        actions = recent_actions()
        if actions:
            lines += ["", "Last actions (seconds since launch):"]
            lines += [f"  +{t}s {a}" for t, a in actions]
        lines.append("")
        if exc is not None:
            tb = "".join(traceback.format_exception(
                type(exc), exc, exc.__traceback__))
            lines.append(_redact(tb).rstrip("\n"))
        else:
            lines.append("(no exception object supplied)")
        tail = _log_tail()
        if tail:
            lines += ["", "App log tail (redacted):"] + tail
        lines += ["", "Attach this file (or the exported bundle) to "
                  "your beta report. It contains no save data."]
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        return path
    except Exception:
        # Never mask: a missing report is itself diagnostic.
        _log.exception("write_crash_report failed")
        print("[crash] could not write crash report", file=sys.stderr)
        return None


def export_report_bundle(dest=None, max_reports=5):
    """One-click bundle: recent crash reports + faulthandler + manifest.

    Never includes saves/settings. Returns the zip path or None.
    """
    try:
        src = log_dir()
        if dest is None:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            dest = os.path.join(
                src, f"puck_dynasty_crash_bundle_{stamp}.zip")
        reports = sorted(
            (os.path.join(src, n) for n in os.listdir(src)
             if n.startswith("crash_") and n.endswith(".txt")),
            key=os.path.getmtime, reverse=True)[:max_reports]
        manifest = {
            "version": _version(),
            "build": _build(),
            "exported": datetime.now().isoformat(timespec="seconds"),
            "platform": platform.platform(),
            "python": sys.version.split()[0],
            "frozen": bool(getattr(sys, "frozen", False)),
            "contains": [os.path.basename(p) for p in reports],
            "note": "No save data, settings, or telemetry included.",
        }
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
            for p in reports:
                z.write(p, os.path.basename(p))
            fh = os.path.join(src, "faulthandler.log")
            if os.path.isfile(fh) and os.path.getsize(fh) > 0:
                with open(fh, encoding="utf-8", errors="replace") as f:
                    z.writestr("faulthandler.log",
                               _redact(f.read()[-65536:]))
            tail = _log_tail(200)
            if tail:
                z.writestr("puck_dynasty_log_tail.txt", "\n".join(tail))
            z.writestr("manifest.json", json.dumps(manifest, indent=1))
        if not reports:
            _log.warning("crash bundle exported with no crash "
                         "reports in %s", src)
        return dest
    except Exception:
        _log.exception("export_report_bundle failed")
        print("[crash] bundle export failed", file=sys.stderr)
        return None


def install_crash_hooks(on_crash=None):
    """Install sys/threading/unraisable hooks + faulthandler. Idempotent.

    on_crash(path) is called after a report is written (e.g. to show
    the crash dialog); it must never raise.
    """
    global _hooks_installed, _faulthandler_file, _on_crash
    if on_crash is not None:
        _on_crash = on_crash
    if _hooks_installed:
        return
    _hooks_installed = True
    prev_sys = sys.excepthook
    prev_thread = threading.excepthook
    prev_unraisable = sys.unraisablehook

    def _notify(path):
        if _on_crash is not None:
            try:
                _on_crash(path)
            except Exception:
                pass

    def _sys_hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            prev_sys(exc_type, exc, tb)
            return
        path = write_crash_report(exc, context="unhandled exception")
        _notify(path)
        prev_sys(exc_type, exc, tb)

    def _thread_hook(args):
        if issubclass(args.exc_type, SystemExit):
            return
        path = write_crash_report(
            args.exc_value,
            context=f"thread {getattr(args.thread, 'name', '?')}")
        _notify(path)
        if prev_thread is not None:
            prev_thread(args)

    unraisable = {}     # the same one can come every frame

    def _unraisable_hook(args):
        kind = (args.exc_type, repr(getattr(args, "object", None))[:80])
        unraisable[kind] = unraisable.get(kind, 0) + 1
        if unraisable[kind] <= 1 and len(unraisable) <= 20:
            write_crash_report(args.exc_value, context="unraisable")
        if prev_unraisable is not None:
            prev_unraisable(args)

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook
    sys.unraisablehook = _unraisable_hook
    try:
        fh_path = os.path.join(log_dir(), "faulthandler.log")
        _faulthandler_file = open(fh_path, "a", encoding="utf-8")
        faulthandler.enable(file=_faulthandler_file, all_threads=True)
    except Exception:
        pass
    record_action("crash-hooks-installed")
