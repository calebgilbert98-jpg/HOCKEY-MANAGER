"""Two men with one name. A new league dealt 183 pairs of them, and both
men of a pair were handed the trophy one of them had won."""
import contextlib
import io
import os
import sys
from collections import Counter
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import prospect_world  # noqa: E402
from game_classes import Player, PlayerPosition  # noqa: E402


def man(first, last):
    return Player(first_name=first, last_name=last, age=17,
                  primary_position=PlayerPosition.CENTER)


def test_a_draft_pool_shares_no_name_with_the_league():
    league = NS(draft_prospects=[man("Owen", "Jordan"), man("Al", "Ek")],
                free_agents=[man("Al", "Ek")], undrafted_pool=[],
                prospect_world_pool=[], season_year=2026, teams=[
                    NS(roster=[man("Owen", "Jordan")], ahl_roster=[],
                       prospects=[], team_name="X")])
    prospect_world.seed_initial(league, 2026)
    names = Counter(
        p.full_name for p in league.prospect_world_pool
        + league.draft_prospects + league.free_agents
        + league.teams[0].roster)
    assert max(names.values()) == 1, names.most_common(3)


def test_only_the_winner_gets_the_trophy():
    from game_manager import GameManager
    with contextlib.redirect_stdout(io.StringIO()):
        gm = GameManager()
        gm._headless_sim = True
        gm.apply_startup_settings({
            "database_size": "Small", "user_team": "Boston Bruins",
            "rng_seed": 4})
        gm.set_user_team("Boston Bruins")
        gm.setup_new_game()
    winner, namesake = gm.league.teams[0].roster[0], gm.league.teams[1].roster[0]
    namesake.first_name, namesake.last_name = winner.first_name, winner.last_name
    gm._calculate_season_awards = lambda men: {
        "Hart Trophy (MVP)": {"name": winner.full_name, "team": "X",
                              "stats": "", "id": winner.id}}
    with contextlib.redirect_stdout(io.StringIO()):
        gm._update_player_reputations()
    import accolades
    have = [repr(getattr(p, "career_accolades", None)) for p in (winner, namesake)]
    assert "hart" in have[0].lower() and "hart" not in have[1].lower()
    assert accolades.season_awards_processed(gm.league, gm.league.season_year)
