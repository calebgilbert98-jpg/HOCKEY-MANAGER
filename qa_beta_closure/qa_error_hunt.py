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
import re, pathlib
targets = set()
root = pathlib.Path(__file__).resolve().parent.parent
for p in (root / "native_ui").rglob("*.py"):
    targets |= set(re.findall(r'(?:show_screen|navigate_to)\("([a-z_]+)"\)',
                              p.read_text(errors="ignore")))
print("ROUTE targets not registered:", sorted(targets - registered))
print("REGISTERED never targeted by literal:", sorted(registered - targets))

dead = collections.defaultdict(list)
refresh_fail = []
# Redirect-by-design aliases: no screen of their own, must land
# on the target tab screen (records->stats, team_analytics->
# analytics P7 twin merge).
_ALIAS = {"records": "stats", "team_analytics": "analytics"}
for name in sorted(w._screen_classes.keys()):
    w.show_screen(name); app.processEvents()
    if name in _ALIAS:
        if w.stack.currentWidget() is not w._screens.get(_ALIAS[name]):
            refresh_fail.append((name, "alias did not land on "
                                + _ALIAS[name]))
        continue
    scroll = w._screens.get(name)
    if scroll is None:
        refresh_fail.append((name, "not created"))
        continue
    inner = scroll.widget() if hasattr(scroll, "widget") else scroll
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
                txt = btn.text().strip()
                if txt:
                    dead[name].append(txt[:60])
        except Exception:
            pass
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
