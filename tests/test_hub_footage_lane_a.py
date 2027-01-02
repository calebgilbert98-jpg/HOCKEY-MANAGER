"""Hub/inbox footage lane A.

Root defect: Continue blockers that are not mail (captains, coach
meeting) counted on the hub ACTION NEEDED card but were invisible to
every inbox count, so inbox said 0 blockers / "All caught up" while
the hub said 2.  Plus: Ones to Watch variety, destination-labelled
blocker buttons, Auto-advance hidden under blockers, team-colour
Continue gradient, breadcrumb, Atlantic no-wrap, dense tiles.
"""
import os
import sys
from datetime import date
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

CAPTAINS = {
    "id": "captaincy_choice", "title": "Name your captains",
    "detail": "NHL Rule 6.1: exactly one C and two As.",
    "action": ("Choose Captains", lambda: None),
}
COACH = {
    "id": "season_meeting", "title": "Meet with your head coach",
    "detail": "Agree expectations before the season starts.",
    "action": ("Open", lambda: None),
}
MAIL_BLOCKER = {
    "id": "inbox_decision_abc", "title": "Inbox decision due: Offer",
    "detail": "Due today.", "action_id": "inbox",
    "action_label": "Open Inbox", "message_id": "m1",
}


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _player(name, pos, ovr, goalie=False):
    return NS(full_name=name, primary_position=pos, age=27,
              is_goalie=goalie, overall_rating=lambda o=ovr: o,
              stats=NS(goals=0, assists=0), injury=None,
              is_injured=False, morale=70)


def _team():
    roster = [
        _player("F One", "CENTER", 84), _player("F Two", "LEFT_WING", 84),
        _player("F Three", "RIGHT_WING", 84),
        _player("F Four", "CENTER", 83),
        _player("D One", "LEFT_DEFENSE", 82),
        _player("D Two", "RIGHT_DEFENSE", 80),
        _player("G One", "GOALIE", 81, goalie=True),
        _player("G Two", "GOALIE", 78, goalie=True),
    ]
    return NS(team_name="Boston Bruins", division="Atlantic",
              roster=roster, lineup={}, prospects=[],
              goals_for=0, goals_against=0,
              inbox=NS(messages=[]))


def _game(blockers=(CAPTAINS, COACH)):
    team = _team()
    game = NS(user_team=team, current_date=date(2026, 10, 1),
              league=NS(schedule=[], teams=[]), game_results=[])
    game.game_manager = game
    game.get_continue_state = lambda: ("Continue", list(blockers))
    return game


def _fake_main(game):
    from PySide6.QtWidgets import QPushButton
    shown = []
    main = NS(game=game, _BLOCKER_SCREEN_MAP={
        "captaincy_choice": "captains",
        "season_meeting": "season_meeting", "inbox": "inbox"})
    main.show_screen = shown.append
    main.on_continue = lambda: shown.append("continue")
    main.topbar = NS(inbox_btn=QPushButton("INBOX"))
    main._shown = shown
    return main


# -- inbox counts / rows ------------------------------------------------

def test_external_blockers_exclude_mail_blockers():
    from native_ui.screens.inbox import (
        _blocker_total, _external_blockers, _filter_counts)
    game = _game((CAPTAINS, COACH, MAIL_BLOCKER))
    ext = _external_blockers(game)
    assert [b["id"] for b in ext] == ["captaincy_choice",
                                      "season_meeting"]
    # Mail blocker counted once via tier counts (0 due messages here
    # -> mail part 0), external two always added.
    assert _blocker_total(game, mail_blockers=1) == 3
    counts = _filter_counts(game)
    assert counts["blocker"] == 2
    assert counts["workflow"] == 2
    assert counts["all"] == 2


def test_blocker_destination_labels_name_destination():
    from native_ui.screens.inbox import _blocker_destination
    assert _blocker_destination(CAPTAINS) == ("captains",
                                              "Choose Captains")
    assert _blocker_destination(COACH) == ("season_meeting",
                                           "Open Coach Meeting")
    assert _blocker_destination(MAIL_BLOCKER) == ("inbox",
                                                  "Open Inbox")
    assert _blocker_destination({"id": "mystery"})[1] != "Open"


def test_inbox_screen_shows_and_counts_blocker_tasks():
    _app()
    from PySide6.QtWidgets import QPushButton
    from native_ui.screens.inbox import InboxScreen
    game = _game()
    main = _fake_main(game)
    screen = InboxScreen(game, main)
    screen.refresh()
    assert "2 blocker(s) stop Continue" in \
        screen._workflow_summary.text()
    assert screen._pill_buttons["blocker"].text() == "⛔ Blockers (2)"
    assert "2 blocker tasks" in screen._count_lbl.text()
    assert screen._list.count() >= 2
    labels = [b.text() for b in screen.findChildren(QPushButton)]
    assert "Choose Captains" in labels
    assert "Open Coach Meeting" in labels
    # Clicking the coach-meeting button navigates to its screen.
    btn = next(b for b in screen.findChildren(QPushButton)
               if b.text() == "Open Coach Meeting")
    btn.click()
    assert main._shown == ["season_meeting"]


# -- hub ----------------------------------------------------------------

def _hub(game):
    _app()
    from native_ui.main_window import HubPage
    main = _fake_main(game)
    return HubPage(main), main


def test_hub_tile_badge_topbar_count_blockers_not_all_caught_up():
    game = _game()
    hub, main = _hub(game)
    hub._refresh_inbox_badge(game, game)
    assert hub.inbox_badge.text() == "2"  # plain red number (lane B)
    assert main.topbar.inbox_btn.text() == "INBOX 2"
    hub._refresh_tile_subs(game, game, game.user_team)
    sub = hub._nav_tiles["inbox"]._sub.text()
    assert "2 blockers" in sub
    assert "All caught up" not in sub
    assert "0 unread" not in sub
    assert "Name your captains" in hub._nav_tiles["inbox"].toolTip()


def test_auto_advance_hidden_and_disabled_with_blockers():
    game = _game()
    hub, _main = _hub(game)
    blockers = hub._refresh_hero_state(game)
    assert len(blockers) == 2
    assert not hub.auto_btn.isEnabled()
    assert hub.auto_btn.isHidden()
    assert "Auto-advance unavailable" in hub.auto_note.text()
    hub._fill_ticker(game, game)  # must not erase the explanation
    assert "Auto-advance unavailable" in hub.auto_note.text()
    # Clears -> button returns.
    game.get_continue_state = lambda: ("Next Day", [])
    hub._refresh_hero_state(game)
    assert hub.auto_btn.isEnabled()
    assert not hub.auto_btn.isHidden()


def test_first_tasks_buttons_labelled_destination():
    game = _game()
    hub, _main = _hub(game)
    hub._refresh_first_tasks(game, game.user_team, 0,
                             [CAPTAINS, COACH])
    from PySide6.QtWidgets import QPushButton
    labels = [b.text() for b in hub.first_tasks.findChildren(
        QPushButton)]
    assert "Choose Captains" in labels
    assert "Open Coach Meeting" in labels
    assert "Open" not in labels and "Review" not in labels


def test_ones_to_watch_variety_goalie_no_triple_ovr():
    from native_ui.main_window import HubPage
    from native_ui.screens.base import _ovr
    picks = HubPage._ones_to_watch(_team().roster, _ovr)
    assert len(picks) == 4
    assert any(p.is_goalie for p in picks)
    positions = {p.primary_position for p in picks}
    assert any("DEFENSE" in p for p in positions)
    assert any(p in ("CENTER", "LEFT_WING", "RIGHT_WING")
               for p in positions)
    ovrs = [_ovr(p) for p in picks]
    assert max(ovrs.count(o) for o in set(ovrs)) < 3


def test_continue_gradient_is_team_colour_based():
    # Caleb 2026-12-29 supersedes solid club colour too: neutral
    # hero, club colour as accent only, white text.
    game = _game()
    hub, _main = _hub(game)
    primary, deep, soft, _w, _g = hub._team_colors("Boston Bruins")
    hub._refresh_apply_theming(primary, deep, soft)
    qss = hub.hero.styleSheet()
    assert "qlineargradient" not in qss
    assert "background: %s" % primary not in qss
    assert primary not in qss       # 2027-01: it is in the crest instead
    assert hub._hero_fg == "#ffffff"
    assert "rgb(255,255,255)" in hub.hero_title.styleSheet()


def test_atlantic_rows_abbr_only_no_wrap():
    game = _game()
    hub, _main = _hub(game)
    rows = [{"name": n, "w": 1, "l": 2, "otl": 1, "pts": 3}
            for n in ("Boston Bruins", "Buffalo Sabres",
                      "Detroit Red Wings", "Florida Panthers",
                      "Montreal Canadiens", "Ottawa Senators",
                      "Tampa Bay Lightning", "Toronto Maple Leafs")]
    hub._fill_standings(rows, "Boston Bruins", "Atlantic",
                        "#ffb81c", "rgba(0,0,0,0.1)")
    from PySide6.QtWidgets import QLabel
    cells = [l for l in hub.panel_stand.findChildren(QLabel)
             if l.objectName() == "hub-stand-cell"]
    assert cells and all(not c.wordWrap() for c in cells)
    texts = [c.text() for c in cells]
    assert "BOS" in texts and "GP" in texts
    assert not any("Bruins" in t for t in texts)


def test_breadcrumb_location():
    _app()
    from native_ui.main_window import MainWindow, TopBar
    assert MainWindow._breadcrumb_for("captains") == ("CLUB",
                                                      "CAPTAINS")
    assert MainWindow._breadcrumb_for("season_meeting") == (
        "FINANCES", "COACH MEETING")
    assert MainWindow._breadcrumb_for("inbox") == (None, "INBOX")
    assert MainWindow._breadcrumb_for("hub") == (None, "HUB")
    bar = TopBar(NS(show_inbox=lambda: None,
                    show_screen=lambda s: None,
                    show_section=lambda s: None,
                    go_back=lambda: None, go_forward=lambda: None,
                    show_shortcuts_dialog=lambda: None))
    bar.set_breadcrumb("CLUB", "CAPTAINS")
    # The PD logo stands alone (Chris, 2027-01-02); the breadcrumb is
    # recorded and shown on hover, not as redundant HUB text.
    assert bar._breadcrumb_text == "CLUB › CAPTAINS"
    bar.set_main_menu_mode(True)
    assert bar.save_btn.isHidden()
    assert bar.game_btn.isHidden()
    assert bar.inbox_btn.isHidden()



def test_the_logo_is_top_left_on_every_page():
    """Chris, 2027-01-02: beside back and forward, not only on the menu."""
    _app()
    from native_ui.main_window import TopBar
    bar = TopBar(NS(show_inbox=lambda: None, show_screen=lambda s: None,
                    show_section=lambda s: None, go_back=lambda: None,
                    go_forward=lambda: None,
                    show_shortcuts_dialog=lambda: None))
    bar.attach(NS(holder=None, fit=lambda w: None))
    bar._has_career, bar._on_main_menu, bar._page = True, False, "roster"
    bar._apply_chrome_visibility()
    assert not bar._brand.isHidden() and not bar.back_btn.isHidden()
    assert bar.layout().indexOf(bar._brand) < \
        bar.layout().indexOf(bar.back_btn)


# -- hub cycle 1: enum leak / inbox count agreement / pill truncation --

def test_top_prospects_position_is_abbr_not_enum():
    game = _game()
    from game_classes import PlayerPosition
    game.user_team.prospects = [
        NS(full_name="Jacob Wright",
           primary_position=PlayerPosition.GOALIE, age=25,
           potential_grade="C+", overall_rating=lambda: 70),
        NS(full_name="Kid Centre",
           primary_position=PlayerPosition.CENTER, age=19,
           potential_grade="A", overall_rating=lambda: 65),
    ]
    hub, _main = _hub(game)
    hub._fill_prospects(game.user_team)
    from PySide6.QtWidgets import QLabel
    texts = [l.text() for l in hub.panel_prosp.findChildren(QLabel)]
    assert not any("PlayerPosition" in t for t in texts), texts
    assert any("Jacob Wright  G" in t for t in texts), texts
    assert any("Kid Centre  C" in t for t in texts), texts


def test_inbox_pills_and_summary_agree_on_decisions():
    _app()
    from native_ui.screens.inbox import (
        InboxScreen, _filter_counts, _tier_totals)
    game = _game()  # 2 non-mail blockers, no mail
    counts = _filter_counts(game)
    totals = _tier_totals(game)
    assert counts["blocker"] == totals["blocker"] == 2
    assert counts["decision"] == totals["decision"] == 2
    assert counts["workflow"] == counts["all"] == 2
    assert counts["fyi"] == totals["fyi"] == 0
    screen = InboxScreen(game, _fake_main(game))
    screen.refresh()
    assert screen._pill_buttons["workflow"].text() == "Workflow (2)"
    assert screen._pill_buttons["blocker"].text() == \
        "⛔ Blockers (2)"
    assert screen._pill_buttons["decision"].text() == "Decisions (2)"
    summary = screen._workflow_summary.text()
    assert "2 blocker(s) stop Continue" in summary
    # Same decision number as the pill, not raw decision-tier mail (0).
    assert "2 decision(s) incl. blockers" in summary
    assert "0 decision(s)" not in summary


def test_inbox_pills_never_squeezed_below_text():
    app = _app()
    from PySide6.QtWidgets import QVBoxLayout, QWidget
    from native_ui.screens.inbox import InboxScreen
    from native_ui.theme import THEME_QSS
    game = _game()
    # Real window stylesheet: pill sizeHint must be measured AFTER
    # polish or the theme font/padding clips text on both sides
    # (standalone screen without THEME_QSS cannot catch that).
    host = QWidget()
    host.setStyleSheet(THEME_QSS)
    layout = QVBoxLayout(host)
    screen = InboxScreen(game, _fake_main(game))
    layout.addWidget(screen)
    host.resize(1600, 900)
    host.show()
    screen.refresh()
    app.processEvents()
    for key, btn in screen._pill_buttons.items():
        assert btn.minimumWidth() >= btn.sizeHint().width(), key
        assert btn.width() >= btn.sizeHint().width(), (
            key, btn.width(), btn.sizeHint().width(), btn.text())
        # Counted pills always close their paren; uncounted pills
        # (Unread/Urgent/... at zero) legitimately have none.
        if "(" in btn.text():
            assert btn.text().endswith(")"), (key, btn.text())
    host.hide()


def test_launch_lands_on_approved_main_menu():
    _app()
    from game_manager import GameManager
    from native_ui.main_window import MainWindow
    win = MainWindow(game=GameManager())
    try:
        cur = win.stack.currentWidget()
        assert cur is win._screens.get("main_menu"), "launch not main menu"
        from PySide6.QtWidgets import QLabel, QPushButton
        texts = [w.text() for w in win.findChildren(QLabel)]
        assert any("Your dynasty starts here" in t for t in texts)
        assert any("FRANCHISE MODE" in t for t in texts)
        btns = [b.text() for b in win.findChildren(QPushButton)]
        for want in ("NEW GAME", "LOAD GAME", "SETTINGS", "MULTIPLAYER"):
            assert any(want in b for b in btns), want
        assert not win.topbar._brand.isHidden()     # the PD logo
        assert not any("HOCKEY MANAGER" in t for t in texts)
        assert not win.topbar.save_btn.isVisible()
        assert not win.topbar.game_btn.isVisible()
    finally:
        win.close()
