"""A second career in the same session must not see the first one's data.

Module caches keyed by id(league) or by team name outlived their career.
Python reuses addresses, and two fresh careers have pools of the same
size, so a new league could be handed the old league's prospects.
"""
import deployment_policy
import dressing_room
import pipeline_leagues
import trade_market
import trade_storylines
from game_classes import League


def test_a_new_league_starts_with_empty_career_caches():
    deployment_policy.set_team_direction({"Boston Bruins": "seller"})
    pipeline_leagues._TRACKED_CACHE[1] = ("sizes", ["old career player"])
    trade_storylines._STANCE_CACHE["k"] = {"Boston Bruins": "seller"}
    trade_market._perception_cache["k"] = (1.0, "old")
    dressing_room._CLIQUE_CACHE[1] = ("f", [])
    League("National Hockey League")
    assert deployment_policy._DIRECTION_CACHE == {}
    assert pipeline_leagues._TRACKED_CACHE == {}
    assert trade_storylines._STANCE_CACHE == {}
    assert trade_market._perception_cache == {}
    assert dressing_room._CLIQUE_CACHE == {}
