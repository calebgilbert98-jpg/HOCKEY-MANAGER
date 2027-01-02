# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Nerve decides the moments people remember (Chris, 2027-01-02)."""
from types import SimpleNamespace as NS

import pytest

import attribute_composites as ac

ALL = ("pressure_player", "composure", "important_matches", "focus",
       "confidence", "consistency")


def man(level=70, **kw):
    traits = {name: level for name in ALL}
    traits.update(kw)
    return NS(id=f"{level}{sorted(kw.items())}", team_name="H", condition=100,
              morale=70, adaptability=70, **traits)


def night(period=3, clock=60.0, home=2, away=2, **kw):
    return NS(home_team=NS(team_name="H"), away_team=NS(team_name="A"),
              home_score=home, away_score=away, period=period, clock=clock,
              player_fatigue={}, **kw)


def shift(player, sim, key="finishing"):
    key = next(k for k, kind in ac._EVENT_KIND.items() if kind == "offense")
    return ac.circumstance_shift(player, key, sim=sim, energy=100.0)


def test_a_moment_grows_late_in_a_close_game_and_in_overtime():
    size = ac.moment_size
    assert size(night(period=1)) == size(night(period=3, clock=900)) == 0
    assert 0 < size(night(clock=400)) < size(night(clock=30)) < 1
    assert size(night(home=2, away=6)) == 0
    assert size(night(home=2, away=4)) < size(night(home=2, away=3))
    assert 1 == size(night(period=4)) < size(night(period=5)) \
        < size(night(period=6))


def test_a_series_on_the_line_is_bigger_than_october():
    p = man()
    league = ac.night_size(p, night())
    game1 = ac.night_size(p, night(is_playoff=True, series_game=1))
    out = ac.night_size(p, night(is_playoff=True, series_stakes={
        "game": 6, "elimination": True}))
    seven = ac.night_size(p, night(is_playoff=True, series_stakes={
        "game": 7, "elimination": True, "game7": True}))
    final = ac.night_size(p, night(is_playoff=True, series_stakes={
        "game": 7, "elimination": True, "game7": True, "final": True}))
    assert league < game1 < out < seven < final


@pytest.mark.parametrize("trait", [t for t in ALL if t != "consistency"])
def test_every_one_of_the_abilities_counts(trait):
    assert ac.nerve_of(man(**{trait: 95})) > ac.nerve_of(man()) \
        > ac.nerve_of(man(**{trait: 40}))


def test_a_consistent_man_sinks_less():
    assert ac.nerve_of(man(50, consistency=95)) > ac.nerve_of(
        man(50, consistency=50))


def test_deep_in_overtime_it_is_focus():
    sharp, tired = man(focus=95), man(focus=45)
    first = ac.nerve_of(sharp) - ac.nerve_of(tired)
    deep = ac.nerve_of(sharp, True) - ac.nerve_of(tired, True)
    assert deep > first


def test_the_same_man_in_game_seven_overtime_and_in_october():
    hero, passenger = man(92), man(45)
    seven = dict(is_playoff=True, series_stakes={
        "game": 7, "elimination": True, "game7": True})

    def gap(**kw):
        return shift(hero, night(**kw)) - shift(passenger, night(**kw))
    quiet = gap(period=1, clock=900)
    late = gap(clock=20)
    early_seven = gap(period=1, clock=900, **seven)
    overtime = gap(period=5, clock=900, **seven)
    assert quiet < late < overtime and quiet < early_seven < overtime
    assert overtime > quiet + 2         # it colours a battle
    assert abs(shift(hero, night(period=9, **seven))) <= 3  # never more


def test_the_player_card_calls_it_big_game_player():
    """Chris, 2027-01-02: it said Important Matches."""
    import pathlib
    root = pathlib.Path(__file__).resolve().parent.parent / "native_ui"
    for page in root.rglob("*.py"):
        text = page.read_text(encoding="utf-8")
        assert "Important Matches" not in text, page.name
    card = (root / "screens" / "player_profile.py").read_text(
        encoding="utf-8")
    assert '("Big Game Player", "important_matches")' in card
