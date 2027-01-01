"""Watched-game injuries lane (2026-12-28): spatial games must injure
at the bulk rate and injured/IR/LTIR players must not dress.

Regression guard for the functional-audit finding: watched/spatial
games had zero injuries and dressed injured/LTIR players because
spatial_hockey_engine never called injury_data and _build_units
never filtered eligibility.
"""
import os, random, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from spatial_hockey_engine import SpatialHockeySim


class P:
    def __init__(self, i, pos, ovr=78):
        self.id = i; self.primary_position = pos; self.full_name = f"P{i}"
        self.overall = ovr; self.skating = ovr; self.shooting = ovr
        self.defense = ovr; self.puck_control = ovr; self.faceoffs = ovr
        self.goaltending = ovr; self.jersey_number = i % 90 + 1
        self.hockey_iq = ovr; self.discipline = ovr
        self.age = 27; self.is_injured = False; self.ir_status = "None"
        self.games_remaining_injured = 0


class T:
    def __init__(self, name, base):
        self.team_name = name; self.roster = []; self.lineup = {}; i = base
        for ln in range(1, 5):
            for role in ("LW", "C", "RW"):
                p = P(i, role, 84 - ln * 2); i += 1
                self.roster.append(p); self.lineup[f"F{ln}_{role}"] = p
        for ln in range(1, 4):
            for role, key in (("LD", f"D{ln}_L"), ("RD", f"D{ln}_R")):
                p = P(i, role, 82 - ln * 2); i += 1
                self.roster.append(p); self.lineup[key] = p
        for k in range(2):
            g = P(i, "G", 85 - k); i += 1
            self.roster.append(g); self.lineup[f"G{k+1}"] = g
        for k in range(4):  # healthy scratches
            p = P(i, ("LW", "C", "RW", "LD")[k], 70); i += 1
            self.roster.append(p)


def _completed(sim):
    sim.done = True; sim.period = 3; sim.clock = 0
    sim.home_score = 3; sim.away_score = 2
    sim.run_game(max_t=0)
    return sim


def test_injured_and_ltir_do_not_dress():
    h, a = T("Home", 0), T("Away", 100)
    h.lineup["F1_C"].is_injured = True
    h.lineup["F1_C"].games_remaining_injured = 9
    h.lineup["G1"].is_injured = True
    h.lineup["G1"].ir_status = "LTIR"
    a.lineup["D1_L"].ir_status = "IR"
    sim = SpatialHockeySim(h, a, seed=1, record_stats=False)
    dressed = {ag.pid for ag in sim.agents}
    assert h.lineup["F1_C"].id not in dressed
    assert h.lineup["G1"].id not in dressed
    assert a.lineup["D1_L"].id not in dressed
    # Healthy backup starts; no duplicate agent for the same player.
    assert sim.goalies["home"].pid == h.lineup["G2"].id
    assert len(sim.agents) == len({ag.pid for ag in sim.agents})


def test_watched_injury_rate_matches_bulk():
    random.seed(7)
    inj, games = 0, 200
    for n in range(games):
        h, a = T("Home", 0), T("Away", 100)
        sim = _completed(SpatialHockeySim(h, a, seed=n))
        hurt = [p for p in h.roster + a.roster if p.is_injured]
        inj += len(hurt)
        for p in hurt:  # same ledger bulk writes
            assert p.games_remaining_injured >= 1
            assert p.injury_history and p.injury_history[-1]["games"] >= 1
        # Victims were dressed, and the event is in the shared logs.
        if hurt:
            assert any(e["event"] == "Injury"
                       for e in sim.notable_events)
            assert any(ev["type"] == "injury" for ev in sim.event_log)
    rate = inj / (2 * games)
    # The same two clubs in bulk games, where injuries come from hits.
    import bulk_event_model
    bulk_games = 300
    bulk = sum(len(bulk_event_model.simulate_bulk_game(
        T("Home", 0), T("Away", 100), 3.0, 3.0)["injuries"])
        for _ in range(bulk_games)) / (2 * bulk_games)
    assert 0.22 <= rate <= 0.42, rate
    assert abs(rate - bulk) < 0.10, (rate, bulk)


def test_exhibition_and_truncated_games_do_not_injure():
    random.seed(3)
    for _ in range(50):  # record_stats=False: preseason/QA
        h, a = T("Home", 0), T("Away", 100)
        _completed(SpatialHockeySim(h, a, seed=1, record_stats=False))
        assert not any(p.is_injured for p in h.roster + a.roster)
    for _ in range(50):  # truncated: period 3, clock left
        h, a = T("Home", 0), T("Away", 100)
        sim = SpatialHockeySim(h, a, seed=1)
        sim.done = True; sim.period = 3; sim.clock = 600
        sim.home_score = 3; sim.away_score = 2
        sim.run_game(max_t=0)
        assert not any(p.is_injured for p in h.roster + a.roster)


def test_injury_roll_idempotent():
    random.seed(11)
    h, a = T("Home", 0), T("Away", 100)
    sim = _completed(SpatialHockeySim(h, a, seed=1))
    first = sum(1 for p in h.roster + a.roster if p.is_injured)
    assert sim._roll_watched_injuries() == []
    assert sum(1 for p in h.roster + a.roster if p.is_injured) == first
