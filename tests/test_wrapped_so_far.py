"""Season Wrapped before the end, and the journal's plain words."""
from datetime import date
from types import SimpleNamespace as NS

from native_ui.screens.decision_journal import pick_words, plain
from native_ui.screens.wrapped_so_far import moments, nights_of, tally

US, THEM = NS(team_name="Us"), NS(team_name="Them")


def _game(day, home, away, hs, as_, ot=False):
    return {"date": date(2026, 10, day), "home_team": home,
            "away_team": away, "home_score": hs, "away_score": as_,
            "winner": home if hs > as_ else away, "overtime": ot}


def test_nights_and_moments():
    nights = nights_of("Us", [
        _game(1, US, THEM, 5, 1), _game(3, THEM, US, 1, 2, ot=True),
        _game(5, US, THEM, 2, 6), _game(7, THEM, US, 4, 3, ot=True),
        _game(8, THEM, NS(team_name="Else"), 9, 0)])
    assert [n[4] for n in nights] == ["W", "W", "L", "OTL"]
    told = {m[0]: m[1] for m in moments(nights)}
    assert told["Best night"] == "5-1"
    assert told["Worst night"] == "2-6"
    assert told["Wildest game"] == "8 goals"
    assert told["Longest winning run"] == "2 games"
    assert told["Past sixty minutes"] == "1 of 2"
    assert tally(nights, 1) == {"Them": [2, 1, 1, 12, 12]}
    assert moments([]) == []


def test_journal_words():
    assert plain("12 GP \u00b7 3G 4A 7P (0.58 P/GP) \u00b7 now Us") == \
        "3 goals, 4 assists in 12 games, now with Us"
    assert plain("0 GP \u00b7 0G 0A 0P") == "hasn't played"
    assert pick_words("2029 R4 (Them)") == "4th round, 2029 (Them)"


def test_every_face_is_whole_and_staff_look_their_age():
    from native_ui.screens.base import _OLDER, portrait_file
    import os
    for i in range(40):
        name = os.path.basename(portrait_file(NS(id=str(i), role="x")))
        assert int("".join(c for c in name if c.isdigit())) in _OLDER
    man = NS(id="7", stats=NS())
    assert portrait_file(man) == portrait_file(man)


def test_an_eighteen_year_old_has_no_veterans_face():
    import os
    from types import SimpleNamespace as NS
    from native_ui.screens.base import _OLDER, portrait_file

    def number(age, i):
        name = os.path.basename(portrait_file(NS(id=str(i), age=age)))
        return int("".join(c for c in name if c.isdigit()))
    assert not {number(18, i) for i in range(80)} & _OLDER
    assert {number(33, i) for i in range(80)} & _OLDER
    # Everyone who had a young face keeps it.
    for i in range(80):
        if number(33, i) not in _OLDER:
            assert number(18, i) == number(33, i)
