"""Every tab of the player page builds on a real player, without errors."""
import contextlib
import io
import logging
import os
import sys
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_every_tab_builds(caplog):
    from PySide6.QtWidgets import QApplication, QLabel
    app = QApplication.instance() or QApplication([])
    with contextlib.redirect_stdout(io.StringIO()):
        from game_manager import GameManager
        gm = GameManager()
        gm._headless_sim = True
        gm.apply_startup_settings({
            "database_size": "Small", "user_team": "Boston Bruins",
            "rng_seed": 9})
        gm.set_user_team("Boston Bruins")
        gm.setup_new_game()
    from native_ui.screens.player_profile import PlayerProfileScreen
    page = PlayerProfileScreen(gm, NS(
        game=gm, _navigating=False, show_screen=lambda *a: None,
        show_player=lambda p: None))
    skater = gm.user_team.roster[0]
    goalie = next(p for p in gm.user_team.roster
                  if p.primary_position.name == "GOALIE")
    rival = next(t for t in gm.league.teams
                 if t is not gm.user_team and t.roster).roster[0]
    with caplog.at_level(logging.WARNING):
        for player in (skater, goalie, rival):
            page.set_player(player)
            assert page._tabs.count() >= 6
            for i in range(page._tabs.count()):
                page._tabs.setCurrentIndex(i)
                app.processEvents()
                shown = [w.text() for w in
                         page._tabs.widget(i).findChildren(QLabel)]
                assert len(shown) > 3, (player.full_name,
                                        page._tabs.tabText(i), shown)
    assert not caplog.records, [r.getMessage() for r in caplog.records][:5]
