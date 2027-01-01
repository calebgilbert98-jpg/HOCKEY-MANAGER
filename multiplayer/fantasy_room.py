# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""The fantasy draft room shared between the host and joined players.

The host's league holds the draft. Joined players get the whole room with the
league sync, then one small message per pick, so the full league file is only
sent when the draft starts, ends or is rewound. No Qt here: the draft screen
calls these once a second while it is open.

Every message names the draft's ``room_epoch``. An undo or a pick swap raises
it, so a message from before the rewind is never applied after it.
"""
import logging
import time
import uuid

_log = logging.getLogger("puck_dynasty.mp")

PICK_SECONDS = 60       # a friend's clock when the room timer is off
LATE_GRACE = 5          # the message needs time to travel
GAP_SECONDS = 10        # ask for the whole league when a pick never arrives
BURST = 200             # longer runs are sent as one league sync


def manager_of(gm):
    return getattr(getattr(gm, "league", None), "fantasy_draft_manager", None)


def _epoch(mgr):
    return int(getattr(mgr, "room_epoch", 0) or 0)


def _name(team):
    return str(getattr(team, "team_name", "") or "")


def seconds_for(mgr):
    return int(getattr(mgr, "room_timer_seconds", 0) or 0) or PICK_SECONDS


# --- host -------------------------------------------------------------------

def sync_all(gm, label="Fantasy draft"):
    host = getattr(gm, "mp_host", None)
    if host is None:
        return
    try:
        host.broadcast_state_async(label)
    except Exception:
        _log.exception("fantasy draft sync failed")


def share_picks(gm, mgr, before):
    """Tell everyone about the picks made since slot ``before``."""
    host = getattr(gm, "mp_host", None)
    if host is None or mgr is None or mgr.current_pick == before:
        return
    made = mgr.draft_picks[before:mgr.current_pick]
    if manager_of(gm) is not mgr or len(made) > BURST or not made:
        sync_all(gm)        # finished, rewound, or a long run
        return
    for pk in made:
        try:
            host.broadcast_draft_update(
                "fantasy", pk.overall_pick, pk.round_num, _name(pk.team),
                str(getattr(pk.player, "full_name", "?")),
                player_id=str(getattr(pk.player, "id", "")),
                epoch=_epoch(mgr))
        except Exception:
            _log.exception("fantasy pick notice failed")
            return


def rewound(gm, mgr):
    """The order or the past picks changed: older messages are void."""
    mgr.room_epoch = _epoch(mgr) + 1
    if getattr(gm, "mp_host", None) is None:
        return
    gm._mp_fantasy_clock = None
    sync_all(gm)


def peer_for(gm, team):
    """The joined player's session when they run ``team`` and are online."""
    if getattr(gm, "mp_host", None) is None or team is None:
        return None
    return gm._mp_peer_session_for_team(_name(team)) or None


def host_tick(gm, is_friend, auto_pick, now=None):
    """Keep a friend's clock running. ``is_friend(mgr, team)`` says whether
    another person runs the club; ``auto_pick()`` picks for it.

    Returns None (no friend is up), "syncing", "offline", "waiting" or
    "picked" (time ran out and the Assistant GM picked).
    """
    mgr = manager_of(gm)
    host = getattr(gm, "mp_host", None)
    pick = mgr.get_current_pick() if mgr is not None and host is not None \
        and mgr.draft_started else None
    if pick is None or not is_friend(mgr, pick.team):
        gm._mp_fantasy_clock = None
        return None
    peer = peer_for(gm, pick.team)
    if not peer:
        gm._mp_fantasy_clock = None
        return "offline"
    now = time.time() if now is None else now
    clock = getattr(gm, "_mp_fantasy_clock", None)
    if clock and clock["overall"] == pick.overall_pick \
            and clock["team_name"] == _name(pick.team) \
            and clock["peer"] == peer and clock["epoch"] == _epoch(mgr):
        if now < clock["deadline"] + LATE_GRACE:
            return "waiting"
        gm._mp_fantasy_clock = None
        auto_pick()
        return "picked"
    gm._mp_fantasy_clock = None
    if getattr(host, "snapshot_busy", False):
        return "syncing"    # the clock starts once the room has arrived
    clock_id, seconds = uuid.uuid4().hex[:10], seconds_for(mgr)
    if not host.send_fantasy_draft_clock(
            peer, clock_id, _name(pick.team), pick.overall_pick,
            pick.round_num, [], [], [], seconds=seconds, epoch=_epoch(mgr)):
        return "offline"
    gm._mp_fantasy_clock = {
        "clock_id": clock_id, "team_name": _name(pick.team),
        "overall": pick.overall_pick, "epoch": _epoch(mgr), "peer": peer,
        "deadline": now + seconds}
    return "waiting"


def take_pick(gm, team, params):
    """A joined player's pick arrives. Returns (ok, detail, broadcast)."""
    mgr, clock = manager_of(gm), getattr(gm, "_mp_fantasy_clock", None)
    if mgr is None or not clock:
        return False, "No fantasy pick is waiting on you.", False
    if str(params.get("clock_id", "") or "") != clock["clock_id"]:
        return False, "That clock expired.", False
    pick = mgr.get_current_pick()
    if pick is None or pick.overall_pick != clock["overall"] \
            or clock["epoch"] != _epoch(mgr):
        return False, "The draft moved on.", False
    if not _name(team) == clock["team_name"] == _name(pick.team):
        return False, "It's not your club's pick.", False
    wanted = str(params.get("player_id", "") or "")
    player = next((p for p in mgr.get_available_players()
                   if str(getattr(p, "id", "")) == wanted), None)
    if player is None:
        return False, "That player is already drafted.", False
    legal, why = mgr.pick_legality(pick.team, player)
    if not legal:
        return False, why, False
    before = mgr.current_pick
    if not mgr.make_pick(player, enforce_legality=True):
        return False, "The pick didn't go through.", False
    gm._mp_fantasy_clock = None     # a refused pick keeps the clock
    mgr.assign_drafted_player(pick.team, player)
    share_picks(gm, mgr, before)
    return True, f"Drafted {player.full_name} (#{pick.overall_pick}).", False


# --- joined player ----------------------------------------------------------

def on_update(gm, payload):
    """Remember one pick from the host, then apply what fits."""
    log = getattr(gm, "_mp_fantasy_log", None)
    if log is None:
        log = gm._mp_fantasy_log = {}
    log[(int(payload.get("epoch", 0) or 0),
         int(payload.get("overall", 0) or 0))] = str(
             payload.get("player_id", "") or "")
    catch_up(gm)


def catch_up(gm, now=None):
    """Apply every pick that follows on from this copy of the room. A league
    sync can arrive older than the picks already announced, so they are kept
    and applied again on top of it."""
    mgr = manager_of(gm)
    if mgr is None:
        return 0
    log = getattr(gm, "_mp_fantasy_log", None) or {}
    epoch, done = _epoch(mgr), 0
    while True:
        pick = mgr.get_current_pick()
        pid = log.get((epoch, pick.overall_pick)) if pick else None
        if not pid:
            break
        player = next((p for p in mgr.get_available_players()
                       if str(getattr(p, "id", "")) == pid), None)
        if player is None or not mgr.make_pick(player):
            break
        mgr.assign_drafted_player(pick.team, player)
        done += 1
    here = pick.overall_pick if pick else len(mgr.draft_picks) + 1
    for key in [k for k in log if k < (epoch, here)]:
        del log[key]
    # Something newer is known but doesn't connect: a message went missing.
    now = time.time() if now is None else now
    if not log:
        gm._mp_fantasy_gap = None
    elif getattr(gm, "_mp_fantasy_gap", None) is None:
        gm._mp_fantasy_gap = now
    elif now - gm._mp_fantasy_gap > GAP_SECONDS:
        gm._mp_fantasy_gap = now
        try:
            gm.mp_client.request_state()
        except Exception:
            _log.exception("fantasy draft resync failed")
    return done


def on_clock(gm, payload):
    """The host put this player's club on the clock."""
    gm._mp_fantasy_answer = {
        "clock_id": str(payload.get("clock_id", "") or ""),
        "team_id": str(payload.get("team_id", "") or ""),
        "overall": int(payload.get("overall", 0) or 0),
        "epoch": int(payload.get("epoch", 0) or 0),
        "deadline": time.time() + int(payload.get("seconds", 0)
                                      or PICK_SECONDS),
        "answered": False}
    catch_up(gm)


def my_clock(gm):
    """This player's live clock for the pick that is up, else None."""
    mgr, clock = manager_of(gm), getattr(gm, "_mp_fantasy_answer", None)
    pick = mgr.get_current_pick() if mgr is not None else None
    if not clock or pick is None or clock["overall"] != pick.overall_pick \
            or clock["epoch"] != _epoch(mgr) \
            or clock["team_id"] != _name(pick.team):
        return None
    return clock


def send_pick(gm, player_id):
    """Send this player's choice. Returns "" or the reason it can't go."""
    mgr, clock = manager_of(gm), my_clock(gm)
    if clock is None:
        return "The host hasn't put you on the clock yet."
    if clock["answered"]:
        return "Your pick is on its way to the host."
    player = next((p for p in mgr.get_available_players()
                   if str(getattr(p, "id", "")) == str(player_id)), None)
    if player is None:
        return "that player is not available"
    legal, why = mgr.pick_legality(mgr.get_current_pick().team, player)
    if not legal:
        return why
    clock["answered"] = True
    try:
        gm.mp_client.send_action("fantasy_draft_pick", {
            "team_id": clock["team_id"], "clock_id": clock["clock_id"],
            "player_id": str(player_id)})
    except Exception as e:
        clock["answered"] = False
        return f"Your pick could not be sent: {e}"
    return ""


def on_rejected(gm, reason=""):
    """The host refused the pick: the clock is still running, so pick again."""
    clock = getattr(gm, "_mp_fantasy_answer", None)
    if clock:
        clock["answered"] = False


def own_queue(gm, mgr):
    """A joined player's wish list. The synced one is the host's."""
    if getattr(gm, "_mp_fantasy_queue", None) is None:
        gm._mp_fantasy_queue = [
            str(x) for x in getattr(gm, "fantasy_prequeue_ids", None) or []]
    gone = {str(x) for x in getattr(mgr, "_drafted_ids", None) or ()}
    gm._mp_fantasy_queue = [x for x in gm._mp_fantasy_queue if x not in gone]
    mgr.user_queue = gm._mp_fantasy_queue


def room_closed(gm):
    """No draft is live here: forget the last one."""
    gm._mp_fantasy_queue = None
    gm._mp_fantasy_answer = None
