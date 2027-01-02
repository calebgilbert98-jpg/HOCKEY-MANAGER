# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Delegate to Assistant GM: one-click sensible resolution per blocker.

Every Continue blocker gets a visible "Delegate to Assistant GM" option.
Where the blocker already carries an ``auto_action`` (captains, season
meeting, cap/LTIR shed, roster demote/recall, injured-dressed scrub) the
delegate runs exactly that -- the same code path headless sims use, never
a second, divergent implementation. Blockers that historically had no
auto_action for a real user get a safe one here:

  * fantasy_draft   -- begin (if needed) and draft to completion; the
                       user's queue is honoured first, then the Assistant
                       GM recommendation (auto_pick_user).
  * entry_draft     -- draft to completion; user picks take the queue /
                       Assistant GM recommendation, AI clubs use the war
                       room's own sim-pick logic, then finalize.
  * salary_floor    -- the AI floor-enforcement signings (was headless
                       only; a real user under the floor had no delegate).
  * dress_minimum   -- the still-short variant re-runs the emergency
    (still-short)      cascade (recalls/claims/signings/fillers).
  * inbox_decision  -- a published, conservative default per decision
                       type (decline trades, qualify RFAs, keep buyout
                       candidates, renew staff 2 yrs, accept fines and
                       arbitration awards, match offer sheets only when
                       the AAV fits the cap space).

Blockers with NO safe delegate (season-integrity halt, a compliance
check that crashed, a parked question card) are never hidden and never
faked: ``plan_for`` reports them unavailable with the reason, and the UI
renders a disabled Delegate button carrying that reason.

Nothing here is silent. ``run_delegate`` snapshots the club before/after,
diffs it, captures the auto-action's own news lines, re-checks whether
the blocker actually cleared, posts a summary to the news feed, and
returns a report the UI shows. Undo is offered where it is feasible
(letters, mandate, lineup, roster/AHL/FA membership, IR/waiver flags,
signed contracts); drafts and inbox decisions are irreversible and say
so BEFORE they run (``confirm=True`` in the plan).

Pure logic, no Qt imports at module level: the draft-room helpers are
imported lazily inside the two draft completers.
"""

import copy

# Blockers whose delegate cannot be undone: the UI must confirm first,
# with the plan text spelling out exactly what will happen.
CONFIRM_IDS = {"fantasy_draft", "entry_draft"}

# Blockers where snapshot-restore undo is feasible (fully or mostly;
# the report names anything that could not be restored).
UNDOABLE_IDS = {
    "captaincy_choice", "season_meeting", "injured_dressed",
    "roster_limit_23", "dress_minimum", "salary_cap",
    "ltir_compliance", "salary_floor", "set_lines",
}

# Published per-blocker plan: what the Assistant GM will do, in plain
# language, shown on the button tooltip / confirm / report. Never hidden.
_PLANS = {
    "captaincy_choice": (
        "Name the captain and two alternates by leadership and tenure "
        "(the same auto-pick the headless sim uses)."),
    "season_meeting": (
        "Hold the season meeting with your head coach and agree the "
        "mandate the AI clubs get (expectations, rookie plan, lines "
        "and whiteboard ownership)."),
    "salary_cap": (
        "Shed salary waiver-safe: release unsigned players, LTIR "
        "eligible injured players, demote waiver-safe players. Never "
        "risks a valuable player on waivers, never demotes an NMC."),
    "ltir_compliance": (
        "Shed waiver-safe salary until the healed player(s) can be "
        "activated off LTIR, then activate them."),
    "salary_floor": (
        "Sign free agents on 1-year deals at their asking price until "
        "payroll reaches the salary floor. With a full roster, first put "
        "the injured on IR or send down a low-risk player."),
    "roster_limit_23": (
        "Demote waiver-exempt / low-risk players to the AHL until the "
        "active roster is at 23. If that is not enough, put the injured "
        "on IR."),
    "dress_minimum": (
        "Run the emergency cascade: IR stash if needed, AHL recalls, "
        "waiver claims, cheapest fitting free-agent signings, league "
        "fillers -- until 18 skaters + 2 goalies can dress."),
    "set_lines": (
        "Dress the best lineup (Auto Best: all lines and units) and "
        "save it."),
    "injured_dressed": (
        "Replace injured/IR players in the dressed lineup with the "
        "best healthy scratches."),
    "fantasy_draft": (
        "Run the whole fantasy draft now. Your picks take your queue "
        "first, then the Assistant GM's top recommendation; AI clubs "
        "draft as usual. This cannot be undone."),
    "entry_draft": (
        "Draft to completion now. Your picks take your queue first, "
        "then the Assistant GM's recommendation; AI clubs use their "
        "head-scout boards. This cannot be undone."),
}

# What the GM can do himself when the delegate could not clear it.
_NEXT_STEP = {
    "salary_floor": (
        "To clear it yourself, sign a free agent whose salary covers the "
        "gap. If your roster is full, put an injured player on IR or send "
        "someone down first."),
    "roster_limit_23": (
        "To clear it yourself, open Roster and choose who to waive, send "
        "down or trade. Everyone left would be at risk on waivers."),
}

_INBOX_PLANS = {
    "trade_offer": "Decline the trade offer (never accept a trade sight unseen).",
    "trade_counter": "Walk away from the counter (never accept a trade sight unseen).",
    "contract_counter": "Walk away from the contract counter -- no new commitment.",
    "rfa_qualifying": "Extend qualifying offers to every undecided RFA, keeping their rights.",
    "buyout_window": "Keep every buyout candidate -- no dead cap taken on.",
    "staff_renewal": "Re-sign every undecided staffer for 2 years (the recommended term, same salary).",
    "media_fine_response": "Accept the league fine and move on.",
    "offer_sheet_match": "Match the offer sheet only if its AAV fits your cap space; otherwise decline and take the pick compensation.",
    "offer_sheet_trade_alt": "Decline the trade alternative and take the pick compensation.",
    "arbitration_walkaway": "Accept the arbitration award (walking away would lose him as a UFA).",
}


def _bid(blocker):
    return str((blocker or {}).get("id") or "")


def _user_team(game):
    gm = getattr(game, "game_manager", None) or game
    return getattr(gm, "user_team", None) or getattr(game, "user_team", None)


def _league(game):
    gm = getattr(game, "game_manager", None) or game
    return getattr(gm, "league", None) or getattr(game, "league", None)


def _find_inbox_message(game, blocker):
    team = _user_team(game)
    msgs = list(getattr(getattr(team, "inbox", None), "messages", None)
                or [])
    mid = str((blocker or {}).get("message_id") or "")
    for m in msgs:
        if mid and str(getattr(m, "id", "") or "") == mid:
            return m, msgs
    return None, msgs


def _unavailable_reason(blocker):
    bid = _bid(blocker)
    if bid == "season_integrity":
        return ("No delegate: this is a data-integrity halt, not a task. "
                "The Assistant GM cannot invent the missing games -- "
                "save the career and report it.")
    if bid.startswith("compliance_check_failed"):
        return ("No delegate: the compliance check itself crashed, so "
                "there is nothing safe to resolve until it can run. "
                "Save the career and report it.")
    if bid.startswith("q:"):
        return ("No delegate: a parked question is waiting on its own "
                "screen. The Assistant GM will not answer a live call "
                "for you -- go to it and decide.")
    return None


def plan_for(game, blocker):
    """Delegate plan for one blocker: availability, label, plain-language
    description, whether to confirm first, and whether undo exists."""
    bid = _bid(blocker)
    reason = _unavailable_reason(blocker)
    gm = getattr(game, "game_manager", None) or game
    client = getattr(gm, "_mp_client_mode", None)
    if callable(client) and client() is True:
        reason = ("In multiplayer the host runs the league, so the Assistant "
                  "GM can't act for you here -- use the action above.")
    if reason:
        return {"available": False, "reason": reason, "label": "Delegate to Assistant GM",
                "plan": reason, "confirm": False, "undoable": False}
    if bid.startswith("inbox_decision"):
        msg, _ = _find_inbox_message(game, blocker)
        at = getattr(msg, "action_type", None) if msg is not None else None
        plan = _INBOX_PLANS.get(at)
        if plan is None:
            return {"available": False,
                    "reason": ("No delegate: the Assistant GM has no safe "
                               "default for this decision type -- open the "
                               "inbox and decide."),
                    "label": "Delegate to Assistant GM",
                    "plan": "No safe default for this decision type.",
                    "confirm": False, "undoable": False}
        return {"available": True, "reason": "",
                "label": "Delegate to Assistant GM",
                "plan": plan + " This cannot be undone.",
                "confirm": True, "undoable": False}
    auto = (blocker or {}).get("auto_action")
    synth = None if auto else _synthesized_auto(game, blocker)
    if not auto and not synth:
        return {"available": False,
                "reason": ("No delegate: no safe automatic resolution "
                           "exists for this blocker yet -- use the "
                           "action above."),
                "label": "Delegate to Assistant GM",
                "plan": "No safe automatic resolution exists yet.",
                "confirm": False, "undoable": False}
    auto_label = (auto or synth)[0]
    plan = _PLANS.get(bid) or f"Run: {auto_label}."
    return {"available": True, "reason": "",
            "label": f"Delegate to Assistant GM — {auto_label}",
            "plan": plan,
            "confirm": bid in CONFIRM_IDS,
            "undoable": bid in UNDOABLE_IDS}


def _synthesized_auto(game, blocker):
    """Safe auto_action for blockers that lack one, or None."""
    bid = _bid(blocker)
    if bid == "fantasy_draft":
        return ("Draft my team for me",
                lambda: complete_fantasy_draft(game))
    if bid == "entry_draft":
        return ("Draft for me (queue first)",
                lambda: complete_entry_draft(game))
    if bid.startswith("inbox_decision"):
        msg, _ = _find_inbox_message(game, blocker)
        if msg is None:
            return None
        return ("Assistant GM decides",
                lambda: resolve_inbox_decision(game, msg))
    return None


def attach_auto_actions(game, blockers):
    """Give every blocker that lacks an auto_action its safe delegate
    auto_action (in place), so headless sims and every UI surface see
    the same option. Non-delegatable blockers are left untouched --
    plan_for explains why. Returns the blockers list."""
    for b in blockers or []:
        if isinstance(b, dict) and not b.get("auto_action"):
            synth = _synthesized_auto(game, b)
            if synth:
                b["auto_action"] = synth
    return blockers


# ---------------------------------------------------------------------------
# Draft completers (lazy Qt-screen imports; the logic lives there already)
# ---------------------------------------------------------------------------

def complete_fantasy_draft(game):
    """Draft the fantasy draft to completion. Returns report lines.
    User picks: queue first, then Assistant GM #1 (auto_pick_user)."""
    from native_ui.screens import fantasy_draft as fd
    lines = []
    err = fd.begin_fantasy_draft(game)
    if err:
        return [f"Could not begin the fantasy draft: {err}"]
    user_picks = []
    last_picks_made = -1
    stalls = 0
    for _ in range(4000):
        status = fd.get_fantasy_status(game)
        if status.get("completed") or not status.get("started"):
            break
        # No-progress guard: a delegate must never spin. If picks_made
        # stops moving, say so and stop.
        picks_made = int(status.get("picks_made") or 0)
        if picks_made == last_picks_made:
            stalls += 1
            if stalls >= 3:
                lines.append("Draft stopped making progress at pick "
                             f"{picks_made} -- left for you in the "
                             "draft room.")
                break
        else:
            stalls = 0
            last_picks_made = picks_made
        if (status.get("current") or {}).get("is_user_pick"):
            before = _fantasy_user_pick_names(game)
            err = fd.auto_pick_user(game)
            if err:
                lines.append(f"Assistant GM pick failed: {err}")
                break
            user_picks.extend(
                n for n in _fantasy_user_pick_names(game)
                if n not in before)
        else:
            err = fd.advance_fantasy_draft(game)
            if err:
                lines.append(f"Draft advance stopped: {err}")
                break
    status = fd.get_fantasy_status(game)
    if status.get("completed"):
        lines.append("Fantasy draft complete.")
    if user_picks:
        lines.append("Your picks (queue first, then Assistant GM): "
                     + ", ".join(user_picks) + ".")
    return lines


def _fantasy_user_pick_names(game):
    try:
        from native_ui.screens import fantasy_draft as fd
        mgr, _err = fd._get_manager(game, create=False)
        if mgr is None:
            return []
        ut = getattr(mgr, "user_team", None)
        names = []
        for pk in getattr(mgr, "draft_picks", None) or []:
            if getattr(pk, "player", None) is not None and \
                    fd._same_team(getattr(pk, "team", None), ut):
                names.append(str(getattr(pk.player, "full_name", "?")))
        return names
    except Exception:
        return []


def complete_entry_draft(game):
    """Draft the entry draft to completion and finalize. Returns report
    lines. User picks: queue first, then Assistant GM recommendation
    (queue_auto_pick); AI clubs: the war room's sim-pick logic."""
    from native_ui.screens import draft as dr
    league = _league(game)
    session = getattr(league, "entry_draft_session", None) if league else None
    if session is None:
        return ["No entry-draft session is active."]
    team = _user_team(game)
    uname = getattr(team, "team_name", "")
    lines = []
    user_picks = []
    slots = list(getattr(session, "slots", None) or [])
    for _ in range(len(slots) + 5):
        if session.is_complete():
            break
        cur_overall = int(getattr(session, "current_pick", 0) or 0) + 1
        owner = None
        for s in slots:
            try:
                if int(s.get("overall", 0) or 0) == cur_overall:
                    owner = s.get("owner")
                    break
            except Exception:
                continue
        if owner == uname:
            ok, msg = dr.queue_auto_pick(game)
            if ok:
                user_picks.append(msg)
            else:
                ok, msg = dr.do_sim_pick(game)
                if ok:
                    user_picks.append(msg + " (head-scout board)")
        else:
            ok, msg = dr.do_sim_pick(game)
            if not ok:
                lines.append(f"Draft stopped at #{cur_overall}: {msg}")
                break
    if session.is_complete():
        try:
            from draft_night import resume_entry_draft_session
            resume_entry_draft_session(league, session, app=game)
        except Exception as e:
            lines.append(f"Draft complete but finalize failed: {e}")
        else:
            lines.append("Entry draft complete and finalized.")
    if user_picks:
        lines.append("Your picks:")
        lines.extend(f"  {p}" for p in user_picks)
    return lines


# ---------------------------------------------------------------------------
# Inbox decisions: published conservative defaults, mirroring the inbox
# screen's own action handlers exactly.
# ---------------------------------------------------------------------------

def resolve_inbox_decision(game, msg):
    """Resolve one due inbox decision with the Assistant GM default.
    Returns report lines; marks duplicate copies of the same decision
    done too, so the blocker cannot re-fire on a copy."""
    at = getattr(msg, "action_type", None)
    d = getattr(msg, "action_data", None) or {}
    if not isinstance(d, dict):
        d = {}
    lines = []
    subject = str(getattr(msg, "subject", "") or "inbox decision")
    # One-shot: a spent decision is never re-resolved by the delegate
    # (multi-card messages stay live until action_done, with decided
    # cards skipped below / claimed in the engine).
    if getattr(msg, "action_done", False):
        return [f"Already decided: {subject}."]
    try:
        if at in ("trade_offer", "trade_counter"):
            neg_id = d.get("negotiation_id")
            if neg_id:
                import trade_negotiation as tn
                tn.decline_negotiation(game, neg_id)
            lines.append(f"Declined: {subject}. No trade accepted sight unseen.")
        elif at == "contract_counter":
            _decline = getattr(game, "decline_contract_counter", None)
            if callable(_decline):
                _decline(msg)
            lines.append(f"Walked away from the contract counter: {subject}.")
        elif at == "rfa_qualifying":
            decided = d.get("decided") or {}
            for c in d.get("cards") or []:
                if str(c.get("player_id")) in decided:
                    continue
                game.apply_rfa_qualifying_decision(
                    msg, c.get("player_id"), True)
                # No amount claimed here: the engine recomputes the
                # QO from the player's deal and its news line (captured
                # in the report) carries the real figure.
                lines.append(f"Qualified {c.get('name', 'RFA')} -- rights kept.")
        elif at == "buyout_window":
            decided = d.get("decided") or {}
            for c in d.get("cards") or []:
                if str(c.get("player_id")) in decided:
                    continue
                game.apply_buyout_decision(msg, c.get("player_id"), False)
                lines.append(f"Kept {c.get('name', 'player')} -- no buyout, no dead cap.")
        elif at == "staff_renewal":
            decided = d.get("decided") or {}
            for o in d.get("offers") or []:
                if str(o.get("staff_id")) in decided:
                    continue
                game.apply_staff_renewal_decision(msg, o.get("staff_id"), 2)
                lines.append(f"Re-signed {o.get('name', 'staffer')} "
                             f"({o.get('role', 'staff')}) for 2 years.")
        elif at == "media_fine_response":
            import media_engine
            outcome = media_engine.resolve_fine_appeal(game, d, "accept")
            d["outcome"] = outcome
            msg.action_data = d
            lines.append(f"Accepted the fine: {outcome}")
        elif at == "offer_sheet_match":
            aav = int(d.get("aav") or 0)
            space = _cap_space(game)
            if space is not None and aav <= space:
                game.apply_offer_sheet_match_decision(msg, True)
                lines.append(f"Matched the offer sheet (${aav:,}/yr fits "
                             f"the ${space:,} cap space).")
            else:
                game.apply_offer_sheet_match_decision(msg, False)
                why = (f"${aav:,}/yr does not fit the ${space:,} cap space"
                       if space is not None else "cap space unreadable")
                lines.append(f"Declined the offer sheet ({why}) -- "
                             f"taking: {d.get('compensation', 'pick compensation')}.")
        elif at == "offer_sheet_trade_alt":
            game.apply_offer_sheet_trade_alt_decision(msg, False)
            lines.append("Declined the trade alternative -- taking the "
                         "pick compensation.")
        elif at == "arbitration_walkaway":
            game.apply_arbitration_walkaway_decision(msg, False)
            lines.append(f"Accepted the arbitration award "
                         f"(${int(d.get('award_aav') or 0):,}/yr).")
        else:
            return [f"No safe Assistant GM default for '{at}' -- "
                    f"left for you in the inbox."]
    except Exception as e:
        return lines + [f"Assistant GM decision failed partway: {e}"]
    # Mark this copy and every duplicate of the same decision done.
    try:
        import workflow_inbox as _wi
        # Key BEFORE marking done: decision_key flips to the FYI form
        # once action_done is set, and duplicates would never match.
        key = _wi.decision_key(msg)
        msg.action_done = True
        team = _user_team(game)
        for m in getattr(getattr(team, "inbox", None), "messages", None) or []:
            if m is not msg and _wi.decision_key(m) == key:
                m.action_done = True
    except Exception:
        pass
    return lines or [f"Resolved: {subject}."]


def _cap_space(game):
    team = _user_team(game)
    if team is None:
        return None
    try:
        from salary_cap_system import cap_breakdown
        bd = cap_breakdown(team, current_date=getattr(game, "current_date", None))
        return int(bd.get("space"))
    except Exception:
        space = getattr(team, "cap_space", None)
        try:
            return int(space) if space is not None else None
        except Exception:
            return None


# ---------------------------------------------------------------------------
# Snapshot / diff / undo
# ---------------------------------------------------------------------------

_LIST_ATTRS = ("roster", "ahl_roster", "prospects")
_PLAYER_ATTRS = ("captaincy", "ir_status", "ltir_space_at_placement",
                 "on_waivers", "waiver_days", "emergency_recall",
                 "team_name", "waiver_placed_by_human", "jersey_number")


def _snapshot(game):
    team = _user_team(game)
    league = _league(game)
    snap = {"team": team, "lists": {}, "players": {}, "contracts": {},
            "others": {},
            "last_news": (getattr(game, "news_log", None) or [None])[-1]}
    if team is None:
        return snap
    for attr in _LIST_ATTRS:
        lst = getattr(team, attr, None)
        snap["lists"][attr] = list(lst) if isinstance(lst, list) else None
    fa = getattr(league, "free_agents", None) if league else None
    if fa is None:
        fa = getattr(game, "free_agents", None)
    snap["free_agents"] = fa if isinstance(fa, list) else None
    snap["fa_list"] = list(fa) if isinstance(fa, list) else None
    everyone = []
    for attr in _LIST_ATTRS:
        everyone.extend(snap["lists"].get(attr) or [])
    everyone.extend(snap["fa_list"] or [])
    for p in everyone:
        snap["players"][id(p)] = (
            p, {a: copy.deepcopy(getattr(p, a))
                for a in _PLAYER_ATTRS if hasattr(p, a)})
        contract = getattr(p, "contract", None)
        if contract is not None and hasattr(contract, "__dict__"):
            snap["contracts"][id(p)] = (contract,
                                        copy.deepcopy(contract.__dict__))
    lineup = getattr(team, "lineup", None)
    # Who stood where, league-wide: a claim or a signing touches others too.
    gm = getattr(game, "game_manager", None) or game
    snap["elsewhere"] = [
        (holder, attr, list(getattr(holder, attr)))
        for holder, attrs in [(t, _LIST_ATTRS + ("waiver_list",)) for t in
                              getattr(league, "teams", None) or []]
        + [(league, ("waiver_list", "waiver_wire")), (gm, ("waiver_list",))]
        for attr in attrs
        if holder is not None
        and isinstance(getattr(holder, attr, None), list)]
    for holder, _attr, men in snap["elsewhere"]:
        for p in men:
            if id(p) not in snap["players"] and hasattr(p, "team_name"):
                snap["others"][id(p)] = (p, {
                    a: copy.deepcopy(getattr(p, a))
                    for a in _PLAYER_ATTRS if hasattr(p, a)})
    snap["lineup"] = dict(lineup) if isinstance(lineup, dict) else None
    snap["mandate"] = copy.deepcopy(getattr(team, "season_mandate", None))
    snap["meeting_pending"] = getattr(team, "season_meeting_pending", None)
    snap["meeting_context"] = copy.deepcopy(
        getattr(team, "season_meeting_context", None))
    snap["line_control"] = getattr(team, "line_control", None)
    gm = getattr(game, "game_manager", None) or game
    snap["captaincy_pending"] = getattr(gm, "_captaincy_choice_pending", None)
    return snap


def _where(snap_lists, fa_list, p):
    for attr in _LIST_ATTRS:
        if p in (snap_lists.get(attr) or []):
            return attr
    if fa_list is not None and p in fa_list:
        return "free_agents"
    return None


def _diff_lines(game, before):
    team = before.get("team")
    if team is None:
        return []
    after_lists = {}
    for attr in _LIST_ATTRS:
        lst = getattr(team, attr, None)
        after_lists[attr] = list(lst) if isinstance(lst, list) else None
    fa = before.get("free_agents")
    after_fa = list(fa) if isinstance(fa, list) else None
    lines = []
    # Letters
    letters = {}
    for p in after_lists.get("roster") or []:
        letter = getattr(p, "captaincy", "") or ""
        if letter in ("C", "A"):
            letters.setdefault(letter, []).append(
                str(getattr(p, "full_name", "?")))
    before_letters = {}
    for p, attrs in before["players"].values():
        if attrs.get("captaincy") in ("C", "A"):
            before_letters.setdefault(attrs["captaincy"], []).append(
                str(getattr(p, "full_name", "?")))
    if letters != before_letters and letters:
        bits = []
        if letters.get("C"):
            bits.append("C: " + ", ".join(letters["C"]))
        if letters.get("A"):
            bits.append("A: " + ", ".join(letters["A"]))
        lines.append("Letters -- " + "; ".join(bits) + ".")
    # Mandate
    mandate = getattr(team, "season_mandate", None)
    if mandate != before.get("mandate") and isinstance(mandate, dict) and mandate:
        keys = ("expectation", "expected_pace", "rookie_stance",
                "rookie_plan", "lines_owner", "tactics_owner",
                "tactical_approach", "reason")
        bits = [f"{k}={mandate[k]}" for k in keys if mandate.get(k)]
        lines.append("Season mandate agreed"
                     + (f" ({'; '.join(bits)})" if bits else "") + ".")
    # Membership moves
    dest_name = {"roster": "NHL roster", "ahl_roster": "AHL",
                 "prospects": "prospects", "free_agents": "free agency",
                 None: "out of the organization"}
    for pid, (p, _attrs) in before["players"].items():
        was = _where(before["lists"], before.get("fa_list"), p)
        now = _where(after_lists, after_fa, p)
        if was != now:
            name = str(getattr(p, "full_name", "?"))
            if was == "free_agents" and now == "prospects":
                lines.append(f"Drafted {name} (prospect pool).")
            elif was == "free_agents" and now == "roster":
                sal = int(getattr(getattr(p, "contract", None),
                                  "salary", 0) or 0)
                lines.append(f"Signed {name}"
                             + (f" (${sal:,}/yr)" if sal else "") + ".")
            elif was in _LIST_ATTRS or was == "free_agents":
                lines.append(f"{name}: {dest_name[was]} -> {dest_name[now]}.")
    # IR changes
    for pid, (p, attrs) in before["players"].items():
        was_ir = attrs.get("ir_status") or "None"
        now_ir = getattr(p, "ir_status", "None") or "None"
        if str(was_ir) != str(now_ir):
            lines.append(f"{getattr(p, 'full_name', '?')}: "
                         f"{was_ir} -> {now_ir}.")
    # Lineup changes
    if before.get("lineup") is not None:
        now_lineup = getattr(team, "lineup", None) or {}
        changed = [slot for slot in set(before["lineup"]) | set(now_lineup)
                   if before["lineup"].get(slot) is not now_lineup.get(slot)]
        # Native+sim slot keys duplicate the same players; count people.
        people = {id(now_lineup.get(s)) for s in changed
                  if now_lineup.get(s) is not None}
        if changed:
            lines.append(f"Lineup updated ({len(changed)} slot(s), "
                         f"{len(people)} player(s) moved in).")
    return lines


def _make_undo(game, before):
    def _undo():
        team = before.get("team")
        if team is None:
            return False, ["Nothing to undo -- no club snapshot."]
        notes = []
        # The other clubs and the wire first: everyone back where he was, and
        # anyone made up to fill a hole is gone again.
        known = set(before["players"]) | set(before["others"])
        for holder, attr, men in before["elsewhere"]:
            if holder is not team:
                getattr(holder, attr)[:] = men
        for p, attrs in before["others"].values():
            for a, v in attrs.items():
                setattr(p, a, copy.deepcopy(v))
        # Membership: pull snapshot players out of wherever they are in
        # the org/FA lists, then rebuild each list in snapshot order
        # followed by anyone who was not in the snapshot.
        all_lists = {}
        for attr in _LIST_ATTRS:
            lst = getattr(team, attr, None)
            if isinstance(lst, list):
                all_lists[attr] = lst
        fa = before.get("free_agents")
        if isinstance(fa, list):
            all_lists["free_agents"] = fa
        snap_ids = set(before["players"].keys())
        found = set()
        for lst in all_lists.values():
            for p in lst:
                if id(p) in snap_ids:
                    found.add(id(p))
        missing = [before["players"][pid][0]
                   for pid in snap_ids - found
                   if _where(before["lists"], before.get("fa_list"),
                             before["players"][pid][0]) in _LIST_ATTRS]
        for name_attr, lst in all_lists.items():
            original = (before["lists"].get(name_attr)
                        if name_attr != "free_agents"
                        else before.get("fa_list")) or []
            # A man who came from another club is back there already.
            others = [p for p in lst if id(p) not in known
                      and name_attr == "free_agents"]
            lst[:] = [p for p in original if id(p) in found] + others
        if missing:
            notes.append("Could not restore (no longer in the "
                         "organization): " + ", ".join(
                             str(getattr(p, "full_name", "?"))
                             for p in missing) + ".")
        # Player flags + contracts
        for pid, (p, attrs) in before["players"].items():
            for a, v in attrs.items():
                try:
                    setattr(p, a, copy.deepcopy(v))
                except Exception:
                    pass
        for pid, (contract, state) in before["contracts"].items():
            try:
                contract.__dict__.clear()
                contract.__dict__.update(copy.deepcopy(state))
                # He may have signed a new one since.
                before["players"][pid][0].contract = contract
            except Exception:
                pass
        # Lineup / mandate / flags
        if before.get("lineup") is not None and \
                isinstance(getattr(team, "lineup", None), dict):
            team.lineup.clear()
            team.lineup.update(before["lineup"])
        try:
            team.season_mandate = copy.deepcopy(before.get("mandate"))
            team.season_meeting_pending = before.get("meeting_pending")
            team.season_meeting_context = copy.deepcopy(
                before.get("meeting_context"))
            if before.get("line_control") is not None:
                team.line_control = before["line_control"]
        except Exception:
            pass
        gm = getattr(game, "game_manager", None) or game
        try:
            gm._captaincy_choice_pending = before.get("captaincy_pending")
        except Exception:
            pass
        try:
            game.add_news("Assistant GM delegation undone by the GM -- "
                          "club restored to before the delegate ran.")
        except Exception:
            pass
        return True, notes or ["Club restored to before the delegate ran. "
                               "The blocker will show again until it is "
                               "resolved."]
    return _undo


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

def run_delegate(game, blocker):
    """Run the delegate for one blocker and report exactly what happened.

    Returns a dict: ok, title, plan, lines (what was done), cleared
    (True/False/None), remaining (titles of blockers still standing),
    undo (callable or None), undo_note.
    """
    bid = _bid(blocker)
    title = str((blocker or {}).get("title") or "Blocker")
    plan = plan_for(game, blocker)
    if not plan["available"]:
        return {"ok": False, "title": title, "plan": plan,
                "lines": [plan["reason"]], "cleared": False,
                "remaining": [title], "undo": None,
                "undo_note": "Nothing ran, so there is nothing to undo."}
    auto = (blocker or {}).get("auto_action") or _synthesized_auto(game, blocker)
    _label, cb = auto
    before = _snapshot(game)
    lines = []
    error = None
    result = None
    try:
        result = cb()
    except Exception as e:
        error = e
    if isinstance(result, (list, tuple)):
        lines.extend(str(x) for x in result if x)
    elif isinstance(result, str) and result:
        lines.append(result)
    # The auto-action's own news lines are part of the report.
    try:
        # By the last story, not by count: a full log drops old stories
        # as new ones come in, so its length never grows.
        news, last = [], before.get("last_news")
        for item in reversed(getattr(game, "news_log", None) or []):
            if item is last:
                break
            news.insert(0, item)
        for item in news:
            story = str((item or {}).get("story") or "").strip()
            if story and story not in lines:
                lines.append(story)
    except Exception:
        pass
    lines.extend(x for x in _diff_lines(game, before) if x not in lines)
    if error is not None:
        lines.append(f"Delegate failed: {error}")
    elif result is False:
        lines.append("The Assistant GM found no safe move -- nothing "
                     "was changed. This one needs you.")
    # Did it actually clear? Re-check the real gate, never assume.
    cleared = None
    remaining = []
    try:
        _lbl, fresh = game.get_continue_state()
        remaining = [str((b or {}).get("title") or "?")
                     for b in (fresh or [])]
        cleared = not any(_bid(b) == bid for b in (fresh or []))
    except Exception:
        cleared = None
    if cleared is True:
        lines.append(f"Blocker cleared: {title}.")
        if remaining:
            lines.append("Still standing: " + "; ".join(remaining) + ".")
    elif cleared is False:
        lines.append(f"Blocker still standing: {title}.")
        if bid in _NEXT_STEP:
            lines.append(_NEXT_STEP[bid])
    # Never hidden: the feed carries the delegation too.
    try:
        game.add_news(
            f"Assistant GM (delegated by you): {title} -- "
            + ("cleared." if cleared else
               "not cleared; see the delegate report."))
    except Exception:
        pass
    undo = _make_undo(game, before) if plan["undoable"] and error is None \
        else None
    if undo is not None:
        undo_note = ("Undo restores the club to before the delegate ran "
                     "(the blocker will show again).")
    elif bid in CONFIRM_IDS or bid.startswith("inbox_decision"):
        undo_note = "This delegation cannot be undone."
    else:
        undo_note = "Undo is not available for this blocker."
    return {"ok": error is None and result is not False and cleared is not False,
            "title": title, "plan": plan, "lines": lines,
            "cleared": cleared, "remaining": remaining,
            "undo": undo, "undo_note": undo_note}
