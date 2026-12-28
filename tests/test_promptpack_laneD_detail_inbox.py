"""Lane D prompt 4: honest detail levels + inbox/continue dedupe."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_detail_levels_are_the_two_real_engine_paths():
    from sim_detail_levels import LEVELS, VALUES, normalize_level
    assert VALUES == ["full", "quick"]
    # Legacy 'scores' ran the lightweight path; it must read as quick.
    assert normalize_level("scores") == "quick"
    assert normalize_level("FULL") == "full"
    assert normalize_level(None) == "quick"
    assert normalize_level("bogus") == "quick"


def test_picker_label_shows_estimate():
    from sim_detail_levels import picker_label, estimate_note
    for v in ("full", "quick"):
        lab = picker_label(v)
        assert lab and ("slow" in lab.lower() or "fast" in lab.lower()
                        or "est" in lab.lower())
    assert estimate_note()


def test_normalize_detail_dict():
    from sim_detail_levels import normalize_detail
    assert normalize_detail({"NHL": "scores", "AHL": "full"}) == {
        "NHL": "quick", "AHL": "full"}
    assert normalize_detail(None) == {}
    assert normalize_detail("full") == {}


def _msg(**kw):
    from game_classes import EmailMessage
    base = dict(sender="League Office", subject="Trade offer",
                content="Body", category="Trade")
    base.update(kw)
    return EmailMessage(**base)


def test_inbox_exact_duplicate_dropped():
    from game_classes import EmailInbox
    inbox = EmailInbox()
    assert inbox.add_message(_msg()) is True
    assert inbox.add_message(_msg()) is False
    assert len(inbox.messages) == 1
    assert inbox.unread_count == 1


def test_inbox_distinct_mail_kept():
    from game_classes import EmailInbox
    inbox = EmailInbox()
    assert inbox.add_message(_msg()) is True
    assert inbox.add_message(_msg(subject="Other")) is True
    assert inbox.add_message(_msg(content="Different body")) is True
    assert len(inbox.messages) == 3


def test_inbox_fresh_decision_after_done_kept():
    from game_classes import EmailInbox
    inbox = EmailInbox()
    first = _msg(action_type="trade_offer", requires_response=True)
    assert inbox.add_message(first) is True
    # Same undecided decision again: duplicate stop, dropped.
    assert inbox.add_message(
        _msg(action_type="trade_offer", requires_response=True)) is False
    first.action_done = True
    # A fresh identical decision after the first was resolved is kept.
    assert inbox.add_message(
        _msg(action_type="trade_offer", requires_response=True)) is True
    assert len(inbox.messages) == 2


def test_inbox_recurring_identical_unread_suppressed():
    from datetime import date, timedelta
    from game_classes import EmailInbox
    inbox = EmailInbox()
    assert inbox.add_message(_msg(date_sent=date(2026, 9, 16))) is True
    # Same body a fortnight later, first copy still unread: suppressed.
    assert inbox.add_message(
        _msg(date_sent=date(2026, 9, 30))) is False
    # Once read, the recurring report lands again as a reminder.
    inbox.mark_all_read()
    assert inbox.add_message(
        _msg(date_sent=date(2026, 10, 14))) is True
    assert len(inbox.messages) == 2


def test_blocker_dedupe_presentation():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from native_ui.main_window import MainWindow
    b = {"id": "cap", "title": "Over cap", "detail": "Shed $1M"}
    same_id_diff = {"id": "cap", "title": "Over cap",
                    "detail": "Shed $2M"}
    out = MainWindow._dedupe_blockers([b, dict(b), same_id_diff, None])
    assert out == [b, same_id_diff]
    assert MainWindow._dedupe_blockers([]) == []
    assert MainWindow._dedupe_blockers(None) == []
