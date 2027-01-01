"""What the QA scripts share: a private user-data folder, an output
folder outside the repo, a tally of checks, and the steps every new
career needs before it can move on. Not part of the game.
"""
import atexit
import os
import shutil
import sys
import tempfile

# Screens that open another one on purpose.
SCREEN_ALIASES = {"records": "stats", "team_analytics": "analytics"}

passed, failed = [], []


def private_user_data():
    """Settings, saves and window state of this run only."""
    folder = tempfile.mkdtemp(prefix="pd-qa-")
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    os.environ["PD_USER_DATA"] = folder
    os.environ["XDG_CONFIG_HOME"] = os.path.join(folder, "config")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("PUCK_DYNASTY_NO_MODAL", "1")
    return folder


def out_dir(name):
    """Where pictures go: $QA_OUT/<name>, or a folder in the temp dir."""
    base = os.environ.get("QA_OUT") or os.path.join(
        tempfile.gettempdir(), "puck-dynasty-qa")
    folder = os.path.join(base, name)
    os.makedirs(folder, exist_ok=True)
    print("pictures in", folder)
    return folder


def check(name, ok, detail=""):
    (passed if ok else failed).append(name)
    print(f"{'PASS' if ok else 'FAIL'}: {name}"
          + (f" -- {detail}" if detail and not ok else ""))
    return bool(ok)


def finish():
    print(f"\n{len(passed)}/{len(passed) + len(failed)} PASS"
          + (f"; FAIL: {failed}" if failed else ""))
    sys.exit(1 if failed or not passed else 0)


def answer_blockers(game):
    """Settle what Continue asks for, with the game's own auto choices.
    Returns what could not be settled."""
    for _ in range(10):
        _label, blockers = game.get_continue_state()
        todo = [b for b in blockers if b.get("auto_action")]
        if not todo:
            return blockers
        for b in todo:
            b["auto_action"][1]()
    return game.get_continue_state()[1]


def advance_days(game, days=1):
    """Play days through the real day loop; returns how many passed."""
    start = game.current_date
    for _ in range(days):
        answer_blockers(game)
        game.simulate_day()
    return (game.current_date - start).days


def walk_screens(window, app, visit=None):
    """Open every screen. Returns the ones that did not come up.
    ``visit(name, screen)`` runs on each screen that has its own."""
    bad = []
    for name in sorted(window._screen_classes):
        target = SCREEN_ALIASES.get(name, name)
        try:
            window.show_screen(name)
            app.processEvents()
            page = window._screens.get(target)
            if page is None or window.stack.currentWidget() is not page:
                bad.append((name, f"did not open {target}"))
            elif visit is not None and target == name:
                visit(name, page.widget() if hasattr(page, "widget")
                      else page)
        except Exception as exc:
            bad.append((name, f"{type(exc).__name__}: {exc}"))
    return bad
