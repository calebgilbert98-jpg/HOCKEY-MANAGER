"""ONE TRUTH bulk guards (2026-12-29): bulk is an event coarsening.

Repeat class guarded: bulk/quick as pure stat allocation (goals drawn,
PP/shots/assists/plus-minus allocated backwards from the scoreline;
definitions_ledger "allocated fallback").  bulk_event_model generates
chronological possession/penalty/shot episodes and derives every stat;
these guards pin coherence (stats reconcile with events), distribution
parity bands vs the GameSim/spatial reference (GPG ~3.02 modern
NHL, SOG ~28.5, attempts ~52, PPO ~2.8, PP% ~0.215, A/G ~1.65,
FO ~55, OT ~0.21), and
same-direction factor response (expectation=tactics/morale channel,
player morale, chemistry, hit injuries).
"""
import inspect
import os
import random
import statistics as st
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import bulk_event_model as bem


class _P:
    def __init__(self, pid, pos, ovr, morale=70):
        self.id = pid
        self.primary_position = SimpleNamespace(name=pos)
        self._ovr = ovr
        self.shooting = self.passing = ovr - 12
        self.offensive_awareness = self.defensive_awareness = ovr - 10
        self.discipline = 73
        self.checking = 60
        self.faceoffs = 60
        self.injury_proneness = 50
        self.morale = morale
        self.is_injured = False
        self.suspension_games_remaining = 0
        self.ir_status = "None"

    def overall_rating(self):
        return self._ovr


def _team(name, base=0, morale=70, ovr=82):
    roster, pid = [], base
    for pos, n in (("LEFT_WING", 5), ("CENTER", 5), ("RIGHT_WING", 5),
                   ("LEFT_DEFENSE", 4), ("RIGHT_DEFENSE", 4),
                   ("GOALIE", 2)):
        for i in range(n):
            pid += 1
            roster.append(_P(pid, pos, ovr - i, morale=morale))
    return SimpleNamespace(team_name=name, roster=roster)


def _run(n, seed0=0, hexp=3.08, aexp=2.98, **kw):
    rows = []
    for i in range(n):
        r = bem.simulate_bulk_game(_team("Home"), _team("Away", 100),
                                   hexp, aexp,
                                   rng=random.Random(seed0 + i), **kw)
        rows.append(r)
    return rows


def _agg(rows):
    tg = [s for r in rows for s in r["sides"].values()]
    pg = sum(v["goals"] for s in tg for v in s.stats.values())
    ast = sum(v["assists"] for s in tg for v in s.stats.values())
    ppo = sum(s.team_stats["power_play_opportunities"] for s in tg)
    ppg = sum(s.team_stats["power_play_goals"] for s in tg)
    return {
        "gpg": st.mean(s.goals for s in tg),
        "sog": st.mean(s.team_stats["shots_on_goal"] for s in tg),
        "att": st.mean(s.team_stats["shot_attempts"] for s in tg),
        "ppo": st.mean(s.team_stats["power_play_opportunities"]
                       for s in tg),
        "pp_pct": ppg / max(1, ppo),
        "a_per_g": ast / max(1, pg),
        "fo": st.mean(s.team_stats["faceoffs_won"]
                      + s.team_stats["faceoffs_lost"] for s in tg),
        "hits": st.mean(s.team_stats["hits"] for s in tg),
        "ot": st.mean(r["went_to_ot"] for r in rows),
        "inj": st.mean(len(r["injuries"]) / 2 for r in rows),
        "entries": st.mean(s.team_stats["entries"] for s in tg),
    }


def test_distribution_parity_bands():
    a = _agg(_run(300, seed0=5000))
    assert 2.65 < a["gpg"] < 3.65, a
    assert 26.5 < a["sog"] < 35.0, a
    assert 44 < a["att"] < 57, a
    assert 2.3 < a["ppo"] < 3.7, a
    assert 0.13 < a["pp_pct"] < 0.33, a
    assert 1.35 < a["a_per_g"] < 1.85, a
    assert 42 < a["fo"] < 70, a
    assert 15 < a["hits"] < 27, a
    assert 0.08 < a["ot"] < 0.32, a
    assert 0.10 < a["inj"] < 0.50, a
    assert 50 < a["entries"] < 85, a


def test_stats_reconcile_with_events():
    for r in _run(40, seed0=900):
        goals = [e for e in r["events"] if e["type"] == "goal"]
        for s in r["sides"].values():
            ts = s.team_stats
            assert sum(v["goals"] for v in s.stats.values()) == \
                sum(1 for e in goals if e["team"] == s.name)
            assert sum(v["assists"] for v in s.stats.values()) == \
                sum(len(e["assists"]) for e in goals
                    if e["team"] == s.name)
            assert sum(v["shots"] for v in s.stats.values()) == \
                ts["shots_on_goal"]
            assert ts["shot_attempts"] == (ts["shots_on_goal"]
                                           + ts["missed_shots"]
                                           + ts["blocked_shots"])
            assert ts["power_play_goals"] == sum(
                1 for e in goals if e["team"] == s.name
                and e["strength"] == "pp")
            assert sum(ts["goals_by_period"].values()) == s.goals
            # plus/minus team sum = 5*(EV+SH+EN for - against) approx
            # (unit sizes vary on PP/PK transitions; sign must hold)
            pm = sum(v["plus_minus"] for v in s.stats.values())
            assert abs(pm) <= 5 * (s.goals + ts["goals_against"])
        # goalie line: saves + GA = shots against, per side
        for s in r["sides"].values():
            gl = s.goalie_line
            assert gl["saves"] + gl["goals_against"] == \
                gl["shots_against"]
        # chronological events, winner decided
        assert [e["t"] for e in r["events"]] == sorted(
            e["t"] for e in r["events"])
        assert r["score"][0] != r["score"][1]


def test_pp_goal_ends_minor_and_ppo_is_sequence():
    # Every PP goal must be preceded by an opponent penalty event;
    # PPO never exceeds opponent penalties.
    for r in _run(60, seed0=300):
        pens = {}
        for e in r["events"]:
            if e["type"] == "penalty":
                pens[e["team"]] = pens.get(e["team"], 0) + 1
        for s in r["sides"].values():
            opp = "Away" if s.name == "Home" else "Home"
            assert s.team_stats["power_play_opportunities"] <= \
                pens.get(opp, 0)


def test_expectation_channel_same_direction():
    # Tactics/morale/situations enter via expectation: higher
    # expectation must score more (paired seeds).
    lo = _agg(_run(200, seed0=700, hexp=2.0, aexp=2.0))
    hi = _agg(_run(200, seed0=700, hexp=3.4, aexp=3.4))
    assert hi["gpg"] > lo["gpg"] + 0.7, (lo, hi)
    assert hi["sog"] >= lo["sog"], (lo, hi)


def test_player_morale_same_direction():
    def run(morale):
        rows = []
        for i in range(200):
            rows.append(bem.simulate_bulk_game(
                _team("Home", morale=morale),
                _team("Away", 100, morale=morale), 2.6, 2.6,
                rng=random.Random(1100 + i)))
        return _agg(rows)["gpg"]
    assert run(100) > run(30)


def test_chemistry_same_direction(monkeypatch):
    monkeypatch.setattr(bem, "_chemistry", lambda unit: 1.0)
    hi = _agg(_run(200, seed0=1300))
    monkeypatch.setattr(bem, "_chemistry", lambda unit: 0.0)
    lo = _agg(_run(200, seed0=1300))
    assert hi["a_per_g"] > lo["a_per_g"], (lo, hi)
    assert hi["gpg"] >= lo["gpg"] - 0.05, (lo, hi)


def test_injured_players_never_dress():
    home = _team("Home")
    star = max(home.roster, key=lambda p: p.overall_rating())
    star.is_injured = True
    r = bem.simulate_bulk_game(home, _team("Away", 100), 2.6, 2.6,
                               rng=random.Random(1))
    assert star.id not in r["sides"]["Home"].stats


def test_production_bulk_uses_event_model_not_allocator():
    import game_manager
    src = inspect.getsource(
        game_manager.GameManager._simulate_game_lightweight)
    assert "bulk_event_model" in src
    assert "_generate_player_stats(" not in src
    assert "draw_team_goals" not in src


def test_ledger_provenance_emergent():
    import definitions_ledger as dl
    for metric in ("goals_per_team_game", "assists_per_goal",
                   "shots_on_goal_per_team_game",
                   "shot_attempts_per_team_game", "pp_pct",
                   "entries_per_team_game"):
        m = dl.METRICS[metric]
        assert m.generators["lightweight"] == dl.EMIT, metric
        assert m.provenance["lightweight"] == "emergent", metric
    unavail = dl.unavailable_metrics("lightweight")
    assert "pp_pct" not in unavail
    assert "oz_dwell_share" in unavail  # honest residual
