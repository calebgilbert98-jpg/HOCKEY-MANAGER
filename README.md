# Puck Dynasty

A hockey management simulator inspired by Eastside Hockey Manager and
Football Manager. Take over an NHL franchise: manage the roster, set
tactics and lines, develop prospects, work the trade market, and watch
every game unfold in a broadcast-style visualizer.

**Version:** 0.26.53 (native beta13; the `VERSION` file is the
source of truth — see `CHANGELOG.md` and `KNOWN_ISSUES.md`)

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

The current beta zip is a source build — there is no `.exe` or
installer inside it.

1. **Prerequisites:** Python 3.11+ (tick "Add python.exe to PATH"
   on Windows).
2. **Launch:** double-click `Puck Dynasty.bat`, or run
   `pip install -r requirements.txt` once (PySide6, Pillow,
   Flask, customtkinter) then `python puck_dynasty_native.py`.
3. **New game:** New Career, pick your team, set the scoring-rate
   slider, and drop the puck. See `QUICKSTART.md`.

Save files live in `saves/`. Settings are stored automatically.

## Project layout

- `puck_dynasty_native.py` — native (PySide6) entry point;
  `native_ui/` is the sole UI source of truth
- `game_manager.py` — career/day-advance orchestration
- `simulation.py` / `quick_sim.py` — game simulation engines
- `visualizer_engine.py` — the broadcast game visualizer
- `game_classes.py` — core data model (players, teams, league)
- `database_generator.py` — procedural player/database generation
- `save_load_system.py` — PDSS saves with integrity fingerprint

## Status

Actively developed native beta. Players are generated/fictional
(real data only in cap/dead-cap/NTC tables). Editor/mod support:
staff attribute editor, commissioner options, and **Game >
Player Editor & CSV Import** (edit any roster/AHL/prospect/FA
player; validate/preview/import teams.csv+players.csv, write a
playable fictional 32-club template, export the live league to
CSV, start a career from an import with rollback on failure).
Roster data is fictional by default — see
`ROSTER_SOURCE_OPTIONS.md` before importing a file from
elsewhere. Goalie-pulling /
6-on-5 exists (`goalie_pull.py`). See `KNOWN_ISSUES.md` for the
honest list.
