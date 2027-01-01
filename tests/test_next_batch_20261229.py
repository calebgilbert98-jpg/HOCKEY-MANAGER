"""Next batch 2026-12-29: Calder series player lines, bulk event
log save-size compaction, game_manager except-pass top sample,
fantasy e2e (run separately: tests/test_fantasy_draft_e2e.py),
entry ProspectRow belief-centre audit."""
import ast
import json
import os
import random
import sys
import zlib
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


# -- Calder Cup series player lines -----------------------------------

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
        self.ahl_playoff_stats = None

    def overall_rating(self):
        return self._ovr


def _farm_team(name, base):
    farm = ([_Player("C", base - i) for i in range(6)]
            + [_Player("LW", base - 2 - i) for i in range(6)]
            + [_Player("RW", base - 3 - i) for i in range(6)]
            + [_Player("LD", base - 4 - i) for i in range(5)]
            + [_Player("RD", base - 5 - i) for i in range(5)]
            + [_Player("G", base), _Player("G", base - 6)])
    parent = NS(ahl_roster=farm)
    return NS(team_name=name, parent_team=parent), farm


def test_calder_series_allocates_player_lines():
    import ahl_league
    random.seed(11)
    home, hfarm = _farm_team("Home Farm", 78)
    away, afarm = _farm_team("Away Farm", 74)
    teams = [home, away]
    w, l, gp, games = ahl_league._sim_series(0, 1, teams)
    assert 3 <= gp <= 5 and len(games) == gp
    assert sum(1 for (h, a, hs, aws, _ot) in games
               if (hs > aws) == (h == w)) == 3
    leaders = ahl_league._series_player_lines(teams, 0, 1, games)
    # Playoff ledger moved; regular ledger untouched.
    for farm, idx in ((hfarm, 0), (afarm, 1)):
        gf = sum(hs if h == idx else aws
                 for (h, a, hs, aws, _ot) in games)
        skaters = [p for p in farm
                   if p.primary_position.value != "G"
                   and p.ahl_playoff_stats
                   and p.ahl_playoff_stats.games_played]
        assert skaters, "no dressed skaters logged"
        assert all(p.ahl_playoff_stats.games_played <= gp
                   for p in skaters)
        # One truth per series: skater goals sum to club GF.
        assert sum(p.ahl_playoff_stats.goals
                   for p in skaters) == gf
        assert all(p.ahl_stats is None for p in farm)
        goalies = [p for p in farm
                   if p.primary_position.value == "G"
                   and p.ahl_playoff_stats
                   and p.ahl_playoff_stats.games_played]
        ga = sum(aws if h == idx else hs
                 for (h, a, hs, aws, _ot) in games)
        assert sum(p.ahl_playoff_stats.goals_against
                   for p in goalies) == ga
        assert sum(p.ahl_playoff_stats.wins
                   for p in goalies) == sum(
                       1 for (h, a, hs, aws, _ot) in games
                       if (hs > aws) == (h == idx))
    assert leaders and leaders[0]["pts"] >= leaders[-1]["pts"]
    assert all(ld["gp"] <= gp and ld["pts"] == ld["g"] + ld["a"]
               for ld in leaders)
    # Second series: each line is what he added since the first one.
    def ledger():
        return {p.full_name: (p.ahl_playoff_stats.games_played,
                              p.ahl_playoff_stats.goals,
                              p.ahl_playoff_stats.assists)
                for p in hfarm + afarm if p.ahl_playoff_stats}
    before = ledger()
    leaders2 = ahl_league._series_player_lines(teams, 0, 1, games)
    after = ledger()
    assert leaders2
    for ld in leaders2:
        added = tuple(b - a for a, b in zip(
            before.get(ld["name"], (0, 0, 0)), after[ld["name"]]))
        assert (ld["gp"], ld["g"], ld["a"]) == added, ld


def test_calder_bracket_carries_scores_and_leaders():
    src = _src("ahl_league.py")
    assert '"scores":' in src and '"leaders":' in src
    ui = _src("native_ui/screens/ahl.py")
    assert 's.get("leaders")' in ui and 's.get("scores")' in ui
    # Ledger persisted + reset like ahl_stats.
    assert "ahl_playoff_stats" in _src("game_classes.py")
    assert _src("save_load_system.py").count(
        "ahl_playoff_stats") >= 3


# -- bulk event log compaction -----------------------------------------

def _fat_log(n=349):
    random.seed(3)
    types = ["SAVE", "SHOT", "HIT", "FACEOFF", "ZONE_ENTRY",
             "GOAL", "PENALTY"]
    log, hs = [], 0
    for i in range(n):
        t = types[i % len(types)]
        if t == "GOAL":
            hs += 1
        log.append({
            "type": t, "timestamp": float(i * 10 % 1200) + 0.123456,
            "period": 1 + i // 120,
            "details": {"period": 1 + i // 120,
                        "team": "Boston Bruins",
                        "shooter_id": 1000 + i % 40,
                        "player_id": 1000 + i % 40,
                        "scorer_id": 1000 + i % 40,
                        "assist_ids": [1001, 1002],
                        "goaltender_id": 2000,
                        "shot_quality": "medium"},
            "desc": f"P{1000 + i % 40} drives the net at "
                    f"{i % 20}:{i % 60:02d}, chance {i} turned "
                    f"aside by the goaltender in traffic.",
            "home_score": hs, "away_score": 0})
    return log


def test_compact_event_log_shrinks_and_preserves_consumers():
    from bulk_event_model import compact_event_log
    fat = _fat_log()
    lean = compact_event_log(fat)
    assert len(lean) == len(fat)
    def z(x):
        return len(zlib.compress(
            json.dumps(x, separators=(",", ":")).encode(), 6))
    assert z(lean) < z(fat) * 0.85, (z(lean), z(fat))
    raw = len(json.dumps(lean))
    assert raw < len(json.dumps(fat)) * 0.6
    # Idempotent.
    assert compact_event_log(lean) == lean
    for e in lean:
        d = e.get("details") or {}
        assert "team" not in d and "period" not in d
        if e["type"] == "GOAL":
            assert d["scorer_id"] and e["home_score"] is not None
            assert "desc" not in e
        elif e["type"] == "PENALTY":
            assert d["player_id"] and "shooter_id" not in d
        elif e["type"] == "ZONE_ENTRY":
            assert e["desc"]  # unknown to renderer: desc kept
            assert "home_score" not in e
    # Comeback scan invariant: max deficit from goal scores equals
    # max deficit from every-event scores.
    def deficit(log):
        return max([0] + [(e["away_score"] - e["home_score"])
                   for e in log if e.get("home_score") is not None])
    assert deficit(lean) == deficit(fat)


def test_replay_event_log_born_lean():
    from bulk_event_model import replay_event_log
    scorer, helper, goalie = (_Player("C", 85), _Player("LW", 82),
                              _Player("G", 84))
    events = [
        {"t": 100.0, "type": "faceoff", "team": "H",
         "player": scorer, "commentary": "Draw won."},
        {"t": 1300.0, "type": "goal", "team": "H", "player": scorer,
         "shooter": scorer, "assists": [helper], "grade": "A",
         "period": "2", "strength": "pp", "home_score": 1,
         "away_score": 0, "commentary": "Scores!"},
        {"t": 1400.0, "type": "save", "team": "A",
         "shooter": helper, "goalie": goalie, "grade": "B",
         "commentary": "Stopped."},
        {"t": 1500.0, "type": "penalty", "team": "A",
         "player": helper, "minutes": 2, "commentary": "Hooking."},
        {"t": 3900.0, "type": "shootout_goal", "team": "H",
         "home_score": 2, "away_score": 1},
        {"t": 200.0, "type": "zone_entry", "team": "H",
         "commentary": "Carried in."},
    ]
    log = replay_event_log(events)
    assert [e["type"] for e in log] == [
        "FACEOFF", "GOAL", "SAVE", "PENALTY", "SHOOTOUT_GOAL",
        "ZONE_ENTRY"]
    goal = log[1]
    assert goal["period"] == 2 and goal["timestamp"] == 100.0
    assert goal["details"] == {
        "scorer_id": scorer.id, "assist_ids": [helper.id],
        "strength": "PP", "shot_quality": "high"}
    assert goal["home_score"] == 1 and "desc" not in goal
    assert log[2]["details"]["shooter_id"] == helper.id
    assert log[2]["details"]["goaltender_id"] == goalie.id
    assert log[3]["details"] == {"player_id": helper.id,
                                 "minutes": 2}
    assert log[5]["desc"] == "Carried in."
    assert all("team" not in (e.get("details") or {})
               for e in log)


def test_save_serialize_compacts_and_strips_any_heavy():
    from save_load_system import GameSaveManager as SaveLoadSystem
    sl = SaveLoadSystem.__new__(SaveLoadSystem)
    fat = _fat_log(20)
    old = {"home_score": 3, "event_log": fat}  # no game_stats
    recent = {"home_score": 2, "event_log": fat,
              "game_stats": {}}
    sl.game_manager = NS(game_results=[old] + [dict(recent)
                                               for _ in range(256)])
    out = sl._serialize_game_results()
    assert len(out) == 257
    assert "event_log" not in out[0]  # heavy alone still stripped
    assert out[-1]["event_log"] != fat
    assert all("desc" not in e for e in out[-1]["event_log"]
               if e["type"] == "GOAL")
    # Live dicts unmutated.
    assert recent["event_log"] is fat and "event_log" in old


def test_boxscore_reads_bulk_goals():
    src = _src("native_ui/dialogs/boxscore.py")
    assert '("GOAL", "GOAL_ADVANCED")' in src
    assert '("SAVE", "SAVE_ADVANCED")' in src


# -- except-pass game_manager top sample --------------------------------

def test_game_manager_except_pass_top_sample():
    src = _src("game_manager.py")
    tree = ast.parse(src)
    pass_lines = sorted(
        n.body[0].lineno for n in ast.walk(tree)
        if isinstance(n, ast.ExceptHandler)
        and len(n.body) == 1 and isinstance(n.body[0], ast.Pass))
    # 522 at batch start; top 150 converted in that batch, the
    # remaining 372 in the follow-up batch -- none left.
    assert len(pass_lines) == 0, len(pass_lines)
    # PD-30: 5 of the converted handlers moved verbatim to
    # game_manager_inbox; census is 520 across both files (the 522
    # figure was already stale by 2 before PD-30).
    total = src.count('_log.debug("suppressed exception"') + \
        _src("game_manager_inbox.py").count(
            '_log.debug("suppressed exception"')
    # Exact, so it can only be moved on purpose: 518 since v0.26.102,
    # 516 since PD-63 removed the weekly development code nothing ran.
    # 505 once ten that hid real errors were replaced (0.26.114).
    # It may only go down: lower the number when it does.
    assert total <= 505


# -- ProspectRow belief-centre audit -------------------------------------

def test_prospect_row_shows_range_not_centre():
    # ProspectRow now delegates rendering to the shared
    # draft_people_row (base.py); this guard follows the
    # delegation instead of pinning the old inline row's tokens
    # ("OVR est."/value_text/_ovr_color). ProspectRow itself
    # fail-closes a missing ovr_text so the shared row's
    # belief-centre fallback never displays for a prospect.
    src = _src("native_ui/screens/draft.py")
    row = src[src.index("class ProspectRow"):]
    row = row[:row.index("\nclass ", 10)]
    assert 'prospect.get("ovr_text")' in row
    assert '"ovr_text": "—"' in row
    assert "draft_people_row(" in row
    assert 'QLabel(str(prospect.get("overall"' not in row
    base = _src("native_ui/screens/base.py")
    shared = base[base.index("def draft_people_row"):]
    shared = shared[:shared.index("\ndef ", 10)]
    # Range is the displayed text; the centre (ovr) is only the
    # tier bar's fill value. POT likewise shows its band text.
    assert '_tier_bar("OVR",ovr,d.get("ovr_text")' in shared
    assert 'd.get("pot_text")' in shared
    # Confirm/board/scout surfaces use the range too.
    assert src.count("ovr_text") >= 8
    bar = _src("native_ui/widgets/attribute_bar.py")
    assert "value_text" in bar


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn()
            print("ok", name)
