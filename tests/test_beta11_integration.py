"""Beta11 integration fixes: morale seed spread (lane K) and the
entry-draft recap production caller (lane L). Plain asserts, no
fixtures -- runs under pytest or the direct-import harness."""
import json
import random
from types import SimpleNamespace

from game_classes import Player, PlayerPosition


def test_morale_seed_has_spread_and_mean_70():
    random.seed(20261226)
    vals = [Player(f"F{i}", f"L{i}", 20 + i % 18, PlayerPosition.CENTER).morale
            for i in range(400)]
    assert len(set(vals)) > 20, set(vals)
    mean = sum(vals) / len(vals)
    assert 66 <= mean <= 74, mean
    assert all(35 <= v <= 95 for v in vals)
    # Not one word down the whole roster (lane K defect).
    words = {("Elated" if v >= 80 else "Happy" if v >= 60 else
              "Content" if v >= 40 else "Unhappy") for v in vals}
    assert len(words) >= 3, words


def test_persist_draft_grades_builds_recap():
    from draft_night import persist_draft_grades
    random.seed(7)
    league = SimpleNamespace(teams=[], season_year=2027)
    picks = []
    for i in range(64):
        p = Player("Pro", f"Spect{i}", 18, PlayerPosition.CENTER)
        picks.append((f"Team {i % 32}", i + 1, p))
    grades = persist_draft_grades(league, 2027, picks)
    assert grades
    hist = league.draft_recap_history
    assert "2027" in hist, hist.keys()
    recap = hist["2027"]
    assert recap["num_picks"] == 64
    assert recap["draft_type"] == "entry"
    json.dumps(recap)  # must survive the save encoder
    # Idempotent: second persist does not rebuild/duplicate.
    persist_draft_grades(league, 2027, picks)
    assert league.draft_recap_history["2027"] is recap


def test_finishing_the_draft_leaves_a_recap():
    """The production caller: the whole entry draft, not the helper."""
    import contextlib
    import io
    from draft_night import conduct_entry_draft
    from database_generator import (DATABASE_CONFIGURATIONS,
                                    DatabaseGenerator)
    random.seed(7)
    with contextlib.redirect_stdout(io.StringIO()):
        league = DatabaseGenerator(
            DATABASE_CONFIGURATIONS["Small"]).generate_comprehensive_database()
        conduct_entry_draft(league, 2027, seed=7)
    recap = league.draft_recap_history["2027"]
    assert recap["draft_type"] == "entry"
    assert recap["num_picks"] > 32
    assert not league.draft_prospects
