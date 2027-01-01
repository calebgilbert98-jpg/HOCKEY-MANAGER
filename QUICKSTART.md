# Puck Dynasty — Quickstart (late-alpha playtest build)

## Run it
**Got the Setup download?** Run `Puck-Dynasty-Setup-v<version>.exe`
and press **Install** in the launcher — no Python needed, no admin
needed. First install downloads the game (internet required);
playing afterwards works offline.

**Windows SmartScreen warning (expected).** Puck Dynasty is not
code-signed yet — no signing certificate has been bought — so the
first time you run the Setup download, Windows SmartScreen may say
"Windows protected your PC" / "unknown publisher". That means
Windows doesn't recognise the publisher yet; it is not a virus
detection. Only continue if you downloaded it from the official
releases page on GitHub: click **More info**, check the app name
is Puck Dynasty, then click **Run anyway**. If the name or source
looks wrong, click **Don't run** and re-download from the releases
page. To verify a download yourself, each release publishes
`update.json` with the SHA-256 hash of the update file
(`Get-FileHash <file> -Algorithm SHA256` in PowerShell); the
launcher also checks that hash itself and refuses — installs
nothing from — any download that doesn't match.

**Got the source zip instead?** It is a **source build — there is
no `.exe` or installer inside it**, so don't hunt for one. To run it:
1. Install Python 3.11+ from python.org (tick
   "Add python.exe to PATH").
2. Unzip, then double-click `Puck Dynasty.bat`.
   First run installs everything in `requirements-lock.txt`
   (PySide6, Pillow, Flask and customtkinter), so the first
   launch downloads more and takes longer than later ones.
   Manual equivalent: `pip install -r requirements-lock.txt` then
   `python puck_dynasty_native.py`.
3. Your version is in the `VERSION` file beside the `.bat`
   (the window title just says "Puck Dynasty"). Installed builds
   show the version in the launcher and under
   **Updates & Community**.

## Updates and going back a version
The launcher offers updates in plain language; you choose when.
Downloads are verified before anything is installed, your careers
and settings are kept (they live outside the game folder), and
your current version is backed up first — if an update doesn't
finish, the previous version comes back automatically and you can
press **Try Again**. To go back yourself, run
`PuckDynasty.exe --rollback` from the install folder.

## Start a career (under 5 minutes)
1. **New Career** → pick your team. Set the **Scoring rate** slider
   (100% = NHL baseline ~3.02 goals/team/game; it's a league rule,
   saved with the game) → **Start Career**.
2. Resolve any blocker card (captains, dress shortage — Auto-pick is
   safe), then **Continue / Next Day** to advance.
3. Click any player/team name anywhere to open their page;
   **right-click** a name for actions; top-bar **◀ ▶** retrace steps.
   Menu items that need a career gray out with the reason until one
   exists.

## Everyday loop
- **Inbox:** game-day bundle = presser (answer, **🤖 Auto-answer
  all**, or Skip) + team talk + Watch Live / Quick Sim. Post-match
  pressers work the same way.
- **Watch:** physics rink (hard boards, net is a barrier, formations),
  goal/BIG-SAVE banners, 🏷 label cycle (numbers/names/off),
  📈 meters opt-in, ✨ FX trails, 📷 screenshot, speed Auto/0.5–4×.
- **Trade Block:** select a player → **🛒 Shop to All Clubs** →
  ranked offers other GMs already accept → **Accept Best** (2 clicks
  total) or accept a specific offer.
- **Settings → Simulation:** scoring-rate default for *new* careers
  (a running career keeps its own league rule).
- **Box scores** show recorded xG / xG share. Attributes are
  read-only everywhere — no player/staff editor. Composite
  ratings are hidden unless you turn them on in Settings →
  Interface. **Game > CSV Roster Import** imports a hand-built
  roster CSV to start a NEW career — write the playable
  fictional league template to see the format, Validate,
  Import, start the career.
- Save often (Save screen). Saves carry an integrity fingerprint;
  a corrupt save fails loudly instead of half-loading.

## If it crashes
A report lands in `logs/crash_<timestamp>_<pid>.txt` (version, platform,
traceback — no save data). Attach it to your report.
See `CRASH_REPORTING.md` and `BETA_CHECKLIST.md`.
