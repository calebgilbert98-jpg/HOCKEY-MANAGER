# God-module extraction plan (PD-30, 2026-12-30)

Plan only — no refactor in this lane. Measured on the v0.26.94 tree
(AST census, importer counts are static import statements outside
`archive/` and `tests/`). Census refreshed PD-30 2026-12-31 on the
v0.26.98 tree (line counts only; shapes/importers are v94 values
unless noted). Done since: captaincy mixin (2026-12-31) and inbox/
presser mixin `game_manager_inbox.InboxMixin` (PD-30, 17 methods
verbatim, `game_manager.py` 18,285 → 17,844; shipped v0.26.99).
Tranche 3 (2026-12-31, unshipped lane): order item 2 done —
`SaveLoadView`/`SaveLoadWindow` moved verbatim to
`save_load_view.py` (1,338 lines; 11 silent except-pass handlers
converted to `logger.debug`, the tranche-2 precedent),
`save_load_system.py` 7,425 → 6,160 and now Tk-free (`messagebox`
stays: `GameSaveManager`/`_show_save_error` use it; popup_system
was already in the closure); lazy PEP 562 re-export keeps
`from save_load_system import SaveLoadView` (plus `SaveLoadWindow`,
`SAVE_UI_AVAILABLE`, `_SAVE_UI_IMPORT_ERROR`) working, view stays
in the r18 closure/allowlist until that re-export is dropped (the
quarantine step). Census row below is pre-split.
Tranche 2 (2026-12-31, unshipped lane): order item 1 done —
`FantasyDraftView` + browser helpers moved verbatim to
`fantasy_draft_view.py` (5,079 lines), `fantasy_draft.py`
7,126 → 2,111 and now Tk-free; lazy PEP 562 re-export keeps
`from fantasy_draft import FantasyDraftView` working, view stays
in the r18 closure/allowlist until that re-export is dropped
(the quarantine step). Census row below is pre-split.

## Census

| Module | Lines | Shape | Importers |
|---|---:|---|---:|
| `game_manager.py` | 17,844 | `GameManager` ~17,400 lines / 225 methods + MP/captaincy/inbox mixins | ~15 |
| `simulation.py` | 14,555 | `GameSim` 13,796 / 281 methods | ~17 |
| `game_classes.py` | 10,540 | `League` 4,984, `Player` 1,489, `Team` 612 | ~367 |
| `native_ui/main_window.py` | 8,560 | `HubPage` 5,043, `MainWindow` 2,584 | ~0 |
| `reputation_system.py` | 7,821 | 228 top-level functions | ~190 |
| `save_load_system.py` | 7,425 | `GameSaveManager` 4,916, `SaveLoadView` 1,220 | ~7 |
| `fantasy_draft.py` | 7,126 | `FantasyDraftView` 5,014 (Tk), `FantasyDraftManager` 1,826 | ~9 |
| `pbp_visual_sim.py` | 6,057 | `PBPVisualSim` 5,481 | ~0 |
| `quick_sim.py` | 5,834 | `AdvancedGameSim` 4,792 | ~9 |
| `visualizer_engine.py` | 5,635 | `VisualizerEngine` 3,374 | ~3 |
| `daily_news.py` | 5,527 | 139 top-level functions | ~7 |
| `trade_engine.py` | 5,090 | 96 top-level functions | ~109 |
| `ai_team_management.py` | 4,784 | `AITeamManager` 4,546 | ~5 |
| `native_ui/screens/watch.py` | 4,614 | `WatchScreen` 3,179 | ~2 |
| `game_manager_mp.py` | 590 | `MultiplayerMixin` (split 2027-01-01 into `multiplayer/host_*.py`) | ~1 |
| `spatial_hockey_engine.py` | 3,647 | `SpatialHockeySim` 3,491 | ~3 |

## Rules for every extraction (the guards that already exist)

1. **Verbatim move + re-export first.** New module gets the code
   unchanged; the old module re-exports every moved name, so no
   caller changes in the same step. Behaviour change is a separate,
   later step. (Precedent: `settings_store`, `game_manager_mp`,
   `buyout_math`.)
2. **Bundle closure is a ratchet.** Every new module must be added
   to `puck_dynasty_native.spec` `_ENGINE_ALLOWLIST` in the same
   change; `tests/test_r18_bundle_hygiene.py` recomputes the closure
   and fails otherwise. Tk-freedom of the closure is asserted there.
3. **Differential test per extraction** where the moved code is
   pure-ish (buyout_math pattern); for stateful code, a seeded
   before/after sim-day or save round-trip must be bit-identical.
4. **One extraction per push**, smallest seam first; never extract
   from two god modules in one batch (merge conflicts across lanes
   cost more than the extraction saves).
5. **No silent fallback**: moved code keeps its exact failure
   behaviour; import guards added only where the bundle needs them,
   and named in the spec comment.

## Order (risk-adjusted: seam clarity × importer count)

1. **`fantasy_draft.py` Tk view out** — `FantasyDraftView` (5,014
   lines) is a Tk surface in a native bundle; the native fantasy
   screen already exists. Quarantine candidate like Item 10, after
   confirming no closure importer reaches the view. Biggest
   bundle-risk reduction per line moved.
2. **`save_load_system.py` view out** — same shape:
   `SaveLoadView`/`SaveLoadWindow` (~1,250 lines) vs
   `GameSaveManager`. Native save screen exists; verify closure.
3. **`native_ui/main_window.py` HubPage split** — `HubPage` (5,043)
   into `native_ui/hub_page.py`; hub widget data already extracted
   (`hub_widgets_data.py`), so the seam is proven. Zero importers =
   contained blast radius; film the hub before/after.
4. **`reputation_system.py` / `trade_engine.py` / `daily_news.py`
   function-group splits** — pure function piles (228/96/139 fns).
   Split by domain prefix into sibling modules with re-exports;
   high importer counts (~190/~109) make the re-export rule
   mandatory, but the moves are mechanical and differential-testable.
5. **`game_classes.py` Player/Team out** — `League` stays; `Player`
   (1,489) and `Team` (612) to `player.py`/`team.py` with
   re-exports. ~367 importers: only with the full test suite green
   and a save round-trip (pickle class paths! `__reduce__`/alias
   registration must keep old saves loadable — check
   `save_load_system` class remapping before touching this).
6. **`game_manager.py` mixin carve-outs** — continue the
   `game_manager_mp` precedent: one domain mixin per push
   (calendar/advance, inbox, finances), each verbatim. Never split
   `GameManager.__init__` state ownership in the same step.
7. **Sim engines last** — `simulation.py` `GameSim`, `quick_sim.py`,
   `spatial_hockey_engine.py`, `pbp_visual_sim.py`: extraction only
   along already-pure seams (event tables, probability helpers),
   gated on seeded distribution checks (GPG/PP% bands), never on
   line count alone. These are balance-critical; a moved line that
   changes RNG call order is a balance change.

## Explicitly not planned

- No package restructure (`engine/` etc.) — import-path churn across
  ~400 modules and pickle save paths for zero player value.
- No `game_classes.League` split until save-format class remapping
  is proven.
- `archive/` stays in-repo (history/quarantine evidence) and out of
  the bundle — verified by `tests/test_pd29_pd30_provenance_bundle.py`
  (spec datas/hiddenimports carry no `archive` entry; legacy Tk
  modules are hard-excluded).
