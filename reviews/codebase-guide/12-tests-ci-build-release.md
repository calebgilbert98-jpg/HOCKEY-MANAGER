# 12 Tests, CI, build and release

Everything that proves, packages and ships the game: the pytest suite in `tests/` (272 `test_*.py` files, run one process per file by `tests/run_all.py`), the QA battery `run_regression.py` and the root `qa_*` harnesses, the two GitHub workflows (`.github/workflows/tests.yml` gates every lane push/PR; `build-native.yml` builds, validates and publishes a full GitHub release on every push to `native-ui`), the two PyInstaller specs (game one-folder bundle, launcher one-file Setup), `packaging/` (update payload + `update.json`), the version files, and the runtime updater/launcher that consume the release (`native_ui/updater.py`, `native_ui/update_dialog.py`, `native_ui/launcher_core.py`, `native_ui/launcher_app.py`, `user_paths.py`, entry routing in `puck_dynasty_native.py`). Project rules live only on the `coordination` branch (`git show origin/coordination:CLAUDE.md`, `...:LANES.md`); there is no CLAUDE.md in the `native-ui` tree.

## Map

| Path | Lines | Role | Key names |
|---|---|---|---|
| `tests/conftest.py` | 36 | repo root on sys.path, `QT_QPA_PLATFORM=offscreen`, quarantine skip hook | `pytest_collection_modifyitems` (:19), `pytest_terminal_summary` (:30) |
| `tests/run_all.py` | 82 | CI runner: each file in its own `python -m pytest` subprocess, compares failures with `known_failures.txt` | `RESULT` (:18), `run` (:21), `main` (:49) |
| `tests/known_failures.txt` | 5 | failures the Tests workflow tolerates; "Only ever remove lines" | 1 entry: `tests/test_hub_lane_b.py::test_hub_fits_one_screen_1600x1000_no_scroll` |
| `tests/quarantine.py` | 82 | nodeid -> reason map, skipped by conftest | `QUARANTINE` (35 entries: 26 missing-harness, 9 stale "CI runs" greps), `_add` (:16) |
| `tests/_harness_guard.py` | 49 | module-level loud skip when a `qa_*` harness is missing; GUI stubs only if import fails | `require_harness` (:15), `stub_missing_gui_modules` (:28) |
| `qtstub/PySide6/` | 4+252+152+841 | functional-minimal fake PySide6 (QtCore/QtGui/QtWidgets) for headless screen-logic tests | used by `tests/test_native_team_h.py:18`, `qa_lane4_spectator_wizard_a11y.py:277,327`; `test_sim_to_date.py:25`, `test_season_flow_bypass.py:38` skip if it shadows real Qt |
| `run_regression.py` | 209 | QA battery, tiers quick/core/full | `_python` (:39), `STEPS` (:58), `missing_step_script` (:100), `direct_tests` (:118), `main` (:149) |
| `REGRESSION_QUARANTINE.md` | 72 | list of `require_harness` users (must match exactly), missing-harness table (empty) | guarded by `tests/test_pd28_regression_command.py` |
| `REGRESSION_GUARDS.md` | 46 | history ledger of repeat-class -> guard | doc only |
| `RELEASE_CHECKLIST.md` | 117 | manual pre-push / post-release checks | lines 88-103 are stale (prerelease gating) |
| `validate_release.py` | 335 | manual post-release check of the portable zip + Linux source smoke | `check_release` (:72), `check_bundle_contents` (:119), `run_smoke_test` (:191), `main` (:299) |
| `selftest.py` | 176 | `PuckDynasty.exe --selftest`: boot, gen, 3 sim days, save/reload, main window | `run_selftest`; never run by CI |
| `qa_*.py`, `qa_*/`, `playthrough_harness_A|B/`, `mp_adversarial/` | see E | QA/film/soak/research harnesses | not collected by `run_all` (tests/ only) |
| `.github/workflows/tests.yml` | 46 | full suite with real Qt on Linux | job `full-suite` |
| `.github/workflows/build-native.yml` | 482 | release pipeline | jobs `full-suite` (:24), `build-windows-native` (:27), `engine-smoke-tests` (:448) |
| `puck_dynasty_native.spec` | 630 | game one-folder bundle `dist/PuckDynasty/` | BUILD stamp (:21-47), `_ENGINE_ALLOWLIST` (:70-447, 360 names), `_collect_screens` (:450), `Analysis` (:475) |
| `puck_dynasty_setup.spec` | 211 | launcher one-file `dist/PuckDynastySetup.exe` | `_launcher_logo` (:80), `Analysis` (:95, `optimize=2` :143), binary diet `_keep_binary` (:171) |
| `packaging/make_update_manifest.py` | 79 | builds `dist/PuckDynasty-v<V>-update.zip` + `dist/update.json` | version check (:24-33), `_commit` (:36), zip (:53-72), manifest (:73-78) |
| `packaging/check_legacy_root.py` | 30 | CI step: fail if a retired file from `archive/legacy_tk_2026-12-29/` is back in root | `returned` (:19), `KEPT` (:16) |
| `packaging/check_push_base.py` | 99 | manual: refuse a push that would remove recent live lines | `main` (:44) |
| `packaging/version_info.txt` | 15 | Windows version resource for both exes | `filevers=(0, 26, 78, 0)` stale; strings 0.26.107 |
| `packaging/installer.iss`, `installer.nsi` | 116, 99 | retired installers, still version sources guarded by tests | `#define AppVersion`, `!define APP_VERSION` |
| `packaging/make_whats_new.py`, `whats_new.txt`, `make_wizard_images.py` | 32, 95, 89 | What's-new text for retired Inno wizard; whats_new first line is version-guarded | `main` |
| `build_windows.bat` | 62 | local Windows build (no `--workpath`, see traps) | |
| `VERSION`, `native_ui/VERSION`, `BUILD` | 1 each | `0.26.107`, `0.26.107`, `dev` | |
| `native_ui/updater.py` | 559 | in-game self-update + `--apply-update`/`--rollback` helper | see K |
| `native_ui/update_dialog.py` | 397 | Qt dialog + `UpdateFlow`, `schedule_update_check` (:347) | |
| `native_ui/launcher_core.py` | 418 | launcher engine (state machine, manifest, download, install, plans) | see K |
| `native_ui/launcher_app.py` | 857 | launcher window; `run_launcher` (:845) | |
| `user_paths.py` | 145 | canonical user-data dirs, legacy rescue | `user_data_dir` (:40), `migrate_legacy_user_data` (:115) |
| `puck_dynasty_native.py` | 329 | entry: routes helper/selftest/launcher/game | :23, :29, :44-50, :51-79, `main` (:262) |
| `requirements-lock.txt` | | 6 exact direct pins: PySide6 6.12.0, Pillow 11.0.0, customtkinter 5.2.2, Flask 3.1.3, pyinstaller 6.22.3, pytest 9.1.1 | transitives float |

## How it works

### A. The pytest suite and `run_all.py`

1. `pytest` is run from the repo root (no pytest.ini/pyproject/setup.cfg; rootdir = repo root, nodeids are `tests/<file>.py::...`). `tests/conftest.py:12-16` prepends the repo root and sets `QT_QPA_PLATFORM=offscreen` (setdefault). It does **not** set `PD_USER_DATA`, so in a dev tree every save/settings/log write goes to the repo root (`user_paths.py:46`).
2. `conftest.pytest_collection_modifyitems` (:19) imports `tests/quarantine.py` and adds `skip("QUARANTINED: <reason>")` to every item whose nodeid is a key in `QUARANTINE`; `pytest_terminal_summary` (:30) prints the count.
3. `python tests/run_all.py [--out DIR] [--jobs N]` (`main` :49): lists `tests/test_*.py` sorted, runs `run(name)` in a `ThreadPoolExecutor(jobs)` (default `os.cpu_count()`), each = `sys.executable -m pytest tests/<name> -q -rfEs --tb=short -p no:cacheprovider`, cwd=ROOT, env `COLUMNS=300 QT_QPA_PLATFORM=offscreen`, **timeout 900 s per file** (:26).
4. Per-file verdict (`run` :21-46):
   - `bad` = every nodeid from lines matching `^(?:FAILED|ERROR) (\S+)` (:18, :36). Collection errors give `tests/<file>.py` as the nodeid.
   - If exit code is not 0 or 5 and no FAILED/ERROR line was printed, and not (negative code and a clean `N passed` summary, i.e. Qt aborting at interpreter shutdown) -> the whole file `tests/<name>` is a failure (:39-41). Timeout -> code -1 -> normally whole-file failure.
   - **Exit 5 (no tests collected) is a pass** (:40).
   - Pass count = last `(\d+) passed` in the last 400 chars (:42). Skips are not counted or checked.
5. `main` reads `known_failures.txt` (text before `#`, blank lines dropped, :64-65); prints `P passed, F failed (K known) in N files`, then "NEW FAILURES" and "known failures that now pass" lists and the `E  ` lines (max 25) of each failing file. **Exit 1 only on new failures** (:78); a known failure that now passes is reported, not fatal.
6. `--out DIR` writes `<DIR>/<file>.log` per test file (CI uploads `results/`).

Files that collect 0 tests and therefore never run under `run_all`/CI (AST-checked: no `test*` function, no `Test*`/TestCase class): `test_beta8_sim_parity`, `test_beta10_sim_parity`, `test_beta11_sim_parity`, `test_beta14_visualizer`, `test_goalies_tab_position`, `test_is_goalie_sweep`, `test_player_card_bars`, `test_staff_attribute_bars`, `test_staff_detail_card`, `test_updater`. Confirmed: `pytest --collect-only` on test_updater/test_staff_detail_card/test_is_goalie_sweep/test_beta10 returns rc 5. They run only as scripts (`python tests/test_updater.py`). (`test_hub_footage_lane_b`, `test_launcher_polish`, `test_struct6_laneB_pp_parity` look empty by name but use `unittest.TestCase` subclasses and do collect.)

### B. Three separate "tolerated failure" mechanisms

| Mechanism | Where | Effect | When allowed |
|---|---|---|---|
| Known failure | `tests/known_failures.txt` | test runs and fails; `run_all` exits 0 | "Only ever remove lines" (file header). Currently 1 line (lane A). |
| Quarantine | `tests/quarantine.py` via `conftest.py:19` | test skipped with `QUARANTINED: reason` | "tests that cannot pass on any checkout"; "Never add a test here because the game fails it" (:5). Deadline 2027-01-31; owners idris (harness) / Claude A (CI greps). |
| Harness tripwire | `tests/_harness_guard.require_harness(path, label)` (:15) | whole module skips at import if the harness file is missing | used by 7 modules listed in `REGRESSION_QUARANTINE.md:24-32`; all harnesses present today, so none skip. Adding/removing a user must update that table (`test_pd28_regression_command.py::test_quarantine_list_matches_guard_users`). |

Quarantine keys are nodeids relative to the repo root: run pytest from the root or they silently stop matching. The 9 `_CI` entries (`quarantine.py:9-11, 183-200`) grep `build-native.yml` for their own file name; their reason ("CI runs two suites") is stale because `tests.yml` runs every file and `test_struct3_laneD_architecture.py::TestCiRunsGuards::test_release_waits_for_every_test_file` (:224) asserts that.

### C. qtstub and PySide6-free runs

- `qtstub/PySide6` emulates enough widgets for `_build_body/refresh/render` logic, records state, fires signals synchronously. Not a visual test.
- `test_native_team_h.py:18` inserts `qtstub` into `sys.path` at import time and chdirs; anything else in the same process then sees the fake Qt. That is why `run_all` isolates files and why `test_sim_to_date.py` / `test_season_flow_bypass.py` skip when `PySide6.__file__` contains `qtstub`.
- Without real PySide6: 74 of 272 test files mention PySide6; 13 import it at module top level (collection ERROR), others `importorskip`/`skipUnless`/`except ImportError: HAVE_QT=False` (skip). A `run_all` without PySide6 reports every top-level-import file as a NEW FAILURE, so the full suite is only meaningful with the lockfile installed. `known_failures.txt` was "Recorded 2026-12-31 from the first full run with real Qt".

### D. QA battery `run_regression.py`

`python run_regression.py [--quick|--full] [--list] [--only a,b]` (default tier core). `_python()` (:39) picks `$PUCK_PYTHON`, then `../.pdvenv/bin/python`, then `./.venv/bin/python`, then `sys.executable` (POSIX paths only). Each step is a subprocess, cwd ROOT, env `QT_QPA_PLATFORM=offscreen PUCK_DYNASTY_NO_MODAL=1`, verdict = exit code; timeout = FAIL; a step whose `argv[1]` script is missing = FAIL with "MISSING harness" (:181-187). `--only` filters within the chosen tier; a name outside the tier -> "unknown step(s)", exit 2 (:166-168). Exit 0 only if all steps pass.

| Step | Command | Timeout | Tiers |
|---|---|---|---|
| ops-feel-a11y | `qa_ops_feel_a11y.py` | 600 | quick core full |
| invariant | `qa_invariant_checker.py` | 600 | quick core full |
| visualizer-engine | `qa_visualizer_engine.py` | 600 | quick core full |
| viz-net-barrier | `qa_visualizer_net_barrier.py` | 900 | quick core full |
| perf-regression | `qa_perf_regression.py` | 600 | quick core full |
| pytest-collect | `-m pytest tests --collect-only -q -p no:cacheprovider` | 600 | quick core full |
| bundle+syntax | `run_regression.py --direct-tests tests/test_r18_bundle_hygiene.py tests/test_r19_syntax_gate.py` (imports modules and calls every `test_*` with no pytest; stubs pytest if absent, :118) | 900 | quick core full |
| beta-closure | `qa_beta_closure/qa_beta_closure.py` | 1800 | core full |
| lane-c-ui | `qa_lane_c/qa_lane_c.py` | 1200 | core full |
| save-mp-trust | `qa_beta_closure/qa_lane_b_save_mp_trust.py` | 1200 | core full |
| lane4-a11y-nowizard | `qa_lane4_spectator_wizard_a11y.py --skip-wizard` | 1200 | core full |
| rivalry-hype / story-arcs / media-memory | `tests/test_r8f_rivalry_hype.py`, `tests/test_r10_story_arcs.py`, `tests/test_r14_crossref_memory.py` as scripts | 600 | core full |
| lane4-full-wizard | `qa_lane4_spectator_wizard_a11y.py` | 1800 | full |
| error-hunt | `qa_beta_closure/qa_error_hunt.py` | 1800 | full |
| invariant-cleanup | `qa_invariant_cleanup.py` | 1200 | full |
| sim-wiring | `qa_lane_c_sim_wiring.py` | 1200 | full |
| mp-snapshot-trust | `qa_mp_snapshot_trust.py` | 1200 | full |
| pytest-suite | `-m pytest tests -q -rs -p no:cacheprovider` (one process, not isolated like run_all) | 7200 | full |

All 16 step scripts exist at df58b438. Soaks (`qa_soak_native_longrun.py`, not in tree) and `qa_balance_proof.py` are deliberately in no tier. CI never runs this battery.

### E. Other harnesses (not in CI)

| Harness | What it is |
|---|---|
| `qa_balance_proof.py` | factor/OT/slider balance proof; always exits 0 (prints PASS flags); simulates 82-game seasons |
| `qa_sim_truth.py` | sim-truth distributions; used by `tests/test_sim_truth_coherence.py` (require_harness) |
| `qa_struct9/10/11_laneA/evaluate.py`, `qa_promptpack_laneB/harness.py`, `qa_beta17_laneB/harvest.py` | research harnesses behind require_harness tests |
| `qa_item3..9_*/footage.py`, `qa_pd091011/film_driver.py`+`film.sh`, `qa_pd1415/film_driver.py`, `qa_v102_laneA/film_driver.py` | screenshot/film drivers, no asserts or vacuous checks, hardcoded home paths |
| `qa_ui_repairs/qa_r6/r7/r8_*.py` | dead (import removed Tk modules) |
| `playthrough_harness_A/dayloop.py` | `advance_days(gm, n, policy=None, tap=None, log=print, ...)` (:476) presses Continue (`simulate_day`) with a blocker policy (`_RESOLVERS`: salary_cap :163, captaincy :327, season_meeting :334, fantasy_draft :348, salary_floor :354, dress_minimum :376, ltir_compliance :405); used by `tests/test_r6_ltir_compliance.py:289`. `_resolve_captaincy`/`_resolve_fantasy_draft` import `.boot`, which does not exist. |
| `playthrough_harness_B/dayloop.py` | stale fork of A, unused |
| `mp_adversarial/` (`harness.py`, `fakeapp.py`, `test_*_chaos.py`) | MP chaos suites; run as `python3 -m mp_adversarial.test_handler_chaos` from root; pytest `tests/` never sees them |
| `validate_season.py`, `validate_sim.py`, `validate_scoring_season.py`, `balance_validate.py`, `verify_*_live.py`, `bench_load_times.py`, `r10_acceptance_probe.py`, `playtest_driver.py` | ad hoc validators; `validate_scoring_season.py:16` imports quarantined `main` and cannot run |

### F. `tests.yml` (workflow "Tests")

- Triggers (:6-12): push to `claude/**`; pull_request into `native-ui`; `workflow_dispatch`; `workflow_call` (used by build-native).
- `permissions: contents: read`; `concurrency: tests-${{ github.ref }}`, cancel-in-progress (:17-19).
- Job `full-suite` on ubuntu-latest, 60 min, env `QT_QPA_PLATFORM=offscreen`: checkout -> setup-python 3.11 -> `apt-get install libegl1 libgl1 libxkbcommon0 libdbus-1-3 libfontconfig1 fonts-dejavu-core` -> `pip install -r requirements-lock.txt` -> `python tests/test_r20_lockfile_current.py` -> `python tests/run_all.py --out results` -> upload artifact `test-results` (always).
- Fails only on a failure not in `known_failures.txt`. Builds and releases nothing.

### G. `build-native.yml` (workflow "Build Puck Dynasty Native")

Triggers (:9-18): push to `native-ui`; `workflow_dispatch` with input `announce` (boolean, **never read**). `permissions: contents: write` for the whole workflow (:20-21). No concurrency group, no branch check on dispatch.

Job graph: `full-suite` (:24, `uses: ./.github/workflows/tests.yml`) and `engine-smoke-tests` (:448) run in parallel; `build-windows-native` (:27) `needs: [engine-smoke-tests, full-suite]`.

`engine-smoke-tests` (windows-latest, 45 min): checkout **`ref: native-ui`** (:457-459, branch head, not `github.sha`) -> Python 3.11 -> `pip install --upgrade pip` + `pip install -r requirements-lock.txt` -> `python tests/test_r20_lockfile_current.py` -> `python -m pytest tests/test_r16b_engine_smoke.py -v` -> `python -m pytest tests/test_r18_bundle_hygiene.py -v` (which also star-imports `test_live_work_guard`).

`build-windows-native` (windows-latest), steps in order:

| Line | Step | Fails the release when |
|---|---|---|
| 31-33 | checkout `ref: ${{ github.sha }}` | |
| 35-38 | `python packaging/check_legacy_root.py` (runner's default Python, before setup-python) | a retired file (not in `KEPT`) from `archive/legacy_tk_2026-12-29/` is in root |
| 40-43 | `APP_VERSION=$(cat VERSION)` | |
| 45-48 | setup-python 3.11 | |
| 50-79 | 3.11 `compile(..., PyCF_ONLY_AST)` over `native_ui/**`, `multiplayer/**`, root `*.py` | any SyntaxError (3.12-only f-strings make modulegraph silently drop modules) |
| 81-86 | `pip install --upgrade pip`; `pip install -r requirements-lock.txt`; import QApplication | |
| 88-89 | `python tests/test_r20_lockfile_current.py` | lock not exact / workflow installs outside the lock |
| 91-92 | `pyinstaller puck_dynasty_native.spec --noconfirm --workpath pyi_build` | spec raises (0 screens, bad SHA) |
| 94-115 | dump + upload `pyi_build/*/warn-*.txt` (always) | |
| 117-120 | `Compress-Archive dist/PuckDynasty -> dist/PuckDynasty-Native-v<V>-Windows.zip` | |
| 122-123 | `python packaging/make_update_manifest.py <V>` | VERSION or native_ui/VERSION != `<V>` |
| 125-136 | `pyinstaller puck_dynasty_setup.spec --noconfirm --workpath pyi_build`; copy to `dist/Puck-Dynasty-Setup-v<V>.exe` | |
| 138-271 | Validate bundle (inline Python): extract zip; `PuckDynasty.exe` >= 5 MB; `_internal/` present; set of `native_ui/screens/*.py` (minus `__init__`) must equal screens found via `_internal/native_ui/screens/` files + PYZ TOC (`PyInstaller.archive.readers.pkg_archive_contents`); missing **or unexpected** screen = fail | |
| 273-278 | upload artifact (portable zip) | |
| 280-296 | `softprops/action-gh-release@v1`: tag `native-v<V>`, name `Puck Dynasty Native v<V>`, fixed body, files Setup exe, `-update.zip`, `update.json`, portable zip; `draft: false`, **`prerelease: false`**, `target_commitish: github.sha` | |
| 298-446 | Discord post (secret `DISCORD_BOT_TOKEN`; warns, never fails): "v<V> is live!" to Releases thread, then keyword-bucketed `git log <prev_tag>..HEAD --oneline` to UI/Gameplay/Playtest threads | |

What gates a release: the whole Tests suite (run_all, Linux, real Qt), R16b + R18 (+live_work_guard) on Windows but on the branch head, R20 twice, the legacy-root guard, the 3.11 syntax gate, both PyInstaller builds, the manifest version check and screen-set bundle validation. Not gating: `--selftest` of the built exe (header :6 claims it, no step exists), `validate_release.py`, the QA battery, any Setup exe check, any tag-exists/version-bump check.

### H. PyInstaller specs

`puck_dynasty_native.spec`:
1. BUILD stamp (:21-47): SHA from `PD_BUILD_COMMIT` or `GITHUB_SHA`, must match `[0-9a-f]{7,64}`, **written into the repo `BUILD` file** before Analysis; in Actions with no SHA -> RuntimeError; local build with no env keeps `dev`.
2. `_ENGINE_ALLOWLIST` (:70-447): 360 module names, must equal the r18 closure exactly (both directions). Passed as hiddenimports.
3. `_collect_screens` (:450): filesystem scan of `native_ui/screens/*.py` and `native_ui/widgets/*.py` -> hiddenimports; empty -> RuntimeError (:466).
4. `Analysis(['puck_dynasty_native.py'], pathex=[_spec_dir], datas=[...] (:488-511), hiddenimports=[PIL..., PySide6..., native_ui core, dialogs, draft/morale forced] + _screen_mods + allowlist (:513-540), excludes=[flask, werkzeug, jinja2, tkinter, customtkinter, main, quarantined Tk modules...] (:541-595))`.
5. `EXE(name='PuckDynasty', exclude_binaries=True, upx=True, console=False, icon=puck_dynasty_icon.ico, version=packaging/version_info.txt)` (:602-620); `COLLECT(..., name='PuckDynasty')` (:621-630) -> `dist/PuckDynasty/{PuckDynasty.exe,_internal/...}`. PyInstaller 6 puts datas (VERSION, BUILD, docs, assets) under `_internal/`.

`puck_dynasty_setup.spec`: same entry script and BUILD-stamp block (duplicated :51-77); datas = 512px generated logo, VERSION, BUILD, CHANGELOG.md; hiddenimports = Qt Widgets/Core/Gui, `native_ui.launcher_app/launcher_core/launcher_content/updater/app_icon`, `user_paths`, `crash_report`; excludes the whole game (`native_ui.main_window`, screens, widgets, dialogs, update_dialog, `game_manager`), PIL/numpy/pandas, most Qt modules, several stdlib packages (incl. `sqlite3`, `multiprocessing`, `unittest`); `optimize=2` (asserts stripped); post-Analysis filter drops translations, non-kept plugins and `_DROP_LIBS`; one-file `EXE(name='PuckDynastySetup', upx=False, strip=False, console=False)`. Entry routing opens the launcher because the exe name contains "setup" (`puck_dynasty_native.py:45-50`).

`--workpath pyi_build` exists because PyInstaller's default `build/` workdir collides with the tracked `BUILD` file on case-insensitive Windows (CHANGELOG 0.26.96). It is a project rule and a guard (`test_live_work_guard.py` PROTECTED entry for build-native.yml).

### I. Payload, `update.json` and hashes

`python packaging/make_update_manifest.py <version> [dist_dir]`:
1. Refuses if `VERSION` or `native_ui/VERSION` (each skipped if unreadable) != `<version>` (:24-33).
2. `commit` = `PD_BUILD_COMMIT` / `GITHUB_SHA` / `git rev-parse HEAD` / `"unknown"` (:36-48).
3. Zips `dist/PuckDynasty/` with paths relative to it, skipping dirs named `saves`, `logs`, `.rollback`, `user_data` at any depth, files named `settings.json`, and top-level `VERSION`/`BUILD`/`BUILD.json`; then writes `VERSION` (= `<version>`), `BUILD.json` ({version, commit}), `BUILD` (commit) at the payload root (:53-72). `_internal/VERSION` and `_internal/BUILD` from the spec datas stay too.
4. `update.json` = `{version, commit, payload_name, sha256 (of the zip), size}` (:73-78). Produced in the same job and uploaded to the same release as the payload: it detects corruption, not tampering (nothing is signed; exes are unsigned, TODO :131).

Consumers: `updater.check_for_update` (:130) and `launcher_core.fetch_latest_manifest` (:143) take only `sha256`, `size`, `commit` from `update.json` (PD-25); version comes from the release `tag_name`, payload URL/name from the first asset ending `-update.zip`; GitHub's asset `digest` is only a `setdefault` fallback (a mismatch with update.json is silently ignored). `stage_payload` (:195) refuses no hash / wrong hash, >20,000 entries or >4 GiB, absolute paths, `..`, drive letters, symlink entries; unwraps a single top folder.

### J. Versioning

| File | Holds | Read by | Guard |
|---|---|---|---|
| `VERSION` | `0.26.107` | CI tag/asset names (build-native.yml:43), `make_update_manifest.py`, spec datas -> `_internal/VERSION` | `test_trust_polish_lane1.py::test_version_agrees_everywhere_user_facing`, `test_pd29_pd30_provenance_bundle.py::test_docs_version_agree` |
| `native_ui/VERSION` | `0.26.107` | `updater.current_version()` in a dev tree (falls to `dirname(updater.py)/VERSION`) | same two |
| payload-root `VERSION` | `<version>` | installed `updater.current_version(target)`, `launcher_core.detect_install` | `test_update_manifest.py` |
| `BUILD` | `dev` in git; SHA in CI builds | `updater.current_build`, MP handshake identity | `test_pd29_pd30_provenance_bundle.py` (spec stamp tests) |
| `packaging/version_info.txt` | strings `FileVersion`/`ProductVersion` 0.26.107; `filevers/prodvers=(0,26,78,0)` | both exe resources | strings guarded; tuple unguarded |
| `packaging/installer.iss` `#define AppVersion`, `installer.nsi` `!define APP_VERSION` | 0.26.107 | nothing built | both tests |
| `packaging/whats_new.txt` line 1 `What's new in Puck Dynasty <V>` | | retired iss | both tests; regenerate with `python packaging/make_whats_new.py` |
| `CHANGELOG.md` first `## [<V>] - date` | | launcher patch notes, make_whats_new | both tests |
| `README.md` `**Version:** <V>`, `KNOWN_ISSUES.md` `Current version is **<V>**` | | docs | both tests |

The updater compares `(major, minor, patch)` ints parsed by `parse_version` (`updater.py:59`); an update requires tag > installed. Release owner alone edits version files, CHANGELOG, KNOWN_ISSUES, BETA_RELEASE_GATE, whats_new (CLAUDE.md).

### K. Updater, launcher, rollback (runtime side of a release)

Entry routing `puck_dynasty_native.py`:
- `:23-25` argv[1] in (`--apply-update`, `--rollback`) -> `native_ui.updater.cli` and exit (before crash hooks and logging).
- `:29-31` `--selftest` -> `selftest.run_selftest()`.
- `:44-50` `--launcher`/`--setup`/`--uninstall`, or frozen exe whose name contains "setup" and argv[1] != `--game` -> `native_ui.launcher_app.run_launcher(argv)` (argv otherwise ignored).
- `:51-79` frozen: `migrate_legacy_user_data(install=dirname(exe), dest=%LOCALAPPDATA%\PuckDynasty)` (copy-only) and `chdir` there; dev: `chdir` repo root.
- `main` (:262) -> splash -> `GameManager()` -> `native_ui.main_window.run` -> `schedule_update_check(app)` (:320-324).

In-game update: `update_dialog.schedule_update_check` (:347; skipped if `PD_NO_UPDATE_CHECK`) -> after 4 s: `updater.clean_update_temp()` (:397, deletes `puckdynasty-update-*`, `pd-helper-*`, `pd-download-*`, `pd-launcher-*` temp dirs older than 1 h) -> `take_update_marker()` (:427) shows done/failed from `<install>/.update-result.json` -> else worker thread `check_for_update()` -> `UpdateFlow.prompt` -> `start` -> `_fetch` (:244: `updater.download` https-only -> `stage_payload(dest, sha256)`) -> `_on_staged` (:328) -> `updater.launch_helper(stage, updater.install_dir())` (:503: copies the running install minus PRESERVE names to `%TEMP%\pd-helper-*`, or in a dev tree copies `updater.py`+`user_paths.py`; spawns `<helper> --apply-update <stage> <target> <pid>`) -> app quits after 900 ms.
Helper: `cli` (:537) -> `apply_update` (:492) -> `_wait_for_exit(pid, 60)` (:452, Windows `OpenProcess/WaitForSingleObject`) -> `_swap(stage, target)` (:263) -> marker `done` -> `_relaunch`. Any exception -> marker `failed`, relaunch, exit 1.
`_swap`: `rescue_user_data(target)` (copy legacy saves/settings/logs/user_data from `_internal`, root, `.rollback/_internal`, `.rollback` into user data; any copy error aborts before touching the install) -> move every non-PRESERVE entry of target into `.rollback-new-<pid>-<ts>` -> copy stage entries in (never taking `saves/settings.json/logs/user_data` at any depth) -> verify target `VERSION` parses and `PuckDynasty.exe` exists if it existed -> rotate `.rollback` -> `.rollback-old-*`, `.rollback-new-*` -> `.rollback`, delete old. On any exception: remove copied-in, move backups back, restore old rollback, re-raise. `PRESERVE = {saves, settings.json, logs, .rollback, user_data}` (:51).
Rollback: `PuckDynasty.exe --rollback [target]` -> `_restore_rollback` (:342): rescue, move current to `.rollback-holding-*`, move `.rollback` entries in, verify VERSION, delete holding and `.rollback`. Runs in-process from the install it replaces.

Launcher: `LauncherWindow.__init__` (launcher_app.py:159) target = `default_install_dir()` = `%LOCALAPPDATA%\Programs\PuckDynasty` (launcher_core.py:117; `~/PuckDynasty` if no LOCALAPPDATA) -> `detect_install` (:125, needs `PuckDynasty.exe` + parseable target `VERSION`) -> state `installed`/`not_installed` (`LauncherState`, `_TRANSITIONS` :39) -> `_check_updates` (:621) after 400 ms (`check_for_update(installed_version)` or `fetch_latest_manifest`). Install/update `_install_worker` (:675): `download_payload` (:243, `.part` + Range resume, pause/cancel via `DownloadControl`) -> `install_payload` (:332: `stage_payload`; `rescue_user_data`; existing install -> `updater._swap` in-process, else `_copy_tree_progress`; writes `.puck-dynasty-install.json`) -> `apply_shortcuts_windows` (PowerShell WScript.Shell: Desktop + Start Menu `--launcher`, Start Menu "(game)" `--game`) -> `apply_uninstall_entry_windows` (HKCU `...\Uninstall\PuckDynasty`, `UninstallString "<exe>" --uninstall`). Play = `Popen([exe, "--game"])` (:605). `_uninstall` (:813) only sets a label; `uninstall_plan` (:368) is never called.

### L. Release procedure and who releases

- Release owner: **Claude A, the only one who merges to `native-ui`**, under Caleb's standing OK (2026-12-31) for tested work (LANES.md:6). Caleb or Chris can approve; a Claude still needs its own person's yes to publish, delete or spend (CLAUDE.md:29-35, 59-60).
- Every push to `native-ui` is a public full release offered by the launcher/updater to all testers (CLAUDE.md:11-14).
- Sequence used by the release owner:
  1. `git fetch origin native-ui coordination`; merge approved lane PRs into `native-ui` (their Tests runs green).
  2. Bump the version everywhere in J (one commit), write CHANGELOG/KNOWN_ISSUES/README lines and `python packaging/make_whats_new.py`; update `packaging/version_info.txt` strings (and the `filevers/prodvers` tuple, which nothing checks).
  3. Locally: `python tests/run_all.py` with PySide6, `python tests/test_r20_lockfile_current.py`, `python packaging/check_legacy_root.py`, `python packaging/check_push_base.py --tree .` (from an up-to-date clone).
  4. `git push origin native-ui` -> build-native.yml -> release `native-v<V>` -> Discord.
  5. After the run: `python3 validate_release.py native-v<V> --repo "$PWD"` (checks only the portable zip + Linux source smoke); optionally the Windows proof list at RELEASE_CHECKLIST.md:104-117 (clean install, `--selftest`, update, failed update, `--rollback`, uninstall keeps saves).
  6. Update `LANES.md` "Live version" on `coordination`.

### M. Branch / PR workflow (from coordination CLAUDE.md + LANES.md)

1. `git fetch origin native-ui coordination`; read `git show origin/coordination:LANES.md`.
2. Claim: `git fetch origin coordination && git switch -C coordination origin/coordination`, edit only your row (status `working (branch, date)` -> `PR #n` -> `done`), commit, `git push origin coordination`; rejected push = someone else got there: fetch, re-read, never force (LANES.md:139-145). No update for 48 h: ask before taking a lane. coordination triggers no workflow.
3. Shared files (`game_manager.py`, `game_classes.py`, `save_load_system.py`): one open PR per file, claimed in LANES.md "Shared files in use".
4. Work on `claude/<lane>-<topic>` branched from `origin/native-ui` (never from `puck-v97-merge`); edit only lane-owned files; cross-lane needs go under "Requests" in LANES.md.
5. Rebase on `origin/native-ui` before the PR; never force-push a branch you do not own. Each push to `claude/**` runs the Tests workflow; the PR into native-ui runs it again.
6. Open the PR into `native-ui`; paste your own test results; put release-note text in the PR body (not in CHANGELOG/version files). Composites disconnects need Caleb or Chris by name in the PR.
7. Release owner merges with a person's OK.

## Exact commands

```bash
# one file / one test, no PySide6 needed for non-Qt files (run from repo root!)
cd <repo> && PD_USER_DATA=$(mktemp -d) PYTHONDONTWRITEBYTECODE=1 \
  python -m pytest tests/test_r21_method_lengths.py -q -p no:cacheprovider
python -m pytest "tests/test_launcher_v2.py::test_update_replaces_and_rolls_back" -q -p no:cacheprovider
python -m pytest tests/test_x.py -q -rs        # -rs shows skips / QUARANTINED reasons

# script-only files (0 collected under pytest)
python tests/test_updater.py ; python tests/test_staff_detail_card.py
python tests/test_laneK_updater_safety.py      # also standalone; pytest collects it too
python tests/test_r20_lockfile_current.py      # stdlib only; CI step

# full suite exactly as CI (needs real PySide6 + Linux Qt libs)
python3.11 -m venv ../.pdvenv && ../.pdvenv/bin/pip install -r requirements-lock.txt
sudo apt-get install -y libegl1 libgl1 libxkbcommon0 libdbus-1-3 libfontconfig1 fonts-dejavu-core
QT_QPA_PLATFORM=offscreen ../.pdvenv/bin/python tests/run_all.py --out /tmp/results --jobs 4

# headless screen logic with the stub (only tests written for it)
python -m pytest tests/test_native_team_h.py -q   # inserts qtstub itself

# QA battery
python run_regression.py --list ; python run_regression.py --quick ; python run_regression.py --full
PUCK_PYTHON=../.pdvenv/bin/python python run_regression.py --only invariant,pytest-collect --quick

# guards the release job runs
python packaging/check_legacy_root.py
python -m pytest tests/test_r16b_engine_smoke.py tests/test_r18_bundle_hygiene.py -v
python packaging/check_push_base.py --tree /path/to/tree   # after git fetch origin native-ui

# local builds (Windows)
pyinstaller puck_dynasty_native.spec --noconfirm --workpath pyi_build
python packaging/make_update_manifest.py "$(cat VERSION)"
pyinstaller puck_dynasty_setup.spec --noconfirm --workpath pyi_build
dist\PuckDynasty\PuckDynasty.exe --selftest    # log: %LOCALAPPDATA%\PuckDynasty\logs\selftest.log

# post-release
python3 validate_release.py native-v0.26.107 --repo "$PWD" [--skip-download]
python3 validate_release.py --smoke-only --repo "$PWD"
```

Keep any venv outside the repo (e.g. `../.pdvenv`, which `run_regression._python` finds first): `test_live_work_guard._shipping_files` skips only `archive .git tests __pycache__ ux_mockups qtstub build dist pyi_build` and `qa_*/playthrough*/mp_adv*`, so a `.venv/` in the root would be walked for undefined names (likely red and slow); `test_composites_toggle_display_only` also walks all dirs.

## State

| Item | Defined in | Persisted | Notes |
|---|---|---|---|
| `QUARANTINE` dict | `tests/quarantine.py` | source | keyed by root-relative nodeid |
| known failures | `tests/known_failures.txt` | source | exact nodeids or `tests/<file>.py` |
| `STEPS` | `run_regression.py:58` | source | pinned by `test_pd28_regression_command.py` |
| `_ENGINE_ALLOWLIST` (360) | `puck_dynasty_native.spec:70` | source | == r18 closure; `len(closure) == 360` hardcoded in `test_struct5_laneD_architecture.py:189`, `test_struct6_laneD_architecture.py:193` |
| `RED_LIST_IMPORTERS` | `tests/test_struct6_laneD_architecture.py:87` (copies in struct3/4/5) | source | exact importer census of ctk_theme/modern_ui/modern_widgets/coordinate_simulation/pbp_visual_sim |
| `BUILD` | repo file | **overwritten in the checkout** by either spec when a SHA env is set | commit it only as `dev` |
| `dist/update.json`, `dist/*-update.zip`, Setup exe, portable zip | CI job workspace | GitHub release `native-v<V>` assets | |
| install tree | `%LOCALAPPDATA%\Programs\PuckDynasty\{PuckDynasty.exe,_internal,VERSION,BUILD,BUILD.json,.rollback\,.update-result.json,.puck-dynasty-install.json}` | disk | `.rollback` = previous version |
| user data | `user_paths.user_data_dir()`: `PD_USER_DATA` > frozen `%LOCALAPPDATA%\PuckDynasty` > dev repo root | disk | `saves/`, `settings.json`, `logs/` (puck_dynasty.log, crash_*.txt, selftest.log), `user_data/` |
| temp | `%TEMP%\puckdynasty-update-*`, `pd-download-*`, `pd-helper-*`, `pd-launcher-*` | cleaned after 1 h by `clean_update_temp` | |
| HKCU `Software\Microsoft\Windows\CurrentVersion\Uninstall\PuckDynasty` | `launcher_core.py:33,209` | registry | never removed |
| env switches | `PD_USER_DATA`, `PD_NO_UPDATE_CHECK`, `PD_DEBUG`, `PD_LOG_FILE`, `PD_BUILD_COMMIT`, `PUCK_PYTHON`, `PUCK_DYNASTY_NO_MODAL`, `QT_QPA_PLATFORM`, `PUCK_MP_FOG_REDACT` (`multiplayer/fog_redact.py:85`) | | |

## Extension points

**Add a test file**: `tests/test_<lane>_<topic>.py` with real `test_*` functions or `unittest.TestCase` classes (a `main()`-only file collects 0 and never runs in CI). Use `tmp_path`/`monkeypatch.setenv("PD_USER_DATA", ...)`; do not chdir or insert stubs at module level. Qt: `pytest.importorskip("PySide6")` plus offscreen `QApplication.instance() or QApplication([])`; assert `isHidden()` not `isVisible()` on never-shown widgets. It is picked up by `run_all.py` automatically.

**Tolerate a failure**: only the release owner's call; known_failures lines are only removed. Quarantine only for "cannot pass on any checkout" with owner + date via `_add(path, reason, *names)`. A new `require_harness` user must be added to `REGRESSION_QUARANTINE.md` table.

**Add a top-level (or multiplayer/native_ui) module the game imports**: (1) add its name to `_ENGINE_ALLOWLIST` in `puck_dynasty_native.spec` (sorted); (2) bump `360` in `test_struct5_laneD_architecture.py:189` and `test_struct6_laneD_architecture.py:193`; (3) if it imports a red-list module, update `RED_LIST_IMPORTERS` in struct3/4/5/6 laneD tests; (4) no unguarded module-level tkinter/customtkinter import (r18 `test_no_closure_module_unguardedly_imports_excluded_libs`); (5) 3.11 syntax only; (6) run `python -m pytest tests/test_r18_bundle_hygiene.py tests/test_struct3_laneD_architecture.py tests/test_struct4_laneD_architecture.py tests/test_struct5_laneD_architecture.py tests/test_struct6_laneD_architecture.py`. Submodules imported only as `from . import x` are not seen by r18 (see traps) but should still be listed.

**Add a screen**: drop `native_ui/screens/<name>.py`; the spec's `_collect_screens` and CI bundle validation pick it up automatically (exact set); r18 requires `native_ui.screens.<name>` in the allowlist (all native_ui modules are closure roots); struct3 laneD `TestScreenRegistryCensus` requires it registered or declared a helper. A file in `native_ui/screens/` that is not a module to ship will fail validation as "unexpected" only if it reaches the TOC.

**Ship a data file**: add to `datas` in `puck_dynasty_native.spec:488` (lands in `_internal/`); add to `puck_dynasty_setup.spec:99` too if the launcher reads it. Read it via `sys._MEIPASS` or the module dir, never cwd (frozen cwd is the user-data dir).

**Add a QA battery step**: append `(name, [PY, "script.py", ...], timeout, "tiers")` to `STEPS`; keep `pytest-collect` in all tiers and `pytest-suite` full-only (`test_pd28_regression_command.py::test_run_regression_has_pytest_steps`).

**Add a CI step that installs packages**: only `pip install -r requirements-lock.txt` or `pip install --upgrade pip` (`test_r20_lockfile_current.py:579`). New dependency: add to `requirements.txt` and an exact pin to `requirements-lock.txt`.

**Add a release asset**: add the path under `files:` (build-native.yml:289-293). The updater only uses `update.json` and the first asset ending `-update.zip`; do not add a second `*-update.zip`.

**Bump the version**: every row in J, in one commit on native-ui by the release owner; tests `test_trust_polish_lane1.py::test_version_agrees_everywhere_user_facing` and `test_pd29_pd30_provenance_bundle.py::test_docs_version_agree` must pass; `make_update_manifest.py` refuses a mismatch in CI.

**Add a guard for a project rule**: put it in `tests/` (CI), not in a `qa_*` script (REGRESSION_GUARDS.md rule: "no fix claimed without a guard test in tests/"); prefer behaviour over source-substring greps.

## Invariants and rules

| Rule (source) | Guard (what it asserts) |
|---|---|
| Never push to native-ui from a lane (CLAUDE.md:11) | none (process) |
| Releases never prerelease (CLAUDE.md:47) | **no test**; `validate_release.py` check 1 (manual); workflow `prerelease: false` (:295) |
| Keep `--workpath pyi_build` (CLAUDE.md:48) | `tests/test_live_work_guard.py::test_restored_work_still_present` (substring in build-native.yml) |
| Updates never touch saves in `%LOCALAPPDATA%\PuckDynasty` (CLAUDE.md:46) | `test_laneK_updater_safety.py`: `test_two_updates_and_rollback_careers_survive`, `test_locked_file_mid_backup_restores_install_and_rollback`, `test_copy_failure_and_bad_payload_restore`, `test_payload_user_data_never_clobbers` (only `_internal/saves`), `test_rescue_failure_aborts_before_touching_install`, `test_migration_never_overwrites_conflicting_career`, `test_helper_copies_full_install_not_exe_only`, `test_wait_for_exit_never_kills_pid0_on_windows_path`, `test_saves_and_settings_resolve_to_user_data`, `test_manifest_stamps_commit_and_refuses_version_mismatch`, `test_missing_hash_refused`; `test_launcher_v2.py::test_update_replaces_and_rolls_back`, `::test_hash_mismatch_refuses_and_touches_nothing`, `::test_uninstall_plan_keeps_careers_by_default`; `test_update_manifest.py::test_manifest_payload_version_exact_and_hashed`; `test_updater.py` (script-only, never in CI) |
| Payload must be hash-verified, no redirect (PD-25) | `test_pd25_security.py::test_stage_payload_requires_hash`, `::test_stage_payload_rejects_backslash_traversal`, `::test_manifest_cannot_redirect_download`, `::test_download_https_only` |
| New top-level module in spec (CLAUDE.md:57) | `test_r18_bundle_hygiene.py::test_allowlist_matches_static_and_dynamic_closure` (set equality), `::test_dynamic_targets_import_with_tk_blocked`, `::test_no_closure_module_unguardedly_imports_excluded_libs`; `test_struct3_laneD_architecture.py::TestBundleClosure::test_closure_equals_allowlist`, `::test_quarantined_stay_out_and_excluded` |
| 3.11 syntax incl. multiplayer | build-native.yml:50-79; `test_r19_syntax_gate.py` (gate step globs reach `multiplayer/**`) |
| Only the lockfile installs (R20) | `test_r20_lockfile_current.py::test_lockfile_is_current` (also run as script in both workflows) |
| Release waits for every test file | `test_struct3_laneD_architecture.py::TestCiRunsGuards::test_release_waits_for_every_test_file` |
| BUILD provenance | `test_pd29_pd30_provenance_bundle.py::test_spec_stamps_build_from_env`, `::test_spec_stamp_fails_loud`, `::test_both_specs_bundle_build_datas`, `::test_archive_not_in_bundle_specs`, `::test_no_live_module_imports_archive`, MP handshake build-pin tests |
| Retired Tk files stay archived | `test_live_work_guard.py::test_no_retired_file_is_back_in_the_root`; `test_item10_delete_debt.py::TestQuarantine`; CI `check_legacy_root.py` |
| No undefined names in shipping code / lost work stays | `test_live_work_guard.py::test_no_new_undefined_names`, `::test_known_list_only_shrinks`, `::test_restored_work_still_present` (PROTECTED list :49-75) |
| Size / god-method ratchets | `test_item10_delete_debt.py::test_game_manager_size_ratchet` (<= 18,500; now 18,014), fantasy_draft <= 2,200 (now 2,111, :222), save_load_system <= 6,200 (now 6,175, :278); `test_r21_method_lengths.py` (game_manager <= 9, simulation <= 4 methods over 200 lines) |
| Silent fallbacks | `test_fresh_audit2_guards.py::TestSilentFallbackGuards::test_silent_fallback_budget_ratchet` (except/pass <= 629, safe_call <= 1763 in native_ui) |
| No attribute editing | `test_no_attribute_editing_no_composites.py::test_no_live_attribute_editor`, `::test_no_staff_attribute_editor`, `::test_save_fingerprint_binds_attributes`; `test_staff_detail_card.py` (script-only) |
| Composites toggle only shows/hides | `test_composites_toggle_display_only.py::test_default_hidden_everywhere`, `::test_toggle_persists_and_gates`, `::test_no_consumer_outside_display` (no engine reads the toggle), `::test_panel_fog_safe_and_gated`. **No test asserts the CLAUDE.md:39-44 rule that every engine uses composites**; these docstrings still say "display only". |
| Human-managed clubs untouched by AI | `test_mp_human_compliance_guard.py` (LTIR scripted, roster compliance, merit promotion), `test_mp_human_compliance_exemption.py`, `test_mp_human_trade_market_guard.py`, `test_waiver_wire_not_dressed.py`, `test_jul1_fa_preemption.py` (no human case) |
| MP fog-redact flag off | `test_pd25_fog_redact.py::TestHostFlag::test_default_off_full_truth_env_on_redacts`, `::TestRedactExtensionsLaneD::test_env_flag_parsing_default_off`; `test_pd25_fog_derived.py`, `test_v102_laneD_fog_adversarial.py` |
| One-shot decisions | `test_inbox_oneshot_guards.py`, `test_mp_inbox_oneshot_guards.py`, `test_rng_reroll_guards.py` |
| Engine invariants | `test_r16b_engine_smoke.py` I1 determinism (two boots in one process, 25 days, Small DB, fantasy draft), I2 trade-eval totality, I3-I8 cap/LTIR identities |
| Do not loosen a threshold or test to pass (CLAUDE.md:45) | process; `known_failures.txt` header "Only ever remove lines" |

## Known traps

1. **Dev-tree update wipes the checkout (confirmed).** `schedule_update_check` runs in source runs too (`puck_dynasty_native.py:320-324`, no `frozen` check in `update_dialog.py:347`). If `native_ui/VERSION` < latest release and the player clicks Update, `UpdateFlow._helper` passes `updater.install_dir()` = repo root (`user_paths.py:37`) and `_swap` moves every non-PRESERVE entry (including `.git` and all source) into `<repo>/.rollback` and drops the Windows payload in. Reproduced with `_swap` on a fake tree in /tmp. Set `PD_NO_UPDATE_CHECK=1` for source runs; never press Update in a dev checkout.
2. **The built exe is never launched in CI.** build-native.yml:6 and selftest.py:4 say CI runs `--selftest`; no step does. Frozen-only boot crashes ship.
3. **engine-smoke-tests tests a different commit.** `ref: native-ui` (:459) vs build `github.sha` (:33): R16b/R18 can pass on a newer head than the one released, or on native-ui when dispatching another branch.
4. **Dispatch from any branch releases it** (no `if: github.ref == 'refs/heads/native-ui'`), and the `announce` input is never read (Discord always posts).
5. **No version-bump / tag-exists check.** A push without bumping VERSION re-releases tag `native-v<V>` (softprops v1 updates the existing release's assets, keeps the old tag commit); installed testers never get it (updater needs strictly greater version), new installs do.
6. **Exit code 5 counts as pass** (`run_all.py:40`): the 10 script-only files in A never run in CI; `test_is_goalie_sweep` and `test_beta10_sim_parity` fail when run directly (per prior review; not re-run here). Skips are invisible to `run_all` too: a broken Qt install turns Qt files green-by-skip where they use importorskip.
7. **`conftest` does not isolate user data.** Tests and harnesses write `settings.json`, `saves/`, `logs/` into the repo root; `test_laneK_updater_safety.py` sets `os.environ["PD_USER_DATA"]` globally and never restores it (order-dependent in one process); `test_tour2_lane1.py` loads `saves/Boston_Bruins_career.hm` that only exists if another test wrote it. Always run with `PD_USER_DATA=$(mktemp -d)` locally and check `git status` after.
8. **One pytest process != CI.** `pytest tests/` (and run_regression's `pytest-suite`) shares one process: qtstub shadowing, module-level `sys.modules` stubs (`test_lines_dressing_overall_scale.py`, `test_r10_story_arcs.py`), global chdir. Compare with `run_all.py`, not with a single pytest run.
9. **900 s per-file timeout** vs R16b's two engine boots (~11 min each on Windows per the job comment, :449-453): a slow Linux runner turns `test_r16b_engine_smoke.py` into a whole-file failure that blocks releases.
10. **r18 cannot see `from . import x`.** `_static_imports` (test_r18:105-130) records only the package for `from . import acting_host`; `multiplayer.acting_host`, `multiplayer.fog_redact`, `multiplayer.spectator` are imported that way (`net_client.py:65-68`, `acting_host.py:209`) and are not in the allowlist. They ship only through modulegraph's own discovery.
11. **Bundle validation checks only screens** (build-native.yml:190-269) and only the portable zip; engine modules, dialogs, multiplayer and the Setup exe are unchecked. `validate_release.py` also checks only the `-Windows.zip`, and its `--repo` defaults to `~/workspace/hockey-manager` (:308): pass `--repo "$PWD"`.
12. **`packaging/version_info.txt` numeric version is 0.26.78** (`filevers/prodvers` :4); both exes report File version 0.26.78.0. The string tests pass; the quarantined "all four version sources" tests were the only broader checks.
13. **`build_windows.bat:42` has no `--workpath pyi_build`** and installs inline pins only when PySide6 is missing; it builds neither the Setup nor the payload. Use the pyinstaller commands above.
14. **Specs overwrite the tracked `BUILD`** when `PD_BUILD_COMMIT`/`GITHUB_SHA` is set (spec :40-41); `git checkout BUILD` before committing. `pyi_build/` is not in `.gitignore`.
15. **Uninstall does nothing.** `UninstallString` = `"<exe>" --uninstall` (launcher_core.py:218) opens the launcher, `run_launcher` ignores argv, `_uninstall` (launcher_app.py:813) only sets text. packaging/README.md:33-34 promises otherwise.
16. **Launcher update and `--rollback` run from inside the install they replace** (`install_payload` -> `updater._swap` in-process, launcher_core.py:351; `_restore_rollback` via `PuckDynasty.exe --rollback`). The in-game path uses a temp helper copy for this reason. On Windows, moving `_internal` with loaded DLLs out from under the running process will likely fail and roll back (unverified: no Windows test exists; RELEASE_CHECKLIST.md:114 lists rollback as a manual check). `--rollback` errors are not caught and the windowed exe shows nothing (crash hooks install after :23).
17. **update.json is not a signature.** Same job, same release, no key; `digest` from GitHub is only a fallback and disagreements are ignored (`updater.py:162-164`; pinned silently by `test_pd25_security.py::test_manifest_cannot_redirect_download`).
18. **Stale docs that will mislead you**: CLAUDE.md:15 "CI does not run on pull requests" (tests.yml:9-10 runs on PRs and `claude/**` pushes) and CLAUDE.md:54-55 "CI gates: r16b, r18, r20" (the full suite gates now); RELEASE_CHECKLIST.md:88-103 "CI now publishes prereleases only ... promote with gh release edit" (workflow publishes full releases; following it breaks the never-prerelease rule); `quarantine.py:9` "CI runs two suites"; spec comment :483-487 "only portraits + theme are loaded at runtime"; `test_composites_toggle_display_only.py` / `test_no_attribute_editing_no_composites.py` docstrings "display only -- no sim/AI/scouting use" (superseded by the composites-core rule; the asserts themselves only check the toggle).
19. **Whole-workflow `contents: write`**, actions pinned by mutable tag (`softprops/action-gh-release@v1`), version spliced into inline Python/PowerShell via `${{ }}`, Discord posts without `allowed_mentions` and with substring keyword buckets ("ui" matches "build"). Changing build-native.yml reaches every tester on the next push.
20. **Lockfile pins only 6 direct deps**; shiboken6, PySide6-Essentials/Addons, pyinstaller-hooks-contrib etc. float, so two builds of one commit can differ.
21. **Concurrency on tests.yml** (`tests-${{ github.ref }}`, cancel-in-progress) is shared with the `workflow_call` from build-native: two quick pushes to native-ui cancel the first run's full suite, so that commit is never released.
22. **Vacuous asserts exist** (prior review, spot-checked): `isVisible()` on never-shown widgets (`test_lane_b_lying_ui.py:148-151`, `test_lane_c_voids.py:146,183`), `all(p in t.roster for p in t.roster ...)` (`test_ltir_softlock_seed202.py:107`), `except Exception: return` around code under test (`test_empty_states_lane3.py:136-158`, `test_no_attribute_editing_no_composites.py::test_composites_default_hidden`). A green test in these files proves less than its name.
23. **`run_regression._python` looks for `bin/python` only** (POSIX); on Windows it falls back to `sys.executable`. `qa_balance_proof.py` returns 0 regardless and uses an 82-game season (game is 84).
24. **Harness A's `.boot` import** (`playthrough_harness_A/dayloop.py:328,349`) does not exist: playthroughs reaching captaincy or fantasy-draft blockers raise ImportError. It also injects a PlayoffBracket when headless play skips the playoffs (:579-642), hiding that bug.

## Where to look for X

- Change how CI decides pass/fail: `tests/run_all.py:36-46` (per file), `:64-78` (known list, exit).
- Skip/quarantine a test: `tests/quarantine.py:16` (`_add`), hook `tests/conftest.py:19`.
- Tolerated failures: `tests/known_failures.txt`.
- Missing-harness tripwire: `tests/_harness_guard.py:15`; list `REGRESSION_QUARANTINE.md:24-32`.
- Battery steps/tiers: `run_regression.py:58-97`; interpreter choice `:39`.
- Tests workflow triggers/system libs: `.github/workflows/tests.yml:6-12`, `:32-35`.
- Release job order and gates: `.github/workflows/build-native.yml:27-296`; smoke job `:448-482`; Discord `:298-446`; release flags `:280-296`.
- Syntax gate scope: `build-native.yml:64-66` (+ `tests/test_r19_syntax_gate.py`).
- Bundle allowlist: `puck_dynasty_native.spec:70-447`; datas `:488-511`; excludes `:541-595`; exe flags `:602-620`.
- Closure analyzer: `tests/test_r18_bundle_hygiene.py:76-130` (modules/imports), `:248-285` (resolve/closure/dynamic targets), `:298` (test).
- Setup exe contents/diet: `puck_dynasty_setup.spec:99-187`.
- BUILD stamping: `puck_dynasty_native.spec:21-47`, `puck_dynasty_setup.spec:51-77`, `packaging/make_update_manifest.py:36-72`.
- Payload exclusions / manifest fields: `packaging/make_update_manifest.py:55-78`.
- Version sources and their test: `tests/test_trust_polish_lane1.py:22-37`, `tests/test_pd29_pd30_provenance_bundle.py:296-316`.
- Update check / manifest trust: `native_ui/updater.py:130-165`; launcher variant `native_ui/launcher_core.py:143-181`.
- Payload safety: `native_ui/updater.py:195-230`.
- Swap/rollback atomicity: `native_ui/updater.py:263-390`; PRESERVE `:51`.
- Helper process: `native_ui/updater.py:503-534`, `cli` `:537`; entry `puck_dynasty_native.py:23-25`.
- Update dialog flow and startup check: `native_ui/update_dialog.py:244-397`.
- User-data location and legacy rescue: `user_paths.py:40-46`, `:115-145`; frozen launch migration `puck_dynasty_native.py:51-79`.
- Launcher states/install: `native_ui/launcher_core.py:36-50`, `:117-140`, `:243-365`; window actions `native_ui/launcher_app.py:594-720`, uninstall `:813`, `run_launcher` `:845`.
- Shortcuts / uninstall registry: `native_ui/launcher_core.py:184-225`, `:382-418`.
- Selftest contents: `selftest.py` (docstring lists 6 checks).
- Post-release validator: `validate_release.py:72-118` (release + zip), `:191` (smoke), `:299` (CLI).
- Retired-file guard: `packaging/check_legacy_root.py` (`KEPT` :16); push-base guard `packaging/check_push_base.py:44`.
- Lane claims, release owner, live version: `git show origin/coordination:LANES.md` (:6-7, :139-145); rules `git show origin/coordination:CLAUDE.md`.
