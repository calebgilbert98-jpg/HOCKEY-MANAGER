"""The coach meeting and check-in as conversations."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests.test_season_meeting_layout import _app, _screen  # noqa: E402


def _ask(screen):
    from PySide6.QtWidgets import QPushButton
    return [b for b in screen._options_inner.findChildren(QPushButton)
            if b.text() == "What do you think?"]


def test_asking_him_first_costs_nothing_and_works_once():
    screen = _screen("expectations")
    before = getattr(screen.coach, "gm_trust", 70)
    _ask(screen)[0].click()
    _app().processEvents()
    assert "playoff team" in screen._chat.text()
    assert getattr(screen.coach, "gm_trust", 70) == before
    assert screen.draft["stage"] == "expectations"
    assert not screen.draft["choices"]
    from PySide6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not _ask(screen)


def test_the_agreement_has_no_raw_words():
    from native_ui.screens import season_meeting_helpers as h
    text = " ".join(h.mandate_summary_lines({
        "expectation": "contend", "coach_assessment": "win_cup",
        "rookie_stance": "sheltered", "lines_owner": "coach",
        "tactics_owner": "gm", "deployer_notes": "X (stanley_cup) y",
    }, {}))
    assert "_" not in text and "--" not in text
    assert "Win the Cup" in text


def test_every_answer_in_the_check_in_has_words_he_would_say():
    import coach_checkins as m
    from native_ui.screens import coach_checkin as c
    said = {t for t in c._COACH_LINES}
    for band in ("ahead", "track", "behind", "far"):
        for f in m.EXPECTATION_FRAMINGS:
            assert f"{band}_{f}" in said
    for pool in c._COACH_LINES.values():
        for line in pool:
            assert "{" not in line and '"' not in line
            assert not line.startswith(("He ", "His "))


def test_what_he_says_is_shown_as_typed():
    _app()
    from native_ui.widgets.conversation import ChatLog
    from PySide6.QtWidgets import QLabel
    log = ChatLog()
    log.he_says("Sit <b>down</b> -- now.", 2)
    texts = [x.text() for x in log.findChildren(QLabel)]
    assert any("&lt;b&gt;" in t and "--" not in t for t in texts)
    assert any("trusts you more" in t for t in texts)
