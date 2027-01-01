"""Beta-closure integration smoke (native Qt, offscreen).

Core loop: new career state -> all screens -> advance -> save/load,
plus every surface closed in this pass: physics visualizer, scoring
slider (settings+setup), shop GUI engine path, presser Auto, xG box
score, staff detail (read-only), grayed menus, banner/labels.
Run: QT_QPA_PLATFORM=offscreen python qa_beta_closure/qa_beta_closure.py
"""
import os as _os
import tempfile as _tempfile
# Settings and saves of this run, never the real ones.
_os.environ["PD_USER_DATA"] = _tempfile.mkdtemp(prefix="pd-qa-")
import os, sys, tempfile, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PUCK_DYNASTY_NO_MODAL", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv)
PASS, FAIL = [], []
def check(name, cond, extra=""):
    (PASS if cond else FAIL).append(name)
    print(f"{'PASS' if cond else 'FAIL'}: {name}" + (f" -- {extra}" if extra and not cond else ""))

t0 = time.time()
from game_manager import GameManager
g = GameManager()
try:
    g.set_user_team("Toronto Maple Leafs")
except Exception:
    g.user_team = g.league.teams[0]
g.setup_new_game()
check("new career: user team + league", bool(g.user_team) and len(g.league.teams) >= 30)
check("scoring_rate stamped", abs(float(g.league.scoring_rate) - float(g.scoring_rate)) < 1e-9)

from native_ui.main_window import MainWindow
w = MainWindow(game=g); w.resize(1280, 800); w.show(); app.processEvents()
names = sorted(w._screen_classes.keys())
bad = []
for n in names:
    try:
        w.show_screen(n); app.processEvents()
        # Lane A: "records" is an alias routing to stats Records tab
        # (back-trap fix); it intentionally creates no records screen.
        # PD-28 restore: "team_analytics" is the same alias pattern
        # (P7 twin merge -> analytics Team tab); verify the alias
        # actually lands on its target screen, not just absence.
        _alias = {"records": "stats", "team_analytics": "analytics"}
        if n in _alias:
            if w.stack.currentWidget() is not w._screens.get(_alias[n]):
                bad.append(n)
        elif n not in w._screens:
            bad.append(n)
    except Exception as e:
        bad.append(f"{n}:{e}")
check(f"all screens show ({len(names)})", not bad, ",".join(bad[:8]))

# advance (blockers may legitimately park the day; date or state must move or blocker named)
before = str(getattr(g, "current_date", ""))
try:
    g.simulate_day(); app.processEvents()
    label, blockers = g.get_continue_state()
    check("advance day (move or named blocker)",
          str(getattr(g, "current_date", "")) != before or bool(blockers),
          f"before={before} after={g.current_date} blockers={blockers}")
except Exception as e:
    check("advance day", False, str(e))

# save / load roundtrip
try:
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "smoke.hm")
        ok_save = g.save_manager.save_game(path)
        g2 = GameManager()
        ok_load = g2.save_manager.load_game(path)
        check("save/load roundtrip", bool(ok_save and ok_load)
              and len(g2.league.teams) == len(g.league.teams)
              and abs(float(g2.league.scoring_rate) - float(g.league.scoring_rate)) < 1e-9,
              f"save={ok_save} load={ok_load}")
except Exception as e:
    check("save/load roundtrip", False, str(e))

# scoring slider widget + settings persistence (backup/restore settings.json)
try:
    from native_ui.widgets.scoring_slider import ScoringSlider
    sl = ScoringSlider(1.0); seen = []
    sl.rate_changed.connect(seen.append)
    sl.set_rate(1.15)
    check("slider silent set", abs(sl.rate() - 1.15) < 1e-9 and not seen)
    sl.slider.setValue(85)
    check("slider user change emits", seen and abs(seen[-1] - 0.85) < 1e-9, str(seen))
    from native_ui.screens import settings as S
    _loader, spath = S._loader()
    backup = open(spath, "rb").read() if os.path.exists(spath) else None
    try:
        ok, msg = S.set_setting("simulation", "scoring_rate", 1.30)
        back = S._field_value("simulation", "scoring_rate", S._read_settings())
        check("settings scoring_rate persists", ok and abs(back - 1.30) < 1e-9, msg)
    finally:
        if backup is not None:
            open(spath, "wb").write(backup)
        elif os.path.exists(spath):
            os.remove(spath)
    setup = w._screens["setup"].widget()
    check("setup scoring slider present",
          getattr(setup, "_scoring_slider", None) is not None
          and "scoring_rate" in setup._collect_config())
except Exception as e:
    check("scoring slider suite", False, str(e))

# shop engine path (GUI dialog is exercised by construction below)
try:
    from trade_engine import shop_player
    team = g.user_team
    player = max(team.roster, key=lambda p: getattr(p, "overall", 0) or 0)
    offers = shop_player(player, team, league=g.league)
    check("shop_player ranked offers", isinstance(offers, list)
          and all(o.seller_value > 0 for o in offers),
          f"n={len(offers) if isinstance(offers, list) else offers}")
    print(f"  shop: {len(offers)} offers for {player.full_name}"
          + (f", best {offers[0].summary()}" if offers else ""))
    tb = w._screens["trade_block"].widget()
    check("shop GUI button", "Shop" in tb._shop_btn.text())
except Exception as e:
    check("shop suite", False, str(e))

# presser handlers + Auto (the native silent-failure fix)
try:
    class Msg: pass
    m = Msg(); m.action_done = False
    q = lambda label: {"question": "Q?", "journalist": "J", "answers": [
        {"label": "measured", "morale_effect": 1, "board_effect": 1,
         "fan_effect": 1, "reaction": "good"},
        {"label": "bus", "morale_effect": -2, "board_effect": 0,
         "fan_effect": -1, "reaction": "bad"}]}
    m.action_data = {"presser": [q(1), q(2)],
                     "presser_answered": [False, False]}
    n = g._auto_bundle_presser(m)
    check("presser Auto answers all", n == 2
          and all(m.action_data["presser_answered"])
          and m.action_data["presser_reactions"][0] == "good")
    m2 = Msg(); m2.action_done = False
    m2.action_data = {"questions": [q(1)], "answered": [False],
                      "kind": "post-match"}
    n2 = g._auto_postmatch_presser(m2)
    check("postmatch Auto + done", n2 == 1 and m2.action_done)
    m3 = Msg(); m3.action_data = {"presser": [q(1)],
                                  "presser_answered": [False]}
    g._skip_bundle_presser(m3)
    check("presser skip", m3.action_data["presser_skipped"])
except Exception as e:
    check("presser suite", False, str(e))

# xG box score helper
try:
    from native_ui.dialogs.boxscore import _xg, _xg_share
    r = {"game_stats": {}}
    a = {"expected_goals_for": 3.25}; b = {"expected_goals_for": 1.75}
    check("xG recorded + share", _xg(a, r, {}, "A") == "3.25"
          and _xg_share(a, b, r, {}, "A", "B") == "65%"
          and _xg({}, r, {}, "A") == "—")
except Exception as e:
    check("xG suite", False, str(e))

# staff detail: read-only card (PD-28 restore: the staff attribute
# editor was removed -- no attribute editing anywhere, Caleb
# 2026-12-30; staff attributes are read-only like player cards).
try:
    sd = w._screens["staff_detail"].widget()
    staff = None
    for attr in ("staff", "coaching_staff", "staff_members"):
        pool = getattr(g.user_team, attr, None)
        if pool:
            staff = list(pool)[0] if not isinstance(pool, dict) else list(pool.values())[0]
            break
    if staff is None:
        class S_: pass
        staff = S_(); staff.name = "Test Coach"; staff.coaching_forwards = 10
    sd.set_staff(staff); app.processEvents()
    check("staff detail shows staff, no attribute editor",
          sd._staff is staff and not hasattr(sd, "_edit_attributes"))
except Exception as e:
    check("staff detail", False, str(e))

# physics visualizer: real GameSim stream
try:
    from simulation import GameSim
    from native_ui.widgets.visualizer_qt import PhysicsVisualizer
    home, away = g.league.teams[0], g.league.teams[1]
    sim = GameSim(home, away, high_fidelity=True)
    sim.league = g.league
    pv = PhysicsVisualizer(home, away)
    events = []
    sim.pbp_listeners.append(lambda ev: (events.append(dict(ev)), pv.feed(ev)))
    sim.run()
    # End-state snapshot size is NOT a full-strength invariant: the
    # final frame legitimately holds 11-12 positions after a
    # regulation finish, 8 after a 3v3 OT winner, and exactly 3
    # (last shooter + both goalies, solo presentation) after a
    # shootout -- all three observed from real GameSim streams.
    # Asserting >=10 at latest_t therefore flaked on every OT/SO
    # game. Assert instead: latest snapshot exists and is in-boards,
    # and full-strength (>=10) physics positions at regulation
    # sample times across the game (penalty kills still give
    # 5v3/4v4 = 10 with goalies; >=5 of 7 samples leaves room for a
    # rare 3v3/penalty-shot instant without weakening the check).
    snap = pv.snapshot()
    reg = [pv.snapshot(t) for t in (300, 600, 900, 1500, 2100, 2700, 3300)]
    snaps = [s for s in [snap] + reg if s]
    in_boards = len(snaps) == 1 + len(reg) and all(
        0 <= x <= 200 and 0 <= y <= 85
        for s in snaps for x, y in s["positions"].values())
    full = [s for s in reg if s and len(s["positions"]) >= 10]
    check("physics snapshot from real GameSim", bool(snap) and in_boards
          and len(full) >= 5,
          f"snap={None if not snap else len(snap['positions'])} "
          f"reg={[None if not s else len(s['positions']) for s in reg]} "
          f"last={events[-1].get('type') if events else None} "
          f"err={pv.error}")
    fr1, fr2 = pv.frame(600), pv.frame(600)
    check("physics frame deterministic",
          fr1 is not None and fr1.to_dict() == fr2.to_dict())
    goals = [e for e in events if e.get("type") == "goal"]
    print(f"  GameSim {sim.away_score}-{sim.home_score}, "
          f"{len(events)} events, {len(goals)} goals, banner={pv.banner()!r}")
    watch = w._screens["watch"].widget()
    watch._cycle_labels(); m1 = watch._label_mode
    watch._cycle_labels(); watch._cycle_labels()
    check("label cycle", m1 == "names" and watch._label_mode == "numbers")
    check("banner widget + FX + screenshot btn",
          hasattr(watch, "_banner") and hasattr(watch, "_btn_fx")
          and hasattr(watch, "_btn_shot"))
except Exception as e:
    import traceback; traceback.print_exc()
    check("physics visualizer suite", False, str(e))

# grayed menus
try:
    g.user_team = None
    w._refresh_menu_gating()
    disabled = [a for a in w._menu_actions if not a.isEnabled()]
    check("menus gray pre-career with reason", bool(disabled)
          and all(a.statusTip() for a in disabled))
    g.user_team = g.league.teams[0]
    w._refresh_menu_gating()
    # PD-28 restore: Season Wrapped is intentionally disabled
    # until a season completes (Beta14); everything else enables,
    # and the one disabled action must carry its reason.
    _dis = [a for a in w._menu_actions if not a.isEnabled()]
    check("menus enable with career (Season Wrapped gated)",
          all(a.text().replace("&", "") == "Season Wrapped"
              and a.statusTip() for a in _dis),
          str([a.text() for a in _dis]))
except Exception as e:
    check("menu gating", False, str(e))

print(f"\n{len(PASS)}/{len(PASS)+len(FAIL)} PASS in {time.time()-t0:.1f}s")
if FAIL:
    print("FAIL:", FAIL); sys.exit(1)
