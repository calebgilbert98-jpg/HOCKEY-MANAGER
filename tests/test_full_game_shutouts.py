"""Full games credit shutouts: nobody had one all season before."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_fights_every_engine import clubs, gm, play  # noqa: E402,F401


def test_a_full_game_credits_the_shutout(gm, clubs):  # noqa: F811
    home, away = clubs
    nets = [p for t in (home, away) for p in t.roster
            if p.primary_position.value == "G"]
    wanted = had = 0
    for seed in range(60):
        before = sum(p.stats.shutouts for p in nets)
        sim = play(gm, "full", home, away, [], seed)
        credited = sum(p.stats.shutouts for p in nets) - before
        blanks = (sim.home_score == 0) + (sim.away_score == 0)
        assert credited <= blanks
        wanted += blanks
        had += credited
        if wanted >= 3:
            break
    assert wanted and had
