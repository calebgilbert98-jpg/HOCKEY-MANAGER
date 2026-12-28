# Crash reporting (native beta)

No telemetry — nothing leaves your machine.

On an unhandled crash the launcher writes
`logs/crash_<timestamp>_<pid>.txt` containing: game version, Python
version, platform, and the traceback. It never includes save
contents or player data.

**Reporting a bug:** attach that file, plus (1) what you clicked
right before it died, (2) whether it repeats from the same save,
(3) your Windows display scaling % if it looked visual.

Saves: keep a copy of the `.hm` file from before the crash if you
can — do not overwrite it by re-saving after a half-load. A save
that fails its integrity check is refused, not repaired silently.
