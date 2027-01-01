"""Item 4 footage: operate Club Finances on a real career -- setup a
small-market club (board bind visible), sim into December, open
Finances > Club Finances, gouge prices, apply, sim, re-price fair.
Screenshots go to $QA_OUT or the temp folder. Run offscreen with pdvenv python."""
import os, sys
from types import SimpleNamespace as NS
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import qa_common  # noqa: E402
qa_common.private_user_data()
OUT = qa_common.out_dir("item4")
CYCLE = os.environ.get("CYCLE", "cycle1")
from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
from native_ui.theme import theme_qss
try: app.setStyleSheet(theme_qss())
except Exception as e: print("theme", e)
from game_manager import GameManager
import club_finances as cf

game = GameManager()
game._headless_sim = True
game.set_user_team("Winnipeg Jets")
game.setup_new_game()
user = game.user_team
print("user", user.team_name, "date", game.current_date,
      "board budget", user.player_budget, "committed",
      user.organizational_cash(), "room", cf.board_room(user),
      "price", user.club_finances["ticket_price"],
      "fair", round(cf.fair_ticket_price(user), 2),
      "sponsor", user.club_finances["sponsorship"])
# Captaincy blocker: assign as the user would.
qa_common.answer_blockers(game)
qa_common.advance_days(game, 48)
s = cf.season_summary(user)
print("after sim", game.current_date, "home games", s["home_games"],
      "avg att", s["avg_attendance"], "revenue", s["revenue_total"],
      "profit", s["profit"], "cash", s["cash"],
      "months", user.club_finances["months_accrued"])
ai = [t for t in game.league.teams if t.league_name == "National Hockey League" and t is not user]
print("staff", len(user.staff), user.staff_payroll(), [(s.role, s.salary) for s in user.staff[:5]])
print("AI clubs with gates", sum(1 for t in ai if t.club_finances["ledger"]["home_games"] > 0),
      "AI prices", [(t.team_name, t.club_finances["ticket_price"]) for t in ai[:4]])

from native_ui.screens.finances import FinancesScreen
mw = NS(refresh=lambda: None, show_screen=lambda n: None,
        show_player=lambda p: None)
screen = FinancesScreen(game, mw)
screen.resize(1500, 950); screen.show(); app.processEvents()
screen.refresh(); app.processEvents()

def shot(name):
    app.processEvents()
    screen.grab().save(os.path.join(OUT, f"{CYCLE}_{name}.png"))
    print("shot", name)

shot("finances_club")
tab = screen._club_fin_tab
# Gouge: +60% tickets, concessions 1.4x, apply through the real button.
tab._price_spin.setValue(round(cf.fair_ticket_price(user) * 1.6, 2))
tab._conc_spin.setValue(1.40)
app.processEvents(); shot("pricing_gouge_preview")
tab._apply_btn.click(); app.processEvents()
gouged = user.club_finances["ticket_price"]
fair = cf.fair_ticket_price(user)
before_att = s["avg_attendance"]
print("after gouge price", user.club_finances["ticket_price"],
      "sentiment", getattr(user, "fan_sentiment", None),
      "result", tab._price_result.text())
shot("pricing_gouge_applied")
qa_common.advance_days(game, 14)
screen.refresh(); app.processEvents()
s = cf.season_summary(user)
print("gouge month", game.current_date, "avg att", s["avg_attendance"],
      "last gate", user.club_finances["last_gate"])
gouge_att = s["avg_attendance"]
shot("after_gouge_month")
# Back to fair pricing.
tab._price_spin.setValue(round(cf.fair_ticket_price(user), 2))
tab._conc_spin.setValue(1.0)
tab._apply_btn.click(); app.processEvents()
print("fair again", user.club_finances["ticket_price"],
      tab._price_result.text())
shot("pricing_fair_applied")
# League table scroll position: grab tab bottom via scroll bar.
from PySide6.QtWidgets import QScrollArea
area = tab.findChild(QScrollArea)
if area:
    area.verticalScrollBar().setValue(area.verticalScrollBar().maximum())
    app.processEvents(); shot("league_table")
check = qa_common.check
check("the club played home games", s["home_games"] > 0)
check("the high price was applied", abs(gouged - fair * 1.6) < 1.0,
      f"{gouged} vs fair {fair:.2f}")
check("gouging costs attendance", gouge_att < before_att,
      f"{before_att} -> {gouge_att}")
check("other clubs earn gates too", any(
    t.club_finances["ledger"]["home_games"] > 0 for t in ai))
qa_common.finish()
