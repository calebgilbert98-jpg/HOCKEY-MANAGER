"""Claude C, 2027-01-01: two data bugs from the code review.

1. shortlist_system.load_shortlist built every entry in one list
   comprehension, so one bad entry (bad date, missing key) raised for
   the whole file, left the list empty, and the next save wrote only
   the new change over every saved player.
2. season_goals._goal_floor looked for "goals"/"wins"/... in
   season_history rows, which use g/a/gp/w/so/sv/sa, so the "60% of
   last season" floor never applied: a 50-goal scorer could take a
   10-goal target and collect the rewards."""
import json
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import season_goals as sg  # noqa: E402
import shortlist_system as ss  # noqa: E402


def _good(pid):
    return {"player_id": pid, "player_name": f"P{pid}", "category": "watch",
            "notes": "", "priority": 1,
            "date_added": "2026-11-01T10:00:00"}


def _manager(tmp_path, rows):
    path = tmp_path / "shortlist.json"
    path.write_text(json.dumps(rows))
    m = ss.ShortlistManager.__new__(ss.ShortlistManager)
    m.entries, m._unreadable, m.save_key = [], [], None
    m.save_file = str(path)
    m.load_shortlist()
    return m, path


def test_one_bad_entry_keeps_the_rest(tmp_path):
    bad = dict(_good("3"), date_added="not-a-date")
    m, _ = _manager(tmp_path, [_good("1"), bad, _good("2")])
    assert [e.player_id for e in m.entries] == ["1", "2"]


def test_next_save_keeps_every_entry(tmp_path):
    bad = dict(_good("3"), date_added="not-a-date")
    m, path = _manager(tmp_path, [_good("1"), bad, _good("2")])
    m.entries = m.entries[:1]                  # user removes one
    m.save_shortlist()
    saved = json.loads(path.read_text())
    assert {r["player_id"] for r in saved} == {"1", "3"}
    assert not os.path.exists(str(path) + ".tmp")


def _player(rows, goalie=False):
    return NS(season_history=rows, primary_position=NS(value="G"
              if goalie else "C"), position="G" if goalie else "C")


def test_floor_uses_last_season_short_keys():
    p = _player([{"season": 2025, "gp": 82, "g": 20, "a": 30},
                 {"season": 2026, "gp": 80, "g": 50, "a": 40}])
    assert sg._goal_floor(p, "goals") == 30         # 60% of 50
    assert sg._goal_floor(p, "points") == 54        # 60% of 90
    assert sg._goal_floor(p, "games_played") == 50  # absolute wins


def test_traded_player_sums_both_stints():
    p = _player([{"season": 2026, "team": "A", "gp": 40, "g": 20, "a": 5},
                 {"season": 2026, "team": "B", "gp": 42, "g": 25, "a": 5}])
    assert sg._goal_floor(p, "goals") == 27         # 60% of 45


def test_goalie_floors_read_w_so_and_save_pct():
    p = _player([{"season": 2026, "gp": 60, "w": 40, "so": 6,
                  "sv": 1830, "sa": 2000}], goalie=True)
    assert sg._goal_floor(p, "wins") == 24
    assert sg._goal_floor(p, "shutouts") == 3
    assert sg._goal_floor(p, "save_pct") == 890     # absolute floor holds


def test_no_history_keeps_the_absolute_floor():
    assert sg._goal_floor(_player([]), "goals") == 10
