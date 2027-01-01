"""Pure data builders for the Phase-2 hub panel widgets.

No Qt, no mutation, no ratings. Every builder takes the same
``(game, gm, team)`` triple ``HubPage.refresh`` resolves
(``gm = game.game_manager or game``; ``team = gm.user_team``) and
returns::

    {"title": str,
     "rows": [{"left": str, "right": str, "sub": str,
               "player": player_obj_or_None,
               "team": team_name_or_None,
               "screen": screen_key_or_None, "bold": bool}],
     "empty": str,          # shown by the UI when rows == []
     "note": str}           # optional footnote, may be ""

Rows are capped by ``limit`` (default 5; the UI passes more at larger
panel spans). Builders never raise: preseason / empty / malformed
state returns ``rows=[]`` with honest ``empty`` text (the exception is
logged, not swallowed silently).

Fog rules (hard): visible stats, contracts and standings only. No
attribute composites, no true potential / potential grades, no exact
overall for anyone, no market values. Morale is shown because the hub
already shows it (Injuries & Morale panel); line/team "chemistry"
scores are composites and are deliberately not read here.

Data sources mirror the screens that already tell the truth:
contracts (``contract.years_remaining``/``salary``), standings
(``league.standings`` + ``league.teams``, same fields as
``native_ui.screens.standings._rich_team_rows`` -- replicated here
because that module imports Qt), inbox (``team.inbox.messages``),
special teams (``gm.game_results`` team_stats via
``definitions_ledger.season_special_teams_aggregate``), trade market
(``league.trade_market`` listings, read directly -- ``get_market``
lazy-inits/mutates, so it is not called), draft capital
(``team.draft_picks``), key dates (schedule ``NHL_EVENT`` stamps +
``trade_deadline_manager.trade_deadline_date`` +
``transaction_windows`` fixed windows), history
(``gm.league_history.seasons``).
"""
import logging
from datetime import date, datetime, timedelta

_log = logging.getLogger(__name__)

__all__ = ["WIDGET_BUILDERS", "WIDGET_META"] + [
    "build_" + k for k in (
        "cap_expiring", "trade_watch", "draft_picks", "key_dates",
        "goalie_tandem", "special_teams", "injury_timeline",
        "line_performance", "morale_chemistry", "league_leaders",
        "playoff_race", "around_league", "rival_watch",
        "pinned_players", "prospect_watch", "milestone_watch",
        "trophy_case", "headlines")]


# ---------------------------------------------------------------------------
# result / row plumbing
# ---------------------------------------------------------------------------

def _row(left, right="", sub="", player=None, team=None, screen=None,
         bold=False):
    return {"left": str(left or ""), "right": str(right or ""),
            "sub": str(sub or ""), "player": player,
            "team": team, "screen": screen, "bold": bool(bold)}


def _result(title, rows, limit, empty, note=""):
    try:
        cap = int(limit) if limit is not None else 5
    except Exception:
        cap = 5
    return {"title": title, "rows": list(rows or [])[:max(0, cap)],
            "empty": empty, "note": note or ""}


def _safe(title, empty):
    """Decorator: a builder must never take the hub down with it."""
    def deco(fn):
        def wrapped(game=None, gm=None, team=None, limit=5, **opts):
            try:
                return fn(game, gm, team, limit=limit, **opts)
            except Exception:
                _log.exception("hub widget builder %s failed",
                               fn.__name__)
                return _result(title, [], limit, empty,
                               note="Data unavailable right now.")
        wrapped.__name__ = fn.__name__
        wrapped.__doc__ = fn.__doc__
        return wrapped
    return deco


# ---------------------------------------------------------------------------
# shared accessors (all defensive; engine attrs verified in screens)
# ---------------------------------------------------------------------------

def _resolve(game, gm, team):
    if gm is None:
        gm = getattr(game, "game_manager", None) or game
    if team is None:
        team = (getattr(gm, "user_team", None)
                or getattr(game, "user_team", None))
    league = (getattr(gm, "league", None)
              or getattr(game, "league", None))
    return game, gm, team, league


def _today(game, gm):
    for src in (gm, game):
        d = _as_date(getattr(src, "current_date", None))
        if d is not None:
            return d
    return None


def _as_date(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str) and len(v) >= 10:
        try:
            return date.fromisoformat(v[:10])
        except Exception:
            return None
    return None


def _fmt_date(d):
    return d.strftime("%b %d, %Y") if isinstance(d, date) else ""


def _fmt_date_short(d):
    return d.strftime("%b %d") if isinstance(d, date) else ""


def _team_name_of(x):
    if x is None:
        return ""
    if isinstance(x, str):
        return x
    return str(getattr(x, "team_name", "") or "")


def _name(p):
    return str(getattr(p, "full_name", "") or
               getattr(p, "name", "") or "?")


def _surname(p):
    parts = _name(p).split()
    return parts[-1] if parts else "?"


_POS_ABBR = {"CENTER": "C", "CENTRE": "C", "LEFT_WING": "LW",
             "RIGHT_WING": "RW", "LEFT_DEFENSE": "LD",
             "RIGHT_DEFENSE": "RD", "GOALIE": "G", "DEFENSE": "D",
             "DEFENCE": "D"}


def _pos(p):
    raw = getattr(p, "primary_position", "")
    raw = getattr(raw, "value", None) or getattr(raw, "name", None) \
        or raw
    s = str(raw or "").strip().upper()
    if "." in s:
        s = s.split(".")[-1]
    return _POS_ABBR.get(s, s if s in ("C", "LW", "RW", "LD", "RD",
                                       "D", "G") else "?")


def _is_goalie(p):
    from position_utils import is_goalie
    return is_goalie(p)


def _stat(p, field, default=0):
    """Season stat: p.stats is authoritative (hub _pstat precedent)."""
    st = getattr(p, "stats", None)
    if isinstance(st, dict):
        if st.get(field) is not None:
            return st[field]
    elif st is not None:
        v = getattr(st, field, None)
        if v is not None:
            return v
    v = getattr(p, field, None)
    return default if v is None else v


def _prior(p, field, default=0):
    st = getattr(p, "prior_season_stats", None)
    if isinstance(st, dict):
        v = st.get(field)
    else:
        v = getattr(st, field, None) if st is not None else None
    return default if v is None else v


def _int(v, default=0):
    try:
        return int(v or 0)
    except Exception:
        return default


def _float(v, default=0.0):
    try:
        return float(v or 0)
    except Exception:
        return default


def _pts(p, prior=False):
    get = _prior if prior else _stat
    return _int(get(p, "goals")) + _int(get(p, "assists"))


def _sv_pct(p, prior=False):
    get = _prior if prior else _stat
    v = _float(get(p, "save_percentage"))
    if v > 1.5:            # stored as a percentage in some legacy data
        v /= 100.0
    if not v:
        sa = _int(get(p, "shots_against"))
        if sa:
            v = _int(get(p, "saves")) / sa
    return v


def _fmt_sv(v):
    return ("%.3f" % v).lstrip("0") if v else "—"


def _money(v):
    v = _int(v)
    if abs(v) >= 1_000_000:
        return "$%.2fM" % (v / 1_000_000)
    if abs(v) >= 1_000:
        return "$%.0fK" % (v / 1_000)
    return "$%d" % v


def _contract_years(p):
    c = getattr(p, "contract", None)
    if c is not None:
        y = getattr(c, "years_remaining", None)
        if y is None:
            y = getattr(c, "term", None)
        if y is not None:
            return _int(y)
    return _int(getattr(p, "contract_years", 0))


def _contract_salary(p):
    c = getattr(p, "contract", None)
    if c is not None and _int(getattr(c, "salary", 0)):
        return _int(getattr(c, "salary", 0))
    return _int(getattr(p, "salary", 0))


def _clauses(p):
    c = getattr(p, "contract", None)
    out = []
    if getattr(c, "no_movement_clause", False):
        out.append("NMC")
    if getattr(c, "no_trade_clause", False):
        out.append("NTC")
    if getattr(c, "two_way", False):
        out.append("2-way")
    return out


def _roster(team, *attrs):
    out, seen = [], set()
    for attr in attrs or ("roster",):
        for p in (getattr(team, attr, None) or []):
            if id(p) not in seen:
                seen.add(id(p))
                out.append(p)
    return out


_NHL_DIVISIONS = ("Atlantic", "Metropolitan", "Central", "Pacific")


def _nhl_teams(league):
    """NHL clubs from league.teams (AHL shells filtered, standings
    precedent). Minimal synthetic leagues with no division data at
    all keep every non-AHL team instead of filtering to nothing."""
    teams = list(getattr(league, "teams", None) or [])
    cand = []
    for t in teams:
        try:
            if _int(getattr(t, "league_level", 1) or 1) == 2:
                continue
        except Exception:
            pass
        if "american" in str(getattr(t, "league_name", "")
                             or "").lower():
            continue
        if _team_name_of(t):
            cand.append(t)
    has_real_div = any(
        str(getattr(t, "division", "") or "") not in ("", "Unknown")
        for t in cand)
    if has_real_div:
        cand = [t for t in cand
                if str(getattr(t, "division", "") or "")
                not in ("", "Unknown")
                or getattr(t, "parent_team", None) is None
                and str(getattr(t, "league_name", "") or "")
                .lower().startswith("national")]
    return cand


def _standings_rows(game, gm, league):
    """Same fields/sort keys as standings._rich_team_rows, Qt-free."""
    table = getattr(league, "standings", None) or {}
    if not isinstance(table, dict):
        table = {}
    derived = {}
    try:
        import engine_contract as _ec
        derived = _ec.rw_row_from_results(_results(game, gm))
    except Exception:
        _log.debug("RW/ROW derivation unavailable", exc_info=True)
    rows = []
    for t in _nhl_teams(league):
        name = _team_name_of(t)
        rec = table.get(name) or {}
        if not isinstance(rec, dict):
            rec = {}
        w = _int(rec.get("W", getattr(t, "wins", 0)))
        l = _int(rec.get("L", getattr(t, "losses", 0)))
        otl = _int(rec.get("OTL", getattr(t, "ot_losses", 0)))
        pts = _int(rec.get("Points", 2 * w + otl))
        gf = _int(getattr(t, "goals_for", 0))
        ga = _int(getattr(t, "goals_against", 0))
        rows.append({
            "name": name, "team": t,
            "division": str(getattr(t, "division", "") or ""),
            "conf": str(getattr(t, "conference", "") or ""),
            "gp": w + l + otl, "w": w, "l": l, "otl": otl,
            "pts": pts,
            "rw": _int(rec["RW"]) if rec.get("RW") is not None
            else min(_int((derived.get(name) or {}).get("RW")), w),
            "row": _int(rec["ROW"]) if rec.get("ROW") is not None
            else min(max(_int((derived.get(name) or {}).get("ROW")),
                         _int((derived.get(name) or {}).get("RW"))), w),
            "gf": gf, "ga": ga, "diff": gf - ga,
            "pt_pct": round(pts / (2 * (w + l + otl)), 3)
            if (w + l + otl) else 0.0})
    rows.sort(key=lambda r: (-r["pts"], -r["rw"], -r["row"], -r["w"],
                             -r["diff"], -r["gf"], r["name"]))
    return rows


def _results(game, gm):
    for src in (gm, game):
        res = getattr(src, "game_results", None)
        if res:
            return [r for r in res if isinstance(r, dict)]
    return []


def _result_teams(r):
    return (_team_name_of(r.get("home_team")),
            _team_name_of(r.get("away_team")))


def _team_form(game, gm, team_name, n=10):
    """(W, L, OTL, streak_str) from regular-season game_results."""
    seq = []
    for r in _results(game, gm):
        if r.get("preseason"):
            continue
        home, away = _result_teams(r)
        if team_name not in (home, away):
            continue
        winner = _team_name_of(r.get("winner"))
        if not winner:
            hs, aws = r.get("home_score"), r.get("away_score")
            if hs is None or aws is None or hs == aws:
                continue
            winner = home if hs > aws else away
        if winner == team_name:
            seq.append("W")
        elif r.get("overtime") or r.get("shootout"):
            seq.append("OTL")
        else:
            seq.append("L")
    last = seq[-n:] if n else seq
    streak = ""
    if seq:
        run = 0
        for res in reversed(seq):
            if res != seq[-1]:
                break
            run += 1
        streak = "%s%d" % (seq[-1], run)
    return (last.count("W"), last.count("L"), last.count("OTL"),
            streak, len(seq))


def _inbox(team):
    inbox = getattr(team, "inbox", None)
    msgs = getattr(inbox, "messages", None)
    if msgs is None and isinstance(inbox, (list, tuple)):
        msgs = inbox
    return list(msgs or [])


def _msg_field(m, field, default=None):
    if isinstance(m, dict):
        return m.get(field, default)
    return getattr(m, field, default)


def _schedule(league):
    return list(getattr(league, "schedule", None) or [])


def _sched_game(entry):
    """(date, home, away, preseason) or None for non-game entries."""
    if isinstance(entry, (tuple, list)):
        return None                     # NHL_EVENT stamps etc.
    if not isinstance(entry, dict):
        d = _as_date(getattr(entry, "date", None))
        home = _team_name_of(getattr(entry, "home_team", None))
        away = _team_name_of(getattr(entry, "away_team", None))
        if d and home and away:
            return (d, home, away,
                    bool(getattr(entry, "preseason", False)))
        return None
    if entry.get("event_type") == "NHL_EVENT" or entry.get("playoff"):
        return None
    if (entry.get("league") or "NHL") != "NHL":
        return None
    d = _as_date(entry.get("date"))
    home = _team_name_of(entry.get("home_team"))
    away = _team_name_of(entry.get("away_team"))
    if d and home and away:
        return (d, home, away, bool(entry.get("preseason")))
    return None


def _ordinal(n):
    if 11 <= (n % 100) <= 13:
        return "%dth" % n
    return "%d%s" % (n, {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th"))


def _injury_bits(p):
    """(is_out, games_remaining, description, ir_tag) -- hub precedent."""
    ir = str(getattr(p, "ir_status", "None") or "None")
    games = _int(getattr(p, "games_remaining_injured", 0))
    desc = str(getattr(p, "injury_type", "") or "").strip()
    if desc.lower() in ("", "none"):
        inj = getattr(p, "injury", None)
        desc = str(getattr(inj, "description", "")
                   or getattr(inj, "injury_type", "") or "").strip()
        if desc.lower() == "none":
            desc = ""
    is_out = bool(getattr(p, "is_injured", False)
                  or getattr(p, "injury", None)
                  or games > 0 or ir in ("IR", "LTIR"))
    return is_out, games, desc, (ir if ir in ("IR", "LTIR") else "")


# ---------------------------------------------------------------------------
# Front Office
# ---------------------------------------------------------------------------

@_safe("Cap & Expiring", "No contracts on file.")
def build_cap_expiring(game=None, gm=None, team=None, limit=5, **opts):
    """Expiring deals (final year) by cap hit + cap-space note.

    Source: roster+ahl_roster contract.years_remaining/salary
    (contracts screen); cap via salary_cap_system.total_cap_charge
    and game/gm.get_live_cap() (fallback team.salary_cap)."""
    game, gm, team, league = _resolve(game, gm, team)
    pool = _roster(team, "roster", "ahl_roster")
    expiring = [p for p in pool if _contract_years(p) <= 1]
    expiring.sort(key=lambda p: -_contract_salary(p))
    shown, label = expiring, "Final year"
    if not shown:                       # honest next-summer fallback
        shown = [p for p in pool if _contract_years(p) == 2]
        shown.sort(key=lambda p: -_contract_salary(p))
        label = "Next summer"
    rows = []
    for p in shown:
        bits = [label]
        if _int(getattr(p, "age", 0)):
            bits.append("age %d" % _int(getattr(p, "age", 0)))
        bits.extend(_clauses(p))
        rows.append(_row("%s  %s" % (_name(p), _pos(p)),
                         _money(_contract_salary(p)),
                         sub=" · ".join(bits), player=p,
                         screen="contracts",
                         bold=label == "Final year"))
    note_bits = []
    try:
        from salary_cap_system import total_cap_charge
        charge = int(total_cap_charge(team))
        cap = 0
        for src in (game, gm):
            fn = getattr(src, "get_live_cap", None)
            if callable(fn):
                cap = _int(fn())
                if cap:
                    break
        cap = cap or _int(getattr(team, "salary_cap", 0))
        if cap:
            note_bits.append("Cap %s / %s · %s space"
                             % (_money(charge), _money(cap),
                                _money(cap - charge)))
    except Exception:
        _log.debug("cap charge unavailable", exc_info=True)
    if expiring:
        note_bits.append("%d expiring (%s coming off)"
                         % (len(expiring),
                            _money(sum(_contract_salary(p)
                                       for p in expiring))))
    elif shown:
        note_bits.append("Nothing expiring this season — "
                         "next summer's expiries shown")
    return _result("Cap & Expiring", rows, limit,
                   "No contracts expiring this season or next.",
                   note=" · ".join(note_bits))


@_safe("Trade Watch", "No trade activity right now.")
def build_trade_watch(game=None, gm=None, team=None, limit=5, **opts):
    """Pending offers, interest in your block, your block, others'.

    Sources: team.inbox trade mail, league.trade_market listings
    (read-only), team.trade_block. Listing overall is a hidden
    rating and is never shown."""
    game, gm, team, league = _resolve(game, gm, team)
    team_name = _team_name_of(team)
    rows = []
    for m in _inbox(team):
        if _msg_field(m, "is_archived"):
            continue
        cat = str(_msg_field(m, "category", "") or "")
        action = str(_msg_field(m, "action_type", "") or "")
        if cat.lower() != "trade" and action != "trade_offer":
            continue
        if _msg_field(m, "action_done"):
            continue
        when = _as_date(_msg_field(m, "game_date_sent")
                        or _msg_field(m, "date_sent"))
        rows.append(_row(str(_msg_field(m, "subject", "") or
                             "Trade offer"),
                         str(_msg_field(m, "sender", "") or ""),
                         sub=" · ".join(b for b in (
                             "Offer awaiting you"
                             if _msg_field(m, "requires_response")
                             else "Trade mail",
                             _fmt_date_short(when)) if b),
                         screen="inbox", bold=True))
    market = getattr(league, "trade_market", None) or {}
    listings = market.get("listings") or [] \
        if isinstance(market, dict) else []
    interest_rows, other_rows = [], []
    for li in listings:
        if not isinstance(li, dict):
            continue
        seller = str(li.get("seller") or li.get("team") or "")
        source = str(li.get("source") or "")
        if source == "user_block" and (not seller
                                       or seller == team_name):
            for r in (li.get("ai_interest") or []):
                if not isinstance(r, dict) \
                        or r.get("status") == "Declined":
                    continue
                interest_rows.append(_row(
                    str(li.get("player_name") or "?"),
                    str(r.get("team") or ""),
                    sub="Interest: %s · %s" % (
                        r.get("interest") or r.get("level") or "?",
                        r.get("status") or "Open"),
                    team=str(r.get("team") or "") or None,
                    screen="trade_block", bold=True))
        elif source in ("ai_block", "team_block", "block") \
                and seller and seller != team_name:
            other_rows.append(_row(
                str(li.get("player_name") or "?"), seller,
                sub="On the block · %s" % (li.get("position") or "?"),
                team=seller, screen="trade_block"))
    rows.extend(interest_rows)
    for p in (getattr(team, "trade_block", None) or []):
        if isinstance(p, dict):
            rows.append(_row(str(p.get("player_name")
                                 or p.get("name") or "?"),
                             "Your block", screen="trade_block"))
        else:
            rows.append(_row("%s  %s" % (_name(p), _pos(p)),
                             "Your block",
                             sub="%s · %d yr(s) left" % (
                                 _money(_contract_salary(p)),
                                 _contract_years(p)),
                             player=p, screen="trade_block"))
    rows.extend(other_rows)
    note = ""
    try:
        from trade_deadline_manager import trade_deadline_date
        dd = trade_deadline_date(league)
        today = _today(game, gm)
        if dd and today:
            days = (dd - today).days
            note = ("Trade deadline %s (%s)" % (
                _fmt_date(dd),
                "today" if days == 0 else
                "%d days away" % days if days > 0 else "passed"))
    except Exception:
        _log.debug("deadline date unavailable", exc_info=True)
    return _result("Trade Watch", rows, limit,
                   "No offers, interest or block listings — "
                   "the market is quiet.", note=note)


@_safe("Draft Picks", "No draft picks on file.")
def build_draft_picks(game=None, gm=None, team=None, limit=5, **opts):
    """Pick capital by year: count, rounds held, extras/missing.

    Source: team.draft_picks {year: [pick]}; pick.round /
    original_team / protection (trades + draft_central precedent)."""
    game, gm, team, league = _resolve(game, gm, team)
    team_name = _team_name_of(team)
    by_year = getattr(team, "draft_picks", None) or {}
    if not isinstance(by_year, dict):
        by_year = {}
    today = _today(game, gm)
    years = []
    for y in by_year:
        yi = _int(y)
        if yi and (today is None or yi >= today.year):
            years.append(yi)
    rows, total, firsts = [], 0, 0
    for year in sorted(years):
        picks = list(by_year.get(year) or by_year.get(str(year))
                     or [])
        if not picks:
            continue
        total += len(picks)
        rounds = sorted(_int(getattr(pk, "round", 0))
                        for pk in picks)
        firsts += rounds.count(1)
        bits = ["Rounds " + "·".join(str(r) for r in rounds if r)]
        for pk in picks:
            orig = str(getattr(pk, "original_team", "") or "")
            rnd = _int(getattr(pk, "round", 0))
            if orig and team_name and orig != team_name and rnd:
                bits.append("extra %s from %s"
                            % (_ordinal(rnd), orig))
            prot = str(getattr(pk, "protection", "") or "").strip()
            if prot and rnd:
                bits.append("%s protected (%s)"
                            % (_ordinal(rnd),
                               prot.replace("-", " ").replace("_", " ")))
        missing = [r for r in range(1, 8) if r not in rounds]
        if missing:
            bits.append("no " + "/".join(_ordinal(r) for r in missing))
        rows.append(_row("%d draft" % year,
                         "%d pick%s" % (len(picks),
                                        "s" if len(picks) != 1 else ""),
                         sub=" · ".join(bits),
                         screen="draft_central",
                         bold=bool(years and year == min(years))))
    note = ("%d picks held · %d first-rounder%s"
            % (total, firsts, "s" if firsts != 1 else "")) if rows \
        else ""
    return _result("Draft Picks", rows, limit,
                   "No upcoming draft picks held.", note=note)


@_safe("Key Dates", "No key dates on file.")
def build_key_dates(game=None, gm=None, team=None, limit=5, **opts):
    """Upcoming league dates with countdowns.

    Sources: schedule NHL_EVENT stamps (all-star / deadline / draft /
    free agency), trade_deadline_date(league), transaction_windows
    fixed windows (offer sheets Dec 1, holiday freeze Dec 20,
    buyouts Jun 15), regular-season bounds from the schedule."""
    game, gm, team, league = _resolve(game, gm, team)
    today = _today(game, gm)
    if today is None:
        return _result("Key Dates", [], limit,
                       "No current date — key dates need a career.")
    season_year = _int(getattr(league, "season_year", 0)) or \
        (today.year if today.month >= 10 else today.year - 1)
    events = {}                     # (date, label) -> screen

    def add(d, label, screen="calendar"):
        d = _as_date(d)
        if d is not None and d >= today and label:
            events.setdefault((d, label), screen)

    stamped = set()
    for entry in _schedule(league):
        if isinstance(entry, (tuple, list)) and len(entry) >= 3 \
                and entry[1] == "NHL_EVENT" \
                and isinstance(entry[2], dict):
            etype = entry[2].get("type", "")
            title = str(entry[2].get("title") or etype)
            # Strip leading emoji/symbols the stamps carry.
            title = title.lstrip("⚡🌟📈🎯💰 ").strip()
            screen = {"trade_deadline": "deadline",
                      "entry_draft": "draft_central",
                      "free_agency": "free_agents"}.get(
                          etype, "calendar")
            if etype:
                stamped.add(etype)
            add(entry[0], title, screen)
    try:
        from trade_deadline_manager import trade_deadline_date
        if "trade_deadline" not in stamped:
            add(trade_deadline_date(league), "NHL Trade Deadline",
                "deadline")
    except Exception:
        _log.debug("deadline date unavailable", exc_info=True)
    if "entry_draft" not in stamped:
        add(date(season_year + 1, 6, 27), "NHL Entry Draft",
            "draft_central")
    if "free_agency" not in stamped:
        add(date(season_year + 1, 7, 1), "Free Agency Opens",
            "free_agents")
    add(date(season_year, 12, 1), "Offer-Sheet Deadline",
        "offer_sheets")
    add(date(season_year, 12, 20), "Holiday Roster Freeze",
        "trades")
    add(date(season_year + 1, 6, 15), "Buyout Window Opens",
        "contracts")
    reg_dates = sorted({g[0] for g in
                        (_sched_game(e) for e in _schedule(league))
                        if g and not g[3]})
    if reg_dates:
        add(reg_dates[0], "Opening Night", "schedule")
        add(reg_dates[-1], "Regular Season Ends", "schedule")
    rows = []
    for (d, label), screen in sorted(events.items()):
        days = (d - today).days
        rows.append(_row(label, _fmt_date(d),
                         sub="Today" if days == 0 else
                         "Tomorrow" if days == 1 else
                         "%d days away" % days,
                         screen=screen, bold=days <= 14))
    return _result("Key Dates", rows, limit,
                   "No upcoming key dates this season.")


# ---------------------------------------------------------------------------
# Team
# ---------------------------------------------------------------------------

def _goalie_line(p, prior=False):
    get = _prior if prior else _stat
    gp = _int(get(p, "games_played"))
    w, l = _int(get(p, "wins")), _int(get(p, "losses"))
    otl = _int(get(p, "ot_losses"))
    gaa = _float(get(p, "goals_against_avg"))
    if not gaa:
        mins = _float(get(p, "minutes_played"))
        if mins:
            gaa = _int(get(p, "goals_against")) * 60.0 / mins
    right = "%d-%d-%d · %s SV%%" % (w, l, otl, _fmt_sv(_sv_pct(p, prior)))
    bits = ["%d GP" % gp]
    if gaa:
        bits.append("%.2f GAA" % gaa)
    if _int(get(p, "shutouts")):
        bits.append("%d SO" % _int(get(p, "shutouts")))
    return right, bits


@_safe("Goalie Tandem", "No goalies on the NHL roster.")
def build_goalie_tandem(game=None, gm=None, team=None, limit=5, **opts):
    """Roster goalies by workload: record, SV%, GAA, shutouts.

    Source: team.roster goalies' stats; prior_season_stats labelled
    in preseason (stats screen precedent)."""
    game, gm, team, league = _resolve(game, gm, team)
    goalies = [p for p in _roster(team) if _is_goalie(p)]
    goalies.sort(key=lambda p: (-_int(_stat(p, "games_played")),
                                -_sv_pct(p), _name(p)))
    total_gp = sum(_int(_stat(p, "games_played")) for p in goalies)
    rows = []
    for p in goalies:
        gp = _int(_stat(p, "games_played"))
        if gp:
            right, bits = _goalie_line(p)
            if total_gp:
                bits.append("%d%% of goalie GP"
                            % round(100 * gp / total_gp))
        elif _int(_prior(p, "games_played")):
            right, bits = _goalie_line(p, prior=True)
            bits.insert(0, "Last season")
        else:
            right, bits = "No games yet", []
            if _int(getattr(p, "age", 0)):
                bits.append("age %d" % _int(getattr(p, "age", 0)))
        out, games, desc, ir = _injury_bits(p)
        if out:
            bits.append("%s%s" % (ir or "INJ",
                                  " · %d games out" % games
                                  if games else ""))
        rows.append(_row(_name(p), right, sub=" · ".join(bits),
                         player=p, screen="stats",
                         bold=(not rows and gp > 0)))
    note = "Preseason — last season's lines shown." \
        if goalies and not total_gp else ""
    return _result("Goalie Tandem", rows, limit,
                   "No goalies on the NHL roster.", note=note)


@_safe("Special Teams", "No special-teams data yet.")
def build_special_teams(game=None, gm=None, team=None, limit=5, **opts):
    """Season PP/PK with last-10 trend and league rank.

    Source: gm.game_results team_stats (regular season) via
    definitions_ledger.season_special_teams_aggregate -- the same
    aggregate the hub strip and standings analytics use."""
    game, gm, team, league = _resolve(game, gm, team)
    team_name = _team_name_of(team)
    by_team = {}
    for r in _results(game, gm):
        if r.get("preseason"):
            continue
        for tname, ts in (r.get("team_stats") or {}).items():
            if isinstance(ts, dict):
                by_team.setdefault(tname, []).append(ts)
    mine = by_team.get(team_name) or []
    if not mine:
        return _result(
            "Special Teams", [], limit,
            "No special-teams data yet — rates appear after your "
            "first regular-season game.")

    def aggregate(rows_):
        try:
            from definitions_ledger import \
                season_special_teams_aggregate
            return season_special_teams_aggregate(rows_)
        except Exception:
            _log.debug("special-teams aggregate failed",
                       exc_info=True)
            ppg = sum(_int(t.get("power_play_goals")) for t in rows_)
            ppo = sum(_int(t.get("power_play_opportunities"))
                      for t in rows_)
            pkga = sum(_int(t.get("penalty_kill_goals_against"))
                       for t in rows_)
            pko = sum(_int(t.get("penalty_kill_opportunities"))
                      for t in rows_)
            return {"pp_pct": 100.0 * ppg / ppo if ppo else None,
                    "pk_pct": 100.0 * (pko - pkga) / pko
                    if pko else None,
                    "provenance": "manual",
                    "canonical": {"ppg": ppg, "ppo": ppo,
                                  "pkga": pkga, "pko": pko},
                    "drawn_raw": {}}

    season = aggregate(mine)
    last10 = aggregate(mine[-10:]) if len(mine) > 10 else None

    def counts(agg, kind):
        for bucket in ("canonical", "drawn_raw"):
            b = agg.get(bucket) or {}
            if kind == "pp" and b.get("ppo"):
                return b.get("ppg", 0), b["ppo"]
            if kind == "pk" and b.get("pko"):
                return b["pko"] - b.get("pkga", 0), b["pko"]
        return None

    def rank(kind):
        vals = []
        for tname, rows_ in by_team.items():
            v = aggregate(rows_).get(kind + "_pct")
            if v is not None:
                vals.append((v, tname))
        vals.sort(reverse=True)
        for i, (_v, tname) in enumerate(vals):
            if tname == team_name:
                return i + 1, len(vals)
        return None

    rows = []
    for kind, label in (("pp", "Power play"), ("pk", "Penalty kill")):
        pct = season.get(kind + "_pct")
        if pct is None:
            rows.append(_row(label, "No opportunities yet",
                             screen="team_analytics"))
            continue
        c = counts(season, kind)
        right = "%.1f%%" % pct + (" (%d/%d)" % c if c else "")
        bits = []
        rk = rank(kind)
        if rk:
            bits.append("%s in NHL" % _ordinal(rk[0]))
        if last10 is not None and last10.get(kind + "_pct") \
                is not None:
            lp = last10[kind + "_pct"]
            arrow = "▲" if lp > pct + 0.05 else \
                "▼" if lp < pct - 0.05 else "▬"
            bits.append("Last 10: %.1f%% %s" % (lp, arrow))
        rows.append(_row(label, right, sub=" · ".join(bits),
                         screen="team_analytics"))
    w, l, otl, streak, played = _team_form(game, gm, team_name, 10)
    if played:
        rows.append(_row("Last 10 form", "%d-%d-%d" % (w, l, otl),
                         sub="Streak %s" % streak if streak else "",
                         screen="schedule"))
    note = ""
    if season.get("provenance") == "drawn_raw":
        note = ("PP% is the drawn-opportunity rate "
                "(Quick/allocated), not canonical sequences.")
    elif season.get("mixed"):
        note = "Drawn-opportunity games excluded from the PP% rate."
    return _result("Special Teams", rows, limit,
                   "No special-teams data yet.", note=note)


@_safe("Injury Timeline", "No injuries.")
def build_injury_timeline(game=None, gm=None, team=None, limit=5,
                          **opts):
    """Who is out, with what, and roughly when they are back.

    Source: roster+ahl_roster is_injured / games_remaining_injured /
    injury_type / ir_status (hub availability precedent). The return
    date is an estimate read off the team's upcoming schedule and
    labelled as such."""
    game, gm, team, league = _resolve(game, gm, team)
    team_name = _team_name_of(team)
    today = _today(game, gm)
    upcoming = []
    if today is not None:
        for entry in _schedule(league):
            g = _sched_game(entry)
            if g and g[0] >= today and team_name in (g[1], g[2]):
                upcoming.append(g[0])
        upcoming.sort()
    hurt = []
    for p in _roster(team, "roster", "ahl_roster"):
        out, games, desc, ir = _injury_bits(p)
        if out:
            hurt.append((games if games else 999, p, games, desc, ir))
    hurt.sort(key=lambda t: (t[0], _name(t[1])))
    rows = []
    for _sort, p, games, desc, ir in hurt:
        if games:
            right = "%s%d game%s out" % (
                (ir + " · ") if ir else "", games,
                "s" if games != 1 else "")
        else:
            right = (ir + " · " if ir else "") + \
                "timeline not recorded"
        bits = [b for b in (desc,) if b]
        if games and 0 < games < len(upcoming):
            bits.append("est. back around %s"
                        % _fmt_date_short(upcoming[games]))
        rows.append(_row("%s  %s" % (_name(p), _pos(p)), right,
                         sub=" · ".join(bits), player=p,
                         screen="roster"))
    note = ""
    if hurt:
        ir_n = sum(1 for t in hurt if t[4])
        note = "%d player%s out%s" % (
            len(hurt), "s" if len(hurt) != 1 else "",
            " · %d on IR/LTIR" % ir_n if ir_n else "")
    return _result("Injury Timeline", rows, limit,
                   "✓ Full roster available — no injuries.",
                   note=note)


def _lineup_slots(team):
    """{LW1..G2: player} for flat-native / flat-sim / nested
    team.lineup spellings (mirrors screens.lineup_source)."""
    lineup = getattr(team, "lineup", None)
    if not isinstance(lineup, dict) or not lineup:
        return {}
    out = {}
    slots = ([f"{pos}{n}" for n in range(1, 5)
              for pos in ("LW", "C", "RW")]
             + [f"D{n}" for n in range(1, 7)] + ["G1", "G2"])
    for slot in slots:
        if lineup.get(slot) is not None:
            out[slot] = lineup[slot]
    for key, p in lineup.items():
        if p is None:
            continue
        k = str(key)
        if len(k) >= 4 and k[0] == "F" and k[1].isdigit() \
                and k[2] == "_":
            out.setdefault("%s%s" % (k[3:], k[1]), p)
        elif len(k) == 4 and k[0] == "D" and k[1].isdigit() \
                and k[2] == "_":
            base = (int(k[1]) - 1) * 2 + (1 if k[3] == "L" else 2)
            if 1 <= base <= 6:
                out.setdefault("D%d" % base, p)
    for key, pos_list in (("Forwards", ("LW", "C", "RW")),
                          ("forwards", ("LW", "C", "RW"))):
        for i, row_ in enumerate(lineup.get(key) or []):
            if i >= 4 or not isinstance(row_, (list, tuple)):
                continue
            for pos, p in zip(pos_list, row_):
                if p is not None:
                    out.setdefault("%s%d" % (pos, i + 1), p)
    for key in ("Defense", "Defence", "defense"):
        for i, row_ in enumerate(lineup.get(key) or []):
            if i >= 3 or not isinstance(row_, (list, tuple)):
                continue
            for j, p in enumerate(list(row_)[:2]):
                if p is not None:
                    out.setdefault("D%d" % (i * 2 + j + 1), p)
    return out


@_safe("Line Performance", "No lines set.")
def build_line_performance(game=None, gm=None, team=None, limit=5,
                           **opts):
    """Current lines/pairings with members' combined season totals.

    Per-line goals for/against is not tracked by the engine, so this
    shows the honest proxy and says so: combined points and +/-
    of the players currently on each unit (prior season, labelled,
    in preseason). Source: team.lineup + player stats."""
    game, gm, team, league = _resolve(game, gm, team)
    slots = _lineup_slots(team)
    units = []
    for n in range(1, 5):
        members = [slots[s] for s in ("LW%d" % n, "C%d" % n,
                                      "RW%d" % n) if s in slots]
        if members:
            units.append(("Line %d" % n, members))
    for n in range(1, 4):
        members = [slots[s] for s in ("D%d" % (n * 2 - 1),
                                      "D%d" % (n * 2)) if s in slots]
        if members:
            units.append(("Pairing %d" % n, members))
    season_gp = sum(_int(_stat(p, "games_played"))
                    for _label, ms in units for p in ms)
    prior = season_gp == 0 and any(
        _int(_prior(p, "games_played"))
        for _label, ms in units for p in ms)
    get = _prior if prior else _stat
    rows = []
    for label, members in units:
        pts = sum(_pts(p, prior=prior) for p in members)
        pm = sum(_int(get(p, "plus_minus")) for p in members)
        gp = sum(_int(get(p, "games_played")) for p in members)
        names = "–".join(_surname(p) for p in members)
        if gp:
            right = "%d PTS · %+d" % (pts, pm)
            sub = "%s combined %s" % (
                "Last season" if prior else "Season",
                "points / +/− of current members")
        else:
            right, sub = "No games yet", "Set your lines to start"
        rows.append(_row("%s · %s" % (label, names), right, sub=sub,
                         screen="lines"))
    note = ("Per-line GF/GA isn't tracked — combined member "
            "totals shown.") if rows else ""
    return _result("Line Performance", rows, limit,
                   "No lines set — set them in Lines.", note=note)


from manager_career import morale_label as _morale_label  # noqa: E402


@_safe("Morale & Chemistry", "No morale data.")
def build_morale_chemistry(game=None, gm=None, team=None, limit=5,
                           **opts):
    """Room morale: average, bands, lowest/highest individuals.

    Source: roster morale (already shown on the hub). Chemistry
    scores are attribute composites, so none is read here."""
    game, gm, team, league = _resolve(game, gm, team)
    roster = _roster(team)
    vals = [(p, _float(getattr(p, "morale", None), None)
             if getattr(p, "morale", None) is not None else None)
            for p in roster]
    vals = [(p, v) for p, v in vals if v is not None]
    if not vals:
        return _result("Morale & Chemistry", [], limit,
                       "No morale data on the roster yet.")
    avg = sum(v for _p, v in vals) / len(vals)
    bands = {}
    for _p, v in vals:
        bands[_morale_label(v)] = bands.get(_morale_label(v), 0) + 1
    concerns = bands.get("Poor", 0) + bands.get("Abysmal", 0)
    rows = [_row("Room average", "%.0f · %s" % (avg,
                                                _morale_label(avg)),
                 sub=" · ".join("%s %d" % (b, bands[b]) for b in
                                ("Superb", "Good", "Okay", "Poor",
                                 "Abysmal") if bands.get(b)),
                 screen="morale", bold=concerns > 0)]
    if concerns:
        rows.append(_row("Concerns", "%d player%s" % (
            concerns, "s" if concerns != 1 else ""),
            sub="Poor or Abysmal morale", screen="morale",
            bold=True))
    ordered = sorted(vals, key=lambda t: t[1])
    for i, (p, v) in enumerate(ordered[:2]):
        if v < 65:
            rows.append(_row("%s  %s" % (_name(p), _pos(p)),
                             "%.0f · %s" % (v, _morale_label(v)),
                             sub="Lowest morale" if i == 0 else
                             "Second-lowest morale", player=p,
                             screen="morale"))
    p, v = ordered[-1]
    rows.append(_row("%s  %s" % (_name(p), _pos(p)),
                     "%.0f · %s" % (v, _morale_label(v)),
                     sub="Highest morale", player=p, screen="morale"))
    return _result("Morale & Chemistry", rows, limit,
                   "No morale data on the roster yet.",
                   note="Morale bands match the hub's "
                        "Injuries & Morale panel.")


@_safe("Prospect Watch", "No prospects tracked.")
def build_prospect_watch(game=None, gm=None, team=None, limit=5,
                         **opts):
    """AHL/prospect pool by visible production.

    Source: team.prospects + team.ahl_roster, player.ahl_stats,
    age/position/contract. No potential grades (fog rule); sorted
    by AHL points, then youngest."""
    game, gm, team, league = _resolve(game, gm, team)
    pool = []
    seen = set()
    for attr, label in (("ahl_roster", "AHL roster"),
                        ("prospects", "Prospect pool")):
        for p in (getattr(team, attr, None) or []):
            if id(p) in seen:
                continue
            seen.add(id(p))
            pool.append((p, label))

    def ahl(p, field):
        led = getattr(p, "ahl_stats", None)
        if isinstance(led, dict):
            return led.get(field, 0)
        return getattr(led, field, 0) if led is not None else 0

    def ahl_pts(p):
        return _int(ahl(p, "goals")) + _int(ahl(p, "assists"))

    pool.sort(key=lambda t: (-ahl_pts(t[0]),
                             -_int(_stat(t[0], "games_played")),
                             _int(getattr(t[0], "age", 99)) or 99,
                             _name(t[0])))
    rows = []
    for p, label in pool:
        gp = _int(ahl(p, "games_played"))
        if _is_goalie(p) and gp:
            right = "%s SV%% (AHL)" % _fmt_sv(
                (_int(ahl(p, "saves")) / _int(ahl(p, "shots_against")))
                if _int(ahl(p, "shots_against")) else 0)
            sub_bits = ["%d AHL GP" % gp]
        elif gp:
            right = "%dG %dA · %d PTS (AHL)" % (
                _int(ahl(p, "goals")), _int(ahl(p, "assists")),
                ahl_pts(p))
            sub_bits = ["%d AHL GP" % gp]
        else:
            right = "No AHL games yet"
            sub_bits = []
        sub_bits.append(label)
        if _contract_salary(p):
            sub_bits.append("%s · %d yr(s)" % (
                _money(_contract_salary(p)), _contract_years(p)))
        age = _int(getattr(p, "age", 0))
        rows.append(_row("%s  %s%s" % (_name(p), _pos(p),
                                       " · %d" % age if age else ""),
                         right, sub=" · ".join(sub_bits),
                         player=p, screen="ahl"))
    return _result("Prospect Watch", rows, limit,
                   "No prospects or AHL players tracked.",
                   note="Sorted by AHL points, then youngest."
                   if rows else "")


# ---------------------------------------------------------------------------
# League
# ---------------------------------------------------------------------------

@_safe("League Leaders", "No league stats yet.")
def build_league_leaders(game=None, gm=None, team=None, limit=5,
                         **opts):
    """Points/goals/assists/SV% leaders across NHL rosters.

    opts category=points|goals|assists|sv_pct for a pure top list.
    Preseason falls back to prior_season_stats, labelled (stats
    screen last-season leaders precedent)."""
    game, gm, team, league = _resolve(game, gm, team)
    team_name = _team_name_of(team)
    pairs = []
    for t in _nhl_teams(league):
        for p in _roster(t):
            pairs.append((p, _team_name_of(t)))
    skaters = [(p, tn) for p, tn in pairs if not _is_goalie(p)]
    goalies = [(p, tn) for p, tn in pairs if _is_goalie(p)]
    prior = bool(skaters) and max(
        (_pts(p) for p, _tn in skaters), default=0) == 0 and any(
            _int(_prior(p, "games_played")) for p, _tn in skaters)
    get = _prior if prior else _stat

    def skater_row(label, p, tn, value, unit):
        return _row("%s · %s" % (label, _name(p)),
                    "%d %s" % (value, unit),
                    sub="%dG %dA · %d GP · %s%s" % (
                        _int(get(p, "goals")), _int(get(p, "assists")),
                        _int(get(p, "games_played")), tn,
                        " · last season" if prior else ""),
                    player=p, team=tn, screen="stats",
                    bold=(tn == team_name))

    def goalie_row(p, tn):
        return _row("SV%% · %s" % _name(p),
                    "%s SV%%" % _fmt_sv(_sv_pct(p, prior)),
                    sub="%d-%d-%d · %d GP · %s%s" % (
                        _int(get(p, "wins")), _int(get(p, "losses")),
                        _int(get(p, "ot_losses")),
                        _int(get(p, "games_played")), tn,
                        " · last season" if prior else ""),
                    player=p, team=tn, screen="stats",
                    bold=(tn == team_name))

    by_pts = sorted(skaters, key=lambda t: (-_pts(t[0], prior),
                                            -_int(get(t[0], "goals")),
                                            _name(t[0])))
    by_goals = sorted(skaters, key=lambda t: (
        -_int(get(t[0], "goals")), -_pts(t[0], prior), _name(t[0])))
    by_assists = sorted(skaters, key=lambda t: (
        -_int(get(t[0], "assists")), -_pts(t[0], prior), _name(t[0])))
    qualified = [(p, tn) for p, tn in goalies
                 if _int(get(p, "games_played")) >= 3
                 and _int(get(p, "shots_against")) >= 50]
    by_sv = sorted(qualified,
                   key=lambda t: (-_sv_pct(t[0], prior), _name(t[0])))
    category = str(opts.get("category") or "").lower()
    rows = []
    if category in ("points", "goals", "assists", "sv_pct"):
        if category == "sv_pct":
            rows = [goalie_row(p, tn) for p, tn in by_sv]
        else:
            src = {"points": by_pts, "goals": by_goals,
                   "assists": by_assists}[category]
            unit = {"points": "PTS", "goals": "G",
                    "assists": "A"}[category]
            for i, (p, tn) in enumerate(src):
                val = _pts(p, prior) if category == "points" else \
                    _int(get(p, category))
                rows.append(skater_row(
                    "%d. %s" % (i + 1, _pos(p)), p, tn, val, unit))
    else:
        if by_pts and _pts(by_pts[0][0], prior):
            rows.append(skater_row("Points", by_pts[0][0],
                                   by_pts[0][1],
                                   _pts(by_pts[0][0], prior), "PTS"))
        if by_goals and _int(get(by_goals[0][0], "goals")):
            rows.append(skater_row(
                "Goals", by_goals[0][0], by_goals[0][1],
                _int(get(by_goals[0][0], "goals")), "G"))
        if by_assists and _int(get(by_assists[0][0], "assists")):
            rows.append(skater_row(
                "Assists", by_assists[0][0], by_assists[0][1],
                _int(get(by_assists[0][0], "assists")), "A"))
        if by_sv:
            rows.append(goalie_row(by_sv[0][0], by_sv[0][1]))
        for i, (p, tn) in enumerate(by_pts[1:], start=2):
            if _pts(p, prior):
                rows.append(skater_row("Points #%d" % i, p, tn,
                                       _pts(p, prior), "PTS"))
    note = "Preseason — last season's leaders." if prior and rows \
        else ""
    return _result("League Leaders", rows, limit,
                   "No league stats yet — leaders appear after "
                   "opening night.", note=note)


@_safe("Playoff Race", "No standings yet.")
def build_playoff_race(game=None, gm=None, team=None, limit=5,
                       **opts):
    """Your conference around the playoff cut line.

    Source: league.standings rows (NHL tiebreak). Cut = half the
    playoff field per conference (universe-pack rules if present,
    else 16). opts conference overrides your conference."""
    game, gm, team, league = _resolve(game, gm, team)
    team_name = _team_name_of(team)
    rows_all = _standings_rows(game, gm, league)
    if not rows_all or max(r["gp"] for r in rows_all) == 0:
        return _result("Playoff Race", [], limit,
                       "The playoff race opens after opening "
                       "night — no games played yet.")
    conf = str(opts.get("conference") or
               getattr(team, "conference", "") or "")
    conf_rows = [r for r in rows_all if r["conf"] == conf] \
        if conf else rows_all
    if len(conf_rows) < 4:
        conf_rows = rows_all
        conf = ""
    confs = {r["conf"] for r in rows_all if r["conf"]}
    playoff_total = 16
    try:
        pack = getattr(league, "universe_pack", None) or {}
        playoff_total = int((pack.get("rules") or {})
                            .get("playoff_teams") or 16)
    except Exception:
        playoff_total = 16
    cut = max(1, playoff_total // max(1, len(confs) or 1))
    if cut >= len(conf_rows) and len(conf_rows) > playoff_total // 2:
        # One conference in the data (partial/synthetic league):
        # the cut is still half the playoff field.
        cut = max(1, playoff_total // 2)
    cut = min(cut, len(conf_rows))
    # Who is in by the format being played: three a division and two wild
    # cards, unless the league seeds by conference points.
    try:
        import playoff_system
        ins = {getattr(t, "team_name", "") for side in
               playoff_system.PlayoffBracket(league)
               ._get_playoff_qualified_teams() for t in side}
    except Exception:
        ins = set()
    holders = [r for r in conf_rows if r["name"] in ins]
    if conf and len(holders) == cut:
        conf_rows = holders + [r for r in conf_rows if r["name"] not in ins]
    my_idx = next((i for i, r in enumerate(conf_rows)
                   if r["name"] == team_name), None)
    start = max(0, cut - 3)
    window = list(range(start, min(len(conf_rows), cut + 3)))
    if my_idx is not None and my_idx not in window:
        window = sorted(window + [my_idx])
    cut_pts = conf_rows[cut - 1]["pts"] if cut else 0
    rows = []
    for i in window:
        r = conf_rows[i]
        inside = i < cut
        if inside:
            cushion = r["pts"] - (conf_rows[cut]["pts"]
                                  if cut < len(conf_rows)
                                  else r["pts"])
            status = ("in by division place" if cushion < 0 else
                      "in a playoff spot" + (
                          " · %d pts clear" % cushion if cushion else
                          " · on the cut line"))
        else:
            back = cut_pts - r["pts"]
            status = ("%d pts back of the cut" % back if back > 0
                      else "out on division places")
        rows.append(_row(
            "%d. %s" % (i + 1, r["name"]), "%d PTS" % r["pts"],
            sub="%d-%d-%d · %s%s" % (
                r["w"], r["l"], r["otl"], status,
                " · cut line below" if i == cut - 1 else ""),
            team=r["name"], screen="standings",
            bold=(r["name"] == team_name)))
    note = ("%s · top %d make it" % (conf or "League", cut)) \
        if rows else ""
    return _result("Playoff Race", rows, limit,
                   "No standings yet.", note=note)


@_safe("Around the League", "No results yet.")
def build_around_league(game=None, gm=None, team=None, limit=5,
                        **opts):
    """Most recent final scores league-wide.

    Source: gm.game_results (regular season; preseason only when
    that is all there is, labelled PRE)."""
    game, gm, team, league = _resolve(game, gm, team)
    team_name = _team_name_of(team)
    results = _results(game, gm)
    regular = [r for r in results if not r.get("preseason")]
    pool = regular or results
    seen, games = set(), []
    for r in pool:
        home, away = _result_teams(r)
        hs, aws = r.get("home_score"), r.get("away_score")
        if not home or not away or hs is None or aws is None:
            continue
        key = (str(r.get("date")), home, away, hs, aws)
        if key in seen:
            continue
        seen.add(key)
        games.append((_as_date(r.get("date")), home, away,
                      _int(hs), _int(aws), r))
    games.sort(key=lambda g: (g[0] is not None, g[0]))
    rows = []
    for d, home, away, hs, aws, r in reversed(games):
        nick = lambda n: n.split()[-1] if n.split() else n
        tags = []
        if r.get("preseason"):
            tags.append("PRE")
        if r.get("shootout"):
            tags.append("SO")
        elif r.get("overtime"):
            tags.append("OT")
        rows.append(_row(
            "%s %d–%d %s" % (nick(away), aws, hs, nick(home)),
            _fmt_date_short(d),
            sub=" · ".join([away + " at " + home] + tags),
            screen="schedule",
            bold=team_name in (home, away)))
    return _result("Around the League", rows, limit,
                   "No results yet this season.")


@_safe("Headlines", "No headlines yet.")
def build_headlines(game=None, gm=None, team=None, limit=5, **opts):
    """Latest news-wire headlines (inbox subjects as fallback).

    Source: game/gm.news_log {date, story} (hub ticker precedent;
    dated items older than 21 days drop)."""
    game, gm, team, league = _resolve(game, gm, team)
    today = _today(game, gm)
    raw = []
    for src in (game, gm):
        raw = list(getattr(src, "news_log", None) or [])
        if raw:
            break
    items, seen = [], set()
    for entry in raw:
        if isinstance(entry, dict):
            text = str(entry.get("story")
                       or entry.get("headline") or "").strip()
            when = _as_date(entry.get("date"))
        else:
            text = str(getattr(entry, "headline", None)
                       or getattr(entry, "story", None)
                       or entry).strip()
            when = _as_date(getattr(entry, "date", None))
        if len(text) <= 8 or text in seen:
            continue
        if today is not None and when is not None:
            age = (today - when).days
            if not (0 <= age <= 21):
                continue
        seen.add(text)
        items.append((when, text))
    items.sort(key=lambda t: (t[0] is not None, t[0]))
    rows = [_row(text, _fmt_date_short(when), screen="news")
            for when, text in reversed(items)]
    if not rows:
        for m in _inbox(team):
            if _msg_field(m, "is_archived"):
                continue
            subject = str(_msg_field(m, "subject", "") or "").strip()
            if subject:
                rows.append(_row(
                    subject,
                    str(_msg_field(m, "sender", "") or ""),
                    sub="From your inbox", screen="inbox",
                    bold=not _msg_field(m, "is_read")))
    return _result("Headlines", rows, limit,
                   "No headlines yet — the wire warms up once "
                   "games start.")


# ---------------------------------------------------------------------------
# Yours
# ---------------------------------------------------------------------------

@_safe("Rival Watch", "No rival set.")
def build_rival_watch(game=None, gm=None, team=None, limit=5, **opts):
    """Summary of your rival: record, form, scorer, goalie, next
    meeting, head-to-head.

    Rival from opts rival_name, else the strongest team_team
    rivalry involving you in league.rivalries (read-only)."""
    game, gm, team, league = _resolve(game, gm, team)
    team_name = _team_name_of(team)
    rival_name = str(opts.get("rival_name") or "").strip()
    intensity = None
    if not rival_name:
        best = None
        for r in (getattr(league, "rivalries", None) or []):
            if not isinstance(r, dict) \
                    or r.get("kind") not in (None, "team_team"):
                continue
            a = str(r.get("a_name") or "")
            b = str(r.get("b_name") or "")
            if team_name not in (a, b):
                continue
            other = b if a == team_name else a
            score = _int(r.get("intensity"))
            if other and (best is None or score > best[0]):
                best = (score, other)
        if best:
            intensity, rival_name = best
    if not rival_name:
        return _result("Rival Watch", [], limit,
                       "No rival set — pick one in Customize "
                       "Home Screen.")
    rival = next((t for t in _nhl_teams(league)
                  if _team_name_of(t) == rival_name), None)
    if rival is None:
        return _result("Rival Watch", [], limit,
                       "Rival %s not found in the league."
                       % rival_name)
    rows = []
    standings = _standings_rows(game, gm, league)
    mine = next((r for r in standings if r["name"] == team_name),
                None)
    theirs = next((r for r in standings if r["name"] == rival_name),
                  None)
    if theirs is not None:
        conf_rows = [r for r in standings
                     if r["conf"] == theirs["conf"]]
        rank = next((i + 1 for i, r in enumerate(conf_rows)
                     if r["name"] == rival_name), None)
        bits = []
        if theirs["division"]:
            bits.append(theirs["division"])
        if rank and theirs["gp"]:
            bits.append("%s in %s" % (_ordinal(rank),
                                      theirs["conf"] or "league"))
        if mine is not None and theirs["gp"]:
            gap = theirs["pts"] - mine["pts"]
            bits.append("level with you" if gap == 0 else
                        "%d pts %s you" % (abs(gap),
                                           "ahead of" if gap > 0
                                           else "behind"))
        if intensity is not None:
            bits.append("rivalry intensity %d" % intensity)
        rows.append(_row(rival_name,
                         "%d-%d-%d · %d PTS" % (theirs["w"],
                                                theirs["l"],
                                                theirs["otl"],
                                                theirs["pts"])
                         if theirs["gp"] else "No games yet",
                         sub=" · ".join(bits), team=rival_name,
                         screen="team", bold=True))
    w, l, otl, streak, played = _team_form(game, gm, rival_name, 10)
    if played:
        rows.append(_row("Last 10", "%d-%d-%d" % (w, l, otl),
                         sub="Streak %s" % streak if streak else "",
                         team=rival_name, screen="schedule"))
    skaters = [p for p in _roster(rival) if not _is_goalie(p)]
    if skaters:
        prior = max((_pts(p) for p in skaters), default=0) == 0 \
            and any(_int(_prior(p, "games_played")) for p in skaters)
        top = max(skaters, key=lambda p: _pts(p, prior))
        if _pts(top, prior):
            get = _prior if prior else _stat
            rows.append(_row(
                "Top scorer · %s" % _name(top),
                "%d PTS" % _pts(top, prior),
                sub="%dG %dA · %d GP%s" % (
                    _int(get(top, "goals")),
                    _int(get(top, "assists")),
                    _int(get(top, "games_played")),
                    " · last season" if prior else ""),
                player=top, team=rival_name, screen="stats"))
    goalies = [p for p in _roster(rival) if _is_goalie(p)]
    if goalies:
        goalies.sort(key=lambda p: -_int(_stat(p, "games_played")))
        g = goalies[0]
        if _int(_stat(g, "games_played")):
            right, bits = _goalie_line(g)
            rows.append(_row("In net · %s" % _name(g), right,
                             sub=" · ".join(bits), player=g,
                             team=rival_name, screen="stats"))
    today = _today(game, gm)
    meetings = []
    for entry in _schedule(league):
        g = _sched_game(entry)
        if g and {g[1], g[2]} == {team_name, rival_name}:
            meetings.append(g)
    meetings.sort()
    nxt = next((g for g in meetings
                if today is None or g[0] >= today), None)
    if nxt:
        rows.append(_row("Next meeting", _fmt_date(nxt[0]),
                         sub="%s at %s%s" % (nxt[2], nxt[1],
                                             " · preseason"
                                             if nxt[3] else ""),
                         team=rival_name, screen="schedule"))
    h2h_w = h2h_l = 0
    for r in _results(game, gm):
        if r.get("preseason"):
            continue
        home, away = _result_teams(r)
        if {home, away} != {team_name, rival_name}:
            continue
        winner = _team_name_of(r.get("winner"))
        if winner == team_name:
            h2h_w += 1
        elif winner == rival_name:
            h2h_l += 1
    if h2h_w or h2h_l:
        rows.append(_row("Head-to-head", "%d-%d" % (h2h_w, h2h_l),
                         sub="Your record vs %s this season"
                         % rival_name,
                         team=rival_name, screen="schedule"))
    return _result("Rival Watch", rows, limit,
                   "No data on %s yet." % rival_name)


@_safe("Pinned Players", "No players pinned yet.")
def build_pinned_players(game=None, gm=None, team=None, limit=5,
                         **opts):
    """Your pinned players, wherever they play.

    opts pinned_ids / pinned_names / pinned (ids or names, matched
    across NHL rosters + your AHL/prospect pool)."""
    game, gm, team, league = _resolve(game, gm, team)
    wanted = []
    for key in ("pinned_ids", "pinned_names", "pinned"):
        val = opts.get(key)
        if isinstance(val, (list, tuple)):
            wanted.extend(str(v) for v in val if str(v).strip())
        elif val:
            wanted.append(str(val))
    if not wanted:
        return _result("Pinned Players", [], limit,
                       "No players pinned yet — pin players in "
                       "Customize Home Screen.")
    pool = []
    for t in _nhl_teams(league):
        for p in _roster(t):
            pool.append((p, _team_name_of(t)))
    for p in _roster(team, "ahl_roster", "prospects"):
        if all(p is not q for q, _tn in pool):
            pool.append((p, _team_name_of(team)))
    by_id = {str(getattr(p, "id", "")): (p, tn) for p, tn in pool}
    by_name = {_name(p).lower(): (p, tn) for p, tn in pool}
    rows, missing = [], 0
    for want in wanted:
        hit = by_id.get(want) or by_name.get(want.lower())
        if hit is None:
            missing += 1
            continue
        p, tn = hit
        gp = _int(_stat(p, "games_played"))
        prior = not gp and _int(_prior(p, "games_played")) > 0
        get = _prior if prior else _stat
        if _is_goalie(p) and (gp or prior):
            right, bits = _goalie_line(p, prior=prior)
        elif gp or prior:
            right = "%dG %dA · %d PTS" % (
                _int(get(p, "goals")), _int(get(p, "assists")),
                _pts(p, prior))
            bits = ["%d GP" % _int(get(p, "games_played"))]
        else:
            right, bits = "No games yet", []
        if prior:
            bits.insert(0, "Last season")
        bits.append(tn)
        if _contract_salary(p):
            bits.append("%s · %d yr(s)" % (
                _money(_contract_salary(p)), _contract_years(p)))
        out, games, desc, ir = _injury_bits(p)
        if out:
            bits.append("%s%s" % (ir or "INJ",
                                  " · %d games out" % games
                                  if games else ""))
        rows.append(_row("%s  %s" % (_name(p), _pos(p)), right,
                         sub=" · ".join(b for b in bits if b),
                         player=p, team=tn, screen="player"))
    note = ("%d pinned player%s not found in the league."
            % (missing, "s" if missing != 1 else "")) if missing \
        else ""
    return _result("Pinned Players", rows, limit,
                   "Pinned players not found in the league.",
                   note=note)


_MILESTONES_SKATER = (
    ("career_goals", "goals", (50, 100, 200, 300, 400, 500, 600, 700), 12),
    ("career_assists", "assists", (100, 200, 300, 400, 500, 600, 800,
                                   1000), 12),
    ("career_points", "points", (100, 250, 500, 750, 1000, 1250,
                                 1500), 18),
    ("career_games", "games", (100, 250, 500, 1000, 1500), 25),
)
_MILESTONES_GOALIE = (
    ("career_wins", "wins", (50, 100, 200, 300), 8),
    ("career_shutouts", "shutouts", (10, 25, 50, 75, 100), 4),
    ("career_games_goalie", "games", (100, 300, 500), 20),
)


@_safe("Milestone Watch", "No milestones in reach.")
def build_milestone_watch(game=None, gm=None, team=None, limit=5,
                          **opts):
    """Your players closing on career round numbers.

    Source: flat career_* totals (stats screen milestone marks,
    extended down for young careers). opts scope="league" widens
    to every NHL roster."""
    game, gm, team, league = _resolve(game, gm, team)
    if str(opts.get("scope") or "").lower() == "league":
        pool = [(p, _team_name_of(t)) for t in _nhl_teams(league)
                for p in _roster(t)]
    else:
        pool = [(p, _team_name_of(team)) for p in _roster(team)]
    hits = []
    for p, tn in pool:
        defs = _MILESTONES_GOALIE if _is_goalie(p) \
            else _MILESTONES_SKATER
        for attr, label, marks, within in defs:
            current = _int(getattr(p, attr, 0))
            if current <= 0:
                continue
            target = next((m for m in marks if m > current), None)
            if target is None or target - current > within:
                continue
            hits.append((target - current, p, tn, label, target,
                         current))
    hits.sort(key=lambda h: (h[0], -h[5], _name(h[1])))
    rows = []
    for needed, p, tn, label, target, current in hits:
        rows.append(_row(
            "%s  %s" % (_name(p), _pos(p)),
            "%d %s from %d" % (needed, {"goals": "G", "assists": "A",
                                        "points": "PTS", "wins": "W",
                                        "shutouts": "SO",
                                        "games": "GP"}[label],
                               target),
            sub="%d career %s%s" % (
                current, label,
                " · " + tn if tn != _team_name_of(team) else ""),
            player=p, team=tn, screen="stats",
            bold=needed <= 3))
    return _result("Milestone Watch", rows, limit,
                   "No one is closing in on a career milestone "
                   "right now.")


@_safe("Trophy Case", "No trophies yet.")
def build_trophy_case(game=None, gm=None, team=None, limit=5, **opts):
    """Franchise silverware + your players' career accolades.

    Source: gm.league_history.seasons (champion / runner_up /
    presidents_trophy) and roster career_accolades."""
    game, gm, team, league = _resolve(game, gm, team)
    team_name = _team_name_of(team)
    hist = (getattr(gm, "league_history", None)
            or getattr(game, "league_history", None)
            or getattr(league, "history", None))
    seasons = [s for s in (getattr(hist, "seasons", None) or [])
               if isinstance(s, dict)]
    seasons.sort(key=lambda s: _int(s.get("year")), reverse=True)
    rows, cups = [], 0
    for s in seasons:
        year = s.get("year", "")
        if s.get("champion") == team_name:
            cups += 1
            bits = []
            if s.get("runner_up"):
                bits.append("def. %s%s" % (
                    s["runner_up"],
                    " " + str(s["series_score"])
                    if s.get("series_score") else ""))
            if s.get("conn_smythe"):
                bits.append("Conn Smythe: %s" % s["conn_smythe"])
            rows.append(_row("Stanley Cup · %s" % year, "Champions",
                             sub=" · ".join(bits), team=team_name,
                             screen="history", bold=True))
        elif s.get("runner_up") == team_name:
            rows.append(_row("Stanley Cup Final · %s" % year,
                             "Runner-up",
                             sub="Lost to %s%s" % (
                                 s.get("champion", "?"),
                                 " " + str(s["series_score"])
                                 if s.get("series_score") else ""),
                             team=team_name, screen="history"))
        if s.get("presidents_trophy") == team_name:
            rows.append(_row("Presidents' Trophy · %s" % year,
                             "Best record", team=team_name,
                             screen="history"))
    for p in _roster(team):
        for acc in (getattr(p, "career_accolades", None) or []):
            if not isinstance(acc, dict) or not acc.get("award"):
                continue
            award = str(acc["award"]).replace("_", " ").title()
            rows.append(_row("%s · %s" % (award, acc.get("year", "")),
                             _name(p), sub="Career accolade",
                             player=p, team=team_name,
                             screen="history"))
    note = ("%d Stanley Cup%s in this career"
            % (cups, "s" if cups != 1 else "")) if cups else ""
    return _result("Trophy Case", rows, limit,
                   "No trophies in the case yet — championships "
                   "and awards will land here.", note=note)


# ---------------------------------------------------------------------------
# registry
# ---------------------------------------------------------------------------

WIDGET_BUILDERS = {
    "cap_expiring": build_cap_expiring,
    "trade_watch": build_trade_watch,
    "draft_picks": build_draft_picks,
    "key_dates": build_key_dates,
    "goalie_tandem": build_goalie_tandem,
    "special_teams": build_special_teams,
    "injury_timeline": build_injury_timeline,
    "line_performance": build_line_performance,
    "morale_chemistry": build_morale_chemistry,
    "league_leaders": build_league_leaders,
    "playoff_race": build_playoff_race,
    "around_league": build_around_league,
    "rival_watch": build_rival_watch,
    "pinned_players": build_pinned_players,
    "prospect_watch": build_prospect_watch,
    "milestone_watch": build_milestone_watch,
    "trophy_case": build_trophy_case,
    "headlines": build_headlines,
}

# key -> (category, label, description) for the Customize picker.
WIDGET_META = {
    "cap_expiring": ("Front Office", "Cap & Expiring",
                     "Expiring contracts and cap space"),
    "trade_watch": ("Front Office", "Trade Watch",
                    "Offers, block interest and deadline countdown"),
    "draft_picks": ("Front Office", "Draft Picks",
                    "Pick capital by year, extras and gaps"),
    "key_dates": ("Front Office", "Key Dates",
                  "Deadline, draft, free agency countdowns"),
    "goalie_tandem": ("Team", "Goalie Tandem",
                      "Workload, record and save percentage"),
    "special_teams": ("Team", "Special Teams",
                      "Power play / penalty kill with last-10 trend"),
    "injury_timeline": ("Team", "Injury Timeline",
                        "Who is out and roughly when they return"),
    "line_performance": ("Team", "Line Performance",
                         "Lines and pairings, combined production"),
    "morale_chemistry": ("Team", "Morale & Chemistry",
                         "Room morale average, bands and concerns"),
    "prospect_watch": ("Team", "Prospect Watch",
                       "AHL and prospect pool production"),
    "league_leaders": ("League", "League Leaders",
                       "Points, goals, assists and SV% leaders"),
    "playoff_race": ("League", "Playoff Race",
                     "Your conference around the cut line"),
    "around_league": ("League", "Around the League",
                      "Latest final scores"),
    "headlines": ("League", "Headlines",
                  "Latest news-wire headlines"),
    "rival_watch": ("Yours", "Rival Watch",
                    "Your rival's record, form and next meeting"),
    "pinned_players": ("Yours", "Pinned Players",
                       "Players you pinned, wherever they play"),
    "milestone_watch": ("Yours", "Milestone Watch",
                        "Career round numbers in reach"),
    "trophy_case": ("Yours", "Trophy Case",
                    "Championships, finals and accolades"),
}
