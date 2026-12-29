"""Lines dressing: fraction-scale overall_rating must not bury a star.

Fixture from footage: healthy 93 (fraction 0.93) vs int 82 -- the 93
must dress first. Injured players dress only when no healthy body
remains. Qt stubbed when PySide6 absent (headless VM).
"""
import os
import sys
import types

try:
    import PySide6  # noqa: F401
except ImportError:
    class _FakeMeta(type):
        def __getattr__(cls, name):
            return 0

    class _FakeMod(types.ModuleType):
        def __getattr__(self, name):
            cls = _FakeMeta(name, (), {"__init__": lambda s, *a, **k: None})
            setattr(self, name, cls)
            return cls

    for _n in ("PySide6", "PySide6.QtWidgets", "PySide6.QtCore",
               "PySide6.QtGui"):
        sys.modules[_n] = _FakeMod(_n)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from native_ui.screens.lines import _player_overall, build_auto_lineup
from native_ui.screens.base import _ovr


class P:
    def __init__(self, pid, pos, ovr, injured=False):
        self.id = pid
        self.full_name = f"P{pid}"
        self.primary_position = pos
        self._ovr = ovr
        self.is_injured = injured

    def overall_rating(self):
        return self._ovr


def test_fraction_overall_rating_scales():
    assert _player_overall(P(1, "C", 0.93)) == 93.0
    assert _player_overall(P(2, "C", 82)) == 82.0
    assert _ovr(P(1, "C", 0.93)) == 93
    assert _ovr(P(2, "C", 82)) == 82


def _roster(star_injured=False):
    players = [P(1, "C", 0.93, injured=star_injured), P(2, "C", 82)]
    pid = 3
    for pos in ("LW", "RW", "LD", "RD"):
        for ovr in (80, 79, 78, 77):
            players.append(P(pid, pos, ovr)); pid += 1
    for ovr in (75, 74, 73, 72, 71, 70):
        players.append(P(pid, "C", ovr)); pid += 1
    players.append(P(pid, "G", 85)); players.append(P(pid + 1, "G", 80))
    return players


def test_fraction_93_starts_over_int_82():
    lineup = build_auto_lineup(_roster())
    assert lineup["C1"].id == 1


def test_injured_star_does_not_start_over_healthy():
    lineup = build_auto_lineup(_roster(star_injured=True))
    assert lineup["C1"].id == 2
