# Puck Dynasty

A hockey management simulator inspired by Eastside Hockey Manager and
Football Manager. Take over an NHL franchise: manage the roster, set
tactics and lines, develop prospects, work the trade market, and watch
every game unfold in a broadcast-style visualizer.

**Version:** 0.26.115 (the `VERSION` file is the source of
truth — see `CHANGELOG.md` and `KNOWN_ISSUES.md`)

## Features

**Management**
- Full 32-team NHL structure (plus 32 AHL affiliates) with
  84-game seasons, playoffs, draft, free agency, and the
  trade deadline
- Roster management with line chemistry, player archetypes, and morale
- Player development, training, and scouting systems
- Finances, staff, owner expectations, and media climate
- Contract negotiations and extensions
- Save/load system with multiple slots

**Simulation engine**
- Watched games run on the spatial engine (`spatial_hockey_engine.py`),
  which is authoritative whenever a game is watched; bulk/quick sims
  use the zone-based engines below
- Zone-based gameplay (offensive / neutral / defensive) with forechecking,
  breakouts, cycles, dump-and-chase, and special teams
- EHM-style tactical positioning: formation slots for even strength,
  power play (umbrella), and penalty kill (box)
- Line rotation with fatigue, icing rules, and aggressive line matching
- Realistic shot distribution across the lineup; weighted rebound scrambles
- Overtime (3v3) and shootouts; broadcast milestones (hat-trick watch,
  shutout bids)

**Broadcast visualizer**
- TV score bug, win-probability meter, and momentum tracker
- Puck-follow camera, slow-mo goal replays, and Three Stars
- Faceoff ceremonies after every stoppage (goals, offsides, icing, penalties)
- Puck-carrier ring, shot trails, shot map, skate marks, hit bursts,
  goalie reactions, and clickable player dots
- Play-by-play feed with period summaries and Next Big Moment jumps
- Adjustable speed (1x/2x/4x/Auto) and pause

## How to run

Two ways in, depending on what you downloaded:

**Setup download (the normal route).** Run
`Puck-Dynasty-Setup-v<version>.exe` from the
[releases page](https://github.com/calebgilbert98-jpg/HOCKEY-MANAGER/releases).
It opens the launcher, which downloads the game, verifies it,
installs per-user (no admin needed), and from then on is your
Play / Update / patch-notes window. First install needs an internet
connection; playing afterwards works fully offline.

**Windows SmartScreen warning (expected).** Puck Dynasty is not
code-signed yet — no signing certificate has been bought — so the
first time you run the Setup download, Windows SmartScreen may say
"Windows protected your PC" / "unknown publisher". That means
Windows doesn't recognise the publisher yet; it is not a virus
detection. Only continue if you downloaded it from the official
releases page linked above: click **More info**, check the app name
is Puck Dynasty, then click **Run anyway**. If the name or source
looks wrong, click **Don't run** and re-download from the releases
page. To verify a download yourself, each release publishes
`update.json` with the SHA-256 hash of the update file
(`Get-FileHash <file> -Algorithm SHA256` in PowerShell); the
launcher also checks that hash itself and refuses — installs
nothing from — any download that doesn't match.

**Source zip (testers/developers).** The playtest source zip has
no `.exe` or installer inside it — don't hunt for one.

1. **Prerequisites:** Python 3.11+ (tick "Add python.exe to PATH"
   on Windows).
2. **Launch:** double-click `Puck Dynasty.bat`, or run
   `pip install -r requirements-lock.txt` once (PySide6, Pillow,
   customtkinter) then `python puck_dynasty_native.py`.
3. **New game:** New Career, pick your team, set the scoring-rate
   slider, and drop the puck. See `QUICKSTART.md`.

Installed builds keep careers/settings/logs in
`%LOCALAPPDATA%\PuckDynasty`, outside the game folder, so they
survive updates, reinstalls and uninstall. Source builds use
`saves/` beside the code.

## Updates and going back a version

The launcher (and **Updates & Community** in-game) checks for a new
version and offers it in plain language — you choose when to
update. The download is verified against its published SHA-256
hash before anything is installed; a download that fails the check
is refused and nothing changes. Before the swap, your current
version is backed up: if an update doesn't finish, the previous
version is restored automatically and you can press **Try Again**.
To go back to the previous version yourself, run
`PuckDynasty.exe --rollback` from the install folder. Updating
never touches your saved careers or settings.

## Project layout

- `puck_dynasty_native.py` — native (PySide6) entry point;
  `native_ui/` is the sole UI source of truth
- `game_manager.py` — career/day-advance orchestration
- `spatial_hockey_engine.py` — authoritative watched-game engine
- `simulation.py` / `quick_sim.py` — bulk/quick game simulation engines
- `visualizer_engine.py` — the broadcast game visualizer
- `game_classes.py` — core data model (players, teams, league)
- `database_generator.py` — procedural player/database generation
- `save_load_system.py` — local saves (atomic, data-only PDSS
  envelope; older pickle saves load through a restricted reader); `multiplayer/snapshot.py` is the signed
  data-only PDSS envelope used for network state sync

## Status

Actively developed late-alpha playtest build. Players are generated/fictional
(real data only in cap/dead-cap/NTC tables; the NTC table only applies
to imported real rosters). Mod support: commissioner options and **Game > CSV Roster
Import** (validate/preview/import teams.csv+players.csv, write a
playable fictional 32-club template, start a NEW career from an
import with rollback on failure). No attribute editing anywhere:
no player/staff editor and no live-league export/re-import.
Roster data is fictional by default — see
`ROSTER_SOURCE_OPTIONS.md` before importing a file from
elsewhere. Goalie-pulling /
6-on-5 exists (`goalie_pull.py`). See `KNOWN_ISSUES.md` for the
honest list.

## Tests

Canonical test command (from the repo root, with
`pip install -r requirements.txt` plus `pytest` installed;
PySide6 must be present — Qt tests do not stub it):

```
python -m pytest tests --collect-only -q   # must collect clean, RC 0
python -m pytest tests -q -rs              # full suite; -rs shows skips
python run_regression.py --full            # one-command battery:
                                           # QA scripts + full suite
```

Tests whose `qa_*` harness is not in the tree skip explicitly at
module level with a `QUARANTINED (lane I)` reason (see
`tests/_harness_guard.py`) — they are listed by `-rs`, never
silently dropped, and re-enable when the harness is restored.
The quarantine list (module, missing harness, owner, review date)
is `REGRESSION_QUARANTINE.md`. Single tests that need a file nobody
committed are named, with the reason, in `tests/quarantine.py`.
