"""Fantasy draft: snake redistribution of every NHL roster.

Native port of web_ui/templates/fantasy_draft.html +
web_ui/static/js/fantasy_draft.js + the fantasy-draft routes in
web_ui/screens/inbox_actions.py (which enqueue the bridge ops
fantasy_draft_begin / fantasy_draft_pick). Calls the game object
DIRECTLY -- no Flask/HTTP, no command queue, no JSON.

Features: Begin button (only when pending_fantasy_draft), 4 tabs
(Available / My Picks / Recent / Order), search + position pills
(with the LD/RD split for defensemen), draft-clock display,
per-prospect Draft buttons (only on the user's pick). Polling: a
2s QTimer runs while the draft is active and it is NOT the user's
pick (AI picks appear live) and stops on the user's turn.

Multiplayer: the host runs the draft here. A connected friend drafts for
their own club in the same room on their computer, on a clock; the host
enters the pick of a friend who is offline. multiplayer/fantasy_room.py
carries the picks between the two.

Game methods used (all real, same as the web bridge called):
  - fantasy_draft.get_fantasy_draft_manager / fantasy_session_valid /
    FantasyDraftManager (get_current_pick, is_draft_complete,
    get_available_players, make_pick, make_ai_pick,
    assign_drafted_player, normalize_post_draft_rosters,
    audit_fantasy_draft, draft_order, draft_picks, config.rounds)
  - gm.pending_fantasy_draft, gm.checkpoint_manager, gm.league,
    gm.user_team, gm._web_fantasy_completed (completion record)
  - coach_season_meeting.on_fantasy_draft_complete
"""
import logging as _logging
import time as _time
_logger = _logging.getLogger(__name__)

from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea,
    QSizePolicy, QSplitter, QTableWidget, QTableWidgetItem, QTabWidget,
    QVBoxLayout, QWidget,
)
import importlib  # R18: deferred Tk-module imports use importlib.import_module
                  # (invisible to PyInstaller's static analysis).
from PySide6.QtCore import Qt, QTimer

from multiplayer import fantasy_room
from .base import BaseScreen, clear_layout, draft_people_row, user_team
from native_ui.wording import sentence
from native_ui.safe import safe_call
from native_ui.dialogs import modal
from native_ui.theme import style_text
from native_ui import team_colors as _tc


# ---------------------------------------------------------------------------
# generic helpers
# ---------------------------------------------------------------------------


def _resolve_gm(game):
    return safe_call(lambda: getattr(game, "game_manager", None), context="fantasy_draft/_resolve_gm") or game


def _user_team(game):
    gm = _resolve_gm(game)
    return (safe_call(lambda: gm.user_team, context="fantasy_draft/_user_team")
            or safe_call(lambda: getattr(game, "user_team", None), context="fantasy_draft/_user_team"))


def _user_league(game):
    gm = _resolve_gm(game)
    return (safe_call(lambda: gm.league, context="fantasy_draft/_user_league")
            or safe_call(lambda: getattr(game, "league", None), context="fantasy_draft/_user_league"))


def _player_ovr(p, team=None):
    """Scout-belief overall centre for the perceiving (user) club --
    never the sealed true overall, fail-closed to the prior centre
    (mirrors draft.py; the pool used to sort AND display true OVR).
    Own drafted players read exact via is_own_player. The centre is
    a sort/filter key; display uses _ovr_text's range."""
    try:
        from scouting_profiles import belief_overall_fail_closed
        return int(round(belief_overall_fail_closed(p, team=team)))
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)
        return 70


def _ovr_text(p, team=None):
    """Fogged OVR display: range around the belief centre, exact
    only for own players / fog off (fog_display.ovr_estimate)."""
    try:
        from .fog_display import ovr_estimate
        return ovr_estimate(p, team)[0]
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)
        return str(_player_ovr(p, team))


def _clean_pos(p):
    """Position abbreviation with the LD/RD split (web _clean_position)."""
    try:
        pos = getattr(p, "primary_position", "")
        s = str(pos or "")
        if "." in s:
            s = s.split(".")[-1]
        s = s.strip().upper()
        mapping = {"CENTER": "C", "LEFT_WING": "LW", "RIGHT_WING": "RW",
                   "LEFT_DEFENSE": "LD", "RIGHT_DEFENSE": "RD",
                   "GOALIE": "G"}
        return mapping.get(s, s or "?")
    except Exception:
        return "?"


def _same_team(a, b):
    if a is None or b is None:
        return False
    if a is b:
        return True
    na = safe_call(lambda: getattr(a, "team_name", None), context="fantasy_draft/_same_team")
    nb = safe_call(lambda: getattr(b, "team_name", None), context="fantasy_draft/_same_team")
    return na is not None and na == nb


def _other_human(mgr, team):
    """True when another person runs the club on the clock (a friend in
    a multiplayer league). The computer never picks for them: the host
    enters the pick they ask for."""
    if team is None or _same_team(team, getattr(mgr, "user_team", None)):
        return False
    from game_classes import is_human_managed
    return bool(is_human_managed(team))


HOST_RUNS_IT = "The host runs the draft."


def _is_client(game):
    from mp_routes import is_mp_client
    return is_mp_client(game)


def _friend_online(game, mgr, team):
    """A friend who is connected picks on their own computer."""
    return bool(_other_human(mgr, team)
                and fantasy_room.peer_for(_resolve_gm(game), team))


def friend_tick(game, now=None):
    """Once a second on the host: run a friend's clock (see host_tick) and
    close the draft when their pick was the last one."""
    gm = _resolve_gm(game)
    mgr = fantasy_room.manager_of(gm)
    if mgr is not None and mgr.draft_started and mgr.is_draft_complete():
        before = mgr.current_pick - 1
        _complete_draft(game, mgr)
        fantasy_room.share_picks(gm, mgr, before)
        return "picked"
    return fantasy_room.host_tick(
        gm, _other_human, lambda: auto_pick_user(game, clock_ran_out=True),
        now=now)


def _fmt_salary(v):
    try:
        return f"${int(v or 0):,}"
    except Exception:
        return "$0"

# ---------------------------------------------------------------------------
# PD-03/09: full contract + identity (archetype/personality/ambition).
# Shared by draft.py + compare.py (imported lazily there). Fog-safe:
# archetype is how he plays (fog_display.archetype_label, visible on
# the ice), personality is the public attitude label the profile shows
# for other clubs, ambition is the public label -- all read-only, no
# ensure_*/RNG seeding from a display path.
# ---------------------------------------------------------------------------

AMBITION_LABELS = {"cup": "Stanley Cup", "money": "Money",
                   "ice_time": "Ice Time", "stability": "Stability",
                   "home": "Hometown",
                   "good_life": "Good Life"}
PERSONALITY_LABELS = ("Model professional", "Even-keeled", "Emotional",
                      "Fiery", "Volatile")
ARCHETYPE_NAMES = (
    "Sniper", "Playmaker", "Power Forward", "Two-Way Forward",
    "Grinder", "Enforcer", "Depth Forward", "Offensive Defenseman",
    "Defensive Defenseman", "Two-Way Defenseman",
    "Physical Defenseman", "Puck-Moving Defenseman",
    "Depth Defenseman", "Butterfly Goalie", "Hybrid Goalie",
    "Athletic Goalie", "Puck-Handling Goalie", "Backup Goalie")


def _money_short(v):
    try:
        v = int(v or 0)
    except Exception:
        return "$0"
    if abs(v) >= 1_000_000:
        return f"${v / 1e6:.2f}M"
    if abs(v) >= 1_000:
        return f"${v / 1e3:.0f}K"
    return f"${v:,}"


def season_year_of(game):
    """League season start year (2026 = 2026-27) or 0 if unknown."""
    try:
        gm = _resolve_gm(game)
        league = getattr(gm, "league", None) or getattr(game, "league", None)
        return int(getattr(league, "season_year", 0) or 0)
    except Exception:
        return 0


def contract_info(player, season_year=0, salary_override=None):
    """Full contract read (game_classes.Contract): AAV x years,
    expiry, clause, type, bonuses. Never raises; no contract ->
    summary 'No contract on file'."""
    c = getattr(player, "contract", None)
    def _i(attr):
        try:
            return int(getattr(c, attr, 0) or 0) if c is not None else 0
        except Exception:
            return 0
    salary = int(salary_override or 0) or _i("salary") or int(
        getattr(player, "salary", 0) or 0)
    years = _i("years_remaining")
    if c is None and not salary:
        return {"salary": 0, "years": 0, "expires": "", "clause": "",
                "type": "", "bonuses": "", "summary": "No contract on file",
                "short": "no contract"}
    # Clause: NMC supersedes NTC supersedes modified NTC.
    clause = ""
    if c is not None and getattr(c, "no_movement_clause", False):
        clause = "NMC"
    elif c is not None and getattr(c, "no_trade_clause", False):
        clause = "NTC"
    elif c is not None and _i("modified_ntc_teams") > 0:
        n = _i("modified_ntc_teams")
        clause = (f"m-NTC ({n} approved teams)"
                  if getattr(c, "modified_ntc_approved", False)
                  else f"m-NTC ({n}-team no-trade list)")
    elif c is not None and getattr(c, "no_trade_list", None):
        clause = f"m-NTC ({len(c.no_trade_list)}-team no-trade list)"
    types = []
    if c is not None and getattr(c, "entry_level", False):
        types.append("ELC")
    if c is not None and getattr(c, "two_way", False):
        ahl = _i("ahl_salary")
        types.append("two-way" + (f" (AHL {_money_short(ahl)})" if ahl else ""))
    elif c is not None:
        types.append("one-way")
    bonuses = []
    if _i("signing_bonus"):
        bonuses.append(f"signing bonus {_money_short(_i('signing_bonus'))}")
    if _i("performance_bonus"):
        bonuses.append(f"perf. bonus {_money_short(_i('performance_bonus'))}/yr")
    if years <= 0:
        expires = "expired"
    elif season_year:
        expires = str(int(season_year) + years)
    else:
        expires = f"in {years} yr{'s' if years != 1 else ''}"
    # Status at expiry, only when it is actually imminent.
    status = ""
    if years <= 1:
        try:
            import rfa_system as _rs
            status = "UFA" if _rs.is_ufa_eligible(player) else "RFA"
        except Exception:
            status = ""
    if years > 0:
        parts = [f"{_money_short(salary)} AAV",
                 f"× {years} yr{'s' if years != 1 else ''}",
                 f"expires {expires}" + (f" → {status}" if status else "")]
    else:
        # Unsigned / expired deal (incl. draft prospects on the
        # default contract): never dress it up as a live AAV term.
        parts = ["Unsigned" + (f" ({status})" if status else "")]
        if salary:
            parts.append(f"last AAV {_money_short(salary)}")
    if clause:
        parts.append(clause)
    parts.extend(types)
    parts.extend(bonuses)
    if _i("pending_extension_years") and _i("pending_extension_salary"):
        parts.append(f"extension signed: "
                     f"{_money_short(_i('pending_extension_salary'))} AAV "
                     f"× {_i('pending_extension_years')} yrs")
    short_bits = [f"{_money_short(salary)}"] if years > 0 else ["unsigned"]
    if years > 0:
        short_bits.append(f"{years}yr")
    if clause:
        short_bits.append(clause.split(" (")[0])
    if "ELC" in types:
        short_bits.append("ELC")
    elif any(t.startswith("two-way") for t in types):
        short_bits.append("2-way")
    return {"salary": salary, "years": years, "expires": expires,
            "status_at_expiry": status, "clause": clause,
            "type": " / ".join(types), "bonuses": " · ".join(bonuses),
            "summary": " · ".join(parts), "short": " · ".join(short_bits)}


def identity_info(player):
    """{archetype, personality, ambition, ambition_key, nationality,
    junior_league} -- public/fog-safe labels only, read-only."""
    try:
        from .fog_display import archetype_label
        arch = archetype_label(player)
    except Exception:
        arch = str(getattr(player, "archetype", "") or "—")
    personality = ""
    controversy = getattr(player, "controversy", None)
    if controversy is not None:
        try:
            score = int(controversy or 0)
            personality = next(
                lab for thr, lab in ((80, "Volatile"), (60, "Fiery"),
                                     (40, "Emotional"), (20, "Even-keeled"),
                                     (0, "Model professional"))
                if score >= thr)
        except Exception:
            personality = ""
    amb_key = str(getattr(player, "ambition", "") or "")
    return {"archetype": arch or "—", "personality": personality,
            "ambition": AMBITION_LABELS.get(amb_key, ""),
            "ambition_key": amb_key if amb_key in AMBITION_LABELS else "",
            "nationality": str(getattr(player, "nationality", "") or ""),
            "junior_league": str(getattr(player, "junior_league", "")
                                 or "").strip()}



# ---------------------------------------------------------------------------
# fantasy-draft manager lifecycle (ported from web_ui/bridge.py;
# web bridge ops: _fantasy_draft_manager / _fantasy_draft_begin /
# _fantasy_draft_pick / _fantasy_draft_run_ai / _fantasy_draft_complete)
# ---------------------------------------------------------------------------

def _fd_module():
    try:
        _fd = importlib.import_module("fantasy_draft")
        return _fd
    except Exception:
        return None


def _get_manager(game, create=False):
    """Attach to the league-owned live FantasyDraftManager. Never raises."""
    _fd = _fd_module()
    if _fd is None:
        return None, "fantasy_draft module unavailable"
    gm = _resolve_gm(game)
    league = safe_call(lambda: gm.league, context="fantasy_draft/_get_manager") if gm is not None else None
    if league is None:
        return None, "no league loaded"
    mgr = _fd.get_fantasy_draft_manager(gm)
    # Empty-pool session (created before rosters populated / league_name
    # mismatch) is not resumable: drop it so create can rebuild the pool
    # instead of showing an empty draft forever.
    if mgr is not None and not getattr(mgr, "all_players", None) \
            and not getattr(mgr, "draft_started", False):
        try:
            league.fantasy_draft_manager = None
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        mgr = None
    if mgr is not None and _fd.fantasy_session_valid(mgr, league):
        try:
            mgr.gm_difficulty = str((getattr(gm, "startup_settings", None) or {}).get("gm_difficulty", getattr(mgr, "gm_difficulty", "Normal")) or "Normal")
            mgr.user_team = safe_call(lambda: gm.user_team, context="fantasy_draft/_get_manager")
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        if _is_client(game):
            fantasy_room.own_queue(gm, mgr)
            fantasy_room.catch_up(gm)
        return mgr, ""
    if mgr is not None:
        return None, ("The saved fantasy draft session is damaged and "
                      "can't be resumed. No new draft was started -- your "
                      "rosters are untouched.")
    if _is_client(game):
        fantasy_room.room_closed(gm)
    if not create:
        return None, "no live draft session"
    pending = bool(safe_call(lambda: getattr(gm, "pending_fantasy_draft",
                                        False), False, context="fantasy_draft/_get_manager"))
    if not pending:
        return None, ("No fantasy draft is pending. No new draft was "
                      "started -- your rosters are untouched.")
    # Pre-draft safety checkpoint BEFORE the pool collection wipes rosters.
    try:
        cpm = getattr(gm, "checkpoint_manager", None)
        if cpm is not None:
            cpm.checkpoint("Before Fantasy Draft")
    except Exception as e:
        print(f"Pre-draft checkpoint failed (non-fatal): {e}")
    nhl_teams = [t for t in
                 (safe_call(lambda: list(getattr(league, "teams", None)), [], context="fantasy_draft/_get_manager")
                  or [])
                 if safe_call(lambda: getattr(t, "league_name", ""), "", context="fantasy_draft/_get_manager")
                 == "National Hockey League"]
    if not nhl_teams:
        # league_name variant ("NHL") in some builds/saves: fall back to
        # every league team rather than an empty pool.
        nhl_teams = list(safe_call(
            lambda: list(getattr(league, "teams", None)), [],
            context="fantasy_draft/_get_manager") or [])
    all_players = _collect_players(nhl_teams, gm)
    if not nhl_teams or not all_players:
        return None, ("Fantasy draft pool is empty -- no NHL players "
                      "found. No draft was started -- your rosters are "
                      "untouched.")
    mgr = _fd.FantasyDraftManager(nhl_teams, all_players)
    mgr.gm_difficulty = str((getattr(gm, "startup_settings", None) or {}).get("gm_difficulty", "Normal") or "Normal")
    try:
        mgr.user_team = safe_call(lambda: gm.user_team, context="fantasy_draft/_get_manager")
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)
    try:
        league.fantasy_draft_manager = mgr
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)
    return mgr, ""


def _collect_players(nhl_teams, gm):
    """Every NHL/AHL/prospect player becomes draftable."""
    all_players = []
    _seen_ids = set()
    for team in nhl_teams or []:
        team_players = []
        for attr in ("roster", "ahl_roster", "prospects"):
            try:
                team_players.extend(list(getattr(team, attr, None) or []))
            except Exception:
                _logger.debug("suppressed exception", exc_info=True)
        for player in team_players:
            try:
                if hasattr(player, "full_name"):
                    _pid = getattr(player, "id", id(player))
                    if _pid in _seen_ids:
                        continue
                    _seen_ids.add(_pid)
                    player.former_team = getattr(team, "team_name", "")
                    all_players.append(player)
            except Exception:
                _logger.debug("suppressed exception", exc_info=True)
    if not all_players and gm is not None:
        try:
            league = getattr(gm, "league", None)
            if hasattr(league, "get_all_players"):
                league_players = league.get_all_players() or []
                for p in league_players:
                    try:
                        p.former_team = getattr(p, "team_name", "") or ""
                    except Exception:
                        _logger.debug("suppressed exception", exc_info=True)
                all_players = list(league_players)
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
    return all_players


def begin_fantasy_draft(game):
    """Clear every club's rosters and mark the draft started. Re-entry on
    a started draft never wipes rosters. Returns "" on success, else an
    error message."""
    from mp_routes import is_mp_client
    if is_mp_client(game):
        return "The host starts the fantasy draft."
    mgr, err = _get_manager(game, create=True)
    if mgr is None:
        return err or "draft unavailable"
    try:
        gm = _resolve_gm(game)
        if gm is not None and hasattr(gm, "_web_fantasy_completed"):
            gm._web_fantasy_completed = None  # fresh draft, clear old record
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)
    # Pre-draft queue homework transfers into the room.
    try:
        gm0 = _resolve_gm(game)
        pre = list(getattr(gm0, "fantasy_prequeue_ids", None) or [])
        if pre and not getattr(mgr, "user_queue", None):
            mgr.user_queue = [str(x) for x in pre]
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)
    if bool(getattr(mgr, "draft_started", False)):
        try:
            gm = _resolve_gm(game)
            if gm is not None and hasattr(gm, "pending_fantasy_draft"):
                gm.pending_fantasy_draft = True
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        if mgr.is_draft_complete():
            _complete_draft(game, mgr)
        return ""
    try:
        for team in getattr(mgr, "teams", None) or []:
            for attr in ("roster", "ahl_roster", "prospects"):
                try:
                    lst = getattr(team, attr, None)
                    if isinstance(lst, list):
                        lst.clear()
                    else:
                        setattr(team, attr, [])
                except Exception:
                    _logger.debug("suppressed exception", exc_info=True)
            try:
                players = getattr(team, "players", None)
                if isinstance(players, dict):
                    for _k, v in players.items():
                        if isinstance(v, list):
                            v.clear()
                elif isinstance(players, list):
                    players.clear()
            except Exception:
                _logger.debug("suppressed exception", exc_info=True)
        mgr.draft_started = True
    except Exception as e:
        return f"could not start draft: {e}"
    fantasy_room.sync_all(_resolve_gm(game), "Fantasy draft started")
    # Caleb 2026-12-29: do NOT auto-sim to the user's pick. Draft
    # pauses on pick #1; GM steps / sims to my pick / sims rest.
    if mgr.is_draft_complete():
        _complete_draft(game, mgr)
    return ""


def _run_ai(mgr, max_picks=4000, live_rounds=40):
    """Run AI picks until the user's next pick or draft completion."""
    n = 0
    while n < max_picks and not mgr.is_draft_complete():
        try:
            cur = mgr.get_current_pick()
        except Exception:
            break
        if cur is None:
            break
        if _same_team(getattr(cur, "team", None),
                      getattr(mgr, "user_team", None)) \
                or _other_human(mgr, getattr(cur, "team", None)):
            break  # always pause on a person's pick (no auto phase)
        try:
            ai_pick = mgr.make_ai_pick(cur.team)
        except Exception:
            break
        if ai_pick is None:
            break
        try:
            ok = mgr.make_pick(ai_pick)
        except Exception:
            break
        if not ok:
            break
        try:
            mgr.assign_drafted_player(cur.team, ai_pick)
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        n += 1


def _complete_draft(game, mgr):
    """Port of FantasyDraftView.complete_draft (non-Tk parts)."""
    gm = _resolve_gm(game)
    league = safe_call(lambda: gm.league, context="fantasy_draft/_complete_draft") if gm is not None else None
    try:
        if gm is not None and hasattr(gm, "pending_fantasy_draft"):
            gm.pending_fantasy_draft = False
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)
    try:
        from coach_season_meeting import on_fantasy_draft_complete
        on_fantasy_draft_complete(gm)
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)
    try:
        mgr.normalize_post_draft_rosters()
        mgr.enforce_salary_floor()
    except Exception as e:
        # Never silent: a swallowed failure here left every club
        # floor-blocked on day 1 with no clue why.
        print(f"[fantasy] post-draft normalize/floor failed: {e!r}")
    # Backstop: no club skates with letters after the draft.
    try:
        for t in (getattr(league, "teams", None) or []):
            for p in (getattr(t, "roster", None) or []):
                try:
                    p.captaincy = ""
                    p.captain_tenure_years = 0
                    p.alternate_tenure_years = 0
                except Exception:
                    _logger.debug("suppressed exception", exc_info=True)
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)
    try:
        if gm is not None:
            gm._fantasy_draft_captaincy_deferred = True
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)
    # Completion inbox message.
    try:
        from game_classes import EmailMessage
        from datetime import date as _date
        issues = []
        try:
            _fd = _fd_module()
            issues = _fd.audit_fantasy_draft(mgr, league) or []
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        audit_line = ""
        if issues:
            audit_line = ("\n\nLEAGUE AUDIT NOTE:\n"
                          + "\n".join(f"• {i}" for i in issues[:8])
                          + "\n")
        email = EmailMessage(
            sender="NHL Commissioner",
            sender_type="League",
            subject="🏆 Fantasy Draft Complete - Results Summary",
            content=(
                "Dear General Manager,\n\n"
                "The Fantasy Draft has been successfully completed!\n\n"
                "DRAFT RESULTS:\n"
                f"• Total players redistributed: "
                f"{len(getattr(mgr, 'all_players', None) or [])}\n"
                f"• Draft rounds completed: "
                f"{getattr(getattr(mgr, 'config', None), 'rounds', '?')}\n"
                f"• Your team's final roster has been updated\n"
                f"{audit_line}\n"
                "All players have been assigned to their new teams based on "
                "the draft results. You can now review your new roster and "
                "begin planning for the upcoming season.\n\n"
                "Thank you for participating in the Fantasy Draft!\n\n"
                "Best regards,\nNHL League Office"),
            date_sent=_date.today(),
            is_important=True,
            category="League",
            priority=3,
        )
        user_team = safe_call(lambda: gm.user_team, context="fantasy_draft/_complete_draft") if gm is not None else None
        inbox = safe_call(lambda: getattr(user_team, "inbox", None), context="fantasy_draft/_complete_draft")
        if inbox is not None:
            inbox.add_message(email)
    except Exception as e:
        print(f"Error adding completion message: {e}")
    # Draft recap (additive only): persist the full round-by-round recap
    # for the draft recap screen + inbox. Idempotent + guarded.
    try:
        from draft_recap import build_fantasy_draft_recap
        if league is not None:
            build_fantasy_draft_recap(league, mgr)
    except Exception as _e:
        print(f"Draft recap unavailable (non-fatal): {_e}")
    # Keep a completion record, then release the league-owned session.
    try:
        if gm is not None:
            gm._web_fantasy_completed = {
                "rounds": safe_call(lambda: int(
                    getattr(getattr(mgr, "config", None), "rounds", 0)
                    or 0), 0, context="fantasy_draft/_complete_draft"),
                "total_picks": safe_call(lambda: len(
                    getattr(mgr, "draft_picks", None) or []), 0, context="fantasy_draft/_complete_draft"),
            }
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)
    try:
        if (league is not None
                and getattr(league, "fantasy_draft_manager", None) is mgr):
            league.fantasy_draft_manager = None
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)


def advance_fantasy_draft(game, whole=False, step=False):
    """GM-controlled advance: step = one AI pick (watch it land),
    default = sim to user's next pick, whole = sim rest (user club
    auto-picks too). Nothing advances without the GM asking."""
    if _is_client(game):
        return HOST_RUNS_IT
    mgr, err = _get_manager(game, create=False)
    if mgr is None:
        return err or "no live draft session"
    before = getattr(mgr, "current_pick", 0)
    err = _advance(game, mgr, whole, step)
    fantasy_room.share_picks(_resolve_gm(game), mgr, before)
    return err


def _advance(game, mgr, whole, step):
    if not getattr(mgr, "all_players", None):
        return "Fantasy draft pool is empty -- no picks can be made."
    if step:
        cur = mgr.get_current_pick()
        if cur is None or mgr.is_draft_complete():
            return "the draft is already complete"
        if _same_team(cur.team, getattr(mgr, "user_team", None)):
            return "your pick -- draft a player, or Auto-pick"
        if _other_human(mgr, cur.team):
            return (f"{cur.team.team_name} is run by another player -- "
                    "enter their pick, or Auto-pick")
        pick = mgr.make_ai_pick(cur.team)
        if pick is None or not mgr.make_pick(pick):
            return "pick failed"
        try: mgr.assign_drafted_player(cur.team, pick)
        except Exception: _logger.debug("suppressed exception", exc_info=True)
    elif whole:
        n = 0
        while not mgr.is_draft_complete() and n < 4000:
            cur = mgr.get_current_pick()
            if cur is None or _other_human(mgr, cur.team):
                break
            try:
                pick = mgr.make_ai_pick(cur.team)
            except Exception:
                break
            if pick is None or not mgr.make_pick(pick):
                break
            try:
                mgr.assign_drafted_player(cur.team, pick)
            except Exception:
                _logger.debug("suppressed exception", exc_info=True)
            n += 1
    else:
        _run_ai(mgr)
    if mgr.is_draft_complete():
        _complete_draft(game, mgr)
    return ""


def make_fantasy_pick(game, player_id, clock_ran_out=False):
    """Human pick, then PAUSE on the next pick (no auto-sim).
    Returns "" on success, else an error message."""
    mgr, err = _get_manager(game, create=False)
    if mgr is None:
        return err or "no live draft session"
    gm = _resolve_gm(game)
    if _is_client(game):
        return fantasy_room.send_pick(gm, player_id)
    team = getattr(mgr.get_current_pick(), "team", None)
    if not clock_ran_out and _friend_online(game, mgr, team):
        return f"{team.team_name} pick on their own computer."
    before = getattr(mgr, "current_pick", 0)
    err = _make_pick(game, mgr, player_id)
    fantasy_room.share_picks(gm, mgr, before)
    return err


def _make_pick(game, mgr, player_id):
    try:
        cur = mgr.get_current_pick()
    except Exception:
        return "could not read draft state"
    if cur is None or mgr.is_draft_complete():
        return "the draft is already complete"
    user_team = getattr(mgr, "user_team", None)
    if user_team is None:
        try:
            user_team = _user_team(game)
            mgr.user_team = user_team
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
    if not _same_team(getattr(cur, "team", None), user_team) \
            and not _other_human(mgr, getattr(cur, "team", None)):
        tn = safe_call(lambda: getattr(cur.team, "team_name", "?"), "?", context="fantasy_draft/make_fantasy_pick")
        return f"not your turn -- {tn} is on the clock"
    player = None
    try:
        for p in mgr.get_available_players():
            pid = safe_call(lambda: getattr(p, "id", id(p)), context="fantasy_draft/make_fantasy_pick")
            if str(pid) == str(player_id):
                player = p
                break
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)
    if player is None:
        return "that player is not available"
    # Same hard cap/quota legality the AI pool filter enforces --
    # user picks used to ignore both entirely.
    try:
        legal, why = mgr.pick_legality(cur.team, player)
    except Exception:
        legal, why = True, ""
    if not legal:
        return why
    try:
        ok = mgr.make_pick(player, enforce_legality=True)
    except Exception:
        return "pick failed"
    if not ok:
        return "pick failed"
    try:
        mgr.assign_drafted_player(cur.team, player)
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)
    if mgr.is_draft_complete():
        _complete_draft(game, mgr)
    return ""



def draft_settings(game, mgr=None):
    """Draft-room settings (timer/live rounds) live on the manager,
    NOT game startup. Assistant GM etc. are always-on necessities.
    Only GM difficulty comes from startup."""
    if mgr is None:
        mgr, _ = _get_manager(game, create=False)
    gm = _resolve_gm(game)
    st = getattr(gm, "startup_settings", None) or {}
    return {"live_rounds": int(getattr(mgr, "room_live_rounds", 23) or 23),
            "timer_seconds": int(getattr(mgr, "room_timer_seconds", 0) or 0),
            "assistant": True,
            "gm_difficulty": str(st.get("gm_difficulty", getattr(mgr, "gm_difficulty", "Normal")) or "Normal")}


def set_room_setting(game, key, value):
    if _is_client(game):
        return HOST_RUNS_IT
    mgr, err = _get_manager(game, create=False)
    if mgr is None:
        return err or "no live draft session"
    if key == "live_rounds":
        mgr.room_live_rounds = int(value)
    elif key == "timer_seconds":
        mgr.room_timer_seconds = int(value)
    else:
        return "unknown draft-room setting"
    return ""


def set_projected_team(game, team_name):
    mgr, _ = _get_manager(game, create=False)
    if mgr is not None:
        mgr.proj_team_name = str(team_name or "")
    return ""


def queue_action(game, action, player_id):
    mgr, _ = _get_manager(game, create=False)
    if mgr is None:
        # Pending draft: the queue lives on the GM until Begin, then
        # transfers into the manager (see begin_fantasy_draft), so
        # pre-draft homework survives into the room.
        gm = _resolve_gm(game)
        if gm is None or not getattr(gm, "pending_fantasy_draft", False):
            return "No active draft."
        q = list(getattr(gm, "fantasy_prequeue_ids", None) or [])
        pid = str(player_id)
        if action == "add":
            if pid not in q:
                q.append(pid)
        elif action == "remove":
            q = [x for x in q if x != pid]
        elif action in ("up", "down") and pid in q:
            i = q.index(pid)
            j = i - 1 if action == "up" else i + 1
            if 0 <= j < len(q):
                q[i], q[j] = q[j], q[i]
        else:
            return "Unknown queue action."
        gm.fantasy_prequeue_ids = q
        return None
    fn = {"add": mgr.queue_add, "remove": mgr.queue_remove}.get(action)
    if fn is not None:
        fn(player_id); return None
    if action == "up": mgr.queue_move(player_id, -1); return None
    if action == "down": mgr.queue_move(player_id, 1); return None
    return "Unknown queue action."


def auto_pick_user(game, clock_ran_out=False):
    """Tool auto-pick: top queued available, else Assistant GM #1."""
    mgr, _ = _get_manager(game, create=False)
    if mgr is None:
        return "No active draft."
    cur = mgr.get_current_pick()
    if cur is None:
        return "Not your pick."
    other = _other_human(mgr, cur.team)
    if not other and not _same_team(cur.team,
                                    getattr(mgr, "user_team", None)):
        return "Not your pick."
    # Top queued LEGAL player (a queued target can become cap/quota
    # illegal as the roster fills; auto-pick must not stall on him).
    # The queue is the host's own; never spend it on a friend's club.
    for qp in ([] if other else mgr.queue_players()):
        try:
            legal, _why = mgr.pick_legality(cur.team, qp)
        except Exception:
            legal = True
        if legal:
            return make_fantasy_pick(game, str(getattr(qp, "id", "")),
                                     clock_ran_out)
    team = (cur.team if other else
            getattr(mgr, "user_team", None) or _user_team(game))
    recs = mgr.assistant_recommendations(team, 1) if team else []
    if not recs:
        return "No recommendation available."
    return make_fantasy_pick(game, str(getattr(recs[0][1], "id", "")),
                             clock_ran_out)



def undo_last_user_pick(game):
    """Tool undo: rewind to just before user's last pick. Bounded +
    deterministic on the manager (undo_last_user_pick): AI picks
    rewound are re-taken identically on redo, max UNDO_LIMIT such
    undos per draft, free before any AI pick lands."""
    if _is_client(game):
        return HOST_RUNS_IT
    mgr, _ = _get_manager(game, create=False)
    if mgr is None: return "No active draft."
    if getattr(mgr, "user_team", None) is None:
        mgr.user_team = _user_team(game)
    # A friend's pick is theirs: it is never rewound with yours.
    for pk in reversed(mgr.draft_picks[:mgr.current_pick]):
        if _same_team(pk.team, mgr.user_team):
            break
        if _other_human(mgr, pk.team):
            return f"{pk.team.team_name} have picked since, so it stands."
    err = mgr.undo_last_user_pick()
    if not err:
        fantasy_room.rewound(_resolve_gm(game), mgr)
    return err


def trade_pick_swap(game, target_overall):
    """Tool pick trade (simple swap): swap user's next upcoming pick
    slot with target upcoming slot; AI accepts within pick-value
    tolerance (earlier pick worth more, curve 1000/overall^0.7)."""
    if _is_client(game):
        return HOST_RUNS_IT
    mgr, _ = _get_manager(game, create=False)
    if mgr is None: return "No active draft."
    picks = mgr.draft_picks or []
    # Never trade the pick on the clock: swapping it stalls the AI
    # chain (no run triggered) and steals the turn mid-decision.
    mine = next((pk for pk in picks[mgr.current_pick + 1:]
                 if _same_team(pk.team, mgr.user_team) and not pk.player), None)
    target = next((pk for pk in picks[mgr.current_pick + 1:]
                   if pk.overall_pick == int(target_overall) and not pk.player
                   and not _same_team(pk.team, mgr.user_team)), None)
    if mine is None or target is None: return "Pick not available to trade."
    val = lambda o: 1000.0 / (o ** 0.7)
    # Adjacent picks are always within 3% late on, so without a limit one
    # could climb the board a slot at a time for free.
    limit = int(getattr(mgr, "PICK_SWAP_LIMIT", 3))
    used = int(getattr(mgr, "pick_swaps", 0) or 0)
    if used >= limit:
        return f"Pick swap limit reached ({limit} per draft)."
    from game_classes import is_human_managed
    if is_human_managed(target.team):
        return (f"{target.team.team_name} is run by another player: "
                "only they can agree to a swap.")
    # AI accepts only near-even value (3%): 15% allowed repeated climb arbitrage
    if val(mine.overall_pick) < 0.97 * val(target.overall_pick):
        return f"{target.team.team_name} rejects: pick value too far apart."
    mine.team, target.team = target.team, mine.team
    mgr.pick_swaps = used + 1
    fantasy_room.rewound(_resolve_gm(game), mgr)
    return ""


def _pot_grade(pl, team=None):
    """Age-capped perceived POT grade for the perceiving club (never
    raw dealt grade: old saves dealt A+ to scaled-down veterans)."""
    try:
        from scouting_profiles import perceived_potential_grade
        return perceived_potential_grade(pl, team=team) or str(
            getattr(pl, "potential_grade", "") or "")
    except Exception:
        return str(getattr(pl, "potential_grade", "") or "")


def _pending_pool(game):
    """[(team_name, player)] every NHL roster/AHL/prospect player --
    the pool Begin will redistribute, read without creating the
    manager (no checkpoint, no roster wipe, no side effects)."""
    gm = _resolve_gm(game)
    league = getattr(gm, "league", None) if gm else None
    out, seen = [], set()
    for team in getattr(league, "teams", None) or []:
        if str(getattr(team, "league_name", "") or "") not in (
                "", "National Hockey League"):
            continue
        for attr in ("roster", "ahl_roster", "prospects"):
            for pl in getattr(team, attr, None) or []:
                pid = getattr(pl, "id", id(pl))
                if pid in seen or not hasattr(pl, "full_name"):
                    continue
                seen.add(pid)
                out.append((getattr(team, "team_name", ""), pl))
    return out


def _subset(d, keys):
    return {k: d[k] for k in keys}


def _pd_dict(pl, former_team="", season_year=0, salary_override=None,
             team=None):
    """Pool/roster row dict. `overall` is the perceiving club's
    belief centre (sort/filter key only); `ovr_text` is the fogged
    display range. Neither is the sealed true overall."""
    ci = contract_info(pl, season_year, salary_override)
    return {"id": str(getattr(pl, "id", id(pl))),
            "name": getattr(pl, "full_name", "?"),
            "position": _clean_pos(pl),
            "age": int(getattr(pl, "age", 0) or 0),
            "overall": _player_ovr(pl, team),
            "ovr_text": _ovr_text(pl, team),
            "potential_grade": _pot_grade(pl, team),
            "salary": ci["salary"],
            "contract": ci["summary"], "contract_short": ci["short"],
            "contract_years": ci["years"],
            "former_team": former_team
            or getattr(pl, "former_team", "") or "",
            "height": getattr(pl, "height", "") or "",
            "weight": getattr(pl, "weight", "") or "",
            "shoots": getattr(pl, "shoots", "") or getattr(pl, "handedness", "") or "",
            **identity_info(pl)}


def _quotas40():
    """40-round quotas from the manager's one source (was hardcoded
    26/14/4 = 44 in the pending preview)."""
    try:
        from fantasy_draft import quotas_for_rounds
        return quotas_for_rounds(40)
    except Exception:
        return {"F": 23, "D": 13, "G": 4}


def pending_status(game):
    """Status-shaped dict for the pending (not begun) draft so the
    room tabs surface before Begin: pool preview, pre-queue,
    assistant scarcity picks, projected current roster, compare.
    Honest labels: nothing here is drafted yet."""
    gm = _resolve_gm(game)
    pool = _pending_pool(game)
    by_id = {str(getattr(pl, "id", id(pl))): (t, pl) for t, pl in pool}
    team = _user_team(game)
    ranked = sorted(pool, key=lambda tp: -_player_ovr(tp[1], team))
    _sy = season_year_of(game)
    # PD-05: full pool, not top-250 -- search/filters see everyone;
    # the Available tab caps rendered rows and reports the count.
    available = [_pd_dict(pl, t, _sy, team=team) for t, pl in ranked]
    pre = [str(x) for x in
           (getattr(gm, "fantasy_prequeue_ids", None) or [])]
    queue = [_pd_dict(by_id[i][1], by_id[i][0], _sy, team=team)
             for i in pre if i in by_id]
    # Assistant: best available per scarce group, with a why.
    assistant = []
    for label, positions in (("Best player in pool", None),
                             ("Top centre", ("C",)),
                             ("Top defenceman", ("LD", "RD")),
                             ("Top goalie", ("G",)),
                             ("Best young upside", None)):
        cands = [(t, pl) for t, pl in ranked
                 if positions is None
                 or _clean_pos(pl) in positions]
        if label == "Best young upside":
            cands = [(t, pl) for t, pl in cands
                     if int(getattr(pl, "age", 99) or 99) <= 23]
        seen_ids = {a["id"] for a in assistant}
        pick = next(((t, pl) for t, pl in cands
                     if str(getattr(pl, "id", id(pl))) not in seen_ids),
                    None)
        if pick:
            d = _pd_dict(pick[1], pick[0], _sy, team=team)
            d["why"] = label + " — queue him before Begin"
            d["score"] = float(d["overall"])
            assistant.append(d)
    # Projected: your CURRENT roster in lines (what you would lose /
    # try to win back), quotas for the 40-round draft.
    roster = list(getattr(team, "roster", None) or []) if team else []
    def _grp(pl):
        pos = _clean_pos(pl)
        return "G" if pos == "G" else "D" if pos in ("LD", "RD") else "F"
    counts = {"F": 0, "D": 0, "G": 0}
    for pl in roster:
        counts[_grp(pl)] += 1
    fwds = sorted((p for p in roster if _grp(p) == "F"),
                  key=lambda p: -_player_ovr(p, team))
    defs = sorted((p for p in roster if _grp(p) == "D"),
                  key=lambda p: -_player_ovr(p, team))
    goalies = sorted((p for p in roster if _grp(p) == "G"),
                     key=lambda p: -_player_ovr(p, team))
    lines = {}
    for i in range(4):
        lines[f"F{i + 1}"] = [_pd_dict(p, season_year=_sy, team=team) for p in fwds[i * 3:i * 3 + 3]]
    for i in range(3):
        lines[f"D{i + 1}"] = [_pd_dict(p, season_year=_sy, team=team) for p in defs[i * 2:i * 2 + 2]]
    lines["G"] = [_pd_dict(p, season_year=_sy, team=team) for p in goalies[:2]]
    lines["PP1"] = [_pd_dict(p, season_year=_sy, team=team) for p in (fwds[:3] + defs[:2])]
    lines["PP2"] = [_pd_dict(p, season_year=_sy, team=team) for p in (fwds[3:6] + defs[2:4])]
    lines["PK1"] = [_pd_dict(p, season_year=_sy, team=team) for p in (fwds[6:8] + defs[:2])]
    lines["PK2"] = [_pd_dict(p, season_year=_sy, team=team) for p in (fwds[8:10] + defs[2:4])]
    committed = sum(_pd_dict(p)["salary"] for p in roster)
    projected = {
        "team": getattr(team, "team_name", "?") if team else "?",
        "counts": counts, "quotas": _quotas40(),
        "committed": committed,
        "cap": int(getattr(team, "salary_cap", 0) or 104_000_000),
        "floor_payroll": committed, "floor": 0,
        "picks": 0, "lines": lines,
        "extras": [_pd_dict(p, season_year=_sy, team=team) for p in fwds[12:] + defs[6:]],
        "roster": [_pd_dict(p, season_year=_sy, team=team) for p in roster],
    }
    _league = getattr(gm, "league", None)
    _clubs = [str(getattr(t, "team_name", "") or "")
              for t in (getattr(_league, "teams", None) or [])
              if str(getattr(t, "league_name", "") or "") in
              ("", "National Hockey League")]
    return {"active": False, "pending": True, "started": False,
            "picks_made": 0, "total_picks": 40 * max(1, len(_clubs)),
            "clubs": [c for c in _clubs if c],
            "needs": {"counts": {"F": 0, "D": 0, "G": 0},
                      "quotas": _quotas40(),
                      "committed": 0,
                      "cap": projected["cap"]},
            "available": available, "available_count": len(pool),
            "queue": queue, "assistant": assistant,
            "projected": projected,
            "roster_teams": [projected["team"]],
            "user_team": projected["team"],
            "my_picks": [], "recent_picks": [],
            "draft_order": [], "upcoming": []}


def get_fantasy_status(game):
    """Status dict mirroring the web _fantasy_status. Never raises."""
    try:
        gm = _resolve_gm(game)
        pending = bool(safe_call(lambda: getattr(gm, "pending_fantasy_draft",
                                            False), False, context="fantasy_draft/get_fantasy_status"))
        mgr, _err = _get_manager(game, create=False)
        if mgr is None:
            done_info = safe_call(lambda: getattr(
                gm, "_web_fantasy_completed", None), context="fantasy_draft/get_fantasy_status")
            if done_info:
                return {"active": False, "pending": False,
                        "started": False, "completed": True,
                        "rounds": done_info.get("rounds", 0),
                        "total_picks": done_info.get("total_picks", 0)}
            return {"active": False, "pending": pending, "started": False}
        try:
            cur = mgr.get_current_pick()
        except Exception:
            cur = None
        complete = bool(safe_call(lambda: mgr.is_draft_complete(), False, context="fantasy_draft/get_fantasy_status"))
        user_team = getattr(mgr, "user_team", None) or _user_team(game)
        uname = safe_call(lambda: getattr(user_team, "team_name", ""), "", context="fantasy_draft/get_fantasy_status")
        status = {
            "active": True,
            "pending": pending,
            "started": bool(getattr(mgr, "draft_started", False)),
            "complete": complete,
            "completed": False,
            "rounds": safe_call(lambda: int(getattr(
                getattr(mgr, "config", None), "rounds", 0) or 0), 0, context="fantasy_draft/get_fantasy_status"),
            "total_picks": safe_call(lambda: len(
                getattr(mgr, "draft_picks", None) or []), 0, context="fantasy_draft/get_fantasy_status"),
            "picks_made": safe_call(lambda: int(
                getattr(mgr, "current_pick", 0) or 0), 0, context="fantasy_draft/get_fantasy_status"),
            "user_team": uname,
            "undo_count": int(getattr(mgr, "undo_count", 0) or 0),
            "undo_limit": int(getattr(mgr, "UNDO_LIMIT", 3) or 3),
        }
        if cur is not None and not complete:
            cteam = getattr(cur, "team", None)
            cname = safe_call(lambda: getattr(cteam, "team_name", "?"), "?", context="fantasy_draft/get_fantasy_status")
            status["current"] = {
                "overall": safe_call(lambda: int(
                    getattr(cur, "overall_pick", 0) or 0), 0, context="fantasy_draft/get_fantasy_status"),
                "round": safe_call(lambda: int(
                    getattr(cur, "round_num", 0) or 0), 0, context="fantasy_draft/get_fantasy_status"),
                "team": cname,
                # A person picks here: the user, or (in multiplayer) the
                # host entering a friend's choice.
                "is_user_pick": (_same_team(cteam, user_team)
                                 or _other_human(mgr, cteam)),
                "for_friend": _other_human(mgr, cteam),
                "friend_picking": _friend_online(game, mgr, cteam),
            }
            now = status["current"]
            if _is_client(game):
                clock = (fantasy_room.my_clock(gm)
                         if _same_team(cteam, user_team) else None)
                now["is_user_pick"] = bool(clock and not clock["answered"])
                now["for_friend"] = now["friend_picking"] = False
                now["my_club"] = _same_team(cteam, user_team)
            elif now["friend_picking"]:
                now["is_user_pick"] = False
        try:
            status["draft_order"] = [
                safe_call(lambda t=t: getattr(t, "team_name", "?"), "?", context="fantasy_draft/get_fantasy_status")
                for t in (getattr(mgr, "draft_order", None) or [])]
        except Exception:
            status["draft_order"] = []
        # Available players: FULL pool by overall (PD-05 -- was
        # scored[:250], so search/filters never saw anyone below
        # the top 250; the tab caps rendered rows + counts matches).
        try:
            avail = mgr.get_available_players() or []
            _sy = season_year_of(game)
            scored = sorted(avail, key=lambda p: -_player_ovr(p, user_team))
            players = []
            for p in scored:
                d = _pd_dict(p, season_year=_sy, team=user_team)
                d["height"] = getattr(p, "height", "") or ""
                d["weight"] = getattr(p, "weight", "") or ""
                players.append(d)
            status["available"] = players
            status["available_count"] = len(avail)
        except Exception:
            status["available"] = []
            status["available_count"] = 0
        # Recent picks (last 12) for the draft board ticker.
        try:
            picks = getattr(mgr, "draft_picks", None) or []
            done = [pk for pk in picks
                    if safe_call(lambda: getattr(pk, "player", None), context="fantasy_draft/get_fantasy_status") is not None]
            recent = []
            for pk in done[-12:]:
                pl = pk.player
                recent.append({
                    "overall": safe_call(lambda: int(
                        getattr(pk, "overall_pick", 0) or 0), 0, context="fantasy_draft/get_fantasy_status"),
                    "team": safe_call(lambda: getattr(
                        getattr(pk, "team", None), "team_name", "?"), "?", context="fantasy_draft/get_fantasy_status"),
                    "player": safe_call(lambda: getattr(pl, "full_name", "?"),
                                    "?", context="fantasy_draft/get_fantasy_status"),
                    "ovr": _player_ovr(pl, user_team),
                    "ovr_text": _ovr_text(pl, user_team),
                })
            status["recent_picks"] = recent
            # User team's haul so far.
            status["my_picks"] = [{
                "overall": safe_call(lambda: int(
                    getattr(pk, "overall_pick", 0) or 0), 0, context="fantasy_draft/get_fantasy_status"),
                "player": safe_call(lambda: getattr(pk.player, "full_name",
                                                "?"), "?", context="fantasy_draft/get_fantasy_status"),
                "ovr": _player_ovr(pk.player, user_team),
                "ovr_text": _ovr_text(pk.player, user_team),
                "id": str(getattr(pk.player, "id", id(pk.player))),
                "position": _clean_pos(pk.player),
                "age": int(getattr(pk.player, "age", 0) or 0),
                "potential_grade": _pot_grade(pk.player, user_team),
                "salary": int(mgr._aav(pk.player)) if hasattr(mgr, "_aav") else 0,
                **_subset(_pd_dict(pk.player, season_year=season_year_of(game),
                                   team=user_team),
                          ("contract", "contract_short", "archetype",
                           "personality", "ambition")),
            } for pk in done
                if safe_call(lambda: getattr(
                    getattr(pk, "team", None), "team_name", ""), "", context="fantasy_draft/get_fantasy_status") == uname]
        except Exception:
            status["recent_picks"] = []
            status["my_picks"] = []

        # NHL14-tool parity: queue, Assistant GM, full board, needs/cap.
        try:
            def _pd(pl):
                return _pd_dict(
                    pl, season_year=season_year_of(game), team=user_team,
                    salary_override=(int(mgr._aav(pl))
                                     if hasattr(mgr, "_aav") else None))
            status["queue"] = [_pd(pl) for pl in mgr.queue_players()]
            status["settings"] = draft_settings(game)
            status["assistant"] = [
                {**_pd(pl), "score": round(float(sc), 1), "why": why}
                for sc, pl, why in mgr.assistant_recommendations(user_team, 5)] if (user_team and True) else []
            picks_all = getattr(mgr, "draft_picks", None) or []
            status["upcoming"] = [{
                "overall": int(getattr(pk, "overall_pick", 0) or 0),
                "round": int(getattr(pk, "round_num", 0) or 0),
                "team": getattr(getattr(pk, "team", None), "team_name", "?"),
                "is_user": _same_team(pk.team, user_team),
            } for pk in picks_all[mgr.current_pick:mgr.current_pick+64]]
            status["board_cells"] = [{
                "overall": int(getattr(pk, "overall_pick", 0) or 0),
                "round": int(getattr(pk, "round_num", 0) or 0),
                "team": getattr(getattr(pk, "team", None), "team_name", "?"),
                "player": getattr(pk.player, "full_name", "?") if getattr(pk, "player", None) else "",
                "position": _clean_pos(pk.player) if getattr(pk, "player", None) else "",
                "ovr": _player_ovr(pk.player, user_team) if getattr(pk, "player", None) else 0,
                "ovr_text": _ovr_text(pk.player, user_team) if getattr(pk, "player", None) else "",
                "is_user": _same_team(pk.team, user_team),
                "is_current": int(getattr(pk, "overall_pick", 0) or 0) == mgr.current_pick + 1,
            } for pk in picks_all]
            status["board"] = [{
                "overall": int(getattr(pk, "overall_pick", 0) or 0),
                "round": int(getattr(pk, "round_num", 0) or 0),
                "team": getattr(getattr(pk, "team", None), "team_name", "?"),
                "player": getattr(pk.player, "full_name", "?") if getattr(pk, "player", None) else "",
                "ovr": _player_ovr(pk.player, user_team) if getattr(pk, "player", None) else 0,
                "ovr_text": _ovr_text(pk.player, user_team) if getattr(pk, "player", None) else "",
            } for pk in picks_all if getattr(pk, "player", None) is not None]
            mine_pl = [pk.player for pk in picks_all
                       if getattr(pk, "player", None) is not None
                       and getattr(getattr(pk, "team", None), "team_name", "") == uname]
            counts = {"F": 0, "D": 0, "G": 0}
            for pl in mine_pl:
                counts[mgr._pos_group(pl)] += 1
            def _proj(team):
                pr=mgr.projected_lines(team)
                return {"team":pr["team"],"counts":pr["counts"],"quotas":pr["quotas"],
                        "committed":int(pr["committed"]),"cap":int(pr["cap"]),
                        "floor_payroll":int(pr["floor_payroll"]),"floor":pr["floor"],
                        "picks":pr["picks"],
                        "lines":{k:[_pd(pl) if pl else None for pl in v] for k,v in pr["lines"].items()},
                        "extras":[_pd(pl) for pl in pr["extras"]],
                        "roster":[_pd(pl) for pl in pr["roster"]]}
            _teams=list(getattr(mgr,"teams",[]) or [])
            status["roster_teams"]=[getattr(t,"team_name","?") for t in _teams]
            _sel=getattr(mgr,"proj_team_name",None) or uname
            _sel_team=next((t for t in _teams if getattr(t,"team_name","")==_sel), user_team)
            status["projected"]=_proj(_sel_team) if _sel_team else {}
            status["rosters"]=[status["projected"]] if status["projected"] else []
            status["needs"] = {"counts": counts, "quotas": mgr._quotas(),
                               "committed": int(sum(mgr._aav(pl) for pl in mine_pl)),
                               "cap": int(getattr(user_team, "salary_cap", 0) or 104_000_000)}
        except Exception:
            status["queue"] = []; status["settings"] = draft_settings(game)
            status["assistant"] = []
            status["board"] = []; status["needs"] = {}; status["rosters"] = []; status["projected"] = {}; status["roster_teams"] = []
        return status
    except Exception:
        return {"active": False, "pending": False}


# ---------------------------------------------------------------------------
# screen
# ---------------------------------------------------------------------------

_POS_PILLS = [("", "All"), ("C", "C"), ("LW", "LW"), ("RW", "RW"),
              ("LD", "LD"), ("RD", "RD"), ("G", "G")]

_ATTR_GROUPS = [
    ("Technical", [("Shooting", "shooting"), ("Passing", "passing"),
                   ("Puck Handling", "puck_handling"),
                   ("Off. Awareness", "offensive_awareness"),
                   ("Def. Awareness", "defensive_awareness"),
                   ("Faceoffs", "faceoffs")]),
    ("Mental", [("Vision", "vision"), ("Hockey IQ", "hockey_iq"),
                ("Anticipation", "anticipation"),
                ("Decisions", "decision_making"),
                ("Composure", "composure"), ("Teamwork", "teamwork")]),
    ("Physical", [("Skating", "skating"), ("Speed", "speed"),
                  ("Strength", "strength"), ("Checking", "checking"),
                  ("Stamina", "stamina"), ("Aggression", "aggressiveness")]),
]
_GOALIE_ATTRS = [
    ("Goaltending", [("Goaltending", "goaltending"),
                     ("Positioning", "positioning"),
                     ("Reflexes", "reflexes"), ("Glove", "glove_hand"),
                     ("Rebound Ctrl", "rebound_control"),
                     ("Breakaway", "breakaway_skill")]),
    ("Mental", [("Anticipation", "anticipation"), ("Vision", "vision"),
                ("Focus", "focus"), ("Composure", "composure")]),
    ("Physical", [("Skating", "skating"), ("Agility", "agility"),
                  ("Balance", "balance"), ("Stamina", "stamina")]),
]


def player_card_data(game, player_id):
    """Fog-safe draft player card: scout-belief attributes via
    displayed_attribute, potential GRADE only (never exact potential),
    season stats, contract. Returns dict or None."""
    mgr, _ = _get_manager(game, create=False)
    pool = (getattr(mgr, "all_players", None) or []) if mgr else []
    _former = ""
    if not pool:
        # Pending draft: card/compare read the league pool directly.
        _pairs = _pending_pool(game)
        pool = [pl for _t, pl in _pairs]
        _former = next((t for t, pl in _pairs
                        if str(getattr(pl, "id", id(pl)))
                        == str(player_id)), "")
    pl = next((x for x in pool
               if str(getattr(x, "id", id(x))) == str(player_id)), None)
    if pl is None:
        return None
    user_team = (getattr(mgr, "user_team", None) if mgr else None) \
        or _user_team(game)
    goalie = _clean_pos(pl) == "G"
    try:
        from scouting_profiles import displayed_attribute as _dattr
    except Exception:
        _dattr = lambda p, f, _t: getattr(p, f, 50)
    groups = []
    for gname, attrs in (_GOALIE_ATTRS if goalie else _ATTR_GROUPS):
        rows = []
        for label, field in attrs:
            try:
                v = _dattr(pl, field, user_team)
                v = int(round(float(v) * 100)) if 0 < float(v) <= 1.5 else int(round(float(v)))
            except Exception:
                continue
            rows.append((label, max(0, min(100, v))))
        if rows:
            groups.append((gname, rows))
    st = getattr(pl, "stats", None)
    stats_label = "This season"
    if not (getattr(st, "games_played", 0) or 0):
        prior = getattr(pl, "prior_season_stats", None)
        if prior is not None and (getattr(prior, "games_played", 0) or 0):
            st = prior
            stats_label = "Last season"
    def _s(attr, default=0):
        return getattr(st, attr, default) if st is not None else default
    if goalie:
        stats = [("GP", _s("games_played")), ("W", _s("wins")),
                 ("SV%", f"{float(_s('save_percentage', 0) or 0):.3f}"),
                 ("GAA", f"{float(_s('goals_against_avg', 0) or 0):.2f}")]
    else:
        g, a = int(_s("goals") or 0), int(_s("assists") or 0)
        stats = [("GP", _s("games_played")), ("G", g), ("A", a),
                 ("PTS", g + a)]
    _ci = contract_info(
        pl, season_year_of(game),
        int(mgr._aav(pl)) if mgr is not None and hasattr(mgr, "_aav")
        else None)
    return {
        "id": str(getattr(pl, "id", id(pl))),
        "name": getattr(pl, "full_name", "?"),
        "position": _clean_pos(pl), "age": int(getattr(pl, "age", 0) or 0),
        "overall": _player_ovr(pl, user_team),
        "ovr_text": _ovr_text(pl, user_team),
        "potential_grade": _pot_grade(pl, user_team) or "—",
        "salary": _ci["salary"],
        "contract": _ci["summary"], "contract_short": _ci["short"],
        "contract_years": _ci["years"],
        **identity_info(pl),
        "former_team": getattr(pl, "former_team", "") or _former,
        "height": getattr(pl, "height", "") or "",
        "weight": getattr(pl, "weight", "") or "",
        "shoots": getattr(pl, "shoots", "") or getattr(pl, "handedness", "") or "",
        "stats": stats, "stats_label": stats_label, "groups": groups,
        "attrs": {label: v for _g, rows in groups for label, v in rows},
    }



def _compact_btn(b):
    b.setStyleSheet("QPushButton{padding:2px 9px;font-size:11.5px;}")
    return b


# Board density (film: cards cramped/overlapping at the top of the
# room, available rows dense). One round = 4 rows of 8 cards; the
# wrap height is derived from the card height so the grid can never
# be squeezed into less room than the cards need (the old fixed
# 228px wrap held 4x52px cards + header = ~260px of content, so Qt
# compressed/overlapped the text lines).
BOARD_CARD_H = 60
BOARD_GRID_SPACING = 6
BOARD_HEADER_H = 34
BOARD_WRAP_H = (BOARD_HEADER_H + 4 * BOARD_CARD_H
                + 3 * BOARD_GRID_SPACING + 20)
AVAIL_ROW_H = 68
AVAIL_ROW_SPACING = 6


class _ElideLabel(QLabel):
    """Single-line label that elides with … to its actual width
    instead of clipping/overlapping neighbours (plain QLabel with
    an Ignored size policy just cuts text off mid-glyph)."""

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._full = str(text or "")
        self.setWordWrap(False)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        if self._full:
            self.setToolTip(self._full)
        self._apply()

    def set_full_text(self, text):
        self._full = str(text or "")
        self.setToolTip(self._full)
        self._apply()

    def full_text(self):
        return self._full

    def _apply(self):
        w = self.width()
        if w <= 0:
            super().setText(self._full)
            return
        super().setText(self.fontMetrics().elidedText(
            self._full, Qt.ElideMiddle, max(0, w - 2)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply()


class _PaceScheduler:
    """Deadline-grid scheduling for AI auto-advance.

    Picks land on an exact interval grid (5.0s default): the next
    deadline is previous deadline + interval, anchored BEFORE the
    pick/refresh work runs, so advance + render time is subtracted
    from the wait instead of added to it (the old code restarted a
    fresh 5s QTimer at the end of refresh(), so every pick drifted
    by the full refresh duration). Pause freezes the remaining
    time exactly; resume re-arms with that remainder, not a fresh
    interval. Pure arithmetic on a monotonic clock -- unit-tested
    with fake times.
    """

    def __init__(self):
        self.interval = 0.0        # seconds per pick (0 = manual)
        self.deadline = None       # monotonic time of next pick
        self.remaining = None      # frozen remainder while paused

    def arm(self, now, interval):
        """Ensure a deadline exists for `interval`; return seconds
        to wait from `now`. Re-arming with the same interval (every
        refresh does this) never moves the deadline. Changing the
        interval restarts the wait at the new pace from `now`.
        A paused remainder is consumed exactly."""
        interval = float(interval or 0)
        if interval <= 0:
            self.clear()
            return None
        if self.deadline is not None and interval == self.interval:
            return max(0.0, self.deadline - now)
        if (self.remaining is not None and self.interval
                and interval != self.interval):
            # Pace changed while paused: the frozen remainder was
            # measured against the old interval, so spend a fresh
            # wait at the new pace instead of the stale remainder.
            self.remaining = None
        self.interval = interval
        if self.remaining is not None:
            self.deadline = now + self.remaining
            self.remaining = None
        else:
            self.deadline = now + interval
        return max(0.0, self.deadline - now)

    def due_in(self, now):
        if self.deadline is None:
            return None
        return self.deadline - now

    def advance_grid(self):
        """A pick is firing at the deadline: roll the grid forward
        one interval BEFORE doing the pick/refresh work, so that
        work counts inside the interval. Returns the new deadline.
        If work overruns, the next wait clamps to 0 (immediate
        catch-up) and the grid stays put -- no accumulated drift."""
        if self.deadline is None or self.interval <= 0:
            return None
        self.deadline += self.interval
        return self.deadline

    def pause(self, now):
        """Freeze the exact remainder; returns it (or None)."""
        if self.deadline is not None:
            self.remaining = max(0.0, self.deadline - now)
            self.deadline = None
        return self.remaining

    def clear(self):
        self.interval = 0.0
        self.deadline = None
        self.remaining = None


class _VsBar(QWidget):
    """Diverging compare bar: left player grows left from the centre
    labels, right player grows right. Winner = full team colour +
    green value; loser dimmed. Scale 30-100 so real gaps read."""

    def __init__(self, value, side, winner, color):
        super().__init__()
        self._v = value; self._side = side
        self._winner = winner; self._color = color
        self.setFixedHeight(11)
        self.setMinimumWidth(150)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def paintEvent(self, _e):
        from PySide6.QtGui import QFont, QPainter
        from native_ui.skin import QColor
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        num_w = 34
        track_w = max(20, w - num_w - 6)
        frac = 0.0 if self._v is None else max(
            0.04, min(1.0, (float(self._v) - 30) / 70.0))
        fill_w = track_w * frac
        y, th = (h - 7) / 2, 7
        # track anchored at the centre-label edge
        tx = num_w + 6 if self._side == "l" else 0
        # left: track spans [num_w+6, w], fill hugs right (centre) edge
        # right: track spans [0, track_w], fill hugs left (centre) edge
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(30, 42, 68, 160))
        p.drawRoundedRect(tx, y, track_w, th, 4, 4)
        col = QColor("#34d399") if self._winner else QColor(self._color)
        if not self._winner:
            col.setAlpha(110)
        p.setBrush(col)
        fx = (w - fill_w) if self._side == "l" else 0
        p.drawRoundedRect(fx, y, fill_w, th, 4, 4)
        if self._winner:  # bright cap at centre edge
            p.setBrush(QColor("#34d399"))
            cx = (w - 3) if self._side == "l" else 0
            p.drawRoundedRect(cx, y - 1.5, 3, th + 3, 1.5, 1.5)
        f = QFont(); f.setPixelSize(12)
        f.setBold(bool(self._winner))
        p.setFont(f)
        p.setPen(QColor("#34d399" if self._winner else "#8b95ab"))
        txt = "—" if self._v is None else str(int(self._v))
        if self._side == "l":
            p.drawText(0, 0, num_w, h, Qt.AlignRight | Qt.AlignVCenter, txt)
        else:
            p.drawText(w - num_w, 0, num_w, h,
                       Qt.AlignLeft | Qt.AlignVCenter, txt)
        p.end()


def filter_available(rows, q="", pos="", archetype="", ambition="",
                     personality="", min_ovr=0, max_sal=0):
    """Full-pool Available filter (PD-05/09): every row is tested,
    search also matches archetype/personality/ambition/nationality/
    former team. Pure -- unit-tested without Qt widgets."""
    q = (q or "").strip().lower()
    out = []
    for p in rows or []:
        if pos and p.get("position") != pos:
            continue
        if archetype and p.get("archetype") != archetype:
            continue
        if ambition and p.get("ambition_key") != ambition:
            continue
        if personality and p.get("personality") != personality:
            continue
        if (p.get("overall") or 0) < (min_ovr or 0):
            continue
        if max_sal and (p.get("salary") or 0) > max_sal:
            continue
        if q:
            hay = " ".join(str(p.get(k) or "") for k in (
                "name", "archetype", "personality", "ambition",
                "nationality", "former_team", "contract")).lower()
            if q not in hay:
                continue
        out.append(p)
    return out


class FantasyDraftScreen(BaseScreen):
    """Fantasy draft: snake redistribution of every NHL roster."""

    title = "Fantasy Draft"

    # ------------------------------------------------------------------
    # build
    # ------------------------------------------------------------------
    def _build_body(self):
        # Status block (draft clock + turn state), compact 3 lines.
        self._status_wrap = QFrame()
        self._status_wrap.setObjectName("tile")
        sl = QVBoxLayout(self._status_wrap)
        sl.setContentsMargins(10, 5, 10, 5); sl.setSpacing(0)
        top_row = QHBoxLayout(); top_row.setSpacing(12)
        self._kicker_lbl = QLabel("")
        style_text(self._kicker_lbl, "muted", 11, "bold", extra="letter-spacing: 2px;")
        top_row.addWidget(self._kicker_lbl)
        self._count_lbl = QLabel("")
        style_text(self._count_lbl, "muted", 12)
        top_row.addWidget(self._count_lbl); top_row.addStretch()
        sl.addLayout(top_row)
        self._big_lbl = QLabel("")
        style_text(self._big_lbl, None, 17, "bold")
        sl.addWidget(self._big_lbl)
        self._dim_lbl = QLabel("")
        style_text(self._dim_lbl, "muted", 12)
        sl.addWidget(self._dim_lbl)
        self._status_wrap.setMaximumHeight(82)
        self._layout.addWidget(self._status_wrap)

        # Begin button (only when pending).
        self._begin_wrap = QWidget()
        bl = QVBoxLayout(self._begin_wrap)
        bl.setSpacing(8)
        note = QLabel("Every NHL roster will be emptied into one draft pool "
                      "and redistributed snake-style over 40 rounds (1,280 picks). "
                      "A safety checkpoint is taken first.\n\n"
                      "AI picks auto-advance at 5s/pick by default (Pace menu; Pause any time) and stop on your pick. "
                      "Use Next Pick to watch AI picks land on the board, "
                      "Sim to My Pick to jump to your turn, or Sim Rest of "
                      "Draft to finish it. Queue, Assistant GM, projected "
                      "lines and pick trades are in the draft room.")
        note.setWordWrap(True)
        style_text(note, "muted", 13)
        bl.addWidget(note)
        tiles = QHBoxLayout(); tiles.setSpacing(8)
        for title, body in (
                ("40 ROUNDS · SNAKE", "1,280 picks. Order reverses every round, so no club keeps the top slot."),
                ("YOUR PACE", "Next Pick watches one AI selection land. Sim to My Pick jumps to your turn. Sim Rest finishes it."),
                ("DRAFT ROOM", "Board, Assistant GM, queue, player cards, compare and projected lines update live.")):
            tile = QFrame(); tile.setObjectName("tile")
            tl = QVBoxLayout(tile); tl.setContentsMargins(14, 12, 14, 12); tl.setSpacing(6)
            th = QLabel(title); style_text(th, None, 14, "bold"); tl.addWidget(th)
            tb = QLabel(body); tb.setWordWrap(True); style_text(tb, "muted", 12.5); tl.addWidget(tb)
            tiles.addWidget(tile, 1)
        bl.addLayout(tiles)
        self._btn_begin = QPushButton("Begin Draft")
        self._btn_begin.setObjectName("primary-btn")
        self._btn_begin.clicked.connect(self._on_begin)
        bl.addWidget(self._btn_begin, 0, Qt.AlignLeft)
        self._begin_wrap.setMaximumHeight(340)
        self._layout.addWidget(self._begin_wrap)

        # Advance / sim / leave controls (active draft only).
        self._controls_wrap = QWidget()
        cl = QHBoxLayout(self._controls_wrap)
        cl.setContentsMargins(0, 0, 0, 0); cl.setSpacing(5)
        self._pace = QComboBox()
        for label, val in (("Pace: Manual", 0), ("Pace: 5s/pick", 5),
                           ("Pace: 2s/pick", 2), ("Pace: 10s/pick", 10)):
            self._pace.addItem(label, val)
        self._pace.setCurrentIndex(1)  # PD-06: 5s/pick default
        self._pace.setToolTip("AI picks auto-advance at this pace; stops on your pick")
        self._pace.currentIndexChanged.connect(lambda *_: self.refresh())
        cl.addWidget(self._pace)
        self._btn_pause = QPushButton("Pause")
        self._btn_pause.setCheckable(True)
        self._btn_pause.setToolTip("Pause/resume AI auto-advance")
        self._btn_pause.toggled.connect(self._on_pause_toggled)
        cl.addWidget(self._btn_pause)
        self._btn_step = QPushButton("Next Pick ▸")
        self._btn_step.setToolTip("Advance one AI pick and watch it land on the board")
        self._btn_step.clicked.connect(lambda: self._on_advance(step=True))
        cl.addWidget(self._btn_step)
        self._btn_advance = QPushButton("Sim to My Pick")
        self._btn_advance.clicked.connect(
            lambda: self._on_advance(False))
        cl.addWidget(self._btn_advance)
        self._btn_sim_rest = QPushButton("Sim Rest of Draft")
        self._btn_sim_rest.clicked.connect(
            lambda: self._on_advance(True))
        cl.addWidget(self._btn_sim_rest)
        self._btn_auto = QPushButton("Auto-pick")
        self._btn_auto.clicked.connect(self._on_auto)
        cl.addWidget(self._btn_auto)
        self._btn_undo = QPushButton("Undo Pick")
        self._btn_undo.setToolTip(
            "Take back your last pick. Free before AI picks land; "
            "after that AI picks replay identically (no reroll), "
            "max 3 such undos per draft.")
        self._btn_undo.clicked.connect(self._on_undo)
        cl.addWidget(self._btn_undo)
        self._btn_leave = QPushButton("Leave")
        self._btn_leave.setToolTip(
            "Draft stays saved; return any time from Transactions")
        self._btn_leave.clicked.connect(lambda: self._navigate("hub"))
        cl.addWidget(self._btn_leave)
        self._room_live = QComboBox()
        for label, val in (("Live: 15 rounds", 15), ("Live: 23 rounds", 23),
                           ("Live: all 40", 40)):
            self._room_live.addItem(label, val)
        self._room_live.setCurrentIndex(1)
        self._room_live.currentIndexChanged.connect(
            lambda *_: set_room_setting(self.game, "live_rounds",
                                        self._room_live.currentData()))
        cl.addWidget(self._room_live)
        self._room_timer = QComboBox()
        for label, val in (("Timer: off", 0), ("Timer: 30s", 30),
                           ("Timer: 60s", 60), ("Timer: 120s", 120)):
            self._room_timer.addItem(label, val)
        self._room_timer.currentIndexChanged.connect(
            lambda *_: (set_room_setting(self.game, "timer_seconds",
                                         self._room_timer.currentData()),
                        setattr(self, "_timer_left", None), self.refresh()))
        cl.addWidget(self._room_timer)
        cl.addStretch()
        self._controls_wrap.setVisible(False)
        self._layout.addWidget(self._controls_wrap)

        # Draft board is PRIMARY (like the NHL fantasy draft app):
        # prominent round grid above the working tabs, always visible.
        self._board_wrap = QFrame(); self._board_wrap.setObjectName("tile")
        bl2 = QVBoxLayout(self._board_wrap); bl2.setContentsMargins(10,6,10,8); bl2.setSpacing(6)
        bh = QHBoxLayout()
        bt = QLabel("Draft board"); style_text(bt, None, 14, "bold")
        bh.addWidget(bt)
        self._board_round_lbl = QLabel(""); style_text(self._board_round_lbl, "muted", 12)
        bh.addWidget(self._board_round_lbl); bh.addStretch()
        self._btn_round_prev = QPushButton("◂ Round")
        self._btn_round_prev.clicked.connect(lambda: self._board_page(-1))
        bh.addWidget(_compact_btn(self._btn_round_prev))
        self._board_round_combo = QComboBox()
        self._board_round_combo.currentIndexChanged.connect(self._board_combo_changed)
        bh.addWidget(self._board_round_combo)
        self._btn_round_next = QPushButton("Round ▸")
        self._btn_round_next.clicked.connect(lambda: self._board_page(1))
        bh.addWidget(_compact_btn(self._btn_round_next))
        self._board_follow = QCheckBox("Follow live round")
        self._board_follow.setChecked(True)
        self._board_follow.toggled.connect(lambda *_: self.refresh())
        bh.addWidget(self._board_follow)
        bl2.addLayout(bh)
        self._board_scroll = QScrollArea(); self._board_scroll.setWidgetResizable(True); self._board_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); self._board_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff); self._board_scroll.setFrameShape(QFrame.NoFrame)
        self._board_inner = QWidget()
        self._board_grid = QGridLayout(self._board_inner)
        self._board_grid.setSpacing(BOARD_GRID_SPACING); self._board_grid.setAlignment(Qt.AlignTop)
        # PD-35: default 9px top/bottom grid margins pushed the
        # 4th card row 8px past the viewport (258px of cards in
        # a 258px viewport); only the unsettled layout hid it.
        self._board_grid.setContentsMargins(9, 0, 9, 0)
        self._board_scroll.setWidget(self._board_inner)
        bl2.addWidget(self._board_scroll, 1)
        self._board_sig = None; self._board_round = 1
        self._split = QSplitter(Qt.Vertical)
        self._split.addWidget(self._board_wrap)
        self._tabs = QTabWidget()
        self._split.addWidget(self._tabs)
        self._split.setStretchFactor(0, 0); self._split.setStretchFactor(1, 1)
        self._board_wrap.setFixedHeight(BOARD_WRAP_H)  # 4 card rows + header, no squeeze
        self._split.setSizes([BOARD_WRAP_H, 640])
        self._tabs.setStyleSheet("QTabBar::tab{padding:4px 11px;}")
        self._split.setVisible(False)
        self._layout.addWidget(self._split, 1)

        # -- Available tab: search + position pills + board.
        avail_tab = QWidget()
        al = QVBoxLayout(avail_tab)
        al.setContentsMargins(3, 3, 3, 3); al.setSpacing(4)
        flt = QHBoxLayout()
        self._search = QLineEdit()
        self._search.setPlaceholderText("Search players…")
        self._search.textChanged.connect(self._on_search_changed)
        flt.addWidget(self._search, 1)
        self._pos_group = QButtonGroup(self)
        self._pos_group.setExclusive(True)
        for pos, label in _POS_PILLS:
            btn = QPushButton(label)
            btn.setCheckable(True)
            # NOT "pos": QWidget.pos is a built-in Qt property;
            # property("pos") returns a QPoint, which filtered
            # out every player ("No players match" on a full pool).
            btn.setProperty("pos_filter", pos)
            btn.clicked.connect(self._on_filter_changed)
            self._pos_group.addButton(btn)
            flt.addWidget(_compact_btn(btn))
        self._pos_group.buttons()[0].setChecked(True)
        self._sort = QComboBox()
        self._sort.addItems(["Sort: Overall", "Sort: Potential", "Sort: Age (young)", "Sort: Salary (low)", "Sort: Value"])
        self._sort.currentIndexChanged.connect(self._on_filter_changed)
        flt.addWidget(self._sort)
        self._min_ovr = QComboBox(); self._min_ovr.addItems(["Min OVR: any","Min OVR: 80","Min OVR: 85","Min OVR: 90"])
        self._min_ovr.currentIndexChanged.connect(self._on_filter_changed); flt.addWidget(self._min_ovr)
        self._max_sal = QComboBox(); self._max_sal.addItems(["Max salary: any","Max salary: $2M","Max salary: $5M","Max salary: $10M"])
        self._max_sal.currentIndexChanged.connect(self._on_filter_changed); flt.addWidget(self._max_sal)
        al.addLayout(flt)
        flt2 = QHBoxLayout(); flt2.setSpacing(5)
        self._arch_filter = QComboBox()
        self._arch_filter.addItem("Archetype: any", "")
        for _a in ARCHETYPE_NAMES:
            self._arch_filter.addItem(_a, _a)
        self._arch_filter.currentIndexChanged.connect(self._on_filter_changed)
        flt2.addWidget(self._arch_filter)
        self._amb_filter = QComboBox()
        self._amb_filter.addItem("Ambition: any", "")
        for _k, _lab in AMBITION_LABELS.items():
            self._amb_filter.addItem(f"Ambition: {_lab}", _k)
        self._amb_filter.currentIndexChanged.connect(self._on_filter_changed)
        flt2.addWidget(self._amb_filter)
        self._pers_filter = QComboBox()
        self._pers_filter.addItem("Personality: any", "")
        for _lab in PERSONALITY_LABELS:
            self._pers_filter.addItem(_lab, _lab)
        self._pers_filter.currentIndexChanged.connect(self._on_filter_changed)
        flt2.addWidget(self._pers_filter)
        self._avail_count = QLabel("")
        style_text(self._avail_count, "muted", 12)
        flt2.addWidget(self._avail_count, 1)
        self._btn_clear_filters = _compact_btn(QPushButton("Clear filters"))
        self._btn_clear_filters.clicked.connect(self._clear_filters)
        flt2.addWidget(self._btn_clear_filters)
        al.addLayout(flt2)
        self._avail_scroll = QScrollArea()
        self._avail_scroll.setWidgetResizable(True); self._avail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._avail_inner = QWidget()
        self._avail_list = QVBoxLayout(self._avail_inner)
        self._avail_list.setContentsMargins(4,4,4,4); self._avail_list.setSpacing(AVAIL_ROW_SPACING)
        self._avail_list.setAlignment(Qt.AlignTop)
        self._avail_scroll.setWidget(self._avail_inner)
        al.addWidget(self._avail_scroll, 1)
        self._tabs.addTab(avail_tab, "Available")

        # -- My Picks tab.
        self._mypicks_inner, self._mypicks_list = self._make_list_tab()
        self._tabs.addTab(self._mypicks_inner, "My Picks")

        # -- Recent tab.
        self._recent_inner, self._recent_list = self._make_list_tab()
        self._tabs.addTab(self._recent_inner, "Recent Picks")

        self._assistant_inner, self._assistant_list = self._make_list_tab()
        self._tabs.addTab(self._assistant_inner, "Assistant GM")
        self._queue_inner, self._queue_list = self._make_list_tab()
        self._tabs.addTab(self._queue_inner, "Queue")
        # -- Order tab.
        self._order_inner, self._order_list = self._make_list_tab()
        self._tabs.addTab(self._order_inner, "Draft Order")
        # -- Projected Lines / drafted rosters (live, every pick).
        proj_tab=QWidget(); pl_lay=QVBoxLayout(proj_tab)
        pl_lay.setContentsMargins(4,4,4,4)
        self._proj_team=QComboBox()
        self._proj_team.currentIndexChanged.connect(lambda *_: (set_projected_team(self.game, self._proj_team.currentText()), self.refresh()))
        pl_lay.addWidget(self._proj_team)
        self._proj_scroll=QScrollArea(); self._proj_scroll.setWidgetResizable(True); self._proj_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._proj_inner=QWidget(); self._proj_list=QVBoxLayout(self._proj_inner)
        self._proj_list.setContentsMargins(2,2,2,2); self._proj_list.setSpacing(4)
        self._proj_list.setAlignment(Qt.AlignTop)
        self._proj_scroll.setWidget(self._proj_inner)
        pl_lay.addWidget(self._proj_scroll,1)
        self._tabs.addTab(proj_tab, "Projected Lines")
        self._compare_inner, self._compare_list = self._make_list_tab()
        self._tabs.addTab(self._compare_inner, "Compare")
        self._compare_ids = []
        self._known = {}
        # PD-35 (Chris: draft laggy/buggy): refresh() used to rebuild
        # all 8 tabs every pick -- 120 heavy people-rows in Available
        # alone measured ~1.3s, full refresh ~1.6s, typing a name
        # ~9.5s (one rebuild per keystroke). Now: Available rows are
        # pooled by player id (detach/reattach ~1ms), only the visible
        # tab renders on refresh (others render on tab switch), and
        # search is debounced.
        self._avail_pool = {}      # (player_id, mine) -> row frame
        self._avail_pool_order = []  # FIFO for eviction
        self._dirty_tabs = set()
        self._tabs.currentChanged.connect(self._on_draft_tab_changed)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(120)
        self._search_timer.timeout.connect(self._on_filter_changed)

        # Complete-state action.
        self._btn_roster = QPushButton("Review your roster →")
        self._btn_roster.setObjectName("primary-btn")
        self._btn_roster.clicked.connect(lambda: self._navigate("roster"))
        self._btn_roster.setVisible(False)
        self._layout.addWidget(self._btn_roster)
        # Idle/pending/complete fill: rebuilt in refresh, stretches to
        # the bottom (was a status tile over a full-screen void).
        self._idle_host = QWidget()
        self._idle_lay = QVBoxLayout(self._idle_host)
        self._idle_lay.setContentsMargins(0, 0, 0, 0)
        self._idle_lay.setSpacing(8)
        self._idle_sig = None
        self._layout.addWidget(self._idle_host, 1)

        # Poll every 2s while the draft is active and it is NOT the
        # user's pick (AI picks stream in live); stops on the user's turn.
        self._poll = QTimer(self)
        self._poll.setInterval(2000)
        self._poll.timeout.connect(self._poll_tick)
        self._pace_timer = QTimer(self)
        self._pace_timer.setSingleShot(True)
        self._pace_timer.setTimerType(Qt.PreciseTimer)
        self._pace_timer.timeout.connect(self._pace_tick)
        self._pace_sched = _PaceScheduler()
        self._pace_clock = _time.monotonic

        self._state = None
        self._away = False   # the room was left: its clocks wait
        self._timer_left = None
        # Multiplayer: a friend's clock on the host, the host's picks on a
        # friend's computer.
        self._room_mp_timer = QTimer(self)
        self._room_mp_timer.setInterval(1000)
        self._room_mp_timer.timeout.connect(self._mp_tick)
        self._mp_seen = None
        self._pick_timer = QTimer(self)
        self._pick_timer.setInterval(1000)
        self._pick_timer.timeout.connect(self._timer_tick)

    def _make_list_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        lst = QVBoxLayout(inner)
        lst.setContentsMargins(4, 4, 4, 4); lst.setSpacing(AVAIL_ROW_SPACING)
        lst.setAlignment(Qt.AlignTop)
        scroll.setWidget(inner)
        wrap = QWidget()
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(3, 3, 3, 3)
        wl.addWidget(scroll)
        return wrap, lst

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _navigate(self, name):
        fn = getattr(self.main_window, "show_screen", None)
        if callable(fn):
            try:
                fn(name)
            except Exception:
                _logger.debug("suppressed exception", exc_info=True)

    @staticmethod
    def _clear(layout):
        clear_layout(layout)

    def _current_pos_filter(self):
        btn = self._pos_group.checkedButton()
        return btn.property("pos_filter") if btn is not None else ""

    def _on_search_changed(self, *_args):
        # Debounce: one filter pass after typing pauses, not per key.
        self._search_timer.start()

    # -- lazy tab rendering (PD-35) -------------------------------------
    def _tab_renderers(self, st, mine):
        return {
            "Available": lambda: self._render_available(st, mine),
            "My Picks": lambda: self._render_mypicks(st),
            "Recent Picks": lambda: self._render_recent(st),
            "Assistant GM": lambda: self._render_assistant(st, mine),
            "Queue": lambda: self._render_queue(st, mine),
            "Draft Order": lambda: self._render_order(st),
            "Projected Lines": lambda: self._render_projected(st),
            "Compare": lambda: self._render_compare(st),
        }

    def _render_tabs(self, st, mine):
        """Render only the visible tab; mark the rest dirty. They
        render from the same state snapshot on tab switch, so no
        tab ever shows stale picks -- it just isn't built while
        nobody is looking at it."""
        self._tab_state = (st, mine)
        renderers = self._tab_renderers(st, mine)
        current = self._tabs.tabText(self._tabs.currentIndex())
        current = current.split(" (")[0]
        self._dirty_tabs = set(renderers) - {current}
        if current in renderers:
            renderers[current]()

    def _on_draft_tab_changed(self, index):
        name = self._tabs.tabText(index).split(" (")[0]
        if name not in getattr(self, "_dirty_tabs", set()):
            return
        self._dirty_tabs.discard(name)
        st, mine = getattr(self, "_tab_state", (None, False))
        if st is None:
            return
        renderer = self._tab_renderers(st, mine).get(name)
        if renderer is not None:
            renderer()

    def _on_filter_changed(self, *_args):
        st = self._state
        if st and (st.get("active") or st.get("pending")):
            cur = (st.get("current") or {}).get("is_user_pick", False)
            self._render_available(st, cur)

    def _clear_filters(self):
        for combo in (getattr(self, "_sort", None),
                      getattr(self, "_min_ovr", None),
                      getattr(self, "_max_sal", None),
                      getattr(self, "_arch_filter", None),
                      getattr(self, "_amb_filter", None),
                      getattr(self, "_pers_filter", None)):
            if combo is not None:
                combo.blockSignals(True); combo.setCurrentIndex(0)
                combo.blockSignals(False)
        if getattr(self, "_pos_group", None) is not None:
            self._pos_group.buttons()[0].setChecked(True)
        if getattr(self, "_search", None) is not None:
            self._search.blockSignals(True); self._search.clear()
            self._search.blockSignals(False)
        self._on_filter_changed()

    # -- AI pace: exact deadline grid (see _PaceScheduler) -------
    def _arm_pace(self, pace):
        """Arm the single-shot timer for the scheduler's deadline.
        Called at the END of refresh, but the deadline was fixed
        before the pick/refresh work, so the wait shrinks by however
        long that work took -- picks stay exactly `pace` apart."""
        if self._away:
            return
        wait = self._pace_sched.arm(self._pace_clock(), pace)
        if wait is None:
            self._pace_timer.stop()
        else:
            self._pace_timer.start(max(0, int(round(wait * 1000))))

    def hideEvent(self, event):
        """Nobody is picked, or picked for, while the room isn't open."""
        if not event.spontaneous():
            self._away = True
            self._pace_sched.pause(self._pace_clock())
            self._pace_timer.stop()
            self._pick_timer.stop()
            self._poll.stop()
            self._room_mp_timer.stop()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        gm = _resolve_gm(self.game)
        if getattr(gm, "mp_host", None) or _is_client(self.game):
            self._room_mp_timer.start()
        if self._away:
            self._away = False
            self.refresh()

    def _stop_pace(self, clear=False):
        self._pace_timer.stop()
        if clear:
            self._pace_sched.clear()

    def _reset_pace_grid(self):
        """A manual pick just landed: anchor the next AI pick one
        full interval from now (before refresh, so refresh time
        counts inside the interval), discarding any old deadline."""
        self._pace_sched.clear()
        pace = float(self._pace.currentData() or 0)
        if pace and not self._btn_pause.isChecked():
            self._pace_sched.arm(self._pace_clock(), pace)

    def _on_pause_toggled(self, paused):
        self._btn_pause.setText("Resume" if paused else "Pause")
        if paused:
            # Freeze the exact remainder; resume spends only that.
            self._pace_sched.pause(self._pace_clock())
            self._pace_timer.stop()
        else:
            # Anchor the frozen remainder at the resume instant,
            # BEFORE refresh renders: refresh re-arms the same
            # deadline, so its render time counts inside the
            # remainder instead of being added on top of it (the
            # old resume consumed the remainder only at the end of
            # refresh, so the pick landed remainder + render late).
            pace = float(self._pace.currentData() or 0)
            if pace and self._pace_sched.remaining is not None:
                self._arm_pace(pace)
            self.refresh()

    def _pace_tick(self):
        st = self._state or {}
        cur = st.get("current") or {}
        if (not st.get("active") or cur.get("is_user_pick")
                or not (self._pace.currentData() or 0)):
            self._stop_pace(clear=True)
            return
        if self._btn_pause.isChecked():
            self._pace_sched.pause(self._pace_clock())
            self._pace_timer.stop()
            return
        due = self._pace_sched.due_in(self._pace_clock())
        if due is not None and due > 0.002:
            # Never fire early: re-arm for the true remainder.
            self._pace_timer.start(int(round(due * 1000)))
            return
        if getattr(getattr(_resolve_gm(self.game), "mp_host", None),
                   "snapshot_busy", False):
            self._pace_timer.start(250)     # friends are being sent the room
            return
        # Roll the grid BEFORE the pick + refresh work so that work
        # is inside the interval, not added after it.
        self._pace_sched.advance_grid()
        err = advance_fantasy_draft(self.game, step=True)
        self.refresh()  # arms for (deadline - now): exact spacing
        if err:
            self._stop_pace(clear=True)

    def _mp_tick(self):
        """Once a second in multiplayer. Redraws only when the draft moved."""
        gm = _resolve_gm(self.game)
        if _is_client(self.game):
            status = self._client_tick(gm)
        else:
            status = friend_tick(self.game)
        mgr = fantasy_room.manager_of(gm)
        seen = (id(mgr), getattr(mgr, "current_pick", None),
                getattr(mgr, "room_epoch", 0),
                (fantasy_room.my_clock(gm) or {}).get("answered"))
        if seen != self._mp_seen:
            self._mp_seen = seen
            if not _is_client(self.game):
                self._reset_pace_grid()
            self.refresh()
        elif status:
            self._kicker_lbl.setText(status if _is_client(self.game) else {
                "syncing": "SENDING THE ROOM TO YOUR FRIEND",
                "offline": "FRIEND'S TURN · OFFLINE",
                "waiting": f"FRIEND'S TURN · {self._friend_left(gm)}s",
            }.get(status, self._kicker_lbl.text()))

    @staticmethod
    def _friend_left(gm):
        clock = getattr(gm, "_mp_fantasy_clock", None) or {}
        return max(0, int(clock.get("deadline", 0) - _time.time()))

    def _client_tick(self, gm):
        fantasy_room.catch_up(gm)
        clock = fantasy_room.my_clock(gm)
        if clock is None:
            return ""
        if clock["answered"]:
            return "PICK SENT"
        left = int(clock["deadline"] - _time.time())
        if left <= 2:       # your queue first, then the Assistant GM
            auto_pick_user(self.game)
        return f"YOUR TURN · {max(0, left)}s"

    def _poll_tick(self):
        try:
            self.refresh()
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)


    def _dense_panel(self, title, rows, accent):
        from .base import make_panel, user_team
        return make_panel(title, rows, accent, team=user_team(self.game))

    def _render_idle(self, st):
        """Pending / not-pending / complete: honest state + the league
        as it stands (core, scarcity, projected order, pool top)."""
        from .base import (context_panels, soul_hero, team_accent,
                           top_player_rows, league_best_rows)
        mode = ("complete" if (st.get("completed") or st.get("complete"))
                else "pending" if (st.get("pending") or st.get("active"))
                else "none")
        gm = _resolve_gm(self.game)
        team = _user_team(self.game)
        roster = list(getattr(team, "roster", []) or []) if team else []
        sig = (mode, getattr(team, "team_name", ""), len(roster),
               str(getattr(gm, "current_date", "")))
        if sig == self._idle_sig and self._idle_lay.count():
            self._idle_host.setVisible(True)
            return
        self._idle_sig = sig
        clear_layout(self._idle_lay)
        self._idle_host.setVisible(True)
        self._status_wrap.setVisible(False)  # hero carries the state
        accent = team_accent(self.game)
        league = getattr(gm, "league", None) or getattr(
            self.game, "league", None)
        from .base import _ranked_clubs
        teams = _ranked_clubs(self.game)    # the farm clubs don't draft
        pool_n = sum(len(getattr(t, "roster", []) or []) for t in teams)
        if mode == "pending":
            title = "Fantasy draft pending — your league, redistributed"
            sub = ("Begin above when ready. Every roster empties into "
                   "one pool and snakes back out over 40 rounds.")
        elif mode == "complete":
            title = "Fantasy draft complete"
            sub = ("Rosters have been redistributed. Review your new "
                   "club, set lines, and check the recap.")
        else:
            title = "No fantasy draft is pending"
            sub = ("This career started with real rosters. A fantasy "
                   "draft is chosen at new-game setup — it empties "
                   "every roster into one pool and redistributes "
                   "snake-style over 40 rounds (1,280 picks).")
        self._idle_lay.addWidget(soul_hero(title, sub, [
            ("Clubs", str(len(teams)) if teams else "—"),
            ("Players in pool", str(pool_n) if pool_n else "—"),
            ("Rounds · picks", "40 · 1,280"),
            ("Your roster now", f"{len(roster)} players"),
        ], accent))
        ctx = context_panels(self.game, context="fantasy")
        how_rows = [
            ("Order", "snake — reverses each round"),
            ("Pace", "pauses on every pick"),
            ("Next Pick", "watch one AI pick land"),
            ("Sim to My Pick", "jump to your turn"),
            ("Sim Rest", "finish the draft"),
            ("Queue", "line up targets"),
            ("Assistant GM", "needs-based advice"),
            ("Projected lines", "update every pick"),
            ("Pick trades", "in the draft room"),
            ("Safety checkpoint", "taken before Begin"),
            ("Cap", "committed salary tracked live"),
            ("Recap", "graded when done"),
        ]
        panels = [
            ("Your core today", top_player_rows(self.game, 12)),
            ("League's best (would headline the pool)",
             league_best_rows(self.game, 12)),
            ("How it runs", how_rows),
            ("Positional scarcity on your roster",
             (list(ctx[1][1]) if len(ctx) > 1 else []) + [
                 ("Draft quotas (40 rds)", "F / D / G tracked live"),
                 ("Snake order", "reverses every round"),
                 ("First overall", "best player in pool"),
                 ("Your first pick", "set by draft order"),
                 ("Cap committed", "tracked per pick"),
                 ("Goalies go early", "scarcest pool"),
             ]),
            ("Farm + pipeline that stays yours",
             top_player_rows(self.game, 12, pool="ahl_roster")),
            ("Next steps", [
                ("Pending draft", "Begin above" if mode == "pending"
                 else "none pending"),
                ("New career", "tick Fantasy Draft at setup"),
                ("Roster", "review your club now"),
                ("Lines", "set combinations"),
                ("Draft recap", "past drafts, graded"),
                ("Entry draft", "June 23–25"),
                ("Trade Center", "reshape without a redraft"),
                ("Free Agents", "fill holes today"),
                ("Scouting", "know the league's talent"),
                ("Standings", "projected order"),
                ("Hub", "back to the season"),
                ("Multiplayer", "fantasy draft with friends"),
            ]),
        ]
        grid = QGridLayout(); grid.setSpacing(8)
        for i, (t, rows) in enumerate(panels):
            grid.addWidget(self._dense_panel(t, rows, accent),
                           i // 3, i % 3)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        grid.setRowStretch(0, 1); grid.setRowStretch(1, 1)
        self._idle_lay.addLayout(grid, 1)
        btns = QHBoxLayout(); btns.setSpacing(8)
        for label, target in (("Roster →", "roster"),
                              ("Lines →", "lines"),
                              ("Draft recap →", "draft_recap"),
                              ("Hub →", "hub")):
            b = QPushButton(label)
            b.clicked.connect(
                lambda _=False, t=target: self._navigate(t))
            btns.addWidget(b)
        btns.addStretch()
        self._idle_lay.addLayout(btns)

    # ------------------------------------------------------------------
    # refresh / render
    # ------------------------------------------------------------------
    def refresh(self):
        self._state = get_fantasy_status(self.game)
        st = self._state
        self._poll.stop()
        self._btn_roster.setVisible(False)
        self._controls_wrap.setVisible(bool(
            st.get("active") and st.get("started")
            and not st.get("complete")))
        if not (st.get("active") and st.get("started")
                and not st.get("complete")):
            self._stop_pace(clear=True)
        _set = st.get("settings") or {}
        for combo, val in ((getattr(self, "_room_live", None), _set.get("live_rounds", 23)),
                           (getattr(self, "_room_timer", None), _set.get("timer_seconds", 0))):
            if combo is not None:
                idx = combo.findData(val)
                if idx >= 0 and idx != combo.currentIndex():
                    combo.blockSignals(True); combo.setCurrentIndex(idx); combo.blockSignals(False)

        if not st.get("active") and st.get("pending"):
            # Pending: surface the room tabs BEFORE Begin -- pool
            # preview, pre-queue (transfers into the room), assistant
            # scarcity picks, projected current roster, compare.
            self._idle_host.setVisible(False)
            self._status_wrap.setVisible(True)
            self._begin_wrap.setVisible(True)
            self._board_wrap.setVisible(False)
            self._split.setVisible(True)
            self._count_lbl.setText(
                "Pre-draft — queue and compare now; Begin when ready")
            self._kicker_lbl.setText("Draft pending")
            self._big_lbl.setText("Your league is ready to draft.")
            self._dim_lbl.setText(
                "Press Begin Draft when you're ready. Queue, "
                "Assistant GM, Projected Lines and Compare below "
                "work right now.")
            self._btn_begin.setVisible(not _is_client(self.game))
            if _is_client(self.game):
                self._count_lbl.setText("Queue and compare now")
                self._dim_lbl.setText(
                    "The host starts the draft. You pick for your own club "
                    "here when it's your turn.")
            pst = pending_status(self.game)
            self._state = pst
            for _src in (pst.get("available") or [],
                         pst.get("assistant") or [],
                         pst.get("queue") or []):
                for _p in _src:
                    if _p.get("id") is not None:
                        self._known[str(_p["id"])] = _p
            self._render_tabs(pst, False)
            return
        if not st.get("active"):
            self._render_idle(st)
            self._begin_wrap.setVisible(bool(st.get("pending")))
            self._split.setVisible(False)
            self._count_lbl.setText("")
            if st.get("completed"):
                self._kicker_lbl.setText("Draft complete")
                self._big_lbl.setText(
                    f"All {st.get('total_picks', '?')} picks are in.")
                self._dim_lbl.setText("Rosters have been redistributed.")
                self._btn_roster.setVisible(True)
            elif st.get("pending"):
                self._kicker_lbl.setText("Draft pending")
                self._big_lbl.setText("Your league is ready to draft.")
                self._dim_lbl.setText(
                    "Press Begin Draft when you're ready.")
            else:
                self._kicker_lbl.setText("")
                self._big_lbl.setText("No fantasy draft is pending.")
                self._dim_lbl.setText("Start a new game with the fantasy "
                                      "draft option to run one.")
            return

        if not st.get("started"):
            self._render_idle(st)
            self._begin_wrap.setVisible(True)
            self._split.setVisible(False)
            self._count_lbl.setText("")
            self._kicker_lbl.setText("Draft pending")
            self._big_lbl.setText("Ready when you are.")
            self._dim_lbl.setText("")
            return

        if st.get("complete"):
            self._render_idle(st)
            self._begin_wrap.setVisible(False)
            self._split.setVisible(False)
            self._count_lbl.setText("")
            self._kicker_lbl.setText("Draft complete")
            self._big_lbl.setText(
                f"All {st.get('total_picks', '?')} picks are in.")
            self._dim_lbl.setText("Rosters have been redistributed.")
            self._btn_roster.setVisible(True)
            return

        # Active draft.
        self._status_wrap.setVisible(True)
        self._idle_host.setVisible(False)
        self._begin_wrap.setVisible(False)
        self._board_wrap.setVisible(True)
        self._split.setVisible(True)
        cur = st.get("current") or {}
        mine = bool(cur.get("is_user_pick"))
        self._count_lbl.setText(
            f"Pick {cur.get('overall', '?')} of {st.get('total_picks', '?')} "
            f"· Round {cur.get('round', '?')}")
        friend = bool(cur.get("for_friend"))
        theirs = bool(cur.get("friend_picking"))
        client = _is_client(self.game)
        for w in (self._pace, self._btn_pause, self._btn_step,
                  self._btn_advance, self._btn_sim_rest, self._btn_undo,
                  self._room_live, self._room_timer):
            w.setVisible(not client)
        self._kicker_lbl.setText("FRIEND'S TURN" if friend else
                                 "YOUR TURN" if mine else "ON THE CLOCK")
        self._big_lbl.setText(
            f"Pick #{cur.get('overall', '?')}: {cur.get('team', '')} "
            + ("— their GM is picking now" if theirs else
               "— their GM is offline: ask them, then draft for them"
               if friend else "— you are up!" if mine else
               "— get ready" if cur.get("my_club") else "selecting…"))
        _nd = st.get("needs") or {}
        self._dim_lbl.setText(
            f"{st.get('picks_made', 0)} of {st.get('total_picks', 0)} "
            f"picks made · {st.get('available_count', 0)} in pool · "
            f"roster F {_nd.get('counts',{}).get('F',0)}/{_nd.get('quotas',{}).get('F','?')} "
            f"· D {_nd.get('counts',{}).get('D',0)}/{_nd.get('quotas',{}).get('D','?')} "
            f"· G {_nd.get('counts',{}).get('G',0)}/{_nd.get('quotas',{}).get('G','?')} · "
            f"committed {_fmt_salary((st.get('needs') or {}).get('committed'))} "
            f"of {_fmt_salary((st.get('needs') or {}).get('cap'))}")

        secs = (st.get("settings") or {}).get("timer_seconds", 0)
        if mine and secs and not friend and not client:
            if self._timer_left is None:
                self._timer_left = secs
            self._count_base = self._count_lbl.text()
            self._show_time_left()
            if not self._away:
                self._pick_timer.start()
        else:
            self._timer_left = None
            self._pick_timer.stop()
        self._render_board(st)
        for _src in (st.get("available") or [], st.get("assistant") or [],
                     st.get("queue") or []):
            for _p in _src:
                if _p.get("id") is not None:
                    self._known[str(_p["id"])] = _p
        self._render_tabs(st, mine)

        # PD-06: AI auto-advance at chosen pace (5s default), Pause
        # holds it, and it always stops on the user's pick. Arming
        # here does NOT restart the interval: the scheduler keeps
        # the deadline fixed before the last pick/refresh, so
        # refresh time counts inside the 5.0s, never on top of it.
        pace = float(self._pace.currentData() or 0)
        if client or theirs:        # the host's pace, or a friend's clock
            self._stop_pace(clear=True)
        elif pace and not mine and not self._btn_pause.isChecked():
            self._arm_pace(pace)
            self._count_lbl.setText(self._count_lbl.text()
                                    + f" · AI pace {pace:g}s/pick")
        elif pace and not mine and self._btn_pause.isChecked():
            if self._pace_sched.deadline is not None:
                self._pace_sched.pause(self._pace_clock())
            self._pace_timer.stop()
            self._count_lbl.setText(self._count_lbl.text() + " · PAUSED")
        else:
            self._stop_pace(clear=True)
        self._btn_step.setEnabled(not mine and not theirs)
        self._btn_advance.setEnabled(not mine and not theirs)
        self._btn_auto.setEnabled(mine)

    # -- tab renderers ---------------------------------------------------
    def _player_row(self, name, sub, ovr, extra=None, pid=None,
                    can_pick=False, queue_btn=False):
        """Dense single-line row: name + muted sub inline, OVR, salary,
        compact Card/Compare/Queue/Draft. Sub clips before name does."""
        frame = QFrame()
        frame.setObjectName("tile")
        frame.setFixedHeight(40)
        h = QHBoxLayout(frame)
        h.setContentsMargins(10, 4, 8, 4)
        h.setSpacing(9)
        if pid is not None:
            nm = QPushButton(str(name))
            nm.setFlat(True)
            nm.setCursor(Qt.PointingHandCursor)
            nm.setToolTip("Open player card")
            nm.setStyleSheet("QPushButton{text-align:left;font-size:13px;"
                             "font-weight:700;background:transparent;"
                             "border:none;padding:0;}"
                             "QPushButton:hover{text-decoration:underline;}")
            nm.clicked.connect(lambda _=False, _pid=pid: self._open_card(_pid))
        else:
            nm = QLabel(str(name))
            style_text(nm, None, 13, "bold")
        nm.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        h.addWidget(nm)
        if sub:
            sb = QLabel(str(sub))
            style_text(sb, "muted", 11.5)
            sb.setToolTip(str(sub))
            sb.setMinimumWidth(0)
            sb.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            h.addWidget(sb, 1)
        else:
            h.addStretch(1)
        if ovr not in (None, ""):
            ov = QLabel(f"{ovr} OVR")
            ov.setAlignment(Qt.AlignCenter)
            style_text(ov, None, 13, "bold")
            h.addWidget(ov)
        if extra:
            ex = QLabel(str(extra))
            style_text(ex, "muted", 12)
            ex.setMinimumWidth(74); ex.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            h.addWidget(ex)
        if pid is not None:
            cb = _compact_btn(QPushButton("Card"))
            cb.setToolTip("Player card: stats + attributes")
            cb.clicked.connect(lambda _=False, _pid=pid: self._open_card(_pid))
            h.addWidget(cb)
            in_cmp = str(pid) in getattr(self, "_compare_ids", [])
            cmp_b = _compact_btn(QPushButton("✓ Compare" if in_cmp else "Compare"))
            cmp_b.setCheckable(True); cmp_b.setChecked(in_cmp)
            cmp_b.setToolTip("Add to Compare tab (2-3 players)")
            cmp_b.clicked.connect(lambda _=False, _pid=pid: self._toggle_compare(_pid))
            h.addWidget(cmp_b)
        if queue_btn and pid is not None:
            qb = _compact_btn(QPushButton("Queue"))
            qb.clicked.connect(lambda _=False, _pid=pid: self._on_queue("add", _pid))
            h.addWidget(qb)
        if can_pick and pid is not None:
            btn = _compact_btn(QPushButton("Draft"))
            btn.setObjectName("primary-btn")
            btn.setStyleSheet("QPushButton{padding:2px 12px;font-size:12px;}")
            btn.clicked.connect(lambda _=False, _pid=pid:
                                self._on_draft(_pid))
            h.addWidget(btn)
        return frame

    def _empty_note(self, text):
        lbl = QLabel(text)
        style_text(lbl, "muted", 13)
        lbl.setAlignment(Qt.AlignCenter)
        return lbl

    # -- empty / sparse tab states (lane C) ---------------------------
    # A tab with nothing in it yet is a state, not a void: say what
    # will land here, show the live numbers that decide the next
    # move (quotas, scarcity, top of pool, your next slots), and
    # offer the tab that does the work. Real status data only.
    def _goto_tab(self, name):
        for i in range(self._tabs.count()):
            if self._tabs.tabText(i).startswith(name):
                self._tabs.setCurrentIndex(i)
                return

    @staticmethod
    def _fmt_m(v):
        try:
            v = float(v or 0)
        except Exception:
            return "$0"
        return f"${v / 1e6:.2f}M" if v >= 100_000 else f"${v:,.0f}"

    @staticmethod
    def _pool_top(st, n=8, positions=None):
        rows = [p for p in (st.get("available") or [])
                if positions is None
                or p.get("position") in positions]
        rows = sorted(rows, key=lambda p: -(p.get("overall") or 0))[:n]
        return [(f"{p.get('name')} ({p.get('position')})",
                 f"{p.get('ovr_text') or p.get('overall')} OVR · "
                 f"{FantasyDraftScreen._fmt_m(p.get('salary'))}")
                for p in rows] or [("Pool is empty", "")]

    @staticmethod
    def _quota_rows(st):
        nd = st.get("needs") or {}
        counts, quotas = nd.get("counts") or {}, nd.get("quotas") or {}
        rows = []
        for grp, label in (("F", "Forwards"), ("D", "Defencemen"),
                           ("G", "Goalies")):
            have, want = counts.get(grp, 0), quotas.get(grp, "?")
            left = (want - have) if isinstance(want, int) else "?"
            rows.append((label, f"{have}/{want} drafted · {left} to go"))
        rows.append(("Cap committed",
                     f"{FantasyDraftScreen._fmt_m(nd.get('committed'))} of "
                     f"{FantasyDraftScreen._fmt_m(nd.get('cap'))}"))
        rows.append(("Picks made",
                     f"{st.get('picks_made', 0)} of "
                     f"{st.get('total_picks', 1280)}"))
        rows.append(("Still in pool",
                     str(st.get("available_count")
                         or len(st.get("available") or []))))
        return rows

    @staticmethod
    def _scarcity_rows(st):
        avail = st.get("available") or []
        def grp(p):
            pos = p.get("position") or ""
            return "G" if pos == "G" else "D" if pos in ("LD", "RD") else "F"
        rows = []
        for g, label in (("F", "Forwards left"), ("D", "Defencemen left"),
                         ("G", "Goalies left")):
            pool = [p for p in avail if grp(p) == g]
            best = max(pool, key=lambda p: p.get("overall") or 0,
                       default=None)
            rows.append((label, str(len(pool))))
            rows.append((f"Best {g} remaining",
                         f"{best.get('name')} {best.get('ovr_text') or best.get('overall')} OVR"
                         if best else "—"))
        return rows

    def _next_slots_rows(self, st, n=8):
        upcoming = st.get("upcoming") or []
        mine = [u for u in upcoming if u.get("is_user")][:4]
        if mine:
            rows = [(f"Your pick #{u.get('overall')}",
                     f"Round {u.get('round')}")
                    for u in mine]
            cur = st.get("current") or {}
            if cur:
                rows.insert(0, ("On the clock",
                                f"#{cur.get('overall')} "
                                f"{cur.get('team', '')}"))
            return rows
        if st.get("pending"):
            return [("Draft order", "randomized when you press Begin"),
                    ("Format", "snake — order reverses every round"),
                    ("Rounds", "40 · every club picks once per round"),
                    ("Your slots", "set by the draw at Begin"),
                    ("Pick trades", "Draft Order tab, once live"),
                    ("Pre-queue", "carries into the room")]
        rows = [(f"#{u.get('overall')} R{u.get('round')}",
                 u.get("team", "") + (" (you)" if u.get("is_user") else ""))
                for u in upcoming[:n]]
        return rows or [("No upcoming picks", "")]

    def _assistant_rows(self, st):
        rows = []
        for p in (st.get("assistant") or [])[:6]:
            why = p.get("why") or ""
            rows.append((f"{p.get('name')} ({p.get('position')})",
                         f"{p.get('ovr_text') or p.get('overall')} OVR"
                         + (f" · {why}" if why else "")))
        return rows or self._pool_top(st, 6)

    def _empty_state(self, st, title, sub, panels, buttons=()):
        """Hero + 3-col live panels + tab-jump buttons. Fills the tab."""
        from .base import make_panel, soul_hero, team_accent
        accent = team_accent(self.game)
        wrap = QWidget()
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(2, 2, 2, 2); lay.setSpacing(8)
        nd = st.get("needs") or {}
        counts, quotas = nd.get("counts") or {}, nd.get("quotas") or {}
        lay.addWidget(soul_hero(title, sub, [
            ("Picks made", f"{st.get('picks_made', 0)}/"
                           f"{st.get('total_picks', 1280)}"),
            ("In pool", str(st.get("available_count")
                            or len(st.get("available") or []))),
            ("Your roster", " · ".join(
                f"{g} {counts.get(g, 0)}/{quotas.get(g, '?')}"
                for g in ("F", "D", "G"))),
            ("Cap committed", self._fmt_m(nd.get("committed"))),
        ], accent))
        grid = QGridLayout(); grid.setSpacing(8)
        for i, (t, rows) in enumerate(panels):
            grid.addWidget(make_panel(t, rows, accent, team=user_team(self.game)), i // 3, i % 3)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        lay.addLayout(grid, 1)
        if buttons:
            brow = QHBoxLayout(); brow.setSpacing(8)
            for label, target in buttons:
                b = QPushButton(label)
                if callable(target):
                    b.clicked.connect(lambda _=False, f=target: f())
                else:
                    b.clicked.connect(
                        lambda _=False, t=target: self._goto_tab(t))
                brow.addWidget(b)
            brow.addStretch()
            lay.addLayout(brow)
        return wrap

    def _sparse_tail(self, st, layout, count):
        """Short list (<8 rows): context panels under it, no void."""
        if count >= 8:
            return
        from .base import make_panel, team_accent
        accent = team_accent(self.game)
        grid_w = QWidget(); grid = QGridLayout(grid_w)
        grid.setContentsMargins(0, 4, 0, 0); grid.setSpacing(8)
        for i, (t, rows) in enumerate((
                ("Roster quotas", self._quota_rows(st)),
                ("Top of the pool", self._pool_top(st, 6)),
                ("Your next slots", self._next_slots_rows(st)))):
            grid.addWidget(make_panel(t, rows, accent, team=user_team(self.game)), 0, i)
            grid.setColumnStretch(i, 1)
        layout.addWidget(grid_w)

    def _people_row(self, p, mine=False, queue_btn=False):
        """Available/assistant/queue people-row + actions (Caleb:
        lifeless text fix)."""
        pid=p.get("id")
        frame=draft_people_row(p, on_name=(lambda _pid=pid: self._open_card(_pid)) if pid is not None else None)
        frame.setMinimumHeight(AVAIL_ROW_H)  # readable rows, not dense strips
        lay=frame.layout()
        if pid is not None:
            cb=_compact_btn(QPushButton("Card")); cb.clicked.connect(lambda _=False,_pid=pid: self._open_card(_pid)); lay.addWidget(cb)
            in_cmp=str(pid) in getattr(self,"_compare_ids",[])
            cmp_b=_compact_btn(QPushButton("✓ Compare" if in_cmp else "Compare")); cmp_b.setCheckable(True); cmp_b.setChecked(in_cmp)
            cmp_b.clicked.connect(lambda _=False,_pid=pid: self._toggle_compare(_pid)); lay.addWidget(cmp_b)
            frame._cmp_btn = cmp_b  # PD-35 pool reuse updates its state
        if queue_btn and pid is not None:
            qb=_compact_btn(QPushButton("Queue")); qb.clicked.connect(lambda _=False,_pid=pid: self._on_queue("add",_pid)); lay.addWidget(qb)
        if pid is not None:
            # Always built, visibility toggled: PD-35 row pool reuses
            # the frame across mine/not-mine turns without a rebuild.
            btn=_compact_btn(QPushButton("Draft")); btn.setObjectName("primary-btn")
            btn.clicked.connect(lambda _=False,_pid=pid: self._on_draft(_pid)); lay.addWidget(btn)
            btn.setVisible(bool(mine))
            frame._draft_btn = btn
        return frame

    _AVAIL_POOL_CAP = 300

    def _sync_avail_rows(self, desired):
        """Diff-sync the Available list to `desired` row frames.

        Measured (120 heavy people-rows, offscreen+grab): full
        delete+rebuild ~1.3s; hide/show all ~220ms; diff-sync a
        pick (1 out, 1 in) or a pure reorder ~16ms. Rows that stay
        are never hidden, shown, or rebuilt. Pooled rows that
        leave are hidden and kept for reuse; non-pooled widgets
        (empty state) are disposed."""
        pool_ids = {id(f) for f in self._avail_pool.values()}
        desired_ids = {id(f) for f in desired}
        i = 0
        while i < self._avail_list.count():
            item = self._avail_list.itemAt(i)
            w = item.widget() if item is not None else None
            if w is not None and id(w) in desired_ids:
                i += 1
                continue
            self._avail_list.takeAt(i)
            if w is not None:
                w.hide()
                if id(w) not in pool_ids:
                    w.setParent(None)
                    w.deleteLater()
        for idx, frame in enumerate(desired):
            item = (self._avail_list.itemAt(idx)
                    if idx < self._avail_list.count() else None)
            if item is not None and item.widget() is frame:
                continue
            self._avail_list.insertWidget(idx, frame)
            if frame.isHidden():
                frame.show()

    def _avail_row(self, p, mine):
        key = str(p.get("id"))
        frame = self._avail_pool.get(key)
        if frame is None:
            frame = self._people_row(p, mine, queue_btn=True)
            self._avail_pool[key] = frame
            self._avail_pool_order.append(key)
            while len(self._avail_pool_order) > self._AVAIL_POOL_CAP:
                old = self._avail_pool_order.pop(0)
                evicted = self._avail_pool.pop(old, None)
                if evicted is not None and evicted.parent() is None:
                    evicted.deleteLater()
        else:
            # Refresh the one piece of row state that changes
            # while pooled: Compare staging.
            draft_btn = getattr(frame, "_draft_btn", None)
            if draft_btn is not None:
                draft_btn.setVisible(bool(mine))
            btn = getattr(frame, "_cmp_btn", None)
            if btn is not None:
                in_cmp = str(p.get("id")) in getattr(
                    self, "_compare_ids", [])
                btn.setChecked(in_cmp)
                btn.setText("✓ Compare" if in_cmp else "Compare")
        return frame

    def _render_available(self, st, mine):
        _sb = self._avail_scroll.verticalScrollBar()
        _pos = _sb.value()
        rows = list(st.get("available") or [])
        grade_rank = {"A+":13,"A":12,"A-":11,"B+":10,"B":9,"B-":8,"C+":7,"C":6,"C-":5,"D+":4,"D":3,"D-":2,"F":1}
        mode = self._sort.currentIndex() if hasattr(self, "_sort") else 0
        if mode == 1: rows.sort(key=lambda p: grade_rank.get(p.get("potential_grade"),0), reverse=True)
        elif mode == 2: rows.sort(key=lambda p: p.get("age") or 99)
        elif mode == 3: rows.sort(key=lambda p: p.get("salary") or 0)
        elif mode == 4: rows.sort(key=lambda p: (p.get("overall") or 0)/max(0.775,(p.get("salary") or 0)/1e6), reverse=True)
        def _data(combo):
            return combo.currentData() if combo is not None else ""
        matched = filter_available(
            rows, q=self._search.text(),
            pos=self._current_pos_filter(),
            archetype=_data(getattr(self, "_arch_filter", None)),
            ambition=_data(getattr(self, "_amb_filter", None)),
            personality=_data(getattr(self, "_pers_filter", None)),
            min_ovr=[0,80,85,90][self._min_ovr.currentIndex()] if hasattr(self,"_min_ovr") else 0,
            max_sal=[0,2_000_000,5_000_000,10_000_000][self._max_sal.currentIndex()] if hasattr(self,"_max_sal") else 0)
        # Search/filter ran over the full pool; cap only the rendered
        # widgets (1,280 QFrames would crawl) and say so honestly.
        shown_rows = matched[:120]  # people-rows are heavier; count stays honest
        shown = len(shown_rows)
        if hasattr(self, "_avail_count"):
            self._avail_count.setText(
                f"{len(matched)} of {len(rows)} in pool match"
                + (f" — showing first {shown}, refine to narrow"
                   if len(matched) > shown else ""))
        if shown:
            self._sync_avail_rows(
                [self._avail_row(p, mine) for p in shown_rows])
        else:
            self._sync_avail_rows([self._empty_state(
                st, "No players match those filters",
                "The pool is not empty — your filters are. Clear them "
                "to see everyone, or widen position / salary / OVR.",
                [("Pool by position", self._scarcity_rows(st)),
                 ("Top of the pool", self._pool_top(st, 8)),
                 ("Roster quotas", self._quota_rows(st))],
                [("Clear filters", self._clear_filters),
                 ("Assistant GM →", "Assistant GM"),
                 ("Queue →", "Queue")])])
        self._avail_inner.setMinimumHeight(
            max(1, shown) * (AVAIL_ROW_H + AVAIL_ROW_SPACING) + 8)
        QTimer.singleShot(0, lambda: _sb.setValue(min(_pos, _sb.maximum())))

    def _render_mypicks(self, st):
        self._clear(self._mypicks_list)
        mine = st.get("my_picks") or []
        if not mine:
            pending = bool(st.get("pending"))
            self._mypicks_list.addWidget(self._empty_state(
                st, "No picks yet — your haul lands here",
                ("Nothing is drafted until you press Begin. Queue "
                 "targets now and they carry into the room."
                 if pending else
                 "Every player you draft appears here with his slot, "
                 "contract and identity. Your next slot is below."),
                [("Your next slots", self._next_slots_rows(st)),
                 ("Roster quotas to fill", self._quota_rows(st)),
                 ("Top of the pool", self._pool_top(st, 8)),
                 ("Assistant GM shortlist", self._assistant_rows(st)),
                 ("Scarcity check", self._scarcity_rows(st)),
                 ("How this fills", [
                     ("Draft", "from Available on your pick"),
                     ("Auto-pick", "takes your top queued player"),
                     ("Queue", "line targets up in advance"),
                     ("Projected Lines", "your haul in formation"),
                     ("Undo Pick", "take back your last selection"),
                     ("Recap", "graded when the draft ends")])],
                [("Available →", "Available"),
                 ("Assistant GM →", "Assistant GM"),
                 ("Queue →", "Queue")]))
            return
        for p in mine:
            d = dict(p)
            d.update({"name": p.get("player"), "overall": p.get("ovr"),
                      "ovr_text": p.get("ovr_text"),
                      "contract_short": p.get("contract") or
                      _fmt_salary(p.get("salary"))})
            frame = self._people_row(d)
            from .base import pill_label
            frame.layout().insertWidget(
                0, pill_label(f"#{p.get('overall')}", "#713f12", "#fde68a"))
            self._mypicks_list.addWidget(frame)
        self._sparse_tail(st, self._mypicks_list, len(mine))

    def _render_recent(self, st):
        self._clear(self._recent_list)
        recent = list(reversed(st.get("recent_picks") or []))
        if not recent:
            pending = bool(st.get("pending"))
            self._recent_list.addWidget(self._empty_state(
                st, "No picks on the board yet",
                ("The ticker starts at pick #1. The order is drawn "
                 "when you press Begin — snake format, reversing "
                 "every round." if pending else
                 "Picks land here newest-first as clubs select. "
                 "Watch the board above for the full round."),
                [("Next up", self._next_slots_rows(st)),
                 ("Top of the pool", self._pool_top(st, 8)),
                 ("Scarcity check", self._scarcity_rows(st)),
                 ("Assistant GM shortlist", self._assistant_rows(st)),
                 ("Roster quotas", self._quota_rows(st)),
                 ("How the ticker works", [
                     ("Newest first", "latest pick on top"),
                     ("Board", "full round grid above the tabs"),
                     ("Next Pick", "watch one AI pick land"),
                     ("Pace", "5s/pick default, Pause any time"),
                     ("Sim to My Pick", "jump to your turn"),
                     ("Draft Order", "trade up for a slot")])],
                [("Available →", "Available"),
                 ("Draft Order →", "Draft Order"),
                 ("Assistant GM →", "Assistant GM")]))
            return
        for p in recent:
            d = dict(p)
            d.update({"name": p.get("player"), "overall": p.get("ovr"),
                      "ovr_text": p.get("ovr_text"),
                      "former_team": p.get("team") or ""})
            frame = draft_people_row(d, team_name=p.get("team") or "",
                                     badge=f"#{p.get('overall')}")
            frame.setMinimumHeight(AVAIL_ROW_H)
            self._recent_list.addWidget(frame)
        self._sparse_tail(st, self._recent_list, len(recent))

    def _render_order(self, st):
        self._clear(self._order_list)
        for u in (st.get("upcoming") or []):
            frame = self._player_row(
                f"#{u.get('overall')} R{u.get('round')} — {u.get('team')}"
                + (" (you)" if u.get("is_user") else ""), "", "")
            if not u.get("is_user"):
                b = _compact_btn(QPushButton("Trade my next pick for this"))
                b.clicked.connect(lambda _=False, o=u.get("overall"): self._on_trade(o))
                frame.layout().addWidget(b)
            self._order_list.addWidget(frame)
        if st.get("upcoming"):
            self._sparse_tail(st, self._order_list,
                              len(st.get("upcoming") or []))
            return
        order = st.get("draft_order") or []
        if not order:
            clubs = st.get("clubs") or []
            club_rows = [(c, "you" if c == st.get("user_team") else "")
                         for c in clubs[:16]] or [("32 clubs", "")]
            club_rows2 = [(c, "you" if c == st.get("user_team") else "")
                          for c in clubs[16:]] or [("—", "")]
            self._order_list.addWidget(self._empty_state(
                st, "Draft order is drawn at Begin",
                "No order exists yet — it is randomized for fairness "
                "when you press Begin Draft, then snakes: round 2 "
                "reverses round 1, round 3 reverses back, for 40 "
                "rounds. Nobody keeps the top slot.",
                [("Clubs in the draw", club_rows),
                 ("Clubs in the draw (cont.)", club_rows2),
                 ("How the snake runs", [
                     ("Round 1", "drawn order, pick #1 first"),
                     ("Round 2", "exact reverse of round 1"),
                     ("Rounds 3-40", "alternating every round"),
                     ("Total", f"{st.get('total_picks', 1280)} picks"),
                     ("Pick trades", "swap your next pick, once live"),
                     ("Your slots", "known the moment Begin is pressed")]),
                 ("Top of the pool", self._pool_top(st, 8)),
                 ("Scarcity check", self._scarcity_rows(st)),
                 ("Roster quotas", self._quota_rows(st))],
                [("Available →", "Available"),
                 ("Queue →", "Queue"),
                 ("Assistant GM →", "Assistant GM")]))
            return
        for i, t in enumerate(order, 1):
            self._order_list.addWidget(self._player_row(f"{i}. {t}", "",
                                                       ""))

    # -- actions ----------------------------------------------------------

    def _render_assistant(self, st, mine):
        self._clear(self._assistant_list)
        recs = st.get("assistant") or []
        if not recs:
            self._assistant_list.addWidget(self._empty_state(
                st, "Assistant GM has no call right now",
                "Recommendations weigh roster need against best "
                "available. Until he speaks, the pool leaders and "
                "scarcity picture below are the honest read.",
                [("Top of the pool", self._pool_top(st, 8)),
                 ("Scarcity check", self._scarcity_rows(st)),
                 ("Roster quotas", self._quota_rows(st))],
                [("Available →", "Available"),
                 ("Queue →", "Queue")]))
            return
        for i, p in enumerate(recs, 1):
            d=dict(p); d["name"]=f"{i}. {p.get('name')}"
            if p.get("why"): d["archetype"]=f"{p.get('archetype') or ''} · {p['why']}".strip(" ·")
            self._assistant_list.addWidget(self._people_row(d, mine, queue_btn=True))
        self._sparse_tail(st, self._assistant_list, len(recs))

    def _render_queue(self, st, mine):
        self._clear(self._queue_list)
        q = st.get("queue") or []
        if not q:
            self._queue_list.addWidget(self._empty_state(
                st, "Queue is empty — line up your targets",
                "Add players from Available or Assistant GM. "
                "Auto-pick takes your top queued player, and a "
                "pre-draft queue carries into the room at Begin.",
                [("Assistant GM suggests", self._assistant_rows(st)),
                 ("Top of the pool", self._pool_top(st, 8)),
                 ("Scarcity check", self._scarcity_rows(st)),
                 ("Roster quotas", self._quota_rows(st)),
                 ("Your next slots", self._next_slots_rows(st)),
                 ("How the queue works", [
                     ("Add", "Queue button on any player row"),
                     ("Reorder", "up / down arrows on queued rows"),
                     ("Auto-pick", "drafts your #1 queued player"),
                     ("Taken players", "drop off automatically"),
                     ("Pre-queue", "set it before Begin, it carries in"),
                     ("Compare", "stage 2-3 targets side by side")])],
                [("Available →", "Available"),
                 ("Assistant GM →", "Assistant GM")]))
            return
        for i, p in enumerate(q, 1):
            d=dict(p); d["name"]=f"{i}. {p.get('name')}"
            frame = self._people_row(d, mine)
            # append queue controls into row layout
            lay = frame.layout()
            for label, act in (("↑", "up"), ("↓", "down"), ("Remove", "remove")):
                b = _compact_btn(QPushButton(label))
                b.clicked.connect(lambda _=False, a=act, pid=p.get("id"): self._on_queue(a, pid))
                lay.addWidget(b)
            self._queue_list.addWidget(frame)
        self._sparse_tail(st, self._queue_list, len(q))

    def _board_page(self, delta):
        self._board_follow.setChecked(False)
        self._board_round = max(1, self._board_round + delta)
        self._board_sig = None
        if self._state: self._render_board(self._state)

    def _board_combo_changed(self, idx):
        if idx >= 0:
            self._board_follow.setChecked(False)
            self._board_round = idx + 1
            self._board_sig = None
            if self._state: self._render_board(self._state)

    def _render_board(self, st):
        """Prominent round grid like the NHL fantasy draft app:
        8 cols of pick cards, team colours, on-clock highlight."""
        cells = st.get("board_cells") or []
        if not cells:
            return
        rounds = max(c["round"] for c in cells)
        if self._board_round_combo.count() != rounds:
            self._board_round_combo.blockSignals(True)
            self._board_round_combo.clear()
            self._board_round_combo.addItems([f"Round {i}" for i in range(1, rounds+1)])
            self._board_round_combo.blockSignals(False)
        cur_round = (st.get("current") or {}).get("round") or 1
        if self._board_follow.isChecked():
            self._board_round = cur_round
        self._board_round = min(max(1, self._board_round), rounds)
        if self._board_round_combo.currentIndex() != self._board_round - 1:
            self._board_round_combo.blockSignals(True)
            self._board_round_combo.setCurrentIndex(self._board_round - 1)
            self._board_round_combo.blockSignals(False)
        rc = [c for c in cells if c["round"] == self._board_round]
        sig = (self._board_round, st.get("picks_made"), len(rc))
        self._board_round_lbl.setText(
            f"Round {self._board_round} of {rounds} · "
            f"{sum(1 for c in rc if c['player'])}/{len(rc)} picks in"
            + (" · LIVE" if self._board_round == cur_round else ""))
        if sig == self._board_sig:
            return
        self._board_sig = sig
        # PD-35: cache board cards by cell signature; a pick
        # changes 2 cells, not 32 (full grid rebuild was most
        # of the remaining ~140ms pick refresh).
        desired = [self._board_card(c) for c in rc]
        desired_ids = {id(w) for w in desired}
        i = 0
        while i < self._board_grid.count():
            item = self._board_grid.itemAt(i)
            w = item.widget() if item is not None else None
            if w is not None and id(w) in desired_ids:
                i += 1
                continue
            self._board_grid.takeAt(i)
            if w is not None:
                w.hide()
        for idx, card in enumerate(desired):
            item = self._board_grid.itemAtPosition(idx // 8, idx % 8)
            if item is not None and item.widget() is card:
                continue
            self._board_grid.addWidget(card, idx // 8, idx % 8)
            if card.isHidden():
                card.show()

        for col_i in range(8):
            self._board_grid.setColumnStretch(col_i, 1)

    def _board_card(self, c):
        cache = getattr(self, "_board_card_cache", None)
        if cache is None:
            cache = self._board_card_cache = {}
        sig = (c["team"], c["player"], c["position"],
               c.get("ovr_text") or c["ovr"], bool(c["is_current"]),
               bool(c["is_user"]))
        hit = cache.get(c["overall"])
        if hit is not None and hit[0] == sig:
            return hit[1]
        col = _tc.colors(c["team"])
        card = QFrame()
        border = "#34d399" if c["is_current"] else (
            "#38bdf8" if c["is_user"] else "rgba(148,163,184,0.35)")
        bg = "rgba(52,211,153,0.12)" if c["is_current"] else (
            "rgba(56,189,248,0.10)" if c["is_user"] else "rgba(22,35,63,0.55)")
        card.setStyleSheet(
            f"QFrame{{border:{'2px' if c['is_current'] else '1px'} solid {border};"
            f"border-left:4px solid {col['primary']};border-radius:8px;background:{bg};}}"
            "QLabel{border:none;background:transparent;}")
        v = QVBoxLayout(card)
        v.setContentsMargins(9, 6, 9, 6); v.setSpacing(4)
        _nick = {"Toronto Maple Leafs": "Maple Leafs", "Detroit Red Wings": "Red Wings",
                 "Columbus Blue Jackets": "Blue Jackets",
                 "Vegas Golden Knights": "Golden Knights",
                 "Utah Hockey Club": "Hockey Club"}.get(
                     c["team"], c["team"].split()[-1] if c["team"] else "")
        # Plain-text eliding lines (rich-text labels clipped
        # mid-glyph and overlapped at card width): pick/team on
        # line 1, face+pos+name+OVR on line 2, each elides to
        # the card's real width with the full text as tooltip.
        if c["player"]:
            _nick = ""          # his position and rating need the room
        top = _ElideLabel(f"#{c['overall']} {col['abbr']} {_nick}".rstrip()
                          + (" (you)" if c["is_user"] else ""))
        style_text(top, "muted", 11, 700)
        top.setMinimumHeight(16)
        head = QHBoxLayout(); head.setSpacing(6)
        head.addWidget(top, 1)
        v.addLayout(head)
        if c["player"]:
            from .base import avatar_icon
            from types import SimpleNamespace
            _pr = QHBoxLayout(); _pr.setSpacing(6)
            _face = QLabel(); _face.setPixmap(avatar_icon(
                SimpleNamespace(full_name=c["player"], age=c.get("age"),
                                id=c["player"],
                                primary_position=c["position"]),
                col, 28).pixmap(28, 28))
            _face.setFixedSize(28, 28)
            _pr.addWidget(_face)
            # Initial + surname fits card width; full name in
            # the tooltip (first-name-only elision lost identity).
            _parts = str(c["player"]).split()
            _disp = (f"{_parts[0][0]}. {' '.join(_parts[1:])}"
                     if len(_parts) > 1 else str(c["player"]))
            nm = _ElideLabel(_disp)
            style_text(nm, None, 13, 700)
            _pr.addWidget(nm, 1)
            # Pos+OVR beside the club: a scouts' range ("RW 91-97") on
            # the name's line left no room for the name.
            ov = QLabel(f"{c['position']} {c.get('ovr_text') or c['ovr']}")
            style_text(ov, "muted", 12, 800)
            head.addWidget(ov)
            v.addLayout(_pr)
        elif c["is_current"]:
            nm = _ElideLabel("ON THE CLOCK"
                             + ("  ★ you" if c["is_user"] else ""))
            style_text(nm, None, 13, 800)
            nm.setMinimumHeight(28)
            v.addWidget(nm)
        else:
            nm = _ElideLabel("— upcoming")
            style_text(nm, "muted", 12)
            nm.setMinimumHeight(28)
            v.addWidget(nm)
        nm.setToolTip(f"#{c['overall']} {c['team']}"
                      + (f" — {c['player']} ({c['position']} {c.get('ovr_text') or c['ovr']} OVR)"
                         if c["player"] else ""))
        card.setFixedHeight(BOARD_CARD_H)
        card.setMinimumWidth(0)
        old = cache.get(c["overall"])
        if old is not None and old[1] is not card and old[1].isHidden():
            old[1].setParent(None); old[1].deleteLater()
        cache[c["overall"]] = (sig, card)
        while len(cache) > 160:  # ~5 rounds of cards, FIFO evict
            k = next(iter(cache))
            if k == c["overall"]:
                break
            _sig, evicted = cache.pop(k)
            if evicted.isHidden():
                evicted.setParent(None); evicted.deleteLater()
        return card


    def _render_projected(self, st):
        if not hasattr(self,"_proj_list"): return
        rosters=[st.get("projected")] if st.get("projected") else []
        names=st.get("roster_teams") or [r.get("team") for r in rosters]
        if [self._proj_team.itemText(i) for i in range(self._proj_team.count())]!=names:
            cur=self._proj_team.currentText()
            self._proj_team.blockSignals(True); self._proj_team.clear()
            self._proj_team.addItems(names)
            # default user team first render
            uname=st.get("user_team") or ""
            idx=names.index(cur) if cur in names else (names.index(uname) if uname in names else 0)
            # status rosters order = mgr.teams; user marked via my picks team unknown,
            # keep first unless previous choice exists
            self._proj_team.setCurrentIndex(idx); self._proj_team.blockSignals(False)
        self._clear(self._proj_list)
        if not rosters:
            self._proj_list.addWidget(self._empty_state(
                st, "No drafted roster to project yet",
                "Once picks land, your club forms here line by line "
                "— F1-F4, D pairs, goalies, PP and PK — updating "
                "every pick.",
                [("Roster quotas", self._quota_rows(st)),
                 ("Top of the pool", self._pool_top(st, 8)),
                 ("Scarcity check", self._scarcity_rows(st))],
                [("Available →", "Available"),
                 ("My Picks →", "My Picks")]))
            return
        r=rosters[0]
        def fmt(pl):
            return "—" if not pl else f"{pl.get('name')} <span style='color:#8b95ab;'>({pl.get('position')} {pl.get('ovr_text') or int(pl.get('overall') or 0)})</span>"
        def plain(pl):
            return "—" if not pl else f"{pl.get('name')} ({pl.get('position')} {pl.get('ovr_text') or int(pl.get('overall') or 0)})"
        c=r.get("counts") or {}; q=r.get("quotas") or {}
        head = self._player_row(
            f"{r.get('team')} — {r.get('picks')} picks",
            f"F {c.get('F',0)}/{q.get('F','?')} · D {c.get('D',0)}/{q.get('D','?')} · G {c.get('G',0)}/{q.get('G','?')} · "
            f"committed {_fmt_salary(r.get('committed'))} / cap {_fmt_salary(r.get('cap'))} "
            f"(space {_fmt_salary((r.get('cap') or 0)-(r.get('committed') or 0))}) · "
            f"floor payroll {_fmt_salary(r.get('floor_payroll'))} / {_fmt_salary(r.get('floor'))}", None)
        self._proj_list.addWidget(head)
        lines = r.get("lines") or {}
        def cell(key):
            pls = lines.get(key) or []
            fr = QFrame(); fr.setObjectName("tile")
            h = QHBoxLayout(fr); h.setContentsMargins(8,3,8,3); h.setSpacing(8)
            tag = QLabel(key); style_text(tag, None, 12, "bold")
            tag.setFixedWidth(34); tag.setAlignment(Qt.AlignCenter)
            tag.setStyleSheet("background:#1e2c47;border-radius:4px;padding:2px 0;")
            h.addWidget(tag)
            # Sparse early-draft rosters pad lines with None slots:
            # render them as honest empty slots, never crash.
            if not [pl for pl in pls if pl]:
                _e = QLabel("— empty slot, fills as picks land")
                style_text(_e, "muted", 12)
                h.addWidget(_e, 1)
                return fr
            for pl in pls:
                if not pl:
                    _e = QLabel("— open")
                    style_text(_e, "muted", 12)
                    h.addWidget(_e, 1)
                    continue
                from .base import avatar_icon, pos_pill, ovr_pill, pill_label
                from types import SimpleNamespace
                chip = QFrame(); chip.setObjectName("tile")
                ch = QHBoxLayout(chip); ch.setContentsMargins(5, 2, 5, 2)
                ch.setSpacing(5)
                proxy = SimpleNamespace(
                    full_name=pl.get("name", "?"), id=pl.get("id", pl.get("name")),
                    age=pl.get("age"),
                    primary_position=pl.get("position", ""))
                face = QLabel(); face.setPixmap(
                    avatar_icon(proxy, size=28).pixmap(28, 28))
                face.setFixedSize(28, 28); ch.addWidget(face)
                _pp = pos_pill(pl.get("position") or "?")
                _pp.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
                ch.addWidget(_pp)
                nm = QLabel(str(pl.get("name", "?")))
                style_text(nm, "text_strong", 12, 700)
                nm.setMinimumWidth(0)
                nm.setSizePolicy(QSizePolicy.Ignored,
                                 QSizePolicy.Preferred)
                ch.addWidget(nm, 1)
                _ov = int(pl.get("overall") or 0)
                _bg, _fg = ovr_pill(_ov)
                _op = pill_label(str(pl.get("ovr_text") or _ov), _bg, _fg)
                _op.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
                ch.addWidget(_op)
                chip.setToolTip(plain(pl))
                chip.setMinimumWidth(0)
                h.addWidget(chip, 1)
            return fr
        # 2-col grid: F lines | D pairs + G, then PP | PK — all of
        # F/D/G/PP/PK on screen without scrolling at 1280+.
        grid_w = QWidget(); grid = QGridLayout(grid_w)
        grid.setContentsMargins(0,0,0,0); grid.setSpacing(4)
        for row, key in enumerate(("F1","F2","F3","F4")):
            grid.addWidget(cell(key), row, 0)
        for row, key in enumerate(("D1","D2","D3","G")):
            grid.addWidget(cell(key), row, 1)
        for row, keys in enumerate((("PP1","PK1"), ("PP2","PK2")), start=4):
            for col_i, key in enumerate(keys):
                grid.addWidget(cell(key), row, col_i)
        grid.setColumnStretch(0, 3); grid.setColumnStretch(1, 2)
        self._proj_list.addWidget(grid_w)
        for label, pls in ((f"Extras / depth ({len(r.get('extras') or [])})", r.get("extras") or []),
                           (f"Drafted roster ({len(r.get('roster') or [])})", r.get("roster") or [])):
            fr = QFrame(); fr.setObjectName("tile")
            h = QHBoxLayout(fr); h.setContentsMargins(8,3,8,3); h.setSpacing(8)
            tag = QLabel(label); style_text(tag, None, 12, "bold")
            h.addWidget(tag)
            if not pls:
                h.addWidget(QLabel("—"), 1)
            for pl in [x for x in pls if x][:12]:
                d = dict(pl); d["overall"] = pl.get("overall")
                h.addWidget(draft_people_row(d), 1)
            self._proj_list.addWidget(fr)

    def _toggle_compare(self, pid):
        pid = str(pid)
        if pid in self._compare_ids:
            self._compare_ids.remove(pid)
        elif len(self._compare_ids) >= 3:
            modal.warning(self, "Compare", "Compare holds 3 players max — remove one first.")
            self.refresh(); return
        else:
            self._compare_ids.append(pid)
        self.refresh()
        # No auto-jump (fought 3-player staging): count badge only,
        # user opens Compare when ready (free-agents pattern).
        for i in range(self._tabs.count()):
            if self._tabs.tabText(i).startswith("Compare"):
                n=len(self._compare_ids)
                self._tabs.setTabText(i, f"Compare ({n})" if n else "Compare")
                break

    def _compare_header(self, c, mine):
        col = _tc.colors(c["former_team"] or c["name"])
        fr = QFrame()
        fr.setStyleSheet(
            f"QFrame{{border:1px solid {col['primary']};border-top:4px solid {col['primary']};"
            f"border-radius:10px;background:qlineargradient(x1:0,y1:0,x2:0,y2:1,"
            f"stop:0 {col['soft']},stop:1 #111827);}}"
            "QLabel{border:none;background:transparent;}")
        v = QVBoxLayout(fr); v.setContentsMargins(12, 6, 10, 7); v.setSpacing(2)
        top = QHBoxLayout(); top.setSpacing(5)
        chip = QLabel(f"<span style='background:{col['primary']};color:{col['on_primary']};"
                      f"font-weight:800;'>&nbsp;{col['abbr']}&nbsp;</span> "
                      f"{c['former_team'] or '—'} · <b>{c['position']}</b>")
        chip.setTextFormat(Qt.RichText); style_text(chip, "muted", 11.5)
        chip.setMinimumWidth(0)
        chip.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        top.addWidget(chip, 1)
        db = _compact_btn(QPushButton("Draft")); db.setObjectName("primary-btn")
        db.setStyleSheet("QPushButton{padding:2px 12px;font-size:12px;}")
        db.setEnabled(bool(mine))
        db.setToolTip("Draft this player" if mine else "Not your pick")
        db.clicked.connect(lambda _=False, _id=c["id"]: self._on_draft(_id))
        top.addWidget(db)
        qb = _compact_btn(QPushButton("Queue"))
        qb.clicked.connect(lambda _=False, _id=c["id"]: self._on_queue("add", _id))
        top.addWidget(qb)
        cb = _compact_btn(QPushButton("Card"))
        cb.clicked.connect(lambda _=False, _id=c["id"]: self._open_card(_id))
        top.addWidget(cb)
        xb = _compact_btn(QPushButton("✕"))
        xb.setToolTip("Remove from compare")
        xb.clicked.connect(lambda _=False, _id=c["id"]: self._toggle_compare(_id))
        top.addWidget(xb); v.addLayout(top)
        row2 = QHBoxLayout(); row2.setSpacing(14)
        nm = QLabel(c["name"]); style_text(nm, None, 19, "bold")
        nm.setWordWrap(False); nm.setMinimumWidth(0)
        nm.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row2.addWidget(nm, 1)
        for val, lab in ((str(c.get("ovr_text") or c["overall"]), "OVR"), (str(c["potential_grade"]), "POT"),
                         (_fmt_salary(c["salary"]), "SALARY"), (str(c["age"]), "AGE")):
            box = QVBoxLayout(); box.setSpacing(0)
            vv = QLabel(val); style_text(vv, None, 16 if lab == "OVR" else 13.5, "bold")
            vv.setAlignment(Qt.AlignCenter)
            ll = QLabel(lab); style_text(ll, "muted", 9, "bold")
            ll.setAlignment(Qt.AlignCenter)
            box.addWidget(vv); box.addWidget(ll); row2.addLayout(box)
        v.addLayout(row2)
        ident = " · ".join(x for x in (
            c.get("archetype"), c.get("personality"),
            (f"ambition: {c['ambition']}" if c.get("ambition") else ""))
            if x and x != "—")
        if ident:
            il = QLabel(ident); style_text(il, "muted_blue", 11.5, 700)
            il.setWordWrap(True); v.addWidget(il)
        con = QLabel(c.get("contract") or "")
        con.setWordWrap(True); style_text(con, "muted", 11.5)
        v.addWidget(con)
        return fr

    def _render_compare(self, st):
        if not hasattr(self, "_compare_list"):
            return
        self._clear(self._compare_list)
        ids = [i for i in self._compare_ids if i in self._known]
        if len(ids) < 2:
            staged = (self._known[ids[0]].get("name")
                      if ids else None)
            self._compare_list.addWidget(self._empty_state(
                st,
                (f"{staged} is staged — add one more"
                 if staged else "Compare 2-3 players side by side"),
                "Use the Compare button on Available / Assistant GM "
                "rows. You get attribute bars, contract, identity "
                "and a verdict — no auto-jump, stage at your pace.",
                [("Top of the pool", self._pool_top(st, 8)),
                 ("Best centres", self._pool_top(st, 6, ("C",))),
                 ("Best defencemen",
                  self._pool_top(st, 6, ("LD", "RD"))),
                 ("Best goalies", self._pool_top(st, 6, ("G",))),
                 ("Assistant GM shortlist", self._assistant_rows(st)),
                 ("What compare shows", [
                     ("Attributes", "bar vs bar, wins counted"),
                     ("Contract", "AAV, term, clause, expiry"),
                     ("Identity", "archetype, personality, ambition"),
                     ("Verdict", "fit and value, honestly labelled"),
                     ("Draft / Queue", "act without leaving the tab"),
                     ("Max staged", "3 players")])],
                [("Available →", "Available"),
                 ("Assistant GM →", "Assistant GM")]))
            if ids:
                p = self._known[ids[0]]
                self._compare_list.addWidget(self._player_row(
                    p.get("name"), f"{p.get('position')} · Age {p.get('age')}",
                    p.get("ovr_text") or p.get("overall"), _fmt_salary(p.get("salary")), pid=p.get("id")))
            return
        cards = [player_card_data(self.game, i) for i in ids]
        cards = [c for c in cards if c]
        if len(cards) < 2:
            self._compare_list.addWidget(self._empty_state(
                st, "Staged players are no longer available",
                "They were drafted or left the pool. Stage fresh "
                "targets from Available — the leaders are below.",
                [("Top of the pool", self._pool_top(st, 8)),
                 ("Assistant GM shortlist", self._assistant_rows(st)),
                 ("Roster quotas", self._quota_rows(st))],
                [("Available →", "Available")]))
            return
        mine = bool((st.get("current") or {}).get("is_user_pick"))
        two = len(cards) == 2
        colors = [_tc.colors(c["former_team"] or c["name"])["primary"] for c in cards]
        if two and colors[0] == colors[1]:
            colors = ["#38bdf8", "#f472b6"]

        # -- header cards + VS
        head_w = QWidget(); head = QHBoxLayout(head_w)
        head.setContentsMargins(0, 0, 0, 0); head.setSpacing(8)
        for i, c in enumerate(cards):
            if i:
                vs = QLabel("VS"); style_text(vs, "muted", 15, "bold")
                vs.setAlignment(Qt.AlignCenter); head.addWidget(vs)
            head.addWidget(self._compare_header(c, mine), 1)
        self._compare_list.addWidget(head_w)

        # -- verdict: attribute wins + fit/value traits
        labels = []
        for c in cards:
            for k in c["attrs"]:
                if k not in labels:
                    labels.append(k)
        wins = [0] * len(cards)
        for k in labels:
            vals = [c["attrs"].get(k) for c in cards]
            nums = [v for v in vals if isinstance(v, (int, float))]
            if nums and len(set(nums)) > 1:
                best = max(nums)
                for i, v in enumerate(vals):
                    if v == best:
                        wins[i] += 1
        grade_rank = {"A+":13,"A":12,"A-":11,"B+":10,"B":9,"B-":8,"C+":7,
                      "C":6,"C-":5,"D+":4,"D":3,"D-":2,"F":1}
        traits = [[] for _ in cards]
        def _award(key, label, reverse=False):
            vals = [key(c) for c in cards]
            best = min(vals) if reverse else max(vals)
            if len(set(vals)) > 1:
                for i, v in enumerate(vals):
                    if v == best:
                        traits[i].append(label)
        _award(lambda c: c["overall"], "better now")
        _award(lambda c: grade_rank.get(c["potential_grade"], 0), "higher ceiling")
        _award(lambda c: c["age"], "younger", reverse=True)
        _award(lambda c: c["salary"], "cheaper", reverse=True)
        _award(lambda c: c["overall"] / max(0.775, c["salary"] / 1e6), "best value")
        top_w = max(wins)
        leaders = [cards[i]["name"] for i, w in enumerate(wins) if w == top_w]
        if len(leaders) == 1:
            verdict = f"{leaders[0]} takes {top_w} of {len(labels)} attributes"
        else:
            verdict = f"Dead even on attributes ({'–'.join(str(w) for w in wins)})"
        trait_txt = "   ·   ".join(
            f"{cards[i]['name'].split()[-1]}: {', '.join(t)}"
            for i, t in enumerate(traits) if t)
        vfr = QFrame(); vfr.setObjectName("tile")
        vl = QHBoxLayout(vfr); vl.setContentsMargins(12, 5, 12, 5); vl.setSpacing(10)
        v1 = QLabel(f"⚖  {verdict}"); style_text(v1, None, 14, "bold")
        vl.addWidget(v1)
        if trait_txt:
            v2 = QLabel(trait_txt); style_text(v2, "muted", 12)
            v2.setMinimumWidth(0)
            v2.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            vl.addWidget(v2, 1)
        self._compare_list.addWidget(vfr)

        # -- season-stat tiles, winner green
        tiles_w = QWidget(); tiles = QHBoxLayout(tiles_w)
        tiles.setContentsMargins(0, 0, 0, 0); tiles.setSpacing(4)
        for key, _v in cards[0]["stats"]:
            vals = [dict(c["stats"]).get(key, "—") for c in cards]
            nums = []
            for v in vals:
                try:
                    nums.append(float(str(v).replace("%", "")))
                except Exception:
                    nums.append(None)
            real = [n for n in nums if n is not None]
            best = (min(real) if key == "GAA" else max(real)) if real else None
            tile = QFrame(); tile.setObjectName("tile")
            tl = QHBoxLayout(tile); tl.setContentsMargins(6, 4, 6, 4); tl.setSpacing(8)
            kl = QLabel(key); style_text(kl, "muted", 10.5, "bold")
            tl.addWidget(kl)
            row = QHBoxLayout(); row.setSpacing(6)
            for i, v in enumerate(vals):
                if i:
                    dash = QLabel("—"); style_text(dash, "muted", 12)
                    row.addWidget(dash)
                lab = QLabel(str(v))
                won = best is not None and nums[i] == best and len(set(real)) > 1
                style_text(lab, "#34d399" if won else None, 14, "bold" if won else None)
                row.addWidget(lab)
            tl.addLayout(row); tl.addStretch()
            tiles.addWidget(tile, 1)
        if any(str(v) not in ("0", "0.000", "0.00", "—")
               for c in cards for _k, v in c["stats"]):
            self._compare_list.addWidget(tiles_w)

        # -- diverging attribute bars (centre labels for 2 players)
        groups = [(g, [k for k, _ in rows]) for g, rows in cards[0]["groups"]]
        grouped = {k for _g, ks in groups for k in ks}
        extra = [k for k in labels if k not in grouped]
        if extra:
            groups.append(("Other", extra))
        n_rows = sum(1 + len(ks) for _g, ks in groups)
        table = QTableWidget(n_rows, 3 if two else len(cards) + 1)
        table.setHorizontalHeaderLabels(
            [cards[0]["name"], "", cards[1]["name"]] if two
            else [""] + [c["name"] for c in cards])
        table.horizontalHeader().setVisible(False)
        table.verticalHeader().setVisible(False)
        table.setShowGrid(False)
        table.setSelectionMode(QTableWidget.NoSelection)
        table.setFocusPolicy(Qt.NoFocus)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        table.setStyleSheet("QTableWidget{background:transparent;border:none;}"
                            "QTableWidget::item{border:none;padding:0;}")
        from PySide6.QtGui import QFont as _QF
        from native_ui.skin import QColor as _QC
        from PySide6.QtWidgets import QHeaderView as _QHV
        hdr = table.horizontalHeader()
        if two:
            hdr.setSectionResizeMode(0, _QHV.Stretch)
            hdr.setSectionResizeMode(1, _QHV.Fixed); table.setColumnWidth(1, 158)
            hdr.setSectionResizeMode(2, _QHV.Stretch)
        else:
            hdr.setSectionResizeMode(0, _QHV.Fixed); table.setColumnWidth(0, 158)
            for i in range(1, len(cards) + 1):
                hdr.setSectionResizeMode(i, _QHV.Stretch)
        r = 0
        for gname, ks in groups:
            table.setRowHeight(r, 11)
            gi = QTableWidgetItem(gname.upper())
            gi.setForeground(_QC("#8b95ab"))
            gf = _QF(); gf.setPixelSize(11); gf.setBold(True); gi.setFont(gf)
            gi.setTextAlignment(Qt.AlignCenter if two else Qt.AlignLeft | Qt.AlignVCenter)
            table.setItem(r, 1 if two else 0, gi)
            r += 1
            for k in ks:
                table.setRowHeight(r, 11)
                vals = [c["attrs"].get(k) for c in cards]
                nums = [v for v in vals if isinstance(v, (int, float))]
                best = max(nums) if nums and len(set(nums)) > 1 else None
                li = QTableWidgetItem(str(k))
                li.setForeground(_QC("#c7d2e8"))
                lf = _QF(); lf.setPixelSize(11); lf.setBold(True); li.setFont(lf)
                li.setTextAlignment(Qt.AlignCenter if two
                                    else Qt.AlignLeft | Qt.AlignVCenter)
                table.setItem(r, 1 if two else 0, li)
                for i, v in enumerate(vals):
                    side = "l" if (two and i == 0) else "r"
                    bar = _VsBar(v, side, best is not None and v == best, colors[i])
                    table.setCellWidget(r, (0 if i == 0 else 2) if two else i + 1, bar)
                r += 1
        table.setFixedHeight(sum(table.rowHeight(i) for i in range(n_rows)) + 4)
        self._compare_list.addWidget(table)
        table.setToolTip("Green bar wins the attribute. Scout belief; "
                         "potential is grade only.")

    def _open_card(self, pid):
        card = player_card_data(self.game, pid)
        if not card:
            modal.warning(self, "Player card", "Player not found in draft pool.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(f"{card['name']} — player card")
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(14, 10, 14, 10); lay.setSpacing(5)
        head = QLabel(f"{card['name']}  ·  {card['position']}  ·  "
                      f"{card.get('ovr_text') or card['overall']} OVR  ·  POT {card['potential_grade']}")
        style_text(head, None, 19, "bold"); lay.addWidget(head)
        sub = QLabel(f"Age {card['age']} · formerly "
                     f"{card['former_team'] or '—'}"
                     + (f" · {card['height']} / {card['weight']}" if card['height'] else "")
                     + (f" · shoots {card['shoots']}" if card['shoots'] else "")
                     + (f" · {card['nationality']}" if card.get('nationality') else ""))
        style_text(sub, "muted", 13); lay.addWidget(sub)
        ident = QLabel(" · ".join(x for x in (
            card.get('archetype'), card.get('personality'),
            (f"ambition: {card['ambition']}" if card.get('ambition')
             else "")) if x and x != "—"))
        style_text(ident, "muted_blue", 12.5, 700); lay.addWidget(ident)
        con = QLabel(f"Contract: {card.get('contract') or _fmt_salary(card['salary'])}")
        con.setWordWrap(True)
        style_text(con, None, 13, "bold"); lay.addWidget(con)
        stats = QLabel(card.get("stats_label", "Last season") + ":   "
                       + "   ".join(f"{k} {v}" for k, v in card["stats"]))
        style_text(stats, None, 15, "bold"); lay.addWidget(stats)
        cols = QHBoxLayout(); cols.setSpacing(18)
        try:
            from native_ui.widgets.attribute_bar import AttributeBar
        except Exception:
            AttributeBar = None
        for gname, rows in card["groups"]:
            col = QVBoxLayout(); col.setSpacing(3)
            gl = QLabel(sentence(gname)); style_text(gl, "muted", 12, "bold")
            col.addWidget(gl)
            for label, val in rows:
                if AttributeBar is not None:
                    col.addWidget(AttributeBar(label, val, compact=True))
                else:
                    col.addWidget(QLabel(f"{label}: {val}"))
            cols.addLayout(col, 1)
        lay.addLayout(cols)
        note = QLabel("Attributes shown as your scouts believe them; "
                      "potential is grade only.")
        style_text(note, "muted", 12); lay.addWidget(note)
        btns = QHBoxLayout(); btns.addStretch()
        qb = QPushButton("Queue")
        qb.clicked.connect(lambda: (self._on_queue("add", card["id"]), dlg.accept()))
        btns.addWidget(qb)
        cmp_b = QPushButton("Compare")
        cmp_b.clicked.connect(lambda: (dlg.accept(), self._toggle_compare(card["id"])))
        btns.addWidget(cmp_b)
        close = QPushButton("Close"); close.setObjectName("primary-btn")
        close.clicked.connect(dlg.accept); btns.addWidget(close)
        lay.addLayout(btns)
        self._card_dialog = dlg
        dlg.adjustSize()  # sized to content: no half-empty bottom
        dlg.show()  # non-modal: draft room stays visible behind card

    def _on_queue(self, action, pid):
        err = queue_action(self.game, action, pid)
        if err:
            modal.warning(self, "Queue", str(err))
        self.refresh()

    def _on_auto(self):
        err = auto_pick_user(self.game)
        if err:
            modal.warning(self, "Auto-pick", str(err))
        else:
            self._reset_pace_grid()
        self.refresh()

    def _on_undo(self):
        err = undo_last_user_pick(self.game)
        if err: modal.warning(self, "Undo", str(err))
        else: self._reset_pace_grid()
        self.refresh()

    def _on_trade(self, overall):
        err = trade_pick_swap(self.game, overall)
        if err: modal.warning(self, "Trade", str(err))
        self.refresh()

    def _timer_tick(self):
        if self._timer_left is None:
            self._pick_timer.stop(); return
        self._timer_left -= 1
        if self._timer_left <= 0:
            self._timer_left = None
            self._pick_timer.stop()
            self._on_auto()
        else:
            # Only the clock changed: a full refresh re-read the whole pool.
            self._show_time_left()

    def _show_time_left(self):
        self._count_lbl.setText(
            f"{getattr(self, '_count_base', '')} · ⏱ {self._timer_left}s")

    def _on_begin(self):
        confirm = modal.question(
            self, "Begin fantasy draft",
            "Begin the fantasy draft? Every NHL roster will be emptied "
            "into one draft pool (a safety checkpoint is taken first).",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if confirm != QMessageBox.Yes:
            return
        self._btn_begin.setEnabled(False)
        self._btn_begin.setText("Starting…")
        err = begin_fantasy_draft(self.game)
        self._btn_begin.setEnabled(True)
        self._btn_begin.setText("Begin Draft")
        if err:
            modal.warning(self, "Draft failed", str(err))
        else:
            self._reset_pace_grid()
        self.refresh()  # pauses on pick #1; GM advances

    def _on_advance(self, whole=False, step=False):
        if whole:
            confirm = modal.question(
                self, "Sim rest of draft",
                "Sim the rest of the draft? Your club will auto-pick.",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if confirm != QMessageBox.Yes:
                return
        err = advance_fantasy_draft(self.game, whole=whole, step=step)
        if err:
            modal.warning(self, "Draft failed", str(err))
        else:
            self._reset_pace_grid()
        self.refresh()

    def _on_draft(self, pid):
        err = make_fantasy_pick(self.game, pid)
        if err:
            modal.warning(self, "Pick failed", str(err))
        else:
            self._reset_pace_grid()
        self.refresh()
