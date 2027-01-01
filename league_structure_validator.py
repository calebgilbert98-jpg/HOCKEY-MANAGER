#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""League-structure validator: is this world legal before a career starts?

One gate that checks the four things that can silently corrupt a
career if they are wrong on day one, against the league's rule sheet
(``league_rule_sheets``) for the season in question:

- **structure** -- teams exist, ids/names unique, conferences/divisions
  not lopsided beyond tolerance;
- **schedule** -- every team plays exactly ``games_per_team``, home/away
  balanced, nobody plays themselves, nobody is double-booked on a date,
  opponents exist, dates sit inside the sheet's season window;
- **rosters** -- size within [roster_min, roster_max], enough goalies,
  no player rostered by two teams, import cap honoured when declared;
- **rules / draft / playoffs** -- the sheet itself is legal and coherent
  with the structure (playoff field fits the league, draft picks fit
  the eligible pool and age window, bracket seeds unique).

Input is a plain spec dict (see :func:`validate_spec`) so setup screens,
custom-league builders and tests can validate *before* any live objects
exist; :func:`validate_live_league` adapts a live ``League`` object to
the same spec.  Errors block a career start; warnings do not.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional

__all__ = [
    "Issue", "ValidationReport", "validate_spec", "validate_live_league",
    "can_start_career",
]


@dataclass
class Issue:
    severity: str            # "error" | "warning"
    code: str
    path: str                # e.g. "schedule", "rosters[TOR]"
    message: str

    def to_dict(self) -> Dict[str, Any]:
        return {"severity": self.severity, "code": self.code,
                "path": self.path, "message": self.message}


@dataclass
class ValidationReport:
    league_code: str = ""
    season: int = 0
    issues: List[Issue] = field(default_factory=list)

    @property
    def errors(self) -> List[Issue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> List[Issue]:
        return [i for i in self.issues if i.severity == "warning"]

    @property
    def legal(self) -> bool:
        return not self.errors

    def add(self, severity: str, code: str, path: str, message: str):
        self.issues.append(Issue(severity, code, path, message))

    def error(self, code: str, path: str, message: str):
        self.add("error", code, path, message)

    def warn(self, code: str, path: str, message: str):
        self.add("warning", code, path, message)

    def summary(self) -> str:
        head = (f"{self.league_code} {self.season}: "
                f"{'LEGAL' if self.legal else 'ILLEGAL'} "
                f"({len(self.errors)} errors, "
                f"{len(self.warnings)} warnings)")
        lines = [head] + [f"  [{i.severity}] {i.path} {i.code}: {i.message}"
                          for i in self.issues]
        return "\n".join(lines)

    def to_dict(self) -> Dict[str, Any]:
        return {"league_code": self.league_code, "season": self.season,
                "legal": self.legal,
                "issues": [i.to_dict() for i in self.issues]}


def _sheet_for(spec: Dict[str, Any], season: int):
    """Resolve the rule sheet: explicit dict/object, book, or default."""
    raw = spec.get("rule_sheet")
    if raw is not None:
        try:
            from league_rule_sheets import RuleSheet
            return raw if hasattr(raw, "validate") \
                else RuleSheet.from_dict(raw)
        except Exception:
            return None
    try:
        from league_rule_sheets import default_book
        book = spec.get("rule_book") or default_book()
        if isinstance(book, dict):
            from league_rule_sheets import RuleSheetBook
            book = RuleSheetBook.from_dict(book)
        return book.resolve(str(spec.get("league_code") or "NHL"), season)
    except Exception:
        return None


def _as_date(value: Any) -> Optional[date]:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (ValueError, TypeError):
        return None


def _window_contains(md_start: str, md_end: str, d: date) -> bool:
    """Is ``d`` inside an MM-DD window that may wrap the new year?"""
    md = (d.month, d.day)
    start = tuple(int(x) for x in md_start.split("-"))
    end = tuple(int(x) for x in md_end.split("-"))
    if start <= end:
        return start <= md <= end
    return md >= start or md <= end


def validate_spec(spec: Dict[str, Any]) -> ValidationReport:
    """Validate a league spec dict.

    Spec shape (all but ``teams`` optional, but absent sections that the
    sheet requires are errors, not skips)::

        {"league_code": "NHL", "season": 2026,
         "rule_sheet": {...} | RuleSheet,      # or "rule_book"
         "teams": [{"id": "TOR", "name": "...", "conference": "East",
                    "division": "Atlantic",
                    "roster": [{"id": 1, "position": "G",
                                "import": False, "age": 24}, ...]}],
         "schedule": [{"date": "2026-10-07", "home": "TOR",
                       "away": "MTL", "preseason": False}],
         "draft": {"rounds": 7, "eligible": 320,
                   "ages": [18, 19, ...]},     # ages optional
         "playoffs": {"teams": 16, "seeds": ["TOR", ...]}}
    """
    season = int(spec.get("season") or 2026)
    code = str(spec.get("league_code") or "NHL")
    rep = ValidationReport(league_code=code, season=season)
    sheet = _sheet_for(spec, season)
    if sheet is None:
        rep.error("no_rule_sheet", "rules",
                  f"no rule sheet resolves for {code} {season}")
        return rep
    for msg in sheet.validate():
        rep.error("illegal_rule_sheet", "rules", msg)
    if rep.issues:
        return rep          # nothing can be measured against a broken sheet

    teams = spec.get("teams") or []
    team_ids: List[str] = []
    # -- structure -------------------------------------------------------
    if len(teams) < 2:
        rep.error("too_few_teams", "structure",
                  f"{len(teams)} teams; a league needs at least 2")
    seen_ids, seen_names = Counter(), Counter()
    confs, divs = Counter(), Counter()
    for t in teams:
        tid = str(t.get("id") or t.get("name") or "")
        team_ids.append(tid)
        seen_ids[tid] += 1
        seen_names[str(t.get("name") or tid)] += 1
        if t.get("conference"):
            confs[str(t["conference"])] += 1
        if t.get("division"):
            divs[str(t["division"])] += 1
    for tid, n in seen_ids.items():
        if n > 1:
            rep.error("duplicate_team_id", "structure",
                      f"team id {tid!r} appears {n} times")
        if not tid:
            rep.error("missing_team_id", "structure",
                      "a team has neither id nor name")
    for name, n in seen_names.items():
        if n > 1:
            rep.error("duplicate_team_name", "structure",
                      f"team name {name!r} appears {n} times")
    for label, counts in (("conference", confs), ("division", divs)):
        if len(counts) > 1 and max(counts.values()) \
                - min(counts.values()) > 2:
            rep.warn("lopsided_" + label, "structure",
                     f"{label} sizes {dict(counts)} differ by more than 2")
    id_set = set(team_ids)

    # -- rosters ---------------------------------------------------------
    player_owner: Dict[str, str] = {}
    for t in teams:
        tid = str(t.get("id") or t.get("name") or "")
        roster = t.get("roster")
        if roster is None:
            rep.warn("no_roster", f"rosters[{tid}]",
                     "no roster supplied; roster legality unchecked")
            continue
        if not sheet.roster_min <= len(roster) <= sheet.roster_max:
            rep.error("roster_size", f"rosters[{tid}]",
                      f"{len(roster)} players outside "
                      f"[{sheet.roster_min}, {sheet.roster_max}]")
        goalies = sum(1 for p in roster
                      if str(p.get("position") or "").upper()
                      in ("G", "GOALIE", "GOALTENDER"))
        if goalies < sheet.min_goalies:
            rep.error("goalie_shortage", f"rosters[{tid}]",
                      f"{goalies} goalies, sheet requires "
                      f"{sheet.min_goalies}")
        if sheet.import_limit is not None:
            imports = sum(1 for p in roster if p.get("import"))
            if imports > sheet.import_limit:
                rep.error("import_limit", f"rosters[{tid}]",
                          f"{imports} imports over limit "
                          f"{sheet.import_limit}")
        for p in roster:
            pid = str(p.get("id") if p.get("id") is not None
                      else p.get("name") or "")
            if not pid:
                rep.warn("anonymous_player", f"rosters[{tid}]",
                         "a rostered player has no id or name")
                continue
            if pid in player_owner and player_owner[pid] != tid:
                rep.error("player_on_two_teams", "rosters",
                          f"player {pid!r} rostered by both "
                          f"{player_owner[pid]} and {tid}")
            player_owner.setdefault(pid, tid)

    # -- schedule --------------------------------------------------------
    schedule = spec.get("schedule")
    if schedule is None:
        rep.error("no_schedule", "schedule",
                  "no schedule supplied; a career cannot start without one")
    else:
        played, home_ct, away_ct = Counter(), Counter(), Counter()
        by_date: Dict[str, Counter] = defaultdict(Counter)
        for g in schedule:
            if g.get("preseason"):
                continue
            home, away = str(g.get("home") or ""), str(g.get("away") or "")
            d = _as_date(g.get("date"))
            if d is None:
                rep.error("bad_game_date", "schedule",
                          f"unparseable date {g.get('date')!r}")
                continue
            if home == away:
                rep.error("self_game", "schedule",
                          f"{home} plays itself on {d}")
            for tid in (home, away):
                if tid not in id_set:
                    rep.error("unknown_team", "schedule",
                              f"{tid!r} is not a league team ({d})")
                by_date[d.isoformat()][tid] += 1
            played[home] += 1
            played[away] += 1
            home_ct[home] += 1
            away_ct[away] += 1
            if not _window_contains(sheet.season_start,
                                    sheet.season_end, d):
                rep.error("outside_season_window", "schedule",
                          f"game on {d} outside sheet window "
                          f"{sheet.season_start}..{sheet.season_end}")
        for tid in team_ids:
            if played[tid] != sheet.games_per_team:
                rep.error("games_per_team", f"schedule[{tid}]",
                          f"plays {played[tid]}, sheet requires "
                          f"{sheet.games_per_team}")
            if abs(home_ct[tid] - away_ct[tid]) > 2:
                rep.warn("home_away_imbalance", f"schedule[{tid}]",
                         f"{home_ct[tid]} home / {away_ct[tid]} away")
        for dstr, counts in by_date.items():
            for tid, n in counts.items():
                if n > 1:
                    rep.error("double_booked", "schedule",
                              f"{tid} plays {n} games on {dstr}")

    # -- draft -----------------------------------------------------------
    draft = spec.get("draft")
    if sheet.draft_rounds > 0:
        if not isinstance(draft, dict):
            rep.warn("no_draft_spec", "draft",
                     "sheet has a draft but no draft spec supplied")
        else:
            rounds = int(draft.get("rounds", sheet.draft_rounds))
            if rounds != sheet.draft_rounds:
                rep.error("draft_rounds", "draft",
                          f"{rounds} rounds, sheet requires "
                          f"{sheet.draft_rounds}")
            picks = rounds * max(1, len(teams))
            eligible = draft.get("eligible")
            if eligible is not None and int(eligible) < picks:
                rep.error("draft_pool_too_small", "draft",
                          f"{eligible} eligible players for {picks} picks")
            for age in draft.get("ages") or []:
                if not sheet.draft_min_age <= int(age) \
                        <= sheet.draft_max_age:
                    rep.error("draft_age", "draft",
                              f"eligible player aged {age} outside "
                              f"[{sheet.draft_min_age}, "
                              f"{sheet.draft_max_age}]")
                    break

    # -- playoffs --------------------------------------------------------
    playoffs = spec.get("playoffs") or {}
    p_teams = int(playoffs.get("teams", sheet.playoff_teams))
    if p_teams != sheet.playoff_teams:
        rep.error("playoff_teams", "playoffs",
                  f"{p_teams} playoff teams, sheet requires "
                  f"{sheet.playoff_teams}")
    if p_teams > len(teams):
        rep.error("playoff_field_too_big", "playoffs",
                  f"{p_teams} playoff teams from {len(teams)} clubs")
    if p_teams % 2:
        rep.warn("odd_playoff_field", "playoffs",
                 f"{p_teams} is odd; bracket needs byes/play-ins")
    seeds = playoffs.get("seeds") or []
    if seeds:
        if len(seeds) != len(set(map(str, seeds))):
            rep.error("duplicate_seed", "playoffs",
                      "a team is seeded more than once")
        for s in seeds:
            if str(s) not in id_set:
                rep.error("unknown_seed", "playoffs",
                          f"seed {s!r} is not a league team")
    return rep


def _player_spec(player: Any) -> Dict[str, Any]:
    pos = getattr(player, "primary_position", None)
    pos = getattr(pos, "value", pos)
    return {"id": getattr(player, "id", None),
            "name": getattr(player, "full_name", None),
            "position": str(pos or ""),
            "import": bool(getattr(player, "is_import", False)),
            "age": getattr(player, "age", None)}


def _draft_rounds(league: Any) -> int:
    """Rounds in this league's draft, from the picks the clubs hold."""
    rounds = {int(getattr(p, "round", 0) or 0)
              for t in getattr(league, "teams", None) or []
              for p in _picks_of(t)}
    return max(rounds, default=0) or 7


def _picks_of(team: Any):
    picks = getattr(team, "draft_picks", None) or ()
    if isinstance(picks, dict):
        for value in picks.values():
            yield from value if isinstance(value, (list, tuple)) else (value,)
    else:
        yield from picks


def _playoff_field(league: Any) -> int:
    """How many clubs qualify: a universe pack's own number, or 16."""
    rules = (getattr(league, "universe_pack", None) or {}).get("rules") or {}
    return int(rules.get("playoff_teams") or 16)


def validate_live_league(league: Any, season: Optional[int] = None,
                         rule_book: Any = None,
                         league_code: str = "NHL") -> ValidationReport:
    """Adapt a live League object to a spec and validate it.

    Duck-typed and never raises: unreadable pieces become warnings /
    errors in the report instead of exceptions at career start.
    """
    season = int(season or getattr(league, "season_year", 2026) or 2026)
    teams = []

    from managed_leagues import is_managed

    def _farm(club):
        """The affiliates and the clubs abroad play their own leagues, by
        their own rules."""
        name = str(getattr(club, "league_name", "") or "")
        return league_code == "NHL" and ("American" in name
                                         or is_managed(name))

    for t in getattr(league, "teams", None) or []:
        if _farm(t):
            continue
        teams.append({
            "id": getattr(t, "team_name", str(t)),
            "name": getattr(t, "team_name", str(t)),
            "conference": getattr(t, "conference", None),
            "division": getattr(t, "division", None),
            "roster": [_player_spec(p)
                       for p in getattr(t, "roster", None) or []],
        })
    schedule = []
    for entry in getattr(league, "schedule", None) or []:
        if isinstance(entry, dict):
            home, away = entry.get("home_team"), entry.get("away_team")
            if _farm(home) or _farm(away):
                continue
            schedule.append({
                "date": entry.get("date"),
                "home": getattr(home, "team_name", home),
                "away": getattr(away, "team_name", away),
                "preseason": bool(entry.get("preseason"))})
        elif isinstance(entry, (tuple, list)) and len(entry) >= 3 \
                and hasattr(entry[1], "team_name") and not _farm(entry[1]):
            schedule.append({"date": entry[0],
                             "home": entry[1].team_name,
                             "away": getattr(entry[2], "team_name",
                                             entry[2])})
    spec: Dict[str, Any] = {
        "league_code": league_code, "season": season, "teams": teams,
        "schedule": schedule if schedule else None,
        "draft": {"rounds": _draft_rounds(league),
                  "eligible": len(getattr(league, "draft_prospects",
                                          None) or []) or None},
        "playoffs": {"teams": _playoff_field(league)},
    }
    if rule_book is not None:
        spec["rule_book"] = rule_book
    try:
        return validate_spec(spec)
    except Exception as exc:                       # never break setup
        rep = ValidationReport(league_code=league_code, season=season)
        rep.error("validator_failure", "structure", str(exc))
        return rep


def can_start_career(spec_or_league: Any, **kwargs) -> ValidationReport:
    """Pre-career gate: report.legal is the go/no-go."""
    if isinstance(spec_or_league, dict):
        return validate_spec(spec_or_league)
    return validate_live_league(spec_or_league, **kwargs)
