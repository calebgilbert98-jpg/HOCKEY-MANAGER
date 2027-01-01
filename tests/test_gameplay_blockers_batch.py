"""Gameplay blockers batch: hub truth, Watch gate, pregame units,
coach controls exercised, save resolution. Headless, no full sim."""
import os
import sys
from datetime import date, timedelta
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _player(name, pos, ovr, **kw):
    p = NS(full_name=name, position=pos, primary_position=pos,
           overall=ovr, is_injured=False, ir_status="None",
           games_remaining_injured=0, injury_type="None",
           suspension_games_remaining=0, season_ineligible=False)
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def test_hub_abbr_ny_twice_and_streak():
    from native_ui.main_window import _team_abbr, HubPage
    assert _team_abbr("NY Islanders") == "NYI"
    assert _team_abbr("NY Rangers") == "NYR"
    assert _team_abbr("New York Islanders") == "NYI"
    assert HubPage._streak_str(["W", "OTL", "OTL"]) == "OTL2"
    assert HubPage._streak_str(["L", "W", "W"]) == "W2"
    # recent_results (preseason-padded) must not override game_results
    hub = HubPage.__new__(HubPage)
    team = NS(team_name="Toronto Maple Leafs",
              recent_results=["W"] * 9)
    gm = NS(game_results=[
        {"home_team": "Toronto Maple Leafs", "away_team": "Boston Bruins",
         "winner": "Boston Bruins", "overtime": True, "preseason": False},
        {"home_team": "Boston Bruins", "away_team": "Toronto Maple Leafs",
         "winner": "Boston Bruins", "overtime": True, "preseason": False},
    ])
    assert hub._team_recent_results(gm, team, 82) == ["OTL", "OTL"]


def test_hub_inbox_unread_dedupes_and_drops_archived():
    from native_ui.main_window import _inbox_unread_count
    msgs = [
        NS(is_read=False, is_archived=False, subject="Trade offer",
           sender="BOS", category="Trade", content="x"),
        NS(is_read=False, is_archived=False, subject="Trade offer",
           sender="BOS", category="Trade", content="x"),
        NS(is_read=False, is_archived=True, subject="Old",
           sender="BOS", category="Media", content="y"),
        NS(is_read=True, is_archived=False, subject="Read",
           sender="BOS", category="Media", content="z"),
    ]
    team = NS(inbox=NS(messages=msgs))
    gm = NS(user_team=team, current_date=date(2026, 12, 1))
    assert _inbox_unread_count(NS(), gm, team) == 1


def test_watch_gate_blockers_and_future_date():
    from native_ui.screens import watch as W
    today = date(2026, 12, 1)
    entry = {"date": today + timedelta(days=7),
             "home_team": "Toronto Maple Leafs",
             "away_team": "Boston Bruins"}
    # Illegal cap/roster blocker stops Watch like Continue.
    game = NS(game_manager=NS(current_date=today, user_team=None,
                              league=NS(teams=[])),
              current_date=today,
              get_continue_state=lambda: ("Continue", [
                  {"id": "salary_cap", "title": "Over the salary cap"}]))
    W.set_target_entry(dict(entry))
    assert W._ensure_live_sim(game) is None
    assert "blocker" in W._watch["error"]
    # No blockers but a future fixture cannot be played early.
    game.get_continue_state = lambda: ("Next Day", [])
    W.set_target_entry(dict(entry))
    assert W._ensure_live_sim(game) is None
    assert "Continue to its game day" in W._watch["error"]


def test_pregame_unit_is_dressed_unit_not_top_ovr():
    from native_ui.screens.watch import WatchScreen
    ws = WatchScreen.__new__(WatchScreen)
    rd1 = _player("Right One", "RD", 95)
    rd2 = _player("Right Two", "RD", 94)
    ld = _player("Left One", "LD", 88)
    hurt = _player("Hurt Star", "LW", 99, is_injured=True,
                   games_remaining_injured=5)
    lw = _player("Left Wing", "LW", 85)
    c = _player("Centre", "C", 86)
    rw = _player("Right Wing", "RW", 84)
    g_star = _player("Star Goalie", "G", 96)
    g1 = _player("Named Starter", "G", 82)
    team = NS(roster=[rd1, rd2, ld, hurt, lw, c, rw, g_star, g1],
              lineup={"LW1": hurt, "C1": c, "RW1": rw,
                      "D1": ld, "D2": rd2, "G1": g1})
    html = ws._lineup_rows(team)
    assert "Hurt Star" not in html          # injured never listed
    assert "Left Wing" in html              # healthy replacement
    assert "Left One" in html and "Right Two" in html  # actual pair
    assert "Right One" not in html          # not top-2-OVR RD/RD
    assert "Named Starter" in html and "Star Goalie" not in html


class _FakeSim:
    done = False

    def __init__(self):
        self.coach = {"home": {"forecheck": 1.0, "line": None,
                               "timeout": True, "goalie_pull": False}}
        self.icing = False

    def set_line(self, side, f_line=None):
        if self.icing:
            return False
        self.coach[side]["line"] = f_line
        return True

    def set_forecheck(self, side, v):
        self.coach[side]["forecheck"] = max(0.5, min(1.6, v))

    def call_timeout(self, side):
        if self.icing or not self.coach[side]["timeout"]:
            return False
        self.coach[side]["timeout"] = False
        return True

    def pull_goalie(self, side, pull=True):
        self.coach[side]["goalie_pull"] = pull


def test_coach_controls_exercised():
    from PySide6.QtWidgets import QApplication, QLabel, QPushButton
    QApplication.instance() or QApplication([])
    from native_ui.screens import watch as W
    ws = W.WatchScreen.__new__(W.WatchScreen)
    ws._watching, ws._finished = True, False
    ws._status = QLabel("")
    ws._coach_btns = [QPushButton("Pull Goalie")]
    ws._coach_side = lambda: "home"
    ws._my_tac_team = lambda: "the user's club"
    ws._refresh_matchup_panels = lambda live=False: None
    sim = _FakeSim()
    with W._watch_lock:
        W._watch["sim"] = sim
    for n in (1, 2, 3, 4):  # Line 1-4
        ws._coach_line(n)
        assert sim.coach["home"]["line"] == n
        assert ws._status.text() == f"Line {n} over the boards"
    sim.icing = True  # rejected change must not claim success
    ws._coach_line(1)
    assert "icing" in ws._status.text()
    ws._coach_timeout()
    assert "icing" in ws._status.text()
    sim.icing = False
    ws._coach_forecheck(0.15)
    ws._coach_forecheck(0.15)  # relative: second press still moves
    assert abs(sim.coach["home"]["forecheck"] - 1.30) < 1e-9
    ws._coach_timeout()
    assert ws._status.text() == "Timeout called"
    ws._coach_timeout()
    assert ws._status.text() == "Timeout already used"
    ws._coach_pull()
    assert sim.coach["home"]["goalie_pull"] is True
    assert ws._coach_btns[0].text() == "Goalie Back In"
    ws._coach_pull()
    assert sim.coach["home"]["goalie_pull"] is False
    # Finished game: controls refuse instead of acting on stale sim
    ws._finished = True
    ws._coach_line(2)
    assert "live once" in ws._status.text()
    assert sim.coach["home"]["line"] == 4


def test_save_resolution_no_wrong_basename(tmp_path=None):
    import tempfile
    from native_ui.screens.save import _resolve_save_id
    root = tempfile.mkdtemp()
    base = os.path.join(root, "saves")
    os.makedirs(os.path.join(base, "fallback"))
    with open(os.path.join(base, "Career.hm"), "w") as f:
        f.write("root save")
    sm = NS(save_directory=base)
    # fallback/Career.hm does not exist: must NOT load root Career.hm
    assert _resolve_save_id(sm, "fallback/Career.hm") is None
    # bare filename still resolves
    assert _resolve_save_id(sm, "Career.hm") == os.path.join(
        base, "Career.hm")


def test_real_sim_coach_and_sim_to_end_pace():
    """Exercise the actual spatial sim: Line1-4, Forecheck,
    Timeout, Pull Goalie, G1 starter, Sim-to-End pace rate."""
    from tests.test_beta16_spatial import T, P
    from spatial_hockey_engine import SpatialHockeySim
    home, away = T("Home", 0), T("Away", 100)
    star = P(999, "G", 97)  # better backup must NOT steal G1
    home.roster.append(star)
    home.lineup["G2"] = star
    sim = SpatialHockeySim(home, away, seed=5, record_stats=False)
    assert sim.goalies["home"].player is home.lineup["G1"]
    for n in (1, 2, 3, 4):
        assert sim.set_line("home", f_line=n)
        on = [a for a in sim.on_ice("home")
              if a.role in ("LW", "C", "RW")]
        assert on and all(a.line == n for a in on)
    sim.set_forecheck("home", 1.3)
    assert sim.coach["home"]["forecheck"] == 1.3
    assert sim.call_timeout("home") and not sim.call_timeout("home")
    sim.pull_goalie("home", True)
    assert not sim.goalies["home"].on_ice
    assert len(sim.on_ice("home")) == 6
    sim.pull_goalie("home", False)
    assert sim.goalies["home"].on_ice
    # Sim to End: huge pace rate runs the game out via run_paced.
    result = sim.run_paced(lambda: 100000.0)
    assert sim.done and result is not None
