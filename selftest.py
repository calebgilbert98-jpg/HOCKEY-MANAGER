"""--selftest: prove a built install actually launches and plays.

Lane K item 4 (Claude sol. 4, verified against code): the bundle
check confirms files exist, not that the program runs. CI runs the
built exe with --selftest after bundle validation; exit 0 = pass.

Checks, in order, each logged as SELFTEST ok/FAIL <name>:
1. version + build stamp readable (bug reports name the build);
2. user-data paths: when frozen, saves/settings/logs are NOT inside
   the install folder (the career-deletion bug class);
3. engine boot + small wizard-equivalent career generation;
4. three caretaker sim days advance the date;
5. save, then reload into a fresh manager, date/teams match;
6. main window constructs offscreen (frozen build: Qt missing is a
   FAIL; dev tree without PySide6: logged SKIP).

Everything runs against a throwaway PD_USER_DATA temp dir -- a
player's real careers/settings are never touched. The windowed exe
prints nothing, so results also land in
<user_data>/logs/selftest.log (real user data dir, resolved before
the temp override) for CI/testers to attach.
"""
import os
import sys
import shutil
import tempfile
import traceback


def _real_log_path():
    try:
        import user_paths
        return os.path.join(user_paths.logs_dir(), "selftest.log")
    except Exception:
        return os.path.join(tempfile.gettempdir(),
                            "puckdynasty-selftest.log")


def run_selftest():
    """The checks, on throwaway user data that is gone afterwards."""
    before, scratch = os.environ.get("PD_USER_DATA"), []
    try:
        return _run_checks(scratch)
    finally:
        if before is None:
            os.environ.pop("PD_USER_DATA", None)
        else:
            os.environ["PD_USER_DATA"] = before
        for folder in scratch:
            shutil.rmtree(folder, ignore_errors=True)


def _run_checks(scratch):
    lines = []
    failures = []

    def check(name, fn):
        try:
            detail = fn() or ""
            lines.append(f"SELFTEST ok {name} {detail}".rstrip())
            return True
        except Exception as e:
            failures.append(name)
            lines.append(f"SELFTEST FAIL {name}: "
                         f"{type(e).__name__}: {e}")
            lines.append(traceback.format_exc())
            return False

    log_path = _real_log_path()
    # Throwaway user data for everything below.
    tmp = tempfile.mkdtemp(prefix="pd-selftest-")
    scratch.append(tmp)
    os.environ["PD_USER_DATA"] = tmp

    import user_paths
    from native_ui import updater

    def _version():
        v = updater.current_version()
        assert updater.parse_version(v) != (0, 0, 0), \
            f"unreadable version {v!r}"
        build = updater.current_build()
        return f"version={v} build={build.get('commit', 'unknown')}"
    check("version-build", _version)

    def _paths():
        saves = os.path.realpath(user_paths.saves_dir())
        assert saves == os.path.realpath(
            os.path.join(tmp, "saves")), saves
        if getattr(sys, "frozen", False):
            # With the temp override removed, frozen paths must sit
            # outside the install tree.
            saved = os.environ.pop("PD_USER_DATA")
            try:
                real_saves = os.path.realpath(user_paths.saves_dir())
                install = os.path.realpath(user_paths.install_dir())
                assert not real_saves.startswith(
                    install + os.sep), \
                    f"saves inside install: {real_saves}"
                return f"saves={real_saves}"
            finally:
                os.environ["PD_USER_DATA"] = saved
        return f"saves={saves} (dev)"
    check("user-data-paths", _paths)

    state = {}

    def _career():
        from game_manager import GameManager
        import new_game_config as ngs
        game = GameManager()
        wiz = ngs.make_config(
            mode="custom", database_size="small", leagues=["NHL"],
            sim_detail={"NHL": "quick"}, user_league="NHL")
        game.apply_startup_settings({
            "database_size": "Small", "fantasy_draft": False,
            "user_team": wiz["user_team"],
            "user_league": wiz["user_league"],
            "gm_name": "Selftest", "fog_of_war": True,
            "sim_detail": {"NHL": "quick"},
            "database_config": ngs.build_database_config(wiz)})
        assert len(game.league.teams) >= 30, len(game.league.teams)
        state["game"] = game
        return f"teams={len(game.league.teams)} date={game.current_date}"
    if check("career-generation", _career):
        def _sim():
            game = state["game"]
            game._headless_sim = True
            game._wizard_caretaker = True
            start = game.current_date
            for _ in range(3):
                game.simulate_day()
            assert game.current_date > start, \
                f"date stuck at {game.current_date} " \
                f"(blockers: {game.get_continue_state()[1]})"
            return f"{start} -> {game.current_date}"
        check("sim-days", _sim)

        def _save_load():
            from game_manager import GameManager
            game = state["game"]
            assert game.save_manager.save_game("selftest.hm")
            path = os.path.join(game.save_manager.save_directory,
                                "selftest.hm")
            assert os.path.isfile(path)
            fresh = GameManager()
            assert fresh.save_manager.load_game(path, quiet=True)
            assert fresh.current_date == game.current_date, \
                (fresh.current_date, game.current_date)
            assert len(fresh.league.teams) == len(game.league.teams)
            state["fresh"] = fresh
            return f"reloaded date={fresh.current_date}"
        check("save-reload", _save_load)

    def _window():
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:
            if getattr(sys, "frozen", False):
                raise
            return "SKIP (no PySide6 in dev tree)"
        app = QApplication.instance() or QApplication([])
        from native_ui.main_window import MainWindow
        win = MainWindow(game=state.get("fresh") or state.get("game"))
        win.show()
        app.processEvents()
        title = win.windowTitle()
        win.close()
        app.processEvents()
        return f"title={title!r}"
    check("main-window", _window)

    result = "PASS" if not failures else \
        f"FAIL ({', '.join(failures)})"
    lines.append(f"SELFTEST RESULT {result}")
    text = "\n".join(lines) + "\n"
    try:
        print(text, end="")
    except Exception:
        pass
    try:
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        with open(log_path, "w", encoding="utf-8") as f:
            f.write(text)
    except OSError:
        pass
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(run_selftest())
