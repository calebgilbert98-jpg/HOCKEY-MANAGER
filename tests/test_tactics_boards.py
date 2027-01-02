"""Systems drawn on the ice, and who they suit."""
import os
from types import SimpleNamespace as NS

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tactics as tx
from native_ui.widgets.system_board import SHAPES, STRETCH, SystemBoard


def test_every_system_has_a_drawing_on_its_own_ice():
    for cat, catalog in tx.CATALOGS.items():
        x0, x1 = STRETCH[cat]
        for key in catalog:
            spots, moves = SHAPES[key]
            assert len(spots) == len(moves) == (4 if cat == "pk" else 5), key
            for x, y in spots + [m for m in moves if m]:
                assert x0 <= x <= x1 and 0 < y < 85, key


def test_a_board_paints():
    from PySide6.QtWidgets import QApplication
    _app = QApplication.instance() or QApplication([])
    for cat, key in (("pk", "diamond"), ("ozone", "oz_rush"), ("pp", "?")):
        board = SystemBoard(cat, key)
        board.resize(200, 150)
        assert not board.grab().isNull()


def test_a_fast_man_suits_the_rush_better():
    from native_ui.screens.tactics_boards import squad_suit, suit
    wants = tx.CATALOGS["ozone"]["oz_rush"]["wants"]
    good = NS(**{a: 95 if w > 1 else 5 for a, w in wants.items()})
    bad = NS(**{a: 5 if w > 1 else 95 for a, w in wants.items()})
    plan = {"ozone": "oz_rush"}
    assert suit(good, plan) > 90 and suit(bad, plan) < 10
    assert suit(bad, plan) < squad_suit([good, bad], plan) < suit(good, plan)
    assert squad_suit([], plan) == 50


def test_deal_words():
    from native_ui.screens.finances import _season_words, _years_words
    assert _season_words(2029) == "2029-30"
    assert _years_words(1) == "ends this summer"
    assert _years_words(3) == "3 years left"
