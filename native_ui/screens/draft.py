"""Entry draft war room: native Qt port of the web UI draft page.

Ports web_ui/templates/draft.html + web_ui/screens/draft.py +
web_ui/static/js/draft.js. Calls the game object DIRECTLY -- no Flask,
no HTTP, no command queue.

Game methods / engine functions used (all real, same as the web bridge):
  - league.entry_draft_session (EntryDraftSession: slots, picks,
    current_pick, year, is_complete(), record_pick(), sync_owners_...)
  - league.draft_prospects, team.prospects, team.roster, league.teams
  - league.draft_day_deals, league.draft_grades_history, league.stamp_draft_rights
  - draft_night.ticker_line, pick_slot_value, drafted_player_value,
    draft_grades, grade_color, ai_select_prospect, stable_draft_seed
  - draft_stories.assign_headline_storylines, season_beats
  - draft_day_trades: _round1_order, _draft_board, _is_human,
    _priority_of, _priority_name, _trade_up_target, _owned_picks,
    _build_trade_up_offer, _call_why_lines, _pos_of, _sync_pick_lists
  - scouting.consensus_range
  - trade_engine.ai_consider_trade, execute_trade, asset_label,
    asset_value, pick_trade_value, CompletedTrade
  - gm.trade_history, gm.user_team, gm.league, gm.current_date
  - app.add_news

MP fantasy-draft contract (see native_ui/MP_FANTASY_DRAFT_BUG.md):
  this screen is the single-player ENTRY draft only. It never reads or
  writes ``pending_fantasy_draft`` -- that flag belongs to the fantasy
  draft flow and must stay untouched.
"""

from native_ui.safe import safe_call
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QPushButton, QScrollArea, QTabWidget, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)
from PySide6.QtCore import Qt, QTimer

from .base import BaseScreen, clear_layout, draft_people_row, set_draft_row_selected
from ..widgets.attribute_bar import AttributeBar

# --- hoisted: formerly function-level imports (PyInstaller-safe) ---
import logging
import re

_logger = logging.getLogger(__name__)
import random as _random
import draft_night as _dn
import draft_stories as _ds
import trade_engine as _te
import draft_day_trades as _ddt
import scouting as _scmod
from game_classes import DraftPick
from PySide6.QtGui import QBrush, QColor
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_text



# ---------------------------------------------------------------------------
# helpers (ported from web_ui/screens/draft.py, Flask removed)
# ---------------------------------------------------------------------------

def _resolve_gm(game):
    return safe_call(lambda: getattr(game, "game_manager", None), context="draft/get_game_manager") or game


def _user_team(game):
    gm = _resolve_gm(game)
    return (safe_call(lambda: gm.user_team, context="draft/load_user_team")
            or safe_call(lambda: getattr(game, "user_team", None), context="draft/get_user_team"))


def _league(game):
    gm = _resolve_gm(game)
    return (safe_call(lambda: gm.league, context="draft/load_league")
            or safe_call(lambda: getattr(game, "league", None), context="draft/get_league"))


def _team_name(t):
    if isinstance(t, str):
        return t
    return safe_call(lambda: getattr(t, "team_name", str(t)), "?", context="draft/get_team_name") or "?"


def _player_ovr(p, team=None):
    """Scout-belief overall for the perceiving (user) club -- never the
    sealed true overall, and fail-closed to the prior centre on error
    (pass-2 lane C: the draft board sorted/displayed true OVR)."""
    try:
        from scouting_profiles import belief_overall_fail_closed
        return int(round(belief_overall_fail_closed(p, team=team)))
    except Exception:
        return 70


def _perceived_grade(p, team=None):
    """User club's potential-grade belief (own report/entry, else
    public consensus; never sealed truth)."""
    try:
        from scouting_profiles import perceived_potential_grade
        return perceived_potential_grade(p, team=team) or "?"
    except Exception:
        return str(getattr(p, "potential_grade", "?") or "?")


def _ovr_text(p, team=None):
    """Fogged OVR display (range around the belief centre; exact
    only when belief confidence is total). The centre in
    ``overall`` is a sort key, never a display value."""
    try:
        from .fog_display import ovr_estimate
        return ovr_estimate(p, team)[0]
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)
        return str(_player_ovr(p, team))


def _pot_text(p, team=None):
    try:
        from .fog_display import pot_band
        return pot_band(p, team=team)[0]
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)
        return _perceived_grade(p, team)


def _identity(p, game=None):
    """PD-09/08/03: archetype/personality/ambition + nationality/
    junior league + contract summary, fog-safe public labels via
    fantasy_draft's shared helpers. Never raises."""
    try:
        from .fantasy_draft import contract_info, identity_info, season_year_of
        ci = contract_info(p, season_year_of(game) if game is not None else 0)
        return {**identity_info(p), "contract": ci["summary"],
                "contract_short": ci["short"],
                "contract_years": ci["years"], "salary": ci["salary"]}
    except Exception:
        _logger.exception("draft identity failed")
        return {"archetype": "—", "personality": "", "ambition": "",
                "ambition_key": "", "nationality": "",
                "junior_league": "", "contract": "",
                "contract_short": "", "contract_years": 0, "salary": 0}


def _prospect_pos(p):
    """Position string from primary_position enum or position attr."""
    try:
        pp = getattr(p, "primary_position", None)
        if pp is not None:
            v = getattr(pp, "value", None) or str(pp)
            v = str(v).split(".")[-1].replace("RIGHT_", "R").replace(
                "LEFT_", "L").replace("_DEFENSE", "D").replace(
                "_WING", "W").replace("CENTER", "C").replace("GOALIE", "G")
            return v
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)
    return safe_call(lambda: str(getattr(p, "primary_position", "?") or "?"), "?", context="draft/get_primary_position")


def _session(game):
    league = _league(game)
    return safe_call(lambda: getattr(league, "entry_draft_session", None), context="draft/get_entry_draft_session")


def _prospect_index(league):
    """Every draftable prospect by id: live class + drafted ones on team
    lists (mirrors EntryDraftSession._prospect_index, read-only)."""
    idx = {}
    for p in safe_call(lambda: list(getattr(league, "draft_prospects", None)
                                or []), [], context="draft/load_draft_prospects") or []:
        try:
            pid = getattr(p, "id", None)
            if pid is not None:
                idx.setdefault(pid, p)
        except Exception:
            continue
    for t in safe_call(lambda: list(getattr(league, "teams", None) or []), [], context="draft/load_teams") \
            or []:
        for attr in ("prospects", "roster", "ahl_roster"):
            for p in safe_call(lambda: list(getattr(t, attr, None) or []),
                           [], context="draft/load_t_attr") or []:
                try:
                    pid = getattr(p, "id", None)
                    if pid is not None:
                        idx.setdefault(pid, p)
                except Exception:
                    continue
    return idx


def get_draft_state(game):
    """Serialize the entry draft session for the board (port of the web
    get_draft_state, reading native objects directly)."""
    gm = _resolve_gm(game)
    league = safe_call(lambda: gm.league, context="draft/load_league") or safe_call(lambda: game.league, context="draft/load_league")
    team = safe_call(lambda: gm.user_team, context="draft/load_user_team") or safe_call(lambda: game.user_team, context="draft/load_user_team")
    if league is None:
        return {"active": False}

    session = safe_call(lambda: getattr(league, "entry_draft_session", None), context="draft/get_entry_draft_session")
    if session is None or safe_call(lambda: bool(session.is_complete()), True, context="draft/get_is_complete"):
        return {"active": False}

    year = safe_call(lambda: int(getattr(session, "year", 0) or 0), 0, context="draft/get_year")
    slots = safe_call(lambda: list(getattr(session, "slots", None) or []), [], context="draft/load_slots") \
        or []
    picks = safe_call(lambda: list(getattr(session, "picks", None) or []), [], context="draft/load_picks") \
        or []
    cur_idx = safe_call(lambda: int(getattr(session, "current_pick", 0) or 0), 0, context="draft/get_current_pick")
    user_name = safe_call(lambda: getattr(team, "team_name", ""), "", context="draft/get_team_name") or ""

    pick_by_overall = {}
    for p in picks:
        try:
            pick_by_overall[int(p.get("overall", -1))] = p
        except Exception:
            continue

    prospects = _prospect_index(league)

    def _to_prospect(p):
        return {
            "id": safe_call(lambda: str(getattr(p, "id", id(p))), context="draft/get_id"),
            "name": safe_call(lambda: getattr(p, "full_name", "?"), context="draft/get_full_name"),
            "position": _prospect_pos(p),
            "age": safe_call(lambda: int(getattr(p, "age", 0) or 0), context="draft/get_age"),
            "overall": _player_ovr(p, team),
            "ovr_text": _ovr_text(p, team),
            **_identity(p, game),
        }

    board = []
    rounds = set()
    for s in slots:
        try:
            overall = int(s.get("overall", 0) or 0)
            rnd = int(s.get("round", 0) or 0)
            rounds.add(rnd)
            owner = str(s.get("owner", "") or "")
            rec = pick_by_overall.get(overall)
            prospect = None
            if rec is not None:
                prospect = prospects.get(rec.get("player_id"))
            board.append({
                "overall": overall,
                "round": rnd,
                "owner": owner,
                "is_user_pick": bool(user_name and owner == user_name),
                "is_current": overall == cur_idx + 1,
                "made": rec is not None,
                "team": str(rec.get("team", "")) if rec is not None else None,
                "prospect": _to_prospect(prospect)
                if prospect is not None else None,
            })
        except Exception:
            continue

    made_count = len(pick_by_overall)
    user_picks = sorted(
        [b["overall"] for b in board if b["is_user_pick"] and not b["made"]])
    return {
        "active": True,
        "year": year,
        "current_overall": cur_idx + 1,
        "total_slots": len(board),
        "made_count": made_count,
        "rounds": sorted(rounds),
        "user_picks": user_picks,
        "board": board,
    }


def available_prospects(game):
    """Draftable prospects not yet picked (port of _available_prospects)."""
    league = _league(game)
    if league is None:
        return []
    session = _session(game)
    picked_ids = set()
    if session is not None:
        for p in (safe_call(lambda: list(getattr(session, "picks", None)
                                     or []), [], context="draft/load_picks") or []):
            try:
                picked_ids.add(str(p.get("player_id")))
            except Exception:
                _logger.debug("suppressed exception", exc_info=True)
    prospects = safe_call(lambda: list(getattr(league, "draft_prospects",
                                          None) or []), [], context="draft/load_draft_prospects") or []
    _ut = _user_team(game)
    out = []
    for p in prospects:
        try:
            pid = str(getattr(p, "id", ""))
            if pid in picked_ids:
                continue
            from .fog_display import ovr_estimate, pot_band
            out.append({
                "id": pid,
                "name": safe_call(lambda: getattr(p, "full_name", "?"), "?", context="draft/get_full_name"),
                "position": _prospect_pos(p),
                "age": safe_call(lambda: int(getattr(p, "age", 0) or 0), 0, context="draft/get_age"),
                "overall": _player_ovr(p, _ut),
                # Fogged display: range + band, never an exact-
                # looking prospect OVR/POT (overall above is the
                # belief centre, kept for sorting only).
                "ovr_text": ovr_estimate(p, _ut)[0],
                "potential": _perceived_grade(p, _ut),
                "pot_text": pot_band(p, team=_ut)[0],
                **_identity(p, game),
            })
        except Exception:
            continue
    try:
        out.sort(key=lambda d: d.get("overall", 0), reverse=True)
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)
    return out


def filter_prospects(prospects, pos, q, archetype="", ambition="",
                     personality=""):
    out = prospects
    if pos != "All":
        out = [p for p in out
               if (p.get("position") or "").upper() == pos
               or (pos == "D" and (p.get("position") or "").upper()
                   in ("LD", "RD"))
               or (pos == "W" and (p.get("position") or "").upper()
                   in ("LW", "RW"))]
    if archetype:
        out = [p for p in out if p.get("archetype") == archetype]
    if ambition:
        out = [p for p in out if p.get("ambition_key") == ambition]
    if personality:
        out = [p for p in out if p.get("personality") == personality]
    q = (q or "").strip().lower()
    if q:
        def _hay(p):
            return " ".join(str(p.get(k) or "") for k in (
                "name", "archetype", "personality", "ambition",
                "nationality", "junior_league")).lower()
        out = [p for p in out if q in _hay(p)]
    return out


def scout_report(game, pid):
    """Scout report for one prospect (port of api_draft_scout_report)."""
    league = _league(game)
    if league is None:
        return {"error": "no game"}
    target = None
    for q in (safe_call(lambda: list(getattr(league, "draft_prospects",
                                        None) or []), [], context="draft/load_draft_prospects") or []):
        if str(getattr(q, "id", "")) == str(pid):
            target = q
            break
    if target is None:
        return {"error": "prospect not found"}
    _ut = _user_team(game)
    attrs = {}
    for a in ("shooting_accuracy", "shooting_power", "passing", "skating",
              "checking", "defensive_awareness", "offensive_awareness",
              "strength", "hockey_iq"):
        try:
            # Scout-belief attribute read, not the sealed true value.
            from scouting_profiles import displayed_attribute
            attrs[a] = int(round(displayed_attribute(target, a, _ut)))
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
    return {
        "id": str(pid),
        "name": safe_call(lambda: getattr(target, "full_name", "?"), "?", context="draft/get_full_name"),
        "position": _prospect_pos(target),
        "age": safe_call(lambda: int(getattr(target, "age", 0) or 0), 0, context="draft/get_age"),
        "overall": _player_ovr(target, _ut),
        "ovr_text": _ovr_text(target, _ut),
        "potential": _perceived_grade(target, _ut),
        "pot_text": _pot_text(target, _ut),
        "attributes": attrs,
        "report": safe_call(lambda: getattr(target, "scout_report", "") or "",
                        "", context="draft/get_scout_report"),
        "strengths": safe_call(lambda: list(getattr(target, "strengths",
                                               None) or []), [], context="draft/load_strengths") or [],
        "weaknesses": safe_call(lambda: list(getattr(target, "weaknesses",
                                                None) or []), [], context="draft/load_weaknesses") or [],
        **_identity(target, game),
    }


# --- engine mutations (ports of the bridge command ops; in native Qt the
# game object is called directly -- the command queue only existed for
# the Flask thread boundary) ----------------------------------------------

def do_draft_pick(game, pid):
    """User drafts a prospect (desktop windows.py execute_pick parity).

    Only valid when the user's club is on the clock: records the pick,
    advances the cursor, moves the prospect to the club's prospect list
    and stamps draft rights.
    """
    try:
        league = _league(game)
        team = _user_team(game)
        session = _session(game)
        if league is None or team is None or session is None or not pid:
            return False, "Draft is not active."
        cur = int(getattr(session, "current_pick", 0) or 0)
        overall = cur + 1
        tname = getattr(team, "team_name", "")
        # The on-clock pick must belong to the user.
        owner = None
        for s in (getattr(session, "slots", None) or []):
            try:
                if int(s.get("overall", 0) or 0) == overall:
                    owner = s.get("owner")
                    break
            except Exception:
                continue
        if owner != tname:
            return False, "It's not your pick -- you can only draft " \
                          "when you're on the clock."
        # Find the prospect object.
        prospect = None
        for q in list(getattr(league, "draft_prospects", None) or []):
            if str(getattr(q, "id", "")) == str(pid):
                prospect = q
                break
        if prospect is None:
            return False, "Prospect is no longer available."
        if not session.record_pick(overall, tname, pid):
            return False, "That pick was already made."
        session.current_pick = overall
        try:
            getattr(league, "draft_prospects").remove(prospect)
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        try:
            plist = getattr(team, "prospects", None)
            if plist is None:
                team.prospects = []
                plist = team.prospects
            plist.append(prospect)
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        try:
            league.stamp_draft_rights(prospect, tname,
                                      int(getattr(session, "year", 0) or 0))
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        try:
            prospect.draft_reentry_from = ""
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        return True, f"{tname} select {getattr(prospect, 'full_name', '?')} " \
                     f"#{overall} overall."
    except Exception as e:
        return False, f"Draft failed: {e}"


def _ranked_available(avail):
    """Available prospects best-first.  ``draft_ranking`` is
    higher=better (draft_night conductor + buzz board both sort
    descending); a missing ranking sorts last, never first."""
    def _key(q):
        try:
            return float(getattr(q, "draft_ranking", 0) or 0)
        except (TypeError, ValueError):
            return 0.0
    return sorted(avail, key=_key, reverse=True)


def do_sim_pick(game):
    """AI auto-picks for the current slot (port of the draft_sim_pick op).

    Fresh-audit lane B: this sorted ``draft_ranking`` ASCENDING and
    passed ``team_board=None, needs=None, round_num=1``, so
    ai_select_prospect's top-12 candidate pool was the WORST twelve
    available in every round -- AI inflow was the bottom of the class.
    Now: descending ranking, the slot's real round, the club's needs
    (trade_engine.team_needs, as the conductor does), its cached draft
    board when one exists (else ai_select_prospect's documented
    consensus fallback), franchise priority, and the dynamic-need
    ``drafted`` list from picks already made.
    """
    try:
        league = _league(game)
        session = _session(game)
        if league is None or session is None:
            return False, "Draft is not active."
        cur = int(getattr(session, "current_pick", 0) or 0)
        overall = cur + 1
        slots = list(getattr(session, "slots", None) or [])
        owner = None
        round_num = None
        slot_round = {}
        for s in slots:
            try:
                slot_round[int(s.get("overall", 0))] = int(
                    s.get("round", 0) or 0)
                if int(s.get("overall", 0)) == overall:
                    owner = s.get("owner")
                    round_num = int(s.get("round", 0) or 0) or None
            except Exception:
                continue
        if not round_num:
            # No round on the slot: derive from pick number and the
            # league size rather than pretending it is round 1.
            try:
                per_round = max(1, len(list(
                    getattr(league, "teams", None) or [])) or 32)
            except Exception:
                per_round = 32
            round_num = min(7, (overall - 1) // per_round + 1)
        picked = set()
        for p in list(getattr(session, "picks", None) or []):
            try:
                picked.add(str(p.get("player_id")))
            except Exception:
                _logger.debug("suppressed exception", exc_info=True)
        avail = [q for q in list(getattr(league, "draft_prospects",
                                        None) or [])
                 if str(getattr(q, "id", "")) not in picked]
        if not avail or not owner:
            return False, "No prospects available."
        oteam = None
        for t in list(getattr(league, "teams", None) or []):
            if getattr(t, "team_name", "") == owner:
                oteam = t
                break
        if oteam is None:
            return False, "Owning team not found."
        pick = None
        avail_sorted = _ranked_available(avail)
        try:
            # Club context, mirroring the draft_night conductor.
            needs = []
            try:
                needs = _te.team_needs(oteam) or []
            except Exception:
                _logger.exception(
                    "do_sim_pick: team_needs failed for %s", owner)
            board = None
            for _src in (session, league):
                for _attr in ("draft_boards", "team_boards", "boards"):
                    _boards = getattr(_src, _attr, None)
                    if isinstance(_boards, dict) and _boards.get(owner):
                        board = _boards[owner]
                        break
                if board:
                    break
            priority = None
            try:
                priority = _ddt._priority_of(
                    oteam, getattr(game, "ai_manager", None)
                    or getattr(_resolve_gm(game), "ai_manager", None))
            except Exception:
                priority = None
            # Dynamic need pivot: (position, round) this club already
            # drafted, from the session's made picks.
            drafted = []
            try:
                _idx = _prospect_index(league)
                for p in list(getattr(session, "picks", None) or []):
                    if str(p.get("team") or p.get("owner") or "") != owner:
                        continue
                    _pl = _idx.get(p.get("player_id")) or _idx.get(
                        str(p.get("player_id")))
                    if _pl is None:
                        continue
                    drafted.append((
                        _prospect_pos(_pl),
                        slot_round.get(int(p.get("overall", 0) or 0),
                                       round_num)))
            except Exception:
                _logger.exception("do_sim_pick: drafted list failed")
                drafted = []
            rnd = _random.Random()
            # Returns (selected, reach, steal) -- the web op assigned the
            # raw tuple and recorded an empty player_id; unpack it like
            # the desktop conductor does.
            res = _dn.ai_select_prospect(
                oteam, avail_sorted, board, needs, round_num,
                priority, rnd, overall=overall, drafted=drafted or None)
            pick = res[0] if isinstance(res, tuple) else res
        except Exception:
            _logger.exception(
                "do_sim_pick: ai_select_prospect failed for %s #%d; "
                "falling back to best-ranked available", owner, overall)
            pick = None
        if pick is None:
            # Best consensus ranking -- never the sealed true overall
            # the old fallback sorted by.
            pick = avail_sorted[0] if avail_sorted else None
        if pick is None:
            return False, "No prospects available."
        pid = str(getattr(pick, "id", ""))
        session.record_pick(overall, owner, pid)
        session.current_pick = overall
        try:
            getattr(league, "draft_prospects").remove(pick)
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        try:
            plist = getattr(oteam, "prospects", None)
            if plist is None:
                oteam.prospects = []
                plist = oteam.prospects
            plist.append(pick)
        except Exception:
            _logger.exception("do_sim_pick: adding pick to prospects "
                              "failed for %s", owner)
        # Mirror the user-pick/conductor path: stamp draft rights and
        # clear re-entry, or the prospect is invisible to the planner
        # and signing logic that key off rights_team.
        try:
            league.stamp_draft_rights(
                pick, owner, int(getattr(session, "year", 0) or 0))
        except Exception:
            _logger.exception("do_sim_pick: stamp_draft_rights failed "
                              "for %s", owner)
        try:
            pick.draft_reentry_from = ""
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        return True, f"{owner} select " \
                     f"{getattr(pick, 'full_name', '?')} #{overall}."
    except Exception as e:
        return False, f"Sim pick failed: {e}"

def buzz_items(game):
    """Draft buzz ticker (port of api_draft_buzz): pick drama from real
    made picks, engine headline storylines + monthly beats over real
    prospects (deterministic RNG pinned + restored), and a read-only
    steal watch. Never mutates league state."""
    league = _league(game)
    if league is None:
        return []
    prospects = safe_call(lambda: list(getattr(league, "draft_prospects",
                                          None) or []), [], context="draft/load_draft_prospects") or []
    session = _session(game)
    year = safe_call(lambda: int(getattr(session, "year", 0) or 0), 0, context="draft/get_year")
    if not year:
        year = safe_call(lambda: int(getattr(league, "season_year", 0) or 0),
                     0, context="draft/get_season_year")
        year = year + 1 if year else 0
    items = []

    def _rank_score(p):
        try:
            return float(getattr(p, "draft_ranking", 0) or 0)
        except (TypeError, ValueError):
            return 0.0

    board_pos = {}
    for i, p in enumerate(sorted(prospects, key=_rank_score,
                                 reverse=True), 1):
        try:
            pid = getattr(p, "id", None)
            if pid is not None:
                board_pos.setdefault(str(pid), i)
        except Exception:
            continue

    # 1. Live pick drama from picks actually made (engine ticker lines).
    slot_round = {}
    for s in (safe_call(lambda: list(getattr(session, "slots", None) or []),
                    [], context="draft/load_slots") or []):
        try:
            slot_round[int(s.get("overall", 0) or 0)] = int(
                s.get("round", 0) or 0)
        except Exception:
            continue
    pidx = _prospect_index(league)
    made = []
    for p in (safe_call(lambda: list(getattr(session, "picks", None) or []),
                    [], context="draft/load_picks") or []):
        try:
            made.append((int(p.get("overall", 0) or 0), p))
        except Exception:
            continue
    made.sort()
    trng = _random.Random(_dn.stable_draft_seed(year, "ticker"))
    for overall, p in made[-12:]:
        try:
            player = pidx.get(p.get("player_id"))
            if player is None:
                continue
            team = str(p.get("team", "") or "")
            proj = board_pos.get(str(getattr(player, "id", "")))
            diff = (proj - overall) if proj else 0
            reach, steal = diff >= 10, diff <= -10
            kind = ("reach" if reach else
                    "steal" if steal else
                    "milestone" if overall <= 3 and abs(diff) <= 2 else
                    "pick")
            rnd = slot_round.get(overall) or ((overall - 1) // 32 + 1)
            items.append({
                "kind": kind,
                "title": "Reach Alert" if reach else
                         "Steal Watch" if steal else "Pick #%d" % overall,
                "text": _dn.ticker_line(overall, team, player, rnd,
                                        reach=reach, steal=steal, rng=trng),
                "prospect_id": str(getattr(player, "id", "")),
                "team": team,
                "overall": overall,
            })
        except Exception:
            continue
    items.reverse()

    # 2 + 3. Engine chatter over real prospects (RNG pinned + restored).
    state = _random.getstate()
    try:
        _random.seed(_dn.stable_draft_seed(year, "buzz"))
        try:
            for s in (_ds.assign_headline_storylines(prospects, year)
                      or []):
                items.append({
                    "kind": "headline",
                    "title": str(s.get("title", "")),
                    "text": str(s.get("text", "")),
                    "prospect_id": (str(s.get("prospect_id"))
                                    if s.get("prospect_id") is not None
                                    else None),
                    "tags": list(s.get("tags", []) or []),
                })
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        try:
            gm = _resolve_gm(game)
            d = safe_call(lambda: gm.current_date, context="draft/load_current_date")
            try:
                month = int(getattr(d, "month", 6) or 6)
            except Exception:
                month = 6
            beats_month = month if 1 <= month <= 6 else 6
            for s in (_ds.season_beats(prospects, year, beats_month)
                      or []):
                items.append({
                    "kind": "beat",
                    "title": str(s.get("title", "")),
                    "text": str(s.get("text", "")),
                    "prospect_id": (str(s.get("prospect_id"))
                                    if s.get("prospect_id") is not None
                                    else None),
                    "tags": list(s.get("tags", []) or []),
                })
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
    finally:
        _random.setstate(state)

    # 4. Steal watch (read-only: late-round picks with exploded potential).
    try:
        _steal_grades = {"B+", "A-", "A", "A+"}
        found = []
        teams = safe_call(lambda: list(getattr(league, "teams", None)
                                  or []), [], context="draft/load_teams") or []
        for t in teams:
            pool = []
            for attr in ("roster", "prospects"):
                pool += safe_call(lambda: list(getattr(t, attr, None)
                                          or []), [], context="draft/load_t_attr") or []
            for p in pool:
                try:
                    dround = int(getattr(p, "draft_round", 0) or 0)
                    if dround < 4:
                        continue
                    if int(getattr(p, "age", 99) or 99) > 26:
                        continue
                    grade = (getattr(p, "potential_grade", "") or "").strip()
                    if grade not in _steal_grades:
                        continue
                    if float(getattr(p, "draft_hype", 100) or 100) > 45:
                        continue
                    dyear = safe_call(lambda: int(getattr(
                        p, "drafted_year", 0) or 0), 0, context="draft/get_drafted_year")
                    found.append((dround, p, dyear, grade))
                except Exception:
                    continue
        _grade_order = {"B+": 0, "A-": 1, "A": 2, "A+": 3}
        found.sort(key=lambda x: (-x[0], _grade_order.get(x[3], 0)),
                   reverse=False)
        for dround, p, dyear, grade in found[:3]:
            name = safe_call(lambda: getattr(p, "full_name", "?"), "?", context="draft/get_full_name")
            when = ("round %d of the %s draft" % (dround, dyear)
                    if dyear else "round %d" % dround)
            items.append({
                "kind": "steal",
                "title": "Steal Watch: %s" % name,
                "text": ("%s, taken in %s, has developed into a "
                         "%s-potential player -- the Datsyuk story nobody "
                         "saw coming." % (name, when, grade)),
                "prospect_id": str(getattr(p, "id", "")),
                "tags": ["draft", "steal"],
            })
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)
    return items


def trade_feed(game):
    """Draft-day trade feed from league.draft_day_deals, newest first."""
    league = _league(game)
    gm = _resolve_gm(game)
    if league is None:
        return []
    deals = safe_call(lambda: list(getattr(league, "draft_day_deals",
                                      None) or []), [], context="draft/load_draft_day_deals") or []

    date_by_summary = {}
    try:
        for ct in (safe_call(lambda: list(getattr(gm, "trade_history",
                                             None) or []), [], context="draft/load_trade_history") or []):
            s = safe_call(lambda: str(getattr(ct, "summary", "") or ""), "", context="draft/get_summary")
            d = safe_call(lambda: str(getattr(ct, "date", "") or ""), "", context="draft/get_date")
            if s:
                date_by_summary.setdefault(s, d)
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)

    team_names = []
    for t in (safe_call(lambda: list(getattr(league, "teams", None)
                                or []), [], context="draft/load_teams") or []):
        n = safe_call(lambda: str(getattr(t, "team_name", "") or ""), "", context="draft/get_team_name")
        if n:
            team_names.append(n)

    out = []
    for raw in reversed(deals[-50:]):
        try:
            text = str(raw or "").strip()
            if not text:
                continue
            kind = "rumor" if text.upper().startswith("RUMOR") else "deal"
            text = re.sub(r"^(DRAFT TRADE|RUMOR)\s*:\s*", "", text,
                          flags=re.I)
            year = None
            dd = (date_by_summary.get("DRAFT TRADE: " + text)
                  or date_by_summary.get(text))
            if dd:
                m = re.search(r"(\d{4})", dd)
                if m:
                    year = int(m.group(1))
            involved = sorted([n for n in team_names if n in text],
                              key=len, reverse=True)
            out.append({"text": text, "year": year, "teams": involved,
                        "kind": kind})
        except Exception:
            continue
    return out


def draft_grades(game):
    """Draft grades: live projection while underway, else persisted final
    grades from the newest completed draft (port of api_draft_grades)."""
    league = _league(game)
    if league is None:
        return {"source": "none", "year": None, "grades": []}
    session = _session(game)
    complete = (safe_call(lambda: bool(session.is_complete()), True, context="draft/get_is_complete")
                if session else True)
    picks = safe_call(lambda: list(getattr(session, "picks", None)
                               or []), [], context="draft/load_picks") or []
    year = safe_call(lambda: int(getattr(session, "year", 0) or 0), 0, context="draft/get_year")
    if not year:
        year = safe_call(lambda: int(getattr(league, "season_year", 0) or 0),
                     0, context="draft/get_season_year")
        year = year + 1 if year else 0

    def _grade_entry(team, grade, ratio, detail):
        return {"name": team, "grade": grade,
                "color": _dn.grade_color(grade),
                "score": round(float(ratio), 3), "picks": detail or []}

    # Live projection: draft underway and picks have been made.
    if session is not None and not complete and picks:
        pidx = _prospect_index(league)
        slot_round = {}
        for s in (safe_call(lambda: list(getattr(session, "slots", None)
                                     or []), [], context="draft/load_slots") or []):
            try:
                slot_round[int(s.get("overall", 0) or 0)] = int(
                    s.get("round", 0) or 0)
            except Exception:
                continue
        picks_made = []
        detail = {}
        for p in picks:
            try:
                overall = int(p.get("overall", 0) or 0)
                team = str(p.get("team", "") or "")
                player = pidx.get(p.get("player_id"))
                if player is None or not team:
                    continue
                picks_made.append((team, overall, player))
                exp = _dn.pick_slot_value(overall)
                act = _dn.drafted_player_value(player)
                detail.setdefault(team, []).append({
                    "overall": overall,
                    "round": slot_round.get(overall)
                    or ((overall - 1) // 32 + 1),
                    "player": safe_call(lambda: getattr(player, "full_name",
                                                   "?"), "?", context="draft/get_full_name"),
                    "player_id": str(getattr(player, "id", "")),
                    "expected": exp,
                    "value": act,
                    "delta": act - exp,
                })
            except Exception:
                continue
        grades = _dn.draft_grades(picks_made)
        rows = [_grade_entry(t, g, r,
                             sorted(detail.get(t, []),
                                    key=lambda d: d["overall"]))
                for t, g, r in grades]
        return {"source": "live", "year": year or None,
                "note": "Projected -- draft in progress. Grades update "
                        "with every pick.",
                "grades": rows}

    # Final: newest completed draft from the persisted history.
    hist = safe_call(lambda: dict(getattr(league, "draft_grades_history",
                                     None) or {}), {}, context="draft/load_draft_grades_history") or {}
    years = []
    for k in hist.keys():
        try:
            years.append(int(k))
        except (TypeError, ValueError):
            continue
    if years:
        y = max(years)
        rows = []
        for entry in (hist.get(str(y)) or []):
            try:
                t, g, r = entry[0], entry[1], float(entry[2])
                rows.append(_grade_entry(str(t), str(g), r, []))
            except Exception:
                continue
        return {"source": "final", "year": y, "grades": rows}
    return {"source": "none", "year": None, "grades": []}


def trade_pick_info(game):
    """Trade-this-pick dialog data (port of api_draft_trade_pick_info).

    Uses real DraftPick objects where the session journal can resolve
    them (session.materialize_order), falling back to slot-value curve
    valuations exactly like the web dialog.
    """
    league = _league(game)
    team = _user_team(game)
    session = _session(game)
    state = get_draft_state(game)
    if league is None or session is None or not state.get("active"):
        return {"can_trade": False, "reason": "No draft active."}
    cur = state.get("current_overall")
    board = state.get("board", [])
    cur_row = next((b for b in board if b.get("overall") == cur), None)
    user_name = safe_call(lambda: getattr(team, "team_name", ""), "", context="draft/get_team_name") or ""
    if cur_row is None or cur_row.get("owner") != user_name:
        return {"can_trade": False,
                "reason": "Not your pick -- you can only trade your own "
                          "pick.",
                "owner": cur_row.get("owner") if cur_row else None,
                "overall": cur}

    # Real DraftPick objects by overall, for ai_consider_trade parity.
    dp_by_overall = {}
    try:
        for rnd, tm, dp in session.materialize_order(league):
            if dp is not None:
                pid = safe_call(lambda: str(getattr(dp, "id", "")), "", context="draft/get_id")
                for s in (getattr(session, "slots", None) or []):
                    if str(s.get("pick_id") or "") == pid:
                        dp_by_overall[int(s.get("overall", 0) or 0)] = dp
                        break
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)

    class _SlotPick:
        def __init__(self, slot):
            self._slot = slot
            self.current_team = slot.get("owner")

    rnd = cur_row.get("round", 0)
    partners = []
    for b in board:
        try:
            if b.get("made") or b.get("overall", 0) <= (cur or 0):
                continue
            pname = b.get("owner", "")
            if not pname or pname == user_name:
                continue
            val = 0
            try:
                val = int(_dn.pick_slot_value(b["overall"]))
            except Exception:
                _logger.debug("suppressed exception", exc_info=True)
            pe = next((p for p in partners if p["name"] == pname), None)
            if pe is None:
                pe = {"name": pname, "picks": []}
                partners.append(pe)
            pe["picks"].append({"overall": b["overall"],
                               "round": b.get("round", 0), "value": val,
                               "dp": dp_by_overall.get(b["overall"])
                               or _SlotPick({"owner": pname})})
        except Exception:
            continue
    partners.sort(key=lambda p: p["name"])
    for pe in partners:
        pe["picks"].sort(key=lambda x: x["overall"])

    my_value = 0
    try:
        my_value = int(_dn.pick_slot_value(cur))
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)
    return {
        "can_trade": True,
        "overall": cur,
        "round": rnd,
        "my_value": my_value,
        "my_dp": dp_by_overall.get(cur) or _SlotPick({"owner": user_name}),
        "partners": partners,
    }


def do_trade_pick_propose(game, partner, partner_overall, info=None):
    """Propose the pick swap (port of the draft_trade_pick bridge op).

    Synchronous here -- the native UI calls the game directly, so there
    is no command-queue round trip. AI verdict via
    trade_engine.ai_consider_trade; slot owners swap on accept; counter
    details returned for the dialog.
    """
    try:
        league = _league(game)
        user_team = _user_team(game)
        session = _session(game)
        partner_overall = int(partner_overall or 0)
        result = {"ok": False, "error": "draft not active"}
        if (league is not None and user_team is not None
                and session is not None and partner and partner_overall):
            slots = list(getattr(session, "slots", None) or [])
            cur = int(getattr(session, "current_pick", 0) or 0)
            overall = cur + 1
            user_name = getattr(user_team, "team_name", "")
            my_slot = next((s for s in slots
                            if int(s.get("overall", 0) or 0) == overall),
                           None)
            tgt_slot = next(
                (s for s in slots
                 if int(s.get("overall", 0) or 0) == partner_overall),
                None)
            if my_slot is None or my_slot.get("owner") != user_name:
                result = {"ok": False,
                          "error": "Pick is no longer on the clock."}
            elif (tgt_slot is None
                    or tgt_slot.get("owner") != partner):
                result = {"ok": False,
                          "error": "Partner pick no longer available."}
            elif any(int(p.get("overall", 0) or 0) == overall
                     for p in list(getattr(session, "picks", None)
                                   or [])):
                result = {"ok": False,
                          "error": "Pick was just made -- no trade."}
            else:
                partner_team = next(
                    (t for t in list(getattr(league, "teams", None)
                                     or [])
                     if getattr(t, "team_name", "") == partner),
                    None)
                if partner_team is None:
                    result = {"ok": False,
                              "error": "Partner team not found."}
                else:
                    my_dp = (info or {}).get("my_dp")
                    tgt_dp = None
                    for pe in (info or {}).get("partners", []):
                        if pe.get("name") == partner:
                            for pk in pe.get("picks", []):
                                if pk.get("overall") == partner_overall:
                                    tgt_dp = pk.get("dp")
                                    break
                    if my_dp is None:
                        class _SlotPick:
                            def __init__(self, slot):
                                self.current_team = slot.get("owner")
                        my_dp = _SlotPick(my_slot)
                    if tgt_dp is None:
                        class _SlotPick2:
                            def __init__(self, slot):
                                self.current_team = slot.get("owner")
                        tgt_dp = _SlotPick2(tgt_slot)
                    resp = _te.ai_consider_trade(
                        partner_team, [my_dp], [tgt_dp],
                        user_team=user_team)
                    decision = getattr(resp, "decision", "reject")
                    if decision == "reject":
                        result = {"ok": False, "error": "rejected",
                                  "message": getattr(resp, "message",
                                                     "")}
                    elif decision == "counter":
                        result = {
                            "ok": False, "counter": True,
                            "message": getattr(resp, "message", ""),
                            "want_added": [_te.asset_label(a)
                                           for a in getattr(
                                               resp, "want_added", [])
                                           or []],
                            "will_add": [_te.asset_label(a)
                                         for a in getattr(
                                             resp, "will_add", [])
                                         or []],
                            "partner": partner,
                            "partner_overall": partner_overall,
                        }
                    else:
                        # Accept: swap slot owners (the durable journal).
                        my_slot["owner"] = partner
                        tgt_slot["owner"] = user_name
                        for dp, nm in ((my_dp, partner),
                                       (tgt_dp, user_name)):
                            try:
                                dp.current_team = nm
                            except Exception:
                                _logger.debug("suppressed exception", exc_info=True)
                        gm = _resolve_gm(game)
                        summary = (f"{user_name} acquires pick "
                                   f"#{partner_overall} from {partner} "
                                   f"(gives #{overall}).")
                        if gm is not None:
                            if not hasattr(gm, "trade_history"):
                                gm.trade_history = []
                            try:
                                gm.trade_history.append(
                                    _te.CompletedTrade(
                                        str(getattr(gm, "current_date",
                                                    "")),
                                        user_name, partner,
                                        [f"#{overall} pick"],
                                        [f"#{partner_overall} pick"],
                                        summary))
                            except Exception:
                                _logger.debug("suppressed exception", exc_info=True)
                        try:
                            deals = getattr(league, "draft_day_deals",
                                            None)
                            if deals is None:
                                league.draft_day_deals = []
                                deals = league.draft_day_deals
                            deals.append("DRAFT TRADE: " + summary)
                        except Exception:
                            _logger.debug("suppressed exception", exc_info=True)
                        try:
                            game.add_news("DRAFT TRADE: " + summary)
                        except Exception:
                            _logger.debug("suppressed exception", exc_info=True)
                        result = {"ok": True, "summary": summary}
        return result
    except Exception as e:
        return {"ok": False, "error": str(e)}


# --- war-room shortlist (in-memory scratch state, desktop caps at 8) ---

_shortlists = {}


def _shortlist_key(game):
    league = _league(game)
    return id(league) if league is not None else 0


def shortlist_get(game):
    ids = _shortlists.setdefault(_shortlist_key(game), [])
    avail = {p["id"]: p for p in available_prospects(game)}
    return [avail[i] for i in ids if i in avail]


def shortlist_add(game, pid):
    ids = _shortlists.setdefault(_shortlist_key(game), [])
    pid = str(pid or "")
    if pid and pid not in ids:
        ids.append(pid)
        _shortlists[_shortlist_key(game)] = ids[:8]
    return len(_shortlists[_shortlist_key(game)])


def shortlist_remove(game, pid):
    ids = _shortlists.setdefault(_shortlist_key(game), [])
    pid = str(pid or "")
    if pid in ids:
        ids.remove(pid)
    return len(ids)


# --- fantasy-room parity: queue / assistant / projected ---------------
# The entry draft had a shortlist but no ordered queue with auto-pick,
# no Assistant GM recommendations and no projected depth view -- the
# three surfaces the fantasy room has. Queue is ordered (cap 20),
# persisted on the GM so it survives screen revisits; auto-pick takes
# the top still-available queued prospect on the user's clock.

def _queue_ids(game):
    gm = _resolve_gm(game)
    q = getattr(gm, "entry_draft_queue_ids", None)
    if not isinstance(q, list):
        q = []
        try:
            gm.entry_draft_queue_ids = q
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
    return q


def queue_get(game):
    avail = {p["id"]: p for p in available_prospects(game)}
    return [avail[i] for i in _queue_ids(game) if i in avail]


def queue_action(game, action, pid):
    q = _queue_ids(game)
    pid = str(pid or "")
    if action == "add":
        if pid and pid not in q:
            q.append(pid)
            del q[20:]
    elif action == "remove":
        if pid in q:
            q.remove(pid)
    elif action in ("up", "down") and pid in q:
        i = q.index(pid)
        j = i - 1 if action == "up" else i + 1
        if 0 <= j < len(q):
            q[i], q[j] = q[j], q[i]
    else:
        return "Unknown queue action."
    return ""


def queue_auto_pick(game):
    """Draft the top queued available prospect (user on the clock)."""
    state = get_draft_state(game)
    if not state.get("active"):
        return False, "Draft is not active."
    cur = next((b for b in state.get("board", [])
                if b.get("is_current")), None)
    if not cur or not cur.get("is_user_pick"):
        return False, "Not your pick."
    queued = queue_get(game)
    if queued:
        return do_draft_pick(game, queued[0]["id"])
    recs = assistant_recommendations(game, 1)
    if recs:
        return do_draft_pick(game, recs[0]["id"])
    return False, "Queue empty and no recommendation available."


_GRADE_RANK = {"A+": 13, "A": 12, "A-": 11, "B+": 10, "B": 9,
               "B-": 8, "C+": 7, "C": 6, "C-": 5, "D+": 4,
               "D": 3, "D-": 2, "F": 1}


def assistant_recommendations(game, n=8):
    """Needs-aware board: belief OVR + potential grade + positional
    need (thin/old spots on the user roster + pipeline). Fog-safe:
    reads the same belief fields available_prospects exposes."""
    team = _user_team(game)
    roster = list(getattr(team, "roster", None) or []) if team else []
    pipeline = (list(getattr(team, "ahl_roster", None) or [])
                + list(getattr(team, "prospects", None) or [])) \
        if team else []
    def _grp(pos):
        pos = str(pos or "").upper()
        return "G" if pos == "G" else "D" if pos in ("LD", "RD", "D") \
            else "F"
    have = {"F": 0, "D": 0, "G": 0}
    young = {"F": 0, "D": 0, "G": 0}
    for pl in roster + pipeline:
        g = _grp(_prospect_pos(pl))
        have[g] += 1
        if int(getattr(pl, "age", 99) or 99) <= 24:
            young[g] += 1
    target = {"F": 30, "D": 18, "G": 5}
    need = {g: max(0.0, (target[g] - have[g]) / target[g])
            + (0.5 if young[g] < 3 else 0.0) for g in have}
    out = []
    for p in available_prospects(game):
        g = _grp(p.get("position"))
        score = (float(p.get("overall") or 0)
                 + _GRADE_RANK.get(str(p.get("potential") or ""), 0) * 1.5
                 + need[g] * 6.0)
        why_bits = []
        if need[g] >= 0.5:
            why_bits.append(f"{g} pipeline is thin/young-poor")
        elif need[g] > 0.15:
            why_bits.append(f"{g} depth could use help")
        if _GRADE_RANK.get(str(p.get("potential") or ""), 0) >= 10:
            why_bits.append("high ceiling")
        if int(p.get("age") or 99) <= 18:
            why_bits.append("young for the class")
        out.append({**p, "score": round(score, 1),
                    "why": "; ".join(why_bits) or "best available value"})
    out.sort(key=lambda d: -d["score"])
    return out[:n]


def projected_depth(game):
    """Projected depth chart: current roster + pipeline + this
    draft's haul, by position group, with ages. Honest counts."""
    team = _user_team(game)
    state = get_draft_state(game)
    haul = [b for b in state.get("board", [])
            if b.get("is_user_pick") and b.get("made")
            and b.get("prospect")]
    groups = {}
    for label, players in (
            ("NHL roster", list(getattr(team, "roster", None) or [])
             if team else []),
            ("Farm", list(getattr(team, "ahl_roster", None) or [])
             if team else []),
            ("Prospects", list(getattr(team, "prospects", None) or [])
             if team else [])):
        rows = []
        for pl in sorted(players, key=lambda x: -_player_ovr(x, team)):
            rows.append({
                "name": getattr(pl, "full_name", "?"),
                "position": _prospect_pos(pl),
                "age": int(getattr(pl, "age", 0) or 0),
                "overall": _player_ovr(pl, team)})
        groups[label] = rows
    return {"team": getattr(team, "team_name", "?") if team else "?",
            "groups": groups,
            "haul": [{"overall_pick": b["overall"],
                      **(b.get("prospect") or {})} for b in haul],
            "user_picks_left": state.get("user_picks") or []}


# ---------------------------------------------------------------------------
# Batch D: draft-day incoming calls (port of web_ui/screens/draft.py's DDT
# helpers; desktop parity via draft_day_trades.incoming_offer_for_user).
# When the user's club is on the clock in round 1, the most motivated AI
# club may call with a trade-up offer. Accept / Decline / Counter.
# At most one call per pick; declining never re-rings for that slot.
# ---------------------------------------------------------------------------

def _ddt_get(game, name, default=None):
    try:
        v = getattr(game, name, None)
        return v if v is not None else default
    except Exception:
        return default


def _ddt_pending(game):
    v = _ddt_get(game, "_native_ddt_call", None)
    return v if isinstance(v, dict) else None


def _ddt_store(game, call):
    try:
        game._native_ddt_call = call
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)


def _ddt_offered(game):
    return _ddt_get(game, "_native_ddt_offered_pick", None)


def _ddt_mark_offered(game, overall):
    try:
        game._native_ddt_offered_pick = int(overall)
    except Exception:
        _logger.debug("suppressed exception", exc_info=True)


def _ddt_declined(game):
    try:
        d = getattr(game, "_native_ddt_declined", None)
        if not isinstance(d, set):
            d = set()
            game._native_ddt_declined = d
        return d
    except Exception:
        return set()


def _ddt_serialize_asset(a):
    """Draft pick -> dict. Draft-day calls only ever move picks."""
    try:
        is_pick = isinstance(a, DraftPick)
    except Exception:
        is_pick = False
    if not is_pick:
        return None
    try:
        label = _te.asset_label(a)
    except Exception:
        label = (f"{getattr(a, 'year', '?')} "
                 f"round {getattr(a, 'round', '?')} pick")
    return {
        "id": str(safe_call(lambda: getattr(a, "id", ""), "", context="draft/get_id")),
        "kind": "pick",
        "label": str(label),
        "year": safe_call(lambda: int(getattr(a, "year", 0) or 0), 0, context="draft/get_year"),
        "round": safe_call(lambda: int(getattr(a, "round", 0) or 0), 0, context="draft/get_round"),
        "overall_pick": safe_call(lambda: getattr(a, "overall_pick", None), context="draft/get_overall_pick"),
    }


def ddt_build_call(game):
    """Build the incoming call for the current pick, or None.

    Reuses draft_day_trades' offer-building + AI-verdict helpers.
    Never raises.
    """
    session = _session(game)
    if session is None:
        return None
    league = _league(game)
    user_team = _user_team(game)
    year = safe_call(lambda: int(getattr(session, "year", 0) or 0), 0, context="draft/get_year")
    cur_idx = safe_call(lambda: int(getattr(session, "current_pick", 0) or 0),
                    0, context="draft/get_current_pick")
    overall = cur_idx + 1
    # Already rang / already declined for this slot.
    if _ddt_offered(game) == overall or overall in _ddt_declined(game):
        return None
    # Current slot must be round 1 and owned by the user.
    slots = safe_call(lambda: list(getattr(session, "slots", None) or []),
                  [], context="draft/load_slots") or []
    cur_slot = next((s for s in slots
                     if int(s.get("overall", 0) or 0) == overall), None)
    if cur_slot is None or int(cur_slot.get("round", 0) or 0) != 1:
        return None
    uname = safe_call(lambda: getattr(user_team, "team_name", ""), "", context="draft/get_team_name")
    if str(cur_slot.get("owner", "") or "") != uname:
        return None
    _ddt_mark_offered(game, overall)
    if _random.random() > 0.35:
        return None
    order = _ddt._round1_order(league, year)
    board = _ddt._draft_board(league)
    if not order or not board:
        return None
    try:
        ai_manager = safe_call(lambda: getattr(game, "ai_manager", None), context="draft/get_ai_manager")
    except Exception:
        ai_manager = None
    best = None
    for o2, t2, pk2 in order:
        try:
            if o2 <= overall or _ddt._is_human(t2):
                continue
            pname = _ddt._priority_name(_ddt._priority_of(t2, ai_manager))
            tgt = _ddt._trade_up_target(t2, o2, board, pname)
            if tgt is None:
                continue
            t_overall, prosp = tgt
            if t_overall != overall:
                continue
            mine = _ddt._owned_picks(t2, year, 1)
            if not mine:
                continue
            offer = _ddt._build_trade_up_offer(_te, t2, mine[0], user_team,
                                              year)
            if offer is None:
                continue
            gives, gets = offer
            try:
                resp = _te.ai_consider_trade(
                    user_team, list(gives), list(gets), user_team=t2)
            except Exception:
                continue
            if getattr(resp, "decision", "reject") == "reject":
                continue
            score = _random.uniform(0, 1)
            if best is None or score > best[0]:
                best = (score, t2, gives, gets, prosp, resp)
        except Exception:
            continue
    if best is None:
        return None
    _s, caller, gives, gets, prosp, resp = best
    # Fold any AI counter into the terms before the user sees them
    # (desktop parity: the dialog shows exactly what accepting executes).
    if getattr(resp, "decision", "") == "counter":
        gives = list(gives) + list(getattr(resp, "want_added", None) or [])
        gets = list(gets) + list(getattr(resp, "will_add", None) or [])
    ser_gives = [a for a in (_ddt_serialize_asset(a) for a in gives) if a]
    ser_gets = [a for a in (_ddt_serialize_asset(a) for a in gets) if a]
    if not ser_gives or not ser_gets:
        return None
    try:
        why = _ddt._call_why_lines(
            _te, caller, prosp, board,
            _ddt._priority_name(_ddt._priority_of(caller, ai_manager)))
    except Exception:
        why = {}
    try:
        tpot = _scmod.consensus_range(prosp)
    except Exception:
        tpot = "?"
    try:
        v_in = sum(_te.asset_value(a) for a in gives)
        v_out = sum(_te.asset_value(a) for a in gets)
        share = v_in / (v_in + v_out) if (v_in + v_out) > 0 else 0.5
    except Exception:
        share = 0.5
    vlabel = ("Value favors you" if share >= 0.55
              else "Value favors them" if share <= 0.45
              else "Roughly fair value")
    call = {
        "caller": safe_call(lambda: getattr(caller, "team_name", "?"), "?", context="draft/get_team_name"),
        "caller_id": str(safe_call(lambda: getattr(caller, "id", ""), "", context="draft/get_id")),
        "overall": overall,
        "year": year,
        "why_title": str(why.get("direction_short", "") or ""),
        "why_bullets": [str(b) for b in (why.get("bullets", None) or [])],
        "target": {
            "name": safe_call(lambda: getattr(prosp, "full_name", "?"), "?", context="draft/get_full_name"),
            "position": _ddt._pos_of(prosp),
            "age": safe_call(lambda: int(getattr(prosp, "age", 0) or 0), 0, context="draft/get_age"),
            "potential": str(tpot),
            "potential_grade": _perceived_grade(prosp, user_team),
        },
        "you_send": ser_gets,     # gets: the user's pick going out
        "you_receive": ser_gives,  # gives: the caller's assets coming in
        "value_label": vlabel,
        "give_ids": [a["id"] for a in ser_gives if a.get("id")],
        "get_ids": [a["id"] for a in ser_gets if a.get("id")],
    }
    _ddt_store(game, call)
    return call


def _ddt_find_pick(league, pid):
    for t in (getattr(league, "teams", None) or []):
        try:
            vals = (t.draft_picks or {}).values()
        except Exception:
            continue
        for v in vals:
            items = v if isinstance(v, list) else [v]
            for pko in items:
                try:
                    if str(getattr(pko, "id", "")) == str(pid):
                        return pko
                except Exception:
                    continue
    return None


def ddt_answer(game, action):
    """Answer the parked call: 'accept' | 'decline' | 'counter'.

    decline -> never re-rings for this slot.
    counter -> deeplink payload for the Trade Center (call stays parked).
    accept  -> execute the real engine trade synchronously, sync pick
               lists + session slot owners, record the deal. Returns
               (ok, summary_or_error, deeplink).
    """
    call = _ddt_pending(game)
    if call is None:
        return False, "No incoming call.", None
    if action == "decline":
        try:
            _ddt_declined(game).add(int(call.get("overall", 0) or 0))
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        _ddt_store(game, None)
        return True, "declined", None
    if action == "counter":
        deeplink = {
            "team": call.get("caller"),
            "give_picks": call.get("give_ids") or [],
            "want_picks": call.get("get_ids") or [],
            "note": (f"Counter {call.get('caller')}: adjust their "
                     f"trade-up offer for #{call.get('overall')}."),
        }
        try:
            game._native_draft_counter = deeplink
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        return True, "counter", deeplink
    if action == "accept":
        league = _league(game)
        user_team = _user_team(game)
        caller = next(
            (t for t in (getattr(league, "teams", None) or [])
             if str(getattr(t, "team_name", ""))
             == str(call.get("caller") or "")),
            None)
        if caller is None or user_team is None:
            return False, "Could not resolve the clubs.", None
        caller_gives = [p for p in
                        (_ddt_find_pick(league, i)
                         for i in (call.get("give_ids") or []))
                        if p is not None]
        user_gives = [p for p in
                      (_ddt_find_pick(league, i)
                       for i in (call.get("get_ids") or []))
                      if p is not None]
        if not caller_gives or not user_gives:
            return False, "The picks are no longer available.", None
        try:
            done = _te.execute_trade(
                caller, user_team, caller_gives, user_gives,
                str(getattr(game, "current_date", "") or ""),
                league=league)
        except Exception as e:
            return False, f"Trade failed: {e}", None
        if str(getattr(done, "summary", "")).startswith("BLOCKED:"):
            return False, getattr(done, "summary",
                                  "Trade blocked."), None
        try:
            _ddt._sync_pick_lists(caller, user_team, caller_gives,
                                  user_gives)
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        try:
            sess = getattr(league, "entry_draft_session", None)
            slots = list(getattr(sess, "slots", None) or [])
            swaps = {}
            for pk in caller_gives:
                op_ = getattr(pk, "overall_pick", None)
                if op_:
                    swaps[int(op_)] = caller.team_name
            for pk in user_gives:
                op_ = getattr(pk, "overall_pick", None)
                if op_:
                    swaps[int(op_)] = user_team.team_name
            for s in slots:
                try:
                    o = int(s.get("overall", 0) or 0)
                    if o in swaps:
                        s["owner"] = swaps[o]
                except Exception:
                    continue
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        try:
            deals = getattr(league, "draft_day_deals", None)
            if deals is None:
                league.draft_day_deals = []
                deals = league.draft_day_deals
            deals.append("DRAFT TRADE: " + str(getattr(
                done, "summary", "Draft-day trade completed.")))
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        _ddt_store(game, None)
        return True, str(getattr(done, "summary",
                                 "Trade completed.")), None
    return False, "Unknown action.", None


# ---------------------------------------------------------------------------
# dialogs
# ---------------------------------------------------------------------------

def _ovr_color(v):
    if v >= 75:
        return TOKENS["good"]
    if v >= 60:
        return TOKENS["good_light"]
    if v >= 45:
        return TOKENS["warn"]
    if v >= 30:
        return TOKENS["warn2"]
    return TOKENS["danger"]


class ScoutDialog(QDialog):
    """Scout report for one prospect."""

    def __init__(self, report, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Scout Report -- " + report.get("name", "?"))
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)

        head = QLabel(f"<b>{report.get('name', '?')}</b>  "
                      f"{report.get('position', '')} · "
                      f"Age {report.get('age', 0)} · "
                      f"{report.get('ovr_text') or report.get('overall', 0)}"
                      f" OVR (scout est.) · "
                      f"Potential {report.get('pot_text') or report.get('potential', '?')}")
        head.setWordWrap(True)
        layout.addWidget(head)
        _ident = " · ".join(x for x in (
            report.get("archetype"), report.get("personality"),
            (f"ambition: {report['ambition']}"
             if report.get("ambition") else ""),
            report.get("nationality"), report.get("junior_league"))
            if x and x != "—")
        if _ident:
            il = QLabel(_ident); il.setWordWrap(True)
            style_text(il, "muted_blue", 12.5, 700)
            layout.addWidget(il)
        if report.get("contract") and \
                report["contract"] != "No contract on file":
            cl = QLabel(f"Contract: {report['contract']}")
            cl.setWordWrap(True); layout.addWidget(cl)

        if report.get("report"):
            r = QLabel(report["report"])
            r.setWordWrap(True)
            layout.addWidget(r)

        for key, title in (("strengths", "Strengths"),
                           ("weaknesses", "Weaknesses")):
            vals = report.get(key) or []
            if vals:
                layout.addWidget(QLabel(f"<b>{title}</b>"))
                for s in vals:
                    lab = QLabel("• " + str(s))
                    lab.setWordWrap(True)
                    layout.addWidget(lab)

        attrs = report.get("attributes") or {}
        if attrs:
            layout.addWidget(QLabel("<b>Attributes</b>"))
            for k, v in attrs.items():
                layout.addWidget(
                    AttributeBar(k.replace("_", " ").title(), v))

        btns = QDialogButtonBox(QDialogButtonBox.Close)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)


class ProspectRow(QWidget):
    """Selectable prospect people-row (shared draft_people_row):
    portrait, junior-team accent, chips, OVR/POT bars, hover/selected."""

    def __init__(self, prospect, on_name=None, parent=None):
        super().__init__(parent)
        self._prospect = prospect
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._frame = draft_people_row(
            prospect,
            on_name=(lambda: on_name(prospect)) if on_name else None)
        self._frame.setMinimumHeight(AVAIL_ROW_H)
        layout.addWidget(self._frame)

    def set_selected(self, selected):
        set_draft_row_selected(self._frame, selected)


class TradePickDialog(QDialog):
    """Trade-this-pick dialog (desktop windows.py DraftView parity)."""

    def __init__(self, game, info, parent=None):
        super().__init__(parent)
        self.game = game
        self.info = info
        self.sel = None  # (partner, overall)
        self.setWindowTitle("Trade This Pick")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)

        sub = QLabel(f"Your pick: #{info['overall']} "
                     f"(Round {info['round']}) · slot value "
                     f"{info['my_value']}")
        sub.setObjectName("section-header")
        layout.addWidget(sub)

        prow = QHBoxLayout()
        prow.addWidget(QLabel("Partner"))
        self._partner = QComboBox()
        for pe in info["partners"]:
            self._partner.addItem(pe["name"])
        self._partner.currentTextChanged.connect(self._render_picks)
        prow.addWidget(self._partner, 1)
        layout.addLayout(prow)

        self._picks = QListWidget()
        self._picks.itemClicked.connect(self._on_pick_clicked)
        layout.addWidget(self._picks)

        self._note = QLabel("")
        self._note.setWordWrap(True)
        layout.addWidget(self._note)

        btns = QDialogButtonBox(QDialogButtonBox.Cancel)
        self._propose = QPushButton("Propose Trade")
        self._propose.setObjectName("primary-btn")
        self._propose.setEnabled(False)
        self._propose.clicked.connect(self._on_propose)
        btns.addButton(self._propose, QDialogButtonBox.AcceptRole)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)
        self._render_picks(self._partner.currentText())

    def _partner_entry(self, name):
        for pe in self.info["partners"]:
            if pe["name"] == name:
                return pe
        return None

    def _render_picks(self, name):
        self._picks.clear()
        self.sel = None
        self._propose.setEnabled(False)
        self._note.setText("")
        pe = self._partner_entry(name)
        for pk in (pe or {}).get("picks", []):
            item = QListWidgetItem(
                f"#{pk['overall']}  -- Round {pk['round']} "
                f"(slot value {pk['value']})")
            item.setData(Qt.UserRole, (pe["name"], pk["overall"],
                                       pk["value"]))
            self._picks.addItem(item)

    def _on_pick_clicked(self, item):
        partner, overall, value = item.data(Qt.UserRole)
        self.sel = (partner, overall)
        self._propose.setEnabled(True)
        uv, tv = self.info["my_value"], value
        if uv > tv:
            self._note.setText(
                f"You give #{self.info['overall']} (value {uv}), get "
                f"#{overall} (value {tv}). They may want more.")
        elif tv > uv:
            self._note.setText(
                f"You give #{self.info['overall']} (value {uv}), get "
                f"#{overall} (value {tv}). Good value for you.")
        else:
            self._note.setText("Even swap on paper.")

    def _on_propose(self):
        if not self.sel:
            return
        partner, overall = self.sel
        self._propose.setEnabled(False)
        self._note.setText("Proposing... the other GM is thinking.")
        # Synchronous in native (same thread as the game).
        res = do_trade_pick_propose(self.game, partner, overall,
                                    info=self.info)
        if res.get("ok"):
            self._note.setText("\u2705 " + str(res.get("summary", "")))
            QTimer.singleShot(1200, self.accept)
        elif res.get("counter"):
            parts = [f"Counter-offer: {res.get('message', '')}"]
            if res.get("want_added"):
                parts.append("They want: "
                             + ", ".join(res["want_added"]))
            if res.get("will_add"):
                parts.append("They add: "
                             + ", ".join(res["will_add"]))
            parts.append("Counters with extra assets aren't supported "
                         "here -- adjust in the Trade Center.")
            self._note.setText("\n".join(parts))
        else:
            self._note.setText("\u274c " + str(
                res.get("message") or res.get("error")
                or "Trade rejected."))


class IncomingCallDialog(QDialog):
    """Incoming draft-day trade call: Answer(Decline) / Counter / Accept."""

    def __init__(self, call, parent=None):
        super().__init__(parent)
        self.call = call
        self.action = None  # 'accept' | 'decline' | 'counter'
        self.setWindowTitle("\U0001f4de Incoming call")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)

        kicker = QLabel("\U0001f4de Incoming call")
        style_text(kicker, "gold", None, "bold")
        layout.addWidget(kicker)

        caller = QLabel(f"<b>{call.get('caller', '?')}</b>"
                        + (f"  <i>{call.get('why_title', '')}</i>"
                           if call.get("why_title") else ""))
        caller.setWordWrap(True)
        layout.addWidget(caller)

        bullets = call.get("why_bullets") or []
        if bullets:
            layout.addWidget(QLabel("<b>Why they're calling</b>"))
            for b in bullets:
                lab = QLabel("• " + str(b))
                lab.setWordWrap(True)
                layout.addWidget(lab)

        t = call.get("target") or {}
        layout.addWidget(QLabel("<b>Their target</b>"))
        tlab = QLabel(f"<b>{t.get('name', '?')}</b> · "
                      f"{t.get('position', '')} · "
                      f"Age {t.get('age', '')}"
                      + (f" · Consensus potential: "
                         f"{t.get('potential', '')}"
                         if t.get("potential") else ""))
        tlab.setWordWrap(True)
        layout.addWidget(tlab)

        cols = QHBoxLayout()
        send_box = QGroupBox("You send")
        sl = QVBoxLayout(send_box)
        for a in call.get("you_send") or []:
            lab = QLabel("• " + str(a.get("label", "?")))
            lab.setWordWrap(True)
            sl.addWidget(lab)
        cols.addWidget(send_box)
        recv_box = QGroupBox("You receive")
        rl = QVBoxLayout(recv_box)
        for a in call.get("you_receive") or []:
            lab = QLabel("• " + str(a.get("label", "?")))
            lab.setWordWrap(True)
            rl.addWidget(lab)
        cols.addWidget(recv_box)
        layout.addLayout(cols)

        if call.get("value_label"):
            vlab = QLabel(call["value_label"])
            style_text(vlab, "muted", None, None, italic=True)
            layout.addWidget(vlab)

        self._note = QLabel("")
        self._note.setWordWrap(True)
        layout.addWidget(self._note)

        row = QHBoxLayout()
        row.addStretch()
        decline = QPushButton("Decline")
        decline.clicked.connect(lambda: self._done("decline"))
        row.addWidget(decline)
        counter = QPushButton("Counter")
        counter.clicked.connect(lambda: self._done("counter"))
        row.addWidget(counter)
        accept = QPushButton("Accept")
        accept.setObjectName("primary-btn")
        accept.clicked.connect(lambda: self._done("accept"))
        row.addWidget(accept)
        layout.addLayout(row)

    def _done(self, action):
        self.action = action
        self.accept()

    def set_note(self, text):
        self._note.setText(text)


# ---------------------------------------------------------------------------
# screen
# ---------------------------------------------------------------------------

# Chris: AI picks land every 5 seconds at normal pace.
_PACE_SECS = {"1x": 5, "4x": 1}

# Board density (film: board/available rows dense, text clipped):
# board pick rows and available people-rows get real height and
# eliding labels instead of squeezed single lines.
BOARD_ROW_H = 48
BOARD_ROW_SPACING = 6
AVAIL_ROW_H = 68

_BUZZ_KINDS = {
    "headline": "Headline",
    "beat": "Beat",
    "reach": "Reach",
    "steal": "Steal",
    "milestone": "Milestone",
    "pick": "Pick",
}


class DraftScreen(BaseScreen):
    """Draft war room: 7 tabs, draft clock + pace, incoming trade calls."""

    title = "Draft"

    def _build_body(self):
        # Summary line
        self._summary = QLabel("")
        self._summary.setWordWrap(True)
        style_text(self._summary, "muted", 13)
        self._layout.addWidget(self._summary)

        # Draft clock + pace
        clock = QHBoxLayout()
        clock.addWidget(QLabel("<b>On the clock</b>"))
        self._clock_team = QLabel("--")
        clock.addWidget(self._clock_team)
        clock.addWidget(QLabel("|"))
        self._clock_time = QLabel("manual")
        clock.addWidget(self._clock_time)
        clock.addStretch()
        clock.addWidget(QLabel("Pace"))
        self._pace_group = QButtonGroup(self)
        self._pace_group.setExclusive(True)
        self._pace_btns = {}
        for i, (mode, label) in enumerate(
                (("off", "\u23f8 Manual"), ("1x", "\u25b6 5s/pick"),
                 ("4x", "\u25b6\u25b6 Fast"), ("sim", "\u25b6\u25b6 My pick"))):
            b = QPushButton(label)
            b.setCheckable(True)
            b.setProperty("pace", mode)
            b.clicked.connect(lambda _=False, m=mode: self.set_pace(m))
            self._pace_group.addButton(b, i)
            self._pace_btns[mode] = b
            clock.addWidget(b)
        self._pace_btns["off"].setChecked(True)
        self._clockbar = QWidget()
        self._clockbar.setLayout(clock)
        self._layout.addWidget(self._clockbar)

        # Tabs
        self._tabs = QTabWidget()
        self._board_tab = self._make_tab()
        self._tabs.addTab(self._board_tab, "Draft Board")
        self._avail_tab = self._make_tab()
        self._tabs.addTab(self._avail_tab, "Available")
        self._short_tab = self._make_tab()
        self._tabs.addTab(self._short_tab, "Shortlist")
        # Fantasy-room parity tabs.
        self._assistant_tab = self._make_tab()
        self._tabs.addTab(self._assistant_tab, "Assistant GM")
        self._queue_tab = self._make_tab()
        self._tabs.addTab(self._queue_tab, "Queue")
        self._projected_tab = self._make_tab()
        self._tabs.addTab(self._projected_tab, "Projected")
        self._mypicks_tab = self._make_tab()
        self._tabs.addTab(self._mypicks_tab, "My Picks")
        self._buzz_tab = self._make_tab()
        self._tabs.addTab(self._buzz_tab, "Buzz")
        self._trades_tab = self._make_tab()
        self._tabs.addTab(self._trades_tab, "Trade Feed")
        self._grades_tab = self._make_tab()
        self._tabs.addTab(self._grades_tab, "Grades")
        self._tabs.currentChanged.connect(self._on_tab_changed)
        self._layout.addWidget(self._tabs, 1)

        self._build_available_tab()

        # Pace / sim / call-poll timers
        self._pace = "off"
        self._pace_left = 0
        self._pace_timer = QTimer(self)
        self._pace_timer.setInterval(1000)
        self._pace_timer.timeout.connect(self._pace_tick)
        self._sim_timer = QTimer(self)
        self._sim_timer.setInterval(150)
        self._sim_timer.timeout.connect(self._sim_tick)
        self._call_timer = QTimer(self)
        self._call_timer.setInterval(5000)
        self._call_timer.timeout.connect(self._call_poll)
        self._parked_call = None

        # Available-tab state
        self._avail_pos = "All"
        self._avail_q = ""
        self._selected = None
        self._avail = []

    def _make_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setSpacing(8)
        scroll.setWidget(inner)
        return scroll

    def _tab_inner(self, scroll):
        return scroll.widget()

    # -- Available tab widgets -----------------------------------------
    def _build_available_tab(self):
        inner = self._tab_inner(self._avail_tab)
        inner.layout().setAlignment(Qt.AlignTop)

        filt = QHBoxLayout()
        self._av_q = QLineEdit()
        self._av_q.setPlaceholderText("Search prospects...")
        self._av_q.textChanged.connect(self._on_av_q)
        filt.addWidget(self._av_q, 1)
        self._pos_group = QButtonGroup(self)
        self._pos_group.setExclusive(True)
        for i, pos in enumerate(("All", "C", "W", "D", "G")):
            b = QPushButton(pos)
            b.setCheckable(True)
            b.setChecked(pos == "All")
            b.clicked.connect(lambda _=False, p=pos: self._on_av_pos(p))
            self._pos_group.addButton(b, i)
            filt.addWidget(b)
        self._av_sort = QComboBox()
        self._av_sort.addItems(["Sort: Ranking", "Sort: OVR",
                                "Sort: Potential", "Sort: Age (young)"])
        self._av_sort.currentIndexChanged.connect(
            lambda *_: self._reload_available())
        filt.addWidget(self._av_sort)
        inner.layout().addLayout(filt)
        from .fantasy_draft import (AMBITION_LABELS, ARCHETYPE_NAMES,
                                    PERSONALITY_LABELS)
        filt2 = QHBoxLayout()
        self._av_arch = QComboBox()
        self._av_arch.addItem("Archetype: any", "")
        for _a in ARCHETYPE_NAMES:
            self._av_arch.addItem(_a, _a)
        self._av_amb = QComboBox()
        self._av_amb.addItem("Ambition: any", "")
        for _k, _lab in AMBITION_LABELS.items():
            self._av_amb.addItem(f"Ambition: {_lab}", _k)
        self._av_pers = QComboBox()
        self._av_pers.addItem("Personality: any", "")
        for _lab in PERSONALITY_LABELS:
            self._av_pers.addItem(_lab, _lab)
        for _combo in (self._av_arch, self._av_amb, self._av_pers):
            _combo.currentIndexChanged.connect(
                lambda *_: self._reload_available())
            filt2.addWidget(_combo)
        self._av_count = QLabel("")
        style_text(self._av_count, "muted", 12)
        filt2.addWidget(self._av_count, 1)
        _clear = QPushButton("Clear filters")
        _clear.clicked.connect(self._clear_av_filters)
        filt2.addWidget(_clear)
        inner.layout().addLayout(filt2)

        acts = QHBoxLayout()
        self._btn_draft = QPushButton("Draft Selected")
        self._btn_draft.setObjectName("primary-btn")
        self._btn_draft.setEnabled(False)
        self._btn_draft.clicked.connect(self._on_draft_selected)
        acts.addWidget(self._btn_draft)
        self._btn_sim = QPushButton("Sim Pick")
        self._btn_sim.clicked.connect(self._on_sim_pick)
        acts.addWidget(self._btn_sim)
        self._btn_scout = QPushButton("Scout Report")
        self._btn_scout.clicked.connect(self._on_scout)
        acts.addWidget(self._btn_scout)
        self._btn_short = QPushButton("+ Shortlist")
        self._btn_short.setEnabled(False)
        self._btn_short.clicked.connect(self._on_shortlist_add)
        acts.addWidget(self._btn_short)
        self._btn_queue = QPushButton("+ Queue")
        self._btn_queue.setEnabled(False)
        self._btn_queue.setToolTip(
            "Ordered queue: auto-pick takes the top available name")
        self._btn_queue.clicked.connect(self._on_queue_add)
        acts.addWidget(self._btn_queue)
        self._btn_tradepick = QPushButton("\u21c4 Trade This Pick")
        self._btn_tradepick.setVisible(False)
        self._btn_tradepick.clicked.connect(self._on_trade_pick)
        acts.addWidget(self._btn_tradepick)
        acts.addStretch()
        inner.layout().addLayout(acts)

        self._avail_list = QListWidget()
        self._avail_list.setSpacing(4)
        self._avail_list.itemClicked.connect(self._on_avail_clicked)
        self._avail_list.itemDoubleClicked.connect(
            self._on_avail_double_clicked)
        inner.layout().addWidget(self._avail_list, 1)

    # -- navigation helper (show_screen lands when the shell wires it) -
    def _navigate(self, name):
        fn = getattr(self.main_window, "show_screen", None)
        if callable(fn):
            try:
                fn(name)
            except Exception:
                _logger.debug("suppressed exception", exc_info=True)

    def _open_profile(self, prospect):
        # Prospect profile deep-link: hands to the player profile screen
        # when the shell wires show_screen; otherwise falls back to the
        # scout report so the click always lands somewhere real.
        pid = prospect.get("id")
        fn = getattr(self.main_window, "show_screen", None)
        if callable(fn):
            try:
                fn("player_profile")
                return
            except Exception:
                _logger.debug("suppressed exception", exc_info=True)
        rep = scout_report(self.game, pid)
        if not rep.get("error"):
            modal.exec_dialog(ScoutDialog(rep, self))

    # -- lifecycle -------------------------------------------------------
    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        if not self._call_timer.isActive():
            self._call_timer.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._stop_timers()

    def _stop_timers(self):
        self._pace_timer.stop()
        self._sim_timer.stop()
        self._call_timer.stop()

    def _cached_available(self):
        """available_prospects() was re-serialized 3-4x per refresh
        (summary+preseason+available+assistant). Cache on class size
        + picks made; any pick changes the signature."""
        league=_league(self.game); session=_session(self.game)
        sig=(len(getattr(league,"draft_prospects",[]) or []),
             int(getattr(session,"current_pick",0) or 0) if session else 0)
        if getattr(self,"_avail_cache_sig",None)!=sig:
            self._avail_cache=available_prospects(self.game)
            self._avail_cache_sig=sig
        return self._avail_cache

    def _state(self):
        """Cached draft state: sim ticks were re-serializing the whole
        board (224 slots + prospect index) 2-3x per 150ms tick."""
        session = _session(self.game)
        if session is None:
            return get_draft_state(self.game)
        slots = getattr(session, "slots", None) or []
        sig = (id(session),
               int(getattr(session, "current_pick", 0) or 0),
               len(getattr(session, "picks", None) or []),
               tuple(str(x.get("owner", "")) if isinstance(x, dict)
                     else "" for x in slots))
        if getattr(self, "_state_sig", None) != sig:
            self._state_cache = get_draft_state(self.game)
            self._state_sig = sig
        return self._state_cache

    def refresh(self):
        # Dirty-only: mark every tab stale, render summary/clock +
        # the visible tab only. Hidden board (224 rows) / My Picks /
        # projected used to rebuild on every sim tick.
        state = self._state()
        self._refresh_summary(state)
        self._refresh_clock(state)
        self._dirty_tabs = {self._tabs.tabText(i)
                            for i in range(self._tabs.count())}
        self._render_tab(self._tabs.currentIndex())

    def _refresh_summary(self, state):
        if not state.get("active"):
            cls = self._cached_available()
            cap = self._pick_capital()
            n = sum(len(v) for v in cap.values())
            self._summary.setText(
                "Preseason — no draft in progress (entry draft "
                f"June 23–25). Class of {len(cls)} to scout · "
                f"{n} picks in your capital.")
            return
        my = state.get("user_picks") or []
        if my:
            nxt = ", ".join("#%d" % p for p in my[:5])
            if len(my) > 5:
                nxt += f" +{len(my) - 5} more"
            mine = f"Your next pick{'s' if len(my) > 1 else ''}: {nxt}"
        else:
            mine = "No remaining picks"
        self._summary.setText(
            f"Pick {state['current_overall']} of {state['total_slots']} "
            f"({state['made_count']} made)  ·  {mine}")

    def _refresh_clock(self, state):
        active = bool(state.get("active"))
        self._clockbar.setVisible(active)
        if not active:
            return
        cur = next((b for b in state.get("board", [])
                    if b.get("is_current")), None)
        on_clock_user = bool(cur and cur.get("is_user_pick")
                             and not cur.get("made"))
        self._on_clock_user = on_clock_user
        if cur:
            self._clock_team.setText(
                cur.get("owner", "--")
                + (" \u2b50 (you)" if cur.get("is_user_pick") else ""))
        else:
            self._clock_team.setText("--")
        if self._pace == "off":
            self._clock_time.setText("manual")
        elif self._pace == "sim":
            self._clock_time.setText("\u25b6\u25b6 to your pick")
        else:
            self._clock_time.setText(f"{self._pace_left}s")
        self._btn_tradepick.setVisible(on_clock_user)

    # -- tabs ------------------------------------------------------------
    def _on_tab_changed(self, idx):
        name = self._tabs.tabText(idx)
        if name not in getattr(self, "_dirty_tabs", {name}):
            return
        self._render_tab(idx)

    def _render_tab(self, idx):
        name = self._tabs.tabText(idx)
        getattr(self, "_dirty_tabs", set()).discard(name)
        if name == "Draft Board":
            self._refresh_board(self._state())
        elif name == "Available":
            self._reload_available()
        elif name == "Shortlist":
            self._reload_shortlist()
        elif name == "Assistant GM":
            self._reload_assistant()
        elif name == "Queue":
            self._reload_queue()
        elif name == "Projected":
            self._reload_projected()
        elif name == "My Picks":
            self._refresh_mypicks(self._state())
        elif name == "Buzz":
            self._reload_buzz()
        elif name == "Trade Feed":
            self._reload_trades()
        elif name == "Grades":
            self._reload_grades()

    def _clear_layout(self, layout):
        clear_layout(layout)


    # -- preseason war room (no live draft) ------------------------------
    # Was: one note + three short panels stretched over a void. Now the
    # honest preseason state fills the tab: hero tiles, the real class
    # board (scout-belief ranges), your actual pick capital, needs /
    # holes / age curve, young core and class snapshot, next steps.
    def _pick_capital(self):
        team = _user_team(self.game)
        by_year = {}
        try:
            raw = getattr(team, "draft_picks", None) or {}
            for year, picks in dict(raw).items():
                rows = []
                for pk in list(picks or []):
                    rows.append((int(getattr(pk, "round", 0) or 0),
                                 str(getattr(pk, "original_team", "") or "")))
                if rows:
                    by_year[str(year)] = sorted(rows)
        except Exception:
            _logger.debug("suppressed exception", exc_info=True)
        return by_year


    def _dense_panel(self, title, rows, accent):
        from .base import make_panel
        return make_panel(title, rows, accent)

    def _preseason_widget(self, kind="board"):
        from collections import Counter
        from PySide6.QtWidgets import QGridLayout
        from .base import (context_panels, make_panel, soul_hero,
                           team_accent, top_player_rows)
        accent = team_accent(self.game)
        cls = self._cached_available()
        capital = self._pick_capital()
        n_picks = sum(len(v) for v in capital.values())
        next_year = sorted(capital)[0] if capital else ""
        titles = {
            "board": ("Draft war room — preseason",
                      "No draft in progress. The entry draft runs "
                      "June 23–25; until then this is your board, your "
                      "pick capital and the class to scout."),
            "shortlist": ("Shortlist — nobody circled yet",
                          "Your war-room shortlist is empty (capped at 8). "
                          "Circle names from the top of the class below, "
                          "then add them from the Available tab."),
            "mypicks": ("Your picks — preseason capital",
                        "No draft in progress, so no slots are on the "
                        "clock. This is the pick capital you carry into "
                        "draft day."),
            "buzz": ("Draft buzz — quiet, for now",
                     "The rumour mill fires up once the class takes "
                     "shape and picks start moving. The names driving "
                     "the conversation so far:"),
            "trades": ("Trade feed — no draft-day deals yet",
                       "Deals made on draft day land here, newest first. "
                       "Until then, this is the capital you could move."),
            "grades": ("Grades — nothing to grade yet",
                       "Grades post here once a draft finishes (or "
                       "mid-draft as a live projection). The roster "
                       "you are grading against:"),
        }
        title, sub = titles.get(kind, titles["board"])
        wrap = QWidget()
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        top_name = cls[0]["name"] if cls else "class not generated"
        lay.addWidget(soul_hero(title, sub, [
            ("Draft class", f"{len(cls)} prospects" if cls else "—"),
            ("Your picks", f"{n_picks}" + (f" · next {next_year}" if next_year else "")),
            ("Top of class", top_name),
            ("Draft day", "June 23–25"),
        ], accent))
        grid = QGridLayout()
        grid.setSpacing(8)
        class_rows = [
            (f"#{i} {c['name']} ({c['position']})",
             f"{c.get('ovr_text') or c['overall']} · POT {c.get('pot_text') or c.get('potential') or '—'}")
            for i, c in enumerate(cls[:12], 1)] or [
            ("No draft class generated yet", "scout the league meanwhile")]
        cap_rows = []
        for year in sorted(capital):
            for rnd, orig in capital[year][:7]:
                cap_rows.append((f"{year} · Round {rnd}",
                                 orig if orig and orig != getattr(
                                     _user_team(self.game), "team_name", "")
                                 else "your own"))
        cap_rows = cap_rows[:12] or [("No picks on file", "")]
        ctx = context_panels(self.game, context="draft")
        pos_counts = Counter(c["position"] for c in cls)
        snap_rows = [(f"{pos} in class", str(n))
                     for pos, n in pos_counts.most_common()] or [
            ("Class not generated", "")]
        snap_rows += [("Ages", ", ".join(
            f"{a}: {n}" for a, n in sorted(
                Counter(c["age"] for c in cls).items())) or "—")]
        needs = list(ctx[0][1]) if len(ctx) > 0 else []
        holes = list(ctx[2][1]) if len(ctx) > 2 else []
        age = list(ctx[1][1]) if len(ctx) > 1 else []
        panels = [
            ("Top of the class (scout belief)", class_rows),
            ("Your pick capital",
             cap_rows + [("Total picks", str(n_picks))]),
            ("Needs + holes opening up", (needs + holes)[:12]),
            ("Age curve + class snapshot", (age + snap_rows)[:12]),
            ("Young core already here", top_player_rows(self.game, 12)),
            ("Pipeline already here",
             top_player_rows(self.game, 12, pool="prospects")),
        ]
        if kind in ("trades", "mypicks"):
            panels[0], panels[1] = panels[1], panels[0]
        for i, (ptitle, rows) in enumerate(panels):
            grid.addWidget(self._dense_panel(ptitle, rows, accent),
                           i // 3, i % 3)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        grid.setRowStretch(0, 1)
        grid.setRowStretch(1, 1)
        lay.addLayout(grid, 1)
        btns = QHBoxLayout()
        btns.setSpacing(8)
        for label, fn in (
                ("Scout the class →", lambda: self._navigate("scouting")),
                ("Draft Central →", lambda: self._navigate("draft_central")),
                ("Available prospects", lambda: self._tabs.setCurrentIndex(1)),
                ("Trade Center →", lambda: self._navigate("trades"))):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, f=fn: f())
            btns.addWidget(b)
        btns.addStretch()
        lay.addLayout(btns)
        return wrap

    def _fill_preseason(self, layout, kind):
        layout.setAlignment(Qt.Alignment())
        layout.addWidget(self._preseason_widget(kind), 1)

    def _refresh_board(self, state):
        from .fantasy_draft import _ElideLabel
        inner = self._tab_inner(self._board_tab)
        layout = inner.layout()
        self._clear_layout(layout)
        if not state.get("active"):
            self._fill_preseason(layout, "board")
            return
        layout.setAlignment(Qt.AlignTop)
        layout.setSpacing(BOARD_ROW_SPACING)
        layout.setContentsMargins(6, 6, 6, 6)
        last_round = None
        for b in state.get("board", []):
            if b.get("round") != last_round:
                last_round = b.get("round")
                h = QLabel(f"Round {last_round}"
                           if last_round else "Picks")
                h.setObjectName("section-header")
                h.setMinimumHeight(32)
                layout.addWidget(h)
            row = QHBoxLayout()
            row.setContentsMargins(10, 7, 10, 7)
            row.setSpacing(10)
            num = QLabel(f"#{b['overall']}")
            num.setFixedWidth(64)
            style_text(num, None, 13, "bold")
            row.addWidget(num)
            owner = _ElideLabel(
                b.get("owner", "")
                + (" \u2b50" if b.get("is_user_pick") else "")
                + ("  \u23f1 ON THE CLOCK"
                   if b.get("is_current") and not b.get("made")
                   else ""))
            style_text(owner, None, 13, 600)
            owner.setMaximumWidth(320)
            owner.setToolTip(b.get("owner", ""))
            row.addWidget(owner, 2)
            pr = b.get("prospect") or {}
            if b.get("made"):
                from .base import avatar_icon, pos_pill
                from types import SimpleNamespace
                _face = QLabel(); _face.setPixmap(avatar_icon(
                    SimpleNamespace(full_name=pr.get("name", "?"),
                                    id=pr.get("id", pr.get("name")),
                                    primary_position=pr.get("position", "")),
                    size=32).pixmap(32, 32))
                _face.setFixedSize(32, 32)
                row.addWidget(_face)
                row.addWidget(pos_pill(pr.get("position") or "?"))
                pl = _ElideLabel(
                    f"{pr.get('name', '?')}"
                    f"{'  ' + str(pr['position']) if pr.get('position') else ''}"
                    f"{' · ' + str(pr['age']) + ' yrs' if pr.get('age') else ''}"
                    f"{' · OVR ' + str(pr.get('ovr_text') or pr['overall']) if pr.get('overall') else ''}")
                style_text(pl, None, 13, 700)
            else:
                pl = _ElideLabel("On the clock\u2026"
                                 if b.get("is_current")
                                 else "To be selected...")
                style_text(pl, "muted", 13)
            row.addWidget(pl, 3)
            wrap = QWidget()
            wrap.setLayout(row)
            wrap.setMinimumHeight(BOARD_ROW_H)
            wrap.setMinimumWidth(0)
            if b.get("is_current"):
                style_text(wrap, None, None, None, extra=f"background: {TOKENS['border']}; border: 1px solid {TOKENS['accent']}; border-radius: 6px;")
            elif b.get("is_user_pick"):
                style_text(wrap, None, None, None, extra=f"background: {TOKENS['border']}; border-radius: 6px;")
            layout.addWidget(wrap)

    # -- Available tab ---------------------------------------------------
    def _on_av_pos(self, pos):
        self._avail_pos = pos
        self._reload_available()

    def _on_av_q(self, text):
        self._avail_q = text
        if not hasattr(self, "_av_q_timer"):
            self._av_q_timer = QTimer(self); self._av_q_timer.setSingleShot(True)
            self._av_q_timer.timeout.connect(self._reload_available)
        self._av_q_timer.start(200)  # debounce: was 620ms/keystroke

    def _clear_av_filters(self):
        self._avail_pos = "All"; self._avail_q = ""
        for _combo in (getattr(self, "_av_arch", None),
                       getattr(self, "_av_amb", None),
                       getattr(self, "_av_pers", None),
                       getattr(self, "_av_sort", None)):
            if _combo is not None:
                _combo.blockSignals(True); _combo.setCurrentIndex(0)
                _combo.blockSignals(False)
        if getattr(self, "_pos_group", None) is not None:
            self._pos_group.buttons()[0].setChecked(True)
        if getattr(self, "_av_q", None) is not None:
            self._av_q.blockSignals(True); self._av_q.clear()
            self._av_q.blockSignals(False)
        self._reload_available()

    def _reload_available(self):
        _sb=self._avail_list.verticalScrollBar(); _pos=_sb.value()
        _all = self._cached_available()
        def _data(name):
            _c = getattr(self, name, None)
            return _c.currentData() if _c is not None else ""
        self._avail = filter_prospects(
            _all, self._avail_pos, self._avail_q,
            archetype=_data("_av_arch"), ambition=_data("_av_amb"),
            personality=_data("_av_pers"))
        if hasattr(self, "_av_count"):
            self._av_count.setText(
                f"{len(self._avail)} of {len(_all)} prospects match" + (f" — showing first 120, refine to narrow" if len(self._avail)>120 else ""))
        mode = (self._av_sort.currentIndex()
                if hasattr(self, "_av_sort") else 0)
        if mode == 1:
            self._avail.sort(key=lambda d: -(d.get("overall") or 0))
        elif mode == 2:
            _g = {"A+": 12, "A": 11, "A-": 10, "B+": 9, "B": 8,
                  "B-": 7, "C+": 6, "C": 5, "C-": 4, "D+": 3,
                  "D": 2, "D-": 1}
            self._avail.sort(
                key=lambda d: -_g.get(str(d.get("potential") or ""), 0))
        elif mode == 3:
            self._avail.sort(key=lambda d: d.get("age") or 99)
        _sel_id = str(self._selected.get("id")) if self._selected else None
        _sel = next((p for p in _all
                     if str(p.get("id")) == _sel_id), None) \
            if _sel_id else None
        self._selected = _sel
        for _b in (self._btn_draft, self._btn_short,
                   getattr(self, "_btn_queue", None)):
            if _b is not None:
                _b.setEnabled(_sel is not None)
        self._avail_list.clear()
        self._avail_rows = []
        if not self._avail:
            self._avail_list.addItem(
                "No prospects match — the class may not be generated "
                "yet, or the filter/search is hiding everyone. "
                "Clear the search or pick All.")
        for p in self._avail[:120]:  # people-rows heavier; filters see all
            item = QListWidgetItem()
            row = ProspectRow(p, on_name=self._open_profile)
            item.setSizeHint(row.sizeHint())
            self._avail_list.addItem(item)
            self._avail_list.setItemWidget(item, row)
            self._avail_rows.append(row)
            item.setData(Qt.UserRole, p)
            if _sel is not None and str(p.get("id")) == _sel_id:
                row.set_selected(True)
                self._avail_list.setCurrentItem(item)
        QTimer.singleShot(0, lambda: _sb.setValue(min(_pos, _sb.maximum())))

    def _on_avail_clicked(self, item):
        p = item.data(Qt.UserRole)
        self._selected = p
        for r in getattr(self, "_avail_rows", []):
            r.set_selected(r._prospect is p)
        self._btn_draft.setEnabled(True)
        self._btn_short.setEnabled(True)
        if hasattr(self, "_btn_queue"):
            self._btn_queue.setEnabled(True)

    def _on_avail_double_clicked(self, item):
        p = item.data(Qt.UserRole)
        if p:
            self._selected = p
            self._ask_draft_confirm(p)

    def _ask_draft_confirm(self, p):
        reply = modal.question(
            self, "Confirm Draft Pick",
            f"Draft {p['name']} ({p['position']}, "
            f"{p.get('ovr_text') or p['overall']} OVR est.)? "
            "This cannot be undone.",
            QMessageBox.Cancel | QMessageBox.Ok,
            QMessageBox.Cancel)
        if reply != QMessageBox.Ok:
            return
        ok, msg = do_draft_pick(self.game, p["id"])
        if not ok:
            modal.warning(self, "Draft", msg)
        else:
            # Celebration/feedback: pick landed (was a silent refresh).
            try:
                from native_ui.sound_hooks import play
                play("confirm")
                self.main_window.statusBar().showMessage(
                    f"🎉 Drafted {p['name']} ({p['position']}, "
                    f"{p.get('ovr_text') or p['overall']} OVR est.)",
                    6000)
            except Exception:
                _logger.debug("suppressed exception", exc_info=True)
        self.set_pace("off")
        self.refresh()

    def _on_draft_selected(self):
        if self._selected:
            self._ask_draft_confirm(self._selected)

    def _on_scout(self):
        p = self._selected
        if not p:
            modal.information(self, "Scout Report",
                                    "Select a prospect first.")
            return
        rep = scout_report(self.game, p["id"])
        if rep.get("error"):
            modal.warning(self, "Scout Report", rep["error"])
            return
        modal.exec_dialog(ScoutDialog(rep, self))

    def _on_shortlist_add(self):
        if self._selected:
            shortlist_add(self.game, self._selected["id"])
            self._reload_shortlist()

    def _on_trade_pick(self):
        info = trade_pick_info(self.game)
        if not info.get("can_trade"):
            modal.warning(self, "Trade This Pick",
                                info.get("reason",
                                         "Cannot trade this pick."))
            return
        dlg = TradePickDialog(self.game, info, self)
        if modal.exec_dialog(dlg) == QDialog.Accepted:
            self.refresh()

    # -- Shortlist tab ---------------------------------------------------
    def _reload_shortlist(self):
        inner = self._tab_inner(self._short_tab)
        layout = inner.layout()
        self._clear_layout(layout)
        layout.setAlignment(Qt.AlignTop)
        rows = shortlist_get(self.game)
        note = QLabel("Your war-room shortlist -- prospects you're "
                      "watching. Capped at 8.")
        style_text(note, "muted", 12)
        layout.addWidget(note)
        if not rows:
            layout.removeWidget(note)
            note.deleteLater()
            self._fill_preseason(layout, "shortlist")
            return
        for p in rows:
            h = QHBoxLayout()
            card = ProspectRow(p, on_name=self._open_profile)
            h.addWidget(card, 1)
            rm = QPushButton("Remove")
            rm.clicked.connect(
                lambda _=False, pid=p["id"]: self._shortlist_remove(pid))
            h.addWidget(rm)
            wrap = QWidget()
            wrap.setLayout(h)
            layout.addWidget(wrap)

    def _shortlist_remove(self, pid):
        shortlist_remove(self.game, pid)
        self._reload_shortlist()

    # -- Assistant GM / Queue / Projected (fantasy-room parity) -------
    def _on_queue_add(self):
        if self._selected:
            queue_action(self.game, "add", self._selected["id"])
            self._reload_queue()

    def _queue_act(self, action, pid):
        queue_action(self.game, action, pid)
        self._reload_queue()

    def _prospect_row_with(self, p, buttons):
        h = QHBoxLayout()
        h.addWidget(ProspectRow(p, on_name=self._open_profile), 1)
        for label, fn in buttons:
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, f=fn: f())
            h.addWidget(b)
        wrap = QWidget()
        wrap.setLayout(h)
        return wrap

    def _reload_assistant(self):
        inner = self._tab_inner(self._assistant_tab)
        layout = inner.layout()
        self._clear_layout(layout)
        layout.setAlignment(Qt.AlignTop)
        note = QLabel("Assistant GM — needs-aware board (belief OVR + "
                      "ceiling + thin/old spots in your pipeline).")
        style_text(note, "muted", 12)
        layout.addWidget(note)
        recs = assistant_recommendations(self.game, 12)
        if not recs:
            layout.addWidget(QLabel(
                "No prospects to recommend — the class may not be "
                "generated yet."))
            return
        for i, p in enumerate(recs, 1):
            head = QLabel(f"{i}. {p['name']} — {p['why']} "
                          f"(score {p['score']})")
            style_text(head, None, 13, "bold")
            layout.addWidget(head)
            layout.addWidget(self._prospect_row_with(p, [
                ("+ Queue", lambda pid=p["id"]:
                    self._queue_act("add", pid)),
                ("+ Shortlist", lambda pid=p["id"]:
                    shortlist_add(self.game, pid)),
            ]))

    def _reload_queue(self):
        inner = self._tab_inner(self._queue_tab)
        layout = inner.layout()
        self._clear_layout(layout)
        layout.setAlignment(Qt.AlignTop)
        note = QLabel("Ordered queue — auto-pick drafts the top "
                      "still-available name on your clock; if the "
                      "queue is empty it takes Assistant GM #1.")
        style_text(note, "muted", 12)
        note.setWordWrap(True)
        layout.addWidget(note)
        auto = QPushButton("Auto-pick (top queued / Assistant #1)")
        auto.setObjectName("primary-btn")
        auto.clicked.connect(self._on_queue_auto)
        layout.addWidget(auto)
        rows = queue_get(self.game)
        if not rows:
            layout.addWidget(QLabel(
                "Queue empty — add prospects from Available or "
                "Assistant GM, or quick-add the Assistant's top five:"))
            for p in assistant_recommendations(self.game, 5):
                layout.addWidget(self._prospect_row_with(p, [
                    ("+ Queue", lambda pid=p["id"]:
                        self._queue_act("add", pid)),
                ]))
            return
        for i, p in enumerate(rows, 1):
            head = QLabel(f"#{i} in queue")
            style_text(head, "muted", 12, "bold")
            layout.addWidget(head)
            layout.addWidget(self._prospect_row_with(p, [
                ("↑", lambda pid=p["id"]: self._queue_act("up", pid)),
                ("↓", lambda pid=p["id"]: self._queue_act("down", pid)),
                ("Remove", lambda pid=p["id"]:
                    self._queue_act("remove", pid)),
            ]))

    def _on_queue_auto(self):
        ok, msg = queue_auto_pick(self.game)
        if not ok:
            modal.warning(self, "Queue", msg)
        self.set_pace("off")
        self.refresh()

    def _reload_projected(self):
        inner = self._tab_inner(self._projected_tab)
        layout = inner.layout()
        self._clear_layout(layout)
        layout.setAlignment(Qt.AlignTop)
        d = projected_depth(self.game)
        head = QLabel(
            f"{d['team']} projected depth — roster, farm, prospects"
            + (f" · picks left: "
               f"{', '.join('#%d' % x for x in d['user_picks_left'][:8])}"
               if d["user_picks_left"] else ""))
        style_text(head, None, 14, "bold")
        head.setWordWrap(True)
        layout.addWidget(head)
        if d["haul"]:
            title = QLabel("DRAFTED THIS YEAR")
            style_text(title, "muted", 12, "bold"); layout.addWidget(title)
            for h in d["haul"]:
                from .base import draft_people_row, pill_label
                frame = draft_people_row(h)
                frame.layout().insertWidget(
                    0, pill_label(f"#{h['overall_pick']}",
                                  "#713f12", "#fde68a"))
                layout.addWidget(frame)
        for label, rows in d["groups"].items():
            title = QLabel(f"{label.upper()} ({len(rows)})")
            style_text(title, "muted", 12, "bold")
            layout.addWidget(title)
            for pos in ("C", "LW", "RW", "LD", "RD", "G"):
                at = [r for r in rows if r["position"] == pos]
                if not at:
                    continue
                from .base import draft_people_row
                for r in at[:8]:
                    layout.addWidget(draft_people_row(r))
        # Needs read under the depth chart (was a bottom void).
        recs = assistant_recommendations(self.game, 3)
        if recs:
            title = QLabel("ASSISTANT GM — DRAFT FOR THE HOLES")
            style_text(title, "muted", 12, "bold")
            layout.addWidget(title)
            for p in recs:
                layout.addWidget(self._prospect_row_with(p, [
                    ("+ Queue", lambda pid=p["id"]:
                        self._queue_act("add", pid))]))
                why = QLabel(p["why"]); why.setWordWrap(True)
                style_text(why, "muted", 12); layout.addWidget(why)

    # -- My Picks tab ----------------------------------------------------
    def _refresh_mypicks(self, state):
        inner = self._tab_inner(self._mypicks_tab)
        layout = inner.layout()
        self._clear_layout(layout)
        layout.setAlignment(Qt.AlignTop)
        if not state.get("active"):
            self._fill_preseason(layout, "mypicks")
            return
        mine = [b for b in state.get("board", [])
                if b.get("is_user_pick")]
        if not mine:
            layout.addWidget(QLabel("You have no picks in this draft."))
            return
        for b in mine:
            if b.get("made"):
                pr = dict(b.get("prospect") or {})
                from .base import draft_people_row, pill_label
                frame = draft_people_row(
                    pr, on_name=lambda _pr=pr: self._open_profile(_pr))
                frame.layout().insertWidget(
                    0, pill_label(f"#{b['overall']} R{b['round']}",
                                  "#713f12", "#fde68a"))
                layout.addWidget(frame)
            else:
                lab = QLabel(f"#{b['overall']}  Round {b['round']}  -- "
                             "Available (your pick to make)")
                style_text(lab, None, None, "bold")
                layout.addWidget(lab)

    # -- Buzz tab --------------------------------------------------------
    def _reload_buzz(self):
        inner = self._tab_inner(self._buzz_tab)
        layout = inner.layout()
        self._clear_layout(layout)
        layout.setAlignment(Qt.AlignTop)
        items = buzz_items(self.game)
        if not items:
            self._fill_preseason(layout, "buzz")
            return
        for it in items:
            box = QGroupBox()
            bl = QVBoxLayout(box)
            top = QHBoxLayout()
            kind = QLabel(_BUZZ_KINDS.get(it.get("kind"), "Pick"))
            style_text(kind, "accent_light", 12, "bold")
            top.addWidget(kind)
            if it.get("overall"):
                top.addWidget(QLabel(f"Pick #{it['overall']}"))
            if it.get("team"):
                tb = QPushButton(it["team"])
                tb.setFlat(True)
                tb.setCursor(Qt.PointingHandCursor)
                style_text(tb, "accent_light", None, None, extra="text-align: left; padding: 0;")
                tb.clicked.connect(
                    lambda _=False: self._navigate("team"))
                top.addWidget(tb)
            top.addStretch()
            bl.addLayout(top)
            title = QLabel(f"<b>{it.get('title', '')}</b>")
            title.setWordWrap(True)
            bl.addWidget(title)
            text = QLabel(it.get("text", ""))
            text.setWordWrap(True)
            style_text(text, "text_soft")
            bl.addWidget(text)
            if it.get("prospect_id"):
                sb = QPushButton("View scout report \u2192")
                sb.setFlat(True)
                sb.setCursor(Qt.PointingHandCursor)
                style_text(sb, "accent_light", None, None, extra="text-align: left; padding: 0;")
                pid = it["prospect_id"]
                sb.clicked.connect(
                    lambda _=False, _pid=pid: self._open_scout(_pid))
                bl.addWidget(sb)
            layout.addWidget(box)

    def _open_scout(self, pid):
        rep = scout_report(self.game, pid)
        if rep.get("error"):
            modal.warning(self, "Scout Report", rep["error"])
            return
        modal.exec_dialog(ScoutDialog(rep, self))

    # -- Trade feed tab --------------------------------------------------
    def _reload_trades(self):
        inner = self._tab_inner(self._trades_tab)
        layout = inner.layout()
        self._clear_layout(layout)
        layout.setAlignment(Qt.AlignTop)
        deals = trade_feed(self.game)
        if not deals:
            self._fill_preseason(layout, "trades")
            return
        for d in deals:
            box = QGroupBox()
            bl = QVBoxLayout(box)
            top = QHBoxLayout()
            kind = QLabel("Rumor" if d["kind"] == "rumor" else "Deal")
            kind.setStyleSheet(
                f"color: {TOKENS["gold"]}; font-weight: bold;"
                if d["kind"] == "rumor"
                else f"color: {TOKENS["good"]}; font-weight: bold;")
            top.addWidget(kind)
            if d.get("year"):
                top.addWidget(QLabel(str(d["year"])))
            top.addStretch()
            bl.addLayout(top)
            text = QLabel(d["text"])
            text.setWordWrap(True)
            bl.addWidget(text)
            if d.get("teams"):
                chips = QHBoxLayout()
                for tn in d["teams"]:
                    tb = QPushButton(tn)
                    tb.setFlat(True)
                    tb.setCursor(Qt.PointingHandCursor)
                    style_text(tb, "accent_light", None, None, extra="padding: 0;")
                    tb.clicked.connect(
                        lambda _=False: self._navigate("team"))
                    chips.addWidget(tb)
                chips.addStretch()
                bl.addLayout(chips)
            layout.addWidget(box)

    # -- Grades tab ------------------------------------------------------
    def _reload_grades(self):
        inner = self._tab_inner(self._grades_tab)
        layout = inner.layout()
        self._clear_layout(layout)
        data = draft_grades(self.game)
        rows = data.get("grades") or []
        if not rows:
            self._fill_preseason(layout, "grades")
            return
        head = QLabel(
            f"{'Live Projection' if data.get('source') == 'live' else 'Final Grades'}"
            + (f" -- {data['year']} Entry Draft" if data.get("year")
               else ""))
        head.setObjectName("section-header")
        layout.addWidget(head)
        if data.get("note"):
            note = QLabel(data["note"])
            note.setWordWrap(True)
            style_text(note, "muted", 12)
            layout.addWidget(note)
        tree = QTreeWidget()
        tree.setHeaderLabels(["Team", "Grade", "Score"])
        tree.setColumnWidth(0, 260)
        for i, g in enumerate(rows):
            top = QTreeWidgetItem(
                tree, [f"{i + 1}. {g['name']}", g["grade"],
                       f"{g['score']:.2f}\u00d7"])
            from .base import team_icon
            _ic = team_icon(g["name"])
            if _ic is not None:
                top.setIcon(0, _ic)
            top.setBackground(1, self._grade_bg(g.get("color")))
            for p in g.get("picks") or []:
                delta = p.get("delta", 0)
                dstr = f"{'+' if delta >= 0 else ''}{delta:,}"
                _child = QTreeWidgetItem(
                    top, [f"#{p['overall']} Rd {p['round']} "
                          f"{p['player']}", "",
                          f"slot {p['expected']:,} vs value "
                          f"{p['value']:,} ({dstr})"])
                from .base import avatar_icon
                from types import SimpleNamespace
                _child.setIcon(0, avatar_icon(SimpleNamespace(
                    full_name=p["player"], id=p["player"],
                    primary_position="")))
            if not g.get("picks"):
                QTreeWidgetItem(
                    top, ["Graded on total player value vs expected slot "
                          "value across the class (engine curve): "
                          f"{g['score']:.2f}\u00d7 expected value.", "",
                          ""])
        tree.expandToDepth(0)
        layout.addWidget(tree, 1)

    @staticmethod
    def _grade_bg(color):
        try:
            return QBrush(QColor(str(color or TOKENS["faint"])))
        except Exception:
            return QBrush(QColor(TOKENS["faint"]))

    # -- pace / clock ----------------------------------------------------
    def set_pace(self, mode):
        self._stop_pace()
        self._pace = mode
        for m, b in self._pace_btns.items():
            b.setChecked(m == mode)
        if mode == "off":
            self.refresh()
            return
        if mode == "sim":
            self._sim_timer.start()
            self.refresh()
            return
        self._pace_left = _PACE_SECS.get(mode, 8)
        self._pace_timer.start()
        self.refresh()

    def _stop_pace(self):
        self._pace_timer.stop()
        self._sim_timer.stop()
        self._pace = "off"
        for m, b in self._pace_btns.items():
            b.setChecked(m == "off")

    def _pace_tick(self):
        # Never pace-sim the user's own pick: starting pace while on
        # the clock (or arriving there) used to auto-draft for him.
        state = self._state()
        cur = next((b for b in state.get("board", [])
                    if b.get("is_current")), None)
        if not state.get("active") or (
                cur and cur.get("is_user_pick") and not cur.get("made")):
            self.set_pace("off")
            return
        self._pace_left -= 1
        if self._pace_left <= 0:
            self._pace_left = _PACE_SECS.get(self._pace, 8)
            ok, _msg = do_sim_pick(self.game)
            if not ok:
                self.set_pace("off")
                return
            self.refresh()
            state = self._state()
            if not state.get("active") or getattr(self, "_on_clock_user",
                                                  False):
                self.set_pace("off")
        else:
            self._clock_time.setText(f"{self._pace_left}s")

    def _sim_tick(self):
        # "My pick" mode: sim one pick at a time until the user's pick
        # is on the clock (or the draft ends).
        state = get_draft_state(self.game)
        if not state.get("active"):
            self.set_pace("off")
            return
        cur = next((b for b in state.get("board", [])
                    if b.get("is_current")), None)
        if cur and cur.get("is_user_pick") and not cur.get("made"):
            self.set_pace("off")
            return
        ok, _msg = do_sim_pick(self.game)
        if not ok:
            self.set_pace("off")
            return
        self.refresh()

    def _on_sim_pick(self):
        ok, msg = do_sim_pick(self.game)
        if not ok:
            modal.warning(self, "Sim Pick", msg)
        self.refresh()

    # -- incoming calls --------------------------------------------------
    def _call_poll(self):
        if self._parked_call is not None:
            return
        try:
            state = get_draft_state(self.game)
        except Exception:
            return
        if not state.get("active"):
            return
        call = ddt_build_call(self.game)
        if call:
            self._parked_call = call
            self.set_pace("off")
            self._show_call(call)

    def _show_call(self, call):
        dlg = IncomingCallDialog(call, self)
        modal.exec_dialog(dlg)
        action = dlg.action
        self._parked_call = None
        if action is None:
            # Dialog closed without answering: treat as decline so it
            # doesn't park forever, but let it re-ring on a later pick.
            _ddt_store(self.game, None)
            self.refresh()
            return
        if action == "counter":
            _ddt_store(self.game, call)  # stays parked (web parity)
            self._parked_call = call
        ok, msg, deeplink = ddt_answer(self.game, action)
        if action == "counter":
            self._parked_call = None
            modal.information(
                self, "Counter Offer",
                "Their offer is staged in the Trade Center.\n"
                f"{(deeplink or {}).get('note', '')}\n\n"
                "Adjust the assets there to send your counter.")
            self._navigate("trades")
        elif action == "accept":
            if ok:
                modal.information(self, "Trade Accepted", msg)
            else:
                modal.warning(self, "Trade Failed", msg)
        self.refresh()
