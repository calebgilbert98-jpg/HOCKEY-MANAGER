"""Hub lane B: plain red inbox count, solid team-colour Continue,
preseason strip/Atlantic/camp labels, merged schedule panels,
prospect position mix, breakout watch, compact availability,
customizable panels, one-screen fit at 1600x1000."""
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
ATLANTIC = ["Boston Bruins", "Buffalo Sabres", "Detroit Red Wings",
            "Florida Panthers", "Montreal Canadiens",
            "Ottawa Senators", "Tampa Bay Lightning",
            "Toronto Maple Leafs"]


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _player(name, pos, ovr, age=27, goalie=False, pot="B"):
    return NS(full_name=name, primary_position=pos, age=age,
              is_goalie=goalie, overall_rating=lambda o=ovr: o,
              potential_grade=pot,
              stats=NS(goals=0, assists=0), injury=None,
              is_injured=False, morale=72, career_games=300)


def _team():
    roster = [
        _player("Star Wing", "RIGHT_WING", 91, age=29),
        _player("Top Centre", "CENTER", 88),
        _player("Young Centre", "CENTER", 80, age=21, pot="A-"),
        _player("Depth Wing", "LEFT_WING", 78),
        _player("Top Defense", "RIGHT_DEFENSE", 90),
        _player("Second Defense", "LEFT_DEFENSE", 84),
        _player("Starter Goalie", "GOALIE", 89, goalie=True),
        _player("Backup Goalie", "GOALIE", 80, goalie=True),
    ]
    prospects = [
        _player("Goalie Prospect A", "GOALIE", 76, age=24, pot="A"),
        _player("Goalie Prospect B", "GOALIE", 75, age=23, pot="A-"),
        _player("Goalie Prospect C", "GOALIE", 74, age=22, pot="A-"),
        _player("Centre Prospect", "CENTER", 72, age=20, pot="B+"),
        _player("Defense Prospect", "LEFT_DEFENSE", 71, age=21),
        _player("Wing Prospect", "LEFT_WING", 70, age=20),
        _player("Centre Prospect Two", "CENTER", 69, age=19,
                pot="B-"),
        _player("Wing Prospect Two", "RIGHT_WING", 68, age=19,
                pot="C+"),
    ]
    return NS(team_name="Boston Bruins", division="Atlantic",
              roster=roster, lineup={str(i): p for i, p in
                                     enumerate(roster)},
              prospects=prospects, ahl_roster=[],
              goals_for=0, goals_against=0, wins=0, losses=0,
              salary_cap=95500000, iconic_games=[],
              inbox=NS(messages=[
                  NS(subject="Welcome", sender="Owner",
                     is_read=False)]))


def _sched(d, home, away, pre=True):
    return {"date": d, "home_team": NS(team_name=home),
            "away_team": NS(team_name=away), "league": "NHL",
            "preseason": pre}


def _game():
    team = _team()
    teams = [NS(team_name=n, division="Atlantic", wins=0, losses=0,
                goals_for=0, goals_against=0, games_played=0)
             for n in ATLANTIC]
    teams[0] = team
    game = NS(
        user_team=team, current_date=date(2026, 9, 15),
        league=NS(schedule=[
            _sched(date(2026, 9, 22), "Boston Bruins",
                   "Washington Capitals"),
            _sched(date(2026, 9, 24), "New York Rangers",
                   "Boston Bruins"),
            _sched(date(2026, 10, 8), "Boston Bruins",
                   "Chicago Blackhawks", pre=False),
        ], teams=teams),
        game_results=[], news_log=[])
    game.game_manager = game
    game.get_continue_state = lambda: ("Continue",
                                       [CAPTAINS, COACH])
    return game


def _hub(game):
    _app()
    from PySide6.QtWidgets import QPushButton
    from native_ui.main_window import HubPage
    shown = []
    main = NS(game=game, _BLOCKER_SCREEN_MAP={
        "captaincy_choice": "captains",
        "season_meeting": "season_meeting"})
    main.show_screen = shown.append
    main.on_continue = lambda: shown.append("continue")
    main.topbar = NS(inbox_btn=QPushButton("INBOX"))
    hub = HubPage(main)
    from native_ui.main_window import HUB_WIDGET_GROUPS
    hub._hub_visible = {g: {k for k, _l in d}
                        for g, d in HUB_WIDGET_GROUPS.items()}
    hub._hub_order = {g: [k for k, _l in d]
                      for g, d in HUB_WIDGET_GROUPS.items()}
    hub._panel_user_hidden = set()  # ignore dev-machine prefs
    hub._relayout_tiles(); hub._relayout_strip()
    return hub, main


def _texts(panel):
    from PySide6.QtWidgets import QLabel
    return [l.text() for l in panel.findChildren(QLabel)]


def test_inbox_badge_plain_red_number_topbar_inbox_2():
    game = _game()
    hub, main = _hub(game)
    hub._refresh_inbox_badge(game, game)
    assert hub.inbox_badge.text() == "2"
    assert "!" not in hub.inbox_badge.text()
    from native_ui.theme import TOKENS
    assert TOKENS["danger"] in hub.inbox_badge.styleSheet()
    assert main.topbar.inbox_btn.text() == "INBOX 2"
    assert TOKENS["danger"] in main.topbar.inbox_btn.styleSheet()


def test_continue_neutral_hero_team_accent_contrast_text():
    # Caleb 2026-12-29: solid club colour behind hero text looks
    # awful, and team colour is now accent-only (top bar, eyebrow,
    # hero border/arrow) over constant hub pops.
    from native_ui.main_window import HubPage
    assert HubPage._contrast_text("#FFB81C") == "#111111"  # gold
    assert HubPage._contrast_text("#0038A8") == "#ffffff"  # blue
    game = _game()
    hub, _main = _hub(game)
    hub._refresh_apply_theming("#0038A8", "#001", "#335")
    assert "background: #0038A8" not in hub.hero.styleSheet()
    # 2027-01: the button wears the app's one accent; the club's colour
    # is in the crests of the matchup, never behind the words.
    from native_ui.theme import TOKENS
    from native_ui import skin
    go = skin.sheet("#x { color: %s; }" % TOKENS["accent_dark"])
    assert go.split(": ")[1].split(";")[0] in hub.hero_go.styleSheet()
    assert hub._team_accent_hex not in hub.hero.styleSheet()
    assert "qlineargradient" not in hub.hero.styleSheet()
    assert hub._hero_fg == "#ffffff"
    assert "#ffffff" in hub.hero_next.styleSheet()


def test_preseason_strip_shows_strength_cap_prospects():
    game = _game()
    hub, _main = _hub(game)
    hub._refresh_strip_preseason(game, game, game.user_team,
                                 "Boston Bruins")
    labels = {k: c._lab.text() for k, c in hub._strip.items()}
    vals = {k: c._val.text() for k, c in hub._strip.items()}
    assert labels["record"] == "Roster strength"
    assert labels["pp"] == "Prospects"
    assert labels["cap"] == "Cap space"
    assert vals["pp"] == "8"
    assert vals["streak"] == "Sep 22"
    assert "preseason" in hub._strip["streak"]._sub.text()
    assert "\u2014" not in vals.values()


def test_atlantic_compact_all_zero_then_full_table():
    game = _game()
    hub, _main = _hub(game)
    rows = [{"name": n, "w": 0, "l": 0, "otl": 0, "pts": 0}
            for n in ATLANTIC]
    hub._fill_standings(rows, "Boston Bruins", "Atlantic",
                        "#ffb81c", "rgba(0,0,0,0.1)")
    assert "preseason" in hub.panel_stand._head.text()
    texts = _texts(hub.panel_stand)
    assert any("0-0-0" in t and "Oct 8" in t for t in texts)
    # Polish lane 3: full club rows (abbr + name + 0-0-0) fill the
    # stretched preseason panel; chips alone left a void.
    assert any(t.startswith("BOS") for t in texts)
    assert "GP" not in texts
    assert hub.panel_stand.minimumHeight() == 0
    rows[0].update(w=3, l=1, pts=6)
    hub._fill_standings(rows, "Boston Bruins", "Atlantic",
                        "#ffb81c", "rgba(0,0,0,0.1)")
    assert hub.panel_stand._head.text() == "Atlantic division"
    assert "GP" in _texts(hub.panel_stand)
    assert hub.panel_stand.minimumHeight() == 182


def test_schedule_panels_merged_camp_gap_explained():
    game = _game()
    hub, _main = _hub(game)
    hub.refresh(game)
    _app().processEvents()
    assert hub.panel_sched.isHidden()
    assert hub.panel_morale.isHidden()
    assert hub.panel_iconic.isHidden()
    assert hub.panel_form._head.text() == "Opening stretch"
    form_texts = _texts(hub.panel_form)
    assert any("Training camp" in t and "Sep 22" in t
               for t in form_texts)
    assert any("PRE" in t for t in form_texts)
    assert any("Training camp" in t
               for t in _texts(hub.panel_next))
    assert "Training camp" in hub.hero_next.text()
    assert hub.record_label.text() == "TRAINING CAMP"
    assert "preseason opener Sep 22" in hub.streak_pill.text()


def test_top_prospects_mix_positions_not_all_goalies():
    game = _game()
    hub, _main = _hub(game)
    hub._fill_prospects(game.user_team)
    texts = _texts(hub.panel_prosp)
    joined = " | ".join(texts)
    assert joined.count("Goalie Prospect") == 1
    assert "Centre Prospect" in joined
    assert "Defense Prospect" in joined
    assert "Wing Prospect" in joined


def test_ones_to_watch_includes_young_breakout():
    from native_ui.main_window import HubPage
    from native_ui.screens.base import _ovr
    picks = HubPage._ones_to_watch(_team().roster, _ovr)
    names = [p.full_name for p in picks]
    assert "Young Centre" in names
    assert any(p.is_goalie for p in picks)
    assert any("DEFENSE" in p.primary_position for p in picks)


def test_availability_compact_healthy_full_when_hurt():
    game = _game()
    hub, _main = _hub(game)
    hub._fill_availability(game.user_team)
    texts = _texts(hub.panel_inj)
    assert any("Full roster available" in t for t in texts)
    assert any("no concerns" in t for t in texts)
    # Polish lane 3: healthy panel stretches with a pinned footer
    # instead of capping at 96px atop a tall row (blank bottom).
    assert hub.panel_inj.maximumHeight() > 96
    assert any("Clean bill of health" in t
               for t in _texts(hub.panel_inj))
    game.user_team.roster[1].injury = NS(
        description="Upper body", games_remaining=6)
    game.user_team.roster[2].morale = 30
    hub._fill_availability(game.user_team)
    texts = _texts(hub.panel_inj)
    assert any("Top Centre" in t for t in texts)
    assert any("Poor" in t for t in texts)


def test_history_panel_designed_empty_until_content():
    game = _game()
    hub, _main = _hub(game)
    hub._fill_history(game.user_team)
    # Polish lane 3: enabled-but-empty panel shows a designed
    # empty state instead of silently vanishing.
    assert hub.panel_mile._hub_auto_hidden is False
    assert any("History starts now" in t
               for t in _texts(hub.panel_mile))
    game.user_team.iconic_games = [{
        "headline": "Comeback vs Toronto", "date": "2026-11-02",
        "score": "5-4 OT", "starred": True}]
    hub._fill_history(game.user_team)
    assert hub.panel_mile._hub_auto_hidden is False
    assert any("Comeback" in t for t in _texts(hub.panel_mile))


def test_customize_toggle_hides_and_restores_panel():
    game = _game()
    hub, _main = _hub(game)
    hub.refresh(game)
    _app().processEvents()
    assert not hub.panel_prosp.isHidden()
    hub._save_panel_prefs = lambda: None  # no dev-machine writes
    hub._toggle_panel("prosp", False)
    assert hub.panel_prosp.isHidden()
    hub._toggle_panel("prosp", True)
    assert not hub.panel_prosp.isHidden()


def test_default_hub_fits_one_screen_and_extra_widgets_scroll():
    """Caleb, 2026-12-31: no scrolling by default; players who add
    many widgets get a hub that scrolls to hold them."""
    from PySide6.QtWidgets import (QFrame, QScrollArea,
                                   QVBoxLayout, QWidget)
    from native_ui.main_window import HUB_WIDGET_GROUPS, TopBar
    from native_ui.theme import THEME_QSS
    game = _game()
    # Realistic dressed lineup (18+) so no set-your-lines task row.
    fillers = [_player("Filler %d" % i, "CENTER", 75)
               for i in range(12)]
    game.user_team.roster += fillers
    game.user_team.lineup.update(
        {str(100 + i): p for i, p in enumerate(fillers)})
    from native_ui.main_window import HubPage
    main = _hub(game)[1]
    main.sidebar = QWidget()    # the window's own header says the rest
    hub = HubPage(main)
    hub._has_career = True
    main.show_inbox = lambda: None
    main.show_section = lambda s: None
    main.go_back = lambda: None
    main.go_forward = lambda: None
    main.show_shortcuts_dialog = lambda: None
    main.topbar = TopBar(main)
    main.topbar.refresh_gating(True)
    main.topbar.set_main_menu_mode(False)
    host = QWidget()
    host.setStyleSheet(THEME_QSS)
    lay = QVBoxLayout(host)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    lay.addWidget(main.topbar)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setWidget(hub)
    lay.addWidget(scroll, 1)
    host.resize(1600, 1000)
    host.show()
    _app().processEvents()
    hub.refresh(game)
    _app().processEvents()
    hub._save_widget_prefs = lambda: None  # leave real settings alone

    def settle(w, h):
        host.resize(w, h)
        for _ in range(3):
            _app().processEvents()
        return scroll.verticalScrollBar().maximum()
    try:
        hub._hub_reset_layout()
        over = {size: settle(*size) for size in (
            (1280, 720), (1366, 768), (1600, 1000), (1920, 1080))}
        assert not any(over.values()), (over, hub.minimumHeight())
        assert scroll.horizontalScrollBar().maximum() == 0
        assert main.topbar.inbox_btn.text() == "INBOX 2"
        assert hub.inbox_badge.text() == "2"
        # Everything on: it scrolls, and no panel is squeezed.
        hub._hub_visible = {g: {k for k, _l in d}
                            for g, d in HUB_WIDGET_GROUPS.items()}
        hub._apply_widget_prefs()
        assert settle(1600, 1000) > 0
        for key, _label, attr in hub._PANEL_DEFS:
            panel = getattr(hub, attr)
            if panel.isVisible():
                assert panel.height() >= panel.minimumSizeHint().height(), key
        # Back to the default: one screen again, no leftover scroll.
        hub._hub_reset_layout()
        assert settle(1600, 1000) == 0
    finally:
        host.hide()
