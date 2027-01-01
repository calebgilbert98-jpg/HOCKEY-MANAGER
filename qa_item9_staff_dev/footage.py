"""Item 9 footage: real career -> staff market tab (unified candidates,
budget line, source labels) -> hire dialog -> hire lands -> development
screen authority ledger. Screenshots go to $QA_OUT or the temp folder.
Run offscreen with pdvenv python."""
import os
import sys
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import qa_common  # noqa: E402
qa_common.private_user_data()
OUT = qa_common.out_dir("item9")
CYCLE = os.environ.get("CYCLE", "cycle1")

from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
from native_ui.theme import theme_qss
try:
    app.setStyleSheet(theme_qss())
except Exception as e:
    print("theme", e)

from game_manager import GameManager
import new_game_config as _ngs
import staff_market as sm
import development_authority as da

game = GameManager()
game._headless_sim = True
_wiz = _ngs.make_config(mode="custom", database_size="default",
                        leagues=["NHL", "AHL"], fog_of_war=True,
                        user_team="Carolina Hurricanes")
game.apply_startup_settings({
    "database_size": "Default", "user_team": "Carolina Hurricanes",
    "rng_seed": 20261229, "fog_of_war": True,
    "database_config": _ngs.build_database_config(_wiz)})
game.set_user_team("Carolina Hurricanes")
game.setup_new_game()
user = game.user_team
print("user", user.team_name, "date", game.current_date,
      "staff payroll", sm.payroll(user), "budget", sm.budget(user))

qa_common.advance_days(game, 60)
print("after sim", game.current_date)
market = sm.candidates(game.league, user,
                       current_date=game.current_date)
from collections import Counter
print("market candidates", len(market),
      Counter(c["source"] for c in market))
print("top candidates", [(c["name"], c["role"], c["source"], c["ask"])
                         for c in market[:5]])
led = [da.ledger_summary(p) for p in user.roster]
print("ledger pos total", round(sum(x["pos"] for x in led), 1),
      "players with points", sum(1 for x in led if x["pos"] > 0))

mw = NS(refresh=lambda: None, show_screen=lambda n: None,
        show_player=lambda p: None, add_news=lambda t: None,
        navigate_to=lambda n: None)


def shot(widget, name):
    app.processEvents()
    widget.grab().save(os.path.join(OUT, f"{CYCLE}_{name}.png"))
    print("shot", name)


# --- Staff market tab ---------------------------------------------------
from native_ui.screens.free_agents import FreeAgentsScreen, _hire_staff
fa = FreeAgentsScreen(game, mw)
fa.resize(1600, 1100)
fa.show()
app.processEvents()
fa.refresh()
app.processEvents()
fa.show_staff_tab()
app.processEvents()
print("staff rows", len(fa._staff_rows),
      "budget line:", getattr(fa, "_staff_budget_line", ""))
print("top staff rows", [(r["name"], r["role"], r["overall"],
                          r.get("source_label")) for r in fa._staff_rows[:5]])
shot(fa, "staff_market")

# Hire the top affordable non-unique candidate through the UI path.
target = None
for r in fa._staff_rows:
    if r["role"] in ("Head Coach", "General Manager"):
        continue
    if sm.can_afford(user, r["ask"]):
        target = r
        break
print("hire target", target["name"], target["role"], target["ask"],
      target.get("source_label"))
res = _hire_staff(game, target["id"], int(target["ask"] * 1.2), 2)
print("hire result", res,
      "error:", getattr(game, "_last_staff_hire_error", ""))
if not any(str(getattr(s, "id", "")) == target["id"] for s in user.staff):
    for r in fa._staff_rows:
        if r["role"] in ("Head Coach", "General Manager"):
            continue
        if not sm.can_afford(user, int(r["ask"] * 1.3)):
            continue
        res = _hire_staff(game, r["id"], int(r["ask"] * 1.3), 2)
        print("retry hire", r["name"], r["role"], res,
              getattr(game, "_last_staff_hire_error", ""))
        if any(str(getattr(s, "id", "")) == r["id"] for s in user.staff):
            target = r
            break
print("on staff now", any(str(getattr(s, "id", "")) == target["id"]
                          for s in user.staff),
      "payroll", sm.payroll(user), "budget", sm.budget(user))
fa.refresh()
app.processEvents()
fa.show_staff_tab()
app.processEvents()
shot(fa, "staff_market_after_hire")
fa.hide()

# --- Development screen authority ledger --------------------------------
from native_ui.screens.development import DevelopmentScreen
dev = DevelopmentScreen(game, mw)
dev.resize(1600, 1100)
dev.show()
app.processEvents()
dev.refresh()
app.processEvents()
# Scroll the authority section into view.
try:
    dev._authority_box.setFocus()
except Exception:
    pass
shot(dev, "development_top")
print("dev status:", dev._status.text())
print("authority rows:", dev._authority_list.count())
# Scroll the authority section into view and shoot the screen.
from PySide6.QtWidgets import QScrollArea
for _sa in dev.findChildren(QScrollArea):
    _sa.ensureWidgetVisible(dev._authority_box)
app.processEvents()
shot(dev, "development_authority")
dev.hide()
check = qa_common.check
check("the staff market has people", len(market) > 0)
check("the hire joined the staff", any(
    str(getattr(s, "id", "")) == target["id"] for s in user.staff))
check("payroll stays in budget", sm.payroll(user) <= sm.budget(user),
      f"{sm.payroll(user)} / {sm.budget(user)}")
check("players earned development points",
      any(x["pos"] > 0 for x in led))
qa_common.finish()
