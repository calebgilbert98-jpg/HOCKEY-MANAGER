# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Universe Packs (Item 3): clean-room fictional league packs.

A pack is a directory, a ``.pdpack``/``.zip`` archive, or a single
``.json`` bundle holding six sections:

    manifest.json  identity: name, league, author, fictional attestation
    teams.json     clubs (city, division/conference, colours, arena)
    players.json   rosters + free-agent / draft-prospect pools
    rules.json     games/team, salary cap+floor, playoffs, scoring rate
    era.json       start year + era flavour
    records.json   fictional history (champions, record holders)

Clean-room rule: every pack must attest ``manifest.fictional == true``
-- packs ship invented clubs and players only, never real rosters.
The validator enforces the attestation; the wizard only generates
fictional universes.

Engine note: the simulation's tier-1 league slot is keyed on
``Team.league_name == "National Hockey League"`` in ~two dozen places
(schedule builder, camp, captaincy, database attach). A pack league
occupies that slot, so built teams keep the engine key while the
pack's own league name lives on ``league.universe_pack`` /
``team.universe_league_name`` and is what the UI shows. Nothing about
the fictional clubs themselves is borrowed from the real league.

Public API:
    validate_pack(pack)            -> report dict (ok/errors/warnings/stats)
    load_pack(path) / export_pack(pack, path)
    create_fictional_pack(...)     -> pack dict (deterministic per seed)
    load_sample_pack()             -> the shipped fictional sample
    build_league(pack)             -> game_classes.League, ready to play
    test_sim_pack(pack)            -> gate report (real lightweight sims)
    apply_pack_to_game(game, pack, user_team_name, gm_name)
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import random
import re
import zipfile
from datetime import date

FORMAT = "puck-dynasty-universe-pack"
FORMAT_VERSION = 1
SECTIONS = ("manifest", "teams", "players", "rules", "era", "records")
MAX_PACK_BYTES = 32 * 1024 * 1024
POSITIONS = ("C", "LW", "RW", "LD", "RD", "G")
FORWARDS = ("C", "LW", "RW")
DEFENSE = ("LD", "RD")
POOLS = ("roster", "prospect", "free_agent", "draft_prospect")
ENGINE_LEAGUE_KEY = "National Hockey League"

# Player attributes the pack format may override (1-100 engine scale).
ATTRIBUTE_KEYS = (
    "skating", "speed", "acceleration", "agility", "balance", "strength",
    "endurance", "stamina", "durability", "shooting", "shooting_accuracy",
    "shooting_power", "wristshot", "slapshot", "one_timer", "backhand",
    "passing", "passing_accuracy", "passing_creativity", "vision",
    "deking", "stickhandling", "puck_protection", "offensive_awareness",
    "defensive_awareness", "off_the_puck", "deflections", "screen_shots",
    "forechecking", "checking", "bodycheck", "pokecheck", "shot_blocking",
    "faceoffs", "faceoff_wins", "hockey_iq", "anticipation",
    "decision_making", "composure", "creativity", "flair", "determination",
    "teamwork", "leadership", "discipline", "consistency", "work_ethic",
    "coachability", "adaptability", "aggressiveness", "focus", "confidence",
    "goaltending", "reflexes", "positioning", "rebound_control",
    "puck_handling", "glove_hand", "stick_side", "breakaway_skill",
)

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


class PackError(ValueError):
    """Raised when a pack cannot be loaded / exported / applied."""


def slugify(text):
    return _SLUG_RE.sub("-", str(text or "").strip().lower()).strip("-")


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v):
    return (isinstance(v, (int, float)) and not isinstance(v, bool))


def _plain_id(value):
    """An id as written, or its text when a pack holds a list or an object
    there (which cannot be looked up and is reported as an error)."""
    return value if isinstance(value, (str, int)) or value is None \
        else repr(value)


def validate_pack(pack):
    """Validate a pack dict. Returns a report; never raises on bad data.

    Errors block loading into a new game; warnings (e.g. a club under
    the salary floor) are surfaced but playable.
    """
    errors, warnings = [], []
    stats = {"teams": 0, "players": 0, "roster_players": 0,
             "free_agents": 0, "draft_prospects": 0, "records": 0}
    if not isinstance(pack, dict):
        return {"ok": False, "errors": ["pack is not an object"],
                "warnings": [], "stats": stats}
    for section in SECTIONS:
        if section not in pack:
            errors.append(f"missing section: {section}.json")
    manifest = pack.get("manifest") or {}
    teams = pack.get("teams") or []
    players = pack.get("players") or []
    rules = pack.get("rules") or {}
    era = pack.get("era") or {}
    records = pack.get("records") or []

    # --- manifest -----------------------------------------------------
    if not isinstance(manifest, dict):
        errors.append("manifest must be an object")
        manifest = {}
    if manifest.get("format") != FORMAT:
        errors.append(f"manifest.format must be {FORMAT!r}")
    if manifest.get("format_version") != FORMAT_VERSION:
        errors.append(
            f"unsupported format_version {manifest.get('format_version')!r} "
            f"(this build reads {FORMAT_VERSION})")
    for key in ("id", "name", "league_name"):
        if not str(manifest.get(key) or "").strip():
            errors.append(f"manifest.{key} is required")
    if manifest.get("id") and slugify(manifest["id"]) != manifest["id"]:
        errors.append("manifest.id must be a lowercase slug (a-z, 0-9, -)")
    if manifest.get("fictional") is not True:
        errors.append(
            "manifest.fictional must be true: universe packs are "
            "clean-room fictional leagues only")

    # --- rules ----------------------------------------------------------
    if not isinstance(rules, dict):
        errors.append("rules must be an object")
        rules = {}
    cap = rules.get("salary_cap")
    floor = rules.get("salary_floor", 0)
    games = rules.get("games_per_team")
    if not _is_int(cap) or cap <= 0:
        errors.append("rules.salary_cap must be a positive integer")
        cap = 0
    if not _is_num(floor) or floor < 0 or (cap and floor > cap):
        errors.append("rules.salary_floor must be between 0 and the cap")
        floor = 0
    if not _is_int(games) or not (10 <= games <= 84):
        errors.append("rules.games_per_team must be an integer in 10..84")
        games = 0
    scoring = rules.get("scoring_rate", 1.0)
    if not _is_num(scoring) or not (0.7 <= float(scoring) <= 1.4):
        errors.append("rules.scoring_rate must be in 0.70..1.40")
    if rules.get("playoff_format", "divisional") not in (
            "divisional", "conference"):
        errors.append("rules.playoff_format must be divisional|conference")
    roster_limit = rules.get("roster_limit", 23)
    if not _is_int(roster_limit) or not (20 <= roster_limit <= 30):
        errors.append("rules.roster_limit must be an integer in 20..30")
        roster_limit = 23

    # --- era ------------------------------------------------------------
    if not isinstance(era, dict):
        errors.append("era must be an object")
        era = {}
    start_year = era.get("start_year")
    if not _is_int(start_year) or not (1900 <= start_year <= 2200):
        errors.append("era.start_year must be an integer in 1900..2200")

    # --- teams ----------------------------------------------------------
    if not isinstance(teams, list):
        errors.append("teams must be a list")
        teams = []
    stats["teams"] = len(teams)
    if not (4 <= len(teams) <= 40):
        errors.append(f"pack needs 4..40 teams, has {len(teams)}")
    if games and len(teams) >= 4:
        n = len(teams)
        if games < n - 1:
            errors.append(
                f"rules.games_per_team {games} cannot cover playing all "
                f"{n - 1} opponents")
        if (n * games) % 2:
            errors.append(
                f"{n} teams x {games} games is an odd team-games total; "
                "the slate is impossible")
        if games > 6 * (n - 1):
            errors.append(
                f"rules.games_per_team {games} averages over 6 meetings "
                "with every opponent")
    playoff_teams = rules.get("playoff_teams")
    if playoff_teams is not None and (
            not _is_int(playoff_teams)
            or not (2 <= playoff_teams <= max(2, len(teams)))
            or playoff_teams & (playoff_teams - 1)):
        # The bracket is a seeded power-of-two tournament; a field
        # like 12 previously validated, then deadlocked in April
        # because the bracket hard-coded 16. Reject it at the door.
        errors.append(
            "rules.playoff_teams must be a power of two "
            "(2, 4, 8, 16, 32) no larger than the team count")
        playoff_teams = None
    _confs = []
    for t in teams:
        if isinstance(t, dict):
            c = str(t.get("conference") or "").strip()
            if c and c not in _confs:
                _confs.append(c)
    if len(_confs) > 2:
        errors.append(
            "pack needs at most two conferences (the bracket seeds "
            "one field per conference)")
    elif playoff_teams and len(_confs) == 2:
        _quota = playoff_teams // 2
        for c in _confs:
            _n = sum(1 for t in teams if isinstance(t, dict)
                     and str(t.get("conference") or "").strip() == c)
            if _n < _quota:
                errors.append(
                    f"conference {c!r} has {_n} teams but the "
                    f"playoff field needs {_quota} per conference")
    team_ids, team_names, abbrs = set(), set(), set()
    for i, t in enumerate(teams):
        where = f"teams[{i}]"
        if not isinstance(t, dict):
            errors.append(f"{where} must be an object")
            continue
        for key in ("id", "name", "city", "division", "conference"):
            if not str(t.get(key) or "").strip():
                errors.append(f"{where}.{key} is required")
        tid = t.get("id")
        if not isinstance(tid, (str, int)):
            errors.append(f"{where}.id must be text")
            continue
        if tid in team_ids:
            errors.append(f"duplicate team id {tid!r}")
        team_ids.add(tid)
        name = str(t.get("name") or "")
        if name.lower() in team_names:
            errors.append(f"duplicate team name {name!r}")
        team_names.add(name.lower())
        abbr = str(t.get("abbr") or "").upper()
        if abbr:
            if not (2 <= len(abbr) <= 4) or not abbr.isalnum():
                errors.append(f"{where}.abbr must be 2-4 letters/digits")
            if abbr in abbrs:
                errors.append(f"duplicate team abbr {abbr!r}")
            abbrs.add(abbr)
        for key in ("primary_color", "secondary_color"):
            if t.get(key) and not _HEX_RE.match(str(t[key])):
                errors.append(f"{where}.{key} must be #RRGGBB")

    # --- players --------------------------------------------------------
    if not isinstance(players, list):
        errors.append("players must be a list")
        players = []
    stats["players"] = len(players)
    player_ids = set()
    by_team = {tid: [] for tid in team_ids}
    for i, p in enumerate(players):
        where = f"players[{i}]"
        if not isinstance(p, dict):
            errors.append(f"{where} must be an object")
            continue
        pid = p.get("id")
        if pid is not None and not isinstance(pid, (str, int)):
            errors.append(f"{where}.id must be text")
            continue
        if not str(pid or "").strip():
            errors.append(f"{where}.id is required")
        elif pid in player_ids:
            errors.append(f"duplicate player id {pid!r}")
        player_ids.add(pid)
        if not str(p.get("first_name") or "").strip() or \
                not str(p.get("last_name") or "").strip():
            errors.append(f"{where} needs first_name and last_name")
        pos = p.get("position")
        if pos not in POSITIONS:
            errors.append(f"{where}.position must be one of {POSITIONS}")
        age = p.get("age")
        if not _is_int(age) or not (15 <= age <= 50):
            errors.append(f"{where}.age must be an integer in 15..50")
        rating = p.get("rating")
        if not _is_num(rating) or not (40 <= float(rating) <= 99):
            errors.append(f"{where}.rating must be in 40..99")
        potential = p.get("potential", rating)
        if not _is_num(potential) or not (40 <= float(potential) <= 99):
            errors.append(f"{where}.potential must be in 40..99")
        elif _is_num(rating) and float(potential) < float(rating) - 15:
            warnings.append(
                f"{where} potential {potential} is far below rating "
                f"{rating}")
        salary = p.get("salary", 0)
        if not _is_num(salary) or salary < 0 or (cap and salary > cap):
            errors.append(f"{where}.salary must be in 0..salary_cap")
        years = p.get("contract_years", 1)
        if not _is_int(years) or not (0 <= years <= 8):
            errors.append(f"{where}.contract_years must be in 0..8")
        pool = p.get("pool", "roster")
        if pool not in POOLS:
            errors.append(f"{where}.pool must be one of {POOLS}")
            pool = "roster"
        tid = _plain_id(p.get("team_id"))
        if pool in ("roster", "prospect"):
            if tid not in team_ids:
                errors.append(
                    f"{where}.team_id {tid!r} is not a pack team")
            elif pool == "roster":
                by_team[tid].append(p)
        elif tid:
            warnings.append(
                f"{where} is in pool {pool} but names team_id {tid!r}; "
                "the team_id is ignored")
        attrs = p.get("attributes") or {}
        if not isinstance(attrs, dict):
            errors.append(f"{where}.attributes must be an object")
        else:
            for k, v in attrs.items():
                if k not in ATTRIBUTE_KEYS:
                    errors.append(f"{where}.attributes.{k} is not a "
                                  "known attribute")
                elif not _is_num(v) or not (1 <= float(v) <= 100):
                    errors.append(
                        f"{where}.attributes.{k} must be in 1..100")
        if pool == "free_agent":
            stats["free_agents"] += 1
        elif pool == "draft_prospect":
            stats["draft_prospects"] += 1
    stats["roster_players"] = sum(len(v) for v in by_team.values())

    payrolls = {}
    for t in teams:
        if not isinstance(t, dict):
            continue
        roster = by_team.get(_plain_id(t.get("id")), [])
        label = t.get("name") or t.get("id")
        counts = {pos: sum(1 for p in roster if p.get("position") == pos)
                  for pos in POSITIONS}
        forwards = sum(counts[p] for p in FORWARDS)
        defense = sum(counts[p] for p in DEFENSE)
        if not (20 <= len(roster) <= roster_limit):
            errors.append(
                f"{label}: roster has {len(roster)} players; needs "
                f"20..{roster_limit} to dress a team")
        if forwards < 12:
            errors.append(f"{label}: only {forwards} forwards (need 12+)")
        if defense < 6:
            errors.append(f"{label}: only {defense} defensemen (need 6+)")
        if counts["G"] < 2:
            errors.append(f"{label}: only {counts['G']} goalies (need 2+)")
        payroll = sum(float(p.get("salary") or 0) for p in roster)
        payrolls[_plain_id(t.get("id"))] = payroll
        if cap and payroll > cap:
            errors.append(
                f"{label}: payroll ${payroll:,.0f} exceeds the "
                f"${cap:,} cap on day one")
        elif floor and payroll < floor:
            warnings.append(
                f"{label}: payroll ${payroll:,.0f} is under the "
                f"${floor:,} floor")
    if payrolls:
        stats["payroll_min"] = int(min(payrolls.values()))
        stats["payroll_max"] = int(max(payrolls.values()))
    ratings = [float(p["rating"]) for p in players
               if isinstance(p, dict) and _is_num(p.get("rating"))]
    if ratings:
        stats["rating_min"] = min(ratings)
        stats["rating_max"] = max(ratings)
        stats["rating_mean"] = round(sum(ratings) / len(ratings), 1)

    # --- records ----------------------------------------------------------
    if not isinstance(records, list):
        errors.append("records must be a list")
        records = []
    stats["records"] = len(records)
    for i, r in enumerate(records):
        where = f"records[{i}]"
        if not isinstance(r, dict):
            errors.append(f"{where} must be an object")
            continue
        for key in ("category", "holder"):
            if not str(r.get(key) or "").strip():
                errors.append(f"{where}.{key} is required")
        if r.get("team_id") and _plain_id(r["team_id"]) not in team_ids:
            errors.append(
                f"{where}.team_id {r['team_id']!r} is not a pack team")
        season = r.get("season")
        if season is not None and (not _is_int(season)
                                   or not (1900 <= season <= 2200)):
            errors.append(f"{where}.season must be a year in 1900..2200")

    return {"ok": not errors, "errors": errors, "warnings": warnings,
            "stats": stats}


# ---------------------------------------------------------------------------
# Import / export
# ---------------------------------------------------------------------------

def _read_section_bytes(raw, name):
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise PackError(f"{name}.json is not valid JSON: {exc}") from exc


def load_pack(path):
    """Load a pack from a directory, .pdpack/.zip, or .json bundle."""
    path = os.fspath(path)
    if os.path.isdir(path):
        pack = {}
        for section in SECTIONS:
            fpath = os.path.join(path, section + ".json")
            if not os.path.isfile(fpath):
                raise PackError(f"pack directory is missing {section}.json")
            if os.path.getsize(fpath) > MAX_PACK_BYTES:
                raise PackError(f"{section}.json is too large")
            with open(fpath, "rb") as fh:
                pack[section] = _read_section_bytes(fh.read(), section)
        return pack
    if not os.path.isfile(path):
        raise PackError(f"no such pack: {path}")
    if os.path.getsize(path) > MAX_PACK_BYTES:
        raise PackError("pack file is too large")
    if zipfile.is_zipfile(path):
        pack = {}
        with zipfile.ZipFile(path) as zf:
            names = {}
            for info in zf.infolist():
                base = os.path.basename(info.filename)
                if info.is_dir():
                    continue
                if info.file_size > MAX_PACK_BYTES:
                    raise PackError(f"{info.filename} is too large")
                # Only the six known sections are read; anything else in
                # the archive is ignored, never extracted to disk.
                if base.endswith(".json") and \
                        base[:-5] in SECTIONS and base not in names:
                    names[base] = info.filename
            for section in SECTIONS:
                member = names.get(section + ".json")
                if member is None:
                    raise PackError(
                        f"pack archive is missing {section}.json")
                pack[section] = _read_section_bytes(
                    zf.read(member), section)
        return pack
    with open(path, "rb") as fh:
        bundle = _read_section_bytes(fh.read(), os.path.basename(path))
    if not isinstance(bundle, dict) or \
            not any(s in bundle for s in SECTIONS):
        raise PackError(
            "not a universe pack (expected a directory, .pdpack/.zip "
            "with the six section files, or a .json bundle)")
    return bundle


def export_pack(pack, path):
    """Write ``pack`` to ``path`` (.pdpack/.zip archive, .json bundle,
    or a directory). Validates first; returns the path written."""
    report = validate_pack(pack)
    if not report["ok"]:
        raise PackError("refusing to export an invalid pack: "
                        + "; ".join(report["errors"][:5]))
    path = os.fspath(path)
    lower = path.lower()
    if lower.endswith((".pdpack", ".zip")):
        parent = os.path.dirname(os.path.abspath(path))
        os.makedirs(parent, exist_ok=True)
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            for section in SECTIONS:
                zf.writestr(section + ".json",
                            json.dumps(pack[section], indent=2,
                                       ensure_ascii=False) + "\n")
    elif lower.endswith(".json"):
        parent = os.path.dirname(os.path.abspath(path))
        os.makedirs(parent, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({s: pack[s] for s in SECTIONS}, fh, indent=2,
                      ensure_ascii=False)
            fh.write("\n")
    else:
        os.makedirs(path, exist_ok=True)
        for section in SECTIONS:
            with open(os.path.join(path, section + ".json"), "w",
                      encoding="utf-8") as fh:
                json.dump(pack[section], fh, indent=2, ensure_ascii=False)
                fh.write("\n")
    return path


def sample_pack_path():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "universe_pack_samples", "northern_lights_league")


def load_sample_pack():
    return load_pack(sample_pack_path())


# ---------------------------------------------------------------------------
# Fictional pack generation (wizard + sample). Invented names only.
# ---------------------------------------------------------------------------

_FIRST = [
    "Alden", "Bram", "Callum", "Dario", "Emil", "Fenwick", "Goran",
    "Hollis", "Iker", "Joren", "Kaspar", "Leif", "Marek", "Nils",
    "Orin", "Petr", "Quillan", "Rurik", "Soren", "Tomasz", "Ulfric",
    "Vasko", "Wendell", "Yannick", "Zoltan", "Ambrose", "Benedikt",
    "Caspian", "Dmitri", "Eero", "Florian", "Gideon", "Henrik", "Ivo",
    "Jaspar", "Kestrel", "Lorcan", "Milosh", "Nikolai", "Ondrej",
    "Prescott", "Radek", "Stellan", "Thaddeus", "Urban", "Viktor",
    "Willem", "Xander", "Yorick", "Zdenek", "Alistair", "Bogdan",
    "Cedric", "Dragan", "Edmund", "Fedor", "Grigori", "Havel", "Ilya",
    "Jerome", "Karel", "Ludvik", "Miroslav", "Nestor", "Otakar",
    "Pavel", "Quentin", "Radoslav", "Silas", "Tobias", "Vaclav",
]
_LAST = [
    "Ashworth", "Bracken", "Coldwater", "Dunmore", "Emberly", "Frostgate",
    "Grimsbane", "Halloway", "Ironwood", "Juniper", "Kestrelwood",
    "Larkspur", "Marrowgate", "Nightvale", "Oakenholt", "Pinehurst",
    "Quarryman", "Ravensworth", "Stonebridge", "Thornbury", "Umberton",
    "Valebridge", "Winterbourne", "Yarrowfield", "Zephyrine", "Aldergrove",
    "Birchmont", "Copperfield", "Duskhaven", "Eldermere", "Fenwick",
    "Galeforce", "Harborlight", "Inglewood", "Jasperfield", "Kettleburn",
    "Longshoreman", "Mistral", "Northgate", "Ospreyfield", "Portside",
    "Quillfeather", "Ridgeback", "Saltmarsh", "Tidewater", "Underhill",
    "Vantage", "Westbrook", "Yellowpine", "Zincwharf", "Anchorfield",
    "Breakwater", "Cinderpeak", "Driftwood", "Eastvale", "Fathomdeep",
    "Glacierfield", "Hollowbrook", "Icefall", "Jetstream", "Kelpforest",
    "Lighthouse", "Moonharbor", "Netminder", "Offshore", "Pelicanbay",
]
_CITIES = [
    ("Port Sable", "Voyagers"), ("Kestrel Bay", "Harriers"),
    ("Ironhaven", "Foundry"), ("Marrowgate", "Miners"),
    ("Lake Verano", "Loons"), ("Cinder Peak", "Embers"),
    ("Fort Alder", "Sentinels"), ("Saltmarsh", "Oystercatchers"),
    ("North Quarry", "Blasters"), ("Ember Falls", "Foxes"),
    ("Gale Harbor", "Breakers"), ("Pinecrest", "Wolves"),
    ("Duskhaven", "Lanterns"), ("Ridgeback City", "Mustangs"),
    ("Tidewater", "Captains"), ("Frostgate", "Wardens"),
    ("Umberton", "Badgers"), ("Zephyr Flats", "Cyclones"),
    ("Halloway", "Owls"), ("Stonebridge", "Archers"),
    ("Copperline", "Rails"), ("Mistral Point", "Kites"),
    ("Yarrowfield", "Harvesters"), ("Glacier Bay", "Mammoths"),
    ("Kelpforest", "Otters"), ("Moonharbor", "Tides"),
    ("Jetstream", "Falcons"), ("Westbrook", "Beavers"),
    ("Anchorfield", "Admirals"), ("Breakwater", "Sharks"),
    ("Eastvale", "Comets"), ("Icefall", "Yaks"),
]
_COLORS = [
    ("#12355B", "#F2C14E"), ("#5B1F1F", "#E8DCC8"), ("#14532D", "#A7F3D0"),
    ("#3B2F63", "#C4B5FD"), ("#7C2D12", "#FDBA74"), ("#0F4C5C", "#9BF6FF"),
    ("#831843", "#FBCFE8"), ("#1F2937", "#F59E0B"), ("#065F46", "#FDE68A"),
    ("#7F1D1D", "#FCA5A5"), ("#1E3A8A", "#BFDBFE"), ("#713F12", "#FDE68A"),
]
_ROSTER_SHAPE = (["C"] * 4 + ["LW"] * 5 + ["RW"] * 5
                 + ["LD"] * 4 + ["RD"] * 3 + ["G"] * 2)  # 23


def _rating_curve(rng, slot):
    """slot 0 = best player on the club. Star-to-depth falloff.
    Calibrated so a 12-club league has a couple of ~90 stars, not a
    94 on every other roster (cycle-1 film review)."""
    base = 87.2 - slot * 0.82
    return max(58, min(92, round(rng.gauss(base, 2.2))))


def _salary_for(rating, cap):
    # Convex curve: stars cost real money, depth is cheap. Scaled per
    # club afterwards so payroll lands under the cap by construction.
    frac = 0.004 + max(0.0, (rating - 58) / 36.0) ** 2.6 * 0.16
    return cap * frac


def create_fictional_pack(name="Northern Lights League",
                          league_name=None, team_count=12,
                          games_per_team=44, salary_cap=60_000_000,
                          start_year=2031, seed=7, author="Puck Dynasty",
                          era_name="The Lantern Era",
                          scoring_rate=1.0):
    """Generate a complete fictional pack, deterministic per seed."""
    if not (4 <= int(team_count) <= len(_CITIES)):
        raise PackError(f"team_count must be 4..{len(_CITIES)}")
    team_count = int(team_count)
    league_name = league_name or name
    rng = random.Random(f"universe-pack:{seed}:{slugify(name)}")
    cities = list(_CITIES)
    rng.shuffle(cities)
    cities = cities[:team_count]
    # Two conferences, two divisions each (divisions split by index so
    # any even/odd count stays playable).
    half = (team_count + 1) // 2
    teams, players = [], []
    used_names = set()

    def fresh_name(avoid_surnames=()):
        # avoid_surnames: no three Junipers on one roster (film review).
        for _ in range(200):
            full = (rng.choice(_FIRST), rng.choice(_LAST))
            if full not in used_names and full[1] not in avoid_surnames:
                used_names.add(full)
                return full
        full = (rng.choice(_FIRST), rng.choice(_LAST) + "son")
        used_names.add(full)
        return full

    pid = 0
    for idx, (city, nick) in enumerate(cities):
        conf = "Aurora" if idx < half else "Boreal"
        within = idx if idx < half else idx - half
        div = ("North" if within % 2 == 0 else "South") + f" {conf}"
        abbr = "".join(w[0] for w in (city + " " + nick).split())[:3].upper()
        while any(t["abbr"] == abbr for t in teams):
            abbr = (abbr[:2] + chr(65 + rng.randrange(26)))
        primary, secondary = _COLORS[idx % len(_COLORS)]
        tid = slugify(f"{city} {nick}")
        teams.append({
            "id": tid, "name": f"{city} {nick}", "city": city,
            "abbr": abbr, "division": div, "conference": conf,
            "arena": f"{nick} Arena", "primary_color": primary,
            "secondary_color": secondary,
            "founded": start_year - rng.randrange(8, 60),
        })
        # Club strength varies so the standings have a shape.
        club_shift = rng.gauss(0, 1.6)
        roster = []
        shape = list(_ROSTER_SHAPE)
        # Best slots to centres / top D / starter goalie first.
        order = sorted(range(len(shape)),
                       key=lambda i: {"C": 0, "LD": 1, "RD": 1, "G": 2,
                                      "LW": 3, "RW": 3}[shape[i]])
        ratings = {}
        for slot, i in enumerate(order):
            ratings[i] = max(55, min(92, round(
                _rating_curve(rng, slot) + club_shift)))
        raw = [_salary_for(ratings[i], salary_cap) for i in range(len(shape))]
        target = salary_cap * rng.uniform(0.80, 0.93)
        scale = target / max(1.0, sum(raw))
        club_surnames = set()
        for i, pos in enumerate(shape):
            pid += 1
            first, last = fresh_name(avoid_surnames=club_surnames)
            club_surnames.add(last)
            rating = ratings[i]
            age = int(max(19, min(38, rng.gauss(27 - (rating - 72) * 0.12, 3.6))))
            potential = max(rating, min(97, rating + (
                rng.randrange(0, 9) if age <= 24 else rng.randrange(0, 3))))
            roster.append({
                "id": f"p{pid:04d}", "first_name": first, "last_name": last,
                "position": pos, "age": age, "rating": rating,
                "potential": potential,
                "salary": int(round(raw[i] * scale / 5000.0) * 5000),
                "contract_years": rng.randrange(1, 7),
                "team_id": tid, "pool": "roster",
                "nationality": rng.choice(
                    ["Canada", "USA", "Sweden", "Finland", "Czechia",
                     "Germany", "Switzerland", "Slovakia"]),
            })
        players.extend(roster)

    # Free-agent pool + draft class so day-one moves exist.
    for pool, count, age_lo, age_hi, r_lo, r_hi in (
            ("free_agent", 40, 22, 35, 62, 80),
            ("draft_prospect", 60, 17, 19, 55, 74)):
        for _ in range(count):
            pid += 1
            first, last = fresh_name()
            rating = rng.randrange(r_lo, r_hi + 1)
            players.append({
                "id": f"p{pid:04d}", "first_name": first, "last_name": last,
                "position": rng.choice(POSITIONS),
                "age": rng.randrange(age_lo, age_hi + 1),
                "rating": rating,
                "potential": min(97, rating + rng.randrange(2, 16)),
                "salary": 0 if pool == "draft_prospect" else int(
                    _salary_for(rating, salary_cap) * 0.8),
                "contract_years": 0 if pool == "draft_prospect" else 1,
                "team_id": None, "pool": pool,
            })

    records = []
    for back in range(1, 6):
        champ = rng.choice(teams)
        records.append({
            "category": "League champion", "holder": champ["name"],
            "team_id": champ["id"], "season": start_year - back,
            "value": f"{start_year - back} champions",
        })
    best = max((p for p in players if p["pool"] == "roster"),
               key=lambda p: p["rating"])
    records.append({
        "category": "Single-season points (fictional history)",
        "holder": f"{best['first_name']} {best['last_name']}",
        "team_id": best["team_id"], "season": start_year - 2,
        "value": 118,
    })

    pack = {
        "manifest": {
            "format": FORMAT, "format_version": FORMAT_VERSION,
            "id": slugify(name), "name": name, "league_name": league_name,
            "author": author, "fictional": True,
            "description": ("A clean-room fictional universe: invented "
                            "clubs, invented players, invented history."),
            "version": "1.0.0",
        },
        "teams": teams,
        "players": players,
        "rules": {
            "games_per_team": int(games_per_team),
            "salary_cap": int(salary_cap),
            "salary_floor": int(salary_cap * 0.62),
            # Largest power of two that fits: 6/10/14-club universes
            # generated playoff_teams=6 and failed their own
            # validation, so Generate dead-ended in the wizard.
            "playoff_teams": max(
                2, 1 << (min(team_count, 16).bit_length() - 1)),
            "playoff_format": "divisional",
            "scoring_rate": float(scoring_rate),
            "roster_limit": 23,
            "draft_rounds": 7,
        },
        "era": {
            "name": era_name, "start_year": int(start_year),
            "description": ("A self-contained hockey universe with its "
                            "own clubs, cap and history."),
        },
        "records": records,
    }
    report = validate_pack(pack)
    if not report["ok"]:  # generator bug, not user error: fail loud
        raise PackError("generated pack failed validation: "
                        + "; ".join(report["errors"][:5]))
    return pack


# ---------------------------------------------------------------------------
# Building a playable league
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Prospect leagues for a fictional universe (Chris, 2026-12-31): the
# normal game keeps the real junior/college/European names; a fictional
# universe gets invented ones, the same way it gets invented clubs.
# ---------------------------------------------------------------------------

_PLACE_HEAD = (
    "Alder", "Amber", "Ash", "Birch", "Black", "Bram", "Brine", "Bright",
    "Cedar", "Cinder", "Clay", "Cold", "Copper", "Crow", "Dusk", "Elder",
    "Ember", "Fern", "Flint", "Fox", "Frost", "Gale", "Glass", "Granite",
    "Hawk", "Hazel", "Hollow", "Iron", "Ivory", "Kestrel", "Lark", "Loon",
    "Maple", "Marrow", "Mist", "Moon", "Moss", "Night", "North", "Oaken",
    "Osprey", "Pine", "Quarry", "Raven", "Ridge", "Rime", "Sable", "Salt",
    "Silver", "Slate", "Snow", "Stone", "Storm", "Thorn", "Tide", "Umber",
    "Vale", "Willow", "Winter", "Wolf")
_PLACE_TAIL = (
    "barrow", "brook", "burn", "cairn", "cliff", "cove", "crest", "dale",
    "fell", "ford", "gate", "glen", "harrow", "haven", "holt", "hurst",
    "mere", "moor", "ness", "reach", "shore", "stead", "vik", "wick")
_NICKNAMES = (
    "Anvils", "Auroras", "Avalons", "Badgers", "Beacons", "Bobcats",
    "Boulders", "Breakers", "Cannons", "Caribou", "Cobras", "Corsairs",
    "Drifters", "Dynamos", "Emberwings", "Falconers", "Ferrymen",
    "Firebrands", "Foxes", "Frostbite", "Goshawks", "Griffons",
    "Harriers", "Herons", "Highlanders", "Hounds", "Icebreakers",
    "Ironmen", "Kestrels", "Kodiaks", "Lamplighters", "Lancemen",
    "Loggers", "Longboats", "Lynx", "Mariners", "Marmots", "Millers",
    "Narwhals", "Nighthawks", "Northstars", "Orcas", "Outriders",
    "Pathfinders", "Pikes", "Polars", "Prospectors", "Quakes",
    "Rangemen", "Rapids", "Razorbills", "Riveters", "Sabrewings",
    "Sawyers", "Snowcats", "Spartans", "Stags", "Stokers", "Summits",
    "Talons", "Tempest", "Timberjacks", "Trappers", "Wayfarers",
    "Whalers", "Wolverines", "Wranglers", "Yetis")
_REGIONS = (
    "Alderlands", "Aurora", "Borderland", "Boreal", "Cascadia Reach",
    "Coastal", "Driftwater", "Eastmark", "Fjordland", "Frontier",
    "Glacier", "Great Pines", "Highland", "Inland", "Lakeshore",
    "Lowmarch", "Midland Vale", "Northfold", "Outer Isles", "Polar",
    "Ridgeline", "Saltcoast", "Southmere", "Stormcoast", "Sunset Range",
    "Timberline", "Upland", "Westmark", "Whitewater", "Winterlands")
# For leagues added after a career could already have invented names.
_MORE_REGIONS = (
    "Amber Coast", "Barrens", "Brightwater", "Canyonlands", "Crown Hills",
    "Deepwood", "Dunmark", "Emberlands", "Far Isles", "Foothills",
    "Greywater", "Heathlands", "Ironvale", "Juniper Flats", "Longshore",
    "Moorland", "New Harbor", "Old Quarry", "Prairie Gate", "Quiet Bay",
    "Redstone", "Silverrun", "Stonefield", "Tidewater", "Umber Plains",
    "Verdant", "Whitecap", "Yonder Hills")
_LEAGUE_KIND = {"juniors": ("Junior League", "JL"),
                "college": ("Collegiate League", "CL"),
                "europe": ("Elite League", "EL"),
                "minor": ("Developmental League", "DL")}
_TROPHY_KIND = ("Cup", "Trophy", "Shield", "Chalice", "Banner")


def fictional_prospect_leagues(seed_text, leagues):
    """Invented identity for every prospect league.

    ``leagues`` maps internal code -> {"route", "clubs": [{"id"}...]}
    (the shape of pipeline_leagues.LEAGUES). Codes and club ids stay the
    engine's internal keys, because draft-rights rules, schedules and
    saves use them; only what the player reads changes. Returns
    {code: {"name", "short", "trophy", "clubs": {id: {"city", "name",
    "full"}}}}, the same for the same seed. Uses its own random stream,
    so building a universe never shifts the game's.
    """
    first = {c: s for c, s in leagues.items() if not s.get("added")}
    added = {c: s for c, s in leagues.items() if s.get("added")}
    rng = random.Random("fictional-prospect-leagues|%s" % seed_text)
    places = [h + t for h in _PLACE_HEAD for t in _PLACE_TAIL]
    rng.shuffle(places)
    regions = list(_REGIONS)
    rng.shuffle(regions)
    trophy_places = [places.pop() for _ in first]
    out, shorts = {}, set()
    # The leagues a saved career already named come first and draw first,
    # so they keep their names.
    for code in sorted(first) + sorted(added):
        if code in added and added and len(out) == len(first):
            regions = list(_MORE_REGIONS)
            rng.shuffle(regions)
            trophy_places = [places.pop() for _ in added]
        spec = leagues[code]
        kind, suffix = _LEAGUE_KIND.get(
            spec.get("route"), _LEAGUE_KIND["minor"])
        region = regions.pop()
        initials = "".join(w[0] for w in region.split())
        short, n = initials + suffix, 2
        while short in shorts or short in first:
            word = region.replace(" ", "")
            short = word[:n].upper() + suffix
            n += 1
        shorts.add(short)
        members = [c for c in spec["clubs"] if not c.get("joined")]
        nicknames = rng.sample(_NICKNAMES, len(members))
        clubs = {}
        for club, nickname in zip(members, nicknames):
            city = places.pop()
            clubs[club["id"]] = {"city": city, "name": nickname,
                                 "full": "%s %s" % (city, nickname)}
        out[code] = {
            "name": "%s %s" % (region, kind), "short": short,
            "trophy": "%s %s" % (trophy_places.pop(),
                                 rng.choice(_TROPHY_KIND)),
            "clubs": clubs}
    # Clubs a league gained later draw last, for the same reason.
    for code in sorted(leagues):
        clubs = out[code]["clubs"]
        taken = {c["name"] for c in clubs.values()}
        spare = [n for n in _NICKNAMES if n not in taken]
        rng.shuffle(spare)
        for club in leagues[code]["clubs"]:
            if club["id"] not in clubs:
                city, nickname = places.pop(), spare.pop()
                clubs[club["id"]] = {"city": city, "name": nickname,
                                     "full": "%s %s" % (city, nickname)}
    return out


def prospect_league_seed(league):
    """What a fictional universe's prospect names grow from, or None for
    the real-world game.

    Built from the pack id and start year, so nothing extra goes into
    the save and older fictional careers pick the names up too."""
    pack = getattr(league, "universe_pack", None)
    if not isinstance(pack, dict) or not pack:
        return None
    manifest = pack.get("manifest") or {}
    era = pack.get("era") or {}
    return "%s|%s" % (manifest.get("id", ""), era.get("start_year", ""))


def _jitter(seed_text, spread=6):
    digest = hashlib.md5(seed_text.encode("utf-8")).digest()
    return (digest[0] / 255.0 * 2 - 1) * spread


def _build_player(spec, team_name):
    from game_classes import Contract, Player, PlayerPosition
    pos_map = {"C": PlayerPosition.CENTER, "LW": PlayerPosition.LEFT_WING,
               "RW": PlayerPosition.RIGHT_WING,
               "LD": PlayerPosition.LEFT_DEFENSE,
               "RD": PlayerPosition.RIGHT_DEFENSE,
               "G": PlayerPosition.GOALIE}
    player = Player(first_name=spec["first_name"],
                    last_name=spec["last_name"], age=int(spec["age"]),
                    primary_position=pos_map[spec["position"]])
    rating = float(spec["rating"])
    # Attributes centred on the pack rating with deterministic spread,
    # so overall_rating() lands on the rating the pack promises.
    for attr in ATTRIBUTE_KEYS:
        value = int(round(max(30, min(99,
                                      rating + _jitter(
                                          f"{spec['id']}:{attr}")))))
        try:
            setattr(player, attr, value)
        except Exception:
            pass
    for attr, value in (spec.get("attributes") or {}).items():
        setattr(player, attr, int(round(float(value))))
    player.potential = int(round(float(spec.get("potential", rating))))
    player.potential_grade = (
        "A" if player.potential >= 88 else
        "B" if player.potential >= 80 else
        "C" if player.potential >= 72 else
        "D" if player.potential >= 64 else "F")
    player.true_potential_grade = player.potential_grade
    player.contract = Contract(
        salary=int(spec.get("salary") or 0),
        years_remaining=int(spec.get("contract_years") or 0))
    player.team_name = team_name
    player.nationality = spec.get("nationality") or "Canada"
    player.universe_pack_id = spec["id"]
    # PD-09: universe players were built with no dealt identity --
    # ambition missing on 276/276, personality collapsed to
    # Even-keeled (84%), archetype whatever the classifier guessed
    # from centred attributes. Deal the same identity every other
    # generation path deals, seeded per player so a pack builds the
    # same universe every time. A pack that states its own
    # archetype/ambition keeps it.
    try:
        import random as _random
        from generation_diversity import deal_generation_identity
        _state = _random.getstate()
        try:
            _random.seed(f"universe-identity:{spec['id']}:"
                         f"{spec['first_name']}:{spec['last_name']}")
            deal_generation_identity(
                player, intended=str(spec.get("archetype") or ""))
        finally:
            _random.setstate(_state)
        if spec.get("ambition"):
            player.ambition = str(spec["ambition"])
        # Shaping is zero-sum-ish, not exact: re-centre so overall
        # still lands on the rating the pack promises (shape kept,
        # centre restored -- drift was up to 7 OVR uncentred).
        # What the pack set itself stays as the pack set it.
        fixed = set(spec.get("attributes") or ())
        for _ in range(3):
            drift = rating - float(player.overall_rating())
            if abs(drift) <= 1.0:
                break
            for attr in ATTRIBUTE_KEYS:
                if attr in fixed:
                    continue
                value = getattr(player, attr, None)
                if isinstance(value, (int, float)):
                    setattr(player, attr, int(round(max(
                        30, min(99, value + drift)))))
    except Exception:
        pass
    return player


def _seed_staff(team, pack_id):
    from game_classes import Staff, StaffRole
    rng = random.Random(f"staff:{pack_id}:{team.team_name}")
    for role in (StaffRole.GENERAL_MANAGER, StaffRole.HEAD_COACH,
                 StaffRole.ASSISTANT_COACH, StaffRole.GOALIE_COACH,
                 StaffRole.HEAD_SCOUT):
        staff = Staff(first_name=rng.choice(_FIRST),
                      last_name=rng.choice(_LAST), role=role)
        try:
            team.add_staff(staff)
        except Exception:
            team.staff.append(staff)


def build_league(pack):
    """Build a playable League from a validated pack (no schedule yet;
    GameManager.setup_new_game builds schedule/camp on top)."""
    report = validate_pack(pack)
    if not report["ok"]:
        raise PackError("invalid universe pack: "
                        + "; ".join(report["errors"][:5]))
    from game_classes import League, Team
    manifest, rules, era = pack["manifest"], pack["rules"], pack["era"]
    league = League(manifest["league_name"])
    league.season_year = int(era["start_year"])
    league.teams = []  # replace the template NHL clubs wholesale
    league.free_agents = []
    league.draft_prospects = []
    league.playoff_format = rules.get("playoff_format", "divisional")
    league.scoring_rate = float(rules.get("scoring_rate", 1.0))
    league.season_games_count = int(rules["games_per_team"])
    # The pack cap is the league cap system, not a team sticker the
    # NHL cap tracker overwrites at the first rollover (a $60M pack
    # became ~$107M in year two, announced-cap path included).
    try:
        from salary_cap_system import SalaryCapSystem
        league.salary_cap_system = SalaryCapSystem(
            initial_cap=int(rules["salary_cap"]), custom_base=True)
    except Exception:
        pass
    # Plain-data provenance: survives save/load, shown by the UI.
    league.universe_pack = {
        "manifest": copy.deepcopy(manifest),
        "rules": copy.deepcopy(rules),
        "era": copy.deepcopy(era),
        "records": copy.deepcopy(pack.get("records") or []),
    }
    by_id = {}
    for spec in pack["teams"]:
        team = Team(team_name=spec["name"], city=spec["city"],
                    division=spec["division"],
                    conference=spec["conference"])
        # Engine tier-1 slot key (see module docstring); the fictional
        # league name is the display identity.
        team.league_name = ENGINE_LEAGUE_KEY
        team.universe_league_name = manifest["league_name"]
        team.universe_pack_id = spec["id"]
        team.abbr = (spec.get("abbr") or "").upper()
        team.arena = spec.get("arena") or ""
        team.primary_color = spec.get("primary_color") or ""
        team.secondary_color = spec.get("secondary_color") or ""
        team.salary_cap = int(rules["salary_cap"])
        if rules.get("salary_floor"):
            team.salary_floor = int(rules["salary_floor"])
        team.player_budget = int(rules["salary_cap"] * 1.15)
        _seed_staff(team, manifest["id"])
        league.teams.append(team)
        by_id[spec["id"]] = team
    for spec in pack["players"]:
        pool = spec.get("pool", "roster")
        team = by_id.get(spec.get("team_id"))
        player = _build_player(
            spec, team.team_name if team else "Free Agent")
        if pool == "roster" and team is not None:
            team.add_player(player, "roster")
        elif pool == "prospect" and team is not None:
            team.add_player(player, "prospects")
        elif pool == "draft_prospect":
            league.draft_prospects.append(player)
        else:
            league.free_agents.append(player)
    # Unique jersey numbers per club (random defaults collide: two
    # 68s and two 78s on one roster in cycle-7 film review).
    for team in league.teams:
        used = set()
        for player in team.roster:
            number = int(getattr(player, "preferred_number", 0) or 0)
            if not number or number in used:
                number = next(n for n in range(1, 99) if n not in used)
            player.jersey_number = number
            used.add(number)
    league.initialize_standings()
    league.initialize_all_draft_picks()
    return league


# ---------------------------------------------------------------------------
# Test-sim gate
# ---------------------------------------------------------------------------

def test_sim_pack(pack, seed=1234):
    """Gate a pack through real engine sims before it can start a career.

    Builds the league in isolation and plays a single round-robin with
    GameManager's lightweight sim. Pass = validation clean, every game
    completes, scores are sane, and goals/team/game sits in a plausible
    band for the pack's scoring rate. The pack itself is not mutated.
    """
    report = validate_pack(pack)
    gate = {"ok": False, "validation": report, "games": 0,
            "goals_per_team_game": None, "home_wins": 0, "errors": []}
    if not report["ok"]:
        gate["errors"] = list(report["errors"])
        return gate
    state = random.getstate()
    try:
        random.seed(seed)
        from game_manager import GameManager
        game = GameManager()
        game._headless_sim = True
        league = build_league(pack)
        game.league = league
        league.set_game_manager(game)
        game.current_date = date(int(pack["era"]["start_year"]), 10, 8)
        try:
            from scoring_balance import set_active_scoring_rate
            set_active_scoring_rate(float(
                pack["rules"].get("scoring_rate", 1.0)))
        except Exception:
            pass
        teams = league.teams
        total_goals = 0
        for i, home in enumerate(teams):
            for away in teams[i + 1:]:
                # Alternate venues so home edge does not skew the band.
                h, a = (home, away) if (i % 2 == 0) else (away, home)
                winner, _loser, score, _ot = \
                    game._simulate_game_lightweight(h, a)
                hg, ag = int(score[0]), int(score[1])
                if hg == ag or hg < 0 or ag < 0 or hg > 15 or ag > 15:
                    gate["errors"].append(
                        f"implausible score {h.team_name} {hg}-"
                        f"{ag} {a.team_name}")
                if winner is h:
                    gate["home_wins"] += 1
                total_goals += hg + ag
                gate["games"] += 1
        if gate["games"]:
            gpg = total_goals / (2 * gate["games"])
            gate["goals_per_team_game"] = round(gpg, 3)
            rate = float(pack["rules"].get("scoring_rate", 1.0))
            lo, hi = 1.6 * rate, 4.2 * rate
            if not (lo <= gpg <= hi):
                gate["errors"].append(
                    f"scoring out of band: {gpg:.2f} goals/team/game "
                    f"(expected {lo:.2f}..{hi:.2f} at scoring rate "
                    f"{rate})")
        # Roster integrity after sims. (No healthy-count gate: the
        # round-robin runs back-to-back with no calendar days between
        # games, so injuries accumulate without recovery -- that
        # measures the harness, not the pack. Dressability at puck
        # drop is the validator's roster-shape check.)
        gate["injuries"] = sum(
            1 for team in teams for p in team.roster
            if getattr(p, "is_injured", False))
        for team in teams:
            if len(team.roster) < 20:
                gate["errors"].append(
                    f"{team.team_name} roster shrank to "
                    f"{len(team.roster)} during the test sim")
    except Exception as exc:  # gate must report, never crash the wizard
        import traceback
        gate["errors"].append(f"test sim crashed: {type(exc).__name__}: "
                               f"{exc}")
        gate["traceback"] = traceback.format_exc()
    finally:
        random.setstate(state)
        try:
            from scoring_balance import set_active_scoring_rate
            set_active_scoring_rate(1.0)
        except Exception:
            pass
    gate["ok"] = not gate["errors"] and gate["games"] > 0
    return gate


# ---------------------------------------------------------------------------
# Load into a new game
# ---------------------------------------------------------------------------

def apply_pack_to_game(game, pack, user_team_name, gm_name="General Manager",
                       fog_of_war=True, show_composite_ratings=False):
    """Start a career in ``pack`` on an existing GameManager.

    Mirrors the normal new-career flow (schedule, camp, captaincy,
    database attach) via setup_new_game; the only difference is the
    league comes from the pack instead of the generator. Returns the
    user team. Raises PackError on an invalid pack / unknown team.
    """
    report = validate_pack(pack)
    if not report["ok"]:
        raise PackError("invalid universe pack: "
                        + "; ".join(report["errors"][:5]))
    names = [t["name"] for t in pack["teams"]]
    if user_team_name not in names:
        raise PackError(f"team {user_team_name!r} is not in this pack")
    league = build_league(pack)
    game.league = league
    league.set_game_manager(game)
    game.gm_name = gm_name or "General Manager"
    game.fog_of_war = bool(fog_of_war)
    import scouting_profiles
    scouting_profiles.FOG_OF_WAR_OVERRIDE = game.fog_of_war
    game.user_league = pack["manifest"]["league_name"]
    game.scoring_rate = float(pack["rules"].get("scoring_rate", 1.0))
    try:
        from scoring_balance import set_active_scoring_rate
        set_active_scoring_rate(game.scoring_rate)
    except Exception:
        pass
    game.current_date = date(int(pack["era"]["start_year"]), 9, 1)
    # Composite display is the settings.json display-only pref
    # (default hidden, Caleb 2026-12-31); this legacy per-career
    # record stays False and is read by nothing.
    game.show_composite_ratings = False
    game.startup_settings = {
        "universe_pack": pack["manifest"]["id"],
        "user_team": user_team_name, "gm_name": game.gm_name,
        "fog_of_war": game.fog_of_war,
        "playoff_format": league.playoff_format,
        "scoring_rate": game.scoring_rate,
        "show_composite_ratings": False,
        "fantasy_draft": False,
    }
    # User team first so setup leaves its captaincy to the human.
    game.set_user_team(user_team_name)
    if getattr(game, "user_team", None) is None:
        raise PackError(f"could not set user team {user_team_name!r}")
    game.user_team.is_user_team = True
    game.setup_new_game()
    return game.user_team
