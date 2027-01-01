"""Item 8 footage: real career -> bulk/full commentary reports in
Tactics > Post-Game Why, then a watched game on the Watch screen
(rink + ticker, Text feed at 4x, sim-to-end) and the recorded
result's commentary block.  Screenshots go to $QA_OUT or the temp folder.
Run offscreen with pdvenv python."""
import collections
import os
import sys
import time
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import qa_common  # noqa: E402
qa_common.private_user_data()
OUT = qa_common.out_dir("item8")
CYCLE = os.environ.get("CYCLE", "cycle1")

from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
from native_ui.theme import theme_qss
try:
    app.setStyleSheet(theme_qss())
except Exception as e:
    print("theme", e)

from game_manager import GameManager
import commentary_micro_events as cme
import new_game_config as _ngs

print("coverage", cme.coverage_report())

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
with_comm = [r for r in mine
             if ((r.get("tactical_report") or {}).get("commentary")
                 or {}).get("available")]
print("after sim", game.current_date, "user games", len(mine),
      "with commentary report", len(with_comm),
      "generators", sorted({(r.get("tactical_report") or {}).get(
          "generator") for r in mine}))
bulk = [r for r in game.game_results
        if (r.get("tactical_report") or {}).get("generator") == "bulk"
        and ((r.get("tactical_report") or {}).get("commentary")
             or {}).get("available")]
print("bulk commentary reports", len(bulk))
if bulk:
    comm = bulk[-1]["tactical_report"]["commentary"]
    print("bulk sample", bulk[-1]["tactical_report"]["headline"],
          "lines", comm["total_lines"], "cats", comm["by_category"])
    for h in comm["highlights"]:
        print(" BULK HL", h["period"], h["priority"], h["text"])
if with_comm:
    comm = with_comm[-1]["tactical_report"]["commentary"]
    print("latest user", with_comm[-1]["tactical_report"]["headline"],
          with_comm[-1]["tactical_report"]["generator"],
          "lines", comm["total_lines"], "cats", comm["by_category"])
    for h in comm["highlights"]:
        print(" HL", h["period"], h["priority"], h["text"])

mw = NS(refresh=lambda: None, show_screen=lambda n: None,
        show_player=lambda p: None, add_news=lambda t: None)

# --- Post-Game Why commentary box -------------------------------------
from native_ui.screens.tactics import TacticsScreen
screen = TacticsScreen(game, mw)
screen.resize(1600, 1100)
screen.show()
app.processEvents()
screen.refresh()
app.processEvents()
screen._tabs.setCurrentIndex(screen._tab_keys.index("why"))
app.processEvents()


def shot(widget, name):
    app.processEvents()
    widget.grab().save(os.path.join(OUT, f"{CYCLE}_{name}.png"))
    print("shot", name)


shot(screen, "why_commentary")
tab = screen._why_tab
if tab._picker.count() > 2:
    tab._picker.setCurrentIndex(2)
    app.processEvents()
    print("picked older:", tab._headline.text())
    shot(screen, "why_commentary_older")
    tab._picker.setCurrentIndex(0)
    app.processEvents()
screen.hide()

# --- Watched game: live feed ------------------------------------------
from native_ui.screens.watch import WatchScreen
watch = WatchScreen(game, mw)
watch.resize(1600, 1000)
watch.show()
app.processEvents()
watch.refresh()
app.processEvents()
watch._btn_start.click()
app.processEvents()
print("watch status:", watch._status.text())
# 4x through the real speed combo.
for i in range(watch._speed_box.count()):
    if watch._speed_box.itemData(i) == 4.0:
        watch._speed_box.setCurrentIndex(i)
        break
print("speed", watch._speed)


def pump_wall(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.02)


pump_wall(25)
print("present_t", round(watch._present_t, 1),
      "released texts", len(watch._released_texts),
      "ticker:", watch._ticker.text())
shot(watch, "watch_live")
watch._tabs.setCurrentIndex(1)  # Text feed
app.processEvents()
shot(watch, "watch_text_feed")
texts = list(watch._released_texts)
print("feed lines", len(texts), "unique", len(set(texts)))
for line in texts[-18:]:
    print(" FEED", line)
released = [e for e in watch._ledger.events]
cats = collections.Counter(e.get("commentary_category")
                           for e in released)
print("released categories", dict(cats))
print("enriched released",
      sum(1 for e in released if e.get("commentary")), "/", len(released))

# Sim to end through the real button, then final feed + record.
watch._btn_simend.click()
end = time.monotonic() + 240
while time.monotonic() < end and not watch._finished:
    app.processEvents()
    time.sleep(0.02)
pump_wall(2)
print("finished", watch._finished, "ticker:", watch._ticker.text(),
      "status:", watch._status.text())
shot(watch, "watch_final_text")
watch._tabs.setCurrentIndex(0)
app.processEvents()
shot(watch, "watch_final_visual")
texts = list(watch._released_texts)
print("final feed lines", len(texts), "unique", len(set(texts)))
for line in texts[-12:]:
    print(" FINAL FEED", line)
last = game.game_results[-1] if game.game_results else {}
rep = last.get("tactical_report") or {}
comm = rep.get("commentary") or {}
print("recorded", rep.get("headline"), rep.get("generator"),
      "commentary lines", comm.get("total_lines"),
      "available", comm.get("available"))
for h in comm.get("highlights") or []:
    print(" REC HL", h["period"], h["priority"], h["text"])
check = qa_common.check
check("the season wrote commentary", len(with_comm) > 0)
check("the watched game finished", watch._finished)
check("the feed has lines that differ",
      len(texts) > 20 and len(set(texts)) > len(texts) * 0.5,
      f"{len(set(texts))} of {len(texts)}")
check("the watched game was recorded with commentary",
      bool(comm.get("available")), str(rep.get("headline")))
qa_common.finish()
