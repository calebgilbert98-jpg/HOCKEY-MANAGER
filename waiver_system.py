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


def _injured_or_ir(player):
    return bool(getattr(player, "is_injured", False)) or str(
        getattr(player, "ir_status", "None") or "None") in ("IR", "LTIR")


def _has_nmc(player):
    return bool(getattr(getattr(player, "contract", None),
                        "no_movement_clause", False)) or bool(
        getattr(player, "no_movement_clause", False))


def place_on_waivers(team, player, league=None, app=None):
    """Put `player` on waivers from `team`. Returns True on success."""
    try:
        from game_classes import is_human_managed as _ihm_ws
        if _ihm_ws(team):
            return False  # AI demotion paths never waive a human club
    except Exception:
        pass
    try:
        # Real NHL: an NMC blocks waiver placement (and the AHL
        # assignment after it) without consent; AI paths don't ask.
        if _has_nmc(player):
            print(f"WARNING: place_on_waivers refused: "
                  f"{getattr(player, 'full_name', player)!r} has an NMC")
            return False
        # Injured/IR/LTIR players cannot be waived (human UI rule;
        # AI demotion paths must not supply them to the wire).
        if _injured_or_ir(player):
            print(f"WARNING: place_on_waivers refused: "
                  f"{getattr(player, 'full_name', player)!r} is "
                  f"injured/on IR")
            return False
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
            player.waiver_placed_by_human = False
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
        # Assignment in transit (2026-12-29 cap audit, see
        # waiver_logic._place_on_wire): the no-league fallback must
        # also move him off the NHL roster list, or the raw cap total
        # counts his full hit while the gate counts buried charge.
        _roster = getattr(team, "roster", None)
        _ahl = getattr(team, "ahl_roster", None)
        if _roster is not None and player in _roster:
            _roster.remove(player)
            if _ahl is not None and player not in _ahl:
                _ahl.append(player)
            try:
                import roster_limits as _rl_wire
                _rl_wire.scrub_team_lineup(team)
            except Exception:
                pass
        player.team_name = getattr(team, "team_name", player.team_name)
        return True
    except Exception as exc:
        print(f"WARNING: place_on_waivers failed for "
              f"{getattr(player, 'full_name', player)!r}: {exc}")
        return False


def demote_or_waive(team, player, league=None, app=None, ordered=False):
    """AI demotion, user/AI shared mechanics (audit C2).

    Waiver-eligible players are exposed on the wire (2-day clock;
    active count and gate already treat wire players as in transit
    at expected buried charge, so same-day compliance survives).
    Waiver-exempt players assign straight to the AHL. NMC players
    are never demoted here. Returns True if the player left the
    active NHL roster (wire or AHL), False if he stayed.

    A person's club is left alone unless its GM ordered the move
    (`ordered`), as with Delegate to Assistant GM.
    """
    try:
        from game_classes import is_human_managed as _ihm_ws2
        if _ihm_ws2(team) and not ordered:
            return False
    except Exception:
        pass
    try:
        if _has_nmc(player):
            return False
        if _injured_or_ir(player):
            return False
        if getattr(player, "on_waivers", False):
            return True  # already in transit off the active roster
        try:
            from waiver_logic import is_waiver_eligible
            eligible = bool(is_waiver_eligible(player))
        except Exception:
            eligible = int(getattr(player, "age", 0) or 0) >= 25
        # PD-21 claim-and-bury: exempt-but-just-claimed still needs
        # re-waivers for a bury within 30 days of the claim.
        if not eligible:
            try:
                import exploit_rulings_pd21 as _pd21_wsys
                if _pd21_wsys.claim_bury_block_reason(
                        player, getattr(team, "team_name", ""),
                        getattr(app, "current_date", None)):
                    eligible = True
            except Exception:
                pass
        if eligible:
            return place_on_waivers(team, player, league=league, app=app)
        roster = getattr(team, "roster", None)
        ahl = getattr(team, "ahl_roster", None)
        if roster is not None and player in roster:
            roster.remove(player)
        if ahl is not None and player not in ahl:
            ahl.append(player)
        try:
            import ahl_system as _ahl
            _ahl.stamp_ahl_assignment(player)
        except Exception:
            pass
        player.team_name = getattr(team, "team_name", player.team_name)
        return True
    except Exception as exc:
        print(f"WARNING: demote_or_waive failed for "
              f"{getattr(player, 'full_name', player)!r}: {exc}")
        return False
