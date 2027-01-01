"""Item 3 footage: operate the Universe Packs wizard in the real
Setup screen (sample -> validate -> test-sim gate -> start career),
then screenshot the loaded universe's standings + roster.
Run offscreen with the pdvenv python. Screenshots go to $QA_OUT or the temp folder.
"""
import os
import sys
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import qa_common  # noqa: E402
qa_common.private_user_data()
OUT = qa_common.out_dir("item3")
CYCLE = os.environ.get("CYCLE", "cycle1")

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])
from native_ui.theme import theme_qss  # noqa: E402

try:
    app.setStyleSheet(theme_qss())
except Exception as exc:
    print("theme", exc)

from game_manager import GameManager  # noqa: E402
from native_ui.screens.setup import SetupScreen  # noqa: E402

game = GameManager()
game._headless_sim = True
shown = []
mw = NS(refresh=lambda: None, show_screen=lambda name: shown.append(name))
screen = SetupScreen(game, mw)
_w, _h = (int(x) for x in os.environ.get("SIZE", "1500x950").split("x"))
screen.resize(_w, _h)
screen.show()
app.processEvents()


def shot(widget, name):
    app.processEvents()
    widget.grab().save(os.path.join(OUT, f"{CYCLE}_{name}.png"))
    print("shot", name)


# Open the Universe Packs tab.
for i in range(screen._tabs.count()):
    if screen._tabs.tabText(i) == "Universe Packs":
        screen._tabs.setCurrentIndex(i)
app.processEvents()
shot(screen, "wizard_empty")

wiz = screen._universe_wizard
wiz._load_sample()
shot(screen, "wizard_sample")

wiz._run_gate()
print("gate", wiz.gate["ok"], wiz.gate["games"],
      wiz.gate["goals_per_team_game"])
shot(screen, "wizard_gate")

# Generate a different fictional universe in the wizard, gate it too.
wiz._name_edit.setText("Aurora Borealis League")
wiz._teams_spin.setValue(8)
wiz._games_spin.setValue(28)
wiz._seed_spin.setValue(99)
wiz._generate()
print("generated valid", wiz.validation["ok"],
      [t["name"] for t in wiz.pack["teams"]][:3])
shot(screen, "wizard_generated")
wiz._run_gate()
print("generated gate", wiz.gate["ok"], wiz.gate["games"],
      wiz.gate["goals_per_team_game"])

# Back to the sample for the career start (the shipped universe).
wiz._load_sample()
wiz._run_gate()
wiz._team_combo.setCurrentIndex(3)
wiz._gm_edit.setText("Footage GM")
team_name = wiz._team_combo.currentText()
wiz._start()
print("started", team_name, "shown", shown,
      "user_team", game.user_team.team_name,
      "league", game.league.league_name,
      "teams", len(game.league.teams),
      "schedule", len(game.league.schedule),
      "date", game.current_date)
shot(screen, "after_start")

# The loaded universe in real game screens: standings + roster.
from native_ui.screens.standings import StandingsScreen  # noqa: E402
from native_ui.screens.roster import RosterScreen  # noqa: E402

for cls, name in ((StandingsScreen, "standings"), (RosterScreen, "roster")):
    try:
        page = cls(game, mw)
        page.resize(_w, _h)
        page.show()
        if hasattr(page, "refresh"):
            page.refresh()
        shot(page, name)
        page.close()
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print(name, "FAILED", exc)

# Sim into November through the real day loop: the pack league must
qa_common.answer_blockers(game)
qa_common.advance_days(game, 60)
print("after sim date", game.current_date,
      "user GP", game.league.standings[team_name])
try:
    page = StandingsScreen(game, mw)
    page.resize(_w, _h)
    page.show()
    page.refresh()
    shot(page, "standings_after_sim")
    page.close()
except Exception as exc:
    import traceback
    traceback.print_exc()
    print("standings_after_sim FAILED", exc)

# Verify schedule entries exist in October for the user club.
oct_games = [e for e in game.league.schedule
             if isinstance(e, dict) and not e.get("preseason")
             and e["date"].month == 10
             and team_name in (e["home_team"].team_name,
                               e["away_team"].team_name)]
print("user club October games", len(oct_games),
      [str(e["date"]) for e in oct_games[:5]])
check = qa_common.check
check("the pack club plays in October", len(oct_games) > 0)
check("the pack gate passes", wiz.gate["ok"])
check("the career runs on the pack", game.user_team.team_name == team_name)
check("the pack league has results",
      sum(game.league.standings[team_name][k]
          for k in ("W", "L", "OTL")) > 0)
qa_common.finish()
