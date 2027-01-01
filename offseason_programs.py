"""Offseason training programs: GM-directed summer development.

After the Cup is lifted (June), the GM assigns each player an offseason
focus -- the same 8 Development Center focuses -- plus an intensity.
Through July and August, weekly PracticeEngine ticks develop the chosen
attributes. No game fatigue in summer, so players can push harder, but
there's no game experience either (smaller gains than in-season programs).

Results surface at training camp (Sept 12-30): campers with strong
offseasons show attribute gains in their camp reports.

Production wiring (2026-12-23, ranked item #1): this module owns the
whole lifecycle behind three entry points the integrator calls from
main.py (see BETA_BLOCKER_FIXES / worker report for the exact hooks):

* ``daily_offseason_tick(league, on_date, app=None)`` -- call once per
  day from ``_process_daily_maintenance``. July: AI clubs auto-assign,
  human clubs get one inbox prompt; Jul-Aug: weekly ticks (catch-up
  safe -- a bulk/auto-advance jump still runs every owed week, capped
  at 8); Sept 12+: camp-results inbox per human club, programs cleared.
* ``apply_offseason_action(team, params, on_date=None)`` -- MP host
  authority: validates roster ownership + focus/intensity, applies to
  the canonical player. Clients route ``set_offseason_program``.
* The existing ``open_offseason_programs_window`` UI assigns through
  ``assign_offseason_program`` / ``clear_offseason_program``.

Storage: player.offseason_program = plain dict (pickle/MP-snapshot
safe, no date objects):
    {'focus': str, 'intensity': str, 'assigned': 'YYYY-MM-DD',
     'season_year': int,        # calendar year of the Jul-Aug run
     'weeks_done': int, 'total_gains': {attr: float},
     'last_tick': 'YYYY-MM-DD' | None}
Old saves with a ``date`` in 'assigned' (or missing keys) read fine.
"""

import importlib  # R18 deferred Tk-module imports
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

# Reuse the Development Center focus/intensity labels so the GM learns
# one vocabulary. Maps to PracticeType via enhanced_practice_system.
OFFSEASON_FOCUSES = [
    "Skating & Speed",
    "Shooting Accuracy",
    "Passing & Vision",
    "Defensive Positioning",
    "Physical Conditioning",
    "Mental Toughness",
    "Position-Specific Skills",
    "Hockey IQ Development",
]

OFFSEASON_INTENSITIES = ["Light", "Standard", "Intensive"]

# Offseason window: programs run weekly through July + August.
OFFSEASON_START_MONTH = 7
OFFSEASON_END_MONTH = 8
MAX_WEEKS = 8  # Jul 1 .. late Aug weekly ticks, catch-up cap
CAMP_REPORT_MONTH = 9
CAMP_REPORT_DAY = 12  # training camp opens Sep 12 (training_camp.py)

_NHL_LEAGUE_NAMES = ("", "National Hockey League", "NHL")


def _as_date(value) -> Optional[date]:
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _summer_year(on_date: date) -> int:
    """Calendar year of the Jul-Aug run an assignment belongs to.

    Assigned Sep-Dec -> next summer; Jan-Aug -> this summer. Forgiving
    on purpose: the GM can set programs whenever the window is open and
    they take effect in the next Jul-Aug window.
    """
    return on_date.year + 1 if on_date.month > OFFSEASON_END_MONTH \
        else on_date.year


def _org(team) -> list:
    """Everyone a summer program can be set for."""
    return [p for pool in ("roster", "ahl_roster", "prospects")
            for p in getattr(team, pool, None) or []]


def is_offseason(check_date) -> bool:
    """True during the assignable/run window (June assign, Jul-Aug run)."""
    try:
        return check_date.month in (6, 7, 8)
    except Exception:
        return False


def assign_offseason_program(player, focus: str, intensity: str,
                             on_date=None) -> Tuple[bool, str]:
    """Assign a summer program. Returns (ok, message).

    Re-assigning in the same summer (focus change mid-July) keeps the
    weeks already trained and the gains banked so far.
    """
    if focus not in OFFSEASON_FOCUSES:
        return False, f"Unknown focus: {focus}"
    if intensity not in OFFSEASON_INTENSITIES:
        return False, f"Unknown intensity: {intensity}"
    from reputation_system import _now
    when = _as_date(on_date) or _as_date(_now())
    summer = _summer_year(when)
    try:
        old = get_offseason_program(player) or {}
        keep = old if int(old.get("season_year") or 0) == summer else {}
        player.offseason_program = {
            "focus": focus,
            "intensity": intensity,
            "assigned": keep.get("assigned") or when.isoformat(),
            "season_year": summer,
            "weeks_done": int(keep.get("weeks_done") or 0),
            "total_gains": dict(keep.get("total_gains") or {}),
            "last_tick": keep.get("last_tick"),
        }
        return True, (f"{getattr(player, 'full_name', 'Player')}: "
                      f"{focus} ({intensity}) assigned for the summer.")
    except Exception as exc:
        return False, str(exc)


def clear_offseason_program(player) -> None:
    """Remove a player's summer program."""
    try:
        player.offseason_program = None
    except Exception:
        pass


def get_offseason_program(player) -> Optional[dict]:
    """The player's assigned summer program, or None."""
    try:
        prog = getattr(player, "offseason_program", None)
        return prog if isinstance(prog, dict) and prog.get("focus") else None
    except Exception:
        return None


def _weeks_owed(prog: dict, on_date: Optional[date]) -> int:
    """Weekly sessions owed as of on_date (0..MAX_WEEKS - weeks_done).

    Undated call (legacy/QA): exactly one week. Dated: one session per
    elapsed week since max(Jul 1, assigned), so a date jump (bulk sim,
    auto-advance, save loaded in August) catches up instead of silently
    skipping the summer. Sessions for a future summer never run early;
    a finished summer (Sep+) owes every week since he was assigned, so
    camp reports are complete even if nobody ticked in August.
    """
    done = int(prog.get("weeks_done") or 0)
    if on_date is None:
        return 1 if done < MAX_WEEKS else 0
    summer = int(prog.get("season_year") or _summer_year(on_date))
    if on_date < date(summer, OFFSEASON_START_MONTH, 1):
        return 0  # assigned ahead of time; summer hasn't started
    assigned = _as_date(prog.get("assigned")) or date(summer, 7, 1)
    start = max(date(summer, OFFSEASON_START_MONTH, 1), assigned)
    until = min(on_date, date(summer, CAMP_REPORT_MONTH, 1))
    target = (min(MAX_WEEKS, (until - start).days // 7 + 1)
              if until > start or on_date < date(summer, CAMP_REPORT_MONTH, 1)
              else 0)
    return max(0, target - done)


def run_offseason_week(players, on_date=None, team=None) -> Dict[str, dict]:
    """Weekly development tick(s) for all assigned programs.

    Uses the shared PracticeEngine so coaching, archetype affinity, and
    age curves all apply (pass ``team`` for the coaching-staff path).
    Idempotent per owed week: calling again the same day (or re-loading
    a save and re-ticking) runs nothing extra -- ``weeks_done`` in the
    plain program dict is the ledger, and it persists in the save.

    Returns {player_id: {'focus', 'gains' (this call), 'total_gains',
    'weeks_done', 'player_name'}} for the camp report.
    """
    results = {}
    when = _as_date(on_date)
    try:
        PracticeEngine = importlib.import_module("enhanced_practice_system").PracticeEngine
        FOCUS_TO_PRACTICE_TYPE = importlib.import_module("enhanced_practice_system").FOCUS_TO_PRACTICE_TYPE
        INTENSITY_LABEL_TO_ENUM = importlib.import_module("enhanced_practice_system").INTENSITY_LABEL_TO_ENUM
    except Exception:
        return results

    engine = PracticeEngine()
    for p in players or []:
        prog = get_offseason_program(p)
        if not prog:
            continue
        focus = prog.get("focus")
        intensity = prog.get("intensity", "Standard")
        ptype = FOCUS_TO_PRACTICE_TYPE.get(focus)
        pint = INTENSITY_LABEL_TO_ENUM.get(intensity)
        if ptype is None or pint is None:
            continue
        owed = _weeks_owed(prog, when)
        if owed <= 0:
            continue
        call_gains: Dict[str, float] = {}
        ran = 0
        for _ in range(owed):
            try:
                result = engine.execute_practice(
                    p, ptype, pint, duration_minutes=60,
                    team=team, offseason=True)
            except TypeError:
                # Older PracticeEngine without team/offseason kwargs.
                try:
                    result = engine.execute_practice(
                        p, ptype, pint, duration_minutes=60)
                except Exception:
                    break
            except Exception:
                break
            ran += 1
            gains = dict(getattr(result, "improvements", None) or {})
            if not gains and getattr(result, "skill_gain", 0):
                gains = {"total": float(result.skill_gain)}
            for attr, pts in gains.items():
                try:
                    call_gains[attr] = call_gains.get(attr, 0.0) + float(pts)
                except (TypeError, ValueError):
                    continue
        if not ran:
            continue
        prog["weeks_done"] = int(prog.get("weeks_done") or 0) + ran
        total = dict(prog.get("total_gains") or {})
        for attr, pts in call_gains.items():
            total[attr] = round(total.get(attr, 0.0) + pts, 3)
        prog["total_gains"] = total
        if when is not None:
            prog["last_tick"] = when.isoformat()
        try:
            p.offseason_program = prog
        except Exception:
            pass
        results[getattr(p, "id", id(p))] = {
            "focus": focus,
            "gains": call_gains,
            "total_gains": dict(total),
            "weeks_done": prog["weeks_done"],
            "player_name": getattr(p, "full_name", "?"),
        }
    return results


# ---------------------------------------------------------------------------
# League lifecycle: AI auto-assign, human prompt, camp results
# ---------------------------------------------------------------------------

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


def _ai_focus_intensity(player) -> Tuple[str, str]:
    """Sensible default program for an AI club's player."""
    pos = str(getattr(getattr(player, "primary_position", None),
                      "name", "") or "").upper()
    age = int(getattr(player, "age", 25) or 25)
    if "GOALIE" in pos:
        focus = "Position-Specific Skills"
    elif "DEFENSE" in pos or pos in ("LD", "RD"):
        focus = "Defensive Positioning" if age >= 24 else "Skating & Speed"
    elif age < 24:
        focus = "Skating & Speed"
    else:
        focus = "Hockey IQ Development"
    intensity = ("Intensive" if age < 24 else
                 "Standard" if age <= 30 else "Light")
    return focus, intensity


def auto_assign_ai_programs(team, on_date) -> int:
    """Give every unassigned player on an AI club a default program.

    Human clubs are never auto-assigned (their GM decides; they get the
    inbox prompt instead). Returns how many were assigned.
    """
    if _is_human(team):
        return 0
    summer = _summer_year(on_date)
    n = 0
    for p in list(getattr(team, "roster", None) or []):
        prog = get_offseason_program(p)
        if prog and int(prog.get("season_year") or 0) == summer:
            continue
        focus, intensity = _ai_focus_intensity(p)
        ok, _ = assign_offseason_program(p, focus, intensity,
                                         on_date=on_date)
        n += 1 if ok else 0
    return n


def _inbox(team, subject, content, on_date, category="Development"):
    """Deliver one EmailMessage to a team's inbox. Returns delivered."""
    inbox = getattr(team, "inbox", None)
    if inbox is None:
        return False
    try:
        from game_classes import EmailMessage
        msg = EmailMessage(
            sender="Development Staff", sender_type="Staff",
            subject=subject, content=content, date_sent=on_date,
            is_important=True, category=category, priority=2,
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


def _prompt_human_teams(teams, on_date) -> int:
    """One July inbox prompt per human club that hasn't set programs."""
    sent = 0
    for team in teams:
        if not _is_human(team):
            continue
        if int(getattr(team, "_offseason_prompt_year", 0) or 0) \
                == on_date.year:
            continue
        roster = list(getattr(team, "roster", None) or [])
        assigned = sum(1 for p in roster if get_offseason_program(p))
        try:
            team._offseason_prompt_year = on_date.year
        except Exception:
            pass
        if roster and assigned >= len(roster):
            continue  # GM already set everyone; no nag
        body = (
            "Summer training programs are open.\n\n"
            f"{assigned} of {len(roster)} players on your roster have an "
            "offseason program. Assign each player a focus and intensity "
            "(Team menu -> Offseason Programs) and they will train "
            "weekly through July and August. Results land in the "
            "training-camp report in September.\n\n"
            "Young players gain the most; Intensive programs are "
            "fatigue-free in summer but there are no game reps, so gains "
            "run smaller than in-season work.")
        if _inbox(team, "Offseason Programs -- set summer training",
                  body, on_date):
            sent += 1
    return sent


def _camp_due(prog: dict, on_date: date) -> bool:
    """True when a program's summer is over and results are due."""
    summer = int(prog.get("season_year") or 0)
    if not summer:
        return False
    return on_date >= date(summer, CAMP_REPORT_MONTH, CAMP_REPORT_DAY)


def deliver_camp_results(league, on_date, app=None) -> Dict[str, int]:
    """Camp-results inbox per human club; clears finished programs.

    Runs the owed-week catch-up first so a skipped August still trains.
    Idempotent: programs are cleared as reported, so a second call (or
    a reloaded save) sends nothing. Future-summer assignments (set in
    October for next July) are left untouched.
    """
    summary = {"teams_reported": 0, "players_reported": 0, "inbox": 0}
    for team in _nhl_teams(league):
        due = [p for p in _org(team)
               if (get_offseason_program(p)
                   and _camp_due(get_offseason_program(p), on_date))]
        if not due:
            continue
        # Catch up any weeks a date jump skipped, then report.
        run_offseason_week(due, on_date=on_date, team=team)
        rows = []
        for p in due:
            prog = get_offseason_program(p) or {}
            total = prog.get("total_gains") or {}
            top = sorted(total.items(), key=lambda kv: -kv[1])[:3]
            rows.append((sum(total.values()), p, prog, top))
        rows.sort(key=lambda r: -r[0])
        if _is_human(team):
            lines = [
                f"OFFSEASON TRAINING RESULTS -- "
                f"{getattr(team, 'team_name', '')}",
                f"Summer {rows[0][2].get('season_year')}: "
                f"{len(rows)} players completed programs. "
                "Gains are attribute points banked over the summer.",
                ""]
            for tot, p, prog, top in rows:
                gains = ", ".join(
                    f"{a.replace('_', ' ')} +{v:.1f}" for a, v in top)
                lines.append(
                    f"  {getattr(p, 'full_name', '?')} -- "
                    f"{prog.get('focus')} ({prog.get('intensity')}), "
                    f"{prog.get('weeks_done', 0)} weeks"
                    + (f": {gains}" if gains else ": no measurable gain"))
            if _inbox(team, "Offseason Training Results",
                      "\n".join(lines), on_date):
                summary["inbox"] += 1
            if app is not None and rows:
                try:
                    best = rows[0]
                    app.add_news(
                        f"Offseason results: "
                        f"{getattr(best[1], 'full_name', '?')} led "
                        f"{getattr(team, 'team_name', 'the club')} with "
                        f"+{best[0]:.1f} attribute points over the summer.")
                except Exception:
                    pass
        for p in due:
            clear_offseason_program(p)
        summary["teams_reported"] += 1
        summary["players_reported"] += len(due)
    return summary


def daily_offseason_tick(league, on_date, app=None) -> Dict[str, int]:
    """Production entry point: call once per game day, any date.

    Jul 1-31 first call: AI auto-assign + human prompt. Jul 1-Sep 11:
    weekly ticks (owed-week ledger makes daily calls safe). Sep 12+:
    camp results + clear. Outside the window: cheap no-op. Never raises.
    """
    summary = {"ai_assigned": 0, "prompts": 0, "ticked": 0,
               "teams_reported": 0, "players_reported": 0, "inbox": 0}
    when = _as_date(on_date)
    if league is None or when is None:
        return summary
    try:
        teams = _nhl_teams(league)
        if when.month in (OFFSEASON_START_MONTH, OFFSEASON_END_MONTH):
            for team in teams:
                summary["ai_assigned"] += auto_assign_ai_programs(
                    team, when)
            summary["prompts"] = _prompt_human_teams(teams, when)
            for team in teams:
                res = run_offseason_week(
                    _org(team), on_date=when, team=team)
                summary["ticked"] += len(res)
        elif (when.month == CAMP_REPORT_MONTH
              and when.day >= CAMP_REPORT_DAY) or when.month > 9:
            summary.update(deliver_camp_results(league, when, app=app))
        elif when.month == CAMP_REPORT_MONTH:
            # Sep 1-11: last catch-up before camp opens.
            for team in teams:
                res = run_offseason_week(
                    _org(team), on_date=when, team=team)
                summary["ticked"] += len(res)
    except Exception:
        pass
    return summary


# ---------------------------------------------------------------------------
# Multiplayer authority
# ---------------------------------------------------------------------------

def apply_offseason_action(team, params, on_date=None) -> Tuple[bool, str]:
    """Host-side MP handler body for ``set_offseason_program``.

    Params: {player_id, focus, intensity} or {player_id, clear: true}.
    The player must be on the acting club's roster -- a client can never
    set another club's summer. Returns (ok, message) for ACTION_ACK /
    ACTION_REJECT.
    """
    if not is_offseason(_as_date(on_date) or on_date):
        return False, "Summer programs can only be set in June, July or August."
    params = params or {}
    pid = params.get("player_id")
    player = None
    # Own-club pools: the development screen offers AHL/prospects too.
    for pool in ("roster", "ahl_roster", "prospects"):
        for p in list(getattr(team, pool, None) or []):
            if str(getattr(p, "id", "")) == str(pid):
                player = p
                break
        if player is not None:
            break
    if player is None:
        return False, "That player isn't on your club."
    if params.get("clear"):
        clear_offseason_program(player)
        return True, (f"{getattr(player, 'full_name', 'Player')}: "
                      "offseason program cleared.")
    return assign_offseason_program(
        player, str(params.get("focus") or ""),
        str(params.get("intensity") or "Standard"),
        on_date=_as_date(on_date))
