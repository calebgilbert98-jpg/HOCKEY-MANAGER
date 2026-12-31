"""Lane C QA: nav history, name actions, modal clamp, trade block,
standings, visualizer defaults/interp, replay checkpoint seek.
Run: QT_QPA_PLATFORM=offscreen python qa_lane_c/qa_lane_c.py
"""
import os, sys, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PUCK_DYNASTY_NO_MODAL", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QVBoxLayout
from PySide6.QtCore import Qt, QPoint
app = QApplication(sys.argv)
PASS, FAIL = [], []
def check(name, cond, extra=""):
    (PASS if cond else FAIL).append(name)
    print(f"{'PASS' if cond else 'FAIL'}: {name}" + (f" -- {extra}" if extra and not cond else ""))

from game_manager import GameManager
g = GameManager()
try:
    g.set_user_team("Toronto Maple Leafs")
except Exception:
    g.user_team = g.league.teams[0]
g.setup_new_game()
from native_ui.main_window import MainWindow
w = MainWindow(game=g); w.resize(1280, 800); w.show(); app.processEvents()

# --- back/forward with context ---
w.show_screen("standings"); app.processEvents()
team_name = g.league.teams[1].team_name
w.open_team(team_name); app.processEvents()
player = g.user_team.roster[0]
w.show_player(player); app.processEvents()
check("history depth", w._nav_pos == 3, str(w._nav_history))
check("go_back to team", w.go_back() and w._nav_history[w._nav_pos][0] == "team")
app.processEvents()
check("go_back to standings", w.go_back() and w._nav_history[w._nav_pos][0] == "standings")
check("go_forward to team", w.go_forward() and w._nav_history[w._nav_pos][0] == "team")
check("back btn enabled", w.topbar.back_btn.isEnabled())
w.show_screen("roster"); app.processEvents()
check("new nav truncates forward", w._nav_pos == len(w._nav_history) - 1
      and not w.topbar.fwd_btn.isEnabled())
check("section map roster=CLUB", w._section_for_screen("roster") == "CLUB")
check("section map trade_block", w._section_for_screen("trade_block") == "TRANSACTIONS")
check("min size lowered", w.minimumWidth() <= 1024)

# --- name resolution (right-click/dblclick engine) ---
nf = w._name_filter
hit = nf.resolve_texts([player.full_name])
check("resolve player exact", hit and hit[0] == "player")
hit = nf.resolve_texts([f"85 OVR  {player.full_name}  ·  C · Age 27"])
check("resolve player substring (trade block row)", hit and hit[0] == "player")
hit = nf.resolve_texts([team_name])
check("resolve team", hit and hit[0] == "team")
check("resolve garbage None", nf.resolve_texts(["— playoff cut line —", "123"]) is None)
hit = nf.resolve_texts(["x"], payloads=[player])
check("resolve payload object", hit and hit[0] == "player")

# --- modal clamp ---
dlg = QDialog(w); dlg.resize(3000, 2000)
lay = QVBoxLayout(dlg); lbl = QLabel("x " * 200); lay.addWidget(lbl)
dlg.show(); app.processEvents()
avail = app.primaryScreen().availableGeometry()
check("dialog clamped to screen", dlg.width() <= avail.width() * 0.92 + 2
      and dlg.height() <= avail.height() * 0.92 + 2, f"{dlg.width()}x{dlg.height()}")
check("long label wraps", lbl.wordWrap())
dlg.close()

# --- trade block ---
w.show_screen("trade_block"); app.processEvents()
tb = w._screens["trade_block"].widget()
check("trade block sort box", hasattr(tb, "_sort_box"))
check("trade block multi-select",
      tb._block_list.selectionMode().name == "ExtendedSelection")
check("trade block lists present", tb._block_list is not None
      and tb._others_list is not None)

# --- standings name-column only ---
w.show_screen("standings"); app.processEvents()
st = w._screens["standings"].widget()
check("standings rows", st._overview_table.rowCount() >= 32,
      str(st._overview_table.rowCount()))
before = w._nav_pos
st._overview_table.cellClicked.emit(0, 3)  # W column: must NOT navigate
app.processEvents()
check("standings non-name click no nav", w._nav_pos == before)
st._overview_table.cellClicked.emit(0, 1)  # Team column navigates
app.processEvents()
check("standings name click navs", w._nav_pos == before + 1
      and w._nav_history[w._nav_pos][0] == "team")

# --- watch clean default + interp ---
w.show_screen("watch"); app.processEvents()
ws = w._screens["watch"].widget()
check("watch strip hidden default", not ws._strip_widget.isVisible())
check("watch speed default 1x", ws._speed == 1.0)
check("watch render timer 16ms", ws._render_timer.interval() == 16)
# synthetic snapshot: tokens numbered, carrier ring, strength pill
meta_player = g.user_team.roster[0]
from native_ui.screens import watch as watch_mod
with watch_mod._watch_lock:
    watch_mod._watch["id_meta"] = {
        str(meta_player.id): {"team": 0, "name": meta_player.full_name,
                              "goalie": False, "jersey": "34"}}
    watch_mod._watch["home_name"] = g.user_team.team_name
    watch_mod._watch["away_name"] = team_name
    watch_mod._watch["home_abbr"] = "TOR"; watch_mod._watch["away_abbr"] = "XXX"
snap = {"positions": {str(meta_player.id): (50.0, 42.5)},
        "on_ice_home": [meta_player.id], "on_ice_away": [999001, 999002],
        "possession_player": meta_player.id, "puck": (52.0, 42.5)}
ws._render_skate(snap); app.processEvents()
tok = ws._dots.get(str(meta_player.id))
check("token created", tok is not None)
check("token has number label", tok is not None and len(tok.childItems()) >= 1)
check("carrier ring exists", ws._carrier_ring is not None)
# PD-28 restore: puck outline is the gold token now (was white).
from native_ui.theme import TOKENS as _TOKENS
check("puck outline", ws._puck_item is not None
      and ws._puck_item.pen().color().name() == _TOKENS["gold"].lower())
# interp moves token toward target without teleporting in one tick
# PD-28 restore: _interp_tick early-returns unless watching with a
# presentation clock; raw-skate fallback eases when no physics.
ws._watching = True; ws._finished = False; ws._physics = None
ws._present_last_wall = time.monotonic()
ws._targets[str(meta_player.id)] = (90.0, 42.5)
x0 = tok.pos().x(); ws._interp_tick(); x1 = tok.pos().x()
check("interp eases (moves, no teleport)", x0 < x1 < 90.0, f"{x0}->{x1}")

# --- replay scrub + checkpoint seek ---
w.show_screen("replay"); app.processEvents()
rp = w._screens["replay"].widget()
check("replay scrub slider", hasattr(rp, "_scrub"))
rp._meta = {"home_name": "Home", "away_name": "Away",
            "home_score": 1, "away_score": 0}
evs = [{"t": float(i * 10), "period": 1,
        "ev": {"type": "SHOT", "details": {}}, "idx": i} for i in range(300)]
rp._anim = {"events": evs, "cursor": 0, "playhead": 0.0,
            "score": [0, 0], "t_max": 2990.0}
rp._checkpoints = {}; rp._anim_rows = []
t0 = time.time(); rp._seek_anim(300); cold = time.time() - t0
check("replay seek to end", rp._anim["cursor"] == 300)
check("checkpoints built", len(rp._checkpoints) >= 4, str(sorted(rp._checkpoints)))
t0 = time.time(); rp._seek_anim(290); warm = time.time() - t0
check("replay warm seek back", rp._anim["cursor"] == 290)
rp._seek_anim("garbage"); rp._seek_anim(None); rp._seek_anim(float("nan"))
check("replay garbage seek ignored", rp._anim["cursor"] == 290)
print(f"seek cold300={cold*1000:.0f}ms warm290={warm*1000:.0f}ms")

# --- all 72 screens instantiate ---
bad = []
for name in sorted(w._screen_classes):
    w.show_screen(name); app.processEvents()
    # PD-28 restore: records -> stats tab, team_analytics ->
    # analytics Team tab (P7 twin merge); both redirect-by-design.
    if name in ("records", "team_analytics"):
        app.processEvents()
        _tgt = "stats" if name == "records" else "analytics"
        if w.stack.currentWidget() is not w._screens.get(_tgt):
            bad.append(name)
    elif w.stack.currentWidget() is not w._screens.get(name):
        bad.append(name)
check("all screens show", not bad, ",".join(bad))
print(f"screens={len(w._screen_classes)+1} PASS={len(PASS)} FAIL={len(FAIL)} {FAIL}")
sys.exit(1 if FAIL else 0)
