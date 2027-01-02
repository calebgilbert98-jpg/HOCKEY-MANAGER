# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""New-game configuration logic -- no UI toolkit.

Structural pass 4 lane D (2026-12-28): extracted verbatim from
new_game_setup.py, whose Tk wizard (NewGameSetupView) is dead in the
native bundle (tkinter/customtkinter hard-excluded, never
instantiated) but whose logic the native setup screen called --
dragging new_game_setup, roster_import_wizard and modern_widgets
into the shipped closure. The native screen now imports this module;
new_game_setup re-exports these names so the legacy Tk entry
(main.py) is unchanged. Caller migration first, then quarantine:
new_game_setup + roster_import_wizard are spec-excluded.
Guard: tests/test_struct4_laneD_architecture.py.
"""
from __future__ import annotations


DATABASE_SIZES = {
    "default": {
        "label": "Default",
        "tagline": "~8,000 players \u2022 recommended",
        "desc": "Puck Dynasty tuned standard: 84-game NHL+AHL world with full prospect depth (336/draft) and deep staff pool.",
        "total_players": 8000,
        "prospects_per_draft": 336,
    },
    "small": {
        "label": "Small",
        "tagline": "~2,000 players \u2022 fastest",
        "desc": "Quick careers and low-spec machines. NHL + AHL generate "
                "about 2,000 players.",
        "total_players": 2000,
        "prospects_per_draft": 60,
    },
    "medium": {
        "label": "Medium",
        "tagline": "~6,000 players \u2022 balanced",
        "desc": "Balanced depth for most players. NHL + AHL generate "
                "about 6,000 players.",
        "total_players": 6000,
        "prospects_per_draft": 200,
    },
    "large": {
        "label": "Large",
        "tagline": "~15,000 players \u2022 slowest",
        "desc": "Deep prospect pools and full farm systems. NHL + AHL "
                "generate about 15,000 players; generation and simming "
                "take noticeably longer.",
        "total_players": 15000,
        "prospects_per_draft": 400,
    },
}


WIZARD_LEAGUES = {
    "NHL":  {"db_name": "National Hockey League", "teams": 32, "country": "North America",
             "level": 1, "detail_default": "full",
             "blurb": "The show. 32 teams, 84-game schedule."},
    "AHL":  {"db_name": "American Hockey League", "teams": 32, "country": "North America",
             "level": 2, "detail_default": "quick",
             "blurb": "Top farm league. Affiliated with NHL clubs."},
    "ECHL": {"db_name": "ECHL", "teams": 30, "country": "North America",
             "level": 3, "detail_default": "scores",
             "blurb": "AA minor hockey. Development depth."},
    "KHL":  {"db_name": "KHL", "teams": 22, "country": "Russia",
             "level": 1, "detail_default": "quick",
             "blurb": "Russia's top league. Separate talent pool."},
    "SHL":  {"db_name": "SHL", "teams": 14, "country": "Sweden",
             "level": 1, "detail_default": "quick",
             "blurb": "Sweden's top league. Ten of 14 clubs make the playoffs."},
    "Liiga":{"db_name": "Liiga", "teams": 17, "country": "Finland",
             "level": 1, "detail_default": "quick",
             "blurb": "Finland's top league."},
    "NL":   {"db_name": "NL", "teams": 14, "country": "Switzerland",
             "level": 1, "detail_default": "quick",
             "blurb": "Switzerland's top league, known for its imports."},
    "DEL":  {"db_name": "DEL", "teams": 14, "country": "Germany",
             "level": 1, "detail_default": "quick",
             "blurb": "Germany's top league, with many North Americans."},
    "CZE":  {"db_name": "CZE", "teams": 14, "country": "Czech Republic",
             "level": 1, "detail_default": "quick",
             "blurb": "The Czech Extraliga."},
}


SIM_DETAILS = {
    "full":   "Full \u2014 event-by-event, full player stats",
    "quick":  "Quick \u2014 scores + standings only",
    "scores": "Scores only \u2014 minimal detail",
}


SIM_DETAIL_KEYS = list(SIM_DETAILS.keys())


DEFAULT_CONFIG = {
    "mode": "quick",
    "database_size": "medium",
    "leagues": ["NHL", "AHL"],
    "sim_detail": {"NHL": "full", "AHL": "quick"},
    "fog_of_war": True,
    "gm_name": "General Manager",
    "user_league": "NHL",
    "user_team": "Boston Bruins",
    "playoff_format": "divisional",
    "scoring_rate": 1.0,
}


PLAYOFF_FORMATS = {
    "divisional": {
        "label": "Divisional \u2014 current NHL",
        "desc": "Top 3 per division + 2 wild cards per conference. First "
                "round: best division winner vs lowest wild card, then 2v3 "
                "and 2v3; fixed bracket, no reseeding.",
    },
    "conference": {
        "label": "Conference \u2014 classic 1v8",
        "desc": "Top 8 per conference by points. First round: 1v8, 2v7, "
                "3v6, 4v5; reseeded every round (highest remaining seed "
                "hosts the lowest). Straight conference seeding \u2014 no protected seeds for division winners.",
    },
}


def build_database_config(cfg: dict):
    """Turn a wizard config dict into a database_generator.DatabaseConfig.

    Raises KeyError/ValueError on invalid input.
    """
    from database_generator import DatabaseConfig

    size_key = cfg.get("database_size", "medium")
    if size_key not in DATABASE_SIZES:
        raise ValueError(f"unknown database_size: {size_key!r}")
    leagues = cfg.get("leagues") or ["NHL"]
    for key in leagues:
        if key not in WIZARD_LEAGUES:
            raise ValueError(f"unknown league: {key!r}")

    size = DATABASE_SIZES[size_key]
    infos = [{
        "name": WIZARD_LEAGUES[k]["db_name"],
        "level": WIZARD_LEAGUES[k]["level"],
        "teams": WIZARD_LEAGUES[k]["teams"],
        "country": WIZARD_LEAGUES[k]["country"],
    } for k in leagues]

    return DatabaseConfig(
        name=f"{size['label']} Database",
        description=size["desc"],
        total_players=size["total_players"],
        prospects_per_draft=size["prospects_per_draft"],
        leagues_count=len(infos),
        teams_per_league=max(i["teams"] for i in infos),
        depth_factor=1.0,
        veteran_distribution=0.7,
        international_factor=1.0,
        minor_league_depth=2,
        staff_count=12,
        league_infos=infos,
    )


def preview_team_names(league_key: str):
    """Team names selectable before generation.

    NHL/AHL use the real name lists from database_generator, the other
    leagues those of managed_leagues.
    """
    from database_generator import NHL_TEAMS, AHL_TEAMS
    if league_key == "NHL":
        return list(NHL_TEAMS)
    if league_key == "AHL":
        return list(AHL_TEAMS)
    import managed_leagues
    return [name for name, _city in managed_leagues.clubs(league_key)] \
        if managed_leagues.is_managed(league_key) else []


def _clamp_scoring_rate(value):
    try:
        from scoring_balance import normalize_scoring_rate
        return normalize_scoring_rate(value)
    except Exception:
        try:
            return max(0.70, min(1.40, float(value)))
        except (TypeError, ValueError):
            return 1.0


def make_config(mode="quick", database_size="medium", leagues=None,
                sim_detail=None, fog_of_war=True, gm_name="",
                user_league="NHL", user_team="",
                playoff_format="divisional", scoring_rate=1.0):
    """Build a validated config dict (schema documented at top of file)."""
    leagues = list(leagues) if leagues else list(DEFAULT_CONFIG["leagues"])
    leagues = [k for k in leagues if k in WIZARD_LEAGUES] or ["NHL"]

    detail = {}
    for k in leagues:
        want = (sim_detail or {}).get(k)
        detail[k] = want if want in SIM_DETAILS else WIZARD_LEAGUES[k]["detail_default"]
    # The rest of the world runs at its own levels.
    from sim_detail_levels import PROSPECT_LEAGUES, PROSPECT_VALUES
    for k, want in (sim_detail or {}).items():
        if k not in detail and k in PROSPECT_LEAGUES \
                and want in PROSPECT_VALUES:
            detail[k] = want

    if user_league not in leagues:
        user_league = leagues[0]
    names = preview_team_names(user_league)
    if user_team not in names:
        user_team = names[0] if names else "Random"

    return {
        "mode": mode if mode in ("quick", "custom") else "quick",
        "database_size": database_size if database_size in DATABASE_SIZES else "medium",
        "leagues": leagues,
        "sim_detail": detail,
        "fog_of_war": bool(fog_of_war),
        "gm_name": (gm_name or "").strip() or "General Manager",
        "user_league": user_league,
        "user_team": user_team,
        "playoff_format": (playoff_format if playoff_format in PLAYOFF_FORMATS
                           else "divisional"),
        "scoring_rate": _clamp_scoring_rate(scoring_rate),
    }


def parse_start_date(value):
    """Wizard start-date label -> date, or None. Accepts the pill
    labels ("November 1, 2026") and ISO dates."""
    from datetime import date, datetime
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    for fmt in ("%B %d, %Y", "%Y-%m-%d", "%b %d, %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def fast_forward_to_start_date(game, start_date, progress=None):
    """Sim the league from setup day to the wizard's chosen start.

    The old flow teleported ``current_date`` to e.g. Nov 1 with zero
    games played and a month of unplayed fixtures in the past --
    standings/schedule nonsense for the whole season. Instead the
    user's club is caretaker-run like an AI club (23-man compliance,
    floor signings, auto captains/meeting via blocker auto_actions)
    while real days sim, so a November start opens on a live league:
    October results in the standings, no past-due fixtures.

    Returns a report dict; on a blocker no caretaker move can clear
    it stops at the current date and names the blockers -- it never
    teleports and never loops (no softlock). ``progress(done, total,
    current_date)`` is called per day for the wizard dialog.
    """
    target = parse_start_date(start_date)
    report = {"target": str(target or ""), "reached": False,
              "days_simmed": 0, "blockers": [], "date": ""}
    if target is None:
        report["blockers"] = ["unparseable_start_date"]
        return report
    current = getattr(game, "current_date", None)
    report["date"] = str(current or "")
    if current is None or target <= current:
        report["reached"] = current is not None
        return report
    total = (target - current).days
    prev_headless = getattr(game, "_headless_sim", False)
    game._headless_sim = True
    game._wizard_caretaker = True
    # Caretaker days run the lightweight sim: full event-by-event
    # detail for a month of league games takes minutes and nobody is
    # watching October PBP. Standings/scores/stats still record;
    # the user's chosen detail is restored for live play.
    prev_detail = getattr(game, "sim_detail", None)
    _quick = dict(prev_detail or {})
    for _lg in ("NHL", "AHL", "ECHL", "KHL", "National Hockey League"):
        _quick[_lg] = "quick"
    game.sim_detail = _quick
    stuck = 0
    try:
        # Bounded: one step per day plus slack for parked days.
        for _step in range(total + 30):
            if game.current_date >= target:
                break
            # Caretaker compliance for the user's club, same rules
            # AI clubs live under (demote to 23, sign to the floor).
            try:
                import roster_limits as _rl
                _ut = getattr(game, "user_team", None)
                if _ut is not None:
                    _rl.ai_roster_compliance(
                        _ut, league=getattr(game, "league", None),
                        allow_human=True)  # wizard caretaker, pre-takeover
            except Exception:
                pass
            before = game.current_date
            try:
                game.simulate_day()
            except Exception as exc:
                # A sim crash must not kill the wizard or teleport:
                # stop here, name it, land on the current date.
                report["blockers"] = [
                    f"sim_error:{type(exc).__name__}:{exc}"[:200]]
                break
            if game.current_date == before:
                stuck += 1
                if stuck >= 3:
                    break
            else:
                stuck = 0
                report["days_simmed"] += 1
                if progress is not None:
                    # May raise: that is how the wizard's Cancel stops it.
                    progress(report["days_simmed"], total,
                             game.current_date)
    finally:
        game._headless_sim = prev_headless
        game._wizard_caretaker = False
        game.sim_detail = prev_detail
    report["date"] = str(game.current_date)
    report["reached"] = game.current_date >= target
    if not report["reached"] and not report["blockers"]:
        try:
            _label, blockers = game.get_continue_state()
            report["blockers"] = [str((b or {}).get("id", "?"))
                                  for b in (blockers or [])]
        except Exception:
            report["blockers"] = ["unknown"]
    elif report["reached"]:
        try:
            game.add_news(
                f"Season fast-forwarded to {target:%B %d, %Y} -- your "
                f"club was caretaker-run until today.")
        except Exception:
            pass
    return report
