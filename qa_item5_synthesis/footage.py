"""Item 5 footage: operate Scout Synthesis on a real career -- setup,
sim ~2 months (beats file reports, monthly cross-check fires), open
Scouting > Synthesis, cross-check through the real button, filter
split rooms / leans, read reliability. Screenshots go to $QA_OUT or the temp folder.
Run offscreen with pdvenv python."""
import os, sys
from types import SimpleNamespace as NS
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import qa_common  # noqa: E402
qa_common.private_user_data()
OUT = qa_common.out_dir("item5")
CYCLE = os.environ.get("CYCLE", "cycle1")
from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
from native_ui.theme import theme_qss
try: app.setStyleSheet(theme_qss())
except Exception as e: print("theme", e)
from game_manager import GameManager
import scout_synthesis as ss

game = GameManager()
game._headless_sim = True
# Real new-career flow (setup.py _do_new_career): database generation
# (staff included) -> set_user_team -> setup_new_game. Bare
# setup_new_game alone is a staff-less league -- cycle1 proved it.
import new_game_config as _ngs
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
      "scouts", len(ss._scouts(user)),
      "pool", len(game.league.draft_prospects))
qa_common.answer_blockers(game)
qa_common.advance_days(game, 62)
state = ss.ensure_synthesis(user)
rows = ss.consensus_board(user, list(game.league.draft_prospects))
print("after sim", game.current_date,
      "reports", len(getattr(user, "scouting_reports", {}) or {}),
      "opinion players", len(state["opinions"]),
      "summary", ss.board_summary(rows))
print("top board", [(r["board_rank"], r["player_name"], r["public_grade"],
                     r["synthesis_grade"], r["lean_rungs"],
                     r["n_opinions"], r["spread_rungs"], r["split"])
                    for r in rows[:6]])
print("reliability", [(r["name"], r["graded"], r["pending"], r["weight"])
                      for r in ss.reliability_rows(user)])
print("fog audit", ss.audit_payload(rows))

from native_ui.screens.scouting import ScoutingScreen
mw = NS(refresh=lambda: None, show_screen=lambda n: None,
        show_player=lambda p: print("open player", p.full_name))
screen = ScoutingScreen(game, mw)
screen.resize(1600, 950); screen.show(); app.processEvents()
screen.refresh(); app.processEvents()
tab = screen._synthesis_tab
screen.tabs.setCurrentWidget(tab); app.processEvents()

def shot(name):
    app.processEvents()
    screen.grab().save(os.path.join(OUT, f"{CYCLE}_{name}.png"))
    print("shot", name)

shot("synthesis_board")
# Operate: cross-check through the real button.
tab._cross_btn.click(); app.processEvents()
print("cross-check result:", tab._result.text())
print("strip:", tab._strip.text())
shot("synthesis_crosschecked")
# Filter: split rooms, then our leans.
tab._filter.setCurrentText("Split rooms"); app.processEvents()
print("split rows shown", tab._board.rowCount())
shot("synthesis_splits")
tab._filter.setCurrentText("Our leans"); app.processEvents()
print("lean rows shown", tab._board.rowCount(),
      [(tab._board.item(i,1).text(), tab._board.item(i,5).text())
       for i in range(min(5, tab._board.rowCount()))])
shot("synthesis_leans")
tab._filter.setCurrentText("All board"); app.processEvents()
# Double-click top row opens the player (mw prints).
tab._board.cellDoubleClicked.emit(0, 1); app.processEvents()
# Reliability grading visual: age the tracked players 4 years in this
# footage career only (GP as accrued) and grade matured snapshots --
# proves MAE/bias/weight columns render with graded data. Unit tests
# prove the grading math; a real career grades these in 2029+.
season = int(getattr(game.league, "season_year", 2026) or 2026)
everyone = {}
for t in game.league.teams:
    for attr in ("roster", "ahl_roster", "prospects"):
        for pl in getattr(t, attr, None) or []:
            everyone.setdefault(str(getattr(pl, "id", "") or ""), pl)
for pl in game.league.draft_prospects:
    everyone.setdefault(str(getattr(pl, "id", "") or ""), pl)
    pl.age = int(getattr(pl, "age", 18) or 18) + 4
res = ss.grade_outcomes(user, everyone, season=season + 4,
                        date_str="footage-maturity-check")
print("SYNTHETIC maturity check (prospects aged 4 years in place)", res,
      [(r["name"], r["graded"], r["mae"], r["bias"], r["weight"])
       for r in ss.reliability_rows(user)])
tab.refresh(); app.processEvents()
shot("synthesis_reliability_graded_SYNTHETIC_aging")
check = qa_common.check
check("scouts filed opinions", len(state["opinions"]) > 0)
check("the board lists prospects", len(rows) > 0)
check("no hidden value in the payload", not ss.audit_payload(rows),
      str(ss.audit_payload(rows)))
check("aged prospects are graded", any(
    r["graded"] for r in ss.reliability_rows(user)))
qa_common.finish()
