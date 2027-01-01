"""What the screens print: money, names, who is listed, and how wide."""
import os
import sys
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from game_classes import Contract, Player, PlayerPosition, Team  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _man(first, last, age=25, **more):
    man = Player(first_name=first, last_name=last, age=age,
                 primary_position=PlayerPosition.CENTER)
    man.contract = Contract(salary=2_000_000, years_remaining=1)
    for key, value in more.items():
        setattr(man, key, value)
    return man


def _club(name="Carolina Hurricanes", men=(), league="National Hockey League"):
    club = Team(team_name=name, city="X", division="Metropolitan",
                conference="Eastern")
    club.league_name = league
    club.roster = list(men)
    return club


def _game(club, *others):
    return SimpleNamespace(user_team=club,
                           league=SimpleNamespace(teams=[club, *others]))


@pytest.mark.parametrize("screen", (
    "compare", "roster", "deadline", "trade_block", "contracts",
    "fa_frenzy", "offer_sheets", "waivers", "team"))
def test_money_below_zero(screen):
    import importlib
    money = importlib.import_module(f"native_ui.screens.{screen}")._fmt_money
    assert money(-2_500_000) == "-" + money(2_500_000)
    assert money(-2_500_000).startswith("-$2.5")


def test_farm_clubs_are_not_in_the_lottery():
    from native_ui.screens.base import _lottery_rows
    club = _club(men=[_man("A", "Adams")])
    farm = _club("Chicago Wolves", league="American Hockey League")
    assert len(_lottery_rows(_game(club, farm))) == 1


def test_restricted_men_lead_the_offer_sheet_list():
    from native_ui.screens.base import _rfa_rows
    kid, old = _man("Kid", "Young", 22), _man("Old", "Hand", 36)
    rows = _rfa_rows(_game(_club(men=[kid, old])))
    assert [(man, text[:3]) for man, text in rows] == [
        (kid, "RFA"), (old, "UFA")]


def test_room_state_names_each_man_once():
    from native_ui.screens.base import _room_rows
    low = _man("Dario", "Frei", captaincy="A", morale=30, is_injured=True)
    rows = _room_rows(_game(_club(men=[low, _man("B", "Bell", morale=80)])))
    assert sum(row[0] is low for row in rows) == 1


def test_a_card_drops_whole_parts_to_fit(app):
    from native_ui.screens.base import draft_people_row
    card = draft_people_row(
        {"name": "Alexander Sjostrom", "position": "G", "age": 23,
         "team": "Carolina Hurricanes", "nationality": "Sweden",
         "archetype": "Butterfly Goalie", "personality": "Even-keeled",
         "ambition": "Stanley Cup", "overall": 66, "pot_text": "D+ 68-74",
         "contract_short": "$0.97M"}, badge="watch")
    column = QWidget()
    card.setParent(column)
    column.show()
    wide = card.sizeHint().width() + 50
    for width in (wide, card.minimumSizeHint().width(), wide):
        card.setGeometry(0, 0, width, 60)
        card.show()
        app.processEvents()
        app.processEvents()    # laid out again without the parts
        shown = [w for _l, w, _g in card._spare if not w.isHidden()]
        assert bool(shown) == (width == wide)
        for widget in shown + [card._name]:
            assert widget.width() >= widget.sizeHint().width()
    assert len(shown) == len(card._spare)


def test_a_boy_who_waits_for_the_draft_has_no_contract(app):
    from native_ui.screens.base import people_dict
    boy = _man("Petr", "Cermak", 18, draft_year=2027, drafted_year=0,
               rights_team="", junior_league="CZE-U20",
               team_name="Free Agent")
    card = people_dict(boy)
    assert (card["team"], card["contract_short"]) == ("", "")
    boy.drafted_year = 2027
    assert people_dict(boy)["contract_short"]


def test_another_clubs_man_shows_the_scouts_read():
    from native_ui.screens.base import shown_ovr
    from scouting_profiles import displayed_overall
    own, other = _man("Own", "Man"), _man("Other", "Man")
    club = _club(men=[own])
    assert shown_ovr(own, club) == own.overall_rating()
    assert shown_ovr(other, club) == round(displayed_overall(other, club))


def test_players_read_the_players_patch_notes():
    from native_ui import launcher_content as lc
    notes = lc.player_notes("What's new in Puck Dynasty 0.1.2\n====\n"
                            "0.1.2 (2027-01-01)\n- One.\n- Two.\n\n"
                            "What's new in Puck Dynasty 0.1.1\n====\n"
                            "0.1.1 (2026-12-31)\n- Old.\n")
    assert notes == {"0.1.2": "- One.\n- Two.", "0.1.1": "- Old."}
    latest = lc.latest_release(lc.load_patch_notes())
    assert "tests/" not in latest["body"] and ".py" not in latest["body"]


def test_the_press_is_on_in_a_new_career_and_after_loading():
    from media_system import MediaEngagementLevel, media_system_of
    made = SimpleNamespace(_media_engagement="Minimal")
    assert media_system_of(made).engagement_level \
        is MediaEngagementLevel.MINIMAL
    fresh = SimpleNamespace()    # a game just opened to load a career
    media = media_system_of(fresh)
    assert media is fresh.media_system
    assert media.engagement_level is MediaEngagementLevel.STANDARD
    # Saves from before: off by mistake. Off by choice stays off.
    media.restore_state({"engagement_level": "DISABLED"})
    assert media.engagement_level is MediaEngagementLevel.STANDARD
    media.set_engagement_level("Disabled")
    saved = media.saved_state()
    again = media_system_of(SimpleNamespace())
    again.restore_state(saved)
    assert again.engagement_level is MediaEngagementLevel.DISABLED
