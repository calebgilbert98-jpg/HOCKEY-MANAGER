"""Item 6 footage: real career, sim days (bulk/full reports stamp),
open Tactics > Post-Game Why, then a watched spatial game -> report.
Screenshots go to $QA_OUT or the temp folder. Run offscreen with pdvenv python."""
import os, sys
from types import SimpleNamespace as NS
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import qa_common  # noqa: E402
qa_common.private_user_data()
OUT = qa_common.out_dir("item6")
CYCLE = os.environ.get("CYCLE", "cycle1")
from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
from native_ui.theme import theme_qss
try: app.setStyleSheet(theme_qss())
except Exception as e: print("theme", e)
from game_manager import GameManager
import tactical_report as tr
import new_game_config as _ngs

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
print("user", user.team_name, "date", game.current_date)

qa_common.advance_days(game, 45)
mine = [r for r in game.game_results
        if user.team_name in (getattr(r.get("home_team"), "team_name", None),
                              getattr(r.get("away_team"), "team_name", None))]
print("after sim", game.current_date, "user games", len(mine),
      "with report", sum(1 for r in mine if r.get("tactical_report")),
      "generators", sorted({(r.get("tactical_report") or {}).get("generator")
                            for r in mine}))
if mine:
    rep = mine[-1]["tactical_report"]
    print("latest", rep["headline"], rep["generator"],
          "entries", rep["entries"], "xg", rep["shot_quality"]["xg_for"],
          rep["shot_quality"]["xg_against"],
          "matchups", len(rep["matchups"]),
          "losses", len(rep["matchup_losses"]))
    for w in rep["why"]:
        print(" WHY", w["kind"], w["text"], "->", w["adjustment"])
    for lv in rep["levers"]:
        print(" LEVER", lv["category_label"], lv["system_name"],
              "|", lv["effect_text"], "||", lv["cost_text"])

bulk = [r for r in game.game_results
        if (r.get("tactical_report") or {}).get("generator") == "bulk"]
print("bulk reports stamped", len(bulk))
if bulk:
    br = bulk[-1]["tactical_report"]
    print("bulk sample", br["headline"], "entries", br["entries"],
          "xg", br["shot_quality"]["xg_for"],
          br["shot_quality"]["xg_against"],
          "grades", br["shot_quality"]["grade_a_for"],
          br["shot_quality"]["grade_a_against"],
          "matchups", len(br["matchups"]), "unavailable", br["unavailable"])
    for w in br["why"]:
        print(" BULK WHY", w["kind"], w["text"])

from native_ui.screens.tactics import TacticsScreen
mw = NS(refresh=lambda: None, show_screen=lambda n: None,
        show_player=lambda p: None, add_news=lambda t: None)
screen = TacticsScreen(game, mw)
screen.resize(1600, 950); screen.show(); app.processEvents()
screen.refresh(); app.processEvents()
idx = screen._tab_keys.index("why")
screen._tabs.setCurrentIndex(idx); app.processEvents()

def shot(name):
    app.processEvents()
    screen.grab().save(os.path.join(OUT, f"{CYCLE}_{name}.png"))
    print("shot", name)

shot("why_latest")
# Operate: pick an older game through the real combo.
tab = screen._why_tab
if tab._picker.count() > 2:
    tab._picker.setCurrentIndex(2); app.processEvents()
    print("picked older:", tab._headline.text())
    shot("why_older")
    tab._picker.setCurrentIndex(0); app.processEvents()

# A watched game, through the Watch screen's own buttons.
from native_ui.screens.watch import WatchScreen
import time
n_before = len(game.game_results)
watch = WatchScreen(game, mw)
watch.resize(1600, 950); watch.show(); app.processEvents()
watch.refresh(); app.processEvents()
watch._btn_start.click(); app.processEvents()
watch._btn_simend.click()
end = time.monotonic() + 240
while time.monotonic() < end and not watch._finished:
    app.processEvents(); time.sleep(0.02)
new = [r for r in game.game_results[n_before:]
       if (r.get("tactical_report") or {}).get("generator") == "spatial"]
rep = (new[-1]["tactical_report"] if new else {})
for w in rep.get("why") or []:
    print(" SPATIAL WHY", w["kind"], w["text"])
tab.refresh(); app.processEvents()
print("tab now:", tab._headline.text(), "|", tab._strip.text())
shot("why_spatial_watched")
check = qa_common.check
check("every club game has a report",
      mine and all(r.get("tactical_report") for r in mine))
check("the watched game finished", watch._finished)
check("the watched game was recorded with its report", bool(rep.get("why")))
check("the tab shows that game",
      bool(rep) and rep["headline"] in tab._headline.text(),
      f"{rep.get('headline')} / {tab._headline.text()}")
qa_common.finish()
