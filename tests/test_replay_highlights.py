# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Replay's Highlights view shows what its help text promises."""
import pytest

pytest.importorskip("PySide6")
from native_ui.screens.replay import _is_highlight  # noqa: E402


@pytest.mark.parametrize("kind, details, shown", [
    ("GOAL", {}, True),
    ("FIGHT", {"player_id": 1, "opponent_id": 2, "winner_id": 2}, True),
    ("PENALTY_SHOT", {"player_id": 1}, True),
    ("PENALTY", {"minutes": 5}, True),
    ("PENALTY", {"minutes": 2}, False),
    ("SAVE", {"shot_quality": "high"}, True),
    ("SAVE", {"shot_quality": "low"}, False),
    ("HIT", {}, False),
])
def test_highlights(kind, details, shown):
    assert _is_highlight({"type": kind, "details": details}) is shown
