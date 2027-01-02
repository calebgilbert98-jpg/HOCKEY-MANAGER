# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""History engine: the league's long memory, as plain save-safe data.

Original design for Puck Dynasty (no copied database or text). One
plain-dict state object -- stored on ``league.history_engine`` and
round-tripped by save_load_system -- unifies five things that used to
live in separate corners (league_history record books, immortality
retired numbers, accolades trophy cases, milestones watches):

  records          League-scope record book with a progression chain:
                   every time a mark falls, the old holder is kept in
                   ``previous`` so "who held it before, and for how
                   long" is always answerable. Career, single-season
                   and team-season scopes; ties are recorded, not
                   silently overwritten.
  landmarks        One-time firsts and era markers (first 50-goal
                   season of the save, a club's first championship,
                   a repeat champion, a dynasty window...). Keyed and
                   idempotent: a landmark can only happen once.
  retired_numbers  League-wide registry mirrored from each club's
                   ``team.retired_numbers`` (immortality.py stays the
                   writer for ceremonies/seeding; this is the query
                   layer: every banner in the league, by club/number,
                   plus validation for new retirements).
  award_history    Every award winner by season, with finalists when
                   known. Queries: winners list, most wins, win
                   streaks, club totals. Conflicting re-records keep
                   the first winner and report the conflict -- history
                   is never silently rewritten.
  milestone_beats  A ladder of story beats below/above the headline
                   marks in milestones.py (100th goal ... 900th, 500th
                   point ... 1,500th, 100th win ...). Crossings are
                   detected against the last-seen totals kept here, so
                   a beat fires exactly once even across save/load,
                   and a totals decrease (corruption/repair) can never
                   re-fire it.

Plus era data packs: a validated, JSON-able structure describing a
historical/fictional era (teams, rules knobs, seeded records, retired
numbers, past award winners) that can seed an empty history without
ever overwriting simulated history. See ``validate_era_pack`` /
``apply_era_pack`` and ``EXAMPLE_ERA_PACK``.

Everything is defensive and idempotent: unknown shapes are ignored,
re-running any import/scan is a no-op, and ``from_dict`` tolerates
corrupt entries by dropping them rather than failing the load.
"""

from __future__ import annotations

import copy
import math
from typing import Any, Dict, List, Optional, Tuple

SCHEMA_VERSION = 1

# ---------------------------------------------------------------------------
# Vocabulary
# ---------------------------------------------------------------------------

# scope -> {category: (player attr or None, higher_is_better, min_qualifier)}
# min_qualifier: (attr, minimum) a season must clear to count (rate stats).
RECORD_CATEGORIES: Dict[str, Dict[str, Tuple[Optional[str], bool, Any]]] = {
    "career": {
        "games": ("career_games", True, None),
        "goals": ("career_goals", True, None),
        "assists": ("career_assists", True, None),
        "points": ("career_points", True, None),
        "pim": ("career_penalty_minutes", True, None),
        "shots": ("career_shots", True, None),
        "goalie_games": ("career_games_goalie", True, None),
        "wins": ("career_wins", True, None),
        "shutouts": ("career_shutouts", True, None),
        "saves": ("career_saves", True, None),
    },
    "season": {
        "goals": ("goals", True, None),
        "assists": ("assists", True, None),
        "points": ("points", True, None),
        "pim": ("penalty_minutes", True, None),
        "shots": ("shots", True, None),
        "wins": ("wins", True, None),
        "shutouts": ("shutouts", True, None),
        "saves": ("saves", True, None),
        # Rate mark: needs a real workload before it can hold a record.
        "save_pct": (None, True, ("shots_against", 500)),
    },
    "team_season": {
        "points": ("points", True, None),
        "wins": ("wins", True, None),
        "goals_for": ("goals_for", True, None),
        "goals_against_fewest": ("goals_against", False, None),
        "goal_differential": (None, True, None),
    },
}

# Milestone ladder: stat attr -> [(threshold, tier)].
# tier: note < notable < major < immortal (presentation weight).
MILESTONE_LADDER: Dict[str, List[Tuple[int, str]]] = {
    "career_goals": [(100, "note"), (200, "note"), (300, "notable"),
                     (400, "notable"), (500, "major"), (600, "major"),
                     (700, "immortal"), (800, "immortal"), (900, "immortal")],
    "career_assists": [(100, "note"), (250, "note"), (500, "major"),
                       (750, "major"), (1000, "immortal")],
    "career_points": [(100, "note"), (250, "note"), (500, "notable"),
                      (750, "notable"), (1000, "major"), (1250, "major"),
                      (1500, "immortal"), (1750, "immortal")],
    "career_games": [(100, "note"), (250, "note"), (500, "notable"),
                     (750, "notable"), (1000, "major"), (1250, "major"),
                     (1500, "immortal")],
    "career_wins": [(100, "note"), (200, "notable"), (300, "major"),
                    (400, "major"), (500, "immortal")],
    "career_shutouts": [(25, "note"), (50, "notable"), (75, "major"),
                        (100, "immortal")],
}
# Single-season beats reset every year (keyed by season).
SEASON_LADDER: Dict[str, List[Tuple[int, str]]] = {
    "goals": [(30, "note"), (40, "notable"), (50, "major"), (60, "immortal")],
    "points": [(60, "note"), (80, "notable"), (100, "major"),
               (120, "immortal")],
    "wins": [(30, "note"), (40, "notable"), (50, "immortal")],
}
_STAT_LABEL = {
    "career_goals": "career goal", "career_assists": "career assist",
    "career_points": "career point", "career_games": "career game",
    "career_wins": "career win", "career_shutouts": "career shutout",
    "goals": "goal this season", "points": "point this season",
    "wins": "win this season",
}

_MAX_PROGRESSION = 25     # previous holders kept per record
_MAX_BEATS = 2000         # milestone beats kept (oldest note-tier pruned)
_MAX_LANDMARKS = 1000


def _num(value: Any, default: float = 0) -> float:
    try:
        if isinstance(value, bool) or value is None:
            return default
        v = float(value)
        return default if (math.isnan(v) or math.isinf(v)) else v
    except (TypeError, ValueError):
        return default


def _int(value: Any, default: int = 0) -> int:
    return int(_num(value, default))


def _name(player: Any) -> str:
    return str(getattr(player, "full_name", None)
               or getattr(player, "name", None) or "Unknown")


def _is_goalie(player: Any) -> bool:
    from position_utils import is_goalie as _shared_is_goalie
    return _shared_is_goalie(player)


def new_history() -> Dict[str, Any]:
    """Empty history-engine state (plain data only)."""
    return {
        "schema": SCHEMA_VERSION,
        "records": {},            # scope -> category -> record entry
        "landmarks": [],          # [{key, kind, season, subject, detail}]
        "retired_numbers": {},    # team -> [{number, player, year, source}]
        "award_history": {},      # award -> [{season, winner, team, ...}]
        "milestone_beats": [],    # [{key, player_id, player, stat, ...}]
        "_seen_totals": {},       # str(player_id) -> {attr: last seen}
        "_beat_keys": [],         # idempotency keys (list for save safety)
        "era_packs_applied": [],  # [{pack_id, version, season}]
    }


def ensure_history(league: Any) -> Dict[str, Any]:
    """Return league.history_engine, creating/repairing the container."""
    hist = getattr(league, "history_engine", None)
    if not isinstance(hist, dict):
        hist = new_history()
        try:
            league.history_engine = hist
        except Exception:
            pass
        return hist
    fresh = new_history()
    for key, default in fresh.items():
        if not isinstance(hist.get(key), type(default)):
            hist[key] = copy.deepcopy(default)
    hist["schema"] = SCHEMA_VERSION
    return hist


def to_dict(hist: Dict[str, Any]) -> Dict[str, Any]:
    return copy.deepcopy(ensure_history_dict(hist))


def ensure_history_dict(hist: Any) -> Dict[str, Any]:
    """Normalize an arbitrary (possibly corrupt) dict into valid state."""
    out = new_history()
    if not isinstance(hist, dict):
        return out
    # Records: keep only known scopes/categories with numeric values.
    recs = hist.get("records")
    if isinstance(recs, dict):
        for scope, cats in recs.items():
            if scope not in RECORD_CATEGORIES or not isinstance(cats, dict):
                continue
            for cat, entry in cats.items():
                if cat not in RECORD_CATEGORIES[scope] \
                        or not isinstance(entry, dict):
                    continue
                if "value" not in entry:
                    continue
                clean = {
                    "value": _num(entry.get("value")),
                    "holder": str(entry.get("holder", "") or ""),
                    "holder_id": entry.get("holder_id"),
                    "team": str(entry.get("team", "") or ""),
                    "season": entry.get("season"),
                    "source": str(entry.get("source", "sim") or "sim"),
                    "tied_with": [str(t) for t in
                                  (entry.get("tied_with") or [])
                                  if isinstance(t, (str, int))][:10],
                    "previous": [],
                }
                for prev in (entry.get("previous") or [])[-_MAX_PROGRESSION:]:
                    if isinstance(prev, dict) and "value" in prev:
                        clean["previous"].append({
                            "value": _num(prev.get("value")),
                            "holder": str(prev.get("holder", "") or ""),
                            "team": str(prev.get("team", "") or ""),
                            "season": prev.get("season"),
                            "broken_in": prev.get("broken_in"),
                        })
                out["records"].setdefault(scope, {})[cat] = clean
    # Landmarks / beats: list of dicts with a key, de-duplicated.
    for field, cap in (("landmarks", _MAX_LANDMARKS),
                       ("milestone_beats", _MAX_BEATS)):
        rows = hist.get(field)
        if isinstance(rows, list):
            seen = set()
            for row in rows:
                if not isinstance(row, dict) or not row.get("key"):
                    continue
                if row["key"] in seen:
                    continue
                seen.add(row["key"])
                out[field].append(copy.deepcopy(row))
            out[field] = out[field][-cap:]
    out["_beat_keys"] = sorted({str(b["key"]) for b in out["milestone_beats"]}
                               | {str(k) for k in (hist.get("_beat_keys") or [])
                                  if isinstance(k, (str, int))})
    # Retired numbers.
    rn = hist.get("retired_numbers")
    if isinstance(rn, dict):
        for team, rows in rn.items():
            if not isinstance(rows, list):
                continue
            clean_rows, seen_nums = [], set()
            for row in rows:
                if not isinstance(row, dict):
                    continue
                number = _int(row.get("number"), -1)
                if not (1 <= number <= 99) or number in seen_nums:
                    continue
                seen_nums.add(number)
                clean_rows.append({
                    "number": number,
                    "player": str(row.get("player", "") or ""),
                    "year": row.get("year"),
                    "source": str(row.get("source", "sim") or "sim"),
                })
            if clean_rows:
                out["retired_numbers"][str(team)] = sorted(
                    clean_rows, key=lambda r: r["number"])
    # Award history.
    ah = hist.get("award_history")
    if isinstance(ah, dict):
        for award, rows in ah.items():
            if not isinstance(rows, list):
                continue
            key = _award_key(award)
            clean_rows = out["award_history"].get(key) or []
            seen_seasons = {str(r["season"]) for r in clean_rows}
            for row in rows:
                if not isinstance(row, dict) or row.get("season") is None \
                        or not row.get("winner"):
                    continue
                season = _award_season(row["season"], row.get("source"))
                season_key = str(season)
                if season_key in seen_seasons:
                    continue
                seen_seasons.add(season_key)
                clean_rows.append({
                    "season": season,
                    "winner": str(row["winner"]),
                    "winner_id": row.get("winner_id"),
                    "team": str(row.get("team", "") or ""),
                    "finalists": [str(f) for f in (row.get("finalists") or [])
                                  if isinstance(f, (str, int))][:8],
                    "source": str(row.get("source", "sim") or "sim"),
                })
            if clean_rows:
                out["award_history"][key] = sorted(
                    clean_rows, key=lambda r: str(r["season"]))
    # Seen totals (milestone crossing detection).
    seen_totals = hist.get("_seen_totals")
    if isinstance(seen_totals, dict):
        for pid, totals in seen_totals.items():
            if isinstance(totals, dict):
                out["_seen_totals"][str(pid)] = {
                    str(k): _num(v) for k, v in totals.items()
                    if isinstance(k, str)}
    packs = hist.get("era_packs_applied")
    if isinstance(packs, list):
        out["era_packs_applied"] = [copy.deepcopy(p) for p in packs
                                    if isinstance(p, dict) and p.get("pack_id")]
    return out


def from_dict(data: Any) -> Dict[str, Any]:
    """Load state from a save; corrupt entries are dropped, never fatal."""
    return ensure_history_dict(data)


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------

def challenge_record(hist: Dict[str, Any], scope: str, category: str,
                     value: float, holder: str, season: Any = None,
                     team: str = "", holder_id: Any = None,
                     source: str = "sim") -> Dict[str, Any]:
    """Offer a mark to the record book.

    Returns {outcome: 'new'|'broken'|'tied'|'held', record, previous}.
    A tie adds the challenger to ``tied_with`` (the original holder
    keeps the headline); a break pushes the old entry onto the
    progression chain. The same holder improving his own mark updates
    in place without polluting the chain. Zero/negative marks never
    take a higher-is-better record (an empty book stays empty rather
    than crowning a 0).
    """
    hist = ensure_history_dict(hist) if hist.get("schema") != SCHEMA_VERSION \
        else hist
    result = {"outcome": "held", "record": None, "previous": None}
    spec = RECORD_CATEGORIES.get(scope, {}).get(category)
    if spec is None:
        result["outcome"] = "unknown_category"
        return result
    _attr, higher, _qual = spec
    value = _num(value)
    if higher and value <= 0:
        return result
    if not higher and value < 0:
        return result
    book = hist["records"].setdefault(scope, {})
    cur = book.get(category)
    entry = {"value": value, "holder": str(holder), "holder_id": holder_id,
             "team": str(team or ""), "season": season, "source": source,
             "tied_with": [], "previous": []}
    if cur is None:
        book[category] = entry
        return {"outcome": "new", "record": entry, "previous": None}
    result["record"] = cur
    same_holder = (holder_id is not None
                   and cur.get("holder_id") == holder_id) \
        or (holder_id is None and cur.get("holder") == str(holder))
    beats = value > cur["value"] if higher else value < cur["value"]
    if beats:
        if same_holder and cur.get("source") == source:
            cur["value"] = value
            cur["season"] = season
            cur["team"] = str(team or cur.get("team", ""))
            cur["tied_with"] = []
            return {"outcome": "broken", "record": cur, "previous": None}
        entry["previous"] = (cur.get("previous") or []) + [{
            "value": cur["value"], "holder": cur.get("holder", ""),
            "team": cur.get("team", ""), "season": cur.get("season"),
            "broken_in": season,
        }]
        entry["previous"] = entry["previous"][-_MAX_PROGRESSION:]
        book[category] = entry
        return {"outcome": "broken", "record": entry, "previous": cur}
    if value == cur["value"] and not same_holder:
        if str(holder) not in cur["tied_with"]:
            cur["tied_with"] = (cur["tied_with"] + [str(holder)])[:10]
            return {"outcome": "tied", "record": cur, "previous": None}
    return result


def get_record(hist: Dict[str, Any], scope: str,
               category: str) -> Optional[Dict[str, Any]]:
    return (hist.get("records", {}).get(scope, {}) or {}).get(category)


def record_progression(hist: Dict[str, Any], scope: str,
                       category: str) -> List[Dict[str, Any]]:
    """Holder chain oldest -> current (for 'history of the record')."""
    rec = get_record(hist, scope, category)
    if not rec:
        return []
    chain = [dict(p) for p in rec.get("previous", [])]
    chain.append({"value": rec["value"], "holder": rec.get("holder", ""),
                  "team": rec.get("team", ""), "season": rec.get("season"),
                  "broken_in": None})
    return chain


def _player_team_name(player: Any, fallback: str = "") -> str:
    return str(getattr(player, "team_name", "") or fallback or "")


def observe_player(hist: Dict[str, Any], player: Any, season: Any,
                   team_name: str = "") -> List[Dict[str, Any]]:
    """Fold one player's career + current-season totals into the book.

    Returns record events (new/broken/tied) for news/UI. Safe to call
    repeatedly: re-observing the same totals is a no-op.
    """
    events = []
    goalie = _is_goalie(player)
    # Lane F: flat season/career fields are never written by the sim
    # (add_game_stats has no production caller), so the book read
    # zeros. Season totals = reg stats (stats - playoff_stats);
    # career = sealed season_history stints + current reg season,
    # floored at any seeded flat career total (euro/legacy players).
    _st = getattr(player, "stats", None)
    _ps = getattr(player, "playoff_stats", None)
    def _reg(attr):
        return max(0, _num(getattr(_st, attr, 0))
                   - _num(getattr(_ps, attr, 0)))
    _season_vals = {
        "goals": _reg("goals"), "assists": _reg("assists"),
        "points": _reg("goals") + _reg("assists"),
        "pim": _reg("penalties_in_minutes") or _reg("penalty_minutes"),
        "shots": _reg("shots"), "wins": _reg("wins"),
        "shutouts": _reg("shutouts"), "saves": _reg("saves"),
    }
    _hist_keys = {"games": "gp", "goals": "g", "assists": "a",
                  "pim": "pim", "shots": "shots", "wins": "w",
                  "shutouts": "so", "saves": "sv"}
    _career_vals = {}
    for _cat, _key in _hist_keys.items():
        _career_vals[_cat] = sum(
            _num(row.get(_key)) for row in
            (getattr(player, "season_history", None) or [])
            if isinstance(row, dict))
    _career_vals["games"] += _reg("games_played")
    _career_vals["goalie_games"] = _career_vals["games"]
    for _cat in ("goals", "assists", "pim", "shots", "wins",
                 "shutouts", "saves"):
        _career_vals[_cat] += _season_vals[_cat]
    _career_vals["points"] = (_career_vals["goals"]
                              + _career_vals["assists"])
    for scope in ("career", "season"):
        for cat, (attr, _higher, qual) in RECORD_CATEGORIES[scope].items():
            is_goalie_cat = cat in ("wins", "shutouts", "saves",
                                    "goalie_games", "save_pct")
            if goalie != is_goalie_cat and not (
                    scope == "career" and cat == "games"):
                continue
            if qual is not None:
                q_attr, q_min = qual
                _q = (_reg(q_attr) if _st is not None
                      else _num(getattr(player, q_attr, 0)))
                if _q < q_min:
                    continue
                if cat == "save_pct":
                    sa = (_reg("shots_against") if _st is not None
                          else _num(getattr(player, "shots_against", 0)))
                    sv = (_reg("saves") if _st is not None
                          else _num(getattr(player, "saves", 0)))
                    value = (sv / sa if sa > 0 else 0)
                else:
                    continue
            elif scope == "season":
                # Computed reg totals win when a stats ledger exists;
                # flat-seeded players (no ledger) keep their totals.
                value = (_season_vals.get(cat, 0) if _st is not None
                         else _num(getattr(player, attr, 0)))
            else:
                value = max(_career_vals.get(cat, 0),
                            _num(getattr(player, attr, 0)))
            out = challenge_record(
                hist, scope, cat, value, _name(player), season=season,
                team=_player_team_name(player, team_name),
                holder_id=getattr(player, "id", None))
            if out["outcome"] in ("new", "broken", "tied"):
                events.append({"scope": scope, "category": cat,
                               "outcome": out["outcome"],
                               "value": value, "holder": _name(player),
                               "previous": out["previous"]})
    return events


def observe_team_season(hist: Dict[str, Any], team: Any,
                        season: Any) -> List[Dict[str, Any]]:
    events = []
    team_name = str(getattr(team, "team_name", "") or "")
    gf = _num(getattr(team, "goals_for", 0))
    ga = _num(getattr(team, "goals_against", 0))
    values = {
        "points": _num(getattr(team, "points", 0)),
        "wins": _num(getattr(team, "wins", 0)),
        "goals_for": gf,
        "goals_against_fewest": ga,
        "goal_differential": gf - ga,
    }
    # A team that has not played cannot hold the fewest-GA record.
    # Nor can one that is partway through: few goals against after ten
    # games is not a season record.
    if _num(getattr(team, "games_played", 0)) < 80:
        values.pop("goals_against_fewest", None)
        values.pop("goal_differential", None)
    for cat, value in values.items():
        out = challenge_record(hist, "team_season", cat, value, team_name,
                               season=season, team=team_name)
        if out["outcome"] in ("new", "broken", "tied"):
            events.append({"scope": "team_season", "category": cat,
                           "outcome": out["outcome"], "value": value,
                           "holder": team_name, "previous": out["previous"]})
    return events


# ---------------------------------------------------------------------------
# Landmarks
# ---------------------------------------------------------------------------

def record_landmark(hist: Dict[str, Any], kind: str, season: Any,
                    subject: str, detail: str = "",
                    key: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Record a one-time landmark. Returns it, or None if already known."""
    key = key or f"{kind}:{subject}"
    if any(lm.get("key") == key for lm in hist["landmarks"]):
        return None
    row = {"key": key, "kind": kind, "season": season,
           "subject": str(subject), "detail": str(detail or "")}
    hist["landmarks"].append(row)
    hist["landmarks"] = hist["landmarks"][-_MAX_LANDMARKS:]
    return row


def _live_total(player: Any, attr: str) -> float:
    """A season or ``career_`` total from the stats the game really keeps.

    The flat ``player.goals`` / ``career_goals`` fields are only filled for
    imported players, so they are a floor, never the whole answer.
    """
    career = attr.startswith("career_")
    cat = attr[7:] if career else attr
    if cat == "points":
        prefix = "career_" if career else ""
        return max(_num(getattr(player, attr, 0)),
                   _live_total(player, prefix + "goals")
                   + _live_total(player, prefix + "assists"))
    stats = getattr(player, "stats", None)
    playoffs = getattr(player, "playoff_stats", None)
    total = max(0, _num(getattr(stats, cat, 0))
                - _num(getattr(playoffs, cat, 0)))
    if career:
        key = {"goals": "g", "assists": "a", "wins": "w"}.get(cat, cat)
        total += sum(_num(row.get(key)) for row in
                     (getattr(player, "season_history", None) or [])
                     if isinstance(row, dict))
    return max(total, _num(getattr(player, attr, 0)))


def _dealt(player: Any, attr: str) -> float:
    """What he had already done when this career began."""
    keys = {"career_goals": "g", "career_points": "ga",
            "career_wins": "w"}[attr]
    return sum(_num(row.get(k))
               for row in getattr(player, "season_history", None) or []
               if isinstance(row, dict) and row.get("prior_seeded")
               for k in keys)


def scan_landmarks(hist: Dict[str, Any], league: Any,
                   league_history: Any = None) -> List[Dict[str, Any]]:
    """Detect firsts from current league state. Idempotent.

    Covers: first 50-goal / 100-point season of the save, first
    500-goal / 1,000-point career present, each club's first
    championship (from the season archive), first repeat champion and
    first dynasty window (3 titles in 5 seasons).
    """
    found: List[Dict[str, Any]] = []
    season = getattr(league, "season_year", None)
    players = []
    for team in getattr(league, "teams", None) or []:
        for p in (getattr(team, "roster", None) or []):
            players.append((p, str(getattr(team, "team_name", "") or "")))
    checks = [
        ("first_50_goal_season", "goals", 50, "50-goal season"),
        ("first_100_point_season", "points", 100, "100-point season"),
        ("first_500_goal_career", "career_goals", 500, "500 career goals"),
        ("first_1000_point_career", "career_points", 1000,
         "1,000 career points"),
        ("first_300_win_career", "career_wins", 300, "300 career wins"),
    ]
    for kind, attr, target, label in checks:
        best = None
        for p, team_name in players:
            value = _live_total(p, attr)
            if value >= target and not (
                    attr.startswith("career_") and _dealt(p, attr) >= target):
                if best is None or value > best[0]:
                    best = (value, p, team_name)
        if best:
            row = record_landmark(
                hist, kind, season, _name(best[1]),
                f"First {label} of this save ({_name(best[1])}, "
                f"{best[2]}).", key=kind)
            if row:
                found.append(row)
    # Championships from the season archive.
    seasons = []
    if league_history is not None:
        seasons = list(getattr(league_history, "seasons", None) or [])
    champs = [(s.get("year"), s.get("champion")) for s in seasons
              if isinstance(s, dict) and s.get("champion")]
    champs.sort(key=lambda c: _num(c[0]))
    seen_clubs = set()
    for year, champ in champs:
        if champ not in seen_clubs:
            seen_clubs.add(champ)
            row = record_landmark(
                hist, "first_championship", year, str(champ),
                f"{champ} win the first championship in club history.",
                key=f"first_championship:{champ}")
            if row:
                found.append(row)
    for i in range(1, len(champs)):
        if champs[i][1] == champs[i - 1][1]:
            row = record_landmark(
                hist, "first_repeat_champion", champs[i][0],
                str(champs[i][1]),
                f"{champs[i][1]} are the first repeat champions of "
                f"this save.", key="first_repeat_champion")
            if row:
                found.append(row)
            break
    for i in range(len(champs)):
        window = [c for c in champs
                  if _num(champs[i][0]) <= _num(c[0]) < _num(champs[i][0]) + 5]
        counts: Dict[str, int] = {}
        for _y, c in window:
            counts[str(c)] = counts.get(str(c), 0) + 1
        for club, n in counts.items():
            if n >= 3:
                row = record_landmark(
                    hist, "first_dynasty", champs[i][0], club,
                    f"{club} win three championships in five seasons -- "
                    f"the save's first dynasty.",
                    key="first_dynasty")
                if row:
                    found.append(row)
                break
    return found


# ---------------------------------------------------------------------------
# Retired numbers registry
# ---------------------------------------------------------------------------

def sync_retired_numbers(hist: Dict[str, Any], league: Any) -> int:
    """Mirror every club's retired numbers into the registry.

    immortality.py / team.retired_numbers remain the source of truth;
    this only adds rows the registry lacks (never deletes: a banner
    that came down in a data edit is still history). Returns added.
    """
    added = 0
    for team in getattr(league, "teams", None) or []:
        team_name = str(getattr(team, "team_name", "") or "")
        if not team_name:
            continue
        rows = getattr(team, "retired_numbers", None) or []
        if isinstance(rows, dict):  # very old shape {number: name}
            rows = [{"number": k, "player": v} for k, v in rows.items()]
        for row in rows:
            if not isinstance(row, dict):
                continue
            if _register_number(hist, team_name, row.get("number"),
                                row.get("player", ""), row.get("year"),
                                row.get("source", "sim")):
                added += 1
    return added


def _register_number(hist: Dict[str, Any], team_name: str, number: Any,
                     player: str, year: Any, source: str) -> bool:
    number = _int(number, -1)
    if not (1 <= number <= 99) or not team_name:
        return False
    rows = hist["retired_numbers"].setdefault(team_name, [])
    if any(r["number"] == number for r in rows):
        return False
    rows.append({"number": number, "player": str(player or ""),
                 "year": year, "source": str(source or "sim")})
    rows.sort(key=lambda r: r["number"])
    return True


def retire_number(hist: Dict[str, Any], team: Any, number: Any,
                  player_name: str, year: Any) -> Dict[str, Any]:
    """Retire a number through the registry AND the club's own list.

    Same number on different clubs is fine; twice on one club is not.
    Returns {ok, reason}.
    """
    team_name = str(getattr(team, "team_name", team) or "")
    number = _int(number, -1)
    if not (1 <= number <= 99):
        return {"ok": False, "reason": "number must be 1-99"}
    if is_number_retired(hist, team_name, number):
        return {"ok": False, "reason": "already retired by this club"}
    _register_number(hist, team_name, number, player_name, year, "sim")
    # Keep the club list (immortality's source of truth) in step.
    try:
        rows = getattr(team, "retired_numbers", None)
        if isinstance(rows, list) and not any(
                isinstance(r, dict) and _int(r.get("number"), -1) == number
                for r in rows):
            rows.append({"number": number, "player": str(player_name),
                         "year": year})
    except Exception:
        pass
    record_landmark(hist, "number_retired", year,
                    f"{team_name} #{number}",
                    f"{team_name} retire #{number} for {player_name}.",
                    key=f"number_retired:{team_name}:{number}")
    return {"ok": True, "reason": ""}


def is_number_retired(hist: Dict[str, Any], team_name: str,
                      number: Any) -> bool:
    number = _int(number, -1)
    return any(r["number"] == number
               for r in hist["retired_numbers"].get(team_name, []))


def all_retired_numbers(hist: Dict[str, Any]) -> List[Dict[str, Any]]:
    out = []
    for team in sorted(hist["retired_numbers"]):
        for row in hist["retired_numbers"][team]:
            out.append(dict(row, team=team))
    return out


# ---------------------------------------------------------------------------
# Award history
# ---------------------------------------------------------------------------

def _award_key(award: Any) -> str:
    """One key per trophy, whichever name a source uses for it:
    "Hart Trophy (MVP)", "Hart Trophy" and "hart" are all "hart"."""
    from accolades import ACCOLADE_LABELS
    text = str(award or "").strip().lower()
    if text == "championship":
        return "stanley_cup"
    plain = text.split(" (")[0].replace(" memorial", "")
    for key, label in ACCOLADE_LABELS.items():
        if text == key or plain == label.lower().replace(" memorial", ""):
            return key
    return text


def _award_season(season: Any, source: str = "") -> Any:
    """The year the season started. "2024-25" is 2024; a trophy case files
    its awards under the year of the ceremony, one later."""
    text = str(season)
    if len(text) == 7 and text[:4].isdigit() and text[4] == "-":
        return int(text[:4])
    if isinstance(season, str) and len(text) == 4 and text.isdigit():
        return int(text) - (1 if source == "accolades" else 0)
    return season


def record_award(hist: Dict[str, Any], award: str, season: Any,
                 winner: str, team: str = "", winner_id: Any = None,
                 finalists: Optional[List[str]] = None,
                 source: str = "sim") -> Dict[str, Any]:
    """Bank one award winner. First record wins; a conflicting
    re-record is reported, never applied. Same winner again = no-op."""
    award = _award_key(award)
    if not award or season is None or not winner:
        return {"ok": False, "reason": "award, season and winner required"}
    season = _award_season(season, source)
    rows = hist["award_history"].setdefault(award, [])
    for row in rows:
        if str(row["season"]) == str(season):
            if row["winner"] == str(winner):
                return {"ok": True, "reason": "already recorded",
                        "row": row}
            return {"ok": False,
                    "reason": f"conflict: {award} {season} already held "
                              f"by {row['winner']}",
                    "row": row}
    row = {"season": season, "winner": str(winner),
           "winner_id": winner_id, "team": str(team or ""),
           "finalists": [str(f) for f in (finalists or [])][:8],
           "source": source}
    rows.append(row)
    rows.sort(key=lambda r: str(r["season"]))
    return {"ok": True, "reason": "", "row": row}


def award_winners(hist: Dict[str, Any], award: str) -> List[Dict[str, Any]]:
    return list(hist["award_history"].get(_award_key(award), []))


def most_award_wins(hist: Dict[str, Any],
                    award: Optional[str] = None) -> List[Dict[str, Any]]:
    """[{winner, wins, seasons}] most first; one award or all combined."""
    tally: Dict[str, Dict[str, Any]] = {}
    awards = [_award_key(award)] if award else list(hist["award_history"])
    for key in awards:
        for row in hist["award_history"].get(key, []):
            entry = tally.setdefault(row["winner"],
                                     {"winner": row["winner"], "wins": 0,
                                      "seasons": []})
            entry["wins"] += 1
            entry["seasons"].append(row["season"])
    return sorted(tally.values(), key=lambda e: (-e["wins"], e["winner"]))


def award_win_streak(hist: Dict[str, Any], award: str) -> Dict[str, Any]:
    """Longest consecutive-season win streak for one award."""
    rows = award_winners(hist, award)
    best = {"winner": "", "length": 0, "seasons": []}
    run: List[Dict[str, Any]] = []
    for row in rows:
        if run and run[-1]["winner"] == row["winner"] \
                and _num(row["season"]) == _num(run[-1]["season"]) + 1:
            run.append(row)
        else:
            run = [row]
        if len(run) > best["length"]:
            best = {"winner": row["winner"], "length": len(run),
                    "seasons": [r["season"] for r in run]}
    return best


def award_team_totals(hist: Dict[str, Any]) -> List[Dict[str, Any]]:
    tally: Dict[str, int] = {}
    for rows in hist["award_history"].values():
        for row in rows:
            if row.get("team"):
                tally[row["team"]] = tally.get(row["team"], 0) + 1
    return [{"team": t, "wins": n} for t, n in
            sorted(tally.items(), key=lambda kv: (-kv[1], kv[0]))]


def import_award_history(hist: Dict[str, Any], league: Any,
                         league_history: Any = None) -> int:
    """Backfill from the season archive + players' trophy cases.

    Archive awards are {award_key: winner_name} per season; accolades
    are per-player {award, year}. Both imports are idempotent and
    first-record-wins, so re-running after every load is safe.
    """
    added = 0
    if league_history is not None:
        for season_row in getattr(league_history, "seasons", None) or []:
            if not isinstance(season_row, dict):
                continue
            year = season_row.get("year")
            for award, winner in (season_row.get("awards") or {}).items():
                if record_award(hist, award, year, winner,
                                source="archive")["reason"] == "":
                    added += 1
            if season_row.get("champion"):
                if record_award(hist, "championship", year,
                                season_row["champion"],
                                team=season_row["champion"],
                                source="archive")["reason"] == "":
                    added += 1
            if season_row.get("conn_smythe"):
                if record_award(hist, "conn_smythe", year,
                                season_row["conn_smythe"],
                                source="archive")["reason"] == "":
                    added += 1
    for team in getattr(league, "teams", None) or []:
        team_name = str(getattr(team, "team_name", "") or "")
        roster = list(getattr(team, "roster", None) or []) \
            + list(getattr(team, "ahl_roster", None) or [])
        for p in roster:
            for entry in getattr(p, "career_accolades", None) or []:
                if not isinstance(entry, dict):
                    continue
                award = entry.get("award")
                year = entry.get("year")
                if not award or year is None:
                    continue
                if record_award(hist, award, year, _name(p), team=team_name,
                                winner_id=getattr(p, "id", None),
                                source="accolades")["reason"] == "":
                    added += 1
    return added


# ---------------------------------------------------------------------------
# Milestone story beats
# ---------------------------------------------------------------------------

def _ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def scan_milestone_beats(hist: Dict[str, Any], league: Any,
                         season: Any = None,
                         date: Any = None) -> List[Dict[str, Any]]:
    """Detect ladder crossings since the last scan. Fires once each.

    First sight of a player only baselines his totals (no retroactive
    beat storm for a seeded veteran) UNLESS he is already past a mark
    nobody has a beat for -- then the beat is recorded as ``seeded``
    so the club-of-N counting stays honest without a news blast.
    Callers that want headlines filter ``seeded`` out.
    """
    if season is None:
        season = getattr(league, "season_year", None)
    beat_keys = set(hist.get("_beat_keys") or [])
    seen = hist.setdefault("_seen_totals", {})
    new_beats: List[Dict[str, Any]] = []
    # How many players already own each (stat, threshold) beat.
    club_counts: Dict[Tuple[str, int], int] = {}
    for beat in hist["milestone_beats"]:
        club_key = (beat.get("stat"), _int(beat.get("threshold")))
        club_counts[club_key] = club_counts.get(club_key, 0) + 1

    def _emit(player, team_name, stat, threshold, tier, scope, seeded):
        key = (f"{getattr(player, 'id', _name(player))}:{stat}:{threshold}"
               + (f":{season}" if scope == "season" else ""))
        if key in beat_keys:
            return
        beat_keys.add(key)
        club_key = (stat, threshold)
        club_counts[club_key] = club_counts.get(club_key, 0) + 1
        nth = club_counts[club_key]
        label = f"{_ordinal(threshold)} {_STAT_LABEL.get(stat, stat)}"
        beat = {
            "key": key, "player_id": getattr(player, "id", None),
            "player": _name(player), "team": team_name, "stat": stat,
            "threshold": threshold, "tier": tier, "scope": scope,
            "season": season, "date": str(date) if date else None,
            "seeded": bool(seeded), "club_nth": nth,
            "headline": (f"{_name(player)} reaches the {label} mark"
                         + (f" -- the {_ordinal(nth)} player in save "
                            f"history to do it." if nth > 1 else
                            " -- a first in save history.")),
        }
        hist["milestone_beats"].append(beat)
        new_beats.append(beat)

    for team in getattr(league, "teams", None) or []:
        team_name = str(getattr(team, "team_name", "") or "")
        for player in getattr(team, "roster", None) or []:
            pid = str(getattr(player, "id", _name(player)))
            goalie = _is_goalie(player)
            ladders = []
            for stat, rungs in MILESTONE_LADDER.items():
                if goalie != stat.startswith("career_w") \
                        and stat not in ("career_games", "career_shutouts"):
                    # Skaters don't chase win/shutout rungs and vice versa.
                    if goalie and stat in ("career_goals", "career_assists",
                                           "career_points"):
                        continue
                    if not goalie and stat in ("career_wins",
                                               "career_shutouts"):
                        continue
                ladders.append((stat, rungs, "career"))
            for stat, rungs in SEASON_LADDER.items():
                if goalie != (stat == "wins"):
                    continue
                ladders.append((stat, rungs, "season"))
            prev = seen.get(pid)
            # Season-scope baselines belong to their season: a new
            # season re-arms season rungs from zero, while career
            # baselines only ever move forward.
            new_season = prev is not None and season is not None \
                and _num(season) > _num(prev.get("_season"), -1) \
                and prev.get("_season") is not None
            current: Dict[str, float] = {}
            for stat, rungs, scope in ladders:
                value = _num(getattr(player, stat, 0))
                current[stat] = value
                if prev is None:
                    before = None
                elif scope == "season" and new_season:
                    before = 0
                else:
                    before = _num(prev.get(stat), 0)
                for threshold, tier in rungs:
                    if value < threshold:
                        continue
                    if before is None:
                        _emit(player, team_name, stat, threshold, tier,
                              scope, seeded=True)
                    elif before < threshold:
                        _emit(player, team_name, stat, threshold, tier,
                              scope, seeded=False)
                    # before >= threshold: already crossed (or totals
                    # were repaired downward) -- never re-fire.
            # Totals only move forward in the baseline: a repair that
            # lowers a total must not arm the beat again.
            merged = dict(prev or {})
            season_stats = {stat for stat, _r, scope in ladders
                            if scope == "season"}
            for stat, value in current.items():
                if prev is None or (new_season and stat in season_stats):
                    merged[stat] = value
                else:
                    merged[stat] = max(_num(merged.get(stat), 0), value)
            if season is not None:
                merged["_season"] = season
            seen[pid] = merged
    hist["_beat_keys"] = sorted(beat_keys)
    if len(hist["milestone_beats"]) > _MAX_BEATS:
        # Prune oldest note-tier beats first; keys stay so they
        # cannot re-fire.
        keep = [b for b in hist["milestone_beats"]
                if b.get("tier") != "note"]
        notes = [b for b in hist["milestone_beats"]
                 if b.get("tier") == "note"]
        hist["milestone_beats"] = (notes[-(max(0, _MAX_BEATS - len(keep))):]
                                   + keep) if len(keep) < _MAX_BEATS \
            else keep[-_MAX_BEATS:]
    return new_beats


def next_milestone(hist: Dict[str, Any], player: Any) -> Optional[Dict[str, Any]]:
    """The nearest unreached rung for chase copy, or None."""
    goalie = _is_goalie(player)
    best = None
    for stat, rungs in MILESTONE_LADDER.items():
        if goalie and stat in ("career_goals", "career_assists",
                               "career_points"):
            continue
        if not goalie and stat in ("career_wins", "career_shutouts"):
            continue
        value = _num(getattr(player, stat, 0))
        for threshold, tier in rungs:
            if value < threshold:
                candidate = {"stat": stat, "threshold": threshold,
                             "tier": tier, "remaining": threshold - value,
                             "label": f"{_ordinal(threshold)} "
                                      f"{_STAT_LABEL.get(stat, stat)}"}
                if best is None or candidate["remaining"] < best["remaining"]:
                    best = candidate
                break
    return best


# ---------------------------------------------------------------------------
# Era data packs
# ---------------------------------------------------------------------------
# A pack is plain JSON-able data describing an era a career can start
# in (or a history it can be seeded with). Original structure; pack
# authors supply their own teams/records -- nothing here ships copied
# database content. Shape:
#
# {
#   "pack_id": "founding_era", "name": "...", "version": 1,
#   "seasons": {"start": 1967, "end": 1979},        # optional
#   "rules": { ... commissioner_era knobs ... },    # optional
#   "teams": [{"name","city","abbreviation","division","conference",
#              "colors": ["#..","#.."],
#              "retired_numbers": [{"number","player","year"}]}],
#   "records_seed": {"career": {"goals": {"holder","value","season",
#                                          "team"}}, "season": {...},
#                    "team_season": {...}},
#   "award_history_seed": [{"award","season","winner","team"}],
#   "landmarks_seed": [{"kind","season","subject","detail"}],
# }

_ERA_RULE_KEYS = {
    "era", "custom_scoring_multiplier", "ot_format", "shootout",
    "loser_point", "playoff_format", "playoff_teams",
    "playoff_series_best_of", "roster_size", "dressed_skaters",
    "dressed_goalies", "cap_enabled", "salary_cap_millions",
    "cap_floor_ratio", "games_per_team", "season_weeks",
    "max_games_per_week", "max_meetings_per_opponent",
    "expansion_enabled", "max_teams", "protection_scheme",
    "relocation_enabled", "allow_imbalance",
}

EXAMPLE_ERA_PACK: Dict[str, Any] = {
    "pack_id": "founding_era_example",
    "name": "Founding Era (example pack)",
    "version": 1,
    "seasons": {"start": 1, "end": 12},
    "rules": {"era": "defensive", "ot_format": "none", "shootout": False,
              "loser_point": False, "playoff_teams": 4,
              "cap_enabled": False, "games_per_team": 70,
              "roster_size": 20},
    "teams": [
        {"name": "Harbor City Mariners", "city": "Harbor City",
         "abbreviation": "HCM", "division": "Founders",
         "conference": "Founders", "colors": ["#0b3d5c", "#d9a441"],
         "retired_numbers": [{"number": 4, "player": "Example Captain",
                              "year": 9}]},
        {"name": "Ironworks Foundry", "city": "Ironworks",
         "abbreviation": "IRN", "division": "Founders",
         "conference": "Founders", "colors": ["#3a3a3a", "#c7512c"],
         "retired_numbers": []},
    ],
    "records_seed": {
        "career": {"goals": {"holder": "Example Captain", "value": 212,
                             "season": 9, "team": "Harbor City Mariners"}},
        "season": {"goals": {"holder": "Example Winger", "value": 38,
                             "season": 7, "team": "Ironworks Foundry"}},
    },
    "award_history_seed": [
        {"award": "mvp", "season": 8, "winner": "Example Captain",
         "team": "Harbor City Mariners"},
    ],
    "landmarks_seed": [
        {"kind": "league_founded", "season": 1, "subject": "Founding Era",
         "detail": "The founding clubs drop the puck."},
    ],
}


def validate_era_pack(pack: Any) -> Dict[str, Any]:
    """{ok, errors, warnings}. Never raises; unknown keys warn."""
    errors: List[str] = []
    warnings: List[str] = []
    if not isinstance(pack, dict):
        return {"ok": False, "errors": ["pack is not a dict"],
                "warnings": []}
    for key in pack:
        if key not in ("pack_id", "name", "version", "seasons", "rules",
                       "teams", "records_seed", "award_history_seed",
                       "landmarks_seed"):
            warnings.append(f"unknown top-level key {key!r} (ignored)")
    if not str(pack.get("pack_id") or "").strip():
        errors.append("pack_id is required")
    if _int(pack.get("version"), 0) < 1:
        errors.append("version must be a positive integer")
    seasons = pack.get("seasons")
    if seasons is not None:
        if not isinstance(seasons, dict) \
                or _num(seasons.get("start")) > _num(seasons.get("end")):
            errors.append("seasons.start must be <= seasons.end")
    rules = pack.get("rules") or {}
    if not isinstance(rules, dict):
        errors.append("rules must be a dict")
    else:
        for key in rules:
            if key not in _ERA_RULE_KEYS:
                warnings.append(f"unknown rules key {key!r} (ignored)")
        mult = rules.get("custom_scoring_multiplier")
        if mult is not None and not (0.70 <= _num(mult) <= 1.40):
            errors.append("custom_scoring_multiplier outside 0.70-1.40")
        if "games_per_team" in rules \
                and not (10 <= _int(rules["games_per_team"]) <= 110):
            errors.append("games_per_team outside 10-110")
        if "playoff_teams" in rules \
                and not (2 <= _int(rules["playoff_teams"]) <= 32):
            errors.append("playoff_teams outside 2-32")
    teams = pack.get("teams") or []
    if not isinstance(teams, list):
        errors.append("teams must be a list")
        teams = []
    seen_names, seen_abbr = set(), set()
    for i, team in enumerate(teams):
        if not isinstance(team, dict) or not team.get("name"):
            errors.append(f"teams[{i}] needs a name")
            continue
        name_key = str(team["name"]).strip().lower()
        if name_key in seen_names:
            errors.append(f"duplicate team name {team['name']!r}")
        seen_names.add(name_key)
        abbr = str(team.get("abbreviation") or "").strip().upper()
        if abbr:
            if abbr in seen_abbr:
                errors.append(f"duplicate abbreviation {abbr!r}")
            seen_abbr.add(abbr)
            if not (2 <= len(abbr) <= 4):
                warnings.append(f"abbreviation {abbr!r} is not 2-4 chars")
        nums = set()
        for row in team.get("retired_numbers") or []:
            number = _int((row or {}).get("number"), -1) \
                if isinstance(row, dict) else -1
            if not (1 <= number <= 99):
                errors.append(f"{team['name']}: retired number "
                              f"{number} outside 1-99")
            elif number in nums:
                errors.append(f"{team['name']}: number {number} "
                              f"retired twice")
            nums.add(number)
    seed = pack.get("records_seed") or {}
    if not isinstance(seed, dict):
        errors.append("records_seed must be a dict")
    else:
        for scope, cats in seed.items():
            if scope not in RECORD_CATEGORIES:
                errors.append(f"records_seed: unknown scope {scope!r}")
                continue
            if not isinstance(cats, dict):
                errors.append(f"records_seed.{scope} must be a dict")
                continue
            for cat, entry in cats.items():
                if cat not in RECORD_CATEGORIES[scope]:
                    errors.append(f"records_seed.{scope}: unknown "
                                  f"category {cat!r}")
                elif not isinstance(entry, dict) \
                        or "value" not in entry or not entry.get("holder"):
                    errors.append(f"records_seed.{scope}.{cat} needs "
                                  f"holder and value")
    for field in ("award_history_seed", "landmarks_seed"):
        rows = pack.get(field) or []
        if not isinstance(rows, list) or any(
                not isinstance(r, dict) for r in rows):
            errors.append(f"{field} must be a list of dicts")
    return {"ok": not errors, "errors": errors, "warnings": warnings}


def apply_era_pack(hist: Dict[str, Any], pack: Any,
                   season: Any = None) -> Dict[str, Any]:
    """Seed history from an era pack. Simulated history always wins:
    records only land if they beat (or fill) the book, awards only
    fill missing seasons, landmarks/numbers are add-only. Applying
    the same pack twice is a no-op. Returns a summary dict."""
    verdict = validate_era_pack(pack)
    if not verdict["ok"]:
        return {"ok": False, "errors": verdict["errors"],
                "warnings": verdict["warnings"], "applied": {}}
    pack_id = str(pack["pack_id"])
    if any(p.get("pack_id") == pack_id
           and _int(p.get("version")) >= _int(pack.get("version"))
           for p in hist["era_packs_applied"]):
        return {"ok": True, "errors": [], "warnings": verdict["warnings"],
                "applied": {}, "reason": "already applied"}
    source = f"era_pack:{pack_id}"
    applied = {"records": 0, "retired_numbers": 0, "awards": 0,
               "landmarks": 0}
    for scope, cats in (pack.get("records_seed") or {}).items():
        for cat, entry in cats.items():
            out = challenge_record(
                hist, scope, cat, entry["value"], entry["holder"],
                season=entry.get("season"), team=entry.get("team", ""),
                source=source)
            if out["outcome"] in ("new", "broken"):
                applied["records"] += 1
    for team in pack.get("teams") or []:
        for row in team.get("retired_numbers") or []:
            if _register_number(hist, str(team["name"]), row.get("number"),
                                row.get("player", ""), row.get("year"),
                                source):
                applied["retired_numbers"] += 1
    for row in pack.get("award_history_seed") or []:
        if record_award(hist, row.get("award"), row.get("season"),
                        row.get("winner"), team=row.get("team", ""),
                        source=source)["reason"] == "":
            applied["awards"] += 1
    for row in pack.get("landmarks_seed") or []:
        if record_landmark(hist, str(row.get("kind", "era")),
                           row.get("season"), str(row.get("subject", "")),
                           str(row.get("detail", "")),
                           key=row.get("key")):
            applied["landmarks"] += 1
    hist["era_packs_applied"].append(
        {"pack_id": pack_id, "version": _int(pack.get("version")),
         "season": season})
    return {"ok": True, "errors": [], "warnings": verdict["warnings"],
            "applied": applied}


def pack_to_commissioner_settings(pack: Any) -> Dict[str, Any]:
    """Map a pack's rules onto commissioner_era settings fields.

    Returns {settings: CommissionerSettings|None, errors}. Import is
    lazy so this module stays usable without the commissioner layer.
    """
    verdict = validate_era_pack(pack)
    if not verdict["ok"]:
        return {"settings": None, "errors": verdict["errors"]}
    rules = {k: v for k, v in (pack.get("rules") or {}).items()
             if k in _ERA_RULE_KEYS}
    try:
        from commissioner_era import CommissionerSettings
        settings = CommissionerSettings(**rules)
        check = settings.validate()
        errors = list(getattr(check, "errors", []) or [])
        return {"settings": settings if not errors else None,
                "errors": errors}
    except Exception as exc:  # pragma: no cover - defensive
        return {"settings": None, "errors": [f"settings build failed: {exc}"]}


# ---------------------------------------------------------------------------
# Whole-league backfill (old saves / first load)
# ---------------------------------------------------------------------------

def rebuild_from_league(hist: Dict[str, Any], league: Any,
                        league_history: Any = None,
                        season: Any = None) -> Dict[str, Any]:
    """Idempotent backfill: records, retired numbers, awards,
    landmarks and milestone baselines from live league state.

    This is the load-time entry point: an old save with no history
    state gains a full book from what the save actually contains --
    nothing is invented beyond the save's own numbers.
    """
    if season is None:
        season = getattr(league, "season_year", None)
    record_events = []
    for team in getattr(league, "teams", None) or []:
        team_name = str(getattr(team, "team_name", "") or "")
        for player in list(getattr(team, "roster", None) or []) \
                + list(getattr(team, "ahl_roster", None) or []):
            record_events.extend(
                observe_player(hist, player, season, team_name))
        record_events.extend(observe_team_season(hist, team, season))
    # Retired snapshots also hold career marks worth challenging with.
    for snap in getattr(league, "retired_players", None) or []:
        if not isinstance(snap, dict):
            continue
        for cat, key in (("games", "games"), ("goals", "goals"),
                         ("assists", "assists"), ("points", "points"),
                         ("wins", "wins"), ("shutouts", "shutouts")):
            if snap.get(key):
                challenge_record(hist, "career", cat, snap[key],
                                 snap.get("name", "Unknown"),
                                 season=snap.get("retired_year"),
                                 team=snap.get("team_name", ""),
                                 holder_id=snap.get("player_id"),
                                 source="retired")
    return {
        "record_events": record_events,
        "retired_numbers_added": sync_retired_numbers(hist, league),
        "awards_added": import_award_history(hist, league, league_history),
        "landmarks_found": scan_landmarks(hist, league, league_history),
        "milestone_beats": scan_milestone_beats(hist, league, season),
    }
