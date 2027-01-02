"""Start-of-season player goals: set in preseason, paid off at season end.

The GM sets a concrete target for each player at season start (e.g.
"score 30 goals", "70 points", "25 wins"). At season end, players who
hit their goals earn major boosts: +4 to two relevant attributes and
+5 potential, plus a morale surge. Young players (<24) who smash their
goal can also jump a potential grade.

Missing a goal costs a little morale (-5) but no attribute penalty --
the system rewards ambition, it doesn't punish it.

Production wiring (2026-12-23, ranked item #1): entry points for the
integrator (exact main.py hooks in the worker report):

* ``daily_season_goals_tick(league, on_date, app=None)`` -- daily from
  ``_process_daily_maintenance``. September: human clubs get one inbox
  prompt; AI clubs auto-set three stretch goals (top forward points,
  top defenseman points, starting goalie wins) so the reward economy
  is league-symmetric.
* ``evaluate_league_season_goals(league, app=None)`` -- season end,
  BEFORE stats are wiped (end_of_season / _start_offseason). Applies
  rewards once, inboxes each human club its hit/miss report.
* ``apply_season_goal_action(team, params, on_date=None)`` -- MP host
  authority for ``set_season_goal`` (roster ownership validated).

Storage: player.season_goal = plain dict (pickle/MP-snapshot safe):
    {'type': str, 'target': int, 'set_date': 'YYYY-MM-DD',
     'season_year': int}   # September-year of the season judged
Evaluated goals move to player.season_goal_history (plain list), which
is also the idempotency ledger: a season already in history never
pays out twice, even across save/load or a re-fired season end.

Goal types by position:
  Skaters: goals, assists, points, hits, blocked_shots, takeaways,
           games_played
  Goalies: wins, shutouts, save_pct (as 910 = .910), gaa (as 250 = 2.50;
           lower-is-better)
"""

from datetime import date
from typing import Dict, List, Optional, Tuple

# Goal type -> (stat field, label, higher_is_better, reward attributes)
SKATER_GOALS = {
    "goals": ("goals", "Goals", True, ["shooting_accuracy", "shooting_power"]),
    "assists": ("assists", "Assists", True, ["passing_accuracy", "vision"]),
    "points": ("points", "Points", True, ["shooting_accuracy", "passing_accuracy"]),
    "hits": ("hits", "Hits", True, ["bodycheck", "aggressiveness"]),
    "blocked_shots": ("blocked_shots", "Blocked Shots", True,
                      ["shot_blocking", "positioning"]),
    "takeaways": ("takeaways", "Takeaways", True,
                  ["pokecheck", "defensive_awareness"]),
    "games_played": ("games_played", "Games Played", True,
                     ["endurance", "durability"]),
}

GOALIE_GOALS = {
    "wins": ("wins", "Wins", True, ["positioning", "composure"]),
    "shutouts": ("shutouts", "Shutouts", True,
                 ["rebound_control", "focus"]),
    "save_pct": ("save_percentage", "Save %", True,
                 ["glove_hand", "reflexes"]),
    "gaa": ("goals_against_avg", "GAA", False,
            ["positioning", "rebound_control"]),
}

ALL_GOAL_TYPES = {**SKATER_GOALS, **GOALIE_GOALS}

# Sane target range per goal type (inclusive). Targets outside
# these are impossible/meaningless (SV% above 1000, 200 goals,
# 90 games in an 84-game season) and are rejected at set time.
# save_pct is 910-style (.910), gaa is 250-style (2.50).
GOAL_TARGET_RANGES = {
    "goals": (1, 80),
    "assists": (1, 100),
    "points": (1, 160),
    "hits": (1, 400),
    "blocked_shots": (1, 300),
    "takeaways": (1, 200),
    "games_played": (1, 84),
    "wins": (1, 60),
    "shutouts": (1, 20),
    "save_pct": (800, 1000),
    "gaa": (100, 600),
}


def is_goalie(player) -> bool:
    from position_utils import is_goalie as _shared_is_goalie
    return _shared_is_goalie(player)


def available_goal_types(player) -> Dict[str, tuple]:
    """Goal types valid for this player's position."""
    return GOALIE_GOALS if is_goalie(player) else SKATER_GOALS


#: Lowest target he can be set, as a share of last season. At 60% a goal
#: was free: the full reward for a worse year than his last.
GOAL_FLOOR_SHARE = 0.8


def _goal_floor(player, goal_type):
    """Minimum credible target: GOAL_FLOOR_SHARE of last season, else
    absolute."""
    absolute = {"goals": 10, "assists": 15, "points": 25, "hits": 60,
                "blocked_shots": 40, "takeaways": 25,
                "games_played": 50, "wins": 15, "shutouts": 2,
                "save_pct": 890}
    floor = absolute.get(goal_type, 0)
    try:
        last = _last_season_value(player, goal_type)
        if last:
            if goal_type == "save_pct" and last < 10:
                last *= 1000
            floor = max(floor, round(last * GOAL_FLOOR_SHARE))
    except Exception:
        pass
    # 115 assists last year must not ask for more than the page allows.
    return min(floor, GOAL_TARGET_RANGES.get(goal_type, (0, floor))[1])


def _gaa_ceiling(player):
    """The softest GAA goal he may set (250 = 2.50): a little above last
    season's, and never worse than 3.50. Lower is better, so the floor
    for the other goals has no meaning here."""
    last = _last_season_value(player, "gaa")
    return min(350, int(last * 1.1)) if last else 350


# season_history rows use short keys (game_classes.Player.season_history:
# gp/g/a/w/so/sv/sa...). The floor used to look up "goals"/"wins", which
# no row has, so the share of last season never applied.
_ROW_KEYS = {"goals": ("g",), "assists": ("a",), "points": ("g", "a"),
             "games_played": ("gp",), "wins": ("w",), "shutouts": ("so",),
             "hits": ("hits",), "blocked_shots": ("blocked_shots", "blk"),
             "takeaways": ("takeaways", "tk")}


def _last_season_value(player, goal_type):
    """The player's total for goal_type in his most recent season (all
    stints that season summed: a traded player has two rows), or 0."""
    hist = [r for r in (getattr(player, "season_history", None) or [])
            if isinstance(r, dict)]
    if not hist:
        return 0
    try:
        season = max(int(r.get("season") or 0) for r in hist)
    except (TypeError, ValueError):
        season = 0
    rows = [r for r in hist if int(r.get("season") or 0) == season] \
        if season else hist[-1:]
    if goal_type == "save_pct":
        sv = sum(float(r.get("sv") or 0) for r in rows)
        sa = sum(float(r.get("sa") or 0) for r in rows)
        if sa > 0:
            return sv / sa * 1000
        return float(rows[-1].get("save_percentage") or 0)
    if goal_type == "gaa":
        gp = sum(float(r.get("gp") or 0) for r in rows)
        ga = sum(float(r.get("ga") or 0) for r in rows)
        if gp > 0 and ga > 0:
            return ga / gp * 100
        return float(rows[-1].get("goals_against_avg") or 0) * 100
    keys = _ROW_KEYS.get(goal_type)
    if keys is None:
        field = ALL_GOAL_TYPES[goal_type][0]
        return float(rows[-1].get(field) or 0)
    total = 0.0
    for r in rows:
        for k in keys:
            total += float(r.get(k) or 0)
    if total == 0:   # a row written with long keys (older saves)
        field = ALL_GOAL_TYPES[goal_type][0]
        total = sum(float(r.get(field) or 0) for r in rows)
    return total


def set_season_goal(player, goal_type: str, target: int,
                    on_date=None, team=None) -> Tuple[bool, str]:
    """Set a season goal. Returns (ok, message).

    One player per goal type per team: if a teammate already holds this
    goal type, the set is rejected (clear theirs first). Pass ``team``
    (with a .roster) to enforce; without it the check is skipped.
    """
    valid = available_goal_types(player)
    if goal_type not in valid:
        return False, f"Invalid goal type for this player: {goal_type}"
    try:
        target = int(target)
    except (TypeError, ValueError):
        return False, "Target must be a number."
    if target <= 0:
        return False, "Target must be positive."
    # Preseason window only (Jul-Oct): goals set after outcomes are
    # known are a reward farm, not ambition. Engine-enforced so MP
    # host and UI share the rule.
    when = on_date if isinstance(on_date, date) else date.today()
    if when.month not in (7, 8, 9, 10):
        return False, ("Season goals are set in preseason "
                       "(July-October) only.")
    # Difficulty floor: a target far below the player's established
    # level pays the full reward for nothing. Floor at 80% of last
    # season's production (or a sane absolute minimum).
    _floor = _goal_floor(player, goal_type)
    if _floor and target < _floor and goal_type != "gaa":
        return False, (f"Target too easy: {valid[goal_type][1]} goal "
                       f"must be at least {_floor} for this player.")
    if goal_type == "gaa":
        _ceiling = _gaa_ceiling(player)
        if target > _ceiling:
            return False, (f"GAA target too easy: must be "
                           f"{_ceiling / 100:.2f} or better for this goalie.")
    lo, hi = GOAL_TARGET_RANGES.get(goal_type, (1, 10 ** 9))
    if not lo <= target <= hi:
        label = valid[goal_type][1]
        hint = ""
        if goal_type == "save_pct":
            hint = " (enter 910 for .910)"
        elif goal_type == "gaa":
            hint = " (enter 250 for 2.50)"
        return False, (f"{label} target must be between {lo} and "
                       f"{hi}{hint}.")
    # One-per-type per team: the award chase belongs to one player.
    if team is not None:
        try:
            for mate in (getattr(team, "roster", None) or []):
                if mate is player:
                    continue
                mg = get_season_goal(mate)
                if mg and mg.get("type") == goal_type:
                    return False, (
                        f"{getattr(mate, 'full_name', 'A teammate')} already "
                        f"holds the {valid[goal_type][1]} goal. Clear theirs "
                        f"first to reassign it.")
        except Exception:
            pass
    try:
        _, label, _, _ = valid[goal_type]
        player.season_goal = {
            "type": goal_type,
            "target": target,
            "set_date": when.isoformat(),
            # September-year of the season judged: set Jul-Aug (after
            # rollover, before camp) or Sep-Oct both mean the season
            # starting this calendar year.
            "season_year": when.year if when.month >= 7 else when.year - 1,
        }
        return True, (f"{getattr(player, 'full_name', 'Player')}: "
                      f"{label} target set to {target}.")
    except Exception as exc:
        return False, str(exc)


def clear_season_goal(player, on_date=None, force=False) -> bool:
    """Clear a goal. Locked outside the preseason window so a goal
    cannot be swapped once outcomes are known. Returns success."""
    when = on_date if isinstance(on_date, date) else date.today()
    if not force and get_season_goal(player) and when.month not in (7, 8, 9, 10):
        return False
    try:
        player.season_goal = None
        return True
    except Exception:
        return False


def get_season_goal(player) -> Optional[dict]:
    try:
        return getattr(player, "season_goal", None)
    except Exception:
        return None


def goal_progress(player) -> Optional[dict]:
    """Current progress toward the goal: {type, target, current, pct, hit}."""
    goal = get_season_goal(player)
    if not goal:
        return None
    gtype = goal.get("type")
    target = goal.get("target", 0)
    spec = ALL_GOAL_TYPES.get(gtype)
    if not spec or not target:
        return None
    field, label, higher_is_better, _ = spec
    try:
        stats = getattr(player, "stats", None)
        current = getattr(stats, field, 0) or 0
        # Goalie rates: derive from raw totals when present -- the
        # stored save_percentage/goals_against_avg are only refreshed
        # by some sim paths and can sit stale at 0. Stored value is the
        # fallback (QA fakes / old saves with no raw totals).
        # save_pct target is 910-style (.910); gaa target 250-style.
        if gtype == "save_pct":
            sa = getattr(stats, "shots_against", 0) or 0
            sv = getattr(stats, "saves", 0) or 0
            current = (int(round(1000 * sv / sa)) if sa > 0
                       else int(round(float(current) * 1000)))
        elif gtype == "gaa":
            ga = getattr(stats, "goals_against", 0) or 0
            denom = ((getattr(stats, "wins", 0) or 0)
                     + (getattr(stats, "losses", 0) or 0)
                     or getattr(stats, "games_played", 0) or 0)
            current = (int(round(100 * ga / denom))
                       if ga > 0 and denom > 0
                       else int(round(float(current) * 100)))
        if higher_is_better:
            pct = min(100, int(100 * current / target)) if target else 0
            hit = current >= target
        else:
            pct = min(100, int(100 * target / current)) if current else 0
            hit = 0 < current <= target
        return {"type": gtype, "label": label, "target": target,
                "current": current, "pct": pct, "hit": hit}
    except Exception:
        return None


def evaluate_season_goals(players, season_year=None) -> List[dict]:
    """Season-end: check every goal, apply rewards. Returns a report list.

    Hit: +4 to two relevant attributes, +5 potential, morale +10.
    Young (<24) + smashed by 20%: potential grade bump (probabilistic).
    Miss: morale -5, no attribute penalty.

    Idempotent: the goal is cleared and the outcome banked in
    ``player.season_goal_history``; a goal whose season is already in
    history (re-fired season end, reloaded save) is cleared without
    paying out again.
    """
    report = []
    for p in players or []:
        goal = get_season_goal(p)
        prog = goal_progress(p)
        if not goal or not prog:
            continue
        syr = season_year
        if syr is None:
            syr = goal.get("season_year")
        try:
            syr = int(syr) if syr is not None else None
        except (TypeError, ValueError):
            syr = None
        history = getattr(p, "season_goal_history", None)
        if not isinstance(history, list):
            history = []
            try:
                p.season_goal_history = history
            except Exception:
                pass
        if syr is not None and any(
                isinstance(h, dict) and h.get("season_year") == syr
                for h in history):
            clear_season_goal(p, force=True)
            continue
        name = getattr(p, "full_name", "?")
        if prog["hit"]:
            _, _, higher_is_better, reward_attrs = \
                ALL_GOAL_TYPES[prog["type"]]
            gains = {}
            for attr in reward_attrs[:2]:
                try:
                    # Item 9: authority gate -- the +4 reward obeys the
                    # potential ceiling + texture budget like every
                    # other in-season writer (was uncapped).
                    import development_authority as _da
                    applied = _da.grant(p, attr, 4, "season_goal")
                    if applied:
                        gains[attr] = applied
                except Exception:
                    pass
            # Twice in a career, like the rungs of the grade: a target met
            # every year would otherwise make anyone a star.
            raised = sum(1 for h in history
                         if isinstance(h, dict) and h.get("potential"))
            lift = 5 if raised < 2 else 0
            p.potential = min(100, int(getattr(p, "potential", 50) or 50)
                              + lift)
            try:
                p.morale = min(100.0, float(getattr(p, "morale", 70) or 70) + 10)
            except Exception:
                pass
            # Young breakout: smashed the goal by 20%+ -> grade bump chance.
            grade_bump = False
            try:
                age = int(getattr(p, "age", 30) or 30)
                # "Smashed by 20%" is direction-aware: for
                # lower-is-better (GAA) beating the target means
                # coming in 20% UNDER it, not over it.
                if higher_is_better:
                    smashed = prog["current"] >= prog["target"] * 1.2
                else:
                    smashed = 0 < prog["current"] <= prog["target"] * 0.8
                if age < 24 and smashed:
                    import random
                    # Full rung ladder incl. +/- grades (real grades are
                    # like "C+"; the old bare-letter ladder never matched
                    # them, so the bump could not fire).
                    ladder = ["F", "F+", "D-", "D", "D+", "C-", "C", "C+",
                              "B-", "B", "B+", "A-", "A", "A+"]
                    cur_g = (getattr(p, "potential_grade", "C")
                             or "C").strip().upper()
                    if cur_g in ladder:
                        idx = ladder.index(cur_g)
                        if idx < len(ladder) - 1 and random.random() < 0.5:
                            p.potential_grade = ladder[idx + 1]
                            grade_bump = True
            except Exception:
                pass
            entry = {"player": name,
                     "player_id": getattr(p, "id", None),
                     "season_year": syr, "type": prog["type"],
                     "goal": prog["label"],
                     "target": prog["target"], "actual": prog["current"],
                     "hit": True, "gains": gains, "potential": lift,
                     "grade_bump": grade_bump}
            report.append(entry)
        else:
            try:
                p.morale = max(1.0, float(getattr(p, "morale", 70) or 70) - 5)
            except Exception:
                pass
            entry = {"player": name,
                     "player_id": getattr(p, "id", None),
                     "season_year": syr, "type": prog["type"],
                     "goal": prog["label"],
                     "target": prog["target"], "actual": prog["current"],
                     "hit": False, "gains": {},
                     "grade_bump": False}
            report.append(entry)
        # Bank the outcome (idempotency ledger + player history), then
        # clear the goal -- new season, new goals.
        try:
            history.append({
                "season_year": syr, "type": entry["type"],
                "target": entry["target"], "actual": entry["actual"],
                "hit": entry["hit"],
                "potential": entry.get("potential", 0)})
            p.season_goal_history = history
        except Exception:
            pass
        clear_season_goal(p, force=True)
    return report


# ---------------------------------------------------------------------------
# League lifecycle: preseason prompt / AI auto-set, season-end report
# ---------------------------------------------------------------------------

_NHL_LEAGUE_NAMES = ("", "National Hockey League", "NHL")


def _nhl_teams(league) -> List:
    return [t for t in (getattr(league, "teams", None) or [])
            if str(getattr(t, "league_name", "") or "")
            in _NHL_LEAGUE_NAMES]


def _is_human(team) -> bool:
    try:
        from game_classes import is_human_managed
        return bool(is_human_managed(team))
    except Exception:
        return bool(getattr(team, "is_user_team", False)
                    or getattr(team, "is_human_managed", False))


def _overall(p) -> float:
    fn = getattr(p, "overall_rating", None)
    try:
        return float(fn()) if callable(fn) else float(fn or 75)
    except (TypeError, ValueError):
        return 75.0


def auto_set_ai_goals(team, on_date) -> int:
    """Three stretch goals for an AI club (human clubs decide their own).

    Top forward (points), top defenseman (points), starting goalie
    (wins); targets scale with overall so they are stretch-but-reachable
    (90-OVR forward ~95 pts, 80 ~68, 70 ~41; goalie 90 ~38 wins).
    One-per-type-per-team holds by construction. Returns goals set.
    """
    if _is_human(team):
        return 0
    if int(getattr(team, "_season_goals_auto_year", 0) or 0) == on_date.year:
        return 0
    try:
        team._season_goals_auto_year = on_date.year
    except Exception:
        pass
    roster = list(getattr(team, "roster", None) or [])
    forwards = [p for p in roster if not is_goalie(p)
                and "DEFENSE" not in str(getattr(
                    getattr(p, "primary_position", None), "name", ""))
                and str(getattr(getattr(p, "primary_position", None),
                                "name", "")) not in ("LD", "RD")]
    defense = [p for p in roster if not is_goalie(p)
               and p not in forwards]
    goalies = [p for p in roster if is_goalie(p)]
    n = 0
    if forwards:
        top = max(forwards, key=_overall)
        target = int(round(max(35, min(110, (_overall(top) - 55) * 2.7))))
        n += 1 if set_season_goal(top, "points",
                                  max(target, _goal_floor(top, "points")),
                                  on_date=on_date, team=team)[0] else 0
    if defense:
        # Assists, not points: one-per-type-per-team means the top
        # forward already holds the points goal.
        top = max(defense, key=_overall)
        target = int(round(max(15, min(65, (_overall(top) - 55) * 1.3))))
        n += 1 if set_season_goal(top, "assists",
                                  max(target, _goal_floor(top, "assists")),
                                  on_date=on_date, team=team)[0] else 0
    if goalies:
        top = max(goalies, key=_overall)
        target = int(round(max(15, min(42, _overall(top) - 52))))
        n += 1 if set_season_goal(top, "wins",
                                  max(target, _goal_floor(top, "wins")),
                                  on_date=on_date, team=team)[0] else 0
    return n


def _inbox(team, subject, content, on_date):
    inbox = getattr(team, "inbox", None)
    if inbox is None:
        return False
    try:
        from game_classes import EmailMessage
        msg = EmailMessage(
            sender="Development Staff", sender_type="Staff",
            subject=subject, content=content, date_sent=on_date,
            is_important=True, category="Development", priority=2,
            game_date_sent=on_date,
            related_team=getattr(team, "team_name", None))
        if hasattr(inbox, "add_message"):
            inbox.add_message(msg)
        elif hasattr(inbox, "append"):
            inbox.append(msg)
        else:
            return False
        return True
    except Exception:
        return False


def daily_season_goals_tick(league, on_date, app=None) -> Dict[str, int]:
    """Production entry point: call once per game day, any date.

    September (camp/preseason): AI clubs auto-set goals once; human
    clubs with no goals set get one inbox prompt. Other months: no-op.
    Never raises.
    """
    summary = {"ai_set": 0, "prompts": 0}
    if league is None or not isinstance(on_date, date):
        return summary
    try:
        if on_date.month != 9:
            return summary
        for team in _nhl_teams(league):
            if _is_human(team):
                if int(getattr(team, "_season_goals_prompt_year", 0)
                       or 0) == on_date.year:
                    continue
                try:
                    team._season_goals_prompt_year = on_date.year
                except Exception:
                    pass
                roster = list(getattr(team, "roster", None) or [])
                if any(get_season_goal(p) for p in roster):
                    continue
                body = (
                    "Set this season's player goals before opening night.\n\n"
                    "Give a player a concrete target -- 30 goals, 70 "
                    "points, 25 wins (Team menu -> Season Goals). One "
                    "player per goal type. Hit it and he earns +4 to two "
                    "key attributes, +5 potential and a morale surge; a "
                    "young player who smashes his goal can jump a "
                    "potential grade. Miss and it costs a little morale "
                    "only -- ambition is rewarded, not punished.")
                if _inbox(team, "Season Goals -- set player targets",
                          body, on_date):
                    summary["prompts"] += 1
            else:
                summary["ai_set"] += auto_set_ai_goals(team, on_date)
    except Exception:
        pass
    return summary


def evaluate_league_season_goals(league, app=None,
                                 season_year=None,
                                 on_date=None) -> Dict[str, int]:
    """Season-end entry point: evaluate every NHL club's goals.

    MUST run before season stats are wiped. Rewards apply once (see
    evaluate_season_goals ledger); each human club gets a hit/miss
    inbox report. Never raises.
    """
    summary = {"evaluated": 0, "hits": 0, "inbox": 0}
    if league is None:
        return summary
    when = on_date if isinstance(on_date, date) else (
        getattr(app, "current_date", None) or date(
            int(getattr(league, "season_year", 0) or date.today().year) + 1,
            6, 30))
    syr = season_year
    if syr is None:
        syr = getattr(league, "season_year", None)
    try:
        for team in _nhl_teams(league):
            # Wherever he ended the season: a man sent down or traded
            # still had his target.
            club = [p for pool in ("roster", "ahl_roster", "prospects")
                    for p in getattr(team, pool, None) or []]
            report = evaluate_season_goals(club, season_year=syr)
            if not report:
                continue
            summary["evaluated"] += len(report)
            summary["hits"] += sum(1 for r in report if r["hit"])
            if _is_human(team):
                lines = [f"SEASON GOALS REPORT -- "
                         f"{getattr(team, 'team_name', '')}", ""]
                for r in report:
                    if r["hit"]:
                        gains = ", ".join(
                            f"{a.replace('_', ' ')} +{v}"
                            for a, v in (r["gains"] or {}).items() if v)
                        lines.append(
                            f"  HIT  {r['player']}: {r['actual']} "
                            f"{r['goal']} (target {r['target']})"
                            + "".join(f" -- {part}" for part in (
                                gains, "+5 potential"
                                if r.get("potential") else "") if part)
                            + (" -- potential grade up!"
                               if r["grade_bump"] else ""))
                    else:
                        lines.append(
                            f"  MISS {r['player']}: {r['actual']} "
                            f"{r['goal']} (target {r['target']})")
                if _inbox(team, "Season Goals Report",
                          "\n".join(lines), when):
                    summary["inbox"] += 1
                if app is not None:
                    try:
                        hits = sum(1 for r in report if r["hit"])
                        app.add_news(
                            f"Season goals: {hits}/{len(report)} hit for "
                            f"{getattr(team, 'team_name', 'the club')}.")
                    except Exception:
                        pass
    except Exception:
        pass
    return summary


# ---------------------------------------------------------------------------
# Multiplayer authority
# ---------------------------------------------------------------------------

def apply_season_goal_action(team, params, on_date=None) -> Tuple[bool, str]:
    """Host-side MP handler body for ``set_season_goal``.

    Params: {player_id, type, target} or {player_id, clear: true}.
    Roster ownership + one-per-type-per-team validated on the host.
    Returns (ok, message) for ACTION_ACK / ACTION_REJECT.
    """
    params = params or {}
    pid = params.get("player_id")
    player = None
    for p in list(getattr(team, "roster", None) or []):
        if str(getattr(p, "id", "")) == str(pid):
            player = p
            break
    if player is None:
        return False, "That player isn't on your club."
    if params.get("clear"):
        if not clear_season_goal(
                player,
                on_date=on_date if isinstance(on_date, date) else None):
            return False, ("Season goals are locked outside the "
                           "preseason window.")
        return True, (f"{getattr(player, 'full_name', 'Player')}: "
                      "season goal cleared.")
    return set_season_goal(
        player, str(params.get("type") or ""), params.get("target"),
        on_date=on_date if isinstance(on_date, date) else date.today(),
        team=team)
