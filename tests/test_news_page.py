"""News: every story reaches the page, and reads like one."""
from types import SimpleNamespace as NS

from headlines import is_move, place_names, trim_news


def test_waiver_moves_go_before_real_news():
    log = [{"story": "Big trade"}] + [
        {"story": f"Club place Man {i} on waivers (x)."} for i in range(200)]
    log += [{"story": "Hat trick"}] * 50
    trim_news(log, cap=240)
    assert len(log) == 240
    assert log[0]["story"] == "Big trade"
    assert sum(is_move(e["story"]) for e in log) == 189


def test_with_few_moves_the_oldest_story_goes():
    log = ["one", "two", "A recall B; C assigned to the AHL", "four"]
    trim_news(log, cap=3)
    assert log == ["two", "A recall B; C assigned to the AHL", "four"]


def test_places_are_cities():
    clubs = [NS(team_name="Buffalo Sabres", city="Buffalo")]
    assert place_names("Out 1 game in Buffalo Sabres.", clubs) == \
        "Out 1 game in Buffalo."
    assert place_names("Buffalo Sabres's goalie", clubs) == \
        "Buffalo Sabres' goalie"


def test_a_story_reads_like_one():
    from native_ui.screens.news import _categorize, plain_story
    raw = "\U0001f4cb Ottawa Senators place Al Bo on waivers (AI demotion)."
    assert plain_story(raw) == ("Ottawa Senators place Al Bo on waivers "
                                "to send him to the farm.")
    assert _categorize(raw) == "Moves"
    assert plain_story("INJURY: cut -- one game") == \
        "Cut \u2014 one game"
    assert plain_story('Said: "FREEFALL: no win"') == 'Said: "no win"'


def test_a_loaded_career_keeps_its_news(tmp_path):
    from game_manager import GameManager
    gm = GameManager.__new__(GameManager)
    gm.news_stories = [{"date": "2027-04-07", "story": "A trade"}]
    gm.news_log = []
    if getattr(gm, "game_manager", None) is None:
        gm.game_manager = gm
    gm._rebuild_news_log_from_stories()
    assert [e["story"] for e in gm.news_log] == ["A trade"]
    src = open("save_load_system.py", encoding="utf-8").read()
    assert "_rebuild_news_log_from_stories" in src
