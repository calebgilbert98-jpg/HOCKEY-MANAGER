"""Shared safe-call helper for native UI screens.

Replaces the copy-pasted ``_safe(fn, default)`` wrapper that used to live in
every screen module. Unlike the old version, failures are logged with a
context label so silent UI fallbacks remain diagnosable.

Fresh-audit lane B (silent defaults): logging alone was not enough --
no handler was configured anywhere, so the ERROR logs went nowhere and
screens rendered plausible zeros.  The launcher now configures a
rotating file handler + stderr (puck_dynasty_native._configure_logging),
and this module additionally:

- counts degraded (exception) calls per context, queryable via
  :func:`degraded_count` / :func:`degraded_counts`, so a screen or a
  test can prove whether a rendered default was real data or a failure;
- re-raises instead of swallowing when ``PD_DEBUG`` is set
  (``1``/``true``/``yes``/``on``), so developers and CI fail loud on
  the first broken getter instead of shipping a lying screen.
"""

import logging
import os
import threading

_logger = logging.getLogger(__name__)

_lock = threading.Lock()
_none_counts = {}       # context -> None-mapped-to-default count

# Pass 3: degraded counts live in native_ui.degraded, the single
# registry the TopBar badge renders.  safe_call is one producer;
# the root-logger DegradedLogHandler is the other (engine ERROR
# fallbacks -- trade_engine belief failures etc. -- never reached
# this counter, so the badge never showed in beta22 footage).
from native_ui.degraded import (  # noqa: E402
    degraded_count, degraded_counts, report_degraded,
    reset_degraded_counts as _reset_registry)


def debug_enabled() -> bool:
    """True when PD_DEBUG asks safe_call to fail loud (checked per call
    so tests/dev shells can toggle it without reimporting)."""
    return os.environ.get("PD_DEBUG", "").strip().lower() in (
        "1", "true", "yes", "on")


def none_counts() -> dict:
    """Copy of {context: None-mapped-to-default count} (routine, DEBUG)."""
    with _lock:
        return dict(_none_counts)


def reset_degraded_counts() -> None:
    _reset_registry()
    with _lock:
        _none_counts.clear()


def _bump(table, context) -> int:
    with _lock:
        key = context or ""
        table[key] = table.get(key, 0) + 1
        return table[key]


def safe_call(fn, default=None, *, context=""):
    """Call ``fn()`` and return its result, or ``default`` on any exception.

    A successful call that returns ``None`` also yields ``default``: UI code
    interpolates these values into labels, and a bare ``None`` would render
    as the literal text "None". Falsy-but-not-None values (0, "", [], False)
    are preserved as-is — only ``None`` maps to ``default``.

    The exception is logged at ERROR level with the given context and
    counted (see :func:`degraded_count`) so swallowed failures can be
    traced back to the screen/action that hit them.  With ``PD_DEBUG``
    set the exception is logged, counted, and then re-raised -- a
    developer build must never render a plausible zero for a broken
    getter.  A ``None`` result mapped to ``default`` is logged at DEBUG
    (not ERROR/WARNING): None is a *routine* outcome for UI getters
    (e.g. ``getattr(game, "game_manager", None)`` when there is no game
    manager, which callers fall back on), so WARNING would spam every
    screen refresh. DEBUG keeps the substitution trail visible for
    diagnosis without noise in normal logs.
    """
    try:
        v = fn()
    except Exception:
        n = report_degraded(context)
        _logger.exception(
            "Native UI operation failed%s (degraded #%d for this context)",
            f" ({context})" if context else "", n)
        if debug_enabled():
            raise
        return default
    if v is None:
        _bump(_none_counts, context)
        _logger.debug(
            "Native UI fallback: None mapped to default%s",
            f" ({context})" if context else "")
        return default
    return v
