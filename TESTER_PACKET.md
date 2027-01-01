# Puck Dynasty — playtest packet

Thanks for testing. This is a late-alpha playtest build, not a beta: expect rough edges, tell us
about them, and keep a backup of your save (SAVE_COMPATIBILITY.md).

## Install & first career (target: under 5 minutes)

1. **Setup download:** run `Puck-Dynasty-Setup-v<version>.exe`,
   press **Install** in the launcher (no Python, no admin; first
   install needs internet, play is offline after). It is not
   code-signed yet, so Windows SmartScreen may warn "unknown
   publisher" on first run — that is expected, not a virus
   detection: **More info → Run anyway**, but only for a download
   from the official releases page; if the name/source looks
   wrong, **Don't run**. Each release's `update.json` carries the
   SHA-256 hash if you want to verify the file yourself
   (`Get-FileHash <file> -Algorithm SHA256`); the launcher checks
   it too and refuses a mismatch. Updates keep your careers and
   settings, back up the current version first, and restore it
   automatically if an update doesn't finish
   (`PuckDynasty.exe --rollback` goes back manually).
   **Source zip instead:** it is a source build — there is
   no `.exe` or installer inside it. Install
   Python 3.11+ (tick "Add python.exe to PATH"), then double-click
   `Puck Dynasty.bat`; first run installs `requirements-lock.txt`
   (PySide6, Pillow, customtkinter). Details:
   `QUICKSTART.md`.
2. **New Career** → pick your team → set the scoring-rate slider
   (100% = NHL baseline) → **Start Career**.
3. Resolve any blocker card (Auto-pick is safe), then
   **Continue / Next Day**. Space also continues — unless a button
   is focused, then Space presses that button. `?` shows all
   keyboard shortcuts.
4. Click any player/team name for their page; right-click for
   actions. Save often (Save screen / Ctrl+S).

## What we most need tested

- **Watch a full game.** Smoothness, puck behaviour at the boards
  and net, banner timing, label legibility, goal horn volume.
- **A full season loop:** draft, deadline, playoffs, awards,
  offseason — anything that softlocks, dead-ends or lies.
- **Your display:** Windows scaling 125/150/200%, interface scale
  in Settings, colourblind-safe palette if relevant to you.
- **Keyboard only:** can you run a game day without the mouse?
  (Tab, Space/Enter, 1–9, Esc, `?`.)

## Reporting a bug (2 minutes, huge value)

Use the template in `.github/ISSUE_TEMPLATE/bug_report.md`, or just
send the same fields in a message:

1. **Version** (launcher / **Updates & Community**, or the
   `VERSION` file beside the `.bat` in a source build — the game
   window title does not carry it) and Windows scaling %.
2. **What you clicked**, step by step, right before it broke.
3. **What you expected vs what happened.** Screenshot if visual.
4. **Does it repeat** from the same save? Attach the `.hm` from
   *before* the bug if you can (do not re-save over it).
5. **Crash log** if there is one:
   `logs/crash_<timestamp>_<pid>.txt`
   (traceback, version, the last screens you visited, career date,
   your club name and a redacted log tail; never save contents —
   CRASH_REPORTING.md).

Severity guide: **blocker** = can't continue the career;
**major** = wrong result / lost progress; **minor** = visual or
wording; **idea** = design suggestion (welcome, labelled as such).

## Known issues

Read KNOWN_ISSUES.md before reporting — if it's listed there, a
"me too + your version" still helps; a duplicate deep-dive doesn't.

## Ground rules

No telemetry: nothing leaves your machine unless you send it.
Only load saves from people you trust. Builds are shared privately
during the playtest — please don't redistribute or post publicly yet.

## Human blind first look (pass9 prep, 2026-12-28) — HISTORICAL

> **Historical prep notes, not the current tree.** The pass8/pass9
> sections below describe v0.26.66/v0.26.67 trees (2026-12-28) and
> protocols that were never run; the current version is the
> `VERSION` file. Kept for the defect checklist, superseded as
> status by `BETA_RELEASE_GATE.md` and `KNOWN_ISSUES.md`.
> (Lane D PD-30 doc-truth pass, 2026-12-31.)

Pass9 update: tree is v0.26.67 (beta28 closure, gate FAIL);
beta28 zip exists local only (not uploaded, no push); beta29
packaging preparation only — no beta29 zip exists yet, version
not bumped (integration owns 0.26.67 -> 0.26.68). Chris's Muse
beta28 note: ship-nothing correct, pass9 AT-alone fresh held-out
+ RSS/footage — engine-gate instruction, not a human-blind
result. Pass8 footage defects, pass9 fix-prep status to
re-check on real hardware: side-panel team names truncated
("Toronto Maple" / "Florida Panther") — head now wraps, verify
full name visible idle + live; scorebug read "TOR 0 @ 0 FLA" —
now "TOR 0 @ FLA 0", verify each score sits by its team;
LEAGUE dropdown arrow was 18px and missed — now 26px with a
separator + tooltip naming Watch Live, verify a first-time user
finds Watch Live unaided; BIG SAVE banner outlived the play
(puck in the other zone) — routine banner hold cut 2.0 -> 1.2
wall-s, verify banner credit still matches puck location.
NOT fixed by lane D (engine-owned, still re-check): shot pace
(22 shots by P1 11:35 in pass8 footage), standings GP spread
(80-84 at one date), angular puck trail.
Neither protocol below has been run — pass9 prep only, prep is
not a result. Protocols A/B below are unchanged in structure;
Protocol A step 6 watch route is LEAGUE arrow -> Watch Live ->
Watch Next.

## Human blind first look (pass8 prep, 2026-12-28; pass7 prep retained below)

Pass8 update: tree is v0.26.66 (beta27 closure, gate FAIL);
beta28 packaging preparation only — no beta28 zip exists yet,
version not bumped, beta25/26/27 packaging owed and beta28 owed
until integration cuts a frozen tree. Watch is reachable via
LEAGUE dropdown (arrow at the split button's right edge) →
Watch Live → Watch Next; pass8 footage defects to re-check on
real hardware: side-panel team names truncated ("Toronto Maple"
/ "Florida Panther"), BIG SAVE banner credit vs puck location,
shot pace (22 shots by P1 11:35 in footage), standings GP spread
(80–84 at one date). Chris's Muse beta27 note: ship-nothing
discipline right, pass8 larger held-out multivariate — that is
an engine-gate instruction, not a human-blind result.
Neither protocol below has been run — pass8 prep only.

Status honesty: as of beta26 (v0.26.65; beta27 packaging still
owed — no beta27 zip exists yet) the build is **not**
beta-ready and the gate is FAIL. Known failing, named not hidden:
spatial A/G (1.173 vs 1.28 bar; bulk A/G converged, spatial did
not), PP parity per-set (pooled prototype improved, per-set
held-out FO/PP%/offside still FAIL, prototype not shipped),
faceoff/offside parity, NZ dwell level, RSS slope (FAIL/
incomplete, plateau not claimed), advance wall time under load,
beta25/26/27 packaging owed, and this human blind check itself.
Entries parity was Chris's first real convergence at beta25 and
the pass6 prep prepared these protocols then. Neither protocol below has been run yet -- this packet is preparation, not a
result. This packet prepares the two human checks that headless
footage cannot substitute for. Do not coach the tester through
them; a helped run measures the helper, not the game.

### Protocol A — Caleb PC (real Windows, clean install)

Run on the actual PC, not a VM. Record Windows version, display
resolution + scaling %, and whether Python was already installed.

1. **Cold install (timed, target < 5 min):** unzip, launch, first
   screen reached. Note every prompt, warning, or dead end verbatim.
2. **New career:** pick a team you did not preselect, start, resolve
   the first blocker card. Note anything that needs explaining.
3. **Advance + modal check:** Continue one day. While it sims, the
   progress modal must tell the truth: an indeterminate bar with a
   ticking **Elapsed** timer, never a percent stuck at 0% (a stuck
   percent is a lying label -- report it verbatim with how long).
   Record the Elapsed reading when the advance finishes (pass7:
   advance wall time is a named gate failure under VM load; the
   Caleb-PC number is the one that counts). Then exactly one
   Daily Results dialog, button reads **Close**;
   Escape dismisses it and the *next* click lands where aimed (no
   stacked dialog eating it).
4. **Save / load round-trip:** save, quit fully, relaunch, Load Game
   tab, **Load Selected** — the confirm must name the real file, and
   the hub must show the same date/record as when you saved.
5. **Captains:** open the captain picker; defaults must be three
   distinct skaters, never a goalie; untouched screen must validate.
6. **Watch a full game at 1x, then 4x:** route is LEAGUE
   dropdown arrow → Watch Live → Watch Next (Schedule only offers
   Watch on today's game). Smoothness on the real
   60 Hz display, puck at boards/net (goalie in front of a framed
   net behind the goal line, numbers readable), banner credits
   (BIG SAVE names the goalie), clock pace vs the tooltip's stated
   base rate, goal horn volume. Note choppiness with timestamps.
7. **Scaling:** repeat hub + watch at 125% and 150% Windows scaling;
   screenshot any clipped text, overlapping tokens, or cut-off
   buttons.
8. **Settings/staff/deadline reachability:** open Settings and
   change one value (it must save and read back after leaving and
   re-entering the screen), open Staff, and note whether Trade
   Deadline is reachable/labelled honestly. Pass6 note: the legacy
   Tk settings window and Tk game viewer are no longer shipped in
   the native bundle -- native Settings and native Watch/Replay
   are the only paths; any button that opens nothing, or an error
   naming settings_window/GAME_VIEWER, is a blocker verbatim.
9. **Season skim:** advance ~1 month in chunks; report any
   softlock, lying label, or number that contradicts another screen
   (standings vs results vs player stats).

Pass bar: install + first career + save/load with zero outside
help; watch judged "plays like hockey" or specific defects named.
Anything else is a finding, not a failure of the tester.

### Protocol B — Chris first look (blind, no prior explanation)

Chris gets the build + this packet only — no walkthrough, no
"ignore that screen", no answers while he plays. Observer (or a
screen recording) logs, in order:

1. **First 10 minutes verbatim:** where he clicks first, what he
   expects each label to mean, first confusion, first delight.
   Do not correct terminology (EHM habits are data).
2. **Unaided tasks (timed, hints only after 3 min stuck, logged):**
   start a career; find your best player's attributes on one
   screen; set lines; advance a week; watch one period; make or
   evaluate one trade; save and reload.
3. **EHM comparison, asked only after playing:** what felt at least
   as good as EHM, what felt worse, what is missing that he reached
   for and did not find. Quote him; do not paraphrase into praise.
4. **Trust check:** pick three numbers on screen (a standing, a
   stat, a contract) and ask whether he believes them and why.
   Lying/irreconcilable numbers are gate defects, not polish.
5. **Stop rule:** if he hits a blocker (can't continue), stop,
   capture save + crash log + exact clicks, and end the session —
   do not patch-and-continue in the same sitting; a second sitting
   on a fixed build is a new blind data point only for the fixed
   path, and is labelled as such.

Report back: task times, hint count, verbatim friction list ranked
blocker/major/minor, EHM comparison quotes, and the three-number
trust verdicts. No summary adjective ("went well") without the
list under it.
