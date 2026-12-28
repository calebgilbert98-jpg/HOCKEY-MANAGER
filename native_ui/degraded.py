"""Degraded-state registry: the one counter the TopBar badge renders.

Structural pass 3 (beta22 footage): the badge existed and polled
``native_ui.safe.degraded_count()``, but that counter only counted
swallowed *UI getter* failures (``safe_call``).  Engine failures --
161-371 ``trade_engine`` ERROR lines per footage run
(``_perceived_ovr: belief failed``, ``_shape_headliner_bid() got an
unexpected keyword argument 'retention'``, ``'DraftPick' object has
no attribute 'overall_rating'``) -- were logged and fell back
silently as far as the user surface was concerned: badge never
visible.  A counter with only one producer class is a lying UI.

This module is the single registry every producer feeds:

- ``safe_call`` reports here directly (context = screen/action);
- :class:`DegradedLogHandler`, installed on the root logger by the
  launcher (and idempotently by the TopBar), counts every ERROR+
  log record from any other logger (context = logger name), so an
  engine fallback that logs at ERROR is user-visible within one
  badge poll (2s) without touching every engine call site;
- explicit producers may call :func:`report_degraded` (e.g. the
  watch-ledger reconciliation check).

Import-light (no Qt) so headless tests and the launcher can use it
before any QApplication exists.  Thread-safe: engine code logs from
sim/advance threads while the badge polls on the GUI thread.
"""
import logging
import threading

_lock = threading.Lock()
_counts = {}  # context -> degraded count

# Loggers whose ERROR records are already counted at the source;
# counting their log line too would double-count one failure.
_SELF_LOGGERS = frozenset({"native_ui.safe", "native_ui.degraded"})


def report_degraded(context=""):
    """Record one degraded/fallback occurrence; returns its count."""
    with _lock:
        key = context or ""
        _counts[key] = _counts.get(key, 0) + 1
        return _counts[key]


def degraded_count(context=None):
    """Total degraded count, or one context's count."""
    with _lock:
        if context is None:
            return sum(_counts.values())
        return _counts.get(context or "", 0)


def degraded_counts():
    """Copy of {context: count} for every degraded context."""
    with _lock:
        return dict(_counts)


def reset_degraded_counts():
    with _lock:
        _counts.clear()


class DegradedLogHandler(logging.Handler):
    """Count ERROR+ records into the registry (context = logger).

    Never raises and never formats: a logging handler that fails
    would take down the very fallback path it is reporting on.
    """

    def __init__(self):
        super().__init__(level=logging.ERROR)

    def emit(self, record):
        try:
            if record.levelno < logging.ERROR:
                return
            if record.name in _SELF_LOGGERS:
                return
            report_degraded(record.name)
        except Exception:
            pass


def install_degraded_handler(logger=None):
    """Attach the counting handler once; returns the handler.

    Idempotent across launcher + TopBar installation and across
    re-imports (marked on the logger, checked by type).
    """
    target = logger if logger is not None else logging.getLogger()
    for handler in list(target.handlers):
        if isinstance(handler, DegradedLogHandler):
            return handler
    handler = DegradedLogHandler()
    target.addHandler(handler)
    return handler
