# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Decision journal + retrospective audit + homegrown tracking.

One plain-data ledger on the league (``league.decision_journal``,
list of dicts, save/load safe like ``league.draft_history``) recording
the decisions a front office actually makes -- trades, draft picks,
signings/extensions, GM->coach role requests -- with provenance
(which funnel recorded it, who acted) and context (the player's
age/OVR/potential/contract and cumulative production AT the time).

Years later the same entries are audited against what actually
happened since: production delta from the decision-day snapshot,
traded picks resolved to the player eventually drafted with them,
verdicts with the arithmetic shown.  Nothing here re-simulates or
invents numbers: every audit figure is (current cumulative) minus
(snapshot cumulative), where cumulative = sealed season_history
stints + the live season line.

Funnels that hold no league reference (coach requests, some RFA
signings) record onto ``team._journal_pending``; ``drain_pending``
merges those into the league ledger (screen refresh + save both
drain, so nothing is lost).  Old saves backfill from the existing
``league.draft_history`` / ``gm.trade_history`` with provenance
``backfill`` -- clearly labelled, never passed off as live capture.
"""
import math
from typing import Any, Dict, List, Optional

KINDS = ("trade", "draft", "signing", "coach")
_MAX_ENTRIES = 14000  # ~224 picks/yr + deals: 40+ seasons of headroom


# ----------------------------------------------------------------------
# small helpers
# ----------------------------------------------------------------------
def _s(v):
    return str(v or "")


def _i(v, default=0):
    try:
        return int(v)
    except Exception:
        return default


def _pos(p):
    pp = getattr(p, "primary_position", None)
    v = getattr(pp, "value", pp)
    return _s(v)


def _ovr(p):
    try:
        fn = getattr(p, "overall_rating", None)
        if callable(fn):
            v = float(fn() or 0)
            if v:
                return int(round(v))
    except Exception:
        pass
    try:
        v = float(getattr(p, "overall", 0) or 0)
        return int(round(v * 100)) if 0 < v <= 1.5 else int(round(v))
    except Exception:
        return 0


def _is_human(team):
    """Run by a person: the local user or a multiplayer client."""
    from game_classes import is_human_managed
    return bool(is_human_managed(team))


def _is_goalie(p):
    from position_utils import is_goalie as _shared_is_goalie
    return _shared_is_goalie(p)


def cumulative(player) -> Dict[str, int]:
    """Career-to-date production: sealed stints + live season line."""
    tot = {"gp": 0, "g": 0, "a": 0, "w": 0, "l": 0, "so": 0,
           "sv": 0, "sa": 0, "ga": 0}
    for st in getattr(player, "season_history", None) or []:
        if not isinstance(st, dict):
            continue
        for k in tot:
            tot[k] += _i(st.get(k, 0))
    st = getattr(player, "stats", None)
    if st is not None:
        tot["gp"] += _i(getattr(st, "games_played", 0))
        tot["g"] += _i(getattr(st, "goals", 0))
        tot["a"] += _i(getattr(st, "assists", 0))
        tot["w"] += _i(getattr(st, "wins", 0))
        tot["l"] += _i(getattr(st, "losses", 0))
        tot["so"] += _i(getattr(st, "shutouts", 0))
        tot["sv"] += _i(getattr(st, "saves", 0))
        tot["sa"] += _i(getattr(st, "shots_against", 0))
        tot["ga"] += _i(getattr(st, "goals_against", 0))
    tot["pts"] = tot["g"] + tot["a"]
    return tot


def snapshot_player(player) -> Dict[str, Any]:
    c = getattr(player, "contract", None)
    return {
        "age": _i(getattr(player, "age", 0)),
        "pos": _pos(player),
        "ovr": _ovr(player),
        "pot": _s(getattr(player, "potential_grade", "")),
        "aav": _i(getattr(c, "salary", 0) or getattr(player, "salary", 0)),
        "years_left": _i(getattr(c, "years_remaining", 0)),
        "cum": cumulative(player),
    }


def player_asset(player, direction="in") -> Dict[str, Any]:
    return {
        "type": "player",
        "direction": direction,
        "name": _s(getattr(player, "full_name", None)
                   or getattr(player, "name", "?")),
        "player_id": _s(getattr(player, "id", "")),
        "snap": snapshot_player(player),
    }


def pick_asset(pick, direction="in") -> Dict[str, Any]:
    year = _i(getattr(pick, "year", 0))
    rnd = _i(getattr(pick, "round", 0))
    orig = _s(getattr(pick, "original_team", ""))
    overall = _i(getattr(pick, "projected_overall", 0)) or \
        _i(getattr(pick, "overall_pick", 0))
    label = f"{year} R{rnd}"
    if orig:
        label += f" ({orig})"
    if getattr(pick, "protection", ""):
        label += f" [{pick.protection} protected]"
    return {
        "type": "pick",
        "direction": direction,
        "name": label,
        "player_id": "",
        "pick": {"year": year, "round": rnd, "original_team": orig,
                 "overall_est": overall,
                 "protection": _s(getattr(pick, "protection", ""))},
        "snap": {},
    }


def _asset_of(obj, direction):
    # DraftPick has year/round/original_team and no full_name.
    if hasattr(obj, "original_team") and hasattr(obj, "round") \
            and not hasattr(obj, "full_name"):
        return pick_asset(obj, direction)
    return player_asset(obj, direction)


# ----------------------------------------------------------------------
# storage
# ----------------------------------------------------------------------
def _league_of(anchor):
    if anchor is None:
        return None
    if hasattr(anchor, "teams"):
        return anchor
    lg = getattr(anchor, "league", None)
    if lg is not None and hasattr(lg, "teams"):
        return lg
    gm = getattr(anchor, "game_manager", None)
    if gm is not None:
        return _league_of(gm)
    return None


def journal_list(league) -> List[Dict[str, Any]]:
    j = getattr(league, "decision_journal", None)
    if not isinstance(j, list):
        j = []
        try:
            league.decision_journal = j
        except Exception:
            pass
    return j


def drain_pending(league) -> int:
    """Merge team-level pending entries (league-less funnels)."""
    if league is None:
        return 0
    moved = 0
    j = journal_list(league)
    seen = {e.get("dedup_key") for e in j if e.get("dedup_key")}
    for team in getattr(league, "teams", None) or []:
        pend = getattr(team, "_journal_pending", None)
        if not isinstance(pend, list) or not pend:
            continue
        for e in pend:
            if e.get("dedup_key") and e["dedup_key"] in seen:
                continue
            e["id"] = (max([_i(x.get("id")) for x in j], default=0) + 1)
            j.append(e)
            moved += 1
        team._journal_pending = []
    return moved


def record(anchor, kind, *, date="", season=0, team="", other_team="",
           actor="", title="", detail="", assets=None, context=None,
           dedup_key="") -> Optional[Dict[str, Any]]:
    """Append one entry. ``anchor``: league, gm/app, or team (pending).
    Never raises -- a journal failure must not break the decision."""
    try:
        entry = {
            "id": 0,
            "kind": kind if kind in KINDS else "trade",
            "date": _s(date)[:10],
            "season": _i(season),
            "team": _s(team),
            "other_team": _s(other_team),
            "actor": _s(actor),
            "title": _s(title),
            "detail": _s(detail),
            "assets": list(assets or []),
            "context": dict(context or {}),
            "dedup_key": _s(dedup_key),
        }
        league = _league_of(anchor)
        if league is not None:
            j = journal_list(league)
            if dedup_key and any(e.get("dedup_key") == dedup_key
                                 for e in j):
                return None
            entry["id"] = max([_i(e.get("id")) for e in j],
                              default=0) + 1
            j.append(entry)
            if len(j) > _MAX_ENTRIES:
                del j[:len(j) - _MAX_ENTRIES]
            return entry
        if anchor is not None and hasattr(anchor, "team_name"):
            pend = getattr(anchor, "_journal_pending", None)
            if not isinstance(pend, list):
                pend = []
                anchor._journal_pending = pend
            if dedup_key and any(e.get("dedup_key") == dedup_key
                                 for e in pend):
                return None
            pend.append(entry)
            return entry
    except Exception:
        pass
    return None


def entries(league, kind=None, team=None) -> List[Dict[str, Any]]:
    drain_pending(league)
    out = [e for e in journal_list(league) if isinstance(e, dict)]
    if kind:
        out = [e for e in out if e.get("kind") == kind]
    if team:
        out = [e for e in out
               if team in (e.get("team"), e.get("other_team"))]
    out.sort(key=lambda e: (e.get("date") or "", _i(e.get("season")),
                            _i(e.get("id"))))
    return out


# ----------------------------------------------------------------------
# recorders (called from the real funnels)
# ----------------------------------------------------------------------
def _season_of(league, date=""):
    """The season a move belongs to: its own date, else the one running."""
    d = _s(date)
    if len(d) >= 7 and d[:4].isdigit():
        # Oct-Jun season labelled by its starting year in this game;
        # Jul-Sep belongs to the season about to start.
        yr, mo = int(d[:4]), int(d[5:7] or 1)
        return yr if mo >= 7 else yr - 1
    return _i(getattr(league, "season_year", 0))


def record_trade(league, team_a, team_b, a_assets, b_assets,
                 date_str="", summary="", retention=None,
                 retention_legs=None):
    """team_a gave a_assets, received b_assets (execute_trade shape)."""
    if league is None:
        return None
    a_name = _s(getattr(team_a, "team_name", team_a))
    b_name = _s(getattr(team_b, "team_name", team_b))
    assets = ([_asset_of(x, "out") for x in a_assets or []]
              + [_asset_of(x, "in") for x in b_assets or []])
    ctx = {"source": "trade_engine.execute_trade",
           "perspective": a_name}
    if retention:
        ctx["retention"] = {str(k): float(v)
                            for k, v in dict(retention).items()}
    if retention_legs:
        # PD-21: every retention leg on the contract, audit-visible.
        ctx["retention_legs"] = {
            str(k): [dict(x) for x in (v or []) if isinstance(x, dict)]
            for k, v in dict(retention_legs).items()}
    for t, key in ((team_a, "record_a"), (team_b, "record_b")):
        w = _i(getattr(t, "wins", 0)); l = _i(getattr(t, "losses", 0))
        otl = _i(getattr(t, "ot_losses", 0))
        if w or l or otl:
            ctx[key] = f"{w}-{l}-{otl}"
    human = _is_human(team_a) or _is_human(team_b)
    return record(
        league, "trade", date=date_str,
        season=_season_of(league, date_str), team=a_name,
        other_team=b_name, actor="user" if human else "ai",
        title=f"{a_name} ⇄ {b_name}",
        detail=summary, assets=assets, context=ctx)


def record_draft_class(league, draft_year, picks_made):
    """All picks of one entry draft. Idempotent per year: re-persist
    replaces that year's draft entries instead of duplicating."""
    if league is None:
        return 0
    year = _i(draft_year)
    j = journal_list(league)
    j[:] = [e for e in j if not (e.get("kind") == "draft"
                                 and _i(e.get("season")) == year
                                 and e.get("context", {}).get("source")
                                 == "draft_night.persist_draft_grades")]
    n = 0
    for team_name, overall, p in picks_made or []:
        ov = _i(overall)
        # Stamped from the real number of clubs by persist_draft_grades.
        clubs = len({t for t, _o, _p in picks_made}) or 32
        rnd = (_i(getattr(p, "draft_round", 0)) or (ov - 1) // clubs + 1) \
            if ov else 0
        asset = player_asset(p, "in")
        asset["pick"] = {"year": year, "round": rnd,
                         "original_team": _s(team_name),
                         "overall_est": ov, "protection": ""}
        e = record(
            league, "draft", date=f"{year}-06-30", season=year,
            team=_s(team_name), actor="league",
            title=f"#{ov} {asset['name']}",
            detail=(f"{team_name} select {asset['name']} "
                    f"({asset['snap'].get('pos', '')}, "
                    f"age {asset['snap'].get('age', '?')}) "
                    f"#{ov} overall, round {rnd}."),
            assets=[asset],
            context={"source": "draft_night.persist_draft_grades",
                     "overall": ov, "round": rnd},
            dedup_key=f"draft:{year}:{ov}")
        n += 1 if e else 0
    return n


def record_signing(anchor, team, player, aav, years, *, date="",
                   season=0, source="", extension=False, asking=0,
                   actor=""):
    tname = _s(getattr(team, "team_name", team))
    pname = _s(getattr(player, "full_name", "?"))
    league = _league_of(anchor)
    if not season and league is not None:
        season = _season_of(league, date)
    ctx = {"source": source or "signing", "aav": _i(aav),
           "years": _i(years), "extension": bool(extension)}
    if asking:
        ctx["asking"] = _i(asking)
    verb = "extend" if extension else "sign"
    return record(
        anchor if league is not None else team, "signing", date=date,
        season=season, team=tname,
        actor=actor or ("user" if _is_human(team) else "ai"),
        title=f"{tname} {verb} {pname}",
        detail=f"{pname}: ${_i(aav):,}/yr × {_i(years)}y"
               + (f" (ask ${_i(asking):,})" if asking else ""),
        assets=[player_asset(player, "in")], context=ctx)


def record_coach_request(anchor, team, coach, player, role, listened,
                         probability=None, *, date="", season=0,
                         source="coach_role_requests.request_role"):
    tname = _s(getattr(team, "team_name", team))
    pname = _s(getattr(player, "full_name", "?"))
    cname = _s(getattr(coach, "full_name", "Coach"))
    league = _league_of(anchor)
    if not season and league is not None:
        season = _season_of(league, date)
    ctx = {"source": source, "role": _s(role),
           "listened": bool(listened), "coach": cname}
    role_label = {"top6": "top-six", "top_pair": "top pair",
                  "pp1": "PP1", "pp2": "PP2", "pk": "penalty kill",
                  "shelter": "sheltered minutes",
                  "scratch": "healthy scratch"}.get(_s(role), _s(role))
    if probability is not None:
        ctx["probability"] = round(float(probability), 3)
    return record(
        anchor if league is not None else team, "coach", date=date,
        season=season, team=tname,
        actor="user" if _is_human(team) else "ai",
        title=f"{tname}: {role_label} for {pname} — "
              f"{'agreed' if listened else 'refused'}",
        detail=f"GM asked {cname} for {role_label} usage for {pname}; "
               f"coach {'agreed' if listened else 'refused'}.",
        assets=[player_asset(player, "in")], context=ctx)


# ----------------------------------------------------------------------
# backfill for saves that predate the journal
# ----------------------------------------------------------------------
def ensure_backfill(league, gm=None) -> int:
    """Synthesize entries from draft_history / trade_history once.
    Provenance is explicit (context.source='backfill:...')."""
    if league is None:
        return 0
    drain_pending(league)
    added = 0
    have_draft_years = {_i(e.get("season")) for e in journal_list(league)
                        if e.get("kind") == "draft"}
    for year_s, rows in (getattr(league, "draft_history", None)
                         or {}).items():
        year = _i(year_s)
        if not year or year in have_draft_years:
            continue
        for r in rows or []:
            if not isinstance(r, dict):
                continue
            ov = _i(r.get("overall"))
            asset = {"type": "player", "direction": "in",
                     "name": _s(r.get("name", "?")),
                     "player_id": _s(r.get("player_id", "")),
                     "pick": {"year": year,
                              "round": _i(r.get("round")),
                              "original_team": _s(r.get("team", "")),
                              "overall_est": ov, "protection": ""},
                     "snap": {"age": _i(r.get("age")), "pos": _s(r.get("pos")),
                              "ovr": 0, "pot": "", "aav": 0,
                              "years_left": 0, "cum": {}}}
            if record(league, "draft", date=f"{year}-06-30",
                      season=year, team=_s(r.get("team", "")),
                      actor="league",
                      title=f"#{ov} {asset['name']}",
                      detail=f"{r.get('team', '')} select "
                             f"{asset['name']} #{ov} overall "
                             f"(backfilled from draft history).",
                      assets=[asset],
                      context={"source": "backfill:draft_history",
                               "overall": ov,
                               "round": _i(r.get("round"))},
                      dedup_key=f"draft:{year}:{ov}"):
                added += 1
    for tr in getattr(gm, "trade_history", None) or []:
        date = _s(getattr(tr, "date", ""))[:10]
        a, b = _s(getattr(tr, "team_a", "")), _s(getattr(tr, "team_b", ""))
        summary = _s(getattr(tr, "summary", ""))
        if not a or summary.startswith("BLOCKED"):
            continue
        key = f"backfill-trade:{date}:{a}:{b}:{summary[:60]}"
        assets = ([{"type": "player", "direction": "out", "name": _s(x),
                    "player_id": "", "snap": {}}
                   for x in getattr(tr, "a_gave", []) or []]
                  + [{"type": "player", "direction": "in", "name": _s(x),
                      "player_id": "", "snap": {}}
                     for x in getattr(tr, "b_gave", []) or []])
        if record(league, "trade", date=date,
                  season=_season_of(league, date), team=a, other_team=b,
                  actor="user", title=f"{a} ⇄ {b}", detail=summary,
                  assets=assets,
                  context={"source": "backfill:trade_history",
                           "perspective": a},
                  dedup_key=key):
            added += 1
    return added


# ----------------------------------------------------------------------
# player index + audit
# ----------------------------------------------------------------------
def player_index(league, gm=None):
    """player_id -> (player, team_name, pool). Also name -> [ids]."""
    by_id, by_name = {}, {}
    pools = []
    for t in getattr(league, "teams", None) or []:
        tname = _s(getattr(t, "team_name", ""))
        for pool in ("roster", "ahl_roster", "prospects"):
            for p in getattr(t, pool, None) or []:
                pools.append((p, tname, pool))
    for src in (league, gm):
        for pool in ("free_agents", "draft_prospects"):
            for p in getattr(src, pool, None) or []:
                pools.append((p, _s(getattr(p, "team_name", "")), pool))
    for p, tname, pool in pools:
        pid = _s(getattr(p, "id", ""))
        if pid and pid not in by_id:
            by_id[pid] = (p, tname, pool)
            by_name.setdefault(
                _s(getattr(p, "full_name", "")), []).append(pid)
    return by_id, by_name


def _resolve_asset_player(asset, by_id, by_name):
    pid = _s(asset.get("player_id", ""))
    if pid and pid in by_id:
        return by_id[pid]
    ids = by_name.get(_s(asset.get("name", "")), [])
    if len(ids) == 1:
        return by_id[ids[0]]
    return None


def performance_since(asset, player) -> Dict[str, int]:
    now = cumulative(player)
    snap = (asset.get("snap") or {}).get("cum") or {}
    out = {k: now[k] - _i(snap.get(k, 0)) for k in now}
    return out


def _value_score(delta, is_goalie):
    """Transparent production score since the decision.
    Skater: points + 0.25/GP (availability). Goalie: 2/W + SO."""
    if is_goalie:
        return 2.0 * delta.get("w", 0) + 1.0 * delta.get("so", 0) \
            + 0.1 * delta.get("gp", 0)
    return delta.get("pts", 0) + 0.25 * delta.get("gp", 0)


def _fmt_delta(delta, is_goalie):
    if is_goalie:
        sv = (delta["sv"] / delta["sa"]) if delta.get("sa") else 0.0
        return (f"{delta['gp']} GP · {delta['w']}W-{delta['l']}L · "
                f"{delta['so']} SO" + (f" · {sv:.3f} SV%" if sv else ""))
    ppg = (delta["pts"] / delta["gp"]) if delta.get("gp") else 0.0
    return (f"{delta['gp']} GP · {delta['g']}G {delta['a']}A "
            f"{delta['pts']}P" + (f" ({ppg:.2f} P/GP)" if delta["gp"] else ""))


def resolve_pick(league, pick, selecting_team):
    """Best-match the player eventually drafted with a traded pick:
    same year+round, selected by the club that received the pick;
    ties broken by closeness to the projected overall."""
    year, rnd = _i(pick.get("year")), _i(pick.get("round"))
    rows = (getattr(league, "draft_history", None) or {}).get(str(year)) \
        or []
    cands = [r for r in rows if isinstance(r, dict)
             and _i(r.get("round")) == rnd
             and _s(r.get("team")) == _s(selecting_team)]
    if not cands:
        # journal draft entries carry the same facts
        cands = [{"overall": _i(e.get("context", {}).get("overall")),
                  "round": rnd, "team": e.get("team"),
                  "player_id": (e.get("assets") or [{}])[0].get("player_id", ""),
                  "name": (e.get("assets") or [{}])[0].get("name", "?")}
                 for e in journal_list(league)
                 if e.get("kind") == "draft" and _i(e.get("season")) == year
                 and _i(e.get("context", {}).get("round")) == rnd
                 and e.get("team") == selecting_team]
    if not cands:
        return None
    est = _i(pick.get("overall_est"))
    cands.sort(key=lambda r: abs(_i(r.get("overall")) - est))
    return cands[0]


# Expected career GP by overall pick (rough NHL historical curve,
# log-interpolated). Used only as an audit yardstick, labelled as such.
_EXP_GP = [(1, 950), (3, 800), (5, 700), (10, 560), (20, 410),
           (32, 300), (48, 205), (64, 145), (96, 78), (128, 44),
           (160, 26), (192, 16), (224, 10)]


def expected_gp(overall):
    ov = max(1, _i(overall) or 224)
    pts = _EXP_GP
    if ov <= pts[0][0]:
        return float(pts[0][1])
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if ov <= x1:
            f = (math.log(ov) - math.log(x0)) / (math.log(x1) - math.log(x0))
            return y0 * (y1 / y0) ** f
    return float(pts[-1][1])


def audit_entry(entry, league, gm=None, user_team="", _index=None):
    """Retrospective verdict for one journal entry.

    Returns {verdict, grade, perspective, rows, notes} where rows are
    per-asset dicts {name, direction, since_text, score, player_id,
    resolved_name}. Grade is a short label; verdict explains it with
    the numbers. Honest 'too early' / 'unresolved' states included.
    """
    by_id, by_name = _index or player_index(league, gm)
    kind = entry.get("kind")
    team, other = entry.get("team", ""), entry.get("other_team", "")
    perspective = team
    flip = False
    if user_team and other == user_team and team != user_team:
        perspective, flip = user_team, True
    cur_season = _i(getattr(league, "season_year", 0)) or \
        _i(entry.get("season"))
    rows, notes = [], []
    in_score = out_score = 0.0
    pending_picks = 0

    for asset in entry.get("assets") or []:
        direction = asset.get("direction", "in")
        if flip:
            direction = "out" if direction == "in" else "in"
        row = {"name": asset.get("name", "?"), "direction": direction,
               "player_id": asset.get("player_id", ""),
               "since_text": "—", "score": 0.0, "resolved_name": "",
               "snap": asset.get("snap") or {}}
        if asset.get("type") == "pick":
            pick = asset.get("pick") or {}
            selecting = perspective if direction == "in" else \
                (other if not flip else team)
            got = resolve_pick(league, pick, selecting)
            if got is None:
                pending_picks += 1
                row["since_text"] = (f"pick not yet used"
                                     if _i(pick.get("year")) >= cur_season
                                     else "no matching selection on file")
            else:
                row["resolved_name"] = _s(got.get("name", "?"))
                row["player_id"] = _s(got.get("player_id", ""))
                fake = {"snap": {"cum": {}}}
                hit = _resolve_asset_player(
                    {"player_id": row["player_id"],
                     "name": row["resolved_name"]}, by_id, by_name)
                if hit:
                    p = hit[0]
                    delta = performance_since(fake, p)
                    row["since_text"] = (f"→ #{_i(got.get('overall'))} "
                                         f"{row['resolved_name']}: "
                                         + _fmt_delta(delta, _is_goalie(p)))
                    row["score"] = _value_score(delta, _is_goalie(p))
                else:
                    row["since_text"] = (f"→ #{_i(got.get('overall'))} "
                                         f"{row['resolved_name']} "
                                         f"(no longer in league pools)")
        else:
            hit = _resolve_asset_player(asset, by_id, by_name)
            if hit:
                p, now_team, pool = hit
                row["player_id"] = _s(getattr(p, "id", ""))
                delta = performance_since(asset, p)
                row["since_text"] = _fmt_delta(delta, _is_goalie(p)) \
                    + (f" · now {now_team or pool}" if now_team else "")
                row["score"] = _value_score(delta, _is_goalie(p))
            else:
                row["since_text"] = "no longer in league pools"
        if direction == "in":
            in_score += row["score"]
        else:
            out_score += row["score"]
        rows.append(row)

    grade, verdict = "—", ""
    if kind == "trade":
        diff = in_score - out_score
        base = max(in_score, out_score, 1.0)
        if pending_picks and abs(diff) < 0.35 * base:
            grade = "UNRESOLVED"
            verdict = (f"Too close to call while {pending_picks} "
                       f"pick(s) are still unspent: received "
                       f"{in_score:.0f} vs gave {out_score:.0f} "
                       f"(production score since the deal).")
        elif diff > 0.35 * base:
            grade = "WIN"
            verdict = (f"{perspective} are ahead: received "
                       f"{in_score:.0f} vs gave {out_score:.0f} in "
                       f"production since the deal.")
        elif diff < -0.35 * base:
            grade = "LOSS"
            verdict = (f"{perspective} are behind: received "
                       f"{in_score:.0f} vs gave {out_score:.0f} in "
                       f"production since the deal.")
        else:
            grade = "EVEN"
            verdict = (f"Roughly even so far: received {in_score:.0f} "
                       f"vs gave {out_score:.0f} in production since "
                       f"the deal.")
        notes.append("Score = points + 0.25/GP (goalies 2/W + SO), "
                     "counted from the day of the trade.")
    elif kind == "draft":
        ov = _i(entry.get("context", {}).get("overall"))
        elapsed = max(0, cur_season - _i(entry.get("season")))
        exp = expected_gp(ov)
        # Careers mature over ~9 NHL seasons after a development
        # lag year; judge against the share of the expectation that
        # should have arrived by now (a #8 pick 5 years out with
        # ~200 GP is on track, not behind a 450-GP pace).
        matured = exp * min(1.0, max(0, elapsed - 1) / 9.0)
        gp = 0
        if rows:
            hit = _resolve_asset_player(
                {"player_id": rows[0]["player_id"],
                 "name": rows[0]["name"]}, by_id, by_name)
            if hit:
                gp = cumulative(hit[0])["gp"]
        if elapsed < 2:
            grade = "TOO EARLY"
            verdict = (f"Drafted {elapsed} season(s) ago; a #{ov} pick "
                       f"projects to ~{exp:.0f} career GP. "
                       f"Check back in a few years.")
        elif gp >= matured * 1.5 and gp >= 80:
            grade = "STEAL"
            verdict = (f"{gp} NHL GP already vs ~{matured:.0f} expected "
                       f"by now for #{ov} (~{exp:.0f} career).")
        elif gp >= matured * 0.7:
            grade = "ON TRACK"
            verdict = (f"{gp} NHL GP vs ~{matured:.0f} expected by now "
                       f"for #{ov} (~{exp:.0f} career).")
        elif gp > 0:
            grade = "BEHIND"
            verdict = (f"Only {gp} NHL GP vs ~{matured:.0f} expected "
                       f"by now for #{ov} (~{exp:.0f} career).")
        else:
            grade = "BUST (so far)" if elapsed >= 5 else "NO NHL GP YET"
            verdict = (f"No NHL games {elapsed} seasons after being "
                       f"taken #{ov} (~{exp:.0f} career GP projected).")
        # Who went next -- the road not taken.
        nxt = [e for e in journal_list(league)
               if e.get("kind") == "draft"
               and _i(e.get("season")) == _i(entry.get("season"))
               and ov < _i(e.get("context", {}).get("overall")) <= ov + 3]
        for e in sorted(nxt, key=lambda x: _i(x["context"]["overall"])):
            a = (e.get("assets") or [{}])[0]
            hit = _resolve_asset_player(a, by_id, by_name)
            gp_n = cumulative(hit[0])["gp"] if hit else 0
            notes.append(f"Taken next: #{_i(e['context']['overall'])} "
                         f"{a.get('name', '?')} ({e.get('team', '')})"
                         f" — {gp_n} NHL GP.")
    elif kind == "signing":
        ctx = entry.get("context") or {}
        aav, years = _i(ctx.get("aav")), _i(ctx.get("years"))
        elapsed = max(0.0, cur_season - _i(entry.get("season")) + 0.5)
        delta_pts = delta_gp = 0
        d, pos = {}, ""
        if rows:
            hit = _resolve_asset_player(
                {"player_id": rows[0]["player_id"],
                 "name": rows[0]["name"]}, by_id, by_name)
            if hit:
                d = performance_since((entry.get("assets") or [{}])[0],
                                      hit[0])
                delta_pts, delta_gp = d["pts"], d["gp"]
                pos = _pos(hit[0])
        spent = aav * min(elapsed, years or elapsed)
        exp_pts_yr = min(110.0, max(0.0, (aav / 1e6 - 1.0) * 9.0))
        # Points are a forward's job. A defenceman is paid for fewer of
        # them; a goalie is judged on wins.
        unit = "pts"
        if pos == "G":
            unit = "wins"
            delta_pts = _i(d.get("w"))
            exp_pts_yr = min(38.0, max(0.0, (aav / 1e6 - 1.0) * 4.5))
        elif pos in ("LD", "RD", "D"):
            exp_pts_yr *= 0.5
        exp_pts = exp_pts_yr * min(elapsed, years or elapsed)
        if delta_gp == 0:
            grade = "NO RETURN YET"
            verdict = (f"No NHL production since signing "
                       f"(${aav:,}/yr × {years}y).")
        elif exp_pts <= 5:
            grade = "VALUE"
            verdict = (f"{delta_pts} {unit} in {delta_gp} GP on a "
                       f"${aav:,}/yr deal — cheap production.")
        elif delta_pts >= exp_pts * 1.15:
            grade = "GOOD VALUE"
            verdict = (f"{delta_pts} {unit} since signing vs ~{exp_pts:.0f} "
                       f"expected at ${aav:,}/yr "
                       f"(${spent / max(delta_pts, 1):,.0f}/{unit[:-1]}).")
        elif delta_pts >= exp_pts * 0.7:
            grade = "FAIR"
            verdict = (f"{delta_pts} {unit} since signing vs ~{exp_pts:.0f} "
                       f"expected at ${aav:,}/yr "
                       f"(${spent / max(delta_pts, 1):,.0f}/{unit[:-1]}).")
        else:
            grade = "OVERPAY"
            verdict = (f"Only {delta_pts} {unit} since signing vs "
                       f"~{exp_pts:.0f} expected at ${aav:,}/yr "
                       f"(${spent / max(delta_pts, 1):,.0f}/{unit[:-1]}).")
    elif kind == "coach":
        ctx = entry.get("context") or {}
        grade = "AGREED" if ctx.get("listened") else "REFUSED"
        verdict = (f"Coach {grade.lower()} the {ctx.get('role', '')} "
                   f"request. Production since: "
                   + (rows[0]["since_text"] if rows else "—") + ".")
    return {"grade": grade, "verdict": verdict, "perspective": perspective,
            "rows": rows, "notes": notes,
            "in_score": in_score, "out_score": out_score}


# ----------------------------------------------------------------------
# homegrown tracking
# ----------------------------------------------------------------------
def homegrown(league, gm=None, team_name=""):
    """Every player this club drafted: drafted -> development -> NHL.

    Sources merged: journal draft entries for the club, players in
    any pool whose drafted_by matches, retired archive snapshots.
    Timeline events are plain strings with season stamps.
    """
    by_id, by_name = player_index(league, gm)
    found = {}  # player_id or name -> row

    def row_for(pid, name):
        key = pid or f"name:{name}"
        if key not in found:
            found[key] = {"player_id": pid, "name": name, "overall": 0,
                          "draft_year": 0, "pos": "", "status": "",
                          "now_team": "", "gp": 0, "pts": 0, "w": 0,
                          "timeline": []}
        return found[key]

    for e in entries(league, kind="draft", team=team_name):
        if e.get("team") != team_name:
            continue
        a = (e.get("assets") or [{}])[0]
        r = row_for(_s(a.get("player_id", "")), _s(a.get("name", "?")))
        r["overall"] = _i(e.get("context", {}).get("overall"))
        r["draft_year"] = _i(e.get("season"))
        r["pos"] = _s((a.get("snap") or {}).get("pos", ""))
    for pid, (p, now_team, pool) in by_id.items():
        if _s(getattr(p, "drafted_by", "")) != team_name and \
                _s(getattr(p, "rights_team", "")) != team_name:
            continue
        r = row_for(pid, _s(getattr(p, "full_name", "?")))
        if not r["draft_year"]:
            r["draft_year"] = _i(getattr(p, "drafted_year", 0)) or \
                _i(getattr(p, "draft_year", 0))
        if not r["overall"]:
            r["overall"] = _i(getattr(p, "draft_overall", 0))
        r["pos"] = r["pos"] or _pos(p)
    for snap in getattr(league, "retired_players", None) or []:
        if not isinstance(snap, dict):
            continue
        if _s(snap.get("drafted_by", "")) != team_name:
            continue
        r = row_for(_s(snap.get("id", "")), _s(snap.get("name", "?")))
        r["status"] = "Retired"
        r["draft_year"] = r["draft_year"] or _i(snap.get("drafted_year"))
        r["overall"] = r["overall"] or _i(snap.get("draft_overall"))

    for r in found.values():
        hit = by_id.get(r["player_id"]) if r["player_id"] else None
        if hit is None:
            ids = by_name.get(r["name"], [])
            hit = by_id[ids[0]] if len(ids) == 1 else None
        tl = []
        if r["draft_year"]:
            tl.append((r["draft_year"],
                       f"Drafted #{r['overall'] or '?'} overall by "
                       f"{team_name}"))
        if hit:
            p, now_team, pool = hit
            r["player_id"] = _s(getattr(p, "id", ""))
            r["now_team"] = now_team
            cum = cumulative(p)
            r["gp"], r["pts"], r["w"] = cum["gp"], cum["pts"], cum["w"]
            if not r["status"]:
                if pool == "roster" and now_team == team_name:
                    r["status"] = "NHL roster (homegrown core)"
                elif pool == "roster":
                    r["status"] = f"NHL roster — {now_team} (moved on)"
                elif pool == "ahl_roster":
                    r["status"] = "AHL affiliate" if now_team == team_name \
                        else f"AHL — {now_team}"
                elif pool == "prospects":
                    r["status"] = "Prospect pipeline"
                elif pool == "free_agents":
                    r["status"] = "Free agent"
                else:
                    r["status"] = pool
            for fh in getattr(p, "farm_history", None) or []:
                if isinstance(fh, dict):
                    tl.append((_i(fh.get("season")) or r["draft_year"] + 1,
                               f"{_s(fh.get('league', 'Farm'))}: "
                               f"{_i(fh.get('gp'))} GP · "
                               f"{_i(fh.get('g'))}G {_i(fh.get('a'))}A"))
            debut = None
            for st in sorted(getattr(p, "season_history", None) or [],
                             key=lambda s: _i(s.get("season"))
                             if isinstance(s, dict) else 0):
                if not isinstance(st, dict) or _i(st.get("gp")) <= 0:
                    continue
                if debut is None:
                    debut = _i(st.get("season"))
                    tl.append((debut, f"NHL debut season "
                                      f"({st.get('team', '')}): "
                                      f"{_i(st.get('gp'))} GP · "
                                      f"{_i(st.get('g'))}G "
                                      f"{_i(st.get('a'))}A"))
                else:
                    tl.append((_i(st.get("season")),
                               f"{st.get('team', '')}: {_i(st.get('gp'))} GP"
                               f" · {_i(st.get('g'))}G {_i(st.get('a'))}A"
                               + (f" · {_i(st.get('w'))}W"
                                  if _i(st.get("w")) else "")))
            cur = getattr(p, "stats", None)
            if cur is not None and _i(getattr(cur, "games_played", 0)) > 0:
                tl.append((10 ** 9,
                           f"This season ({now_team or pool}): "
                           f"{_i(cur.games_played)} GP · "
                           f"{_i(cur.goals)}G {_i(cur.assists)}A"))
            for acc in getattr(p, "career_accolades", None) or []:
                if isinstance(acc, dict) and acc.get("award"):
                    tl.append((_i(acc.get("year")) or 10 ** 9 - 1,
                               f"🏆 {acc['award']}"))
            if _s(getattr(p, "drafted_by", "")) == team_name and \
                    now_team and now_team != team_name and \
                    pool == "roster":
                tl.append((10 ** 9 - 2, f"Now with {now_team}"))
        elif not r["status"]:
            r["status"] = "Out of league pools"
        r["timeline"] = [t for _y, t in sorted(tl, key=lambda x: x[0])]
    out = sorted(found.values(),
                 key=lambda r: (-r["draft_year"], r["overall"] or 999))
    return out
