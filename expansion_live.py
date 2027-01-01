# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Mid-career expansion + relocation, wired into the LIVE league.

``commissioner_era.py`` is the pure settings/validation layer (protection
schemes, exposed pool, greedy expansion draft, structure balance). This
module is the automation that applies it to a running career:

* commissioner flow -- ``plan_expansion`` (dry-run validation, no
  mutation) -> protection lists (auto by value, per-team overrides for
  the human club) -> expansion draft -> new club(s) in the league;
* schedule regeneration -- a generic matchup builder for any team count
  (32 -> 33 -> 34 ...), so ``League.generate_schedule`` no longer dies
  on ``len(nhl_teams) != 32``. Every club plays everyone at least twice
  (home + away), extra meetings are weighted toward division rivals,
  and home/away splits are exact (Eulerian orientation of an
  even-degree extra graph);
* standings / playoffs / cap / picks -- the new club gets a standings
  row, a staff (via ``League.add_team`` backfill), the league salary
  cap, seven years of entry-draft picks, an AHL affiliate shell, and a
  roster trimmed to 23 with the extras on the farm list. Its first
  entry draft (recorded as ``entry_draft_year``) is pinned top-3 in
  round 1 and 3rd in rounds 2-7 (draft_lottery expansion rule).
  Playoff
  qualification (top 3 per division + 2 wild cards per conference)
  already works for 33/34 clubs unchanged;
* timing -- expansion is an offseason event. If the regular season is
  already underway, ``mode="auto"`` queues the plan in the save
  (``revolutionary_state["expansion"]["pending"]``) and the next
  ``League.generate_schedule()`` (season rollover) applies it before
  building the new slate. ``mode="immediate"`` refuses mid-season
  rather than corrupting live standings;
* relocation -- rename/move a club in place, updating every name-keyed
  structure (standings, draft picks, player team stamps, trade blocks,
  lottery rows). Schedule entries hold Team objects, so they follow
  automatically;
* save migration -- ``migrate_expansion_state`` backfills standings
  rows, re-links AHL affiliates and syncs the commissioner structure
  to the live league on load. Old saves (no expansion state) are a
  no-op beyond the standings backfill.

Nothing here touches the pipeline/async systems; the only hooks are
``League.generate_schedule`` (pending expansion) and the save loader
(migration), both guarded so a failure degrades to a report, never a
broken career.
"""

import importlib  # R18 deferred Tk-module imports
import copy
import random
from collections import Counter, defaultdict
from datetime import date

import commissioner_era as ce

NHL = "National Hockey League"
AHL = "American Hockey League"
DEFAULT_GAMES_PER_TEAM = 84  # live 2026-27 CBA slate (game_classes)


# ---------------------------------------------------------------------------
# League shape helpers
# ---------------------------------------------------------------------------

def _human_club(team):
    """A club a person runs (the user or a multiplayer client). The AI
    never trades a player onto one."""
    try:
        from game_classes import is_human_managed
        return bool(is_human_managed(team))
    except Exception:
        return bool(getattr(team, "is_user_team", False))


def nhl_teams(league):
    return [t for t in (getattr(league, "teams", None) or [])
            if getattr(t, "league_name", NHL) == NHL]


def _nickname(team):
    name = str(getattr(team, "team_name", "") or "")
    city = str(getattr(team, "city", "") or "")
    if city and name.lower().startswith(city.lower() + " "):
        return name[len(city) + 1:]
    return name


def structure_from_league(league):
    """Commissioner structure dict mirroring the live NHL clubs."""
    confs = {}
    for team in nhl_teams(league):
        conf = str(getattr(team, "conference", "") or "Eastern")
        div = str(getattr(team, "division", "") or "Atlantic")
        confs.setdefault(conf, {}).setdefault(div, []).append({
            "id": team.team_name, "city": getattr(team, "city", ""),
            "name": _nickname(team)})
    return {"conferences": [
        {"name": conf, "divisions": [
            {"name": div, "teams": teams}
            for div, teams in sorted(divs.items())]}
        for conf, divs in sorted(confs.items())]}


def division_sizes(league):
    return Counter((getattr(t, "conference", ""), getattr(t, "division", ""))
                   for t in nhl_teams(league))


def smallest_division(league):
    """(conference, division) with fewest clubs -- the natural landing
    spot for an expansion team (keeps the structure balanced)."""
    sizes = division_sizes(league)
    if not sizes:
        return ("Eastern", "Atlantic")
    return min(sorted(sizes.items()), key=lambda kv: kv[1])[0]


def commissioner_settings(league):
    """Stored commissioner settings, or modern defaults. Never raises."""
    try:
        import revolutionary_systems as rs
        return rs.commissioner_settings(league)
    except Exception:
        return ce.get_preset("modern_nhl")


def expansion_state(league):
    """The persisted expansion ledger (pending plan + history)."""
    try:
        import revolutionary_systems as rs
        state = rs.ensure_state(league)
    except Exception:
        state = getattr(league, "revolutionary_state", None)
        if not isinstance(state, dict):
            state = {}
            try:
                league.revolutionary_state = state
            except Exception:
                pass
    exp = state.get("expansion")
    if not isinstance(exp, dict):
        exp = {"pending": None, "history": [], "relocations": []}
        state["expansion"] = exp
    exp.setdefault("pending", None)
    exp.setdefault("history", [])
    exp.setdefault("relocations", [])
    return exp


def _sync_commissioner_structure(league):
    """Point the stored commissioner settings at the live structure so
    a save never describes a 32-team placeholder league after expansion."""
    try:
        import revolutionary_systems as rs
        settings = commissioner_settings(league)
        settings.league_structure = structure_from_league(league)
        state = rs.ensure_state(league)
        state["commissioner"] = settings.to_dict()
    except Exception:
        pass


def season_underway(league):
    """True once any regular-season game has been played (standings or
    team GP). Preseason exhibitions do not count."""
    for team in nhl_teams(league):
        if int(getattr(team, "games_played", 0) or 0) > 0:
            return True
    for row in (getattr(league, "standings", None) or {}).values():
        if isinstance(row, dict) and (
                int(row.get("W", 0) or 0) + int(row.get("L", 0) or 0)
                + int(row.get("OTL", 0) or 0)) > 0:
            return True
    for entry in (getattr(league, "schedule", None) or []):
        if (isinstance(entry, dict) and entry.get("league") == "NHL"
                and not entry.get("preseason") and entry.get("played")):
            return True
    return False


# ---------------------------------------------------------------------------
# Generic matchup builder (any team count)
# ---------------------------------------------------------------------------

def _team_key(team):
    if isinstance(team, dict):
        return (team.get("team_name") or team.get("name") or "",
                team.get("conference", ""), team.get("division", ""))
    return (getattr(team, "team_name", str(team)),
            getattr(team, "conference", ""), getattr(team, "division", ""))


def _ordered(teams):
    """Order clubs so circulant neighbours are mostly division rivals.

    Division order Atlantic/Metropolitan/Pacific/Central puts two
    same-conference boundaries and two cross-conference boundaries in
    the ring; unknown divisions sort after, alphabetically."""
    div_rank = {"Atlantic": 0, "Metropolitan": 1, "Pacific": 2,
                "Central": 3}
    return sorted(teams, key=lambda t: (
        div_rank.get(_team_key(t)[2], 4 + __import__('zlib').crc32(str(_team_key(t)[2]).encode()) % 50),
        _team_key(t)[1], _team_key(t)[2], _team_key(t)[0]))


def _eulerian_orientation(edges, n):
    """Orient an undirected multigraph so in/out-degree differ by <=1
    per vertex (exactly equal when every degree is even). ``edges`` is
    a list of (i, j) index pairs; returns [(home_i, away_i), ...].

    Clubs with an odd number of games are joined to one extra point, so
    every degree is even and each connected part is a closed tour. Going
    round the tour gives every club as many exits as entries; dropping
    the extra games leaves a difference of at most one."""
    degree = [0] * n
    for i, j in edges:
        degree[i] += 1
        degree[j] += 1
    work = list(edges) + [(v, n) for v in range(n) if degree[v] % 2]
    adjacency = defaultdict(list)
    for idx, (i, j) in enumerate(work):
        adjacency[i].append((j, idx))
        adjacency[j].append((i, idx))
    used = [False] * len(work)
    oriented = [None] * len(work)
    for start in range(n):
        node = start
        while adjacency[node]:
            nxt, idx = adjacency[node].pop()
            if used[idx]:
                continue
            used[idx] = True
            oriented[idx] = (node, nxt)
            node = nxt
    return oriented[:len(edges)]


def build_matchups(teams, games_per_team=DEFAULT_GAMES_PER_TEAM, seed=0,
                   max_meetings=6):
    """All regular-season matchups for ``teams`` (objects or dicts).

    Returns [(home_team, away_team, 'HOME'), ...] -- the shape
    ``League._schedule_games_chronologically`` consumes.

    Construction: ``base`` meetings against everyone (2 when the slate
    allows: one home, one away), plus an extra circulant multigraph of
    degree ``games - base*(n-1)`` over a division-ordered ring. Close
    ring neighbours (division rivals) meet twice extra, the next ring
    once extra, so divisional meetings land at 4, conference at ~3 and
    cross-conference at 2 -- the NHL matrix shape, generalized.
    Raises ValueError on an impossible slate (odd team-games total,
    too few games to play everyone, absurd meetings count).
    """
    teams = list(teams)
    n = len(teams)
    games = int(games_per_team)
    if n < 4:
        raise ValueError("Schedule needs at least 4 teams, got %d" % n)
    if games < n - 1:
        raise ValueError(
            "%d games per team cannot cover playing all %d opponents"
            % (games, n - 1))
    if (n * games) % 2:
        raise ValueError(
            "%d teams x %d games is an odd team-games total; every game "
            "accounts for 2, so this slate is impossible" % (n, games))
    if games > max_meetings * (n - 1):
        raise ValueError(
            "%d games per team averages over %d meetings with every "
            "opponent" % (games, max_meetings))
    ring = _ordered(teams)
    base = 2 if games >= 2 * (n - 1) else 1
    extra_degree = games - base * (n - 1)

    edges = []  # undirected index pairs into ring
    # Base meetings: everyone vs everyone, base times.
    for i in range(n):
        for j in range(i + 1, n):
            edges.extend([(i, j)] * base)
    base_edge_count = len(edges)

    # Extra circulant layers. Degree accounting: a layer at ring
    # distance k (k < n/2) adds 2 to every degree; the k == n/2 layer
    # (even n only) is a perfect matching, degree 1.
    remaining = extra_degree
    double_layers = max(0, extra_degree // 4 - (1 if extra_degree >= 16
                                                else 0))
    # r=20 -> 4 double + 2 single; r=18 -> 4 double + 1 single (the
    # matching layer when n is even, else one more single ring layer).
    single_layers = 0
    k = 1
    while remaining > 0:
        if double_layers > 0 and remaining >= 4:
            mult, double_layers = 2, double_layers - 1
        elif remaining == 1:
            mult = 0  # handled by the matching layer below
            break
        else:
            mult, single_layers = 1, single_layers + 1
        if k >= (n + 1) // 2:
            # Universe-pack slates (e.g. 12 clubs x 44 games) need more
            # extra degree than one pass over the ring distances holds.
            # Wrap to the near neighbours: another layer at distance k
            # is simply more meetings with close rivals. Only slates
            # that previously raised reach this branch.
            k = 1
        for i in range(n):
            edges.extend([(i, (i + k) % n)] * mult)
        remaining -= 2 * mult
        k += 1
    if remaining == 1:
        if n % 2:
            raise ValueError("Odd extra degree with odd team count")
        for i in range(n // 2):
            edges.append((i, i + n // 2))
        remaining = 0
    if remaining != 0:
        raise ValueError("Matchup construction left degree %d unplaced"
                         % remaining)

    # Orientation. Base pairs: split home/away evenly per pair. Extra
    # graph: Eulerian orientation (exact home/away balance when the
    # extra degree is even, off by at most one otherwise).
    oriented = []
    pair_seen = Counter()
    for i, j in edges[:base_edge_count]:
        seen = pair_seen[(i, j)]
        pair_seen[(i, j)] += 1
        oriented.append((i, j) if seen % 2 == 0 else (j, i))
    if base == 1:
        # Single meeting vs everyone: re-orient the whole base graph
        # Eulerian-style so home counts differ by at most one.
        oriented = _eulerian_orientation(edges[:base_edge_count], n)
    oriented.extend(_eulerian_orientation(edges[base_edge_count:], n))

    matchups = [(ring[h], ring[a], "HOME") for h, a in oriented]
    random.Random(seed).shuffle(matchups)
    return matchups


def build_preseason_matchups(teams, games_per_team=4, seed=0):
    """Exhibition matchups: a circulant graph of the given degree
    (default 4 = 2 home / 2 away for any team count, odd included)."""
    teams = list(teams)
    n = len(teams)
    games = int(games_per_team)
    if n < 4 or games < 1 or (n * games) % 2:
        raise ValueError("Bad preseason slate: %d teams, %d games"
                         % (n, games))
    ring = _ordered(teams)
    edges = []
    remaining, k = games, 1
    while remaining >= 2:
        for i in range(n):
            edges.append((i, (i + k) % n))
        remaining -= 2
        k += 1
    if remaining == 1:
        if n % 2:
            raise ValueError("Odd preseason degree with odd team count")
        edges.extend((i, i + n // 2) for i in range(n // 2))
    oriented = _eulerian_orientation(edges, n)
    matchups = [(ring[h], ring[a]) for h, a in oriented]
    random.Random(seed).shuffle(matchups)
    return matchups


def matchup_metrics(matchups, teams):
    """Degree / home / meeting-count summary for a matchup list."""
    names = [_team_key(t)[0] for t in teams]
    div = {_team_key(t)[0]: _team_key(t)[2] for t in teams}
    conf = {_team_key(t)[0]: _team_key(t)[1] for t in teams}
    games, home, pairs = Counter(), Counter(), Counter()
    for entry in matchups:
        h, a = _team_key(entry[0])[0], _team_key(entry[1])[0]
        games[h] += 1
        games[a] += 1
        home[h] += 1
        pairs[tuple(sorted((h, a)))] += 1
    by_kind = defaultdict(list)
    for (x, y), count in pairs.items():
        kind = ("divisional" if div[x] == div[y] and div[x]
                else "conference" if conf[x] == conf[y]
                else "non_conference")
        by_kind[kind].append(count)
    return {
        "teams": len(names), "total_games": len(matchups),
        "games_per_team": sorted(set(games.get(nm, 0) for nm in names)),
        "home_per_team": sorted(set(home.get(nm, 0) for nm in names)),
        "meetings": {k: (min(v), round(sum(v) / len(v), 2), max(v))
                     for k, v in sorted(by_kind.items())},
        "pairs_covered": len(pairs),
        "pairs_total": len(names) * (len(names) - 1) // 2,
    }


def schedule_integrity(schedule, teams,
                       games_per_team=DEFAULT_GAMES_PER_TEAM):
    """Audit a dated league schedule. Returns {ok, errors, metrics}.

    Hard checks: every NHL club exactly ``games_per_team`` regular
    games, no same-day doubleheaders, no 3+ consecutive game days,
    home/away within one of even, preseason 4 per club when present.
    """
    names = [t.team_name for t in teams]
    name_set = set(names)
    games, home, pre = Counter(), Counter(), Counter()
    dates = defaultdict(set)
    per_day = defaultdict(Counter)
    errors = []
    for entry in schedule or []:
        if not isinstance(entry, dict) or entry.get("league") != "NHL":
            continue
        if entry.get("playoff"):
            continue
        h = getattr(entry.get("home_team"), "team_name", None)
        a = getattr(entry.get("away_team"), "team_name", None)
        if h not in name_set or a not in name_set:
            errors.append("Schedule game references unknown club: "
                          "%s @ %s" % (a, h))
            continue
        if entry.get("preseason"):
            pre[h] += 1
            pre[a] += 1
            continue
        d = entry.get("date")
        for nm in (h, a):
            games[nm] += 1
            dates[nm].add(d)
            per_day[d][nm] += 1
        home[h] += 1
    for nm in names:
        if games.get(nm, 0) != games_per_team:
            errors.append("%s has %d regular games, expected %d"
                          % (nm, games.get(nm, 0), games_per_team))
        if abs(home.get(nm, 0) - (games.get(nm, 0) - home.get(nm, 0))) > 1:
            errors.append("%s home/away split %d/%d is unbalanced"
                          % (nm, home.get(nm, 0),
                             games.get(nm, 0) - home.get(nm, 0)))
        ds = sorted(d for d in dates.get(nm, ()) if d is not None)
        run = best = 1 if ds else 0
        for prev, cur in zip(ds, ds[1:]):
            run = run + 1 if (cur - prev).days == 1 else 1
            best = max(best, run)
        if best >= 3:
            errors.append("%s plays %d consecutive days" % (nm, best))
    for d, counts in per_day.items():
        for nm, c in counts.items():
            if c > 1:
                errors.append("%s plays %d games on %s" % (nm, c, d))
    if pre:
        for nm in names:
            if pre.get(nm, 0) != 4:
                errors.append("%s has %d preseason games, expected 4"
                              % (nm, pre.get(nm, 0)))
    b2b = {}
    for nm in names:
        ds = sorted(d for d in dates.get(nm, ()) if d is not None)
        b2b[nm] = sum(1 for p, c in zip(ds, ds[1:]) if (c - p).days == 1)
    metrics = {
        "teams": len(names),
        "total_regular_games": sum(games.values()) // 2,
        "games_per_team": sorted(set(games.get(nm, 0) for nm in names)),
        "home_per_team": sorted(set(home.get(nm, 0) for nm in names)),
        "preseason_per_team": sorted(set(pre.get(nm, 0) for nm in names)),
        "back_to_backs": (min(b2b.values()), max(b2b.values())) if b2b
        else (0, 0),
        "max_games_per_day": max((sum(c.values()) // 2
                                  for c in per_day.values()), default=0),
    }
    return {"ok": not errors, "errors": errors, "metrics": metrics}


# ---------------------------------------------------------------------------
# Protection lists from live rosters
# ---------------------------------------------------------------------------

def _player_position(player):
    pos = getattr(player, "primary_position", "")
    return str(getattr(pos, "value", pos) or "F").upper()


def _derived_pro_years(player):
    """Pro years for exemption. Generated players carry
    pro_seasons_accrued=0 / seasons_played=0 with real career GP, so
    derive from GP and age rather than exempting the whole league."""
    years = max(int(getattr(player, "pro_seasons_accrued", 0) or 0),
                int(getattr(player, "seasons_played", 0) or 0),
                len(getattr(player, "prior_nhl_gp", None) or []),
                int(getattr(player, "nhl_games_played", 0) or 0) // 55)
    age = int(getattr(player, "age", 0) or 0)
    if years == 0 and age >= 24:
        years = age - 21  # veteran with unseeded service time
    return years


def _derived_games(player):
    """(last season, last two seasons) GP for exposure minimums."""
    prior = list(getattr(player, "prior_nhl_gp", None) or [])
    stats_gp = int(getattr(getattr(player, "stats", None),
                           "games_played", 0) or 0)
    last = max(prior[-1] if prior else 0, stats_gp)
    last_two = max(sum(prior[-2:]), last)
    if last == 0 and int(getattr(player, "nhl_games_played", 0) or 0) >= 40 \
            and int(getattr(player, "age", 0) or 0) >= 23:
        # Established NHLer whose per-season GP was never seeded:
        # credit a typical season rather than failing every club's
        # exposure minimum on missing data.
        last, last_two = 55, 110
    return last, last_two


def player_expansion_dict(player):
    contract = getattr(player, "contract", None)
    salary = int(getattr(contract, "salary", 0) or 0)
    try:
        overall = float(player.overall_rating())
    except Exception:
        overall = 70.0
    age = int(getattr(player, "age", 27) or 27)
    # Value for protection/draft ranking: overall, a youth premium, and
    # a cap-hit penalty so the expansion club does not draft itself
    # over the cap one expensive veteran at a time.
    # The penalty must be steep: 32 drafted contracts at exposed-player
    # prices sum well over the cap, and buried farm money still counts
    # (minus the exemption), so a value-only draft trims itself to a
    # bare 20-man roster for cap compliance.
    value = overall + max(0, 27 - age) * 0.4 \
        - max(0.0, (salary - 2_000_000) / 1_000_000.0)
    last, last_two = _derived_games(player)
    return {
        "id": getattr(player, "id", None),
        "position": _player_position(player),
        "value": round(value, 2),
        "overall": overall,
        "salary": salary,
        "pro_years": _derived_pro_years(player),
        "nmc": bool(getattr(contract, "no_movement_clause", False)),
        "games_last_season": last,
        "games_last_two_seasons": last_two,
        "contract_years_remaining": int(
            getattr(contract, "years_remaining", 0) or 0),
        "_player": player,
    }


def build_protection_lists(league, scheme="7-3-1", overrides=None):
    """Protection lists + exposed pool for every NHL club.

    ``overrides``: {team_name: [player_id, ...]} (the human club's
    hand-picked list). Returns (protections, pool, report) where pool
    is the commissioner_era shape {team_name: [player_dict, ...]}.
    Raises ValueError listing every illegal list."""
    overrides = overrides or {}
    protections, pool, report = {}, {}, {}
    rosters = {}
    for team in nhl_teams(league):
        # Eligible pool = NHL roster + contracted farm list, like the
        # real expansion draft. NHL-only pools fail the exposure
        # minimums on young generated rosters (every backup goalie
        # exempt, no qualifying forwards left exposed).
        # De-dupe by identity (roster+farm double-listing would put
        # the same body in the pool twice -- two expansion clubs
        # could draft him) and exclude emergency fillers: they are
        # league-exception bodies, not club assets to draft.
        _seen, _bodies = set(), []
        for _p in (list(getattr(team, "roster", None) or [])
                   + list(getattr(team, "ahl_roster", None) or [])):
            if id(_p) in _seen or getattr(_p, "emergency_filler", False):
                continue
            _seen.add(id(_p)); _bodies.append(_p)
        dicts = [player_expansion_dict(p) for p in _bodies]
        rosters[team.team_name] = dicts
        if team.team_name in overrides:
            protected = list(overrides[team.team_name])
        else:
            protected, result = ce.auto_protect(dicts, scheme)
            if not result.ok:
                raise ValueError("%s: %s" % (team.team_name,
                                             "; ".join(result.errors)))
        check = ce.validate_protection_list(dicts, protected, scheme)
        warnings = list(check.warnings)
        if not check.ok:
            # Exposure waiver: a club whose only backups are exempt
            # kids (common after a first expansion draft took its
            # veteran) cannot meet the exposure minimums no matter
            # what it protects. Waive only those minimums, only when
            # every error is an exposure error, and record it --
            # slot/NMC/exempt violations stay hard errors.
            if all("exposed" in e for e in check.errors):
                warnings.append(
                    "Exposure minimum waived (no qualifying player "
                    "available to expose): " + "; ".join(check.errors))
            else:
                raise ValueError(
                    "%s protection list illegal: %s"
                    % (team.team_name, "; ".join(check.errors)))
        protections[team.team_name] = protected
        report[team.team_name] = {
            "protected": len(protected),
            "exempt": sum(1 for d in dicts if ce.is_exempt(d, scheme)),
            "warnings": warnings,
        }
        protected_set = set(protected)
        pool[team.team_name] = [
            d for d in dicts
            if d["id"] not in protected_set
            and not ce.is_exempt(d, scheme)]
    return protections, pool, report


# ---------------------------------------------------------------------------
# Planning (dry run)
# ---------------------------------------------------------------------------

def _normalize_specs(league, specs):
    out = []
    for spec in specs or []:
        spec = dict(spec or {})
        city = str(spec.get("city") or "").strip()
        name = str(spec.get("name") or "").strip()
        if not city or not name:
            raise ValueError("Expansion team needs a city and a name")
        conf = str(spec.get("conference") or "").strip()
        div = str(spec.get("division") or "").strip()
        if not conf or not div:
            conf, div = smallest_division(league)
        out.append({"city": city, "name": name, "conference": conf,
                    "division": div,
                    "team_name": "%s %s" % (city, name),
                    "affiliate_name": str(
                        spec.get("affiliate_name")
                        or "%s %s" % (city, name + " Farm")).strip()})
    if not out:
        raise ValueError("No expansion teams specified")
    if len(out) > 2:
        raise ValueError("At most 2 expansion teams per draft")
    return out


def plan_expansion(league, specs, scheme=None, games_per_team=None):
    """Dry-run an expansion: structure, balance, schedule feasibility
    and matchup metrics for the resulting league. No mutation."""
    settings = commissioner_settings(league)
    scheme = scheme or settings.protection_scheme
    games = int(games_per_team
                or getattr(league, "season_games_count", 0)
                or DEFAULT_GAMES_PER_TEAM)
    specs = _normalize_specs(league, specs)
    errors, warnings = [], []
    if not settings.expansion_enabled:
        errors.append("Expansion is disabled in commissioner settings")
    current = nhl_teams(league)
    if len(current) + len(specs) > settings.max_teams:
        errors.append("Expansion to %d teams exceeds max_teams %d"
                      % (len(current) + len(specs), settings.max_teams))
    existing = {t.team_name.lower() for t in getattr(league, "teams", [])}
    _affiliates = set()
    for spec in specs:
        if spec["team_name"].lower() in existing:
            errors.append("Team name %r already exists"
                          % spec["team_name"])
        # The AHL affiliate shell is a real Team in league.teams: its
        # name colliding with an existing club (or the other spec's
        # affiliate/club) corrupts every name-keyed lookup.
        _aff = spec["affiliate_name"].lower()
        if _aff in existing or _aff in _affiliates or _aff in {
                sp["team_name"].lower() for sp in specs}:
            errors.append("Affiliate name %r already exists"
                          % spec["affiliate_name"])
        _affiliates.add(_aff)
    structure = structure_from_league(league)
    for spec in specs:
        structure, result = ce.add_expansion_team(
            structure, {"id": spec["team_name"], "city": spec["city"],
                        "name": spec["name"]},
            spec["conference"], spec["division"],
            max_teams=settings.max_teams,
            allow_imbalance=settings.allow_imbalance)
        if structure is None:
            errors.extend(result.errors)
            break
        warnings.extend(result.warnings)
    metrics = None
    if structure is not None:
        feas = ce.validate_schedule_feasibility(
            structure, games, settings.season_weeks,
            settings.max_games_per_week,
            max_meetings_per_opponent=settings.max_meetings_per_opponent)
        errors.extend(feas.errors)
        warnings.extend(feas.warnings)
        dummy = [{"team_name": t["id"], "conference": conf,
                  "division": div}
                 for conf, div, t in ce.structure_teams(structure)]
        try:
            metrics = matchup_metrics(build_matchups(
                dummy, games,
                max_meetings=settings.max_meetings_per_opponent), dummy)
        except ValueError as exc:
            errors.append(str(exc))
    entry_draft_year = int(getattr(league, "season_year", 0) or 0) + 1
    try:
        expansion_lottery_rules = importlib.import_module("draft_lottery").expansion_lottery_rules
        lottery_rule = expansion_lottery_rules(
            [spec["team_name"] for spec in specs], entry_draft_year)
    except Exception:
        lottery_rule = ""
    return {"ok": not errors, "errors": errors, "warnings": warnings,
            "entry_draft_year": entry_draft_year,
            "lottery_rule": lottery_rule,
            "specs": specs, "scheme": scheme, "games_per_team": games,
            "teams_before": len(current),
            "teams_after": len(current) + len(specs),
            "structure": structure, "matchup_metrics": metrics,
            "season_underway": season_underway(league)}


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------

def _league_cap(league):
    cap = getattr(getattr(league, "salary_cap_system", None),
                  "current_cap", None)
    if cap:
        return int(cap)
    caps = [int(getattr(t, "salary_cap", 0) or 0) for t in nhl_teams(league)]
    caps = [c for c in caps if c]
    return int(sorted(caps)[len(caps) // 2]) if caps else 104_000_000


def _trim_expansion_roster(team, cap):
    """Trim a drafted roster (one player per existing club, so 32-34
    bodies) to a legal 23: best 14F/7D/2G by value, extras to the farm
    list; then demote worst value-per-dollar until cap compliant."""
    def group(p):
        return ce.position_group(_player_position(p))

    def value(p):
        return player_expansion_dict(p)["value"]

    by_group = defaultdict(list)
    for p in list(team.roster):
        by_group[group(p)].append(p)
    for lst in by_group.values():
        lst.sort(key=lambda p: -value(p))
    keep = (by_group["F"][:14] + by_group["D"][:7] + by_group["G"][:2])
    # Fill any shortfall (thin draft at a position) with best remaining.
    rest = sorted((p for p in team.roster if p not in keep),
                  key=lambda p: -value(p))
    while len(keep) < 23 and rest:
        keep.append(rest.pop(0))
    demoted = [p for p in list(team.roster) if p not in keep]
    for p in demoted:
        team.remove_player(p)
        team.add_player(p, "ahl")
    return demoted


def _flip_surplus_for_cap(league, team, cap):
    """Cap compliance the Vegas way: flip surplus drafted players.

    32 drafted contracts sum over the cap and buried farm money still
    counts (minus the exemption), so demotion alone trims the club to
    a bare 20. Instead, trade farm surplus to cap-rich clubs for a
    late pick until compliant, keeping a full 23-man roster. Falls
    back to demoting roster players (floor 20 dressed) only when no
    buyer exists. Returns the trade records."""
    trades = []
    try:
        from salary_cap_system import (minor_league_cap_charge,
                                       total_cap_charge)
    except Exception:
        return trades
    if total_cap_charge(team) <= cap:
        return trades
    # NOTE: do not initialize_all_draft_picks here -- it re-adds
    # missing rounds, duplicating a traded pick's slot. Clubs without
    # a pick to return pay future considerations (None).
    season_year = int(getattr(league, "season_year", date.today().year))
    while total_cap_charge(team) > cap and team.ahl_roster:
        surplus = sorted(
            team.ahl_roster,
            key=lambda p: player_expansion_dict(p)["value"] / max(
                1.0, float(getattr(p.contract, "salary", 0) or 0)))
        flipped = False
        for player in surplus:
            charge = minor_league_cap_charge(player)
            buyers = []
            for club in nhl_teams(league):
                if club is team or _human_club(club):
                    continue
                room = int(getattr(club, "salary_cap", cap) or cap) \
                    - total_cap_charge(club)
                if room >= charge:
                    buyers.append((room, club))
            if not buyers:
                continue
            buyers.sort(key=lambda rc: -rc[0])
            buyer = buyers[0][1]
            # Return: buyer's latest available pick next draft
            # (round 4+ preferred; never their 1st).
            pick = None
            for rnd in (7, 6, 5, 4, 3, 2):
                for cand in (buyer.draft_picks.get(season_year + 1)
                             or []):
                    if cand.round == rnd and cand.can_be_traded():
                        pick = cand
                        break
                if pick is not None:
                    break
            team.remove_player(player)
            buyer.add_player(player, "ahl")
            if pick is not None:
                buyer.draft_picks[pick.year].remove(pick)
                pick.traded_from = buyer.team_name
                pick.current_team = team.team_name
                team.draft_picks.setdefault(pick.year, []).append(pick)
            trades.append({
                "player": "%s %s" % (player.first_name,
                                     player.last_name),
                "to": buyer.team_name,
                "return_pick": ("%d round %d" % (pick.year, pick.round)
                                if pick is not None else None)})
            flipped = True
            break
        if not flipped:
            break
    # Roster-for-cheap-body swaps: keep 23 dressed while shedding cap.
    guard = 0
    while total_cap_charge(team) > cap and guard < 10:
        guard += 1
        worst = min(team.roster,
                    key=lambda p: player_expansion_dict(p)["value"]
                    / max(1.0, float(getattr(p.contract, "salary", 0)
                                     or 0)))
        worst_charge = total_cap_charge(team)
        swapped = False
        for club in sorted(nhl_teams(league),
                           key=lambda c: -(int(getattr(c, "salary_cap", cap) or cap)
                                           - total_cap_charge(c))):
            if (club is team or _human_club(club)
                    or not getattr(club, "ahl_roster", None)):
                continue
            cheap = min(club.ahl_roster,
                        key=lambda p: float(getattr(p.contract, "salary", 0) or 0))
            room = int(getattr(club, "salary_cap", cap) or cap) - total_cap_charge(club)
            # Buyer absorbs worst (farm charge) and sends cheap body up.
            if room < minor_league_cap_charge(worst):
                continue
            if float(getattr(cheap.contract, "salary", 0) or 0) >= \
                    float(getattr(worst.contract, "salary", 0) or 0):
                continue
            team.remove_player(worst)
            club.add_player(worst, "ahl")
            club.remove_player(cheap)
            team.add_player(cheap)
            trades.append({
                "player": "%s %s" % (worst.first_name, worst.last_name),
                "to": club.team_name,
                "return_pick": "cheap body %s %s" % (cheap.first_name,
                                                     cheap.last_name)})
            swapped = True
            break
        if not swapped or total_cap_charge(team) >= worst_charge:
            break
    # Last resort: demote worst value-per-dollar roster players.
    while len(team.roster) > 20 and total_cap_charge(team) > cap:
        worst = min(team.roster,
                    key=lambda p: player_expansion_dict(p)["value"]
                    / max(1.0, float(getattr(p.contract, "salary", 0)
                                     or 0)))
        team.remove_player(worst)
        team.add_player(worst, "ahl")
        trades.append({"player": "%s %s" % (worst.first_name,
                                            worst.last_name),
                       "to": "farm (cap demotion)",
                       "return_pick": None})
    return trades


def _cap_report(team):
    try:
        from salary_cap_system import total_cap_charge, floor_space
        charge = int(total_cap_charge(team))
        return {"cap_charge": charge, "cap": int(team.salary_cap),
                "cap_space": int(team.salary_cap) - charge,
                "floor_space": int(floor_space(team))}
    except Exception:
        return {"cap_charge": int(getattr(team, "payroll", 0) or 0),
                "cap": int(getattr(team, "salary_cap", 0) or 0),
                "cap_space": 0, "floor_space": 0}


def execute_expansion(league, specs, scheme=None, games_per_team=None,
                      overrides=None, regenerate_schedule=True,
                      current_date=None):
    """Run the expansion draft and add the club(s) NOW.

    Caller is responsible for timing (see ``run_expansion``); this
    refuses a live regular season. Returns a result dict with picks,
    cap reports and post-regeneration schedule integrity."""
    if season_underway(league):
        raise ValueError(
            "Regular season is underway; expansion must wait for the "
            "offseason (queue it instead of forcing it mid-season)")
    _pending = expansion_state(league).get("pending")
    if _pending:
        # Executing a DIFFERENT plan while one is queued would leave
        # the queued club to spring at rollover unannounced. The
        # apply_pending path executes the queued specs themselves.
        _queued = {sp.get("team_name") for sp in _pending.get("specs") or []}
        _now = {"%s %s" % (str(sp.get("city") or "").strip(),
                           str(sp.get("name") or "").strip())
                for sp in specs or []}
        if _queued != _now:
            raise ValueError(
                "An expansion is already queued for the next rollover; "
                "cancel it before executing another")
    plan = plan_expansion(league, specs, scheme, games_per_team)
    if not plan["ok"]:
        raise ValueError("Expansion plan invalid: "
                         + "; ".join(plan["errors"]))
    specs, scheme, games = plan["specs"], plan["scheme"], \
        plan["games_per_team"]
    existing = nhl_teams(league)
    protections, pool, protection_report = build_protection_lists(
        league, scheme, overrides)
    drafts = ce.run_expansion_draft(pool, num_expansion_teams=len(specs))

    from game_classes import Team
    cap = _league_cap(league)
    season_year = int(getattr(league, "season_year", date.today().year))
    results = []
    entry_draft_year = season_year + 1
    for spec_index, (spec, draft) in enumerate(zip(specs, drafts)):
        team = Team(spec["team_name"], spec["city"], spec["division"],
                    spec["conference"])
        team.league_name = NHL
        team.salary_cap = cap
        # First entry draft is pinned top-3 (draft_lottery rule);
        # the history record below is the persisted source of truth,
        # this stamp is the fast path.
        team.expansion_entry_draft_year = entry_draft_year
        # League.add_team stamps the standings row + staff backfill.
        if hasattr(league, "add_team"):
            league.add_team(team)
        else:
            league.teams.append(team)
            league.standings[team.team_name] = {
                "W": 0, "L": 0, "OTL": 0, "Points": 0}
        picks = []
        by_name = {t.team_name: t for t in existing}
        for pick in draft:
            player = pick["player"]["_player"]
            source = by_name[pick["team"]]
            # Lineup / captaincy cleanup on the losing club.
            lineup = getattr(source, "lineup", None) or {}
            for slot in [s for s, p in lineup.items() if p is player]:
                del lineup[slot]
            source.remove_player(player)
            player.captaincy = ""
            team.add_player(player, "roster")
            picks.append({"from": pick["team"],
                          "player": "%s %s" % (player.first_name,
                                               player.last_name),
                          "player_id": player.id,
                          "position": _player_position(player),
                          "overall": pick["player"]["overall"],
                          "salary": pick["player"]["salary"]})
        demoted = _trim_expansion_roster(team, cap)
        surplus_trades = _flip_surplus_for_cap(league, team, cap)
        # Captaincy: most respected veteran wears the C.
        skaters = [p for p in team.roster
                   if _player_position(p) != "G"]
        skaters.sort(key=lambda p: -(float(getattr(p, "leadership", 0)
                                           or 0)
                                     + float(getattr(p, "age", 0) or 0)))
        for i, p in enumerate(skaters[:3]):
            p.captaincy = "C" if i == 0 else "A"
        # Entry-draft picks: seven drafts out, like every other club.
        pick_years = [season_year + 1 + i for i in range(7)]
        team.initialize_draft_picks(pick_years)
        n_teams = len(nhl_teams(league))
        # Pinned slot in the first draft: #3 (or #2/#3 for two
        # clubs) in every round until the lottery/draft order sets
        # the exact round-1 slot. Later drafts: mid-round placeholder.
        pinned_slot = 3 - len(specs) + 1 + spec_index \
            if len(specs) > 1 else 3
        for pick_year, year_picks in team.draft_picks.items():
            for pick in year_picks:
                slot = pinned_slot if pick_year == entry_draft_year \
                    else n_teams // 2
                pick.overall_pick = (pick.round - 1) * n_teams + slot
        # AHL affiliate shell (farm list is the roster source of truth).
        affiliate = Team(spec["affiliate_name"], spec["city"],
                         "Unknown", "Unknown")
        affiliate.league_name = AHL
        affiliate.league_level = 2
        affiliate.parent_team = team
        team.affiliate_team = affiliate
        league.add_team(affiliate)      # standings row and staff too
        results.append({
            "team": team.team_name, "city": spec["city"],
            "division": spec["division"],
            "conference": spec["conference"],
            "affiliate": spec["affiliate_name"],
            "picks": picks,
            "roster_size": len(team.roster),
            "farm_size": len(team.ahl_roster),
            "demoted": ["%s %s" % (p.first_name, p.last_name)
                        for p in demoted],
            "surplus_trades": surplus_trades,
            "cap": _cap_report(team),
            "draft_pick_years": pick_years,
            "entry_draft_year": entry_draft_year,
            "lottery_pinned_top3": True,
        })

    # Standings backfill for every NHL club (migration safety).
    standings = getattr(league, "standings", None)
    if isinstance(standings, dict):
        for t in nhl_teams(league):
            standings.setdefault(t.team_name,
                                 {"W": 0, "L": 0, "OTL": 0, "Points": 0})
    _sync_commissioner_structure(league)

    integrity = None
    schedule_error = None
    league.season_games_count = games
    if regenerate_schedule:
        try:
            league.generate_schedule(season_year=season_year)
            integrity = schedule_integrity(
                league.schedule, nhl_teams(league), games)
        except Exception as exc:
            # The clubs already exist and players have moved: raising
            # here left pending set + no history, so every rollover
            # retry died on "team name already exists" and expansion
            # was permanently stuck. Record the failure, keep the
            # expansion, let the next schedule build heal the slate.
            schedule_error = str(exc)
        # AHL slate must include the new affiliate(s).
        try:
            import ahl_league
            ahl_league.generate_ahl_schedule(league)
        except Exception:
            pass

    record = {"season_year": season_year,
              "entry_draft_year": entry_draft_year,
              # The game's date; the season says when if nobody gave one.
              "date": str(current_date or f"{season_year}-07-01")[:10],
              "scheme": scheme, "games_per_team": games,
              "teams": [{k: v for k, v in r.items() if k != "picks"}
                        for r in results],
              "picks": {r["team"]: r["picks"] for r in results}}
    state = expansion_state(league)
    state["history"].append(record)
    state["pending"] = None
    return {"ok": True, "queued": False, "plan": plan,
            "protections": protection_report, "results": results,
            "schedule_integrity": integrity,
            "schedule_error": schedule_error, "record": record}


def queue_expansion(league, specs, scheme=None, games_per_team=None,
                    overrides=None):
    """Store an expansion plan to apply at the next schedule build
    (season rollover). Validates now so the offseason cannot fail on
    a plan that was never legal."""
    if expansion_state(league).get("pending"):
        # Never silently replace a queued plan (the first club would
        # vanish with no trace). Cancel explicitly first.
        raise ValueError(
            "An expansion is already queued for the next rollover; "
            "cancel it before queueing another")
    plan = plan_expansion(league, specs, scheme, games_per_team)
    if not plan["ok"]:
        raise ValueError("Expansion plan invalid: "
                         + "; ".join(plan["errors"]))
    # Protection lists are rebuilt at execution (rosters will have
    # changed); overrides are stored by player id and re-validated then.
    expansion_state(league)["pending"] = {
        "specs": plan["specs"], "scheme": plan["scheme"],
        "games_per_team": plan["games_per_team"],
        "overrides": {k: list(v) for k, v in (overrides or {}).items()},
        "queued_season_year": int(getattr(league, "season_year", 0) or 0),
    }
    return {"ok": True, "queued": True, "plan": plan}


def cancel_pending_expansion(league):
    """Drop a queued expansion plan. Returns the cancelled plan/None."""
    state = expansion_state(league)
    pending = state.get("pending")
    state["pending"] = None
    return pending


def apply_pending_expansion(league):
    """Hook for League.generate_schedule: apply a queued expansion
    before the new slate is built. Returns result or None. The caller
    regenerates the schedule, so execution here must not."""
    pending = expansion_state(league).get("pending")
    if not pending:
        return None
    if season_underway(league):
        return None  # still mid-season; keep waiting for rollover
    return execute_expansion(
        league, pending["specs"], pending.get("scheme"),
        pending.get("games_per_team"), pending.get("overrides"),
        regenerate_schedule=False)


def run_expansion(league, specs, mode="auto", scheme=None,
                  games_per_team=None, overrides=None,
                  current_date=None):
    """Commissioner entry point.

    mode="auto": execute now in the offseason/preseason, queue when
    the regular season is underway. mode="immediate": execute or
    raise. mode="queue": always queue for the next rollover."""
    if mode == "queue" or (mode == "auto" and season_underway(league)):
        return queue_expansion(league, specs, scheme, games_per_team,
                               overrides)
    if mode not in ("auto", "immediate"):
        raise ValueError("Unknown expansion mode %r" % (mode,))
    return execute_expansion(league, specs, scheme, games_per_team,
                             overrides, current_date=current_date)


# ---------------------------------------------------------------------------
# Relocation
# ---------------------------------------------------------------------------

def rename_everywhere(roots, old, new):
    """Replace a club's name wherever it is stored whole: as a value, as a
    key, or as part of a "one|other" pair, in everything ``roots`` holds.

    Much of the game files things under club names, in more places than a
    list here could keep up with. Text that only mentions the club (news,
    mail) is left as it was written."""
    import types
    plain = (str, int, float, bool, bytes, type(None), type,
             types.ModuleType, types.FunctionType, types.MethodType,
             types.BuiltinFunctionType)
    seen, todo = set(), list(roots)

    def swap(value):
        if isinstance(value, str):
            if value == old:
                return new
            if "|" in value and len(value) < 300:
                parts = value.split("|")
                if old in parts:
                    return "|".join(new if p == old else p for p in parts)
            return value
        if isinstance(value, (tuple, frozenset)):
            items = [swap(v) for v in value]
            if any(a is not b for a, b in zip(items, value)):
                return (type(value)(*items) if hasattr(value, "_fields")
                        else type(value)(items))
        return value

    while todo:
        thing = todo.pop()
        if isinstance(thing, plain) or id(thing) in seen:
            continue
        seen.add(id(thing))
        if isinstance(thing, dict):
            rows = [(k, v, swap(k), swap(v)) for k, v in thing.items()]
            if any(a is not k for k, _v, a, _b in rows):
                # Same order as before, under the new key.
                thing.clear()
                thing.update((a, b) for _k, _v, a, b in rows)
            else:
                for k, v, _a, b in rows:
                    if b is not v:
                        thing[k] = b
            todo.extend(k for k in thing if not isinstance(k, plain))
            todo.extend(thing.values())
        elif isinstance(thing, list):
            for i, v in enumerate(thing):
                b = swap(v)
                if b is not v:
                    thing[i] = b
            todo.extend(thing)
        elif isinstance(thing, set):
            if old in thing:
                thing.discard(old)
                thing.add(new)
            todo.extend(thing)
        elif isinstance(thing, (tuple, frozenset)):
            todo.extend(thing)
        elif type(thing).__module__.partition(".")[0] in (
                "PySide6", "shiboken6", "threading", "_thread", "logging",
                "random", "socket", "datetime", "enum", "tkinter",
                "native_ui", "multiplayer", "queue"):
            continue
        elif hasattr(thing, "__dict__"):
            todo.append(vars(thing))
        elif hasattr(thing, "__iter__") and hasattr(thing, "append"):
            for i, v in enumerate(thing):       # deque
                b = swap(v)
                if b is not v:
                    thing[i] = b
            todo.extend(thing)


def relocate_live(league, team_name, new_city, new_name=None,
                  to_conference=None, to_division=None, game=None):
    """Relocate/rename a live club, updating name-keyed state: the
    league's, and the career's too when ``game`` is given."""
    if getattr(game, "mp_host", None) is not None \
            or getattr(game, "mp_client", None) is not None:
        raise ValueError("Clubs can't be moved or renamed during a "
                         "multiplayer game: the managers' seats go by club "
                         "name.")
    settings = commissioner_settings(league)
    if not settings.relocation_enabled:
        raise ValueError("Relocation is disabled in commissioner settings")
    team = next((t for t in nhl_teams(league)
                 if t.team_name == team_name), None)
    if team is None:
        raise ValueError("No NHL team named %r" % (team_name,))
    nickname = new_name or _nickname(team)
    new_team_name = "%s %s" % (str(new_city).strip(), nickname)
    if any(t is not team and t.team_name.lower() == new_team_name.lower()
           for t in getattr(league, "teams", [])):
        raise ValueError("Team name %r already exists" % new_team_name)
    structure, result = ce.relocate_team(
        structure_from_league(league), team_name, new_city,
        new_name=nickname, new_id=new_team_name,
        to_conference=to_conference, to_division=to_division,
        allow_imbalance=settings.allow_imbalance)
    if structure is None:
        raise ValueError("Relocation invalid: " + "; ".join(result.errors))

    old_name = team.team_name
    team.city = str(new_city).strip()
    team.team_name = new_team_name
    if to_conference:
        team.conference = to_conference
    if to_division:
        team.division = to_division

    standings = getattr(league, "standings", None) or {}
    if old_name in standings:
        standings[new_team_name] = standings.pop(old_name)
    standings.setdefault(new_team_name,
                         {"W": 0, "L": 0, "OTL": 0, "Points": 0})
    affiliate = getattr(team, "affiliate_team", None)
    earlier = [dict(r) for r in expansion_state(league)["relocations"]]
    rename_everywhere([league] + ([game] if game is not None else []),
                      old_name, new_team_name)
    # What earlier moves were called at the time stays.
    expansion_state(league)["relocations"][:] = earlier
    _sync_commissioner_structure(league)
    record = {"from": old_name, "to": new_team_name,
              "conference": team.conference, "division": team.division,
              "season_year": int(getattr(league, "season_year", 0) or 0),
              "mid_season": season_underway(league)}
    expansion_state(league)["relocations"].append(record)
    return {"ok": True, "record": record,
            "warnings": list(result.warnings) + (
                ["Division move takes effect immediately, including "
                 "playoff grouping"] if to_division
                and record["mid_season"] else []),
            "affiliate": getattr(affiliate, "team_name", None)}


# ---------------------------------------------------------------------------
# Save migration
# ---------------------------------------------------------------------------

def migrate_expansion_state(league):
    """Backfill expansion-era state on load. Idempotent, never raises.

    Old saves: no expansion ledger, 32 clubs -- standings backfill and
    structure sync only. Expansion saves: re-link AHL affiliates by
    the names recorded in history (parent_team is not serialized),
    ensure standings rows, keep any pending plan for rollover."""
    report = {"standings_added": [], "affiliates_linked": [],
              "pending": False}
    try:
        state = expansion_state(league)
        report["pending"] = bool(state.get("pending"))
        standings = getattr(league, "standings", None)
        if not isinstance(standings, dict):
            league.standings = standings = {}
        for t in nhl_teams(league):
            if t.team_name not in standings:
                standings[t.team_name] = {"W": 0, "L": 0, "OTL": 0,
                                          "Points": 0}
                report["standings_added"].append(t.team_name)
        by_name = {t.team_name: t for t in getattr(league, "teams", [])}
        renamed = {r.get("from"): r.get("to")
                   for r in state.get("relocations") or []}
        for record in state.get("history") or []:
            for entry in record.get("teams") or []:
                club = by_name.get(entry.get("team")) or by_name.get(
                    renamed.get(entry.get("team")))
                farm = by_name.get(entry.get("affiliate"))
                if club is not None and farm is not None:
                    farm.parent_team = club
                    club.affiliate_team = farm
                    report["affiliates_linked"].append(farm.team_name)
                if club is not None:
                    entry_year = entry.get("entry_draft_year") or \
                        record.get("entry_draft_year")
                    if entry_year is None:
                        try:
                            entry_year = int(record.get("season_year")) + 1
                        except (TypeError, ValueError):
                            entry_year = None
                    if entry_year:
                        club.expansion_entry_draft_year = int(entry_year)
        _sync_commissioner_structure(league)
    except Exception as exc:
        report["error"] = str(exc)
    return report
