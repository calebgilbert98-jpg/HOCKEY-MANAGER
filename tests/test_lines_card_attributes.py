"""Edit Lines: the same five attributes per position, in the same order,
at every window size (Chris's list, board PD-100)."""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

ORDER = {
    "C": ["Faceoffs", "Passing", "Defensive Awareness", "Checking",
          "Hockey IQ"],
    "LW": ["Shot Accuracy", "One Timer", "Speed", "Off The Puck",
           "Forechecking"],
    "RD": ["Defensive Awareness", "Checking", "Passing", "Skating",
           "Shot Blocking"],
    "G": ["Reflexes", "Positioning", "Rebound Control", "Glove Hand",
          "Puck Handling"],
}
ORDER["RW"], ORDER["LD"] = ORDER["LW"], ORDER["RD"]


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


def real_player(pos):
    """A real Player, so a misspelt field shows up as a missing number."""
    from game_classes import Player, PlayerPosition
    want = {"C": "CENTER", "LW": "LEFT_WING", "RW": "RIGHT_WING",
            "LD": "LEFT_DEFENSE", "RD": "RIGHT_DEFENSE", "G": "GOALIE"}[pos]
    where = getattr(PlayerPosition, want)
    return Player("Test", "Player", 25, where)


@pytest.mark.parametrize("pos", sorted(ORDER))
def test_five_named_attributes_in_order(pos):
    from native_ui.screens import lines
    p = real_player(pos)
    got = lines.card_attributes(p)
    assert [name for _s, name, _f in got] == ORDER[pos]
    for _short, name, field in got:
        assert hasattr(p, field), f"{name}: no {field} on a player"


@pytest.mark.parametrize("height,kind", [(158, "_AttrCell"), (300, "_AttrBar")])
def test_all_five_show_on_short_and_tall_cards(app, height, kind):
    from native_ui.screens import lines
    p = SimpleNamespace(
        id="p", full_name="Test Player", age=26, games_played=0, points=0,
        primary_position=SimpleNamespace(value="LW"), jersey_number=9,
        overall=0.8, is_injured=False, shooting_accuracy=70, one_timer=71,
        speed=72, off_the_puck=73, forechecking=74)
    p.overall_rating = lambda: 80
    slot = [c for c in vars(lines).values() if isinstance(c, type)
            and hasattr(c, "BARS_FROM")][0]("LW1", "Left wing")
    slot.resize(260, height)
    slot.show()
    slot.set_player(p)          # filled after it has its size
    app.processEvents()
    shown = [w for k in (lines._AttrCell, lines._AttrBar)
             for w in slot.findChildren(k) if w.isVisible()]
    assert [w.toolTip() for w in shown] == [
        "Shot Accuracy 70", "One Timer 71", "Speed 72", "Off The Puck 73",
        "Forechecking 74"]
    assert {type(w).__name__ for w in shown} == {kind}
    assert slot.minimumSizeHint().height() <= height
