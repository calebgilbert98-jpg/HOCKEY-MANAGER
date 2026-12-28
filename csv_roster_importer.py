# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""
CSV roster import/export for Puck Dynasty (headless pipeline).

Two CSV files describe a league you can start a career with:

teams.csv — one row per team::

    team_name,city,division,conference,league

players.csv — one row per player. Only first_name/last_name are
required; everything else falls back to sensible defaults::

    first_name,last_name,team,position,age,nationality,height,weight,
    handedness,jersey_number,salary,contract_years,potential,
    roster_bucket,<attributes...>

* ``team`` matches a ``team_name`` from teams.csv (blank/unknown =
  free agent; unknown names are reported, never silently dropped).
* ``position`` is C, LW, RW, LD, RD, D or G (aliases like "Centre",
  "Left Wing", "Goalie" also work).
* ``roster_bucket`` is roster (default), ahl, prospects or free_agent.
* Attributes use the ~50 scale (1-60 accepted, clamped); they are
  doubled to the native 1-99 scale on import and halved on export.
* ``potential`` is a 1-20 grade (17+ = A, 14+ = B, 11+ = C, 8+ = D).
  It is stored as the matching letter grade plus a numeric potential
  on the native scale — never as the raw 1-20 number.
* ``height`` may be 6'1", centimetres, or total inches; ``weight``
  is pounds. ``salary`` may carry $ and commas.

Pipeline: write_templates() (format example) or
write_playable_template() (full fictional 32-club league) ->
validate_csv_files() (plain-language errors/warnings, row numbers)
-> import_league_from_csv() (refuses files with validation errors)
-> attach_imported_league() (start career, full rollback on failure).
export_league_to_csv() writes a live league back out for editing.

No real-player data ships in the templates: example rows are
fictional. Importing a roster file you obtained elsewhere is your
call — see ROSTER_SOURCE_OPTIONS.md for the licensing caveats.
"""

from __future__ import annotations

import csv
import os
import random
from typing import Any, Dict, List, Optional, Tuple

TEAM_HEADERS = ["team_name", "city", "division", "conference", "league"]

ATTR_HEADERS = [
    "skating", "shooting", "passing", "deking", "offensive_awareness",
    "defensive_awareness", "checking", "faceoffs", "strength",
    "goaltending",
    "stickhandling", "vision", "shooting_accuracy", "shooting_power",
    "wristshot", "slapshot", "pokecheck", "bodycheck", "deflections",
    "acceleration", "agility", "speed", "stamina", "balance", "endurance",
    "anticipation", "decision_making", "hockey_iq", "creativity",
    "work_rate", "composure", "determination", "teamwork", "leadership",
    "discipline", "flair", "consistency", "important_matches",
    "reflexes", "positioning", "rebound_control", "glove_hand",
    "stick_side", "breakaway_skill",
]

PLAYER_HEADERS = [
    "first_name", "last_name", "team", "position", "age", "nationality",
    "height", "weight", "handedness", "jersey_number", "salary",
    "contract_years", "potential", "roster_bucket",
] + ATTR_HEADERS

_POS_ALIASES = {"CENTRE": "C", "CENTER": "C", "LEFTWING": "LW",
                "RIGHTWING": "RW", "LEFTDEFENSE": "LD",
                "LEFTDEFENCE": "LD", "RIGHTDEFENSE": "RD",
                "RIGHTDEFENCE": "RD", "DEFENSE": "D", "DEFENCE": "D",
                "GOALKEEPER": "G", "GOALIE": "G", "NETMINDER": "G"}
_BUCKETS = {"roster": "roster", "nhl": "roster", "ahl": "ahl",
            "ahl_roster": "ahl", "prospects": "prospects",
            "prospect": "prospects", "free_agent": "free_agent",
            "free agent": "free_agent", "fa": "free_agent", "": "roster"}

# Fictional example rows (invented players/clubs — format demo only,
# not a playable league; see write_playable_template for that).
_EXAMPLE_TEAMS = [
    ["Harbour City Mariners", "Harbour City", "Atlantic", "Eastern",
     "National Hockey League"],
    ["Capital City Senators", "Capital City", "Atlantic", "Eastern",
     "National Hockey League"],
]
_EXAMPLE_PLAYERS = [
    ["Example", "Winger", "Harbour City Mariners", "RW", "27", "Canada",
     "6'1\"", "198", "Right", "88", "6500000", "4", "15", "roster",
     "42", "43", "40", "41", "42", "36", "34", "28", "38", "15"],
    ["Sample", "Centre", "Capital City Senators", "C", "24", "USA",
     "6'0\"", "190", "Left", "19", "4200000", "3", "16", "roster",
     "41", "39", "43", "40", "41", "38", "32", "40", "36", "15"],
]


def _pad_example(row):
    return row + [""] * (len(PLAYER_HEADERS) - len(row))


def write_templates(directory: str) -> Tuple[str, str]:
    """Write teams.csv / players.csv format examples (fictional rows)."""
    os.makedirs(directory, exist_ok=True)
    teams_path = os.path.join(directory, "teams.csv")
    players_path = os.path.join(directory, "players.csv")
    with open(teams_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(TEAM_HEADERS)
        w.writerows(_EXAMPLE_TEAMS)
    with open(players_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(PLAYER_HEADERS)
        w.writerows(_pad_example(r) for r in _EXAMPLE_PLAYERS)
    return teams_path, players_path


# ---------------------------------------------------------------- parsing

def _parse_num(value: Any) -> Optional[float]:
    """Number from a CSV cell; $ and commas allowed. None if blank/bad."""
    if value is None:
        return None
    s = str(value).strip().replace("$", "").replace(",", "").replace(" ", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _to_int(value: Any, default: int) -> int:
    n = _parse_num(value)
    return default if n is None else int(n)


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _norm_pos(value: Any) -> Optional[str]:
    """Canonical position or None if unrecognised/blank."""
    s = str(value or "").strip().upper()
    s = _POS_ALIASES.get(s.replace(" ", "").replace("-", ""), s)
    return s if s in ("C", "LW", "RW", "LD", "RD", "D", "G") else None


def _norm_bucket(value: Any) -> Optional[str]:
    return _BUCKETS.get(str(value or "").strip().lower())


def _norm_height(value: Any) -> Optional[str]:
    if value is None or str(value).strip() == "":
        return None
    s = str(value).strip()
    if "'" in s:
        return s
    n = _parse_num(s)
    if n is None:
        return None
    total_in = n / 2.54 if n > 100 else n  # cm vs total inches
    if not 48 <= total_in <= 96:
        return None
    feet, inches = int(total_in // 12), int(round(total_in % 12))
    if inches == 12:
        feet, inches = feet + 1, 0
    return f"{feet}'{inches}\""


def _potential_from_grade20(pot: int) -> Tuple[str, int]:
    """1-20 CSV grade -> (letter grade, native numeric potential)."""
    pot = _clamp(int(pot), 1, 20)
    grade = ("A" if pot >= 17 else "B" if pot >= 14 else
             "C" if pot >= 11 else "D" if pot >= 8 else "F")
    return grade, int(round(42.5 + 2.5 * pot))  # 20->92, 14->78, 8->62


def _grade20_from_player(p) -> int:
    """Export grade20 from the PUBLIC consensus grade only (audit2 #4).

    Was: sealed true_potential_grade first -- the exported CSV was a
    fog bypass / save-scum oracle (consensus-C true-A+ exported 20).
    Unknown consensus exports neutral C (12), never a sealed-derived
    number.  Monotonic in consensus grade via grade_ladder ranks."""
    from grade_ladder import grade_rank, normalize_grade
    grade = normalize_grade(getattr(p, "potential_grade", ""))
    if grade is None:
        return 12
    # Monotonic, bare-letter round-trip preserved (A 18, B 15, C 12,
    # D 9, F 5 -- _potential_from_grade20 maps each back to its letter).
    _by_rank = (5, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 20)
    return _by_rank[grade_rank(grade)]


def _read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        headers = [h.strip() if h else h for h in (reader.fieldnames or [])]
        rows = []
        for i, raw in enumerate(reader, start=2):
            row = {(k.strip() if k else k): v for k, v in raw.items()
                   if k is not None}
            if any(str(v or "").strip() for v in row.values()):
                rows.append((i, row))
    return headers, rows


# -------------------------------------------------------------- validation

def validate_csv_files(teams_path, players_path):
    """Plain-language validation. Returns (errors, warnings, preview,
    team_names). Errors block import; warnings import with a note.
    Every message names the file and row so it can be fixed in a
    spreadsheet without guessing."""
    errors, warnings, preview, team_names = [], [], [], []
    for path, label in ((teams_path, "teams.csv"),
                        (players_path, "players.csv")):
        if not path or not os.path.isfile(path):
            errors.append(f"{label}: file not found ({path or 'no file chosen'}).")
    if errors:
        return errors, warnings, preview, team_names
    try:
        team_headers, team_rows = _read_csv(teams_path)
    except Exception as e:
        return [f"teams.csv: could not read it ({e})."], warnings, preview, []
    try:
        player_headers, player_rows = _read_csv(players_path)
    except Exception as e:
        return [f"players.csv: could not read it ({e})."], warnings, preview, []

    for label, headers, known, required in (
            ("teams.csv", team_headers, TEAM_HEADERS, ["team_name"]),
            ("players.csv", player_headers, PLAYER_HEADERS,
             ["first_name", "last_name"])):
        if not headers:
            errors.append(f"{label}: no header row — the first row must "
                          f"name the columns ({', '.join(required)}…).")
            continue
        dup = sorted({h for h in headers if headers.count(h) > 1})
        if dup:
            errors.append(f"{label}: duplicate column(s) {', '.join(dup)} "
                          "— keep one of each.")
        for col in required:
            if col not in headers:
                errors.append(f"{label}: required column “{col}” is missing "
                              "from the header row.")
        unknown = [h for h in headers if h and h not in known]
        if unknown:
            warnings.append(f"{label}: unknown column(s) "
                            f"{', '.join(unknown)} will be ignored.")
    if errors:
        return errors, warnings, preview, team_names
    if not team_rows:
        errors.append("teams.csv: no teams in the file.")
    if not player_rows:
        errors.append("players.csv: no players in the file.")

    seen_teams = {}
    for i, row in team_rows:
        name = (row.get("team_name") or "").strip()
        if not name:
            errors.append(f"teams.csv row {i}: team_name is blank.")
        elif name.lower() in seen_teams:
            errors.append(f"teams.csv row {i}: duplicate team “{name}” "
                          f"(first on row {seen_teams[name.lower()]}).")
        else:
            seen_teams[name.lower()] = i
            team_names.append(name)
        for col in ("city", "division", "conference"):
            if name and not (row.get(col) or "").strip():
                warnings.append(f"teams.csv row {i} ({name}): {col} is "
                                "blank and will default — divisions/"
                                "conferences drive the schedule.")

    seen_players, jerseys = {}, {}
    counts = {n: {"skaters": 0, "goalies": 0, "payroll": 0}
              for n in team_names}
    canon = {n.lower(): n for n in team_names}
    for i, row in player_rows:
        fn = (row.get("first_name") or "").strip()
        ln = (row.get("last_name") or "").strip()
        if not fn or not ln:
            errors.append(f"players.csv row {i}: first_name and last_name "
                          "are both required.")
            continue
        name = f"{fn} {ln}"
        team = (row.get("team") or "").strip()
        bucket = _norm_bucket(row.get("roster_bucket"))
        if bucket is None:
            warnings.append(f"players.csv row {i} ({name}): roster_bucket "
                            f"“{row.get('roster_bucket')}” is not roster/"
                            "ahl/prospects/free_agent — treated as roster.")
            bucket = "roster"
        pos_raw = (row.get("position") or "").strip()
        pos = _norm_pos(pos_raw)
        if pos is None:
            warnings.append(f"players.csv row {i} ({name}): position "
                            f"“{pos_raw or 'blank'}” is not C/LW/RW/LD/RD/"
                            "D/G — he will import as a centre.")
            pos = "C"
        if team and team.lower() not in canon:
            warnings.append(f"players.csv row {i} ({name}): team “{team}” "
                            "is not in teams.csv — he will import as a "
                            "free agent.")
        elif team and bucket == "roster":
            c = counts[canon[team.lower()]]
            c["goalies" if pos == "G" else "skaters"] += 1
            c["payroll"] += _parse_num(row.get("salary")) or 0
        if team and bucket != "free_agent":
            jn = _parse_num(row.get("jersey_number"))
            if jn is not None:
                key = (team.lower(), int(jn))
                if key in jerseys:
                    warnings.append(f"players.csv row {i} ({name}): jersey "
                                    f"#{int(jn)} is also used on row "
                                    f"{jerseys[key]} for {team}.")
                jerseys.setdefault(key, i)
        for col, lo, hi, what in (("age", 14, 55, "age"),
                                  ("salary", 0, 30_000_000, "salary"),
                                  ("contract_years", 0, 15, "contract years"),
                                  ("potential", 1, 20, "potential (1–20)"),
                                  ("weight", 120, 320, "weight (lbs)"),
                                  ("jersey_number", 1, 98, "jersey number")):
            raw = (row.get(col) or "").strip()
            if not raw:
                continue
            val = _parse_num(raw)
            if val is None:
                errors.append(f"players.csv row {i} ({name}): {what} "
                              f"“{raw}” is not a number.")
            elif not lo <= val <= hi:
                warnings.append(f"players.csv row {i} ({name}): {what} "
                                f"{raw} is outside {lo}–{hi} and will "
                                "be clamped.")
        years = _parse_num(row.get("contract_years"))
        if years is not None and years > 8:
            warnings.append(f"players.csv row {i} ({name}): {int(years)} "
                            "contract years — NHL deals max out at 8.")
        hand = (row.get("handedness") or "").strip()
        if hand and hand.lower()[0] not in "lr":
            warnings.append(f"players.csv row {i} ({name}): handedness "
                            f"“{hand}” is not Left/Right and will be ignored.")
        height = (row.get("height") or "").strip()
        if height and _norm_height(height) is None:
            warnings.append(f"players.csv row {i} ({name}): height "
                            f"“{height}” is not understood (use 6'1\", "
                            "centimetres, or total inches) and will be ignored.")
        for col in ATTR_HEADERS:
            raw = (row.get(col) or "").strip()
            if not raw:
                continue
            val = _parse_num(raw)
            if val is None:
                errors.append(f"players.csv row {i} ({name}): attribute "
                              f"{col} “{raw}” is not a number.")
            elif not 1 <= val <= 60:
                warnings.append(f"players.csv row {i} ({name}): {col} "
                                f"{raw} is off the ~50 scale (1–60) and "
                                "will be clamped. CSV attributes are "
                                "doubled on import.")
        key = name.lower()
        if key in seen_players:
            warnings.append(f"players.csv row {i}: “{name}” also appears "
                            f"on row {seen_players[key]} — both will import.")
        else:
            seen_players[key] = i
        if len(preview) < 200:
            preview.append([name, team or "Free Agent", pos,
                            (row.get("age") or "").strip() or "?",
                            (row.get("salary") or "").strip() or "—"])

    for n in team_names:
        c = counts[n]
        if c["skaters"] < 18:
            warnings.append(f"{n}: only {c['skaters']} roster skaters — "
                            "a playable club needs at least 18 skaters "
                            "and 2 goalies; starting a career with thin "
                            "rosters may fail setup.")
        if c["skaters"] + c["goalies"] > 23:
            warnings.append(f"{n}: {c['skaters'] + c['goalies']} roster "
                            "players — over the 23-man NHL limit; extras "
                            "will need demoting before opening night.")
        if c["goalies"] < 2:
            warnings.append(f"{n}: only {c['goalies']} goalie(s) — dress "
                            "at least 2.")
        if c["payroll"] > 104_000_000:
            warnings.append(f"{n}: roster payroll ${c['payroll']:,.0f} is "
                            "over the $104M cap — cap compliance will "
                            "block opening night until trimmed.")
        elif 0 < c["payroll"] < 78_000_000 and c["skaters"] >= 18:
            warnings.append(f"{n}: roster payroll ${c['payroll']:,.0f} is "
                            "under the $78M floor.")
    divisions = {(r.get("division") or "").strip()
                 for _i, r in team_rows if (r.get("team_name") or "").strip()}
    if len(team_names) >= 8 and len(divisions - {""}) < 2:
        warnings.append("Every team is in the same division — the schedule "
                        "generator expects real divisions/conferences and "
                        "will produce the wrong number of games per club.")
    if len(team_names) % 2 == 1 and len(team_names) > 1:
        warnings.append(f"{len(team_names)} teams is an odd number — "
                        "scheduling works best with an even count.")
    if len(team_names) < 2:
        warnings.append("Fewer than 2 teams: you can import and inspect, "
                        "but a career needs at least 2 clubs (a full "
                        "league is 32).")
    return errors, warnings, preview, team_names


# ------------------------------------------------------------------ import

def import_league_from_csv(teams_path: str, players_path: str,
                           season_year: Optional[int] = None):
    """Build a Puck Dynasty League from teams.csv + players.csv.

    Returns (League, stats dict). Raises ValueError with the plain-
    language validation errors if the files would not pass
    validate_csv_files — bad data never imports silently.
    """
    from datetime import date
    from game_classes import League, Player, PlayerPosition, Team

    errors, _warnings, _preview, _names = validate_csv_files(
        teams_path, players_path)
    if errors:
        raise ValueError("CSV import blocked:\n" + "\n".join(errors[:20]))
    _th, team_rows = _read_csv(teams_path)
    _ph, player_rows = _read_csv(players_path)

    league = League("Imported CSV Rosters")
    league.season_year = season_year or date.today().year
    league.teams.clear()
    league.standings.clear()
    teams_by_name: Dict[str, Any] = {}
    for _i, tr in team_rows:
        name = (tr.get("team_name") or "").strip()
        if not name:
            continue
        team = Team(team_name=name,
                    city=(tr.get("city") or "").strip() or "Unknown",
                    division=(tr.get("division") or "").strip() or "Imported",
                    conference=(tr.get("conference") or "").strip() or "Imported")
        if (tr.get("league") or "").strip():
            team.league_name = tr["league"].strip()
        league.teams.append(team)
        teams_by_name[name.lower()] = team

    stats = {"players": 0, "free_agents": 0, "skipped": 0,
             "unmatched_team": 0, "defaulted_position": 0,
             "buckets": {"roster": 0, "ahl": 0, "prospects": 0},
             "teams": len(teams_by_name)}
    league.free_agents = []
    for _i, pr in player_rows:
        fn = (pr.get("first_name") or "").strip()
        ln = (pr.get("last_name") or "").strip()
        if not fn or not ln:
            stats["skipped"] += 1
            continue
        pos = _norm_pos(pr.get("position"))
        if pos is None:
            stats["defaulted_position"] += 1
            pos = "C"
        p = Player(first_name=fn, last_name=ln,
                   age=_clamp(_to_int(pr.get("age"), 24), 14, 55),
                   primary_position=PlayerPosition(pos))
        for attr in ATTR_HEADERS:
            raw = (pr.get(attr) or "").strip()
            if raw == "":
                continue
            # CSV ~50 scale -> native 100 scale.
            setattr(p, attr, _clamp(_to_int(raw, 30) * 2, 1, 99))
        if (pr.get("nationality") or "").strip():
            p.nationality = pr["nationality"].strip()
        h = _norm_height(pr.get("height"))
        if h:
            p.height = h
        if (pr.get("weight") or "").strip():
            p.weight = _clamp(_to_int(pr.get("weight"), 190), 120, 320)
        hand = (pr.get("handedness") or "").strip().lower()
        if hand.startswith("l"):
            p.handedness = "Left"
        elif hand.startswith("r"):
            p.handedness = "Right"
        if (pr.get("jersey_number") or "").strip():
            num = _to_int(pr.get("jersey_number"), p.jersey_number)
            if 1 <= num <= 98:
                p.jersey_number = num
        if (pr.get("salary") or "").strip():
            p.contract.salary = _clamp(
                _to_int(pr.get("salary"), 750000), 0, 30_000_000)
        if (pr.get("contract_years") or "").strip():
            p.contract.years_remaining = _clamp(
                _to_int(pr.get("contract_years"), 1), 0, 15)
        if (pr.get("potential") or "").strip():
            grade, numeric = _potential_from_grade20(
                _to_int(pr.get("potential"), 12))
            p.potential = numeric
            p.peak_rating = numeric
            p.potential_grade = grade
            p.true_potential_grade = grade
        bucket = _norm_bucket(pr.get("roster_bucket")) or "roster"
        team_name = (pr.get("team") or "").strip()
        team = teams_by_name.get(team_name.lower()) if team_name else None
        if team is not None and bucket != "free_agent":
            team.add_player(p, bucket, force=True)
            p.team_name = team.team_name
            stats["buckets"][bucket] += 1
        else:
            if team_name and team is None:
                stats["unmatched_team"] += 1
            league.free_agents.append(p)
            p.team_name = "Free Agent"
            stats["free_agents"] += 1
        stats["players"] += 1

    for team in league.teams:
        skaters = sorted(
            (pl for pl in team.roster
             if pl.primary_position != PlayerPosition.GOALIE),
            key=lambda pl: pl.overall_rating(), reverse=True)
        for i, pl in enumerate(skaters):
            if i < 3:
                pl.squad_status = "Star Player"
            elif i < 9:
                pl.squad_status = "Key Player"
            elif i < 15:
                pl.squad_status = "Regular Starter"
    league.initialize_standings()
    return league, stats


def preview_csv(players_path: str, limit: int = 8) -> List[Dict[str, str]]:
    """Return the first ``limit`` player rows for wizard previews."""
    if not players_path or not os.path.isfile(players_path):
        return []
    _h, rows = _read_csv(players_path)
    return [{"name": f"{(r.get('first_name') or '').strip()} "
                     f"{(r.get('last_name') or '').strip()}".strip(),
             "team": (r.get("team") or "").strip() or "Free Agent",
             "pos": _norm_pos(r.get("position")) or "C",
             "age": (r.get("age") or "").strip() or "?"}
            for _i, r in rows[:limit]]


# ------------------------------------------------------------------ export

def export_league_to_csv(league, directory: str,
                         include_free_agents: bool = True) -> Tuple[str, str]:
    """Write a live league to teams.csv/players.csv for editing.

    Exports NHL-league clubs (all clubs if none are tagged NHL) with
    their roster/ahl/prospects buckets, plus the free-agent pool.
    Attributes are halved back to the CSV ~50 scale, so an
    export -> edit -> import round-trip preserves ratings to ±1.
    AHL-shell clubs and the draft pool are not exported (they are
    regenerated by setup); see ROSTER_SOURCE_OPTIONS.md.
    """
    os.makedirs(directory, exist_ok=True)
    teams = list(getattr(league, "teams", []) or [])
    nhl = [t for t in teams
           if str(getattr(t, "league_name", "") or "")
           in ("", "National Hockey League")]
    teams = nhl or teams
    teams_path = os.path.join(directory, "teams.csv")
    players_path = os.path.join(directory, "players.csv")
    with open(teams_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(TEAM_HEADERS)
        for t in teams:
            w.writerow([t.team_name, getattr(t, "city", ""),
                        getattr(t, "division", ""),
                        getattr(t, "conference", ""),
                        getattr(t, "league_name", "") or
                        "National Hockey League"])

    def row(p, team_name, bucket):
        pos = getattr(getattr(p, "primary_position", None), "value", "C")
        contract = getattr(p, "contract", None)
        base = [getattr(p, "first_name", ""), getattr(p, "last_name", ""),
                team_name, pos, getattr(p, "age", ""),
                getattr(p, "nationality", ""), getattr(p, "height", ""),
                getattr(p, "weight", ""), getattr(p, "handedness", ""),
                getattr(p, "jersey_number", ""),
                getattr(contract, "salary", "") if contract else "",
                getattr(contract, "years_remaining", "") if contract else "",
                _grade20_from_player(p), bucket]
        attrs = []
        for attr in ATTR_HEADERS:
            v = getattr(p, attr, None)
            attrs.append("" if v is None else
                         _clamp(int(round(float(v) / 2)), 1, 60))
        return base + attrs

    with open(players_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(PLAYER_HEADERS)
        for t in teams:
            for bucket, attr in (("roster", "roster"), ("ahl", "ahl_roster"),
                                 ("prospects", "prospects")):
                for p in getattr(t, attr, []) or []:
                    w.writerow(row(p, t.team_name, bucket))
        if include_free_agents:
            for p in getattr(league, "free_agents", []) or []:
                w.writerow(row(p, "", "free_agent"))
    return teams_path, players_path


# ------------------------------------------------- playable fictional league

_CITIES = ["Harbour City", "Capital City", "North Bay", "Lakeview",
           "Riverton", "Stonebridge", "Fairhaven", "Kingsport",
           "Elmwood", "Portside", "Highland", "Cedar Falls",
           "Ironbridge", "Westfield", "Easton", "Milltown",
           "Summit City", "Bayshore", "Frostburg", "Granite City",
           "Willow Creek", "Anchor Bay", "Pinehurst", "Copperton",
           "Seabrook", "Ashford", "Birchwood", "Cliffside",
           "Dunmore", "Fox Hollow", "Glenview", "Hollow Creek"]
_NICKNAMES = ["Mariners", "Senators", "Voyageurs", "Lakers", "Rapids",
              "Sentinels", "Admirals", "Royals", "Elks", "Dockers",
              "Highlanders", "Cascades", "Forge", "Pioneers", "Colonials",
              "Millers", "Summits", "Breakers", "Blizzard", "Miners",
              "Willows", "Anchors", "Pines", "Coppers", "Seals", "Ashes",
              "Birches", "Cliffs", "Dunes", "Foxes", "Glens", "Creekers"]
_FIRST = ["Alex", "Ben", "Cole", "Drew", "Evan", "Finn", "Gabe", "Hugo",
          "Ivan", "Jack", "Kyle", "Liam", "Marco", "Noah", "Owen", "Pavel",
          "Quinn", "Ryan", "Seth", "Tomas", "Umar", "Victor", "Wade",
          "Yuri", "Zach", "Adam", "Brett", "Caleb", "Dylan", "Elias",
          "Felix", "Grant", "Henry", "Isaac", "Jonas", "Kasper", "Lucas",
          "Milan", "Nils", "Oscar", "Anders", "Boris", "Cedric", "Dmitri",
          "Emil", "Frans", "Gustav", "Henrik", "Ilya", "Jakub", "Kiril",
          "Leon", "Mateo", "Niklas", "Otto", "Petr", "Rasmus", "Stefan",
          "Teemu", "Urban", "Ville", "Wilmer", "Xander", "Yannick"]
_LAST = ["Ashford", "Barlow", "Callahan", "Delaney", "Ellery", "Frost",
         "Granger", "Holloway", "Ingram", "Jennings", "Kestrel", "Larkin",
         "Merrick", "Northcott", "Osborne", "Prescott", "Quillan", "Rooker",
         "Sterling", "Thacker", "Underwood", "Vance", "Whitlock", "Yardley",
         "Zeller", "Alder", "Brennan", "Corvidae", "Dunlap", "Emberton",
         "Falconer", "Galloway", "Hartwell", "Iversen", "Joliet", "Kovac",
         "Lindqvist", "Marsh", "Novak", "Ostrov", "Alderman", "Bexley",
         "Corrigan", "Dunmore", "Eastwood", "Fenwick", "Grimshaw",
         "Halloway", "Ironwood", "Jessup", "Kesterton", "Lockhart",
         "Millbrook", "Netherby", "Oakenshield", "Pemberton", "Quarles",
         "Ravensworth", "Stonebridge", "Thornbury", "Umberton"]
_NATIONS = (["Canada"] * 42 + ["USA"] * 28 + ["Sweden"] * 9 +
            ["Finland"] * 5 + ["Czechia"] * 5 + ["Russia"] * 5 +
            ["Germany"] * 3 + ["Switzerland"] * 3)


def write_playable_template(directory: str, seed: int = 20261226,
                            team_count: int = 32) -> Tuple[str, str]:
    """Write a full fictional league that can start a career as-is.

    32 invented clubs (4 divisions x 8). Each org: a 23-man roster
    (shape varies -- mostly 13F/8D/2G or 14F/7D/2G, some 3G),
    12 AHL depth players, 5 prospects, plus a 64-man free-agent
    pool. Tiered attributes/salaries inside cap/floor, NHL-shaped
    age curve with a 35+ veteran tail, position-aware handedness,
    contract years weighted toward expiring deals. Deterministic
    for a given seed. This is the safe starter roster: no real
    players, no licensed data — edit names/ratings freely.
    """
    if team_count % 4 or not 4 <= team_count <= 32:
        raise ValueError("team_count must be a multiple of 4, 4-32.")
    rng = random.Random(seed)
    os.makedirs(directory, exist_ok=True)
    divisions = [("Atlantic", "Eastern"), ("Metropolitan", "Eastern"),
                 ("Central", "Western"), ("Pacific", "Western")]
    teams = []
    for i in range(team_count):
        div, conf = divisions[i % 4]
        teams.append([f"{_CITIES[i]} {_NICKNAMES[i]}", _CITIES[i], div,
                      conf, "National Hockey League"])
    combos = [(f, l) for f in _FIRST for l in _LAST]
    rng.shuffle(combos)
    # Attribute base (~50 scale) and salary by depth slot, best first.
    tiers = [(45, 11_000_000), (43, 8_500_000), (42, 7_000_000),
             (41, 5_500_000), (40, 4_500_000), (39, 3_800_000),
             (38, 3_200_000), (37, 2_700_000), (36, 2_300_000),
             (35, 1_900_000), (35, 1_700_000), (34, 1_500_000),
             (34, 1_350_000), (33, 1_200_000), (33, 1_100_000),
             (32, 1_000_000), (32, 950_000), (31, 900_000),
             (31, 875_000), (30, 850_000), (30, 825_000),
             (29, 800_000), (28, 775_000)]
    # Left-shot share by position (NHL-shaped; goalies catch left).
    left_share = {"C": 0.65, "LW": 0.70, "RW": 0.48,
                  "LD": 0.80, "RD": 0.30, "G": 0.88}
    rows, used = [], 0

    def roster_positions():
        counts = {"C": 4, "LW": 4, "RW": 4, "LD": 4, "RD": 4}
        shape = rng.choices(["13F8D2G", "14F7D2G", "12F8D3G", "13F7D3G"],
                            weights=[45, 35, 12, 8])[0]
        goalies = 3 if shape.endswith("3G") else 2
        if "7D" in shape:
            counts[rng.choice(["LD", "RD"])] = 3
        extras = 23 - goalies - sum(counts.values())
        for p in rng.sample(["C", "LW", "RW"], extras) if extras else []:
            counts[p] += 1
        return ([p for p, n in counts.items() for _ in range(n)]
                + ["G"] * goalies)

    def make_row(team_name, pos, base, salary, age, potential, bucket,
                 jersey, years):
        nonlocal used
        first, last = combos[used]
        used += 1
        attrs = []
        for attr in ATTR_HEADERS:
            v = base + rng.randint(-3, 3)
            if pos == "G":
                v = (base + rng.randint(-2, 3) if attr in (
                    "goaltending", "reflexes", "positioning",
                    "rebound_control", "glove_hand", "stick_side",
                    "breakaway_skill", "anticipation", "composure")
                    else rng.randint(18, 30))
            elif attr in ("goaltending", "reflexes", "positioning",
                          "rebound_control", "glove_hand", "stick_side",
                          "breakaway_skill"):
                v = rng.randint(12, 22)
            elif pos in ("LD", "RD") and attr in (
                    "defensive_awareness", "checking", "bodycheck",
                    "pokecheck", "strength"):
                v += 3
            elif pos == "C" and attr == "faceoffs":
                v += 4
            elif pos in ("LW", "RW") and attr in (
                    "shooting", "offensive_awareness", "deking"):
                v += 2
            attrs.append(_clamp(v, 10, 50))
        return [first, last, team_name, pos, age,
                rng.choice(_NATIONS),
                (lambda t: f"{t // 12}'{t % 12}\"")(rng.randint(68, 77)),
                rng.randint(175, 225),
                "Left" if rng.random() < left_share[pos] else "Right",
                jersey, int(salary), years, potential, bucket] + attrs

    for team in teams:
        positions = roster_positions()
        # Club payroll posture: some capped-out, some with room
        # (base curve lands ~$92M; factor keeps every club legal).
        team_factor = rng.uniform(0.88, 1.09)
        slots = list(range(23))
        rng.shuffle(slots)
        jerseys = rng.sample(range(1, 99), 40)
        for j, pos in enumerate(positions):
            base, salary = tiers[slots[j]]
            if slots[j] >= 3:
                base += 1  # bottom-of-roster floor (was sub-60 OVR)
            # Age by slot: stars prime, cheap slots split ELC kids /
            # veteran depth (the 35+ tail lives at the bottom).
            if slots[j] < 3:
                age = rng.choices(range(23, 34),
                                  weights=[3,6,10,12,12,11,10,8,5,3,2])[0]
            elif slots[j] < 12:
                age = rng.choices(range(21, 37),
                                  weights=[2,4,7,10,12,13,13,11,9,7,5,3,2,1,1,1])[0]
            elif rng.random() < 0.55:
                age = rng.choices(range(19, 27),
                                  weights=[1,4,8,10,9,7,5,3])[0]
            else:
                age = rng.choices(range(26, 40),
                                  weights=[4,7,10,12,12,11,10,8,6,4,3,2,1,1])[0]
            potential = _clamp(20 - slots[j] // 2 + rng.randint(-2, 2)
                               + (3 if age <= 22 else 0), 6, 20)
            rows.append(make_row(
                team[0], pos, base,
                salary * 1.45 * team_factor * rng.uniform(0.9, 1.1), age, potential,
                "roster", jerseys[j],
                rng.choices([1, 2, 3, 4, 5, 6, 7],
                            weights=[26, 22, 19, 14, 10, 6, 3])[0]))
        # AHL depth: callup-ready regulars, short two-way money.
        ahl_pos = (["C"] * 3 + ["LW"] * 2 + ["RW"] * 2 + ["LD"] * 2
                   + ["RD"] * 2 + ["G"])
        rng.shuffle(ahl_pos)
        for k, pos in enumerate(ahl_pos):
            age = rng.choices(range(20, 34),
                              weights=[8,14,16,15,12,10,8,6,5,3,2,1,1,1])[0]
            rows.append(make_row(
                team[0], pos, rng.randint(26, 32),
                rng.randint(775_000, 1_100_000), age,
                _clamp(rng.randint(8, 14) + (2 if age <= 22 else 0), 6, 17),
                "ahl", jerseys[23 + k], rng.choices([1, 2], weights=[65, 35])[0]))
        # Prospects: young, raw, ELC-term.
        prosp_pos = rng.sample(["C", "LW", "RW", "LD", "RD", "G"], 5)
        for k, pos in enumerate(prosp_pos):
            age = rng.choices(range(18, 23), weights=[6, 10, 10, 7, 4])[0]
            rows.append(make_row(
                team[0], pos, rng.randint(21, 29), 875_000, age,
                rng.randint(11, 18), "prospects", jerseys[35 + k],
                rng.choices([2, 3], weights=[35, 65])[0]))
    # Free-agent pool: unsigned depth for day-one shopping.
    for k in range(64):
        pos = rng.choices(["C", "LW", "RW", "LD", "RD", "G"],
                          weights=[22, 19, 19, 16, 16, 8])[0]
        age = rng.choices(range(22, 38),
                          weights=[4,7,10,13,14,14,13,11,9,7,5,3,2,1,1,1])[0]
        rows.append(make_row("", pos, rng.randint(27, 34),
                             rng.randint(800_000, 2_200_000), age,
                             rng.randint(7, 13), "free_agent",
                             rng.randint(1, 98), 1))
    teams_path = os.path.join(directory, "teams.csv")
    players_path = os.path.join(directory, "players.csv")
    with open(teams_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(TEAM_HEADERS)
        w.writerows(teams)
    with open(players_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(PLAYER_HEADERS)
        w.writerows(rows)
    return teams_path, players_path


# ------------------------------------------------------------ start career

def attach_imported_league(game, league, team_name):
    """Start a career on an imported league, rolling back on failure.

    Snapshots the game manager's (and wrapper's) full attribute dict
    before setup_new_game mutates it — restoring only league/user_team
    left database_manager/media/schedule state from the failed import
    behind. On failure the running career is restored untouched and
    the exception re-raised.
    """
    gm = getattr(game, "game_manager", None) or game
    snapshot = [(obj, dict(vars(obj))) for obj in
                ({id(gm): gm, id(game): game}.values())
                if hasattr(obj, "__dict__")]
    try:
        gm.league = league
        if game is not gm:
            game.league = league
        gm.league_history = None
        gm.set_user_team(team_name)
        if getattr(gm, "user_team", None) is None:
            raise ValueError(f"team “{team_name}” not found after import")
        gm.setup_new_game()
    except Exception:
        for obj, saved in snapshot:
            vars(obj).clear()
            vars(obj).update(saved)
        raise
    return gm.user_team
