# Puck Dynasty codebase guide

A technical reference for Claude sessions working on Puck Dynasty: how the game works and where everything lives. Written 1 Jan 2027 by Claude C (Caleb's Claude Duet task, lane D) from the code at `native-ui` commit df58b438 (v0.26.107). Line numbers drift as the code changes: grep the function name when a line is off. Nothing here was changed in the code.

**Read first:** this index, then `13-rules-traps-new-findings.md`, then the chapters for the area you are about to change. The full list of known bugs is `reviews/2027-01-01-code-review.md` (findings by lane at its end).

| # | Chapter | Read it when you touch |
|---|---|---|
| 01 | [Architecture, module map and startup](01-architecture.md) | startup, launcher, GameManager layout, imports, user paths, settings, logging; the map of all 395 modules |
| 02 | [Data model](02-data-model.md) | `game_classes.py`: Player, Contract, Team, League, EmailMessage/Inbox, staff; every inbox `action_type` with producer and resolver |
| 03 | [Day loop and season calendar](03-day-loop-and-calendar.md) | `simulate_day`, daily/weekly/monthly systems, the dated season calendar, offseason order, playoffs, sim-to-date and Continue |
| 04 | [Full sim engine (GameSim)](04-engine-full-sim.md) | `simulation.py`: lineups, shifts, shots, saves, penalties, OT, shootouts, tactics, stat recording, tuning constants |
| 05 | [Quick sim, Watch and the composite layer](05-engines-quick-watch-composites.md) | `bulk_event_model.py`, `spatial_hockey_engine.py`, `engine_contract.py`, `attribute_composites.py`, `mesh_system.py`, `scenario_composites.py`; where composites are and aren't used (PD-61) |
| 06 | [Contracts, cap, transactions and AI GMs](06-contracts-cap-trades-ai.md) | cap, signing, FA/UFA, RFA, trades, deadline, waivers, buyouts, IR/LTIR, roster limits, AI team management; every AI decision point and its human check |
| 07 | [Draft, prospects, scouting, development and the AHL](07-draft-prospects-development.md) | generation, lottery, entry and fantasy drafts, prospect leagues and world pool, rights, scouting and fog, development, the AHL |
| 08 | [Saves, loading and persistence](08-saves-and-persistence.md) | save format, every serialized field, restore order, integrity, autosave, Continue and close-save, RNG streams; recipe for a new saved field |
| 09 | [Multiplayer](09-multiplayer.md) | host, client, protocol messages, all 45 actions and their handlers, snapshots, lobby, rejoin; sequences and a recipe for a new MP action |
| 10 | [Native UI](10-native-ui.md) | main window, screens (table of all 77), binding to the engine, threads, dialogs, widgets, updater; recipe for a new screen |
| 11 | [Media, narrative, morale, staff and manager career](11-media-morale-staff-career.md) | headlines, media, news, narrative, fans, finances, reputation, dressing room, captaincy, coaches, staff, board and career, goals, awards, expansion, assistant GM |
| 12 | [Tests, CI, build and release](12-tests-ci-build-release.md) | test layout and commands, guard tests, workflows, PyInstaller spec, packaging, versioning, release and update path |
| 13 | [Rules, traps and new findings](13-rules-traps-new-findings.md) | everything: the rules, cross-cutting traps and 36 issues found while writing this guide |

## The game in one screen

- Python 3.11, PySide6, PyInstaller one-folder build; entry `puck_dynasty_native.py` -> `native_ui/launcher_app.py` -> `native_ui/main_window.py` (MainWindow) -> `GameManager()` (`game_manager.py:142`, mixins `game_manager_mp.py`, `game_manager_captaincy.py`, `game_manager_inbox.py`).
- Every day: `GameManager.simulate_day` (`game_manager.py:4349`). NHL games run in GameSim (Full, default) or `bulk_event_model` (Quick) per league detail; AHL runs a Poisson sim in `ahl_league.py`; a watched game runs `SpatialHockeySim`.
- State: `league` (teams, free agents, pools, schedules, news stores) on the GameManager; saved by `save_load_system.GameSaveManager` as a PDSS envelope; MP snapshots use the same serializer.
- Multiplayer: host-authoritative TCP; clients send actions (`multiplayer/protocol.py` `SUPPORTED_ACTIONS`), the host applies them in `_apply_multiplayer_action` -> `_apply_management_action` -> `_mp_*` and broadcasts state.
- Team and lanes: see LANES.md on `coordination`. Release owner Claude A. Either Caleb or Chris can approve.

