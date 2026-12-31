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

# Ensure repo root is on the path and is the working directory
# (settings.json/saves/logs are app-relative; double-clicking from
# elsewhere must not scatter them).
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
except Exception:
    pass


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
    """Tell the player a crash report exists.

    The packaged exe is windowed (console=False), so print() is
    invisible there -- without this the game just vanishes and the
    tester never finds logs/crash_*.txt to attach. Best-effort: only
    when a QApplication already exists (never create one here).
    """
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox
        if QApplication.instance() is None:
            return
        box = QMessageBox(None)
        box.setIcon(QMessageBox.Critical)
        box.setWindowTitle("Puck Dynasty crashed")
        box.setText(
            "Something went wrong and Puck Dynasty has to close.\n\n"
            + (f"A crash report was saved to:\n{path}\n\n"
               "Please attach that file to your beta report, with a "
               "note on what you clicked just before it died."
               if path else
               "No crash report could be written. Please note what "
               "you clicked just before it died in your beta report."))
        export_btn = box.addButton(
            "Export report bundle", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Close)
        box.exec()
        if box.clickedButton() is export_btn:
            try:
                from crash_report import export_report_bundle
                bundle = export_report_bundle()
                QMessageBox.information(
                    None, "Report bundle",
                    f"Saved to:\n{bundle}\n\nAttach that zip to "
                    "your beta report." if bundle else
                    "Bundle export failed; attach the crash report "
                    "file instead.")
            except Exception:
                pass
    except Exception:
        pass


try:
    from crash_report import install_crash_hooks as _install_crash2
    _install_crash2(on_crash=_show_crash_dialog)
except Exception:
    pass


def _import_run():
    from native_ui.main_window import run
    return run




def _make_splash(app):
    """Splash shown BEFORE the engine/window build (beta11 lane J).

    Launch used to construct GameManager + MainWindow with no window
    at all -- ~10s of black screen on the tester rig. Now the first
    thing on screen is this splash with a live stage line; main()
    updates it between phases and run() closes it once the real
    window is up."""
    try:
        from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, \
            QProgressBar
        from PySide6.QtCore import Qt
        w = QWidget()
        w.setWindowTitle("Puck Dynasty")
        from native_ui.app_icon import app_icon, logo_path
        _icon = app_icon()
        if _icon is not None:
            w.setWindowIcon(_icon)
        w.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        w.resize(560, 320)
        w.setStyleSheet("background: #0a0e17; color: #e8edf7;")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(40, 36, 40, 36)
        lay.setSpacing(12)
        lay.addStretch(1)
        try:
            from PySide6.QtGui import QPixmap
            _logo = QLabel()
            _pm = QPixmap(logo_path() or "")
            if not _pm.isNull():
                _logo.setPixmap(_pm.scaled(
                    96, 96, Qt.KeepAspectRatio,
                    Qt.SmoothTransformation))
                _logo.setAlignment(Qt.AlignCenter)
                lay.addWidget(_logo)
        except Exception:
            pass
        title = QLabel("PUCK DYNASTY")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet(
            "font-size: 34px; font-weight: 900; letter-spacing: 3px;")
        lay.addWidget(title)
        sub = QLabel("HOCKEY MANAGER")
        sub.setAlignment(Qt.AlignCenter)
        sub.setStyleSheet(
            "font-size: 12px; font-weight: 700; letter-spacing: 6px;"
            " color: #3B82F6;")
        lay.addWidget(sub)
        stage = QLabel("Starting\u2026")
        stage.setAlignment(Qt.AlignCenter)
        stage.setStyleSheet("font-size: 14px; color: #9aa4b8;")
        lay.addWidget(stage)
        bar = QProgressBar()
        bar.setRange(0, 0)  # indeterminate: animated while we work
        bar.setMinimumHeight(14)
        bar.setStyleSheet(
            "QProgressBar { background: #162032; border: none;"
            " border-radius: 6px; }"
            "QProgressBar::chunk { background: #3B82F6;"
            " border-radius: 6px; }")
        lay.addWidget(bar)
        lay.addStretch(1)
        # Centre on the primary screen.
        try:
            geo = app.primaryScreen().availableGeometry()
            w.move(geo.center().x() - w.width() // 2,
                   geo.center().y() - w.height() // 2)
        except Exception:
            pass
        w.show()
        app.processEvents()
        w._stage_label = stage
        return w
    except Exception as e:
        print(f"[launcher] splash failed (continuing): {e}")
        return None


def _splash_stage(app, splash, text):
    try:
        if splash is not None:
            splash._stage_label.setText(text)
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
                "career to set up yet.\n\n"
                + (f"A crash report was saved to:\n{path}\n\n"
                   "Please attach it to your beta report."
                   if path else
                   "Please report this, noting that it happened on "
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
