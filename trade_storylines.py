# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Storyline-aware trade context (additive).

Computes situational modifiers for the AI trade logic from live league
state: standings stance (buyer/seller), streaks, rivalries, and deadline
urgency. Everything here is a *nudge* on top of trade_engine's core
evaluation -- the ratio/needs/greed logic is untouched. Neutral default
(greed_mult 1.0, no notes) means no behavior change when storylines are
absent or unavailable.
"""


# Tuning (conservative: storylines whisper, they don't shout)
_BUYER_MULT = 0.92        # contender: will overpay a little to win now
_SELLER_MULT = 0.95       # seller: eager to move pieces for futures
_BUBBLE_MULT = 0.97       # playoff bubble: slight buyer lean
_LOSING_STREAK_MULT = 0.95  # 4+ losses: shake-up urgency
_WINNING_STREAK_MULT = 1.05  # 5+ wins: don't fix what isn't broken
_DEADLINE_BUYER_DROP = 0.10  # max extra buyer desperation at 3 PM
_DEADLINE_SELLER_DROP = 0.06


def _league(app):
    gm = getattr(app, 'game_manager', None)
    return getattr(gm, 'league', None) or getattr(app, 'league', None)


def game_results(app, league=None):
    """Finished games, oldest first. The list lives on the GameManager."""
    league = league if league is not None else _league(app)
    for owner in (getattr(app, 'game_manager', None),
                  getattr(league, '_game_manager', None), app, league):
        res = getattr(owner, 'game_results', None)
        if isinstance(res, list) and res:
            return res
    return []


def _club_name(side):
    return getattr(side, 'team_name', side)


def _standings_rows(app):
    league = _league(app)
    try:
        st = getattr(league, 'standings', {}) or {}
    except Exception:
        return []
    rows = []
    for name, rec in st.items():
        try:
            pts = int(rec.get('Points', rec.get('points', 0)))
        except Exception:
            pts = 0
        gp = sum(int(rec.get(k, rec.get(k.lower(), 0)) or 0)
                 for k in ("Wins", "Losses", "OTL")) \
            if hasattr(rec, "get") else 0
        rows.append((name, pts, gp))
    # Points per game: clubs haven't all played the same number.
    rows.sort(key=lambda r: (-(r[1] / r[2] if r[2] else 0.0), -r[2],
                             str(r[0])))
    return [(name, pts) for name, pts, _gp in rows]


def _conference_of(app, team_name):
    league = _league(app)
    try:
        for t in getattr(league, 'teams', []):
            if getattr(t, 'team_name', None) == team_name:
                return getattr(t, 'conference', None)
    except Exception:
        pass
    return None


_STANCE_CACHE = {}


def _all_stances(app):
    """All stances in one O(teams) pass, cached on the standings
    fingerprint. stance() was O(teams^2) (conference scan per row)
    and called ~10k times per market day -- a top process_market cost."""
    league = _league(app)
    rows = _standings_rows(app)
    if not rows:
        return {}
    conf = {}
    try:
        for t in getattr(league, 'teams', []) or []:
            conf[getattr(t, 'team_name', None)] = getattr(t, 'conference', None)
    except Exception:
        pass
    key = (id(league), tuple(rows),
           tuple(sorted((str(k), str(v)) for k, v in conf.items())))
    hit = _STANCE_CACHE.get(key)
    if hit is not None:
        return hit
    pts = dict(rows)
    out = {}
    by_conf = {}
    for n, _p in rows:
        by_conf.setdefault(conf.get(n), []).append(n)
    for names in by_conf.values():
        line_pts = pts.get(names[7], 0) if len(names) >= 8 else 0
        for rank, n in enumerate(names):
            if rank < 4:
                out[n] = 'buyer'
            elif len(names) - rank <= 5:
                out[n] = 'seller'
            elif abs(pts.get(n, 0) - line_pts) <= 6:
                out[n] = 'bubble'
            else:
                out[n] = 'neutral'
    if len(_STANCE_CACHE) > 8:
        _STANCE_CACHE.clear()
    _STANCE_CACHE[key] = out
    return out


_STANCE_TODAY = [None, {}]


def _table_token(app):
    """Changes whenever the table can have: a new day, a game played, or
    any club's record. None when it can't be read."""
    league = _league(app)
    try:
        st = league.standings
        res = game_results(app)
        return (id(league), id(st), len(st), len(league.teams), len(res),
                id(res[-1]) if res else 0,
                str(getattr(app, 'current_date', '')),
                hash(tuple([r.get('Points', r.get('points', 0))
                            for r in st.values()])))
    except Exception:
        return None


def stance(app, team_name):
    """'buyer' | 'seller' | 'bubble' | 'neutral' from conference rank."""
    token = _table_token(app)
    if token is None or token != _STANCE_TODAY[0]:
        _STANCE_TODAY[:] = [token, _all_stances(app)]
    return _STANCE_TODAY[1].get(team_name, 'neutral')


_STREAK_CACHE = {}


def _streak(app, team_name):
    """Signed streak: +N wins / -N losses, 0 if unknown."""
    league = _league(app)
    _res = game_results(app)
    # The list is trimmed, so its length repeats: add the last game.
    _last = _res[-1] if _res else None
    _ck = (id(league), len(_res), id(_last), team_name)
    if _ck in _STREAK_CACHE:
        return _STREAK_CACHE[_ck]
    _val = _streak_uncached(app, team_name)
    if len(_STREAK_CACHE) > 512:
        _STREAK_CACHE.clear()
    _STREAK_CACHE[_ck] = _val
    return _val


def _streak_uncached(app, team_name):
    streak = 0
    for g in reversed(game_results(app)):
        try:
            if g.get('preseason'):
                continue
            home = _club_name(g.get('home_team', g.get('home')))
            away = _club_name(g.get('away_team', g.get('away')))
            if team_name not in (home, away):
                continue
            hs = g.get('home_score', g.get('home_goals'))
            aws = g.get('away_score', g.get('away_goals'))
            if hs is None or aws is None:
                continue
            won = (hs > aws and home == team_name) or \
                  (aws > hs and away == team_name)
            if streak == 0:
                streak = 1 if won else -1
            elif (won and streak > 0) or (not won and streak < 0):
                streak += 1 if won else -1
            else:
                break
        except Exception:
            continue
    return streak


def _rivalry_intensity(app, team_a, team_b):
    """0-100 team-vs-team rivalry intensity, 0 if none.

    Indexed on the league (qa_beta8_perf): the linear scan ran
    676 calls x ~950 rivalries / 3 advance days. The index maps
    each unordered name pair to max intensity and is validated by
    (len, total intensity) so appends and intensity bumps rebuild
    it; semantics identical to the scan (both names among the
    entry's four name fields, kind containing 'team')."""
    league = _league(app)
    try:
        rivalries = getattr(league, 'rivalries', []) or []
    except Exception:
        return 0
    try:
        total = 0
        for r in rivalries:
            try:
                total += int(r.get('intensity', 0) or 0)
            except Exception:
                continue
        cached = getattr(league, '_rivalry_index_cache', None)
        if cached is not None and cached[0] == len(rivalries) \
                and cached[1] == total:
            index = cached[2]
        else:
            index = {}
            for r in rivalries:
                try:
                    if 'team' not in str(r.get('kind', '')):
                        continue
                    names = {str(r.get('a_name', '')),
                             str(r.get('b_name', '')),
                             str(r.get('a', '')), str(r.get('b', ''))}
                    inten = int(r.get('intensity', 0) or 0)
                    for x in names:
                        for y in names:
                            if x < y:
                                key = (x, y)
                                if inten > index.get(key, 0):
                                    index[key] = inten
                except Exception:
                    continue
            try:
                league._rivalry_index_cache = (len(rivalries), total,
                                               index)
            except Exception:
                pass
        if team_a == team_b:
            # Scan semantics: both names in the set == name present.
            return max((v for (x, y), v in index.items()
                        if x == team_a or y == team_a), default=0)
        key = (team_a, team_b) if team_a < team_b else (team_b, team_a)
        return index.get(key, 0)
    except Exception:
        return 0

def _deadline_progress(app):
    try:
        from trade_deadline_manager import get_deadline_manager
        mgr = get_deadline_manager(getattr(app, 'game_manager', None))
        if mgr.clock_active():
            return mgr.clock_progress()
    except Exception:
        pass
    return 0.0


def situational_context(app, team, partner=None):
    """Additive trade context for one AI team.

    Returns {'greed_mult': float, 'notes': [str]}. Multiply the AI's greed
    threshold by greed_mult: < 1 = more eager to deal, > 1 = drives a
    harder bargain.

    Also carries 'rivalry_intensity01' (0..1, Wave B D40 gate) and 'stance'
    ('buyer'/'seller'/'bubble'/'neutral', Wave B D40/D42) -- "" / 0.0 when
    the caller has no app context.
    """
    ctx = {'greed_mult': 1.0, 'notes': []}
    try:
        name = getattr(team, 'team_name', '')
        if not name:
            return ctx

        mult = 1.0
        notes = []

        # Standings stance: contenders buy, cellar teams sell
        st = stance(app, name)
        # Wave B (D40/D42): the stance itself, for the rivalry gate and the
        # stinginess pass. Additive key -- "" when unknown.
        try:
            ctx['stance'] = str(st or "")
        except Exception:
            ctx['stance'] = ""
        if st == 'buyer':
            mult *= _BUYER_MULT
            notes.append('buying for a Cup run')
        elif st == 'seller':
            mult *= _SELLER_MULT
            notes.append('selling')
        elif st == 'bubble':
            mult *= _BUBBLE_MULT
            notes.append('in the playoff hunt')

        # Streaks: losing skids force shake-ups; win streaks breed patience
        sk = _streak(app, name)
        if sk <= -4:
            mult *= _LOSING_STREAK_MULT
            notes.append(f'{abs(sk)}-game skid -- shake-up urgency')
        elif sk >= 5:
            mult *= _WINNING_STREAK_MULT
            notes.append(f'{sk}-game win streak -- no need to tinker')

        # Rivalries: priced by the Wave B circumstantial gate
        # (trade_engine.rivalry_trade_gate -- open / taxed / closed), not
        # here. The note stays so the talking points can name the bad
        # blood; the gate owns the number, on both the direct and market
        # paths. (B41's old +2% mirror retired with the gate.)
        if partner is not None:
            pname = getattr(partner, 'team_name', '')
            inten = _rivalry_intensity(app, name, pname)
            # Wave B (D40): the raw intensity, 0..1, for the circumstantial
            # rivalry gate in trade_engine (open / taxed / closed). Additive
            # key -- 0.0 when the caller has no app context (gate stays
            # open, never blocks blind).
            try:
                ctx['rivalry_intensity01'] = max(
                    0.0, min(1.0, float(inten) / 100.0))
            except Exception:
                ctx['rivalry_intensity01'] = 0.0
            if inten >= 50:
                notes.append('bitter rivals -- premium demanded')

        # GM stature: the league judges YOU. Personal gm_gm heat was
        # invisible here (only team_team counted) -- a GM you burned
        # taxes you harder than any team rivalry. Stature moves the
        # needle softly: respect earns a small discount, a clown
        # reputation gets you squeezed. Additive; the clamp below keeps
        # it a whisper.
        if partner is not None:
            try:
                import reputation_system as _rs
                _gmult, _gnotes = _rs.gm_trade_greed_mult(
                    _league(app), partner, team)
                mult *= _gmult
                notes.extend(_gnotes)
            except Exception:
                pass

        # Deadline rush: as 3 PM nears, buyers get desperate, sellers deal
        prog = _deadline_progress(app)
        if prog > 0:
            if st in ('buyer', 'bubble'):
                mult *= (1.0 - _DEADLINE_BUYER_DROP * prog)
                if prog > 0.66:
                    notes.append('deadline looming -- getting desperate')
            elif st == 'seller':
                mult *= (1.0 - _DEADLINE_SELLER_DROP * prog)

        # Clamp: storylines whisper, never shout
        mult = max(0.80, min(1.30, mult))
        ctx['greed_mult'] = mult
        ctx['notes'] = notes
        return ctx
    except Exception:
        return ctx


def ai_initiative_odds(app, team):
    """How likely is this AI team to *start* a trade (deadline week)?

    Returns 0.0-1.0. Buyers and desperate teams shop; win-streak teams
    and rivals of the user mostly stand pat.
    """
    try:
        st = stance(app, getattr(team, 'team_name', ''))
        base = {'buyer': 0.55, 'bubble': 0.35, 'seller': 0.45,
                'neutral': 0.15}.get(st, 0.15)
        sk = _streak(app, getattr(team, 'team_name', ''))
        if sk <= -4:
            base += 0.15
        prog = _deadline_progress(app)
        base += 0.25 * prog  # everyone shops more as 3 PM nears
        return max(0.05, min(0.9, base))
    except Exception:
        return 0.15
