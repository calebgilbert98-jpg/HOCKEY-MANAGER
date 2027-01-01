#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Revolutionary systems hub (2026-12-23): one state, wired together.

Twelve systems, each a real module with its own QA, integrated here so
the game has ONE entry point and ONE save payload:

 1 body physics        hitting_model + attribute_composites
 2 trade brain         trade_brain (personalities/wanted-neutral-dump/
                       ratio bands/counters/grudges/cap value/retained)
 3 category overall    category_overall (archetypes, role fit)
 4 development         development_uncertainty (belief vs truth, bust/
                       late bloomer, goalie curve, rushing harm)
 5 league memory       league_memory (rivalries/bad blood/revenge/
                       fleecings/media callbacks, persisted)
 6 adaptive GM/coach   adaptive_personalities (panic/hoard, mid-series
                       tactic adaptation, tendency scouting)
 7 player agency       player_agency (NTC reasons, agents, demands,
                       holdouts, trade requests/leaks)
 8 pipeline world      pipeline_world (season model) + pipeline_live
                       (day/week farm loop: assignments, role/minutes,
                       live stats, injuries, callups/loans, rights
                       clocks, AI farm management, news/inbox)
 9 cap ecosystem       cap_ecosystem (retained/buyouts/LTIR/offer
                       sheets/arbitration/cap eras)
10 commissioner/era    commissioner_era (expansion/relocation/rules/
                       scoring eras/custom structures)
11 explainable AGM     assistant_gm_explain (why bullets, risk, alt)
12 async MP            async_mp_league (submissions, host authority,
                       story digest, no-softlock caretakers)

State rides on the league object (`league.revolutionary_state`, a plain
JSON-able dict) and through save_load_system; old saves default empty.
Every wrapper never raises: a broken subsystem degrades to neutral.
"""
from __future__ import annotations

import copy

FEATURES = [
    ("body_physics", "hitting_model", "qa_hitting_model.py"),
    ("trade_brain", "trade_brain", "qa_trade_brain.py"),
    ("category_overall", "category_overall", "qa_hitting_model.py"),
    ("development_uncertainty", "development_uncertainty",
     "qa_development_uncertainty.py"),
    ("league_memory", "league_memory", "qa_league_memory.py"),
    ("adaptive_personalities", "adaptive_personalities",
     "qa_hitting_model.py"),
    ("player_agency", "player_agency", "qa_player_agency.py"),
    ("pipeline_world", "pipeline_world", "qa_pipeline_world.py"),
    ("cap_ecosystem", "cap_ecosystem", "qa_cap_ecosystem.py"),
    ("commissioner_era", "commissioner_era", "qa_commissioner_era.py"),
    ("assistant_gm_explain", "assistant_gm_explain", "qa_assistant_async.py"),
    ("async_mp_league", "async_mp_league", "qa_assistant_async.py"),
]


def ensure_state(league):
    """Return the revolutionary state dict on the league (created lazily)."""
    state = getattr(league, "revolutionary_state", None)
    if not isinstance(state, dict):
        state = {"version": 1, "memory": None, "cap": None,
                 "commissioner": None, "gm_personalities": {},
                 "grudges": {}, "pipeline": None, "async_mp": None,
                 "expansion": None}
        try:
            league.revolutionary_state = state
        except Exception:
            pass
    return state


def serialize(league):
    """A copy the save owns: the game goes on changing its own."""
    try:
        return copy.deepcopy(ensure_state(league))
    except Exception:
        return {}


def restore(league, data):
    if isinstance(data, dict) and data:
        try:
            league.revolutionary_state = copy.deepcopy(data)
        except Exception:
            pass
    return ensure_state(league)


def league_memory(league, season=None):
    """Live LeagueMemory bound to persisted state."""
    import league_memory as lm
    state = ensure_state(league)
    # Every game asks; read the saved form again only when it is another.
    kept = getattr(league, "_live_memory", None)
    if kept is not None and kept[0] is state.get("memory"):
        return kept[1]
    mem = lm.LeagueMemory.from_dict(state["memory"]) \
        if state.get("memory") else lm.LeagueMemory(season=season)
    save_memory(league, mem)
    return mem


def save_memory(league, mem):
    state = ensure_state(league)
    state["memory"] = mem.to_dict()
    league._live_memory = (state["memory"], mem)


def memory_callback_lines(league, team_a, team_b, season=None,
                          audience="media", limit=2):
    """Surface league-memory callbacks for a matchup/trade.

    Returns [] when there is no history. The surfacing counter on
    the memory is persisted back, so the surfacing rate stays
    measurable across saves (league_memory.surfacing_report)."""
    try:
        mem = league_memory(league, season=season)
        lines = mem.callback_lines(team_a, team_b, audience=audience,
                                   season=season, limit=limit)
        if lines:
            save_memory(league, mem)
        return lines
    except Exception as exc:
        # Never break a caller, never swallow silently either: the
        # last failure is auditable in persisted state (lane4).
        try:
            ensure_state(league)["memory_last_error"] = \
                f"callback_lines: {exc!r}"
        except Exception:
            pass
        return []


def record_playoff_series_memory(league, winner, loser, season=None,
                                 games=None, round_name=None):
    """Record a completed playoff series into league memory
    (revenge flag + callback material). Beside the reputation/
    narrative recording in playoff_system; never raises."""
    try:
        mem = league_memory(league, season=season)
        event = mem.record_playoff_series(
            winner, loser, season=season, games=games,
            round_name=round_name)
        if event is not None:
            save_memory(league, mem)
        return event
    except Exception as exc:
        try:
            ensure_state(league)["memory_last_error"] = \
                f"record_playoff_series: {exc!r}"
        except Exception:
            pass
        return None


def record_blowout_memory(league, winner, loser, season=None, date=None,
                          goals_for=None, goals_against=None):
    """Record a rout (margin gate inside league_memory). Lane4:
    record_blowout had zero production callers; game_manager's
    central result recorder calls this for every recorded game."""
    try:
        mem = league_memory(league, season=season)
        event = mem.record_blowout(winner, loser, season=season,
                                   date=date, goals_for=goals_for,
                                   goals_against=goals_against)
        if event is not None:
            save_memory(league, mem)
        return event
    except Exception as exc:
        try:
            ensure_state(league)["memory_last_error"] = \
                f"record_blowout: {exc!r}"
        except Exception:
            pass
        return None


def record_dirty_hit_memory(league, offender_team, victim_team,
                            season=None, date=None, player=None,
                            victim_player=None, suspension_games=0,
                            injury=False):
    """Record a dirty/controversial hit. Lane4: zero prod callers
    before; game_manager feeds it from postgame drama."""
    try:
        mem = league_memory(league, season=season)
        event = mem.record_dirty_hit(
            offender_team, victim_team, season=season, date=date,
            player=player, victim_player=victim_player,
            suspension_games=suspension_games, injury=injury)
        if event is not None:
            save_memory(league, mem)
        return event
    except Exception as exc:
        try:
            ensure_state(league)["memory_last_error"] = \
                f"record_dirty_hit: {exc!r}"
        except Exception:
            pass
        return None


def settle_revenge_if_won(league, winner, loser, season=None):
    """If winner carried an active revenge flag vs loser, fulfill it.
    Returns True when a flag was settled (caller surfaces the story).
    Lane4: has_revenge/clear_revenge had zero production callers, so
    flags never resolved and revenge never read as taken."""
    try:
        mem = league_memory(league, season=season)
        if not mem.has_revenge(winner, loser, season=season):
            return False
        settled = mem.clear_revenge(winner, loser, status="fulfilled")
        if settled:
            save_memory(league, mem)
        return bool(settled)
    except Exception as exc:
        try:
            ensure_state(league)["memory_last_error"] = \
                f"settle_revenge: {exc!r}"
        except Exception:
            pass
        return False


def _season_year(league):
    try:
        return int(getattr(league, "season_year", 0) or 2026)
    except (TypeError, ValueError):
        return 2026


def cap_ecosystem(league, season=None):
    import cap_ecosystem as ce
    season = season or _season_year(league)
    state = ensure_state(league)
    eco = ce.CapEcosystem.from_dict(state["cap"]) \
        if state.get("cap") else ce.CapEcosystem(season=season)
    state["cap"] = eco.to_dict()
    return eco


def save_cap(league, eco):
    ensure_state(league)["cap"] = eco.to_dict()


def commissioner_settings(league):
    import commissioner_era as cz
    state = ensure_state(league)
    if state.get("commissioner"):
        return cz.CommissionerSettings.from_dict(state["commissioner"])
    settings = cz.get_preset("modern_nhl")
    from expansion_live import nhl_teams
    conferences = {}
    for team in nhl_teams(league):
        conferences.setdefault(
            str(getattr(team, "conference", "") or "League"), {}).setdefault(
            str(getattr(team, "division", "") or "Division"), []).append(
                team.team_name)
    if conferences:     # the league as it stands, not T01 to T32
        settings.league_structure = {"conferences": [
            {"name": conf, "divisions": [
                {"name": div, "teams": names} for div, names in divs.items()]}
            for conf, divs in conferences.items()]}
    return settings


def apply_commissioner(league, settings):
    """Persist settings; scoring era feeds the league scoring slider.
    The era sets the rate: it replaces what the slider said, and is not
    multiplied with it."""
    state = ensure_state(league)
    state["commissioner"] = settings.to_dict()
    try:
        # Era preset IS the rate; multiplying by the current league
        # rate compounds (dead-puck 0.80 then modern 1.00 stayed
        # 0.80). Base slider is 1.0 unless era == custom.
        rate = settings.effective_scoring_rate(1.0)
        league.scoring_rate = rate
        from scoring_balance import set_active_scoring_rate
        set_active_scoring_rate(rate)
        # Restamp the manager mirror too: resolve_scoring_rate(gm)
        # otherwise keeps the pre-era rate while league/engines move.
        _gm_c = getattr(league, "_game_manager", None)
        if _gm_c is not None:
            try:
                _gm_c.scoring_rate = rate
            except Exception:
                pass
    except Exception:
        pass
    return settings


def gm_personality(league, team, seed=0):
    """Stable per-team GM personality, persisted by team name."""
    import trade_brain as tb
    state = ensure_state(league)
    name = str(getattr(team, "team_name", team))
    saved = state["gm_personalities"].get(name)
    if saved:
        return tb.get_personality(saved)
    pers = tb.generate_personality(team, seed=seed)
    try:
        state["gm_personalities"][name] = pers.to_dict()
    except Exception:
        state["gm_personalities"][name] = getattr(pers, "name", "balanced")
    return pers


def evaluate_trade(league, give, get, team, counterparty=None,
                   season=None, win_pct=0.5, contention=0.5):
    """Trade brain + adaptive posture + grudge, one verdict with reasons."""
    try:
        import trade_brain as tb
        import adaptive_personalities as ap
        pers = gm_personality(league, team)
        brain = tb.TradeBrain(personality=pers, team=team)
        state = ensure_state(league)
        saved_grudges = state["grudges"].get(str(getattr(team, "team_name", team)))
        if saved_grudges:
            brain.grudges = tb.GrudgeLedger.from_dict(saved_grudges)
        verdict = brain.evaluate(give=give, get=get,
                                 counterparty=counterparty, season=season)
        posture = ap.gm_trade_posture(
            getattr(pers, "name", "balanced"), win_pct, contention=contention)
        return {"verdict": verdict, "posture": posture,
                "personality": getattr(pers, "name", str(pers))}
    except Exception as exc:                       # never break a trade UI
        return {"verdict": None, "posture": None, "error": str(exc)}


def record_trade_outcome(league, team, counterparty, ratio_received,
                         season=None, fleecing_severity=None):
    """Grudges + league memory learn from every completed trade."""
    try:
        import trade_brain as tb
        state = ensure_state(league)
        key = str(getattr(team, "team_name", team))
        ledger = tb.GrudgeLedger.from_dict(state["grudges"].get(key)) \
            if state["grudges"].get(key) else tb.GrudgeLedger()
        # By name: str(team) is "Team(Boston Bruins)", which nobody asks for.
        ledger.record_trade(getattr(counterparty, "team_name", counterparty),
                            ratio_received,
                            season=season or _season_year(league))
        state["grudges"][key] = ledger.to_dict()
        if fleecing_severity:
            mem = league_memory(league, season=season)
            # value_gap, not severity: the old kwarg raised TypeError
            # into the blanket except below, so no fleecing ever
            # reached league memory (lane A: 0 events in 2 seasons).
            mem.record_trade_fleecing(counterparty, team,
                                      value_gap=fleecing_severity,
                                      season=season)
            save_memory(league, mem)
    except Exception as exc:
        try:
            ensure_state(league)["memory_last_error"] = \
                f"record_trade_outcome: {exc!r}"
        except Exception:
            pass


def pipeline_state(league):
    """Live pipeline state (pipeline_live), persisted under 'pipeline'."""
    import pipeline_live as pl
    return pl.ensure_state(league)


def pipeline_advance_day(league, current_date, app=None):
    """One day/week of the live farm loop. Host-authority: an MP
    client app is a no-op inside pipeline_live.daily_tick."""
    try:
        import pipeline_live as pl
        rep = pl.daily_tick(league, current_date, app=app)
        # daily_tick reports internal failure as rep['error'], not
        # skipped='error' -- normalize so callers' loud path fires.
        if isinstance(rep, dict) and rep.get("error") \
                and not rep.get("skipped"):
            rep = dict(rep, skipped="error")
        return rep
    except Exception as exc:
        return {"skipped": "error", "error": str(exc)}


def pipeline_summary(league, team=None):
    try:
        import pipeline_live as pl
        return pl.assignment_summary(league, team)
    except Exception:
        return {"counts": {}, "urgent_rights": [], "metrics": {}}


def prospect_world_summary(league, app=None):
    """Prospect-world depth by league/age/track + detail levels
    (lane E v102), plain dicts for UI/hub display. Read-only."""
    try:
        import prospect_world as pw
        return pw.summary(league, app=app)
    except Exception as exc:
        return {"pool": 0, "unowned": 0, "by_league": {},
                "error": str(exc)}


def pipeline_leagues_tables(league, code=None):
    """Junior/college/Europe standings, results, brackets, awards
    (pipeline_leagues) as plain dicts for UI/hub display. The tables
    advance inside pipeline_live's host-authority daily tick; this
    is read-only."""
    try:
        import pipeline_leagues as plg
        return plg.tables_data(league, code)
    except Exception as exc:
        return {"summary": {}, "leagues": {}, "error": str(exc)}


def advance_season(league, to_season):
    """Season rollover: memory decay, cap era, pipeline rights clocks.

    Runs once per season: a second call for the same season does nothing."""
    state = ensure_state(league)
    done = state.get("advanced_to")
    if done is not None and int(to_season) <= int(done):
        return {"skipped": "already_done"}
    state["advanced_to"] = int(to_season)
    out = {}
    try:
        mem = league_memory(league)
        out["memory_season"] = mem.advance_season(to_season)
        save_memory(league, mem)
    except Exception as exc:
        out["memory_error"] = str(exc)
    try:
        eco = cap_ecosystem(league)
        out["cap"] = eco.advance_season(1)
        save_cap(league, eco)
    except Exception as exc:
        out["cap_error"] = str(exc)
    return out


def async_mp_state(league):
    """Persisted async-league session dict (or None). The transport
    bridge (multiplayer/async_bridge.py) owns its shape; it rides
    revolutionary_state through saves and signed STATE_SYNC."""
    state = ensure_state(league).get("async_mp")
    return state if isinstance(state, dict) else None


def save_async_mp_state(league, session_state):
    ensure_state(league)["async_mp"] = session_state
    return session_state


# Wiring truth table (2026-12-24 Lane C): every feature is either
# WIRED to a named production caller or SUPERSEDED by a named live
# system with a reason. No silent registry-only entries.
FEATURE_WIRING = {
    "body_physics": ("wired", "simulation/quick_sim hit magnitude + "
                     "game_classes.roll_defensive_game_stats"),
    "trade_brain": ("wired", "execute_trade grudge/memory recording + "
                    "trade_talking_points classification"),
    "category_overall": ("wired", "trade_talking_points archetype/role "
                         "fit + shop_player AGM fit score"),
    "development_uncertainty": (
        "superseded",
        "potential_bands + prospect_development are the live "
        "development truth; DU is a Monte Carlo QA model -- applying "
        "it live would double-roll busts and its belief reads the "
        "sealed true ceiling (scout-leak risk). QA-only by design."),
    "league_memory": ("wired", "execute_trade fleecing record + "
                      "playoff-series record (playoff_system) + "
                      "blowout record + revenge settle "
                      "(game_manager._record_game_result) + dirty-hit "
                      "record (postgame drama) + callback lines in "
                      "trade_talking_points, rivalry pregame inbox "
                      "headline and postmatch presser question + "
                      "season-rollover advance_season decay; "
                      "surfacing counted in surfacing_report"),
    "adaptive_personalities": ("wired", "trade_talking_points GM "
                               "posture (stance/pressure)"),
    "player_agency": (
        "superseded",
        "trade_engine.will_waive_ntc (clause waivers), rfa_system "
        "(holdouts), salary_cap_system.base_ask_dollars (demands) "
        "are live; agency demand/holdout on top would double-count "
        "the ask. QA/reference model only."),
    "pipeline_world": ("wired", "game_manager simulate_day + daily "
                       "maintenance pipeline_advance_day"),
    "cap_ecosystem": ("wired", "season-rollover advance_season cap era; "
                      "live cap math is salary_cap_system"),
    "commissioner_era": ("wired", "expansion_live commissioner_settings"),
    "assistant_gm_explain": ("wired", "trade_engine.shop_player offer "
                             "annotation (agm_score/agm_why)"),
    "async_mp_league": ("wired", "multiplayer/async_bridge session state"),
}


def wiring_status():
    """[(feature, wired|superseded, caller-or-reason)] -- honest registry."""
    return [(name, FEATURE_WIRING.get(name, ("unwired", "NO CALLER"))[0],
             FEATURE_WIRING.get(name, ("unwired", "NO CALLER"))[1])
            for name, _mod, _qa in FEATURES]


def category_profile(player):
    """Category overall/archetype/role-fit for one player (or {})."""
    try:
        import category_overall as co
        return co.explain(player)
    except Exception:
        return {}


def feature_status():
    """[(feature, module, qa, importable)] -- honest registry."""
    import importlib
    rows = []
    for name, module, qa in FEATURES:
        try:
            importlib.import_module(module)
            ok = True
        except Exception:
            ok = False
        rows.append((name, module, qa, ok))
    return rows
