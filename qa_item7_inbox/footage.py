"""Item 7 footage: real career -> workflow inbox operating.

Sim days for real mail, then decision mail through the real
send_email_to_user path (central deadline stamping), aged to due /
due-soon, duplicates, urgent FYI. Operates: workflow list, blocker
reader + name link, Continue state, custom view save + columns,
persistence across a fresh screen instance, FYI view.
Screenshots beside this file. Run offscreen with pdvenv python;
XDG_CONFIG_HOME pointed at a scratch dir so QSettings is isolated.
"""
import os, sys
from datetime import timedelta
from types import SimpleNamespace as NS
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
OUT = os.path.dirname(os.path.abspath(__file__))
CYCLE = os.environ.get("CYCLE", "cycle1")
os.environ["XDG_CONFIG_HOME"] = os.path.join(OUT, "config")
from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
from native_ui.theme import theme_qss
try: app.setStyleSheet(theme_qss())
except Exception as e: print("theme", e)
from game_manager import GameManager
from game_classes import EmailMessage
import workflow_inbox as wi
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
for _ in range(20):
    game.simulate_day()
game._headless_sim = False
today = game.current_date
print("user", user.team_name, "date", today,
      "real mail", len(user.inbox.messages))

star = user.roster[0]
opp = next(t for t in game.league.teams if t is not user)
print("star", star.full_name, "opp", opp.team_name)

# Due-today trade decision (+ a regenerated duplicate copy), sent via
# the real path then aged so its 14d window ends today.
def send(**kw):
    m = EmailMessage(**kw)
    game.send_email_to_user(m)
    return m

due = send(sender=opp.team_name, sender_type="System", category="Trade",
           subject=f"Trade offer from {opp.team_name}: {star.full_name} in the deal",
           content=(f"{opp.team_name} have put an offer on the table "
                    f"involving {star.full_name} of the "
                    f"{user.team_name}. Accept, decline, or counter "
                    "before the window closes."),
           is_urgent=True, requires_response=True,
           action_type="trade_offer",
           action_data={"negotiation_id": "qa-neg-1",
                        "player_id": getattr(star, "id", None)})
due.game_date_sent = today - timedelta(days=14)
due.response_deadline = today
dup = send(sender=opp.team_name, sender_type="System", category="Trade",
           subject=f"Trade offer from {opp.team_name}: {star.full_name} in the deal",
           content="Regenerated copy of the same offer.",
           is_urgent=True, requires_response=True,
           action_type="trade_offer",
           action_data={"negotiation_id": "qa-neg-1",
                        "player_id": getattr(star, "id", None)})
dup.game_date_sent = today - timedelta(days=14)
dup.response_deadline = today

soon = send(sender="League Office", sender_type="System",
            category="Contracts",
            subject=f"Offer sheet: {star.full_name} — match or take picks?",
            content=(f"{opp.team_name} signed {star.full_name} to an "
                     "offer sheet. Match it or take the compensation."),
            is_urgent=True, is_important=True, requires_response=True,
            action_type="offer_sheet_match",
            action_data={"player_id": getattr(star, "id", None),
                         "offering_team_name": opp.team_name,
                         "match_deadline": (today + timedelta(days=2)).isoformat()})
fyi = send(sender="League Office", sender_type="System",
           category="League", subject="League memo: schedule reminder",
           content="FYI only. Urgent-flagged, but no decision is asked.",
           is_urgent=True, is_important=True, priority=4)

print("stamped soon deadline", soon.response_deadline,
      "fyi deadline", fyi.response_deadline)
tc = wi.tier_counts(user.inbox.messages, today)
print("tier counts", tc)
label, blockers = game.get_continue_state()
inbox_blockers = [b for b in blockers
                  if str(b.get("id", "")).startswith("inbox_decision")]
print("continue", label, "inbox blockers", len(inbox_blockers),
      [b["title"] for b in inbox_blockers])

opened = []
mw = NS(refresh=lambda: None, show_screen=lambda n: opened.append(("screen", n)),
        show_player=lambda p: opened.append(("player", p.full_name)),
        open_team=lambda n: opened.append(("team", n)),
        add_news=lambda t: None)
from native_ui.screens.inbox import InboxScreen
screen = InboxScreen(game, mw)
screen.resize(1600, 950); screen.show(); app.processEvents()
screen.refresh(); app.processEvents()

def shot(name):
    app.processEvents()
    screen.grab().save(os.path.join(OUT, f"{CYCLE}_{name}.png"))
    print("shot", name, "| summary:", screen._workflow_summary.text(),
          "| count:", screen._count_lbl.text())

shot("workflow")
# Operate: open the blocker row (first row after workflow sort).
item = screen._list.item(0)
print("first row id matches due/dup:",
      item.data(0x0100) in (str(due.id), str(dup.id)))
screen._on_row_clicked(item); app.processEvents()
print("reader deadline:", screen._r_deadline.text())
print("reader links:", screen._r_links.text()[:160])
shot("blocker_reader")
# Click a name link through the real handler.
screen._on_link_activated(f"player:{getattr(star, 'id', '')}")
screen._on_link_activated(f"team:{opp.team_name}")
print("link navigation:", opened)

# Custom view: decisions filter + search + trimmed columns, saved.
screen._pill_buttons["decision"].click(); app.processEvents()
screen._toggle_column("category", True)
screen._toggle_column("flags", False)
import native_ui.screens.inbox as inbox_mod
_orig = inbox_mod.QInputDialog.getText
inbox_mod.QInputDialog.getText = staticmethod(
    lambda *a, **k: ("QA due decisions", True))
screen._on_save_view()
inbox_mod.QInputDialog.getText = _orig
print("saved views:", [v["name"] for v in screen._saved_views],
      "columns:", screen._columns)
shot("custom_view")

# Persistence: fresh screen instance sees the saved view + columns.
screen2 = InboxScreen(game, mw)
print("fresh instance views:",
      [screen2._view_combo.itemText(i)
       for i in range(screen2._view_combo.count())])
print("fresh instance view/columns:", screen2._view_name, screen2._columns)

# FYI view: urgent FYI visible, no deadline, never a blocker.
screen._pill_buttons["fyi"].click(); app.processEvents()
shot("fyi")
# Decide the blocker -> Continue no longer stopped by inbox.
due.action_done = True; dup.action_done = True
label2, blockers2 = game.get_continue_state()
print("after deciding, inbox blockers:",
      len([b for b in blockers2
           if str(b.get("id", "")).startswith("inbox_decision")]),
      "continue label:", label2)
screen.refresh(); app.processEvents()
shot("after_decide")
print("done", CYCLE)
