# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Async MP trade assets: picks, prospects/rights, retention, cap, waivers.

Pure stdlib core (no tkinter, no sockets, no game imports at module
level) shared by the async rules core (``async_mp_league``), the wire
bridge (``multiplayer/async_bridge``) and the async window
(``async_mp_ui``). The one game-aware entry point,
:func:`canonical_extras_from_teams`, imports the cap/waiver engines
lazily so headless QA can use everything else without the game layer.

Trade payload (normalized form; legacy ``give``/``get`` player lists
keep working unchanged)::

    {"partner_team": id,
     "give": [player_id...],        # roster / AHL / prospect / rights
     "get": [player_id...],
     "give_picks": [pick_id...], "get_picks": [pick_id...],
     "retention_give": {player_id: pct},  # submitter retains on give
     "retention_get": {player_id: pct},   # partner retains on get
     "pick_protection": {pick_id: ""|"top-3"|"top-10"|"lottery"}}

Legacy ``retention`` is accepted as ``retention_give`` (the live-MP
proposal shape). ``partner_accepted`` / ``host_approved`` are never
copied by the sanitizer: consent and host approval arrive through
their own authenticated paths, never inside a client payload.

Cap model mirrors ``trade_engine._cap_ok_after``: a compliant club
must stay at/under the cap; an over-cap club's deal is legal only if
it strictly reduces its burden. Player ``cap_charge`` is what the
player currently counts against his owner's total (NHL roster: full
effective hit; AHL: burial/two-way charge; unsigned prospect/rights:
0), and a traded player lands on the matching list, so the same
charge (minus any new retention) is what he costs the receiver.
Retention amounts are pct of the effective cap hit
(salary - already-retained), exactly as ``trade_engine`` computes.
"""

from __future__ import annotations

import copy
import math

from roster_limits import active_roster_count

MAX_ID_LEN = 64
MAX_ASSETS_PER_SIDE = 12
MAX_RETENTION_PCT = 50
MAX_RETENTION_SLOTS = 3
MAX_RETAINED_AGGREGATE = 0.15
PICK_PROTECTIONS = ("", "top-3", "top-10", "lottery")


# ---------------------------------------------------------------------------
# Sanitization (wire / UI -> normalized payload)
# ---------------------------------------------------------------------------

def clean_id(value) -> str:
    return str(value or "").strip()[:MAX_ID_LEN]


def _clean_id_list(value, field):
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{field} must be a list")
    if len(value) > MAX_ASSETS_PER_SIDE:
        raise ValueError(
            f"{field} has more than {MAX_ASSETS_PER_SIDE} assets")
    out = []
    for item in value:
        pid = clean_id(item)
        if pid and pid not in out:
            out.append(pid)
    return out


def _clean_retention(value, allowed, field):
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{field} must be an object")
    if len(value) > MAX_ASSETS_PER_SIDE:
        raise ValueError(f"{field} has too many terms")
    out = {}
    for pid, pct in value.items():
        pid = clean_id(pid)
        if isinstance(pct, bool) or not isinstance(pct, (int, float)):
            raise ValueError(f"retention on {pid or '?'} must be a number")
        pct = float(pct)
        if not math.isfinite(pct) or not 0 < pct <= MAX_RETENTION_PCT:
            raise ValueError(
                f"retention must be 1-{MAX_RETENTION_PCT}% "
                f"(got {pct:g}% on {pid or '?'})")
        if pid not in allowed:
            raise ValueError(
                f"retention on {pid or '?'}: that player is not moving "
                f"in that direction")
        out[pid] = int(pct) if pct == int(pct) else pct
    return out


def sanitize_trade_payload(payload) -> dict:
    """Whitelist + normalize one trade payload. Raises ValueError with
    a player-readable reason on malformed input. Consent/approval
    flags are deliberately NOT copied."""
    if not isinstance(payload, dict):
        raise ValueError("trade payload must be an object")
    partner = clean_id(payload.get("partner_team"))
    if not partner:
        raise ValueError("trade needs a partner team")
    give = _clean_id_list(payload.get("give"), "give")
    get = _clean_id_list(payload.get("get"), "get")
    give_picks = _clean_id_list(payload.get("give_picks"), "give_picks")
    get_picks = _clean_id_list(payload.get("get_picks"), "get_picks")
    if not (give or get or give_picks or get_picks):
        raise ValueError("trade moves no assets")
    both = (set(give) & set(get)) | (set(give_picks) & set(get_picks))
    if both:
        raise ValueError(
            f"asset(s) on both sides of the trade: {', '.join(sorted(both))}")
    retention_give = _clean_retention(
        payload.get("retention_give", payload.get("retention")),
        set(give), "retention_give")
    retention_get = _clean_retention(
        payload.get("retention_get"), set(get), "retention_get")
    protection = {}
    raw_prot = payload.get("pick_protection")
    if raw_prot is not None:
        if not isinstance(raw_prot, dict):
            raise ValueError("pick_protection must be an object")
        if len(raw_prot) > 2 * MAX_ASSETS_PER_SIDE:
            raise ValueError("pick_protection has too many terms")
        for kid, prot in raw_prot.items():
            kid = clean_id(kid)
            prot = str(prot or "").strip()
            if prot not in PICK_PROTECTIONS:
                raise ValueError(f"unknown pick protection: {prot!r}")
            if prot and kid not in give_picks and kid not in get_picks:
                raise ValueError(
                    f"protection on pick {kid or '?'} that is not moving")
            if prot:
                protection[kid] = prot
    return {"partner_team": partner, "give": give, "get": get,
            "give_picks": give_picks, "get_picks": get_picks,
            "retention_give": retention_give,
            "retention_get": retention_get,
            "pick_protection": protection}


def sanitize_waiver_payload(payload) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("waiver claim payload must be an object")
    pid = clean_id(payload.get("player_id"))
    if not pid:
        raise ValueError("waiver claim needs a player")
    return {"player_id": pid}


def trade_asset_keys(payload):
    """Conflict keys for first-valid-wins: players and picks alike."""
    keys = [f"player:{p}" for p in payload.get("give", [])]
    keys += [f"player:{p}" for p in payload.get("get", [])]
    keys += [f"pick:{k}" for k in payload.get("give_picks", [])]
    keys += [f"pick:{k}" for k in payload.get("get_picks", [])]
    return keys


def is_mirror_trade(a_team, a_payload, b_team, b_payload) -> bool:
    """Same deal submitted from both sides (assets/retention swapped,
    protection identical -- it rides on the pick, not the submitter)."""
    if b_team != a_payload.get("partner_team"):
        return False
    if b_payload.get("partner_team") != a_team:
        return False
    a = sanitize_trade_payload(a_payload)
    b = sanitize_trade_payload(b_payload)
    return (sorted(b["give"]) == sorted(a["get"])
            and sorted(b["get"]) == sorted(a["give"])
            and sorted(b["give_picks"]) == sorted(a["get_picks"])
            and sorted(b["get_picks"]) == sorted(a["give_picks"])
            and b["retention_give"] == a["retention_get"]
            and b["retention_get"] == a["retention_give"]
            and b["pick_protection"] == a["pick_protection"])


def merged_retention(payload) -> dict:
    """Both sides' terms as one {player_id: pct} map -- the shape the
    canonical trade engine / live-MP proposal already consumes (it
    splits terms per side by outgoing assets)."""
    out = dict(payload.get("retention_give") or {})
    out.update(payload.get("retention_get") or {})
    return out


# ---------------------------------------------------------------------------
# Validation against canonical state (host authority)
# ---------------------------------------------------------------------------

def _info(player_info, pid):
    return (player_info or {}).get(pid) or {}


def _retention_amount(player_info, pid, pct):
    hit = int(_info(player_info, pid).get("cap_hit", 0) or 0)
    return int(round(hit * float(pct) / 100.0))


def validate_trade(payload, team_id, *, player_owners=None,
                   pick_owners=None, player_info=None, pick_info=None,
                   team_cap=None):
    """Validate a normalized trade for ``team_id``.

    Returns ``(ok, reason, detail, projection)``. ``projection`` is
    plain data (per-team cap before/after, retention amounts, roster
    deltas) the host can log/apply; it is ``{}`` on early rejection.
    Ownership is always checked. Picks/retention fail closed when the
    canonical data needed to verify them was not supplied. The cap
    check runs when cap data for both clubs is supplied (the real
    game always supplies it; bare rules-core tests may omit it).
    Consent is the league core's business, not checked here.
    """
    partner = payload.get("partner_team")
    give, get = list(payload.get("give", [])), list(payload.get("get", []))
    give_picks = list(payload.get("give_picks", []))
    get_picks = list(payload.get("get_picks", []))
    player_owners = player_owners or {}
    for p in give:
        if player_owners.get(p) != team_id:
            return (False, "not_your_player",
                    f"{team_id} does not own {p}.", {})
    for p in get:
        if player_owners.get(p) != partner:
            return (False, "not_partners_player",
                    f"{partner} does not own {p}.", {})
    if give_picks or get_picks:
        if not pick_owners:
            return (False, "pick_unverifiable",
                    "Draft-pick ownership is not available to verify "
                    "this trade.", {})
        for k in give_picks:
            if pick_owners.get(k) != team_id:
                return (False, "not_your_pick",
                        f"{team_id} does not own pick {k}.", {})
        for k in get_picks:
            if pick_owners.get(k) != partner:
                return (False, "not_partners_pick",
                        f"{partner} does not own pick {k}.", {})
        for k in give_picks + get_picks:
            if (_info(pick_info, k).get("expired")):
                return (False, "expired_pick",
                        f"Pick {k} is expired -- that draft already "
                        f"happened.", {})
    # Prospect rights: the rights holder must be the club moving him,
    # and expired rights are dead paper.
    for p, owner in [(p, team_id) for p in give] + \
            [(p, partner) for p in get]:
        info = _info(player_info, p)
        rights_team = str(info.get("rights_team") or "")
        if rights_team and rights_team != owner:
            return (False, "rights_holder_mismatch",
                    f"{owner} does not hold the rights to {p} "
                    f"({rights_team} does).", {})
        if info.get("rights_expired"):
            return (False, "rights_expired",
                    f"The rights to {p} have expired.", {})

    retention = {"give": dict(payload.get("retention_give") or {}),
                  "get": dict(payload.get("retention_get") or {})}
    amounts = {"give": {}, "get": {}}
    if retention["give"] or retention["get"]:
        if not player_info or not team_cap:
            return (False, "retention_unverifiable",
                    "Cap/retention data is not available to verify "
                    "retained-salary terms.", {})
        for side, retaining_team in (("give", team_id), ("get", partner)):
            cap_row = (team_cap or {}).get(retaining_team) or {}
            new_total = 0
            for pid, pct in retention[side].items():
                info = _info(player_info, pid)
                if int(info.get("cap_hit", 0) or 0) <= 0:
                    return (False, "retention_no_cap_hit",
                            f"{pid} has no cap hit to retain.", {})
                prior = [str(t) for t in info.get("retained_by") or []]
                if retaining_team in prior:
                    return (False, "retention_duplicate_club",
                            f"{retaining_team} is already retaining "
                            f"salary on {pid}'s contract.", {})
                if len(prior) >= 2:
                    return (False, "retention_two_club_limit",
                            "A contract can have salary retained by at "
                            f"most two clubs ({pid}).", {})
                amounts[side][pid] = _retention_amount(
                    player_info, pid, pct)
                if amounts[side][pid] <= 0:
                    return (False, "retention_no_cap_hit",
                            f"{pid} has no cap hit to retain.", {})
                new_total += amounts[side][pid]
            slots = int(cap_row.get("retention_slots_used", 0) or 0)
            if slots + len(retention[side]) > MAX_RETENTION_SLOTS:
                return (False, "retention_slot_limit",
                        f"{retaining_team} would exceed the "
                        f"{MAX_RETENTION_SLOTS} retention-slot limit "
                        f"({slots} used, {len(retention[side])} new).", {})
            limit = int(cap_row.get("cap_limit", 0) or 0)
            if limit > 0:
                aggregate = int(cap_row.get("retained_charge", 0) or 0)
                if aggregate + new_total > int(limit
                                                * MAX_RETAINED_AGGREGATE):
                    return (False, "retention_aggregate_limit",
                            f"{retaining_team} would exceed the 15% "
                            f"retained-salary aggregate "
                            f"(${aggregate + new_total:,} of "
                            f"${int(limit * MAX_RETAINED_AGGREGATE):,} "
                            f"allowed).", {})

    def charge(pid):
        return int(_info(player_info, pid).get("cap_charge", 0) or 0)

    def roster_delta(out_ids, in_ids):
        delta = 0
        for pid in in_ids:
            if _info(player_info, pid).get("kind") == "roster":
                delta += 1
        for pid in out_ids:
            if _info(player_info, pid).get("kind") == "roster":
                delta -= 1
        return delta

    # Movement clauses are warnings, not rejections: the player may
    # waive, and the canonical engine blocks an unwaived veto at
    # apply time. The preview must still surface it before consent.
    warnings = []
    for pid, dest in [(p, partner) for p in give] + \
            [(p, team_id) for p in get]:
        clause = str(_info(player_info, pid).get("clause") or "")
        if clause:
            warnings.append(
                f"{pid} has a {clause}; the league office will block "
                f"the move to {dest} unless he waives it.")
    projection = {
        "warnings": warnings,
        "retention_amounts": {**amounts["give"], **amounts["get"]},
        "roster_delta": {team_id: roster_delta(give, get),
                         partner: roster_delta(get, give)},
        "cap": {},
    }
    team_cap = team_cap or {}
    if team_id in team_cap and partner in team_cap:
        sides = (
            (team_id, give, get, amounts["give"], amounts["get"]),
            (partner, get, give, amounts["get"], amounts["give"]),
        )
        for club, out_ids, in_ids, kept, relief in sides:
            row = team_cap[club] or {}
            current = int(row.get("cap_charge", 0) or 0)
            limit = int(row.get("cap_limit", 0) or 0)
            projected = current
            projected -= sum(charge(p) for p in out_ids)
            projected += sum(kept.values())
            projected += sum(max(0, charge(p) - relief.get(p, 0))
                             for p in in_ids)
            projection["cap"][club] = {
                "before": current, "after": projected, "limit": limit,
                "space_after": limit - projected}
            if limit > 0:
                legal = (projected <= limit if current <= limit
                         else projected < current)
                if not legal:
                    if current <= limit:
                        detail = (f"{club} would be "
                                  f"${projected - limit:,} over the "
                                  f"${limit:,} cap after this trade "
                                  f"(${projected:,}).")
                    else:
                        detail = (f"{club} is already over the cap; "
                                  f"this trade must strictly reduce "
                                  f"its burden (${current:,} -> "
                                  f"${projected:,}).")
                    return False, "cap_exceeded", detail, projection
    return True, "", "", projection


def apply_trade_to_cap_state(team_cap, payload, team_id, projection):
    """Fold an accepted trade into the working cap state so the NEXT
    trade/claim in the same round validates against post-trade truth
    (cap charge, retention slots/aggregate, roster size)."""
    if not team_cap:
        return
    partner = payload.get("partner_team")
    amounts = projection.get("retention_amounts") or {}
    for club, side in ((team_id, "retention_give"),
                       (partner, "retention_get")):
        row = team_cap.get(club)
        if row is None:
            continue
        terms = payload.get(side) or {}
        row["retention_slots_used"] = int(
            row.get("retention_slots_used", 0) or 0) + len(terms)
        row["retained_charge"] = int(
            row.get("retained_charge", 0) or 0) + sum(
                amounts.get(pid, 0) for pid in terms)
    for club, cap_row in (projection.get("cap") or {}).items():
        if club in team_cap:
            team_cap[club]["cap_charge"] = cap_row["after"]
    for club, delta in (projection.get("roster_delta") or {}).items():
        if club in team_cap and "roster_size" in team_cap[club]:
            team_cap[club]["roster_size"] = int(
                team_cap[club]["roster_size"] or 0) + int(delta)


def validate_waiver_claim(player_id, team_id, *, waiver_wire,
                          player_owners=None, player_info=None,
                          team_cap=None):
    """Eligibility of one claim (priority ordering is the league's).
    Returns (ok, reason, detail). Roster/cap checks run when the
    canonical data is supplied; availability/ownership always run."""
    if player_id not in (waiver_wire or []):
        return (False, "player_not_available",
                f"{player_id} is not on the waiver wire.")
    if (player_owners or {}).get(player_id) == team_id:
        return (False, "waiver_own_player",
                f"{team_id} cannot claim its own player {player_id}.")
    _info_row = _info(player_info, player_id) if player_info else {}
    if _info_row.get("is_injured") or str(
            _info_row.get("ir_status", "None") or "None") \
            in ("IR", "LTIR"):
        return (False, "waiver_injured",
                f"{player_id} is injured/on IR and cannot be claimed.")
    row = (team_cap or {}).get(team_id) or {}
    roster_size = row.get("roster_size")
    if roster_size is not None and int(roster_size) >= 23:
        return (False, "waiver_roster_full",
                f"{team_id}'s roster is full (23); the claim cannot "
                f"be granted.")
    limit = int(row.get("cap_limit", 0) or 0)
    if limit > 0 and player_info is not None:
        hit = int(_info(player_info, player_id).get("cap_hit", 0) or 0)
        current = int(row.get("cap_charge", 0) or 0)
        if current + hit > limit:
            return (False, "waiver_cap_exceeded",
                    f"{team_id} needs ${hit:,} of cap room to claim "
                    f"{player_id} but has "
                    f"${max(0, limit - current):,}.")
    return True, "", ""


def apply_waiver_to_cap_state(team_cap, player_id, team_id, player_info):
    row = (team_cap or {}).get(team_id)
    if row is None:
        return
    hit = int(_info(player_info, player_id).get("cap_hit", 0) or 0)
    row["cap_charge"] = int(row.get("cap_charge", 0) or 0) + hit
    if "roster_size" in row:
        row["roster_size"] = int(row["roster_size"] or 0) + 1


# ---------------------------------------------------------------------------
# Canonical snapshot from live game objects (host only; lazy imports)
# ---------------------------------------------------------------------------

def canonical_extras_from_teams(team_objects, waiver_players=(),
                                league=None, current_date=None):
    """Build (pick_owners, player_info, pick_info, team_cap,
    waiver_priority) plain-data extras from canonical game state.

    ``team_objects`` are the league's Team objects; ``waiver_players``
    the current wire. Everything returned is JSON-able and carries no
    secrets -- it is host-side validation data, and only a GM's own
    slice is ever sent back to that GM (see AsyncMPLeague.summary).
    """
    try:
        from trade_engine import clause_of as _clause_of
    except Exception:
        _clause_of = None
    from salary_cap_system import (minor_league_cap_charge,
                                   retained_charge,
                                   retention_slots_used,
                                   total_cap_charge)

    pick_owners, pick_info, player_info, team_cap = {}, {}, {}, {}

    def note_player(player, owner_name, kind):
        pid = str(getattr(player, "id", "") or "")
        if not pid:
            return
        contract = getattr(player, "contract", None)
        salary = int(getattr(contract, "salary", 0) or 0) \
            if contract is not None else 0
        retained_amount = int(getattr(player, "retained_amount", 0) or 0)
        cap_hit = max(0, salary - retained_amount) if contract else 0
        if kind == "roster":
            cap_charge = cap_hit
        elif kind == "ahl":
            try:
                cap_charge = int(minor_league_cap_charge(player) or 0)
            except Exception:
                cap_charge = 0
        else:  # prospects / unsigned rights never count
            cap_charge = 0
        rights_team = str(getattr(player, "rights_team", "") or "")
        clause = ""
        if _clause_of is not None:
            try:
                clause = str((_clause_of(player) or ("", ""))[0] or "")
            except Exception:
                clause = ""
        player_info[pid] = {
            "clause": clause,
            "kind": "rights" if rights_team else kind,
            "list_kind": kind,
            "team": owner_name,
            "cap_hit": cap_hit,
            "cap_charge": cap_charge,
            "salary": salary,
            "retained_amount": retained_amount,
            "retained_by": [str(t) for t in
                            (getattr(player, "retained_by", None) or [])],
            "rights_team": rights_team,
            "rights_expiry_year": int(
                getattr(player, "rights_expiry_year", 0) or 0),
            "rights_type": str(getattr(player, "rights_type", "") or ""),
            "on_waivers": bool(getattr(player, "on_waivers", False)),
            "is_injured": bool(getattr(player, "is_injured", False)),
            "ir_status": str(getattr(player, "ir_status", "None")
                             or "None"),
        }

    for team in team_objects or []:
        name = str(getattr(team, "team_name", "") or "")
        if not name:
            continue
        for attr, kind in (("roster", "roster"), ("ahl_roster", "ahl"),
                           ("prospects", "prospect")):
            for player in getattr(team, attr, None) or []:
                note_player(player, name, kind)
        try:
            for picks in (getattr(team, "draft_picks", None)
                          or {}).values():
                for pick in picks or []:
                    kid = str(getattr(pick, "id", "") or "")
                    if not kid:
                        continue
                    pick_owners[kid] = name
                    try:
                        expired = bool(pick.is_expired)
                    except Exception:
                        expired = False
                    pick_info[kid] = {
                        "year": int(getattr(pick, "year", 0) or 0),
                        "round": int(getattr(pick, "round", 0) or 0),
                        "original_team": str(
                            getattr(pick, "original_team", "") or ""),
                        "current_team": name,
                        "protection": str(
                            getattr(pick, "protection", "") or ""),
                        "expired": expired,
                    }
        except Exception:
            pass
        try:
            charge = int(total_cap_charge(team) or 0)
        except Exception:
            charge = 0
        try:
            slots = int(retention_slots_used(team) or 0)
            retained = int(retained_charge(team) or 0)
        except Exception:
            slots, retained = 0, 0
        team_cap[name] = {
            "cap_limit": int(getattr(team, "salary_cap", 0) or 0),
            "cap_charge": charge,
            "retention_slots_used": slots,
            "retained_charge": retained,
            "roster_size": active_roster_count(team),
        }
    for player in waiver_players or []:
        pid = str(getattr(player, "id", "") or "")
        if pid and pid not in player_info:
            note_player(player, str(getattr(player, "team_name", "")
                                    or ""), "roster")
        elif pid:
            player_info[pid]["on_waivers"] = True

    waiver_priority = []
    if league is not None:
        try:
            import waiver_logic as _wl
            on_date = current_date
            if isinstance(on_date, str):
                from datetime import date as _date
                on_date = _date.fromisoformat(on_date[:10])
            waiver_priority = [str(getattr(t, "team_name", "") or "")
                               for t in _wl.waiver_priority_order(
                                   league, on_date)]
            waiver_priority = [t for t in waiver_priority if t]
        except Exception:
            waiver_priority = []
    if not waiver_priority:
        waiver_priority = sorted(team_cap)
    return {"pick_owners": pick_owners, "player_info": player_info,
            "pick_info": pick_info, "team_cap": team_cap,
            "waiver_priority": waiver_priority}


def copy_extras(extras):
    return copy.deepcopy(extras or {})
