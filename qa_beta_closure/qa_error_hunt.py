"""Systematic major-error hunt: every screen refresh, dead buttons,
route targets, safe_call failure contexts. PD-28 restore: this is
a gate, not report-only -- refresh failures, dead buttons, or
unregistered route targets exit 1 (it previously exited 0 with
findings, a silent pass in the regression battery). Modal dialogs are
auto-rejected via PUCK_DYNASTY_NO_MODAL in modal.py where honoured;
buttons are NOT clicked here (destructive) -- wiring is checked via
Qt signal receivers instead.
"""
import os, sys, collections
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PUCK_DYNASTY_NO_MODAL", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication, QPushButton
from PySide6.QtCore import SIGNAL
app = QApplication(sys.argv)

from game_manager import GameManager
g = GameManager()
try:
    g.set_user_team("Toronto Maple Leafs")
except Exception:
    g.user_team = g.league.teams[0]
g.setup_new_game()
from native_ui.main_window import MainWindow
w = MainWindow(game=g); w.resize(1280, 800); w.show(); app.processEvents()

registered = set(w._screen_classes.keys()) | {"hub", "player", "team"}
import ast, pathlib
targets = set()
root = pathlib.Path(__file__).resolve().parent.parent
for p in (root / "native_ui").rglob("*.py"):
    for call in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
        if isinstance(call, ast.Call) and call.args \
                and (getattr(call.func, "attr", None)
                     or getattr(call.func, "id", None)) \
                in ("show_screen", "navigate_to") \
                and isinstance(call.args[0], ast.Constant) \
                and isinstance(call.args[0].value, str):
            targets.add(call.args[0].value)
print("ROUTE targets not registered:", sorted(targets - registered))
print("REGISTERED never targeted by literal:", sorted(registered - targets))

dead = collections.defaultdict(list)
refresh_fail = []


def hunt(name, inner):
    try:
        if hasattr(inner, "refresh"):
            inner.refresh(); app.processEvents()
    except Exception as e:
        refresh_fail.append((name, f"{type(e).__name__}: {e}"))
    for btn in inner.findChildren(QPushButton):
        # PD-28: disabled-by-design buttons and checkable pills in
        # a QButtonGroup are wired (group toggles them); neither is
        # a dead button.
        if not btn.isEnabled() or btn.group() is not None:
            continue
        try:
            if btn.receivers(SIGNAL("clicked()")) == 0 and \
               btn.receivers(SIGNAL("clicked(bool)")) == 0 and \
               btn.receivers(SIGNAL("toggled(bool)")) == 0:
                txt = btn.text().strip() or btn.toolTip().strip() \
                    or btn.accessibleName().strip() \
                    or btn.objectName() or "(icon button without a name)"
                dead[name].append(txt[:60])
        except Exception as e:
            refresh_fail.append((name, f"button check: {e}"))


from qa_common import walk_screens
refresh_fail += walk_screens(w, app, hunt)
print("\nREFRESH FAILURES:", refresh_fail or "none")
print("\nDEAD BUTTONS (no clicked/toggled receiver):")
total = 0
for name in sorted(dead):
    uniq = sorted(set(dead[name]))
    total += len(uniq)
    print(f"  {name}: {uniq}")
print(f"  total unique dead labels: {total}")
print("\nMENU actions:", len(getattr(w, "_menu_actions", [])),
      "disabled-with-career:",
      [a.text() for a in w._menu_actions if not a.isEnabled()])

_findings = (len(refresh_fail) + total
             + len(sorted(targets - registered)))
print(f"\nERROR HUNT: {_findings} finding(s)")
sys.exit(1 if _findings else 0)
