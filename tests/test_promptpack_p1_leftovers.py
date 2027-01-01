"""Prompt Pack 1 leftovers: spatial assists touch-ledger, backup
goalie lines/relief, RW/ROW standings wiring.

Unit/constructed-state tests (no full spatial game; the paired-seed
distribution evidence is in qa_promptpack_laneA/REPORT2.md and the
full-game conformance in test_promptpack_conformance.py).
Runnable under pytest or as a script.
"""
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import engine_contract as ec


# ------------------------------------------------------------- RW/ROW
def test_decided_in_and_delta():
    assert ec.decided_in() == "REG"
    assert ec.decided_in(overtime=True) == "OT"
    assert ec.decided_in(overtime=True, shootout=True) == "SO"
    reg = ec.standings_delta(True)
    assert (reg["W"], reg["RW"], reg["ROW"], reg["Points"]) == (1, 1, 1, 2)
    ot = ec.standings_delta(True, overtime=True)
    assert (ot["W"], ot["RW"], ot["ROW"]) == (1, 0, 1)
    so = ec.standings_delta(True, overtime=True, shootout=True)
    assert (so["W"], so["RW"], so["ROW"]) == (1, 0, 0)
    otl = ec.standings_delta(False, shootout=True)
    assert (otl["OTL"], otl["Points"], otl["L"]) == (1, 1, 0)
    assert ec.standings_delta(False)["L"] == 1
    assert ec.standings_delta(True, is_playoff=True)["W"] == 0


def test_rw_row_from_results_flags():
    def res(h, a, hs, aws, **kw):
        d = {"home_team": h, "away_team": a, "home_score": hs,
             "away_score": aws}
        d.update(kw)
        return d
    rows = ec.rw_row_from_results([
        res("A", "B", 3, 1),                                  # A reg
        res("B", "A", 2, 3, overtime=True),                   # A OT
        res("A", "B", 3, 2, overtime=True, shootout=True),    # A SO
        res("B", "A", 4, 0, preseason=True),                  # skipped
        res("B", "A", 2, 2),                                  # undecided
        res("B", "A", 5, 1, playoff=True),                    # skipped
    ])
    a, b = rows["A"], rows["B"]
    assert (a["W"], a["RW"], a["ROW"], a["Points"]) == (3, 1, 2, 6)
    assert (b["L"], b["OTL"], b["Points"]) == (1, 2, 2)
    # Invariants every standings row must keep.
    for r in rows.values():
        assert 0 <= r["RW"] <= r["ROW"] <= r["W"]


def _stub_team(name):
    t = types.SimpleNamespace(team_name=name, goals_for=0,
                              goals_against=0, wins=0, losses=0,
                              ot_losses=0)
    def update_record(result, overtime=False, _t=t):
        if result == "WIN":
            _t.wins += 1
        elif overtime:
            _t.ot_losses += 1
        else:
            _t.losses += 1
    t.update_record = update_record
    return t


def test_game_manager_books_rw_row_and_backfills():
    from game_manager import GameManager
    gm = GameManager.__new__(GameManager)
    gm.league = types.SimpleNamespace(standings={})
    gm.game_results = [
        {"home_team": "A", "away_team": "B", "home_score": 3,
         "away_score": 1, "winner": "A", "overtime": False,
         "shootout": False},
        {"home_team": "B", "away_team": "A", "home_score": 2,
         "away_score": 3, "winner": "A", "overtime": True,
         "shootout": True},
    ]
    # Old-save row: W/Points booked, RW/ROW never tracked.
    gm.league.standings["A"] = {"W": 2, "L": 0, "OTL": 0, "Points": 4}
    gm.league.standings["B"] = {"W": 0, "L": 1, "OTL": 1, "Points": 1}
    a, b = _stub_team("A"), _stub_team("B")
    gm._update_standings_fast(a, b, a, (4, 2), went_to_ot=True,
                              shootout=False)          # A OT win
    ra, rb = gm.league.standings["A"], gm.league.standings["B"]
    # Backfill (1 RW, 1 ROW from retained flags) + OT win (ROW only).
    assert (ra["W"], ra["RW"], ra["ROW"], ra["Points"]) == (3, 1, 2, 6)
    assert (rb["L"], rb["OTL"], rb["Points"]) == (1, 2, 2)
    gm._update_standings_fast(a, b, b, (1, 2), went_to_ot=True,
                              shootout=True)           # B SO win
    assert (rb["W"], rb["RW"], rb["ROW"]) == (1, 0, 0)
    assert ra["OTL"] == 1
    gm._update_standings_fast(a, b, a, (9, 0), preseason=True)
    assert gm.league.standings["A"]["W"] == 3          # untouched


def test_playoff_sort_uses_rw_then_row():
    from playoff_system import PlayoffBracket
    br = PlayoffBracket.__new__(PlayoffBracket)
    # Equal points: more RW seeds higher even with fewer total wins;
    # then ROW breaks the next tie.
    br.league = types.SimpleNamespace(standings={
        "SO-heavy": {"W": 45, "L": 20, "OTL": 10, "RW": 28,
                     "ROW": 34, "Points": 100},
        "Reg-heavy": {"W": 42, "L": 18, "OTL": 16, "RW": 36,
                      "ROW": 40, "Points": 100},
        "OT-heavy": {"W": 44, "L": 20, "OTL": 12, "RW": 36,
                     "ROW": 43, "Points": 100},
    })
    teams = [_stub_team(n) for n in br.league.standings]
    ordered = [t.team_name for t in sorted(teams,
                                           key=br._standings_sort_key)]
    assert ordered == ["OT-heavy", "Reg-heavy", "SO-heavy"]


# ------------------------------------------------- spatial stub teams
class _P:
    def __init__(self, i, pos, ovr=78):
        self.id = i
        self.primary_position = pos
        self.full_name = f"P{i}"
        for a in ("overall", "skating", "shooting", "passing",
                  "faceoffs", "goaltending", "hockey_iq", "discipline",
                  "defense", "puck_control"):
            setattr(self, a, ovr)
        self.jersey_number = i % 90 + 1


class _T:
    def __init__(self, name, base, goalies=2):
        self.team_name = name
        self.roster = []
        self.lineup = {}
        self.tactics = {}
        i = base
        for ln in range(1, 5):
            for role in ("LW", "C", "RW"):
                p = _P(i, role, 84 - ln * 2)
                i += 1
                self.roster.append(p)
                self.lineup[f"F{ln}_{role}"] = p
        for ln in range(1, 4):
            for role, key in (("LD", f"D{ln}_L"), ("RD", f"D{ln}_R")):
                p = _P(i, role, 82 - ln * 2)
                i += 1
                self.roster.append(p)
                self.lineup[key] = p
        for gn in range(1, goalies + 1):
            p = _P(i, "G", 85 if gn == 1 else 82)
            i += 1
            self.roster.append(p)
            self.lineup[f"G{gn}"] = p


def _sim(seed=1):
    from spatial_hockey_engine import SpatialHockeySim
    return SpatialHockeySim(_T("Home", 0), _T("Away", 100), seed=seed,
                            record_stats=False)


def _agents(sim, side):
    return [a for a in sim.agents if a.side == side and a.role != "G"]


# ------------------------------------------------------------ assists
def test_assist_ledger_faceoff_dump_rebound_turnover():
    sim = _sim()
    home, away = _agents(sim, "home"), _agents(sim, "away")
    # Opening faceoff: winner is first touch, draw to D credits him,
    # D -> F makes [winner, D] the chain (secondary, primary).
    winner = sim._last_touch
    assert winner is not None and sim._assist_chain == []
    d = next(a for a in home if a.role in ("LD", "RD")
             and a.side == winner.side)
    sim._gain(d, kind="pass")
    assert sim._assist_chain == [winner]
    f = next(a for a in home if a is not d and a is not winner)
    sim._last_touch = d
    sim._gain(f, kind="pass")
    assert sim._assist_chain == [winner, d]
    # Rebound: f shoots, teammate gathers loose -> [d, f].
    sim._last_touch = f
    g = next(a for a in home if a not in (d, f, winner))
    sim._gain(g, kind="loose")
    # The ledger keeps six touches; the goal credits the last two.
    assert sim._assist_chain[-2:] == [d, f]
    # Opponent gain restarts the ledger (solo turnover = unassisted).
    sim._gain(away[0], kind="loose")
    assert sim._assist_chain == [] and sim._chain_side == "away"
    # Dump retrieval: dumper is a touch for the retriever.
    sim._gain(away[1], kind="pass")
    assert sim._assist_chain == [away[0]]
    sim._last_touch = away[1]           # away[1] dumps it in
    sim._gain(away[2], kind="dump")
    assert sim._assist_chain[-2:] == [away[0], away[1]]
    # Regaining your own loose puck does not wipe or duplicate.
    sim._gain(away[2], kind="loose")
    assert sim._assist_chain[-2:] == [away[0], away[1]]


def test_goal_credits_primary_then_secondary():
    sim = _sim()
    home = _agents(sim, "home")
    scorer, primary, secondary = home[0], home[1], home[2]
    sim._assist_chain = [secondary, primary]
    sim._chain_side = "home"
    sim._goal(scorer, sim.goalies["away"])
    ev = [e for e in sim.event_log if e["type"] == "goal"][-1]
    assert ev["assists"] == [primary.player, secondary.player]
    assert sim.game_stats[primary.pid]["assists"] == 1
    assert sim.game_stats[secondary.pid]["assists"] == 1
    assert sim.game_stats[scorer.pid]["assists"] == 0


# ------------------------------------------------------------- goalies
def test_backup_dressed_line_and_relief_swap():
    sim = _sim()
    # 20 dressed per team incl. backup goalie (bulk parity: 40 lines).
    assert len(sim.game_stats) == 40
    for side in ("home", "away"):
        bak = sim.backup_goalies[side]
        assert bak is not None and not bak.on_ice and bak.toi == 0
        line = sim.game_stats[bak.pid]
        assert all(k in line for k in ec.CANONICAL_STAT_KEYS)
        assert line["shots_against"] == 0 and line["toi"] == 0
    starter = sim.goalies["home"]
    assert sim.swap_goalie("home")
    assert sim.goalies["home"] is not starter
    assert sim.goalies["home"].on_ice and not starter.on_ice
    assert sim.backup_goalies["home"] is starter
    assert any(e["type"] == "goalie_change" for e in sim.event_log)
    # Swap while pulled: relief goalie is the one who returns.
    sim.pull_goalie("home", True)
    assert sim.swap_goalie("home")
    assert not sim.goalies["home"].on_ice
    sim.pull_goalie("home", False)
    assert sim.goalies["home"].on_ice


def test_relief_decision_and_shutout_accounting():
    sim = _sim()
    for a in sim.agents:
        a.player.stats = types.SimpleNamespace(
            games_played=0, saves=0, shots_against=0, goals_against=0,
            wins=0, losses=0, shutouts=0, goals=0, assists=0, shots=0,
            plus_minus=0, hits=0, blocked_shots=0, takeaways=0,
            power_play_goals=0, power_play_assists=0,
            penalties_in_minutes=0, penalties=0)
    home_g = [a for a in sim.agents if a.role == "G" and a.side == "home"]
    away_g = [a for a in sim.agents if a.role == "G" and a.side == "away"]
    starter, relief = home_g[0], home_g[1]
    # Home wins 3-0; starter in for GWG, relief finishes combined SO.
    sim.home_score, sim.away_score = 3, 0
    sim._goal_seq = [("home", 0), ("home", 1), ("home", 2)]
    sim._goal_goalies = [(starter.pid, away_g[0].pid)] * 3
    for a in sim.agents:
        a.toi = 100.0
    relief.toi = 600.0
    sim.backup_goalies["away"].toi = 0.0   # dressed, never played
    sim._flush_season_stats()
    assert starter.player.stats.wins == 1
    assert relief.player.stats.wins == 0          # appearance, no decision
    assert relief.player.stats.games_played == 1
    assert starter.player.stats.shutouts == 0      # combined shutout
    assert relief.player.stats.shutouts == 0
    assert away_g[0].player.stats.losses == 1
    assert sim.backup_goalies["away"].player.stats.games_played == 0
    assert sim.backup_goalies["away"].player.stats.losses == 0


if __name__ == "__main__":
    fns = [(n, f) for n, f in sorted(globals().items())
           if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in fns:
        try:
            fn()
            print(f"PASS {name}")
        except Exception as e:
            failed += 1
            print(f"FAIL {name}: {type(e).__name__}: {e}")
    print(f"{len(fns) - failed}/{len(fns)} PASS")
    sys.exit(1 if failed else 0)
