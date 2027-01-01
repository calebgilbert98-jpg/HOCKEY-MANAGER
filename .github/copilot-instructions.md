# Puck Dynasty: notes for AI assistants

- Python 3.11 and PySide6. The app starts at `puck_dynasty_native.py`; screens
  are in `native_ui/screens/`, dialogs in `native_ui/dialogs/`.
- The engine is the top-level modules: `game_manager.py`, `game_classes.py`,
  `simulation.py`, `quick_sim.py`, `save_load_system.py`. Multiplayer is in
  `multiplayer/`.
- The old Tk app (`main.py`, `windows.py`, `GAME_VIEWER.py`) is gone. Do not add
  `tkinter` imports.
- Project rules are in `CLAUDE.md` and `LANES.md` on the `coordination` branch.
  Every push to `native-ui` publishes a release.
- Run the tests with `python tests/run_all.py`.
