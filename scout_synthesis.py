# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Scout synthesis (Item 5): consensus board, disagreement, reliability.

The department used to hold ONE report per player (first scout to file
owns it), so two scouts could never visibly disagree and no scout's
potential grades were ever graded against what the player became.
This module is the synthesis layer on top of the filed reports:

  Opinions     every scout's filed potential grade on a player, kept
               per scout (team.scout_synthesis, plain dict, save-safe).
               Harvested from scouting_reports (sync_from_reports) and
               from cross-checks: a second scout independently files
               on a player another scout already reported on.
  Consensus    the club's board: reliability/accuracy/viewings-weighted
               mean of the filed opinions, ranked against the public
               consensus grade, with the lean (our grade - public)
               and rank delta named per row.
  Disagreement opinion spread in ladder rungs; >=3 rungs is a split
               room, flagged on the board and filterable in the UI.
  Reliability  opinions are frozen with their season and graded once
               the outcome is public knowledge (mature: 3+ seasons on
               and age 23+, or age 26+ a season on): outcome tier from
               career NHL games/production -- public counting stats,
               never sealed truth. Per scout: graded n, mean absolute
               error (rungs), bias (+ = optimistic), exact / within-1
               rates. Reliability then WEIGHTS the consensus (shrunk
               toward 1.0 until 5+ graded calls), so a scout who keeps
               missing moves the board less. It is consumed, not just
               displayed.

Fog architecture (enforced, not aspirational):
  * CONSUMPTION -- consensus_board, disagreement, reliability stats,
    outcome grading -- reads only filed opinions, the public consensus
    grade (player.potential_grade), card identity (name/age/position)
    and public career counting stats. It never reads sealed truth
    (true_potential_grade, true attributes, overall_rating). The
    label-swap test proves it: swap every sealed field between two
    players with identical cards/opinions and the board is identical.
  * PRODUCTION -- a scout watching a player and filing a grade --
    necessarily centres on what the player really is, exactly like
    ScoutingReport._scout_potential_and_projections and
    scouting_profiles.file_ai_belief. That read is isolated in the
    single function _produce_cross_check_grade; an AST guard test
    fails if any other function in this module touches a sealed name.
  * audit_payload() rejects sealed keys anywhere in a board payload
    (fog_integrity.SEALED_KEYS), so a future field cannot smuggle
    truth onto the synthesis screen.
"""
from __future__ import annotations

import hashlib
import math
from datetime import date
from typing import Any, Dict, List, Optional

VERSION = 1
SPLIT_RUNGS = 3          # opinion spread that counts as a split room
MAX_OPINIONS_PER_PLAYER = 8
MAX_PLAYERS_TRACKED = 600
_RELIABILITY_MIN_GRADED = 5   # below this, weight stays neutral
_ACCURACY_WEIGHT = {"A": 1.6, "B": 1.3, "C": 1.0, "D": 0.7, "F": 0.45}


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

def ensure_synthesis(team: Any) -> Dict[str, Any]:
    """team.scout_synthesis, backfilled for old saves. Plain dict:
    {version, opinions: {pid: [opinion, ...]},
     reliability: {scout_id: {name, graded, abs_err, bias_sum, exact,
                             within1, history: [...]}},
     graded_keys: [\"pid|scout_id|season\", ...]}"""
    state = getattr(team, "scout_synthesis", None)
    if not isinstance(state, dict):
        state = {}
        try:
            team.scout_synthesis = state
        except Exception:
            pass
    state.setdefault("version", VERSION)
    if not isinstance(state.get("opinions"), dict):
        state["opinions"] = {}
    if not isinstance(state.get("reliability"), dict):
        state["reliability"] = {}
    if not isinstance(state.get("graded_keys"), list):
        state["graded_keys"] = []
    return state


def _scout_id(scout: Any) -> str:
    return str(getattr(scout, "id", "") or
               getattr(scout, "full_name", "") or "")


def _grade_rank(grade: Any) -> Optional[int]:
    from grade_ladder import normalize_grade, grade_rank
    g = normalize_grade(grade)
    return grade_rank(g) if g else None


def record_opinion(team: Any, player: Any, scout: Any, grade: Any,
                   accuracy: str = "F", viewings: int = 0,
                   season: int = 0, date_str: str = "",
                   source: str = "report") -> bool:
    """File/replace one scout's opinion on one player.

    One live opinion per (player, scout): a fresher filing replaces
    the scout's own earlier read (his current view), other scouts'
    reads are untouched -- that is what makes disagreement visible.
    The replaced read's frozen snapshot for reliability grading is
    kept in `snapshots` (first filing per season) so a scout cannot
    quietly edit his way to a better track record."""
    from grade_ladder import normalize_grade
    g = normalize_grade(grade)
    pid = str(getattr(player, "id", "") or "")
    sid = _scout_id(scout)
    if not g or not pid or not sid:
        return False
    state = ensure_synthesis(team)
    opinions = state["opinions"]
    if pid not in opinions and len(opinions) >= MAX_PLAYERS_TRACKED:
        # Full book: the player nobody has looked at for longest makes
        # room, so this year's class can still be filed.
        oldest = min(opinions, key=lambda k: max(
            ((int(r.get("season") or 0), str(r.get("date") or ""))
             for r in opinions[k]), default=(0, "")))
        del opinions[oldest]
    rows = opinions.setdefault(pid, [])
    entry = {
        "scout_id": sid,
        "scout_name": str(getattr(scout, "full_name", "") or sid),
        "grade": g,
        "accuracy": str(accuracy or "F").strip().upper()[:1] or "F",
        "viewings": int(viewings or 0),
        "season": int(season or 0),
        "date": str(date_str or ""),
        "source": str(source or "report"),
        "player_name": str(getattr(player, "full_name", "") or ""),
    }
    unchanged = False
    for i, old in enumerate(rows):
        if old.get("scout_id") == sid:
            # The monthly harvest files every old report again. Only a new
            # look is a new opinion to be graded later.
            unchanged = (old.get("grade") == g
                         and old.get("viewings") == entry["viewings"])
            rows[i] = entry
            break
    else:
        rows.append(entry)
        del rows[:-MAX_OPINIONS_PER_PLAYER]
    # Frozen snapshot for reliability: first grade this scout filed on
    # this player in this season stands for grading, whatever he
    # files later.
    snaps = state.setdefault("snapshots", {})
    if isinstance(snaps, dict) and not unchanged:
        key = f"{pid}|{sid}|{int(season or 0)}"
        snaps.setdefault(key, {
            "player_id": pid, "scout_id": sid,
            "scout_name": entry["scout_name"], "grade": g,
            "season": int(season or 0),
            "player_name": entry["player_name"],
            "age_then": int(getattr(player, "age", 0) or 0),
        })
    return True


def sync_from_reports(team: Any, season: int = 0,
                      date_str: str = "") -> int:
    """Harvest filed reports as their filing scout's opinion.
    Idempotent; works on old saves (reports predate synthesis)."""
    reports = getattr(team, "scouting_reports", None) or {}
    n = 0
    for _pid, rep in list(reports.items()):
        player = getattr(rep, "player", None)
        scout = getattr(rep, "scout", None)
        if player is None or scout is None:
            continue
        if record_opinion(team, player, scout,
                          getattr(rep, "scouted_potential", None),
                          accuracy=getattr(rep, "accuracy", "F"),
                          viewings=getattr(rep, "viewings", 0),
                          season=season, date_str=date_str,
                          source="report"):
            n += 1
    return n


# ---------------------------------------------------------------------------
# Cross-checks (production: a second scout files independently)
# ---------------------------------------------------------------------------

def _produce_cross_check_grade(player: Any, scout: Any,
                               season: int) -> Optional[str]:
    """PRODUCTION ONLY -- the one sealed read in this module.

    A scout watching the player: his filed grade centres between the
    public consensus and what the player really is, pulled toward
    truth by judging_player_potential, with seeded noise that narrows
    as JPP rises. Same modelled-perception class as
    ScoutingReport._scout_potential_and_projections and
    scouting_profiles.file_ai_belief. Deterministic per
    (season, scout, player): re-running a cross-check never re-rolls
    a grade, and no sim RNG stream is touched. Everything downstream
    (board, disagreement, reliability) consumes the FILED grade only.
    """
    from grade_ladder import grade_at_rank, grade_rank, normalize_grade
    public = _grade_rank(getattr(player, "potential_grade", ""))
    true_g = normalize_grade(
        getattr(player, "true_potential_grade", "")) or \
        normalize_grade(getattr(player, "potential_grade", ""))
    if true_g is None:
        return None
    true_rank = grade_rank(true_g)
    if public is None:
        public = true_rank
    jpp = float(getattr(scout, "judging_player_potential", 50) or 50)
    jpp = max(1.0, min(100.0, jpp))
    pull = 0.25 + 0.65 * (jpp / 100.0)          # 0.32 .. 0.90 toward truth
    centre = public + pull * (true_rank - public)
    sigma = max(0.45, 1.9 - 1.45 * (jpp / 100.0))  # elite ~0.45 rungs
    key = f"cross-check|{int(season or 0)}|{_scout_id(scout)}|" \
          f"{getattr(player, 'id', '')}"
    digest = hashlib.sha256(key.encode()).digest()
    u1 = (int.from_bytes(digest[:4], "big") + 1) / 4294967297.0
    u2 = int.from_bytes(digest[4:8], "big") / 4294967295.0
    z = math.sqrt(-2.0 * math.log(u1)) * math.cos(2.0 * math.pi * u2)
    rank = int(round(centre + z * sigma))
    return grade_at_rank(max(0, min(11, rank)))


def _scouts(team: Any) -> List[Any]:
    out = []
    for s in getattr(team, "staff", None) or []:
        role = str(getattr(getattr(s, "role", None), "name", "")
                   or getattr(s, "role", "") or "").upper()
        if "SCOUT" in role:
            out.append(s)
    # Head scout first, then by potential eye: cross-checks are led by
    # the department's best judges, rotating so one voice cannot
    # become the whole second opinion.
    def _key(s):
        role = str(getattr(getattr(s, "role", None), "name", "")
                   or getattr(s, "role", "") or "").upper()
        return (0 if "HEAD" in role else 1,
                -float(getattr(s, "judging_player_potential", 0) or 0))
    return sorted(out, key=_key)


def cross_check(team: Any, players: List[Any], season: int = 0,
                date_str: str = "", limit: int = 12) -> Dict[str, Any]:
    """File independent second opinions on the most-reported players
    who only have one voice on file (then top public prospects with
    none). Bounded, idempotent within a season per (scout, player):
    a scout who already opined this season is not re-asked.
    Returns {filed, players: [names]}."""
    state = ensure_synthesis(team)
    scouts = _scouts(team)
    if not scouts or not players:
        return {"filed": 0, "players": []}
    opinions = state["opinions"]

    def _priority(p):
        rows = opinions.get(str(getattr(p, "id", "") or ""), [])
        # One-voice players first (disagreement needs a second voice),
        # then no-voice, by public grade then draft ranking signal.
        bucket = 0 if len(rows) == 1 else 1 if not rows else 2
        pub = _grade_rank(getattr(p, "potential_grade", "")) or 0
        return (bucket, -pub,
                -float(getattr(p, "draft_ranking", 0) or 0))

    filed, names = 0, []
    rotation = 0
    for player in sorted(players, key=_priority):
        if filed >= max(0, int(limit)):
            break
        pid = str(getattr(player, "id", "") or "")
        rows = opinions.get(pid, [])
        if len(rows) >= 3:
            continue  # three voices is a room; spend elsewhere
        have = {r.get("scout_id") for r in rows}
        # Rotate the cross-checker among scouts who have not opined.
        candidates = [s for s in scouts if _scout_id(s) not in have]
        if not candidates:
            continue
        scout = candidates[rotation % len(candidates)]
        rotation += 1
        grade = _produce_cross_check_grade(player, scout, season)
        if grade is None:
            continue
        # A cross-check is a thin read by construction: accuracy from
        # the scout's eye, one viewing. It cannot outweigh a deep
        # filed report in the weighted consensus.
        jpp = float(getattr(scout, "judging_player_potential", 50) or 50)
        acc = "C" if jpp >= 75 else "D" if jpp >= 50 else "F"
        if record_opinion(team, player, scout, grade, accuracy=acc,
                          viewings=1, season=season, date_str=date_str,
                          source="cross-check"):
            filed += 1
            names.append(str(getattr(player, "full_name", "") or pid))
    return {"filed": filed, "players": names}


CROSS_CHECK_DAYS = 7        # one round of viewings a week
CROSS_CHECKS_PER_SCOUT = 2


def ask_for_cross_checks(team: Any, players: List[Any], season: int = 0,
                         date_str: str = "") -> Dict[str, Any]:
    """The GM sends the staff out for second opinions: two names a scout,
    once a week. ``wait``: days until they can go again."""
    state = ensure_synthesis(team)
    last = str(state.get("cross_checked_on") or "")
    if last and date_str:
        gone = (date.fromisoformat(date_str[:10])
                - date.fromisoformat(last)).days
        if 0 <= gone < CROSS_CHECK_DAYS:
            return {"filed": 0, "players": [],
                    "wait": CROSS_CHECK_DAYS - gone}
    res = cross_check(team, players, season=season, date_str=date_str,
                      limit=CROSS_CHECKS_PER_SCOUT * len(_scouts(team)))
    if res["filed"]:
        state["cross_checked_on"] = date_str[:10]
    return res


# ---------------------------------------------------------------------------
# Reliability: scout grades vs realized outcomes (public stats only)
# ---------------------------------------------------------------------------

def _field(player: Any, name: str, default: Any = None) -> Any:
    """Attribute or dict-snapshot read (retired archive rows are dicts)."""
    if isinstance(player, dict):
        return player.get(name, default)
    return getattr(player, name, default)


def outcome_grade(player: Any) -> Optional[str]:
    """Realized tier from PUBLIC career counting stats.

    Skaters: career NHL games + points/game. Goalies: career games
    (no public career save% field is carried, so goalie outcomes cap
    at B+ -- named, not hidden). None when there is nothing public
    to judge yet (no career line at all).

    Production comes from the canonical career ledger
    (league_history.career_totals: sealed season_history stints +
    live season, floored at seeded flat fields) -- NOT the flat
    career_points field, which is seeded once at generation and
    never accrues in play (Player.add_game_stats has no production
    caller), so reading it graded every matured prospect D/F
    regardless of what he became. Longevity uses the widest public
    GP count (nhl_games_played accrues per dressed game); the
    points rate uses the matching ledger pair so a veteran's seeded
    GP cannot dilute a rate whose points only cover sim seasons."""
    from grade_ladder import grade_at_rank
    _pos = _field(player, "primary_position",
                  _field(player, "position", ""))
    pos = str(getattr(_pos, "value", _pos) or "").upper()
    totals = {}
    if not isinstance(player, dict):
        try:
            from league_history import career_totals
            totals = career_totals(player) or {}
        except Exception:
            totals = {}
    else:
        for row in player.get("season_history") or []:
            if isinstance(row, dict):
                totals["games_played"] = totals.get(
                    "games_played", 0) + int(row.get("gp", 0) or 0)
                totals["points"] = totals.get("points", 0) + \
                    int(row.get("g", 0) or 0) + int(row.get("a", 0) or 0)
    ledger_gp = int(totals.get("games_played", 0) or 0)
    ledger_pts = int(totals.get("points", 0) or 0)
    flat_gp = int(_field(player, "career_games", 0) or 0)
    flat_pts = int(_field(player, "career_points", 0) or 0)
    # A coherent seeded flat pair (euro/legacy) wins when it covers
    # more than the ledger; otherwise the ledger pair is the rate.
    if flat_pts > ledger_pts and flat_gp >= ledger_gp and flat_gp:
        rate_gp, rate_pts = flat_gp, flat_pts
    else:
        rate_gp, rate_pts = ledger_gp, ledger_pts
    gp = max(int(_field(player, "nhl_games_played", 0) or 0),
             ledger_gp, flat_gp,
             int(_field(player, "career_games_goalie", 0) or 0))
    if pos in ("G", "GOALIE", "GOALTENDER"):
        # Games played is all a goalie's ledger proves, so the top bands
        # ask for a full career in the crease.
        if gp >= 700:
            return "A"
        if gp >= 550:
            return "A-"
        if gp >= 400:
            return "B+"
        if gp >= 200:
            return "B"
        if gp >= 100:
            return "B-"
        if gp >= 40:
            return "C+"
        if gp >= 10:
            return "C-"
        return "F"
    ppg = (rate_pts / rate_gp) if rate_gp else 0.0
    # (min GP, min PPG, grade) best first.
    for min_gp, min_ppg, grade in (
            (300, 1.15, "A+"), (250, 0.95, "A"), (200, 0.85, "A-"), (200, 0.70, "B+"),
            (150, 0.55, "B"), (120, 0.42, "B-"), (80, 0.32, "C+"),
            (50, 0.22, "C"), (25, 0.12, "C-"), (10, 0.0, "D+"),
            (1, 0.0, "D")):
        if gp >= min_gp and ppg >= min_ppg:
            return grade
    return "F"


def _is_mature(snapshot: Dict[str, Any], player: Any,
               season: int) -> bool:
    """Outcome is public knowledge: enough seasons have passed and
    the player is old enough that the tier is realized, not promised.
    Grading earlier would leak sealed truth through the error."""
    elapsed = int(season or 0) - int(snapshot.get("season", 0) or 0)
    # A retired/archived player's outcome is final and public.
    retired_year = int(_field(player, "retired_year", 0) or 0)
    if retired_year and int(season or 0) >= retired_year:
        return True
    age = int(_field(player, "age", 0) or 0)
    if not age:
        age = int(snapshot.get("age_then", 0) or 0) + max(0, elapsed)
    if elapsed >= 3 and age >= 23:
        return True
    if elapsed >= 1 and age >= 26:
        return True
    return False


def _missing_is_mature(snapshot: Dict[str, Any], season: int) -> bool:
    """Snapshot player is in NO pool (see league_player_index).

    Unsigned busts retire out of the prospects list without an
    archive row, so 'unobservable forever' was survivorship bias:
    the most informative optimistic misses never graded. Five
    seasons on (the unsigned-rights expiry), absence from every
    pool is itself the public outcome. Earlier absence stays
    pending -- he may be in a pool the index cannot see."""
    elapsed = int(season or 0) - int(snapshot.get("season", 0) or 0)
    if elapsed >= 5:
        return True
    age_then = int(snapshot.get("age_then", 0) or 0)
    return elapsed >= 3 and age_then + elapsed >= 26


def league_player_index(league: Any) -> Dict[str, Any]:
    """Every observable player by id, for outcome grading.

    Rosters/AHL/prospects alone lose exactly the busts reliability
    exists to catch: free agents, draft re-entries, the undrafted
    pool and the retired archive (plain-dict snapshots) are public
    outcomes too. Live objects win over archive rows."""
    out: Dict[str, Any] = {}

    def _add(p):
        pid = str(_field(p, "id", "") or
                  _field(p, "player_id", "") or "")
        if pid and pid not in out:
            out[pid] = p

    for team in getattr(league, "teams", None) or []:
        for attr in ("roster", "ahl_roster", "prospects"):
            for p in getattr(team, attr, None) or []:
                _add(p)
    for attr in ("free_agents", "draft_prospects", "draft_reentries",
                 "undrafted_pool"):
        for p in getattr(league, attr, None) or []:
            _add(p)
    for snap in getattr(league, "retired_players", None) or []:
        if isinstance(snap, dict):
            _add(snap)
    return out


def grade_outcomes(team: Any, players_by_id: Dict[Any, Any],
                   season: int = 0, date_str: str = "") -> Dict[str, int]:
    """Grade every mature frozen snapshot once. Idempotent via
    graded_keys. Returns {graded, pending}."""
    state = ensure_synthesis(team)
    snaps = state.get("snapshots") or {}
    graded_keys = set(state.get("graded_keys") or [])
    reliability = state["reliability"]
    graded = pending = 0
    for key, snap in list(snaps.items()):
        if key in graded_keys:
            continue
        player = players_by_id.get(snap.get("player_id")) or \
            players_by_id.get(str(snap.get("player_id")))
        if player is None:
            if not _missing_is_mature(snap, season):
                pending += 1
                continue
            outcome = "F"  # gone from every pool: realized bust
        elif not _is_mature(snap, player, season):
            pending += 1
            continue
        else:
            outcome = outcome_grade(player)
        filed_rank = _grade_rank(snap.get("grade"))
        outcome_rank = _grade_rank(outcome)
        if outcome is None or filed_rank is None or outcome_rank is None:
            pending += 1
            continue
        err = filed_rank - outcome_rank      # + = optimistic
        sid = str(snap.get("scout_id") or "")
        rec = reliability.setdefault(sid, {
            "name": snap.get("scout_name", sid), "graded": 0,
            "abs_err": 0, "bias_sum": 0, "exact": 0, "within1": 0,
            "history": []})
        rec["name"] = snap.get("scout_name", rec.get("name", sid))
        rec["graded"] = int(rec.get("graded", 0)) + 1
        rec["abs_err"] = int(rec.get("abs_err", 0)) + abs(err)
        rec["bias_sum"] = int(rec.get("bias_sum", 0)) + err
        rec["exact"] = int(rec.get("exact", 0)) + (1 if err == 0 else 0)
        rec["within1"] = int(rec.get("within1", 0)) + \
            (1 if abs(err) <= 1 else 0)
        hist = rec.setdefault("history", [])
        hist.append({
            "player": snap.get("player_name", ""), "filed": snap.get("grade"),
            "outcome": outcome, "err": err,
            "season": int(snap.get("season", 0) or 0),
            "graded_date": str(date_str or "")})
        del hist[:-24]
        graded_keys.add(key)
        graded += 1
        # History lives in the reliability record; the frozen
        # snapshot has done its job. Pruning keeps career state
        # bounded (graded_keys still blocks any re-grade).
        snaps.pop(key, None)
    # A grade is filed for the season it is made in, so only this season's
    # keys can come up again.
    state["graded_keys"] = sorted(
        k for k in graded_keys if int(k.rsplit("|", 1)[1]) >= int(season))
    return {"graded": graded, "pending": pending}


def reliability_rows(team: Any) -> List[Dict[str, Any]]:
    """Per-scout track record, best (lowest MAE) first. Scouts with
    filed opinions but no graded outcomes yet are included with
    graded=0 so the department table is complete."""
    state = ensure_synthesis(team)
    names: Dict[str, str] = {}
    pending: Dict[str, int] = {}
    graded_keys = set(state.get("graded_keys") or [])
    for key, snap in (state.get("snapshots") or {}).items():
        sid = str(snap.get("scout_id") or "")
        names.setdefault(sid, snap.get("scout_name", sid))
        if key not in graded_keys:
            pending[sid] = pending.get(sid, 0) + 1
    for rows in state["opinions"].values():
        for r in rows:
            names.setdefault(str(r.get("scout_id") or ""),
                             r.get("scout_name", ""))
    # A scout whose snapshots all graded and whose live opinions were
    # replaced/pruned still owns his track record.
    for sid, rec in (state["reliability"] or {}).items():
        names.setdefault(str(sid), (rec or {}).get("name", str(sid)))
    out = []
    for sid, name in names.items():
        rec = state["reliability"].get(sid) or {}
        graded = int(rec.get("graded", 0) or 0)
        mae = (int(rec.get("abs_err", 0) or 0) / graded) if graded else None
        bias = (int(rec.get("bias_sum", 0) or 0) / graded) if graded else None
        out.append({
            "scout_id": sid, "name": rec.get("name", name),
            "graded": graded, "pending": pending.get(sid, 0),
            "mae": round(mae, 2) if mae is not None else None,
            "bias": round(bias, 2) if bias is not None else None,
            "exact_pct": round(100.0 * int(rec.get("exact", 0) or 0)
                               / graded) if graded else None,
            "within1_pct": round(100.0 * int(rec.get("within1", 0) or 0)
                                 / graded) if graded else None,
            "weight": round(reliability_weight(team, sid), 2),
            "history": list(rec.get("history") or []),
        })
    out.sort(key=lambda r: (r["mae"] is None,
                            r["mae"] if r["mae"] is not None else 99,
                            -r["graded"], r["name"]))
    return out


def reliability_weight(team: Any, scout_id: str) -> float:
    """Consensus weight from track record: neutral until 5+ graded
    calls, then shrunk by sample size; MAE 0 -> ~1.25, MAE 2 -> ~0.75,
    MAE 4+ -> floor 0.45. A scout who keeps missing moves the board
    less -- reliability is consumed here, not just displayed."""
    state = ensure_synthesis(team)
    rec = state["reliability"].get(str(scout_id)) or {}
    graded = int(rec.get("graded", 0) or 0)
    if graded < _RELIABILITY_MIN_GRADED:
        return 1.0
    mae = int(rec.get("abs_err", 0) or 0) / graded
    raw = max(0.45, min(1.25, 1.25 - 0.25 * mae))
    shrink = graded / (graded + 5.0)     # 5 graded -> half strength
    return 1.0 + (raw - 1.0) * shrink


# ---------------------------------------------------------------------------
# Consensus board (consumption: filed opinions + public card only)
# ---------------------------------------------------------------------------

def _opinion_weight(team: Any, opinion: Dict[str, Any]) -> float:
    acc = _ACCURACY_WEIGHT.get(
        str(opinion.get("accuracy", "F")).upper()[:1], 0.45)
    viewings = int(opinion.get("viewings", 0) or 0)
    depth = 1.0 + min(viewings, 12) * 0.04     # deep report, more say
    return acc * depth * reliability_weight(
        team, str(opinion.get("scout_id") or ""))


def synthesize(team: Any, player: Any) -> Dict[str, Any]:
    """One player's synthesis from filed opinions + public consensus.
    No opinions -> synthesis IS the public grade, labelled as such."""
    from grade_ladder import grade_at_rank, normalize_grade
    state = ensure_synthesis(team)
    pid = str(getattr(player, "id", "") or "")
    rows = [dict(r) for r in state["opinions"].get(pid, [])]
    public = normalize_grade(getattr(player, "potential_grade", "")) or ""
    public_rank = _grade_rank(public)
    ranked = [(r, _grade_rank(r.get("grade"))) for r in rows]
    ranked = [(r, rk) for r, rk in ranked if rk is not None]
    if not ranked:
        return {
            "player_id": pid, "opinions": [], "n_opinions": 0,
            "public_grade": public, "synthesis_grade": public,
            "synthesis_rank": float(public_rank) if public_rank is not None
            else -1.0,
            "lean_rungs": 0.0, "spread_rungs": 0, "split": False,
            "confidence": "public only", "source": "public",
        }
    weights = [_opinion_weight(team, r) for r, _rk in ranked]
    total_w = sum(weights) or 1.0
    mean_rank = sum(w * rk for w, (_r, rk) in zip(weights, ranked)) / total_w
    ranks = [rk for _r, rk in ranked]
    spread = max(ranks) - min(ranks)
    for (r, rk), w in zip(ranked, weights):
        r["weight"] = round(w, 2)
    if len(ranked) >= 3 and spread <= 1:
        confidence = "strong"
    elif len(ranked) >= 2 and spread <= 2:
        confidence = "moderate"
    elif len(ranked) == 1 and total_w >= 1.8:
        confidence = "moderate"  # one deep, high-accuracy report
    elif spread >= SPLIT_RUNGS:
        confidence = "split room"
    else:
        confidence = "thin"
    return {
        "player_id": pid,
        "opinions": [r for r, _rk in ranked],
        "n_opinions": len(ranked),
        "public_grade": public,
        "synthesis_grade": grade_at_rank(int(round(mean_rank))),
        "synthesis_rank": round(mean_rank, 2),
        "lean_rungs": round(mean_rank - public_rank, 2)
        if public_rank is not None else 0.0,
        "spread_rungs": spread,
        "split": spread >= SPLIT_RUNGS,
        "confidence": confidence,
        "source": "department",
        "opinion_weight": round(total_w, 2),
    }


def consensus_board(team: Any, players: List[Any]) -> List[Dict[str, Any]]:
    """The club's board over `players`, best synthesis first.

    Row: card identity + public grade/rank, synthesis grade/rank,
    lean vs public, opinion spread/split, confidence, the opinions
    themselves. Public rank is the player's place in the public
    order (draft_ranking signal, then public grade); board rank is
    ours; rank_delta = public_rank - board_rank (+ = we rate him
    higher than the public board)."""
    players = list(players or [])
    public_order = sorted(
        players,
        key=lambda p: (-float(getattr(p, "draft_ranking", 0) or 0),
                       -(_grade_rank(getattr(p, "potential_grade", ""))
                         or 0),
                       str(getattr(p, "full_name", "") or "")))
    public_rank = {str(getattr(p, "id", "") or ""): i + 1
                   for i, p in enumerate(public_order)}
    rows = []
    for p in players:
        syn = synthesize(team, p)
        pos = getattr(p, "primary_position", "")
        rows.append({
            "player_id": syn["player_id"],
            "player_name": str(getattr(p, "full_name", "") or ""),
            "age": int(getattr(p, "age", 0) or 0),
            "position": str(getattr(pos, "value", pos) or ""),
            "public_grade": syn["public_grade"],
            "public_rank": public_rank.get(syn["player_id"], 0),
            "synthesis_grade": syn["synthesis_grade"],
            "synthesis_rank": syn["synthesis_rank"],
            "lean_rungs": syn["lean_rungs"],
            "spread_rungs": syn["spread_rungs"],
            "split": syn["split"],
            "confidence": syn["confidence"],
            "source": syn["source"],
            "n_opinions": syn["n_opinions"],
            "opinion_weight": syn.get("opinion_weight", 0.0),
            "opinions": syn["opinions"],
        })
    # Board order starts FROM the public order and moves by our lean:
    # ~12 public slots per rung of department-vs-public grade gap.
    # No opinions -> board IS the public board (delta 0 everywhere);
    # sorting by grade alone manufactured +90 rank deltas for
    # public-only players whose public rank already prices in more
    # than the grade letter (cycle1 footage).
    for r in rows:
        # A thin single opinion moves the board less than a deep
        # multi-voice room (cycle2: one thin A+ jumped +21 slots).
        tw = float(r.get("opinion_weight", 0.0) or 0.0)
        factor = tw / (tw + 0.8) if tw else 0.0
        r["board_score"] = round(
            -r["public_rank"] + 12.0 * r["lean_rungs"] * factor, 2)
    rows.sort(key=lambda r: (-r["board_score"], -r["synthesis_rank"],
                             r["public_rank"], r["player_name"]))
    for i, r in enumerate(rows):
        r["board_rank"] = i + 1
        r["rank_delta"] = r["public_rank"] - r["board_rank"]
    return rows


def board_summary(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    rows = rows or []
    dept = [r for r in rows if r.get("source") == "department"]
    return {
        "players": len(rows),
        "with_opinions": len(dept),
        "multi_voice": sum(1 for r in dept if r["n_opinions"] >= 2),
        "splits": sum(1 for r in rows if r.get("split")),
        "leans_up": sum(1 for r in dept if r["lean_rungs"] >= 1.0),
        "leans_down": sum(1 for r in dept if r["lean_rungs"] <= -1.0),
        "public_only": len(rows) - len(dept),
    }


def audit_payload(payload: Any) -> List[str]:
    """Fog audit: sealed keys anywhere in a synthesis payload.
    [] = clean. Uses fog_integrity's sealed set so there is one list."""
    from fog_integrity import SEALED_KEYS
    violations: List[str] = []

    def _walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if str(k).lower() in SEALED_KEYS:
                    violations.append(f"sealed key {k!r} at {path}")
                _walk(v, f"{path}.{k}")
        elif isinstance(node, (list, tuple)):
            for i, v in enumerate(node):
                _walk(v, f"{path}[{i}]")

    _walk(payload, "$")
    return violations
