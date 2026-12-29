# Legacy Tk quarantine (2026-12-29, Item 10 delete-debt)

Native Qt (`puck_dynasty_native.py` + `native_ui/`) is the sole UI.
These 65 modules (+ `qa_ui_repairs/`) were moved here from the repo
root because none is in the native bundle closure (static + literal
dynamic imports from the entry script and `native_ui/`, as computed
by `tests/test_r18_bundle_hygiene.py`), and their only importers were
each other, legacy QA scripts, or historical pass tests.

Includes the Tk entrypoint `main.py` (`HockeyManagerGUI`, the original
487-method GUI that `game_manager.GameManager` ported) and `windows.py`.
Both launchers (`Launch_Puck_Dynasty.bat`, `Puck Dynasty.bat`) already
ran the native entry; nothing shipped imports from here. The spec
keeps these names in PyInstaller `excludes` so a stray import cannot
silently re-bundle them; `tests/test_item10_delete_debt.py` guards
that they stay out of the root and out of the closure.

To resurrect a module: `git mv` it back to the root, add it to the
spec allowlist if the native closure imports it, and expect the
Item 10 guard to demand a deliberate update. History is intact
(`git log --follow`).
