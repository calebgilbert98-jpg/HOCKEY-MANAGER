"""Chris queue lane B regressions.

Logic-level where Qt is unavailable; source guards for UI wiring
that only a live Qt drive can exercise (noted per test).
"""
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def _game_with_mail(msgs):
    team = NS(inbox=NS(messages=msgs))
    return NS(game_manager=NS(user_team=team), user_team=None)


def test_important_email_stop_only_for_new_mail():
    from automated_season_flow import (
        important_inbox_ids, new_important_emails)
    old = NS(id=1, subject="Old offer", is_important=True)
    game = _game_with_mail([old])
    seen = important_inbox_ids(game)
    assert new_important_emails(game, seen) == []
    game.game_manager.user_team.inbox.messages.append(
        NS(id=2, subject="Trade offer", is_urgent=True))
    game.game_manager.user_team.inbox.messages.append(
        NS(id=3, subject="Newsletter", priority=1))
    game.game_manager.user_team.inbox.messages.append(
        NS(id=4, subject="Archived", is_important=True,
           is_archived=True))
    assert new_important_emails(game, seen) == ["Trade offer"]


def test_auto_advance_cancel_and_stuck_wiring():
    sf = _src("native_ui/screens/season_flow.py")
    mw = _src("native_ui/main_window.py")
    # Manual mode refused, pause point stops, email stops, reason shown
    assert "Manual never" in sf
    assert "reached a pause point" in sf
    assert "new_important_emails" in sf
    assert "_auto_status_lbl" in sf
    # Esc stops automation before navigating; overlay Stop button
    esc = mw.split("def _shortcut_escape")[1].split("def ")[0]
    assert "_stop_automation" in esc
    assert esc.index("_stop_automation") < esc.index("go_back")
    assert "Stop auto-advance" in _src(
        "native_ui/dialogs/sim_progress.py")


def test_entry_draft_pace_5s_and_never_sims_user_pick():
    d = _src("native_ui/screens/draft.py")
    assert '_PACE_SECS = {"1x": 5' in d
    tick = d.split("def _pace_tick")[1].split("def ")[0]
    assert "is_user_pick" in tick
    assert tick.index("is_user_pick") < tick.index("do_sim_pick")
    # parity: sort control like fantasy room
    assert "Sort: Potential" in d


def test_compare_verdict_excludes_contract_and_profile():
    c = _src("native_ui/screens/compare.py")
    assert '"Cap Hit", "Term Remaining"' in c
    assert '"numval": sal if sal else None' in c
    assert "yrs if yrs is not None else None" in c


def test_analytics_team_and_assist_pair_attrs():
    a = _src("native_ui/screens/analytics.py")
    assert 'getattr(self.game, "game_manager", None)' in a
    assert 'getattr(p, "full_name", None)' in a
    assert "p.player_id" not in a


def test_player_card_has_actions():
    p = _src("native_ui/screens/player_profile.py")
    for label in ("Compare", "Propose Trade", "Add to Shortlist",
                  "Scout Player", "Sign Extension"):
        assert label in p
    assert "_fill_actions" in p


def test_fantasy_contracts_cover_prospects_and_nhl_variant():
    f = _src("fantasy_draft.py")
    seg = f.split("def _assign_post_draft_contracts")[1]
    assert '"prospects"' in seg
    assert '"National Hockey League", "NHL", ""' in seg


def test_u23_pool_band():
    s = _src("native_ui/screens/scouting.py")
    assert '"U23"' in s
    assert "2: (0, 22)" in s  # under 23


def test_universe_undo_reset_and_setup_mode_reset():
    u = _src("native_ui/screens/universe_packs.py")
    assert "def _undo" in u and "def _reset" in u
    assert "_history" in u
    st = _src("native_ui/screens/setup.py")
    assert "def _reset_options" in st
    assert "Reset options to defaults" in st


def test_fantasy_checkbox_persistence_present():
    # Already fixed in head; guard against regression.
    st = _src("native_ui/screens/setup.py")
    assert "_init_option_state" in st
    assert "_setup_option_state" in st
