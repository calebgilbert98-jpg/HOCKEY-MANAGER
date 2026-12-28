# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Bulk/auto-advance: the nominal user club is run by the AI GM.

Re-soak red (2026-12-24): in bulk sim the user club had no AI GM --
contracts expired, nobody re-signed/signed/traded/set lines, and by
year 2+ the club collapsed (0-4 pts, 21-0 blowouts), contaminating
every multi-year balance distribution.

Mechanism: while a bulk day is being simulated (and only then), the
local user team carries the transient attribute ``_bulk_ai_run``.
``game_classes.is_human_managed`` honours it (returns False), so every
AI system that skips human clubs -- daily decisions (FA/extensions/
prospect signings/floor/trim/depth), trade market, waivers, RFA,
buyouts, pipeline, tactics -- treats the club as an ordinary AI club
for that day. The flag is cleared when the day finishes or parks
(cancel), is never serialized (team saves are explicit-field), and is
never set in multiplayer (remote humans are never AI-run; the host's
own club in MP is also left alone -- bulk there is the ready gate).

Blockers that normally wait for the human (captaincy, season meeting,
entry draft, cap/floor/roster) are auto-resolved before the day
advances, using the same auto-actions the blocker modal offers plus
the AI floor enforcer. A fantasy draft in progress is NOT auto-run:
the user started it interactively, so it still blocks.
"""


def bulk_ai_active(app):
    """True when bulk/auto should AI-run the local user club."""
    try:
        if not getattr(app, "_bulk_simming", False):
            return False
        if getattr(app, "mp_host", None) is not None:
            return False
        if getattr(app, "mp_client", None) is not None:
            return False
        return getattr(app, "user_team", None) is not None
    except Exception:
        return False


def ensure_ai_strategy(app):
    """Give the user club an AI GM identity/strategy if it lacks one.

    initialize_team_strategies skips human clubs, so without this the
    daily-decision loop would `continue` past the user club forever.
    Idempotent; reuses the manager's own identity/strategy builders.
    """
    try:
        team = getattr(app, "user_team", None)
        mgr = getattr(getattr(app, "game_manager", None),
                      "ai_manager", None)
        if team is None or mgr is None:
            return False
        if team.team_name in getattr(mgr, "team_strategies", {}):
            return True
        from ai_gm_identity import (gm_identity_from_staff,
                                    GMJobSecurity,
                                    league_relative_expectation)
        teams = [t for t in (getattr(getattr(app, "league", None),
                                     "teams", None) or [])
                 if getattr(t, "league_name", "") ==
                 "National Hockey League"] or [team]
        identity = gm_identity_from_staff(team.team_name,
                                          mgr._team_gm(team))
        mgr.gm_identities[team.team_name] = identity
        sec = GMJobSecurity(
            team_name=team.team_name,
            expectation=league_relative_expectation(team, teams))
        mgr.gm_security[team.team_name] = sec
        mgr._sec_flags[team.team_name] = (sec.hot_seat,
                                          sec.tenured_winner,
                                          sec.owner_warning)
        mgr.team_strategies[team.team_name] = \
            mgr._generate_team_strategy(team, identity, sec,
                                        mgr._analyze_roster(team))
        return True
    except Exception:
        return False


def begin_bulk_day(app):
    """Arm AI-run for this bulk day. Returns True if armed."""
    if not bulk_ai_active(app):
        return False
    try:
        app.user_team._bulk_ai_run = True
    except Exception:
        return False
    ensure_ai_strategy(app)
    return True


def end_bulk_day(app):
    """Disarm AI-run (day done, parked, or crashed). Always safe."""
    try:
        team = getattr(app, "user_team", None)
        if team is not None and getattr(team, "_bulk_ai_run", False):
            team._bulk_ai_run = False
    except Exception:
        pass


def _resolve_season_meeting(app):
    from coach_season_meeting import (store_mandate,
                                      coach_season_assessment,
                                      get_head_coach)
    team = app.user_team
    assess = coach_season_assessment(team, get_head_coach(team))
    exp = assess if assess in ("win_cup", "contend", "playoffs") \
        else "playoffs"
    store_mandate(team, {
        "season": app.league.season_year, "expectation": exp,
        "coach_assessment": assess, "rookie_stance": "earned",
        "lines_owner": "gm", "tactics_owner": "coach",
        "deployer_notes": "bulk auto", "meeting_done": True})


def _resolve_floor(app):
    mgr = getattr(getattr(app, "game_manager", None), "ai_manager", None)
    if mgr is None:
        return
    ensure_ai_strategy(app)
    mgr._enforce_salary_floor(
        app.user_team,
        getattr(app.league, "free_agents", []) or [],
        app.current_date)


def _resolve_draft(app):
    from draft_night import conduct_entry_draft
    conduct_entry_draft(app.league, app.league.season_year, app=app,
                        allow_user_autodraft=True)


def auto_resolve_blockers(app, max_rounds=14):
    """Clear human-waiting blockers the AI way. Returns remaining list.

    Each round re-reads the live continue state; a blocker is only
    retried while progress is being made, so a genuinely stuck state
    (fantasy draft, season-integrity halt) surfaces instead of looping
    forever -- the salary-floor blocker loop from the re-soak.
    """
    if not bulk_ai_active(app):
        _label, blockers = app.get_continue_state()
        return blockers
    seen_counts = {}
    for _round in range(max_rounds):
        _label, blockers = app.get_continue_state()
        if not blockers:
            return []
        progressed = False
        for b in blockers:
            bid = b.get("id", "?")
            seen_counts[bid] = seen_counts.get(bid, 0) + 1
            if seen_counts[bid] > 4:
                continue  # stuck: stop hammering it, surface below
            try:
                if bid == "season_meeting":
                    _resolve_season_meeting(app)
                elif bid == "entry_draft":
                    _resolve_draft(app)
                elif bid == "salary_floor":
                    _resolve_floor(app)
                elif b.get("auto_action"):
                    b["auto_action"][1]()
                else:
                    continue
                progressed = True
            except Exception:
                continue
        if not progressed:
            break
    _label, blockers = app.get_continue_state()
    return blockers


def bulk_daily_maintenance(app):
    """Cheap daily upkeep for the AI-run club between weekly AI passes:
    best lines when the dressed roster is short or weekly, so injuries
    and callups never leave stale/dead lines dressing a skeleton."""
    if not bulk_ai_active(app):
        return
    # Bound history/detail every bulk day (manual advance trims;
    # bulk previously never did -- memory grew per season).
    try:
        app._trim_history_logs()
    except Exception:
        pass
    try:
        ne = getattr(app, "notable_events", None)
        if isinstance(ne, list) and len(ne) > 200:
            del ne[:-200]
    except Exception:
        pass
    try:
        team = app.user_team
        healthy = [p for p in (team.roster or [])
                   if not getattr(p, "is_injured", False)]
        skaters = [p for p in healthy
                   if getattr(getattr(p, "primary_position", None),
                              "name", "") != "GOALIE"]
        weekly = getattr(app.current_date, "day", 1) in (1, 8, 15, 22)
        if weekly or len(skaters) < 18:
            # Lineup only -- set_best_lines() also pops a modal and
            # refreshes views, neither of which belongs in bulk sim.
            from quick_sim import best_lines, flatten_lineup
            best = best_lines(team)
            team.lineup = flatten_lineup({
                "Forwards": best["Forwards"],
                "Defense": best["Defense"],
                "Goalies": best["Goalies"],
            })
    except Exception:
        pass
