"""Shared position-shape helpers.

Player position arrives in several shapes depending on source: the
PlayerPosition enum (name GOALIE, value "G"), plain strings from
fantasy/save states ("G", "GOALIE", "Goalie"), or a ``position``
attribute fallback. Every _is_goalie copy in the codebase delegates
here so the shapes can never drift apart again.
"""

from enum import Enum

_KNOWN = {}


def is_goalie(player) -> bool:
    """True if player (or a bare position value) is a goalie.

    Accepts enum, "G", "GOALIE"/"GOALTENDER" strings (any case, with
    or without an enum-class prefix like "PlayerPosition.GOALIE"),
    and objects exposing primary_position/position. Never raises.
    """
    try:
        pos = getattr(player, "primary_position", None)
        if pos is None:
            pos = getattr(player, "position", None)
        if pos is None:
            pos = player
        elif type(pos) is str or isinstance(pos, Enum):
            # A position never changes what it is: looked up once.
            known = _KNOWN.get(pos)
            if known is None:
                known = _KNOWN[pos] = _reads_as_goalie(pos)
            return known
        return _reads_as_goalie(pos)
    except Exception:
        return False


def _reads_as_goalie(pos) -> bool:
    try:
        for candidate in (getattr(pos, "value", None),
                          getattr(pos, "name", None), pos):
            if candidate is None:
                continue
            token = str(candidate).strip().upper().rsplit(".", 1)[-1]
            if token in ("G", "GOALIE", "GOALTENDER"):
                return True
        return False
    except Exception:
        return False
