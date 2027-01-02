"""Beta14 lane D: Wrapped end-of-season gating + style unification.

Caleb: "wrapped should only be available at end of season. Also
alot of screens seem like theyre in different styles still".

Wrapped: hidden/disabled preseason + in-season (menu, screen,
Almanac), replay for past completed seasons only, no 0-0-0 card,
no internal source-leak text on cards/screen/export.
Style: shared TYPE/SPACE/table-density tokens, chip/danger/link
button kinds, section-subheader step; worst outliers migrated.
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

from PySide6.QtGui import QAction  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton, QTableWidget  # noqa: E402
app = QApplication.instance() or QApplication([])

from native_ui import theme  # noqa: E402
from native_ui.screens import season_wrapped as sw  # noqa: E402
from native_ui.screens.almanac import AlmanacScreen  # noqa: E402
from native_ui.screens.base import (  # noqa: E402
    apply_table_density, make_button, make_caption,
    make_section_header)
from native_ui.screens.depth_common import make_table  # noqa: E402

LEAKS = ("gm.", "league.", "player.", "LeagueHistory", "game_results",
         "season_history", "trade_history", "draft_recap_history",
         "overall_rating", "fan_sentiment", "board_confidence",
         "on file", "traced to its source", "batch sim",
         "in progress", "live preview")


def _player(name, pos, gp, g, a, w=0, sv=0, sa=0, ga=0, so=0):
    zero = NS(games_played=0, goals=0, assists=0, wins=0, losses=0,
              saves=0, shots_against=0, goals_against=0, shutouts=0)
    st = NS(games_played=gp, goals=g, assists=a, wins=w, losses=0,
            saves=sv, shots_against=sa, goals_against=ga, shutouts=so)
    hist = [{"season": 2026, "team": "ZEB", "gp": gp, "g": g, "a": a,
             "w": w, "l": 0, "sv": sv, "sa": sa, "ga": ga, "so": so}]
    return NS(full_name=name, primary_position=NS(value=pos), stats=st,
              playoff_stats=zero, season_history=hist,
              id=abs(hash(name)) % 99999,
              overall_rating=lambda: 85, fan_sentiment=70.0)


def _game(archived=True, wins=50, losses=24, otl=8, season_year=2027):
    """Fictional career. archived=False = season still in progress
    (preseason when wins=losses=otl=0)."""
    roster = [_player("Zed Alpha", "C", 82, 40, 55),
              _player("Wyn Delta", "G", 60, 0, 2, w=38, sv=1700,
                      sa=1850, ga=150, so=5)]
    mine = NS(team_name="Zebra Falls Yetis", division="Imaginary",
              wins=wins, losses=losses, ot_losses=otl, roster=roster,
              ahl_roster=[], prospects=[],
              league_name="National Hockey League",
              board_confidence=80.0, fan_sentiment=70.0)
    others = [NS(team_name=f"Fiction Club {i}", division="Imaginary",
                 wins=30, losses=40, ot_losses=5, roster=[],
                 ahl_roster=[], prospects=[],
                 league_name="National Hockey League")
              for i in range(3)]
    results = [{"date": date(2026, 10, 5) + timedelta(days=i * 2),
                "home_team": mine.team_name,
                "away_team": "Fiction Club 0",
                "home_score": 4, "away_score": 2,
                "overtime": False, "shootout": False,
                "preseason": False} for i in range(40)]
    league = NS(teams=[mine] + others, season_year=season_year,
                free_agents=[], draft_recap_history={},
                playoff_bracket=NS(stanley_cup_champion=None))
    seasons = []
    if archived:
        standings = [{"team": mine.team_name, "w": wins, "l": losses,
                      "otl": otl, "pts": 2 * wins + otl, "rank": 1}] + [
            {"team": o.team_name, "w": 30, "l": 40, "otl": 5,
             "pts": 65, "rank": i + 2} for i, o in enumerate(others)]
        seasons = [{"year": 2026, "champion": "Fiction Club 0",
                    "runner_up": mine.team_name, "series_score": "4-2",
                    "presidents_trophy": mine.team_name, "awards": {},
                    "standings": standings}]
    gm = NS(user_team=mine, current_date=date(2027, 9, 20),
            game_results=results, trade_history=[],
            career=NS(board=NS(confidence=80, expectation="contend")),
            league_history=NS(seasons=seasons), league=league)
    return NS(game_manager=gm, user_team=mine, league=league)


# -- Wrapped gating ----------------------------------------------------

def test_preseason_no_wrapped_anywhere():
    g = _game(archived=False, wins=0, losses=0, otl=0,
              season_year=2026)
    assert sw.completed_wrapped_years(g) == []
    assert sw.wrapped_available(g) is False
    assert sw.build_wrapped(g) is None
    assert sw.build_wrapped(g, 2026) is None
    assert sw.ensure_snapshot(g) is None
    assert sw.maybe_prompt_season_wrapped(NS(game=g)) is False


def test_in_season_no_live_preview():
    # 45-10-3 in February: still not end of season, still locked.
    g = _game(archived=False, wins=45, losses=10, otl=3,
              season_year=2026)
    assert sw.wrapped_available(g) is False
    assert sw.build_wrapped(g, 2026) is None
    assert sw.ensure_snapshot(g, 2026) is None


def test_completed_season_unlocks_replay():
    g = _game(archived=True)  # now in 2027, 2026 completed
    assert sw.completed_wrapped_years(g) == [2026]
    assert sw.wrapped_available(g) is True
    snap = sw.ensure_snapshot(g)
    assert snap["year"] == 2026 and len(snap["cards"]) == 8
    assert snap["cards"][0]["big"] == "50-24-8"
    # current season still refused while replaying the past one
    assert sw.build_wrapped(g, 2027) is None
    assert sw.ensure_snapshot(g, 2027) is None


def test_archived_zero_zero_zero_never_wrapped():
    g = _game(archived=True, wins=0, losses=0, otl=0)
    assert sw.completed_wrapped_years(g) == []
    assert sw.build_wrapped(g, 2026) is None
    assert sw.ensure_snapshot(g, 2026) is None


def test_no_internal_source_leak_on_cards():
    snap = sw.build_wrapped(_game(archived=True), 2026)
    for card in snap["cards"]:
        text = " ".join([card["kicker"], card["headline"],
                         card["big"], card["source"]]
                        + card["lines"])
        for leak in LEAKS:
            assert leak not in text, (card["id"], leak, text)
    assert "0-0-0" not in [c["big"] for c in snap["cards"]]


def test_stored_leaky_or_zero_snapshot_rebuilt():
    g = _game(archived=True)
    record = g.game_manager.league_history.seasons[0]
    record["wrapped"] = {"year": 2026, "cards": [
        {"id": "cover", "big": "0-0-0",
         "source": "Record: gm.game_results", "lines": ["on file"]}]}
    snap = sw.ensure_snapshot(g, 2026)
    assert snap["cards"][0]["big"] == "50-24-8"
    assert all("gm." not in c["source"] for c in snap["cards"])
    assert record["wrapped"] is snap  # rebuilt snapshot persisted


def test_screen_locked_until_season_ends():
    mw = NS(show_screen=lambda *_a: None)
    scr = sw.SeasonWrappedScreen(
        _game(archived=False, wins=0, losses=0, otl=0,
              season_year=2026), mw)
    scr.refresh()
    assert scr.season_combo.count() == 0
    assert not scr.season_combo.isEnabled()
    assert scr._snapshot is None
    assert "unlocks at the end of the season" in scr.note.text()
    for b in (scr.prev_btn, scr.next_btn, scr.play_btn,
              scr.export_btn, scr.strip_btn):
        assert not b.isEnabled()
    scr.set_year(2026)  # refused: not a completed season
    assert scr._snapshot is None


def test_screen_replays_completed_only():
    mw = NS(show_screen=lambda *_a: None)
    scr = sw.SeasonWrappedScreen(_game(archived=True), mw)
    scr.refresh()
    assert [scr.season_combo.itemData(i)
            for i in range(scr.season_combo.count())] == [2026]
    assert scr._snapshot["year"] == 2026
    assert "in progress" not in scr.note.text()
    assert "traced" not in scr.note.text()
    scr.set_year(2027)  # current season refused
    assert scr._snapshot["year"] == 2026


def test_almanac_replay_completed_only():
    opened = []
    mw = NS(show_screen=lambda name: opened.append(name),
            _screens={})
    # In-season, nothing archived: button disabled, open is a no-op.
    alm = AlmanacScreen(_game(archived=False, season_year=2026), mw)
    alm.main_window = mw
    alm.refresh()
    assert not alm.wrapped_btn.isEnabled()
    alm._open_wrapped()
    assert opened == []
    # Completed season selected: replay enabled and opens Wrapped.
    alm2 = AlmanacScreen(_game(archived=True), mw)
    alm2.main_window = mw
    alm2.refresh()
    assert alm2.season_combo.currentData() == 2026
    assert alm2.wrapped_btn.isEnabled()
    alm2._open_wrapped()
    assert opened == ["season_wrapped"]


def test_menu_entry_disabled_until_season_ends():
    from native_ui.main_window import MainWindow

    def gate(game):
        act = QAction("Season Wrapped")
        fake = NS(game=game, topbar=NS(refresh_gating=lambda _h: None),
                  _menu_actions=[act],
                  _user_team=lambda: game.game_manager.user_team)
        MainWindow._refresh_menu_gating(fake)
        return act

    act = gate(_game(archived=False, wins=0, losses=0, otl=0,
                     season_year=2026))
    assert not act.isEnabled()
    assert "end of the season" in act.statusTip()
    act = gate(_game(archived=False, wins=45, losses=10, otl=3,
                     season_year=2026))
    assert not act.isEnabled()
    act = gate(_game(archived=True))
    assert act.isEnabled()


# -- Style unification ---------------------------------------------------

def test_design_tokens_exist_and_qss_uses_them():
    assert theme.TYPE["caption"] < theme.TYPE["small"] \
        < theme.TYPE["body"] < theme.TYPE["subtitle"] \
        < theme.TYPE["title"]
    assert theme.SPACE["xs"] < theme.SPACE["sm"] < theme.SPACE["md"]
    assert theme.TABLE_ROW_H == 22
    qss = theme.THEME_QSS
    for name in ("section-subheader", "caption", "muted-note",
                 "chip-btn", "danger-btn", "link-btn", "primary-btn"):
        assert f"#{name}" in qss, name
    # Primary is one step up from plain buttons, not hero-sized.
    assert "QPushButton#primary-btn" in qss
    primary = qss.split("QPushButton#primary-btn {")[1].split("}")[0]
    assert "font-size: 13px" in primary
    assert "padding: 6px 16px" in primary
    # One table density in the theme.
    assert "font-size: 12.5px" in qss.split("QTableWidget {")[1]


def test_shared_helpers():
    assert make_section_header("Awards").objectName() \
        == "section-subheader"
    assert make_section_header("AWARDS").text() == "Awards"
    assert make_section_header("Hub", "title").objectName() \
        == "section-header"
    assert make_section_header("GP", "caption").objectName() \
        == "caption"
    assert make_caption("note").objectName() == "muted-note"
    assert make_button("Go", "primary").objectName() == "primary-btn"
    assert make_button("All", "chip").objectName() == "chip-btn"
    assert make_button("Fire", "danger").objectName() == "danger-btn"
    assert make_button("Open", "link").objectName() == "link-btn"
    assert make_button("Later").objectName() == ""
    t = apply_table_density(QTableWidget())
    # Dense: no taller than a row holding a face or a button.
    t2 = make_table(["A", "B"])
    for table in (t, t2):
        size = table.verticalHeader().defaultSectionSize()
        assert theme.TABLE_ROW_H <= size <= 30


def test_worst_outliers_migrated():
    def src(rel):
        return open(os.path.join(ROOT, rel)).read()
    # Morale: 17px screen title no longer borrowed for every panel.
    # Its tabs live in six files; three of them share room_tab's
    # _side_card for their headings.
    parts = {n: src(f"native_ui/screens/{n}.py") for n in
             ("morale", "room_tab", "groups_tab", "talk_tab",
              "rivalries_tab", "coach_hiring_tab")}
    assert sum(s.count('setObjectName("section-header")')
               for s in parts.values()) <= 1
    assert sum(s.count("section-subheader") + s.count("self._side_card(")
               for s in parts.values()) >= 15
    # Pill QSS copies gone (shared chip-btn instead).
    for rel in ("setup", "tactics", "standings", "roster", "stats",
                "free_agents", "staff_detail", "morale", "lines"):
        s = src(f"native_ui/screens/{rel}.py")
        assert "border-radius: 14px" not in s, rel
        assert "chip-btn" in s, rel
    # Per-screen table font overrides gone (theme owns density).
    for rel in ("schedule", "standings", "trades", "player_profile"):
        assert "QTableWidget { font-size" not in \
            src(f"native_ui/screens/{rel}.py"), rel
    # Setup tabs/groupboxes inherit the theme.
    setup = src("native_ui/screens/setup.py")
    assert "padding: 10px 18px" not in setup
    assert "QGroupBox {{ color:" not in setup
    # Almanac plain caps labels use the caption step.
    assert 'QLabel("AWARDS")' not in src("native_ui/screens/almanac.py")
