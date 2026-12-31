"""User-readable error text for the top user-facing paths.

Raw ``f"Load failed: {e}"`` handed players things like
``[Errno 13] Permission denied: 'C:\\Users\\<name>\\...\\career.hm'``
-- unreadable, and it leaked the home path into screenshots.
``friendly_error`` turns an exception into one plain sentence saying
what happened and what to try, with the technical detail kept on a
separate, home-redacted line (never dropped: support still gets it,
and ``log_and_friendly`` writes the full traceback to the app log).

Pure stdlib, no Qt: unit-testable headless.
"""
import errno
import logging
import os
import re

log = logging.getLogger(__name__)

_MAX_DETAIL = 220


def _redact(text):
    text = str(text or "")
    home = os.path.expanduser("~")
    if home and home != "~":
        text = text.replace(home, "<home>")
        text = text.replace(home.replace("\\", "/"), "<home>")
    # Any other user's home in a pasted/shared path.
    text = re.sub(r"(?i)([\\/]Users[\\/])[^\\/]+", r"\1<user>", text)
    text = re.sub(r"(/home/)[^/]+", r"\1<user>", text)
    return text


def _detail(exc):
    raw = _redact(str(exc)).strip()
    # "[Errno 13] Permission denied: '<path>'" -> the path is the only
    # part a player can act on; keep just its file name.
    m = re.search(r"['\"]([^'\"]+)['\"]\s*$", raw)
    if isinstance(exc, OSError) and m:
        raw = os.path.basename(m.group(1).replace("\\", "/"))
        return f"File: {raw}" if raw else ""
    if len(raw) > _MAX_DETAIL:
        raw = raw[:_MAX_DETAIL].rstrip() + "…"
    return raw


def friendly_error(exc, action="That didn't work"):
    """One readable message: plain cause + what to try + detail line.

    ``action`` is the verb phrase, e.g. "Couldn't load that save".
    """
    action = str(action or "That didn't work").rstrip(".")
    hint = None
    if isinstance(exc, PermissionError) or getattr(exc, "errno", None) \
            in (errno.EACCES, errno.EPERM):
        hint = ("Windows/your system refused access to the file. "
                "Check the file isn't read-only or open in another "
                "program, and that antivirus isn't blocking the "
                "saves folder, then try again.")
    elif isinstance(exc, FileNotFoundError) or \
            getattr(exc, "errno", None) == errno.ENOENT:
        hint = ("The file couldn't be found — it may have been "
                "moved, renamed or deleted outside the game. "
                "Refresh the list and pick another save.")
    elif getattr(exc, "errno", None) == errno.ENOSPC:
        hint = ("The disk is full. Free up some space, then try "
                "again — your previous save was not overwritten.")
    elif getattr(exc, "errno", None) == errno.EADDRINUSE:
        hint = ("That network port is already in use — another copy "
                "of the game (or another program) is probably "
                "hosting on it. Close it or pick a different port.")
    elif isinstance(exc, (ConnectionError, TimeoutError)):
        hint = ("The connection didn't answer. Check both PCs are "
                "on the same VPN/LAN, the host is running, and the "
                "address and port match, then try again.")
    elif isinstance(exc, IsADirectoryError):
        hint = "That path is a folder, not a save file. Pick the .hm file itself."
    elif isinstance(exc, MemoryError):
        hint = ("The game ran out of memory. Close other programs "
                "and restart Puck Dynasty, then try again.")
    if hint is None:
        hint = ("Something unexpected went wrong. Your existing "
                "saves were not changed by this. If it keeps "
                "happening, export a crash report bundle and "
                "attach it to your beta report.")
    msg = f"{action}. {hint}"
    detail = _detail(exc)
    if detail:
        msg += f"\n\nDetails: {detail}"
    return msg


def log_and_friendly(exc, action, context=""):
    """Log the full traceback (never silently swallow), return the
    readable message for the UI."""
    log.exception("user-facing failure [%s] %s", context or action, action)
    print(f"[error] {context or action}: {exc!r}")
    return friendly_error(exc, action)


def clean_engine_message(text, action):
    """Readable form of an engine-supplied reason string (e.g.
    save manager's ``_last_load_error``): redact home paths, cap
    length, keep the engine's own words — they name the real cause
    (integrity check, rollback) better than a guessed one."""
    raw = _redact(str(text or "")).strip()
    if not raw:
        return ""
    if len(raw) > 600:
        raw = raw[:600].rstrip() + "…"
    return f"{str(action).rstrip('.')}. {raw}"
