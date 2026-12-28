# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Local crash reports: one text file a beta tester can attach.

No telemetry, nothing leaves the machine. Report = version, Python,
platform, traceback. Never includes save contents or player data.
"""
import os, platform, sys, traceback
from datetime import datetime

def _version():
    # Packaged builds keep VERSION beside the exe / in _MEIPASS, not
    # necessarily beside this module -- try every plausible home so a
    # beta crash report never just says "unknown".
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

def write_crash_report(exc=None, context=""):
    """Write logs/crash_<timestamp>_<pid>.txt; return path or None."""
    try:
        root = os.path.dirname(os.path.abspath(__file__))
        logdir = os.path.join(root, "logs")
        try:
            os.makedirs(logdir, exist_ok=True)
            probe = os.path.join(logdir, ".write_probe")
            with open(probe, "w") as _f:
                _f.write("")
            os.remove(probe)
        except Exception:
            # Install dir not writable (e.g. Program Files): fall back
            # to the working directory rather than losing the report.
            logdir = os.path.join(os.getcwd(), "logs")
            os.makedirs(logdir, exist_ok=True)
        # Microseconds + pid: two crashes in the same second used to
        # overwrite each other, losing the first report.
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        path = os.path.join(logdir, f"crash_{stamp}_{os.getpid()}.txt")
        lines = [
            "Puck Dynasty crash report",
            f"Version: {_version()}",
            f"When: {datetime.now().isoformat(timespec='seconds')}",
            f"Context: {context or 'unspecified'}",
            f"Python: {sys.version.split()[0]} ({sys.executable})",
            f"Platform: {platform.platform()}",
            "",
        ]
        if exc is not None:
            lines += traceback.format_exception(
                type(exc), exc, exc.__traceback__)
        else:
            lines.append("(no exception object supplied)")
        lines += ["", "Attach this file to your beta report. "
                  "It contains no save data."]
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        return path
    except Exception:
        return None
