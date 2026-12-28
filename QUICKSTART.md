# Puck Dynasty — Quickstart (native beta)

## Run it
The current beta zip is a **source build — there is no `.exe` or
installer inside it**, so don't hunt for one. To run it:
1. Install Python 3.11+ from python.org (tick
   "Add python.exe to PATH").
2. Unzip, then double-click `Puck Dynasty.bat`.
   First run installs everything in `requirements.txt`
   (PySide6, Pillow, Flask and customtkinter), so the first
   launch downloads more and takes longer than later ones.
   Manual equivalent: `pip install -r requirements.txt` then
   `python puck_dynasty_native.py`.
3. Your version is in the `VERSION` file beside the `.bat`
   (the window title just says "Puck Dynasty").

## Start a career (under 5 minutes)
1. **New Career** → pick your team. Set the **Scoring rate** slider
   (100% = NHL baseline ~2.60 goals/team/game; it's a league rule,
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
- **Box scores** show recorded xG / xG share. **Staff** pages have
  ✏️ Edit Attributes (editor mode, 1–20). **Game > Player
  Editor & CSV Import** edits players (identity/contract/
  attributes) and imports/exports roster CSVs — write the
  playable fictional league template to see the format, edit
  in a spreadsheet, Validate, Import, start the career.
- Save often (Save screen). Saves carry an integrity fingerprint;
  a corrupt save fails loudly instead of half-loading.

## If it crashes
A report lands in `logs/crash_<timestamp>_<pid>.txt` (version, platform,
traceback — no save data). Attach it to your beta report.
See `CRASH_REPORTING.md` and `BETA_CHECKLIST.md`.
