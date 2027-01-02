"""Puck Dynasty native launcher.

Launches the PySide6/Qt native interface. The game logic runs in-process;
the UI calls it directly (no Flask, no browser, no HTTP).

Requires PySide6. Install the native dependencies first:
    pip install -r requirements.txt
(or ensure PySide6 is installed via the native build workflow's pinned
requirements).
"""
import sys
import os
import logging
import logging.handlers

# Ensure repo root is on the path. settings.json/saves/logs are relative
# to the working directory, which is set below: the user data folder in an
# installed build, this folder when run from source.
_APP_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _APP_DIR)
# Self-update helper mode: temp copy of the exe swaps the install
# after this process exits (see native_ui/updater.py). No UI/engine.
if len(sys.argv) > 1 and sys.argv[1] in ("--apply-update", "--rollback"):
    from native_ui.updater import cli as _updater_cli
    sys.exit(_updater_cli(sys.argv) or 0)
# CI/install proof (lane K item 4): built exe --selftest boots the
# engine, generates a small career, sims, saves, reloads, builds the
# main window offscreen, exits 0/1. Throwaway user data only.
if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
    from selftest import run_selftest as _run_selftest
    sys.exit(_run_selftest())
# Launcher modes (Battle.net-style front door, native_ui/launcher_app):
#   PuckDynastySetup.exe        bootstrap -> Install state
#   PuckDynasty.exe --launcher  installed -> Play / Update state
#   PuckDynasty.exe --game      straight into the game (Play target)
#   PuckDynasty.exe --uninstall launcher uninstall surface
# Launcher imports stay engine-free so the Setup bootstrap spec can
# exclude the whole game closure.
try:
    from crash_report import install_crash_hooks as _install_crash
    _install_crash()
except Exception:
    pass
_arg1 = sys.argv[1] if len(sys.argv) > 1 else ""
_is_setup_exe = "setup" in os.path.basename(
    sys.executable).lower() and getattr(sys, "frozen", False)
if _arg1 in ("--launcher", "--setup", "--uninstall") or (
        _is_setup_exe and _arg1 != "--game"):
    from native_ui.launcher_app import run_launcher
    sys.exit(run_launcher(sys.argv))
try:
    if getattr(sys, "frozen", False):
        # Installed build: careers/settings live in
        # %LOCALAPPDATA%\PuckDynasty, outside the install dir, so
        # in-app updates/reinstalls never touch them (Steam-style).
        from native_ui.updater import user_data_dir as _udd
        _data = _udd()
        os.makedirs(_data, exist_ok=True)
        # Rescue pre-fix careers/settings/logs from EVERY legacy
        # location (install top level, _internal, .rollback,
        # .rollback/_internal) -- the old migration only looked at
        # the top level, but the frozen game wrote into _internal,
        # so it rescued nothing (lane K). Copy-only, never
        # overwrites; runs every launch, cheap when nothing legacy
        # remains. Failures are reported, not swallowed silently.
        import user_paths as _up
        _copied, _errors = _up.migrate_legacy_user_data(
            install=os.path.dirname(sys.executable), dest=_data)
        if _copied:
            print(f"[launcher] rescued {len(_copied)} career/settings "
                  f"file(s) into {_data}", file=sys.stderr)
        for _e in _errors:
            print(f"[launcher] WARNING: could not rescue {_e}",
                  file=sys.stderr)
        os.chdir(_data)
    else:
        os.chdir(_APP_DIR)
except Exception as _e:
    # Saves would land wherever the game was started from, so say so.
    print(f"[launcher] WARNING: could not open the data folder: {_e}",
          file=sys.stderr)


def _pd_debug():
    return os.environ.get("PD_DEBUG", "").strip().lower() in (
        "1", "true", "yes", "on")


def _configure_logging():
    """Rotating file handler + stderr, configured once at launch.

    Fresh-audit lane B: native_ui.safe.safe_call logged every swallowed
    UI failure at ERROR, but no handler was configured anywhere, so in
    the windowed build those logs went nowhere and broken screens
    rendered plausible zeros.  Now they land in logs/puck_dynasty.log
    (2 MB x 3 rotations; PD_LOG_FILE overrides the path) and on stderr.
    PD_DEBUG also drops the level to DEBUG and makes safe_call
    re-raise instead of swallowing.  A read-only install dir must not
    stop the game starting: fall back to stderr-only and say so.
    """
    root = logging.getLogger()
    if getattr(root, "_pd_configured", False):
        return root
    root.setLevel(logging.DEBUG if _pd_debug() else logging.INFO)
    fmt = logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s")
    stderr_handler = logging.StreamHandler(sys.stderr)
    stderr_handler.setFormatter(fmt)
    root.addHandler(stderr_handler)
    # Lane K: logs in user_data_dir() too (frozen: outside the
    # install folder, so updates keep crash logs; dev: repo root,
    # unchanged). _APP_DIR is _internal when frozen.
    try:
        import user_paths as _up_logs
        _log_dir = _up_logs.logs_dir()
    except Exception:
        _log_dir = os.path.join(_APP_DIR, "logs")
    log_path = os.environ.get("PD_LOG_FILE") or os.path.join(
        _log_dir, "puck_dynasty.log")
    try:
        os.makedirs(os.path.dirname(os.path.abspath(log_path)),
                    exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            log_path, maxBytes=2_000_000, backupCount=3,
            encoding="utf-8")
        file_handler.setFormatter(fmt)
        root.addHandler(file_handler)
    except Exception as e:
        print(f"[launcher] file logging unavailable ({e}); "
              "stderr only", file=sys.stderr)
    # Pass 3: count every ERROR+ record into the degraded registry
    # the TopBar badge renders.  Engine fallbacks (trade_engine
    # belief failures etc.) logged at ERROR but never reached the
    # badge counter, so beta22 footage showed hundreds of trade
    # errors and no DATA INCOMPLETE badge.
    try:
        from native_ui.degraded import install_degraded_handler
        install_degraded_handler(root)
    except Exception as e:
        print(f"[launcher] degraded handler unavailable ({e})",
              file=sys.stderr)
    root._pd_configured = True
    logging.getLogger(__name__).info(
        "Puck Dynasty native launcher starting (PD_DEBUG=%s, log=%s)",
        _pd_debug(), log_path)
    return root


_configure_logging()


def _show_crash_dialog(path):
    """Tell the player a crash report exists (native_ui.crash_dialog).

    The packaged exe is windowed (console=False), so print() is
    invisible there -- without this the game just vanishes and the
    tester never finds logs/crash_*.txt to attach.
    """
    from native_ui.crash_dialog import show_crash_dialog
    show_crash_dialog(path)


try:
    from crash_report import install_crash_hooks as _install_crash2
    _install_crash2(on_crash=_show_crash_dialog)
except Exception:
    pass


def _import_run():
    from native_ui.main_window import run
    return run




def _make_splash(app):
    """The title screen, shown BEFORE the engine/window build (beta11
    lane J): launch used to sit ~10s on a black screen. main() updates
    its stage line between phases; run() gives it its five seconds and
    closes it once the real window is up."""
    try:
        from native_ui.brand import TitleScreen
        title = TitleScreen()
        title.setGeometry(app.primaryScreen().geometry())
        title.showFullScreen()
        app.processEvents()
        return title
    except Exception as e:
        print(f"[launcher] splash failed (continuing): {e}")
        return None


def _splash_stage(app, splash, text):
    try:
        if splash is not None:
            splash.set_stage(text)
        app.processEvents()
    except Exception:
        pass


def main():
    # QApplication + splash FIRST: something on screen within a
    # second, stage updates through engine/window construction.
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv)
    from native_ui.app_icon import apply_app_identity
    apply_app_identity(app)
    splash = _make_splash(app)
    _splash_stage(app, splash, "Loading game engine\u2026")
    game = None
    try:
        # Create a real GameManager instance (UI-agnostic, no Tkinter needed)
        # GameManager holds all game state and logic; native_ui calls it directly.
        from game_manager import GameManager
        game = GameManager()
        print(f"GameManager created for native UI ({len(game.league.teams)} teams)")
    except Exception as e:
        # Fail loud: continuing with game=None strands the player on a
        # setup wizard with no teams and no explanation.
        print(f"Game init failed: {e}")
        import traceback
        traceback.print_exc()
        if splash is not None:
            splash.close()      # it would cover the message below
        path = None
        try:
            from crash_report import write_crash_report
            path = write_crash_report(e, context="game init")
        except Exception:
            pass
        try:
            from PySide6.QtWidgets import QApplication, QMessageBox
            _app = QApplication.instance() or QApplication(sys.argv)
            QMessageBox.critical(
                None, "Puck Dynasty could not start",
                "The game engine failed to start, so there is no "
                "career to set up yet. Your saves were not "
                "touched.\n\n"
                + (f"A crash report was saved to:\n{path}\n\n"
                   "Please attach it to your beta report, noting "
                   "it happened on launch before the setup wizard."
                   if path else
                   "No crash report could be written. Please "
                   "report this, noting that it happened on "
                   "launch before the setup wizard."))
        except Exception:
            pass
        sys.exit(1)
    _splash_stage(app, splash, "Building the front office\u2026")
    try:
        run_fn = _import_run()
    except ImportError as e:
        print("=" * 70)
        print("ERROR: PySide6 is required to run the native UI but is "
              "not installed.")
        print("Install the native dependencies with:")
        print("    pip install -r requirements.txt")
        print(f"(ImportError: {e})")
        print("=" * 70)
        sys.exit(1)
    try:  # background update check; never blocks launch
        from native_ui.update_dialog import schedule_update_check
        schedule_update_check(app)
    except Exception:
        pass
    sys.exit(run_fn(game=game, app=app, splash=splash))


if __name__ == "__main__":
    main()
