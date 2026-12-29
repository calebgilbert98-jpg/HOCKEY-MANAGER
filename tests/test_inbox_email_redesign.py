"""Inbox email redesign: true counts, archive, open-marks-read."""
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


def _game():
    from game_classes import EmailMessage, EmailInbox
    today = date(2026, 10, 15)
    msgs = [
        EmailMessage(sender="A", subject="unread important",
                     content="x", category="Trade", is_important=True,
                     date_sent=today, game_date_sent=today),
        EmailMessage(sender="B", subject="read", content="y",
                     category="Media", is_read=True,
                     date_sent=today, game_date_sent=today),
        EmailMessage(sender="C", subject="archived unread", content="z",
                     category="Media", is_archived=True,
                     date_sent=today, game_date_sent=today),
    ]
    inbox = EmailInbox(messages=list(msgs), unread_count=2)
    team = NS(team_name="Boston Bruins", roster=[], inbox=inbox)
    game = NS(user_team=team, current_date=today,
              league=NS(schedule=[], teams=[]), game_results=[])
    game.game_manager = game
    game.get_continue_state = lambda: ("Continue", [])
    return game, msgs


def _main(game):
    main = NS(game=game)
    main.show_screen = lambda s: None
    main.show_player = lambda p: None
    main.open_team = lambda t: None
    return main


def test_counts_are_actual_and_archived_excluded():
    from native_ui.screens.inbox import _filter_counts, _matches_filter
    game, msgs = _game()
    counts = _filter_counts(game)
    assert counts["unread"] == 1
    assert counts["important"] == 1
    assert counts["archived"] == 1
    assert counts["all"] == 2
    assert counts["Media"] == 1
    assert _matches_filter(msgs[2], "archived")
    assert not _matches_filter(msgs[2], "all")
    assert not _matches_filter(msgs[2], "unread")


def test_archive_roundtrip_persists_in_dict():
    from game_classes import EmailMessage
    _game_msgs = _game()[1]
    m = _game_msgs[0]
    m.is_archived = True
    back = EmailMessage.from_dict(m.to_dict())
    assert back.is_archived is True
    # Old saves without the field still load.
    d = m.to_dict()
    del d["is_archived"]
    assert EmailMessage.from_dict(d).is_archived is False


def test_open_marks_read_and_folder_text():
    _app()
    from native_ui.screens.inbox import InboxScreen
    game, msgs = _game()
    screen = InboxScreen(game, _main(game))
    screen.refresh()
    assert screen._pill_buttons["unread"].text() == "Unread (1)"
    assert screen._pill_buttons["important"].text() == "Important (1)"
    assert screen._pill_buttons["archived"].text() == "Archived (1)"
    screen._open_message(msgs[0])
    assert msgs[0].is_read is True
    assert screen._pill_buttons["unread"].text() == "Unread (0)"
    assert "unread important" in screen._r_subject.text()
    assert "Boston Bruins GM" in screen._r_meta.text()
    # Archive from reader, then it only lives in Archived.
    screen._on_toggle_archive()
    assert msgs[0].is_archived is True
    assert screen._pill_buttons["archived"].text() == "Archived (2)"
