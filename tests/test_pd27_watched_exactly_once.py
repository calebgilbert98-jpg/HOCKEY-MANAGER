"""PD-27 guards: spatial shootout completion + watched exactly-once.

Lane I (v94) fixed the truncated-tied-game shootout and guarded it in
test_laneI_chatgpt_findings.py. Missing then, added here:

1. Shootout early clinch stops the WHOLE shootout (the old bare
   ``break`` only left the round loop, so 20/200 probed shootouts
   took an attempt after the result was mathematically final).
2. Sudden death is unlimited (the old rnd>20 cap truncated a tied
   shootout and awarded it to "away" by default).
3. Shootout/finalize is idempotent; a tied period-5 state is not
   a final.
4. Watched result applied exactly once through
   native_ui.screens.watch._finish_sim: double-finish, already-
   watched schedule entry (save/load straddling the horn), failed
   record (retryable, nothing applied), and incomplete game
   (never recorded, entry left un-watched) paths.
"""
import os
import sys
import types
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from spatial_hockey_engine import SpatialHockeySim  # noqa: E402
from test_watched_injuries import T  # noqa: E402


def _so_sim(seed=1):
    sim = SpatialHockeySim(T("Home", 0), T("Away", 100), seed=seed,
                           record_stats=False)
    sim.period, sim.clock = 4, 0.0
    sim.home_score = sim.away_score = 2
    return sim


def _attempts(sim):
    return [e for e in sim.event_log
            if e.get("type") == "shootout_attempt"]


def test_shootout_stops_at_clinch_no_extra_attempts():
    for seed in range(60):
        sim = _so_sim(seed)
        assert sim.run_game(max_t=0)["final"] is True
        goals = {"home": 0, "away": 0}
        taken = {"home": 0, "away": 0}
        atts = _attempts(sim)
        assert atts, seed
        for i, e in enumerate(atts):
            side = "home" if e["team"] == sim.home_name else "away"
            taken[side] += 1
            goals[side] += bool(e.get("scored"))
            if e.get("round", 0) <= 3:
                rem = {s: 3 - taken[s] for s in goals}
                decided = (goals["home"] > goals["away"] + rem["away"]
                           or goals["away"]
                           > goals["home"] + rem["home"])
                assert not decided or i == len(atts) - 1, (
                    seed, i, atts)
        assert sim.home_score != sim.away_score


def test_shootout_sudden_death_not_truncated_at_round_20():
    sim = _so_sim()
    # Miss everything through round 25, home scores in round 26.
    script = iter([0.99] * 50 + [0.0, 0.99])
    sim.rng_streams["shootout"] = types.SimpleNamespace(
        random=lambda: next(script))
    assert sim.run_game(max_t=0)["final"] is True
    atts = _attempts(sim)
    assert max(e["round"] for e in atts) == 26
    assert sim._so_winner == "home"
    assert (sim.home_score, sim.away_score) == (3, 2)


def test_shootout_finalize_idempotent():
    sim = _so_sim(seed=6)
    sim.run_game(max_t=0)
    state = (sim.home_score, sim.away_score, len(_attempts(sim)),
             sim._so_winner)
    sim.run_game(max_t=0)
    sim._shootout()  # direct re-entry must also be a no-op
    sim._finalize_if_complete()
    assert (sim.home_score, sim.away_score, len(_attempts(sim)),
            sim._so_winner) == state


def test_tied_period5_is_not_final():
    sim = _so_sim()
    sim.period, sim.clock = 5, 0.0
    assert sim.is_complete() is False
    # Non-playoff: finalize resolves it via a real shootout.
    assert sim._finalize_if_complete() is True
    assert sim.home_score != sim.away_score
    playoff = SpatialHockeySim(T("Home", 0), T("Away", 100), seed=1,
                               record_stats=False, is_playoff=True)
    playoff.period, playoff.clock = 5, 0.0
    playoff.home_score = playoff.away_score = 2
    assert playoff.is_complete() is False
    assert playoff._finalize_if_complete() is False
    assert playoff._so_winner is None


# ------------------------------------------------------------------
# Watched exactly-once through _finish_sim
# ------------------------------------------------------------------

def _watch_module():
    from native_ui.screens import watch
    watch._watch["finish_alert"] = None
    return watch


class _FakeGM:
    def __init__(self, fail_record=False):
        self.current_date = date(2026, 10, 10)
        self.entry = {"date": self.current_date,
                      "home_team": "Home", "away_team": "Away"}
        self.league = types.SimpleNamespace(schedule=[self.entry])
        self.user_team = None
        self.fail_record = fail_record
        self.records = self.credits = self.narratives = 0

    def _process_single_game_result(self, *a, **k):
        if self.fail_record:
            raise RuntimeError("boom")
        self.records += 1

    def _credit_nhl_games_played(self, *a, **k):
        self.credits += 1

    def _narrative_postgame(self, *a, **k):
        self.narratives += 1


def _fake_sim(complete=True):
    return types.SimpleNamespace(
        is_complete=lambda: complete, period=3, preseason=False,
        game_log=[], notable_events=[], event_log=[],
        game_stats={}, team_stats={})


def _finish(watch, gm, sim, hs=3, aws=2):
    watch._finish_sim(gm, sim, "Home", "Away", hs, aws, 3,
                      gm.current_date)


def test_watched_finish_applies_exactly_once_on_double_fire():
    watch = _watch_module()
    gm, sim = _FakeGM(), _fake_sim()
    _finish(watch, gm, sim)
    _finish(watch, gm, sim)  # double-fire / retry after success
    assert (gm.records, gm.credits, gm.narratives) == (1, 1, 1)
    assert gm.entry["watched"] is True
    assert gm.entry["watched_home_score"] == 3


def test_watched_finish_noop_when_entry_already_watched():
    # Save/load or replay straddling the horn: a FRESH sim object
    # (no in-process token) finishing an already-watched entry must
    # not re-apply standings/stats/GP/narrative.
    watch = _watch_module()
    gm = _FakeGM()
    gm.entry["watched"] = True
    _finish(watch, gm, _fake_sim())
    assert (gm.records, gm.credits, gm.narratives) == (0, 0, 0)


def test_watched_finish_failure_applies_nothing_and_stays_retryable():
    watch = _watch_module()
    gm, sim = _FakeGM(fail_record=True), _fake_sim()
    _finish(watch, gm, sim)
    assert (gm.records, gm.credits, gm.narratives) == (0, 0, 0)
    assert not gm.entry.get("watched")
    assert watch._watch["finish_alert"]  # loud, not silent
    gm.fail_record = False
    _finish(watch, gm, sim)  # retry after failure: applies once
    _finish(watch, gm, sim)
    assert (gm.records, gm.credits, gm.narratives) == (1, 1, 1)
    assert gm.entry["watched"] is True


def test_watched_incomplete_game_never_recorded():
    watch = _watch_module()
    gm, sim = _FakeGM(), _fake_sim(complete=False)
    _finish(watch, gm, sim, hs=2, aws=2)
    assert (gm.records, gm.credits, gm.narratives) == (0, 0, 0)
    assert not gm.entry.get("watched")
    assert "incomplete" in watch._watch["finish_alert"]
