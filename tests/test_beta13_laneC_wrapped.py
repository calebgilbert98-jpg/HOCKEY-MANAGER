"""Beta13 lane C: Season Wrapped 8-card trim + honest low + prompt paths.

Chris bounce adopted: ~8 cards (was 14, redundant merged, values
kept traced), honest-low card, prompt on every advance path.
Fictional club/players only. Offscreen Qt.
"""
import os
import sys
from datetime import date, timedelta
from types import SimpleNamespace as NS

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PUCK_DYNASTY_NO_MODAL", "1")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from PySide6.QtWidgets import QApplication  # noqa: E402
app = QApplication.instance() or QApplication([])

from native_ui.screens import season_wrapped as sw  # noqa: E402

EXPECTED = ["cover", "record", "top_scorer", "breakout",
            "biggest_win", "honest_low", "front_office", "identity"]


def _player(name, pos, gp, g, a, prior=None, w=0, sv=0, sa=0, ga=0,
            so=0, ovr=80):
    st = NS(games_played=gp, goals=g, assists=a, wins=w, losses=0,
            saves=sv, shots_against=sa, goals_against=ga, shutouts=so)
    # Beta14 lane D: Wrapped is completed-season only, so the fixture
    # is an archived 2026 season -- player lines come from the
    # season_history stint (club abbr ZEB), not live stats.
    hist = [{"season": 2026, "team": "ZEB", "gp": gp, "g": g, "a": a,
             "w": w, "l": 0, "sv": sv, "sa": sa, "ga": ga, "so": so}]
    if prior:
        hist.append({"season": 2025, "team": "ZZZ", "gp": prior[1],
                     "g": prior[0] // 2, "a": prior[0] - prior[0] // 2,
                     "w": 0, "l": 0, "sv": 0, "sa": 0, "ga": 0, "so": 0})
    zero = NS(games_played=0, goals=0, assists=0, wins=0, losses=0,
              saves=0, shots_against=0, goals_against=0, shutouts=0)
    return NS(full_name=name, primary_position=NS(value=pos), stats=st,
              playoff_stats=zero, season_history=hist,
              id=abs(hash(name)) % 99999,
              overall_rating=lambda ovr=ovr: ovr, fan_sentiment=72.0)


def _game():
    roster = [
        _player("Zed Alpha", "C", 82, 40, 55, prior=(60, 80), ovr=91),
        _player("Yara Beta", "LW", 80, 45, 30, prior=(70, 82), ovr=88),
        _player("Wyn Delta", "G", 60, 0, 2, w=38, sv=1700, sa=1850,
                ga=150, so=5, ovr=90),
    ]
    mine = NS(team_name="Zebra Falls Yetis", division="Imaginary",
              wins=50, losses=24, ot_losses=8, roster=roster,
              ahl_roster=[], prospects=[],
              league_name="National Hockey League",
              board_confidence=82.0, fan_sentiment=72.0)
    others = [NS(team_name=f"Fiction Club {i}", division="Imaginary",
                 wins=30 + i, losses=40 - i, ot_losses=5, roster=[],
                 ahl_roster=[], prospects=[],
                 league_name="National Hockey League")
              for i in range(7)]
    seq = (["W"] * 6 + ["L"] * 3 + ["W", "OTL"] * 5 + ["L"] * 2
           + ["W"] * 4 + ["L"] + ["W"] * 55)[:82]
    results, d = [], date(2026, 10, 5)
    for i, o in enumerate(seq):
        opp = "Fiction Club 1" if i < 10 else f"Fiction Club {i % 7}"
        gf, ga = (9, 1) if i == 0 else (4, 2) if o == "W" else \
            (2, 3) if o == "OTL" else (0, 4) if i == 7 else (1, 4)
        if i == 0:
            opp = "Fiction Club 0"
        results.append({"date": d + timedelta(days=i * 2),
                        "home_team": mine.team_name, "away_team": opp,
                        "home_score": gf, "away_score": ga,
                        "overtime": o == "OTL", "shootout": False,
                        "preseason": False})
    for i, t in enumerate(others):
        for j in range(20):
            results.append({"date": date(2026, 10, 6) + timedelta(days=j),
                            "home_team": t.team_name,
                            "away_team": others[(i + 1) % 7].team_name,
                            "home_score": 3, "away_score": 2,
                            "overtime": False, "shootout": False,
                            "preseason": False})
    league = NS(teams=[mine] + others, season_year=2027, free_agents=[],
                draft_recap_history={},
                playoff_bracket=NS(stanley_cup_champion=None))
    standings = [{"team": mine.team_name, "w": 50, "l": 24, "otl": 8,
                  "pts": 108, "rank": 1}] + [
        {"team": o.team_name, "w": o.wins, "l": o.losses,
         "otl": o.ot_losses, "pts": 2 * o.wins + o.ot_losses,
         "rank": i + 2} for i, o in enumerate(others)]
    record = {"year": 2026, "champion": None, "runner_up": None,
              "series_score": None, "presidents_trophy": mine.team_name,
              "awards": {}, "standings": standings}
    gm = NS(user_team=mine, current_date=date(2027, 9, 20),
            game_results=results, trade_history=[],
            career=NS(board=NS(confidence=82, expectation="contend")),
            league_history=NS(seasons=[record]), league=league)
    return NS(game_manager=gm, user_team=mine, league=league)


def test_eight_cards_exact_order():
    snap = sw.build_wrapped(_game(), 2026)
    assert [c["id"] for c in snap["cards"]] == EXPECTED
    assert all(c["values"] is not None and c["source"]
               for c in snap["cards"])


def test_merged_values_kept_traced():
    cards = {c["id"]: c for c in sw.build_wrapped(_game(), 2026)["cards"]}
    v = cards["record"]["values"]
    assert v["pts"] == 108 and v["rank"] == 1
    assert v["points_percentile"] == 100 and "gf_percentile" in v
    v = cards["top_scorer"]["values"]
    assert v["scorer"] == "Zed Alpha" and v["pts"] == 95
    assert v["goalie"] == "Wyn Delta" and v["goalie_w"] == 38
    assert abs(v["save_pct"] - round(1700 / 1850, 3)) < 1e-9
    v = cards["biggest_win"]["values"]
    assert (v["gf"], v["ga"], v["margin"]) == (9, 1, 8)
    assert v["rival"] == "Fiction Club 1" and v["longest_win"] >= 55
    v = cards["front_office"]["values"]
    assert v["count"] == 0 and v["picks"] == 0 and v["draft_year"] is None
    assert "stood pat" in " ".join(cards["front_office"]["lines"])
    v = cards["identity"]["values"]
    assert v["board_confidence"] == 82 and v["grade"] == "B"
    assert v["champion"] is None and "points_percentile" in v


def test_honest_low_traced():
    cards = {c["id"]: c for c in sw.build_wrapped(_game(), 2026)["cards"]}
    v = cards["honest_low"]["values"]
    # losses are 1-4 except one 0-4 shutout (i=7): worst margin 4
    assert v["worst_gf"] == 0 and v["worst_ga"] == 4
    assert v["worst_margin"] == 4 and v["longest_loss"] == 3
    assert v["shutout_losses"] == 1 and v["one_goal_losses"] == 0
    assert v["losses"] == 6 and v["games"] == 81


def test_prompt_on_all_advance_paths():
    sf = open(os.path.join(
        ROOT, "native_ui/screens/season_flow.py")).read()
    save = open(os.path.join(ROOT, "native_ui/screens/save.py")).read()
    mw = open(os.path.join(ROOT, "native_ui/main_window.py")).read()
    assert "maybe_prompt_season_wrapped" in sf
    assert sf.count("_maybe_prompt_wrapped(self)") >= 2  # quick + automation
    assert "maybe_prompt_season_wrapped" in save  # UI load path
    assert "maybe_prompt_season_wrapped" in mw    # single Continue


def test_seen_marked_only_after_dialog_opens():
    src = open(os.path.join(
        ROOT, "native_ui/screens/season_wrapped.py")).read()
    assert src.index("dlg.open()") < src.index(
        'record["wrapped_seen"] = True')


def test_bulk_advance_counts_calendar_days():
    """Deadline-clock ticks hold the date; Skip Month must still
    advance a month of calendar days (live drive: Mar 1 -> Mar 20)."""
    from native_ui.screens.season_flow import run_bulk_advance
    calls = [0]

    class FakeGame:
        current_date = date(2030, 3, 1)

        def get_continue_state(self):
            return ("Next Day", [])

        def simulate_day(self):
            calls[0] += 1
            if calls[0] <= 11:  # deadline ticks: date held
                return
            self.current_date += timedelta(days=1)

    game = FakeGame()
    done, blockers = run_bulk_advance(game, 30)
    assert blockers is None and done == 30
    assert game.current_date == date(2030, 3, 31)
    assert calls[0] == 41
