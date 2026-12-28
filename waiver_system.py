#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Waiver placement fallback (ai_team_management demotion paths).

This module was imported by four AI demotion sites but never existed:
when the AHL add failed after the player had already been removed
from the NHL roster, the ImportError was swallowed and the player
vanished from the organization entirely. place_on_waivers now keeps
him in the org (AHL roster -- where a cleared player lands anyway),
flags the wire state, and records him on the team's waiver list so
the daily waiver tick / claim scan can see him. Loud on failure:
returns False and prints instead of silently orphaning the player.
"""
from __future__ import annotations


def place_on_waivers(team, player, league=None, app=None):
    """Put `player` on waivers from `team`. Returns True on success."""
    try:
        # Ownership (lane2 round 3): a club can only waive its own
        # player. The demotion paths call this after removing him
        # from the NHL roster, so org-list membership OR a matching
        # team_name (in-limbo demotee) both count as owned; anything
        # else is another club's player being adopted off the wire.
        _owned = any(player in (getattr(team, _a, None) or [])
                     for _a in ("roster", "ahl_roster", "prospects"))
        if not _owned and str(getattr(player, "team_name", "") or "") != \
                str(getattr(team, "team_name", "") or ""):
            print(f"WARNING: place_on_waivers refused: "
                  f"{getattr(player, 'full_name', player)!r} is not "
                  f"{getattr(team, 'team_name', '?')} property")
            return False
        from waiver_logic import WAIVER_DAYS, _place_on_wire, _wire
        if league is not None or app is not None:
            _place_on_wire(league, app, _wire(league, app), team, player,
                           "AI demotion")
        else:
            player.on_waivers = True
            player.waiver_days = WAIVER_DAYS
            wire = getattr(team, "waiver_list", None)
            if not isinstance(wire, list):
                wire = []
                team.waiver_list = wire
            if player not in wire:
                wire.append(player)
        # Never orphan: he stays in the organization while on the wire.
        in_org = any(player in (getattr(team, attr, None) or [])
                     for attr in ("roster", "ahl_roster", "prospects"))
        if not in_org:
            team.add_player(player, "ahl_roster")
        player.team_name = getattr(team, "team_name", player.team_name)
        return True
    except Exception as exc:
        print(f"WARNING: place_on_waivers failed for "
              f"{getattr(player, 'full_name', player)!r}: {exc}")
        return False
