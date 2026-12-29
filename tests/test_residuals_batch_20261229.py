"""Residuals batch 2026-12-29: replay/compare/morale/analytics voids,
fantasy pending tabs, entry-draft parity, AHL Poisson truth,
except-pass sample, legacy snapshot route guards."""
import os
import random
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


# -- AHL Poisson truth ---------------------------------------------------

class _Pos:
    def __init__(self, v):
        self.value = v


class _Player:
    _next = 0

    def __init__(self, pos, ovr):
        _Player._next += 1
        self.id = _Player._next
        self.full_name = f"P{_Player._next}"
        self.primary_position = _Pos(pos)
        self._ovr = ovr
        self.ahl_stats = None

    def overall_rating(self):
        return self._ovr


def _farm():
    farm = ([_Player("C", 78 - i) for i in range(6)]
            + [_Player("LW", 76 - i) for i in range(6)]
            + [_Player("RW", 75 - i) for i in range(6)]
            + [_Player("LD", 74 - i) for i in range(5)]
            + [_Player("RD", 73 - i) for i in range(5)]
            + [_Player("G", 76), _Player("G", 70)])
    parent = NS(ahl_roster=farm)
    return NS(parent_team=parent), farm


def test_ahl_final_allocated_to_players():
    import ahl_system
    random.seed(7)
    for team_goals, opp_goals, ot in ((4, 2, False), (0, 3, False),
                                      (3, 2, True), (2, 3, True)):
        ahl_team, farm = _farm()
        n = ahl_system.log_scheduled_game_for_club(
            ahl_team, team_goals, opp_goals, ot)
        skaters = [p for p in farm
                   if p.primary_position.value != "G"
                   and p.ahl_stats and p.ahl_stats.games_played]
        goalies = [p for p in farm
                   if p.primary_position.value == "G"
                   and p.ahl_stats and p.ahl_stats.games_played]
        assert len(skaters) == 18, len(skaters)  # dressed, not all 28
        assert len(goalies) == 1
        assert n == 19
        # One truth: skater goals sum to the club's GF.
        assert sum(p.ahl_stats.goals for p in skaters) == team_goals
        # Assists bounded by 2 per goal, distinct helpers.
        assists = sum(p.ahl_stats.assists for p in skaters)
        assert 0 <= assists <= 2 * team_goals
        for p in skaters:
            assert p.ahl_stats.shots >= p.ahl_stats.goals
        g = goalies[0].ahl_stats
        assert g.goals_against == opp_goals
        assert g.saves == g.shots_against - opp_goals
        if team_goals > opp_goals:
            assert (g.wins, g.losses, g.ot_losses) == (1, 0, 0)
        elif ot:
            assert (g.wins, g.losses, g.ot_losses) == (0, 0, 1)
        else:
            assert (g.wins, g.losses, g.ot_losses) == (0, 1, 0)
        assert g.shutouts == (1 if opp_goals == 0 else 0)


def test_ahl_scheduled_day_passes_final():
    src = _src("ahl_league.py")
    assert "log_scheduled_game_for_club(\n                            teams[hi], hs, aws, ot)" in src
    assert "teams[ai], aws, hs, ot" in src


# -- morale scale + fill ---------------------------------------------------

def test_morale_not_times_ten():
    src = _src("native_ui/screens/morale.py")
    assert '"morale", 0) or 0) * 10' not in src
    assert "QHeaderView.Stretch" in src
    assert "layout.addWidget(resp_frame, 3)" in src


# -- analytics / compare / replay density ---------------------------------

def test_analytics_preseason_fills():
    src = _src("native_ui/screens/analytics.py")
    assert "panels=self._preseason_panels()), 1)" in src
    assert "What lights up after game one" in src
    assert "ls_rows[:12]" in src
    base = _src("native_ui/screens/base.py")
    assert "len(spec) > 3" in base  # grid, not squeezed row


def test_compare_scorecard():
    src = _src("native_ui/screens/compare.py")
    assert "_render_scorecard" in src
    assert "Category scorecard" in src
    assert "Biggest attribute gaps" in src


def test_bulk_final_replay_log_not_empty():
    # Bulk/lightweight finals recorded event_log=[] -> empty Replay
    # for most of the schedule. Adapter converts real bulk events.
    from bulk_event_model import replay_event_log, replay_game_stats
    scorer, helper, goalie = _Player("C", 85), _Player("LW", 82), \
        _Player("G", 84)
    events = [
        {"t": 100.0, "type": "faceoff", "team": "H", "player": scorer},
        {"t": 1300.0, "type": "goal", "team": "H", "player": scorer,
         "shooter": scorer, "assists": [helper], "grade": "A",
         "period": "2", "home_score": 1, "away_score": 0},
        {"t": 1400.0, "type": "save", "team": "A", "shooter": helper,
         "goalie": goalie, "grade": "B"},
        {"t": 1500.0, "type": "penalty", "team": "A",
         "player": helper, "minutes": 2},
    ]
    log = replay_event_log(events)
    assert [e["type"] for e in log] == ["FACEOFF", "GOAL", "SAVE",
                                        "PENALTY"]
    goal = log[1]
    assert goal["period"] == 2 and goal["timestamp"] == 100.0
    assert goal["details"]["scorer_id"] == scorer.id
    assert goal["details"]["assist_ids"] == [helper.id]
    assert goal["details"]["shot_quality"] == "high"
    assert log[2]["details"]["goaltender_id"] == goalie.id
    side = NS(stats={scorer.id: {"player": scorer, "goals": 1,
                                 "assists": 0, "shots": 3, "hits": 1,
                                 "blocks": 0, "fo_wins": 5,
                                 "fo_losses": 4, "pim": 0,
                                 "toi_s": 900}},
              goalie_line={"player": goalie, "saves": 20,
                           "shots_against": 21, "goals_against": 1})
    gs = replay_game_stats({"sides": {"H": side}})
    assert gs[str(scorer.id)]["g"] == 1
    assert gs[str(goalie.id)]["saves"] == 20
    gm_src = _src("game_manager.py")
    assert "_bulk_event_log_by_game" in gm_src
    assert "'event_log': [],  # No event log" not in gm_src


def test_replay_empty_and_strip():
    src = _src("native_ui/screens/replay.py")
    assert "_empty_feed_html" in src
    assert "_info_strip" in src
    assert "Your next fixtures" in src


# -- fantasy pending surface ------------------------------------------------

def _fantasy_game():
    def mk(name, pos, ovr, age=25):
        p = _Player(pos, ovr)
        p.full_name = name
        p.age = age
        p.potential_grade = "B"
        p.salary = 1_000_000
        return p
    roster = ([mk(f"F{i}", "C" if i < 4 else "LW", 85 - i)
               for i in range(13)]
              + [mk(f"D{i}", "LD", 82 - i) for i in range(7)]
              + [mk("G0", "G", 84), mk("G1", "G", 78)])
    team = NS(team_name="User Club", league_name="National Hockey League",
              roster=roster, ahl_roster=[], prospects=[],
              salary_cap=104_000_000)
    other = NS(team_name="Other Club",
               league_name="National Hockey League",
               roster=[mk("Star", "C", 95)], ahl_roster=[],
               prospects=[], salary_cap=104_000_000)
    gm = NS(league=NS(teams=[team, other]), user_team=team,
            pending_fantasy_draft=True)
    return gm, team


def test_fantasy_pending_status_and_prequeue():
    from native_ui.screens import fantasy_draft as fd
    gm, team = _fantasy_game()
    st = fd.pending_status(gm)
    assert st["pending"] and st["available"]
    assert st["available"][0]["name"] == "Star"  # pool preview ranked
    assert st["assistant"] and st["projected"]["lines"]["F1"]
    assert st["queue"] == []
    star_id = st["available"][0]["id"]
    assert fd.queue_action(gm, "add", star_id) is None
    st2 = fd.pending_status(gm)
    assert [q["name"] for q in st2["queue"]] == ["Star"]
    assert fd.queue_action(gm, "remove", star_id) is None
    assert fd.pending_status(gm)["queue"] == []
    # Card/compare data works before Begin (no manager).
    card = fd.player_card_data(gm, star_id)
    assert card and card["name"] == "Star"


def test_fantasy_pending_ui_surfaces_tabs():
    src = _src("native_ui/screens/fantasy_draft.py")
    assert 'st.get("pending")' in src
    assert "pending_status(self.game)" in src
    assert "fantasy_prequeue_ids" in src
    assert "mgr.user_queue = [str(x) for x in pre]" in src


# -- entry draft parity ------------------------------------------------------

def test_entry_draft_parity_helpers():
    from native_ui.screens import draft as dr
    gm, team = _fantasy_game()
    prospects = []
    for i, (pos, ovr) in enumerate((("C", 70), ("LD", 72), ("G", 68),
                                    ("RW", 71))):
        p = _Player(pos, ovr)
        p.full_name = f"Prospect{i}"
        p.age = 18
        p.potential_grade = "A" if i == 1 else "B"
        prospects.append(p)
    gm.league.draft_prospects = prospects
    gm.league.entry_draft_session = None
    recs = dr.assistant_recommendations(gm, 4)
    assert len(recs) == 4 and all(r["why"] for r in recs)
    assert dr.queue_action(gm, "add", str(prospects[0].id)) == ""
    assert [q["name"] for q in dr.queue_get(gm)] == ["Prospect0"]
    ok, msg = dr.queue_auto_pick(gm)
    assert not ok and "not active" in msg.lower()
    depth = dr.projected_depth(gm)
    assert depth["groups"]["NHL roster"]
    src = _src("native_ui/screens/draft.py")
    for tab in ('"Assistant GM"', '"Queue"', '"Projected"'):
        assert tab in src


# -- except-pass sample + legacy route ---------------------------------------

def test_except_pass_sample_converted():
    import ast
    files = ["ahl_league.py", "ahl_system.py",
             "native_ui/screens/replay.py", "native_ui/screens/compare.py",
             "native_ui/screens/morale.py",
             "native_ui/screens/analytics.py",
             "native_ui/screens/fantasy_draft.py",
             "native_ui/screens/draft.py", "native_ui/screens/base.py"]
    for rel in files:
        tree = ast.parse(_src(rel))
        n = sum(1 for node in ast.walk(tree)
                if isinstance(node, ast.ExceptHandler)
                and len(node.body) == 1
                and isinstance(node.body[0], ast.Pass))
        assert n == 0, (rel, n)


def test_legacy_snapshot_route_documented():
    debt = _src("DELETE_DEBT.md")
    assert "git push origin HEAD:native-ui" in debt
    assert "fast-forward" in debt
    wf = _src(".github/workflows/build-native.yml")
    assert "Legacy quarantine guard" in wf


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_") and callable(fn):
            fn()
            print("PASS", name)
    print("ALL PASS")
