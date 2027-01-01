# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Small helpers shared by the player page and its tabs."""
from native_ui.safe import safe_call


def _history_season_label(season):
    try:
        y = int(season)
        return f"{y}-{str(y + 1)[-2:]}"
    except Exception:
        return str(season)


def _is_goalie(p):
    from position_utils import is_goalie as _shared_is_goalie
    return _shared_is_goalie(p)


def _to100(v):
    # Failure renders 50 but is counted by safe_call and surfaced by
    # the topbar degraded badge (audit2 #7) -- no longer silent.
    return safe_call(lambda: __import__("game_classes").to_100_scale(v),
                 50, context='player_profile/_to100') or 50
