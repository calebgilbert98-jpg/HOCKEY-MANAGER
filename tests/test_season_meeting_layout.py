"""Season meeting redesign (Caleb 2026-12-29): meeting is the
large centre, watch list / room state / division rivals are a
small collapsible side rail, and no input is clipped at laptop
sizes. Also guards the clicked(checked) bug the film caught:
stage lambdas capture their key as a default arg, and the
signal's False overwrote it, recording every choice as False.
"""
import os
import sys
from datetime import date
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _app():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from native_ui.theme import theme_qss
    app.setStyleSheet(theme_qss())
    return app


def _player(name, pos, ovr, hit=5.0, yrs=1):
    return NS(full_name=name, primary_position=pos, age=27,
              is_goalie=(pos == "GOALIE"),
              overall_rating=lambda o=ovr: o, potential_grade="B",
              stats=NS(goals=0, assists=0), injury=None,
              is_injured=False, morale=68, career_games=400,
              captaincy="",
              contract=NS(cap_hit=hit * 1e6, salary=hit * 1e6,
                          years_remaining=yrs))


def _screen(stage="expectations"):
    _app()
    roster = [_player(f"Player {i}", "CENTER", 88 - i)
              for i in range(23)]
    roster[0].captaincy = "C"
    coach = NS(first_name="Marco", last_name="Sturm",
               role="Head Coach", assignment="nhl",
               ambition="climb", control=55, attacking_coaching=62,
               defensive_coaching=58, youth_trust=64, morale=72,
               trust=60)
    team = NS(team_name="Boston Bruins", division="Atlantic",
              conference="Eastern", roster=roster, ahl_roster=[],
              staff=[coach], wins=0, losses=0, ot_losses=0,
              season_meeting_pending=True,
              season_meeting_context={"reason": "training_camp"},
              season_meeting_draft={
                  "stage": stage, "opened": True, "choices": {},
                  "notes": [], "coach_assessment": "playoffs",
                  "log": [{"speaker": "coach", "text": "Morning.",
                           "trust": None}]},
              inbox=NS(messages=[]))
    teams = [team] + [
        NS(team_name=n, division="Atlantic", wins=0, losses=0,
           ot_losses=0,
           roster=[_player(f"{n} {j}", "CENTER", 84)
                   for j in range(18)])
        for n in ("Buffalo Sabres", "Detroit Red Wings",
                  "Florida Panthers", "Montreal Canadiens",
                  "Ottawa Senators", "Tampa Bay Lightning",
                  "Toronto Maple Leafs")]
    game = NS(user_team=team, current_date=date(2026, 9, 15),
              season_year=2026, league=NS(teams=teams, schedule=[]),
              game_results=[], news_log=[])
    game.game_manager = game
    main = NS(game=game)
    main.show_screen = lambda *a, **k: None
    from native_ui.screens.season_meeting import SeasonMeetingScreen
    return SeasonMeetingScreen(game, main)


def _options(screen):
    from PySide6.QtWidgets import QPushButton
    return [b for b in screen.findChildren(QPushButton)
            if b.isVisible() and b.objectName() == "reply-btn"
            and not b.text().startswith("What do you think")]


def _assert_input_fits(screen, w, h):
    from PySide6.QtCore import QPoint
    app = _app()
    screen.resize(w, h)
    screen.show()
    app.processEvents()
    assert (screen.width(), screen.height()) == (w, h), (
        f"screen forced to {screen.width()}x{screen.height()}, "
        f"asked {w}x{h} (min hint "
        f"{screen.minimumSizeHint().width()}x"
        f"{screen.minimumSizeHint().height()})")
    btns = _options(screen)
    assert btns, "no option buttons rendered"
    for b in btns:
        tl = b.mapTo(screen, QPoint(0, 0))
        br = b.mapTo(screen, QPoint(b.width() - 1, b.height() - 1))
        assert 0 <= tl.x() and 0 <= tl.y(), b.text()
        assert br.x() < w and br.y() < h, (
            f"option clipped at {w}x{h}: {b.text()!r} "
            f"bottom={br.y()}")
        text_w = b.fontMetrics().horizontalAdvance(b.text()) + 30
        assert text_w <= b.width(), (
            f"option label clipped: {b.text()!r}")


def test_meeting_centre_large_rail_small():
    screen = _screen()
    _assert_input_fits(screen, 1600, 1000)
    assert screen._centre.width() > 3 * screen._rail.width()
    assert screen._rail.width() <= 320
    texts = " ".join(
        lbl.text() for lbl in screen._rail.findChildren(
            type(screen._prompt_label)))
    for title in ("Watch list", "Room state", "Division rivals"):
        assert title in texts


def test_no_clipped_input_at_laptop_sizes():
    for stage in ("expectations", "rookies", "deployer"):
        screen = _screen(stage)
        _assert_input_fits(screen, 1600, 1000)
        _assert_input_fits(screen, 1280, 800)
        _assert_input_fits(screen, 1280, 720)


def test_rail_collapsible_and_auto_collapses_narrow():
    screen = _screen()
    _assert_input_fits(screen, 1280, 800)
    assert screen._rail.isVisible()
    screen._context_toggle.click()
    _app().processEvents()
    assert not screen._rail.isVisible()
    assert "▸" in screen._context_toggle.text()
    _assert_input_fits(screen, 1280, 800)

    narrow = _screen()
    _assert_input_fits(narrow, 1024, 700)
    assert narrow._rail_collapsed
    assert not narrow._rail.isVisible()


def test_option_click_records_real_choice_not_false():
    screen = _screen("expectations")
    _assert_input_fits(screen, 1280, 800)
    btns = _options(screen)
    btns[-1].click()  # lowest rung offered
    _app().processEvents()
    choice = screen.draft["choices"].get("expectation")
    assert choice and choice is not False, screen.draft["choices"]
    assert screen.draft["stage"] == "rookies"


def test_watch_list_names_clickable_colour_pop():
    screen = _screen()
    _assert_input_fits(screen, 1600, 1000)
    from PySide6.QtWidgets import QPushButton
    btns = [b for b in screen._rail.findChildren(QPushButton)
            if b.objectName() == "watch-player-btn"]
    assert btns, "watch-list player names are not clickable buttons"
    assert all(b.text().startswith("Player") for b in btns)
    opened = []
    screen.main_window.show_player = opened.append
    btns[0].click()
    _app().processEvents()
    assert opened and opened[0].full_name == btns[0].text(), opened
    # constant colour pops, not team blue wash
    qss = " ".join(b.styleSheet() for b in btns)
    assert "#e8b34b" in qss  # gold hover
    frames = [f.styleSheet() for f in screen._rail.findChildren(
        type(screen._rail)) if f.objectName() == "rail-row"]
    # Plain rows since the redesign: no coloured stripe down the side.
    assert frames and not any("border-left: " in s for s in frames)


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except Exception as e:
            failed += 1
            import traceback
            traceback.print_exc()
            print(f"FAIL {name}: {e}")
    print(f"{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
