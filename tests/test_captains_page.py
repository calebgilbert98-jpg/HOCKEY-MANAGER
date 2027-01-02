# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""The captains page shows what a captain is picked on (PD-37, Chris):
personality, leadership, teamwork, ability and experience."""
import os
import random

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

_APP = QApplication.instance() or QApplication([])


def test_candidates_show_the_five_things():
    from game_manager import GameManager
    from manager_career import get_player_personality
    from native_ui.screens.captains import CaptainsScreen
    from native_ui.screens.fog_display import leadership_word
    random.seed(4)
    gm = GameManager()
    gm._headless_sim = True
    gm.apply_startup_settings({
        "database_size": "Small", "fantasy_draft": False,
        "user_league": "NHL", "gm_name": "A"})
    gm.set_user_team("Detroit Red Wings")
    gm.setup_new_game()
    page = CaptainsScreen(gm, None)
    page.refresh()
    table = page._cand_table
    heads = [table.horizontalHeaderItem(c).text()
             for c in range(table.columnCount())]
    for need in ("OVR", "LEADERSHIP", "TEAMWORK", "PERSONALITY",
                 "NHL GAMES"):
        assert need in heads
    assert table.rowCount() > 10
    for row in range(table.rowCount()):
        p = table.item(row, 0).data(Qt.UserRole + 1)
        said = {h: table.item(row, c).text() for c, h in enumerate(heads)}
        assert said["PERSONALITY"] == get_player_personality(p)
        assert said["NHL GAMES"] == str(p.nhl_games_played)
        assert said["TEAMWORK"] == leadership_word(p.teamwork)
        assert str(p.teamwork) not in (said["TEAMWORK"], said["LEADERSHIP"])
