"""Claude C (2027-01-01), Caleb's ruling: the Standings playoff views
follow the bracket's rule (top 3 per division + 2 wild cards per
conference), not top 8 by conference points.

The old Playoff Picture took the top 8 of each conference, so a strong
division's 5th team showed as in while a weak division's 3rd team,
which the bracket takes, showed as out."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    import PySide6  # noqa: F401
except ImportError:  # local runs without Qt: the repo's stub is enough
    sys.path.insert(0, os.path.join(ROOT, "qtstub"))

import native_ui.screens.standings as st  # noqa: E402


def _row(name, conf, div, pts):
    return {"name": name, "conf": conf, "division": div, "pts": pts,
            "w": pts // 2, "l": 0, "otl": 0, "gp": 10, "rw": 0, "row": 0,
            "diff": 0, "gf": 0}


def _league():
    rows = []
    # Eastern: Atlantic is strong (100..86), Metropolitan weak (60..46).
    for i in range(8):
        rows.append(_row(f"A{i}", "Eastern", "Atlantic", 100 - 2 * i))
        rows.append(_row(f"M{i}", "Eastern", "Metropolitan", 60 - 2 * i))
    for i in range(8):
        rows.append(_row(f"C{i}", "Western", "Central", 90 - 2 * i))
        rows.append(_row(f"P{i}", "Western", "Pacific", 89 - 2 * i))
    return rows


def test_playoff_picture_is_the_bracket():
    got = st._standings_view_teams(_league(), "Playoff Picture", 16,
                                   "divisional")
    east = {r["name"] for r in got if r["conf"] == "Eastern"}
    # Top 3 of each division, then the 2 best of the rest (A3, A4).
    assert east == {"A0", "A1", "A2", "M0", "M1", "M2", "A3", "A4"}
    assert "A5" not in east          # top-8-by-points would have taken it
    labels = {r["name"]: r["berth"] for r in got}
    assert labels["A0"] == "ATLA1" and labels["M2"] == "METR3"
    assert labels["A3"] == "WC1" and labels["A4"] == "WC2"
    assert len(got) == 16


def test_wild_card_race_lists_everyone_outside_division_berths():
    got = st._standings_view_teams(_league(), "Wild Card Race", 16,
                                   "divisional")
    east = [r for r in got if r["conf"] == "Eastern"]
    assert [r["name"] for r in east][:3] == ["A3", "A4", "A5"]
    assert {r["name"]: r["berth"] for r in east}["A3"] == "WC1"
    assert {r["name"]: r["berth"] for r in east}["A5"] == ""
    assert not any(r["name"] in ("A0", "M0", "M2") for r in east)


def test_conference_format_keeps_top_eight():
    got = st._standings_view_teams(_league(), "Playoff Picture", 16,
                                   "conference")
    east = {r["name"] for r in got if r["conf"] == "Eastern"}
    assert east == {f"A{i}" for i in range(8)}
