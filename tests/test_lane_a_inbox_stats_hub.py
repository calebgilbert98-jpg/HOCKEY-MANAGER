"""Lane A: clickable inbox names, stats Goalie/Team tabs, hub dwell.

(1) Every player/team name in the inbox list + reader is a link --
full, surname-only, first-name-only, initial, city, nickname and
alias forms -- with duplicates disambiguated by message context
and staff/place mentions never mislinked.
(2) Stats Goaltending / Team Records tabs switch and show content
even with a leftover skater Pos filter / empty record book.
(3) Hub refresh computes Continue blockers + inbox tiers once,
joins results through an index, and shows the loading overlay
only on first paint with truthful stage names.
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
    return QApplication.instance() or QApplication([])


def _player(pid, first, last, pos="CENTER"):
    return NS(id=pid, full_name="%s %s" % (first, last),
              first_name=first, last_name=last,
              primary_position=pos, age=27, overall=82,
              stats=NS(games_played=10, goals=5, assists=7, shots=40,
                       plus_minus=3, penalties_in_minutes=8, wins=6,
                       shutouts=1, shots_against=300, saves=276,
                       save_percentage=0.920, goals_against_avg=2.40,
                       goals_against=24))


def _league():
    aho = _player(1, "Sebastian", "Aho")
    miller_car = _player(3, "Micah", "Miller")
    craig = _player(6, "Craig", "Anderson", "GOALIE")
    miller_bos = _player(4, "Adam", "Miller")
    car = NS(team_name="Carolina Hurricanes", city="Carolina",
             division="Metropolitan", wins=10, losses=5, ot_losses=2,
             roster=[aho, miller_car], ahl_roster=[], prospects=[],
             staff=[NS(first_name="Craig", last_name="Anderson")],
             affiliate_team=NS(team_name="Chicago Wolves", roster=[],
                               staff=[]),
             inbox=NS(messages=[]))
    bos = NS(team_name="Boston Bruins", city="Boston",
             division="Atlantic", wins=9, losses=6, ot_losses=1,
             roster=[miller_bos, craig], ahl_roster=[], prospects=[],
             staff=[],
             affiliate_team=NS(team_name="Providence Bruins",
                               roster=[], staff=[]),
             inbox=NS(messages=[]))
    nyi = NS(team_name="NY Islanders", city="New York",
             division="Metropolitan", wins=8, losses=7, ot_losses=0,
             roster=[], ahl_roster=[], prospects=[], staff=[],
             inbox=NS(messages=[]))
    prov = NS(team_name="Providence Bruins", city="Providence",
              division="Unknown", wins=5, losses=5, ot_losses=0,
              roster=[], ahl_roster=[], prospects=[], staff=[],
              inbox=NS(messages=[]))
    edm = NS(team_name="Edmonton Oilers", city="Edmonton",
             division="Pacific", wins=11, losses=4, ot_losses=1,
             roster=[], ahl_roster=[], prospects=[], staff=[],
             affiliate_team=NS(team_name="Bakersfield Condors",
                               roster=[], staff=[]),
             inbox=NS(messages=[]))
    return car, [car, bos, nyi, edm, prov], aho


def _game():
    car, teams, aho = _league()
    game = NS(user_team=car, current_date=date(2026, 12, 29),
              league=NS(teams=teams, schedule=[], free_agents=[],
                        draft_prospects=[], prospects=[]),
              game_results=[], database_manager=None)
    game.game_manager = game
    game.get_continue_state = lambda: ("Continue", [])
    return game, car, aho


def _mentions(text, game, msg=None, field=None):
    import workflow_inbox as wi
    index = wi.build_name_index(game)
    ctx = wi.mention_context(msg, index) if msg is not None \
        else wi.text_context(text, index)
    return [(text[m["start"]:m["end"]], m["kind"], m["label"])
            for m in wi.find_mentions(text, index, ctx, field=field)]


# -- (1) mention resolution -------------------------------------------

def test_surname_first_initial_and_team_forms_link():
    game, _car, _aho = _game()
    assert ("Aho", "player", "Sebastian Aho") in _mentions(
        "Aho scored twice for the Hurricanes.", game)
    assert ("Hurricanes", "team", "Carolina Hurricanes") in \
        _mentions("Aho scored twice for the Hurricanes.", game)
    assert ("Sebastian", "player", "Sebastian Aho") in _mentions(
        "Sebastian is day-to-day.", game)
    assert ("S. Aho", "player", "Sebastian Aho") in _mentions(
        "S. Aho returned to practice.", game)
    assert ("Aho", "player", "Sebastian Aho") in _mentions(
        "Aho's line drove play.", game)
    assert ("Carolina", "team", "Carolina Hurricanes") in \
        _mentions("Carolina won in Boston.", game)
    assert ("NY Islanders", "team", "NY Islanders") in _mentions(
        "Opposition report: NY Islanders", game)
    assert ("New York Islanders", "team", "NY Islanders") in \
        _mentions("New York Islanders visit tonight.", game)
    assert ("Bakersfield Condors", "ahl",
            "Bakersfield Condors") in _mentions(
        "Bakersfield Condors announced a signing.", game)
    assert ("Bruins", "team", "Boston Bruins") in _mentions(
        "The Bruins won last night.", game)


def test_duplicate_surname_disambiguated_by_context():
    game, _car, _aho = _game()
    # Full name elsewhere in the message wins over the user-team
    # default.
    got = _mentions("Adam Miller scored. Miller celebrated.", game)
    assert ("Miller", "player", "Adam Miller") in got
    got = _mentions("Micah Miller recalled. Miller reports.", game)
    assert ("Miller", "player", "Micah Miller") in got
    # No other context: the user's own Miller is the sensible read
    # in the user's inbox.
    got = _mentions("Miller has been recalled.", game)
    assert got == [("Miller", "player", "Micah Miller")]
    # Related id in structured data wins outright.
    msg = NS(sender="League Office", sender_type="League",
             subject="Miller update", content="Miller is close.",
             related_player_id=4, related_team=None, action_data={})
    got = _mentions("Miller is close.", game, msg=msg)
    assert got == [("Miller", "player", "Adam Miller")]


def test_staff_and_place_mentions_never_mislink():
    game, _car, _aho = _game()
    # Scout sharing a goalie's name: no player link in role
    # context or as sender.
    assert _mentions("Scout: Craig Anderson filed it.", game) == []
    msg = NS(sender="Craig Anderson", sender_type="Scout",
             subject="Scouting Report: Micah Miller",
             content="Scout: Craig Anderson. Miller looks ready.",
             related_player_id=None, related_team=None,
             action_data={})
    assert _mentions("Craig Anderson", game, msg=msg,
                     field="sender") == []
    body = _mentions(msg.content, game, msg=msg)
    assert ("Miller", "player", "Micah Miller") in body
    assert all(label != "Craig Anderson" for _t, _k, label in body)
    # Head-coach naming is not a player mention.
    got = _mentions(
        "Bakersfield Condors announced today that Gary Martin "
        "has been named head coach", game)
    assert got == [("Bakersfield Condors", "ahl",
                    "Bakersfield Condors")]
    # City as a place does not link; city as a club does.
    assert _mentions("Welcome to Carolina. It is warm in "
                     "Carolina.", game) == []
    assert ("Carolina", "team", "Carolina Hurricanes") in \
        _mentions("Carolina announced a roster move.", game)
    # But the goalie himself still links in goalie context.
    got = _mentions("Craig Anderson made 40 saves. Anderson "
                    "was sharp.", game)
    assert ("Anderson", "player", "Craig Anderson") in got


def test_message_links_include_partial_mentions():
    import workflow_inbox as wi
    game, _car, _aho = _game()
    msg = NS(sender="Boston Bruins", sender_type="Team",
             subject="Aho available?",
             content="The Bruins asked about Sebastian. "
                     "Carolina has not replied.",
             related_player_id=None, related_team=None,
             action_data={})
    labels = [(k, l) for k, l, _t in
              wi.message_links(msg, wi.build_name_index(game))]
    assert ("team", "Boston Bruins") in labels
    assert ("player", "Sebastian Aho") in labels
    assert ("team", "Carolina Hurricanes") in labels


# -- (1) inbox UI -------------------------------------------------------

def _inbox_screen():
    _app()
    from game_classes import EmailMessage, EmailInbox
    from native_ui.screens.inbox import InboxScreen
    game, car, aho = _game()
    today = date(2026, 12, 29)
    msgs = [
        EmailMessage(
            sender="Craig Anderson", sender_type="Scout",
            subject="Scouting Report: Micah Miller",
            content="Scout: Craig Anderson. Miller looks ready. "
                    "Aho impressed the Hurricanes staff.",
            category="Scouting", date_sent=today,
            game_date_sent=today),
        EmailMessage(
            sender="League News Desk", sender_type="League",
            subject="Bakersfield Condors: Gary Martin named "
                    "head coach",
            content="Bakersfield Condors announced today that "
                    "Gary Martin has been named head coach.",
            category="League", date_sent=today,
            game_date_sent=today),
    ]
    car.inbox = EmailInbox(messages=list(msgs), unread_count=2)
    shown = []
    main = NS(game=game, _shown=shown)
    main.show_screen = shown.append
    main.show_player = lambda p: shown.append(("player", p.id))
    main.open_team = lambda t: shown.append(("team", t))
    screen = InboxScreen(game, main)
    screen.resize(1400, 900)
    screen.show()
    screen.refresh()
    _app().processEvents()
    return screen, main, msgs, aho


def _row_labels(screen):
    from PySide6.QtWidgets import QLabel
    labels = []
    for i in range(screen._list.count()):
        item = screen._list.item(i)
        widget = screen._list.itemWidget(item)
        if widget is not None:
            labels.extend(widget.findChildren(QLabel))
    return labels


def test_inbox_list_and_reader_names_are_links():
    screen, _main, msgs, _aho = _inbox_screen()
    row_html = "\n".join(l.text() for l in _row_labels(screen))
    # Subject full name, snippet surname, AHL team in subject.
    assert 'href="player:3"' in row_html      # Micah Miller
    assert 'href="ahl:Bakersfield Condors"' in row_html
    # Scout sender is not mislinked to the goalie.
    assert 'href="player:6"' not in row_html
    screen._open_message(msgs[0])
    _app().processEvents()
    assert 'href="player:3"' in screen._r_subject.text()
    assert 'href="player:6"' not in screen._r_meta.text()
    body = screen._r_body.toHtml()
    assert "player:3" in body                 # Miller (surname)
    assert "player:1" in body                 # Aho (surname)
    assert "team:Carolina Hurricanes" in body  # Hurricanes
    assert "player:6" not in body             # scout, not goalie


def test_inbox_link_hover_underline_cursor_and_click():
    from PySide6.QtCore import Qt, QPoint
    from PySide6.QtTest import QTest
    screen, main, msgs, _aho = _inbox_screen()
    # Subject label of the first row carries the Miller link.
    label = next(l for l in _row_labels(screen)
                 if 'href="player:3"' in l.text()
                 and "Scouting Report" in l.text())
    # Hover the link: underline + pointing hand.
    screen._on_link_hovered(label, "player:3")
    assert "text-decoration:underline" in label.text()
    assert label.cursor().shape() == Qt.PointingHandCursor
    screen._on_link_hovered(label, "")
    assert "text-decoration:underline" not in label.text()
    # Real click on the name navigates to the player and does
    # not open (or mark read) the message.
    QTest.mouseMove(label, QPoint(120, label.height() // 2))
    _app().processEvents()
    QTest.mouseClick(label, Qt.LeftButton, Qt.NoModifier,
                     QPoint(120, label.height() // 2))
    _app().processEvents()
    assert ("player", 3) in main._shown
    assert msgs[0].is_read is False
    # Clicking row text away from any name opens the message.
    label2 = next(l for l in _row_labels(screen)
                  if "Bakersfield Condors" in l.text()
                  and "Gary Martin" in l.text())
    QTest.mouseClick(label2, Qt.LeftButton, Qt.NoModifier,
                     QPoint(label2.width() - 8,
                            label2.height() - 4))
    _app().processEvents()
    assert msgs[1].is_read is True


def test_inbox_ahl_link_routes_to_ahl_screen():
    screen, main, _msgs, _aho = _inbox_screen()
    screen._on_link_activated("ahl:Bakersfield Condors")
    assert main._shown[-1] == "ahl"
    screen._on_link_activated("team:New York Islanders")
    assert main._shown[-1] == ("team", "NY Islanders")


# -- (2) stats tabs -----------------------------------------------------

def _stats_screen():
    _app()
    from native_ui.screens.stats import StatsScreen
    game, _car, _aho = _game()
    game.record_manager = None
    game.league_history = None
    game.shot_chart_store = None
    main = NS(game=game)
    main.show_player = lambda p: None
    main.show_screen = lambda s: None
    screen = StatsScreen(game, main)
    screen.resize(1400, 900)
    screen.show()
    screen.refresh()
    _app().processEvents()
    return screen


def _click_tab(tab_widget, idx):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    bar = tab_widget.tabBar()
    QTest.mouseClick(bar, Qt.LeftButton, Qt.NoModifier,
                     bar.tabRect(idx).center())
    _app().processEvents()


def _page_text(page):
    from PySide6.QtWidgets import QLabel, QTableWidget, QGroupBox
    texts = [l.text() for l in page.findChildren(QLabel)]
    texts += [g.title() for g in page.findChildren(QGroupBox)]
    for t in page.findChildren(QTableWidget):
        for r in range(t.rowCount()):
            for c in range(t.columnCount()):
                item = t.item(r, c)
                if item is not None:
                    texts.append(item.text())
    return "\n".join(texts)


def test_stats_goaltending_tab_switches_with_skater_filter():
    screen = _stats_screen()
    screen._on_fpos("F")  # leftover skater filter
    _click_tab(screen._leader_tabs, 2)  # Goaltending
    assert screen._leader_tabs.currentIndex() == 2
    assert screen.ltab == "goaltending"
    text = _page_text(screen._sub_pages["goaltending"])
    assert "Goaltending Leaders" in text
    assert "Craig Anderson" in text
    _click_tab(screen._leader_tabs, 0)
    assert screen.ltab == "scoring"


def test_stats_team_records_tab_switches_and_names_empty_book():
    screen = _stats_screen()
    _click_tab(screen.tabs, 3)            # NHL Records
    _click_tab(screen._nhlrec_tabs, 2)    # Team Records
    assert screen._nhlrec_tabs.currentIndex() == 2
    assert screen.rtab == "team"
    text = _page_text(screen._nhlrec_pages["team"])
    assert "Team Records" in text
    _click_tab(screen._nhlrec_tabs, 0)
    assert screen.rtab == "season"


def test_stats_refresh_resyncs_desynced_subtab():
    screen = _stats_screen()
    _click_tab(screen._leader_tabs, 2)
    screen.ltab = "scoring"  # desync: model behind the widget
    screen.refresh()
    _app().processEvents()
    assert screen.ltab == "goaltending"
    assert "Goaltending Leaders" in _page_text(
        screen._sub_pages["goaltending"])


# -- (3) hub dwell ------------------------------------------------------

def _hub():
    _app()
    from PySide6.QtWidgets import QPushButton
    from native_ui.main_window import HubPage
    game, car, _aho = _game()
    car.division = "Metropolitan"
    car.goals_for = 30
    car.goals_against = 20
    car.lineup = {}
    car.prospects = []
    calls = {"continue": 0}

    def _continue():
        calls["continue"] += 1
        return ("Continue", [{
            "id": "captaincy_choice", "title": "Name your captains",
            "detail": "Pick a C.", "action_id": "captains",
            "action_label": "Choose Captains"}])
    game.get_continue_state = _continue
    main = NS(game=game, _BLOCKER_SCREEN_MAP={
        "captaincy_choice": "captains"})
    main.show_screen = lambda s: None
    main.on_continue = lambda: None
    main.topbar = NS(inbox_btn=QPushButton("INBOX"))
    hub = HubPage(main)
    hub._panel_user_hidden = set()
    hub.resize(1400, 900)
    hub.show()
    return hub, game, calls


def test_hub_refresh_computes_blockers_once_and_no_overlay_repeat():
    hub, game, calls = _hub()
    hub.refresh(game)
    _app().processEvents()
    assert calls["continue"] == 1
    assert hub._hub_painted is True
    assert hub._loading.isHidden()
    # Repeat refresh: no loading overlay over existing content,
    # still exactly one blocker computation.
    shown = []
    hub._refresh_show_loading = shown.append
    hub.refresh(game)
    _app().processEvents()
    assert shown == []
    assert calls["continue"] == 2
    assert hub._loading.isHidden()
    assert "1 thing needs attention" in hub.ready_pill.text()


def test_hub_results_join_index_first_match_and_cache():
    hub, game, _calls = _hub()
    day = date(2026, 12, 20)
    results = [
        {"date": day, "home_team": "Carolina Hurricanes",
         "away_team": "Boston Bruins", "home_score": 4,
         "away_score": 2},
        {"date": day, "home_team": "Carolina Hurricanes",
         "away_team": "Boston Bruins", "home_score": 9,
         "away_score": 9},
    ]
    game.game_results = results
    entry = {"date": day, "home_team": "Carolina Hurricanes",
             "away_team": "Boston Bruins"}
    hit = hub._match_result(entry, game, game)
    assert hit["home_score"] == 4  # first match, as the scan did
    index = hub._results_index
    assert hub._match_result(entry, game, game)["home_score"] == 4
    assert hub._results_index is index  # cached, not rebuilt
    results.append({"date": day, "home_team": "Boston Bruins",
                    "away_team": "Carolina Hurricanes",
                    "home_score": 1, "away_score": 0})
    assert hub._match_result(
        {"date": day, "home_team": "Boston Bruins",
         "away_team": "Carolina Hurricanes"},
        game, game)["home_score"] == 1
