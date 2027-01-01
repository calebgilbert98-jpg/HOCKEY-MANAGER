# Crash reporting (late-alpha playtest build)

No telemetry — nothing leaves your machine.

On an unhandled crash (main thread, worker thread, or native fault)
the game writes `crash_<timestamp>_<pid>.txt` to the logs folder
(`%LOCALAPPDATA%\PuckDynasty\logs` in the installed build,
`logs/` in a source checkout) and shows a dialog with an
**Export report bundle** button. The bundle zip contains the recent
crash reports, a redacted app-log tail, and a manifest — attach that
one file to your report.

A report contains: game/Python version, platform, traceback, the
last screens you visited (names only), career date + your club name,
and a redacted log tail. Home-folder paths and your Windows username
are redacted. It never includes save contents, player attributes, or
settings.

**Reporting a bug:** attach the bundle, plus (1) what you clicked
right before it died, (2) whether it repeats from the same save,
(3) your Windows display scaling % if it looked visual.

Saves: keep a copy of the `.hm` file from before the crash if you
can — do not overwrite it by re-saving after a half-load. A save
that fails its integrity check is refused, not repaired silently.
