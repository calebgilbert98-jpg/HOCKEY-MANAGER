#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Per-league rule sheets: editable data, era-aware (original design).

Every league in the world -- the NHL/AHL the GM lives in and the
pipeline leagues (juniors/college/Europe) -- gets a *rule sheet*: one
flat, JSON-able record of the numbers that define how that league runs
(schedule length, points, overtime, playoffs, rosters, draft).  Sheets
are data, not code: a commissioner edit is a field change on a sheet,
validated before it lands, and persisted with the save.

Era awareness: a league may carry several sheets with disjoint
``[effective_from_season, effective_to_season]`` ranges (e.g. the NHL
sheet steps from an 82-game sheet to the current 84-game sheet).
:meth:`RuleSheetBook.resolve` picks the sheet in force for a season;
adding a future era never rewrites history, and a scheduled rule
change (world_event_scheduler) is just a new era sheet.

The sheets are a reference and a record. The schedule, standings, overtime
and draft code of the NHL does not read them: what an edit there would do to
a running season is a design decision nobody has made. The structure check
(``league_structure_validator``) is what measures a league against its sheet.

Defaults mirror the values the game already plays by (NHL 84 games /
16 playoff teams / best-of-7, AHL 48 / 16 / best-of-5, pipeline leagues
from ``pipeline_leagues.LEAGUES`` when importable) so adopting sheets
changes no behaviour until someone edits one.
"""
from __future__ import annotations

import copy
import json
from dataclasses import asdict, dataclass, field, fields
from typing import Any, Dict, List, Optional, Tuple

__all__ = [
    "RuleSheet", "RuleSheetBook", "default_book", "POINTS_SYSTEMS",
    "OT_FORMATS", "EDITABLE_FIELDS",
]

POINTS_SYSTEMS = ("2pt", "3pt")          # 2-1-0 / 3-2-1-0
OT_FORMATS = ("none", "3v3_5", "4v4_5", "5v5_20", "3v3_20")

# Fields a commissioner may edit in place.  Identity/era fields change
# only through add_era/remove so history stays coherent.
EDITABLE_FIELDS = (
    "name", "games_per_team", "points_system", "ot_format", "shootout",
    "allow_ties", "playoff_teams", "playoff_series_wins",
    "roster_min", "roster_max", "dressed_skaters", "dressed_goalies",
    "min_goalies", "import_limit", "draft_rounds", "draft_min_age",
    "draft_max_age", "salary_cap_enabled", "trade_deadline",
    "season_start", "season_end",
)


@dataclass
class RuleSheet:
    """One league's rules for one era.  All fields JSON-able."""
    league_code: str
    name: str = ""
    effective_from_season: int = 2026
    effective_to_season: Optional[int] = None   # None = open-ended
    games_per_team: int = 82
    points_system: str = "2pt"
    ot_format: str = "3v3_5"
    shootout: bool = True
    allow_ties: bool = False
    playoff_teams: int = 16
    playoff_series_wins: int = 4                # 1 = single elimination
    roster_min: int = 20
    roster_max: int = 23
    dressed_skaters: int = 18
    dressed_goalies: int = 2
    min_goalies: int = 2
    import_limit: Optional[int] = None          # None = no import cap
    draft_rounds: int = 7
    draft_min_age: int = 18
    draft_max_age: int = 20
    salary_cap_enabled: bool = True
    trade_deadline: str = "03-07"               # MM-DD
    season_start: str = "10-07"                 # MM-DD (regular season)
    season_end: str = "04-25"                   # MM-DD

    # -- validation -----------------------------------------------------
    def validate(self) -> List[str]:
        """Human-readable rule errors; empty list = legal sheet."""
        e: List[str] = []
        if not str(self.league_code or "").strip():
            e.append("league_code is empty")
        if self.effective_to_season is not None and \
                self.effective_to_season < self.effective_from_season:
            e.append("effective_to_season precedes effective_from_season")
        if not 10 <= int(self.games_per_team) <= 100:
            e.append(f"games_per_team {self.games_per_team} outside 10-100")
        if self.points_system not in POINTS_SYSTEMS:
            e.append(f"points_system {self.points_system!r} not in "
                     f"{POINTS_SYSTEMS}")
        if self.ot_format not in OT_FORMATS:
            e.append(f"ot_format {self.ot_format!r} not in {OT_FORMATS}")
        if self.shootout and self.ot_format == "none":
            e.append("shootout requires an overtime format")
        if self.allow_ties and self.shootout:
            e.append("allow_ties and shootout are mutually exclusive")
        if int(self.playoff_teams) < 2:
            e.append("playoff_teams must be at least 2")
        if int(self.playoff_series_wins) not in (1, 2, 3, 4):
            e.append("playoff_series_wins must be 1-4")
        if int(self.roster_min) > int(self.roster_max):
            e.append("roster_min exceeds roster_max")
        if int(self.roster_min) < 12:
            e.append("roster_min below 12 cannot dress a team")
        dressed = int(self.dressed_skaters) + int(self.dressed_goalies)
        if dressed > int(self.roster_max):
            e.append(f"dressed players ({dressed}) exceed roster_max "
                     f"({self.roster_max})")
        if int(self.dressed_goalies) < 1:
            e.append("dressed_goalies must be at least 1")
        if int(self.min_goalies) < 1:
            e.append("min_goalies must be at least 1")
        if int(self.min_goalies) > int(self.roster_max):
            e.append("min_goalies exceeds roster_max")
        if self.import_limit is not None and int(self.import_limit) < 0:
            e.append("import_limit cannot be negative")
        if not 0 <= int(self.draft_rounds) <= 15:
            e.append("draft_rounds outside 0-15")
        if int(self.draft_min_age) > int(self.draft_max_age):
            e.append("draft_min_age exceeds draft_max_age")
        if not 15 <= int(self.draft_min_age) <= 25:
            e.append("draft_min_age outside 15-25")
        for label, md in (("trade_deadline", self.trade_deadline),
                          ("season_start", self.season_start),
                          ("season_end", self.season_end)):
            if not _valid_mmdd(md):
                e.append(f"{label} {md!r} is not MM-DD")
        return e

    def covers(self, season: int) -> bool:
        return self.effective_from_season <= int(season) and (
            self.effective_to_season is None
            or int(season) <= self.effective_to_season)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Any) -> "RuleSheet":
        if not isinstance(data, dict):
            raise ValueError("rule sheet must be a dict")
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})


def _valid_mmdd(value: Any) -> bool:
    try:
        m, d = str(value).split("-")
        return 1 <= int(m) <= 12 and 1 <= int(d) <= 31
    except (ValueError, AttributeError):
        return False


def _default_sheets() -> List[RuleSheet]:
    sheets = [
        # NHL: the game's current 84-game sheet, with the pre-2026
        # 82-game era preserved behind it.
        RuleSheet("NHL", "National Hockey League", 1900, 2025,
                  games_per_team=82, season_start="10-07",
                  season_end="04-25"),
        RuleSheet("NHL", "National Hockey League", 2026, None,
                  games_per_team=84, season_start="10-01",
                  season_end="04-25"),
        # AHL as the game plays it: 48 games, top 16, best-of-5.
        RuleSheet("AHL", "American Hockey League", 1900, None,
                  games_per_team=48, playoff_teams=16,
                  playoff_series_wins=3, roster_min=18, roster_max=30,
                  draft_rounds=0, salary_cap_enabled=False,
                  season_start="10-01", season_end="04-20"),
    ]
    # Pipeline leagues: derive from their live definitions so the sheet
    # can never drift from the fixtures actually generated.
    try:
        import pipeline_leagues as _pl
        for code, spec in _pl.LEAGUES.items():
            (sm, sd), (em, ed) = spec["window"]
            sheets.append(RuleSheet(
                code, spec.get("name", code), 1900, None,
                games_per_team=int(spec["games"]),
                points_system=str(spec.get("points", "2pt")),
                playoff_teams=8,
                playoff_series_wins=int(spec.get("series_wins", 4)),
                roster_min=18, roster_max=30, draft_rounds=0,
                salary_cap_enabled=False,
                season_start=f"{sm:02d}-{sd:02d}",
                season_end=f"{em:02d}-{ed:02d}"))
    except Exception:
        pass
    return sheets


def _coerce(field_name: str, value: Any) -> Any:
    """``value`` as the type the field holds; ValueError when it is not."""
    like = getattr(RuleSheet(league_code="x"), field_name)
    if field_name == "import_limit":
        return None if value in (None, "") else int(value)
    if isinstance(like, bool):
        if isinstance(value, str):
            word = value.strip().lower()
            if word not in ("true", "false", "yes", "no", "1", "0"):
                raise ValueError(value)
            return word in ("true", "yes", "1")
        return bool(value)
    if isinstance(like, int):
        if isinstance(value, float) and value != int(value):
            raise ValueError(value)
        return int(value)
    return str(value)


class RuleSheetBook:
    """All leagues' sheets across eras; editable, persisted as data."""

    VERSION = 1

    def __init__(self, sheets: Optional[List[RuleSheet]] = None):
        self.sheets: List[RuleSheet] = list(sheets or [])

    # -- lookup ---------------------------------------------------------
    def league_codes(self) -> List[str]:
        return sorted({s.league_code for s in self.sheets})

    def sheets_for(self, code: str) -> List[RuleSheet]:
        return sorted((s for s in self.sheets
                       if s.league_code == code),
                      key=lambda s: s.effective_from_season)

    def resolve(self, code: str, season: int) -> Optional[RuleSheet]:
        """Sheet in force for (league, season); nearest era as fallback.

        Exact era coverage wins.  Outside every era (before the first /
        in a gap) the closest sheet is returned so callers always get
        usable rules, but :meth:`validate_book` flags the gap.
        """
        cands = self.sheets_for(code)
        if not cands:
            return None
        for s in cands:
            if s.covers(season):
                return s
        before = [s for s in cands
                  if s.effective_from_season <= season]
        return before[-1] if before else cands[0]

    # -- editing --------------------------------------------------------
    def edit_field(self, code: str, season: int, field_name: str,
                   value: Any) -> Tuple[bool, List[str]]:
        """Edit one field of the sheet in force; atomic on validation.

        Returns ``(ok, errors)``.  On any error the book is unchanged.
        """
        if field_name not in EDITABLE_FIELDS:
            return False, [f"{field_name!r} is not an editable field"]
        sheet = self.resolve(code, season)
        if sheet is None:
            return False, [f"unknown league {code!r}"]
        trial = RuleSheet.from_dict(sheet.to_dict())
        try:
            value = _coerce(field_name, value)
            setattr(trial, field_name, value)
            errors = trial.validate()
        except (TypeError, ValueError):
            return False, [f"{value!r} is not a value for {field_name}"]
        if errors:
            return False, errors
        setattr(sheet, field_name, value)
        return True, []

    def add_era(self, sheet: RuleSheet) -> Tuple[bool, List[str]]:
        """Insert a new era sheet, closing the era it supersedes.

        The previous open-ended sheet for the league is closed the
        season before the new one starts, so eras never overlap.
        """
        try:
            errors = sheet.validate()
        except (TypeError, ValueError) as e:
            errors = [f"the sheet holds a value of the wrong kind: {e}"]
        if errors:
            return False, errors
        later = [s for s in self.sheets_for(sheet.league_code)
                 if s.effective_from_season > sheet.effective_from_season]
        if later and (sheet.effective_to_season is None
                      or sheet.effective_to_season
                      >= later[0].effective_from_season):
            return False, [f"it would overlap the sheet from "
                           f"{later[0].effective_from_season}"]
        for s in self.sheets_for(sheet.league_code):
            if s.effective_from_season == sheet.effective_from_season:
                return False, [f"{sheet.league_code} already has a sheet "
                               f"from {sheet.effective_from_season}"]
            if s.covers(sheet.effective_from_season) and \
                    s.effective_from_season < sheet.effective_from_season:
                # Close the superseded era; remember to restore on fail.
                old_to = s.effective_to_season
                s.effective_to_season = sheet.effective_from_season - 1
                if s.validate():
                    s.effective_to_season = old_to
                    return False, ["closing the prior era would make it "
                                   "illegal"]
        self.sheets.append(copy.deepcopy(sheet))
        return True, []

    def schedule_rule_change(self, code: str, from_season: int,
                             changes: Dict[str, Any]
                             ) -> Tuple[bool, List[str]]:
        """Clone the current sheet into a future era with ``changes``."""
        base = self.resolve(code, from_season)
        if base is None:
            return False, [f"unknown league {code!r}"]
        bad = [k for k in changes if k not in EDITABLE_FIELDS]
        if bad:
            return False, [f"not editable: {', '.join(sorted(bad))}"]
        sheet = RuleSheet.from_dict(base.to_dict())
        sheet.effective_from_season = int(from_season)
        sheet.effective_to_season = None
        for k, v in changes.items():
            setattr(sheet, k, v)
        return self.add_era(sheet)

    def remove_era(self, code: str, from_season: int) -> bool:
        before = len(self.sheets)
        self.sheets = [s for s in self.sheets
                       if not (s.league_code == code
                               and s.effective_from_season == from_season)]
        return len(self.sheets) != before

    # -- whole-book validation -----------------------------------------
    def validate_book(self) -> List[str]:
        errors: List[str] = []
        for code in self.league_codes():
            eras = self.sheets_for(code)
            for s in eras:
                errors += [f"{code}@{s.effective_from_season}: {e}"
                           for e in s.validate()]
            for a, b in zip(eras, eras[1:]):
                if a.effective_to_season is None:
                    errors.append(f"{code}: era from "
                                  f"{a.effective_from_season} is open-ended "
                                  f"but era {b.effective_from_season} follows")
                elif a.effective_to_season >= b.effective_from_season:
                    errors.append(f"{code}: eras {a.effective_from_season} "
                                  f"and {b.effective_from_season} overlap")
                elif a.effective_to_season + 1 < b.effective_from_season:
                    errors.append(f"{code}: no sheet covers "
                                  f"{a.effective_to_season + 1}-"
                                  f"{b.effective_from_season - 1}")
        return errors

    # -- persistence ----------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        return {"version": self.VERSION,
                "sheets": [s.to_dict() for s in self.sheets]}

    @classmethod
    def from_dict(cls, data: Any) -> "RuleSheetBook":
        if isinstance(data, dict) and isinstance(data.get("sheets"), list):
            sheets = []
            for row in data["sheets"]:
                try:
                    sheets.append(RuleSheet.from_dict(row))
                except (ValueError, TypeError):
                    continue
            if sheets:
                return cls(sheets)
        return default_book()

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=1, sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> "RuleSheetBook":
        return cls.from_dict(json.loads(text))


def default_book() -> RuleSheetBook:
    return RuleSheetBook(_default_sheets())
