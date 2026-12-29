"""Playoff bracket: empty rounds fail closed, champion crowned, year-2 fresh.

Audit: bracket empty rounds / can crown nobody, automation expires
year2+, bulk advance fails open. Roots: advance_to_next_round treated
an empty round as all-complete (True, pointer moved, 'complete' with
no champion); native projection built PlayoffBracket() with no league
(TypeError swallowed -> empty rounds); _ensure_playoff_bracket reused
last season's crowned bracket forever (no season stamp).
"""
import os
import sys
import types as _types
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _n in ("customtkinter", "tkinter", "tkinter.messagebox",
           "tkinter.filedialog", "tkinter.ttk", "tkinter.font"):
    if _n not in sys.modules:
        _m = _types.ModuleType(_n)
        _m.__getattr__ = lambda n: type(n, (), {"__init__": lambda s, *a, **k: None})
        sys.modules[_n] = _m

from playoff_system import PlayoffBracket  # noqa: E402


class _NS(SimpleNamespace):
    __hash__ = object.__hash__


def _league(fmt="divisional", year=2026):
    divs = [("Atlantic", "Eastern"), ("Metropolitan", "Eastern"),
            ("Central", "Western"), ("Pacific", "Western")]
    teams, standings = [], {}
    for di, (div, conf) in enumerate(divs):
        for i in range(8):
            name = f"{div}{i}"
            teams.append(_NS(team_name=name, division=div, conference=conf,
                             league_name="National Hockey League", roster=[],
                             goals_for=250, goals_against=200))
            standings[name] = {"Points": 120 - di * 2 - i * 3, "W": 50 - i,
                               "GF": 250, "GA": 200}
    return _NS(teams=teams, standings=standings, schedule=[], rivalries=[],
               season_year=year, playoff_format=fmt)


def _crown(bracket):
    for rnd in PlayoffBracket.ROUND_ORDER:
        for s in bracket.playoff_series[rnd]:
            for _ in range(4):
                s.add_game_result(True, {})
        assert bracket.advance_to_next_round(rnd) is True
    return bracket.stanley_cup_champion


def test_both_formats_seed_advance_and_crown():
    for fmt in ("divisional", "conference"):
        b = PlayoffBracket(_league(fmt))
        b.generate_playoff_bracket()
        assert [len(b.playoff_series[r]) for r in
                ("wild_card",)] == [8]
        champ = _crown(b)
        assert champ is not None and b.current_round == "complete"
        assert [len(b.playoff_series[r]) for r in PlayoffBracket.ROUND_ORDER] \
            == [8, 4, 2, 1]


def test_empty_round_advance_fails_closed():
    b = PlayoffBracket(_league())
    assert b.advance_to_next_round("wild_card") is False
    assert b.current_round == "wild_card"
    assert b.advance_to_next_round("stanley_cup_final") is False
    assert b.current_round != "complete"
    assert b.stanley_cup_champion is None


def test_short_round_advance_fails_closed():
    b = PlayoffBracket(_league())
    b.generate_playoff_bracket()
    b.playoff_series["wild_card"] = b.playoff_series["wild_card"][:7]
    for s in b.playoff_series["wild_card"]:
        for _ in range(4):
            s.add_game_result(True, {})
    assert b.advance_to_next_round("wild_card") is False
    assert b.playoff_series["division_semifinals"] == []


def test_projection_fills_round_one():
    b = PlayoffBracket(_league())
    b.build_projection()
    assert len(b.playoff_series["wild_card"]) == 8


def test_year2_regeneration_is_fresh():
    league = _league(year=2026)
    b = PlayoffBracket(league)
    b.generate_playoff_bracket()
    assert b.season_year == 2026
    assert _crown(b) is not None
    league.season_year = 2027
    b.generate_playoff_bracket()  # _ensure path regenerates on stamp mismatch
    assert b.season_year == 2027
    assert b.stanley_cup_champion is None
    assert b.current_round == "wild_card"
    assert len(b.playoff_series["wild_card"]) == 8
    assert _crown(b) is not None


if __name__ == "__main__":
    for _name, _fn in sorted(dict(globals()).items()):
        if _name.startswith("test_"):
            _fn()
            print("ok", _name)
