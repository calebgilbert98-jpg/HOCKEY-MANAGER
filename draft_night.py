# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Draft night systems for Puck Dynasty: ticker, pick valuation, draft grades.

Pure logic, no GUI. Powers the Entry Draft war room.
"""
from __future__ import annotations
import importlib  # R18 deferred Tk-module imports

import hashlib
import logging
import random
from typing import Dict, List, Tuple

_logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Ticker commentary
# ---------------------------------------------------------------------------

TICKER_TEMPLATES = [
    "Pick #{pick}: {team} select {player} ({pos}).",
    "#{pick} — {player} is off the board to {team}.",
    "{team} take {player} at #{pick}.",
    "With the #{pick} pick, {team} grab {pos} {player}.",
    "{player} heads to {team} at #{pick}.",
    "Draft floor buzz: {team} love {player}'s upside at #{pick}.",
    "#{pick}: {team} go with {player}.",
]

STEAL_TEMPLATES = [
    "{player} at #{pick} could be the steal of the draft for {team}.",
    "Great value for {team}: {player} slips to #{pick}.",
]

REACH_TEMPLATES = [
    "Bold move: {team} reach for {player} at #{pick}.",
    "A surprise at #{pick} — {team} take {player} earlier than expected.",
]


def ticker_line(overall: int, team_name: str, player, round_num: int,
                reach: bool = False, steal: bool = False, rng=None) -> str:
    """One ticker line for a completed pick.

    rng: an optional random.Random (or the random module). The war room
    passes its per-draft RNG so replays are deterministic; headless callers
    may pass a seeded RNG. None = legacy global-random behavior.
    """
    _r = rng if rng is not None else random
    try:
        pos = player.primary_position.value
    except Exception:
        pos = "?"
    name = getattr(player, 'full_name', str(player))
    if steal:
        tpl = _r.choice(STEAL_TEMPLATES)
    elif reach:
        tpl = _r.choice(REACH_TEMPLATES)
    else:
        tpl = _r.choice(TICKER_TEMPLATES)
    return tpl.format(pick=overall, team=team_name, player=name, pos=pos,
                      round=round_num)


# ---------------------------------------------------------------------------
# Pick + player valuation for grades and draft-day trades
# ---------------------------------------------------------------------------

def pick_slot_value(overall: int) -> int:
    """Expected value of a draft slot by overall pick number."""
    if overall < 1:
        return 50
    return max(20, int(3000 * (0.965 ** (overall - 1))))


# Audit2 #6: D+ was missing -> default 520 = C (inversion).  All
# twelve rungs, monotonic; registry-tested in
# tests/test_fresh_audit2_guards.py.
POT_VALUES = {'F': 60, 'D': 170, 'D+': 245, 'C-': 320, 'C': 520,
              'C+': 850, 'B-': 1250, 'B': 1850, 'B+': 2650,
              'A-': 3700, 'A': 5100, 'A+': 7200}
_POT_VALUES = POT_VALUES
HEAD_SCOUT_POT_VALUES = {"A+": 99, "A": 96, "A-": 92, "B+": 88,
                         "B": 84, "B-": 80, "C+": 76, "C": 72,
                         "C-": 68, "D+": 64, "D": 60, "F": 50}


def drafted_player_value(player, team=None) -> int:
    """Belief grade + belief overall (audit2 #4/#6): was consensus
    grade with D+ defaulting to C value, plus sealed true OVR tier."""
    from grade_ladder import grade_value
    try:
        from scouting_profiles import perceived_potential_grade
        grade = perceived_potential_grade(player, team=team)
    except Exception:
        grade = ""
    base = grade_value(grade, POT_VALUES, POT_VALUES['F'])
    try:
        from attribute_composites import tier_proxy_overall as _tpo_dv
        from scouting_profiles import belief_overall_fail_closed
        _bel = belief_overall_fail_closed(player, team=team)
        # Same floor as the public board (calculate_draft_ranking).
        base += (max(66, _tpo_dv(_bel)) - 35) * 8
    except Exception:
        pass
    return int(base)


def draft_grades(picks_made: List[Tuple[str, int, object]]) -> List[Tuple[str, str, float]]:
    """Grade every team's draft. Returns [(team, grade, score)] sorted best-first."""
    by_team: Dict[str, List[Tuple[int, object]]] = {}
    for team_name, overall, player in picks_made:
        by_team.setdefault(team_name, []).append((overall, player))
    ratios = []
    for team_name, picks in by_team.items():
        expected = sum(pick_slot_value(o) for o, _ in picks)
        actual = sum(drafted_player_value(p) for _, p in picks)
        ratios.append((team_name, (actual / expected) if expected else 1.0))
    ratios.sort(key=lambda r: r[1], reverse=True)
    # Curve grades by percentile so the spread is always meaningful
    n = len(ratios)
    results = []
    for i, (team_name, ratio) in enumerate(ratios):
        pct = i / max(1, n - 1)
        if pct <= 0.10:
            grade = 'A+'
        elif pct <= 0.30:
            grade = 'A'
        elif pct <= 0.45:
            grade = 'B+'
        elif pct <= 0.60:
            grade = 'B'
        elif pct <= 0.75:
            grade = 'C'
        elif pct <= 0.90:
            grade = 'D'
        else:
            grade = 'F'
        results.append((team_name, grade, ratio))
    return results


GRADE_COLORS = {'A+': '#46c93a', 'A': '#46c93a', 'A-': '#7bd747',
                'B+': '#7bd747', 'B': '#a3d84b', 'B-': '#c9d44b',
                'C+': '#e8d44b', 'C': '#e8b93c', 'C-': '#e09a3c',
                'D+': '#d97f3c', 'D': '#d96a4b', 'F': '#e74c3c'}


def grade_color(grade: str) -> str:
    from grade_ladder import normalize_grade
    return GRADE_COLORS.get(normalize_grade(grade) or '', '#e8ecf4')


# ---------------------------------------------------------------------------
# Shared draft conductor (war room AI + headless auto-draft use ONE path)
# ---------------------------------------------------------------------------

def get_head_scout(team):
    """Return the team's Head Scout staff member, or None. Never raises."""
    try:
        for s in (getattr(team, 'staff', None) or []):
            try:
                role = getattr(s, 'role', None)
                if getattr(role, 'name', '') == 'HEAD_SCOUT':
                    return s
            except Exception:
                continue
    except Exception:
        pass
    return None


def team_delegates_to_scout(team) -> bool:
    """True when the club lets its head scout make draft picks.

    Explicit opt-in via team.draft_scout_delegate, OR an elite head scout
    (judging ability + potential both 80+) the GM trusts with the board.
    Never raises.
    """
    try:
        if bool(getattr(team, 'draft_scout_delegate', False)):
            return True
    except Exception:
        pass
    try:
        scout = get_head_scout(team)
        if scout is None:
            return False
        jpa = int(getattr(scout, 'judging_player_ability', 0) or 0)
        jpp = int(getattr(scout, 'judging_player_potential', 0) or 0)
        return jpa >= 80 and jpp >= 80
    except Exception:
        return False


def head_scout_pick(team, available, team_board, needs, round_num,
                    priority, rng, overall=1, drafted=None):
    """The head scout makes the pick. Scout quality matters.

    - judging_player_potential: high -> favors ceiling (potential grade),
      more willing to reach for high-upside players.
    - judging_player_ability: high -> favors readiness (the draft
      ranking, not overall rating), safer picks, less noise.
    - Low ratings -> more randomness, worse picks.

    Returns (selected, rationale). rationale is a "Scout's take: ..."
    string for the ticker/UI. selected is None when available is empty.
    Never raises.
    """
    try:
        if not available:
            return None, ""
        scout = get_head_scout(team)
        try:
            scout_name = (getattr(scout, 'first_name', '') + ' ' +
                          getattr(scout, 'last_name', '')).strip() or "Head Scout"
        except Exception:
            scout_name = "Head Scout"
        try:
            jpa = int(getattr(scout, 'judging_player_ability', 50) or 50)
            jpp = int(getattr(scout, 'judging_player_potential', 50) or 50)
        except Exception:
            jpa, jpp = 50, 50
        jpa = max(1, min(100, jpa))
        jpp = max(1, min(100, jpp))

        # Board pool: object boards and session ID boards both resolve
        # (board_candidates); zero-match boards log + consensus fallback.
        candidates = board_candidates(available, team_board)

        _POT_VAL = HEAD_SCOUT_POT_VALUES  # audit2 #6: D+ included
        jpp01 = jpp / 100.0
        ceiling_w = 0.30 + 0.35 * jpp01
        ready_w = 1.0 - ceiling_w
        noise_amp = 2.0 + 8.0 * (1.0 - (jpa + jpp) / 200.0)

        scored = []
        for p in candidates:
            try:
                # Head scout prices HIS club's belief grade, not the
                # public consensus (audit2 #4/#6).
                from scouting_profiles import perceived_potential_grade
                from grade_ladder import grade_value as _gv_hs
                pot = _gv_hs(perceived_potential_grade(p, team=team),
                             _POT_VAL, _POT_VAL['F'])
            except Exception:
                pot = _POT_VAL['F']
            try:
                cur = float(getattr(p, 'draft_ranking', 0) or 0)
            except Exception:
                cur = 0.0
            base = cur * ready_w + pot * ceiling_w
            try:
                pos = p.primary_position.value
            except Exception:
                pos = "?"
            if pos in (needs or [])[:2] and round_num <= 3:
                base *= 1.05
            if pos == 'G' and round_num <= 1:
                base *= 0.85
            try:
                base += rng.uniform(-noise_amp, noise_amp)
            except Exception:
                import random as _r
                base += _r.uniform(-noise_amp, noise_amp)
            scored.append((base, p))
        scored.sort(key=lambda s: s[0], reverse=True)
        selected = scored[0][1]

        rationale = ""
        try:
            pname = getattr(selected, 'full_name', '?')
            ppos = "?"
            try:
                ppos = selected.primary_position.value
            except Exception:
                pass
            # Scout's take prices HIS club's belief grade + perceived
            # attributes, not the public consensus / sealed attributes.
            try:
                from scouting_profiles import (
                    displayed_attribute as _da_hs,
                    perceived_potential_grade as _ppg_hs)
                pgrade = _ppg_hs(selected, team=team)
            except Exception:
                _da_hs = None
                pgrade = ""
            _attrs = []
            for _an in ('skating', 'shooting', 'shooting_accuracy',
                        'hockey_iq', 'offensive_awareness',
                        'defensive_awareness', 'strength'):
                try:
                    _v = int(_da_hs(selected, _an, team)) \
                        if _da_hs is not None else 0
                except Exception:
                    _v = 0
                if _v >= 70:
                    _attrs.append((_v, _an.replace('_', ' ')))
            _attrs.sort(reverse=True)
            _top = ", ".join(_a for _v, _a in _attrs[:2]) or "two-way game"
            if jpp >= 75 and pgrade in ('A+', 'A', 'A-'):
                rationale = (f"{scout_name}'s take: {pname} ({ppos}) has "
                             f"star upside ({pgrade} potential) -- {_top} "
                             f"projects at the next level.")
            elif jpa >= 75:
                rationale = (f"{scout_name}'s take: {pname} ({ppos}) is "
                             f"the safest pick on the board -- {_top} is "
                             f"already pro-grade.")
            else:
                rationale = (f"{scout_name}'s take: {pname} ({ppos}, "
                             f"{pgrade} potential) -- {_top} stood out "
                             f"in our viewings.")
        except Exception:
            rationale = ""
        return selected, rationale
    except Exception:
        try:
            return (available[0] if available else None), ""
        except Exception:
            return None, ""


def _board_entry_id(entry):
    """Prospect id from a board entry of any production shape:
    prospect object, raw id (session journal), or {'id'/'player_id'}."""
    if entry is None:
        return None
    if isinstance(entry, dict):
        pid = entry.get('id', entry.get('player_id'))
        return pid if pid is not None else None
    pid = getattr(entry, 'id', None)
    if pid is not None:
        return pid
    if isinstance(entry, (str, int)):
        return entry
    return None


def board_candidates(available, team_board, limit=12):
    """Top-``limit`` available prospects *of the picking club's board*.

    Structural pass 3 lane B: the native session journal stores boards
    as prospect-ID lists while the conductor/war room pass prospect
    objects.  Feeding an ID board to an object-only consumer made every
    candidate tie at board-index None, silently drafting off consensus
    (fresh audit 2: board wanting #61 picked the consensus name).
    Both shapes (and dict entries, int/str id mixes) resolve here.
    A non-empty board matching ZERO available prospects is a shape/
    staleness bug: logged loudly, then the documented consensus
    fallback applies -- never a silent tie."""
    available = list(available or [])
    if not team_board:
        return available[:limit]
    bidx = {}
    for i, entry in enumerate(team_board):
        pid = _board_entry_id(entry)
        if pid is not None:
            bidx.setdefault(str(pid), i)
    if not bidx:
        _logger.warning(
            "draft board has %d entries but none carry a prospect id; "
            "falling back to consensus order", len(team_board))
        return available[:limit]
    matched = sum(1 for p in available
                  if str(getattr(p, 'id', '')) in bidx)
    if matched == 0:
        _logger.warning(
            "draft board (%d ids) matches no available prospect; "
            "falling back to consensus order", len(bidx))
        return available[:limit]
    n = len(team_board)
    return sorted(
        available,
        key=lambda p: (bidx.get(str(getattr(p, 'id', '')), n),
                       -(getattr(p, 'draft_ranking', 0) or 0)))[:limit]


def human_club_names(league, app=None):
    """Every club a person runs: the local user's and, in multiplayer,
    each club another GM claimed."""
    names = []
    mine = getattr(getattr(app, 'user_team', None), 'team_name', '')
    if mine:
        names.append(mine)
    try:
        from game_classes import is_human_managed
        for t in getattr(league, 'teams', None) or []:
            if t.team_name not in names and is_human_managed(t):
                names.append(t.team_name)
    except Exception:
        _logger.exception("human_club_names failed")
    return names


def user_pick_slots(league, user_team_name, year):
    """Sorted overall pick numbers owned by the user team in this draft.
    Never raises; returns [] on any failure."""
    try:
        if not user_team_name:
            return []
        try:
            order = list(league.get_draft_order(int(year)) or [])
        except Exception:
            return []
        out = []
        for entry in order:
            try:
                ov, tm, _dp = entry
                if getattr(tm, 'team_name', '') == user_team_name:
                    out.append(int(ov))
            except Exception:
                continue
        return sorted(out)
    except Exception:
        return []


def stable_draft_seed(draft_year, salt="") -> int:
    """Deterministic per-draft seed, stable across processes (unlike
    hash() of str, which is salted per run). One seed per draft; every
    slot draws from the same RNG, so a replay with the same seed is
    deterministic without removing any within-draft uncertainty."""
    h = hashlib.sha256(
        f"entry-draft:{draft_year}:{salt}".encode("utf-8")).digest()
    return int.from_bytes(h[:4], "big")


def ai_select_prospect(team, available, team_board, needs, round_num,
                       priority, rng, overall=1, drafted=None):
    """The canonical AI pick selection. Shared by the war room's
    _do_ai_pick and the headless conductor -- one implementation, so the
    sim and the interactive draft can't diverge.

    team: the picking Team. available: draft_prospects sorted by consensus
    draft_ranking, already re-entry filtered. team_board: the club's own
    board (or None -> consensus fallback). needs: positional needs list.
    round_num: 1-7. priority: franchise priority ('rebuild' etc, or None).
    rng: random.Random (never the global module in new code). overall: the
    pick's overall number, used for steal detection. drafted: optional
    list of (position_value, round_num) tuples this team already picked
    in this draft -- drives the dynamic need pivot (None -> no pivot).

    Returns (selected, reach, steal). selected is None when available is
    empty.
    """
    if not available:
        return None, False, False
    # Candidates: top 12 *of the picking team's own board* (built once per
    # draft); prospects missing from the board fall behind everyone.
    # Consensus ordering is the fallback when boards are unavailable.
    # Board may be prospect objects (conductor/war room) or prospect ids
    # (native session journal) -- board_candidates resolves both; an ID
    # board silently tying into consensus was fresh-audit-2's inert path.
    candidates = board_candidates(available, team_board)
    try:
        _fpm = importlib.import_module("draft_day_trades").franchise_pick_multiplier
    except Exception:
        _fpm = None
    scored = []
    for p in candidates:
        try:
            pos = p.primary_position.value
        except Exception:
            pos = "?"
        base = getattr(p, 'draft_ranking', 0) or 0
        if pos in (needs or [])[:2]:
            # Need-boost decays by round: full 1.08x in round 1, fading to
            # pure BPA by round 4. A flat boost beats the ±6% noise every
            # round, so a persistent hole got drafted 7 straight times
            # (playtest P-4: 13 of 14 Toronto picks were RW).
            _decay = 1.0 + 0.08 * max(0.0, (4 - round_num) / 3.0)
            # Dynamic pivot: a need filled earlier in THIS draft stops
            # pulling. First pick at the position keeps full boost; a
            # second keeps half (2-3 of a kind isn't insane -- wingers move
            # around the lineup); beyond that it's pure BPA. A round-1/2
            # pick counts double: one solid early pick fills the need.
            _filled = 0
            for _dp_pos, _dp_round in (drafted or []):
                if _dp_pos == pos:
                    try:
                        _filled += 2 if int(_dp_round) <= 2 else 1
                    except (TypeError, ValueError):
                        _filled += 1
            _pivot = 1.0 if _filled <= 0 else (0.5 if _filled == 1 else 0.0)
            base *= 1.0 + (_decay - 1.0) * _pivot
        if pos == 'G' and round_num <= 1:
            base *= 0.80  # goalies rarely go top-10
        # Franchise situation: contenders draft for readiness (higher
        # current overall), rebuilders draft for ceiling (potential
        # grade). Modest tilt -- BPA still rules the board.
        if _fpm is not None:
            try:
                # Perceiver threaded: tilt prices the picking club's
                # belief grade/overall, not consensus/sealed truth.
                base *= _fpm(p, priority, team=team)
            except TypeError:
                base *= _fpm(p, priority)
            except Exception:
                pass
        from gm_difficulty import for_obj as _gmd_for
        _noise = 0.06 + _gmd_for(team).noise
        try:
            base *= rng.uniform(1.0 - _noise, 1.0 + _noise)
        except Exception:
            base *= random.uniform(1.0 - _noise, 1.0 + _noise)
        scored.append((base, p))
    # Shared draft engine selection (NHL14 tool logic, Python port):
    # weighted-random among top 5 within ~3% of best, same core the
    # fantasy draft uses. Board/needs/scout scoring above unchanged.
    from draft_engine import weighted_top_choice
    _best = max(s for s, _p in scored)
    from gm_difficulty import for_obj as _gmd_for2
    selected = weighted_top_choice(
        scored, progress=min(1.0, round_num / 7.0), rng=rng,
        temp_scale=_gmd_for2(team).temp_scale,
        within=max(1.0, abs(_best) * 0.03)) or scored[0][1]
    # Reach / steal detection for the ticker
    try:
        idx = available.index(selected)
    except ValueError:
        idx = 0
    reach = idx >= 8
    steal = idx == 0 and overall >= 5
    return selected, reach, steal


def persist_draft_grades(league, draft_year, picks_made):
    """Grade the draft and persist to league.draft_grades_history (keyed by
    year) so the war room's review modal and future seasons can look back.
    Returns the grades list [(team, grade, ratio)]."""
    grades = draft_grades(picks_made)
    # Picks per round: 32 clubs, more after expansion.
    _clubs = sum(1 for t in (getattr(league, 'teams', None) or [])
                 if getattr(t, 'league_name', '')
                 == 'National Hockey League') or 32
    # Pick history capture (re-soak red: 0 draft classes captured --
    # drafted_year alone is invisible once prospects sign/move, and the
    # soak's Jun/Jul snapshot missed the Cup->Jul-1 jump). Plain dicts,
    # keyed by draft year, survives save/load.
    try:
        dhist = getattr(league, 'draft_history', None)
        if not isinstance(dhist, dict):
            dhist = {}
            league.draft_history = dhist
        rows = []
        for _tn, _overall, _p in (picks_made or []):
            try:
                _ov = int(_overall)
            except Exception:
                _ov = 0
            rows.append({
                "overall": _ov,
                "round": ((_ov - 1) // _clubs + 1) if _ov else None,
                "team": _tn,
                "player_id": str(getattr(_p, "id", "") or ""),
                "name": getattr(_p, "full_name", "?"),
                "pos": str(getattr(getattr(_p, "primary_position",
                                           None), "value", "") or ""),
                "age": getattr(_p, "age", None),
            })
            try:
                _p.draft_overall = _ov or None
                _p.draft_round = ((_ov - 1) // _clubs + 1) if _ov else None
                _p.drafted_by = _tn
                if not getattr(_p, "drafted_year", 0):
                    _p.drafted_year = int(draft_year)
            except Exception:
                pass
        if rows:
            dhist[str(int(draft_year))] = rows
    except Exception:
        pass
    try:
        hist = getattr(league, 'draft_grades_history', None)
        if not isinstance(hist, dict):
            hist = {}
            league.draft_grades_history = hist
        hist[str(int(draft_year))] = [(t, g, float(r))
                                      for t, g, r in grades]
        for _old in sorted(hist, key=lambda k: int(k))[:-25]:
            del hist[_old]
    except Exception:
        pass
    # Entry-draft recap (beta11 lane L): build_entry_draft_recap had
    # zero production callers, so league.draft_recap_history stayed
    # empty in real careers and Season Wrapped's draft card always
    # read "No draft on file". persist_draft_grades is the single
    # funnel every finalize path uses (headless conductor, war-room
    # resume, legacy war room), so wire it here. Idempotent per year
    # inside the builder; never breaks the draft.
    try:
        from draft_recap import build_entry_draft_recap
        build_entry_draft_recap(league, int(draft_year), picks_made)
    except Exception:
        pass
    # Decision journal: the whole class, idempotent per year.
    try:
        import decision_journal as _dj
        _dj.record_draft_class(league, int(draft_year), picks_made)
    except Exception:
        pass
    return grades


def _conducted_years(league):
    try:
        return set(getattr(league, 'draft_conducted_years', None) or [])
    except Exception:
        return set()


def mark_draft_conducted(league, draft_year):
    """Stamp a draft year as conducted (idempotency guard). Used by the
    war room's end_draft and the headless conductor alike."""
    try:
        done = _conducted_years(league)
        done.add(int(draft_year))
        league.draft_conducted_years = sorted(done)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# League-owned war-room session (BUG-2 fix, 2026-09-30)
#
# The interactive entry draft's mutable state -- the pick order with live
# owners, the cursor, the committed pick log, the per-team boards and the
# per-draft RNG stream -- lives here, on the league
# (league.entry_draft_session), never on the DraftView. Destroying the
# view detaches; a rebuilt view re-attaches and resumes exactly where the
# draft left off, instead of starting a fresh draft (which silently
# restarted the order, duplicated picks and orphaned prospects).
#
# Picks commit transactionally: record_pick() is idempotent per overall
# pick number, so re-entry or a double event can never double-process a
# slot. Boards persist as prospect-id orderings (never re-rolled), and
# the RNG stream persists via getstate/setstate, so a resumed draft
# continues the exact same draft rather than a lookalike.
# ---------------------------------------------------------------------------

def _serialize_session_rng(state):
    """Journal form of a session RNG state (dict), or None."""
    if state is None:
        return None
    try:
        from rng_state import restore_rng_state, serialize_rng_state
        rng = random.Random()
        if restore_rng_state(rng, state):
            return serialize_rng_state(rng)
    except Exception:
        pass
    return None


def _deserialize_session_rng(state):
    """In-memory getstate() tuple from a journal dict/tuple, or None.

    A damaged state returns None (callers fall back to a deterministic
    per-pick seed) rather than a half-valid stream.
    """
    if state is None:
        return None
    try:
        from rng_state import restore_rng_state
        rng = random.Random()
        if restore_rng_state(rng, state):
            return rng.getstate()
    except Exception:
        pass
    return None


def _journal_id(pid):
    """Player ids are ints; the native war room journals them as text."""
    return int(pid) if isinstance(pid, str) and pid.isdigit() else pid


class EntryDraftSession:
    """League-owned journal of an in-progress entry-draft war room."""

    VERSION = 1

    def __init__(self):
        self.year = 0
        # slots: [{overall:int, round:int, owner:str (team name),
        #          pick_id:str|None (game_classes DraftPick.id)}]
        self.slots = []
        self.current_pick = 0  # index into slots
        # picks: [{overall:int, team:str, player_id}] committed, in order
        self.picks = []
        # boards: {team_name: [prospect ids in that team's board order]}
        self.boards = {}
        self.rng_state = None
        self.completed = False

    # -- construction -----------------------------------------------
    @classmethod
    def begin(cls, league, year, draft_order, team_reports, rng):
        """Snapshot a freshly built war-room draft into a session.

        draft_order: [[round_num, team, draft_pick], ...] as built by
        DraftView.start_draft. team_reports: {name: {"board": [...]}} or
        None. rng: the per-draft random.Random.
        """
        s = cls()
        s.year = int(year)
        for i, entry in enumerate(draft_order or []):
            try:
                rnd, team, dp = entry
            except Exception:
                continue
            try:
                owner = str(getattr(team, 'team_name', '') or '')
            except Exception:
                owner = ''
            try:
                pid = str(getattr(dp, 'id', '') or '') or None
            except Exception:
                pid = None
            try:
                rnd = int(rnd or 0)
            except Exception:
                rnd = 0
            s.slots.append({'overall': i + 1, 'round': rnd,
                            'owner': owner, 'pick_id': pid})
        try:
            s.rng_state = rng.getstate() if rng is not None else None
        except Exception:
            s.rng_state = None
        # Boards persist as prospect-id orderings.  Accept every
        # production shape -- {"board": [objects]}, {"board": [ids]},
        # or a plain board list -- an ID board fed through an
        # object-only reader silently became an empty/consensus board
        # (pass 3 lane B).  Dropped entries are logged, not silent.
        for name, rep in (team_reports or {}).items():
            if isinstance(rep, dict):
                board = rep.get('board') or []
            elif isinstance(rep, (list, tuple)):
                board = list(rep)
            else:
                board = []
            ids, dropped = [], 0
            for entry in board:
                pid = _board_entry_id(entry)
                if pid is None:
                    dropped += 1
                else:
                    ids.append(pid)
            if dropped:
                _logger.warning(
                    "draft session board for %s: %d/%d entries had no "
                    "prospect id and were dropped",
                    name, dropped, len(board))
            if ids:
                s.boards[str(name)] = ids
        return s

    # -- liveness ----------------------------------------------------
    def is_live_for(self, year) -> bool:
        """True when this session is an in-progress draft for `year`."""
        try:
            return (not self.completed
                    and int(self.year) == int(year)
                    and 0 <= int(self.current_pick) < len(self.slots))
        except Exception:
            return False

    def is_complete(self) -> bool:
        try:
            return bool(self.completed) or \
                int(self.current_pick) >= len(self.slots)
        except Exception:
            return True

    # -- transactional pick commit -----------------------------------
    def has_pick(self, overall) -> bool:
        try:
            o = int(overall)
        except Exception:
            return False
        return any(int(p.get('overall', -1)) == o for p in self.picks)

    def record_pick(self, overall, team_name, player_id) -> bool:
        """Record a committed pick. Idempotent per overall: returns False
        (and records nothing) when this overall is already logged."""
        try:
            o = int(overall)
        except Exception:
            return False
        if self.has_pick(o):
            return False
        self.picks.append({'overall': o, 'team': str(team_name or ''),
                           'player_id': _journal_id(player_id)})
        return True

    # -- owner sync (mid-draft pick trades) ----------------------------
    def sync_owners_from_league(self, league):
        """Repoint slot owners from the live pick objects.

        A pick traded mid-draft changes draft_pick.current_team; the
        session journal follows it so re-entry shows the real owners.
        Already-committed picks keep their selecting team in the log.
        """
        try:
            picks_by_id = self._pick_index(league)
            for slot in self.slots:
                pid = slot.get('pick_id')
                if not pid:
                    continue
                dp = picks_by_id.get(str(pid))
                if dp is None:
                    continue
                owner = self._pick_owner_name(dp)
                if owner:
                    slot['owner'] = owner
        except Exception:
            pass

    # -- materialization (view re-attachment) --------------------------
    def _team_index(self, league):
        idx = {}
        for t in (getattr(league, 'teams', None) or []):
            try:
                idx[str(getattr(t, 'team_name', ''))] = t
            except Exception:
                continue
        return idx

    def _prospect_index(self, league):
        """Every draftable prospect by id: the live class plus any
        prospect already assigned to a team (defensive; picks resolve
        through the team lists first)."""
        idx = {}
        try:
            pool = list(getattr(league, 'draft_prospects', None) or [])
        except Exception:
            pool = []
        for p in pool:
            try:
                pid = getattr(p, 'id', None)
            except Exception:
                pid = None
            if pid is not None:
                idx.setdefault(pid, p)
        for t in (getattr(league, 'teams', None) or []):
            for attr in ('prospects', 'roster', 'ahl_roster'):
                try:
                    lst = getattr(t, attr, None) or []
                except Exception:
                    lst = []
                for p in lst:
                    try:
                        pid = getattr(p, 'id', None)
                    except Exception:
                        pid = None
                    if pid is not None:
                        idx.setdefault(pid, p)
        return idx

    def _pick_index(self, league):
        idx = {}
        for t in (getattr(league, 'teams', None) or []):
            try:
                dpd = getattr(t, 'draft_picks', None) or {}
            except Exception:
                dpd = {}
            try:
                vals = dpd.values() if isinstance(dpd, dict) else dpd
            except Exception:
                vals = []
            for v in (vals or []):
                # draft_picks is {year: [DraftPick, ...]}; flatten it.
                items = v if isinstance(v, list) else [v]
                for dp in items:
                    try:
                        pid = str(getattr(dp, 'id', '') or '')
                    except Exception:
                        continue
                    if pid:
                        idx[pid] = dp
        return idx

    @staticmethod
    def _pick_owner_name(dp) -> str:
        """current_team may be a team-name string (canonical) or a Team."""
        try:
            cur = getattr(dp, 'current_team', '')
            name = getattr(cur, 'team_name', cur)
            return str(name or '').strip()
        except Exception:
            return ''

    def materialize_order(self, league):
        """Rebuild the view's [[round, team, draft_pick], ...] order."""
        teams = self._team_index(league)
        picks = self._pick_index(league)
        order = []
        for slot in self.slots:
            try:
                rnd = int(slot.get('round', 0) or 0)
            except Exception:
                rnd = 0
            team = teams.get(str(slot.get('owner', '')))
            dp = picks.get(str(slot.get('pick_id') or ''))
            order.append([rnd, team, dp])
        return order

    def materialize_boards(self, league):
        """Rebuild {team_name: [prospects in board order]}."""
        prospects = self._prospect_index(league)
        out = {}
        for name, ids in (self.boards or {}).items():
            out[str(name)] = [prospects[i] for i in (ids or [])
                              if i in prospects]
        return out

    def materialize_picks(self, league):
        """Rebuild [(team_name, overall, player), ...] for the results log."""
        prospects = self._prospect_index(league)
        out = []
        for p in sorted(self.picks,
                        key=lambda r: int(r.get('overall', 0) or 0)):
            try:
                player = prospects.get(_journal_id(p.get('player_id')))
            except Exception:
                player = None
            if player is None:
                continue
            out.append((str(p.get('team', '')), int(p.get('overall', 0)),
                        player))
        return out

    # -- audit ---------------------------------------------------------
    def audit(self, league) -> list:
        """Honest-state audit: every committed pick's prospect must be on
        exactly one team's prospect list; no prospect picked twice; slot
        owners must match the live pick objects. Read-only."""
        issues = []
        try:
            prospects = self._prospect_index(league)
            # locations per prospect id across team lists
            locs = {}
            for t in (getattr(league, 'teams', None) or []):
                tname = str(getattr(t, 'team_name', '?'))
                for attr in ('prospects', 'roster', 'ahl_roster'):
                    try:
                        lst = getattr(t, attr, None) or []
                    except Exception:
                        lst = []
                    for p in lst:
                        try:
                            pid = getattr(p, 'id', None)
                        except Exception:
                            pid = None
                        if pid is not None:
                            locs.setdefault(pid, []).append(
                                f"{tname}.{attr}")
            seen = {}
            for p in self.picks:
                pid = _journal_id(p.get('player_id'))
                o = p.get('overall')
                if pid in seen:
                    issues.append(f"duplicate pick: prospect taken at "
                                  f"#{seen[pid]} and #{o}")
                else:
                    seen[pid] = o
                at = locs.get(pid, [])
                if not at:
                    nm = '?'
                    try:
                        nm = getattr(prospects.get(pid), 'full_name', '?')
                    except Exception:
                        pass
                    issues.append(f"orphaned prospect: #{o} {nm} is on no "
                                  f"team's list")
                elif len(at) > 1:
                    issues.append(f"double-listed prospect: #{o} on "
                                  f"{', '.join(at)}")
            # slot owners vs live pick objects
            picks = self._pick_index(league)
            for slot in self.slots:
                pid = slot.get('pick_id')
                if not pid:
                    continue
                dp = picks.get(str(pid))
                if dp is None:
                    continue
                live = self._pick_owner_name(dp)
                if live and live != slot.get('owner'):
                    issues.append(
                        f"slot #{slot.get('overall')}: owner is {live} "
                        f"but the session still shows {slot.get('owner')}")
        except Exception as e:
            issues.append(f"audit failed: {e}")
        return issues

    # -- save/load journal ----------------------------------------------
    def to_dict(self) -> dict:
        return {
            'version': self.VERSION,
            'year': int(self.year or 0),
            'slots': [dict(s) for s in self.slots],
            'current_pick': int(self.current_pick or 0),
            'picks': [dict(p) for p in self.picks],
            'boards': {str(k): list(v)
                       for k, v in (self.boards or {}).items()},
            # Dict form (rng_state.serialize_rng_state): plain-data
            # safe in every save codec; from_dict also accepts the
            # legacy raw getstate() tuple older journals carry.
            'rng_state': _serialize_session_rng(self.rng_state),
            'completed': bool(self.completed),
        }

    @classmethod
    def from_dict(cls, d):
        """Rebuild from a save journal. Raises ValueError when the
        journal can't be honored -- the caller degrades to an honest
        'draft unavailable' state, never a fresh draft."""
        if not isinstance(d, dict):
            raise ValueError("entry draft journal is not a dict")
        s = cls()
        try:
            s.year = int(d.get('year', 0) or 0)
        except Exception:
            s.year = 0
        if not s.year:
            raise ValueError("entry draft journal has no year")
        slots = d.get('slots') or []
        if not slots:
            raise ValueError("entry draft journal has no slots")
        s.slots = [dict(x) for x in slots if isinstance(x, dict)]
        try:
            s.current_pick = int(d.get('current_pick', 0) or 0)
        except Exception:
            s.current_pick = 0
        s.current_pick = max(0, min(s.current_pick, len(s.slots)))
        picks = d.get('picks') or []
        s.picks = [dict(x) for x in picks if isinstance(x, dict)]
        boards = d.get('boards') or {}
        s.boards = {str(k): list(v) for k, v in boards.items()
                    if isinstance(v, (list, tuple))}
        s.rng_state = _deserialize_session_rng(d.get('rng_state'))
        s.completed = bool(d.get('completed', False))
        return s


def park_draft_for_user(league, year, app=None):
    """Park the entry draft as a pending war-room session.

    DRAFT AGENCY (Muck 2026-10-02): the user's picks are NEVER auto-drafted
    by the headless conductor. When the user holds picks in this draft,
    build the session journal and defer -- the user makes their picks in
    the war room. Returns True when parked, False on any failure.
    Never raises.
    """
    try:
        year = int(year)
    except (TypeError, ValueError):
        return False
    try:
        try:
            league.initialize_all_draft_picks()
        except Exception:
            pass
        try:
            order = list(league.get_draft_order(year) or [])
        except Exception:
            order = []
        if not order:
            return False
        draft_order = []
        for entry in order:
            try:
                ov, tm, dp = entry
                rnd = int(getattr(dp, 'round', 0) or 0)
            except Exception:
                continue
            draft_order.append([rnd, tm, dp])
        if not draft_order:
            return False
        import random as _random
        rng = _random.Random(stable_draft_seed(year))
        # Boards materialize at park time (pass 3 lane B): this used to
        # begin with team_reports=None, so the native war room's AI
        # picks had NO boards at all unless the Tk war room built them
        # -- consensus drafting that looked like drafting.  Building
        # reports also files bounded AI amateur beliefs.  A build
        # failure logs loudly and still parks (agency: never auto-draft
        # the user because scouting broke).
        team_reports = None
        try:
            from team_draft_boards import build_draft_reports
            team_reports = build_draft_reports(
                league, draft_order,
                exclude_team_names=tuple(human_club_names(league, app)))
            if not team_reports:
                _logger.warning(
                    "park_draft_for_user %s: build_draft_reports "
                    "returned no boards; AI picks will use consensus",
                    year)
        except Exception:
            _logger.exception(
                "park_draft_for_user %s: draft board build failed; "
                "parking without boards (consensus fallback)", year)
            team_reports = None
        sess = EntryDraftSession.begin(league, year, draft_order,
                                       team_reports, rng)
        try:
            league.entry_draft_session = sess
        except Exception:
            return False
        try:
            _user_name = getattr(getattr(app, 'user_team', None),
                                 'team_name', '') if app is not None else ''
        except Exception:
            _user_name = ''
        try:
            _picks = user_pick_slots(league, _user_name, year)
        except Exception:
            _picks = []
        try:
            _n = len(_picks)
            _first = _picks[0] if _picks else '?'
            _msg = (f"The {year} NHL Entry Draft is ready -- and your "
                    f"{_n} pick{'s' if _n != 1 else ''} "
                    f"(first: #{_first} overall) will NOT be auto-drafted. "
                    f"Open the draft war room to make your selections.")
            if not _n:
                _msg = (f"The {year} NHL Entry Draft is ready. You have no "
                        f"picks, but other GMs in your league do. Open the "
                        f"draft war room to run it.")
            _add_news = getattr(app, 'add_news', None) if app is not None else None
            if callable(_add_news):
                _add_news(_msg)
        except Exception:
            pass
        try:
            print(f"Entry draft {year}: parked for user "
                  f"({len(_picks)} user picks) -- war room owns it now.",
                  flush=True)
        except Exception:
            pass
        return True
    except Exception:
        return False


def resume_entry_draft_session(league, session, app=None):
    """Finalize a complete-but-unfinalized war-room session, headlessly.

    The session's remaining slots are normally completed through the
    war-room view itself -- an in-progress session is NEVER advanced
    here (no hidden/off-screen AI picks; the draft pauses while its
    screen is closed). This entry point covers the session whose slots
    are all picked but never finalized (e.g. a save/load edge): it
    replays nothing (every overall is already journaled) and runs the
    standard finalize -- conducted stamp, grades, session release.

    Returns the full pick log [(team_name, overall, player)].
    """
    year = int(getattr(session, 'year', 0) or 0)
    if not year:
        return []
    # Structural guarantee: an in-progress session is NEVER advanced
    # headlessly. Only a session whose slots are all picked gets
    # finalized here. (The pick-completing loop below is retained for
    # explicit callers but is unreachable while this guard stands.)
    if not session.is_complete():
        try:
            return list(session.materialize_picks(league))
        except Exception:
            return []
    try:
        rng = random.Random()
        rng.setstate(session.rng_state)
    except Exception:
        rng = random.Random(stable_draft_seed(year))
    order = session.materialize_order(league)
    boards = session.materialize_boards(league)
    try:
        import trade_engine as _te
    except Exception:
        _te = None
    ai_manager = getattr(app, 'ai_manager', None) if app is not None else None

    def _redraft_banned(team, player):
        try:
            banned_from = str(getattr(player, 'draft_reentry_from', '') or '')
            return bool(banned_from) and \
                banned_from == getattr(team, 'team_name', None)
        except Exception:
            return False

    def _priority_of(team):
        try:
            if ai_manager is not None:
                strat = ai_manager.get_team_strategy(
                    getattr(team, 'team_name', ''))
                return getattr(strat, 'priority', None)
        except Exception:
            pass
        return None

    def _pos_of(player):
        try:
            return player.primary_position.value
        except Exception:
            return "?"

    _taken = {str(p.get('player_id'))
              for p in (getattr(session, 'picks', None) or [])}
    try:
        pool = sorted([p for p in (getattr(league, 'draft_prospects', None)
                                   or [])
                       if str(getattr(p, 'id', '')) not in _taken],
                      key=lambda p: getattr(p, 'draft_ranking', 0),
                      reverse=True)
    except Exception:
        pool = []
    # Dynamic need pivot from the picks already committed in-session.
    _drafted_by_team = {}
    try:
        for _tn, _ov, _pl in session.materialize_picks(league):
            try:
                _rnd = next(s.get('round', 7) for s in session.slots
                            if int(s.get('overall', -1)) == int(_ov))
            except StopIteration:
                _rnd = 7
            _drafted_by_team.setdefault(_tn, []).append(
                (_pos_of(_pl), _rnd))
    except Exception:
        pass

    resumed = []
    for idx in range(int(session.current_pick or 0), len(order)):
        entry = order[idx]
        try:
            round_num, team, _dp = entry
        except Exception:
            continue
        if team is None:
            continue
        overall = idx + 1
        if session.has_pick(overall):
            # Already committed (idempotency): advance the cursor past it.
            session.current_pick = idx + 1
            continue
        if not pool:
            break
        tname = getattr(team, 'team_name', '')
        avail = [p for p in pool if not _redraft_banned(team, p)]
        if not avail:
            continue
        needs = []
        if _te is not None:
            try:
                needs = _te.team_needs(team) or []
            except Exception:
                needs = []
        try:
            board = (boards or {}).get(tname)
        except Exception:
            board = None
        selected, _reach, _steal = ai_select_prospect(
            team, avail, board, needs, round_num,
            _priority_of(team), rng, overall=overall,
            drafted=_drafted_by_team.get(tname))
        if selected is None:
            continue
        # --- state mutation (mirrors DraftView.execute_pick, minus UI) ---
        try:
            team.add_player(selected, 'prospects')
        except Exception:
            continue
        try:
            league.stamp_draft_rights(selected, tname, year)
        except Exception:
            pass
        try:
            selected.draft_reentry_from = ''
        except Exception:
            pass
        try:
            pool.remove(selected)
        except ValueError:
            pass
        try:
            league.draft_prospects.remove(selected)
        except (ValueError, AttributeError):
            pass
        try:
            pid = getattr(selected, 'id', None)
        except Exception:
            pid = None
        session.record_pick(overall, tname, pid)
        session.current_pick = idx + 1
        try:
            session.rng_state = rng.getstate()
        except Exception:
            pass
        _drafted_by_team.setdefault(tname, []).append(
            (_pos_of(selected), round_num))
        resumed.append((tname, overall, selected))

    full_log = session.materialize_picks(league)
    if not full_log:
        return []
    # Finalize like the conductor: leftovers re-enter next year, the
    # one-draft re-draft ban is spent, the year is stamped conducted and
    # grades persist. The war room's end_draft does the same for its path.
    try:
        for _p in pool:
            try:
                _p.draft_reentry_from = ''
            except Exception:
                pass
        league.undrafted_pool = list(pool)
    except Exception:
        pass
    # Eastside-style undrafted flow (Muck 2026-10-02): older undrafted sign
    # AHL deals, Euros may return to Europe, young ones re-enter.
    # Uses existing AHL mechanics only.
    try:
        _ahl, _eur, _re = process_undrafted_pool(league, year)
    except Exception:
        pass
    try:
        league.draft_prospects = []
    except Exception:
        pass
    mark_draft_conducted(league, year)
    persist_draft_grades(league, year, full_log)
    try:
        session.completed = True
        league.entry_draft_session = None
    except Exception:
        pass
    # News: short honest summary of the resumed (headless-completed) tail.
    try:
        _add_news = getattr(app, 'add_news', None) if app is not None else None
        if _add_news is not None and resumed:
            _first, _last = resumed[0][1], resumed[-1][1]
            _add_news(
                f"The {year} NHL Entry Draft resumed from pick #{_first} "
                f"and completed ({len(resumed)} picks auto-conducted, "
                f"#{_first}-#{_last}).")
    except Exception:
        pass
    return full_log


def conduct_entry_draft(league, draft_year, app=None, seed=None,
                        allow_user_autodraft=False):
    """Conduct the entry draft with no UI -- the ONE headless conductor.

    Used by main's offseason tentpole (pure sim seasons) and the
    automated season flow (auto-advance). The war room (DraftView) is the
    interactive path; both pick through ai_select_prospect, so the sim
    and the war room can't diverge.

    DRAFT AGENCY (Muck 2026-10-02): the user's picks are NEVER auto-drafted
    unless allow_user_autodraft=True (bulk-sim harnesses only -- a real
    user session must park the draft and let the user pick). When the user
    holds picks and auto-draft is not allowed, the draft is parked as a
    pending war-room session and this returns [] without making any picks.

    Idempotent per draft year via league.draft_conducted_years: a draft
    the war room already completed (or an earlier tick) is a no-op.
    draft_year is authoritative when given; falls back to
    league.draft_prospects_year, then league.season_year.

    Returns picks_made [(team_name, overall, player)] with player objects
    (draft_grades-compatible). News: top 10 + the user's haul.
    """
    try:
        year = int(draft_year)
    except (TypeError, ValueError):
        year = None
    if year is None:
        try:
            year = int(getattr(league, 'draft_prospects_year', None)
                       or getattr(league, 'season_year', 0) or 0)
        except Exception:
            year = 0
    if not year:
        return []
    if year in _conducted_years(league):
        return []
    # BUG-2 fix: a live war-room session owns this draft. The draft is
    # PAUSED while its screen is closed -- never completed headlessly
    # (no hidden/off-screen AI picks). An in-progress session defers
    # honestly: the user resumes it in the war room. Only a session
    # whose slots are all picked but never finalized is finalized here,
    # which makes no picks (nothing left to pick).
    try:
        _sess = getattr(league, 'entry_draft_session', None)
    except Exception:
        _sess = None
    if _sess is not None and isinstance(_sess, EntryDraftSession) \
            and int(getattr(_sess, 'year', 0) or 0) == year:
        if _sess.is_complete():
            # Covers a session that finished its slots but never
            # finalized (resume finalizes idempotently, no picks made).
            return resume_entry_draft_session(league, _sess, app=app)
        try:
            print(f"Entry draft {year}: war-room session in progress "
                  f"({len(_sess.picks)}/{len(_sess.slots)} picks) -- "
                  "deferring headless conduct; the draft stays parked.",
                  flush=True)
        except Exception:
            pass
        return []
    # DRAFT AGENCY (Muck 2026-10-02): user picks are NEVER auto-drafted
    # unless the caller explicitly allows it (bulk-sim harnesses). A
    # real user session parks the draft -- the war room owns it.
    # Another person's club is never auto-drafted, bulk sim or not.
    _mine = getattr(getattr(app, 'user_team', None), 'team_name', '')
    _people = [n for n in human_club_names(league, app)
               if n != _mine or not allow_user_autodraft]
    if any(user_pick_slots(league, n, year) for n in _people):
        park_draft_for_user(league, year, app=app)
        return []
    prospects = list(getattr(league, 'draft_prospects', None) or [])
    if not prospects:
        return []

    rng = random.Random(seed if seed is not None
                        else stable_draft_seed(year))

    # Draft order: post-lottery, post-draft-day-trades ownership.
    # get_draft_order returns (overall_pick, team, draft_pick); the ROUND
    # lives on draft_pick.round (1-7). The overall pick number is the
    # authoritative first element -- never the enumeration index.
    try:
        league.initialize_all_draft_picks()
    except Exception:
        pass
    order = []
    try:
        order = list(league.get_draft_order(year) or [])
    except Exception:
        order = []
    slots = []  # (overall, round_num, team, draft_pick)
    for overall, team, draft_pick in (order or []):
        try:
            round_num = int(getattr(draft_pick, 'round', 0) or 0)
        except Exception:
            round_num = 0
        try:
            draft_pick.overall_pick = overall
        except Exception:
            pass
        slots.append((overall, round_num, team, draft_pick))
    if not slots:
        standings = getattr(league, 'standings', None) or {}
        nhl = [t for t in getattr(league, 'teams', [])
               if getattr(t, 'league_name', '') == 'National Hockey League'] \
            or list(getattr(league, 'teams', []))
        by_pts = sorted(nhl, key=lambda t: standings.get(
            getattr(t, 'team_name', ''), {}).get('Points', 0))
        _o = 0
        for rnd in range(1, 8):
            for team in by_pts:
                _o += 1
                slots.append((_o, rnd, team, None))

    # Per-team boards, built ONCE per draft (same as the war room).
    # Building also files bounded AI amateur beliefs (pass 3 lane B).
    boards = {}
    try:
        from team_draft_boards import build_draft_reports
        reports = build_draft_reports(
            league, [[rnd, t, dp] for _o, rnd, t, dp in slots],
            exclude_team_names=tuple(_people)) or {}
        boards = {_n: _r.get('board', []) for _n, _r in reports.items()}
        if not boards:
            _logger.warning(
                "conduct_entry_draft %s: no draft boards built; AI "
                "picks will use consensus order", year)
    except Exception:
        _logger.exception(
            "conduct_entry_draft %s: draft board build failed; AI "
            "picks will use consensus order", year)
        boards = {}

    try:
        import trade_engine as _te
    except Exception:
        _te = None
    ai_manager = getattr(app, 'ai_manager', None) if app is not None else None

    def _redraft_banned(team, player):
        try:
            banned_from = str(getattr(player, 'draft_reentry_from', '') or '')
            return bool(banned_from) and \
                banned_from == getattr(team, 'team_name', None)
        except Exception:
            return False

    def _priority_of(team):
        try:
            if ai_manager is not None:
                strat = ai_manager.get_team_strategy(
                    getattr(team, 'team_name', ''))
                return getattr(strat, 'priority', None)
        except Exception:
            pass
        return None

    pool = sorted(prospects,
                  key=lambda p: getattr(p, 'draft_ranking', 0), reverse=True)
    picks_made = []
    # Dynamic need pivot: track (position, round) per team as the draft
    # unfolds, so a need filled early stops pulling later picks.
    _drafted_by_team = {}

    def _pos_of(player):
        try:
            return player.primary_position.value
        except Exception:
            return "?"

    for overall, round_num, team, _dp in slots:
        if not pool:
            break
        tname = getattr(team, 'team_name', '')
        avail = [p for p in pool if not _redraft_banned(team, p)]
        if not avail:
            continue
        needs = []
        if _te is not None:
            try:
                needs = _te.team_needs(team) or []
            except Exception:
                needs = []
        # Scout delegation (Muck 2026-10-02): clubs that trust their head
        # scout let the scout make the call.
        _delegate = False
        try:
            _delegate = team_delegates_to_scout(team)
        except Exception:
            _delegate = False
        if _delegate:
            try:
                selected, _rationale = head_scout_pick(
                    team, avail, boards.get(tname), needs, round_num,
                    _priority_of(team), rng, overall=overall,
                    drafted=_drafted_by_team.get(tname))
            except Exception:
                selected, _rationale = None, ""
            if selected is None:
                selected, _reach, _steal = ai_select_prospect(
                    team, avail, boards.get(tname), needs, round_num,
                    _priority_of(team), rng, overall=overall,
                    drafted=_drafted_by_team.get(tname))
            else:
                try:
                    _idx = avail.index(selected)
                except ValueError:
                    _idx = 0
                _reach = _idx >= 8
                _steal = _idx == 0 and overall >= 5
        else:
            selected, _reach, _steal = ai_select_prospect(
                team, avail, boards.get(tname), needs, round_num,
                _priority_of(team), rng, overall=overall,
                drafted=_drafted_by_team.get(tname))
        if selected is None:
            continue
        # --- state mutation (mirrors DraftView.execute_pick, minus UI) ---
        try:
            team.add_player(selected, 'prospects')
        except Exception:
            continue
        try:
            league.stamp_draft_rights(selected, tname, year)
        except Exception:
            pass
        try:
            selected.draft_reentry_from = ''
        except Exception:
            pass
        try:
            pool.remove(selected)
        except ValueError:
            pass
        picks_made.append((tname, overall, selected))
        _drafted_by_team.setdefault(tname, []).append(
            (_pos_of(selected), round_num))

    if not picks_made:
        return []
    # What's left of the pool re-enters next year's draft (same as the
    # war room's end_draft); the one-draft re-draft ban is spent.
    try:
        for _p in pool:
            try:
                _p.draft_reentry_from = ''
            except Exception:
                pass
        league.undrafted_pool = list(pool)
    except Exception:
        pass
    # Eastside-style undrafted flow (Muck 2026-10-02): older undrafted sign
    # AHL deals, Euros may return to Europe, young ones re-enter.
    try:
        _ahl, _eur, _re = process_undrafted_pool(league, year)
    except Exception:
        pass
    try:
        league.draft_prospects = []
    except Exception:
        pass
    mark_draft_conducted(league, year)
    persist_draft_grades(league, year, picks_made)

    # News wire (established behavior): top 10 + the user's haul.
    try:
        _add_news = getattr(app, 'add_news', None) if app is not None else None
        if _add_news is not None:
            _lines = [f"#{ov} {getattr(p, 'full_name', '?')} ({tn})"
                      for tn, ov, p in picks_made[:10]]
            _user_name = getattr(getattr(app, 'user_team', None),
                                 'team_name', '')
            _user_picks = [f"#{ov} {getattr(p, 'full_name', '?')}"
                           for tn, ov, p in picks_made
                           if tn == _user_name][:7]
            _story = (f"The {year} NHL Entry Draft is complete. "
                      f"Top 10: " + "; ".join(_lines) + ".")
            if _user_picks:
                _story += " Your picks: " + "; ".join(_user_picks) + "."
            _add_news(_story)
    except Exception:
        pass
    return picks_made


# ---------------------------------------------------------------------------
# Undrafted prospect flow (Muck 2026-10-02 — Eastside-style)
# ---------------------------------------------------------------------------
# After the draft, undrafted prospects don't just vanish. Using EXISTING
# mechanics only:
# - Young + still eligible → re-enter next year's draft (existing behavior,
#   handled by main.py's re-entry logic via league.undrafted_pool)
# - Older (20+ NA, 22+ Euro) → sign AHL contracts with AHL teams using the
#   existing AHL contract system (determine_contract_info "AHL_VETERAN")
# - Euros who don't land AHL deals → return to Europe (abstract: they're
#   out of the NA system, tracked via team_name)
#
# A few undrafted have hidden NHL potential (late bloomers) — the Eastside
# magic of finding a gem.

def process_undrafted_pool(league, year):
    """Route undrafted prospects to AHL deals, Europe, or re-entry.

    Called after conduct_entry_draft sets league.undrafted_pool.
    Uses existing AHL mechanics — no new systems.
    Returns (ahl_signed, euro_returned, reentry_count).
    """
    try:
        pool = list(getattr(league, "undrafted_pool", None) or [])
    except Exception:
        return (0, 0, 0)
    if not pool:
        return (0, 0, 0)

    try:
        from draft_generator import age_on_sept15, is_draft_eligible
    except Exception:
        return (0, 0, 0)

    # Same draft, same result: never the shared random stream.
    _rng = random.Random(stable_draft_seed(year, "undrafted"))
    # Split the pool
    reentry = []      # young + eligible → next year's draft
    ahl_candidates = []  # older → AHL contract candidates
    euro_return = []  # Euros who don't sign → back to Europe

    for p in pool:
        try:
            age = age_on_sept15(getattr(p, "birth_date", ""),
                                year)
            nat = getattr(p, "nationality", "") or ""
            is_euro = nat not in ("Canada", "USA", "United States")

            # Still young enough to re-enter?
            if age is not None and is_draft_eligible(
                    getattr(p, "birth_date", ""), nat, year + 1):
                # 18-19 year olds re-enter; 20+ start looking at AHL
                if (not is_euro and age < 20) or (is_euro and age < 21):
                    reentry.append(p)
                    continue

            # Older → AHL candidate (or Euro return)
            if is_euro:
                # Euros: 50/50 AHL vs return to Europe
                if _rng.random() < 0.5:
                    ahl_candidates.append(p)
                else:
                    euro_return.append(p)
            else:
                ahl_candidates.append(p)
        except Exception:
            continue

    # AHL signings: best available undrafted get AHL deals
    # Sort by overall (best first) — AHL teams want the best talent
    ahl_signed = 0
    try:
        from scouting_profiles import belief_overall
        ahl_candidates.sort(
            key=lambda p: belief_overall(p, team=None), reverse=True)

        # Get AHL teams from league
        ahl_teams = [t for t in (getattr(league, "teams", None) or [])
                     if getattr(t, "league_name", "") == "American Hockey League"]
        if not ahl_teams:
            # Fallback: use affiliate teams
            ahl_teams = []
            for t in (getattr(league, "teams", None) or []):
                aff = getattr(t, "affiliate_team", None)
                if aff is not None and aff not in ahl_teams:
                    ahl_teams.append(aff)

        if ahl_teams:
            from player_generator import PlayerGenerator
            _gen = PlayerGenerator()

            # Each AHL team signs 2-4 undrafted (Eastside-style depth)
            from game_classes import is_human_managed
            _idx = 0
            for team in ahl_teams:
                if _idx >= len(ahl_candidates):
                    break
                # Sprint2: signings belong on the PARENT club's farm list
                # (sole source of truth); landing on the AHL shell's own
                # list hid them from census/prune/save-org accounting.
                # Respect the AHL bound -- a full farm signs nobody.
                _parent = getattr(team, "parent_team", None) or team
                if is_human_managed(_parent):
                    continue    # that GM signs his own farm
                try:
                    from ahl_league import AHL_ROSTER_MAX as _AHL_MAX
                except Exception:
                    _AHL_MAX = 28
                _room = _AHL_MAX - len(
                    getattr(_parent, "ahl_roster", None) or [])
                if _room <= 0:
                    continue
                num_sign = min(_rng.randint(2, 4), _room)
                for _ in range(num_sign):
                    if _idx >= len(ahl_candidates):
                        break
                    p = ahl_candidates[_idx]
                    _idx += 1
                    try:
                        # Existing AHL contract mechanics
                        salary, years, two_way, ahl_salary = \
                            _gen.determine_contract_info(p, "AHL_VETERAN")
                        p.contract.salary = salary
                        p.contract.years_remaining = years
                        p.contract.two_way = two_way
                        p.contract.ahl_salary = ahl_salary
                        # Add to parent AHL roster (existing mechanics)
                        _parent.add_player(p, "ahl")
                        ahl_signed += 1
                        # D41 Phase 1: tier the undrafted signee through the
                        # signing club's head scout's eyes.
                        try:
                            from scout_tiering import tier_player as _tp2, get_head_scout as _ghs
                            _tp2(p, _ghs(team))
                        except Exception:
                            pass
                    except Exception:
                        continue
    except Exception:
        pass

    # Euros returning to Europe: abstract (out of NA system)
    euro_count = 0
    try:
        for p in euro_return:
            try:
                p.team_name = "Europe"
                euro_count += 1
            except Exception:
                continue
    except Exception:
        pass

    # Anyone who got no farm deal is a free agent any club can sign. He
    # used to drop out of the game.
    try:
        _signed = {id(p) for t in (getattr(league, "teams", None) or [])
                   for p in (getattr(t, "ahl_roster", None) or [])}
        _fas = league.free_agents
        _known = {id(p) for p in _fas}
        for p in ahl_candidates:
            if id(p) not in _signed and id(p) not in _known:
                p.team_name = "Free Agent"
                _fas.append(p)
    except Exception:
        _logger.exception("undrafted free agents failed")

    # Update the undrafted pool: only re-entry candidates remain
    # (AHL-signed and Euro-returned are out of the pool)
    try:
        league.undrafted_pool = list(reentry)
    except Exception:
        pass

    return (ahl_signed, euro_count, len(reentry))
