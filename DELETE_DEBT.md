# Delete debt (Item 10, 2026-12-29)

Vertical slice, honest scope. Native Qt is the sole UI; this pass
removed the legacy Tk surface from the repo root, split the biggest
domain cluster out of `game_manager.py`, and made the touched paths
fail loud instead of swallowing errors.

## Done

- **Quarantined 65 modules** (4.5 MB) to `archive/legacy_tk_2026-12-29/`:
  the Tk entrypoint `main.py` (`HockeyManagerGUI`, 487 methods),
  `windows.py`, every Tk window/view, and dead infra only they imported
  (`checkpoint_manager`, `lazy_loading`, `memory_optimization`,
  `database_indexing`, `email_generator`, `bulk_ai_club`, …), plus
  `qa_ui_repairs/` and the two tools that imported `main`
  (`validate_scoring_season.py`, `verify_slate_headless.py`).
  Evidence: none is in the native bundle closure (static + literal
  dynamic imports, r18 analyzer); importers were only each other,
  legacy QA, or historical pass tests. Both `.bat` launchers already
  ran `puck_dynasty_native.py`.
- **Split GameManager**: 92 `_mp_*` methods (~3,500 lines) moved
  verbatim to `game_manager_mp.MultiplayerMixin`; `GameManager`
  inherits it. `game_manager.py` 21,398 → ~17,870 lines (ratchet
  guard at 18,500). `_player_needs_waivers` moved with it, re-exported.
- **Duplicate models killed**: duplicate `_set_blockers_app`/
  `_blockers_app` definitions in `game_manager.py` (second shadowed
  first); `mp_adversarial` chaos suite rebound from dead
  `HockeyManagerGUI` handlers to live `GameManager` handlers — it had
  been testing dead code. `_mp_is_claimed` (only handler GameManager
  lacked) ported from the legacy GUI.
- **Bug found by the rebind**: `GameManager._mp_is_goalie` had lost
  `@staticmethod` in the port, so every MP `set_lines`/`set_captaincy`
  raised `TypeError`. Fixed; guard test covers it. Chaos suite now
  58/58 handler + 17/17 boundary against live code.
- **Fail-loud**: 127 silent `except: pass` in the extracted MP module,
  64 in `native_ui/main_window.py` (native_ui total 752 → 688, budget
  ratcheted down in fresh-audit2 guards),
  and the touched blocker/resolver paths in `game_manager.py` now log
  at debug with traceback (`puck_dynasty.mp` /
  `puck_dynasty.game_manager`). Not fail-hard: MP probes must not
  crash a live session, but they no longer swallow invisibly.
- **Spec allowlist repaired**: 12 closure modules (Items 1–9's
  `decision_journal`, `universe_packs`, `staff_market`,
  `development_authority`, screens, plus `bulk_event_model`,
  `draft_engine`, `gm_difficulty`, `coach_role_requests`,
  `game_manager_mp`) were missing from `_ENGINE_ALLOWLIST`; r18
  closure test was failing. Now closure == allowlist (331).
- **Guards**: `tests/test_item10_delete_debt.py` (quarantine stays,
  no native imports of quarantined modules, MP surface present,
  zero except-pass in extracted module, no duplicate defs, size
  ratchet).

- **2026-12-31 follow-up (v0.26.97 tree)**: game_manager.py had
  crept back to 18,707 lines (over the 18,500 ratchet) and one silent
  `except: pass` had landed in game_manager_mp.py (PD-21 claim-bury
  probe in `_mp_demote_player`), plus two more in game_manager.py
  itself (PD-21 floor-window probe, goalie condition probe) despite
  the "zero remain" note below. Fixed honestly, ratchet NOT loosened:
  the contiguous 13-method captaincy cluster (~429 lines) extracted
  verbatim to `game_manager_captaincy.CaptaincyMixin` (only module
  dependency was the logger; same logger name), game_manager.py now
  18,285 lines; all three except-pass sites now debug-log with
  traceback. Spec `_ENGINE_ALLOWLIST` gained `game_manager_captaincy`.
  Guards strengthened: zero except-pass asserted for MP + captaincy +
  game_manager.py, captaincy surface asserted on GameManager.

## Not done / still owed (named, not hidden)

- Silent `except: pass` remain in the native closure
  (`simulation.py`, `quick_sim.py`, …; ~4,150 at Item 10 time).
  `game_manager.py` is done: all 522 pass-only handlers converted
  to debug-log in chunks (150 + 372, 2026-12-29), zero remain.
  A closure-wide conversion still needs per-site triage (many are
  expected optional-UI probes).
- 14 Tk-importing modules remain in the native closure behind guarded
  imports/stub bases (`popup_system`, `playoff_system`,
  `fantasy_draft`, `save_load_system`, …). They are load-bearing
  dual-use modules, not dead; extracting their Tk-free cores is the
  next slice, caller-migration first (existing struct lane-D pattern).
- Historical struct pass tests (struct3–struct10 lane D) assert
  pass-era closure sizes/quarantine lists and are stale; they were
  not rewritten here. `mp_adversarial/test_transport_chaos.py` fails
  at import (pairing code now required) — pre-existing, untouched.
- Snapshot pushes cannot delete files on GitHub: quarantined modules
  remain at the remote root until a real git push lands the move.
  Route investigated 2026-12-29 (local 2a31784): origin/native-ui
  (c5b6f36) is a strict ancestor of local HEAD -- 133 commits behind,
  0 ahead -- so `git push origin HEAD:native-ui` is a plain
  fast-forward and carries all 74 root deletions (no-renames diff)
  plus the 135 files the snapshot tree is missing (1,351 remote vs
  1,486 local tracked). No force-push, no history rewrite needed.
  The Build Native workflow failing on snapshot pushes is consistent
  with that incomplete tree (legacy root modules present, spec
  datas/modules absent); locally the workflow's syntax check (430
  files, py3.11 grammar) and lockfile check both pass. A
  "Legacy quarantine guard" step now fails snapshot trees loud with
  the push route named, instead of a cryptic bundle failure.
  Not pushed from the batch that wrote this (local-commit-only
  instruction); the push is the one remaining step.
