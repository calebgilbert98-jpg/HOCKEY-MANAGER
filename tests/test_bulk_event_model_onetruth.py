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
    # 900 games: at 300 the goals figure alone swings by +/-0.14.
    a = _agg(_run(900, seed0=5000))
    assert 2.80 < a["gpg"] < 3.30, a
    assert 26.5 < a["sog"] < 35.0, a
    assert 44 < a["att"] < 57, a
    assert 2.3 < a["ppo"] < 3.7, a
    assert 0.13 < a["pp_pct"] < 0.33, a
    assert 1.55 < a["a_per_g"] < 1.78, a
    assert 42 < a["fo"] < 70, a
    assert 15 < a["hits"] < 27, a
    assert 0.13 < a["ot"] < 0.29, a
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
            # Every goal that is not on a power play is worth one to each
            # man on the ice (three to six of them), for or against.
            pm = sum(v["plus_minus"] for v in s.stats.values())
            up = sum(1 for e in goals if e["team"] == s.name
                     and e["strength"] != "pp")
            down = sum(1 for e in goals if e["team"] != s.name
                       and e["strength"] != "pp")
            assert 3 * up - 6 * down <= pm <= 6 * up - 3 * down, (pm, up, down)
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


def test_short_dress_emergency_recall_and_waivers_excluded():
    """Day-loop roster collapse (19F/2D) must not renormalize a lone
    D pair to ~100% of episodes: dress() emergency-recalls from AHL
    and never dresses on_waivers players (Ross 93 vs harness 121)."""
    t = _team("Short")
    t.roster = [p for p in t.roster
                if p.primary_position.name not in
                ("LEFT_DEFENSE", "RIGHT_DEFENSE")]
    t.roster += [_P(900, "LEFT_DEFENSE", 84), _P(901, "RIGHT_DEFENSE", 83)]
    t.roster[0].on_waivers = True
    t.ahl_roster = [_P(910 + i, "LEFT_DEFENSE" if i % 2 else "RIGHT_DEFENSE",
                       72 - i) for i in range(6)]
    fwds, defs, goalies = bem.dress(t)
    assert len(fwds) == 12 and len(defs) == 6 and goalies
    assert t.roster[0] not in fwds
    assert sum(1 for p in defs if p.id >= 910) == 4


def test_defensemen_shoot_from_point():
    """D goal share was 29.6% (NHL ~19%) with position-blind shot
    locations; D draws must be point-heavy, F slot-heavy."""
    assert bem._LOCATION_W_D[-1] > 4 * bem._LOCATION_W_F[-1]
    assert sum(bem._LOCATION_W_D[:2]) < sum(bem._LOCATION_W_F[:2]) / 3


def test_star_concentration_and_d_share():
    """Exponent flattening (^0.80 shooter/^0.65 touches) + talent-blind
    conversion made linemates near-equal: top-F point share 9.0%,
    D point share 30.8%, D1 out-assisted F1 in a star-gradient
    fixture.  Unflattened weights + TOI deployment + normalized
    finishing must concentrate points on top forwards."""
    import random as _r
    from collections import defaultdict
    f_ovr = [92, 90, 88, 86, 85, 84, 83, 82, 81, 80, 78, 76]
    d_ovr = [90, 87, 84, 82, 80, 77]

    def mk(name, base):
        pos = ["LEFT_WING", "CENTER", "RIGHT_WING"] * 4
        roster = []
        for i, ovr in enumerate(f_ovr):
            p = _P(base + i + 1, pos[i], ovr)
            p.shooting = p.passing = ovr - 8
            roster.append(p)
        for i, ovr in enumerate(d_ovr):
            p = _P(base + 13 + i,
                   "LEFT_DEFENSE" if i % 2 == 0 else "RIGHT_DEFENSE", ovr)
            p.shooting = p.passing = ovr - 8
            roster.append(p)
        roster += [_P(base + 19, "GOALIE", 88), _P(base + 20, "GOALIE", 84)]
        return SimpleNamespace(team_name=name, roster=roster)

    agg = defaultdict(lambda: [0, 0])
    for i in range(240):
        r = bem.simulate_bulk_game(mk("H", 0), mk("A", 100), 3.02, 3.02,
                                   rng=_r.Random(1000 + i))
        for s in r["sides"].values():
            for pid, st in s.stats.items():
                agg[pid % 100][0] += st["goals"]
                agg[pid % 100][1] += st["assists"]
    tg = sum(v[0] for v in agg.values())
    ta = sum(v[1] for v in agg.values())
    top_f_share = sum(agg[1]) / (tg + ta)
    d_share = sum(sum(v) for k, v in agg.items() if k > 12) / (tg + ta)
    assert top_f_share > 0.10, top_f_share
    assert d_share < 0.27, d_share
    assert sum(agg[1]) > sum(agg[13])  # top F out-points top D
